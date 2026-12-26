#!/usr/bin/env bash
# Judge this branch's commits by the commit gate before they are pushed, and refuse a message naming a private target
# where the repository is not private, which no gate in CI can: its log would print the name. With no argument no
# pull request exists, so the `PR:` trailer is not asked for; with its number the form's answer is the one CI gives. A
# helper rather than the gate's own path, since a worktree session may be refused a command line naming `.github/`.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/published-text.sh"
. "$(dirname "${BASH_SOURCE[0]}")/private-names.sh"

[ "$#" -le 1 ] || { echo "usage: commit-form.sh [<pr-number>]" >&2; exit 2; }
if [ "$#" -eq 1 ]; then
  [[ "$1" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $1" >&2; exit 2; }
  commit_gate --pr "$1" origin/main HEAD
else
  commit_gate --unpublished origin/main HEAD
fi
this_repository
named=0
names_no_private "$repo" "$(git log --format=%B origin/main..HEAD)" || named=$?
case "$named" in
  0) ;;
  1) echo "git log -i --grep=<that name> origin/main..HEAD finds the commit whose message holds it" >&2; exit 1 ;;
  *) echo "the messages could not be judged for a private target's name" >&2; exit 3 ;;
esac
echo "every commit of origin/main..HEAD keeps the form"
