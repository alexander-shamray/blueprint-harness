"""git-rescue.sh: list, show and restore what the rescue hook saved, restoring only into a new worktree.

The snapshot is made by `rescue-snapshot.py` itself, so the round trip covers the hook and the helper together.
"""

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from review_helpers import BASH, HOOKS, SCRIPTS, setUpModule, sign_nothing, temp_root  # noqa: F401

HELPER = SCRIPTS / "git-rescue.sh"
HOOK = HOOKS / "rescue-snapshot.py"
TIMEOUT = 60
CRLF = b"one\r\ntwo\r\n"


def git(root, *arguments):
    done = subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)}: {done.stderr}")
    return done.stdout.strip()


class TheRescueHelper(unittest.TestCase):
    def setUp(self):
        super().setUp()
        sign_nothing(self)
        self.make(autocrlf="false")

    def make(self, autocrlf):
        self.root = Path(temp_root(self)) / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        for setting in ("user.name=t", "user.email=t@example.invalid", f"core.autocrlf={autocrlf}"):
            git(self.root, "config", *setting.split("=", 1))
        (self.root / ".gitignore").write_text(".claude/worktrees/\n", encoding="utf-8")
        (self.root / "crlf.txt").write_bytes(CRLF)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "one")

    def snapshot(self, command="git reset --hard"):
        """Dirty the tree, fire the hook, and return the one rescue ref it wrote."""
        (self.root / "crlf.txt").write_bytes(CRLF + b"three\r\n")
        (self.root / "new.txt").write_bytes(b"new\r\n")
        return self.fire(command)

    def fire(self, command):
        """Fire the hook on `command` over the tree as it stands, and return the one rescue ref it wrote."""
        event = {"tool_name": "Bash", "cwd": str(self.root), "tool_input": {"command": command}}
        subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT,
            check=True,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)})
        refs = git(self.root, "for-each-ref", "--format=%(refname)", "refs/rescue/").split()
        self.assertEqual(1, len(refs), refs)
        return refs[0]

    def helper(self, *arguments, cwd=None):
        return subprocess.run(
            [BASH, HELPER.as_posix(), *arguments],
            cwd=cwd or self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT)

    def test_list_names_each_ref_with_its_class_and_age(self):
        self.assertEqual("no rescue refs", self.helper("list").stdout.strip())
        ref = self.snapshot()
        listed = self.helper("list")
        self.assertEqual(0, listed.returncode, listed.stderr)
        self.assertRegex(listed.stdout.strip(), "^" + re.escape(ref) + r"\treset-hard\t\d+m ago$")

    def test_show_prints_the_snapshot_stat(self):
        ref = self.snapshot()
        for spelled in (ref, ref.removeprefix("refs/")):
            with self.subTest(ref=spelled):
                shown = self.helper("show", spelled)
                self.assertEqual(0, shown.returncode, shown.stderr)
                self.assertIn("new.txt", shown.stdout)
                self.assertIn("crlf.txt", shown.stdout)

    def test_restore_checks_the_snapshot_out_into_a_new_worktree_and_crlf_round_trips(self):
        for autocrlf in ("false", "true"):
            with self.subTest(autocrlf=autocrlf):
                self.make(autocrlf)
                ref = self.snapshot()
                # The command the snapshot came before, run: the work is gone from the tree.
                git(self.root, "reset", "-q", "--hard")
                git(self.root, "clean", "-qfd")
                self.assertEqual(CRLF, (self.root / "crlf.txt").read_bytes())
                restored = self.helper("restore", ref)
                self.assertEqual(0, restored.returncode, restored.stderr)
                place = self.root / ".claude" / "worktrees" / ("rescue-" + ref.removeprefix("refs/rescue/"))
                self.assertEqual(CRLF + b"three\r\n", (place / "crlf.txt").read_bytes())
                self.assertEqual(b"new\r\n", (place / "new.txt").read_bytes())
                # The tree it ran in is untouched, and the worktree holds no branch.
                self.assertEqual("", git(self.root, "status", "--porcelain"))
                self.assertEqual("", git(place, "branch", "--show-current"))

    def dropped_stash(self, command="git stash drop"):
        """Stash a tracked change and two untracked files, fire the hook, drop the entry, and return its ref."""
        (self.root / "crlf.txt").write_bytes(CRLF + b"three\r\n")
        (self.root / "new.txt").write_bytes(b"new\r\n")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "deep.txt").write_bytes(b"deep\n")
        git(self.root, "stash", "push", "-q", "-u")
        ref = self.fire(command)
        git(self.root, *command.split()[1:])
        return ref

    def test_restore_of_a_stash_brings_its_untracked_files_back_untracked(self):
        for command in ("git stash drop", "git stash clear"):
            for autocrlf in ("false", "true"):
                with self.subTest(command=command, autocrlf=autocrlf):
                    self.make(autocrlf)
                    ref = self.dropped_stash(command)
                    restored = self.helper("restore", ref)
                    self.assertEqual(0, restored.returncode, restored.stderr)
                    place = self.root / ".claude" / "worktrees" / ("rescue-" + ref.removeprefix("refs/rescue/"))
                    self.assertEqual(CRLF + b"three\r\n", (place / "crlf.txt").read_bytes())
                    self.assertTrue((place / "new.txt").is_file(), "the untracked file is not restored")
                    self.assertEqual(b"new\r\n", (place / "new.txt").read_bytes())
                    self.assertTrue((place / "sub" / "deep.txt").is_file())
                    self.assertEqual(
                        {"?? new.txt", "?? sub/deep.txt"},
                        set(git(place, "status", "--porcelain", "-uall").splitlines()))
                    self.assertEqual("", git(self.root, "status", "--porcelain"))

    def test_show_of_a_stash_lists_its_untracked_files(self):
        shown = self.helper("show", self.dropped_stash())
        self.assertEqual(0, shown.returncode, shown.stderr)
        for name in ("crlf.txt", "new.txt", "sub/deep.txt"):
            self.assertIn(name, shown.stdout)

    def test_a_stash_with_no_untracked_files_is_shown_and_restored(self):
        (self.root / "crlf.txt").write_bytes(CRLF + b"three\r\n")
        git(self.root, "stash", "push", "-q")
        ref = self.fire("git stash drop")
        for action in ("show", "restore"):
            done = self.helper(action, ref)
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertNotIn("untracked", done.stdout)

    def test_a_saved_branch_whose_tip_has_three_parents_is_not_read_as_a_stash(self):
        tree = git(self.root, "rev-parse", "HEAD^{tree}")
        (self.root / "third.txt").write_bytes(b"third\n")
        git(self.root, "add", "third.txt")
        parents = [
            git(self.root, "rev-parse", "HEAD"),
            git(self.root, "commit-tree", tree, "-m", "second"),
            git(self.root, "commit-tree", git(self.root, "write-tree"), "-m", "third")]
        git(self.root, "reset", "-q", "--hard")
        tip = git(self.root, "commit-tree", tree, *(word for oid in parents for word in ("-p", oid)), "-m", "octopus")
        git(self.root, "branch", "octopus", tip)
        ref = self.fire("git branch -D octopus")
        self.assertNotIn("untracked", self.helper("show", ref).stdout)
        restored = self.helper("restore", ref)
        self.assertEqual(0, restored.returncode, restored.stderr)
        place = self.root / ".claude" / "worktrees" / ("rescue-" + ref.removeprefix("refs/rescue/"))
        self.assertFalse((place / "third.txt").exists())

    def test_restore_from_a_linked_worktree_lands_under_the_main_checkout(self):
        ref = self.snapshot()
        linked = self.root / ".claude" / "worktrees" / "other"
        git(self.root, "worktree", "add", "-q", "--detach", str(linked))
        restored = self.helper("restore", ref, cwd=linked)
        self.assertEqual(0, restored.returncode, restored.stderr)
        self.assertTrue((self.root / ".claude" / "worktrees" / ("rescue-" + ref.removeprefix("refs/rescue/"))
                         / "new.txt").is_file())
        self.assertFalse((linked / ".claude" / "worktrees").exists())

    def test_what_is_not_a_rescue_ref_or_is_already_restored_is_refused(self):
        ref = self.snapshot()
        for arguments, status, fragment in (
            (("restore", "refs/heads/main"), 2, "not a rescue ref"),
            (("restore", "--force"), 2, "not a rescue ref"),
            (("show", "refs/rescue/20200101T000000.000000Z-clean"), 3, "no such rescue ref"),
            (("restore",), 2, "usage"),
            (("drop", ref), 2, "usage"),
        ):
            with self.subTest(arguments=arguments):
                done = self.helper(*arguments)
                self.assertEqual(status, done.returncode, done.stderr)
                self.assertIn(fragment, done.stderr)
        self.assertEqual(0, self.helper("restore", ref).returncode)
        again = self.helper("restore", ref)
        self.assertEqual(3, again.returncode)
        self.assertIn("already restored", again.stderr)


if __name__ == "__main__":
    unittest.main()
