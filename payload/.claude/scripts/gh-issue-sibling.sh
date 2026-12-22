#!/usr/bin/env bash
# File one defect in the sibling repository whose code it is, or comment on the
# owner's open issue there for its file and symbol. issue_sibling.py decides;
# docs/harness-boundaries.md, *Grant inventory and push helpers*, argues it.
set -euo pipefail

here=$(dirname "${BASH_SOURCE[0]}")
. "$here/pick-python.sh"
pick_python || { echo "no Python 3.12 to file with, so nothing was filed" >&2; exit 3; }
exec $python "$here/issue_sibling.py" "$@"
