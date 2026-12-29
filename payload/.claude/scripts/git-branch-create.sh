#!/usr/bin/env bash
# Create /branch's branch when no worktree is forked, from `origin/main` (clean
# rows, `--no-track` so /pr sets the upstream) or `HEAD` (dirty and detached
# rows, which carry the tree). Why not a prefix grant:
# `docs/harness-boundaries.md`, *Prefix grants and wildcard denies*.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
[ "$#" -eq 2 ] || { echo "usage: git-branch-create.sh <branch> <origin/main|HEAD>" >&2; exit 2; }
branch="$1"
base="$2"
case "$branch" in
  -*) echo "branch name may not start with '-'" >&2; exit 2 ;;
  *..*) echo "branch name may not contain '..'" >&2; exit 2 ;;
esac
[[ "$branch" =~ ^[A-Za-z0-9][A-Za-z0-9._/()-]*$ ]] ||
  { echo "not a branch name this helper will take: $branch" >&2; exit 2; }
# Folded and spelled out as git-rebase-onto-main.sh does: on a case-insensitive filesystem with `main` packed only,
# `Main` passes the existence check below and its new loose ref is then `main`'s.
case "$(printf %s "$branch" | tr '[:upper:]' '[:lower:]')" in
  main|heads/main|refs/heads/main|origin/main|refs/remotes/origin/main)
    echo "refusing to create main, spelled $branch" >&2; exit 3 ;;
esac
# Creation only: a name that already exists is refused, as the fork helper does,
# rather than reset, so no caller can reach -B/-B-like behaviour through here.
# Folded, as `main` is above: a case-exact check misses `Feat/X` beside a packed `feat/x`, whose loose ref then moves
# it on a case-insensitive filesystem. In bash, not a grep on a pipe (`docs/harness/pitfalls.md`, `pipefail`).
wanted=$(printf %s "refs/heads/$branch" | tr '[:upper:]' '[:lower:]')
heads=$(git for-each-ref --format='%(refname)' refs/heads/ | tr '[:upper:]' '[:lower:]')
[[ $'\n'"$heads"$'\n' != *$'\n'"$wanted"$'\n'* ]] ||
  { echo "branch already exists: $branch, or a spelling of it that differs only in case" >&2; exit 3; }
# 5 where the name holds a private target's and the repository is public, 6 where that could not be judged.
named=0
. "$(dirname "$0")/private-names.sh"
refuse_private_branch "$branch" || named=$?
case "$named" in 0) ;; 5) exit 5 ;; *) exit 6 ;; esac
case "$base" in
  origin/main)
    git show-ref --verify --quiet refs/remotes/origin/main ||
      { echo "no refs/remotes/origin/main — fetch first (step 1)" >&2; exit 4; }
    git checkout -b "$branch" --no-track origin/main
    ;;
  HEAD)
    git checkout -b "$branch"
    ;;
  *)
    echo "base must be origin/main or HEAD, not: $base" >&2; exit 2 ;;
esac
