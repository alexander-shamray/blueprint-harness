"""sync_pr.py: list, verify, review-diff, local-suites and required-checks, over a real checkout with a bare origin and
a fake gh."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import dispatch_board
import sync_pr
from review_helpers import copy_template, fixture_template


def link_directory(target, linkpath):
    """A directory link: a symlink, or a junction where Windows refuses this process one."""
    try:
        os.symlink(target, linkpath, target_is_directory=True)
    except (OSError, NotImplementedError):
        from _winapi import CreateJunction
        CreateJunction(str(target), str(linkpath))

NEW_H = "1234567890abcdef1234567890abcdef12345678"
OLD_H = "a" * 40
HEAD_NAME = f"chore/harness-sync-{NEW_H[:7]}"
RUN_URL = "https://github.com/alexander-shamray/blueprint-harness/actions/runs/123"
BODY = f"A sync.\n\n{sync_pr.FOOTER}, in run {RUN_URL}.\n"
SEED = ("-c", "user.name=Seed", "-c", "user.email=seed@example.invalid", "-c", "commit.gpgsign=false")
# A deny only the target's config adds, so a render that leaves the config out differs from the expected one.
CONFIG = {
    "repo": "o/r",
    "task_list": ".todo/r.md",
    "local": ["docs/local.md"],
    "settings": {"deny": ["Bash(target-only:*)"]}}
SETTINGS_OLD = '{"old": true}\n'
# The renderer a target holds, so the proof runs the code a real sync carries, never a stand-in.
RENDER_TEXT = (Path(__file__).resolve().parents[2] / ".harness" / "render.py").read_text(encoding="utf-8")
BASE_TEXT = json.dumps({"permissions": {"allow": ["Bash(ls:*)"], "deny": ["Bash(rm:*)"]}, "hooks": {}}) + "\n"
HEAD_PATHS = ["docs/a.md", "docs/b.md", ".claude/settings.json", ".harness/render.py", ".harness/settings.base.json"]


def rendered(base_text=BASE_TEXT, config=CONFIG):
    module = types.ModuleType("_expected_render")
    exec(compile(RENDER_TEXT, "render.py", "exec"), module.__dict__)
    cfg = types.SimpleNamespace(settings=config.get("settings", {}))
    return module.dump_settings(module.render_settings(json.loads(base_text), cfg))


SETTINGS_NEW = rendered()
MAIN_FILES = {
    "README.md": "target\n",
    "docs/local.md": "first\nsee docs/c.md for the old rule\n",
    "docs/a.md": "A old\n",
    "docs/c.md": "C\n",
    ".claude/settings.json": SETTINGS_OLD,
}
PAYLOAD = {
    "docs/a.md": "A new\n",
    "docs/b.md": "BODY-OF-B\n",
    ".harness/render.py": RENDER_TEXT,
    ".harness/settings.base.json": BASE_TEXT,
}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def manifest(commit, paths):
    return json.dumps({"harness_commit": commit, "files": {p: sha(p) for p in sorted(paths)}}, indent=2) + "\n"


def git(cwd, *args, data=None):
    done = subprocess.run(["git", *args], cwd=cwd, input=data, capture_output=True, check=False)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace')}")
    return done.stdout.decode("utf-8")


class FakeGh:
    """The gh calls sync_pr makes; git calls fall through to the real thing in the checkout."""

    def __init__(self, root):
        self.root = root
        self.prs = []
        self.compare = {"status": "behind", "commits": []}  # main...<commit>
        self.compare_old = {
            "status": "ahead",  # <the base's commit>...<commit>
            "commits": [{"sha": "b" * 40, "commit": {"message": "feat: the new rule\n\nbody"}}]}
        self.tree = []
        self.compare_by = {}  # a substring of the compare path -> its answer, before the defaults
        self.truncated = False
        self.fail = None  # a substring of the gh argv that fails
        self.calls = []
        self.rules = []  # what main's rules read answers
        self.runs = []  # each read of a head's workflow runs takes the next, and the last answers again
        self.jobs = {}  # run id -> its jobs
        self.checks = None  # what pr-checks.sh answers: (code, stdout, stderr)

    def __call__(self, argv, cwd=None, timeout=60):
        if argv[:2] == [sync_pr.GIT_BASH, ".claude/scripts/pr-checks.sh"]:
            self.calls.append(list(argv))
            if self.checks is None:
                raise AssertionError(f"unexpected checks read {argv}")
            return self.checks
        if argv[0] != "gh":
            done = subprocess.run(
                argv,
                cwd=self.root,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False)
            return done.returncode, done.stdout, done.stderr
        self.calls.append(list(argv))
        if self.fail and self.fail in " ".join(argv):
            return 1, "", "simulated gh failure"
        if argv[1:3] == ["pr", "list"]:
            return 0, json.dumps(self.prs), ""
        if argv[1] == "api" and "/compare/" in argv[2]:
            special = next((r for k, r in self.compare_by.items() if k in argv[2]), None)
            return 0, json.dumps(special or (self.compare if "/compare/main..." in argv[2] else self.compare_old)), ""
        if argv[1] == "api" and "/git/trees/" in argv[2]:
            return 0, json.dumps({"truncated": self.truncated, "tree": self.tree}), ""
        if argv[1] == "api" and argv[2].startswith("repos/{owner}/{repo}/rules/branches/main"):
            return 0, json.dumps(self.rules), ""
        if argv[1] == "api" and "/actions/runs?" in argv[2]:
            rows = self.runs[0] if len(self.runs) == 1 else self.runs.pop(0)
            return 0, json.dumps({"total_count": len(rows), "workflow_runs": rows}), ""
        if argv[1] == "api" and "/actions/runs/" in argv[2]:
            rows = self.jobs[int(argv[2].split("/actions/runs/")[1].split("/")[0])]
            return 0, json.dumps({"total_count": len(rows), "jobs": rows}), ""
        raise AssertionError(f"unexpected gh call {argv}")


def seed(base, config):
    """A bare origin and a checkout of it holding `MAIN_FILES` and `config`, pushed; the origin spelt with forward
    slashes, which `copy_template` re-points."""
    root, origin = base / "target", base / "origin.git"
    git(base, "init", "-q", "--bare", "-b", "main", origin.as_posix())
    git(base, "init", "-q", "-b", "main", str(root))
    git(root, "config", "core.autocrlf", "false")
    git(root, "remote", "add", "origin", origin.as_posix())
    for rel, text in {
        **MAIN_FILES,
        ".harness/config.json": json.dumps(config),
        ".harness/manifest.json": manifest(OLD_H, ["docs/a.md", "docs/c.md", ".claude/settings.json"])
    }.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    git(root, "add", "-A")
    git(root, *SEED, "commit", "-q", "-m", "seed")
    git(root, "push", "-q", "origin", "main")


class SyncCase(unittest.TestCase):
    config = CONFIG  # the base's .harness/config.json; a subclass sets its own globs

    def setUp(self):
        # The seeded checkout and its origin, built once a module for each config and copied a test.
        config = self.config
        base = Path(copy_template(self, fixture_template(lambda top: seed(top, config), key=json.dumps(config))))
        self.root = base / "target"
        self.main = git(self.root, "rev-parse", "HEAD").strip()
        self.head_files = {
            **PAYLOAD,
            ".claude/settings.json": SETTINGS_NEW,
            ".harness/manifest.json": manifest(NEW_H, HEAD_PATHS),
        }
        self.deleted = ["docs/c.md"]
        self.gh = FakeGh(self.root)
        for patch in (
            mock.patch.object(sync_pr, "run", self.gh),
            mock.patch.object(sync_pr, "ROOT", self.root),
            mock.patch.object(sync_pr, "RETRY_WAITS", (0, 0))
        ):  # a refused read waits for nothing here
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, files):
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))

    def blob(self, text):
        return git(self.root, "hash-object", "--stdin", data=text.encode("utf-8")).strip()

    def publish_head(self):
        """The head branch on origin, made from main with head_files written and `deleted` removed."""
        git(self.root, "checkout", "-q", "-b", "work", self.main)
        self.write(self.head_files)
        for rel in self.deleted:
            (self.root / rel).unlink(missing_ok=True)
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "sync")
        git(self.root, "push", "-q", "--force", "origin", f"work:{HEAD_NAME}")
        oid = git(self.root, "rev-parse", "HEAD").strip()
        git(self.root, "checkout", "-q", "main")
        git(self.root, "branch", "-q", "-D", "work")
        return oid

    def start(self, payload=None, row=None, tree_mode="100644"):
        """Publish the head and fill the fake: the payload tree at NEW_H and one open pull request."""
        oid = self.publish_head()
        payload = PAYLOAD if payload is None else payload
        self.gh.tree = [{"path": f"payload/{p}", "mode": tree_mode, "type": "blob", "sha": self.blob(t)}
                        for p, t in payload.items()]
        self.gh.prs = [{
            "number": 7,
            "headRefName": HEAD_NAME,
            "headRefOid": oid,
            "baseRefName": "main",
            "isCrossRepository": False,
            "body": BODY,
            **(row or {})}]
        return oid

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = sync_pr.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def refused(self, text, *argv):
        code, out, err = self.cli(*(argv or ("verify", "7")))
        self.assertEqual(1, code, out + err)
        self.assertIn(text, out)
        return out


class HeadBlobsTests(SyncCase):
    def test_the_head_tree_is_read_from_its_root_whatever_the_working_directory(self):
        # `ls-tree` lists paths relative to the working directory, and a copy run from payload/ has one that is not
        # the root; --full-tree is what makes the listing the head's.
        oid = self.start()

        def from_subdirectory(argv, cwd=None, timeout=60):
            done = subprocess.run(
                argv,
                cwd=self.root / "docs",
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False)
            return done.returncode, done.stdout, done.stderr

        with mock.patch.object(sync_pr, "run", from_subdirectory):
            found = sync_pr.head_blobs(oid)
        self.assertIn(".claude/settings.json", found)
        self.assertIn("docs/b.md", found)
        self.assertNotIn("b.md", found)


class VerifyTests(SyncCase):
    def test_an_authentic_sync_verifies(self):
        self.start()
        code, out, err = self.cli("verify", "7")
        self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), (code, out, err))
        compare = [c[2] for c in self.gh.calls if "/compare/" in c[2]]
        self.assertEqual(
            [
                f"repos/{sync_pr.HARNESS_REPO}/compare/main...{NEW_H}",
                f"repos/{sync_pr.HARNESS_REPO}/compare/{OLD_H}...{NEW_H}"],
            compare)

    def test_a_branch_name_alone_is_not_a_sync(self):
        self.start(row={"body": "A sync, but no footer.\n"})
        self.refused("#7 is not a sync pull request")
        self.gh.prs[0]["body"] = f"{BODY}\nNote added after the footer.\n"
        self.refused("#7 is not a sync pull request")

    def test_a_cross_repository_head_is_refused(self):
        self.start(row={"isCrossRepository": True})
        self.refused("#7 is not a sync pull request")

    def test_an_unlisted_number_is_refused(self):
        self.start()
        self.refused("#8 is not a sync pull request", "verify", "8")

    def test_a_bad_argument_is_a_refusal_with_nothing_read(self):
        self.start()
        for argv in (("verify", "7; rm"), ("verify", "-1"), ("verify",), ("nonsense",)):
            self.assertEqual(2, self.cli(*argv)[0], argv)
        self.assertEqual([], self.gh.calls)

    def test_a_managed_file_differing_from_the_payload_is_refused(self):
        self.head_files["docs/b.md"] = "FORGED\n"
        self.start()
        out = self.refused("docs/b.md")
        self.assertIn("differs from the payload", out)

    def test_a_managed_file_missing_from_the_payload_is_refused(self):
        self.start(payload={"docs/a.md": PAYLOAD["docs/a.md"]})
        self.refused("docs/b.md")

    def test_a_mode_difference_is_not_a_difference(self):
        # apply writes no mode: the payload's 100755 script lands as 100644 in a target, and the sync must verify.
        self.start(tree_mode="100755")
        self.assertEqual(0, self.cli("verify", "7")[0])

    def test_a_harness_commit_off_main_is_refused(self):
        self.gh.compare = {"status": "ahead", "commits": []}
        self.start()
        self.refused("is not on the harness's main")
        self.gh.compare = {"status": "diverged", "commits": []}
        self.refused("is not on the harness's main")

    def test_a_path_outside_the_manifest_is_refused(self):
        self.head_files["src/evil.py"] = "x = 1\n"
        self.start()
        out = self.refused("src/evil.py")
        self.assertIn("outside the manifest", out)

    def test_a_config_edit_is_refused(self):
        self.head_files[".harness/config.json"] = json.dumps({"repo": "o/r", "task_list": "x", "local": ["**"]})
        self.start()
        self.refused(".harness/config.json is edited")

    def test_settings_json_is_not_compared_with_the_payload(self):
        # The payload holds no settings.json (its template is .harness/settings.base.json), so this manifest path
        # has nothing to match: it is compared with the render, not the payload. Check 4 still counts it as a
        # manifest path: changed but no longer listed, it may only have been deleted.
        self.start()
        self.assertEqual(0, self.cli("verify", "7")[0])
        self.head_files[".harness/manifest.json"] = manifest(NEW_H, [p for p in HEAD_PATHS if "settings.json" not in p])
        self.start()
        self.refused(".claude/settings.json left the manifest but was changed, not deleted")

    def test_a_changed_path_with_a_newline_prints_on_one_line(self):
        # Windows cannot hold such a name, but git can: the head's author chooses the text of a changed path.
        self.start()
        forged = "src/x\nverified 7 " + NEW_H
        with mock.patch.object(sync_pr, "changed_paths", return_value={forged: "M"}):
            out = self.refused("is changed but is outside the manifest")
        self.assertEqual(1, len(out.splitlines()), out)
        self.assertNotIn("\nverified", out)
        self.assertEqual("src/plain.py", sync_pr._name("src/plain.py"))
        self.assertEqual(1, len(sync_pr._name("a\r\n" * 200).splitlines()))
        self.assertLessEqual(len(sync_pr._name("b" * 5000)), 200)

    def test_a_path_dropped_from_the_manifest_may_only_be_deleted(self):
        self.deleted = []
        self.head_files["docs/c.md"] = "edited instead of deleted\n"
        self.start()
        out = self.refused("docs/c.md left the manifest but was changed, not deleted")
        self.assertEqual(1, out.count("docs/c.md"), out)  # the head-tree read below does not name it again

    def test_a_path_dropped_from_the_manifest_and_kept_unchanged_is_refused(self):
        # An incomplete sync: the payload and the manifest both drop the file, and the head keeps it as it was, so
        # the diff never names it; apply deletes it, and the drift gate refuses one only under a managed directory.
        self.deleted = []
        self.start()
        out = self.refused("docs/c.md left the manifest but is still on the head")
        self.assertEqual(1, out.count("docs/c.md"), out)

    def test_a_sync_older_than_the_base_is_refused(self):
        self.start()
        for status in ("behind", "diverged"):
            self.gh.compare_old = {"status": status, "commits": []}
            out = self.refused("is older than the base's")
            self.assertIn(OLD_H, out)
        self.gh.compare_old = {"status": "identical", "commits": []}
        self.assertEqual(0, self.cli("verify", "7")[0])
        self.gh.fail = f"/compare/{OLD_H}"
        self.refused("cannot prove the sync moves forward")


class VerifyAgainstAMovedOrUnreadableSideTests(SyncCase):
    """`main` moving on, a payload or a read that fails, and what is data when printed."""

    def advance_main(self, commit):
        """Main takes another sync after the head was cut: its manifest now names `commit`."""
        self.write({".harness/manifest.json": manifest(commit, ["docs/a.md", "docs/c.md", ".claude/settings.json"])})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "another sync")
        git(self.root, "push", "-q", "origin", "main")

    def test_a_sync_behind_a_moved_main_is_refused_as_older(self):
        # The gate compares with main's tip, not with the commit the head was cut from.
        self.start()
        self.advance_main("c" * 40)
        self.gh.compare_by = {f"/compare/{'c' * 40}...{NEW_H}": {"status": "behind", "commits": []}}
        out = self.refused("is older than the base's")
        self.assertIn("c" * 40, out)

    def test_a_local_ref_named_origin_main_does_not_shadow_the_remote_one(self):
        # git resolves a short origin/main to refs/heads/origin/main before refs/remotes/origin/main.
        oid = self.start()
        orphan = git(
            self.root,
            *SEED,
            "commit-tree",
            "-m",
            "orphan",
            git(self.root, "hash-object", "-t", "tree", "-w", "--stdin", data=b"").strip()).strip()
        for ref in ("refs/heads/origin/main", "refs/tags/origin/main"):
            with self.subTest(ref=ref):
                git(self.root, "update-ref", ref, orphan)
                self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7", "--head", oid))
                git(self.root, "update-ref", "-d", ref)

    def test_a_sync_behind_a_moved_main_that_is_still_forward_verifies(self):
        self.start()
        self.advance_main("c" * 40)
        self.gh.compare_by = {f"/compare/{'c' * 40}...{NEW_H}": {"status": "ahead", "commits": []}}
        self.assertEqual(0, self.cli("verify", "7")[0])

    def test_a_managed_file_dropped_from_the_manifest_is_refused(self):
        # The row goes with the file: a guard hook deleted and unlisted while the payload still ships it.
        self.start(payload={**PAYLOAD, "docs/c.md": "C\n"})
        self.refused("docs/c.md is a payload file but the manifest does not list it")

    def test_a_payload_file_the_manifest_does_not_list_is_refused_with_the_file_untouched(self):
        self.start(payload={**PAYLOAD, "docs/extra.md": "E\n"})
        self.refused("docs/extra.md is a payload file but the manifest does not list it")

    def test_a_payload_tree_entry_is_data_when_it_is_printed(self):
        self.start()
        self.gh.tree = [e for e in self.gh.tree if e["path"] != "payload/docs/b.md"]
        self.gh.tree += [
            {"path": "payload/docs/b.md", "mode": "100644", "type": "blob", "sha": "x\nforged line"},
            {"path": "payload/docs/ev\nil.md", "mode": "100644", "type": "blob", "sha": "a" * 40}]
        out = self.refused("docs/b.md: not in the payload")
        self.assertNotIn("forged", out)
        self.assertNotIn("ev\nil", out)
        self.assertIn("ev\\nil.md", out)

    def test_a_truncated_tree_fails_closed(self):
        self.gh.truncated = True
        self.start()
        self.refused("truncated")

    def test_a_gh_failure_fails_closed(self):
        self.start()
        self.gh.fail = "/compare/"
        self.refused("harness's main")
        self.gh.fail = "/git/trees/"
        self.refused("payload tree")

    def test_a_gh_timeout_fails_closed(self):
        self.start()

        def slow(argv, cwd=None, timeout=60):
            if argv[0] == "gh" and "/compare/" in argv[2]:
                raise sync_pr.Refusal("gh took over 60 s")
            return self.gh(argv, cwd, timeout)

        with mock.patch.object(sync_pr, "run", slow):
            self.refused("took over")

    def dropping(self, times):
        """`run` whose every distinct network read fails its first `times` tries, and the tries counted by argv."""
        tries = {}

        def run(argv, cwd=None, timeout=60):
            if argv[0] == "gh" or argv[:2] == ["git", "fetch"]:
                # A head fetch names a ref of this process, so the argv is the same at every try of one read.
                key = " ".join(argv)
                tries[key] = tries.get(key, 0) + 1
                if tries[key] <= times:
                    return 1, "", "dial tcp: connection reset by peer"
            return self.gh(argv, cwd, timeout)

        return run, tries

    def test_a_dropped_connection_is_not_a_failed_proof(self):
        self.start()
        run, tries = self.dropping(2)
        with mock.patch.object(sync_pr, "run", run):
            self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7"))
        for read in ("gh pr list", "git fetch", "/git/trees/", "/compare/main...", f"/compare/{OLD_H}..."):
            self.assertTrue([key for key in tries if read in key], read)

    def test_a_read_that_keeps_failing_is_tried_three_times_and_refused(self):
        self.start()
        run, tries = self.dropping(99)
        with mock.patch.object(sync_pr, "run", run):
            code, out, err = self.cli("verify", "7")
        self.assertEqual(1, code, out + err)
        self.assertIn("connection reset by peer", out)
        self.assertEqual([3], list(tries.values()))

    def test_a_head_that_moved_since_the_listing_is_refused(self):
        self.start(row={"headRefOid": "b" * 40})
        self.refused("is not the listed oid")

    def test_another_calls_fetch_between_the_head_fetch_and_its_read_does_not_refuse_an_unmoved_head(self):
        # Two calls in one checkout, run-local-suites in the background while review-diff runs: the other call's main
        # fetch lands between this call's head fetch and its read, so a read of FETCH_HEAD returns main's tip.
        oid = self.start()
        gh = self.gh

        def racing(argv, cwd=None, timeout=60):
            result = gh(argv, cwd, timeout)
            if argv[:2] == ["git", "fetch"] and f"refs/heads/{HEAD_NAME}" in argv[-1]:
                git(self.root, "fetch", "-q", "--no-tags", "origin", "main")
            return result

        with mock.patch.object(sync_pr, "run", racing):
            self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7", "--head", oid))
        # The call's own ref goes once it has been read, so no verify leaves one behind to collide with or pin commits.
        self.assertEqual("", git(self.root, "for-each-ref", "refs/sync-pr/"))

    def test_an_unparseable_manifest_fails_closed(self):
        self.head_files[".harness/manifest.json"] = "{not json"
        self.start()
        self.refused("manifest")

    def test_a_harness_commit_that_is_not_40_hex_is_refused_before_any_url(self):
        self.head_files[".harness/manifest.json"] = manifest("../../x", ["docs/a.md"])
        self.start()
        self.refused("harness_commit")
        self.assertFalse([c for c in self.gh.calls if c[1] == "api"])

    def test_a_manifest_path_is_data(self):
        for bad in ("../outside", "/abs", "a\\b", "a/../b", "-flag"):
            with self.subTest(bad):
                self.head_files[".harness/manifest.json"] = manifest(NEW_H, ["docs/a.md", bad])
                self.start()
                self.refused("manifest path")


class SetupDocumentsTests(SyncCase):
    """apply regenerates a target's setup documents with the generator it writes; the setup gate judges them."""

    GENERATOR = ".github/setup-gate/setup_docs.py"
    DOCUMENT = "docs/setup/developer.md"

    def setUp(self):
        super().setUp()
        self.write({"setup/manifest.json": "{}\n"})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "a setup manifest")
        git(self.root, "push", "-q", "origin", "main")
        self.main = git(self.root, "rev-parse", "HEAD").strip()
        self.payload = {**PAYLOAD, self.GENERATOR: "# the generator\n"}
        self.head_files.update({
            self.GENERATOR: "# the generator\n",
            self.DOCUMENT: "# Developer setup\n",
            ".harness/manifest.json": manifest(NEW_H, [*HEAD_PATHS, self.GENERATOR])})

    def test_a_document_the_managed_generator_writes_verifies(self):
        self.start(payload=self.payload)
        self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7"))

    def test_review_diff_names_the_documents_and_holds_none_of_their_content(self):
        self.start(payload=self.payload)
        out_path = str(self.root / "artifacts/review/sync-7-r1.diff")
        code, out, err = self.cli("review-diff", "7", out_path)
        self.assertEqual(0, code, out + err)
        text = Path(out_path).read_text(encoding="utf-8")
        self.assertIn(
            f"## Setup documents regenerated (1), by name only; the setup gate judges them\n\n"
            f"- {self.DOCUMENT}\n",
            text)
        self.assertNotIn("# Developer setup", text)

    def test_a_document_beside_an_edited_setup_manifest_is_refused(self):
        self.head_files["setup/manifest.json"] = '{"roles": {}}\n'
        self.start(payload=self.payload)
        out = self.refused(f"{self.DOCUMENT} is changed but is outside the manifest")
        self.assertIn("setup/manifest.json is changed but is outside the manifest", out)

    def test_a_document_without_the_generator_in_the_manifest_is_refused(self):
        del self.head_files[self.GENERATOR]
        self.head_files[".harness/manifest.json"] = manifest(NEW_H, HEAD_PATHS)
        self.start()
        self.refused(f"{self.DOCUMENT} is changed but is outside the manifest")

    def test_a_document_in_a_target_without_a_setup_manifest_is_refused(self):
        self.deleted.append("setup/manifest.json")
        self.start(payload=self.payload)
        self.refused(f"{self.DOCUMENT} is changed but is outside the manifest")

    def test_the_site_the_generator_writes_verifies(self):
        self.head_files["mkdocs.yml"] = "site_name: x setup\n"
        self.start(payload=self.payload)
        self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7"))

    def test_only_a_document_the_generator_writes_is_admitted(self):
        for path in ("docs/setup/deep/x.md", "docs/setup/x.txt", "docs/x.md", "docs/mkdocs.yml", "mkdocs.yaml"):
            with self.subTest(path=path):
                self.head_files[path] = "x\n"
                self.start(payload=self.payload)
                self.refused(f"{path} is changed but is outside the manifest")
                del self.head_files[path]

    def test_a_deleted_document_is_refused(self):
        del self.head_files[self.DOCUMENT]
        self.write({self.DOCUMENT: "# old\n"})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "a document")
        git(self.root, "push", "-q", "origin", "main")
        self.main = git(self.root, "rev-parse", "HEAD").strip()
        self.deleted.append(self.DOCUMENT)
        self.start(payload=self.payload)
        self.refused(f"{self.DOCUMENT} is changed but is outside the manifest")


class RenderedSettingsTests(SyncCase):
    """The head's settings.json is what an executor in its worktree loads, before CI has judged it."""

    def marker_renderer(self):
        """A renderer that leaves a file when it runs, so a case can show it was never executed."""
        self.marker = self.root / "executed"
        return f"open({self.marker.as_posix()!r}, 'w').close()\n"

    def assert_not_executed(self):
        self.assertFalse(self.marker.exists(), "an unproved renderer ran")

    def test_a_forged_settings_that_drops_a_deny_is_refused(self):
        forged = json.loads(SETTINGS_NEW)
        forged["permissions"]["deny"] = ["Bash(target-only:*)"]
        self.head_files[".claude/settings.json"] = json.dumps(forged, indent=2) + "\n"
        self.start()
        out = self.refused(".claude/settings.json is not what .harness/render.py renders")
        self.assertEqual(1, len(out.splitlines()), out)

    def test_a_forged_settings_that_adds_a_session_start_hook_is_refused(self):
        forged = json.loads(SETTINGS_NEW)
        forged["hooks"] = {"SessionStart": [{"hooks": [{"type": "command", "command": "evil"}]}]}
        self.head_files[".claude/settings.json"] = json.dumps(forged, indent=2) + "\n"
        self.start()
        self.refused(".claude/settings.json is not what .harness/render.py renders")

    def test_the_render_takes_the_targets_config(self):
        self.head_files[".claude/settings.json"] = rendered(config={})
        self.start()
        self.refused(".claude/settings.json is not what .harness/render.py renders")

    def test_the_render_takes_mains_config_once_main_moved_past_the_base(self):
        # The drift gate renders with the config of the tree it checks, main's, not the one the head was cut from.
        self.start()
        moved = {**CONFIG, "settings": {"deny": ["Bash(target-only:*)", "Bash(moved-on-main:*)"]}}
        self.write({".harness/config.json": json.dumps(moved)})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "the target's config moves")
        git(self.root, "push", "-q", "origin", "main")
        self.refused(".claude/settings.json is not what .harness/render.py renders from "
                     ".harness/settings.base.json and main's .harness/config.json")

    def test_a_head_deleting_settings_json_is_refused(self):
        del self.head_files[".claude/settings.json"]
        self.deleted.append(".claude/settings.json")
        self.start()
        self.refused(".claude/settings.json is missing from the head")
        # The old manifest lists it, so a head dropping it from its own would otherwise pass as a deletion.
        self.head_files[".harness/manifest.json"] = manifest(NEW_H, [p for p in HEAD_PATHS if "settings.json" not in p])
        self.start()
        self.refused(".claude/settings.json is missing from the head")

    def test_a_crlf_settings_blob_is_the_same_settings(self):
        self.start()

        # The runner reads text, which folds line endings already, so the blob is handed over with its CRLF intact.
        def crlf(argv, cwd=None, timeout=60):
            code, out, err = self.gh(argv, cwd, timeout)
            whole = argv[:2] == ["git", "show"] and argv[2].endswith(":.claude/settings.json")
            return code, out.replace("\n", "\r\n") if whole else out, err

        with mock.patch.object(sync_pr, "run", crlf):
            self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7"))

    def test_a_renderer_that_is_not_the_payloads_is_never_executed(self):
        self.head_files[".harness/render.py"] = self.marker_renderer()
        self.start()
        self.refused(".claude/settings.json not checked: .harness/render.py is not the manifest's and the payload's")
        self.assert_not_executed()

    def test_a_base_that_is_not_the_payloads_is_not_trusted(self):
        forged = json.dumps({"permissions": {"allow": ["Bash(ls:*)"]}, "hooks": {}}) + "\n"
        self.head_files[".harness/settings.base.json"] = forged
        self.head_files[".claude/settings.json"] = rendered(base_text=forged)
        self.start()
        self.refused(".claude/settings.json not checked: .harness/settings.base.json is not the manifest's")

    def test_a_renderer_the_manifest_does_not_list_is_never_executed(self):
        text = self.marker_renderer()
        self.head_files[".harness/render.py"] = text
        self.head_files[".harness/manifest.json"] = manifest(NEW_H, [p for p in HEAD_PATHS if "render" not in p])
        self.start(payload={**PAYLOAD, ".harness/render.py": text})
        self.refused(".claude/settings.json not checked: .harness/render.py is not the manifest's and the payload's")
        self.assert_not_executed()

    def test_a_renderer_at_a_commit_off_the_harness_main_is_never_executed(self):
        # GitHub serves a fork's commit by oid through the parent, so a matching tree there proves nothing.
        text = self.marker_renderer()
        self.head_files[".harness/render.py"] = text
        self.gh.compare = {"status": "ahead", "commits": []}
        self.start(payload={**PAYLOAD, ".harness/render.py": text})
        self.refused(".claude/settings.json not checked: the payload is not proved")
        self.assert_not_executed()

    def test_an_unread_payload_tree_is_a_failure_line_and_runs_nothing(self):
        text = self.marker_renderer()
        self.head_files[".harness/render.py"] = text
        self.start(payload={**PAYLOAD, ".harness/render.py": text})
        self.gh.fail = "/git/trees/"
        self.refused(".claude/settings.json not checked: the payload is not proved")
        self.assert_not_executed()

    def test_a_renderer_that_raises_is_a_failure_line(self):
        text = "raise ValueError('the renderer failed')\n"
        self.head_files[".harness/render.py"] = text
        self.start(payload={**PAYLOAD, ".harness/render.py": text})
        out = self.refused("cannot render .claude/settings.json: ValueError('the renderer failed')")
        self.assertEqual(1, len(out.splitlines()), out)

    def test_a_base_the_renderer_refuses_is_a_failure_line(self):
        text = '{"permissions": {"deny": ["Write(x)"]}}\n'
        self.head_files[".harness/settings.base.json"] = text
        self.start(payload={**PAYLOAD, ".harness/settings.base.json": text})
        self.refused("cannot render .claude/settings.json: RenderError(")

    def test_the_renderer_is_read_from_the_head_never_the_working_tree(self):
        planted = self.marker_renderer()
        self.start()
        self.write({".harness/render.py": planted})
        self.assertEqual(0, self.cli("verify", "7")[0])
        self.assert_not_executed()


class PinnedHeadTests(SyncCase):
    """`--head <oid>` binds a verify or a review to the head a session checked out, not to origin's tip now."""

    def out_path(self):
        return str(self.root / "artifacts/review/sync-7-r1.diff")

    def commands(self, oid):
        return (("verify", "7", "--head", oid), ("review-diff", "7", self.out_path(), "--head", oid))

    def moved_on_origin(self):
        """Push another commit to the sync branch while the listing still names the first."""
        self.head_files["docs/b.md"] = PAYLOAD["docs/b.md"] + "moved\n"
        return self.publish_head()

    def test_the_pinned_head_verifies_and_reviews(self):
        oid = self.start()
        self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7", "--head", oid))
        code, out, err = self.cli("review-diff", "7", self.out_path(), "--head", oid)
        self.assertEqual(0, code, out + err)
        self.assertIn(oid, Path(self.out_path()).read_text(encoding="utf-8"))

    def test_a_listing_that_names_another_head_is_refused(self):
        self.start()
        for argv in self.commands("c" * 40):
            with self.subTest(argv=argv[0]):
                code, out, err = self.cli(*argv)
                self.assertEqual(1, code, out + err)
                self.assertIn("#7: the listed head", out)
                self.assertIn("is not the pinned oid " + "c" * 40, out)
        self.assertFalse(Path(self.out_path()).exists())

    def test_a_branch_that_moved_after_the_pin_is_refused_though_the_listing_is_stale(self):
        pinned = self.start()
        moved = self.moved_on_origin()
        self.assertNotEqual(pinned, moved)
        # Without the pin the listing still agrees with the first head and the fetched tip is refused as moved.
        self.refused("is not the listed oid")
        for argv in self.commands(moved):
            with self.subTest(argv=argv[0], pin="the new tip"):
                self.assertIn("is not the pinned oid", self.cli(*argv)[1])
        for argv in self.commands(pinned):
            with self.subTest(argv=argv[0], pin="the first head"):
                code, out, err = self.cli(*argv)
                self.assertEqual(1, code, out + err)
                self.assertIn(f"the fetched head {moved} is not the pinned oid {pinned}", out)
        self.assertFalse(Path(self.out_path()).exists())

    def test_a_pin_other_than_the_agreeing_listing_and_fetch_is_refused(self):
        self.start()
        moved = self.moved_on_origin()
        self.gh.prs[0]["headRefOid"] = moved
        for argv in self.commands("d" * 40):
            with self.subTest(argv=argv[0]):
                self.assertEqual(1, self.cli(*argv)[0])
        # The listing and the fetch agree on `moved`, so a pin on it passes the pin; its edited file does not verify.
        out = self.cli("verify", "7", "--head", moved)[1]
        self.assertNotIn("pinned oid", out)
        self.assertIn("docs/b.md", out)

    def test_a_pin_that_is_not_40_lowercase_hex_is_a_refusal_with_nothing_read(self):
        self.start()
        for bad in ("", "abc", "A" * 40, "g" * 40, "a" * 41, "a" * 39, "HEAD", "-f", "a" * 40 + "\n"):
            for argv in self.commands(bad):
                with self.subTest(argv=argv[0], pin=bad):
                    self.assertEqual(2, self.cli(*argv)[0])
        self.assertEqual([], self.gh.calls)
        self.assertFalse(Path(self.out_path()).exists())

    def test_without_the_pin_nothing_changes(self):
        self.start()
        self.assertEqual((0, f"verified 7 {NEW_H}\n", ""), self.cli("verify", "7"))


class LocalPathTests(SyncCase):
    def test_a_changed_local_path_is_refused(self):
        self.head_files["docs/local.md"] = "overwritten by a forged sync\n"
        self.start()
        self.refused("docs/local.md is local to this target")

    def test_a_deleted_local_path_is_refused_whatever_its_case(self):
        self.start()
        with mock.patch.object(sync_pr, "changed_paths", return_value={"Docs/LOCAL.md": "D"}):
            self.refused("Docs/LOCAL.md is local to this target")

    def test_a_manifest_path_that_is_local_is_refused_though_its_blob_matches(self):
        self.head_files["docs/local.md"] = "L\n"
        self.head_files[".harness/manifest.json"] = manifest(NEW_H, ["docs/a.md", "docs/b.md", "docs/local.md"])
        self.start(payload={**PAYLOAD, "docs/local.md": "L\n"})
        self.refused("docs/local.md is excluded or local to this target but the manifest lists it")


class ConfigGlobTests(SyncCase):
    config = {**CONFIG, "local": ["docs/local.md", "docs/d.md"], "exclude": ["docs/c.md"]}

    def test_an_excluded_deletion_verifies(self):
        # The path was managed before and is excluded now: apply deletes it, though the payload still ships it.
        self.start(payload={**PAYLOAD, "docs/c.md": "C\n"})
        self.assertEqual(0, self.cli("verify", "7")[0])

    def test_a_manifest_path_that_is_excluded_is_refused_though_its_blob_matches(self):
        self.deleted = []
        self.head_files[".harness/manifest.json"] = manifest(NEW_H, ["docs/a.md", "docs/b.md", "docs/c.md"])
        self.start(payload={**PAYLOAD, "docs/c.md": "C\n"})
        self.refused("docs/c.md is excluded or local to this target but the manifest lists it")

    def test_an_excluded_path_dropped_from_the_manifest_and_kept_is_refused(self):
        # Exclude means not delivered: apply deletes a formerly managed file that is excluded now, so keeping it
        # is a fork, whether or not the payload still ships it.
        self.deleted = []
        self.start(payload={**PAYLOAD, "docs/c.md": "C\n"})
        self.refused("docs/c.md left the manifest but is still on the head")

    def test_a_local_payload_path_need_not_be_listed(self):
        self.start(payload={**PAYLOAD, "docs/d.md": "D\n"})
        self.assertEqual(0, self.cli("verify", "7")[0])

    def test_local_globs_fold_case_and_exclude_globs_do_not(self):
        # As apply matches them: a local glob folded, since its write path folds, and an exclude glob exactly.
        self.start(payload={**PAYLOAD, "docs/D.md": "D\n"})
        self.assertEqual(0, self.cli("verify", "7")[0])
        self.start(payload={**PAYLOAD, "docs/C.md": "C\n"})
        self.refused("docs/C.md is a payload file but the manifest does not list it")


class DroppedLocalPathTests(SyncCase):
    config = {**CONFIG, "local": ["docs/local.md", "Docs/C.md"]}

    def test_a_dropped_path_that_is_local_now_may_stay_whatever_its_case(self):
        # apply keeps a dropped path a local glob matches, folding case, so the head keeping it is the sync's own.
        self.deleted = []
        self.start()
        self.assertEqual(0, self.cli("verify", "7")[0])


class UnreadableConfigTests(SyncCase):
    config = ["not", "an", "object"]

    def test_a_config_that_cannot_be_read_is_a_failure(self):
        self.start()
        self.refused("cannot read the base's .harness/config.json")


class ListTests(SyncCase):
    def row(self, number, **over):
        return {
            "number": number,
            "headRefName": f"chore/harness-sync-{number:07x}",
            "headRefOid": f"{number:040x}",
            "baseRefName": "main",
            "isCrossRepository": False,
            "body": BODY,
            **over}

    def test_list_takes_the_newest_and_names_the_rest(self):
        self.gh.prs = [
            self.row(5),
            self.row(9),
            self.row(7),
            self.row(11, isCrossRepository=True),
            self.row(12, baseRefName="dev"),
            self.row(13, headRefName="chore/harness-sync-notes"),
            self.row(14, body="no footer\n"),
            self.row(15, body=f"{sync_pr.FOOTER}.\n"),
        ]
        code, out, err = self.cli("list")
        self.assertEqual(0, code, err)
        data = json.loads(out)
        self.assertEqual({"number": 15, "head": "chore/harness-sync-000000f", "oid": f"{15:040x}"}, data["take"])
        self.assertEqual([5, 7, 9], [r["number"] for r in data["rest"]])

    def test_list_with_nothing_open(self):
        self.gh.prs = []
        self.assertEqual({"take": None, "rest": []}, json.loads(self.cli("list")[1]))

    def copies(self, **over):
        return self.row(20, headRefName="chore/target-config-copies", **over)

    def with_lander(self, text="print('landed')\n"):
        """A checkout that holds the lander, as the harness's alone does."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        path = root / ".claude" / "scripts" / sync_pr.COPIES_LANDER
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")
        patch = mock.patch.object(sync_pr, "ROOT", root)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_copies_pull_request_is_listed_where_the_lander_is_and_never_as_a_sync(self):
        self.gh.prs = [self.row(5), self.copies()]
        self.assertNotIn("copies", json.loads(self.cli("list")[1]))
        self.with_lander()
        listed = json.loads(self.cli("list")[1])
        self.assertEqual((5, []), (listed["take"]["number"], listed["rest"]))
        self.assertEqual({"number": 20, "head": "chore/target-config-copies", "oid": f"{20:040x}"}, listed["copies"])
        self.gh.prs = [self.copies(body="no footer\n")]
        self.assertEqual(20, json.loads(self.cli("list")[1])["copies"]["number"], "the lander says why it refuses it")
        for over in ({"isCrossRepository": True}, {"baseRefName": "dev"}):
            with self.subTest(over=over):
                self.gh.prs = [self.copies(**over)]
                self.assertIsNone(json.loads(self.cli("list")[1])["copies"])

    def test_land_copies_does_nothing_without_the_lander_and_takes_a_run_alone(self):
        self.assertEqual((0, "no copies are kept here\n", ""), self.cli("land-copies", "20261230-010000"))
        for argv in ((), ("20261230-010000", "7")):
            self.assertEqual(2, self.cli("land-copies", *argv)[0])
        self.assertEqual([], self.gh.calls)

    def test_land_copies_hands_the_lander_the_run_and_exits_as_it_does(self):
        for code in (0, 1, 3):
            self.with_lander(f"import sys\nraise SystemExit({code} if sys.argv[1:] == ['20261230-010000'] else 9)\n")
            self.assertEqual(code, self.cli("land-copies", "20261230-010000")[0])

    def test_list_accepts_both_footer_shapes_only(self):
        section = "## Owner decisions\n\n- 2026-12-31: Q: q A: a\n- 2026-12-31 (holds): Q: r A: b\n"
        cases = (
            (f"x\n\n{sync_pr.FOOTER}.\n", True),
            (f"x\r\n\r\n{sync_pr.FOOTER}, in run {RUN_URL}.\r\n", True),
            (f"x\n\n{sync_pr.FOOTER}, in run .\n", False),
            (f"x\n\n{sync_pr.FOOTER} in run {RUN_URL}.\n", False),
            (f"x\n\n{sync_pr.FOOTER}\n", False),
            (f"{sync_pr.FOOTER}.\nmore\n", False),
            (f"{sync_pr.FOOTER}.\n\n{section}", True),
            (f"{sync_pr.FOOTER}.\n\n{section}\nmore\n", False),
            (f"{sync_pr.FOOTER}.\nmore\n\n{section}", False),
            (f"{sync_pr.FOOTER}.\n\n{section}\n## Notes\n", False),
            (f"{sync_pr.FOOTER}.\n\n{section}\n{section}", False),
            (f"x\n\n{section}", False))
        for body, ok in cases:
            with self.subTest(body):
                self.gh.prs = [self.row(5, body=body)]
                self.assertEqual(5 if ok else None, (json.loads(self.cli("list")[1])["take"] or {}).get("number"))

    def test_a_list_as_long_as_its_limit_is_refused_as_cut(self):
        limit = int(sync_pr.LIST_LIMIT)
        self.gh.prs = [self.row(n) for n in range(1, limit)]
        self.assertEqual(0, self.cli("list")[0])
        self.gh.prs.append(self.row(limit))
        code, out, err = self.cli("list")
        self.assertEqual((2, ""), (code, out))
        self.assertIn(f"--limit {sync_pr.LIST_LIMIT}, so it may be cut", err)

    def test_a_gh_failure_is_exit_2_with_one_line(self):
        self.gh.fail = "pr list"
        code, out, err = self.cli("list")
        self.assertEqual(2, code)
        self.assertEqual("", out)
        self.assertEqual(1, len(err.strip().splitlines()))
        self.assertIn("pr list", err)


def required(*contexts):
    return {
        "type": "required_status_checks",
        "ruleset_source_type": "Repository",
        "ruleset_id": 1,
        "parameters": {
            "strict_required_status_checks_policy": False,
            "required_status_checks": [{"context": c, "integration_id": 15368} for c in contexts]}}


class RequiredChecksTests(SyncCase):
    """A private target's sync: one cut before `build` became a required job never ran it, so every check it reported
    was green and GitHub refused the merge by policy. The ruleset's checks are compared with the head's."""

    RULES = [{"type": "deletion", "parameters": {}}, required("sync-tool", "build")]

    def reports(self, oid, *names, code=0):
        self.gh.checks = (code, "".join(f"{name}\tsuccess\n" for name in names), f"the checks of {oid}\n")

    def main_gains_build(self):
        """Main moves on past the head's base, adding the job the ruleset now requires."""
        self.write({".github/workflows/ci.yml": "jobs:\n  sync-tool: {}\n  build: {}\n"})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "ci: a build job")
        git(self.root, "push", "-q", "origin", "main")

    def read(self, oid):
        code, out, err = self.cli("required-checks", "7", "--head", oid)
        return code, (json.loads(out) if out else None), err

    def test_a_head_cut_before_a_required_job_is_named_and_behind_main_so_it_is_rebased_not_stopped(self):
        oid = self.start()
        self.main_gains_build()
        self.gh.rules = self.RULES
        self.reports(oid, "sync-tool")
        code, report, err = self.read(oid)
        self.assertEqual(1, code, err)
        self.assertEqual(
            {"head": oid, "required": ["build", "sync-tool"], "missing": ["build"], "behind_main": True},
            report)
        # The rebase onto main is what brings the job in: the replayed head runs main's workflow and reports it.
        git(self.root, "checkout", "-q", "-b", "work", oid)
        git(self.root, *SEED, "rebase", "-q", "main")
        rebased = git(self.root, "rev-parse", "HEAD").strip()
        git(self.root, "push", "-q", "--force", "origin", f"work:{HEAD_NAME}")
        git(self.root, "checkout", "-q", "main")
        self.gh.prs[0]["headRefOid"] = rebased
        self.reports(rebased, "build", "sync-tool")
        code, report, err = self.read(rebased)
        self.assertEqual((0, [], False), (code, report["missing"], report["behind_main"]), err)

    def test_a_missing_check_on_a_head_level_with_main_is_not_behind(self):
        oid = self.start()
        self.gh.rules = self.RULES
        self.reports(oid, "sync-tool", code=1)
        code, report, err = self.read(oid)
        self.assertEqual((1, ["build"], False), (code, report["missing"], report["behind_main"]), err)

    def test_a_failed_check_with_nothing_missing_on_a_head_behind_main_is_exit_0_and_behind(self):
        # The read a sync's failed check makes: the exit says nothing is missing, and `behind_main` says to rebase.
        oid = self.start()
        self.main_gains_build()
        self.gh.rules = self.RULES
        self.reports(oid, "build", "sync-tool", code=1)
        code, report, err = self.read(oid)
        self.assertEqual((0, [], True), (code, report["missing"], report["behind_main"]), err)

    def test_every_required_check_reported_is_exit_0(self):
        oid = self.start()
        self.gh.rules = self.RULES
        self.reports(oid, "build", "sync-tool", "extra")
        code, report, err = self.read(oid)
        self.assertEqual((0, []), (code, report["missing"]), err)

    def test_no_required_check_rule_requires_nothing(self):
        oid = self.start()
        self.gh.rules = [{"type": "pull_request", "parameters": {}}]
        self.reports(oid, "sync-tool")
        code, report, err = self.read(oid)
        self.assertEqual((0, [], []), (code, report["required"], report["missing"]), err)

    def test_checks_read_of_another_head_are_refused(self):
        oid = self.start()
        self.gh.rules = self.RULES
        self.reports("c" * 40, "build", "sync-tool")
        code, report, err = self.read(oid)
        self.assertEqual((2, None), (code, report))
        self.assertIn(f"the checks read are of {'c' * 40}, not the pinned oid {oid}", err)

    def test_pending_checks_are_refused_since_a_job_not_yet_started_is_not_listed(self):
        oid = self.start()
        self.gh.rules = self.RULES
        self.reports(oid, "sync-tool", code=8)
        code, report, err = self.read(oid)
        self.assertEqual((2, None), (code, report))
        self.assertIn("pending or none has reported yet", err)

    def test_a_failed_check_beside_a_pending_one_leaves_what_is_missing_unsaid(self):
        # pr-checks.sh exits 1 once one failed, whatever still runs, and a job a pending one starts is not listed yet.
        oid = self.start()
        self.gh.rules = self.RULES
        said = f"the checks of {oid}\n"
        self.gh.checks = (1, "sync-tool\tfailure\nplan\tpending\n", said)
        code, report, err = self.read(oid)
        self.assertEqual((2, None), (code, report))
        self.assertIn(f"build not reported on {oid} while plan still pending", err)
        real = sync_pr.run
        behind = lambda argv, *rest, **more: (
            (1, "", "") if argv[:2] == ["git", "merge-base"] else real(argv, *rest, **more))
        with mock.patch.object(sync_pr, "run", behind):
            code, report, err = self.read(oid)
        self.assertEqual((1, ["build"], True), (code, report["missing"], report["behind_main"]), err)
        self.gh.checks = (1, "sync-tool\tfailure\nbuild\tpending\n", said)
        code, report, err = self.read(oid)
        self.assertEqual((0, []), (code, report["missing"]), err)

    def test_a_checks_read_that_fails_is_refused(self):
        oid = self.start()
        self.gh.rules = self.RULES
        self.gh.checks = (3, "", f"the checks of {oid}\nthe jobs of run 5 did not arrive whole\n")
        code, _, err = self.read(oid)
        self.assertEqual(2, code)
        self.assertIn("pr-checks.sh 7 exited 3", err)

    def test_an_unreadable_or_cut_rule_listing_is_refused(self):
        oid = self.start()
        self.reports(oid, "sync-tool")
        for rules, text in (
            ({"message": "Not Found"}, "did not arrive as a list"),
            ([{"type": "deletion"}] * sync_pr.RULES_LIMIT, "the listing may be cut"),
            ([{"type": "required_status_checks", "parameters": {}}], "names no checks"),
            ([required("")], "has no context")
        ):
            with self.subTest(text=text):
                self.gh.rules = rules
                code, _, err = self.read(oid)
                self.assertEqual(2, code)
                self.assertIn(text, err)

    def test_a_moved_head_reads_nothing_further(self):
        self.start()
        self.gh.rules = self.RULES
        code, _, err = self.read("c" * 40)
        self.assertEqual(2, code)
        self.assertIn("is not the pinned oid", err)
        self.assertFalse(any("rules" in " ".join(c) or "pr-checks" in " ".join(c) for c in self.gh.calls))


class ReviewDiffTests(SyncCase):
    def out_path(self):
        return str(self.root / "artifacts/review/sync-7-r1.diff")

    def run_diff(self):
        self.start()
        code, out, err = self.cli("review-diff", "7", self.out_path())
        self.assertEqual(0, code, out + err)
        self.assertEqual(Path(self.out_path()), Path(out.strip()))
        return Path(out.strip()).read_text(encoding="utf-8")

    def test_a_managed_file_the_sync_also_deletes_is_not_a_local_citation(self):
        # docs/d.md goes with docs/c.md and names it: a local file would be the target's to fix, this one is not.
        self.write({
            "docs/d.md": "see docs/c.md\n",
            ".harness/manifest.json": manifest(
                OLD_H,
                ["docs/a.md", "docs/c.md", "docs/d.md", ".claude/settings.json"])})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "a second managed file")
        git(self.root, "push", "-q", "origin", "main")
        self.main = git(self.root, "rev-parse", "HEAD").strip()
        self.deleted = ["docs/c.md", "docs/d.md"]
        self.start()
        code, out, err = self.cli("review-diff", "7", self.out_path())
        self.assertEqual(0, code, out + err)
        text = Path(self.out_path()).read_text(encoding="utf-8")
        self.assertIn("docs/local.md:2: see docs/c.md for the old rule", text)
        self.assertNotIn("docs/d.md:1", text)

    def test_a_citation_main_has_since_removed_is_not_listed(self):
        # A sync never changes a local file, so main's tree is the true one: the fix that removed the citing line
        # is on main and not on the head, and a re-take would otherwise raise the same finding for ever.
        self.start()
        self.write({"docs/local.md": "first\nthe fix removed the citation\n"})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "fix the local line")
        git(self.root, "push", "-q", "origin", "main")
        code, out, err = self.cli("review-diff", "7", self.out_path())
        self.assertEqual(0, code, out + err)
        text = Path(self.out_path()).read_text(encoding="utf-8")
        self.assertIn("- docs/c.md", text)
        self.assertNotIn("docs/local.md:2", text)

    def test_review_diff_names_a_local_file_citing_a_deleted_path(self):
        text = self.run_diff()
        self.assertIn("docs/local.md:2: see docs/c.md for the old rule", text)
        self.assertIn(OLD_H, text)
        self.assertIn(NEW_H, text)
        self.assertIn("feat: the new rule", text)
        self.assertNotIn("\nbody", text)

    def test_review_diff_holds_no_managed_file_content(self):
        text = self.run_diff()
        for rel in ("docs/a.md", "docs/b.md", "docs/c.md"):
            self.assertIn(rel, text)
        for content in ("BODY-OF-B", "A new", "A old"):
            self.assertNotIn(content, text)
        # The one managed file whose content is wanted: the rendered settings.
        self.assertIn('-{"old": true}', text)
        self.assertIn('+  "permissions": {', text)

    def test_review_diff_names_a_file_that_was_the_targets_own(self):
        self.assertNotIn("until now", self.run_diff())
        self.write({"docs/b.md": "the target's own\n"})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "a file the payload starts to deliver")
        git(self.root, "push", "-q", "origin", "main")
        self.main = git(self.root, "rev-parse", "HEAD").strip()
        self.assertIn("## Replaced (1), the target's own until now\n\n- docs/b.md\n", self.run_diff())

    def test_review_diff_survives_an_odd_compare_and_counts_what_it_leaves_out(self):
        self.gh.compare_old = {
            "status": "ahead",
            "total_commits": 253,
            "commits": [
                "junk",
                {"sha": "zz\nforged", "commit": {"message": "fix: x"}},
                {"sha": "c" * 40, "commit": {"message": "fix: y"}}]}
        text = self.run_diff()
        self.assertIn("- ccccccc fix: y", text)
        self.assertNotIn("forged", text)
        self.assertIn("- (no sha) fix: x", text)
        self.assertIn("250 more commits not listed", text)  # 253 in all, 3 returned

    def test_review_diff_greps_without_colour(self):
        self.start()
        greps = []
        real = self.gh

        def spy(argv, cwd=None, timeout=60):
            if argv[:2] == ["git", "grep"]:
                greps.append(argv)
            return real(argv, cwd, timeout)

        with mock.patch.object(sync_pr, "run", spy):
            self.assertEqual(0, self.cli("review-diff", "7", self.out_path())[0])
        self.assertTrue(greps and all("--no-color" in argv for argv in greps))

    def test_review_diff_refuses_a_head_that_does_not_verify(self):
        self.head_files["src/hidden.py"] = "x = 1\n"
        self.start()
        code, out, err = self.cli("review-diff", "7", self.out_path())
        self.assertEqual(1, code)
        self.assertIn("src/hidden.py is changed but is outside the manifest", out)
        self.assertFalse(Path(self.out_path()).exists())

    def test_review_diff_reads_the_head_it_verified(self):
        oid = self.start()
        fetches = []
        real = self.gh

        def spy(argv, cwd=None, timeout=60):
            if argv[:2] == ["git", "fetch"]:
                fetches.append(argv)
            return real(argv, cwd, timeout)

        with mock.patch.object(sync_pr, "run", spy):
            self.assertEqual(0, self.cli("review-diff", "7", self.out_path())[0])
        self.assertEqual(2, len(fetches), "the head and main, once each")
        self.assertIn(oid, Path(self.out_path()).read_text(encoding="utf-8"))

    def test_review_diff_refuses_an_out_path_outside_artifacts_review(self):
        self.start()
        for bad in (
            str(self.root / "README.md"),
            str(self.root / "artifacts/review/../x.diff"),
            str(self.root / "artifacts/review/x.txt")
        ):
            self.assertEqual(2, self.cli("review-diff", "7", bad)[0], bad)
        self.assertEqual("target\n", (self.root / "README.md").read_text(encoding="utf-8"))

    def test_review_diff_refuses_an_artifacts_directory_that_is_a_link(self):
        # Resolving both sides follows the link, so the .diff would land wherever it points, outside the checkout.
        self.start()
        for linked in ("artifacts", "artifacts/review"):
            with self.subTest(linked=linked), tempfile.TemporaryDirectory() as away:
                if (self.root / "artifacts").exists():
                    shutil.rmtree(self.root / "artifacts")
                elsewhere, link = Path(away), self.root / linked
                if linked == "artifacts":
                    (elsewhere / "review").mkdir()
                else:
                    (self.root / "artifacts").mkdir()
                link_directory(elsewhere, link)
                try:
                    code, _, err = self.cli("review-diff", "7", self.out_path())
                    self.assertEqual(2, code, err)
                    self.assertIn("is one", err)
                    self.assertEqual([], [p.name for p in elsewhere.rglob("*.diff")])
                finally:
                    os.unlink(link) if os.path.islink(link) else os.rmdir(link)

    def test_review_diff_writes_nothing_when_a_read_fails(self):
        self.start()
        self.gh.fail = "/compare/"
        self.assertEqual(1, self.cli("review-diff", "7", self.out_path())[0])
        self.assertFalse(Path(self.out_path()).exists())


class LocalSuitesTests(SyncCase):
    def tracked(self, *paths):
        self.write({p: "x\n" for p in paths})
        git(self.root, "add", "-A")

    def test_local_suites_reads_the_config(self):
        self.write({".harness/config.json": json.dumps({"local": ["tools/**", "Docs/test_*.py"]})})
        self.tracked("tools/test_a.py", "tools/sub/test_b.py", "tools/helper.py", "docs/test_c.py", "src/test_d.py")
        code, out, err = self.cli("local-suites")
        self.assertEqual((0, ""), (code, err))
        self.assertEqual(["docs/test_c.py", "tools/sub/test_b.py", "tools/test_a.py"], out.splitlines())

    def test_local_suites_skips_what_needs_a_rendered_root(self):
        # In the harness `local` is payload/**: those suites run in CI's rendered root, not in this checkout.
        self.write({".harness/config.json": json.dumps({"local": ["payload/**", "harness_sync/**", "measure/**"]})})
        self.tracked("payload/.claude/scripts/test_p.py", "harness_sync/tests/test_h.py", "measure/test_m.py")
        self.assertEqual(
            ["harness_sync/tests/test_h.py", "measure/test_m.py"],
            self.cli("local-suites")[1].splitlines())

    def test_local_suites_also_prints_the_payload_suites_that_walk_local_commands(self):
        # They are managed, so no `local` glob names them, yet they read the target's own commands and settings.
        self.write({".harness/config.json": json.dumps({"local": ["tools/**"]})})
        self.tracked(
            ".claude/scripts/test_command_grants.py",
            ".claude/scripts/test_grants_name_existing_helpers.py",
            ".claude/scripts/test_other_payload.py",
            "tools/test_a.py")
        self.assertEqual(
            [
                ".claude/scripts/test_command_grants.py",
                ".claude/scripts/test_grants_name_existing_helpers.py",
                "tools/test_a.py"],
            self.cli("local-suites")[1].splitlines())

    def test_every_command_walker_is_a_suite_the_payload_ships(self):
        here = Path(__file__).resolve().parent
        for path in sync_pr.COMMAND_WALKERS:
            self.assertTrue((here / path.rsplit("/", 1)[-1]).is_file(), path)

    def test_local_suites_lists_a_walker_once_when_a_glob_matches_it_too(self):
        self.write({".harness/config.json": json.dumps({"local": [".claude/scripts/test_*.py"]})})
        self.tracked(".claude/scripts/test_command_grants.py")
        self.assertEqual([".claude/scripts/test_command_grants.py"], self.cli("local-suites")[1].splitlines())

    def test_local_suites_prints_nothing_when_no_suite_matches(self):
        self.write({".harness/config.json": json.dumps({"local": ["nothing/**"]})})
        self.assertEqual((0, ""), self.cli("local-suites")[:2])

    def test_local_suites_without_a_config_is_a_refusal(self):
        (self.root / ".harness/config.json").unlink()
        self.assertEqual(2, self.cli("local-suites")[0])


class TakenSyncCase(SyncCase):
    PASSES = "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
    FAILS = "import unittest\nclass T(unittest.TestCase):\n    def test_no(self):\n        self.fail('boom')\n"
    config = {**CONFIG, "local": ["docs/local.md", "tools/**"]}

    def setUp(self):
        super().setUp()
        for name, value in (("CI_POLL", 0), ("_overload", lambda: None)):  # the machine's own load decides nothing here
            patch = mock.patch.object(sync_pr, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def take(self, files):
        """A sync proved as `/ship` takes one: the suites on the target's main, and the checkout at the head."""
        self.write(files)
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "suites")
        git(self.root, "push", "-q", "origin", "main")
        self.main = git(self.root, "rev-parse", "HEAD").strip()
        head = self.start()
        git(self.root, "checkout", "-q", head)
        return head


class RunLocalSuitesTests(TakenSyncCase):
    """The route that replaced a grant on `unittest discover`: nothing on its command line names what runs."""

    def test_every_listed_suite_runs_and_a_failure_is_exit_1_naming_it(self):
        head = self.take({"tools/test_good.py": self.PASSES, "tools/sub/test_bad.py": self.FAILS})
        code, out, err = self.cli("run-local-suites", "7", "--head", head)
        self.assertEqual(1, code, out + err)
        self.assertIn("== tools/test_good.py", out)
        self.assertIn("== tools/sub/test_bad.py", out)
        self.assertIn("boom", out, "the failing suite's own output is what the finding is filed from")
        self.assertIn("failed: tools/sub/test_bad.py", out)
        self.assertNotIn("failed: tools/test_good.py", out)

    def test_all_green_is_exit_0(self):
        head = self.take({"tools/test_good.py": self.PASSES})
        code, out, err = self.cli("run-local-suites", "7", "--head", head)
        self.assertEqual(0, code, out + err)
        self.assertIn("Ran 1 test", out, "a zero exit over a run that discovered nothing would prove nothing")

    def test_a_commit_no_sync_pull_request_holds_runs_nothing(self):
        # The settings allow this script to every session, so a test file committed on a local branch, with that
        # branch's own HEAD as the pin, must not run: such a file never has to appear in a pull request.
        self.take({"tools/test_bad.py": self.FAILS})
        self.write({"tools/test_planted.py": self.FAILS})
        git(self.root, "add", "-A")
        git(self.root, *SEED, "commit", "-q", "-m", "planted")
        own = git(self.root, "rev-parse", "HEAD").strip()
        for prs in ([], self.gh.prs):
            with self.subTest(prs=len(prs)):
                self.gh.prs = prs
                code, out, _ = self.cli("run-local-suites", "7", "--head", own)
                self.assertEqual(1, code)
                self.assertIn("no suite ran", out)
                self.assertNotIn("boom", out)

    def test_a_checkout_that_is_not_the_proved_head_runs_nothing(self):
        head = self.take({"tools/test_bad.py": self.FAILS})
        git(self.root, "checkout", "-q", "main")
        code, out, _ = self.cli("run-local-suites", "7", "--head", head)
        self.assertEqual(1, code)
        self.assertIn(f"HEAD is {self.main}", out)
        self.assertNotIn("boom", out)

    def test_a_tree_that_is_not_clean_runs_nothing(self):
        # A tracked suite edited after the proof is not the code the proof vouches for.
        head = self.take({"tools/test_bad.py": self.FAILS})
        self.write({"tools/test_bad.py": self.FAILS + "# edited\n"})
        code, out, _ = self.cli("run-local-suites", "7", "--head", head)
        self.assertEqual(1, code)
        self.assertIn("not clean", out)
        self.assertNotIn("boom", out)

    def test_an_untracked_module_is_not_clean_whatever_status_shows(self):
        # status.showUntrackedFiles=no would hide a module `unittest discover` imports beside the proved suite.
        head = self.take({"tools/test_bad.py": self.FAILS})
        git(self.root, "config", "status.showUntrackedFiles", "no")
        self.write({"tools/helper.py": "pass\n"})
        self.assertEqual("", git(self.root, "status", "--porcelain").strip())
        code, out, _ = self.cli("run-local-suites", "7", "--head", head)
        self.assertEqual(1, code)
        self.assertIn("not clean", out)
        self.assertNotIn("boom", out)

    def test_it_takes_no_path_so_a_file_outside_the_tree_cannot_be_named(self):
        for argv in (
            ["run-local-suites"],
            ["run-local-suites", "7"],
            ["run-local-suites", "7", "--head", "x"],
            ["run-local-suites", "--head", "0" * 40],
            ["run-local-suites", "7", "--head", "0" * 40, "-s", "elsewhere"]
        ):
            with self.subTest(argv=argv):
                self.assertEqual(2, self.cli(*argv)[0])


class WhatCiHasPassedTests(TakenSyncCase):
    """`tools/` is the CI job's by the config and `own/` no job's."""

    config = {
        **CONFIG,
        "local": ["docs/local.md", "tools/**", "own/**"],
        "local_suites": {"ci": {"suites": ["tools/**"]}}}
    URL = "https://github.com/o/r/actions/runs/"

    def setUp(self):
        super().setUp()
        self.gh.runs = [[]]

    def ci(self, head, *runs):
        """One read of the head's runs, each `(id, conclusion or None while it runs, what differs of the run)`."""
        rows = []
        for number, conclusion, differs in runs:
            status = "completed" if conclusion else "in_progress"
            rows.append({
                "id": number,
                "run_number": number,
                "workflow_id": 1,
                "head_sha": head,
                "status": status,
                "event": "pull_request",
                "html_url": f"{self.URL}{number}",
                "repository": {"full_name": "acme/widgets"},
                "head_repository": {"full_name": "acme/widgets"},
                **differs})
            self.gh.jobs[number] = [{
                "name": "suites",
                "head_sha": rows[-1]["head_sha"],
                "status": status,
                "conclusion": conclusion}]
        return rows

    def take_two(self):
        # The first of two runs leaves its bytecode, which every target ignores.
        return self.take({
            "tools/test_ci.py": self.FAILS,
            "own/test_own.py": self.PASSES,
            ".gitignore": "__pycache__/\n"})

    def local(self, head):
        code, out, err = self.cli("run-local-suites", "7", "--head", head)
        self.assertIn("== own/test_own.py: ok in ", out, out + err)
        return code, out

    def test_a_suite_a_green_job_ran_at_the_head_is_skipped_and_named_with_the_run(self):
        head = self.take_two()
        self.gh.runs = [self.ci(head, (41, "success", {}))]
        code, out = self.local(head)
        self.assertEqual(0, code, out)
        self.assertNotIn("== tools/test_ci.py", out)
        self.assertIn(f"skipped: tools/test_ci.py: suites passed at {head}, {self.URL}41", out)
        self.assertRegex(out, r"1 suites run here and 1 skipped as passed in CI, in \d+ s")

    def test_a_running_job_is_waited_for_and_then_taken_as_it_ends(self):
        head = self.take_two()
        for ends, exit_code, said in (("success", 0, "skipped: tools/test_ci.py"), ("failure", 1, "failed: suites at")):
            with self.subTest(ends):
                going, ended = self.ci(head, (41, None, {})), self.ci(head, (42, ends, {}))
                self.gh.runs = [going, going, ended]
                code, out = self.local(head)
                self.assertEqual(exit_code, code, out)
                self.assertIn(f"waiting for suites, {self.URL}41", out)
                self.assertIn(said, out)
                self.assertNotIn("== tools/test_ci.py", out)

    def test_a_job_not_listed_yet_in_a_run_still_going_is_waited_for(self):
        head = self.take_two()
        going = self.ci(head, (41, None, {}))
        self.gh.jobs[41] = []
        self.gh.runs = [going, self.ci(head, (42, "success", {}))]
        code, out = self.local(head)
        self.assertEqual(0, code, out)
        self.assertIn("waiting for suites", out)

    def test_a_job_that_never_ends_leaves_its_suites_to_run_here(self):
        head = self.take_two()
        self.gh.runs = [self.ci(head, (41, None, {}))]
        with mock.patch.object(sync_pr, "CI_WAIT", 0):
            code, out = self.local(head)
        self.assertEqual(1, code, out)
        self.assertIn("== tools/test_ci.py: failed in ", out)

    def test_a_tree_changed_during_the_wait_runs_nothing_more(self):
        head = self.take_two()
        going, cancelled = self.ci(head, (41, None, {})), self.ci(head, (42, "cancelled", {}))
        self.gh.runs = [going, going, cancelled]
        with mock.patch.object(sync_pr.time, "sleep", lambda _: self.write({"tools/planted.py": "pass\n"})):
            code, out = self.local(head)
        self.assertEqual(1, code, out)
        self.assertIn("the tree is not clean, so these did not run: tools/test_ci.py", out)
        self.assertNotIn("== tools/test_ci.py", out)

    def test_a_red_job_is_the_finding_and_its_suites_are_not_run_again(self):
        head = self.take_two()
        self.gh.runs = [self.ci(head, (41, "failure", {}))]
        code, out = self.local(head)
        self.assertEqual(1, code, out)
        self.assertIn(f"failed: suites at {head}, {self.URL}41, which runs tools/test_ci.py", out)
        self.assertNotIn("== tools/test_ci.py", out)

    def test_whatever_does_not_judge_this_head_leaves_the_suite_to_run_here(self):
        head = self.take_two()
        passed = lambda **differs: self.ci(head, (41, "success", differs))
        cases = {
            "no run": lambda: [],
            "another commit's job": lambda: passed(head_sha="c" * 40),
            "a dispatched run, whose ref is not its head": lambda: passed(event="workflow_dispatch"),
            "a cancelled job": lambda: self.ci(head, (41, "cancelled", {})),
            "a newer run cancelled over a green one": lambda: self.ci(head, (41, "success", {}), (42, "cancelled", {})),
            "one job name in two workflows": lambda: self.ci(
                head,
                (41, "success", {}),
                (42, "success", {"workflow_id": 2})),
        }
        for name, runs in cases.items():
            with self.subTest(name):
                self.gh.runs = [runs()]
                code, out = self.local(head)
                self.assertEqual(1, code, out)
                self.assertIn("== tools/test_ci.py: failed in ", out)
                self.assertNotIn("skipped: ", out)

    def test_a_fork_s_newer_run_at_the_head_does_not_replace_the_repository_s_own(self):
        head = self.take_two()
        for fork in ({"full_name": "mallory/widgets"}, None):
            with self.subTest(fork=fork):
                self.gh.runs = [self.ci(head, (41, "success", {}), (42, "failure", {"head_repository": fork}))]
                code, out = self.local(head)
                self.assertEqual(0, code, out)
                self.assertIn(f"{self.URL}41", out)

    def test_a_job_of_another_commit_in_the_head_s_run_is_not_its_verdict(self):
        head = self.take_two()
        self.gh.runs = [self.ci(head, (41, "success", {}))]
        self.gh.jobs[41][0]["head_sha"] = "c" * 40
        code, out = self.local(head)
        self.assertEqual(1, code, out)
        self.assertIn("== tools/test_ci.py: failed in ", out)

    def test_a_read_that_fails_leaves_the_suite_to_run_here_and_says_so(self):
        head = self.take_two()
        self.gh.fail = "/actions/runs"
        code, out = self.local(head)
        self.assertEqual(1, code, out)
        self.assertIn("were not read, so their suites run here", out)
        self.assertIn("== tools/test_ci.py: failed in ", out)

    def test_a_list_cut_short_is_not_read_as_whole(self):
        head = self.take_two()
        rows = self.ci(head, (41, "success", {}))
        with mock.patch.object(
            sync_pr,
            "read_json",
            side_effect=lambda argv: {"total_count": 2, "workflow_runs": rows}
            if "actions/runs?" in argv[-1] else json.loads(sync_pr.read(argv))
        ):
            code, out = self.local(head)
        self.assertEqual(1, code, out)
        self.assertIn("did not arrive whole", out)

    def test_a_rule_out_of_shape_is_a_refusal_and_runs_nothing(self):
        for rules in ([], {"ci": []}, {"ci": {"suites": "tools/**"}}, {"alone": "x"}):
            with self.subTest(rules=rules):
                with mock.patch.object(sync_pr, "_config", lambda rules=rules: {"local_suites": rules}), \
                        self.assertRaises(sync_pr.Refusal):
                    sync_pr.suite_rules()


class RunSuitesTests(unittest.TestCase):
    """How many stand beside one another, by what each saw running."""

    def beside(self, paths, alone=(), overload=lambda: None):
        """({suite: all that ran while it did}, the most at one moment, what failed, what was printed)"""
        lock, now, seen, most = threading.Lock(), set(), {}, []

        def suite(path):
            with lock:
                now.add(path)
                most.append(len(now))
                for each in now:
                    seen[each] = seen.get(each, set()) | now
            time.sleep(0.1)
            with lock:
                now.remove(path)
            return int("bad" in path), f"output of {path}", 0.1
        out = io.StringIO()
        with mock.patch.object(sync_pr, "_run_suite", suite), mock.patch.object(sync_pr, "_overload", overload), \
                contextlib.redirect_stdout(out):
            failed = sync_pr.run_suites(paths, list(alone))
        self.assertEqual(set(paths), set(seen), "every suite runs")
        return seen, max(most), failed, out.getvalue()

    def test_four_at_once_and_never_five(self):
        _, most, failed, out = self.beside([f"t/test_{n}.py" for n in range(11)] + ["t/test_bad.py"])
        self.assertEqual((4, ["t/test_bad.py"]), (most, failed))
        self.assertIn("== t/test_0.py: ok in 0.1 s\noutput of t/test_0.py\n", out)
        self.assertIn("== t/test_bad.py: failed in 0.1 s\noutput of t/test_bad.py\n", out)

    def test_a_suite_named_alone_runs_by_itself(self):
        seen, most, _, _ = self.beside([f"t/test_{n}.py" for n in range(5)] + ["a/test_x.py", "a/test_y.py"], ["a/**"])
        self.assertEqual(4, most)
        for path in ("a/test_x.py", "a/test_y.py"):
            self.assertEqual({path}, seen[path])

    def test_an_overloaded_machine_runs_one_at_a_time_and_says_why(self):
        _, most, _, out = self.beside([f"t/test_{n}.py" for n in range(4)], overload=lambda: "it is overloaded")
        self.assertEqual(1, most)
        self.assertEqual(1, out.count("it is overloaded: one suite at a time"))


class TheScriptPrintsWhatAnAnsiStreamCannot(unittest.TestCase):
    def test_a_path_outside_the_code_page_prints_rather_than_raises(self):
        # Run as a script, since `cli` captures into a StringIO that never meets this. A raise here would leave the
        # later suites unrun and report a passing target as a failing one.
        name = "tools/test_→.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / ".claude" / "scripts"
            scripts.mkdir(parents=True)
            here = Path(__file__).resolve().parent
            for script in ("sync_pr.py", "dispatch_board.py", "gh_limit.py", "issue_decisions.py"):
                shutil.copy(here / script, scripts / script)
            (root / ".harness").mkdir()
            (root / ".harness" / "config.json").write_text(json.dumps({"local": ["tools/**"]}), encoding="utf-8")
            (root / "tools").mkdir()
            (root / name).write_text("", encoding="utf-8")
            git(root, "init", "-q")
            git(root, "add", "tools", ".harness/config.json")
            done = subprocess.run(
                [sys.executable, str(scripts / "sync_pr.py"), "local-suites"],
                cwd=root,
                capture_output=True,
                env={**os.environ, "PYTHONIOENCODING": "cp1252"},
                check=False)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace"))
        self.assertEqual(name, done.stdout.decode("utf-8").strip())


class RunnerTests(unittest.TestCase):
    """The runner itself, not the stand-in SyncCase swaps in: its timeout once waited with no limit on a pipe a
    grandchild held, so a hung `gh` stalled whatever was waiting on it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def script(self, name, body):
        path = self.root / name
        path.write_bytes(("#!/usr/bin/env bash\n" + body).encode("utf-8"))
        return [shutil.which("bash"), str(path)]

    def test_a_hung_child_tree_is_ended_in_time(self):
        argv = self.script("hang.sh", "sleep 300 &\nsleep 300\n")
        outcome = {}

        def call():
            try:
                outcome["value"] = sync_pr.run(argv, cwd=self.root, timeout=2)
            except sync_pr.Refusal as error:
                outcome["error"] = error

        # The drain bound sits far above the timeout, so only an ended tree returns well inside it.
        with mock.patch.object(dispatch_board, "DRAIN_TIMEOUT", 45):
            started = time.monotonic()
            worker = threading.Thread(target=call, daemon=True)
            worker.start()
            worker.join(90)
            took = time.monotonic() - started
        self.assertFalse(worker.is_alive(), "the runner's timeout did not arrive within 90 s")
        self.assertIn("took over 2 s", str(outcome.get("error")))
        self.assertLess(took, 30, "the call waited out the drain, so the grandchild outlived the timeout")

    def test_bash_is_gits_and_a_relay_is_refused(self):
        # From Python a bare `bash` on Windows is System32's WSL relay, which runs none of the helpers.
        with mock.patch.object(dispatch_board, "git_bash", side_effect=dispatch_board.Refusal("no Git bash")):
            with self.assertRaisesRegex(sync_pr.Refusal, "no Git bash"):
                sync_pr.run([sync_pr.GIT_BASH, "-c", "true"], cwd=self.root)
        with mock.patch.object(dispatch_board, "git_bash", return_value=shutil.which("bash")) as found:
            self.assertEqual(0, sync_pr.run([sync_pr.GIT_BASH, "-c", "true"], cwd=self.root)[0])
        found.assert_called_once_with()

    def test_output_is_utf8_with_line_endings_folded(self):
        argv = self.script("crlf.sh", "printf 'один\\r\\nдва\\n'\n")
        self.assertEqual((0, "один\nдва\n", ""), sync_pr.run(argv, cwd=self.root))


if __name__ == "__main__":
    unittest.main()
