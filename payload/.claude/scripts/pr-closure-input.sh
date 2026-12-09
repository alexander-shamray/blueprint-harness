#!/usr/bin/env bash
# Feed the closure gate — a PR's number, url, body, commits, GitHub's own
# closing-issue parse, the head oid and the author, as JSON on stdout.
# Read-only, fixed field set.

# pr.md reads through this rather than holding a `gh pr view` grant. The field
# set is exactly what closure_gate.py reads, fixed because a caller that
# chooses its own fields can choose `reviews`, the unfiltered route the feed
# helpers exist to close.

# `body` and `commits` cross here on purpose: both are the repository's own
# text. The gate that parses them is one reader, and the session that rewrites
# its own branch's description is the other, which takes them as data.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
pr="${1:?usage: pr-closure-input.sh <pr-number>}"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number" >&2; exit 2; }
gh_read pr view "$pr" --json number,url,body,commits,closingIssuesReferences,headRefOid,author
