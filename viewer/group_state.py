"""What a group is at where its process is not alive, decided here alone for the cards, the graph and `status`."""

import os
import time
from datetime import datetime
from typing import NamedTuple

from dispatch_run import ACTIVE, _result_path
from viewer.shared import read_json

# In seconds: a launch with no process is a start for STARTS and lost past LOST, which also bounds how long a process may be
# gone with nothing written of its end. An end that nobody has read for UNREAD is told in red.
STARTS, LOST, UNREAD = 2 * 60, 5 * 60, 15 * 60
# The states of an ordinary life, in which a group is in work though its process is not there.
IN_WORK = ("starting", "absent", "closing", "merged")


class At(NamedTuple):
    """`state` is `starting`, `absent`, `closing`, `merged`, `unread` or `lost`; `since` is when it began, in epoch seconds,
    None where nothing says."""

    state: str
    since: float | None


def _time(text):
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


def _written(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def _end(path, directory, gid, entry):
    """When the group's last executor ended, None where nothing says it did, and whether the dispatcher has read that end.
    An executor writes its result before it exits, and its runner the session record after that."""
    file = directory / f"{gid}.session.json"
    record = read_json(file)
    if record:
        read = record.get("started") is not None and record["started"] == entry.get("absorbed")
        return _time(record.get("ended")) or _written(file), read
    if not isinstance(entry.get("worktree"), str):
        return None, False
    written, launched = _written(_result_path(path / entry["worktree"], directory.name, gid)), _time(entry.get("launched"))
    # A group launched again in its worktree has its earlier session's result there until its executor starts.
    return None if written is not None and launched is not None and written < launched else written, False


def at(path, directory, gid, entry, *, working, merged=False, wrote=None, now=None):
    """What a group of the night `directory` of the repository `path` is at, None where its record's status says it: its
    executor is `working`, or the status is of a group nobody runs. `merged` is whether its pull request is known to be,
    `wrote` when its session last wrote anything."""
    if working or entry.get("status") not in ACTIVE:
        return None
    now = time.time() if now is None else now
    ended, read = _end(path, directory, gid, entry)
    if ended is not None and not read:
        return At("unread" if now - ended >= UNREAD else "merged" if merged else "closing", ended)
    # Any other status is what the last session ended with, and stands until a relaunch.
    if entry["status"] != "running":
        return None
    # A resumed night lifts a hold on the account by this status alone, and the group then waits for its relaunch.
    if read:
        return At("absent", ended)
    launched, began = _time(entry.get("launched")), _written(directory / f"{gid}.pid")
    life = max((each for each in (launched, began, wrote) if each is not None), default=None)
    if life is None or now - life > LOST:
        return At("lost", life)
    # Its process was there and is not, so its runner is writing how it ended.
    if began is not None:
        return At("merged" if merged else "closing", life)
    return At("starting" if now - life < STARTS else "absent", life)
