"""The night that lands Dependabot's pull requests: sort each one, act on it through a fixed helper, report.

A script and not a session (docs/commands/deps.md, *A script, not a session*). The sorting half reads nothing and
writes nothing; the helpers under `Tools` are the only route to GitHub.
"""

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import dispatch_board as board
import dispatch_run as runs
import gh_limit
from awake import Awake
from dispatch_board import Refusal

# The read helpers print a check as one of eleven words: these ten and `pending`.
GREEN_STATES = {"success", "skipped", "neutral"}
FAILED_STATES = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale", "error"}

ACTIONS = {
    "green": "merge",
    "red-first": "rerun",
    "red": "repair",
    "pending": "wait",
    "held": "prepare",
    "managed": "hand",
    "untold": "wait",
    "young": "later"}
PREFIX = re.compile(r"^\w+(?:\([^)]*\))?!?:\s*")
DIRECTORY = re.compile(r"\s+in\s+/\S*")
GROUP_TITLE = re.compile(r"bump the \S+ group\b")
UNNAMED_DIRECTORIES = re.compile(r"\sacross \d+ director(?:y|ies)\b")


def failed_checks(pr: dict) -> list[str]:
    """The names of a pull request's failed checks, once each; the list helper leaves out a cancelled duplicate's."""
    return sorted({check["name"] for check in pr["checks"] if check["state"] in FAILED_STATES})


def classify_pr(
    pr: dict,
    main_checks: dict[str, str],
    rerun_heads: set[str],
    asked_heads: set[str],
    main_red: bool
) -> str:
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
        # Not failed on `main` is green there only once settled: one still running after a merge may yet fail.
        if any(main_checks.get(name, "success") not in GREEN_STATES | FAILED_STATES for name in failed):
            return "pending"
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
    # Before the next rule: GitHub calls a head whose required checks have not started `BLOCKED`.
    if not states:
        return "pending"
    if merge != "CLEAN":
        return "blocked"
    # gh-pr-merge-dependabot.sh refuses a rollup in which nothing succeeded, so this must not call one green.
    return "green" if "success" in states else "blocked"


def action_for(state: str, pr: dict, asked_heads: set[str]) -> str:
    """What the night does about a state: `merge`, `rebase`, `rerun`, `repair`, `prepare`, `hand`, `report`, `wait`,
    or `later`, which a later night and not this one waits for."""
    if state == "stale":
        return "wait" if pr["headRefOid"] in asked_heads else "rebase"
    return ACTIONS.get(state, "report")


def cause_of(title: str, branch: str = "") -> str:
    """A bump's dependency and versions, without its commit prefix and directory: what two pull requests share.

    A group's title names no version, so its cause also takes the digest ending its branch, which Dependabot changes
    with the group's update set: next to the name, so only a name of some ninety characters reaches the line cut."""
    cause = " ".join(DIRECTORY.sub("", PREFIX.sub("", title.strip())).lower().split())
    group, digest = GROUP_TITLE.match(cause), branch.rsplit("/", 1)[-1].rsplit("-", 1)[-1].lower()
    return f"{cause[:group.end()]} set {digest}{cause[group.end():]}" if group and digest else cause


# A target's hold: dependencies a person lands and the night prepares, read from `.harness/config.json`
# (docs/commands/deps.md, *A held dependency is a person's*).
CONFIG = Path(".harness") / "config.json"
HOLD_KEY = "deps_hold"


def hold_problem(value: object) -> str | None:
    """Why a `deps_hold` value is not a hold: a list of names, each one word, since a title is matched word by word."""
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        return f"{HOLD_KEY!r} must be a list of strings"
    for name in value:
        # A blank name or one with a space matches no word of any title, so it would hold nothing and say nothing.
        if not name or name != "".join(name.split()):
            return f"{HOLD_KEY!r} name {name!r} must be one word: no blank and no whitespace"
    return None


def held_by(title: str, hold) -> str | None:
    """The first hold name any word of a pull request's title matches, case folded and as a glob; None for none.

    The hold matches the title alone, and a group's names its group, not its members, so a held dependency is kept
    out of every group or its group is held by name."""
    words = [word.strip(",;:`'\"()[]") for word in PREFIX.sub("", title.strip()).lower().split()]
    for name in hold:
        if any(word and fnmatch.fnmatchcase(word, name.lower()) for word in words):
            return name
    return None


def read_hold(root) -> tuple[str, ...]:
    """The checkout's hold, empty where its config names none; a config it cannot read is an unread pass."""
    path = Path(root) / CONFIG
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unread(f"could not read {CONFIG.as_posix()}: {error}") from None
    if not isinstance(raw, dict):
        raise Unread(f"{CONFIG.as_posix()} is not a JSON object")
    value = raw.get(HOLD_KEY, [])
    problem = hold_problem(value)
    if problem:
        raise Unread(f"{CONFIG.as_posix()} {problem}")
    return tuple(value)


# The files a harness sync renders here, read from `.harness/manifest.json`: a bump of those alone can never land in
# this repository (docs/commands/deps.md, *A bump of managed files is the harness's*).
MANIFEST = Path(".harness") / "manifest.json"
HARNESS = "blueprint-harness"


def read_managed(root) -> frozenset:
    """The paths the harness manages in this checkout; a manifest it cannot read is an unread pass."""
    try:
        raw = json.loads((Path(root) / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unread(f"could not read {MANIFEST.as_posix()}: {error}") from None
    files = raw.get("files") if isinstance(raw, dict) else None
    if not isinstance(files, dict) or not files:
        raise Unread(f"{MANIFEST.as_posix()} names no managed files")
    return frozenset(files)


# A run, the preflight and the chain.

CUTOFF = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
PREFLIGHT = ((("gh", "auth", "status"), "gh is not signed in"), (("claude", "--version"), "claude does not start"))
# A chain's pid and the moment it wrote them, in each of its checkouts, from before its first night to after its last.
CHAIN = Path("artifacts") / "dispatch" / "chain.json"


def start_night(root, pairs: int, now: datetime) -> str:
    """Open a run of kind `deps` under artifacts/dispatch/, which `/dispatch` never takes for one of its own."""
    # One save: a state without `kind` is one `open_run` would take for /dispatch's, a crash before a second or not.
    return runs.new_run(
        root,
        pairs,
        "en",
        now,
        False,
        kind="deps",
        deps={"asked": [], "rerun": [], "seen": {}, "events": []})


def save_notes(directory, notes):
    """The night's own notes written into state.json as it stands now, under the run's lock: the board commands a
    repair runs write the groups of this same file, which a save of the night's earlier copy would erase."""
    with runs.state_lock(directory):
        fresh = runs.load_state(directory)
        fresh["deps"] = notes
        runs.save_state(directory, fresh)


def open_deps_run(root) -> str | None:
    """The newest night with no report, which the next night resumes; None when every night reported."""
    base = Path(root) / "artifacts" / "dispatch"
    if not base.is_dir():
        return None
    for path in sorted(
        (p for p in base.iterdir() if p.is_dir() and runs.RUN_NAME.fullmatch(p.name)),
        key=lambda p: p.name,
        reverse=True
    ):
        if runs._deps_run(path) and not (path / "report.md").exists():
            return path.name
    return None


def unfinished_nights(root) -> list[str]:
    """Each night, reported or not, that left a repair's group open: a later night ends it before its first pass."""
    base = Path(root) / "artifacts" / "dispatch"
    found = []
    for path in sorted(base.iterdir(), key=lambda p: p.name) if base.is_dir() else []:
        if not path.is_dir() or not runs.RUN_NAME.fullmatch(path.name) or not runs._deps_run(path):
            continue
        groups = runs.load_state(path).get("groups", {})
        if any(not isinstance(entry, dict) or entry.get("status") not in runs.CLOSED for entry in groups.values()):
            found.append(path.name)
    return found


def dispatch_open(root, tasks_path) -> str | None:
    """The `/dispatch` run open in this checkout, beside which a night launches nothing."""
    return runs.open_run(root, tasks_path)[0]


def task_list(root) -> Path:
    return board.task_list(root)


def preflight(run_command, wait=lambda: False) -> list[str]:
    """What stops a night before its first pass: each of `gh` and `claude` that does not answer. One GitHub's hourly
    limit refused is asked again after each `wait()`, until that says there is no time left."""
    problems = []
    for argv, meaning in PREFLIGHT:
        try:
            code = run_command(list(argv))
            while code == gh_limit.CODE and wait():
                code = run_command(list(argv))
        except Refusal as error:
            problems.append(f"`{' '.join(argv)}`: {error}")
            continue
        if code:
            # `gh auth status` calls the token invalid for the limit's 403 too.
            limited = code == gh_limit.CODE and gh_limit.held()
            problems.append(f"`{' '.join(argv)}` exited {code}: {limited or meaning}")
    return problems


def chain(checkouts: list[str], run_child, kernel32=None) -> int:
    """One night a checkout, in order and past a failure, under one power request; the highest exit. Each checkout's
    CHAIN names the chain until it ends: a night records its pid only after its preflight, or as it first
    waits there, so a reader between two nights would otherwise find nothing holding the machine."""
    worst, mark = 0, {"pid": os.getpid(), "at": time.time()}
    marks = [_mark(checkout, mark) for checkout in checkouts]
    try:
        with Awake(kernel32):
            for checkout in checkouts:
                try:
                    code, why = run_child(checkout), ""
                except OSError as error:
                    code, why = 2, f" ({error})"
                print(f"{checkout}: exit {code}{why}", flush=True)
                # On POSIX a child a signal ended has a negative code, which would count as better than 0.
                worst = max(worst, code if code >= 0 else 128 - code)
        # Last, so the end of the log is what has waited for a person since the night before.
        stood = [line for checkout in checkouts for line in stood_lines(checkout)]
        if stood:
            print(board.one_line(f"needs a human, two nights running: {'; '.join(stood)}", 4000), flush=True)
    finally:
        for path in filter(None, marks):
            _unmark(path, mark)
    return worst


def _mark(checkout, mark) -> Path | None:
    """CHAIN written in `checkout`, or None where it is no directory or refuses the write."""
    path = Path(checkout) / CHAIN
    if not Path(checkout).is_dir():
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(mark), encoding="utf-8")
    except OSError:
        return None
    return path


def _unmark(path, mark):
    """`path` removed while it still names this chain: one a later chain wrote over is that chain's."""
    try:
        if json.loads(path.read_text(encoding="utf-8")) == mark:
            path.unlink()
    except (OSError, ValueError):
        pass


# The pass: one reading of every open pull request, and what each state is owed.

PASS_SECONDS = 300
# After a merge GitHub recomputes every other pull request's mergeability and answers UNKNOWN for some seconds: a
# head green but for that is listed again this often, up to this long, before it is left to the next pass.
SETTLE_STEP = 10
SETTLE_SECONDS = 60
UNREAD_PASSES = 3
# How long a state nobody saved still counts as a running night's: several passes, since each one saves it.
HELD_SECONDS = 1800
# How often a night with an executor running looks for its exit, and how long one of the repair's own commands may
# take: a fork or a removal of a large tree, not an executor, which is never run through `call`.
CHILD_SECONDS = 30
REPAIR_TIMEOUT = 600
# How long the listing may take. A token refused the rollup has every head's checks read one head after another, some
# seconds each, and the helper lists up to 199; half of HELD_SECONDS, so a night still listing is not taken for dead.
LIST_TIMEOUT = 900
# How long `main`'s checks and a merge may take: each reads one head, three times over some waits where GitHub left a
# job of it unfinished, and one reading of 23 checks took 25 s.
SETTLED_TIMEOUT = 300
# How many passes a head GitHub calls clean may show no check at all before it stops counting as waiting.
BARE_PASSES = 3
# How many passes a head Dependabot was asked to rebase may stay the listed one before it stops counting as waiting.
ASKED_PASSES = 6
# How many passes a write to one head may fail, its answer lost or GitHub down, before it stops counting as waiting.
WRITE_PASSES = 3
# How long a bump's pull request stands before the night lands, repairs or hands it on: a version is at least as old as
# the pull request that proposes it, and a release taken over by a stranger is mostly found within days.
VERSION_AGE = timedelta(days=3)
# How long past its end a night waits for an executor: one that hangs must not hold the machine awake for good.
LINGER_SECONDS = 7200
OID = re.compile(r"[0-9a-f]{40}")
ROW_TEXTS = ("title", "headRefName", "createdAt", "mergeable", "mergeStateStatus")
NOT_YET = "red: this pass repairs nothing"
UNANSWERED = f"Dependabot has not rebased this head in {ASKED_PASSES} passes"
ENDED = "the night ended before this write"
# gh-pr-dependabot-rerun.sh's exit for a head no rerun can change.
NO_RERUN = 4
# Its exit for a head with a run unfinished: nothing was rerun, so the head keeps its one rerun.
UNFINISHED = 5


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


def _opened(row) -> datetime | None:
    try:
        opened = datetime.fromisoformat(row["createdAt"])
    except ValueError:
        return None
    return opened if opened.tzinfo else None


def _row_problem(row):
    if not isinstance(row, dict):
        return "a row that is not an object"
    if type(row.get("number")) is not int or row["number"] <= 0:
        return "a row with no number"
    if not all(isinstance(row.get(key), str) for key in ROW_TEXTS):
        return f"#{row['number']} without its text fields"
    if not isinstance(row.get("headRefOid"), str) or not OID.fullmatch(row["headRefOid"]):
        return f"#{row['number']} with no head oid"
    if _opened(row) is None:
        return f"#{row['number']} with no moment it was opened"
    if type(row.get("isCrossRepository")) is not bool:
        return f"#{row['number']} without its fork flag"
    problem = _checks_problem(row.get("checks"))
    return f"#{row['number']} with {problem}" if problem else None


class Tools:
    """Every read and write a night makes, each one fixed-field helper run from the checkout as its grant names it."""

    def __init__(self, root):
        self.root = root

    def _read(self, script, limit=board.CHILD_TIMEOUT, args=()):
        code, out, err = self.call(script, *args, limit=limit)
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
        rows = self._read("pr-dependabot-list.sh", LIST_TIMEOUT)
        for row in rows:
            problem = _row_problem(row)
            if problem:
                raise Unread(f"pr-dependabot-list.sh printed {problem}")
        return rows

    def main_checks(self) -> dict[str, str]:
        rows = self._read("pr-main-checks.sh", SETTLED_TIMEOUT)
        problem = _checks_problem(rows)
        if problem:
            raise Unread(f"pr-main-checks.sh printed {problem}")
        checks = {}
        for row in rows:
            # A name run twice on one commit is failed when either run is: that is the one a bump is excused by. Then one
            # still unsettled outranks a green one, since it may yet fail.
            held = checks.get(row["name"])
            if held is None or (held not in FAILED_STATES
                                and (row["state"] in FAILED_STATES or held in GREEN_STATES)):
                checks[row["name"]] = row["state"]
        return checks

    def hold(self) -> tuple[str, ...]:
        return read_hold(self.root)

    def managed(self) -> frozenset:
        return read_managed(self.root)

    def changed(self, pr: int) -> list[str]:
        names = self._read("pr-dependabot-files.sh", args=(str(pr),))
        if not names or not all(isinstance(name, str) for name in names):
            raise Unread("pr-dependabot-files.sh did not print a list of names")
        return names

    def carried(self, pr: int) -> bool:
        """Whether the harness's `payload/` already holds what a head changes."""
        code, out, err = self.call("pr-dependabot-files.sh", str(pr), "carried")
        if code or out.strip() not in ("true", "false"):
            raise Unread(f"pr-dependabot-files.sh exited {code}: {_last_line(err or out)}")
        return out.strip() == "true"

    def repo(self) -> str:
        """This checkout's repository, `owner/name` as its config gives it."""
        try:
            return str(json.loads((Path(self.root) / CONFIG).read_text(encoding="utf-8"))["repo"])
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise Refusal(f"{CONFIG.as_posix()} names no repository: {error}") from None

    def file_in_harness(self, text: str) -> tuple[int, str]:
        """The exit and last line of the helper that files an issue in the harness, or comments on the open one."""
        code, out, err = self.call("gh-issue-harness.sh", "bug", SEVERITY, "code", stdin=text)
        return code, _last_line(err or out) if code else _last_line(out)

    def hand(self, pr: int, oid: str, issue: int) -> tuple[int, str]:
        code, out, err = self.call("gh-pr-dependabot-hand.sh", str(pr), oid, str(issue), limit=board.CHILD_TIMEOUT)
        return code, _last_line(err or out) if code else ""

    def main_red(self) -> list[str]:
        try:
            return board.main_red(self.root)
        except Refusal as error:
            raise Unread(str(error)) from None

    def own(self, pr: int, oid: str) -> tuple[int, str]:
        """(0, "") for a pull request wholly Dependabot's, (3, why) for a foreign one, (2, why) when it cannot say."""
        code, _, err = self.call("dependabot-own-read.sh", str(pr), oid, limit=board.CHILD_TIMEOUT)
        line = _last_line(err)
        if code == 0:
            return 0, ""
        return (3 if code == 3 and line.startswith("foreign:") else 2), line

    def _write(self, script, pr, oid, limit=board.CHILD_TIMEOUT):
        code, out, err = self.call(script, str(pr), oid, limit=limit)
        return code, _last_line(err or out) if code else ""

    def merge(self, pr: int, oid: str) -> tuple[int, str]:
        return self._write("gh-pr-merge-dependabot.sh", pr, oid, SETTLED_TIMEOUT)

    def rebase(self, pr: int, oid: str) -> tuple[int, str]:
        return self._write("gh-pr-dependabot-rebase.sh", pr, oid)

    def rerun(self, pr: int, oid: str) -> tuple[int, str]:
        """As `merge`, but for a line at 0 too: the runs it could not rerun beside the ones it did."""
        code, out, err = self.call("gh-pr-dependabot-rerun.sh", str(pr), oid, limit=board.CHILD_TIMEOUT)
        return code, _last_line(err or (out if code else ""))

    def issues(self) -> list[dict]:
        return self._read("gh-issue-list.sh")

    def owned(self) -> frozenset:
        """The issues the repository's owner opened: only one of those holds a cause as an earlier repair's."""
        try:
            return board.owned_issues(self.root)
        except Refusal as error:
            raise Unread(str(error)) from None

    def _argv(self, argv):
        if argv[0] == "git":
            exe = board.path_which("git")
            if not exe:
                raise Refusal("no git on PATH")
            return [exe, *argv[1:]]
        if argv[0].endswith(".py"):
            return [sys.executable, f".claude/scripts/{argv[0]}", *argv[1:]]
        return [board.git_bash(), f".claude/scripts/{argv[0]}", *argv[1:]]

    def call(self, *argv, stdin=None, env=None, limit=REPAIR_TIMEOUT) -> tuple[int, str, str]:
        """One command line, `git`, a `.py` or a bash helper by its first word, run to its end or its limit."""
        if env is not None:
            env = {**os.environ, **env}
        try:
            # Through `run_bounded` with its input too: a Python timeout alone does not end a hung Git Bash.
            code, out, err = board.run_bounded(
                self._argv(argv),
                self.root,
                limit,
                env,
                None if stdin is None else stdin.encode("utf-8"))
        except Refusal as error:
            return -1, "", str(error)
        except subprocess.TimeoutExpired:
            return -1, "", f"{argv[0]} took over {limit} s"
        except OSError as error:
            return -1, "", f"could not start {argv[0]}: {error}"
        return code, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")

    def spawn(self, *argv):
        """A command line left running, an executor's `run` or a window's `wait`: polled, and read once it ends."""
        # Files, not pipes: a child `leave` stops waiting for outlives this process, and its next write to a pipe
        # nobody holds would end it before it saved its record. They go once the last of the two closes them.
        out, err = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        return _Child(
            subprocess.Popen(
                self._argv(argv),
                cwd=self.root,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err),
            (out, err))

    def executor_alive(self, run: str, gid: str) -> bool:
        try:
            return runs._running(runs.run_dir(self.root, run), gid)
        except Refusal:
            return False


class _Child:

    def __init__(self, process, files):
        self.process, self.files = process, files

    def poll(self):
        return self.process.poll()

    def output(self):
        self.process.wait()
        said = b""
        for file in self.files:
            file.seek(0)
            said += file.read()
        return said.decode("utf-8", errors="replace")

    def kill(self):
        self.process.kill()
        self.process.wait()


class NoRepair:
    """The repair of a pass that has none, a dry run's: each red pull request is reported and nothing starts."""

    ended = None

    def attend(self, notes, saved, halted):
        pass

    def __call__(self, run_pass, reds):
        for pr in reds:
            run_pass.record(pr, "red", "report", NOT_YET)

    def prepare(self, run_pass, rows):
        for pr in rows:
            run_pass.record(pr, "held", "report", run_pass.why(pr, "held"))

    def reap(self):
        return False

    def busy(self):
        return False

    def cut(self, why=None):
        pass

    def leave(self):
        pass


no_repair = NoRepair()


class _Pass:
    """One pass's bookkeeping: the events it records, the heads it remembers, and whether it wrote anything."""

    def __init__(self, state, tools, dry, halted, saved, sleep=None):
        self.deps, self.tools, self.dry = state["deps"], tools, dry
        self.halted, self.saved = halted or (lambda: False), saved or (lambda: None)
        self.sleep = sleep
        self.deps["pass"] = []
        self.changed = False
        self.red_lines = []
        self.main = None
        self.shown = set()
        self.hold = ()
        self.managed, self.untold = frozenset(), {}

    def record(self, pr, state, action, outcome):
        number = pr["number"] if pr else None
        title = board.one_line(pr["title"], 120) if pr else ""
        self.deps["pass"].append(action)
        if self.dry:
            print(f"#{number} {state} -> {action}  {title}" if pr else f"unread: {outcome}", flush=True)
            return
        event = {
            "pr": number,
            "title": title,
            "oid": pr["headRefOid"] if pr else "",
            "state": state,
            "action": action,
            "outcome": outcome}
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
        # A pass may list several times, each up to LIST_TIMEOUT, and the saved state's age is how a night reads alive.
        if not self.dry:
            self.saved()
        return prs

    def state_of(self, pr):
        if pr["isCrossRepository"]:
            return "foreign"
        # Ahead of the hold, since a held bump of these alone could no more land here than any other.
        only = self.only_managed(pr)
        if only is None:
            return "untold"
        young = datetime.now(timezone.utc) - _opened(pr) < VERSION_AGE
        if only:
            return "young" if young else "managed"
        # Before any check is read: a held pull request is a person's whatever its checks say, so nothing is written.
        if held_by(pr["title"], self.hold):
            return "young" if young else "held"
        rerun = set(self.deps["rerun"])
        # A rerun still going counts, since it may fail just after a merge, with no reading from before it to go by.
        unsettled = any(check["state"] not in GREEN_STATES for check in pr["checks"])
        if self.main is None and not self.red_lines and pr["headRefOid"] in rerun and unsettled:
            self.main = self.tools.main_checks()
            # One `main` showed before a merge and not after it is one the new commit's run has not listed yet.
            self.main = {**dict.fromkeys(self.shown, "pending"), **self.main}
        state = classify_pr(pr, self.main or {}, rerun, set(self.deps["asked"]), bool(self.red_lines))
        # Only what lands the version or runs it on this machine waits for its age: a rebase and a rerun do neither.
        return "young" if young and state in ("green", "red") else state

    def only_managed(self, pr):
        """Whether every file a head changes is the harness's, read once a head; None where the read did not say."""
        known, oid = self.deps.setdefault("managed", {}), pr["headRefOid"]
        if oid not in known and oid not in self.untold:
            try:
                known[oid] = set(self.tools.changed(pr["number"])) <= self.managed
            except Unread as error:
                self.untold[oid] = str(error)
        return known.get(oid)

    def hand(self, prs):
        """Bumps of managed files alone, a cause at a time: one harness issue, named on each as it is closed. Each
        head is tried once a night, since the comment lands before a close that fails. One `payload/` already carries
        is filed and closed by nobody."""
        handed, tried = self.deps.setdefault("handed", {}), self.deps.setdefault("hand_tried", [])
        for cause, rows in causes(prs).items():
            rows = [pr for pr in rows if pr["headRefOid"] not in tried and not self.already_carried(pr)]
            rows = [pr for pr in rows if self.may_write(pr, "managed")]
            if not rows:
                continue
            if cause not in handed:
                try:
                    handed[cause] = file_managed(cause, rows, self.tools)
                except Refusal as error:
                    for pr in rows:
                        self.record(pr, "managed", "report", f"not handed to {HARNESS}: {error}")
                    continue
                self.saved()
            issue = handed[cause]
            for pr in rows:
                if self.halted():
                    self.record(pr, "managed", "wait", ENDED)
                    continue
                tried.append(pr["headRefOid"])
                self.write(
                    pr,
                    "managed",
                    "hand",
                    lambda number, oid: self.tools.hand(number, oid, issue),
                    f"{HANDED}{HARNESS}#{issue}",
                    again=False)

    def already_carried(self, pr):
        """Whether a sync alone brings this bump here, read once a head and recorded. A read that failed says no: the
        harness issue's own text then has it closed as done."""
        known, oid = self.deps.setdefault("carried", {}), pr["headRefOid"]
        if oid not in known:
            try:
                known[oid] = self.tools.carried(pr["number"])
            except Unread as error:
                print(f"#{pr['number']}: payload/ not compared: {error}", flush=True)
                return False
        if known[oid]:
            self.record(pr, "managed", "later", CARRIED)
        return known[oid]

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

    def write(self, pr, state, action, call, done, heads=None, again=True):
        """One write through its helper; a refusal is reported, and a failure waits for a later pass where `again`."""
        code, line = call(pr["number"], pr["headRefOid"])
        if code == 0:
            if heads is not None:
                heads.append(pr["headRefOid"])
            self.changed = True
            self.record(pr, state, action, done)
        elif code == 3:
            self.record(pr, state, "report", f"{action} refused: {line}")
        elif again:
            self.failed(pr, state, action, code, line)
        else:
            self.record(pr, state, "report", f"{action} failed (exit {code}): {line}")
        return code == 0

    def failed(self, pr, state, action, code, line):
        """A write that failed with no refusal: it waits, up to WRITE_PASSES passes a head, and GitHub's hourly limit,
        which is waited out, counts as none of them."""
        waits = code == gh_limit.CODE or self.passes(f"{action} failed", pr) < WRITE_PASSES
        self.record(pr, state, "wait" if waits else "report", f"{action} failed (exit {code}): {line}")

    def rerun(self, pr, state):
        """The one rerun of a red head. A head no rerun can change has had it: the next pass finds it red."""
        code, line = self.tools.rerun(pr["number"], pr["headRefOid"])
        if code == UNFINISHED:
            self.record(pr, state, "wait", line)
            return
        if code == 3:
            self.record(pr, state, "report", f"rerun refused: {line}")
            return
        if code not in (0, NO_RERUN):
            self.failed(pr, state, "rerun", code, line)
            return
        self.deps["rerun"].append(pr["headRefOid"])
        self.changed = True
        done = "reran the failed jobs" if code == 0 else "no run of this head can be rerun"
        self.record(pr, state, "rerun", f"{done}: {line}" if line else done)

    def merges(self, prs):
        """Merge each green pull request, one at a time, with a fresh list and `main` read anew after every merge
        tried."""
        tried = set()
        while not self.dry:
            rows = [pr for pr in prs if pr["number"] not in tried]
            # Every row, not up to the first green one: a red head's reading of `main` is due before the merge.
            pr = next((row for row, state in [(row, self.state_of(row)) for row in rows] if state == "green"), None)
            if pr is None:
                break
            tried.add(pr["number"])
            if self.red_lines:
                self.record(pr, "green", "report", f"main is red ({'; '.join(self.red_lines)}): nothing merges onto it")
            elif self.may_write(pr, "green"):
                merged = self.write(pr, "green", "merge", self.tools.merge, "merged")
                # A merge can move every other pull request, and a refused one says this list is already old.
                prs = self.listed() if len(rows) > 1 else []
                if prs:
                    # `main` too, and after a failed merge as well, since one `gh` called failed may have landed.
                    self.shown.update(self.main or ())
                    self.main = None
                    self.red_lines = list(self.tools.main_red())
                if merged:
                    prs = self.settled(prs, tried)
        return [pr for pr in prs if pr["number"] not in tried]

    def settled(self, prs, tried):
        """The list once GitHub has recomputed what a merge moved: listed again every SETTLE_STEP, up to
        SETTLE_SECONDS, while a head untried is green but for an UNKNOWN mergeability and none is green yet."""
        left = SETTLE_SECONDS
        while left > 0 and self.sleep and not self.halted():
            rows = [pr for pr in prs if pr["number"] not in tried]
            states = [self.state_of(row) for row in rows]
            if "green" in states or not any(self.settling(row, state) for row, state in zip(rows, states)):
                break
            self.sleep(SETTLE_STEP)
            left -= SETTLE_STEP
            prs = self.listed()
        return prs

    @staticmethod
    def settling(pr, state):
        """Pending only on GitHub's mergeability: every check settled green, the merge state still UNKNOWN."""
        checks = [check["state"] for check in pr["checks"]]
        return (state == "pending" and "UNKNOWN" in (pr["mergeable"], pr["mergeStateStatus"])
                and "success" in checks and all(word in GREEN_STATES for word in checks))

    def rest(self, prs, repair):
        reds, held, managed = [], [], []
        for pr in prs:
            state = self.state_of(pr)
            action = action_for(state, pr, set(self.deps["asked"]))
            if self.dry:
                if action == "hand" and self.already_carried(pr):
                    continue
                # A night would merge nothing onto a red main, so a dry run must not print that it would.
                self.record(pr, state, "report" if action == "merge" and self.red_lines else action, "dry run")
            elif action == "repair":
                reds.append(pr)
            elif action == "prepare":
                held.append(pr)
            elif action == "hand":
                managed.append(pr)
            elif action == "rebase":
                if self.may_write(pr, state):
                    self.write(pr, state, action, self.tools.rebase, "asked Dependabot to rebase", self.deps["asked"])
            elif action == "rerun":
                if self.may_write(pr, state):
                    self.rerun(pr, state)
            elif state == "pending" and self.bare(pr):
                self.record(pr, state, "report", f"no check has started on this head in {BARE_PASSES} passes")
            elif state == "stale" and self.unanswered(pr):
                self.record(pr, state, "report", UNANSWERED)
            else:
                self.record(pr, state, action, self.why(pr, state))
        if managed:
            self.hand(managed)
        if reds:
            repair(self, reds)
        if held:
            repair.prepare(self, held)

    def bare(self, pr):
        """Whether a head GitHub has judged has shown no check for too many passes: one whose branch starts none
        would otherwise hold the night, and the machine, to the cutoff."""
        if pr["checks"] or "UNKNOWN" in (pr["mergeable"], pr["mergeStateStatus"]):
            return False
        return self.passes("bare", pr) > BARE_PASSES

    def unanswered(self, pr):
        """Whether a head Dependabot was asked to rebase is still listed too many passes on: one it never rebases,
        such as a pull request whose config entry is gone, would otherwise hold the night to the cutoff."""
        return self.passes("unanswered", pr) > ASKED_PASSES

    def passes(self, key, pr):
        """One more pass seen for this head under `key`, kept in the night's state so a resumed night counts on."""
        seen = self.deps.setdefault(key, {})
        seen[pr["headRefOid"]] = seen.get(pr["headRefOid"], 0) + 1
        return seen[pr["headRefOid"]]

    def why(self, pr, state):
        if state == "foreign":
            return "foreign: the head is in another repository"
        if state == "held":
            return (f"held: {held_by(pr['title'], self.hold)} is on this repository's {HOLD_KEY}, "
                    "so a person lands it")
        if state == "untold":
            return f"the files it changes could not be read: {self.untold.get(pr['headRefOid'])}"
        if state == "red-main":
            return "red on main too: " + ("; ".join(self.red_lines) or ", ".join(failed_checks(pr)))
        if state == "stale":
            return "waiting for the rebase Dependabot was asked for"
        if state == "pending" and failed_checks(pr):
            return "red, and one of its failed checks is not settled on main"
        if state == "pending":
            return "its checks or its mergeability are not settled"
        if state == "green":
            return "green"
        if state == "young":
            return (f"its version may be new: opened {pr['createdAt'][:10]}, taken up once {VERSION_AGE.days} days old; "
                    "a security fix that cannot wait is the owner's to merge")
        if pr["mergeStateStatus"] == "CLEAN":
            return "blocked: no check succeeded"
        return f"blocked: GitHub's merge state is {pr['mergeStateStatus']}"


def one_pass(state: dict, tools, repair, dry: bool, halted=None, saved=None, sleep=None) -> bool:
    """One pass over every open pull request; whether it wrote anything to GitHub.

    Each action is an event in `state["deps"]["events"]`, saved as it is made. A read that fails ends the pass with
    what it had already done: an unread pull request is never green. Without `sleep` no mergeability is waited out.
    """
    run = _Pass(state, tools, dry, halted, saved, sleep)
    try:
        run.hold = tuple(tools.hold())
        run.managed = frozenset(tools.managed())
        run.red_lines = list(tools.main_red())
        run.rest(run.merges(run.listed()), repair)
        run.deps["unread"] = 0
    except Unread as error:
        unread = run.deps.get("unread", 0) + 1
        # GitHub's hourly limit is waited out, however many passes it refuses.
        run.deps["unread"] = min(unread, UNREAD_PASSES - 1) if gh_limit.met() else unread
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
        save_notes(directory, state["deps"])
    repair.attend(state["deps"], saved, lambda: ended() is not None)
    while True:
        why = ended() or repair.ended
        if why:
            break
        changed = one_pass(state, tools, repair, False, lambda: ended() is not None, saved, sleep)
        # Saved every pass, new event or not: the file's age is how a second night tells this one is alive.
        saved()
        why = ended() or repair.ended
        if why:
            break
        # One read that did not arrive is read again; a third in a row is GitHub or `gh` down, not a slow answer.
        unread = state["deps"].get("unread", 0)
        if unread >= UNREAD_PASSES:
            why = "three passes in a row could not be read"
            break
        if not unread and not changed and not repair.busy() \
                and not {"wait", "rebase", "rerun"} & set(state["deps"]["pass"]):
            why = "nothing left to move"
            break
        _wait(repair, sleep, saved)
    # An executor already running is left to finish, and the report waits for its exit; nothing new starts.
    repair.cut(why)
    left = LINGER_SECONDS
    while repair.busy() and left > 0:
        sleep(CHILD_SECONDS)
        left -= CHILD_SECONDS
        repair.reap()
        repair.cut()
        saved()
    repair.leave()
    state["deps"]["ended"] = why
    saved()
    return why


def _wait(repair, sleep, saved):
    """The wait between two passes, cut short by an executor's exit: its pull requests are read at once."""
    left = PASS_SECONDS * gh_limit.pace()
    while left > 0:
        step = min(CHILD_SECONDS, left) if repair.busy() else left
        sleep(step)
        left -= step
        if repair.reap():
            return
        if left > 0:
            saved()


# The repair: one issue a red cause, or a few that one repair takes, and one executor an issue, launched as `/dispatch`
# launches a group of one row; beside an open `/dispatch` run the issue alone, which that run places and launches.

ISSUE_TITLE = "Dependabot red: {cause}"
# Between the causes of one issue's title; `_plain` leaves no `;` in a cause, so the title splits back into them.
JOIN = "; "
# GitHub refuses a title over 256 characters.
TITLE_LIMIT = 250
SEVERITY = "medium"
ROUTE = "Filed by hand rather than by a sweep: no second auditor verified it at filing."
HOW = ("Reproduce the bump, or all of them together where several are named, on a branch of its own, fix what the "
       "failed checks name, and land it; never push to the Dependabot branch.")
TASK = "Repair the red Dependabot bump: {cause}"
GROUP_LETTER = "D"
# A held dependency's bumps, prepared together. The entry comes first, since one open issue an entry is one question.
HELD_TITLE = "Dependabot held: {entry}: {cause}"
# The entry of a hold like `*`, which leaves no plain character to name it by.
EVERY = "every dependency"
HELD_TASK = "Prepare the held Dependabot bumps of {entry} in one pull request"
HELD_HOW = ("Make every bump named on the issue on one branch of its own, with whatever edit its checks need, open one "
            "pull request, get its checks green, and hand it back unmerged with the one question the owner must "
            "answer; never push to a Dependabot branch.")
HELD_WHY = ("This repository's `deps_hold` names this dependency, so its landing is the owner's decision. It rests on "
            "a reading no check makes, of the licence or of the version, which is a resource only the owner has, so no "
            "option of a run lifts it. Nothing waits on the owner before the pull request is open and green. Merge it "
            "only once an entry under `## Owner decisions` here says yes. Say in the question what the new version "
            "changes that a check cannot judge.")
# A bump of managed files alone, filed where it can be made. `gh-issue-harness.sh` comments on the open issue of this
# title, so targets raising one bump share an issue.
MANAGED_TITLE = "Dependabot managed: {cause}"
MANAGED_HOW = ("Make the bump under `payload/`, every copy of the pin there and in this repository's own files together, "
               "and never at the rendered root; a sync brings it to each target. Where `payload/` already carries it, "
               "close this as done.")
HARNESS_URL = re.compile(r"https://github\.com/alexander-shamray/blueprint-harness/issues/([1-9]\d*)"
                         r"(?:#issuecomment-\d+)?")
# `gh-issue-harness.sh`'s exit for a text that names a private target.
PRIVATE_NAME = 5
HANDED = "handed to "
CARRIED = "the harness's payload/ already carries it: a sync brings it here"
REPAIRED = "repaired: "
LIMIT = "usage limit: resumes next night"
UNCONFIRMED = "a repair's merge could not be confirmed in main"
ISSUE_URL = re.compile(r"https://\S+/issues/([1-9]\d*)")
# A cause is a pull request's title, which a package's name reaches, and a check's name is a workflow's: only
# these characters go on into an issue, a row or a prompt, each of which an executor reads.
UNSAFE = re.compile(r"[^\w .@/:+-]|-{2,}")
ACTIVE = ("running", "waiting", "verify")
UNTOLD = "whether /dispatch is open here could not be read"
# A cause left to somebody else: the night neither waits for it nor hands it to a person.
LEAVE = "leave"
GIVEN = "given to /dispatch run {run}: #{issue}"
RUN_OVER = "the /dispatch run open as the night began has ended, and a later night takes it up unless a run does first"
# A live label that holds an issue from any session, whatever its row says.
HELD_LABELS = {"question", board.OWNERS_LABEL, *board.HOLDING_LABELS}
# What `dispatch_board._blocker` says of a row marked `OWNER`.
HUMAN = "waits on a human"


def _plain(text, limit=120):
    return board.one_line(UNSAFE.sub(" ", text), limit)


def causes(red: list[dict]) -> dict[str, list[dict]]:
    """The red pull requests by `cause_of`, in plain characters, in the order the list gave them."""
    found = {}
    for pr in red:
        found.setdefault(_plain(cause_of(pr["title"], pr.get("headRefName") or "")), []).append(pr)
    return found


def place_of(pr: dict) -> tuple | None:
    """What a bump edits and fails: its ecosystem, its directory and its failed checks; None for a branch that names
    no ecosystem or a group's title that counts its directories and names none."""
    parts = (pr.get("headRefName") or "").split("/")
    if len(parts) < 3 or parts[0] != "dependabot" or UNNAMED_DIRECTORIES.search(pr["title"]):
        return None
    directory = DIRECTORY.search(PREFIX.sub("", pr["title"].strip()))
    return parts[1], directory.group().split()[-1] if directory else "/", tuple(failed_checks(pr))


def bundles(found: dict[str, list[dict]]) -> list[dict[str, list[dict]]]:
    """New causes as the issues they are filed under: those that fail the same checks in the same directories of one
    ecosystem share one, as far as a title holds their names, since their repairs would edit the same files."""
    shared, out = {}, []
    for cause, prs in found.items():
        key = frozenset(place_of(pr) for pr in prs)
        mates = None if None in key else shared.get(key)
        if mates and len(ISSUE_TITLE.format(cause=JOIN.join((*mates, cause)))) <= TITLE_LIMIT:
            mates[cause] = prs
        else:
            shared[key] = {cause: prs}
            out.append(shared[key])
    return out


def cause_state(cause: str, issues: list[dict], owned) -> tuple[str, int | None]:
    """`new`, or `open`, `closed` or `declined` with the newest issue whose title names the cause whole; open outranks
    the others, and `declined` is one closed with nothing landed. Only the owner's issues, `owned`, count, since a title
    is anyone's to type."""
    prefix = ISSUE_TITLE.format(cause="")
    found = [i for i in issues if isinstance(i, dict) and board._number(i.get("number")) and i["number"] in owned
             and str(i.get("title")).startswith(prefix) and cause in i["title"][len(prefix):].split(JOIN)]
    # Anything but a closed issue holds the cause: a state nobody named must not read as never tried.
    for word, numbers in (
        ("open", [i["number"] for i in found if i.get("state") != "CLOSED"]),
        ("closed", [i["number"] for i in found])
    ):
        if numbers:
            newest = max(numbers)
            # gh-issue-list.sh gives a reason only where the close was not a completion.
            declined = any(i["number"] == newest and i.get("stateReason") for i in found)
            return "declined" if word == "closed" and declined else word, newest
    return "new", None


def issue_text(cause: str, prs: list[dict]) -> str:
    """What `gh-issue-hand.sh` reads: the title, a blank line, the severity the label says, each pull request, the
    task, and the route last."""
    rows = [f"- #{pr['number']} at {pr['headRefOid']}: {', '.join(_plain(name) for name in failed_checks(pr))}"
            for pr in prs]
    return "\n".join([
        ISSUE_TITLE.format(cause=cause),
        "",
        f"Severity: {SEVERITY}.",
        "",
        "Still red after one rerun of the failed jobs, and not every one of them failed on `main`, where "
        "some never run:",
        "",
        *rows,
        "",
        HOW,
        "",
        "Found by the `/deps` night, which read each pull request's check rollup.",
        "",
        ROUTE,
        ""])


def held_text(entry: str, prs: list[dict]) -> str:
    """The same for a hold entry's bumps. A title too long for every cause names the ones it holds; the body has all."""
    names = list(causes(prs))
    while len(names) > 1 and len(HELD_TITLE.format(entry=entry, cause=JOIN.join(names))) > TITLE_LIMIT:
        names.pop()
    rows = [f"- #{pr['number']} at {pr['headRefOid']}: {_plain(pr['title'])}" for pr in prs]
    return "\n".join([
        HELD_TITLE.format(entry=entry, cause=JOIN.join(names)),
        "",
        f"Severity: {SEVERITY}.",
        "",
        "Open Dependabot pull requests that belong together:",
        "",
        *rows,
        "",
        HELD_HOW,
        "",
        HELD_WHY,
        "",
        "Found by the `/deps` night, which reads each pull request's title.",
        "",
        ROUTE,
        ""])


def held_issue(entry: str, prs: list[dict], issues: list[dict], owned, covered) -> tuple[int | None, dict[str, int]]:
    """The entry's newest open issue, or None, and by cause the newest closed one that named it, where no open one
    does: a closed issue answers for the versions it named and no other. Only the owner's issues count. `covered` is
    `Ledger.covered`, since a long title leaves out causes the issue's body has."""
    prefix = HELD_TITLE.format(entry=entry, cause="")
    found = [i for i in issues if isinstance(i, dict) and board._number(i.get("number")) and i["number"] in owned
             and str(i.get("title")).startswith(prefix)]
    still, named = [], {}
    # The closed first and by number, so an open issue's word on a cause, or a newer one's, is the last.
    for item in sorted(found, key=lambda i: (i.get("state") != "CLOSED", i["number"])):
        closed = item.get("state") == "CLOSED"
        if not closed:
            still.append(item["number"])
        names = {*item["title"][len(prefix):].split(JOIN), *covered.get(item["number"], ())}
        named.update(dict.fromkeys(names, item["number"] if closed else None))
    return max(still, default=None), {cause: named[cause] for cause in causes(prs) if named.get(cause)}


def managed_text(cause: str, sources: list[str]) -> str:
    """What `gh-issue-harness.sh` reads for a bump of managed files: the pull requests that raised it, then the task."""
    return "\n".join([
        MANAGED_TITLE.format(cause=cause),
        "",
        f"Severity: {SEVERITY}.",
        "",
        "Every file this Dependabot bump changes is managed here, so it cannot land in the target that "
        "raised it:",
        "",
        *(f"- {source}" for source in sources),
        "",
        MANAGED_HOW,
        "",
        "Found by the `/deps` night, which compared the pull request's files with the target's "
        "manifest and closed it.",
        "",
        ROUTE,
        ""])


def file_managed(cause: str, prs: list[dict], tools) -> int:
    """File a bump of managed files in the harness, or comment on its open issue there, and return the number. The
    harness is public, so a private target's pull requests go unnamed."""
    code, line = tools.file_in_harness(managed_text(cause, [f"{tools.repo()}#{pr['number']}" for pr in prs]))
    if code == PRIVATE_NAME:
        code, line = tools.file_in_harness(managed_text(cause, ["a private target's pull request"]))
    if code:
        raise Refusal(f"gh-issue-harness.sh exited {code}: {line}")
    url = HARNESS_URL.fullmatch(line)
    if not url:
        raise Refusal("gh-issue-harness.sh printed no issue URL")
    return int(url.group(1))


def file_cause(text: str, tools) -> int:
    """File an issue's text and return its number. The helper places no row under the marker: the night does,
    or the `/dispatch` run it gives the issue to."""
    code, out, err = tools.call("gh-issue-hand.sh", "bug", SEVERITY, "code", stdin=text, env={board.DISPATCHED: "1"})
    if code:
        raise Refusal(f"gh-issue-hand.sh exited {code}: {_last_line(err or out)}")
    url = ISSUE_URL.fullmatch(_last_line(out))
    if not url:
        raise Refusal("gh-issue-hand.sh printed no issue URL")
    return int(url.group(1))


def _task(cause, entry=None):
    if entry:
        return HELD_TASK.format(entry=entry)
    return TASK.format(cause=_plain(cause.replace(JOIN, " and "), TITLE_LIMIT))


def place_cells(cause: str, entry=None) -> dict:
    """The row `tasks place` reads from `place-<n>.json`: ready, Opus, and waiting on nobody."""
    return {
        "task": _task(cause, entry),
        "labels": f"bug, {SEVERITY}, code",
        "depends": "none",
        "model": "Opus",
        "conflicts": "none"}


def fresh_group(list_text: str, taken=()) -> tuple[str, str]:
    """The earliest wave, where a row with no dependency sits, and a group no row and no record of the run uses."""
    tasks = board.parse_tasks(list_text)
    held = {row.group for row in board._rows(tasks) if row.group} | set(taken)
    number = 1
    while f"{GROUP_LETTER}{number}" in held:
        number += 1
    return str(min((row.wave for row in tasks.remaining), default=1)), f"{GROUP_LETTER}{number}"


def repair_branch(cause: str, issue: int) -> str:
    # `git-` in a branch name is one a worktree session's push can be refused for.
    slug = re.sub(r"[^a-z0-9]+", "-", cause.lower()).replace("git-", "git").strip("-")[:40].strip("-")
    return f"fix/deps-{slug}-{issue}"


class Ledger:
    """What every run in this checkout recorded of the causes' issues, by issue number.

    `given` are those a night filed for a `/dispatch` run, `tried` those any run moved or any night began to repair,
    `rebased` the pull requests already asked to rebase onto a fix, and `asked` and `failed` how a night's preparation
    of a held entry, or a repair, ended, and `covered` every cause a night filed a held entry's issue for."""

    def __init__(self, root):
        self.given, self.tried, self.rebased = set(), set(), {}
        self.asked, self.failed, self.covered = set(), set(), {}
        base = Path(root) / "artifacts" / "dispatch"
        for path in base.iterdir() if base.is_dir() else []:
            if not path.is_dir() or not runs.RUN_NAME.fullmatch(path.name):
                continue
            try:
                state = runs.load_state(path)
            except Refusal:
                continue
            for entry in (state.get("groups") or {}).values():
                if isinstance(entry, dict):
                    self.tried |= set(runs._entry_issues(entry))
                    # A /dispatch run's hand-back is the question, whatever a night's own record of the issue says.
                    if state.get("kind") != "deps" and "handed-back" in (entry.get("status"), entry.get("closed_from")):
                        self.asked |= set(runs._entry_issues(entry))
            for record in ((state.get("deps") or {}).get("repairs") or {}).values():
                self._read(record)

    def _read(self, record):
        issue, state = record.get("issue"), record.get("state")
        self.covered.setdefault(issue, set()).update(record.get("causes") or [])
        # A record can replace, in one night, that of an issue closed since: what it answered for is kept here alone.
        for cause, number in (record.get("closed") or {}).items():
            self.covered.setdefault(number, set()).add(cause)
        if state in ("asked", "failed"):
            (self.asked if state == "asked" else self.failed).add(issue)
        if state == "repaired":
            self.rebased.setdefault(issue, set()).update(record.get("rebased") or [])
        else:
            (self.given if state == "given" else self.tried).add(issue)


class _Orphan:
    """An executor an earlier night started and this one found running: watched by its pid, read when it ends."""

    def __init__(self, tools, run, gid):
        self.tools, self.run, self.gid, self.gone = tools, run, gid, 0

    def poll(self):
        # Gone at two readings: its `run` writes the session's record a moment after the executor ends.
        self.gone = 0 if self.tools.executor_alive(self.run, self.gid) else self.gone + 1
        return 0 if self.gone > 1 else None

    def output(self):
        return ""

    def kill(self):
        pass


class Repairs:
    """The red half of a night: which causes get a repair, each one's launch, and what each exit leaves.

    Every line a command prints is data, matched by its leading words only. A record a cause, in the night's own
    notes, is what keeps a cause from a second launch and what the report reads.
    """

    def __init__(self, root, run, tools, tasks, pairs, closed=None, resume=(), beside=None, opened=None):
        """`closed` is why this night repairs nothing, `opened` the `/dispatch` run open as it began, and `beside`
        reads which one is open now."""
        self.root, self.run, self.tools, self.tasks = root, run, tools, str(tasks)
        self.pairs, self.closed, self.earlier, self.beside = pairs, closed, list(resume), beside
        # Beside `/dispatch` nothing is resumed, so nothing is known of what an earlier attempt left running, and
        # such a night launches nothing even once that run has ended.
        self.unresumed = closed or (f"/dispatch run {opened} is open" if opened else None)
        self.children, self.ended = [], None
        self.notes, self.saved, self.halted = {"repairs": {}}, (lambda: None), (lambda: False)

    @property
    def records(self):
        return self.notes["repairs"]

    def attend(self, notes, saved, halted):
        """Take the night's notes and its two questions, then end what earlier nights left open."""
        self.notes, self.saved, self.halted = notes, saved, halted
        notes.setdefault("repairs", {})
        named = set()
        for run in self.earlier:
            named |= self.resume(run)
        self.earlier = []
        # A record no line above names runs nowhere: its group ended, or never began, as an earlier attempt died.
        for cause, record in self.records.items():
            if self.unresumed:
                if record.get("state") in (*ACTIVE, "limit", "filed"):
                    record.update(state="limit", why=f"not resumed: {self.unresumed}")
            elif cause not in named and record.get("state") in (*ACTIVE, "limit", "filed"):
                record.update(state="failed", why="an earlier attempt at the night ended before its repair did")
        saved()

    def busy(self):
        return bool(self.children)

    def _board(self, *args):
        return self.tools.call("dispatch_board.py", *args)

    def _tasks(self, action, record):
        return self._board("tasks", action, "--tasks", self.tasks, "--run", record["run"], record["group"])

    def _note(self, record, name, code, out, err):
        if code:
            record.setdefault("notes", []).append(f"{name} refused: {_last_line(err or out)}")
        return code

    def __call__(self, run_pass, reds):
        issues, owned, fresh, filed = None, frozenset(), {}, {}
        for cause, prs in causes(reds).items():
            record = self._record(cause)
            if record and record.get("state") != "given":
                self._known(run_pass, record, prs)
                continue
            if issues is None and not self.closed:
                try:
                    issues, owned = self.tools.issues(), self.tools.owned()
                except Unread as error:
                    issues = error
            if record and (self.closed or isinstance(issues, Unread)):
                self._tell(run_pass, prs, LEAVE, GIVEN.format(run=record["to"], issue=record["issue"]))
            elif self.closed:
                self._tell(run_pass, prs, "report", f"not repaired: {self.closed}")
            elif isinstance(issues, Unread):
                self._tell(run_pass, prs, "report", f"not repaired: the issues could not be read: {issues}")
            else:
                word, number = cause_state(cause, issues, owned)
                # GitHub's list can lag a filing, and a cause this night filed must not be filed again.
                if number is None and record:
                    word, number = "open", record["issue"]
                if number is None:
                    fresh[cause] = prs
                else:
                    filed.setdefault((word, number), {})[cause] = prs
        ledger = Ledger(self.root) if filed else None
        for (word, number), found in filed.items():
            self._filed(run_pass, word, number, found, issues, ledger)
        for found in bundles(fresh):
            self._new(run_pass, found)

    def _record(self, cause):
        return next((record for name, record in self.records.items() if cause in name.split(JOIN)), None)

    @staticmethod
    def _tell(run_pass, prs, action, outcome, state="red"):
        for pr in prs:
            run_pass.record(pr, state, action, outcome)

    def _known(self, run_pass, record, prs):
        state, issue = record.get("state"), record.get("issue")
        record["prs"] = sorted({*record.get("prs", []), *(pr["number"] for pr in prs)})
        why = record.get("why") or ""
        # A pass that finds `limit` finds a repair this night did not resume, and never will.
        told = {
            "limit": (LEAVE, why),
            runs.YIELDED: (LEAVE, why),
            "failed": ("report", f"repair failed (#{issue}): {why}")}
        for pr in prs:
            if state in ACTIVE:
                run_pass.record(pr, "red", "wait", f"repair running: #{issue}")
            elif state != "repaired":
                run_pass.record(pr, "red", *told.get(state, ("report", why)))
            elif pr["headRefOid"] in self.notes["asked"] and run_pass.unanswered(pr):
                run_pass.record(pr, "red", "report", f"{UNANSWERED} since #{issue} repaired its cause")
            elif pr["headRefOid"] in self.notes["asked"]:
                run_pass.record(pr, "red", "wait", f"{REPAIRED}waiting for the rebase Dependabot was asked for")
            elif pr["number"] in record.setdefault("rebased", []):
                # Red again on the head its one rebase gave: asking again would cycle to the cutoff.
                run_pass.record(pr, "red", "report", f"repaired once by #{issue} and still red")
            elif run_pass.may_write(pr, "red"):
                # Dependabot closes its own pull request once its rebase finds the bump already on main.
                before = len(self.notes["asked"])
                run_pass.write(
                    pr,
                    "red",
                    "rebase",
                    self.tools.rebase,
                    f"{REPAIRED}asked Dependabot to rebase onto the fix of #{issue}",
                    self.notes["asked"])
                if len(self.notes["asked"]) > before:
                    record["rebased"].append(pr["number"])

    def prepare(self, run_pass, rows):
        """Held pull requests, an entry of the hold at a time: one issue, one executor and one question each."""
        groups = {}
        # Asked every pass: what an entry's record says is no answer for one a person has pushed to since.
        for pr in [pr for pr in rows if run_pass.may_write(pr, "held")]:
            groups.setdefault(_plain(held_by(pr["title"], run_pass.hold)) or EVERY, []).append(pr)
        for entry, prs in groups.items():
            self._prepare(run_pass, entry, prs)

    def _prepare(self, run_pass, entry, prs):
        """One entry's pull requests: told who has them, or their preparation started where nothing holds it yet."""
        def tell(action, why):
            self._tell(run_pass, prs, action, f"held by {HOLD_KEY}: {why}", "held")

        def unanswered(closed):
            """The pull requests no closed issue answers for, once the others are told which one does."""
            left = []
            for cause, rows in causes(prs).items():
                if cause in closed:
                    self._tell(
                        run_pass,
                        rows,
                        "report",
                        f"held by {HOLD_KEY}: #{closed[cause]} is closed and this "
                        "pull request still open: a person lands or closes it",
                        "held")
                else:
                    left += rows
            return left
        name = f"held {entry}"
        record, row = self.records.get(name), None
        if record and record.get("state") != "given":
            prs = unanswered(record.get("closed") or {})
            return tell(*self._preparing(record))
        if self.closed:
            return tell("report", f"not prepared: {self.closed}")
        ledger, filed = Ledger(self.root), []
        try:
            issues = self.tools.issues()
            number, closed = held_issue(entry, prs, issues, self.tools.owned(), ledger.covered)
        except Unread as error:
            return tell("report", f"not prepared: the issues could not be read: {error}")
        prs = unanswered(closed)
        if not prs:
            return None
        if record and record["issue"] not in closed.values():
            # Given earlier this night, and GitHub's list can lag the filing.
            return tell(LEAVE, GIVEN.format(run=record["to"], issue=record["issue"]))
        opened = self._opened()
        if self.closed:
            return tell("report", f"not prepared: {self.closed}")
        if number:
            standing, detail = self._standing(number, issues, ledger)
            # A run it was given to hands it back to the owner; a night's own preparation may have failed instead.
            if standing == "tried" and number not in ledger.asked and (
                    number in ledger.failed or number not in ledger.given):
                return tell("report", f"its preparation was tried and did not end in a question: #{number}")
            if standing in ("tried", "owner"):
                return tell(LEAVE, f"#{number} holds its preparation and its question to the owner")
            if standing in ("working", "unread") or standing == "listed" and not opened:
                return tell(*detail)
            row = detail if standing == "untaken" else None
        if run_pass.red_lines and not opened:
            return tell(LEAVE, f"prepared once main is green: {'; '.join(run_pass.red_lines)}")
        # From here on only the ones wholly Dependabot's: `_may_launch` has told the rest.
        prs = self._may_launch(run_pass, {entry: prs}, opened, "held").get(entry)
        if not prs:
            return None
        if not number:
            try:
                number, filed = file_cause(held_text(entry, prs), self.tools), list(causes(prs))
            except Refusal as error:
                return tell("report", f"not prepared: {error}")
        record = {
            "issue": number,
            "run": self.run,
            "prs": sorted(pr["number"] for pr in prs),
            "state": "filed",
            "why": "",
            "notes": [],
            "held": entry,
            "closed": closed,
            "causes": filed}
        return tell(*self._begin(name, record, opened, row))

    @staticmethod
    def _preparing(record):
        state, issue, why = record.get("state"), record.get("issue"), record.get("why") or ""
        if state in ACTIVE:
            return "wait", f"being prepared: #{issue}"
        if state == "asked":
            return LEAVE, f"prepared, and #{issue} asks the owner"
        if state == "repaired":
            return LEAVE, f"landed by #{issue}"
        return LEAVE if state in ("limit", runs.YIELDED) else "report", f"#{issue}: {why}"

    def _filed(self, run_pass, word, number, found, issues, ledger):
        """Causes an issue already names: fixed, so each pull request is asked once to rebase; another's to repair;
        or untaken, so given to the `/dispatch` run open now and otherwise repaired here."""
        prs = [pr for rows in found.values() for pr in rows]
        name, record = next(
            ((name, record) for name, record in self.records.items() if record.get("issue") == number),
            (None, None))
        if record is not None and record.get("state") != "given":
            return self._known(run_pass, record, prs)
        if record is None:
            # Every cause the title names, red yet or not: the one repair is for them all, and closes the issue on all.
            name = next(item["title"] for item in issues if item.get("number") == number)
            name = name.removeprefix(ISSUE_TITLE.format(cause=""))
            record = {"issue": number, "run": self.run, "prs": [], "state": "given", "why": "", "notes": []}
        if word == "declined":
            why = f"#{number} was closed with nothing landed"
            if name in self.records:
                record.update(state="failed", why=why)
            return self._tell(run_pass, prs, "report", f"not repaired: {why}")
        if word == "closed":
            asked = ledger.rebased.get(number, set())
            if all(pr["number"] in asked for pr in prs):
                return self._tell(run_pass, prs, "report", f"repaired once by #{number} and still red")
            record.update(state="repaired", rebased=sorted(asked))
            self.records[name] = record
            return self._known(run_pass, record, prs)
        standing, detail = self._standing(number, issues, ledger)
        if standing not in ("untaken", "listed"):
            return self._tell(run_pass, prs, *detail)
        opened = self._opened()
        if self.closed:
            return self._tell(run_pass, prs, "report", f"not repaired: {self.closed}")
        if opened:
            record["prs"] = sorted({*record["prs"], *(pr["number"] for pr in prs)})
            self._give(name, record, opened)
            return self._tell(run_pass, prs, LEAVE, GIVEN.format(run=opened, issue=number))
        if standing == "listed":
            return self._tell(run_pass, prs, *detail)
        owned = self._may_launch(run_pass, found)
        if owned:
            prs = [pr for rows in owned.values() for pr in rows]
            record.update(state="filed", prs=sorted(pr["number"] for pr in prs))
            self._tell(run_pass, prs, *self._begin(name, record, row=detail))

    def _standing(self, number, issues, ledger):
        """Who has an open issue, and what its pull requests are told: `working`, `tried`, `owner` or `unread`, all
        told already; `listed`, in a row only `/dispatch` may take; or `untaken`, with its row or None."""
        try:
            tasks = board.parse_tasks(board._read(self.tasks))
        except (OSError, ValueError, Refusal) as error:
            if number in ledger.given:
                return "unread", ("report", f"not repaired: the task list could not be read: {error}")
            tasks = board.Tasks()
        row = next((row for row in board._rows(tasks) if row.key == f"#{number}"), None)
        if row in tasks.in_progress:
            return "working", (LEAVE, f"#{number} is in progress on the task list")
        # Only an issue a night gave away, and nobody took up since, is one no repair was tried on.
        if number not in ledger.given or number in ledger.tried:
            return "tried", ("report", f"repair already attempted: #{number}")
        listed = [item for item in issues if isinstance(item, dict) and board._number(item.get("number"))]
        live = board.OpenIssues(
            (item["number"] for item in listed if item.get("state") == "OPEN"),
            known=(item["number"] for item in listed),
            labels={item["number"]: board._label_names(item) for item in listed})
        owner = "owner", ("report", f"not repaired: #{number} waits on the owner")
        if live.labels.get(number, frozenset()) & HELD_LABELS:
            return owner
        if row is None:
            return "untaken", None
        why = board._blocker(row, live, runs.now().date()) if row.section == "Remaining" else HUMAN
        if why == HUMAN:
            return owner
        if why == board.UNPLACED:
            why = None
        if why is None and sum(other.group == row.group for other in tasks.remaining) > 1:
            why = f"group {row.group} holds it with other work"
        if why:
            return "listed", (LEAVE, f"#{number} is left to the next /dispatch run: {why}")
        return "untaken", row

    def _opened(self):
        """The `/dispatch` run open now, or None. Asked again at each cause: a run opened since the night began is the
        list's writer now. A read that cannot tell closes the night's repairs."""
        try:
            return self.beside() if self.beside else None
        except Refusal:
            self.closed = UNTOLD
            return None

    def _give(self, name, record, opened):
        """Leave an issue to the open run, which places every open issue with no row: the night writes no row."""
        record.update(state="given", to=opened)
        self.records[name] = record
        self.saved()

    def _may_launch(self, run_pass, found, opened=None, state="red"):
        """The causes, each with its pull requests wholly Dependabot's, that may be filed or launched now; empty, with
        why told, when none may. A run open takes a cause whatever this night's own slots hold."""
        prs = [pr for rows in found.values() for pr in rows]
        told = None
        if self.halted():
            told = "wait", ENDED
        elif not opened and self.unresumed:
            told = LEAVE, f"not repaired: {RUN_OVER}"
        elif not opened and len(self.children) >= self.pairs:
            told = "wait", "waiting for a free executor"
        if told:
            self._tell(run_pass, prs, *told, state)
            return {}
        # Asked last, as it is the slow read; one it refuses has its own event, and is no part of the cause.
        owned = {cause: [pr for pr in rows if run_pass.may_write(pr, state)] for cause, rows in found.items()}
        return {cause: rows for cause, rows in owned.items() if rows}

    def _new(self, run_pass, found):
        """Causes no issue names: filed, then launched, or given to the `/dispatch` run open now."""
        opened = self._opened()
        if self.closed:
            return self._tell(
                run_pass,
                [pr for rows in found.values() for pr in rows],
                "report",
                f"not repaired: {self.closed}")
        owned = self._may_launch(run_pass, found, opened)
        if owned:
            prs = [pr for rows in owned.values() for pr in rows]
            self._tell(run_pass, prs, *self.start(JOIN.join(owned), prs, opened))

    def start(self, cause, prs, opened=None):
        """File the cause's issue and launch its executor, or leave it to the open run; what its pull requests are
        told."""
        try:
            issue = file_cause(issue_text(cause, prs), self.tools)
        except Refusal as error:
            return "report", f"not repaired: {error}"
        record = {
            "issue": issue,
            "run": self.run,
            "prs": [pr["number"] for pr in prs],
            "state": "filed",
            "why": "",
            "notes": []}
        return self._begin(cause, record, opened)

    def _begin(self, cause, record, opened=None, row=None):
        """Launch a filed cause, or leave it to the open run: asked once more, since the ownership reads and the
        filing before this can take minutes, and a run opened in them is the list's writer."""
        issue = record["issue"]
        opened = opened or self._opened()
        if opened:
            self._give(cause, record, opened)
            return LEAVE, GIVEN.format(run=opened, issue=issue)
        self.records[cause] = record
        self.saved()
        why = self.closed or self._launch(cause, record, row)
        if why:
            record.update(state="failed", why=f"not started: {why}")
            self.saved()
            return "report", f"{'preparation' if record.get('held') else 'repair'} not started (#{issue}): {why}"
        return "wait", f"{'preparation' if record.get('held') else 'repair'} started: #{issue}"

    def _taken(self):
        try:
            groups = runs.load_state(runs.run_dir(self.root, self.run)).get("groups", {})
        except Refusal:
            groups = {}
        return {*groups, *(record.get("group") for record in self.records.values())}

    def _launch(self, cause, record, row=None):
        """Place, fork, move and launch, then start `run`; the line that refused, or None once an executor runs. A
        `row` a `/dispatch` run placed and left is moved as it stands."""
        directory, issue, entry = runs.run_dir(self.root, self.run), record["issue"], record.get("held")
        try:
            wave, gid = (None, row.group) if row else fresh_group(board._read(self.tasks), self._taken())
            if not row:
                board._write(directory / f"place-{issue}.json", json.dumps(place_cells(cause, entry)) + "\n")
            board._write(directory / f"{gid}.task.txt", f"{_task(cause, entry)}. {HELD_HOW if entry else HOW}\n")
        except (OSError, Refusal) as error:
            return str(error)
        branch, worktree = repair_branch(cause, issue), f".claude/worktrees/deps-{issue}"
        record.update(group=gid, branch=branch, worktree=worktree)
        where = ("--branch", branch, "--worktree", worktree)
        steps = (
            (
                "tasks place",
                (
                    "dispatch_board.py",
                    "tasks",
                    "place",
                    "--tasks",
                    self.tasks,
                    "--run",
                    self.run,
                    wave,
                    gid,
                    str(issue))),
            ("git-worktree-fork.sh", ("git-worktree-fork.sh", worktree, branch)),
            (
                "tasks move",
                ("dispatch_board.py", "tasks", "move", "--tasks", self.tasks, "--run", self.run, gid, *where)),
            ("launch", ("dispatch_board.py", "launch", self.run, gid, "--tasks", self.tasks, *where)))
        for name, argv in steps[1:] if row else steps:
            code, out, err = self.tools.call(*argv)
            if code:
                if name == "launch":
                    self._note(record, "tasks back", *self._tasks("back", record))
                return f"{name} refused: {_last_line(err or out)}"
        self._run(cause, record)
        return None

    def _run(self, cause, record):
        child = self.tools.spawn("dispatch_board.py", "run", record["run"], record["group"])
        self.children.append((child, "run", cause))
        record.update(state="running", why="")
        self.saved()

    def reap(self) -> bool:
        """Act on each child that has ended; whether any had, which is what wakes the night for a pass."""
        self._verify_pending()
        done = [item for item in self.children if item[0].poll() is not None]
        for child, kind, cause in done:
            self.children.remove((child, kind, cause))
            record = self.records[cause]
            if kind == "wait":
                self._waited(cause, record, child.output())
            else:
                self.exit(cause, record, child.poll(), child.output())
            self.saved()
        return bool(done)

    def cut(self, why=None):
        """At the night's end, for the reason `why`, nothing new starts, a window's wait is ended, its repair left for
        the next night, and a merge that could not be verified is asked about once more."""
        self.ended = self.ended or why
        for item in [item for item in self.children if item[1] == "wait"]:
            self.children.remove(item)
            item[0].kill()
            self.records[item[2]].update(state="limit", why=LIMIT)
        self._verify_pending()
        self.saved()

    def leave(self):
        """Stop waiting for what still runs: it is not ended, and the next night reads its result."""
        for _, _, cause in self.children:
            self.records[cause].update(state="limit", why="its executor outlasted the night: the next one reads it")
        self.children = []
        self.saved()

    def _verify_pending(self):
        for cause, record in list(self.records.items()):
            if record.get("state") == "verify":
                self.verify(cause, record)

    def exit(self, cause, record, code, output) -> str:
        """Read an executor's result and act on its decision: `repaired`, `failed`, `again`, `waiting` or `ended`."""
        args = ["result", record["run"], record["group"]]
        if code == 2:
            refused = next((line for line in output.splitlines() if line.startswith("refused:")), "")
            args += ["--refused", board.one_line(refused) or "refused: run exited 2 and printed no line"]
        status, out, err = self._board(*args)
        first = next(iter(out.splitlines()), "")
        words = first.split()
        if status or len(words) < 2 or words[0] != f"{record['group']}:":
            return self.fail(cause, record, f"its result could not be read: {_last_line(err or out)}")
        decision, reason = words[1], board.one_line(first.partition(" - ")[2] or first)
        if decision == "merged-claimed":
            return self.verify(cause, record)
        if decision == "handed-back" and record.get("held"):
            return self.asked(record, reason)
        if decision in runs.HANDED:
            return self.fail(cause, record, reason)
        if decision == runs.YIELDED:
            return self.gave_way(record, reason)
        if decision == "relaunch":
            return self._again(cause, record)
        if decision == "window":
            self.children.append((
                self.tools.spawn("dispatch_board.py", "wait", record["run"], record["group"]),
                "wait",
                cause))
            record.update(state="waiting", why="")
            return "waiting"
        if decision in ("week", "account"):
            return self._limit(record, decision)
        return self.fail(cause, record, f"its result named no decision the night knows: {reason}")

    def _again(self, cause, record):
        if self.halted() or self.ended:
            record.update(state="limit", why="cut short by the night's end: resumes next night")
            return "waiting"
        self._run(cause, record)
        return "again"

    def _limit(self, record, decision):
        record.update(state="limit", why=LIMIT)
        self.ended = f"the usage limit ({decision})"
        return "ended"

    def _waited(self, cause, record, output):
        if any(line.startswith("stop file: yes") for line in output.splitlines()):
            self._note(record, "tasks back", *self._tasks("back", record))
            record.update(state="failed", why="the stop file ended its wait for the usage window")
        else:
            self._again(cause, record)

    def verify(self, cause, record) -> str:
        code, out, err = self._board("verify", record["run"], record["group"])
        line = _last_line(out or err)
        if code == 3:
            return self.fail(cause, record, line)
        words = line.split()
        if code or len(words) != 2 or words[0] != "verified" or not OID.fullmatch(words[1]):
            record.update(state="verify", why=f"its merge is claimed and was not verified: {line}")
            return "waiting"
        return self.finish(cause, record, words[1])

    def finish(self, cause, record, oid) -> str:
        """A verified merge: main pulled and holding it, the row ended, the worktree and its branch gone."""
        for argv in (("git", "pull", "--ff-only"), ("git", "merge-base", "--is-ancestor", oid, "main")):
            code, out, err = self.tools.call(*argv)
            if code:
                record.update(
                    state="unconfirmed",
                    why=f"merged as {oid} and not confirmed in main: {' '.join(argv)} exited {code}: "
                        f"{_last_line(err or out)}")
                self.closed = self.closed or UNCONFIRMED
                return "failed"
        record.update(state="repaired", why="")
        self._note(record, "tasks done", *self._tasks("done", record))
        worktree, branch = record.get("worktree"), record.get("branch")
        if not worktree or not branch:
            record.setdefault("notes", []).append("its worktree and branch are not on record, and were left")
        elif not self._note(
            record,
            "git-worktree-remove.sh",
            *self.tools.call("git-worktree-remove.sh", worktree, branch)
        ):
            self._note(record, "git-branch-drop.sh", *self.tools.call("git-branch-drop.sh", branch))
        return "repaired"

    def gave_way(self, record, reason) -> str:
        """Send back a repair that yielded its seat, its row ready and its issue told nothing, since nothing failed. A
        `/dispatch` run goes on with it: this night reads no other group's claims, so it cannot say when they clear."""
        self._note(record, "tasks back", *self._tasks("back", record))
        record.update(
            state=runs.YIELDED,
            why=f"the repair of #{record.get('issue')} gave its seat up, and the next "
                f"/dispatch run goes on with it: {reason}")
        return "waiting"

    def asked(self, record, reason) -> str:
        """End a held entry's preparation: its row goes back marked as the owner's, which is what asks them, and its
        issue, still open, says what the executor left."""
        sent = not self._note(record, "tasks back", *self._tasks("back", record))
        record.update(state="asked", why=reason)
        if sent and record.get("issue"):
            self._comment(
                record,
                f"The `/deps` night's preparation of these bumps ended, and the rest is the "
                f"owner's: {reason}\n")
        return "failed"

    def _comment(self, record, text):
        path = runs.run_dir(self.root, record["run"]) / f"deps-{record['issue']}-failure.txt"
        try:
            board._write(path, text)
        except Refusal as error:
            record.setdefault("notes", []).append(f"the comment was not written: {error}")
            return
        self._note(
            record,
            "issue_decisions.py comment",
            *self.tools.call(
                "issue_decisions.py",
                "comment",
                str(record["issue"]),
                "--comment-file",
                str(path),
                "--run",
                record["run"]))

    def fail(self, cause, record, reason) -> str:
        """Send the group back and say why on its issue, which stays open and so holds the cause from a retry."""
        sent = not self._note(record, "tasks back", *self._tasks("back", record))
        record.update(state="failed", why=reason)
        # Only with the row sent back: a `back` refused tonight is tried by every later night, and would comment again.
        if sent and record.get("issue"):
            self._comment(
                record,
                f"The `/deps` night's repair of this cause ended without a merge: {reason}\n\n"
                "A later night does not try the cause again while this issue is open.\n")
        return "failed"

    def _adopt(self, run, gid, saved, groups):
        """The record of an earlier night's group, the night's own, that run's, or one made from its state."""
        for cause, record in self.records.items():
            if record.get("run") == run and record.get("group") == gid:
                return cause, record
        for cause, record in saved.items():
            if isinstance(record, dict) and record.get("group") == gid and record.get("run", run) == run:
                record = {**record, "run": run}
                break
        else:
            entry = groups.get(gid) if isinstance(groups.get(gid), dict) else {}
            issues = [n for n in entry.get("issues") or [] if board._number(n)]
            cause = f"the repair in group {gid} of night {run}"
            record = {
                "issue": issues[0] if issues else None,
                "run": run,
                "group": gid,
                "prs": [],
                "why": "",
                "branch": entry.get("branch"),
                "worktree": entry.get("worktree"),
                "notes": []}
        if cause in self.records:
            cause = f"{cause} (night {run})"
        self.records[cause] = record
        return cause, record

    def resume(self, run) -> set[str]:
        """Act on each line `resume` prints for an earlier night's groups, as `/dispatch` does on its own; the
        causes those lines named, every one of that night's when it could not be asked."""
        mine = {cause for cause, record in self.records.items() if record.get("run") == run}
        try:
            state = runs.load_state(runs.run_dir(self.root, run))
        except Refusal:
            state = {}
        groups = state.get("groups", {})
        held = sorted(gid for gid, entry in groups.items() if isinstance(entry, dict) and entry.get("status") == "account")
        if held:
            # `resume` lifts an account's hold as the owner's word that it is fixed, which a scheduled night is not.
            self.notes.setdefault("repair_notes", []).append(
                f"night {run} holds {', '.join(held)} on the account the API refused: nothing of it is resumed, and "
                f"no repair starts, until the owner runs `dispatch_board.py resume {run}`")
            self.closed = self.closed or "an earlier night's repair is held on the account the API refused"
            for cause in mine:
                if self.records[cause].get("state") in (*ACTIVE, "filed"):
                    self.records[cause].update(state="limit", why="held on the account the API refused")
            return mine
        code, out, err = self._board("resume", run)
        if code:
            why = f"night {run} was not resumed: {_last_line(err or out)}"
            self.notes.setdefault("repair_notes", []).append(why)
            for cause in mine:
                # Not `verify`: a claimed merge is asked about again without a `resume`.
                if self.records[cause].get("state") in ("running", "waiting", "filed"):
                    self.records[cause].update(state="limit", why=why)
            return mine
        if run != self.run and not self.halted():
            # It ended that night, and `run` and `wait` would still refuse this one's relaunch by it.
            try:
                (runs.run_dir(self.root, run) / "STOP").unlink(missing_ok=True)
            except OSError as error:
                self.notes.setdefault("repair_notes", []).append(f"night {run}'s stop file was not removed: {error}")
        saved = (state.get("deps") or {}).get("repairs") or {}
        named = set()
        for line in out.splitlines():
            words = line.split()
            if len(words) < 2:
                continue
            verb, gid = words[0], words[1].rstrip(":")
            cause, record = self._adopt(run, gid, saved, groups)
            named.add(cause)
            self._resumed(cause, record, verb, words, board.one_line(line), groups.get(gid))
        return named

    def _resumed(self, cause, record, verb, words, line, entry):
        if verb == "refused" and words[-2:] == ["still", "running"]:
            self.children.append((_Orphan(self.tools, record["run"], record["group"]), "run", cause))
            record.update(state="running", why="")
        elif verb == "result":
            self.exit(cause, record, None, "")
        elif verb == "wait" and "window" in words[:4]:
            if self.halted():
                record.update(state="limit", why=LIMIT)
            else:
                self.children.append((
                    self.tools.spawn("dispatch_board.py", "wait", record["run"], record["group"]),
                    "wait",
                    cause))
                record.update(state="waiting", why="")
        elif verb == "wait":
            self._limit(record, "week")
        elif verb == "relaunch":
            self._again(cause, record)
        elif verb == "back" and words[2:3] == [runs.YIELDED]:
            said = entry.get("reason") if isinstance(entry, dict) else None
            self.gave_way(record, board.one_line(said) if isinstance(said, str) else line)
        elif verb == "back" and words[2:3] == ["handed-back"] and record.get("held"):
            said = entry.get("reason") if isinstance(entry, dict) else None
            self.asked(record, board.one_line(said) if isinstance(said, str) else line)
        elif verb in ("launch", "back"):
            # A half-launched repair is not forked again: its row goes back as a failed one's does.
            self.fail(cause, record, line.partition(": ")[2] or line)
        elif verb == "verify":
            self.verify(cause, record)
        elif verb == "done" and isinstance(entry, dict) and OID.fullmatch(str(entry.get("merge_oid"))):
            self.finish(cause, record, entry["merge_oid"])
        else:
            record.update(
                state="stuck",
                why=f"night {record['run']} left it as `{line}`: its row is ended by "
                    f"`tasks back --run {record['run']} {record['group']}`")


# The report: every pull request the night listed, under the one heading its last event puts it.

SECTIONS = ("Merged", "Repaired", "Handed over", "Still waiting", "Needs a human", "Usage")
WAITING = ("wait", "rebase", "rerun")
NO_USAGE = "no executor ran, so the night spent no model usage"


def section_of(events_for_pr: list[dict]) -> str:
    """The heading a pull request's last event puts it under; one with no event at all is still waiting."""
    if not events_for_pr:
        return "Still waiting"
    last = events_for_pr[-1]
    if last["outcome"] in ("merged", "repaired"):
        return last["outcome"].capitalize()
    if last["outcome"].startswith(REPAIRED):
        return "Repaired"
    if last["outcome"].startswith(HANDED):
        return "Handed over"
    return "Still waiting" if last["action"] in (*WAITING, "later", LEAVE) else "Needs a human"


def stood_before(root, run: str) -> list[dict]:
    """Each pull request this night leaves under *Needs a human* that the night before left there for the same reason.
    A night that listed nothing is no night to compare with: it says nothing of what still stands."""
    def left(name):
        notes = runs.load_state(runs.run_dir(root, name))["deps"]
        if notes.get("listed") is None:
            return None
        last = {}
        for event in notes["events"]:
            last[event["pr"]] = event
        return {number: event for number, event in last.items()
                if number in notes["listed"] and section_of([event]) == "Needs a human"}
    now = left(run)
    base = Path(root) / "artifacts" / "dispatch"
    earlier = sorted(
        (p.name for p in base.iterdir() if p.is_dir() and runs.RUN_NAME.fullmatch(p.name) and p.name < run
         and runs._deps_run(p) and (p / "report.md").exists()),
        reverse=True)
    before = next((found for found in map(left, earlier) if found is not None), {})
    return [{"pr": number, "title": event["title"], "oid": event["oid"], "why": event["outcome"]}
            for number, event in (now or {}).items()
            if number in before and before[number]["outcome"] == event["outcome"]]


def stood_lines(checkout) -> list[str]:
    """What the checkout's newest reported night kept as `stood`, a line a pull request; none where it cannot say."""
    base = Path(checkout) / "artifacts" / "dispatch"
    try:
        names = [p.name for p in base.iterdir() if runs.RUN_NAME.fullmatch(p.name) and runs._deps_run(p)
                 and (p / "report.md").exists()]
        kept = runs.load_state(runs.run_dir(checkout, max(names)))["deps"].get("stood") if names else None
    except (OSError, Refusal):
        return []
    return [f"{Path(checkout).name}#{each['pr']} {each['title']}: {each['why']}" for each in kept or []]


def _human_lines(notes):
    lines = list(notes.get("problems") or []) + list(notes.get("repair_notes") or [])
    if notes.get("unknown"):
        lines.append(notes["unknown"])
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
        done = section in ("Merged", "Repaired", "Handed over")
        if still_open is not None and int(number) not in still_open and not done:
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
    if notes.get("beside"):
        text += [
            "",
            f"`/dispatch` run {notes['beside']} is open here: a red cause is filed for it, and this night "
            "launches nothing."]
    if gone:
        text += ["", f"No longer open, and not merged by this night: {'; '.join(gone)}."]
    for cause, record in (notes.get("repairs") or {}).items():
        section, line = _repair_line(record)
        found[section].append(f"{cause}: {line}")
        found["Needs a human"] += [f"{cause}: {note}" for note in record.get("notes") or []]
    for name in SECTIONS:
        text += ["", f"## {name}", "", *(f"- {board.one_line(line)}" for line in found[name] or ["none"])]
    path = directory / "report.md"
    board._write(path, "\n".join(text) + "\n")
    return path


def _repair_line(record):
    state, issue, why = record.get("state"), record.get("issue"), record.get("why") or ""
    if state == "repaired":
        return "Repaired", f"repaired by #{issue}"
    if state == "given":
        return "Still waiting", GIVEN.format(run=record["to"], issue=issue)
    if state in ("limit", "running", "waiting", "verify", runs.YIELDED):
        return "Still waiting", why or f"the repair of #{issue} had not ended"
    if state in ("unconfirmed", "stuck"):
        return "Needs a human", why
    if state == "asked":
        return "Needs a human", f"prepared, and #{issue} asks the owner: {why}"
    return "Needs a human", f"repair failed (#{issue}): {why}"


def usage_lines(root, run: str, tools) -> list[str]:
    """The week's figure and each executor's tokens, or nothing for a night that started and resumed none."""
    records = [r for r in (runs.load_state(runs.run_dir(root, run))["deps"].get("repairs") or {}).values()
               if r.get("group")]
    if not records:
        return []
    code, out, err = tools.call("dispatch_board.py", "usage", run)
    lines = [_last_line(out) if code == 0 else f"weekly: not read: {_last_line(err or out)}"]
    for record in records:
        try:
            entry = runs.load_state(runs.run_dir(root, record["run"])).get("groups", {}).get(record["group"])
        except Refusal:
            entry = None
        if isinstance(entry, dict):
            lines += runs._usage_lines(record["group"], entry)
    return lines


def cutoff_after(start: datetime, cutoff: str) -> datetime:
    """The next moment the clock reads `cutoff` after `start`: today, or tomorrow when today's has passed."""
    hour, minute = (int(part) for part in cutoff.split(":"))
    local = start.replace(tzinfo=None)
    end = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    end = end if end > local else end + timedelta(days=1)
    if start.tzinfo and start.utcoffset() == local.astimezone().utcoffset():
        # This machine's clock: the offset is that of the end, which a clock change in the night makes another.
        return end.astimezone()
    return end.replace(tzinfo=start.tzinfo)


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
    if args.dry_run:
        return _dry_run(tools, preflight(run_command))
    # Before anything waits: worked out past the cutoff, a time of day is tomorrow's.
    until = args.until or cutoff_after(clock(), args.cutoff)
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
    for stale in ("beside", "unknown", "ended", "repair_notes"):
        notes.pop(stale, None)
    # Printed before the first wait, for a caller whose task is stopped: run again after the cutoff with a time of
    # day, the night would read it as tomorrow's.
    print(f"night {run} --until {until.isoformat()}", flush=True)

    def wait():
        if clock() >= until or (directory / "STOP").exists():
            return False
        # Saved, as a pass is: the pid and the file's age are how a second night tells this one is alive.
        save_notes(directory, notes)
        sleep(PASS_SECONDS * gh_limit.pace())
        return True
    with Awake(kernel32):
        problems = _night(root, args, run, notes, until, preflight(run_command, wait), clock, tools, sleep)
    # Before the report, which ends the run: the conductor and the chain read it from a reported night alone.
    notes = runs.load_state(directory)["deps"]
    notes["stood"] = stood_before(root, run)
    save_notes(directory, notes)
    print(write_report(root, run, [] if problems else usage_lines(root, run, tools)), flush=True)
    return 3 if problems else 0


def _night(root, args, run, notes, until, problems, clock, tools, sleep) -> list[str]:
    """The passes of a night whose preflight found no problem, and its notes either way; the problems."""
    tasks, closed = None, None
    if not problems:
        try:
            tasks = task_list(root)
            notes["beside"] = dispatch_open(root, tasks)
        except Refusal as error:
            notes["unknown"] = f"could not tell whether `/dispatch` is open here: {error}"
            closed = UNTOLD
    # A resumed run keeps the heads it asked about and starts its count of unread passes again.
    notes.update(problems=problems, unread=0)
    save_notes(runs.run_dir(root, run), notes)
    if not problems:
        # The dispatcher is the task list's one writer while its run is open, and a resumed repair writes it.
        opened = notes.get("beside")
        earlier = [] if closed or opened else unfinished_nights(root)
        repair = Repairs(
            root,
            run,
            tools,
            tasks,
            args.pairs,
            closed,
            earlier,
            lambda: dispatch_open(root, tasks),
            opened)
        night_loop(root, run, tools, repair, until, clock, sleep)
    return problems


def main(
    argv=None,
    run_command=None,
    clock=None,
    run_child=None,
    kernel32=None,
    tools=None,
    sleep=None,
    root="."
) -> int:
    """`root` is the checkout, the working directory but in a suite: no argument names one, since the command's
    grant approves the line and another tree's helpers would run under it."""
    args = _parser().parse_args(argv)
    if args.command == "chain":
        # One end for every night of the chain, worked out before the first: a night started after it ends at once.
        until = cutoff_after((clock or runs.now)(), args.cutoff)
        child = run_child or (lambda checkout, end: _night_child(checkout, end, args.pairs))
        return chain(args.checkouts, lambda checkout: child(checkout, until), kernel32)
    try:
        return night(
            root,
            args,
            run_command or _command(root),
            clock or runs.now,
            tools or Tools(root),
            sleep or time.sleep,
            kernel32)
    except Refusal as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
