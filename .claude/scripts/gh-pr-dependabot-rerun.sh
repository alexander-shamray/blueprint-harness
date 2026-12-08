#!/usr/bin/env bash
# Rerun the failed jobs of one Dependabot head: each run on that commit whose conclusion is a failed one, on a pull
# request `dependabot_own` answers for. It prints `rerun <id>` a run. Exit 2 is arguments, 3 a refusal with one line,
# `nothing to rerun` among them, and anything else the exit of the `gh run rerun` that failed.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/dependabot-own.sh"
dependabot_bind gh-pr-dependabot-rerun.sh "$@" || exit "$?"
pr="$1"
oid="$2"
repo="$DEPENDABOT_REPO"

# A listing of exactly the limit may be a prefix, and a failed run past it would be left red unseen.
LIMIT=100
runs=$(gh_read run list --repo "$repo" --commit "$oid" --limit "$LIMIT" --json databaseId,conclusion) ||
  { echo "cannot list the runs of $oid" >&2; exit 3; }
# One line a run, `<id> <conclusion>`, and nothing at all unless every row is an id and a conclusion.
rows=$(printf '%s\n' "$runs" | jq -r '
  if type != "array" or any(.[]; type != "object" or (.databaseId | type) != "number"
                                 or (.conclusion | type | . != "string" and . != "null"))
  then error("shape") else .[] | "\(.databaseId) \(.conclusion // "")" end' 2> /dev/null | tr -d '\r') ||
  { echo "the runs of $oid did not arrive as the JSON expected" >&2; exit 3; }
count=$(printf '%s\n' "$runs" | jq length | tr -d '\r')
[ "$count" -lt "$LIMIT" ] ||
  { echo "the listing of runs holds $LIMIT rows, so it may be cut" >&2; exit 3; }

failed=""
while read -r id conclusion; do
  [[ "$id" =~ ^[0-9]+$ ]] || continue
  case "$conclusion" in
    failure|cancelled|timed_out|action_required|startup_failure|stale) failed="$failed $id" ;;
  esac
done < <(printf '%s\n' "$rows")
[ -n "$failed" ] ||
  { echo "nothing to rerun: no run of $oid failed" >&2; exit 3; }

for id in $failed; do
  gh run rerun "$id" --repo "$repo" --failed
  echo "rerun $id"
done
