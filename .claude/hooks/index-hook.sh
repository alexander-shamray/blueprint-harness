#!/usr/bin/env bash
# Runs one code-index hook that is not a hint, `index-hook.sh <event> <hook>.py`, under the interpreter
# pick-python.sh chooses: a raw `py -3.14` exits 127 where there is no Windows launcher, so the root check and the index refresh
# never ran on macOS or Linux. On any non-zero exit this prints the line below instead, and it never exits 2,
# since exit 2 under PreToolUse refuses the call. Why: docs/harness-boundaries.md (*Index hint hooks and hook wiring*).

# The hook wiring sources this file into the shell Claude Code started, so no second one starts; where that is no bash,
# as Linux's `sh` is not, bash runs it.
[ -n "${BASH_VERSION:-}" ] || exec bash "$CLAUDE_PROJECT_DIR/.claude/hooks/index-hook.sh" "$@"
set -u
here="${BASH_SOURCE[0]%[\\/]*}"
[ "$here" != "${BASH_SOURCE[0]}" ] || here=.
. "$here/held-output.sh"
event="${1:?event}"
INDEX_HOOK="${2:?hook}"
# A closed set, as run-guard.sh's: the wiring names these two, and what each one's absence costs is said below.
case "$INDEX_HOOK" in
  index-mcp-root.py) lost="no code-index MCP call was checked against the checkout the server reads" ;;
  refresh-index.py) lost="the code index was not refreshed, so its answers may miss this checkout's latest edits" ;;
  *) echo "index-hook.sh: not a hook this launcher runs: $INDEX_HOOK" >&2; exit 0 ;;
esac
# A file, not a substitution: any orphaned child of an interpreter or launcher could hold a pipe open past the hook.
hold_output index-hook
trap 'rm -f "$out"' EXIT
# pick-python.sh's run, the one rule every launcher takes, proving the floor with no probe; none found is 127.
. "$here/../scripts/pick-python.sh"
rc=0
run_hook "$INDEX_HOOK" >"$out" || rc=$?
if [ "$rc" -eq 0 ]; then
  show_held
else
  [ "$rc" -ne 92 ] || held_status
  printf '{"hookSpecificOutput":{"hookEventName":"%s","additionalContext":"The code-index hook %s did not run (exit %s under %s), so %s."}}\n' \
    "$event" "$INDEX_HOOK" "$rc" "${python:-no Python 3.12 or newer}" "$lost"
fi
# The file is cleared by `rm` in place of this shell, saving the fork an exit trap takes; `rm -f` leaves 0 or 1,
# never the 2 that refuses the call.
trap - EXIT
exec rm -f "$out" ${left_over[@]+"${left_over[@]}"}
