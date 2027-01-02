"""The night's run of /dispatch under artifacts/dispatch/<run>/: every group and sync, from start to report.

Spec sections 6.2 to 6.4, 8 and 9. dispatch_board.py's command line reaches every subcommand here, so one grant
covers both halves; the task list's half is imported from it. Only the dispatcher writes state.json.
"""

import argparse
import collections
import contextlib
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zoneinfo
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dispatch_board import (
    BATCH_HELD,
    BRANCH_NAME,
    CHILD_TIMEOUT,
    Claim,
    DATE,
    DEPENDS,
    DISPATCHED,
    EVERYWHERE,
    ISSUE_REF,
    MODEL,
    MODELS,
    FOREIGN_REF,
    MODES,
    NOT_OWNERS,
    OWNER,
    PR_BODY,
    READ_RETRIES,
    ROW_GROUP,
    SENT_BACK,
    YIELD_DUE,
    GitHubDown,
    Group,
    HOLDING_LABELS,
    LABELS,
    OpenIssues,
    OWNERS_LABEL,
    Part,
    TASK,
    Weights,
    Refusal,
    _blocker,
    _bodies,
    _child,
    _every_text,
    CONFLICTS,
    _failed,
    _held,
    _kept,
    _line,
    _number,
    _one_line,
    _own_issues,
    _own_slug,
    _read,
    _read_or_refuse,
    _row,
    _unmarked,
    _without_owner,
    _write,
    clashes,
    extract_paths,
    fresh_groups,
    git,
    runnable,
    unshared,
    git_bash,
    group_claim,
    groups,
    held_back,
    helper,
    lift_settled,
    main_checkout,
    model_problem,
    mode_of,
    one_line,
    open_issues,
    parse_tasks,
    path_which,
    pick,
    pr_merged,
    _read_github,
    ready_groups,
    recurring,
    released,
    row_branch,
    DOCS_BRANCH,
    OWED,
    PATHS_UNKNOWN,
    run_bounded,
    scope_lists,
    settled_lines,
    strangers,
    task_list,
    ticked_items,
    to_place,
    touch_set,
    unplaced,
    _normalise,
    branch_paths,
    issue_body,
    issue_paths,
    is_batch,
    part_text)
import awake
import gh_limit
import hang_watch
import private_names
import task_load
from issue_decisions import PART_LIMIT, entries, holds
from sync_pr import HARNESS_REPO, MAIN, SETTINGS, SYNC_HEAD

try:
    import msvcrt
except ImportError:
    msvcrt = None
    import fcntl

RUN_NAME = re.compile(r"\d{8}-\d{6}")
# What `start` stores in state.json and a resume reads from there alone.
RUN_FLAGS = ("berserk", "conducted")
LANG = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?")
# The four counts of a `claude -p` envelope, as its `usage` names them and as `modelUsage` names them per model.
TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
MODEL_KEYS = ("inputTokens", "cacheCreationInputTokens", "cacheReadInputTokens", "outputTokens")
OUTCOMES = ("merged", "handed-back", "stopped")
REVIEW_ENDS = ("clean", "comments-rule", "plan", "ceiling")
ROUND_KEYS = ("kind", "raised", "fixed", "refused")
ROUND_KINDS = ("full", "recheck")
RESULT_KEYS = (
    "group",
    "issues",
    "outcome",
    "pr",
    "title",
    "merge_oid",
    "rounds",
    "review_end",
    "filed",
    "reason",
    "workspace",
    "decisions")
RESULT_CAP = 1 << 20
# A `filed` entry of another repository's, as gh-issue-sibling.sh prints it: its name and the issue's number.
SIBLING_ISSUE = re.compile(r"[A-Za-z0-9][\w.-]*#[1-9][0-9]{0,6}", re.ASCII)
OID = re.compile(r"[0-9a-f]{40}")
SESSION_ID = re.compile(r"[A-Za-z0-9-]{1,80}")
# A group holds an executor slot while it runs or waits to run again; a week's limit ends the night until it resets,
# and an account the API refused ends it until `resume`, the owner's word that the account is fixed, lifts it.
ACTIVE = ("running", "relaunch", "window", "week", "account")
# The statuses whose executor may still file tonight: `week` and `account` end the night at the next wake.
FILING = ("running", "relaunch", "window")
# A `run` that started no executor: no slot is held, and the group goes back rather than being launched again.
PRE_LAUNCH = "crashed-before-launch"
# Each ends in `tasks back`, its worktree left for the owner, and the report's Needs a human.
HANDED = ("handed-back", "stopped", "crash-hand-back", PRE_LAUNCH)
# An executor that gave its seat up because another group holds a path it needs: its rows go back with nothing asked of
# anyone, and `wake` launches it again on its own branch (docs/commands/dispatch.md, *When a held group yields*).
YIELDED = "yielded"
# How many times in a row a group may do so: past it something other than a claim keeps it, and the owner looks.
YIELDS_IN_A_ROW = 3
# The flag a launch refused by a GitHub outage leaves on its moved group, and the words it says that in.
GITHUB_WAIT = "github_down"
WAITING_ON_GITHUB = "waiting on GitHub"
# The mark `stop-group` leaves for a group a conductor or the owner stopped mid-run: its dead executor reads as stopped,
# not as a crash, and no relaunch, window wait or resume takes it again; only a fresh launch of the group clears it.
STOPPED_MARK = ".stopped"
# The group's files under the run beside state.json, the stop mark among them, which a fresh launch clears.
LAUNCH_FILES = (".refused.json", ".json", ".session.json", ".pid", task_load.SUFFIX, STOPPED_MARK)
WINDOW = timedelta(hours=5, minutes=10)
# A limit is read from fields the CLI writes, never from text the executor writes: a limit with a reset is a window
# or a week, which the crash cap never counts, so a forged one would relaunch a session all night.
RATE_LIMIT_KIND = re.compile(r"rate_limit(?:_error|_exceeded)?", re.IGNORECASE)
ISO_STAMP = r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# A time counts as the reset only right after a reset phrase; any other date in the text is about something else.
RESET_PATTERN = re.compile(
    rf"\breset(?:s)?\s+(?:at\s+|on\s+)?(?:(?P<iso>{ISO_STAMP})"
    rf"|(?:(?P<month>{'|'.join(MONTHS)})[a-z]*\.?\s+(?P<day>\d{{1,2}})(?:\s*,\s*|\s+)(?:at\s+)?)?"
    r"(?P<hour>\d{1,2})(?![\d-])(?::(?P<minute>\d{2}))?"
    r"\s*(?P<half>[ap]\.?m\b\.?)?(?:\s*\((?P<zone>[A-Za-z_]+(?:/[A-Za-z_+-]+)+)\))?)",
    re.IGNORECASE)
RESET_KEYS = ("resetsAt", "resets_at", "resetAt", "reset_at")
# What the API answers an account it will not serve at all, no credit or no valid key: every launch meets it too.
ACCOUNT_STATUSES = (400, 401)
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183
# The executor's command, resolved from PATH when None; a suite points it at a fake, never through the environment.
CLAUDE_COMMAND = None
# Windows runs a bare executable name from the current directory before PATH unless this is set.
NO_CWD_SEARCH = "NoDefaultCurrentDirectoryInExePath"
# The group's issues, which the closure gate holds a description to before an executor publishes it.
DISPATCH_ISSUES = "HARNESS_DISPATCH_ISSUES"
# What `.claude/hooks/result-owed.sh` reads: the result the executor owes, and the session that owes it, since a
# `claude` the executor starts inherits its environment.
RESULT_ENV = "HARNESS_RESULT"
SESSION_ENV = "HARNESS_EXECUTOR_SESSION"
# The processors an executor's tools may take, which `shard-harness-suite.py` reads, and the variables other tools
# read the same number from (docs/commands/dispatch.md, *A share of the processors*).
SHARE_ENV = "HARNESS_PROCESSORS"
SHARE_TOOLS = ("DOTNET_PROCESSOR_COUNT", "VITEST_MAX_WORKERS")
# The least share: one worker would run a suite in series.
SHARE_LEAST = 2
# The state.json of the /conduct run a night belongs to, whose `pairs` are the seats of every night on the machine.
SEATS_ENV = "HARNESS_SEATS_FILE"
# The root of the executors' temp directories, the system's when None; a suite points it at its own directory.
TEMP_ROOT = None
# How often a temp directory still in use is tried again, and the seconds between.
TEMP_TRIES, TEMP_PAUSE = 4, 0.5
# What a directory being removed is renamed to, so one that could not go whole is still known by its name.
REMOVING = ".removing"
# The directories the harness makes, or made in an earlier version, in the temp directory, each as `mkdtemp` finishes a
# name. One another program could make too, as `fixture-`, `checkout-` or a bare `tmp`, is left out and never counted.
LEFT_NAME = re.compile(r"(?:dispatch-[\w.-]+-\d{8}-\d{6}-[\w-]+|harness-shards|game-day(?:-test)?|"
                       r"guard-(?:root|outside|decoy)|(?:batch|issue|label|owned|suppress)-stub|ghstub|"
                       r"cbx(?:-[a-z0-9]+)+|destructive-(?:crlf|rescue|root)|hook-shells|ignorescope|pick-python|"
                       r"rescue-index|rootignore|launcher-(?:apos|mark|sourced|usersite)|conduct[ -]watch|"
                       r"locality-(?:map|gate)|mutationrun|prlist-(?:repo|rebase|noop))"
                       r"-[a-z0-9_]{8}"
                       rf"(?:{re.escape(REMOVING)})*")
# How many days nothing in one changed before it counts as left: past any night, whose folder its executors write to.
LEFT_DAYS = 7
# How /ship opens the line of a sync's hand-back, in its result's `decisions`, that names what holds it. A line there and
# no key of its own: the sync bringing a new key runs under its head's `ship.md` and is judged by the dispatcher before
# it, which relaunches a result with an unknown key, and the fresh round could merge what the first refused.
RETAKEN = "taken again once closed:"
REPLACED = "held until superseded:"
HOLDING_ISSUE = re.compile(r"(?:[A-Za-z0-9-]+/[A-Za-z0-9._-]+)?#[1-9][0-9]*")
# The most a night takes handed-back syncs again, all of them together.
SYNC_RETAKES = 2
# How /ship writes, in `decisions` for the same reason, that it landed a part of an issue whose rest needs no human; an
# issue left out over an obstacle has `#<n> left open: <why>` there instead.
PART_LANDED = re.compile(r"#([1-9][0-9]*) part landed: (\S.*?); left: (\S.*)")
# The most merges of one night that may leave one issue open before its rest waits on the owner, however much each
# landed; below it, a part that leaves no less to do than there was before it holds the rest all the same.
PARTS_A_NIGHT = 6
# How much of each half of such a line is shown, where another decision gets 200 characters: it is what is left to do.
PART_SHOWN = 600
# How /ship writes there that its session yields: whom `held` named, and the paths it asked for.
_HOLDER = r"(?:[A-Z]\d+|#[1-9]\d*)"
WAITS_FOR = re.compile(rf"waits for ({_HOLDER}(?:, {_HOLDER})*): (\S.*)")
# How /ship opens the `reason` of a hand-back it made because GitHub's reads went unanswered for its whole wait: nobody
# is asked anything, so the group goes on as one that yielded does, waiting on the network and not on a group.
NETWORK = "network:"
# How it opens one it made because its pull request's checks stayed red for the runner past their reruns. The group goes
# on as well, once a launch can find something new: its head has no rerun left (docs/commands/dispatch.md, *A session
# the runner ended*). It waits this long first, a choice and not a measurement.
RUNNER = "runner:"
RUNNER_WAIT = timedelta(minutes=30)
# How `pr-checks.sh` ends such a line where the cause has an issue of its own, which the group waits on too.
RUNNER_CAUSE = re.compile(r"; its cause is #([1-9]\d*)\b")
# How it opens one an open `main is red` issue alone made: `main-red-open.sh`'s own lines, which name each issue the
# group waits on, however long that takes (docs/commands/dispatch.md, *A session a red main held*).
RED_MAIN = re.compile(r"main is red: #([1-9]\d*) \S")
# How it opens the `reason` of a stop that its checks wait alone made, and how it names in `decisions` the head its last
# round reviewed: with both, a later launch lands the pull request once every check on that head has passed
# (docs/commands/dispatch.md, *A stop for a check alone*).
CHECKS = "checks:"
REVIEWED = re.compile(r"reviewed ([0-9a-f]{40})")
# The word by which an answer sends a group back to a check its own change broke (docs/commands/dispatch.md, *An
# answered stop goes on red*), and what in the same sentence makes it say no such thing.
REPAIR = re.compile(r"\brepair(?:s|ed)?\b", re.IGNORECASE)
NEGATED = re.compile(
    r"\b(?:no|not|never|nobody|nothing|neither|nor|without|cannot|cant|dont)\b|n['\u2019]t\b",
    re.IGNORECASE)
# A line of `pr-checks.sh --whose` naming a workflow file a red run came from.
WORKFLOW = re.compile(r"workflow: (\.github/workflows/[A-Za-z0-9._-]+\.ya?ml)")
# What of two reasons may differ while they say the same: a commit, a run's or a job's number, a time.
VARIES = re.compile(r"\b[0-9a-f]{7,40}\b|(?<![#\d])\b\d{5,}\b|\b\d+:\d\d(?::\d\d)?\b")
# How a hold on a group that came back for a reason it was answered for opens; the conductor's `wake` tells it once.
LOOPS = "loops: "
# What no session lands so, at any depth: the harness, CI, what a session loads, and a guard or ruleset by name; and at
# the root alone CI's runner and the run viewer.
GUARDED = re.compile(
    r"(?:^|/)(?:\.claude/|\.harness/|harness_sync/|\.github/|CLAUDE[^/]*\.md$|\.claude\.json$|"
    r"\.mcp\.json$|managed-settings[^/]*\.json$)|^(?:tools/ci-runner|viewer)/|guard|ruleset",
    re.IGNORECASE)
# One such path and how many: the next session's prompt carries them, so nothing in them may read as words, as a clause
# only the dispatcher writes would.
WAITED_PATH = re.compile(r"[\w.@+\[\]-][\w./@+\[\]-]{0,199}")
WAITED_PATHS = 50
# How /ship names, in `decisions`, each pull request a group merged where it merged more than one, as a follow-up its
# task cell asks for from a new branch: `pr` and `merge_oid` are one of them, and `verify` reads every one. A line and
# not a key, for the reason a part is one.
MERGED_FROM = re.compile(r"merged #([1-9][0-9]*) from (\S+)")
# An issue a pull request's body names: `#<n>` on its own, not another repository's `owner/repo#<n>`.
BODY_ISSUE = re.compile(r"(?<![\w./-])#([1-9][0-9]*)(?![0-9])")
# What a retake keeps of the launch before it, so the report's *Usage* row is the group's whole cost.
SPENT_KEYS = ("usage", "usage_sources", "usage_models", "cost_usd", "usage_uncounted")
PROJECTS = Path.home() / ".claude" / "projects"
# The owner's settings for a headless session, from the home directory and never a checkout, so no branch supplies
# them: a plugin drawn only for the person at the terminal is turned off there and named in no target.
HEADLESS_SETTINGS = Path.home() / ".claude" / "headless-settings.json"
SLEEP = time.sleep


def headless_settings():
    """The `--settings` a `claude -p` this harness starts takes: the owner's headless file, or nothing without one."""
    return ["--settings", str(HEADLESS_SETTINGS)] if HEADLESS_SETTINGS.is_file() else []


def reused(state, gid, keys=None):
    """Why this run's `gid` takes no other rows, or None: a group it finished keeps its record, whose merge, usage
    and filed issues the morning report reads, and a group it sent back is never given an issue it did not hold."""
    old = state.get("groups", {}).get(gid)
    if not isinstance(old, dict):
        return None
    if old.get("status") in ("done", "closed"):
        return f"{gid} ended {old['status']} in this run, and its record is the morning report's; use another letter"
    if old.get("status") == "returned" and keys is not None and set(keys) - set(map(str, old.get("keys") or [])):
        return f"{gid} was sent back in this run with other issues; use another letter for these"
    return None


# state.json has more than one writer at once: a night's own loop, and the board commands it starts, `tasks`,
# `launch`, `result` and `verify` among them. Each load-modify-save holds this file's lock, so no writer's update lands on a copy read before
# another's and erases it. A holder may read GitHub several times in one step, `launch` the most, each read made again
# after a drop, so the wait is bounded past all of them. The system frees a dead holder's lock, so only a slow one is
# waited for.
STATE_LOCK = "state.lock"
STEP_READS = 10
STATE_LOCK_SECONDS = STEP_READS * ((len(READ_RETRIES) + 1) * CHILD_TIMEOUT + sum(READ_RETRIES))
STATE_LOCK_PAUSE = 0.05
_STATE_HELD = {}


def _try_lock(fd):
    if msvcrt is not None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fd):
    if msvcrt is not None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def state_lock(directory):
    """Hold the run's state.json for one load-modify-save, against every other process that writes it.

    Reentrant within a process, so a locked step may call another. A run directory not made yet holds no state to
    lose, and `load_state` gives the refusal a missing run deserves. The operating system drops the lock with the
    process, so a writer that dies holding it leaves nothing for the next to clear."""
    key = os.path.normcase(os.path.abspath(directory))
    if key in _STATE_HELD:
        _STATE_HELD[key] += 1
        try:
            yield
        finally:
            _STATE_HELD[key] -= 1
        return
    if not os.path.isdir(directory):
        yield
        return
    path = Path(directory) / STATE_LOCK
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except OSError as error:
        raise Refusal(f"could not open {path}: {error}") from None
    try:
        deadline = time.monotonic() + STATE_LOCK_SECONDS
        while True:
            try:
                _try_lock(fd)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise Refusal(f"{path} was held by another writer of state.json for {STATE_LOCK_SECONDS} s; "
                                  "nothing was written") from None
                time.sleep(STATE_LOCK_PAUSE)
        _STATE_HELD[key] = 1
        try:
            yield
        finally:
            del _STATE_HELD[key]
            with contextlib.suppress(OSError):
                # Closing the handle below releases it as well.
                _unlock(fd)
    finally:
        os.close(fd)


def _holding_state(step):
    """`step(root, run, ...)` run whole under its run's state lock: it reads state.json, decides, and writes it."""
    @functools.wraps(step)
    def held(root, run, *args, **kwargs):
        with state_lock(run_dir(root, run)):
            return step(root, run, *args, **kwargs)
    return held


def shared_pairs(state):
    """The night's pairs, less the seats heavy work on the machine takes. A conducted night's are its conductor's to
    lower, who counts them once over every night, and none where it `lent` the last to another repository's."""
    pairs = state.get("pairs")
    if state.get("conducted") is True and state.get("lent") is True:
        return 0
    if state.get("conducted") is True or not _number(pairs):
        return pairs
    import heavy_work
    return max(1, pairs - heavy_work.seats())


def heavy_wait(state):
    """Until when a night with no executor waits for heavy work's release, or None: its conductor lowered it for that work
    alone, and since then no longer has passed than a session waits for the lock."""
    if shared_pairs(state) != 0:
        return None
    import heavy_work
    try:
        until = datetime.fromisoformat(state["lent_for_heavy"]) + timedelta(seconds=heavy_work.WAIT_LIMIT)
        return until if now() < until else None
    except (KeyError, TypeError, ValueError):
        return None


def _lowered_for(state, pairs):
    """Why the conductor's number is what it is, as far as this night can tell: seats that come back, or that do not."""
    import heavy_work
    if pairs:
        taken = heavy_work.seats()
        return f" while heavy work holds {taken} of the machine's seats" if taken else ""
    return (" for heavy work on the machine, whose release gives the seat back" if state.get("lent_for_heavy") else
            " for a repository the owner put first")


def over_pool(state, gid):
    """Why a conducted night moves `gid` into no executor now, or None: its conductor lowered `pairs` after the `wake`
    that named it, and the groups running, waiting on a limit, or moved and not yet launched use them all. Refused here
    the rows never leave Remaining, so no `tasks back` marks them for the owner."""
    pairs = shared_pairs(state)
    if state.get("conducted") is not True or not (_number(pairs) or pairs == 0):
        return None
    held = sum(1 for other, entry in state.get("groups", {}).items() if other != gid and isinstance(entry, dict)
               and (entry.get("status") in ACTIVE or (entry.get("status") is None and "rows" in entry)))
    if held < pairs:
        return None
    return (f"pool: the conductor lowered this night to {pairs}{_lowered_for(state, pairs)}, all held by the groups it "
            f"runs or moved; {gid} stays in Remaining")


def _record_move(directory, gid, moved):
    """Record a move before the list is written, and return how to undo the record if that write is refused."""
    with state_lock(directory):
        state = load_state(directory)
        reason = reused(state, gid, moved["keys"]) or over_pool(state, gid)
        if reason is not None:
            raise Refusal(reason)
        had_groups = "groups" in state
        # A new move starts the group afresh: what an earlier launch recorded no longer describes it, but for where a
        # back sent it from, which a hand-back's record is checked against when the owner's script resumes it tonight.
        old = state.get("groups", {}).get(gid)
        # A group an outage sent back `pending` carries where its own move said it was sent from, as it never launched.
        if isinstance(old, dict) and old.get("status") in ("returned", "pending"):
            # When it launched goes too, so `_last_sent` sees that launch spend an earlier night's yield or stop.
            sent = ({key: old.get(key) for key in (*SENT_FROM, "launched")} if old.get("worktree")
                    else old.get("sent_back"))
            # The session that yielded is the same work: what it spent and filed is the group's, whatever comes of it.
            if _yield_of(old):
                sent = {key: _yield_of(old).get(key) for key in (*SENT_FROM, *YIELD_KEYS)}
                moved = {**moved, **{key: old[key] for key in (*SPENT_KEYS, "filed", "rebases") if key in old}}
            elif _stopped_of(old):
                sent = {key: _stopped_of(old).get(key) for key in (*SENT_FROM, "launched", "checks_stop", "decided")}
            if isinstance(sent, dict):
                read = _reviewed_of(old) or _reviewed_of(old.get("sent_back"))
                moved = {**moved, "sent_back": {**sent, **({"reviewed": read} if read else {})}}
            if old.get("needs_approval") or old.get("approval_retried"):
                moved = {**moved, "approval_retried": True}
            # What it came back for and which answers it had then, for the back that may meet the same reason again.
            if old.get("status") == "returned":
                moved = {**moved, "came_back": {key: old.get(key) for key in CAME_BACK}}
        state.setdefault("groups", {})[gid] = moved
        # A held rest that launches is no longer held, and a later mark on its row is a new one.
        held = state.get("held") if isinstance(state.get("held"), dict) else {}
        dropped = {key.lstrip("#"): held.pop(key.lstrip("#")) for key in moved["keys"] if key.lstrip("#") in held}
        save_state(directory, state)

    def undo():
        # Only this move's record is taken back, so a save another writer made since it stays. A failure is the
        # caller's to report beside the list's, never swallowed here.
        with state_lock(directory):
            now_state = load_state(directory)
            groups = now_state.setdefault("groups", {})
            if old is None:
                groups.pop(gid, None)
            else:
                groups[gid] = old
            if not groups and not had_groups:
                del now_state["groups"]
            if dropped:
                now_state["held"] = {**(now_state.get("held") or {}), **dropped}
            save_state(directory, now_state)
    return undo


def _close(directory, gid, status, reason=None):
    with state_lock(directory):
        state = load_state(directory)
        entry = state.get("groups", {}).get(gid)
        if entry is not None:
            # The report names how a group ended, which `done` and `back` would otherwise overwrite.
            entry.update(closed_from=entry.get("status"), status=status, decided=_decided(directory, entry))
            # A group sent back before any executor gave a reason says why, for the report and the viewer.
            if reason and not entry.get("reason"):
                entry["reason"] = reason
            save_state(directory, state)


def _decisions(text):
    return entries(text)


# What a move keeps of the return before it: why, when it was launched, the decisions its issues held then, the head a
# check stopped it at and the loop it was in already.
CAME_BACK = ("reason", "launched", "decided", "checks_stop", "loops")


def _new_decisions(known, texts):
    """The decisions `texts`, {issue: its decisions}, hold beyond `known`, a record's `decided`; none
    for an issue the record says nothing of. Those of several issues stand by their day, so the last is the newest."""
    found = []
    for number, now_held in texts.items():
        held = known.get(str(number)) if isinstance(known, dict) else None
        if not isinstance(held, list):
            continue
        counted = collections.Counter(each for each in held if isinstance(each, str))
        for line in now_held:
            if counted[line]:
                counted[line] -= 1
            else:
                found.append(line)
    return sorted(found, key=lambda line: line[2:12])


def _decisions_since(record, texts):
    """The decisions `texts`, {issue: its decisions}, hold since the return `record` keeps. One kept with no `decided`
    cannot say which it had, so there each dated on or after the day it was launched counts."""
    known, launched = record.get("decided"), record.get("launched")
    if known is None and isinstance(launched, str) and _parse_stamp(launched):
        # A decision is dated by the local day, which the stamp's own text holds and its UTC reading may not.
        known = {str(n): [line for line in held if line[2:12] < launched[:10]] for n, held in texts.items()}
    return _new_decisions(known, texts)


def _holding(texts):
    """The first issue of `texts`, {issue: its decisions}, whose own newest decision holds it, or None: a later answer on
    another issue of the group lifts no hold."""
    return next((number for number, decided in sorted(texts.items()) if decided and holds(decided[-1])), None)


def _same_reason(before, reason, stop):
    """Whether a return for `reason`, stopped by its checks as `stop` says, is the one `before` records over again: the
    same words but for a commit, a run's number or a time, or a check's stop at the very head it stopped at then."""
    def flat(text):
        return " ".join(VARIES.sub("", text).casefold().split())
    was, stood = before.get("reason"), before.get("checks_stop")
    if not isinstance(was, str) or not reason:
        return False
    same_head = isinstance(stop, dict) and isinstance(stood, dict) and stop.get("head") == stood.get("head")
    return same_head or flat(was) == flat(reason)


def looped(root, run, gid, reason):
    """{"times", "why"} where a conducted night's group goes back for the reason it came back for before, though an
    answer was recorded between; else None. Asked again, the same answer would be all there is to give, so the group
    waits unmarked, held by `loop_holds`, and the conductor is told."""
    directory = run_dir(root, run)
    state = load_state(directory)
    entry = _entry(state, gid)
    if state.get("conducted") is not True or not reason:
        return None
    before = entry.get("came_back")
    if not isinstance(before, dict):
        before = next(
            (each for each in reversed(_run_entries(root)) if each.get("status") == "returned"
             and each.get("kind") != "sync" and set(_entry_issues(each)) == set(_entry_issues(entry))),
            None)
    if before is None or not _same_reason(before, reason, entry.get("checks_stop")):
        return None
    texts = {int(n): d for n, d in _decided(directory, entry).items()}
    answers = _decisions_since(before, texts)
    # One that holds the row keeps it the owner's, and marked.
    if not answers or _holding(texts) is not None:
        return None
    earlier = before.get("loops") if isinstance(before.get("loops"), dict) else {}
    times = earlier["times"] if _count(earlier.get("times")) else 0
    return {"times": times + len(answers), "why": one_line(reason, 200)}


def note_loop(directory, gid, loop):
    with state_lock(directory):
        state = load_state(directory)
        _entry(state, gid)["loops"] = loop
        save_state(directory, state)


def loops_text(times, why):
    return f"{LOOPS}answered {_times(times)}, still {why}"


def _times(count):
    return "once" if count == 1 else f"{count} times"


def loop_holds(root, candidates, resumed, body_source):
    """{group id: why it does not launch though its row asks nobody} for each of `candidates` its last return says goes
    round, until an answer newer than that return; one in `resumed` is on its way."""
    entries, found = _run_entries(root), {}
    for group in candidates:
        own = _own_issues(group)
        if group.id in resumed or not own:
            continue
        last = next(
            (each for each in reversed(entries)
             if each.get("kind") != "sync" and own & set(_entry_issues(each))),
            None)
        loop = last.get("loops") if last and last.get("status") == "returned" else None
        if not isinstance(loop, dict) or not _count(loop.get("times")) or not isinstance(loop.get("why"), str):
            continue
        texts = {n: _decisions(body_source(n)) for n in sorted(own)}
        if not _decisions_since(last, texts) or _holding(texts) is not None:
            found[group.id] = loops_text(loop["times"], one_line(loop["why"], 200))
    return found


def _decided(directory, entry):
    """The owner's decisions each issue of a group held when the group ended, as this run last read its text."""
    texts = {n: Path(directory) / "bodies" / f"{n}.txt" for n in _entry_issues(entry)}
    return {str(n): _decisions(_read(path)) for n, path in texts.items() if path.is_file()}


def launch_ticks(directory, group):
    """The items ticked on each issue of `group` whose text is a checklist, by the run's copy, as the group is moved."""
    texts = {n: Path(directory) / "bodies" / f"{n}.txt" for n in sorted(_own_issues(group))}
    found = {str(n): ticked_items(_read(path)) for n, path in texts.items() if path.is_file()}
    return {n: count for n, count in found.items() if count is not None}


def unanswered(root, tasks, bodies):
    """One line per `OWNER` row whose issue the last run to work on it gave back and no decision has reached since.

    An entry is dated to the day and a plain `OWNER` says nothing of where it came from, so without this an answer an
    executor already worked from would read as one to the hand-back. A run from before `decided` was kept says nothing.
    """
    waiting = {row.number for row in tasks.remaining if row.number in bodies and OWNER.search(row.cells[DEPENDS])}
    return sorted(_given_back(root, waiting, bodies).values())


def _row_labels(row):
    return {label.strip().casefold() for label in row.cells[LABELS].split(",")}


def _asks(row):
    """Whether a human wait holds the row by its own cells."""
    return "question" in _row_labels(row) or bool(OWNER.search(row.cells[DEPENDS]))


def answered(root, tasks, bodies, listed):
    """The Remaining rows a human wait holds whose issue's `## Owner decisions` settle it, as `tasks lift` frees them,
    and a line for each answered row its newest decision or a hand-back still holds. A freed issue is open, with neither
    `question` nor `paused` on GitHub, and holds a decision its last hand-back, or the last merge to leave it open, did
    not, the newest not marked as one that holds. No answer frees a row labelled `agent-skip`, in its cell or live."""
    held = [row for row in tasks.remaining if row.number in listed and row.number in bodies and _asks(row)]
    answers = [row.number for row in held if listed.labels.get(row.number) is not None
               and not listed.labels[row.number] & {"question", "paused", OWNERS_LABEL}
               and not _row_labels(row) & {"paused", OWNERS_LABEL} and _decisions(bodies[row.number])]
    newest = {n: _decisions(bodies[n])[-1] for n in answers}
    kept = {n: f"held #{n}: its newest decision, of {line[2:12]}, keeps it the owner's"
            for n, line in newest.items() if holds(line)}
    kept.update(_given_back(root, [n for n in answers if n not in kept], bodies, strict=True))
    return [n for n in answers if n not in kept], [kept[n] for n in answers if n in kept]


def owners_rows(tasks, bodies, owned_source):
    """`tasks` without the Remaining rows whose issue's text holds a decision and the repository owner did not open it:
    its author can write that section too, so nothing there is read as the owner's word."""
    decided = {row.number for row in tasks.remaining
               if row.number in bodies and _asks(row) and _decisions(bodies[row.number])}
    owned = owned_source() if decided else ()
    return replace(
        tasks,
        remaining=[row for row in tasks.remaining if row.number not in decided or row.number in owned])


def still_blocked(tasks, bodies, listed, today, owned_source):
    """A line for each Remaining row no human wait holds and something else does, whose issue records a decision: the
    newest in full, for the rebuild to weigh against the cell, since a decision may settle what the row waits for and
    no helper can tell. Only an issue `owned_source` admits, whose text alone is the owner's to answer in."""
    found = []
    for row in tasks.remaining:
        decided = _decisions(bodies[row.number]) if row.number in bodies else []
        if not decided or holds(decided[-1]) or _asks(row):
            continue
        why = _blocker(row, listed, today)
        # `question` or a holding label read live is the owner's or GitHub's to lift, whatever was answered before.
        if why and why != "waits on a human" and not why.startswith("labelled "):
            found.append((row, decided[-1], why))
    owned = owned_source() if found else ()
    return [f"answered #{row.number}: {one_line(why)}; its newest decision: {one_line(line[2:], 2 * PART_LIMIT + 40)}"
            for row, line, why in found if row.number in owned]


def gave_back(entries, issue):
    """The last group of a run's `entries` to hold `issue`, once the run launched an executor on the issue and that
    group went back or its merge left the issue open; else None. A launch refused, or a `run` that started nothing,
    had no session read the issue. A group moved again keeps only where it was sent back from."""
    held = [entry for entry in entries.values() if isinstance(entry, dict) and issue in _entry_issues(entry)]
    ran = any(entry.get("sent_back") or entry.get("launched")
              and (entry.get("closed_from") != PRE_LAUNCH or entry.get("absorbed") is not None) for entry in held)
    return held[-1] if ran and held[-1].get("status") in ("returned", "done") else None


def _unread(state, bodies):
    """The issues the night placed that no answer frees: every one but a row `gave_back` names with a decision recorded
    since. Lifted on any less, an issue filed mid-night would launch before anyone had read it."""
    def since(issue):
        entry = gave_back(state.get("groups", {}), issue)
        decided = entry.get("decided") if entry else None
        known = decided.get(str(issue)) if isinstance(decided, dict) else None
        return known is not None and collections.Counter(_decisions(bodies[issue])) - collections.Counter(known)
    return {n for n in state.get("placed") or [] if _number(n) and not (n in bodies and since(n))}


def _settled(root, state, tasks, bodies, listed):
    """The rows a conducted night's `wake` frees, and its `watch` ends on."""
    unread = _unread(state, bodies)
    return [n for n in answered(root, tasks, bodies, listed)[0] if n not in unread]


def _given_back(root, waiting, bodies, strict=False):
    """`unanswered`'s line for each issue of `waiting` whose last hand-back no decision has reached since.

    `strict`, as `tasks lift` reads it, also holds an issue a merge left open, whatever held its rest; one a run from
    before `decided` gave back, unless a decision is dated after that run's day; and, from a run whose state.json cannot
    be read, every issue no newer run accounts for."""
    waiting = set(waiting)
    base, out = Path(root) / "artifacts" / "dispatch", {}
    for path in sorted((p for p in base.iterdir() if RUN_NAME.fullmatch(p.name)), reverse=True):
        try:
            groups = load_state(path).get("groups", {})
        except (OSError, Refusal) as error:
            if strict:
                out.update((n, f"held #{n}: run {path.name}'s state.json cannot be read: {one_line(error)}")
                           for n in waiting)
                waiting.clear()
            continue
        groups = groups if isinstance(groups, dict) else {}
        for entry in reversed([e for e in groups.values() if isinstance(e, dict) and e.get("kind") != "sync"]):
            for number in waiting & set(_entry_issues(entry)):
                waiting.discard(number)
                decided = entry.get("decided")
                known = decided.get(str(number)) if isinstance(decided, dict) else None
                if known is None:
                    day = f"{path.name[:4]}-{path.name[4:6]}-{path.name[6:8]}"
                    if strict and not any(line[2:12] > day for line in _decisions(bodies[number])):
                        out[number] = (f"held #{number}: given back by run {path.name}, which kept no record of its "
                                       f"decisions, and no decision is dated after it")
                    continue
                if collections.Counter(_decisions(bodies[number])) - collections.Counter(known):
                    continue
                why = _held_why(groups, entry, number)
                if why:
                    out[number] = (f"unanswered #{number}: given back by run {path.name}, with no owner's decision "
                                   f"since: {why}")
                # With nothing on record holding it, its OWNER is a placement's, made after the merge deleted its row,
                # so no decision that merge had answers it; and no give-back says why, so it is not `unanswered`.
                elif strict and entry.get("status") == "done":
                    out[number] = (f"held #{number}: a merge of run {path.name} left it open, and no owner's decision "
                                   "is recorded since")
    return out


def _held_why(groups, entry, number):
    """Why the run held `number` for the owner after the group `entry`, or None where nothing it recorded did: for a
    merge that left the issue open, the decision that left it or the hold on its rest alone, since its own reason,
    empty or `merged with no review round`, holds nothing; else the group's reason."""
    if entry.get("status") == "done":
        texts = (" ".join(d.split()) for d in entry.get("decisions") or () if isinstance(d, str))
        left = next((text for text in texts if text.startswith(f"#{number} left open:")), None)
        return one_line(left) if left else rest_held(left_open(groups, number), number)
    return reason_text(entry) if entry.get("reason") else None


def left_open(entries, issue):
    """The groups this run merged that held the issue, by id: where there is one, its row is placed again, not filed."""
    return {gid: entry for gid, entry in entries.items()
            if isinstance(entry, dict) and entry.get("status") == "done" and f"#{issue}" in (entry.get("keys") or [])}


def _parts(decisions):
    """Each issue a result says a part of landed, with what landed and what is left; one it also left open is none."""
    decisions = decisions if isinstance(decisions, (list, tuple)) else ()
    texts = [" ".join(d.split()) for d in decisions if isinstance(d, str)]
    found = {f"#{m[1]}": (one_line(m[2], PART_SHOWN), one_line(m[3], PART_SHOWN))
             for m in map(PART_LANDED.fullmatch, texts) if m}
    return {key: part for key, part in found.items() if not any(t.startswith(f"{key} left open:") for t in texts)}


def part_lines(entry):
    """A line per issue of a merged group that a part of landed, for the dispatcher to place its rest by."""
    return [f"part landed {key}: {part}; left: {rest}" for key, (part, rest) in _parts(entry.get("decisions")).items()
            if key in entry["keys"]]


def parts_spent(merges, issue):
    """Why the merges of this run that left `issue` open hold its rest for the owner, or None while each part leaves
    less to do than there was before it: a rest that does not shrink would go round for ever, and one that does is
    still stopped at the night's ceiling, where its scope wants a look. A checklist's part is judged by the items it
    ticked, as `ticked_since` counted them, and any other by the words of its rest against the part before it."""
    if len(merges) >= PARTS_A_NIGHT:
        return f"{len(merges)} merges of this run left it open, and a night takes at most {PARTS_A_NIGHT}"
    parts = [entry for entry in merges.values() if f"#{issue}" in _parts(entry.get("decisions"))]
    ticked = _of_issue(parts[-1], "ticked", issue) if parts else None
    if ticked is not None:
        return None if ticked else "the last part of this run to land ticked no item of its checklist"
    rests = [_rest_words(entry.get("decisions"), issue) for entry in parts]
    if len(rests) > 1 and rests[-1] >= rests[-2]:
        return f"{len(rests)} parts of this run landed and the last left no less to do than the one before it"
    return None


def _of_issue(entry, key, issue):
    """The count a group's record keeps for `issue` under `key`, or None."""
    counts = entry.get(key)
    found = counts.get(str(issue)) if isinstance(counts, dict) else None
    return found if _count(found) else None


def ticked_since(merges, issue, bodies_from):
    """How many items of `issue`'s checklist were ticked since the last of `merges` was moved, read now and kept in its
    entry, or None where that merge names no part, no count was kept at its move or the text cannot be read: the words
    then judge it. Ticks are counted and not open items, so one filed meanwhile takes nothing from the part. None too
    where nothing was ticked and the issue is no batch, the one checklist `/ship` can tick."""
    last = next(reversed(merges), None)
    before = _of_issue(merges[last], "launch_ticks", issue) if last is not None else None
    if before is None or bare_merge(merges, issue) is not None:
        return None
    try:
        text = bodies_from(issue)
    except Refusal:
        return None
    now_ticked = ticked_items(text)
    if now_ticked is None:
        return None
    found = max(0, now_ticked - before)
    if not found and not is_batch(text):
        return None
    kept = merges[last].get("ticked")
    merges[last]["ticked"] = {**(kept if isinstance(kept, dict) else {}), str(issue): found}
    return found


def _note_ticked(directory, gid, issue, count):
    with state_lock(directory):
        state = load_state(directory)
        entry = _entry(state, gid)
        entry["ticked"] = {**(entry.get("ticked") if isinstance(entry.get("ticked"), dict) else {}), str(issue): count}
        save_state(directory, state)


def _rest_words(decisions, issue):
    """The words of what a result says is left of `issue`, uncut: `_parts` keeps 600 characters for the report, and
    two long rests cut there would read the same size."""
    texts = (" ".join(d.split()) for d in decisions if isinstance(d, str))
    return next((len(m[3].split()) for m in map(PART_LANDED.fullmatch, texts) if m and m[1] == str(issue)), 0)


def bare_merge(merges, issue):
    """The last of `merges` where its result names no part of `issue`, else None: a later one that names a part says
    what is left, whatever a merge before it left unsaid."""
    last = next(reversed(merges), None)
    return last if last is not None and f"#{issue}" not in _parts(merges[last].get("decisions")) else None


def rest_held(merges, issue, answered_since=False):
    """Why an issue `merges` left open waits on the owner whatever its cells say, or None where the last landed a part
    of it, or was answered since, and the night may take the next."""
    bare = bare_merge(merges, issue)
    if bare is not None and not answered_since:
        return f"{bare} merged without saying that a part of it landed"
    return parts_spent(merges, issue)


def bare_answered(merges, issue, bodies_from):
    """Whether `issue`, read now, holds an answer the run had not read by the merge that named no part of it, which
    `decided` keeps: one given while that executor ran, and not read by then, counts, as `_given_back` counts it. One
    that holds the row is no such answer, and a text that cannot be read gives none: the row then waits, and `tasks
    lift` or a `wake` frees it."""
    bare = bare_merge(merges, issue)
    known = merges[bare].get("decided") if bare is not None else None
    if not isinstance(known, dict) or str(issue) not in known:
        return False
    try:
        texts = {issue: _decisions(bodies_from(issue))}
    except Refusal:
        return False
    return bool(_new_decisions(known, texts)) and _holding(texts) is None


def _note_placed(directory, issue):
    with state_lock(directory):
        state = load_state(directory)
        placed = state.setdefault("placed", [])
        if issue not in placed:
            placed.append(issue)
            save_state(directory, state)


def _note_held(directory, issue, why):
    """Keep why a conducted night holds `issue`'s rest for the owner, in the state its conductor's `wake` reads while
    the night runs: the task list's `OWNER` alone reaches the conductor only with the survey after the night ends."""
    with state_lock(directory):
        state = load_state(directory)
        state["held"] = {**(state.get("held") if isinstance(state.get("held"), dict) else {}), str(issue): why}
        save_state(directory, state)


def _note_released(directory, lifted):
    if lifted:
        with state_lock(directory):
            state = load_state(directory)
            state.setdefault("released", {}).update(lifted)
            save_state(directory, state)


def berserk(state):
    """Whether the run holds --berserk, and the rows it does not lift: a row the night placed waits on OWNER as the
    cautious value, so lifting it would launch a filed issue nobody read. One it launched and gave back stays among
    them, since the flag would lift it unanswered: a conducted `wake` takes OWNER off an answered one all the same."""
    if state.get("berserk") is not True:
        return False, frozenset()
    return True, frozenset(f"#{number}" for number in state.get("placed") or [] if _number(number))


def _released(state):
    lifted = state.get("released")
    return lifted if isinstance(lifted, dict) else {}


def now():
    return datetime.now().astimezone()


def run_dir(root, run):
    if not isinstance(run, str) or not RUN_NAME.fullmatch(run):
        raise Refusal(f"run name {run!r} is not a yyyymmdd-hhmmss timestamp")
    return Path(root) / "artifacts" / "dispatch" / run


def load_state(directory):
    path = Path(directory) / "state.json"
    try:
        state = json.loads(_read(path))
    except FileNotFoundError:
        raise Refusal(f"{path} is missing; the run was never started") from None
    except OSError as error:
        raise Refusal(f"could not read {path}: {error}") from None
    except ValueError as error:
        raise Refusal(f"{path} is not JSON: {error}") from None
    if not isinstance(state, dict) or not isinstance(state.get("groups", {}), dict):
        raise Refusal(f"{path} is not a run's state")
    return state


def save_state(directory, state):
    directory = Path(directory)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise Refusal(f"could not create {directory}: {error}") from None
    _write(directory / "state.json", json.dumps(state, indent=2, ensure_ascii=False) + "\n")


def _start_values(pairs, lang):
    # A bool is an int to Python, so True would otherwise start a run of one pair.
    if isinstance(pairs, bool) or not isinstance(pairs, int):
        raise Refusal(f"--pairs {pairs!r} is not a whole number")
    if not 1 <= pairs <= 4:
        raise Refusal(f"--pairs {pairs} is outside 1 to 4")
    if not LANG.fullmatch(lang):
        raise Refusal(f"--lang {lang!r} is not a language code")


def new_run(root, pairs, lang, now, flag=False, **fields):
    """A new run's directory and state; `fields` go in the first save, so no reader sees the run without them."""
    _start_values(pairs, lang)
    name = now.strftime("%Y%m%d-%H%M%S")
    directory = run_dir(root, name)
    if directory.exists():
        raise Refusal(f"{directory} already exists")
    save_state(
        directory,
        {
            "run": name,
            "pairs": pairs,
            "lang": lang,
            "berserk": flag,
            "started": now.isoformat(),
            "groups": {},
            **fields})
    return name


def _deps_run(directory):
    """Whether a run is a Dependabot night's, which deps_run.py resumes and `start` never does."""
    try:
        return load_state(directory).get("kind") == "deps"
    except Refusal:
        return False


def open_run(root, tasks_path):
    """The newest run `start` resumes, and why it was kept open when that could not be read, or (None, None)."""
    base = Path(root) / "artifacts" / "dispatch"
    if not base.is_dir():
        return None, None
    runs = sorted(
        (p for p in base.iterdir() if p.is_dir() and RUN_NAME.fullmatch(p.name)
         and (p / "state.json").is_file()),
        key=lambda p: p.name,
        reverse=True)
    read = []

    def listed():
        # Read once, and only when a reported run has an unclosed group to judge against it.
        if not read:
            read.append(_in_progress_keys(tasks_path))
        return read[0]
    for path in runs:
        if _deps_run(path):
            continue
        if not (path / "report.md").exists():
            return path.name, None
        held, why = _holds_rows(path, listed)
        if held:
            return path.name, why
    return None, None


# A group whose rows left In progress through this run's `done` or `back`, or a sync, which held none, once closed;
# any other may still hold them.
CLOSED = ("done", "returned", "pending", "closed")


def _in_progress_keys(tasks_path):
    try:
        return {row.key for row in parse_tasks(_read_or_refuse(tasks_path)).in_progress}, None
    except (OSError, ValueError, Refusal) as error:
        return None, f"the task list {tasks_path} could not be read: {error}"


def _holds_rows(directory, listed):
    """Whether In progress, as `listed()` returns its keys, holds rows of a group this run has not closed.

    Only the run's own `done` and `back` touch those rows, so such a run stays open past its report; a list or a
    state that cannot be read keeps it open too, with why, since closing it could leave its rows to no run.
    """
    try:
        entries = load_state(directory).get("groups", {})
    except Refusal as error:
        return True, str(error)
    for gid, entry in entries.items():
        # Empty keys match no row, so a sync is judged without reading a list that might not read.
        if isinstance(entry, dict) and (entry.get("status") in CLOSED or entry.get("keys") == []):
            continue
        keys, unread = listed()
        if keys is None:
            return True, unread
        try:
            if set(_field(entry if isinstance(entry, dict) else {}, gid, "keys", _texts)) & keys:
                return True, None
        except Refusal as error:
            return True, str(error)
    return False, None


def row_end(root, tasks_path, row):
    """How the run holding `row`, a moved row whose issue closed, ends it, or None while its executor works.

    The newest run that recorded the row's group with its key and has not closed it is its holder: a letter and number
    come back in later runs, and an earlier one that sent the group back holds nothing.
    """
    base, gid = Path(root) / "artifacts" / "dispatch", row.group
    for directory in sorted((p for p in base.glob("*") if RUN_NAME.fullmatch(p.name)), reverse=True):
        try:
            entry = load_state(directory).get("groups", {}).get(gid)
        except (OSError, Refusal):
            continue
        if (isinstance(entry, dict) and entry.get("status") not in CLOSED and _texts(entry.get("keys"))
                and row.key in entry["keys"]):
            break
    else:
        return f"no run under artifacts/dispatch that can be read holds {gid}"
    run, status = directory.name, entry.get("status")
    named = f"--tasks {shlex.quote(Path(tasks_path).as_posix())} --run {run} {gid}"
    if status == "verified":
        return f"from the main checkout, tasks done {named} ends it"
    if status == "merged-claimed":
        return f"from the main checkout, verify {run} {gid} and then tasks done {named} end it"
    if status in HANDED:
        return (f"from the main checkout, tasks back {named} ends it, and the next reconcile deletes the row it "
                "returns")
    with contextlib.suppress(Refusal):
        if status in ACTIVE and _running(directory, gid):
            return None
    return (f"run {run} holds {gid} as {one_line(status or UNFINISHED[None], 60)}; from the main checkout, "
            f"resume {run} names what it needs")


def _entry(state, gid):
    entry = state.get("groups", {}).get(gid)
    if entry is None:
        raise Refusal(f"{gid} is not in this run")
    if not isinstance(entry, dict):
        raise Refusal(f"{gid}'s record in state.json is not an object")
    return entry


def _path_text(value):
    return isinstance(value, str) and bool(value.strip())


def _texts(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _numbers_list(value):
    return isinstance(value, list) and all(_number(item) for item in value)


def _field(entry, gid, key, check, default=None):
    """One recorded field of a group, refused rather than a traceback when state.json was edited out of shape."""
    value = entry.get(key, default)
    if not check(value):
        raise Refusal(f"{gid}'s {key} in state.json is missing or malformed")
    return value


def _entry_group(gid, entry):
    rows = tuple(_row("Remaining", line) for line in _field(entry, gid, "rows", _texts, []))
    if not rows:
        raise Refusal(f"{gid} was not moved by this run; tasks move records its rows first")
    models = sorted({r.cells[MODEL] for r in rows})
    if len(models) != 1:
        raise Refusal(f"{gid} spans models {' and '.join(models)}")
    return Group(gid, rows[0].wave, rows, models[0])


# Launch

def model_flag(model):
    problem = model_problem(model)
    if problem:
        raise Refusal(problem)
    return MODELS[model]


def prompt(group, description, run, flag=False):
    run_dir(".", run)
    if any(row.number is None for row in group.rows):
        raise Refusal(f"{group.id} holds an owed row; only filed issues are dispatched")
    if "".join(description.splitlines()) != description:
        raise Refusal("the description holds a line break")
    for token in ("--dispatched", "--berserk", "--sleep"):
        if token in description.casefold():
            raise Refusal(f"the description carries {token}, which only the dispatcher passes")
    if not description.strip():
        raise Refusal("the description is empty")
    tag = f"#{group.id}-" + "+".join(str(row.number) for row in group.rows)
    suffix = " --berserk" if flag else ""
    return f"/ship {tag} {description.strip()} --dispatched artifacts/dispatch/{run}{suffix}"


def sync_prompt(pr: int, run: str) -> str:
    run_dir(".", run)
    if not _number(pr):
        raise Refusal(f"{pr!r} is not a pull request number")
    return f"/ship sync #{pr} --dispatched artifacts/dispatch/{run}"


def _task_text(directory, gid):
    # A file, never the command line: the text comes from issue titles, and a shell would run a backtick in them.
    try:
        return _read(Path(directory) / f"{gid}.task.txt").strip()
    except (OSError, ValueError) as error:
        raise Refusal(f"could not read {gid}'s task text: {error}") from None


def _prompt_for(directory, gid, entry, run, flag=False, left=""):
    if entry.get("kind") == "sync":
        return sync_prompt(_field(entry, gid, "pr", _number), run)
    task = _task_text(directory, gid)
    # The clause settles the hand-backs a task's text may not, as --berserk lifts one, so only this line writes it.
    for clause in (APPROVED_CLAUSE, GREEN_CLAUSE):
        if clause in task.casefold():
            raise Refusal(f"the description carries {clause}, which only the dispatcher writes")
    if _number(entry.get("approved")):
        left = (f" {APPROVED_CLAUSE} the owner approved the merge of PR #{entry['approved']}, open from this branch, "
                f"with {MERGE_OK} on its issue; review it as it stands and carry on to the merge{A_PART}){left}")
    green = entry.get("green")
    if isinstance(green, dict) and _number(green.get("pr")) and _oid(green.get("head")):
        left = (f" {GREEN_CLAUSE} the review of PR #{green['pr']}, open from this branch, ended clean at {green['head']}, "
                "a red or unread check alone stopped it, and every check on that head has passed since; record that head "
                f"as reviewed, run no round on it and carry on from step 6's gates to the merge{A_PART}){left}")
    red = entry.get("red")
    if isinstance(red, dict) and _number(red.get("pr")) and red.get("why") in ("runner", "main", "repair"):
        by = red.get("by") if _texts(red.get("by")) else []
        left = (f" (answered: a red check stopped PR #{red['pr']}, open from this branch, and the answer on its issue "
                f"sends it on: {_red_why(red['why'], by)}. Run step 6's rebase helper with start first, which takes "
                "main in"
                f"{', then repair the check' if red['why'] == 'repair' else ''}; then have what changed reviewed, run what is still owed and carry on to the merge{A_PART}){left}")
    script = entry.get("resumed")
    if isinstance(script, str) and HANDOFF_SCRIPT.fullmatch(script):
        if entry.get("resumed_outside") is True:
            did = (f"the owner ran {script} in this worktree, and it edits no file in it that git names, so "
                   "it left nothing here to commit; carry on to the merge, the pull request's body saying the owner applied it")
        else:
            did = (f"the owner ran {script} in this worktree and its edits are uncommitted here; commit them, the body "
                   "saying the owner applied them from that script, and carry on to the merge")
        left = f" (resumed: {did}){left}"
    waited = _waits_of(entry.get("goes_on"))
    if waited and waited.get("runner"):
        left = (f" (yielded: the previous session ended because the runner or the network failed the checks of PR "
                f"#{waited['runner']['pr']} past their reruns, and nothing in the change did; its work is on this branch. "
                "Run step 6's rebase helper with start, which gives the head reruns of its own where main has moved, "
                f"then what is still owed, and carry on to the merge){left}")
    elif _red_of(waited):
        left = (f" (yielded: the previous session ended because main was red, {_issues_text(waited['red'])}, and nothing "
                "else stopped it; its work is on this branch. Read the pull request, run what is still owed and carry on "
                f"to the merge){left}")
    elif waited == ON_NETWORK:
        left = (" (yielded: the previous session ended because GitHub's reads went unanswered, and nothing else stopped "
                "it; its work is on this branch. Read the pull request, run what is still owed and carry on to the "
                f"merge){left}")
    elif waited:
        left = (f" (yielded: the previous session ended because {', '.join(waited['holders'])} held "
                f"{', '.join(waited['paths'])}, which this group now holds; its work is on this branch. Commit anything "
                "left uncommitted, run git push -u origin <branch> and step 6's rebase helper with start, then make the "
                f"edits that waited and carry on to the merge){left}")
    return prompt(_entry_group(gid, entry), task + left, run, flag)


# What a tree holds that is not committed, every untracked file named: status.showUntrackedFiles=no would read
# untracked work as a clean tree.
HELD = ("status", "--porcelain", "--untracked-files=all")


def _plural(count, noun):
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _left_behind(root, entry, earlier=False):
    """What a relaunched group's earlier session left in its worktree, as a clause for the prompt.

    Each read is best effort: one that fails or answers out of shape drops its part. A sync is held to its proved
    head instead; a first launch left nothing. `earlier`, a pid file an earlier `run` left, marks a `running` group
    as one `resume` relaunched."""
    branch, worktree = entry.get("branch"), entry.get("worktree")
    relaunched = entry.get("status") in RELAUNCHED or (earlier and entry.get("status") == "running")
    if entry.get("kind") == "sync" or not relaunched:
        return ""
    if not isinstance(branch, str) or not BRANCH_NAME.fullmatch(branch) or not isinstance(worktree, str):
        return ""
    tree = Path(root) / worktree
    if not tree.is_dir():
        return ""
    parts = []
    try:
        ahead = int(git(tree, "rev-list", "--count", "origin/main..HEAD").strip())
        if ahead > 0:
            parts.append(f"{branch} {_plural(ahead, 'commit')} ahead of origin/main")
    except (Refusal, ValueError):
        pass
    try:
        if git(tree, *HELD).strip():
            parts.append("uncommitted work in its tree")
    except Refusal:
        pass
    try:
        rows = json.loads(helper(root, "pr-for-branch.sh", branch))
        opened = next(
            (r["number"] for r in rows if isinstance(r, dict) and r.get("state") == "OPEN"
             and _number(r.get("number"))),
            None)
        if opened:
            parts.append(f"PR #{opened} open")
        elif parts and rows == []:
            # Said only beside something left, and only where the read lists no PR at all: a CLOSED or MERGED row is
            # /ship's own stop or hand-back, which this clause must not talk past.
            parts.append("no PR open")
    except (Refusal, ValueError, TypeError):
        pass
    # Never the command itself: the message is the executor's text, and the clause is built from none.
    early = ("it ended its turn asking the owner to run a command it was never refused, so take that step "
             "yourself, and write no status table and no verdict line before the result"
             if entry.get("verdict_relaunch") is True and entry.get("status") in RELAUNCHED else "")
    if not parts and not early:
        return ""
    left = f", and left {', '.join(parts)}" if parts else ""
    return (f" (relaunched: the previous session ended with no result the dispatcher accepted{left}; "
            f"{early + '; ' if early else ''}resume from there, and end the turn only on the result)")


def _same_path(path):
    return os.path.normcase(os.path.realpath(path))


def _worktree_branches(porcelain):
    found, current = {}, None
    for line in porcelain.splitlines():
        if line.startswith("worktree "):
            current = _same_path(line[len("worktree "):])
        elif line.startswith("branch ") and current:
            found[current] = line[len("branch "):]
        elif not line:
            current = None
    return found


def _worktree_on(root, worktree, branch):
    # The fork is the dispatcher's own step, so the run trusts only what git shows: a worktree, on this branch.
    listed = _worktree_branches(git(root, "worktree", "list", "--porcelain"))
    if listed.get(_same_path(os.path.join(root, worktree))) != f"refs/heads/{branch}":
        raise Refusal(f"{worktree} is not a worktree on {branch}")


# What `/ship --dispatched` leaves in its worktree when it hands a group back with a script for the owner, and the
# dispatcher's own record of it, kept in the main checkout and made only by `tasks back`, after the executor has
# exited, from what this run's state.json names: a forged record must forge that run's state.json beside it too.
HANDOFF = "artifacts/handoff"
RESUME_RECORD = f"{HANDOFF}/resume.json"
RESUME_KEYS = ("group", "issues", "branch", "head", "script", "receipt", "paths")
HANDBACKS = "artifacts/dispatch/handbacks.json"
HANDBACK_KEYS = ("run", "group", "issues", "branch", "head", "script", "receipt", "paths", "sha256", "rows")
# What a move keeps of a returned entry, so its hand-back is still borne out once the group launches again.
SENT_FROM = ("worktree", "branch", "issues")
# What it keeps beside them of one that yielded.
YIELD_KEYS = ("launched", "waits", "yields")
# The script's own name, one file under HANDOFF, so the receipt beside it is read from nowhere else.
HANDOFF_SCRIPT = re.compile(rf"{HANDOFF}/[A-Za-z0-9][A-Za-z0-9.-]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
RECEIPT_HEAD = re.compile(r"head ([0-9a-f]{40})")
# A receipt file name a script spells out, whole: not the tail of `$0.receipt` or of another name.
RECEIPT_NAME = re.compile(r"(?<![$\w{}.-])[A-Za-z0-9][A-Za-z0-9._-]*\.receipt\b")
# A `.receipt` ending no spelled name, read as one built in code, as `with_suffix(".receipt")` builds; prose too.
RECEIPT_TAIL = re.compile(r"\.receipt\b")
# A shell script's own path with `.receipt`, the spelled name however the owner runs it; elsewhere a literal `$0`.
OWN_PATH_RECEIPT = re.compile(r"\$(?:0|\{0\})\.receipt\b")
APPLIED = "applied"


@dataclass(frozen=True)
class Resumed:
    """A recorded hand-back the owner's script has answered, checked against its worktree."""
    worktree: str
    branch: str
    script: str
    issues: frozenset
    # Each row's key, with *Depends on* as `tasks back` wrote it and as it read before.
    rows: dict
    # Whether the script edits nothing in the worktree that git names, so the resumed session has none of its edits to commit.
    outside: bool = False
    # Each row's key, with *Depends on* as the lift leaves it, once `resumes` has matched the record to its group.
    cells: dict = field(default_factory=dict)


def _changed_paths(tree):
    """Each path `git status` names in `tree`, every untracked file and both ends of a rename, outside HANDOFF."""
    fields = git(tree, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
    paths, i = set(), 0
    while i < len(fields):
        entry, i = fields[i], i + 1
        if len(entry) < 4:
            continue
        paths.add(entry[3:])
        if entry[0] in "RC" and i < len(fields):
            paths.add(fields[i])
            i += 1
    # The record, the script and its receipt live there; a target that does not ignore artifacts/ still resumes.
    return {path for path in paths if not path.startswith(f"{HANDOFF}/")}


def _made_own(tree, branch, committed):
    """`committed` with what `tree`, a worktree on `branch`, holds uncommitted and the Touch set its pull request body
    declares; None when `tree` is not on `branch` or git cannot read it, since then nothing says what it holds."""
    try:
        if git(tree, "branch", "--show-current").strip() != branch:
            return None
        uncommitted = _changed_paths(tree)
    except Refusal:
        return None
    return frozenset(committed) | {_normalise(path) for path in uncommitted} | touch_set(tree)


def launch_paths(directory, group):
    """The paths each of the group's issues claims (`issue_paths`) as its executor launches, by its row and the run's
    copy, the text it starts from; None when a copy is missing, so nothing says what it started from."""
    texts = [(row, Path(directory) / "bodies" / f"{row.number}.txt") for row in group.rows]
    if not all(path.is_file() for _, path in texts):
        return None
    return sorted(frozenset().union(*(issue_paths(row.cells[TASK], part_text(_read(path))) for row, path in texts)))


# What `held --part` leaves in an executor's worktree as it starts a later part, for every reader of its claim.
PART_RECORD = Path("artifacts") / "pr" / "part.json"


def _body_digest(tree):
    body = Path(tree) / PR_BODY
    return hashlib.sha256(body.read_bytes()).hexdigest() if body.is_file() else None


def _part_record(tree, branch):
    """The record of the later part a group recorded on `branch` works on in `tree`, or None where it is on its first
    or the file is out of shape, which leaves the claim as wide as it was."""
    try:
        record = json.loads(_bounded_text(Path(tree) / PART_RECORD))
    except (OSError, ValueError, Refusal, RecursionError):
        return None
    shaped = (isinstance(record, dict) and record.get("branch") == branch and _path_text(record.get("head"))
              and _texts(record.get("paths")) and record["paths"])
    return record if shaped else None


def _part_paths(tree, record):
    """What a later part holds: the paths it was started on, and what `tree` has changed, holds uncommitted or declares
    in a Touch set since the part before it merged; the whole tree when git cannot read it."""
    try:
        head, uncommitted = git(tree, "rev-parse", "HEAD").strip(), _changed_paths(tree)
    except Refusal:
        return Part({EVERYWHERE})
    # The merge rewrote the merged branch's commits, so a diff from origin/main would still name the files it landed.
    # Read from HEAD and not a branch's name, which a rebase in progress leaves the worktree without.
    committed = frozenset() if head == record["head"] else branch_paths(tree, "HEAD")
    # Until `/pr` writes the next body, the one in the worktree is the merged pull request's.
    declared = frozenset() if _body_digest(tree) == record.get("body") else touch_set(tree)
    return Part(frozenset(record["paths"]) | committed | {_normalise(path) for path in uncommitted} | declared)


def executor_paths(root, entry, branch_source):
    """What a launched group's executor has made its own, from its `state.json` entry: what its issues named as it
    launched, what its branch changed since it left origin/main, read by `branch_source`, what its worktree holds
    uncommitted, and its Touch set. None before the executor has a branch in a worktree, or with no record of what
    it launched on, so its claim stays every text the run read. On a later part of an issue, what that part holds."""
    branch, worktree, start = entry.get("branch"), entry.get("worktree"), entry.get("launch_paths")
    if not (isinstance(branch, str) and BRANCH_NAME.fullmatch(branch) and _path_text(worktree)):
        return None
    tree = Path(root) / worktree
    record = _part_record(tree, branch)
    if record is not None:
        return _part_paths(tree, record)
    if not _texts(start):
        return None
    own = _made_own(tree, branch, branch_source(branch)) if tree.is_dir() else None
    return None if own is None else own | frozenset(start)


def checked_out(root, branch):
    """What `held` takes another In progress row's branch to hold: what it changed since it left origin/main and, in
    the worktree that has it checked out, what is uncommitted and the Touch set its pull request body declares. A group
    on a later part works on another branch, so its worktree is the one whose part record names this one. A `docs/`
    branch whose worktree git cannot read holds everything, since `documents_alone` would take its commits for all."""
    committed = branch_paths(root, branch)
    unread = committed | {EVERYWHERE} if branch.startswith(DOCS_BRANCH) else committed
    try:
        porcelain = git(root, "worktree", "list", "--porcelain")
    except Refusal:
        return unread
    listed = _worktree_branches(porcelain)
    # Every worktree and not `listed` alone, which leaves out one a rebase in progress has detached.
    for tree in (text[len("worktree "):] for text in porcelain.splitlines() if text.startswith("worktree ")):
        record = _part_record(tree, branch)
        if record is not None:
            return _part_paths(tree, record)
    trees = [tree for tree, ref in listed.items() if ref == f"refs/heads/{branch}"]
    return next(
        (own for own in (_made_own(tree, branch, committed) for tree in trees) if own is not None),
        unread if trees else committed)


def held_by(root, branch):
    """What `held` takes another In progress row's branch to hold: `checked_out`'s, and what the issues of its running
    group named as it launched, since a batch's text cuts to another part once an item is added or ticked."""
    own = checked_out(root, branch)
    if isinstance(own, Part):
        return own
    starts = [entry.get("launch_paths") for entry in _run_entries(main_checkout(root))
              if entry.get("branch") == branch and entry.get("status") in ACTIVE]
    return own.union(*filter(_texts, starts))


def row_paths(root, branch):
    """What `board` and `wake` take a branch to hold: its commits, and for a `docs/` branch what its worktree holds
    too, since a file outside the documents ends `documents_alone` before it is committed."""
    return checked_out(root, branch) if branch.startswith(DOCS_BRANCH) else branch_paths(root, branch)


def running_ids(entries, tasks):
    """The groups this run moved whose rows are still in In progress and that have not merged: those `wake` holds."""
    # A closed group holds nothing: a key of its In progress is an issue it landed a part of or was sent back from,
    # which another group or session holds.
    held_keys = {r.key for r in tasks.in_progress}
    return [gid for gid, entry in entries.items()
            if "rows" in entry and entry.get("status") not in CLOSED
            and set(_field(entry, gid, "keys", _texts)) & held_keys]


def narrowed(root, directory, tasks, branch_source):
    """{group id: paths} for each running group whose executor has a branch in a worktree: what `executor_paths`
    reads, the claim `wake` and `board` hold it to beside what its rows and issues' bodies now name."""
    entries = load_state(directory).get("groups", {})
    if not all(isinstance(entry, dict) for entry in entries.values()):
        raise Refusal(f"{Path(directory) / 'state.json'} holds a group that is not an object")
    own = {gid: executor_paths(root, entries[gid], branch_source) for gid in running_ids(entries, tasks)}
    return {gid: paths for gid, paths in own.items() if paths is not None}


def running_claims(root, directory, tasks, bodies, branch_source):
    """(the running groups, {group id: claim} from the rows the run recorded, the narrowed map, every text the run
    read): what `wake` and `board` both hold a ready group against."""
    entries = load_state(directory).get("groups", {})
    narrow = narrowed(root, directory, tasks, branch_source)
    running = [_entry_group(gid, entries[gid]) for gid in running_ids(entries, tasks)]
    # A running claim keeps the paths of every text the run read, since its executor may have started on any, until
    # the executor has a branch: then it holds what it made its own, what it launched on and what its texts now
    # name, and asks `held` before it reaches past that.
    wide = _every_text(directory, bodies)
    claims = {g.id: group_claim(g, bodies, narrow[g.id]) if g.id in narrow else group_claim(g, wide)
              for g in running}
    return running, claims, narrow, wide


def _going_on(root, run, candidates, listed, body_source, branch_source):
    """Each of `candidates` whose work is on a branch already, by id: resumed, approved, green or yielded."""
    found = resumes(root, candidates)[0]
    found.update(approvals(root, run, candidates, listed, found)[0])
    found.update(greens(root, candidates, found, body_source)[0])
    return {**yields(root, candidates, branch_source, listed)[0], **found}


def next_part(
    root,
    run,
    group,
    paths,
    text,
    today,
    body_source,
    open_source,
    branch_source,
    owned_source,
    merged_source
):
    """Whether an executor that merged a part of its issue goes on to the next, on `paths`: the `yield:` line naming
    each ready group its claim alone would hold back, or nothing once its worktree records the paths, which are then its
    whole claim. It reads the run in the main checkout and writes nothing there."""
    main = main_checkout(root)
    run = Path(run).name
    directory = run_dir(main, run)
    state = load_state(directory)
    entry, entries, tasks = _entry(state, group), state["groups"], parse_tasks(text)
    if group not in running_ids(entries, tasks):
        raise Refusal(f"{group} is not running in {run}")
    tree, branch = Path(root).resolve(), _field(entry, group, "branch", _path_text)
    if _same_path(main / _field(entry, group, "worktree", _path_text)) != _same_path(tree):
        raise Refusal(f"{tree} is not the worktree {run} launched {group} in")
    on = git(tree, "branch", "--show-current").strip()
    if not on or _changed_paths(tree) or not merged_source(on):
        raise Refusal(f"{on or 'a detached HEAD'} is not a merged part with nothing uncommitted beside it")
    wanted = Part({_normalise(path) for path in paths} - {""})
    candidates = groups(tasks)
    listed = OpenIssues.of(open_source())
    flag, kept = berserk(state)
    resumed = _going_on(main, run, candidates, listed, body_source, branch_source)
    kept_claims = yielded_claims(resumed)
    mode = mode_of(state)
    ready_map = ready_groups(
        candidates,
        owned_source(),
        listed,
        today,
        flag,
        kept,
        restored(resumed),
        resumed,
        mode,
        runner_waits(resumed))
    # One that has only to be merged waits for no claim, so no part has to make way for it.
    lands = landing(resumed)
    ready = [g for g in candidates if ready_map[g.id][0] and g.id not in lands]

    def copy(number):
        found = _kept(directory / "bodies", number, listed.updated.get(number))
        return body_source(number) if found is None else found
    # With no run to `_bodies` nothing is cached: the dispatcher alone writes the run's copies.
    bodies = _bodies(replace(tasks, remaining=[row for g in ready for row in g.rows]), None, copy)
    running, claims, narrow, wide = running_claims(main, directory, tasks, bodies, branch_source)
    others = [(claims[g.id], g.id, _own_issues(g)) for g in running if g.id != group]
    others += [(claim, claim.ident, set(claim.issues))
               for claim, row in _held(tasks, wide, branch_source, narrow, bodies) if row.group != group]
    own = _entry_group(group, entry)
    mine = group_claim(own, bodies, wanted), group, _own_issues(own)
    waiting, meets = [], MODES[mode]
    for each in ready:
        theirs = (
            group_claim(each, bodies, kept_claims.get(each.id, frozenset()), each.id in kept_claims),
            each.id,
            _own_issues(each))
        if meets(*theirs, *mine) and not any(meets(*theirs, *other) for other in others):
            waiting.append(each.id)
    if waiting:
        return [f"yield: {', '.join(waiting)}"]
    record = tree / PART_RECORD
    record.parent.mkdir(parents=True, exist_ok=True)
    _write(
        record,
        json.dumps(
            {
                "branch": branch,
                "head": git(tree, "rev-parse", "HEAD").strip(),
                "body": _body_digest(tree),
                "paths": sorted(wanted)},
            indent=2) + "\n")
    return []


def _parts_started(root, entries):
    """{group id: the merged head its later part started from} for each group at work, as its worktree records it."""
    found = {}
    for gid, entry in entries.items():
        if isinstance(entry, dict) and entry.get("status") in ACTIVE and _path_text(entry.get("worktree")):
            record = _part_record(Path(root) / entry["worktree"], entry.get("branch"))
            if record is not None:
                found[gid] = record["head"]
    return found


def _rests(state, candidates):
    """{group id: times passed over} for each of `candidates` holding an issue a merged group of this run landed a part
    of, the count `wake` keeps by issue."""
    passed = state.get("passed_over") if isinstance(state.get("passed_over"), dict) else {}
    landed = {int(key[1:]) for entry in state.get("groups", {}).values() if entry.get("status") == "done"
              for key in _parts(entry.get("decisions")) if key in (entry.get("keys") or [])}
    counts = {g.id: [passed.get(str(n)) for n in _own_issues(g) & landed] for g in candidates}
    return {gid: max(n if _number(n) else 0 for n in found) for gid, found in counts.items() if found}


# In `speed` a long issue is split into parts, an issue of its own each, which run side by side
# (docs/commands/dispatch.md, *A long issue split*). Long is this many paths named in this many words: a fifth of the
# 322 issues this repository's nights had read by 2026-12-24.
LONG_PATHS = 4
LONG_WORDS = 400
# The most parts of one issue: each costs a session, a review and a CI run of its own.
SPLIT_PARTS = 4
SPLIT_KEYS = {"title", "body", "paths"}
# The fixed last line `gh-issue-create.sh` asks of each route a part is filed under.
SPLIT_TRAILERS = {
    "hand": "Filed by hand rather than by a sweep: no second auditor verified it at filing.",
    "request": "Filed by hand as a requested change, not a finding: nothing was verified at filing."}
SPLIT_SHORT = "its split was cut short, and it waits to be run again"
WHOLE_LANDED = "every part of it landed, and it waits to be closed"


def _split_records(root):
    """{issue: the record of its split} over the runs of this checkout, the latest run's where two hold one: a
    null there says nothing was filed, whatever an earlier run left."""
    found = {}
    for state in _run_states(root):
        for number, split in (state["splits"].items() if isinstance(state.get("splits"), dict) else ()):
            if number.isdecimal() and split is None:
                found.pop(int(number), None)
            elif number.isdecimal() and isinstance(split, dict) and _numbers_list(split.get("parts")):
                found[int(number)] = split
    return found


def _splits(records):
    """{issue: its parts' numbers} for each split of `records` whose parts have their rows."""
    return {number: split["parts"] for number, split in records.items() if split.get("placed") is True}


def cut_short(records, group):
    """The issues of `group` whose split filed parts, or may have, and gave them no rows. Launched whole, the group
    would do the work of those parts, so `wake` holds it and `tasks move` refuses it."""
    return sorted(n for n in _own_issues(group) if n in records and n not in _splits(records))


def whole_landed(root, candidates, ready_map, open_set, splits):
    """{group id: (issue, its parts)} for each ready group of one split issue whose every part a run merged and closed:
    nothing is left of it but its close. A part closed any other way leaves the group to an executor, which looks."""
    def finished(entry, n):
        # `done` too ends a merge that left its issue open, whose rest somebody may have closed undone.
        texts = [" ".join(d.split()) for d in entry.get("decisions") or () if isinstance(d, str)]
        return not any(text.startswith((f"#{n} part landed:", f"#{n} left open:")) for text in texts)
    merged = {n for entry in _run_entries(root) if entry.get("status") == "done" for n in _entry_issues(entry)
              if finished(entry, n)}
    found = {}
    for group in candidates:
        number = group.rows[0].number
        if len(group.rows) == 1 and number in splits and ready_map[group.id][0] and all(
                n in merged and n not in open_set for n in splits[number]):
            found[group.id] = number, splits[number]
    return found


def long_lines(chosen, bodies, open_set, splits):
    """A line for each group of `chosen` that is one long issue, for the dispatcher to split or to launch whole: never a
    `Low findings batch`, an issue split before or a part of one."""
    known = {*splits, *(n for parts in splits.values() for n in parts), *open_set.batches}
    out = []
    for group in chosen:
        row = group.rows[0]
        if len(group.rows) > 1 or row.number in known:
            continue
        text = bodies.get(row.number, "")
        paths, words = len(unshared(issue_paths(row.cells[TASK], text))), len(text.split())
        if paths >= LONG_PATHS and words >= LONG_WORDS:
            out.append(f"long {group.id}: #{row.number} names {paths} paths in {words} words")
    return out


def _split_parts(directory, number, before):
    """The parts `<run>/split-<number>.json` gives: a file, as an issue's text never reaches a shell. A split an earlier
    run cut short, `before`, is read from that run where this one has written none; the run read from comes second."""
    path = Path(directory) / f"split-{number}.json"
    if before and RUN_NAME.fullmatch(str(before.get("run"))) and not path.is_file():
        path = path.parent.parent / before["run"] / path.name
    try:
        parts = json.loads(_read(path))
    except (OSError, ValueError) as error:
        raise Refusal(f"could not read {path}: {error}") from None
    if not (isinstance(parts, list) and 2 <= len(parts) <= SPLIT_PARTS):
        raise Refusal(f"{path} is not a list of 2 to {SPLIT_PARTS} parts")
    for part in parts:
        if not (isinstance(part, dict) and set(part) == SPLIT_KEYS and _path_text(part["title"])
                and _path_text(part["body"]) and _texts(part["paths"]) and part["paths"]):
            raise Refusal(f"a part of {path} is not an object of {', '.join(sorted(SPLIT_KEYS))}, `paths` a list")
        _one_line(part["title"], "a part's title")
        # Bash drops a NUL on the way to GitHub, so what is filed would not be the text judged here.
        if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", part["title"] + part["body"]):
            raise Refusal(f"a part of {path} holds a control character")
        # One token each: a space, a line break or a backtick in one would write text of its own into the issue.
        unread = [p for p in part["paths"] if not WAITED_PATH.fullmatch(p) or not extract_paths(f"`{p}`")]
        if unread:
            raise Refusal(f"{one_line(', '.join(map(repr, unread)))} in {path} is no path the board reads")
    return parts, path.parent.name


def _split_text(number, part, at, count, trailer):
    # Nothing of its own in backticks: in a text about a migration each such word reads as a table both parts change.
    paths = "\n".join(f"- `{path}`" for path in part["paths"])
    return (f"{part['title'].strip()}\n\nPart {at} of {count} of #{number}, split so that its parts run side by side. "
            f"What #{number} says, its owner's decisions included, holds here. Another part is another pull request's "
            f"work. This one's pull request closes this issue and names #{number} with Refs, never a closing word: "
            f"#{number} closes once every part has landed.\n\n{part['body'].strip()}\n\n## Paths\n\n{paths}\n\n"
            f"{trailer}\n")


def _split_labels(labels):
    """(kind, severity, area, route) a part of an issue with these labels is filed under."""
    kind = next((name for name in ("security", "bug", "test-gap") if name in labels), "enhancement")
    severity = next((name for name in ("critical", "high", "medium", "low") if name in labels), "medium")
    area = next((name for name in ("harness", "code", "documentation") if name in labels), "code")
    if "test" in labels and area != "documentation":
        area += ",test"
    return kind, severity, area, "request" if kind == "enhancement" else "hand"


def _apart(number, row, body, parts, texts, gids):
    """Refuse parts the issue's text does not keep apart: a path it does not name, one it names that no part holds, or
    two parts sure to clash, which `wake` would launch one after the other."""
    named = issue_paths(row.cells[TASK], body)
    wanted = [{_normalise(path) for path in part["paths"]} for part in parts]

    def within(path, q):
        return f"/{q}/" in f"/{path}/"
    strange = sorted(path for paths in wanted for path in paths if not any(within(path, q) for q in named))
    if strange:
        raise Refusal(f"#{number}'s text does not name {', '.join(strange)}, so it does not allow that part")
    missed = sorted(q for q in unshared(named) if not any(within(path, q) for paths in wanted for path in paths))
    if missed:
        raise Refusal(f"#{number} names {', '.join(missed)}, which no part holds")
    claims = []
    for at, (part, text, gid) in enumerate(zip(parts, texts, gids), 1):
        cells = ("1", gid, str(at), "a part", "none", "none", row.cells[MODEL], row.cells[CONFLICTS])
        claims.append((
            group_claim(Group(gid, 1, (_row("Remaining", _line(cells, "")),), row.cells[MODEL]), {at: text}),
            gid,
            {at}))
    for at, one in enumerate(claims):
        for other, two in enumerate(claims[at + 1:], at + 1):
            if clashes(*one, *two):
                both = ", ".join(sorted(one[0].names & two[0].names))
                raise Refusal(f"parts {at + 1} and {other + 1} of #{number} are sure to clash"
                              + (f": both name {both}" if both else ""))


def _note_split(directory, number, split):
    """Record how far the split of `number` got, or with None that it filed nothing."""
    with state_lock(directory):
        state = load_state(directory)
        splits = dict(state["splits"]) if isinstance(state.get("splits"), dict) else {}
        state["splits"] = {**splits, str(number): split}
        save_state(directory, state)


def split_placed(directory, number):
    """Record that the parts of `number` have their rows, which is what ends its split."""
    _note_split(directory, number, {**load_state(directory)["splits"][str(number)], "placed": True})


def split_issue(root, run, number, tasks_path, today, body_source, open_source, owned_source, branch_source):
    """File each part of issue `number` as an issue of its own and return (issue, title, labels) for each, for
    `split_rows`. What is filed is kept in state.json as it is filed, so a split cut short goes on where it stopped."""
    import issue_filing
    directory = run_dir(root, run)
    state = load_state(directory)
    records = _split_records(root)
    before = records.get(number)
    # One cut short is finished in either mode, since its issue launches nothing until it is.
    if mode_of(state) != "speed" and before is None:
        raise Refusal(f"{run} runs in economy, which keeps an issue in one group")
    candidates = groups(parse_tasks(_read_or_refuse(tasks_path)))
    group = next((g for g in candidates if number in _own_issues(g)), None)
    if group is None or len(group.rows) > 1:
        raise Refusal(f"#{number} has no group of its own in Remaining")
    listed = OpenIssues.of(open_source())
    if (number in listed.batches or number in _splits(records)
            or any(number in split["parts"] for split in records.values())):
        raise Refusal(f"#{number} is a low findings batch, a part itself or split before, and is not split")
    ok, why = runnable(group, owned_source(), listed, today)
    if not ok:
        raise Refusal(f"{group.id} is not ready: {why}")
    if _going_on(root, run, [group], listed, body_source, branch_source):
        raise Refusal(f"{group.id}'s work is on a branch already, so it goes on whole")
    row, (parts, source) = group.rows[0], _split_parts(directory, number, before)
    labels = listed.labels.get(number) or _row_labels(row)
    kind, severity, area, route = _split_labels(labels)
    texts = [_split_text(number, part, at, len(parts), SPLIT_TRAILERS[route]) for at, part in enumerate(parts, 1)]
    if any(_decisions(text) for text in texts):
        # Read from the whole text as it is filed, since what comes before a section decides whether it is one.
        raise Refusal(f"split-{number}.json records an owner's decision, which only the owner gives")
    _apart(
        number,
        row,
        body_source(number),
        parts,
        texts,
        fresh_groups(parse_tasks(_read_or_refuse(tasks_path)), group.id[0], len(parts), state.get("groups", {})))
    digests = [issue_filing.digest(text) for text in texts]
    filed = list(before["parts"]) if before else []
    if filed and before.get("texts") != digests[:len(filed)]:
        raise Refusal(f"parts of #{number} are filed as {_issues_text(filed)}, and split-{number}.json changed since")
    # The one a filing cut short may have left on GitHub, whose number nothing here holds.
    unsure = len(filed) if before else None

    def note():
        _note_split(directory, number, {"run": source, "parts": filed, "texts": digests[:len(filed)]})
    note()
    for at in range(len(filed), len(parts)):
        found = issue_filing.open_titled(root, texts[at]) if at == unsure else None
        if found is None:
            try:
                found = issue_filing.create(
                    Path(root),
                    _own_slug(Path(root)),
                    texts[at],
                    kind,
                    severity,
                    area,
                    route)[0]
            except issue_filing.NotFiled:
                if not filed:
                    # Nothing reached GitHub, so there is no split to finish and the issue may launch whole.
                    _note_split(directory, number, None)
                raise
        filed.append(found)
        note()
        _note_placed(directory, found)
    cell = ", ".join((kind, severity, *area.split(",")))
    return [(issue, part["title"], cell) for issue, part in zip(filed, parts)]


def running_holds(root, directory, tasks, bodies, branch_source):
    """{group id: (claim, its issues)} for each running group, the rows the run recorded included, for `board`."""
    running, claims = running_claims(root, directory, tasks, bodies, branch_source)[:2]
    return {g.id: (claims[g.id], _own_issues(g)) for g in running}


def _ignored(tree, paths):
    """Those of `paths` git ignores in `tree`, whose edits `git status` never names. Where git cannot say, none, which
    holds a group rather than resume it."""
    exe = path_which("git")
    if not paths or not exe:
        return set()
    code, out, _ = _child([exe, "-c", "core.quotePath=false", "check-ignore", "--", *sorted(paths)], tree)
    return set(out.splitlines()) if code == 0 else set()


def _spelled_paths(tree, paths):
    """Refuse a path of `paths` that `git status` could never name as it is spelled: a directory, whose files it names,
    or a name another case of which is on the disk."""
    for path in _inside(tree, paths):
        here = Path(os.path.realpath(tree))
        if (here / path).is_dir():
            raise Refusal(f"{path} is a directory; --paths takes each file the script edits")
        for name in path.split("/"):
            # A name the file system finds and its directory does not list is found by another case alone.
            if os.path.lexists(here / name) and name not in os.listdir(here):
                raise Refusal(f"{path} is spelled in another case than the file on the disk")
            here /= name


def _tree_paths(tree, paths):
    """Those of `paths` inside `tree` that `git status` names once edited: a script may edit a file no checkout holds,
    or one git ignores."""
    found = _inside(tree, paths)
    return found - _ignored(tree, found)


def _inside(tree, paths):
    top, found = os.path.realpath(tree), set()
    for path in paths:
        # A relative path is read from the tree as it is spelled; only an absolute one can reach it through a link.
        full = (os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)) if os.path.isabs(path)
                else os.path.join(top, path))
        try:
            relative = os.path.relpath(full, top).replace(os.sep, "/")
        except ValueError:
            # Another drive, on Windows.
            continue
        if relative.split("/")[0] != os.pardir:
            found.add(relative)
    return found


def _receipt_lines(tree, receipt):
    return _bounded_text(Path(tree) / receipt).rstrip("\r\n").splitlines()


def _applied_early(tree, data):
    """Refuse a receipt that reads applied before the hand-back is recorded, where the script edits nothing git names in `tree`:
    an edit there comes after the executor's exit by itself, but for such a script the receipt is the only sign, and
    one the executor wrote, or an earlier hand-back left, would resume the group with nobody having run anything."""
    receipt = data["receipt"]
    if _tree_paths(tree, data["paths"]):
        return
    try:
        lines = _receipt_lines(tree, receipt)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as error:
        raise Refusal(f"{receipt} could not be read: {one_line(error, 200)}") from None
    if lines and lines[-1] == APPLIED:
        raise Refusal(f"{receipt} already reads {APPLIED}, so it cannot show the owner ran {data['script']}, which "
                      "edits nothing in this worktree that git names; remove it")


def _resume_fields(data, keys=RESUME_KEYS, name=RESUME_RECORD):
    if not isinstance(data, dict) or sorted(data) != sorted(keys):
        raise Refusal(f"{name} does not hold exactly {', '.join(keys)}")
    script = data["script"]
    checks = (
        (isinstance(data["group"], str) and ROW_GROUP.fullmatch(data["group"]), "group is not a group id"),
        (
            isinstance(data["issues"], list) and data["issues"] and all(_number(n) for n in data["issues"]),
            "issues is not a list of issues"),
        (isinstance(data["branch"], str) and BRANCH_NAME.fullmatch(data["branch"]), "branch is not a branch name"),
        (isinstance(data["head"], str) and OID.fullmatch(data["head"]), "head is not a whole oid"),
        (
            isinstance(script, str) and HANDOFF_SCRIPT.fullmatch(script) and ".." not in script,
            f"script is not a file under {HANDOFF}"),
        (data["receipt"] == f"{script}.receipt", "receipt is not the script's name with .receipt"),
        # None for a script that edits no file, as a command run for the owner may: its receipt is the only sign.
        (
            isinstance(data["paths"], list)
            and all(isinstance(p, str) and p.strip() and not p.startswith(f"{HANDOFF}/") for p in data["paths"]),
            f"paths is not a list of the paths the script edits outside {HANDOFF}"),
    )
    for ok, why in checks:
        if not ok:
            raise Refusal(f"{name}'s {why}")
    return data


def write_resume_record(tree, group, script, issues, paths, edits=True):
    """`handoff`: the executor's resume.json, its branch, head and receipt read or derived here, never typed.

    A record `_resume_fields` refuses, a script that is not there or does not spell out its own receipt alone, and
    a tree not clean outside HANDOFF are refused while the executor can still mend them, not after it exits.
    """
    script = script.replace("\\", "/")
    if "/" not in script:
        script = f"{HANDOFF}/{script}"
    data = {
        "group": group,
        "issues": issues,
        "branch": git(tree, "branch", "--show-current").strip(),
        "head": git(tree, "rev-parse", "HEAD").strip(),
        "script": script,
        "receipt": f"{script}.receipt",
        "paths": paths}
    _resume_fields(data, name="the record")
    _spelled_paths(tree, paths)
    _script_checks(tree, script, edits)
    changed = _changed_paths(tree)
    if changed:
        raise Refusal(f"the tree is not clean: {one_line(', '.join(sorted(changed)), 200)}; commit everything "
                      f"outside {HANDOFF}/ first")
    _applied_early(tree, data)
    _write(Path(tree) / RESUME_RECORD, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return data


# A line that is not a comment testing an anchor, and one naming whether the edit is already made.
ANCHOR_WORD = re.compile(r"anchor", re.IGNORECASE)
TEST_WORD = re.compile(r"\b(?:if|elif|while|assert|grep|unless)\b|\[\[")
ALREADY_WORD = re.compile(r"already", re.IGNORECASE)
# A pull request description written past `gh-pr-body.sh`, whose check of the Touch set grammar a `gh api` write skips.
# Read over one call, its continued lines joined, up to the line's end, a shell's `;`, `&` or `|`, or the `]` closing
# one argument list, so a list of calls is not read as one; a subscript's `[...]` inside it, one more nested in that
# included, is part of the call.
_CALL = r"(?:[^\n;&|\[\]]|\[(?:[^\n\[\]]|\[[^\n\[\]]*\])*\])*"
BODY_WRITE = re.compile(rf"\bgh\W+pr\W+edit\b{_CALL}--body\b|\bpulls/{_CALL}\bbody=|\bbody={_CALL}\bpulls/")
# A line a call goes on past: a shell's `\`, or a list or call left open by a comma or bracket.
CONTINUED = ("\\", ",", "(", "[", "{")


# A shell block's keywords: its body is read by them, since a shell script's indentation says nothing. A quoted
# string or a trailing comment holds none.
SHELL_BLOCK = re.compile(r"\b(?:then|do|fi|done)\b")
SHELL_QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"|(?:^|\s)#.*")


def _shell_opener(code, i):
    """The line opening the shell `then` or `do` block that holds code line `i`, the lines `\\` continues into it
    joined, or "" where none is open."""
    closed = 0
    for j in range(i - 1, -1, -1):
        for word in reversed(SHELL_BLOCK.findall(SHELL_QUOTED.sub(" ", code[j][1]))):
            if word in ("fi", "done"):
                closed += 1
            elif closed:
                closed -= 1
            else:
                # A bare `then` or `do` on its own line takes its test from the line before.
                k = j - 1 if code[j][1].strip() == word and j else j
                while k > 0 and code[k - 1][1].rstrip().endswith("\\"):
                    k -= 1
                return " ".join(line for _, line in code[k:j + 1])
    return ""


def _tests_already(code, i, shell):
    """Whether code line `i` names `already` on a test line or in the block one opens, read by indentation or by a
    shell's keywords: one naming no test word outside such a block, or under the main guard, tests nothing."""
    line = code[i][1]
    if not ALREADY_WORD.search(line):
        return False
    if TEST_WORD.search(line):
        return True
    depth = len(line) - len(line.lstrip())
    opener = _shell_opener(code, i) if shell else next(
        (up for _, up in reversed(code[:i]) if len(up) - len(up.lstrip()) < depth),
        "")
    return bool(TEST_WORD.search(opener)) and "__name__" not in opener


def _script_checks(tree, script, edits=True):
    """Refuse a hand-back script the resume could never act on, while whoever records it can still mend it."""
    target = Path(tree) / script
    if target.is_symlink() or not target.is_file():
        raise Refusal(f"{script} is not a file in this worktree: write the script first")
    # The dispatcher waits on this receipt, so a script that writes another name holds the group for good. Only a
    # spelled-out name can be read, so a `.receipt` ending none is refused even beside one, in code or in prose.
    receipt = Path(f"{script}.receipt").name
    text = target.read_text(encoding="utf-8", errors="replace")
    spelled = list(RECEIPT_NAME.finditer(text))
    named = {m.group() for m in spelled}
    if named - {receipt}:
        raise Refusal(f"{script} names {', '.join(sorted(named - {receipt}))}, not its receipt {receipt}")
    if receipt not in named:
        raise Refusal(f"{script} does not spell out its receipt's name, {receipt}")
    own = OWN_PATH_RECEIPT.finditer(text) if script.endswith(".sh") else ()
    ends = {m.end() for m in spelled} | {m.end() for m in own}
    built = next((m for m in RECEIPT_TAIL.finditer(text) if m.end() not in ends), None)
    if built:
        line = text.count("\n", 0, built.start()) + 1
        raise Refusal(f"{script}'s line {line} has a .receipt ending no spelled name: "
                      f"{one_line(text.split(chr(10))[line - 1].strip(), 80)!r}; spell out {receipt}, not one in code")
    if not edits:
        return
    code = [(n, line) for n, line in enumerate(text.split("\n"), 1)
            if line.strip() and not line.lstrip().startswith("#")]
    # An anchor tested first misses once any route has made the edit, so the script can never write applied again.
    anchor = next((n for n, line in code if ANCHOR_WORD.search(line) and TEST_WORD.search(line)), None)
    shell = script.endswith(".sh")
    already = next((n for i, (n, line) in enumerate(code) if _tests_already(code, i, shell)), None)
    if anchor is not None and (already is None or already > anchor):
        raise Refusal(f"{script}'s line {anchor} tests an anchor before any line tests whether the edit is already "
                      f"made: test that first, so a rerun after any route to the same end writes {APPLIED}")
    calls = "".join(line.rstrip().removesuffix("\\") + (" " if line.rstrip().endswith(CONTINUED) else "\n")
                    for _, line in code)
    if BODY_WRITE.search(calls) and "gh-pr-body.sh" not in text:
        raise Refusal(f"{script} writes a pull request's body past gh-pr-body.sh, which checks the Touch set's "
                      "grammar: hand the body to gh-pr-body.sh")


def replace_handback(root, worktree, script, paths):
    """`replace`: a corrected script recorded against `worktree`'s hand-back whose script failed, with its own digest,
    receipt and paths, so its `applied` receipt lifts the hold as the original's would. Run in the main checkout; its
    run is the owner's answer. A failed script edits nothing, so the tree must be clean at the hand-back's head."""
    # The record is the dispatcher's, as `tasks --run` says: an executor's `--root` could name the main checkout.
    if DISPATCHED in os.environ:
        raise Refusal("a /dispatch executor replaces no hand-back: the dispatcher alone writes handbacks.json")
    worktree = _slash(worktree)
    store = _handbacks(root)
    if worktree not in store:
        raise Refusal(f"{HANDBACKS} records no hand-back for {worktree}")
    data = _resume_fields(store[worktree], HANDBACK_KEYS, f"{HANDBACKS}'s {worktree}")
    if not (isinstance(data["sha256"], str) and SHA256.fullmatch(data["sha256"]) and _rows_field(data["rows"])):
        raise Refusal(f"{HANDBACKS}'s {worktree} has no script digest or rows")
    _returned_by(root, worktree, data)
    tree, old = Path(root) / worktree, data["script"]
    try:
        lines = _receipt_lines(tree, data["receipt"])
    except (OSError, ValueError):
        raise Refusal(f"no {data['receipt']}: the owner has not run {old}, so it has not failed") from None
    verdict = lines[-1] if lines else ""
    if verdict != "failed":
        raise Refusal(f"{data['receipt']}'s last line is {one_line(verdict, 60)!r}: only a script that failed is "
                      "replaced")
    script = script.replace("\\", "/").removeprefix(f"{worktree}/")
    if "/" not in script:
        script = f"{HANDOFF}/{script}"
    if script == old:
        raise Refusal(f"{script} is the recorded script; a replacement is another file beside it")
    new = {
        **data,
        "script": script,
        "receipt": f"{script}.receipt",
        "paths": sorted(set(data["paths"] if paths is None else paths))}
    _resume_fields({key: new[key] for key in RESUME_KEYS}, name="the replacement")
    _spelled_paths(tree, new["paths"])
    _script_checks(tree, script)
    _worktree_on(root, worktree, data["branch"])
    at = git(tree, "rev-parse", "HEAD").strip()
    if at != data["head"]:
        raise Refusal(f"{worktree} is at {one_line(at, 60)}, not the hand-back's {data['head']}")
    changed = _changed_paths(tree)
    if changed:
        raise Refusal(f"{worktree} is not clean: {one_line(', '.join(sorted(changed)), 200)}; {old} failed, so "
                      "it edited nothing, and an edit made since is no replacement's")
    _applied_early(tree, new)
    _change_handback(root, worktree, {**new, "sha256": _sha256(tree / script)}, was=store[worktree])
    return f"resume replaced {data['group']}: {script} for {old} in {worktree}"


# The width the hand-back's reason names the commands at, together, and so the most the script runs: more would run
# text the owner was never shown, and is handed back without a script.
VERDICT_COMMAND_CAP = 200


def reason_text(entry):
    """A group's reason on one line: whole where it names a verdict script's commands, cut at the usual width else."""
    reason = entry.get("reason") or "no reason recorded"
    return one_line(reason, len(str(reason))) if entry.get("verdict_sha256") else one_line(reason)


def verdict_name(gid):
    return f"{HANDOFF}/verdict-{gid.lower()}.sh"


def verdict_script(tree, gid, issues, commands):
    """The script `result` writes for the commands an executor ended asking the owner to run, with its resume record,
    so `tasks back` records the hand-back and the conductor asks the owner it as a script question.

    What it edits nobody can name, so its record names no path; a Refusal leaves the hand-back without one."""
    # Each command runs as exactly the text the reason shows: one printable line, the lot no longer than it is shown at.
    if any(not command.isprintable() or one_line(command) != command for command in commands) or len(
            "; ".join(commands)) > VERDICT_COMMAND_CAP:
        raise Refusal(f"a command is not one line of printable text, single-spaced, or the commands run over "
                      f"{VERDICT_COMMAND_CAP} characters together, the reason's whole naming of them")
    script = verdict_name(gid)
    record = Path(tree) / RESUME_RECORD
    if os.path.lexists(record):
        try:
            earlier = json.loads(_bounded_text(record)).get("script")
        except (OSError, ValueError, AttributeError, Refusal, RecursionError):
            earlier = None
        # Only the dispatcher's own earlier record of this script is replaced, with the receipt its run left.
        if earlier != script:
            raise Refusal(f"{RESUME_RECORD} is there already, the executor's own")
        (Path(tree) / f"{script}.receipt").unlink(missing_ok=True)
    # A child bash each, so a command's `cd` moves neither the next one nor the receipt; quoted, so its text is data
    # that no `)` or `;` in it can carry out of the `|| failed` framing.
    steps = "".join(f'  "$BASH" -c {shlex.quote(command)} || {{ verdict=failed; break; }}\n' for command in commands)
    text = ("#!/usr/bin/env bash\n"
            f"# Group {gid}'s executor wrote no result and ended its turn asking the owner to run what follows, in\n"
            "# order, each only after the one before it passed; the dispatcher wrote it from that last message.\n"
            'cd "$(dirname "$0")/../.." || exit 1\n'
            "head=$(git rev-parse HEAD) || exit 1\n"
            "verdict=applied\n"
            f"for once in 1; do\n{steps}done\n"
            f"printf 'head %s\\n%s\\n' \"$head\" \"$verdict\" > {script}.receipt || exit 1\n"
            '[ "$verdict" = applied ]\n')
    path = Path(tree) / script
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, text)
    try:
        # The owner's own commands, which no text check of a script written by hand may refuse.
        write_resume_record(tree, gid, script, issues, [], edits=False)
    except Refusal:
        # The script is gone, so no record may still name it: `tasks back` would record an earlier ending.
        path.unlink(missing_ok=True)
        record.unlink(missing_ok=True)
        raise
    return script


def _regular(path, cap):
    """At most `cap` + 1 bytes of `path`, an executor's file: a file that is itself a link, a FIFO, a device or
    anything but a regular file is refused unopened or unread. A linked directory above it is still followed."""
    name = Path(path).name
    if Path(path).is_symlink():
        raise Refusal(f"{name} is a link, which the dispatcher does not read through")
    # O_NONBLOCK opens a FIFO without waiting on a writer, so fstat can refuse it; O_NOFOLLOW, where the host has it,
    # also refuses a link swapped in after the check above.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        handle = os.open(path, flags)
    except FileNotFoundError:
        raise
    except OSError as error:
        raise Refusal(f"could not open {name}: {one_line(error, 200)}") from None
    try:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            raise Refusal(f"{name} is not a regular file")
        chunks, left = [], cap + 1
        while left > 0:
            chunk = os.read(handle, min(left, 1 << 16))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(handle)


def _bounded_text(path, cap=RESULT_CAP):
    raw = _regular(path, cap)
    if len(raw) > cap:
        raise Refusal(f"{Path(path).name} is larger than {cap} bytes")
    return raw.decode("utf-8")


def _sha256(path):
    try:
        raw = _regular(path, RESULT_CAP)
    except OSError as error:
        raise Refusal(f"could not read {Path(path).name}: {one_line(error, 200)}") from None
    if len(raw) > RESULT_CAP:
        raise Refusal(f"{Path(path).name} is larger than {RESULT_CAP} bytes")
    return hashlib.sha256(raw).hexdigest()


def _handbacks(root):
    path = Path(root) / HANDBACKS
    if not path.is_file():
        return {}
    try:
        store = json.loads(_read(path))
    except (OSError, ValueError) as error:
        raise Refusal(f"{HANDBACKS} could not be read: {one_line(error, 200)}") from None
    if not isinstance(store, dict):
        raise Refusal(f"{HANDBACKS} is not an object keyed by worktree")
    return store


def _handbacks_lock(root):
    """Hold the store for one load-modify-save: every night's own state lock is another file, and the owner's `replace`
    holds none. Taken inside a run's state lock or alone, never the other way round."""
    return state_lock((Path(root) / HANDBACKS).parent)


def _change_handback(root, worktree, record, was=None):
    """Write `record` as `worktree`'s in the store as it is now, or drop its record for None, leaving every other's
    alone. With `was`, refused where the store no longer holds that."""
    with _handbacks_lock(root):
        store = _handbacks(root)
        if was is not None and store.get(worktree) != was:
            raise Refusal(f"{HANDBACKS}'s {worktree} changed meanwhile; nothing was written")
        if record is None and worktree not in store:
            return
        store.pop(worktree, None)
        _save_handbacks(root, store if record is None else {**store, worktree: record})


def _save_handbacks(root, store):
    path = Path(root) / HANDBACKS
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, json.dumps(store, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def _returned_rows(entry, gid, text):
    """{key: *Depends on* as `tasks back` marked it in `text`, and before} for each row it returned."""
    # A resumed launch moved rows already marked, so their cell before is the one the lift left at that launch.
    carried = entry.get("restored") if isinstance(entry.get("restored"), dict) else {}
    before = {r.key: carried.get(r.key) if isinstance(carried.get(r.key), str) else r.cells[DEPENDS]
              for r in (_row("Remaining", line) for line in _field(entry, gid, "rows", _texts))}
    after = {r.key: r.cells[DEPENDS] for r in parse_tasks(text).remaining if r.key in before}
    if set(after) != set(before):
        raise Refusal("Remaining does not hold every row the back returned")
    return {key: {"marked": after[key], "before": before[key]} for key in sorted(before)}


def record_stop(directory, gid, text):
    """Keep, with a stop for a check alone, its rows as `tasks back` wrote them in `text` and as they were before: a
    later launch lifts that mark and no edit made since. A group that ended otherwise has nothing to keep."""
    with state_lock(directory):
        state = load_state(directory)
        entry = _entry(state, gid)
        if isinstance(entry.get("checks_stop"), dict):
            entry["checks_stop"]["rows"] = _returned_rows(entry, gid, text)
            save_state(directory, state)


def record_handback(root, run, gid, entry, text):
    """`tasks back`'s record of a hand-back the executor left a script for, as a line to print, or None.

    The worktree, branch and issues come from state.json; resume.json adds the head, script and paths, recorded only
    from a clean tree at that head, so every edit a resume later finds came after the executor exited.
    """
    worktree, branch = entry.get("worktree"), entry.get("branch")
    if not isinstance(worktree, str) or not isinstance(branch, str):
        return None
    tree = Path(root) / worktree
    try:
        # An earlier record goes first, so a back that records nothing new leaves nothing old to resume on.
        _change_handback(root, _slash(worktree), None)
        if not os.path.lexists(tree / RESUME_RECORD):
            return None
        try:
            data = _resume_fields(json.loads(_bounded_text(tree / RESUME_RECORD)))
        except (OSError, ValueError, RecursionError) as error:
            raise Refusal(f"{RESUME_RECORD} could not be read: {one_line(error, 200)}") from None
        issues = sorted(_field(entry, gid, "issues", _numbers_list))
        if data["branch"] != branch or sorted(set(data["issues"])) != issues:
            raise Refusal(f"{RESUME_RECORD} names {data['branch']} for {data['issues']}, not this run's {branch} "
                          f"for {issues}")
        # A record naming no path resumes on whatever the tree then holds, so only the script `result` wrote for this
        # group may make one, as state.json, the dispatcher's alone, records its digest; never a record by hand.
        if not data["paths"] and (data["script"] != verdict_name(gid)
                                  or entry.get("verdict_sha256") != _sha256(tree / data["script"])):
            raise Refusal(f"{RESUME_RECORD} names no path, which only the {verdict_name(gid)} this run wrote may")
        _worktree_on(root, worktree, branch)
        at = git(tree, "rev-parse", "HEAD").strip()
        if at != data["head"]:
            raise Refusal(f"{worktree} is at {one_line(at, 60)}, not the recorded head {data['head']}")
        changed = _changed_paths(tree)
        if changed:
            raise Refusal(f"{worktree} is not clean: {one_line(', '.join(sorted(changed)), 200)}")
        _applied_early(tree, data)
        rows = _returned_rows(entry, gid, text)
        record = {
            "run": run,
            "group": gid,
            "issues": issues,
            "branch": branch,
            "head": data["head"],
            "script": data["script"],
            "receipt": data["receipt"],
            "paths": sorted(set(data["paths"])),
            "sha256": _sha256(tree / data["script"]),
            "rows": rows}
        _change_handback(root, _slash(worktree), record)
    except Refusal as why:
        return f"resume not recorded {gid}: {why}"
    return f"resume recorded {gid}: {data['script']} in {worktree}"


def _rows_field(rows):
    return isinstance(rows, dict) and bool(rows) and all(
        isinstance(key, str) and isinstance(cells, dict) and sorted(cells) == ["before", "marked"]
        and all(isinstance(cell, str) for cell in cells.values()) for key, cells in rows.items())


def _sent_from(entry, worktree, data):
    return (isinstance(entry, dict) and _slash(entry.get("worktree") or "") == worktree
            and entry.get("branch") == data["branch"] and sorted(entry.get("issues") or []) == sorted(data["issues"]))


def _returned_by(root, worktree, data):
    """Refuse a record its own run's state does not bear out: that run sent this group back from this worktree, as
    its entry says, or as the snapshot a later move of the group in that run kept."""
    run, gid = data["run"], data["group"]
    try:
        entry = load_state(run_dir(root, run if isinstance(run, str) else "")).get("groups", {}).get(gid)
    except Refusal as why:
        raise Refusal(f"its run cannot be read: {why}") from None
    returned = isinstance(entry, dict) and entry.get("status") == "returned" and _sent_from(entry, worktree, data)
    if not returned and not (isinstance(entry, dict) and _sent_from(entry.get("sent_back"), worktree, data)):
        raise Refusal(f"run {run} does not record {gid} sent back from {worktree} on {data['branch']}")


def read_resume(root, worktree, record):
    """The recorded hand-back of `worktree`, once its receipt reads applied and the tree holds exactly its edits there,
    or whatever it holds for a record naming no path. Every miss is a Refusal naming it, which keeps the group held:
    the receipt's word is the owner's, the record's head and paths are what the script was written against, and the
    tree must still be what both describe."""
    data = _resume_fields(record, HANDBACK_KEYS, f"{HANDBACKS}'s {worktree}")
    if not (isinstance(data["sha256"], str) and SHA256.fullmatch(data["sha256"]) and _rows_field(data["rows"])):
        raise Refusal(f"{HANDBACKS}'s {worktree} has no script digest or rows")
    _returned_by(root, worktree, data)
    tree = Path(root) / worktree
    head, script, receipt = data["head"], data["script"], data["receipt"]
    try:
        lines = _receipt_lines(tree, receipt)
    except (OSError, ValueError):
        raise Refusal(f"no {receipt}: the owner has not run {script}") from None
    verdict = lines[-1] if lines else ""
    if verdict != APPLIED:
        # A script that failed is answered by a corrected one beside it, which `replace` records.
        mend = f"; dispatch_board.py replace {worktree} <script> records a corrected one" if verdict == "failed" else ""
        raise Refusal(f"{receipt}'s last line is {one_line(verdict, 60)!r}, not {APPLIED}{mend}")
    recorded = {m.group(1) for m in (RECEIPT_HEAD.fullmatch(line.strip()) for line in lines) if m}
    if recorded != {head}:
        raise Refusal(f"{receipt} does not record the head {head} the hand-back left")
    if _sha256(tree / script) != data["sha256"]:
        raise Refusal(f"{script} is not the script the hand-back recorded")
    _worktree_on(root, worktree, data["branch"])
    at = git(tree, "rev-parse", "HEAD").strip()
    if at != head:
        raise Refusal(f"{worktree} is at {one_line(at, 60)}, not the hand-back's {head}")
    changed, paths = _changed_paths(tree), _tree_paths(tree, data["paths"])
    # No path at all is a command's script, whose edits nobody could name: `tasks back` records one only for the
    # dispatcher's own verdict script, and `replace` only as the owner runs it. `tasks back` saw the tree clean, so
    # whatever it holds now came after the executor exited, and the resumed session commits it.
    if not data["paths"]:
        return Resumed(worktree, data["branch"], script, frozenset(data["issues"]), data["rows"], not changed)
    if changed and not paths:
        raise Refusal(f"{worktree} changes {', '.join(sorted(changed))}, though {script} edits nothing in it "
                      "that git names")
    if changed != paths:
        raise Refusal(f"{worktree} changes {', '.join(sorted(changed)) or 'nothing'}, not exactly the script's "
                      f"{', '.join(sorted(paths))}")
    return Resumed(worktree, data["branch"], script, frozenset(data["issues"]), data["rows"], not paths)


def _gone(path):
    # Only a path the file system says is not there: one it could not look at may still hold the owner's edits.
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def gone_records(root, drop):
    """A line for each record whose worktree is gone, which nothing could resume or spend, the store losing it too
    where `drop` says so. A store that cannot be read is `resumes`' line."""
    try:
        store = _handbacks(root)
    except Refusal:
        return []
    gone = sorted(worktree for worktree in store if _gone(Path(root) / worktree))
    if not gone or not drop:
        return [f"resume held {worktree}: its worktree is gone; board --run drops its record" for worktree in gone]
    try:
        with _handbacks_lock(root):
            _save_handbacks(root, {each: record for each, record in _handbacks(root).items() if each not in gone})
    except (OSError, Refusal) as why:
        return [f"resume held {worktree}: its worktree is gone and its record was not dropped: {one_line(why, 200)}"
                for worktree in gone]
    return [f"resume dropped {worktree}: its worktree is gone, so its record is too" for worktree in gone]


def resumes(root, candidates):
    """Each Remaining group an owner's applied script resumes, by id, and a `resume held` line for every other
    recorded hand-back, saying why it holds, but for one whose worktree is gone, which `gone_records` names."""
    found, holds = {}, []
    try:
        store = {worktree: record for worktree, record in _handbacks(root).items() if not _gone(Path(root) / worktree)}
    except Refusal as why:
        return found, [f"resume held: {why}"]
    for worktree, record in sorted(store.items()):
        try:
            resumed = read_resume(root, worktree, record)
        except Refusal as why:
            holds.append(f"resume held {worktree}: {why}")
            continue
        named = ", ".join(f"#{n}" for n in sorted(resumed.issues))
        group = next((g for g in candidates if _own_issues(g) == set(resumed.issues)), None)
        if group is None:
            holds.append(f"resume held {worktree}: no group in Remaining holds exactly {named}")
        elif group.id in found:
            holds.append(f"resume held {worktree}: {found[group.id].worktree} already resumes {group.id}")
        else:
            cells = {row.key: _lifted(resumed.rows.get(row.key, {}), row.cells[DEPENDS]) for row in group.rows}
            found[group.id] = replace(resumed, cells=cells)
    return found, holds


def _lifted(cells, current):
    """*Depends on* with the owner's script answering what `tasks back` asked: the cell before the back while the row
    reads as the back wrote it; once someone has edited it, their cell, less only the `sent back under --berserk`
    words, so any `OWNER` the edit left stands and an answer that removed one is kept."""
    if current == cells.get("marked"):
        return cells.get("before", current)
    if SENT_BACK in cells.get("marked", "") and SENT_BACK not in cells.get("before", ""):
        return _without_sent_back(current)
    return current


def _without_sent_back(cell):
    return _unmarked(cell, re.escape(SENT_BACK))


def restored(found):
    """Each resumed or approved row's key with *Depends on* as the lift leaves it."""
    return {key: cell for resumed in found.values() for key, cell in resumed.cells.items()}


@dataclass(frozen=True)
class Yielded:
    """A group whose last session gave its seat up, over a claim, the network or a red `main`, and whose worktree holds
    its branch."""
    worktree: str
    branch: str
    # {"holders": [group], "paths": [path]}, as that session named them, ON_NETWORK, `_on_runner`'s or `_on_red`'s.
    waits: dict
    count: int
    # What it claims while it waits beside what its texts name: those paths, and what its branch has made its own.
    claim: frozenset = frozenset()
    # Its rows went back unmarked, so there is no *Depends on* to lift.
    cells: dict = field(default_factory=dict)
    # Why it does not go on yet, though nothing it needs is held: the runner or a red `main` alone.
    held: str | None = None
    # Whether its pull request has only to be merged: it waited for nobody's files, and its tree is the reviewed head.
    lands: bool = False


def yield_waits(decisions):
    """{"holders": …, "paths": …} from the line of a result's `decisions` that says its session yields, or None."""
    for text in (" ".join(d.split()) for d in decisions if isinstance(d, str)):
        found = WAITS_FOR.fullmatch(text)
        waits = {
            "holders": list(dict.fromkeys(found[1].split(", "))),
            "paths": list(dict.fromkeys(map(_normalise, found[2].split(","))))} if found else None
        if _waits_of(waits):
            return waits
    return None


# The wait of a session the network ended: no group holds anything it needs.
ON_NETWORK = {"holders": [], "paths": [], "network": True}


def _on_network(result):
    return isinstance(result, Result) and (result.reason or "").startswith(NETWORK)


def _on_runner(result, at):
    """The wait of a session the runner ended, on its pull request and since `at`; None where it ended otherwise."""
    if not (isinstance(result, Result) and (result.reason or "").startswith(RUNNER) and _number(result.pr)):
        return None
    cause = RUNNER_CAUSE.search(result.reason)
    return {
        "holders": [],
        "paths": [],
        "runner": {"pr": result.pr, "at": at.isoformat(), **({"issue": int(cause[1])} if cause else {})}}


def _runner_of(waits):
    """The pull request, stamp and any cause's issue of a wait on the runner whole in shape, else None."""
    runner = waits.get("runner") if isinstance(waits, dict) else None
    held = (isinstance(runner, dict) and set(waits) == {"holders", "paths", "runner"} and waits["holders"] == []
            and waits["paths"] == [] and _number(runner.get("pr")) and _parse_stamp(runner.get("at"))
            and ("issue" not in runner or _number(runner["issue"])))
    return runner if held else None


def _on_red(result, own):
    """The wait of a session a red `main` alone held, on each issue its `reason` names; None where it ended otherwise, or
    where one is among the group's `own` issues, since the answer to a red cannot wait for its close."""
    if not (isinstance(result, Result) and RED_MAIN.match(result.reason or "")):
        return None
    red = sorted({int(number) for number in RED_MAIN.findall(result.reason)})
    return None if set(red) & set(own) else {"holders": [], "paths": [], "red": red}


def _red_of(waits):
    """The issues of a wait on a red `main` whole in shape, else None."""
    red = waits.get("red") if isinstance(waits, dict) else None
    held = (red and _numbers_list(red) and set(waits) == {"holders", "paths", "red"} and waits["holders"] == []
            and waits["paths"] == [])
    return red if held else None


def _still_red(waits, open_issues):
    """Why a group a red `main` held does not go on yet, or None once each issue it waits on is closed. A red filed since
    is `wake`'s own read to hold it on."""
    red = _red_of(waits)
    return f"{waits_text(waits)}, until it closes" if red and set(red) & open_issues else None


def _red_waits(root, tasks):
    """{issue: the red `main` issues its group waits on} for each group in Remaining whose last session one held."""
    entries, found = _run_entries(root), {}
    for own in map(_own_issues, groups(tasks)):
        sent = _last_sent(entries, own, _yield_of)
        red = _red_of(sent["waits"]) if sent else None
        found.update(dict.fromkeys(own, set(red)) if red else {})
    return found


def _woke_red(waiting, red, held):
    """What a wake held for a red `main`, so that its close is known for news: the `issues` it is, and `held`, {group
    id: what holds the group beside the red, `no slot left` where nothing does}. `waiting` is {group id: the issues} of
    the groups a red ended the last session of, whose overlaps the next wake judges, and `held` the groups held for
    `red`, `main-red-open.sh`'s lines: left out where a line names no issue, since nothing would tell of its close."""
    named = [RED_LINE.fullmatch(text) for text in red]
    held = held if all(named) else {}
    issues = {n for numbers in waiting.values() for n in numbers} | {int(found[1]) for found in named if held}
    return {"issues": sorted(issues), "held": {**dict.fromkeys(waiting, "no slot left"), **held}} if issues else {}


def _red_held(state):
    """(the red `main` issues the last wake held groups for, those groups), both empty where it held none."""
    woke = state.get("woke_red")
    issues, held = (woke.get("issues"), woke.get("held")) if isinstance(woke, dict) else (None, None)
    return (set(issues), sorted(held)) if _numbers_list(issues) and isinstance(held, dict) else (set(), [])


def _all_closed(issues, listed):
    """Whether the issue list holds each of `issues`, one at least, as closed: one it does not hold may be open."""
    return bool(issues) and not issues & listed and (listed.known is None or issues <= listed.known)


def _still_on_runner(root, worktree, waits, open_issues, own):
    """Why a group whose head has spent its reruns does not go on yet, or None. It goes on once a rebase onto
    `origin/main` would give it a head of its own, or its checks are no longer red; launched before, it would only
    read the same red again and spend one of its yields. While its cause's issue is among `open_issues` a new head
    would meet that cause too, so only checks no longer red free it, but for the group whose `own` issue the cause is."""
    runner = _runner_of(waits)
    if runner is None:
        return None
    until = _parse_stamp(runner["at"]) + RUNNER_WAIT
    if now() < until:
        return f"{waits_text(waits)}, until {until.astimezone(now().tzinfo):%H:%M} at least"
    cause = runner.get("issue")
    caused = cause in open_issues and cause not in own
    if not caused and int(git(Path(root) / worktree, "rev-list", "--count", "HEAD..origin/main").strip()):
        return None
    code, out, err = _read_github([git_bash(), ".claude/scripts/pr-checks.sh", str(runner["pr"])], root, child=_child)
    if code in (0, 8):
        return None
    if code == 1 and caused:
        return f"{waits_text(waits)}, until #{cause} closes or its checks are no longer red"
    if code == 1:
        return f"{waits_text(waits)}, whose head is red still with no rerun left, and main has not moved"
    return f"{waits_text(waits)}, whose checks could not be read: {one_line(err or out, 200)}"


def _ends_soon(waits):
    """Whether a wait is one to keep a group's files for: a red `main`, or the runner in the half hour it is given.
    Nobody can say how long a runner stays broken past that, and a night would stand with nothing merging."""
    runner = _runner_of(waits)
    return bool(_red_of(waits) or runner and now() < _parse_stamp(runner["at"]) + RUNNER_WAIT)


def _reviewed_of(record):
    """The pull request and head a group's record says its review ended on, whole in shape, else None."""
    read = record.get("reviewed") if isinstance(record, dict) else None
    return read if isinstance(read, dict) and _number(read.get("pr")) and _oid(read.get("head")) else None


def _reviewed_by(entry, result):
    """{"pr", "head"} where a session left open a pull request whose review has ended, however it ended, or None. One
    launched on a head reviewed before runs no round, and that review stands."""
    if result.outcome == "merged" or entry.get("kind") == "sync":
        return None
    green = entry.get("green") if isinstance(entry.get("green"), dict) else {}
    if result.rounds:
        head = _reviewed_head(result.decisions) if result.review_end else None
    else:
        head = green.get("head") if green.get("pr") == result.pr else None
    return _reviewed_of({"reviewed": {"pr": result.pr, "head": head}})


def _reviewed_heads(entries, own):
    """Each head at which a review of a group of exactly the issues `own` ended, as the runs' records say."""
    found = set()
    for sent in (each for entry in entries for each in (entry, entry.get("sent_back")) if isinstance(each, dict)):
        if _numbers_list(sent.get("issues")) and set(sent["issues"]) == own:
            stop = sent.get("checks_stop") if isinstance(sent.get("checks_stop"), dict) else {}
            found |= {(_reviewed_of(sent) or {}).get("head"), stop.get("head")}
    return found - {None}


def _at_reviewed(root, worktree, sent):
    """Whether the worktree a group was sent back from is clean at the head its review ended on."""
    read = _reviewed_of(sent)
    if read is None:
        return False
    try:
        _bound_to(root, worktree, read["head"], "the reviewed")
    except Refusal:
        return False
    return True


def _waits_of(value):
    """`value` where it is a wait whole in shape, each holder and path checked, else None."""
    holders, paths = (value.get(key) if isinstance(value, dict) else None for key in ("holders", "paths"))
    held = (_texts(holders) and holders and all(re.fullmatch(_HOLDER, holder) for holder in holders)
            and _texts(paths) and 0 < len(paths) <= WAITED_PATHS and all(map(WAITED_PATH.fullmatch, paths)))
    return value if held or value == ON_NETWORK or _runner_of(value) or _red_of(value) else None


def _waited_text(waits):
    return waits_text(waits).replace("waits", "waited", 1)


def waits_text(waits):
    if waits == ON_NETWORK:
        return "waits on the network"
    if _red_of(waits):
        return f"waits on the red main, {_issues_text(waits['red'])}"
    if _runner_of(waits):
        cause = waits["runner"].get("issue")
        return f"waits on the runner for PR #{waits['runner']['pr']}{f' and its cause, #{cause}' if cause else ''}"
    return f"waits for {', '.join(waits['holders'])}: {_plural(len(waits['paths']), 'path')}"


def _yield_of(entry):
    """The yield a group's record holds: its own once it went back on one, or the one its move kept while no launch
    has spent it; else None."""
    own = entry.get("status") == "returned" and entry.get("closed_from") == YIELDED
    sent = entry if own else None if entry.get("launched") else entry.get("sent_back")
    held = (isinstance(sent, dict) and _waits_of(sent.get("waits")) and _path_text(sent.get("worktree"))
            and isinstance(sent.get("branch"), str) and BRANCH_NAME.fullmatch(sent["branch"])
            and _numbers_list(sent.get("issues")))
    return sent if held else None


def _run_states(root):
    """Every run's state, the oldest first; a run that cannot be read is left out."""
    base, found = Path(root) / "artifacts" / "dispatch", []
    for path in sorted(p for p in base.iterdir() if RUN_NAME.fullmatch(p.name)) if base.is_dir() else ():
        with contextlib.suppress(OSError, Refusal):
            found.append(load_state(path))
    return found


def _run_entries(root):
    """Every group every run recorded, the oldest run first."""
    return [e for state in _run_states(root) for e in state.get("groups", {}).values() if isinstance(e, dict)]


def _last_sent(entries, own, sent_of):
    """What `sent_of` finds in the entry of the last launch of any issue of `own`, or None: a later one spends it."""
    last = None
    for entry in entries:
        sent = sent_of(entry)
        if entry.get("kind") == "sync" or not own & set(_entry_issues(entry)):
            continue
        # A group moved again and not launched yet keeps its last launch under `sent_back`.
        moved = entry.get("sent_back") if isinstance(entry.get("sent_back"), dict) else {}
        at = _parse_stamp((sent or entry).get("launched") or moved.get("launched"))
        if at is not None and (last is None or at >= last[0]):
            last = at, sent
    return last[1] if last else None


def yields(root, candidates, branch_source=None, open_issues=frozenset()):
    """(each of `candidates` that goes on where its yielded session stopped, by id, a `yield held` line for each other).

    Read from the runs' state.json, the last launch of any of its issues being the yield, so any later launch spends it.
    A worktree that is gone leaves nothing to go on with, and the group launches as a new one. Without `branch_source`
    the claim is left out, as `launch` needs none. A wait on an issue stands while `open_issues` holds it."""
    entries, found, holds = _run_entries(root), {}, []
    for group in candidates:
        own = _own_issues(group)
        sent = _last_sent(entries, own, _yield_of)
        if sent is None or _gone(Path(root) / sent["worktree"]):
            continue
        worktree, branch = _slash(sent["worktree"]), sent["branch"]
        try:
            if set(sent["issues"]) != own:
                raise Refusal(f"no group in Remaining holds exactly {_issues_text(sorted(sent['issues']))}")
            _worktree_on(root, worktree, branch)
            claim, held, lands = frozenset(sent["waits"]["paths"]), None, False
            if branch_source is not None:
                made = _made_own(Path(root) / worktree, branch, branch_source(branch))
                if made is None:
                    raise Refusal("git cannot read its tree")
                claim |= made
                held = (_still_red(sent["waits"], open_issues)
                        or _still_on_runner(root, worktree, sent["waits"], open_issues, own))
                lands = not sent["waits"]["holders"] and _at_reviewed(root, worktree, sent)
        except Refusal as why:
            holds.append(f"yield held {worktree}: {why}")
            continue
        found[group.id] = Yielded(
            worktree,
            branch,
            sent["waits"],
            sent["yields"] if _count(sent.get("yields")) else 1,
            claim,
            held=held,
            lands=lands)
    return found, list(dict.fromkeys(holds))


def yielded_claims(resumed):
    """{group id: what it claims beside its texts} for each group of `resumed` that yielded its seat; one the runner
    or a red `main` still holds keeps nobody from what it changed, as nothing says how long that takes."""
    return {gid: each.claim for gid, each in resumed.items() if isinstance(each, Yielded) and not each.held}


# How the reason of a group that waits only to merge opens, which the viewer reads.
READY_TO_MERGE = "ready to merge: "


def runner_waits(resumed):
    """{group id: why it does not go on yet} for each group of `resumed` that waits on the runner or a red `main`."""
    return {gid: f"{READY_TO_MERGE if each.lands else ''}{each.held}" for gid, each in resumed.items()
            if isinstance(each, Yielded) and each.held}


def landing(resumed):
    """The groups of `resumed` whose reviewed pull request has only to be merged, which changes no file in another's
    worktree: each goes first, whatever claims others hold (docs/commands/dispatch.md, *Ready to merge*)."""
    return {gid for gid, each in resumed.items()
            if isinstance(each, Green) or isinstance(each, (Approved, Yielded)) and each.lands}


def reserving(resumed):
    """{group id: what its branch claims} for each group of `resumed` that waits for its merge and whose files no new
    group is to take meanwhile, since the wait ends sooner than that group would."""
    return {gid: each.claim for gid, each in resumed.items()
            if isinstance(each, Yielded) and each.held and each.lands and _ends_soon(each.waits)}


def awaited_red(resumed):
    """The issues of the red `main` that the groups `reserving` names wait on."""
    return {n for gid in reserving(resumed) for n in _red_of(resumed[gid].waits) or ()}


def resumed_line(gid, resumed):
    if isinstance(resumed, Yielded):
        return f"yielded {gid}: goes on in {resumed.worktree} on {resumed.branch}; it {_waited_text(resumed.waits)}"
    if isinstance(resumed, Green):
        return (f"green {gid}: PR #{resumed.pr}, stopped by a check alone, is green at its reviewed head in "
                f"{resumed.worktree} on {resumed.branch}")
    if isinstance(resumed, Red):
        return (f"red {gid}: PR #{resumed.pr}, stopped by a check alone, goes on by its answer in {resumed.worktree} "
                f"on {resumed.branch}: {_red_why(resumed.why, resumed.by)}")
    if isinstance(resumed, Approved):
        return f"approved {gid}: PR #{resumed.pr} is open and green in {resumed.worktree} on {resumed.branch}"
    return f"resumed {gid}: owner applied {resumed.script} in {resumed.worktree} on {resumed.branch}"


def _red_why(why, by):
    """Why a red pull request goes on, in the launcher's own words alone: a prompt carries them."""
    if why == "main" and len(by) == 2:
        return f"main has since changed {by[1]}, which the red check runs from, in {by[0]}"
    return ("the runner or the network failed the check, and nothing in the change did" if why == "runner"
            else "the answer asks for the repair of the check")


# The owner's yes to the merge of a pull request a night left open, put on its issue (docs/commands/dispatch.md, *An
# approved pull request*). No helper here adds it, or a night could approve its own.
MERGE_OK = "agent-merge-ok"
APPROVED_CLAUSE = "(approved:"
GREEN_CLAUSE = "(checks green:"
# The merge either clause asks for may land a part, whose rest `tasks place` holds for the owner where nothing names it.
A_PART = "; where it leaves an issue open, say which part landed and what is left"


@dataclass(frozen=True)
class Approved:
    """An open, green pull request the owner approved, whose worktree still holds exactly its head."""
    worktree: str
    branch: str
    pr: int
    # Each row's key, with *Depends on* as the approval leaves it.
    cells: dict
    # Whether a run's record says a review ended at that head.
    lands: bool = False


def _labelled(numbers, open_issues):
    return tuple(sorted(n for n in numbers if n in open_issues
                        and MERGE_OK in getattr(open_issues, "labels", {}).get(n, ())))


def _returns(root):
    """(the issues, the worktree and branch) of each group a run sent back, as the runs' state.json record it."""
    base = Path(root) / "artifacts" / "dispatch"
    for path in sorted(p for p in base.iterdir() if RUN_NAME.fullmatch(p.name)) if base.is_dir() else ():
        try:
            entries = load_state(path).get("groups", {}).values()
        except (OSError, Refusal):
            continue
        for entry in entries:
            # A later move of the group in the same run keeps where it was sent back from under `sent_back`.
            sent = entry if isinstance(entry, dict) and entry.get("status") == "returned" and entry.get("worktree") \
                else entry.get("sent_back") if isinstance(entry, dict) else None
            if (isinstance(sent, dict) and _path_text(sent.get("worktree")) and isinstance(sent.get("branch"), str)
                    and BRANCH_NAME.fullmatch(sent["branch"]) and _numbers_list(sent.get("issues"))):
                yield frozenset(sent["issues"]), (_slash(sent["worktree"]), sent["branch"])


def _sent_from_places(root, issues):
    """Each worktree and branch a run sent a group of exactly `issues` back from."""
    return list(dict.fromkeys(place for held, place in _returns(root) if held == issues))


def _open_pull(root, branch):
    """The number and head of the branch's open pull request into `main`, or None."""
    try:
        rows = json.loads(helper(root, "pr-for-branch.sh", branch))
    except ValueError:
        raise Refusal(f"pr-for-branch.sh {branch} did not print JSON") from None
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict) and row.get("state") == "OPEN" and _number(row.get("number")) \
                and _oid(row.get("headRefOid")):
            return row["number"], row["headRefOid"]
    return None


def read_approval(root, group, open_issues):
    """The open pull request an approved group is to finish; every miss is a Refusal naming it, which holds the group.

    The label names no pull request, so the run that sent the group back says which one it is. The tree must be that
    pull request's head and nothing more: the owner approved what GitHub shows, never work left unpushed."""
    if not _labelled(_own_issues(group), open_issues):
        raise Refusal(f"no issue of {group.id} carries {MERGE_OK}")
    named = ", ".join(sorted(row.key for row in group.rows))
    places = _sent_from_places(root, _own_issues(group))
    if not places:
        raise Refusal(f"no run sent back a group of exactly {named}, so no branch of theirs is known")
    pulls = [(worktree, branch, *found) for worktree, branch in places if (found := _open_pull(root, branch))]
    if not pulls:
        raise Refusal(f"no pull request is open from {', '.join(branch for _, branch in places)}")
    if len({pr for _, _, pr, _ in pulls}) > 1:
        raise Refusal(f"{', '.join(f'PR #{pr}' for _, _, pr, _ in pulls)} are open for {named}, and the label names "
                      "neither")
    worktree, branch, pr, oid = pulls[-1]
    _worktree_on(root, worktree, branch)
    _bound_to(root, worktree, oid, f"PR #{pr}'s head")
    code, out, err = _read_github([git_bash(), ".claude/scripts/pr-checks.sh", str(pr)], root, child=_child)
    if code:
        raise _failed(code, out, err, f"PR #{pr}'s checks are not green: pr-checks.sh exited {code}")
    return Approved(
        worktree,
        branch,
        pr,
        {row.key: _without_sent_back(_without_owner(row.cells[DEPENDS])) for row in group.rows},
        oid in _reviewed_heads(_run_entries(root), _own_issues(group)))


class OwnerApproves(Refusal):
    """A launch refused only because the owner has to approve the pull request it would finish."""


# When the label went on an issue, one line a time, as the issue's timeline has it.
LABELLED_AT = f'.[] | select(.event == "labeled" and .label.name == "{MERGE_OK}") | .created_at'


def _labelled_since(root, numbers, since):
    """Whether the label went on one of the issues `numbers` after `since`."""
    gh = path_which("gh")
    if gh is None:
        raise Refusal("no gh on PATH")
    for number in numbers:
        code, out, err = _read_github(
            [gh, "api", "--paginate", f"repos/{{owner}}/{{repo}}/issues/{number}/timeline", "--jq", LABELLED_AT],
            root,
            child=_child)
        if code:
            raise _failed(
                code,
                out,
                err,
                f"when {MERGE_OK} went on #{number} could not be read, gh exited {code}: "
                f"{one_line(err or out, 200)}")
        if any(at and at > since for at in map(_parse_stamp, out.split())):
            return True
    return False


def _hold_refused(root, group, entry, open_issues):
    """Refuse a group whose launch this run refused, since the label stays on and every wake would name it again; but
    for one refused only for want of the owner's approval, which goes once more where the label came after."""
    if not isinstance(entry, dict) or entry.get("status") != "returned" or entry.get("launched"):
        return
    asked = _parse_stamp(entry.get("needs_approval"))
    if asked and _labelled_since(root, _labelled(_own_issues(group), open_issues), asked):
        return
    said = f"this run's launch of {group.id} was refused"
    if asked:
        said += f", and {MERGE_OK} has not been added since"
    why = entry.get("launch_refused")
    raise Refusal(f"{said}: {one_line(why, 200)}" if isinstance(why, str) else said)


def approvals(root, run, candidates, open_issues, resumed, unread=None):
    """(each Remaining group the owner's label sends to its merge, by id, {every other labelled issue: why its approval
    is held}); a group in `resumed` is already on its way. `run` is None for a dry run. `unread`, a set, gets each issue
    whose approval GitHub left unread, which says nothing about the approval."""
    found, holds = {}, {}
    labelled = _labelled(open_issues, open_issues)
    entries = load_state(run_dir(root, run)).get("groups", {}) if run and labelled else {}
    for number in labelled:
        group = next((g for g in candidates if number in _own_issues(g)), None)
        if group is not None and (group.id in found or group.id in resumed):
            continue
        try:
            if group is None:
                raise Refusal("no group in Remaining holds it")
            _hold_refused(root, group, entries.get(group.id), open_issues)
            found[group.id] = read_approval(root, group, open_issues)
        except Refusal as why:
            holds[number] = str(why)
            if unread is not None and isinstance(why, GitHubDown):
                unread.add(number)
    return found, holds


def approval_lines(holds):
    return [f"approval held #{n}: {why}" for n, why in sorted(holds.items())]


@dataclass(frozen=True)
class Green:
    """A pull request a check alone stopped, whose every check has passed since on the head its review ended clean at."""
    worktree: str
    branch: str
    pr: int
    head: str
    # Each row's key, with *Depends on* less what `tasks back` marked.
    cells: dict


def _reviewed_head(decisions):
    """The one head a result's `decisions` say its last round reviewed, or None."""
    heads = {m[1] for m in (REVIEWED.fullmatch(d.strip()) for d in decisions if isinstance(d, str)) if m}
    return heads.pop() if len(heads) == 1 else None


def _checks_stop(entry, result):
    """{"pr", "head"} where a red or unread check alone stopped a pull request whose review ended clean, or None; one
    the runner stopped past its yields counts, and one that yields its seat does not. An approved launch has none, its
    one yes being spent, nor has one that was green already: its red came back, or the checks wait misses what
    `pr-checks.sh` does not see, and either would go round all night."""
    opens = CHECKS if entry.get("status") == YIELDED else (CHECKS, RUNNER)
    if (not isinstance(result, Result) or result.outcome == "merged" or entry.get("kind") == "sync"
            or entry.get("approved") or entry.get("green") or result.review_end != "clean" or not result.rounds
            or not (result.reason or "").startswith(opens) or not _number(result.pr)):
        return None
    head = _reviewed_head(result.decisions)
    return {"pr": result.pr, "head": head} if head else None


def _stop_branch(root, entry, pr):
    """The branch a stop on `pr` goes on from: the worktree's, where the session had gone on to a later part there,
    else the recorded one. The executor chose that branch, so it is taken only as `verify` takes one the group did not
    record: GitHub shows the pull request is from it and its body names the group's issues; a read that fails says no."""
    recorded = entry.get("branch")
    try:
        on = git(Path(root) / entry["worktree"], "branch", "--show-current").strip()
        if on == recorded or not BRANCH_NAME.fullmatch(on):
            return recorded
        rows = json.loads(helper(root, "pr-for-branch.sh", on))
        mine = isinstance(rows, list) and any(isinstance(row, dict) and row.get("number") == pr for row in rows)
        return on if mine and not _follow_up_problem(root, pr, on, _entry_issues(entry)) else recorded
    except (Refusal, OSError, ValueError):
        return recorded


def _stopped_of(entry):
    """The stop for a check alone a group's record holds: its own once it went back, or the one its move kept while no
    launch has spent it; else None."""
    sent = entry.get("sent_back") if not entry.get("launched") else entry if entry.get("status") == "returned" else None
    stop = sent.get("checks_stop") if isinstance(sent, dict) else None
    held = (isinstance(stop, dict) and _number(stop.get("pr")) and _oid(stop.get("head"))
            and _rows_field(stop.get("rows")) and _path_text(sent.get("worktree"))
            and isinstance(sent.get("branch"), str) and BRANCH_NAME.fullmatch(sent["branch"])
            and _numbers_list(sent.get("issues")))
    return sent if held else None


class NotGreen(Refusal):
    """A stopped pull request whose checks were read, and one is red."""


def read_green(root, group, sent, body_source):
    """The stopped pull request `group` goes on with at the merge gates; every miss is a Refusal naming it, which keeps
    the group the owner's. What needs no GitHub is read first, since every wake asks this of a group still red."""
    worktree, branch, stop = _slash(sent["worktree"]), sent["branch"], sent["checks_stop"]
    pr, head = stop["pr"], stop["head"]
    if set(sent["issues"]) != _own_issues(group):
        raise Refusal(f"no group in Remaining holds exactly {_issues_text(sorted(sent['issues']))}")
    _worktree_on(root, worktree, branch)
    _bound_to(root, worktree, head, "the reviewed")
    # Both ends of a rename: a guarded file moved away is a guarded file changed.
    changed = git(Path(root) / worktree, "diff", "--name-only", "--no-renames", "-z", "origin/main...HEAD", "--")
    guarded = [path for path in changed.split("\0") if GUARDED.search(path)]
    if guarded:
        raise OwnerApproves(f"PR #{pr} changes {one_line(guarded[0], 100)}, which only the owner approves")
    for number in sorted(_own_issues(group)):
        decided = entries(body_source(number))
        if decided and holds(decided[-1]):
            raise Refusal(f"the owner's last decision on #{number} holds it")
    if _open_pull(root, branch) != (pr, head):
        raise Refusal(f"PR #{pr} is not open at its reviewed head {head}")
    code, out, err = _read_github([git_bash(), ".claude/scripts/pr-checks.sh", str(pr)], root, child=_child)
    if code:
        said = f"PR #{pr}'s checks are not green: pr-checks.sh exited {code}"
        raise NotGreen(said) if code == 1 else _failed(code, out, err, said)
    return Green(
        worktree,
        branch,
        pr,
        head,
        {row.key: _lifted(stop["rows"].get(row.key, {}), row.cells[DEPENDS]) for row in group.rows})


@dataclass(frozen=True)
class Red:
    """A pull request a check alone stopped and an answer sends on, though the check is red still."""
    worktree: str
    branch: str
    pr: int
    head: str
    # Each row's key, with *Depends on* less what `tasks back` marked.
    cells: dict
    # Why it goes on: "runner"; "main", with `by` the commit and the workflow file it changed; or "repair".
    why: str
    by: tuple = ()


class StillRed(Refusal):
    """An answered stop whose check no rule sends on, so a launch would be refused or meet the same red."""


def _answers_since(sent, group, body_source):
    """The decisions recorded on the group's issues since its stop `sent`."""
    return _decisions_since(sent, {n: _decisions(body_source(n)) for n in sorted(_own_issues(group))})


def _asks_repair(lines):
    """Whether the newest of the decisions `lines` tells to repair the check, in a sentence that denies nothing. Only
    the answer is read, never the question; what it does not say plainly launches nothing, and the loop says so."""
    said = re.split(r"[.;!?](?=\s|$)", lines[-1].split(" A: ", 1)[1]) if lines else []
    return any(REPAIR.search(each) and not NEGATED.search(each) for each in said)


def _changed_workflow(tree, workflows):
    """(the commit, the file) of the newest change `origin/main` holds and `tree`'s head lacks to one of `workflows`."""
    for path in workflows:
        commit = git(tree, "log", "-1", "--format=%h", "HEAD..origin/main", "--", path).strip()
        if commit:
            return commit, path
    return None


def read_red(root, group, sent, body_source):
    """The stopped pull request `group` goes on with while its check is red, since an answer came and the runner failed
    it, `main` changed its workflow since, or the answer says to repair it. Its session reviews what it lands, so no
    path is held for the owner here as `read_green` holds one. None once it is green; a miss is a Refusal, `StillRed`
    where the check is why."""
    worktree, branch, stop = _slash(sent["worktree"]), sent["branch"], sent["checks_stop"]
    pr, head = stop["pr"], stop["head"]
    answers = _answers_since(sent, group, body_source)
    held = _holding({n: _decisions(body_source(n)) for n in _own_issues(group)})
    if held is not None:
        raise Refusal(f"the owner's last decision on #{held} holds it")
    if _open_pull(root, branch) != (pr, head):
        raise Refusal(f"PR #{pr} is not open at its reviewed head {head}")
    code, out, err = _read_github([git_bash(), ".claude/scripts/pr-checks.sh", str(pr), "--whose"], root, child=_child)
    if code == 0:
        return None
    if code == 8:
        raise StillRed(f"PR #{pr}'s checks have not ended")
    if code not in (1, 9):
        raise _failed(code, out, err, f"whose PR #{pr}'s red check is could not be read: pr-checks.sh exited {code}")
    said = [text.strip() for text in err.splitlines()]
    mended = _changed_workflow(Path(root) / worktree, [m[1] for m in map(WORKFLOW.fullmatch, said) if m])
    moved = code == 9 and int(git(Path(root) / worktree, "rev-list", "--count", "HEAD..origin/main"))
    why = "main" if mended else "runner" if moved else "repair" if _asks_repair(answers) else None
    if why is None and code == 9:
        raise StillRed(f"the runner failed PR #{pr}'s checks, and main has not moved, so only a rerun gives them anew")
    if why is None:
        named = next((text for text in said if text.startswith("the red is the change's")), "the red is the change's")
        raise StillRed(f"PR #{pr} is red, and no answer says to repair it: {one_line(named, 200)}")
    return Red(
        worktree,
        branch,
        pr,
        head,
        {row.key: _lifted(stop["rows"].get(row.key, {}), row.cells[DEPENDS]) for row in group.rows},
        why,
        mended or ())


def read_stopped(root, group, sent, body_source):
    """How a group a check alone stopped goes on: green, or red by an answer; else `read_green`'s refusal."""
    try:
        return read_green(root, group, sent, body_source)
    except (NotGreen, OwnerApproves):
        red = read_red(root, group, sent, body_source) if _answers_since(sent, group, body_source) else None
        if red is None:
            raise
        return red


def greens(root, candidates, resumed=(), body_source=None, stuck=None):
    """(each of `candidates` whose pull request a check alone stopped and is green since, or that an answer sends on
    red, by id, a `green held` line for each other), but for a group in `resumed`, already on its way, and one whose worktree
    is gone. `stuck`, a dict, gets {group id: `loops_text`} of each an answer came for and no rule sends on."""
    records, found, held = _run_entries(root), {}, []
    for group in candidates:
        sent = None if group.id in resumed else _last_sent(records, _own_issues(group), _stopped_of)
        if sent is None or _gone(Path(root) / sent["worktree"]):
            continue
        try:
            read = body_source or (lambda number: issue_body(root, number))
            found[group.id] = read_stopped(root, group, sent, read)
        except Refusal as why:
            if stuck is not None and isinstance(why, StillRed):
                stuck[group.id] = loops_text(len(_answers_since(sent, group, read)), str(why))
            held.append(f"green held {_slash(sent['worktree'])}: {why}")
    return found, held


def _green_at(root, group, worktree):
    """The stopped pull request a launch in `worktree` goes on with, or None where the group has none. Launched where
    it was stopped, a group no longer green is refused; launched elsewhere, one that is, whose work would be left."""
    sent = _last_sent(_run_entries(root), _own_issues(group), _stopped_of)
    if sent is None or _gone(Path(root) / sent["worktree"]):
        return None
    here = _slash(sent["worktree"]) == _slash(worktree)
    try:
        green = read_stopped(root, group, sent, lambda number: issue_body(root, number))
    except Refusal:
        if here:
            raise
        return None
    if not here:
        how = "red and goes on" if isinstance(green, Red) else "green"
        raise Refusal(f"PR #{green.pr} is {how} in {green.worktree} on {green.branch}, not in {worktree}")
    return green


def _merged_as_reviewed(root, entry, result):
    """Whether a merge with no round landed the very head an earlier session's review ended clean at, as GitHub shows
    the pull request; a read that fails says no."""
    green = entry.get("green")
    if not isinstance(green, dict) or result.pr != green.get("pr"):
        return False
    try:
        view = json.loads(helper(root, "pr-state.sh", str(result.pr)))
        return view["state"] == "MERGED" and view["headRefOid"] == green.get("head")
    except (Refusal, ValueError, LookupError, TypeError):
        return False


def _spend_approval(root, numbers):
    """Take the label off, so one yes is one launch: a group handed back again waits on the owner as any other does."""
    gh = path_which("gh") if numbers else None
    if numbers and gh is None:
        raise Refusal("no gh on PATH")
    for number in numbers:
        code, out, err = _child([gh, "issue", "edit", str(number), "--remove-label", MERGE_OK], root)
        if code:
            raise Refusal(f"{MERGE_OK} was not taken off #{number}, gh exited {code}: {one_line(err or out, 200)}")


class Moved(Refusal):
    """A sync's tree is at another head than the proved one."""


def _bound_to(root, worktree, oid, what="the proved"):
    """Refuse a tree unless it is clean at `oid`: for a sync the head the main checkout proved, since an executor runs
    that tree's own copy; for an approved pull request the head GitHub shows."""
    tree = Path(root) / worktree
    head = git(tree, "rev-parse", "HEAD").strip()
    if head != oid:
        raise Moved(f"{worktree} is at {head}, not {what} {oid}")
    held = git(tree, *HELD).strip()
    if held:
        raise Refusal(f"{worktree} is not clean: {one_line(held, 200)}")


def _landed(root, entry):
    """What a sync's moved head may mean: step 6's rebase moved it and the merge landed, which is no crash.

    A read that fails or answers out of shape adds nothing, so the refusal it extends stands as it was.
    """
    pr = entry.get("pr")
    if not _number(pr):
        return ""
    try:
        view = json.loads(helper(root, "pr-state.sh", str(pr)))
    except (Refusal, ValueError):
        return ""
    if isinstance(view, dict) and view.get("state") == "MERGED":
        return f"; #{pr} is MERGED, so the head moved because the merge landed: verify the merge, relaunch nothing"
    return ""


def _claimed(entries):
    """The sync groups whose merge is claimed and not yet verified: `main` is not confirmed to hold it."""
    return [gid for gid, entry in entries.items()
            if isinstance(entry, dict) and entry.get("kind") == "sync" and entry.get("status") == "merged-claimed"]


# Every guard and the hooks beside them, whole, so that a guard added later is covered with no list to keep.
GUARDS = ".claude/hooks/"
# The settings that neither guard, deny nor permit anything; a sync that changes any other key runs alone.
PLAIN_SETTINGS = ("$schema", "env")


def sync_changes(root, oid):
    """(the paths a proved sync changes against its base, why nothing may run beside it or None). A group that starts
    beside a sync runs under the settings and guards it would replace, so one that changes those runs alone, and so
    does one git cannot say this of (docs/commands/dispatch.md, *Beside a sync*)."""
    try:
        base = git(root, "merge-base", MAIN, oid).strip()
        # --no-renames lists a move's vacated path too, and -z leaves a non-ASCII name unquoted.
        out = git(root, "diff", "--name-only", "--no-renames", "-z", base, oid, "--")
        paths = sorted({_normalise(path) for path in out.split("\0")} - {""})
        if any(path.startswith(GUARDS) for path in paths):
            return paths, "it changes a guard"
        if SETTINGS in paths and _rules_at(root, base) != _rules_at(root, oid):
            return paths, "it changes a permission, a deny or a hook"
    except (Refusal, ValueError):
        return [], "what it changes could not be read"
    return paths, None if paths else "what it changes could not be read"


def _rules_at(root, commit):
    settings = json.loads(git(root, "show", f"{commit}:{SETTINGS}"))
    if not isinstance(settings, dict):
        raise ValueError(f"{SETTINGS} is not an object")
    return {key: value for key, value in settings.items() if key not in PLAIN_SETTINGS}


def _is_active(entry):
    return isinstance(entry, dict) and entry.get("status") in ACTIVE


def _active_syncs(entries):
    return {gid: entry for gid, entry in entries.items() if _is_active(entry) and entry.get("kind") == "sync"}


def _runs_alone(entry):
    """Whether nothing starts beside this active sync: its launch said so, or an older copy recorded no changes."""
    return bool(entry.get("alone")) or not (_texts(entry.get("changes")) and entry["changes"])


def sync_claim(gid, paths):
    """A sync's hold on the files it changes, as the claim of an In progress row: it names no group, issue or code."""
    return Claim(unshared(frozenset(paths)), frozenset(), frozenset(), not paths, ident=gid)


# One line `main-red-open.sh` prints per open issue; a line shaped otherwise names no issue a group could answer.
RED_LINE = re.compile(r"main is red: #(\d+) \S+")


def answers_red(group, red):
    """Whether `group` is the fix for a red `main`: one `main is red` issue is open and it is all the group holds.
    Two open are two answers, and `/ship` step 6 lands one over neither; a row beside it would land under the
    exemption that issue's run holds (docs/commands/dispatch.md, *A red main*)."""
    found = [RED_LINE.fullmatch(text) for text in red]
    return len(found) == 1 and found[0] is not None and _own_issues(group) == {int(found[0].group(1))}


@_holding_state
def launch(root, run, gid, *args, **kwargs):
    """Record a moved group as running. `resumed` launches it on the owner's applied script, `approved` on the owner's
    approval of its open pull request; either spends the label, which it reads from `open_source`.

    A refusal is kept on the moved group for the `tasks back` that follows, so its record says why it went back; one a
    GitHub outage made is said as waiting on GitHub, and that back leaves the group pending, not on the owner."""
    try:
        _launch_moved(root, run, gid, *args, **kwargs)
    except Refusal as refused:
        down = isinstance(refused, GitHubDown)
        said = f"{gid} is not launched: {WAITING_ON_GITHUB}: {refused}" if down else str(refused)
        _note_refused(run_dir(root, run), gid, said, down, isinstance(refused, OwnerApproves))
        if down:
            raise Refusal(said) from None
        raise


def _note_refused(directory, gid, said, down, unapproved=False):
    """Record a moved, unlaunched group's launch refusal; a group in any other state keeps its record as it is. One
    `unapproved` keeps when, so an approval given later names the group again, once a run."""
    with state_lock(directory):
        state = load_state(directory)
        entry = state.get("groups", {}).get(gid)
        if isinstance(entry, dict) and entry.get("status") is None and "rows" in entry:
            entry.update({
                "launch_refused": said,
                GITHUB_WAIT: down,
                "needs_approval":
                now().isoformat() if unapproved and not entry.get("approval_retried") else None})
            save_state(directory, state)


def _launch_moved(
    root,
    run,
    gid,
    tasks_path,
    branch,
    worktree,
    owned_source,
    red_source,
    resumed=False,
    approved=False,
    open_source=None
):
    directory = run_dir(root, run)
    state = load_state(directory)
    entry = _entry(state, gid)
    group = _entry_group(gid, entry)
    model_flag(group.model)
    if any(row.number is None for row in group.rows):
        raise Refusal(f"{gid} holds an owed row; only filed issues are dispatched")
    if not BRANCH_NAME.fullmatch(branch):
        raise Refusal(f"{branch!r} is not a branch name")
    keys = _field(entry, gid, "keys", _texts)
    held = [r for r in parse_tasks(_read_or_refuse(tasks_path)).in_progress if r.group == gid]
    if sorted(r.key for r in held) != sorted(keys):
        raise Refusal(f"In progress does not hold {gid}'s rows {', '.join(keys)}")
    named = sorted({row_branch(r) or "none" for r in held})
    if named != [branch]:
        raise Refusal(f"{gid}'s In progress rows name {', '.join(f'`{n}`' for n in named)}, not {branch}")
    _worktree_on(root, worktree, branch)
    # Only a fresh move leaves no status; a launch over a later one would remove its executor's pid and record.
    if entry.get("status") is not None:
        raise Refusal(f"{gid} is {entry['status']}, not moved and unlaunched")
    # `wake` already held this row back; a launch it never named is refused here, in code, whatever the session read.
    held_rows = strangers(group, owned_source())
    if held_rows:
        raise Refusal(f"{gid} is not launched: {NOT_OWNERS}: {', '.join(held_rows)}")
    # A resumed night launches a group an earlier `wake` named before `main` turned red, and its executor would spend
    # its session to stop at `/ship` step 6 on that issue; so the read is made here again, as `sync-launch` makes it.
    # A group whose only issue is the one open is the exception, as its executor's step 6 is.
    red = red_source()
    if red and not answers_red(group, red):
        raise Refusal(f"{gid} is not launched: {'; '.join(red)}")
    found = _resume_of(root, gid, group, branch, worktree) if resumed else None
    # Read here and passed by no flag: a fresh fork beside its own worktree would leave the work it yielded behind.
    gone_on = None if resumed or approved else yields(root, [group])[0].get(gid)
    green = None if resumed or approved or gone_on else _green_at(root, group, worktree)
    listed = OpenIssues.of(open_source()) if resumed or approved or gone_on or green else OpenIssues()
    # Read again in code, whatever `wake` printed, as the resume is.
    pull = read_approval(root, group, listed) if approved else None
    if pull and (pull.worktree, pull.branch) != (_slash(worktree), branch):
        raise Refusal(f"PR #{pull.pr} is open from {pull.branch} in {pull.worktree}, not {branch} in {worktree}")
    if gone_on and (gone_on.worktree, gone_on.branch) != (_slash(worktree), branch):
        raise Refusal(f"{gid} yielded its seat and goes on in {gone_on.worktree} on {gone_on.branch}, not {branch} in "
                      f"{worktree}")
    # A group sent back and launched again starts afresh, as its move did: its state no longer names the earlier
    # launch's session as read, so that launch's marker, result copy, record and pid go now, or this launch is
    # refused, rather than a later run meeting them beside its own and _refused holding the slot all night.
    _remove_stale(*(directory / f"{gid}{suffix}" for suffix in LAUNCH_FILES))
    # What the issues named as the executor launches stays claimed, as the text it read, whatever a later edit drops.
    entry.update(
        status="running",
        model=group.model,
        issues=[r.number for r in group.rows],
        branch=branch,
        worktree=worktree,
        launched=now().isoformat(),
        crashes=0,
        launch_paths=launch_paths(directory, group),
        mode=mode_of(state))
    # A resumed, approved or yielded group's worktree already holds the rebases of its earlier launches: this launch
    # counts from there, beside what a yielded session of this group made.
    entry["rebases_before"] = (_rebases(Path(root) / worktree) or 0) - (entry.get("rebases") or 0)
    # Before the hand-back's record, so a label that stays on refuses the launch with that record still there. A resumed
    # or yielded launch spends it too: left on, it would approve what this executor pushes next, which the owner has
    # not seen.
    _spend_approval(root, _labelled(_own_issues(group), listed))
    # Spent last but for the state, so a launch refused before here leaves the owner's answer unspent; spent by any
    # launch of the worktree, so an executor that ends again with the tree as the script left it is not resumed on
    # every wake. A plain launch meets an unreadable store as one that records nothing, which resumes nothing either.
    try:
        _change_handback(root, _slash(worktree), None)
    except Refusal as refused:
        if found:
            raise Refusal(f"{gid} is not launched: {refused}") from None
    if found:
        # The cell the lift left on each moved row, an answer given since the back included, for a later back.
        entry.update(
            resumed=found.script,
            restored={r.key: _lifted(found.rows.get(r.key, {}), r.cells[DEPENDS]) for r in group.rows})
        if found.outside:
            entry.update(resumed_outside=True)
    if pull:
        entry.update(approved=pull.pr, restored=pull.cells)
    if green:
        entry.update(
            restored=green.cells,
            **(
                {"red": {"pr": green.pr, "why": green.why, "by": list(green.by)}} if isinstance(green, Red)
                else {"green": {"pr": green.pr, "head": green.head}}))
    if gone_on:
        # What it waited for is its own from the launch on, before it has touched it.
        start = entry["launch_paths"]
        entry.update(
            goes_on=gone_on.waits,
            yields=gone_on.count,
            launch_paths=None if start is None else sorted({*start, *gone_on.waits["paths"]}))
    save_state(directory, state)


def _resume_of(root, gid, group, branch, worktree):
    """The recorded hand-back a resumed launch runs on, checked here again in code, whatever `wake` printed."""
    record = _handbacks(root).get(_slash(worktree))
    if record is None:
        raise Refusal(f"{HANDBACKS} records no hand-back for {worktree}")
    found = read_resume(root, _slash(worktree), record)
    if found.branch != branch or set(found.issues) != _own_issues(group):
        raise Refusal(f"{worktree}'s hand-back is {found.branch} for "
                      f"{', '.join(f'#{n}' for n in sorted(found.issues))}, not {gid} on {branch}")
    return found


def _slash(path):
    return str(path).replace("\\", "/").rstrip("/")


def lands_before_sync(root, run, tasks_path, today, body_source, open_source, branch_source, owned_source):
    """The group in Remaining the next `wake` would launch only to merge its reviewed pull request, or None: it takes
    minutes, and a sync first would hold it for its own review. `tasks_path` is called, and GitHub read, only where a
    record says a group's review ended. One this run was refused the launch of would hold the sync for as long as it is
    refused."""
    state = load_state(run_dir(root, run))
    if not shared_pairs(state):
        return None
    records = _run_entries(root)
    if not any(_reviewed_of(each) or isinstance(each, dict) and each.get("checks_stop")
               for entry in records for each in (entry, entry.get("sent_back"))):
        return None
    here = state.get("groups", {})
    candidates = [g for g in groups(parse_tasks(_read(tasks_path()))) if _reviewed_heads(records, _own_issues(g))
                  and not (isinstance(here.get(g.id), dict) and here[g.id].get("launch_refused"))]
    if not candidates:
        return None
    listed, (flag, kept) = OpenIssues.of(open_source()), berserk(state)
    resumed = _going_on(root, run, candidates, listed, body_source, branch_source)
    lands = landing(resumed)
    if not lands:
        return None
    ready_map = ready_groups(
        candidates,
        owned_source(),
        listed,
        today,
        flag,
        kept,
        restored(resumed),
        resumed,
        mode_of(state),
        {**loop_holds(root, candidates, resumed, body_source), **runner_waits(resumed)})
    return next((g.id for g in candidates if g.id in lands and ready_map[g.id][0]), None)


def beside_running(root, run, tasks_path, body_source, open_source, branch_source):
    """[(claim, id, issues)] for each of the run's active groups, as `wake` reads them, one with no row left to read a
    claim from taken to hold every path."""
    directory = run_dir(root, run)
    state = load_state(directory)
    entries = state["groups"]
    tasks = parse_tasks(_read(tasks_path()))
    rows = {key for entry in entries.values() if _is_active(entry) for key in entry.get("keys") or []}
    # The active groups' own rows alone, so that a sync's launch reads no text its judgement does not need.
    tasks = replace(tasks, remaining=[], in_progress=[row for row in tasks.in_progress if row.key in rows])
    bodies = _bodies(tasks, directory, body_source, OpenIssues.of(open_source()).updated)
    running, claims, _, _ = running_claims(root, directory, tasks, bodies, branch_source)
    issues = {group.id: _own_issues(group) for group in running}
    unknown = Claim(frozenset(), frozenset(), frozenset(), True)
    return [(claims.get(gid, unknown), gid, issues.get(gid, set())) for gid, entry in entries.items()
            if _is_active(entry)]


def sync_ready(root, run, pr, red_source, lands_first, oid=None, beside=None):
    """Refuse a sync `sync-launch` would refuse whatever its tree holds, before there is a tree: a sync that only waits
    may be superseded before its turn, and the worktree and branch made for it would have no launch to end them. With
    no `oid` nothing says what the sync changes, so it is judged as one that runs alone."""
    directory = run_dir(root, run)
    state = load_state(directory)
    if not _number(pr):
        raise Refusal(f"{pr!r} is not a pull request number")
    if oid is not None and not _oid(oid):
        raise Refusal(f"{oid!r} is not a whole oid")
    changes = ([], None) if oid is None else sync_changes(root, oid)
    _sync_may_launch(root, directory, state, f"sync-{pr}", red_source, lands_first, changes, beside)


def sync_hold(decisions):
    """What a handed-back sync's `decisions` say holds it: until when, and the issues as they name them. None is the
    owner's to look at: no such line, or one whose issues cannot be told.

    An issue named with its repository is the harness's, so the fix reaches this target in a newer sync alone, and one
    such issue, or one such line, holds the head whatever else is named."""
    lines = {opening: [d[len(opening):] for d in decisions if d.startswith(opening)] for opening in (RETAKEN, REPLACED)}
    issues = list(dict.fromkeys(HOLDING_ISSUE.findall(" ".join(lines[RETAKEN] + lines[REPLACED]))))
    if lines[REPLACED] or any("/" in issue for issue in issues):
        return {"until": "superseded", "issues": issues}
    if lines[RETAKEN] and all(re.fullmatch(r" ?#[1-9][0-9]*(?:, ?#[1-9][0-9]*)*", text) for text in lines[RETAKEN]):
        return {"until": "closed", "issues": issues}
    return None


def _hold_of(entry):
    """The hold `absorb` recorded on a sync that ended handed back, or None."""
    ended = entry.get("closed_from") if entry.get("status") == "closed" else entry.get("status")
    return entry["held"] if ended == "handed-back" and isinstance(entry.get("held"), dict) else None


def _earlier_hold(directory, gid):
    # A night whose state.json is gone says nothing; one that does not read is refused, as its pid file is.
    if not (directory / "state.json").is_file():
        return None
    entry = load_state(directory).get("groups", {}).get(gid)
    return _hold_of(entry) if isinstance(entry, dict) else None


def _sync_beside(state, gid, changes, beside):
    """Refuse a sync beside the run's active groups: another sync, no free seat, or one of the two tests a group is
    held to beside a sync, what the sync replaces and what both touch."""
    entries = state.get("groups", {})
    active = [other for other, entry in entries.items() if _is_active(entry)]
    if not active:
        return
    first = f"{active[0]} is {entries[active[0]]['status']}; a sync is launched alone"
    paths, alone = changes
    if beside is None or not paths or alone or _active_syncs(entries):
        raise Refusal(f"{first}: {alone}" if alone else first)
    pairs = shared_pairs(state)
    if not _number(pairs) or pairs <= len(active):
        raise Refusal(f"{active[0]} is {entries[active[0]]['status']}; {gid} waits for it: no slot is free")
    meets, own = MODES[mode_of(state)], sync_claim(gid, paths)
    for claim, other, issues in beside():
        if meets(own, gid, set(), claim, other, issues):
            why = "its paths are unknown" if claim.unknown else "their files overlap"
            raise Refusal(f"{other} is {entries[other]['status']}; {gid} waits for it: {why}")


def _sync_may_launch(root, directory, state, gid, red_source, lands_first, changes=([], None), beside=None):
    entries = state.get("groups", {})
    old = entries.get(gid)
    here = _hold_of(old) if isinstance(old, dict) and old.get("status") == "closed" else None
    if old is not None and here is None:
        raise Refusal(f"{gid} is already in this run; a new take is a new group")
    holds = [(directory, here)] if here else []
    if (directory / "STOP").exists():
        raise Refusal("stop file: the owner ended the night, so nothing more launches")
    if shared_pairs(state) == 0:
        raise Refusal(f"pool: the conductor lowered this night to 0{_lowered_for(state, 0)}, so no sync launches either")
    # A sync holds no rows, so a report can close its run with the executor alive, in the worktree a re-take reuses.
    for earlier in sorted(p.parent for p in directory.parent.glob(f"*/{gid}.pid")):
        try:
            running = _running(earlier, gid)
        except Refusal as unknown:
            # An earlier run's file, so the owner is told which one to read or clear.
            raise Refusal(f"{gid} in run {earlier.name}: {unknown}: {earlier / f'{gid}.pid'}") from None
        if running:
            raise Refusal(f"{gid}'s executor from run {earlier.name} is still running")
        found = _earlier_hold(earlier, gid) if earlier != directory else None
        if found:
            holds.append((earlier, found))
    for held_in, hold in holds:
        if hold.get("until") != "closed":
            raise Refusal(f"{gid} waits for a newer sync: run {held_in.name} handed it back over "
                          f"{', '.join(hold.get('issues') or []) or 'a finding'}, which no later round clears; the owner "
                          f"may still take it with /ship {gid.replace('-', ' #')}")
    if here and sum(_retakes(entry) for entry in entries.values()) >= SYNC_RETAKES:
        raise Refusal(f"{gid} is not taken again in this run, which took a sync again {SYNC_RETAKES} times")
    _sync_beside(state, gid, changes, beside)
    claimed = _claimed(entries)
    if claimed:
        raise Refusal(f"{claimed[0]}'s merge is claimed and not verified; a sync is launched alone")
    # Its executor would stop at `/ship` step 6 on that issue as any other would, only after spending its round.
    red = red_source()
    if red:
        raise Refusal(f"{'; '.join(red)}; a sync waits for a green main")
    for held_in, hold in holds:
        for issue in hold["issues"]:
            state, _, when = helper(root, "gh-issue-closed.sh", issue[1:]).strip().partition(" ")
            if state == "OPEN":
                raise Refusal(f"{gid} waits on {issue}, open since run {held_in.name} handed the sync back")
            # Within one night only a fix that landed since is news: a close by hand, or one the hand-back had already
            # seen, would send the same head to the same finding. A later night takes any close as the owner's word.
            closed, ended = _parse_stamp(when), _parse_stamp(hold.get("at"))
            if held_in == directory and not (state == "LANDED" and closed and ended and closed > ended):
                raise Refusal(f"{gid} is not taken again in this run: no merge since its hand-back closed {issue}")
    # Last, as it costs the most reads: nothing else is in the sync's way.
    lands = lands_first()
    if lands:
        raise Refusal(f"{lands} is ready to merge and goes before a sync")


def _retakes(entry):
    return entry["retakes"] if isinstance(entry, dict) and _count(entry.get("retakes")) else 0


@_holding_state
def sync_launch(root, run, pr, branch, worktree, oid, red_source, lands_first, beside=None):
    """Record a proved sync as its group, with what it changes, for `wake` to hold each group beside it to: it holds no
    task-list row, so none is written.

    One this run handed back starts afresh in the same record, keeping what the launch before it spent and filed."""
    directory = run_dir(root, run)
    state = load_state(directory)
    if not _number(pr):
        raise Refusal(f"{pr!r} is not a pull request number")
    gid = f"sync-{pr}"
    entries = state.setdefault("groups", {})
    paths, alone = sync_changes(root, oid) if _oid(oid) else ([], None)
    _sync_may_launch(root, directory, state, gid, red_source, lands_first, (paths, alone), beside)
    if not SYNC_HEAD.fullmatch(branch):
        raise Refusal(f"{branch!r} is not a sync head")
    if not _oid(oid):
        raise Refusal(f"{oid!r} is not a whole oid")
    _worktree_on(root, worktree, branch)
    _bound_to(root, worktree, oid)
    old = entries.get(gid)
    # `keys` is empty rather than absent: `_holds_rows` reads it, and a sync holds nothing open. `rows` stays absent,
    # which is what keeps `wake`'s running groups and `tasks done` and `back` away from it.
    entries[gid] = {
        "kind": "sync",
        "keys": [],
        "issues": [],
        "pr": pr,
        "oid": oid,
        "status": "running",
        "model": "Sonnet",
        "branch": branch,
        "worktree": worktree,
        "launched": now().isoformat(),
        "crashes": 0,
        "changes": paths,
        "alone": alone}
    if old is not None:
        # As `launch` clears them: each is the earlier launch's, and read beside this one's would hold the slot.
        _remove_stale(*(directory / f"{gid}{suffix}" for suffix in LAUNCH_FILES))
        entries[gid].update({key: old[key] for key in SPENT_KEYS if key in old}, retakes=_retakes(old) + 1)
        state["placed"] = list(dict.fromkeys((state.get("placed") or []) + (old.get("filed") or [])))
    save_state(directory, state)


MERGE_TURN_STEP = 20  # seconds between two looks at whether the sync a group lets merge first has ended
# Seconds a group lets a sync go first, and seconds after its launch a sync still counts. The first and
# main-red-guard.sh's own LIMIT, which it runs before, fit together in the two hours `/ship`'s background wait allows.
MERGE_TURN = 1500
SYNC_TURN = 3600


def _merges_after(root, tree):
    """The sync the group launched in `tree` lets merge first, or None. No group, no sync beside it, a sync itself, and
    a group launched before the sync only to merge a reviewed pull request each go on at once."""
    own = None
    for directory in sorted((root / "artifacts" / "dispatch").glob("*/state.json"), reverse=True):
        entries = load_state(directory.parent).get("groups", {})
        own = next(
            (entry for entry in entries.values() if _is_active(entry) and _path_text(entry.get("worktree"))
             and _same_path(root / entry["worktree"]) == _same_path(tree)),
            None)
        if own:
            break
    if own is None or own.get("kind") == "sync":
        return None
    began, late = _parse_stamp(own.get("launched")), now() - timedelta(seconds=SYNC_TURN)
    for gid, entry in _active_syncs(entries).items():
        launched = _parse_stamp(entry.get("launched"))
        if entry["status"] not in ("running", "relaunch") or not launched or launched < late:
            continue
        if (own.get("approved") or own.get("green")) and began and began < launched:
            continue
        return gid
    return None


def merge_turn(root):
    """Wait while a sync beside this executor's group is still to merge, for MERGE_TURN at most: a merge ahead of it
    would leave the sync's proved head behind `main`, which costs it a rebase and its checks again. It writes nothing,
    and returns the line that says what was waited for, or None."""
    main, started = main_checkout(root), time.monotonic()
    waited = None
    while sync := _merges_after(main, root):
        waited = sync
        if time.monotonic() - started >= MERGE_TURN:
            return f"merge turn: {sync} has not merged after {MERGE_TURN // 60} minutes, so this group goes on"
        time.sleep(MERGE_TURN_STEP)
    return waited and f"merge turn: {waited} went first"


# The mark of a sync a night is landing: a comment, which both the owner's login and the sync's token may write and
# read. harness_sync/pr.py leaves a marked sync open; harness_sync/tests/test_sync_landing.py holds the two together.
LANDING = "<!-- harness-landing {} -->"
LANDING_SAID = "A night is landing this sync. The sync workflow opens no newer one beside it until that ends."
LANDING_STEP = 30  # seconds between two looks at whether a landing's rebase has moved its head
LANDING_RENEW = 3600  # seconds a live landing keeps one mark, half of what pr.py's LANDING_ENDS allows


def _landing_gh(root, *args, again=True):
    """gh's stdout; `again` retries a dropped connection, for a call that may be made twice."""
    gh = path_which("gh")
    if not gh:
        raise Refusal("no gh on PATH")
    code, out, err = (_read_github if again else _child)([gh, *args], root)
    if code:
        raise Refusal(f"gh {' '.join(args[:2])} failed: {one_line(err or out, 200)}")
    return out


def _landing_marks(root, pr):
    """The ids of the marks this login left on the pull request."""
    try:
        return [re.search(r"#issuecomment-(\d+)$", comment["url"])[1]
                for comment in json.loads(_landing_gh(root, "pr", "view", str(pr), "--json", "comments"))["comments"]
                if comment["viewerDidAuthor"] and comment["body"].startswith(LANDING.partition("{")[0])]
    except (ValueError, KeyError, TypeError):
        raise Refusal(f"the comments of #{pr} could not be read") from None


def _delete_mark(root, mark):
    _landing_gh(root, "api", "-X", "DELETE", f"repos/{{owner}}/{{repo}}/issues/comments/{mark}", again=False)


def _clear_landing(root, pr):
    for mark in _landing_marks(root, pr):
        _delete_mark(root, mark)


def _mark_landing(root, pr, oid):
    # The new one first, so that no look of the sync's falls between two marks.
    old = _landing_marks(root, pr)
    _landing_gh(root, "pr", "comment", str(pr), "--body", f"{LANDING.format(oid)}\n{LANDING_SAID}", again=False)
    for mark in old:
        try:
            _delete_mark(root, mark)
        except Refusal as error:
            # Said, not raised: the new mark is made, and a retry would post another beside it at every look.
            print(f"landing mark: #{pr} keeps an older one beside the new: {error}", file=sys.stderr)


def _has_origin(root):
    try:
        return bool(git(root, "remote", "get-url", "origin").strip())
    except Refusal:
        return False


def start_landing(root, pr, oid):
    """Mark a launched sync, for the sync workflow to leave open. Returns what failed, or None: a sync with no mark
    lands as it did before there was one."""
    if not _has_origin(root):
        return None
    try:
        _mark_landing(root, pr, oid)
    except Refusal as error:
        return f"landing mark: #{pr} may carry none, so a newer sync may close it: {error}"
    return None


def _sync_name(root):
    """What a start of the sync workflow, whose run is public, calls this repository, or None where that is not known: a
    private one is its place in the owner's list, as `harness_sync/private.py` labels it."""
    try:
        said = json.loads(_landing_gh(root, "repo", "view", "--json", "nameWithOwner,visibility"))
        if said["visibility"] == "PUBLIC":
            return said["nameWithOwner"]
        listed = json.loads(private_names.listed(Path(root)).read_text(encoding="utf-8"))
        return f"private target {[each['repo'] for each in listed].index(said['nameWithOwner']) + 1}"
    except (Refusal, OSError, ValueError, LookupError, TypeError, AttributeError):
        return None


def end_landing(root, entry):
    """Take an ended sync's mark away and start the next sync where the harness has moved past it. Returns the lines
    to print; a failure is one of them, since the mark ages out and the workflow runs on its schedule."""
    if not _has_origin(root):
        return []
    said, pr = [], entry.get("pr")
    try:
        _clear_landing(root, pr)
    except Refusal as error:
        said.append(f"landing mark: #{pr} keeps its own until it is two hours old: {error}")
    try:
        tip = _landing_gh(root, "api", f"repos/{HARNESS_REPO}/commits/main", "--jq", ".sha").strip()
        if not tip.startswith(entry["branch"].rpartition("-")[2]):
            name = _sync_name(root)
            named = ("-f", f"targets={name}") if name else ()
            _landing_gh(
                root,
                "workflow",
                "run",
                "sync.yml",
                "--repo",
                HARNESS_REPO,
                "--ref",
                "main",
                *named,
                again=False)
            said.append(f"next sync: started at {tip[:7]}" + ("" if name else
                                                              " for every target, since this one's name is not known"))
    except Refusal as error:
        said.append(f"next sync: left to the workflow's schedule: {error}")
    return said


def _landing_follower(root, entry):
    """A step that marks the sync afresh as its session starts, once the landing's own rebase published another head,
    and every LANDING_RENEW, so a live landing never ages out; or None for a group that is no sync."""
    if entry.get("kind") != "sync":
        return None
    marked = made = looked = None

    def step():
        nonlocal marked, made, looked
        at = time.monotonic()
        if looked is not None and at - looked < LANDING_STEP:
            return
        looked = at
        try:
            heads = git(
                Path(root) / entry["worktree"],
                "rev-parse",
                "HEAD",
                f"refs/remotes/origin/{entry['branch']}").split()
        except Refusal:
            return
        # Another's push is on origin alone, and a replay not yet published is in the worktree alone.
        if len(heads) != 2 or heads[0] != heads[1] or (heads[0] == marked and at - made < LANDING_RENEW):
            return
        _mark_landing(root, entry["pr"], heads[0])
        # Only once it is made, so a refused one is tried again at the next look.
        marked, made = heads[0], at
    return step


def _follow_landing(landing):
    """One step of the follower, whose failure is said and holds nothing up."""
    try:
        if landing:
            landing()
    except Exception as error:
        print(f"landing mark: {type(error).__name__}: {error}", file=sys.stderr)


# How many executors at once, over every night on the machine, hold a set of fast cores, how many cores a set is, and how
# many sets there are. With boost on, four of an i9-12900HX's eight levelled off at 76 C under a full burn, and six
# passed 80 C within seconds.
FAST_SLOTS = 3
FAST_CORES = 4
FAST_SETS = 2
# The second set is given up to this many degrees C and this percent of the base clock. With boost off a full burn on it
# added 12 C, which stays under the bound of 80; a clock over its base is boost, which the bound does not stand.
SECOND_HEAT, SECOND_CLOCK = 67, 100
# How many readings of the two are taken, the highest of each counting, and how many seconds apart.
HEAT_READS, HEAT_PAUSE = 3, 0.7
FAST_SLOT_NAME = "Local\\blueprint-harness-fast-cores-{}"


def _fast_masks(sets):
    """The affinity masks of FAST_SETS sets of FAST_CORES cores each, of the fastest class in `sets`,
    SYSTEM_CPU_SET_INFORMATION records; none where all are of one class, the fastest holds too few for them, or there is
    more than one group."""
    cores, at = {}, 0
    while at + 20 <= len(sets):
        size, _, _, group, number, core, _, _, speed = struct.unpack_from("<IIIHBBBBB", sets, at)
        if group or not size:
            return []
        cores.setdefault(speed, {}).setdefault(core, []).append(number)
        at += size
    if len(cores) < 2 or len(cores[max(cores)]) < FAST_SETS * FAST_CORES:
        return []
    fastest = cores[max(cores)]
    order = sorted(fastest)
    return [
        sum(1 << number for core in order[first:first + FAST_CORES] for number in fastest[core])
        for first in range(0, FAST_SETS * FAST_CORES, FAST_CORES)]


def _heat():
    """(the hottest thermal zone in degrees C, the processor's clock in percent of its base), the highest of HEAT_READS
    readings each. An OSError where any of them is unread."""
    import ctypes
    from ctypes import wintypes
    pdh = ctypes.WinDLL("pdh")

    class Item(ctypes.Structure):
        _fields_ = [("name", wintypes.LPWSTR), ("status", wintypes.DWORD), ("value", ctypes.c_double)]
    pdh.PdhOpenQueryW.argtypes = (wintypes.LPCWSTR, ctypes.c_size_t, ctypes.c_void_p)
    pdh.PdhAddEnglishCounterW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.c_void_p)
    pdh.PdhGetFormattedCounterArrayW.argtypes = (ctypes.c_void_p, wintypes.DWORD, *[ctypes.c_void_p] * 3)
    pdh.PdhCollectQueryData.argtypes = pdh.PdhCloseQuery.argtypes = (ctypes.c_void_p,)
    pdh_fmt_double, pdh_more_data = 0x200, 0x800007D2

    def counted(code, *fine):
        if code & 0xffffffff not in (0, *fine):
            raise OSError(f"PDH error {code & 0xffffffff:#x}")

    def highest(counter):
        size, count = wintypes.DWORD(), wintypes.DWORD()
        ask = (counter, pdh_fmt_double, ctypes.byref(size), ctypes.byref(count))
        counted(pdh.PdhGetFormattedCounterArrayW(*ask, None), pdh_more_data)
        # The names stand in the same buffer, behind the items.
        held = ctypes.create_string_buffer(max(1, size.value))
        counted(pdh.PdhGetFormattedCounterArrayW(*ask, held))
        items = (Item * count.value).from_buffer(held)
        if not count.value or any(item.status not in (0, 1) for item in items):
            raise OSError("a counter gave no value")
        return max(item.value for item in items)

    query, zones, clock, seen = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), []
    counted(pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)))
    try:
        for name, counter in (
            (r"\Thermal Zone Information(*)\High Precision Temperature", zones),
            (r"\Processor Information(_Total)\% Processor Performance", clock)
        ):
            counted(pdh.PdhAddEnglishCounterW(query, name, 0, ctypes.byref(counter)))
        # The clock is counted between two collections.
        counted(pdh.PdhCollectQueryData(query))
        for _ in range(HEAT_READS):
            time.sleep(HEAT_PAUSE)
            counted(pdh.PdhCollectQueryData(query))
            # In tenths of a kelvin.
            seen.append((highest(zones) / 10 - 273.15, highest(clock)))
    finally:
        pdh.PdhCloseQuery(query)
    return tuple(map(max, zip(*seen)))


def _second_set_heat():
    """(whether the heat allows the second set, the reading or why there is none)"""
    try:
        heat, clock = _heat()
    except (OSError, AttributeError) as error:
        return False, f"the temperature is unread, {error}"
    # A zone with no sensor behind it reads zero kelvin.
    if not heat > 0:
        return False, f"the temperature is unread, {heat:.0f} C is no reading"
    return (
        heat <= SECOND_HEAT and clock <= SECOND_CLOCK,
        f"{heat:.1f} C and {clock:.1f} % of the base clock, given up to {SECOND_HEAT} C and {SECOND_CLOCK} %")


@contextlib.contextmanager
def fast_cores():
    """Holds this process, and what it starts, to a set of fast cores while a slot of it is free, the second set's once
    the first's are held and the heat allows it (docs/commands/dispatch.md, *Cores*). Yields the mask, 0 where nothing
    was changed, and which set was given or why none, None off Windows; no launch fails over it. A slot is a kernel
    object, free again however `run` ends. The mask is no job limit, so whoever cools the machine can still move it."""
    if os.name != "nt":
        yield 0, None
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.GetProcessAffinityMask.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(ctypes.c_size_t)] * 2)
    kernel.SetProcessAffinityMask.argtypes = (wintypes.HANDLE, ctypes.c_size_t)
    kernel.GetSystemCpuSetInformation.argtypes = (
        wintypes.LPVOID,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
        wintypes.HANDLE,
        wintypes.ULONG)
    this, own, system, size = kernel.GetCurrentProcess(), ctypes.c_size_t(), ctypes.c_size_t(), wintypes.ULONG()
    kernel.GetSystemCpuSetInformation(None, 0, ctypes.byref(size), None, 0)
    sets = ctypes.create_string_buffer(size.value)
    known = (kernel.GetSystemCpuSetInformation(sets, size.value, ctypes.byref(size), None, 0)
             and kernel.GetProcessAffinityMask(this, ctypes.byref(own), ctypes.byref(system)))

    def slot_of(which):
        for number in range(which * FAST_SLOTS, (which + 1) * FAST_SLOTS):
            taken = kernel.CreateMutexW(None, False, FAST_SLOT_NAME.format(number))
            if taken and ctypes.get_last_error() != ERROR_ALREADY_EXISTS:
                return taken
            if taken:
                kernel.CloseHandle(taken)
        return None

    masks, mask, slot = _fast_masks(sets.raw) if known else [], 0, None
    if not masks:
        said = "no fast set: the processor has none to give, or could not be read"
    elif own.value != system.value:
        said = "no fast set: this run is already held to fewer cores"
    elif slot := slot_of(0):
        mask, said = masks[0], f"the first fast set, mask {masks[0]:#x}"
    elif slot := slot_of(1):
        cool, read = _second_set_heat()
        if cool:
            mask, said = masks[1], f"the second fast set, mask {masks[1]:#x}: {read}"
        else:
            kernel.CloseHandle(slot)
            slot, said = None, f"no fast set: the first is full, and the second is not given: {read}"
    else:
        said = "no fast set: every slot of both is held"
    held = bool(slot and kernel.SetProcessAffinityMask(this, mask))
    if slot and not held:
        said = "no fast set: the affinity could not be set"
    try:
        yield mask if held else 0, said
    finally:
        if held:
            kernel.SetProcessAffinityMask(this, own.value)
        if slot:
            kernel.CloseHandle(slot)


def held_processors():
    """How many logical processors this process may run on, which a child inherits; all of them where that is unread."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    if os.name != "nt":
        return os.cpu_count() or 1
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessAffinityMask.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(ctypes.c_size_t)] * 2)
    own, system = ctypes.c_size_t(), ctypes.c_size_t()
    known = kernel.GetProcessAffinityMask(kernel.GetCurrentProcess(), ctypes.byref(own), ctypes.byref(system))
    # A mask of 0 is a process in several processor groups, held to nothing.
    return own.value.bit_count() if known and own.value else os.cpu_count() or 1


def run_seats(state):
    """The seats an executor shares the machine with: its conductor's run's, where one started the night, since the
    night's own `pairs` are then a part of them; the night's own otherwise. None where neither is a number."""
    try:
        named = json.loads(_read(os.environ[SEATS_ENV]))["pairs"]
    except (KeyError, OSError, ValueError, TypeError):
        named = None
    seats = named if _number(named) else state.get("pairs")
    return seats if _number(seats) else None


def processor_share(seats, processors, held):
    """One seat's part of the machine's `processors`, no less than SHARE_LEAST, and no more than the `held` ones its
    processes may run on: .NET takes DOTNET_PROCESSOR_COUNT over the affinity it would count by itself."""
    return min(held, max(SHARE_LEAST, processors // seats))


def share_environment(state):
    """What bounds an executor's tools, by the seats now; empty where the seats are not known."""
    seats = run_seats(state)
    if seats is None:
        return {}
    share = processor_share(seats, os.cpu_count() or 1, held_processors())
    return dict.fromkeys((SHARE_ENV, *SHARE_TOOLS), str(share))


def run_session(root, run, gid, open_source=None):
    """`_run_session` on the cores `fast_cores` gives."""
    with fast_cores() as (_, cores):
        _run_session(root, run, gid, open_source, cores)


def _run_session(root, run, gid, open_source, cores):
    """The dispatcher's background task for one executor, ending with its session; a relaunch reads `open_source`.

    In the run directory it writes only its <group>'s .pid, .load.json, .session.json, a .hang-notice.<id> for a hung
    command, or .refused.json, never state.json; outside it, on Windows, `machine_load.Shared` keeps the machine's file.
    """
    directory = run_dir(root, run)
    state = load_state(directory)
    entry = _entry(state, gid)
    status = entry.get("status")
    if status not in ACTIVE:
        raise Refusal(f"{gid} is {status or 'not launched'}, not waiting for an executor")
    # `_launch` removes the pid file first, so a second `run` would orphan a live executor and start another in its
    # worktree; and a held group would be launched straight back into its hold, which `resume` lifts for an account
    # and the reset ends for a week. A pid file that cannot be read is `_launch`'s to clear, as before.
    try:
        running = _running(directory, gid)
    except Refusal:
        running = False
    if running:
        raise Refusal(f"{gid}'s executor is still running")
    if status == "account":
        raise Refusal(f"{gid} is held on the account until `resume` lifts it")
    if status == "week" and not _week_passed(entry, now()):
        raise Refusal(f"{gid} is held until the week resets, {entry.get('resets_at') or 'at an unknown time'}")
    marker = directory / f"{gid}.refused.json"
    try:
        marker.unlink(missing_ok=True)
    except OSError as error:
        raise Refusal(f"could not remove the stale {marker}: {error}") from None
    try:
        child, text, started, scratch = _launch(
            root,
            directory,
            run,
            gid,
            entry,
            berserk(state)[0],
            open_source or (lambda: open_issues(root)))
    except Refusal as refusal:
        # The group holds a slot until `result` reads why nothing launched; state.json stays the dispatcher's.
        try:
            _write(marker, json.dumps({"refused": str(refusal), "at": now().isoformat()}, ensure_ascii=False) + "\n")
        except Refusal as unwritten:
            raise Refusal(f"{refusal}; {unwritten}") from None
        raise
    # Only once an executor started: a refusal's own line is all a refused `run` says.
    if cores:
        print(f"cores: {cores}", file=sys.stderr, flush=True)
    worktree = Path(root) / entry["worktree"]
    # The result `_start` cleared before the launch: once it is written, an executor alive past its final turn is ended.
    result = _result_path(worktree, run, gid)
    watch = hang_watch.Watch(
        child.pid,
        lambda: transcript_path(str(worktree), None, started.timestamp()),
        _notice(directory, gid),
        done=result.is_file,
        over=lambda pr, by: _runs_over(root, pr, by))
    load = task_load.Load(
        child.pid,
        directory / f"{gid}{task_load.SUFFIX}",
        watch.account,
        mine=lambda: task_load.Mine.of(worktree, entry.get("branch")))
    try:
        with _ended_with_run(child), awake.Awake() as held:
            out, err = _wait_watching(child, text.encode("utf-8"), watch, held, _landing_follower(root, entry), load)
    finally:
        load.close()
        _end_heavy(lambda work: work.ended(result.resolve().as_posix()))
        _remove_temp(scratch)
        _prune_worktrees(root)
    ended = now()
    record = {
        "exit": child.returncode,
        "started": started.isoformat(),
        "ended": ended.isoformat(),
        "seconds": round((ended - started).total_seconds()),
        "stdout": out.decode("utf-8", errors="replace"),
        "stderr": err.decode("utf-8", errors="replace")}
    if cores:
        record["cores"] = cores
    # Only a session something was ended in carries the keys, so a record without them reads as it always did.
    if watch.hangs:
        record["hangs"] = watch.report()
    if watch.ended:
        record["ended_hung"] = watch.ended
    if watch.lingered:
        record["lingered"] = watch.lingered
    _write(directory / f"{gid}.session.json", json.dumps(record, ensure_ascii=False, indent=1) + "\n")


# On Linux and macOS an executor leads a session, and so a process group, of its own. `hang_watch.py` stops a hung
# command's tree there, and an orphan ending in a group with a stopped process can bring SIGHUP to all of it: whether
# Claude Code gives its shells a group is not known, and shared with the night, that would end the night.
OWN_SESSION = {} if os.name == "nt" else {"start_new_session": True}


@contextlib.contextmanager
def _ended_with_run(child):
    """End the executor's own group with the `run` that waits on it, by a signal that ends `run` or by an error: in a
    session of its own it no longer gets what the terminal sends the night. Windows has no such group."""
    if os.name == "nt":
        yield
        return

    def leave(number, _frame):
        raise SystemExit(128 + number)
    before = {}
    # Python sets a handler in its main thread alone; one another holder set, or a nohup's ignored SIGHUP, is kept.
    if threading.current_thread() is threading.main_thread():
        before = {number: signal.signal(number, leave) for number in (signal.SIGTERM, signal.SIGHUP)
                  if signal.getsignal(number) is signal.SIG_DFL}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
        if child.poll() is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(child.pid, signal.SIGKILL)


HANG_STEP = hang_watch.TRACK
# The watch asks between two reads of the processes, so a slow GitHub answers nothing rather than hold it.
OVER_TIMEOUT = 20


def _end_heavy(step):
    """Take down the stack a session that ended left standing (docs/commands/ship.md, *Step 2: a whole stack*). A
    failure is said and stops nothing: the lock then stays, and the next wake tries again."""
    # Here, since heavy_work.py imports this module.
    import heavy_work
    try:
        said = step(heavy_work)
    except (Refusal, OSError) as error:
        said = f"heavy work: {error}"
    if said:
        print(said, file=sys.stderr)


def _runs_over(root, pr, by):
    """Whether every workflow run on the pull request's head had completed by `by`, in epoch seconds, a fork's run at
    the same commit aside. No run, more than one page of them, or a read that fails or is not its shape says no, so the wait goes on. So does a limit of
    GitHub's spent since: the wait slept until its reset and has yet to read what ended meanwhile."""
    if gh_limit.met_since(by):
        return False
    gh = path_which("gh")
    if not gh:
        return False

    def read(*args):
        code, out, _ = run_bounded([gh, *args], root, OVER_TIMEOUT)
        return out.decode("utf-8", errors="replace") if code == 0 else ""

    try:
        oid = read("pr", "view", str(pr), "--json", "headRefOid", "--jq", ".headRefOid").strip()
        if not _oid(oid):
            return False
        page = json.loads(read("api", f"repos/{{owner}}/{{repo}}/actions/runs?head_sha={oid}&per_page=100"))
        runs = page["workflow_runs"]
        if len(runs) != page["total_count"]:
            return False
        own = [run for run in runs
               if (run["head_repository"] or {}).get("full_name") == run["repository"]["full_name"]]
        return bool(own) and all(
            run["status"] == "completed" and datetime.fromisoformat(run["updated_at"]).timestamp() <= by
            for run in own)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _result_path(worktree, run, gid):
    return Path(worktree) / "artifacts" / "dispatch" / run / f"{gid}.json"


def _notice(directory, gid):
    return (Path(directory) / f"{gid}.hang-notice").resolve()


def _wait_watching(child, given, watch, held, landing=None, load=None):
    """The executor's output once it exits, its commands watched for a hang meanwhile (*A hung command*). The pipes
    are read on a thread of their own, as `communicate` reads them; a watch step that fails judges nothing."""
    done = []
    reader = threading.Thread(target=lambda: done.append(child.communicate(given)), daemon=True)
    reader.start()
    while True:
        reader.join(HANG_STEP)
        if not reader.is_alive():
            break
        try:
            slept = held.look()
            if slept:
                watch.woke = slept[-1][1]
            watch.step(time.time())
        except Exception as error:
            # The watch is best effort; the session record it would hold up is not.
            print(f"hang watch: {type(error).__name__}: {error}", file=sys.stderr)
        if load is not None:
            load.look(time.time())
        _follow_landing(landing)
    if not done:
        raise Refusal("the executor's output could not be read")
    return done[0]


def _launch(root, directory, run, gid, entry, flag=False, open_source=None):
    """Everything up to a started executor, which is returned with its prompt, start time and temp directory; a
    refusal starts none and leaves no temp directory."""
    # `launch` removed an earlier launch's pid file, so one here is an earlier `run`'s.
    earlier = (directory / f"{gid}.pid").exists()
    # A relaunch's earlier session was read, so it goes before the launch checks; a record this removal missed is
    # read as absent beside a marker or a refusal line. Its pid goes too: `result --refused` reads a pid file as an
    # executor started, and one this removal missed as the cautious side.
    notice = _notice(directory, gid)
    _remove_stale(
        directory / f"{gid}.json",
        directory / f"{gid}.session.json",
        directory / f"{gid}.pid",
        directory / f"{gid}{task_load.SUFFIX}",
        *notice.parent.glob(f"{notice.name}*"))
    # Until the executor's pid replaces it, the file names this process, which is alive while it launches: with no
    # file a `resume` in that window would read no executor and relaunch beside this one. A refusal removes it, so
    # `result` reads no pid file as nothing launched, as before.
    pid_file = directory / f"{gid}.pid"
    _write(pid_file, f"{os.getpid()}\n")
    try:
        return _start(root, directory, run, gid, entry, flag, pid_file, earlier, open_source)
    except BaseException:
        try:
            if pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass
        raise


def _start(root, directory, run, gid, entry, flag, pid_file, earlier=False, open_source=None):
    # The owner's stop file ends relaunches too, not only the next wake's launches.
    if (directory / "STOP").exists():
        raise Refusal("stop file: the owner ended the night, so nothing more launches")
    stopped = _stop_mark(directory, gid)
    if stopped is not None:
        raise Refusal(f"{gid} was stopped mid-run, so no relaunch takes it: {stopped}")
    # A relaunch takes the group's saved launch again, so what holds a launch is read again first: an issue paused or
    # closed since the launch is not taken again. A first launch's issues were read by `wake` just now.
    if (earlier or entry.get("status") in RELAUNCHED) and entry.get("kind") != "sync" and open_source is not None:
        held = _relaunch_hold(entry, gid, OpenIssues.of(open_source()), flag, lambda: _branch_merged(root, entry))
        if held:
            raise Refusal(f"{gid} is not relaunched: {held}")
    text = _prompt_for(directory, gid, entry, run, flag, _left_behind(root, entry, earlier))
    flag = model_flag(entry.get("model"))
    worktree = Path(root) / _field(entry, gid, "worktree", _path_text)
    if not worktree.is_dir():
        raise Refusal(f"{entry['worktree']} is not a directory")
    if entry.get("kind") == "sync":
        # A relaunch takes its <oid> from HEAD too, so what a crash left in the tree is held to the same head.
        try:
            _bound_to(root, entry["worktree"], _field(entry, gid, "oid", _oid))
        except Moved as moved:
            raise Refusal(f"{moved}{_landed(root, entry)}") from None
    command = list(CLAUDE_COMMAND) if CLAUDE_COMMAND else [path_which("claude")]
    if not command[0]:
        raise Refusal("no claude on PATH")
    result = _result_path(worktree, run, gid)
    _remove_stale(result)
    # A sync holds none; a description that passes over an issue of its group is refused before it is published.
    issues = _field(entry, gid, "issues", _numbers_list, [])
    share = share_environment(load_state(directory))
    scratch = executor_temp(root, run, gid)
    # Parallel executors sharing the system temp directory ran each other's scratch scripts. The marker makes the
    # task-list helper refuse the executor's writes: the dispatcher is the list's one writer while it runs.
    # An inherited ANTHROPIC_API_KEY outranks the owner's subscription login in a headless claude, so it is dropped.
    # The npm `claude.cmd` shim runs a bare `node`, which Windows looks for in the worktree before PATH, and any
    # merged branch can put one there: NO_CWD_SEARCH turns that search off, set once whatever case it came in.
    env = {name: value for name, value in os.environ.items()
           if name not in ("ANTHROPIC_API_KEY", DISPATCH_ISSUES, SEATS_ENV) and name.upper() != NO_CWD_SEARCH.upper()}
    # Its command limits are its own, whatever the dispatcher inherited, and two hooks read their files here.
    session = str(uuid.uuid4())
    env.update({
        "TMP": str(scratch),
        "TEMP": str(scratch),
        "TMPDIR": str(scratch),
        DISPATCHED: "1",
        NO_CWD_SEARCH: "1",
        **hang_watch.LIMITS,
        hang_watch.NOTICE_ENV: str(_notice(directory, gid)),
        RESULT_ENV: result.resolve().as_posix(),
        SESSION_ENV: session,
        **share})
    if issues:
        env[DISPATCH_ISSUES] = " ".join(str(number) for number in sorted(set(issues)))
    started = now()
    # The permission mode is the settings' own, never a flag here (spec section 6.2); the prompt goes on stdin.
    try:
        child = subprocess.Popen(
            [*command, "-p", "--output-format", "json", "--model", flag, "--session-id", session, *headless_settings()],
            cwd=worktree,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **OWN_SESSION)
    except OSError as error:
        _remove_temp(scratch)
        raise Refusal(f"could not start claude: {error}") from None
    try:
        _write(pid_file, f"{child.pid}\n")
    except Refusal:
        # An executor resume cannot see would be relaunched over; Popen.kill is the intended stop here.
        child.kill()
        child.wait()
        _remove_temp(scratch)
        raise
    return child, text, started, scratch


def _stop_mark(directory, gid):
    """Why `stop-group` stopped the group, or None where it left no mark."""
    path = Path(directory) / f"{gid}{STOPPED_MARK}"
    if not path.exists():
        return None
    try:
        data = json.loads(_read(path))
    except (OSError, ValueError):
        data = None
    said = data.get("reason") if isinstance(data, dict) else None
    # A mark that cannot be read is still a stop: its presence is the conductor's word, its text only the why.
    return one_line(said) if isinstance(said, str) and said.strip() else "no reason given"


def _branch_merged(root, entry):
    """Whether the group's branch has a merged PR into main and none open; a read that fails says no."""
    branch = entry.get("branch")
    if not isinstance(branch, str) or not BRANCH_NAME.fullmatch(branch):
        return False
    try:
        return pr_merged(root, branch)
    except Refusal:
        return False


def _relaunch_hold(entry, gid, listed, flag, merged=lambda: False):
    """Why a relaunch may not start, as a launch reads its issues: one no longer open, or labelled to hold a launch;
    `flag` is --berserk, which lifts `question` as it does for a launch, and never `agent-skip`. An issue the group's own merged PR closed
    holds nothing: the relaunch's /ship reads that merge and reports it, where a hold would send it back unread."""
    held = []
    closed_by_merge = None
    for number in _field(entry, gid, "issues", _numbers_list, []):
        labels = listed.labels.get(number, frozenset())
        if number not in listed:
            if closed_by_merge is None:
                closed_by_merge = merged()
            if not closed_by_merge:
                held.append(f"#{number} is no longer open")
        elif OWNERS_LABEL in labels:
            held.append(f"#{number} is labelled {OWNERS_LABEL}")
        elif not flag and "question" in labels:
            held.append(f"#{number} is labelled question")
        else:
            held += [f"#{number} is labelled {label}" for label in HOLDING_LABELS if label in labels][:1]
    return "; ".join(held)


def stop_group(root, run, gid, reason):
    """Mark a group a conductor or the owner stopped mid-run, so its ended executor is read as stopped, never
    relaunched; the mark is set before the executor is ended, or a `result` between the two reads a crash."""
    directory = run_dir(root, run)
    status = _entry(load_state(directory), gid).get("status")
    if status not in ACTIVE:
        raise Refusal(f"{gid} is {status or 'not launched'}, so no executor of it is left to stop")
    if not reason.strip():
        raise Refusal("stop-group takes a --reason the report names")
    _write(
        directory / f"{gid}{STOPPED_MARK}",
        json.dumps({"reason": one_line(reason), "at": now().isoformat()}, ensure_ascii=False) + "\n")
    return f"stopped {gid}: its executor's end reads as stopped, and no relaunch takes it"


def executor_temp(root, run, gid):
    """A new temp directory for one executor's launch, outside every checkout, where refresh-index.py's worker and
    guard-git-argv.py's scratch checkouts expect it; mkdtemp makes it private, under a name nobody could plant first.
    """
    base = TEMP_ROOT or tempfile.gettempdir()
    try:
        return Path(tempfile.mkdtemp(prefix=f"dispatch-{Path(root).resolve().name}-{run}-{gid}-", dir=base)).resolve()
    except OSError as error:
        raise Refusal(f"could not create the executor's temp directory under {base}: {error}") from None


def _remove_temp(scratch, tries=TEMP_TRIES):
    """Remove a temp directory once its process has exited, and say whether it is gone. Never raises: what stays must
    not stop `run` writing the session record or the refusal that follows.

    It is renamed first, which Windows refuses while anything in it is open, so one in use is left whole; a browser's or
    a compiler's children hold it for a moment past their parent, hence the tries. POSIX refuses no such rename."""
    doomed = Path(f"{scratch}{REMOVING}")
    for left in reversed(range(tries)):
        try:
            os.rename(scratch, doomed)
        except FileNotFoundError:
            pass
        except OSError:
            if left:
                time.sleep(TEMP_PAUSE)
            continue
        shutil.rmtree(_whole_path(doomed), onexc=_writable_first)
        if not os.path.lexists(doomed):
            return True
        if left:
            time.sleep(TEMP_PAUSE)
    return False


def _whole_path(path):
    """`path` without Windows' 260-character limit, which a checkout in a folder nested in a night's passes."""
    return f"\\\\?\\{Path(path).absolute()}" if os.name == "nt" else str(path)


def _writable_first(remove, path, _error):
    """What `rmtree` could not remove, tried once more with the read-only bit off, which git sets on every object and
    Windows refuses to delete over; never through a link, whose target is another's."""
    with contextlib.suppress(OSError):
        if not (os.path.islink(path) or os.path.isjunction(path)):
            os.chmod(path, stat.S_IRWXU)
        if remove in (os.unlink, os.rmdir):
            remove(path)


# What runs of the harness left in the temp directory

def _machine_temp():
    """The temp directory the harness's own are made in: above the outermost of them, where this process has one."""
    if TEMP_ROOT:
        return Path(TEMP_ROOT)
    root = Path(tempfile.gettempdir()).resolve()
    return next((folder.parent for folder in reversed((root, *root.parents)) if LEFT_NAME.fullmatch(folder.name)), root)


def _tree(folder):
    """(bytes, newest change) of a tree, following no link. What cannot be read counts as changed now, so it stays."""
    size, newest, todo = 0, os.lstat(folder).st_mtime, [_whole_path(folder)]
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for entry in entries:
                    found = entry.stat(follow_symlinks=False)
                    newest = max(newest, found.st_mtime)
                    if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                        todo.append(entry.path)
                    else:
                        size += found.st_size
        except OSError:
            newest = max(newest, time.time())
    return size, newest


def left_temp(days=LEFT_DAYS):
    """[(path, bytes)] of the directories the harness made in the temp directory in which nothing changed for `days`: by
    its own names in the shape `mkdtemp` gives them, the user's own, and never a link."""
    before, out = time.time() - days * 86400, []
    try:
        with os.scandir(_machine_temp()) as entries:
            found = [entry for entry in entries if LEFT_NAME.fullmatch(entry.name)]
    except OSError:
        return []
    for entry in sorted(found, key=lambda entry: entry.name):
        try:
            about = os.lstat(entry.path)
            if (not stat.S_ISDIR(about.st_mode) or entry.is_junction() or about.st_mtime > before
                    or hasattr(os, "getuid") and about.st_uid != os.getuid()):
                continue
            size, newest = _tree(entry.path)
        except OSError:
            continue
        if newest <= before:
            out.append((Path(entry.path), size))
    return out


def _left_text(left):
    return f"{len(left)} temporary folder{'' if len(left) == 1 else 's'}, {sum(size for _, size in left) / 1e6:.0f} MB"


def left_temp_line(days=LEFT_DAYS):
    """What older runs left, for a person: its count, its size and the command that removes it; None for nothing."""
    left = left_temp(days)
    return left and (f"Older runs left {_left_text(left)}, unchanged for {days} days, in {_machine_temp()}; the owner "
                     f"removes them with `py -3.14 .claude/scripts/dispatch_board.py left-temp --remove"
                     f"{'' if days == LEFT_DAYS else f' --days {days}'}`") or None


def remove_left_temp(days=LEFT_DAYS):
    """Remove what `left_temp` finds, for the owner alone; one line of what went, and one a folder that stayed."""
    if DISPATCHED in os.environ:
        raise Refusal("a /dispatch executor removes no folder an older run left: the owner starts that")
    left = left_temp(days)
    # One try each: a folder in use after days is not one that is about to come free.
    kept = [path for path, _ in left if not _remove_temp(path, tries=1)]
    return [
        f"removed {_left_text([item for item in left if item[0] not in kept])}",
        *(f"kept {path}: something in it is open or could not be removed" for path in kept)]


def _prune_worktrees(root):
    """A worktree the executor registered under its temp directory has just lost its target. Best effort, as the
    removal is: only a registration whose directory is gone goes, and a failure must not stop the session record."""
    try:
        git(root, "worktree", "prune")
    except Refusal:
        pass


def _remove_stale(*paths):
    for stale in paths:
        try:
            stale.unlink(missing_ok=True)
        except OSError as error:
            raise Refusal(f"could not remove the stale {stale}: {error}") from None


# What an executor returns (spec section 6.3)

@dataclass(frozen=True)
class Result:
    group: str
    issues: tuple[int, ...]
    outcome: str
    pr: int | None
    title: str | None
    merge_oid: str | None
    rounds: tuple[dict, ...]
    review_end: str | None
    filed: tuple[int | str, ...]
    reason: str | None
    workspace: dict
    decisions: tuple[str, ...]


@dataclass(frozen=True)
class Invalid:
    why: str


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _filed(value):
    """Whether `value` is an entry of a result's `filed`: this repository's issue by number, or `<repo>#<n>`."""
    return _number(value) or isinstance(value, str) and SIBLING_ISSUE.fullmatch(value) is not None


def _oid(value):
    return isinstance(value, str) and OID.fullmatch(value) is not None


def _result_problem(data, group, issues):
    if not isinstance(data, dict):
        return "not a JSON object"
    unknown = sorted(set(data) - set(RESULT_KEYS))
    missing = [key for key in RESULT_KEYS if key not in data]
    if unknown or missing:
        return f"keys: unknown {', '.join(unknown) or 'none'}; missing {', '.join(missing) or 'none'}"
    if data["group"] != group:
        return f"group {data['group']!r} is not {group}"
    given = data["issues"]
    if not isinstance(given, list) or not all(_number(n) for n in given) or sorted(given) != sorted(issues):
        return f"issues {given!r} are not {sorted(issues)}"
    outcome, review_end, pr, oid, reason = (data[k] for k in ("outcome", "review_end", "pr", "merge_oid", "reason"))
    if outcome not in OUTCOMES:
        return f"outcome {outcome!r} is not one of {', '.join(OUTCOMES)}"
    # A merge with no review end is a relaunch step 0 ended on a PR already merged, so no round ran; whether the
    # group was relaunched is the run's record, not this file's, so _unreviewed judges that.
    unreviewed = outcome != "merged" or data["rounds"] == []
    if review_end not in REVIEW_ENDS and not (review_end is None and unreviewed):
        return f"review_end {review_end!r} is not one of {', '.join(REVIEW_ENDS)}"
    if outcome == "merged" and not (_number(pr) and _oid(oid)):
        return "a merged result needs its pr number and the whole 40-character merge_oid"
    if (pr is not None and not _number(pr)) or (oid is not None and not _oid(oid)):
        return "pr or merge_oid is neither null nor a pr number and a whole oid"
    # The PR's title as /pr opened it; null where this session did not open the PR, as a relaunch onto a merge.
    if data["title"] is not None and not (isinstance(data["title"], str) and data["title"].strip()):
        return "title is neither null nor text"
    if outcome != "merged" and not (isinstance(reason, str) and reason.strip()):
        return f"a {outcome} result needs a reason"
    if reason is not None and not isinstance(reason, str):
        return "reason is not text"
    rounds = data["rounds"]
    if not isinstance(rounds, list):
        return "rounds is not a list"
    for n, item in enumerate(rounds, 1):
        if not (isinstance(item, dict) and sorted(item) == sorted(ROUND_KEYS) and item["kind"] in ROUND_KINDS
                and all(_count(item[key]) for key in ROUND_KEYS[1:])):
            return f"round {n} is not full or recheck with raised, fixed and refused counts"
    if not isinstance(data["filed"], list) or not all(_filed(n) for n in data["filed"]):
        return "filed is not a list of issue numbers and <repo>#<n>"
    space = data["workspace"]
    if not (isinstance(space, dict) and sorted(space) == ["removed", "worktree"]
            and isinstance(space["worktree"], str) and isinstance(space["removed"], bool)):
        return "workspace is not a worktree and whether it was removed"
    if not isinstance(data["decisions"], list) or not all(isinstance(d, str) for d in data["decisions"]):
        return "decisions is not a list of text"
    return None


def validate_result(data, group, issues):
    """The executor's result checked as untrusted data: any doubt is Invalid, a crash unless GitHub shows the merge."""
    why = _result_problem(data, group, issues)
    if why:
        return Invalid(why)
    return Result(
        data["group"],
        tuple(data["issues"]),
        data["outcome"],
        data["pr"],
        data["title"],
        data["merge_oid"],
        tuple(data["rounds"]),
        data["review_end"],
        tuple(data["filed"]),
        data["reason"],
        data["workspace"],
        tuple(data["decisions"]))


def load_result(path, group, issues):
    """None when the executor wrote nothing; otherwise its result or why it is not one."""
    try:
        raw = _regular(path, RESULT_CAP)
    except FileNotFoundError:
        return None
    except Refusal as why:
        return Invalid(str(why))
    if len(raw) > RESULT_CAP:
        return Invalid(f"larger than {RESULT_CAP} bytes")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return Invalid("not UTF-8 JSON")
    return validate_result(data, group, issues)


# How the session ended, and what the dispatcher does next (spec section 6.4)

@dataclass(frozen=True)
class SessionEnd:
    exit_code: int
    is_error: bool
    rate_limited: bool
    resets_at: datetime | None
    usage: dict[str, int]
    denials: list[str]
    session_id: str | None = None
    usage_source: str | None = None
    usage_models: dict[str, dict[str, int]] = field(default_factory=dict)
    cost_usd: float | None = None
    account_refused: str | None = None
    # Each denial's tool_use_id, in the order of `denials`; None where the envelope named none.
    denial_ids: tuple = ()
    # What the last message's closing verdict line asks the owner to run, as `verdict` reads it; and each refused
    # Bash command, its whitespace squeezed, which tells a command the session may run from one it was refused.
    verdict: tuple | None = None
    refused_commands: tuple = ()
    # The last message's last line: the reason a hand-back names, rather than a refusal the session outlived.
    last_line: str | None = None


def _envelope(stdout):
    try:
        value = json.loads(stdout)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


# The envelope's fields the executor writes: its closing text, and each refused call's input.
STEERED = ("result", "permission_denials")


def _fields(value, depth=0):
    """(key, value) for every field of an envelope at any depth, but those the executor writes."""
    if depth > 20:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if depth == 0 and key in STEERED:
                continue
            yield key, item
            yield from _fields(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            yield None, item
            yield from _fields(item, depth + 1)


def _parse_stamp(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return (stamp if stamp.tzinfo else stamp.astimezone()).astimezone(timezone.utc)


def _zone(name):
    if not name:
        return None
    try:
        return zoneinfo.ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        # Windows has no zone database without the tzdata package; local time is the fallback.
        return None


def _nearest_day(at, month, day):
    """`at` moved to that day of the year nearest to it, as a notice names no year; None for a day no year near has."""
    found = []
    for year in (at.year - 1, at.year, at.year + 1):
        with contextlib.suppress(ValueError):
            found.append(at.replace(year=year, month=month, day=day))
    return min(found, key=lambda each: abs(each - at), default=None)


def _text_reset(text, base):
    """The reset a limit notice names after a reset phrase: an ISO time or a day's after the session ended, else the
    next such clock time."""
    for match in RESET_PATTERN.finditer(text):
        if match["iso"]:
            stamp = _parse_stamp(match["iso"])
            if stamp and stamp > base:
                return stamp
            continue
        hour, minute, half = int(match["hour"]), match["minute"], match["half"]
        if minute is None and half is None:
            continue
        minute = int(minute or 0)
        if half:
            if not 1 <= hour <= 12:
                continue
            hour = hour % 12 + (12 if half[0].lower() == "p" else 0)
        if hour > 23 or minute > 59:
            continue
        local = base.astimezone(_zone(match["zone"]))
        at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if match["month"]:
            at = _nearest_day(at, MONTHS.index(match["month"].lower()) + 1, int(match["day"]))
            if at is None or at <= local:
                continue
        elif at <= local:
            at += timedelta(days=1)
        return at.astimezone(timezone.utc)
    return None


def _add_counts(earlier, later):
    earlier = earlier if isinstance(earlier, dict) else {}
    return {key: (earlier[key] if _count(earlier.get(key)) else 0) + later.get(key, 0) for key in TOKEN_KEYS
            if key in earlier or key in later}


def _spent(envelope):
    """(counts, the field they came from, each model's counts). `usage` holds the last model turn alone, and
    `modelUsage` the whole session, subagents included, so `usage` is read only for an envelope without model counts."""
    listed = envelope.get("modelUsage")
    models = {}
    for name, entry in listed.items() if isinstance(listed, dict) else ():
        counts = {key: entry[wire] for key, wire in zip(TOKEN_KEYS, MODEL_KEYS)
                  if _count(entry.get(wire))} if isinstance(entry, dict) else {}
        if counts:
            models[one_line(name, 80)] = counts
    if models:
        total = {}
        for counts in models.values():
            total = _add_counts(total, counts)
        return total, "modelUsage", models
    last = envelope.get("usage") if isinstance(envelope.get("usage"), dict) else {}
    usage = {key: last[key] for key in TOKEN_KEYS if _count(last.get(key))}
    return usage, "usage" if any(usage.values()) else None, {}


def _usage_sources(entry):
    """The fields a group's counts came from; counts with no such list predate it, so came from `usage`."""
    listed = entry.get("usage_sources")
    sources = [item for item in listed if isinstance(item, str) and item in USAGE_SOURCES] \
        if isinstance(listed, list) else []
    return sources or ["usage"]


def _cost(value):
    # json.loads also takes NaN, Infinity and an int no float holds.
    return float(value) if type(value) in (int, float) and 0 <= value < 1e9 else None


def session_end(raw):
    code = raw.get("exit")
    code = code if isinstance(code, int) and not isinstance(code, bool) else -1
    stdout = raw.get("stdout") if isinstance(raw.get("stdout"), str) else ""
    stderr = raw.get("stderr") if isinstance(raw.get("stderr"), str) else ""
    envelope = _envelope(stdout)
    flagged = envelope.get("is_error") if envelope else None
    is_error = code != 0 or not isinstance(flagged, bool) or flagged
    usage, source, models = _spent(envelope or {})
    listed = envelope.get("permission_denials") if envelope else None
    listed = listed if isinstance(listed, list) else []
    denials = [one_line(d.get("tool_name") or "unknown" if isinstance(d, dict) else d, 80) for d in listed]
    ids = tuple(d.get("tool_use_id") if isinstance(d, dict) and isinstance(d.get("tool_use_id"), str) else None
                for d in listed)
    limited, resets = False, None
    if is_error:
        fields = list(_fields(envelope)) if envelope else []
        refused = ((envelope or {}).get("api_error_status") == 429
                   or any(isinstance(v, str) and RATE_LIMIT_KIND.fullmatch(v) for _, v in fields))
        limited = refused or re.search(rf"\b{RATE_LIMIT_KIND.pattern}\b", stderr, re.IGNORECASE) is not None
        if limited:
            resets = next((s for s in (_parse_stamp(v) for k, v in fields if k in RESET_KEYS) if s), None)
            ended = _parse_stamp(raw.get("ended")) or now()
            # A session the API refused ends on that refusal, so its result is the CLI's notice, not a model turn.
            # stdout with no envelope is never read: nothing in it says who wrote it.
            notice = envelope.get("result") if refused and isinstance(envelope.get("result"), str) else ""
            resets = resets or _text_reset(f"{notice}\n{stderr}", ended)
    session = envelope.get("session_id") if envelope else None
    session = session if isinstance(session, str) and SESSION_ID.fullmatch(session) else None
    cost = _cost((envelope or {}).get("total_cost_usd"))
    last = envelope.get("result") if envelope and isinstance(envelope.get("result"), str) else ""
    commands = tuple(" ".join(d["tool_input"]["command"].split()) for d in listed
                     if isinstance(d, dict) and d.get("tool_name") == "Bash" and isinstance(d.get("tool_input"), dict)
                     and isinstance(d["tool_input"].get("command"), str) and d["tool_input"]["command"].strip())
    said = [text.strip() for text in last.splitlines() if text.strip()]
    return SessionEnd(
        code,
        bool(is_error),
        limited,
        resets,
        usage,
        denials,
        session,
        source,
        models,
        cost,
        _account_refused(envelope) if is_error else None,
        ids,
        verdict(last),
        commands,
        one_line(said[-1], 200) if said else None)


# The owner's standing rules close every reply on one verdict line, each command it owes on a line of its own under
# it, and a headless executor that writes one before its result ends its session there.
VERDICT_ASK = re.compile(r"(?:⚠️?\s*)?ACTION REQUIRED\s*[—–-]+\s*run:?(?P<command>.*)")
VERDICT_NONE = re.compile(r"(?:✅\s*)?NOTHING TO APPLY")
VERDICT_COMMAND = re.compile(r"(?:[-*]\s+|\d+\.\s+)?`?!\s*(?P<command>.+?)`?")


def _verdict_command(text):
    text = text.strip().strip("`").strip()
    return text[1:].strip() if text.startswith("!") else text


def verdict(last):
    """What an executor's last message ends asking the owner to run, a command each: () for a verdict that asks
    nothing, and None where the message does not end on a verdict line."""
    lines = [text.strip() for text in last.splitlines() if text.strip()] if isinstance(last, str) else []
    if lines and VERDICT_NONE.fullmatch(lines[-1]):
        return ()
    at = len(lines) - 1
    while at >= 0 and VERDICT_COMMAND.fullmatch(lines[at]):
        at -= 1
    ask = VERDICT_ASK.fullmatch(lines[at]) if at >= 0 else None
    if ask is None:
        return None
    commands = (ask["command"], *(VERDICT_COMMAND.fullmatch(text)["command"] for text in lines[at + 1:]))
    return tuple(command for command in map(_verdict_command, commands) if command)


def _refused_to_run(command, end):
    """Whether the session was refused `command`: a refused Bash call whose text, single-spaced, is its own. Containment
    either way would count a long command refused for a short refused one it holds, or for a longer one holding it."""
    return " ".join(command.split()) in end.refused_commands


def _account_refused(envelope):
    """The API's refusal of the account, on one line, or None: an `api_error` of 400 or 401 before a second turn.

    With no turn past the first nothing was done, so the result is the CLI's notice, as a rate limit's is."""
    if not envelope or envelope.get("terminal_reason") != "api_error":
        return None
    status, turns = envelope.get("api_error_status"), envelope.get("num_turns")
    if type(status) is not int or status not in ACCOUNT_STATUSES or type(turns) is not int or turns > 1:
        return None
    kind, notice = envelope.get("api_error_type"), envelope.get("result")
    said = [text for text in (kind, notice) if isinstance(text, str) and text.strip()]
    return one_line(f"{status} " + ": ".join(said) if said else str(status), 200)


def classify(end, result, crashes, now):
    if isinstance(result, Result):
        return {"merged": "merged-claimed", "handed-back": "handed-back", "stopped": "stopped"}[result.outcome]
    if end.rate_limited and end.resets_at is not None:
        return "window" if end.resets_at - now <= WINDOW else "week"
    # Nothing in the group was at fault, and every launch tonight would meet the same refusal, so no crash is counted.
    if end.account_refused is not None:
        return "account"
    # A verdict line ended the turn early. A command the session may run is its own to go on with, once, as after a
    # crash; one it was refused, or one its relaunch ended on again, is the owner's, asked as a script.
    if end.verdict is not None:
        if end.verdict and (crashes >= 1 or any(_refused_to_run(command, end) for command in end.verdict)):
            return "handed-back"
        return "relaunch" if crashes < 1 else "crash-hand-back"
    # 2026-11-01-dispatch-spike.md, Prompts: a call the auto classifier refused is a hand-back; a relaunch would
    # meet it again.
    if end.denials:
        return "handed-back"
    return "relaunch" if crashes < 1 else "crash-hand-back"


def alive(pid):
    # A pid past the C int is out of shape, as a hand-edited pid file can be, and no host hands one out: os.kill raises
    # OverflowError on it, and OpenProcess's DWORD would truncate one past 2**32, which could alias a live process.
    if not _number(pid) or pid > 0x7FFFFFFF:
        return False
    if os.name != "nt":
        # Signal 0 asks the kernel and delivers nothing, on Linux and macOS alike; `/proc` was Linux's alone, so on
        # macOS every executor read as dead. Never the probe on Windows, where os.kill terminates.
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            # Another user's process still exists; only a pid with no process behind it is dead.
            return True
        return True
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        # A process this user may not query still exists; only a pid with no process behind it is dead.
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == STILL_ACTIVE
    finally:
        kernel.CloseHandle(handle)


def project_slug(path):
    return re.sub(r"[^A-Za-z0-9-]", "-", path)


def _created(path):
    """When a transcript was started, or None where nothing says so or it is gone.

    `st_ctime` is creation time only on Windows: on Linux and macOS every append moves it, so another session's
    transcript still being written would pass as new. Where no creation time is kept, the first entry's timestamp
    stands in, which no append moves."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    birth = getattr(stat, "st_birthtime", None)
    if birth is not None:
        return birth
    if os.name == "nt":
        return stat.st_ctime
    return _first_entry_time(path)


def _first_entry_time(path, lines=50):
    """The first `timestamp` among a transcript's opening lines, in epoch seconds, or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for _ in range(lines):
                line = handle.readline()
                if not line:
                    break
                try:
                    stamp = json.loads(line).get("timestamp")
                    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
                except (ValueError, AttributeError, TypeError, RecursionError):
                    continue
    except OSError:
        return None
    return None


def transcript_path(worktree, session_id, since):
    """Where the owner can watch an executor: its session's .jsonl, else the newest one created since its launch."""
    folder = PROJECTS / project_slug(os.path.abspath(worktree))
    if session_id is not None:
        return str(folder / f"{session_id}.jsonl") if SESSION_ID.fullmatch(session_id) else None
    try:
        names = [name for name in os.listdir(folder) if name.endswith(".jsonl")]
    except OSError:
        return None
    # A file gone between the listing and its stat, or one not yet dated, is passed over rather than ending the look.
    found = [(created, str(folder / name)) for name in names if (created := _created(folder / name)) is not None]
    found = [item for item in found if item[0] >= since]
    return max(found)[1] if found else None


REVIEWER = "branch-reviewer"


def reviewer_spawned(transcript):
    """Whether the session's transcript shows a branch-reviewer spawn that was not refused; False when unreadable.

    A session that re-enters /ship after a compaction reports only the rounds it ran since, so its result can hold
    none though a round ran before it: the transcript is the session's own record of that round.
    """
    spawned, refused = set(), set()
    try:
        with open(transcript, encoding="utf-8") as handle:
            for line in handle:
                try:
                    message = json.loads(line).get("message")
                    parts = message.get("content")
                except (ValueError, AttributeError, RecursionError):
                    continue
                for part in parts if isinstance(parts, list) else []:
                    if not isinstance(part, dict):
                        continue
                    if (part.get("type") == "tool_use" and part.get("name") in ("Agent", "Task")
                            and isinstance(part.get("input"), dict) and part["input"].get("subagent_type") == REVIEWER):
                        spawned.add(part.get("id"))
                    elif part.get("type") == "tool_result" and part.get("is_error") is True:
                        refused.add(part.get("tool_use_id"))
    except (OSError, TypeError, UnicodeDecodeError):
        return False
    return bool(spawned - refused - {None})


def _pid(directory, gid):
    """The pid a group's pid file holds, or None when there is no file. A file that cannot be read, or holds no pid,
    is refused: read as no executor, it would let `resume` relaunch over one that is running."""
    path = Path(directory) / f"{gid}.pid"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refusal(f"its pid file cannot be read, so whether its executor runs is unknown: {error}") from None
    try:
        return int(text.strip())
    except ValueError:
        raise Refusal("its pid file holds no pid, so whether its executor runs is unknown") from None


def _running(directory, gid):
    """Whether a group's last executor still runs; a pid file `_pid` refuses is refused here too.

    The system hands an ended executor's pid out again, so a live pid alone may be another program's. `run` writes the
    session record once the executor has exited, and a launch removes it before it writes the next pid."""
    pid = _pid(directory, gid)
    return pid is not None and not (Path(directory) / f"{gid}.session.json").exists() and alive(pid)


def _read_already(directory, gid, entry):
    """Whether the session record on disk is one `result` already read, a relaunch's earlier session's."""
    try:
        started = json.loads(_read(Path(directory) / f"{gid}.session.json")).get("started")
    except (OSError, ValueError, AttributeError):
        return False
    return started is not None and started == entry.get("absorbed")


def _refused(directory, gid, entry):
    """Why this launch's last `run` launched nothing, on one line, or None when it launched or has not run.

    The marker sends the group back unread, so it counts only when no unread session record exists and it is no
    older than the launch; one beside an unread record is refused rather than either being picked.
    """
    path = Path(directory) / f"{gid}.refused.json"
    try:
        data = json.loads(_read(path))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        data = None
    # A relaunch refused before _launch removed the earlier record left one already read: it ended no launch.
    if (Path(directory) / f"{gid}.session.json").exists() and not _read_already(directory, gid, entry):
        raise Refusal(f"{gid} has both {path.name} and a session record, so which ended its launch is unknown")
    data = data if isinstance(data, dict) else {}
    at, launched = _parse_stamp(data.get("at")), _parse_stamp(entry.get("launched"))
    if at is None or launched is None or at < launched:
        # Not shown to be this launch's: an earlier launch's, or undated.
        return None
    why = data.get("refused")
    return one_line(why, 200) if isinstance(why, str) and why.strip() else f"{path.name} names no reason"


def _launch_time(directory, gid, entry):
    try:
        return os.stat(Path(directory) / f"{gid}.pid").st_mtime
    except OSError:
        stamp = _parse_stamp(entry.get("launched"))
        return stamp.timestamp() if stamp else 0.0


def _reason(decision, end, result):
    if isinstance(result, Result):
        return one_line(result.reason) if result.reason and decision != "merged-claimed" else None
    if decision in ("window", "week"):
        return f"resets {end.resets_at.isoformat()}"
    if decision == "account":
        return f"the API refused the account: {end.account_refused}"
    if end.verdict is not None and decision in ("relaunch", "crash-hand-back", "handed-back"):
        # At the width `verdict_script` holds the commands to, so the commands it writes are named whole.
        named = one_line("; ".join(end.verdict), VERDICT_COMMAND_CAP) or "no command"
        wrote = "no result" if result is None else f"an invalid result ({one_line(result.why, 200)})"
        if decision == "handed-back":
            why = ("it was refused" if any(_refused_to_run(command, end) for command in end.verdict)
                   else "the group has had its one relaunch")
            return f"it wrote {wrote} and ended asking the owner to run {named}, which {why}"
        said = f"it wrote {wrote} and ended its turn on a verdict line naming {named}"
        return said if decision == "relaunch" else f"a second session: {said}"
    if decision == "handed-back":
        # Where the session stopped is what its last message says; a refusal it worked around and outlived is not.
        if end.last_line:
            return f"it wrote no result, and its last message ends: {end.last_line}"
        return f"the session was refused {', '.join(sorted(set(end.denials)))} and wrote no result"
    crash = f"{'no result' if result is None else 'invalid result: ' + one_line(result.why, 200)}; exit {end.exit_code}"
    return crash if decision == "relaunch" else f"a second crash: {crash}"


UNREVIEWED = "merged with no review round"
# A relaunch: a status only a read session leaves, while the group still waits on an executor.
RELAUNCHED = ("relaunch", "window", "week", "account")


def _unreviewed(entry, result, crashes):
    """Whether a merge claims no round from a session that cannot have reviewed it in an earlier one (ruling R15).

    No rounds is a clean merge on a relaunch whose earlier session was read; from a first session it is one nobody
    reviewed, which lands but goes to Needs a human, unless absorb finds a reviewer in that session's transcript."""
    if not (isinstance(result, Result) and result.outcome == "merged" and not result.rounds):
        return False
    earlier = entry.get("absorbed") is not None
    # A refused account's session ran no turn past the first, so it reviewed nothing either.
    return not (earlier and (crashes >= 1 or entry.get("status") in RELAUNCHED and entry.get("status") != "account"))


def _unrecorded(directory, state, gid, entry, line):
    """A `run` that exited refused and left neither a marker from this launch nor a session record not yet read.

    An `account` hold, or `run`'s refusal on a `week` one, reached no _launch, so it keeps its hold unread. Else, no
    pid file means it launched nothing and could not write its marker; one means an executor ran unrecorded, which
    is how a pid file a refusal left is read, since _launch removes an earlier one first."""
    why = one_line(line, 200) if isinstance(line, str) and line.strip() else "no reason given"
    status = entry.get("status")
    # Neither hold below reached `_launch`, so its pid file is an earlier session's and is not read.
    if status == "account":
        # The group keeps its slot and its hold, and the line names the hold as a session that ended on it would.
        return [f"{gid}: account - run refused, the hold stands: {why}", "transcript: not found"]
    if status == "week" and f"{gid} is held until the week resets" in why:
        # A reset that passed after `run` looked frees the group for another `run`, which the runbook starts.
        decision = "relaunch" if _week_passed(entry, now()) else "week"
        return [f"{gid}: {decision} - run refused on the week's hold: {why}", "transcript: not found"]
    path = Path(directory) / f"{gid}.pid"
    if _running(directory, gid):
        raise Refusal(f"{gid} has no session record and its executor is still running")
    if path.exists():
        # It ran and may have merged, but nothing records how it ended, so a human reads its worktree.
        status, reason = "crash-hand-back", f"its executor ran and left no session record: {why}"
    else:
        status, reason = PRE_LAUNCH, f"run refused before launch, its marker unwritten: {why}"
    entry.update(status=status, reason=reason)
    save_state(directory, state)
    return [f"{gid}: {status} - {reason}", "transcript: not found"]


NO_RESULT_MERGED = "the executor left no valid result: its merge was read from GitHub"
LINGERED = "run ended the executor past its final turn"


def _rest_lines(path, issues):
    """The lines of an invalid result's `decisions` that say what became of an issue of the group, `#<n> part landed`
    or `#<n> left open`: a result refused for its shape, as A13's `rounds` of backend run 20261210-055329 was, still
    said what is left, and without the line `tasks place` holds the rest on the owner."""
    try:
        data = json.loads(_regular(path, RESULT_CAP).decode("utf-8"))
    except (OSError, Refusal, UnicodeDecodeError, ValueError, RecursionError):
        return ()
    decisions = data.get("decisions") if isinstance(data, dict) else None
    if not isinstance(decisions, list):
        return ()
    keys = {f"#{n}" for n in issues}
    return tuple(d for d in decisions if isinstance(d, str)
                 and ((m := PART_LANDED.fullmatch(" ".join(d.split()))) and f"#{m[1]}" in keys
                      or any(" ".join(d.split()).startswith(f"{key} left open:") for key in keys)))


def _merged_unreported(root, gid, entry, worktree, issues, rests=()):
    """The Result of an executor that merged and left none, or None: /ship step 0's finished predicate, asked here
    because all a relaunch could do is read the same merge. `verify` still holds it to GitHub; a read that fails or
    answers out of shape claims nothing, so the crash stands. `rests` are what an invalid result said of its issues."""
    branch = entry.get("branch")
    if not isinstance(branch, str) or not BRANCH_NAME.fullmatch(branch):
        return None
    tree = Path(root) / worktree
    try:
        if git(tree, *HELD).strip():
            return None
        tip = git(tree, "rev-parse", "HEAD").strip()
        # A sync's proof binds one head: a tree elsewhere stays `run`'s refusal, which the report's Syncs line names.
        if entry.get("kind") == "sync" and tip != entry.get("oid"):
            return None
        rows = json.loads(helper(root, "pr-for-branch.sh", branch))
        row = next(
            (r for r in rows if isinstance(r, dict) and r.get("state") == "MERGED"
             and r.get("baseRefName") == "main" and r.get("headRefOid") == tip),
            None)
        if row is None or not _number(row.get("number")):
            return None
        view = json.loads(helper(root, "pr-state.sh", str(row["number"])))
        merged = view.get("mergeCommit", {}).get("oid") if view.get("state") == "MERGED" else None
    except (Refusal, ValueError, TypeError, AttributeError):
        return None
    if not _oid(merged):
        return None
    return Result(
        gid,
        tuple(issues),
        "merged",
        row["number"],
        None,
        merged,
        (),
        None,
        (),
        None,
        {"worktree": worktree, "removed": False},
        (NO_RESULT_MERGED, *rests))


@_holding_state
def absorb(root, run, gid, run_refused=None):
    """Copy, validate and classify one executor's result and session, record them, and say what happened.

    `run_refused` is `run`'s refusal line, given after its exit 2; it is read only when there is no marker from this
    launch and no session record not yet read.
    """
    directory = run_dir(root, run)
    state = load_state(directory)
    entry = _entry(state, gid)
    if entry.get("status") not in ACTIVE:
        raise Refusal(f"{gid} is {entry.get('status') or 'not launched'}, not waiting on a result")
    refused = _refused(directory, gid, entry)
    if refused is not None:
        # Nothing ran, so there is no result to read: the slot is freed and the group goes back, never relaunched.
        reason = f"run refused before launch: {refused}"
        entry.update(status=PRE_LAUNCH, reason=reason)
        save_state(directory, state)
        return [f"{gid}: {PRE_LAUNCH} - {reason}", "transcript: not found"]
    record = directory / f"{gid}.session.json"
    try:
        raw = json.loads(_read(record))
    except FileNotFoundError:
        if run_refused is None:
            raise Refusal(f"{gid} has no session record; its executor has not exited") from None
        return _unrecorded(directory, state, gid, entry, run_refused)
    except ValueError:
        raise Refusal(f"{record} is not JSON") from None
    if not isinstance(raw, dict):
        raise Refusal(f"{record} is not a session record")
    if raw.get("started") is not None and raw.get("started") == entry.get("absorbed"):
        if run_refused is not None:
            # A relaunch refused before _launch removed the earlier, already read record: run's line is the evidence.
            return _unrecorded(directory, state, gid, entry, run_refused)
        raise Refusal(f"{gid}'s session record was already read")
    worktree = _field(entry, gid, "worktree", _path_text)
    source = _result_path(Path(root) / worktree, run, gid)
    copy = directory / f"{gid}.json"
    # With none in the worktree, a copy already here is this launch's: an executor wrote it to the main checkout's run
    # directory, as H22 of run 20261108-071135 did, since the launch removed any earlier one before starting it and an
    # unread record is proof that removal ran.
    issues = _field(entry, gid, "issues", _numbers_list)
    unread = None
    try:
        if os.path.lexists(source):
            content = _regular(source, RESULT_CAP)
            # The run directory is one an executor has written to, so a link left at the copy's name is removed, not
            # written through.
            copy.unlink(missing_ok=True)
            with os.fdopen(
                os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)),
                "wb"
            ) as handle:
                handle.write(content)
    except Refusal as why:
        unread = Invalid(str(why))
    except OSError as error:
        raise Refusal(f"could not copy {source}: {error}") from None
    result = unread or load_result(copy, gid, issues)
    if not isinstance(result, Result):
        rests = _rest_lines(copy, issues) if isinstance(result, Invalid) and unread is None else ()
        result = _merged_unreported(root, gid, entry, worktree, issues, rests) or result
    end = session_end(raw)
    crashes = _field(entry, gid, "crashes", _count, 0)
    transcript = transcript_path(str(Path(root) / worktree), end.session_id, _launch_time(directory, gid, entry))
    # Only a transcript the envelope names is this session's: the newest-file fallback may be another's.
    named = transcript if end.session_id is not None else None
    decision = classify(end, result, crashes, now())
    reason = _reason(decision, end, result)
    # A session a conductor or the owner stopped ends with no result, as a crash, a deny met on the way or a rate limit
    # can; its mark says which. A week or account end is the whole night's, and stays one.
    stopped = (_stop_mark(directory, gid) if not isinstance(result, Result)
               and decision in ("relaunch", "crash-hand-back", "handed-back", "window") else None)
    if stopped is not None:
        decision, reason = "stopped", f"stopped mid-run: {stopped}"
    if decision in ("relaunch", "crash-hand-back") and isinstance(raw.get("ended_hung"), str):
        reason = f"{'' if decision == 'relaunch' else 'a second crash: '}run ended it: {one_line(raw['ended_hung'])}"
    written = None
    if decision == "handed-back" and not isinstance(result, Result) and end.verdict:
        try:
            script = verdict_script(Path(root) / worktree, gid, issues, end.verdict)
            written = _sha256(Path(root) / worktree / script)
            reason = f"{reason}: {script} runs it once the owner approves"
        except (Refusal, OSError) as why:
            reason = f"{reason}; no script was written: {one_line(why, 200)}"
    waits = None
    # An approved launch never yields: the owner's one yes is one launch, and its rows wait on them again after it.
    if (decision == "handed-back" and isinstance(result, Result) and entry.get("kind") != "sync"
            and not entry.get("approved") and _stop_mark(directory, gid) is None
            and _yields_from(Path(root) / worktree, entry.get("branch"))):
        waits = ON_NETWORK if _on_network(result) else (_on_runner(result, now()) or _on_red(result, issues)
                                                        or yield_waits(result.decisions))
    earlier_yields = entry["yields"] if _count(entry.get("yields")) else 0
    if waits and earlier_yields >= YIELDS_IN_A_ROW:
        waits, reason = None, f"it yielded its seat {earlier_yields} times in a row and is held again: {reason}"
    elif waits:
        decision, reason = YIELDED, f"{waits_text(waits)}; {reason}"
        entry.update(waits=waits, yields=earlier_yields + 1)
    flagged = _unreviewed(entry, result, crashes) and not _merged_as_reviewed(root, entry, result)
    seen = flagged and reviewer_spawned(named)
    unreviewed = flagged and not seen
    if unreviewed:
        reason = UNREVIEWED
    # Summed over every session the group ran this move, so a relaunched group is not reported as its last session.
    spent = entry.get("usage") if isinstance(entry.get("usage"), dict) else {}
    sources = _usage_sources(entry) if any(spent.values()) else []
    if end.usage_source and end.usage_source not in sources:
        sources.append(end.usage_source)
    models = entry.get("usage_models") if isinstance(entry.get("usage_models"), dict) else {}
    models = {**models, **{name: _add_counts(models.get(name), counts) for name, counts in end.usage_models.items()}}
    costs = [cost for cost in (_cost(entry.get("cost_usd")), end.cost_usd) if cost is not None]
    # A session with none of modelUsage, usage and total_cost_usd spent an unknown amount, so the row says so.
    uncounted = _uncounted(entry) + (not end.usage_source and not end.usage_models and end.cost_usd is None)
    # Whether a session ran before the refused one, which `resume` reads when it lifts the hold.
    if decision == "account":
        entry["account_from"] = entry.get("status")
    entry.update(
        status=decision,
        absorbed=raw.get("started"),
        exit=end.exit_code,
        session_id=end.session_id,
        usage=_add_counts(spent, end.usage),
        usage_sources=sources,
        usage_models=models,
        cost_usd=sum(costs) if costs else None,
        usage_uncounted=uncounted,
        denials=end.denials,
        reason=reason,
        unreviewed=unreviewed,
        review_seen="transcript" if seen else None,
        verdict_relaunch=decision == "relaunch" and bool(end.verdict),
        verdict_sha256=written)
    if decision in ("relaunch", "crash-hand-back"):
        entry["crashes"] = crashes + 1
    begun = _rebases(Path(root) / worktree)
    before = entry.get("rebases_before")
    entry["rebases"] = None if begun is None else max(0, begun - (before if isinstance(before, int) else 0))
    if end.resets_at is not None:
        entry["resets_at"] = end.resets_at.isoformat()
    if isinstance(result, Result):
        # A sync's pull request is its group's: a result may name none, and `verify` reads no other.
        entry.update(
            pr=entry.get("pr") if entry.get("kind") == "sync" else result.pr,
            title=result.title,
            merge_oid=result.merge_oid,
            filed=list(dict.fromkeys([*(entry.get("filed") or []), *result.filed])),
            review_end=result.review_end,
            rounds=list(result.rounds),
            decisions=list(result.decisions),
            reviewed=_reviewed_by(entry, result),
            checks_stop=_checks_stop(entry, result) if _stop_mark(directory, gid) is None else None)
        if entry["checks_stop"]:
            entry["branch"] = _stop_branch(root, entry, result.pr)
        hold = sync_hold(result.decisions) if entry.get("kind") == "sync" and decision == "handed-back" else None
        if entry.get("kind") == "sync" and decision == "handed-back" and not hold and (
                _on_network(result) or _on_runner(result, now())):
            # Held over no issue, so the next look at it takes it again.
            hold = {"until": "closed", "issues": []}
        red = _on_red(result, issues) if entry.get("kind") == "sync" and decision == "handed-back" and not hold else None
        if red:
            hold = {"until": "closed", "issues": [f"#{number}" for number in red["red"]]}
        if hold:
            entry["held"] = {**hold, "at": raw.get("ended")}
    if isinstance(raw.get("lingered"), str):
        # Among the decisions, so a recurrence shows on the group's lines in the report.
        earlier = entry.get("decisions") if isinstance(entry.get("decisions"), list) else []
        entry["decisions"] = [*earlier, f"{LINGERED}: {one_line(raw['lingered'], 200)}"]
    hangs = [hang for hang in raw.get("hangs") if isinstance(hang, dict)] if isinstance(raw.get("hangs"), list) else []
    if hangs:
        entry["hangs"] = (entry.get("hangs") if isinstance(entry.get("hangs"), list) else []) + hangs
    entry["transcript"] = transcript
    save_state(directory, state)
    shown = entry["transcript"] if entry["transcript"] and os.path.isfile(entry["transcript"]) else "not found"
    parts = [f"{gid}: {decision}"]
    if isinstance(result, Result) and result.pr:
        parts.append(f"pr #{result.pr}")
    if reason:
        parts.append(f"- {reason}")
    if end.denials:
        parts.append(f"[denials: {len(end.denials)}]")
    return [" ".join(parts), f"transcript: {shown}"]


def _rebases(tree):
    """How many times git-rebase-onto-main.sh began a rebase in the worktree `tree`, by its own HEAD's log, or None where
    git cannot say. A rewrite of the branch's messages replays onto a commit of its own, not onto that name."""
    try:
        return git(tree, "reflog", "show", "--format=%gs", "HEAD").count("(start): checkout refs/remotes/origin/main")
    except (Refusal, OSError):
        return None


def _yields_from(tree, branch):
    """Whether `tree` is on `branch` with no hand-off to the owner made at its head: a script left for them is a
    hand-back whatever else its session waits for. A record at another head is one an earlier session left."""
    try:
        if git(tree, "branch", "--show-current").strip() != branch:
            return False
        if not os.path.lexists(tree / RESUME_RECORD):
            return True
        record = json.loads(_bounded_text(tree / RESUME_RECORD))
        return isinstance(record, dict) and _oid(record.get("head")) \
            and record["head"] != git(tree, "rev-parse", "HEAD").strip()
    except (Refusal, OSError, ValueError, RecursionError):
        return False


def _merge_problem(root, pr, oid, branch):
    """Where GitHub contradicts the claim, or None: merged, at this oid, from this branch, into main. A merge named only
    by a `merged #<n> from <branch>` line, not `pr`, claims no oid and passes None: any whole merge commit is its own.

    A read that fails or answers out of shape is a Refusal, not a contradiction: the claim stays to be checked again.
    """
    if (not _number(pr) or not (oid is None or _oid(oid)) or not isinstance(branch, str)
            or not BRANCH_NAME.fullmatch(branch)):
        raise Refusal("the claim in state.json names no pr, whole oid or branch")
    try:
        view = json.loads(helper(root, "pr-state.sh", str(pr)))
        listed = json.loads(helper(root, "pr-for-branch.sh", branch))
    except Refusal as error:
        raise Refusal(f"GitHub could not be read: {error}") from None
    except ValueError:
        raise Refusal("GitHub's answer was not JSON") from None
    if not isinstance(view, dict) or not isinstance(listed, list):
        raise Refusal("GitHub's answer has another shape")
    if view.get("state") != "MERGED":
        return f"#{pr} is {view.get('state')}, not MERGED"
    commit = view.get("mergeCommit")
    merged = commit.get("oid") if isinstance(commit, dict) else None
    if merged != oid and not (oid is None and _oid(merged)):
        return f"#{pr} merged as {merged}, not {oid or 'a whole oid'}"
    mine = next((p for p in listed if isinstance(p, dict) and p.get("number") == pr), None)
    if mine is None:
        return f"#{pr} is not a pull request from {branch}"
    if mine.get("state") != "MERGED" or mine.get("baseRefName") != "main":
        return f"#{pr} from {branch} is {mine.get('state')} into {mine.get('baseRefName')}, not merged into main"
    heads = (mine.get("headRefOid"), view.get("headRefOid"))
    if not all(_oid(head) for head in heads) or heads[0] != heads[1]:
        return f"#{pr}'s head is not {branch}'s"
    return None


def _follow_up_problem(root, pr, branch, issues):
    """Why a merge from a branch the group did not record is not its follow-up, or None: its body names every issue of
    the group, as the helpers that publish a dispatched description already ask of it."""
    try:
        view = json.loads(helper(root, "pr-closure-input.sh", str(pr)))
    except Refusal as error:
        raise Refusal(f"GitHub could not be read: {error}") from None
    except ValueError:
        raise Refusal("GitHub's answer was not JSON") from None
    body = view.get("body") if isinstance(view, dict) else None
    if not isinstance(body, str):
        raise Refusal("GitHub's answer has another shape")
    unnamed = sorted(set(issues) - {int(n) for n in BODY_ISSUE.findall(body)})
    if not issues or unnamed:
        return (f"#{pr} is from {branch}, which the group did not record, and its body does not name "
                f"{_issues_text(unnamed) if unnamed else 'the group, which holds no issue'}")
    return None


def _merges_problem(root, entry):
    """Where GitHub contradicts any merge the group claims, or None. `pr` is from the branch a `merged #<n> from
    <branch>` line gives it, else the recorded one; each other line is a merge of its own. One from a branch the group
    did not record is its follow-up only where its body names the group's issues."""
    recorded, pr = entry.get("branch"), entry.get("pr")
    if not _oid(entry.get("merge_oid")):
        raise Refusal("the claim in state.json names no pr, whole oid or branch")
    decisions = entry.get("decisions") if isinstance(entry.get("decisions"), list) else []
    named = {}
    for m in (MERGED_FROM.fullmatch(" ".join(d.split())) for d in decisions if isinstance(d, str)):
        if m and named.setdefault(int(m[1]), m[2]) != m[2]:
            return f"#{m[1]} is named as merged from both {named[int(m[1])]} and {m[2]}"
    bad = next((head for head in named.values() if not BRANCH_NAME.fullmatch(head)), None)
    if bad is not None:
        return f"{one_line(bad, 200)} is not a branch name"
    claims = [(pr, entry.get("merge_oid"), named.pop(pr, recorded))]
    claims += [(number, None, head) for number, head in sorted(named.items())]
    # A follow-up comes after the group's own merge, so lines cannot move every claim off the recorded branch.
    if all(head != recorded for _, _, head in claims):
        return f"none of the merges it names is from {recorded}"
    for number, oid, head in claims:
        why = _merge_problem(root, number, oid, head)
        if why is None and head != recorded:
            why = _follow_up_problem(root, number, head, _entry_issues(entry))
        if why:
            return why
    return None


# How `verify` begins the reason of a group that claimed a merge it could not confirm, merged or not.
UNVERIFIED = "merge not verified: "


@_holding_state
def verify(root, run, gid):
    directory = run_dir(root, run)
    state = load_state(directory)
    entry = _entry(state, gid)
    if entry.get("status") != "merged-claimed":
        raise Refusal(f"{gid} is {entry.get('status') or 'not launched'}, not a claimed merge")
    why = _merges_problem(root, entry)
    if why:
        why = one_line(why)
        entry.update(status="stopped", reason=f"{UNVERIFIED}{why}")
        save_state(directory, state)
        return 3, f"not verified: {why}"
    entry["status"] = "verified"
    save_state(directory, state)
    return 0, f"verified {entry['merge_oid']}"


# How a sync can end: `tasks done` and `back` close a group by its rows, and a sync holds none.
SYNC_ENDED = ("verified", "window", *HANDED)


def _worktree_kept(root, entry):
    worktree = entry.get("worktree")
    return _path_text(worktree) and (Path(root) / worktree).is_dir()


def _offer_sync_heads(root, drop, refs):
    """One line for each sync head among `refs` offered to the `drop` helper, which alone decides whether it goes."""
    for ref in refs:
        branch = ref.removeprefix("refs/heads/")
        if not SYNC_HEAD.fullmatch(branch):
            continue
        try:
            yield one_line(helper(root, drop, branch))
        except Refusal as kept:
            # Exit 4 is the helper's last check: the branch merged or was superseded, and only a worktree keeps it.
            if not str(kept).startswith(f"git-branch-drop.sh {branch} exited 4:"):
                yield f"kept {branch}: {kept}"
                continue
            try:
                tree = _remove_sync_tree(root, branch)
                yield f"removed {tree}; {one_line(helper(root, drop, branch))}"
            except Refusal as still:
                yield f"kept {branch}: {still}"


def _remove_sync_tree(root, branch):
    """Remove the worktree that holds an ended sync's branch, and say which: a clean one, as the helper asks, that no
    live executor and no sync the newest run has yet to close needs. An older run closes nothing more."""
    for path in Path(root).glob("artifacts/dispatch/*/sync-*.pid"):
        if _running(path.parent, path.stem) and _entry(load_state(path.parent), path.stem).get("branch") == branch:
            raise Refusal(f"{path.stem}'s executor from run {path.parent.name} is still running")
    # A Dependabot night is a run there too, which may open beside this one and holds no sync.
    runs = sorted(p for p in Path(root).glob("artifacts/dispatch/*") if RUN_NAME.fullmatch(p.name) and not _deps_run(p))
    for gid, entry in load_state(runs[-1]).get("groups", {}).items() if runs else ():
        if (isinstance(entry, dict) and entry.get("kind") == "sync" and entry.get("branch") == branch
                and entry.get("status") != "closed"):
            raise Refusal(f"{gid} is {entry.get('status')} in run {runs[-1].name}, not closed")
    listed = _worktree_branches(git(root, "worktree", "list", "--porcelain"))
    held = next((path for path, ref in listed.items() if ref == f"refs/heads/{branch}"), None)
    if held is None:
        raise Refusal("a rebase or bisect in a worktree still holds it")
    tree = f".claude/worktrees/{os.path.basename(held)}"
    if _same_path(os.path.join(root, tree)) != held:
        raise Refusal(f"its worktree {_slash(held)} is not under .claude/worktrees")
    helper(root, "git-worktree-remove.sh", tree, branch)
    return tree


def sync_drop(root):
    """Origin's merged sync heads, then the local ones: an origin that cannot be read is a line, not the end of both.

    Each line comes as its head is done, so a run the dispatcher's timeout cuts short still says what it deleted.
    """
    said = False
    try:
        listed = git(root, "ls-remote", "--heads", "origin", "refs/heads/chore/harness-sync-*")
    except Refusal as unread:
        listed = ""
        said = True
        yield f"origin's sync heads were not read: {one_line(str(unread), 200)}"
    for line in _offer_sync_heads(root, "git-sync-head-drop.sh", [row.split()[-1] for row in listed.splitlines()]):
        said = True
        yield line
    local = git(root, "for-each-ref", "--format=%(refname)", "refs/heads/chore/harness-sync-*")
    for line in _offer_sync_heads(root, "git-branch-drop.sh", local.splitlines()):
        said = True
        yield line
    if not said:
        yield "no sync branch"


@_holding_state
def sync_close(root, run, gid):
    directory = run_dir(root, run)
    state = load_state(directory)
    entry = _entry(state, gid)
    if entry.get("kind") != "sync":
        raise Refusal(f"{gid} is not a sync group; tasks done and back close its rows")
    # Every active status is read for a live executor and an unread exit, a kept worktree's too: a relaunch keeps
    # `window`, which a sync may otherwise close, while its executor runs.
    if entry.get("status") in ACTIVE:
        if _running(directory, gid):
            raise Refusal(f"{gid}'s executor is still running")
        record = directory / f"{gid}.session.json"
        if _refused(directory, gid, entry) is not None or (record.exists()
                                                            and not _read_already(directory, gid, entry)):
            raise Refusal(f"{gid} has an exit not yet read; run result first")
    if entry.get("status") in ACTIVE and not _worktree_kept(root, entry):
        # Nothing can relaunch it, and it would hold `wake` and `sync-launch` all night. It may have merged or left
        # work, so it ends as a hand-back, which the report puts before a human.
        entry.update(status="crash-hand-back", reason="its worktree is gone, so how its executor ended is unknown")
        save_state(directory, state)
    elif entry.get("status") not in SYNC_ENDED:
        raise Refusal(f"{gid} is {entry.get('status') or 'not launched'}, not a sync that ended")
    _close(directory, gid, "closed")


def _week_passed(entry, current):
    # A week's reset that cannot be read is taken as not yet come: relaunching into the limit wastes the night.
    stamp = _parse_stamp(entry.get("resets_at"))
    return stamp is not None and stamp < current


def window_wait(resets_at, now):
    if resets_at <= now:
        return 0.0
    return min((resets_at - now).total_seconds() + 60, WINDOW.total_seconds())


def wait(root, run, gid):
    # A machine asleep at the reset would relaunch nothing.
    with awake.Awake():
        return _wait(root, run, gid)


def _wait(root, run, gid):
    directory = run_dir(root, run)
    entry = _entry(load_state(directory), gid)
    resets = _parse_stamp(entry.get("resets_at"))
    if entry.get("status") != "window" or resets is None:
        raise Refusal(f"{gid} is {entry.get('status') or 'not launched'}, not waiting on a window")
    total = left = window_wait(resets, now())
    landing = _landing_follower(root, entry)
    # In steps, so the owner's stop file ends a five-hour wait within a minute; a reset already past still reads it.
    # A stop-group mark ends it too, and the `run` that follows refuses on it, so the group goes back at once.
    while True:
        if (directory / "STOP").exists():
            return "stop file: yes"
        stopped = _stop_mark(directory, gid)
        if stopped is not None:
            return f"{gid} was stopped mid-run: {stopped}"
        if left <= 0:
            break
        _follow_landing(landing)
        step = min(60.0, left)
        SLEEP(step)
        left -= step
    return f"waited {total:.0f} s"


# The seven_day window exists only to mods inside a running session (2026-11-01-dispatch-spike.md, Weekly figure),
# so no script reads it. A source, when one is found, returns {"percentUsed": <0 to 100>, "resetsAt": <ISO stamp>}.
WEEKLY_SOURCE = None
WEEKLY_STOP_PERCENT_LEFT = 1


@dataclass(frozen=True)
class WeeklyReading:
    percent_left: float
    resets_at: datetime


class ReadingFailed(Exception):
    pass


def read_weekly(source=WEEKLY_SOURCE):
    """The week's figure, or None when there is no source to read it from; a source that fails raises."""
    if source is None:
        return None
    try:
        raw = source()
        used, stamp = raw["percentUsed"], raw["resetsAt"]
        if isinstance(used, bool) or not isinstance(used, (int, float)) or not 0 <= used <= 100:
            raise ValueError(f"percentUsed {used!r} is not a number from 0 to 100")
        resets = datetime.fromisoformat(stamp)
        if resets.tzinfo is None:
            raise ValueError(f"resetsAt {stamp!r} has no zone")
    except Exception as error:
        raise ReadingFailed(str(error) or type(error).__name__) from None
    return WeeklyReading(100.0 - used, resets)


def week_ends_night(reading):
    # Only a reading ends the night on the week; an unread or failed one never does.
    return reading is not None and reading.percent_left <= WEEKLY_STOP_PERCENT_LEFT


def usage_line(reading, failure):
    if failure is not None:
        return f"weekly: reading failed: {failure}"
    if reading is None:
        # read_weekly returns None only without a source, which the spike found none of (WEEKLY_SOURCE's comment).
        return "weekly: not read, no source is set"
    return f"weekly: {reading.percent_left:g}% left, resets {reading.resets_at.isoformat()}"


def take_reading(directory, source):
    """Read the week, record it in state.json, and return the reading and the failure, one of them None."""
    reading = failure = None
    try:
        reading = read_weekly(source)
    except ReadingFailed as error:
        failure = str(error)
    with state_lock(directory):
        state = load_state(directory)
        usage = state.setdefault("usage", {})
        stamp = now().isoformat()
        if failure is not None:
            # A count and the latest reason, so a source broken all night does not grow state.json at every wake.
            earlier = usage.get("failed") if isinstance(usage.get("failed"), dict) else {}
            count = earlier.get("count") if _count(earlier.get("count")) else 0
            usage["failed"] = {"count": count + 1, "at": stamp, "why": failure}
        elif reading is not None:
            # Only a real reading is a point, so a first wake with no source leaves the start for a later reading.
            point = {"at": stamp, "percent_left": reading.percent_left, "resets_at": reading.resets_at.isoformat()}
            usage["end" if "start" in usage else "start"] = point
        save_state(directory, state)
    return reading, failure


def _unplaced_line(tasks, open_set=None):
    """The unplaced rows, but a closed issue's where `open_set` was read: that one waits for step 0's reconcile."""
    known = getattr(open_set, "known", None)
    closed = frozenset() if known is None else known - open_set
    rows = [r for r in unplaced(tasks) if r.number not in closed]
    return [f"unplaced: {len(rows)}, " + " ".join(f"#{r.number}" for r in rows)] if rows else []


# How often a watch reads the task list, and how long it watches before it ends: under the two hours a background task
# gets unless something raises the maximum.
WATCH_STEP = 60.0
WATCH_LIMIT = 6600.0
# How long a watch leaves alone an approval the last wake could not read: ended on at once, it would start a wake for
# each step an outage lasts.
UNREAD_WAIT = 600.0
# How long an executor may be gone with its exit unread before a watch ends on it: the exit's own wake comes first.
UNSEEN_GRACE = 2 * WATCH_STEP
WATCH_PID = "watch.pid"


# How far apart two reads of one process's start may be, in seconds, a clock set meanwhile included.
WATCH_TOLERANCE = 60.0


def _started(pid):
    proc = hang_watch.processes().get(pid)
    return None if proc is None else proc.started


def _watching(directory):
    """Whether another process's watch runs: its pid file outlives a watch that was killed, and the system hands the
    pid out again, so the process must have started when the file says the watch did."""
    try:
        pid, *started = (directory / WATCH_PID).read_text(encoding="utf-8").split()
        pid, started = int(pid), float(started[0]) if started else None
    except (OSError, ValueError):
        return False
    if pid == os.getpid() or not alive(pid):
        return False
    now_started = None if started is None else _started(pid)
    # A start nobody recorded or can read leaves the pid's word, since a second watch is the worse mistake.
    return now_started is None or abs(now_started - started) <= WATCH_TOLERANCE


def _ended_unseen(root, directory, state):
    """{each active group whose executor is gone and whose exit no `result` has read: when the limit its session met
    resets, or None}. A group `resume` can only refuse, its pid file unreadable or its worktree gone, is left out: a
    watch that ended on one would end on it again and again."""
    found = {}
    for gid, entry in state.get("groups", {}).items():
        if not isinstance(entry, dict) or entry.get("status") not in ACTIVE:
            continue
        try:
            # With no pid file nothing was started, or its `run` refused.
            if _pid(directory, gid) is None or _running(directory, gid) or _read_already(directory, gid, entry):
                continue
        except Refusal:
            continue
        if not entry.get("worktree") or not (Path(root) / entry["worktree"]).is_dir():
            continue
        try:
            raw = json.loads(_read(directory / f"{gid}.session.json"))
        except (OSError, ValueError):
            raw = None
        found[gid] = session_end(raw).resets_at if isinstance(raw, dict) else None
    return found


def _unplaced_numbers(tasks_path):
    return {r.number for r in unplaced(parse_tasks(_read_or_refuse(tasks_path)))}


def _parked(tasks):
    """The issues whose rows sit in Paused or Tracking, which `board` never launches."""
    return {r.number for r in tasks.paused + tasks.tracking if r.number is not None}


def _on_issues(tasks_path):
    """The Remaining rows whose *Depends on* names an issue, this repository's or another's: the only rows a close can
    free."""
    return [r for r in parse_tasks(_read_or_refuse(tasks_path)).remaining if r.number is not None
            and (FOREIGN_REF.search(r.cells[DEPENDS]) or ISSUE_REF.search(DATE.sub(" ", r.cells[DEPENDS])))]


def _freed(rows, listed, today):
    """(the rows an open issue holds, the rows nothing holds) by the issue list `listed`, whose reader asks for another
    repository's issue once, and only for a row nothing else holds. One it could not read counts as open: the last wake
    may have been refused the same read, and its close would then be no news."""
    why = {r.number: _blocker(r, listed, today) for r in rows}
    return (
        {n for n, text in why.items() if text and (text.startswith("depends on open ")
                                                   or "which could not be read" in text)},
        {n for n, text in why.items() if text is None})


def _awaited(root, state, tasks):
    """(the Remaining rows an answer may free, the issues whose approval may send a group to its merge), both empty
    beside a sync that runs alone or a claimed merge: `wake` reads neither there, so a watch that ended on one would end on it again
    at once, and so on until the sync's exit."""
    entries = state.get("groups", {})
    if _claimed(entries) or any(map(_runs_alone, _active_syncs(entries).values())):
        return [], set()
    returned = {issues for issues, _ in _returns(root)}
    return (
        [row for row in tasks.remaining if row.number is not None and _asks(row)]
        if state.get("conducted") is True else [],
        {n for g in groups(tasks) if _own_issues(g) in returned for n in _own_issues(g)})


def _answered_now(root, directory, state, tasks, listed, rows, body_source, owned_source, strange):
    """The issues of `rows` the owner has settled since the last wake, which freed every one it found settled but a row
    another session changed during its reads: a watch ends on that one too, so the next wake judges it. A row's text is
    read again only once the list says its issue changed. An answer frees no issue the owner did not open, and one found
    so is kept in `strange`, since a list of the owner's takes long to read."""
    rows = [row for row in rows if row.number in listed and row.number not in strange]
    bodies = _bodies(replace(tasks, remaining=rows, in_progress=[]), directory, body_source, listed.updated)
    found = set(_settled(root, state, tasks, bodies, listed))
    owned = owned_source() if found else ()
    strange.update(n for n in found if n not in owned)
    return found - strange


def watch(root, run, tasks_path, open_source=None, today=None, body_source=None, owned_source=None):
    """Wait for a row a filing helper adds unplaced after the watch began, an executor's filing with no row aside; for
    `pairs` raised past its lowest since the last wake and what runs; for a row lifted from Paused or Tracking; for an
    executor gone UNSEEN_GRACE with its exit unread and no limit it met still ahead; while a pair is free, for a row a
    close frees, an answer, an approval, a claim narrowed or a turn to `speed`; for the close of every red the last wake
    held groups for; or for the stop file, its limit, a refused wake's UNREAD_WAIT or, with none, no executor active."""
    directory = run_dir(root, run)
    if _watching(directory):
        raise Refusal(f"a watch of {run} is already running")
    pid_file = directory / WATCH_PID
    own = _started(os.getpid())
    _write(pid_file, f"{os.getpid()}{'' if own is None else f' {own:.0f}'}\n")
    try:
        # From the number the last wake shared by, so a raise made while the night launched what it named counts.
        lowest = load_state(directory).get("woke_pairs")
        seen, waited, lowest = _unplaced_numbers(tasks_path), 0.0, lowest if _number(lowest) or lowest == 0 else None
        # A refused wake recorded what woke it and acted on none of it, so the watch wakes the night again.
        refused_at = None
        parked = _parked(parse_tasks(_read_or_refuse(tasks_path)))
        # Whether the night runs nothing and waits for heavy work, seen here or left so by its last wake: the watch goes
        # on then until the release, or until that wait is over.
        waits = None
        # The rows an open issue held at a step with a pair free; None until such a step has read the list.
        waiting = None
        # {group whose executor ended unseen: what `waited` was when it was first found so}
        gone = {}
        # The issues the owner did not open, of those with an answer that would free their row.
        strange = set()
        while True:
            state = load_state(directory)
            stop = (directory / "STOP").exists()
            running = sum(1 for e in state.get("groups", {}).values()
                          if isinstance(e, dict) and e.get("status") in ACTIVE)
            refused_at = (waited if refused_at is None else refused_at) if state.get("woke_refused") is True else None
            # An exit whose wake was lost, as to the limit that ended the executor, wakes nobody a second time. Any wake
            # before the reset would be lost to the same limit, whichever group met it, so no news and no WATCH_LIMIT
            # ends the watch till then; the background task's own timeout still can.
            unseen = _ended_unseen(root, directory, state)
            gone = {gid: gone.get(gid, waited) for gid in sorted(unseen)}
            if any(resets and resets >= now() for resets in unseen.values()):
                SLEEP(WATCH_STEP)
                waited += WATCH_STEP
                continue
            due = [gid for gid, since in gone.items() if waited - since >= UNSEEN_GRACE]
            if due:
                return f"ended unseen: {', '.join(due)}"
            # With none at work no exit follows, so the stop file is for the next wake to read.
            if refused_at is not None and (waited - refused_at >= UNREAD_WAIT or stop and not running):
                return f"watched {waited:.0f} s: the last wake was refused"
            # Heavy work that ends gives its seats back, which reads as the raise it is.
            pairs = shared_pairs(state)
            heavy = heavy_wait(state) is not None and state.get("woke_end") is not True
            waits = not running and state.get("woke_end") is not True and (
                heavy or (lowest == 0 if waits is None else waits))
            # `stop file: yes` wakes nothing, since an exit is to follow it, and one of these has passed already.
            if stop and not unseen:
                return f"watched {waited:.0f} s: the stop file is there" if waits else "stop file: yes"
            if not running and refused_at is None and not heavy:
                if not waits:
                    return "running: none"
                if pairs == 0:
                    return f"watched {waited:.0f} s: this night waits no longer for heavy work"
            if _number(pairs) or pairs == 0:
                if lowest is not None and pairs > lowest and pairs > running:
                    return f"pairs: {lowest} to {pairs}"
                lowest = pairs if lowest is None else min(lowest, pairs)
            tasks = parse_tasks(_read_or_refuse(tasks_path))
            new = sorted({r.number for r in unplaced(tasks)} - seen)
            if new:
                return "to place: " + " ".join(f"#{n}" for n in new)
            # A lift moves a row a filing helper did not add, kept in its group, which no unplaced row would wake.
            lifted = sorted(parked & {r.number for r in tasks.remaining})
            if lifted:
                return "ready: " + " ".join(f"#{n}" for n in lifted)
            parked |= _parked(tasks)
            # A row made ready by a close changes nothing the task list says, so it would wait for the next exit.
            free_pair = open_source is not None and _number(pairs) and pairs > running
            # What the last wake held by the other mode's rule may start now. A wake that kept no mode read none.
            if free_pair and mode_of(state) == "speed" and state.get("woke_mode", "economy") != "speed":
                return "mode: economy to speed"
            started = _parts_started(root, state.get("groups", {})) if free_pair else {}
            woke = state.get("woke_parts") if isinstance(state.get("woke_parts"), dict) else {}
            narrowed_now = [gid for gid, head in started.items() if woke.get(gid) != head]
            if narrowed_now:
                return "narrowed: " + " ".join(narrowed_now)
            rows, ready = _on_issues(tasks_path) if free_pair else [], set()
            reds = _red_waits(root, tasks) if free_pair else {}
            # The pool lowers a night to the one seat the red's fix takes, so no pair is free when that red closes.
            red_on, held_for_red = _red_held(state) if open_source is not None and refused_at is None else (set(), [])
            green = False
            # A failed read is a step unread: ending on it would leave the free pair unwatched until an exit.
            with contextlib.suppress(Refusal, OSError):
                if gh_limit.held():
                    raise Refusal("GitHub's hourly limit is nearly spent, and a merge comes before this look")
                # A refused wake may have recorded no approval or answer, so each waits for the wake after it.
                asking, sent = _awaited(root, state, tasks) if free_pair and refused_at is None else ([], set())
                listed = OpenIssues.of(open_source()) if rows or reds or asking or sent or red_on else None
                green = bool(red_on) and _all_closed(red_on, listed)
                if rows or reds:
                    held, free = _freed(rows, listed, today or date.today())
                    held |= {n for n, red in reds.items() if red & listed}
                    free = (free | set(reds)) - held
                    ready |= free & (waiting or set())
                    waiting = held if waiting is None else waiting | held
                if sent:
                    # A wake records each approval it read, so one it holds ends no second watch.
                    judged = set(state.get("woke_approved") or [])
                    judged |= set(state.get("woke_unread") or []) if waited < UNREAD_WAIT else set()
                    ready |= set(_labelled(sent, listed)) - judged
                if asking and body_source is not None and owned_source is not None:
                    ready |= _answered_now(
                        root,
                        directory,
                        state,
                        tasks,
                        listed,
                        asking,
                        body_source,
                        owned_source,
                        strange)
            if ready:
                return "ready: " + " ".join(f"#{n}" for n in sorted(ready))
            if green:
                return "main is green: " + " ".join(held_for_red)
            if waited >= WATCH_LIMIT:
                return f"watched {waited:.0f} s: nothing new to place"
            step = WATCH_STEP * gh_limit.pace()
            SLEEP(step)
            waited += step
    finally:
        with contextlib.suppress(OSError):
            pid_file.unlink()


def _note_standing(directory, standing):
    """Keep `standing`, {issue: why its approval launches nothing}, for the conductor's `status`; its lines."""
    with state_lock(directory):
        save_state(directory, {**load_state(directory), "approvals_held": {str(n): why for n, why in standing.items()}})
    return approval_lines(standing)


def _still_standing(directory, state, why):
    """The approvals the last wake that read them left standing, now for `why`: a wake that launches nothing reads
    none."""
    kept = state.get("approvals_held")
    return _note_standing(directory, {int(n): why for n in kept if n.isdecimal()} if isinstance(kept, dict) else {})


def wake(
    root,
    run,
    tasks_path,
    today,
    body_source,
    open_source,
    branch_source,
    weekly_source,
    owned_source,
    red_source
):
    """What the night does next. One refused is marked `woke_refused`, so the next watch wakes the night again, and one
    that ends the night `woke_end`, so that no watch waits for heavy work after it."""
    # An executor whose `run` died with it has nobody else to take its stack down.
    _end_heavy(lambda work: work.sweep())
    try:
        out = _wake(
            root,
            run,
            tasks_path,
            today,
            body_source,
            open_source,
            branch_source,
            weekly_source,
            owned_source,
            red_source)
        directory, ends = run_dir(root, run), out[-1].startswith("end: ")
        with state_lock(directory):
            state = load_state(directory)
            if (state.get("woke_end") is True) != ends:
                save_state(directory, {**state, "woke_end": ends})
        return out
    except Refusal:
        directory = run_dir(root, run)
        # The wake's own refusal is the one to print, a state nobody can read included.
        with contextlib.suppress(Refusal, OSError), state_lock(directory):
            save_state(directory, {**load_state(directory), "woke_refused": True})
        raise


def _wake(
    root,
    run,
    tasks_path,
    today,
    body_source,
    open_source,
    branch_source,
    weekly_source,
    owned_source,
    red_source
):
    directory = run_dir(root, run)
    state = load_state(directory)
    entries = state.get("groups", {})
    if not all(isinstance(entry, dict) for entry in entries.values()):
        raise Refusal(f"{directory / 'state.json'} holds a group that is not an object")
    current = now()
    active = [gid for gid, entry in entries.items() if entry.get("status") in ACTIVE]
    stop = (directory / "STOP").exists()
    out = [f"stop file: {'yes' if stop else 'no'}", f"running: {', '.join(active) or 'none'}"]
    for gid in active:
        entry = entries[gid]
        worktree = Path(root) / _field(entry, gid, "worktree", _path_text)
        # A relaunch keeps its read status while its new executor runs, so the pid file's time finds the live one.
        live = transcript_path(str(worktree), None, _launch_time(directory, gid, entry))
        out.append(f"transcript {gid}: {live or 'none yet'}")
    pairs = shared_pairs(state)
    if not (_number(pairs) or pairs == 0):
        raise Refusal(f"{directory / 'state.json'} has no whole number of pairs")
    slots = max(0, pairs - len(active))
    out.append(f"free slots: {slots}")
    until = heavy_wait(state)
    if until:
        out.append("pool: the conductor lent this night's last executor to heavy work on the machine, so nothing launches "
                   f"before its release, waited for until {until.astimezone().isoformat(timespec='minutes')}")
    elif pairs == 0 and state.get("lent_for_heavy"):
        out.append(f"pool: heavy work on the machine has had this night's last executor since {state['lent_for_heavy']}, "
                   "longer than a night waits for it, so nothing launches")
    elif pairs == 0:
        out.append("pool: the conductor gave this night's last executor to another repository, so nothing launches")
    with state_lock(directory):
        # A wake that ends before its pick holds nothing back by choice, so the last wake's reasons go with it.
        save_state(
            directory,
            {
                **load_state(directory),
                "woke_pairs": pairs,
                "held_back": {},
                "woke_red": {},
                "woke_refused": False,
                "woke_mode": mode_of(state),
                "woke_parts": _parts_started(root, entries)})
    if _watching(directory):
        out.append("watch: running")
    if stop:
        return out + ["end: stop-file"]
    # Every wake says what the week read, failed or not; the next tries again, and the executor's limit stays below.
    reading, failure = take_reading(directory, weekly_source)
    out.append(usage_line(reading, failure))
    if week_ends_night(reading):
        return out + ["end: week"]
    if any(entry.get("status") == "week" and not _week_passed(entry, current) for entry in entries.values()):
        return out + ["end: week"]
    if any(entry.get("status") == "account" for entry in entries.values()):
        return out + ["end: account"]
    tasks = parse_tasks(_read_or_refuse(tasks_path))
    # Above each `launch:` line and the drained and held endings, so a row no session placed never sits in silence.
    syncs = _active_syncs(entries)
    if any(map(_runs_alone, syncs.values())):
        # A group launched beside this sync would run under the guards or the rules it is about to replace.
        return (out + _unplaced_line(tasks) + _still_standing(directory, state, "nothing launches beside a sync")
                + ["launch: none"])
    # Nor before `main` is confirmed to hold a sync whose merge was only claimed.
    claimed = _claimed(entries)
    if claimed:
        standing = _still_standing(directory, state, "nothing launches before the sync's merge is verified")
        return out + _unplaced_line(tasks) + standing + [
            f"held: {', '.join(claimed)} merge claimed, not yet verified",
            "launch: none"]
    # The list first: its `updatedAt` says which bodies were edited since the run read them.
    open_set = OpenIssues.of(open_source())
    out += _unplaced_line(tasks, open_set)
    bodies = _bodies(tasks, directory, body_source, open_set.updated)
    # Read once, by whichever step of this wake asks first.
    owned_source = functools.cache(owned_source)
    if state.get("conducted") is True:
        # Step 0.5's release again, so an answer the conductor records while the night runs frees its row now rather
        # than at the repository's next night, which cannot start while this one runs.
        tasks, freed = _lift_answered(root, tasks_path, tasks, bodies, open_set, state, owned_source)
        out += freed
    candidates = groups(tasks)
    flag, kept = berserk(state)
    owned = owned_source()
    # A script the owner ran mid-night counts at the next wake, as one run before the night counted at `board`.
    resumed = resumes(root, candidates)[0]
    # An approval given mid-night counts then too.
    unread = set()
    approved, standing = approvals(root, run, candidates, open_set, resumed, unread)
    resumed.update(approved)
    # Nor does a pull request a check alone stopped wait on anyone once that check has passed.
    stuck = {}
    resumed.update(greens(root, candidates, resumed, bodies.__getitem__, stuck)[0])
    with state_lock(directory):
        # What this wake judged, so a watch ends on a later approval and never again on one held here. One whose read
        # GitHub dropped was not judged, so the watch ends on it again, once UNREAD_WAIT has passed.
        save_state(
            directory,
            {
                **load_state(directory),
                "woke_unread": sorted(unread),
                "woke_approved": [n for n in _labelled(open_set, open_set) if n not in unread]})
    # A group that yielded its seat goes on where it stopped, once nothing its branch or its wait names is held.
    resumed = {**yields(root, candidates, branch_source, open_set)[0], **resumed}
    kept_claims = yielded_claims(resumed)
    before = restored(resumed)
    mode = mode_of(state)
    stuck = {**loop_holds(root, candidates, resumed, bodies.__getitem__), **stuck}
    ready_map = ready_groups(
        candidates,
        owned,
        open_set,
        today,
        flag,
        kept,
        before,
        resumed,
        mode,
        {**stuck, **runner_waits(resumed)})
    # Only what goes round for no other reason: a row that waits on somebody is not the conductor's to mend.
    stuck = {gid: why for gid, why in stuck.items() if ready_map[gid] == (False, why)}
    _note_loops(directory, {n: stuck[g.id] for g in candidates if g.id in stuck for n in _own_issues(g)})
    # A split issue is closed by the dispatcher once its last part landed, and no executor is spent on it.
    records = _split_records(root)
    splits = _splits(records)
    for group in candidates:
        cut = cut_short(records, group)
        if cut and ready_map[group.id][0]:
            ready_map[group.id] = False, SPLIT_SHORT
            out.append(f"split cut short: {_issues_text(cut)}")
    for gid, (number, parts) in whole_landed(root, candidates, ready_map, open_set, splits).items():
        ready_map[gid] = False, WHOLE_LANDED
        out.append(f"parts landed #{number}: {_issues_text(parts)}")
    lifted = released(candidates, ready_map, open_set, today, before)
    # A group whose reviewed pull request has only to be merged goes first, and while the red `main` or the runner is all
    # that holds it, no new group takes its files.
    lands, waits = landing(resumed), runner_waits(resumed)
    reserved = {gid: claim for gid, claim in reserving(resumed).items() if ready_map[gid] == (False, waits[gid])}
    gone_on = {**kept_claims, **reserved}
    # None is made of a stranger's group, which never launches.
    claims = {g.id: group_claim(g, bodies, gone_on.get(g.id, frozenset()), g.id in gone_on)
              for g in candidates if not strangers(g, owned)}
    # A moved group's In progress row has lost its conflicts cell, so the claim its Remaining rows made is kept.
    running, held_claims, narrow, wide = running_claims(root, directory, tasks, bodies, branch_source)
    claims.update(held_claims)
    synced = [sync_claim(gid, entry["changes"]) for gid, entry in syncs.items()]
    in_progress = _held(tasks, wide, branch_source, narrow, bodies)
    taken = synced + [claim for claim, _ in in_progress]
    # Even one that has only to be merged waits for a sync that changes its files.
    unknown = Claim(frozenset(), frozenset(), frozenset(), True)
    lands -= {g.id for g in candidates if any(MODES[mode](
        claims.get(g.id, unknown),
        g.id,
        _own_issues(g),
        claim,
        claim.ident,
        set()) for claim in synced)}
    # Read each wake, since a sibling's night closes and places rows while this one runs.
    slug, lists = scope_lists(root, tasks)
    weighed = Weights(lists)
    weights = {g.id: weighed.of(slug, _own_issues(g)) for g in candidates}
    # A recurring red main's cause goes ahead of the rest of the night (docs/commands/dispatch.md, *A recurring cause*).
    urgent = recurring(candidates, bodies, owned)
    # The rest of an issue landed in parts takes its turn with the groups it held (docs/commands/dispatch.md, *When a
    # session goes on to another part*).
    rests = _rests(state, candidates)
    waited = state.get("waiting") if isinstance(state.get("waiting"), dict) else {}
    # One that yielded is due at once: a group launched round it meanwhile would take the files it waits for.
    due = {**rests, **dict.fromkeys(kept_claims, YIELD_DUE)}

    def choose(among, rests=None, waited=None, reserved=()):
        return pick(
            among + running,
            ready_map,
            claims,
            [g.id for g in running],
            taken,
            slots,
            lifted,
            resumed,
            weights,
            urgent,
            rests,
            waited,
            mode,
            lands,
            reserved)
    chosen = choose(candidates, due, waited)
    # An executor launched now would spend its session and stop at `/ship` step 6 on that issue, but for a group
    # whose only issue it is, which is then the one thing this wake may launch.
    red = red_source() if chosen else []
    fixes = {g.id for g in candidates if answers_red(g, red)} if red else set()
    if red:
        # No file is kept from the red's own fix, which every group that waits on the red waits for.
        chosen, reserved = choose([g for g in candidates if g.id in fixes]) if fixes else [], {}
    elif reserved:
        beside = choose(candidates, due, waited, reserved)
        # With nothing running, a wake that launched nothing would end the night over a wait that is soon to end.
        chosen, reserved = (beside, reserved) if beside or active else (chosen, {})
    # Why each ready group this wake leaves waiting did not start, so `status` can say it while a pair stands free.
    held = held_back(
        candidates + running,
        ready_map,
        claims,
        [g.id for g in running],
        taken,
        chosen,
        due,
        mode,
        lands,
        reserved)
    stamp = current.astimezone(timezone.utc).isoformat(timespec="seconds")
    waited = {gid: waited.get(gid, stamp) for gid in held}
    # Passed over: another group launched where this rest alone could have. One a running group holds only waits.
    keepers = [g for g in candidates if g.id in reserved]
    passed = {g.id for g in candidates if g.id in rests and chosen and not red and g.id not in chosen and pick(
        [g, *running, *keepers],
        ready_map,
        claims,
        [r.id for r in running],
        taken,
        1,
        mode=mode,
        landing=lands,
        reserved=reserved)}
    counts = {str(n): rests[g.id] + (g.id in passed) for g in candidates if g.id in rests and g.id not in chosen
              for n in _own_issues(g)}
    held.update({gid: why for gid, (_, why) in ready_map.items() if why.startswith((BATCH_HELD, LOOPS, READY_TO_MERGE))})
    for_red = {gid: why for gid, why in held.items()
               if red and not (gid in fixes or gid in stuck or why.startswith(READY_TO_MERGE))}
    held.update(dict.fromkeys(for_red, "main is red, and only its fix launches"))
    woke_red = _woke_red(
        {gid: _red_of(resumed[gid].waits) for gid, why in waits.items()
         if ready_map[gid] == (False, why) and _red_of(resumed[gid].waits)},
        red,
        for_red)
    ours = {row.key for g in running for row in g.rows}
    rows = row_holds(
        [(claim, row) for claim, row in in_progress if row.key not in ours],
        [g for g in candidates if g.id in claims and held.get(g.id, "").startswith(("overlaps ", PATHS_UNKNOWN))],
        claims,
        mode,
        state.get("row_holds"),
        stamp)
    _note_held_back(directory, held, waited, counts, rows, woke_red)
    out += [f"row {name} holds {', '.join(hold['holds'])} since "
            f"{_parse_stamp(hold['since']).astimezone().isoformat(timespec='minutes')}" for name, hold in rows.items()]
    # An approval stands while its group is not launched, whatever resumes it: the label, a script or a passed check.
    for group in candidates:
        for number in _labelled(_own_issues(group), open_set):
            if group.id in chosen:
                standing.pop(number, None)
            elif number not in standing:
                named = f"PR #{approved[group.id].pr} of {group.id}" if group.id in approved else group.id
                standing[number] = f"{named} is not launched: {held.get(group.id) or ready_map[group.id][1]}"
    out += _note_standing(directory, standing)
    if chosen:
        if red:
            out += red
        named = {gid: lifted[gid] for gid in chosen if gid in lifted}
        # The report names what the flag released, so it is recorded from the one read that launched it.
        _note_released(directory, named)
        if mode == "speed" and not red:
            out += long_lines(
                [g for g in candidates if g.id in chosen and g.id not in resumed],
                bodies,
                open_set,
                splits)
        return (out + [resumed_line(gid, resumed[gid]) for gid in chosen if gid in resumed]
                + [f"released {gid}: {why}" for gid, why in named.items()] + [f"launch: {' '.join(chosen)}"])
    if red:
        return out + red + ["launch: none"]
    ready = any(ok for ok, _ in ready_map.values())
    if active or until and ready:
        return out + ["launch: none"]
    # With nothing running every slot is free, so a ready group left unchosen is held by an In progress row; but a night
    # whose last executor is lent has no slot, and ends here with no such row, its `pool:` line above saying why.
    return out + ["end: held" if ready else "end: drained"]


def row_holds(rows, held, claims, mode, before, stamp):
    """{the In progress row, by its issue and branch: since when, and which groups of `held` it holds} for each of
    `rows`, (claim, row) of the rows no group of this run works on. Since is the first wake of the unbroken run of them
    that found it holding any, kept in `before`, or `stamp`."""
    found, before = {}, before if isinstance(before, dict) else {}
    for claim, row in rows:
        gids = [g.id for g in held if MODES[mode](
            claims[g.id],
            g.id,
            _own_issues(g),
            claim,
            claim.ident,
            set(claim.issues))]
        if gids:
            branch = row_branch(row)
            what = OWED if row.number is None else row.key
            name = f"{what} on {branch}" if branch else what
            kept = before.get(name)
            since = kept.get("since") if isinstance(kept, dict) else None
            found[name] = {"since": since if _parse_stamp(since) else stamp, "holds": gids}
    return found


def _note_held_back(directory, held, waited, passed, rows, red):
    """Write `held`, {group id: why}, as the state's `held_back`, `waited`, {group id: since when}, as its `waiting`,
    `passed`, {issue: times}, as its `passed_over`, `rows`, as `row_holds` gives them, and `red`, `_woke_red`'s, as its
    `woke_red`, under the run's lock."""
    with state_lock(directory):
        save_state(
            directory,
            {
                **load_state(directory),
                "held_back": held,
                "waiting": waited,
                "passed_over": passed,
                "row_holds": rows,
                "woke_red": red})


def _note_loops(directory, loops):
    """Write `loops`, {issue: `loops_text`}, as the state's, for the conductor's `wake`."""
    with state_lock(directory):
        save_state(directory, {**load_state(directory), "loops": {str(n): why for n, why in sorted(loops.items())}})


def _lift_answered(root, tasks_path, tasks, bodies, listed, state, owned_source):
    """(the list, a `freed` or `held` line per row) after `tasks lift`'s release of each Remaining row the issue's
    answers settle, written to `tasks_path` read again at the write, so another write since this wake read it is kept,
    and a row it changed is held. A row the night placed stays held until `_unread` lets it go."""
    freed = _settled(root, state, owners_rows(tasks, bodies, owned_source), bodies, listed)
    if not freed:
        return tasks, []
    text = _read_or_refuse(tasks_path)
    lifted, said = lift_settled(text, settled_lines(tasks, freed), "wake")
    if lifted != text:
        _write(tasks_path, lifted)
    return parse_tasks(lifted), said


@_holding_state
def resume(root, run, only=None):
    """What each of this run's unfinished groups needs next; worktrees the run never recorded are not its own.

    `only` is the one group a live night asks about when its task was stopped: no other is read, or its hold lifted."""
    directory = run_dir(root, run)
    out, current = [], now()
    state = load_state(directory)
    lifted = False
    entries = state.get("groups", {}) if only is None else {only: _entry(state, only)}
    for gid, entry in entries.items():
        if not isinstance(entry, dict):
            raise Refusal(f"{gid}'s record in state.json is not an object")
        status = entry.get("status")
        # A sync holds no row, so its lines lead to `sync-close`, never `tasks done` or `tasks back`.
        sync = entry.get("kind") == "sync"
        if status in ACTIVE:
            try:
                running = _running(directory, gid)
            except Refusal as unknown:
                out.append(f"refused {gid}: {unknown}")
                continue
            if running:
                out.append(f"refused {gid}: its executor is still running")
                continue
            try:
                refused = _refused(directory, gid, entry)
            except Refusal:
                # A marker beside a session record: the session record's line below sends it to `result`, which
                # refuses the pair.
                refused = None
            if refused is not None:
                out.append(f"result {gid}: its run launched nothing and was not read")
                continue
            if not entry.get("worktree") or not (Path(root) / entry["worktree"]).is_dir():
                out.append(f"refused {gid}: its worktree {entry.get('worktree')} is gone")
                continue
            try:
                started = json.loads(_read(directory / f"{gid}.session.json")).get("started")
            except (OSError, ValueError, AttributeError):
                started = None
            if started is not None and started != entry.get("absorbed"):
                out.append(f"result {gid}: its executor ended and its result was not read")
            elif status == "window":
                out.append(f"{'sync-wait' if sync else 'wait'} {gid}: the window resets {entry.get('resets_at')}, "
                           "then relaunch")
            elif status == "week" and not _week_passed(entry, current):
                stamp = _parse_stamp(entry.get("resets_at"))
                out.append(f"wait {gid}: the week resets {stamp.isoformat() if stamp else 'unknown'}")
            else:
                if status == "account":
                    # A resumed run is the owner's word that the account is fixed, so the hold goes before any wake
                    # can read it. The refused session did nothing, so the group is what it was when it launched:
                    # a first session's, or a relaunch's whose earlier session may have left work and a review.
                    entry["status"] = "running" if entry.get("account_from") == "running" else "relaunch"
                    lifted = True
                out.append(f"relaunch {gid}")
        elif status is None:
            out.append(f"launch {gid}: moved, never launched")
        elif status == "merged-claimed":
            out.append(f"verify {gid}")
        elif status == "verified":
            out.append(f"sync-done {gid}: verified, not yet closed" if sync
                       else f"done {gid}: verified, its rows are still In progress")
        elif status in (*HANDED, YIELDED):
            out.append(f"{'sync-close' if sync else 'back'} {gid}: {status}")
    if lifted:
        save_state(directory, state)
    return out


# The morning report's facts (spec section 10), in English; the dispatcher writes report.md from them in --lang.

REPORT_SECTIONS = ("Merged", "Needs a human", "Interrupted", "Filed overnight", "Left in the backlog", "Usage", "Syncs")
TOKEN_NAMES = ("input", "cache write", "cache read", "output")
USAGE_SOURCES = {"modelUsage": "from modelUsage", "usage": "from usage, the last turn alone"}
UNFINISHED = {
    None: "moved, never launched",
    "merged-claimed": "merge claimed, not yet verified",
    "pending": f"{WAITING_ON_GITHUB}: its launch met a GitHub outage, and its rows are back in Remaining"}
DECIDED = "Decided without the owner"
HUNG = "Hung commands"
# How /ship opens a decision the issue left to the owner, so a group the flag did not release is listed for it too.
OWNER_DECISION = "owner's decision:"


def _issues_text(numbers):
    return ", ".join(n if isinstance(n, str) else f"#{n}" for n in numbers if _filed(n)) \
        if isinstance(numbers, list) and numbers else "none"


def _pr_text(entry):
    # The executor's title: one_line keeps a line break in it from forging a report line of its own.
    title = entry.get("title")
    shown = f' "{one_line(title, 200)}"' if isinstance(title, str) and title.strip() else ""
    return f"#{entry.get('pr')}{shown}"


def _rounds_text(rounds):
    if not isinstance(rounds, list) or not rounds:
        return "no review rounds in this session"
    kinds = [f"{r.get('kind')} raised {r.get('raised')} fixed {r.get('fixed')} refused {r.get('refused')}"
             for r in rounds if isinstance(r, dict)]
    return f"rounds {len(rounds)}: " + "; ".join(kinds)


def _decision_text(decision):
    for key, (part, rest) in _parts([decision]).items():
        return f"{key} part landed: {part}; left: {rest}"
    return one_line(decision, 200)


def _decisions_text(decisions):
    # Each is the executor's text: one_line keeps a line break in it from forging a report line of its own.
    if not isinstance(decisions, list) or not decisions:
        return ""
    return "; decisions: " + " / ".join(_decision_text(d) for d in decisions if isinstance(d, str))


def _review_text(entry):
    # Cleared by its transcript, it reported no round: saying so beats "review not run", which it was not.
    if entry.get("review_seen") == "transcript":
        return "no rounds reported; a branch-reviewer round in its transcript"
    return f"{_rounds_text(entry.get('rounds'))}; review {entry.get('review_end') or 'not run'}"


def _hangs(entry):
    """Each command `run` ended as hung in the group's sessions; a state written before the watch holds none."""
    hangs = entry.get("hangs")
    return [hang for hang in hangs if isinstance(hang, dict)] if isinstance(hangs, list) else []


def _hang_line(gid, hang):
    seconds = hang.get("seconds") if _count(hang.get("seconds")) else 0
    return (f'{gid}: "{one_line(str(hang.get("command")), 200)}" stood {round(seconds / 60)} min and was ended; '
            f'{one_line(str(hang.get("followed") or "nothing recorded after it"), 200)}')


def _superseded(entry, later=False):
    """A stopped sync that asks nothing of a human: somebody closed its pull request, which the next sync replaces, or
    a later sync of the night has begun, whose opening closed it as stale. A claimed merge `verify` could not confirm
    may have landed, so that stop stays a human's."""
    if entry.get("closed_from") != "stopped":
        return False
    return entry.get("reason") == "closed unmerged" or later and not str(entry.get("reason")).startswith(UNVERIFIED)


def _later_syncs(entries):
    """Each sync of the night that a later one follows, in the order the night launched them."""
    syncs = [gid for gid, entry in entries.items() if entry.get("kind") == "sync"]
    return set(syncs[:-1])


def _unfixable(root, tasks, open_set, today):
    """The issues as a sync's hold names them that no session can fix: each waits on a human, is paused or tracked."""
    held = ("waits on a human", "labelled paused", "labelled tracking")
    keys = {row.key for row in (*tasks.tracking, *tasks.paused)} | {
        row.key for row in tasks.remaining if _blocker(row, open_set, today) in held}
    try:
        # With its repository too, as a payload finding is named in the harness's own sync.
        repo = json.loads(_read(Path(root) / ".harness" / "config.json")).get("repo")
    except (OSError, ValueError, AttributeError):
        return keys
    return keys | {f"{repo}{key}" for key in keys}


def _waits(entry, unfixable):
    """What a handed-back sync waits for where that asks nothing of the owner, in words, or None."""
    hold = _hold_of(entry)
    if entry.get("kind") != "sync" or not hold or set(hold.get("issues") or []) & unfixable:
        return None
    named = ", ".join(hold.get("issues") or [])
    if hold.get("until") == "closed":
        return (f"waits on {named}, and a night takes it again once closed" if named
                else "waits on the network or the runner, and a night takes it again")
    return "waits for a newer sync" + (f", which the fix of {named} brings" if named else "")


def _sync_line(root, gid, entry, waits=None):
    """A closed sync's line under Syncs: its outcome, pull request and, on a merge, its oid."""
    ended = waits or entry.get("closed_from")
    if ended == "verified":
        unreviewed = f"{UNREVIEWED}; " if entry.get("unreviewed") else ""
        line = (f"{gid} {_pr_text(entry)} merged as {entry.get('merge_oid')}: {unreviewed}{_review_text(entry)}; "
                f"filed {_issues_text(entry.get('filed'))}")
    else:
        line = (f"{gid} {_pr_text(entry)} {ended}: {reason_text(entry)}; "
                f"worktree {entry.get('worktree')} {'left in place' if _worktree_kept(root, entry) else 'removed'}")
    line += f"; taken again in this run, {_retakes(entry)} of at most {SYNC_RETAKES}" if _retakes(entry) else ""
    return line + _decisions_text(entry.get("decisions"))


def _weekly_lines(usage):
    usage = usage if isinstance(usage, dict) else {}
    out = []
    for when in ("start", "end"):
        point = usage.get(when)
        if isinstance(point, dict) and point.get("percent_left") is not None:
            out.append(f"weekly at the {when}: {point['percent_left']:g}% left, resets {point.get('resets_at')}")
    # The owner's decision: with no reading the limit is ignored, and the report says it was not read.
    out = out or ["weekly: not read"]
    failed = usage.get("failed")
    if isinstance(failed, dict) and _count(failed.get("count")) and failed["count"]:
        out.append(f"weekly: reading failed, {failed['count']} in all, the last at {failed.get('at')}: "
                   f"{one_line(failed.get('why'), 200)}")
    return out


def _tokens_text(spent):
    counts = [spent.get(key) if _count(spent.get(key)) else 0 for key in TOKEN_KEYS]
    return f"{sum(counts)} tokens (" + ", ".join(f"{name} {n}" for name, n in zip(TOKEN_NAMES, counts)) + ")"


def _uncounted(entry):
    """How many of the group's sessions left no usage to read; a count `absorb` never wrote is none."""
    return entry["usage_uncounted"] if _count(entry.get("usage_uncounted")) else 0


def _usage_lines(gid, entry):
    spent = entry.get("usage") if isinstance(entry.get("usage"), dict) else {}
    uncounted = _uncounted(entry)
    missing = [f"{uncounted} session{'' if uncounted == 1 else 's'} left no usage, not counted"] if uncounted else []
    cost = _cost(entry.get("cost_usd"))
    if not spent:
        # No tokens were read, but a cost or an uncounted session is still the group's to report.
        parts = [*([f"${cost:.2f}"] if cost is not None else []), *missing]
        return [f"{gid}: " + ", ".join(parts)] if parts else []
    sources = _usage_sources(entry)
    parts = [
        _tokens_text(spent),
        *([f"${cost:.2f}"] if cost is not None else []),
        ", and ".join(text for source, text in USAGE_SOURCES.items() if source in sources),
        *missing]
    models = entry.get("usage_models") if isinstance(entry.get("usage_models"), dict) else {}
    apart = [f"{gid} {name}: {_tokens_text(counts)}" for name, counts in models.items() if isinstance(counts, dict)]
    return [f"{gid}: " + ", ".join(parts), *(apart if len(apart) > 1 else [])]


def _decided_line(gid, entry):
    return (f"{gid} {_issues_text(entry.get('issues'))} {_pr_text(entry)}"
            f"{_decisions_text(entry.get('decisions')) or '; no decision recorded'}; "
            f"revert: bash .claude/scripts/git-revert-pr.sh {entry.get('pr')}")


def _took_owners(entry):
    decisions = entry.get("decisions")
    return isinstance(decisions, list) and any(isinstance(d, str) and d.startswith(OWNER_DECISION) for d in decisions)


def _filed_overnight(state, entries):
    filed = [n for entry in entries.values() for n in (entry.get("filed") or []) if _filed(n)]
    return list(dict.fromkeys(filed + [n for n in state.get("placed") or [] if _filed(n)]))


def filing_holds(state, open_issues):
    """Each open issue a still-running executor may have filed, by number, with the groups it waits on: those whose
    executor may run again tonight and whose launch came before the issue last changed. A filing a read result names
    is placed, and so is all after a `week` or `account`, which ends the night: held, it would end it with no row."""
    entries = {gid: entry for gid, entry in (state.get("groups") or {}).items() if isinstance(entry, dict)}
    read = set(_filed_overnight(state, entries))
    launches = {gid: _parse_stamp(entry.get("launched")) for gid, entry in entries.items()
                if entry.get("status") in FILING}
    updated = getattr(open_issues, "updated", {})
    holds = {}
    for number in set(open_issues) - read:
        # A time either side cannot read is a filing that cannot be ruled out, so it waits too.
        since = _parse_stamp(updated.get(number))
        waits = sorted(gid for gid, at in launches.items() if since is None or at is None or at <= since)
        if waits:
            holds[number] = waits
    return holds


def _security_lines(directory):
    """What step 0's `security_alerts.py place` said, but for the causes an issue tracks already; a night whose step 0
    ran none says so, since silence would read as a repository with no alert."""
    try:
        lines = _read(Path(directory) / "security.txt").splitlines()
    except FileNotFoundError:
        return ["alerts: not read by this night"]
    return [one_line(line, 400) for line in lines if line.strip() and not line.startswith("tracked ")]


def report(root, run, tasks_path, today, open_source, owned_source):
    directory = run_dir(root, run)
    state = load_state(directory)
    entries = {gid: entry for gid, entry in state.get("groups", {}).items() if isinstance(entry, dict)}
    merged, needs, interrupted, usage, syncs, decided = [], [], [], [], [], []
    flag, unlifted = berserk(state)
    lifted = _released(state)
    filed = _filed_overnight(state, entries)
    tasks = parse_tasks(_read_or_refuse(tasks_path))
    open_set = OpenIssues.of(open_source())
    unfixable = _unfixable(root, tasks, open_set, today)
    listed = {row.key for row in tasks.in_progress}
    # The same test `start` reopens by, so the line appears exactly when the next /dispatch resumes this run.
    held = _holds_rows(directory, lambda: (listed, None))[0]
    followed = _later_syncs(entries)
    for gid, entry in entries.items():
        status = entry.get("status")
        ended = entry.get("closed_from") if status in ("done", "returned") else status
        sync = entry.get("kind") == "sync"
        if flag and ended == "verified" and not sync and (gid in lifted or _took_owners(entry)):
            decided.append(_decided_line(gid, entry))
        if status == "closed":
            waits = _waits(entry, unfixable)
            syncs.append(_sync_line(root, gid, entry, waits))
            if entry.get("closed_from") == "verified" and entry.get("unreviewed"):
                needs.append(f"{gid} {_pr_text(entry)} {UNREVIEWED}, as {entry.get('merge_oid')}")
            elif entry.get("closed_from") in HANDED and not _superseded(entry, gid in followed) and not waits:
                needs.append(syncs[-1])
        elif ended == "verified" and status == "done" and entry.get("unreviewed"):
            # It landed, but nobody reviewed it: the one kind of merge that is not a merge needing nothing.
            needs.append(f"{gid} {_pr_text(entry)} {UNREVIEWED}, as {entry.get('merge_oid')}: "
                         f"{_issues_text(entry.get('issues'))}; filed {_issues_text(entry.get('filed'))}"
                         + _decisions_text(entry.get("decisions")))
        elif ended == "verified" and status == "done":
            merged.append(f"{gid} {_pr_text(entry)} merged as {entry.get('merge_oid')}: "
                          f"{_issues_text(entry.get('issues'))}; {_review_text(entry)}; "
                          f"filed {_issues_text(entry.get('filed'))}"
                          + _decisions_text(entry.get("decisions")))
        elif status == "verified":
            # GitHub showed the merge, but the pull or the containment read after it failed, so `done` never ran.
            unreviewed = f", {UNREVIEWED}" if entry.get("unreviewed") else ""
            rows = "" if sync else "its rows are still In progress and "
            needs.append(f"{gid} {_pr_text(entry)} merged as {entry.get('merge_oid')}{unreviewed}, "
                         "not confirmed in main: "
                         f"{rows}worktree {entry.get('worktree')} is left in place"
                         + _decisions_text(entry.get("decisions")))
        elif ended == YIELDED:
            # It asks nothing of anyone, and one another group of the night has taken since is told by that group.
            keys = set(entry.get("keys") or []) & (listed | {row.key for row in tasks.remaining})
            if keys:
                interrupted.append(f"{gid} {YIELDED}: {reason_text(entry)}; a night goes on with it in "
                                   f"{entry.get('worktree')} on {entry.get('branch')}")
        elif ended in HANDED or status == "returned":
            worktree = entry.get("worktree")
            kept = _path_text(worktree) and (Path(root) / worktree).is_dir()
            failure = f", point of failure on {_issues_text(entry.get('issues'))}" if gid in lifted else ""
            needs.append(f"{gid} {ended or 'returned'}{failure}: "
                         f"{reason_text(entry)}; "
                         f"worktree {worktree} {'left in place' if kept else 'removed'}"
                         + _decisions_text(entry.get("decisions")))
        elif status in ACTIVE and not (_path_text(entry.get("worktree"))
                                       and (Path(root) / entry["worktree"]).is_dir()):
            # `resume` refuses it, so no night relaunches it: while its rows are listed they hold the run open.
            keys = entry.get("keys") if isinstance(entry.get("keys"), list) else []
            rows = (f"its In progress rows keep run {run} open until they are sent back or removed"
                    if listed & set(map(str, keys)) else "its rows are no longer In progress")
            needs.append(f"{gid} {status}: its worktree {entry.get('worktree')} is gone" + ("" if sync else f"; {rows}")
                         + _decisions_text(entry.get("decisions")))
        elif status == "account":
            # A sync holds no row, so unless another group's rows hold the run, the next night's step 0 takes it again.
            again = ("takes the sync again" if entry.get("kind") == "sync" and not held
                     else f"resumes run {run} and relaunches it")
            interrupted.append(f"{gid} account: {one_line(entry.get('reason') or 'no reason recorded', 200)}; "
                               f"fix the account, then run /dispatch again, which {again}")
        else:
            said = f": {reason_text(entry)}" if status == "pending" else ""
            interrupted.append(f"{gid} {UNFINISHED.get(status, status)}{said}")
        usage += _usage_lines(gid, entry)
    if held:
        interrupted.append(f"resume: run /dispatch again in the main checkout; it resumes run {run}")
    # A merge leaves open what a low batch could not finish or the rest after a part; the dispatcher places it again.
    unclosed = {n: gid for gid, entry in entries.items() if entry.get("status") == "done"
                for n in entry.get("issues") or [] if n in open_set}
    spent_parts = {n: f", {why}" for n in unclosed if (why := parts_spent(left_open(entries, n), n))}
    left = []
    owned = owned_source()
    ready_map = ready_groups(groups(tasks), owned, open_set, today, flag, unlifted, mode=mode_of(state))
    for group in groups(tasks):
        ok, why = ready_map[group.id]
        left.append(f"{group.id} wave {group.wave}: {'ready, not launched before the night ended' if ok else why}")
        needs += [f"#{row.number}: " + (f"left open by {unclosed[row.number]}'s merge{spent_parts.get(row.number, '')}"
                                        if row.number in unclosed else "filed overnight")
                  + ", waits on a human" for row in group.rows
                  if (row.number in filed or row.number in unclosed)
                  and _blocker(row, open_set, today) == "waits on a human"]
    left.append(f"Tracking: {len(tasks.tracking)} rows and Paused: {len(tasks.paused)} rows, which no night runs")
    left += _security_lines(directory)
    left += filter(None, [left_temp_line()])
    spent = (usage or ["executors: no usage read"]) + _weekly_lines(state.get("usage"))
    sections = list(zip(REPORT_SECTIONS, (merged, needs, interrupted, [_issues_text(filed)], left, spent, syncs)))
    hung = [_hang_line(gid, hang) for gid, entry in entries.items() for hang in _hangs(entry)]
    if hung:
        # A section only on a night something hung, so every other night's report reads as it did.
        sections.insert(REPORT_SECTIONS.index("Interrupted") + 1, (HUNG, hung))
    if flag:
        sections.insert(1, (DECIDED, decided))
    out = []
    for name, lines in sections:
        out += [f"## {name}", *(lines or ["none"])]
    return out


# The night as a conductor reads it, never from report.md's prose (docs/commands/dispatch.md, *The conducted token*).

NIGHT_RESULT = "result.json"


def _night_end(directory, state, entries, limit):
    """How the night ended, and when its limit lifts, None where a reset is unknown or an account was refused; `limit`
    is the week's, seen by the dispatcher's session alone."""
    if (directory / "STOP").exists():
        return "stopped", None
    if any(entry.get("status") == "account" for entry in entries.values()):
        return "limit", None
    windows, weeks = ([_parse_stamp(entry.get("resets_at")) for entry in entries.values()
                       if entry.get("status") == status] for status in ("window", "week"))
    usage = state.get("usage") if isinstance(state.get("usage"), dict) else {}
    week = usage.get("end") or usage.get("start")
    if isinstance(week, dict) and week.get("percent_left", 100) <= WEEKLY_STOP_PERCENT_LEFT:
        weeks.append(_parse_stamp(week.get("resets_at")))
    resets = windows + (weeks or [None] * limit)
    if not resets:
        return "night-end", None
    return "limit", max(resets).astimezone().isoformat(timespec="seconds") if all(resets) else None


def _entry_issues(entry):
    # `launch` writes `issues`; a group whose launch was refused has only the keys its move recorded.
    keys = entry.get("keys") if _texts(entry.get("keys")) else []
    return entry.get("issues") or [int(key[1:]) for key in keys if key.startswith("#")]


def _handed_back(root, run, gid, entry, store, waits=None):
    """A hand-back, with its script and digest only where `tasks back` recorded them for this run's group. A held sync's
    `why` opens with what it waits for: the conductor reads there which issue, in which repository, to bring in."""
    worktree = entry.get("worktree") if _path_text(entry.get("worktree")) else ""
    record, script, digest = store.get(_slash(worktree)), None, None
    if isinstance(record, dict) and (record.get("run"), record.get("group")) == (run, gid):
        _resume_fields(record, HANDBACK_KEYS, f"{HANDBACKS}'s {worktree}")
        script, digest = (Path(root).resolve() / worktree / record["script"]).as_posix(), record["sha256"]
    return {
        "group": gid,
        "issues": _entry_issues(entry),
        "script": script,
        "sha256": digest,
        "why": (f"{waits}: " if waits else "") + reason_text(entry)}


def _by_mode(entries):
    """{mode: what the groups last launched under it came to}: how many there were, the rebases they made, how many
    ended with nothing merged, and their tokens. A group no launch recorded a mode for ran as `economy` runs."""
    found = {}
    for entry in entries.values():
        if entry.get("kind") == "sync" or not entry.get("launched"):
            continue
        each = found.setdefault(
            mode_of(entry),
            {"groups": 0, "rebases": 0, "unmerged": 0, "input": 0, "output": 0, "cost_usd": 0.0})
        spent = dict(entry["usage"]) if isinstance(entry.get("usage"), dict) else {}
        ended = entry.get("closed_from") if entry.get("status") in CLOSED else entry.get("status")
        each["groups"] += 1
        each["rebases"] += entry["rebases"] if _count(entry.get("rebases")) else 0
        each["unmerged"] += ended != YIELDED and (ended in HANDED or entry.get("status") == "returned")
        each["output"] += spent.pop("output_tokens", 0)
        each["input"] += sum(spent.values())
        each["cost_usd"] = round(each["cost_usd"] + (_cost(entry.get("cost_usd")) or 0.0), 4)
    return found


def night_result(root, run, tasks_path, today, open_source, owned_source, limit=False):
    """The night's outcome as data. Each open issue the list holds is in one of `questions` and `left`."""
    directory = run_dir(root, run)
    state = load_state(directory)
    entries = {gid: entry for gid, entry in state.get("groups", {}).items() if isinstance(entry, dict)}
    store, merged, handbacks = _handbacks(root), [], []
    tasks = parse_tasks(_read_or_refuse(tasks_path))
    open_set, owned = OpenIssues.of(open_source()), owned_source()
    unfixable = _unfixable(root, tasks, open_set, today)
    followed = _later_syncs(entries)
    for gid, entry in entries.items():
        status = entry.get("status")
        ended = entry.get("closed_from") if status in CLOSED else status
        if ended == "verified":
            merged.append({"group": gid, "issues": _entry_issues(entry), "pr": entry.get("pr")})
        elif ended != YIELDED and (ended in HANDED or status == "returned") and not (status == "closed"
                                                                and _superseded(entry, gid in followed)):
            handbacks.append(_handed_back(root, run, gid, entry, store, _waits(entry, unfixable)))
    reasons = {number: item["why"] for item in handbacks for number in item["issues"]}
    flag, unlifted = berserk(state)
    questions, left = [], [(row, f"in progress: {row.cells[-1]}") for row in tasks.in_progress]
    ready_map = ready_groups(groups(tasks), owned, open_set, today, flag, unlifted, mode=mode_of(state))
    for group in groups(tasks):
        ok, held = ready_map[group.id]
        away = strangers(group, owned)
        for row in group.rows:
            if row.key in away or _blocker(row, open_set, today) == "waits on a human":
                spent_parts = parts_spent(left_open(entries, row.number), row.number)
                questions.append((
                    row,
                    reasons.get(row.number)
                    or (f"{spent_parts}: " if spent_parts else "") + row.cells[TASK]))
                continue
            own = _blocker(row, open_set, today, flag and row.key not in unlifted)
            left.append((
                row,
                own or ("ready, not launched before the night ended" if ok
                        else f"group {group.id} is held: {held}")))
    left += [(row, "tracking") for row in tasks.tracking] + [(row, f"paused: {row.cells[3]}") for row in tasks.paused]
    ended, reset = _night_end(directory, state, entries, limit)
    spent = functools.reduce(
        _add_counts,
        (entry["usage"] for entry in entries.values()
         if isinstance(entry.get("usage"), dict)),
        {})
    output = spent.pop("output_tokens", 0)
    return {
        "run": run,
        "ended": ended,
        "limit_reset": reset,
        "merged": merged,
        "handbacks": handbacks,
        "filed": _filed_overnight(state, entries),
        "hangs": [{
            "group": gid,
            "command": one_line(str(hang.get("command")), 200),
            "seconds": hang.get("seconds"),
            "followed": one_line(str(hang.get("followed") or ""), 200)}
                  for gid, entry in entries.items() for hang in _hangs(entry)],
        "questions": [{"issue": row.number, "text": one_line(text)} for row, text in questions
                      if row.number in open_set],
        "left": [{"issue": row.number, "why": one_line(why)} for row, why in left if row.number in open_set],
        "modes": _by_mode(entries),
        "tokens": {
            "input": sum(spent.values()),
            "output": output,
            "cost_usd": round(sum(_cost(entry.get("cost_usd")) or 0.0 for entry in entries.values()), 4)}}


# Command line, reached through dispatch_board.py's main

def add_commands(sub):
    s = sub.add_parser("start")
    s.add_argument("--pairs", type=int, required=True)
    s.add_argument("--lang", default="en")
    s.add_argument("--tasks", required=True)
    for flag in RUN_FLAGS:
        s.add_argument(f"--{flag}", action="store_true")
    for name in ("launch", "run", "verify", "wait", "sync-close", "stop-group"):
        s = sub.add_parser(name)
        s.add_argument("run")
        s.add_argument("group")
        if name == "stop-group":
            s.add_argument("--reason", required=True)
        if name == "launch":
            for option in ("tasks", "branch", "worktree"):
                s.add_argument(f"--{option}", required=True)
            on = s.add_mutually_exclusive_group()
            on.add_argument("--resumed", action="store_true")
            on.add_argument("--approved", action="store_true")
    # `result <run> <group>` reads one executor's exit; `result --run <run>` writes the whole night's NIGHT_RESULT.
    s = sub.add_parser("result")
    s.add_argument("run", nargs="?")
    s.add_argument("group", nargs="?")
    s.add_argument("--refused")
    s.add_argument("--run", dest="night")
    s.add_argument("--limit", action="store_true")
    s.add_argument("--tasks")
    s.add_argument("--today")
    s = sub.add_parser("sync-launch")
    s.add_argument("run")
    s.add_argument("pr", type=int)
    for option in ("branch", "worktree", "oid"):
        s.add_argument(f"--{option}", required=True)
    s = sub.add_parser("sync-ready")
    s.add_argument("run")
    s.add_argument("pr", type=int)
    s.add_argument("--oid")
    sub.add_parser("merge-turn")
    sub.add_parser("sync-drop")
    w = sub.add_parser("watch")
    w.add_argument("run")
    w.add_argument("--tasks", required=True)
    w = sub.add_parser("wake")
    w.add_argument("run")
    w.add_argument("--tasks", required=True)
    w.add_argument("--today")
    s = sub.add_parser("resume")
    s.add_argument("run")
    s.add_argument("group", nargs="?")
    h = sub.add_parser("handoff")
    h.add_argument("group")
    h.add_argument("script")
    h.add_argument("--issues", type=int, nargs="+", required=True)
    h.add_argument("--paths", nargs="+", required=True)
    p = sub.add_parser("replace")
    p.add_argument("worktree")
    p.add_argument("script")
    p.add_argument("--paths", nargs="+")
    f = sub.add_parser("filed")
    f.add_argument("run")
    f.add_argument("issue")
    sub.add_parser("usage").add_argument("run")
    t = sub.add_parser("left-temp")
    t.add_argument("--days", type=int, default=LEFT_DAYS)
    t.add_argument("--remove", action="store_true")
    r = sub.add_parser("report")
    r.add_argument("run")
    r.add_argument("--tasks", required=True)
    r.add_argument("--today")


def command(args: argparse.Namespace, today, bodies_from, open_from, branch_from, weekly_from, owned_from, red_from):
    """Run one of add_commands' subcommands and return its exit code; a Refusal is the caller's to print."""
    root = args.root

    def lands_first():
        return lands_before_sync(
            root,
            args.run,
            lambda: task_list(root),
            today,
            bodies_from,
            open_from,
            branch_from,
            owned_from)

    def beside():
        return beside_running(root, args.run, lambda: task_list(root), bodies_from, open_from, branch_from)
    if args.command == "start":
        _start_values(args.pairs, args.lang)
        existing, why = open_run(root, args.tasks)
        if existing:
            try:
                # The night it described goes on, so a conductor must not read it as this one's end.
                (run_dir(root, existing) / NIGHT_RESULT).unlink(missing_ok=True)
            except OSError as error:
                raise Refusal(f"could not remove run {existing}'s earlier {NIGHT_RESULT}: {error}") from None
            print(existing)
            if why:
                print(f"kept open: {why}", file=sys.stderr)
            # A flag is the run's, set once at its start: a later command line neither sets nor clears it.
            try:
                state = load_state(run_dir(root, existing))
            except Refusal:
                # An unreadable state still names a run to resume, so exit 3 stands and no flag is claimed for it.
                return 3
            for flag in RUN_FLAGS:
                held = state.get(flag) is True
                if held != getattr(args, flag):
                    print(
                        f"kept {'with' if held else 'without'} --{flag}: {existing} holds what it started with",
                        file=sys.stderr)
            return 3
        print(new_run(root, args.pairs, args.lang, now(), args.berserk, conducted=args.conducted))
    elif args.command == "launch":
        launch(
            root,
            args.run,
            args.group,
            args.tasks,
            args.branch,
            args.worktree,
            owned_from,
            red_from,
            args.resumed,
            args.approved,
            open_from)
    elif args.command == "sync-launch":
        sync_launch(root, args.run, args.pr, args.branch, args.worktree, args.oid, red_from, lands_first, beside)
        # Outside the state lock, which no other writer should wait on GitHub for.
        failed = start_landing(root, args.pr, args.oid)
        if failed:
            print(failed, file=sys.stderr)
    elif args.command == "sync-ready":
        sync_ready(root, args.run, args.pr, red_from, lands_first, args.oid, beside)
    elif args.command == "merge-turn":
        said = merge_turn(root)
        if said:
            print(said)
    elif args.command == "sync-drop":
        for line in sync_drop(root):
            print(line, flush=True)
    elif args.command == "sync-close":
        sync_close(root, args.run, args.group)
        for line in end_landing(root, _entry(load_state(run_dir(root, args.run)), args.group)):
            print(line)
    elif args.command == "run":
        run_session(root, args.run, args.group, open_from)
    elif args.command == "stop-group":
        if DISPATCHED in os.environ:
            raise Refusal("a /dispatch executor writes no run: the dispatcher alone writes its state.json")
        print(stop_group(root, args.run, args.group, args.reason))
    elif args.command == "result" and args.night is not None:
        if args.run is not None or args.refused is not None:
            raise Refusal("result --run writes the whole night's result, so it takes no group and no --refused")
        data = night_result(root, args.night, args.tasks or task_list(root), today, open_from, owned_from, args.limit)
        path = run_dir(root, args.night) / NIGHT_RESULT
        _write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        print(f"{path.as_posix()} written: {data['ended']}, " + ", ".join(
            f"{len(data[key])} {key}" for key in ("merged", "handbacks", "questions", "left")))
    elif args.command == "result":
        if args.group is None:
            raise Refusal("result takes <run> <group>, or --run <run> for the whole night")
        if args.limit:
            raise Refusal("--limit is the whole night's, given with --run <run>")
        print("\n".join(absorb(root, args.run, args.group, args.refused)))
    elif args.command == "verify":
        code, line = verify(root, args.run, args.group)
        print(line)
        return code
    elif args.command == "wait":
        print(wait(root, args.run, args.group))
    elif args.command == "watch":
        print(watch(root, args.run, args.tasks, open_from, today, bodies_from, owned_from))
    elif args.command == "wake":
        print("\n".join(wake(
            root,
            args.run,
            args.tasks,
            today,
            bodies_from,
            open_from,
            branch_from,
            weekly_from,
            owned_from,
            red_from)))
    elif args.command == "handoff":
        data = write_resume_record(root, args.group, args.script, args.issues, args.paths)
        print(f"{RESUME_RECORD} written: {data['script']}, its receipt {data['receipt']}, at {data['head']}")
    elif args.command == "replace":
        print(replace_handback(root, args.worktree, args.script, args.paths))
    elif args.command == "filed":
        # The interview's filings and closes reach no `tasks place`, so Filed overnight learns of them here.
        issue = int(args.issue) if args.issue.isdecimal() and args.issue.isascii() else 0
        if not _number(issue):
            raise Refusal(f"{args.issue!r} is not an issue number")
        _note_placed(run_dir(root, args.run), issue)
    elif args.command == "usage":
        print(usage_line(*take_reading(run_dir(root, args.run), weekly_from)))
    elif args.command == "left-temp":
        if args.days < 1:
            raise Refusal("--days takes at least one day: a younger folder may be a running night's")
        print("\n".join(remove_left_temp(args.days) if args.remove
                        else [left_temp_line(args.days) or "older runs left no temporary folder"]))
    elif args.command == "report":
        print("\n".join(report(root, args.run, args.tasks, today, open_from, owned_from)))
    else:
        print("\n".join(resume(root, args.run, args.group)))
    return 0
