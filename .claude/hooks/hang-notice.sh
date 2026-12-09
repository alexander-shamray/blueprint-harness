#!/usr/bin/env sh
# A PostToolUseFailure hook: hands a dispatched executor the notice `dispatch_run.py run` wrote when it ended one of
# its commands as hung, beside that command's result, so the executor reads it as hung and not as failed. Why:
# docs/commands/dispatch.md (*A hung command*). It starts no interpreter, and exits 0 on every path, since a hook
# that fails here would only add noise to a failed command's result.

# The byte classes below are ASCII's, whatever locale the session runs under.
LC_ALL=C
export LC_ALL

# `run` names the file only in an executor's environment: every other session, and every call with no notice
# waiting, leaves here at once.
notice="${HARNESS_HANG_NOTICE:-}"
[ -n "$notice" ] && [ -f "$notice" ] || exit 0
id=$(sed -n 1p "$notice")
text=$(sed -n 2p "$notice")
# The id is the ended call's tool_use_id, and the text JSON-escaped ASCII; anything else is no notice of `run`'s.
case "$id" in '' | *[!A-Za-z0-9_-]*) exit 0 ;; esac
case "$text" in '' | *[!\ -~]*) exit 0 ;; esac
event=$(cat)
# Only the ended call's own result carries the notice; another command failing meanwhile leaves it waiting.
case "$event" in *"\"$id\""*) ;; *) exit 0 ;; esac
# Moved before it is printed, so `run` reads the executor as told only once, and a second failure never repeats it.
mv -f "$notice" "$notice.told" 2>/dev/null || exit 0
printf '{"hookSpecificOutput":{"hookEventName":"PostToolUseFailure","additionalContext":"%s"}}\n' "$text"
exit 0
