"""The writes a night makes on a pull request it does not merge: a rebase request, a rerun and a hand-over.

Each is aimed by the ownership check, so each refusal is asserted by its message and by nothing reaching the stubbed
`gh`.
"""

import unittest

import deps_run as deps
from review_helpers import SCRIPTS, setUpModule  # noqa: F401
from test_dependabot_own import OID, OTHER, StubbedGh, commit, view
from test_deps_run import FakeTools, facts, night_state, red

REBASE = "gh-pr-dependabot-rebase.sh"
RERUN = "gh-pr-dependabot-rerun.sh"
HAND = "gh-pr-dependabot-hand.sh"


def runs(*conclusions, workflow=None, event="pull_request"):
    """A run a conclusion, oldest first: each of a workflow of its own, or all of `workflow`."""
    return [{
        "id": 100 + n,
        "conclusion": conclusion,
        "workflow_id": workflow or 10 + n,
        "event": event,
        "run_number": 1 + n,
        "head_repository": {"full_name": "Acme/widgets"}} for n, conclusion in enumerate(conclusions)]


class BothWrites(StubbedGh, unittest.TestCase):

    def setUp(self):
        self.stub_gh()

    def test_bad_arguments_exit_2(self):
        for helper in (REBASE, RERUN):
            for args, message in (
                ((), "usage:"),
                (("7",), "usage:"),
                (("7", OID, "--body"), "usage:"),
                (("12a", OID), "pr must be a number"),
                (("7", OID[:39]), "head oid must be a full")
            ):
                with self.subTest(helper=helper, args=args):
                    result = self.run_helper(helper, *args, runs=runs("failure"))
                    self.assert_refused(result, message, code=2)
        self.assertFalse(self.calls.exists(), "a bad argument still asked GitHub something")

    def test_a_foreign_pull_request_is_refused(self):
        for helper in (REBASE, RERUN):
            with self.subTest(helper=helper):
                foreign = self.run_helper(helper, "7", OID, view_body=view(login="someone"), runs=runs("failure"))
                self.assert_refused(foreign, "foreign: the author is someone")
                unsigned = self.run_helper(
                    helper,
                    "7",
                    OID,
                    commits_body=[commit(verified=False)],
                    runs=runs("failure"))
                self.assert_refused(unsigned, "carries no verified signature")

    def test_a_moved_head_is_refused(self):
        for helper in (REBASE, RERUN):
            with self.subTest(helper=helper):
                moved = self.run_helper(
                    helper,
                    "7",
                    OID,
                    view_body=view(oid=OTHER),
                    commits_body=[commit(sha=OTHER)],
                    runs=runs("failure"))
                self.assert_refused(moved, f"the head is {OTHER}, not {OID}")

    def test_cannot_say_is_refused(self):
        for helper in (REBASE, RERUN):
            with self.subTest(helper=helper):
                self.assert_refused(
                    self.run_helper(helper, "7", OID, commits_body="oops", runs=runs("failure")),
                    "cannot say: ")


class TheRebaseRequest(StubbedGh, unittest.TestCase):

    def setUp(self):
        self.stub_gh()

    def test_the_comment_body_is_fixed(self):
        result = self.run_helper(REBASE, "7", OID)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [["pr", "comment", "7", "--repo", "acme/widgets", "--body", "@dependabot rebase"]],
            self.writes())

    def test_no_argument_reaches_the_body(self):
        # The body is the one thing Dependabot acts on, so it is a literal and not built from anything.
        code = [line for line in (SCRIPTS / REBASE).read_text(encoding="utf-8").splitlines()
                if not line.lstrip().startswith("#")]
        comments = [line for line in code if "gh_once pr comment" in line]
        self.assertEqual(1, len(comments), "one comment")
        self.assertTrue(comments[0].rstrip().endswith("--body '@dependabot rebase'"), comments[0])

    def test_the_comment_s_own_exit_is_the_helper_s(self):
        self.assertEqual(1, self.run_helper(REBASE, "7", OID, STUB_WRITE_EXIT="1").returncode)


class TheHandOver(StubbedGh, unittest.TestCase):

    def setUp(self):
        self.stub_gh()

    def test_it_closes_the_pull_request_naming_the_harness_issue(self):
        result = self.run_helper(HAND, "7", OID, "77")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [[
                "pr",
                "close",
                "7",
                "--repo",
                "acme/widgets",
                "--comment",
                "Every file this changes is managed by alexander-shamray/blueprint-harness, so the bump is "
                "made there and reaches this repository with a harness sync: "
                "alexander-shamray/blueprint-harness#77."]],
            self.writes())

    def test_bad_arguments_exit_2(self):
        for args, message in (
            (("7", OID), "usage:"),
            (("7", OID, "77", "x"), "usage:"),
            (("7", OID, "0"), "harness issue must be"),
            (("7", OID, "77 x"), "harness issue must be"),
            (("x", OID, "77"), "pr must be a number"),
            (("7", "abc", "77"), "head oid must be")
        ):
            with self.subTest(args=args):
                self.assert_refused(self.run_helper(HAND, *args), message, code=2)
        self.assertFalse(self.calls.exists(), "a bad argument still asked GitHub something")

    def test_a_foreign_or_moved_pull_request_is_not_closed(self):
        self.assert_refused(
            self.run_helper(HAND, "7", OID, "77", view_body=view(login="someone")),
            "foreign: the author is someone")
        self.assert_refused(
            self.run_helper(HAND, "7", OID, "77", view_body=view(oid=OTHER), commits_body=[commit(sha=OTHER)]),
            f"the head is {OTHER}, not {OID}")

    def test_the_close_s_own_exit_is_the_helper_s(self):
        self.assertEqual(1, self.run_helper(HAND, "7", OID, "77", STUB_WRITE_EXIT="1").returncode)


class TheRerun(StubbedGh, unittest.TestCase):

    def setUp(self):
        self.stub_gh()

    def rerun(self, listed, **more):
        return self.run_helper(RERUN, "7", OID, runs=listed, **more)

    def test_rerun_reruns_only_failed_runs(self):
        result = self.rerun(runs("failure", "success", "cancelled"))
        self.assertEqual(0, result.returncode, result.stderr)
        # A cancelled run nothing stands beside is rerun whole: its jobs may have been skipped, not failed.
        self.assertEqual(
            [
                ["run", "rerun", "100", "--repo", "acme/widgets", "--failed"],
                ["run", "rerun", "102", "--repo", "acme/widgets"]],
            self.writes())
        self.assertEqual(["rerun 100", "rerun 102"], result.stdout.splitlines())

    def test_each_failed_conclusion_is_rerun_and_no_other(self):
        failed = ("failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale")
        others = ("success", "skipped", "neutral")
        result = self.rerun(runs(*failed, *others))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([str(100 + n) for n in range(len(failed))], [write[2] for write in self.writes()])

    def test_the_runs_are_read_for_this_head_in_this_repository(self):
        self.assertEqual(0, self.rerun(runs("failure")).returncode)
        asked = [line for line in self.calls.read_text(encoding="utf-8").splitlines() if "/actions/runs?" in line]
        self.assertEqual(1, len(asked), asked)
        self.assertIn(f"repos/acme/widgets/actions/runs?head_sha={OID}&", asked[0])

    def test_a_forks_run_at_the_commit_is_neither_rerun_nor_waited_for_nor_a_duplicates_cover(self):
        def fork(conclusion, of=5):
            foreign = {"id": 900, "run_number": 9, "head_repository": {"full_name": "someone/widgets"}}
            return [{**runs(conclusion, workflow=of)[0], **foreign}]

        for listed in (runs("failure") + fork("failure"), runs("failure") + fork(None)):
            with self.subTest(runs=listed):
                self.stub_gh()
                self.assertEqual(0, self.rerun(listed).returncode)
                self.assertEqual(["100"], [write[2] for write in self.writes()])
        self.stub_gh()
        self.assertEqual(0, self.rerun(runs("cancelled", workflow=5) + fork("success")).returncode)
        self.assertEqual([["run", "rerun", "100", "--repo", "acme/widgets"]], self.writes())
        gone = {**fork("failure")[0], "head_repository": None}
        self.stub_gh()
        self.assert_refused(self.rerun([gone]), "nothing to rerun", code=4)

    def test_a_cancelled_duplicate_is_left_alone_and_the_failed_run_is_rerun(self):
        for listed in (("cancelled", "failure", "cancelled"), ("failure", "cancelled"), ("cancelled", "failure")):
            with self.subTest(runs=listed):
                self.stub_gh()
                result = self.rerun(runs(*listed, workflow=5))
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual([str(100 + listed.index("failure"))], [write[2] for write in self.writes()])

    def test_of_runs_all_cancelled_the_last_is_rerun(self):
        self.assertEqual(0, self.rerun(runs("cancelled", "cancelled", workflow=5)).returncode)
        self.assertEqual([["run", "rerun", "101", "--repo", "acme/widgets"]], self.writes())

    def test_a_run_of_another_event_is_no_duplicate(self):
        listed = runs("cancelled", workflow=5) + [{**runs("success", workflow=5, event="push")[0], "id": 900}]
        self.assertEqual(0, self.rerun(listed).returncode)
        self.assertEqual(["100"], [write[2] for write in self.writes()])

    def test_every_failed_run_is_tried_and_the_ones_left_are_named_last(self):
        result = self.rerun(runs("failure", "failure", "timed_out"), STUB_SPENT="100")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(["100", "101", "102"], [write[2] for write in self.writes()])
        self.assertEqual(["rerun 101", "rerun 102"], result.stdout.splitlines())
        self.assertEqual(
            "not rerun: run 100 cannot be rerun; This workflow run cannot be retried",
            result.stderr.splitlines()[-1])

    def test_a_head_none_of_whose_runs_can_be_rerun_exits_4(self):
        result = self.rerun(runs("failure", "failure"), STUB_SPENT="100 101")
        self.assertEqual(4, result.returncode, result.stderr)
        self.assertEqual(2, len(self.writes()))
        for run in ("100", "101"):
            self.assertIn(f"run {run} cannot be rerun", result.stderr.splitlines()[-1])

    def test_a_403_that_is_not_about_the_run_is_no_run_past_its_rerun(self):
        # `gh` words every 403 alike: a limit or a token's lack must not send the head to a repair.
        for why in ("You have exceeded a secondary rate limit", "Resource not accessible by personal access token"):
            with self.subTest(why=why):
                result = self.rerun(runs("failure"), STUB_SPENT="100", STUB_SPENT_WHY=why)
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn(why, result.stderr)

    def test_a_duplicate_that_holds_a_failed_job_is_rerun_whole(self):
        # The list keeps that job's failure, so leaving its run alone would send the head to a repair unrerun.
        listed = runs("success", "cancelled", workflow=5)
        result = self.rerun(listed, STUB_FAILED_JOBS="101")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([["run", "rerun", "101", "--repo", "acme/widgets"]], self.writes())

    def test_a_duplicate_whose_jobs_cannot_be_read_is_no_answer(self):
        result = self.rerun(runs("success", "cancelled", workflow=5), STUB_JOBS_EXIT="1", GH_READ_PAUSES="")
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn("run 101: its jobs could not be read", result.stderr)

    def test_rerun_with_nothing_failed_exits_4(self):
        # Its red is a status or another app's check, which no rerun of a run changes.
        self.assert_refused(self.rerun(runs("success", "skipped")), "nothing to rerun", code=4)
        self.assert_refused(self.rerun([]), "nothing to rerun", code=4)

    def test_nothing_is_rerun_while_a_run_is_unfinished(self):
        # A job of the unfinished run may be the red one, and GitHub reruns nothing of a run still going.
        for listed in (("",), (None,), ("success", ""), ("failure", ""), ("", "cancelled")):
            with self.subTest(runs=listed):
                self.assert_refused(self.rerun(runs(*listed)), "nothing rerun yet: ", code=5)

    def test_a_run_list_that_did_not_arrive_is_refused(self):
        for body in (
            "oops",
            {"message": "Not Found"},
            [{**runs("failure")[0], "id": "1;id"}],
            ["failure"],
            [{"id": 1, "conclusion": "failure"}]
        ):
            with self.subTest(runs=body):
                self.assert_refused(self.rerun(body), "did not arrive as")
        self.assert_refused(self.rerun(runs("failure"), STUB_RUNS_EXIT="1"), "cannot read the workflow runs")

    def test_a_run_list_short_of_its_count_is_refused(self):
        self.assert_refused(self.rerun({"total_count": 2, "workflow_runs": runs("failure")}), "may be cut")

    def test_a_rerun_that_fails_another_way_exits_1_once_every_run_was_tried(self):
        result = self.rerun(runs("failure", "failure"), STUB_WRITE_EXIT="9")
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual(2, len(self.writes()))
        self.assertIn("not rerun: run 100: no reason given; run 101: no reason given", result.stderr)


class TheNightOverAnUnfinishedRun(StubbedGh, unittest.TestCase):
    """deps_run.py's pass over the real helper, so the exit the one gives is the one the other reads."""

    def test_a_red_head_waits_unrepaired_and_keeps_its_one_rerun(self):
        self.stub_gh()
        case, listed, repaired = self, [runs("")], []

        class Tools(FakeTools):
            def rerun(self, number, oid):
                result = case.run_helper(RERUN, str(number), oid, runs=listed[0])
                return result.returncode, (result.stderr or "").strip()

        state, tools = night_state(), Tools([red()], main={"build": "success"})

        def one_pass():
            deps.one_pass(state, tools, lambda run_pass, reds: repaired.extend(reds), False)

        for _ in range(2):
            one_pass()
        self.assertEqual([], repaired)
        self.assertEqual([], state["deps"]["rerun"])
        self.assertEqual(["wait"], state["deps"]["pass"])
        self.assertEqual(
            [(7, "wait", f"nothing rerun yet: a run of {OID} is unfinished")],
            facts(state["deps"]["events"]))
        listed[0] = runs("failure")
        one_pass()
        self.assertEqual([["run", "rerun", "100", "--repo", "acme/widgets", "--failed"]], self.writes())
        self.assertEqual([OID], state["deps"]["rerun"])
        self.assertEqual([], repaired)


if __name__ == "__main__":
    unittest.main()
