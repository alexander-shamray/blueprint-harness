#!/usr/bin/env bash
# Runs one index hint hook, `hint-bound.sh <event> <hook>.py`, under a bound shorter than the harness's own: a hook
# the harness kills has its output discarded, so a stalled launcher left no sign the hint had not run. Past the
# bound, or on any non-zero exit, this prints the line below instead, and it never exits 2, because exit 2
# erases the prompt. Why the bound is here: docs/harness-boundaries.md (*Index hint hooks and hook wiring*).

# The hook wiring sources this file into the shell Claude Code started, so no second one starts; where that is no bash,
# as Linux's `sh` is not, bash runs it.
[ -n "${BASH_VERSION:-}" ] || exec bash "$CLAUDE_PROJECT_DIR/.claude/hooks/hint-bound.sh" "$@"
set -u
# `bounded` is the pull request helpers' bound, and pick-python.sh's `run_hook` the one rule every launcher takes.
here="${BASH_SOURCE[0]%[\\/]*}"
[ "$here" != "${BASH_SOURCE[0]}" ] || here=.
. "$here/../scripts/gh-read-bound.sh"
. "$here/../scripts/pick-python.sh"
. "$here/held-output.sh"
HINT_BOUND_SECONDS="${HINT_BOUND_SECONDS:-10}"
# The hints' `timeout` in settings.json, which the harness counts from before this shell starts.
HINT_LIMIT_SECONDS=15
event="${1:?event}"
HINT_HOOK="${2:?hook}"
# A closed set, as index-hook.sh's: the name reaches runpy.run_path under .claude/hooks/, so `../x.py` would run any
# file. Exit 0, never the 2 that erases the prompt.
case "$HINT_HOOK" in
  index-search-hint.py|index-query-hint.py) ;;
  *) echo "hint-bound.sh: not a hook this launcher runs: $HINT_HOOK" >&2; exit 0 ;;
esac
# A file, not a substitution: a launcher's orphaned child would hold a pipe open and keep this waiting.
hold_output hint-bound
trap 'rm -f "$out"' EXIT
# The interpreter is chosen inside the bound, since each candidate it starts is one a stalled launcher would hold:
# none found is 127, into the line below. `run_hook` is a function, so the bound is the watchdog's and no shell starts.
# `SECONDS` is the shell's age, a start held by a slow host name included, so what that start took comes off the bound,
# with 2 s left to print the line in.
left=$((HINT_LIMIT_SECONDS - 2 - SECONDS))
[ "$left" -ge 1 ] || left=1
[ "$left" -ge "$HINT_BOUND_SECONDS" ] || HINT_BOUND_SECONDS=$left
rc=0
bounded "$HINT_BOUND_SECONDS" run_hook "$HINT_HOOK" >"$out" || rc=$?
if [ "$rc" -eq 0 ]; then
  show_held
else
  [ "$rc" -ne 92 ] || held_status
  printf '{"hookSpecificOutput":{"hookEventName":"%s","additionalContext":"The code-index hint hook %s did not run (exit %s after at most %s s), so no hint here says nothing about whether one applies."}}\n' \
    "$event" "$HINT_HOOK" "$rc" "$HINT_BOUND_SECONDS"
fi
# The file is cleared by `rm` in place of this shell, saving the fork an exit trap takes; `rm -f` leaves 0 or 1,
# never the 2 that erases the prompt.
trap - EXIT
exec rm -f "$out" ${left_over[@]+"${left_over[@]}"}
