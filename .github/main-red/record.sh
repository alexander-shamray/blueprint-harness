#!/usr/bin/env bash
# Records a filed `main is red` issue on the `Red main tracker` and files a recurring test as a `bug`, `code` where its
# job matches CODE_JOBS or its id CODE_TESTS. Usage: record.sh [--beside] <issue>, with GH_REPO, RUN_ID, RUN_URL,
# HEAD_SHA, WORKFLOW and EVENT (else `push`); a missed tracker, recurrence or edit is red. `--beside`, for an issue only
# commented on, comments which jobs no runner took and records nothing; an unread job list or a lost comment is red.
set -euo pipefail
event=${EVENT:-push}

beside=''
[ "${1:-}" != --beside ] || { beside=1; shift; }
[ $# -eq 1 ] && [[ $1 =~ ^[0-9]+$ ]] || { echo "usage: record.sh [--beside] <issue-number>" >&2; exit 2; }
issue=$1
title='Red main tracker'
# The number of the first issue of a listing on stdin titled $1 that the owner or the workflow token opened, or nothing:
# a comment on anyone else's issue of that title would leave the record where no reader looks.
own_issue() {
  jq -r --arg t "$1" --arg owner "${GH_REPO%%/*}" 'map(select(.title == $t and
    (.author.login == $owner or (.author.login == "app/github-actions" and .author.is_bot == true))))
    | .[0].number // empty'
}

# Each job of the run's latest attempt that ended and did not pass; a job still running, as main-red is, has no
# conclusion yet. The last column is the minutes a job no runner took spent in the queue, else 0.
run_jobs() {
  gh api "repos/$GH_REPO/actions/runs/$RUN_ID/jobs?per_page=100" --paginate --jq '.jobs[]
    | select(.conclusion != null and .conclusion != "success" and .conclusion != "skipped" and .conclusion != "neutral")
    | [.id, .name, .conclusion, (if .conclusion == "cancelled" and .steps == [] and (.runner_id // 0) == 0
        then ((.completed_at | fromdateiso8601) - (.created_at | fromdateiso8601)) / 60 | floor else 0 end)]
    | @tsv'
}
# GitHub cancels a job no self-hosted runner took after 24 hours in the queue. One cancelled with its run, or displaced
# from its concurrency group, has no runner and no step either, so the wait is what tells them apart.
QUEUE_LIMIT=1380
untaken_line() { printf 'no runner took it in %d h %d min, so no step ran' $(($1 / 60)) $(($1 % 60)); }

# Sets `note` from `untaken`, the lines of the jobs no runner took, and `names`, the other failed jobs. The latest attempt
# alone was read for them, so a job an earlier attempt ran to a failure is looked for first: that one did judge the
# commit. $1 is what a run that judged nothing says of the commit.
untaken_note() {
  local earlier=''
  if [ -z "$names" ] && ! earlier=$(gh api "repos/$GH_REPO/actions/runs/$RUN_ID/jobs?filter=all&per_page=100" \
      --paginate --jq '.jobs[] | select((.conclusion == "failure" or .conclusion == "timed_out") and .steps != [])
        | "- `\(.name)` (\(.conclusion)), attempt \(.run_attempt)"' 2>/dev/null); then
    earlier='- the earlier attempts could not be read'
  fi
  if [ -n "$earlier" ]; then
    note=$'**No runner took any red job of the latest attempt**, so it says nothing of the commit:\n\n'"$untaken"$'\n'
    note+=$'Judge the commit by the attempts before it:\n\n'"$earlier"
  elif [ -z "$names" ]; then
    note="**No runner took any red job of this run**, so nothing was judged at $HEAD_SHA $1"$':\n\n'"$untaken"$'\n'
    note+='Bring the runner back, then rerun the failed jobs. Look for a commit only if they are red once a runner has'
    note+=' taken them.'
  else
    note=$'**No runner took these red jobs**, so they say nothing of the commit:\n\n'"$untaken"$'\n'
    note+='Judge the commit by the other failed jobs, less any that is red only because it needs one of these.'
  fi
}

if [ -n "$beside" ]; then
  jobs=$(run_jobs) || { echo "::error::the run's jobs could not be read, so #$issue is told of no missing runner"; exit 1; }
  untaken='' names=''
  while IFS=$'\t' read -r id name _ waited; do
    [ -n "$id" ] || continue
    if [ "$waited" -ge "$QUEUE_LIMIT" ]; then
      untaken+="- \`$name\`: $(untaken_line "$waited")"$'\n'
    else
      names+="$name"$'\n'
    fi
  done <<<"$jobs"
  [ -n "$untaken" ] || { echo "#$issue: a runner took every red job"; exit 0; }
  untaken_note 'and this run gives no commit to revert'
  gh issue comment "$issue" --body "$note"$'\n\n'"The run: $RUN_URL" ||
    { echo "::error::#$issue does not say that no runner took its jobs"; exit 1; }
  exit 0
fi

# A list as long as its limit may be cut short of the tracker, which would read as no tracker and file a second.
list=$(gh issue list --state open --label tracking --limit 1000 --json number,title,author)
[ "$(jq length <<<"$list")" -lt 1000 ] || { echo "::error::the tracking issue list reached its limit and may be cut"; exit 1; }
tracker=$(own_issue "$title" <<<"$list")
if [ -z "$tracker" ]; then
  url=$(printf '%s\n' \
    "One comment per \`main is red\` issue filed in this repository: the workflow, the run, the head commit, the" \
    'pull request that brought it, each failed job with the first failure line of its log, and how each failed job' \
    "ended on that pull request's own head, which says why its checks passed." \
    '' \
    'A cause that recurs, two records within seven days or three in all, is worth an issue of its own whose' \
    'work is to remove it (alexander-shamray/blueprint-harness#1113): this recorder files a test it lists so in a' \
    "record's Recurs section, and whoever states a cause files every other." \
    '' \
    'Filed by .github/main-red/record.sh, not by hand or by a sweep.' |
    gh issue create --title "$title" --label tracking --label agent-skip --body-file -)
  tracker=${url##*/}
  [[ $tracker =~ ^[0-9]+$ ]] || { echo "::error::the tracker was not filed: $url"; exit 1; }
fi

# The pull requests the head commit was merged from, each with the head it was merged at; a push straight to `main`
# has none. A read that fails here or below sets `why` for the record's last section.
why=''
if merged=$(gh api "repos/$GH_REPO/commits/$HEAD_SHA/pulls" \
    --jq '.[] | select(.merged_at != null) | "\(.number) \(.head.sha // "")"' 2>/dev/null); then
  prs=$(awk 'NF { printf "%s#%s", (n++ ? ", " : ""), $1 }' <<<"$merged")
  [ -n "$prs" ] || prs='none: the commit reached `main` by no merged pull request'
else
  merged=''
  prs='could not be read'
  why='- the pull requests could not be read, so none to ask about'$'\n'
fi

# A newer gh refuses a log that holds terminal escape sequences, as nearly every one does, unless told to allow
# them, and an older one knows no such flag.
allow=''
[[ $(gh api --help 2>/dev/null) != *--allow-escape-sequences* ]] || allow=--allow-escape-sequences
# Stdin without its escape sequences, a title's, a colour's and any other, and without every control character, C1's
# among them, but tabs and newlines: a log's line is matched from its start and posted.
plain() {
  LC_ALL=C sed -E $'s#\033[]PX^_][^\007\033]*(\007|\033\\\\)?##g; s#(\033\\[|\302\233)[0-?]*[ -/]*[@-~]##g
    s#\033[ -/]*[0-~]?##g; s#\302[\200-\237]##g' | LC_ALL=C tr -d '\000-\010\013-\037\177'
}
first_line() {
  # The test runner's own verdict first, unittest's or a .NET runner's less its indent, then an error annotation, then
  # the exit the runner reported.
  local log=$1 line
  line=$(awk '/^(FAIL|ERROR): / || /^[[:space:]]*[Ff]ailed [A-Za-z0-9_]+(\.[A-Za-z0-9_+]+)+([ (]|$)/ {
    sub(/^[[:space:]]+/, ""); print; exit }' <<<"$log")
  [ -n "$line" ] || line=$(awk '/##\[error\]/ && !/Process completed with exit code/ { print; exit }' <<<"$log")
  [ -n "$line" ] || line=$(awk '/##\[error\]/ { print; exit }' <<<"$log")
  [ -n "$line" ] || { echo 'no failure line in its log'; return; }
  # A backtick would end the code span the line is shown in.
  line=${line//\`/\'}
  printf '`%s`' "$line"
}
failed=''
names=''
untaken=''
# A failed test's runner verdict, cut to the test's id, is what a recurrence is counted by: an id is the one part of
# a log line that main's own code alone writes, so it is all the issue a recurrence files may quote. A subtest's
# parameters after it are dropped. A .NET runner's line, Microsoft.Testing.Platform's `failed <id> (<time>)` or VSTest's
# `Failed <id> [<time>]`, is cut the same way, and its id must hold a namespace, so a summary's `Failed!`, a bare
# method name or a sentence's `failed with` is none; a theory's arguments go as a subtest's do.
unittest_key='^`((FAIL|ERROR): [A-Za-z0-9_]+ \(([A-Za-z0-9_.]+)\))'
net_key='^`([Ff]ailed ([A-Za-z0-9_]+(\.[A-Za-z0-9_+]+)+))[ (`]'
keys=''
own=''
if jobs=$(run_jobs); then
  while IFS=$'\t' read -r id name conclusion waited; do
    [ -n "$id" ] || continue
    # It ran nothing, so it has no log, no test to count and no verdict on the pull request's head to compare.
    if [ "$waited" -ge "$QUEUE_LIMIT" ]; then
      line=$(untaken_line "$waited")
      failed+="- \`$name\` ($conclusion): $line"$'\n'
      untaken+="- \`$name\`: $line"$'\n'
      continue
    fi
    # Each log line opens with its timestamp, which the record does not need.
    if log=$(gh api "repos/$GH_REPO/actions/jobs/$id/logs" ${allow:+"$allow"} 2>/dev/null | plain |
        sed -E 's/^[0-9]{4}-[0-9T:.-]+Z //'); then
      line=$(first_line "$log")
    else
      line='its log could not be read'
    fi
    names+="$name"$'\n'
    key='' test=''
    if [[ $line =~ $unittest_key ]]; then
      key=${BASH_REMATCH[1]} test=${BASH_REMATCH[3]}
    elif [[ $line =~ $net_key ]]; then
      key=${BASH_REMATCH[1]} test=${BASH_REMATCH[2]}
    fi
    # A long line buries the record, so it is cut, though never inside the key, which a later record is counted by.
    cut=$((${#key} > 200 ? ${#key} : 200))
    [ "${#line}" -le $((cut + 2)) ] || line="${line:0:cut+1}\`"
    failed+="- \`$name\` ($conclusion): $line"$'\n'
    if [ -n "$key" ]; then
      keys+="$key"$'\n'
      if [[ -n ${CODE_JOBS:-} && $name == $CODE_JOBS ]] || [[ -n ${CODE_TESTS:-} && $test == $CODE_TESTS ]]; then
        own+="$key"$'\n'
      fi
    fi
  done <<<"$jobs"
else
  failed='- the run'"'"'s jobs could not be read'$'\n'
  why+='- the run'"'"'s jobs could not be read, so no failed job to ask about'$'\n'
fi
[ -n "$failed" ] || failed='- no job of its latest attempt has ended unpassed yet'$'\n'

# Why the pull request's own checks passed: how each failed job ended in its runs on the head it was merged at, and
# how many commits of `main` the newest of those runs never saw. That run tested the head merged with `main` as it
# stood when the run was created; a rebase landing dates each commit it puts on `main`, so the commits past the head
# dated after that are the head's own copies and the ones the run never saw. A push straight to `main` keeps its
# author's dates, so its commit can read as seen.
workflow=$(gh api "repos/$GH_REPO/actions/runs/$RUN_ID" --jq '.workflow_id' 2>/dev/null) || workflow=''
own_checks() {
  local number=$1 head=$2 listed ids id since ended='' program counts unseen name state verdict='' jobs=''
  [ -n "$head" ] || { echo "- #$number: its head could not be read"; return; }
  [[ $workflow =~ ^[0-9]+$ ]] || { echo "- #$number: the red run's workflow could not be read"; return; }
  # The red run's workflow's `pull_request` runs on that head, newest first, so a rerun's verdict on a job is the one
  # kept. A fork's run at the same commit is not one. The first line is the total and the count listed, a fork's among
  # them, which differ when the list is cut.
  local query="head_sha=$head&event=pull_request&per_page=100"
  if ! listed=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?$query" \
      --jq '"\(.total_count) \(.workflow_runs | length)", (.workflow_runs[]
        | select((.head_repository.full_name // "" | ascii_downcase) == ("'"$GH_REPO"'" | ascii_downcase))
        | "\(.id) \(.created_at)")' 2>/dev/null) ||
      [ "$(awk 'NR == 1 { print ($1 == $2 ? "whole" : "cut") }' <<<"$listed")" != whole ]; then
    echo "- #$number: the runs on its head ${head:0:7} could not be read"
    return
  fi
  ids=$(awk 'NR > 1 { print $1 }' <<<"$listed")
  since=$(awk 'NR == 2 { print $2 }' <<<"$listed")
  for id in $ids; do
    ended+=$(gh api "repos/$GH_REPO/actions/runs/$id/jobs?per_page=100" --paginate \
      --jq '.jobs[] | [.name, (.conclusion // "unfinished")] | @tsv' 2>/dev/null) ||
      { echo "- #$number: the jobs of run $id on its head ${head:0:7} could not be read"; return; }
    ended+=$'\n'
  done
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    state=$(awk -F'\t' -v n="$name" '$1 == n { print $2; exit }' <<<"$ended")
    if [ -z "$state" ]; then
      jobs+="  - \`$name\`: did not run on its head"$'\n'
      verdict='its own: a failed job did not pass, or did not run, on its head'
    else
      jobs+="  - \`$name\`: $state on its head"$'\n'
      [ "$state" = success ] || verdict='its own: a failed job did not pass, or did not run, on its head'
    fi
  done <<<"$names"
  # Ahead, behind, the commits listed, which the compare cuts at 250, and those of them dated after the run was created.
  unseen=''
  program='"\(.ahead_by) \(.behind_by) \(.commits | length) '
  program+='\([.commits[] | select(.commit.committer.date > "'"$since"'")] | length)"'
  if [[ $since =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] &&
      counts=$(gh api "repos/$GH_REPO/compare/$head...$HEAD_SHA" --jq "$program" 2>/dev/null) &&
      [[ $counts =~ ^([0-9]+)\ ([0-9]+)\ ([0-9]+)\ ([0-9]+)$ ]] &&
      [ "${BASH_REMATCH[1]}" = "${BASH_REMATCH[3]}" ] && [ "${BASH_REMATCH[4]}" -ge "${BASH_REMATCH[2]}" ]; then
    unseen=$((BASH_REMATCH[4] - BASH_REMATCH[2]))
  fi
  # Every failed job passed on the head: what of `main` its run never saw is all that tells the cases apart.
  if [ -z "$verdict" ] && [ -z "$unseen" ]; then
    verdict='unknown: each failed job passed on its head, and what of `main` its run never saw could not be read'
  elif [ -z "$verdict" ] && [ "$unseen" -gt 0 ]; then
    verdict='together: each failed job passed on its head, so the fault came with the commits of `main` its run'
    verdict+=' never saw, or is a flake'
  elif [ -z "$verdict" ]; then
    verdict='unexplained: each failed job passed on its head, whose run saw all of `main`: a selection inside the'
    verdict+=' job, or a flake'
  fi
  printf -- '- #%s at %s, whose newest run never saw %s commits of the `main` it landed on: %s\n%s' \
    "$number" "${head:0:7}" "${unseen:-an unread number of}" "$verdict" "$jobs"
}
if [ -z "$why" ] && [ -z "$names" ] && [ -n "$untaken" ]; then
  why='- no runner took any failed job, so there is none to ask about'$'\n'
elif [ -z "$why" ] && [ -z "$names" ]; then
  why='- no failed job to ask about'$'\n'
elif [ -z "$why" ]; then
  while read -r number head; do
    [ -n "$number" ] || continue
    why+=$(own_checks "$number" "$head" </dev/null)$'\n'
  done <<<"$merged"
  [ -n "$why" ] || why='- no merged pull request to ask about'$'\n'
fi

# A test that turned `main` red before: each id above against the tracker's earlier records, which only the
# workflow's own comments count as, since anyone can comment on a public issue. Two within seven days or three in
# all, this one included, is a `bug` issue of its own whose work is to remove the cause; one already open is
# commented on instead. A recurrence neither found nor filed turns the job red once the record is made.
recurs=''
unfiled=''
keys=$(sort -u <<<"$keys")
if [ -z "$keys" ]; then
  recurs='- no failed test to count'$'\n'
elif ! records=$(gh api "repos/$GH_REPO/issues/$tracker/comments?per_page=100" --paginate --jq '.[]
    | select(.user.login == "github-actions[bot]" and .user.type == "Bot")
    | select(.body | test("\nCommented by [^ ]*record\\.sh\\.\\s*$"))
    | (.body | capture("^#(?<n>[0-9]+): ").n) as $n | (.created_at | fromdateiso8601) as $t
    | [.body | split("\n")[]
       | capture("^- `[^`]*` \\([a-z_]+\\): `(?<k>(FAIL|ERROR): [A-Za-z0-9_]+ \\([A-Za-z0-9_.]+\\)"
           + "|[Ff]ailed [A-Za-z0-9_]+(\\.[A-Za-z0-9_+]+)+(?=[ (`]))").k]
    | unique[] | "\($n)\t\($t)\t\(.)"' 2>/dev/null); then
  recurs='- the earlier records could not be read, so nothing was counted'$'\n'
else
  since=$(($(date +%s) - 7 * 24 * 3600))
  open=''
  while IFS= read -r key; do
    [ -n "$key" ] || continue
    counted=$(awk -F'\t' -v k="$key" -v i="$issue" -v s="$since" '
      $3 == k && $1 != i { n++; if ($2 > s) r++; e = e (e ? ", " : "") "#" $1 }
      END { printf "%d %d %s\n", n + 1, r + 1, (e ? e : "none") }' <<<"$records")
    read -r total recent earlier <<<"$counted"
    if [ "$total" -lt 3 ] && [ "$recent" -lt 2 ]; then
      recurs+="- \`$key\`: $total in all, $recent within seven days, which is no recurrence yet"$'\n'
      continue
    fi
    found="\`$key\`: $total records in all, $recent within seven days, this one and $earlier on #$tracker"
    rtitle="A red main's cause recurs: $key"
    # The suite's tree is the area: the harness's, but for the target's own code's suites CODE_JOBS and CODE_TESTS
    # name.
    area=harness
    if grep -qxF -- "$key" <<<"$own"; then area=code; fi
    if [ -z "$open" ] &&
        ! open=$(gh issue list --state open --label bug --limit 1000 --json number,title,author </dev/null); then
      open=''
    fi
    if [ -z "$open" ] || [ "$(jq length <<<"$open")" -ge 1000 ]; then
      recurs+="- $found: the open bugs could not be read whole, so nothing was filed"$'\n'
      unfiled+="$key"$'\n'
      continue
    fi
    number=$(own_issue "$rtitle" <<<"$open")
    if [ -n "$number" ]; then
      if gh issue comment "$number" --body "Recurred on #$issue, at $HEAD_SHA: $RUN_URL ($found)." \
          </dev/null >/dev/null; then
        recurs+="- $found: commented on #$number"$'\n'
      else
        recurs+="- $found: the comment on #$number failed"$'\n'
        unfiled+="$key"$'\n'
      fi
      continue
    fi
    url=$(printf '%s\n' \
      "The test \`$key\` failed in a red $event run on \`main\` again: on #$issue, at $HEAD_SHA ($RUN_URL), and on" \
      "the earlier records $earlier on the \`Red main tracker\` #$tracker, $total in all and $recent within seven" \
      'days.' \
      '' \
      '## Severity' \
      '' \
      'medium' \
      '' \
      'A cause that recurs is removed, not only turned green (docs/harness/working-rules.md, *CI*): find what makes' \
      'this test fail on `main` and remove it; knowing the fix is not a precondition. A later record of it is a' \
      'comment here.' \
      '' \
      'Filed by .github/main-red/record.sh, not by hand or by a sweep.' |
      gh issue create --title "$rtitle" --label bug --label "$area" --label test --label medium \
        --body-file -) || url=''
    if [[ ${url##*/} =~ ^[0-9]+$ ]]; then
      recurs+="- $found: filed #${url##*/}"$'\n'
    else
      recurs+="- $found: the issue was not filed"$'\n'
      unfiled+="$key"$'\n'
    fi
  done <<<"$keys"
fi

printf '%s\n' \
  "#$issue: the \`$WORKFLOW\` $event run on \`main\` was red at $HEAD_SHA: $RUN_URL" \
  '' \
  "- Pull request: $prs" \
  '- Failed jobs:' \
  '' \
  "$failed" \
  '- Why its own checks passed:' \
  '' \
  "$why" \
  '- Recurs:' \
  '' \
  "$recurs" \
  "Cause: the line #$issue closes on, its pull request's \`| Cause |\` row or its closing comment's \`Cause:\`." \
  '' \
  'Commented by .github/main-red/record.sh.' |
  gh issue comment "$tracker" --body-file -
echo "recorded #$issue on #$tracker"

# The filing was written before the jobs were read and asks for a revert, so what no runner took goes above it.
unsaid=''
if [ -n "$untaken" ]; then
  untaken_note 'and there is no commit to revert, whatever the text below asks'
  if body=$(gh issue view "$issue" --json body --jq .body) && [ -n "$body" ] &&
      printf '%s\n\n%s\n' "$note" "$body" | gh issue edit "$issue" --body-file - >/dev/null; then
    echo "#$issue says which jobs no runner took"
  else
    unsaid=1
    echo "::error::#$issue does not say that no runner took its jobs"
  fi
fi
[ -z "$unfiled" ] ||
  { echo "::error::a recurring cause was neither found open nor filed: ${unfiled//$'\n'/ }"; exit 1; }
[ -z "$unsaid" ]
