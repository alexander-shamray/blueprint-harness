"""gh-issue-sibling.sh and issue_sibling.py: a defect filed once, in the sibling whose code it is.

A workspace of scratch checkouts, each filing through the real gh-issue-create.sh, with a `gh` stub first on PATH that
answers from files and refuses any other call. The names but the harness's are invented: this file is public.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import dispatch_board
import dispatch_run
import issue_filing
import issue_sibling
from review_helpers import BASH, ISSUE_HELPERS, SCRIPTS, setUpModule  # noqa: F401

HAND = issue_sibling.TRAILERS["hand"]
PATH, SYMBOL = "src/orders/Total.cs", "RoundUp"
VISIBILITY = {"o/home": "PUBLIC", "o/shop": "PUBLIC", "o/vault": "PRIVATE", "o/crypt": "PRIVATE"}
GH = """#!/usr/bin/env bash
here=$(cd "$(dirname "$0")" && pwd)
printf '%s\\n' "$*" >> "$here/log"
case "$*" in
  "repo view ${LIMITED_READ-none} "*) echo "API rate limit exceeded for user ID 1" >&2; exit 1 ;;
  "repo view o/"*"--json visibility"*) grep "^$3 " "$here/visibility" | cut -d' ' -f2 | grep . ;;
  "repo view "*) [ -z "${NO_REPO-}" ] || exit 1; echo "o/$(basename "$PWD")" ;;
  "label list"*) printf '%s\\n' security bug test-gap critical high medium low harness code documentation test ;;
  "issue list"*) cat "$here/list" ;;
  "issue create"*"${LIMITED_CREATE-none}"*) echo "API rate limit exceeded for user ID 1" >&2; exit 1 ;;
  "issue comment"*|"issue create"*) cat > "$here/published"; echo "${GH_SAYS-https://github.com/$SAID/issues/12}"
    exit "${GH_EXIT-0}" ;;
  *) echo "stub gh: unexpected: $*" >&2; exit 99 ;;
esac
"""


def text(body=f"`{PATH}:40`: `{SYMBOL}` rounds down.", title="A total is short", trailer=HAND):
    return f"{title}\n\n{body}\n\n{trailer}\n"


class TheSibling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """The workspace, built once: only what the stub answers from and shop's config change between cases."""
        held = tempfile.TemporaryDirectory(prefix="sibling-", ignore_cleanup_errors=True)
        cls.addClassCleanup(held.cleanup)
        cls.parent = Path(held.name).resolve()
        for name in ("home", "shop", "vault", "crypt"):
            scripts = cls.parent / name / ".claude" / "scripts"
            scripts.mkdir(parents=True)
            for helper in ISSUE_HELPERS:
                shutil.copy2(SCRIPTS / helper, scripts / helper)
            cls.put(f"{name}/.harness/config.json", {"repo": f"o/{name}"})
        cls.put("blueprint-harness/.harness/conduct.json", {"private": True, "repos": ["home", "shop"]})
        cls.put(
            ".private/harness-targets.json",
            [{"repo": f"o/{n}", "config": {"repo": f"o/{n}"}}
             for n in ("vault", "crypt")])
        cls.stub = cls.parent / "bin"
        cls.stub.mkdir()
        (cls.stub / "gh").write_text(GH, encoding="utf-8", newline="\n")
        (cls.stub / "gh").chmod(0o755)
        for name in ("home", "crypt"):
            cls.worktree(name)

    @classmethod
    def put(cls, path, data):
        target = cls.parent / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data), encoding="utf-8")

    @classmethod
    def worktree(cls, name):
        """A linked worktree `w` of the checkout `name`, which is where an executor works."""
        root = cls.parent / name
        for args in (
            ["init", "-q"],
            [
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@t",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "x"],
            ["worktree", "add", "-q", "w"]
        ):
            subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
        for tree in (".claude", ".harness"):
            shutil.copytree(root / tree, root / "w" / tree)

    def setUp(self):
        for name in ("log", "published"):
            (self.stub / name).unlink(missing_ok=True)
        self.visible()
        self.open()
        self.stand_in("home")
        patch = mock.patch.dict(os.environ, {"PATH": f"{self.stub}{os.pathsep}{os.environ['PATH']}", "SAID": "o/shop"})
        patch.start()
        self.addCleanup(patch.stop)

    def visible(self, **changed):
        table = {**VISIBILITY, **{f"o/{name}": said for name, said in changed.items()}}
        (self.stub / "visibility").write_text(
            "".join(f"{r} {v}\n" for r, v in table.items()),
            encoding="utf-8",
            newline="\n")

    def open(self, *issues):
        (self.stub / "list").write_text(
            json.dumps([
                {
                    "number": 7,
                    "author": {"login": "o"},
                    "title": "Another",
                    "body": "",
                    "labels": [],
                    "url": f"https://github.com/o/shop/issues/{issue.get('number', 7)}",
                    **issue} for issue in issues]),
            encoding="utf-8")

    def stand_in(self, name):
        patch = mock.patch.object(issue_sibling, "ROOT", self.parent / name / "w")
        patch.start()
        self.addCleanup(patch.stop)

    def file(self, name="shop", kind="bug", severity="medium", area="code", path=PATH, symbol=SYMBOL, body=None):
        return issue_sibling.file_there(name, kind, severity, area, path, symbol, body or text())

    def tracked(self):
        """What the search picks from the list the stub holds, without a filing's dozen processes."""
        listed = (self.stub / "list").read_text(encoding="utf-8")
        with mock.patch.object(issue_sibling, "_gh", lambda *_args: (0, listed, "")):
            return issue_sibling.tracked("o/shop", text(), PATH, SYMBOL)

    def calls(self):
        log = self.stub / "log"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def published(self):
        return [" ".join(c.split()[:2]) for c in self.calls() if c.startswith(("issue create", "issue comment"))]

    def stops(self, code, said, **options):
        with self.assertRaisesRegex(issue_sibling.Stop, said) as raised:
            self.file(**options)
        self.assertEqual(code, raised.exception.code)

    def refused(self, code, said, **options):
        self.stops(code, said, **options)
        self.assertEqual([], self.published())

    def test_a_defect_is_filed_once_in_the_sibling_through_its_own_helper(self):
        said = self.file()
        self.assertEqual("filed shop#12 https://github.com/o/shop/issues/12", said[0])
        self.assertIn('"shop#12"', said[1])
        self.assertEqual(["issue create"], self.published())
        self.assertIn(
            "issue create --repo o/shop --title A total is short --label bug --label medium --label code "
            "--body-file -",
            self.calls())
        self.assertIn(SYMBOL, (self.stub / "published").read_text(encoding="utf-8"))

    def test_the_entry_point_reads_the_text_on_stdin_and_says_its_exit(self):
        scripts = self.parent / "home" / "w" / ".claude" / "scripts"
        for name in ("gh-issue-sibling.sh", "issue_sibling.py", "issue_filing.py", "dispatch_board.py", "gh_limit.py"):
            shutil.copy2(SCRIPTS / name, scripts / name)

        def run(*args, stdin=text()):
            return subprocess.run(
                [BASH, str(scripts / "gh-issue-sibling.sh"), *args],
                input=stdin.encode("utf-8"),
                capture_output=True)
        done = run("shop", "bug", "medium", "code", PATH, SYMBOL)
        self.assertEqual((0, b"filed shop#12"), (done.returncode, done.stdout[:13]), done.stderr)
        done = run("shop", "bug", "medium", "code", PATH, SYMBOL, stdin=text(f"{PATH} {SYMBOL} as in vault"))
        self.assertEqual(5, done.returncode, done.stderr)
        self.assertIn(b'names "vault"', done.stderr)
        self.assertIn(b"usage: gh-issue-sibling.sh", run("shop", "bug").stderr)
        # Git Bash would hand Python a symbol opening with a slash as a path under its own install.
        done = run("shop", "bug", "medium", "code", PATH, "/health", stdin=text(f"`{PATH}:40`: `/health` is down."))
        self.assertEqual(0, done.returncode, done.stderr)

    def test_a_repository_the_list_does_not_name_is_refused(self):
        for name in ("elsewhere", "o/shop", "../shop", ""):
            with self.subTest(name=name):
                self.refused(2, "is not a repository blueprint-harness/.harness/conduct.json lists", name=name)
        self.refused(2, "this checkout's own repository: gh-issue-hand.sh", name="home")
        self.addCleanup(self.put, "shop/.harness/config.json", {"repo": "o/shop"})
        self.put("shop/.harness/config.json", {"repo": "o/other"})
        self.refused(2, "the checkout shop is of o/other")

    def test_a_private_target_is_in_reach_of_a_private_one_alone(self):
        self.refused(2, "a private target is not in reach from a public repository", name="vault")
        # A listed repository made private since is out of reach too, and so is one that does not read.
        self.visible(shop="PRIVATE")
        self.refused(2, "not in reach")
        self.visible(shop="")
        self.refused(3, "could not read o/shop's visibility")
        self.visible()
        self.stand_in("crypt")
        with mock.patch.dict(os.environ, {"SAID": "o/vault"}):
            self.assertIn("filed vault#12", self.file("vault")[0])

    def test_a_private_name_reaches_neither_a_new_issue_nor_a_comment(self):
        named = text(f"{PATH} {SYMBOL}, seen in vault.")
        self.refused(5, 'names "vault"', body=named)
        self.open({"title": "A total is short"})
        self.refused(5, 'names "vault"', body=named)

    def test_an_open_issue_naming_the_file_and_the_symbol_takes_a_comment(self):
        for issue in (
            {"body": f"`{PATH}`, {SYMBOL}"},
            {"body": f"In Total.cs, `{SYMBOL}()` is\nwrong."},
            {"title": f"{SYMBOL} is wrong", "body": f"payload/{PATH}:12"},
            {"title": "a total  is short"}
        ):
            with self.subTest(issue=issue):
                self.open({"number": 11, **issue}, {"number": 9, **issue})
                self.assertEqual(9, self.tracked()["number"])
        self.assertEqual("commented on shop#9 https://github.com/o/shop/issues/9", self.file()[0])
        self.assertEqual(["issue comment"], self.published())
        self.assertTrue((self.stub / "published").read_text(encoding="utf-8").startswith("A total is short"))

    def test_a_text_filed_already_is_not_repeated(self):
        self.open({"number": 12, "title": "A total is short", "body": text().split("\n\n", 1)[1].replace("\n", "\r\n")})
        self.assertIn("already filed as shop#12", self.file()[0])
        self.assertEqual([], self.published())

    def test_an_issue_that_tracks_something_else_takes_nothing(self):
        both = f"{PATH} {SYMBOL}"
        for issue in (
            {"body": PATH},
            {"body": SYMBOL},
            {"body": f"src/returns/Total.cs {SYMBOL}"},
            {"body": f"{PATH} {SYMBOL}Half"},
            {"body": f"src/orders/SubTotal.cs {SYMBOL}"},
            {"body": f"{PATH}.bak {SYMBOL}"},
            {"body": both, "author": {"login": "stranger"}},
            {"body": both, "author": None},
            {"body": both, "title": "Low findings batch"},
            {"body": both, "title": "Flaky tests tracker"},
            {"body": both, "labels": [{"name": "tracking"}]}
        ):
            with self.subTest(issue=issue):
                self.open(issue)
                self.assertIsNone(self.tracked())

    def test_a_list_that_does_not_read_or_may_be_cut_files_nothing(self):
        (self.stub / "list").write_text("not json", encoding="utf-8")
        self.refused(3, "could not read o/shop's open issues")
        (self.stub / "list").unlink()
        self.refused(3, "could not search o/shop's open issues")
        self.open({}, {})
        with mock.patch.object(issue_sibling, "LIMIT", 2):
            self.refused(3, "2 or more are open")

    def test_a_read_that_fails_in_the_siblings_helper_is_no_refusal_of_the_text(self):
        with mock.patch.dict(os.environ, {"NO_REPO": "1"}):
            self.refused(3, "cannot resolve this checkout's repository")

    def test_a_text_or_a_word_out_of_shape_is_refused_before_anything_is_asked(self):
        for said, options in (
            ("kind is not one of", {"kind": "chore"}),
            ("severity is not", {"severity": "nit"}),
            ("area is not one of", {"area": "code,harness"}),
            ("does not end with the hand", {"body": text(trailer="Verified by a second auditor.")}),
            ("does not end with the request", {"kind": "enhancement"}),
            ("not a title, a blank line", {"body": f"One line\nand another\n{HAND}\n"}),
            ("not a title, a blank line", {"body": text(title="# A heading")}),
            ("does not name both", {"body": text(f"{PATH} alone")}),
            ("does not name both", {"body": text(f"{SYMBOL} alone")}),
            ("not a path from", {"path": "../src/Total.cs"}),
            ("not a path", {"path": "/etc/x"}),
            ("the symbol is empty", {"symbol": " "})
        ):
            with self.subTest(said=said):
                self.refused(2, said, **options)
        self.assertEqual([], self.calls())

    def test_an_end_github_did_not_confirm_says_to_look_first(self):
        with mock.patch.dict(os.environ, {"GH_EXIT": "1"}):
            self.stops(1, "whether it was filed is not known")
            self.open({"number": 9, "title": "A total is short"})
            self.stops(1, "shop#9 did not end well, so look there first")

    def test_a_create_the_hourly_limit_refused_is_nothing_filed_and_keeps_its_exit(self):
        limits = str(self.parent / "limits")
        with mock.patch.dict(os.environ, {"LIMITED_CREATE": "--title", "GH_LIMIT_DIR": limits}):
            self.stops(75, "limit until")
        # A read the limit refused before a create whose answer was lost says nothing of the create.
        lost = {"LIMITED_READ": "o/vault", "GH_EXIT": "1", "GH_LIMIT_DIR": limits}
        with mock.patch.dict(os.environ, lost), self.assertRaises(dispatch_board.Refusal) as raised:
            issue_filing.create(self.parent / "shop", "o/shop", text(), "bug", "medium", "code", "hand")
        self.assertNotIsInstance(raised.exception, issue_filing.NotFiled)

    def test_what_is_left_at_home_waits_on_the_sibling_and_not_on_the_owner(self):
        depends = self.file()[1].split("Depends on ")[1]
        self.assertEqual("o/shop#12", depends)
        issues = dispatch_board.OpenIssues.of({5: dispatch_board.Issue(5, "Left here", True, (), None)})
        row = SimpleNamespace(
            number=5,
            key="#5",
            cells={
                dispatch_board.DEPENDS: depends,
                dispatch_board.LABELS: "bug",
                dispatch_board.MODEL: "Opus",
                dispatch_board.TASK: "Left here"})
        for state, held in (("OPEN", "depends on open o/shop#12"), ("CLOSED", None)):
            with self.subTest(state=state):
                issues.foreign = lambda repo, number, state=state: state
                self.assertEqual(held, dispatch_board._blocker(row, issues, date(2026, 12, 22)))
        self.assertTrue(dispatch_run._filed("shop#12"))


if __name__ == "__main__":
    unittest.main()
