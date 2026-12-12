#!/usr/bin/env sh
# A Stop hook: keeps a dispatched executor's turn going while its result is not written and nothing would wake it, since
# a `claude -p` session ends with its turn. Why: docs/commands/dispatch.md (*A turn ended with no result*). It starts no
# interpreter, and exits 0 on every path: what it cannot read lets the turn end, as it did before this hook.

# The byte classes below are ASCII's, whatever locale the session runs under.
LC_ALL=C
export LC_ALL

# How often one session is held. Claude Code ends a run of 8 in a row, but a tool call starts that count again.
LIMIT=20

# `run` names both only in an executor's environment: a session outside one leaves here at once.
result="${HARNESS_RESULT:-}"
session="${HARNESS_EXECUTOR_SESSION:-}"
[ -n "$result" ] && [ -n "$session" ] || exit 0
[ ! -f "$result" ] || exit 0

# A quote inside a JSON string is escaped, so each pattern below matches a key and never text quoting one.
event=$(tr -d ' \t\r\n') || exit 0
# A `claude` the executor starts inherits its environment, and owes no result.
case "$event" in *"\"session_id\":\"$session\""*) ;; *) exit 0 ;; esac
# A running background task or a scheduled prompt wakes the session again; a list that is missing says nothing of it.
case "$event" in *'"background_tasks":[]'*) ;; *) exit 0 ;; esac
case "$event" in *'"session_crons":[]'*) ;; *) exit 0 ;; esac

# The path as `/ship` spells it, from the worktree's root; any other character in it would need escaping below.
owed="artifacts/dispatch/${result##*/artifacts/dispatch/}"
case "$owed" in *[!A-Za-z0-9._/-]*) exit 0 ;; esac

# The count is in the temporary directory `run` makes for each launch, so a relaunch starts at none. One that cannot
# be kept holds nothing, or a session could be held for good.
[ -d "${TMPDIR:-}" ] || exit 0
count="$TMPDIR/result-owed.count"
held=0
if [ -e "$count" ]; then
  while read -r _; do held=$((held + 1)); done 2>/dev/null <"$count" || exit 0
fi
[ "$held" -lt "$LIMIT" ] || exit 0
{ echo held >>"$count"; } 2>/dev/null || exit 0

printf '{"decision":"block","reason":"%s"}\n' "This turn may not end yet: $owed is not written and nothing is running \
that would wake this session, which ends for good with its turn. Go on with the next step of the run now, with no \
status table and no apply line. If no step is left that this session may take, write that file as the table of \
endings in /ship says for how this run ended, a merge included, and then end the turn."
exit 0
