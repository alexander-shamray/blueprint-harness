#!/usr/bin/env bash
# Read the checks on the head of this repository's `main` as `[{name, state}]`, in pr-dependabot-list.sh's
# vocabulary: what tells a check a bump broke from one that is red on `main` already. Read-only, no argument. Exit 2 is
# an argument or an unresolved repository, 3 a read not the JSON expected or jobs short of their count, 4 the check
# runs short of GitHub's count, or, where those are refused, the workflow runs short of it or none by green statuses.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/gh-checks-actions.sh"

[ "$#" -eq 0 ] ||
  { echo "usage: pr-main-checks.sh   (no arguments)" >&2; exit 2; }

repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
  { echo "cannot resolve this checkout's repository" >&2; exit 2; }
repo="${repo%$'\r'}"
[ -n "$repo" ] ||
  { echo "this checkout's repository resolved to nothing" >&2; exit 2; }

# `heads/main`, since a bare `main` is also what a tag of that name answers to. The head is resolved once and both
# reads, and each page of them, name that commit: a push to `main` between two of them would otherwise be one list
# of two commits' checks.
sha=$(gh_read api "repos/$repo/commits/heads/main" --jq .sha) ||
  { echo "cannot read the head of main" >&2; exit 3; }
sha="${sha%$'\r'}"
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] ||
  { echo "the head of main did not arrive as a commit" >&2; exit 3; }
# A token refused the check runs, a fine-grained one's answer in a private repository, reads the same checks as the
# Actions jobs, with the statuses; any other failure of the read is one.
refusal=$(mktemp)
trap 'ended=$?; rm -f "$refusal"; limit_ends "$ended"' EXIT
rc=0
runs=$(gh_read api "repos/$repo/commits/$sha/check-runs?per_page=100" --paginate 2> "$refusal") || rc=$?
if [ "$rc" -ne 0 ] && token_refused "$refusal"; then
  actions_checks "$repo" "$sha" || exit "$?"
  exit 0
fi
[ "$rc" -eq 0 ] ||
  { cat "$refusal" >&2; echo "cannot read the check runs on main" >&2; exit 3; }
status=$(gh_read api "repos/$repo/commits/$sha/status?per_page=100" --paginate) ||
  { echo "cannot read the statuses on main" >&2; exit 3; }

# A finished job GitHub leaves unfinished is settled from the commit's jobs, as pr-dependabot-list.sh settles one: the
# id of an Actions check run is its job's.
jobs="{}"
if [ "$(printf '%s\n' "$runs" | jq -s 'any(.[].check_runs[]?; .app.slug == "github-actions" and .status != "completed"
          and (.conclusion // "") != "")' 2> /dev/null | tr -d '\r')" = true ]; then
  jobs=$(settled_jobs "$repo" "$sha") || exit "$?"
fi

# Each read is slurped, a page an object. A check run is pending until it is completed with a conclusion, and a
# state outside the vocabulary fails the read, as in pr-dependabot-list.sh.
KNOWN='def known: if . == "success" or . == "skipped" or . == "neutral" or . == "failure" or . == "cancelled"
  or . == "timed_out" or . == "action_required" or . == "startup_failure" or . == "stale" or . == "error"
  or . == "pending" then . else error("state") end;'
from_runs=$(printf '%s\n' "$runs" | jq -s --argjson jobs "$jobs" "$KNOWN"'
  if length == 0 or any(.[]; type != "object" or (.total_count | type) != "number" or (.check_runs | type) != "array")
  then error("shape") else . end
  | { total: .[0].total_count,
      checks: [ .[].check_runs[]
                | { name,
                    state: ($jobs["\(.id)"]
                            // (if .status != "completed" or (.conclusion // "") == "" then "pending"
                                else .conclusion end) | known) } ] }' 2> /dev/null) ||
  { echo "the check runs on main did not arrive as the JSON expected" >&2; exit 3; }
from_status=$(printf '%s\n' "$status" | jq -s "$KNOWN"'
  if length == 0 or any(.[]; type != "object" or (.statuses | type) != "array") then error("shape") else . end
  | [ .[].statuses[] | {name: .context, state: (.state | known)} ]' 2> /dev/null) ||
  { echo "the statuses on main did not arrive as the JSON expected" >&2; exit 3; }

cut=$(printf '%s\n' "$from_runs" | jq '.total != (.checks | length)' | tr -d '\r')
[ "$cut" = false ] ||
  { echo "the check runs on main are short of the count GitHub gave, so the listing may be cut" >&2; exit 4; }

{ printf '%s\n' "$from_runs" | jq .checks; printf '%s\n' "$from_status"; } | jq -s add
