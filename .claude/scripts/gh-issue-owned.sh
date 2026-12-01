#!/usr/bin/env bash
# The numbers of the issues /dispatch may launch, as one JSON list: those the repository owner opened, and those a
# workflow of the repository opened under a title `ADMITTED` names (`docs/harness-boundaries.md`, *Headless
# dispatched sessions*). `gh-issue-suppresses.sh`'s test over every issue at once, so no reader holds a login; a
# failed read exits non-zero and never reads as an empty list.
set -euo pipefail

[ "$#" -eq 0 ] ||
  { echo "usage: gh-issue-owned.sh   (no arguments)" >&2; exit 2; }

owner=$(gh repo view --json owner --jq .owner.login) ||
  { echo "could not resolve the repository owner from this checkout" >&2; exit 3; }
[ -n "$owner" ] ||
  { echo "the repository owner resolved to an empty login" >&2; exit 3; }

# The workflow token's login, flagged a bot, which no account can take: only a workflow run here writes as it.
BOT="app/github-actions"
# Exact titles whose filing workflow puts no text an outside account controls into the issue, each workflow read for
# that in every target; `main-red-open.sh`'s red-main titles are admitted by its own rule below. Read before adding.
ADMITTED=(
  "A sync run failed, so a target may be behind the payload"
  "drift pin is behind blueprint-backend's main"
)

# `--state all`, so a closed issue's row reads as the owner's rather than a
# stranger's; a cut list is refused as `gh-issue-list.sh` refuses one.
limit=5000
list=$(gh issue list --state all --limit "$limit" --json number,author,title)
count=$(printf '%s\n' "$list" | jq length | tr -d '\r')
[ "$count" -lt "$limit" ] ||
  { echo "gh-issue-owned: $count issues is the limit, so the list may be cut; raise it here" >&2; exit 3; }
printf '%s\n' "$list" |
  jq -c --arg owner "$owner" --arg bot "$BOT" '
    [.[] | (.title // "") as $title
     | select(.author.login == $owner or
              (.author.login == $bot and .author.is_bot == true and
               (($title | IN($ARGS.positional[])) or $title == "main is red" or
                ($title | startswith("main is red: ")))))
     | .number]' --args "${ADMITTED[@]}" | tr -d '\r'
