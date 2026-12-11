#!/usr/bin/env bash
# Writes a `main is red` issue just filed on the open `Red main tracker`, filing the tracker when none is open, so a
# cause that recurs can be counted. Usage: record.sh <issue-number>, with GH_REPO, RUN_ID, RUN_URL, HEAD_SHA and
# WORKFLOW set. A failed read is written, not dropped; a tracker neither found nor filed turns the job red.
set -euo pipefail

[ $# -eq 1 ] && [[ $1 =~ ^[0-9]+$ ]] || { echo "usage: record.sh <issue-number>" >&2; exit 2; }
issue=$1
title='Red main tracker'

# A list as long as its limit may be cut short of the tracker, which would read as no tracker and file a second.
list=$(gh issue list --state open --label tracking --limit 1000 --json number,title)
[ "$(jq length <<<"$list")" -lt 1000 ] || { echo "::error::the tracking issue list reached its limit and may be cut"; exit 1; }
tracker=$(jq -r --arg t "$title" 'map(select(.title == $t)) | .[0].number // empty' <<<"$list")
if [ -z "$tracker" ]; then
  url=$(printf '%s\n' \
    "One comment per \`main is red\` issue filed in this repository: the workflow, the run, the head commit, the" \
    'pull request that brought it, each failed job with the first failure line of its log, and how each failed job' \
    "ended on that pull request's own head, which says why its checks passed." \
    '' \
    'A cause that recurs, two records within seven days or three in all, is worth an issue of its own whose' \
    'work is to remove it (blueprint-harness#1113).' \
    '' \
    'Filed by tools/main-red/record.sh, not by hand or by a sweep.' |
    gh issue create --title "$title" --label tracking --label agent-skip --body-file -)
  tracker=${url##*/}
  [[ $tracker =~ ^[0-9]+$ ]] || { echo "::error::the tracker was not filed: $url"; exit 1; }
fi

# The pull requests the head commit was merged from, each with the head it was merged at; a push straight to `main`
# has none.
if merged=$(gh api "repos/$GH_REPO/commits/$HEAD_SHA/pulls" \
    --jq '.[] | select(.merged_at != null) | "\(.number) \(.head.sha // "")"' 2>/dev/null); then
  prs=$(awk 'NF { printf "%s#%s", (n++ ? ", " : ""), $1 }' <<<"$merged")
  [ -n "$prs" ] || prs='none: the commit reached `main` by no merged pull request'
else
  merged=''
  prs='could not be read'
fi

# Each job of the run's latest attempt that ended and did not pass; a job still running, as main-red is, has no
# conclusion yet.
first_line() {
  # The test runner's own verdict first, then an error annotation, then the exit the runner reported.
  local log=$1 line
  line=$(awk '/^(FAIL|ERROR): / { print; exit }' <<<"$log")
  [ -n "$line" ] || line=$(awk '/##\[error\]/ && !/Process completed with exit code/ { print; exit }' <<<"$log")
  [ -n "$line" ] || line=$(awk '/##\[error\]/ { print; exit }' <<<"$log")
  [ -n "$line" ] || { echo 'no failure line in its log'; return; }
  # A backtick would end the code span the line is shown in, and a long line buries the record.
  line=${line//\`/\'}
  printf '`%s`' "${line:0:200}"
}
failed=''
names=''
if jobs=$(gh api "repos/$GH_REPO/actions/runs/$RUN_ID/jobs?per_page=100" --jq '.jobs[]
    | select(.conclusion != null and .conclusion != "success" and .conclusion != "skipped" and .conclusion != "neutral")
    | [.id, .name, .conclusion] | @tsv'); then
  while IFS=$'\t' read -r id name conclusion; do
    [ -n "$id" ] || continue
    # Each log line opens with its timestamp, which the record does not need.
    if log=$(gh api "repos/$GH_REPO/actions/jobs/$id/logs" 2>/dev/null | sed -E 's/^[0-9]{4}-[0-9T:.-]+Z //'); then
      line=$(first_line "$log")
    else
      line='its log could not be read'
    fi
    failed+="- \`$name\` ($conclusion): $line"$'\n'
    names+="$name"$'\n'
  done <<<"$jobs"
else
  failed='- the run'"'"'s jobs could not be read'$'\n'
fi
[ -n "$failed" ] || failed='- no job of its latest attempt has ended unpassed yet'$'\n'

# Why the pull request's own checks passed: how each failed job ended in its runs on the head it was merged at, and
# how many commits of the `main` it landed on that head lacked. It lands by rebase, so of the commits `main` holds past
# that head, as many as the head holds of its own are their copies, and the rest are the ones its runs never saw.
own_checks() {
  local number=$1 head=$2 ids id ended='' counts unseen name state verdict='' jobs=''
  [ -n "$head" ] || { echo "- #$number: its head could not be read"; return; }
  # Every `pull_request` run on that head, newest first, so a rerun's verdict on a job is the one kept.
  ids=$(gh api "repos/$GH_REPO/actions/runs?head_sha=$head&event=pull_request&per_page=100" \
    --jq '.workflow_runs[].id' 2>/dev/null) ||
    { echo "- #$number: the runs on its head ${head:0:7} could not be read"; return; }
  for id in $ids; do
    ended+=$(gh api "repos/$GH_REPO/actions/runs/$id/jobs?per_page=100" \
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
  if counts=$(gh api "repos/$GH_REPO/compare/$head...$HEAD_SHA" --jq '"\(.ahead_by) \(.behind_by)"' 2>/dev/null) &&
      [[ $counts =~ ^([0-9]+)\ ([0-9]+)$ ]] && [ "${BASH_REMATCH[1]}" -ge "${BASH_REMATCH[2]}" ]; then
    unseen=$((BASH_REMATCH[1] - BASH_REMATCH[2]))
  else
    unseen=''
  fi
  # Every failed job passed on the head: what of `main` the head lacked is all that tells the cases apart.
  if [ -z "$verdict" ] && [ -z "$unseen" ]; then
    verdict='unknown: each failed job passed on its head, and what of `main` it lacked could not be read'
  elif [ -z "$verdict" ] && [ "$unseen" -gt 0 ]; then
    verdict='together: each failed job passed on its head, so the fault came with the commits of `main` it lacked,'
    verdict+=' or is a flake'
  elif [ -z "$verdict" ]; then
    verdict='unexplained: each failed job passed on its head, which held all of `main`: a selection inside the job,'
    verdict+=' or a flake'
  fi
  printf -- '- #%s at %s, lacking %s commits of the `main` it landed on: %s\n%s' \
    "$number" "${head:0:7}" "${unseen:-an unread number of}" "$verdict" "$jobs"
}
why=''
if [ -z "$names" ]; then
  why='- no failed job to ask about'$'\n'
else
  while read -r number head; do
    [ -n "$number" ] || continue
    why+=$(own_checks "$number" "$head" </dev/null)$'\n'
  done <<<"$merged"
  [ -n "$why" ] || why='- no merged pull request to ask about'$'\n'
fi

printf '%s\n' \
  "#$issue: the \`$WORKFLOW\` push run on \`main\` was red at $HEAD_SHA: $RUN_URL" \
  '' \
  "- Pull request: $prs" \
  '- Failed jobs:' \
  '' \
  "$failed" \
  '- Why its own checks passed:' \
  '' \
  "$why" \
  "Cause: the line #$issue closes on, its pull request's \`| Cause |\` row or its closing comment's \`Cause:\`." \
  '' \
  'Commented by tools/main-red/record.sh.' |
  gh issue comment "$tracker" --body-file -
echo "recorded #$issue on #$tracker"
