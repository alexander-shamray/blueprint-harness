"""The watch files an outage once, closes it on a job taken, and never names a private target."""

import contextlib
import importlib.util
import io
import json
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKFLOW = HERE.parents[1] / ".github" / "workflows" / "runner-watch.yml"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


watch = _load("runner_watch", "runner_watch.py")
NOW = 1_800_000_000


def stamp(ago: float) -> str:
    return datetime.fromtimestamp(NOW - ago, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def job(number: int, status: str, ago: float, steps: tuple = (), label: str = watch.LABEL) -> dict:
    return {
        "id": number,
        "status": status,
        "created_at": stamp(ago),
        "started_at": stamp(ago),
        "steps": list(steps),
        "labels": ["self-hosted", label]}


def entry(name: str, runner: bool = True) -> dict:
    return {"repo": f"acme/{name}", "checks": ["c"], "config": {"repo": f"acme/{name}"}, "runner": runner}


class WatchTest(unittest.TestCase):
    def run_watch(
        self,
        looks: list[list[dict]],
        recent: list[dict] = (),
        issues: list[dict] = (),
        targets: list[dict] | None = None,
        fail: str = "",
        environ: dict | None = None,
        public: bool = False
    ):
        """`looks` is what each pass over the unfinished runs finds; the last is found by every later pass."""
        calls: list[tuple] = []
        looks = list(looks)

        def gh(args, token, text=None):
            calls.append((args, token, text))
            line = " ".join(args)
            if fail and fail in line:
                raise watch.Failed("gh api exited 1")
            if args[:2] == ["issue", "list"]:
                return json.dumps(list(issues))
            if args[0] == "issue":
                return ""
            if "/actions/" not in line:
                return json.dumps({"private": not public})
            if "/jobs?" in line:
                if "/runs/9/" in line:
                    return json.dumps({"jobs": list(recent)})
                return json.dumps({"jobs": looks.pop(0) if len(looks) > 1 else looks[0]})
            if "status=" in line:
                return json.dumps({"workflow_runs": [{"id": 1}]})
            # The run holding `recent` is the oldest listed, after a full page no run of which has moved since the issue.
            page = [{"id": 8, "updated_at": stamp(90000)}] * 100 if "&page=1&" in line else [
                {"id": 9, "updated_at": stamp(60)}]
            return json.dumps({"workflow_runs": page})

        full = {
            "GITHUB_ACTIONS": "true",
            "TARGETS_TOKEN": "reader",
            "GH_TOKEN": "writer",
            "RUN_URL": "https://run/1",
            "PRIVATE_TARGETS": json.dumps([entry("secret-shop")] if targets is None else targets),
            **(environ or {})}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = watch.main(environ=full, gh=gh, sleep=lambda s: None, clock=lambda: NOW)
        writes = [call for call in calls if call[0][0] == "issue" and call[0][1] != "list"]
        return code, writes, calls, out.getvalue()

    def issue(self, ago: float = 7200, login: str = watch.AUTHOR) -> dict:
        return {"number": 7, "title": watch.title(1), "author": {"login": login}, "createdAt": stamp(ago)}

    STRANDED = [job(1, "queued", 5400), job(2, "queued", 60)]

    def test_a_job_queued_past_the_limit_with_none_running_is_filed_and_names_no_target(self) -> None:
        code, writes, calls, out = self.run_watch([self.STRANDED])
        self.assertEqual((0, 1), (code, len(writes)), out)
        args, token, text = writes[0]
        self.assertEqual(["issue", "create", "--title", "No runner is taking the jobs of private target 1"], args[:4])
        self.assertIn("1 job(s) of private target 1 have queued for its self-hosted runner for up to 1 h 30 min", text)
        self.assertEqual("writer", token)
        # The target's token reads the target and the workflow's own writes here, never the other way round.
        self.assertEqual({"reader"}, {call[1] for call in calls if call[0][0] == "api"})
        masked = "\n".join(line for line in out.splitlines() if not line.startswith("::add-mask::"))
        self.assertNotIn("secret-shop", " ".join(args) + text + masked)

    def test_a_short_wait_a_busy_runner_another_label_or_one_look_alone_files_nothing(self) -> None:
        for looks in (
            [[job(1, "queued", 3000)]],
            [[*self.STRANDED, job(3, "in_progress", 9000, ("s",))]],
            [[job(1, "queued", 5400, label="other")]],
            # The runner was between two jobs of a backlog at the first look.
            [self.STRANDED, [*self.STRANDED, job(3, "in_progress", 5, ("s",))]],
            [self.STRANDED, []]
        ):
            with self.subTest(looks=looks):
                code, writes, _, out = self.run_watch(looks)
                self.assertEqual((0, []), (code, writes), out)

    def test_an_outage_already_filed_is_not_filed_again_but_a_strangers_issue_silences_nothing(self) -> None:
        self.assertEqual([], self.run_watch([self.STRANDED], issues=[self.issue()])[1])
        self.assertEqual("create", self.run_watch([self.STRANDED], issues=[self.issue(login="stranger")])[1][0][0][1])

    def test_the_issue_closes_only_on_a_job_begun_since_it_was_filed(self) -> None:
        code, writes, calls, out = self.run_watch(
            [[]],
            recent=[job(4, "completed", 600, ("s",))],
            issues=[self.issue()])
        self.assertEqual((0, ["issue", "close", "7"]), (code, writes[0][0][:3]), out)
        self.assertIn("created=%3E%3D", " ".join(" ".join(call[0]) for call in calls))
        self.assertFalse([call for call in calls if "/runs/8/" in " ".join(call[0])], "an unmoved run is not read")
        # One running now, whose run may be older than any listed, is the runner back as well.
        running = [job(5, "in_progress", 60, ("s",))]
        self.assertEqual("close", self.run_watch([running], issues=[self.issue()])[1][0][0][1])
        # A cancelled job carries a start too, so an emptied queue alone is no runner back.
        for recent in ([], [job(4, "completed", 600)], [job(4, "completed", 9000, ("s",))]):
            with self.subTest(recent=recent):
                self.assertEqual([], self.run_watch([[]], recent=recent, issues=[self.issue()])[1])

    def test_a_target_that_is_no_longer_private_is_filed_once_unnamed_and_its_queue_is_not_judged(self) -> None:
        code, writes, calls, out = self.run_watch([self.STRANDED], public=True)
        self.assertEqual((0, 1), (code, len(writes)), out)
        args, token, text = writes[0]
        self.assertEqual(["issue", "create", "--title", watch.opened_title(1)], args[:4])
        self.assertIn("high", args)
        self.assertEqual("writer", token)
        self.assertIn("ci-runner.py off", text)
        self.assertFalse([call for call in calls if "/actions/" in " ".join(call[0])])
        masked = "\n".join(line for line in out.splitlines() if not line.startswith("::add-mask::"))
        self.assertNotIn("secret-shop", " ".join(args) + text + masked)
        opened = {**self.issue(), "number": 8, "title": watch.opened_title(1)}
        self.assertEqual([], self.run_watch([self.STRANDED], public=True, issues=[opened])[1])

    def test_a_target_private_again_closes_that_issue_and_is_judged_as_before(self) -> None:
        opened = {**self.issue(), "number": 8, "title": watch.opened_title(1)}
        writes = self.run_watch([self.STRANDED], issues=[opened])[1]
        self.assertEqual([["issue", "close", "8"], ["issue", "create", "--title"]], [call[0][:3] for call in writes])

    def test_only_a_target_with_a_runner_is_read_and_each_keeps_its_place_in_the_list(self) -> None:
        _, writes, calls, _ = self.run_watch(
            [self.STRANDED],
            targets=[entry("secret-till", False), entry("secret-shop")])
        self.assertIn(watch.title(2), writes[0][0])
        self.assertFalse([call for call in calls if "secret-till" in " ".join(call[0])])

    def test_a_target_that_cannot_be_read_is_red_unnamed_and_leaves_the_next_judged(self) -> None:
        code, writes, _, out = self.run_watch(
            [self.STRANDED],
            targets=[entry("secret-till"), entry("secret-shop")],
            fail="secret-till")
        self.assertEqual((1, 1), (code, len(writes)))
        self.assertIn("::error::private target 1: gh api exited 1, so its runner was not judged", out)

    def test_no_token_is_a_notice_and_no_list_is_red(self) -> None:
        code, _, calls, out = self.run_watch([[]], environ={"TARGETS_TOKEN": ""})
        self.assertEqual((0, []), (code, calls))
        self.assertIn("::notice::", out)
        self.assertEqual(1, self.run_watch([[]], environ={"PRIVATE_TARGETS": ""})[0])


class AgreementTest(unittest.TestCase):
    def test_the_label_is_the_one_the_switch_sets(self) -> None:
        self.assertEqual(_load("ci_runner_label", "ci-runner.py").LABEL, watch.LABEL)

    def test_the_workflow_is_scheduled_on_githubs_runner_and_hands_the_script_what_it_reads(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^    - cron: ")
        # On the runner's own label it would queue behind the outage it is to report.
        self.assertEqual(["ubuntu-latest"], re.findall(r"(?m)^    runs-on: (.+)$", text))
        self.assertIn("          TARGETS_TOKEN: ${{ secrets.HARNESS_SYNC_TOKEN }}\n", text)
        self.assertIn("    environment: harness-sync\n", text)
        self.assertLess(text.index("private-mask"), text.index("runner_watch.py"))


if __name__ == "__main__":
    unittest.main()
