"""Tests for apply, over throwaway payload and target trees."""

import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness_sync.apply import ApplyError, apply, glob_match
from harness_sync.config import ConfigError
from harness_sync.manifest import Manifest, file_hash

COMMIT = "a" * 40
BASE = {"env": {}, "permissions": {"allow": [], "deny": []}, "hooks": {}}
CONFIG = {"repo": "o/r", "task_list": ".todo/r.md"}
NO_LINK = frozenset({errno.EPERM, errno.ENOTSUP, errno.ENOSYS})
# ERROR_INVALID_FUNCTION and ERROR_NOT_SUPPORTED, a volume with no such link;
# ERROR_PRIVILEGE_NOT_HELD, an unprivileged symlink. Read as winerror, since
# Python gives all three the errno EINVAL.
NO_LINK_ON_WINDOWS = frozenset({1, 50, 1314})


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


def link_directory(link: Path, outside: Path) -> None:
    """Link `link` to `outside`; where Windows grants no symlink, a junction is the
    same escape, and its failure fails the case."""
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError) as refused:
        if not host_grants_no_link(refused) or os.name != "nt":
            skip_only_without_links(refused, "directory link")
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if made.returncode:
            raise AssertionError(f"mklink /J failed ({made.returncode}): {made.stdout!r} {made.stderr!r}")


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


class GlobTests(unittest.TestCase):
    def test_star_stays_in_one_segment(self) -> None:
        self.assertTrue(glob_match("a/*.md", "a/x.md"))
        self.assertFalse(glob_match("a/*.md", "a/b/x.md"))

    def test_double_star_crosses_segments(self) -> None:
        self.assertTrue(glob_match("a/**", "a/b/c.md"))
        self.assertTrue(glob_match("a/**/x.md", "a/x.md"))
        self.assertTrue(glob_match("a/**/x.md", "a/b/c/x.md"))
        self.assertFalse(glob_match("a/**/x.md", "b/x.md"))

    def test_question_mark_is_one_non_slash_char(self) -> None:
        self.assertTrue(glob_match("a?.md", "ab.md"))
        self.assertFalse(glob_match("a?.md", "a/.md"))

    def test_regex_metacharacters_are_literal(self) -> None:
        self.assertTrue(glob_match("a.md", "a.md"))
        self.assertFalse(glob_match("a.md", "axmd"))
        self.assertTrue(glob_match("a(1)+.md", "a(1)+.md"))


class ApplyTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.payload = Path(tmp.name) / "payload"
        self.target = Path(tmp.name) / "target"
        self.put(self.payload, ".harness/settings.base.json", json.dumps(BASE).encode())
        self.config(CONFIG)

    def put(self, root: Path, rel: str, data: bytes) -> None:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def config(self, cfg: dict) -> None:
        self.put(self.target, ".harness/config.json", json.dumps(cfg).encode())

    def manifest(self) -> Manifest:
        manifest = Manifest.read(self.target / ".harness" / "manifest.json")
        assert manifest is not None
        return manifest

    def test_apply_copies_managed_and_writes_manifest(self) -> None:
        self.put(self.payload, ".claude/commands/x.md", b"x\r\n")
        result = apply(self.payload, self.target, COMMIT)
        # A Windows checkout under core.autocrlf holds the payload as CRLF; the target gets LF.
        self.assertEqual((self.target / ".claude/commands/x.md").read_bytes(), b"x\n")
        self.assertIn(".claude/commands/x.md", result.written)
        self.assertIn(".claude/settings.json", result.written)
        manifest = self.manifest()
        self.assertEqual(manifest.harness_commit, COMMIT)
        self.assertEqual(manifest.files[".claude/commands/x.md"], file_hash(b"x\n"))
        rendered = (self.target / ".claude/settings.json").read_bytes()
        self.assertEqual(manifest.files[".claude/settings.json"], file_hash(rendered))
        self.assertIn(".harness/settings.base.json", manifest.files)
        self.assertNotIn(".harness/manifest.json", manifest.files)

    def test_a_file_of_the_targets_own_the_payload_starts_to_deliver_is_named(self) -> None:
        self.put(self.payload, "docs/kept.md", b"kept\n")
        apply(self.payload, self.target, COMMIT)
        for name in ("docs/theirs.md", "docs/same.md", "docs/new.md"):
            self.put(self.payload, name, b"ours\n")
        self.put(self.payload, "docs/kept.md", b"moved on\n")
        self.put(self.target, "docs/theirs.md", b"theirs\n")
        self.put(self.target, "docs/same.md", b"ours\r\n")
        result = apply(self.payload, self.target, "b" * 40)
        self.assertEqual(result.replaced, ["docs/theirs.md"])
        self.assertIn("docs/theirs.md", result.written)
        self.assertEqual(apply(self.payload, self.target, "c" * 40).replaced, [])

    def test_apply_deletes_file_dropped_from_payload(self) -> None:
        self.put(self.payload, "docs/old.md", b"old\n")
        self.put(self.payload, "docs/keep.md", b"keep\n")
        apply(self.payload, self.target, COMMIT)
        (self.payload / "docs/old.md").unlink()
        result = apply(self.payload, self.target, "b" * 40)
        self.assertEqual(result.deleted, ["docs/old.md"])
        self.assertFalse((self.target / "docs/old.md").exists())
        self.assertNotIn("docs/old.md", self.manifest().files)

    def test_delete_removes_emptied_directories_only(self) -> None:
        self.put(self.payload, "a/b/old.md", b"old\n")
        self.put(self.payload, "a/keep.md", b"k\n")
        apply(self.payload, self.target, COMMIT)
        (self.payload / "a/b/old.md").unlink()
        apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "a/b").exists())
        self.assertTrue((self.target / "a/keep.md").exists())
        self.assertTrue(self.target.exists())

    def test_apply_never_touches_local_path(self) -> None:
        self.config({**CONFIG, "local": ["notes/**"]})
        self.put(self.payload, "notes/a.md", b"payload\n")
        self.put(self.target, "notes/a.md", b"payload\n")
        self.put(self.target, "notes/mine.md", b"mine\n")
        apply(self.payload, self.target, COMMIT)
        self.assertNotIn("notes/a.md", self.manifest().files)
        # an old manifest that lists a local path must not get it deleted
        Manifest(COMMIT, {"notes/mine.md": file_hash(b"mine\n")}).write(self.target / ".harness/manifest.json")
        result = apply(self.payload, self.target, COMMIT)
        self.assertEqual(result.deleted, [])
        self.assertEqual((self.target / "notes/mine.md").read_bytes(), b"mine\n")

    def test_identical_local_path_absent_in_target_is_not_created(self) -> None:
        self.config({**CONFIG, "local": ["notes/**"]})
        self.put(self.payload, "notes/a.md", b"p\n")
        apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "notes/a.md").exists())

    def test_local_shadowing_managed_path_refused(self) -> None:
        self.config({**CONFIG, "local": ["notes/*.md"]})
        self.put(self.payload, "notes/a.md", b"payload\n")
        self.put(self.target, "notes/a.md", b"forked\n")
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("notes/a.md", str(ctx.exception))
        self.assertIn("notes/*.md", str(ctx.exception))
        self.assertFalse((self.target / ".harness/manifest.json").exists())

    def test_excluded_payload_path_not_copied(self) -> None:
        self.config({**CONFIG, "exclude": ["skip/**"]})
        self.put(self.payload, "skip/a.md", b"a\n")
        apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "skip/a.md").exists())
        self.assertNotIn("skip/a.md", self.manifest().files)

    def test_excluded_payload_path_that_exists_in_the_target_is_refused(self) -> None:
        """Exclude means not delivered, never replaced (spec 5.2): a kept copy of a managed file is a fork."""
        self.config({**CONFIG, "exclude": ["skip/**"]})
        self.put(self.payload, "skip/a.md", b"a\n")
        self.put(self.target, "skip/a.md", b"my own\n")
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("skip/a.md", str(ctx.exception))
        self.assertFalse((self.target / ".harness/manifest.json").exists())

    def test_a_file_excluded_after_a_sync_is_removed_not_refused(self) -> None:
        self.put(self.payload, "skip/a.md", b"a\n")
        apply(self.payload, self.target, COMMIT)
        self.config({**CONFIG, "exclude": ["skip/**"]})
        result = apply(self.payload, self.target, COMMIT)
        self.assertIn("skip/a.md", result.deleted)

    def test_a_dropped_path_now_excluded_that_is_a_directory_is_refused(self) -> None:
        self.put(self.payload, "skip/a.md", b"a\n")
        apply(self.payload, self.target, COMMIT)
        (self.target / "skip/a.md").unlink()
        (self.target / "skip/a.md").mkdir()  # a directory now sits where the managed file was
        (self.target / "skip/a.md/inner.txt").write_bytes(b"x")
        self.config({**CONFIG, "exclude": ["skip/**"]})
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("skip/a.md", str(ctx.exception))

    def test_an_excluded_path_that_exists_in_another_case_is_refused(self) -> None:
        self.config({**CONFIG, "exclude": ["skip/**"]})
        self.put(self.payload, "skip/a.md", b"theirs\n")
        self.put(self.target, "Skip/A.md", b"mine\n")
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("Skip/A.md excluded but present", str(ctx.exception))

    def test_a_local_excluded_path_that_exists_is_still_refused(self) -> None:
        self.config({**CONFIG, "exclude": ["skip/**"], "local": ["skip/**"]})
        self.put(self.payload, "skip/a.md", b"a\n")
        self.put(self.target, "skip/a.md", b"a\n")
        with self.assertRaises(ApplyError):
            apply(self.payload, self.target, COMMIT)

    def test_pycache_is_not_walked(self) -> None:
        self.put(self.payload, ".harness/__pycache__/render.cpython-312.pyc", b"\x00")
        self.put(self.payload, ".harness/stray.pyc", b"\x00")
        apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / ".harness/__pycache__").exists())
        self.assertFalse((self.target / ".harness/stray.pyc").exists())

    def test_settings_written_last(self) -> None:
        self.put(self.payload, "a.md", b"a\n")
        order: list[str] = []

        def record(path: Path, data: bytes) -> None:
            order.append(path.relative_to(self.target).as_posix())
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        apply(self.payload, self.target, COMMIT, write=record)
        self.assertEqual(order[-1], ".claude/settings.json")
        self.assertEqual(order[-2], ".harness/manifest.json")
        self.assertEqual(order.count(".claude/settings.json"), 1)

    def test_second_apply_is_unchanged(self) -> None:
        self.put(self.payload, "a.md", b"a\n")
        apply(self.payload, self.target, COMMIT)
        result = apply(self.payload, self.target, COMMIT)
        self.assertEqual((result.written, result.deleted), ([], []))
        self.assertIn("a.md", result.unchanged)
        self.assertIn(".claude/settings.json", result.unchanged)

    def test_crlf_target_is_unchanged_and_not_rewritten(self) -> None:
        self.put(self.payload, "a.cs", b"x\ny\n")
        self.put(self.target, "a.cs", b"x\r\ny\r\n")
        result = apply(self.payload, self.target, COMMIT)
        self.assertIn("a.cs", result.unchanged)
        self.assertEqual((self.target / "a.cs").read_bytes(), b"x\r\ny\r\n")

    def test_crlf_settings_not_rewritten(self) -> None:
        apply(self.payload, self.target, COMMIT)
        path = self.target / ".claude/settings.json"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        crlf = path.read_bytes()
        result = apply(self.payload, self.target, COMMIT)
        self.assertEqual(result.written, [])
        self.assertEqual(path.read_bytes(), crlf)

    def test_changed_file_is_written(self) -> None:
        self.put(self.payload, "a.md", b"1\n")
        apply(self.payload, self.target, COMMIT)
        self.put(self.payload, "a.md", b"2\n")
        result = apply(self.payload, self.target, "b" * 40)
        self.assertEqual(result.written, ["a.md"])
        self.assertEqual(self.manifest().harness_commit, "b" * 40)

    def test_payload_settings_json_refused(self) -> None:
        self.put(self.payload, ".claude/settings.json", b"{}")
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn(".claude/settings.json", str(ctx.exception))

    def test_payload_manifest_or_config_refused(self) -> None:
        for name in ("config.json", "manifest.json"):
            with self.subTest(name=name):
                self.put(self.payload, f".harness/{name}", b"{}")
                with self.assertRaises(ApplyError) as ctx:
                    apply(self.payload, self.target, COMMIT)
                self.assertIn(f".harness/{name}", str(ctx.exception))
                (self.payload / ".harness" / name).unlink()

    def test_missing_settings_base_refused(self) -> None:
        (self.payload / ".harness/settings.base.json").unlink()
        with self.assertRaises(ApplyError):
            apply(self.payload, self.target, COMMIT)

    def test_bad_commit_refused(self) -> None:
        with self.assertRaises(ApplyError):
            apply(self.payload, self.target, "abc")

    # Fix round 1: the manifest and config are editable by any target PR.
    def old_manifest(self, files: dict[str, str]) -> None:
        self.put(self.target, ".harness/manifest.json", Manifest(COMMIT, files).dumps().encode())

    def test_hostile_manifest_entries_refused(self) -> None:
        outside = self.target.parent / "outside.txt"
        outside.write_bytes(b"keep")
        h = "0" * 64
        entries = [
            "../outside.txt",
            str(outside),
            "..\\outside.txt",
            "a\\b",
            "C:/x",
            "a/./b",
            "a//b",
            "",
            ".harness/config.json",
            ".HARNESS/Config.json",
            ".git/config",
            ".Git/config"]
        for entry in entries:
            with self.subTest(entry=entry):
                self.old_manifest({entry: h})
                with self.assertRaises(ApplyError):
                    apply(self.payload, self.target, COMMIT)
                self.assertTrue(outside.exists())
                self.assertTrue((self.target / ".harness/config.json").exists())

    def test_case_variant_of_local_path_not_deleted(self) -> None:
        self.config({**CONFIG, "local": ["notes/**"]})
        self.put(self.target, "notes/a.md", b"mine\n")
        self.old_manifest({"Notes/A.md": "0" * 64})
        result = apply(self.payload, self.target, COMMIT)
        self.assertEqual(result.deleted, [])
        self.assertEqual((self.target / "notes/a.md").read_bytes(), b"mine\n")

    def test_malformed_manifest_refused(self) -> None:
        good = "0" * 64
        bad = [
            b"not json",
            b"[]",
            b'{"harness_commit": "' + COMMIT.encode() + b'"}',
            json.dumps({"harness_commit": COMMIT, "files": []}).encode(),
            json.dumps({"harness_commit": COMMIT, "files": {"a": 1}}).encode(),
            json.dumps({"harness_commit": COMMIT, "files": {"a": "ABC"}}).encode(),
            json.dumps({"harness_commit": "zz", "files": {"a": good}}).encode(),
            json.dumps({"harness_commit": COMMIT, "files": {}, "extra": 1}).encode()]
        for data in bad:
            with self.subTest(data=data):
                self.put(self.target, ".harness/manifest.json", data)
                with self.assertRaises(ApplyError):
                    apply(self.payload, self.target, COMMIT)

    def test_case_only_rename_ends_with_new_name(self) -> None:
        self.put(self.payload, "docs/A.md", b"x\n")
        apply(self.payload, self.target, COMMIT)
        (self.payload / "docs/A.md").unlink()
        self.put(self.payload, "docs/a.md", b"x\n")
        apply(self.payload, self.target, COMMIT)
        self.assertEqual(sorted(os.listdir(self.target / "docs")), ["a.md"])
        self.assertEqual((self.target / "docs/a.md").read_bytes(), b"x\n")
        self.assertIn("docs/a.md", self.manifest().files)

    def test_file_to_directory_swap(self) -> None:
        self.put(self.payload, "docs/x", b"file\n")
        apply(self.payload, self.target, COMMIT)
        (self.payload / "docs/x").unlink()
        self.put(self.payload, "docs/x/y.md", b"y\n")
        apply(self.payload, self.target, COMMIT)
        self.assertEqual((self.target / "docs/x/y.md").read_bytes(), b"y\n")

    def test_directory_to_file_swap(self) -> None:
        self.put(self.payload, "docs/x/y.md", b"y\n")
        apply(self.payload, self.target, COMMIT)
        (self.payload / "docs/x/y.md").unlink()
        (self.payload / "docs/x").rmdir()
        self.put(self.payload, "docs/x", b"file\n")
        apply(self.payload, self.target, COMMIT)
        self.assertEqual((self.target / "docs/x").read_bytes(), b"file\n")

    def test_directory_at_managed_file_path_refused_before_writes(self) -> None:
        self.put(self.payload, "a.md", b"a\n")
        self.put(self.payload, "z.md", b"z\n")
        self.put(self.target, "z.md/stray.txt", b"s")
        with self.assertRaises(ApplyError):
            apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "a.md").exists())

    def test_symlinked_parent_refused(self) -> None:
        outside = self.target.parent / "outside"
        outside.mkdir()
        (self.target).mkdir(exist_ok=True)
        link_directory(self.target / "docs", outside)
        self.put(self.payload, "docs/a.md", b"a\n")
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("passes through a link", str(ctx.exception))
        self.assertEqual(os.listdir(outside), [])

    def test_symlinked_file_refused(self) -> None:
        outside = self.target.parent / "outside.txt"
        outside.write_bytes(b"keep")
        try:
            os.symlink(outside, self.target / "a.md")
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")
        self.put(self.payload, "a.md", b"a\n")
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("passes through a link", str(ctx.exception))
        self.assertEqual(outside.read_bytes(), b"keep")

    def test_base_and_render_must_stay_managed(self) -> None:
        for key in ("exclude", "local"):
            for rel in (".harness/settings.base.json", ".harness/render.py"):
                with self.subTest(key=key, rel=rel):
                    self.config({**CONFIG, key: [rel]})
                    with self.assertRaises(ApplyError) as ctx:
                        apply(self.payload, self.target, COMMIT)
                    self.assertIn(rel, str(ctx.exception))

    def test_the_drift_gate_files_must_stay_managed(self) -> None:
        # Without its gate or the workflow that runs it, a target stays green and is never checked again.
        for key in ("exclude", "local"):
            for glob in (
                ".github/harness-drift/**",
                ".github/harness-drift/drift_gate.py",
                ".github/workflows/gates.yml",
                ".github/workflows/*.yml",
                ".github/**",
                # A local glob is matched folded, so a case variant would keep the gate undelivered too.
                ".GITHUB/harness-drift/**",
                ".github/Workflows/gates.yml"
            ):
                with self.subTest(key=key, glob=glob):
                    self.config({**CONFIG, key: [glob]})
                    with self.assertRaises(ApplyError) as ctx:
                        apply(self.payload, self.target, COMMIT)
                    self.assertIn("drift gate needs managed", str(ctx.exception))

    def test_a_file_a_hook_runs_must_stay_managed(self) -> None:
        command = 'py -3.14 "${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.py"'
        hooks = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]}
        base = {**BASE, "hooks": hooks}
        self.put(self.payload, ".harness/settings.base.json", json.dumps(base).encode())
        self.put(self.payload, ".claude/hooks/guard.py", b"x\n")
        self.put(self.payload, ".claude/hooks/other.py", b"x\n")
        for key in ("exclude", "local"):
            with self.subTest(key=key):
                self.config({**CONFIG, key: [".claude/hooks/*"]})
                with self.assertRaises(ApplyError) as ctx:
                    apply(self.payload, self.target, COMMIT)
                self.assertIn(".claude/hooks/guard.py, which a hook", str(ctx.exception))
        self.config({**CONFIG, "exclude": [".claude/hooks/other.py"]})
        self.assertIn(".claude/hooks/guard.py", apply(self.payload, self.target, COMMIT).written)

    def test_bad_globs_rejected_at_config_load(self) -> None:
        for key in ("local", "exclude"):
            for glob in ("a\\b", "/a"):
                with self.subTest(key=key, glob=glob):
                    self.config({**CONFIG, key: [glob]})
                    with self.assertRaises(ConfigError) as ctx:
                        apply(self.payload, self.target, COMMIT)
                    self.assertIn(f"{key!r} glob", str(ctx.exception))

    # Fix round 2.
    def test_local_protection_is_case_insensitive_on_every_os(self) -> None:
        # Fail safe: a case variant may name the local file on a case-folding mount, so it is kept, never deleted.
        self.config({**CONFIG, "local": ["notes/**"]})
        self.put(self.target, "Notes/A.md", b"x")
        self.old_manifest({"Notes/A.md": "0" * 64})
        result = apply(self.payload, self.target, COMMIT)
        self.assertEqual(result.deleted, [])
        self.assertTrue((self.target / "Notes/A.md").exists())
        self.assertNotIn("Notes/A.md", self.manifest().files)

    def test_a_payload_spelling_a_reserved_path_in_another_case_is_refused(self) -> None:
        # On a case-folding filesystem `.harness/Manifest.json` is the manifest, and `.claude/Settings.json` the
        # rendered settings, so a payload carrying either would overwrite what the target owns or apply renders.
        for rel in (".harness/Manifest.json", ".HARNESS/config.json", ".claude/Settings.json"):
            with self.subTest(rel=rel):
                self.put(self.payload, rel, b"{}\n")
                try:
                    with self.assertRaises(ApplyError):
                        apply(self.payload, self.target, COMMIT)
                finally:
                    (self.payload / rel).unlink()
                self.assertFalse((self.target / ".harness/manifest.json").exists())

    def test_a_payload_file_a_local_glob_names_in_another_case_is_not_managed(self) -> None:
        # As the delete path folds case, so does the write: `docs/Testing.md` local keeps `docs/testing.md` local.
        self.config({**CONFIG, "local": ["docs/Testing.md"]})
        self.put(self.target, "docs/Testing.md", b"mine\n")
        self.put(self.payload, "docs/testing.md", b"theirs\n")
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("docs/Testing.md is local", str(ctx.exception))
        self.assertEqual(b"mine\n", (self.target / "docs/Testing.md").read_bytes())
        self.put(self.target, "docs/Testing.md", b"theirs\n")
        result = apply(self.payload, self.target, COMMIT)
        self.assertNotIn("docs/testing.md", result.written)
        self.assertNotIn("docs/testing.md", self.manifest().files)
        self.assertEqual(["Testing.md"], os.listdir(self.target / "docs"))

    def test_directory_of_empty_subdirectories_makes_way_for_a_file(self) -> None:
        self.put(self.payload, "z.md", b"z\n")
        (self.target / "z.md/sub/deeper").mkdir(parents=True)
        apply(self.payload, self.target, COMMIT)
        self.assertEqual((self.target / "z.md").read_bytes(), b"z\n")

    def test_dropped_files_plus_empty_subdirectory_make_way_for_a_file(self) -> None:
        self.put(self.payload, "x/y.md", b"y\n")
        apply(self.payload, self.target, COMMIT)
        (self.payload / "x/y.md").unlink()
        (self.payload / "x").rmdir()
        self.put(self.payload, "x", b"file\n")
        (self.target / "x/empty").mkdir()
        apply(self.payload, self.target, COMMIT)
        self.assertEqual((self.target / "x").read_bytes(), b"file\n")

    def test_non_canonical_payload_path_refused_up_front(self) -> None:
        pristine = self.payload.parent / "pristine"
        shutil.copytree(self.payload, pristine)
        for name in ("a:b.md", "sub/.git/x", "a\\b.md"):
            with self.subTest(name=name):
                # A fresh payload each time: a name an earlier subtest left would refuse in this one's place.
                shutil.rmtree(self.payload)
                shutil.copytree(pristine, self.payload)
                try:
                    self.put(self.payload, name, b"x")
                except OSError:
                    self.skipTest("this OS cannot create such a file")
                if not (self.payload / name).exists() or "\\" in name and os.name == "nt":
                    self.skipTest("this OS cannot create such a file")
                with self.assertRaises(ApplyError) as ctx:
                    apply(self.payload, self.target, COMMIT)
                self.assertIn("payload", str(ctx.exception))
                self.assertFalse((self.target / ".harness/manifest.json").exists())

    def test_nested_git_manifest_entry_refused(self) -> None:
        self.old_manifest({"sub/.git": "0" * 64})
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn(".git", str(ctx.exception))

    def test_linked_harness_directory_refused_before_config_is_read(self) -> None:
        outside = self.target.parent / "elsewhere"
        outside.mkdir()
        self.put(outside, "config.json", json.dumps(CONFIG).encode())
        shutil.rmtree(self.target / ".harness")
        link_directory(self.target / ".harness", outside)
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("passes through a link", str(ctx.exception))

    # Fix round 3.
    def test_link_inside_directory_at_managed_path_refused_before_any_deletion(self) -> None:
        outside = self.target.parent / "elsewhere"
        outside.mkdir()
        self.put(self.payload, "keep.md", b"k\n")
        self.put(self.payload, "z.md", b"z\n")
        apply(self.payload, self.target, COMMIT)
        (self.payload / "keep.md").unlink()
        (self.target / "z.md").unlink()
        (self.target / "z.md").mkdir()
        link = self.target / "z.md" / "link"
        link_directory(link, outside)
        with self.assertRaises(ApplyError) as ctx:
            apply(self.payload, self.target, COMMIT)
        self.assertIn("link", str(ctx.exception))
        self.assertTrue((self.target / "keep.md").exists())  # no deletion ran
        self.assertTrue(outside.exists())


GENERATOR = Path(__file__).resolve().parents[2] / "payload" / ".github" / "setup-gate" / "setup_docs.py"
# The least manifest the generator documents, its Python pinned in a file the payload manages.
SETUP = {
    "repo": "o/r",
    "about": "A target.",
    "clone": {"url": "https://example.invalid/r.git", "where": "Anywhere."},
    "tools": {"python": {
        "name": "Python",
        "for": "Everything.",
        "os": ["linux"],
        "version": {"pin": {"file": ".github/pin.yml", "pattern": "python-version: '([0-9.]+)'"}},
        "check": {"all": ["python3.14", "--version"]},
        "output": "Python <version>",
        "install": {"linux": "sudo apt install python3.14"}}},
    "roles": {"developer": {
        "title": "Developer",
        "who": "A developer.",
        "tools": ["python"],
        "secrets": [],
        "steps": [],
        "failures": []}},
}


class SetupDocumentsTests(unittest.TestCase):
    """A sync is never committed to, so it carries the setup documents its generator writes."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.payload = Path(tmp.name) / "payload"
        self.target = Path(tmp.name) / "target"
        self.put(self.payload, ".harness/settings.base.json", json.dumps(BASE).encode())
        self.put(self.payload, ".github/setup-gate/setup_docs.py", GENERATOR.read_bytes())
        self.put(self.payload, ".github/pin.yml", b"python-version: '3.14'\n")
        self.put(self.target, ".harness/config.json", json.dumps(CONFIG).encode())
        self.setup_manifest(SETUP)

    def put(self, root: Path, rel: str, data: bytes) -> None:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)

    def setup_manifest(self, body: dict) -> None:
        self.put(self.target, "setup/manifest.json", json.dumps(body).encode())

    def check(self) -> int:
        """The setup gate's step, run with the generator the target now holds."""
        done = subprocess.run(
            [sys.executable, ".github/setup-gate/setup_docs.py", "check"],
            cwd=self.target,
            capture_output=True,
            text=True)
        self.assertNotEqual(done.returncode, 2, done.stderr)
        return done.returncode

    def test_a_sync_changing_the_generators_output_leaves_the_documents_current(self) -> None:
        result = apply(self.payload, self.target, COMMIT)
        self.assertIn("docs/setup/developer.md", result.written)
        self.assertIn("Python | Everything. | 3.14", (self.target / "docs/setup/developer.md").read_text())
        self.assertEqual(self.check(), 0)
        reworded = GENERATOR.read_bytes().replace(b'"Generated by `{generator}`', b'"Written by `{generator}`')
        self.assertNotEqual(reworded, GENERATOR.read_bytes())
        self.put(self.payload, ".github/setup-gate/setup_docs.py", reworded)
        result = apply(self.payload, self.target, COMMIT)
        self.assertIn("docs/setup/developer.md", result.written)
        self.assertIn("Written by", (self.target / "docs/setup/developer.md").read_text())
        self.assertEqual(self.check(), 0)
        self.assertNotIn("docs/setup/developer.md", apply(self.payload, self.target, COMMIT).written)

    def test_a_pin_the_sync_moves_is_read_after_the_write(self) -> None:
        apply(self.payload, self.target, COMMIT)
        self.put(self.payload, ".github/pin.yml", b"python-version: '3.13'\n")
        data = json.loads(json.dumps(SETUP).replace("3.14", "3.13"))
        self.setup_manifest(data)
        apply(self.payload, self.target, COMMIT)
        self.assertIn("Python | Everything. | 3.13", (self.target / "docs/setup/developer.md").read_text())

    def test_a_target_without_a_setup_manifest_gets_no_documents(self) -> None:
        (self.target / "setup/manifest.json").unlink()
        result = apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "docs").exists())
        self.assertNotIn("docs/setup/developer.md", result.written)

    def test_a_manifest_naming_another_generator_keeps_its_documents(self) -> None:
        # The harness's own: its documents are held to the payload's copy, which may be ahead of the rendered one.
        self.setup_manifest({**SETUP, "generator": "payload/.github/setup-gate/setup_docs.py"})
        apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "docs").exists())

    def test_an_excluded_generator_writes_no_documents(self) -> None:
        self.put(
            self.target,
            ".harness/config.json",
            json.dumps({**CONFIG, "exclude": [".github/setup-gate/**"]}).encode())
        apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "docs").exists())

    def test_a_document_a_local_glob_names_is_the_targets(self) -> None:
        self.put(self.target, ".harness/config.json", json.dumps({**CONFIG, "local": ["docs/setup/**"]}).encode())
        result = apply(self.payload, self.target, COMMIT)
        self.assertFalse((self.target / "docs").exists())
        # The site would serve documents the target keeps as its own, so it is not written either.
        self.assertFalse((self.target / "mkdocs.yml").exists())
        self.assertNotIn("mkdocs.yml", result.written)

    def test_a_site_the_target_wrote_itself_refuses_the_apply(self) -> None:
        self.put(self.target, "mkdocs.yml", b"site_name: the target's own\n")
        with self.assertRaisesRegex(ApplyError, "mkdocs.yml is the repository's own"):
            apply(self.payload, self.target, COMMIT)
        self.assertEqual(b"site_name: the target's own\n", (self.target / "mkdocs.yml").read_bytes())

    def test_a_manifest_the_generator_refuses_is_an_apply_error_naming_it(self) -> None:
        self.setup_manifest({**SETUP, "roles": {"developer": {**SETUP["roles"]["developer"], "tools": ["node"]}}})
        with self.assertRaisesRegex(ApplyError, "refuses setup/manifest.json.*node"):
            apply(self.payload, self.target, COMMIT)

    def test_a_pin_file_outside_the_target_is_refused_before_the_generator_reads_it(self) -> None:
        # The sync job holds its token in the environment, which a pin read from /proc/self/environ would commit.
        outside = self.target.parent / "secret.txt"
        outside.write_text("python-version: '9.9'\n")
        for rel in (outside.as_posix(), "../secret.txt", "/proc/self/environ"):
            with self.subTest(rel=rel):
                pinned = json.loads(json.dumps(SETUP))
                # A minimum, which no install line need repeat, so the generator itself would take what it reads.
                pinned["tools"]["python"]["version"] = {"minimum": {
                    "file": rel,
                    "pattern": "python-version: '([0-9.]+)'"}}
                self.setup_manifest(pinned)
                with self.assertRaises(ApplyError):
                    apply(self.payload, self.target, COMMIT)
                self.assertFalse((self.target / "docs").exists())


if __name__ == "__main__":
    unittest.main()
