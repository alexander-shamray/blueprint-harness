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


class TheDependabotMerge(StubbedGh, unittest.TestCase):

    def setUp(self):
        self.stub_gh()

    def merge(self, *args, checks=None, **more):
        args = args or ("7", OID)
        return self.run_helper(HELPER, *args, rollup=rollup(run()) if checks is None else checks, **more)

    def test_a_green_own_pull_request_merges(self):
        # The positive control: without it every refusal below passes on a helper that can no longer merge.
        result = self.merge()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([["pr", "merge", "--rebase", "--repo", "acme/widgets", "--match-head-commit", OID, "7"]],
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
                self.assert_refused(self.merge(checks=rollup(run(), merge_state=state)),
                                    f"its merge state is {state}, not CLEAN")

    def test_each_failed_conclusion_refuses(self):
        for conclusion in ("FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE"):
            with self.subTest(conclusion=conclusion):
                self.assert_refused(self.merge(checks=rollup(run(), run("build", conclusion=conclusion))),
                                    f"check build ended {conclusion}")
        for state in ("ERROR", "FAILURE"):
            with self.subTest(context=state):
                self.assert_refused(self.merge(checks=rollup(run(), context(state=state))),
                                    f"check legacy ended {state}")

    def test_an_unsettled_check_refuses(self):
        for status in ("IN_PROGRESS", "QUEUED", "WAITING", "PENDING", "REQUESTED"):
            with self.subTest(status=status):
                self.assert_refused(self.merge(checks=rollup(run(), run("build", status=status, conclusion=None))),
                                    "check build is not settled")
        for state in ("PENDING", "EXPECTED"):
            with self.subTest(context=state):
                self.assert_refused(self.merge(checks=rollup(run(), context(state=state))),
                                    "check legacy is not settled")

    def test_a_completed_check_with_no_conclusion_refuses(self):
        self.assert_refused(self.merge(checks=rollup(run(), run("build", conclusion=None))), "check build ended")

    def test_a_conclusion_this_helper_does_not_know_refuses(self):
        self.assert_refused(self.merge(checks=rollup(run(), run("build", conclusion="SHINY"))),
                            "check build ended SHINY")
        self.assert_refused(self.merge(checks=rollup(run(), {"__typename": "Other", "name": "x"})),
                            "of a kind this helper does not know")

    def test_skipped_and_neutral_do_not_refuse(self):
        checks = rollup(run(), run("docs", conclusion="SKIPPED"), run("lint", conclusion="NEUTRAL"), context())
        result = self.merge(checks=checks)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(1, len(self.writes()))

    # Gates' concurrency group cancels the run on `opened` once `labeled` starts another, and the rollup keeps both
    # runs' check runs; read raw, the cancelled one held every Dependabot bump short of green.
    OLDER, NEWER = "2026-12-10T01:00:00Z", "2026-12-10T01:00:05Z"

    @staticmethod
    def started(at, workflow="Gates", **kw):
        return {**run("gates", **kw), "workflowName": workflow, "startedAt": at}

    def test_a_check_superseded_on_the_same_head_is_read_at_its_newest_run(self):
        result = self.merge(checks=rollup(run(), self.started(self.OLDER, conclusion="CANCELLED"),
                                          self.started(self.NEWER)))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(1, len(self.writes()))

    def test_a_newest_run_that_failed_refuses_over_an_older_pass(self):
        checks = rollup(run(), self.started(self.OLDER), self.started(self.NEWER, conclusion="FAILURE"))
        self.assert_refused(self.merge(checks=checks), "check gates ended FAILURE")

    def test_a_newer_run_not_yet_started_is_unsettled(self):
        # Before GitHub has started it, it is not settled, rather than the older run's verdict.
        queued = {**run("gates", status="QUEUED", conclusion=None), "workflowName": "Gates", "startedAt": None}
        self.assert_refused(self.merge(checks=rollup(run(), self.started(self.OLDER), queued)),
                            "check gates is not settled")

    def test_a_check_of_that_name_in_another_workflow_is_another_check(self):
        other = self.started(self.NEWER, workflow="ci", conclusion="FAILURE")
        self.assert_refused(self.merge(checks=rollup(run(), self.started(self.OLDER), other)),
                            "check gates ended FAILURE")

    def test_no_checks_at_all_refuses(self):
        self.assert_refused(self.merge(checks=rollup()), "no check has run on this head")

    def test_checks_that_were_all_skipped_refuse(self):
        # Skipped is settled and not failed, and nothing skipped is evidence that the bump builds.
        checks = rollup(run("docs", conclusion="SKIPPED"), run("lint", conclusion="NEUTRAL"))
        self.assert_refused(self.merge(checks=checks), "no check succeeded")

    def test_checks_that_did_not_arrive_refuse(self):
        for body in ("oops", [], {"headRefOid": OID, "mergeStateStatus": "CLEAN", "statusCheckRollup": None},
                     rollup("ci")):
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
        merges = [line for line in code if "gh pr merge" in line]
        self.assertEqual(1, len(merges), "one endpoint, one merge")
        self.assertEqual(["--rebase"], re.findall(r"gh pr merge (--merge|--squash|--rebase)", merges[0]))
        self.assertIn('--match-head-commit "$oid"', merges[0])
        self.assertNotIn("--admin", " ".join(code))
        self.assertNotIn("--auto", " ".join(code))

    def test_bad_arguments_exit_2(self):
        for args in ((), ("7",), ("7", OID, "--admin")):
            with self.subTest(args=args):
                self.assert_refused(self.run_helper(HELPER, *args, rollup=rollup(run())), "usage:", code=2)
        for args, message in ((("12a", OID), "pr must be a number"), (("--admin", OID), "pr must be a number"),
                              (("7", OID[:39]), "head oid must be a full"), (("7", "A" * 40), "head oid must be a full"),
                              (("7", "--admin"), "head oid must be a full")):
            with self.subTest(args=args):
                self.assert_refused(self.merge(*args), message, code=2)
        self.assertFalse(self.calls.exists(), "a bad argument still asked GitHub something")


if __name__ == "__main__":
    unittest.main()
