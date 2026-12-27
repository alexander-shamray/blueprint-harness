"""gh-pr-body.sh: the description of this branch's open pull request, replaced from a file.

A stub `gh` first on PATH answers the reads and records the update, so a refusal that regressed records a write rather
than making one.
"""

import os
import subprocess
import textwrap
import unittest
from pathlib import Path

from pr_body_rows import rows
from review_helpers import BASH, GH_STUB, SCRIPTS, setUpModule, sign_nothing, temp_root  # noqa: F401
from test_git_trailer_pr import SPELLINGS

HELPER = SCRIPTS / "gh-pr-body.sh"
BODY = "artifacts/pr/body.md"
TABLE = "| | |\n|---|---|\n| Class | A |\n| Touch set | `src/**` |\n"
LIVE = "Opening.\n\n" + TABLE + "\nCloses #5\n"
FIXED = "Opening, “quoted”.\n\n" + TABLE + "| Closes | #5 (high) |\n\nCloses #5\n"


class PrBodyHelper(unittest.TestCase):
    def setUp(self):
        sign_nothing(self)
        self.dir = Path(temp_root(self))
        self.repo = self.dir / "repo"
        self.git("init", "-q", "-b", "feat/x", str(self.repo), cwd=self.dir)
        (self.repo / ".gitignore").write_text("artifacts/\n", encoding="utf-8")
        (self.dir / "bin").mkdir()
        self.live(LIVE)
        self.body(FIXED)
        self.gh()

    def git(self, *args, cwd=None):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=cwd or self.repo,
            check=True,
            capture_output=True)

    def live(self, text):
        (self.dir / "live").write_bytes(text.encode("utf-8"))

    def body(self, text):
        (self.repo / BODY).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / BODY).write_bytes(text.encode("utf-8"))

    def gh(self, row="OPEN\\tfeat/x\\tmain\\tfalse", api_exit=0):
        record = self.dir.as_posix()
        stub = self.dir / "bin" / "gh"
        stub.write_text(
            GH_STUB + textwrap.dedent(f"""\
            case "$1 $2 $*" in
              "repo view "*visibility*) echo PRIVATE ;;
              "repo view "*) echo 'acme/widgets' ;;
              "pr view "*"--json body"*) cat {(record + '/live')!r} ;;
              "pr view "*) printf '{row}\\n' ;;
              "api "*)
                printf '%s\\n' "$@" > {(record + '/argv')!r}
                for arg in "$@"; do case "$arg" in body=@*) cat -- "${{arg#body=@}}" > {(record + '/sent')!r} ;; esac; done
                exit {api_exit} ;;
              *) echo "stub gh: unexpected call: $*" >&2; exit 99 ;;
            esac
            """),
            encoding="utf-8",
            newline="\n")
        stub.chmod(0o755)

    def run_helper(self, *args, cwd=None, helper=HELPER):
        # A dispatched executor running this suite exports its group, which would judge every body here by it.
        env = {
            **{name: value for name, value in os.environ.items() if name != "HARNESS_DISPATCH_ISSUES"},
            "PATH": str(self.dir / "bin") + os.pathsep + os.environ["PATH"]}
        return subprocess.run(
            [BASH, str(helper), *(args or ("7", BODY))],
            cwd=cwd or self.repo,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8")

    def assert_refused(self, out, code, words):
        self.assertEqual(code, out.returncode, out.stderr)
        self.assertIn(words, out.stderr)
        self.assertFalse((self.dir / "argv").exists(), "a refusal wrote the description")

    def test_the_description_and_nothing_else_is_sent_and_the_file_removed(self):
        (self.repo / "sub").mkdir()
        out = self.run_helper("7", "../" + BODY, cwd=self.repo / "sub")
        self.assertEqual(0, out.returncode, out.stderr)
        self.assertEqual(
            ["api", "--method", "PATCH", "repos/acme/widgets/pulls/7", "-F", f"body=@{BODY}", "--jq", ".html_url"],
            (self.dir / "argv").read_text(encoding="utf-8").splitlines())
        self.assertEqual(FIXED.encode("utf-8"), (self.dir / "sent").read_bytes())
        self.assertFalse((self.repo / BODY).exists())

    def test_a_helper_called_by_a_relative_path_finds_its_gates(self):
        # The harness as a checkout holds it, so the path to the gates is relative too.
        for rel in (".claude/scripts", ".github/closure-gate"):
            (self.repo / rel).mkdir(parents=True)
        for name in (
            "gh-pr-body.sh",
            "published-text.sh",
            "pick-python.sh",
            "git-pr-rewrite.sh",
            "gh-read-bound.sh",
            "git-push-url.sh",
            "pr_body_rows.py",
            "private-names.sh"
        ):
            (self.repo / ".claude" / "scripts" / name).write_bytes((SCRIPTS / name).read_bytes())
        gate = SCRIPTS.parents[1] / ".github" / "closure-gate" / "closure_gate.py"
        (self.repo / ".github" / "closure-gate" / gate.name).write_bytes(gate.read_bytes())
        (self.repo / "sub").mkdir()
        out = self.run_helper("7", "../" + BODY, cwd=self.repo / "sub", helper="../.claude/scripts/gh-pr-body.sh")
        self.assertEqual(0, out.returncode, out.stderr)

    def test_a_failed_update_keeps_the_file_for_the_retry(self):
        self.gh(api_exit=1)
        self.assertEqual(1, self.run_helper().returncode)
        self.assertTrue((self.repo / BODY).is_file())

    def test_a_changed_class_or_touch_set_row_is_refused_and_the_live_rows_shown(self):
        for new in (
            FIXED.replace("| Class | A |", "| Class | B |"),
            FIXED.replace("`src/**`", "`src/**`, `docs/x.md`"),
            FIXED.replace("| Class | A |\n", ""),
            FIXED.replace("| Class | A |", " | class | A |"),
            FIXED.replace(TABLE, "```\n" + TABLE + "```\n"),
            FIXED + "\n| Class | A |\n",
            FIXED + "\n| <b>Class</b> | B |\n",
            FIXED + "\n| [Class](x) | B |\n"
        ):
            with self.subTest(new=new):
                self.body(new)
                out = self.run_helper()
                self.assert_refused(out, 4, "the Class row is final and the Touch set row only widens")
                self.assertIn("| Touch set | `src/**` |", out.stderr)

    def test_a_touch_set_row_that_only_adds_tokens_with_their_reasons_is_accepted(self):
        for added in (
            ", `docs/x.md` (added: the count fix the checks need)",
            ", `docs/x.md` (added: a fix), `tests/y.py`  (added: its case, as the bar asks)"
        ):
            with self.subTest(added=added):
                self.body(FIXED.replace("`src/**` |", f"`src/**`{added} |"))
                out = self.run_helper()
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertIn(added, (self.dir / "sent").read_text(encoding="utf-8"))

    def test_a_widening_stays_one_from_the_live_row_as_it_stands(self):
        # A row widened before is the live row now: its added tokens are kept, and a later widening adds after them.
        widened = "| Touch set | `src/**`, `docs/x.md` (added: a fix) |"
        self.live(LIVE.replace("| Touch set | `src/**` |", widened))
        for new in (widened, widened[:-2] + ", `docs/y.md` (added: another) |"):
            with self.subTest(new=new):
                self.body(FIXED.replace("| Touch set | `src/**` |", new))
                out = self.run_helper()
                self.assertEqual(0, out.returncode, out.stderr)

    def test_a_narrowed_respelled_or_reasonless_touch_set_row_or_a_new_class_is_refused(self):
        self.live(LIVE.replace("`src/**`", "`src/**`, `docs/x.md` (added: a fix)"))
        reason = " (added: a fix)"
        for row in (
            "`src/**`",
            "`docs/x.md`" + reason + ", `src/**`",
            "`src/**`, `docs/x.md`",
            "`src/**`, `docs/x.md`" + reason + ", `tests/y.py`",
            "`src/**`, `docs/x.md` (added: )",
            "`src/**`, `docs/x.md`" + reason + ", `a|b`" + reason,
            "`src/**`, `docs/z.md`" + reason,
            "`src/**`, `docs/x.md`" + reason + ", `tests/y.py` (why: x)"
        ):
            with self.subTest(row=row):
                self.body(FIXED.replace("| Touch set | `src/**` |", f"| Touch set | {row} |"))
                self.assert_refused(self.run_helper(), 4, "only widens")
        self.body(FIXED.replace("| Class | A |", "| Class | A+D+E |").replace(
            "`src/**` |",
            "`src/**`, `docs/x.md`" + reason + ", `docs/y.md`" + reason + " |"))
        self.assert_refused(self.run_helper(), 4, "the Class row is final")

    def test_a_closes_row_and_closing_lines_that_only_add_issues_are_accepted(self):
        self.body(FIXED.replace("| Closes | #5 (high) |", "| Closes | #5 (high), #6 (medium) |")
                  .replace("\nCloses #5\n", "\nCloses #5\nCloses #6\n"))
        out = self.run_helper()
        self.assertEqual(0, out.returncode, out.stderr)
        self.assertIn("Closes #6", (self.dir / "sent").read_text(encoding="utf-8"))

    def test_a_row_cannot_be_added_to_a_description_that_had_neither(self):
        self.live("Opening.\n")
        self.assert_refused(self.run_helper(), 4, "neither row")
        self.body("Opening.\n\nCloses #5\n\n| Closes | #5 |\n")
        self.assertEqual(0, self.run_helper().returncode)

    def test_a_live_description_saved_with_crlf_is_the_same_rows(self):
        self.live(LIVE.replace("\n", "\r\n"))
        out = self.run_helper()
        self.assertEqual(0, out.returncode, out.stderr)

    def test_a_row_and_closing_lines_that_name_different_issues_are_refused(self):
        for new, words in (
            (LIVE, "the `| Closes |` row does not say so"),
            (FIXED.replace("\nCloses #5\n", "\n"), "GitHub links nothing for it"),
            (FIXED.replace("#5 (high)", "#6"), "#6")
        ):
            with self.subTest(new=new):
                self.body(new)
                self.assert_refused(self.run_helper(), 4, words)

    def test_a_pull_request_that_is_not_this_branchs_open_one_is_refused(self):
        for row, words in (
            ("OPEN\\tfeat/other\\tmain\\tfalse", "is for feat/other"),
            ("CLOSED\\tfeat/x\\tmain\\tfalse", "is CLOSED, not OPEN"),
            ("OPEN\\tfeat/x\\tmain\\ttrue", "not a same-repository one into main")
        ):
            with self.subTest(row=row):
                self.gh(row=row)
                self.assert_refused(self.run_helper(), 3, words)

    def test_main_is_refused_however_it_is_spelled(self):
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        for spelling in SPELLINGS:
            with self.subTest(spelling=spelling):
                self.git("update-ref", f"refs/heads/{spelling}", "HEAD")
                self.git("symbolic-ref", "HEAD", f"refs/heads/{spelling}")
                self.assert_refused(self.run_helper(), 3, "refusing to rewrite main")

    def test_the_arguments_and_the_file_are_checked_first(self):
        (self.repo / "root.md").write_text("x\n", encoding="utf-8")
        (self.repo / "artifacts" / "empty.md").write_text("", encoding="utf-8")
        for args, words in (
            (("7",), "usage: gh-pr-body.sh"),
            (("7", BODY, "--title"), "usage: gh-pr-body.sh"),
            (("x", BODY), "pr must be a number"),
            (("7", "root.md"), "a PR input lives under"),
            (("7", "artifacts/none.md"), "missing"),
            (("7", "artifacts/empty.md"), "the body is empty")
        ):
            with self.subTest(args=args):
                self.assert_refused(self.run_helper(*args), 2, words)
        self.git("add", "-f", BODY)
        self.assert_refused(self.run_helper(), 2, "is not ignored by git")


class TheRowsRead(unittest.TestCase):
    def test_a_fenced_example_is_not_a_row_and_a_fence_ends_as_commonmark_ends_it(self):
        self.assertEqual([], rows("~~~\n| Class | A |\n```\n| Class | A |\n"))
        self.assertEqual(["| Class | B |"], rows("````md\n| Class | A |\n```\n| Class | A |\n````\n| Class | B |\n"))
        self.assertEqual(["| Class | B |"], rows("``` a`b\n| Class | B |\n"))
        # Only blanks may follow a closing run; any other space leaves the fence open, and the row after it an example.
        self.assertEqual(["| Class | B |"], rows("```\n``` \t\n| Class | B |\n"))
        for space in ("\f", "\v", "\u00a0"):
            with self.subTest(space=space):
                self.assertEqual([], rows(f"```\n```{space}\n| Class | B |\n"))

    def test_every_spelling_that_could_show_as_a_row_is_one(self):
        for line in (
            "Class | B",
            "  > - | **Class:** | B |",
            "| Touch  set | x |",
            "| [Touch set][r] | x |",
            "| <Class:> | B |",
            "| <b><Class:></b> | B |",
            "| C1ass | B |",
            "1. | `class` | B |"
        ):
            with self.subTest(line=line):
                self.assertEqual([line], rows(line))

    def test_prose_is_not_a_row(self):
        self.assertEqual([], rows("The class of a change.\nclass A | B in a regex\n"))


if __name__ == "__main__":
    unittest.main()
