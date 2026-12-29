#!/usr/bin/env bash
# Add `PR: #<n>` to every commit of this branch that lacks it and publish the result under a lease: /pr's step after
# creating the pull request, so the SHA rewrite lands before the first review round. A raw `git rebase -x` grant
# would take any command (`docs/harness-boundaries.md`); this takes a number and spells the exec itself.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/git-pr-rewrite.sh"

[ "$#" -eq 1 ] || { echo "usage: git-trailer-pr.sh <pr-number>" >&2; exit 2; }
pr="$1"
[[ "$pr" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $pr" >&2; exit 2; }

run_no_hooks
own_open_pr "$pr"
refuse_dirty
read_published
# One line per commit of `origin/main..<ref>`: a hash of its tree, author and message with this run's `PR: #<n>` line
# and every blank line dropped, since git adds one above a `---` too, so a commit differing only by that trailer hashes
# alike.
commits_but_the_trailer() {
  local sha
  for sha in $(git rev-list --reverse "origin/main..$1"); do
    {
      git log -1 --format='%T%n%an <%ae> %ad' "$sha"
      git log -1 --format=%B "$sha" | { grep -vxE "PR: #$pr"$'\r''?' || :; } | git stripspace |
        { grep -v '^$' || :; }
    } | git hash-object --stdin
  done
}
# A rewrite whose push failed leaves the same commits under the trailer alone, so origin's tip is then the lease to
# publish against. Any other difference, a tree, an author or a message, is work this checkout lacks or has not
# pushed, which the lease would replace.
if [ "$remote" != "$tip" ]; then
  [ "$(commits_but_the_trailer "$remote")" = "$(commits_but_the_trailer HEAD)" ] ||
    refuse_diverged
fi
refuse_merges

wanted="PR: #$pr"
owned=0
for sha in $(git rev-list "$base_oid..HEAD"); do
  named=$(git log -1 --format=%B "$sha" | git interpret-trailers --parse | grep -E '^PR:' || true)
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
  # Not `git commit --trailer`, which writes below a `---` line, where no reader of trailers looks: Dependabot's have one.
  exec_cmd="git log -1 --format=%B | git interpret-trailers --parse | grep -qx '$wanted' || \
git log -1 --format=%B | git interpret-trailers --trailer '$wanted' | \
git commit --quiet --amend --allow-empty --cleanup=whitespace -F -"
  replay "adding the trailer" "$exec_cmd" "$base_oid"
fi

publish_rewrite "Rerun once origin answers"
echo "added $wanted to $((total - owned)) commit(s) and published $branch at $(git rev-parse HEAD)"
