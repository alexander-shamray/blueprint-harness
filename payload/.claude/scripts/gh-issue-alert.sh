#!/usr/bin/env bash
# `comment` on one of this repository's issues, or `reopen` it and then comment, the text on stdin: how
# `security_alerts.py` names an alert on the issue that tracks its cause. No command is granted it. Exit 2 is an
# argument or an empty text, 5 a text naming a private target, 3 a failed call; the reopening is first, so where
# the comment then fails the issue is open, and the next read comments only the alerts it does not name. Why: docs/commands/dispatch.md, *Security alerts*.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/private-names.sh"

[ "$#" -eq 2 ] && [[ "$1" == comment || "$1" == reopen ]] && [[ "$2" =~ ^[1-9][0-9]*$ ]] ||
  { echo "usage: gh-issue-alert.sh <comment|reopen> <issue-number> < text" >&2; exit 2; }
text=$(cat)
[ -n "${text//[[:space:]]/}" ] || { echo "the text is empty" >&2; exit 2; }
repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner | tr -d '\r') ||
  { echo "cannot resolve this checkout's repository" >&2; exit 3; }
refuse_private_names "$repo" "$text" || exit $?
if [ "$1" = reopen ]; then
  gh_write issue reopen "$2" --repo "$repo" > /dev/null || { echo "cannot reopen #$2" >&2; exit 3; }
fi
printf '%s\n' "$text" | gh_write issue comment "$2" --repo "$repo" --body-file - > /dev/null ||
  { echo "cannot comment on #$2" >&2; exit 3; }
