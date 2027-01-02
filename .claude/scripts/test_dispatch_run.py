"""The run half of /dispatch's helpers: dispatch_run.py, reached through dispatch_board.py's command line."""

import ast
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import dispatch_board as db
import dispatch_run as dr
import heavy_work
from test_awake import HOLD, RELEASE, FakeKernel32
from test_dispatch_board import FIXTURE, OWNED, NO_BRANCH, REMAINING_ROWS, line, stub, tasks_of
from test_link_skips import skip_only_without_links

# The run half: a run directory under a scratch root the test changes into, as the dispatcher runs from the
# main checkout.

RUN = "20261101-220000"
# A dispatched executor runs this suite too, and its marker would refuse every `tasks --run` written here.
_ENVIRONMENT = mock.patch.dict(os.environ)


def setUpModule():
    _ENVIRONMENT.start()
    os.environ.pop(db.DISPATCHED, None)


def tearDownModule():
    _ENVIRONMENT.stop()

NOW = datetime(2026, 11, 1, 22, 0, tzinfo=timezone.utc)
OID = "89994113e5f0c1d2a3b4c5d6e7f8091a2b3c4d5e"
OTHER_OID = "d84f1368f0000000000000000000000000000000"
HEAD = "5ffc18315aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
BRANCH = "chore/dispatch-s1"
WORKTREE = ".claude/worktrees/dispatch-s1"
S1_ROWS = [row for row in REMAINING_ROWS.splitlines() if "| S1 |" in row]
MERGED_S1 = {
    "group": "S1",
    "issues": [1682, 1683],
    "outcome": "merged",
    "pr": 1690,
    "title": "fix(harness): narrow the RabbitMQ read grants",
    "merge_oid": OID,
    "rounds": [
        {"kind": "full", "raised": 5, "fixed": 5, "refused": 0},
        {"kind": "recheck", "raised": 2, "fixed": 1, "refused": 1}],
    "review_end": "clean",
    "filed": [1701],
    "reason": None,
    "workspace": {"worktree": WORKTREE, "removed": False},
    "decisions": ["kept the narrower grant, the issue's recommended option"]}
HANDED_S1 = {
    **MERGED_S1,
    "outcome": "handed-back",
    "pr": None,
    "title": None,
    "merge_oid": None,
    "review_end": None,
    "reason": "needs a provider key only the owner has"}
USAGE = {
    "input_tokens": 20,
    "cache_creation_input_tokens": 5265,
    "cache_read_input_tokens": 754597,
    "output_tokens": 2814,
    "output_tokens_details": {"thinking_tokens": 199}}
# Counts of run 20261104-230438's sync-1781, whose `usage` held its last turn alone: 71399 of these 1662280 tokens.
SONNET = {
    "inputTokens": 44,
    "outputTokens": 4906,
    "cacheReadInputTokens": 1332430,
    "cacheCreationInputTokens": 58215,
    "webSearchRequests": 0,
    "costUSD": 0.415,
    "contextWindow": 1000000}
OPUS = {
    "inputTokens": 14,
    "outputTokens": 3868,
    "cacheReadInputTokens": 212506,
    "cacheCreationInputTokens": 50297,
    "webSearchRequests": 0,
    "costUSD": 0.371,
    "contextWindow": 1000000}
MODEL_USAGE = {"claude-sonnet-5-5": SONNET, "claude-opus-5-5": OPUS}
SESSION_USAGE = {
    "input_tokens": 58,
    "cache_creation_input_tokens": 108512,
    "cache_read_input_tokens": 1544936,
    "output_tokens": 8774}
# The spike's envelope keys (docs/superpowers/plans/2026-11-01-dispatch-spike.md); its values trimmed.
SUCCESS = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "api_error_status": None,
    "stop_reason": "end_turn",
    "terminal_reason": "completed",
    "num_turns": 9,
    "session_id": "43b7cd26-0682-471a-a3e5-98c841a5c448",
    "total_cost_usd": 1.886,
    "usage": USAGE,
    "modelUsage": MODEL_USAGE,
    "permission_denials": [],
    "result": "PR #1690 is merged; the rate limit docs were not touched."}
# No limit was observed in the spike, so these are built from the envelope's structured fields and the SDK's
# rate_limit error kind (ruling R9); they await the first real limit. The result names a later reset, read only
# where no field names one.
LIMIT_429 = {
    **SUCCESS,
    "subtype": "error_during_execution",
    "is_error": True,
    "api_error_status": 429,
    "terminal_reason": "error",
    "resetsAt": "2026-11-02T01:30:00Z",
    "result": "Claude usage limit reached. Your limit resets at 2026-11-02T03:00:00Z."}
LIMIT_KIND = {
    **SUCCESS,
    "subtype": "error_during_execution",
    "is_error": True,
    "api_error_status": None,
    "error": {"type": "rate_limit"},
    "result": "API Error"}
# sync-497's envelope from run 20261114-081919, trimmed of fields nothing reads: the API refused the account
# before any turn ran, so every group launched that night would meet the same refusal.
NO_CREDIT = {
    "type": "result",
    "subtype": "success",
    "is_error": True,
    "api_error_status": 400,
    "api_error_type": "invalid_request_error",
    "api_error_origin": "first_party",
    "stop_reason": "stop_sequence",
    "terminal_reason": "api_error",
    "num_turns": 1,
    "duration_api_ms": 0,
    "total_cost_usd": 0,
    "session_id": "f57e1234-5bc1-4c50-bfac-e5c527967b57",
    "modelUsage": {},
    "permission_denials": [],
    "usage": {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0},
    "result": "Credit balance is too low"}
FAKE_CLAUDE = """import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
seen = {"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": sys.stdin.buffer.read().decode("utf-8"),
        "temp": {name: os.environ.get(name) for name in ("TMP", "TEMP", "TMPDIR")},
        "dispatched": os.environ.get("HARNESS_DISPATCHED"), "api_key": os.environ.get("ANTHROPIC_API_KEY"),
        "no_cwd_search": [value for name, value in os.environ.items()
                          if name.upper() == "NODEFAULTCURRENTDIRECTORYINEXEPATH"],
        "limits": {name: os.environ.get(name) for name in ("BASH_DEFAULT_TIMEOUT_MS", "BASH_MAX_TIMEOUT_MS")},
        "notice": os.environ.get("HARNESS_HANG_NOTICE"), "issues": os.environ.get("HARNESS_DISPATCH_ISSUES"),
        "share": {name: os.environ.get(name) for name in ("HARNESS_PROCESSORS", "DOTNET_PROCESSOR_COUNT",
                                                          "VITEST_MAX_WORKERS")},
        "seats": os.environ.get("HARNESS_SEATS_FILE"),
        "result": os.environ.get("HARNESS_RESULT"), "session": os.environ.get("HARNESS_EXECUTOR_SESSION")}
with open(os.path.join(here, "seen.json"), "w", encoding="utf-8") as handle:
    json.dump(seen, handle)
with open(os.path.join(here, "reply.bin"), "rb") as handle:
    sys.stdout.buffer.write(handle.read())
with open(os.path.join(here, "code.txt"), encoding="utf-8") as handle:
    sys.exit(int(handle.read()))
"""


def state_dir(run=RUN):
    return dr.run_dir(".", run)


def record(run, gid, pid=None, **fields):
    """A group as `tasks move` and `launch` leave it, with `fields` over it; a pid goes where `run` puts it."""
    directory = state_dir(run)
    if not (directory / "state.json").is_file():
        dr.save_state(directory, {"run": run, "pairs": 2, "lang": "en", "groups": {}})
    rows = S1_ROWS if gid == "S1" else [line(gid=gid, number=1700 + int(gid[1:]))]
    parsed = [db._row("Remaining", row) for row in rows]
    slug = gid.lower()
    entry = {
        "keys": [r.key for r in parsed],
        "rows": rows,
        "issues": [r.number for r in parsed],
        "model": "Opus",
        "branch": f"chore/dispatch-{slug}",
        "worktree": f".claude/worktrees/dispatch-{slug}",
        "crashes": 0,
        "launched": NOW.isoformat()}
    entry.update(fields)
    os.makedirs(entry["worktree"], exist_ok=True)
    state = dr.load_state(directory)
    state["groups"][gid] = entry
    dr.save_state(directory, state)
    if pid is not None:
        (directory / f"{gid}.pid").write_text(f"{pid}\n", encoding="utf-8")


def group_state(run, gid):
    return dr.load_state(state_dir(run))["groups"][gid]


def make_worktree(path):
    os.makedirs(path, exist_ok=True)


def run_cli(argv, **sources):
    out = io.StringIO()
    sources.setdefault("owned_source", OWNED)
    sources.setdefault("red_source", list)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        db.main(argv, **sources)
    return out.getvalue()


def task_text(gid="S1", text="Narrow the grants"):
    (state_dir() / f"{gid}.task.txt").write_text(f"{text}\n", encoding="utf-8")


def run_fake_claude(stdout=b"{}", code=0, description="Narrow the RabbitMQ read grants"):
    """The session record `run` leaves after a fake `claude` that replies `stdout` and exits `code`."""
    fake = Path("fake")
    fake.mkdir(exist_ok=True)
    (fake / "claude.py").write_text(FAKE_CLAUDE, encoding="utf-8")
    (fake / "reply.bin").write_bytes(stdout)
    (fake / "code.txt").write_text(str(code), encoding="utf-8")
    if not (state_dir() / "state.json").is_file() or "S1" not in dr.load_state(state_dir())["groups"]:
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
    with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, str((fake / "claude.py").resolve())]), \
            kept_children(), contextlib.redirect_stdout(io.StringIO()):
        task_text("S1", description)
        # S1's issues open and unlabelled, as a relaunch reads them before it starts.
        assert db.main(["run", RUN, "S1"], open_source=lambda: {1682, 1683}) == 0
    return json.loads((state_dir() / "S1.session.json").read_text(encoding="utf-8"))


# Every reaped child stays referenced for the run: on Windows its Popen holds the process handle, and while that is
# open the pid cannot be reused, so `alive()` reads the dead child rather than whatever took its number.
_REAPED = []


def finished_pid():
    child = subprocess.Popen([sys.executable, "-P", "-c", "pass"])
    child.wait()
    _REAPED.append(child)
    return child.pid


def kept_children():
    """Popen patched to keep each child it starts as `finished_pid` keeps its own, so on Windows the pid file a fake
    executor's `run` leaves names that dead executor for the rest of the case, never a process that took its number
    since; elsewhere a reaped pid is free again, and only the kernel's slow reuse keeps it so."""
    real = subprocess.Popen

    def popen(*args, **kwargs):
        child = real(*args, **kwargs)
        _REAPED.append(child)
        return child

    return mock.patch.object(dr.subprocess, "Popen", popen)


ABSENT = object()


def end(**fields):
    base = {"exit_code": 0, "is_error": False, "rate_limited": False, "resets_at": None, "usage": {}, "denials": []}
    return dr.SessionEnd(**{**base, **fields})


class InRoot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        here = os.getcwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, here)
        self.root = Path(self.tmp.name)
        # A fake executor's `run` would hold a slot a night's own wants.
        slots = mock.patch.object(dr, "fast_cores", lambda: contextlib.nullcontext((0, None)))
        slots.start()
        self.addCleanup(slots.stop)
        self.clock = NOW
        patcher = mock.patch.object(dr, "now", lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Every launch makes an executor temp directory; a suite's goes in its own tree, never the system's.
        (self.root / "system-temp").mkdir()
        temp = mock.patch.object(dr, "TEMP_ROOT", str(self.root / "system-temp"))
        temp.start()
        self.addCleanup(temp.stop)
        # Nor is the machine's own heavy work, which another session may hold as this runs.
        heavy = mock.patch.object(heavy_work, "HOME", self.root / "home" / "heavy-work")
        heavy.start()
        self.addCleanup(heavy.stop)
        # The owner's own headless settings file is no case's: one names it where it means to.
        settings = mock.patch.object(dr, "HEADLESS_SETTINGS", self.root / "home" / "headless-settings.json")
        settings.start()
        self.addCleanup(settings.stop)


class HeavyWorkTests(InRoot):
    """A stack an executor raised goes with its session, by whichever of the two ends that one had."""

    PROJECT = "harness-heavy-0123456789ab"

    def holds(self, **fields):
        heavy_work.HOME.mkdir(parents=True, exist_ok=True)
        (heavy_work.HOME / "state.json").write_text(
            json.dumps({
                "waiting": {},
                "holder": {
                    "id": "a",
                    "kind": "stack",
                    "who": "r S1",
                    "since": NOW.isoformat(),
                    "pid": os.getpid(),
                    "started": 1.0,
                    "project": self.PROJECT,
                    "result": None,
                    **fields}}),
            encoding="utf-8")

    def docker(self):
        """Each project taken down, by a docker that takes down nothing."""
        downs = []

        def ran(argv, *rest):
            if argv[1] == "compose":
                downs.append(argv[3])
            return 0, b"", b""
        for patch in (
            mock.patch.object(heavy_work, "path_which", lambda name: name),
            mock.patch.object(heavy_work, "run_bounded", ran)
        ):
            patch.start()
            self.addCleanup(patch.stop)
        return downs

    def test_the_end_of_a_run_takes_down_what_its_executor_raised_however_it_exited(self):
        downs = self.docker()
        for code in (0, 1):
            with self.subTest(code=code):
                self.holds(result=dr._result_path(self.root.resolve() / WORKTREE, RUN, "S1").as_posix())
                run_fake_claude(code=code)
                self.assertEqual([self.PROJECT] * (code + 1), downs)
                self.assertEqual([], heavy_work.lines())

    def test_a_wake_takes_down_what_a_dead_session_left_and_nothing_a_live_one_holds(self):
        downs = self.docker()
        record(RUN, "S1", status="week", resets_at="2099-01-01T00:00:00+00:00")

        def wake():
            (self.root / "todo.md").write_text(FIXTURE, encoding="utf-8")
            return run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=set,
                branch_source=NO_BRANCH)
        me = heavy_work.hang_watch.processes()[os.getpid()]
        self.holds(started=me.started)
        self.assertIn("free slots: 0", wake())
        self.assertEqual([], downs)
        self.holds()
        self.assertIn(f"{self.PROJECT} taken down", wake())
        self.assertEqual([self.PROJECT], downs)


class PathWhichTests(InRoot):
    def test_a_claude_planted_in_the_cwd_is_not_found_and_one_on_path_is(self):
        (self.root / "claude.cmd").write_text("@echo planted\r\n", encoding="ascii")
        (self.root / "claude").write_text("#!/bin/sh\n", encoding="ascii")
        with tempfile.TemporaryDirectory() as other:
            env = {"PATH": os.pathsep.join(["", ".", other])}
            with mock.patch.dict(os.environ, env):
                self.assertIsNone(db.path_which("claude"))
                real = Path(other) / ("claude.cmd" if os.name == "nt" else "claude")
                real.write_text("@echo real\r\n" if os.name == "nt" else "#!/bin/sh\n", encoding="ascii")
                real.chmod(0o755)
                self.assertEqual(os.path.normcase(real), os.path.normcase(db.path_which("claude")))

    def test_a_git_planted_in_the_cwd_is_not_used_by_git_or_git_bash(self):
        for name in ("git.cmd", "git.exe", "git", "bash.exe", "bash"):
            (self.root / name).write_text("@echo planted\r\n", encoding="ascii")
            (self.root / name).chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(["", "."])}):
            with self.assertRaises(db.Refusal) as caught:
                db.git(str(self.root), "status")
            self.assertEqual("no git on PATH", str(caught.exception))
            with self.assertRaisesRegex(db.Refusal, "^no Git bash found beside the git on PATH$"):
                db.git_bash()

    def test_no_git_on_path_is_refused_on_windows_before_any_walk_for_bash(self):
        # With no git, `_bash_beside("")` walked up from the working directory, which the checkout controls.
        with mock.patch.object(db.os, "name", "nt"), mock.patch.object(db, "path_which", return_value=None), \
                mock.patch.object(db, "_bash_beside", side_effect=AssertionError("walked")):
            with self.assertRaisesRegex(db.Refusal, "^no Git bash found beside the git on PATH$"):
                db.git_bash()

    def test_a_path_entry_that_is_the_cwd_is_skipped(self):
        name = "claude.cmd" if os.name == "nt" else "claude"
        (self.root / name).write_text("x", encoding="ascii")
        (self.root / name).chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(self.root)}):
            self.assertIsNone(db.path_which("claude"))


class RunDirectoryTests(InRoot):
    def test_pairs_outside_one_to_four_is_refused(self):
        for pairs in (0, 5, -1):
            with self.assertRaisesRegex(db.Refusal, f"--pairs {pairs} is outside 1 to 4"):
                dr.new_run(".", pairs, "en", NOW)
        self.assertIn("refused: --pairs 5", run_cli(["start", "--pairs", "5", "--tasks", "todo.md"]))
        self.assertFalse((self.root / "artifacts").exists())
        self.assertEqual(RUN, dr.new_run(".", 4, "en", NOW))

    def test_pairs_that_is_a_bool_is_refused(self):
        for pairs in (True, False):
            with self.assertRaisesRegex(db.Refusal, f"--pairs {pairs} is not a whole number"):
                dr.new_run(".", pairs, "en", NOW)
        self.assertFalse((self.root / "artifacts").exists())

    def test_lang_defaults_to_en(self):
        self.assertEqual(f"{RUN}\n", run_cli(["start", "--pairs", "2", "--tasks", "todo.md"]))
        state = dr.load_state(state_dir())
        self.assertEqual(("en", 2, {}), (state["lang"], state["pairs"], state["groups"]))
        self.clock = NOW + timedelta(hours=1)
        (state_dir() / "report.md").write_text("done", encoding="utf-8")
        run_cli(["start", "--pairs", "1", "--lang", "ru", "--tasks", "todo.md"])
        self.assertEqual("ru", dr.load_state(state_dir("20261101-230000"))["lang"])
        self.assertIn("refused: --lang", run_cli(["start", "--pairs", "1", "--lang", "../x", "--tasks", "t"]))

    def test_a_second_start_with_a_run_open_names_it_and_exits_3(self):
        run_cli(["start", "--pairs", "2", "--tasks", "todo.md"])
        self.clock = NOW + timedelta(minutes=5)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(3, db.main(["start", "--pairs", "3", "--tasks", "todo.md"]))
        self.assertEqual(f"{RUN}\n", out.getvalue())
        self.assertEqual(RUN, dr.open_run(".", "todo.md")[0])
        (state_dir() / "report.md").write_text("done", encoding="utf-8")
        self.assertIsNone(dr.open_run(".", "todo.md")[0])
        os.makedirs("artifacts/dispatch/spike-notes")
        self.assertIsNone(dr.open_run(".", "todo.md")[0])

    def deps_run(self, run=RUN):
        state_dir(run).mkdir(parents=True)
        (state_dir(run) / "state.json").write_text(
            json.dumps({"run": run, "kind": "deps", "groups": {}}),
            encoding="utf-8")

    def test_a_deps_run_is_not_an_open_dispatch_run(self):
        self.deps_run()
        self.assertEqual((None, None), dr.open_run(".", "todo.md"))
        # Reported or not, and whatever rows it once held, a night's run is the night's to resume.
        (state_dir() / "report.md").write_text("done", encoding="utf-8")
        self.assertEqual((None, None), dr.open_run(".", "no-such-list.md"))

    def test_a_dispatch_run_older_than_a_deps_run_is_still_found(self):
        dr.new_run(".", 2, "en", NOW)
        self.deps_run("20261101-230000")
        self.assertEqual((RUN, None), dr.open_run(".", "todo.md"))

    def test_start_beside_a_deps_run_opens_a_new_run(self):
        self.deps_run()
        self.clock = NOW + timedelta(hours=1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, db.main(["start", "--pairs", "2", "--tasks", "todo.md"]))
        self.assertEqual("20261101-230000\n", out.getvalue())

    def start(self, tasks="todo.md"):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = db.main(["start", "--pairs", "2", "--tasks", tasks])
        return code, out.getvalue(), err.getvalue()

    def test_a_reported_run_stays_open_while_in_progress_holds_its_rows(self):
        # Only this run's `done` and `back` touch its rows, so a run its report left holding some is resumed.
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        self.assertEqual(0, self.start()[0])
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "S1",
                "--branch",
                BRANCH,
                "--worktree",
                WORKTREE]))
        Path("moved.md").write_bytes(Path("todo.md").read_bytes())
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        (state_dir() / "report.md").write_text("the first night", encoding="utf-8")
        make_worktree(WORKTREE)
        self.clock = NOW + timedelta(hours=10)
        fresh = "20261102-080000"
        cases = {
            "interrupted in its window": ("window", "moved.md", RUN),
            "moved, never launched": (None, "moved.md", RUN),
            "a merge not confirmed in main": ("verified", "moved.md", RUN),
            "a hand-back not sent back": ("handed-back", "moved.md", RUN),
            "done": ("done", "moved.md", None),
            "sent back": ("returned", "moved.md", None),
            "a window group whose rows the owner removed": ("window", "todo.md", None),
            "a verified group whose rows the owner removed": ("verified", "todo.md", None)}
        for name, (status, listed, reopened) in cases.items():
            with self.subTest(group=name):
                state = dr.load_state(state_dir())
                state["groups"]["S1"].pop("status", None)
                state["groups"]["S1"].update({"status": status, "worktree": WORKTREE} if status else {})
                dr.save_state(state_dir(), state)
                self.assertEqual((reopened, None), dr.open_run(".", listed))
                code, out, _ = self.start(listed)
                self.assertEqual((3, f"{RUN}\n") if reopened else (0, f"{fresh}\n"), (code, out))
                if state_dir(fresh).exists():
                    shutil.rmtree(state_dir(fresh))
                report = run_cli(
                    ["report", RUN, "--tasks", listed, "--today", "2026-11-02"],
                    body_source=lambda n: "",
                    open_source=lambda: {1440},
                    branch_source=NO_BRANCH)
                self.assertEqual(bool(reopened), f"it resumes run {RUN}" in report)
        # A list that cannot be read keeps the run open, and says why, rather than leave its rows to no run.
        code, out, err = self.start("missing.md")
        self.assertEqual((3, f"{RUN}\n"), (code, out))
        self.assertIn("kept open: the task list missing.md could not be read", err)

    def test_the_resume_line_follows_the_listed_rows_not_the_statuses(self):
        # A verified or window group whose rows the owner removed by hand holds nothing, whatever its status.
        dr.new_run(".", 2, "en", NOW)
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "S1",
                "--branch",
                BRANCH,
                "--worktree",
                WORKTREE]))
        make_worktree(WORKTREE)
        for status in ("window", "verified", "handed-back"):
            for listed, resumed in (("todo.md", True), ("cleared.md", False)):
                with self.subTest(status=status, rows="listed" if resumed else "removed"):
                    state = dr.load_state(state_dir())
                    state["groups"]["S1"].update(status=status, worktree=WORKTREE)
                    dr.save_state(state_dir(), state)
                    with open("cleared.md", "w", encoding="utf-8", newline="") as handle:
                        handle.write(FIXTURE)
                    report = run_cli(
                        ["report", RUN, "--tasks", listed, "--today", "2026-11-02"],
                        body_source=lambda n: "",
                        open_source=lambda: {1440},
                        branch_source=NO_BRANCH)
                    self.assertEqual(resumed, f"it resumes run {RUN}" in report, report)

    def test_a_group_whose_worktree_is_gone_holds_the_run_while_its_rows_are_listed(self):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        self.start()
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "S1",
                "--branch",
                BRANCH,
                "--worktree",
                WORKTREE]))
        state = dr.load_state(state_dir())
        state["groups"]["S1"].update(status="running", worktree=WORKTREE, launched=NOW.isoformat())
        dr.save_state(state_dir(), state)
        (state_dir() / "report.md").write_text("the first night", encoding="utf-8")
        self.assertFalse(Path(WORKTREE).exists())
        self.assertIn(f"refused S1: its worktree {WORKTREE} is gone", run_cli(["resume", RUN]))
        self.assertEqual((RUN, None), dr.open_run(".", "todo.md"))
        lines = run_cli(
            ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-02"],
            body_source=lambda n: "",
            open_source=lambda: {1440},
            branch_source=NO_BRANCH).splitlines()
        needs = lines[lines.index("## Needs a human") + 1:lines.index("## Interrupted")]
        self.assertIn(
            f"S1 running: its worktree {WORKTREE} is gone; its In progress rows keep run {RUN} open until "
            "they are sent back or removed",
            needs)
        interrupted = lines[lines.index("## Interrupted") + 1:lines.index("## Filed overnight")]
        self.assertEqual([f"resume: run /dispatch again in the main checkout; it resumes run {RUN}"], interrupted)
        # Once the owner clears the rows the ghost holds nothing, and the run closes.
        with open("cleared.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        self.assertEqual((None, None), dr.open_run(".", "cleared.md"))
        lines = run_cli(
            ["report", RUN, "--tasks", "cleared.md", "--today", "2026-11-02"],
            body_source=lambda n: "",
            open_source=lambda: {1440},
            branch_source=NO_BRANCH).splitlines()
        self.assertIn(f"S1 running: its worktree {WORKTREE} is gone; its rows are no longer In progress", lines)
        self.assertNotIn(f"it resumes run {RUN}", "\n".join(lines))

    def test_a_run_name_that_is_not_a_timestamp_is_refused(self):
        for bad in ("../x", "20261101", "20261101-22000", "20261101-220000/..", ""):
            with self.subTest(bad=bad), self.assertRaisesRegex(db.Refusal, "is not a yyyymmdd-hhmmss timestamp"):
                dr.run_dir(".", bad)
        self.assertEqual(Path("artifacts/dispatch") / RUN, dr.run_dir("", RUN))
        self.assertIn("refused:", run_cli(["resume", "../x"]))

    def test_git_bash_is_never_system32(self):
        found = db.git_bash()
        self.assertNotIn("system32", found.casefold())
        if os.name == "nt":
            self.assertTrue(found.casefold().endswith("bin\\bash.exe"), found)
        install = self.root / "Git"
        for part in ("cmd/git.exe", "bin/bash.exe"):
            (install / part).parent.mkdir(parents=True, exist_ok=True)
            (install / part).write_text("", encoding="utf-8")
        self.assertEqual(
            str((install / "bin" / "bash.exe").resolve()),
            db._bash_beside(str(install / "cmd" / "git.exe")))
        self.assertIsNone(db._bash_beside(str(self.root / "elsewhere" / "git.exe")))
        for relay in (r"C:\Windows\System32\bash.exe", "c:/windows/SYSTEM32/bin/bash.exe", None, ""):
            with self.subTest(relay=relay), self.assertRaises(db.Refusal):
                db._no_relay(relay)


class LaunchTests(InRoot):
    def s1(self):
        return next(g for g in db.groups(db.parse_tasks(FIXTURE)) if g.id == "S1")

    def test_the_prompt_is_ship_with_the_tag_and_the_token(self):
        self.assertEqual(
            "/ship #S1-1682+1683 Narrow the RabbitMQ read grants --dispatched artifacts/dispatch/"
            "20261101-220000",
            dr.prompt(self.s1(), "Narrow the RabbitMQ read grants", RUN))
        s3 = next(g for g in db.groups(db.parse_tasks(FIXTURE)) if g.id == "S3")
        self.assertTrue(dr.prompt(s3, "Bind the switch keys", RUN).startswith("/ship #S3-1681 Bind"))
        with self.assertRaises(db.Refusal):
            dr.prompt(self.s1(), "fine", "../x")

    def test_a_description_carrying_a_token_is_refused(self):
        for bad in (
            "Narrow --dispatched artifacts/x",
            "Narrow --SLEEP",
            "two\nlines",
            "two\rlines",
            "two\u2028lines",
            "   "
        ):
            with self.subTest(bad=bad), self.assertRaises(db.Refusal):
                dr.prompt(self.s1(), bad, RUN)

    def test_a_model_outside_opus_and_sonnet_is_refused(self):
        self.assertEqual(("opus", "sonnet"), (dr.model_flag("Opus"), dr.model_flag("Sonnet")))
        for bad in ("—", "Haiku", "opus", ""):
            with self.subTest(bad=bad), self.assertRaisesRegex(db.Refusal, "is not one of Opus, Sonnet"):
                dr.model_flag(bad)
        self.write_tasks(FIXTURE.replace("| security, code | none | Opus |", "| security, code | none | — |"))
        self.move("S1")
        porcelain = f"worktree {self.root / WORKTREE}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        with mock.patch.object(dr, "git", lambda root, *args: porcelain):
            out = run_cli(["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE])
        self.assertIn("refused: model '—' is not one of Opus, Sonnet", out)

    def write_tasks(self, text):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def move(self, gid, branch=BRANCH, worktree=WORKTREE):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                gid,
                "--branch",
                branch,
                "--worktree",
                worktree]))
        make_worktree(worktree)

    def test_launch_records_the_group_after_its_move_on_a_worktree_git_shows_on_its_branch(self):
        self.write_tasks(FIXTURE)
        self.move("S1")
        listed = (f"worktree {self.root.as_posix()}\nHEAD {HEAD}\nbranch refs/heads/main\n\n"
                  f"worktree {(self.root / WORKTREE).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n")
        calls = []
        earlier = state_dir() / "S1.refused.json"
        earlier.write_text('{"refused": "stop file"}\n', encoding="utf-8")
        with mock.patch.object(dr, "git", lambda root, *args: calls.append(args) or listed):
            out = run_cli(["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE])
        self.assertEqual("", out)
        self.assertEqual([("worktree", "list", "--porcelain"), ("reflog", "show", "--format=%gs", "HEAD")], calls)
        self.assertFalse(earlier.exists(), "a relaunch kept the refusal of the run before it")
        entry = group_state(RUN, "S1")
        self.assertEqual(
            ("running", "Opus", [1682, 1683], BRANCH, WORKTREE, 0),
            (entry["status"], entry["model"], entry["issues"], entry["branch"], entry["worktree"], entry["crashes"]))
        self.assertEqual(S1_ROWS, entry["rows"])
        for wrong in (listed.replace(f"refs/heads/{BRANCH}", "refs/heads/other"), listed.split("\n\n")[0] + "\n\n"):
            with self.subTest(wrong=wrong), mock.patch.object(dr, "git", lambda root, *args: wrong):
                out = run_cli(["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE])
                self.assertIn(f"refused: {WORKTREE} is not a worktree on {BRANCH}", out)
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            out = run_cli(["launch", RUN, "S1", "--tasks", "todo.md", "--branch", "fix/other", "--worktree", WORKTREE])
        self.assertIn("refused: S1's In progress rows name `chore/dispatch-s1`, not fix/other", out)
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            out = run_cli(["launch", RUN, "S3", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE])
        self.assertIn("refused: S3 is not in this run", out)

    def test_a_launch_on_a_red_main_is_refused_and_changes_nothing(self):
        # A resumed night's `moved, never launched` group was named by a `wake` that read a green main.
        self.write_tasks(FIXTURE)
        self.move("S1")
        listed = f"worktree {(self.root / WORKTREE).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        earlier = state_dir() / "S1.refused.json"
        earlier.write_text('{"refused": "stop file"}\n', encoding="utf-8")
        argv = ["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE]
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            out = run_cli(argv, red_source=lambda: ["main is red: #1895 u1", "main is red: #1896 u2"])
        self.assertIn("refused: S1 is not launched: main is red: #1895 u1; main is red: #1896 u2", out)
        self.assertIsNone(group_state(RUN, "S1").get("status"), "a refused launch recorded the group as running")
        self.assertTrue(earlier.exists(), "a refused launch removed the earlier launch's files")
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            self.assertEqual("", run_cli(argv))
        self.assertEqual("running", group_state(RUN, "S1")["status"], "a green main launches the same group")

    def wake_lines(self):
        bodies = {1682: "touches definitions.json", 1683: "deploy/rabbitmq/definitions.json", 1681: "src/a.cs"}
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: bodies.get(n, "docs/x.md"),
                open_source=lambda: {1440},
                branch_source=lambda _branch: frozenset()).splitlines()

    def back_over(self, gid, refusal, worktree=WORKTREE, branch=BRANCH, owned_source=OWNED):
        """What `launch` printed for a moved group whose red-main read raised `refusal`, or whose `owned_source`
        refused it, after the `tasks back` it is owed."""
        listed = f"worktree {(self.root / worktree).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{branch}\n\n"

        def read():
            if refusal:
                raise refusal
            return []
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            out = run_cli(
                ["launch", RUN, gid, "--tasks", "todo.md", "--branch", branch, "--worktree", worktree],
                red_source=read,
                owned_source=owned_source)
        self.assertEqual("", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", RUN, gid]))
        return out

    def test_a_launch_a_github_outage_refuses_goes_back_unmarked_and_the_next_wake_launches_it(self):
        # blueprint-backend's night of 2026-12-10: GitHub answered 503 and 504, and the two launches it refused went
        # back marked OWNER and stayed `returned`, so nothing launched them again that night.
        self.write_tasks(FIXTURE)
        self.move("S1")
        out = self.back_over("S1", db.GitHubDown("main-red-open.sh exited 2: HTTP 504: Gateway Timeout"))
        self.assertIn("refused: S1 is not launched: waiting on GitHub: main-red-open.sh exited 2: HTTP 504", out)
        rows = [text for text in Path("todo.md").read_text(encoding="utf-8").splitlines() if "| S1 |" in text]
        self.assertEqual(sorted(S1_ROWS), sorted(rows), "the rows did not go back as they were")
        entry = group_state(RUN, "S1")
        self.assertEqual("pending", entry["status"])
        self.assertIn("waiting on GitHub", entry["reason"])
        self.assertEqual(["S1", "S3", "launch:"], sorted(self.wake_lines()[-1].split()))
        # Moved and launched again, GitHub answering.
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "S1",
                "--branch",
                BRANCH,
                "--worktree",
                WORKTREE]))
        listed = f"worktree {(self.root / WORKTREE).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            self.assertEqual(
                "",
                run_cli(["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE]))
        self.assertEqual("running", group_state(RUN, "S1")["status"])

    def test_a_launch_whose_owned_read_hangs_goes_back_unmarked(self):
        # A GitHub that hangs rather than answering 5xx. gh-issue-owned.sh's bound ends its read as 124 with the
        # bound's line, read by the real helper path here, so it is waiting on GitHub as a 5xx is, not on the owner.
        self.write_tasks(FIXTURE)
        self.move("S1")
        stub(self.root, "gh-issue-owned.sh", 'echo "gh repo view did not answer within 50 s" >&2\nexit 124\n')
        out = self.back_over("S1", None, owned_source=None)
        self.assertIn(
            "refused: S1 is not launched: waiting on GitHub: gh-issue-owned.sh exited 124: gh repo view did "
            "not answer within 50 s",
            out)
        rows = [text for text in Path("todo.md").read_text(encoding="utf-8").splitlines() if "| S1 |" in text]
        self.assertEqual(sorted(S1_ROWS), sorted(rows), "the rows did not go back as they were")
        self.assertEqual("pending", group_state(RUN, "S1")["status"])

    def test_a_placed_row_a_github_outage_sends_back_keeps_the_depends_its_placement_gave(self):
        # The same night placed an issue's rest with `depends: none`, and its group's refused launch put it on OWNER.
        self.write_tasks(FIXTURE)
        # A pair for each group, so the wake's choice is the row's alone.
        dr.save_state(state_dir(), {"run": RUN, "pairs": 3, "lang": "en", "groups": {}})
        (state_dir() / "place-1700.json").write_text(
            json.dumps({"task": "Do the rest of `docs/x.md`", "depends": "none"}),
            encoding="utf-8")
        self.assertEqual("", run_cli(["tasks", "place", "--tasks", "todo.md", "--run", RUN, "1", "P1", "1700"]))
        placed = Path("todo.md").read_text(encoding="utf-8")
        branch, worktree = "chore/dispatch-p1", ".claude/worktrees/dispatch-p1"
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "P1",
                "--branch",
                branch,
                "--worktree",
                worktree]))
        make_worktree(worktree)
        self.back_over("P1", db.GitHubDown("gh-issue-owned.sh exited 1: HTTP 503"), worktree, branch)
        self.assertEqual(placed, Path("todo.md").read_text(encoding="utf-8"))
        self.assertIn("P1", self.wake_lines()[-1].split())

    def test_a_launch_refused_for_a_reason_a_person_answers_goes_back_on_the_owner_with_its_reason(self):
        self.write_tasks(FIXTURE)
        self.move("S1")
        self.back_over("S1", db.Refusal("main-red-open.sh exited 1: gh: not logged in"))
        row = next(text for text in Path("todo.md").read_text(encoding="utf-8").splitlines() if "| 1682 |" in text)
        self.assertIn("OWNER", row)
        entry = group_state(RUN, "S1")
        self.assertEqual(
            ("returned", "main-red-open.sh exited 1: gh: not logged in"),
            (entry["status"], entry["reason"]))
        self.assertNotIn("S1", self.wake_lines()[-1])

    def test_a_refusal_is_recorded_on_a_moved_unlaunched_group_alone(self):
        # A launch refused as running, say, must not rewrite the record its executor holds.
        record(RUN, "S1", status="running")
        before = group_state(RUN, "S1")
        dr._note_refused(state_dir(), "S1", "waiting on GitHub: x", True)
        self.assertEqual(before, group_state(RUN, "S1"))

    def test_a_pending_group_holds_no_row_keeps_where_it_was_sent_from_and_reports_its_reason(self):
        sent = {"run": "20261030-220000", "worktree": WORKTREE, "branch": BRANCH, "issues": [1682, 1683]}
        reason = "S1 is not launched: waiting on GitHub: main-red-open.sh exited 2: HTTP 504"
        record(RUN, "S1", status="pending", sent_back=sent, reason=reason)
        # As `tasks back` leaves a group whose launch never ran: its move's record, with no launch's fields.
        state = dr.load_state(state_dir())
        for key in ("worktree", "branch", "launched", "issues", "model", "crashes"):
            del state["groups"]["S1"][key]
        dr.save_state(state_dir(), state)
        self.write_tasks(FIXTURE)
        # Its rows went back to Remaining, so In progress naming the same keys is another session's.
        self.assertEqual((False, None), dr._holds_rows(state_dir(), lambda: ({"#1682", "#1683"}, None)))
        interrupted = [text for text in run_cli(
            ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=lambda: {1440},
            branch_source=lambda _branch: frozenset()).splitlines()
                       if text.startswith("S1 ")]
        self.assertIn(
            f"S1 waiting on GitHub: its launch met a GitHub outage, and its rows are back in "
            f"Remaining: {reason}",
            interrupted)
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "S1",
                "--branch",
                BRANCH,
                "--worktree",
                WORKTREE]))
        self.assertEqual(sent, group_state(RUN, "S1")["sent_back"], "a move after the outage forgot the hand-back")

    def test_a_launch_of_the_group_holding_the_one_red_issue_goes_ahead(self):
        self.write_tasks(FIXTURE)
        self.move("S1")
        listed = f"worktree {(self.root / WORKTREE).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        argv = ["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE]
        # S1 holds a second row beside the red issue, which would land under the exemption the issue's run holds.
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            out = run_cli(argv, red_source=lambda: ["main is red: #1682 u1"])
        self.assertIn("refused: S1 is not launched: main is red: #1682 u1", out)
        self.assertIsNone(group_state(RUN, "S1").get("status"))
        branch, worktree = "chore/dispatch-s3", ".claude/worktrees/dispatch-s3"
        self.move("S3", branch, worktree)
        listed = f"worktree {(self.root / worktree).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{branch}\n\n"
        argv = ["launch", RUN, "S3", "--tasks", "todo.md", "--branch", branch, "--worktree", worktree]
        # A second open issue is one this group's landing would go over, so it holds as any red main does.
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            out = run_cli(argv, red_source=lambda: ["main is red: #1681 u1", "main is red: #1895 u2"])
        self.assertIn("refused: S3 is not launched: main is red: #1681 u1; main is red: #1895 u2", out)
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            self.assertEqual("", run_cli(argv, red_source=lambda: ["main is red: #1681 u1"]))
        self.assertEqual("running", group_state(RUN, "S3")["status"])

    def test_only_a_line_the_helper_shapes_names_the_issue_a_group_answers(self):
        group = dr.Group("S1", 1, (), "Opus")
        # A row beside the issue would land under the exemption its run holds, so a group of two is no fix.
        with mock.patch.object(dr, "_own_issues", return_value={1682, 1683}):
            self.assertFalse(dr.answers_red(group, ["main is red: #1682 u"]))
        with mock.patch.object(dr, "_own_issues", return_value={1682}):
            self.assertTrue(dr.answers_red(group, ["main is red: #1682 https://x/issues/1682"]))
            for red in (
                ["main is red: #16820 u"],
                ["main is red: #1682"],
                ["main is red: #1682 u", "main is red: #9 u"],
                ["something else: #1682 u"],
                ["main is red: #1682 u extra"],
                []
            ):
                with self.subTest(red=red):
                    self.assertFalse(dr.answers_red(group, red))

    def test_a_launch_after_a_hand_back_removes_the_earlier_launchs_files_or_is_refused(self):
        # tasks move reset the group, so nothing names the earlier launch's record as read: one a later run met beside
        # its own marker would be refused as unread, and the group would hold its slot all night.
        self.write_tasks(FIXTURE)
        self.move("S1")
        listed = f"worktree {(self.root / WORKTREE).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        argv = ["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE]
        earlier = (NOW - timedelta(hours=1)).isoformat()
        names = ("S1.json", "S1.session.json", "S1.pid")
        (state_dir() / "S1.json").write_text(json.dumps(HANDED_S1), encoding="utf-8")
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {"exit": 0, "started": earlier, "ended": earlier, "stdout": "{}", "stderr": ""}),
            encoding="utf-8")
        (state_dir() / "S1.pid").write_text(f"{finished_pid()}\n", encoding="utf-8")
        unlink = Path.unlink

        def refuse_record(path, missing_ok=False):
            if path.name == "S1.session.json":
                raise PermissionError(13, "Permission denied")
            unlink(path, missing_ok=missing_ok)
        with mock.patch.object(dr, "git", lambda root, *args: listed), mock.patch.object(Path, "unlink", refuse_record):
            out = run_cli(argv)
        self.assertIn("refused: could not remove the stale", out)
        self.assertIn("S1.session.json: [Errno 13] Permission denied", out)
        self.assertNotIn("status", group_state(RUN, "S1"))
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            self.assertEqual("", run_cli(argv))
        for name in names:
            self.assertFalse((state_dir() / name).exists(), f"the launch kept the earlier launch's {name}")
        self.assertEqual("running", group_state(RUN, "S1")["status"])
        # The night's run now cannot remove its own stale files, so its marker stands alone and frees the slot.
        stale = "could not remove the stale S1.json: [Errno 13] Permission denied"

        def refuse_stale(*paths):
            raise db.Refusal(stale)
        with mock.patch.object(dr, "_remove_stale", refuse_stale):
            self.assertIn(f"refused: {stale}", run_cli(["run", RUN, "S1"]))
        self.assertEqual(
            f"S1: crashed-before-launch - run refused before launch: {stale}",
            run_cli(["result", RUN, "S1"]).splitlines()[0])

    def test_a_conducted_launch_past_the_pairs_its_conductor_lowered_goes_ahead(self):
        # Refused, `tasks back` would mark the rows OWNER and turn ready work into the owner's question.
        self.write_tasks(FIXTURE)
        self.move("S1")
        state = dr.load_state(state_dir())
        state["groups"]["S9"] = {"status": "running"}
        dr.save_state(state_dir(), {**state, "conducted": True, "pairs": 1})
        listed = f"worktree {(self.root / WORKTREE).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            out = run_cli(["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE])
        self.assertEqual("", out.strip())
        self.assertEqual("running", group_state(RUN, "S1")["status"])

    def test_a_second_launch_of_a_running_group_is_refused_and_keeps_its_executors_files(self):
        # Removed, the live pid and the unread record would leave resume to relaunch over the executor.
        self.write_tasks(FIXTURE)
        self.move("S1")
        listed = f"worktree {(self.root / WORKTREE).as_posix()}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        argv = ["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE]
        with mock.patch.object(dr, "git", lambda root, *args: listed):
            self.assertEqual("", run_cli(argv))
            (state_dir() / "S1.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
            (state_dir() / "S1.session.json").write_text("{}\n", encoding="utf-8")
            out = run_cli(argv)
        self.assertIn("refused: S1 is running, not moved and unlaunched", out)
        for name in ("S1.pid", "S1.session.json"):
            self.assertTrue((state_dir() / name).is_file(), f"a second launch removed the executor's {name}")
        self.assertEqual("running", group_state(RUN, "S1")["status"])

    def test_a_resume_while_run_launches_reads_the_executor_as_running(self):
        # `run` removes the earlier launch's pid file before it starts claude and writes the new one after: a resume
        # between the two that read no file as no executor would relaunch a second one into the same worktree.
        seen = []
        real = subprocess.Popen

        def popen(*args, **kwargs):
            if not seen:
                seen.append(None)
                seen[0] = run_cli(["resume", RUN])
            return real(*args, **kwargs)

        with mock.patch.object(dr.subprocess, "Popen", popen):
            run_fake_claude()
        self.assertIn("refused S1: its executor is still running", seen[0])
        self.assertNotIn("relaunch S1", seen[0])
        self.assertNotEqual(
            os.getpid(),
            int((state_dir() / "S1.pid").read_text(encoding="utf-8")),
            "the executor's pid replaces the launcher's")

    def test_a_refused_run_leaves_no_pid_file_for_result_to_read_as_a_launch(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        self.assertIn("refused: stop file", run_cli(["run", RUN, "S1"]))
        self.assertFalse((state_dir() / "S1.pid").exists())

    def test_a_pid_file_that_holds_no_pid_is_not_read_as_no_executor(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        for text in ("", "garbled\n", "12a\n"):
            with self.subTest(text=text):
                (state_dir() / "S1.pid").write_text(text, encoding="utf-8")
                out = run_cli(["resume", RUN])
                self.assertIn("refused S1: its pid file holds no pid", out)
                self.assertNotIn("relaunch S1", out)

    def test_run_passes_the_owners_headless_settings_file_only_where_it_exists(self):
        settings = self.root / "home" / "headless-settings.json"
        settings.parent.mkdir()
        settings.write_text('{"enabledPlugins": {}}', encoding="utf-8")
        run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual(
            [
                "-p",
                "--output-format",
                "json",
                "--model",
                "opus",
                "--session-id",
                seen["session"],
                "--settings",
                str(settings)],
            seen["argv"])

    def test_run_passes_the_prompt_on_stdin_and_no_skip_permissions_flag(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        stale = Path(WORKTREE) / "artifacts" / "dispatch" / RUN / "S1.json"
        stale.parent.mkdir(parents=True)
        stale.write_text(json.dumps(MERGED_S1), encoding="utf-8")
        # `absorb` takes what stands in the run directory as this launch's, so an earlier launch's has to go here.
        earlier = state_dir() / "S1.json"
        earlier.write_text(json.dumps(MERGED_S1), encoding="utf-8")
        raw = run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        self.assertFalse(earlier.exists())
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual(
            ["-p", "--output-format", "json", "--model", "opus", "--session-id", seen["session"]],
            seen["argv"])
        for flag in ("--dangerously-skip-permissions", "--permission-mode"):
            self.assertNotIn(flag, " ".join(seen["argv"]))
        self.assertEqual(os.path.normcase(os.path.realpath(WORKTREE)), os.path.normcase(os.path.realpath(seen["cwd"])))
        self.assertEqual(
            "/ship #S1-1682+1683 Narrow the RabbitMQ read grants --dispatched "
            "artifacts/dispatch/20261101-220000",
            seen["stdin"])
        self.assertFalse(stale.exists())
        self.assertEqual(0, raw["exit"])
        self.assertEqual(SUCCESS, json.loads(raw["stdout"]))
        self.assertTrue(int((state_dir() / "S1.pid").read_text(encoding="utf-8")) > 0)

    def test_a_relaunch_is_told_what_the_earlier_session_left(self):
        # Night 20261109-205859: three executors ended on /commit's or /pr's report, leaving a branch and a PR.
        record(RUN, "S1", status="relaunch", branch=BRANCH, worktree=WORKTREE, crashes=1)
        reads = []

        def fake_git(root, *args):
            reads.append(args)
            return {"rev-list": "3\n", "status": " M payload/x.py\n"}.get(args[0], "")

        rows = [{"number": 356, "state": "OPEN"}, {"number": 300, "state": "CLOSED"}]
        with mock.patch.object(dr, "git", fake_git), mock.patch.object(dr, "helper", lambda root, *a: json.dumps(rows)):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"), description="Narrow")
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual(
            "/ship #S1-1682+1683 Narrow (relaunched: the previous session ended with no result the "
            f"dispatcher accepted, and left {BRANCH} 3 commits ahead of origin/main, uncommitted work in its tree, PR #356 open; "
            "resume from there, and end the turn only on the result) --dispatched "
            f"artifacts/dispatch/{RUN}",
            seen["stdin"])
        self.assertIn(("rev-list", "--count", "origin/main..HEAD"), reads)
        # status.showUntrackedFiles=no would otherwise read untracked work as nothing left.
        self.assertIn(("status", "--porcelain", "--untracked-files=all"), reads)

    def test_a_resumed_running_group_is_told_what_the_earlier_session_left(self):
        # `resume` relaunches a `running` group whose executor died unrecorded; the pid file it left is the sign.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        (state_dir() / "S1.pid").write_text(f"{finished_pid()}\n", encoding="utf-8")

        def fake_git(root, *args):
            return {"rev-list": "2\n"}.get(args[0], "")

        with mock.patch.object(dr, "git", fake_git), mock.patch.object(dr, "helper", lambda root, *a: "[]"):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"), description="Narrow")
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertIn(
            f"(relaunched: the previous session ended with no result the dispatcher accepted, and left "
            f"{BRANCH} 2 commits ahead of origin/main, no PR open;",
            seen["stdin"])

    def test_a_first_launch_reads_nothing_it_left(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        read = mock.Mock(side_effect=AssertionError("a first launch has no earlier session to read"))
        with mock.patch.object(dr, "helper", read):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"), description="Narrow")
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual(f"/ship #S1-1682+1683 Narrow --dispatched artifacts/dispatch/{RUN}", seen["stdin"])
        read.assert_not_called()

    def test_what_a_relaunch_is_told_drops_each_read_that_fails(self):
        make_worktree(WORKTREE)
        entry = {"status": "window", "branch": BRANCH, "worktree": WORKTREE}

        def refuse(*args):
            raise dr.Refusal("not a git repository")

        opened = json.dumps([{"number": 356, "state": "OPEN"}])
        with mock.patch.object(dr, "git", refuse), mock.patch.object(dr, "helper", lambda root, *a: opened):
            self.assertEqual(
                " (relaunched: the previous session ended with no result the dispatcher accepted, and "
                "left PR #356 open; resume from there, and end the turn only on the result)",
                dr._left_behind(".", entry))
        with mock.patch.object(dr, "git", lambda root, *a: "1\n" if a[0] == "rev-list" else ""), \
                mock.patch.object(dr, "helper", refuse):
            self.assertIn(f"left {BRANCH} 1 commit ahead of origin/main;", dr._left_behind(".", entry))
        # A read that lists no PR says so, so the relaunch resumes /ship at the push and /pr.
        with mock.patch.object(dr, "git", lambda root, *a: "2\n" if a[0] == "rev-list" else ""), \
                mock.patch.object(dr, "helper", lambda root, *a: "[]"):
            self.assertIn(f"left {BRANCH} 2 commits ahead of origin/main, no PR open;", dr._left_behind(".", entry))
        # A closed or merged row, or an open one out of shape, is no "no PR": /ship's own read decides those.
        for rows in (
            [{"number": 350, "state": "CLOSED"}],
            [{"number": 351, "state": "MERGED"}],
            [{"number": "352", "state": "OPEN"}]
        ):
            with self.subTest(rows=rows), \
                    mock.patch.object(dr, "git", lambda root, *a: "2\n" if a[0] == "rev-list" else ""), \
                    mock.patch.object(dr, "helper", lambda root, *a, rows=rows: json.dumps(rows)):
                told = dr._left_behind(".", entry)
                self.assertIn(f"left {BRANCH} 2 commits ahead of origin/main;", told)
                self.assertNotIn("no PR open", told)
        # Nothing left, or out of shape, is no clause: the relaunch reads its own state as any /ship does.
        for answer in ("0\n", "not a count"):
            with self.subTest(answer=answer), \
                    mock.patch.object(dr, "git", lambda root, *a: answer if a[0] == "rev-list" else ""), \
                    mock.patch.object(dr, "helper", lambda root, *a: '{"not": "rows"}'):
                self.assertEqual("", dr._left_behind(".", entry))

    def test_a_sync_relaunch_is_told_nothing(self):
        # A sync is held to its proved head and never committed to, so there is nothing of its own to resume.
        make_worktree(WORKTREE)
        entry = {"kind": "sync", "status": "relaunch", "branch": "chore/harness-sync-1234567", "worktree": WORKTREE}
        with mock.patch.object(dr, "git", mock.Mock(side_effect=AssertionError("read"))):
            self.assertEqual("", dr._left_behind(".", entry))

    def test_run_gives_each_executor_its_own_temp_directory_outside_every_checkout(self):
        # Two executors sharing the system temp directory ran each other's scratch scripts.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        parent = {name: "shared-parent-temp" for name in ("TMP", "TEMP", "TMPDIR")}
        with mock.patch.dict(os.environ, parent):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        own = Path(seen["temp"]["TMP"])
        self.assertEqual({name: str(own) for name in parent}, seen["temp"])
        self.assertEqual((self.root / "system-temp").resolve(), own.parent)
        self.assertTrue(own.name.startswith(f"dispatch-{self.root.resolve().name}-{RUN}-S1-"), own.name)
        # Each launch makes a new one, so no path is fixed in advance for someone else to plant.
        first, second = dr.executor_temp(".", RUN, "S1"), dr.executor_temp(".", RUN, "S1")
        self.addCleanup(shutil.rmtree, first)
        self.addCleanup(shutil.rmtree, second)
        self.assertNotEqual(first, second)

    def test_run_marks_the_executor_so_the_task_list_helper_refuses_its_writes(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual("1", seen["dispatched"])

    def test_run_names_the_result_owed_and_a_session_of_the_launchs_own(self):
        # `.claude/hooks/result-owed.sh` holds that session's turn until that file is written.
        seen = []
        for _ in range(2):
            record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
            (state_dir() / "S1.pid").unlink(missing_ok=True)
            with mock.patch.dict(os.environ, {"HARNESS_RESULT": "x", "HARNESS_EXECUTOR_SESSION": "x"}):
                run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
            seen.append(json.loads(Path("fake/seen.json").read_text(encoding="utf-8")))
        self.assertEqual(
            Path(WORKTREE, "artifacts", "dispatch", RUN, "S1.json").resolve().as_posix(),
            seen[0]["result"])
        self.assertEqual(str(uuid.UUID(seen[0]["session"])), seen[0]["session"])
        self.assertNotEqual(seen[0]["session"], seen[1]["session"], "claude refuses a session id already used")

    def test_run_hands_the_executor_its_groups_issues_for_the_closure_gate(self):
        # A dispatched description that closed nothing merged green and left its issue open.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE, issues=[1702, 1701, 1702])
        with mock.patch.dict(os.environ, {"HARNESS_DISPATCH_ISSUES": "9"}):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual("1701 1702", seen["issues"])

    def test_a_group_with_no_issues_hands_none_on_whatever_the_dispatcher_inherited(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE, issues=[])
        with mock.patch.dict(os.environ, {"HARNESS_DISPATCH_ISSUES": "9"}):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertIsNone(seen["issues"])

    def test_run_keeps_the_dispatchers_api_key_from_the_executor(self):
        # Inherited, the key outranked the owner's subscription login, and a drained API balance crashed every launch.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        # Joined at run time: a quoted literal under this name failed blueprint-backend's secret scan as a credential assignment.
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "-".join(("sk", "ant", "dispatcher"))}):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertIsNone(seen["api_key"])

    def test_run_starts_the_executor_with_no_working_directory_search(self):
        # The npm `claude.cmd` shim's bare `node` was looked for in the worktree, which a merged branch fills.
        # The parent's own value, in either case, is replaced rather than sent beside it.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        with mock.patch.dict(os.environ, {"NODEFAULTCURRENTDIRECTORYINEXEPATH": "0"}):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        # Every spelling the executor received, so a parent's copy sent beside the new one fails where names are
        # case-sensitive; Windows keeps one name per variable whatever was sent.
        self.assertEqual(["1"], seen["no_cwd_search"])

    def test_run_gives_the_executor_command_limits_of_its_own(self):
        # A conducted dispatcher holds twelve hours, which a hung foreground command in an executor inherited.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        inherited = {"BASH_DEFAULT_TIMEOUT_MS": "43200000", "BASH_MAX_TIMEOUT_MS": "43200000"}
        with mock.patch.dict(os.environ, inherited):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual({"BASH_DEFAULT_TIMEOUT_MS": "600000", "BASH_MAX_TIMEOUT_MS": "7200000"}, seen["limits"])
        self.assertTrue(Path(seen["notice"]).is_absolute())
        self.assertTrue(Path(seen["notice"]).parent.samefile(state_dir()), seen["notice"])

    def test_run_ends_an_executor_past_its_final_turn_only_once_its_result_is_written(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        given = {}

        class Lingered(dr.hang_watch.Watch):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                given["done"] = self.done
                self.lingered = "it stayed alive 61 s after its final turn"

        with mock.patch.object(dr.hang_watch, "Watch", Lingered):
            session = run_fake_claude(stdout=b"", code=1)
        self.assertEqual("it stayed alive 61 s after its final turn", session["lingered"])
        self.assertNotIn("ended_hung", session)
        result = Path(WORKTREE) / "artifacts" / "dispatch" / RUN / "S1.json"
        self.assertFalse(given["done"]())
        result.parent.mkdir(parents=True, exist_ok=True)
        result.write_text("{}", encoding="utf-8")
        self.assertTrue(given["done"](), "the watch reads the result where the executor writes it")

    def test_an_executor_at_work_keeps_the_machine_awake(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        kernel32, seen, real, waited = FakeKernel32(), [], dr.awake.Awake, dr._wait_watching

        def waiting(*given):
            seen.append(list(kernel32.asked))
            return waited(*given)

        with mock.patch.object(dr, "_wait_watching", waiting), \
                mock.patch.object(dr.awake, "Awake", lambda: real(kernel32)):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        self.assertEqual([[HOLD]], seen)
        self.assertEqual([HOLD, RELEASE], kernel32.asked)

    def test_the_hang_watch_hears_of_a_sleep_before_it_judges(self):
        over, woke = threading.Event(), []

        def step(current):
            woke.append(watch.woke)
            if len(woke) == 3:
                over.set()

        watch = mock.Mock(woke=0.0, step=step)
        child = mock.Mock(communicate=lambda given: over.wait(60) and (given, b""))
        held = mock.Mock(look=mock.Mock(side_effect=[[], [(1000.0, 4060.0)], *[[]] * 1000]))
        with mock.patch.object(dr, "HANG_STEP", 0.01):
            self.assertEqual((b"x", b""), dr._wait_watching(child, b"x", watch, held))
        self.assertEqual([0.0, 4060.0, 4060.0], woke[:3])

    def test_the_watch_asks_whether_a_pull_requests_runs_are_over(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        given = {}

        class Asked(dr.hang_watch.Watch):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                given["over"] = self.over

        with mock.patch.object(dr.hang_watch, "Watch", Asked):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        with mock.patch.object(dr, "_runs_over", lambda root, pr, by: (pr, by)):
            self.assertEqual((12, 5.0), given["over"](12, 5.0))

    def test_a_pull_requests_runs_are_over_only_once_each_completed_in_time(self):
        oid = "c" * 40
        # blueprint-backend's run 49251992665 as GitHub answered it on 2026-12-14, its last write after a rerun.
        ours = {"full_name": "o/r"}
        done = {
            "id": 49251992665,
            "status": "completed",
            "conclusion": "success",
            "updated_at": "2026-12-14T10:04:19Z",
            "head_repository": ours,
            "repository": ours}
        at = datetime(2026, 12, 14, 10, 4, 19, tzinfo=timezone.utc).timestamp()

        def over(runs, by=at, total=None, head=oid, code=0):
            asked = []

            def child(argv, cwd, timeout):
                asked.append((argv[1:], cwd))
                if argv[1] == "pr":
                    return code, f"{head}\n".encode(), b""
                page = runs if isinstance(runs, str) else json.dumps(
                    {"total_count": len(runs) if total is None else total, "workflow_runs": runs})
                return code, page.encode(), b""

            with mock.patch.object(dr, "path_which", lambda name: name), mock.patch.object(dr, "run_bounded", child):
                return dr._runs_over("root", 2771, by), asked

        answer, asked = over([done, done])
        self.assertTrue(answer)
        self.assertEqual(["pr", "view", "2771"], asked[0][0][:3])
        self.assertIn(f"head_sha={oid}", asked[1][0][1])
        self.assertEqual({"root"}, {cwd for _, cwd in asked})
        # A fork's pull request at the same commit has runs of its own, which end when they end.
        for theirs in ({"full_name": "someone/r"}, None):
            with self.subTest(theirs=theirs):
                going = {**done, "status": "in_progress", "head_repository": theirs}
                self.assertTrue(over([done, going])[0])
                self.assertFalse(over([going])[0])
        for name, given in {
            "one goes on": dict(runs=[done, {**done, "status": "in_progress"}]),
            "one completed later": dict(runs=[done], by=at - 1),
            "none": dict(runs=[]),
            "a page is missing": dict(runs=[done], total=2),
            "no commit": dict(runs=[done], head="x"),
            "the read failed": dict(runs=[done], code=1),
            "no JSON": dict(runs="<html>"),
            "another shape": dict(runs="[]"),
            "no time": dict(runs=[{"status": "completed"}])
        }.items():
            with self.subTest(name):
                self.assertFalse(over(**given)[0])
        slow = mock.Mock(side_effect=dr.subprocess.TimeoutExpired("gh", 20))
        with mock.patch.object(dr, "path_which", lambda name: name), mock.patch.object(dr, "run_bounded", slow):
            self.assertFalse(dr._runs_over("root", 2771, at))

    def test_a_session_nothing_hung_in_carries_no_hang_keys(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        session = run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        self.assertFalse({"hangs", "ended_hung"} & set(session))

    def test_run_removes_the_executors_temp_directory_once_it_exits(self):
        # Each launch's mkdtemp directory outlived its executor and piled up under the system temp root.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertFalse(Path(seen["temp"]["TMP"]).exists())
        self.assertEqual([], list((self.root / "system-temp").iterdir()))

    def test_run_removes_the_temp_directory_of_an_executor_that_fails_or_cannot_start(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        run_fake_claude(stdout=b"", code=1)
        self.assertEqual([], list((self.root / "system-temp").iterdir()))
        task_text()
        with mock.patch.object(dr, "CLAUDE_COMMAND", [str(self.root / "no-such-claude")]):
            self.assertIn(
                "refused: could not start claude",
                run_cli(["run", RUN, "S1"], open_source=lambda: {1682, 1683}))
        self.assertEqual([], list((self.root / "system-temp").iterdir()))

    def test_run_removes_the_temp_directory_when_the_pid_file_cannot_be_written(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        task_text()

        def refuse(path, text):
            raise dr.Refusal("pid file refused")

        with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "pass"]), \
                mock.patch.object(dr, "_write", refuse):
            self.assertIn("refused: pid file refused", run_cli(["run", RUN, "S1"]))
        self.assertEqual([], list((self.root / "system-temp").iterdir()))

    def _left(self, name, days=30, inside="object"):
        """A folder a run left in the temp root, its file read-only as git's objects are, unchanged for `days`."""
        folder = self.root / "system-temp" / name
        (folder / "deep").mkdir(parents=True)
        (folder / "deep" / inside).write_bytes(b"x" * 600_000)
        at = time.time() - days * 86400
        os.utime(folder / "deep" / inside, (at, at))
        (folder / "deep" / inside).chmod(0o444)
        for each in (folder / "deep", folder):
            os.utime(each, (at, at))
        return folder

    def test_a_temp_directory_goes_with_the_read_only_objects_and_the_long_paths_in_it(self):
        folder = self._left(f"dispatch-x-{RUN}-S1-abcd_123")
        deep = Path(dr._whole_path(folder), *["d" * 60] * 5)
        deep.mkdir(parents=True)
        (deep / "object").write_bytes(b"x")
        self.assertTrue(dr._remove_temp(folder))
        self.assertEqual([], list((self.root / "system-temp").iterdir()))
        self.assertTrue(dr._remove_temp(folder), "one already gone is gone")

    def test_a_temp_directory_in_use_is_left_whole_and_goes_once_it_is_let_go(self):
        folder = self._left(f"dispatch-x-{RUN}-S1-abcd_123")
        real, tries = os.rename, []

        def held(source, target):
            tries.append(source)
            if len(tries) < 3:
                raise PermissionError(13, "in use")
            real(source, target)

        with mock.patch.object(dr.os, "rename", held), mock.patch.object(dr.time, "sleep"):
            self.assertFalse(dr._remove_temp(folder, tries=1))
            self.assertTrue((folder / "deep" / "object").is_file())
            self.assertTrue(dr._remove_temp(folder))
        self.assertFalse(folder.exists())

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to rename a directory in use")
    def test_an_open_file_keeps_its_temp_directory_whole(self):
        folder = self._left(f"dispatch-x-{RUN}-S1-abcd_123")
        self._left(f"{folder.name}/other", inside="kept")
        with open(folder / "deep" / "object", "rb"):
            self.assertFalse(dr._remove_temp(folder, tries=1))
            self.assertTrue((folder / "other" / "deep" / "kept").is_file())

    def test_only_the_harnesss_own_old_folders_are_told_and_removed(self):
        ours = [self._left(name) for name in (
            f"dispatch-blueprint-admin-{RUN}-s12-abcd_123",
            "guard-root-abcd1234",
            "harness-shards-abcd1234",
            f"dispatch-x-{RUN}-S1-abcd_123.removing",
            "cbx-ps-py-mixed-abcd1234",
            "rootignore-abcd1234")]
        others = [self._left(name) for name in (
            "tmpabcd1234",
            "fixture-abcd1234",
            "h1egexuq.qmu",
            "guard-root-notes",
            "my-guard-root-abcd1234",
            "guard-root-WXYZ1234",
            "dispatch-notes-abcd1234",
            "pip-unpack-abcd1234")]
        young = self._left("guard-outside-abcd1234", days=6)
        # Old at its top, as a night's folder is while its executors write below it.
        busy = self._left("game-day-abcd1234", days=6)
        at = time.time() - 30 * 86400
        os.utime(busy, (at, at))
        (self.root / "system-temp" / "mutationrun-abcd1234").write_text("a file", encoding="utf-8")
        os.utime(self.root / "system-temp" / "mutationrun-abcd1234", (at, at))
        self.assertEqual(sorted(ours), [path for path, _ in dr.left_temp()])
        line = run_cli(["left-temp"])
        self.assertIn("Older runs left 6 temporary folders, 4 MB, unchanged for 7 days", line)
        self.assertIn("left-temp --remove`", line)
        self.assertTrue(all(path.is_dir() for path in ours), "telling removes nothing")
        self.assertIn("removed 6 temporary folders, 4 MB", run_cli(["left-temp", "--remove"]))
        self.assertEqual([], [path.name for path in ours if path.exists()])
        self.assertTrue(all(path.is_dir() for path in (*others, young, busy)))
        self.assertIn("older runs left no temporary folder", run_cli(["left-temp"]))

    def test_the_report_tells_what_older_runs_left_and_only_then(self):
        with mock.patch.object(dr, "left_temp", return_value=[(Path("guard-root-abcd1234"), 2_000_000)]):
            self.assertIn("Older runs left 1 temporary folder, 2 MB, unchanged for 7 days", dr.left_temp_line())
        self.assertIsNone(dr.left_temp_line())

    def test_the_owner_alone_removes_what_older_runs_left_and_no_young_one(self):
        folder = self._left("guard-root-abcd1234")
        with mock.patch.dict(os.environ, {dr.DISPATCHED: "1"}):
            self.assertIn("refused: a /dispatch executor removes no folder", run_cli(["left-temp", "--remove"]))
        self.assertIn("refused: --days takes at least one day", run_cli(["left-temp", "--remove", "--days", "0"]))
        self.assertTrue(folder.is_dir())
        with mock.patch.object(dr, "_remove_temp", return_value=False):
            said = run_cli(["left-temp", "--remove"])
        self.assertIn("removed 0 temporary folders", said)
        self.assertIn(f"kept {folder}", said)

    def test_a_process_inside_a_nights_folder_looks_above_it(self):
        night = Path(tempfile.gettempdir()).resolve() / "root" / f"dispatch-x-{RUN}-s1-abcd_123"
        with mock.patch.object(dr, "TEMP_ROOT", None), mock.patch.object(dr, "LEFT_NAME", re.compile(r"dispatch-x-.+")):
            for inside in (night, night / f"dispatch-x-{RUN}-S1-abcd_124", night / "a" / "b"):
                with self.subTest(inside=inside), mock.patch.object(tempfile, "tempdir", str(inside)):
                    self.assertEqual(night.parent, dr._machine_temp())

    def test_the_executor_temp_root_is_the_systems_and_outside_the_checkout_and_its_worktrees(self):
        # refresh-index.py's worker runs from it, and guard-git-argv.py's scratch checkouts are judged under it.
        with mock.patch.object(dr, "TEMP_ROOT", None):
            made = dr.executor_temp(".", RUN, "S1")
        self.addCleanup(os.rmdir, made)
        got = os.path.normcase(str(made))
        system = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
        self.assertTrue(got.startswith(system + os.sep), got)
        checkout = os.path.normcase(str(self.root.resolve()))
        self.assertFalse(got.startswith(checkout + os.sep), got)

    def test_run_refuses_an_executor_whose_temp_directory_cannot_be_made(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        blocker = Path("not-a-directory")
        blocker.write_text("a file where the temp root goes", encoding="utf-8")
        task_text()
        with mock.patch.object(dr, "TEMP_ROOT", str(blocker.resolve())), \
                mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "print('{}')"]):
            self.assertIn("refused: could not create the executor's temp directory", run_cli(["run", RUN, "S1"]))
        self.assertFalse((state_dir() / "S1.pid").exists())
        self.assertTrue((state_dir() / "S1.refused.json").is_file())

    def test_run_refuses_a_group_with_no_claude_or_already_handed_back(self):
        record(RUN, "S1", status="running")
        task_text()
        with mock.patch.object(dr, "CLAUDE_COMMAND", None), mock.patch.object(dr, "path_which", lambda _: None):
            self.assertIn("refused: no claude on PATH", run_cli(["run", RUN, "S1"]))
        record(RUN, "S1", status="handed-back")
        self.assertIn("refused: S1 is handed-back, not waiting for an executor", run_cli(["run", RUN, "S1"]))

    def test_run_refuses_a_live_executor_and_a_held_group(self):
        # Each refusal leaves the pid file and launches nothing: a launch would replace the pid with the child's.
        cases = (
            ({"status": "running"}, os.getpid(), "S1's executor is still running"),
            ({"status": "account"}, None, "S1 is held on the account until `resume` lifts it"),
            (
                {"status": "week", "resets_at": (NOW + timedelta(days=3650)).isoformat()},
                None,
                "S1 is held until the week resets"),
            ({"status": "week"}, None, "S1 is held until the week resets, at an unknown time"))
        for fields, pid, refusal in cases:
            with self.subTest(fields=fields):
                (state_dir() / "S1.pid").unlink(missing_ok=True)
                record(RUN, "S1", pid=pid, branch=BRANCH, worktree=WORKTREE, **fields)
                task_text()
                with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "print('{}')"]), \
                        mock.patch.object(dr.subprocess, "Popen", side_effect=AssertionError("launched")):
                    line = run_cli(["run", RUN, "S1"])
                self.assertIn(f"refused: {refusal}", line)
                self.assertEqual(pid is not None, (state_dir() / "S1.pid").exists())
                if pid is None:
                    # The runbook's `result --refused` after the exit 2 keeps the hold and the slot.
                    out = run_cli(["result", RUN, "S1", "--refused", line.strip()])
                    self.assertIn(f"S1: {fields['status']} - run refused", out)
                    self.assertEqual(fields["status"], group_state(RUN, "S1")["status"])

    def test_result_reads_a_held_refusal_over_an_unreadable_pid_and_a_reset_since_passed(self):
        # The earlier session's pid file is still there, since `run` refused before `_launch`; it is not read.
        line = "refused: S1 is held until the week resets"
        for fields, decision in (
            ({"status": "account"}, "account"),
            ({"status": "week", "resets_at": (NOW - timedelta(days=1)).isoformat()}, "relaunch")
        ):
            with self.subTest(fields=fields):
                record(RUN, "S1", branch=BRANCH, worktree=WORKTREE, **fields)
                (state_dir() / "S1.pid").write_text("not a pid\n", encoding="utf-8")
                out = run_cli(["result", RUN, "S1", "--refused", line])
                self.assertIn(f"S1: {decision} - run refused", out)
                self.assertEqual(fields["status"], group_state(RUN, "S1")["status"])

    def test_result_hands_back_a_week_that_ran_past_its_reset(self):
        # A passed reset lets `run` into `_launch`, so a refusal that is not the hold's may follow a session that ran.
        record(
            RUN,
            "S1",
            pid=1,
            branch=BRANCH,
            worktree=WORKTREE,
            status="week",
            resets_at=(NOW - timedelta(days=1)).isoformat())
        with mock.patch.object(dr, "alive", return_value=False):
            out = run_cli(["result", RUN, "S1", "--refused", "refused: could not write S1.session.json"])
        self.assertIn("S1: crash-hand-back", out)
        self.assertEqual("crash-hand-back", group_state(RUN, "S1")["status"])

    def test_run_launches_over_a_pid_file_it_cannot_read(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        task_text()
        (state_dir() / "S1.pid").write_text("not a pid\n", encoding="utf-8")
        with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "print('{}')"]):
            run_cli(["run", RUN, "S1"], open_source=lambda: {1682, 1683})
        self.assertTrue((state_dir() / "S1.session.json").is_file())


def cpu_sets(*cores, group=0):
    """SYSTEM_CPU_SET_INFORMATION records, one per thread, of cores given as (efficiency class, threads)."""
    made, number = b"", 0
    for speed, threads in cores:
        first = number
        for _ in range(threads):
            made += struct.pack("<IIIHBBBBB", 32, 0, 256 + number, group, number, first, 0, 0, speed).ljust(32, b"\0")
            number += 1
    return made


# Kept here, since `InRoot` puts a stand-in in its place.
FAST_CORES = dr.fast_cores
# An i9-12900HX: eight fast cores of two threads each, then eight slow ones.
HYBRID = cpu_sets(*[(1, 2)] * 8, *[(0, 1)] * 8)
MASK_NOW = """import ctypes
own, system = ctypes.c_size_t(), ctypes.c_size_t()
kernel = ctypes.WinDLL("kernel32")
kernel.GetCurrentProcess.restype = ctypes.c_void_p
kernel.GetProcessAffinityMask(ctypes.c_void_p(kernel.GetCurrentProcess()), ctypes.byref(own), ctypes.byref(system))
print(own.value)"""


def child_mask():
    """The affinity a process started now inherits."""
    done = subprocess.run([sys.executable, "-P", "-c", MASK_NOW], capture_output=True, encoding="utf-8", check=True)
    return int(done.stdout)


class ShareTests(InRoot):
    """What part of the processors an executor's tools are given (docs/commands/dispatch.md, *A share of the
    processors*)."""

    def share(self, processors, held, seats=None, pairs=3):
        """The three variables a launch gives, on `processors` of which the executor may run on `held`."""
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        state = dr.load_state(state_dir())
        dr.save_state(state_dir(), {**state, "pairs": pairs})
        (state_dir() / "S1.pid").unlink(missing_ok=True)
        given = {"DOTNET_PROCESSOR_COUNT": "99", "VITEST_MAX_WORKERS": "99", "HARNESS_PROCESSORS": "99"}
        with mock.patch.dict(os.environ, given), mock.patch.object(dr.os, "cpu_count", return_value=processors), \
                mock.patch.object(dr, "held_processors", return_value=held):
            os.environ.pop("HARNESS_SEATS_FILE", None)
            if seats is not None:
                os.environ["HARNESS_SEATS_FILE"] = str(seats)
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertIsNone(seen["seats"], "an executor starts no night")
        return seen["share"]

    def all_at(self, share):
        return dict.fromkeys(("HARNESS_PROCESSORS", "DOTNET_PROCESSOR_COUNT", "VITEST_MAX_WORKERS"), share)

    def test_the_share_is_the_processors_over_the_seats_and_no_less_than_two(self):
        for seats, processors, held, expected in (
            (1, 24, 24, 24),
            (4, 24, 24, 6),
            (8, 24, 24, 3),
            (12, 24, 24, 2),
            (4, 4, 4, 2),
            (8, 2, 2, 2),
            (4, 1, 1, 1),
            # Held to eight by the fast cores, which .NET would no longer count once it is given a number.
            (1, 24, 8, 8),
            (4, 24, 8, 6)
        ):
            with self.subTest(seats=seats, processors=processors, held=held):
                self.assertEqual(expected, dr.processor_share(seats, processors, held))

    def test_a_launch_gives_every_tool_the_nights_share_over_what_it_inherited(self):
        # In decimal: .NET read `10` as ten and passed over `C` and `0x10`.
        self.assertEqual(self.all_at("12"), self.share(24, 24, pairs=2))

    def test_a_conducted_night_shares_by_the_runs_seats_as_they_are_at_the_launch(self):
        seats = self.root / "conduct.json"
        for pairs, expected in ((4, "6"), (8, "3")):
            seats.write_text(json.dumps({"pairs": pairs}), encoding="utf-8")
            with self.subTest(pairs=pairs):
                self.assertEqual(self.all_at(expected), self.share(24, 24, seats, pairs=1))

    def test_a_share_that_cannot_be_read_leaves_no_temp_directory(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        with mock.patch.object(dr, "share_environment", side_effect=dr.Refusal("no state")) as asked, \
                self.assertRaises(AssertionError, msg="`run` exits non-zero"):
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
        asked.assert_called_once()
        self.assertEqual([], [path.name for path in (self.root / "system-temp").glob("*")])

    def test_seats_that_cannot_be_read_leave_the_nights_own(self):
        seats = self.root / "conduct.json"
        for text in (None, "{", "[]", '{"pairs": 0}', '{"pairs": "4"}', "{}"):
            if text is not None:
                seats.write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertEqual(self.all_at("8"), self.share(24, 24, seats))

    def test_the_processors_held_are_the_affinitys(self):
        code = (f"import sys\nsys.path.insert(0, {str(Path(dr.__file__).parent)!r})\n"
                "import dispatch_run as dr\nprint(dr.held_processors())")
        if hasattr(os, "sched_getaffinity"):
            hold = f"import os\nos.sched_setaffinity(0, {{{min(os.sched_getaffinity(0))}}})\n"
        elif os.name == "nt":
            hold = ("import ctypes\nk = ctypes.WinDLL('kernel32')\nk.GetCurrentProcess.restype = ctypes.c_void_p\n"
                    "k.SetProcessAffinityMask.argtypes = (ctypes.c_void_p, ctypes.c_size_t)\n"
                    "own, whole = ctypes.c_size_t(), ctypes.c_size_t()\n"
                    "k.GetProcessAffinityMask.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)\n"
                    "k.GetProcessAffinityMask(k.GetCurrentProcess(), ctypes.byref(own), ctypes.byref(whole))\n"
                    "assert k.SetProcessAffinityMask(k.GetCurrentProcess(), own.value & -own.value)\n")
        else:
            self.assertEqual(os.cpu_count(), dr.held_processors())
            return
        ran = subprocess.run(
            [sys.executable, "-P", "-c", hold + code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60)
        self.assertEqual("1", ran.stdout.strip(), ran.stderr)

    def test_a_session_no_dispatcher_started_is_given_nothing(self):
        # Only the executor's own environment carries the names: not the dispatcher's, and not a state with no seats.
        with mock.patch.dict(os.environ):
            for name in (dr.SHARE_ENV, *dr.SHARE_TOOLS, dr.SEATS_ENV):
                os.environ.pop(name, None)
            before = dict(os.environ)
            run_fake_claude(stdout=json.dumps(SUCCESS).encode("utf-8"))
            self.assertEqual(before, dict(os.environ))
            self.assertEqual({}, dr.share_environment({}))


class FastCoreTests(InRoot):
    """The slots are the machine's, so each case names its own and holds none a night could want."""

    def setUp(self):
        super().setUp()
        for name, value in (
            ("fast_cores", FAST_CORES),
            ("FAST_SLOTS", 2),
            ("FAST_SLOT_NAME", f"Local\\test-{uuid.uuid4()}-{{}}")
        ):
            patch = mock.patch.object(dr, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_masks_are_four_fast_cores_each_and_only_a_hybrid_with_eight_has_them(self):
        self.assertEqual([0xFF, 0xFF00], dr._fast_masks(HYBRID))
        # Slow cores numbered first, and fast ones of one thread each.
        self.assertEqual([0xF0, 0xF00], dr._fast_masks(cpu_sets(*[(0, 1)] * 4, *[(1, 1)] * 8)))
        for name, sets in (
            ("one class", cpu_sets(*[(0, 2)] * 16)),
            ("nothing read", b""),
            ("few fast cores", cpu_sets(*[(1, 2)] * 6, *[(0, 1)] * 8)),
            ("a second group", cpu_sets(*[(1, 2)] * 8, *[(0, 1)] * 8, group=1))
        ):
            with self.subTest(name):
                self.assertEqual([], dr._fast_masks(sets))

    def hold(self, name):
        """What lets go of the slot `name`, taken here."""
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.CreateMutexW.restype = ctypes.c_void_p
        kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = kernel.CreateMutexW(None, False, name)
        self.assertTrue(handle)
        return lambda: kernel.CloseHandle(handle)

    @unittest.skipUnless(os.name == "nt", "the counters are Windows'")
    def test_the_heat_is_a_reading_or_an_error_and_never_a_guess(self):
        # A runner may have no thermal zone, which is the unread case itself.
        with mock.patch.object(dr, "HEAT_PAUSE", 0.2):
            try:
                heat, clock = dr._heat()
            except OSError as error:
                self.assertTrue(str(error))
                return
        self.assertLess(-274, heat)
        self.assertLess(heat, 130)
        self.assertLess(0, clock)

    @unittest.skipUnless(os.name == "nt", "affinity by slot is Windows'")
    def test_a_slot_is_held_once_inherited_and_free_again(self):
        whole = child_mask()
        lowest = whole & -whole
        with mock.patch.object(dr, "_fast_masks", lambda sets: [lowest, lowest]):
            with dr.fast_cores() as (first, said):
                if not first:
                    self.skipTest("this suite is itself held to fewer cores")
                self.assertEqual((lowest, lowest), (first, child_mask()))
                self.assertIn("the first fast set", said)
                # Held to fewer cores already, as a night cooled down is: no slot is taken and nothing is moved.
                with dr.fast_cores() as (nested, said):
                    self.assertEqual((0, lowest), (nested, child_mask()))
                    self.assertIn("already held to fewer cores", said)
            self.assertEqual(whole, child_mask())
            with dr.fast_cores() as (again, _):
                self.assertEqual(lowest, again)

    @unittest.skipUnless(os.name == "nt", "affinity by slot is Windows'")
    def test_a_full_first_set_gives_the_second_by_the_heat_until_a_holder_dies(self):
        whole = child_mask()
        lowest = whole & -whole
        second = (whole ^ lowest) & -(whole ^ lowest)
        holder = "\n".join((
            "import sys",
            "import dispatch_run as dr",
            f"dr.FAST_SLOTS, dr.FAST_SLOT_NAME = 2, {dr.FAST_SLOT_NAME!r}",
            f"dr._fast_masks = lambda sets: [{lowest}, {second}]",
            "with dr.fast_cores() as (mask, _):",
            "    print(mask, flush=True)",
            "    sys.stdin.read()"))
        # Each a `run` of its own, as two nights' are, killed rather than ended.
        holders = [subprocess.Popen(
            [sys.executable, "-P", "-c", holder],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            encoding="utf-8",
            env={**os.environ, "PYTHONPATH": str(Path(dr.__file__).parent)})
                   for _ in range(2)]
        try:
            masks = [int(child.stdout.readline()) for child in holders]
            if 0 in masks:
                self.skipTest("this suite is itself held to fewer cores")
            with mock.patch.object(dr, "_fast_masks", lambda sets: [lowest, second]), \
                    mock.patch.object(dr, "_heat") as heat:
                for name, read, given in (
                    ("cool", (67, 100), second),
                    ("hot", (67.5, 98), 0),
                    ("boost on", (50, 125), 0),
                    ("no sensor", (-273.15, 98), 0),
                    ("unread", OSError("PDH error 0xc0000bb8"), 0)
                ):
                    heat.side_effect = [read]
                    with self.subTest(name), dr.fast_cores() as (third, said):
                        self.assertEqual((given, given or whole), (third, child_mask()))
                        self.assertIn("the second fast set" if given else "the first is full", said)
                        self.assertEqual(name in ("no sensor", "unread"), "temperature is unread" in said)
                heat.reset_mock()
                with contextlib.ExitStack() as held:
                    for number in (2, 3):
                        held.callback(self.hold(dr.FAST_SLOT_NAME.format(number)))
                    with dr.fast_cores() as (none, said):
                        self.assertEqual((0, whole), (none, child_mask()))
                        self.assertIn("every slot of both is held", said)
                holders[0].kill()
                holders[0].wait()
                with dr.fast_cores() as (freed, _):
                    self.assertEqual(lowest, freed)
                # Neither a full machine nor the first set asks for the heat.
                heat.assert_not_called()
        finally:
            for child in holders:
                child.kill()
                child.communicate()

    @unittest.skipUnless(os.name == "nt", "affinity by slot is Windows'")
    def test_run_starts_its_executor_on_the_cores_it_took(self):
        whole = child_mask()
        lowest = whole & -whole
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        task_text()
        with mock.patch.object(dr, "_fast_masks", lambda sets: [lowest, lowest]), dr.fast_cores() as (free, _):
            pass
        if not free:
            self.skipTest("this suite is itself held to fewer cores")
        with mock.patch.object(dr, "_fast_masks", lambda sets: [lowest, lowest]), \
                mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", MASK_NOW]):
            log = run_cli(["run", RUN, "S1"], open_source=lambda: {1682, 1683})
        session = json.loads((state_dir() / "S1.session.json").read_text(encoding="utf-8"))
        self.assertEqual(str(lowest), session["stdout"].strip())
        self.assertIn("the first fast set", session["cores"])
        self.assertIn(f"cores: {session['cores']}", log)
        self.assertEqual(whole, child_mask())


class ResultTests(unittest.TestCase):
    def check(self, data):
        return dr.validate_result(data, "S1", [1682, 1683])

    def test_a_merged_result_needs_a_pr_and_a_whole_oid(self):
        got = self.check(MERGED_S1)
        self.assertIsInstance(got, dr.Result)
        self.assertEqual((1690, OID, (1701,)), (got.pr, got.merge_oid, got.filed))
        for change in (
            {"pr": None},
            {"pr": 0},
            {"pr": True},
            {"pr": "1690"},
            {"merge_oid": None},
            {"merge_oid": OID[:9]},
            {"merge_oid": OID.upper()},
            {"merge_oid": OID + "0"},
            {"review_end": None}
        ):
            with self.subTest(change=change):
                self.assertIsInstance(self.check({**MERGED_S1, **change}), dr.Invalid)

    def test_a_title_is_null_or_text(self):
        # A relaunch that step 0 ended on a merged PR did not open it, so it may not know the title.
        self.assertEqual(MERGED_S1["title"], self.check(MERGED_S1).title)
        self.assertIsInstance(self.check({**MERGED_S1, "title": None}), dr.Result)
        for bad in ("", "   ", 7, ["a title"]):
            with self.subTest(title=bad):
                self.assertEqual("title is neither null nor text", self.check({**MERGED_S1, "title": bad}).why)

    def test_a_relaunch_onto_a_merged_branch_has_no_review_to_end(self):
        # /ship's step 0 ends a relaunch whose PR already merged before any round runs.
        relaunch = {**MERGED_S1, "rounds": [], "review_end": None}
        self.assertIsInstance(self.check(relaunch), dr.Result)
        self.assertIsInstance(
            self.check({**relaunch, "rounds": MERGED_S1["rounds"]}),
            dr.Invalid,
            "a review that ran has an end")

    def test_a_hand_back_or_stop_needs_a_reason(self):
        self.assertIsInstance(self.check(HANDED_S1), dr.Result)
        self.assertIsInstance(self.check({**HANDED_S1, "outcome": "stopped", "review_end": "ceiling"}), dr.Result)
        for outcome in ("handed-back", "stopped"):
            for reason in (None, "", "   ", 7):
                with self.subTest(outcome=outcome, reason=reason):
                    self.assertIsInstance(self.check({**HANDED_S1, "outcome": outcome, "reason": reason}), dr.Invalid)

    def test_each_round_is_full_or_recheck_with_three_counts(self):
        good = {"kind": "recheck", "raised": 0, "fixed": 0, "refused": 0}
        self.assertIsInstance(self.check({**MERGED_S1, "rounds": [good]}), dr.Result)
        self.assertIsInstance(self.check({**HANDED_S1, "rounds": []}), dr.Result)
        for bad in (
            {**good, "kind": "partial"},
            {k: v for k, v in good.items() if k != "refused"},
            {**good, "raised": -1},
            {**good, "fixed": True},
            {**good, "fixed": 1.0},
            {**good, "extra": 1},
            "full"
        ):
            with self.subTest(bad=bad):
                self.assertIsInstance(self.check({**MERGED_S1, "rounds": [bad]}), dr.Invalid)
        for field, value in (
            ("rounds", {}),
            ("filed", [0]),
            ("filed", ["1701"]),
            ("filed", ["o/shop#3"]),
            ("filed", ["shop#0"]),
            ("decisions", [3]),
            ("workspace", {"worktree": WORKTREE}),
            ("workspace", {"worktree": 1, "removed": False})
        ):
            with self.subTest(field=field, value=value):
                self.assertIsInstance(self.check({**MERGED_S1, field: value}), dr.Invalid)

    def test_an_issue_filed_in_a_sibling_is_named_with_its_repository(self):
        got = self.check({**MERGED_S1, "filed": [1701, "blueprint-admin#1238"]})
        self.assertEqual((1701, "blueprint-admin#1238"), got.filed)
        self.assertEqual("#1701, blueprint-admin#1238", dr._issues_text(list(got.filed)))
        # The night's own reading, `placed` from a run resumed included, keeps it, and no hold takes it for a number.
        state = {"placed": ["blueprint-admin#9"], "groups": {"S1": {"filed": list(got.filed)}}}
        self.assertEqual(
            [1701, "blueprint-admin#1238", "blueprint-admin#9"],
            dr._filed_overnight(state, state["groups"]))
        self.assertEqual({}, dr.filing_holds(state, {1238: None}))

    def test_an_outcome_or_review_end_outside_the_spec_is_invalid(self):
        for change in ({"outcome": "landed"}, {"outcome": None}, {"review_end": "tired"}, {"review_end": "Clean"}):
            with self.subTest(change=change):
                self.assertIsInstance(self.check({**MERGED_S1, **change}), dr.Invalid)
        for review_end in dr.REVIEW_ENDS:
            self.assertIsInstance(self.check({**MERGED_S1, "review_end": review_end}), dr.Result)

    def test_a_missing_or_unparsable_file_is_no_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "S1.json"
            self.assertIsNone(dr.load_result(path, "S1", [1682, 1683]))
            for text in (b"{not json", b"\xff\xfe", b"[]", b"null"):
                path.write_bytes(text)
                got = dr.load_result(path, "S1", [1682, 1683])
                self.assertIsInstance(got, dr.Invalid, text)
                self.assertEqual("relaunch", dr.classify(end(exit_code=0), got, 0, NOW))
            path.write_text(json.dumps(MERGED_S1), encoding="utf-8")
            self.assertIsInstance(dr.load_result(path, "S1", [1682, 1683]), dr.Result)
        self.assertEqual("relaunch", dr.classify(end(exit_code=1, is_error=True), None, 0, NOW))

    def test_a_link_a_fifo_or_an_oversized_file_is_refused_unread(self):
        # The executor writes these files; a link would copy what it points at, a FIFO hang the read, a huge file fill
        # memory, so each is refused before or while it is opened, never read through.
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside.json"
            outside.write_text(json.dumps(MERGED_S1), encoding="utf-8")
            link = Path(tmp) / "S1.json"
            try:
                os.symlink(outside, link)
            except (OSError, NotImplementedError) as refused:
                skip_only_without_links(refused, "symbolic link")
            got = dr.load_result(link, "S1", [1682, 1683])
            self.assertIsInstance(got, dr.Invalid)
            self.assertIn("is a link", got.why)
            for read in (dr._sha256, dr._bounded_text):
                with self.subTest(read=read.__name__), self.assertRaisesRegex(db.Refusal, "is a link"):
                    read(link)
            big = Path(tmp) / "big.json"
            big.write_bytes(b" " * (dr.RESULT_CAP + 1))
            self.assertEqual(dr.Invalid(f"larger than {dr.RESULT_CAP} bytes"), dr.load_result(big, "S1", [1682]))
            for read in (dr._sha256, dr._bounded_text):
                with self.subTest(read=read.__name__), self.assertRaisesRegex(db.Refusal, "larger than"):
                    read(big)
            if hasattr(os, "mkfifo"):
                fifo = Path(tmp) / "fifo.json"
                os.mkfifo(fifo)
                got = dr.load_result(fifo, "S1", [1682, 1683])
                self.assertEqual(dr.Invalid("fifo.json is not a regular file"), got)
                for read in (dr._sha256, dr._bounded_text):
                    with self.subTest(read=read.__name__), self.assertRaisesRegex(db.Refusal, "not a regular file"):
                        read(fifo)

    def test_a_result_for_another_group_is_no_result(self):
        for change in ({"group": "S2"}, {"issues": [1682]}, {"verdict": "merged"}):
            with self.subTest(change=change):
                got = dr.validate_result({**MERGED_S1, **change}, "S1", [1682, 1683])
                self.assertIsInstance(got, dr.Invalid)
        for change in ({"issues": [1683, 1682]},):
            self.assertIsInstance(self.check({**MERGED_S1, **change}), dr.Result)
        for change in ({"issues": [1682, 1682]}, {"issues": [1682, 1683, 1684]}, {"issues": "1682+1683"}):
            self.assertIsInstance(self.check({**MERGED_S1, **change}), dr.Invalid)
        missing = {k: v for k, v in MERGED_S1.items() if k != "decisions"}
        self.assertIsInstance(self.check(missing), dr.Invalid)
        self.assertIsInstance(self.check([MERGED_S1]), dr.Invalid)


class ClassifyTests(InRoot):
    def result(self, data=MERGED_S1):
        return dr.validate_result(data, "S1", [1682, 1683])

    def test_merged_is_claimed_and_awaits_verification(self):
        self.assertEqual("merged-claimed", dr.classify(end(), self.result(), 0, NOW))
        # A valid result wins over the exit: the session may die after writing it.
        self.assertEqual("merged-claimed", dr.classify(end(exit_code=1, is_error=True), self.result(), 1, NOW))

    def test_handed_back_and_stopped_are_never_relaunched(self):
        self.assertEqual("handed-back", dr.classify(end(), self.result(HANDED_S1), 0, NOW))
        stopped = self.result({**HANDED_S1, "outcome": "stopped"})
        self.assertEqual("stopped", dr.classify(end(exit_code=1, is_error=True), stopped, 0, NOW))
        limited = end(is_error=True, rate_limited=True, resets_at=NOW + timedelta(hours=1))
        self.assertEqual("stopped", dr.classify(limited, stopped, 0, NOW))

    def test_a_limit_resetting_within_five_hours_is_the_window(self):
        for later in (timedelta(hours=1), timedelta(hours=5, minutes=10), timedelta(minutes=-30)):
            with self.subTest(later=later):
                limited = end(exit_code=1, is_error=True, rate_limited=True, resets_at=NOW + later)
                self.assertEqual("window", dr.classify(limited, None, 1, NOW))
        got = dr.session_end({"exit": 1, "stdout": json.dumps(LIMIT_429), "stderr": "", "ended": NOW.isoformat()})
        self.assertEqual(
            (True, True, datetime(2026, 11, 2, 1, 30, tzinfo=timezone.utc)),
            (got.is_error, got.rate_limited, got.resets_at))
        self.assertEqual("window", dr.classify(got, None, 0, NOW))

    def test_a_limit_resetting_later_is_the_week(self):
        for later in (timedelta(hours=5, minutes=11), timedelta(days=3)):
            limited = end(exit_code=1, is_error=True, rate_limited=True, resets_at=NOW + later)
            self.assertEqual("week", dr.classify(limited, None, 0, NOW))
        text = "API Error: rate_limit_error; weekly limit reached; resets 2026-11-05 09:00:00+00:00"
        got = dr.session_end({"exit": 1, "stdout": "", "stderr": text, "ended": NOW.isoformat()})
        self.assertEqual(datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc), got.resets_at)
        self.assertEqual("week", dr.classify(got, None, 0, NOW))

    def test_an_account_the_api_refused_before_any_work_ends_the_night_and_is_no_crash(self):
        # Run 20261114-081919 read this as `relaunch`, then `crash-hand-back`, and sent sync-497 back for it.
        for status in (400, 401):
            with self.subTest(status=status):
                got = dr.session_end({
                    "exit": 1,
                    "stdout": json.dumps({**NO_CREDIT, "api_error_status": status}),
                    "stderr": "",
                    "ended": NOW.isoformat()})
                self.assertEqual(f"{status} invalid_request_error: Credit balance is too low", got.account_refused)
                for crashes in (0, 1):
                    self.assertEqual("account", dr.classify(got, None, crashes, NOW))
        self.assertEqual(
            "the API refused the account: 400 invalid_request_error: Credit balance is too low",
            dr._reason("account", dr.session_end({"exit": 1, "stdout": json.dumps(NO_CREDIT)}), None))

    def test_an_api_error_that_did_work_or_is_not_the_accounts_is_still_a_crash(self):
        for changed in (
            {"num_turns": 2},
            {"num_turns": True},
            {"num_turns": None},
            {"api_error_status": 500},
            {"api_error_status": "400"},
            {"terminal_reason": "error"},
            {"api_error_status": 429}
        ):
            with self.subTest(changed=changed):
                got = dr.session_end({"exit": 1, "stdout": json.dumps({**NO_CREDIT, **changed}), "stderr": ""})
                self.assertIsNone(got.account_refused)
                self.assertIn(dr.classify(got, None, 0, NOW), ("relaunch", "window", "week"))
        # A session that says it did not fail and exited 0 is no refusal, whatever else its envelope carries.
        got = dr.session_end({"exit": 0, "stdout": json.dumps({**NO_CREDIT, "is_error": False}), "stderr": ""})
        self.assertIsNone(got.account_refused)
        # A result the session wrote is its outcome, whatever the envelope says.
        got = dr.session_end({"exit": 1, "stdout": json.dumps(NO_CREDIT), "stderr": ""})
        self.assertEqual("handed-back", dr.classify(got, self.result(HANDED_S1), 0, NOW))

    def test_a_crash_relaunches_once_and_a_second_hands_back(self):
        crashed = dr.session_end({"exit": 3221225786, "stdout": "", "stderr": "Error: socket hang up"})
        self.assertEqual((True, False), (crashed.is_error, crashed.rate_limited))
        self.assertEqual("relaunch", dr.classify(crashed, None, 0, NOW))
        self.assertEqual("crash-hand-back", dr.classify(crashed, None, 1, NOW))
        # A clean exit with no result is still a crash: the result is the only success.
        self.assertEqual(
            "relaunch",
            dr.classify(dr.session_end({"exit": 0, "stdout": json.dumps(SUCCESS)}), None, 0, NOW))

    def test_an_invalid_result_counts_as_a_crash(self):
        bad = self.result({**MERGED_S1, "group": "S2"})
        self.assertEqual("relaunch", dr.classify(end(), bad, 0, NOW))
        self.assertEqual("crash-hand-back", dr.classify(end(), bad, 1, NOW))

    def test_a_denial_with_no_result_is_a_hand_back(self):
        # 2026-11-01-dispatch-spike.md, Prompts: a call the auto classifier refuses is a hand-back, never a
        # widened grant at night.
        denied = {
            **SUCCESS,
            "is_error": True,
            "subtype": "error_during_execution",
            "permission_denials": [{"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {}}]}
        got = dr.session_end({"exit": 1, "stdout": json.dumps(denied), "stderr": ""})
        self.assertEqual(["Bash"], got.denials)
        self.assertEqual("handed-back", dr.classify(got, None, 0, NOW))

    def test_session_output_is_read_as_utf8_and_a_limit_it_names_is_a_crash(self):
        raw = run_fake_claude(
            stdout="Usage limit reached — "
            "лимит".encode("utf-8"),
            code=1)
        end = dr.session_end(raw)
        self.assertIn("—", raw["stdout"])
        # Nothing in stdout with no envelope says who wrote it, so it names no limit.
        self.assertFalse(end.rate_limited)
        self.assertIsNone(end.resets_at)
        self.assertEqual("relaunch", dr.classify(end, None, 0, NOW))
        self.assertEqual("crash-hand-back", dr.classify(end, None, 1, NOW))

    def spent(self, **fields):
        envelope = {key: value for key, value in {**SUCCESS, **fields}.items() if value is not ABSENT}
        return dr.session_end({"exit": 0, "stdout": json.dumps(envelope), "stderr": ""})

    def test_a_sessions_tokens_are_modelUsage_summed_over_its_models_not_its_last_turn(self):
        ok = self.spent()
        self.assertEqual(1662280, sum(ok.usage.values()))
        self.assertEqual("modelUsage", ok.usage_source)
        self.assertEqual(1.886, ok.cost_usd)
        self.assertEqual(
            {
                "input_tokens": 14,
                "cache_creation_input_tokens": 50297,
                "cache_read_input_tokens": 212506,
                "output_tokens": 3868},
            ok.usage_models["claude-opus-5-5"])
        self.assertEqual(1395595, sum(ok.usage_models["claude-sonnet-5-5"].values()))

    def test_usage_is_read_only_for_an_envelope_with_no_model_counts(self):
        for name, listed in (
            ("absent", ABSENT),
            ("not a dict", [1]),
            ("empty", {}),
            ("no entry a dict", {"m": 3}),
            ("no count in an entry", {"m": {"costUSD": 1.5, "inputTokens": "9"}})
        ):
            with self.subTest(name):
                ok = self.spent(modelUsage=listed)
                self.assertEqual({k: USAGE[k] for k in dr.TOKEN_KEYS}, ok.usage)
                self.assertEqual("usage", ok.usage_source)
                self.assertEqual({}, ok.usage_models)
        bare = self.spent(modelUsage=ABSENT, usage=ABSENT)
        self.assertEqual(({}, None), (bare.usage, bare.usage_source))

    def test_a_usage_of_zeros_is_no_source(self):
        zero = {key: 0 for key in dr.TOKEN_KEYS}
        ok = self.spent(modelUsage={}, usage=zero)
        self.assertEqual((zero, None), (ok.usage, ok.usage_source))

    def test_a_model_keeps_the_counts_it_has_and_a_malformed_one_is_not_summed(self):
        ok = self.spent(modelUsage={
            "a": {"inputTokens": 5, "outputTokens": True, "cacheReadInputTokens": -1},
            "b": {"inputTokens": 7, "outputTokens": 2},
            "c": "not counts"})
        self.assertEqual({"input_tokens": 12, "output_tokens": 2}, ok.usage)
        self.assertEqual({"a": {"input_tokens": 5}, "b": {"input_tokens": 7, "output_tokens": 2}}, ok.usage_models)

    def test_only_a_plain_finite_dollar_figure_is_a_cost(self):
        for value in (ABSENT, None, "1.5", True, -0.5, 10 ** 400):
            with self.subTest(value=value):
                self.assertIsNone(self.spent(total_cost_usd=value).cost_usd)
        for text in ("NaN", "Infinity"):
            with self.subTest(text=text):
                raw = json.dumps(SUCCESS).replace('"total_cost_usd": 1.886', f'"total_cost_usd": {text}')
                self.assertIn(text, raw)
                self.assertIsNone(dr.session_end({"exit": 0, "stdout": raw, "stderr": ""}).cost_usd)
        self.assertEqual(0.0, self.spent(total_cost_usd=0).cost_usd)

    def test_the_envelope_is_read_by_its_structured_fields_first(self):
        ok = dr.session_end({"exit": 0, "stdout": json.dumps(SUCCESS), "stderr": ""})
        self.assertEqual((False, False, None), (ok.is_error, ok.rate_limited, ok.resets_at))
        self.assertEqual(SESSION_USAGE, ok.usage)
        self.assertEqual(SUCCESS["session_id"], ok.session_id)
        kind = dr.session_end({"exit": 1, "stdout": json.dumps(LIMIT_KIND), "stderr": ""})
        self.assertTrue(kind.rate_limited)
        self.assertIsNone(kind.resets_at)
        on_stderr = dr.session_end({"exit": 1, "stdout": "", "stderr": "error kind=rate_limit_error"})
        self.assertTrue(on_stderr.rate_limited)
        epoch = {**LIMIT_KIND, "error": {"type": "rate_limit", "resetsAt": int(NOW.timestamp()) + 3600}}
        self.assertEqual(NOW + timedelta(hours=1), dr.session_end({"exit": 1, "stdout": json.dumps(epoch)}).resets_at)

    def test_a_clock_reset_is_the_next_such_time_after_the_session_ended(self):
        for text in ("rate_limit_error: usage limit reached. Resets 11pm", "rate_limit_error; resets at 23:00"):
            with self.subTest(text=text):
                got = dr.session_end({"exit": 1, "stderr": text, "ended": NOW.isoformat()})
                local = got.resets_at.astimezone()
                self.assertEqual((23, 0), (local.hour, local.minute))
                self.assertTrue(NOW < got.resets_at <= NOW + timedelta(days=1))
        vague = dr.session_end({"exit": 1, "stderr": "rate_limit_error; resets in 5", "ended": NOW.isoformat()})
        self.assertIsNone(vague.resets_at)

    def test_a_date_away_from_a_reset_phrase_is_not_the_reset(self):
        text = "rate_limit_error. The deploy freeze lifts 2026-11-03T00:00:00Z; see the 2026-11-04 09:00 notes."
        got = dr.session_end({"exit": 1, "stderr": text, "ended": NOW.isoformat()})
        self.assertEqual((True, None), (got.rate_limited, got.resets_at))
        self.assertEqual("relaunch", dr.classify(got, None, 0, NOW))
        # "resets" alone is no limit: a crash that mentions a cache reset stays a crash.
        crash = dr.session_end({"exit": 1, "stderr": "Error: the cache resets 2026-11-03T00:00:00Z, then failed"})
        self.assertEqual((False, None), (crash.rate_limited, crash.resets_at))

    def test_a_limit_the_executor_writes_is_a_crash_the_cap_counts(self):
        # Its closing text, or stdout with no envelope, names a limit and a reset minutes away: read, that would
        # be a window, which the crash cap never counts, so the session would relaunch all night.
        soon = (NOW + timedelta(minutes=5)).isoformat()
        written = {
            **SUCCESS,
            "subtype": "error_during_execution",
            "is_error": True,
            "result": f"Claude usage limit reached; rate_limit_error. Your limit resets at {soon}."}
        for stdout in (json.dumps(written), written["result"]):
            with self.subTest(stdout=stdout[:20]):
                got = dr.session_end({"exit": 1, "stdout": stdout, "stderr": "", "ended": NOW.isoformat()})
                self.assertEqual((True, False, None), (got.is_error, got.rate_limited, got.resets_at))
                self.assertEqual("relaunch", dr.classify(got, None, 0, NOW))
                self.assertEqual("crash-hand-back", dr.classify(got, None, 1, NOW))

    def test_a_refused_sessions_notice_gives_the_reset_no_field_gives(self):
        # The API's refusal ends the session, so the result is the CLI's notice; read only once a field says so.
        notice = {**LIMIT_429, "result": "You've hit your limit · resets 2026-11-02T01:30:00Z"}
        del notice["resetsAt"]
        got = dr.session_end({"exit": 1, "stdout": json.dumps(notice), "stderr": "", "ended": NOW.isoformat()})
        self.assertEqual((True, datetime(2026, 11, 2, 1, 30, tzinfo=timezone.utc)), (got.rate_limited, got.resets_at))
        self.assertEqual("window", dr.classify(got, None, 0, NOW))
        # The same notice beside a limit read only from stderr gives nothing: no field says the session was refused.
        unproven = {**notice, "api_error_status": None}
        got = dr.session_end({
            "exit": 1,
            "stdout": json.dumps(unproven),
            "stderr": "rate_limit_error",
            "ended": NOW.isoformat()})
        self.assertEqual((True, None), (got.rate_limited, got.resets_at))

    def test_a_refused_calls_input_names_no_limit(self):
        # A refused call's input is the executor's: a kind and a reset inside it are not the CLI's.
        steered = {
            **SUCCESS,
            "subtype": "error_during_execution",
            "is_error": True,
            "permission_denials": [
                {
                    "tool_name": "Bash",
                    "tool_use_id": "t1",
                    "tool_input": {"type": "rate_limit_error", "resetsAt": (NOW + timedelta(minutes=5)).isoformat()}}]}
        got = dr.session_end({"exit": 1, "stdout": json.dumps(steered), "stderr": "", "ended": NOW.isoformat()})
        self.assertEqual((False, None), (got.rate_limited, got.resets_at))
        self.assertEqual("handed-back", dr.classify(got, None, 0, NOW))


class ResultCommandTests(InRoot):
    def absorb(self, data, envelope=SUCCESS, code=0, crashes=0, in_run_directory=None, session=None, **fields):
        record(RUN, "S1", **{"status": "running", "branch": BRANCH, "worktree": WORKTREE, "crashes": crashes, **fields})
        # Each call stands for a launch and its session, and a launch removes what the session before it left here.
        copy = state_dir() / "S1.json"
        copy.unlink(missing_ok=True)
        if in_run_directory is not None:
            copy.write_text(
                in_run_directory if isinstance(in_run_directory, str) else json.dumps(in_run_directory),
                encoding="utf-8")
        target = Path(WORKTREE) / "artifacts" / "dispatch" / RUN / "S1.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        if data is None:
            target.unlink(missing_ok=True)
        else:
            target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        stdout = envelope if isinstance(envelope, str) else json.dumps(envelope)
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {
                    "exit": code,
                    "started": NOW.isoformat(),
                    "ended": NOW.isoformat(),
                    "stdout": stdout,
                    "stderr": "",
                    **(session or {})}),
            encoding="utf-8")
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(["result", RUN, "S1"]).splitlines()

    def test_an_executor_run_ended_past_its_final_turn_is_read_as_its_result_with_the_linger_decided(self):
        # A2 of run 20261210-062754 merged, wrote its result and stayed alive with nothing on stdout.
        lingered = {"lingered": "it stayed alive 61 s after its final turn's Stop hooks ran and its result was written"}
        self.assertEqual(
            "S1: merged-claimed pr #1690",
            self.absorb(MERGED_S1, envelope="", code=1, session=lingered)[0])
        decided = group_state(RUN, "S1")["decisions"]
        self.assertEqual(MERGED_S1["decisions"], decided[:-1])
        self.assertEqual(f"{dr.LINGERED}: {lingered['lingered']}", decided[-1])

    def test_an_executor_run_ended_for_its_hangs_is_a_crash_that_says_so(self):
        hang = {
            "tool": "Bash",
            "command": "pytest",
            "seconds": 2400,
            "processes": 2,
            "ended": NOW.isoformat(),
            "told": False,
            "followed": "the executor was ended: its commands hung 3 times"}
        ended = {"ended_hung": "its commands hung 3 times", "hangs": [hang]}
        self.assertEqual(
            "S1: relaunch - run ended it: its commands hung 3 times",
            self.absorb(None, envelope="", code=1, session=ended)[0])
        self.assertEqual([hang], group_state(RUN, "S1")["hangs"])
        self.assertEqual(
            "S1: crash-hand-back - a second crash: run ended it: its commands hung 3 times",
            self.absorb(None, envelope="", code=1, crashes=1, session=ended, hangs=[hang])[0])
        self.assertEqual([hang, hang], group_state(RUN, "S1")["hangs"], "each session's hangs are kept")

    def test_a_session_record_written_before_the_watch_reads_as_it_did(self):
        self.assertEqual("S1: merged-claimed pr #1690", self.absorb(MERGED_S1)[0])
        self.assertNotIn("hangs", group_state(RUN, "S1"))

    def test_result_records_the_prs_title(self):
        self.assertEqual("S1: merged-claimed pr #1690", self.absorb(MERGED_S1)[0])
        self.assertEqual(MERGED_S1["title"], group_state(RUN, "S1")["title"])

    def test_a_result_written_to_the_run_directory_is_read_rather_than_relaunched(self):
        # H22 of run 20261108-071135 wrote to the main checkout's run directory; a hand-back there read as a crash,
        # and its reason was lost with the file.
        for outcome in ("handed-back", "stopped"):
            with self.subTest(outcome=outcome):
                result = {**HANDED_S1, "outcome": outcome, "reason": "needs a key"}
                self.assertEqual(f"S1: {outcome} - needs a key", self.absorb(None, in_run_directory=result)[0])
                self.assertEqual("needs a key", group_state(RUN, "S1")["reason"])

    def test_a_merge_written_to_the_run_directory_is_a_claim(self):
        self.assertEqual("S1: merged-claimed pr #1690", self.absorb(None, in_run_directory=MERGED_S1)[0])

    def test_a_bad_result_in_the_run_directory_is_still_a_crash(self):
        self.assertIn("S1: relaunch - invalid result: ", self.absorb(None, in_run_directory="not json")[0])

    def test_the_worktrees_result_wins_over_one_in_the_run_directory(self):
        other = {**HANDED_S1, "reason": "the run directory's"}
        self.assertEqual("S1: merged-claimed pr #1690", self.absorb(MERGED_S1, in_run_directory=other)[0])
        self.assertEqual(MERGED_S1, json.loads((state_dir() / "S1.json").read_text(encoding="utf-8")))

    def test_a_result_the_executor_left_as_a_link_is_not_copied_through_it(self):
        outside = self.root / "outside.json"
        outside.write_text(json.dumps(MERGED_S1), encoding="utf-8")
        self.absorb(None)
        target = Path(WORKTREE) / "artifacts" / "dispatch" / RUN / "S1.json"
        try:
            os.symlink(outside, target)
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE, crashes=0)
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {
                    "exit": 0,
                    "started": (NOW + timedelta(minutes=1)).isoformat(),
                    "ended": NOW.isoformat(),
                    "stdout": json.dumps(SUCCESS),
                    "stderr": ""}),
            encoding="utf-8")
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            lines = run_cli(["result", RUN, "S1"]).splitlines()
        self.assertFalse(lines[0].startswith("S1: merged-claimed"), lines)
        self.assertFalse((state_dir() / "S1.json").exists(), "nothing was copied through the link")

    def test_a_link_at_the_copys_name_is_replaced_not_written_through(self):
        outside = self.root / "outside.json"
        outside.write_text("untouched", encoding="utf-8")
        self.absorb(None)
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE, crashes=0)
        target = Path(WORKTREE) / "artifacts" / "dispatch" / RUN / "S1.json"
        target.write_text(json.dumps(MERGED_S1), encoding="utf-8")
        try:
            os.symlink(outside, state_dir() / "S1.json")
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {
                    "exit": 0,
                    "started": (NOW + timedelta(minutes=1)).isoformat(),
                    "ended": NOW.isoformat(),
                    "stdout": json.dumps(SUCCESS),
                    "stderr": ""}),
            encoding="utf-8")
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            self.assertEqual("S1: merged-claimed pr #1690", run_cli(["result", RUN, "S1"]).splitlines()[0])
        self.assertEqual("untouched", outside.read_text(encoding="utf-8"))
        self.assertFalse((state_dir() / "S1.json").is_symlink())

    def test_usage_sums_every_session_the_group_ran(self):
        earlier = {"input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 50}
        self.absorb(MERGED_S1, status="relaunch", absorbed="2026-11-01T20:00:00+00:00", usage=earlier)
        spent = group_state(RUN, "S1")["usage"]
        self.assertEqual({key: earlier.get(key, 0) + SESSION_USAGE[key] for key in dr.TOKEN_KEYS}, spent)

    def test_a_relaunched_groups_models_and_cost_sum_and_its_sources_are_both_named(self):
        earlier = {"input_tokens": 100}
        models = {"claude-opus-5-5": {"input_tokens": 1000, "output_tokens": 2}, "claude-gone": {"output_tokens": 9}}
        self.absorb(
            MERGED_S1,
            status="relaunch",
            absorbed="2026-11-01T20:00:00+00:00",
            usage=earlier,
            usage_sources=["usage"],
            usage_models=models,
            cost_usd=0.25)
        entry = group_state(RUN, "S1")
        self.assertEqual(["usage", "modelUsage"], entry["usage_sources"])
        self.assertEqual(1014, entry["usage_models"]["claude-opus-5-5"]["input_tokens"])
        self.assertEqual(3870, entry["usage_models"]["claude-opus-5-5"]["output_tokens"])
        self.assertEqual({"output_tokens": 9}, entry["usage_models"]["claude-gone"])
        self.assertAlmostEqual(2.136, entry["cost_usd"])

    def test_counts_recorded_before_the_sources_were_are_the_last_turn_reader(self):
        self.absorb(MERGED_S1, status="relaunch", absorbed="2026-11-01T20:00:00+00:00", usage={"input_tokens": 100})
        self.assertEqual(["usage", "modelUsage"], group_state(RUN, "S1")["usage_sources"])

    def test_a_session_that_spent_nothing_leaves_no_source_on_the_next_sessions_row(self):
        self.absorb(
            MERGED_S1,
            status="relaunch",
            absorbed="2026-11-01T20:00:00+00:00",
            usage={"input_tokens": 0},
            usage_sources=[])
        self.assertEqual(["modelUsage"], group_state(RUN, "S1")["usage_sources"])

    def test_a_session_with_no_envelope_changes_no_usage_or_source(self):
        self.absorb(
            MERGED_S1,
            envelope="not an envelope",
            status="relaunch",
            absorbed="2026-11-01T20:00:00+00:00",
            usage={"input_tokens": 100},
            usage_sources=["modelUsage"],
            usage_models={"m": {"input_tokens": 100}},
            cost_usd=0.5)
        entry = group_state(RUN, "S1")
        self.assertEqual(({"input_tokens": 100}, ["modelUsage"]), (entry["usage"], entry["usage_sources"]))
        self.assertEqual(({"m": {"input_tokens": 100}}, 0.5), (entry["usage_models"], entry["cost_usd"]))
        # Its spend is unknown, so the group's row must not read as the whole cost.
        self.assertEqual(1, entry["usage_uncounted"])
        self.assertEqual(
            ["S1: 100 tokens (input 100, cache write 0, cache read 0, output 0), $0.50, from modelUsage, "
             "1 session left no usage, not counted"],
            dr._usage_lines("S1", entry))
        self.absorb(
            MERGED_S1,
            envelope="not an envelope",
            status="relaunch",
            absorbed="2026-11-01T20:00:00+00:00",
            usage_uncounted=1)
        entry = group_state(RUN, "S1")
        self.assertEqual(2, entry["usage_uncounted"])
        self.assertEqual(["S1: 2 sessions left no usage, not counted"], dr._usage_lines("S1", entry))
        self.assertEqual(
            ["S1: $0.25, 1 session left no usage, not counted"],
            dr._usage_lines("S1", {"usage": {}, "cost_usd": 0.25, "usage_uncounted": 1}))
        self.absorb(MERGED_S1)
        self.assertEqual(0, group_state(RUN, "S1")["usage_uncounted"])

    def test_result_copies_validates_classifies_records_and_names_the_transcript(self):
        self.assertEqual("transcript: not found", self.absorb(MERGED_S1)[1])
        slug = dr.project_slug(os.path.abspath(WORKTREE))
        transcript = self.root / "projects" / slug / (SUCCESS["session_id"] + ".jsonl")
        transcript.parent.mkdir(parents=True)
        transcript.write_text("{}\n", encoding="utf-8")
        lines = self.absorb(MERGED_S1)
        self.assertEqual("S1: merged-claimed pr #1690", lines[0])
        self.assertEqual(f"transcript: {transcript}", lines[1])
        self.assertEqual(MERGED_S1, json.loads((state_dir() / "S1.json").read_text(encoding="utf-8")))
        entry = group_state(RUN, "S1")
        self.assertEqual(
            ("merged-claimed", 1690, OID, [1701]),
            (entry["status"], entry["pr"], entry["merge_oid"], entry["filed"]))
        self.assertEqual(NOW.isoformat(), entry["absorbed"])

    def test_result_lines_carry_the_reason_and_the_denials_on_one_line(self):
        hand = {**HANDED_S1, "reason": "needs a key —\nnot here"}
        denied = {**SUCCESS, "permission_denials": [{"tool_name": "Bash"}, {"tool_name": "Edit"}]}
        self.assertEqual("S1: handed-back - needs a key — not here [denials: 2]", self.absorb(hand, denied)[0])
        self.assertEqual("S1: relaunch - no result; exit 1", self.absorb(None, "boom", code=1)[0])
        self.assertEqual(1, group_state(RUN, "S1")["crashes"])
        self.assertEqual(
            "S1: crash-hand-back - a second crash: no result; exit 1",
            self.absorb(None, "boom", code=1, crashes=1)[0])
        self.assertIn("S1: window - resets 2026-11-02T01:30:00+00:00", self.absorb(None, LIMIT_429, code=1)[0])
        self.assertEqual("2026-11-02T01:30:00+00:00", group_state(RUN, "S1")["resets_at"])
        lines = self.absorb({**MERGED_S1, "group": "S2"})
        self.assertTrue(lines[0].startswith("S1: relaunch - invalid result: group 'S2' is not S1"), lines[0])

    def test_a_stopped_groups_end_reads_as_stopped_after_a_deny_or_a_rate_limit_too(self):
        # An executor that met a deny earlier and carried on, or one rate-limited, ends with no result as a crash does.
        denied = {**SUCCESS, "permission_denials": [{"tool_name": "Bash"}]}
        for name, envelope, code in (("deny", denied, 0), ("window", LIMIT_429, 1)):
            with self.subTest(case=name):
                record(RUN, "S1", status="running")
                (state_dir() / "S1.stopped").write_text('{"reason": "the owner paused #1682"}\n', encoding="utf-8")
                line_ = self.absorb(None, envelope, code=code)[0]
                self.assertTrue(line_.startswith("S1: stopped - stopped mid-run: the owner paused #1682"), line_)
        # A result the executor wrote before it was ended is its own word, mark or not.
        record(RUN, "S1", status="running")
        (state_dir() / "S1.stopped").write_text('{"reason": "late"}\n', encoding="utf-8")
        self.assertTrue(self.absorb(MERGED_S1)[0].startswith("S1: merged-claimed"))

    def test_result_before_the_session_ended_is_refused(self):
        record(RUN, "S1", status="running")
        self.assertIn("refused: S1 has no session record; its executor has not exited", run_cli(["result", RUN, "S1"]))

    def test_a_run_whose_marker_was_not_written_goes_back_on_its_refusal_line(self):
        # The run directory refused the marker as well as the launch, so run's exit line is all `result` can read.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        write = dr._write

        def refuse_marker(path, text):
            if Path(path).name == "S1.refused.json":
                raise db.Refusal(f"could not write {path}: [Errno 13] Permission denied")
            write(path, text)
        err = io.StringIO()
        with mock.patch.object(dr, "_write", refuse_marker), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(2, db.main(["run", RUN, "S1"]))
        line = err.getvalue().strip()
        self.assertTrue(line.startswith("refused: stop file") and "S1.refused.json" in line, line)
        self.assertFalse((state_dir() / "S1.refused.json").exists())
        self.assertIn("refused: S1 has no session record; its executor has not exited", run_cli(["result", RUN, "S1"]))
        self.assertEqual("running", group_state(RUN, "S1")["status"])
        lines = run_cli(["result", RUN, "S1", "--refused", line]).splitlines()
        self.assertTrue(
            lines[0].startswith("S1: crashed-before-launch - run refused before launch, its marker "
                                "unwritten: refused: stop file"),
            lines)
        self.assertEqual("crashed-before-launch", group_state(RUN, "S1")["status"])
        self.assertEqual(["back S1: crashed-before-launch"], run_cli(["resume", RUN]).splitlines())

    def test_a_refusal_line_after_an_executor_started_waits_for_it_or_hands_it_back(self):
        # result reads a pid file as an executor that ran, whichever run left it: it may have merged, and only a
        # human can say.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        pid = state_dir() / "S1.pid"
        line = "refused: could not write S1.session.json"
        pid.write_text(f"{os.getpid()}\n", encoding="utf-8")
        self.assertIn(
            "refused: S1 has no session record and its executor is still running",
            run_cli(["result", RUN, "S1", "--refused", line]))
        self.assertEqual("running", group_state(RUN, "S1")["status"])
        pid.write_text(f"{finished_pid()}\n", encoding="utf-8")
        self.assertEqual(
            f"S1: crash-hand-back - its executor ran and left no session record: {line}",
            run_cli(["result", RUN, "S1", "--refused", line]).splitlines()[0])
        self.assertEqual("crash-hand-back", group_state(RUN, "S1")["status"])

    def test_a_refused_relaunch_that_left_the_read_record_goes_back_on_its_refusal_line(self):
        # The refusal came before _launch removed the earlier session's record and pid, both already read.
        earlier = (NOW - timedelta(hours=1)).isoformat()
        record(RUN, "S1", status="relaunch", branch=BRANCH, worktree=WORKTREE, crashes=1, absorbed=earlier)
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {"exit": 1, "started": earlier, "ended": earlier, "stdout": "boom", "stderr": ""}),
            encoding="utf-8")
        (state_dir() / "S1.pid").write_text(f"{finished_pid()}\n", encoding="utf-8")
        self.assertIn("refused: S1's session record was already read", run_cli(["result", RUN, "S1"]))
        self.assertEqual("relaunch", group_state(RUN, "S1")["status"])
        line = "refused: could not remove the stale S1.json: [Errno 13] Permission denied"
        self.assertEqual(
            f"S1: crash-hand-back - its executor ran and left no session record: {line}",
            run_cli(["result", RUN, "S1", "--refused", line]).splitlines()[0])
        self.assertEqual("crash-hand-back", group_state(RUN, "S1")["status"])

    def test_a_refused_relaunchs_marker_beside_the_read_record_sends_the_group_back(self):
        # Removing the earlier session's files failed, so run wrote its marker beside the record already read.
        earlier = (NOW - timedelta(hours=1)).isoformat()
        record(RUN, "S1", status="relaunch", branch=BRANCH, worktree=WORKTREE, crashes=1, absorbed=earlier)
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {"exit": 1, "started": earlier, "ended": earlier, "stdout": "boom", "stderr": ""}),
            encoding="utf-8")
        (state_dir() / "S1.refused.json").write_text(
            json.dumps(
                {"refused": "could not remove the stale S1.json", "at": NOW.isoformat()}),
            encoding="utf-8")
        self.assertEqual(
            ["result S1: its run launched nothing and was not read"],
            run_cli(["resume", RUN]).splitlines())
        self.assertEqual(
            "S1: crashed-before-launch - run refused before launch: could not remove the stale S1.json",
            run_cli(["result", RUN, "S1"]).splitlines()[0])
        self.assertEqual("crashed-before-launch", group_state(RUN, "S1")["status"])

    def test_a_refusal_line_beside_a_marker_or_a_session_record_is_not_read(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        (state_dir() / "S1.refused.json").write_text(
            json.dumps({"refused": "stop file", "at": NOW.isoformat()}),
            encoding="utf-8")
        self.assertIn(
            "S1: crashed-before-launch - run refused before launch: stop file",
            run_cli(["result", RUN, "S1", "--refused", "refused: something else"]))
        self.assertEqual("S1: merged-claimed pr #1690", self.absorb_refused(MERGED_S1, "refused: something else")[0])

    def absorb_refused(self, data, line):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        (state_dir() / "S1.refused.json").unlink(missing_ok=True)
        target = Path(WORKTREE) / "artifacts" / "dispatch" / RUN / "S1.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {
                    "exit": 0,
                    "started": NOW.isoformat(),
                    "ended": NOW.isoformat(),
                    "stdout": json.dumps(SUCCESS),
                    "stderr": ""}),
            encoding="utf-8")
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(["result", RUN, "S1", "--refused", line]).splitlines()

    def test_a_merge_with_no_round_is_clean_only_on_a_relaunch_this_launch_read_a_session_of(self):
        # Ruling R15's shape is a relaunch onto a PR an earlier session merged; from a first session nobody
        # reviewed it, so it still verifies and lands but is flagged for the report's Needs a human.
        bare = {**MERGED_S1, "rounds": [], "review_end": None}
        earlier = (NOW - timedelta(hours=1)).isoformat()
        cases = {
            "a first session": (bare, {}, True),
            "a relaunch after a crash": (bare, {"status": "relaunch", "crashes": 1, "absorbed": earlier}, False),
            "a relaunch after the window": (bare, {"status": "window", "absorbed": earlier}, False),
            "a relaunch status with no earlier session read": (bare, {"status": "relaunch", "crashes": 1}, True),
            "a launch run again over a read session": (bare, {"absorbed": earlier}, True),
            "a first session with no rounds but a review end": ({**bare, "review_end": "clean"}, {}, True),
            "a reviewed merge from a first session": (MERGED_S1, {}, False),
        }
        for name, (data, fields, unreviewed) in cases.items():
            with self.subTest(case=name):
                line = self.absorb(data, **fields)[0]
                entry = group_state(RUN, "S1")
                self.assertEqual("merged-claimed", entry["status"])
                self.assertEqual(unreviewed, entry["unreviewed"])
                self.assertEqual(
                    "S1: merged-claimed pr #1690" + (" - merged with no review round" if unreviewed
                                                     else ""),
                    line)

    def test_a_merge_with_no_round_is_reviewed_when_the_transcript_shows_a_reviewer_spawned(self):
        # A session that re-entered /ship after a compaction reports no rounds, though its transcript holds one.
        bare = {**MERGED_S1, "rounds": [], "review_end": None}
        transcript = (self.root / "projects" / dr.project_slug(os.path.abspath(WORKTREE))
                      / (SUCCESS["session_id"] + ".jsonl"))
        transcript.parent.mkdir(parents=True)

        def spawn(kind, error=None):
            use = {
                "type": "assistant",
                "message": {"content": [{
                    "type": "tool_use",
                    "id": "t1",
                    "name": "Agent",
                    "input": {"subagent_type": kind}}]}}
            back = {
                "type": "user",
                "message": {"content": [{
                    "type": "tool_result",
                    "tool_use_id": "t1",
                    **({} if error is None else {"is_error": error})}]}}
            return "\n".join(json.dumps(r) for r in (use, back)) + "\n"

        cases = {
            "a reviewer spawned": (spawn("branch-reviewer"), False),
            "a reviewer spawned and answered": (spawn("branch-reviewer", False), False),
            "a reviewer spawn refused": (spawn("branch-reviewer", True), True),
            "another agent spawned": (spawn("general-purpose"), True),
            "a transcript that is not JSON": ("not json\n", True)}
        for name, (text, unreviewed) in cases.items():
            with self.subTest(case=name):
                transcript.write_text(text, encoding="utf-8")
                self.absorb(bare)
                self.assertEqual(unreviewed, group_state(RUN, "S1")["unreviewed"])
                self.assertEqual(None if unreviewed else "transcript", group_state(RUN, "S1").get("review_seen"))
        # With no session id the transcript is only the newest in the folder, which may be another session's.
        transcript.write_text(spawn("branch-reviewer"), encoding="utf-8")
        self.absorb(bare, {k: v for k, v in SUCCESS.items() if k != "session_id"})
        self.assertTrue(group_state(RUN, "S1")["unreviewed"])
        # So too for a session run ended past its final turn, which printed no envelope at all.
        self.absorb(bare, envelope="", code=1, session={"lingered": "it stayed alive 61 s"})
        self.assertTrue(group_state(RUN, "S1")["unreviewed"])

    def test_a_refusal_older_than_the_launch_is_not_this_launchs(self):
        # Only a `run` of this launch leaves a marker that sends the group back unread.
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        marker = state_dir() / "S1.refused.json"
        for name, body in (
            ("older than the launch", {"refused": "stop file", "at": (NOW - timedelta(seconds=1)).isoformat()}),
            ("undated", {"refused": "stop file"})
        ):
            with self.subTest(marker=name):
                marker.write_text(json.dumps(body), encoding="utf-8")
                self.assertNotIn("launched nothing", run_cli(["resume", RUN]))
                self.assertIn(
                    "refused: S1 has no session record; its executor has not exited",
                    run_cli(["result", RUN, "S1"]))
                self.assertEqual("running", group_state(RUN, "S1")["status"])
        marker.write_text(json.dumps({"refused": "stop file", "at": NOW.isoformat()}), encoding="utf-8")
        self.assertIn(
            "S1: crashed-before-launch - run refused before launch: stop file",
            run_cli(["result", RUN, "S1"]))

    def test_a_refusal_beside_a_session_record_is_refused_rather_than_either_picked(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        (state_dir() / "S1.refused.json").write_text(
            json.dumps({"refused": "stop file", "at": NOW.isoformat()}),
            encoding="utf-8")
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {
                    "exit": 0,
                    "started": NOW.isoformat(),
                    "ended": NOW.isoformat(),
                    "stdout": json.dumps(SUCCESS),
                    "stderr": ""}),
            encoding="utf-8")
        before = (state_dir() / "state.json").read_bytes()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(2, db.main(["result", RUN, "S1"]))
        self.assertEqual(
            "refused: S1 has both S1.refused.json and a session record, so which ended its launch is "
            "unknown\n",
            out.getvalue())
        self.assertEqual(before, (state_dir() / "state.json").read_bytes())
        self.assertIn("result S1: its executor ended and its result was not read", run_cli(["resume", RUN]))


class MergeCheckTests(InRoot):
    def fake_pr(self, state="MERGED", merge_oid=OID, branch=BRANCH, number=1690):
        commit = {"oid": merge_oid} if merge_oid else None
        view = {
            "state": state,
            "mergeable": "UNKNOWN",
            "mergeStateStatus": "UNKNOWN",
            "headRefOid": HEAD,
            "mergeCommit": commit}
        listed = [{
            "number": number,
            "state": state,
            "url": "https://example.invalid/pr",
            "headRefOid": HEAD,
            "baseRefName": "main"}]
        stub(self.root, "pr-state.sh", f'[ "$1" = 1690 ] || exit 9\necho \'{json.dumps(view)}\'\n')
        stub(
            self.root,
            "pr-for-branch.sh",
            f'if [ "$1" = "{branch}" ]; then echo \'{json.dumps(listed)}\'; else echo "[]"; fi\n')
        record(RUN, "S1", status="merged-claimed", pr=1690, merge_oid=OID, branch=BRANCH, worktree=WORKTREE)

    def verify(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = db.main(["verify", RUN, "S1"])
        return code, out.getvalue()

    def test_a_merge_github_confirms_is_verified(self):
        self.fake_pr()
        self.assertEqual((0, f"verified {OID}\n"), self.verify())
        self.assertEqual("verified", group_state(RUN, "S1")["status"])

    def test_a_merge_claim_github_does_not_show_is_a_stop(self):
        for state, oid, head in (
            ("OPEN", None, BRANCH),
            ("MERGED", OTHER_OID, BRANCH),
            ("MERGED", OID, "other/branch")
        ):
            with self.subTest(state=state, oid=oid, head=head), contextlib.redirect_stdout(io.StringIO()):
                self.fake_pr(state=state, merge_oid=oid, branch=head)
                self.assertEqual(3, db.main(["verify", RUN, "S1"]))
                self.assertEqual("stopped", group_state(RUN, "S1")["status"])

    def test_another_pr_number_or_an_unknown_head_is_a_stop(self):
        self.fake_pr(number=1691)
        code, out = self.verify()
        self.assertEqual(3, code)
        self.assertEqual(f"not verified: #1690 is not a pull request from {BRANCH}\n", out)
        self.assertIn("merge not verified", group_state(RUN, "S1")["reason"])
        # Two absent heads are not the same head.
        self.fake_pr()
        listed = [{"number": 1690, "state": "MERGED", "baseRefName": "main"}]
        stub(self.root, "pr-for-branch.sh", f"echo '{json.dumps(listed)}'\n")
        stub(self.root, "pr-state.sh", f"echo '{json.dumps({'state': 'MERGED', 'mergeCommit': {'oid': OID}})}'\n")
        self.assertEqual((3, f"not verified: #1690's head is not {BRANCH}'s\n"), self.verify())

    def test_a_github_read_that_fails_is_refused_and_the_claim_kept(self):
        for script, body, why in (
            (
                "pr-state.sh",
                "echo 'gh: HTTP 502' >&2\nexit 1\n",
                "GitHub could not be read: pr-state.sh 1690 exited 1: gh: HTTP 502"),
            ("pr-for-branch.sh", "echo '<html>'\n", "GitHub's answer was not JSON"),
            ("pr-state.sh", "echo '[]'\n", "GitHub's answer has another shape")
        ):
            with self.subTest(script=script, why=why):
                self.fake_pr()
                stub(self.root, script, body)
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    self.assertEqual(2, db.main(["verify", RUN, "S1"]))
                self.assertIn(f"refused: {why}", err.getvalue())
                self.assertEqual("merged-claimed", group_state(RUN, "S1")["status"])
                self.assertIn("verify S1", run_cli(["resume", RUN]))

    def test_verify_refuses_a_group_that_claimed_no_merge(self):
        record(RUN, "S1", status="handed-back")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(2, db.main(["verify", RUN, "S1"]))
        self.assertIn("refused: S1 is handed-back, not a claimed merge", err.getvalue())


class FollowUpMergeTests(InRoot):
    """A group whose task cell asks for a follow-up pull request merges two, the second from a new branch: `verify`
    reads each `merged #<n> from <branch>` line, and takes the new branch only where its body names the group's
    issues."""

    FOLLOW = "chore/dispatch-s1-part-3"

    def fake(
        self,
        first_state="MERGED",
        second_state="MERGED",
        body="Closes #1682\n\nRefs #1683\n",
        second_branch=FOLLOW
    ):
        views = {
            1690: {
                "state": first_state,
                "headRefOid": HEAD,
                "mergeCommit": {"oid": OTHER_OID} if first_state == "MERGED" else None},
            1691: {
                "state": second_state,
                "headRefOid": OTHER_OID,
                "mergeCommit": {"oid": OID} if second_state == "MERGED" else None}}
        rows = {
            BRANCH: [{"number": 1690, "state": first_state, "headRefOid": HEAD, "baseRefName": "main"}],
            second_branch: [{"number": 1691, "state": second_state, "headRefOid": OTHER_OID, "baseRefName": "main"}]}
        stub(
            self.root,
            "pr-state.sh",
            "".join(f"[ \"$1\" = {n} ] && {{ echo '{json.dumps(v)}'; exit 0; }}\n"
                    for n, v in views.items()) + "exit 9\n")
        stub(
            self.root,
            "pr-for-branch.sh",
            "".join(f"[ \"$1\" = {b} ] && {{ echo '{json.dumps(r)}'; exit 0; }}\n"
                    for b, r in rows.items()) + "echo '[]'\n")
        stub(
            self.root,
            "pr-closure-input.sh",
            f"[ \"$1\" = 1691 ] || exit 9\necho '{json.dumps({'number': 1691, 'body': body})}'\n")
        # The result names the follow-up as `pr`, as K2's did, and the first merge by a line.
        record(
            RUN,
            "S1",
            status="merged-claimed",
            pr=1691,
            merge_oid=OID,
            branch=BRANCH,
            worktree=WORKTREE,
            decisions=[f"merged #1690 from {BRANCH}", f"merged #1691 from {second_branch}"])

    def verify(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = db.main(["verify", RUN, "S1"])
        return code, out.getvalue() + err.getvalue()

    def test_two_merged_pull_requests_from_two_branches_verify(self):
        self.fake()
        self.assertEqual((0, f"verified {OID}\n"), self.verify())
        self.assertEqual("verified", group_state(RUN, "S1")["status"])

    def test_without_the_lines_a_pull_request_from_a_new_branch_is_still_refused(self):
        self.fake()
        record(RUN, "S1", status="merged-claimed", pr=1691, merge_oid=OID, branch=BRANCH, worktree=WORKTREE)
        self.assertEqual((3, f"not verified: #1691 is not a pull request from {BRANCH}\n"), self.verify())

    def test_an_unmerged_second_pull_request_is_a_stop(self):
        self.fake(second_state="OPEN")
        self.assertEqual((3, "not verified: #1691 is OPEN, not MERGED\n"), self.verify())
        self.assertEqual("stopped", group_state(RUN, "S1")["status"])
        # The first merge named only by a line is read too, so one GitHub does not show stops the group as well.
        self.fake(first_state="OPEN")
        self.assertEqual((3, "not verified: #1690 is OPEN, not MERGED\n"), self.verify())

    def test_a_pull_request_from_an_unrelated_branch_is_a_stop(self):
        for body in ("A cleanup of something else.\n", "Refs #1682 and other/repo#1683\n"):
            with self.subTest(body=body):
                self.fake(body=body)
                code, out = self.verify()
                self.assertEqual(3, code)
                self.assertIn(
                    f"#1691 is from {self.FOLLOW}, which the group did not record, and its body does not "
                    "name ",
                    out)
                self.assertIn("#1683\n", out)
                self.assertEqual("stopped", group_state(RUN, "S1")["status"])

    def test_a_merge_named_from_two_branches_or_a_bad_branch_is_a_stop(self):
        for lines, why in (
            (
                [f"merged #1691 from {self.FOLLOW}", "merged #1691 from fix/other"],
                f"#1691 is named as merged from both {self.FOLLOW} and fix/other"),
            (["merged #1690 from -rf"], "-rf is not a branch name"),
            ([f"merged #1691 from {self.FOLLOW}"], f"none of the merges it names is from {BRANCH}")
        ):
            with self.subTest(why=why):
                self.fake()
                record(
                    RUN,
                    "S1",
                    status="merged-claimed",
                    pr=1691,
                    merge_oid=OID,
                    branch=BRANCH,
                    worktree=WORKTREE,
                    decisions=lines)
                self.assertEqual((3, f"not verified: {why}\n"), self.verify())


class BerserkTests(InRoot):
    """The flag's run half: where it is stored, what it reaches, and the rows it must not reach."""

    BODIES = {1700: "docs only"}

    def start(self, *extra):
        return run_cli(["start", "--pairs", "2", "--tasks", "todo.md", *extra])

    def wake(self, text, **sources):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        sources.setdefault("open_source", set)
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: self.BODIES.get(n, ""),
                branch_source=NO_BRANCH,
                **sources).splitlines()

    def state(self, **fields):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "berserk": True, "groups": {}, **fields})

    def test_the_wake_keeps_the_numbers_the_issue_list_knows(self):
        # A number no issue in the list holds, a typo or a pull request's, is no closed issue's pass to launch.
        self.state()
        listed = lambda: db.OpenIssues({1440}, known={1440, 99})  # noqa: E731
        self.assertEqual("end: drained", self.wake(tasks_of(line(depends="after #1441")), open_source=listed)[-1])
        self.assertEqual("launch: Z1", self.wake(tasks_of(line(depends="after #99")), open_source=listed)[-1])

    def s1(self):
        return next(g for g in db.groups(db.parse_tasks(FIXTURE)) if g.id == "S1")

    def test_start_stores_the_flag_and_it_is_off_by_default(self):
        self.start("--berserk")
        self.assertIs(True, dr.load_state(state_dir())["berserk"])
        (state_dir() / "report.md").write_text("done", encoding="utf-8")
        self.clock = NOW + timedelta(hours=1)
        name = self.start().strip()
        self.assertIs(False, dr.load_state(state_dir(name))["berserk"])

    def test_a_resume_keeps_the_flag_from_state(self):
        self.start("--berserk")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(3, db.main(["start", "--pairs", "2", "--tasks", "todo.md"]))
        self.assertIs(True, dr.load_state(state_dir())["berserk"])
        self.assertIn("kept with --berserk", err.getvalue())

    def test_a_resume_refuses_the_flag_to_a_run_that_started_without_it(self):
        self.start()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(3, db.main(["start", "--pairs", "2", "--tasks", "todo.md", "--berserk"]))
        self.assertIs(False, dr.load_state(state_dir())["berserk"])
        self.assertIn("kept without --berserk", err.getvalue())

    def test_an_unreadable_open_run_still_exits_3(self):
        self.start()
        (state_dir() / "state.json").write_text("not json", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(3, db.main(["start", "--pairs", "2", "--tasks", "todo.md", "--berserk"]))

    def test_the_prompt_carries_berserk_after_dispatched(self):
        self.assertEqual(
            "/ship #S1-1682+1683 Narrow --dispatched artifacts/dispatch/20261101-220000 --berserk",
            dr.prompt(self.s1(), "Narrow", RUN, True))
        self.assertNotIn("--berserk", dr.prompt(self.s1(), "Narrow", RUN))

    def test_a_description_cannot_carry_berserk(self):
        for bad in ("Narrow --berserk", "Narrow --BERSERK now"):
            for flag in (False, True):
                with self.subTest(bad=bad, flag=flag), self.assertRaisesRegex(db.Refusal, "--berserk"):
                    dr.prompt(self.s1(), bad, RUN, flag)

    def test_the_run_passes_the_flag_from_state_and_a_sync_never_carries_it(self):
        self.state()
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        run_fake_claude(json.dumps(SUCCESS).encode("utf-8"), description="Narrow")
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertEqual(f"/ship #S1-1682+1683 Narrow --dispatched artifacts/dispatch/{RUN} --berserk", seen["stdin"])
        entry = {"kind": "sync", "pr": 106}
        self.assertEqual(
            f"/ship sync #106 --dispatched artifacts/dispatch/{RUN}",
            dr._prompt_for(state_dir(), "sync-106", entry, RUN, True))

    def test_wake_releases_a_row_only_in_a_run_that_holds_the_flag(self):
        text = tasks_of(line(depends="OWNER"))
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        self.assertEqual("end: drained", self.wake(text)[-1])
        self.state()
        lines = self.wake(text)
        self.assertEqual(["released Z1: waits on a human", "launch: Z1"], lines[-2:])
        self.assertEqual({"Z1": "waits on a human"}, dr.load_state(state_dir())["released"])

    def test_a_launch_a_red_main_held_released_nothing(self):
        # The report names what the flag released, so a launch that did not happen must not record one.
        self.state()
        lines = self.wake(tasks_of(line(depends="OWNER")), red_source=lambda: ["main is red: #9 u"])
        self.assertEqual(["main is red: #9 u", "launch: none"], lines[-2:])
        self.assertFalse(any(text.startswith("released ") for text in lines), lines)
        self.assertNotIn("released", dr.load_state(state_dir()))

    def test_a_wave_launches_its_ready_groups_before_the_released(self):
        self.state(pairs=1)
        text = tasks_of(
            line(number=1, gid="A1", depends="OWNER", task="Do `a.cs`"),
            line(number=2, gid="A2", task="Do `b.cs`"))
        self.assertEqual("launch: A2", self.wake(text)[-1])
        self.assertNotIn("released", dr.load_state(state_dir()), "a group not chosen is not recorded")

    def test_a_group_sent_back_is_never_relaunched_by_its_owner_mark(self):
        # `tasks back` marks a row so nothing relaunches it unseen; the flag must not turn that mark into a launch.
        self.state()
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "S3", "--branch", BRANCH, "--worktree", WORKTREE])
        run_cli(["tasks", "back", "--tasks", "todo.md", "--run", RUN, "S3"])
        with open("todo.md", encoding="utf-8", newline="") as handle:
            text = handle.read()
        self.assertIn(f"| OWNER; {db.SENT_BACK} |", text)
        self.assertEqual("launch: S1 M1", self.wake(text)[-1])

    def test_a_later_flagged_run_does_not_lift_a_row_an_earlier_one_tried(self):
        self.state()
        self.assertEqual("end: drained", self.wake(tasks_of(line(depends=f"OWNER; {db.SENT_BACK}")))[-1])
        self.assertEqual(
            "launch: Z1",
            self.wake(tasks_of(line(depends="OWNER")))[-1],
            "a plain night's hand-back reads OWNER alone, which is the row the flag is for")

    def test_a_row_the_night_placed_keeps_its_cautious_owner(self):
        self.state(placed=[1700])
        self.assertEqual("end: drained", self.wake(tasks_of(line(depends="OWNER")))[-1])

    def report(self):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(line(number=9, gid="Z9", labels="paused")))
        return run_cli(
            ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=set).splitlines()

    def section(self, lines, name):
        start = lines.index(name) + 1
        rest = [i for i, text in enumerate(lines[start:], start) if text.startswith("## ")]
        return lines[start:rest[0] if rest else len(lines)]

    def test_the_report_lists_a_decision_made_for_the_owner(self):
        self.state(released={"S1": "waits on a human"})
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            title="fix: narrow",
            decisions=["owner's decision: took the narrow grant, rejected the wide one"])
        lines = self.report()
        heads = [text for text in lines if text.startswith("## ")]
        self.assertEqual(["## Merged", "## Decided without the owner", "## Needs a human"], heads[:3])
        decided = self.section(lines, "## Decided without the owner")
        self.assertEqual(1, len(decided), decided)
        for fact in (
            "S1",
            "#1682",
            "#1683",
            "#1690",
            "took the narrow grant, rejected the wide one",
            "bash .claude/scripts/git-revert-pr.sh 1690"
        ):
            self.assertIn(fact, decided[0])

    def test_a_ready_group_that_took_an_owners_decision_is_listed_too(self):
        self.state()
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            decisions=["owner's decision: took A, rejected B"])
        record(
            RUN,
            "M1",
            status="done",
            closed_from="verified",
            pr=1691,
            merge_oid=OID,
            decisions=["took the lint fix"])
        decided = self.section(self.report(), "## Decided without the owner")
        self.assertEqual(1, len(decided), decided)
        self.assertIn("#1690", decided[0])

    def test_a_run_without_the_flag_prints_the_seven_sections(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        self.assertEqual(
            [f"## {name}" for name in dr.REPORT_SECTIONS],
            [text for text in self.report() if text.startswith("## ")])

    def test_needs_a_human_gives_a_released_groups_reason_as_its_point_of_failure(self):
        self.state(released={"S1": "waits on a human"})
        record(RUN, "S1", status="returned", closed_from="handed-back", reason="tried the hook edit; a deny stopped it")
        record(RUN, "M1", status="returned", closed_from="handed-back", reason="needs a key")
        needs = self.section(self.report(), "## Needs a human")
        self.assertTrue(
            needs[0].startswith("S1 handed-back, point of failure on #1682, #1683: tried the hook edit; "
                                "a deny stopped it"),
            needs)
        self.assertTrue(needs[1].startswith("M1 handed-back: needs a key"), needs)

    def test_every_way_a_released_group_can_end_unmerged_reaches_the_same_line(self):
        # The comment is step 3's, read off this line, so a crash, a stop and a failed verify are not three paths.
        self.state(released={"S1": "waits on a human", "M1": "waits on a human", "M2": "waits on a human"})
        record(RUN, "S1", status="crash-hand-back", reason="crashed twice")
        record(RUN, "M1", status="returned", closed_from="stopped", reason="the PR was closed")
        record(RUN, "M2", status="returned", reason=None)
        needs = self.section(self.report(), "## Needs a human")
        self.assertEqual(3, sum(", point of failure on #" in text for text in needs), needs)


class ConductedTests(InRoot):
    """--conducted's run half: where it is stored, and the night's result its conductor reads."""

    def start(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = db.main(["start", "--pairs", "2", "--tasks", "todo.md", *extra])
        return code, err.getvalue()

    def test_start_stores_conducted(self):
        self.assertEqual((0, ""), self.start("--conducted"))
        state = dr.load_state(state_dir())
        self.assertEqual((True, False), (state["conducted"], state["berserk"]))
        self.assertEqual((3, f"kept with --conducted: {RUN} holds what it started with\n"), self.start())
        self.assertIs(True, dr.load_state(state_dir())["conducted"])
        self.assertEqual((3, ""), self.start("--conducted"))

    def test_a_resumed_run_drops_the_result_of_the_night_before(self):
        self.start("--conducted")
        (state_dir() / "result.json").write_text("{}", encoding="utf-8")
        self.assertEqual((3, ""), self.start("--conducted"))
        self.assertFalse((state_dir() / "result.json").exists())

    def test_a_resume_refuses_conducted_to_a_run_that_started_without_it(self):
        self.start()
        self.assertEqual(
            (3, f"kept without --conducted: {RUN} holds what it started with\n"),
            self.start("--conducted"))
        self.assertIs(False, dr.load_state(state_dir())["conducted"])

    def result(self, *rows, open_issues, owned=OWNED, text=None, extra=()):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(*rows) if text is None else text)
        out = run_cli(
            ["result", "--run", RUN, "--tasks", "todo.md", "--today", "2026-11-01", *extra],
            open_source=lambda: open_issues,
            owned_source=owned)
        path = state_dir() / "result.json"
        self.assertIn(f"{path.as_posix()} written: ", out)
        return json.loads(path.read_text(encoding="utf-8"))

    def test_each_open_issue_of_the_list_is_a_question_or_left(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "placed": [1703], "groups": {}})
        data = self.result(
            line(number=1700, gid="A1"),
            line(number=1701, gid="A2", depends="2026-11-09"),
            line(number=1702, gid="A2"),
            line(number=1703, gid="A3", depends="OWNER", task="Pick the port"),
            line(number=1704, gid="A4", task="Issue #1704, not opened by the repository owner"),
            line(number=1705, gid="A5"),
            open_issues={1700, 1701, 1702, 1703, 1704, 1406, 1677},
            owned=lambda: frozenset({1700, 1701, 1702, 1703, 1705}))
        self.assertEqual(
            [
                {"issue": 1703, "text": "Pick the port"},
                {"issue": 1704, "text": "Issue #1704, not opened by the repository owner"}],
            data["questions"])
        self.assertEqual(
            [
                {"issue": 1700, "why": "ready, not launched before the night ended"},
                {"issue": 1701, "why": "waits until 2026-11-09"},
                {"issue": 1702, "why": "group A2 is held: waits until 2026-11-09"},
                {"issue": 1406, "why": "tracking"},
                {"issue": 1677, "why": "paused: Paused by the owner"}],
            data["left"],
            "1705 is closed, so nothing of it is left")
        self.assertEqual([1703], data["filed"])

    def test_the_rows_another_session_holds_are_left_in_progress(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        mine = "| — | 1710 | Fix it | `fix/it` | PR #9 open |\n"
        text = tasks_of(line()).replace("\n\n## Remaining", f"\n{mine}\n## Remaining", 1)
        self.assertIn(
            {"issue": 1710, "why": "in progress: PR #9 open"},
            self.result(text=text, open_issues={1710})["left"])

    def test_the_night_end_and_its_reset(self):
        reset, later = "2026-11-02T01:30:00+00:00", "2026-11-06T04:00:00+00:00"
        low = {"start": {"percent_left": 40, "resets_at": later}, "end": {"percent_left": 1, "resets_at": later}}
        cases = (
            ({}, {}, False, "night-end", None),
            ({"S1": {"status": "window", "resets_at": reset}}, {}, False, "limit", reset),
            (
                {"S1": {"status": "window", "resets_at": reset}, "M1": {"status": "week", "resets_at": later}},
                {},
                False,
                "limit",
                later),
            ({"S1": {"status": "week", "resets_at": "soon"}}, {}, False, "limit", None),
            ({"S1": {"status": "account"}, "M1": {"status": "week", "resets_at": later}}, {}, False, "limit", None),
            ({}, low, False, "limit", later),
            ({}, {"start": low["start"]}, False, "night-end", None),
            ({"S1": {"status": "week", "resets_at": later}}, {}, True, "stopped", None))
        for entries, usage, stop, ended, at in cases:
            with self.subTest(entries=entries, usage=usage, stop=stop):
                dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "usage": usage, "groups": {}})
                for gid, fields in entries.items():
                    record(RUN, gid, **fields)
                (state_dir() / "STOP").unlink(missing_ok=True)
                if stop:
                    (state_dir() / "STOP").write_text("", encoding="utf-8")
                data = self.result(line(), open_issues=set())
                self.assertEqual(ended, data["ended"])
                got = data["limit_reset"]
                self.assertEqual(at and datetime.fromisoformat(at), got and datetime.fromisoformat(got))
                self.assertTrue(got is None or datetime.fromisoformat(got).tzinfo, got)

    def test_a_limit_only_the_session_saw_is_passed_in(self):
        # Token Weather's pause notice reaches the session and no file, so nothing in the run's state shows it.
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        data = self.result(line(), open_issues=set(), extra=["--limit"])
        self.assertEqual(("limit", None), (data["ended"], data["limit_reset"]))
        # The notice is the week's, so a five-hour window beside it says nothing of when it lifts.
        record(RUN, "M1", status="window", resets_at="2026-11-02T01:30:00+00:00")
        data = self.result(line(), open_issues=set(), extra=["--limit"])
        self.assertEqual(("limit", None), (data["ended"], data["limit_reset"]))
        record(RUN, "S1", status="week", resets_at="2026-11-06T04:00:00+00:00")
        data = self.result(line(), open_issues=set(), extra=["--limit"])
        self.assertEqual(datetime(2026, 11, 6, 4, tzinfo=timezone.utc), datetime.fromisoformat(data["limit_reset"]))
        self.assertIn("refused: --limit is the whole night's", run_cli(["result", RUN, "S1", "--limit"]))

    def test_a_hand_back_with_no_recorded_script_has_neither_path_nor_digest(self):
        record(RUN, "M1", status="returned", closed_from="stopped", reason="CI is\nred")
        record(RUN, "M2", status="returned", keys=["#1702"], issues=None, reason=None)
        record(
            RUN,
            "M3",
            kind="sync",
            keys=[],
            rows=[],
            issues=[],
            status="closed",
            closed_from="stopped",
            reason="closed unmerged")
        # A sync somebody closed is replaced by the next one; an issue's pull request closed unmerged is a human's.
        record(RUN, "M4", status="returned", closed_from="stopped", reason="closed unmerged")
        # Another run's record of the same worktree is not this group's script.
        Path(dr.HANDBACKS).write_text(
            json.dumps({".claude/worktrees/dispatch-m1": {"run": NEXT, "group": "M1"}}),
            encoding="utf-8")
        self.assertEqual(
            [
                {"group": "M1", "issues": [1701], "script": None, "sha256": None, "why": "CI is red"},
                {"group": "M2", "issues": [1702], "script": None, "sha256": None, "why": "no reason recorded"},
                {"group": "M4", "issues": [1704], "script": None, "sha256": None, "why": "closed unmerged"}],
            self.result(line(), open_issues=set())["handbacks"])

    def test_the_two_forms_of_result_do_not_mix(self):
        record(RUN, "S1", status="running")
        self.assertIn("refused: result --run writes the whole night's result", run_cli(["result", "--run", RUN, "S1"]))
        self.assertIn("refused: result takes <run> <group>, or --run <run>", run_cli(["result", RUN]))
        self.assertFalse((state_dir() / "result.json").exists())

    def test_the_list_is_the_configs_where_none_is_given(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        with open("named.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(line()))
        with mock.patch.object(dr, "task_list", return_value="named.md") as named:
            run_cli(["result", "--run", RUN], open_source=lambda: {1700})
        named.assert_called_once_with(".")
        self.assertEqual(
            [1700],
            [row["issue"] for row in json.loads(
                (state_dir() / "result.json").read_text(encoding="utf-8"))["left"]])

    def test_the_runbook_skips_the_interview_alone_and_ends_on_the_result(self):
        runbook = " ".join((Path(dr.__file__).parent.parent / "commands" / "dispatch.md").read_text(
            encoding="utf-8").split())
        step = runbook[runbook.index("1. **The interview.**"):runbook.index("2. **The night loop.**")]
        self.assertIn("`interview held by the conductor`", step)
        report = runbook[runbook.index("3. **The morning report.**"):runbook.index("## Resume")]
        self.assertIn("dispatch_board.py result --run <run>", report)
        self.assertIn("[--conducted]", runbook[:runbook.index("## Steps")])

    def test_an_answer_the_executor_had_is_none_to_its_hand_back(self):
        first = "- 2026-11-01: Q: Which side? A: The left one"
        text = {1700: f"Title\nBody\n\n## Owner decisions\n\n{first}\n"}

        def board(run):
            return run_cli(
                ["board", "--tasks", "todo.md", "--run", run],
                body_source=text.get,
                open_source=lambda: {1700},
                branch_source=NO_BRANCH,
                resumes_source=lambda _: ({}, []))

        later = "20261102-220000"
        dr.save_state(state_dir(), {"run": RUN, "conducted": True, "groups": {}})
        dr.save_state(state_dir(later), {"run": later, "conducted": True, "groups": {}})
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(line()))
        board(RUN)
        run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "Z1", "--branch", BRANCH, "--worktree", WORKTREE])
        state = dr.load_state(state_dir())
        state["groups"]["Z1"].update(status="handed-back", reason="the left one is denied")
        dr.save_state(state_dir(), state)
        run_cli(["tasks", "back", "--tasks", "todo.md", "--run", RUN, "Z1"])
        held = f"unanswered #1700: given back by run {RUN}, with no owner's decision since: the left one is denied"
        self.assertIn(held, board(later).splitlines())
        # The same answer again on the same day is a second decision; and an ordinary night asks, so it prints none.
        for added, conducted, shown in (
            (first, True, False),
            ("- 2026-11-02: Q: Denied? A: Lifted", True, False),
            ("", False, False),
            ("not a decision", True, True)
        ):
            with self.subTest(added=added, conducted=conducted):
                shutil.rmtree(state_dir(later) / "bodies")
                dr.save_state(state_dir(later), {"run": later, "conducted": conducted, "groups": {}})
                text[1700] = f"Title\nBody\n\n## Owner decisions\n\n{first}\n{added}\n"
                self.assertEqual(shown, held in board(later).splitlines())

    def test_tasks_lift_frees_a_row_a_new_decision_answers_and_holds_one_listed_unanswered(self):
        first = "- 2026-11-01: Q: Which side? A: The left one"
        decided = f"Title\nBody\n\n## Owner decisions\n\n{first}\n"
        # An entry-shaped line outside the section is the author's text, which answers nothing.
        text = {1700: decided, 1701: decided, 1702: decided, 1703: f"Title\nQuoted:\n{first}\n", 1704: decided}
        labels = {1700: {"bug"}, 1701: {"bug"}, 1702: {"bug", "question"}, 1703: {"bug"}, 1704: {"bug", "paused"}}
        later = "20261102-220000"

        def listed():
            return db.OpenIssues(text, labels=labels)

        def cli(*argv, run=later):
            return run_cli(
                ["tasks", *argv, "--tasks", "todo.md", "--run", run],
                body_source=text.get,
                open_source=listed,
                branch_source=NO_BRANCH,
                resumes_source=lambda _: ({}, []))

        dr.save_state(state_dir(), {"run": RUN, "conducted": True, "groups": {}})
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(
                line(),
                line(
                    depends=f"{db.SENT_BACK}; OWNER; after #1690",
                    labels="bug, question",
                    task="OWNER: which side",
                    number=1701,
                    gid="Z2"),
                *(line(depends="OWNER", number=n, gid=f"Z{n - 1698}") for n in (1702, 1703, 1704))))
        run_cli(
            ["board", "--tasks", "todo.md", "--run", RUN],
            body_source=text.get,
            open_source=listed,
            branch_source=NO_BRANCH,
            resumes_source=lambda _: ({}, []))
        cli("move", "Z1", "--branch", BRANCH, "--worktree", WORKTREE, run=RUN)
        state = dr.load_state(state_dir())
        state["groups"]["Z1"].update(status="handed-back", reason="the left one is denied")
        dr.save_state(state_dir(), state)
        cli("back", "Z1", run=RUN)
        before = Path("todo.md").read_text(encoding="utf-8")
        dr.save_state(state_dir(later), {"run": later, "conducted": False, "groups": {}})
        self.assertIn("refused: tasks lift frees what a conductor's answers settle", cli("lift"))
        self.assertEqual(before, Path("todo.md").read_text(encoding="utf-8"))
        dr.save_state(state_dir(later), {"run": later, "conducted": True, "groups": {}})
        # The first row is listed unanswered: its one decision is the one its executor gave it back with.
        held = f"unanswered #1700: given back by run {RUN}, with no owner's decision since: the left one is denied"
        self.assertEqual(["freed #1701: depends on after #1690", held], cli("lift").splitlines())
        rows = {r.number: r for r in db.parse_tasks(Path("todo.md").read_text(encoding="utf-8")).remaining}
        # The Task cell holds nothing, so the lift leaves it as written.
        self.assertEqual(
            ("OWNER: which side", "bug", "after #1690"),
            (rows[1701].cells[db.TASK], rows[1701].cells[db.LABELS], rows[1701].cells[db.DEPENDS]))
        for held in (1700, 1702, 1703, 1704):
            with self.subTest(held=held):
                self.assertIn("OWNER", rows[held].cells[db.DEPENDS])
        # A hand-back from before `decided` was kept, or a run it cannot read, holds the row rather than free it.
        state = dr.load_state(state_dir())
        del state["groups"]["Z1"]["decided"]
        dr.save_state(state_dir(), state)
        self.assertEqual(
            [f"held #1700: given back by run {RUN}, which kept no record of its decisions, and no "
             "decision is dated after it"],
            cli("lift").splitlines())
        unread = state_dir("20261101-230000")
        unread.mkdir()
        (unread / "state.json").write_text("not json", encoding="utf-8")
        self.assertTrue(cli("lift").startswith("held #1700: run 20261101-230000's state.json cannot be read"))
        unread.joinpath("state.json").unlink()
        unread.rmdir()
        # A decision since the hand-back answers it, dated after that run's day where no record says what it had.
        shutil.rmtree(state_dir(later) / "bodies")
        text[1700] = f"{decided}- 2026-11-02: Q: Denied? A: Lifted\n"
        self.assertEqual(["freed #1700: depends on none"], cli("lift").splitlines())

    def test_tasks_lift_keeps_what_another_session_writes_during_its_github_reads(self):
        decided = "Title\nBody\n\n## Owner decisions\n\n- 2026-11-01: Q: Which side? A: The left one\n"
        text = {1700: decided, 1701: decided, 1702: decided}
        held = [line(depends="OWNER", number=n, gid=f"Z{n - 1699}") for n in text]
        # Another session takes 1700's row out of Remaining and marks 1702 again, during the read named.
        remarked = line(depends="OWNER; after #1690", number=1702, gid="Z3")
        dr.save_state(state_dir(), {"run": RUN, "conducted": True, "groups": {}})

        def lifted(source, meanwhile):
            if (state_dir() / "bodies").exists():
                shutil.rmtree(state_dir() / "bodies")
            Path("todo.md").write_text(tasks_of(*held), encoding="utf-8", newline="")

            def reads(name, answer):
                def read(*args):
                    if name == source:
                        Path("todo.md").write_text(meanwhile, encoding="utf-8", newline="")
                    return answer(*args)
                return read
            said = run_cli(
                ["tasks", "lift", "--tasks", "todo.md", "--run", RUN],
                body_source=reads("bodies", text.get),
                open_source=reads("open", lambda: db.OpenIssues(text, labels={n: {"bug"} for n in text})),
                branch_source=NO_BRANCH).splitlines()
            return said, Path("todo.md").read_text(encoding="utf-8")

        for source in ("open", "bodies"):
            with self.subTest(source=source):
                said, after = lifted(source, tasks_of(held[1], remarked))
                self.assertEqual(
                    [
                        "freed #1701: depends on none",
                        "held #1702: its row changed while its answer was "
                        "read; the next tasks lift judges it"],
                    said)
                self.assertEqual(tasks_of(line(depends="none", number=1701, gid="Z2"), remarked), after)

    def test_tasks_lift_writes_nothing_where_it_frees_no_row(self):
        text = {1700: "Title\nBody"}
        dr.save_state(state_dir(), {"run": RUN, "conducted": True, "groups": {}})
        Path("todo.md").write_text(tasks_of(line(depends="OWNER")), encoding="utf-8", newline="")
        with mock.patch.object(db, "_replace", wraps=db._replace) as replace:
            self.assertEqual(
                "",
                run_cli(
                    ["tasks", "lift", "--tasks", "todo.md", "--run", RUN],
                    body_source=text.get,
                    open_source=lambda: db.OpenIssues(text, labels={1700: {"bug"}}),
                    branch_source=NO_BRANCH))
        self.assertNotIn("todo.md", [str(call.args[1]) for call in replace.call_args_list])

    def test_a_conducted_night_prints_the_answer_on_a_blocked_row_beside_it(self):
        # `lift` knew the human wait alone, so an answer on a row another issue blocked never reached the rebuild.
        old, new = "- 2026-11-01: Q: Wait for it? A: Yes", "- 2026-11-02: Q: And now? A: It is settled there, go on"
        hold = "- 2026-11-03 (holds): Q: Rewrite history? A: Not at night"

        def text(*answers):
            return "\n".join(("Title\nBody\n\n## Owner decisions\n", *answers, ""))
        bodies = {
            1700: text(old, new),
            1701: text(new),
            1702: "Title\nBody",
            1703: text(new, hold),
            1704: text(new),
            1705: text(new),
            1706: text(new)}
        labels = {**{n: {"bug"} for n in bodies}, 1706: {"bug", "paused"}}
        rows = (
            line(depends="own/api#12"),
            line(depends="none", number=1701, gid="Z2"),
            line(depends="own/api#12", number=1702, gid="Z3"),
            line(depends="own/api#12", number=1703, gid="Z4"),
            line(depends="own/api#12", number=1704, gid="Z5"),
            line(depends="OWNER; #1702", number=1705, gid="Z6"),
            line(depends="own/api#12", number=1706, gid="Z7"))
        dr.save_state(state_dir(), {"run": RUN, "conducted": True, "groups": {}})
        Path("todo.md").write_text(tasks_of(*rows), encoding="utf-8", newline="")
        out = run_cli(
            ["tasks", "lift", "--tasks", "todo.md", "--run", RUN],
            body_source=bodies.get,
            open_source=lambda: db.OpenIssues(bodies, labels=labels, foreign=lambda *_: "OPEN"),
            branch_source=NO_BRANCH,
            owned_source=lambda: {n for n in bodies if n != 1704}).splitlines()
        self.assertEqual(
            [
                "freed #1705: depends on #1702",
                f"answered #1700: depends on open own/api#12; its newest decision: {new[2:]}",
                f"answered #1705: depends on open #1702; its newest decision: {new[2:]}"],
            out)

    def test_an_answered_row_whose_issue_dropped_its_dependency_launches_the_next_night(self):
        decided = "\n\n## Owner decisions\n\n- 2026-11-01: Q: Wait for it? A: No, it is settled there\n"
        texts = [f"Do `x/y.cs`{decided}", "Do `x/y.cs`\n\n## Depends on\n\nown/api#12\n"]
        listed = db.OpenIssues({1711}, labels={1711: {"bug"}}, foreign=lambda *_: "OPEN")

        def cli(*argv, **sources):
            return run_cli(
                [*argv],
                body_source={1711: f"Title\n{texts[0]}"}.get,
                open_source=lambda: listed,
                branch_source=NO_BRANCH,
                **sources).splitlines()
        for run, reconciled, ending in ((RUN, False, "end: drained"), ("20261102-220000", True, "launch: A1")):
            with self.subTest(reconciled=reconciled):
                dr.save_state(state_dir(run), {"run": run, "pairs": 2, "lang": "en", "conducted": True, "groups": {}})
                Path("todo.md").write_text(
                    tasks_of(line(depends="own/api#12", number=1711, gid="A1")),
                    encoding="utf-8",
                    newline="")
                if reconciled:
                    with mock.patch.object(db, "task_list", return_value=Path("todo.md")), \
                            mock.patch.object(db, "main_checkout", return_value=Path(".")):
                        said = cli(
                            "tasks",
                            "reconcile",
                            sections_source=lambda: {1711: texts},
                            merged_source=NO_BRANCH,
                            issues_source=lambda: {1711: db.Issue(1711, "Do it", True, ("bug",))})
                    self.assertIn(
                        "dropped own/api#12 from #1711's Depends on: its issue named it there and no "
                        "longer does",
                        said)
                self.assertEqual(
                    not reconciled,
                    any(text.startswith("answered #1711: ") for text in
                        cli("tasks", "lift", "--tasks", "todo.md", "--run", run)))
                self.assertEqual(ending, cli("wake", run, "--tasks", "todo.md", "--today", "2026-11-02")[-1])

    def test_a_row_answered_before_a_conducted_night_is_freed_by_every_cell_the_rebuild_mends(self):
        # `reconcile` leaves a row already in Remaining as it was, so either cell it mends holds it; Task does not.
        freed = {"labels": "code", "depends": "none", "task": "Do `x/y.cs`"}
        for cells, ready in (
            ({}, True),
            ({"labels": "code, question"}, False),
            ({"depends": "OWNER"}, False),
            ({"task": "OWNER: which"}, True)
        ):
            with self.subTest(left=cells):
                group = db.groups(db.parse_tasks(tasks_of(line(**{**freed, **cells}))))[0]
                self.assertEqual(ready, db.ready(group, {1700}, NOW.date())[0])
        runbook = " ".join((Path(dr.__file__).parent.parent / "commands" / "dispatch.md").read_text(
            encoding="utf-8").split())
        rebuild = runbook[runbook.index("tasks reconcile` applies"):runbook.index("tasks rewrite --tasks")]
        # The release is the helper's, so a dispatcher that skips reading an answer cannot leave its row held.
        for said in (
            "--conducted",
            "dispatch_board.py tasks lift --tasks <list> --run <run>",
            "`question`",
            "`unanswered`"
        ):
            with self.subTest(said=said):
                self.assertIn(said, rebuild)


class WakeTests(InRoot):
    BODIES = {
        1682: "touches definitions.json",
        1683: "deploy/rabbitmq/definitions.json",
        1681: "src/gateway/program.cs",
        1685: "a.cs",
        1686: "b.cs",
        1440: "docs/x.md"}

    def wake(self, text=FIXTURE, pairs=2, **sources):
        if not (state_dir() / "state.json").is_file():
            dr.save_state(state_dir(), {"run": RUN, "pairs": pairs, "lang": "en", "groups": {}})
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                **{
                    "body_source": lambda n: self.BODIES.get(n, ""),
                    "open_source": lambda: {1440},
                    "branch_source": NO_BRANCH,
                    **sources}).splitlines()

    def test_the_night_takes_the_rest_of_a_landed_part_and_the_merged_group_holds_no_file(self):
        # A1 merged 1 and 2 and left 2 open; B1 takes 2's rest, so A1's `a.cs` is free while B1 runs.
        first = [line(number=1, gid="A1", task="Do `a.cs`"), line(number=2, gid="A1", task="Do `b.cs`")]
        rest = line(number=2, gid="B1", task="Do the rest of `b.cs`")
        other = line(number=3, gid="C1", task="Do `a.cs`")
        record(RUN, "A1", status="done", closed_from="verified", issues=[1, 2], keys=["#1", "#2"], rows=first)
        self.assertEqual("launch: B1 C1", self.wake(tasks_of(rest, other))[-1])
        record(RUN, "B1", status="running", issues=[2], keys=["#2"], rows=[rest])
        moved = db.move_to_in_progress(
            tasks_of(rest, other),
            db.groups(db.parse_tasks(tasks_of(rest)))[0],
            "fix/b",
            ".claude/worktrees/b",
            db.date(2026, 11, 1))
        self.assertEqual("launch: C1", self.wake(moved)[-1])

    def test_a_night_whose_last_executor_was_lent_launches_nothing_and_ends_with_what_it_runs(self):
        a1 = "| 1 | A1 | 1711 | Fix `src/a/x.cs` | code | none | Opus | none |"
        state = {"run": RUN, "pairs": 1, "lang": "en", "conducted": True, "lent": True, "groups": {}}
        dr.save_state(state_dir(), state)
        record(RUN, "S8", status="running")
        said = "pool: the conductor gave this night's last executor to another repository, so nothing launches"
        lines = self.wake(tasks_of(a1))
        self.assertEqual(("launch: none", True, True), (lines[-1], "free slots: 0" in lines, said in lines))
        self.assertEqual(0, dr.load_state(state_dir())["woke_pairs"])
        self.assertIn("refused: pool: ", run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "A1"]))
        dr.save_state(state_dir(), state)
        lines = self.wake(tasks_of(a1))
        self.assertEqual(("end: held", True), (lines[-1], said in lines))
        # The mark is a conductor's alone.
        dr.save_state(state_dir(), {**state, "conducted": False})
        self.assertEqual("launch: A1", self.wake(tasks_of(a1))[-1])

    def test_a_conducted_night_lowered_after_its_wake_moves_no_group_past_its_pairs(self):
        # The conductor lowered the night from 2 to 1 between the `wake` that named A1 and B1 and their moves.
        a1 = "| 1 | A1 | 1711 | Fix `src/a/x.cs` | code | none | Opus | none |"
        b1 = "| 1 | B1 | 1712 | Fix `src/b/z.cs` | code | none | Opus | none |"
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "conducted": True, "groups": {}})
        self.assertEqual("launch: A1 B1", self.wake(tasks_of(a1, b1))[-1])

        def pairs(number):
            dr.save_state(state_dir(), {**dr.load_state(state_dir()), "pairs": number})
        pairs(1)
        self.assertEqual("", run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "A1"]))
        listed = Path("todo.md").read_text(encoding="utf-8")
        refused = run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "B1"])
        self.assertIn(
            "refused: pool: the conductor lowered this night to 1, all held by the groups it runs or "
            "moved; B1 stays in Remaining",
            refused)
        # Never moved, so nothing goes `tasks back` and no row is marked for the owner.
        self.assertEqual(listed, Path("todo.md").read_text(encoding="utf-8"))
        self.assertNotIn("B1", dr.load_state(state_dir())["groups"])
        self.assertNotIn("OWNER", next(text for text in listed.splitlines() if "| B1 |" in text))
        pairs(2)
        self.assertEqual("", run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "B1"]))
        # A night the owner started is never lowered, and is never refused by this count either.
        self.assertIsNone(dr.over_pool({"pairs": 1, "groups": {"A1": {"rows": []}}}, "B1"))

    def test_a_wake_with_two_ready_groups_and_two_free_pairs_launches_both_or_records_why_not(self):
        # A night's wake launched two groups of four while two more stood ready, and nothing a conductor reads said why.
        a5 = line(number=1685, gid="A5", task="Do `a.cs`", depends="after #1001")
        i1 = line(number=1686, gid="I1", task="Do `b.cs`", depends="after #1001")
        self.assertEqual("launch: A5 I1", self.wake(tasks_of(a5, i1))[-1])
        self.assertEqual({}, dr.load_state(state_dir())["held_back"])
        beside = line(number=1686, gid="I1", task="Do `a.cs`", depends="after #1001")
        self.assertEqual("launch: A5", self.wake(tasks_of(a5, beside))[-1])
        self.assertEqual({"I1": "overlaps A5"}, dr.load_state(state_dir())["held_back"])
        third = line(number=1440, gid="J1", task="Do `c.cs`", depends="none")
        self.assertEqual("launch: A5 I1", self.wake(tasks_of(a5, i1, third))[-1])
        self.assertEqual({"J1": "no slot left"}, dr.load_state(state_dir())["held_back"])
        # A wake that ends before its pick holds nothing back by choice, so the last one's reasons do not stand.
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        self.assertEqual("end: stop-file", self.wake(tasks_of(a5, beside))[-1])
        self.assertEqual({}, dr.load_state(state_dir())["held_back"])

    def test_a_small_batch_waits_for_the_ready_work_and_says_so(self):
        a1 = line(number=1685, gid="A1", task="Do `a.cs`", labels="medium")
        low = line(number=1686, gid="L1", task="Low findings batch", labels="bug, low")

        def listed(count):
            return {"open_source": lambda: db.OpenIssues(
                {1685, 1686},
                batches={1686},
                items=lambda n: [db.date(2026, 11, 1)] * count)}
        held = "a low findings batch of 1 open item, held while other work is ready"
        self.assertEqual("launch: A1", self.wake(tasks_of(a1, low), **listed(1))[-1])
        self.assertEqual({"L1": held}, dr.load_state(state_dir())["held_back"])
        for command in (["report", RUN], ["result", "--run", RUN]):
            with self.subTest(command=command):
                said = run_cli([*command, "--tasks", "todo.md", "--today", "2026-11-01"], **listed(1))
                self.assertIn(
                    held,
                    said if command[0] == "report"
                    else (state_dir() / "result.json").read_text(encoding="utf-8"))
        self.assertEqual("launch: A1 L1", self.wake(tasks_of(a1, low), **listed(5))[-1])
        # Alone on the list it launches whatever it holds, so the night never ends drained over it.
        self.assertEqual("launch: L1", self.wake(tasks_of(low), **listed(1))[-1])
        # The hold is a group's, so step 0 is told to give the batch one of its own.
        runbook = (Path(dr.__file__).parent.parent / "commands" / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("a `Low findings batch` issue in a group of its own", " ".join(runbook.split()))

    def test_a_night_told_to_speed_up_starts_what_economy_held_and_stops_nothing(self):
        a1 = line(number=1685, gid="A1", task="Do `src/run.py`")
        b1 = line(number=1686, gid="B1", task="Do `src/run.py` too")
        low = line(number=1440, gid="L1", task="Low findings batch", labels="bug, low")
        listed = {"open_source": lambda: db.OpenIssues(
            {1440, 1685, 1686},
            batches={1440},
            items=lambda n: [db.date(2026, 11, 1)])}
        self.assertEqual("launch: A1", self.wake(tasks_of(a1, b1, low), pairs=3, **listed)[-1])
        self.assertEqual("economy", dr.load_state(state_dir())["woke_mode"])
        record(RUN, "A1", status="running", issues=[1685], keys=["#1685"], rows=[a1])
        moved = db.move_to_in_progress(
            tasks_of(a1, b1, low),
            db.groups(db.parse_tasks(tasks_of(a1)))[0],
            "fix/a",
            ".claude/worktrees/a",
            db.date(2026, 11, 1))
        self.assertEqual("launch: none", self.wake(moved, **listed)[-1])
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "mode": "speed"})
        said = self.wake(moved, **listed)
        self.assertEqual(("running: A1", "launch: B1 L1"), (said[1], said[-1]))
        self.assertEqual("running", dr.load_state(state_dir())["groups"]["A1"]["status"])
        # Back in economy the next wake holds them again, and A1 still runs.
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "mode": "economy"})
        said = self.wake(moved, **listed)
        self.assertEqual(("running: A1", "launch: none"), (said[1], said[-1]))

    def test_a_recurring_red_mains_cause_launches_ahead_of_the_nights_other_work(self):
        # A cause that turns `main` red again is removed before the rest of the night.
        a1 = line(number=1685, gid="A1", task="Do `a.cs`")
        b1 = line(number=1686, gid="B1", task="Do `b.cs`", wave=2)
        self.assertEqual("launch: A1", self.wake(tasks_of(a1, b1), pairs=1)[-1])
        # The run keeps the text it read; a fresh one reads the recurrence's title.
        shutil.rmtree(state_dir() / "bodies")
        recurs = {**self.BODIES, 1686: "A red main's cause recurs: FAIL: test_x (m.C)\nb.cs"}
        with mock.patch.object(self, "BODIES", recurs):
            self.assertEqual("launch: B1", self.wake(tasks_of(a1, b1), pairs=1)[-1])
            self.assertEqual({"A1": "no slot left"}, dr.load_state(state_dir())["held_back"])

    def test_an_open_main_is_red_issue_holds_what_would_have_launched(self):
        # blueprint-backend's run 20261109-093606: `launch: J2` beside the issue that had just stopped J1 at step 6.
        self.assertEqual("launch: S1 S3", self.wake()[-1])
        red = ["main is red: #1895 u1", "main is red: #1896 u2"]
        lines = self.wake(red_source=lambda: red)
        self.assertEqual([*red, "launch: none"], lines[-3:])
        self.assertEqual(1, sum(text.startswith("launch:") for text in lines), lines)
        self.assertEqual("launch: S1 S3", self.wake()[-1], "a later wake reads it again, so a green main launches")

    def test_the_group_holding_the_one_red_issue_is_all_a_red_main_launches(self):
        red = ["main is red: #1681 u1"]
        self.assertEqual([*red, "launch: S3"], self.wake(red_source=lambda: red)[-2:])
        self.assertEqual({"M1", "M2", "S1"}, set(dr.load_state(state_dir())["held_back"]))
        self.assertEqual("main is red, and only its fix launches", dr.load_state(state_dir())["held_back"]["S1"])
        # S1 holds a second row beside the red issue, so it is no fix and nothing launches.
        beside = ["main is red: #1682 u1"]
        self.assertEqual([*beside, "launch: none"], self.wake(red_source=lambda: beside)[-2:])
        # Two open: landing on one goes over the other, so nothing launches.
        two = [*red, "main is red: #1895 u2"]
        self.assertEqual([*two, "launch: none"], self.wake(red_source=lambda: two)[-3:])

    def test_a_wake_keeps_which_red_it_held_groups_for_and_what_held_each_beside_it(self):
        red = ["main is red: #1681 u1"]
        fix = line(number=1681, gid="S3", task="main is red")
        beside = line(number=1685, gid="A1", task="Do `src/gateway/program.cs`")
        free = line(number=1686, gid="B1", task="Do `b.cs`")
        text = tasks_of(fix, beside, free)
        with mock.patch.object(self, "BODIES", {1681: "src/gateway/program.cs"}):
            self.assertEqual("launch: S3", self.wake(text, red_source=lambda: red)[-1])
            self.assertEqual(
                {"issues": [1681], "held": {"A1": "overlaps S3", "B1": "no slot left"}},
                dr.load_state(state_dir())["woke_red"])
            # A line that names no issue has no close to wait for.
            self.wake(text, red_source=lambda: [*red, "main is red"])
            self.assertEqual({}, dr.load_state(state_dir())["woke_red"])
            self.wake(text, red_source=lambda: red)
            self.wake(text)
        self.assertEqual({}, dr.load_state(state_dir())["woke_red"], "a green main holds nothing")

    def test_a_conducted_wake_frees_a_row_answered_during_the_night(self):
        # The conductor recorded the answer and lifted `question` after this night's step 0.5 had run.
        decided = "Title\nBody\n\n## Owner decisions\n\n- 2026-11-01: Q: Which side? A: The left one\n"
        held = line(
            depends="OWNER; after #1690",
            labels="code, question",
            task="OWNER: which side of `x/y.cs`",
            number=1711,
            gid="A1")

        def wake():
            with open("todo.md", "w", encoding="utf-8", newline="") as handle:
                handle.write(tasks_of(held))
            return run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source={1711: decided}.get,
                open_source=lambda: db.OpenIssues({1711: decided}, labels={1711: {"bug"}}),
                branch_source=NO_BRANCH).splitlines()
        for conducted, said, ending in (
            (False, [], "end: drained"),
            (True, ["freed #1711: depends on after #1690"], "launch: A1")
        ):
            with self.subTest(conducted=conducted):
                dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "conducted": conducted, "groups": {}})
                lines = wake()
                self.assertEqual(said, [text for text in lines if text.startswith("freed ")])
                self.assertEqual(ending, lines[-1])
                row = db.parse_tasks(Path("todo.md").read_text(encoding="utf-8")).remaining[0]
                self.assertEqual(not conducted, "OWNER" in row.cells[db.DEPENDS])
        # A row the night placed, a follow-up an executor filed, stays held whatever its body says.
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "placed": [1711]})
        lines = wake()
        self.assertEqual(([], "end: drained"), ([text for text in lines if text.startswith("freed ")], lines[-1]))

    def test_a_conducted_wake_keeps_a_row_marked_again_during_its_github_reads(self):
        # The wake freed by number on the list read again, so a newer mark went on an older answer and the row launched.
        decided = "Title\nBody\n\n## Owner decisions\n\n- 2026-11-01: Q: Which side? A: The left one\n"
        text = {1711: decided, 1712: decided}
        first, second = (line(depends="OWNER", task=f"Do `{name}.cs`", number=n, gid=gid)
                         for name, n, gid in (("a", 1711, "A1"), ("b", 1712, "B1")))
        remarked = line(depends="OWNER; after #1690", task="Do `b.cs`", number=1712, gid="B1")
        freed = line(depends="none", task="Do `a.cs`", number=1711, gid="A1")
        said = "held #1712: its row changed while its answer was read; the next wake judges it"
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "conducted": True, "groups": {}})
        for source in ("open", "bodies"):
            for before, meanwhile, after, lines in (
                    (
                        (first, second),
                        (first, remarked),
                        (freed, remarked),
                        ["freed #1711: depends on none", said, "launch: A1"]),
                    ((second,), (remarked,), (remarked,), [said, "end: drained"])):
                def reads(name, answer):
                    def read(*args):
                        if name == source:
                            Path("todo.md").write_text(tasks_of(*meanwhile), encoding="utf-8", newline="")
                        return answer(*args)
                    return read
                with self.subTest(source=source, rows=len(before)):
                    if (state_dir() / "bodies").exists():
                        shutil.rmtree(state_dir() / "bodies")
                    Path("todo.md").write_text(tasks_of(*before), encoding="utf-8", newline="")
                    out = run_cli(
                        ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                        body_source=reads("bodies", text.get),
                        open_source=reads("open", lambda: db.OpenIssues(text, labels={n: {"bug"} for n in text})),
                        branch_source=NO_BRANCH).splitlines()
                    self.assertEqual(
                        lines,
                        [shown for shown in out if shown.startswith(("freed ", "held "))]
                        + out[-1:])
                    self.assertEqual(tasks_of(*after), Path("todo.md").read_text(encoding="utf-8"))
        # The night does not end on such a row: the runbook wakes again, and that wake judges it.
        again = run_cli(
            ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=text.get,
            open_source=lambda: db.OpenIssues(text, labels={n: {"bug"} for n in text}),
            branch_source=NO_BRANCH).splitlines()
        self.assertEqual("launch: B1", again[-1])
        runbook = " ".join((Path(dr.__file__).parent.parent / "commands" / "dispatch.md").read_text(
            encoding="utf-8").split())
        self.assertIn("`end: stop-file` — below a `held #<n>` line, `wake` once more first;", runbook)

    def test_an_answer_marked_as_one_that_holds_frees_no_row_until_a_newer_one_does(self):
        # A decision ending "the row stays OWNER" freed its row at every wake, as a yes would.
        free = "- 2026-11-01: Q: Rewrite history? A: Yes"
        hold = "- 2026-11-01 (holds): Q: Rewrite history? A: Not at night"
        kept = ["held #1711: its newest decision, of 2026-11-01, keeps it the owner's"]
        freed = ["freed #1711: depends on none"]
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "conducted": True, "groups": {}})
        for answers, lifted, woken, ending in (
            ((hold,), kept, [], "end: drained"),
            ((free, hold), kept, [], "end: drained"),
            ((hold, free), freed, freed, "launch: A1")
        ):
            body = "\n".join(("Title\nBody\n\n## Owner decisions\n", *answers, ""))

            def cli(*argv):
                Path("todo.md").write_text(
                    tasks_of(line(depends="OWNER", number=1711, gid="A1")),
                    encoding="utf-8",
                    newline="")
                return run_cli(
                    [*argv, "--tasks", "todo.md"],
                    body_source={1711: body}.get,
                    open_source=lambda: db.OpenIssues({1711}, labels={1711: {"bug"}}),
                    branch_source=NO_BRANCH).splitlines()
            with self.subTest(answers=answers):
                if (state_dir() / "bodies").is_dir():
                    shutil.rmtree(state_dir() / "bodies")
                self.assertEqual(lifted, cli("tasks", "lift", "--run", RUN))
                lines = cli("wake", RUN, "--today", "2026-11-01")
                self.assertEqual((woken, ending), ([text for text in lines if text.startswith("freed ")], lines[-1]))

    def test_no_text_of_an_issue_the_owner_did_not_open_frees_its_row(self):
        # Its author, a workflow or another person, could write the section, and the lift read it as the owner's word.
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "conducted": True, "groups": {}})
        answer = "\n\n## Owner decisions\n\n- 2026-11-01: Q: Take it? A: Yes\n"
        texts = {
            1711: f"main went red\nRed at 1234567, by github-actions{answer}",
            1712: f"Please take this\nWritten by another person{answer}",
            1713: f"The owner's own\nBody{answer}",
            1714: "Please\nAnother person's\n\n## Owner decisions\n\n- 2026-11-01 (holds): Q: Take it? A: No\n"}
        listed = tasks_of(*(line(depends="OWNER", number=n, gid=f"A{n - 1710}") for n in texts))

        def cli(*argv):
            Path("todo.md").write_text(listed, encoding="utf-8", newline="")
            return run_cli(
                [*argv, "--tasks", "todo.md"],
                body_source=texts.get,
                open_source=lambda: db.OpenIssues(texts, labels={n: {"bug"} for n in texts}),
                branch_source=NO_BRANCH,
                owned_source=lambda: frozenset({1713})).splitlines()
        freed = ["freed #1713: depends on none"]
        self.assertEqual(freed, cli("tasks", "lift", "--run", RUN))
        lines = cli("wake", RUN, "--today", "2026-11-01")
        self.assertEqual((freed, "launch: A3"), ([text for text in lines if text.startswith("freed ")], lines[-1]))

    def test_no_answer_frees_a_row_labelled_agent_skip(self):
        # `wake` printed `freed` for a history rewrite whose issue says no agent takes it, and wrote its OWNER away.
        body = "Title\nBody\n\n## Owner decisions\n\n- 2026-11-01: Q: Rewrite it? A: By hand\n"
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "conducted": True, "groups": {}})
        for depends in ("OWNER", "OWNER; by hand"):
            for cell, live in (
                ("bug, agent-skip", {"bug", "agent-skip"}),
                ("bug", {"bug", "agent-skip"}),
                ("bug, agent-skip", {"bug"})
            ):
                listed = tasks_of(line(depends=depends, labels=cell, number=1711, gid="A1"))

                def cli(*argv):
                    Path("todo.md").write_text(listed, encoding="utf-8", newline="")
                    said = run_cli(
                        [*argv, "--tasks", "todo.md"],
                        body_source={1711: body}.get,
                        open_source=lambda: db.OpenIssues({1711}, labels={1711: live}),
                        branch_source=NO_BRANCH).splitlines()
                    self.assertEqual(listed, Path("todo.md").read_text(encoding="utf-8"))
                    return said
                with self.subTest(depends=depends, cell=cell, live=live):
                    self.assertEqual([], cli("tasks", "lift", "--run", RUN))
                    lines = cli("wake", RUN, "--today", "2026-11-01")
                    self.assertEqual(
                        ([], "end: drained"),
                        ([text for text in lines if text.startswith("freed ")], lines[-1]))

    def test_a_placed_row_is_freed_once_its_launched_group_gave_it_back_and_an_answer_followed(self):
        # An issue one night filed, placed, launched and handed back stood on OWNER after its answer.
        first, second = "- 2026-11-01: Q: Which side? A: The left one", "- 2026-11-01: Q: And now? A: As it stands"
        back = {
            "status": "returned",
            "closed_from": "handed-back",
            "reason": "which side?",
            "issues": [1711],
            "keys": ["#1711"],
            "decided": {"1711": [first]}}
        left = {
            **back,
            "status": "done",
            "closed_from": "verified",
            "reason": None,
            "decisions": ["#1711 left open: which side?"]}
        refused = {**back, "closed_from": None, "launched": None, "issues": None}
        unstarted = {**back, "closed_from": dr.PRE_LAUNCH}
        sent = {"worktree": ".claude/worktrees/a1", "branch": "fix/a1", "issues": [1711]}
        both = f"{first}\n{second}"
        for name, entry, answers, freed in (
                ("given back and answered", back, both, True),
                ("a merge left it open, and answered", left, both, True),
                ("given back and not answered", back, first, False),
                ("given back with no reason, and not answered", {**back, "reason": None}, first, False),
                ("given back with no record of its decisions", {**back, "decided": {}}, both, False),
                ("never launched", None, both, False),
                ("its launch refused", refused, both, False),
                ("its executor never started", unstarted, both, False),
                ("a relaunch that never started after a session that ran", {**unstarted, "absorbed": "t"}, both, True),
                ("launched, and refused when launched again", {**refused, "sent_back": sent}, both, True)):
            for berserk in (False, True):
                with self.subTest(name, berserk=berserk):
                    if state_dir().is_dir():
                        shutil.rmtree(state_dir())
                    dr.save_state(
                        state_dir(),
                        {
                            "run": RUN,
                            "pairs": 2,
                            "lang": "en",
                            "conducted": True,
                            "berserk": berserk,
                            "placed": [1711],
                            "groups": {}})
                    if entry is not None:
                        record(RUN, "A1", **entry)
                    with open("todo.md", "w", encoding="utf-8", newline="") as handle:
                        handle.write(tasks_of(line(
                            depends=f"OWNER, {db.SENT_BACK}" if berserk else "OWNER",
                            labels="code",
                            task="Do `x/y.cs`",
                            number=1711,
                            gid="A1")))
                    body = f"Title\nBody\n\n## Owner decisions\n\n{answers}\n"
                    lines = run_cli(
                        ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                        body_source={1711: body}.get,
                        open_source=lambda: db.OpenIssues({1711}, labels={1711: {"bug"}}),
                        branch_source=NO_BRANCH).splitlines()
                    self.assertEqual(
                        ["freed #1711: depends on none"] if freed else [],
                        [text for text in lines if text.startswith("freed ")])
                    self.assertEqual("launch: A1" if freed else "end: drained", lines[-1])

    def test_a_rest_placed_for_the_owner_waits_for_a_decision_its_merge_did_not_have(self):
        # A part landed, its rest was placed with OWNER, and the same night's wake freed it on an older answer.
        first, second = "- 2026-11-01: Q: Which side? A: The left one", "- 2026-11-01: Q: And the rest? A: Do it"
        later = "20261102-220000"

        def cli(*argv, answers):
            body = f"Title\nBody\n\n## Owner decisions\n\n{answers}\n"
            return run_cli(
                [*argv, "--tasks", "todo.md"],
                body_source={1711: body}.get,
                open_source=lambda: db.OpenIssues({1711}, labels={1711: {"bug"}}),
                branch_source=NO_BRANCH).splitlines()
        for depends, answers, freed, ending in (
                ("OWNER", first, [], "end: drained"),
                (None, first, [], "end: drained"),
                ("OWNER", f"{first}\n{second}", ["freed #1711: depends on none"], "launch: D1"),
                ("none", first, [], "launch: D1")):
            with self.subTest(depends=depends, answers=answers):
                for run in (RUN, later):
                    if state_dir(run).is_dir():
                        shutil.rmtree(state_dir(run))
                dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "conducted": True, "groups": {}})
                record(
                    RUN,
                    "A4",
                    status="done",
                    closed_from="verified",
                    issues=[1711],
                    keys=["#1711"],
                    decided={"1711": [first]},
                    decisions=["#1711 part landed: the hook; left: the other repository"])
                Path("todo.md").write_text(tasks_of(), encoding="utf-8", newline="")
                cells = {"task": "Do `x/y.cs`", "labels": "bug", "model": "Opus", "conflicts": "none"}
                (state_dir() / "place-1711.json").write_text(
                    json.dumps(cells if depends is None else {**cells, "depends": depends}),
                    encoding="utf-8")
                self.assertEqual([], cli("tasks", "place", "--run", RUN, "1", "D1", "1711", answers=answers))
                placed = Path("todo.md").read_text(encoding="utf-8")
                lines = cli("wake", RUN, "--today", "2026-11-01", answers=answers)
                self.assertEqual((freed, ending), ([text for text in lines if text.startswith("freed ")], lines[-1]))
                # A later night's step 0.5 reads the same row, and says why it is held without calling it unanswered.
                Path("todo.md").write_text(placed, encoding="utf-8", newline="")
                dr.save_state(state_dir(later), {"run": later, "conducted": True, "groups": {}})
                held = [f"held #1711: a merge of run {RUN} left it open, and no owner's decision is recorded since"]
                self.assertEqual(
                    freed or (held if depends != "none" else []),
                    cli("tasks", "lift", "--run", later, answers=answers))

    def test_a_body_edited_during_the_night_reaches_the_next_wake(self):
        # The run's copy of a body is kept only while the list's `updatedAt` stands still.
        self.wake()
        texts, stamps, calls = dict(self.BODIES), {n: "t1" for n in self.BODIES}, []

        def wake():
            listed = db.OpenIssues({1440}, known=set(texts), updated=dict(stamps))
            with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
                return run_cli(
                    ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                    body_source=lambda n: calls.append(n) or texts.get(n, ""),
                    open_source=lambda: listed,
                    branch_source=NO_BRANCH).splitlines()
        self.assertEqual("launch: S1 S3", wake()[-1])
        self.assertEqual(sorted(self.BODIES), sorted(calls))
        calls.clear()
        self.assertEqual("launch: S1 S3", wake()[-1])
        self.assertEqual([], calls)
        texts[1682], stamps[1682] = "touches src/gateway/program.cs", "t2"
        self.assertEqual("launch: S1 M1", wake()[-1], "S1 now claims S3's file, so the two do not run together")
        self.assertEqual([1682], calls)

    def test_a_body_that_reaches_claude_launches_on_a_plain_night(self):
        with mock.patch.dict(self.BODIES, {1682: "fix `payload/.claude/scripts/dispatch_board.py`"}):
            lines = self.wake()
        self.assertEqual("launch: S1 S3", lines[-1])
        self.assertFalse([text for text in lines if text.startswith("released")], lines)

    def test_a_red_main_holds_beside_a_running_group_and_ends_no_night(self):
        record(RUN, "S9", status="running")
        lines = self.wake(red_source=lambda: ["main is red: #1 u"])
        self.assertIn("running: S9", lines)
        self.assertEqual(["main is red: #1 u", "launch: none"], lines[-2:])

    def test_a_read_that_cannot_say_main_is_green_launches_nothing(self):
        def failed():
            raise db.Refusal("main-red-open.sh exited 2: cannot list the open issues")
        printed = "\n".join(self.wake(red_source=failed))
        self.assertIn("refused: main-red-open.sh exited 2", printed)
        self.assertNotIn("launch:", printed)

    def test_a_night_with_nothing_to_launch_does_not_read_it(self):
        def failed():
            raise AssertionError("no launch is at stake, so a failed read must not cost this wake its ending")
        self.assertEqual("end: drained", self.wake(tasks_of(line(depends="OWNER")), red_source=failed)[-1])
        record(RUN, "S9", status="running")
        self.assertEqual("launch: none", self.wake(tasks_of(line(depends="OWNER")), red_source=failed)[-1])

    def test_the_command_line_reads_the_helper_from_the_root_it_was_given(self):
        with mock.patch.object(db, "main_red", return_value=["main is red: #1 u"]) as read:
            lines = self.wake(red_source=None)
        read.assert_called_once_with(".")
        self.assertEqual(["main is red: #1 u", "launch: none"], lines[-2:])

    def test_the_runbook_says_what_a_red_main_asks_of_the_dispatcher(self):
        runbook = " ".join((Path(dr.__file__).parent.parent / "commands" / "dispatch.md").read_text(
            encoding="utf-8").split())
        loop = runbook[runbook.index("2. **The night loop.**"):runbook.index("**Launch a group**")]
        self.assertIn("`main is red: #<n> <url>`", loop)
        self.assertIn(
            "no rerun, no close and no revert from this session: the rerun is `main-red-retry.yml`'s "
            "or the owner's, the revert the fix executor's or the owner's, the close any of the three's",
            loop)
        self.assertIn("each `main is red` line a `wake` held on, under *Needs a human*", runbook)

    def test_a_stop_file_ends_the_night_on_the_next_wake(self):
        self.assertEqual("launch: S1 S3", self.wake()[-1])
        (state_dir() / "STOP").write_text("anything at all", encoding="utf-8")
        lines = self.wake()
        self.assertEqual("stop file: yes", lines[0])
        self.assertEqual("end: stop-file", lines[-1])

    def test_wake_with_nothing_ready_and_nothing_running_is_drained(self):
        lines = self.wake(tasks_of(line(depends="OWNER"), line(number=1701, gid="Z2", labels="question")))
        self.assertEqual(
            ["stop file: no", "running: none", "free slots: 2", "weekly: not read, no source is set", "end: drained"],
            lines)
        record(RUN, "S9", status="running")
        lines = self.wake(tasks_of(line(depends="OWNER")))
        self.assertEqual("launch: none", lines[-1])

    def test_a_ready_group_only_another_sessions_row_holds_is_not_drained(self):
        # FIXTURE's In progress row is another session's and names the dispatch plan, so a group on it is held.
        held = line(task="Fix `docs/superpowers/plans/2026-11-01-dispatch.md`")
        said = self.wake(tasks_of(held))
        self.assertRegex(said.pop(4), r"^row owed \(not filed\) on chore/dispatch-command holds Z1 since \d{4}-")
        self.assertEqual(
            ["stop file: no", "running: none", "free slots: 2", "weekly: not read, no source is set", "end: held"],
            said)
        self.assertEqual("launch: Z1", self.wake(tasks_of(line()))[-1])
        self.assertEqual("end: drained", self.wake(tasks_of(line(depends="OWNER")))[-1])

    def test_the_runbook_names_every_ending_wake_prints(self):
        # Read from the source, so an ending added later fails here until the night loop says what it means.
        endings = set(re.findall(r'"(end: [a-z-]+)"', Path(dr.__file__).read_text(encoding="utf-8")))
        self.assertEqual({"end: drained", "end: held", "end: week", "end: account", "end: stop-file"}, endings)
        runbook = " ".join((Path(dr.__file__).parent.parent / "commands" / "dispatch.md").read_text(
            encoding="utf-8").split())
        loop = runbook[runbook.index("2. **The night loop.**"):runbook.index("**Launch a group**")]
        for ending in sorted(endings):
            with self.subTest(ending=ending):
                self.assertIn(f"`{ending}`", loop)

    def test_wake_offers_no_more_than_pairs_minus_running(self):
        record(RUN, "S9", status="window", pid=os.getpid())
        lines = self.wake()
        self.assertIn("running: S9", lines)
        self.assertIn("free slots: 1", lines)
        self.assertEqual("launch: S1", lines[-1])
        record(RUN, "S8", status="relaunch")
        self.assertEqual(["free slots: 0", "weekly: not read, no source is set", "launch: none"], self.wake()[-3:])

    def test_wake_counts_the_unplaced_rows_when_it_launches_nothing(self):
        # Night 20261208-205938: `launch: none` beside a free place, with two rows unplaced and unnamed.
        record(RUN, "S9", status="running")
        held = [line(number=1701, gid="U1", depends=db.UNPLACED), line(number=1702, gid="U2", depends=db.UNPLACED)]
        lines = self.wake(tasks_of(line(depends="OWNER"), *held))
        self.assertEqual(
            ["free slots: 1", "weekly: not read, no source is set", "unplaced: 2, #1701 #1702", "launch: none"],
            lines[-4:])
        self.assertEqual("launch: none", self.wake(tasks_of(line(depends="OWNER")))[-1])
        self.assertFalse(any(text.startswith("unplaced:") for text in self.wake(tasks_of(line(depends="OWNER")))))
        # A watch another process runs is named, so the dispatcher starts no second one.
        self.assertNotIn("watch: running", self.wake())
        (state_dir() / dr.WATCH_PID).write_text(f"{os.getppid()}\n", encoding="utf-8")
        self.assertIn("watch: running", self.wake())

    def test_the_runbook_starts_a_watch_and_places_what_to_place_prints(self):
        runbook = " ".join((Path(dr.__file__).parent.parent / "commands" / "dispatch.md").read_text(
            encoding="utf-8").split())
        loop = runbook[runbook.index("2. **The night loop.**"):runbook.index("3. **The morning report.**")]
        for named in (
            "`unplaced: <k>",
            "`watch: running`",
            "dispatch_board.py watch <run> --tasks <list>",
            "dispatch_board.py to-place --tasks <list> --run <run>",
            "but a `held` one",
            "`to place: ",
            "`ended unseen: <g>, …`",
            "`running: none`",
            "`stop file: yes`",
            "`watched ",
            "`pairs: <k> to <m>`",
            "`ready: #<n> …`",
            "A `pool:` refusal of `tasks move` marks nothing; a fork refused on the unused worktree it left is made"
        ):
            with self.subTest(named=named):
                self.assertIn(named, loop)
        # Its own paragraph, never inside *Launch a group*, which a `launch: none` never reaches.
        watched = loop[loop.index("**A free slot is watched**"):loop.index("**Launch a group**")]
        self.assertIn("`launch: none` included", watched)
        # A conducted night watches with every slot taken, or a raised `pairs` waits for an executor's exit.
        self.assertIn("or on a conducted night,", watched)
        self.assertIn("dispatch_board.py watch <run> --tasks <list>", watched)

    def test_wake_leaves_a_closed_issues_unplaced_row_out_of_its_count(self):
        # The placement after an exit takes no closed issue's row, so the count names only what it will take.
        record(RUN, "S9", status="running")
        held = [line(number=1701, gid="U1", depends=db.UNPLACED), line(number=1702, gid="U2", depends=db.UNPLACED)]
        listed = db.OpenIssues({1440}, known={1440, 1701})
        self.wake(tasks_of(line(depends="OWNER"), *held))
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            lines = run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=lambda: listed,
                branch_source=NO_BRANCH).splitlines()
        self.assertEqual(["unplaced: 1, #1702", "launch: none"], lines[-2:])

    def test_a_week_limit_ends_the_night_until_it_resets(self):
        record(RUN, "S9", status="week")
        self.assertEqual("end: week", self.wake()[-1])
        record(RUN, "S9", status="week", resets_at=(NOW + timedelta(days=2)).isoformat())
        self.assertEqual("end: week", self.wake()[-1])
        self.assertIn(f"wait S9: the week resets {(NOW + timedelta(days=2)).isoformat()}", run_cli(["resume", RUN]))
        self.assertNotIn("relaunch S9", run_cli(["resume", RUN]))
        record(RUN, "S9", status="week", resets_at="whenever")
        self.assertIn("wait S9: the week resets unknown", run_cli(["resume", RUN]))
        # A run resumed after the reset relaunches the group, which holds its slot meanwhile.
        record(RUN, "S9", status="week", resets_at=(NOW - timedelta(minutes=1)).isoformat())
        self.assertEqual(
            ["running: S9", "free slots: 1", "weekly: not read, no source is set", "launch: S1"],
            [self.wake()[i] for i in (1, 3, 4, 5)])
        self.assertIn("relaunch S9", run_cli(["resume", RUN]))
        task_text("S9")
        with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "print('{}')"]):
            self.assertEqual("", run_cli(["run", RUN, "S9"], open_source=lambda: {1709}))
        self.assertTrue((state_dir() / "S9.session.json").is_file())
        self.assertIn("S9: relaunch - no result; exit 0", run_cli(["result", RUN, "S9"]))

    def test_an_account_the_api_refused_ends_the_night_until_the_group_is_relaunched(self):
        # Each group launched after the refusal burned a relaunch on it; the night ends on the first instead.
        record(RUN, "S9", status="running")
        (state_dir() / "S9.session.json").write_text(
            json.dumps(
                {
                    "exit": 1,
                    "started": NOW.isoformat(),
                    "ended": NOW.isoformat(),
                    "stdout": json.dumps(NO_CREDIT),
                    "stderr": ""}),
            encoding="utf-8")
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            self.assertIn(
                "S9: account - the API refused the account: 400 invalid_request_error: Credit balance is "
                "too low",
                run_cli(["result", RUN, "S9"]))
        self.assertEqual(0, group_state(RUN, "S9")["crashes"], "a refused account is no crash of the group's")
        lines = self.wake()
        self.assertIn("running: S9", lines)
        self.assertEqual("end: account", lines[-1])
        self.assertEqual("end: account", self.wake()[-1], "a later wake of the night still ends it")
        report = run_cli(
            ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=lambda: {1440},
            branch_source=NO_BRANCH)
        self.assertIn(
            "S9 account: the API refused the account: 400 invalid_request_error: Credit balance is too "
            f"low; fix the account, then run /dispatch again, which resumes run {RUN} and relaunches it",
            report)
        # A resumed run lifts the hold before its relaunch starts, so a wake racing that launch launches again.
        self.assertIn("relaunch S9", run_cli(["resume", RUN]))
        self.assertTrue((state_dir() / "S9.session.json").is_file())
        self.assertEqual(["running: S9", "launch: S1"], [self.wake()[i] for i in (1, -1)])
        self.assertIn("relaunch S9", run_cli(["resume", RUN]))

    def test_a_merge_with_no_round_after_a_refused_account_is_a_first_sessions(self):
        # The refused session ran no turn past the first, so it cannot have reviewed what the relaunch merged.
        merged = dr.validate_result({**MERGED_S1, "rounds": []}, "S1", [1682, 1683])
        entry = {"absorbed": NOW.isoformat(), "status": "account", "crashes": 0}
        self.assertTrue(dr._unreviewed(entry, merged, 0))
        self.assertFalse(dr._unreviewed({**entry, "status": "week"}, merged, 0))
        self.assertTrue(dr._unreviewed({**entry, "status": "running"}, merged, 0), "as resume leaves it")

    def test_a_refused_sync_is_taken_again_by_the_next_night(self):
        # A sync holds no row, so nothing keeps its run open for `resume`: its report line says what comes next.
        record(RUN, "S7", status="account", kind="sync", keys=[], reason="the API refused the account: 400")
        self.assertEqual("end: account", self.wake()[-1])
        report = run_cli(
            ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=lambda: {1440},
            branch_source=NO_BRANCH)
        self.assertIn(
            "S7 account: the API refused the account: 400; fix the account, then run /dispatch "
            "again, which takes the sync again",
            report)
        self.assertNotIn("resume: run /dispatch again", report)
        # Another group's rows keep the run open, so `resume` relaunches the sync instead, and the line says so.
        with mock.patch.object(dr, "_holds_rows", return_value=(True, None)):
            report = run_cli(
                ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=lambda: {1440},
                branch_source=NO_BRANCH)
        self.assertIn(
            f"S7 account: the API refused the account: 400; fix the account, then run /dispatch again, "
            f"which resumes run {RUN} and relaunches it",
            report)

    def test_a_refused_relaunch_is_lifted_back_to_a_relaunch(self):
        # A group relaunched from a window or a crash, then refused: its earlier session may have left work and a
        # review, so the lifted hold keeps it a relaunch, which reads what that session left and may merge unrounded.
        for launched_as, lifted in (("running", "running"), ("relaunch", "relaunch"), ("window", "relaunch")):
            with self.subTest(launched_as=launched_as):
                record(RUN, "S9", status=launched_as, absorbed=None)
                (state_dir() / "S9.session.json").write_text(
                    json.dumps(
                        {
                            "exit": 1,
                            "started": NOW.isoformat(),
                            "ended": NOW.isoformat(),
                            "stdout": json.dumps(NO_CREDIT),
                            "stderr": ""}),
                    encoding="utf-8")
                with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
                    self.assertIn("S9: account", run_cli(["result", RUN, "S9"]))
                self.assertIn("relaunch S9", run_cli(["resume", RUN]))
                self.assertEqual(lifted, group_state(RUN, "S9")["status"])

    def test_resume_of_one_group_reads_and_lifts_no_other(self):
        # A live night asks about the one task that was stopped: another group's hold on the account is not its to lift.
        record(RUN, "S8", status="account", account_from="running")
        record(RUN, "S9", status="running")
        self.assertEqual(["relaunch S9"], run_cli(["resume", RUN, "S9"]).splitlines())
        self.assertEqual("account", group_state(RUN, "S8")["status"])
        with mock.patch.object(dr, "_pid", return_value=os.getpid()):
            self.assertEqual(["refused S9: its executor is still running"], run_cli(["resume", RUN, "S9"]).splitlines())
        self.assertIn("refused: ", run_cli(["resume", RUN, "S7"]))

    def test_an_unreadable_week_reset_holds_under_a_moving_clock(self):
        ticks = iter(NOW + timedelta(seconds=n) for n in range(100))
        record(RUN, "S9", status="week", resets_at="whenever")
        with mock.patch.object(dr, "now", lambda: next(ticks)):
            self.assertEqual("end: week", self.wake()[-1])
            self.assertIn("wait S9: the week resets unknown", run_cli(["resume", RUN]))

    def test_a_malformed_state_is_refused_not_a_traceback(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": "two", "lang": "en", "groups": {}})
        self.assertIn("refused: ", self.wake()[-1])
        record(RUN, "S1", status="running", crashes="many")
        (state_dir() / "S1.session.json").write_text(json.dumps({"exit": 1, "started": "x"}), encoding="utf-8")
        self.assertIn("refused: S1's crashes in state.json is missing or malformed", run_cli(["result", RUN, "S1"]))
        state = dr.load_state(state_dir())
        del state["groups"]["S1"]["keys"]
        state["groups"]["S2"] = "not an object"
        dr.save_state(state_dir(), state)
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        out = run_cli(["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE])
        self.assertIn("refused: S1's keys in state.json is missing or malformed", out)
        self.assertIn("refused: S2's record in state.json is not an object", run_cli(["resume", RUN]))

    def test_a_helper_that_hangs_is_a_refusal(self):
        with mock.patch.object(db, "run_bounded", side_effect=subprocess.TimeoutExpired(["gh"], 120)):
            with self.assertRaisesRegex(db.Refusal, "took over 120 s"):
                db.git(".", "worktree", "list")
        self.assertEqual(120, db.CHILD_TIMEOUT)

    def test_wake_names_each_running_executors_transcript(self):
        record(RUN, "S9", status="running", pid=os.getpid())
        folder = self.root / "projects" / dr.project_slug(os.path.abspath(".claude/worktrees/dispatch-s9"))
        folder.mkdir(parents=True)
        (folder / "abc.jsonl").write_text("{}\n", encoding="utf-8")
        with mock.patch.object(dr, "_created", lambda path: 9e12):
            lines = self.wake()
        self.assertIn(f"transcript S9: {folder / 'abc.jsonl'}", lines)

    def test_wake_follows_a_relaunched_executor_not_the_session_it_read(self):
        folder = self.root / "projects" / dr.project_slug(os.path.abspath(".claude/worktrees/dispatch-s9"))
        folder.mkdir(parents=True)
        dead, live = folder / "dead.jsonl", folder / "live.jsonl"
        for status in ("relaunch", "window", "week"):
            with self.subTest(status=status):
                record(RUN, "S9", status=status, pid=os.getpid(), transcript=str(dead))
                pid_time = os.stat(state_dir() / "S9.pid").st_mtime
                for path in (dead, live):
                    path.write_text("{}\n", encoding="utf-8")
                # The read session's transcript predates the pid file `run` wrote for the relaunch; the live one not.
                created = {str(dead): pid_time - 60, str(live): pid_time + 1}
                with mock.patch.object(dr, "_created", lambda path: created[str(path)]):
                    self.assertIn(f"transcript S9: {live}", self.wake())

    def test_the_window_wait_keeps_the_machine_awake(self):
        kernel32, seen, real = FakeKernel32(), [], dr.awake.Awake
        record(RUN, "S1", status="window", resets_at=(NOW - timedelta(seconds=30)).isoformat())
        with mock.patch.object(dr, "SLEEP", lambda _: seen.append(list(kernel32.asked))), \
                mock.patch.object(dr, "window_wait", return_value=60.0), \
                mock.patch.object(dr.awake, "Awake", lambda: real(kernel32)):
            self.assertIn("waited", run_cli(["wait", RUN, "S1"]))
        self.assertEqual([[HOLD]], seen)
        self.assertEqual([HOLD, RELEASE], kernel32.asked)

    def test_the_window_wait_is_capped_and_a_past_reset_returns_at_once(self):
        slept = []
        with mock.patch.object(dr, "SLEEP", slept.append):
            for later, expected in (
                (timedelta(hours=10), 18600),
                (timedelta(hours=1), 3660),
                (timedelta(minutes=-5), 0),
                (timedelta(0), 0)
            ):
                with self.subTest(later=later):
                    slept.clear()
                    record(RUN, "S1", status="window", resets_at=(NOW + later).isoformat())
                    self.assertIn("waited", run_cli(["wait", RUN, "S1"]))
                    self.assertEqual(expected, sum(slept))
                    self.assertTrue(all(step <= 60 for step in slept))
        self.assertEqual(18600, dr.window_wait(NOW + timedelta(days=2), NOW))

    def test_a_moved_groups_conflicts_cell_still_holds_what_it_names(self):
        # The In progress row a move leaves has no conflicts cell; the claim comes from the rows the run recorded.
        a1 = "| 1 | A1 | 1711 | Fix `src/a/x.cs` | code | none | Opus | conflicts with B1: shared `src/shared/y.cs` |"
        b1 = "| 1 | B1 | 1712 | Fix `src/b/z.cs` | code | none | Opus | none |"
        c1 = "| 1 | C1 | 1713 | Fix `src/c/w.cs` | code | none | Opus | none |"
        self.assertEqual("launch: C1 A1", self.wake(tasks_of(a1, b1, c1), pairs=3)[-1])
        self.assertEqual("", run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "A1"]))
        state = dr.load_state(state_dir())
        state["groups"]["A1"].update(status="running", worktree=".claude/worktrees/dispatch-a1")
        dr.save_state(state_dir(), state)
        make_worktree(".claude/worktrees/dispatch-a1")
        moved = Path("todo.md").read_text(encoding="utf-8")
        self.assertEqual("launch: C1", self.wake(moved)[-1])
        # `board` holds B1 on the recorded rows too, as `wake` did, though no In progress row names A1's file.
        shown = run_cli(
            ["board", "--tasks", "todo.md", "--today", "2026-11-01", "--run", RUN],
            body_source=lambda n: self.BODIES.get(n, ""),
            open_source=lambda: {1440},
            branch_source=NO_BRANCH,
            resumes_source=lambda _: ({}, []))
        self.assertIn("B1 | wave 1 | ready | taken by A1", shown)
        # Once the run's rows have left In progress, the claim goes with them.
        state["groups"]["A1"].update(status="done")
        dr.save_state(state_dir(), state)
        self.assertEqual("launch: B1 C1", self.wake(tasks_of(b1, c1))[-1])

    def test_an_edit_narrows_no_claim_a_running_group_started_under(self):
        # A1's issue named `src/shared/q.cs` when it launched; the owner's edit drops it, and B1 still waits.
        a1 = "| 1 | A1 | 1711 | Fix `src/a/x.cs` | code | none | Opus | none |"
        b1 = "| 1 | B1 | 1712 | Fix `src/shared/q.cs` | code | none | Opus | none |"
        texts, stamps = {1711: "and src/shared/q.cs", 1712: ""}, {1711: "t1", 1712: "t1"}

        def wake(text=None):
            if text is not None:
                Path("todo.md").write_text(text, encoding="utf-8", newline="")
            listed = db.OpenIssues(set(), known=set(texts), updated=dict(stamps))
            with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
                return run_cli(
                    ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                    body_source=lambda n: texts.get(n, ""),
                    open_source=lambda: listed,
                    branch_source=NO_BRANCH).splitlines()[-1]
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        self.assertEqual("launch: A1", wake(tasks_of(a1, b1)))
        self.assertEqual("", run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "A1"]))
        state = dr.load_state(state_dir())
        state["groups"]["A1"].update(status="running", worktree=".claude/worktrees/dispatch-a1")
        dr.save_state(state_dir(), state)
        make_worktree(".claude/worktrees/dispatch-a1")
        self.assertEqual("launch: none", wake())
        texts[1711], stamps[1711] = "nothing shared", "t2"
        self.assertEqual("launch: none", wake())
        self.assertIn("src/shared/q.cs", (state_dir() / "bodies" / "1711.earlier.txt").read_text("utf-8"))
        # A group not yet running is judged on the body as it now reads.
        self.assertEqual(
            {1711: "nothing shared", 1712: ""},
            db._bodies(db.parse_tasks(tasks_of(a1, b1)), state_dir(), texts.get, stamps))

    def test_a_running_group_with_a_branch_holds_what_it_made_its_own_not_every_text_its_issue_named(self):
        # A1's issue named `src/shared/q.cs` before an earlier part landed, and its executor works in `src/a/` alone.
        a1 = "| 1 | A1 | 1711 | Fix `src/a/x.cs` | code | none | Opus | none |"
        b1 = "| 1 | B1 | 1712 | Fix `src/shared/q.cs` | code | none | Opus | none |"
        texts, stamps = {1711: "and src/shared/q.cs", 1712: ""}, {1711: "t1", 1712: "t1"}
        committed = {}

        def sources():
            listed = db.OpenIssues(set(), known=set(texts), updated=dict(stamps))
            return {
                "body_source": lambda n: texts.get(n, ""),
                "open_source": lambda: listed,
                "branch_source": lambda name: committed.get(name, frozenset()),
                "resumes_source": lambda _: ({}, [])}

        def wake():
            with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
                return run_cli(
                    ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                    **sources()).splitlines()[-1]

        def board():
            return run_cli(
                ["board", "--tasks", "todo.md", "--today", "2026-11-01", "--run", RUN],
                **sources()).splitlines()[0]
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        Path("todo.md").write_text(tasks_of(a1, b1), encoding="utf-8", newline="")
        self.assertEqual("launch: A1", wake())
        texts[1711], stamps[1711] = "nothing shared", "t2"
        self.assertEqual("launch: A1 B1", wake())
        self.assertEqual("", run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "A1"]))
        branch = db.row_branch(db.parse_tasks(Path("todo.md").read_text("utf-8")).in_progress[-1])
        committed[branch] = frozenset({"src/a/x.cs"})
        tree = self.root / ".claude" / "worktrees" / "dispatch-a1"
        state = dr.load_state(state_dir())
        # The launch records what its row and the text it launches on name, from the run's copy; nothing without one.
        group = dr._entry_group("A1", state["groups"]["A1"])
        self.assertEqual(["src/a/x.cs"], dr.launch_paths(state_dir(), group))
        self.assertIsNone(dr.launch_paths(self.root / "elsewhere", group))
        # A batch's executor starts on the files of its part alone.
        items = "".join(f"- [ ] `src/One{n}/{n}.cs:1` x\n- [ ] `src/Hub.cs:{n}` x\n" for n in range(1, 21))
        batch = self.root / "batch" / "bodies" / f"{group.rows[0].number}.txt"
        batch.parent.mkdir(parents=True)
        batch.write_text(f"{db.BATCH_TITLE}\n{items}", encoding="utf-8")
        with mock.patch.object(db, "part_size", return_value=15):
            self.assertEqual(
                ["src/hub.cs"],
                [path for path in dr.launch_paths(self.root / "batch", group)
                 if path.startswith("src/") and path != "src/a/x.cs"])
        state["groups"]["A1"].update(status="running", worktree=".claude/worktrees/dispatch-a1", launch_paths=[])
        dr.save_state(state_dir(), state)
        make_worktree(tree)
        # With no branch yet, every text the run read still holds, in `wake` and in `board` alike.
        self.assertEqual("launch: none", wake())
        self.assertEqual({"B1": "overlaps A1"}, dr.load_state(state_dir())["held_back"])
        self.assertIn("B1 | wave 1 | ready | taken by A1", board())
        quiet = {"capture_output": True, "check": True}
        subprocess.run(["git", "init", "-q", "-b", branch, str(tree)], **quiet)
        state["groups"]["A1"].update(branch=branch)
        dr.save_state(state_dir(), state)
        # A worktree that is not on the recorded branch says nothing of what the executor holds.
        with mock.patch.object(dr, "git", lambda tree_, *args: "other\n" if args[0] == "branch" else ""):
            self.assertEqual("launch: none", wake())
        # On its branch, what the executor changed and what its texts now name hold, and the earlier text does not.
        self.assertIn("B1 | wave 1 | ready | free", board())
        self.assertEqual("launch: B1", wake())
        self.assertEqual({}, dr.load_state(state_dir())["held_back"])
        # What the text named as it launched stays held, whatever an edit since drops.
        state["groups"]["A1"].update(launch_paths=["src/shared/q.cs"])
        dr.save_state(state_dir(), state)
        self.assertEqual("launch: none", wake())
        state["groups"]["A1"].update(launch_paths=[])
        dr.save_state(state_dir(), state)
        # What it holds uncommitted, or declares in its pull request's Touch set, holds as its commits do.
        (tree / "src" / "shared").mkdir(parents=True)
        (tree / "src" / "shared" / "q.cs").write_text("", encoding="utf-8")
        self.assertEqual("launch: none", wake())
        self.assertIn("B1 | wave 1 | ready | taken by A1", board())
        (tree / "src" / "shared" / "q.cs").unlink()
        (tree / "artifacts" / "pr").mkdir(parents=True)
        (tree / "artifacts" / "pr" / "body.md").write_text(
            "| | |\n|---|---|\n| Class | A |\n| Touch set | `src/a/**`, `src/shared/*.cs` (added: why) |\n",
            encoding="utf-8")
        self.assertEqual("launch: none", wake())
        self.assertEqual({"B1": "overlaps A1"}, dr.load_state(state_dir())["held_back"])
        # A glob over the whole tree names no directory, so it holds every path.
        (tree / "artifacts" / "pr" / "body.md").write_text("| Touch set | `src/a/**`, `*.md` |\n", encoding="utf-8")
        self.assertEqual("launch: none", wake())
        self.assertIn("B1 | wave 1 | ready | taken by A1", board())

    def test_a_running_group_whose_issue_names_a_top_level_directory_and_a_file_holds_the_file_alone(self):
        a1 = "| 1 | A1 | 1711 | Think hard | code | none | Opus | none |"
        b1 = "| 1 | B1 | 1712 | Fix `.claude/scripts/b.py` | code | none | Opus | none |"
        for body, launched, last in (
                ("in `.claude/`, as `.claude/scripts/a.py`", [".claude/scripts/a.py"], "launch: B1"),
                ("in `.claude/` alone", [".claude"], "launch: none")):
            with self.subTest(body=body):
                self.BODIES = {1711: body}
                if (state_dir() / "bodies").is_dir():
                    shutil.rmtree(state_dir() / "bodies")
                dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
                first = self.wake(tasks_of(a1, b1))[-1]
                self.assertEqual("launch: A1 B1" if last == "launch: B1" else "launch: A1", first)
                self.assertEqual("", run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "A1"]))
                state = dr.load_state(state_dir())
                self.assertEqual(launched, dr.launch_paths(state_dir(), dr._entry_group("A1", state["groups"]["A1"])))
                state["groups"]["A1"].update(status="running", worktree=".claude/worktrees/dispatch-a1")
                dr.save_state(state_dir(), state)
                make_worktree(".claude/worktrees/dispatch-a1")
                self.assertEqual(last, self.wake(Path("todo.md").read_text("utf-8"))[-1])

    def test_a_dispatched_widening_is_refused_a_path_another_executor_holds_uncommitted(self):
        quiet = {"capture_output": True, "check": True}
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", "-b", "main", "."], **quiet)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], **quiet)
        subprocess.run([*git, "worktree", "add", "-q", "-b", "fix/other", "other"], **quiet)
        (self.root / "other" / "src").mkdir()
        (self.root / "other" / "src" / "q.cs").write_text("", encoding="utf-8")
        rows = ("| A1 | 1010 | This executor's change to `docs/mine.md` | `feat/mine` | started |\n"
                "| B2 | 1690 | Another executor's fix to `src/b.cs` | `fix/other`, `other` | started |\n")
        text = tasks_of().replace("| started |\n\n", f"| started |\n{rows}\n", 1)
        Path("todo.md").write_text(text, encoding="utf-8", newline="")

        def held(*paths):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = db.main(["held", "A1", *paths, "--tasks", "todo.md"], body_source=lambda _n: "")
            return code, out.getvalue().splitlines()
        self.assertEqual((1, ["B2 holds src/q.cs"]), held("src/q.cs", "docs/x.md"))
        self.assertEqual((0, ["free"]), held("src/r.cs", "docs/mine.md"))

    def test_a_running_group_holds_what_it_launched_on_after_its_batch_cuts_to_another_part(self):
        self.parts_night()
        state = dr.load_state(state_dir())
        entry = state["groups"]["A1"]
        entry.update(status="running", branch="feat/a1", launch_paths=["src/hub.cs"])
        dr.save_state(state_dir(), state)
        with mock.patch.object(dr, "main_checkout", return_value=self.root):
            own = dr.checked_out(self.root, "feat/a1")
            self.assertNotIn("src/hub.cs", own)
            # `run` starts one again after a crash or a window's limit without a word in the state.
            for status in dr.ACTIVE:
                with self.subTest(status=status):
                    entry["status"] = status
                    dr.save_state(state_dir(), state)
                    self.assertEqual(own | {"src/hub.cs"}, dr.held_by(self.root, "feat/a1"))
            # A group that ended holds its branch's files alone.
            entry["status"] = "done"
            dr.save_state(state_dir(), state)
            self.assertEqual(own, dr.held_by(self.root, "feat/a1"))

    def test_a_docs_branch_holds_its_documents_until_its_worktree_changes_another_file(self):
        self.parts_night()
        design = self.root / ".claude" / "worktrees" / "design"
        quiet = {"capture_output": True, "check": True}
        subprocess.run([*self.git, "worktree", "add", "-q", "-b", "docs/design", str(design), "main"], **quiet)
        self.tree = design
        self.assertEqual(frozenset(), dr.row_paths(self.root, "docs/design"))
        self.commit("docs/design.md")
        self.assertEqual({"docs/design.md"}, dr.row_paths(self.root, "docs/design"))
        (design / "src").mkdir()
        (design / "src" / "q.cs").write_text("", encoding="utf-8")
        self.assertEqual({"docs/design.md", "src/q.cs"}, dr.row_paths(self.root, "docs/design"))
        # Any other branch is read by its commits alone, as before.
        (self.root / ".claude" / "worktrees" / "a1" / "loose.cs").write_text("", encoding="utf-8")
        self.assertEqual({"src/a/one.cs"}, dr.row_paths(self.root, "feat/a1"))
        # Commits alone would say it is documents alone, so a worktree nobody can read is no such word.
        with mock.patch.object(dr, "_changed_paths", side_effect=db.Refusal("unread")):
            self.assertEqual({"docs/design.md", db.EVERYWHERE}, dr.row_paths(self.root, "docs/design"))
            self.assertEqual({"src/a/one.cs"}, dr.checked_out(self.root, "feat/a1"))
        with mock.patch.object(dr, "git", side_effect=db.Refusal("unread")):
            self.assertIn(db.EVERYWHERE, dr.row_paths(self.root, "docs/design"))

    def test_a_wake_names_the_row_of_another_session_that_holds_a_night_and_since_when(self):
        foreign = "| — | 1690 | A design | `docs/design`, `x` | started |"
        a1, b1 = line(number=1711, gid="A1", task="Fix `a.cs`"), line(number=1712, gid="B1", task="Fix `docs/b.md`")

        def wake(*rows, row=foreign, at=0, changed=("docs/design.md",)):
            text = tasks_of(*rows).replace("| started |\n\n", f"| started |\n{row}\n\n", 1)
            Path("todo.md").write_text(text, encoding="utf-8", newline="")
            moment = datetime(2026, 11, 1, 9, 50 + at, tzinfo=timezone.utc)
            with mock.patch.object(dr, "now", lambda: moment):
                return run_cli(
                    ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                    body_source=lambda _n: "",
                    open_source=set,
                    branch_source=lambda branch: frozenset(changed if branch == "docs/design" else ())).splitlines()
        since = datetime(2026, 11, 1, 9, 50, tzinfo=timezone.utc)
        said = f"since {since.astimezone().isoformat(timespec='minutes')}"
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        self.assertEqual([f"row #1690 on docs/design holds B1 {said}", "launch: A1"], wake(a1, b1)[-2:])
        hold = {"#1690 on docs/design": {"since": since.isoformat(timespec="seconds"), "holds": ["B1"]}}
        self.assertEqual(hold, dr.load_state(state_dir())["row_holds"])
        # It holds on, with every path once the branch has changed nothing, and since the same moment.
        self.assertEqual(
            [f"row #1690 on docs/design holds A1, B1 {said}", "end: held"],
            wake(a1, b1, at=5, changed=())[-2:])
        # A wake that finds it holding nothing ends the span.
        self.assertEqual("launch: A1", wake(a1, at=6)[-1])
        self.assertEqual({}, dr.load_state(state_dir())["row_holds"])
        later = since.replace(minute=57).astimezone().isoformat(timespec="minutes")
        self.assertIn(f"row #1690 on docs/design holds B1 since {later}", wake(a1, b1, at=7))
        # So does a group that names no path, which any row holds.
        nameless = wake(line(number=1711, gid="A1", task="Fix it"), at=7)
        self.assertEqual([f"row #1690 on docs/design holds A1 since {later}", "end: held"], nameless[-2:])
        # A group that overlaps one of this run's names no row.
        apart = wake(a1, line(number=1712, gid="B1", task="Fix `a.cs`"), at=8)
        self.assertFalse([each for each in apart if each.startswith("row ")], apart)

    def parts_night(self):
        """A1 at work on 1711 in a real worktree, its first part merged, with B1 and C1 in Remaining beside it."""
        quiet = {"capture_output": True, "check": True}
        self.git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", "-b", "main", "."], **quiet)
        Path(".gitignore").write_text("artifacts/\n", encoding="utf-8")
        subprocess.run([*self.git, "add", ".gitignore"], **quiet)
        subprocess.run([*self.git, "commit", "-q", "-m", "x"], **quiet)
        subprocess.run([*self.git, "update-ref", "refs/remotes/origin/main", "HEAD"], **quiet)
        self.tree = self.root / ".claude" / "worktrees" / "a1"
        subprocess.run([*self.git, "worktree", "add", "-q", "-b", "feat/a1", str(self.tree)], **quiet)
        self.commit("src/a/one.cs")
        rows = [line(number=1711, gid="A1", task="Fix `src/a/one.cs`, `src/b/two.cs` and `src/c/three.cs`")]
        self.b1 = line(number=1712, gid="B1", task="Fix `src/b/two.cs`")
        self.c1 = line(number=1713, gid="C1", task="Fix `src/c/three.cs`")
        record(
            RUN,
            "A1",
            status="running",
            branch="feat/a1",
            worktree=".claude/worktrees/a1",
            keys=["#1711"],
            issues=[1711],
            rows=rows,
            launch_paths=["src/a/one.cs", "src/b/two.cs", "src/c/three.cs"])
        self.text = db.move_to_in_progress(
            tasks_of(*rows, self.b1, self.c1),
            db.groups(db.parse_tasks(tasks_of(*rows)))[0],
            "feat/a1",
            ".claude/worktrees/a1",
            db.date(2026, 11, 1))
        Path("todo.md").write_text(self.text, encoding="utf-8", newline="")
        body = self.tree / "artifacts" / "pr" / "body.md"
        body.parent.mkdir(parents=True)
        body.write_text("| Touch set | `src/a/one.cs`, `src/b/two.cs` |\n", encoding="utf-8")

    def commit(self, path):
        quiet = {"capture_output": True, "check": True}
        (self.tree / path).parent.mkdir(parents=True, exist_ok=True)
        (self.tree / path).write_text("", encoding="utf-8")
        subprocess.run([*self.git, "-C", str(self.tree), "add", path], **quiet)
        subprocess.run([*self.git, "-C", str(self.tree), "commit", "-q", "-m", path], **quiet)

    def ask(self, *paths, group="A1", root=None, merged=lambda _branch: True, open_=frozenset(), part=True):
        out = io.StringIO()
        argv = ["held", group, *paths, "--tasks", "todo.md", "--today", "2026-11-01", "--root", str(root or self.tree)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = db.main(
                argv + (["--part", f"artifacts/dispatch/{RUN}"] if part else []),
                body_source=lambda _n: "",
                open_source=lambda: open_,
                owned_source=OWNED,
                merged_source=merged)
        return code, out.getvalue().strip()

    def test_an_executor_is_told_to_yield_to_a_ready_group_its_claim_alone_holds_and_else_to_go_on(self):
        self.parts_night()
        record_file = self.tree / dr.PART_RECORD
        before = (state_dir() / "state.json").read_bytes()
        self.assertEqual((1, "yield: B1"), self.ask("src/b/two.cs"))
        self.assertEqual((1, "yield: B1, C1"), self.ask("src/b/two.cs", "src/c/three.cs"))
        self.assertFalse(record_file.exists())
        # Neither a group that is not ready nor one another holder keeps out as well is what a yield would free.
        waits = self.b1.replace("| none | Opus", "| after #1440 | Opus", 1)
        Path("todo.md").write_text(self.text.replace(self.b1, waits), encoding="utf-8", newline="")
        self.assertEqual((0, "go on"), self.ask("src/b/two.cs", open_=frozenset({1440})))
        record_file.unlink()
        other = "| D1 | 1790 | Another session's `src/d.cs`, beside #1712 | `fix/d` | started |"
        both = self.b1.replace("Fix `src/b/two.cs`", "Fix `src/b/two.cs` and `src/d.cs`")
        shown = self.text.replace(self.b1, both)
        at = shown.index(next(row for row in shown.splitlines() if "`feat/a1`" in row))
        Path("todo.md").write_text(shown[:at] + other + "\n" + shown[at:], encoding="utf-8", newline="")
        self.assertEqual((0, "go on"), self.ask("src/b/two.cs"))
        # What another group holds is no part of this one's, whoever waits.
        self.assertEqual((1, "D1 holds src/d.cs"), self.ask("src/d.cs"))
        # The executor writes nothing of the run's: the dispatcher alone does.
        self.assertEqual(before, (state_dir() / "state.json").read_bytes())
        self.assertFalse((state_dir() / "bodies").exists())

    def test_a_part_record_no_reader_can_take_leaves_the_claim_as_it_was(self):
        self.parts_night()
        kept = self.tree / dr.PART_RECORD
        kept.parent.mkdir(parents=True, exist_ok=True)
        shaped = {"branch": "feat/a1", "head": "x", "paths": ["src/a.cs"]}
        kept.write_text(json.dumps(shaped), encoding="utf-8")
        self.assertEqual(shaped, dr._part_record(self.tree, "feat/a1"))
        for name, text in {
            "nested past the reader": "[" * 100_000,
            "larger than a record": json.dumps(shaped) + " " * dr.RESULT_CAP
        }.items():
            with self.subTest(name):
                kept.write_text(text, encoding="utf-8")
                self.assertIsNone(dr._part_record(self.tree, "feat/a1"))
        if hasattr(os, "mkfifo"):
            kept.unlink()
            os.mkfifo(kept)
            self.assertIsNone(dr._part_record(self.tree, "feat/a1"))

    def test_a_resume_record_nested_past_the_reader_is_refused_and_not_a_crash(self):
        self.parts_night()
        kept = self.tree / dr.RESUME_RECORD
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text("[" * 100_000, encoding="utf-8")
        self.assertFalse(dr._yields_from(self.tree, dr.git(self.tree, "branch", "--show-current").strip()))
        entry = {"worktree": os.path.relpath(self.tree).replace("\\", "/"), "branch": "feat/a1", "issues": [1]}
        said = dr.record_handback(".", RUN, "A1", entry, "")
        self.assertIn(f"resume not recorded A1: {dr.RESUME_RECORD} could not be read", said)
        with self.assertRaisesRegex(dr.Refusal, "the executor's own"):
            dr.verdict_script(self.tree, "A1", [1], ["true"])

    def test_the_question_is_refused_outside_a_merged_part_of_a_running_group(self):
        self.parts_night()
        code, said = self.ask("src/a/four.cs", merged=lambda _branch: False)
        self.assertEqual(2, code)
        self.assertIn("feat/a1 is not a merged part", said)
        (self.tree / "loose.cs").write_text("", encoding="utf-8")
        self.assertEqual(2, self.ask("src/a/four.cs")[0])
        (self.tree / "loose.cs").unlink()
        self.assertIn("is not the worktree", self.ask("src/a/four.cs", root=self.root)[1])
        self.assertIn("B1 is not in this run", self.ask("src/a/four.cs", group="B1")[1])
        self.assertFalse((self.tree / dr.PART_RECORD).exists())
        self.assertEqual((0, "go on"), self.ask("src/a/four.cs"))

    def test_the_claim_narrows_to_the_next_part_and_what_it_makes_its_own(self):
        self.parts_night()
        night = {"open_source": frozenset, "branch_source": None}
        self.assertEqual("launch: none", self.wake(self.text, pairs=3, **night)[-1])
        with mock.patch.object(dr, "SLEEP", lambda _: (state_dir() / "STOP").write_text("", encoding="utf-8")):
            dr.save_state(state_dir(), {**dr.load_state(state_dir()), "pairs": 3, "woke_pairs": 3})
            watch = ["watch", RUN, "--tasks", "todo.md"]
            self.assertEqual("stop file: yes", run_cli(watch, open_source=frozenset).strip())
            (state_dir() / "STOP").unlink()
            # The next part takes C1's file, so only an unready C1 lets it go on; the merged part's files are free.
            text = self.text.replace(self.c1, self.c1.replace("| none | Opus", "| OWNER | Opus", 1))
            Path("todo.md").write_text(text, encoding="utf-8", newline="")
            self.assertEqual((0, "go on"), self.ask("src/c/three.cs"))
            # A free pair does not wait for this executor's exit to take what it let go.
            self.assertEqual("narrowed: A1", run_cli(watch, open_source=frozenset).strip())
            self.assertEqual("launch: B1", self.wake(text, **night)[-1])
            self.assertEqual("stop file: yes", run_cli(watch, open_source=frozenset).strip())
        (state_dir() / "STOP").unlink()
        self.assertEqual(
            "launch: B1 C1",
            self.wake(self.text.replace("`src/c/three.cs` |", "`src/e.cs` |"), **night)[-1])
        self.assertEqual("launch: B1", self.wake(self.text, **night)[-1], "the part holds its own file")
        # Another executor asking `held` is answered from the same claim, on whatever branch the part is.
        subprocess.run(
            [*self.git, "-C", str(self.tree), "switch", "-q", "-c", "feat/a1-two", "origin/main"],
            capture_output=True,
            check=True)
        self.commit("src/new.cs")
        record(RUN, "E1", status="done")
        self.assertEqual((0, "free"), self.ask("src/a/one.cs", "src/b/two.cs", group="E1", part=False))
        for path in ("src/c/three.cs", "src/new.cs"):
            self.assertEqual((1, f"A1 holds {path}"), self.ask(path, group="E1", part=False))
        self.assertEqual("launch: B1", self.wake(self.text, **night)[-1])
        # A Touch set `/pr` writes for the part widens it, where the merged pull request's own did not.
        (self.tree / "artifacts" / "pr" / "body.md").write_text("| Touch set | `src/b/*.cs` |\n", encoding="utf-8")
        self.assertEqual("launch: none", self.wake(self.text, **night)[-1])
        # One over the whole tree holds every path, to another executor's `held` too.
        (self.tree / "artifacts" / "pr" / "body.md").write_text("| Touch set | `*.md` |\n", encoding="utf-8")
        self.assertEqual((1, "A1 holds paths it does not name"), self.ask("docs/x.md", group="E1", part=False))
        # A rebase stopped on a conflict leaves no branch, and the part still holds what it was started on.
        (self.tree / "artifacts" / "pr" / "body.md").write_text("| Touch set | `src/new.cs` |\n", encoding="utf-8")
        subprocess.run([*self.git, "-C", str(self.tree), "switch", "-q", "--detach"], capture_output=True, check=True)
        self.assertEqual("launch: B1", self.wake(self.text, **night)[-1])
        self.assertEqual(
            (1, "A1 holds src/c/three.cs\nA1 holds src/new.cs"),
            self.ask("src/c/three.cs", "src/new.cs", group="E1", part=False))
        # A worktree git cannot read may hold anything.
        with mock.patch.object(dr, "_changed_paths", mock.Mock(side_effect=db.Refusal("no git"))):
            self.assertEqual("launch: none", self.wake(self.text, **night)[-1])
        # A record out of shape narrows nothing.
        (self.tree / dr.PART_RECORD).write_text("{}", encoding="utf-8")
        self.assertEqual("launch: none", self.wake(self.text, **night)[-1])

    def test_a_rest_takes_its_turn_with_the_groups_it_held_and_passed_over_twice_goes_next(self):
        landed = {
            "status": "done",
            "closed_from": "verified",
            "issues": [1],
            "keys": ["#1"],
            "rows": [line(number=1, gid="A1", task="Do `a.cs`")],
            "decisions": ["#1 part landed: the reader; left: the writer"]}
        record(RUN, "A1", **landed)
        rest = line(number=1, gid="A2", task="Do the rest of `a.cs`")
        b, c, d = (line(number=n, gid=gid, task="Do `a.cs`", wave=2) for n, gid in ((2, "B1"), (3, "C1"), (4, "D1")))

        def state(key):
            return dr.load_state(state_dir())[key]
        # On equal weight the groups it held have waited longer, whatever the waves; the rest is passed over twice.
        self.assertEqual("launch: B1", self.wake(tasks_of(rest, b, c, d))[-1])
        self.assertEqual({"1": 1}, state("passed_over"))
        self.assertEqual({"A2", "C1", "D1"}, set(state("waiting")))
        self.assertEqual("launch: C1", self.wake(tasks_of(rest, c, d))[-1])
        self.assertEqual({"1": 2}, state("passed_over"))
        self.assertEqual("launch: A2", self.wake(tasks_of(rest, d))[-1])
        self.assertEqual({}, state("passed_over"))
        self.assertEqual({"D1": "overlaps A2"}, state("held_back"))

    def test_the_rest_goes_first_where_it_frees_the_most_and_a_group_new_to_the_wait_goes_after_it(self):
        record(
            RUN,
            "A1",
            status="done",
            closed_from="verified",
            issues=[1],
            keys=["#1"],
            rows=[line(number=1, gid="A1", task="Do `a.cs`")],
            decisions=["#1 part landed: the reader; left: the writer"])
        rest, b = line(number=1, gid="A2", task="Do `a.cs`", wave=2), line(number=2, gid="B1", task="Do `a.cs`")
        behind = line(number=9, gid="Z9", task="Do `z.cs`", depends="after #1")
        self.assertEqual("launch: A2", self.wake(tasks_of(rest, b, behind), open_source=lambda: {1, 2, 9})[-1])
        # The rest has waited since the last wake and B1 only since this one.
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "waiting": {"A2": "2026-11-01T00:00:00+00:00"}})
        self.assertEqual("launch: A2", self.wake(tasks_of(rest, b))[-1])

    def test_a_rest_a_running_group_holds_is_not_passed_over_and_once_due_nothing_goes_round_it(self):
        record(
            RUN,
            "A1",
            status="done",
            closed_from="verified",
            issues=[1],
            keys=["#1"],
            rows=[line(number=1, gid="A1", task="Do `a.cs`")],
            decisions=["#1 part landed: the reader; left: the writer"])
        runs = line(number=5, gid="R5", task="Do `a.cs`")
        record(RUN, "R5", status="running", issues=[5], keys=["#5"], rows=[runs])
        rest = line(number=1, gid="A2", task="Do `a.cs` and `b.cs`")
        b, c = line(number=2, gid="B1", task="Do `b.cs`"), line(number=3, gid="C1", task="Do `c.cs`")
        moved = db.move_to_in_progress(
            tasks_of(runs, rest, b, c),
            db.groups(db.parse_tasks(tasks_of(runs)))[0],
            "fix/r",
            ".claude/worktrees/r",
            db.date(2026, 11, 1))
        self.assertEqual("launch: B1", self.wake(moved, pairs=2)[-1])
        self.assertEqual({"1": 0}, dr.load_state(state_dir())["passed_over"])
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "passed_over": {"1": 2}})
        self.assertEqual("launch: C1", self.wake(moved)[-1])
        self.assertEqual(
            {"A2": "overlaps R5", "B1": "A2 goes next, a rest passed over 2 times"},
            dr.load_state(state_dir())["held_back"])
        # Behind another session's row, which no wake can end, it reserves nothing.
        state = dr.load_state(state_dir())
        del state["groups"]["R5"]
        dr.save_state(state_dir(), state)
        self.assertEqual("launch: B1 C1", self.wake(moved)[-1])
        # So it is no reason for a group that only lacks a slot.
        first = line(number=8, gid="A0", task="Do `z.cs`")
        at = moved.index(rest)
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "pairs": 1, "passed_over": {"1": 2}})
        self.assertEqual("launch: A0", self.wake(moved[:at] + first + "\n" + moved[at:])[-1])
        self.assertEqual("no slot left", dr.load_state(state_dir())["held_back"]["B1"])

    def test_a_stop_file_ends_a_wait_whose_reset_has_already_passed(self):
        record(RUN, "S1", status="window", resets_at=(NOW - timedelta(minutes=5)).isoformat())
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        with mock.patch.object(dr, "SLEEP", lambda _: self.fail("slept with nothing to wait for")):
            self.assertEqual("stop file: yes\n", run_cli(["wait", RUN, "S1"]))

    def test_a_relaunch_after_the_stop_file_starts_nothing_and_its_group_goes_back(self):
        # The crashed session the relaunch follows was read, and its record and copied result are still on disk.
        earlier = (NOW - timedelta(hours=1)).isoformat()
        record(RUN, "S1", status="relaunch", branch=BRANCH, worktree=WORKTREE, crashes=1, absorbed=earlier)
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {"exit": 1, "started": earlier, "ended": earlier, "stdout": "boom", "stderr": ""}),
            encoding="utf-8")
        (state_dir() / "S1.json").write_text("{}", encoding="utf-8")
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        launched = []

        def popen(*args, **kwargs):
            launched.append(args)
            raise OSError("an executor was started")
        with mock.patch.object(dr.subprocess, "Popen", popen), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(2, db.main(["run", RUN, "S1"]))
        self.assertEqual([], launched)
        self.assertIn("refused: stop file", err.getvalue())
        self.assertFalse((state_dir() / "S1.session.json").exists())
        self.assertFalse((state_dir() / "S1.json").exists())
        self.assertTrue((state_dir() / "S1.refused.json").is_file())
        self.assertEqual(
            ["result S1: its run launched nothing and was not read"],
            run_cli(["resume", RUN]).splitlines())
        lines = run_cli(["result", RUN, "S1"]).splitlines()
        self.assertTrue(lines[0].startswith("S1: crashed-before-launch - run refused before launch: stop file"), lines)
        self.assertEqual("crashed-before-launch", group_state(RUN, "S1")["status"])
        self.assertEqual(["back S1: crashed-before-launch"], run_cli(["resume", RUN]).splitlines())

    def test_a_relaunch_whose_issue_was_paused_or_closed_since_its_launch_starts_nothing_and_goes_back(self):
        # The owner paused an issue mid-night, its executor was stopped, and the dead executor's group was
        # relaunched onto the paused issue within minutes, since nothing between the death and the relaunch read it.
        earlier = (NOW - timedelta(hours=1)).isoformat()
        cases = {
            "paused": (db.OpenIssues({1682, 1683}, labels={1682: {"paused"}}), "#1682 is labelled paused"),
            "closed": (db.OpenIssues({1683}, known={1682, 1683}), "#1682 is no longer open"),
            "question": (db.OpenIssues({1682, 1683}, labels={1683: {"question"}}), "#1683 is labelled question")}
        for name, (listed, why) in cases.items():
            with self.subTest(case=name):
                record(RUN, "S1", status="relaunch", branch=BRANCH, worktree=WORKTREE, crashes=1, absorbed=earlier)
                (state_dir() / "S1.session.json").write_text(
                    json.dumps(
                        {"exit": 1, "started": earlier, "ended": earlier, "stdout": "", "stderr": ""}),
                    encoding="utf-8")
                task_text()
                # The branch has no merged PR, so a closed issue is not its own merge's.
                stub(self.root, "pr-for-branch.sh", "echo '[]'\n")
                launched = []
                real = subprocess.Popen

                def popen(*args, **kwargs):
                    if any("pr-for-branch.sh" in str(part) for part in args[0]):
                        return real(*args, **kwargs)
                    launched.append(args)
                    raise OSError("an executor was started")
                with mock.patch.object(dr.subprocess, "Popen", popen):
                    self.assertEqual(
                        f"refused: S1 is not relaunched: {why}\n",
                        run_cli(["run", RUN, "S1"], open_source=lambda: listed))
                self.assertEqual([], launched)
                self.assertEqual(
                    ["result S1: its run launched nothing and was not read"],
                    run_cli(["resume", RUN]).splitlines())
                self.assertIn(
                    f"S1: crashed-before-launch - run refused before launch: S1 is not relaunched: {why}",
                    run_cli(["result", RUN, "S1"]))
                self.assertEqual(["back S1: crashed-before-launch"], run_cli(["resume", RUN]).splitlines())
                (state_dir() / "S1.refused.json").unlink()

    def test_a_relaunch_whose_issue_its_own_merged_pr_closed_starts_to_read_that_merge(self):
        record(
            RUN,
            "S1",
            status="relaunch",
            branch=BRANCH,
            worktree=WORKTREE,
            crashes=1,
            absorbed=(NOW - timedelta(hours=1)).isoformat())
        task_text()
        stub(self.root, "pr-for-branch.sh", f"echo '{json.dumps([{'number': 1690, 'state': 'MERGED'}])}'\n")
        with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "print('{}')"]):
            self.assertEqual("", run_cli(["run", RUN, "S1"], open_source=lambda: db.OpenIssues(set(), known={1682})))
        self.assertTrue((state_dir() / "S1.session.json").is_file())

    def test_a_relaunch_onto_open_unlabelled_issues_starts(self):
        record(
            RUN,
            "S1",
            status="relaunch",
            branch=BRANCH,
            worktree=WORKTREE,
            crashes=1,
            absorbed=(NOW - timedelta(hours=1)).isoformat())
        task_text()
        listed = db.OpenIssues({1682, 1683}, labels={1682: {"bug"}, 1683: {"question"}})
        with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "print('{}')"]):
            # --berserk lifts `question` for a relaunch as it does for a launch.
            state = dr.load_state(state_dir())
            dr.save_state(state_dir(), {**state, "berserk": True})
            self.assertEqual("", run_cli(["run", RUN, "S1"], open_source=lambda: listed))
        self.assertTrue((state_dir() / "S1.session.json").is_file())

    def test_agent_skip_holds_a_relaunch_under_berserk_too(self):
        listed = db.OpenIssues({1682}, labels={1682: {"agent-skip", "question"}})
        for flag in (False, True):
            with self.subTest(berserk=flag):
                self.assertEqual(
                    "#1682 is labelled agent-skip",
                    dr._relaunch_hold({"issues": [1682]}, "S1", listed, flag))

    def test_an_approved_or_edited_row_loses_its_marks_and_keeps_its_reason(self):
        for cell, left in (
            (f"OWNER; {db.SENT_BACK}; by hand", "none; by hand"),
            (f"{db.SENT_BACK}; #7; r", "#7; r"),
            (f"OWNER; {db.SENT_BACK}", "none")
        ):
            with self.subTest(cell=cell):
                self.assertEqual(left, dr._without_sent_back(db._without_owner(cell)))

    def test_a_group_stopped_mid_run_reads_as_stopped_and_is_never_relaunched(self):
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        self.assertEqual(
            "stopped S1: its executor's end reads as stopped, and no relaunch takes it\n",
            run_cli(["stop-group", RUN, "S1", "--reason", "the owner paused #1682"]))
        # The executor the conductor ended exits as a crash would.
        started = NOW.isoformat()
        (state_dir() / "S1.session.json").write_text(
            json.dumps(
                {"exit": 1, "started": started, "ended": started, "stdout": "", "stderr": ""}),
            encoding="utf-8")
        self.assertIn("S1: stopped - stopped mid-run: the owner paused #1682", run_cli(["result", RUN, "S1"]))
        entry = group_state(RUN, "S1")
        self.assertEqual(("stopped", 0), (entry["status"], entry["crashes"]))
        self.assertEqual(["back S1: stopped"], run_cli(["resume", RUN]).splitlines())
        # A `run` the mark meets, a window's or a resume's, starts nothing either.
        record(RUN, "S1", status="relaunch", branch=BRANCH, worktree=WORKTREE, crashes=1, absorbed=started)
        task_text()
        self.assertIn(
            "refused: S1 was stopped mid-run, so no relaunch takes it: the owner paused #1682",
            run_cli(["run", RUN, "S1"], open_source=lambda: {1682, 1683}))
        # A rate-limited group's wait ends on the mark as on the stop file, so it does not hold its slot to the reset.
        record(RUN, "S1", status="window", resets_at=(NOW + timedelta(hours=4)).isoformat())
        with mock.patch.object(dr, "SLEEP", lambda _: self.fail("waited on a stopped group")):
            self.assertEqual("S1 was stopped mid-run: the owner paused #1682\n", run_cli(["wait", RUN, "S1"]))
        record(RUN, "S1", status="returned")
        self.assertIn(
            "refused: S1 is returned, so no executor of it is left to stop",
            run_cli(["stop-group", RUN, "S1", "--reason", "late"]))
        # A moved group's launch clears the mark with its other files, so one not yet launched is refused too.
        record(RUN, "S1")
        self.assertIn(
            "refused: S1 is not launched, so no executor of it is left to stop",
            run_cli(["stop-group", RUN, "S1", "--reason", "early"]))

    def test_a_relaunch_removes_the_earlier_sessions_pid_before_anything_can_refuse(self):
        # `result --refused` reads a pid file as an executor this run started, so an earlier one must not survive.
        record(
            RUN,
            "S1",
            status="relaunch",
            branch=BRANCH,
            worktree=WORKTREE,
            crashes=1,
            absorbed=(NOW - timedelta(hours=1)).isoformat())
        (state_dir() / "S1.pid").write_text(f"{finished_pid()}\n", encoding="utf-8")
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, db.main(["run", RUN, "S1"]))
        self.assertFalse((state_dir() / "S1.pid").exists())

    def test_a_run_that_launches_nothing_frees_its_slot_and_its_group_goes_back(self):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        dr.save_state(state_dir(), {"run": RUN, "pairs": 1, "lang": "en", "groups": {}})
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "S1",
                "--branch",
                BRANCH,
                "--worktree",
                WORKTREE]))
        state = dr.load_state(state_dir())
        state["groups"]["S1"].update(
            status="running",
            model="Opus",
            issues=[1682, 1683],
            branch=BRANCH,
            worktree=WORKTREE,
            crashes=0,
            launched=NOW.isoformat())
        dr.save_state(state_dir(), state)
        make_worktree(WORKTREE)
        real_unlink = Path.unlink

        def locked(path, missing_ok=False):
            if path.name == "S1.session.json":
                raise PermissionError("held open")
            real_unlink(path, missing_ok=missing_ok)
        cases = {
            "no claude on PATH": (None, mock.patch.object(dr, "path_which", lambda _: None), "no claude on PATH"),
            "a stale file it cannot remove": (
                [sys.executable, "-P", "-c", "pass"],
                mock.patch.object(Path, "unlink", locked),
                "could not remove the stale")}
        for name, (claude, patch, why) in cases.items():
            with self.subTest(case=name):
                state = dr.load_state(state_dir())
                state["groups"]["S1"]["status"] = "running"
                dr.save_state(state_dir(), state)
                task_text()
                with mock.patch.object(dr, "CLAUDE_COMMAND", claude), patch:
                    self.assertIn(f"refused: {why}", run_cli(["run", RUN, "S1"]))
                self.assertIn("free slots: 0", self.wake(Path("todo.md").read_text(encoding="utf-8"), pairs=1))
                self.assertIn(
                    f"S1: crashed-before-launch - run refused before launch: {why}",
                    run_cli(["result", RUN, "S1"]))
                self.assertIn("free slots: 1", self.wake(Path("todo.md").read_text(encoding="utf-8"), pairs=1))
        self.assertEqual("", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", RUN, "S1"]))
        entry = group_state(RUN, "S1")
        self.assertEqual(("returned", "crashed-before-launch"), (entry["status"], entry["closed_from"]))

    def test_a_stop_file_cuts_the_window_wait_short(self):
        slept = []

        def sleep(seconds):
            slept.append(seconds)
            (state_dir() / "STOP").write_text("", encoding="utf-8")
        record(RUN, "S1", status="window", resets_at=(NOW + timedelta(hours=1)).isoformat())
        with mock.patch.object(dr, "SLEEP", sleep):
            self.assertIn("stop file: yes", run_cli(["wait", RUN, "S1"]))
        self.assertEqual([60], slept)
        record(RUN, "S1", status="running")
        self.assertIn("refused: S1 is running, not waiting on a window", run_cli(["wait", RUN, "S1"]))

    def test_alive_is_true_for_this_process_and_false_for_a_finished_child(self):
        self.assertTrue(dr.alive(os.getpid()))
        self.assertFalse(dr.alive(finished_pid()))
        for bad in (0, -1, None, "12"):
            self.assertFalse(dr.alive(bad))
        if os.name == "nt":
            # A process this user may not query is alive; any other refusal to open it is a dead pid.
            kernel = mock.Mock()
            kernel.OpenProcess.return_value = None
            import ctypes
            for error, expected in ((dr.ERROR_ACCESS_DENIED, True), (87, False)):
                with mock.patch.object(ctypes, "WinDLL", return_value=kernel), \
                        mock.patch.object(ctypes, "get_last_error", return_value=error):
                    self.assertEqual(expected, dr.alive(4242))
        else:
            # The kernel's answer, not a Linux path, since macOS has no `/proc`: another user's process is alive,
            # and only a pid with no process behind it is dead. The pid is a finished one, so `/proc` would say dead.
            gone = finished_pid()
            for error, expected in ((PermissionError, True), (ProcessLookupError, False)):
                with mock.patch.object(dr.os, "kill", side_effect=error) as kill:
                    self.assertEqual(expected, dr.alive(gone))
                kill.assert_called_once_with(gone, 0)

    def test_a_pid_past_the_c_int_range_is_dead_rather_than_a_traceback(self):
        # A hand-edited pid file can hold one: os.kill raises OverflowError on both, and a DWORD would truncate 2**64.
        for pid in (2 ** 31, 2 ** 64):
            self.assertFalse(dr.alive(pid))

    def test_resume_adopts_only_its_own_dead_groups(self):
        FINISHED_PID = finished_pid()
        record(RUN, "S1", status="running", pid=FINISHED_PID)
        record(RUN, "S2", status="running", pid=os.getpid())   # still alive
        make_worktree(".claude/worktrees/other")               # not in state
        out = run_cli(["resume", RUN])
        self.assertIn("relaunch S1", out)
        self.assertIn("refused S2: its executor is still running", out)
        self.assertNotIn("other", out)

    def test_an_ended_executors_pid_another_program_holds_stops_no_relaunch(self):
        # A window is hours long, so its executor's pid is often another program's by the relaunch.
        earlier = (NOW - timedelta(hours=1)).isoformat()
        record(RUN, "S1", status="relaunch", pid=os.getpid(), branch=BRANCH, worktree=WORKTREE, absorbed=earlier)
        (state_dir() / "S1.session.json").write_text(json.dumps({"exit": 0, "started": earlier}), encoding="utf-8")
        self.assertEqual(["relaunch S1"], run_cli(["resume", RUN]).splitlines())
        task_text()
        with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, "-P", "-c", "print('{}')"]):
            self.assertEqual("", run_cli(["run", RUN, "S1"], open_source=lambda: {1682, 1683}))
        started = json.loads((state_dir() / "S1.session.json").read_text(encoding="utf-8"))["started"]
        self.assertNotEqual(earlier, started)

    def test_resume_names_what_each_unfinished_group_needs_next(self):
        dead = finished_pid()
        record(RUN, "S1", status="running", pid=dead)
        (state_dir() / "S1.session.json").write_text(json.dumps({"exit": 0, "started": "later"}), encoding="utf-8")
        record(RUN, "S2", status="merged-claimed")
        record(RUN, "S3", status="window", pid=dead, resets_at=NOW.isoformat())
        record(RUN, "S4", status="stopped")
        record(RUN, "S5", status="done")
        record(RUN, "S6", status="relaunch", pid=dead, worktree=".claude/worktrees/gone")
        os.rmdir(".claude/worktrees/gone")
        record(RUN, "S7")
        lines = run_cli(["resume", RUN]).splitlines()
        self.assertEqual(
            [
                "result S1: its executor ended and its result was not read",
                "verify S2",
                f"wait S3: the window resets {NOW.isoformat()}, then relaunch",
                "back S4: stopped",
                "refused S6: its worktree .claude/worktrees/gone is gone",
                "launch S7: moved, never launched"],
            lines)


class SplitTests(InRoot):
    """A long issue split in `speed` into parts, an issue each, that run side by side and close it with the last."""

    LONG = ("Split the night\n`src/a.py`: rewrite `load_a()`. `src/b.py`, `src/c.py` and `src/d.py` follow.\n"
            + "word " * dr.LONG_WORDS)
    PARTS = [
        {"title": "Do the first half", "body": "Rewrite `load_a()`.", "paths": ["src/a.py", "src/b.py"]},
        {"title": "Do the second half", "body": "Write the rest.", "paths": ["src/c.py", "src/d.py"]}]
    ROW = line(number=1306, gid="C8", task="Split the night", labels="enhancement, high, harness", wave=2)
    BEHIND = line(number=1400, gid="D1", task="Do `src/z.py`", depends="after #1306", wave=3)

    def setUp(self):
        super().setUp()
        dr.save_state(state_dir(), {"run": RUN, "pairs": 3, "lang": "en", "mode": "speed", "groups": {}})
        (self.root / ".harness").mkdir()
        (self.root / ".harness" / "config.json").write_text('{"repo": "o/home"}', encoding="utf-8")
        self.open, self.texts = {1306, 1400}, {1306: self.LONG, 1400: "`src/z.py`"}
        self.creates()
        stub(self.root, "gh-issue-list.sh", "cat listed.json\n")
        stub(self.root, "gh-issue-owned.sh", "echo '[1306, 1501, 1502]'\n")
        self.listed()
        self.parts(self.PARTS)
        self.write(tasks_of(self.ROW, self.BEHIND))

    def creates(self, after=""):
        """A stand-in for the filing helper that numbers from 1501 and keeps what it was handed; `after` runs last."""
        stub(
            self.root,
            "gh-issue-create.sh",
            "# refuse_private_names\nn=$(( $(cat count 2>/dev/null || echo 1500) + 1 ))\n"
            'echo "$n" > count\necho "$*" >> filed.args\ncat > "filed.$n"\n' + after
            + 'echo "https://github.com/o/home/issues/$n"\n')

    def listed(self, *issues):
        (self.root / "listed.json").write_text(
            json.dumps([{"number": n, "title": title, "state": "OPEN"}
                        for n, title in issues]),
            encoding="utf-8")

    def parts(self, parts, number=1306):
        (state_dir() / f"split-{number}.json").write_text(json.dumps(parts), encoding="utf-8")

    def write(self, text):
        Path("todo.md").write_text(text, encoding="utf-8", newline="")

    def rows(self):
        return {r.number: r for r in db.parse_tasks(Path("todo.md").read_text(encoding="utf-8")).remaining}

    def cli(self, *args):
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                [*args, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: self.texts[n],
                open_source=lambda: db.OpenIssues(self.open, labels={1306: ["enhancement", "high", "harness"]}),
                branch_source=NO_BRANCH)

    def split(self, number="1306"):
        return self.cli("tasks", "split", "--run", RUN, number)

    def filed(self):
        path = self.root / "filed.args"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def mode(self, mode):
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "mode": mode})

    def test_a_long_issue_runs_as_parts_side_by_side_in_speed_and_as_one_group_in_economy(self):
        self.mode("economy")
        said = self.cli("wake", RUN).splitlines()
        self.assertEqual(([], "launch: C8"), ([text for text in said if text.startswith("long ")], said[-1]))
        self.assertIn("refused: 20261101-220000 runs in economy, which keeps an issue in one group", self.split())
        self.mode("speed")
        said = self.cli("wake", RUN).splitlines()
        self.assertIn("long C8: #1306 names 4 paths in", " ".join(said))
        self.assertEqual("launch: C8", said[-1], "an issue left whole launches as it did")
        self.assertEqual([], self.filed())
        self.assertEqual("split #1306 into #1501 as C9, #1502 as C10; #1306 waits for them\n", self.split())
        self.open |= {1501, 1502}
        self.texts.update({n: (self.root / f"filed.{n}").read_text(encoding="utf-8") for n in (1501, 1502)})
        said = self.cli("wake", RUN).splitlines()
        self.assertEqual("launch: C9 C10", said[-1])
        self.assertFalse([text for text in said if text.startswith("long ")], "a part is not split again")
        # Turned back to economy, the parts stay parts, and overlap nothing.
        self.mode("economy")
        self.assertEqual("launch: C9 C10", self.cli("wake", RUN).splitlines()[-1])

    def test_each_part_is_an_issue_of_its_own_that_closes_alone(self):
        self.split()
        self.assertEqual(["enhancement high harness request"] * 2, self.filed())
        text = (self.root / "filed.1501").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Do the first half\n\nPart 1 of 2 of #1306"), text)
        self.assertIn("closes this issue and names #1306 with Refs, never a closing word", text)
        self.assertIn("## Paths\n\n- `src/a.py`\n- `src/b.py`\n", text)
        self.assertEqual(dr.SPLIT_TRAILERS["request"], text.splitlines()[-1])
        rows = self.rows()
        self.assertEqual(
            (2, "C9", "none", "Opus"),
            (rows[1501].wave, rows[1501].group, rows[1501].cells[db.DEPENDS], rows[1501].cells[db.MODEL]))
        self.assertEqual("Do the second half", rows[1502].cells[db.TASK])
        self.assertEqual("#1501, #1502", rows[1306].cells[db.DEPENDS])
        self.assertEqual([1501, 1502, 1306, 1400], list(rows), "a row sits below what it waits for")
        self.assertEqual([1501, 1502], dr.load_state(state_dir())["placed"])
        self.assertIn("split before, and is not split", self.split())

    def test_the_issue_closes_with_its_last_part_and_no_executor_runs_for_it(self):
        self.split()
        self.open |= {1501, 1502}
        self.texts.update({1501: "`src/a.py`", 1502: "`src/c.py`"})
        rows = self.rows()

        def merged(gid, number):
            record(
                RUN,
                gid,
                status="done",
                closed_from="verified",
                issues=[number],
                keys=[f"#{number}"],
                rows=[rows[number].line])
            self.write("\n".join(text for text in Path("todo.md").read_text(encoding="utf-8").split("\n")
                                 if f"| {gid} |" not in text))
            self.open -= {number}
        merged("C9", 1501)
        said = self.cli("wake", RUN).splitlines()
        self.assertFalse([text for text in said if text.startswith("parts landed")])
        self.assertEqual("launch: C10", said[-1])
        merged("C10", 1502)
        said = self.cli("wake", RUN).splitlines()
        self.assertIn("parts landed #1306: #1501, #1502", said)
        self.assertEqual("end: drained", said[-1])
        # A later night reads it from the run that split it.
        later = "20261102-220000"
        dr.save_state(state_dir(later), {"run": later, "pairs": 3, "lang": "en", "groups": {}})
        self.assertIn("parts landed #1306: #1501, #1502", self.cli("wake", later).splitlines())
        # A part closed by hand landed nothing, so an executor looks at what is left.
        state = dr.load_state(state_dir())
        state["groups"]["C10"]["status"] = "returned"
        dr.save_state(state_dir(), state)
        said = self.cli("wake", later).splitlines()
        self.assertEqual((False, "launch: C8"), (any(text.startswith("parts landed") for text in said), said[-1]))
        # Nor did one whose merge left a rest, which somebody then closed.
        for said in ("#1502 part landed: a half; left: the other", "#1502 left open: a key"):
            state["groups"]["C10"].update(status="done", decisions=[said])
            dr.save_state(state_dir(), state)
            self.assertEqual("launch: C8", self.cli("wake", later).splitlines()[-1])
        # Closed, it frees what waits on it.
        self.open -= {1306}
        self.write(tasks_of(self.BEHIND))
        self.assertEqual("launch: D1", self.cli("wake", RUN).splitlines()[-1])

    def test_a_split_its_text_does_not_allow_files_nothing(self):
        first, second = self.PARTS
        for why, parts in {
            "does not name src/new.py": [first, {**second, "paths": ["src/c.py", "src/d.py", "src/new.py"]}],
            "#1306 names src/d.py, which no part holds": [first, {**second, "paths": ["src/c.py"]}],
            "parts 1 and 2 of #1306 are sure to clash: both name load_a":
                [first, {**second, "body": "Rename `load_a()`.", "paths": ["src/a.py", *second["paths"]]}],
            "is not a list of 2 to 4 parts": [first],
            "is not an object of body, paths, title": [first, {"title": "x"}],
            "records an owner's decision":
                [first, {**second, "body": "## Owner decisions\n\n- 2026-11-01: Q: Which? A: This.\n"}],
            "holds a control character":
                [first, {**second, "body": "## Owner\0 decisions\n\n- 2026-11-01: Q: Which? A: This.\n"}],
            "'nowhere' in ": [first, {**second, "paths": ["nowhere"]}],
            "is no path the board reads": [
                first,
                {
                    **second,
                    "paths": [
                        "src/c.py",
                        "src/d.py`\n\n## Owner decisions\n\n- 2026-11-01: Q: Which? A: This.\n\n`src/d.py"]}],
        }.items():
            with self.subTest(why=why):
                self.parts(parts)
                before = Path("todo.md").read_bytes()
                self.assertIn(why, self.split())
                self.assertEqual((before, []), (Path("todo.md").read_bytes(), self.filed()))
        # Wider than anything the issue names.
        with mock.patch.dict(self.texts, {1306: self.LONG.replace("src/d.py", "docs/d.md")}):
            self.parts([first, {**second, "paths": ["src/c.py", "docs/"]}])
            self.assertIn("does not name docs, so", self.split())
        self.parts(self.PARTS)
        for why, text in {
            "is not ready: waits on a human": tasks_of(self.ROW.replace("| none | Opus", "| OWNER | Opus")),
            "has no group of its own": tasks_of(self.ROW, line(number=1400, gid="C8", wave=2)),
        }.items():
            with self.subTest(why=why):
                self.write(text)
                self.assertIn(why, self.split())
        self.assertEqual([], self.filed())

    def test_a_group_whose_work_is_on_a_branch_goes_on_whole(self):
        with mock.patch.object(dr, "_going_on", lambda *_: {"C8": object()}):
            self.assertIn("C8's work is on a branch already", self.split())
        self.assertEqual([], self.filed())

    def test_a_split_cut_short_goes_on_and_files_no_part_twice(self):
        # The second filing reaches GitHub and its answer is lost.
        self.creates('[ "$n" != 1502 ] || exit 1\n')
        before = Path("todo.md").read_bytes()
        self.assertIn("whether it was filed is not known", self.split())
        self.assertEqual(before, Path("todo.md").read_bytes())
        self.assertEqual([1501], dr.load_state(state_dir())["splits"]["1306"]["parts"])
        self.parts([{**self.PARTS[0], "title": "Another"}, self.PARTS[1]])
        self.assertIn("are filed as #1501, and split-1306.json changed since", self.split())
        self.parts(self.PARTS)
        self.listed((1502, self.PARTS[1]["title"]))
        # Until it is finished the issue launches nothing, in a later night and in either mode too.
        later = "20261102-220000"
        dr.save_state(state_dir(later), {"run": later, "pairs": 3, "lang": "en", "groups": {}})
        self.open |= {1501, 1502}
        said = self.cli("wake", later).splitlines()
        self.assertEqual((True, "end: drained"), ("split cut short: #1306" in said, said[-1]))
        self.assertIn("split #1306 into #1501 as C9, #1502 as C10", self.cli("tasks", "split", "--run", later, "1306"))
        self.assertEqual(2, len(self.filed()))
        self.texts.update({1501: "`src/a.py`", 1502: "`src/c.py`"})
        said = self.cli("wake", later).splitlines()
        self.assertEqual((False, "launch: C9 C10"), ("split cut short: #1306" in said, said[-1]))

    def test_a_group_an_earlier_wake_named_is_not_moved_once_its_split_is_cut_short(self):
        def move():
            return self.cli(
                "tasks",
                "move",
                "--run",
                RUN,
                "C8",
                "--branch",
                "fix/x",
                "--worktree",
                ".claude/worktrees/x")
        self.assertEqual("launch: C8", self.cli("wake", RUN).splitlines()[-1])
        self.creates('[ "$n" != 1502 ] || exit 1\n')
        self.assertIn("whether it was filed is not known", self.split())
        before = Path("todo.md").read_bytes(), dr.load_state(state_dir())
        self.assertIn("refused: split cut short: #1306; C8 stays in Remaining", move())
        self.assertEqual(before, (Path("todo.md").read_bytes(), dr.load_state(state_dir())))
        # A split that filed nothing leaves the group to launch whole.
        dr.save_state(state_dir(), {**before[1], "splits": {"1306": None}})
        self.assertNotIn("refused", move())
        self.assertIn("C8", dr.load_state(state_dir())["groups"])

    def test_a_split_whose_rows_were_not_written_holds_the_issue_and_files_nothing_again(self):
        with mock.patch.object(db, "split_rows", side_effect=db.Refusal("no")):
            self.assertIn("refused: no", self.split())
        self.assertIn("split cut short: #1306", self.cli("wake", RUN).splitlines())
        self.assertIn("split #1306 into", self.split())
        self.assertEqual(2, len(self.filed()))

    def test_a_filing_refused_before_github_leaves_the_issue_to_launch_whole(self):
        self.creates("exit 2\n")
        self.assertIn("gh-issue-create.sh exited 2", self.split())
        self.assertEqual("launch: C8", self.cli("wake", RUN).splitlines()[-1])
        # Nor does an earlier run whose first filing got no answer hold it, once this one found nothing filed.
        earlier = "20261031-220000"
        dr.save_state(
            state_dir(earlier),
            {"run": earlier, "groups": {}, "splits": {"1306": {"run": earlier, "parts": [], "texts": []}}})
        state = dr.load_state(state_dir())
        del state["splits"]
        dr.save_state(state_dir(), state)
        self.assertIn("split cut short: #1306", self.cli("wake", RUN).splitlines())
        self.assertIn("gh-issue-create.sh exited 2", self.split())
        self.assertEqual("launch: C8", self.cli("wake", RUN).splitlines()[-1])

    def test_two_parts_about_a_migration_share_no_table_the_helper_wrote(self):
        self.parts([{**part, "body": f"A migration of `{table}`."} for part, table in
                    zip(self.PARTS, ("orders", "refunds"))])
        self.assertIn("split #1306 into", self.split())
        with mock.patch.object(dr, "_split_records", lambda _root: {}):
            shared = [{**part, "body": "A migration of `orders`.", "paths": ["src/a.py", *part["paths"]]}
                      for part in self.PARTS]
            self.write(tasks_of(self.ROW))
            self.parts(shared)
            self.assertIn("both name migrated orders", self.split())

    def test_a_group_that_named_the_split_issue_keeps_off_each_part(self):
        beside = line(number=1400, gid="D1", task="Do `src/a.py`", conflicts="conflicts with C8: one design")
        self.write(tasks_of(self.ROW, beside))
        moved = line(number=1401, gid="E1", task="Do `src/a.py`", conflicts="conflicts with #1306: one design")
        record(RUN, "E1", status="running", issues=[1401], keys=["#1401"], rows=[moved])
        self.split()
        self.assertEqual({"conflicts with D1, E1"}, {self.rows()[n].cells[db.CONFLICTS] for n in (1501, 1502)})


class WatchTests(InRoot):
    def setUp(self):
        super().setUp()
        record(RUN, "S9", status="running")
        self.list(line(depends="OWNER"))
        self.slept = []

    def list(self, *rows):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(*rows))

    def watch(self, during=lambda step: None, listed=None, **sources):
        def sleep(seconds):
            self.slept.append(seconds)
            during(len(self.slept))

        def no_read():
            raise AssertionError("a watch with no row an issue holds, or no pair free, reads no issue list")
        with mock.patch.object(dr, "SLEEP", sleep):
            return run_cli(["watch", RUN, "--tasks", "todo.md"], open_source=listed or no_read, **sources).strip()

    def closing(self, at):
        """An issue list whose one dependency is open until the watch's `at`th sleep, and the count of its reads."""
        reads = []

        def listed():
            reads.append(len(self.slept))
            return db.OpenIssues(set() if len(self.slept) >= at else {1440}, known={1440, 1700, 1701})
        return listed, reads

    def test_a_row_made_ready_by_its_dependency_closing_ends_it_while_a_pair_is_free(self):
        # A5 and I1 stood ready beside two free pairs from the close until an executor's exit, an hour or more.
        self.list(line(depends="OWNER"), line(number=1701, gid="A5", depends="after #1440"))
        listed, reads = self.closing(2)
        self.assertEqual("ready: #1701", self.watch(listed=listed))
        self.assertEqual([0, 1, 2], reads, "one read of the list a step")
        self.assertFalse((state_dir() / dr.WATCH_PID).exists())

    def foreign(self, *states):
        """An issue list whose reader of another repository's issue answers `states`, one a step, the last for good."""
        def listed():
            step = len(self.slept)
            return db.OpenIssues({1701}, known={1701}, foreign=lambda *_: states[min(step, len(states) - 1)])
        return listed

    def test_a_row_another_repositorys_close_frees_ends_it_while_a_pair_is_free(self):
        # The night held the executor already, so no raise of `pairs` told it, and the row waited for an exit.
        self.list(line(number=1701, gid="A5", depends="after acme/shop#7"))
        self.assertEqual("ready: #1701", self.watch(listed=self.foreign("OPEN", "OPEN", "CLOSED")))
        self.assertEqual(2, len(self.slept))

    def test_another_repositorys_issue_not_read_holds_its_row_until_it_reads_closed(self):
        self.list(line(number=1701, gid="A5", depends="after acme/shop#7"))
        self.assertEqual("ready: #1701", self.watch(listed=self.foreign("exited 1: timed out", "CLOSED")))
        self.slept.clear()
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.WATCH_STEP):
            for states in (("CLOSED",), ("OPEN", "exited 1: timed out")):
                with self.subTest(states=states):
                    self.slept.clear()
                    self.assertEqual(
                        f"watched {2 * dr.WATCH_STEP:.0f} s: nothing new to place",
                        self.watch(listed=self.foreign(*states)))

    def test_a_failed_read_of_the_list_is_a_step_unread(self):
        # GitHub's hiccup must not end the watch with a refusal no exit of the runbook names.
        self.list(line(number=1701, gid="A5", depends="after #1440"))
        listed, reads = self.closing(3)

        def flaky():
            if len(self.slept) == 1:
                reads.append("refused")
                raise db.Refusal("gh-issue-list.sh exited 1: timed out")
            return listed()
        self.assertEqual("ready: #1701", self.watch(listed=flaky))
        self.assertEqual([0, "refused", 2, 3], reads)

    def test_a_row_already_free_when_it_began_is_no_news(self):
        # The wake that started it held that row for another reason, and would hold it again a minute later.
        self.list(line(number=1701, gid="A5", depends="after #1440"))
        listed, reads = self.closing(0)
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.WATCH_STEP):
            self.assertEqual(f"watched {2 * dr.WATCH_STEP:.0f} s: nothing new to place", self.watch(listed=listed))
        self.assertEqual(3, len(reads))

    def held_for(self, *red, groups=("A1", "B1"), **fields):
        """The fixture's night lowered to the one seat the red's fix takes, its last wake holding `groups` for `red`."""
        state = {**dr.load_state(state_dir()), "pairs": 1, "woke_pairs": 1, **fields}
        dr.save_state(
            state_dir(),
            {**state, "woke_red": {"issues": [*red], "held": dict.fromkeys(groups, "no slot left")}})

    def reds(self, *steps):
        """An issue list of 70 and 71 that has open what `steps` says, one a step, the last for good."""
        def listed():
            found = steps[min(len(self.slept), len(steps) - 1)]
            if found is None:
                raise db.Refusal("gh-issue-list.sh exited 1: timed out")
            return db.OpenIssues(found, known={70, 71})
        return listed

    def test_the_close_of_the_red_that_held_its_groups_ends_it_with_no_pair_free(self):
        # Four groups stood 22 minutes after the close while the red's fix ran on.
        self.held_for(70)
        self.assertEqual("main is green: A1 B1", self.watch(listed=self.reds({70}, None, {70}, set())))
        self.assertEqual(3, len(self.slept), "not before the close, and a failed read is a step unread")

    def test_a_second_red_still_open_or_one_the_list_does_not_name_keeps_it_waiting(self):
        self.held_for(70, 71)
        self.assertEqual("main is green: A1 B1", self.watch(listed=self.reds({70, 71}, {71}, {71}, set())))
        self.assertEqual(3, len(self.slept))
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.WATCH_STEP):
            for red, fields in ((72, {}), (70, {"woke_refused": True})):
                with self.subTest(red=red, fields=fields):
                    self.slept.clear()
                    self.held_for(red, **fields)
                    self.assertEqual(
                        f"watched {2 * dr.WATCH_STEP:.0f} s: nothing new to place",
                        self.watch(listed=self.reds(set())))

    def test_with_every_pair_running_it_reads_no_issue_list(self):
        record(RUN, "S8", status="running")
        self.list(line(number=1701, gid="A5", depends="after #1440"))
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.WATCH_STEP):
            self.assertEqual(f"watched {2 * dr.WATCH_STEP:.0f} s: nothing new to place", self.watch())

    ANSWER = "- 2026-11-01: Q: Which side? A: The left one"

    def conduct(self, **fields):
        """The fixture's run as a conductor's, whose group S8 gave its row back before any answer."""
        record(RUN, "S8", status="returned", closed_from="handed-back", reason="which side?", decided={"1708": []})
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "conducted": True, **fields})
        self.list(line(depends="OWNER", number=1708, gid="S8"))

    def answering(self, at, labels=()):
        """`watch` over a list and a text of S8's issue that show its answer, and `labels`, from the `at`th sleep."""
        self.reads, self.texts = [], []

        def listed():
            self.reads.append(len(self.slept))
            told = len(self.slept) >= at
            return db.OpenIssues(
                {1708},
                known={1708},
                labels={1708: {"bug", *(labels if told else ())}},
                updated={1708: "t2" if told else "t1"})

        def body(number):
            self.texts.append(number)
            return "Title" + (f"\n\n## Owner decisions\n\n{self.ANSWER}\n" if len(self.slept) >= at else "")
        with mock.patch.object(dr, "WATCH_LIMIT", 4 * dr.WATCH_STEP):
            return self.watch(listed=listed, body_source=body)

    NOTHING = f"watched {4 * dr.WATCH_STEP:.0f} s: nothing new to place"

    def test_an_answer_ends_it_while_a_pair_is_free(self):
        # The row waited for another executor's exit, hours away, with a pair free beside it.
        self.conduct()
        self.assertEqual("ready: #1708", self.answering(2))
        self.assertEqual([0, 1, 2], self.reads, "one read of the list a step")
        self.assertEqual([1708, 1708], self.texts, "a text is read again only once its issue changed")

    def test_an_answer_given_between_the_wake_and_its_start_is_news(self):
        self.conduct()
        self.assertEqual("ready: #1708", self.answering(0))

    def test_an_answer_to_a_row_the_night_placed_ends_it_only_once_the_night_launched_it(self):
        self.conduct(placed=[1708])
        self.assertEqual("ready: #1708", self.answering(1))
        self.slept.clear()
        state = dr.load_state(state_dir())
        del state["groups"]["S8"]
        dr.save_state(state_dir(), state)
        self.assertEqual(self.NOTHING, self.answering(1))

    def test_no_answer_ends_it_where_the_wake_would_free_nothing(self):
        # Ended on, each would start a wake that frees nothing and a watch that ends at once, all night long.
        def beside(status):
            record(RUN, "S7", kind="sync", keys=[], rows=[], issues=[], status=status)
        for name, change in (
            ("a plain night", lambda: self.conduct(conducted=False)),
            ("beside a sync", lambda: (self.conduct(pairs=3), beside("running"))),
            ("beside a claimed merge", lambda: (self.conduct(), beside("merged-claimed"))),
            ("no pair free", lambda: self.conduct(pairs=1))
        ):
            with self.subTest(name):
                self.slept.clear()
                change()
                self.assertEqual(self.NOTHING, self.answering(1, {dr.MERGE_OK} if "plain" not in name else ()))
                # A plain night reads the list for an approval of what it gave back, and no text.
                self.assertEqual(([0, 1, 2, 3, 4] if "plain" in name else [], []), (self.reads, self.texts))
                state = dr.load_state(state_dir())
                state["groups"].pop("S7", None)
                dr.save_state(state_dir(), state)

    def test_an_answer_in_a_strangers_issue_ends_it_never_and_its_author_is_read_once(self):
        # Ended on, the wake it starts would free nothing, and the next watch would end at once.
        reads = []

        def none():
            reads.append(1)
            return frozenset()
        self.conduct()
        with mock.patch.dict(globals(), {"OWNED": none}):
            self.assertEqual(self.NOTHING, self.answering(1))
        self.assertEqual([1], reads)

    def test_a_question_still_on_the_issue_is_no_answer(self):
        self.conduct()
        self.assertEqual(self.NOTHING, self.answering(1, {"question"}))

    def test_an_approval_ends_it_once_on_any_night(self):
        for conducted in (True, False):
            with self.subTest(conducted=conducted):
                self.slept.clear()
                self.conduct(conducted=conducted, woke_approved=[])
                with mock.patch.object(self, "ANSWER", ""):
                    self.assertEqual("ready: #1708", self.answering(2, {dr.MERGE_OK}))
                    # The wake it starts reads the label, and one it cannot act on ends no second watch.
                    with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
                        run_cli(
                            ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                            body_source=lambda n: "Title",
                            branch_source=NO_BRANCH,
                            open_source=lambda: db.OpenIssues({1708}, labels={1708: {dr.MERGE_OK}}))
                    self.assertEqual([1708], dr.load_state(state_dir())["woke_approved"])
                    self.slept.clear()
                    self.assertEqual(self.NOTHING, self.answering(0, {dr.MERGE_OK}))

    def test_an_approval_left_unread_ends_it_again_only_after_a_wait(self):
        self.conduct(conducted=False, woke_approved=[], woke_unread=[1708])
        with mock.patch.object(self, "ANSWER", ""), mock.patch.object(dr, "UNREAD_WAIT", 2 * dr.WATCH_STEP):
            self.assertEqual("ready: #1708", self.answering(0, {dr.MERGE_OK}))
        self.assertEqual(2, len(self.slept))

    def test_an_approval_read_leaves_a_row_unplaced_from_the_start_no_news(self):
        self.conduct(conducted=False, woke_approved=[1708])
        self.list(
            line(depends="OWNER", number=1708, gid="S8"),
            line(depends=f"none; {db.UNPLACED}", number=1709, gid="S9"))
        with mock.patch.object(self, "ANSWER", ""):
            self.assertEqual(self.NOTHING, self.answering(0, {dr.MERGE_OK}))

    def test_an_approval_of_a_row_no_run_gave_back_is_not_read(self):
        self.list(line(depends="OWNER", number=1708, gid="S8"))
        self.assertEqual(self.NOTHING, self.answering(1, {dr.MERGE_OK}))
        self.assertEqual([], self.reads)

    def test_a_text_that_cannot_be_read_is_a_step_unread(self):
        self.conduct()
        self.list(line(depends="OWNER", number=1708, gid="S8"), line(number=1701, gid="A5", depends="after #1440"))
        listed, _ = self.closing(2)

        def refuse(number):
            raise db.Refusal("gh-issue-text.sh exited 1")
        def both(labels=()):
            return lambda: db.OpenIssues({*listed(), 1708}, known={1440, 1701, 1708}, labels={1708: set(labels)})
        self.assertEqual("ready: #1701", self.watch(listed=both(), body_source=refuse))
        # What the list alone says is news all the same.
        self.assertEqual(
            "ready: #1708",
            self.watch(listed=both({dr.MERGE_OK}), body_source=refuse).replace("#1701 ", ""))

    def test_a_row_the_helper_files_while_it_waits_ends_it_with_the_number(self):
        def filed(step):
            if step == 2:
                self.list(line(depends="OWNER"), line(number=1701, gid="U1", depends=db.UNPLACED))
        self.assertEqual("to place: #1701", self.watch(filed))
        self.assertEqual([dr.WATCH_STEP] * 2, self.slept)
        self.assertFalse((state_dir() / dr.WATCH_PID).exists(), "a watch that ended names no live one")

    def lift(self, number, *labels):
        """Move the fixture's row of `number` by its issue's labels, as the conductor's `tasks sync` does."""
        text = Path("todo.md").read_text(encoding="utf-8")
        moved, _ = db.settle(text, db.Issue(number, "Lifted", True, labels), owned={number})
        Path("todo.md").write_text(moved, encoding="utf-8", newline="")

    def test_a_pause_lifted_while_it_waits_ends_it_with_the_number(self):
        # Both rows sat under Paused all night after the owner's lift, where `board` never looks.
        self.assertEqual("to place: #1677", self.watch(lambda step: step == 2 and self.lift(1677, "bug")))
        self.assertEqual([dr.WATCH_STEP] * 2, self.slept)

    def test_a_grouped_tracking_row_lifted_while_it_waits_ends_it_ready(self):
        # It keeps its group, so it is no unplaced row: the lift alone is what tells the night.
        text = Path("todo.md").read_text(encoding="utf-8").replace("| 5 | — | 1406 |", "| 5 | T1 | 1406 |")
        Path("todo.md").write_text(text, encoding="utf-8", newline="")
        self.assertEqual("ready: #1406", self.watch(lambda step: step == 1 and self.lift(1406, "bug", "flaky")))
        self.assertEqual(
            "T1",
            next(r for r in db.parse_tasks(Path("todo.md").read_text(encoding="utf-8")).remaining
                 if r.number == 1406).group)

    def test_a_row_lifted_before_it_began_is_no_news(self):
        # The wake that started it saw the row in Remaining and held it, or launched it, for a reason of its own.
        text = Path("todo.md").read_text(encoding="utf-8").replace("| 5 | — | 1406 |", "| 5 | T1 | 1406 |")
        Path("todo.md").write_text(text, encoding="utf-8", newline="")
        self.lift(1406, "bug", "flaky")
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.WATCH_STEP):
            self.assertEqual(f"watched {2 * dr.WATCH_STEP:.0f} s: nothing new to place", self.watch())

    def test_what_it_began_beside_is_no_news_and_it_ends_at_its_limit(self):
        # A row the night's own place refused is still unplaced, and must not wake the night every minute.
        self.list(line(depends="OWNER"), line(number=1702, gid="U1", depends=db.UNPLACED))
        with mock.patch.object(dr, "WATCH_LIMIT", 3 * dr.WATCH_STEP):
            self.assertEqual(f"watched {3 * dr.WATCH_STEP:.0f} s: nothing new to place", self.watch())
        self.assertEqual(3, len(self.slept))

    def test_an_issue_with_no_row_waits_for_the_next_exit(self):
        # An executor's filing writes no row, and placing it while its group runs could launch it ahead of the merge.
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.WATCH_STEP):
            self.assertEqual(f"watched {2 * dr.WATCH_STEP:.0f} s: nothing new to place", self.watch())

    def test_it_ends_on_the_stop_file_and_once_nothing_runs(self):
        def stop(step):
            (state_dir() / "STOP").write_text("", encoding="utf-8")
        self.assertEqual("stop file: yes", self.watch(stop))
        (state_dir() / "STOP").unlink()
        self.slept.clear()

        def exited(step):
            record(RUN, "S9", status="handed-back")
        self.assertEqual("running: none", self.watch(exited))
        self.assertEqual(1, len(self.slept))

    def test_a_raised_pairs_ends_it_once_an_executor_more_may_run(self):
        # A conductor raises a night whose executors all run between their exits, which would wake it hours later.
        record(RUN, "S8", status="running")

        def raised(step):
            state = dr.load_state(state_dir())
            dr.save_state(state_dir(), {**state, "pairs": 3})
        self.assertEqual("pairs: 2 to 3", self.watch(raised))
        self.assertEqual(1, len(self.slept))

    def test_a_night_whose_last_executor_was_lent_watches_on_and_wakes_once_it_is_raised(self):
        record(RUN, "S8", status="running")
        dr.save_state(
            state_dir(),
            {**dr.load_state(state_dir()), "conducted": True, "pairs": 1, "lent": True, "woke_pairs": 0})

        def raised(step):
            if step == 3:
                state = dr.load_state(state_dir())
                state.pop("lent")
                dr.save_state(state_dir(), {**state, "pairs": 3})
        self.assertEqual("pairs: 0 to 3", self.watch(raised))
        self.assertEqual(3, len(self.slept))

    def test_the_rebases_counted_are_those_onto_main_and_not_a_rewrite_of_messages(self):
        log = ("rebase (finish): returning to refs/heads/fix/a\nrebase (start): checkout refs/remotes/origin/main\n"
               "rebase (finish): returning to refs/heads/fix/a\nrebase (start): checkout f40a9fa7a\ncommit: x\n")
        with mock.patch.object(dr, "git", lambda tree, *args: log):
            self.assertEqual(1, dr._rebases("."))
        with mock.patch.object(dr, "git", side_effect=dr.Refusal("no tree")):
            self.assertIsNone(dr._rebases("."))

    def test_a_turn_to_speed_ends_it_once_and_only_beside_a_free_pair(self):
        speed = {**dr.load_state(state_dir()), "mode": "speed", "woke_mode": "economy"}
        listed = lambda: db.OpenIssues(set())  # noqa: E731
        dr.save_state(state_dir(), {**speed, "pairs": 2})
        self.assertEqual("mode: economy to speed", self.watch(listed=listed))
        for quiet in ({"pairs": 1}, {"pairs": 2, "woke_mode": "speed"}, {"pairs": 2, "mode": "economy"}):
            with self.subTest(quiet=quiet), mock.patch.object(dr, "WATCH_LIMIT", 0.0):
                dr.save_state(state_dir(), {**speed, **quiet})
                self.assertEqual("watched 0 s: nothing new to place", self.watch(listed=listed))

    def test_a_raise_made_before_it_starts_counts_from_the_number_the_wake_read(self):
        # The conductor raised the night while it launched what its wake named, before the watch's first read.
        record(RUN, "S8", status="running")
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "woke_pairs": 2, "pairs": 3})
        self.assertEqual("pairs: 2 to 3", self.watch())
        self.assertEqual([], self.slept)

    def wake(self, open_source):
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                open_source=open_source,
                body_source=lambda n: "Title",
                branch_source=NO_BRANCH)

    def test_a_wake_github_refuses_does_not_use_up_the_raise_that_woke_the_night(self):
        # The raise was recorded as seen before the reads, so the seat stood unused until an executor's exit.
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "woke_pairs": 1, "pairs": 2})
        self.assertEqual("pairs: 1 to 2", self.watch(listed=set))

        def down():
            raise db.Refusal("gh-issue-list.sh exited 1: HTTP 502")
        self.assertIn("HTTP 502", self.wake(down))
        # Ended on at once, it would start a wake a minute while the outage lasts.
        again = f"watched {dr.UNREAD_WAIT:.0f} s: the last wake was refused"
        self.assertEqual(again, self.watch(listed=set))
        self.assertEqual(dr.UNREAD_WAIT, sum(self.slept))
        # A night with nothing left at work has no exit to wake it either.
        record(RUN, "S9", status="handed-back")
        self.slept.clear()
        self.assertEqual(again, self.watch(listed=set))
        record(RUN, "S9", status="running")
        self.assertIn("launch: none", self.wake(set))
        self.slept.clear()
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.UNREAD_WAIT):
            self.assertEqual(f"watched {2 * dr.UNREAD_WAIT:.0f} s: nothing new to place", self.watch(listed=set))

    def test_a_stop_file_beside_a_refused_wake_and_no_executor_still_wakes_the_night_to_end(self):
        # `stop file: yes` starts nothing, since an executor's exit follows it; here none does.
        record(RUN, "S9", status="handed-back")
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "woke_refused": True})
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        self.assertEqual("watched 0 s: the last wake was refused", self.watch())
        self.assertIn("end: stop-file", self.wake(set))
        self.assertEqual("stop file: yes", self.watch())

    def test_an_approval_or_answer_a_refused_wake_left_unrecorded_waits_with_it(self):
        # The list read and a text did not, so neither was recorded, and each would end the next watch at once.
        for labels in ({dr.MERGE_OK}, ()):
            with self.subTest(labels=labels):
                self.slept.clear()
                self.conduct(woke_approved=[], woke_refused=True)
                with mock.patch.object(dr, "UNREAD_WAIT", 3 * dr.WATCH_STEP):
                    self.assertEqual(
                        f"watched {3 * dr.WATCH_STEP:.0f} s: the last wake was refused",
                        self.answering(0, labels))

    def test_a_watch_a_refused_wake_ran_beside_counts_its_wait_from_the_refusal(self):
        def refused(step):
            if step == 20:
                dr.save_state(state_dir(), {**dr.load_state(state_dir()), "woke_refused": True})
        self.assertEqual(
            f"watched {20 * dr.WATCH_STEP + dr.UNREAD_WAIT:.0f} s: the last wake was refused",
            self.watch(refused))

    def test_a_pairs_lowered_and_raised_counts_from_its_lowest_and_past_what_runs(self):
        record(RUN, "S8", status="running")
        moves = {1: 1, 2: 2, 3: 3}

        def moved(step):
            state = dr.load_state(state_dir())
            dr.save_state(state_dir(), {**state, "pairs": moves.get(step, 3)})
        # Back to 2 beside two running is no free executor; 3 is.
        self.assertEqual("pairs: 1 to 3", self.watch(moved))
        self.assertEqual(3, len(self.slept))

    def ended(self, gid="S9", envelope=SUCCESS, **fields):
        """`gid`'s executor gone, with the session record its `run` wrote and no `result` has read."""
        started = NOW.isoformat()
        record(RUN, gid, pid=finished_pid(), status="running", **fields)
        (state_dir() / f"{gid}.session.json").write_text(
            json.dumps({"exit": 1, "started": started, "ended": started, "stdout": json.dumps(envelope), "stderr": ""}),
            encoding="utf-8")
        return started

    def test_an_executor_gone_with_its_exit_unread_ends_it_after_a_grace(self):
        # Run 20261227-160859 stood 48 minutes: the limit that ended its one executor refused the wake its exit made.
        self.ended()
        self.assertEqual("ended unseen: S9", self.watch())
        self.assertEqual(dr.UNSEEN_GRACE, sum(self.slept))

    def test_an_executor_whose_run_died_with_it_ends_it_too(self):
        record(RUN, "S9", pid=finished_pid(), status="running")
        self.assertEqual("ended unseen: S9", self.watch())

    def test_an_executor_at_work_or_one_with_nothing_to_read_ends_no_watch(self):
        quiet = f"watched {2 * dr.UNSEEN_GRACE:.0f} s: nothing new to place"
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.UNSEEN_GRACE):
            record(RUN, "S9", pid=os.getpid(), status="running")
            self.assertEqual(quiet, self.watch(), "alive")
            for status in ("window", "relaunch"):
                record(RUN, "S9", status=status, absorbed=self.ended())
                self.assertEqual(quiet, self.watch(), status)
            (state_dir() / "S9.pid").write_text("no pid\n", encoding="utf-8")
            self.assertEqual(quiet, self.watch(), "a pid file nobody can read")
            self.ended(worktree=".claude/worktrees/gone")
            os.rmdir(".claude/worktrees/gone")
            self.assertEqual(quiet, self.watch(), "no worktree, so `resume` could only refuse it")

    def test_an_exit_read_within_the_grace_ends_no_watch(self):
        started = self.ended()

        def read(step):
            if step == 1:
                record(RUN, "S9", status="relaunch", absorbed=started)
        with mock.patch.object(dr, "WATCH_LIMIT", 2 * dr.UNSEEN_GRACE):
            self.assertEqual(
                f"watched {2 * dr.UNSEEN_GRACE:.0f} s: nothing new to place",
                self.watch(read))

    def test_a_reset_ahead_holds_the_end_until_just_after_it(self):
        # The other executor met no limit, but the wake its end asks for would be refused by the same one.
        self.ended(envelope={**LIMIT_429, "resetsAt": (NOW + timedelta(minutes=30)).isoformat()})
        self.ended("S8")

        def passes(_step):
            self.clock += timedelta(seconds=dr.WATCH_STEP)
        self.assertEqual("ended unseen: S8, S9", self.watch(passes))
        self.assertEqual(NOW + timedelta(minutes=31), self.clock)

    def test_a_reset_past_the_watchs_own_limit_is_waited_for_and_no_other_news_ends_it_first(self):
        # A window is five hours: a wake at the watch's own limit, or on a raise, would be the last one, and refused.
        reset = NOW + timedelta(seconds=2 * dr.WATCH_LIMIT)
        self.ended(envelope={**LIMIT_429, "resetsAt": reset.isoformat()})

        def passes(step):
            self.clock += timedelta(seconds=dr.WATCH_STEP)
            if step == 5:
                dr.save_state(state_dir(), {**dr.load_state(state_dir()), "pairs": 3})
        self.assertEqual("ended unseen: S9", self.watch(passes))
        self.assertEqual(reset + timedelta(seconds=dr.WATCH_STEP), self.clock)

    def test_a_stop_file_beside_an_exit_nobody_read_still_brings_the_wake(self):
        # `stop file: yes` starts nothing, since an executor's exit follows it; here that exit has passed.
        self.ended()
        (state_dir() / "STOP").write_text("", encoding="utf-8")
        self.assertEqual("ended unseen: S9", self.watch())

    def test_a_second_watch_is_refused_while_one_runs(self):
        pid = state_dir() / dr.WATCH_PID
        pid.write_text(f"{os.getppid()}\n", encoding="utf-8")
        self.assertIn(f"refused: a watch of {RUN} is already running", self.watch())
        self.assertEqual([], self.slept)
        self.assertEqual(f"{os.getppid()}\n", pid.read_text(encoding="utf-8"), "the live watch's file is its own")
        pid.write_text("999999999\n", encoding="utf-8")
        with mock.patch.object(dr, "WATCH_LIMIT", 0.0):
            self.assertEqual("watched 0 s: nothing new to place", self.watch(), "a dead watch's file is no hold")


class HeavyWaitTests(InRoot):
    """A conducted night with no seat waits in its `watch` for heavy work's release, and for nothing else."""

    A1 = "| 1 | A1 | 1711 | Fix `src/a/x.cs` | code | none | Opus | none |"

    def setUp(self):
        super().setUp()
        self.slept = 0
        (self.root / "todo.md").write_text(tasks_of(self.A1), encoding="utf-8")

    def lowered(self, **fields):
        dr.save_state(
            state_dir(),
            {"run": RUN, "pairs": 1, "lang": "en", "conducted": True, "lent": True, "groups": {}, **fields})

    def wake(self):
        return run_cli(
            ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=lambda: {1711},
            branch_source=NO_BRANCH).splitlines()

    def watch(self, during=lambda step: None):
        def sleep(seconds):
            self.slept += 1
            self.clock += timedelta(seconds=seconds)
            during(self.slept)

        def no_read():
            raise AssertionError("a night with no seat reads no issue list")
        with mock.patch.object(dr, "SLEEP", sleep):
            return run_cli(["watch", RUN, "--tasks", "todo.md"], open_source=no_read).strip()

    def raised(self, step):
        if step == 3:
            state = dr.load_state(state_dir())
            dr.save_state(
                state_dir(),
                {**{k: v for k, v in state.items() if k not in ("lent", "lent_for_heavy")}, "pairs": 2})

    def test_lowered_by_heavy_work_it_waits_and_goes_on_at_the_release(self):
        self.lowered(lent_for_heavy=NOW.isoformat())
        lines = self.wake()
        self.assertEqual("launch: none", lines[-1])
        self.assertTrue(
            any(each.startswith("pool: the conductor lent this night's last executor to heavy work")
                for each in lines),
            lines)
        self.assertEqual("pairs: 0 to 2", self.watch(self.raised))
        self.assertEqual(3, self.slept)
        self.assertEqual("launch: A1", self.wake()[-1])

    def test_a_raise_before_the_watch_began_wakes_the_night(self):
        self.lowered(lent_for_heavy=NOW.isoformat())
        self.wake()
        self.raised(3)
        self.assertEqual("pairs: 0 to 2", self.watch())

    def test_past_the_bound_the_watch_brings_the_wake_that_ends_it(self):
        self.lowered(lent_for_heavy=NOW.isoformat())
        self.wake()
        self.assertEqual(f"watched {heavy_work.WAIT_LIMIT} s: this night waits no longer for heavy work", self.watch())
        lines = self.wake()
        self.assertEqual("end: held", lines[-1])
        self.assertTrue(any("longer than a night waits for it" in each for each in lines), lines)

    def test_lowered_for_a_priority_it_ends_as_before(self):
        self.lowered()
        self.assertEqual("end: held", self.wake()[-1])

    def test_a_reason_that_turns_to_the_priority_ends_the_wait(self):
        self.lowered(lent_for_heavy=NOW.isoformat())
        self.wake()
        self.assertEqual(
            "watched 60 s: this night waits no longer for heavy work",
            self.watch(lambda step: self.lowered(woke_pairs=0)))
        self.assertEqual("end: held", self.wake()[-1])

    def test_with_no_ready_row_it_does_not_wait(self):
        self.lowered(lent_for_heavy=NOW.isoformat())
        (self.root / "todo.md").write_text(
            tasks_of(self.A1.replace("| none | Opus", "| OWNER | Opus")),
            encoding="utf-8")
        self.assertEqual("end: drained", self.wake()[-1])
        self.assertEqual("running: none", self.watch())
        self.assertEqual(0, self.slept, "a night its wake ended leaves no watch behind")

    def test_a_wake_that_waits_after_one_that_ended_the_night_has_its_watch_wait_too(self):
        self.lowered(lent_for_heavy=NOW.isoformat(), woke_end=True)
        self.assertEqual("launch: none", self.wake()[-1])
        self.assertEqual("pairs: 0 to 2", self.watch(self.raised))

    def test_the_stop_file_wakes_a_waiting_night(self):
        self.lowered(lent_for_heavy=NOW.isoformat())
        self.wake()
        self.assertEqual(
            "watched 60 s: the stop file is there",
            self.watch(lambda step: (state_dir() / "STOP").write_text("x", encoding="utf-8")))
        self.assertEqual("end: stop-file", self.wake()[-1])

    def test_with_an_executor_at_work_the_stop_file_and_its_exit_read_as_before(self):
        self.lowered(lent_for_heavy=NOW.isoformat(), woke_pairs=0)
        record(RUN, "S8", status="running")
        self.assertEqual(
            "stop file: yes",
            self.watch(
                lambda step: (state_dir() / "STOP").write_text("x", encoding="utf-8")))
        (state_dir() / "STOP").unlink()
        self.lowered(woke_pairs=0)
        record(RUN, "S8", status="running")
        self.assertEqual("running: none", self.watch(lambda step: self.lowered(woke_pairs=0)))

    def test_a_refused_move_names_the_reason_for_the_number(self):
        for fields, said in (
            ({"lent_for_heavy": NOW.isoformat()}, "to 0 for heavy work on the machine"),
            ({}, "to 0 for a repository the owner put first")
        ):
            with self.subTest(said=said):
                self.lowered(**fields)
                self.assertIn(said, run_cli(["tasks", "move", "--tasks", "todo.md", "--run", RUN, "A1"]))
        state = {"conducted": True, "pairs": 1, "groups": {"A1": {"rows": []}}}
        with mock.patch.object(heavy_work, "seats", return_value=2):
            self.assertIn("to 1 while heavy work holds 2 of the machine's seats", dr.over_pool(state, "B1"))

    def test_a_mark_that_is_no_time_waits_for_nothing(self):
        for mark in ("soon", 7, "2026-11-01T00:00:00"):
            with self.subTest(mark=mark):
                self.lowered(lent_for_heavy=mark)
                self.assertEqual("end: held", self.wake()[-1])


class WeeklyTests(InRoot):
    # No cheap source exists today (2026-11-01-dispatch-spike.md, Weekly figure), so the with-source cases run on an
    # injected one; they document the contract for the day a source is found.
    RESET = "2026-11-06T09:00:00+00:00"

    def start(self):
        if not (state_dir() / "state.json").is_file():
            dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})

    def usage(self, source=None):
        self.start()
        return run_cli(["usage", RUN], weekly_source=source)

    def wake(self, source=None):
        self.start()
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                weekly_source=source,
                body_source=lambda n: "",
                open_source=lambda: {1440},
                branch_source=NO_BRANCH).splitlines()

    def test_no_source_is_not_read_and_never_ends_the_night(self):
        self.assertIsNone(dr.WEEKLY_SOURCE)
        self.assertIsNone(dr.read_weekly())
        self.assertFalse(dr.week_ends_night(None))
        self.assertEqual("weekly: not read, no source is set\n", self.usage())
        self.assertEqual(["weekly: not read, no source is set", "launch: S1 S3"], self.wake()[-2:])
        self.assertNotIn("start", dr.load_state(state_dir())["usage"])

    def test_a_real_reading_after_unread_wakes_is_the_start(self):
        self.wake()
        self.wake()
        self.assertEqual(
            f"weekly: 75% left, resets {self.RESET}\n",
            self.usage(lambda: {"percentUsed": 25, "resetsAt": self.RESET}))
        recorded = dr.load_state(state_dir())["usage"]
        self.assertEqual((75.0, False), (recorded["start"]["percent_left"], "end" in recorded))

    def test_every_wake_prints_one_weekly_line(self):
        for source, expected in (
            (None, "weekly: not read, no source is set"),
            (lambda: {"percentUsed": 40, "resetsAt": self.RESET}, f"weekly: 60% left, resets {self.RESET}")
        ):
            lines = self.wake(source)
            self.assertEqual([expected], [text for text in lines if text.startswith("weekly:")])

    def test_a_failed_reading_is_recorded_and_is_not_the_limit(self):
        def broken():
            raise OSError("no token file")
        self.assertEqual("weekly: reading failed: no token file\n", self.usage(broken))
        failed = dr.load_state(state_dir())["usage"]["failed"]
        self.assertEqual((1, "no token file"), (failed["count"], failed["why"]))
        with self.assertRaises(dr.ReadingFailed):
            dr.read_weekly(broken)
        self.assertEqual("launch: S1 S3", self.wake(broken)[-1])

    def test_failures_keep_a_count_and_the_last_reason_not_a_list(self):
        for n in range(5):
            self.clock = NOW + timedelta(minutes=n)
            self.usage(lambda n=n: (_ for _ in ()).throw(OSError(f"broken {n}")))
        usage = dr.load_state(state_dir())["usage"]
        self.assertEqual(
            {"count": 5, "at": (NOW + timedelta(minutes=4)).isoformat(), "why": "broken 4"},
            usage["failed"])
        self.assertNotIn("failures", usage)

    def test_the_next_wake_reads_again_after_a_failure(self):
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("timed out")
            return {"percentUsed": 10, "resetsAt": self.RESET}
        first = self.wake(flaky)
        self.assertIn("weekly: reading failed: timed out", first)
        second = self.wake(flaky)
        self.assertEqual(2, len(calls))
        self.assertNotIn("weekly: reading failed: timed out", second)
        self.assertEqual(90.0, dr.load_state(state_dir())["usage"]["start"]["percent_left"])
        self.assertEqual(1, dr.load_state(state_dir())["usage"]["failed"]["count"])

    def test_one_percent_left_ends_the_night_and_two_does_not(self):
        stamp = datetime(2026, 11, 6, tzinfo=timezone.utc)
        self.assertTrue(dr.week_ends_night(dr.WeeklyReading(1.0, stamp)))
        self.assertTrue(dr.week_ends_night(dr.WeeklyReading(0.0, stamp)))
        self.assertFalse(dr.week_ends_night(dr.WeeklyReading(2.0, stamp)))
        self.assertEqual("end: week", self.wake(lambda: {"percentUsed": 99, "resetsAt": self.RESET})[-1])
        self.assertEqual("launch: S1 S3", self.wake(lambda: {"percentUsed": 98, "resetsAt": self.RESET})[-1])

    def test_the_reading_maps_percent_used_to_percent_left(self):
        reading = dr.read_weekly(lambda: {"percentUsed": 37.5, "resetsAt": self.RESET})
        self.assertEqual(62.5, reading.percent_left)
        self.assertEqual(datetime.fromisoformat(self.RESET), reading.resets_at)
        for bad in (
            {},
            {"percentUsed": "most", "resetsAt": self.RESET},
            {"percentUsed": 5, "resetsAt": "soon"},
            {"percentUsed": 140, "resetsAt": self.RESET},
            [1]
        ):
            with self.assertRaises(dr.ReadingFailed, msg=bad):
                dr.read_weekly(lambda bad=bad: bad)

    def test_usage_records_start_once_and_end_on_every_later_reading(self):
        self.assertEqual(
            f"weekly: 60% left, resets {self.RESET}\n",
            self.usage(lambda: {"percentUsed": 40, "resetsAt": self.RESET}))
        self.clock = NOW + timedelta(hours=3)
        self.usage(lambda: {"percentUsed": 55, "resetsAt": self.RESET})
        self.clock = NOW + timedelta(hours=6)
        self.usage(lambda: {"percentUsed": 70, "resetsAt": self.RESET})
        recorded = dr.load_state(state_dir())["usage"]
        self.assertEqual((60.0, 30.0), (recorded["start"]["percent_left"], recorded["end"]["percent_left"]))
        self.assertEqual(NOW.isoformat(), recorded["start"]["at"])


class ReportTests(InRoot):
    # The morning report's facts, in English, for the dispatcher to write up in --lang (spec section 10).
    SECTIONS = [
        "## Merged",
        "## Needs a human",
        "## Interrupted",
        "## Filed overnight",
        "## Left in the backlog",
        "## Usage",
        "## Syncs"]

    def report(self, text=FIXTURE):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return run_cli(
            ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=lambda: {1440},
            branch_source=NO_BRANCH).splitlines()

    def section(self, lines, heading):
        start = lines.index(heading) + 1
        rest = [i for i, text in enumerate(lines[start:], start) if text.startswith("## ")]
        return lines[start:rest[0] if rest else len(lines)]

    def test_the_report_has_the_seven_sections_in_order(self):
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            rounds=MERGED_S1["rounds"],
            review_end="clean",
            filed=[1701],
            usage=SESSION_USAGE,
            usage_sources=["modelUsage"],
            cost_usd=0.787,
            usage_models={
                "claude-sonnet-5-5": {"input_tokens": 44, "output_tokens": 4906},
                "claude-opus-5-5": {"input_tokens": 14, "output_tokens": 3868}})
        record(RUN, "M2", status="running")
        lines = self.report()
        self.assertEqual(self.SECTIONS, [text for text in lines if text.startswith("## ")])
        merged = self.section(lines, "## Merged")
        self.assertEqual(1, len(merged), merged)
        for fact in (
            "S1",
            "#1690",
            OID,
            "#1682",
            "#1683",
            "full raised 5 fixed 5 refused 0",
            "recheck raised 2 fixed 1 refused 1",
            "review clean",
            "filed #1701"
        ):
            self.assertIn(fact, merged[0])
        self.assertEqual(["none"], self.section(lines, "## Needs a human"))
        # FIXTURE's In progress holds none of M2's rows, so nothing keeps the run open for a resume line.
        self.assertEqual(["M2 running"], self.section(lines, "## Interrupted"))
        self.assertEqual(["#1701"], self.section(lines, "## Filed overnight"))
        self.assertIn("J1 wave 2: waits until 2026-11-09", self.section(lines, "## Left in the backlog"))
        usage = self.section(lines, "## Usage")
        self.assertIn(
            "S1: 1662280 tokens (input 58, cache write 108512, cache read 1544936, output 8774), $0.79, "
            "from modelUsage",
            usage)
        self.assertIn("S1 claude-sonnet-5-5: 4950 tokens (input 44, cache write 0, cache read 0, output 4906)", usage)
        self.assertIn("S1 claude-opus-5-5: 3882 tokens (input 14, cache write 0, cache read 0, output 3868)", usage)

    def test_a_night_something_hung_on_lists_each_hang(self):
        hang = {
            "command": "until docker exec db await_startup; do sleep 2; done",
            "seconds": 1380,
            "followed": "the executor was told and went on"}
        record(RUN, "S1", status="running", hangs=[hang, "garbled"])
        lines = self.report()
        self.assertEqual(
            self.SECTIONS[:3] + ["## Hung commands"] + self.SECTIONS[3:],
            [text for text in lines if text.startswith("## ")])
        self.assertEqual(
            ['S1: "until docker exec db await_startup; do sleep 2; done" stood 23 min and was ended; '
             "the executor was told and went on"],
            self.section(lines, "## Hung commands"))

    def test_each_usage_row_says_which_field_it_came_from(self):
        full = "from modelUsage"
        last = "from usage, the last turn alone"
        for sources, text in (
            (["modelUsage"], full),
            (["usage"], last),
            (None, last),
            ("garbled", last),
            ([[], {}], last),
            ([["modelUsage"], "modelUsage"], full),
            (["usage", "modelUsage"], f"{full}, and {last}")
        ):
            with self.subTest(sources=sources):
                record(RUN, "S1", status="running", usage={"input_tokens": 20}, usage_sources=sources)
                row = self.section(self.report(), "## Usage")[0]
                self.assertEqual(f"S1: 20 tokens (input 20, cache write 0, cache read 0, output 0), {text}", row)

    def test_one_model_gets_no_line_of_its_own_and_a_garbled_cost_is_not_printed(self):
        record(
            RUN,
            "S1",
            status="running",
            usage={"input_tokens": 20},
            usage_sources=["modelUsage"],
            cost_usd="x",
            usage_models={"claude-opus-5-5": {"input_tokens": 20}})
        self.assertEqual(
            ["S1: 20 tokens (input 20, cache write 0, cache read 0, output 0), from modelUsage"],
            self.section(self.report(), "## Usage")[:-1])

    def test_what_the_interview_files_or_closes_is_filed_overnight(self):
        # A close comment is a comment on an issue, so it counts as the spec's filed or commented on.
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            rounds=MERGED_S1["rounds"],
            review_end="clean",
            filed=[1701])
        for issue in ("1705", "1706", "1705"):
            self.assertEqual("", run_cli(["filed", RUN, issue]))
        self.assertEqual([1705, 1706], dr.load_state(state_dir())["placed"])
        self.assertEqual(["#1701, #1705, #1706"], self.section(self.report(), "## Filed overnight"))
        for bad in ("0", "-3", "#1705", "\u0661\u0662"):
            with self.subTest(issue=bad):
                self.assertIn(f"refused: {bad!r} is not an issue number", run_cli(["filed", RUN, bad]))
        self.assertIn("is missing; the run was never started", run_cli(["filed", "20261101-230000", "1707"]))

    def test_an_unread_week_is_said_so(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        self.assertIn("weekly: not read", self.section(self.report(), "## Usage"))
        dr.take_reading(state_dir(), None)
        self.assertIn("weekly: not read", self.section(self.report(), "## Usage"))
        dr.take_reading(state_dir(), lambda: {"percentUsed": "x"})
        usage = self.section(self.report(), "## Usage")
        self.assertIn("weekly: not read", usage)
        self.assertTrue(
            any(text.startswith(f"weekly: reading failed, 1 in all, the last at {NOW.isoformat()}: ")
                for text in usage),
            usage)

    def test_each_hand_back_names_its_reason_and_its_worktree(self):
        record(
            RUN,
            "S1",
            status="returned",
            closed_from="handed-back",
            reason="needs a provider key only the owner has")
        record(RUN, "M1", status="crash-hand-back", reason="a second crash: no result; exit 1")
        os.rmdir(".claude/worktrees/dispatch-m1")
        state = dr.load_state(state_dir())
        state["placed"] = [1702]
        dr.save_state(state_dir(), state)
        waiting = line(depends="OWNER", number=1702, gid="Z9", wave=3)
        needs = self.section(self.report(tasks_of(*REMAINING_ROWS.splitlines(), waiting)), "## Needs a human")
        self.assertIn(
            "S1 handed-back: needs a provider key only the owner has; "
            "worktree .claude/worktrees/dispatch-s1 left in place",
            needs)
        self.assertIn(
            "M1 crash-hand-back: a second crash: no result; exit 1; "
            "worktree .claude/worktrees/dispatch-m1 removed",
            needs)
        self.assertIn("#1702: filed overnight, waits on a human", needs)

    def test_an_issue_a_merge_left_open_is_named_so_and_not_as_filed(self):
        # 1440 is the open issue: M1's merge closed the rest of its batch, and the dispatcher placed this row again.
        rows = [row for row in REMAINING_ROWS.splitlines() if "| 1440 |" not in row]
        text = tasks_of(*rows, line(depends="OWNER", number=1440, gid="Z9", wave=3))
        # One the interview filed is in `placed` alone, and it was filed overnight whatever its merge left open.
        for placed, shown in (([1701], "#1701"), ([1701, 1440], "#1701, #1440")):
            with self.subTest(placed=placed):
                record(
                    RUN,
                    "M1",
                    status="done",
                    closed_from="verified",
                    pr=1690,
                    merge_oid=OID,
                    rounds=MERGED_S1["rounds"],
                    review_end="clean",
                    filed=[1701],
                    issues=[1685, 1440],
                    decisions=["#1440 left open: needs a provider key"])
                state = dr.load_state(state_dir())
                state["placed"] = placed
                dr.save_state(state_dir(), state)
                lines = self.report(text)
                self.assertEqual(
                    ["#1440: left open by M1's merge, waits on a human"],
                    self.section(lines, "## Needs a human"))
                self.assertEqual([shown], self.section(lines, "## Filed overnight"))
                self.assertIn("#1440 left open: needs a provider key", self.section(lines, "## Merged")[0])


    def test_the_report_says_what_landed_of_an_issue_and_what_is_left(self):
        rows = [row for row in REMAINING_ROWS.splitlines() if "| 1440 |" not in row]
        landed, left = "a" * 300, "b" * 300
        for merges, depends, needs in (
            (1, "none", ["none"]),
            (1, "OWNER", ["#1440: left open by M1's merge, waits on a human"]),
            (
                3,
                "OWNER",
                ["#1440: left open by M3's merge, 3 parts of this run landed and the last left no less to "
                 "do than the one before it, waits on a human"])
        ):
            with self.subTest(merges=merges, depends=depends):
                dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
                for n in range(1, merges + 1):
                    record(
                        RUN,
                        f"M{n}",
                        status="done",
                        closed_from="verified",
                        pr=1690 + n,
                        merge_oid=OID,
                        rounds=MERGED_S1["rounds"],
                        review_end="clean",
                        filed=[],
                        issues=[1440],
                        keys=["#1440"],
                        decisions=[f"#1440 part landed: {landed};\n left: {left}", "c" * 300])
                text = tasks_of(*rows, line(depends=depends, number=1440, gid="Z9", wave=3, task="The migration"))
                lines = self.report(text)
                self.assertEqual(needs, self.section(lines, "## Needs a human"))
                self.assertEqual(merges, len(self.section(lines, "## Merged")))
                for shown in self.section(lines, "## Merged"):
                    self.assertIn(f"decisions: #1440 part landed: {landed}; left: {left} / {'c' * 199}…", shown)
                data = dr.night_result(".", RUN, "todo.md", db.date(2026, 11, 1), lambda: {1440}, OWNED)
                asked = {q["issue"]: q["text"] for q in data["questions"]}
                self.assertEqual(
                    {
                        (1, "none"): None,
                        (1, "OWNER"): "The migration",
                        (3, "OWNER"): "3 parts of this run landed and the last left no less to do than "
                                      "the one before it: The migration"}[merges, depends],
                    asked.get(1440))

    def test_each_executors_decisions_are_shown_on_its_line(self):
        # The morning report shows the decisions in place of the report nobody read (docs/commands/ship.md).
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            rounds=[],
            review_end=None,
            decisions=["kept the narrower grant", "split the test\n## Merged forged"])
        record(
            RUN,
            "M1",
            status="returned",
            closed_from="handed-back",
            reason="needs a key",
            decisions=["left the provider alone"])
        lines = self.report()
        self.assertTrue(
            self.section(lines, "## Merged")[0].endswith(
                "; decisions: kept the narrower grant / split the test ## Merged forged"),
            lines)
        needs = self.section(lines, "## Needs a human")
        self.assertTrue(
            any(text.endswith("left in place; decisions: left the provider alone") for text in needs),
            needs)
        self.assertEqual(1, lines.count("## Merged"))

    def test_each_merge_line_names_its_pr_title_on_one_line(self):
        # The title is the executor's text, so a line break in it must not forge a report line.
        title = "Narrow the grants\n## Merged forged"
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            title=title,
            merge_oid=OID,
            rounds=MERGED_S1["rounds"],
            review_end="clean",
            filed=[])
        lines = self.report()
        merged = self.section(lines, "## Merged")
        self.assertTrue(
            merged[0].startswith(f'S1 #1690 "Narrow the grants ## Merged forged" merged as {OID}: '),
            merged)
        self.assertEqual(1, lines.count("## Merged"))
        record(
            RUN,
            "S1",
            status="verified",
            pr=1690,
            title=title,
            merge_oid=OID,
            rounds=[],
            review_end=None,
            unreviewed=True)
        self.assertTrue(self.section(self.report(), "## Needs a human")[0].startswith(
            f'S1 #1690 "Narrow the grants ## Merged forged" merged as {OID}, merged with no review round'))

    def test_a_merge_main_does_not_hold_yet_is_not_reported_as_merged(self):
        # verify passed, then the pull or the containment read failed, so `tasks done` never ran.
        record(RUN, "S1", status="verified", pr=1690, merge_oid=OID, rounds=MERGED_S1["rounds"], review_end="clean")
        lines = self.report()
        self.assertEqual(["none"], self.section(lines, "## Merged"))
        self.assertIn(
            f"S1 #1690 merged as {OID}, not confirmed in main: its rows are still In progress and "
            "worktree .claude/worktrees/dispatch-s1 is left in place",
            self.section(lines, "## Needs a human"))

    def test_a_merge_nobody_reviewed_lands_but_is_not_reported_as_merged(self):
        # `result` flags a merge with no round from a session that cannot have reviewed it earlier.
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            rounds=[],
            review_end=None,
            filed=[1701],
            unreviewed=True)
        lines = self.report()
        self.assertEqual(["none"], self.section(lines, "## Merged"))
        self.assertIn(
            f"S1 #1690 merged with no review round, as {OID}: #1682, #1683; filed #1701",
            self.section(lines, "## Needs a human"))
        record(RUN, "S1", status="verified", pr=1690, merge_oid=OID, rounds=[], review_end=None, unreviewed=True)
        self.assertTrue(self.section(self.report(), "## Needs a human")[0].startswith(
            f"S1 #1690 merged as {OID}, merged with no review round, not confirmed in main"))

    def test_a_merge_its_transcript_cleared_says_where_its_round_was_seen(self):
        # It reported no round, so "review not run" would contradict the evidence that put it under Merged.
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            rounds=[],
            review_end=None,
            filed=[1701],
            unreviewed=False,
            review_seen="transcript")
        self.assertEqual(
            [f"S1 #1690 merged as {OID}: #1682, #1683; no rounds reported; a branch-reviewer round in "
             "its transcript; filed #1701"],
            self.section(self.report(), "## Merged"))


class TranscriptTests(unittest.TestCase):
    def test_the_slug_turns_every_other_character_into_a_dash(self):
        self.assertEqual(
            "C--dev-ashamray-blueprint-backend--claude-worktrees-dispatch",
            dr.project_slug(r"C:\dev\ashamray\blueprint-backend\.claude\worktrees\dispatch"))

    def test_a_session_id_names_its_file_and_none_takes_the_newest_since_the_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects, worktree = Path(tmp) / "projects", os.path.join(tmp, "wt")
            folder = projects / dr.project_slug(os.path.abspath(worktree))
            with mock.patch.object(dr, "PROJECTS", projects):
                self.assertEqual(str(folder / "43b7cd26-0682.jsonl"), dr.transcript_path(worktree, "43b7cd26-0682", 0))
                self.assertIsNone(dr.transcript_path(worktree, "../../x", 0))
                self.assertIsNone(dr.transcript_path(worktree, None, 0))
                folder.mkdir(parents=True)
                created = {"old.jsonl": 100.0, "new.jsonl": 205.0, "newer.txt": 300.0}
                for name in created:
                    (folder / name).write_text("{}\n", encoding="utf-8")
                with mock.patch.object(dr, "_created", lambda path: created[Path(path).name]):
                    self.assertEqual(str(folder / "new.jsonl"), dr.transcript_path(worktree, None, 200.0))
                    self.assertIsNone(dr.transcript_path(worktree, None, 250.0))
                # A file not dated, or gone before its stat, is passed over and the rest still answer.
                created["old.jsonl"] = None
                with mock.patch.object(dr, "_created", lambda path: created[Path(path).name]):
                    self.assertEqual(str(folder / "new.jsonl"), dr.transcript_path(worktree, None, 0.0))

    def test_a_transcript_is_dated_by_its_first_entry_where_no_creation_time_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "a.jsonl")
            path.write_text(
                '{"type": "summary"}\n{"timestamp": "1970-01-01T00:01:40Z"}\n'
                '{"timestamp": "2026-01-01T00:00:00Z"}\n',
                encoding="utf-8")
            # The change time a later append moved, which is all Linux and macOS keep beside the content.
            stat = mock.Mock(spec=["st_ctime"], st_ctime=9e9)
            with mock.patch.object(dr.os, "stat", return_value=stat):
                with mock.patch.object(dr.os, "name", "posix"):
                    self.assertEqual(100.0, dr._created(path))
                with mock.patch.object(dr.os, "name", "nt"):
                    self.assertEqual(9e9, dr._created(path))
            born = mock.Mock(spec=["st_ctime", "st_birthtime"], st_ctime=9e9, st_birthtime=50.0)
            with mock.patch.object(dr.os, "stat", return_value=born):
                self.assertEqual(50.0, dr._created(path))
            path.write_text("", encoding="utf-8")
            self.assertIsNone(dr._first_entry_time(path))
            self.assertIsNone(dr._created(Path(tmp, "gone.jsonl")))


class StrangersIssues(InRoot):
    """`wake`, `launch` and `report` over a row the repository owner did not open, each through its command line."""

    def wake(self, *flags, owned=frozenset()):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(line(depends="OWNER" if flags else "none")))
        run_cli(["start", "--pairs", "2", "--tasks", "todo.md", *flags])
        name = dr.open_run(".", "todo.md")[0]
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", name, "--tasks", "todo.md"],
                body_source=lambda n: "",
                open_source=set,
                branch_source=NO_BRANCH,
                owned_source=lambda: owned).splitlines()

    def test_wake_launches_none_of_them_and_the_owners_as_ever(self):
        self.assertEqual("end: drained", self.wake()[-1])
        shutil.rmtree("artifacts")
        self.assertEqual("launch: Z1", self.wake(owned=frozenset({1700}))[-1])

    def test_wake_reads_no_claim_of_them(self):
        with mock.patch.object(dr, "group_claim", wraps=db.group_claim) as read:
            self.wake()
            self.assertEqual([], read.call_args_list)
            shutil.rmtree("artifacts")
            self.wake(owned=frozenset({1700}))
            self.assertEqual(["Z1"], [call.args[0].id for call in read.call_args_list])

    def test_wake_under_berserk_launches_none_of_them(self):
        self.assertEqual("end: drained", self.wake("--berserk")[-1])
        shutil.rmtree("artifacts")
        self.assertEqual("launch: Z1", self.wake("--berserk", owned=frozenset({1700}))[-1])

    def test_a_failed_read_of_the_authors_launches_nothing(self):
        def failed():
            raise db.Refusal("gh-issue-owned.sh exited 3")
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(line()))
        run_cli(["start", "--pairs", "2", "--tasks", "todo.md"])
        name = dr.open_run(".", "todo.md")[0]
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            printed = run_cli(
                ["wake", name, "--tasks", "todo.md"],
                body_source=lambda n: "",
                open_source=set,
                branch_source=NO_BRANCH,
                owned_source=failed)
        self.assertIn("refused: gh-issue-owned.sh exited 3", printed)
        self.assertNotIn("launch:", printed)

    def test_launch_refuses_a_group_wake_never_named(self):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(FIXTURE)
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "S1",
                "--branch",
                BRANCH,
                "--worktree",
                WORKTREE]))
        make_worktree(WORKTREE)
        porcelain = f"worktree {self.root / WORKTREE}\nHEAD {HEAD}\nbranch refs/heads/{BRANCH}\n\n"
        argv = ["launch", RUN, "S1", "--tasks", "todo.md", "--branch", BRANCH, "--worktree", WORKTREE]
        with mock.patch.object(dr, "git", lambda root, *args: porcelain):
            refused = run_cli(argv, owned_source=lambda: frozenset({1682}))
            self.assertIn(f"refused: S1 is not launched: {db.NOT_OWNERS}: #1683", refused)
            self.assertNotIn("status", dr.load_state(state_dir())["groups"]["S1"])
            self.assertEqual("", run_cli(argv, owned_source=lambda: frozenset({1682, 1683})))

    def test_the_morning_report_names_what_it_left(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(line()))
        lines = run_cli(
            ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=set,
            owned_source=frozenset).splitlines()
        self.assertIn(f"Z1 wave 1: {db.NOT_OWNERS}: #1700", lines)


class TaskTextIsAFile(InRoot):
    """The helper reads what a shell would otherwise have expanded on the command line."""

    def run_group(self):
        Path("fake").mkdir(exist_ok=True)
        (Path("fake") / "claude.py").write_text(FAKE_CLAUDE, encoding="utf-8")
        (Path("fake") / "reply.bin").write_bytes(b"{}")
        (Path("fake") / "code.txt").write_text("0", encoding="utf-8")
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        with mock.patch.object(dr, "CLAUDE_COMMAND", [sys.executable, str(Path("fake/claude.py").resolve())]):
            return run_cli(["run", RUN, "S1"])

    def test_a_backtick_in_the_text_arrives_as_text(self):
        make_worktree(WORKTREE)
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        task_text("S1", "Read `guard.py` and $(id)")
        self.assertEqual("", self.run_group())
        seen = json.loads(Path("fake/seen.json").read_text(encoding="utf-8"))
        self.assertIn("Read `guard.py` and $(id) --dispatched", seen["stdin"])

    def test_a_group_with_no_file_starts_nothing(self):
        make_worktree(WORKTREE)
        self.assertIn("refused: could not read S1's task text", self.run_group())
        self.assertFalse(Path("fake/seen.json").exists())

    def test_the_text_is_held_to_what_the_flag_was(self):
        make_worktree(WORKTREE)
        record(RUN, "S1", status="running", branch=BRANCH, worktree=WORKTREE)
        for text, why in (("two\nlines", "line break"), ("", "is empty"), ("go --berserk", "only the dispatcher")):
            with self.subTest(text=text):
                task_text("S1", text)
                self.assertIn(why, self.run_group())

    def test_the_flag_is_gone(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            db.main(["run", RUN, "S1", "--description", "x"])


RESUMED_TREE = ".claude/worktrees/game-day"
RESUMED_BRANCH = "chore/game-day-workflow"
SCRIPT = "artifacts/handoff/apply-game-day.py"
EDITED = ".github/workflows/game-day.yml"
REPLACEMENT = "artifacts/handoff/fix-game-day.py"
MARKED = f"OWNER; {db.SENT_BACK}"
# The later night that resumes the group RUN sent back.
NEXT = "20261102-220000"


class ResumeTests(InRoot):
    """A group handed back on a denied edit, resumed once the owner has run its script."""

    def setUp(self):
        super().setUp()
        self.head, self.branch, self.status = HEAD, RESUMED_BRANCH, ""
        self.handoff = self.root / RESUMED_TREE / "artifacts" / "handoff"
        self.handoff.mkdir(parents=True)
        (self.root / RESUMED_TREE / SCRIPT).write_text("print('apply')\n", encoding="utf-8")
        self.write_record()

    def write_record(self, **fields):
        record = {
            "group": "Z1",
            "issues": [1700],
            "branch": RESUMED_BRANCH,
            "head": HEAD,
            "script": SCRIPT,
            "receipt": f"{SCRIPT}.receipt",
            "paths": [EDITED],
            **fields}
        (self.handoff / "resume.json").write_text(json.dumps(record), encoding="utf-8")

    def receipt(self, text):
        (self.root / RESUMED_TREE / f"{SCRIPT}.receipt").write_text(text, encoding="utf-8", newline="")

    def git(self, root, *args):
        if args[:2] == ("worktree", "list"):
            return (f"worktree {self.root.as_posix()}\nHEAD {HEAD}\nbranch refs/heads/main\n\n"
                    f"worktree {(self.root / RESUMED_TREE).as_posix()}\nHEAD {self.head}\n"
                    f"branch refs/heads/{self.branch}\n\n")
        if args[0] == "rev-parse":
            return f"{self.head}\n"
        if args == ("branch", "--show-current"):
            return f"{self.branch}\n"
        if args[0] == "status":
            self.assertEqual(("status", "--porcelain", "-z", "--untracked-files=all"), args)
            return self.status
        if args[0] == "reflog":
            return ""
        raise AssertionError(f"an unexpected git read: {args}")

    def run_handoff(self, script=SCRIPT, paths=(EDITED,)):
        """The executor's `handoff` in its own worktree, in place of setUp's record; returns what it printed."""
        (self.handoff / "resume.json").unlink(missing_ok=True)
        with mock.patch.object(dr, "git", self.git):
            return run_cli([
                "handoff",
                "Z1",
                script,
                "--issues",
                "1700",
                "--paths",
                *paths,
                "--root",
                str(self.root / RESUMED_TREE)])

    def row(self, depends="none", **cells):
        return line(depends=depends, task=f"Add `{EDITED}`", **cells)

    def back(self, depends="none", flag=True, verdict=None, **cells):
        """Launch Z1 as a night would, then send it back the way the dispatcher does; returns what `back` printed.
        `verdict` is the digest `result` records for a verdict script it wrote."""
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "berserk": flag, "groups": {}})
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(self.row(depends, **cells)))
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "Z1",
                "--branch",
                RESUMED_BRANCH,
                "--worktree",
                RESUMED_TREE]))
        with mock.patch.object(dr, "git", self.git):
            self.assertEqual(
                "",
                run_cli([
                    "launch",
                    RUN,
                    "Z1",
                    "--tasks",
                    "todo.md",
                    "--branch",
                    RESUMED_BRANCH,
                    "--worktree",
                    RESUMED_TREE]))
            if verdict is not None:
                state = dr.load_state(state_dir())
                state["groups"]["Z1"]["verdict_sha256"] = verdict
                dr.save_state(state_dir(), state)
            out = run_cli(["tasks", "back", "--tasks", "todo.md", "--run", RUN, "Z1"])
        return out

    def owner_runs_the_script(self):
        self.status = f" M {EDITED}\0"
        self.receipt(f"head {HEAD}\n{EDITED} written\napplied\n")

    def listed(self):
        with open("todo.md", encoding="utf-8", newline="") as handle:
            return handle.read()

    def wake(self, text=None, pairs=2, flag=True):
        text = self.listed() if text is None else text
        dr.save_state(state_dir(NEXT), {"run": NEXT, "pairs": pairs, "lang": "en", "berserk": flag, "groups": {}})
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"), mock.patch.object(dr, "git", self.git):
            return run_cli(
                ["wake", NEXT, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=lambda: {1440},
                branch_source=NO_BRANCH).splitlines()

    def board(self, text=None, run=None):
        if text is not None:
            with open("todo.md", "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
        with mock.patch.object(dr, "git", self.git):
            return run_cli(
                ["board", "--tasks", "todo.md", "--today", "2026-11-01", *(("--run", run) if run else ())],
                body_source=lambda n: "",
                open_source=lambda: {1440},
                branch_source=NO_BRANCH).splitlines()

    def held(self):
        lines = [text for text in self.board() if text.startswith("resume held ")]
        self.assertEqual(1, len(lines), lines)
        return lines[0]

    def store(self):
        return json.loads((self.root / dr.HANDBACKS).read_text(encoding="utf-8"))

    def test_back_records_the_hand_back_from_the_runs_state_and_the_clean_tree(self):
        self.assertEqual(f"resume recorded Z1: {SCRIPT} in {RESUMED_TREE}\n", self.back())
        record = self.store()[RESUMED_TREE]
        self.assertEqual(
            (RUN, "Z1", [1700], RESUMED_BRANCH, HEAD, [EDITED]),
            (record["run"], record["group"], record["issues"], record["branch"], record["head"], record["paths"]))
        self.assertEqual({"#1700": {"marked": MARKED, "before": "none"}}, record["rows"])
        self.assertIn(f"| {MARKED} |", self.listed())

    def test_result_json_shape(self):
        self.back(flag=False)
        state = dr.load_state(state_dir())
        state["groups"]["Z1"].update(
            reason="a deny refused the workflow edit",
            cost_usd=0.5,
            usage={
                "input_tokens": 1,
                "cache_creation_input_tokens": 2,
                "cache_read_input_tokens": 3,
                "output_tokens": 4})
        dr.save_state(state_dir(), state)
        hang = {"command": "dotnet test", "seconds": 9180, "followed": "the executor was told and went on"}
        record(
            RUN,
            "S1",
            status="done",
            closed_from="verified",
            pr=1690,
            merge_oid=OID,
            filed=[1701],
            cost_usd=1.25,
            usage=SESSION_USAGE,
            hangs=[hang],
            launched="2026-11-01T01:00:00+00:00",
            mode="speed",
            rebases=2)
        later = line(number=1711, gid="Z2", depends="2026-11-09")
        text = self.listed().replace("\n\n## Tracking", f"\n{later}\n\n## Tracking", 1)
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        run_cli(
            ["result", "--run", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
            open_source=lambda: {1700, 1711})
        data = json.loads((state_dir() / "result.json").read_text(encoding="utf-8"))
        script = data["handbacks"][0]["script"]
        self.assertTrue(Path(script).is_absolute() and Path(script).samefile(self.root / RESUMED_TREE / SCRIPT), script)
        self.assertEqual(
            {
                "run": RUN,
                "ended": "night-end",
                "limit_reset": None,
                "merged": [{"group": "S1", "issues": [1682, 1683], "pr": 1690}],
                "handbacks": [{
                    "group": "Z1",
                    "issues": [1700],
                    "script": script,
                    "sha256": self.store()[RESUMED_TREE]["sha256"],
                    "why": "a deny refused the workflow edit"}],
                "filed": [1701],
                "hangs": [{
                    "group": "S1",
                    "command": "dotnet test",
                    "seconds": 9180,
                    "followed": "the executor was told and went on"}],
                "questions": [{"issue": 1700, "text": "a deny refused the workflow edit"}],
                "left": [{"issue": 1711, "why": "waits until 2026-11-09"}],
                "modes": {
                    "economy": {"groups": 1, "rebases": 0, "unmerged": 1, "input": 6, "output": 4, "cost_usd": 0.5},
                    "speed": {
                        "groups": 1,
                        "rebases": 2,
                        "unmerged": 0,
                        "input": 58 + 108512 + 1544936,
                        "output": 8774,
                        "cost_usd": 1.25}},
                "tokens": {"input": 6 + 58 + 108512 + 1544936, "output": 4 + 8774, "cost_usd": 1.75}},
            data)

    def test_an_applied_receipt_lifts_the_hold_on_either_night(self):
        resumed = f"resumed Z1: owner applied {SCRIPT} in {RESUMED_TREE} on {RESUMED_BRANCH}"
        for flag in (True, False):
            with self.subTest(flag=flag):
                (self.root / dr.HANDBACKS).unlink(missing_ok=True)
                self.status = ""
                self.assertIn("resume recorded", self.back(flag=flag))
                self.assertEqual("end: drained", self.wake(flag=flag)[-1], "held until the owner runs the script")
                self.owner_runs_the_script()
                self.assertEqual([resumed, "launch: Z1"], self.wake(flag=flag)[-2:])
        lines = self.board()
        self.assertTrue(lines[0].startswith("Z1 | wave 1 | resumed | free"), lines)
        self.assertEqual(resumed, lines[-1])

    def test_what_the_executor_writes_alone_resumes_nothing(self):
        # A resume.json, an applied receipt and a dirty tree in the worktree, but no back recorded them.
        self.owner_runs_the_script()
        text = tasks_of(self.row(MARKED))
        self.assertEqual("end: drained", self.wake(text)[-1])
        self.assertFalse(any(t.startswith(("resumed ", "resume held ")) for t in self.board(text)))

    def test_back_records_nothing_the_tree_or_the_run_does_not_bear_out(self):
        cases = [
            (lambda: setattr(self, "status", f" M {EDITED}\0"), f"{RESUMED_TREE} is not clean: {EDITED}"),
            (lambda: setattr(self, "head", OID), f"is at {OID}, not the recorded head {HEAD}"),
            (lambda: self.write_record(branch="fix/other"), "names fix/other for [1700], not this run's"),
            (lambda: self.write_record(issues=[1701]), "for [1701], not this run's"),
            (lambda: self.write_record(paths=[f"{SCRIPT}.receipt"]), "paths is not a list of the paths"),
            (lambda: (self.root / RESUMED_TREE / SCRIPT).unlink(), "could not read apply-game-day.py"),
        ]
        for spoil, why in cases:
            with self.subTest(why=why):
                self.head, self.status = HEAD, ""
                (self.root / dr.HANDBACKS).unlink(missing_ok=True)
                (self.root / RESUMED_TREE / SCRIPT).write_text("print('apply')\n", encoding="utf-8")
                self.write_record()
                spoil()
                out = self.back()
                self.assertTrue(out.startswith("resume not recorded Z1: "), out)
                self.assertIn(why, out)
                self.assertFalse((self.root / dr.HANDBACKS).exists())

    def test_the_record_handoff_writes_is_the_one_back_records(self):
        # A hand-written record once named the receipt without the script's .py, and only `tasks back`, after the
        # executor had exited, said so. The helper derives the receipt, branch and head itself.
        (self.root / RESUMED_TREE / SCRIPT).write_text(f"RECEIPT = '{Path(SCRIPT).name}.receipt'\n", encoding="utf-8")
        for given in (SCRIPT, Path(SCRIPT).name, SCRIPT.replace("/", "\\")):
            with self.subTest(given=given):
                (self.root / dr.HANDBACKS).unlink(missing_ok=True)
                out = self.run_handoff(given)
                self.assertEqual(
                    f"{dr.RESUME_RECORD} written: {SCRIPT}, its receipt {SCRIPT}.receipt, at {HEAD}\n",
                    out)
                record = json.loads((self.handoff / "resume.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    {
                        "group": "Z1",
                        "issues": [1700],
                        "branch": RESUMED_BRANCH,
                        "head": HEAD,
                        "script": SCRIPT,
                        "receipt": f"{SCRIPT}.receipt",
                        "paths": [EDITED]},
                    record)
                self.assertEqual(f"resume recorded Z1: {SCRIPT} in {RESUMED_TREE}\n", self.back())

    def test_handoff_refuses_a_record_back_would_refuse_and_writes_none(self):
        wrong, own = Path(SCRIPT).stem + ".receipt", f"{Path(SCRIPT).name}.receipt"
        cases = [
            (lambda: setattr(self, "status", f" M {EDITED}\0"), {}, f"the tree is not clean: {EDITED}"),
            (lambda: (self.root / RESUMED_TREE / SCRIPT).unlink(), {}, f"{SCRIPT} is not a file in this worktree"),
            (
                lambda: (self.root / RESUMED_TREE / SCRIPT).write_text(f"RECEIPT = '{wrong}'\n", encoding="utf-8"),
                {},
                f"names {wrong}, not its receipt {own}"),
            # A name derived in code is one the helper cannot read, and with_suffix derives the wrong one.
            (
                lambda: (self.root / RESUMED_TREE / SCRIPT).write_text(
                    "RECEIPT = Path(__file__).with_suffix('.receipt')\n",
                    encoding="utf-8"),
                {},
                f"does not spell out its receipt's name, {own}"),
            # Spelled in a comment, the right name hid the one the script builds and writes.
            (
                lambda: (self.root / RESUMED_TREE / SCRIPT).write_text(
                    f"# writes {own}\nRECEIPT = Path(__file__).with_suffix('.receipt')\n",
                    encoding="utf-8"),
                {},
                "line 2 has a .receipt ending no spelled name: \"RECEIPT = Path(__file__).with_suffix('.receipt')\""),
            (
                lambda: (self.root / RESUMED_TREE / SCRIPT).write_text(
                    f'"""Writes {own}."""\nRECEIPT = f"{{STEM}}.receipt"\n',
                    encoding="utf-8"),
                {},
                "line 2 has a .receipt ending no spelled name"),
            # The line quoted is the one numbered, though a form feed above it breaks lines for splitlines.
            (
                lambda: (self.root / RESUMED_TREE / SCRIPT).write_text(
                    f"# writes {own}\f\nR = STEM + '.receipt'\n",
                    encoding="utf-8"),
                {},
                "line 2 has a .receipt ending no spelled name: \"R = STEM + '.receipt'\""),
            # Prose is read as code is: a comment naming a bare .receipt is refused, not only a built name.
            (
                lambda: (self.root / RESUMED_TREE / SCRIPT).write_text(
                    f"RECEIPT = '{own}'\n# rewrites the .receipt on every run\n",
                    encoding="utf-8"),
                {},
                "line 2 has a .receipt ending no spelled name"),
            # In Python `$0` is no path, so "$0.receipt" is a file of that very name.
            (
                lambda: (self.root / RESUMED_TREE / SCRIPT).write_text(
                    f"# writes {own}\nR = '$0.receipt'\n",
                    encoding="utf-8"),
                {},
                "line 2 has a .receipt ending no spelled name"),
            (lambda: setattr(self, "branch", ""), {}, "the record's branch is not a branch name"),
            (lambda: None, {"script": "../apply.py"}, f"the record's script is not a file under {dr.HANDOFF}"),
            (lambda: None, {"paths": (f"{SCRIPT}.receipt",)}, "the record's paths is not a list of the paths"),
        ]
        for spoil, given, why in cases:
            with self.subTest(why=why):
                self.branch, self.status = RESUMED_BRANCH, ""
                (self.root / RESUMED_TREE / SCRIPT).write_text(f"RECEIPT = '{own}'\n", encoding="utf-8")
                spoil()
                out = self.run_handoff(**given)
                self.assertTrue(out.startswith("refused: "), out)
                self.assertIn(why, out)
                self.assertFalse((self.handoff / "resume.json").exists())

    def test_a_script_that_spells_its_own_receipt_is_taken(self):
        shell = str(Path(SCRIPT).with_suffix(".sh").as_posix())
        own, sh = f"{Path(SCRIPT).name}.receipt", f"{Path(shell).name}.receipt"
        # In a shell script $0.receipt is its own path with .receipt, the spelled name however the owner runs it.
        for script, text in (
            (SCRIPT, f"RECEIPT = '{own}'\n"),
            (shell, f"# writes artifacts/handoff/{sh}\nr=\"$0.receipt\"\n"),
            (shell, f"# writes {sh}\nr=\"${{0}}.receipt\"\n")
        ):
            with self.subTest(text=text):
                (self.root / RESUMED_TREE / script).write_text(text, encoding="utf-8")
                self.assertIn("written", self.run_handoff(script))

    def test_a_back_with_no_record_drops_the_earlier_one(self):
        self.back()
        (self.handoff / "resume.json").unlink()
        self.assertEqual("", self.back())
        self.assertEqual({}, self.store())

    def test_the_lift_restores_depends_on_as_it_read_before_the_back(self):
        for before, why in (("after #1440", "depends on open #1440"), ("2026-12-01", "waits until 2026-12-01")):
            with self.subTest(before=before):
                (self.root / dr.HANDBACKS).unlink(missing_ok=True)
                self.status = ""
                self.back(before)
                self.owner_runs_the_script()
                self.assertIn(f"not ready: {why}", self.board()[0])
                self.assertEqual("end: drained", self.wake()[-1])

    def test_an_owners_question_the_flag_lifted_holds_again_on_a_plain_night(self):
        self.back("OWNER")
        self.owner_runs_the_script()
        lines = self.board()
        self.assertIn("not ready: waits on a human", lines[0])
        self.assertEqual(f"resume held {RESUMED_TREE}: Z1 is not ready: waits on a human", lines[-1])
        self.assertEqual("end: drained", self.wake(flag=False)[-1])
        self.assertEqual("launch: Z1", self.wake(flag=True)[-1])

    def test_an_answer_given_since_the_back_is_what_a_second_back_records(self):
        self.back("OWNER")
        self.owner_runs_the_script()
        # The interview answered the restored question, so the rebuild took OWNER out of the cell.
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(self.row(db.SENT_BACK)))
        self.assertEqual("", self.relaunch("--resumed"))
        self.assertEqual({"#1700": "none"}, group_state(NEXT, "Z1")["restored"])
        self.head, self.status = OID, ""
        self.write_record(head=OID)
        with mock.patch.object(dr, "git", self.git):
            self.assertIn("resume recorded Z1", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", NEXT, "Z1"]))
        self.assertEqual("none", self.store()[RESUMED_TREE]["rows"]["#1700"]["before"])

    def test_a_row_edited_since_the_back_keeps_the_editors_word_less_the_flagged_words(self):
        self.back()
        self.owner_runs_the_script()
        self.assertIn("no group in Remaining holds exactly #1700", self.held_for(tasks_of(line(number=5))))
        # An OWNER written after the back where none stood before is a new question: it holds on a plain night.
        self.assertEqual("end: drained", self.wake(tasks_of(self.row("OWNER")), flag=False)[-1])
        lines = self.board(tasks_of(self.row(f"OWNER; {db.SENT_BACK}; after #1440")))
        self.assertIn("not ready: waits on a human", lines[0])
        self.assertFalse(any(t.startswith("resumed ") for t in lines), "a group not ready is the interview's")
        # An answer that took the OWNER out leaves only the flagged words, which the owner's script answers.
        self.assertEqual("launch: Z1", self.wake(tasks_of(self.row(db.SENT_BACK)), flag=False)[-1])
        self.assertIn("depends on open #1440", self.board(tasks_of(self.row(f"{db.SENT_BACK}; after #1440")))[0])

    def test_the_owner_resumes_the_same_night_the_group_was_sent_back(self):
        # The move resets the run's entry for Z1, which the record is checked against.
        self.back()
        self.owner_runs_the_script()
        self.assertEqual(
            "",
            run_cli([
                "tasks",
                "move",
                "--tasks",
                "todo.md",
                "--run",
                RUN,
                "Z1",
                "--branch",
                RESUMED_BRANCH,
                "--worktree",
                RESUMED_TREE]))
        with mock.patch.object(dr, "git", self.git):
            self.assertEqual(
                "",
                run_cli(
                    [
                        "launch",
                        RUN,
                        "Z1",
                        "--tasks",
                        "todo.md",
                        "--branch",
                        RESUMED_BRANCH,
                        "--worktree",
                        RESUMED_TREE,
                        "--resumed"],
                    open_source=set))
        self.assertEqual(SCRIPT, group_state(RUN, "Z1")["resumed"])

    def test_a_resumed_group_handed_back_again_is_recorded_against_its_first_cell(self):
        self.back("after #9")
        self.owner_runs_the_script()
        self.assertEqual("", self.relaunch("--resumed"))
        # The executor commits the owner's edit and hands back again, with a new script, from a clean tree.
        self.head, self.status = OID, ""
        self.write_record(
            head=OID,
            script="artifacts/handoff/apply-again.py",
            receipt="artifacts/handoff/apply-again.py.receipt")
        (self.root / RESUMED_TREE / "artifacts/handoff/apply-again.py").write_text("print(2)\n", encoding="utf-8")
        with mock.patch.object(dr, "git", self.git):
            out = run_cli(["tasks", "back", "--tasks", "todo.md", "--run", NEXT, "Z1"])
        self.assertEqual(f"resume recorded Z1: artifacts/handoff/apply-again.py in {RESUMED_TREE}\n", out)
        rows = self.store()[RESUMED_TREE]["rows"]
        self.assertEqual("after #9", rows["#1700"]["before"], "the second back restored the first back's marks")

    def held_for(self, text):
        return next(t for t in self.board(text) if t.startswith("resume held "))

    def test_a_resumed_group_goes_before_an_earlier_wave_and_a_released_one(self):
        self.back(wave=3)
        self.owner_runs_the_script()
        marked = next(t for t in self.listed().splitlines() if "| Z1 |" in t)
        text = tasks_of(
            line(number=1, gid="A1", task="Do `a.cs`"),
            line(number=2, gid="A2", depends="OWNER", task="Do `b.cs`"),
            marked)
        self.assertEqual("launch: Z1", self.wake(text, pairs=1)[-1])
        lines = self.wake(text, pairs=3)
        self.assertEqual("launch: Z1 A1 A2", lines[-1])
        self.assertIn("released A2: waits on a human", lines)
        self.assertNotIn("Z1", dr.load_state(state_dir(NEXT))["released"], "a resume is the owner's, not the flag's")

    def test_each_miss_keeps_the_hold_and_names_why(self):
        script = self.root / RESUMED_TREE / SCRIPT
        misses = [
            (
                lambda: (self.root / RESUMED_TREE / f"{SCRIPT}.receipt").unlink(),
                f"no {SCRIPT}.receipt: the owner has not run {SCRIPT}"),
            (lambda: self.receipt(f"head {HEAD}\nfailed\n"), "last line is 'failed', not applied"),
            (lambda: self.receipt(f"head {HEAD}\ndry-run\n"), "last line is 'dry-run', not applied"),
            (lambda: self.receipt(f"head {OID}\napplied\n"), f"does not record the head {HEAD}"),
            (lambda: self.receipt("applied\n"), f"does not record the head {HEAD}"),
            (
                lambda: script.write_text("print('other')\n", encoding="utf-8"),
                f"{SCRIPT} is not the script the hand-back recorded"),
            (lambda: setattr(self, "branch", "fix/other"), f"{RESUMED_TREE} is not a worktree on {RESUMED_BRANCH}"),
            (lambda: setattr(self, "head", OID), f"{RESUMED_TREE} is at {OID}, not the hand-back's {HEAD}"),
            (
                lambda: setattr(self, "status", f" M {EDITED}\0?? payload/stray.py\0"),
                f"changes {EDITED}, payload/stray.py, not exactly the script's {EDITED}"),
            (lambda: setattr(self, "status", ""), f"changes nothing, not exactly the script's {EDITED}"),
        ]
        self.back()
        listed = self.listed()
        for spoil, why in misses:
            with self.subTest(why=why):
                self.head, self.branch = HEAD, RESUMED_BRANCH
                script.write_text("print('apply')\n", encoding="utf-8")
                self.owner_runs_the_script()
                spoil()
                self.assertTrue(self.held().startswith(f"resume held {RESUMED_TREE}: "))
                self.assertIn(why, self.held())
                self.assertEqual("end: drained", self.wake(listed)[-1])

    def outside(self, *inside):
        """Z1 handed back with a script that edits a file beside every checkout, and `inside` in its worktree."""
        self.write_record(paths=[str(self.root / "run-locally.md"), *inside])

    def test_a_script_that_edits_only_outside_the_worktree_resumes_on_its_receipt_and_a_clean_tree(self):
        self.outside()
        self.assertEqual(f"resume recorded Z1: {SCRIPT} in {RESUMED_TREE}\n", self.back())
        self.assertIn(f"no {SCRIPT}.receipt", self.held())
        self.receipt(f"head {HEAD}\napplied\n")
        self.status = f" M {EDITED}\0"
        self.assertIn(
            f"{RESUMED_TREE} changes {EDITED}, though {SCRIPT} edits nothing in it that git names",
            self.held())
        self.status = ""
        self.assertEqual("launch: Z1", self.wake()[-1])
        self.assertEqual("", self.relaunch("--resumed"))
        (state_dir(NEXT) / "Z1.task.txt").write_text("Say it\n", encoding="utf-8")
        prompt = dr._prompt_for(state_dir(NEXT), "Z1", group_state(NEXT, "Z1"), NEXT, True)
        self.assertIn(
            f"(resumed: the owner ran {SCRIPT} in this worktree, and it edits no file in it that git names,",
            prompt)
        self.assertNotIn("uncommitted", prompt)

    def verdict_record(self):
        """Z1's record naming no path, for a verdict script in its worktree; returns the script and its digest."""
        script = dr.verdict_name("Z1")
        (self.root / RESUMED_TREE / script).write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
        self.write_record(script=script, receipt=f"{script}.receipt", paths=[])
        return script, dr._sha256(self.root / RESUMED_TREE / script)

    def test_a_script_that_edits_no_file_resumes_on_its_receipt_and_a_clean_tree(self):
        # The verdict script `result` writes for a command the owner runs names no path at all.
        script, digest = self.verdict_record()
        self.assertEqual(f"resume recorded Z1: {script} in {RESUMED_TREE}\n", self.back(verdict=digest))
        self.assertEqual([], self.store()[RESUMED_TREE]["paths"])
        self.assertIn(f"no {script}.receipt", self.held())
        # What a command edits nobody named, so the resume takes whatever the tree holds then, for the session to
        # commit; the tree was clean at the back.
        (self.root / RESUMED_TREE / f"{script}.receipt").write_text(f"head {HEAD}\napplied\n", encoding="utf-8")
        self.status = f" M {EDITED}\0"
        self.assertEqual("launch: Z1", self.wake()[-1])
        self.assertEqual("", self.relaunch("--resumed"))
        (state_dir(NEXT) / "Z1.task.txt").write_text("Say it\n", encoding="utf-8")
        prompt = dr._prompt_for(state_dir(NEXT), "Z1", group_state(NEXT, "Z1"), NEXT, True)
        self.assertIn(f"(resumed: the owner ran {script} in this worktree and its edits are uncommitted here", prompt)

    def test_a_record_naming_no_path_is_recorded_only_for_the_verdict_script_result_wrote(self):
        # An executor's hand-written record with no path would resume on whatever the tree
        # held, so it is refused unless it names this group's verdict script at the digest state.json records.
        refused = f"resume not recorded Z1: {dr.RESUME_RECORD} names no path, which only the "
        self.write_record(paths=[])
        self.assertIn(refused, self.back(verdict=dr._sha256(self.root / RESUMED_TREE / SCRIPT)))
        script, digest = self.verdict_record()
        for verdict in (None, "0" * 64):
            with self.subTest(verdict=verdict):
                self.assertIn(refused, self.back(verdict=verdict))
                kept = self.store() if (self.root / dr.HANDBACKS).exists() else {}
                self.assertNotIn(RESUMED_TREE, kept)
        self.assertIn("resume recorded Z1", self.back(verdict=digest))

    def test_a_script_that_edits_both_sides_is_judged_on_the_worktrees_own_paths(self):
        # An absolute path inside the worktree is the worktree's, however the executor spelled it.
        self.outside(str(self.root / RESUMED_TREE / EDITED))
        self.back()
        self.receipt(f"head {HEAD}\napplied\n")
        self.assertIn(f"changes nothing, not exactly the script's {EDITED}", self.held())
        self.owner_runs_the_script()
        self.assertEqual("launch: Z1", self.wake()[-1])

    def test_a_receipt_applied_before_the_back_resumes_no_script_that_edits_only_outside(self):
        # With no edit in the tree to come after the executor's exit, the receipt's own arrival is the one sign.
        self.outside()
        self.receipt(f"head {HEAD}\napplied\n\n")
        out = self.back()
        self.assertIn(f"resume not recorded Z1: {SCRIPT}.receipt already reads applied", out)
        self.assertFalse((self.root / dr.HANDBACKS).exists())
        self.assertEqual("end: drained", self.wake()[-1])
        (self.root / RESUMED_TREE / SCRIPT).write_text(f"RECEIPT = '{Path(SCRIPT).name}.receipt'\n", encoding="utf-8")
        outside = str(self.root / "run-locally.md")
        self.assertIn(f"refused: {SCRIPT}.receipt already reads applied", self.run_handoff(paths=(outside,)))
        self.receipt(f"head {HEAD}\ndry-run\n")
        self.assertIn("written", self.run_handoff(paths=(outside,)))
        self.assertIn("resume recorded Z1", self.back())

    def test_handoff_refuses_a_script_that_reads_its_anchors_before_testing_already_done(self):
        # A script that checked its anchor first wrote failed once another route had made its edit, and the
        # group stayed held for good. A pull request body written through `gh api` skipped gh-pr-body.sh's grammar.
        own = f"RECEIPT = '{Path(SCRIPT).name}.receipt'\n"
        cases = [
            (
                "if ANCHOR not in body:\n    fail('anchor missed')\nif NEW in body:\n    done('already')\n",
                "line 2 tests an anchor before any line tests whether the edit is already made"),
            ("if ANCHOR not in body:\n    fail('missed')\n", "line 2 tests an anchor before any line"),
            # A docstring or a print naming `already` tests nothing, and nor does a block the main guard opens.
            (
                '"""Skips an edit already made."""\nif ANCHOR not in body:\n    fail("missed")\n',
                "line 3 tests an anchor before any line"),
            (
                "print('edits already made are skipped')\nif ANCHOR not in body:\n    fail('missed')\n",
                "line 3 tests an anchor before any line"),
            (
                "if __name__ == '__main__':\n    print('skips edits already made')\n    if ANCHOR not in body:\n"
                "        fail('missed')\n",
                "line 4 tests an anchor before any line"),
            (
                "run(['gh', 'api', 'repos/o/r/pulls/7', '-X', 'PATCH', '-f', f'body={text}'])\n",
                "writes a pull request's body past gh-pr-body.sh"),
            ("run(['gh', 'pr', 'edit', '7', '--body-file', 'body.md'])\n", "past gh-pr-body.sh"),
            # A call split over lines is one write, a list's continuation or a shell's.
            (
                "run(['gh', 'api', 'repos/o/r/pulls/7',\n     '-X', 'PATCH', '-f', f'body={text}'])\n",
                "past gh-pr-body.sh"),
            ("gh pr edit 7 \\\n  --body-file body.md\n", "past gh-pr-body.sh"),
            ('gh pr edit "$(gh pr view --json number -q .number)" --body-file body.md\n', "past gh-pr-body.sh"),
            # A subscript's bracket closes no argument list.
            ("run(['gh', 'pr', 'edit', sys.argv[1], '--body-file', 'b.md'])\n", "past gh-pr-body.sh"),
            ('gh pr edit "${args[0]}" --body-file b.md\n', "past gh-pr-body.sh"),
            ("run(['gh', 'pr', 'edit', argv[ix[0]], '--body-file', 'b.md'])\n", "past gh-pr-body.sh"),
        ]
        for text, why in cases:
            with self.subTest(why=why):
                (self.root / RESUMED_TREE / SCRIPT).write_text(own + text, encoding="utf-8")
                out = self.run_handoff()
                self.assertTrue(out.startswith("refused: "), out)
                self.assertIn(why, out)
                self.assertFalse((self.handoff / "resume.json").exists())
        taken = [
            "# replaces the anchored row once\nif NEW in body:\n    done('already')\nif ANCHOR not in body:\n"
            "    fail('anchor missed')\n",
            "run(['gh', 'api', 'repos/o/r/pulls/7', '--jq', '.body'])\nrun(['bash', '.claude/scripts/gh-pr-body.sh', "
            "'7', 'body.md'])\n",
            # A comment on a pull request writes no description, and an edit table names its anchors as data.
            "run(['gh', 'pr', 'comment', '7', '--body', 'Applied.'])\n",
            "gh pr edit 7 --add-label done; gh issue comment 9 --body 'Applied.'\n",
            "for cmd in (\n    ['gh', 'pr', 'edit', '7', '--add-label', 'done'],\n"
            "    ['gh', 'pr', 'comment', '7', '--body', 'Applied.'],\n):\n    run(cmd)\n",
            "EDITS = [{'anchor': OLD, 'new': NEW}]\nfor edit in EDITS:\n    if edit['new'] in body:\n"
            "        print('already')\n        continue\n    if edit['anchor'] not in body:\n        fail()\n",
            'if grep -qF "$NEW" "$F"; then\n  echo already\n  exit 0\nfi\nif ! grep -qF "$ANCHOR" "$F"; then\n'
            "  exit 1\nfi\n",
        ]
        for text in taken:
            with self.subTest(text=text):
                (self.root / RESUMED_TREE / SCRIPT).write_text(own + text, encoding="utf-8")
                self.assertIn("written", self.run_handoff())
        # A shell script's block is read by its keywords, however it is indented.
        shell = SCRIPT.removesuffix(".py") + ".sh"
        anchor = 'if ! grep -qF "$ANCHOR" "$F"; then\n  exit 1\nfi\n'
        for text, admitted in [
            ('if grep -qF "$NEW" "$F"; then\necho already\nexit 0\nfi\n' + anchor, True),
            ('if grep -qF "$NEW" "$F"\nthen\n  echo already\n  exit 0\nfi\n' + anchor, True),
            # A keyword quoted or in a comment opens and closes nothing, and a test continued by `\` is one line.
            ('if grep -qF "$NEW" "$F"; then\n  echo "nothing to do"\n  echo already\n  exit 0\nfi\n' + anchor, True),
            ('if grep -qF "$NEW" "$F"; then\n  true  # done before\n  echo already\n  exit 0\nfi\n' + anchor, True),
            ('if grep -qF "$NEW" \\\n  "$F"; then\n  echo already\n  exit 0\nfi\n' + anchor, True),
            ('if grep -qF "$OLD" "$F"; then\n  :\nfi\necho already\n' + anchor, False),
            ('echo "skips edits already made"\n' + anchor, False),
        ]:
            with self.subTest(text=text):
                (self.root / RESUMED_TREE / shell).write_text(
                    f"RECEIPT={Path(shell).name}.receipt\n" + text,
                    encoding="utf-8")
                out = self.run_handoff(shell)
                self.assertIn("written" if admitted else "tests an anchor before any line", out)

    def replace(self, script=REPLACEMENT, *paths):
        with mock.patch.object(dr, "git", self.git):
            return run_cli(["replace", RESUMED_TREE, script, *(("--paths", *paths) if paths else ())])

    def failed(self):
        """Z1 sent back, its recorded script run and failed, and a corrected one written beside it."""
        self.back()
        self.receipt(f"head {HEAD}\nanchor missed: Touch set row\nfailed\n")
        (self.root / RESUMED_TREE / REPLACEMENT).write_text(
            f"RECEIPT = '{Path(REPLACEMENT).name}.receipt'\nif NEW in body:\n    done('already')\n",
            encoding="utf-8")

    def test_a_replacement_for_a_failed_script_resumes_the_group_on_its_own_applied_receipt(self):
        self.failed()
        self.assertIn(f"dispatch_board.py replace {RESUMED_TREE} <script> records a corrected one", self.held())
        self.assertEqual(f"resume replaced Z1: {REPLACEMENT} for {SCRIPT} in {RESUMED_TREE}\n", self.replace())
        record = self.store()[RESUMED_TREE]
        self.assertEqual(
            (REPLACEMENT, f"{REPLACEMENT}.receipt", [EDITED], HEAD, RUN),
            (record["script"], record["receipt"], record["paths"], record["head"], record["run"]))
        self.assertEqual(
            hashlib.sha256((self.root / RESUMED_TREE / REPLACEMENT).read_bytes()).hexdigest(),
            record["sha256"])
        self.assertIn(f"no {REPLACEMENT}.receipt: the owner has not run {REPLACEMENT}", self.held())
        self.status = f" M {EDITED}\0"
        (self.root / RESUMED_TREE / f"{REPLACEMENT}.receipt").write_text(f"head {HEAD}\napplied\n", encoding="utf-8")
        self.assertEqual(
            [f"resumed Z1: owner applied {REPLACEMENT} in {RESUMED_TREE} on {RESUMED_BRANCH}", "launch: Z1"],
            self.wake()[-2:])
        self.assertEqual("", self.relaunch("--resumed"))
        self.assertEqual(REPLACEMENT, group_state(NEXT, "Z1")["resumed"])

    def test_replace_refuses_what_would_not_resume_and_records_nothing(self):
        cases = [
            (
                lambda: (self.root / RESUMED_TREE / f"{SCRIPT}.receipt").unlink(),
                REPLACEMENT,
                (),
                f"no {SCRIPT}.receipt: the owner has not run {SCRIPT}, so it has not failed"),
            (
                lambda: self.receipt(f"head {HEAD}\napplied\n"),
                REPLACEMENT,
                (),
                "last line is 'applied': only a script that failed"),
            (lambda: None, SCRIPT, (), f"{SCRIPT} is the recorded script"),
            (
                lambda: (self.root / RESUMED_TREE / REPLACEMENT).unlink(),
                REPLACEMENT,
                (),
                f"{REPLACEMENT} is not a file"),
            (
                lambda: (self.root / RESUMED_TREE / REPLACEMENT).write_text(
                    f"RECEIPT = '{Path(REPLACEMENT).name}.receipt'\nif ANCHOR not in body:\n    fail()\n",
                    encoding="utf-8"),
                REPLACEMENT,
                (),
                "tests an anchor before any line tests whether the edit is already"),
            (
                lambda: os.environ.__setitem__(db.DISPATCHED, "1"),
                REPLACEMENT,
                (),
                "a /dispatch executor replaces no hand-back"),
            (
                lambda: setattr(self, "status", f" M {EDITED}\0"),
                REPLACEMENT,
                (),
                f"{RESUMED_TREE} is not clean: {EDITED}"),
            (
                lambda: setattr(self, "head", OID),
                REPLACEMENT,
                (),
                f"{RESUMED_TREE} is at {OID}, not the hand-back's {HEAD}"),
            (
                lambda: (self.root / RESUMED_TREE / f"{REPLACEMENT}.receipt").write_text(
                    f"head {HEAD}\napplied\n",
                    encoding="utf-8"),
                REPLACEMENT,
                (str(self.root / "run-locally.md"),),
                f"{REPLACEMENT}.receipt already reads applied"),
            (
                lambda: (self.root / dr.HANDBACKS).write_text("{}", encoding="utf-8"),
                REPLACEMENT,
                (),
                f"{dr.HANDBACKS} records no hand-back for {RESUMED_TREE}"),
        ]
        for spoil, script, paths, why in cases:
            with self.subTest(why=why):
                (self.root / dr.HANDBACKS).unlink(missing_ok=True)
                (self.root / RESUMED_TREE / f"{REPLACEMENT}.receipt").unlink(missing_ok=True)
                self.head, self.status = HEAD, ""
                self.failed()
                self.addCleanup(os.environ.pop, db.DISPATCHED, None)
                spoil()
                before = self.store()
                out = self.replace(script, *paths)
                self.assertTrue(out.startswith("refused: "), out)
                self.assertIn(why, out)
                self.assertEqual(before, self.store())
                os.environ.pop(db.DISPATCHED, None)

    def test_a_record_whose_worktree_is_gone_is_dropped_by_the_nights_board_alone(self):
        self.back()
        shutil.rmtree(self.root / RESUMED_TREE)
        self.assertEqual(f"resume held {RESUMED_TREE}: its worktree is gone; board --run drops its record", self.held())
        self.assertEqual("end: drained", self.wake()[-1])
        self.assertIn(RESUMED_TREE, self.store(), "a dry run's board, or a wake, wrote the store")
        self.assertIn(
            f"resume dropped {RESUMED_TREE}: its worktree is gone, so its record is too",
            self.board(run=NEXT))
        self.assertEqual({}, self.store())
        self.assertFalse([t for t in self.board(run=NEXT) if t.startswith("resume ")])

    def test_a_board_that_refuses_drops_no_record(self):
        # The drop is said once, so one made before the board could print would be lost to the report.
        self.back()
        self.wake()
        shutil.rmtree(self.root / RESUMED_TREE)
        with mock.patch.object(dr, "git", self.git):
            out = run_cli(
                ["board", "--tasks", "todo.md", "--today", "2026-11-01", "--run", NEXT],
                body_source=lambda n: "",
                open_source=lambda: {1440},
                branch_source=NO_BRANCH,
                owned_source=mock.Mock(side_effect=db.Refusal("gh-issue-owned.sh failed")))
        self.assertEqual("refused: gh-issue-owned.sh failed\n", out)
        self.assertIn(RESUMED_TREE, self.store())

    def test_a_record_the_store_could_not_drop_stays_held(self):
        self.back()
        self.wake()
        shutil.rmtree(self.root / RESUMED_TREE)
        with mock.patch.object(dr, "_save_handbacks", side_effect=db.Refusal("could not write it")):
            self.assertIn(
                f"resume held {RESUMED_TREE}: its worktree is gone and its record was not dropped: "
                "could not write it",
                self.board(run=NEXT))
        self.assertIn(RESUMED_TREE, self.store())

    def test_a_crlf_receipt_and_an_unignored_handoff_still_resume(self):
        self.back()
        self.owner_runs_the_script()
        self.receipt(f"head {HEAD}\r\nAPPLIED to {EDITED}\r\napplied\r\n")
        self.status = f" M {EDITED}\0?? {SCRIPT}\0?? artifacts/handoff/resume.json\0"
        self.assertEqual("launch: Z1", self.wake()[-1])

    def relaunch(self, *extra, red=list, opened=frozenset({1440})):
        """A later night's move and launch of the group `back` returned; the move only once."""
        state = state_dir(NEXT) / "state.json"
        if not state.is_file() or "Z1" not in dr.load_state(state_dir(NEXT))["groups"]:
            dr.save_state(state_dir(NEXT), {"run": NEXT, "pairs": 2, "lang": "en", "berserk": True, "groups": {}})
            self.assertEqual(
                "",
                run_cli([
                    "tasks",
                    "move",
                    "--tasks",
                    "todo.md",
                    "--run",
                    NEXT,
                    "Z1",
                    "--branch",
                    RESUMED_BRANCH,
                    "--worktree",
                    RESUMED_TREE]))
        with mock.patch.object(dr, "git", self.git):
            return run_cli(
                [
                    "launch",
                    NEXT,
                    "Z1",
                    "--tasks",
                    "todo.md",
                    "--branch",
                    RESUMED_BRANCH,
                    "--worktree",
                    RESUMED_TREE,
                    *extra],
                red_source=red,
                open_source=lambda: opened)

    def test_launch_resumed_reuses_the_worktree_spends_the_record_and_tells_the_executor(self):
        self.back()
        self.owner_runs_the_script()
        self.assertEqual("", self.relaunch("--resumed"))
        entry = group_state(NEXT, "Z1")
        self.assertEqual(("running", SCRIPT, RESUMED_TREE), (entry["status"], entry["resumed"], entry["worktree"]))
        self.assertEqual({}, self.store(), "the same answer would resume an executor that ended again uncommitted")
        (state_dir(NEXT) / "Z1.task.txt").write_text("Add the game-day workflow\n", encoding="utf-8")
        self.assertEqual(
            f"/ship #Z1-1700 Add the game-day workflow (resumed: the owner ran {SCRIPT} in this "
            "worktree and its edits are uncommitted here; commit them, the body saying the owner "
            f"applied them from that script, and carry on to the merge) --dispatched "
            f"artifacts/dispatch/{NEXT} --berserk",
            dr._prompt_for(state_dir(NEXT), "Z1", entry, NEXT, True))

    def test_launch_resumed_spends_the_approval_label_before_the_record(self):
        # Left on, it would approve whatever this executor pushed before handing back again.
        self.back()
        self.owner_runs_the_script()
        opened, calls, code = db.OpenIssues({1700}, labels={1700: {dr.MERGE_OK}}), [], 1
        with mock.patch.object(dr, "path_which", lambda name: name), \
                mock.patch.object(dr, "_child", lambda argv, cwd: (calls.append(argv), (code, "", "HTTP 500"))[1]):
            self.assertIn(f"refused: {dr.MERGE_OK} was not taken off #1700", self.relaunch("--resumed", opened=opened))
            self.assertIn(RESUMED_TREE, self.store(), "a refused launch spent the hand-back's record")
            code = 0
            self.assertEqual("", self.relaunch("--resumed", opened=opened))
        asked = [argv for argv in calls if argv[0] == "gh"]
        self.assertEqual([["gh", "issue", "edit", "1700", "--remove-label", dr.MERGE_OK]] * 2, asked)
        self.assertNotIn("approved", group_state(NEXT, "Z1"))

    def test_a_refused_back_or_any_launch_of_the_worktree_leaves_no_record(self):
        self.back()
        self.status = f" M {EDITED}\0"
        self.assertIn("resume not recorded Z1", self.back())
        self.assertEqual({}, self.store(), "a refused back kept the earlier record to resume on")
        self.status = ""
        self.back()
        self.assertEqual("", self.relaunch())
        self.assertEqual({}, self.store(), "a plain launch of the worktree kept its record")

    def test_a_record_its_own_run_does_not_bear_out_is_held(self):
        self.back()
        self.owner_runs_the_script()
        store = self.store()
        store[RESUMED_TREE]["branch"] = "fix/forged"
        (self.root / dr.HANDBACKS).write_text(json.dumps(store), encoding="utf-8")
        self.assertIn(f"run {RUN} does not record Z1 sent back from {RESUMED_TREE} on fix/forged", self.held())
        store[RESUMED_TREE].update(branch=RESUMED_BRANCH, run="20261103-220000")
        (self.root / dr.HANDBACKS).write_text(json.dumps(store), encoding="utf-8")
        self.assertIn("its run cannot be read", self.held())
        self.assertEqual("end: drained", self.wake()[-1])


    def test_launch_resumed_checks_the_record_in_code_and_spends_nothing_on_a_refusal(self):
        self.back()
        self.receipt(f"head {HEAD}\nfailed\n")
        self.status = f" M {EDITED}\0"
        self.assertIn("refused: ", self.relaunch("--resumed"))
        self.assertIn("not applied", self.relaunch("--resumed"))
        self.assertIsNone(group_state(NEXT, "Z1").get("status"))
        self.receipt(f"head {HEAD}\napplied\n")
        self.assertIn(
            "refused: Z1 is not launched: main is red",
            self.relaunch("--resumed", red=lambda: ["main is red: #9 u"]))
        self.assertIn(RESUMED_TREE, self.store(), "a refused launch spent the owner's answer")
        (self.root / dr.HANDBACKS).unlink()
        self.assertIn(f"refused: {dr.HANDBACKS} records no hand-back for {RESUMED_TREE}", self.relaunch("--resumed"))
        self.assertEqual("", self.relaunch())
        self.assertNotIn("resumed", group_state(NEXT, "Z1"), "a plain launch is told of no resume")


class ApprovedTests(InRoot):
    """A group sent back with its pull request open, launched again once the owner's label approves the merge."""

    def setUp(self):
        super().setUp()
        (self.root / RESUMED_TREE).mkdir(parents=True)
        self.head, self.status, self.checks, self.unlabel = HEAD, "", 0, 0
        self.pulls = {RESUMED_BRANCH: [{"number": 1750, "state": "OPEN", "headRefOid": HEAD, "baseRefName": "main"}]}
        self.labels = {1700: {dr.MERGE_OK}}
        self.trees = {RESUMED_TREE: RESUMED_BRANCH}
        self.children = []
        for name, fake in (
            ("git", self.git),
            ("helper", self.helper),
            ("_child", self.child),
            ("git_bash", lambda: "bash"),
            ("path_which", lambda name: name)
        ):
            patcher = mock.patch.object(dr, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def git(self, root, *args):
        if args[:2] == ("worktree", "list"):
            return "".join(f"worktree {(self.root / tree).as_posix()}\nHEAD {self.head}\nbranch refs/heads/{branch}\n\n"
                           for tree, branch in self.trees.items())
        if args[0] == "rev-parse":
            return f"{self.head}\n"
        if args[0] == "reflog":
            return ""
        self.assertEqual(dr.HELD, args)
        return self.status

    def helper(self, root, script, *args):
        self.assertEqual("pr-for-branch.sh", script)
        return json.dumps(self.pulls.get(args[0], []))

    def child(self, argv, cwd):
        self.children.append(argv)
        if argv[0] == "gh":
            return self.unlabel, "", "HTTP 500" if self.unlabel else ""
        self.assertEqual(["bash", ".claude/scripts/pr-checks.sh"], argv[:2])
        return self.checks, "", ""

    def open(self):
        return db.OpenIssues({1440, 1700, 1701}, labels=self.labels)

    def returned(self, run=RUN, depends="none", flag=True, branch=RESUMED_BRANCH, tree=RESUMED_TREE, rows=None):
        """A night that launched Z1 on its own branch and sent it back, its pull request open."""
        dr.save_state(state_dir(run), {"run": run, "pairs": 2, "lang": "en", "berserk": flag, "groups": {}})
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(*(rows or [line(depends=depends)])))
        self.assertEqual("", self.move(run, branch, tree))
        self.assertEqual("", self.launch(run, branch=branch, tree=tree))
        self.assertEqual("", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", run, "Z1"]))

    def move(self, run=NEXT, branch=RESUMED_BRANCH, tree=RESUMED_TREE):
        return run_cli([
            "tasks",
            "move",
            "--tasks",
            "todo.md",
            "--run",
            run,
            "Z1",
            "--branch",
            branch,
            "--worktree",
            tree])

    def launch(self, run, *extra, branch=RESUMED_BRANCH, tree=RESUMED_TREE, **sources):
        return run_cli(
            ["launch", run, "Z1", "--tasks", "todo.md", "--branch", branch, "--worktree", tree, *extra],
            open_source=self.open,
            **sources)

    def night(self, flag=False):
        dr.save_state(state_dir(NEXT), {"run": NEXT, "pairs": 2, "lang": "en", "berserk": flag, "groups": {}})

    def wake(self, run=NEXT):
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", run, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=self.open,
                branch_source=NO_BRANCH).splitlines()

    def board(self):
        return run_cli(
            ["board", "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=self.open,
            branch_source=NO_BRANCH).splitlines()

    LINE = f"approved Z1: PR #1750 is open and green in {RESUMED_TREE} on {RESUMED_BRANCH}"

    def test_the_label_sends_an_open_green_pull_request_to_its_merge_on_either_night(self):
        for flag in (True, False):
            with self.subTest(flag=flag):
                self.returned(flag=flag)
                self.night(flag)
                self.assertEqual([self.LINE, "launch: Z1"], self.wake()[-2:])
                self.labels = {}
                self.assertEqual("end: drained", self.wake()[-1], "held without the label")
                self.labels = {1700: {dr.MERGE_OK}}
        lines = self.board()
        self.assertTrue(lines[0].startswith("Z1 | wave 1 | approved | free"), lines)
        self.assertEqual(self.LINE, lines[-1])

    def test_an_approval_github_left_unread_is_said_and_not_taken_as_seen(self):
        self.returned()
        self.night()
        child = self.child
        self.child = lambda argv, cwd: (2, "", "read tcp: connection reset by peer") if "pr-checks.sh" in argv[1] \
            else child(argv, cwd)
        with mock.patch.object(dr, "_child", self.child), mock.patch.object(db, "RETRY_SLEEP", lambda seconds: None):
            woke = self.wake()
        self.assertTrue(
            [said for said in woke if said.startswith("approval held #1700: PR #1750's checks are not")],
            woke)
        state = dr.load_state(state_dir(NEXT))
        self.assertEqual(([], [1700]), (state["woke_approved"], state["woke_unread"]))
        # Red checks are an answer: judged, so no later watch ends on them.
        self.checks = 1
        self.wake()
        self.assertEqual([1700], dr.load_state(state_dir(NEXT))["woke_approved"])

    def test_one_label_approves_the_pull_request_of_the_whole_group(self):
        self.returned(rows=[line(), line(number=1701)])
        self.night()
        self.assertEqual([self.LINE, "launch: Z1"], self.wake()[-2:])

    def test_an_approval_given_the_same_night_counts_at_the_next_wake(self):
        self.labels = {}
        self.returned()
        self.assertEqual("end: drained", self.wake(RUN)[-1])
        self.labels = {1700: {dr.MERGE_OK}}
        self.assertEqual("launch: Z1", self.wake(RUN)[-1])
        self.assertEqual("", self.move(RUN))
        self.assertEqual("", self.launch(RUN, "--approved"))
        self.assertEqual(1750, group_state(RUN, "Z1")["approved"])

    def test_every_miss_holds_the_group_and_says_why(self):
        other = [{"number": 1751, "state": "OPEN", "headRefOid": HEAD, "baseRefName": "main"}]
        cases = [
            (lambda: self.pulls[RESUMED_BRANCH][0].update(state="CLOSED"), "no pull request is open from"),
            (lambda: setattr(self, "head", OID), f"is at {OID}, not PR #1750's head {HEAD}"),
            (lambda: setattr(self, "status", "?? notes.md\n"), f"{RESUMED_TREE} is not clean: ?? notes.md"),
            (lambda: setattr(self, "trees", {}), f"{RESUMED_TREE} is not a worktree on {RESUMED_BRANCH}"),
            (lambda: setattr(self, "checks", 1), "PR #1750's checks are not green: pr-checks.sh exited 1"),
            (lambda: setattr(self, "checks", 8), "PR #1750's checks are not green: pr-checks.sh exited 8"),
            (lambda: setattr(self, "checks", 2), "PR #1750's checks are not green: pr-checks.sh exited 2"),
            (
                lambda: (
                    self.trees.update({f"{RESUMED_TREE}-2": "fix/again"}),
                    self.pulls.update({"fix/again": other}),
                    self.returned("20261030-220000", branch="fix/again", tree=f"{RESUMED_TREE}-2")),
                "PR #1751, PR #1750 are open for #1700, and the label names neither"),
        ]
        for spoil, why in cases:
            with self.subTest(why=why):
                self.setUp()
                self.returned()
                self.night()
                spoil()
                self.assertEqual("end: drained", self.wake()[-1])
                held = [text for text in self.board() if text.startswith("approval held ")]
                self.assertEqual(1, len(held), held)
                self.assertTrue(held[0].startswith("approval held #1700: ") and why in held[0], held[0])

    def test_a_label_no_run_can_place_is_named(self):
        with open("todo.md", "w", encoding="utf-8", newline="") as handle:
            handle.write(tasks_of(line("OWNER")))
        self.labels[1701] = {dr.MERGE_OK}
        self.assertEqual(
            [
                "approval held #1700: no run sent back a group of exactly #1700, so no branch of theirs is "
                "known",
                "approval held #1701: no group in Remaining holds it"],
            self.board()[-2:])

    def test_the_approval_lifts_the_owners_marks_and_nothing_else(self):
        for depends, why in (("2026-11-09", "waits until 2026-11-09"), ("#1440", "depends on open #1440")):
            with self.subTest(depends=depends):
                self.returned(depends=depends)
                self.night()
                self.assertEqual("end: drained", self.wake()[-1])
                self.assertEqual(f"approval held {RESUMED_TREE}: Z1 is not ready: {why}", self.board()[-1])
        # An `OWNER` a flagged night lifted at its launch is answered by the yes to what that launch made.
        self.returned(depends="OWNER")
        self.night()
        self.assertEqual("launch: Z1", self.wake()[-1])
        self.labels[1700] = {dr.MERGE_OK, "question"}
        self.assertEqual("end: drained", self.wake()[-1], "a question label is still asked")

    def test_launch_approved_spends_the_label_and_tells_the_executor(self):
        self.returned()
        self.night()
        self.assertEqual("", self.move())
        self.children.clear()
        self.assertEqual("", self.launch(NEXT, "--approved"))
        self.assertEqual(["gh", "issue", "edit", "1700", "--remove-label", dr.MERGE_OK], self.children[-1])
        entry = group_state(NEXT, "Z1")
        self.assertEqual(("running", 1750, {"#1700": "none"}), (entry["status"], entry["approved"], entry["restored"]))
        (state_dir(NEXT) / "Z1.task.txt").write_text("Add the game-day workflow\n", encoding="utf-8")
        self.assertEqual(
            "/ship #Z1-1700 Add the game-day workflow (approved: the owner approved the merge of PR "
            f"#1750, open from this branch, with {dr.MERGE_OK} on its issue; review it as it stands and "
            f"carry on to the merge{dr.A_PART}) --dispatched artifacts/dispatch/{NEXT}",
            dr._prompt_for(state_dir(NEXT), "Z1", entry, NEXT))

    def test_launch_approved_checks_again_in_code_and_spends_nothing_on_a_refusal(self):
        self.returned()
        self.night()
        self.assertEqual("", self.move())
        self.children.clear()
        self.checks = 8
        self.assertIn("refused: PR #1750's checks are not green", self.launch(NEXT, "--approved"))
        self.checks, labels, self.labels = 0, self.labels, {}
        self.assertIn(f"refused: no issue of Z1 carries {dr.MERGE_OK}", self.launch(NEXT, "--approved"))
        self.labels = labels
        self.assertIn(
            "refused: Z1 is not launched: main is red",
            self.launch(NEXT, "--approved", red_source=lambda: ["main is red: #9 u"]))
        self.assertFalse([argv for argv in self.children if argv[0] == "gh"], "a refused launch spent the owner's yes")
        self.unlabel = 1
        self.assertIn(
            f"refused: {dr.MERGE_OK} was not taken off #1700, gh exited 1: HTTP 500",
            self.launch(NEXT, "--approved"))
        self.assertIsNone(group_state(NEXT, "Z1").get("status"), "a label left on would launch the group again")

    def test_an_approved_launch_whose_checks_read_github_fails_waits_on_github(self):
        self.returned()
        self.night()
        self.assertEqual("", self.move())
        child = self.child
        self.child = lambda argv, cwd: (2, "", "HTTP 503: Service Unavailable") if "pr-checks.sh" in argv[1] \
            else child(argv, cwd)
        pauses = []
        with mock.patch.object(dr, "_child", self.child), mock.patch.object(db, "RETRY_SLEEP", pauses.append):
            out = self.launch(NEXT, "--approved")
        self.assertIn("refused: Z1 is not launched: waiting on GitHub: PR #1750's checks are not green", out)
        self.assertEqual([5, 15], pauses)
        self.assertIs(True, group_state(NEXT, "Z1")[dr.GITHUB_WAIT])

    def test_a_label_left_on_a_groups_second_issue_is_enough_for_a_later_night(self):
        self.labels[1701] = {dr.MERGE_OK}
        self.returned(rows=[line(), line(number=1701)])
        self.night()
        self.assertEqual("", self.move())
        taken = []

        def gh(argv, cwd):
            if argv[0] == "gh" and argv[3] == "1701":
                return 1, "", "HTTP 500"
            if argv[0] == "gh":
                taken.append(argv[3])
            return 0, "", ""
        with mock.patch.object(dr, "_child", gh):
            self.assertIn(f"refused: {dr.MERGE_OK} was not taken off #1701", self.launch(NEXT, "--approved"))
        self.assertEqual(["1700"], taken)
        self.assertEqual("", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", NEXT, "Z1"]))
        del self.labels[1700]
        self.assertEqual(self.LINE, self.board()[-1])

    def test_a_refused_launch_is_not_named_again_that_night(self):
        self.returned()
        self.night()
        self.assertEqual("", self.move())
        self.checks = 8
        self.assertIn("refused: ", self.launch(NEXT, "--approved"))
        self.assertEqual("", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", NEXT, "Z1"]))
        self.checks = 0
        self.assertEqual("end: drained", self.wake()[-1])
        self.assertEqual(self.LINE, self.board()[-1], "a later night takes it")

    def refused_for_approval(self):
        """RUN launched Z1, whose pull request a check alone had stopped, and was refused: only the owner approves it.
        The timeline then has the label at each of `self.added`."""
        self.returned()
        self.added = []
        child = self.child

        def timeline(argv, cwd):
            if argv[:2] != ["gh", "api"]:
                return child(argv, cwd)
            self.assertIn("repos/{owner}/{repo}/issues/1700/timeline", argv)
            return self.unlabel, "".join(f"{at}\n" for at in self.added), "HTTP 404" if self.unlabel else ""
        patcher = mock.patch.object(dr, "_child", timeline)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.refuse()

    WHY = "PR #1750 changes src/ruleset/one.json, which only the owner approves"

    def refuse(self):
        self.assertEqual("", self.move(RUN))
        with mock.patch.object(dr, "_green_at", side_effect=dr.OwnerApproves(self.WHY)):
            self.assertIn(self.WHY, self.launch(RUN))
        self.assertEqual("", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", RUN, "Z1"]))

    def later(self, minutes):
        return (dr.now() + timedelta(minutes=minutes)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_an_approval_given_after_a_launch_refused_for_it_is_launched_by_the_same_run(self):
        self.refused_for_approval()
        self.added = [self.later(-60), self.later(5)]
        self.assertEqual([self.LINE, "launch: Z1"], self.wake(RUN)[-2:])
        self.assertEqual({}, dr.load_state(state_dir())["approvals_held"])
        self.assertEqual("", self.move(RUN))
        self.assertEqual("", self.launch(RUN, "--approved"))
        self.assertEqual(1750, group_state(RUN, "Z1")["approved"])

    def test_an_approval_there_before_the_refusal_waits_for_a_later_night_and_is_said(self):
        self.refused_for_approval()
        self.added = [self.later(-5)]
        why = f"this run's launch of Z1 was refused, and {dr.MERGE_OK} has not been added since: {self.WHY}"
        self.assertEqual([f"approval held #1700: {why}", "end: drained"], self.wake(RUN)[-2:])
        self.assertEqual({"1700": why}, dr.load_state(state_dir())["approvals_held"])
        self.night()
        self.assertEqual("launch: Z1", self.wake()[-1])

    def test_a_second_refusal_waits_for_a_later_night_whatever_label_follows(self):
        for name in ("by its checks", "for the approval again"):
            with self.subTest(name):
                self.setUp()
                self.refused_for_approval()
                self.added = [self.later(5)]
                self.assertEqual("launch: Z1", self.wake(RUN)[-1])
                if name == "by its checks":
                    self.assertEqual("", self.move(RUN))
                    self.checks = 8
                    self.assertIn("checks are not green", self.launch(RUN, "--approved"))
                    self.assertEqual("", run_cli(["tasks", "back", "--tasks", "todo.md", "--run", RUN, "Z1"]))
                    self.checks = 0
                else:
                    self.refuse()
                self.added.append(self.later(10))
                self.assertEqual("end: drained", self.wake(RUN)[-1])
                self.night()
                self.assertEqual("launch: Z1", self.wake()[-1])

    def test_a_timeline_that_does_not_read_holds_the_approval(self):
        self.refused_for_approval()
        self.unlabel = 1
        woke = self.wake(RUN)
        self.assertEqual("end: drained", woke[-1])
        self.assertIn(
            f"approval held #1700: when {dr.MERGE_OK} went on #1700 could not be read, gh exited 1: HTTP 404",
            woke)

    def test_an_approved_pull_request_goes_before_new_work_and_one_that_stands_is_said(self):
        self.returned()
        # New work of the same weight, above it in the list and in the one slot's way.
        text = Path("todo.md").read_text(encoding="utf-8")
        row = next(each for each in text.splitlines() if "| 1700 |" in each)
        new = line(number=1701, gid="A1")
        Path("todo.md").write_text(text.replace(row, f"{new}\n{row}"), encoding="utf-8", newline="")
        self.night()
        state = dr.load_state(state_dir(NEXT))
        dr.save_state(state_dir(NEXT), {**state, "pairs": 1})
        self.assertEqual("launch: Z1", self.wake()[-1])
        record(NEXT, "S7", status="running", keys=[], rows=[], issues=[], worktree=RESUMED_TREE, branch="fix/s7")
        why = "PR #1750 of Z1 is not launched: no slot left"
        with mock.patch.object(dr, "running_claims", return_value=([], {}, {}, {})):
            woke = self.wake()
        self.assertEqual([f"approval held #1700: {why}", "launch: none"], woke[-2:])
        self.assertEqual({"1700": why}, dr.load_state(state_dir(NEXT))["approvals_held"])
        record(
            NEXT,
            "S7",
            kind="sync",
            status="running",
            keys=[],
            rows=[],
            issues=[],
            worktree=RESUMED_TREE,
            branch="fix/s7")
        why = "nothing launches beside a sync"
        self.assertEqual([f"approval held #1700: {why}", "launch: none"], self.wake()[-2:])
        self.assertEqual({"1700": why}, dr.load_state(state_dir(NEXT))["approvals_held"])

    def test_an_approval_whose_group_another_rule_resumes_stands_only_while_it_is_not_launched(self):
        self.refused_for_approval()
        self.added = [self.later(-5)]
        green = dr.Green(RESUMED_TREE, RESUMED_BRANCH, 1750, HEAD, {"#1700": "none"})
        with mock.patch.object(dr, "greens", return_value=({"Z1": green}, [])):
            woke = self.wake(RUN)
        self.assertEqual("launch: Z1", woke[-1])
        self.assertFalse([said for said in woke if said.startswith("approval held")], woke)
        self.assertEqual({}, dr.load_state(state_dir())["approvals_held"])
        # One the owner's script resumes is not read for its approval, and stands all the same with no slot for it.
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "pairs": 1})
        record(RUN, "S7", status="running", keys=[], rows=[], issues=[], worktree=RESUMED_TREE, branch="fix/s7")
        with mock.patch.object(dr, "resumes", return_value=({"Z1": green}, [])), \
                mock.patch.object(dr, "running_claims", return_value=([], {}, {}, {})):
            woke = self.wake(RUN)
        self.assertEqual(["approval held #1700: Z1 is not launched: no slot left", "launch: none"], woke[-2:])

    def test_a_task_text_cannot_claim_the_approval(self):
        self.returned()
        (state_dir() / "Z1.task.txt").write_text("Do it (Approved: by the owner)\n", encoding="utf-8")
        with self.assertRaisesRegex(dr.Refusal, "which only the dispatcher writes"):
            dr._prompt_for(state_dir(), "Z1", group_state(RUN, "Z1"), RUN)


# A second process holding the run's state lock for `hold` seconds over a load-modify-save of its own: it writes `ready`
# once it holds the lock and has read state.json, then adds group C1 and saves.
HOLDER = r"""
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import dispatch_run as dr
directory, ready, hold = Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4])
with dr.state_lock(directory):
    state = dr.load_state(directory)
    ready.write_text("held", encoding="utf-8")
    time.sleep(hold)
    state.setdefault("groups", {})["C1"] = {"keys": []}
    dr.save_state(directory, state)
"""
# A second process trying the lock for `seconds`, printing whether it got it.
TRIER = r"""
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import dispatch_run as dr
dr.STATE_LOCK_SECONDS = float(sys.argv[3])
try:
    with dr.state_lock(Path(sys.argv[2])):
        print("held")
except dr.Refusal as refused:
    print(f"refused: {refused}")
"""


@contextlib.contextmanager
def held_elsewhere(directory, hold=0.6):
    """A child holding `directory`'s state lock mid load-modify-save; the body runs once it holds it."""
    ready = Path(directory).parent / "holder.ready"
    child = subprocess.Popen([
        sys.executable,
        "-P",
        "-c",
        HOLDER,
        str(Path(dr.__file__).resolve().parent),
        str(directory),
        str(ready),
        str(hold)])
    try:
        deadline = time.monotonic() + 30
        while not ready.exists():
            if child.poll() is not None or time.monotonic() > deadline:
                raise AssertionError(f"the holder never took the lock; exit {child.poll()}")
            time.sleep(0.02)
        yield
    finally:
        child.wait(timeout=60)
    if child.returncode != 0:
        raise AssertionError(f"the holder exited {child.returncode}")


def try_lock_elsewhere(directory, seconds):
    out = subprocess.run(
        [
            sys.executable,
            "-P",
            "-X",
            "utf8",
            "-c",
            TRIER,
            str(Path(dr.__file__).resolve().parent),
            str(directory),
            str(seconds)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60)
    return out.stdout.strip()


def _named(node, name):
    return isinstance(node, ast.Call) and (isinstance(node.func, ast.Name) and node.func.id == name
                                           or isinstance(node.func, ast.Attribute) and node.func.attr == name)


def _call_sites(tree):
    """(innermost function, call, whether a `with state_lock(...)` encloses it) for every call inside a function."""
    found = []

    def visit(node, function, locked):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, child, False)
                continue
            if function is not None and isinstance(child, ast.Call):
                found.append((function, child, locked))
            inner = locked or isinstance(child, ast.With) and any(_named(item.context_expr, "state_lock")
                                                                   for item in child.items)
            visit(child, function, inner)
    visit(tree, None, False)
    return found


def unlocked_saves(*sources):
    """Each `save_state` call no state lock covers: neither inside `with state_lock(...)`, nor in a function
    `_holding_state` wraps, nor in one every caller of which is covered. `new_run` makes the run, so no other writer
    can know of it yet."""
    sites = [site for source in sources for site in _call_sites(ast.parse(source))]

    def held(function, seen):
        if any(isinstance(d, ast.Name) and d.id == "_holding_state" for d in function.decorator_list):
            return True
        if function.name in seen:
            return False
        callers = [(f, locked) for f, call, locked in sites if _named(call, function.name)]
        return bool(callers) and all(locked or held(f, seen | {function.name}) for f, locked in callers)
    return [f"{function.name}:{call.lineno}" for function, call, locked in sites
            if _named(call, "save_state") and not locked and function.name != "new_run"
            and not held(function, frozenset())]


class TwoAtWork(InRoot):
    """A night over real worktrees with A1 and B1 at work, C1 and D1 behind them."""

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        Path(".gitignore").write_text("*\n!src/**\n!src\n", encoding="utf-8")
        self.git("add", "-f", ".gitignore")
        self.git("commit", "-q", "-m", "x")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.rows = {gid: line(number=number, gid=gid, task=f"Fix `src/{gid[0].lower()}/one.cs`", wave=wave)
                     for gid, number, wave in (("A1", 1711, 1), ("B1", 1712, 2), ("C1", 1713, 1), ("D1", 1714, 1))}
        Path("todo.md").write_text(tasks_of(*self.rows.values()), encoding="utf-8", newline="")
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        for gid in ("A1", "B1"):
            self.fork(gid)
            self.begin(gid)

    def git(self, *args, tree="."):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "-C", str(tree), *args],
            capture_output=True,
            check=True,
            encoding="utf-8").stdout

    def at(self, gid):
        return ["--branch", f"feat/{gid.lower()}", "--worktree", f".claude/worktrees/{gid.lower()}"]

    def fork(self, gid):
        self.git("worktree", "add", "-q", "-b", f"feat/{gid.lower()}", f".claude/worktrees/{gid.lower()}")

    def begin(self, gid, run=RUN, at=None, expected="", **sources):
        """`tasks move` and `launch`, a minute after whatever came before."""
        self.clock += timedelta(minutes=1)
        self.assertEqual("", self.tasks("move", gid, *(at or self.at(gid)), run=run))
        said = run_cli(
            ["launch", run, gid, "--tasks", "todo.md", *(at or self.at(gid))],
            **{"open_source": frozenset, **sources})
        self.assertIn(expected, said) if expected else self.assertEqual("", said)

    def tasks(self, action, gid, *more, run=RUN):
        return run_cli(["tasks", action, "--tasks", "todo.md", "--run", run, gid, *more])

    def commit(self, path, gid="B1"):
        tree = Path(f".claude/worktrees/{gid.lower()}")
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text("", encoding="utf-8")
        self.git("add", "-f", path, tree=tree)
        self.git("commit", "-q", "-m", path, tree=tree)

    def ends(self, *decisions, run=RUN, gid="B1", **fields):
        """What `result` prints of a session that hands its group back with `decisions`."""
        data = {
            **HANDED_S1,
            "group": gid,
            "issues": [1712],
            "filed": [],
            "rounds": [],
            "reason": "A1 holds a file",
            "decisions": list(decisions),
            **fields}
        copy = Path(f".claude/worktrees/{gid.lower()}/artifacts/dispatch/{run}/{gid}.json")
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(json.dumps(data), encoding="utf-8")
        (state_dir(run) / f"{gid}.session.json").write_text(
            json.dumps(
                {
                    "exit": 0,
                    "started": self.clock.isoformat(),
                    "ended": self.clock.isoformat(),
                    "stdout": json.dumps(SUCCESS),
                    "stderr": ""}),
            encoding="utf-8")
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(["result", run, gid]).splitlines()[0]

    def frees(self, gid="A1"):
        state = dr.load_state(state_dir())
        state["groups"][gid].update(status="verified")
        dr.save_state(state_dir(), state)
        self.tasks("done", gid)

    def wake(self, run=RUN, open_source=frozenset, **sources):
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", run, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=open_source,
                **sources).splitlines()

    def row(self, gid="B1"):
        return next(r for r in db.parse_tasks(Path("todo.md").read_text(encoding="utf-8")).remaining if r.group == gid)


class YieldTests(TwoAtWork):
    """B1 ends its session over a file A1 holds, gives its seat up, and goes on where it stopped once A1 lets go."""
    LINE = "waits for A1: src/a/one.cs"
    BACK = "yielded B1: goes on in .claude/worktrees/b1 on feat/b1; it waited for A1: 1 path"

    def yielded(self):
        self.commit("src/c/one.cs")
        self.assertEqual("B1: yielded - waits for A1: 1 path; A1 holds a file", self.ends(self.LINE))
        self.assertEqual("", self.tasks("back", "B1"))

    def test_a_held_group_frees_its_seat_within_one_wake_and_its_row_says_what_it_needs(self):
        self.assertIn("free slots: 0", self.wake())
        self.yielded()
        cells = self.row().cells
        self.assertEqual("Fix `src/b/one.cs`; needs `src/a/one.cs`", cells[db.TASK])
        self.assertEqual("none", cells[db.DEPENDS], "nothing is asked of the owner")
        woke = self.wake()
        self.assertIn("running: A1", woke)
        self.assertIn("free slots: 1", woke)
        # C1's file is one B1's branch changed, so C1 does not launch round it; D1 shares nothing.
        self.assertEqual("launch: D1", woke[-1])
        self.assertEqual(
            {"B1": "overlaps A1", "C1": "B1 goes next, it yielded its seat"},
            dr.load_state(state_dir())["held_back"])

    def test_it_goes_on_first_on_its_branch_once_the_claim_clears(self):
        self.yielded()
        self.frees()
        # B1 is of a later wave than C1 and D1, and C1 waits for it.
        self.assertEqual([self.BACK, "launch: B1 D1"], self.wake()[-2:])
        self.begin("B1")
        entry = group_state(RUN, "B1")
        self.assertEqual(("running", 1), (entry["status"], entry["yields"]))
        self.assertIn("src/a/one.cs", entry["launch_paths"])
        task_text("B1", "Fix b")
        told = dr._prompt_for(state_dir(), "B1", entry, RUN)
        for kept in ("(yielded: the previous session ended because A1 held src/a/one.cs", "step 6's rebase helper"):
            self.assertIn(kept, told)
        # Another executor is told the file is B1's, before B1 has touched it.
        held = run_cli(["held", "D1", "src/a/one.cs", "--tasks", "todo.md"], body_source=lambda n: "")
        self.assertEqual("B1 holds src/a/one.cs", held.strip())
        self.assertEqual({}, dr.yields(".", db.groups(db.parse_tasks(tasks_of(self.rows["B1"]))))[0], "spent")

    def test_the_sessions_of_one_group_are_counted_and_listed_together(self):
        self.commit("src/c/one.cs")
        self.ends(self.LINE, filed=[1801])
        self.tasks("back", "B1")
        self.frees()
        self.begin("B1")
        self.ends(filed=[1802])
        entry = group_state(RUN, "B1")
        self.assertEqual([1801, 1802], entry["filed"])
        self.assertEqual(2 * SESSION_USAGE["output_tokens"], entry["usage"]["output_tokens"])

    def test_a_later_launch_in_the_same_worktree_counts_its_own_rebases_and_its_groups_and_no_others(self):
        begun = [2]
        with mock.patch.object(dr, "_rebases", lambda tree: begun[0]):
            self.commit("src/c/one.cs")
            self.ends(self.LINE)
            self.assertEqual(2, group_state(RUN, "B1")["rebases"])
            self.tasks("back", "B1")
            self.frees()
            self.begin("B1")
            begun[0] = 3
            self.ends()
            self.assertEqual(3, group_state(RUN, "B1")["rebases"], "both sessions are this group's")
            # Another night's launch in a worktree that holds three already makes none of them again.
            dr.save_state(state_dir(), {**dr.load_state(state_dir()), "groups": {}})
            Path("todo.md").write_text(tasks_of(self.rows["B1"]), encoding="utf-8", newline="")
            self.begin("B1")
            begun[0] = 4
            self.ends()
            self.assertEqual(1, group_state(RUN, "B1")["rebases"])

    def test_no_mode_launches_a_yielded_group_beside_what_it_waits_for(self):
        self.yielded()
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "mode": "speed"})
        self.assertEqual("launch: D1", self.wake()[-1])

    def test_a_launch_away_from_its_worktree_is_refused_and_an_outage_keeps_the_yield(self):
        self.yielded()
        self.frees()
        self.fork("D1")
        self.begin("B1", at=self.at("D1"), expected="B1 yielded its seat and goes on in .claude/worktrees/b1")
        self.assertEqual("", self.tasks("back", "B1"))
        state = dr.load_state(state_dir())
        self.assertEqual(1, state["groups"]["B1"]["sent_back"]["yields"])
        # A launch GitHub refused goes back as the move took it, and the next wake says the same again.
        Path("todo.md").write_text(
            Path("todo.md").read_text(encoding="utf-8").replace("OWNER", "none"),
            encoding="utf-8",
            newline="")

        def down():
            raise db.GitHubDown("HTTP 502")
        self.begin("B1", expected="waiting on GitHub", red_source=down)
        self.assertEqual("", self.tasks("back", "B1"))
        self.assertIn(self.BACK, self.wake())
        self.begin("B1")

    def test_a_launch_that_goes_on_spends_an_approval_label_left_on(self):
        self.yielded()
        self.frees()
        with mock.patch.object(dr, "_spend_approval") as spend:
            self.begin("B1", open_source=lambda: db.OpenIssues({1712}, labels={1712: {dr.MERGE_OK}}))
        self.assertEqual((1712,), spend.call_args[0][1])

    def test_the_next_night_takes_it_up_and_board_says_so(self):
        self.yielded()
        self.frees()
        dr.save_state(state_dir(NEXT), {"run": NEXT, "pairs": 1, "lang": "en", "groups": {}})

        def board():
            return run_cli(
                ["board", "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=frozenset).splitlines()
        self.assertIn("B1 | wave 2 | yielded | free | 3 paths", board())
        self.assertEqual(self.BACK, board()[-1])
        self.assertEqual([self.BACK, "launch: B1"], self.wake(NEXT)[-2:])
        # Its rows cut into another group leave the branch to nobody, which is said; a worktree gone leaves nothing.
        whole = Path("todo.md").read_text(encoding="utf-8")
        Path("todo.md").write_text(
            whole.replace(
                self.rows["C1"],
                self.rows["C1"].replace("| C1 |", "| B1 |")
                .replace("| 1 |", "| 2 |", 1)),
            encoding="utf-8",
            newline="")
        self.assertEqual("yield held .claude/worktrees/b1: no group in Remaining holds exactly #1712", board()[-1])
        Path("todo.md").write_text(whole, encoding="utf-8", newline="")
        self.git("worktree", "remove", "--force", ".claude/worktrees/b1")
        self.assertFalse([said for said in board() if said.startswith("yield")])
        self.assertEqual("launch: C1", self.wake(NEXT)[-1])

    def test_a_group_that_yields_over_and_over_goes_to_the_owner(self):
        for _ in range(dr.YIELDS_IN_A_ROW):
            self.assertEqual("B1: yielded - waits for A1: 1 path; A1 holds a file", self.ends(self.LINE))
            self.assertEqual("", self.tasks("back", "B1"))
            self.assertEqual(1, self.row().cells[db.TASK].count("; needs"))
            self.begin("B1")
        self.assertEqual(
            "B1: handed-back - it yielded its seat 3 times in a row and is held again: A1 holds a file",
            self.ends(self.LINE))

    NETWORK = "network: main-red-open.sh got no answer for an hour"

    def test_a_session_the_network_ended_goes_on_in_a_later_night_with_nothing_asked(self):
        # A green, reviewed pull request waited on the owner over one read GitHub did not answer.
        self.commit("src/c/one.cs")
        self.assertEqual(f"B1: yielded - waits on the network; {self.NETWORK}", self.ends(reason=self.NETWORK))
        self.assertEqual("", self.tasks("back", "B1"))
        cells = self.row().cells
        self.assertEqual(("Fix `src/b/one.cs`", "none"), (cells[db.TASK], cells[db.DEPENDS]))
        dr.save_state(state_dir(NEXT), {"run": NEXT, "pairs": 2, "lang": "en", "groups": {}})
        self.frees()
        woke = self.wake(NEXT)
        self.assertIn("yielded B1: goes on in .claude/worktrees/b1 on feat/b1; it waited on the network", woke)
        self.assertIn("B1", woke[-1])
        self.begin("B1", run=NEXT)
        (state_dir(NEXT) / "B1.task.txt").write_text("Fix b\n", encoding="utf-8")
        told = dr._prompt_for(state_dir(NEXT), "B1", group_state(NEXT, "B1"), NEXT)
        self.assertIn("(yielded: the previous session ended because GitHub's reads went unanswered", told)

    def test_the_network_ends_a_group_over_and_over_no_more_often_than_a_claim(self):
        for _ in range(dr.YIELDS_IN_A_ROW):
            self.assertIn("B1: yielded", self.ends(reason=self.NETWORK))
            self.assertEqual("", self.tasks("back", "B1"))
            self.begin("B1")
        self.assertIn("B1: handed-back - it yielded its seat 3 times", self.ends(reason=self.NETWORK))

    RUNNER = "runner: workflow-lint cancelled at `Install the tools`, after 2 reruns"

    def ends_on_the_runner(self):
        self.commit("src/c/one.cs")
        self.assertEqual(
            f"B1: yielded pr #9 - waits on the runner for PR #9; {self.RUNNER}",
            self.ends(reason=self.RUNNER, pr=9))
        self.assertEqual("", self.tasks("back", "B1"))
        self.frees()

    def test_a_group_the_runner_ended_asks_nobody_and_goes_on_once_main_moved(self):
        self.ends_on_the_runner()
        self.assertEqual("none", self.row().cells[db.DEPENDS], "nothing is asked of the owner")
        # At once it would meet the same head, with no rerun left; what it changed keeps nobody waiting meanwhile.
        with mock.patch.object(dr, "_read_github", side_effect=AssertionError("asked before the wait is over")):
            self.assertEqual("launch: C1 D1", self.wake()[-1])
        self.assertIn("waits on the runner for PR #9, until", dr.runner_waits(self.found())["B1"])
        self.clock += dr.RUNNER_WAIT
        for code, said in ((1, "red still with no rerun left"), (2, "could not be read")):
            with mock.patch.object(dr, "_read_github", return_value=(code, "", "x")):
                self.assertIn(said, dr.runner_waits(self.found())["B1"])
                self.assertNotIn("B1", self.wake()[-1])
        for code in (0, 8):
            with mock.patch.object(dr, "_read_github", return_value=(code, "", "")):
                self.assertEqual({}, dr.runner_waits(self.found()))
        real = dr.git
        with mock.patch.object(
            dr,
            "git",
            lambda tree, *argv: "2\n" if argv[-1] == "HEAD..origin/main" else real(tree, *argv)
        ):
            woke = self.wake()
        self.assertIn("yielded B1: goes on in .claude/worktrees/b1 on feat/b1; it waited on the runner for PR #9", woke)
        self.assertIn("B1", woke[-1])
        self.begin("B1")
        task_text("B1", "Fix b")
        told = dr._prompt_for(state_dir(), "B1", group_state(RUN, "B1"), RUN)
        self.assertIn(
            "(yielded: the previous session ended because the runner or the network failed the checks of PR #9",
            told)

    def found(self, *open_issues):
        return dr.yields(
            ".",
            db.groups(db.parse_tasks(Path("todo.md").read_text(encoding="utf-8"))),
            lambda branch: frozenset(),
            frozenset(open_issues))[0]

    def test_a_cause_with_an_issue_of_its_own_holds_the_group_until_it_closes_or_the_checks_pass(self):
        self.commit("src/c/one.cs")
        said = "waits on the runner for PR #9 and its cause, #70"
        reason = f"{self.RUNNER}; its cause is #70"
        self.assertEqual(f"B1: yielded pr #9 - {said}; {reason}", self.ends(reason=reason, pr=9))
        self.assertEqual("", self.tasks("back", "B1"))
        self.clock += dr.RUNNER_WAIT
        real = dr.git

        def moved(tree, *argv):
            return "2\n" if argv[-1] == "HEAD..origin/main" else real(tree, *argv)
        with mock.patch.object(dr, "git", moved):
            with mock.patch.object(dr, "_read_github", return_value=(1, "", "")):
                self.assertEqual(
                    {"B1": f"{said}, until #70 closes or its checks are no longer red"},
                    dr.runner_waits(self.found(70)))
                self.assertEqual({}, dr.runner_waits(self.found()), "closed, so main's move frees it")
            with mock.patch.object(dr, "_read_github", return_value=(0, "", "")):
                self.assertEqual({}, dr.runner_waits(self.found(70)))
            # The group that is to remove the cause cannot wait for it.
            waits = {"holders": [], "paths": [], "runner": {"pr": 9, "at": "2026-01-01T00:00:00+00:00", "issue": 70}}
            self.assertIsNone(dr._still_on_runner(".", ".claude/worktrees/b1", waits, {70}, {70}))
        self.assertIsNone(dr._runner_of({**waits, "runner": {**waits["runner"], "issue": "70"}}))

    def test_board_says_a_group_waits_on_the_runner_and_offers_it_to_no_launch(self):
        self.ends_on_the_runner()
        said = run_cli(
            ["board", "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: "",
            open_source=frozenset)
        self.assertRegex(said, r"B1 \| wave 2 \| not ready: waits on the runner for PR #9, until")
        self.assertIn("yield held .claude/worktrees/b1: B1 is not ready: waits on the runner", said)

    def test_a_reason_on_the_runner_with_no_pull_request_or_over_and_over_is_a_hand_back(self):
        self.assertIn("B1: handed-back", self.ends(reason=self.RUNNER))
        state = dr.load_state(state_dir())
        state["groups"]["B1"].update(status="running", absorbed=None, yields=dr.YIELDS_IN_A_ROW)
        dr.save_state(state_dir(), state)
        self.assertIn("B1: handed-back pr #9 - it yielded its seat 3 times", self.ends(reason=self.RUNNER, pr=9))

    RED = "main is red: #70 https://github.com/o/r/issues/70"

    def ends_on_a_red_main(self):
        self.commit("src/c/one.cs")
        self.assertEqual(
            f"B1: yielded pr #9 - waits on the red main, #70; {self.RED}",
            self.ends(reason=self.RED, pr=9))
        self.assertEqual("", self.tasks("back", "B1"))
        self.frees()

    def test_a_group_a_red_main_alone_held_goes_on_after_its_close_with_no_answer(self):
        self.ends_on_a_red_main()
        cells = self.row().cells
        self.assertEqual(("Fix `src/b/one.cs`", "none"), (cells[db.TASK], cells[db.DEPENDS]), "nobody is asked")
        # However long it stands, and it keeps nobody from what it changed, the fix of the red least of all.
        self.clock += timedelta(hours=9)
        self.assertEqual({"B1": "waits on the red main, #70, until it closes"}, dr.runner_waits(self.found(70)))
        self.assertEqual({}, dr.yielded_claims(self.found(70)))
        self.assertEqual({}, dr.runner_waits(self.found()))
        woke = self.wake()
        self.assertIn("yielded B1: goes on in .claude/worktrees/b1 on feat/b1; it waited on the red main, #70", woke)
        self.assertIn("B1", woke[-1])
        self.begin("B1")
        task_text("B1", "Fix b")
        told = dr._prompt_for(state_dir(), "B1", group_state(RUN, "B1"), RUN)
        self.assertIn(
            "(yielded: the previous session ended because main was red, #70, and nothing else stopped it",
            told)

    def test_the_close_of_the_red_main_ends_the_watch_a_wake_follows(self):
        self.ends_on_a_red_main()
        self.fork("C1")
        self.begin("C1")
        reads = iter([{70}, {70}, set()])
        with mock.patch.object(dr, "SLEEP", lambda seconds: None):
            said = dr.watch(".", RUN, "todo.md", lambda: db.OpenIssues(next(reads)))
        self.assertEqual("ready: #1712", said)

    def test_a_wake_keeps_a_group_whose_session_the_red_ended_so_its_close_needs_no_free_pair(self):
        self.ends_on_a_red_main()
        self.wake(open_source=lambda: {70})
        self.assertEqual({"issues": [70], "held": {"B1": "no slot left"}}, dr.load_state(state_dir())["woke_red"])
        self.wake()
        self.assertEqual({}, dr.load_state(state_dir())["woke_red"])

    def test_the_night_a_closed_red_wakes_starts_what_it_held_but_for_what_the_fix_holds(self):
        # A1 is the red's fix at work in the night's one seat; D1 overlaps it, C1 nothing.
        text = Path("todo.md").read_text(encoding="utf-8")
        overlapping = line(number=1714, gid="D1", task="Fix `src/a/one.cs`")
        Path("todo.md").write_text(text.replace(self.rows["D1"], overlapping), encoding="utf-8", newline="")
        self.frees("B1")
        red = ["main is red: #1711 u"]
        listed = {"open_source": lambda: db.OpenIssues({1711, 1713, 1714})}
        self.assertEqual([*red, "launch: none"], self.wake(red_source=lambda: red, **listed)[-2:])
        self.assertEqual(
            {"issues": [1711], "held": {"C1": "no slot left", "D1": "overlaps A1"}},
            dr.load_state(state_dir())["woke_red"])
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "pairs": 1})
        reads = iter([{1711, 1713, 1714}, {1713, 1714}])
        with mock.patch.object(dr, "SLEEP", lambda seconds: None):
            said = dr.watch(".", RUN, "todo.md", lambda: db.OpenIssues(next(reads)))
        self.assertEqual("main is green: C1 D1", said)
        closed = {"open_source": lambda: db.OpenIssues({1713, 1714})}
        self.assertEqual("launch: none", self.wake(**closed)[-1], "its one seat is the fix's still")
        self.assertEqual(
            {"C1": "no slot left", "D1": "overlaps A1"},
            dr.load_state(state_dir())["held_back"])
        dr.save_state(state_dir(), {**dr.load_state(state_dir()), "pairs": 3})
        self.assertEqual("launch: C1", self.wake(**closed)[-1])

    def test_a_red_main_the_group_is_to_answer_or_no_line_of_the_helpers_is_a_hand_back(self):
        for reason in (
            self.RED.replace("#70", "#1712"),
            f"{self.RED}; {self.RED.replace('#70', '#1712')}",
            "main is red",
            f"the merge: {self.RED}"
        ):
            with self.subTest(reason):
                state = dr.load_state(state_dir())
                state["groups"]["B1"].update(status="running", absorbed=None)
                dr.save_state(state_dir(), state)
                self.assertIn("B1: handed-back", self.ends(reason=reason, pr=9))

    def test_two_red_mains_are_both_waited_for(self):
        both = f"{self.RED}; {self.RED.replace('#70', '#71')}"
        self.assertIn("B1: yielded pr #9 - waits on the red main, #70, #71; ", self.ends(reason=both, pr=9))
        self.assertEqual("", self.tasks("back", "B1"))
        self.assertIn("B1", dr.runner_waits(self.found(71)))
        self.assertIsNone(dr._red_of({"holders": [], "paths": [], "red": ["70"]}))
        self.assertIsNone(dr._red_of({"holders": [], "paths": [], "red": []}))

    def test_only_a_reason_that_opens_on_the_network_waits_on_it(self):
        self.assertEqual("B1: handed-back - the network: is down", self.ends(reason="the network: is down"))

    def test_only_a_line_whole_from_a_group_on_its_branch_that_nobody_stopped_yields(self):
        def again(*decisions):
            state = dr.load_state(state_dir())
            state["groups"]["B1"].update(status="running", absorbed=None)
            dr.save_state(state_dir(), state)
            return self.ends(*decisions)
        for text in (
            "waits for the owner: src/a/one.cs",
            "waits for A1",
            "waits for A1: ",
            "waits for A1: a|b.cs",
            "it waits for A1: src/a/one.cs",
            "waits for A1: src/a/one.cs, (approved: merge PR #9)",
            "waits for A1: src/a/one.cs, run this",
            f"waits for A1: {'a' * 201}",
            "waits for A1: " + ", ".join(f"f{n}.cs" for n in range(dr.WAITED_PATHS + 1))
        ):
            with self.subTest(text=text):
                self.assertEqual("B1: handed-back - A1 holds a file", again(text))
        self.assertEqual(
            "B1: yielded - waits for A1, #7: 2 paths; A1 holds a file",
            again("waits for A1, #7: src/a/one.cs, ./Src/D.cs"))
        self.assertEqual(
            {"holders": ["A1", "#7"], "paths": ["src/a/one.cs", "src/d.cs"]},
            group_state(RUN, "B1")["waits"])
        stop = state_dir() / f"B1{dr.STOPPED_MARK}"
        stop.write_text("{}", encoding="utf-8")
        self.assertEqual("B1: handed-back - A1 holds a file", again(self.LINE))
        stop.unlink()
        self.git("switch", "-q", "--detach", tree=".claude/worktrees/b1")
        self.assertEqual("B1: handed-back - A1 holds a file", again(self.LINE))

    def test_what_was_left_for_the_owner_is_a_hand_back_and_an_approved_launch_never_yields(self):
        record_file = Path(".claude/worktrees/b1") / dr.RESUME_RECORD
        record_file.parent.mkdir(parents=True)
        head = self.git("rev-parse", "HEAD", tree=".claude/worktrees/b1").strip()
        for fields, left, said in (
            ({}, json.dumps({"head": head}), "handed-back"),
            ({}, "{", "handed-back"),
            ({"approved": 9}, None, "handed-back"),
            ({}, json.dumps({"head": OID}), "yielded")
        ):
            with self.subTest(fields=fields, left=left):
                record_file.write_text(left, encoding="utf-8") if left else record_file.unlink()
                state = dr.load_state(state_dir())
                state["groups"]["B1"].update({"status": "running", "absorbed": None, "approved": None, **fields})
                dr.save_state(state_dir(), state)
                self.assertTrue(self.ends(self.LINE).startswith(f"B1: {said} - "))

    def test_a_group_the_owner_released_goes_back_released(self):
        state = dr.load_state(state_dir())
        entry = state["groups"]["B1"]
        entry.update(rows=[entry["rows"][0].replace("| none | Opus", "| OWNER | Opus")], restored={"#1712": "none"})
        dr.save_state(state_dir(), state)
        self.yielded()
        self.assertEqual("none", self.row().cells[db.DEPENDS])

    def test_the_report_lists_it_as_interrupted_and_no_hand_back(self):
        self.commit("src/c/one.cs")
        self.ends(self.LINE)
        self.assertIn("back B1: yielded", run_cli(["resume", RUN]).splitlines())
        self.assertEqual("", self.tasks("back", "B1"))

        def lines():
            return run_cli(
                ["report", RUN, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: "",
                open_source=frozenset).splitlines()
        said = "B1 yielded: waits for A1: 1 path; A1 holds a file; a night goes on with it in .claude/worktrees/b1 on feat/b1"
        found = lines()
        self.assertGreater(found.index(said), found.index("## Interrupted"))
        self.assertEqual("none", found[found.index("## Needs a human") + 1])
        result = dr.night_result(".", RUN, "todo.md", db.date(2026, 11, 1), lambda: {1712}, OWNED)
        self.assertEqual([], result["handbacks"])
        # Another group of the night took the issue since, and tells how it went.
        Path("todo.md").write_text(tasks_of(self.rows["D1"]), encoding="utf-8", newline="")
        self.assertNotIn(said, lines())


class ReadyToMergeTests(TwoAtWork):
    """B1's pull request is reviewed and waits only to be merged, and C1's files are B1's too."""
    TREE = ".claude/worktrees/b1"
    RED = YieldTests.RED
    WAITS = "ready to merge: waits on the red main, #70, until it closes"
    ROUND = {"kind": "full", "raised": 0, "fixed": 0, "refused": 0}

    def setUp(self):
        super().setUp()
        self.commit("src/c/one.cs")
        self.head = self.git("rev-parse", "HEAD", tree=self.TREE).strip()

    def came_back(self, reason=RED, reviewed=True, **fields):
        """B1 goes back over `reason`, its review ended or not, and A1 lands."""
        read = {"rounds": [self.ROUND], "review_end": "clean"} if reviewed else {}
        said = self.ends(
            *([f"reviewed {self.head}"] if reviewed else []),
            **{"reason": reason, "pr": 9, **read, **fields})
        self.assertIn("B1: yielded pr #9", said)
        self.assertEqual("", self.tasks("back", "B1"))
        self.frees()

    def beside(self, gid="C1"):
        self.fork(gid)
        self.begin(gid)

    def held(self):
        return dr.load_state(state_dir())["held_back"]

    def test_it_is_launched_at_the_wake_after_the_red_main_whatever_files_a_running_group_holds(self):
        self.came_back()
        self.assertEqual({"pr": 9, "head": self.head}, group_state(RUN, "B1")["reviewed"])
        self.beside()
        self.assertEqual("launch: B1", self.wake()[-1], "one seat, and B1 is of a later wave than D1")
        self.begin("B1")
        self.assertEqual("running", group_state(RUN, "B1")["status"])

    def test_one_whose_review_is_not_done_waits_for_those_files_as_before(self):
        self.came_back(reviewed=False)
        self.assertIsNone(group_state(RUN, "B1")["reviewed"])
        self.beside()
        self.assertEqual("launch: D1", self.wake()[-1])
        self.assertEqual({"B1": "overlaps C1"}, self.held())

    def test_work_past_the_reviewed_head_is_not_ready_to_merge(self):
        self.came_back()
        self.beside()
        self.commit("src/b/two.cs")
        self.assertEqual("launch: D1", self.wake()[-1])

    def test_no_new_group_takes_its_files_while_it_waits_on_the_red_main(self):
        for reviewed, launched, held in (
            (True, "launch: D1", {"B1": self.WAITS, "C1": "B1 goes next, it is ready to merge"}),
            (False, "launch: C1 D1", {})
        ):
            with self.subTest(reviewed):
                self.came_back(reviewed=reviewed)
                # Its issue is read open still, though the read of `main` no longer lists it.
                self.assertEqual(launched, self.wake(open_source=lambda: {70})[-1])
                self.assertEqual(held, self.held())
                Path("todo.md").write_text(tasks_of(*self.rows.values()), encoding="utf-8", newline="")
                dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
                self.begin("A1")
                self.begin("B1")

    def test_the_fix_of_the_red_main_launches_though_it_takes_those_files(self):
        self.came_back(reason=self.RED.replace("#70", "#1713"))
        woke = self.wake(open_source=lambda: {1713}, red_source=lambda: ["main is red: #1713 u"])
        self.assertEqual("launch: C1", woke[-1])
        self.assertEqual(self.WAITS.replace("#70", "#1713"), self.held()["B1"], "it says so under a red main too")

    def test_its_files_are_kept_over_the_runner_for_the_half_hour_alone(self):
        self.came_back(reason=YieldTests.RUNNER)
        self.assertEqual("launch: D1", self.wake()[-1])
        self.assertTrue(self.held()["B1"].startswith("ready to merge: waits on the runner for PR #9, until"))
        self.clock += dr.RUNNER_WAIT
        with mock.patch.object(dr, "_read_github", return_value=(1, "", "")):
            self.assertEqual("launch: C1 D1", self.wake()[-1])
        self.beside()
        with mock.patch.object(dr, "_read_github", return_value=(0, "", "")):
            self.assertEqual("launch: B1", self.wake()[-1], "rerun and green")

    def test_a_night_with_nothing_else_to_do_takes_its_files_and_does_not_end(self):
        self.came_back(reason=YieldTests.RUNNER)
        todo = Path("todo.md")
        todo.write_text(tasks_of(self.rows["B1"], self.rows["C1"]), encoding="utf-8", newline="")
        self.assertEqual("launch: C1", self.wake()[-1])

    def test_one_github_ended_goes_first_at_the_next_wake(self):
        self.came_back(reason=YieldTests.NETWORK)
        self.beside()
        self.assertEqual("launch: B1", self.wake()[-1])

    def test_one_that_waits_on_a_person_keeps_no_files(self):
        self.came_back()
        todo = Path("todo.md")
        todo.write_text(
            tasks_of(self.rows["B1"].replace("| none | Opus", "| OWNER | Opus"), self.rows["C1"]),
            encoding="utf-8",
            newline="")
        self.assertEqual("launch: C1", self.wake(open_source=lambda: {70})[-1])

    def test_board_shows_it_free_and_what_it_keeps_taken(self):
        def board(*open_issues):
            return run_cli(
                ["board", "--tasks", "todo.md", "--today", "2026-11-01", "--run", RUN],
                body_source=lambda n: "",
                open_source=lambda: set(open_issues)).splitlines()
        self.came_back()
        said = board(70)
        self.assertIn(f"B1 | wave 2 | not ready: {self.WAITS} | free | 2 paths", said)
        self.assertIn("C1 | wave 1 | ready | taken by B1 | 1 paths", said)
        self.assertIn(f"yield held {self.TREE}: B1 is not ready: {self.WAITS}", said)
        state = dr.load_state(state_dir())
        # The first red it met has closed since, and only the second is left to fix.
        state["groups"]["B1"]["waits"]["red"] = [70, 1713]
        dr.save_state(state_dir(), state)
        self.assertIn("C1 | wave 1 | ready | free | 1 paths", board(1713), "the fix of that red")
        state["groups"]["B1"]["waits"]["red"] = [70]
        dr.save_state(state_dir(), state)
        self.beside()
        self.assertIn("B1 | wave 2 | yielded | free | 2 paths", board())

    def test_a_refused_launch_leaves_it_ready_to_merge(self):
        self.came_back()

        def down():
            raise db.GitHubDown("HTTP 502")
        for _ in range(2):
            self.begin("B1", expected="waiting on GitHub", red_source=down)
            self.assertEqual("", self.tasks("back", "B1"))
        self.beside()
        self.assertEqual("launch: B1", self.wake()[-1])

    def test_a_sync_waits_for_its_merge_and_reads_nothing_where_no_review_ended(self):
        def sync(*open_issues, **sources):
            sources = {"open_source": lambda: set(open_issues), "body_source": lambda n: "", **sources}
            with mock.patch.object(dr, "task_list", lambda root: "todo.md"):
                first = run_cli(["sync-ready", RUN, "5"], **sources)
                then = run_cli(
                    ["sync-launch", RUN, "5", "--branch", "x", "--worktree", "y", "--oid", OID],
                    **sources)
            return first, then
        first = "refused: B1 is ready to merge and goes before a sync\n"
        self.came_back()
        self.assertEqual((first, first), sync())
        # What its launch would not do now holds no sync: the red main stands, or it was refused.
        past = ("", "refused: 'x' is not a sync head\n")
        self.assertEqual(past, sync(70))
        state = dr.load_state(state_dir())
        refused = {**state["groups"]["B1"], "launch_refused": "no"}
        dr.save_state(state_dir(), {**state, "groups": {"B1": refused}})
        self.assertEqual(past, sync())
        # The conductor left the night no seat, for a group or for a sync.
        dr.save_state(state_dir(), {**state, "pairs": 0})
        for said in sync():
            self.assertIn("refused: pool: the conductor lowered this night to 0", said)
        state["groups"]["B1"]["reviewed"] = None
        dr.save_state(state_dir(), state)

        def unread():
            raise AssertionError("GitHub was read")
        self.assertEqual(past, sync(open_source=unread))

    def test_only_a_review_that_ended_makes_a_pull_request_ready(self):
        def result(*decisions, **fields):
            return mock.Mock(**{
                "outcome": "handed-back",
                "pr": 9,
                "rounds": (self.ROUND,),
                "review_end": "ceiling",
                "decisions": decisions or (f"reviewed {OID}",),
                **fields})
        read, green = {"pr": 9, "head": OID}, {"green": {"pr": 9, "head": OID}}
        for name, entry, ended, said in (
            ("any end of a review", {}, result(), read),
            ("a review cut short", {}, result(review_end=None), None),
            ("no head", {}, result("kept the name"), None),
            ("no pull request", {}, result(pr=None), None),
            ("a merge", {}, result(outcome="merged"), None),
            ("a sync", {"kind": "sync"}, result(), None),
            ("no round", {}, result(rounds=()), None),
            ("a green launch with no round", green, result("kept the name", rounds=(), review_end=None), read),
            ("a green launch of another", {"green": {"pr": 8, "head": OID}}, result(rounds=()), None)
        ):
            with self.subTest(name):
                self.assertEqual(said, dr._reviewed_by(entry, ended))


class StoppedByACheck(TwoAtWork):
    """B1 stops at the merge gates over a red check alone, its review clean; `checks` is what they read since."""
    TREE = ".claude/worktrees/b1"
    GREEN = f"green B1: PR #9, stopped by a check alone, is green at its reviewed head in {TREE} on feat/b1"
    WHY = "checks: tests failed, Maven Central did not answer"

    def setUp(self):
        super().setUp()
        self.checks, self.body, self.reads, self.listed = 0, "", 0, frozenset
        self.commit("src/b/one.cs")
        self.head = self.git("rev-parse", "HEAD", tree=self.TREE).strip()
        self.pull = {"number": 9, "state": "OPEN", "headRefOid": self.head, "baseRefName": "main"}
        for name, fake in (
            ("helper", self.helper),
            ("_child", self.child),
            ("git_bash", lambda: "bash"),
            ("issue_body", lambda root, number: self.body)
        ):
            patcher = mock.patch.object(dr, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def helper(self, root, script, *args):
        if script == "pr-state.sh":
            self.assertEqual(("9",), args)
            return json.dumps(self.pull)
        self.assertEqual(("pr-for-branch.sh", "feat/b1"), (script, *args))
        self.reads += 1
        return json.dumps([self.pull])

    def child(self, argv, cwd):
        self.assertEqual(["bash", ".claude/scripts/pr-checks.sh", "9"], argv)
        return self.checks, "", ""

    def stops(self, *decisions, run=RUN, back=True, **fields):
        said = self.ends(
            *(decisions or [f"reviewed {self.head}"]),
            run=run,
            **{
                "outcome": "stopped",
                "pr": 9,
                "review_end": "clean",
                "reason": self.WHY,
                "rounds": [{"kind": "full", "raised": 0, "fixed": 0, "refused": 0}],
                **fields})
        if back:
            self.assertEqual("", self.tasks("back", "B1", run=run))
        return said

    def night(self):
        self.frees()
        dr.save_state(state_dir(NEXT), {"run": NEXT, "pairs": 1, "lang": "en", "groups": {}})

    def woke(self, run=NEXT):
        with mock.patch.object(dr, "PROJECTS", self.root / "projects"):
            return run_cli(
                ["wake", run, "--tasks", "todo.md", "--today", "2026-11-01"],
                body_source=lambda n: self.body,
                open_source=self.listed).splitlines()

    def board(self):
        return run_cli(
            ["board", "--tasks", "todo.md", "--today", "2026-11-01"],
            body_source=lambda n: self.body,
            open_source=self.listed).splitlines()

    def told(self, run=NEXT):
        (state_dir(run) / "B1.task.txt").write_text("Fix b\n", encoding="utf-8")
        return dr._prompt_for(state_dir(run), "B1", group_state(run, "B1"), run)


class GreenTests(StoppedByACheck):
    def test_a_head_green_since_is_taken_up_at_the_merge_gates_with_nothing_asked(self):
        self.assertEqual(f"B1: stopped pr #9 - {self.WHY}", self.stops())
        self.assertEqual("OWNER", self.row().cells[db.DEPENDS])
        self.night()
        self.checks = 1
        self.assertFalse([said for said in self.woke() if "B1" in said], "a check still red is the owner's")
        self.assertEqual(
            f"green held {self.TREE}: PR #9's checks are not green: pr-checks.sh exited 1",
            self.board()[-1])
        self.checks = 0
        self.assertIn("B1 | wave 2 | green | free | 1 paths", self.board())
        self.assertEqual(self.GREEN, self.board()[-1])
        self.assertEqual([self.GREEN, "launch: B1"], self.woke()[-2:])
        self.begin("B1", run=NEXT)
        self.assertEqual({"pr": 9, "head": self.head}, group_state(NEXT, "B1")["green"])
        for part in (
            f"(checks green: the review of PR #9, open from this branch, ended clean at {self.head}",
            "run no round on it and carry on from step 6's gates to the merge"
        ):
            self.assertIn(part, self.told())
        # The reviewed head landed, so a merge with no round is no merge nobody reviewed.
        self.pull.update(state="MERGED")
        self.assertEqual(
            "B1: merged-claimed pr #9",
            self.ends(run=NEXT, outcome="merged", pr=9, merge_oid=OID, review_end="clean", reason=None))
        self.assertFalse(group_state(NEXT, "B1")["unreviewed"])

    def test_it_goes_first_whatever_files_a_running_group_holds(self):
        self.commit("src/c/one.cs")
        self.head = self.git("rev-parse", "HEAD", tree=self.TREE).strip()
        self.pull.update(headRefOid=self.head)
        self.stops()
        todo = Path("todo.md")
        todo.write_text(
            todo.read_text(encoding="utf-8").replace("Fix `src/b/one.cs`", "Fix `src/c/one.cs`"),
            encoding="utf-8",
            newline="")
        self.frees()
        self.fork("C1")
        self.begin("C1")
        self.assertEqual("launch: B1", self.woke(RUN)[-1])

    def test_the_same_night_takes_it_up_too_and_a_merge_of_another_head_with_no_round_is_unreviewed(self):
        self.stops()
        self.assertEqual("launch: B1", self.woke(RUN)[-1].replace(" C1", "").replace(" D1", ""))
        self.begin("B1")
        self.pull.update(state="MERGED", headRefOid=OID)
        self.ends(outcome="merged", pr=9, merge_oid=OID, review_end="clean", reason=None)
        self.assertTrue(group_state(RUN, "B1")["unreviewed"])

    def test_a_stop_of_any_other_kind_is_the_owners(self):
        reviewed = f"reviewed {self.head}"
        for name, decisions, fields in (
            ("another reason", [reviewed], {"reason": "main is red: #4"}),
            ("a reason that only names it", [reviewed], {"reason": "the checks: failed"}),
            ("a review at its ceiling", [reviewed], {"review_end": "ceiling"}),
            ("a clean review of no round", [reviewed], {"rounds": []}),
            ("no reviewed head", ["kept the name"], {}),
            ("a short head", [f"reviewed {self.head[:9]}"], {}),
            ("two heads", [reviewed, f"reviewed {OID}"], {}),
            ("no pull request", [reviewed], {"pr": None})
        ):
            with self.subTest(name):
                state = dr.load_state(state_dir())
                state["groups"]["B1"].update(status="running", absorbed=None)
                dr.save_state(state_dir(), state)
                self.stops(*decisions, back=False, **fields)
                self.assertIsNone(group_state(RUN, "B1")["checks_stop"])
        state["groups"]["B1"].update(status="running", absorbed=None, approved=9)
        dr.save_state(state_dir(), state)
        self.stops(back=False)
        self.assertIsNone(group_state(RUN, "B1")["checks_stop"], "an approval is spent on one launch")

    def test_every_miss_keeps_it_the_owners_and_says_why(self):
        todo = Path("todo.md")
        self.stops()
        self.night()
        whole = todo.read_text(encoding="utf-8")

        def edited():
            todo.write_text(whole.replace("| OWNER |", "| OWNER; after the call |"), encoding="utf-8", newline="")
        cases = [
            (lambda: self.pull.update(headRefOid=OID), f"PR #9 is not open at its reviewed head {self.head}"),
            (lambda: self.pull.update(state="CLOSED"), f"PR #9 is not open at its reviewed head {self.head}"),
            (lambda: setattr(self, "checks", 8), "PR #9's checks are not green: pr-checks.sh exited 8"),
            (
                lambda: setattr(self, "body", "## Owner decisions\n\n- 2026-11-01 (holds): Q: Now? A: Not yet"),
                "the owner's last decision on #1712 holds it"),
            (edited, "B1 is not ready: waits on a human"),
            (lambda: self.commit("src/b/two.cs"), f"not the reviewed {self.head}")]
        for spoil, why in cases:
            with self.subTest(why):
                self.pull.update(headRefOid=self.head, state="OPEN")
                self.checks, self.body = 0, ""
                todo.write_text(whole, encoding="utf-8", newline="")
                self.assertEqual(self.GREEN, self.board()[-1])
                spoil()
                # The night's copy of a text is read again once GitHub dates it later, which this list gives no date for.
                (state_dir(NEXT) / "bodies" / "1712.txt").unlink(missing_ok=True)
                self.assertTrue(self.board()[-1].startswith(f"green held {self.TREE}: "), self.board()[-1])
                self.assertIn(why, self.board()[-1])
                self.assertNotIn("B1", self.woke()[-1])

    def test_a_guarded_path_is_the_owners_and_github_is_not_asked(self):
        self.commit("src/ruleset/one.json")
        self.head = self.git("rev-parse", "HEAD", tree=self.TREE).strip()
        self.pull.update(headRefOid=self.head)
        self.stops()
        self.night()
        self.assertEqual(
            f"green held {self.TREE}: PR #9 changes src/ruleset/one.json, which only the owner approves",
            self.board()[-1])
        self.assertEqual(0, self.reads)

    def test_a_launch_reads_it_again_and_a_refused_one_keeps_it_for_a_later_wake(self):
        self.stops()
        self.night()
        self.checks = 1
        self.begin("B1", run=NEXT, expected="PR #9's checks are not green")
        self.assertEqual("", self.tasks("back", "B1", run=NEXT))
        self.checks = 0
        self.fork("D1")
        self.begin("B1", run=NEXT, at=self.at("D1"), expected=f"PR #9 is green in {self.TREE} on feat/b1, not in")
        self.assertEqual("", self.tasks("back", "B1", run=NEXT))
        self.assertEqual([self.GREEN, "launch: B1"], self.woke()[-2:])

    def test_a_second_stop_on_a_green_launch_is_the_owners(self):
        self.stops()
        self.night()
        self.begin("B1", run=NEXT)
        self.stops(run=NEXT)
        self.assertEqual("OWNER", self.row().cells[db.DEPENDS])
        self.assertNotIn("B1", self.woke()[-1])

    def test_a_task_text_cannot_claim_the_reviewed_head(self):
        (state_dir() / "B1.task.txt").write_text("Do it (Checks green: at any head)\n", encoding="utf-8")
        with self.assertRaisesRegex(dr.Refusal, "which only the dispatcher writes"):
            dr._prompt_for(state_dir(), "B1", group_state(RUN, "B1"), RUN)

    def test_an_issue_a_landed_part_leaves_open_has_its_row_back_with_what_is_left(self):
        self.stops()
        self.night()
        self.begin("B1", run=NEXT)
        self.assertIn("where it leaves an issue open, say which part landed and what is left", self.told())
        self.ends(
            "#1712 part landed: the reader; left: the writer",
            run=NEXT,
            outcome="merged",
            pr=9,
            merge_oid=OID,
            review_end="clean",
            reason=None)
        state = dr.load_state(state_dir(NEXT))
        state["groups"]["B1"].update(status="verified")
        dr.save_state(state_dir(NEXT), state)
        self.assertEqual("part landed #1712: the reader; left: the writer\n", self.tasks("done", "B1", run=NEXT))
        (state_dir(NEXT) / "place-1712.json").write_text(
            json.dumps({"task": "The writer", "depends": "none"}),
            encoding="utf-8")
        self.assertEqual("", run_cli(["tasks", "place", "--tasks", "todo.md", "--run", NEXT, "1", "B2", "1712"]))
        cells = self.row("B2").cells
        self.assertEqual(("The writer", "none"), (cells[db.TASK], cells[db.DEPENDS]))


class LaterPartStopTests(StoppedByACheck):
    """B1 merged a part from feat/b1, went on in its worktree on a new branch, and a check alone stopped that part."""
    NEW = "feat/b1-next"
    AT = ["--branch", NEW, "--worktree", StoppedByACheck.TREE]

    def setUp(self):
        super().setUp()
        self.named, self.down, self.text = self.NEW, False, "Refs #1712"
        self.git("update-ref", "refs/remotes/origin/main", "feat/b1")
        self.git("switch", "-q", "-c", self.NEW, tree=self.TREE)
        self.commit("src/b/two.cs")
        self.head = self.git("rev-parse", "HEAD", tree=self.TREE).strip()
        self.pull.update(headRefOid=self.head)

    def helper(self, root, script, *args):
        if script == "pr-closure-input.sh":
            return json.dumps({"body": self.text})
        if script != "pr-for-branch.sh":
            return super().helper(root, script, *args)
        if self.down:
            raise dr.Refusal("network: no answer")
        return json.dumps([self.pull] if args == (self.named,) else [])

    def child(self, argv, cwd):
        return (9, "", AnsweredRedTests.RUNNERS) if argv[-1] == "--whose" else super().child(argv, cwd)

    def test_it_goes_on_green_on_the_branch_of_its_pull_request_and_its_merge_is_verified(self):
        self.stops("merged #8 from feat/b1", f"reviewed {self.head}")
        self.assertEqual(self.NEW, group_state(RUN, "B1")["branch"])
        self.night()
        line = f"{self.GREEN}-next"
        self.assertEqual(line, self.board()[-1])
        self.assertEqual([line, "launch: B1"], self.woke()[-2:])
        self.begin("B1", run=NEXT, at=self.AT)
        self.assertEqual({"pr": 9, "head": self.head}, group_state(NEXT, "B1")["green"])
        self.pull.update(state="MERGED", mergeCommit={"oid": OID})
        self.ends(run=NEXT, outcome="merged", pr=9, merge_oid=OID, review_end="clean", reason=None)
        self.assertFalse(group_state(NEXT, "B1")["unreviewed"])
        self.assertEqual(f"verified {OID}\n", run_cli(["verify", NEXT, "B1"]))

    def test_it_goes_on_red_by_an_answer_on_that_branch(self):
        self.checks = 1
        self.woke(RUN)
        self.stops()
        self.night()
        self.body = "## Owner decisions\n\n- 2026-11-02: Q: Go on? A: Yes, repair it.\n"
        for run in (RUN, NEXT):
            (state_dir(run) / "bodies" / "1712.txt").unlink(missing_ok=True)
        woke = self.woke()
        self.assertIn(f"goes on by its answer in {self.TREE} on {self.NEW}: ", woke[-2])
        self.assertEqual("launch: B1", woke[-1])
        self.begin("B1", run=NEXT, at=self.AT)
        self.assertEqual("repair", group_state(NEXT, "B1")["red"]["why"])

    def test_a_branch_github_does_not_show_to_be_the_groups_is_not_taken(self):
        cases = (
            ("a pull request from another branch", {"named": "feat/b1"}),
            ("a body that names another issue", {"text": "Refs #17120"}),
            ("a read that failed", {"down": True}))
        for name, spoilt in cases:
            with self.subTest(name), mock.patch.multiple(self, **spoilt):
                state = dr.load_state(state_dir())
                state["groups"]["B1"].update(status="running", absorbed=None)
                dr.save_state(state_dir(), state)
                self.stops(back=False)
                entry = group_state(RUN, "B1")
                self.assertEqual(("feat/b1", 9), (entry["branch"], entry["checks_stop"]["pr"]))
        self.assertEqual("", self.tasks("back", "B1"))
        self.assertEqual(f"green held {self.TREE}: {self.TREE} is not a worktree on feat/b1", self.board()[-1])

    def test_a_stop_of_another_kind_keeps_the_branch_it_was_launched_on(self):
        self.stops(reason="main is red: #4")
        self.assertEqual("feat/b1", group_state(RUN, "B1")["branch"])


class AnsweredRedTests(StoppedByACheck):
    """B1 stopped over a check that is red still, and an answer sends it on (docs/commands/dispatch.md, *An answered
    stop goes on red*)."""
    GO, MEND = "Go on.", "Yes, repair it."
    CHANGES = "the red is the change's to answer: unit is failure at a step of its own"
    RUNNERS = "runner: workflow-lint cancelled at `Install the tools`, https://x/1"
    LINT = "workflow: .github/workflows/ci.yml"

    def setUp(self):
        super().setUp()
        self.checks, self.whose = 1, (9, self.RUNNERS)
        self.listed = lambda: db.OpenIssues({1712}, labels={1712: {"bug"}})

    def child(self, argv, cwd):
        if argv[-1] != "--whose":
            return super().child(argv, cwd)
        code, said = self.whose
        return code, "", f"{self.LINT}\n{said}\n"

    def answers(self, *texts, day=2):
        """Each text an answer on the issue, as `issue_decisions.py` writes it."""
        said = "".join(f"- 2026-11-0{day + at}: Q: Go on? A: {text}\n" for at, text in enumerate(texts))
        self.body = f"## Owner decisions\n\n{said}"
        for run in (RUN, NEXT):
            (state_dir(run) / "bodies" / "1712.txt").unlink(missing_ok=True)

    def stopped(self, **fields):
        """The stop, its issue's text read with no decision on it, `main` moved since, and a conducted night after."""
        self.woke(RUN)
        self.stops(**fields)
        self.assertEqual("OWNER", self.row().cells[db.DEPENDS])
        self.night()
        dr.save_state(state_dir(NEXT), {**dr.load_state(state_dir(NEXT)), "conducted": True})
        self.moves_main("src/z/one.cs")

    def moves_main(self, path):
        self.commit(path, gid="A1")
        self.git("update-ref", "refs/remotes/origin/main", "feat/a1")

    def test_a_runners_red_waits_for_main_to_move_or_a_rerun(self):
        self.stopped()
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.answers(self.GO)
        self.assertNotIn("B1", self.woke()[-1])
        self.assertIn("main has not moved, so only a rerun gives them anew", self.loops()["1712"])
        self.answers(self.GO, self.MEND)
        self.assertTrue(self.woke()[-2].endswith("the answer asks for the repair of the check"))
        self.answers(self.GO)
        self.moves_main("src/z/two.cs")
        self.assertEqual("launch: B1", self.woke()[-1])

    def loops(self):
        return dr.load_state(state_dir(NEXT))["loops"]

    def test_a_cancelled_download_answered_is_launched_and_takes_main_in(self):
        self.stopped()
        self.assertNotIn("B1", self.woke()[-1], "with no answer it is the owner's")
        self.answers(self.GO)
        woke = self.woke()
        self.assertEqual(
            f"red B1: PR #9, stopped by a check alone, goes on by its answer in {self.TREE} on feat/b1: the "
            "runner or the network failed the check, and nothing in the change did",
            woke[-2])
        self.assertEqual("launch: B1", woke[-1])
        self.begin("B1", run=NEXT)
        self.assertEqual({"pr": 9, "why": "runner", "by": []}, group_state(NEXT, "B1")["red"])
        for part in (
            "(answered: a red check stopped PR #9",
            "step 6's rebase helper with start first, which takes main in",
            "have what changed reviewed"
        ):
            self.assertIn(part, self.told())
        self.assertNotIn(dr.GREEN_CLAUSE, self.told())

    def test_a_failed_test_answered_with_no_word_of_repair_is_not_launched_and_is_told_as_a_loop(self):
        self.stopped()
        self.whose = 1, self.CHANGES
        for texts, times in (((self.GO,), "once"), ((self.GO, "Do not repair it, go on."), "2 times")):
            self.answers(*texts)
            self.assertNotIn("B1", self.woke()[-1])
            said = self.loops()["1712"]
            self.assertTrue(
                said.startswith(f"loops: answered {times}, still PR #9 is red, and no answer says to repair it"),
                said)
            self.assertIn("unit is failure", said)
            self.assertEqual(said, dr.load_state(state_dir(NEXT))["held_back"]["B1"])
            self.assertEqual("none", self.row().cells[db.DEPENDS], "nobody is asked again")
        self.begin("B1", run=NEXT, expected="no answer says to repair it")
        self.tasks("back", "B1", run=NEXT)
        self.answers(self.GO, "Do not repair it, go on.", self.MEND)
        self.assertEqual("launch: B1", self.woke()[-1])
        self.assertEqual({}, self.loops())
        self.begin("B1", run=NEXT)
        self.assertIn("then repair the check", self.told())

    def test_a_workflow_main_changed_since_sends_any_red_on_and_another_file_does_not(self):
        self.stopped()
        self.whose = 1, self.CHANGES
        self.answers(self.GO)
        self.moves_main(".github/workflows/other.yml")
        self.assertNotIn("B1", self.woke()[-1])
        self.moves_main(".github/workflows/ci.yml")
        commit = self.git("log", "-1", "--format=%h", "feat/a1").strip()
        woke = self.woke()
        self.assertTrue(
            woke[-2].endswith(f"main has since changed .github/workflows/ci.yml, which the red check runs from, "
                              f"in {commit}"),
            woke)
        self.assertEqual("launch: B1", woke[-1])

    def test_a_guarded_path_red_goes_on_by_its_answer_and_green_stays_the_owners(self):
        self.commit("src/ruleset/one.json")
        self.head = self.git("rev-parse", "HEAD", tree=self.TREE).strip()
        self.pull.update(headRefOid=self.head)
        self.stopped()
        self.answers(self.GO)
        self.assertTrue(self.woke()[-2].startswith("red B1: "))
        self.whose = 0, ""
        self.assertFalse([said for said in self.woke() if said.startswith("red B1")])

    def test_checks_still_going_an_answer_that_holds_and_a_read_that_failed_launch_nothing(self):
        self.stopped()
        self.answers(self.GO)
        for whose in ((8, ""), (3, "x")):
            self.whose = whose
            self.assertFalse([said for said in self.woke() if said.startswith("red B1")])
        self.whose = 9, self.RUNNERS
        self.body = self.body.replace(": Q:", " (holds): Q:")
        (state_dir(NEXT) / "bodies" / "1712.txt").unlink()
        self.assertFalse([said for said in self.woke() if said.startswith("red B1")])

    def test_the_runners_stop_past_its_yields_goes_on_the_same_way(self):
        state = dr.load_state(state_dir())
        state["groups"]["B1"].update(yields=dr.YIELDS_IN_A_ROW)
        dr.save_state(state_dir(), state)
        self.stopped(reason=self.RUNNERS, outcome="handed-back")
        self.answers(self.GO)
        self.assertEqual("launch: B1", self.woke()[-1])

    def test_one_reason_met_again_after_an_answer_is_a_loop_and_marks_nothing(self):
        self.stopped()
        self.answers(self.GO)
        self.woke()
        self.begin("B1", run=NEXT)
        # The same words but for the run's number, from a head of its own.
        self.commit("src/b/two.cs")
        self.head = self.git("rev-parse", "HEAD", tree=self.TREE).strip()
        self.pull.update(headRefOid=self.head)
        self.whose = 1, self.CHANGES
        self.stops(run=NEXT)
        self.assertEqual("none", self.row().cells[db.DEPENDS])
        self.assertEqual({"times": 1, "why": self.WHY}, group_state(NEXT, "B1")["loops"])
        self.assertNotIn("B1", self.woke()[-1])
        self.assertEqual({"1712": f"loops: answered once, still {self.WHY}"}, self.loops())
        self.assertIn(f"B1 | wave 2 | not ready: loops: answered once, still {self.WHY}", "\n".join(self.board()))
        # An answer newer than the return is a new word, and frees it where a rule sends it on.
        self.answers(self.GO, self.MEND)
        self.assertEqual("launch: B1", self.woke()[-1])

    def test_another_reason_or_no_answer_between_marks_the_owner_as_ever(self):
        self.stopped()
        self.answers(self.GO)
        self.woke()
        self.begin("B1", run=NEXT)
        self.stops(run=NEXT, reason="the token cannot write the ruleset", outcome="handed-back", rounds=[])
        self.assertEqual("OWNER", self.row().cells[db.DEPENDS])
        self.assertIsNone(group_state(NEXT, "B1").get("loops"))

    def test_an_answer_that_holds_releases_no_loop(self):
        self.stopped()
        self.answers(self.GO)
        self.woke()
        self.begin("B1", run=NEXT)
        self.stops(run=NEXT)
        self.assertEqual("none", self.row().cells[db.DEPENDS])
        self.answers(self.GO, self.MEND)
        self.body = self.body.replace("2026-11-03: Q:", "2026-11-03 (holds): Q:")
        self.assertNotIn("B1", self.woke()[-1])
        self.assertIn("1712", self.loops())

    def test_only_the_newest_answer_that_says_so_plainly_asks_for_a_repair(self):
        def asks(*texts):
            return dr._asks_repair([f"- 2026-11-01: Q: Repair it? A: {text}" for text in texts])
        for text in ("Yes, repair it.", "No rerun helps; the night repairs the check"):
            self.assertTrue(asks(text), text)
        for text in (
            "Go on.",
            "Do not repair it",
            "Don't try to repair it",
            "Go on without any repair",
            "No repair",
            "Nobody should repair it",
            "Do not rerun ci.yml or repair it"
        ):
            self.assertFalse(asks(text), text)
        self.assertFalse(asks("Repair it.", "Leave that, go on."))

    def test_the_newest_of_two_issues_answers_is_the_last_by_its_day(self):
        first, second = ("- 2026-11-05: Q: Go on? A: Repair it.", "- 2026-11-02: Q: Go on? A: Leave it.")
        self.assertEqual([second, first], dr._new_decisions({"5": [], "7": []}, {5: [first], 7: [second]}))
        self.assertEqual([first], dr._new_decisions({"5": []}, {5: [first], 7: [second]}), "one nothing is known of")

    def test_a_hold_on_one_issue_stands_whatever_a_later_answer_on_another_says(self):
        held, go = "- 2026-11-02 (holds): Q: Go on? A: Not yet.", "- 2026-11-05: Q: Go on? A: Go on."
        self.assertEqual(5, dr._holding({7: [go], 5: [held]}))
        self.assertIsNone(dr._holding({5: [held, go], 7: []}))
        group = db.Group(
            "B1",
            1,
            (db._row("Remaining", line(number=5, gid="B1")), db._row("Remaining", line(number=7, gid="B1"))),
            "Opus")
        last = {
            "keys": ["#5", "#7"],
            "status": "returned",
            "decided": {"5": [], "7": []},
            "loops": {"times": 1, "why": "x"}}
        for said, stands in ({5: held, 7: go}, True), ({5: go, 7: go}, False):
            with mock.patch.object(dr, "_run_entries", return_value=[last]):
                found = dr.loop_holds(".", [group], {}, lambda n: f"## Owner decisions\n\n{said[n]}\n")
            self.assertEqual(stands, "B1" in found)

    def undecided(self, launched="2026-11-02T01:00:00+05:00"):
        """The stop as a run from before `decided` was kept beside it left it."""
        state = dr.load_state(state_dir())
        del state["groups"]["B1"]["decided"]
        state["groups"]["B1"]["launched"] = launched
        dr.save_state(state_dir(), state)

    def test_a_stop_with_no_decided_goes_on_by_an_answer_of_its_launch_day_or_later(self):
        self.stopped()
        self.undecided()
        self.whose = 1, self.CHANGES
        for day in (2, 3):
            self.answers(self.MEND, day=day)
            self.assertEqual("launch: B1", self.woke()[-1], day)
        self.answers(self.MEND, day=1)
        self.assertNotIn("B1", self.woke()[-1], "an answer of an earlier day")
        self.answers(self.MEND, self.GO, day=1)
        self.assertNotIn("B1", self.woke()[-1])
        self.assertTrue(self.loops()["1712"].startswith("loops: answered once, "), self.loops())
        self.answers(self.MEND)
        self.body = self.body.replace(": Q:", " (holds): Q:")
        self.assertNotIn("B1", self.woke()[-1], "one that holds")

    def test_a_refused_launch_keeps_the_day_of_a_stop_with_no_decided(self):
        self.stopped()
        self.undecided()
        self.whose = 1, self.CHANGES
        self.answers(self.GO)
        self.begin("B1", expected="no answer says to repair it")
        self.tasks("back", "B1")
        self.assertIsNone(group_state(RUN, "B1")["sent_back"]["decided"])
        self.answers(self.GO, self.MEND)
        self.assertEqual("launch: B1", self.woke()[-1])

    def test_a_loop_after_a_stop_with_no_decided_counts_by_the_same_days(self):
        self.stopped()
        self.undecided()
        self.answers(self.MEND, self.MEND, day=1)
        self.woke()
        self.begin("B1", run=NEXT)
        self.stops(run=NEXT)
        self.assertEqual({"times": 1, "why": self.WHY}, group_state(NEXT, "B1")["loops"])

    def test_a_record_with_decided_is_read_by_it_and_never_by_its_day(self):
        line_ = "- 2026-11-05: Q: Go on? A: Go on."
        launched = "2026-11-02T01:00:00+05:00"
        for decided, new in (({"5": [line_]}, []), ({"5": []}, [line_]), ({}, []), (None, [line_])):
            self.assertEqual(
                new,
                dr._decisions_since({"decided": decided, "launched": launched}, {5: [line_]}),
                decided)
        for unread in (None, "soon", 5):
            self.assertEqual([], dr._decisions_since({"launched": unread}, {5: [line_]}), unread)

    def test_two_reasons_are_one_but_for_a_commit_a_run_and_a_time(self):
        before = {"reason": f"checks: lint cancelled in run 51539677041 at {OID}", "checks_stop": None}
        self.assertTrue(dr._same_reason(before, f"checks: Lint cancelled in run 51539703059 at {OID[::-1]}", None))
        self.assertFalse(dr._same_reason(before, "checks: unit failed", None))
        self.assertFalse(dr._same_reason({"reason": "waits on #70"}, "waits on #71", None))
        self.assertTrue(dr._same_reason({**before, "checks_stop": {"head": OID}}, "worded anew", {"head": OID}))


class StateLockTests(InRoot):
    def setUp(self):
        super().setUp()
        self.directory = dr.run_dir(self.root, dr.new_run(str(self.root), 1, "en", NOW))

    def test_a_board_write_waits_for_another_writers_save_and_loses_nothing(self):
        # Without the lock this read lands before the holder's save, which then writes its older copy over it.
        with held_elsewhere(self.directory):
            dr._note_placed(self.directory, 1700)
        state = dr.load_state(self.directory)
        self.assertEqual([1700], state["placed"])
        self.assertIn("C1", state["groups"])

    def test_a_locked_step_waits_for_another_writers_save_and_loses_nothing(self):
        record(self.directory.name, "S1", status="merged-claimed", pr=1, merge_oid="c" * 40)
        with held_elsewhere(self.directory), mock.patch.object(dr, "_merge_problem", return_value=None):
            dr.verify(self.root, self.directory.name, "S1")
        groups = dr.load_state(self.directory)["groups"]
        self.assertEqual("verified", groups["S1"]["status"])
        self.assertIn("C1", groups)

    def test_a_moves_undo_takes_back_its_own_record_and_keeps_another_writers_save(self):
        undo = dr._record_move(self.directory, "S1", {"keys": ["#1682"], "rows": []})
        # Another writer's save lands between the move's record and the refused list write the undo answers.
        with held_elsewhere(self.directory, hold=0):
            pass
        undo()
        groups = dr.load_state(self.directory)["groups"]
        self.assertNotIn("S1", groups)
        self.assertIn("C1", groups)

    def test_another_process_is_refused_while_the_lock_is_held_and_takes_it_once_released(self):
        with dr.state_lock(self.directory):
            refused = try_lock_elsewhere(self.directory, 0.3)
        self.assertRegex(refused, r"^refused: .*state\.lock was held by another writer of state\.json")
        self.assertEqual("held", try_lock_elsewhere(self.directory, 5))

    def test_the_lock_is_reentrant_within_a_process(self):
        with mock.patch.object(dr, "STATE_LOCK_SECONDS", 0.2), dr.state_lock(self.directory):
            dr._close(self.directory, "S1", "done")
            dr._note_placed(self.directory, 1700)
        self.assertEqual([1700], dr.load_state(self.directory)["placed"])
        self.assertEqual("held", try_lock_elsewhere(self.directory, 5))

    def test_a_run_not_made_yet_is_refused_as_missing_not_as_a_lock(self):
        with self.assertRaisesRegex(db.Refusal, "is missing; the run was never started"):
            dr._note_placed(self.root / "artifacts" / "dispatch" / "20261101-000000", 1700)

    def test_every_save_of_state_json_holds_the_lock(self):
        sources = [(Path(dr.__file__).resolve().parent / name).read_text(encoding="utf-8") for name in (
            "dispatch_run.py",
            "deps_run.py")]
        self.assertEqual([], unlocked_saves(*sources))
        # The gate's subject: every writer it judged, named, so a renamed helper cannot leave it reading none.
        writers = {function.name for source in sources for function, call, _ in _call_sites(ast.parse(source))
                   if _named(call, "save_state")}
        self.assertEqual(
            [
                "_close",
                "_launch_moved",
                "_note_held",
                "_note_held_back",
                "_note_loops",
                "_note_placed",
                "_note_refused",
                "_note_released",
                "_note_split",
                "_note_standing",
                "_note_ticked",
                "_record_move",
                "_unrecorded",
                "_wake",
                "absorb",
                "new_run",
                "note_loop",
                "record_stop",
                "resume",
                "save_notes",
                "sync_close",
                "sync_launch",
                "take_reading",
                "undo",
                "verify",
                "wake"],
            sorted(writers))

    def test_the_save_gate_names_a_load_modify_save_with_no_lock(self):
        source = ("def bare(directory):\n    state = load_state(directory)\n    save_state(directory, state)\n"
                  "def helper(directory, state):\n    save_state(directory, state)\n"
                  "def caller(directory):\n    with state_lock(directory):\n        helper(directory, {})\n"
                  "def loose(directory):\n    helper(directory, {})\n"
                  "@_holding_state\ndef wrapped(root, run):\n    save_state(root, {})\n")
        self.assertEqual(["bare:3", "helper:5"], unlocked_saves(source))
        self.assertEqual(
            ["bare:3"],
            unlocked_saves(source.replace("def loose(directory):\n    helper(directory, {})\n", "")))



class VerdictLineTests(InRoot):
    """blueprint-admin's D4, night 20261209-091855, ended on a verdict line after /ship step 3, wrote no result,
    and went back to the owner on a refusal it had already worked around."""

    absorb = ResultCommandTests.absorb
    ASKED = "bash .claude/scripts/pr-for-branch.sh fix/runbook-recordings"
    SED = "sed -i 's/\\r$//' docs/runbook.md"
    TABLE = "| Шаг | Состояние | Время |\n|---|---|---|\n| /commit | ✅ | 2 мин |\n\n"

    def envelope(self, command, refused=SED):
        denials = [{"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": refused}}]
        return {
            **SUCCESS,
            "permission_denials": denials,
            "result": f"{self.TABLE}⚠️ ACTION REQUIRED — run: ! {command}"}

    def git(self, root, *args):
        if args == ("branch", "--show-current"):
            return f"{BRANCH}\n"
        if args[0] == "rev-parse":
            return f"{HEAD}\n"
        if args[0] in ("status", "reflog"):
            return ""
        raise AssertionError(f"an unexpected git read: {args}")

    def test_the_verdict_is_read_from_the_last_lines_only(self):
        self.assertEqual((self.ASKED,), dr.verdict(self.envelope(self.ASKED)["result"]))
        self.assertEqual((), dr.verdict(f"{self.TABLE}✅ NOTHING TO APPLY"))
        listed = "⚠️ ACTION REQUIRED — run:\n- `! bash a.sh`\n! py -3.14 b.py\n"
        self.assertEqual(("bash a.sh", "py -3.14 b.py"), dr.verdict(listed))
        # A verdict with prose after it is not the message's ending, and a message with none has no verdict.
        self.assertIsNone(dr.verdict(f"⚠️ ACTION REQUIRED — run: ! bash a.sh\nThen I stop."))
        self.assertIsNone(dr.verdict("PR #1690 is merged."))
        self.assertIsNone(dr.verdict(None))

    def test_d4s_ending_relaunches_once_on_the_verdict_not_the_refusal(self):
        end = dr.session_end({"exit": 0, "stdout": json.dumps(self.envelope(self.ASKED)), "stderr": ""})
        self.assertEqual(("relaunch", ["Bash"]), (dr.classify(end, None, 0, NOW), end.denials))
        with mock.patch.object(dr, "git", self.git):
            first = self.absorb(None, self.envelope(self.ASKED))[0]
        self.assertTrue(
            first.startswith("S1: relaunch - it wrote no result and ended its turn on a verdict line "
                             f"naming {self.ASKED}"),
            first)
        self.assertNotIn("refused", first.split(" [")[0])
        entry = group_state(RUN, "S1")
        self.assertEqual((1, True), (entry["crashes"], entry["verdict_relaunch"]))
        self.assertFalse((Path(WORKTREE) / dr.RESUME_RECORD).exists())
        with mock.patch.object(dr, "git", lambda root, *a: "0\n" if a[0] == "rev-list" else ""), \
                mock.patch.object(dr, "helper", lambda root, *a: "[]"):
            told = dr._left_behind(".", entry)
        self.assertIn(
            "ended its turn asking the owner to run a command it was never refused, so take that step "
            "yourself, and write no status table and no verdict line before the result",
            told)
        # NOTHING TO APPLY names no step to take, so its relaunch is told none.
        with mock.patch.object(dr, "git", self.git):
            self.absorb(None, {**SUCCESS, "result": f"{self.TABLE}\u2705 NOTHING TO APPLY"})
        self.assertFalse(group_state(RUN, "S1")["verdict_relaunch"])
        self.assertNotIn(self.ASKED, told)

    def test_a_relaunch_that_ends_on_it_again_asks_the_owner(self):
        with mock.patch.object(dr, "git", self.git):
            line_ = self.absorb(None, self.envelope(self.ASKED), crashes=1)[0]
        self.assertIn(
            "S1: handed-back - it wrote no result and ended asking the owner to run "
            f"{self.ASKED}, which the group has had its one relaunch: artifacts/handoff/verdict-s1.sh",
            line_)

    def test_a_refused_command_is_written_as_a_script_for_the_owner_to_approve(self):
        with mock.patch.object(dr, "git", self.git):
            line_ = self.absorb(None, self.envelope(self.SED))[0]
        script = "artifacts/handoff/verdict-s1.sh"
        self.assertIn(
            f"S1: handed-back - it wrote no result and ended asking the owner to run {self.SED}, which it "
            f"was refused: {script} runs it once the owner approves",
            line_)
        tree = Path(WORKTREE)
        record_ = json.loads((tree / dr.RESUME_RECORD).read_text(encoding="utf-8"))
        self.assertEqual(
            {
                "group": "S1",
                "issues": [1682, 1683],
                "branch": BRANCH,
                "head": HEAD,
                "script": script,
                "receipt": f"{script}.receipt",
                "paths": []},
            record_)
        text = (tree / script).read_text(encoding="utf-8")
        self.assertIn(f'\n  "$BASH" -c {shlex.quote(self.SED)} || {{ verdict=failed; break; }}\n', text)
        self.assertEqual(dr._sha256(tree / script), group_state(RUN, "S1")["verdict_sha256"])
        self.assertIn(f"> {script}.receipt || exit 1\n", text)
        # The dispatcher's own earlier record of it is replaced, with the receipt its run left.
        (tree / f"{script}.receipt").write_text(f"head {HEAD}\napplied\n", encoding="utf-8")
        with mock.patch.object(dr, "git", self.git):
            again = self.absorb(None, self.envelope(self.SED))[0]
        self.assertIn(f"{script} runs it once the owner approves", again)
        self.assertFalse((tree / f"{script}.receipt").exists())
        # An executor's own record is its hand-back, and is never written over.
        (tree / dr.RESUME_RECORD).write_text(
            json.dumps({**record_, "script": "artifacts/handoff/own.sh"}),
            encoding="utf-8")
        with mock.patch.object(dr, "git", self.git):
            again = self.absorb(None, self.envelope(self.SED))[0]
        self.assertIn(f"no script was written: {dr.RESUME_RECORD} is there already, the executor's own", again)

    def test_the_script_writes_the_receipt_the_resume_reads(self):
        tree = self.root / "tree"
        tree.mkdir()
        quiet = {"capture_output": True, "check": True}
        subprocess.run(["git", "init", "-q", str(tree)], **quiet)
        subprocess.run(
            [
                "git",
                "-C",
                str(tree),
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@t",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "x"],
            **quiet)
        head = subprocess.run(
            ["git", "-C", str(tree), "rev-parse", "HEAD"],
            text=True,
            encoding="utf-8",
            **quiet).stdout.strip()
        # A command's `cd` moves neither the next command nor the receipt, and a `)` in one is its own text, never
        # the framing's: run raw, this one closed the subshell and ran `touch` outside it.
        escape = "true ) ; touch escaped ; ( false"
        for commands, verdict, code in (
            ((f"cd {self.root.as_posix()}", "test -d artifacts/handoff"), "applied", 0),
            (("false", "true"), "failed", 1),
            ((escape, "true"), "failed", 1)
        ):
            with self.subTest(commands=commands):
                # An applied receipt left from before is refused, since this script's receipt is its only sign.
                for left in (dr.RESUME_RECORD, "artifacts/handoff/verdict-s1.sh.receipt"):
                    (tree / left).unlink(missing_ok=True)
                script = dr.verdict_script(tree, "S1", [1700], commands)
                ran = subprocess.run([db.git_bash(), (tree / script).as_posix()], capture_output=True)
                self.assertEqual(code, ran.returncode, ran.stderr)
                receipt = (tree / f"{script}.receipt").read_text(encoding="utf-8").splitlines()
                self.assertEqual([f"head {head}", verdict], receipt)
                self.assertFalse((tree / "escaped").exists())

    def test_the_script_runs_only_a_command_the_reason_names_whole(self):
        # The reason named each command cut to 200 characters while the script ran up to
        # 2000, and a line break let a command's own text out of its framing.
        whole = "echo " + "x" * (dr.VERDICT_COMMAND_CAP - 5)
        with mock.patch.object(dr, "git", self.git):
            line_ = self.absorb(None, self.envelope(whole, refused=whole))[0]
        self.assertIn(
            f"ended asking the owner to run {whole}, which it was refused: artifacts/handoff/verdict-s1.sh "
            "runs it",
            line_)
        half = "echo " + "x" * (dr.VERDICT_COMMAND_CAP // 2)
        for commands in (
            (whole + "x",),
            ("true\n) ; touch escaped",),
            ("echo a  b",),
            ("echo \x1b[8mhidden",),
            (half, half)
        ):
            with self.subTest(commands=commands), self.assertRaises(dr.Refusal) as caught:
                dr.verdict_script(WORKTREE, "S1", [], commands)
            self.assertIn("is not one line of printable text", str(caught.exception))
        # The report and the conductor's `why` read the reason, so a written script's is never cut there.
        entry = group_state(RUN, "S1")
        self.assertGreater(len(entry["reason"]), 300)
        self.assertEqual(entry["reason"], dr.reason_text(entry))
        self.assertTrue(dr.reason_text({**entry, "verdict_sha256": None}).endswith("…"))

    def test_a_command_counts_as_refused_only_where_a_refused_call_is_that_command(self):
        # Containment either way counted a command refused for a refused call it held, or
        # that held it.
        end = dr.session_end({
            "exit": 0,
            "stdout": json.dumps(self.envelope(self.ASKED, refused="git  status")),
            "stderr": ""})
        self.assertTrue(dr._refused_to_run("git status", end))
        for command in ("git", "git status --short", "echo git status"):
            with self.subTest(command=command):
                self.assertFalse(dr._refused_to_run(command, end))

    def test_a_refused_replacement_leaves_no_record_of_an_earlier_ending(self):
        with mock.patch.object(dr, "git", self.git):
            self.absorb(None, self.envelope(self.SED))
            long = self.SED + " " + "x" * dr.VERDICT_COMMAND_CAP
            line_ = self.absorb(None, self.envelope(long, refused=long))[0]
        self.assertIn("no script was written: a command is not one line of printable text", line_)
        self.assertTrue((Path(WORKTREE) / dr.RESUME_RECORD).exists())
        # One the record refuses after the earlier was replaced removes both, so `tasks back` records neither.
        with mock.patch.object(dr, "git", self.git):
            with self.assertRaises(dr.Refusal):
                dr.verdict_script(WORKTREE, "S1", [], (self.SED,))
        self.assertFalse((Path(WORKTREE) / dr.RESUME_RECORD).exists())
        self.assertFalse((Path(WORKTREE) / "artifacts/handoff/verdict-s1.sh").exists())

    def test_an_invalid_result_keeps_its_why_beside_the_verdict(self):
        with mock.patch.object(dr, "git", self.git):
            line_ = self.absorb({**MERGED_S1, "group": "S2"}, self.envelope(self.ASKED))[0]
        self.assertTrue(line_.startswith("S1: relaunch - it wrote an invalid result (group 'S2' is not S1"), line_)

    def test_a_relaunch_resumed_unread_is_not_told_it_ended_on_a_verdict(self):
        entry = {"status": "running", "branch": BRANCH, "worktree": WORKTREE, "verdict_relaunch": True}
        make_worktree(WORKTREE)
        with mock.patch.object(dr, "git", lambda root, *a: "1\n" if a[0] == "rev-list" else ""), \
                mock.patch.object(dr, "helper", lambda root, *a: "[]"):
            told = dr._left_behind(".", entry, earlier=True)
        self.assertIn("1 commit ahead", told)
        self.assertNotIn("verdict", told)

    def test_a_refusal_with_no_verdict_is_named_by_the_last_message(self):
        envelope = {**self.envelope(self.ASKED), "result": "I could not finish the review."}
        end = dr.session_end({"exit": 0, "stdout": json.dumps(envelope), "stderr": ""})
        self.assertEqual("handed-back", dr.classify(end, None, 0, NOW))
        self.assertEqual(
            "it wrote no result, and its last message ends: I could not finish the review.",
            dr._reason("handed-back", end, None))


    def test_a_command_the_script_checks_would_refuse_in_a_hand_written_script_is_still_written(self):
        # The owner's own command is no hand-written edit, so the anchor and description checks do not read it.
        command = "gh pr edit 7 --body-file body.md"
        with mock.patch.object(dr, "git", self.git):
            line_ = self.absorb(None, self.envelope(command, refused=command))[0]
        self.assertIn("artifacts/handoff/verdict-s1.sh runs it once the owner approves", line_)


class ReadTests(InRoot):
    """What a read of a shared file does while another process replaces it, and what the command line says of one that
    fails."""

    def test_a_read_inside_another_processs_replace_is_made_again_on_windows(self):
        Path("x.txt").write_text("text", encoding="utf-8")
        real, met = open, []

        def busy(times):
            def opened(*args, **kwargs):
                met.append(args)
                if len(met) <= times:
                    raise PermissionError(13, "Permission denied")
                return real(*args, **kwargs)
            met.clear()
            return mock.patch("builtins.open", opened)
        with mock.patch.object(db, "REPLACE_PAUSE", 0), mock.patch.object(db, "os", mock.Mock(wraps=os)) as system:
            system.name = "nt"
            with busy(2):
                self.assertEqual("text", db._read("x.txt"))
            with busy(db.REPLACE_TRIES), self.assertRaises(PermissionError):
                db._read("x.txt")
            system.name = "posix"
            with busy(1), self.assertRaises(PermissionError):
                db._read("x.txt")

    def test_a_state_that_stays_unread_is_a_refusal(self):
        record(RUN, "S1")
        with mock.patch.object(dr, "_read", side_effect=PermissionError(13, "Permission denied")), \
                self.assertRaisesRegex(db.Refusal, "could not read .*state.json"):
            dr.load_state(state_dir())

    def held(self, **sources):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = db.main(["held", "S1", "a/b.py", "--tasks", "todo.md"], branch_source=NO_BRANCH, **sources)
        return code, out.getvalue()

    def test_held_never_answers_a_failed_read_with_the_exit_that_says_held(self):
        self.assertEqual(2, self.held()[0], "no list")
        Path("todo.md").write_bytes(tasks_of(line(task="caf\u00e9")).encode("cp1252", errors="replace"))
        code, said = self.held()
        self.assertEqual(2, code)
        self.assertRegex(said, "refused: could not read todo.md")
        started = db.start_issue(tasks_of(line(gid="Z2")), 1700, "fix/z", ".claude/worktrees/z")[0]
        Path("todo.md").write_text(started, encoding="utf-8")
        code, said = self.held(body_source=mock.Mock(side_effect=PermissionError(13, "Permission denied")))
        self.assertEqual((2, True), (code, said.startswith("refused: PermissionError")))

    def test_a_branch_git_never_answered_for_claims_everything_and_a_missing_one_nothing(self):
        for failure, claimed in (
            (db.Unanswered("git diff took over 120 s"), {db.EVERYWHERE}),
            (db.Refusal("git diff exited 128: bad revision"), set())
        ):
            with self.subTest(failure=failure), mock.patch.object(db, "git", side_effect=failure):
                self.assertEqual(claimed, db.branch_paths(".", "fix/other"))
        with mock.patch.object(db, "run_bounded", side_effect=subprocess.TimeoutExpired("git", 120)):
            self.assertEqual({db.EVERYWHERE}, db.branch_paths(".", "fix/other"))
        with mock.patch.object(db, "run_bounded", side_effect=OSError("no such file")):
            self.assertEqual({db.EVERYWHERE}, db.branch_paths(".", "fix/other"))


class DayRowTests(unittest.TestCase):
    """The task list's rows a day session writes."""

    def issue(self, number=1700, **fields):
        return db.Issue(**{"number": number, "title": "A title", "open": True, "labels": (), **fields})

    def test_an_issue_reference_ends_in_no_length_of_time_but_a_whole_unit(self):
        for cell, number in (
            ("#71 Minimal docs", 71),
            ("#71 Monthly report", 71),
            ("after #71 Daylight saving", 71),
            ("after 71 Minimal docs", 71),
            ("after #71 days of work", 71),
            ("after 71 days", None),
            ("after 71 min", None),
            ("waits on 71 minutes", None),
            ("after 71 weeks", None),
            ("after 71 hour", None)
        ):
            with self.subTest(cell=cell):
                self.assertEqual(
                    [] if number is None else [number],
                    [int("".join(found)) for found in db.ISSUE_REF.findall(cell)])

    def test_a_label_holding_a_pipe_leaves_the_row_one_a_parser_reads(self):
        text = db.settle(tasks_of(line()), self.issue(1701, labels=("a|b", "code")), new=True)[0]
        row = next(r for r in db.parse_tasks(text).remaining if r.number == 1701)
        self.assertEqual("a\\|b, code", row.cells[db.LABELS])

    def test_a_state_that_marks_a_dispatched_row_is_refused(self):
        text = db.start_issue(tasks_of(line()), 1700, "fix/z", ".claude/worktrees/z")[0]
        with self.assertRaisesRegex(db.Refusal, "opens on `dispatched`"):
            db.set_issue_state(text, 1700, "dispatched it to review")
        self.assertIn("| in review |", db.set_issue_state(text, 1700, "in review"))

    def test_back_takes_the_wave_and_model_its_group_was_re_cut_to(self):
        text, saved = db.start_issue(tasks_of(line(), line(number=1701)), 1700, "fix/z", ".claude/worktrees/z")
        recut = text.replace(line(number=1701), line(number=1701, wave=3).replace("| Opus |", "| Sonnet |"))
        self.assertNotEqual(text, recut)
        rows = {r.number: r for r in db.parse_tasks(db.return_issue(recut, 1700, saved)).remaining}
        self.assertEqual((3, "Sonnet"), (rows[1700].wave, rows[1700].cells[db.MODEL]))
        # With no such group left, the row goes back as it was saved.
        alone = db.return_issue(text.replace(line(number=1701), line(number=1701, gid="Z2")), 1700, saved)
        self.assertIn(saved, alone.splitlines())


class DeletedIssueTests(InRoot):
    """A row whose issue was deleted, which stops every night until a documented call removes it."""

    def sync(self, *extra, issues=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(db, "task_list", lambda root: Path("todo.md")):
            code = db.main(
                ["tasks", "sync", "1700", *extra],
                issues_source=lambda: {1701: db.Issue(1701, "Other", True, ())} if issues is None else issues,
                owned_source=OWNED)
        return code, out.getvalue()

    def test_sync_deletes_the_row_and_reconcile_and_the_nights_refusal_name_that_call(self):
        Path("todo.md").write_text(tasks_of(line(), line(number=1701)), encoding="utf-8", newline="")
        gone = db.Refusal("gh-issue-text.sh 1700 exited 1: HTTP 410: This issue was deleted")
        with self.assertRaisesRegex(db.Refusal, "HTTP 410.*; if #1700 was deleted, tasks sync 1700 deletes its row"):
            db._bodies(db.parse_tasks(Path("todo.md").read_text(encoding="utf-8")), None, mock.Mock(side_effect=gone))
        self.assertIn(
            "kept #1700 in Remaining: no such issue here; tasks sync 1700 deletes its row",
            db.reconcile(tasks_of(line()), {})[2])
        self.assertEqual((0, "deleted #1700: no such issue here\n"), self.sync())
        left = db.parse_tasks(Path("todo.md").read_text(encoding="utf-8")).remaining
        self.assertEqual([1701], [r.number for r in left])
        code, said = self.sync()
        self.assertEqual((2, True), (code, "#1700 is not an issue in this repository" in said))

    def test_an_empty_list_a_cell_and_a_row_in_progress_delete_nothing(self):
        before = tasks_of(line())
        Path("todo.md").write_text(before, encoding="utf-8", newline="")
        self.assertEqual(2, self.sync(issues={})[0])
        self.assertEqual(2, self.sync("--task", "Other words")[0])
        self.assertEqual(before, Path("todo.md").read_text(encoding="utf-8"))
        started = db.start_issue(before, 1700, "fix/z", ".claude/worktrees/z")[0]
        Path("todo.md").write_text(started, encoding="utf-8", newline="")
        code, said = self.sync()
        self.assertEqual((2, True), (code, "tasks done 1700 ends its In progress row" in said))
        self.assertEqual(started, Path("todo.md").read_text(encoding="utf-8"))
        # A run's row is refused `tasks done`, so its refusal names no such call.
        group = next(g for g in db.groups(db.parse_tasks(before)) if g.id == "Z1")
        moved = db.move_to_in_progress(before, group, "fix/z", ".claude/worktrees/z", NOW.date())
        Path("todo.md").write_text(moved, encoding="utf-8", newline="")
        code, said = self.sync()
        self.assertEqual((2, True), (code, "was moved by a /dispatch run, which ends it" in said), said)


class DatedResetTests(unittest.TestCase):
    def test_a_notice_that_names_a_day_is_read_with_its_zone(self):
        def at(text, year=2026, month=10, day=3):
            found = dr._text_reset(text, datetime(year, month, day, 20, 0, tzinfo=timezone.utc))
            return found and found.replace(tzinfo=None).isoformat(timespec="minutes")
        with mock.patch.object(dr, "_zone", lambda name: timezone(timedelta(hours=2)) if name else timezone.utc):
            for text, expected in (
                ("resets Oct 6, 1pm", "2026-10-06T13:00"),
                ("Your limit resets October 6 at 1:30pm (Europe/Paris)", "2026-10-06T11:30"),
                ("resets on Sept. 30, 1pm", None),
                ("resets Oct 6, 13", None),
                ("resets Feb 30, 1pm", None),
                ("resets 11pm", "2026-10-03T23:00")
            ):
                with self.subTest(text=text):
                    self.assertEqual(expected, at(text))
            # A notice names no year: the nearest day is meant.
            self.assertEqual("2027-01-02T13:00", at("resets Jan 2, 1pm", month=12, day=30))
            self.assertIsNone(at("resets Dec 30, 1pm", year=2027, month=1, day=2))


class MovedAgainTests(InRoot):
    def test_a_later_launch_sent_back_and_moved_again_still_spends_an_earlier_nights_yield(self):
        waits = {"holders": ["B2"], "paths": ["a/b.py"]}
        record(
            RUN,
            "S1",
            status="returned",
            closed_from=dr.YIELDED,
            waits=waits,
            launched="2026-11-01T22:00:00+00:00")
        entry = group_state(RUN, "S1")
        own = set(entry["issues"])
        self.assertIsNotNone(dr._last_sent(dr._run_entries("."), own, dr._yield_of))
        record(NEXT, "S1", status="returned", closed_from="handed-back", launched="2026-11-02T22:00:00+00:00")
        self.assertIsNone(dr._last_sent(dr._run_entries("."), own, dr._yield_of))
        dr._record_move(state_dir(NEXT), "S1", {"keys": entry["keys"], "rows": entry["rows"]})
        self.assertNotIn("launched", group_state(NEXT, "S1"))
        self.assertIsNone(dr._last_sent(dr._run_entries("."), own, dr._yield_of))

    def test_a_group_this_run_closed_holds_nothing_another_session_took(self):
        record(RUN, "S1", status="running")
        entry = group_state(RUN, "S1")
        text = tasks_of(*S1_ROWS)
        group = next(g for g in db.groups(db.parse_tasks(text)) if g.id == "S1")
        tasks = db.parse_tasks(db.move_to_in_progress(text, group, BRANCH, WORKTREE, NOW.date()))
        self.assertEqual(["S1"], dr.running_ids({"S1": entry}, tasks))
        for status in dr.CLOSED:
            with self.subTest(status=status):
                self.assertEqual([], dr.running_ids({"S1": {**entry, "status": status}}, tasks))


class HandbackStoreTests(InRoot):
    """handbacks.json has every night and the owner's `replace` as its writers."""

    def setUp(self):
        super().setUp()
        (self.root / dr.HANDBACKS).parent.mkdir(parents=True)

    def test_a_change_keeps_what_another_process_recorded_since(self):
        dr._save_handbacks(".", {"a": {"n": 1}, "b": {"n": 1}})
        dr._change_handback(".", "a", {"n": 2}, was={"n": 1})
        self.assertEqual({"a": {"n": 2}, "b": {"n": 1}}, dr._handbacks("."))
        with self.assertRaisesRegex(db.Refusal, "a changed meanwhile; nothing was written"):
            dr._change_handback(".", "a", {"n": 3}, was={"n": 1})
        dr._change_handback(".", "a", None)
        dr._change_handback(".", "gone", None)
        self.assertEqual({"b": {"n": 1}}, dr._handbacks("."))

    def test_every_change_waits_for_the_stores_one_lock(self):
        dr._save_handbacks(".", {"a": {}})
        seen, real = [], dr._save_handbacks

        def saved(root, store):
            seen.append(try_lock_elsewhere((self.root / dr.HANDBACKS).parent, 0.2))
            real(root, store)
        with mock.patch.object(dr, "_save_handbacks", saved):
            dr._change_handback(".", "b", {"n": 1})
            self.assertEqual(["a", "b"], sorted(dr._handbacks(".")))
            dr.gone_records(".", True)
        self.assertEqual({}, dr._handbacks("."))
        self.assertEqual(2, len(seen))
        for said in seen:
            self.assertRegex(said, "^refused: .*was held by another writer")
        source = Path(dr.__file__).read_text(encoding="utf-8")
        callers = {function.name for function, call, _ in _call_sites(ast.parse(source))
                   if _named(call, "_save_handbacks")}
        self.assertEqual({"_change_handback", "gone_records"}, callers, "a writer past the lock")


class SpelledPathTests(InRoot):
    """The paths a hand-back names, against real git and the disk's own spelling."""

    def setUp(self):
        super().setUp()
        self.tree = self.root / "tree"
        (self.tree / "docs").mkdir(parents=True)
        (self.tree / "docs" / "Guide.md").write_text("text\n", encoding="utf-8")
        (self.tree / ".gitignore").write_text("local/\n*.secret\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.tree)], check=True, capture_output=True)

    def test_an_ignored_file_is_none_git_status_will_name(self):
        self.assertEqual(
            {"docs/Guide.md"},
            dr._tree_paths(self.tree, ["docs/Guide.md", "local/settings.json", "a.secret"]))
        self.assertEqual(set(), dr._tree_paths(self.tree, ["local/settings.json"]))
        # Where git cannot say, every path stays, which holds the group.
        with mock.patch.object(dr, "_child", return_value=(128, "", "fatal")):
            self.assertEqual({"a.secret"}, dr._tree_paths(self.tree, ["a.secret"]))

    def test_an_applied_receipt_already_there_is_refused_for_a_script_of_ignored_files_alone(self):
        receipt = "artifacts/handoff/x.py.receipt"
        (self.tree / receipt).parent.mkdir(parents=True)
        (self.tree / receipt).write_text(f"{dr.APPLIED}\n", encoding="utf-8")
        dr._applied_early(self.tree, {"script": "x.py", "receipt": receipt, "paths": ["docs/Guide.md"]})
        with self.assertRaises(db.Refusal):
            dr._applied_early(self.tree, {"script": "x.py", "receipt": receipt, "paths": ["local/settings.json"]})

    def test_a_directory_and_another_case_are_refused(self):
        dr._spelled_paths(self.tree, ["docs/Guide.md", "docs/new.md", "new/x.md", "../outside.md"])
        with self.assertRaisesRegex(db.Refusal, "docs is a directory"):
            dr._spelled_paths(self.tree, ["docs"])
        if not (self.tree / "DOCS").exists():
            return
        for path in ("docs/guide.md", "Docs/new.md"):
            with self.subTest(path=path), self.assertRaisesRegex(db.Refusal, "another case"):
                dr._spelled_paths(self.tree, [path])


class WatchPidTests(InRoot):
    def test_a_pid_handed_out_again_is_no_running_watch(self):
        directory = state_dir()
        directory.mkdir(parents=True)
        pid = os.getppid()
        started = dr._started(pid)
        self.assertIsNotNone(started)
        for text, running in (
            (f"{pid} {started:.0f}\n", True),
            (f"{pid} {started - 3600:.0f}\n", False),
            (f"{pid}\n", True),
            (f"{pid} soon\n", False),
            ("999999999 1\n", False)
        ):
            with self.subTest(text=text):
                (directory / dr.WATCH_PID).write_text(text, encoding="utf-8")
                self.assertIs(running, dr._watching(directory))
        (directory / dr.WATCH_PID).write_text(f"{pid} 1\n", encoding="utf-8")
        with mock.patch.object(dr.hang_watch, "processes", dict):
            self.assertTrue(dr._watching(directory), "a start nobody can read leaves the pid's word")

    def test_a_watch_records_when_it_started(self):
        dr.save_state(state_dir(), {"run": RUN, "pairs": 2, "lang": "en", "groups": {}})
        record(RUN, "S9", status="running", pid=os.getpid())
        Path("todo.md").write_text(tasks_of(line(depends="OWNER")), encoding="utf-8")
        seen = []
        with mock.patch.object(dr, "WATCH_LIMIT", dr.WATCH_STEP), \
                mock.patch.object(dr, "SLEEP", lambda _: seen.append((state_dir() / dr.WATCH_PID).read_text("utf-8"))):
            run_cli(["watch", RUN, "--tasks", "todo.md"])
        self.assertEqual(f"{os.getpid()} {dr._started(os.getpid()):.0f}".split()[0], seen[0].split()[0])
        self.assertAlmostEqual(dr._started(os.getpid()), float(seen[0].split()[1]), delta=dr.WATCH_TOLERANCE)


class StateLockWaitTests(unittest.TestCase):
    def test_a_waiter_outlasts_the_reads_a_launch_may_hold_the_lock_over(self):
        one = (len(db.READ_RETRIES) + 1) * db.CHILD_TIMEOUT + sum(db.READ_RETRIES)
        self.assertGreaterEqual(dr.STATE_LOCK_SECONDS, 8 * one)


class OwnSessionTests(InRoot):
    """An executor in a session of its own, which ends with the `run` that waits on it."""

    CODE = """import subprocess, sys
import dispatch_run as dr
child = subprocess.Popen([sys.executable, "-P", "-c", "import time; time.sleep(60)"], **dr.OWN_SESSION)
print(child.pid, flush=True)
with dr._ended_with_run(child):
    child.wait()
"""

    @unittest.skipUnless(os.name == "posix", "Windows has no process group a signal reaches")
    def test_the_executor_leads_its_own_group_and_ends_with_the_run(self):
        run = subprocess.Popen(
            [sys.executable, "-P", "-c", self.CODE],
            stdout=subprocess.PIPE,
            encoding="utf-8",
            env={**os.environ, "PYTHONPATH": str(Path(dr.__file__).resolve().parent)})
        self.addCleanup(run.stdout.close)
        self.addCleanup(run.kill)
        pid = int(run.stdout.readline())
        self.assertEqual(pid, os.getpgid(pid))
        time.sleep(0.5)
        run.send_signal(signal.SIGTERM)
        self.assertEqual(128 + signal.SIGTERM, run.wait(20))
        until = time.monotonic() + 10
        while dr.alive(pid) and time.monotonic() < until:
            time.sleep(0.05)
        self.assertFalse(dr.alive(pid))

    def test_the_executor_is_started_so_and_left_alone_once_it_ended(self):
        make_worktree(WORKTREE)
        started, real = [], dr.subprocess.Popen

        def popen(argv, **kwargs):
            started.append(kwargs)
            return real(argv, **kwargs)
        with mock.patch.object(dr.subprocess, "Popen", popen):
            run_fake_claude()
        launched = [kwargs for kwargs in started if "cwd" in kwargs and kwargs.get("stdin") == subprocess.PIPE]
        self.assertEqual([os.name != "nt"], [kwargs.get("start_new_session", False) for kwargs in launched])


if __name__ == "__main__":
    unittest.main()
