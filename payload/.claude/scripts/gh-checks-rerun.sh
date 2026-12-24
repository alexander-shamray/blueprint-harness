# Sourced by pr-checks.sh for its `--rerun`, never run: whether a red head is red for the runner or the network alone, by
# the steps GitHub records, and the bounded rerun of such a head. It writes two things, `gh run rerun` and a comment on
# the flaky tests tracker. Why each rule is so: docs/commands/ship.md, *Step 6: the runner*.

# How often one head is rerun, whoever asked: GitHub's own record of each run's attempts is the count.
RERUN_TRIES=2
# Seconds after the last red run ended before each try. Each stays well under the 15 minutes past which hang_watch.py
# ends a wait whose runs are all over, and the first above RERUN_APART, or two tries would be counted as one.
RERUN_PAUSES="${PR_CHECKS_RERUN_PAUSES:-300 600}"
# One try starts several runs within seconds of each other; attempts further apart than this are two.
RERUN_APART=240

# The steps GitHub adds itself before a job's own. The target's `runner_steps` name the rest.
RUNNER_STEPS='["Set up job", "Initialize containers"]'

# `judged($named)` is one red job as `{name, conclusion, step}`, `step` the runner's it ended at, or null where the red
# is the change's: a step of a job's own failed, or was the first that did not pass. What follows a cancelled step was
# never run. A job no runner took holds no step.
RERUN_JUDGE='def failing: . == "failure" or . == "timed_out" or . == "cancelled";
  def runners($named): .name as $name
    | any($named[]; . as $one | if endswith("*") then $name | startswith($one[:-1]) else . == $name end);
  def judged($named): [.steps[]?] as $steps | ([$steps[] | select(.conclusion // "" | failing)] | first) as $ended
    | {name, conclusion, step: (if ($steps | length) == 0 then "no runner took it"
        elif $ended != null and ($ended | runners($named))
             and all($steps[]; .conclusion != "failure" and .conclusion != "timed_out" or runners($named))
        then $ended.name else null end)};'

# `runner_steps`: GitHub's own steps and the target's, read from `main`, so a pull request names none for itself.
runner_steps() {
  local named
  named=$(git show "origin/main:./$(git rev-parse --show-cdup 2> /dev/null).harness/config.json" 2> /dev/null |
            jq -c '[.runner_steps[]? | strings | select(. != "" and . != "*")]' 2> /dev/null) || named="[]"
  jq -nc --argjson own "$RUNNER_STEPS" --argjson named "${named:-[]}" '$own + $named'
}

# `head_runs <repo> <oid>`: each run of the commit as `{id, name, url, path, called, attempt, state, ended, kept}`,
# `kept` the newest of its workflow and event, the one that answers for it.
head_runs() {
  local runs
  runs=$(gh_read api "repos/$1/actions/runs?head_sha=$2&per_page=100" --paginate) ||
    { echo "cannot read the workflow runs of $2" >&2; return 3; }
  printf '%s\n' "$runs" | jq -cs "$ACTIONS_KNOWN"'
    if length == 0 or .[0].total_count != ([.[].workflow_runs[]] | length) then error("cut") else . end
    | [.[].workflow_runs[]] | group_by([.workflow_id, .event])
    | map((max_by(.run_number) | .id) as $newest | .[]
          | {id, name: (.name // "workflow"), url: (.html_url // ""), path: (.path // "" | split("@")[0]),
             called: [.referenced_workflows[]?.path | tostring | split("@")[0]], attempt: (.run_attempt // 1),
             state: settled, ended: (.updated_at // "1970-01-01T00:00:00Z" | fromdateiso8601), kept: (.id == $newest)})
    ' 2> /dev/null || { echo "the workflow runs of $2 did not arrive whole, as the JSON expected" >&2; return 3; }
}

# `tries_made <repo> <runs>`: how many times the head was rerun, by when each later attempt of its runs started.
tries_made() {
  local id last at started=""
  while read -r id last; do
    [ -n "$id" ] || continue
    for ((at = 2; at <= last; at++)); do
      started+=$(gh_read api "repos/$1/actions/runs/$id/attempts/$at" --jq '.run_started_at | fromdateiso8601')$'\n' ||
        { echo "cannot read attempt $at of run $id" >&2; return 3; }
    done
  done < <(printf '%s\n' "$2" | jq -r '.[] | select(.attempt > 1) | "\(.id) \(.attempt)"' | tr -d '\r')
  printf '%s' "$started" | jq -s --argjson apart "$RERUN_APART" 'sort
    | reduce .[] as $at ({n: 0, from: null}; if .from == null or $at - .from >= $apart then {n: (.n + 1), from: $at}
                                             else . end) | .n' | tr -d '\r'
}

# `red_of <repo> <pr> <oid> <runs> <checks>`: the red runs of the head that are over, as `[{id, name, url, state, jobs}]`, every job of
# them the runner's; or 1 with a line on stderr naming what is the change's, and 3 a read that failed. One red of the
# change's own is enough, since that head stays red whatever is rerun.
red_of() {
  local repo="$1" pr="$2" runs="$4" checks="$5" named files id jobs one all="" why
  named=$(runner_steps) || return 3
  files=$(gh_read api "repos/$repo/pulls/$pr/files?per_page=100" --paginate \
            --jq '.[] | .filename, (.previous_filename // empty)') ||
    { echo "cannot read the files of pull request #$pr" >&2; return 3; }
  files=$(printf '%s\n' "$files" | tr -d '\r' | jq -Rnc '[inputs | select(. != "")]')
  while read -r id; do
    [ -n "$id" ] || continue
    jobs=$(gh_read api "repos/$repo/actions/runs/$id/jobs?per_page=100" --paginate) ||
      { echo "cannot read the jobs of run $id" >&2; return 3; }
    # The files on stdin, since a wide pull request's are longer than Windows lets one argument be.
    one=$(printf '%s\n%s\n' "$files" "$jobs" | jq -cs --argjson named "$named" \
            --argjson run "$(printf '%s\n' "$runs" | jq -c --argjson id "$id" '.[] | select(.id == $id)')" \
            "$ACTIONS_KNOWN$RERUN_JUDGE"'
      .[0] as $files | .[1:]
      | if length == 0 or .[0].total_count != ([.[].jobs[]] | length) then error("cut") else . end
      | [.[].jobs[] | select(settled | . != "pending" and (passing | not)) | judged($named)] as $jobs
      | $run + {jobs: $jobs, why:
          (([$files[] | . as $file | select($run.path == $file or any($run.called[]; endswith("/" + $file)))] | first)
             as $edited
           | if $run.path == "" or $edited != null then "the pull request changes its workflow, \($edited // "unnamed")"
             elif ($jobs | length) == 0 and $run.state != "pending" then "run \($run.id) ended \($run.state) with no job that did"
             else [$jobs[] | select(.step == null) | "\(.name) is \(.conclusion) at a step of its own"] | first end)}
      ' 2> /dev/null) || { echo "the jobs of run $id did not arrive whole, as the JSON expected" >&2; return 3; }
    all+="$one"$'\n'
  done < <(printf '%s\n' "$runs" | jq "$ACTIONS_KNOWN"'.[]
             | select(.kept and (.state | passing | not)) | .id' | tr -d '\r')
  # A red check no such job answers for is a status or another app's, which nothing here reruns.
  why=$(printf '%s' "$all" | jq -rs --argjson checks "$checks" "$ACTIONS_KNOWN"'. as $runs
    | [.[].jobs[].name] as $answered
    | ([$runs[] | .why | strings] + [$checks[] | select(.state | . != "pending" and (passing | not))
        | select(.name as $name | any($answered[]; . == $name) | not) | "\(.name) is \(.state), and no failed job is it"])
    | first // empty' | tr -d '\r')
  [ -z "$why" ] || { echo "the red is the change's to answer: $why" >&2; return 1; }
  printf '%s' "$all" | jq -cs 'map(select(.state != "pending"))'
}

# `rerun_said <red>`: one line a red job, for the tracker and for the reason a session ends on.
rerun_said() {
  printf '%s\n' "$1" | jq -r '.[] | . as $run | .jobs[]
    | "\(.name | gsub("[`\\s]+"; " ")) \(.conclusion) at `\(.step | gsub("[`\\s]+"; " "))`, \($run.url)"' | tr -d '\r'
}

# `rerun_track <repo> <pr> <oid> <try> <red>`: the rerun as a comment on the target's flaky tests tracker, as the
# conductor's reruns are. A target with none, or a comment that fails, costs the rerun nothing.
rerun_track() {
  local number
  number=$(gh_read issue list --repo "$1" --state open --label flaky --limit 100 --json number,title,author \
             --jq "[.[] | select((.title | ascii_downcase) == \"flaky tests tracker\"
                                 and (.author.login | ascii_downcase) == (\"${1%%/*}\" | ascii_downcase)) | .number] | min // empty" | tr -d '\r') || number=""
  [ -n "$number" ] || { echo "no flaky tests tracker is open to write the rerun on" >&2; return 0; }
  gh_write issue comment "$number" --repo "$1" --body "Rerun $4 of $RERUN_TRIES for pull request #$2 at ${3:0:7}, by \`/ship\`: each failure below is the runner's or the network's, by the steps GitHub records.

$(rerun_said "$5" | sed 's/^/- /')" > /dev/null || echo "the rerun is not on the flaky tests tracker, #$number" >&2
}

# `rerun_runner <repo> <pr> <oid> <checks> <seconds left>`: a red head answered. 0 is read it again: a run of it still
# goes, or its failed jobs were started once more. 1 is a red of the change's, or a rerun GitHub refused; 9 the runner's
# past its tries, on a line opening `runner:`; 8 no time left for the pause, or a head that moved; 3 a failed read.
rerun_runner() {
  local repo="$1" pr="$2" oid="$3" left="$5" runs red tries pause wait again id state reran="" pauses rc=0
  runs=$(head_runs "$repo" "$oid") || return 3
  red=$(red_of "$repo" "$pr" "$oid" "$runs" "$4") || return "$?"
  # GitHub reruns no run still going, and what it has yet to say may be the change's red.
  [ "$(printf '%s\n' "$runs" | jq 'any(.[]; .kept and .state == "pending")' | tr -d '\r')" = false ] || return 0
  # The reading that called the head red is older than this one, which finds none.
  [ "$red" != "[]" ] || return 0
  tries=$(tries_made "$repo" "$runs") || return 3
  if [ "$tries" -ge "$RERUN_TRIES" ]; then
    echo "runner: $(rerun_said "$red" | tr '\n' ';' | sed 's/;$//; s/;/; /g'), after $tries reruns of $oid" >&2
    return 9
  fi
  read -ra pauses < <(printf '%s\n' "$RERUN_PAUSES")
  pause=${pauses[tries]:-${pauses[0]}}
  wait=$(printf '%s\n' "$red" | jq --argjson pause "$pause" '[(map(.ended) | max) + $pause - now, 0] | max | ceil' |
           tr -d '\r')
  [ "$wait" -le "$left" ] || { echo "the runner failed $oid, and no time is left to rerun it" >&2; return 8; }
  echo "the runner failed and not the change; its jobs are rerun in $wait s:" >&2
  rerun_said "$red" >&2
  sleep "$wait"
  # Read again: the conductor or a person may have started one meanwhile, and a push leaves this head behind.
  again=$(gh_read pr view "$pr" --repo "$repo" --json headRefOid --jq .headRefOid | tr -d '\r') || return 3
  [ "$again" = "$oid" ] || { echo "pull request #$pr moved from $oid to $again" >&2; return 8; }
  again=$(head_runs "$repo" "$oid") || return 3
  [ "$(printf '%s\n%s\n' "$runs" "$again" | jq -s 'map(map([.id, .attempt, .state])) | .[0] == .[1]' | tr -d '\r')" \
    = true ] || return 0
  while read -r id state; do
    if gh_write run rerun "$id" --repo "$repo" --failed > /dev/null; then reran+=" $id"
    # One whose answer was lost may have started, which the next reading shows.
    elif [ "$NETWORK_DROPPED" -eq 1 ]; then reran+=" $id"
    elif [ "$state" = cancelled ] && gh_write run rerun "$id" --repo "$repo" > /dev/null; then reran+=" $id"
    else rc=1; echo "GitHub refused to rerun run $id" >&2; fi
  done < <(printf '%s\n' "$red" | jq -r '.[] | "\(.id) \(.state)"' | tr -d '\r')
  [ -n "$reran" ] || return "$rc"
  echo "rerun$reran, try $((tries + 1)) of $RERUN_TRIES at $oid" >&2
  rerun_track "$repo" "$pr" "$oid" "$((tries + 1))" "$red"
  return 0
}
