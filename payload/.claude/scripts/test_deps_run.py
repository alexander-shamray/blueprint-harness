"""deps_run.py: how a Dependabot night sorts a pull request, what it does about it, and what it leaves written."""

import contextlib
import io
import json
import os
import re
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import deps_run as deps
import dispatch_board as db
import dispatch_run as dr
from review_helpers import SCRIPTS, temp_root
from test_awake import FakeKernel32

NOW = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc)
RUN = "20261204-010000"

OID = "a" * 40
OTHER = "b" * 40
GATES, SITE = ".github/workflows/gates.yml", ".github/workflows/setup-site.yml"
HARNESS_ISSUES = "https://github.com/alexander-shamray/blueprint-harness/issues/"


def pr(
    number=7,
    title="Bump x from 1 to 2",
    oid=OID,
    checks=(("build", "success"),),
    state="CLEAN",
    mergeable="MERGEABLE",
    cross=False,
    opened="2020-01-01T00:00:00Z"
):
    return {
        "number": number,
        "title": title,
        "headRefName": f"dependabot/x-{number}",
        "headRefOid": oid,
        "createdAt": opened,
        "isCrossRepository": cross,
        "mergeable": mergeable,
        "mergeStateStatus": state,
        "checks": [{"name": name, "state": word} for name, word in checks]}


def sort(row, main=None, rerun=(), main_red=False):
    return deps.classify_pr(row, main or {}, set(rerun), set(), main_red)


class APullRequestIsSortedByItsChecksFirst(unittest.TestCase):

    def test_a_failed_check_not_yet_rerun_is_red_first(self):
        self.assertEqual("red-first", sort(pr(checks=(("build", "failure"),))))

    def test_a_rerun_head_on_a_red_main_is_red_main(self):
        self.assertEqual("red-main", sort(pr(checks=(("build", "failure"),)), rerun=[OID], main_red=True))

    def test_a_rerun_head_whose_every_failure_fails_on_main_is_red_main(self):
        row = pr(checks=(("build", "failure"), ("lint", "timed_out"), ("docs", "success")))
        self.assertEqual("red-main", sort(row, {"build": "failure", "lint": "cancelled"}, [OID]))

    def test_a_rerun_head_with_one_failure_green_or_absent_on_main_is_red(self):
        row = pr(checks=(("build", "failure"), ("lint", "failure")))
        for main in ({"build": "failure", "lint": "success"}, {"build": "failure"}, {}):
            with self.subTest(main=main):
                self.assertEqual("red", sort(row, main, [OID]))

    def test_a_rerun_head_whose_failure_is_unsettled_on_main_waits(self):
        # Not failed on `main` is not green there: a check still running after a merge may yet fail.
        row = pr(checks=(("build", "failure"), ("lint", "failure")))
        for main in ({"build": "pending", "lint": "failure"}, {"build": "pending"}, {"build": "surprise"}):
            with self.subTest(main=main):
                self.assertEqual("pending", sort(row, main, [OID]))

    def test_a_rerun_of_another_head_does_not_count(self):
        self.assertEqual("red-first", sort(pr(checks=(("build", "failure"),)), rerun=[OTHER]))

    def test_a_failed_check_outranks_pending(self):
        self.assertEqual("red-first", sort(pr(checks=(("build", "failure"), ("lint", "pending")))))

    def test_dirty_with_a_failed_check_is_red_first_not_stale(self):
        self.assertEqual("red-first", sort(pr(checks=(("build", "failure"),), state="DIRTY", mergeable="CONFLICTING")))

    def test_each_failed_state_is_failed(self):
        for word in sorted(deps.FAILED_STATES):
            with self.subTest(state=word):
                self.assertEqual("red-first", sort(pr(checks=(("build", "success"), ("lint", word)))))
                self.assertEqual(["lint"], deps.failed_checks(pr(checks=(("build", "success"), ("lint", word)))))

    def test_a_pending_check_is_pending_whatever_the_merge_state(self):
        for state in ("CLEAN", "BLOCKED", "DIRTY", "BEHIND", "UNSTABLE"):
            with self.subTest(state=state):
                self.assertEqual("pending", sort(pr(checks=(("build", "success"), ("lint", "pending")), state=state)))

    def test_an_unknown_mergeability_is_pending(self):
        self.assertEqual("pending", sort(pr(mergeable="UNKNOWN")))
        self.assertEqual("pending", sort(pr(state="UNKNOWN")))

    def test_dirty_or_behind_with_nothing_failed_is_stale(self):
        self.assertEqual("stale", sort(pr(state="DIRTY", mergeable="CONFLICTING")))
        self.assertEqual("stale", sort(pr(state="BEHIND")))

    def test_clean_with_every_check_settled_and_one_succeeded_is_green(self):
        self.assertEqual("green", sort(pr()))
        self.assertEqual("green", sort(pr(checks=(("build", "success"), ("e2e", "skipped"), ("lint", "neutral")))))

    def test_skipped_and_neutral_alone_are_not_green(self):
        # The merge helper asks for one success, so a night that called this green would be refused every pass.
        self.assertEqual("blocked", sort(pr(checks=(("e2e", "skipped"), ("lint", "neutral")))))

    def test_clean_with_no_checks_at_all_is_pending(self):
        self.assertEqual("pending", sort(pr(checks=())))

    def test_blocked_with_no_checks_at_all_is_pending(self):
        # What GitHub calls a head whose required checks have not started.
        self.assertEqual("pending", sort(pr(checks=(), state="BLOCKED")))

    def test_any_other_merge_state_is_blocked(self):
        for state in ("BLOCKED", "UNSTABLE", "HAS_HOOKS", "DRAFT", "SOMETHING_NEW"):
            with self.subTest(state=state):
                self.assertEqual("blocked", sort(pr(state=state)))

    def test_a_conflict_github_has_not_yet_called_dirty_is_not_green(self):
        self.assertEqual("stale", sort(pr(mergeable="CONFLICTING")))

    def test_a_state_outside_the_vocabulary_is_never_green(self):
        self.assertEqual("pending", sort(pr(checks=(("build", "success"), ("lint", "surprise")))))

    def test_the_two_sets_are_the_read_helpers_vocabulary(self):
        self.assertEqual({"success", "skipped", "neutral"}, deps.GREEN_STATES)
        self.assertEqual(
            {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale", "error"},
            deps.FAILED_STATES)


class EachStateHasOneAction(unittest.TestCase):

    def test_the_action_table(self):
        table = {
            "green": "merge",
            "red-first": "rerun",
            "red": "repair",
            "red-main": "report",
            "blocked": "report",
            "pending": "wait",
            "foreign": "report",
            "held": "prepare",
            "managed": "hand",
            "untold": "wait",
            "young": "later"}
        for state, action in table.items():
            with self.subTest(state=state):
                self.assertEqual(action, deps.action_for(state, pr(), set()))

    def test_a_stale_head_is_asked_and_one_already_asked_waits(self):
        self.assertEqual("rebase", deps.action_for("stale", pr(), {OTHER}))
        self.assertEqual("wait", deps.action_for("stale", pr(), {OID}))

    def test_a_state_nobody_named_is_reported(self):
        self.assertEqual("report", deps.action_for("surprise", pr(), set()))


class ACauseIsTheBumpWithoutItsDirectory(unittest.TestCase):
    CASES = {
        "chore(deps): Bump dotnet/aspnet from `c8dd08a` to `34effe1` in "
        "/src/Services/Ordering/Ordering.Api": "bump dotnet/aspnet from `c8dd08a` to `34effe1`",
        "chore: Bump Microsoft.OpenApi from 2.13.1 to 3.11.1": "bump microsoft.openapi from 2.13.1 to 3.11.1",
        "chore(deps-dev): bump eslint from 10.14.0 to 10.16.0 in /src/Admin.Web":
            "bump eslint from 10.14.0 to 10.16.0",
        "build(deps): bump the nuget group with 3 updates": "bump the nuget group with 3 updates",
        "Bump x from 1 to 2": "bump x from 1 to 2",
        "build(deps): bump the nuget group in /src/Api with 3 updates": "bump the nuget group with 3 updates",
        "  chore(deps)!:   Bump  y   from 1 to 2  ": "bump y from 1 to 2",
    }

    def test_each_title_s_cause(self):
        for title, cause in self.CASES.items():
            with self.subTest(title=title):
                self.assertEqual(cause, deps.cause_of(title))

    def test_two_directories_of_one_bump_share_a_cause(self):
        one = deps.cause_of("chore(deps): Bump dotnet/aspnet from `c8dd08a` to `34effe1` in /src/Services/Ordering")
        two = deps.cause_of("chore(deps): Bump dotnet/aspnet from `c8dd08a` to `34effe1` in /src/Services/Basket")
        self.assertEqual(one, two)

    def test_another_version_is_another_cause(self):
        self.assertNotEqual(deps.cause_of("Bump x from 1 to 2"), deps.cause_of("Bump x from 1 to 3"))

    def test_a_group_s_cause_carries_its_branch_s_update_set(self):
        title = "build(deps): bump the nuget group in /src/Api with 3 updates"
        cause = deps.cause_of(title, "dependabot/nuget/src/Api/nuget-1a2b3c4d5e")
        self.assertEqual("bump the nuget group set 1a2b3c4d5e with 3 updates", cause)
        # Another update set of the same size is another cause; the same set in another directory is not.
        self.assertNotEqual(cause, deps.cause_of(title, "dependabot/nuget/src/Api/nuget-9f8e7d6c5b"))
        self.assertEqual(
            cause,
            deps.cause_of(title.replace("/src/Api", "/src/Web"), "dependabot/nuget/src/Web/nuget-1a2b3c4d5e"))

    def test_a_single_bump_s_cause_ignores_its_branch(self):
        self.assertEqual("bump x from 1 to 2", deps.cause_of("Bump x from 1 to 2", "dependabot/pip/x-2"))


class TheFailedChecksOfAPullRequest(unittest.TestCase):

    def test_they_are_named_once_each_in_order(self):
        row = pr(checks=(("lint", "failure"), ("build", "success"), ("build", "cancelled"), ("lint", "failure")))
        self.assertEqual(["build", "lint"], deps.failed_checks(row))

    def test_a_green_pull_request_has_none(self):
        self.assertEqual([], deps.failed_checks(pr()))


class InRoot(unittest.TestCase):

    def setUp(self):
        self.root = Path(temp_root(self))

    def state(self, run=RUN):
        return dr.load_state(dr.run_dir(self.root, run))


def cli(argv, **seams):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = deps.main(argv, **seams)
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue()


class ANightIsItsOwnKindOfRun(InRoot):

    def test_a_night_s_state_says_deps(self):
        self.assertEqual(RUN, deps.start_night(self.root, 2, NOW))
        state = self.state()
        self.assertEqual(("deps", 2, "en", False), (state["kind"], state["pairs"], state["lang"], state["berserk"]))
        self.assertEqual({"asked": [], "rerun": [], "seen": {}, "events": []}, state["deps"])

    def test_no_save_leaves_a_night_without_its_kind(self):
        # A state saved without `kind` is one `open_run` takes as /dispatch's, crash or not before the next save.
        with mock.patch.object(dr, "save_state", wraps=dr.save_state) as save:
            deps.start_night(self.root, 2, NOW)
        self.assertTrue(save.call_args_list)
        for call in save.call_args_list:
            self.assertEqual(
                ("deps", {"asked": [], "rerun": [], "seen": {}, "events": []}),
                (call.args[1].get("kind"), call.args[1].get("deps")))

    def test_an_unreported_deps_run_is_found_and_a_reported_one_is_not(self):
        self.assertIsNone(deps.open_deps_run(self.root))
        deps.start_night(self.root, 2, NOW)
        later = deps.start_night(self.root, 2, NOW.replace(hour=2))
        self.assertEqual(later, deps.open_deps_run(self.root))
        (dr.run_dir(self.root, later) / "report.md").write_text("done", encoding="utf-8")
        self.assertEqual(RUN, deps.open_deps_run(self.root))
        (dr.run_dir(self.root, RUN) / "report.md").write_text("done", encoding="utf-8")
        self.assertIsNone(deps.open_deps_run(self.root))

    def test_a_dispatch_run_is_not_a_deps_run(self):
        dr.new_run(self.root, 2, "en", NOW)
        self.assertIsNone(deps.open_deps_run(self.root))
        self.assertEqual(RUN, deps.dispatch_open(self.root, self.root / "todo.md"))

    def test_a_state_that_cannot_be_read_is_not_a_deps_run(self):
        directory = self.root / "artifacts" / "dispatch" / RUN
        directory.mkdir(parents=True)
        (directory / "state.json").write_text("{", encoding="utf-8")
        self.assertIsNone(deps.open_deps_run(self.root))

    def test_a_night_is_not_an_open_dispatch_run(self):
        deps.start_night(self.root, 2, NOW)
        self.assertIsNone(deps.dispatch_open(self.root, self.root / "todo.md"))


class ThePreflight(unittest.TestCase):

    def test_preflight_names_each_tool_that_fails(self):
        asked = []

        def run_command(argv, codes):
            asked.append(argv)
            return codes[argv[0]]
        self.assertEqual([], deps.preflight(lambda argv: run_command(argv, {"gh": 0, "claude": 0})))
        self.assertEqual([["gh", "auth", "status"], ["claude", "--version"]], asked)
        problems = deps.preflight(lambda argv: run_command(argv, {"gh": 1, "claude": 0}))
        self.assertEqual(["`gh auth status` exited 1: gh is not signed in"], problems)
        problems = deps.preflight(lambda argv: run_command(argv, {"gh": 4, "claude": 127}))
        self.assertEqual(2, len(problems))
        self.assertIn("`claude --version` exited 127", problems[1])

    def test_a_tool_that_is_not_there_is_a_problem_not_a_crash(self):
        def missing(argv):
            raise db.Refusal(f"no {argv[0]} on PATH")
        self.assertEqual(
            ["`gh auth status`: no gh on PATH", "`claude --version`: no claude on PATH"],
            deps.preflight(missing))


class TheChain(unittest.TestCase):

    def test_chain_runs_each_checkout_in_order_and_past_a_failure(self):
        ran, kernel32 = [], FakeKernel32()

        def run_child(checkout):
            self.assertEqual([0x80000001], kernel32.asked, "a night ran outside the power request")
            ran.append(checkout)
            return {"admin": 0, "frontend": 3, "backend": 1}[checkout]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(3, deps.chain(["admin", "frontend", "backend"], run_child, kernel32))
        self.assertEqual(["admin", "frontend", "backend"], ran)
        self.assertEqual(["admin: exit 0", "frontend: exit 3", "backend: exit 1"], out.getvalue().splitlines())
        self.assertEqual([0x80000001, 0x80000000], kernel32.asked)

    def test_a_night_a_signal_ended_is_no_success(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(137, deps.chain(["killed", "here"], {"killed": -9, "here": 0}.get, FakeKernel32()))

    def test_a_child_that_cannot_start_is_an_exit_and_the_chain_goes_on(self):
        def run_child(checkout):
            if checkout == "gone":
                raise OSError("no such directory")
            return 0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(2, deps.chain(["gone", "here"], run_child, FakeKernel32()))
        self.assertEqual(["gone: exit 2 (no such directory)", "here: exit 0"], out.getvalue().splitlines())

    def test_each_checkout_names_the_chain_from_before_its_first_night_to_after_its_last(self):
        # A night records its pid only after its preflight, so between two nights only this says the chain runs.
        root = Path(temp_root(self))
        checkouts = [str(root / name) for name in ("admin", "backend")]
        for checkout in checkouts:
            Path(checkout).mkdir()
        seen = []

        def run_child(checkout):
            seen.append([json.loads((Path(each) / deps.CHAIN).read_text(encoding="utf-8"))["pid"]
                         for each in checkouts])
            if checkout.endswith("backend"):
                raise OSError("the night failed to start")
            return 0
        with contextlib.redirect_stdout(io.StringIO()):
            deps.chain([*checkouts, str(root / "gone")], run_child, FakeKernel32())
        self.assertEqual([[os.getpid()] * 2] * 3, seen)
        self.assertEqual(
            [False, False, False],
            [(Path(each) / deps.CHAIN).exists()
             for each in [*checkouts, root / "gone"]])
        self.assertFalse((root / "gone").exists(), "the chain made a checkout that is not there")

    def test_a_chain_leaves_the_mark_a_later_chain_wrote_over_its_own(self):
        root = Path(temp_root(self))
        later = json.dumps({"pid": 1, "at": 0})

        def run_child(checkout):
            (root / deps.CHAIN).write_text(later, encoding="utf-8")
            return 0
        with contextlib.redirect_stdout(io.StringIO()):
            deps.chain([str(root)], run_child, FakeKernel32())
        self.assertEqual(later, (root / deps.CHAIN).read_text(encoding="utf-8"))

    def test_the_command_line_hands_chain_its_checkouts(self):
        ran = []
        code, _ = cli(
            ["chain", "a", "b"],
            run_child=lambda checkout, until: ran.append((checkout, until)) or 0,
            clock=lambda: NOW,
            kernel32=FakeKernel32())
        self.assertEqual((0, [("a", NOW.replace(hour=6)), ("b", NOW.replace(hour=6))]), (code, ran))

    def test_every_night_of_a_chain_ends_at_the_one_cutoff_the_chain_worked_out(self):
        # A child started after the cutoff must not read it as tomorrow's and run through the owner's day.
        now, ran = [NOW], []

        def run_child(checkout, until):
            ran.append(until)
            now[0] = until + timedelta(seconds=5)
            return 0
        cli(
            ["chain", "--cutoff", "05:30", "a", "b"],
            run_child=run_child,
            clock=lambda: now[0],
            kernel32=FakeKernel32())
        self.assertEqual([NOW.replace(hour=5, minute=30)] * 2, ran)

    def test_a_chain_s_cutoff_that_is_not_hh_mm_exits_2(self):
        code, printed = cli(["chain", "--cutoff", "late", "a"], run_child=lambda checkout, until: 0)
        self.assertEqual(2, code, printed)

    def test_a_chain_hands_its_pairs_to_each_night(self):
        until = NOW.replace(hour=6)
        self.assertEqual(["--until", until.isoformat(), "--pairs", "3"], deps.night_argv(until, 3)[-4:])
        handed = []
        with mock.patch.object(deps, "_night_child", lambda checkout, end, pairs: handed.append(pairs) or 0):
            code, printed = cli(["chain", "--pairs", "3", "a", "b"], clock=lambda: NOW, kernel32=FakeKernel32())
        self.assertEqual((0, [3, 3]), (code, handed), printed)

    def test_a_chain_s_pairs_outside_one_to_four_exit_2(self):
        code, printed = cli(["chain", "--pairs", "5", "a"], run_child=lambda checkout, until: 0)
        self.assertEqual(2, code, printed)

    def test_the_child_is_handed_the_end_as_a_moment_not_a_time_of_day(self):
        until = NOW.replace(hour=6)
        self.assertEqual(["night", "--until", until.isoformat()], deps.night_argv(until)[-3:])


class TheCommandLine(InRoot):

    def test_a_cutoff_that_is_not_hh_mm_exits_2(self):
        for cutoff in ("6", "6:00", "24:00", "06:60", "0600", "06:00:00", "soon"):
            with self.subTest(cutoff=cutoff):
                code, printed = cli(["night", "--cutoff", cutoff], root=self.root)
                self.assertEqual(2, code, printed)
                self.assertIn("--cutoff", printed)
        self.assertFalse((self.root / "artifacts").exists())

    def test_pairs_outside_1_to_4_exits_2(self):
        for pairs in ("0", "5", "two"):
            with self.subTest(pairs=pairs):
                code, printed = cli(["night", "--pairs", pairs], root=self.root)
                self.assertEqual(2, code, printed)
                self.assertIn("--pairs", printed)
        self.assertFalse((self.root / "artifacts").exists())

    def test_the_command_line_names_no_other_checkout(self):
        # The grant auto-approves the line, so a root or a script directory given on it would run another tree's code.
        code, printed = cli(["night", "--root", str(self.root)], root=self.root)
        self.assertEqual(2, code, printed)
        self.assertFalse((self.root / "artifacts").exists())

    def test_a_cutoff_already_past_is_that_time_tomorrow(self):
        start = datetime(2026, 12, 4, 1, 0)
        self.assertEqual(datetime(2026, 12, 4, 6, 0), deps.cutoff_after(start, "06:00"))
        self.assertEqual(datetime(2026, 12, 5, 0, 30), deps.cutoff_after(start, "00:30"))
        self.assertEqual(datetime(2026, 12, 5, 1, 0), deps.cutoff_after(start, "01:00"))

    @unittest.skipUnless(hasattr(time, "tzset"), "Windows takes its zone from the system alone")
    def test_a_cutoff_past_a_clock_change_is_that_time_by_the_new_offset(self):
        self.addCleanup(time.tzset)
        with mock.patch.dict(os.environ, {"TZ": "CET-1CEST,M3.5.0,M10.5.0/3"}):
            time.tzset()
            end = deps.cutoff_after(datetime(2026, 10, 24, 23, 0).astimezone(), "06:00")
        self.assertEqual("2026-10-25T06:00:00+01:00", end.isoformat())


class FakeTools:
    """What a pass asks of GitHub, answered from a script: each `list_prs` takes the next listing, the last again."""

    def __init__(self, *listings, red=(), main=None, hold=()):
        self.listings, self.red, self.main, self.held = list(listings), list(red), main or {}, hold
        self.log, self.writes, self.owns, self.results = [], [], {}, {}
        self.files, self.filed, self.reads = {}, [], []
        self.in_payload, self.compared = {}, []
        # What `main` turns to once a pull request merges, by its number: its open red issues and its checks.
        self.turns = {}

    def hold(self):
        if isinstance(self.held, BaseException):
            raise self.held
        return self.held

    def managed(self):
        return frozenset({GATES, SITE})

    def changed(self, number):
        self.reads.append(number)
        found = self.files.get(number, ["src/Api/Api.csproj"])
        if isinstance(found, BaseException):
            raise found
        return found

    def carried(self, number):
        self.compared.append(number)
        found = self.in_payload.get(number, False)
        if isinstance(found, BaseException):
            raise found
        return found

    def repo(self):
        return "acme/widgets"

    def file_in_harness(self, text):
        self.filed.append(text)
        return self.results.get("file", (0, f"{HARNESS_ISSUES}77"))

    def hand(self, number, oid, issue):
        self.writes.append(("hand", number, oid, issue))
        return self.results.get(("hand", number), (0, ""))

    def list_prs(self):
        self.log.append("list")
        listing = self.listings.pop(0) if len(self.listings) > 1 else self.listings[0]
        if isinstance(listing, BaseException):
            raise listing
        return listing

    def main_checks(self):
        self.log.append("main-checks")
        return self.main

    def main_red(self):
        if isinstance(self.red, BaseException):
            raise self.red
        return self.red

    def own(self, number, oid):
        self.log.append("own")
        return self.owns.get(number, (0, ""))

    def _write(self, kind, number, oid):
        self.log.append(kind)
        self.writes.append((kind, number, oid))
        return self.results.get((kind, number), (0, ""))

    def merge(self, number, oid):
        self.red, self.main = self.turns.get(number, (self.red, self.main))
        return self._write("merge", number, oid)

    def rebase(self, number, oid):
        return self._write("rebase", number, oid)

    def rerun(self, number, oid):
        return self._write("rerun", number, oid)


def night_state():
    return {"deps": {"asked": [], "rerun": [], "seen": {}, "events": []}}


def red(number=7, oid=OID, **more):
    return pr(number, oid=oid, checks=(("build", "failure"),), **more)


def stale(number=7, oid=OID):
    return pr(number, oid=oid, state="BEHIND")


def facts(events):
    return [(event["pr"], event["action"], event["outcome"]) for event in events]


class OnePass(unittest.TestCase):

    def go(self, tools, dry=False, halted=None):
        if not hasattr(self, "state"):
            self.state = night_state()
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.changed = deps.one_pass(self.state, tools, deps.no_repair, dry, halted)
        self.printed = printed.getvalue()
        return self.state["deps"]["events"]

    def test_a_green_pull_request_is_merged_with_its_listed_oid(self):
        tools = FakeTools([pr(7, oid=OTHER)])
        events = self.go(tools)
        self.assertEqual([("merge", 7, OTHER)], tools.writes)
        self.assertEqual(
            [{
                "pr": 7,
                "title": "Bump x from 1 to 2",
                "oid": OTHER,
                "state": "green",
                "action": "merge",
                "outcome": "merged"}],
            events)
        self.assertTrue(self.changed)
        self.assertEqual({"7": "Bump x from 1 to 2"}, self.state["deps"]["seen"])

    def test_merges_are_serial_with_a_fresh_list_between(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8, oid=OTHER)])
        self.go(tools)
        self.assertEqual(["list", "own", "merge", "list", "own", "merge"], tools.log)
        # The second merge names the head the fresh list gave, not the one the first list did.
        self.assertEqual([("merge", 7, OID), ("merge", 8, OTHER)], tools.writes)

    def settle(self, tools, halted=None):
        self.slept = []
        self.state = night_state()
        with contextlib.redirect_stdout(io.StringIO()):
            deps.one_pass(self.state, tools, deps.no_repair, False, halted, sleep=self.slept.append)
        return self.state["deps"]["events"]

    def test_a_green_head_github_is_still_recomputing_after_a_merge_merges_in_the_same_pass(self):
        unknown = pr(8, mergeable="UNKNOWN", state="UNKNOWN")
        tools = FakeTools([pr(7), pr(8)], [unknown], [pr(8)])
        events = self.settle(tools)
        self.assertEqual([("merge", 7, OID), ("merge", 8, OID)], tools.writes)
        self.assertEqual(["list", "own", "merge", "list", "list", "own", "merge"], tools.log)
        self.assertEqual([deps.SETTLE_STEP], self.slept)
        self.assertEqual([(7, "merge", "merged"), (8, "merge", "merged")], facts(events))

    def test_the_wait_for_mergeability_is_bounded_and_then_left_to_the_next_pass(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8, mergeable="UNKNOWN", state="UNKNOWN")])
        events = self.settle(tools)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertEqual(deps.SETTLE_SECONDS, sum(self.slept))
        self.assertEqual(
            [(7, "merge", "merged"), (8, "wait", "its checks or its mergeability are not settled")],
            facts(events))

    def test_a_head_whose_checks_still_run_is_not_waited_for(self):
        running = pr(8, checks=(("build", "success"), ("lint", "pending")), mergeable="UNKNOWN", state="UNKNOWN")
        tools = FakeTools([pr(7), pr(8)], [running])
        self.settle(tools)
        self.assertEqual([], self.slept)
        self.assertEqual([("merge", 7, OID)], tools.writes)

    def test_a_refused_merge_waits_for_no_mergeability(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8, mergeable="UNKNOWN", state="UNKNOWN")])
        tools.results[("merge", 7)] = (3, "head moved")
        self.settle(tools)
        self.assertEqual([], self.slept)

    def test_a_night_ending_during_the_wait_stops_it(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8, mergeable="UNKNOWN", state="UNKNOWN")])
        self.settle(tools, halted=lambda: bool(tools.writes))
        self.assertEqual([], self.slept)
        self.assertEqual([("merge", 7, OID)], tools.writes)

    def test_a_merge_that_made_the_next_one_stale_asks_for_its_rebase_instead(self):
        tools = FakeTools([pr(7), pr(8)], [stale(8)])
        self.go(tools)
        self.assertEqual([("merge", 7, OID), ("rebase", 8, OID)], tools.writes)

    def test_a_foreign_pull_request_is_never_written_to(self):
        tools = FakeTools([pr(7)])
        tools.owns[7] = (3, "foreign: commit abc was made by dev@example.com noreply@github.com")
        self.go(tools)
        events = self.go(tools)
        self.assertEqual([], tools.writes)
        self.assertEqual(
            [(7, "report", "foreign: commit abc was made by dev@example.com noreply@github.com")],
            facts(events))
        self.assertFalse(self.changed)

    def test_a_fork_s_row_is_reported_without_a_read(self):
        tools = FakeTools([pr(7, cross=True)])
        events = self.go(tools)
        self.assertEqual(["list"], tools.log)
        self.assertEqual([(7, "report", "foreign: the head is in another repository")], facts(events))

    def test_a_held_pull_request_is_prepared_and_never_written_to(self):
        # Green, red, red after its rerun and stale alike: each would otherwise merge, rerun, repair or rebase.
        rows = [
            pr(7, title="Bump MassTransit from 8.1.0 to 9.0.0"),
            red(8, title="chore(deps): bump masstransit.rabbitmq from 8 to 9"),
            stale(9),
            pr(10),
            red(11, oid=OTHER, title="Bump MassTransit.Abstractions from 8 to 9")]
        rows[2]["title"] = "Bump the nuget group with 3 updates"
        tools = FakeTools(rows, hold=("MassTransit*", "nuget"))
        repaired = []

        class Repair(deps.NoRepair):
            def __call__(self, run_pass, reds):
                repaired.extend(reds)
        self.state = night_state()
        self.state["deps"]["rerun"] = [OID]
        with contextlib.redirect_stdout(io.StringIO()):
            deps.one_pass(self.state, tools, Repair(), False)
        events = self.state["deps"]["events"]
        self.assertEqual([("merge", 10, OID)], tools.writes)
        self.assertEqual([], repaired)
        self.assertEqual(
            [
                (7, "report", "held: MassTransit* is on this repository's deps_hold, so a person lands it"),
                (8, "report", "held: MassTransit* is on this repository's deps_hold, so a person lands it"),
                (9, "report", "held: nuget is on this repository's deps_hold, so a person lands it"),
                (10, "merge", "merged"),
                (11, "report", "held: MassTransit* is on this repository's deps_hold, so a person lands it")],
            sorted(facts(events)))

    def test_a_held_pull_request_is_held_in_a_dry_run_too(self):
        self.go(FakeTools([pr(7, title="Bump left-pad from 1 to 2")], hold=("left-pad",)), dry=True)
        self.assertEqual("#7 held -> prepare  Bump left-pad from 1 to 2\n", self.printed)

    def test_a_hold_that_cannot_be_read_merges_nothing(self):
        tools = FakeTools([pr(7)], hold=deps.Unread("could not read .harness/config.json: no such file"))
        events = self.go(tools)
        self.assertEqual([], tools.writes)
        self.assertEqual([(None, "report", "could not read .harness/config.json: no such file")], facts(events))

    def test_a_bump_of_managed_files_alone_is_handed_to_the_harness_and_never_repaired(self):
        # Red, red after its rerun, stale, green and held alike: each would otherwise be rerun, repaired, rebased,
        # merged or prepared here, where the drift gate refuses the bump for good.
        title = "chore: bump actions/upload-pages-artifact from 5.0.0 to 5.0.1"
        rows = [
            red(7, title=title),
            red(8, oid=OTHER, title=title),
            {**stale(9), "headRefOid": "c" * 40},
            pr(10, oid="d" * 40),
            pr(11, oid="e" * 40, title="Bump left-pad from 1 to 2")]
        tools = FakeTools(rows, hold=("left-pad",))
        tools.files = {7: [SITE], 8: [GATES, SITE], 9: [GATES], 10: [GATES], 11: [GATES]}
        self.state = night_state()
        self.state["deps"]["rerun"] = [OTHER]
        repaired = []

        class Repair(deps.NoRepair):
            def __call__(self, run_pass, reds):
                repaired.extend(reds)

            prepare = __call__
        with contextlib.redirect_stdout(io.StringIO()):
            deps.one_pass(self.state, tools, Repair(), False)
        self.assertEqual(
            [("hand", number, row["headRefOid"], 77) for number, row in zip(range(7, 12), rows)],
            sorted(tools.writes))
        self.assertEqual([], repaired)
        for event in self.state["deps"]["events"]:
            self.assertEqual(
                ("managed", "hand", "handed to blueprint-harness#77"),
                (event["state"], event["action"], event["outcome"]))
        # One bump is one issue, whichever pull requests raise it.
        self.assertEqual(3, len(tools.filed))
        self.assertEqual(
            "Dependabot managed: bump actions/upload-pages-artifact from 5.0.0 to 5.0.1",
            tools.filed[0].splitlines()[0])
        self.assertIn("- acme/widgets#7\n- acme/widgets#8\n", tools.filed[0])
        self.assertEqual(deps.ROUTE, tools.filed[0].splitlines()[-1])

    def test_a_bump_that_also_changes_a_file_of_the_target_s_own_is_sorted_as_any_other(self):
        tools = FakeTools([red(7)])
        tools.files = {7: [GATES, ".github/workflows/ci.yml"]}
        self.go(tools)
        self.assertEqual([("rerun", 7, OID)], tools.writes)
        self.assertEqual([], tools.filed)

    def test_the_files_are_read_once_a_head(self):
        tools = FakeTools([pr(7, checks=(("build", "pending"),))])
        self.go(tools)
        self.go(tools)
        self.assertEqual([7], tools.reads)

    def test_a_bump_whose_files_cannot_be_read_waits_and_the_pass_goes_on(self):
        tools = FakeTools([red(7), pr(8, oid=OTHER)])
        tools.files = {7: deps.Unread("no answer")}
        events = self.go(tools)
        self.assertEqual([("merge", 8, OTHER)], tools.writes)
        self.assertIn((7, "wait", "the files it changes could not be read: no answer"), facts(events))

    def test_a_managed_bump_that_is_not_wholly_dependabot_s_is_not_handed(self):
        tools = FakeTools([red(7)])
        tools.files, tools.owns[7] = {7: [SITE]}, (3, "foreign: commit x was made by someone")
        self.assertEqual([(7, "report", "foreign: commit x was made by someone")], facts(self.go(tools)))
        self.assertEqual(([], []), (tools.writes, tools.filed))

    def test_a_filing_that_failed_closes_nothing(self):
        for answer in ((3, "cannot search the harness's open issues"), (0, "https://github.com/x/y/issues/3")):
            with self.subTest(answer=answer):
                self.state = night_state()
                tools = FakeTools([red(7)])
                tools.files, tools.results["file"] = {7: [SITE]}, answer
                events = self.go(tools)
                self.assertEqual([], tools.writes)
                self.assertEqual("report", events[-1]["action"])
                self.assertIn("not handed to blueprint-harness", events[-1]["outcome"])

    def test_a_close_that_failed_is_reported_and_not_tried_again_on_that_head(self):
        tools = FakeTools([red(7)])
        tools.files, tools.results[("hand", 7)] = {7: [SITE]}, (1, "HTTP 502")
        self.go(tools)
        events = self.go(tools)
        self.assertEqual(1, len(tools.writes))
        self.assertEqual([(7, "report", "hand failed (exit 1): HTTP 502")], facts(events))
        self.assertEqual("Needs a human", deps.section_of(events))

    def test_a_bump_the_payload_already_carries_is_reported_and_neither_filed_nor_closed(self):
        tools = FakeTools([red(7)])
        tools.files, tools.in_payload = {7: [SITE]}, {7: True}
        self.go(tools)
        events = self.go(tools)
        self.assertEqual(([], []), (tools.writes, tools.filed))
        self.assertEqual([(7, "later", deps.CARRIED)], facts(events))
        self.assertEqual("Still waiting", deps.section_of(events))
        # Once a head, as its files are.
        self.assertEqual([7], tools.compared)

    def test_a_dry_run_says_a_carried_bump_is_not_handed(self):
        tools = FakeTools([red(7)])
        tools.files, tools.in_payload = {7: [SITE]}, {7: True}
        self.go(tools, dry=True)
        self.assertEqual("#7 managed -> later  Bump x from 1 to 2\n", self.printed)
        self.assertEqual(([], []), (tools.writes, tools.filed))

    def test_only_the_rows_the_payload_lacks_are_filed(self):
        tools = FakeTools([red(7), red(8, oid=OTHER)])
        tools.files, tools.in_payload = {7: [SITE], 8: [SITE]}, {7: True}
        self.go(tools)
        self.assertEqual([("hand", 8, OTHER, 77)], tools.writes)
        self.assertNotIn("widgets#7", tools.filed[0])

    def test_a_payload_that_cannot_be_read_files_the_bump_as_before(self):
        tools = FakeTools([red(7)])
        tools.files, tools.in_payload = {7: [SITE]}, {7: deps.Unread("no answer")}
        self.go(tools)
        self.assertEqual([("hand", 7, OID, 77)], tools.writes)

    def test_a_private_target_goes_unnamed_in_the_harness(self):
        class Private(FakeTools):
            def file_in_harness(self, text):
                super().file_in_harness(text)
                return (5, "names a private target") if "acme/widgets" in text \
                    else (0, f"{HARNESS_ISSUES}78#issuecomment-5")
        tools = Private([red(7)])
        tools.files = {7: [SITE]}
        self.go(tools)
        self.assertEqual([("hand", 7, OID, 78)], tools.writes)
        self.assertIn("a private target's pull request", tools.filed[1])
        self.assertNotIn("widgets", tools.filed[1])

    def test_own_that_cannot_say_waits(self):
        tools = FakeTools([pr(7)])
        tools.owns[7] = (2, "cannot say: pull request #7 could not be read")
        events = self.go(tools)
        self.assertEqual([], tools.writes)
        self.assertEqual([(7, "wait", "cannot say: pull request #7 could not be read")], facts(events))

    def test_a_stale_head_is_asked_once(self):
        tools = FakeTools([stale()], [stale()], [stale(oid=OTHER)])
        self.go(tools)
        self.assertTrue(self.changed)
        self.go(tools)
        self.assertFalse(self.changed)
        self.assertEqual([("rebase", 7, OID)], tools.writes)
        self.assertEqual("wait", self.state["deps"]["events"][-1]["action"])
        self.go(tools)
        self.assertEqual([("rebase", 7, OID), ("rebase", 7, OTHER)], tools.writes)
        self.assertEqual([OID, OTHER], self.state["deps"]["asked"])

    def test_a_red_head_is_rerun_once_then_goes_to_repair(self):
        tools = FakeTools([red()], main={"build": "success"})
        self.go(tools)
        self.assertEqual([("rerun", 7, OID)], tools.writes)
        self.assertEqual([OID], self.state["deps"]["rerun"])
        events = self.go(tools)
        self.assertEqual([("rerun", 7, OID)], tools.writes)
        self.assertEqual((7, "report", "red: this pass repairs nothing"), facts(events)[-1])
        self.assertEqual("red", events[-1]["state"])

    def test_a_head_no_run_of_which_can_be_rerun_goes_on_to_its_repair(self):
        repaired = []
        tools = FakeTools([red()], main={"build": "success"})
        tools.results[("rerun", 7)] = (4, "not rerun: run 51 cannot be rerun; This workflow run cannot be retried")
        self.state = night_state()
        for _ in range(2):
            deps.one_pass(self.state, tools, lambda run_pass, reds: repaired.extend(reds), False)
        self.assertEqual([("rerun", 7, OID)], tools.writes)
        self.assertEqual([7], [row["number"] for row in repaired])
        self.assertEqual(
            [(
                7,
                "rerun",
                "no run of this head can be rerun: not rerun: run 51 cannot be rerun; This "
                "workflow run cannot be retried")],
            facts(self.state["deps"]["events"]))

    def test_a_rerun_that_failed_or_was_refused_is_no_rerun(self):
        for code, action, why in (
            (1, "wait", "rerun failed (exit 1): HTTP 502"),
            (3, "report", "rerun refused: HTTP 502")
        ):
            with self.subTest(code=code):
                tools, self.state = FakeTools([red()]), night_state()
                tools.results[("rerun", 7)] = (code, "HTTP 502")
                self.assertEqual([(7, action, why)], facts(self.go(tools)))
                self.assertEqual([], self.state["deps"]["rerun"])

    def test_the_runs_a_rerun_left_are_named_in_its_event(self):
        tools = FakeTools([red()])
        tools.results[("rerun", 7)] = (0, "not rerun: run 51 cannot be rerun")
        self.assertEqual(
            [(7, "rerun", "reran the failed jobs: not rerun: run 51 cannot be rerun")],
            facts(self.go(tools)))

    def test_red_on_a_red_main_is_reported_not_repaired(self):
        repaired = []
        tools = FakeTools([red()], main={"build": "failure"})
        state = night_state()
        state["deps"]["rerun"].append(OID)
        deps.one_pass(state, tools, lambda run_pass, reds: repaired.extend(reds), False)
        self.assertEqual([], repaired)
        event = state["deps"]["events"][-1]
        self.assertEqual(("red-main", "report"), (event["state"], event["action"]))
        self.assertIn("build", event["outcome"])

    def test_red_beside_a_check_still_running_on_main_waits_not_repaired(self):
        repaired = []
        tools = FakeTools([red()], main={"build": "pending"})
        state = night_state()
        state["deps"]["rerun"].append(OID)
        deps.one_pass(state, tools, lambda run_pass, reds: repaired.extend(reds), False)
        self.assertEqual([], repaired)
        event = state["deps"]["events"][-1]
        self.assertEqual(
            ("pending", "wait", "red, and one of its failed checks is not settled on main"),
            (event["state"], event["action"], event["outcome"]))

    def test_an_open_main_is_red_issue_stops_every_merge(self):
        tools = FakeTools([pr(7), stale(8)], red=["main is red: #90 build"])
        events = self.go(tools)
        self.assertEqual([("rebase", 8, OID)], tools.writes)
        self.assertEqual(
            (7, "report", "main is red (main is red: #90 build): nothing merges onto it"),
            facts(events)[0])

    def test_a_main_its_own_merge_turned_red_stops_the_next_merge(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8)])
        tools.turns[7] = (["main is red: #90 build"], {})
        events = self.go(tools)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertEqual(
            [(7, "merge", "merged"), (8, "report", "main is red (main is red: #90 build): nothing merges onto it")],
            facts(events))

    def test_a_merge_gh_called_failed_may_have_landed_so_main_is_read_again(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8)])
        tools.turns[7] = (["main is red: #90 build"], {})
        tools.results[("merge", 7)] = (1, "HTTP 502")
        self.go(tools)
        self.assertEqual([("merge", 7, OID)], tools.writes)

    def test_a_main_unread_after_a_merge_merges_nothing_more(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8)])
        tools.turns[7] = (deps.Unread("main-red-open.sh exited 2"), {})
        events = self.go(tools)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertEqual([(7, "merge", "merged"), (None, "report", "main-red-open.sh exited 2")], facts(events))

    def after_a_merge(self, main, before="build", listed="failure"):
        """What a pass does with a red head already rerun, beside a merge that leaves `main` with these checks."""
        repaired, state = [], night_state()
        state["deps"]["rerun"].append(OTHER)
        first = pr(8, oid=OTHER, checks=(("build", listed),))
        tools = FakeTools([pr(7), first], [red(8, oid=OTHER)], main={before: "success"})
        tools.turns[7] = ([], main)
        deps.one_pass(state, tools, lambda run_pass, reds: repaired.extend(row["number"] for row in reds), False)
        self.assertEqual(2, tools.log.count("main-checks"))
        return repaired, facts(state["deps"]["events"])[1:]

    def test_a_red_head_after_a_merge_waits_for_main_s_new_run_not_repaired(self):
        waits = [(8, "wait", "red, and one of its failed checks is not settled on main")]
        # A check gone from `main` is one the new commit's run has not listed yet.
        for main in ({"build": "pending"}, {"lint": "success"}, {}):
            with self.subTest(main=main):
                self.assertEqual(([], waits), self.after_a_merge(main))

    def test_a_head_whose_rerun_fails_only_after_the_merge_waits_too(self):
        waits = [(8, "wait", "red, and one of its failed checks is not settled on main")]
        self.assertEqual(([], waits), self.after_a_merge({}, listed="pending"))

    def test_a_red_head_after_a_merge_is_judged_by_main_s_new_checks(self):
        self.assertEqual(([8], []), self.after_a_merge({"build": "success"}))
        self.assertEqual(([], [(8, "report", "red on main too: build")]), self.after_a_merge({"build": "failure"}))

    def test_a_failed_check_main_showed_at_neither_reading_is_the_bump_s_own(self):
        self.assertEqual(([8], []), self.after_a_merge({}, before="lint"))

    def test_a_refused_merge_is_read_again_not_retried_blind(self):
        tools = FakeTools([pr(7), pr(8)])
        tools.results[("merge", 7)] = (3, "the head moved: it is bbb, not aaa")
        events = self.go(tools)
        self.assertEqual(["list", "own", "merge", "list", "own", "merge"], tools.log)
        self.assertEqual([("merge", 7, OID), ("merge", 8, OID)], tools.writes)
        self.assertEqual((7, "report", "merge refused: the head moved: it is bbb, not aaa"), facts(events)[0])
        tools.log.clear()
        self.go(tools)
        self.assertEqual("list", tools.log[0])

    def test_a_write_that_failed_waits_and_is_reported_at_the_last_pass_a_head_gets(self):
        for row, action in ((pr(7), "merge"), (stale(), "rebase"), (red(), "rerun")):
            with self.subTest(action=action):
                tools, self.state = FakeTools([row]), night_state()
                tools.results[(action, 7)] = (1, "HTTP 502")
                why = f"{action} failed (exit 1): HTTP 502"
                for _ in range(deps.WRITE_PASSES - 1):
                    self.assertEqual([(7, "wait", why)], facts(self.go(tools)))
                    self.assertFalse(self.changed)
                    self.assertIn("wait", self.state["deps"]["pass"])
                self.assertEqual((7, "report", why), facts(self.go(tools))[-1])

    def test_a_write_the_hourly_limit_refused_waits_however_many_passes(self):
        tools = FakeTools([pr(7)])
        tools.results[("merge", 7)] = (deps.gh_limit.CODE, "limit until 02:00")
        for _ in range(deps.WRITE_PASSES + 1):
            self.go(tools)
        self.assertEqual("wait", self.state["deps"]["events"][-1]["action"])

    def test_a_version_too_new_is_neither_merged_nor_repaired_and_holds_no_night(self):
        now = datetime.now(timezone.utc)
        young, old = ((now - deps.VERSION_AGE + timedelta(hours=h)).isoformat() for h in (1, -1))
        red_row = {**red(oid=OTHER), "number": 8, "createdAt": young}
        repaired = []
        tools, self.state = FakeTools([pr(7, opened=young), red_row]), night_state()
        self.state["deps"]["rerun"] = [OTHER]
        deps.one_pass(self.state, tools, lambda run_pass, reds: repaired.extend(reds), False)
        self.assertEqual(([], []), (tools.writes, repaired))
        events = self.state["deps"]["events"]
        self.assertEqual(
            [(7, "young", "later"), (8, "young", "later")],
            [(event["pr"], event["state"], event["action"]) for event in events])
        self.assertIn("the owner's to merge", events[0]["outcome"])
        self.assertEqual("Still waiting", deps.section_of(events[:1]))
        self.assertFalse({"wait", "rebase", "rerun"} & set(self.state["deps"]["pass"]))
        tools, self.state = FakeTools([pr(7, opened=young)]), night_state()
        with mock.patch.object(deps._Pass, "only_managed", return_value=True):
            self.assertEqual("young", self.go(tools)[0]["state"])
        self.assertEqual([], tools.writes)
        for opened, state in ((young, "young"), (old, "held")):
            tools, self.state = FakeTools([pr(7, opened=opened)], hold=("left-pad",)), night_state()
            with mock.patch.object(deps, "held_by", return_value="left-pad"):
                self.assertEqual(state, self.go(tools)[0]["state"])
        tools, self.state = FakeTools([pr(7, opened=old)]), night_state()
        self.go(tools)
        self.assertEqual([("merge", 7, OID)], tools.writes)

    def test_an_unread_list_ends_the_pass_and_is_reported(self):
        tools = FakeTools(deps.Unread("pr-dependabot-list.sh exited 3: cannot list the open pull requests"))
        events = self.go(tools)
        self.assertEqual([], tools.writes)
        self.assertEqual(
            [(None, "report", "pr-dependabot-list.sh exited 3: cannot list the open pull requests")],
            facts(events))
        self.assertEqual(1, len(self.go(tools)), "the same unread pass was reported twice")

    def test_a_list_at_the_limit_merges_nothing(self):
        tools = FakeTools(deps.Unread("pr-dependabot-list.sh exited 4: the listing holds 200 rows, so it may be cut"))
        events = self.go(tools)
        self.assertEqual([], tools.writes)
        self.assertIn("may be cut", events[0]["outcome"])

    def test_a_list_unread_after_a_merge_keeps_the_merge_and_ends_the_pass(self):
        tools = FakeTools([pr(7), pr(8)], deps.Unread("gh did not answer within 30 s"))
        events = self.go(tools)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertEqual([(7, "merge", "merged"), (None, "report", "gh did not answer within 30 s")], facts(events))
        self.assertTrue(self.changed)

    def test_main_s_checks_are_read_only_for_a_head_already_rerun(self):
        tools = FakeTools([pr(7), red(8)])
        self.go(tools)
        self.assertNotIn("main-checks", tools.log)

    def test_nothing_is_written_once_the_night_has_ended(self):
        tools = FakeTools([pr(7), stale(8), red(9)])
        events = self.go(tools, halted=lambda: True)
        self.assertEqual([], tools.writes)
        self.assertEqual({"wait"}, {event["action"] for event in events})

    def test_a_dry_run_calls_no_write_and_saves_nothing(self):
        tools = FakeTools([
            pr(7),
            stale(8, oid=OTHER),
            red(9),
            pr(10, cross=True),
            pr(11, checks=(("build", "pending"),))])
        saved = []
        state = night_state()
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            deps.one_pass(state, tools, deps.no_repair, True, saved=lambda: saved.append(1))
        self.assertEqual(["list"], tools.log)
        self.assertEqual(([], []), (saved, state["deps"]["events"]))
        self.assertEqual(
            [
                "#7 green -> merge  Bump x from 1 to 2",
                "#8 stale -> rebase  Bump x from 1 to 2",
                "#9 red-first -> rerun  Bump x from 1 to 2",
                "#10 foreign -> report  Bump x from 1 to 2",
                "#11 pending -> wait  Bump x from 1 to 2"],
            printed.getvalue().splitlines())

    def test_a_dry_run_on_a_red_main_does_not_promise_a_merge(self):
        self.go(FakeTools([pr(7)], red=["main is red: #90 build"]), dry=True)
        self.assertEqual("#7 green -> report  Bump x from 1 to 2\n", self.printed)

    def test_a_night_that_ended_during_the_ownership_read_does_not_start_the_write(self):
        # The read is a helper that can take two minutes, so the cutoff is asked about again after it.
        for row in (pr(7), stale(7), red(7)):
            with self.subTest(state=row["mergeStateStatus"], checks=row["checks"]):
                tools, over = FakeTools([row]), []
                own = tools.own

                def own_then_late(number, oid):
                    over.append(1)
                    return own(number, oid)
                tools.own = own_then_late
                self.state = night_state()
                events = self.go(tools, halted=lambda: bool(over))
                self.assertEqual([], tools.writes)
                self.assertEqual([(7, "wait", "the night ended before this write")], facts(events))

    def test_the_state_holds_the_numbers_of_the_last_list_that_arrived(self):
        tools = FakeTools([pr(7), stale(8)], [stale(8)], deps.Unread("gh did not answer"))
        self.go(tools)
        self.assertEqual([8], self.state["deps"]["listed"])
        self.go(tools)
        self.assertEqual([8], self.state["deps"]["listed"], "an unread pass emptied the list")

    def test_a_title_cannot_forge_a_second_line(self):
        tools = FakeTools([pr(7, title="Bump x\n#8 green -> merge  y")])
        self.go(tools, dry=True)
        self.assertEqual(1, len(self.printed.splitlines()))

    def test_every_listing_and_every_event_is_saved_as_it_is_made(self):
        saved = []
        state = night_state()
        tools = FakeTools([pr(7), stale(8)], [stale(8)])
        deps.one_pass(
            state,
            tools,
            deps.no_repair,
            False,
            saved=lambda: saved.append((len(state["deps"]["events"]), state["deps"]["listed"])))
        self.assertEqual([(0, [7, 8]), (1, [7, 8]), (1, [8]), (2, [8])], saved)


class TheNight(InRoot):

    def setUp(self):
        super().setUp()
        self.run_name = deps.start_night(self.root, 2, NOW)
        self.now = NOW
        self.slept = []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)

    def loop(self, tools, cutoff=None):
        return deps.night_loop(
            self.root,
            self.run_name,
            tools,
            deps.no_repair,
            cutoff or NOW + timedelta(hours=5),
            lambda: self.now,
            lambda s: self.sleep(s))

    def test_a_quiet_pass_with_nothing_waiting_ends_the_night(self):
        tools = FakeTools([pr(7)], [])
        self.assertEqual("nothing left to move", self.loop(tools))
        self.assertEqual([("merge", 7, OID)], tools.writes)
        # The pass that merged is followed by one that finds nothing, and only that one ends the night.
        self.assertEqual([300], self.slept)
        self.assertEqual("nothing left to move", self.state()["deps"]["ended"])

    def test_the_night_waits_out_a_merge_s_unknown_mergeability_within_the_pass(self):
        tools = FakeTools([pr(7), pr(8)], [pr(8, mergeable="UNKNOWN", state="UNKNOWN")], [pr(8)], [])
        self.assertEqual("nothing left to move", self.loop(tools))
        self.assertEqual([("merge", 7, OID), ("merge", 8, OID)], tools.writes)
        self.assertEqual([deps.SETTLE_STEP, deps.PASS_SECONDS], self.slept)

    def test_a_night_with_nothing_open_ends_at_once(self):
        self.assertEqual("nothing left to move", self.loop(FakeTools([])))
        self.assertEqual([], self.slept)

    def test_a_pending_pull_request_is_read_again_until_the_cutoff(self):
        tools = FakeTools([pr(7, checks=(("build", "pending"),))])
        self.assertEqual("the cutoff", self.loop(tools, NOW + timedelta(minutes=12)))
        self.assertEqual([300, 300, 300], self.slept)
        self.assertEqual(1, len(self.state()["deps"]["events"]))

    def test_a_clean_head_no_check_starts_on_stops_holding_the_night(self):
        self.assertBareStopsHolding("CLEAN")

    def test_a_blocked_head_no_check_starts_on_stops_holding_the_night(self):
        self.assertBareStopsHolding("BLOCKED")

    def test_a_draft_no_check_starts_on_stops_holding_the_night(self):
        self.assertBareStopsHolding("DRAFT")

    def assertBareStopsHolding(self, state):
        self.assertEqual("nothing left to move", self.loop(FakeTools([pr(7, checks=(), state=state)])))
        self.assertEqual([300] * deps.BARE_PASSES, self.slept)
        last = self.state()["deps"]["events"][-1]
        self.assertEqual(("report", "no check has started on this head in 3 passes"), (last["action"], last["outcome"]))
        self.assertEqual("Needs a human", deps.section_of([last]))

    def test_a_head_dependabot_never_rebases_stops_holding_the_night(self):
        tools = FakeTools([stale()])
        self.assertEqual("nothing left to move", self.loop(tools))
        self.assertEqual([("rebase", 7, OID)], tools.writes)
        self.assertEqual([300] * (deps.ASKED_PASSES + 1), self.slept)
        last = self.state()["deps"]["events"][-1]
        self.assertEqual(
            ("report", f"Dependabot has not rebased this head in {deps.ASKED_PASSES} passes"),
            (last["action"], last["outcome"]))
        self.assertEqual("Needs a human", deps.section_of([last]))

    def test_a_head_whose_mergeability_is_unknown_is_not_counted_as_bare(self):
        tools = FakeTools([pr(7, checks=(), state="UNKNOWN")])
        self.assertEqual("the cutoff", self.loop(tools, NOW + timedelta(minutes=32)))

    def test_every_pass_saves_the_state_even_one_that_recorded_nothing(self):
        # The save is the sign of life a second night reads before it takes an unreported run.
        tools = FakeTools([pr(7, checks=(("build", "pending"),))])
        with mock.patch.object(dr, "save_state", wraps=dr.save_state) as save:
            self.loop(tools, NOW + timedelta(minutes=12))
        self.assertEqual(3, tools.log.count("list"))
        self.assertGreaterEqual(save.call_count, 4, "a pass that found what the last one found saved nothing")

    def test_the_cutoff_stops_writes_between_a_merge_and_its_relist(self):
        tools = FakeTools([pr(7), pr(8)])
        merge = tools.merge

        def merge_then_late(number, oid):
            self.now = NOW + timedelta(hours=6)
            return merge(number, oid)
        tools.merge = merge_then_late
        self.assertEqual("the cutoff", self.loop(tools))
        self.assertEqual([("merge", 7, OID)], tools.writes)
        events = self.state()["deps"]["events"]
        self.assertEqual((8, "wait"), (events[-1]["pr"], events[-1]["action"]))

    def test_one_unread_pass_is_read_again_and_does_not_end_the_night(self):
        tools = FakeTools(deps.Unread("gh did not answer within 30 s"), [pr(7)], [])
        self.assertEqual("nothing left to move", self.loop(tools))
        self.assertEqual([("merge", 7, OID)], tools.writes)

    def test_three_unread_passes_in_a_row_end_the_night(self):
        tools = FakeTools(deps.Unread("gh did not answer within 30 s"))
        self.assertEqual("three passes in a row could not be read", self.loop(tools))
        self.assertEqual([300, 300], self.slept)
        self.assertEqual(1, len(self.state()["deps"]["events"]))

    def test_the_stop_file_ends_the_night(self):
        (dr.run_dir(self.root, self.run_name) / "STOP").write_text("", encoding="utf-8")
        tools = FakeTools([pr(7)])
        self.assertEqual("the stop file", self.loop(tools))
        self.assertEqual([], tools.log)

    def test_a_stop_file_written_mid_night_ends_it_after_the_pass(self):
        tools = FakeTools([pr(7, checks=(("build", "pending"),))])
        stop = dr.run_dir(self.root, self.run_name) / "STOP"
        sleep = self.sleep

        def sleep_then_stop(seconds):
            sleep(seconds)
            stop.write_text("", encoding="utf-8")
        self.sleep = sleep_then_stop
        self.assertEqual("the stop file", self.loop(tools))
        self.assertEqual(["list"], tools.log)

    def test_a_killed_night_leaves_what_it_did(self):
        tools = FakeTools([pr(7), pr(8)], KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.loop(tools)
        self.assertEqual([(7, "merged")], [(e["pr"], e["outcome"]) for e in self.state()["deps"]["events"]])


class TheHelpersBehindTools(InRoot):
    """The real `Tools` over stand-in helpers: what each exit and each printed shape becomes."""

    def helper(self, name, body):
        scripts = self.root / ".claude" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        (scripts / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        return deps.Tools(self.root)

    def printing(self, name, value):
        text = value if isinstance(value, str) else json.dumps(value)
        return self.helper(name, f"cat <<'JSON'\n{text}\nJSON\n")

    def test_every_helper_tools_runs_is_one_the_payload_ships(self):
        # The cases below plant stand-ins, so only this one fails when a real helper is renamed or removed.
        source = Path(deps.__file__).read_text(encoding="utf-8")
        named = set(re.findall(r'"([a-z][a-z-]*\.sh)"', source))
        self.assertEqual(
            {
                "pr-dependabot-list.sh",
                "pr-main-checks.sh",
                "dependabot-own-read.sh",
                "gh-pr-merge-dependabot.sh",
                "gh-pr-dependabot-rebase.sh",
                "gh-pr-dependabot-rerun.sh",
                "gh-issue-list.sh",
                "gh-issue-hand.sh",
                "gh-issue-harness.sh",
                "pr-dependabot-files.sh",
                "gh-pr-dependabot-hand.sh",
                "git-worktree-fork.sh",
                "git-worktree-remove.sh",
                "git-branch-drop.sh"},
            named)
        for name in sorted(named | {"main-red-open.sh"}):
            with self.subTest(helper=name):
                self.assertTrue((SCRIPTS / name).is_file(), f"deps_run.py runs {name}, which is not shipped")

    def test_the_list_is_the_helper_s_rows(self):
        self.assertEqual([pr(7)], self.printing("pr-dependabot-list.sh", [pr(7)]).list_prs())

    def test_a_list_that_exits_non_zero_is_unread(self):
        for code, line in ((3, "cannot list the open pull requests"), (4, "200 rows, so it may be cut")):
            with self.subTest(code=code):
                tools = self.helper("pr-dependabot-list.sh", f"echo '[]'\necho '{line}' >&2\nexit {code}\n")
                with self.assertRaisesRegex(deps.Unread, f"pr-dependabot-list.sh exited {code}: {line}"):
                    tools.list_prs()

    def test_a_list_of_another_shape_is_unread(self):
        short = pr(7)
        del short["headRefOid"]
        for printed in (
            "oops",
            {},
            [short],
            [{**pr(7), "checks": [{"name": None, "state": "success"}]}],
            [{**pr(7), "number": True}],
            [{**pr(7), "isCrossRepository": "false"}],
            [{**pr(7), "createdAt": None}],
            [pr(7, opened="lately")],
            [pr(7, opened="2026-12-01T00:00:00")]
        ):
            with self.subTest(printed=printed):
                with self.assertRaises(deps.Unread):
                    self.printing("pr-dependabot-list.sh", printed).list_prs()

    def test_each_read_of_checks_is_given_the_time_it_takes(self):
        # A token refused the rollup has each head's checks read in turn, and a job left unfinished is read three times.
        with mock.patch.object(db, "run_bounded", wraps=db.run_bounded) as bounded:
            rows = [pr(number) for number in range(1, 200)]
            self.assertEqual(rows, self.printing("pr-dependabot-list.sh", rows).list_prs())
            self.printing("pr-main-checks.sh", []).main_checks()
            self.printing("gh-issue-list.sh", []).issues()
            self.helper("gh-pr-merge-dependabot.sh", "exit 0\n").merge(7, OID)
            self.helper("gh-pr-dependabot-rerun.sh", "exit 0\n").rerun(7, OID)
        self.assertEqual(
            [deps.LIST_TIMEOUT, deps.SETTLED_TIMEOUT, db.CHILD_TIMEOUT, deps.SETTLED_TIMEOUT, db.CHILD_TIMEOUT],
            [call.args[2] for call in bounded.call_args_list])
        source = (SCRIPTS / "pr-dependabot-list.sh").read_text(encoding="utf-8")
        limit = int(re.search(r"^LIMIT=(\d+)$", source, re.MULTILINE)[1])
        self.assertGreaterEqual(deps.LIST_TIMEOUT, 4 * limit, "under four seconds a head at the helper's own limit")
        settles = int(re.search(r"PR_DEPENDABOT_SETTLE_SECONDS:-(\d+)", source)[1])
        self.assertLessEqual(
            settles + deps.SETTLED_TIMEOUT,
            deps.LIST_TIMEOUT,
            "the last head settled overruns the list")
        self.assertLessEqual(2 * deps.LIST_TIMEOUT, deps.HELD_SECONDS, "a night still listing would read as dead")

    def test_a_list_past_its_limit_is_unread(self):
        tools = self.helper("pr-dependabot-list.sh", "sleep 30\n")
        with mock.patch.object(deps, "LIST_TIMEOUT", 1):
            with self.assertRaisesRegex(deps.Unread, "pr-dependabot-list.sh took over 1 s"):
                tools.list_prs()

    def test_a_missing_helper_is_unread_not_a_crash(self):
        with self.assertRaises(deps.Unread):
            deps.Tools(self.root).list_prs()

    def test_main_s_checks_keep_a_failure_over_a_second_run_of_that_name(self):
        rows = [
            {"name": "build", "state": "failure"},
            {"name": "build", "state": "success"},
            {"name": "lint", "state": "success"}]
        self.assertEqual(
            {"build": "failure", "lint": "success"},
            self.printing("pr-main-checks.sh", rows).main_checks())
        self.assertEqual(
            {"build": "failure", "lint": "success"},
            self.printing("pr-main-checks.sh", rows[::-1]).main_checks())

    def test_main_s_checks_keep_a_run_still_going_over_a_green_one_of_that_name(self):
        rows = [{"name": "build", "state": "success"}, {"name": "build", "state": "pending"}]
        for order in (rows, rows[::-1]):
            with self.subTest(first=order[0]["state"]):
                self.assertEqual({"build": "pending"}, self.printing("pr-main-checks.sh", order).main_checks())

    def test_main_red_is_its_lines_and_a_read_that_cannot_say_is_unread(self):
        self.assertEqual([], self.helper("main-red-open.sh", "exit 0\n").main_red())
        self.assertEqual(
            ["main is red: #90 build"],
            self.helper("main-red-open.sh", "echo 'main is red: #90 build'\nexit 3\n").main_red())
        with self.assertRaises(deps.Unread):
            self.helper("main-red-open.sh", "exit 2\n").main_red()

    def test_own_tells_foreign_from_cannot_say_by_the_helper_s_line(self):
        cases = (
            ("exit 0\n", (0, "")),
            ("echo 'foreign: the author is someone' >&2\nexit 3\n", (3, "foreign: the author is someone")),
            ("echo 'cannot say: no commits' >&2\nexit 3\n", (2, "cannot say: no commits")),
            ("echo 'usage: x' >&2\nexit 2\n", (2, "usage: x")))
        for body, verdict in cases:
            with self.subTest(body=body):
                self.assertEqual(verdict, self.helper("dependabot-own-read.sh", body).own(7, OID))

    def test_the_managed_files_are_the_manifest_s_and_one_that_cannot_be_read_is_unread(self):
        path = self.root / ".harness" / "manifest.json"
        path.parent.mkdir()
        tools = deps.Tools(self.root)
        for body in (None, "oops", "[]", "{}", '{"files": []}', '{"files": {}}'):
            with self.subTest(body=body):
                if body is not None:
                    path.write_text(body, encoding="utf-8")
                with self.assertRaises(deps.Unread):
                    tools.managed()
        path.write_text(json.dumps({"harness_commit": OID, "files": {SITE: "0" * 64}}), encoding="utf-8")
        self.assertEqual({SITE}, tools.managed())

    def test_the_files_a_pull_request_changes_are_the_helper_s_and_another_shape_is_unread(self):
        self.assertEqual([SITE], self.printing("pr-dependabot-files.sh", [SITE]).changed(7))
        self.assertEqual(["7"], self.helper("pr-dependabot-files.sh", "echo \"[\\\"$1\\\"]\"\n").changed(7))
        said = self.helper("pr-dependabot-files.sh", "[ \"$2\" = carried ] && echo true\n")
        self.assertIs(True, said.carried(7))
        with self.assertRaises(deps.Unread):
            self.printing("pr-dependabot-files.sh", [SITE]).carried(7)
        for printed in ("oops", {}, [], [7]):
            with self.subTest(printed=printed):
                with self.assertRaises(deps.Unread):
                    self.printing("pr-dependabot-files.sh", printed).changed(7)

    def test_a_filing_hands_the_harness_helper_its_labels_and_the_text(self):
        tools = self.helper("gh-issue-harness.sh", 'echo "$*"\nhead -n 1\n')
        self.assertEqual((0, "Dependabot managed: x"), tools.file_in_harness("Dependabot managed: x\n\nbody\n"))
        tools = self.helper("gh-issue-harness.sh", 'echo "$*" >&2\nexit 5\n')
        self.assertEqual((5, "bug medium code"), tools.file_in_harness("x"))

    def test_a_hand_over_names_the_pull_request_its_head_and_the_issue(self):
        tools = self.helper("gh-pr-dependabot-hand.sh", 'echo "$*" >&2\nexit 3\n')
        self.assertEqual((3, f"7 {OID} 77"), tools.hand(7, OID, 77))

    def test_a_write_hands_the_helper_the_number_and_oid_and_returns_its_last_line(self):
        body = 'echo noise >&2\necho "refused: $1 $2" >&2\nexit 3\n'
        for name, call in (
            ("gh-pr-merge-dependabot.sh", "merge"),
            ("gh-pr-dependabot-rebase.sh", "rebase"),
            ("gh-pr-dependabot-rerun.sh", "rerun")
        ):
            with self.subTest(helper=name):
                self.assertEqual((3, f"refused: 7 {OID}"), getattr(self.helper(name, body), call)(7, OID))


def event(number, action, outcome, state="green", title="Bump x from 1 to 2"):
    return {"pr": number, "title": title, "oid": OID, "state": state, "action": action, "outcome": outcome}


class AHoldNamesWhatAPersonLands(InRoot):

    def test_a_name_matches_a_whole_word_of_the_title_case_folded(self):
        self.assertEqual("MassTransit", deps.held_by("Bump MassTransit from 8.1.0 to 9.0.0 in /src", ["MassTransit"]))
        self.assertEqual("react", deps.held_by("build(deps): bump react and react-dom", ["react"]))
        self.assertEqual("actions/checkout", deps.held_by("Bump actions/checkout from 4 to 5", ["actions/checkout"]))
        self.assertIsNone(deps.held_by("Bump react-dom from 18 to 19", ["react"]))
        self.assertIsNone(deps.held_by("Bump x from 1 to 2", []))

    def test_a_name_is_a_glob_so_one_entry_holds_a_family(self):
        self.assertEqual("MassTransit*", deps.held_by("Bump MassTransit.RabbitMQ from 8 to 9", ["MassTransit*"]))
        self.assertEqual("@aws-sdk/*", deps.held_by("Bump @aws-sdk/client-s3 from 3.1 to 3.2", ["@aws-sdk/*"]))

    def test_a_group_is_held_by_its_group_s_name_since_its_title_names_no_member(self):
        title = "Bump the nuget group across 1 directory with 3 updates"
        self.assertEqual("nuget", deps.held_by(title, ["nuget"]))
        self.assertIsNone(deps.held_by(title, ["MassTransit"]))

    def write(self, text):
        (self.root / ".harness").mkdir(exist_ok=True)
        (self.root / ".harness" / "config.json").write_text(text, encoding="utf-8")

    def test_a_config_with_no_hold_holds_nothing(self):
        self.write('{"repo": "o/r", "task_list": "t"}')
        self.assertEqual((), deps.read_hold(self.root))
        self.assertEqual((), deps.Tools(self.root).hold())

    def test_the_config_s_hold_is_read(self):
        self.write('{"repo": "o/r", "task_list": "t", "deps_hold": ["MassTransit*", "left-pad"]}')
        self.assertEqual(("MassTransit*", "left-pad"), deps.read_hold(self.root))

    def test_a_hold_that_is_not_a_list_of_words_is_an_unread_pass(self):
        for value in ('"left-pad"', "[1]", '[""]', '["left pad"]', '["x", " "]', "{}"):
            with self.subTest(value=value):
                self.write('{"deps_hold": %s}' % value)
                with self.assertRaises(deps.Unread) as raised:
                    deps.read_hold(self.root)
                self.assertIn("deps_hold", str(raised.exception))

    def test_a_config_that_cannot_be_read_is_an_unread_pass(self):
        with self.assertRaises(deps.Unread):
            deps.read_hold(self.root)
        for text in ("{", "[]"):
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaises(deps.Unread):
                    deps.read_hold(self.root)


class TheMorningReport(InRoot):

    def setUp(self):
        super().setUp()
        self.run_name = deps.start_night(self.root, 2, NOW)

    def report(self, events=(), seen=None, usage=(), **more):
        directory = dr.run_dir(self.root, self.run_name)
        state = dr.load_state(directory)
        state["deps"].update(events=list(events), seen=seen or {}, **more)
        dr.save_state(directory, state)
        path = deps.write_report(self.root, self.run_name, list(usage))
        self.assertEqual(directory / "report.md", path)
        return path.read_text(encoding="utf-8")

    def sections(self, text):
        found, name = {}, None
        for row in text.splitlines():
            if row.startswith("## "):
                name = row[3:]
                found[name] = []
            elif name and row.strip():
                found[name].append(row)
        return found

    def test_the_sections_come_in_the_spec_s_order(self):
        sections = self.sections(self.report())
        self.assertEqual(
            ["Merged", "Repaired", "Handed over", "Still waiting", "Needs a human", "Usage"],
            list(sections))
        for name in ("Merged", "Repaired", "Handed over", "Still waiting", "Needs a human"):
            self.assertEqual(["- none"], sections[name], name)

    def test_the_section_is_the_last_event_s(self):
        self.assertEqual("Merged", deps.section_of([event(7, "wait", "x"), event(7, "merge", "merged")]))
        self.assertEqual("Repaired", deps.section_of([event(7, "report", "repaired")]))
        for action in ("wait", "rebase", "rerun"):
            self.assertEqual("Still waiting", deps.section_of([event(7, "merge", "merged"), event(7, action, "x")]))
        self.assertEqual("Needs a human", deps.section_of([event(7, "report", "merge refused: no")]))
        self.assertEqual("Still waiting", deps.section_of([]))

    def test_every_listed_pull_request_is_in_exactly_one_section(self):
        events = [
            event(1, "merge", "merged"),
            event(2, "report", "repaired"),
            event(3, "rebase", "asked"),
            event(4, "report", "foreign: the head is in another repository"),
            event(3, "wait", "waiting"),
            event(5, "rerun", "reran the failed jobs"),
            event(5, "report", "red: no repair yet", "red")]
        seen = {str(number): f"Bump dep{number}" for number in range(1, 7)}
        sections = self.sections(self.report(events, seen))
        placed = {name: [int(re.match(r"- #(\d+) ", row).group(1)) for row in rows if row != "- none"]
                  for name, rows in sections.items() if name != "Usage"}
        self.assertEqual(
            {"Merged": [1], "Repaired": [2], "Handed over": [], "Still waiting": [3, 6], "Needs a human": [4, 5]},
            placed)
        self.assertIn("- #4 Bump dep4: foreign: the head is in another repository", sections["Needs a human"])

    def test_a_held_pull_request_is_under_needs_a_human(self):
        why = "held: left-pad is on this repository's deps_hold, so a person lands it"
        sections = self.sections(self.report([event(7, "report", why)], {"7": "Bump left-pad from 1 to 2"}))
        self.assertEqual([f"- #7 Bump left-pad from 1 to 2: {why}"], sections["Needs a human"])

    def test_a_pull_request_seen_but_never_acted_on_is_still_waiting(self):
        sections = self.sections(self.report(seen={"9": "Bump y from 1 to 2"}))
        self.assertEqual(["- #9 Bump y from 1 to 2: listed, and nothing was done about it"], sections["Still waiting"])

    def test_a_pull_request_that_left_the_list_unmerged_is_under_no_heading(self):
        # Closed by Dependabot or merged by hand mid-night: it is neither waiting nor anyone's to act on.
        events = [
            event(7, "merge", "merged"),
            event(8, "rebase", "asked"),
            event(9, "report", "blocked: x"),
            event(12, "hand", "handed to blueprint-harness#77")]
        seen = {"7": "Bump a", "8": "Bump b", "9": "Bump c", "10": "Bump d", "11": "Bump e", "12": "Bump f"}
        text = self.report(events, seen, listed=[11])
        sections = self.sections(text)
        self.assertEqual(["- #7 Bump a: merged"], sections["Merged"])
        self.assertEqual(["- #12 Bump f: handed to blueprint-harness#77"], sections["Handed over"])
        self.assertEqual(["- #11 Bump e: listed, and nothing was done about it"], sections["Still waiting"])
        self.assertEqual(["- none"], sections["Needs a human"])
        self.assertIn("No longer open, and not merged by this night: #8 Bump b; #9 Bump c; #10 Bump d.", text)

    def test_a_night_that_never_listed_reports_what_it_saw_as_before(self):
        sections = self.sections(self.report([event(8, "rebase", "asked")], {"8": "Bump b"}))
        self.assertEqual(["- #8 Bump b: asked"], sections["Still waiting"])

    def test_a_pass_that_could_not_be_read_is_named_under_needs_a_human(self):
        unread = {
            "pr": None,
            "title": "",
            "oid": "",
            "state": "unread",
            "action": "report",
            "outcome": "pr-dependabot-list.sh exited 4: 200 rows, so it may be cut"}
        sections = self.sections(self.report([unread]))
        self.assertEqual(
            ["- a pass was not read: pr-dependabot-list.sh exited 4: 200 rows, so it may be cut"],
            sections["Needs a human"])

    def test_a_night_beside_dispatch_says_so_above_the_headings_and_asks_no_human(self):
        text = self.report(beside="20261203-220000")
        self.assertIn("`/dispatch` run 20261203-220000 is open", text.split("## ")[0])
        self.assertEqual(["- none"], self.sections(text)["Needs a human"])

    def test_the_usage_is_the_lines_given_or_says_nothing_was_spent(self):
        self.assertEqual(["- weekly: 80% left"], self.sections(self.report(usage=["weekly: 80% left"]))["Usage"])
        self.assertEqual(
            ["- no executor ran, so the night spent no model usage"],
            self.sections(self.report())["Usage"])

    def test_the_report_says_how_the_night_ended(self):
        self.assertIn("Ended before its first pass.", self.report())
        self.assertIn("Ended on the cutoff.", self.report(ended="the cutoff"))

    def test_a_report_ends_the_run_for_open_deps_run(self):
        self.assertEqual(self.run_name, deps.open_deps_run(self.root))
        self.report()
        self.assertIsNone(deps.open_deps_run(self.root))


class WhatStoodSinceTheNightBefore(InRoot):

    def left(self, day, *events, listed=(7, 8), reported=True):
        run = deps.start_night(self.root, 2, NOW.replace(day=day))
        directory = dr.run_dir(self.root, run)
        state = dr.load_state(directory)
        state["deps"].update(events=list(events), listed=None if listed is None else list(listed))
        dr.save_state(directory, state)
        state["deps"]["stood"] = deps.stood_before(self.root, run)
        dr.save_state(directory, state)
        if reported:
            (directory / "report.md").write_text("done", encoding="utf-8")
        return [each["pr"] for each in state["deps"]["stood"]]

    def test_a_report_repeated_the_next_night_stood(self):
        self.left(1, event(7, "report", "blocked: x"), event(8, "report", "blocked: x"))
        self.assertEqual([7], self.left(2, event(7, "report", "blocked: x"), event(8, "report", "blocked: y")))
        name = self.root.name
        self.assertEqual([f"{name}#7 {event(7, 'report', 'x')['title']}: blocked: x"], deps.stood_lines(self.root))

    def test_what_waits_merged_or_left_the_list_did_not(self):
        for last, listed in (
            (event(7, "wait", "blocked: x"), (7,)),
            (event(7, "merge", "merged"), ()),
            (event(7, "report", "blocked: x"), ())
        ):
            with self.subTest(last=last, listed=listed):
                self.root = Path(temp_root(self))
                self.left(1, event(7, "report", "blocked: x"))
                self.assertEqual([], self.left(2, last, listed=listed))
                self.assertEqual([], deps.stood_lines(self.root))

    def test_a_night_that_listed_nothing_is_passed_over(self):
        self.left(1, event(7, "report", "blocked: x"))
        self.assertEqual([], self.left(2, listed=None))
        self.assertEqual([7], self.left(3, event(7, "report", "blocked: x")))

    def test_a_chain_s_last_line_names_it(self):
        self.left(1, event(7, "report", "blocked: x"))
        self.left(2, event(7, "report", "blocked: x"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, deps.chain([str(self.root), "gone"], lambda checkout: 0, FakeKernel32()))
        last = out.getvalue().splitlines()[-1]
        self.assertTrue(last.startswith(f"needs a human, two nights running: {self.root.name}#7 "), last)


class ANightFromItsCommandLine(InRoot):

    def test_a_night_keeps_what_stood_before_its_report(self):
        for day in (3, 4):
            self.night(FakeTools([pr(7, state="BLOCKED")]), at=NOW.replace(day=day))
        names = sorted(p.name for p in (self.root / "artifacts" / "dispatch").iterdir())
        stood = [dr.load_state(dr.run_dir(self.root, name))["deps"]["stood"] for name in names]
        self.assertEqual(
            [
                [],
                [{
                    "pr": 7,
                    "title": "Bump x from 1 to 2",
                    "oid": OID,
                    "why": "blocked: GitHub's merge state is BLOCKED"}]],
            stood)

    def night(self, tools, *flags, run_command=lambda argv: 0, beside=None, at=NOW):
        self.now = at

        def sleep(seconds):
            self.now += timedelta(seconds=seconds)
        with mock.patch.object(deps, "dispatch_open", lambda root, tasks: beside), \
                mock.patch.object(deps, "task_list", lambda root: Path("todo.md")):
            return cli(
                ["night", *flags],
                root=self.root,
                run_command=run_command,
                clock=lambda: self.now,
                tools=tools,
                sleep=sleep,
                kernel32=FakeKernel32())

    def report(self):
        return (dr.run_dir(self.root, RUN) / "report.md").read_text(encoding="utf-8")

    def test_a_preflight_problem_is_the_whole_report_and_exits_3(self):
        tools = FakeTools([pr(7)])
        code, printed = self.night(tools, run_command=lambda argv: 1)
        self.assertEqual(3, code, printed)
        self.assertIn("- `gh auth status` exited 1: gh is not signed in", self.report())
        self.assertIn("- `claude --version` exited 1: claude does not start", self.report())
        self.assertEqual([], tools.log)
        self.assertIsNone(deps.open_deps_run(self.root))

    def limited(self, until, then=0):
        """`gh auth status` refused by GitHub's hourly limit before `until`, and `then` after it; `claude` starts."""
        def run_command(argv):
            if argv[0] != "gh":
                return 0
            return deps.gh_limit.CODE if self.now < until else then
        return run_command

    def spent(self):
        self.enterContext(mock.patch.object(deps.gh_limit, "held", lambda: "limit until 01:20: spent"))
        self.enterContext(mock.patch.object(deps.gh_limit, "pace", lambda: 2))

    def test_a_usage_limit_the_preflight_meets_is_waited_out(self):
        self.spent()
        tools = FakeTools([pr(7)], [])
        code, printed = self.night(tools, run_command=self.limited(NOW + timedelta(minutes=50)))
        self.assertEqual(0, code, printed)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertIn("- #7 Bump x from 1 to 2: merged", self.report())
        self.assertNotIn("limit until", self.report())

    def test_another_failure_after_the_limit_is_still_the_whole_report(self):
        self.spent()
        tools = FakeTools([pr(7)])
        code, printed = self.night(tools, run_command=self.limited(NOW + timedelta(minutes=5), then=1))
        self.assertEqual(3, code, printed)
        self.assertIn("- `gh auth status` exited 1: gh is not signed in", self.report())
        self.assertEqual([], tools.log)

    def test_a_limit_that_outlasts_the_night_is_its_report(self):
        self.spent()
        tools = FakeTools([pr(7)])
        code, printed = self.night(tools, "--cutoff", "01:30", run_command=self.limited(NOW + timedelta(days=1)))
        self.assertEqual(3, code, printed)
        self.assertIn("limit until 01:20: spent", self.report())
        self.assertEqual([], tools.log)
        # The cutoff was fixed before the wait: worked out after it, 01:30 would be tomorrow's.
        self.assertLess(self.now, NOW + timedelta(hours=2))

    def test_a_night_waiting_out_the_limit_ends_at_its_stop_file_and_reads_as_running(self):
        self.spent()
        directory, saved = dr.run_dir(self.root, RUN), []

        def run_command(argv):
            if argv[0] == "gh" and self.now > NOW:
                saved.append(dr.load_state(directory)["deps"].get("pid"))
                (directory / "STOP").write_text("", encoding="utf-8")
            return deps.gh_limit.CODE if argv[0] == "gh" else 0
        code, printed = self.night(FakeTools([pr(7)]), run_command=run_command)
        self.assertEqual(3, code, printed)
        self.assertEqual([os.getpid()], saved)

    def test_a_dry_run_reports_the_limit_and_waits_for_nothing(self):
        self.spent()
        code, printed = self.night(FakeTools([pr(7)]), "--dry-run", run_command=self.limited(NOW + timedelta(1)))
        self.assertEqual((3, NOW), (code, self.now))
        self.assertIn("preflight: `gh auth status` exited 75: limit until", printed)

    def test_a_night_merges_what_is_green_and_reports_it(self):
        tools = FakeTools([pr(7)], [])
        code, printed = self.night(tools)
        self.assertEqual(0, code, printed)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertIn("- #7 Bump x from 1 to 2: merged", self.report())
        self.assertIn("Ended on nothing left to move.", self.report())
        self.assertIn("report.md", printed)

    def test_a_night_resumes_the_run_an_earlier_one_left_unreported(self):
        earlier = deps.start_night(self.root, 2, NOW.replace(day=3))
        directory = dr.run_dir(self.root, earlier)
        state = dr.load_state(directory)
        state["deps"]["asked"].append(OID)
        dr.save_state(directory, state)
        tools = FakeTools([stale()])
        code, printed = self.night(tools, "--cutoff", "01:07")
        self.assertEqual(0, code, printed)
        self.assertEqual([], tools.writes, "a head the earlier night asked about was asked again")
        self.assertTrue((directory / "report.md").is_file())
        self.assertFalse(dr.run_dir(self.root, RUN).exists())

    def test_a_night_still_running_is_not_resumed_by_a_second_one(self):
        earlier = deps.start_night(self.root, 2, NOW.replace(day=3))
        directory = dr.run_dir(self.root, earlier)
        state = dr.load_state(directory)
        state["deps"]["pid"] = 4242
        dr.save_state(directory, state)
        tools = FakeTools([pr(7)])
        with mock.patch.object(dr, "alive", lambda pid: pid == 4242):
            code, printed = self.night(tools)
        self.assertEqual(1, code, printed)
        self.assertIn(f"refused: night {earlier} is still running as pid 4242", printed)
        self.assertEqual([], tools.log)
        self.assertEqual(state, dr.load_state(directory), "the second night wrote to the first one's state")
        self.assertFalse((directory / "report.md").exists())

    def test_a_pid_another_process_took_after_a_reboot_does_not_hold_the_run(self):
        # A live night saves its state every pass, so one untouched for half an hour is not running, whoever
        # holds the number it recorded.
        earlier = deps.start_night(self.root, 2, NOW.replace(day=3))
        directory = dr.run_dir(self.root, earlier)
        state = dr.load_state(directory)
        state["deps"]["pid"] = 4242
        dr.save_state(directory, state)
        long_ago = (directory / "state.json").stat().st_mtime - deps.HELD_SECONDS - 60
        os.utime(directory / "state.json", (long_ago, long_ago))
        with mock.patch.object(dr, "alive", lambda pid: pid == 4242):
            code, printed = self.night(FakeTools([]))
        self.assertEqual(0, code, printed)
        self.assertEqual(os.getpid(), dr.load_state(directory)["deps"]["pid"])

    def test_a_night_whose_process_is_gone_is_resumed_and_takes_the_run(self):
        earlier = deps.start_night(self.root, 2, NOW.replace(day=3))
        directory = dr.run_dir(self.root, earlier)
        state = dr.load_state(directory)
        state["deps"]["pid"] = 4242
        dr.save_state(directory, state)
        with mock.patch.object(dr, "alive", lambda pid: False):
            code, printed = self.night(FakeTools([]))
        self.assertEqual(0, code, printed)
        self.assertEqual(os.getpid(), dr.load_state(directory)["deps"]["pid"])

    def test_a_resumed_night_drops_what_the_earlier_attempt_noted_about_itself(self):
        earlier = deps.start_night(self.root, 2, NOW.replace(day=3))
        directory = dr.run_dir(self.root, earlier)
        state = dr.load_state(directory)
        state["deps"].update(
            unknown="could not tell whether `/dispatch` is open here: x",
            beside="20261203-220000",
            ended="the cutoff",
            events=[event(7, "wait", "waiting")])
        dr.save_state(directory, state)
        code, printed = self.night(FakeTools([pr(7)]), run_command=lambda argv: 1)
        self.assertEqual(3, code, printed)
        report = (directory / "report.md").read_text(encoding="utf-8")
        self.assertNotIn("could not tell", report)
        self.assertNotIn("20261203-220000", report)
        self.assertIn("Ended before a pass of this attempt; the events are an earlier attempt's.", report)

    def test_a_night_beside_dispatch_is_told_so(self):
        self.night(FakeTools([]), beside="20261203-220000")
        self.assertIn("`/dispatch` run 20261203-220000 is open", self.report())

    def test_a_task_list_that_cannot_be_read_is_reported_and_the_night_goes_on(self):
        def refuse(root):
            raise db.Refusal("could not read task_list")
        tools = FakeTools([pr(7)], [])
        with mock.patch.object(deps, "task_list", refuse):
            code, printed = cli(
                ["night"],
                root=self.root,
                run_command=lambda argv: 0,
                clock=lambda: NOW,
                tools=tools,
                sleep=lambda seconds: None,
                kernel32=FakeKernel32())
        self.assertEqual(0, code, printed)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertIn("could not read task_list", self.report())

    def test_the_passes_run_inside_the_power_request(self):
        kernel32 = FakeKernel32()
        tools = FakeTools([])
        listed = tools.list_prs

        def list_awake():
            self.assertEqual([0x80000001], kernel32.asked)
            return listed()
        tools.list_prs = list_awake
        with mock.patch.object(deps, "dispatch_open", lambda root, tasks: None), \
                mock.patch.object(deps, "task_list", lambda root: Path("todo.md")):
            cli(
                ["night"],
                root=self.root,
                run_command=lambda argv: 0,
                clock=lambda: NOW,
                tools=tools,
                sleep=lambda seconds: None,
                kernel32=kernel32)
        self.assertEqual([0x80000001, 0x80000000], kernel32.asked)

    def test_a_night_started_after_the_moment_it_was_given_reads_nothing_and_reports(self):
        tools = FakeTools([pr(7)])
        code, printed = self.night(tools, "--until", (NOW - timedelta(seconds=5)).isoformat())
        self.assertEqual(0, code, printed)
        self.assertEqual([], tools.log)
        self.assertIn("Ended on the cutoff.", self.report())

    def test_a_night_given_a_moment_ends_at_it_whatever_the_time_of_day(self):
        tools = FakeTools([pr(7, checks=(("build", "pending"),))])
        self.night(tools, "--until", (NOW + timedelta(minutes=7)).isoformat(), "--cutoff", "06:00")
        self.assertEqual(2, tools.log.count("list"))

    def test_a_night_prints_its_end_as_until_before_its_first_read(self):
        # A task stopped mid-night leaves only what was printed by then.
        tools, printed = FakeTools([]), []
        listed = tools.list_prs

        def list_prs():
            printed.append(sys.stdout.getvalue())
            return listed()
        tools.list_prs = list_prs
        self.night(tools, "--cutoff", "06:00")
        self.assertEqual(f"night {RUN} --until {NOW.replace(hour=6).isoformat()}\n", printed[0])

    def test_a_moment_that_is_not_one_exits_2(self):
        for until in ("06:00", "tomorrow", "2026-12-04T06:00:00"):
            with self.subTest(until=until):
                code, printed = self.night(FakeTools([]), "--until", until)
                self.assertEqual(2, code, printed)

    def test_a_dry_run_prints_each_pull_request_and_leaves_no_run(self):
        tools = FakeTools([pr(7), stale(8)])
        code, printed = self.night(tools, "--dry-run")
        self.assertEqual(0, code, printed)
        self.assertEqual(
            ["#7 green -> merge  Bump x from 1 to 2", "#8 stale -> rebase  Bump x from 1 to 2"],
            printed.splitlines())
        self.assertEqual([], tools.writes)
        self.assertFalse((self.root / "artifacts").exists())

    def test_a_dry_run_with_nothing_open_prints_nothing(self):
        self.assertEqual((0, ""), self.night(FakeTools([]), "--dry-run"))

    def test_a_dry_run_that_could_not_read_says_so_and_exits_3(self):
        code, printed = self.night(FakeTools(deps.Unread("gh did not answer")), "--dry-run")
        self.assertEqual((3, "unread: gh did not answer\n"), (code, printed))


class TheNightsSaveKeepsWhatAnotherWriterSaved(unittest.TestCase):
    def test_a_save_waits_for_another_writers_load_modify_save_and_loses_nothing(self):
        from test_dispatch_run import held_elsewhere
        root = temp_root(self)
        directory = dr.run_dir(root, deps.start_night(root, 2, NOW))
        notes = dr.load_state(directory)["deps"]
        notes["unread"] = 1
        # Without the lock the night's read lands before the holder's save, which then writes its older copy over it.
        with held_elsewhere(directory):
            deps.save_notes(directory, notes)
        state = dr.load_state(directory)
        self.assertEqual(1, state["deps"]["unread"])
        self.assertIn("C1", state["groups"])


if __name__ == "__main__":
    unittest.main()
