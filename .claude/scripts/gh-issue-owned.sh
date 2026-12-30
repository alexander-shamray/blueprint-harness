#!/usr/bin/env bash
# The numbers of the issues /dispatch may launch, as one JSON list: those the repository owner opened, and those a
# workflow of the repository opened under a title `ADMITTED` names (`docs/harness-boundaries.md`, *Headless
# dispatched sessions*). `gh-issue-suppresses.sh`'s test over every issue at once, so no reader holds a login; a
# failed read exits non-zero and never reads as an empty list.
set -euo pipefail
# Each read bounded, so a GitHub that hangs ends as 124, which `dispatch_board.py` reads as GitHub down rather than
# as a refusal a person answers. Both reads together stay under its child limit, `CHILD_TIMEOUT`, which would cut a
# hang in the second one with no such line.
GH_READ_BOUND_SECONDS="${GH_READ_BOUND_SECONDS:-50}"
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 0 ] ||
  { echo "usage: gh-issue-owned.sh   (no arguments)" >&2; exit 2; }

owner=$(gh_read repo view --json owner --jq .owner.login) ||
  { rc=$?; echo "could not resolve the repository owner from this checkout" >&2
    [ "$rc" -eq 124 ] || rc=3; exit "$rc"; }
[ -n "$owner" ] ||
  { echo "the repository owner resolved to an empty login" >&2; exit 3; }

# The workflow token's login, flagged a bot, which no account can take: only a workflow run here writes as it.
BOT="app/github-actions"
# Exact titles whose filing workflow puts no text an outside account controls into the issue, each workflow read for
# that in every target; `main-red-open.sh`'s red-main titles are admitted by its own rule below. Read before adding.
ADMITTED=(
  "A sync run failed, so a target may be behind the payload"
  "A copy under targets/ is stale, though every sync passed"
  "drift pin is behind blueprint-backend's main"
  "Action pins are behind their newest release"
  "The harness suite's slices are out of balance"
)
# A recurring red main's title, which the red-main recorder writes with the failed test's id and nothing else: the
# pattern holds the suffix to that id's characters, unittest's or a .NET runner's, so no title it admits carries text
# from outside the code.
RECURS="\\AA red main's cause recurs: ((FAIL|ERROR): [A-Za-z0-9_]+ \\([A-Za-z0-9_.]+\\)"
RECURS+="|[Ff]ailed [A-Za-z0-9_]+(\\.[A-Za-z0-9_+]+)+)\\z"

# `--state all`, so a closed issue's row reads as the owner's rather than a
# stranger's; a cut list is refused as `gh-issue-list.sh` refuses one.
limit=5000
list=$(gh_read issue list --state all --limit "$limit" --json number,author,title)
count=$(printf '%s\n' "$list" | jq length | tr -d '\r')
[ "$count" -lt "$limit" ] ||
  { echo "gh-issue-owned: $count issues is the limit, so the list may be cut; raise it here" >&2; exit 3; }
printf '%s\n' "$list" |
  jq -c --arg owner "$owner" --arg bot "$BOT" --arg recurs "$RECURS" '
    [.[] | (.title // "") as $title
     | select(.author.login == $owner or
              (.author.login == $bot and .author.is_bot == true and
               (($title | IN($ARGS.positional[])) or $title == "main is red" or
                ($title | startswith("main is red: ")) or ($title | test($recurs)))))
     | .number]' --args "${ADMITTED[@]}" | tr -d '\r'
