"""git-reword-pr.sh and commit-form.sh against the trailer helper's fixture: a bare remote, a checkout, a `gh` shim.

Each refusal is read with the branch and origin unmoved, and the first case is the rewrite that does go through.
"""

import os
import unittest
from pathlib import Path

from review_helpers import SCRIPTS, setUpModule  # noqa: F401
from test_git_pr_trailer_helpers import Fixture, sh
from test_git_trailer_pr import SPELLINGS

REWORD = SCRIPTS / "git-reword-pr.sh"
FORM = SCRIPTS / "commit-form.sh"
ROW = "OPEN\tfeat/x\tmain\tfalse"
FILE = "artifacts/pr/message.txt"
GOOD = "feat(x): one\n\nWhy `$HOME` and \"quotes\" — kept.\n\n# not a comment\n\nCo-Authored-By: C <c@example.invalid>\nPR: #7\n"


class Reworded(Fixture):
    def setUp(self):
        super().setUp()
        self.branch()
        Path(self.work, ".git", "info", "exclude").write_text("artifacts/\n", encoding="utf-8")
        # The middle one carries the subject the gate refuses, so there is a commit on each side of the rewrite.
        self.commit("zero", "docs: zero", trailer="PR: #7\n")
        self.commit("one", "feat: one", trailer="PR: #7\n")
        self.commit("two", "docs: two", trailer="PR: #7\n")
        self.bad = self.git("rev-parse", "HEAD~1")
        self.tip = self.git("rev-parse", "HEAD")
        self.message(GOOD)

    def message(self, text, rel=FILE):
        path = Path(self.work, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def reword(self, *args, row=ROW, **env):
        args = args or ("7", self.bad, FILE)
        quoted = " ".join(f"'{a}'" for a in args)
        return sh(
            f'cd "$WORK"\nbash "$HELPER" {quoted}',
            WORK=self.work,
            HELPER=str(REWORD),
            GH_ROW=row,
            PATH=self.shim + os.pathsep + os.environ["PATH"],
            **env)

    def on_origin(self):
        return sh('git -C "$R" rev-parse refs/heads/feat/x', R=f"{self.root}/remote.git").stdout.strip()

    def assert_refused(self, out, code, words):
        self.assertEqual(code, out.returncode, out.stderr)
        self.assertIn(words, out.stderr)
        self.assertEqual(self.tip, self.git("rev-parse", "HEAD"), "the branch moved")
        self.assertEqual(self.tip, self.on_origin(), "origin moved")


class TheRewrite(Reworded):
    def facts(self, rev):
        return self.git("log", "--format=%T|%an|%ae|%ad", f"origin/main..{rev}")

    def test_one_commit_below_the_tip_is_reworded_and_published_with_the_tree_as_it_was(self):
        out = self.reword()
        self.assertEqual(0, out.returncode, out.stderr)
        self.assertEqual(
            ["docs: two|#7", "feat(x): one|#7", "docs: zero|#7"],
            self.subjects_and_trailers("origin/main..HEAD"))
        self.assertEqual(GOOD.strip(), self.git("log", "-1", "--format=%B", "HEAD~1"))
        self.assertEqual(self.facts(self.tip), self.facts("HEAD"), "a tree or an author changed")
        self.assertEqual(
            self.git("rev-parse", f"{self.bad}^"),
            self.git("rev-parse", "HEAD~2"),
            "a commit below the reworded one was rewritten")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.on_origin())
        self.assertIn("the same tree", out.stdout)
        self.assertFalse(Path(self.work, FILE).exists(), "a later run could publish this message again")

    def test_the_tip_and_a_short_sha_are_taken(self):
        self.message("docs: second\r\n\r\nPR: #7\r\n")
        out = self.reword("7", self.tip[:12], FILE)
        self.assertEqual(0, out.returncode, out.stderr)
        self.assertEqual("docs: second\n\nPR: #7", self.git("log", "-1", "--format=%B"))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.on_origin())

    def test_the_repositorys_own_hooks_do_not_run_inside_the_rewrite(self):
        hook, marker = '"$WORK/.git/hooks/commit-msg"', '"$ROOT/hook-ran"'
        made = sh(f'printf "#!/bin/sh\\ntouch {marker}\\n" > {hook} && chmod +x {hook}', WORK=self.work, ROOT=self.root)
        self.assertEqual(0, made.returncode, made.stderr)
        out = self.reword()
        self.assertEqual(0, out.returncode, out.stderr)
        self.assertEqual(1, sh(f"test -e {marker}", ROOT=self.root).returncode, "the host's hook ran")
        # The control: the same hook does fire on a commit the helper did not make.
        self.git("commit", "-q", "--allow-empty", "-m", "docs: control")
        self.assertEqual(0, sh(f"test -e {marker}", ROOT=self.root).returncode, "the control hook never fired")

    def test_a_failed_push_says_which_helper_finishes_it(self):
        deny = 'git --git-dir="$ROOT/remote.git" config receive.denyNonFastForwards true'
        self.assertEqual(0, sh(deny, ROOT=self.root).returncode)
        out = self.reword()
        self.assertEqual(7, out.returncode, out.stderr)
        self.assertIn("git-push-force.sh", out.stderr)
        self.assertEqual(self.tip, self.on_origin())
        self.assertEqual(0, sh(deny.replace(" true", " false"), ROOT=self.root).returncode)
        forced = sh('cd "$WORK"\nbash "$HELPER"', WORK=self.work, HELPER=str(SCRIPTS / "git-push-force.sh"))
        self.assertEqual(0, forced.returncode, forced.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.on_origin())

    def test_a_rewrite_that_moves_the_tree_is_put_back(self):
        # A `git commit` that adds a file stands in for whatever a later git or filter might do to the replay.
        shim = Path(self.root, "git-shim.sh")
        shim.write_text(
            'git() {\n  command git "$@" || return\n  if [ "$1" = rebase ]; then\n'
            '    echo x > extra.txt; command git add extra.txt; command git commit -q -m "docs: extra"\n'
            "  fi\n}\n",
            encoding="utf-8",
            newline="\n")
        self.assert_refused(self.reword(BASH_ENV=shim.as_posix()), 6, "changed more than the message")


class TheRefusals(Reworded):
    def test_main_is_refused_however_it_is_spelled(self):
        for spelling in SPELLINGS:
            with self.subTest(spelling=spelling):
                self.git("update-ref", f"refs/heads/{spelling}", self.tip)
                self.git("symbolic-ref", "HEAD", f"refs/heads/{spelling}")
                self.assert_refused(self.reword(row=f"OPEN\t{spelling}\tmain\tfalse"), 3, "refusing to rewrite main")

    def test_a_message_the_commit_gate_would_refuse_rewrites_nothing(self):
        for text, words in (
            ("feat: one\n\nPR: #7\n", "outside /commit's form"),
            ("feat(x): one\n", "carries no `PR: #7` trailer"),
            ("feat(x): one\n\nPR: #8\n", "not `PR: #7`"),
            ("\n\n", "outside /commit's form")
        ):
            with self.subTest(text=text):
                self.message(text)
                out = self.reword()
                self.assert_refused(out, 9, words)
                self.assertTrue(Path(self.work, FILE).exists(), "the message is kept for the retry")

    def test_a_pull_request_that_is_not_this_branchs_open_one_is_refused(self):
        for row, words in (
            ("OPEN\tfeat/other\tmain\tfalse", "is for feat/other"),
            ("MERGED\tfeat/x\tmain\tfalse", "is MERGED, not OPEN"),
            ("OPEN\tfeat/x\trelease\tfalse", "not a same-repository one into main"),
            ("OPEN\tfeat/x\tmain\ttrue", "not a same-repository one into main")
        ):
            with self.subTest(row=row):
                self.assert_refused(self.reword(row=row), 3, words)

    def test_a_dirty_tree_is_refused(self):
        self.stray()
        self.assert_refused(self.reword(), 3, "not clean")

    def test_a_remote_that_differs_is_refused(self):
        self.git("commit", "-q", "--allow-empty", "-m", "docs: unpushed\n\nPR: #7")
        ahead = self.git("rev-parse", "HEAD")
        out = self.reword()
        self.assertEqual(4, out.returncode, out.stderr)
        self.assertIn("push or pull first", out.stderr)
        self.assertEqual((ahead, self.tip), (self.git("rev-parse", "HEAD"), self.on_origin()))

    def test_a_redirected_origin_is_refused(self):
        self.git("config", "--local", "remote.origin.pushurl", "https://example.invalid/x.git")
        self.assert_refused(self.reword(), 8, "a redirected force is not published")

    def test_a_merge_commit_is_refused(self):
        self.git("checkout", "-q", "-b", "side", "main")
        self.commit("side", "docs: side", push=False)
        self.git("checkout", "-q", "feat/x")
        self.git("merge", "-q", "--no-ff", "-m", "docs: merge", "side")
        self.git("push", "-q", "origin", "HEAD")
        self.tip = self.git("rev-parse", "HEAD")
        self.assert_refused(self.reword(), 5, "merge commit")

    def test_a_commit_outside_the_branch_is_refused(self):
        base = self.git("rev-parse", "main")
        for commit in (base, "0" * 40):
            with self.subTest(commit=commit):
                self.assert_refused(self.reword("7", commit, FILE), 4, "is not a commit of origin/main..feat/x")
        # A branch named in hex is a ref git would resolve first, and it points at the refused commit here.
        self.git("update-ref", "refs/heads/abcdef0", self.bad)
        self.assert_refused(self.reword("7", "abcdef0", FILE), 4, "is not a commit of")

    def test_the_arguments_are_checked_first(self):
        for args, words in (
            (("7", self.bad), "usage: git-reword-pr.sh"),
            (("x7", self.bad, FILE), "pr must be a number"),
            (("7", "HEAD~1", FILE), "hex characters"),
            (("7", self.bad[:6], FILE), "hex characters"),
            (("7", self.bad, "artifacts/pr/none.txt"), "missing: artifacts/pr/none.txt"),
            (("7", self.bad, "a.txt"), "a PR input lives under")
        ):
            with self.subTest(args=args):
                self.assert_refused(self.reword(*args), 2, words)


class TheFormIsReadBeforeAPush(Reworded):
    def form(self, *args):
        return sh(
            f'cd "$WORK"\nbash "$HELPER" {" ".join(args)}',
            WORK=self.work,
            HELPER=str(FORM),
            GH_ROW=ROW,
            PATH=self.shim + os.pathsep + os.environ["PATH"])

    def test_an_unpublished_subject_outside_the_form_is_named_and_no_trailer_is_asked_for(self):
        self.git("checkout", "-q", "-b", "feat/y", "main")
        self.commit("y", "feat(y): y", push=False)
        self.assertEqual(0, self.form().returncode)
        self.commit("z", "feat: z", push=False)
        out = self.form()
        self.assertEqual(1, out.returncode, out.stderr)
        self.assertIn('"feat: z" is outside /commit\'s form', out.stdout)
        self.assertNotIn("trailer", out.stdout)

    def test_a_number_asks_for_the_trailer_too(self):
        self.git("commit", "-q", "--allow-empty", "-m", "docs: bare")
        out = self.form("7")
        self.assertEqual(1, out.returncode, out.stderr)
        self.assertIn("carries no `PR: #7` trailer", out.stdout)
        self.assertIn('"feat: one"', out.stdout)

    def test_the_arguments_are_checked(self):
        for args, words in ((("7", "8"), "usage: commit-form.sh"), (("x",), "pr must be a number")):
            with self.subTest(args=args):
                out = self.form(*args)
                self.assertEqual(2, out.returncode)
                self.assertIn(words, out.stderr)


if __name__ == "__main__":
    unittest.main()
