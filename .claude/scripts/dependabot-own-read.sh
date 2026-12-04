#!/usr/bin/env bash
# Is this pull request wholly Dependabot's, at the head named? Read-only: `dependabot_own` as a command, for a caller
# that sorts before it writes. Exit 0 is yes, 2 arguments, and 3 one line on stderr: opening `foreign:` for one that
# is not, and any other line, `cannot say:` or an unresolved repository, for one no read could judge.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/dependabot-own.sh"
dependabot_bind dependabot-own-read.sh "$@" || exit "$?"
