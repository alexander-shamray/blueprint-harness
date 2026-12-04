"""deps_run.py: how a Dependabot night sorts a pull request, what it does about it, and what it leaves written."""

import contextlib
import io
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import deps_run as deps
import dispatch_board as db
import dispatch_run as dr
from review_helpers import temp_root

NOW = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc)
RUN = "20261204-010000"

OID = "a" * 40
OTHER = "b" * 40


def pr(number=7, title="Bump x from 1 to 2", oid=OID, checks=(("build", "success"),), state="CLEAN",
       mergeable="MERGEABLE", cross=False):
    return {"number": number, "title": title, "headRefName": f"dependabot/x-{number}", "headRefOid": oid,
            "isCrossRepository": cross, "mergeable": mergeable, "mergeStateStatus": state,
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

    def test_a_rerun_of_another_head_does_not_count(self):
        self.assertEqual("red-first", sort(pr(checks=(("build", "failure"),)), rerun=[OTHER]))

    def test_a_failed_check_outranks_pending(self):
        self.assertEqual("red-first", sort(pr(checks=(("build", "failure"), ("lint", "pending")))))

    def test_dirty_with_a_failed_check_is_red_first_not_stale(self):
        self.assertEqual("red-first", sort(pr(checks=(("build", "failure"),), state="DIRTY",
                                              mergeable="CONFLICTING")))

    def test_each_failed_state_is_failed(self):
        for word in sorted(deps.FAILED_STATES):
            with self.subTest(state=word):
                self.assertEqual("red-first", sort(pr(checks=(("build", "success"), ("lint", word)))))
                self.assertEqual(["lint"], deps.failed_checks(pr(checks=(("build", "success"), ("lint", word)))))

    def test_a_pending_check_is_pending_whatever_the_merge_state(self):
        for state in ("CLEAN", "BLOCKED", "DIRTY", "BEHIND", "UNSTABLE"):
            with self.subTest(state=state):
                self.assertEqual("pending", sort(pr(checks=(("build", "success"), ("lint", "pending")),
                                                    state=state)))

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
        self.assertEqual({"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale",
                          "error"}, deps.FAILED_STATES)


class EachStateHasOneAction(unittest.TestCase):

    def test_the_action_table(self):
        table = {"green": "merge", "red-first": "rerun", "red": "repair", "red-main": "report",
                 "blocked": "report", "pending": "wait", "foreign": "report"}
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
        self.assertEqual(["`gh auth status`: no gh on PATH", "`claude --version`: no claude on PATH"],
                         deps.preflight(missing))


class FakeKernel32:

    def __init__(self):
        self.asked = []

    def SetThreadExecutionState(self, flags):
        self.asked.append(flags)
        return 0x80000000


class TheMachineIsHeldAwake(unittest.TestCase):

    def test_awake_sets_and_clears_the_request(self):
        kernel32 = FakeKernel32()
        with deps.Awake(kernel32):
            self.assertEqual([0x80000001], kernel32.asked)
        self.assertEqual([0x80000001, 0x80000000], kernel32.asked)

    def test_the_request_is_cleared_when_the_night_raises(self):
        kernel32 = FakeKernel32()
        with self.assertRaises(RuntimeError):
            with deps.Awake(kernel32):
                raise RuntimeError("the night failed")
        self.assertEqual([0x80000001, 0x80000000], kernel32.asked)

    def test_off_windows_it_asks_nothing(self):
        with mock.patch.object(deps.os, "name", "posix"):
            with deps.Awake() as held:
                self.assertIsNone(held.kernel32)

    @unittest.skipUnless(deps.os.name == "nt", "the real call is Windows's")
    def test_the_real_call_is_accepted(self):
        with deps.Awake() as held:
            self.assertIsNotNone(held.kernel32)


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

    def test_a_child_that_cannot_start_is_an_exit_and_the_chain_goes_on(self):
        def run_child(checkout):
            if checkout == "gone":
                raise OSError("no such directory")
            return 0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(2, deps.chain(["gone", "here"], run_child, FakeKernel32()))
        self.assertEqual(["gone: exit 2 (no such directory)", "here: exit 0"], out.getvalue().splitlines())

    def test_the_command_line_hands_chain_its_checkouts(self):
        ran = []
        code, _ = cli(["chain", "a", "b"], run_child=lambda checkout: ran.append(checkout) or 0)
        self.assertEqual((0, ["a", "b"]), (code, ran))


class TheCommandLine(InRoot):

    def test_a_cutoff_that_is_not_hh_mm_exits_2(self):
        for cutoff in ("6", "6:00", "24:00", "06:60", "0600", "06:00:00", "soon"):
            with self.subTest(cutoff=cutoff):
                code, printed = cli(["night", "--cutoff", cutoff, "--root", str(self.root)])
                self.assertEqual(2, code, printed)
                self.assertIn("--cutoff", printed)
        self.assertFalse((self.root / "artifacts").exists())

    def test_pairs_outside_1_to_4_exits_2(self):
        for pairs in ("0", "5", "two"):
            with self.subTest(pairs=pairs):
                code, printed = cli(["night", "--pairs", pairs, "--root", str(self.root)])
                self.assertEqual(2, code, printed)
                self.assertIn("--pairs", printed)
        self.assertFalse((self.root / "artifacts").exists())

    def test_a_cutoff_already_past_is_that_time_tomorrow(self):
        start = datetime(2026, 12, 4, 1, 0)
        self.assertEqual(datetime(2026, 12, 4, 6, 0), deps.cutoff_after(start, "06:00"))
        self.assertEqual(datetime(2026, 12, 5, 0, 30), deps.cutoff_after(start, "00:30"))
        self.assertEqual(datetime(2026, 12, 5, 1, 0), deps.cutoff_after(start, "01:00"))


if __name__ == "__main__":
    unittest.main()
