#!/usr/bin/env bash
# File one defect in the sibling repository whose code it is: closed-set kind,
# severity and area, the file and the symbol it is in, title and body as bytes on
# stdin with the route's last line. The owner's open issue there naming both takes
# the text as a comment. issue_sibling.py decides; docs/harness-boundaries.md,
# *Grant inventory and push helpers*, argues it.
set -euo pipefail

here=$(dirname "${BASH_SOURCE[0]}")
. "$here/pick-python.sh"
pick_python || { echo "no Python 3.12 to file with, so nothing was filed" >&2; exit 3; }
exec $python "$here/issue_sibling.py" "$@"
