"""The viewer under GitHub's hourly API limit: a row beside the other limits, and fewer questions of its own."""

import os
import tempfile
import time
import unittest
from unittest import mock

from viewer import read_pulls, read_resources, run_viewer as rv
import conduct_board
from harness_sync import weekly_limit
import gh_limit
import sync_pr


class TheLimit(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GH_LIMIT_DIR": held.name}))
        self.reset = int(time.time()) + 1500
        self.asked = []

    def spend(self, share, who="pr-checks.sh", count=4):
        gh_limit.note(who, count, "core", 50 * share, 5000, self.reset)

    def pulls(self, read=None):
        """(what one reading left, in how many seconds the next is due)."""
        pulls = read_pulls.Pulls(read or (lambda *args: self.asked.append(args) or {"labels": {}}))
        entry = {"due": 0, "found": {}, "why": ""}
        pulls._ask(entry, "root", "path", "o/r")
        return entry, round(entry["due"] - time.monotonic())

    def test_its_row_has_the_shape_of_the_others_and_names_who_asked(self):
        self.assertEqual([], read_resources.api_limit())
        # The window is 35 minutes old, so 26 percent last to its reset and 80 do not; past 95 only a merge's reads go on.
        lasts, short = "хватит до сброса ", "пауза около "
        for share, level, said in ((26, "ok", lasts), (80, "pause", short), (95, "pause", short), (100, "pause", short)):
            self.spend(share)
            with self.subTest(share=share):
                row, = read_resources.api_limit()
                self.assertEqual(set(weekly_limit._shown("ok", "x", ["y"])), set(row))
                self.assertEqual((level, 100 - share, "GitHub за час"), (row["level"], row["left"], row["name"]))
                self.assertTrue(row["detail"].startswith(said), row)
                self.assertIn(", больше всех спрашивали: pr-checks.sh ", row["detail"])

    def test_a_refusal_that_names_no_reset_is_red(self):
        gh_limit.note("pr-checks.sh", 0, "unknown", 1, 1, self.reset)
        [row] = read_resources.api_limit()
        self.assertEqual(("bad", None), (row["level"], row["even"]))
        self.assertIn(
            f"не сказал, когда сбросит лимит, следующая попытка в {gh_limit.clock(self.reset)}",
            row["detail"])

    def test_the_page_asks_less_and_then_nothing(self):
        self.assertEqual(read_pulls.PULLS_EVERY, self.pulls()[1])
        self.spend(80)
        self.assertEqual(read_pulls.PULLS_EVERY * read_pulls.PULLS_SLOWER, self.pulls()[1])
        self.assertEqual(2, len(self.asked))
        self.spend(95)
        entry, _ = self.pulls()
        self.assertEqual(2, len(self.asked))
        self.assertEqual({}, entry["found"])
        self.assertIn(f"не спрашивают до {gh_limit.clock(self.reset)}", entry["why"])

    def test_an_executor_it_keeps_idle_is_told_of_in_the_pages_words(self):
        self.spend(96)
        board = conduct_board
        idle = [{"why": [{"kind": board.LIMITED, "text": "GitHub's"}, {"kind": "held", "text": "as it is"}]}]
        runs = rv.Runs("root", "projects")
        with mock.patch.object(board, "pool_facts", return_value={"idle": idle}):
            words = [why["text"] for why in runs._pool("run")["idle"][0]["why"]]
        self.assertEqual([read_pulls.unasked(), "as it is"], words)

    def test_a_reading_the_limit_refused_says_so_in_the_pages_words(self):
        def refused(*_):
            self.spend(100)
            raise sync_pr.Refusal("gh api x failed: limit until 18:43")
        self.assertIn("использован на 100 %", self.pulls(refused)[0]["why"])


if __name__ == "__main__":
    unittest.main()
