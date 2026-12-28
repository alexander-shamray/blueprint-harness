#!/usr/bin/env bash
# Revert one pull request on the current branch: the commits on origin/main whose `PR: #<n>` trailer names it,
# newest first, each as its own `git revert` carrying `Reverts: #<n>`. The trailer is read by git, so a line quoted in
# a body does not select a commit. History from before the trailer began has none, and is reverted by hand.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).

[ "$#" -eq 1 ] || { echo "usage: git-revert-pr.sh <pr-number>" >&2; exit 2; }
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $pr" >&2; exit 2; }

branch=$(git branch --show-current)
[ -n "$branch" ] ||
  { echo "not on a working branch: reverts land on a branch, never on main" >&2; exit 3; }
# Folded and spelled out as git-trailer-pr.sh does: on a case-insensitive filesystem `Main` is `main`'s ref.
case "$(printf %s "$branch" | tr '[:upper:]' '[:lower:]')" in
  main|heads/main|refs/heads/main|origin/main|refs/remotes/origin/main)
    echo "not on a working branch: reverts land on a branch, never on main, spelled $branch" >&2; exit 3 ;;
esac
# Every untracked file is named, whatever status.showUntrackedFiles says: `no` would read untracked work as clean.
dirty=$(git status --porcelain --untracked-files=all)
[ -z "$dirty" ] || { echo "the tree is not clean: commit or stash first" >&2; exit 3; }

# Into the tracking ref by an explicit refspec, as git-trailer-pr.sh fetches: under a narrowed remote.origin.fetch a
# bare fetch writes FETCH_HEAD alone, and a stale origin/main would revert part of the pull request and say it was all.
git fetch --quiet origin "+refs/heads/main:refs/remotes/origin/main" ||
  { echo "cannot fetch main from origin, so nothing is reverted" >&2; exit 6; }
wanted="PR: #$pr"
picked=()
for sha in $(git log refs/remotes/origin/main --topo-order --format=%H -E \
    --grep="^PR[[:space:]]*:[[:space:]]*#$pr[[:space:]]*\$"); do
  named=$(git log -1 --format=%B "$sha" | git interpret-trailers --parse | grep -E '^PR:' || true)
  if [ "$named" = "$wanted" ]; then
    picked+=("$sha")
  fi
done
[ "${#picked[@]}" -gt 0 ] ||
  { echo "no commit on origin/main carries '$wanted' as a trailer" >&2; exit 4; }

for sha in "${picked[@]}"; do
  if ! git revert --no-edit "$sha" >/dev/null; then
    git revert --abort || true
    echo "reverting $sha failed; the branch holds the reverts before it and the rest are not made" >&2; exit 5
  fi
  git commit --quiet --amend --no-edit --trailer "Reverts: #$pr"
done
echo "reverted ${#picked[@]} commit(s) of #$pr on $branch"
