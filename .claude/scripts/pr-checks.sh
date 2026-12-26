#!/usr/bin/env bash
# Read the checks on a pull request's head as `name<TAB>state` lines, from the Actions jobs, the commit statuses and
# the check runs of other apps: the one reading every wait on checks and every gate after it takes. `gh pr checks`
# reads a check GitHub left unfinished as pending for ever (docs/commands/ship.md, *Step 6: the wait*), and a
# fine-grained token is refused check runs in a private repository, where the jobs and statuses alone answer.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/gh-checks-actions.sh"
. "$(dirname "${BASH_SOURCE[0]}")/gh-checks-rerun.sh"

# Exit 0 is every check settled and none failed, 1 one failed, 8 one pending or none reported, as `gh pr checks`
# answers; 2 is an argument or an unresolved repository, 3 a read not the JSON expected or jobs short of their count,
# 4 runs short of theirs, or none beside passing statuses. A watch adds 5, a pull request in conflict with its base,
# which gets no merge ref and so no checks; 6, no check on a mergeable one after a few passes, whose workflows never
# started; and 7, only stuck checks left that nothing settles, each named on stderr. 5 and 6 print no checks, 7 does.
usage() { echo "usage: pr-checks.sh <pr-number> [--watch | --rerun | --whose]" >&2; exit 2; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number" >&2; exit 2; }
watch=0
# `--rerun` is a watch that reruns a head red for the runner or the network alone, twice at most, and reads on: it adds
# 9, such a head past its tries, on a stderr line opening `runner:` (docs/commands/ship.md, *Step 6: the runner*).
rerun=0
# `--whose` is one reading that reruns nothing: a red head exits 1 where the change answers for it, or 9 where the runner
# or the network alone does, with a `workflow: <path>` line on stderr for each workflow file a red run came from
# (docs/commands/dispatch.md, *An answered stop goes on red*).
whose=0
if [ "$#" -eq 2 ]; then
  case "$2" in --watch) watch=1 ;; --rerun) watch=1 rerun=1 ;; --whose) whose=1 ;; *) usage ;; esac
fi
# A watch polls no more often than /ship's own, and gives up rather than hold a session for ever on a head whose
# workflow never starts; both are the suite's to shorten.
interval="${PR_CHECKS_INTERVAL_SECONDS:-60}"
limit="${PR_CHECKS_WATCH_SECONDS:-6900}"
quiet_passes="${PR_CHECKS_QUIET_PASSES:-5}"
# The watch gives up once only stuck checks nothing settles are left for this many reads in a row, more than count one,
# since a run starts its next jobs late at times. A single read makes the few that count one itself, so it answers as
# the watch did.
held_reads="${PR_CHECKS_HELD_READS:-10}"
failed_reads="${PR_CHECKS_FAILED_READS:-5}"
# A watch's next pass is its reads' next try, so there gh-read-bound.sh makes each once.
if [ "$watch" -eq 1 ]; then
  GH_READ_PAUSES=""
  GH_READ_DROPS=$(mktemp)
  trap 'ended=$?; rm -f -- "$GH_READ_DROPS"; limit_ends "$ended"' EXIT
fi

# `read_again <code>`: after a failed read, a watch's wait for its next pass, or the exit with that code, which a watch
# takes only once a few in a row failed. One request timing out says nothing about the checks, so the failed pass
# changes no count and no verdict, and one at the time limit ends the watch with the limit's own 8. A read GitHub's
# hourly limit refused is no failed one: the watch sleeps until the reset and reads again, and what it was about to
# judge it judges on that reading alone.
started=$SECONDS
answered() { missed=0; limit_clear; [ "$watch" -eq 0 ] || : > "$GH_READ_DROPS"; }
answered
read_again() {
  local slept=0
  if [ "$watch" -eq 0 ]; then exit "$1"; fi
  limit_slept $((limit - (SECONDS - started))) || slept=$?
  case "$slept" in
    0) return 0 ;;
    2) limit_clear
      echo "GitHub's limit resets past the watch's own limit of $limit s, with the checks not settled" >&2
      exit 8 ;;
  esac
  missed=$((missed + 1))
  if [ "$missed" -ge "$failed_reads" ]; then
    [ ! -s "$GH_READ_DROPS" ] || echo "network: $missed reads in a row got no answer" >&2
    exit "$1"
  fi
  if [ $((SECONDS - started + interval)) -gt "$limit" ]; then
    echo "a read failed as the watch reached its limit of $limit s, with the checks not settled" >&2
    exit 8
  fi
  echo "a read failed, $missed in a row: the watch reads again in $interval s, and gives up at $failed_reads" >&2
  sleep "$(limit_pace "$interval")"
}

until repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner); do
  echo "cannot resolve this checkout's repository" >&2
  read_again 2
done
answered
repo="${repo%$'\r'}"
[ -n "$repo" ] ||
  { echo "this checkout's repository resolved to nothing" >&2; exit 2; }

# The head is resolved once and every read names that commit, so a push during a watch is not one list of two
# commits' checks: the caller compares the head it merges with the one printed here.
until oid=$(gh_read pr view "$pr" --repo "$repo" --json headRefOid --jq .headRefOid); do
  echo "cannot read the head of pull request #$pr" >&2
  read_again 3
done
answered
oid="${oid%$'\r'}"
[[ "$oid" =~ ^[0-9a-f]{40}$ ]] ||
  { echo "the head of pull request #$pr did not arrive as a commit" >&2; exit 3; }
echo "the checks of $oid" >&2

# 1 once any check failed, whatever is still running, as `--fail-fast` has it; 8 while one is pending or none is
# reported, since a head with no check yet is one whose workflows have not started, never one that passed.
verdict() {
  printf '%s\n' "$1" | jq -r '
    if any(.[]; .state != "success" and .state != "skipped" and .state != "neutral" and .state != "pending") then 1
    elif length == 0 or any(.[]; .state == "pending") then 8 else 0 end' | tr -d '\r'
}

# `merge_state`: the pull request's `mergeable` and `mergeStateStatus`, space-separated, read again on every pass
# of a watch, since `main` can move under the pull request while it waits.
merge_state() {
  local state
  state=$(gh_read pr view "$pr" --repo "$repo" --json mergeable,mergeStateStatus \
            --jq '.mergeable + " " + .mergeStateStatus') ||
    { echo "cannot read the mergeability of pull request #$pr" >&2; exit 3; }
  state="${state%$'\r'}"
  [[ "$state" =~ ^[A-Z_]+\ [A-Z_]+$ ]] ||
    { echo "the mergeability of pull request #$pr did not arrive as the JSON expected" >&2; exit 3; }
  printf '%s' "$state"
}

# `pr_workflows`: the workflow files of this checkout that run on `pull_request`, for the line that says none
# started. A watch runs from the pull request's own checkout, so these are the head's.
pr_workflows() {
  local root f names=""
  root=$(git rev-parse --show-toplevel 2> /dev/null) || root=.
  for f in "$root"/.github/workflows/*.yml "$root"/.github/workflows/*.yaml; do
    [ -f "$f" ] && grep -qE '(^|[[:space:][,])pull_request([[:space:]:,]|\]|$)' "$f" && names="$names ${f##*/}"
  done
  names="${names# }"
  printf '%s' "${names:-none under .github/workflows names it}"
}

last="{}"
quiet=0
blocked=0
unjudged=0
while :; do
  if [ "$watch" -eq 1 ]; then
    state=$(merge_state) || { read_again "$?"; continue; }
    case "$state" in
      CONFLICTING\ *|*\ DIRTY)
        echo "pull request #$pr is in conflict with its base ($state), so its checks never start:" \
          "rebase the branch on main" >&2
        exit 5 ;;
    esac
  fi
  checks=$(actions_reading "$repo" "$oid") || { read_again "$?"; continue; }
  # An app may answer before any workflow starts, so its checks alone are still a head with none reported.
  if [ "${checks//$'\r'/}" != "[]" ]; then
    others=$(app_checks "$repo" "$oid") || { read_again "$?"; continue; }
    checks=$(printf '%s\n%s\n' "$checks" "$others" | jq -s 'add | sort_by(.name)')
  fi
  answered
  checks=$(counted "$checks" "$last")
  last=$(stuck_reads_of "$checks")
  code=$(verdict "$checks")
  [[ "$code" =~ ^[018]$ ]] || { echo "the checks of $oid did not reduce to a verdict" >&2; exit 3; }
  if [ "$watch" -eq 0 ]; then
    if [ "$code" -eq 8 ] && settles_more "$checks"; then sleep "$STUCK_REREAD"; continue; fi
    break
  fi
  # GitHub may hold the merge on a check this reading counted. A merge state read before the checks settled can be
  # behind them, so that too has to stand.
  if [ "$code" -eq 0 ] && [ "${state#* }" = BLOCKED ] && [ "$(printf '%s\n' "$checks" | jq 'any(.[]; .counted)' |
       tr -d '\r')" = true ]; then
    blocked=$((blocked + 1))
    if [ "$blocked" -lt "$held_reads" ]; then sleep "$(limit_pace "$interval")"; continue; fi
    code=7
  fi
  if [ "$code" -eq 8 ] &&
     [ "$(only_stuck "$checks" ".stuck != null and .stuck.as == null and .reads >= $held_reads")" = true ]
  then code=7; fi
  if [ "$rerun" -eq 1 ] && [ "$code" -eq 1 ]; then
    code=0
    rerun_runner "$repo" "$pr" "$oid" "$checks" $((limit - (SECONDS - started))) || code=$?
    if [ "$code" -eq 3 ]; then
      # Counted apart: each pass reads the checks first, whose answer starts the watch's own count over.
      [ -e "$LIMIT_MARK" ] || unjudged=$((unjudged + 1))
      missed=$((unjudged - 1))
      read_again 3
      continue
    fi
    # A read it can do without may have met the limit, which is not why the watch ends.
    limit_clear
    unjudged=0
    [ "$code" -eq 0 ] || break
    code=8
  fi
  [ "$code" -eq 8 ] || break
  if [ "${checks//$'\r'/}" = "[]" ] && [ "${state%% *}" = MERGEABLE ]; then quiet=$((quiet + 1)); else quiet=0; fi
  if [ "$quiet" -ge "$quiet_passes" ]; then
    echo "no check was reported on $oid in $quiet passes though pull request #$pr is mergeable:" \
      "its workflows on pull_request never started ($(pr_workflows))" >&2
    exit 6
  fi
  if [ $((SECONDS - started + interval)) -gt "$limit" ]; then
    echo "the checks of $oid were still pending after $limit s" >&2
    break
  fi
  sleep "$(limit_pace "$interval")"
done
if [ "$whose" -eq 1 ] && [ "$code" -eq 1 ]; then
  code=0
  whose_red "$repo" "$pr" "$oid" "$checks" || code=$?
fi
# What was counted is said on every exit, and on 7 what held the wait too, with the rerun that gives a job a new
# record.
printf '%s\n' "$checks" | jq -r --argjson code "$code" '.[]
  | if .counted then "\(.name) is counted as \(.state), its conclusion: GitHub leaves \(.what) unfinished"
      + (if $code == 7 then ", and still holds the merge (BLOCKED)" else "" end)
    elif $code == 7 and .stuck then "\(.name) is stuck: GitHub leaves \(.what) unfinished, and \(.stuck.why)"
    else empty end' | tr -d '\r' >&2
if [ "$code" -eq 7 ]; then
  echo "nothing here settles that: rerunning the job by its number gives it a new record" >&2
fi
printf '%s\n' "$checks" | jq -r '.[] | [.name, .state] | @tsv' | tr -d '\r'
exit "$code"
