#!/usr/bin/env bash
# Ask Dependabot to rebase one of its own pull requests: one comment with a fixed body, on a pull request
# `dependabot_own` answers for at the head named. Nothing a caller passes reaches the body, so the helper cannot be
# made to post anything else. Exit 2 is arguments, 3 a refusal with one line, and anything else `gh`'s own.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/dependabot-own.sh"
dependabot_bind gh-pr-dependabot-rebase.sh "$@" || exit "$?"
pr="$1"
repo="$DEPENDABOT_REPO"

gh_once pr comment "$pr" --repo "$repo" --body '@dependabot rebase'
