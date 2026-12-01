#!/usr/bin/env bash
# Unstage paths, and nothing else: `git reset HEAD -- <pathspec>...`, with the
# separator written here and no argument allowed to begin with '-'. No grant
# narrows to this: `docs/harness-boundaries.md`, *Prefix grants and wildcard
# denies*.
set -euo pipefail
[ "$#" -ge 1 ] || { echo "usage: git-unstage.sh <path>..." >&2; exit 2; }
for p in "$@"; do
  case "$p" in
    -*) echo "path may not start with '-': $p" >&2; exit 2 ;;
    *) : ;;
  esac
done
git reset HEAD -- "$@"
