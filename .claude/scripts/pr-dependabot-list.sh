#!/usr/bin/env bash
# List this repository's open Dependabot pull requests into `main`, each with its checks in one vocabulary: the read
# a Dependabot night sorts. Read-only, no argument and a fixed field set, so the grant reaches no body or comment.
# Exit 2 is an argument or an unresolved repository, 3 a listing that did not arrive as the JSON expected, 4 one at
# its limit.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/gh-checks-actions.sh"
DUPLICATES_YIELD=1

[ "$#" -eq 0 ] ||
  { echo "usage: pr-dependabot-list.sh   (no arguments)" >&2; exit 2; }

repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
  { echo "cannot resolve this checkout's repository" >&2; exit 2; }
repo="${repo%$'\r'}"
# Blank counts as missing: the head-repository comparison below would then pass a row whose own is absent.
[ -n "$repo" ] ||
  { echo "this checkout's repository resolved to nothing" >&2; exit 2; }

# The login `gh` filters and prints for the app. A listing of exactly the limit may be a prefix, so it is refused
# before the filter, not returned short.
AUTHOR='app/dependabot'
LIMIT=200
FIELDS=number,title,author,baseRefName,headRefName,headRefOid,headRepository,isCrossRepository,mergeable
FIELDS="$FIELDS,mergeStateStatus,createdAt"
listing() {
  gh_read pr list --repo "$repo" --state open --author "$AUTHOR" --base main --limit "$LIMIT" --json "$1"
}
# Settling a stuck job takes some two minutes a head, so past this second the rest wait for a later listing: half of
# what deps_run.py gives this one.
SETTLE_UNTIL="${PR_DEPENDABOT_SETTLE_SECONDS:-450}"
# The most checks a listing gives of one head, `gh pr list` leaving out the rest unsaid.
CONTEXTS=100
refusal=$(mktemp)
by_head=$(mktemp)
trap 'ended=$?; rm -f "$refusal" "$by_head"; limit_ends "$ended"' EXIT
rc=0
from_jobs=""
rows=$(listing "$FIELDS,statusCheckRollup" 2> "$refusal") || rc=$?
# A token refused the rollup, a fine-grained one's answer in a private repository, lists without it and reads each
# head's checks as the Actions jobs, in the rollup's shape, so the one program below sorts either listing.
if [ "$rc" -ne 0 ] && token_refused "$refusal"; then
  bare=$(listing "$FIELDS") ||
    { echo "cannot list the open pull requests" >&2; exit 3; }
  heads=$(printf '%s\n' "$bare" |
    jq -r 'if type == "array" then .[].headRefOid else error("shape") end' 2> /dev/null | tr -d '\r') ||
    { echo "the listing of open pull requests did not arrive as a JSON array" >&2; exit 3; }
  # Each head's rollup goes to a file, a line a head, and reaches jq from there: every head's checks on one
  # command line would overrun a native jq's on Windows. A head whose checks cannot be read is an unread listing.
  while IFS= read -r head; do
    [ -n "$head" ] || continue
    [[ "$head" =~ ^[0-9a-f]{40}$ ]] ||
      { echo "a head in the listing of open pull requests did not arrive as a commit" >&2; exit 3; }
    rollup=$(actions_rollup "$repo" "$head") ||
      { echo "cannot read the checks of $head" >&2; exit 3; }
    printf '%s\n' "$rollup" | jq -c --arg head "$head" '{head: $head, rollup: .}' >> "$by_head"
  done < <(printf '%s\n' "$heads")
  rows=$(printf '%s\n' "$bare" | jq --slurpfile heads "$by_head" '
    (reduce $heads[] as $one ({}; .[$one.head] = $one.rollup)) as $rollups
    | map(. + {statusCheckRollup: $rollups[.headRefOid]})') ||
    { echo "the listing of open pull requests did not arrive as the JSON expected" >&2; exit 3; }
  rc=0
  from_jobs=1
fi
[ "$rc" -eq 0 ] ||
  { cat "$refusal" >&2; echo "cannot list the open pull requests" >&2; exit 3; }
count=$(printf '%s\n' "$rows" | jq 'if type == "array" then length else error("shape") end' 2> /dev/null |
  tr -d '\r') || count=""
[[ "$count" =~ ^[0-9]+$ ]] ||
  { echo "the listing of open pull requests did not arrive as a JSON array" >&2; exit 3; }
[ "$count" -lt "$LIMIT" ] ||
  { echo "the listing of open pull requests holds $LIMIT rows, so it may be cut" >&2; exit 4; }

# A row at that many checks is read again by `gh pr view`, which pages through them all. The whole row is taken from
# that one read, since the head may have moved since the listing. The jobs, read above, are never cut unsaid.
full=""
[ -n "$from_jobs" ] || full=$(printf '%s\n' "$rows" | jq -r --argjson most "$CONTEXTS" '
  .[] | select(type == "object" and (.statusCheckRollup // [] | length) >= $most) | .number' 2> /dev/null |
  tr -d '\r') ||
  { echo "the listing of open pull requests did not arrive as the JSON expected" >&2; exit 3; }
if [ -n "$full" ]; then
  while IFS= read -r number; do
    [[ "$number" =~ ^[1-9][0-9]*$ ]] ||
      { echo "a number in the listing of open pull requests did not arrive as one" >&2; exit 3; }
    whole=$(gh_read pr view "$number" --repo "$repo" --json "$FIELDS,statusCheckRollup") ||
      { echo "cannot read the checks of pull request #$number" >&2; exit 3; }
    printf '%s\n' "$whole" | jq -ce --argjson number "$number" '
      if .number == $number and (.statusCheckRollup | type) == "array" then . else error("shape") end' \
      2> /dev/null >> "$by_head" ||
      { echo "pull request #$number did not arrive as the JSON expected" >&2; exit 3; }
  done < <(printf '%s\n' "$full")
  rows=$(printf '%s\n' "$rows" | jq --slurpfile again "$by_head" '
    (reduce $again[] as $one ({}; .[$one.number | tostring] = $one)) as $whole
    | map($whole[.number | tostring] // .)' 2> /dev/null) ||
    { echo "the listing of open pull requests did not arrive as the JSON expected" >&2; exit 3; }
fi

# A head's rollup holds a fork's runs at the same commit too, so each head's runs are read for the ones to leave out.
# One with no check has none, and is passed over here, before a process is started for it.
: > "$by_head"
while IFS= read -r one; do
  [ -n "$one" ] || continue
  head=$(printf '%s\n' "$one" | jq -r .head | tr -d '\r')
  [[ "$head" =~ ^[0-9a-f]{40}$ ]] ||
    { echo "a head in the listing of open pull requests did not arrive as a commit" >&2; exit 3; }
  foreign_runs "$repo" "$head" "$(printf '%s\n' "$one" | jq -c .rollup)" >> "$by_head" ||
    { echo "cannot read the checks of $head" >&2; exit 3; }
done < <(printf '%s\n' "$rows" | jq -c '.[] | select(type == "object" and .statusCheckRollup != null
           and .statusCheckRollup != []) | {head: .headRefOid, rollup: .statusCheckRollup}' 2> /dev/null)

# A finished job GitHub leaves unfinished is settled from its head's jobs, as pr-checks.sh settles it, or a green bump
# would wait for a night that never sees it settle; a head with none costs no read.
ended=$(printf '%s\n' "$rows" | jq -r "$ROLLUP_ENDED"'
  .[] | select(type == "object" and any((.statusCheckRollup // [])[]?; ended_job != null)) | .headRefOid' \
  2> /dev/null | tr -d '\r') ||
  { echo "the listing of open pull requests did not arrive as the JSON expected" >&2; exit 3; }
jobs="{}"
while IFS= read -r head; do
  [ -n "$head" ] || continue
  [ "$SECONDS" -lt "$SETTLE_UNTIL" ] || break
  [[ "$head" =~ ^[0-9a-f]{40}$ ]] ||
    { echo "a head in the listing of open pull requests did not arrive as a commit" >&2; exit 3; }
  found=$(settled_jobs "$repo" "$head") ||
    { echo "cannot read the checks of $head" >&2; exit 3; }
  jobs=$(printf '%s\n%s\n' "$jobs" "$found" | jq -sc add)
done < <(printf '%s\n' "$ended")

# A check run is pending until it is completed with a conclusion, and a state outside the vocabulary fails the read:
# a caller sorts by these words, and a check it cannot place must not read as one that passed. A fork's row is kept
# and flagged, by the head repository as well as GitHub's own flag, so the caller can report it and touch nothing.
# Each row is `{number, title, headRefName, headRefOid, createdAt, isCrossRepository, mergeable, mergeStateStatus,
# checks}`.
printf '%s\n' "$rows" |
  jq --arg repo "$repo" --arg author "$AUTHOR" --argjson jobs "$jobs" --slurpfile foreign "$by_head" \
    "$ROLLUP_NEWEST$ROLLUP_ENDED"'
  def known: if . == "success" or . == "skipped" or . == "neutral" or . == "failure" or . == "cancelled"
                or . == "timed_out" or . == "action_required" or . == "startup_failure" or . == "stale"
                or . == "error" or . == "pending" then . else error("state") end;
  def state:
    if .__typename == "CheckRun" then
      if .status != "COMPLETED" or (.conclusion // "") == "" then "pending" else .conclusion | ascii_downcase end
    elif .__typename == "StatusContext" then
      .state | ascii_downcase | if . == "expected" then "pending" else . end
    else error("kind") end
    | known;
  [ .[]
    | select(.author.login == $author and .baseRefName == "main")
    | { number, title, headRefName, headRefOid, createdAt,
        isCrossRepository: (.isCrossRepository != false or (.headRepository.nameWithOwner // "") != $repo),
        mergeable, mergeStateStatus,
        checks: [ (.statusCheckRollup // []
                   | if type == "array" then own_runs($foreign | add // []) | map(settle($jobs)) | newest else . end)[]
                  | {name: (.name // .context), state: state} ] } ]' 2> /dev/null ||
  { echo "the listing of open pull requests did not arrive as the JSON expected" >&2; exit 3; }
