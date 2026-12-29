#!/usr/bin/env bash
# Land one green Dependabot pull request by rebase, bound to a named head: the only route that merges a pull request
# no session wrote. gh-pr-merge.sh binds a merge to the checked-out branch, which a Dependabot head never is, so this
# one binds it to what `dependabot_own` answers and to checks it reads itself. Exit 2 is arguments, 3 a refusal with
# one line, and anything else `gh`'s own.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/dependabot-own.sh"
. "$(dirname "${BASH_SOURCE[0]}")/gh-checks-actions.sh"
DUPLICATES_YIELD=1
dependabot_bind gh-pr-merge-dependabot.sh "$@" || exit "$?"
pr="$1"
oid="$2"
repo="$DEPENDABOT_REPO"

# Green is every check settled, none failed and one at least succeeded, on a head GitHub would merge as it stands:
# CLEAN, since BEHIND, BLOCKED and UNSTABLE are each a reason the owner would not have merged it either. The caller
# read these too, some time ago; this read is the one the merge rests on.
refusal=$(mktemp)
trap 'ended=$?; rm -f "$refusal"; limit_ends "$ended"' EXIT
rc=0
state=$(gh_read pr view "$pr" --repo "$repo" --json headRefOid,mergeStateStatus,statusCheckRollup 2> "$refusal") ||
  rc=$?
# A token refused the rollup, a fine-grained one's answer in a private repository, reads the head and its merge state
# without it and the named head's checks as the Actions jobs, in the rollup's shape, for the one verdict below.
if [ "$rc" -ne 0 ] && token_refused "$refusal"; then
  state=$(gh_read pr view "$pr" --repo "$repo" --json headRefOid,mergeStateStatus) ||
    { echo "cannot read the state of pull request #$pr" >&2; exit 3; }
  rollup=$(actions_rollup "$repo" "$oid") ||
    { echo "cannot read the checks of pull request #$pr" >&2; exit 3; }
  state=$(printf '%s\n' "$state" | jq --argjson rollup "$rollup" '. + {statusCheckRollup: $rollup}' 2> /dev/null) ||
    { echo "the state of pull request #$pr did not arrive as the JSON expected" >&2; exit 3; }
  rc=0
fi
[ "$rc" -eq 0 ] ||
  { cat "$refusal" >&2; echo "cannot read the checks of pull request #$pr" >&2; exit 3; }
foreign=$(foreign_runs "$repo" "$oid" "$(printf '%s\n' "$state" | jq '.statusCheckRollup?' 2> /dev/null)") ||
  { echo "cannot read the checks of pull request #$pr" >&2; exit 3; }
# A finished job GitHub leaves unfinished is settled from the head's jobs, as the listing that called it green did.
jobs="{}"
if [ "$(printf '%s\n' "$state" | jq "$ROLLUP_ENDED"'any(.statusCheckRollup[]?; ended_job != null)' 2> /dev/null |
     tr -d '\r')" = true ]; then
  jobs=$(settled_jobs "$repo" "$oid") ||
    { echo "cannot read the checks of pull request #$pr" >&2; exit 3; }
fi
verdict=$(printf '%s\n' "$state" | jq -r --arg oid "$oid" --argjson jobs "$jobs" --argjson foreign "$foreign" \
    "$ROLLUP_NEWEST$ROLLUP_ENDED"'
  def word: tostring | @json | .[1:-1];
  def named: "check \(.name // .context // "?" | word)";
  if type != "object" or (.headRefOid | type) != "string" or (.mergeStateStatus | type) != "string"
     or (.statusCheckRollup | type) != "array"
  then "its checks did not arrive as the JSON expected"
  elif .headRefOid != $oid then "the head is \(.headRefOid | word), not \($oid)"
  elif .mergeStateStatus != "CLEAN" then "its merge state is \(.mergeStateStatus | word), not CLEAN"
  elif (.statusCheckRollup | own_runs($foreign) | length) == 0 then "no check has run on this head"
  else .statusCheckRollup |= (own_runs($foreign) | map(settle($jobs)) | newest) | first(
    (.statusCheckRollup[]
     | if type != "object" then "a check did not arrive as the JSON expected"
       elif .__typename == "CheckRun" then
         if .status != "COMPLETED" then "\(named) is not settled"
         elif .conclusion == "SUCCESS" or .conclusion == "SKIPPED" or .conclusion == "NEUTRAL" then empty
         else "\(named) ended \(.conclusion | word)" end
       elif .__typename == "StatusContext" then
         if .state == "SUCCESS" then empty
         elif .state == "PENDING" or .state == "EXPECTED" then "\(named) is not settled"
         else "\(named) ended \(.state | word)" end
       else "\(named) is of a kind this helper does not know" end),
    (if any(.statusCheckRollup[]; .conclusion == "SUCCESS" or .state == "SUCCESS") then "green"
     else "no check succeeded" end))
  end' 2> /dev/null | tr -d '\r') || verdict=""
[ "$verdict" = green ] ||
  { echo "pull request #$pr is not settled green: ${verdict:-its checks did not arrive as the JSON expected}" >&2
    exit 3; }

gh_once pr merge --rebase --repo "$repo" --match-head-commit "$oid" "$pr"
