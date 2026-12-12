#!/usr/bin/env bash
# Every issue a sweep de-duplicates against, with a fixed field set.

# A prefix grant on `gh issue list` lets the caller ask for `--json author`,
# the one field the issue helpers exist to withhold, or dump every body at
# once. So the field set is spelled here and the caller chooses nothing, the
# shape `pr-for-branch.sh` uses.

# `labels` stays because the sweeps apply and read them; `author` does not,
# because `gh-issue-suppresses.sh` and `gh-issue-owned.sh` decide authorship
# in code, and `body` does not, because `gh-issue-text.sh` hands one over
# at a time. `updatedAt` is how `/dispatch` knows a body it read earlier in
# the night has been edited since, and reads it again.

# `stateReason` is kept only on an issue closed with nothing landed, which a
# `/deps` night must not read as repaired; on the rest it costs every reader.
set -euo pipefail
# The read bounded, so a GitHub that hangs ends as 124 and a line naming the call, which `dispatch_board.py` reads as
# GitHub down. The list is one page per hundred issues, about a second each, so the shared bound would end a healthy
# read short of `limit`; this one stays under the dispatcher's `CHILD_TIMEOUT`, which would cut a hang with no line.
GH_READ_BOUND_SECONDS="${GH_READ_BOUND_SECONDS:-100}"
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 0 ] ||
  { echo "usage: gh-issue-list.sh   (no arguments)" >&2; exit 2; }

# `--state all`, because the sweeps de-duplicate against closed issues too. gh
# cuts a list at `--limit` without a word, and a de-duplication gate that cannot
# see an issue reports a duplicate as new, so a list as long as the limit is
# refused rather than read as whole.
limit=5000
list=$(gh_read issue list --state all --limit "$limit" --json number,title,state,labels,updatedAt,stateReason \
  --jq 'map(if .stateReason == "NOT_PLANNED" or .stateReason == "DUPLICATE" then . else del(.stateReason) end)')
count=$(printf '%s\n' "$list" | jq length | tr -d '\r')
[ "$count" -lt "$limit" ] ||
  { echo "gh-issue-list: $count issues is the limit, so the list may be cut; raise it here" >&2; exit 3; }
printf '%s\n' "$list"
