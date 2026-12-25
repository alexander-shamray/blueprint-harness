"""The conductor under GitHub's hourly API limit: what it still reads, what it holds back and what the owner is told.

The log is a scratch one, written as `gh_limit.note` writes it; no case asks GitHub anything.
"""

import os
import time
from unittest import mock

import conduct_board as cb
import conduct_run as cr
import gh_limit
import test_conduct_run
from test_conduct_board import BACKEND, step, wait


class Limited(test_conduct_run.Runs):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"GH_LIMIT_DIR": str(self.parent / "gh-limit")}))
        self.reset = int(time.time()) + 1500

    def spend(self, share, who="pr-checks.sh", count=3):
        gh_limit.note(who, count, "core", 50 * share, 5000, self.reset)

    def refill(self):
        for path in (self.parent / "gh-limit").glob("*.log"):
            path.unlink()


class NothingNewStarts(Limited):
    def test_no_night_starts_until_the_reset_and_the_owner_is_told_once(self):
        self.start()
        self.planned(step("s1"))
        self.spend(100)
        self.spend(100, "viewer", 9)
        told, held = self.wake()
        self.assertEqual("limit: tell the owner, once: GitHub's hourly API limit is spent until "
                         f"{gh_limit.clock(self.reset)}, asked most by viewer 9, pr-checks.sh 3; the run goes on by itself "
                         "then, and no new sign-in is needed", told)
        self.assertEqual(f"none: s1 could start, but {gh_limit.word(self.reset)}", held)
        self.assertEqual([held], self.wake())
        # It passes by itself, so it wakes nobody.
        self.assertEqual([], cb.rebalance(self.run_dir))
        self.assertIsNone(cb.free_change(self.run_dir))
        self.refill()
        self.assertEqual([f"launch s1 {BACKEND} --pairs 4"], self.wake())

    def test_a_limit_nearly_spent_holds_a_night_and_tells_nobody(self):
        self.start()
        self.planned(step("s1"))
        self.spend(94)
        self.assertEqual(["s1"], cb.rebalance(self.run_dir))
        self.spend(95)
        self.assertEqual([f"none: s1 could start, but {gh_limit.held()}"], self.wake())
        self.assertRegex(gh_limit.held(), "is 95 % used until")

    def test_with_nothing_running_it_waits_and_neither_surveys_nor_ends(self):
        self.start()
        self.spend(96)
        with mock.patch.object(cb, "survey", side_effect=AssertionError("asked GitHub")), \
                mock.patch.object(cb, "minutes", side_effect=AssertionError("asked GitHub")):
            self.assertEqual([f"none: {gh_limit.held()}"], self.wake())

    def test_a_merge_is_still_read_until_the_limit_is_spent(self):
        self.start()
        with mock.patch.object(cb, "automerge_again", return_value=["Q1 answered"]) as merges:
            self.spend(99)
            self.assertIn("Q1 answered", self.wake())
            self.spend(100)
            self.assertNotIn("Q1 answered", self.wake())
        self.assertEqual(1, merges.call_count)

    def test_status_names_the_first_three_that_asked(self):
        self.start()
        for who, count in (("a", 1), ("b", 4), ("c", 3), ("d", 2)):
            self.spend(20, who, count)
        self.assertIn(f"github limit: core 1000 of 5000 (20 %) until {gh_limit.clock(self.reset)}; asked most in the last "
                      "hour: b 4, c 3, d 2", self.main("status", "--run", self.run_name)[1].splitlines())

    def test_an_executor_idle_under_it_says_so(self):
        self.start()
        self.spend(97)
        why = cb.idle_seats(self.run_dir, [], {}, {})[0]["why"]
        self.assertEqual([(cb.LIMITED, gh_limit.held())], [(each["kind"], each["text"]) for each in why])


class ItsWaits(Limited):
    def test_a_condition_on_github_is_not_read_and_its_refusals_are_no_misses(self):
        self.start()
        self.planned(wait("s1", cond="pr-merged", number=7))
        self.wake()
        read = []

        def condition(repo, cond):
            read.append(len(self.slept))
            if len(read) == 1:
                self.spend(100)
                raise cb.Refusal(gh_limit.word(self.reset))
            return "met"
        # Past the misses that would have ended it.
        self.meanwhile = lambda: self.refill() if len(self.slept) == 2 * cr.MISSES else None
        with mock.patch.object(cr, "condition", condition):
            self.assertEqual((0, "ended s1"), self.helper("run", "s1"))
        self.assertEqual([0, 2 * cr.MISSES], read)
        self.assertEqual({2 * cr.POLL}, set(self.slept[:-1]))
        self.assertEqual("met", cb.load(self.run_dir, "children.json")["s1"]["outcome"])


class TheListener(Limited):
    # By the module, since a class imported by name is run here again.
    probe, listen = test_conduct_run.AListener.probe, test_conduct_run.AListener.listen

    def setUp(self):
        super().setUp()
        self.probes = []
        for name, value in (("_probe", self.probe), ("sync_due", lambda directory: None)):
            self.enterContext(mock.patch.object(cr, name, value))
        self.start(6, "--repos", BACKEND)
        self.issue(BACKEND, 1)
        cb.survey(self.run_dir)
        cb.news(self.run_dir)

    def test_it_wakes_the_session_once_to_tell_and_once_to_go_on_and_asks_nothing_between(self):
        self.spend(100)
        self.assertRegex(self.listen()[1], r"\Alimit: tell the owner, once: ")
        self.wake()
        self.meanwhile = lambda: self.refill() if len(self.slept) == 3 else None
        self.assertEqual((0, "start: GitHub's hourly limit holds nothing back any more"), self.listen())
        self.assertEqual([], self.probes)
        self.wake()
        self.assertFalse(cb.load(self.run_dir, "state.json")["limit_held"])

    def test_past_the_first_threshold_it_reads_half_as_often(self):
        self.spend(80)
        self.meanwhile = lambda: self.issue(BACKEND, 2, updated="2026-12-02T00:00:00Z") if len(self.slept) == 2 else None
        self.assertEqual((0, "news"), self.listen())
        # Two pauses of POLL make one of its waits, and the third sleep is the settling.
        self.assertEqual([cr.POLL, cr.POLL, cr.SETTLE], self.slept)
        self.assertEqual(2, len(self.probes))
