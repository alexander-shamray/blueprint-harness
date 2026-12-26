# Sourced, never run, by the helpers that rewrite an open pull request's pushed commits: the refusals ahead of the
# rewrite, the replay and the leased push. gh-pr-body.sh takes the first refusal alone.
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/git-push-url.sh"

# A target's hooks never run inside a rewrite, for git-rebase-onto-main.sh's reason: a `pre-rebase`,
# `post-rewrite`, `commit-msg` or `pre-push` hook of its own would run in, and could veto or alter, a rewrite of
# published history. `core.hooksPath` is an empty directory made for the run, set once through the environment before
# any other git runs, so the sequencer's git and the amend in the exec inherit it. The entry is appended to any the
# caller already set.
run_no_hooks() {
  no_hooks=$(mktemp -d)
  trap 'ended=$?; rmdir "$no_hooks" 2>/dev/null || :; limit_ends "$ended"' EXIT
  local hook_entry="${GIT_CONFIG_COUNT:-0}"
  export "GIT_CONFIG_KEY_$hook_entry=core.hooksPath" \
    "GIT_CONFIG_VALUE_$hook_entry=$no_hooks" \
    "GIT_CONFIG_COUNT=$((hook_entry + 1))"
}

# Sets `branch`, the one checked out, and refuses unless pull request `$1` is its own open one into main. The number is
# the caller's, so it is bound to this branch: a trailer naming another pull request is the one a revert helper would
# act on, and a description written to another is that one's lost.
own_open_pr() {
  local row state head_branch base cross
  branch=$(git branch --show-current)
  [ -n "$branch" ] || { echo "not on a PR branch: a detached HEAD has no pull request" >&2; exit 3; }
  # Folded and spelled out as git-rebase-onto-main.sh does: on this host's case-insensitive filesystem `Main` is
  # `main`'s ref, and one string compare is one spelling.
  case "$(printf %s "$branch" | tr '[:upper:]' '[:lower:]')" in
    main|heads/main|refs/heads/main|origin/main|refs/remotes/origin/main)
      echo "refusing to rewrite main, spelled $branch: not on a PR branch" >&2; exit 3 ;;
  esac
  row=$(gh_read pr view "$1" --json state,headRefName,baseRefName,isCrossRepository \
    --jq '[.state, .headRefName, .baseRefName, (.isCrossRepository|tostring)] | @tsv') ||
    { echo "cannot read pull request #$1" >&2; exit 3; }
  IFS=$'\t' read -r state head_branch base cross < <(printf '%s\n' "${row%$'\r'}")
  [ "$state" = OPEN ] || { echo "pull request #$1 is $state, not OPEN" >&2; exit 3; }
  [ "$head_branch" = "$branch" ] || { echo "pull request #$1 is for $head_branch, not $branch" >&2; exit 3; }
  [ "$base" = main ] && [ "$cross" = false ] ||
    { echo "pull request #$1 is not a same-repository one into main" >&2; exit 3; }
}

# Every untracked file is named, whatever status.showUntrackedFiles says: `no` would read untracked work as clean.
refuse_dirty() {
  local dirty
  dirty=$(git status --porcelain --untracked-files=all)
  [ -z "$dirty" ] || { echo "the tree is not clean: commit or stash first" >&2; exit 3; }
}

# Sets `remote`, origin's tip of the branch, `tip`, this checkout's, and `base_oid`, where the branch left main.
# Rewriting is only safe over what origin already holds: an unpushed commit would be published by the lease, and an
# unseen one discarded by it. Both refspecs are spelled out, as git-push-force.sh's is, since a narrowed
# remote.origin.fetch updates neither tracking ref read here.
read_published() {
  # Ahead of the rewrite, so a refusal leaves the commits as they were, and at its own exit: 7 below is a push that
  # failed after the rewrite, whose answer is a second push, and that cannot answer this.
  origin_pushes_where_added || exit 8
  git_read fetch --quiet origin "+refs/heads/main:refs/remotes/origin/main" \
    "+refs/heads/$branch:refs/remotes/origin/$branch"
  remote=$(git rev-parse "refs/remotes/origin/$branch")
  tip=$(git rev-parse HEAD)
  base_oid=$(git merge-base origin/main HEAD)
}

refuse_diverged() { echo "origin/$branch is $remote, not the local $tip: push or pull first" >&2; exit 4; }

refuse_merges() {
  local merges
  merges=$(git rev-list --merges "$base_oid..HEAD")
  [ -z "$merges" ] ||
    { echo "the branch holds a merge commit, which the commit gate refuses whatever its message says" >&2; exit 5; }
}

# `replay <what> <exec-command> <upstream>`: run the command after each commit of `<upstream>..HEAD`.
replay() {
  local what="$1" exec_cmd="$2" upstream="$3" attempt=1 retry err
  # A concurrent git reader can hold the worktree index for an instant, which fails the rewrite with an `index.lock`
  # message and nothing wrong. One more attempt after the abort is safe, since the abort restores the branch; any other
  # failure, and a second lock failure, stops. The wait comes first: the abort wants that lock too, and one that
  # cannot take it leaves the rewrite in progress, which is said rather than called the branch as it was.

  # The flags are spelled, as git-rebase-onto-main.sh spells them, and the result is force-pushed. The last three are
  # defensive: git limits `rebase.autoSquash` to interactive mode and takes no fork point when a base is named, so
  # they hold against a change of git's version or mode.
  until err=$(GIT_SEQUENCE_EDITOR=true git rebase --quiet --no-rebase-merges --no-update-refs --no-autosquash \
      --no-fork-point --no-autostash -x "$exec_cmd" "$upstream" 2>&1); do
    retry=0
    if [ "$attempt" -eq 1 ] && [[ "$err" == *index.lock* ]]; then
      retry=1; sleep 1
    fi
    git rebase --abort 2>/dev/null || true
    if [ -d "$(git rev-parse --git-path rebase-merge)" ]; then
      printf '%s\n' "$err" >&2
      echo "$what failed and the abort did too: run 'git rebase --abort' once nothing holds the index" >&2
      exit 6
    fi
    if [ "$retry" -eq 1 ]; then
      attempt=2; continue
    fi
    printf '%s\n' "$err" >&2
    echo "$what failed; the branch is as it was" >&2; exit 6
  done
}

# `publish_rewrite <what-to-do-if-it-fails>`: the branch, over the tip `read_published` read and no other.
publish_rewrite() {
  git push --quiet --force-with-lease="refs/heads/$branch:$remote" origin "HEAD:refs/heads/$branch" ||
    { echo "the push failed, so the rewrite is in the local branch and not in origin's. $1" >&2; exit 7; }
}
