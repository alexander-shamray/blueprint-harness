# Sourced by pr-checks.sh for its `--rerun`, never run: whether a red head is red for the runner or the network alone, by
# the steps GitHub records, and the bounded rerun of such a head. It writes three things: `gh run rerun`, a comment on
# the flaky tests tracker, and an issue for a cause that recurs. Why each rule is so: docs/commands/ship.md, *Step 6:
# the runner*.

# How often one head is rerun, whoever asked: GitHub's own record of each run's attempts is the count.
RERUN_TRIES=2
# Seconds after the last red run ended before each try. Each stays well under the 15 minutes past which hang_watch.py
# ends a wait whose runs are all over, and the first above RERUN_APART, or two tries would be counted as one.
RERUN_PAUSES="${PR_CHECKS_RERUN_PAUSES:-300 600}"
# One try starts several runs within seconds of each other; attempts further apart than this are two.
RERUN_APART=240
# How many reruns within a day, over every pull request, make the step they ended at an issue of its own. Above
# RERUN_TRIES, so one head's bad half hour files nothing. dispatch_board.py knows the issue by its title's opening.
RECURS_TIMES=3
RECURS_TITLE="A runner's failure recurs: "

# The steps GitHub adds itself before a job's own. The target's `runner_steps` name the rest.
RUNNER_STEPS='["Set up job", "Initialize containers"]'

# `judged($named)` is one red job as `{name, conclusion, step}`, `step` the runner's it ended at, or null where the red
# is the change's: a step of a job's own failed, or was the first that did not pass. What follows a cancelled step was
# never run. Where none failed, the job ended at the first step with no conclusion, which is how GitHub leaves the one a
# lost runner was at. A job no runner took holds no step.
RERUN_JUDGE='def failing: . == "failure" or . == "timed_out" or . == "cancelled";
  def runners($named): .name as $name
    | any($named[]; . as $one | if endswith("*") then $name | startswith($one[:-1]) else . == $name end);
  def judged($named): [.steps[]?] as $steps
    | ([$steps[] | select(.conclusion // "" | failing)] + [$steps[] | select(.conclusion == null)] | first) as $ended
    | {name, conclusion, step: (if ($steps | length) == 0 then "no runner took it"
        elif $ended != null and ($ended | runners($named))
             and all($steps[]; .conclusion != "failure" and .conclusion != "timed_out" or runners($named))
        then $ended.name else null end)};'

# `reached($named)` is the step a cancelled job of the change's was at, or null where a step of its own failed too. Only
# such a job may have been cut off at its time limit, where a slow machine stops at whatever step it has come to.
RERUN_REACHED='def reached($named): [.steps[]?] as $steps
  | if .conclusion == "cancelled" and all($steps[]; .conclusion != "failure" and .conclusion != "timed_out" or runners($named))
    then first($steps[] | select(.conclusion == "cancelled" or .conclusion == null) | .name) // null else null end;'

# `runner_steps`: GitHub's own steps and the target's, read from `main`, so a pull request names none for itself.
runner_steps() {
  local named
  named=$(git show "origin/main:./$(git rev-parse --show-cdup 2> /dev/null).harness/config.json" 2> /dev/null |
            jq -c '[.runner_steps[]? | strings | select(. != "" and . != "*")]' 2> /dev/null) || named="[]"
  jq -nc --argjson own "$RUNNER_STEPS" --argjson named "${named:-[]}" '$own + $named'
}

# `head_runs <repo> <oid>`: each run of the commit whose head is in the repository itself, as `{id, name, url, path,
# called, attempt, state, ended, kept}`, `kept` the newest of its workflow and event, the one that answers for it.
head_runs() {
  local runs
  runs=$(gh_read api "repos/$1/actions/runs?head_sha=$2&per_page=100" --paginate) ||
    { echo "cannot read the workflow runs of $2" >&2; return 3; }
  printf '%s\n' "$runs" | jq -cs --arg repo "$1" "$ACTIONS_KNOWN$ACTIONS_OWN"'
    if length == 0 or .[0].total_count != ([.[].workflow_runs[]] | length) then error("cut") else . end
    | [.[].workflow_runs[] | select(own($repo))] | group_by([.workflow_id, .event])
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

# `cut_off <repo> <job>`: whether GitHub's annotation says the job ran past its time limit. 1 is a job a person or a newer
# run cancelled, 4 a token that may not read it, as a fine-grained one in a private repository, and 3 a failed read.
cut_off() {
  local rows refusal rc=0
  refusal=$(mktemp)
  rows=$(gh_read api "repos/$1/check-runs/$2/annotations?per_page=100" --paginate 2> "$refusal") || rc=$?
  if [ "$rc" -ne 0 ]; then
    if token_refused "$refusal"; then rc=4; else
      cat "$refusal" >&2
      echo "cannot read the annotations of job $2" >&2
      rc=3
    fi
  fi
  rm -f -- "${refusal:?}"
  [ "$rc" -eq 0 ] || return "$rc"
  printf '%s\n' "$rows" | jq -es 'add | any(.[]; .message | startswith("The job has exceeded the maximum execution time of "))' \
    > /dev/null 2>&1 || rc=$?
  [ "$rc" -le 1 ] || { echo "the annotations of job $2 did not arrive as the JSON expected" >&2; return 3; }
  return "$rc"
}

# `cuts_why <repo> <runs> <red runs> <named>`: why a job marked `cut` is the change's: it was not cut off at its time
# limit, or a job of an earlier attempt or a replaced run of this head was before it. Nothing where each is the first.
cuts_why() {
  local repo="$1" id name="" cut="" run jobs earlier rc
  while IFS=$'\t' read -r id name; do
    rc=0
    cut_off "$repo" "$id" || rc=$?
    case "$rc" in
      0) cut="$name" ;;
      1) echo "$name is cancelled at a step of its own"; return 0 ;;
      4) echo "$name is cancelled at a step of its own, and this token may not read whether its time limit did it"
        return 0 ;;
      *) return 3 ;;
    esac
  done < <(printf '%s' "$3" | jq -r '.jobs[] | select(.cut) | [.cut, .name] | @tsv' | tr -d '\r')
  [ -n "$cut" ] || return 0
  while read -r run; do
    id=$(printf '%s\n' "$run" | jq .id | tr -d '\r')
    jobs=$(gh_read api "repos/$repo/actions/runs/$id/jobs?filter=all&per_page=100" --paginate) ||
      { echo "cannot read the earlier jobs of run $id" >&2; return 3; }
    earlier=$(printf '%s\n' "$jobs" | jq -rs --argjson run "$run" --argjson named "$4" "$RERUN_JUDGE$RERUN_REACHED"'
      if length == 0 or .[0].total_count != ([.[].jobs[]] | length) then error("cut") else . end
      | .[].jobs[] | select(($run.kept | not) or .run_attempt < $run.attempt)
      | select(judged($named).step == null and reached($named) != null) | [.id, .name] | @tsv' 2> /dev/null |
      tr -d '\r') || { echo "the earlier jobs of run $id did not arrive whole, as the JSON expected" >&2; return 3; }
    while IFS=$'\t' read -r id name; do
      [ -n "$id" ] || continue
      rc=0
      cut_off "$repo" "$id" || rc=$?
      case "$rc" in
        0) echo "$cut is cut off at its time limit, the second cut on this head after $name"; return 0 ;;
        1) ;;
        *) return 3 ;;
      esac
    done < <(printf '%s\n' "$earlier")
  done < <(printf '%s\n' "$2" | jq -c "$ACTIONS_KNOWN"'.[]
             | select(if .kept then .attempt > 1 else (.state | passing | not) end)' | tr -d '\r')
}

# `red_of <repo> <pr> <oid> <runs> <checks>`: the red runs of the head that are over, as `[{id, name, url, state, jobs}]`, every job of
# them the runner's; or 1 with a line on stderr naming what is the change's, and 3 a read that failed. One red of the
# change's own is enough, since that head stays red whatever is rerun. A run still going is no red for its workflow
# being edited: only a red step of a job of it is, and the callers wait for the rest. A job with `cut` was cut off at its
# time limit, the first on this head, and `step` is where it stood.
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
            "$ACTIONS_KNOWN$RERUN_JUDGE$RERUN_REACHED"'
      .[0] as $files | .[1:]
      | if length == 0 or .[0].total_count != ([.[].jobs[]] | length) then error("cut") else . end
      | [.[].jobs[] | select(settled | . != "pending" and (passing | not)) | . as $job | judged($named)
         | if .step == null then ($job | reached($named)) as $at
             | if $at == null then . else . + {step: $at, cut: $job.id} end else . end] as $jobs
      | $run + {jobs: $jobs, why:
          (([$files[] | . as $file | select($run.path == $file or any($run.called[]; endswith("/" + $file)))] | first)
             as $edited
           | if $run.state != "pending" and ($run.path == "" or $edited != null) then "the pull request changes its workflow, \($edited // "unnamed")"
             elif ($jobs | length) == 0 and $run.state != "pending" then "run \($run.id) ended \($run.state) with no job that did"
             else [$jobs[] | select(.step == null) | "\(.name) is \(.conclusion) at a step of its own"] | first end)}
      ' 2> /dev/null) || { echo "the jobs of run $id did not arrive whole, as the JSON expected" >&2; return 3; }
    all+="$one"$'\n'
  done < <(printf '%s\n' "$runs" | jq "$ACTIONS_KNOWN"'.[]
             | select(.kept and (.state | passing | not)) | .id' | tr -d '\r')
  # A red status answers with the red run it links, whose rerun posts it again: a gates job the runner stopped posts its
  # gates red. Any other red check no such job answers for is another app's, which nothing here reruns.
  why=$(printf '%s' "$all" | jq -rs --argjson checks "$checks" "$ACTIONS_KNOWN"'. as $runs
    | [.[].jobs[].name] as $answered
    | ([$runs[] | .why | strings] + [$checks[] | select(.state | . != "pending" and (passing | not))
        | select(.name as $name | any($answered[]; . == $name) | not)
        | select((.url // "") as $url | $url != "" and any($runs[]; .url == $url) | not) | "\(.name) is \(.state), and no failed job is it"])
    | first // empty' | tr -d '\r')
  # Last, since it asks GitHub more, which a red already known to be the change's has no use for.
  [ -n "$why" ] || why=$(cuts_why "$repo" "$runs" "$all" "$named") || return 3
  [ -z "$why" ] || { echo "the red is the change's to answer: $why" >&2; return 1; }
  printf '%s' "$all" | jq -cs 'map(select(.state != "pending"))'
}

# `rerun_said <red>`: one line a red job, for the tracker and for the reason a session ends on.
rerun_said() {
  printf '%s\n' "$1" | jq -r '.[] | . as $run | .jobs[]
    | "\(.name | gsub("[`\\s]+"; " ")) \(if .cut then "cut off at its time limit in" else "\(.conclusion) at" end) `\(.step | gsub("[`\\s]+"; " "))`, \($run.url)"' | tr -d '\r'
}

# `whose_red <repo> <pr> <oid> <checks>`: whose a red head is, with nothing rerun: 9 the runner's, on a line opening
# `runner:`; 1 the change's, on the line `red_of` says; 8 a run of it still goes; 3 a failed read. Each workflow file
# of this repository a red run came from is a `workflow:` line, whoever answers for it.
whose_red() {
  local repo="$1" runs red
  runs=$(head_runs "$repo" "$3") || return 3
  printf '%s\n' "$runs" | jq -r --arg own "$repo/" "$ACTIONS_KNOWN"'[.[]
    | select(.kept and .state != "pending" and (.state | passing | not))
    | .path, (.called[] | select(startswith($own)) | ltrimstr($own)) | select(. != "")] | unique[]
    | "workflow: \(.)"' | tr -d '\r' >&2
  red=$(red_of "$repo" "$2" "$3" "$runs" "$4") || return "$?"
  [ "$(printf '%s\n' "$runs" | jq 'any(.[]; .kept and .state == "pending")' | tr -d '\r')" = false ] &&
    [ "$red" != "[]" ] || return 8
  echo "runner: $(rerun_said "$red" | tr '\n' ';' | sed 's/;$//; s/;/; /g')" >&2
  return 9
}

# `flaky_tracker <repo>`: the number of the owner's open flaky tests tracker, or nothing.
flaky_tracker() {
  gh_read issue list --repo "$1" --state open --label flaky --limit 100 --json number,title,author \
    --jq "[.[] | select((.title | ascii_downcase) == \"flaky tests tracker\"
                        and (.author.login | ascii_downcase) == (\"${1%%/*}\" | ascii_downcase)) | .number] | min // empty" | tr -d '\r'
}

# `cause_issue <repo> <red>`: the number of the open issue on a step the red jobs ended at, filed here at `high` once
# RECURS_TIMES reruns of a day met it since such an issue last closed; nothing where there is none. The tracker's own
# comments are the count. Comments and issues are the owner's alone, since anyone may write either on a public
# repository, and its issue form labels theirs. A failed read or filing is said and costs the wait nothing. A job cut off
# at its time limit names no cause: the step is where it happened to stand, and a change that hangs looks the same once.
cause_issue() {
  local repo="$1" red="$2" steps step open closed tracker="" since met said url
  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
  local LC_ALL=C
  steps=$(printf '%s\n' "$red" | jq -r '[.[].jobs[] | select(.cut | not) | .step | gsub("[`\\s]+"; " ")] | unique[]' | tr -d '\r')
  [ -n "$steps" ] || return 0
  open=$(gh_read issue list --repo "$repo" --state open --label bug --limit 1000 --json number,title,author) &&
    [ "$(printf '%s\n' "$open" | jq length | tr -d '\r')" -lt 1000 ] ||
    { echo "the open bugs could not be read whole, so no recurring cause was looked for" >&2; return 0; }
  while IFS= read -r step; do
    [ -n "$step" ] || continue
    url=$(printf '%s\n' "$open" | jq -r --arg title "$RECURS_TITLE$step" --arg owner "${repo%%/*}" \
            '[.[] | select(.title == $title and (.author.login | ascii_downcase) == ($owner | ascii_downcase)) | .number] | min // empty' | tr -d '\r')
    [ -z "$url" ] || { printf '%s\n' "$url"; return 0; }
  done < <(printf '%s\n' "$steps")
  tracker=$(flaky_tracker "$repo") || tracker=""
  [ -n "$tracker" ] || return 0
  since=$(jq -nr 'now - 86400 | todate' | tr -d '\r')
  # An issue closed today answered the reruns before it, so only the later ones count toward the next.
  closed=$(gh_read issue list --repo "$repo" --state closed --label bug --limit 100 --json title,closedAt,author \
             --search "\"${RECURS_TITLE% }\" in:title closed:>=${since%%T*}") &&
    met=$(gh_read api "repos/$repo/issues/$tracker/comments?since=$since&per_page=100" --paginate) ||
    { echo "the day's reruns could not be read, so no recurring cause was counted" >&2; return 0; }
  while IFS= read -r step; do
    [ -n "$step" ] || continue
    said=$(printf '%s\n%s\n' "$closed" "$met" | jq -rs --arg step "$step" --arg title "$RECURS_TITLE$step" \
             --arg since "$since" --arg owner "${repo%%/*}" --argjson times "$RECURS_TIMES" '
      ([.[0][] | select(.title == $title and (.author.login | ascii_downcase) == ($owner | ascii_downcase)) | .closedAt]
       + [$since] | max) as $from
      | [.[1:][][] | select((.user.login | ascii_downcase) == ($owner | ascii_downcase) and .created_at >= $from)
         | .body | capture("^Rerun [0-9]+ of [0-9]+ for pull request #(?<pr>[0-9]+) at ") as $pr
         | [split("\n")[] | select(startswith("- ") and contains(" at `\($step)`, "))] | select(length > 0)
         | .[] |= .[0:300] + ", for #\($pr.pr)"]
      | if length < $times then empty else .[][] end' 2> /dev/null | tr -d '\r') ||
      { echo "the day's reruns did not arrive whole, so no recurring cause was counted" >&2; return 0; }
    [ -n "$said" ] || continue
    url=$(printf '%s\n' "$RECURS_TITLE$step" '' \
            "The step \`$step\` failed or was cancelled in $RECURS_TIMES reruns or more within a day. By the steps GitHub" \
            "records, each failure below is the runner's or the network's and not a change's:" '' "$said" '' \
            'Find what makes this step fail and remove it: a cache, a mirror, a longer limit, or the runner itself.' \
            'While this is open, a group the runner stopped on it waits for it.' '' '## Severity' '' 'high' '' \
            'Filed by hand rather than by a sweep: no second auditor verified it at filing.' |
            bash "$(dirname "${BASH_SOURCE[0]}")/gh-issue-hand.sh" bug high code 2> /dev/null | tr -d '\r') || url=""
    if [[ "${url##*/}" =~ ^[1-9][0-9]*$ ]]; then
      echo "filed #${url##*/}: the runner failed at \`$step\` $RECURS_TIMES times in a day" >&2
      printf '%s\n' "${url##*/}"
      return 0
    fi
    echo "the runner failed at \`$step\` $RECURS_TIMES times in a day, and no issue could be filed for it" >&2
  done < <(printf '%s\n' "$steps")
}

# `rerun_track <repo> <pr> <oid> <try> <red>`: the rerun as a comment on the target's flaky tests tracker, as the
# conductor's reruns are. A target with none, or a comment that fails or is refused, costs the rerun nothing.
rerun_track() {
  local number text
  number=$(flaky_tracker "$1") || number=""
  [ -n "$number" ] || { echo "no flaky tests tracker is open to write the rerun on" >&2; return 0; }
  text="Rerun $4 of $RERUN_TRIES for pull request #$2 at ${3:0:7}, by \`/ship\`: each failure below is the runner's or the network's, by the steps GitHub records, or a job's first cut at its time limit on this head.

$(rerun_said "$5" | sed 's/^/- /')"
  # Sourced here, since what else sources this file publishes nothing.
  . "$(dirname "${BASH_SOURCE[0]}")/private-names.sh"
  names_no_private "$1" "$text" &&
    gh_write issue comment "$number" --repo "$1" --body "$text" > /dev/null ||
    echo "the rerun is not on the flaky tests tracker, #$number" >&2
}

# `rerun_runner <repo> <pr> <oid> <checks> <seconds left>`: a red head answered. 0 is read it again: a run of it still
# goes, or its failed jobs were started once more. 1 is a red of the change's, or a rerun GitHub refused; 9 the runner's
# past its tries, on a line opening `runner:`; 8 no time left for the pause, or a head that moved; 3 a failed read, or a
# rerun GitHub's hourly limit refused.
rerun_runner() {
  local repo="$1" pr="$2" oid="$3" left="$5" runs red tries pause wait again id state reran="" pauses cause rc=0
  runs=$(head_runs "$repo" "$oid") || return 3
  red=$(red_of "$repo" "$pr" "$oid" "$runs" "$4") || return "$?"
  # GitHub reruns no run still going, and what it has yet to say may be the change's red.
  [ "$(printf '%s\n' "$runs" | jq 'any(.[]; .kept and .state == "pending")' | tr -d '\r')" = false ] || return 0
  # The reading that called the head red is older than this one, which finds none.
  [ "$red" != "[]" ] || return 0
  tries=$(tries_made "$repo" "$runs") || return 3
  if [ "$tries" -ge "$RERUN_TRIES" ]; then
    cause=$(cause_issue "$repo" "$red")
    # dispatch_run.py reads the number off this line, and the group waits on that issue too.
    echo "runner: $(rerun_said "$red" | tr '\n' ';' | sed 's/;$//; s/;/; /g'), after $tries reruns of" \
      "$oid${cause:+; its cause is #$cause}" >&2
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
    # GitHub's hourly limit refuses the next one too, and the watch asks again once it has reset.
    elif [ -e "$LIMIT_MARK" ]; then rc=3; break
    elif [ "$state" = cancelled ] && gh_write run rerun "$id" --repo "$repo" > /dev/null; then reran+=" $id"
    else rc=1; echo "GitHub refused to rerun run $id" >&2; fi
  done < <(printf '%s\n' "$red" | jq -r '.[] | "\(.id) \(.state)"' | tr -d '\r')
  [ -n "$reran" ] || return "$rc"
  echo "rerun$reran, try $((tries + 1)) of $RERUN_TRIES at $oid" >&2
  rerun_track "$repo" "$pr" "$oid" "$((tries + 1))" "$red"
  cause_issue "$repo" "$red" > /dev/null
  return 0
}
