"""The night that lands Dependabot's pull requests: sort each one, act on it through a fixed helper, report.

A script and not a session (docs/commands/deps.md, *A script, not a session*). The sorting half reads nothing and
writes nothing; the helpers under `Tools` are the only route to GitHub.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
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


# The pass: one reading of every open pull request, and what each state is owed.

PASS_SECONDS = 300
UNREAD_PASSES = 3
# How long a state nobody saved still counts as a running night's: several passes, since each one saves it.
HELD_SECONDS = 1800
OID = re.compile(r"[0-9a-f]{40}")
ROW_TEXTS = ("title", "headRefName", "mergeable", "mergeStateStatus")
NOT_YET = "red: repair arrives in a later pull request"
ENDED = "the night ended before this write"


class Unread(Exception):
    """A read of GitHub that did not arrive, or not as expected: nothing it would have shown is acted on."""


def _last_line(text):
    lines = [line for line in text.splitlines() if line.strip()]
    return board.one_line(lines[-1], 200) if lines else ""


def _checks_problem(checks):
    if not isinstance(checks, list):
        return "checks that are not a list"
    for check in checks:
        if not isinstance(check, dict) or not all(isinstance(check.get(key), str) for key in ("name", "state")):
            return "a check that is not a name and a state"
    return None


def _row_problem(row):
    if not isinstance(row, dict):
        return "a row that is not an object"
    if type(row.get("number")) is not int or row["number"] <= 0:
        return "a row with no number"
    if not all(isinstance(row.get(key), str) for key in ROW_TEXTS):
        return f"#{row['number']} without its text fields"
    if not isinstance(row.get("headRefOid"), str) or not OID.fullmatch(row["headRefOid"]):
        return f"#{row['number']} with no head oid"
    if type(row.get("isCrossRepository")) is not bool:
        return f"#{row['number']} without its fork flag"
    problem = _checks_problem(row.get("checks"))
    return f"#{row['number']} with {problem}" if problem else None


class Tools:
    """Every read and write a night makes, each one fixed-field helper run from the checkout as its grant names it."""

    def __init__(self, root):
        self.root = root

    def _run(self, script, *args):
        try:
            return board._child([board.git_bash(), f".claude/scripts/{script}", *args], self.root)
        except Refusal as error:
            return -1, "", str(error)

    def _read(self, script):
        code, out, err = self._run(script)
        if code:
            raise Unread(f"{script} exited {code}: {_last_line(err or out)}")
        try:
            rows = json.loads(out)
        except ValueError:
            raise Unread(f"{script} did not print JSON") from None
        if not isinstance(rows, list):
            raise Unread(f"{script} did not print a list")
        return rows

    def list_prs(self) -> list[dict]:
        rows = self._read("pr-dependabot-list.sh")
        for row in rows:
            problem = _row_problem(row)
            if problem:
                raise Unread(f"pr-dependabot-list.sh printed {problem}")
        return rows

    def main_checks(self) -> dict[str, str]:
        rows = self._read("pr-main-checks.sh")
        problem = _checks_problem(rows)
        if problem:
            raise Unread(f"pr-main-checks.sh printed {problem}")
        checks = {}
        for row in rows:
            # A name run twice on one commit is failed when either run is: that is the one a bump is excused by.
            if checks.get(row["name"]) not in FAILED_STATES:
                checks[row["name"]] = row["state"]
        return checks

    def main_red(self) -> list[str]:
        try:
            return board.main_red(self.root)
        except Refusal as error:
            raise Unread(str(error)) from None

    def own(self, pr: int, oid: str) -> tuple[int, str]:
        """(0, "") for a pull request wholly Dependabot's, (3, why) for a foreign one, (2, why) when it cannot say."""
        code, _, err = self._run("dependabot-own-read.sh", str(pr), oid)
        line = _last_line(err)
        if code == 0:
            return 0, ""
        return (3 if code == 3 and line.startswith("foreign:") else 2), line

    def _write(self, script, pr, oid):
        code, out, err = self._run(script, str(pr), oid)
        return code, _last_line(err or out) if code else ""

    def merge(self, pr: int, oid: str) -> tuple[int, str]:
        return self._write("gh-pr-merge-dependabot.sh", pr, oid)

    def rebase(self, pr: int, oid: str) -> tuple[int, str]:
        return self._write("gh-pr-dependabot-rebase.sh", pr, oid)

    def rerun(self, pr: int, oid: str) -> tuple[int, str]:
        return self._write("gh-pr-dependabot-rerun.sh", pr, oid)


def no_repair(reds: list[dict]) -> list[tuple[dict, str]]:
    """The repair of a night that has none yet: each red pull request, and the line its report carries."""
    return [(pr, NOT_YET) for pr in reds]


class _Pass:
    """One pass's bookkeeping: the events it records, the heads it remembers, and whether it wrote anything."""

    def __init__(self, state, tools, dry, halted, saved):
        self.deps, self.tools, self.dry = state["deps"], tools, dry
        self.halted, self.saved = halted or (lambda: False), saved or (lambda: None)
        self.deps["pass"] = []
        self.changed = False
        self.red_lines = []
        self.main = None

    def record(self, pr, state, action, outcome):
        number = pr["number"] if pr else None
        title = board.one_line(pr["title"], 120) if pr else ""
        self.deps["pass"].append(action)
        if self.dry:
            print(f"#{number} {state} -> {action}  {title}" if pr else f"unread: {outcome}", flush=True)
            return
        event = {"pr": number, "title": title, "oid": pr["headRefOid"] if pr else "", "state": state,
                 "action": action, "outcome": outcome}
        earlier = [e for e in self.deps["events"] if e["pr"] == number]
        # A pass that finds what the last one found says it once, or a night of waiting is a report of waits.
        if earlier and earlier[-1] == event:
            return
        self.deps["events"].append(event)
        self.saved()

    def listed(self):
        prs = self.tools.list_prs()
        for pr in prs:
            self.deps["seen"].setdefault(str(pr["number"]), board.one_line(pr["title"], 120))
        # What is still open, for the report: one seen earlier and gone from here was closed or merged elsewhere.
        self.deps["listed"] = sorted(pr["number"] for pr in prs)
        return prs

    def state_of(self, pr):
        if pr["isCrossRepository"]:
            return "foreign"
        rerun = set(self.deps["rerun"])
        if self.main is None and not self.red_lines and pr["headRefOid"] in rerun and failed_checks(pr):
            self.main = self.tools.main_checks()
        return classify_pr(pr, self.main or {}, rerun, set(self.deps["asked"]), bool(self.red_lines))

    def may_write(self, pr, state):
        """Whether a write to this pull request may go ahead, recording why not when it may not."""
        if self.halted():
            self.record(pr, state, "wait", ENDED)
            return False
        code, why = self.tools.own(pr["number"], pr["headRefOid"])
        if code:
            self.record(pr, state, "report" if code == 3 else "wait", why or "the ownership check did not say")
            return False
        # Asked again: the ownership read is a helper that can take minutes, and the write comes straight after.
        if self.halted():
            self.record(pr, state, "wait", ENDED)
            return False
        return True

    def write(self, pr, state, action, call, done, heads=None):
        """One write through its helper; a refusal is reported, never retried within the pass."""
        code, line = call(pr["number"], pr["headRefOid"])
        if code == 0:
            if heads is not None:
                heads.append(pr["headRefOid"])
            self.changed = True
            self.record(pr, state, action, done)
        elif code == 3:
            self.record(pr, state, "report", f"{action} refused: {line}")
        else:
            self.record(pr, state, "report", f"{action} failed (exit {code}): {line}")

    def merges(self, prs):
        """Merge each green pull request, one at a time, with a fresh list after every merge tried."""
        tried = set()
        while not self.dry:
            rows = [pr for pr in prs if pr["number"] not in tried]
            pr = next((row for row in rows if self.state_of(row) == "green"), None)
            if pr is None:
                break
            tried.add(pr["number"])
            if self.red_lines:
                self.record(pr, "green", "report",
                            f"main is red ({'; '.join(self.red_lines)}): nothing merges onto it")
            elif self.may_write(pr, "green"):
                self.write(pr, "green", "merge", self.tools.merge, "merged")
                # A merge can move every other pull request, and a refused one says this list is already old.
                prs = self.listed() if len(rows) > 1 else []
        return [pr for pr in prs if pr["number"] not in tried]

    def rest(self, prs, repair):
        reds = []
        for pr in prs:
            state = self.state_of(pr)
            action = action_for(state, pr, set(self.deps["asked"]))
            if self.dry:
                # A night would merge nothing onto a red main, so a dry run must not print that it would.
                self.record(pr, state, "report" if action == "merge" and self.red_lines else action, "dry run")
            elif action == "repair":
                reds.append(pr)
            elif action == "rebase":
                if self.may_write(pr, state):
                    self.write(pr, state, action, self.tools.rebase, "asked Dependabot to rebase",
                               self.deps["asked"])
            elif action == "rerun":
                if self.may_write(pr, state):
                    self.write(pr, state, action, self.tools.rerun, "reran the failed jobs", self.deps["rerun"])
            else:
                self.record(pr, state, action, self.why(pr, state))
        for pr, outcome in (repair(reds) if reds else []):
            self.record(pr, "red", "report", outcome)

    def why(self, pr, state):
        if state == "foreign":
            return "foreign: the head is in another repository"
        if state == "red-main":
            return "red on main too: " + ("; ".join(self.red_lines) or ", ".join(failed_checks(pr)))
        if state == "stale":
            return "waiting for the rebase Dependabot was asked for"
        if state == "pending":
            return "its checks or its mergeability are not settled"
        if state == "green":
            return "green"
        if pr["mergeStateStatus"] == "CLEAN":
            return "blocked: no check succeeded"
        return f"blocked: GitHub's merge state is {pr['mergeStateStatus']}"


def one_pass(state: dict, tools, repair, dry: bool, halted=None, saved=None) -> bool:
    """One pass over every open pull request; whether it wrote anything to GitHub.

    Each action is an event in `state["deps"]["events"]`, saved as it is made. A read that fails ends the pass with
    what it had already done: an unread pull request is never green.
    """
    run = _Pass(state, tools, dry, halted, saved)
    try:
        run.red_lines = list(tools.main_red())
        run.rest(run.merges(run.listed()), repair)
        run.deps["unread"] = 0
    except Unread as error:
        run.deps["unread"] = run.deps.get("unread", 0) + 1
        run.record(None, "unread", "report", str(error))
    return run.changed


def night_loop(root, run: str, tools, repair, cutoff: datetime, clock, sleep) -> str:
    """Pass after pass until one moves nothing and leaves nothing waiting, the cutoff, or the stop file; which."""
    directory = runs.run_dir(root, run)
    state = runs.load_state(directory)

    def ended():
        if clock() >= cutoff:
            return "the cutoff"
        return "the stop file" if (directory / "STOP").exists() else None

    def saved():
        runs.save_state(directory, state)
    while True:
        why = ended()
        if why:
            break
        changed = one_pass(state, tools, repair, False, lambda: ended() is not None, saved)
        # Saved every pass, new event or not: the file's age is how a second night tells this one is alive.
        saved()
        why = ended()
        if why:
            break
        # One read that did not arrive is read again; a third in a row is GitHub or `gh` down, not a slow answer.
        unread = state["deps"].get("unread", 0)
        if unread >= UNREAD_PASSES:
            why = "three passes in a row could not be read"
            break
        if not unread and not changed and not {"wait", "rebase", "rerun"} & set(state["deps"]["pass"]):
            why = "nothing left to move"
            break
        sleep(PASS_SECONDS)
    state["deps"]["ended"] = why
    saved()
    return why


# The report: every pull request the night listed, under the one heading its last event puts it.

SECTIONS = ("Merged", "Repaired", "Still waiting", "Needs a human", "Usage")
WAITING = ("wait", "rebase", "rerun")
NO_USAGE = "no executor ran, so the night spent no model usage"


def section_of(events_for_pr: list[dict]) -> str:
    """The heading a pull request's last event puts it under; one with no event at all is still waiting."""
    if not events_for_pr:
        return "Still waiting"
    last = events_for_pr[-1]
    if last["outcome"] in ("merged", "repaired"):
        return last["outcome"].capitalize()
    return "Still waiting" if last["action"] in WAITING else "Needs a human"


def _human_lines(notes):
    lines = list(notes.get("problems") or [])
    if notes.get("unknown"):
        lines.append(notes["unknown"])
    if notes.get("beside"):
        lines.append(f"`/dispatch` run {notes['beside']} is open here: a red pull request is reported, not repaired")
    unread = [event["outcome"] for event in notes["events"] if event["pr"] is None]
    return lines + [f"a pass was not read: {why}" for why in dict.fromkeys(unread)]


def write_report(root, run: str, usage_lines: list[str]) -> Path:
    """Write the run's report.md, which is also what ends the run for `open_deps_run`."""
    directory = runs.run_dir(root, run)
    notes = runs.load_state(directory)["deps"]
    found = {name: [] for name in SECTIONS}
    found["Needs a human"] = _human_lines(notes)
    found["Usage"] = list(usage_lines) or [NO_USAGE]
    titles = dict(notes["seen"])
    for event in notes["events"]:
        if event["pr"] is not None:
            titles.setdefault(str(event["pr"]), event["title"])
    still_open, gone = notes.get("listed"), []
    for number in sorted(titles, key=int):
        events = [event for event in notes["events"] if event["pr"] == int(number)]
        section = section_of(events)
        # Closed by Dependabot or landed by hand mid-night: neither waiting nor anyone's to act on.
        if still_open is not None and int(number) not in still_open and section not in ("Merged", "Repaired"):
            gone.append(f"#{number} {titles[number]}")
            continue
        why = events[-1]["outcome"] if events else "listed, and nothing was done about it"
        found[section].append(f"#{number} {titles[number]}: {why}")
    ended = "before its first pass"
    if notes.get("ended"):
        ended = f"on {notes['ended']}"
    elif notes["events"]:
        ended = "before a pass of this attempt; the events are an earlier attempt's"
    text = [f"# Dependabot night {run}", "", f"Ended {ended}."]
    if gone:
        text += ["", f"No longer open, and not merged by this night: {'; '.join(gone)}."]
    for name in SECTIONS:
        text += ["", f"## {name}", "", *(f"- {board.one_line(line)}" for line in found[name] or ["none"])]
    path = directory / "report.md"
    board._write(path, "\n".join(text) + "\n")
    return path


def cutoff_after(start: datetime, cutoff: str) -> datetime:
    """The next moment the clock reads `cutoff` after `start`: today, or tomorrow when today's has passed."""
    hour, minute = (int(part) for part in cutoff.split(":"))
    end = start.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return end if end > start else end + timedelta(days=1)


def night_argv(until: datetime, pairs: int | None = None) -> list[str]:
    """A chained night's command line: its end as a moment, since a time of day read after it means tomorrow."""
    limit = [] if pairs is None else ["--pairs", str(pairs)]
    return [sys.executable, ".claude/scripts/deps_run.py", "night", "--until", until.isoformat(), *limit]


def _night_child(checkout, until, pairs=None):
    return subprocess.run(night_argv(until, pairs), cwd=checkout).returncode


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


def _until(text):
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise argparse.ArgumentTypeError(f"--until {text!r} is not a moment with its offset")
    return moment


def _parser():
    parser = argparse.ArgumentParser(prog="deps_run.py")
    sub = parser.add_subparsers(dest="command", required=True)
    night = sub.add_parser("night")
    night.add_argument("--pairs", type=_pairs, default=2)
    night.add_argument("--cutoff", type=_cutoff, default="06:00")
    night.add_argument("--until", type=_until)
    night.add_argument("--dry-run", action="store_true")
    chained = sub.add_parser("chain")
    chained.add_argument("--pairs", type=_pairs)
    chained.add_argument("--cutoff", type=_cutoff, default="06:00")
    chained.add_argument("checkouts", nargs="+")
    return parser


def _dry_run(tools, problems) -> int:
    """One pass that writes nothing, to GitHub or to disk: a line a pull request, and 3 if it could not read."""
    for problem in problems:
        print(f"preflight: {problem}", flush=True)
    if problems:
        return 3
    state = {"deps": {"asked": [], "rerun": [], "seen": {}, "events": []}}
    one_pass(state, tools, no_repair, True)
    return 3 if state["deps"].get("unread") else 0


def _fresh(path):
    """Whether a state was saved lately. A pid alone can be another process's after a reboot, and would then hold
    the run against every later night."""
    try:
        return time.time() - path.stat().st_mtime < HELD_SECONDS
    except OSError:
        return False


def night(root, args, run_command, clock, tools, sleep, kernel32) -> int:
    """Preflight, then this checkout's night, the one left unreported or a new one, and its report at every end."""
    problems = preflight(run_command)
    if args.dry_run:
        return _dry_run(tools, problems)
    run = open_deps_run(root) or start_night(root, args.pairs, clock())
    directory = runs.run_dir(root, run)
    state = runs.load_state(directory)
    notes = state["deps"]
    # An unreported run is a night that died or one still running, and two writers of one state lose each other's
    # events: the second would ask again for every rebase the first had asked for.
    owner = notes.get("pid")
    if owner != os.getpid() and runs.alive(owner) and _fresh(directory / "state.json"):
        raise Refusal(f"night {run} is still running as pid {owner}")
    notes["pid"] = os.getpid()
    # What an earlier attempt at this run noted about itself is not true of this one.
    for stale in ("beside", "unknown", "ended"):
        notes.pop(stale, None)
    if not problems:
        try:
            notes["beside"] = dispatch_open(root, task_list(root))
        except Refusal as error:
            notes["unknown"] = f"could not tell whether `/dispatch` is open here: {error}"
    # A resumed run keeps the heads it asked about and starts its count of unread passes again.
    notes.update(problems=problems, unread=0)
    runs.save_state(directory, state)
    if not problems:
        with Awake(kernel32):
            night_loop(root, run, tools, no_repair, args.until or cutoff_after(clock(), args.cutoff), clock, sleep)
    print(write_report(root, run, []), flush=True)
    return 3 if problems else 0


def main(argv=None, run_command=None, clock=None, run_child=None, kernel32=None, tools=None, sleep=None,
         root=".") -> int:
    """`root` is the checkout, the working directory but in a suite: no argument names one, since the command's
    grant approves the line and another tree's helpers would run under it."""
    args = _parser().parse_args(argv)
    if args.command == "chain":
        # One end for every night of the chain, worked out before the first: a night started after it ends at once.
        until = cutoff_after((clock or runs.now)(), args.cutoff)
        child = run_child or (lambda checkout, end: _night_child(checkout, end, args.pairs))
        return chain(args.checkouts, lambda checkout: child(checkout, until), kernel32)
    try:
        return night(root, args, run_command or _command(root), clock or runs.now, tools or Tools(root),
                     sleep or time.sleep, kernel32)
    except Refusal as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
