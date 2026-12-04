"""The night that lands Dependabot's pull requests: sort each one, act on it through a fixed helper, report.

A script and not a session, since every step is a table lookup on GitHub's state (docs/commands/deps.md, *A script,
not a session*). The sorting half reads nothing and writes nothing; the helpers under `Tools` are the only route to
GitHub.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import dispatch_board as board
import dispatch_run as runs
from dispatch_board import Refusal

# The read helpers print a check as one of eleven words: these ten and `pending`.
GREEN_STATES = {"success", "skipped", "neutral"}
FAILED_STATES = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale", "error"}

ACTIONS = {"green": "merge", "red-first": "rerun", "red": "repair", "pending": "wait"}
PREFIX = re.compile(r"^\w+(?:\([^)]*\))?!?:\s*")
DIRECTORY = re.compile(r"\s+in\s+/\S*")


def failed_checks(pr: dict) -> list[str]:
    """The names of a pull request's failed checks, once each."""
    return sorted({check["name"] for check in pr["checks"] if check["state"] in FAILED_STATES})


def classify_pr(pr: dict, main_checks: dict[str, str], rerun_heads: set[str], asked_heads: set[str],
                main_red: bool) -> str:
    """One row of pr-dependabot-list.sh as `green`, `pending`, `stale`, `red-first`, `red-main`, `red` or `blocked`.

    A fork's row is the caller's to set aside before this. A failed check is read first: a rebase of a red head
    gives a new head and new runs, so nothing is learnt by asking for one before the rerun.
    """
    failed = failed_checks(pr)
    if failed:
        if pr["headRefOid"] not in rerun_heads:
            return "red-first"
        if main_red or all(main_checks.get(name) in FAILED_STATES for name in failed):
            return "red-main"
        return "red"
    states = [check["state"] for check in pr["checks"]]
    # Anything but a settled word waits, `pending` and a word this table has never seen alike.
    if any(state not in GREEN_STATES for state in states):
        return "pending"
    mergeable, merge = pr["mergeable"], pr["mergeStateStatus"]
    if "UNKNOWN" in (mergeable, merge):
        return "pending"
    if merge in ("DIRTY", "BEHIND") or mergeable == "CONFLICTING":
        return "stale"
    if merge != "CLEAN":
        return "blocked"
    if not states:
        return "pending"
    # gh-pr-merge-dependabot.sh refuses a rollup in which nothing succeeded, so this must not call one green.
    return "green" if "success" in states else "blocked"


def action_for(state: str, pr: dict, asked_heads: set[str]) -> str:
    """What the night does about a state: `merge`, `rebase`, `rerun`, `repair`, `report` or `wait`."""
    if state == "stale":
        return "wait" if pr["headRefOid"] in asked_heads else "rebase"
    return ACTIONS.get(state, "report")


def cause_of(title: str) -> str:
    """A bump's dependency and versions, without its commit prefix and directory: what two pull requests share."""
    return " ".join(DIRECTORY.sub("", PREFIX.sub("", title.strip())).lower().split())


# A run, the preflight, the power request and the chain.

CUTOFF = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
# ES_CONTINUOUS alone clears a request; with ES_SYSTEM_REQUIRED it holds the system out of sleep, display or not.
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
PREFLIGHT = ((("gh", "auth", "status"), "gh is not signed in"), (("claude", "--version"), "claude does not start"))


def start_night(root, pairs: int, now: datetime) -> str:
    """Open a run of kind `deps` under artifacts/dispatch/, which `/dispatch` never takes for one of its own."""
    name = runs.new_run(root, pairs, "en", now, False)
    directory = runs.run_dir(root, name)
    state = runs.load_state(directory)
    state["kind"] = "deps"
    state["deps"] = {"asked": [], "rerun": [], "seen": {}, "events": []}
    runs.save_state(directory, state)
    return name


def open_deps_run(root) -> str | None:
    """The newest night with no report, which the next night resumes; None when every night reported."""
    base = Path(root) / "artifacts" / "dispatch"
    if not base.is_dir():
        return None
    for path in sorted((p for p in base.iterdir() if p.is_dir() and runs.RUN_NAME.fullmatch(p.name)),
                       key=lambda p: p.name, reverse=True):
        if runs._deps_run(path) and not (path / "report.md").exists():
            return path.name
    return None


def dispatch_open(root, tasks_path) -> str | None:
    """The `/dispatch` run open in this checkout, beside which a night repairs nothing."""
    return runs.open_run(root, tasks_path)[0]


def task_list(root) -> Path:
    return board.task_list(root)


def preflight(run_command) -> list[str]:
    """What stops a night before its first pass: each of `gh` and `claude` that does not answer."""
    problems = []
    for argv, meaning in PREFLIGHT:
        try:
            code = run_command(list(argv))
        except Refusal as error:
            problems.append(f"`{' '.join(argv)}`: {error}")
            continue
        if code:
            problems.append(f"`{' '.join(argv)}` exited {code}: {meaning}")
    return problems


class Awake:
    """Holds a system-required power request, so a machine a timer woke does not suspend under the night.

    Windows only, since the request is its API; elsewhere entering and leaving ask nothing.
    """

    def __init__(self, kernel32=None):
        self.kernel32 = kernel32

    def __enter__(self):
        if self.kernel32 is None and os.name == "nt":
            import ctypes
            self.kernel32 = ctypes.windll.kernel32
        if self.kernel32 is not None:
            self.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        return self

    def __exit__(self, *raised):
        if self.kernel32 is not None:
            self.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        return False


def chain(checkouts: list[str], run_child, kernel32=None) -> int:
    """One night a checkout, in order and past a failure, under one power request; the highest exit."""
    worst = 0
    with Awake(kernel32):
        for checkout in checkouts:
            try:
                code, why = run_child(checkout), ""
            except OSError as error:
                code, why = 2, f" ({error})"
            print(f"{checkout}: exit {code}{why}", flush=True)
            worst = max(worst, code)
    return worst


def cutoff_after(start: datetime, cutoff: str) -> datetime:
    """The next moment the clock reads `cutoff` after `start`: today, or tomorrow when today's has passed."""
    hour, minute = (int(part) for part in cutoff.split(":"))
    end = start.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return end if end > start else end + timedelta(days=1)


def _night_child(checkout):
    return subprocess.run([sys.executable, ".claude/scripts/deps_run.py", "night"], cwd=checkout).returncode


def _command(root):
    def run_command(argv):
        exe = board.path_which(argv[0])
        if not exe:
            raise Refusal(f"no {argv[0]} on PATH")
        return board._child([exe, *argv[1:]], root)[0]
    return run_command


def _pairs(text):
    if not re.fullmatch(r"[1-4]", text):
        raise argparse.ArgumentTypeError(f"--pairs {text!r} is outside 1 to 4")
    return int(text)


def _cutoff(text):
    if not CUTOFF.fullmatch(text):
        raise argparse.ArgumentTypeError(f"--cutoff {text!r} is not hh:mm")
    return text


def _parser():
    parser = argparse.ArgumentParser(prog="deps_run.py")
    sub = parser.add_subparsers(dest="command", required=True)
    night = sub.add_parser("night")
    night.add_argument("--pairs", type=_pairs, default=2)
    night.add_argument("--cutoff", type=_cutoff, default="06:00")
    night.add_argument("--dry-run", action="store_true")
    night.add_argument("--root", default=".")
    sub.add_parser("chain").add_argument("checkouts", nargs="+")
    return parser


def night(args, run_command, clock) -> int:
    """Preflight, then this checkout's night: the one left unreported, or a new one."""
    problems = preflight(run_command)
    if open_deps_run(args.root) is None:
        start_night(args.root, args.pairs, clock())
    return 3 if problems else 0


def main(argv=None, run_command=None, clock=None, run_child=None, kernel32=None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "chain":
        return chain(args.checkouts, run_child or _night_child, kernel32)
    try:
        return night(args, run_command or _command(args.root), clock or runs.now)
    except Refusal as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
