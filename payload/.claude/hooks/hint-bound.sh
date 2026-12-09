#!/usr/bin/env bash
# Runs one index hint hook, `hint-bound.sh <event> <hook>.py`, under a bound shorter than the harness's own: a hook
# the harness kills has its output discarded, so a stalled launcher left no sign the hint had not run. Past the
# bound, or on any non-zero exit, this prints the line below instead, and it exits 0 either way because exit 2
# erases the prompt. Why the bound is here: docs/harness-boundaries.md (*Index hint hooks and hook wiring*).
set -u
# `bounded` is the pull request helpers' bound, which macOS, shipping no `timeout`, runs as a watchdog.
here="${BASH_SOURCE[0]%[\\/]*}"
[ "$here" != "${BASH_SOURCE[0]}" ] || here=.
. "$here/../scripts/gh-read-bound.sh"
. "$here/held-output.sh"
HINT_BOUND_SECONDS="${HINT_BOUND_SECONDS:-10}"
event="${1:?event}"
export HINT_HOOK="${2:?hook}"
# A closed set, as index-hook.sh's: the name reaches runpy.run_path under .claude/hooks/, so `../x.py` would run any
# file. Exit 0, as on every other path here.
case "$HINT_HOOK" in
  index-search-hint.py|index-query-hint.py) ;;
  *) echo "hint-bound.sh: not a hook this launcher runs: $HINT_HOOK" >&2; exit 0 ;;
esac
# A file, not a substitution: a launcher's orphaned child would hold a pipe open and keep this waiting.
hold_output hint-bound
trap 'rm -f "$out"' EXIT
# The interpreter is pick-python.sh's, the one rule every launcher takes, and it is chosen inside the bound, since its
# probes start the interpreters a stalled launcher would hold: none found is 127, into the line below.
rc=0
bounded "$HINT_BOUND_SECONDS" "$BASH" -c '. "$1"; pick_python || exit 127; exec $python -P -c "$2"' hint-bound \
  "$here/../scripts/pick-python.sh" \
  "import os, runpy; runpy.run_path(os.environ['CLAUDE_PROJECT_DIR'] + '/.claude/hooks/' + os.environ['HINT_HOOK'], run_name='__main__')" \
  >"$out" || rc=$?
if [ "$rc" -eq 0 ]; then
  show_held
else
  printf '{"hookSpecificOutput":{"hookEventName":"%s","additionalContext":"The code-index hint hook %s did not run (exit %s after at most %s s), so no hint here says nothing about whether one applies."}}\n' \
    "$event" "$HINT_HOOK" "$rc" "$HINT_BOUND_SECONDS"
fi
exit 0
