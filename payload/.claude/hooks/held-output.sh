# Sourced by hint-bound.sh and index-hook.sh, never run: the file each holds its hook's output in until the hook's
# exit is known, made and read back without starting a program where the shell can do it. Why it is a file, and what
# each start costs under Git Bash: docs/harness-boundaries.md (*Index hint hooks and hook wiring*).

# `hold_output <name>` sets `out` to a new empty file. Git Bash's `/tmp` is the user's own temp directory, so there
# the file is made under noclobber, which refuses a name that exists, and no `mktemp` starts; never under TMPDIR,
# which may name a shared one. Noclobber lets a name through that is no regular file, so what was made is used only as
# this user's own regular file and no link. Every other host, Cygwin among them, shares its temp directory and keeps
# `mktemp`. A newer Git for Windows' bash is built for Cygwin and says so, and `MSYSTEM` is what tells it from Cygwin's.
hold_output() {
  local held pid shell="$OSTYPE"
  # A wrapper killed at its hook's limit runs no trap and leaves its file, so under Git Bash this is set to the files of
  # processes that have ended, for the wrapper's closing `rm`: found with the shell's own `kill -0`, at most 50 a run.
  left_over=()
  [ "$shell${MSYSTEM:+ msys}" != "cygwin msys" ] || shell=msys
  case "$shell" in
    msys)
      for held in "/tmp/$1."*; do
        [ "${#left_over[@]}" -lt 50 ] || break
        pid="${held#"/tmp/$1."}"
        pid="${pid%.*}"
        case "$pid" in '' | *[!0-9]*) continue ;; esac
        [ -f "$held" ] && [ -O "$held" ] && [ ! -L "$held" ] || continue
        kill -0 "$pid" 2> /dev/null || left_over+=("$held")
      done
      out="/tmp/$1.$$.$RANDOM"
      set -C
      { [ ! -e "$out" ] && [ ! -L "$out" ] && : > "$out" && [ -f "$out" ] && [ -O "$out" ] && [ ! -L "$out" ]; } \
        2> /dev/null || out="$(mktemp)"
      set +C
      ;;
    *) out="$(mktemp)" ;;
  esac
}

# `show_held` prints what `out` holds, read by the shell itself to the end of the file, since nothing in it is a NUL.
show_held() {
  local held
  IFS= read -r -d '' held < "$out" || :
  printf '%s' "$held"
}

# `held_status` sets `rc` to the status a failed hook's run wrote as the held file's last line, or to `unknown` where
# that line is no status, the run having failed to write it.
held_status() {
  local held
  IFS= read -r -d '' held < "$out" || :
  rc="${held##*$'\n'}"
  case "$rc" in
    '' | *[!0-9]*) rc=unknown ;;
  esac
}
