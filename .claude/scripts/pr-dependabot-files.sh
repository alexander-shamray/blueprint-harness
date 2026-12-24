#!/usr/bin/env bash
# The paths one pull request changes, as a JSON list of names, a renamed file's old one included: what a Dependabot
# night compares with the files the harness manages. Read-only, with a fixed field set. Exit 2 is an argument or an
# unresolved repository, 3 a listing that did not arrive as the JSON expected, 4 one at GitHub's limit.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 1 ] || { echo "usage: pr-dependabot-files.sh <pr-number>" >&2; exit 2; }
[[ "$1" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $1" >&2; exit 2; }
repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
  { echo "cannot resolve this checkout's repository" >&2; exit 2; }
repo="${repo%$'\r'}"
[ -n "$repo" ] || { echo "this checkout's repository resolved to nothing" >&2; exit 2; }

# GitHub lists no more than this many files of a pull request, so a list as long may be cut.
LIMIT=3000
pages=$(gh_read api "repos/$repo/pulls/$1/files?per_page=100" --paginate) ||
  { echo "cannot read the files of pull request #$1" >&2; exit 3; }
# Slurped, since a paginated read prints one array a page. An empty list is no answer: a pull request changes a file.
names=$(printf '%s\n' "$pages" | jq -cs --argjson limit "$LIMIT" '
  if length == 0 or any(.[]; type != "array") then error("shape") else add end
  | if length == 0 or any(.[]; type != "object" or (.filename | type) != "string") then error("shape")
    elif length >= $limit then "cut"
    else [.[] | .filename, (.previous_filename // empty)] end' 2> /dev/null | tr -d '\r') ||
  { echo "the files of pull request #$1 did not arrive as the JSON expected" >&2; exit 3; }
[ "$names" != '"cut"' ] ||
  { echo "pull request #$1 lists $LIMIT files, so the list may be cut" >&2; exit 4; }
printf '%s\n' "$names"
