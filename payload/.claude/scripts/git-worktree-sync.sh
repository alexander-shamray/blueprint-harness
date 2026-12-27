#!/usr/bin/env bash
# Open /ship's worktree on a sync pull request's branch, and nothing else:
# `git fetch origin <branch>` into origin/<branch>, then `git branch --track
# <branch> origin/<branch>` and `git worktree add <path> <branch>`. A prefix grant on `git worktree add` buys `-B`, which
# resets a branch with no rescue snapshot of its tip; the branch is a sync head.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
[ "$#" -eq 2 ] || { echo "usage: git-worktree-sync.sh <path> <branch>" >&2; exit 2; }
path="$1"
branch="$2"
# Established first because the checks below read `git rev-parse` inside `[ ]`,
# where a failure is an empty string that `set -e` never sees.
git rev-parse --git-dir >/dev/null 2>&1 ||
  { echo "not in a git repository" >&2; exit 2; }
# The whole of pr.py's SYNC_HEAD, anchored at both ends and held equal to it by
# harness_sync/tests/test_sync_pr_constants.py. A leading '-' cannot match, so
# nothing the caller passes arrives as a flag.
[[ "$branch" =~ ^chore/harness-sync-[0-9a-f]{7}$ ]] ||
  { echo "not a sync branch: $branch" >&2; exit 2; }
# git-worktree-fork.sh's shape and checks: the one location EnterWorktree moves
# the session into without a confirmation, and a relative path that means the
# main checkout only when run from its root.
[[ "$path" =~ ^\.claude/worktrees/[A-Za-z0-9][A-Za-z0-9._-]*$ ]] ||
  { echo "path must be .claude/worktrees/<name>" >&2; exit 2; }
[ -z "$(git rev-parse --show-prefix)" ] ||
  { echo "run from the checkout root" >&2; exit 2; }
[ "$(git rev-parse --git-dir)" = "$(git rev-parse --git-common-dir)" ] ||
  { echo "run from the main checkout, not a linked worktree" >&2; exit 2; }
git check-ignore -q "$path" ||
  { echo "$path is not ignored — add .claude/worktrees/ to .gitignore" >&2; exit 2; }
[ ! -e "$path" ] || { echo "path already exists: $path" >&2; exit 2; }
# It must not exist: refusing here is what makes the missing -B harmless, since
# a caller cannot reset a branch by passing its name.
# Folded, as git-worktree-fork.sh does: a case-exact check misses a packed different-case sibling, whose loose ref
# then moves it on a case-insensitive filesystem. In bash, not a grep on a pipe (`docs/harness/pitfalls.md`).
wanted=$(printf %s "refs/heads/$branch" | tr '[:upper:]' '[:lower:]')
heads=$(git for-each-ref --format='%(refname)' refs/heads/ | tr '[:upper:]' '[:lower:]')
[[ $'\n'"$heads"$'\n' != *$'\n'"$wanted"$'\n'* ]] ||
  { echo "branch already exists: $branch, or a spelling of it that differs only in case" >&2; exit 3; }
# Into the tracking ref by an explicit refspec, as git-trailer-pr.sh fetches:
# under a narrowed remote.origin.fetch a bare fetch writes FETCH_HEAD alone. A
# failed fetch stops here even where a stale origin/<branch> is left, so the
# start point below is always the tip just read.
git fetch -q origin "+refs/heads/$branch:refs/remotes/origin/$branch" ||
  { echo "origin has no such branch: $branch" >&2; exit 4; }
# `--track` sets the upstream, which a sync run reads only as `git status -sb`'s
# ahead/behind; the start point is origin's tip, not the local `main` a bare name is.
# The branch is made apart from the add, and taken back where the add fails, as git-worktree-fork.sh does and argues:
# left behind, it makes every retry exit 3 above. The exit stays git's.
start=$(git rev-parse "refs/remotes/origin/$branch")
git branch --quiet --track "$branch" "refs/remotes/origin/$branch"
added=0
git -c core.longpaths=true worktree add "$path" "$branch" || added=$?
[ "$added" -ne 0 ] || exit 0
if ! worktrees=$(git worktree list --porcelain) ||
  [[ $'\n'"${worktrees//$'\r'/}"$'\n' == *$'\n'"branch refs/heads/$branch"$'\n'* ]]; then
  echo "$branch is kept: a worktree holds it, or the worktrees cannot be read" >&2
elif git update-ref --no-deref -d "refs/heads/$branch" "$start" 2>/dev/null; then
  git config --remove-section "branch.$branch" 2>/dev/null || :
  echo "removed $branch, which this failed run created" >&2
else
  echo "$branch is kept: it is not at $start, or could not be deleted" >&2
fi
exit "$added"
