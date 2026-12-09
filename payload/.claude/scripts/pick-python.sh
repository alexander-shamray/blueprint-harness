# Sourced by every shell launcher that starts Python, never run: `pick_python [module]` sets `python` to the first of
# `py -3.12`, `py -3`, `python3` and `python` that starts, is 3.12 or newer and imports any module named, or empties
# it and returns 1. The caller runs `$python` unquoted, since `py -3.12` is a command and its argument. run-guard.sh
# holds the same rule unrolled for its marks. Why: docs/harness-boundaries.md (*The guard launcher*).
pick_python() {
  for python in 'py -3.12' 'py -3' python3 python; do
    # A name on PATH is not a working interpreter: Windows' `python3` is the Store alias, and `py -3.12` fails where
    # the launcher holds no 3.12. `-I` keeps the probe off the checkout and the user site; a module probe takes `-P`
    # instead, since a package installed with `--user` lives in the user site. Stdin is closed: a hook's input is
    # the run's, not the probe's.
    command -v "${python%% *}" >/dev/null 2>&1 || continue
    if [ -n "${1:-}" ]; then
      $python -P -c "import sys, $1; sys.exit(sys.version_info < (3, 12))" </dev/null >/dev/null 2>&1 && return 0
    else
      $python -I -c 'import sys; sys.exit(sys.version_info < (3, 12))' </dev/null >/dev/null 2>&1 && return 0
    fi
  done
  python=
  return 1
}

# `run_hook <hook>` runs `.claude/hooks/<hook>` under the first candidate in the same order whose run proves it started
# on the floor, with no probe started first: 91 is the hook's 0, and 92 its failure, whose status ends the output. A
# status that shows the hook was never reached tries the next, none being 127 with `python` empty; any other, a signal's
# among them, is returned as it is, since the hook may have run and is not run twice. The index wrappers take it.
run_hook() {
  local status=127
  # Each run is waited on in the background, the same one fork, so a TERM to this shell, a bound's, reaches the run
  # at once rather than once it exits, and ends the shell too; stdin is named, as a background run gets /dev/null.
  trap 'kill -TERM "$!" 2>/dev/null; exit 143' TERM
  for python in 'py -3.12' 'py -3' python3 python; do
    command -v "${python%% *}" >/dev/null 2>&1 || continue
    $python -P -c "$hook_run" "$1" <&0 &
    wait "$!"
    status=$?
    # 1 is the floor's, 2 a refused `-P`, 49 the Store alias's, 100 to 119 the `py` launcher's and 126 and 127 the
    # shell's; 0 is no run of the program at all.
    case "$status" in
      0 | 1 | 2 | 49 | 1[01][0-9] | 126 | 127) status=127 ;;
      *) break ;;
    esac
  done
  trap - TERM
  case "$status" in
    91) return 0 ;;
    127) python= ;;
  esac
  return "$status"
}

# What `run_hook` starts. Below 3.11 `-P` is refused with 2 and below 3.12 this leaves 1, so neither proves a start;
# the hook's status is read by Python's own exit rules.
hook_run='import os, runpy, sys
if sys.version_info < (3, 12):
    sys.exit(1)
hook = sys.argv.pop(1)
try:
    runpy.run_path(os.environ["CLAUDE_PROJECT_DIR"] + "/.claude/hooks/" + hook, run_name="__main__")
    status = 0
except SystemExit as stop:
    status = stop.code
    if status is not None and not isinstance(status, int):
        print(status, file=sys.stderr)
        status = 1
except BaseException:
    sys.excepthook(*sys.exc_info())
    status = 1
status = (status or 0) % 256
try:
    sys.stdout.write("\n%d" % status if status else "")
    sys.stdout.flush()
except BaseException:
    os._exit(92)
sys.exit(92 if status else 91)'
