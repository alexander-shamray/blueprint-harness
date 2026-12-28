"""rescue-snapshot.py: each destructive class leaves a `refs/rescue/*` ref holding what it would lose.

The hook runs as a process on the event a PreToolUse call carries, in a scratch repository, and the evidence is the
ref and its tree, never the exit code alone (`docs/harness-boundaries.md`, *The rescue hook*).
"""

import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from review_helpers import HOOKS, setUpModule, sign_nothing, temp_root  # noqa: F401 - unittest calls setUpModule

HOOK = HOOKS / "rescue-snapshot.py"
TIMEOUT = 60


def git(root, *arguments, check=True):
    done = subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT)
    if check and done.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)}: {done.stderr}")
    return done.stdout.strip()


def load_hook():
    spec = importlib.util.spec_from_file_location("rescue_snapshot", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Fixture(unittest.TestCase):
    """A repository with one commit, a modified tracked file, an untracked one and an ignored one."""

    def setUp(self):
        super().setUp()
        sign_nothing(self)
        self.root = Path(temp_root(self)) / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        for setting in ("user.name=t", "user.email=t@example.invalid", "core.autocrlf=false"):
            git(self.root, "config", *setting.split("=", 1))
        (self.root / ".gitignore").write_text("ignored.log\n.claude/worktrees/\n", encoding="utf-8")
        (self.root / "tracked.txt").write_text("one\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "one")
        self.base = git(self.root, "rev-parse", "HEAD")

    def dirty(self, root=None):
        root = root or self.root
        (root / "tracked.txt").write_text("one\nmodified\n", encoding="utf-8")
        (root / "untracked.txt").write_text("new\n", encoding="utf-8")
        (root / "ignored.log").write_text("ignored\n", encoding="utf-8")

    def fire(self, command, cwd=None, tool="Bash", project=None):
        """`(stdout, stderr)` of the hook on `command`, after asserting it exited 0."""
        event = {
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "cwd": str(cwd or self.root),
            "tool_input": {"command": command}}
        done = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(project or self.root)})
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout, done.stderr

    def rescues(self, root=None):
        listed = git(root or self.root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/rescue/")
        return dict(line.split() for line in listed.splitlines())

    def only_rescue(self, suffix, root=None):
        refs = self.rescues(root)
        self.assertEqual(1, len(refs), refs)
        (name, oid), = refs.items()
        self.assertRegex(name, r"^refs/rescue/\d{8}T\d{6}\.\d{6}Z-" + suffix + "$")
        return name, oid

    def files_in(self, ref, root=None):
        return set(git(root or self.root, "ls-tree", "-r", "--name-only", ref).split())


class TheWorkingTreeClasses(Fixture):
    def test_each_class_saves_the_modified_and_the_untracked_file(self):
        for command, klass in (
            ("git reset --hard", "reset-hard"),
            ("git reset --hard HEAD~0", "reset-hard"),
            ("git clean -fd", "clean"),
            ("git clean -fdx", "clean"),
            ("git checkout -- tracked.txt", "checkout"),
            ("git checkout .", "checkout"),
            ("git checkout tracked.txt", "checkout"),
            ("git checkout HEAD tracked.txt", "checkout"),
            ("git checkout ./tracked.txt && git status --short", "checkout"),
            ("git checkout '*.txt'", "checkout"),
            ("git checkout {tracked,other}.txt", "checkout"),
            ("git checkout :/", "checkout"),
            ("git checkout --pathspec-from-file=list", "checkout"),
            ('for f in tracked.txt; do git checkout "$f"; done', "checkout"),
            ("git diff --name-only | xargs git checkout --", "checkout"),
            ("git diff --name-only | xargs -n 1 git checkout", "checkout"),
            ("git checkout -f", "checkout"),
            ("git checkout -qf main", "checkout"),
            ("git checkout --force main", "checkout"),
            ("git checkout --ours gone.txt", "checkout"),
            ("git checkout --theirs gone.txt", "checkout"),
            ("git checkout -2 gone.txt", "checkout"),
            ("git switch -f main", "switch"),
            ("git switch --force main", "switch"),
            ("git switch --discard-changes main", "switch"),
            ("git rm -f tracked.txt", "rm"),
            ("git rm -rf .", "rm"),
            ("git rm --force tracked.txt", "rm"),
            ("git mv -f untracked.txt tracked.txt", "mv"),
            ("git mv --force untracked.txt tracked.txt", "mv"),
            ("git merge --abort", "reset-merge"),
            ("git restore --staged --work tracked.txt", "restore"),
            ("git reset --merge", "reset-merge"),
            # git takes a long option by any unambiguous prefix.
            ("git reset --har", "reset-hard"),
            ("git reset --mer", "reset-merge"),
            ("git checkout --forc main", "checkout"),
            ("git switch --discard main", "switch"),
            ("git rm --forc tracked.txt", "rm"),
            ("git restore tracked.txt", "restore"),
            ("git restore --staged --worktree tracked.txt", "restore"),
        ):
            with self.subTest(command=command):
                self.dirty()
                stdout, stderr = self.fire(command)
                self.assertEqual("", stdout, "the hook decided something")
                name, oid = self.only_rescue(klass)
                self.assertIn(name, stderr)
                self.assertIn("git-rescue.sh restore", stderr)
                self.assertEqual(self.base, git(self.root, "rev-parse", f"{oid}^"))
                ignored = {"ignored.log"} if command == "git clean -fdx" else set()
                self.assertEqual({".gitignore", "tracked.txt", "untracked.txt"} | ignored, self.files_in(oid))
                self.assertEqual("one\nmodified", git(self.root, "show", f"{oid}:tracked.txt"))
                git(self.root, "update-ref", "-d", name)

    def test_an_ignored_file_is_not_captured_and_a_clean_tree_writes_no_ref(self):
        (self.root / "ignored.log").write_text("ignored\n", encoding="utf-8")
        _, stderr = self.fire("git reset --hard")
        self.assertEqual({}, self.rescues())
        self.assertNotIn("refs/rescue", stderr)

    def test_the_real_index_is_byte_identical(self):
        self.dirty()
        git(self.root, "add", "tracked.txt")
        index = self.root / ".git" / "index"
        before = index.read_bytes()
        self.fire("git reset --hard")
        self.assertEqual(2, len(self.rescues()))
        self.assertEqual(before, index.read_bytes())
        self.assertEqual("M  tracked.txt", git(self.root, "status", "--short", "--untracked-files=no"))

    def test_a_form_that_loses_nothing_writes_no_ref(self):
        self.dirty()
        for command in (
            "git status",
            "git reset --soft HEAD",
            "git reset",
            "git clean -n",
            "git clean --dry-run -fd",
            "git restore --staged tracked.txt",
            "git checkout main",
            "git stash list",
            "git checkout @{-1}",
            "git checkout -b fix",
            "git checkout -b tracked.txt",
            "git checkout -bfix",
            "git checkout -Bfix main",
            "git switch main",
            "git switch -c fix",
            "git switch -cfix",
            "git switch --force-create fix",
            "git rm tracked.txt",
            "git rm -f --cached tracked.txt",
            "git rm -nf tracked.txt",
            "git rm --dry-run -f tracked.txt",
            "git rm --dry -f tracked.txt",
            "git mv tracked.txt moved.txt",
            "git mv -nf untracked.txt tracked.txt",
            "git merge feature",
            "git restore --stag tracked.txt",
            "git reset --keep HEAD",
            "git branch -v",
            "git push origin feature",
            "echo git reset --hard",
            "git log --grep reset"
        ):
            with self.subTest(command=command):
                stdout, _ = self.fire(command)
                self.assertEqual("", stdout)
                self.assertEqual({}, self.rescues())

    def test_a_command_with_no_class_word_never_loads_the_argv_reader(self):
        hook = load_hook()
        event = json.dumps({"tool_name": "Bash", "cwd": str(self.root), "tool_input": {"command": "git status -sb"}})
        with mock.patch.object(hook, "guard_body", side_effect=AssertionError("loaded")), \
                mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(event.encode("utf-8")))):
            self.assertEqual(0, hook.main())

    def test_the_directory_is_read_as_the_git_guard_reads_it(self):
        sub = self.root / "sub"
        sub.mkdir()
        elsewhere = self.root.parent
        for command, cwd in (
            ("cd sub && git reset --hard", self.root),
            (f"git -C {self.root.as_posix()} reset --hard", elsewhere),
            (f"cd {self.root.as_posix()} && git reset --hard", elsewhere),
            (f"env -C {self.root.as_posix()} git reset --hard", elsewhere),
            ("bash -c 'git reset --hard'", self.root),
            (f"git --git-dir={self.root.as_posix()}/.git --work-tree={self.root.as_posix()} reset --hard", elsewhere),
        ):
            with self.subTest(command=command):
                self.dirty()
                self.fire(command, cwd=cwd)
                name, oid = self.only_rescue("reset-hard")
                self.assertIn("untracked.txt", self.files_in(oid))
                git(self.root, "update-ref", "-d", name)

    def test_a_checkout_path_is_looked_for_where_git_looks_for_it(self):
        (self.root / "sub").mkdir()
        (self.root / "sub" / "inner.txt").write_text("inner\n", encoding="utf-8")
        root = self.root.as_posix()
        for command, cwd in (
            ("git checkout sub/", self.root),
            ("cd sub && git checkout inner.txt", self.root),
            ("git -C sub checkout inner.txt", self.root),
            (f"git --git-dir={root}/.git --work-tree={root} checkout tracked.txt", self.root.parent),
        ):
            with self.subTest(command=command):
                self.dirty()
                self.fire(command, cwd=cwd)
                name, _ = self.only_rescue("checkout")
                git(self.root, "update-ref", "-d", name)
        # `inner.txt` is no path from the root, so there git reads it as a branch.
        self.fire("git checkout inner.txt")
        self.assertEqual({}, self.rescues())

    def test_a_checkout_operand_on_another_machine_is_never_looked_for(self):
        hook = load_hook()
        guard = hook.guard_body()
        guard.EVENT_CWD = str(self.root)
        with mock.patch.object(guard.GRAMMAR, "WINDOWS", True), \
                mock.patch.object(hook.os.path, "lexists", side_effect=AssertionError("opened")):
            self.assertEqual([], hook.read_jobs(guard, "git checkout //host/share/f", (str(self.root),)))

    def test_a_directory_that_is_no_repository_is_not_its_business(self):
        outside = self.root.parent / "plain"
        outside.mkdir()
        stdout, _ = self.fire("git reset --hard", cwd=outside)
        self.assertEqual("", stdout)

    def test_a_repository_outside_the_project_is_never_run_in(self):
        # Its config can name a program `git add` starts, here an fsmonitor, and the hook runs before the prompt.
        other = self.root.parent / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        marker = self.root.parent / "fsmonitor-ran"
        monitor = other / "monitor.sh"
        monitor.write_text(f"#!/bin/sh\necho ran > '{marker.as_posix()}'\n", encoding="utf-8")
        monitor.chmod(0o755)
        git(other, "config", "core.fsmonitor", monitor.as_posix())
        (other / "untracked.txt").write_text("theirs\n", encoding="utf-8")
        self.dirty()
        stdout, _ = self.fire(f"git -C {other.as_posix()} reset --hard && git reset --hard")
        self.assertEqual("", stdout)
        self.assertFalse(marker.exists(), "the hook ran a program another repository's config names")
        self.assertEqual({}, self.rescues(other))
        self.only_rescue("reset-hard")

    def test_the_project_is_the_session_directory_when_none_is_named(self):
        self.dirty()
        event = {"tool_name": "Bash", "cwd": str(self.root), "tool_input": {"command": "git reset --hard"}}
        env = {key: value for key, value in os.environ.items() if key != "CLAUDE_PROJECT_DIR"}
        done = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT,
            env=env)
        self.assertEqual(("", 0), (done.stdout, done.returncode), done.stderr)
        self.only_rescue("reset-hard")

    def test_a_path_on_another_machine_is_never_opened(self):
        # Opening it would reach that machine before the prompt; the guard's own test of a share decides.
        hook = load_hook()
        guard = hook.guard_body()
        guard.EVENT_CWD = str(self.root)
        for command in (
            "git -C //host/share/r reset --hard",
            "git --git-dir=//host/s/.git reset --hard",
            "git --work-tree=//host/s reset --hard",
            "git worktree remove //host/s/w",
            "cd //host/share/r && git clean -fd"
        ):
            with self.subTest(command=command), mock.patch.object(guard.GRAMMAR, "WINDOWS", True):
                self.assertEqual([], hook.read_jobs(guard, command, (str(self.root),)))
        # The same reader finds the job when the path is this machine's, so the empty lists above are the share's.
        local = f"git -C {self.root.as_posix()} reset --hard"
        self.assertEqual(["reset-hard"], [job[1] for job in hook.read_jobs(guard, local, (str(self.root),))])

    def test_a_quote_in_a_heredoc_message_hides_no_reset_behind_it(self):
        # `git_argv_guard.py` read the message's quote as the end of the word the heredoc stands in.
        hook = load_hook()
        guard = hook.guard_body()
        guard.EVENT_CWD = str(self.root)
        for text in ('a 5" disk', 'a "quoted" word', "it's one", "it's two's"):
            command = f"git commit -m \"$(cat <<'EOS'\n{text}\nEOS\n)\"\ngit reset --hard"
            with self.subTest(command=command):
                self.assertEqual(["reset-hard"], [job[1] for job in hook.read_jobs(guard, command, (str(self.root),))])

    def test_one_tree_reached_two_ways_is_saved_once(self):
        self.dirty()
        (self.root / "sub").mkdir()
        (self.root / "sub" / "deep.txt").write_text("deep\n", encoding="utf-8")
        place = self.root.as_posix()
        for command, saved in (
            (f"git reset --hard; git -C {place} reset --hard; git -C {place}/. reset --hard", 1),
            ("cd sub; git reset --hard", 1),
            ("cd sub; git clean -fdx", 2),
            ("git clean -fdx; git clean -fdx .", 2),
            ("git reset --hard; git clean -fd", 2),
        ):
            with self.subTest(command=command):
                stdout, _ = self.fire(command)
                self.assertEqual("", stdout)
                refs = self.rescues()
                self.assertEqual(saved, len(refs), refs)
                for name in refs:
                    git(self.root, "update-ref", "-d", name)

    def test_a_git_planted_where_the_session_stands_is_not_run(self):
        # Windows looks for a bare name in the current directory first, and a hook cannot rely on the variable that
        # stops it, which Claude Code's own shells set.
        self.dirty()
        mark, nt = self.root / "planted-git-ran", os.name == "nt"
        planted = self.root / ("git.exe" if nt else "git")
        if nt:
            # Any program will do: one that is run as git answers nothing git would, and no ref is written.
            shutil.copyfile(os.path.join(os.environ["SystemRoot"], "System32", "whoami.exe"), planted)
        else:
            planted.write_text(f"#!/bin/sh\necho ran > '{mark}'\n", encoding="utf-8")
            planted.chmod(0o755)
        paths = os.environ["PATH"] if nt else os.pathsep.join([str(self.root), ".", os.environ["PATH"]])
        environment = {name: value for name, value in os.environ.items()
                       if name.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH"}
        event = {"tool_name": "Bash", "cwd": str(self.root), "tool_input": {"command": "git reset --hard"}}
        done = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT,
            cwd=self.root,
            env={**environment, "PATH": paths, "CLAUDE_PROJECT_DIR": str(self.root)})
        self.assertEqual("", done.stdout, done.stderr)
        self.assertFalse(mark.exists(), "the planted git ran")
        self.only_rescue("reset-hard")

    def test_no_git_outside_the_session_is_a_refusal(self):
        hook = load_hook()
        with self.assertRaisesRegex(hook.SnapshotError, "no git is on PATH"):
            hook.git(str(self.root), (), "status")

    def test_a_snapshot_past_its_budget_is_refused_not_cut_short(self):
        self.dirty()
        hook = load_hook()
        hook.DEADLINE[0] = 0.0
        with self.assertRaises(hook.SnapshotError) as raised:
            hook.git(str(self.root), (), "status")
        self.assertIn(f"{hook.BUDGET} seconds", str(raised.exception))

    def test_a_powershell_call_is_not_read(self):
        self.dirty()
        stdout, _ = self.fire("git reset --hard", tool="PowerShell")
        self.assertEqual("", stdout)
        self.assertEqual({}, self.rescues())


class WhatACopyHolds(Fixture):
    """What `git add -A` over a copy of the index would pass by, and a copy still holds or names."""

    def shown(self, ref, path="tracked.txt"):
        return git(self.root, "show", f"{ref}:{path}")

    def nested(self, place, name="nested"):
        """A repository with a commit of its own, inside the one at `place`."""
        inner = place / name
        inner.mkdir()
        git(inner, "init", "-q")
        (inner / "inner.txt").write_text("inner\n", encoding="utf-8")
        git(inner, "add", "-A")
        git(inner, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "inner")

    def test_a_staged_version_is_saved_beside_the_working_one(self):
        (self.root / "tracked.txt").write_text("staged\n", encoding="utf-8")
        git(self.root, "add", "tracked.txt")
        (self.root / "tracked.txt").write_text("working\n", encoding="utf-8")
        _, stderr = self.fire("git reset --hard")
        first, second = sorted(self.rescues())
        self.assertEqual(["working", "staged"], [self.shown(first), self.shown(second)])
        self.assertRegex(stderr, f"the working tree of .* is saved as {first};")
        self.assertRegex(stderr, f"the index of .* is saved as {second};")
        self.assertEqual(self.base, git(self.root, "rev-parse", f"{second}^"))

    def test_a_staged_version_put_back_in_the_working_tree_is_saved(self):
        (self.root / "tracked.txt").write_text("staged\n", encoding="utf-8")
        git(self.root, "add", "tracked.txt")
        (self.root / "tracked.txt").write_text("one\n", encoding="utf-8")
        self.fire("git reset --hard")
        name, _ = self.only_rescue("reset-hard")
        self.assertEqual("staged", self.shown(name))

    def test_an_index_that_is_the_working_tree_is_not_saved_twice(self):
        self.dirty()
        git(self.root, "add", "-A")
        self.fire("git reset --hard")
        self.only_rescue("reset-hard")

    def test_a_split_index_is_read_and_saved(self):
        (self.root / "tracked.txt").write_text("staged\n", encoding="utf-8")
        git(self.root, "add", "tracked.txt")
        git(self.root, "update-index", "--split-index")
        (self.root / "tracked.txt").write_text("one\n", encoding="utf-8")
        self.fire("git reset --hard")
        name, _ = self.only_rescue("reset-hard")
        self.assertEqual("staged", self.shown(name))

    def test_an_index_in_conflict_does_not_stop_the_working_tree_from_being_saved(self):
        git(self.root, "checkout", "-q", "-b", "side")
        for branch, text in (("side", "side\n"), ("main", "main\n")):
            git(self.root, "checkout", "-q", branch)
            (self.root / "tracked.txt").write_text(text, encoding="utf-8")
            git(self.root, "commit", "-q", "-am", branch)
        git(self.root, "merge", "side", check=False)
        self.fire("git reset --hard")
        name, _ = self.only_rescue("reset-hard")
        self.assertIn("<<<<<<<", self.shown(name))

    def test_a_changed_file_marked_to_be_passed_by_is_saved(self):
        for flags in (["--skip-worktree"], ["--assume-unchanged"], ["--skip-worktree", "--assume-unchanged"]):
            with self.subTest(flags=flags):
                for flag in flags:
                    git(self.root, "update-index", flag, "tracked.txt")
                (self.root / "tracked.txt").write_text("marked\n", encoding="utf-8")
                before = (self.root / ".git" / "index").read_bytes()
                self.fire("git reset --hard")
                name, _ = self.only_rescue("reset-hard")
                self.assertEqual("marked", self.shown(name))
                self.assertEqual(before, (self.root / ".git" / "index").read_bytes())
                git(self.root, "update-ref", "-d", name)
                for flag in flags:
                    git(self.root, "update-index", flag.replace("--", "--no-", 1), "tracked.txt")

    def test_what_a_sparse_checkout_leaves_off_the_disk_is_not_saved_as_deleted(self):
        for name in ("kept", "left"):
            (self.root / name).mkdir()
            (self.root / name / "file.txt").write_text("one\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "two")
        git(self.root, "sparse-checkout", "set", "--cone", "kept")
        self.assertFalse((self.root / "left").exists())
        self.fire("git reset --hard")
        self.assertEqual({}, self.rescues())
        # An untracked file outside the sparse checkout, which `git add` refuses unasked.
        (self.root / "left").mkdir()
        (self.root / "left" / "new.txt").write_text("new\n", encoding="utf-8")
        stdout, _ = self.fire("git clean -fd")
        self.assertEqual("", stdout)
        name, _ = self.only_rescue("clean")
        self.assertEqual(
            {".gitignore", "tracked.txt", "kept/file.txt", "left/file.txt", "left/new.txt"},
            self.files_in(name))

    def test_an_edit_in_the_tick_of_the_last_add_is_saved(self):
        tracked, index, tick = self.root / "tracked.txt", self.root / ".git" / "index", (1700000000 * 10 ** 9,) * 2
        # Else the time of the inode, which no call sets, tells the edit.
        git(self.root, "config", "core.trustctime", "false")
        os.utime(tracked, ns=tick)
        git(self.root, "add", "tracked.txt")
        with open(tracked, "r+b") as handle:
            handle.write(b"two\n")
        os.utime(tracked, ns=tick)
        os.utime(index, ns=tick)
        self.fire("git reset --hard")
        name, _ = self.only_rescue("reset-hard")
        self.assertEqual("two", self.shown(name))

    def test_the_nested_repositories_are_named_in_the_line_and_in_the_commit(self):
        self.dirty()
        self.nested(self.root)
        _, stderr = self.fire("git clean -ffd")
        name, _ = self.only_rescue("clean")
        for text in (stderr, git(self.root, "show", "-s", "--format=%B", name)):
            self.assertRegex(text, r"the files of the nested repositories in .* are in no copy: nested\n?")

    def test_a_nested_repository_is_named_where_nothing_else_is_at_stake(self):
        self.nested(self.root)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "a link")
        (self.root / "nested" / "inner.txt").write_text("changed\n", encoding="utf-8")
        stdout, stderr = self.fire("git clean -ffd")
        self.assertEqual("", stdout)
        self.assertIn("are in no copy: nested", stderr)
        self.assertEqual({}, self.rescues())

    def test_a_nested_repository_with_no_commit_refuses_the_command(self):
        (self.root / "nested").mkdir()
        git(self.root / "nested", "init", "-q")
        (self.root / "nested" / "inner.txt").write_text("inner\n", encoding="utf-8")
        stdout, _ = self.fire("git clean -ffd")
        decision = json.loads(stdout)["hookSpecificOutput"]
        self.assertEqual("deny", decision["permissionDecision"])
        self.assertIn("nested", decision["permissionDecisionReason"])
        self.assertEqual({}, self.rescues())


class TheIgnoredFilesACleanDeletes(Fixture):
    """`git clean -x` and `-X`: the copy holds the ignored files that very line deletes, and past a bound it refuses."""

    FILES = ("build/out.o", "build/deep/n.o", "keep.log", "odd é name.log", "sub/in.log", "new/k.log")

    def setUp(self):
        super().setUp()
        (self.root / ".gitignore").write_text("*.log\nbuild/\n.claude/worktrees/\n", encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "tracked.txt").write_text("one\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "two")
        for name in self.FILES:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("ignored\n", encoding="utf-8")

    def saved(self, command, cwd=None):
        """The ignored files the one ref `command` leaves holds, the ref dropped again; none where it leaves none."""
        stdout, _ = self.fire(command, cwd=cwd)
        self.assertEqual("", stdout)
        held = set()
        for name in self.rescues():
            held |= set(git(self.root, "ls-tree", "-r", "-z", "--name-only", name).split("\0")) & set(self.FILES)
            git(self.root, "update-ref", "-d", name)
        return held

    def test_the_copy_holds_what_the_line_deletes(self):
        every = set(self.FILES)
        for command, held in (
            ("git clean -fdx", every),
            ("git clean -fdX", every),
            ("git clean -f -d -x", every),
            ("git clean --force -dx", every),
            ("bash -c 'git clean -fdx'", every),
            ("git clean -fd", set()),
            ("git clean -ndx", set()),
            ("git clean --dry -fdx", set()),
            # Without `-d` git enters no directory it does not track.
            ("git clean -fx", {"keep.log", "odd é name.log", "sub/in.log"}),
            ("git clean -fdx build", {"build/out.o", "build/deep/n.o"}),
            ("git clean -fdx -- build new", {"build/out.o", "build/deep/n.o", "new/k.log"}),
            ("git clean -fdx -e build", every - {"build/out.o", "build/deep/n.o"}),
            # The `n` of a pattern in the cluster is no dry run.
            ("git clean -fdxenew", every - {"new/k.log"}),
            ("git clean -fdx --exclude=build --exclude new", {"keep.log", "odd é name.log", "sub/in.log"}),
            ("d=build; git clean -fdx $d", {"build/out.o", "build/deep/n.o"}),
            # What the line does not spell may be any path, and an unread pattern spares none.
            ('git clean -fdx "$unknown"', every),
            ("git clean -fdx {build,new}", every),
            ("git clean -fdx /nowhere/git/reads", every),
            ('git clean -fdx -e "$unknown"', every),
            # Bash hands git the first match as the pattern and the others as paths, unless the glob is quoted.
            ("git clean -fdx -e *.log", every),
            ("git clean -fdx -e k*.log build", every),
            ("git clean -fdx --exclude=*.log", every),
            ("p='*.log'; git clean -fdx -e $p", every),
            ("d='build new'; git clean -fdx $d", every),
            ("git clean -fdxe '*.log'", {"build/out.o", "build/deep/n.o"}),
            ('git clean -fdx --exclude="*.log"', {"build/out.o", "build/deep/n.o"}),
            ("git clean -fdx -e \\*.log", {"build/out.o", "build/deep/n.o"}),
        ):
            with self.subTest(command=command):
                self.assertEqual(held, self.saved(command))
        # A pathspec reaches above the directory git runs in.
        for command, held in (
            ("git clean -fdx", {"sub/in.log"}),
            ("git clean -fdx ../build", {"build/out.o", "build/deep/n.o"}),
            ("git clean -fdx ../sub/in.log", {"sub/in.log"}),
            ("git clean -fdx ..", every),
            ("git clean -fdx :/", every),
            ("git clean -fdx ':(top)keep.log'", {"keep.log"}),
        ):
            with self.subTest(command=command, cwd="sub"):
                self.assertEqual(held, self.saved(command, cwd=self.root / "sub"))

    def test_an_operand_xargs_supplies_may_be_any_path(self):
        for command in ("echo build | xargs git clean -fdx new", "echo build | xargs -I% git clean -fdx %"):
            with self.subTest(command=command):
                self.assertEqual(set(self.FILES), self.saved(command))

    def test_a_pattern_git_bash_rewrites_spares_nothing(self):
        # `/build` reaches git on Windows as `C:/Program Files/Git/build`.
        hook = load_hook()
        guard = hook.guard_body()
        guard.EVENT_CWD = str(self.root)
        for pattern in ("-e /build", "-e/build", "-e '/build'", "--exclude=/build"):
            for windows, reach in ((True, ("-ndfx",)), (False, ("-ndfx", "--exclude=/build"))):
                with self.subTest(pattern=pattern, windows=windows), \
                        mock.patch.object(guard.GRAMMAR, "WINDOWS", windows):
                    jobs = hook.read_jobs(guard, f"git clean -fdx {pattern}", (str(self.root),))
                    self.assertEqual([(reach, ())], [job[2] for job in jobs])

    def test_a_pathspec_on_another_machine_is_never_handed_to_git(self):
        # `git clean -n` would open the share before the prompt, so the listing takes every path instead.
        hook = load_hook()
        guard = hook.guard_body()
        guard.EVENT_CWD = str(self.root)
        for path in ("//host/share/x", r"'\\host\share\x'", "':(top)//host/share/x'", "://host/share/x"):
            with self.subTest(path=path), mock.patch.object(guard.GRAMMAR, "WINDOWS", True):
                jobs = hook.read_jobs(guard, f"git clean -fdx {path} build", (str(self.root),))
                self.assertEqual([("clean", ("-ndfx",), ())], [(job[0], *job[2]) for job in jobs])

    def test_a_linked_worktree_a_clean_passes_by_is_no_part_of_the_copy(self):
        git(self.root, "worktree", "add", "-q", "-b", "x", str(self.root / ".claude" / "worktrees" / "x"))
        _, stderr = self.fire("git clean -fdx")
        self.assertNotIn("nested", stderr)
        name, _ = self.only_rescue("clean")
        self.assertNotIn(".claude/worktrees/x", self.files_in(name))

    def test_past_the_bound_the_clean_is_refused_and_told_what_is_large(self):
        for bound, value in (("IGNORED_FILES", 1), ("IGNORED_BYTES", 10)):
            for command, refused in (("git clean -fdx", True), ("git clean -fd", False), ("git clean -fdx new", False)):
                with self.subTest(bound=bound, command=command):
                    hook = load_hook()
                    event = {"tool_name": "Bash", "cwd": str(self.root), "tool_input": {"command": command}}
                    stdin, out = mock.Mock(buffer=io.BytesIO(json.dumps(event).encode("utf-8"))), io.StringIO()
                    with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.root)}), \
                            mock.patch.object(hook, bound, value), mock.patch.object(hook.sys, "stdin", stdin), \
                            redirect_stdout(out), redirect_stderr(io.StringIO()):
                        self.assertEqual(0, hook.main())
                    if not refused:
                        self.assertEqual("", out.getvalue())
                        continue
                    reason = json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecisionReason"]
                    self.assertIn("most in `build/`", reason)
                    self.assertIn("`-e`", reason)


class TheWorktreeClass(Fixture):
    def test_removing_a_worktree_from_the_main_checkout_saves_that_worktree(self):
        linked = self.root / ".claude" / "worktrees" / "x"
        git(self.root, "worktree", "add", "-q", "-b", "x", str(linked))
        self.dirty(linked)
        (self.root / "main-only.txt").write_text("main\n", encoding="utf-8")
        self.fire("git worktree remove -f .claude/worktrees/x")
        name, oid = self.only_rescue("worktree-remove")
        self.assertEqual({".gitignore", "ignored.log", "tracked.txt", "untracked.txt"}, self.files_in(oid))
        self.assertIn(name, git(linked, "for-each-ref", "--format=%(refname)", "refs/rescue/"))

    @unittest.skipUnless(os.name == "nt", "`/tmp` is a mount of Git Bash's on Windows alone")
    def test_a_worktree_spelled_by_git_bashs_tmp_is_saved(self):
        # Made below the mount itself, since a runner may move its own temp directory to another drive.
        holder = tempfile.TemporaryDirectory(dir=load_hook().guard_body().GRAMMAR.git_bash_tmp())
        self.addCleanup(holder.cleanup)
        linked = Path(holder.name) / "wt"
        git(self.root, "worktree", "add", "-q", "-b", "x", str(linked))
        spelled = f"/tmp/{os.path.basename(holder.name)}/wt"
        for command, klass in (
            (f"git worktree remove --force {spelled}", "worktree-remove"),
            (f"git -C {spelled} reset --hard", "reset-hard")
        ):
            with self.subTest(command=command):
                self.dirty(linked)
                self.fire(command)
                name, oid = self.only_rescue(klass)
                ignored = {"ignored.log"} if klass == "worktree-remove" else set()
                self.assertEqual({".gitignore", "tracked.txt", "untracked.txt"} | ignored, self.files_in(oid))
                git(self.root, "update-ref", "-d", name)

    def test_a_worktree_holding_ignored_files_alone_is_saved_but_for_the_code_index(self):
        place, _ = self.linked("a", "clean")
        (self.root / ".git" / "info" / "exclude").write_text(".claude/cache/\n", encoding="utf-8")
        index = place / ".claude" / "cache" / "codebase-index"
        index.mkdir(parents=True)
        (index / "index.db").write_text("made again\n", encoding="utf-8")
        for path in (".claude/worktrees/a", '"$w"'):
            self.fire(f"git worktree remove {path}")
            self.assertEqual({}, self.rescues())
        (place / "ignored.log").write_text("ignored\n", encoding="utf-8")
        for path in (".claude/worktrees/a", '"$w"'):
            with self.subTest(path=path):
                self.fire(f"git worktree remove {path}")
                name, oid = self.only_rescue("worktree-remove")
                self.assertEqual({".gitignore", "ignored.log", "tracked.txt"}, self.files_in(oid))
                git(self.root, "update-ref", "-d", name)

    def test_a_worktree_path_that_is_gone_writes_no_ref(self):
        stdout, _ = self.fire("git worktree remove .claude/worktrees/gone")
        self.assertEqual("", stdout)
        self.assertEqual({}, self.rescues())

    def linked(self, *names):
        """A linked worktree for each of `names`, under `.claude/worktrees/`."""
        places = [self.root / ".claude" / "worktrees" / name for name in names]
        for name, place in zip(names, places):
            git(self.root, "worktree", "add", "-q", "-b", name, str(place))
        return places

    def test_a_path_the_line_does_not_spell_saves_every_worktree_that_is_not_clean(self):
        first, second, _ = self.linked("a", "b", "clean")
        self.dirty()
        self.dirty(first)
        self.dirty(second)
        (second / "second.txt").write_text("b\n", encoding="utf-8")
        both = [
            {".gitignore", "ignored.log", "tracked.txt", "untracked.txt"},
            {".gitignore", "ignored.log", "second.txt", "tracked.txt", "untracked.txt"}]
        for command in (
            'for w in a b; do git worktree remove --force "$w"; done',
            # A `cd` leaves two directories the removal may run from, and each worktree is saved once.
            'cd .claude; for w in a b; do git worktree remove --force "$w"; done',
            "echo wt | xargs git worktree remove --force",
            "echo wt | xargs -I% git worktree remove --force %",
            'git worktree remove --force -- "$w"',
            "git worktree remove --force $(cat list)",
            "git worktree remove --force .claude/worktrees/?"
        ):
            with self.subTest(command=command):
                stdout, stderr = self.fire(command)
                self.assertEqual("", stdout)
                refs = self.rescues()
                self.assertTrue(all("worktree-remove" in name for name in refs), refs)
                self.assertEqual(both, sorted((self.files_in(oid) for oid in refs.values()), key=len))
                self.assertNotIn("clean is saved as", stderr)
                for name in refs:
                    self.assertIn(name, stderr)
                    git(self.root, "update-ref", "-d", name)

    def test_a_worktree_the_line_names_is_saved_alone(self):
        for place in self.linked("a", "b"):
            self.dirty(place)
        for command in (
            "git worktree remove --force .claude/worktrees/a",
            "git worktree remove --force -- .claude/worktrees/a",
            # git takes a worktree's last path components for its path.
            "git worktree remove --force a",
            "git worktree remove --force worktrees/a",
            "cd .claude && git worktree remove --force a",
            "w=a; git worktree remove --force \"$w\""
        ):
            with self.subTest(command=command):
                _, stderr = self.fire(command)
                name, _ = self.only_rescue("worktree-remove")
                self.assertRegex(stderr, r"worktrees[\\/]a is saved as")
                git(self.root, "update-ref", "-d", name)

    def test_a_name_two_worktrees_end_in_saves_both(self):
        # git refuses such a name, and the hook cannot say which one the line means.
        for place in self.linked("one/a", "two/a", "ba"):
            self.dirty(place)
        self.fire("git worktree remove --force a")
        self.assertEqual(3, len(self.rescues()))

    def test_a_detached_head_no_ref_holds_is_saved_where_its_worktree_goes(self):
        place, = self.linked("a")
        git(place, "checkout", "-q", "--detach")
        git(place, "commit", "-q", "--allow-empty", "-m", "held by no branch")
        tip = git(place, "rev-parse", "HEAD")
        # A rescue ref ages out, so one at the tip does not count as holding it.
        git(self.root, "update-ref", "refs/rescue/20200101T000000.000000Z-clean", tip)
        for path in (".claude/worktrees/a", '"$w"'):
            with self.subTest(path=path):
                _, stderr = self.fire(f"git worktree remove {path}")
                self.assertIn("the detached `HEAD` of", stderr)
                saved = {name: oid for name, oid in self.rescues().items() if name.endswith("-worktree-remove")}
                self.assertEqual([tip], list(saved.values()))
                git(self.root, "update-ref", "-d", *saved)
        git(self.root, "update-ref", "-d", "refs/rescue/20200101T000000.000000Z-clean")
        for holder in ("refs/heads/b", "refs/tags/t", "refs/remotes/origin/b"):
            with self.subTest(holder=holder):
                git(self.root, "update-ref", holder, tip)
                self.fire("git worktree remove .claude/worktrees/a")
                self.assertEqual({}, self.rescues())
                git(self.root, "update-ref", "-d", holder)

    def test_an_unspelled_worktree_status_calls_clean_is_saved_for_a_marked_file(self):
        place, _ = self.linked("a", "clean")
        git(place, "update-index", "--skip-worktree", "tracked.txt")
        (place / "tracked.txt").write_text("marked\n", encoding="utf-8")
        self.assertEqual("", git(place, "status", "--porcelain"))
        self.fire('git worktree remove "$w"')
        name, _ = self.only_rescue("worktree-remove")
        self.assertEqual("marked", git(self.root, "show", f"{name}:tracked.txt"))

    def test_a_worktree_registered_on_another_machine_is_never_opened(self):
        place, = self.linked("a")
        hook = load_hook()
        guard = mock.Mock(elsewhere=mock.Mock(return_value=False))
        common = str(self.root / ".git")
        # git registers the resolved path, which macOS's temp directory is not.
        self.assertEqual(
            [os.path.realpath(place)],
            [os.path.realpath(path) for path in hook.linked_worktrees(guard, common)])
        guard.elsewhere.return_value = True
        with mock.patch.object(hook.os.path, "isdir", side_effect=[True]):
            self.assertEqual([], hook.linked_worktrees(guard, common))

    def test_an_unspelled_path_that_cannot_be_saved_is_refused_and_asked_for_by_name(self):
        self.dirty(self.linked("a")[0])
        for path, asked in (
                ('"$w"', True),
                (".claude/worktrees/?", True),
                ("a", False),
                (".claude/worktrees/a", False)):
            for failure in ("SnapshotError", "TimeoutExpired"):
                with self.subTest(path=path, failure=failure):
                    hook = load_hook()
                    raised = hook.SnapshotError("past its time") if failure == "SnapshotError" else (
                        subprocess.TimeoutExpired("git", 1))
                    event = {
                        "tool_name": "Bash",
                        "cwd": str(self.root),
                        "tool_input": {"command": f"git worktree remove --force {path}"}}
                    stdin, out = mock.Mock(buffer=io.BytesIO(json.dumps(event).encode("utf-8"))), io.StringIO()
                    with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.root)}), \
                            mock.patch.object(hook, "tree_commits", side_effect=raised), \
                            mock.patch.object(hook.sys, "stdin", stdin), redirect_stdout(out):
                        self.assertEqual(0, hook.main())
                    decision = json.loads(out.getvalue())["hookSpecificOutput"]
                    self.assertEqual("deny", decision["permissionDecision"])
                    said = "name the one to remove by its path" in decision["permissionDecisionReason"]
                    self.assertEqual(asked, said, decision["permissionDecisionReason"])
        self.assertEqual({}, self.rescues())


class TheRefClasses(Fixture):
    def setUp(self):
        super().setUp()
        (self.root / "tracked.txt").write_text("two\n", encoding="utf-8")
        git(self.root, "commit", "-q", "-am", "two")
        self.tip = git(self.root, "rev-parse", "HEAD")
        git(self.root, "branch", "feature", self.tip)
        git(self.root, "branch", "other", self.base)

    def test_each_branch_form_saves_the_tip_it_names(self):
        for command, klass, tips in (
            ("git branch -d feature", "branch-delete", [self.tip]),
            ("git branch -D feature other", "branch-delete", [self.tip, self.base]),
            ("git branch --delete feature", "branch-delete", [self.tip]),
            ("git branch -m other renamed", "branch-move", [self.base]),
            ("git branch -M feature other", "branch-move", [self.tip, self.base]),
            ("git branch --move feature renamed", "branch-move", [self.tip]),
            ("git branch --force other HEAD", "branch-force", [self.base]),
            ("git branch -f other main", "branch-force", [self.base]),
            # git takes a long option by any unambiguous prefix.
            ("git branch --del feature", "branch-delete", [self.tip]),
            ("git branch --mov --force feature other", "branch-move", [self.tip, self.base]),
            ("git branch -C feature other", "branch-copy", [self.base]),
            ("git branch --copy --force feature other", "branch-copy", [self.base]),
            ("git branch -c -f feature other", "branch-copy", [self.base]),
            ("git branch --list --no-list -C feature other", "branch-copy", [self.base]),
            ("git branch -C other", "branch-copy", [self.base]),
            # A copy that does not force refuses a target that exists, so it loses nothing.
            ("git branch -c feature other", "branch-copy", []),
        ):
            with self.subTest(command=command):
                stdout, stderr = self.fire(command)
                self.assertEqual("", stdout)
                refs = self.rescues()
                self.assertTrue(all(klass in name for name in refs), refs)
                self.assertEqual(sorted(tips), sorted(refs.values()))
                for name in refs:
                    self.assertIn(name, stderr)
                    git(self.root, "update-ref", "-d", name)

    def test_a_branch_the_line_does_not_spell_saves_every_branch_but_the_one_checked_out(self):
        for command, klass in (
            ("git branch --merged | xargs git branch -D", "branch-delete"),
            ("echo feature | xargs -I% git branch -D %", "branch-delete"),
            ("echo other | xargs -I% git branch -f % main", "branch-force"),
            ('for b in feature; do git branch -D "$b"; done', "branch-delete"),
            ("git branch -D $(git branch --merged)", "branch-delete"),
            ("git branch -D {feature,other}", "branch-delete"),
            ("git branch -D @{-1}", "branch-delete"),
            ('git branch -D other "$b"', "branch-delete"),
            ('git branch -f "$b" main', "branch-force"),
            ('git branch -C feature "$b"', "branch-copy"),
        ):
            with self.subTest(command=command):
                stdout, stderr = self.fire(command)
                self.assertEqual("", stdout)
                refs = self.rescues()
                self.assertTrue(all(klass in name for name in refs), refs)
                self.assertEqual(sorted([self.tip, self.base]), sorted(refs.values()))
                for branch in ("feature", "other"):
                    self.assertIn(f"refs/heads/{branch} is saved as", stderr)
                for name in refs:
                    git(self.root, "update-ref", "-d", name)

    def test_the_branch_checked_out_is_saved_too_where_the_line_may_leave_it(self):
        git(self.root, "checkout", "-q", "feature")
        for command in (
            'b=$(git branch --show-current); git switch main; git branch -D "$b"',
            'git checkout main && git branch -D "$b"'
        ):
            with self.subTest(command=command):
                _, stderr = self.fire(command)
                self.assertIn("refs/heads/feature is saved as", stderr)

    def test_a_branch_the_line_assigns_itself_saves_that_tip_alone(self):
        self.fire('B=other; git branch -D "$B"')
        _, oid = self.only_rescue("branch-delete")
        self.assertEqual(self.base, oid)

    def test_an_unread_start_point_saves_only_the_branch_it_moves(self):
        self.fire('git branch -f other "$start"')
        _, oid = self.only_rescue("branch-force")
        self.assertEqual(self.base, oid)

    def test_a_run_that_saves_every_branch_pushes_no_earlier_work_out(self):
        # More branches than the 200 runs the hook keeps, and one ref of an earlier run.
        names = [f"refs/heads/many-{n}" for n in range(205)]
        old = "refs/rescue/20200101T000000.000000Z-clean"
        subprocess.run(
            ["git", "-C", str(self.root), "update-ref", "--stdin"],
            check=True,
            timeout=TIMEOUT,
            input="".join(f"create {name} {self.base}\n" for name in [*names, old]).encode("utf-8"))
        self.fire('git branch -D "$b"')
        refs = self.rescues()
        self.assertEqual(208, len(refs))
        self.assertIn(old, refs)

    def test_each_push_form_saves_the_remote_tracking_tip_it_replaces(self):
        git(self.root, "remote", "add", "origin", str(self.root.parent / "nowhere.git"))
        git(self.root, "update-ref", "refs/remotes/origin/feature", self.base)
        git(self.root, "update-ref", "refs/remotes/origin/main", self.base)
        git(self.root, "config", "branch.main.remote", "origin")
        git(self.root, "config", "branch.main.merge", "refs/heads/main")
        for command, klass in (
            ("git push --force origin feature", "push-force"),
            ("git push --force-with-lease origin feature", "push-force"),
            ("git push --force-with-lease=feature:abc origin feature", "push-force"),
            ("git push -f origin HEAD:feature", "push-force"),
            ("git push origin +feature", "push-force"),
            ("git push origin +HEAD:refs/heads/feature", "push-force"),
            ("git push --delete origin feature", "push-delete"),
            ("git push origin --delete feature", "push-delete"),
            ("git push origin :feature", "push-delete"),
            ("git push --force", "push-force"),
            ("git push --force origin HEAD", "push-force"),
        ):
            with self.subTest(command=command):
                stdout, _ = self.fire(command)
                self.assertEqual("", stdout)
                name, oid = self.only_rescue(klass)
                self.assertEqual(self.base, oid)
                git(self.root, "update-ref", "-d", name)
        # Deleting the remote-tracking name loses the same tip, whether the line spells it or not.
        git(self.root, "branch", "-q", "feature-local")
        for command in (
            "git branch -d -r origin/feature",
            "git branch -dr origin/feature",
            "git branch --delete --remotes origin/feature"
        ):
            with self.subTest(command=command):
                self.fire(command)
                name, oid = self.only_rescue("branch-delete")
                self.assertEqual(self.base, oid)
                git(self.root, "update-ref", "-d", name)
        self.fire('git branch -dr "$b"')
        self.assertEqual(2, len(self.rescues()), "the two remote-tracking tips, and no local branch")
        for name in self.rescues():
            git(self.root, "update-ref", "-d", name)
        # A plain push replaces nothing it could not fast-forward.
        self.fire("git push origin feature")
        self.assertEqual({}, self.rescues())
        # A branch with no remote-tracking ref has no tip here to save, so the push is refused until it is fetched.
        for command in ("git push --force origin unknown", "git push origin :unknown"):
            with self.subTest(command=command):
                stdout, _ = self.fire(command)
                reason = json.loads(stdout)["hookSpecificOutput"]["permissionDecisionReason"]
                self.assertIn("refs/remotes/origin/unknown", reason)
                self.assertIn("fetch it first", reason)
                self.assertEqual({}, self.rescues())

    def test_a_stash_drop_saves_the_entry_and_a_clear_saves_every_entry(self):
        for text in ("a\n", "b\n"):
            (self.root / "tracked.txt").write_text(text, encoding="utf-8")
            git(self.root, "stash", "push", "-q")
        entries = git(self.root, "stash", "list", "--format=%H").split()
        for command, klass, saved in (
            ("git stash drop", "stash-drop", [entries[0]]),
            ("git stash drop stash@{1}", "stash-drop", [entries[1]]),
            ("git stash drop 1", "stash-drop", [entries[1]]),
            ("git stash clear", "stash-clear", entries),
            # An entry the line does not spell may be any of them.
            ('git stash drop "$s"', "stash-drop", entries),
            ("echo 1 | xargs git stash drop", "stash-drop", entries),
            ("git stash drop stash@{$n}", "stash-drop", entries),
        ):
            with self.subTest(command=command):
                self.fire(command)
                refs = self.rescues()
                self.assertTrue(all(klass in name for name in refs), refs)
                self.assertEqual(sorted(saved), sorted(refs.values()))
                for name in refs:
                    git(self.root, "update-ref", "-d", name)


class TheStashesOfOneLine(Fixture):
    """The hook runs before the line, so an entry the line itself makes or renumbers is not the one it reads."""

    def setUp(self):
        super().setUp()
        for text in ("a\n", "b\n"):
            (self.root / "tracked.txt").write_text(text, encoding="utf-8")
            git(self.root, "stash", "push", "-q")
        self.entries = git(self.root, "stash", "list", "--format=%H").split()

    def jobs(self, command):
        hook = load_hook()
        guard = hook.guard_body()
        guard.EVENT_CWD = str(self.root)
        return [job[:2] for job in hook.read_jobs(guard, command, (str(self.root),))]

    def test_a_stash_dropped_on_its_own_line_leaves_the_working_tree_and_the_older_entries(self):
        for command in ("git stash -u && git stash drop", "git stash; git stash clear"):
            with self.subTest(command=command):
                self.dirty()
                _, stderr = self.fire(command)
                refs = self.rescues()
                (tree,) = [oid for name, oid in refs.items() if name.endswith("-stash-push")]
                self.assertEqual("one\nmodified", git(self.root, "show", f"{tree}:tracked.txt"))
                self.assertEqual({".gitignore", "tracked.txt", "untracked.txt"}, self.files_in(tree))
                self.assertEqual(sorted([tree, *self.entries]), sorted(refs.values()))
                self.assertIn("the working tree of", stderr.splitlines()[0])
                for name in refs:
                    git(self.root, "update-ref", "-d", name)

    def test_a_second_drop_on_a_line_saves_every_entry(self):
        for command in ("git stash drop && git stash drop", "git stash drop 0 && git stash drop 1"):
            with self.subTest(command=command):
                self.fire(command)
                refs = self.rescues()
                self.assertEqual(sorted(self.entries), sorted(refs.values()))
                for name in refs:
                    git(self.root, "update-ref", "-d", name)

    def test_a_stash_of_ignored_files_dropped_on_its_line_leaves_them_too(self):
        (self.root / "sub").mkdir()
        for command, cwd in (
            ("git stash -a && git stash drop", self.root),
            ("git stash push --all && git stash drop", self.root / "sub")
        ):
            with self.subTest(command=command):
                self.dirty()
                self.fire(command, cwd=cwd)
                refs = self.rescues()
                (tree,) = [oid for name, oid in refs.items() if name.endswith("-stash-push")]
                self.assertIn("ignored.log", self.files_in(tree))
                for name in refs:
                    git(self.root, "update-ref", "-d", name)

    def test_each_line_that_moves_the_list_before_a_drop_saves_all_of_it(self):
        tree, entry, every = ("tree", "stash-push"), ("revision", "stash-drop"), ("stash", "stash-drop")
        for command, expected in (
            ("git stash push -m drop && git stash drop 1", [tree, every]),
            ("git stash -m drop && git stash drop", [tree, every]),
            ("git stash -- tracked.txt && git stash drop", [tree, every]),
            ("git stash save wip && bash -c 'git stash drop'", [tree, every]),
            ("git stash drop && git stash", [tree, every]),
            ("git stash pop && git stash drop", [every]),
            ("git stash branch fix && git stash drop", [every]),
            ("for n in 1 2; do git stash drop; done", [every]),
            ("while git stash drop; do :; done", [every]),
            ("f() { git stash drop; }; f; f", [every]),
            # What a pop put in the tree is in neither the tree nor the list the hook reads.
            ("git stash pop && git reset --hard", [every, ("tree", "reset-hard")]),
            ("git stash pop && git clean -fdx", [every, ("clean", "clean")]),
            ("git stash -u && git -C . stash pop && git reset --hard", [tree, every, ("tree", "reset-hard")]),
            ("git stash store HEAD && git stash drop 1", [every]),
            ("seq 2 | xargs -I{} sh -c 'git stash drop'", [every]),
            # One drop of an entry nothing on the line moved is that entry alone.
            ("git stash apply && git stash drop", [entry]),
            ("git stash list; git stash drop 1", [entry]),
        ):
            with self.subTest(command=command):
                self.assertEqual(expected, self.jobs(command))

    def test_a_stash_the_line_keeps_saves_nothing(self):
        for command in (
            "git stash",
            "git stash -a",
            "git stash push -u -m wip",
            "git stash pop",
            "git stash store HEAD",
            "git stash && git switch main && git stash pop",
            "git stash && git stash apply",
            "for n in 1 2; do git stash; done"
        ):
            with self.subTest(command=command):
                self.assertEqual([], self.jobs(command))


class FailingClosedAndRetention(Fixture):
    def assertRefusedWithReason(self, stdout):
        decision = json.loads(stdout)["hookSpecificOutput"]
        self.assertEqual("deny", decision["permissionDecision"])
        self.assertIn("could not save first", decision["permissionDecisionReason"])

    def test_a_repository_that_cannot_take_the_ref_makes_the_hook_refuse(self):
        self.dirty()
        # A file where the rescue namespace's directory goes: git cannot write any ref under it.
        (self.root / ".git" / "refs" / "rescue").write_text("not a directory\n", encoding="utf-8")
        stdout, _ = self.fire("git reset --hard")
        self.assertRefusedWithReason(stdout)
        self.assertEqual("one\nmodified\n", (self.root / "tracked.txt").read_text(encoding="utf-8"))

    @unittest.skipIf(
        os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
        "a directory's write bit binds only a non-root POSIX user")
    def test_an_unwritable_object_store_makes_the_hook_refuse(self):
        self.dirty()
        objects = self.root / ".git" / "objects"
        modes = {path: path.stat().st_mode for path in [objects, *objects.iterdir()] if path.is_dir()}
        self.addCleanup(lambda: [path.chmod(mode) for path, mode in modes.items()])
        for path in modes:
            path.chmod(stat.S_IRUSR | stat.S_IXUSR)
        stdout, _ = self.fire("git reset --hard")
        self.assertRefusedWithReason(stdout)

    def test_a_crash_while_reading_the_command_admits_it(self):
        hook = load_hook()
        event = json.dumps({"tool_name": "Bash", "cwd": str(self.root), "tool_input": {"command": "git reset --hard"}})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(hook, "read_jobs", side_effect=RuntimeError("unreadable")), \
                mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(event.encode("utf-8")))), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(0, hook.main())
        self.assertEqual("", out.getvalue())
        self.assertIn("unreadable", err.getvalue())

    def test_retention_keeps_the_newest_two_hundred(self):
        old = [f"refs/rescue/20200101T{n // 60:02d}{n % 60:02d}00.000000Z-clean" for n in range(205)]
        # Bytes: a text pipe on Windows ends each line with a CR, which `update-ref --stdin` refuses.
        subprocess.run(
            ["git", "-C", str(self.root), "update-ref", "--stdin"],
            check=True,
            timeout=TIMEOUT,
            input="".join(f"create {name} {self.base}\n" for name in old).encode("utf-8"))
        self.dirty()
        self.fire("git reset --hard")
        refs = sorted(self.rescues())
        self.assertEqual(200, len(refs))
        self.assertTrue(refs[-1].endswith("-reset-hard"), refs[-1])
        self.assertEqual(old[6:], refs[:-1])


if __name__ == "__main__":
    unittest.main()
