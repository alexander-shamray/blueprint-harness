"""The mark `dispatch_run.py` sets on a sync a night is landing, against the reader in `pr.py` it is for.

It is here, not beside the script, because its subject is that the two agree, and the payload cannot import pr.py.
"""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from harness_sync import pr, private

SCRIPTS = Path(__file__).resolve().parents[2] / "payload/.claude/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import dispatch_board as db
    import dispatch_run as dr
finally:
    sys.path.remove(str(SCRIPTS))

RUN = "20261101-000000"
SHA = "1234567"
BRANCH = f"{pr.PREFIX}{SHA}"
OID, MOVED, NEWER = "a" * 40, "b" * 40, "c" * 40


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        check=True).stdout.strip()


class GitHub:
    """One pull request's comments, the harness's main and its workflow, answered as gh answers them."""

    def __init__(self):
        self.comments, self.main, self.started, self.refused, self.next = [], NEWER, 0, (), 1
        self.visibility, self.targets = "PUBLIC", []

    def comment(self, body, mine=True):
        self.comments.append({
            "body": body,
            "authorAssociation": "OWNER",
            "viewerDidAuthor": mine,
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "url": f"https://github.com/o/r/pull/7#issuecomment-{self.next}"})
        self.next += 1

    def _one(self, path):
        return next(c for c in self.comments if c["url"].endswith(f"-{path.rpartition('/')[2]}"))

    def child(self, argv, cwd):
        args = argv[1:]
        if any(args[:len(refused)] == list(refused) for refused in self.refused):
            return 1, "", "HTTP 403: Resource not accessible"
        if args[:3] == ["pr", "view", "7"]:
            return 0, json.dumps({"comments": self.comments}), ""
        if args[:3] == ["pr", "comment", "7"]:
            self.comment(args[args.index("--body") + 1])
        elif args[:3] == ["api", "-X", "DELETE"]:
            self.comments.remove(self._one(args[3]))
        elif args[:2] == ["api", f"repos/{pr.HARNESS}/commits/main"]:
            return 0, f"{self.main}\n", ""
        elif args[:2] == ["repo", "view"]:
            return 0, json.dumps({"nameWithOwner": "o/r", "visibility": self.visibility}), ""
        elif args[:7] == ["workflow", "run", "sync.yml", "--repo", pr.HARNESS, "--ref", "main"]:
            self.started += 1
            self.targets.append(args[7:])
        else:
            raise AssertionError(f"unexpected gh call {args}")
        return 0, "", ""


class Reader:
    """pr.py's side of the same comments, at `head`."""

    def __init__(self, github, head):
        self.github, self.head = github, head

    def run(self, args):
        return json.dumps({"headRefOid": self.head, "comments": self.github.comments})


class LandingMark(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "remote", "add", "origin", "https://github.com/o/r.git")
        self.github = GitHub()
        real = db._child

        def child(argv, cwd):
            return self.github.child(argv, cwd) if argv[0] == "gh" else real(argv, cwd)

        # `_read_github` looks `_child` up in its own module, the writes in dispatch_run's.
        for patch in (
            mock.patch.object(db, "_child", child),
            mock.patch.object(dr, "_child", child),
            mock.patch.object(db, "RETRY_SLEEP", lambda _: None),
            mock.patch.object(dr, "path_which", lambda name: name)
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def marked(self, head=OID):
        return bool(pr._landing(Reader(self.github, head), 7))

    def entry(self, **fields):
        return {"kind": "sync", "pr": 7, "oid": OID, "branch": BRANCH, "worktree": ".", **fields}

    def test_the_sync_reads_the_mark_a_launch_sets_and_not_once_it_is_ended(self):
        self.assertFalse(self.marked())
        self.assertIsNone(dr.start_landing(self.root, 7, OID))
        self.assertTrue(self.marked())
        self.assertFalse(self.marked(MOVED))
        dr.end_landing(self.root, self.entry())
        self.assertFalse(self.marked())

    def test_a_launch_replaces_its_own_earlier_mark_and_no_other_comment(self):
        self.github.comment("A person's note.")
        self.github.comment(f"{dr.LANDING.format(MOVED)}\n", mine=False)
        dr.start_landing(self.root, 7, MOVED)
        dr.start_landing(self.root, 7, OID)
        self.assertEqual([1, 2, 4], [int(c["url"].rpartition("-")[2]) for c in self.github.comments])
        dr.end_landing(self.root, self.entry())
        self.assertEqual(2, len(self.github.comments))

    def test_the_end_starts_the_next_sync_only_where_the_harness_moved_past_this_one(self):
        self.assertEqual([f"next sync: started at {NEWER[:7]}"], dr.end_landing(self.root, self.entry()))
        self.assertEqual(1, self.github.started)
        self.github.main = SHA + "0" * 33
        self.assertEqual([], dr.end_landing(self.root, self.entry()))
        self.assertEqual(1, self.github.started)

    def test_the_next_sync_names_this_target_and_a_private_one_by_its_place_alone(self):
        dr.end_landing(self.root, self.entry())
        self.github.visibility = "PRIVATE"
        # No list, so no name: the start is for every target, and says so.
        said = dr.end_landing(self.root, self.entry())
        self.assertIn("for every target", said[0])
        listed = self.root.parent / dr.private_names.LIST
        with mock.patch.object(dr.private_names, "listed", lambda root: listed), \
                mock.patch.object(
                    Path,
                    "read_text",
                    lambda path, encoding: json.dumps([{"repo": "o/a"}, {"repo": "o/r"}])):
            dr.end_landing(self.root, self.entry())
        self.assertEqual([["-f", "targets=o/r"], [], ["-f", f"targets={private.label(2)}"]], self.github.targets)

    def test_a_refused_write_is_said_and_stops_nothing(self):
        self.github.refused = (("pr", "comment"),)
        self.assertIn("#7 may carry none", dr.start_landing(self.root, 7, OID))
        self.github.refused = ()
        dr.start_landing(self.root, 7, OID)
        self.github.refused = (("api", "-X", "DELETE"), ("workflow",))
        said = dr.end_landing(self.root, self.entry())
        self.assertEqual(2, len(said))
        self.assertIn("two hours old", said[0])
        self.assertIn("left to the workflow's schedule", said[1])

    def test_a_root_with_no_origin_asks_github_nothing(self):
        git(self.root, "remote", "remove", "origin")
        self.github.child = None
        self.assertIsNone(dr.start_landing(self.root, 7, OID))
        self.assertEqual([], dr.end_landing(self.root, self.entry()))

    def test_the_mark_follows_the_head_the_landing_published(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "proved")
        proved = git(self.root, "rev-parse", "HEAD")
        published = f"refs/remotes/origin/{BRANCH}"
        git(self.root, "update-ref", published, proved)
        dr.start_landing(self.root, 7, proved)
        clock = [0.0]
        with mock.patch.object(dr.time, "monotonic", lambda: clock[0]):
            step = dr._landing_follower(self.root, self.entry(oid=proved))

            def look():
                clock[0] += dr.LANDING_STEP
                step()

            git(self.root, "commit", "-q", "--allow-empty", "-m", "replayed, not published")
            moved = git(self.root, "rev-parse", "HEAD")
            look()
            self.assertTrue(self.marked(proved))
            git(self.root, "update-ref", published, moved)
            step()  # Too soon after the last look.
            self.assertTrue(self.marked(proved))
            self.github.refused = (("pr", "comment"),)
            clock[0] += dr.LANDING_STEP
            self.assertRaises(db.Refusal, step)
            self.assertTrue(self.marked(proved))
            self.github.refused = ()
            look()  # A refused move is tried again.
            self.assertTrue(self.marked(moved))
            self.assertEqual(1, len(self.github.comments))
            # Another's push, fetched: the worktree is not at it, so the mark is not moved to it.
            git(self.root, "commit", "-q", "--allow-empty", "-m", "another's")
            foreign = git(self.root, "rev-parse", "HEAD")
            git(self.root, "update-ref", published, foreign)
            git(self.root, "reset", "-q", "--hard", moved)
            look()
            self.assertFalse(self.marked(foreign))
        self.assertIsNone(dr._landing_follower(self.root, {"kind": "group"}))

    def aged(self):
        for comment in self.github.comments:
            comment["createdAt"] = (datetime.now(timezone.utc) - pr.LANDING_ENDS).isoformat()

    def test_a_live_landing_s_mark_is_made_afresh_before_it_ages_out(self):
        self.assertLess(dr.LANDING_RENEW + dr.LANDING_STEP, pr.LANDING_ENDS.total_seconds())
        git(self.root, "commit", "-q", "--allow-empty", "-m", "proved")
        proved = git(self.root, "rev-parse", "HEAD")
        git(self.root, "update-ref", f"refs/remotes/origin/{BRANCH}", proved)
        dr.start_landing(self.root, 7, proved)
        self.aged()
        self.assertFalse(self.marked(proved))
        clock = [0.0]
        with mock.patch.object(dr.time, "monotonic", lambda: clock[0]):
            step = dr._landing_follower(self.root, self.entry(oid=proved))
            step()  # A relaunch's first look.
            self.assertTrue(self.marked(proved))
            self.aged()
            clock[0] = dr.LANDING_RENEW - 1.0
            step()
            self.assertFalse(self.marked(proved))
            clock[0] += dr.LANDING_STEP
            step()
            self.assertTrue(self.marked(proved))
        self.assertEqual(1, len(self.github.comments))

    def test_a_refused_delete_posts_no_further_mark_at_the_next_look(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "proved")
        proved = git(self.root, "rev-parse", "HEAD")
        git(self.root, "update-ref", f"refs/remotes/origin/{BRANCH}", proved)
        dr.start_landing(self.root, 7, proved)
        self.github.refused = (("api", "-X", "DELETE"),)
        clock, err = [0.0], io.StringIO()
        with mock.patch.object(dr.time, "monotonic", lambda: clock[0]), contextlib.redirect_stderr(err):
            step = dr._landing_follower(self.root, self.entry(oid=proved))
            step()
            clock[0] += dr.LANDING_STEP
            step()
        self.assertEqual(2, len(self.github.comments))
        self.assertIn("keeps an older one", err.getvalue())

    def test_a_landing_waiting_for_the_window_keeps_its_mark(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "proved")
        proved = git(self.root, "rev-parse", "HEAD")
        git(self.root, "update-ref", f"refs/remotes/origin/{BRANCH}", proved)
        self.state(
            status="window",
            oid=proved,
            resets_at=(datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat())
        with mock.patch.object(dr, "SLEEP", lambda _: None):
            self.assertIn("waited", dr.wait(self.root, RUN, "sync-7"))
        self.assertTrue(self.marked(proved))

    def state(self, **fields):
        directory = self.root / "artifacts/dispatch" / RUN
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "state.json").write_text(
            json.dumps({"groups": {"sync-7": self.entry(**fields)}}),
            encoding="utf-8")

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(db, "main_checkout", return_value=self.root), \
                mock.patch.object(dr, "main_checkout", return_value=self.root), contextlib.chdir(self.root):
            code = db.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_sync_launch_sets_the_mark_and_sync_close_ends_it_on_a_merge_and_a_hand_back(self):
        for status in ("verified", "handed-back"):
            with self.subTest(status=status):
                self.state(status=status)
                with mock.patch.object(dr, "sync_launch") as launch:
                    self.assertEqual(
                        0,
                        self.cli("sync-launch", RUN, "7", "--branch", BRANCH, "--worktree", ".", "--oid", OID)[0])
                launch.assert_called_once()
                self.assertTrue(self.marked())
                started = self.github.started
                code, out, err = self.cli("sync-close", RUN, "sync-7")
                self.assertEqual((0, f"next sync: started at {NEWER[:7]}\n"), (code, out), err)
                self.assertFalse(self.marked())
                self.assertEqual(started + 1, self.github.started)

    def test_a_refused_launch_marks_nothing(self):
        self.state(status="verified")
        with mock.patch.object(dr, "sync_launch", side_effect=db.Refusal("no")):
            self.assertNotEqual(
                0,
                self.cli("sync-launch", RUN, "7", "--branch", BRANCH, "--worktree", ".", "--oid", OID)[0])
        self.assertFalse(self.marked())


if __name__ == "__main__":
    unittest.main()
