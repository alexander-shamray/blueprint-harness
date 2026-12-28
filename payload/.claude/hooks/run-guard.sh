#!/usr/bin/env sh
# Runs the guard hooks of one event, `run-guard.sh <guard>.py...`, with whichever Python 3.12 or newer this host has,
# each exactly once and all in one interpreter, and leaves with 2 on every way it can fail, since 2 is the status
# a PreToolUse hook blocks with. Where this file never ran, the wiring's `onFailure` refuses instead. Why
# each part is here: docs/harness-boundaries.md (*The guard launcher*).
set -eu

# Every exit not a guard's verdict is 2: `set -e`, an unset name and a SIGPIPE leave otherwise, and none blocks by itself.
trap 'exit 2' EXIT
trap 'exit 2' PIPE

# No interpreter started below reads Python's user site, whose `.pth` and `usercustomize` would run inside the guard:
# exported once, so every probe, the prover and any Python a guard starts hold it, where `-s` holds one line.
PYTHONNOUSERSITE=1
export PYTHONNOUSERSITE
# And every start below takes `-S`, so none reads a site directory at all: an install under the home, pyenv's, conda's
# or uv's, reads its own site-packages whatever the variable says, and the guards import only the standard library.
# `-P` keeps the script's own directory off the path, where a `json.py` beside the guards would be theirs.

[ "$#" -ge 1 ] ||
  { echo "usage: run-guard.sh <guard-git-argv.py|guard-sed-crlf.py|guard-edit-target.py|rescue-snapshot.py>..." >&2; exit 2; }

# A closed set, as every helper's: a launcher that took any path would run any script through the hook wiring.
for guard in "$@"; do
  case "$guard" in
    guard-git-argv.py|guard-sed-crlf.py|guard-edit-target.py|rescue-snapshot.py) ;;
    *) echo "run-guard.sh: not a guard this launcher runs: $guard" >&2; exit 2 ;;
  esac
done
# No name in the set holds a space, so the list is split again where it is used.
guards="$*"
count=$#

# Beside this file, so the launcher and the guard come from one checkout. A Windows interpreter needs a Windows path,
# which MSYS would not convert for one holding an apostrophe: a path that starts at a drive is one already and is cut
# with no process started, and any other goes through `pwd -W`, which a POSIX shell refuses, so `pwd` answers.
# The hook wiring sources this file into the shell Claude Code started, whose `$0` names that shell and no launcher.
case "$0" in
  run-guard.sh|*[\\/]run-guard.sh) self=$0 ;;
  *)
    [ -n "${CLAUDE_PROJECT_DIR:-}" ] ||
      { echo "run-guard.sh: sourced with no CLAUDE_PROJECT_DIR to find the guards by; refusing the call" >&2; exit 2; }
    self=$CLAUDE_PROJECT_DIR/.claude/hooks/run-guard.sh
    ;;
esac
case "$self" in
  [A-Za-z]:[\\/]*) dir=${self%[\\/]*} ;;
  *[\\/]*) dir=${self%[\\/]*}; dir=$(CDPATH= cd -- "${dir:-/}" && { pwd -W 2>/dev/null || pwd; }) ;;
  *) dir=$(pwd -W 2>/dev/null || pwd) ;;
esac

# The candidate the probes below reach first on this host, and the name its mark goes by.
if command -v py >/dev/null 2>&1; then first='py -3.14'; mark=py-3.14
elif command -v python3 >/dev/null 2>&1; then first=python3; mark=python3
elif command -v python >/dev/null 2>&1; then first=python; mark=python
else first=; mark=none
fi
mark="$dir/../cache/run-guard.$mark"

# The mark is an empty directory and is never opened: only whether it exists is read, so it can name no program.
remember() {
  [ "$1" = "$first" ] || return 0
  [ -f "$dir/run-guard.py" ] || return 0
  [ ! -e "$mark" ] || return 0
  [ -d "$dir/../cache" ] || mkdir "$dir/../cache" 2>/dev/null || return 0
  mkdir "$mark" 2>/dev/null || return 0
}

if [ -n "$first" ] && [ -d "$mark" ]; then
  # A remembered candidate runs as a child, through `run-guard.py`, and is believed only on a status it alone leaves.
  status=0
  case "$first" in
    'py -3.14') py -3.14 -S -P "$dir/run-guard.py" "$@" || status=$? ;;
    python3) python3 -S -P "$dir/run-guard.py" "$@" || status=$? ;;
    python) python -S -P "$dir/run-guard.py" "$@" || status=$? ;;
  esac
  case "$status" in
    91) trap - EXIT; exit 0 ;;
    92) trap - EXIT; exit 2 ;;
    93) trap - EXIT; exit 2 ;;
  esac
  # `rmdir` removes an empty directory and nothing else, so a mark something was put inside keeps refusing.
  rmdir "$mark" 2>/dev/null || :
  if [ -d "$mark" ]; then
    next="The mark could not be removed, so every call is refused until it is"
  else
    next="The mark is forgotten, so the next call probes again"
  fi
  echo "run-guard.sh: a mark for $first was found and $first has not proved it ran $guards on this call (status $status); refusing the call rather than running it unguarded. $next: $mark" >&2
  exit 2
fi

# The guard runs as a child, not by `exec`, so its status passes through here: a crash outside a guard's own `try`
# leaves with 1, not the 2 that blocks, and only a guard's 0 is an admission. Several guards share one event, which
# only `run-guard.py` can hand to each of them, so there the admission is its 91.
judge() {
  status=0
  admission=0
  if [ "$count" -eq 1 ]; then
    "$@" "$dir/$guards" || status=$?
  else
    admission=91
    "$@" "$dir/run-guard.py" $guards || status=$?
  fi
  trap - EXIT
  [ "$status" -eq "$admission" ] || exit 2
  exit 0
}

# Each candidate is run before it is chosen, since a name on PATH is not a working interpreter, and one `judge` runs
# the guard: a `||` chain would judge a refused event twice. `py` comes first because Windows' `python3` is the Store
# alias. `py -3` takes a host with no 3.14 but another at or above the floor; it is never remembered, nor is `python`
# after `python3`.
probe='import sys; sys.exit(sys.version_info < (3, 12))'

if command -v py >/dev/null 2>&1 && py -3.14 -S -P -c "$probe" >/dev/null 2>&1; then
  remember 'py -3.14'
  judge py -3.14 -S -P
fi
if command -v py >/dev/null 2>&1 && py -3 -S -P -c "$probe" >/dev/null 2>&1; then
  judge py -3 -S -P
fi
if command -v python3 >/dev/null 2>&1 && python3 -S -P -c "$probe" >/dev/null 2>&1; then
  remember python3
  judge python3 -S -P
fi
if command -v python >/dev/null 2>&1 && python -S -P -c "$probe" >/dev/null 2>&1; then
  remember python
  judge python -S -P
fi
echo "run-guard.sh: no Python 3.12 or newer found as py -3.14, py -3, python3 or python; refusing the call rather than running it unguarded" >&2
exit 2
