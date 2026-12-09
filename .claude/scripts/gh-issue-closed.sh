#!/usr/bin/env bash
# How one of this repository's issues stands: `OPEN`, `LANDED <when>` where a merge into main closed it last, or
# `CLOSED <when>` where anything else did. `dispatch_board.py` runs it for a sync an issue holds
# (docs/commands/dispatch.md, *Sync pull requests*) and no command is granted it; it prints none of the issue's text.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 1 ] || { echo "usage: gh-issue-closed.sh <issue-number>" >&2; exit 2; }
issue="$1"
[[ "$issue" =~ ^[1-9][0-9]*$ ]] || { echo "issue must be a positive number: $issue" >&2; exit 2; }

# A commit closes an issue only from the default branch, so its closer is a landing as a merged pull request's is.
query='query($owner: String!, $repo: String!, $issue: Int!) { repository(owner: $owner, name: $repo) {
  issue(number: $issue) { state timelineItems(last: 1, itemTypes: CLOSED_EVENT) { nodes { ... on ClosedEvent {
    createdAt closer { __typename ... on PullRequest { merged baseRefName } } } } } } } }'
filter='.data.repository.issue | if .state == "OPEN" then "OPEN" else .timelineItems.nodes[0] |
  (if .closer.__typename == "Commit" or (.closer.merged == true and .closer.baseRefName == "main")
   then "LANDED" else "CLOSED" end) + " " + .createdAt end'
said=$(gh_read api graphql -F owner='{owner}' -F repo='{repo}' -F issue="$issue" -f query="$query" --jq "$filter" |
         tr -d '\r') ||
  { echo "cannot read #$issue" >&2; exit 3; }
[[ "$said" =~ ^(OPEN|(LANDED|CLOSED)\ [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z)$ ]] ||
  { echo "#$issue reads '${said:0:80}', not an open or closed issue" >&2; exit 3; }
echo "$said"
