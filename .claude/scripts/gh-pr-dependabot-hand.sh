#!/usr/bin/env bash
# Close one of Dependabot's own pull requests that changes only files the harness manages, naming the harness issue
# that makes the bump instead: one comment with a fixed body but for the issue's number, on a pull request
# `dependabot_own` answers for at the head named. Exit 2 is arguments, 3 a refusal with one line, and anything else
# `gh`'s own.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/dependabot-own.sh"
[ "$#" -eq 3 ] || { echo "usage: gh-pr-dependabot-hand.sh <pr-number> <head-oid> <harness-issue>" >&2; exit 2; }
[[ "$3" =~ ^[1-9][0-9]*$ ]] || { echo "harness issue must be a number: $3" >&2; exit 2; }
dependabot_bind gh-pr-dependabot-hand.sh "$1" "$2" || exit "$?"

body="Every file this changes is managed by alexander-shamray/blueprint-harness, so the bump is made there and reaches"
body+=" this repository with a harness sync: alexander-shamray/blueprint-harness#$3."
gh_once pr close "$1" --repo "$DEPENDABOT_REPO" --comment "$body"
