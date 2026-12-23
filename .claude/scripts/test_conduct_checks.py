"""`conduct_checks.py`: a red check outside the change is run again, twice at most, and one inside it never.

GitHub is a stand-in that keeps every write; the run's files are real.
"""

import contextlib
import io
import json
import unittest
from unittest import mock

import conduct_board as cb
import conduct_checks as cc
from test_conduct_board import ADMIN, BACKEND, Workspace

HEAD, MOVED = "a" * 40, "b" * 40
CRASHED = "container mssql-1 exited (139) before it was healthy"
TIMEOUT = "Post https://api.github.com/x: net/http: TLS handshake timeout"


def log(*lines, job="tests"):
    return "".join(f"{job}\tRun it\t2026-12-23T14:19:04.5368665Z {line}\n" for line in lines)


class Checks(Workspace):
    def setUp(self):
        super().setUp()
        self.start(6, "--repos", f"{BACKEND},{ADMIN}")
        self.state, self.heads, self.verdict, self.writes = "OPEN", [HEAD], 1, []
        self.files = [("src/Orders/Order.cs", ""), ("docs/new.md", "docs/old.md")]
        self.runs, self.logs, self.broken = [], {}, set()
        self.trackers = [{"number": 9, "title": "Flaky tests tracker", "author": {"login": "o"}}]
        self.failed(100, "ci", CRASHED)
        for name, value in (("_gh", self.gh), ("_child", lambda argv, _cwd: (self.verdict, "tests\tfailure\n", ""))):
            patch = mock.patch.object(cc, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def failed(self, number, name, *lines, **fields):
        self.runs.append({"id": number, "name": name, "workflow_id": number, "event": "pull_request", "run_number": 1,
                          "run_attempt": 1, "status": "completed", "conclusion": "failure",
                          "path": f".github/workflows/{name}.yml", **fields})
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
        if argv[0] == "api":
            self.assertIn(f"head_sha={HEAD}", argv[1])
            return json.dumps({"total_count": len(self.runs), "workflow_runs": self.runs})
        if argv[:2] == ("run", "view"):
            self.assertEqual("--log-failed", argv[-1])
            return self.logs[int(argv[2])]
        if argv[:2] == ("issue", "list"):
            return json.dumps(self.trackers)
        self.writes.append(argv)
        if argv[:2] == ("run", "rerun"):
            if int(argv[2]) in self.broken:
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
            self.assertEqual((0, [f"rerun 100 ci, try {tried} of 2 at {HEAD}", f"tracker: {BACKEND}#9"]),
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
        for named in ("/home/runner/work/r/r/src/Orders/Order.cs(12,5): error CS1002",
                      r"D:\a\r\src\Orders\Order.cs:line 4",
                      "docs/old.md is linked and gone"):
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

    def test_a_log_that_does_not_read_and_a_listing_cut_short_rerun_nothing(self):
        self.logs[100] = "\n"
        self.refused("has no log of a failed job")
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

    def test_one_inside_the_change_or_with_no_log_is_a_nights(self):
        self.logs[100] = log("src/Orders/Order.cs(1,1): error")
        self.failed(200, "gate")
        lines = self.helper("read")[1].splitlines()
        self.assertEqual(["run 100 ci, attempt 1: a night's, its log names src/Orders/Order.cs, which the pull request "
                          "changes", "run 200 gate: a night's, run 200 has no log of a failed job"],
                         [line for line in lines if line.startswith("run ")])

    def test_a_check_the_night_could_not_read_is_read_here(self):
        self.verdict = 0
        self.assertEqual((0, f"PR #7 at {HEAD}: green, 0 of 2 reruns made"), self.helper("read"))
        self.verdict, self.runs = 1, []
        self.assertIn("no failed workflow run holds the red check", self.helper("read")[1])
        self.verdict = 3
        self.assertEqual(2, self.helper("read")[0])


if __name__ == "__main__":
    unittest.main()
