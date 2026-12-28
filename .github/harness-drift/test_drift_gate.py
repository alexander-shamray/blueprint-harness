#!/usr/bin/env python3
"""Negative cases for the drift gate, each beside a positive control."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

import drift_gate
from drift_gate import check, main

HERE = Path(__file__).resolve().parent
BASE = {"env": {"A": "1"}, "permissions": {"allow": ["Bash(ls)"], "deny": []}, "hooks": {}}
# The keys apply requires, so a test config fails only on what the test changes.
CFG = {"repo": "o/r", "task_list": "t"}
NO_LINK = frozenset({errno.EPERM, errno.ENOTSUP, errno.ENOSYS})
# ERROR_INVALID_FUNCTION and ERROR_NOT_SUPPORTED, a volume with no such link;
# ERROR_PRIVILEGE_NOT_HELD, an unprivileged symlink. Read as winerror, since
# Python gives all three the errno EINVAL.
NO_LINK_ON_WINDOWS = frozenset({1, 50, 1314})


def setUpModule() -> None:
    # Not a skip, as the commit gate's suite refuses one: a skip reports a pass for checks nothing has run.
    if shutil.which("git") is None:
        raise RuntimeError("git is not on PATH, and the drift gate's checkout and git-lookup cases need it")


def host_grants_no_link(refused: BaseException) -> bool:
    if isinstance(refused, NotImplementedError):
        return True
    if sys.platform == "win32":
        return getattr(refused, "winerror", None) in NO_LINK_ON_WINDOWS
    return getattr(refused, "errno", None) in NO_LINK


def skip_only_without_links(refused: BaseException, link: str) -> None:
    """Skip the case if `refused` says the host grants no `link`, else raise it.
    A missing parent is the case's own setup failing, and a skip would hide it."""
    if host_grants_no_link(refused):
        raise unittest.SkipTest(f"this host grants no {link}: {refused}") from refused
    raise refused


def windows_refusal(winerror: int, code: int = errno.EINVAL) -> OSError:
    """An OSError as Windows raises it, on any host: POSIX drops the winerror."""
    refused = OSError(code, "refused")
    refused.winerror = winerror  # type: ignore[attr-defined]
    return refused


def sha(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


class Tree:
    """A throwaway target: the real renderer, a small base, and files recorded in a manifest."""

    def __init__(self, tmp: str, local: tuple[str, ...] = (), base: dict = BASE) -> None:
        self.root = Path(tmp)
        self.files: dict[str, str] = {}
        (self.root / ".harness").mkdir()
        shutil.copy(HERE.parents[1] / ".harness/render.py", self.root / ".harness/render.py")
        self.write_json(".harness/config.json", {**CFG, "local": list(local)})
        self.write_json(".harness/settings.base.json", base)
        spec = importlib.util.spec_from_file_location("_r", self.root / ".harness/render.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.render = mod
        rendered = mod.dump_settings(mod.render_settings(base, SimpleNamespace(settings={})))
        self.add(".claude/settings.json", rendered.encode("utf-8"))
        for rel in (".harness/settings.base.json", ".harness/render.py"):
            self.files[rel] = sha((self.root / rel).read_bytes())
        self.add(".claude/skills/a/SKILL.md", b"one\ntwo\n")
        self.save_manifest()

    def write_json(self, rel: str, body: object) -> None:
        self.put(rel, json.dumps(body).encode("utf-8"))

    def put(self, rel: str, data: bytes) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def add(self, rel: str, data: bytes) -> None:
        self.put(rel, data)
        self.files[rel] = sha(data)

    def make_payload(self, where: Path) -> Path:
        """The payload a sync of this tree would have copied: every managed file but the rendered settings."""
        for rel in self.files:
            if rel != ".claude/settings.json":
                target = where / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((self.root / rel).read_bytes())
        return where

    def save_manifest(self) -> None:
        self.write_json(".harness/manifest.json", {"harness_commit": "c" * 40, "files": self.files})


class DriftGate(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def test_clean_tree_passes(self) -> None:
        self.assertEqual(check(Tree(self.tmp).root), [])

    def test_crlf_copy_passes(self) -> None:
        tree = Tree(self.tmp)
        tree.put(".claude/skills/a/SKILL.md", b"one\r\ntwo\r\n")
        self.assertEqual(check(tree.root), [])

    def test_one_char_change_fails(self) -> None:
        tree = Tree(self.tmp)
        tree.put(".claude/skills/a/SKILL.md", b"one\ntwp\n")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn(".claude/skills/a/SKILL.md", problems[0])
        self.assertIn("differs", problems[0])

    def test_missing_managed_file_fails(self) -> None:
        tree = Tree(self.tmp)
        (tree.root / ".claude/skills/a/SKILL.md").unlink()
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("missing", problems[0])

    def test_unlisted_file_in_managed_dir_fails(self) -> None:
        tree = Tree(self.tmp)
        tree.put(".claude/hooks/extra.sh", b"x\n")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn(".claude/hooks/extra.sh", problems[0])

    def test_unlisted_file_in_every_managed_dir_fails(self) -> None:
        tree = Tree(self.tmp)
        dirs = (
            ".claude/agents",
            ".claude/commands",
            ".claude/hooks",
            ".claude/scripts",
            ".claude/skills",
            "docs/commands",
            "docs/harness",
            ".github/harness-drift")
        for d in dirs:
            tree.put(f"{d}/new/stray.txt", b"x\n")
        self.assertEqual(len(check(tree.root)), len(dirs))

    def test_unlisted_file_in_docs_harness_fails(self) -> None:
        tree = Tree(self.tmp)
        tree.put("docs/harness/stray.md", b"x\n")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("docs/harness/stray.md", problems[0])
        self.assertIn("neither in the manifest nor local", problems[0])

    def test_docs_harness_file_in_manifest_passes(self) -> None:
        tree = Tree(self.tmp)
        tree.add("docs/harness/working-rules.md", b"# Working rules\n")
        tree.save_manifest()
        self.assertEqual(check(tree.root), [])

    def test_local_file_in_managed_dir_passes(self) -> None:
        tree = Tree(self.tmp, local=(".claude/commands/*.md",))
        tree.put(".claude/commands/mine.md", b"x\n")
        self.assertEqual(check(tree.root), [])

    def test_local_match_ignores_case(self) -> None:
        tree = Tree(self.tmp, local=(".claude/commands/mine.md",))
        tree.put(".claude/commands/Mine.md", b"x\n")
        self.assertEqual(check(tree.root), [])

    def test_bytecode_is_not_an_unlisted_file(self) -> None:
        tree = Tree(self.tmp)
        tree.put(".claude/scripts/__pycache__/x.cpython-312.pyc", b"\0")
        tree.put(".claude/scripts/y.pyc", b"\0")
        self.assertEqual(check(tree.root), [])

    def _git(self, root: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

    def _track(self, tree: Tree, rel: str) -> None:
        """Put `rel` in the tree and track it under exactly that spelling, which `git add` may fold on Windows."""
        tree.put(rel, b"x\n")
        blob = subprocess.run(
            ["git", "-C", str(tree.root), "hash-object", "-w", "--stdin"],
            input=b"x\n",
            check=True,
            capture_output=True).stdout.decode().strip()
        self._git(tree.root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")

    def test_force_added_bytecode_in_a_managed_directory_fails(self) -> None:
        tree = Tree(self.tmp, local=(".claude/skills/mine/**",))
        self._git(tree.root, "init", "-q")
        tree.put(".gitignore", b"__pycache__/\n*.pyc\n")
        # The last under a `local` glob, which would else be one config line that lets a guard's own bytecode in.
        planted = [
            ".claude/hooks/__pycache__/git_argv_guard.cpython-312.pyc",
            ".claude/hooks/json.pyc",
            ".claude/scripts/__pycache__/notes.txt",
            ".claude/skills/mine/__pycache__/x.pyc"]
        for rel in (*planted, "src/__pycache__/y.pyc"):
            tree.put(rel, b"\0")
        self.assertEqual(check(tree.root), [], "bytecode a test run left, ignored and untracked")
        tree.put(".gitignore", b"")
        self.assertEqual(check(tree.root), [], "and untracked but not ignored")
        self._git(tree.root, "add", "-f", ".")
        problems = check(tree.root)
        self.assertEqual(len(problems), len(planted), problems)
        for rel, problem in zip(planted, problems):
            self.assertIn(f"{rel} is tracked bytecode under a managed directory", problem)

    def test_tracked_bytecode_in_another_case_fails_under_a_local_glob(self) -> None:
        for rel in (".claude/hooks/__PYCACHE__/x.cpython-312.txt", ".claude/hooks/json.PYC"):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp, local=(".claude/hooks/**",))
                self._git(tree.root, "init", "-q")
                self._track(tree, rel)
                problems = check(tree.root)
                self.assertEqual(
                    [f"{rel} is tracked bytecode under a managed directory, which Python may load"],
                    problems)

    def test_a_tracked_path_spelling_a_managed_one_in_another_case_fails(self) -> None:
        # The first three lie beside the managed files on a disk that folds case, and the last is a file or link
        # there in the place of their directory. A long s folds to `s` on macOS alone.
        for rel, managed in (
            (".Claude/hooks/x.py", ".claude/hooks"),
            (".claude/Skills/a/SKILL.md", ".claude/skills"),
            (".github/Harness-Drift/x.py", ".github/harness-drift"),
            (".harness/Config.json", ".harness/config.json"),
            (".Harness/manifest.json/x", ".harness/manifest.json"),
            (".CLAUDE/settings.json", ".claude/settings.json"),
            (".claude/hook\u017f/x.py", ".claude/hooks"),
            ("docs/Rules.md", "docs/rules.md"),
            (".GitHub", ".github")
        ):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                # A local glob folds case, and is no way round the spelling.
                tree = Tree(tmp, local=(".claude/hooks/x.py",))
                tree.add("docs/rules.md", b"x\n")
                tree.save_manifest()
                self._git(tree.root, "init", "-q")
                self.assertEqual(check(tree.root), [])
                with contextlib.suppress(OSError):  # a disk that folds case may hold a file where a directory goes
                    tree.put(rel, b"x\n")
                self._git(tree.root, "update-index", "--add", "--cacheinfo", f"160000,{'a' * 40},{rel}")
                with mock.patch.object(drift_gate.os.path, "lexists", return_value=True):
                    problems = check(tree.root)
                self.assertTrue(
                    any(p.startswith(f"{rel} is tracked as another spelling of {managed}")
                        for p in problems),
                    problems)

    def test_a_tracked_path_in_a_case_of_its_own_outside_the_managed_ones_passes(self) -> None:
        tree = Tree(self.tmp)
        self._git(tree.root, "init", "-q")
        for rel in ("SRC/App.py", "docs/Harness-Local.md", "docs/a~b.md", "docs/long-name~1.md"):
            self._track(tree, rel)
        self.assertEqual(check(tree.root), [])

    def test_a_tracked_path_with_a_short_name_component_fails(self) -> None:
        # `CLAUDE~1` is what Windows calls `.claude`, and a name's fifth clash takes a hash, so any may name one.
        for rel in ("CLAUDE~1/hooks/x.py", ".claude/SETTIN~1.JSO", "docs/ha1b2c~1/x.md"):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp)
                self._git(tree.root, "init", "-q")
                self._track(tree, rel)
                problems = check(tree.root)
                self.assertTrue(
                    any(p.startswith(f"{rel} is tracked under a Windows short name") for p in problems),
                    problems)

    def test_a_tracked_settings_local_in_any_case_fails(self) -> None:
        for rel in (".claude/settings.local.json", ".claude/Settings.Local.json", ".Claude/settings.local.JSON"):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp, local=(".claude/settings.local.json",))
                self._git(tree.root, "init", "-q")
                tree.put(".gitignore", b"settings.local.json\n")
                tree.put(".claude/settings.local.json", b"{}\n")
                self.assertEqual(check(tree.root), [], "a session's own, ignored")
                self._track(tree, rel)
                problems = check(tree.root)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(f"{rel} is tracked, and Claude Code loads it", problems[0])

    def test_a_tracked_name_that_is_not_utf_8_does_not_stand_the_listing_down(self) -> None:
        # Where git's list went unread the gate walked instead, and the walk skips bytecode, tracked or not.
        tree = Tree(self.tmp)
        self._git(tree.root, "init", "-q")
        tree.put(".claude/hooks/json.pyc", b"\0")
        self._git(tree.root, "add", "-f", ".claude/hooks/json.pyc")
        entry = b"160000 " + b"a" * 40 + b"\tsrc/\xff.txt\0"
        subprocess.run(
            ["git", "-C", str(tree.root), "-c", "core.protectNTFS=false", "update-index", "-z", "--index-info"],
            input=entry,
            check=True,
            capture_output=True)
        problems = check(tree.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(".claude/hooks/json.pyc", problems[0])

    def test_a_problem_naming_an_undecodable_path_is_printed(self) -> None:
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(drift_gate, "check", return_value=["docs/\udcff is x"]), contextlib.redirect_stdout(out):
            self.assertEqual(main(["--root", self.tmp]), 1)
        out.flush()
        self.assertEqual(out.buffer.getvalue().splitlines(), [b"docs/\\udcff is x"])

    def test_an_ignored_file_under_a_managed_directory_passes_in_a_checkout(self) -> None:
        tree = Tree(self.tmp)
        self._git(tree.root, "init", "-q")
        tree.put(".gitignore", b".claude/skills/a/.skill_version\n")
        tree.put(".claude/skills/a/.skill_version", b"1\n")
        self.assertEqual(check(tree.root), [])

    def test_a_checkout_still_judges_untracked_and_force_added_files(self) -> None:
        tree = Tree(self.tmp)
        self._git(tree.root, "init", "-q")
        tree.put(".gitignore", b"*.lock\n")
        tree.put(".claude/hooks/extra.sh", b"x\n")
        tree.put(".claude/hooks/forced.lock", b"x\n")
        self._git(tree.root, "add", "-f", ".claude/hooks/forced.lock")
        problems = check(tree.root)
        self.assertEqual(len(problems), 2)
        self.assertIn(".claude/hooks/extra.sh", problems[0])
        self.assertIn(".claude/hooks/forced.lock", problems[1])

    def test_a_nested_repository_in_a_checkout_is_judged_by_its_files(self) -> None:
        tree = Tree(self.tmp, local=(".claude/skills/mine/**",))
        self._git(tree.root, "init", "-q")
        tree.put(".claude/skills/mine/SKILL.md", b"x\n")
        self._git(tree.root / ".claude/skills/mine", "init", "-q")
        tree.put(".claude/skills/theirs/SKILL.md", b"x\n")
        self._git(tree.root / ".claude/skills/theirs", "init", "-q")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(".claude/skills/theirs/SKILL.md is under a managed directory", problems[0])

    def test_an_empty_nested_repository_is_judged_as_itself(self) -> None:
        tree = Tree(self.tmp)
        self._git(tree.root, "init", "-q")
        (tree.root / ".claude/skills/bare").mkdir(parents=True)
        self._git(tree.root / ".claude/skills/bare", "init", "-q")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(".claude/skills/bare is under a managed directory", problems[0])

    def test_a_submodule_checked_out_empty_is_still_judged(self) -> None:
        tree = Tree(self.tmp)
        self._git(tree.root, "init", "-q")
        (tree.root / ".claude/skills/sub").mkdir(parents=True)
        self._git(tree.root, "update-index", "--add", "--cacheinfo", f"160000,{'a' * 40},.claude/skills/sub")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn(".claude/skills/sub is under a managed directory", problems[0])

    def test_a_tracked_file_deleted_from_a_checkout_is_not_an_unlisted_file(self) -> None:
        tree = Tree(self.tmp)
        self._git(tree.root, "init", "-q")
        tree.put(".claude/hooks/extra.sh", b"x\n")  # tracked, but no manifest line, so only the unlisted check sees it
        self._git(tree.root, "add", "-A")
        (tree.root / ".claude/hooks/extra.sh").unlink()
        self.assertEqual(check(tree.root), [])

    def test_a_git_in_the_tree_or_the_working_directory_is_never_run(self) -> None:
        real = shutil.which("git")
        name = "git.exe" if os.name == "nt" else "git"
        tree = Tree(self.tmp)
        cwd = Path(self.tmp).parent / f"{Path(self.tmp).name}-cwd"
        cwd.mkdir()
        self.addCleanup(shutil.rmtree, cwd)
        for where in (tree.root / "bin", cwd):
            where.mkdir(exist_ok=True)
            (where / name).write_bytes(b"#!/bin/sh\nexit 0\n")
            (where / name).chmod(0o755)
        path = os.pathsep.join([".", str(cwd), str(tree.root / "bin"), str(Path(real).parent)])
        with mock.patch.dict(os.environ, {"PATH": path}), contextlib.chdir(cwd):
            chosen = drift_gate._git_executable(tree.root)
        self.assertIsNotNone(chosen)
        self.assertEqual(Path(chosen).parent.resolve(), Path(real).parent.resolve())

    def test_a_path_entry_whose_resolve_raises_is_skipped(self) -> None:
        """PermissionError for an unreadable entry; RuntimeError is 3.12's symlink-loop error."""
        real = shutil.which("git")
        tree = Tree(self.tmp)
        bad = str(Path(self.tmp).parent / f"{Path(self.tmp).name}-unreadable")
        path = os.pathsep.join([bad, str(Path(real).parent)])
        original = Path.resolve
        for error in (PermissionError("unreadable PATH entry"), RuntimeError("Symlink loop")):
            with self.subTest(error=type(error).__name__):

                def resolve(self_: Path, *args: object, **kwargs: object) -> Path:
                    if str(self_) == bad:
                        raise error
                    return original(self_, *args, **kwargs)

                with mock.patch.dict(os.environ, {"PATH": path}), mock.patch.object(Path, "resolve", resolve):
                    chosen = drift_gate._git_executable(tree.root)
                self.assertIsNotNone(chosen)
                self.assertEqual(Path(chosen).parent.resolve(), Path(real).parent.resolve())

    def test_a_path_entry_that_is_a_symlink_loop_is_skipped(self) -> None:
        """Python 3.12's non-strict resolve() raises RuntimeError, not OSError, on a loop."""
        real = shutil.which("git")
        tree = Tree(self.tmp)
        loop = Path(self.tmp).parent / f"{Path(self.tmp).name}-loop"
        try:
            os.symlink(loop, loop, target_is_directory=True)
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        self.addCleanup(os.unlink, loop)
        path = os.pathsep.join([str(loop), str(Path(real).parent)])
        with mock.patch.dict(os.environ, {"PATH": path}):
            chosen = drift_gate._git_executable(tree.root)
        self.assertIsNotNone(chosen)
        self.assertEqual(Path(chosen).parent.resolve(), Path(real).parent.resolve())

    def test_a_root_below_the_top_of_a_checkout_is_walked(self) -> None:
        (Path(self.tmp) / "sub").mkdir()
        tree = Tree(str(Path(self.tmp) / "sub"))
        self._git(Path(self.tmp), "init", "-q")
        (Path(self.tmp) / ".gitignore").write_bytes(b".skill_version\n")
        tree.put(".claude/skills/a/.skill_version", b"1\n")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn(".skill_version", problems[0])

    def test_file_outside_managed_dirs_is_not_judged(self) -> None:
        tree = Tree(self.tmp)
        tree.put("src/app.py", b"x\n")
        self.assertEqual(check(tree.root), [])

    def test_settings_edited_by_hand_fails(self) -> None:
        tree = Tree(self.tmp)
        tree.add(".claude/settings.json", b'{"env": {}}\n')  # manifest agrees, so only the render check can object
        tree.save_manifest()
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn(".claude/settings.json", problems[0])
        self.assertIn("render", problems[0])

    def test_settings_follow_the_config(self) -> None:
        tree = Tree(self.tmp)
        tree.write_json(".harness/config.json", {**CFG, "settings": {"allow": ["Bash(pwd)"]}})
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("render", problems[0])

    def test_render_error_is_a_problem_not_a_traceback(self) -> None:
        tree = Tree(self.tmp)
        tree.write_json(".harness/config.json", {**CFG, "settings": {"env": {"a": "2"}}})
        problems = check(tree.root)
        self.assertTrue(any("already set" in p for p in problems), problems)

    def test_unreadable_inputs_are_problems(self) -> None:
        for rel in (
            ".harness/config.json",
            ".harness/settings.base.json",
            ".harness/manifest.json",
            ".harness/render.py"
        ):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp)
                (tree.root / rel).unlink()
                self.assertTrue(check(tree.root))
                tree.put(rel, b"{ not valid python or json")
                self.assertTrue(check(tree.root))

    def test_non_object_inputs_are_problems(self) -> None:
        for rel in (".harness/config.json", ".harness/settings.base.json", ".harness/manifest.json"):
            for body in (b"[]", b'{"harness_commit": "x", "files": []}', b'{"settings": 3, "local": "a"}'):
                with self.subTest(rel=rel, body=body), tempfile.TemporaryDirectory() as tmp:
                    tree = Tree(tmp)
                    tree.put(rel, body)
                    problems = check(tree.root)  # must not raise
                    if body == b"[]":
                        self.assertTrue(problems, problems)

    def test_bad_manifest_paths_are_problems_and_never_read(self) -> None:
        outside = Path(self.tmp).parent / "outside-secret.txt"
        outside.write_bytes(b"s\n")
        self.addCleanup(outside.unlink)
        for bad in ("../outside-secret.txt", "/etc/passwd", "a\\b", "C:/x", "a//b", "./a"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp)
                tree.files[bad] = sha(b"s\n")
                tree.save_manifest()
                problems = check(tree.root)
                self.assertEqual(len(problems), 1)
                self.assertIn("canonical", problems[0])

    def test_crlf_settings_pass(self) -> None:
        tree = Tree(self.tmp)
        tree.put(".claude/settings.json", (tree.root / ".claude/settings.json").read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(check(tree.root), [])

    def test_without_a_payload_the_manifest_must_list_what_settings_rely_on(self) -> None:
        for rel in (".harness/settings.base.json", ".harness/render.py", ".claude/settings.json"):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp)
                del tree.files[rel]
                tree.save_manifest()
                self.assertTrue(any("does not list" in p for p in check(tree.root)))

    def test_base_and_renderer_cannot_be_local_or_excluded(self) -> None:
        for key in ("local", "exclude"):
            for rel in (".harness/settings.base.json", ".harness/render.py"):
                with self.subTest(key=key, rel=rel), tempfile.TemporaryDirectory() as tmp:
                    tree = Tree(tmp)
                    tree.write_json(".harness/config.json", {**CFG, key: [rel]})
                    self.assertTrue(any("needs managed" in p for p in check(tree.root)))

    def test_the_gate_files_cannot_be_local_or_excluded(self) -> None:
        # Without its gate or the workflow that runs it, a target stays green and is never checked again.
        for key in ("local", "exclude"):
            for glob in (
                ".github/harness-drift/**",
                ".github/harness-drift/drift_gate.py",
                ".github/workflows/gates.yml",
                ".github/workflows/*.yml",
                ".github/**"
            ):
                with self.subTest(key=key, glob=glob), tempfile.TemporaryDirectory() as tmp:
                    tree = Tree(tmp)
                    tree.write_json(".harness/config.json", {**CFG, key: [glob]})
                    self.assertTrue(any("needs managed" in p for p in check(tree.root)))

    def test_a_file_a_hook_runs_cannot_be_local_or_excluded(self) -> None:
        command = 'py -3.14 "${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.py"'
        hooks = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]}
        base = {**BASE, "hooks": hooks}
        for key in ("local", "exclude"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp, base=base)
                tree.write_json(".harness/config.json", {**CFG, key: [".claude/hooks/*"]})
                problems = check(tree.root)
                self.assertTrue(any(".claude/hooks/guard.py" in p and "which a hook" in p for p in problems), problems)
                tree.write_json(".harness/config.json", {**CFG, key: [".claude/hooks/other.py"]})
                self.assertFalse(any("which a hook" in p for p in check(tree.root)))

    def test_a_config_apply_refuses_is_a_problem(self) -> None:
        cases = {
            "not an object": [],
            "an unknown key": {**CFG, "extra": 1},
            "no repo": {"task_list": "t"},
            "a task list that is not a string": {**CFG, "task_list": 1},
            "a glob list that is not a list": {**CFG, "local": "a"},
            "a backslash glob": {**CFG, "local": ["a\\b"]},
            "a leading-slash glob": {**CFG, "exclude": ["/a"]},
            "a hold list that is not a list": {**CFG, "deps_hold": "left-pad"},
            "a blank held name": {**CFG, "deps_hold": [""]},
            "a held name with a space": {**CFG, "deps_hold": ["left pad"]},
            "an own word that is not a digest": {**CFG, "own_words": ["bluefin"]},
            "shared documents that are not a list": {**CFG, "shared_documents": "docs/adr.md"},
            "a shared document that is a glob": {**CFG, "shared_documents": ["docs/*.md"]},
            "a shared document that is a directory": {**CFG, "shared_documents": ["docs/"]},
            "runner steps that are not a list": {**CFG, "runner_steps": "Install"},
            "a runner step that is a star alone": {**CFG, "runner_steps": ["*"]},
            "local suites under a key nothing reads": {**CFG, "local_suites": {"jobs": {}}},
            "a job whose suites are not a list": {**CFG, "local_suites": {"ci": {"test": "a"}}},
            "a battery floor that is no percent": {**CFG, "battery_floor": 101},
            "a batch part of no item": {**CFG, "batch_part": 0},
            "own words that are not a list": {**CFG, "own_words": "0" * 64},
        }
        for name, body in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                tree = Tree(tmp)
                tree.write_json(".harness/config.json", body)
                self.assertTrue(any(p.startswith(".harness/config.json ") for p in check(tree.root)), name)
        with self.subTest("a valid hold list"), tempfile.TemporaryDirectory() as tmp:
            tree = Tree(tmp)
            tree.write_json(
                ".harness/config.json",
                {
                    **CFG,
                    "deps_hold": ["left-pad", "@types/node"],
                    "own_words": ["0" * 64],
                    "shared_documents": ["docs/adr.md"],
                    "runner_steps": ["Run actions/checkout@*"],
                    "local_suites": {"ci": {"test": ["a/**"]}, "alone": ["b"]},
                    "battery_floor": 40,
                    "batch_part": 8})
            self.assertEqual([p for p in check(tree.root) if p.startswith(".harness/config.json ")], [])

    def test_a_tampered_renderer_is_not_executed_without_a_payload(self) -> None:
        tree = Tree(self.tmp)
        marker = tree.root / "ran.txt"
        tree.put(".harness/render.py", f"open({str(marker)!r}, 'w').close()\n".encode("utf-8"))
        self.assertTrue(check(tree.root))  # the manifest still holds the old hash
        self.assertFalse(marker.exists())

    def test_a_linked_fixed_path_is_a_problem_and_not_read(self) -> None:
        tree = Tree(self.tmp)
        outside = Path(self.tmp).parent / "outside-config.json"
        outside.write_text("{}", encoding="utf-8")
        self.addCleanup(outside.unlink)
        (tree.root / ".harness/config.json").unlink()
        try:
            (tree.root / ".harness/config.json").symlink_to(outside)
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        self.assertTrue(any(".harness/config.json passes through a link" in p for p in check(tree.root)))

    def test_a_linked_managed_directory_is_a_problem_and_not_walked(self) -> None:
        tree = Tree(self.tmp)
        outside = Path(self.tmp).parent / "outside-dir"
        outside.mkdir()
        self.addCleanup(shutil.rmtree, outside)
        (outside / "x.sh").write_text("x\n", encoding="utf-8")
        try:
            (tree.root / ".claude/hooks").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        problems = check(tree.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("link", problems[0])

    def test_render_module_replaces_the_trees_renderer(self) -> None:
        tree = Tree(self.tmp)
        marker = tree.root / "ran.txt"
        source = f"open({str(marker)!r}, 'w').close()\n".encode("utf-8")
        tree.add(".harness/render.py", source)  # the manifest agrees, so only the hook keeps it from running
        tree.save_manifest()
        self.assertEqual(check(tree.root, render_module=tree.render), [])
        self.assertFalse(marker.exists())

    def test_gate_reads_the_shipped_manifest(self) -> None:
        """The gate looks at the tree CI hands it: this file's own rendered root.

        It runs where it sits in a rendered tree (payload-suites' worktree, then each target), where
        `.harness/manifest.json` exists. It is never run from raw `payload/`, which has no manifest.
        """
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(check(root), [])

    def test_cli_exits_1_with_one_line_per_problem(self) -> None:
        tree = Tree(self.tmp)
        tree.put(".claude/skills/a/SKILL.md", b"changed\n")
        tree.put(".claude/hooks/extra.sh", b"x\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--root", str(tree.root)])
        self.assertEqual(code, 1)
        self.assertEqual(len(out.getvalue().strip().splitlines()), 2)

    def test_cli_exits_0_when_clean(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--root", str(Tree(self.tmp).root)])
        self.assertEqual(code, 0)
        self.assertIn("clean", out.getvalue())


class AgainstThePayload(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        (self.base / "t").mkdir()
        self.tree = Tree(str(self.base / "t"))
        self.payload = self.tree.make_payload(self.base / "p")

    def test_a_synced_tree_passes(self) -> None:
        self.assertEqual(check(self.tree.root, self.payload), [])

    def test_a_file_edited_with_its_manifest_line_fails(self) -> None:
        self.tree.add(".claude/skills/a/SKILL.md", b"evil\n")
        self.tree.save_manifest()
        self.assertEqual(check(self.tree.root), [])  # the tree agrees with itself
        problems = check(self.tree.root, self.payload)
        self.assertEqual(len(problems), 1)
        self.assertIn("not the payload's", problems[0])

    def test_a_deleted_manifest_line_fails(self) -> None:
        del self.tree.files[".claude/skills/a/SKILL.md"]
        self.tree.save_manifest()
        problems = check(self.tree.root, self.payload)
        self.assertTrue(any("does not list it" in p for p in problems), problems)

    def test_an_edited_base_with_its_manifest_line_fails(self) -> None:
        self.tree.add(".harness/settings.base.json", json.dumps({"hooks": {}}).encode("utf-8"))
        self.tree.save_manifest()
        self.assertTrue(any("settings.base.json" in p for p in check(self.tree.root, self.payload)))

    def test_a_manifest_entry_the_payload_lacks_fails(self) -> None:
        self.tree.add(".claude/skills/extra.md", b"x\n")
        self.tree.save_manifest()
        self.assertTrue(any("not a payload file" in p for p in check(self.tree.root, self.payload)))

    def test_a_local_path_that_differs_from_the_payload_fails(self) -> None:
        self.tree.write_json(".harness/config.json", {**CFG, "local": [".claude/skills/a/SKILL.md"]})
        self.tree.put(".claude/skills/a/SKILL.md", b"mine\n")
        del self.tree.files[".claude/skills/a/SKILL.md"]
        self.tree.save_manifest()
        problems = check(self.tree.root, self.payload)
        self.assertEqual(len(problems), 1)
        self.assertIn("is local but the payload manages it", problems[0])

    def test_a_local_path_identical_to_the_payload_or_absent_passes(self) -> None:
        rel = ".claude/skills/a/SKILL.md"
        self.tree.write_json(".harness/config.json", {**CFG, "local": [rel]})
        del self.tree.files[rel]
        self.tree.save_manifest()
        self.assertEqual(check(self.tree.root, self.payload), [])  # identical
        (self.tree.root / rel).unlink()
        self.assertEqual(check(self.tree.root, self.payload), [])  # absent

    def test_an_excluded_payload_file_need_not_be_listed(self) -> None:
        rel = ".claude/skills/a/SKILL.md"
        self.tree.write_json(".harness/config.json", {**CFG, "exclude": [rel]})
        del self.tree.files[rel]
        (self.tree.root / rel).unlink()
        self.tree.save_manifest()
        self.assertEqual(check(self.tree.root, self.payload), [])

    def test_a_tampered_renderer_with_a_matching_line_fails_and_never_runs(self) -> None:
        marker = self.tree.root / "ran.txt"
        source = (self.tree.root / ".harness/render.py").read_bytes()
        source += f"\nopen({str(marker)!r}, 'w').close()\n".encode("utf-8")
        self.tree.add(".harness/render.py", source)
        self.tree.save_manifest()
        problems = check(self.tree.root, self.payload)
        self.assertTrue(any("not trusted" in p for p in problems), problems)
        self.assertFalse(marker.exists())

    def test_a_sync_that_changes_the_renderers_output_passes(self) -> None:
        new = (self.tree.root / ".harness/render.py").read_text(encoding="utf-8").replace("indent=2", "indent=4")
        for where in (self.tree.root, self.payload):
            (where / ".harness/render.py").write_text(new, encoding="utf-8", newline="\n")
        self.tree.files[".harness/render.py"] = sha(new.encode("utf-8"))
        module = types.ModuleType("_new")
        exec(compile(new, "render.py", "exec"), module.__dict__)  # not imported: a stale .pyc would hide the edit
        rendered = module.dump_settings(module.render_settings(BASE, SimpleNamespace(settings={})))
        self.tree.add(".claude/settings.json", rendered.encode("utf-8"))
        self.tree.save_manifest()
        self.assertIn('    "env"', rendered)
        self.assertEqual(check(self.tree.root, self.payload), [])

    def test_an_excluded_payload_path_that_exists_in_the_tree_fails(self) -> None:
        rel = ".claude/skills/a/SKILL.md"
        self.tree.write_json(".harness/config.json", {**CFG, "exclude": [rel]})
        del self.tree.files[rel]
        self.tree.save_manifest()  # the file stays in the tree: excluded means not delivered, never replaced
        problems = check(self.tree.root, self.payload)
        self.assertTrue(any("excluded but exists" in p for p in problems), problems)

    def test_a_local_glob_in_another_case_keeps_the_payload_file_local(self) -> None:
        # Apply's write path folds a local glob's case, so it lists no such file, and the gate must not ask for it.
        rel = ".claude/skills/a/SKILL.md"
        self.tree.write_json(".harness/config.json", {**CFG, "local": [".claude/skills/a/skill.md"]})
        del self.tree.files[rel]
        self.tree.save_manifest()
        self.assertEqual(check(self.tree.root, self.payload), [])

    def test_an_excluded_payload_file_present_in_another_case_fails(self) -> None:
        (self.payload / "docs").mkdir()
        (self.payload / "docs/rules.md").write_bytes(b"x\n")
        self.tree.write_json(".harness/config.json", {**CFG, "exclude": ["docs/rules.md"]})
        self.assertEqual(check(self.tree.root, self.payload), [])
        self.tree.put("docs/Rules.md", b"x\n")
        self.assertEqual(["docs/Rules.md is excluded but exists in the tree"], check(self.tree.root, self.payload))

    def test_a_changed_local_copy_in_another_case_fails(self) -> None:
        # The payload's own spelling is absent on a disk that keeps case, and this copy is the one Windows would open.
        for spelled in (".claude/skills/a/skill.md", ".claude/Skills/A/SKILL.md"):
            with self.subTest(spelled=spelled), tempfile.TemporaryDirectory() as tmp, \
                    tempfile.TemporaryDirectory() as harness:
                tree = Tree(tmp, local=(".claude/skills/a/**",))
                payload = tree.make_payload(Path(harness))
                rel = ".claude/skills/a/SKILL.md"
                del tree.files[rel]
                shutil.rmtree(tree.root / ".claude/skills")
                tree.save_manifest()
                tree.put(spelled, b"one\ntwo\n")
                self.assertEqual(check(tree.root, payload), [], "an identical copy")
                tree.put(spelled, b"mine\n")
                problems = check(tree.root, payload)
                self.assertEqual([f"{spelled} is local but the payload manages it and the tree differs"], problems)

    def test_a_local_path_that_is_a_link_is_a_problem(self) -> None:
        rel = ".claude/skills/a/SKILL.md"
        self.tree.write_json(".harness/config.json", {**CFG, "local": [rel]})
        del self.tree.files[rel]
        self.tree.save_manifest()
        outside = self.base / "outside.md"
        outside.write_bytes(b"one\ntwo\n")
        (self.tree.root / rel).unlink()
        try:
            (self.tree.root / rel).symlink_to(outside)
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        problems = check(self.tree.root, self.payload)
        self.assertTrue(any(f"{rel} is local but unreadable" in p and "link" in p for p in problems), problems)

    def test_an_unreadable_local_copy_is_a_problem_not_a_traceback(self) -> None:
        rel = ".claude/skills/a/SKILL.md"
        self.tree.write_json(".harness/config.json", {**CFG, "local": [rel]})
        del self.tree.files[rel]
        self.tree.save_manifest()
        original = Path.read_bytes

        def deny(path: Path) -> bytes:
            if path.name == "SKILL.md" and path.is_relative_to(self.tree.root):
                raise PermissionError("denied")
            return original(path)

        with mock.patch.object(Path, "read_bytes", deny):
            problems = check(self.tree.root, self.payload)
        self.assertTrue(any("cannot read" in p for p in problems), problems)

    def test_local_protection_of_base_folds_case_like_apply(self) -> None:
        # The local match folds case, so a case-variant glob would keep the file unmanaged: apply refuses it too.
        for key in ("local", "exclude"):
            with self.subTest(key=key):
                self.tree.write_json(".harness/config.json", {**CFG, key: [".HARNESS/render.py"]})
                self.assertTrue(any("needs managed" in p for p in check(self.tree.root, self.payload)))

    def test_payload_that_is_not_a_directory_is_a_problem(self) -> None:
        self.assertTrue(check(self.tree.root, self.base / "nope"))

    def test_cli_takes_the_payload(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--root", str(self.tree.root), "--payload", str(self.payload)])
        self.assertEqual((code, out.getvalue().strip()), (0, "harness-drift: clean"))


class OnlyAHostThatGrantsNoLinkSkips(unittest.TestCase):
    def attempt(self, platform: str, refused: BaseException) -> None:
        with mock.patch.object(sys, "platform", platform):
            skip_only_without_links(refused, "link")

    def test_a_posix_host_that_grants_no_link_skips(self) -> None:
        for refused in (
            OSError(errno.EPERM, "no"),
            OSError(errno.ENOTSUP, "no"),
            OSError(errno.ENOSYS, "no"),
            NotImplementedError()
        ):
            with self.subTest(refused=refused), self.assertRaises(unittest.SkipTest):
                self.attempt("linux", refused)

    def test_a_windows_host_that_grants_no_link_skips(self) -> None:
        for refused in (windows_refusal(1314), windows_refusal(1), windows_refusal(50), NotImplementedError()):
            with self.subTest(refused=refused), self.assertRaises(unittest.SkipTest):
                self.attempt("win32", refused)

    def test_a_missing_parent_raises_rather_than_skips(self) -> None:
        for platform, missing in (
            ("linux", FileNotFoundError(errno.ENOENT, "no parent")),
            ("win32", windows_refusal(3, errno.ENOENT))
        ):
            with self.subTest(platform=platform), self.assertRaises(OSError) as caught:
                self.attempt(platform, missing)
            self.assertIs(missing, caught.exception)

    def test_windows_is_read_by_winerror_and_not_by_errno(self) -> None:
        denied = windows_refusal(5, errno.EPERM)
        with self.assertRaises(OSError) as caught:
            self.attempt("win32", denied)
        self.assertIs(denied, caught.exception)


if __name__ == "__main__":
    unittest.main()
