"""What the parts of the viewer share: how a file of a run is read, and what more than one of them says of it."""

import json
import os
import re
import shlex
import threading
import time
from datetime import datetime
from pathlib import Path

from dispatch_board import Refusal
from dispatch_run import _sha256

SESSION = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# Characters of one entry the page is given: a test run's output can be megabytes.
CUT = 20_000
# conduct_board.py and dispatch_board.py read their checkout off a module's ROOT, which the reading below changes for as
# long as it lasts, and the graph judges paths by it.
BOARD = threading.RLock()
# The statuses of a group whose work landed, which the page folds under the same name.
FINISHED = ("done", "verified")


class NotFound(Exception):
    """What was asked for is not there, in words for the page."""


READ = {}


def read_text(path):
    """A run's file, "" where it cannot be read. One that has not changed is not opened again: on Windows a reader
    holding a file refuses the dispatcher's removal of it, and each relaunch removes three."""
    try:
        stat = os.stat(path)
        version = (stat.st_mtime_ns, stat.st_size)
        if READ.get(str(path), (None,))[0] != version:
            READ[str(path)] = version, Path(path).read_text(encoding="utf-8")
        return READ[str(path)][1]
    except (OSError, ValueError):
        return ""


def read_json(path, kind=dict):
    """A run's file, empty where it is absent, half-written or out of shape: the next poll reads it again."""
    try:
        value = json.loads(read_text(path))
    except (ValueError, RecursionError):
        return kind()
    return value if isinstance(value, kind) else kind()


def count(value):
    """How many review rounds a result names: a list of them, or in older runs their number."""
    return len(value) if isinstance(value, list) else value if isinstance(value, int) else 0


def command(script, digest):
    """The line that runs a script in the owner's terminal, "" where it is of no kind they are given or is not, by its
    digest, the one they were asked about."""
    runner = {".sh": "bash", ".py": "py -3.14"}.get(script.suffix)
    if not runner or ".." in script.parts or not re.fullmatch(r"[\w ./:()~-]+", script.as_posix()):
        return ""
    try:
        same = isinstance(digest, str) and _sha256(script) == digest
    except (OSError, Refusal):
        return ""
    return f"! {runner} {shlex.quote(script.as_posix())}" if same else ""


# After how many seconds a reading is called old: by the page for a resource, GitHub's here, and the conductor's survey, which
# it makes as its nights go on and not by the clock.
OLD, SURVEY_OLD = 15 * 60, 60 * 60


def age_of(at):
    """How many seconds ago the time `at` was, None where it is none."""
    try:
        return time.time() - datetime.fromisoformat(at).timestamp()
    except (TypeError, ValueError):
        return None


def open_hold(entry):
    """Until when a hold that names no issue lasts, None for any other: a defect only a newer sync brings the fix of,
    or, `closed`, a network that failed, after which any night takes the sync again."""
    held = entry.get("held") if isinstance(entry.get("held"), dict) else {}
    return None if held.get("issues") else held.get("until")


def cut(text):
    return text if len(text) <= CUT else text[:CUT] + f"\n… ещё {len(text) - CUT} символов"


def asked_of(yours):
    """The tasks what waits for the owner is about."""
    items = yours["now"] + yours["dated"]
    return ({item["id"] for item in items} | {task["id"] for item in items for task in item["tasks"]} | set(yours["unsaid"])
            | {f"{each['repo']}#{each['number']}" for each in yours["conductor"]})
