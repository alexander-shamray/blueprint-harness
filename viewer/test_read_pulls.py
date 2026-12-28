import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from viewer import read_pulls
from viewer.cases import RUN, fixed_day
import sync_pr


class PullsTests(unittest.TestCase):
    FOOTER = "Text\n\nOpened by the blueprint-harness sync workflow, in run https://example.test/1."

    TODAY = {"day": "2026-01-01", "since": None, "filed": [], "gone": [4]}

    def setUp(self):
        self.moved = read_pulls.moved
        held = mock.patch.object(read_pulls, "moved", return_value=self.TODAY)
        held.start()
        self.addCleanup(held.stop)
        self.enterContext(mock.patch.dict(
            os.environ,
            {"GH_LIMIT_DIR": self.enterContext(tempfile.TemporaryDirectory())}))

    def test_what_came_and_went_is_counted_from_the_local_midnight(self):
        today = self.enterContext(fixed_day())
        at = datetime.combine(today, datetime.min.time()).astimezone(timezone.utc)
        before, after = ((at + timedelta(seconds=n)).strftime("%Y-%m-%dT%H:%M:%SZ") for n in (-1, 0))
        rows = [[*row, f"T{row[0]}", ["bug"]] for row in (
            [1, after, None],
            [2, after, after],
            [3, before, after],
            [4, before, None],
            [5, before, before])]
        with mock.patch.object(sync_pr, "read", return_value="".join(json.dumps(row) + "\n" for row in rows)) as read:
            self.assertEqual(
                {
                    "day": today.isoformat(),
                    "since": None,
                    "gone": [2, 3],
                    "filed": [
                       {"number": n, "at": after, "title": f"T{n}", "labels": ["bug"], "closed": n == 2} for n in (1, 2)]},
                self.moved("own/shop"))
            self.assertIn(f"since={after}", " ".join(read.call_args.args[0]))
            read.return_value = ""
            self.assertEqual(([], []), tuple(self.moved("own/shop")[key] for key in ("filed", "gone")))
            for text in (
                "no JSON",
                "[5]",
                '[5, null, null, "T", []]',
                f'[5, "{after}", null, "T", null]',
                f'[null, "{after}", null, "T", []]',
                "7"
            ):
                read.return_value = text
                with self.subTest(text), self.assertRaises(sync_pr.Refusal):
                    self.moved("own/shop")

    def test_what_came_since_the_run_began_is_the_days_before_and_today(self):
        at = datetime.combine(self.enterContext(fixed_day()), datetime.min.time()).astimezone(timezone.utc)
        said = lambda hours: (at + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = "".join(json.dumps([n, said(hour), None, "T", []]) + "\n" for n, hour in ((1, 0), (2, 5)))
        # A run of an earlier day has GitHub count up to midnight; one of today needs no more than what is read already.
        for hours, answers, since in ((-30, [rows, "266\n"], 268), (2, [rows], 1), (0, [rows], 2)):
            with self.subTest(hours), mock.patch.object(sync_pr, "read", side_effect=answers) as read:
                self.assertEqual(since, self.moved("own/shop", at + timedelta(hours=hours))["since"])
                if len(answers) > 1:
                    last = (at - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    self.assertIn(f"q=repo:own/shop is:issue created:{said(-30)}..{last}", read.call_args.args[0])
        with mock.patch.object(sync_pr, "read", side_effect=[rows, "none"]), self.assertRaises(sync_pr.Refusal):
            self.moved("own/shop", at - timedelta(days=2))

    def test_the_run_began_when_its_state_says_and_with_none_open_never(self):
        with tempfile.TemporaryDirectory() as held:
            root, state = Path(held), Path(held) / "artifacts" / "conduct" / RUN / "state.json"
            self.assertIsNone(read_pulls.begun(root))
            state.parent.mkdir(parents=True)
            (state.parent.parent / "open").write_text(RUN, encoding="utf-8")
            for text, at in (
                ("{}", None),
                ('{"started": 5}', None),
                ('{"started": "2026-01-01T05:00:00+05:00"}', datetime(2026, 1, 1, tzinfo=timezone.utc))
            ):
                state.write_text(text, encoding="utf-8")
                with self.subTest(text):
                    self.assertEqual(at, read_pulls.begun(root))

    def rows(self, *rows, issues=()):
        with mock.patch.object(sync_pr, "read_json", side_effect=[list(rows), issues]), mock.patch.object(
            read_pulls,
            "behind",
            return_value=4
        ), \
                mock.patch.object(read_pulls, "linked_pulls", return_value={}):
            return read_pulls.open_pulls(Path("harness"), Path("shop"), "own/shop")

    def pull(self, number, head="chore/harness-sync-abc1234", **fields):
        return {
            "number": number,
            "title": f"T{number}",
            "headRefName": head,
            "isCrossRepository": False,
            "body": self.FOOTER,
            "author": {"login": "app/github-actions"},
            **fields}

    def test_only_the_newest_sync_is_drawn(self):
        found = self.rows(
            self.pull(5),
            self.pull(9, "chore/harness-sync-def5678"),
            self.pull(7),
            self.pull(11, "fix/a"),
            self.pull(12, isCrossRepository=True),
            self.pull(13, body="no footer"))
        self.assertEqual(
            {
                "sync": {"number": 9, "commit": "def5678", "behind": 4},
                "bumps": [],
                "approved": [],
                "labels": {},
                "today": self.TODAY,
                "pulls": {}},
            found)

    def test_dependabots_are_told_by_their_author(self):
        found = self.rows(
            self.pull(5, "dependabot/a", author={"login": "app/dependabot"}),
            self.pull(6, "dependabot/b"))
        self.assertEqual(
            {
                "sync": None,
                "bumps": [{"number": 5, "title": "T5"}],
                "approved": [],
                "labels": {},
                "today": self.TODAY,
                "pulls": {}},
            found)

    def test_an_approved_pull_request_is_told_by_its_issues_label(self):
        issues = [{"number": 4, "labels": [{"name": "agent-merge-ok"}, {"name": "high"}]}, {"number": 5, "labels": []}]
        found = self.rows(issues=issues)
        self.assertEqual(([4], {4: ["agent-merge-ok", "high"], 5: []}), (found["approved"], found["labels"]))
        # One reading gives both, and one that may be cut gives neither.
        for issues in (
            [{"title": "no number"}],
            [{"number": 4}],
            5,
            [{"number": n, "labels": []} for n in range(1, 1001)]
        ):
            with self.subTest(str(issues)[:30]), self.assertRaises(sync_pr.Refusal):
                self.rows(issues=issues)

    def test_an_answer_out_of_shape_or_cut_is_refused(self):
        for rows in ([{"title": "no number"}], [self.pull(n) for n in range(1, 201)]):
            with self.subTest(len(rows)), self.assertRaises(sync_pr.Refusal):
                self.rows(*rows)

    @staticmethod
    def page(*changed, red=(), after=None):
        """An answer to `read_pulls.LINKED`: each changed one as (number, state, when, what it closes)."""
        return {"data": {"repository": {
            "open": {"nodes": [{
                "number": number,
                "headRefOid": f"{number:040x}",
                "commits": {"nodes": [{"commit": {"statusCheckRollup": state and {"state": state}}}]}}
                               for number, state in red]},
            "changed": {
                "pageInfo": {"hasNextPage": after is not None, "endCursor": after},
                "nodes": [
                    {
                        "number": number,
                        "title": f"T{number}",
                        "state": state,
                        "updatedAt": at,
                        "closingIssuesReferences": {"nodes": [
                           {"number": issue, "repository": {"nameWithOwner": home}} for home, issue in closes]}}
                    for number, state, at, closes in changed]}}}}

    def linked(self, known, *pages):
        with mock.patch.object(sync_pr, "read_json", side_effect=list(pages)) as read:
            found = read_pulls.linked_pulls("own/shop", known)
        self.assertEqual(len(pages), read.call_count)
        return found, [call.args[0] for call in read.call_args_list]

    def test_each_pull_request_has_its_state_and_the_issues_of_its_own_repository_it_closes(self):
        found, _ = self.linked(
            {},
            self.page(
                (5, "OPEN", "5", [("Own/Shop", 1), ("own/shed", 2)]),
                (4, "OPEN", "4", []),
                (6, "OPEN", "4", []),
                (7, "OPEN", "4", []),
                (8, "OPEN", "4", []),
                (3, "MERGED", "3", [("own/shop", 1), ("own/shop", 2)]),
                (2, "CLOSED", "2", []),
                red=((5, "FAILURE"), (4, "PENDING"), (6, "ERROR"), (7, None), (8, "SUCCESS"))))
        self.assertEqual(
            {
                5: ("red", [1]),
                4: ("checks", []),
                6: ("red", []),
                7: ("open", []),
                8: ("green", []),
                3: ("merged", [1, 2]),
                2: ("closed", [])},
            {number: (each["state"], each["issues"]) for number, each in found.items()})

    def test_all_pages_are_read_once_and_then_only_what_has_changed(self):
        known = {}
        _, (first, second) = self.linked(
            known,
            self.page((3, "OPEN", "2026-03", []), after="next"),
            self.page((3, "CLOSED", "2026-03", []), (1, "MERGED", "2026-01", [])))
        self.assertEqual((False, True), ("after=next" in first, "after=next" in second))
        # Pages moved while they were read, and the first telling of a pull request is the newer one.
        self.assertEqual({3: "open", 1: "merged"}, {number: each["state"] for number, each in known.items()})
        found, _ = self.linked(
            known,
            self.page((3, "MERGED", "2026-04", []), (1, "MERGED", "2026-01", []), after="older"))
        self.assertEqual({3: "merged", 1: "merged"}, {number: each["state"] for number, each in found.items()})

    def test_a_walk_that_broke_is_refused_and_leaves_what_was_known(self):
        known = {1: {"title": "T1", "state": "merged", "updated": "2026-01", "issues": []}}
        was = json.dumps(known)
        cut = self.page((9, "OPEN", "2026-09", []), after="next")
        for pages in (
            [{"data": {"repository": None}}],
            [{"errors": []}],
            [[]],
            [cut, {"data": None}],
            [cut, sync_pr.Refusal("HTTP 502")]
        ):
            with self.subTest(str(pages[-1])), self.assertRaises(sync_pr.Refusal):
                self.linked(known, *pages)
            self.assertEqual(was, json.dumps(known))

    HEAD = f"{5:040x}"

    def guard(self, run, status, conclusion=None, pr=5, head=HEAD, took=30):
        """A run of the guard as `gh api` gives it, begun at midnight and `took` seconds long."""
        return [
            run,
            f"main-red-guard for pull request {pr} at {head} (1-2-{run})",
            status,
            conclusion,
            "2026-01-01T00:00:00Z",
            f"2026-01-01T00:{took // 60:02}:{took % 60:02}Z"]

    def guarded(self, *runs, state="SUCCESS", answer=None, last=None):
        """(the one open pull request as read with these runs of the guard, how many requests they took); `last` is what the
        reading before kept."""
        page = self.page((5, "OPEN", "5", []), red=((5, state),))
        with mock.patch.object(sync_pr, "read_json", return_value=page), \
                mock.patch.object(sync_pr, "run", return_value=answer or (0, json.dumps(runs), "")) as asked:
            return read_pulls.guarded_pulls("own/shop", {}, {} if last is None else last)[5], asked.call_count

    def test_a_pull_request_has_the_guard_of_its_head_while_it_runs_and_once_it_failed(self):
        passed, failed = ("completed", "success"), ("completed", "failure")
        for name, runs, state in (
            ("none", (), None),
            ("under way", ((2, "in_progress"),), "running"),
            ("waits for a runner", ((2, "queued"),), "running"),
            ("passed", ((2, *passed),), None),
            ("failed", ((2, *failed),), "failed"),
            ("cancelled", ((2, "completed", "cancelled"),), "failed"),
            ("passed at the second try", ((1, *failed), (2, *passed)), None),
            ("begun again", ((1, *failed), (2, "in_progress")), "running"),
            ("of an old head", ((2, "in_progress", None, 5, "a" * 40),), None),
            ("of another pull request", ((2, "in_progress", None, 6),), None)
        ):
            with self.subTest(name):
                pull, asked = self.guarded(*(self.guard(*run) for run in runs))
                self.assertEqual((state, 1), (pull.get("guard", {}).get("state"), asked))
                if state:
                    self.assertEqual((2, "2026-01-01T00:00:00Z"), (pull["guard"]["run"], pull["guard"]["since"]))

    def test_the_usual_length_is_of_each_kind_and_of_enough_of_them(self):
        now, passed = self.guard(99, "in_progress"), ("completed", "success", 5, "b" * 40)
        said = lambda *took: self.guarded(  # noqa: E731
            now,
            *(self.guard(n, *passed, long) for n, long in enumerate(took, 1)))[0]["guard"]["usual"]
        self.assertEqual([None, None], said())
        self.assertEqual([None, None], said(30, 40, 500, 560))
        self.assertEqual([40, None], said(30, 40, 20, 500, 560))
        self.assertEqual([40, 560], said(30, 40, 20, 500, 560, 480))
        # One of ten that was stuck does not count, and those before the newest ten neither; the first here is the oldest.
        self.assertEqual([None, 509], said(3000, *range(500, 510), 2000))
        failed = [self.guard(n, "completed", "failure", 5, "b" * 40, 30) for n in range(1, 9)]
        self.assertEqual([None, None], self.guarded(now, *failed)[0]["guard"]["usual"])

    def test_runs_are_asked_for_only_once_every_check_has_passed(self):
        for state in ("PENDING", "FAILURE", None):
            with self.subTest(state):
                pull, asked = self.guarded(self.guard(2, "in_progress"), state=state)
                self.assertEqual((False, 0), ("guard" in pull, asked))

    def test_a_repository_without_a_guard_has_none_and_an_answer_out_of_shape_is_refused(self):
        self.assertNotIn("guard", self.guarded(answer=(1, "", "gh: Not Found (HTTP 404)"))[0])
        for answer in (
            (1, "", "HTTP 502"),
            (0, "no JSON", ""),
            (0, "[5]", ""),
            (0, '[[1, null, "queued", null, 1, 1]]', "")
        ):
            with self.subTest(answer):
                with mock.patch.object(sync_pr, "run", return_value=answer), self.assertRaises(sync_pr.Refusal):
                    read_pulls.guards("own/shop")
                # It costs the reading its guards alone.
                pull, _ = self.guarded(answer=answer)
                self.assertEqual(("green", False), (pull["state"], "guard" in pull))

    def test_a_refused_listing_leaves_the_guards_last_read_until_they_are_old(self):
        last, refused, clock = {}, (1, "", "HTTP 502"), [100.0]
        with mock.patch.object(read_pulls.time, "monotonic", side_effect=lambda: clock[0]):
            shown = lambda *runs, **given: self.guarded(*runs, last=last, **given)[0].get("guard", {}).get("run")  # noqa: E731
            self.assertEqual(2, shown(self.guard(2, "in_progress")))
            clock[0] += read_pulls.OLD
            self.assertEqual(2, shown(answer=refused))
            # A refused listing is no reading, so it does not make the last one newer.
            clock[0] += 1
            self.assertIsNone(shown(answer=refused))
            self.assertEqual(3, shown(self.guard(3, "in_progress")))
            self.assertIsNone(shown(self.guard(3, "completed", "success")))
            self.assertIsNone(shown(answer=refused))

    def test_what_is_known_of_one_repository_is_kept_from_one_reading_to_the_next_apart_from_anothers(self):
        seen = []
        linked = mock.patch.object(
            read_pulls,
            "linked_pulls",
            side_effect=lambda slug, known: seen.append((slug, known)) or {})
        with mock.patch.object(sync_pr, "read_json", return_value=[]), linked:
            read = read_pulls.Pulls().read
            for name in ("shop", "shop", "shed"):
                read(Path("harness"), Path(name), f"own/{name}")
        self.assertIs(seen[0][1], seen[1][1])
        self.assertIsNot(seen[0][1], seen[2][1])

    def test_the_guards_of_one_repository_are_kept_from_one_reading_to_the_next_apart_from_anothers(self):
        seen = []
        guarded = mock.patch.object(
            read_pulls,
            "guarded_pulls",
            side_effect=lambda slug, known, last: seen.append(last) or {})
        with mock.patch.object(sync_pr, "read_json", return_value=[]), guarded:
            read = read_pulls.Pulls().read
            for name in ("shop", "shop", "shed"):
                read(Path("harness"), Path(name), f"own/{name}")
        self.assertIs(seen[0], seen[1])
        self.assertIsNot(seen[0], seen[2])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_how_far_a_repository_is_behind_counts_the_payloads_commits(self):
        with tempfile.TemporaryDirectory() as held:
            root = Path(held) / "both"
            git = lambda *args: subprocess.run(  # noqa: E731
                [
                    "git",
                    "-C",
                    str(root),
                    "-c",
                    "user.name=t",
                    "-c",
                    "user.email=t@example.test",
                    "-c",
                    "commit.gpgsign=false",
                    *args],
                check=True,
                capture_output=True,
                encoding="utf-8").stdout.strip()
            for folder in ("payload", ".harness"):
                (root / folder).mkdir(parents=True)
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "first")
            first = git("rev-parse", "HEAD")
            for name in ("payload/a", "payload/b", "other"):
                (root / name).write_text(name, encoding="utf-8")
                git("add", name)
                git("commit", "-q", "-m", name)
            self.assertIsNone(read_pulls.behind(root, root))
            (root / ".harness" / "manifest.json").write_text(
                json.dumps({"harness_commit": first, "files": {}}),
                encoding="utf-8")
            git("add", ".")
            git("commit", "-q", "-m", "manifest")
            git("update-ref", sync_pr.MAIN, "HEAD")
            self.assertEqual(2, read_pulls.behind(root, root))

    def test_a_reading_goes_on_behind_the_page_and_a_failed_one_keeps_the_last(self):
        answers, clock = [{"sync": None, "bumps": [1]}, sync_pr.Refusal("no network"), {"sync": None, "bumps": []}], [0.0]
        gate, asked = threading.Event(), []

        def read(*where):
            asked.append(where)
            gate.wait(10)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        pulls = read_pulls.Pulls(read)

        def settled():
            for thread in threading.enumerate():
                if thread.name.endswith("(_ask)"):
                    thread.join(10)
            found, why = pulls.of("harness", "shop", "own/shop")
            self.assertLess(abs(time.time() - datetime.fromisoformat(found["at"]).timestamp()), 60)
            return {key: value for key, value in found.items() if key != "at"}, why
        with mock.patch.object(time, "monotonic", lambda: clock[0]):
            # Asked again before GitHub has answered, it starts no second reading.
            self.assertEqual([({}, "")] * 2, [pulls.of("harness", "shop", "own/shop") for _ in range(2)])
            gate.set()
            first = {"sync": None, "bumps": [1]}
            self.assertEqual((first, ""), settled())
            self.assertEqual(1, len(asked))
            for expected in ((first, "no network"), ({"sync": None, "bumps": []}, "")):
                clock[0] += read_pulls.PULLS_EVERY
                pulls.of("harness", "shop", "own/shop")
                self.assertEqual(expected, settled())
        self.assertEqual([("harness", "shop", "own/shop")] * 3, asked)


if __name__ == "__main__":
    unittest.main()
