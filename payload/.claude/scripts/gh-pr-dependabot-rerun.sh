#!/usr/bin/env bash
# Rerun one Dependabot head's failed runs, on a pull request `dependabot_own` answers for. It tries every one, prints
# `rerun <id>` for each, and last one stderr line naming those it could not. Exit 0 is one rerun at least and the rest
# beyond one, 4 a head no rerun can change, 2 arguments, 3 a refusal, and 1 a rerun that failed another way.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/dependabot-own.sh"
dependabot_bind gh-pr-dependabot-rerun.sh "$@" || exit "$?"
oid="$2"
repo="$DEPENDABOT_REPO"

# A listing of exactly the limit may be a prefix, and a failed run past it would be left red unseen.
LIMIT=100
runs=$(gh_read run list --repo "$repo" --commit "$oid" --limit "$LIMIT" \
         --json databaseId,conclusion,workflowDatabaseId,event,number) ||
  { echo "cannot list the runs of $oid" >&2; exit 3; }
# One line a run, `<id> <conclusion>`, and nothing at all unless every row has the shape asked for. A cancelled one is
# left out where a later run of its workflow and event, or one not cancelled, stands beside it.
rows=$(printf '%s\n' "$runs" | jq -r '
  if type != "array" or any(.[]; type != "object" or (.databaseId | type) != "number"
                                 or (.conclusion | type | . != "string" and . != "null")
                                 or (.workflowDatabaseId | type) != "number" or (.event | type) != "string"
                                 or (.number | type) != "number")
  then error("shape") else . as $all | .[] | . as $run
    | select(.conclusion != "cancelled"
             or (any($all[]; .workflowDatabaseId == $run.workflowDatabaseId and .event == $run.event
                             and .databaseId != $run.databaseId
                             and (.number > $run.number or .conclusion != "cancelled")) | not))
    | "\(.databaseId) \(.conclusion // "")" end' 2> /dev/null | tr -d '\r') ||
  { echo "the runs of $oid did not arrive as the JSON expected" >&2; exit 3; }
count=$(printf '%s\n' "$runs" | jq length | tr -d '\r')
[ "$count" -lt "$LIMIT" ] ||
  { echo "the listing of runs holds $LIMIT rows, so it may be cut" >&2; exit 3; }

reran=0
refused=""
broken=""
while read -r id conclusion; do
  [[ "$id" =~ ^[0-9]+$ ]] || continue
  case "$conclusion" in
    cancelled) part=() ;;
    failure|timed_out|action_required|startup_failure|stale) part=(--failed) ;;
    *) continue ;;
  esac
  if said=$(gh run rerun "$id" --repo "$repo" ${part[@]+"${part[@]}"} 2>&1 < /dev/null); then
    echo "rerun $id"
    reran=$((reran + 1))
    continue
  fi
  line=$(printf '%s' "$said" | tr '\r\n' '  ')
  # `gh` words every 403 as `cannot be rerun`: a run past its retry is one for good, a rate limit only for now.
  if [[ "$line" == *"cannot be rerun"* && "$line" != *"rate limit"* ]]; then
    refused="$refused; ${line:-run $id}"
  else
    broken="$broken; run $id: ${line:-no reason given}"
  fi
done < <(printf '%s\n' "$rows")

left="$broken$refused"
[ -z "$left" ] || echo "not rerun: ${left#; }" >&2
[ -z "$broken" ] || exit 1
[ "$reran" -gt 0 ] || [ -n "$refused" ] || echo "nothing to rerun: no run of $oid failed" >&2
[ "$reran" -gt 0 ] || exit 4
