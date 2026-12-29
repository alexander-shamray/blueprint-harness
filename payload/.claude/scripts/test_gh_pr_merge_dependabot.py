"""`gh-pr-merge-dependabot.sh` merges a pull request nobody reviewed, so every refusal has a case.

A refusal is asserted by its message and by no merge reaching the stubbed `gh`: an exit code alone stays red when the
guard is deleted and the helper fails for another reason.
"""

import re
import unittest

from review_helpers import SCRIPTS, setUpModule  # noqa: F401
from test_dependabot_own import OID, OTHER, StubbedGh, commit, view

HELPER = "gh-pr-merge-dependabot.sh"


def run(name="ci", status="COMPLETED", conclusion="SUCCESS"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def context(name="legacy", state="SUCCESS"):
    return {"__typename": "StatusContext", "context": name, "state": state}


def rollup(*checks, merge_state="CLEAN", oid=OID):
    return {"headRefOid": oid, "mergeStateStatus": merge_state, "statusCheckRollup": list(checks)}


class ADependabotMerge(StubbedGh, unittest.TestCase):
    def setUp(self):
        self.stub_gh()

    def merge(self, *args, checks=None, **more):
        args = args or ("7", OID)
        return self.run_helper(HELPER, *args, rollup=rollup(run()) if checks is None else checks, **more)


class TheDependabotMerge(ADependabotMerge):
    def test_a_green_own_pull_request_merges(self):
        # The positive control: without it every refusal below passes on a helper that can no longer merge.
        result = self.merge()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [["pr", "merge", "--rebase", "--repo", "acme/widgets", "--match-head-commit", OID, "7"]],
            self.writes())

    def test_the_merge_s_own_exit_is_the_helper_s(self):
        result = self.merge(STUB_WRITE_EXIT="1")
        self.assertEqual(1, result.returncode, result.stderr)

    def test_a_head_that_moved_is_refused(self):
        # The night lists a head and merges later; the oid it listed is the only head it read as green.
        moved = self.merge(view_body=view(oid=OTHER), commits_body=[commit(sha=OTHER)], checks=rollup(run(), oid=OTHER))
        self.assert_refused(moved, f"the head is {OTHER}, not {OID}")

    def test_a_head_that_moved_between_the_two_reads_is_refused(self):
        self.assert_refused(self.merge(checks=rollup(run(), oid=OTHER)), f"the head is {OTHER}, not {OID}")

    def test_a_foreign_pull_request_is_refused(self):
        self.assert_refused(self.merge(view_body=view(login="someone")), "foreign: the author is someone")
        self.assert_refused(self.merge(commits_body=[commit(committer="dev@example.com")]), "foreign: commit")

    def test_cannot_say_is_refused(self):
        self.assert_refused(self.merge(commits_body="oops"), "cannot say: ")
        self.assert_refused(self.merge(STUB_VIEW_EXIT="1"), "cannot say: ")

    def test_a_merge_state_other_than_clean_is_refused(self):
        for state in ("BLOCKED", "BEHIND", "DIRTY", "UNSTABLE", "UNKNOWN", "HAS_HOOKS", "DRAFT"):
            with self.subTest(state=state):
                self.assert_refused(
                    self.merge(checks=rollup(run(), merge_state=state)),
                    f"its merge state is {state}, not CLEAN")

    def test_each_failed_conclusion_refuses(self):
        for conclusion in ("FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE"):
            with self.subTest(conclusion=conclusion):
                self.assert_refused(
                    self.merge(checks=rollup(run(), run("build", conclusion=conclusion))),
                    f"check build ended {conclusion}")
        for state in ("ERROR", "FAILURE"):
            with self.subTest(context=state):
                self.assert_refused(
                    self.merge(checks=rollup(run(), context(state=state))),
                    f"check legacy ended {state}")

    def test_an_unsettled_check_refuses(self):
        for status in ("IN_PROGRESS", "QUEUED", "WAITING", "PENDING", "REQUESTED"):
            with self.subTest(status=status):
                self.assert_refused(
                    self.merge(checks=rollup(run(), run("build", status=status, conclusion=None))),
                    "check build is not settled")
        for state in ("PENDING", "EXPECTED"):
            with self.subTest(context=state):
                self.assert_refused(
                    self.merge(checks=rollup(run(), context(state=state))),
                    "check legacy is not settled")

    def test_a_completed_check_with_no_conclusion_refuses(self):
        self.assert_refused(self.merge(checks=rollup(run(), run("build", conclusion=None))), "check build ended")

    def test_a_conclusion_this_helper_does_not_know_refuses(self):
        self.assert_refused(
            self.merge(checks=rollup(run(), run("build", conclusion="SHINY"))),
            "check build ended SHINY")
        self.assert_refused(
            self.merge(checks=rollup(run(), {"__typename": "Other", "name": "x"})),
            "of a kind this helper does not know")

    def test_skipped_and_neutral_do_not_refuse(self):
        checks = rollup(run(), run("docs", conclusion="SKIPPED"), run("lint", conclusion="NEUTRAL"), context())
        result = self.merge(checks=checks)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(1, len(self.writes()))

    def test_no_checks_at_all_refuses(self):
        self.assert_refused(self.merge(checks=rollup()), "no check has run on this head")

    def test_checks_that_were_all_skipped_refuse(self):
        # Skipped is settled and not failed, and nothing skipped is evidence that the bump builds.
        checks = rollup(run("docs", conclusion="SKIPPED"), run("lint", conclusion="NEUTRAL"))
        self.assert_refused(self.merge(checks=checks), "no check succeeded")

    def test_checks_that_did_not_arrive_refuse(self):
        for body in (
            "oops",
            [],
            {"headRefOid": OID, "mergeStateStatus": "CLEAN", "statusCheckRollup": None},
            rollup("ci")
        ):
            with self.subTest(rollup=body):
                self.assert_refused(self.merge(checks=body), "is not settled green")

    def test_an_unresolvable_repository_stops_the_helper(self):
        self.assert_refused(self.merge(STUB_OWNER=""), "resolved to nothing")
        self.assert_refused(self.merge(STUB_OWNER_EXIT="1"), "cannot resolve this checkout")

    def test_the_reads_are_aimed_at_this_repository(self):
        self.assertEqual(0, self.merge().returncode)
        asked = [line for line in self.calls.read_text(encoding="utf-8").splitlines() if line.startswith("pr view")]
        self.assertEqual(2, len(asked), asked)
        for line in asked:
            self.assertIn("pr view 7 --repo acme/widgets", line)

    def test_the_helper_never_takes_admin(self):
        text = (SCRIPTS / HELPER).read_text(encoding="utf-8")
        code = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        merges = [line for line in code if "gh_once pr merge" in line]
        self.assertEqual(1, len(merges), "one endpoint, one merge")
        self.assertEqual(["--rebase"], re.findall(r"gh_once pr merge (--merge|--squash|--rebase)", merges[0]))
        self.assertIn('--match-head-commit "$oid"', merges[0])
        self.assertNotIn("--admin", " ".join(code))
        self.assertNotIn("--auto", " ".join(code))

    def test_bad_arguments_exit_2(self):
        for args in ((), ("7",), ("7", OID, "--admin")):
            with self.subTest(args=args):
                self.assert_refused(self.run_helper(HELPER, *args, rollup=rollup(run())), "usage:", code=2)
        for args, message in (
            (("12a", OID), "pr must be a number"),
            (("--admin", OID), "pr must be a number"),
            (("7", OID[:39]), "head oid must be a full"),
            (("7", "A" * 40), "head oid must be a full"),
            (("7", "--admin"), "head oid must be a full")
        ):
            with self.subTest(args=args):
                self.assert_refused(self.merge(*args), message, code=2)
        self.assertFalse(self.calls.exists(), "a bad argument still asked GitHub something")


class ACheckWithMoreThanOneRunIsReadAtItsNewest(ADependabotMerge):
    """A rollup keeps each run's checks, a cancelled duplicate's among them."""

    # Gates' concurrency group cancels the run on `opened` once `labeled` starts another, and the rollup keeps both
    # runs' check runs; read raw, the cancelled one held every Dependabot bump short of green.
    OLDER, NEWER = "2026-12-10T01:00:00Z", "2026-12-10T01:00:05Z"

    @staticmethod
    def started(at, workflow="Gates", **kw):
        return {**run("gates", **kw), "workflowName": workflow, "startedAt": at}

    def test_a_check_superseded_on_the_same_head_is_read_at_its_newest_run(self):
        result = self.merge(checks=rollup(
            run(),
            self.started(self.OLDER, conclusion="CANCELLED"),
            self.started(self.NEWER)))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(1, len(self.writes()))

    @staticmethod
    def of(run_id, name="gates", conclusion="SUCCESS", **more):
        """A check of one run of Gates, which started later the higher its id."""
        return {
            **run(name, conclusion=conclusion),
            "workflowName": "Gates",
            "startedAt": f"2026-12-10T01:00:{run_id}Z",
            "detailsUrl": f"https://github.com/acme/widgets/actions/runs/{run_id}/job/{run_id}1",
            **more}

    def test_a_clean_head_with_a_cancelled_duplicate_merges_whichever_started_last(self):
        for finished, cancelled in ((12, 11), (11, 12)):
            with self.subTest(finished=finished):
                self.stub_gh()
                # The job the cancelled run never expanded has a name no finished run gives.
                result = self.merge(checks=rollup(
                    self.of(finished),
                    self.of(cancelled, conclusion="CANCELLED"),
                    self.of(cancelled, "suite ${{ matrix.os }}", "CANCELLED")))
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(1, len(self.writes()))

    def test_a_cancelled_duplicate_s_other_checks_hide_no_failure(self):
        # Its skipped or passed job is the newer check of that name, and the run it belongs to counts for nothing.
        for word in ("SKIPPED", "SUCCESS"):
            with self.subTest(word=word):
                checks = rollup(
                    self.of(11, "build", "FAILURE"),
                    self.of(11),
                    self.of(12, "build", word),
                    self.of(12, conclusion="CANCELLED"))
                self.assert_refused(self.merge(checks=checks), "check build ended FAILURE")

    def test_a_run_that_failed_and_cancelled_its_own_jobs_is_no_duplicate(self):
        checks = rollup(self.of(11), self.of(12, conclusion="CANCELLED"), self.of(12, "build", "FAILURE"))
        self.assert_refused(self.merge(checks=checks), "check build ended FAILURE")

    def test_a_cancelled_run_with_no_other_of_its_workflow_refuses(self):
        other = {**self.of(12), "workflowName": "ci"}
        self.assert_refused(
            self.merge(checks=rollup(other, self.of(11, conclusion="CANCELLED"))),
            "check gates ended CANCELLED")

    def test_a_cancelled_check_the_other_run_has_none_of_refuses(self):
        # Two workflows may share a display name, and two events of one workflow may run other jobs.
        checks = rollup(self.of(11), self.of(12, conclusion="CANCELLED"), self.of(12, "e2e", "CANCELLED"))
        self.assert_refused(self.merge(checks=checks), "check e2e ended CANCELLED")

    def test_a_cancelled_job_is_covered_by_the_ones_it_would_have_become(self):
        # A matrix and a called workflow are one check until they start.
        checks = rollup(
            self.of(11, "suite (ubuntu)"),
            self.of(11, "ci / build"),
            self.of(12, "suite", "CANCELLED"),
            self.of(12, "ci", "CANCELLED"))
        result = self.merge(checks=checks)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_of_runs_all_cancelled_the_last_refuses(self):
        checks = rollup(run(), self.of(11, conclusion="CANCELLED"), self.of(12, conclusion="CANCELLED"))
        self.assert_refused(self.merge(checks=checks), "check gates ended CANCELLED")

    def test_a_newest_run_that_failed_refuses_over_an_older_pass(self):
        checks = rollup(run(), self.started(self.OLDER), self.started(self.NEWER, conclusion="FAILURE"))
        self.assert_refused(self.merge(checks=checks), "check gates ended FAILURE")

    def test_a_newer_run_not_yet_started_is_unsettled(self):
        # Before GitHub has started it, it is not settled, rather than the older run's verdict.
        queued = {**run("gates", status="QUEUED", conclusion=None), "workflowName": "Gates", "startedAt": None}
        self.assert_refused(
            self.merge(checks=rollup(run(), self.started(self.OLDER), queued)),
            "check gates is not settled")

    def test_a_forks_run_at_the_commit_answers_for_nothing(self):
        def listed(*ids, owner="someone/widgets"):
            return [{"id": id_, "head_repository": {"full_name": owner}} for id_ in ids]

        # Its later pass hides no failure, its failure holds no green head, and by itself it is no check at all.
        red = rollup(self.of(11, conclusion="FAILURE"), self.of(12))
        self.assert_refused(self.merge(checks=red, runs=listed(12)), "check gates ended FAILURE")
        self.assert_refused(self.merge(checks=rollup(self.of(12)), runs=listed(12)), "no check has run")
        green = rollup(self.of(11), self.of(12, conclusion="FAILURE"))
        own = listed(11, owner="Acme/Widgets")
        result = self.merge(checks=green, runs=own + listed(12))
        self.assertEqual((0, 1), (result.returncode, len(self.writes())), result.stderr)

    def test_a_head_whose_runs_cannot_be_read_is_refused(self):
        for more in ({"STUB_RUNS_EXIT": "1"}, {"runs": {"total_count": 2, "workflow_runs": []}}):
            with self.subTest(more=more):
                self.assert_refused(self.merge(checks=rollup(self.of(11)), **more), "cannot read the checks")

    def test_a_check_of_that_name_in_another_workflow_is_another_check(self):
        other = self.started(self.NEWER, workflow="ci", conclusion="FAILURE")
        self.assert_refused(
            self.merge(checks=rollup(run(), self.started(self.OLDER), other)),
            "check gates ended FAILURE")


if __name__ == "__main__":
    unittest.main()
