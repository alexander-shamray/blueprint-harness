# Sourced by the helpers that read GitHub or origin, never run: the bound on every `gh` read they make, and the tries a
# read the network dropped gets. A stalled request held pr-locality.sh, and each step chained behind it, with nothing
# printed. Past the bound a read fails with timeout's 124 and a line naming the call, as loudly as any other `gh`
# failure does under `set -e`. Why is docs/harness-boundaries.md's (*Pull request reads and the locality verdict*).
GH_READ_BOUND_SECONDS="${GH_READ_BOUND_SECONDS:-60}"

# GitHub's hourly limit, read off the headers of the answers got anyway (docs/harness-boundaries.md, *GitHub's hourly
# limit*). gh_limit.py is Python's half, over the same log: a number here is one of its own.
LIMIT_CODE=75
LIMIT_SLOW=80
LIMIT_DIR="${GH_LIMIT_DIR:-}"
# A CI job's token has a limit of its own, which says nothing of this machine's.
[ -n "$LIMIT_DIR" ] || [ "${GITHUB_ACTIONS:-}" = true ] || [ -z "${HOME:-}" ] || LIMIT_DIR="$HOME/.claude/gh-limit"
# Holds the reset of a limit that refused a call of this process or of its substitutions, which share its number. Beside
# the log, where nobody else writes, and in the temporary directory only where a CI job keeps no log.
LIMIT_MARK="${LIMIT_DIR:-${TMPDIR:-/tmp}}/gh-limit.$$"

limit_clear() { [ ! -e "$LIMIT_MARK" ] || rm -f -- "${LIMIT_MARK:?}"; }

# `limit_ends <status>`: the last of a helper's EXIT trap. A failure the limit caused exits LIMIT_CODE, whatever the
# helper gives a failed read, so nobody takes it for a red check, a bad token or a lost network.
limit_ends() {
  [ -e "$LIMIT_MARK" ] || exit "$1"
  limit_clear
  [ "$1" -eq 0 ] || exit "$LIMIT_CODE"
  exit 0
}
# Once, since a library sourced after a helper set its own trap may source this file again.
if [ -z "${LIMIT_TRAPPED:-}" ]; then
  LIMIT_TRAPPED=1
  limit_clear
  trap 'limit_ends "$?"' EXIT
fi

# The clock is bash 5's own where it has one: on Windows a process costs more than all else a note does.
limit_clock() { date -d "@$1" +%H:%M 2> /dev/null || date -r "$1" +%H:%M; }

# `limit_note <requests> <resource> <used> <limit> <reset>`: a line of the log. One that fails costs the call nothing.
limit_note() {
  local now hour old who="${0##*/}"
  [ -n "$LIMIT_DIR" ] || return 0
  now=${EPOCHSECONDS:-$(date +%s)}
  hour=$((now / 3600))
  if [ ! -e "$LIMIT_DIR/$hour.log" ]; then
    mkdir -p -- "$LIMIT_DIR" 2> /dev/null || return 0
    for old in "$LIMIT_DIR"/*.log; do
      old="${old##*/}"
      old="${old%.log}"
      case "$old" in *[!0-9]*|"") continue ;; esac
      [ "$old" -ge $((hour - 1)) ] || rm -f -- "${LIMIT_DIR:?}/${old:?}.log" 2> /dev/null || :
    done
  fi
  { printf '%s %s %s\n' "$now" "${who//[^A-Za-z0-9_.-]/_}" "$*" >> "$LIMIT_DIR/$hour.log"; } 2> /dev/null || :
}

# `limit_reading`: `<percent used> <reset>` of the fullest window that has not ended, or nothing. GitHub counts one
# resource in several windows at once and answers from any, so the newest line may be of one that is nearly empty.
limit_reading() {
  local now
  [ -n "$LIMIT_DIR" ] || return 0
  now=${EPOCHSECONDS:-$(date +%s)}
  { cat "$LIMIT_DIR/$((now / 3600 - 1)).log" "$LIMIT_DIR/$((now / 3600)).log" 2> /dev/null || :; } | awk -v now="$now" '
    NF == 7 && $6 > 0 && $7 > now && $7 <= now + 3900 {
      part = int(100 * $5 / $6)
      if (at == "" || part > most || part == most && $7 > at) { most = part; at = $7 }
    }
    END { if (at != "") printf "%d %d\n", most, at }'
}

# `limit_pace <seconds>`: a watch's pause between two reads, twice as long once most of the limit is used.
limit_pace() {
  local read
  read=$(limit_reading)
  case "$1" in
    *[!0-9]*) echo "$1" ;;
    *) if [ -n "$read" ] && [ "${read%% *}" -ge "$LIMIT_SLOW" ]; then echo $(($1 * 2)); else echo "$1"; fi ;;
  esac
}

# `limit_slept <seconds left>`: where the limit refused a read, sleep until its reset, and a moment more so that not
# every wait goes on at one second. 1 is no such refusal, and 2 a reset past what the caller has left.
limit_slept() {
  local till now pause spread="${GH_LIMIT_SPREAD:-60}"
  [ -e "$LIMIT_MARK" ] || return 1
  till=$(< "$LIMIT_MARK")
  # Arithmetic runs what a word that is no number holds.
  case "$till" in *[!0-9]*|"") limit_clear; return 1 ;; esac
  now=${EPOCHSECONDS:-$(date +%s)}
  pause=$((till > now ? till - now : 0))
  [ "$spread" -eq 0 ] || pause=$((pause + 5 + RANDOM % spread))
  [ "$pause" -le "$1" ] || return 2
  limit_clear
  echo "the wait sleeps $pause s, past the limit's reset, and goes on" >&2
  sleep "$pause"
}

# What gh prints under GH_DEBUG=api, parted: `N <requests> <resource> <used> <limit> <reset>` for each resource asked,
# `L <reset>` where the limit refused the call, 0 with no reset named, and `T <line>` of gh's own words. An answer's
# text is another's, so a header counts only in the head of an answer, and nothing inside a request is gh's word.
LIMIT_PARTED='
  function close_head() {
    if (!head) return
    head = 0
    spent = ""
    if (resource !~ /^[a-z_]+$/ || used !~ /^[0-9]+$/ || limit !~ /^[1-9][0-9]*$/ || reset !~ /^[0-9]+$/) return
    if (!(resource in count)) order[++kinds] = resource
    count[resource]++
    last[resource] = used " " limit " " reset
    if (left == "0") spent = reset
  }
  { sub(/\r$/, "") }
  head && $1 == "<" {
    name = tolower($2)
    if (name == "x-ratelimit-resource:") resource = $3
    if (name == "x-ratelimit-used:") used = $3
    if (name == "x-ratelimit-limit:") limit = $3
    if (name == "x-ratelimit-reset:") reset = $3
    if (name == "x-ratelimit-remaining:") left = $3
    next
  }
  { close_head() }
  /^\* Request at / { deep++; asked = 1; next }
  deep && /^\* Request took / { deep--; next }
  deep && asked && /^< HTTP\// { asked = 0; head = 1; status = $3; resource = used = limit = reset = left = "" }
  deep || /^[ \t]*$/ || /^\[.*git.*\]$/ { next }
  { text[++lines] = $0; if ($0 ~ /API rate limit (already )?exceeded/) refused = 1 }
  END {
    close_head()
    for (i = 1; i <= kinds; i++) print "N", count[order[i]], order[i], last[order[i]]
    if (rc != 0 && (refused || (status == 403 || status == 429) && spent != "")) print "L", (spent == "" ? 0 : spent)
    for (i = 1; i <= lines; i++) print "T " text[i]
  }'

# `hold_said`: sets the caller's `held` to a new empty file, for what a call says on stderr. Git Bash's `/tmp` is the
# user's own, so there the shell makes the file itself and no `mktemp` starts, two of which were near a quarter of a
# read's time on Windows; held-output.sh argues the checks. Every other host, Cygwin among them, keeps `mktemp`.
hold_said() {
  case "$OSTYPE${MSYSTEM:+ msys}" in
    msys* | "cygwin msys")
      held="/tmp/gh-read.$BASHPID.$RANDOM$RANDOM"
      set -C
      { [ ! -e "$held" ] && [ ! -L "$held" ] && : > "$held" && [ -f "$held" ] && [ -O "$held" ] &&
        [ ! -L "$held" ]; } 2> /dev/null || held=$(mktemp) || { set +C; return 1; }
      set +C ;;
    *) held=$(mktemp) ;;
  esac
}

# `counted_gh <seconds> <argument>...`: a bounded call of gh, its answers noted and its debug output left out. A call
# the limit refused prints the limit's own line alone and returns LIMIT_CODE.
counted_gh() {
  local seconds="$1" rc=0 held line till="" said="" read heard=""
  shift
  hold_said || return 1
  GH_DEBUG=api bounded_call "$seconds" gh "$@" 2> "$held" || rc=$?
  # A call that said nothing has nothing to part.
  [ ! -s "$held" ] || heard=$(awk -v rc="$rc" "$LIMIT_PARTED" "$held")
  # A heredoc, since a hook sources this file into macOS's `sh`, whose POSIX mode reads no process substitution.
  while IFS= read -r line; do
    case "$line" in
      "N "*) limit_note "${line#N }" ;;
      "L "*) till="${line#L }" ;;
      "T "*) said+="${line#T }"$'\n' ;;
    esac
  done << HEARD
$heard
HEARD
  rm -f -- "${held:?}"
  if [ -n "$till" ]; then
    if [ "$till" -eq 0 ]; then
      till=$((${EPOCHSECONDS:-$(date +%s)} + 600))
      read=$(limit_reading)
      [ -z "$read" ] || [ "${read%% *}" -lt 100 ] || till="${read#* }"
      limit_note 0 unknown 1 1 "$till"
    fi
    echo "$till" > "$LIMIT_MARK" || :
    said="limit until $(limit_clock "$till"): GitHub's hourly API limit is spent, and no new sign-in is needed"$'\n'
    rc=$LIMIT_CODE
  fi
  printf '%s' "$said" >&2
  return "$rc"
}

# `bounded <seconds> <command>...`: the command under the bound, 124 past it, as GNU `timeout` answers. macOS ships
# no `timeout`, so there, and for a shell function, which `timeout` cannot run, a watchdog sends TERM to the command
# alone, not its process group as `timeout` does; `gh`, one process, needs no more. GH_READ_TIMEOUT names the program,
# so a case can take the watchdog where `timeout` is installed. Each status is caught: a caller may hold `set -e` on.
bounded() {
  if [ "$2" = gh ]; then counted_gh "$1" "${@:3}"; else bounded_call "$@"; fi
}

bounded_call() {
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
  # Quiet, since bash 3.2 says so of a watchdog that ends before its trap is set.
  wait "$dog" 2> /dev/null && fired=1 || true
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
  hold_said || return 1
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
  hold_said || return 1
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
