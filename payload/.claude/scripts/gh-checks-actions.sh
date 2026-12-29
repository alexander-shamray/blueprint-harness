# Sourced by the helpers that read a commit's checks, never run: the read through the Actions jobs and the commit
# statuses, which a fine-grained token may make in a private repository too, and that of other apps' check runs, which
# it may not. It sources gh-read-bound.sh, so each read is bounded. Why the jobs stand in for check runs is
# docs/commands/ship.md's (*Step 6: the wait*).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

# What GitHub answers a fine-grained token that asks for check runs, over REST and over GraphQL alike.
READ_REFUSAL='Resource not accessible by personal access token'

# `token_refused <file>`: whether the stderr a failed read left in the file is that refusal, and not a failure of
# another kind, which no caller answers by reading elsewhere.
token_refused() { grep -qF "$READ_REFUSAL" "$1" 2> /dev/null; }

ACTIONS_KNOWN='def known: if . == "success" or . == "skipped" or . == "neutral" or . == "failure" or . == "cancelled"
  or . == "timed_out" or . == "action_required" or . == "startup_failure" or . == "stale" or . == "error"
  or . == "pending" then . else error("state") end;
  def settled: if .status != "completed" or (.conclusion // "") == "" then "pending" else .conclusion end | known;
  def passing: . == "success" or . == "skipped" or . == "neutral";'

# Whether a workflow run's head is in `$repo` itself. A fork's pull request at the same commit runs under the same
# workflow and event, so it would answer for this repository's own; a deleted fork's run names no repository.
ACTIONS_OWN='def own($repo): (.head_repository.full_name // "" | ascii_downcase) == ($repo | ascii_downcase);'

# `commit_runs <repo> <oid>`: every workflow run at the commit, a fork's too, as the listing's pages; or a non-zero return
# with one line on stderr: 3 a read that did not arrive as the JSON expected, 4 one short of GitHub's count.
commit_runs() {
  local listed whole
  listed=$(gh_read api "repos/$1/actions/runs?head_sha=$2&per_page=100" --paginate) ||
    { echo "cannot read the workflow runs of $2" >&2; return 3; }
  whole=$(printf '%s\n' "$listed" | jq -s '
    if length == 0 or any(.[]; type != "object" or (.total_count | type) != "number"
                               or (.workflow_runs | type) != "array")
    then error("shape") else .[0].total_count == ([.[].workflow_runs[]] | length) end' 2> /dev/null | tr -d '\r') ||
    { echo "the workflow runs of $2 did not arrive as the JSON expected" >&2; return 3; }
  [ "$whole" = true ] ||
    { echo "the workflow runs of $2 are short of the count GitHub gave, so the listing may be cut" >&2; return 4; }
  printf '%s\n' "$listed"
}

# A stuck job is one GitHub leaves unsettled though it is over: it holds a conclusion or a `completed_at`, or its run
# has completed. `stuck($run)` is null for any other, and else `{as, why}`: `as` the conclusion it may be counted as,
# a failing one as it stands and a passing one only once its run completed and passed too, or null where nothing says
# how it ended, which `why` words. Why a conclusion and not a rerun: docs/commands/ship.md, *Step 6: the wait*.
ACTIONS_STUCK='def stuck($run): (.conclusion // "") as $end
  | if settled != "pending" then null
    elif $end != "" and (($end | known | passing | not) or ($run.state | passing)) then {as: $end, why: null}
    elif $end != "" and $run.state == "pending" then {as: null, why: "its run has not completed"}
    elif $end != "" then {as: null, why: "its run ended \($run.state)"}
    elif (.completed_at // "") != "" or $run.state != "pending" then {as: null, why: "it holds no conclusion"}
    else null end;'

# A rollup holds every run's check runs on the head, so a cancelled run a newer one superseded leaves its check beside
# the newer one's. A judge of a rollup reads each check's newest, by workflow and name: one still going if any is, and
# one left unfinished with a conclusion is not, else the one started last. Only a rollup check run carries `startedAt`;
# `actions_rollup`'s are each workflow's newest already, and two of one name are two workflows' checks.
# `uncounted` first drops a cancelled duplicate, the rule in docs/commands/deps.md, *Green is settled green*.
ROLLUP_NEWEST='def rollup_run: type == "object" and .__typename == "CheckRun" and has("startedAt");
  def rollup_id: [.detailsUrl // "" | tostring | match("/actions/runs/([0-9]+)").captures[0].string | tonumber] | first;
  def own_runs($foreign): map(select((rollup_run and (rollup_id as $id | any($foreign[]; . == $id))) | not));
  def covers($name): . == $name or startswith($name + " / ") or startswith($name + " (");
  def uncounted: . as $all
    | ([ $all[] | select(rollup_run and (.workflowName // "") != "" and rollup_id != null) ]
       | group_by([.workflowName, rollup_id])
       | map({flow: .[0].workflowName, id: (.[0] | rollup_id), names: map(.name | tostring),
              cut: any(.[]; .conclusion == "CANCELLED")})) as $runs
    | $all | map(select(
        (rollup_run and (.conclusion // "" | . == "CANCELLED" or . == "SKIPPED" or . == "NEUTRAL" or . == "SUCCESS")
         and ((.name | tostring) as $name | .workflowName as $flow | rollup_id as $id
              | any($runs[]; .flow == $flow and .id == $id and .cut)
                and any($runs[]; .flow == $flow and .id != $id and (.id > $id or (.cut | not))
                                 and (($name | contains("${{")) or any(.names[]; covers($name)))))) | not));
  def newest: uncounted as $all
    | ([ $all[] | select(rollup_run) ] | group_by([.name, (.workflowName // "")])
       | map(max_by([(.status != "COMPLETED" and (.conclusion // "") == ""),
                                                                           (.startedAt // "")])))
      + [ $all[] | select(rollup_run | not) ];'

# `foreign_runs <repo> <oid> <rollup>`: the ids of the commit's runs whose head is in another repository, as one array;
# `[]`, unread, where the rollup holds no check of a run. A rollup says no run's repository, so its reader drops these
# first, with `own_runs`.
foreign_runs() {
  local listed
  [ "$(printf '%s\n' "$3" | jq "$ROLLUP_NEWEST"'any(.[]?; rollup_run and rollup_id != null)' 2> /dev/null |
       tr -d '\r')" = true ] || { echo "[]"; return 0; }
  listed=$(commit_runs "$1" "$2") || return "$?"
  printf '%s\n' "$listed" | jq -sc --arg repo "$1" "$ACTIONS_OWN"'[.[].workflow_runs[] | select(own($repo) | not) | .id]'
}

# `actions_reading <repo> <oid>`: every check of the commit as `[{name, state, key, what, stuck}]` on stdout, sorted by
# name, in pr-dependabot-list.sh's vocabulary; or a non-zero return with one line on stderr: 3 a read that did not
# arrive as the JSON expected or jobs short of their count, 4 the workflow runs short of GitHub's count, or none of the
# repository's own listed beside statuses that all pass. A stuck check is `pending` here: `key` and `what` name its job
# and run, so a caller that reads again can count it.
actions_reading() {
  local repo="$1" oid="$2" runs kept id jobs one status from_status all=""
  runs=$(commit_runs "$repo" "$oid") || return "$?"
  # A workflow run again for the same head and event, as the gates are on a description edit, answers for the
  # newest run alone, which is the one GitHub requires. A caller that sets DUPLICATES_YIELD takes the newest that was
  # not cancelled instead, where there is one: the Dependabot reads, which ask GitHub for a CLEAN merge state too. A
  # cancelled run newer than that one is a `duplicate`, of which only the failed and the unsettled jobs count.
  kept=$(printf '%s\n' "$runs" | jq -s --arg yield "${DUPLICATES_YIELD:-}" --arg repo "$repo" \
           "$ACTIONS_KNOWN$ACTIONS_OWN"'
      { runs: ([.[].workflow_runs[] | select(own($repo))] | group_by([.workflow_id, .event])
               | map(max_by([($yield != "" and settled != "cancelled"), .run_number]) as $kept
                     | ($kept | .duplicate = false),
                       (.[] | select(.run_number > $kept.run_number) | .duplicate = true))
               | map({id, name: (.name // "workflow"), state: settled, duplicate})) }' 2> /dev/null) ||
    { echo "the workflow runs of $oid did not arrive as the JSON expected" >&2; return 3; }
  while IFS= read -r id; do
    id="${id%$'\r'}"
    [ -n "$id" ] || continue
    jobs=$(gh_read api "repos/$repo/actions/runs/$id/jobs?per_page=100" --paginate) ||
      { echo "cannot read the jobs of run $id" >&2; return 3; }
    # A run with no job yet, queued or failed at start-up, answers under its own name, so it is never a check
    # that is simply absent; and a run still going is pending under that name though every job listed so far
    # has settled, since a job that waits on another is listed only once it starts.
    one=$(printf '%s\n' "$jobs" | jq -s --argjson run "$(printf '%s\n' "$kept" | jq --argjson id "$id" \
            '.runs[] | select(.id == $id)')" "$ACTIONS_KNOWN$ACTIONS_STUCK"'
      if length == 0 or any(.[]; type != "object" or (.total_count | type) != "number" or (.jobs | type) != "array")
      then error("shape") else . end
      | if .[0].total_count != ([.[].jobs[]] | length) then error("cut") else . end
      | [ .[].jobs[] | {name, state: settled, key: "job \(.id)", what: "job \(.id) of run \($run.id)",
                        stuck: stuck($run)} ]
      | if $run.duplicate then map(select(.state != "cancelled" and (.state | passing | not)))
        elif length == 0 then [ {name: $run.name, state: $run.state} ]
        elif $run.state == "pending" then . + [ {name: $run.name, state: "pending", key: "run \($run.id)",
          what: "run \($run.id)",
          stuck: (if any(.[]; .state == "pending" and .stuck == null) then null
                  else {as: null, why: "every job it lists is over"} end)} ] else . end' 2> /dev/null) ||
      { echo "the jobs of run $id did not arrive whole, as the JSON expected" >&2; return 3; }
    all="$all$one"$'\n'
  done < <(printf '%s\n' "$kept" | jq '.runs[].id')
  status=$(gh_read api "repos/$repo/commits/$oid/status?per_page=100" --paginate) ||
    { echo "cannot read the statuses of $oid" >&2; return 3; }
  from_status=$(printf '%s\n' "$status" | jq -s "$ACTIONS_KNOWN"'
    if length == 0 or any(.[]; type != "object" or (.statuses | type) != "array") then error("shape") else . end
    | [ .[].statuses[] | {name: .context, state: (.state | known), url: (.target_url // "")} ]' 2> /dev/null) ||
    { echo "the statuses of $oid did not arrive as the JSON expected" >&2; return 3; }
  # GitHub can list 0 of 0 runs for a head whose jobs still run, so passing statuses alone would call it green.
  if [ -z "$all" ] && [ "$(printf '%s\n' "$from_status" | jq "$ACTIONS_KNOWN"'
       length > 0 and all(.[]; .state | passing)' | tr -d '\r')" = true ]; then
    echo "no workflow run of $oid in $repo itself is listed, though its statuses all pass, so the listing may be cut" >&2
    return 4
  fi
  printf '%s%s\n' "$all" "$from_status" | jq -s 'add | sort_by(.name)'
}

# A stuck check is counted by its conclusion once this many reads in a row found it so, since a job just finishing
# shows the same for a moment; both are the suites' to shorten.
STUCK_READS="${PR_CHECKS_STUCK_READS:-3}"
STUCK_REREAD="${PR_CHECKS_REREAD_SECONDS:-20}"

# `counted <checks> <last>`: the checks with each stuck one's reads in a row, `reads`, carried from the reading before,
# `last`, and one read often enough settled as the conclusion it may be counted as, marked `counted`.
counted() {
  printf '%s\n' "$1" | jq --argjson last "$2" --argjson reads "$STUCK_READS" '
    map(if .stuck == null then . else .reads = ($last[.key] // 0) + 1
        | if .stuck.as != null and .reads >= $reads then .state = .stuck.as | .counted = true else . end end)'
}

# `stuck_reads_of <checks>`: each stuck check's reads in a row, for the reading after.
stuck_reads_of() { printf '%s\n' "$1" | jq -c '[.[] | select(.reads) | {key, value: .reads}] | from_entries'; }

# `only_stuck <checks> <test>`: whether something is pending and each such check passes the jq test.
only_stuck() {
  printf '%s\n' "$1" | jq '[.[] | select(.state == "pending")] | length > 0 and all(.[]; '"$2"')' | tr -d '\r'
}

# `settles_more <checks>`: whether another reading can change what a caller does: a stuck failing check is still to be
# counted, which fails the head whatever else is pending, or a stuck check that can be is all that is.
settles_more() {
  [ "$(printf '%s\n' "$1" | jq "$ACTIONS_KNOWN"'[.[] | select(.state == "pending") | .stuck.as]
    | any(.[]; . != null and (passing | not)) or (length > 0 and all(.[]; . != null))' | tr -d '\r')" = true ]
}

# `settled_reading <repo> <oid>`: `actions_reading` with each stuck job it can settle settled, read once alone past
# `SETTLE_UNTIL`, the script's own second at which a caller that reads many heads settles no more of them.
settled_reading() {
  local checks last="{}"
  while :; do
    checks=$(actions_reading "$1" "$2") || return "$?"
    checks=$(counted "$checks" "$last")
    [ "$SECONDS" -lt "${SETTLE_UNTIL:-$((SECONDS + 1))}" ] && settles_more "$checks" || break
    last=$(stuck_reads_of "$checks")
    sleep "$STUCK_REREAD"
  done
  printf '%s\n' "$checks"
}

# A rollup or a listing of check runs says no run's state, so a job of one left unfinished with a conclusion is settled
# from that reading. `ended_job` is such a check run's job id, which its `detailsUrl` ends in, or null for any other;
# `settle($jobs)` gives it the state `settled_jobs` found, and leaves every other check as it came.
ROLLUP_ENDED='def ended_job: if type == "object" and .__typename == "CheckRun" and .status != "COMPLETED"
    and (.conclusion // "") != ""
    then [.detailsUrl // "" | tostring | match("/actions/runs/[0-9]+/job/([0-9]+)$").captures[0].string] | first
    else null end;
  def settle($jobs): (ended_job // "" | $jobs[.]) as $state
    | if $state != null then .status = "COMPLETED" | .conclusion = ($state | ascii_upcase) else . end;'

# `settled_jobs <repo> <oid>`: the state of each stuck job `settled_reading` settled, by job id, as one object.
settled_jobs() {
  local checks
  checks=$(settled_reading "$1" "$2") || return "$?"
  printf '%s\n' "$checks" |
    jq -c '[.[] | select(.counted) | {key: (.key | ltrimstr("job ")), value: .state}] | from_entries'
}

# `actions_checks <repo> <oid>`: `settled_reading` as `[{name, state}]` alone.
actions_checks() {
  local checks
  checks=$(settled_reading "$1" "$2") || return "$?"
  printf '%s\n' "$checks" | jq 'map({name, state})'
}

# `app_checks <repo> <oid>`: the check runs another app than Actions posted on the commit, such as code scanning's
# verdict, in `actions_reading`'s shape, each name's newest; `[]` where the token is refused check runs. No run says
# such a check is over, so one left with a passing conclusion is stuck and never counted.
app_checks() {
  local repo="$1" oid="$2" refusal rows rc=0 cut
  refusal=$(mktemp)
  rows=$(gh_read api "repos/$repo/commits/$oid/check-runs?per_page=100" --paginate 2> "$refusal") || rc=$?
  if [ "$rc" -ne 0 ]; then
    if token_refused "$refusal"; then rm -f "$refusal"; echo "[]"; return 0; fi
    cat "$refusal" >&2
    rm -f "$refusal"
    echo "cannot read the check runs of $oid" >&2
    return 3
  fi
  rm -f "$refusal"
  rows=$(printf '%s\n' "$rows" | jq -s "$ACTIONS_KNOWN$ACTIONS_STUCK"'
    if length == 0 or any(.[]; type != "object" or (.total_count | type) != "number"
                               or (.check_runs | type) != "array")
    then error("shape") else . end
    | { total: .[0].total_count, seen: ([.[].check_runs[]] | length),
        checks: [ [.[].check_runs[]] | map(select(.app.slug != "github-actions"))
                  | group_by([.app.slug, .name])[] | max_by([(settled == "pending"), (.started_at // "")])
                  | {name, state: settled, key: "check run \(.id)",
                     what: "check run \(.id) of \(.app.slug // "an app")",
                     stuck: (stuck({state: "pending"})
                             | if . != null and .as == null then .why = "no run says it is over" else . end)} ] }
    ' 2> /dev/null) ||
    { echo "the check runs of $oid did not arrive as the JSON expected" >&2; return 3; }
  cut=$(printf '%s\n' "$rows" | jq '.total != .seen' | tr -d '\r')
  [ "$cut" = false ] ||
    { echo "the check runs of $oid are short of the count GitHub gave, so the listing may be cut" >&2; return 4; }
  printf '%s\n' "$rows" | jq .checks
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
