#!/usr/bin/env bash
# Starts the target's merge-time `main-red-guard` workflow on a pull request's reviewed head and waits for its verdict
# (docs/commands/ship.md, *Step 6: the guard*). Usage: main-red-guard.sh <pr-number> <head-oid> [<guarded-oid>], the
# last the head the guard last passed on. Exits 0 on a green run, or where the default branch holds no active such
# workflow; 3 on a red run, naming it; 4 where the head is not <oid>; 2 when it cannot say, a usage error included.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

usage() { echo "usage: main-red-guard.sh <pr-number> <head-oid> [<guarded-oid>]" >&2; exit 2; }
[ "$#" -eq 2 ] || [ "$#" -eq 3 ] || usage
pr=$1 oid=$2 since=${3:-}
[[ "$pr" =~ ^[1-9][0-9]*$ ]] || usage
[[ "$oid" =~ ^[0-9a-f]{40}$ ]] || usage
[ -z "$since" ] || [[ "$since" =~ ^[0-9a-f]{40}$ ]] || usage

WORKFLOW=main-red-guard.yml
# Seconds between reads, the passes the run is looked for, and how long it may run: a guard calling a whole CI takes
# that CI's length, so the bound sits under the two hours `/ship`'s background wait allows.
INTERVAL=${MAIN_RED_GUARD_INTERVAL:-30}
FIND=${MAIN_RED_GUARD_FIND:-10}
LIMIT=${MAIN_RED_GUARD_LIMIT:-5400}

# `workflow_dispatch` starts only a workflow the default branch holds, so a target without one has no guard yet.
# A list as long as its limit may be cut, and a cut one would read as no guard, so it is refused.
LIST_LIMIT=1000
listed=$(gh_read workflow list --all --limit "$LIST_LIMIT" --json path,state --jq '.[] | .path + " " + .state' |
           tr -d '\r') || { echo "cannot list the workflows, so whether a guard runs is unknown" >&2; exit 2; }
[ "$(printf '%s\n' "$listed" | grep -c .)" -lt "$LIST_LIMIT" ] ||
  { echo "the workflow list reached its limit of $LIST_LIMIT and may be cut" >&2; exit 2; }
state=$(printf '%s\n' "$listed" | awk -v p=".github/workflows/$WORKFLOW" '$1 == p { print $2 }')
if [ -z "$state" ]; then
  echo "no $WORKFLOW on the default branch: nothing to guard"
  exit 0
fi
if [ "$state" != active ]; then
  echo "$WORKFLOW is $state: nothing to guard"
  exit 0
fi

head=$(gh_read pr view "$pr" --json headRefOid --jq .headRefOid | tr -d '\r') ||
  { echo "cannot read pull request #$pr" >&2; exit 2; }
[ "$head" = "$oid" ] || { echo "pull request #$pr's head is ${head:-unread}, not $oid" >&2; exit 4; }
# Dispatched on the default branch, whose workflow files run: a branch forked before the guard landed holds none, and
# one behind `main` holds an older CI than `main`'s push runs. The workflow checks out the merge ref itself.
ref=$(gh_read repo view --json defaultBranchRef --jq .defaultBranchRef.name | tr -d '\r') ||
  { echo "cannot read the default branch" >&2; exit 2; }
[ -n "$ref" ] || { echo "the default branch resolved to an empty name" >&2; exit 2; }

# The run's name carries the nonce, which is how this finds the run it started among the workflow's others.
nonce="$(date +%s)-$$-$RANDOM"
args=(workflow run "$WORKFLOW" --ref "$ref" -f pr="$pr" -f head="$oid" -f nonce="$nonce")
[ -z "$since" ] || args+=(-f since="$since")
gh_read "${args[@]}" > /dev/null || { echo "could not start $WORKFLOW on $ref" >&2; exit 2; }

id="" pass=0
while [ -z "$id" ]; do
  [ "$pass" -lt "$FIND" ] || { echo "no run of $WORKFLOW named for $nonce after $FIND reads" >&2; exit 2; }
  pass=$((pass + 1))
  sleep "$INTERVAL"
  runs=$(gh_read run list --workflow "$WORKFLOW" --event workflow_dispatch --limit 50 --json databaseId,displayTitle) ||
    { echo "cannot list the runs of $WORKFLOW" >&2; exit 2; }
  id=$(printf '%s\n' "$runs" |
         jq -r --arg tail "($nonce)" 'map(select(.displayTitle | endswith($tail))) | .[0].databaseId // empty' |
         tr -d '\r') || { echo "cannot read the runs of $WORKFLOW" >&2; exit 2; }
done

start=$SECONDS
while :; do
  line=$(gh_read run view "$id" --json status,conclusion,url --jq '.status + "|" + .conclusion + "|" + .url' |
           tr -d '\r') || { echo "cannot read run $id of $WORKFLOW" >&2; exit 2; }
  status=${line%%|*} rest=${line#*|}
  conclusion=${rest%%|*} url=${rest#*|}
  if [ "$status" = completed ]; then
    [ "$conclusion" != success ] || { echo "main-red-guard passed on $oid: $url"; exit 0; }
    echo "main-red-guard is ${conclusion:-unknown} on $oid: $url"
    exit 3
  fi
  [ $((SECONDS - start)) -lt "$LIMIT" ] || { echo "main-red-guard still $status after $LIMIT s: $url" >&2; exit 2; }
  sleep "$INTERVAL"
done
