# Sourced, never run, by the helpers that publish text a caller wrote: the file they take it from, the repository it
# goes to, and the gate that judges it first. Why: docs/harness-boundaries.md (*Grant inventory and push helpers*).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
. "$(dirname "${BASH_SOURCE[0]}")/pick-python.sh"

# Sets `checkout`, the directory git calls the top of this one, resolved.
this_checkout() {
  checkout=$(git rev-parse --show-toplevel) ||
    { echo "not inside a git checkout" >&2; exit 3; }
  checkout=$(cd "$checkout" && pwd -P)
}

# Prints the input's path relative to the checkout, or refuses it.
text_input() {
  local arg="$1" dir rel inputs="$checkout/artifacts"
  case "$arg" in
    ''|*$'\n'*|*$'\r'*) echo "not a path this helper reads: $arg" >&2; exit 2 ;;
  esac
  [ ! -L "$arg" ] || { echo "a symbolic link is not a PR input: $arg" >&2; exit 2; }
  [ -f "$arg" ] || { echo "the caller-written file is missing: $arg" >&2; exit 2; }
  # `pwd -P` resolves every directory above the file, so a linked parent or a
  # `..` that leaves `artifacts/` lands outside the prefix and is refused.
  dir=$(cd -- "$(dirname -- "$arg")" && pwd -P) ||
    { echo "cannot resolve the directory holding $arg" >&2; exit 2; }
  case "$dir/" in
    "$inputs"/*) ;;
    *) echo "a PR input lives under $inputs/: $arg" >&2; exit 2 ;;
  esac
  rel="${dir#"$checkout"/}/$(basename -- "$arg")"
  # Without `--no-index`, check-ignore answers no for a tracked path, so this
  # one read refuses both a tracked input and an unignored one.
  git -C "$checkout" check-ignore -q -- "$rel" ||
    { echo "$rel is not ignored by git, so the branch could have written it" >&2; exit 2; }
  printf '%s\n' "$rel"
}

# Sets `repo`, this checkout's `owner/name`.
this_repository() {
  repo=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
    { echo "cannot resolve this checkout's repository" >&2; exit 3; }
  repo="${repo%$'\r'}"
  [ -n "$repo" ] ||
    { echo "this checkout's repository resolved to nothing" >&2; exit 3; }
}

# `run_python <script> <argument>...`, the script named from this directory. One that cannot start has judged nothing,
# and answers 2, as a gate that could not read its input does. UTF-8 is named, since a Windows console's encoding
# cannot print every subject.
run_python() {
  local script
  script="$(dirname "${BASH_SOURCE[0]}")/$1"
  shift
  [ -f "$script" ] || { echo "$script is missing, so nothing was judged" >&2; return 2; }
  pick_python || { echo "no Python 3.12 or newer starts here, so nothing was judged" >&2; return 2; }
  $python -I -X utf8 "$script" "$@"
}

# `judge <exit> <gate> <argument>...`: exit with it where the gate refuses the text, which a new text answers, and with
# 3 where the gate could not judge, which none does.
judge() {
  local refused="$1" rc=0
  shift
  "$@" >&2 || rc=$?
  case "$rc" in
    0) ;;
    1) echo "nothing was published: the text above is refused" >&2; exit "$refused" ;;
    *) echo "nothing was published: the text could not be judged" >&2; exit 3 ;;
  esac
}

# The gates CI runs, this checkout's copy of each.
commit_gate() { run_python ../../.github/commit-gate/commit_gate.py "$@"; }
# Both callers judge a description alone, so a dispatched executor's group, which its launcher exports, goes with it:
# a description that closes none of the group's issues agrees with itself, and the gate on the open pull request
# cannot tell (`.github/closure-gate/README.md`, *A dispatched executor's group*).
closure_gate() {
  run_python ../../.github/closure-gate/closure_gate.py "$@" \
    ${HARNESS_DISPATCH_ISSUES:+--group "$HARNESS_DISPATCH_ISSUES"}
}
