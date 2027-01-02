#!/usr/bin/env bash
# One pull request's changed paths as a JSON list, a renamed file's old one included, for a Dependabot night.
# With `carried`, `true` or `false`: whether every file is modified, with all its added lines and none of its
# removed ones in the harness's payload on its default branch. Read-only, with a fixed field set.
# Exit 2: an argument or the repository. 3: a read not as expected. 4: a file list at GitHub's limit.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 1 ] || { [ "$#" -eq 2 ] && [ "$2" = carried ]; } ||
  { echo "usage: pr-dependabot-files.sh <pr-number> [carried]" >&2; exit 2; }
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
[ "$#" -eq 2 ] || { printf '%s\n' "$names"; exit 0; }

# Files, not arguments: a lockfile's patch outgrows a Windows command line.
work=$(mktemp -d)
trap 'ended=$?; rm -rf "$work"; limit_ends "$ended"' EXIT
printf '%s\n' "$pages" > "$work/pages"
count=$(jq -s 'add | length' "$work/pages" | tr -d '\r')
for ((i = 0; i < count; i++)); do
  # Anything but a modification with a patch that adds a line leaves nothing to compare.
  path=$(jq -rs --argjson i "$i" '
    add[$i] | select(.status == "modified" and ((.patch // "") | test("(^|\n)\\+"))) | .filename | split("/")
    | map(@uri) | join("/")' "$work/pages" | tr -d '\r')
  [ -n "$path" ] || { echo false; exit 0; }
  gh_read api "repos/alexander-shamray/blueprint-harness/contents/payload/$path" \
    -H 'Accept: application/vnd.github.raw+json' > "$work/payload" ||
    { echo "cannot read the payload's copy of a file of pull request #$1" >&2; exit 3; }
  held=$(jq -s --argjson i "$i" --rawfile payload "$work/payload" '
    def lines: split("\n") | map(rtrimstr("\r"));
    ($payload | lines) as $have | (add[$i].patch | lines) as $patch
    | def changed($sign): [$patch[] | select(startswith($sign)) | .[1:]];
    (changed("+") - $have | length) == 0
    and (changed("-") as $gone | $gone - ($gone - $have) | length) == 0' "$work/pages" | tr -d '\r')
  [ "$held" = true ] || { echo false; exit 0; }
done
echo true
