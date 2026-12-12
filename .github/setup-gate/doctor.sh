#!/usr/bin/env bash
# Starts doctor.py on macOS or Linux, installing Python 3.12 first where
# there is none: README.md beside it, *The doctor*. From the clone's root:
#   bash .github/setup-gate/doctor.sh check
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Run, not only found: a version manager leaves a name behind that starts nothing.
if ! python3.12 --version >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    line="brew install python@3.12"
  elif command -v apt-get >/dev/null 2>&1; then
    line="sudo apt-get update && sudo apt-get install -y python3.12"
  else
    echo "doctor: no python3.12, and neither Homebrew nor apt to install it with: https://www.python.org/downloads/" >&2
    echo "doctor: on Windows, start it with doctor.ps1" >&2
    exit 2
  fi
  answer=n
  case " $* " in
    *" --yes "*) answer=y ;;
    *) printf 'The doctor needs Python 3.12. Run `%s`? [y/N] ' "$line" >&2; read -r answer || answer=n ;;
  esac
  case "$answer" in
    y|Y|yes) ;;
    *) echo "doctor: nothing was installed" >&2; exit 2 ;;
  esac
  # Its output goes to stderr: stdout is the doctor's, JSON included.
  bash -c "$line" >&2 || { echo "doctor: \`$line\` failed: https://www.python.org/downloads/" >&2; exit 2; }
  hash -r
  python3.12 --version >/dev/null 2>&1 ||
    { echo "doctor: python3.12 still does not run; open a new terminal and run this again" >&2; exit 2; }
fi
exec python3.12 "$here/doctor.py" "$@"
