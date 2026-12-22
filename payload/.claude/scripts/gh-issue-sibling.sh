#!/usr/bin/env bash
# File one defect in the sibling repository whose code it is, or comment on the
# owner's open issue there for its file and symbol. issue_sibling.py decides;
# docs/harness-boundaries.md, *Grant inventory and push helpers*, argues it.
set -euo pipefail

here=$(dirname "${BASH_SOURCE[0]}")
. "$here/pick-python.sh"
pick_python || { echo "no Python 3.12 to file with, so nothing was filed" >&2; exit 3; }
# Git Bash rewrites an argument opening with a slash for a native child, so a symbol such as `/health` would reach
# Python as a Windows path. Nothing is converted then, the script's own path by hand.
script="$here/issue_sibling.py"
if command -v cygpath >/dev/null 2>&1; then script=$(cygpath -m "$script"); fi
MSYS2_ARG_CONV_EXCL='*' exec $python "$script" "$@"
