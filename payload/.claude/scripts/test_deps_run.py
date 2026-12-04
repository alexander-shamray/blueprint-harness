"""deps_run.py: how a Dependabot night sorts a pull request, what it does about it, and what it leaves written."""

import unittest

import deps_run as deps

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


if __name__ == "__main__":
    unittest.main()
