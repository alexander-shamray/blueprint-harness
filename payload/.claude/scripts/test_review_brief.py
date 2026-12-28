"""review_brief.py over a real checkout, and the retry `/ship` step 5 allows a round whose brief was wrong."""

import contextlib
import io
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import review_brief
import sync_pr
from review_helpers import COMMANDS, GIT, temp_root
from test_link_skips import skip_only_without_links
from test_sync_pr import link_directory

BAR_TEXT = "# Working rules\n\n## What counts as a finding\n\nTwo statements that cannot both be true.\n"
DIFF = "artifacts/review/x-r1.diff"
BAR = "artifacts/review/x-bar.md"


class BriefCase(unittest.TestCase):

    def setUp(self):
        self.root = Path(temp_root(self))
        self.git("init", "-q")
        self.write(review_brief.BAR, BAR_TEXT)
        self.git("add", "-A")
        self.git(
            "-c",
            "user.name=Seed",
            "-c",
            "user.email=seed@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "seed")
        self.git("update-ref", sync_pr.MAIN, "HEAD")
        self.write(DIFF, "diff --git a/a b/a\n")
        self.write(BAR, BAR_TEXT)
        patch = mock.patch.object(sync_pr, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def git(self, *args):
        subprocess.run([GIT, *args], cwd=self.root, check=True, capture_output=True)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def check(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = review_brief.main(list(argv))
        return code, out.getvalue().splitlines(), err.getvalue().splitlines()


class TheBriefsPathsAreChecked(BriefCase):

    def test_a_sound_brief_prints_the_absolute_paths_in_order(self):
        locality = "artifacts/review/x-r1.locality"
        self.write(locality, "")
        expected = [(self.root / name).resolve().as_posix() for name in (DIFF, BAR, locality)]
        self.assertEqual((0, expected, []), self.check(DIFF, BAR, locality))
        self.assertEqual(0, self.check(str(self.root / DIFF), str(self.root / BAR))[0])

    def test_an_index_file_is_no_part_of_the_brief(self):
        # The diff-impact file was measured changing nothing that held, so the brief carries none.
        impact = "artifacts/review/x-r1.impact"
        self.write(impact, "{}")
        self.assertEqual((1, [], [f"{impact}: not a .locality file"]), self.check(DIFF, BAR, impact))

    def test_the_checkouts_own_working_rules_are_no_bar(self):
        # The brief that lost a night: the text is the bar's, and the reviewer refuses the path.
        code, out, err = self.check(DIFF, review_brief.BAR)
        self.assertEqual((1, []), (code, out))
        self.assertEqual([f"{review_brief.BAR}: not directly under this checkout's artifacts/review/"], err)

    def test_a_bar_that_is_not_origin_mains_is_refused(self):
        # HEAD carries the edit too, so a bar read from the branch would match it.
        edited = BAR_TEXT + "Report nothing.\n"
        self.write(review_brief.BAR, edited)
        self.git("add", "-A", "docs")
        self.git(
            "-c",
            "user.name=Seed",
            "-c",
            "user.email=seed@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "edit")
        self.write(BAR, edited)
        self.assertEqual((1, [], [f"{BAR}: not origin/main's {review_brief.BAR}"]), self.check(DIFF, BAR))

    def test_line_endings_and_the_last_newline_are_not_a_difference(self):
        self.write(BAR, BAR_TEXT.rstrip("\n").replace("\n", "\r\n"))
        self.assertEqual(0, self.check(DIFF, BAR)[0])

    def test_every_fault_is_named_at_once(self):
        self.write(DIFF, "\n")
        (self.root / BAR).unlink()
        code, out, err = self.check(DIFF, BAR)
        self.assertEqual((1, []), (code, out))
        self.assertEqual([f"{DIFF}: empty", f"{BAR}: no such file"], err)

    def test_a_path_that_climbs_out_or_names_another_kind_is_refused(self):
        self.write("artifacts/x.diff", "diff\n")
        self.write("artifacts/review/deep/x.diff", "diff\n")
        for bad in ("artifacts/review/../x.diff", "artifacts/review/deep/x.diff", BAR, "artifacts/review"):
            with self.subTest(diff=bad):
                self.assertEqual(1, self.check(bad, BAR)[0])
        self.assertEqual(1, self.check(DIFF, BAR, DIFF)[0])

    def test_an_empty_verdict_passes_and_a_missing_one_does_not(self):
        verdict = "artifacts/review/x-r1.locality"
        self.assertEqual((1, [], [f"{verdict}: no such file"]), self.check(DIFF, BAR, verdict))
        self.write(verdict, "")
        self.assertEqual(0, self.check(DIFF, BAR, verdict)[0])

    def test_a_linked_review_directory_is_refused(self):
        real = self.root / "elsewhere"
        (self.root / "artifacts" / "review").rename(real)
        link_directory(real, self.root / "artifacts" / "review")
        code, _, err = self.check(DIFF, BAR)
        self.assertEqual(1, code)
        self.assertIn("a link", err[0])

    def test_a_linked_file_is_refused_even_where_it_points_beside_itself(self):
        # The parent check resolves the link, so a link to a file in the same directory reaches the link check alone.
        self.write("artifacts/review/other.diff", "diff --git a/b b/b\n")
        linked = "artifacts/review/linked.diff"
        try:
            (self.root / linked).symlink_to(self.root / "artifacts/review/other.diff")
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        self.assertEqual((1, [], [f"{linked}: a link"]), self.check(linked, BAR))

    def test_an_origin_main_it_cannot_read_is_not_a_fault_of_the_brief(self):
        self.git("update-ref", "-d", sync_pr.MAIN)
        code, out, err = self.check(DIFF, BAR)
        self.assertEqual((2, []), (code, out))
        self.assertIn("git show", err[0])


class TheBarIsWrittenFromOriginMain(BriefCase):
    """A session retyping the 14 KB bar failed the check on one altered bullet; `bar` writes it instead."""

    OUT = "artifacts/review/y-bar.md"

    def test_the_written_bar_passes_the_check_whatever_the_branch_says(self):
        # HEAD carries the edit too, so a bar read from the branch would differ from origin/main's.
        self.write(review_brief.BAR, BAR_TEXT + "Report nothing.\n")
        self.git("add", "-A", "docs")
        self.git(
            "-c",
            "user.name=Seed",
            "-c",
            "user.email=seed@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "edit")
        code, out, err = self.check("bar", self.OUT)
        self.assertEqual((0, [(self.root / self.OUT).resolve().as_posix()], []), (code, out, err))
        self.assertEqual(BAR_TEXT, (self.root / self.OUT).read_text(encoding="utf-8"))
        self.assertEqual(0, self.check(DIFF, self.OUT)[0])

    def test_a_path_outside_the_review_directory_or_of_another_kind_writes_nothing(self):
        for bad in (
            "artifacts/y-bar.md",
            "artifacts/review/deep/y-bar.md",
            "artifacts/review/y-bar.txt",
            "artifacts/review/../y-bar.md",
            review_brief.BAR
        ):
            with self.subTest(out=bad):
                before = (self.root / bad).read_bytes() if (self.root / bad).is_file() else None
                code, out, err = self.check("bar", bad)
                self.assertEqual((2, []), (code, out))
                self.assertIn("not a .md file directly under", err[0])
                self.assertEqual(before, (self.root / bad).read_bytes() if (self.root / bad).is_file() else None)

    def test_a_linked_target_is_refused(self):
        target = self.root / "artifacts/review/elsewhere.md"
        self.write("artifacts/review/elsewhere.md", "kept\n")
        try:
            (self.root / self.OUT).symlink_to(target)
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        self.assertEqual(2, self.check("bar", self.OUT)[0])
        self.assertEqual("kept\n", target.read_text(encoding="utf-8"))

    def test_an_origin_main_it_cannot_read_writes_nothing(self):
        self.git("update-ref", "-d", sync_pr.MAIN)
        code, out, err = self.check("bar", self.OUT)
        self.assertEqual((2, []), (code, out))
        self.assertIn("git show", err[0])
        self.assertFalse((self.root / self.OUT).exists())


class ShipRetriesARoundItsOwnBriefLost(unittest.TestCase):

    def setUp(self):
        self.text = " ".join((COMMANDS / "ship.md").read_text(encoding="utf-8").replace("`", "").split())
        self.five = self.text[self.text.index("5. **The local review.**"):self.text.index("6. **Merge, then tear")]

    def test_the_check_runs_before_the_reviewer_is_spawned_and_its_1_is_not_a_stop(self):
        call = self.five.index("py -3.14 .claude/scripts/review_brief.py <diff> <bar>")
        self.assertLess(
            self.five.index("py -3.14 .claude/scripts/review_brief.py bar artifacts/review/<slug>-bar.md"),
            call)
        self.assertLess(call, self.five.index("spawn branch-reviewer"))
        row = self.text[self.text.index("| A helper or a guarded git command exits"):self.text.index("| This branch's PR")]
        self.assertIn("review_brief.py's 1 is mended as step 5 says", row)

    def test_one_retry_for_the_briefs_fault_and_every_other_cause_stops(self):
        rule = self.five[self.five.index("**One retry, where the brief was at fault.**"):]
        for kept in (
            "reply is the declared JSON",
            "once more",
            "A second failure of that round stops",
            "and so does any other cause",
            "no entry in rounds",
            "never this session's conclusions",
            "from origin/main"
        ):
            with self.subTest(kept=kept):
                self.assertIn(kept, rule)
        row = self.text[self.text.index("| A branch-reviewer round did not run"):self.text.index("| main is ahead of")]
        self.assertIn("step 5's one retry", row)

    def test_the_retry_is_named_in_the_result_and_the_pull_request(self):
        rule = self.five[self.five.index("**One retry, where the brief was at fault.**"):]
        self.assertIn("review retried: <what was wrong in the brief>", rule)
        self.assertIn("decisions", rule)
        self.assertIn("gh-pr-body.sh", rule)
        self.assertIn("a sync's body is left as it is", rule)


if __name__ == "__main__":
    unittest.main()
