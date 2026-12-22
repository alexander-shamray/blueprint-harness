#!/usr/bin/env bash
# Reruns the failed jobs of a red `main` while its `main is red` issue is open: the newest push run's, on its own commit,
# 15, 30 and 60 minutes after the attempt before ended. Each try is written on the issue first, so its comments are the
# count. A green try closes it, unless a run no push started is red; that close, and a red past the last try, are the
# owner's (docs/harness/working-rules.md, *CI*).
# Usage: retry.sh [--wait], with GH_REPO set. `--wait` stays until no issue has a try left; without it, one look.
set -euo pipefail

wait=''
[ "${1:-}" != --wait ] || { wait=1; shift; }
[ $# -eq 0 ] || { echo "usage: retry.sh [--wait]" >&2; exit 2; }

WAITS=(15 30 60)
POLL=300
# Under the workflow's `timeout-minutes`, so a wait ends by itself; what it leaves, the next start reads off the issue.
DEADLINE=18000
SIGNED='Commented by .github/main-red/retry.sh.'

# The run's own page names the workflow, so a target's title, bare or suffixed, need not be mapped to a file. Only the
# bot's issues: an issue anyone else opened could link a run of their choosing.
issues() {
  local listed count
  listed=$(gh issue list --state open --label bug --limit 1000 --json number,title,author --jq '"\(length)", (.[]
    | select(.author.login == "app/github-actions" and .author.is_bot)
    | select(.title == "main is red" or (.title | startswith("main is red: "))) | .number)') || return 1
  count=${listed%%$'\n'*}
  # A list as long as its limit may be cut short of an issue, which would go untried unsaid.
  [ "$count" -lt 1000 ] || { echo "::error::the issue list reached its limit and may be cut" >&2; return 1; }
  [ "$listed" = "$count" ] || printf '%s\n' "${listed#*$'\n'}"
}

# Sets `waiting` where a later look may still try or close.
look() {
  local issue=$1 body first workflow newest run status conclusion attempt sha url ended comments tries last_run last_at
  local jobs_tried due failed try_conclusion try_attempt try_sha try_url kind at tried number jobs last_attempt
  local again='' left='' other='' event
  local spent='' total=${#WAITS[@]}
  body=$(gh issue view "$issue" --json body,state --jq 'select(.state == "OPEN") | .body') || return 1
  [[ $body =~ github\.com/"$GH_REPO"/actions/runs/([0-9]+) ]] ||
    { echo "#$issue: closed since it was listed, or it names no run"; return 0; }
  first=${BASH_REMATCH[1]}
  workflow=$(gh api "repos/$GH_REPO/actions/runs/$first" \
    --jq 'select(.event == "push" and .head_branch == "main") | .workflow_id') || return 1
  [ -n "$workflow" ] || { echo "#$issue: run $first is no push run on main, so it is the owner's"; return 0; }

  # The newest push run alone, whatever it ended on: rerunning an older one beside it would judge a commit `main` has
  # left, cancel the newer under a ref-keyed group, or deploy over it.
  newest=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&event=push&per_page=1" \
    --jq '.workflow_runs[0] | [.id, .status, (.conclusion // "none"), .run_attempt, .head_sha, .html_url,
      (.updated_at | fromdateiso8601)] | @tsv') || return 1
  IFS=$'\t' read -r run status conclusion attempt sha url ended <<<"$newest"
  [[ $run =~ ^[0-9]+$ && $ended =~ ^[0-9]+$ ]] || return 1
  [ "$status" = completed ] || { echo "#$issue: run $run is $status"; waiting=1; return 0; }

  comments=$(gh api "repos/$GH_REPO/issues/$issue/comments?per_page=100" --paginate --jq '.[]
    | select(.user.login == "github-actions[bot]" and .user.type == "Bot")
    | (.created_at | fromdateiso8601) as $at
    | if (.body | startswith("Red again ")) then
        ["again", $at, (.body | capture("/actions/runs/(?<id>[0-9]+)").id), 0, "-"]
      elif (.body | test("\nCommented by \\.github/main-red/retry\\.sh\\.\\s*$") | not) then empty
      elif (.body | startswith("No try left: ")) then ["spent", $at, 0, 0, "-"]
      elif (.body | startswith("Left open: ")) then ["left", $at, 0, 0, "-"]
      elif (.body | startswith("GitHub refused that rerun")) then ["refused", $at, 0, 0, "-"]
      elif (.body | test("^Try [0-9]+ of [0-9]+: ")) then
        ["try", $at, (.body | capture("/actions/runs/(?<id>[0-9]+)").id),
         (.body | capture("after attempt (?<n>[0-9]+) ended").n | tonumber + 1),
         ([.body | split("\n")[] | select(startswith("- ")) | ltrimstr("- ")] | join("; "))]
      else empty end
    | @tsv') || return 1
  # `last_attempt` is the attempt the last try started, and 0 where GitHub refused it.
  tries=0 last_run='' last_attempt=0 last_at=0 jobs_tried=''
  while IFS=$'\t' read -r kind at tried number jobs; do
    case $kind in
      spent) spent=1 ;;
      left) left=1 ;;
      again) again+=" $tried" ;;
      refused) last_attempt=0 ;;
      try) tries=$((tries + 1)) last_run=$tried last_attempt=$number last_at=$at jobs_tried=$jobs ;;
    esac
  done <<<"$comments"

  case $conclusion in
  success)
    # Green by a push or a person's rerun is not a try: a push can skip the job that was red, or be the fix.
    [ "$tries" -gt 0 ] || { echo "#$issue: run $run is green by no try, so its cause is a person's to state"; return 0; }
    read -r status try_conclusion try_attempt try_sha try_url < <(gh api "repos/$GH_REPO/actions/runs/$last_run" \
      --jq '"\(.status) \(.conclusion // "none") \(.run_attempt) \(.head_sha) \(.html_url)"') || return 1
    [ "$status" = completed ] || { echo "#$issue: the run tried, $last_run, is $status"; waiting=1; return 0; }
    [ "$try_conclusion" = success ] && [ "$try_attempt" = "$last_attempt" ] ||
      { echo "#$issue: run $run is green, and not by the last try, so its cause is a person's to state"; return 0; }
    # The try cleared the push run alone, so a red that a run of another kind left on this issue, or stands with, is
    # not the retry's to close.
    for number in $again; do
      event=$(gh api "repos/$GH_REPO/actions/runs/$number" --jq .event) || return 1
      [ "$event" = push ] || { other="the \`Red again\` of run $number, a \`$event\` run,"; break; }
    done
    for event in schedule workflow_dispatch; do
      [ -z "$other" ] || break
      newest=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&event=$event&status=completed&per_page=1" \
        --jq '.workflow_runs[0] | "\(.conclusion // "none") \(.html_url)"') || return 1
      case ${newest%% *} in
        failure | cancelled | timed_out | startup_failure)
          other="the newest completed \`$event\` run, \`${newest%% *}\` at ${newest#* }," ;;
      esac
    done
    if [ -n "$other" ]; then
      [ -n "$left" ] || gh issue comment "$issue" --body "Left open: the try at $try_url is green, and $other is not cleared by it, so the close is the owner's.

$SIGNED" || return 1
      echo "#$issue: a red of a run no push started stands, so the close is the owner's"
      return 0
    fi
    # The failed job and step are what the workflow knows of the outage; the log's line is on the red main tracker, as
    # a log can hold outside text and a night's executor reads this issue.
    gh issue close "$issue" --comment "The failed jobs passed on the same commit after $tries of $total tries: $try_url

Cause: an outage of a service the job reads, a runner or a flake, and no commit: $jobs_tried was red at $try_sha until attempt $try_attempt passed on that same commit: $try_url

$SIGNED" || return 1
    echo "#$issue: closed on attempt $try_attempt of run $last_run"
    ;;
  failure | cancelled | timed_out | startup_failure)
    if [ "$tries" -ge "$total" ]; then
      [ -n "$spent" ] || gh issue comment "$issue" --body "No try left: the \`$conclusion\` at $sha stands after $tries of $total tries, so the rerun, the revert and the close are the owner's from here: $url

$SIGNED" || return 1
      echo "#$issue: no try left"
      return 0
    fi
    waiting=1
    # From the later of the attempt's end and the last try, so a try GitHub refused still spaces the next.
    due=$(((last_at > ended ? last_at : ended) + WAITS[tries] * 60))
    [ "$(date +%s)" -ge "$due" ] || { echo "#$issue: try $((tries + 1)) of $total is not due yet"; return 0; }
    failed=$(gh api "repos/$GH_REPO/actions/runs/$run/jobs?per_page=100" --jq '.jobs[]
      | select(.conclusion | IN("failure", "cancelled", "timed_out"))
      | "- `\(.name)` (\(.conclusion)): " + ([.steps[]? | select(.conclusion | IN("failure", "cancelled", "timed_out"))
        | "`\(.name)`"] | if length == 0 then "no step failed" else join(", ") end)') || return 1
    gh issue comment "$issue" --body "Try $((tries + 1)) of $total: the failed jobs of $url are rerun at $sha, the same commit, ${WAITS[tries]} minutes or more after attempt $attempt ended \`$conclusion\`.

${failed:-- no job of it reads as failed}

$SIGNED" || return 1
    if gh run rerun "$run" --failed; then
      echo "#$issue: try $((tries + 1)) of $total started on run $run"
    else
      gh issue comment "$issue" --body "GitHub refused that rerun, which still counts as a try.

$SIGNED" || return 1
    fi
    ;;
  *) echo "#$issue: run $run ended $conclusion, which is neither red nor green" ;;
  esac
}

started=$(date +%s)
while :; do
  waiting='' bad=''
  if numbers=$(issues); then
    for number in $numbers; do
      look "$number" || { echo "::error::#$number could not be read or written, so it was not tried"; bad=1; }
    done
  else
    echo "::error::the open issues could not be read, so nothing was tried"
    bad=1
  fi
  [ -n "$wait" ] && [ -n "$waiting$bad" ] && [ $(($(date +%s) - started)) -lt "$DEADLINE" ] || break
  sleep "$POLL"
done
[ -z "$bad" ]
