# Sourced by the helpers that read a commit's checks, never run: the read through the Actions jobs and the commit
# statuses, for a repository whose check runs a fine-grained token cannot read. It sources gh-read-bound.sh, so each
# read is bounded. Why the jobs stand in for check runs is docs/commands/ship.md's (*Step 6: the wait*).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

# What GitHub answers a fine-grained token that asks for check runs, over REST and over GraphQL alike.
READ_REFUSAL='Resource not accessible by personal access token'

# `token_refused <file>`: whether the stderr a failed read left in the file is that refusal, and not a failure of
# another kind, which no caller answers by reading elsewhere.
token_refused() { grep -qF "$READ_REFUSAL" "$1" 2> /dev/null; }

ACTIONS_KNOWN='def known: if . == "success" or . == "skipped" or . == "neutral" or . == "failure" or . == "cancelled"
  or . == "timed_out" or . == "action_required" or . == "startup_failure" or . == "stale" or . == "error"
  or . == "pending" then . else error("state") end;
  def settled: if .status != "completed" or (.conclusion // "") == "" then "pending" else .conclusion end | known;'

# A rollup holds every run's check runs on the head, so a run that a newer one superseded and cancelled, as Gates'
# concurrency group does on a label or a description edit, leaves its cancelled check beside the newer one's. A
# judge of a rollup reads each check's newest, by workflow and name: one still going if any is, else the one
# started last. Only a rollup check run carries `startedAt`; `actions_rollup`'s are each workflow's newest already,
# and two of its jobs of one name in two workflows are two checks.
ROLLUP_NEWEST='def rollup_run: type == "object" and .__typename == "CheckRun" and has("startedAt");
  def newest: . as $all
    | ([ $all[] | select(rollup_run) ] | group_by([.name, (.workflowName // "")])
       | map(max_by([(.status != "COMPLETED"), (.startedAt // "")])))
      + [ $all[] | select(rollup_run | not) ];'

# `actions_checks <repo> <oid>`: every check of the commit as `[{name, state}]` on stdout, sorted by name, in
# pr-dependabot-list.sh's vocabulary; or a non-zero return with one line on stderr: 3 a read that did not arrive
# as the JSON expected or jobs short of their count, 4 the workflow runs short of GitHub's count.
actions_checks() {
  local repo="$1" oid="$2" runs kept cut id jobs one status from_status all=""
  runs=$(gh_read api "repos/$repo/actions/runs?head_sha=$oid&per_page=100" --paginate) ||
    { echo "cannot read the workflow runs of $oid" >&2; return 3; }
  # A workflow run again for the same head and event, as the gates are on a description edit, answers for the
  # newest run alone, which is the one GitHub requires.
  kept=$(printf '%s\n' "$runs" | jq -s "$ACTIONS_KNOWN"'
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
            '.runs[] | select(.id == $id)')" "$ACTIONS_KNOWN"'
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
  from_status=$(printf '%s\n' "$status" | jq -s "$ACTIONS_KNOWN"'
    if length == 0 or any(.[]; type != "object" or (.statuses | type) != "array") then error("shape") else . end
    | [ .[].statuses[] | {name: .context, state: (.state | known)} ]' 2> /dev/null) ||
    { echo "the statuses of $oid did not arrive as the JSON expected" >&2; return 3; }
  printf '%s%s\n' "$all" "$from_status" | jq -s 'add | sort_by(.name)'
}

# `actions_rollup <repo> <oid>`: the same checks in the shape `statusCheckRollup` gives, each a `CheckRun`, so a
# caller that judges a rollup judges these with the program it has.
actions_rollup() {
  local checks
  checks=$(actions_checks "$1" "$2") || return "$?"
  printf '%s\n' "$checks" | jq '[ .[] | { __typename: "CheckRun", name,
    status: (if .state == "pending" then "IN_PROGRESS" else "COMPLETED" end),
    conclusion: (if .state == "pending" then null else .state | ascii_upcase end) } ]'
}
