#!/usr/bin/env bash
# Read and restore what the rescue hook saved: `list`, `show <ref>`, `restore <ref>`.
# A restore checks the snapshot out into a new detached worktree under the main
# checkout's .claude/worktrees/, never into the tree this runs in, so getting
# work back can lose none (docs/harness-boundaries.md, *The rescue hook*).
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
usage() { echo "usage: git-rescue.sh list | show <ref> | restore <ref>" >&2; exit 2; }
[ "$#" -ge 1 ] || usage
git rev-parse --git-dir >/dev/null 2>&1 || { echo "not in a git repository" >&2; exit 2; }

# The one shape the hook writes, `refs/rescue/<UTC stamp>-<class>`, also without
# its `refs/`; nothing a caller passes can begin with '-' or name another ref.
ref_of() {
  local name="${1#refs/}"
  [[ "$name" =~ ^rescue/[0-9]{8}T[0-9]{6}\.[0-9]{6}Z-[a-z0-9-]+$ ]] ||
    { echo "not a rescue ref: $1" >&2; exit 2; }
  git show-ref --verify --quiet "refs/$name" || { echo "no such rescue ref: refs/$name" >&2; exit 3; }
  printf 'refs/%s\n' "$name"
}

# The commit holding a saved stash's untracked files, its third parent, or nothing.
# The class is asked first: a saved branch's tip may be a merge of three parents.
untracked_of() {
  [[ "$1" =~ Z-stash-(drop|clear)(-[0-9]+)?$ ]] || return 0
  git rev-parse --verify --quiet "$1^3^{commit}" || true
}

# The stamp in the name is when the hook ran; a saved branch or pushed tip keeps
# its own commit date, so the age is read from the name. GNU date, then BSD's.
age() {
  local stamp="$1" then now
  then=$(date -u -d "${stamp:0:4}-${stamp:4:2}-${stamp:6:2} ${stamp:9:2}:${stamp:11:2}:${stamp:13:2}" +%s 2>/dev/null ||
    date -u -j -f "%Y%m%dT%H%M%S" "${stamp:0:15}" +%s 2>/dev/null) || { printf '?'; return; }
  now=$(date -u +%s)
  local seconds=$((now - then))
  if [ "$seconds" -lt 3600 ]; then printf '%dm' $((seconds / 60))
  elif [ "$seconds" -lt 172800 ]; then printf '%dh' $((seconds / 3600))
  else printf '%dd' $((seconds / 86400))
  fi
}

case "$1" in
  list)
    [ "$#" -eq 1 ] || usage
    refs=$(git for-each-ref --sort=-refname --format='%(refname)' refs/rescue/)
    [ -n "$refs" ] || { echo "no rescue refs"; exit 0; }
    # A rescue ref holds no space, so the list splits on whitespace alone.
    for ref in $refs; do
      rest="${ref#refs/rescue/}"
      stamp="${rest%%Z-*}"
      printf '%s\t%s\t%s ago\n' "$ref" "${rest#*Z-}" "$(age "$stamp")"
    done
    ;;
  show)
    [ "$#" -eq 2 ] || usage
    ref=$(ref_of "$2")
    git show --stat "$ref"
    untracked=$(untracked_of "$ref")
    if [ -n "$untracked" ]; then
      printf '\nuntracked files:\n'
      git ls-tree -r --name-only --full-tree "$untracked"
    fi
    ;;
  restore)
    [ "$#" -eq 2 ] || usage
    ref=$(ref_of "$2")
    # The main checkout's root, whichever worktree this runs in: a path under a
    # linked one would nest a second worktree inside the first.
    common=$(git rev-parse --path-format=absolute --git-common-dir)
    [ "$(basename "$common")" = .git ] || { echo "no main checkout above $common" >&2; exit 2; }
    main=$(dirname "$common")
    path=".claude/worktrees/rescue-${ref#refs/rescue/}"
    git -C "$main" check-ignore -q "$path" ||
      { echo "$path is not ignored in $main — add .claude/worktrees/ to .gitignore" >&2; exit 2; }
    [ ! -e "$main/$path" ] || { echo "already restored: $main/$path" >&2; exit 3; }
    git -C "$main" -c core.longpaths=true worktree add --detach "$path" "$ref"
    untracked=$(untracked_of "$ref")
    if [ -n "$untracked" ]; then
      # Through an index of its own, so the files come back untracked, as they were.
      index="$(git -C "$main/$path" rev-parse --absolute-git-dir)/rescue-untracked"
      { GIT_INDEX_FILE="$index" git -C "$main/$path" read-tree "$untracked" &&
        GIT_INDEX_FILE="$index" git -C "$main/$path" -c core.longpaths=true checkout-index --all --force; } ||
        { echo "$main/$path lacks untracked files of $ref: they are in $untracked" >&2; exit 1; }
      rm -f "$index"
    fi
    echo "restored $ref into $main/$path"
    ;;
  *) usage ;;
esac
