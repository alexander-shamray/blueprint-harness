#!/usr/bin/env bash
# Each open issue whose text says or once said `Depends on`, with every text it has had, newest first, as one JSON
# list: `dispatch_board.py` compares a row's *Depends on* with the issue's own section, and an earlier text tells a
# dependency the row copied from one a session wrote (docs/harness/task-list.md, *The events and their calls*).
# `dispatch_board.py` runs it and no command is granted it; of these texts it prints issue references alone.
set -euo pipefail
# One read per fifty open issues, each page's texts with it, so the shared bound would cut a long tracker short; this
# one stays under the dispatcher's `CHILD_TIMEOUT`, as `gh-issue-list.sh`'s does.
GH_READ_BOUND_SECONDS="${GH_READ_BOUND_SECONDS:-100}"
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 0 ] ||
  { echo "usage: gh-issue-depends.sh   (no arguments)" >&2; exit 2; }

# An edit's `diff` is the whole text it left, and the oldest is the text as filed. Past the newest fifty edits an
# issue's older texts are not read, so a dependency only they name reads as a session's, which is kept.
query='query($owner: String!, $name: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 50, after: $endCursor, states: OPEN) {
      pageInfo { hasNextPage endCursor }
      nodes { number body userContentEdits(first: 50) { nodes { diff } } }
    }
  }
}'
pages=$(gh_read api graphql --paginate -F owner='{owner}' -F name='{repo}' -f query="$query" \
  --jq '[.data.repository.issues.nodes[]
         | {number, texts: [.body // "", (.userContentEdits.nodes // [] | .[].diff // empty)]}
         | select(any(.texts[]; test("depends on"; "i")))]')
printf '%s\n' "$pages" | jq -cs 'add // []' | tr -d '\r'
