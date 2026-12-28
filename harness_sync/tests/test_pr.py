"""Tests for the sync pull request, over real git repositories with a bare origin and a fake `gh`."""

import contextlib
import dataclasses
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from harness_sync.__main__ import main
from harness_sync.apply import apply
from harness_sync.manifest import Manifest
from harness_sync.pr import HOLD, SyncError, _ensure_trailer, open_sync_pr, pr_body

PAYLOAD_GATES = Path(__file__).resolve().parents[2] / "payload/.github"
RUN_URL = "https://github.com/alexander-shamray/blueprint-harness/actions/runs/123"
HEAD = "a" * 40
BASE = {"env": {}, "permissions": {"allow": [], "deny": []}, "hooks": {}}
CONFIG = {"repo": "o/r", "task_list": ".todo/r.md"}
# The test repositories commit under an identity of their own, so the sync commit's author is the tool's or nobody's.
SEED = ("-c", "user.name=Seed", "-c", "user.email=seed@example.invalid", "-c", "commit.gpgsign=false")


def _load(name: str, rel: str):
    """The gates ship in the payload and import nothing from here, so they are loaded by path."""
    spec = importlib.util.spec_from_file_location(name, PAYLOAD_GATES / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout


class FakeGh:
    """Answers the `gh pr` calls the sync makes; a created pull request joins the open list, as on GitHub."""

    def __init__(
        self,
        origin: Path,
        open_prs: list[dict] | None = None,
        number: int = 42,
        fail_after_create=False,
        fail_on_list=False,
        lost_heads=0,
        lost_runs=0,
        runs_refused=False
    ):
        self.origin = origin
        # GitHub's lapses: the first pushed tips it reads that it leaves the pull request's head behind, or runs nothing on.
        self.lost_heads, self.lost_runs, self.runs_refused = lost_heads, lost_runs, runs_refused
        self.tips: list[str] = []
        self.open_prs = list(open_prs or [])
        self.number = number
        self.fail_after_create = fail_after_create
        self.fail_on_list = fail_on_list
        self.calls: list[list[str]] = []
        self.created: dict[str, str] = {}
        self.tip_at_create: str | None = None
        self.tip_at_close: list[str] = []

    def _tip(self, branch: str) -> str:
        return git(self.origin, "rev-parse", f"refs/heads/{branch}").strip()

    def run(self, args: list[str]) -> str:
        self.calls.append(list(args))
        if args[:2] == ["pr", "list"]:
            if self.fail_on_list:
                raise SyncError("gh pr list failed: simulated")
            return json.dumps(self.open_prs, default=str)
        if args[:2] == ["pr", "create"]:
            opts = dict(zip(args[2::2], args[3::2]))
            self.created = opts
            self.tip_at_create = self._tip(opts["--head"])
            self.open_prs.append({"number": self.number, "headRefName": opts["--head"], "isCrossRepository": False})
            if self.fail_after_create:
                raise SyncError("simulated failure after the pull request was created")
            return f"https://github.com/o/r/pull/{self.number}\n"
        if args[:2] == ["pr", "view"] and "comments" in args[-1]:
            pr = [pr for pr in self.open_prs if str(pr["number"]) == args[2]][-1]
            answer = pr.get("landing", {"headRefOid": HEAD, "comments": []})
            if isinstance(answer, Exception):
                raise answer
            return answer if isinstance(answer, str) else json.dumps(answer)
        if args[:2] == ["pr", "view"] and args[-1] == "createdAt":
            pr = [pr for pr in self.open_prs if str(pr["number"]) == args[2]][-1]
            return json.dumps({"createdAt": pr.get("createdAt", "2026-01-01T00:00:00Z")})
        if args[:2] == ["pr", "view"]:
            tip = self._tip([pr["headRefName"] for pr in self.open_prs if str(pr["number"]) == args[2]][-1])
            if tip not in self.tips:
                self.tips.append(tip)
            return json.dumps({"headRefOid": "0" * 40 if tip in self.tips[:self.lost_heads] else tip})
        if args[:2] == ["run", "list"]:
            if self.runs_refused:
                raise SyncError("gh run list failed: HTTP 403: Resource not accessible by personal access token")
            lost = args[args.index("--commit") + 1] in self.tips[:self.lost_runs]
            return json.dumps([] if lost else [{"databaseId": 1}])
        if args[:2] == ["pr", "close"]:
            if "--head" in self.created:
                self.tip_at_close.append(self._tip(self.created["--head"]))
            self.open_prs = [pr for pr in self.open_prs if str(pr["number"]) != args[2]]
            return ""
        raise AssertionError(f"unexpected gh call {args}")

    def closes(self) -> list[list[str]]:
        return [call for call in self.calls if call[:2] == ["pr", "close"]]


class SyncTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.harness, self.origin, self.target = root / "harness", root / "origin.git", root / "target"
        # The harness checkout orders commits, so it is a real repository: old, then new on top of it.
        git(root, "init", "-q", "-b", "main", str(self.harness))
        self.old = self.harness_commit("harness: old")
        self.new = self.harness_commit("harness: new")
        self.payload = self.harness / "payload"
        self.put(self.payload, ".harness/settings.base.json", json.dumps(BASE))
        self.put(self.payload, "docs/a.md", "a\n")
        self.put(self.payload, "docs/b.md", "b\n")
        self.put(self.payload, "docs/c.md", "c\n")
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(root, "init", "-q", "-b", "main", str(self.target))
        git(self.target, "config", "core.autocrlf", "false")
        git(self.target, "remote", "add", "origin", str(self.origin))
        self.put(self.target, ".harness/config.json", json.dumps(CONFIG))
        self.put(self.target, "README.md", "target\n")
        # No test waits; a wait moves git's clock instead, so a commit made again after one is a new commit.
        self.now = 1_800_000_000
        for patch in (
            mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": f"{self.now} +0000"}),
            mock.patch("harness_sync.pr.time.sleep", self.wait)
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def wait(self, seconds: float) -> None:
        self.now += int(seconds)
        os.environ["GIT_COMMITTER_DATE"] = f"{self.now} +0000"

    def harness_commit(self, message: str) -> str:
        git(self.harness, *SEED, "commit", "-q", "--allow-empty", "-m", message)
        return git(self.harness, "rev-parse", "HEAD").strip()

    def side_commit(self, branch: str) -> str:
        """A commit ahead of main's tip but off main, on `branch`; the harness stays on main."""
        git(self.harness, "checkout", "-q", "-b", branch)
        sha = self.harness_commit(f"harness: {branch}")
        git(self.harness, "checkout", "-q", "main")
        return sha

    def put(self, root: Path, rel: str, text: str) -> None:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def seed(self, synced: bool = True, at: str | None = None) -> None:
        """The target's main: onboarded and, when synced, holding the payload under a manifest naming `at`."""
        if synced:
            apply(self.payload, self.target, at or self.old)
        git(self.target, "add", "-A")
        git(self.target, *SEED, "commit", "-q", "-m", "chore: seed")
        git(self.target, "push", "-q", "origin", "main")

    def sync(self, gh: FakeGh, commit: str | None = None, run_url: str | None = RUN_URL):
        return open_sync_pr(self.target, commit or self.new, gh, payload=self.payload, run_url=run_url)

    def branch(self, commit: str | None = None) -> str:
        return f"chore/harness-sync-{(commit or self.new)[:7]}"

    def remote_tip(self, branch: str) -> str:
        return git(self.origin, "rev-parse", f"refs/heads/{branch}").strip()

    def remote_branches(self) -> list[str]:
        return git(self.origin, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()

    def message(self, sha: str) -> str:
        return git(self.origin, "show", "-s", "--format=%B", sha)

    def trailers(self, sha: str) -> list[str]:
        out = subprocess.run(
            ["git", "interpret-trailers", "--parse"],
            input=self.message(sha),
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout
        return out.splitlines()

    def change_payload(self) -> None:
        """b changes, c is dropped, a is left as it was."""
        self.put(self.payload, "docs/b.md", "b, revised\n")
        (self.payload / "docs/c.md").unlink()

    def assert_clean(self) -> None:
        self.assertEqual(git(self.target, "status", "--porcelain", "--untracked-files=all"), "")


class NothingToSyncTests(SyncTestCase):
    def test_nothing_to_sync_opens_nothing(self) -> None:
        # Review Focus 5: the payload is what main already holds, so only the manifest's commit would move.
        self.seed()
        gh = FakeGh(self.origin)
        outcome = self.sync(gh)
        self.assertEqual(outcome.state, "current")
        self.assertIsNone(outcome.pr)
        self.assertEqual(outcome.superseded, [])
        self.assertIn(self.old[:7], outcome.reason)
        # It reads the open pull requests to find stale syncs (R31), and nothing more.
        self.assertEqual([call[:2] for call in gh.calls], [["pr", "list"]])
        self.assert_clean()
        self.assertEqual(Manifest.read(self.target / ".harness/manifest.json").harness_commit, self.old)
        self.assertEqual(self.remote_branches(), ["main"])
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_a_manifest_whose_file_list_changes_is_not_current(self) -> None:
        # A managed file the target's config now keeps local is neither written nor deleted, yet the manifest drops
        # it, and the drift gate reads the manifest: that change is the sync.
        self.seed()
        config = self.target / ".harness/config.json"
        cfg = json.loads(config.read_text(encoding="utf-8"))
        config.write_text(json.dumps({**cfg, "local": [*cfg.get("local", []), "docs/b.md"]}), encoding="utf-8")
        git(self.target, "add", "-A")
        git(self.target, *SEED, "commit", "-q", "-m", "chore: keep b local")
        git(self.target, "push", "-q", "origin", "main")
        outcome = self.sync(FakeGh(self.origin))
        self.assertNotEqual("current", outcome.state, outcome.reason)
        pushed = json.loads(git(self.origin, "show", f"{self.branch()}:.harness/manifest.json"))
        self.assertNotIn("docs/b.md", pushed["files"])

    def test_current_closes_the_stale_syncs(self) -> None:
        # R31: a target already current makes every open sync stale; a fork's look-alike is not ours to close.
        self.seed()
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 5, "headRefName": self.branch(self.old), "isCrossRepository": False},
                {"number": 6, "headRefName": "chore/harness-sync-fedcba9", "isCrossRepository": False},
                {"number": 8, "headRefName": "chore/harness-sync-1111111", "isCrossRepository": True},
                {"number": 9, "headRefName": "docs/unrelated", "isCrossRepository": False},
                {"number": 10, "headRefName": "chore/harness-sync-notes", "isCrossRepository": False},
            ])
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("current", None, [5, 6]))
        closes = gh.closes()
        self.assertEqual([call[2] for call in closes], ["5", "6"])
        for call in closes:
            self.assertIn("--delete-branch", call)
            comment = call[call.index("--comment") + 1]
            self.assertIn(f"blueprint-harness {self.new[:7]} leaves this target current; this sync is stale", comment)
        self.assertFalse(any(call[:2] == ["pr", "create"] for call in gh.calls))
        self.assert_clean()

    def test_downgrade_is_refused(self) -> None:
        # R30: the target already holds the newer sync, so a run carrying the older commit opens nothing.
        self.seed(at=self.new)
        self.change_payload()
        gh = FakeGh(self.origin)
        with self.assertRaisesRegex(SyncError, "only moves forward"):
            self.sync(gh, self.old)
        self.assertEqual(gh.calls, [])
        self.assert_clean()
        self.assertEqual(self.remote_branches(), ["main"])

    def test_commit_outside_the_harness_history_is_refused(self) -> None:
        self.seed()
        self.change_payload()
        with self.assertRaisesRegex(SyncError, "not in the harness checkout"):
            self.sync(FakeGh(self.origin), "f" * 40)
        self.assert_clean()

    def test_target_without_config_is_not_onboarded(self) -> None:
        (self.target / ".harness/config.json").unlink()
        self.seed(synced=False)
        gh = FakeGh(self.origin)
        outcome = self.sync(gh)
        self.assertEqual(outcome.state, "current")
        self.assertIsNone(outcome.pr)
        self.assertEqual(outcome.superseded, [])
        self.assertIn("not onboarded", outcome.reason)
        self.assertEqual(gh.calls, [])
        self.assert_clean()
        self.assertEqual(self.remote_branches(), ["main"])

    def test_first_sync_opens_even_when_every_file_is_already_in_place(self) -> None:
        # A first manifest is the drift gate's whole input, so its arrival alone is worth a pull request.
        apply(self.payload, self.target, self.old)
        (self.target / ".harness/manifest.json").unlink()
        self.seed(synced=False)
        gh = FakeGh(self.origin)
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr), ("opened", 42))
        row = re.search(r"^\| Touch set \| (.*) \|$", gh.created["--body"], re.MULTILINE)
        self.assertEqual(row.group(1), "`.harness/manifest.json`")

    def test_dirty_checkout_is_refused(self) -> None:
        self.seed()
        self.change_payload()
        self.put(self.target, "stray.txt", "x\n")
        with self.assertRaises(SyncError):
            self.sync(FakeGh(self.origin))


class OpenedTests(SyncTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.seed()
        self.base_sha = git(self.target, "rev-parse", "HEAD").strip()
        self.change_payload()

    def test_opened_pr_body_has_class_touch_set_closes(self) -> None:
        gh = FakeGh(self.origin)
        outcome = self.sync(gh)
        self.assertEqual(outcome.state, "opened")
        self.assertEqual(outcome.pr, 42)
        body = gh.created["--body"]
        self.assertEqual(gh.created["--title"], f"chore(harness): sync to blueprint-harness {self.new[:7]}")
        self.assertEqual(gh.created["--head"], self.branch())
        self.assertEqual(gh.created["--base"], "main")
        self.assertIn("| | |\n|---|---|\n| Class | D |\n| Touch set | ", body)
        self.assertIn("\n| Closes | — |\n", body)
        self.assertIn(f"https://github.com/alexander-shamray/blueprint-harness/commit/{self.new}", body)
        self.assertIn("## What changed", body)
        self.assertIn("`docs/b.md`", body.split("## What changed", 1)[1])
        self.assertIn("`docs/c.md`", body.split("## What changed", 1)[1])
        # The run that opened it, not a session: no session writes a sync.
        self.assertTrue(body.endswith(f"\n\nOpened by the blueprint-harness sync workflow, in run {RUN_URL}.\n"))
        self.assertNotIn("claude.ai/code/session", body)
        self.assertNotIn("**Replaced", body)

    def test_a_file_of_the_targets_own_the_sync_replaces_is_named_in_the_body(self) -> None:
        body = pr_body("a" * 40, ["docs/a.md", "docs/b.md"], [], None, ["docs/b.md"])
        self.assertIn("**Replaced (1), the target's own until now**\n\n- `docs/b.md`\n\n**Deleted (0)**", body)

    def test_body_without_a_run_names_the_workflow_alone(self) -> None:
        gh = FakeGh(self.origin)
        self.sync(gh, run_url=None)
        self.assertTrue(gh.created["--body"].endswith("\n\nOpened by the blueprint-harness sync workflow.\n"))
        self.assertNotIn("actions/runs", gh.created["--body"])

    def test_touch_set_lists_only_changed_paths(self) -> None:
        gh = FakeGh(self.origin)
        self.sync(gh)
        row = re.search(r"^\| Touch set \| (.*) \|$", gh.created["--body"], re.MULTILINE)
        self.assertIsNotNone(row)
        self.assertEqual(row.group(1), "`.harness/manifest.json`, `docs/b.md`, `docs/c.md`")

    def test_trailer_added_after_create(self) -> None:
        gh = FakeGh(self.origin)
        self.sync(gh)
        tip = self.remote_tip(self.branch())
        # What `gh pr create` saw had no trailer yet; what origin holds now names the pull request, last.
        self.assertFalse(any(line.startswith("PR:") for line in self.trailers(gh.tip_at_create)))
        self.assertNotEqual(tip, gh.tip_at_create)
        self.assertEqual(self.trailers(tip)[-1], "PR: #42")
        tree = git(self.origin, "rev-parse", f"{tip}^{{tree}}")
        self.assertEqual(tree, git(self.origin, "rev-parse", f"{gh.tip_at_create}^{{tree}}"))
        self.assertEqual(git(self.origin, "rev-parse", f"{tip}^").strip(), self.base_sha)
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/main").strip(), self.base_sha)

    def test_commit_carries_what_apply_changed_and_nothing_else(self) -> None:
        self.sync(FakeGh(self.origin))
        tip = self.remote_tip(self.branch())
        changed = git(self.origin, "diff", "--name-status", self.base_sha, tip).splitlines()
        self.assertEqual(changed, ["M\t.harness/manifest.json", "M\tdocs/b.md", "D\tdocs/c.md"])
        author = git(self.origin, "show", "-s", "--format=%an <%ae>|%cn <%ce>", tip).strip()
        bot = "github-actions[bot] <41898+github-actions[bot]@users.noreply.github.com>"
        self.assertEqual(author, f"{bot}|{bot}")
        self.assertIn(self.new, self.message(tip))
        # The checkout is left as it was found: on its branch, clean, the sync branch pushed rather than held.
        self.assert_clean()
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_older_sync_pr_closed(self) -> None:
        # Review Focus 4: the older sync and nothing else; a fork's look-alike branch is not ours to close.
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 9, "headRefName": "chore/harness-sync-0123456", "isCrossRepository": False},
                {"number": 5, "headRefName": "chore/harness-sync-fedcba9", "isCrossRepository": False},
                {"number": 7, "headRefName": "feat(x)/unrelated", "isCrossRepository": False},
                {"number": 8, "headRefName": "chore/harness-sync-1111111", "isCrossRepository": True},
            ])
        outcome = self.sync(gh)
        self.assertEqual(outcome.superseded, [5, 9])
        closes = gh.closes()
        self.assertEqual(sorted(call[2] for call in closes), ["5", "9"])
        for call in closes:
            comment = call[call.index("--comment") + 1]
            self.assertIn("Superseded by #42", comment)
            self.assertIn(self.new, comment)
            self.assertIn("--delete-branch", call)
        # Closed only once the new pull request exists and its trailer is on origin.
        creates = [i for i, call in enumerate(gh.calls) if call[:2] == ["pr", "create"]]
        self.assertLess(creates[0], gh.calls.index(closes[0]))
        for tip in gh.tip_at_close:
            self.assertEqual(self.trailers(tip)[-1], "PR: #42")

    def test_rerun_finds_its_own_pr_and_opens_no_second(self) -> None:
        gh = FakeGh(self.origin)
        self.sync(gh)
        tip = self.remote_tip(self.branch())
        gh.open_prs.append({"number": 3, "headRefName": "chore/harness-sync-0000000", "isCrossRepository": False})
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 42, [3]))
        self.assertEqual(sum(call[:2] == ["pr", "create"] for call in gh.calls), 1)
        self.assertEqual(self.remote_tip(self.branch()), tip)
        self.assert_clean()

    def test_rerun_after_main_moved_the_rendered_files_replaces_its_own_pr(self) -> None:
        gh = FakeGh(self.origin)
        self.sync(gh)
        # The target's config now leaves a file out, so the same payload renders another tree.
        self.put(self.target, ".harness/config.json", json.dumps({**CONFIG, "exclude": ["docs/b.md"]}))
        git(self.target, "add", "-A")
        git(self.target, *SEED, "commit", "-q", "-m", "chore: leave b out")
        gh.number = 43
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 43, [42]))
        self.assertIn("a new one replaces it", gh.closes()[0][gh.closes()[0].index("--comment") + 1])
        tip = self.remote_tip(self.branch())
        self.assertNotIn("docs/b.md", json.loads(git(self.origin, "show", f"{tip}:.harness/manifest.json"))["files"])
        self.assertEqual(self.trailers(tip)[-1], "PR: #43")
        self.assert_clean()

    def test_rerun_after_main_made_an_unchanged_file_local_replaces_its_own_pr(self) -> None:
        # No file differs from the open sync's: only the manifest's list does, which the drift gate reads.
        gh = FakeGh(self.origin)
        self.sync(gh)
        config = self.target / ".harness/config.json"
        cfg = json.loads(config.read_text(encoding="utf-8"))
        config.write_text(json.dumps({**cfg, "local": [*cfg.get("local", []), "docs/a.md"]}), encoding="utf-8")
        git(self.target, "add", "-A")
        git(self.target, *SEED, "commit", "-q", "-m", "chore: keep a local")
        gh.number = 43
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 43, [42]))
        pushed = json.loads(git(self.origin, "show", f"{self.branch()}:.harness/manifest.json"))
        self.assertNotIn("docs/a.md", pushed["files"])

    def test_an_ignored_file_apply_wrote_is_taken_back_and_one_that_was_there_stays(self) -> None:
        self.put(self.target, ".gitignore", "*.log\nd.md\n")
        git(self.target, "add", "-A")
        git(self.target, *SEED, "commit", "-q", "-m", "chore: ignore")
        self.put(self.target, "kept.log", "a run's\n")
        self.put(self.payload, "docs/d.md", "d\n")
        with self.assertRaises(SyncError):
            self.sync(FakeGh(self.origin, fail_on_list=True))
        self.assertFalse((self.target / "docs/d.md").exists())
        self.assertTrue((self.target / "kept.log").is_file())
        self.assertEqual(self.sync(FakeGh(self.origin)).pr, 42)
        self.assertIn("docs/d.md", git(self.origin, "ls-tree", "-r", "--name-only", self.branch()))

    def test_rerun_after_a_failure_past_create_adds_the_missing_trailer(self) -> None:
        with self.assertRaises(SyncError):
            self.sync(FakeGh(self.origin, fail_after_create=True))
        bare = self.remote_tip(self.branch())
        self.assertFalse(any(line.startswith("PR:") for line in self.trailers(bare)))
        # A rerun in CI starts from a fresh checkout of main.
        git(self.target, "checkout", "-q", "main")
        gh = FakeGh(self.origin, open_prs=[{"number": 42, "headRefName": self.branch(), "isCrossRepository": False},])
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr), ("opened", 42))
        self.assertEqual(self.trailers(self.remote_tip(self.branch()))[-1], "PR: #42")

    def test_a_stamped_rename_a_partial_clone_cannot_compare_is_left_as_it_is(self) -> None:
        git(self.target, "config", "diff.renames", "true")
        git(self.target, "checkout", "-q", "-b", "chore/renamed")
        lines = "".join(f"line {number}\n" for number in range(40))
        self.put(self.target, "old.md", lines)
        git(self.target, "add", "-A")
        git(self.target, *SEED, "commit", "-q", "-m", "docs: add")
        blob = git(self.target, "rev-parse", "HEAD:old.md").strip()
        (self.target / "old.md").unlink()
        self.put(self.target, "new.md", lines + "more\n")
        git(self.target, "add", "-A")
        git(self.target, *SEED, "commit", "-q", "-m", "docs: rename\n\nPR: #42")
        git(self.target, "push", "-q", "origin", "chore/renamed")
        loose = self.target / ".git" / "objects" / blob[:2] / blob[2:]
        loose.chmod(0o600)
        loose.unlink()
        self.assertEqual(self.remote_tip("chore/renamed"), _ensure_trailer(self.target, "chore/renamed", 42))

    def assert_pushed_again(self, gh: FakeGh) -> None:
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr), ("opened", 42))
        first, second = gh.tips
        self.assertEqual(self.remote_tip(self.branch()), second)
        self.assertEqual(self.message(second), self.message(first))
        self.assertEqual(
            git(self.origin, "rev-parse", f"{second}^{{tree}}", f"{second}^"),
            git(self.origin, "rev-parse", f"{first}^{{tree}}", f"{first}^"))
        self.assert_clean()
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_a_pull_request_left_at_its_first_commit_is_pushed_again(self) -> None:
        # GitHub once kept the pull request at the commit it was opened on, though the branch had moved.
        self.assert_pushed_again(FakeGh(self.origin, lost_heads=1))

    def test_a_stamped_head_with_no_runs_is_pushed_again(self) -> None:
        self.assert_pushed_again(FakeGh(self.origin, lost_runs=1))

    def test_a_head_that_never_gets_runs_fails_and_names_the_pull_request(self) -> None:
        for lapse, said in (({"lost_runs": 99}, "no pull_request run"), ({"lost_heads": 99}, "0" * 40)):
            with self.subTest(lapse):
                gh = FakeGh(
                    self.origin,
                    open_prs=[
                        {"number": 5, "headRefName": "chore/harness-sync-fedcba9", "isCrossRepository": False}],
                    **lapse)
                with self.assertRaises(SyncError) as caught:
                    self.sync(gh)
                self.assertIn("#42", str(caught.exception))
                self.assertIn(said, str(caught.exception))
                # The new sync is open and stamped all the same, so the older one is still superseded.
                self.assertEqual([call[2] for call in gh.closes()], ["5"])
                self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_runs_the_token_cannot_read_fail_and_name_the_permission(self) -> None:
        gh = FakeGh(self.origin, runs_refused=True)
        with self.assertRaisesRegex(SyncError, "#42.*Actions read.*HTTP 403"):
            self.sync(gh)
        self.assertEqual(len(gh.tips), 1)

    def test_rerun_mends_a_sync_whose_stamped_head_has_no_runs(self) -> None:
        gh = FakeGh(self.origin)
        self.sync(gh)
        gh.lost_runs = 1
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, len(gh.tips)), ("opened", 42, 2))
        self.assertEqual(self.remote_tip(self.branch()), gh.tips[1])
        self.assertEqual(self.trailers(gh.tips[1])[-1], "PR: #42")

    def test_old_run_syncs_the_tip_and_reuses_the_newer_pr(self) -> None:
        # R30: a queued or rerun old run takes harness main's tip at run time, as sync.yml does, so it finds the
        # newer sync already open and reuses it rather than replacing it with its own older commit.
        gh = FakeGh(self.origin)
        self.sync(gh, self.new)
        tip = self.remote_tip(self.branch())
        run_time_tip = git(self.harness, "rev-parse", "HEAD").strip()
        outcome = self.sync(gh, run_time_tip)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 42, []))
        self.assertEqual(sum(call[:2] == ["pr", "create"] for call in gh.calls), 1)
        self.assertEqual(gh.closes(), [])
        self.assertEqual(self.remote_tip(self.branch()), tip)

    def test_older_commit_never_closes_a_newer_sync(self) -> None:
        # R30, belt and braces: handed the older commit outright, the run refuses rather than superseding the newer.
        gh = FakeGh(self.origin)
        self.sync(gh, self.new)
        calls = len(gh.calls)
        with self.assertRaisesRegex(SyncError, "#42 already syncs"):
            self.sync(gh, self.old)
        self.assertEqual([call[:2] for call in gh.calls[calls:]], [["pr", "list"]])
        self.assertEqual(self.remote_branches(), ["chore/harness-sync-" + self.new[:7], "main"])
        self.assert_clean()

    def test_newer_sync_is_read_against_the_remote_main_ref(self) -> None:
        # The local main can lag origin's, and refs/remotes/origin/main is read first (MAIN_REFS). Here it lags, so
        # a newer sync is on main only by the remote ref, and the older run must refuse.
        ahead = self.side_commit("side")
        remote = self.harness.parent / "harness-origin.git"
        git(self.harness.parent, "init", "-q", "--bare", "-b", "main", str(remote))
        git(self.harness, "remote", "add", "origin", str(remote))
        git(self.harness, "push", "-q", "origin", "side:refs/heads/main")
        git(self.harness, "fetch", "-q", "origin")
        self.assertEqual(git(self.harness, "rev-parse", "refs/remotes/origin/main").strip(), ahead)
        self.assertEqual(git(self.harness, "rev-parse", "refs/heads/main").strip(), self.new)
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 16, "headRefName": self.branch(ahead), "isCrossRepository": False},
            ])
        with self.assertRaisesRegex(SyncError, "#16 already syncs"):
            self.sync(gh)
        self.assert_clean()

    def test_look_alike_heads_are_neither_closed_nor_compared(self) -> None:
        # A person's branch under the prefix is not a sync: never closed, its suffix never read as a revision, even
        # where that suffix names a harness branch ahead of the tip and would otherwise wedge every run.
        self.side_commit("feature")
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 10, "headRefName": "chore/harness-sync-notes", "isCrossRepository": False},
                {"number": 11, "headRefName": "chore/harness-sync-feature", "isCrossRepository": False},
                {"number": 12, "headRefName": "chore/harness-sync-origin/feature", "isCrossRepository": False},
                {"number": 13, "headRefName": "chore/harness-sync-abc1234x", "isCrossRepository": False},
            ])
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 42, []))
        self.assertEqual(gh.closes(), [])

    def test_branch_name_suffix_does_not_wedge(self) -> None:
        # Seven hex characters that name a harness branch ahead of the tip, off main: stale, not newer.
        self.side_commit("abcdef0")
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 14, "headRefName": "chore/harness-sync-abcdef0", "isCrossRepository": False},
            ])
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 42, [14]))

    def test_off_main_short_sha_ahead_of_the_tip_is_stale(self) -> None:
        ahead = self.side_commit("side")
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 15, "headRefName": self.branch(ahead), "isCrossRepository": False},
            ])
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 42, [15]))

    def test_failed_pr_list_hands_the_checkout_back_clean(self) -> None:
        with self.assertRaisesRegex(SyncError, "simulated"):
            self.sync(FakeGh(self.origin, fail_on_list=True))
        self.assert_clean()
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")
        self.assertEqual(self.remote_branches(), ["main"])

    def test_a_full_page_of_open_prs_is_refused_since_it_may_be_cut(self) -> None:
        # A list cut at its limit drops the oldest open pull requests, a stale sync among them.
        full = [{"number": n, "headRefName": f"docs/other-{n}", "isCrossRepository": False} for n in range(1, 201)]
        gh = FakeGh(self.origin, open_prs=full)
        with self.assertRaisesRegex(SyncError, "200 open pull requests, its --limit 200, so it may be cut"):
            self.sync(gh)
        self.assertFalse(any(call[:2] in (["pr", "create"], ["pr", "close"]) for call in gh.calls))
        self.assert_clean()
        # One short of the limit is a whole list.
        outcome = self.sync(FakeGh(self.origin, open_prs=full[:199]))
        self.assertEqual((outcome.state, outcome.pr), ("opened", 42))

    def test_push_replaces_a_leftover_branch_with_no_pr(self) -> None:
        # A run that pushed and died before `gh pr create` leaves the branch behind and no pull request.
        git(self.target, "push", "-q", "origin", f"main:refs/heads/{self.branch()}")
        outcome = self.sync(FakeGh(self.origin))
        self.assertEqual(outcome.pr, 42)
        self.assertEqual(self.trailers(self.remote_tip(self.branch()))[-1], "PR: #42")


class HeldSyncTests(SyncTestCase):
    """A scheduled run whose rendered tree an open sync already carries opens nothing and keeps that sync."""

    def setUp(self) -> None:
        super().setUp()
        self.seed()
        self.change_payload()
        self.gh = FakeGh(self.origin)
        self.sync(self.gh, self.old)
        self.held_tip = self.remote_tip(self.branch(self.old))
        self.tip = self.harness_commit("harness: docs only, no payload change")

    def test_open_sync_carrying_the_same_tree_holds(self) -> None:
        calls = len(self.gh.calls)
        outcome = self.sync(self.gh, self.tip)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("held", 42, []))
        self.assertIn("#42 already carries this payload", outcome.reason)
        self.assertEqual(
            [call[:2] for call in self.gh.calls[calls:]],
            [["pr", "list"], ["pr", "view"], ["pr", "view"], ["run", "list"]])
        self.assertEqual(self.remote_branches(), [self.branch(self.old), "main"])
        self.assertEqual(self.remote_tip(self.branch(self.old)), self.held_tip)
        self.assert_clean()
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_a_setup_document_the_open_sync_lacks_opens_a_new_one(self) -> None:
        def with_document(payload, target, commit):
            result = apply(payload, target, commit)
            self.put(target, "docs/setup/index.md", "generated\n")
            return dataclasses.replace(result, written=[*result.written, "docs/setup/index.md"])

        self.gh.number = 43
        with mock.patch("harness_sync.pr.apply", with_document):
            outcome = self.sync(self.gh, self.tip)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 43, [42]))

    def test_held_sync_gets_the_trailer_a_failed_run_left_off(self) -> None:
        # The held sync keeps its name, so only a held run can finish what a run that died past create left.
        git(self.origin, "update-ref", "-d", f"refs/heads/{self.branch(self.old)}")
        with self.assertRaises(SyncError):
            self.sync(FakeGh(self.origin, fail_after_create=True), self.old)
        bare = self.remote_tip(self.branch(self.old))
        self.assertFalse(any(line.startswith("PR:") for line in self.trailers(bare)))
        git(self.target, "checkout", "-q", "main")
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 42, "headRefName": self.branch(self.old), "isCrossRepository": False},
            ])
        outcome = self.sync(gh, self.tip)
        self.assertEqual((outcome.state, outcome.pr), ("held", 42))
        self.assertEqual(self.trailers(self.remote_tip(self.branch(self.old)))[-1], "PR: #42")
        self.assert_clean()
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_held_sync_left_at_its_first_commit_is_pushed_again(self) -> None:
        # The same lapse, held: the run after the one that opened it held it, green, with its head still the first commit.
        self.gh.lost_heads = 1
        outcome = self.sync(self.gh, self.tip)
        self.assertEqual((outcome.state, outcome.pr), ("held", 42))
        self.assertNotEqual(self.remote_tip(self.branch(self.old)), self.held_tip)
        self.assertEqual(self.trailers(self.remote_tip(self.branch(self.old)))[-1], "PR: #42")
        self.assert_clean()
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_payload_change_after_the_open_sync_still_opens_one(self) -> None:
        # The bound the schedule keeps: a payload commit newer than the open sync is synced by the next run, not held.
        self.put(self.payload, "docs/a.md", "a, revised after the open sync\n")
        self.gh.number = 43
        outcome = self.sync(self.gh, self.tip)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 43, [42]))
        self.assertIn("Superseded by #43", self.gh.closes()[0][self.gh.closes()[0].index("--comment") + 1])
        self.assert_clean()

    def test_held_sync_supersedes_the_older_ones(self) -> None:
        self.gh.open_prs.insert(
            0,
            {"number": 3, "headRefName": "chore/harness-sync-0000000", "isCrossRepository": False})
        outcome = self.sync(self.gh, self.tip)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("held", 42, [3]))
        comment = self.gh.closes()[0][self.gh.closes()[0].index("--comment") + 1]
        self.assertIn(f"Superseded by #42, the sync to blueprint-harness {self.old}", comment)

    def test_open_sync_whose_branch_is_gone_does_not_hold(self) -> None:
        git(self.origin, "update-ref", "-d", f"refs/heads/{self.branch(self.old)}")
        self.gh.number = 43
        outcome = self.sync(self.gh, self.tip)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 43, [42]))

    def test_open_sync_off_main_does_not_hold(self) -> None:
        # Only a released commit holds: the drift gate refuses a manifest naming a commit off harness main. The open
        # sync's commit is behind the synced one, so the main clause alone keeps it from holding.
        git(self.harness, "checkout", "-q", "-b", "side")
        side = self.harness_commit("harness: side, off main")
        synced = self.harness_commit("harness: side, its child")
        git(self.harness, "checkout", "-q", "main")
        git(self.target, "push", "-q", "origin", f"{self.held_tip}:refs/heads/{self.branch(side)}")
        self.gh.open_prs = [{"number": 7, "headRefName": self.branch(side), "isCrossRepository": False}]
        self.gh.number = 43
        outcome = self.sync(self.gh, synced)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 43, [7]))


def landing(age: timedelta = timedelta(minutes=5), oid: str = HEAD, by: str = "OWNER") -> dict:
    """What `gh pr view` answers for a pull request at HEAD that a night marked `age` ago."""
    made = (datetime.now(timezone.utc) - age).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "headRefOid": HEAD,
        "comments": [
            {"body": "Looks fine.", "authorAssociation": "OWNER", "createdAt": made},
            {"body": f"<!-- harness-landing {oid} -->\nA night.", "authorAssociation": by, "createdAt": made}]}


class LandingTests(SyncTestCase):
    """A sync a night is landing stays open, with no newer one beside it."""

    def setUp(self) -> None:
        super().setUp()
        self.seed()

    def older(self, answer, number: int = 5) -> dict:
        return {"number": number, "headRefName": self.branch(self.old), "isCrossRepository": False, "landing": answer}

    def assert_left_alone(self, gh: FakeGh, said: str) -> None:
        before = self.remote_branches()
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("held", 5, []))
        self.assertIn(said, outcome.reason)
        self.assertEqual({tuple(call[:2]) for call in gh.calls}, {("pr", "list"), ("pr", "view")})
        self.assertEqual(self.remote_branches(), before)
        self.assert_clean()
        self.assertEqual(git(self.target, "branch", "--show-current").strip(), "main")

    def test_a_marked_sync_stays_open_and_nothing_opens_beside_it(self) -> None:
        self.change_payload()
        self.assert_left_alone(FakeGh(self.origin, open_prs=[self.older(landing())]), "a night is landing #5")

    def test_a_marked_sync_is_not_closed_as_stale_where_the_target_is_current(self) -> None:
        self.assert_left_alone(FakeGh(self.origin, open_prs=[self.older(landing())]), "a night is landing #5")

    def test_a_rerun_does_not_push_to_its_own_marked_sync(self) -> None:
        self.change_payload()
        mine = {**self.older(landing()), "headRefName": self.branch()}
        self.assert_left_alone(FakeGh(self.origin, open_prs=[mine]), "a night is landing #5")

    def test_one_marked_sync_holds_the_unmarked_ones_beside_it(self) -> None:
        self.change_payload()
        other = {"number": 3, "headRefName": "chore/harness-sync-0000000", "isCrossRepository": False}
        self.assert_left_alone(FakeGh(self.origin, open_prs=[other, self.older(landing())]), "landing #5")

    def test_a_mark_that_cannot_be_read_supersedes_nothing_and_says_so(self) -> None:
        self.change_payload()
        for answer in (
            SyncError("gh pr view failed: HTTP 502"),
            "not json",
            {"headRefOid": HEAD},
            {"headRefOid": HEAD, "comments": None}
        ):
            with self.subTest(answer=answer):
                self.assert_left_alone(
                    FakeGh(self.origin, open_prs=[self.older(answer)]),
                    "whether a night is landing #5 cannot be read")

    def test_a_mark_that_counts_for_nothing_is_superseded(self) -> None:
        self.change_payload()
        for name, answer in {
                "taken away": {"headRefOid": HEAD, "comments": []},
                "two hours old": landing(timedelta(hours=2, minutes=1)),
                "of a head since moved": landing(oid="b" * 40),
                "a stranger's": landing(by="NONE")}.items():
            with self.subTest(name):
                gh = FakeGh(self.origin, open_prs=[self.older(answer)])
                outcome = self.sync(gh)
                self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 42, [5]))

    def test_a_mark_set_while_the_newer_sync_opens_still_keeps_its_pull_request(self) -> None:
        self.change_payload()
        older = self.older({"headRefOid": HEAD, "comments": []})
        gh = FakeGh(self.origin, open_prs=[older])
        run = gh.run

        def marked_at_create(args: list[str]) -> str:
            if args[:2] == ["pr", "create"]:
                older["landing"] = landing()
            return run(args)

        with mock.patch.object(gh, "run", marked_at_create):
            outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("opened", 42, []))
        self.assertEqual(gh.closes(), [])

    def test_of_two_targets_only_the_marked_one_is_left(self) -> None:
        self.change_payload()
        marked = FakeGh(self.origin, open_prs=[self.older(landing())])
        other, other_origin = self.target.with_name("target2"), self.origin.with_name("origin2.git")
        shutil.copytree(self.origin, other_origin)
        git(self.target.parent, "clone", "-q", str(other_origin), str(other))
        unmarked = FakeGh(other_origin, open_prs=[self.older({"headRefOid": HEAD, "comments": []})])
        self.assertEqual(self.sync(marked).state, "held")
        outcome = open_sync_pr(other, self.new, unmarked, payload=self.payload, run_url=RUN_URL)
        self.assertEqual((outcome.state, outcome.superseded), ("opened", [5]))


class PutOffTests(SyncTestCase):
    """A target on hold gets no sync, and one opened within the hour is replaced only for a start that named it."""

    def setUp(self) -> None:
        super().setUp()
        self.seed()
        self.change_payload()

    def hold(self, seconds: int) -> None:
        git(self.origin, "update-ref", f"{HOLD}{int(time.time()) + seconds}", "refs/heads/main")

    def older(self, minutes: int) -> dict:
        opened = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        return {
            "number": 5,
            "headRefName": self.branch(self.old),
            "isCrossRepository": False,
            "createdAt": opened.isoformat()}

    def asked(self, gh: FakeGh):
        return open_sync_pr(self.target, self.new, gh, payload=self.payload, asked=True)

    def test_a_held_target_gets_nothing_until_the_mark_is_gone_and_then_one_sync(self) -> None:
        self.hold(3600)
        gh = FakeGh(self.origin, open_prs=[self.older(300)])
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr), ("held", None))
        self.assertEqual(gh.calls, [])
        self.assertEqual(self.remote_branches(), ["main"])
        # What came meanwhile is in the one sync that follows.
        self.put(self.payload, "docs/a.md", "a, revised\n")
        self.new = self.harness_commit("harness: newer")
        git(self.origin, "update-ref", "-d", git(self.origin, "for-each-ref", "--format=%(refname)", HOLD).strip())
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.superseded), ("opened", [5]))
        self.assertIn("- `docs/a.md`\n- `docs/b.md`", gh.created["--body"])

    def test_a_start_that_names_a_held_target_opens_its_sync(self) -> None:
        self.hold(3600)
        self.assertEqual(self.asked(FakeGh(self.origin)).state, "opened")

    def test_a_mark_past_its_end_or_out_of_shape_holds_nothing(self) -> None:
        self.hold(-1)
        git(self.origin, "update-ref", f"{HOLD}soon", "refs/heads/main")
        self.assertEqual(self.sync(FakeGh(self.origin)).state, "opened")

    def test_a_sync_opened_within_the_hour_is_replaced_once_the_hour_is_over(self) -> None:
        gh = FakeGh(self.origin, open_prs=[self.older(10)])
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.pr, outcome.superseded), ("held", 5, []))
        self.assertIn("#5 was opened within the hour", outcome.reason)
        self.assertEqual((gh.created, gh.closes()), ({}, []))
        self.assert_clean()
        self.new = self.harness_commit("harness: newest")
        gh.open_prs = [self.older(61)]
        outcome = self.sync(gh)
        self.assertEqual((outcome.state, outcome.superseded), ("opened", [5]))
        self.assertEqual(gh.created["--head"], self.branch())

    def test_a_start_that_names_the_target_does_not_wait_for_the_hour(self) -> None:
        outcome = self.asked(FakeGh(self.origin, open_prs=[self.older(10)]))
        self.assertEqual((outcome.state, outcome.superseded), ("opened", [5]))


class GateAcceptanceTests(SyncTestCase):
    """The sync's title, body and commit pass the target's own gates, as the payload ships them (spec 5.3)."""

    def setUp(self) -> None:
        super().setUp()
        self.seed()
        self.base_sha = git(self.target, "rev-parse", "HEAD").strip()
        self.change_payload()
        self.gh = FakeGh(self.origin)
        self.sync(self.gh)
        self.tip = self.remote_tip(self.branch())

    def test_body_passes_the_closure_gate(self) -> None:
        gate = _load("closure_gate_under_test", "closure-gate/closure_gate.py")
        headline, _, rest = self.message(self.tip).partition("\n")
        payload = {
            "number": 42,
            "url": "https://github.com/o/r/pull/42",
            "body": self.gh.created["--body"],
            "commits": [{"oid": self.tip, "messageHeadline": headline, "messageBody": rest.strip("\n")}],
            "closingIssuesReferences": [],
            "headRefOid": self.tip,
        }
        self.assertEqual(gate.check(payload), [])

    def test_commit_passes_the_commit_gate(self) -> None:
        gate = _load("commit_gate_under_test", "commit-gate/commit_gate.py")
        git(self.target, "fetch", "-q", "origin", self.branch())
        # The gate's own reader runs git in the working directory, as its workflow runs it.
        with contextlib.chdir(self.target):
            commits = gate.collect(self.base_sha, self.tip)
        self.assertEqual(len(commits), 1)
        self.assertEqual(gate.check(42, commits), [])


class CliTests(SyncTestCase):
    def run_main(self, *args: str, gh: FakeGh | None = None) -> tuple[int, str, str]:
        # The real GhCli would reach GitHub; the CLI is tested for what it passes and prints.
        self.gh = gh or FakeGh(self.origin)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("harness_sync.__main__.GhCli", return_value=self.gh) as self.cli:
            with redirect_stdout(out), redirect_stderr(err):
                code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def argv(self, commit: str | None = None) -> list[str]:
        return ["open-pr", "--payload", str(self.payload), "--target", str(self.target), "--commit", commit or self.new]

    def test_not_onboarded_prints_one_line_and_exits_0(self) -> None:
        (self.target / ".harness/config.json").unlink()
        self.seed(synced=False)
        code, out, _ = self.run_main(*self.argv())
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("not onboarded", out)
        self.assertIn(".harness/config.json", out)

    def test_current_prints_one_line_and_exits_0(self) -> None:
        self.seed()
        code, out, _ = self.run_main(*self.argv())
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("current", out)
        self.assertIn(self.old[:7], out)
        self.assert_clean()

    def test_a_sync_left_to_its_landing_is_said_and_exits_0(self) -> None:
        self.seed()
        self.change_payload()
        gh = FakeGh(
            self.origin,
            open_prs=[{
                "number": 5,
                "headRefName": self.branch(self.old),
                "isCrossRepository": False,
                "landing": landing()}])
        code, out, _ = self.run_main(*self.argv(), gh=gh)
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("a night is landing #5", out)

    def test_opened_prints_one_line(self) -> None:
        self.seed()
        self.change_payload()
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 5, "headRefName": "chore/harness-sync-fedcba9", "isCrossRepository": False},
            ])
        code, out, _ = self.run_main(*self.argv(), "--repo", "o/r", "--run-url", RUN_URL, gh=gh)
        self.assertEqual(code, 0)
        self.cli.assert_called_once_with(self.target, "o/r")
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("#42", out)
        self.assertIn("#5", out)
        self.assertIn(f"in run {RUN_URL}.", gh.created["--body"])

    def test_current_reports_the_stale_syncs_it_closed(self) -> None:
        self.seed()
        gh = FakeGh(
            self.origin,
            open_prs=[
                {"number": 5, "headRefName": "chore/harness-sync-fedcba9", "isCrossRepository": False},
            ])
        code, out, _ = self.run_main(*self.argv(), gh=gh)
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("closed stale #5", out)

    def test_held_prints_one_line_and_exits_0(self) -> None:
        self.seed()
        self.change_payload()
        code, _, _ = self.run_main(*self.argv(self.old))
        self.assertEqual(code, 0)
        tip = self.harness_commit("harness: no payload change")
        code, out, _ = self.run_main(*self.argv(tip), gh=self.gh)
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertIn("#42 already carries this payload", out)

    def test_downgrade_exits_non_zero(self) -> None:
        self.seed(at=self.new)
        self.change_payload()
        code, _, err = self.run_main(*self.argv(self.old), "--harness", str(self.harness))
        self.assertNotEqual(code, 0)
        self.assertIn("only moves forward", err)
        self.assertEqual(self.gh.calls, [])

    def test_apply_error_exits_non_zero(self) -> None:
        self.seed()
        self.put(self.payload, ".claude/settings.json", "{}")
        code, _, err = self.run_main(*self.argv())
        self.assertNotEqual(code, 0)
        self.assertIn(".claude/settings.json", err)

    def test_config_error_exits_non_zero(self) -> None:
        self.put(self.target, ".harness/config.json", "{")
        self.seed(synced=False)
        code, _, err = self.run_main(*self.argv())
        self.assertNotEqual(code, 0)
        self.assertIn("config.json", err)


if __name__ == "__main__":
    unittest.main()
