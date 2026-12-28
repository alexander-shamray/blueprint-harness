#!/usr/bin/env bash
# Starts the target's merge-time `main-red-guard` workflow on a pull request's reviewed head and waits for its verdict
# (docs/commands/ship.md, *Step 6: the guard*). Usage: main-red-guard.sh <pr-number> <head-oid> [<guarded-oid>], the
# last the head the guard last passed on. Exits 0 on green or with no active such workflow on the default branch; 3 on
# red, naming the run; 4 where the head is not <oid>; 5 where it asks for a rebase; 2 when it cannot say, or on usage.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

usage() { echo "usage: main-red-guard.sh <pr-number> <head-oid> [<guarded-oid>]" >&2; exit 2; }
[ "$#" -eq 2 ] || [ "$#" -eq 3 ] || usage
pr=$1 oid=$2 since=${3:-}
[[ "$pr" =~ ^[1-9][0-9]*$ ]] || usage
[[ "$oid" =~ ^[0-9a-f]{40}$ ]] || usage
[ -z "$since" ] || [[ "$since" =~ ^[0-9a-f]{40}$ ]] || usage

WORKFLOW=main-red-guard.yml
# Seconds between reads, the passes a run is looked for at least, and how long finding it and its verdict may take: a
# guard calling a whole CI takes that CI's length, so it sits under the two hours `/ship`'s background wait allows.
INTERVAL=${MAIN_RED_GUARD_INTERVAL:-30}
FIND=${MAIN_RED_GUARD_FIND:-10}
LIMIT=${MAIN_RED_GUARD_LIMIT:-5400}
# How many failed reads in a row end either loop below with 2. One does not: the guard runs once per head, and the run
# goes on without the connection that dropped. A loop's next pass is its read's next try, so gh-read-bound.sh makes each
# once there; this file holds each read the network dropped since one last answered.
MISSES=5
GH_READ_DROPS=$(mktemp)
trap 'ended=$?; rm -f -- "$GH_READ_DROPS"; limit_ends "$ended"' EXIT

# `cannot_say <what>`: exits 2, naming the network where it is what ended the reads.
cannot_say() {
  echo "$1" >&2
  [ ! -s "$GH_READ_DROPS" ] || echo "network: main-red-guard.sh's reads got no answer" >&2
  exit 2
}

# A dispatched group lets a sync beside it merge first, in a target with no guard too, and before one, so what is guarded
# is a merge onto the `main` the sync left. It is a turn and no gate: one that cannot be read is said and stops nothing.
if [ -n "${HARNESS_DISPATCHED+set}" ]; then
  here=$(dirname "${BASH_SOURCE[0]}")
  # shellcheck source=/dev/null
  { . "$here/pick-python.sh" && pick_python && $python "$here/dispatch_board.py" merge-turn; } ||
    echo "merge turn: whether a sync goes first could not be read, so the guard goes on" >&2
fi

# `workflow_dispatch` starts only a workflow the default branch holds, so a target without one has no guard yet.
# A list as long as its limit may be cut, and a cut one would read as no guard, so it is refused.
LIST_LIMIT=1000
listed=$(gh_read workflow list --all --limit "$LIST_LIMIT" --json path,state --jq '.[] | .path + " " + .state' |
           tr -d '\r') || cannot_say "cannot list the workflows, so whether a guard runs is unknown"
[ "$(printf '%s\n' "$listed" | grep -c .)" -lt "$LIST_LIMIT" ] ||
  { echo "the workflow list reached its limit of $LIST_LIMIT and may be cut" >&2; exit 2; }
state=$(printf '%s\n' "$listed" | awk -v p=".github/workflows/$WORKFLOW" '$1 == p { print $2 }')
if [ -z "$state" ]; then
  echo "no $WORKFLOW on the default branch: nothing to guard"
  exit 0
fi
if [ "$state" != active ]; then
  echo "$WORKFLOW is $state: nothing to guard"
  exit 0
fi

head=$(gh_read pr view "$pr" --json headRefOid --jq .headRefOid | tr -d '\r') ||
  cannot_say "cannot read pull request #$pr"
[ "$head" = "$oid" ] || { echo "pull request #$pr's head is ${head:-unread}, not $oid" >&2; exit 4; }
# Dispatched on the default branch, whose workflow files run: a branch forked before the guard landed holds none, and
# one behind `main` holds an older CI than `main`'s push runs. The workflow checks out the merge ref itself.
ref=$(gh_read repo view --json defaultBranchRef --jq .defaultBranchRef.name | tr -d '\r') ||
  cannot_say "cannot read the default branch"
[ -n "$ref" ] || { echo "the default branch resolved to an empty name" >&2; exit 2; }

# A red whose reason the network dropped is no red either, and `cannot_say` ends on it; one whose reason GitHub's limit
# held back is read again.
stays_red() { [ -s "$GH_READ_DROPS" ] || [ -e "$LIMIT_MARK" ] || echo "$1, so it stays red" >&2; }

# A log on stdin without its escape sequences, a title's, a colour's and any other, and without every control character,
# C1's among them, but tabs and newlines, since a line of it is printed.
plain() {
  LC_ALL=C sed -E $'s#\033[]PX^_][^\007\033]*(\007|\033\\\\)?##g; s#(\033\\[|\302\233)[0-?]*[ -/]*[@-~]##g
    s#\033[ -/]*[0-~]?##g; s#\302[\200-\237]##g' | LC_ALL=C tr -d '\000-\010\013-\037\177'
}

# `asks_rebase <run>`: prints the error by which a red run's `decide` job refused a merge GitHub built on an older
# `main`, and fails for any other red. Every job that tests the change needs `decide`, so nothing but it and the
# `verdict` over it may have failed. The log, since a fine-grained token reads no annotation in a private repository;
# and an error line alone, since a step's own text is printed into the log too.
asks_rebase() {
  local job log allow=''
  job=$(gh_read run view "$1" --json jobs --jq '
          [.jobs[] | select(.conclusion != "success" and .conclusion != "skipped" and .name != "verdict")]
          | if length == 1 and .[0].name == "decide" and .[0].conclusion == "failure" then .[0].databaseId
            else empty end' | tr -d '\r') ||
    { stays_red "cannot read the jobs of run $1"; return 1; }
  [ -n "$job" ] || return 1
  # A newer gh refuses a log that holds escape sequences unless told to allow them; an older one has no such flag.
  [[ $(gh_read api --help 2> /dev/null) != *--allow-escape-sequences* ]] || allow=--allow-escape-sequences
  log=$(gh_read api "repos/{owner}/{repo}/actions/jobs/$job/logs" ${allow:+"$allow"} | plain) ||
    { stays_red "cannot read the log of job $job"; return 1; }
  printf '%s\n' "$log" | sed -nE 's/^[0-9TZ:.-]+ ##\[error\](.*rebase the branch onto main.*)$/\1/p' | grep .
}

# `runner_failed <run>`: prints the jobs that kept a red run from passing where the runner failed each before a step of
# its own, as one that could not download an action does, and fails for any other red. `verdict` is red over them.
runner_failed() {
  gh_read run view "$1" --json jobs --jq '
    [.jobs[] | select(.conclusion != "success" and .conclusion != "skipped" and .name != "verdict")]
    | if length > 0 and all(.[]; all(.steps[]?; if .name == "Set up job" then .conclusion != "success"
                                                else .conclusion != "success" and .conclusion != "failure"
                                                  or .name == "Complete job" end))
      then map(.name) | join(", ") else empty end' | tr -d '\r' | grep .
}

# `limit_waited`: whether GitHub's limit refused a read and its reset was slept to; one past LIMIT ends here.
limit_waited() {
  local slept=0
  limit_slept $((LIMIT - (SECONDS - start))) || slept=$?
  [ "$slept" -ne 2 ] || cannot_say "GitHub's limit resets past the $LIMIT s the guard is waited for"
  return "$slept"
}

# `missed <what>`: counts a loop's failed read, and answers 2 at the MISSES-th in a row. One the limit refused is none.
missed() {
  ! limit_waited || return 0
  misses=$((misses + 1))
  [ "$misses" -lt "$MISSES" ] || cannot_say "$1, $MISSES reads in a row"
}
answered() { misses=0; limit_clear; : > "$GH_READ_DROPS"; }

# `list_runs <way>`: the workflow's newest runs, `dispatched` by the event filter or `all` by the workflow's own
# endpoint without it, since GitHub's filtered listing can go minutes without a run its start already made. Each row's
# event is still held to a dispatch: a pull request's run takes its title from its author, who can copy a nonce.
list_runs() {
  if [ "$1" = dispatched ]; then
    GH_READ_PAUSES="" gh_read run list --workflow "$WORKFLOW" --event workflow_dispatch --limit 50 \
      --json databaseId,displayTitle
  else
    GH_READ_PAUSES="" gh_read api "repos/{owner}/{repo}/actions/workflows/$WORKFLOW/runs?per_page=100" \
      --jq '[.workflow_runs[] | select(.event == "workflow_dispatch")
            | {databaseId: .id, displayTitle: .display_title}]'
  fi
}

# `find_run <lost>`: sets `id` to the run named for the nonce, or fails once FIND passes named none and, where the
# start was answered and so made a run, LIMIT is over too. A pass is missed only where neither listing answered.
find_run() {
  local way runs read
  id="" pass=0
  answered
  while [ -z "$id" ]; do
    [ "$pass" -lt "$FIND" ] || { [ "$1" -eq 0 ] && [ $((SECONDS - start)) -lt "$LIMIT" ]; } || return 1
    pass=$((pass + 1))
    sleep "$(limit_pace "$INTERVAL")"
    read=0
    for way in dispatched all; do
      runs=$(list_runs "$way") || continue
      read=1
      id=$(printf '%s\n' "$runs" |
             jq -r --arg tail "($nonce)" 'map(select(.displayTitle | endswith($tail))) | .[0].databaseId // empty' |
             tr -d '\r') || { echo "cannot read the runs of $WORKFLOW" >&2; exit 2; }
      [ -z "$id" ] || break
    done
    if [ "$read" -eq 1 ]; then answered; else missed "cannot list the runs of $WORKFLOW"; fi
  done
}

# `start_run`: starts the guard and finds its run. The run's name carries the nonce, which tells it from the workflow's
# others, and which tells too whether a start whose answer the network dropped was made: only one no run came of is
# made again, and once.
start_run() {
  local lost=0 try args
  nonce="$(date +%s)-$$-$RANDOM"
  args=(workflow run "$WORKFLOW" --ref "$ref" -f pr="$pr" -f head="$oid" -f nonce="$nonce")
  [ -z "$since" ] || args+=(-f since="$since")
  for try in 1 2; do
    lost=0
    gh_write "${args[@]}" > /dev/null || lost=1
    [ "$lost" -eq "$NETWORK_DROPPED" ] || { echo "could not start $WORKFLOW on $ref" >&2; exit 2; }
    ! find_run "$lost" || return 0
    [ "$lost" -eq 1 ] || break
  done
  [ "$lost" -eq 0 ] || echo "$WORKFLOW's start" >> "$GH_READ_DROPS"
  cannot_say "no run of $WORKFLOW named for $nonce after $pass passes"
}

start=$SECONDS
start_run
reruns=0 misses=0 status=unread url="run $id"
while :; do
  if line=$(GH_READ_PAUSES="" gh_read run view "$id" --json status,conclusion,url \
              --jq '.status + "|" + .conclusion + "|" + .url' | tr -d '\r'); then
    answered
    status=${line%%|*} rest=${line#*|}
    conclusion=${rest%%|*} url=${rest#*|}
  else
    missed "cannot read run $id of $WORKFLOW"
  fi
  if [ "$status" = completed ]; then
    [ "$conclusion" != success ] || { echo "main-red-guard passed on $oid: $url"; exit 0; }
    if [ "$conclusion" = failure ] && asked=$(asks_rebase "$id"); then
      echo "main-red-guard asks for $oid to be rebased onto $ref: $url"
      printf '%s\n' "$asked"
      exit 5
    fi
    # A refused read empties the file, so what `asks_rebase` lost is held here and put back after `runner_failed`.
    unread=$(< "$GH_READ_DROPS")
    if jobs=$(runner_failed "$id"); then
      # Neither run judged the change, so this is no 3: `/ship` hands back on the line, and nobody is asked.
      if [ "$reruns" -eq 1 ]; then
        echo "runner: main-red-guard's $jobs ended before a step of its own in both runs on $oid: $url" >&2
        exit 6
      fi
      reruns=1
      echo "the runner failed and not the change: $jobs ended before a step of its own, so the guard is started" \
        "once more: $url"
      start_run
      # `start` stands, so both runs share the one limit.
      misses=0 status=unread url="run $id"
      continue
    fi
    ! limit_waited || continue
    [ -z "$unread" ] || printf '%s\n' "$unread" >> "$GH_READ_DROPS"
    # Unread, it could be a red, a runner's failure or a rebase owed, so it is called none of them.
    [ ! -s "$GH_READ_DROPS" ] || cannot_say "main-red-guard is ${conclusion:-unknown} on $oid and why cannot be read: $url"
    echo "main-red-guard is ${conclusion:-unknown} on $oid: $url"
    exit 3
  fi
  [ $((SECONDS - start)) -lt "$LIMIT" ] || cannot_say "main-red-guard still $status after $LIMIT s: $url"
  sleep "$(limit_pace "$INTERVAL")"
done
