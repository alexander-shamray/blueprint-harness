#!/usr/bin/env bash
# Replace the message of one pushed commit of this branch's open pull request and publish the result under a lease:
# /ship's answer to a red commit gate. A raw `git rebase -x` grant would take any command
# (`docs/harness-boundaries.md`); this takes a number, a commit and a message file, and spells the exec itself.
# Exit 4: a commit or branch origin holds otherwise; 7: a failed push; 9: a message the gate or private-names.sh refuses.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/published-text.sh"
. "$(dirname "${BASH_SOURCE[0]}")/private-names.sh"
. "$(dirname "${BASH_SOURCE[0]}")/git-pr-rewrite.sh"

[ "$#" -eq 3 ] ||
  { echo "usage: git-reword-pr.sh <pr-number> <commit> <message-file>, the file under artifacts/" >&2; exit 2; }
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $pr" >&2; exit 2; }
[[ "$2" =~ ^[0-9a-f]{7,40}$ ]] || { echo "the commit must be 7 to 40 hex characters: $2" >&2; exit 2; }
this_checkout
message=$(text_input "$3")

run_no_hooks
own_open_pr "$pr"
refuse_dirty
read_published
[ "$remote" = "$tip" ] || refuse_diverged
refuse_merges

# Found among the branch's own commits and no others, so no ref spelled in hex and no commit of main's is taken.
sha=$(git rev-list "$base_oid..HEAD" | awk -v wanted="$2" 'index($0, wanted) == 1')
case "$sha" in
  '') echo "$2 is not a commit of origin/main..$branch" >&2; exit 4 ;;
  *$'\n'*) echo "$2 names more than one commit of $branch: give more of it" >&2; exit 4 ;;
esac

# The message as a commit nothing points at, so the gate reads it as it will read the rewrite, trailer included, and
# the exec below names a commit rather than a path or text of the caller's.
parent=$(git rev-parse "$sha^")
worded=$(git stripspace < "$checkout/$message" | git commit-tree "$sha^{tree}" -p "$parent")
judge 9 commit_gate --pr "$pr" "$parent" "$worded"
this_repository
judge 9 names_no_private "$repo" "$(git log -1 --format=%B "$worded")"

# The commit is the first one replayed, the only one that is one past its parent.
replay "rewording $sha" "[ \"\$(git rev-list --count $parent..HEAD)\" != 1 ] || \
git log -1 --format=%B $worded | git commit --quiet --amend --allow-empty --cleanup=whitespace -F -" "$parent"

# What a review read is the tree, so a rewrite that moved it, or left the message, is put back rather than published.
# The tree was clean, so the reset discards nothing of the caller's.
reworded=$(git rev-parse "HEAD~$(git rev-list --count "$sha..$tip")")
if [ "$(git rev-parse 'HEAD^{tree}')" != "$(git rev-parse "$tip^{tree}")" ] ||
  [ "$(git log -1 --format=%B "$reworded")" != "$(git log -1 --format=%B "$worded")" ]; then
  git reset --quiet --hard "$tip"
  echo "the rewrite changed more than the message of $sha; the branch is as it was" >&2
  exit 6
fi

publish_rewrite "Once origin answers, run: bash .claude/scripts/git-push-force.sh"
rm -f -- "$checkout/$message"
echo "reworded $sha as $reworded; $branch was $tip and is $(git rev-parse HEAD), the same tree"
