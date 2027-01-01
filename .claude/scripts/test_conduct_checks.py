"""`conduct_checks.py`: a red check outside the change is run again, twice at most, and one inside it never.

GitHub is a stand-in that keeps every write; the run's files are real.
"""

import contextlib
import io
import json
import os
import subprocess
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import conduct_board as cb
import conduct_checks as cc
import conduct_run
from review_helpers import BASH, GH_STUB
from test_conduct_board import ADMIN, BACKEND, Workspace, task_row
from test_pr_checks import REFUSAL, SHA, page
from test_pr_checks_rerun import DOWNLOAD, RED_TEST, RERUNS, Reruns, ended, red_run, step

HEAD, MOVED = "a" * 40, "b" * 40
CRASHED = "container mssql-1 exited (139) before it was healthy"
CANCELLED = "workflow-lint cancelled at `Install the tools`, https://x/1"
TIMEOUT = "Post https://api.github.com/x: net/http: TLS handshake timeout"


def log(*lines, job="tests"):
    return "".join(f"{job}\tRun it\t2026-12-23T14:19:04.5368665Z {line}\n" for line in lines)


class Checks(Workspace):
    def setUp(self):
        super().setUp()
        self.start(6, "--repos", f"{BACKEND},{ADMIN}")
        self.state, self.heads, self.verdict, self.writes = "OPEN", [HEAD], 1, []
        self.files = [("src/Orders/Order.cs", ""), ("docs/new.md", "docs/old.md")]
        self.runs, self.logs, self.broken, self.whole_broken = [], {}, set(), True
        self.trackers = [{"number": 9, "title": "Flaky tests tracker", "author": {"login": "o"}}]
        self.failed(100, "ci", CRASHED)
        self.steps, self.on_main, self.held = (0, f"{CANCELLED}\n", ""), {}, "ahead"
        self.names, self.judged = (0, "", ""), []
        for where, name, value in (
            (cc, "_gh", self.gh),
            (cc, "_child", self.child),
            (cc.issue_sibling, "_bash", self.judge_names)
        ):
            patch = mock.patch.object(where, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def child(self, argv, _cwd):
        return self.steps if argv[1] == "-c" else (self.verdict, "tests\tfailure\n", "")

    def judge_names(self, _script, *_args, stdin):
        self.judged.append(stdin.decode("utf-8"))
        return self.names

    def failed(self, number, name, *lines, **fields):
        self.runs.append({
            "id": number,
            "name": name,
            "workflow_id": number,
            "event": "pull_request",
            "run_number": 1,
            "run_attempt": 1,
            "status": "completed",
            "conclusion": "failure",
            "path": f".github/workflows/{name}.yml",
            **fields})
        self.logs[number] = log(*lines)

    def gh(self, repo, *argv):
        """GitHub: a rerun counts as an attempt and is red again by the next read."""
        self.assertEqual(BACKEND, repo.name)
        if argv[:2] == ("pr", "view"):
            if argv[-1] == "changedFiles":
                return json.dumps({"changedFiles": len(self.files)})
            head = self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]
            return json.dumps({"state": self.state, "headRefOid": head})
        if argv[0] == "api" and "--paginate" in argv:
            return "".join("\t".join(row) + "\n" for row in self.files)
        if argv[0] == "api" and "/commits?" in argv[1]:
            path = argv[1].partition("&path=")[2].partition("&")[0]
            return json.dumps([{"sha": MOVED, "commit": {"message": f"{self.on_main[path]}\n\nbody"}}]
                              if path in self.on_main else [])
        if argv[0] == "api" and "/compare/" in argv[1]:
            self.assertIn(f"{HEAD}...{MOVED}", argv[1])
            return json.dumps({"status": self.held})
        if argv[0] == "api":
            self.assertIn(f"head_sha={HEAD}", argv[1])
            return json.dumps({"total_count": len(self.runs), "workflow_runs": self.runs})
        if argv[:2] == ("run", "view"):
            self.assertEqual("--log-failed", argv[-1])
            if self.logs[int(argv[2])] is None:
                with mock.patch.object(conduct_run, "path_which", lambda _: "gh"), \
                        mock.patch.object(conduct_run, "_child", lambda *_: (1, "", "log not found: 160327358490\n")):
                    return conduct_run._gh(repo, *argv)
            return self.logs[int(argv[2])]
        if argv[:2] == ("issue", "list"):
            return json.dumps(self.trackers)
        self.writes.append(argv)
        if argv[:2] == ("run", "rerun"):
            if int(argv[2]) in self.broken and (argv[-1] == "--failed" or self.whole_broken):
                raise cc.Refusal("gh run rerun exited 1: no network")
            next(run for run in self.runs if run["id"] == int(argv[2]))["run_attempt"] += 1
        return ""

    def helper(self, command, *options):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cc.main([command, f"{BACKEND}#7", "--run", self.run_name, *options])
        return code, (err if code else out).getvalue().strip()

    def rerun(self, *causes):
        source = self.put(self.run_dir / "causes.txt", "\n".join(causes or (f"100 {CRASHED}",)) + "\n")
        return self.helper("rerun", "--from", str(source))

    def reran(self):
        return [argv[2] for argv in self.writes if argv[:2] == ("run", "rerun")]

    def refused(self, said, *causes):
        code, line = self.rerun(*causes)
        self.assertEqual(2, code, line)
        self.assertIn(said, line)
        self.assertEqual([], self.writes)


class ARerun(Checks):
    def test_a_red_check_outside_the_change_is_rerun_twice_and_not_a_third_time(self):
        for tried in (1, 2):
            code, said = self.rerun()
            self.assertEqual(
                (0, [f"rerun 100 ci, try {tried} of 2 at {HEAD}", f"tracker: {BACKEND}#9"]),
                (code, said.splitlines()))
        self.assertEqual(["100", "100"], self.reran())
        code, said = self.rerun()
        self.assertEqual(2, code)
        self.assertIn("run 100 was rerun 2 times already", said)
        # Its own count holds too, where a new run of the workflow starts GitHub's again.
        self.runs[0]["run_attempt"] = 1
        code, said = self.rerun()
        self.assertEqual(2, code)
        self.assertIn("was rerun 2 times already", said)
        self.assertEqual(["100", "100"], self.reran())
        self.assertEqual(("run", "rerun", "100", "--repo", f"o/{BACKEND}", "--failed"), self.writes[0])

    def test_github_s_own_count_holds_a_run_rerun_by_hand(self):
        self.runs[0]["run_attempt"] = 3
        self.refused("run 100 was rerun 2 times already")

    def test_a_red_check_inside_the_change_is_never_rerun(self):
        for named in (
            "/home/runner/work/r/r/src/Orders/Order.cs(12,5): error CS1002",
            r"D:\a\r\src\Orders\Order.cs:line 4",
            "docs/old.md is linked and gone"
        ):
            with self.subTest(named=named):
                self.logs[100] = log(CRASHED, named)
                self.refused("run 100 is a night's to fix: its log names ")
        self.logs[100] = log(CRASHED, "src/Orders/Order.csproj was restored, docs/new.mdx too")
        self.files.append((".github/workflows/ci.yml", ""))
        self.refused("the pull request changes its workflow, .github/workflows/ci.yml")
        self.files.pop()
        self.assertEqual(0, self.rerun()[0], "a longer name is another file's")

    def test_one_red_check_inside_the_change_holds_back_the_others(self):
        self.failed(200, "gate", TIMEOUT, "src/Orders/Order.cs is too long")
        self.refused("run 200 is a night's to fix", f"100 {CRASHED}", f"200 {TIMEOUT}")

    def test_two_red_checks_are_one_try_and_one_record_on_the_tracker(self):
        self.failed(200, "gate", TIMEOUT)
        code, said = self.rerun(f"100 {CRASHED}", f"200 {TIMEOUT}")
        self.assertEqual(0, code, said)
        self.assertEqual(["100", "200"], self.reran())
        comment = self.writes[-1]
        self.assertEqual(("issue", "comment", "9", "--repo", f"o/{BACKEND}", "--body"), comment[:-1])
        self.assertIn("Rerun 1 of 2 for pull request #7 at aaaaaaa", comment[-1])
        for number, cause in ((100, CRASHED), (200, TIMEOUT)):
            self.assertIn(f"https://github.com/o/{BACKEND}/actions/runs/{number}: `{cause}`", comment[-1])
        self.main("stop", "--run", self.run_name)
        report = (cb.report(self.run_dir)).read_text(encoding="utf-8")
        self.assertIn("## Failed checks run again", report)
        self.assertIn(f"{BACKEND} PR #7 at aaaaaaa, try 1: ci, run 100: {CRASHED}; gate, run 200: {TIMEOUT}", report)

    def test_a_comment_naming_a_private_target_or_never_judged_is_not_posted_and_the_rerun_stands(self):
        for code in (5, 3):
            with self.subTest(code=code):
                self.writes, self.names = [], (code, "", "refused: the text names one")
                done, said = self.rerun()
                self.assertEqual(0, done, said)
                self.assertIn("tracker: not commented on, refused: the text names one", said)
                self.assertEqual([("run", "rerun")], [argv[:2] for argv in self.writes])

    def test_the_text_judged_for_a_private_targets_name_is_the_text_posted(self):
        self.assertEqual(0, self.rerun()[0])
        self.assertEqual([self.writes[-1][-1]], self.judged)

    def test_every_red_run_is_answered_for_by_a_line_of_its_own_log(self):
        self.failed(200, "gate", TIMEOUT)
        self.refused("the failed runs of PR #7 are 100, 200, and the file names 100")
        self.refused("the log of run 200 holds no such line", f"100 {CRASHED}", f"200 {CRASHED}")
        self.refused("is not a run's id and a line of its log", "100 exited")
        self.refused("is not a run's id and a line of its log", CRASHED)

    def test_a_head_that_moved_a_closed_pull_request_and_a_run_still_going_are_refused(self):
        self.heads = [HEAD, MOVED]
        self.refused(f"PR #7 moved from {HEAD}")
        self.heads, self.state = [HEAD], "MERGED"
        self.refused("PR #7 is MERGED, not open")
        self.state = "OPEN"
        self.failed(200, "gate", status="in_progress", conclusion=None)
        self.refused("run 200 of PR #7 has not ended")

    def test_a_run_a_newer_one_replaced_is_no_red_check(self):
        self.runs[0]["run_number"] = 2
        self.failed(90, "ci", "src/Orders/Order.cs", workflow_id=100)
        self.assertEqual(0, self.rerun()[0])
        self.assertEqual(["100"], self.reran())

    def cancelled(self):
        self.runs, self.logs = [], {}
        self.failed(100, "ci", conclusion="cancelled")
        self.logs[100] = "\n"

    def test_a_job_cancelled_at_a_step_of_the_runners_is_rerun_by_what_its_steps_say(self):
        self.cancelled()
        self.refused("the log of run 100 holds no such line", f"100 {CRASHED}")
        code, said = self.rerun("100 workflow-lint cancelled at `Install the tools`")
        self.assertEqual((0, f"rerun 100 ci, try 1 of 2 at {HEAD}"), (code, said.splitlines()[0]))
        # GitHub reruns a run cancelled whole, with no failed job, only whole.
        self.writes, self.broken, self.whole_broken = [], {100}, False
        self.assertEqual(0, self.rerun("100 workflow-lint cancelled at `Install the tools`")[0])
        self.assertEqual(
            [
                ("run", "rerun", "100", "--repo", f"o/{BACKEND}", "--failed"),
                ("run", "rerun", "100", "--repo", f"o/{BACKEND}")],
            self.writes[:2])

    def test_a_job_whose_log_never_reached_github_is_judged_by_its_steps(self):
        self.logs[100] = None
        self.steps = 0, "gates abandoned at `Post the verdict`, https://x/1\n", ""
        self.assertEqual(
            "run 100 ci, attempt 1: rerun: gates abandoned at `Post the verdict`, https://x/1",
            self.helper("read")[1].splitlines()[1])
        self.assertEqual(0, self.rerun("100 gates abandoned at `Post the verdict`")[0])
        self.assertEqual(["100"], self.reran())
        self.writes = []
        self.steps = 1, "", "the red is the change's to answer: unit is failure at a step of its own\n"
        self.refused("run 100 is a night's to fix: unit is failure at a step of its own", f"100 {CRASHED}")

    def test_a_cancelled_job_main_has_mended_or_the_change_broke_is_never_rerun(self):
        self.cancelled()
        quoted = "100 workflow-lint cancelled at `Install the tools`"
        self.on_main = {".github/workflows/ci.yml": "ci: cache the tools"}
        self.refused("run 100 needs main, and no rerun helps: bbbbbbbbb ci: cache the tools changed", quoted)
        self.steps = 1, "", "the red is the change's to answer: unit is failure at a step of its own\n"
        self.refused("run 100 is a night's to fix: unit is failure at a step of its own", quoted)
        self.steps = 3, "", "cannot read the jobs of run 100\n"
        self.refused("the steps of run 100 did not read, exit 3", quoted)

    def test_a_log_that_does_not_read_and_a_listing_cut_short_rerun_nothing(self):
        with mock.patch.object(cc, "_log", side_effect=cc.Refusal("gh run view exited 1")):
            self.refused("gh run view exited 1")
        self.logs[100] = log(CRASHED)
        with mock.patch.object(cc, "_runs", side_effect=cc.Refusal("did not arrive whole")):
            self.refused("did not arrive whole")
        self.files = []
        self.refused("lists 0 of its 0 files")

    def test_a_rerun_whose_answer_was_lost_spends_its_try(self):
        self.broken = {100}
        code, said = self.rerun()
        self.assertEqual((2, "refused: not rerun, 100: gh run rerun exited 1: no network"), (code, said))
        self.assertEqual([(1, [])], [(each["try"], each["runs"]) for each in cc.reruns()])

    def test_a_repository_with_no_tracker_of_its_owners_is_said(self):
        self.trackers[0]["author"]["login"] = "stranger"
        self.assertIn("tracker: none open there", self.rerun()[1])
        self.assertEqual(1, len(self.writes))

    def test_status_tells_a_hand_back_by_its_rerun_and_counts_its_wait_from_the_end(self):
        # `conduct_board.py` said on 2026-12-25 that a hand-back had stood 50 minutes while its checks ran again.
        ago = lambda minutes: (cb.now() - timedelta(minutes=minutes)).isoformat()  # noqa: E731
        night = self.parent / BACKEND / "artifacts" / "dispatch" / "20200101-000000"
        self.tasks(BACKEND, task_row(8, "OWNER"))
        self.put(night / "report.md", "ended")
        self.put(
            night / "state.json",
            json.dumps({"groups": {"A1": {
                "status": "returned",
                "closed_from": "handed-back",
                "keys": ["#8"],
                "issues": [8],
                "launched": ago(90),
                "reason": "checks: ci",
                "pr": 7}}}))
        self.put(night / "A1.session.json", json.dumps({"ended": ago(50)}))
        github = mock.patch("sync_pr.run", lambda argv, timeout: (0, json.dumps(self.runs[0]), ""))
        github.start()
        self.addCleanup(github.stop)

        def told():
            code, out = self.main("status", "--run", self.run_name)[:2]
            self.assertEqual(0, code, out)
            return [line for line in out.splitlines() if line.startswith(("unasked ", "rerun "))]
        self.assertEqual([f"unasked {BACKEND}#8: checks: ci; late, 50 min with no answer"], told())
        self.assertEqual(0, self.rerun()[0])
        self.runs[0]["status"] = "in_progress"
        self.assertEqual(
            [f"rerun {BACKEND}#8: checks: ci; its checks run again, try 1 of 2: nothing to do until they end"],
            told())
        for minutes, late in ((5, ""), (31, "; late, 31 min with no answer")):
            self.runs[0].update(status="completed", updated_at=ago(minutes))
            with self.subTest(minutes):
                self.assertEqual([f"unasked {BACKEND}#8: checks: ci{late}"], told())

    def test_only_the_session_that_holds_a_running_run_reruns(self):
        cb.save(self.run_dir, "lock.json", {"pid": 11, "started": 1.0})
        self.refused("does not hold the run")
        cb.save(self.run_dir, "lock.json", {"pid": 10, "started": 1000.0})
        self.main("stop", "--run", self.run_name)
        self.refused("the run is stopped")


class ARead(Checks):
    def test_a_red_check_is_shown_with_the_end_of_each_failed_jobs_log(self):
        self.logs[100] = log(*(f"line {n}" for n in range(30)), CRASHED) + log("exit code 1", job="slices")
        code, said = self.helper("read")
        self.assertEqual(0, code, said)
        lines = said.splitlines()
        self.assertEqual(f"PR #7 at {HEAD}: red, 0 of 2 reruns made", lines[0])
        self.assertEqual("run 100 ci, attempt 1: nothing ties it to the change; its log ends:", lines[1])
        self.assertEqual(["  tests", f"  | {CRASHED}", "  slices", "  | exit code 1"], [lines[2], *lines[-3:]])
        self.assertNotIn("  | line 10", lines)
        self.assertEqual([], self.writes)

    def test_a_colour_in_the_log_is_dropped_as_gh_writes_it_and_as_the_runner_did(self):
        # `gh run view` prints an escape character as `^[`, so a path in colour was not seen to be the change's.
        for escape in ("^[", "\x1b"):
            with self.subTest(escape=escape):
                coloured = f"{escape}[1;31msrc/Orders/{escape}[0mOrder.cs(1,1): error for ^[[0-9]m{escape}[K"
                self.logs[100] = log(coloured)
                said = self.helper("read")[1].splitlines()
                self.assertIn("its log names src/Orders/Order.cs", said[1])
                self.assertEqual("  | src/Orders/Order.cs(1,1): error for ^[[0-9]m", said[-1])

    def test_one_inside_the_change_or_with_no_log_is_a_nights(self):
        self.logs[100] = log("src/Orders/Order.cs(1,1): error")
        self.failed(200, "gate")
        self.steps = 1, "", "the red is the change's to answer: unit is failure at a step of its own\n"
        lines = self.helper("read")[1].splitlines()
        self.assertEqual(
            [
                "run 100 ci, attempt 1: a night's, its log names src/Orders/Order.cs, which the pull request "
                "changes",
                "run 200 gate, attempt 1: a night's, unit is failure at a step of its own"],
            [line for line in lines if line.startswith("run ")])

    def test_a_cancelled_job_says_whether_a_rerun_helps_or_main_is_needed(self):
        self.logs[100] = ""
        self.runs[0].update(
            conclusion="cancelled",
            referenced_workflows=[
                {"path": f"o/{BACKEND}/.github/workflows/lint.yml@refs/heads/main"},
                {"path": "o/other/x.yml@v1"}])

        def said():
            code, text = self.helper("read")
            self.assertEqual(0, code, text)
            return text.splitlines()[1]
        self.assertEqual(f"run 100 ci, attempt 1: rerun: {CANCELLED}", said())
        self.on_main = {".github/workflows/lint.yml": "ci: cache the tools"}
        self.assertEqual(
            f"run 100 ci, attempt 1: needs main: {MOVED[:9]} ci: cache the tools changed "
            ".github/workflows/lint.yml",
            said())
        self.held = "behind"
        self.assertEqual(f"run 100 ci, attempt 1: rerun: {CANCELLED}", said(), "the head holds that commit")
        self.assertEqual([], self.writes)

    def test_a_check_the_night_could_not_read_is_read_here(self):
        self.verdict = 0
        self.assertEqual((0, f"PR #7 at {HEAD}: green, 0 of 2 reruns made"), self.helper("read"))
        self.verdict, self.runs = 1, []
        self.assertIn("no failed workflow run holds the red check", self.helper("read")[1])
        self.verdict = 3
        self.assertEqual(2, self.helper("read")[0])


class TheJudge(Reruns):
    """`JUDGE` itself, over a stub `gh`: one run is judged by its own steps, whatever another run of the head did."""

    def judge(self, number, scripts=cc.SCRIPTS):
        env = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "STUB_DIR": self.bin.as_posix(),
            "STUB_CALLS": self.calls.as_posix(),
            "STUB_SHA": SHA,
            "STUB_REFUSAL": REFUSAL,
            "GH_READ_PAUSES": ""}
        r = subprocess.run(
            [BASH, "-c", cc.JUDGE, "judge", scripts.as_posix(), "acme/widgets", "7", SHA, str(number)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=self.repo)
        return r.returncode, r.stdout.strip(), r.stderr

    def test_a_cancelled_download_is_the_runners_and_a_failed_test_the_changes(self):
        other = {**red_run(), "id": 2, "workflow_id": 2}
        self.rerun({1: [DOWNLOAD], 2: [RED_TEST]}, runs=[red_run(conclusion="cancelled"), other], flag="--watch")
        code, out, err = self.judge(1)
        self.assertEqual(0, code, err)
        self.assertIn("workflow-lint cancelled at `Install the tools`, https://", out)
        code, out, err = self.judge(2)
        self.assertEqual((1, ""), (code, out))
        self.assertIn("the red is the change's to answer: unit is failure at a step of its own", err)

    def test_a_job_its_runner_abandoned_is_the_runners_and_one_with_a_failed_step_or_an_end_is_not(self):
        # As GitHub records a runner that went to sleep: the step it was at has no end, and what follows never began.
        begun = [{**step(name), "completed_at": "2026-12-25T22:41:35Z"} for name in ("Set up job", "Run the suite")]
        left = [
            {**step("Say how it went", None), "status": "in_progress", "completed_at": None},
            {**step("Post Run actions/checkout@34e1", None), "status": "pending", "completed_at": None}]
        failed = {**begun[1], "conclusion": "failure"}
        for name, steps, said in (
            ("abandoned", begun + left, "gates abandoned at `Say how it went`, https://"),
            ("a step of its own failed", [begun[0], failed, *left], None),
            ("every step ended", begun, None)
        ):
            with self.subTest(name):
                self.rerun([ended("gates", "failure", steps)], flag="--watch")
                code, out, err = self.judge(1)
                self.assertEqual(0 if said else 1, code, err)
                self.assertIn(said or "gates is failure at a step of its own", out if said else err)
        self.rerun([ended("gates", "failure", begun + left), RED_TEST], flag="--watch")
        self.assertEqual(1, self.judge(1)[0], "another job of the run failed at a step of its own")

    def test_a_first_cut_at_the_time_limit_is_the_runners_and_a_second_on_the_head_the_changes(self):
        # By the payload's library and a stub that knows these reads, since this root's copies are a sync behind.
        (self.bin / "gh").write_text(
            GH_STUB + """case "$1 $2" in
  *"/check-runs/"*"/annotations"*) echo '[{"message": "The job has exceeded the maximum execution time of 45m0s"}]'
    exit ;;
  *"/actions/runs/"*"/jobs?filter=all"*) id="${2#*/actions/runs/}"; cat "$STUB_DIR/ALL.${id%%/*}.json"; exit ;;
esac
""" + RERUNS.removeprefix(GH_STUB),
            encoding="utf-8",
            newline="\n")
        payload = Path(cc.__file__).resolve().parents[2] / "payload" / ".claude" / "scripts"
        cut = {**ended("build", steps=[step("Set up job"), step("Build", "cancelled")], job_id=200), "run_attempt": 1}
        other = {**red_run(), "id": 2, "workflow_id": 2}
        self.rerun({1: [cut], 2: [RED_TEST]}, runs=[red_run(conclusion="cancelled"), other], flag="--watch")
        code, out, err = self.judge(1, payload)
        self.assertEqual(0, code, err)
        self.assertIn("build cut off at its time limit in `Build`, https://", out)
        self.put("ALL.2", page("jobs", [{**cut, "name": "e2e", "id": 199}]))
        runs = [red_run(conclusion="cancelled"), {**other, "run_attempt": 2, "conclusion": "success"}]
        self.rerun({1: [cut], 2: [DOWNLOAD]}, runs=runs, flag="--watch")
        code, out, err = self.judge(1, payload)
        self.assertEqual((1, ""), (code, out))
        self.assertIn("build is cut off at its time limit, the second cut on this head after e2e", err)


if __name__ == "__main__":
    unittest.main()
