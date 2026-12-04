#!/usr/bin/env bash
# List this repository's open Dependabot pull requests into `main`, each with its checks in one vocabulary: the read
# a Dependabot night sorts. Read-only, no argument and a fixed field set, so the grant reaches no body or comment.
# Exit 2 is an argument or an unresolved repository, 3 a listing that did not arrive as the JSON expected, 4 one at
# its limit.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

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
rows=$(gh_read pr list --repo "$repo" --state open --author "$AUTHOR" --base main --limit "$LIMIT" \
         --json number,title,author,baseRefName,headRefName,headRefOid,headRepository,isCrossRepository,mergeable,mergeStateStatus,statusCheckRollup) ||
  { echo "cannot list the open pull requests" >&2; exit 3; }
count=$(printf '%s\n' "$rows" | jq 'if type == "array" then length else error("shape") end' 2> /dev/null |
  tr -d '\r') || count=""
[[ "$count" =~ ^[0-9]+$ ]] ||
  { echo "the listing of open pull requests did not arrive as a JSON array" >&2; exit 3; }
[ "$count" -lt "$LIMIT" ] ||
  { echo "the listing of open pull requests holds $LIMIT rows, so it may be cut" >&2; exit 4; }

# A check run is pending until it is completed with a conclusion, and a state outside the vocabulary fails the read:
# a caller sorts by these words, and a check it cannot place must not read as one that passed. A fork's row is kept
# and flagged, by the head repository as well as GitHub's own flag, so the caller can report it and touch nothing.
# Each row is `{number, title, headRefName, headRefOid, isCrossRepository, mergeable, mergeStateStatus, checks}`.
printf '%s\n' "$rows" | jq --arg repo "$repo" --arg author "$AUTHOR" '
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
    | { number, title, headRefName, headRefOid,
        isCrossRepository: (.isCrossRepository != false or (.headRepository.nameWithOwner // "") != $repo),
        mergeable, mergeStateStatus,
        checks: [ (.statusCheckRollup // [])[] | {name: (.name // .context), state: state} ] } ]' 2> /dev/null ||
  { echo "the listing of open pull requests did not arrive as the JSON expected" >&2; exit 3; }
