#!/usr/bin/env sh
# A PostToolUseFailure hook: hands a dispatched executor the notice `dispatch_run.py run` wrote when it ended one of
# its commands as hung, beside that command's result, so the executor reads it as hung and not as failed. Why:
# docs/commands/dispatch.md (*A hung command*). It starts no interpreter, and exits 0 on every path, since a hook
# that fails here would only add noise to a failed command's result.

# The byte classes below are ASCII's, whatever locale the session runs under.
LC_ALL=C
export LC_ALL

# `run` names the notices only in an executor's environment: every other session leaves here at once.
[ -n "${HARNESS_HANG_NOTICE:-}" ] || exit 0
event=$(cat)
# Each ended call has a notice of its own, named by its tool_use_id, so another command failing meanwhile leaves it
# waiting. A command's own text holds that key only with its quotes escaped, so the first one bare is the call's.
case "$event" in *'"tool_use_id"'*) ;; *) exit 0 ;; esac
id=${event#*'"tool_use_id"'}
id=${id#*'"'}
id=${id%%'"'*}
case "$id" in '' | *[!A-Za-z0-9_-]*) exit 0 ;; esac
notice="$HARNESS_HANG_NOTICE.$id"
[ -f "$notice" ] || exit 0
# The text is one JSON-escaped ASCII line; anything else is no notice of `run`'s.
text=$(cat "$notice")
case "$text" in '' | *[!\ -~]*) exit 0 ;; esac
# Moved before it is printed, so `run` reads the executor as told only once, and a second failure never repeats it.
mv -f "$notice" "$notice.told" 2>/dev/null || exit 0
printf '{"hookSpecificOutput":{"hookEventName":"PostToolUseFailure","additionalContext":"%s"}}\n' "$text"
exit 0
