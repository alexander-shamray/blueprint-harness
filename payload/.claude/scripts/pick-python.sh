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
