#!/usr/bin/env bash
# Read the checks on a pull request's head as `name<TAB>state` lines, from the Actions jobs, the commit statuses and
# the check runs of other apps: the one reading every wait on checks and every gate after it takes. `gh pr checks`
# reads a check GitHub left unfinished as pending for ever (docs/commands/ship.md, *Step 6: the wait*), and a
# fine-grained token is refused check runs in a private repository, where the jobs and statuses alone answer.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/gh-checks-actions.sh"

# Exit 0 is every check settled and none failed, 1 one failed, 8 one pending or none reported, as `gh pr checks`
# answers; 2 is an argument or an unresolved repository, 3 a read not the JSON expected or jobs short of their count,
# 4 runs short of theirs. A watch adds 5, a pull request in conflict with its base, whose checks never start, since
# GitHub builds no merge ref; 6, no check on a mergeable one after a few passes, whose workflows never started; each
# with no checks; and 7, with them, only stuck checks left that nothing settles, each named on stderr.
usage() { echo "usage: pr-checks.sh <pr-number> [--watch]" >&2; exit 2; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number" >&2; exit 2; }
watch=0
if [ "$#" -eq 2 ]; then [ "$2" = "--watch" ] || usage; watch=1; fi
# A watch polls no more often than /ship's own, and gives up rather than hold a session for ever on a head whose
# workflow never starts; both are the suite's to shorten.
interval="${PR_CHECKS_INTERVAL_SECONDS:-60}"
limit="${PR_CHECKS_WATCH_SECONDS:-6900}"
quiet_passes="${PR_CHECKS_QUIET_PASSES:-5}"
# A stuck check is counted by its conclusion once this many reads in a row found it so, since a job just finishing
# shows the same for a moment; and the watch gives up once only stuck checks nothing settles are left for the second
# number, longer since a run starts its next jobs late at times. A single read makes the few itself, so it answers as
# the watch did.
stuck_reads="${PR_CHECKS_STUCK_READS:-3}"
held_reads="${PR_CHECKS_HELD_READS:-10}"
reread="${PR_CHECKS_REREAD_SECONDS:-20}"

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

# `counted <checks>`: the checks with each stuck one's reads in a row, `reads`, carried from the reading before, and
# one read often enough settled as the conclusion it may be counted as, marked `counted`.
last="{}"
counted() {
  printf '%s\n' "$1" | jq --argjson last "$last" --argjson reads "$stuck_reads" '
    map(if .stuck == null then . else .reads = ($last[.key] // 0) + 1
        | if .stuck.as != null and .reads >= $reads then .state = .stuck.as | .counted = true else . end end)'
}

# `only_stuck <checks> <test>`: whether something is pending and each such check passes the jq test.
only_stuck() {
  printf '%s\n' "$1" | jq --argjson held "$held_reads" '
    [.[] | select(.state == "pending")] | length > 0 and all(.[]; '"$2"')' | tr -d '\r'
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
blocked=0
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
  checks=$(actions_reading "$repo" "$oid") || rc=$?
  [ "$rc" -eq 0 ] || exit "$rc"
  # An app may answer before any workflow starts, so its checks alone are still a head with none reported.
  if [ "${checks//$'\r'/}" != "[]" ]; then
    others=$(app_checks "$repo" "$oid") || exit "$?"
    checks=$(printf '%s\n%s\n' "$checks" "$others" | jq -s 'add | sort_by(.name)')
  fi
  checks=$(counted "$checks")
  last=$(printf '%s\n' "$checks" | jq -c '[.[] | select(.reads) | {key, value: .reads}] | from_entries')
  code=$(verdict "$checks")
  [[ "$code" =~ ^[018]$ ]] || { echo "the checks of $oid did not reduce to a verdict" >&2; exit 3; }
  if [ "$watch" -eq 0 ]; then
    if [ "$code" -eq 8 ] && [ "$(only_stuck "$checks" '.stuck.as != null')" = true ]; then sleep "$reread"; continue; fi
    break
  fi
  # GitHub may hold the merge on a check this reading counted. A merge state read before the checks settled can be
  # behind them, so that too has to stand.
  if [ "$code" -eq 0 ] && [ "${state#* }" = BLOCKED ] && [ "$(printf '%s\n' "$checks" | jq 'any(.[]; .counted)' |
       tr -d '\r')" = true ]; then
    blocked=$((blocked + 1))
    if [ "$blocked" -lt "$held_reads" ]; then sleep "$interval"; continue; fi
    code=7
  fi
  if [ "$code" -eq 8 ] && [ "$(only_stuck "$checks" '.stuck != null and .stuck.as == null and .reads >= $held')" = true ]
  then code=7; fi
  [ "$code" -eq 8 ] || break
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
# What was counted is said on every exit, and on 7 what held the wait too, with the rerun that gives a job a new
# record.
printf '%s\n' "$checks" | jq -r --argjson code "$code" '.[]
  | if .counted then "\(.name) is counted as \(.state), its conclusion: GitHub leaves \(.what) unfinished"
      + (if $code == 7 then ", and still holds the merge (BLOCKED)" else "" end)
    elif $code == 7 and .stuck then "\(.name) is stuck: GitHub leaves \(.what) unfinished, and \(.stuck.why)"
    else empty end' | tr -d '\r' >&2
if [ "$code" -eq 7 ]; then
  echo "nothing here settles that: rerunning the job by its number gives it a new record" >&2
fi
printf '%s\n' "$checks" | jq -r '.[] | [.name, .state] | @tsv' | tr -d '\r'
exit "$code"
