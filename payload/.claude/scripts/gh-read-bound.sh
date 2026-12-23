# Sourced by the helpers that read GitHub or origin, never run: the bound on every `gh` read they make, and the tries a
# read the network dropped gets. A stalled request held pr-locality.sh, and each step chained behind it, with nothing
# printed. Past the bound a read fails with timeout's 124 and a line naming the call, as loudly as any other `gh`
# failure does under `set -e`. Why is docs/harness-boundaries.md's (*Pull request reads and the locality verdict*).
GH_READ_BOUND_SECONDS="${GH_READ_BOUND_SECONDS:-60}"

# `bounded <seconds> <command>...`: the command under the bound, 124 past it, as GNU `timeout` answers. macOS ships
# no `timeout`, so there, and for a shell function, which `timeout` cannot run, a watchdog sends TERM to the command
# alone, not its process group as `timeout` does; `gh`, one process, needs no more. GH_READ_TIMEOUT names the program,
# so a case can take the watchdog where `timeout` is installed. Each status is caught: a caller may hold `set -e` on.
bounded() {
  local seconds="$1" rc=0 pid dog fired=0
  shift
  if ! declare -F "$1" > /dev/null && command -v "${GH_READ_TIMEOUT:-timeout}" > /dev/null 2>&1; then
    "${GH_READ_TIMEOUT:-timeout}" "$seconds" "$@" || rc=$?
    return "$rc"
  fi
  # Stdin named, since a background command is otherwise handed /dev/null; the watchdog's streams are /dev/null, so
  # a substitution reading this call does not wait on its `sleep`. Stopped early, the watchdog exits 1; once it
  # fires it ignores the stop, so its 0 is what tells the bound from the command's own failure.
  "$@" <&0 &
  pid=$!
  ( sleep "$seconds" & nap=$!
    trap 'kill "$nap" 2> /dev/null; exit 1' TERM
    wait "$nap" && trap '' TERM && kill -TERM "$pid" 2> /dev/null ) < /dev/null > /dev/null 2>&1 &
  dog=$!
  wait "$pid" || rc=$?
  kill -TERM "$dog" 2> /dev/null || true
  wait "$dog" && fired=1 || true
  [ "$fired" -eq 0 ] || rc=124
  return "$rc"
}

# The seconds before each further try of a read the network dropped. A caller that holds its child to a shorter limit,
# or loops over its reads itself, sets it empty, for one try. A caller that goes on after a failed read names a file in
# GH_READ_DROPS, which gets each read the network dropped in place of the `network:` line, and prints that line itself.
GH_READ_PAUSES="${GH_READ_PAUSES-10 30 60 120}"

# What gh and git print where the connection or GitHub's own side failed. Anything else is an answer, a refused token or
# a missing pull request among them, and is never asked for again. dispatch_board.py's GITHUB_DROPPED is the same list.
DROPPED='HTTP 5[0-9][0-9]|status code: 5[0-9][0-9]|returned error: 5[0-9][0-9]|TLS handshake timeout|i/o timeout'
DROPPED="$DROPPED"'|[Cc]onnection (timed out|reset|refused|was reset|was aborted)|error connecting to|no such host'
DROPPED="$DROPPED"'|[Cc]ould not resolve host|[Ff]ailed to connect|[Nn]etwork is unreachable|unexpected EOF|early EOF|: EOF'
DROPPED="$DROPPED"'|connectex|wsarecv|wsasend|forcibly closed|server misbehaving|Client\.Timeout|Operation timed out'
DROPPED="$DROPPED"'|Recv failure|SSL_ERROR_SYSCALL|SSL connection timeout|hung up unexpectedly'

# `dropped <status> <stderr>`: whether a failed call never got its answer.
dropped() {
  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
  local LC_ALL=C
  [ "$1" -ne 0 ] && { [ "$1" -eq 124 ] || [[ "$2" =~ $DROPPED ]]; }
}

# `tried <name> <command>...`: the command, made again after each of GH_READ_PAUSES while the network drops it. Only the
# last try's output and status are the caller's, so a listing cut half-way is not printed twice. Past the last pause a
# line opening `network:` says that nothing was answered. A helper of /ship's step 6 prints one only where that is why it
# exits, since /ship waits on it rather than stopping (docs/commands/ship.md, *Step 6: the network*).
tried() {
  local name="$1" held said out rc pause IFS=$' \t\n'
  shift
  held=$(mktemp) || return 1
  for pause in $GH_READ_PAUSES last; do
    rc=0
    out=$("$@" 2> "$held"; rc=$?; printf x; exit "$rc") || rc=$?
    said=$(< "$held")
    dropped "$rc" "$said" && [ "$pause" != last ] || break
    printf '%s\n' "$said" "the network dropped $name; it is made again in $pause s" >&2
    sleep "$pause"
  done
  rm -f -- "$held"
  [ -z "$said" ] || printf '%s\n' "$said" >&2
  if dropped "$rc" "$said"; then
    if [ -n "${GH_READ_DROPS:-}" ]; then echo "$name" >> "$GH_READ_DROPS"
    else echo "network: $name got no answer" >&2; fi
  elif [ "$rc" -ne 0 ] && [ -n "${GH_READ_DROPS:-}" ]; then
    # A refusal is an answer, so what the network dropped before it is not why a caller ends here.
    : > "$GH_READ_DROPS"
  fi
  printf '%s' "${out%x}"
  return "$rc"
}

gh_once() {
  local rc=0
  bounded "$GH_READ_BOUND_SECONDS" gh "$@" || rc=$?
  [ "$rc" -ne 124 ] || echo "gh $1 $2 did not answer within $GH_READ_BOUND_SECONDS s" >&2
  return "$rc"
}

# `gh_read` and `git_read` are for reads alone. `gh_write` makes its call once and sets NETWORK_DROPPED: a write whose
# answer was lost may have been done, so its caller reads what came of it before any second.
gh_read() { tried "gh $1 $2" gh_once "$@"; }
git_read() { tried "git $1" git "$@"; }

NETWORK_DROPPED=0
gh_write() {
  local rc=0 held said
  NETWORK_DROPPED=0
  held=$(mktemp) || return 1
  gh_once "$@" 2> "$held" || rc=$?
  said=$(< "$held")
  rm -f -- "$held"
  [ -z "$said" ] || printf '%s\n' "$said" >&2
  if dropped "$rc" "$said"; then
    NETWORK_DROPPED=1
    echo "the network dropped gh $1 $2, so whether it was done is unknown" >&2
  fi
  return "$rc"
}
