#!/usr/bin/env bash
# Runs one code-index hook that is not a hint, `index-hook.sh <event> <hook>.py`, under the interpreter
# pick-python.sh chooses: a raw `py -3.12` exits 127 where there is no Windows launcher, so the root check and the index refresh
# never ran on macOS or Linux. On any non-zero exit this prints the line below instead, and it exits 0 either way,
# since exit 2 under PreToolUse refuses the call. Why: docs/harness-boundaries.md (*Index hint hooks and hook wiring*).
set -u
event="${1:?event}"
export INDEX_HOOK="${2:?hook}"
# A closed set, as run-guard.sh's: the wiring names these two, and what each one's absence costs is said below.
case "$INDEX_HOOK" in
  index-mcp-root.py) lost="no code-index MCP call was checked against the checkout the server reads" ;;
  refresh-index.py) lost="the code index was not refreshed, so its answers may miss this checkout's latest edits" ;;
  *) echo "index-hook.sh: not a hook this launcher runs: $INDEX_HOOK" >&2; exit 0 ;;
esac
# A file, not a substitution: any orphaned child of an interpreter or launcher could hold a pipe open past the hook.
# Git Bash's `/tmp` is the user's own temp directory, so there the file is made under noclobber, which refuses a name
# that exists, and no `mktemp` starts; never under TMPDIR, which may name a shared one. Noclobber lets a name through
# that is no regular file, so what was made is used only as this user's own regular file and no link. Every other
# host, Cygwin among them, shares its temp directory and keeps `mktemp`.
case "$OSTYPE" in
  msys)
    out="/tmp/index-hook.$$.$RANDOM"
    set -C
    { [ ! -e "$out" ] && [ ! -L "$out" ] && : > "$out" && [ -f "$out" ] && [ -O "$out" ] && [ ! -L "$out" ]; } \
      2> /dev/null || out="$(mktemp)"
    set +C
    ;;
  *) out="$(mktemp)" ;;
esac
trap 'rm -f "$out"' EXIT
# pick-python.sh's choice, the one rule every launcher takes; none found is 127, into the line below.
here="${BASH_SOURCE[0]%[\\/]*}"
[ "$here" != "${BASH_SOURCE[0]}" ] || here=.
. "$here/../scripts/pick-python.sh"
rc=0
if pick_python; then
  $python -P -c \
    "import os, runpy; runpy.run_path(os.environ['CLAUDE_PROJECT_DIR'] + '/.claude/hooks/' + os.environ['INDEX_HOOK'], run_name='__main__')" \
    >"$out" || rc=$?
else
  rc=127
  python='no Python 3.12 or newer'
fi
if [ "$rc" -eq 0 ]; then
  # Read back by the shell itself, to the end of the file, since nothing in it is a NUL.
  IFS= read -r -d '' held < "$out" || :
  printf '%s' "$held"
else
  printf '{"hookSpecificOutput":{"hookEventName":"%s","additionalContext":"The code-index hook %s did not run (exit %s under %s), so %s."}}\n' \
    "$event" "$INDEX_HOOK" "$rc" "$python" "$lost"
fi
exit 0
