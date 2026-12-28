"""suite_side.py: the copy a distribution runs over is the worktree or nothing runs, and what tests Windows stays there.

The distribution is stood in for by this host: its half of the module, `receive` and `forget`, runs here for real, as a
process of its own over real repositories, so no case needs WSL or starts one.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import suite_side as side
from review_helpers import SCRIPTS, setUpModule, temp_root, unsigned  # noqa: F401

NAMED = {"distribution": "Stand-In", "user": "someone"}


def git(root, *args):
    return subprocess.run(
        ["git", "-c", "core.longpaths=true", *args],
        cwd=root,
        env={**os.environ, **unsigned(os.environ)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True).stdout


def files_of(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in Path(root).rglob("*")
            if path.is_file() and ".git" not in path.relative_to(root).parts}


class ACopy(unittest.TestCase):
    """A worktree with every kind of change in it, and a stand-in for the distribution that holds its copy."""

    def setUp(self):
        self.root = Path(temp_root(self))
        self.tree, self.base = self.root / "tree", self.root / "there"
        self.tree.mkdir()
        (self.base / "bin").mkdir(parents=True)
        (self.base / "suite_side.py").write_bytes((SCRIPTS / "suite_side.py").read_bytes())
        git(self.tree, "init", "-q", "-b", "feat/x")
        git(self.tree, "config", "user.name", "t")
        git(self.tree, "config", "user.email", "t@t")
        git(self.tree, "remote", "add", "origin", "https://someone:a-token@example.com/o/r.git")
        self.write(".gitattributes", "* text=auto eol=lf\n")
        self.write(".gitignore", "ignored/\n")
        self.write(".harness/python-version", "3.12\n")
        for name in ("kept.txt", "edited.txt", "staged.txt", "gone.txt"):
            self.write(name, f"{name}\n")
        git(self.tree, "add", ".")
        git(self.tree, "commit", "-q", "-m", "base")
        git(self.tree, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.tree, "commit", "-q", "--allow-empty", "-m", "mine")
        self.write("staged.txt", "staged\n")
        git(self.tree, "add", "staged.txt")
        self.write("edited.txt", "edited\n")
        self.write("new/file.py", "print()\n")
        self.write("ignored/secret.txt", "a-token\n")
        (self.tree / "gone.txt").unlink()
        self.sent, self.asked = [], []
        self.answers = {"receive": self.receive}
        self.enterContext(mock.patch.dict(os.environ, {side.ENV: str(self.root / "machine" / "side.json")}))
        self.enterContext(mock.patch.object(side, "WINDOWS", True))
        self.enterContext(mock.patch.object(side, "in_distribution", self.answer))
        side._write(side.settings_path(), NAMED)

    def write(self, name, text):
        path = self.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def there(self, *argv, given=b""):
        done = subprocess.run(
            [sys.executable, str(self.base / "suite_side.py"), *argv],
            input=given,
            capture_output=True,
            env={**os.environ, **dict.fromkeys(("TMP", "TEMP", "TMPDIR"), str(self.root))},
            check=False)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", errors="replace"))
        return done.stdout.decode("utf-8")

    def receive(self, given):
        self.sent.append(given)
        return self.there("receive", given=given)

    def answer(self, named, argv, given=b"", timeout=None):
        self.assertEqual(NAMED, named)
        self.asked.append(argv)
        if side.OPENING in argv:
            store = self.base / "stores" / argv[5]
            held = git(store, "for-each-ref", "--format=%(objectname)") if store.exists() else ""
            return f"{self.base.as_posix() if os.name != 'nt' else '/' + self.base.as_posix()}\n{held}"
        if side.FORGET in argv:
            return self.there("forget", *argv[-2:])
        return self.answers[argv[-1]](given)

    def copied(self):
        """(the `Side` or None, what was said)"""
        with contextlib.redirect_stdout(io.StringIO()) as said:
            made = side.side_for(self.tree)
        return made, said.getvalue()

    def copy(self):
        return self.base / "copies" / side.key_of(self.tree) / "tree"


class TheCopyIsTheWorktree(ACopy):
    def test_edits_new_files_and_deletions_are_there_and_what_git_ignores_is_not(self):
        made, said = self.copied()
        self.assertIsNotNone(made, said)
        ours = files_of(self.tree)
        self.assertEqual(b"a-token\n", ours.pop("ignored/secret.txt"))
        self.assertEqual(ours, files_of(self.copy()))
        self.assertIn(b"edited\n", ours.values())

    def test_git_says_of_the_copy_what_it_says_of_the_worktree(self):
        self.copied()
        for asked in (
            ("status", "--porcelain", "--untracked-files=all"),
            ("rev-parse", "HEAD", "origin/main"),
            ("branch", "--show-current"),
            ("diff", "--cached", "--stat"),
            ("log", "--format=%s")
        ):
            with self.subTest(asked=asked):
                self.assertEqual(git(self.tree, *asked), git(self.copy(), *asked))

    def test_a_second_copy_sends_and_writes_only_what_changed(self):
        self.copied()
        before = {name: (self.copy() / name).stat().st_mtime_ns for name in ("kept.txt", "edited.txt")}
        self.write("edited.txt", "again\n")
        self.assertIsNotNone(self.copied()[0])
        self.assertLess(len(self.sent[1]), len(self.sent[0]))
        self.assertEqual("again\n", (self.copy() / "edited.txt").read_text(encoding="utf-8"))
        self.assertEqual(before["kept.txt"], (self.copy() / "kept.txt").stat().st_mtime_ns)
        self.assertNotEqual(before["edited.txt"], (self.copy() / "edited.txt").stat().st_mtime_ns)

    def test_what_a_suite_left_in_the_copy_is_gone_from_the_next(self):
        self.copied()
        (self.copy() / "kept.txt").write_text("spoiled\n", encoding="utf-8")
        (self.copy() / "ignored").mkdir()
        (self.copy() / "ignored" / "left.txt").write_text("left\n", encoding="utf-8")
        git(self.copy(), "branch", "left")
        (self.copy().parent / "home" / "run.json").write_text("{}", encoding="utf-8")
        self.assertIsNotNone(self.copied()[0])
        self.assertEqual("kept.txt\n", (self.copy() / "kept.txt").read_text(encoding="utf-8"))
        self.assertFalse((self.copy() / "ignored").exists())
        self.assertEqual("feat/x", git(self.copy(), "branch", "--format=%(refname:short)").strip())
        # A record from an earlier run would be read as this one's.
        self.assertFalse((self.copy().parent / "home" / "run.json").exists())

    def test_a_copy_a_killed_run_broke_is_made_again_from_nothing(self):
        self.copied()
        (self.copy() / ".git" / "index").write_bytes(b"no index")
        self.assertIsNotNone(self.copied()[0])

    def test_the_repository_itself_gains_no_object(self):
        def objects():
            return sorted(path.name for path in (self.tree / ".git" / "objects").rglob("*") if path.is_file())
        before = objects()
        self.copied()
        self.assertEqual(before, objects())


class ACopyThatIsNotTheWorktreeRunsNothing(ACopy):
    def test_files_that_differ_are_refused(self):
        self.answers["receive"] = lambda given: "0" * 40
        with self.assertRaisesRegex(side.Mismatch, "holds 0000"):
            self.copied()

    def test_the_proof_reads_the_files_and_not_the_index(self):
        self.copied()
        held = git(self.copy(), "write-tree").strip()
        path = self.copy() / "kept.txt"
        stat = path.stat()
        path.write_text("KEPT.txt\n", encoding="utf-8", newline="\n")
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertNotEqual(held, side._tree_of(self.copy(), held, dict(os.environ)))

    def test_a_worktree_that_changed_as_it_was_copied_is_refused(self):
        def receive(given):
            proved = self.receive(given)
            self.write("kept.txt", "changed meanwhile\n")
            return proved
        self.answers["receive"] = receive
        with self.assertRaisesRegex(side.Mismatch, "changed as it was copied"):
            self.copied()

    def test_a_copy_that_failed_is_refused_and_not_run_on_windows_as_if_none_were_asked(self):
        def receive(_given):
            raise side.NoSide("the disk is full")
        self.answers["receive"] = receive
        with self.assertRaisesRegex(side.Mismatch, "the disk is full"):
            self.copied()


class WhereNoDistributionServes(ACopy):
    def test_with_none_named_it_says_the_setups_command_once_and_asks_nothing(self):
        side.settings_path().unlink()
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            made, said = self.copied()
        self.assertIsNone(made)
        self.assertEqual(1, said.count("suite_side.py setup`"), said)
        self.assertEqual([], self.asked)

    def test_one_that_does_not_start_leaves_the_suites_on_windows_and_says_why(self):
        def none(*_args, **_kwargs):
            raise side.NoSide("Stand-In did not answer")
        with mock.patch.object(side, "in_distribution", none):
            made, said = self.copied()
        self.assertIsNone(made)
        self.assertIn("the suites run on Windows: Stand-In did not answer", said)

    def test_a_setting_out_of_shape_is_named_and_a_device_turns_it_off(self):
        for text in ("[]", '{"distribution": "x"}', '{"distribution": "-x", "user": "y"}', "{"):
            with self.subTest(text=text):
                side.settings_path().write_text(text, encoding="utf-8")
                self.assertRaises(side.NoSide, side.setting)
                self.assertIsNone(self.copied()[0])
        with mock.patch.dict(os.environ, {side.ENV: os.devnull}):
            self.assertIsNone(side.setting())

    def test_off_windows_nothing_is_read_or_said(self):
        with mock.patch.object(side, "WINDOWS", False):
            self.assertEqual((None, ""), self.copied())


class NoSecretCrosses(ACopy):
    def test_the_order_holds_no_login_and_nothing_git_ignores(self):
        self.copied()
        order = json.loads(self.sent[0].partition(b"\n")[0])
        self.assertEqual("https://example.com/o/r.git", order["address"])
        self.assertEqual("https://example.com/o/r.git", git(self.copy(), "remote", "get-url", "origin").strip())
        self.assertNotIn(b"a-token", self.sent[0].partition(b"\n")[0])

    def test_an_address_of_another_kind_is_left_out(self):
        for url in ("git@example.com:o/r.git", "ssh://git@example.com/o", "C:/a/b", ""):
            with self.subTest(url=url):
                self.assertIsNone(side.public_address(url))

    def test_a_suite_there_gets_four_variables_and_a_home_with_nothing_in_it(self):
        made, _ = self.copied()
        argv = made.command("python3", "x.py")
        self.assertEqual(["/usr/bin/env", "-i"], argv[:2])
        self.assertEqual(
            ["HOME", "TMPDIR", "PATH", "LANG"],
            [each.partition("=")[0] for each in argv[2:-2] if not each.startswith("--")])
        self.assertEqual([], list((self.copy().parent / "home").iterdir()))

    def test_wsl_is_handed_no_list_of_variables_to_pass_on(self):
        with mock.patch.dict(os.environ, {"WSLENV": "GH_TOKEN", "GH_TOKEN": "a-token"}):
            self.assertNotIn("WSLENV", side._wsl_environment())


class ACopyGoesWithItsWorktree(ACopy):
    def test_a_sweep_removes_the_copy_of_a_worktree_that_is_gone_and_no_other(self):
        self.copied()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, side.sweep())
            self.assertTrue(self.copy().exists())
            os.replace(self.tree, self.root / "moved")
            self.assertEqual(1, side.sweep())
        self.assertFalse(self.copy().parent.exists())
        self.assertEqual([], list(side.copies().glob("*.json")))
        for store in (self.base / "stores").iterdir():
            self.assertEqual("", git(store, "for-each-ref"))

    def test_one_that_cannot_go_now_stays_on_the_record_and_is_said(self):
        self.copied()
        os.replace(self.tree, self.root / "moved")

        def none(*_args, **_kwargs):
            raise side.NoSide("Stand-In did not answer")
        with mock.patch.object(side, "in_distribution", none), contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(0, side.sweep())
        self.assertIn("is left: Stand-In did not answer", said.getvalue())
        self.assertEqual(1, len(list(side.copies().glob("*.json"))))


JUDGED = '''
import os, sys, unittest
if os.name == "nt":
    def locks(): pass
else:
    def locks(): return None
SHELL = "powershell"
def plain(): return 1
def through(): return SHELL
class Base(unittest.TestCase):
    def helper(self): return sys.platform
@unittest.skipUnless(os.name == "nt", "x")
class Whole(unittest.TestCase):
    def test_a(self): pass
class Mixed(unittest.TestCase):
    def test_plain(self): plain()
    @unittest.skipUnless(os.name == "nt", "x")
    def test_marked(self): pass
    def test_module(self):
        import msvcrt
        msvcrt.locking(1, 2, 3)
    def test_through(self): through()
    def test_under_an_if(self): locks()
    def test_path(self): self.assertIn("x", "MSYS_NO_PATHCONV=1")
class Child(Base):
    def test_inherited(self): self.helper()
    def test_plain(self): pass
class Fixture(unittest.TestCase):
    def setUp(self): self.on = sys.platform
    def test_a(self): pass
'''


class WhatTestsWindowsStaysThere(unittest.TestCase):
    def test_a_test_is_judged_by_all_it_reaches_in_its_module(self):
        judge = side.of_windows(JUDGED)
        kept = {f"{cls}.{test}" for cls, test in (
            ("Whole", "test_a"),
            ("Mixed", "test_plain"),
            ("Mixed", "test_marked"),
            ("Mixed", "test_module"),
            ("Mixed", "test_through"),
            ("Mixed", "test_under_an_if"),
            ("Mixed", "test_path"),
            ("Child", "test_inherited"),
            ("Child", "test_plain"),
            ("Fixture", "test_a")) if judge(cls, test)}
        self.assertEqual(
            {
                "Whole.test_a",
                "Mixed.test_marked",
                "Mixed.test_module",
                "Mixed.test_through",
                "Mixed.test_under_an_if",
                "Mixed.test_path",
                "Child.test_inherited",
                "Fixture.test_a"},
            kept)

    def test_a_module_nobody_could_read_stays_on_windows(self):
        self.assertEqual(
            {"unittest.loader._FailedTest.test_x"},
            side.kept_here(["unittest.loader._FailedTest.test_x"], {}))

    def test_every_test_these_suites_skip_off_windows_is_kept(self):
        # Read off the suites by another pattern than the check's own, so a check that went blind fails here.
        marked = re.compile(r'(?m)^    @unittest\.skipUnless\((?:os\.name == "nt"|sys\.platform == "win32"),[^\n]*\)\n'
                            r"(?:    @[^\n]*\n)*    def (test_\w+)")
        seen = 0
        for path in sorted(SCRIPTS.glob("test_*.py")):
            # This suite's own sample is text and no test.
            source = path.read_text(encoding="utf-8").replace(JUDGED, "")
            tests = marked.findall(source)
            judge = side.of_windows(source) if tests else None
            for test in tests:
                owner = re.findall(r"(?m)^class (\w+)", source[:source.index(f"def {test}(")])[-1]
                with self.subTest(suite=path.name, test=test):
                    self.assertTrue(judge(owner, test))
                    seen += 1
        self.assertGreater(seen, 15)

    def test_most_of_the_suite_leaves_windows(self):
        # A pattern grown too wide would keep everything, and the distribution would gain nothing, said by nobody.
        ids = [(path.stem, path.read_text(encoding="utf-8")) for path in SCRIPTS.glob("test_*.py")]
        sources = dict(ids)
        every = [f"{module}.{cls}.{test}" for module, source in ids
                 for cls, body in re.findall(r"(?ms)^class (\w+)[^\n]*:\n(.*?)(?=^\S|\Z)", source)
                 for test in re.findall(r"(?m)^    def (test_\w+)", body)]
        self.assertLess(len(side.kept_here(every, sources)), len(every) / 5)


class ARunThere(unittest.TestCase):
    def test_it_ends_with_the_process_that_ordered_it_and_not_before(self):
        # `wsl.exe` outlives a runner somebody ended, and its workers would go on with the machine's locks let go.
        ended, (read, write) = threading.Event(), os.pipe()
        self.addCleanup(os.close, read)
        with mock.patch.object(side.os, "killpg", lambda *_: ended.set(), create=True), \
                mock.patch.object(side.signal, "SIGKILL", 9, create=True):
            side.ends_with(read)
            self.assertFalse(ended.wait(0.3))
            os.close(write)
            self.assertTrue(ended.wait(10))

    def test_the_pipe_its_order_goes_by_stays_open_until_it_ends(self):
        process, seen = mock.Mock(), []
        process.wait = lambda: seen.append(process.stdin.close.called) or 0
        with mock.patch.object(side.subprocess, "Popen", return_value=process), \
                mock.patch.object(side.shutil, "which", return_value="wsl"), \
                mock.patch.object(side, "in_distribution", return_value='{"exit": 0, "tests": 1}'):
            self.assertEqual(0, side.Side(NAMED, "/base", "0" * 20).run(["a"], 1)[0])
        self.assertEqual([False], seen)
        self.assertEqual({"ids": ["a"], "workers": 1}, json.loads(process.stdin.write.call_args[0][0]))
        process.stdin.close.assert_called_once()

    def test_the_record_must_bear_the_exit_and_the_count_out(self):
        made = side.Side(NAMED, "/base", "0" * 20)
        for exits, record, wanted in (
            (0, {"exit": 0, "tests": 2}, 0),
            (1, {"exit": 1, "tests": 2}, 1),
            (0, {"exit": 1, "tests": 2}, 2),
            (0, {"exit": 0, "tests": 1}, 2),
            (0, None, 2)
        ):
            def read(*_args, record=record, **_kwargs):
                if record is None:
                    raise side.NoSide("no such file")
                return json.dumps(record)
            with self.subTest(exits=exits, record=record), mock.patch.object(side, "in_distribution", read), \
                    mock.patch.object(side.shutil, "which", return_value="wsl"), \
                    mock.patch.object(side.subprocess, "Popen", return_value=mock.Mock(wait=lambda exits=exits: exits)), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(wanted, made.run(["a", "b"], 2)[0])


class TheSetup(unittest.TestCase):
    def setUp(self):
        self.root, self.calls = Path(temp_root(self)), []
        self.listed, self.wsl = ["docker-desktop"], 0
        self.enterContext(mock.patch.dict(os.environ, {side.ENV: str(self.root / "side.json")}))
        self.enterContext(mock.patch.object(side, "WINDOWS", True))
        self.enterContext(mock.patch.object(side, "_wsl", self.answer))
        self.enterContext(mock.patch.object(side, "opened", lambda *_args: ("/base", [])))
        self.enterContext(mock.patch.object(side.shutil, "which", lambda name: name))
        self.user = "root"

    def answer(self, *argv, shown=False, given=None, timeout=None):
        self.calls.append(argv)
        if argv[0] == "--status":
            return self.wsl, ""
        if argv[0] == "--list":
            return 0, "\r\n".join(self.listed)
        if argv[0] == "--install":
            self.listed.append(argv[1])
            return 0, ""
        if argv[-2:] == ("id", "-un"):
            return 0, f"{self.user}\n"
        return 0, "suites\n" if given == side.PREPARE.encode() else "Python 3.12.1\n"

    def run_setup(self):
        self.calls.clear()
        with contextlib.redirect_stdout(io.StringIO()) as said:
            return side.setup(), said.getvalue()

    def test_a_machine_with_none_gets_the_release_under_wsl_2_and_the_user_made_there(self):
        self.assertEqual(0, self.run_setup()[0])
        self.assertIn(("--install", side.RELEASE, "--version", "2", "--no-launch"), self.calls)
        self.assertEqual({"distribution": side.RELEASE, "user": "suites"}, side.setting())

    def test_one_that_is_there_is_taken_as_it_is_with_its_own_user(self):
        self.listed.append(side.RELEASE)
        self.user = "someone"
        self.assertEqual(0, self.run_setup()[0])
        self.assertNotIn("--install", [call[0] for call in self.calls])
        self.assertEqual("someone", side.setting()["user"])

    def test_a_second_run_changes_nothing(self):
        self.run_setup()
        with mock.patch.object(side, "_write") as wrote:
            self.assertEqual(0, self.run_setup()[0])
        wrote.assert_not_called()
        self.assertNotIn("--install", [call[0] for call in self.calls])

    def test_with_no_wsl_it_says_what_an_administrator_runs_and_does_nothing(self):
        self.wsl = 1
        code, said = self.run_setup()
        self.assertEqual(1, code)
        self.assertIn("`wsl --install --no-distribution`", said)
        self.assertEqual([("--status",)], self.calls)
        self.assertIsNone(side.setting())

    def test_a_step_that_fails_names_no_distribution(self):
        for step in (side.PREPARE, side.PYTHON):
            def failing(*argv, step=step, given=None, **more):
                return (1, "") if given == step.encode() else self.answer(*argv, given=given, **more)
            with self.subTest(step=step[:20]), mock.patch.object(side, "_wsl", failing):
                self.assertEqual(1, self.run_setup()[0])
                self.assertIsNone(side.setting())

    def test_off_windows_it_does_nothing(self):
        with mock.patch.object(side, "WINDOWS", False):
            self.assertEqual(0, self.run_setup()[0])
        self.assertEqual([], self.calls)


if __name__ == "__main__":
    unittest.main()
