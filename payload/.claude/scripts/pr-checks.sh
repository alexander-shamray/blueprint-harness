#!/usr/bin/env bash
# Read the checks on a pull request's head as `name<TAB>state` lines, from the Actions jobs and the commit statuses:
# /ship step 6's wait where `gh pr checks` is refused. That read is check runs, which a fine-grained token has no
# permission for in a private repository; the jobs are the same checks under the Actions permission.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/gh-checks-actions.sh"

# Exit 0 is every check settled and none failed, 1 one failed, 8 one pending or none reported, as `gh pr checks`
# answers; 2 is an argument or an unresolved repository, 3 a read not the JSON expected or jobs short of
# their count, 4 the workflow runs short of GitHub's count. A watch adds two: 5 a pull request in conflict with its
# base, whose checks never start, since GitHub builds no merge ref; and 6 no check reported on a mergeable pull
# request after a few passes, a head whose workflows were never started. Each prints no checks.
usage() { echo "usage: pr-checks.sh <pr-number> [--watch]" >&2; exit 2; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number" >&2; exit 2; }
watch=0
if [ "$#" -eq 2 ]; then [ "$2" = "--watch" ] || usage; watch=1; fi
# A watch polls no more often than /ship's own, and gives up rather than hold a session for ever on a head whose
# workflow never starts; both are the suite's to shorten.
interval="${PR_CHECKS_INTERVAL_SECONDS:-60}"
limit="${PR_CHECKS_WATCH_SECONDS:-3600}"
quiet_passes="${PR_CHECKS_QUIET_PASSES:-5}"

repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
  { echo "cannot resolve this checkout's repository" >&2; exit 2; }
repo="${repo%$'\r'}"
[ -n "$repo" ] ||
  { echo "this checkout's repository resolved to nothing" >&2; exit 2; }

# The head is resolved once and every read names that commit, so a push during a watch is not one list of two
# commits' checks: the caller compares the head it merges with the one printed here.
oid=$(gh_read pr view "$pr" --repo "$repo" --json headRefOid --jq .headRefOid) ||
  { echo "cannot read the head of pull request #$pr" >&2; exit 3; }
oid="${oid%$'\r'}"
[[ "$oid" =~ ^[0-9a-f]{40}$ ]] ||
  { echo "the head of pull request #$pr did not arrive as a commit" >&2; exit 3; }
echo "the checks of $oid" >&2

# 1 once any check failed, whatever is still running, as `--fail-fast` has it; 8 while one is pending or none is
# reported, since a head with no check yet is one whose workflows have not started, never one that passed.
verdict() {
  printf '%s\n' "$1" | jq -r '
    if any(.[]; .state != "success" and .state != "skipped" and .state != "neutral" and .state != "pending") then 1
    elif length == 0 or any(.[]; .state == "pending") then 8 else 0 end' | tr -d '\r'
}

# `merge_state`: the pull request's `mergeable` and `mergeStateStatus`, space-separated, read again on every pass
# of a watch, since `main` can move under the pull request while it waits.
merge_state() {
  local state
  state=$(gh_read pr view "$pr" --repo "$repo" --json mergeable,mergeStateStatus \
            --jq '.mergeable + " " + .mergeStateStatus') ||
    { echo "cannot read the mergeability of pull request #$pr" >&2; exit 3; }
  state="${state%$'\r'}"
  [[ "$state" =~ ^[A-Z_]+\ [A-Z_]+$ ]] ||
    { echo "the mergeability of pull request #$pr did not arrive as the JSON expected" >&2; exit 3; }
  printf '%s' "$state"
}

# `pr_workflows`: the workflow files of this checkout that run on `pull_request`, for the line that says none
# started. A watch runs from the pull request's own checkout, so these are the head's.
pr_workflows() {
  local root f names=""
  root=$(git rev-parse --show-toplevel 2> /dev/null) || root=.
  for f in "$root"/.github/workflows/*.yml "$root"/.github/workflows/*.yaml; do
    [ -f "$f" ] && grep -qE '(^|[[:space:][,])pull_request([[:space:]:,]|\]|$)' "$f" && names="$names ${f##*/}"
  done
  names="${names# }"
  printf '%s' "${names:-none under .github/workflows names it}"
}

started=$SECONDS
quiet=0
while :; do
  if [ "$watch" -eq 1 ]; then
    state=$(merge_state) || exit "$?"
    case "$state" in
      CONFLICTING\ *|*\ DIRTY)
        echo "pull request #$pr is in conflict with its base ($state), so its checks never start:" \
          "rebase the branch on main" >&2
        exit 5 ;;
    esac
  fi
  rc=0
  checks=$(actions_checks "$repo" "$oid") || rc=$?
  [ "$rc" -eq 0 ] || exit "$rc"
  code=$(verdict "$checks")
  [[ "$code" =~ ^[018]$ ]] || { echo "the checks of $oid did not reduce to a verdict" >&2; exit 3; }
  if [ "$code" -ne 8 ] || [ "$watch" -eq 0 ]; then break; fi
  if [ "${checks//$'\r'/}" = "[]" ] && [ "${state%% *}" = MERGEABLE ]; then quiet=$((quiet + 1)); else quiet=0; fi
  if [ "$quiet" -ge "$quiet_passes" ]; then
    echo "no check was reported on $oid in $quiet passes though pull request #$pr is mergeable:" \
      "its workflows on pull_request never started ($(pr_workflows))" >&2
    exit 6
  fi
  if [ $((SECONDS - started + interval)) -gt "$limit" ]; then
    echo "the checks of $oid were still pending after $limit s" >&2
    break
  fi
  sleep "$interval"
done
printf '%s\n' "$checks" | jq -r '.[] | [.name, .state] | @tsv' | tr -d '\r'
exit "$code"
