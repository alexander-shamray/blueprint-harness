#!/usr/bin/env bash
# Read the checks on a pull request's head as `name<TAB>state` lines, from the Actions jobs and the commit statuses:
# /ship step 6's wait where `gh pr checks` is refused. That read is check runs, which a fine-grained token has no
# permission for in a private repository; the jobs are the same checks under the Actions permission.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

# Exit 0 is every check settled and none failed, 1 one failed, 8 one pending or none reported, as `gh pr checks`
# answers; 2 is an argument or an unresolved repository, 3 a read not the JSON expected or jobs short of
# their count, 4 the workflow runs short of GitHub's count.
usage() { echo "usage: pr-checks.sh <pr-number> [--watch]" >&2; exit 2; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number" >&2; exit 2; }
watch=0
if [ "$#" -eq 2 ]; then [ "$2" = "--watch" ] || usage; watch=1; fi
# A watch polls no more often than /ship's own, and gives up rather than hold a session for ever on a head whose
# workflow never starts; both are the suite's to shorten.
interval="${PR_CHECKS_INTERVAL_SECONDS:-60}"
limit="${PR_CHECKS_WATCH_SECONDS:-3600}"

repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
  { echo "cannot resolve this checkout's repository" >&2; exit 2; }
repo="${repo%$'\r'}"
[ -n "$repo" ] ||
  { echo "this checkout's repository resolved to nothing" >&2; exit 2; }

# The head is resolved once and every read names that commit, so a push during a watch is not one list of two
# commits' checks: the caller compares the head it merges with the one printed here.
oid=$(gh_read pr view "$pr" --repo "$repo" --json headRefOid --jq .headRefOid) ||
  { echo "cannot read the head of pull request #$pr" >&2; exit 3; }
oid="${oid%$'\r'}"
[[ "$oid" =~ ^[0-9a-f]{40}$ ]] ||
  { echo "the head of pull request #$pr did not arrive as a commit" >&2; exit 3; }
echo "the checks of $oid" >&2

KNOWN='def known: if . == "success" or . == "skipped" or . == "neutral" or . == "failure" or . == "cancelled"
  or . == "timed_out" or . == "action_required" or . == "startup_failure" or . == "stale" or . == "error"
  or . == "pending" then . else error("state") end;
  def settled: if .status != "completed" or (.conclusion // "") == "" then "pending" else .conclusion end | known;'

# One pass: every check of the head, printed to stdout, or a non-zero return with its line on stderr.
read_checks() {
  local runs kept cut id jobs one status from_status all=""
  runs=$(gh_read api "repos/$repo/actions/runs?head_sha=$oid&per_page=100" --paginate) ||
    { echo "cannot read the workflow runs of $oid" >&2; return 3; }
  # A workflow run again for the same head and event, as the gates are on a description edit, answers for the
  # newest run alone, which is the one GitHub requires.
  kept=$(printf '%s\n' "$runs" | jq -s "$KNOWN"'
    if length == 0 or any(.[]; type != "object" or (.total_count | type) != "number"
                               or (.workflow_runs | type) != "array")
    then error("shape") else . end
    | { total: .[0].total_count, seen: ([.[].workflow_runs[]] | length),
        runs: ([.[].workflow_runs[]] | group_by([.workflow_id, .event]) | map(max_by(.run_number))
               | map({id, name: (.name // "workflow"), state: settled})) }' 2> /dev/null) ||
    { echo "the workflow runs of $oid did not arrive as the JSON expected" >&2; return 3; }
  cut=$(printf '%s\n' "$kept" | jq '.total != .seen' | tr -d '\r')
  [ "$cut" = false ] ||
    { echo "the workflow runs of $oid are short of the count GitHub gave, so the listing may be cut" >&2; return 4; }
  while IFS= read -r id; do
    id="${id%$'\r'}"
    [ -n "$id" ] || continue
    jobs=$(gh_read api "repos/$repo/actions/runs/$id/jobs?per_page=100" --paginate) ||
      { echo "cannot read the jobs of run $id" >&2; return 3; }
    # A run with no job yet, queued or failed at start-up, answers under its own name, so it is never a check
    # that is simply absent; and a run still going is pending under that name though every job listed so far
    # has settled, since a job that waits on another is listed only once it starts.
    one=$(printf '%s\n' "$jobs" | jq -s --argjson run "$(printf '%s\n' "$kept" | jq --argjson id "$id" \
            '.runs[] | select(.id == $id)')" "$KNOWN"'
      if length == 0 or any(.[]; type != "object" or (.total_count | type) != "number" or (.jobs | type) != "array")
      then error("shape") else . end
      | if .[0].total_count != ([.[].jobs[]] | length) then error("cut") else . end
      | [ .[].jobs[] | {name, state: settled} ]
      | if length == 0 then [ {name: $run.name, state: $run.state} ]
        elif $run.state == "pending" then . + [ {name: $run.name, state: "pending"} ] else . end' 2> /dev/null) ||
      { echo "the jobs of run $id did not arrive whole, as the JSON expected" >&2; return 3; }
    all="$all$one"$'\n'
  done < <(printf '%s\n' "$kept" | jq '.runs[].id')
  status=$(gh_read api "repos/$repo/commits/$oid/status?per_page=100" --paginate) ||
    { echo "cannot read the statuses of $oid" >&2; return 3; }
  from_status=$(printf '%s\n' "$status" | jq -s "$KNOWN"'
    if length == 0 or any(.[]; type != "object" or (.statuses | type) != "array") then error("shape") else . end
    | [ .[].statuses[] | {name: .context, state: (.state | known)} ]' 2> /dev/null) ||
    { echo "the statuses of $oid did not arrive as the JSON expected" >&2; return 3; }
  printf '%s%s\n' "$all" "$from_status" | jq -s 'add | sort_by(.name)'
}

# 1 once any check failed, whatever is still running, as `--fail-fast` has it; 8 while one is pending or none is
# reported, since a head with no check yet is one whose workflows have not started, never one that passed.
verdict() {
  printf '%s\n' "$1" | jq -r '
    if any(.[]; .state != "success" and .state != "skipped" and .state != "neutral" and .state != "pending") then 1
    elif length == 0 or any(.[]; .state == "pending") then 8 else 0 end' | tr -d '\r'
}

started=$SECONDS
while :; do
  rc=0
  checks=$(read_checks) || rc=$?
  [ "$rc" -eq 0 ] || exit "$rc"
  code=$(verdict "$checks")
  [[ "$code" =~ ^[018]$ ]] || { echo "the checks of $oid did not reduce to a verdict" >&2; exit 3; }
  if [ "$code" -ne 8 ] || [ "$watch" -eq 0 ]; then break; fi
  if [ $((SECONDS - started + interval)) -gt "$limit" ]; then
    echo "the checks of $oid were still pending after $limit s" >&2
    break
  fi
  sleep "$interval"
done
printf '%s\n' "$checks" | jq -r '.[] | [.name, .state] | @tsv' | tr -d '\r'
exit "$code"
