# Sourced by the helpers that publish a text, never run: `refuse_private_names <repo> <text>` returns 0 when <text> may
# go to <repo>, and otherwise 5, the text naming a private target, or 3, a read failing, with nothing published. Only a
# repository GitHub reads as private takes any text; elsewhere each repository private_names.py lists, from this
# checkout's configs and the owner's list beside it, is private unless GitHub reads it public, so a failed read refuses its name rather than passing it.
# Why: docs/harness/working-rules.md, *Issues and the task list*.
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/pick-python.sh"

# `refuse_private_branch <branch>`: the same for a branch's name, which the first push publishes, before the branch is
# made. The names are looked for first, in this checkout, so GitHub is asked only about a branch that holds one.
refuse_private_branch() {
  local here root repos repo rc=0 all=()
  here=$(dirname "${BASH_SOURCE[0]}")
  root=$(git rev-parse --show-toplevel) || return 3
  # With neither, no list names a repository.
  [ -e "$root/.harness/config.json" ] || [ -e "$root/targets.json" ] || return 0
  pick_python || { echo "no Python 3.12 to look for a private target's name in $1" >&2; return 3; }
  repos=$($python "$here/private_names.py" repos "$root") || return 3
  while IFS= read -r repo; do
    repo="${repo%$'\r'}"
    [ -z "$repo" ] || all+=("$repo")
  done < <(printf '%s\n' "$repos")
  [ "${#all[@]}" -gt 0 ] || return 0
  printf '%s' "$1" | $python "$here/private_names.py" check "$root" "${all[@]}" 2> /dev/null || rc=$?
  [ "$rc" -ne 0 ] || return 0
  repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
    { echo "cannot read this checkout's repository, so whether $1 may be pushed there is unknown" >&2; return 3; }
  refuse_private_names "${repo%$'\r'}" "$1"
}

refuse_private_names() {
  local dest="$1" text="$2" here root visibility repos repo private=()
  here=$(dirname "${BASH_SOURCE[0]}")
  root=$(cd "$here/../.." && pwd)
  visibility=$(gh_read repo view "$dest" --json visibility --jq .visibility) ||
    { echo "cannot read $dest's visibility, so nothing is published there" >&2; return 3; }
  [ "${visibility%$'\r'}" != PRIVATE ] || return 0
  pick_python ||
    { echo "no Python 3.12 to look for a private target's name, so nothing is published in $dest" >&2; return 3; }
  repos=$($python "$here/private_names.py" repos "$root") || return 3
  while IFS= read -r repo; do
    repo="${repo%$'\r'}"
    [ -n "$repo" ] && [ "$repo" != "$dest" ] || continue
    visibility=$(gh_read repo view "$repo" --json visibility --jq .visibility </dev/null 2>/dev/null) ||
      visibility=""
    [ "${visibility%$'\r'}" = PUBLIC ] || private+=("$repo")
  done < <(printf '%s\n' "$repos")
  [ "${#private[@]}" -gt 0 ] || return 0
  printf '%s' "$text" | $python "$here/private_names.py" check "$root" "${private[@]}"
}

# `names_no_private <repo> <text>`: the same answer in the exits published-text.sh's `judge` reads: 1 a text refused, 2
# one that could not be judged.
names_no_private() {
  local rc=0
  refuse_private_names "$@" || rc=$?
  case "$rc" in
    0) ;;
    5) return 1 ;;
    *) return 2 ;;
  esac
}
