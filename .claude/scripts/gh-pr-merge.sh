#!/usr/bin/env bash
# Land one of this repository's pull requests by rebase, bound to a named head: /ship's merge step. A raw
# `gh pr merge --rebase` grant is a prefix match, so a trailing `--admin` would merge past the failing checks /ship
# treats as a stop (`docs/harness-boundaries.md`); this helper takes two arguments and spells every flag itself. The
# method is fixed: `--squash` discards the commits /commit split.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
[ "$#" -eq 2 ] ||
  { echo "usage: gh-pr-merge.sh <pr-number> <head-oid>" >&2; exit 2; }
pr="$1"
oid="$2"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $pr" >&2; exit 2; }
# The oid is required rather than optional. `--match-head-commit` is the one
# guard in /ship's merge step that fails closed: without it a push landing between the
# checks and the merge lands a commit whose checks never ran.
[[ "$oid" =~ ^[0-9a-f]{40}$ ]] ||
  { echo "head oid must be a full 40-character sha: $oid" >&2; exit 2; }

# The repository is resolved from the checkout, never accepted, so `--repo`
# cannot be aimed elsewhere. Blank counts as missing: `gh` printing an empty
# string exits 0, and an empty `--repo` falls back to whatever the checkout
# resolves to at merge time.
repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
  { echo "cannot resolve this checkout's repository" >&2; exit 3; }
[ -n "$repo" ] ||
  { echo "this checkout's repository resolved to nothing" >&2; exit 3; }

# The caller supplies the number and the oid both, so the oid alone binds
# nothing: any open pull request named with its own head would pass. The pull
# request must be the one for the branch checked out here, from this
# repository rather than a fork, into `main`, with that head.
branch=$(git branch --show-current)
[ -n "$branch" ] ||
  { echo "not on a PR branch: nothing to bind pull request #$pr to" >&2; exit 3; }
# Folded and spelled out as git-trailer-pr.sh does: on a case-insensitive filesystem `Main` is `main`'s ref.
case "$(printf %s "$branch" | tr '[:upper:]' '[:lower:]')" in
  main|heads/main|refs/heads/main|origin/main|refs/remotes/origin/main)
    echo "not on a PR branch: nothing to bind pull request #$pr to, on main spelled $branch" >&2; exit 3 ;;
esac
head=$(gh_read pr view "$pr" --repo "$repo" \
  --json headRefName,headRefOid,isCrossRepository,baseRefName \
  --jq '[.headRefName, .headRefOid, (.isCrossRepository|tostring), .baseRefName] | @tsv') ||
  { echo "cannot read pull request #$pr" >&2; exit 3; }
IFS=$'\t' read -r head_branch head_oid cross base < <(printf '%s\n' "${head%$'\r'}")
[ "$base" = main ] ||
  { echo "pull request #$pr targets $base, not main" >&2; exit 3; }
[ "$cross" = false ] ||
  { echo "pull request #$pr comes from another repository" >&2; exit 3; }
[ "$head_branch" = "$branch" ] ||
  { echo "pull request #$pr is for $head_branch, not the checked-out $branch" >&2; exit 3; }
[ "$head_oid" = "$oid" ] ||
  { echo "pull request #$pr's head is $head_oid, not $oid" >&2; exit 3; }

# A merge whose answer the network dropped may have landed, so the pull request is read before a second try, and after
# any try that follows a drop: GitHub refuses a second merge while the first is still landing.
lost=0
for try in 1 2 3; do
  rc=0
  gh_write pr merge --rebase --repo "$repo" --match-head-commit "$oid" "$pr" || rc=$?
  [ "$rc" -ne 0 ] || exit 0
  [ "$NETWORK_DROPPED" -eq 0 ] || lost=1
  [ "$lost" -eq 1 ] || exit "$rc"
  became=$(gh_read pr view "$pr" --repo "$repo" --json state,headRefOid --jq '.state + " " + .headRefOid') ||
    { echo "cannot read whether pull request #$pr merged" >&2; exit 3; }
  case "${became%$'\r'}" in
    "MERGED $oid") echo "pull request #$pr merged at $oid, though the answer to try $try was lost"; exit 0 ;;
    "OPEN $oid") ;;
    *) echo "pull request #$pr reads ${became%$'\r'} after a merge whose answer was lost, not $oid" >&2; exit 3 ;;
  esac
  [ "$NETWORK_DROPPED" -eq 1 ] || exit "$rc"
done
echo "network: $try merges of pull request #$pr got no answer, and it is still open" >&2
exit "$rc"
