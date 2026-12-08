#!/usr/bin/env bash
# Add `PR: #<n>` to every commit of this branch that lacks it and publish the result under a lease: /pr's step after
# creating the pull request, so the SHA rewrite lands before the first review round. A raw `git rebase -x` grant
# would take any command (`docs/harness-boundaries.md`); this takes a number and spells the exec itself.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/git-push-url.sh"

[ "$#" -eq 1 ] || { echo "usage: git-trailer-pr.sh <pr-number>" >&2; exit 2; }
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $pr" >&2; exit 2; }

# A target's hooks never run inside this helper, for git-rebase-onto-main.sh's reason: a `pre-rebase`,
# `post-rewrite`, `commit-msg` or `pre-push` hook of its own would run in, and could veto or alter, a rewrite of
# published history. `core.hooksPath` is an empty directory made for the run, set once through the environment before
# any git runs, so the sequencer's git and the amend in the exec inherit it. The entry is appended to any the caller
# already set.
no_hooks=$(mktemp -d)
trap 'rmdir "$no_hooks" 2>/dev/null || :' EXIT
hook_entry="${GIT_CONFIG_COUNT:-0}"
export "GIT_CONFIG_KEY_$hook_entry=core.hooksPath" \
  "GIT_CONFIG_VALUE_$hook_entry=$no_hooks" \
  "GIT_CONFIG_COUNT=$((hook_entry + 1))"

branch=$(git branch --show-current)
[ -n "$branch" ] || { echo "not on a PR branch: nothing to add the trailer to" >&2; exit 3; }
# Folded and spelled out as git-rebase-onto-main.sh does: on this host's case-insensitive filesystem `Main` is `main`'s
# ref, and one string compare is one spelling.
case "$(printf %s "$branch" | tr '[:upper:]' '[:lower:]')" in
  main|heads/main|refs/heads/main|origin/main|refs/remotes/origin/main)
    echo "refusing to rewrite main, spelled $branch: not on a PR branch" >&2; exit 3 ;;
esac
# Every untracked file is named, whatever status.showUntrackedFiles says: `no` would read untracked work as clean.
dirty=$(git status --porcelain --untracked-files=all)
[ -z "$dirty" ] || { echo "the tree is not clean: commit or stash first" >&2; exit 3; }

# The number is the caller's, so it is bound to this branch: a trailer naming another pull request is the one a
# revert helper would act on.
row=$(gh_read pr view "$pr" --json state,headRefName,baseRefName,isCrossRepository \
  --jq '[.state, .headRefName, .baseRefName, (.isCrossRepository|tostring)] | @tsv') ||
  { echo "cannot read pull request #$pr" >&2; exit 3; }
IFS=$'\t' read -r state head_branch base cross < <(printf '%s\n' "${row%$'\r'}")
[ "$state" = OPEN ] || { echo "pull request #$pr is $state, not OPEN" >&2; exit 3; }
[ "$head_branch" = "$branch" ] || { echo "pull request #$pr is for $head_branch, not $branch" >&2; exit 3; }
[ "$base" = main ] && [ "$cross" = false ] || { echo "pull request #$pr is not a same-repository one into main" >&2; exit 3; }

# Ahead of the rewrite, so a refusal leaves the commits as they were, and at its own exit: 7 below is a push that failed
# after the rewrite, whose answer is a rerun, and a rerun cannot answer this.
origin_pushes_where_added || exit 8

# Rewriting is only safe over what origin already holds: an unpushed commit would be published by the lease, and an
# unseen one discarded by it. Both refspecs are spelled out, as git-push-force.sh's is, since a narrowed
# remote.origin.fetch updates neither tracking ref read below.
git fetch --quiet origin "+refs/heads/main:refs/remotes/origin/main" "+refs/heads/$branch:refs/remotes/origin/$branch"
remote=$(git rev-parse "refs/remotes/origin/$branch")
tip=$(git rev-parse HEAD)
# One line per commit of `origin/main..<ref>`: a hash of its tree, author and message with this run's `PR: #<n>` line
# dropped and the spacing it adds normalised away, so a commit differing only by that trailer hashes alike.
commits_but_the_trailer() {
  local sha
  for sha in $(git rev-list --reverse "origin/main..$1"); do
    {
      git show -s --format='%T%n%an <%ae> %ad' "$sha"
      git show -s --format=%B "$sha" | { grep -vxE "PR: #$pr"$'\r''?' || :; } | git stripspace
    } | git hash-object --stdin
  done
}
# A rewrite whose push failed leaves the same commits under the trailer alone, so origin's tip is then the lease to
# publish against. Any other difference, a tree, an author or a message, is work this checkout lacks or has not
# pushed, which the lease would replace.
if [ "$remote" != "$tip" ]; then
  [ "$(commits_but_the_trailer "$remote")" = "$(commits_but_the_trailer HEAD)" ] ||
    { echo "origin/$branch is $remote, not the local $tip: push or pull first" >&2; exit 4; }
fi

base_oid=$(git merge-base origin/main HEAD)
merges=$(git rev-list --merges "$base_oid..HEAD")
[ -z "$merges" ] || { echo "the branch holds a merge commit; the commit gate refuses it, so there is nothing to add" >&2; exit 5; }

wanted="PR: #$pr"
owned=0
for sha in $(git rev-list "$base_oid..HEAD"); do
  named=$(git show -s --format=%B "$sha" | git interpret-trailers --parse | grep -E '^PR:' || true)
  if [ -z "$named" ]; then
    continue
  elif [ "$named" = "$wanted" ]; then
    owned=$((owned + 1))
  else
    echo "$sha carries '$named', not '$wanted'" >&2; exit 5
  fi
done
total=$(git rev-list --count "$base_oid..HEAD")
if [ "$owned" -eq "$total" ] && [ "$remote" = "$tip" ]; then
  echo "every commit already carries $wanted"; exit 0
fi

# The exec skips a commit that has the trailer, so a rerun after a failed push changes nothing already done.
if [ "$owned" -lt "$total" ]; then
  exec_cmd="git log -1 --format=%B | git interpret-trailers --parse | grep -qx '$wanted' || git commit --amend --no-edit --trailer '$wanted'"
  # A concurrent git reader can hold the worktree index for an instant, which fails the rewrite with an `index.lock`
  # message and nothing wrong. One more attempt after the abort is safe, since the abort restores the branch; any other
  # failure, and a second lock failure, stops. The wait comes first: the abort wants that lock too, and one that
  # cannot take it leaves the rewrite in progress, which is said rather than called the branch as it was.
  attempt=1
  # The flags are spelled, as git-rebase-onto-main.sh spells them, and the result is force-pushed. The last three are
  # defensive: git limits `rebase.autoSquash` to interactive mode and takes no fork point when a base is named, so
  # they hold against a change of git's version or mode.
  until err=$(GIT_SEQUENCE_EDITOR=true git rebase --quiet --no-rebase-merges --no-update-refs --no-autosquash \
      --no-fork-point --no-autostash -x "$exec_cmd" "$base_oid" 2>&1); do
    retry=0
    if [ "$attempt" -eq 1 ] && [[ "$err" == *index.lock* ]]; then
      retry=1; sleep 1
    fi
    git rebase --abort 2>/dev/null || true
    if [ -d "$(git rev-parse --git-path rebase-merge)" ]; then
      printf '%s\n' "$err" >&2
      echo "adding the trailer failed and the abort did too: run 'git rebase --abort' once nothing holds the index" >&2
      exit 6
    fi
    if [ "$retry" -eq 1 ]; then
      attempt=2; continue
    fi
    printf '%s\n' "$err" >&2
    echo "adding the trailer failed; the branch is as it was" >&2; exit 6
  done
fi

git push --quiet --force-with-lease="refs/heads/$branch:$remote" origin "HEAD:refs/heads/$branch" ||
  { echo "the push failed; the local branch carries the trailers, origin's does not. Rerun once origin answers" >&2; exit 7; }
echo "added $wanted to $((total - owned)) commit(s) and published $branch at $(git rev-parse HEAD)"
