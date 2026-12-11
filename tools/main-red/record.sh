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
    'pull request that brought it, and each failed job with the first failure line of its log.' \
    '' \
    'A cause that recurs, two records within seven days or three in all, is worth an issue of its own whose' \
    'work is to remove it (blueprint-harness#1113).' \
    '' \
    'Filed by tools/main-red/record.sh, not by hand or by a sweep.' |
    gh issue create --title "$title" --label tracking --label agent-skip --body-file -)
  tracker=${url##*/}
  [[ $tracker =~ ^[0-9]+$ ]] || { echo "::error::the tracker was not filed: $url"; exit 1; }
fi

# The pull requests the head commit was merged from; a push straight to `main` has none.
prs=$(gh api "repos/$GH_REPO/commits/$HEAD_SHA/pulls" \
  --jq 'map(select(.merged_at != null) | "#\(.number)") | join(", ")' 2>/dev/null) || prs='could not be read'
[ -n "$prs" ] || prs='none: the commit reached `main` by no merged pull request'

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
  done <<<"$jobs"
else
  failed='- the run'"'"'s jobs could not be read'$'\n'
fi
[ -n "$failed" ] || failed='- no job of its latest attempt has ended unpassed yet'$'\n'

printf '%s\n' \
  "#$issue: the \`$WORKFLOW\` push run on \`main\` was red at $HEAD_SHA: $RUN_URL" \
  '' \
  "- Pull request: $prs" \
  '- Failed jobs:' \
  '' \
  "$failed" \
  "Cause: the line #$issue closes on, its pull request's \`| Cause |\` row or its closing comment's \`Cause:\`." \
  '' \
  'Commented by tools/main-red/record.sh.' |
  gh issue comment "$tracker" --body-file -
echo "recorded #$issue on #$tracker"
