#!/usr/bin/env bash
# `OPEN` or `CLOSED`: one issue of a named repository, for a *Depends on* cell naming another repository's
# (docs/harness/task-list.md, *Placing a row in Remaining*). `dispatch_board.py` runs it and no command is granted
# it; the state is all it prints, so none of that repository's text reaches the dispatcher.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 2 ] ||
  { echo "usage: gh-issue-state.sh <owner>/<repo> <issue-number>" >&2; exit 2; }
repo="$1" issue="$2"
[[ "$repo" =~ ^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$ && "${repo#*/}" != . && "${repo#*/}" != .. ]] ||
  { echo "not an <owner>/<repo>: $repo" >&2; exit 2; }
[[ "$issue" =~ ^[1-9][0-9]*$ ]] ||
  { echo "issue must be a positive number: $issue" >&2; exit 2; }

# GitHub answers a pull request's number here too, and a closed one is no finished issue.
state=$(gh_read api "repos/$repo/issues/$issue" --jq 'if .pull_request then "pull request" else .state end' |
          tr -d '\r') ||
  { echo "cannot read $repo#$issue" >&2; exit 3; }
case "$state" in
  open) echo OPEN ;;
  closed) echo CLOSED ;;
  *) echo "$repo#$issue reads '$state', not an open or closed issue" >&2; exit 3 ;;
esac
