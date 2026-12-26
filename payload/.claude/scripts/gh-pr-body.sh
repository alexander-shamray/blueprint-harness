#!/usr/bin/env bash
# Replace the description of this branch's open pull request: /ship's answer to a red closure gate. A raw `gh pr edit`
# grant is a prefix match, so it would reach any pull request, and its title, base and labels; this takes a number,
# which has to be the branch's own, and a body file gh-pr-create.sh would take
# (`docs/harness-boundaries.md`, *Grant inventory and push helpers*). Exit 4 is a body the checks below refuse.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/published-text.sh"
. "$(dirname "${BASH_SOURCE[0]}")/private-names.sh"
. "$(dirname "${BASH_SOURCE[0]}")/git-pr-rewrite.sh"

[ "$#" -eq 2 ] ||
  { echo "usage: gh-pr-body.sh <pr-number> <body-file>, the file under artifacts/" >&2; exit 2; }
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $pr" >&2; exit 2; }
this_checkout
body=$(text_input "$2")
[ -s "$checkout/$body" ] || { echo "the body is empty: $body" >&2; exit 2; }
own_open_pr "$pr"
this_repository

live=$(mktemp)
trap 'ended=$?; rm -f -- "$live"; limit_ends "$ended"' EXIT
gh_read pr view "$pr" --repo "$repo" --json body --jq '.body // ""' > "$live" ||
  { echo "cannot read the description of pull request #$pr" >&2; exit 3; }
judge 4 run_python pr_body_rows.py "$live" "$checkout/$body"
judge 4 closure_gate --repository "$repo" --body "$checkout/$body"
judge 4 names_no_private "$repo" "$(< "$checkout/$body")"

# The REST update, which sends the body and nothing else: `gh pr edit` also reads projects, which a fine-grained token
# may not. The path stays relative to the checkout, as gh-pr-create.sh's does, and the `cd` comes after the judging,
# which finds the gates from a path the caller may have spelled relative to its own directory.
cd "$checkout"
gh_write api --method PATCH "repos/$repo/pulls/$pr" -F "body=@$body" --jq .html_url || {
  rc=$?
  [ "$NETWORK_DROPPED" -eq 0 ] || echo "network: the update of pull request #$pr's description got no answer" >&2
  exit "$rc"; }

# Removed once published, and only then, as gh-pr-create.sh removes its own.
rm -f -- "$body"
