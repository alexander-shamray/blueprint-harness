#!/usr/bin/env bash
# Reruns the failed jobs of the newest run of the event an open `main is red` issue names, a bounded number of times, each
# written on the issue; of a run no push started, only the runner's red. A green that answers for every red on the issue
# closes it, a try's or a newer push run's, and the rest is the owner's (docs/harness/working-rules.md, *CI*).
# Usage: retry.sh [--wait | --due], with GH_REPO set. `--wait` stays until no issue has a try left; else it is one look.
set -euo pipefail

wait='' only_due=''
case ${1:-} in
  --wait) wait=1; shift ;;
  # The one look with nothing written or rerun: it prints `due: <try>` for each try the look would start.
  --due) only_due=1; shift ;;
esac
[ $# -eq 0 ] || { echo "usage: retry.sh [--wait | --due]" >&2; exit 2; }

WAITS=(15 30 60)
POLL=300
# Under the workflow's `timeout-minutes`, so a wait ends by itself; what it leaves, the next start reads off the issue.
DEADLINE=18000
SIGNED='Commented by .github/main-red/retry.sh.'
# The events that judge `main`; a fork's pull request from a branch of that name is none of them.
EVENTS='["push", "schedule", "workflow_dispatch"]'
# The label that keeps a night from launching a fix for an issue.
NO_FIX=agent-skip

# Bounds every call below: `gh` never gives up on a connection that stalls, and one would hold the wait to the job's
# limit. A call ended so exits 124 and `-v` names it in the log; a write among them may have landed. Under `--due` only
# the reads named here are made, so a write added below is left out too; each `gh api` in this file is a read.
gh() {
  if [ -n "$only_due" ]; then
    case "$1 $2" in "api "* | "issue list" | "issue view") ;; *) return 0 ;; esac
  fi
  timeout -v 60 gh "$@"
}

# Whether a red job is the runner's, by the steps GitHub records: `.claude/scripts/gh-checks-rerun.sh` owns the rule and
# its reasons, and this file is run alone, so it holds a copy, which test_main_red_retry.py keeps equal.
RUNNER_STEPS='["Set up job", "Initialize containers"]'
RERUN_JUDGE='def failing: . == "failure" or . == "timed_out" or . == "cancelled";
  def runners($named): .name as $name
    | any($named[]; . as $one | if endswith("*") then $name | startswith($one[:-1]) else . == $name end);
  def judged($named): [.steps[]?] as $steps
    | ([$steps[] | select(.conclusion // "" | failing)] + [$steps[] | select(.conclusion == null)] | first) as $ended
    | {name, conclusion, step: (if ($steps | length) == 0 then "no runner took it"
        elif $ended != null and ($ended | runners($named))
             and all($steps[]; .conclusion != "failure" and .conclusion != "timed_out" or runners($named))
        then $ended.name else null end)};'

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

# Sets `red_jobs`, the names of a run's red jobs, and `red_steps`, each with where it ended, and leaves both empty where
# one is the change's: its own step is red. $2 is `&filter=all` for the jobs of every attempt, not of the latest alone.
# `red_rows` holds each red job's steps too: `left` where red or not reached, `met` where done or skipped before that.
runners_red() {
  local named judged
  named=$(gh api "repos/$GH_REPO/contents/.harness/config.json?ref=main" --jq '[.content | gsub("\\s"; "") | @base64d
    | fromjson | .runner_steps[]? | strings | select(. != "" and . != "*")] | tojson') || return 1
  judged=$(gh api "repos/$GH_REPO/actions/runs/$1/jobs?per_page=100${2:-}" --paginate --jq "$RERUN_JUDGE"' .jobs[]
    | select(.conclusion // "" | failing) | .name as $job
    | (judged('"$RUNNER_STEPS + $named"')
      | "\(if .step == null then "own" else "runner" end)\t\(.name)\t`\(.name)` (\(.conclusion)) at `\(.step)`"),
      ([.steps[]?] | (map(.conclusion == null or (.conclusion | failing)) | index(true)) as $at | to_entries[]
      | "\(if .key < $at or .value.conclusion == "success" then "met" else "left" end
        )\t\($job)\t\(.value.name)")') || return 1
  red_jobs='' red_steps='' red_rows=$judged
  if ! grep -q $'^own\t' <<<"$judged"; then
    red_jobs=$(awk -F'\t' '$1 == "runner" { print $2 }' <<<"$judged")
    red_steps=$(awk -F'\t' '$1 == "runner" { print $3 }' <<<"$judged")
  fi
}

# Sets `other` to the red a run of an event but $2 left on the issue, $3 its `Red again` runs, or stands with; else empty.
other_red() {
  local workflow=$1 own=$2 number event newest
  other=''
  for number in $3; do
    event=$(gh api "repos/$GH_REPO/actions/runs/$number" --jq .event) || return 1
    [ "$event" = "$own" ] || { other="the \`Red again\` of run $number, a \`$event\` run,"; return 0; }
  done
  for event in push schedule workflow_dispatch; do
    [ "$event" != "$own" ] || continue
    newest=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&event=$event&status=completed&per_page=1" \
      --jq '.workflow_runs[0] | "\(.conclusion // "none") \(.html_url)"') || return 1
    case ${newest%% *} in
      failure | cancelled | timed_out | startup_failure)
        other="the newest completed \`$event\` run, \`${newest%% *}\` at ${newest#* },"; return 0 ;;
    esac
  done
}

# Says on the issue that each of `red_jobs` is green at the same commit in another run of the workflow, once that is so,
# and keeps the nights from a fix or a revert of a commit nothing is wrong with.
say_green_elsewhere() {
  local issue=$1 workflow=$2 run=$3 sha=$4 url=$5 others id at green all='' name said=''
  others=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&head_sha=$sha&per_page=100" --jq "
    .workflow_runs[] | select(.id != $run and .status == \"completed\" and (.event | IN($EVENTS[])))
    | \"\(.id) \(.html_url)\"") || return 1
  while read -r id at; do
    [ -n "$id" ] || continue
    green=$(gh api "repos/$GH_REPO/actions/runs/$id/jobs?per_page=100" --paginate \
      --jq '.jobs[] | select(.conclusion == "success") | .name' </dev/null) || return 1
    while IFS= read -r name; do [ -z "$name" ] || all+="$at"$'\t'"$name"$'\n'; done <<<"$green"
  done <<<"$others"
  while IFS= read -r name; do
    at=$(awk -F'\t' -v n="$name" '$2 == n { print $1; exit }' <<<"$all")
    [ -n "$at" ] || return 0
    said+="- \`$name\`: $at"$'\n'
  done <<<"$red_jobs"
  gh issue edit "$issue" --add-label "$NO_FIX" >/dev/null || return 1
  gh issue comment "$issue" --body "Green elsewhere: the runner or the network failed $url, by the steps GitHub records, and each red job of it passed on the same commit, $sha, in another run:

$said
So there is no commit to revert and nothing to fix, and \`$NO_FIX\` keeps a night from launching either.

$SIGNED" || return 1
  echo "#$issue: each red job is green elsewhere at the same commit"
}

# Reads a workflow file and prints each job's `name` as a template, \001 for each expression, each job it `needs`, and `own`
# where its condition runs whatever they ended on and asks nothing of them: a skip of that job is its condition's. One that
# asks for no failure or no cancellation may be skipped for a red need, so it is not such a job.
jobs_read() {
  awk '
    function bare(text) {
      gsub(/^[ \t]+|[ \t]+$/, "", text)
      if (text ~ /^".*"$/ || text ~ /^\047.*\047$/) return substr(text, 2, length(text) - 2)
      sub(/[ \t]+#.*$/, "", text)
      return text
    }
    function template(text,   from, to) {
      sub(/^[ \t]*[>|][-+0-9]*[ \t]+/, "", text)
      text = bare(text)
      while ((from = index(text, "${{")) && (to = index(substr(text, from), "}}")))
        text = substr(text, 1, from - 1) "\001" substr(text, from + to + 1)
      return text
    }
    { sub(/\r$/, "") }
    /^[ \t]*(#|$)/ { next }
    { match($0, /^ */); at = RLENGTH }
    at == 0 { jobs = /^jobs:/; next }
    !jobs { next }
    !depth { depth = at }
    at == depth { job = $0; sub(/:.*/, "", job); job = bare(job); order[++count] = job; under = 0; next }
    !under { under = at }
    { line = substr($0, at + 1) }
    at == under && line !~ /^- / { field = line; sub(/:.*/, "", field); sub(/^[^:]*:/, "", line) }
    field == "needs" { sub(/^- +/, "", line); sub(/(^|[ \t]+)#.*$/, "", line) }
    field == "needs" || field == "name" || field == "if" { text[job, field] = text[job, field] " " line }
    END {
      for (i = 1; i <= count; i++) {
        job = order[i]
        print "name\t" job "\t" ((job, "name") in text ? template(text[job, "name"]) : job)
        needs = text[job, "needs"]
        gsub(/[][,"\047]/, " ", needs)
        many = split(needs, need, " ")
        for (j = 1; j <= many; j++) print "needs\t" job "\t" need[j]
        when = text[job, "if"]
        if (when ~ /(always|failure|cancelled) *\(/ && when !~ /needs|success *\(|![ (]*(failure|cancelled) *\(/) print "own\t" job
      }
    }'
}

# Puts the job of the workflow file $1, as `jobs_read` prints it, between the conclusion and the name of each row of $2. A
# matrix or a called workflow adds to the name, unless skipped whole, and GitHub cuts a long one, ending it `...`. A name
# no job answers to stands as its own.
with_jobs() {
  awk -F'\t' '
    function fits(name, form,   part, many, i, at) {
      many = split(form, part, "\001")
      if (many == 1) return name == form
      if (index(name, part[1]) != 1) return 0
      name = substr(name, length(part[1]) + 1)
      for (i = 2; i < many; i++) if (part[i] != "") {
        if (!(at = index(name, part[i]))) return 0
        name = substr(name, at + length(part[i]))
      }
      at = length(name) - length(part[many])
      return name ~ /\.\.\.$/ || at >= 0 && substr(name, at + 1) == part[many]
    }
    $1 == "name" { form[$2] = $3 }
    $1 == "row" {
      best = 0; found = $3
      for (job in form) {
        plain = form[job]
        fixed = !gsub(/\001/, "", plain)
        rank = 0
        if (fits($3, form[job])) rank = fixed ? 1000000 : length(plain) + 0.5
        else if (fits($3, form[job] " (\001") || fits($3, form[job] " / \001")) rank = length(plain)
        if (rank > best) { best = rank; found = job }
      }
      print $2 "\t" found "\t" $3
    }' <<<"$1"$'\n'"$(sed 's/^/row\t/' <<<"$2")"
}

# Sets `cut` to a job the push run $1 skipped because one it needs was red, and the green run $4, with its rows in $5, did
# not do, else to nothing; $2 is the red run's commit and $3 its workflow file. A job that green skipped holds nothing where
# the green push runs show it skipped on every push: listed in one at least, and in success in none.
cut_off() {
  local rows jobs doubts doubt id kind name past
  cut=''
  rows=$(gh api "repos/$GH_REPO/actions/runs/$1/jobs?per_page=100" --paginate --jq '.jobs[] | "\(.conclusion)\t\(.name)"') ||
    return 1
  grep -q $'^skipped\t' <<<"$rows" || return 0
  jobs=$(gh api "repos/$GH_REPO/contents/$3?ref=$2" -H 'Accept: application/vnd.github.raw+json' | jobs_read) || return 1
  [ -n "$jobs" ] || { echo "::error::no job could be read in $3 at $2" >&2; return 1; }
  # A red job the file does not name may be any job's need. A called workflow's jobs stand under their caller, so a red one
  # cuts off each skipped beside it.
  doubts=$(awk -F'\t' '
    $1 == "name" { known[$2]; slashed[$2] = index($3, " / ") }
    $1 == "needs" { need[++many] = $2; from[many] = $3 }
    $1 == "own" { own[$2] }
    $1 == "red" && $2 ~ /^(failure|timed_out|cancelled)$/ { red[$3]; if (!($3 in known)) any = 1 }
    $1 == "red" && $2 == "skipped" { skipped[$3] }
    $1 == "green" { listed[$3]; if ($2 != "success") undone[$3] = undone[$3] "\n" $4 }
    END {
      do {
        grew = 0
        for (i = 1; i <= many; i++)
          if (!(need[i] in below) && (from[i] in red || from[i] in below)) { below[need[i]]; grew = 1 }
      } while (grew)
      for (job in skipped) {
        if (!(job in red) && (job in own || !(any || job in below || !(job in known)))) continue
        if (!(job in listed)) print "gone\t" job
        many = split(substr(undone[job], 2), name, "\n")
        for (i = 1; i <= many; i++) print "doubt\t" (index(name[i], " / ") && !slashed[job] ? name[i] : job)
      }
    }' <<<"$jobs"$'\n'"$(with_jobs "$jobs" "$rows" | sed 's/^/red\t/')"$'\n'"$(with_jobs "$jobs" "$5" | sed 's/^/green\t/')" |
    sort -u) || return 1
  while IFS=$'\t' read -r kind name; do [ "$kind" != gone ] || { cut=$name; return 0; }; done <<<"$doubts"
  [ -n "$doubts" ] || return 0
  past=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&event=$own&status=success&per_page=100" \
    --jq ".workflow_runs[] | select(.id != $4) | .id") || return 1
  for id in $past; do
    # Kept in the caller's `ran_before`, since each red run on the issue asks the same runs.
    [ -n "${ran_before[id]:-}" ] || ran_before[id]=$(gh api "repos/$GH_REPO/actions/runs/$id/jobs?per_page=100" --paginate \
      --jq '.jobs[] | "\(.conclusion)\t\(.name)"') || return 1
    # Prints the doubts this run leaves: one it did as `did`, also where a matrix or a call added to its name or filled an
    # expression in it, and one it lists skipped as `seen`. A run that lists the unfilled name filled it for no job.
    doubts=$(awk -F'\t' '
      $1 == "past" { if ($2 == "success") did[$3] = did[$4] = 1; else seen[$3] = seen[$4] = 1; next }
      { done = $2 in did; raw = $2 in seen ? 0 : index($2, "${{"); stem = substr($2, 1, raw - 1)
        for (name in did)
          if (index(name, $2 " (") == 1 || index(name, $2 " / ") == 1 || raw && index(name, stem) == 1) done = 1
        print (done ? "did" : $2 in seen ? "seen" : $1) "\t" $2 }' \
      <<<"$(with_jobs "$jobs" "${ran_before[id]}" | sed 's/^/past\t/')"$'\n'"$doubts")
    doubt=$(awk -F'\t' '$1 == "did" { print $2; exit }' <<<"$doubts")
    [ -z "$doubt" ] || { cut=$doubt; return 0; }
  done
  cut=$(awk -F'\t' '$1 == "doubt" { print $2; exit }' <<<"$doubts")
}

# Closes the issue of the red run $3 on the green run $4 of its event, `own`, where the runner alone made every red run since,
# in each attempt, but $8, which a try made green. That green answers for all: a newer commit that contains theirs, each
# red job green with every step the red left undone in success, since a job passes too with its publish skipped by a
# filter, and each job a red run cut off in success, as `cut_off` judges. A later step skipped on every run reads as one
# not reached, so it keeps the issue open. Sets `settled` of `look` where it closed or a later look may.
newer_green() {
  local issue=$1 workflow=$2 first=$3 green=$4 green_sha=$5 green_url=$6 again=$7 tried=${8:-0} cleared=${9:-}
  local reds id of sha url held ran did undone name red_jobs red_steps red_rows other='' said='' path cut cuts=() ran_before=()
  reds=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&event=$own&per_page=100" --jq "
    .workflow_runs | if any(.[]; .id == $first) | not then \"cut\"
      elif any(.[]; .id >= $first and .status != \"completed\") then \"going\"
      else .[] | select(.id == $first or .id > $first
        and (.conclusion // \"\" | IN(\"failure\", \"cancelled\", \"timed_out\", \"startup_failure\"))) | .id end") || return 1
  case $reds in
    cut) echo "#$issue: run $first is past the runs listed, so its cause is a person's to state"; return 0 ;;
    going) echo "#$issue: a $own run since run $first is still going"; waiting=1 settled=1; return 0 ;;
  esac
  other_red "$workflow" "$own" "$again" || return 1
  [ -z "$other" ] || { echo "#$issue: a red of a run of another event stands, so the close is the owner's"; return 0; }
  did=$(gh api "repos/$GH_REPO/actions/runs/$green/jobs?per_page=100" --paginate \
    --jq '.jobs[] | "job\t\(.conclusion)\t\(.name)",
      (.name as $job | .steps[]? | "did\t\($job)\t\(.name)\t\(.conclusion)")') || return 1
  ran=$(awk -F'\t' '$1 == "job" { print $2 "\t" $3 }' <<<"$did")
  # A push may skip a job, and the filing job is skipped on every green run; a red job's own skip is refused below.
  ! grep -qvE $'^(success|skipped)\t' <<<"$ran" || { echo "#$issue: run $green is not green in every job"; return 0; }
  for id in $(tr ' ' '\n' <<<"$reds $again" | sort -nu); do
    [ "$id" != "$tried" ] || continue
    [ "$id" -lt "$green" ] || { echo "#$issue: run $green was red itself, so its cause is a person's to state"; return 0; }
    IFS=$'\t' read -r of sha url path < <(gh api "repos/$GH_REPO/actions/runs/$id" \
      --jq '[.workflow_id, .head_sha, .html_url, .path] | @tsv') || return 1
    [ "$of" = "$workflow" ] || { echo "#$issue: run $id is another workflow's, which run $green says nothing of"; return 0; }
    runners_red "$id" '&filter=all' || return 1
    [ -n "$red_jobs" ] ||
      { echo "#$issue: run $id was red at a step of its own, or in no job, so its cause is a person's to state"; return 0; }
    held=$(gh api "repos/$GH_REPO/compare/$sha...$green_sha" --jq .status) || return 1
    case $held in
      ahead | identical) ;;
      *) echo "#$issue: run $green is on a commit without run $id's, so its cause is a person's to state"; return 0 ;;
    esac
    while IFS= read -r name; do
      grep -qxF -- $'success\t'"$name" <<<"$ran" ||
        { echo "#$issue: \`$name\` of run $id is not green in run $green, so its cause is a person's to state"; return 0; }
    done <<<"$red_jobs"
    # A step of the green job that the red one has no row of was not reached there either: no runner took that job, or its
    # setup failed.
    undone=$(awk -F'\t' '$1 == "runner" { red[$2] } $1 == "left" { left[$2 FS $3] } $1 == "met" { met[$2 FS $3] }
      $1 == "did" && ($2 in red) { step = $2 FS $3
        if ($4 == "success") done[step]; else if ((step in left) || !(step in met)) bad[step] }
      END { for (step in left) if (!(step in done)) bad[step]
        for (step in bad) { sub(FS, "` of run '"$id"' left `", step); print "`" step "`"; exit } }' <<<"$red_rows"$'\n'"$did")
    [ -z "$undone" ] ||
      { echo "#$issue: $undone undone, and run $green did not do it, so its cause is a person's to state"; return 0; }
    cuts+=("$id $sha ${path%%@*}")
    said+="$(awk '!seen[$0]++' <<<"$red_steps" | paste -sd , - | sed 's/,`/, `/g') in $url at $sha; "
  done
  # After every cheaper refusal, since it may read each green push run listed.
  for held in "${cuts[@]}"; do
    read -r id sha path <<<"$held"
    cut_off "$id" "$sha" "$path" "$green" "$ran" || return 1
    [ -z "$cut" ] ||
      { echo "#$issue: run $id cut off \`$cut\`, and run $green did not do it, so its cause is a person's to state"; return 0; }
  done
  gh issue close "$issue" --comment "Cause: the runner or the network, by the steps GitHub records, and no commit: ${said}each is green in a newer $own run, whose commit $green_sha contains the red one's: $green_url$cleared

$SIGNED" || return 1
  echo "#$issue: closed on the newer green $own run $green"
  settled=1
}

# Sets `waiting` where a later look may still try or close.
look() {
  local issue=$1 body first own red_jobs red_steps red_rows elsewhere='' withdrawn='' beside workflow newest run status conclusion attempt sha url ended comments tries last_run last_at
  local jobs_tried due failed try_conclusion='' try_attempt='' try_sha try_url kind at tried number jobs last_attempt
  local again='' left='' closed='' other='' event others id green settled=''
  local spent='' reason='' total=${#WAITS[@]}
  body=$(gh issue view "$issue" --json body,state --jq 'select(.state == "OPEN") | .body') || return 1
  [[ $body =~ github\.com/"$GH_REPO"/actions/runs/([0-9]+) ]] ||
    { echo "#$issue: closed since it was listed, or it names no run"; return 0; }
  first=${BASH_REMATCH[1]}
  workflow=$(gh api "repos/$GH_REPO/actions/runs/$first" \
    --jq "select((.event | IN($EVENTS[])) and .head_branch == \"main\") | \"\(.workflow_id) \(.event)\"") || return 1
  [ -n "$workflow" ] || { echo "#$issue: run $first is no run that judges main, so it is the owner's"; return 0; }
  own=${workflow#* } workflow=${workflow%% *}

  # The newest run of that event alone, whatever it ended on: rerunning an older one beside it would judge a commit `main` has
  # left, cancel the newer under a ref-keyed group, or deploy over it.
  newest=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&event=$own&per_page=1" \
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
      elif (.body | startswith("Cause: ") or startswith("The failed jobs passed ")) then ["closed", $at, 0, 0, "-"]
      elif (.body | startswith("Green elsewhere: ")) then ["elsewhere", $at, 0, 0, "-"]
      elif (.body | startswith("A fix is wanted: ")) then ["withdrawn", $at, 0, 0, "-"]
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
      closed) closed=1 ;;
      elsewhere) elsewhere=1 ;;
      withdrawn) elsewhere='' withdrawn=1 ;;
      again) again+=" $tried" ;;
      refused) last_attempt=0 ;;
      try) tries=$((tries + 1)) last_run=$tried last_attempt=$number last_at=$at jobs_tried=$jobs ;;
    esac
  done <<<"$comments"

  # Whatever this run ended on, a red of another event on the same issue is for a night to fix, so the label goes.
  if [ -n "$elsewhere" ]; then
    other_red "$workflow" "$own" "$again" || return 1
    if [ -n "$other" ]; then
      gh issue edit "$issue" --remove-label "$NO_FIX" >/dev/null || return 1
      gh issue comment "$issue" --body "A fix is wanted: $other is no part of what was green elsewhere, so \`$NO_FIX\` is off again.

$SIGNED" || return 1
      elsewhere='' withdrawn=1
    fi
  fi

  case $conclusion in
  success)
    # Closed here before and reopened, whichever run is green. GitHub's own word is asked, since `gh` posts the closing
    # comment first and the close behind it may have failed.
    if [ -n "$closed" ]; then
      reason=$(gh issue view "$issue" --json stateReason --jq '.stateReason // ""') || return 1
      [ "$reason" != REOPENED ] || { echo "#$issue: a person reopened it, so the close is theirs"; return 0; }
    fi
    if [ "$tries" -gt 0 ]; then
      read -r status try_conclusion try_attempt try_sha try_url < <(gh api "repos/$GH_REPO/actions/runs/$last_run" \
        --jq '"\(.status) \(.conclusion // "none") \(.run_attempt) \(.head_sha) \(.html_url)"') || return 1
      [ "$status" = completed ] || { echo "#$issue: the run tried, $last_run, is $status"; waiting=1; return 0; }
    fi
    # Green by a push or a person's rerun is not a try: a push can skip the job that was red, or be the fix. One this
    # script left before is a person's too, since somebody was told so.
    if [ "$try_conclusion" != success ] || [ "$try_attempt" != "$last_attempt" ]; then
      [ "$own" = push ] && [ "$run" != "$first" ] && [ -z "$left" ] ||
        { echo "#$issue: run $run is green, and not by the last try, so its cause is a person's to state"; return 0; }
      newer_green "$issue" "$workflow" "$first" "$run" "$sha" "$url" "$again" || return 1
      return 0
    fi
    # The try cleared a run of one event alone, so a red that a run of another left on this issue, or stands with, is
    # not the retry's to close.
    other_red "$workflow" "$own" "$again" || return 1
    if [ -n "$other" ]; then
      [ -n "$left" ] || gh issue comment "$issue" --body "Left open: the try at $try_url is green, and $other is not cleared by it, so the close is the owner's.

$SIGNED" || return 1
      echo "#$issue: a red of a run of another event stands, so the close is the owner's"
      return 0
    fi
    # A try speaks for the run it reran. The issue's own red, and each `Red again`, is another's unless a green after it
    # answers for it: the run tried, or the newest where a red came after that.
    others=$(tr ' ' '\n' <<<"$first $again" | sort -nu | grep -vxE "|$last_run" || :)
    if [ -n "$others" ]; then
      [ -z "$left" ] || { echo "#$issue: it was left to the owner"; return 0; }
      green=$last_run
      for id in $others; do [ "$id" -lt "$last_run" ] || green=$run; done
      [ "$green" = "$run" ] || { sha=$try_sha url=$try_url; }
      newer_green "$issue" "$workflow" "$first" "$green" "$sha" "$url" "$again" "$last_run" "

Of the run tried, $jobs_tried was red at $try_sha until attempt $try_attempt passed on that same commit: $try_url" || return 1
      [ -n "$settled" ] || gh issue comment "$issue" --body "Left open: the try at $try_url is green, and by itself it does not answer for every red run of this issue, $(paste -sd , <<<"$others" | sed 's/,/, /g'), so the close is the owner's.

$SIGNED" || return 1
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
    # Of a run no push started, the runner's red alone is retried: a test that failed there wants its revert or its fix.
    # Past the last try it is still judged while the label stands, which a failed test takes off.
    if [ "$own" != push ] && { [ -z "$spent" ] || [ -n "$elsewhere" ]; }; then
      [ -z "$left" ] || { echo "#$issue: it was left to the owner"; return 0; }
      runners_red "$run" || return 1
      if [ -z "$red_jobs" ]; then
        echo "#$issue: run $run is red at a step of its own, or in no job, so it is not retried"
        [ -n "$elsewhere" ] || [ "$tries" -gt 0 ] || return 0
        [ -z "$elsewhere" ] || gh issue edit "$issue" --remove-label "$NO_FIX" >/dev/null || return 1
        gh issue comment "$issue" --body "Left open: $url is red at $sha for more than the runner or the network, by the steps GitHub records, so it is retried no more and wants its revert or its fix.

$SIGNED" || return 1
        return 0
      fi
      # A lost label or comment is said again at the next look, and costs the try nothing.
      [ -n "$elsewhere$withdrawn" ] || { other_red "$workflow" "$own" "$again" &&
        { [ -n "$other" ] || say_green_elsewhere "$issue" "$workflow" "$run" "$sha" "$url"; }; } ||
        { echo "::error::#$issue does not say whether its red jobs are green elsewhere"; bad=1; }
    fi
    if [ "$tries" -ge "$total" ]; then
      [ -n "$spent" ] || gh issue comment "$issue" --body "No try left: the \`$conclusion\` at $sha stands after $tries of $total tries, so the rerun, the revert and the close are the owner's from here: $url

$SIGNED" || return 1
      echo "#$issue: no try left"
      return 0
    fi
    if [ "$own" != push ]; then
      # Beside a run still going it could cancel that one under a ref-keyed group, and a dispatched run, which may have
      # deployed, would go back over a newer commit's.
      beside=$(gh api "repos/$GH_REPO/actions/workflows/$workflow/runs?branch=main&per_page=50" --jq "
        [.workflow_runs[] | select(.event | IN($EVENTS[]))]
        | \"\(any(.[]; .status != \"completed\")) \(.[0].head_sha)\"") || return 1
      [ "${beside%% *}" = false ] || { echo "#$issue: another run of the workflow is going"; waiting=1; return 0; }
      [ "$own" = schedule ] || [ "${beside#* }" = "$sha" ] ||
        { echo "#$issue: a newer commit ran after the dispatched run $run, so its rerun is the owner's"; return 0; }
    fi
    waiting=1
    # From the later of the attempt's end and the last try, so a try GitHub refused still spaces the next.
    due=$(((last_at > ended ? last_at : ended) + WAITS[tries] * 60))
    [ "$(date +%s)" -ge "$due" ] || { echo "#$issue: try $((tries + 1)) of $total is not due yet"; return 0; }
    # The attempt and the count change with each try, so a caller tells the next one from this.
    [ -z "$only_due" ] ||
      { echo "due: #$issue try $((tries + 1)) of $total after attempt $attempt of run $run"; return 0; }
    failed=$(gh api "repos/$GH_REPO/actions/runs/$run/jobs?per_page=100" --jq '.jobs[]
      | select(.conclusion | IN("failure", "cancelled", "timed_out"))
      | "- `\(.name)` (\(.conclusion)): " + ([.steps[]? | select(.conclusion | IN("failure", "cancelled", "timed_out"))
        | "`\(.name)`"] | if length == 0 then "no step failed" else join(", ") end)') || return 1
    gh issue comment "$issue" --body "Try $((tries + 1)) of $total: the failed jobs of $url are rerun at $sha, the same commit, ${WAITS[tries]} minutes or more after attempt $attempt ended \`$conclusion\`.

${failed:-- no job of it reads as failed}

$SIGNED" || return 1
    if gh run rerun "$run" --failed; then
      echo "#$issue: try $((tries + 1)) of $total started on run $run"
    elif [ $? -eq 124 ]; then
      # GitHub may have taken it, so the try keeps the attempt its comment names, and the next look reads the run.
      echo "#$issue: try $((tries + 1)) of $total on run $run was not answered"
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
