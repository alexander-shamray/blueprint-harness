#!/usr/bin/env sh
# A Stop hook: keeps a dispatched executor's turn going while its result is not written, or says a part landed in words
# the dispatcher cannot read, and nothing would wake it, since a `claude -p` session ends with its turn. Why:
# docs/commands/dispatch.md (*A turn ended with no result*). It starts no interpreter, and exits 0 on every path: what
# it cannot read lets the turn end, as it did before this hook.

# The byte classes below are ASCII's, whatever locale the session runs under.
LC_ALL=C
export LC_ALL

# How often one session is held. Claude Code ends a run of 8 in a row, but a tool call starts that count again.
LIMIT=20

# `run` names both only in an executor's environment: a session outside one leaves here at once.
result="${HARNESS_RESULT:-}"
session="${HARNESS_EXECUTOR_SESSION:-}"
[ -n "$result" ] && [ -n "$session" ] || exit 0
misread=
if [ -f "$result" ]; then
  # The strings of `decisions`, one to a line, their escapes made plain so that a quote only ever ends a string; of
  # those, the lines that name a part and are not in dispatch_run.py's PART_LANDED form.
  misread=$(tr '\t\r\n' '   ' <"$result" 2>/dev/null |
    sed -e 's/\\\\/\//g' -e "s/\\\\\"/'/g" -e 's/\\[nrt]/ /g' -e 's/  */ /g' \
      -e 's/.*"decisions" *: *\[//' -e 's/^\(\( *"[^"]*" *,\{0,1\}\)*\).*/\1/' |
    grep -o '"[^"]*"' | grep '#[1-9][0-9]* part landed' |
    grep -Ev '^" ?#[1-9][0-9]* part landed: [^ ].*; left: [^ "]')
  [ -n "$misread" ] || exit 0
fi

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

if [ -n "$misread" ]; then
  printf '{"decision":"block","reason":"%s"}\n' "This turn may not end yet: a line of decisions in $owed names a part \
that landed in words the dispatcher cannot read. Write that line as #<n> part landed: <what landed>; left: <what is \
left>, with nothing before it and no word between left and its colon, or, where it records no part, without the words \
part landed after a number. Then end the turn."
  exit 0
fi
printf '{"decision":"block","reason":"%s"}\n' "This turn may not end yet: $owed is not written and nothing is running \
that would wake this session, which ends for good with its turn. Go on with the next step of the run now, with no \
status table and no apply line. If no step is left that this session may take, write that file as the table of \
endings in /ship says for how this run ended, a merge included, and then end the turn."
exit 0
