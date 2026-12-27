"""pr-checks.sh: a pull request's checks read from the Actions jobs, the one reading every wait and gate takes.

The stub `gh` refuses check runs and `gh pr checks` as a private repository refuses a fine-grained token, so every
case is that target's, read from the runs, jobs and statuses alone, unless it puts a `CHECKS` answer.
"""

import json
import os
import subprocess
import unittest
from pathlib import Path

from review_helpers import BASH, GH_STUB, SCRIPTS, code_lines, setUpModule, temp_root  # noqa: F401

HELPER = SCRIPTS / "pr-checks.sh"
SHA = "c" * 40
REFUSAL = "Resource not accessible by personal access token"

# The runs listing is counted, so a watch can be answered differently on its second pass: `RUNS.<pass>.json` where
# it exists, `RUNS.json` otherwise, and a run's jobs likewise. `FAIL.<read>` holds how many of that read's next calls
# the network drops, so a read can fail and then answer.
STUB = GH_STUB + """echo "$*" >> "$STUB_CALLS"
dropped() {
  [ -e "$STUB_DIR/FAIL.$1" ] || return 0
  local left; read -r left < "$STUB_DIR/FAIL.$1"
  [ "$left" -gt 0 ] || return 0
  echo $((left - 1)) > "$STUB_DIR/FAIL.$1"; echo "net/http: TLS handshake timeout" >&2; exit 1
}
case "$1 $2" in
  "repo view") dropped repo; printf '%s' "${STUB_OWNER-acme/widgets}"; exit "${STUB_OWNER_EXIT:-0}" ;;
  "pr view")
    case "$*" in *mergeable*) dropped merge; esac
    case "$*" in *mergeable*) printf '%s' "${STUB_MERGE-MERGEABLE CLEAN}"; exit "${STUB_MERGE_EXIT:-0}" ;; esac
    dropped head; printf '%s' "${STUB_HEAD-$STUB_SHA}"; exit "${STUB_HEAD_EXIT:-0}" ;;
  "pr checks") echo "GraphQL: $STUB_REFUSAL" >&2; exit 1 ;;
  "api repos/"*"/check-runs"*)
    dropped checks
    if [ -e "$STUB_DIR/CHECKS.json" ]; then cat "$STUB_DIR/CHECKS.json"; exit 0; fi
    [ -z "${STUB_CHECKS_ERROR-}" ] || { echo "$STUB_CHECKS_ERROR" >&2; exit 1; }
    echo "gh: $STUB_REFUSAL (HTTP 403)" >&2; exit 1 ;;
  "api repos/"*"/actions/runs/"*"/jobs"*)
    dropped jobs
    id="${2#*/actions/runs/}"; id="${id%%/*}"
    at="$STUB_DIR/JOBS.$id.pass$(cat "$STUB_DIR/passes").json"; [ -e "$at" ] || at="$STUB_DIR/JOBS.$id.json"
    cat "$at"; exit "${STUB_JOBS_EXIT:-0}" ;;
  "api repos/"*"/actions/runs?"*)
    dropped runs
    pass=$(( $(cat "$STUB_DIR/passes" 2> /dev/null || echo 0) + 1 )); echo "$pass" > "$STUB_DIR/passes"
    if [ -e "$STUB_DIR/RUNS.$pass.json" ]; then cat "$STUB_DIR/RUNS.$pass.json"; else cat "$STUB_DIR/RUNS.json"; fi
    exit "${STUB_RUNS_EXIT:-0}" ;;
  "api repos/"*"/status"*) dropped status; cat "$STUB_DIR/STATUS.json"; exit "${STUB_STATUS_EXIT:-0}" ;;
esac
echo "unexpected gh call: $*" >&2; exit 9
"""


def run(
    run_id=1,
    workflow=10,
    event="pull_request",
    number=1,
    status="completed",
    conclusion="success",
    name="Gates",
    head="acme/widgets"
):
    return {
        "id": run_id,
        "workflow_id": workflow,
        "event": event,
        "run_number": number,
        "status": status,
        "conclusion": conclusion,
        "name": name,
        "head_repository": head and {"full_name": head}}


def job(name="harness-drift", status="completed", conclusion="success", job_id=100, completed_at=None):
    return {"id": job_id, "name": name, "status": status, "conclusion": conclusion, "completed_at": completed_at}


# What GitHub answered on 2026-12-14 for blueprint-backend's run 49251992665 and its job `changes`, and still answers
# for that run's first attempt: the run completed at 14:25 (+05:00) and the job was left `in_progress` for good.
RECORDED_RUN = {
    "id": 49251992665,
    "workflow_id": 328463087,
    "event": "pull_request",
    "run_number": 6745,
    "name": "CI",
    "status": "completed",
    "conclusion": "success",
    "head_repository": {"full_name": "acme/widgets"}}
RECORDED_JOB = {
    "id": 151524286499,
    "run_id": 49251992665,
    "run_attempt": 1,
    "name": "changes",
    "status": "in_progress",
    "conclusion": "success",
    "created_at": "2026-12-14T09:14:26Z",
    "started_at": "2026-12-14T09:14:29Z",
    "completed_at": "2026-12-14T09:14:36Z"}


def check_run(
    name="CodeQL",
    status="completed",
    conclusion="success",
    app="github-advanced-security",
    run_id=900,
    started="2026-12-14T09:00:00Z",
    completed_at="2026-12-14T09:01:00Z"
):
    return {
        "id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "started_at": started,
        "completed_at": completed_at,
        "app": {"slug": app}}


def page(key, rows, total=None):
    return {"total_count": len(rows) if total is None else total, key: rows}


class StubbedChecks(unittest.TestCase):

    def setUp(self):
        self.bin = Path(temp_root(self))
        stub = self.bin / "gh"
        stub.write_text(STUB, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
        self.calls = self.bin / "calls"

    def put(self, name, body):
        text = body if isinstance(body, str) else json.dumps(body)
        (self.bin / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")

    def checks(self, *args, runs=None, jobs=None, statuses=(), cwd=None, **more):
        """Run the helper on one pull request. `runs` is one page of runs, `jobs` maps a run id to its jobs."""
        if runs is None:
            runs = [run()]
        if isinstance(runs, list):
            runs = page("workflow_runs", runs)
        self.put("RUNS", runs)
        for run_id, rows in ({1: [job()]} if jobs is None else jobs).items():
            self.put(f"JOBS.{run_id}", rows if isinstance(rows, (dict, str)) else page("jobs", rows))
        self.put("STATUS", {"statuses": list(statuses)})
        env = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "STUB_DIR": self.bin.as_posix(),
            "STUB_CALLS": self.calls.as_posix(),
            "STUB_SHA": SHA,
            "STUB_REFUSAL": REFUSAL,
            "PR_CHECKS_INTERVAL_SECONDS": "0",
            "PR_CHECKS_REREAD_SECONDS": "0",
            # One try a read: the tries after it are test_step6_reads.py's.
            "GH_READ_PAUSES": "",
            **more}
        return subprocess.run(
            [BASH, str(HELPER), "7", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=cwd)

    def rows(self, result):
        return [tuple(line.split("\t")) for line in result.stdout.splitlines()]

    def called(self):
        return self.calls.read_text(encoding="utf-8")

    def passes(self):
        return int((self.bin / "passes").read_text(encoding="utf-8"))


class TheChecksComeFromTheJobs(StubbedChecks):

    def test_every_job_settled_green_exits_zero_and_names_each(self):
        r = self.checks(jobs={1: [job("harness-drift"), job("commit-gate"), job("main-red", conclusion="skipped")]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(
            [("commit-gate", "success"), ("harness-drift", "success"), ("main-red", "skipped")],
            self.rows(r))

    def test_a_token_refused_the_check_runs_is_answered_from_the_jobs(self):
        # A private target's: the one read of check runs is for other apps' alone, and its refusal costs nothing.
        r = self.checks()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("check-runs", self.called())
        self.assertNotIn("pr checks", self.called())
        self.assertNotIn(REFUSAL, r.stderr)

    def test_the_stub_refuses_what_a_private_target_refuses(self):
        # The fixture's own premise, so the case above cannot pass on a stub that would have answered.
        env = {**os.environ, "STUB_CALLS": self.calls.as_posix(), "STUB_REFUSAL": REFUSAL}
        for argv in (["pr", "checks", "7"], ["api", "repos/acme/widgets/commits/x/check-runs"]):
            with self.subTest(argv=argv):
                r = subprocess.run(
                    [BASH, str(self.bin / "gh"), *argv],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env)
                self.assertEqual(1, r.returncode)
                self.assertIn(REFUSAL, r.stderr)

    def test_every_read_names_the_head_the_pull_request_had(self):
        r = self.checks()
        self.assertIn(f"the checks of {SHA}", r.stderr)
        self.assertIn(f"actions/runs?head_sha={SHA}", self.called())
        self.assertIn(f"commits/{SHA}/status", self.called())

    def test_a_failed_job_exits_one_though_another_still_runs(self):
        r = self.checks(jobs={1: [job("build", conclusion="failure"), job("e2e", status="in_progress", conclusion=None)]})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([("build", "failure"), ("e2e", "pending")], self.rows(r))

    def test_a_pending_job_exits_eight(self):
        r = self.checks(jobs={1: [job(), job("e2e", status="queued", conclusion=None)]})
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertIn(("e2e", "pending"), self.rows(r))

    def test_a_head_with_no_run_yet_is_pending_and_never_green(self):
        r = self.checks(runs=[], jobs={})
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual([], self.rows(r))

    def test_a_run_with_no_job_yet_answers_under_its_own_name(self):
        r = self.checks(runs=[run(status="queued", conclusion=None, name="CI")], jobs={1: []})
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual([("CI", "pending")], self.rows(r))

    def test_a_run_still_going_is_pending_though_its_listed_jobs_settled(self):
        # A job that waits on another is not listed until it starts: the run's own state is what says more is due.
        r = self.checks(runs=[run(status="in_progress", conclusion=None, name="Gates")], jobs={1: [job("gates")]})
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual([("Gates", "pending"), ("gates", "success")], self.rows(r))

    def test_a_run_that_failed_at_start_up_is_a_failed_check(self):
        r = self.checks(runs=[run(conclusion="startup_failure", name="CI")], jobs={1: []})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([("CI", "startup_failure")], self.rows(r))

    def test_the_newest_run_of_a_workflow_and_event_answers_for_it(self):
        # The gates run again on a description edit: the older run's red job is not the head's verdict.
        r = self.checks(
            runs=[run(1, number=1), run(2, number=2)],
            jobs={1: [job("closure-gate", conclusion="failure")], 2: [job("closure-gate")]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("closure-gate", "success")], self.rows(r))
        self.assertNotIn("actions/runs/1/jobs", self.called())

    def test_a_forks_run_at_the_same_commit_never_answers_for_the_repositorys_own(self):
        # A stranger's pull request at this head: a newer run of the same workflow and event, waiting for approval.
        for fork in ("mallory/widgets", "acme/widgets-fork", None):
            with self.subTest(fork=fork):
                r = self.checks(
                    runs=[run(1, number=1), run(2, number=2, conclusion="action_required", head=fork)],
                    jobs={1: [job()], 2: []})
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertEqual([("harness-drift", "success")], self.rows(r))
                self.assertNotIn("actions/runs/2/jobs", self.called())

    def test_the_repositorys_own_run_is_known_whatever_the_case_of_its_name(self):
        r = self.checks(runs=[run(head="Acme/Widgets")])
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("harness-drift", "success")], self.rows(r))

    def test_a_forks_run_alone_is_no_check_and_never_green(self):
        r = self.checks(runs=[run(head="mallory/widgets")])
        self.assertEqual((8, []), (r.returncode, self.rows(r)), r.stderr)
        r = self.checks(runs=[run(head="mallory/widgets")], statuses=[{"context": "commit-gate", "state": "success"}])
        self.assertEqual((4, []), (r.returncode, self.rows(r)), r.stderr)
        self.assertIn(f"no workflow run of {SHA} in acme/widgets itself is listed", r.stderr)

    def test_a_forks_run_still_counts_toward_the_listings_whole(self):
        runs = [run(1), run(2, number=2, head="mallory/widgets")]
        self.assertEqual(0, self.checks(runs=page("workflow_runs", runs, total=2)).returncode)
        self.assertEqual(4, self.checks(runs=page("workflow_runs", runs, total=3)).returncode)

    def test_two_workflows_on_one_head_are_both_read(self):
        r = self.checks(
            runs=[run(1, workflow=10), run(2, workflow=20, name="CI")],
            jobs={1: [job("harness-drift")], 2: [job("build", conclusion="failure")]})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([("build", "failure"), ("harness-drift", "success")], self.rows(r))

    def test_a_commit_status_is_a_check_too(self):
        r = self.checks(statuses=[{"context": "licence/cla", "state": "failure"}])
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertIn(("licence/cla", "failure"), self.rows(r))


class StatusesAloneAreNeverAGreenHead(StubbedChecks):
    """GitHub listed no run of a head whose build still ran, and the gates' statuses alone ended the watch as green."""

    GREEN = [{"context": name, "state": "success"} for name in ("closure-gate", "commit-gate")]

    def test_no_run_beside_green_statuses_is_a_refused_reading(self):
        for args, reads in (((), 1), (("--watch",), 3), (("--rerun",), 3)):
            with self.subTest(args=args):
                (self.bin / "passes").unlink(missing_ok=True)
                r = self.checks(*args, runs=[], jobs={}, statuses=self.GREEN, PR_CHECKS_FAILED_READS="3")
                self.assertEqual((4, ""), (r.returncode, r.stdout), r.stderr)
                self.assertIn(f"no workflow run of {SHA} in acme/widgets itself is listed", r.stderr)
                self.assertEqual(reads, self.passes())

    def test_a_watch_reads_again_until_the_runs_are_listed(self):
        self.put("RUNS.1", page("workflow_runs", []))
        r = self.checks("--watch", jobs={1: [job("build")]}, statuses=self.GREEN)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn(("build", "success"), self.rows(r))
        self.assertEqual(2, self.passes())

    def test_a_status_that_is_red_or_pending_is_still_the_answer(self):
        for state, code in (("failure", 1), ("pending", 8)):
            with self.subTest(state=state):
                r = self.checks(runs=[], jobs={}, statuses=[*self.GREEN, {"context": "licence/cla", "state": state}])
                self.assertEqual(code, r.returncode, r.stderr)
                self.assertIn(("licence/cla", state), self.rows(r))


class AnotherAppsCheckCountsWhereItCanBeRead(StubbedChecks):
    """`gh pr checks` held a wait to code scanning's verdict, which is no Actions job, so this reading does too."""

    def test_a_red_one_fails_the_head_and_actions_own_are_left_to_the_jobs(self):
        # Actions' own rows hold each superseded run's check too, so a red one there is not the head's.
        self.put(
            "CHECKS",
            page(
                "check_runs",
                [
                    check_run(conclusion="failure"),
                    check_run("closure-gate", conclusion="failure", app="github-actions")]))
        r = self.checks()
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([("CodeQL", "failure"), ("harness-drift", "success")], self.rows(r))

    def test_a_pending_one_holds_the_head_and_the_newest_of_a_name_answers(self):
        self.put("CHECKS", page("check_runs", [check_run(status="queued", conclusion=None, completed_at=None)]))
        self.assertEqual(8, self.checks().returncode)
        self.put(
            "CHECKS",
            page(
                "check_runs",
                [check_run(conclusion="failure"), check_run(run_id=901, started="2026-12-14T10:00:00Z")]))
        r = self.checks()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("CodeQL", "success"), ("harness-drift", "success")], self.rows(r))

    def test_one_that_answers_before_any_workflow_starts_is_not_a_green_head(self):
        self.put("CHECKS", page("check_runs", [check_run()]))
        r = self.checks(runs=[], jobs={})
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual([], self.rows(r))

    def test_a_read_that_fails_or_is_cut_or_is_not_its_shape_is_refused(self):
        r = self.checks(STUB_CHECKS_ERROR="HTTP 502")
        self.assertEqual((3, ""), (r.returncode, r.stdout))
        self.assertIn("cannot read the check runs", r.stderr)
        for body, code in (
            (page("check_runs", [check_run()], total=2), 4),
            ("<html>", 3),
            (page("check_runs", [check_run(conclusion="sideways")]), 3)
        ):
            with self.subTest(body=body):
                self.put("CHECKS", body)
                r = self.checks()
                self.assertEqual((code, ""), (r.returncode, r.stdout))


class RecordedChecks(StubbedChecks):

    def recorded(self, *args, run_more=None, job_more=None, others=(), **more):
        run_row, job_row = {**RECORDED_RUN, **(run_more or {})}, {**RECORDED_JOB, **(job_more or {})}
        return self.checks(*args, runs=[run_row], jobs={run_row["id"]: [job_row, *others]}, **more)


class AStuckCheckIsSettledByItsConclusion(RecordedChecks):
    """GitHub left a finished job `in_progress` for good, and a wait on it stood until its two-hour limit."""

    def test_the_recorded_job_is_counted_after_a_few_reads_by_a_watch_and_a_single_read_alike(self):
        # The two agree, so no gate after the wait still calls pending what the wait passed.
        for args in ((), ("--watch",)):
            with self.subTest(args=args):
                (self.bin / "passes").unlink(missing_ok=True)
                r = self.recorded(*args)
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertEqual([("changes", "success")], self.rows(r))
                self.assertEqual(3, self.passes())
                self.assertIn(
                    "changes is counted as success, its conclusion: GitHub leaves job 151524286499 of run "
                    "49251992665 unfinished",
                    r.stderr)

    def test_a_job_only_just_finishing_is_not_taken_for_a_stuck_one(self):
        run_id = RECORDED_RUN["id"]
        self.put(f"JOBS.{run_id}.pass2", page("jobs", [{**RECORDED_JOB, "status": "completed"}]))
        r = self.recorded("--watch")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(2, self.passes())
        self.assertNotIn("counted", r.stderr)

    def test_reads_that_are_not_in_a_row_are_counted_anew(self):
        # Between two stuck reads the job ran again, with no conclusion: the count starts over.
        run_id = RECORDED_RUN["id"]
        again = job("changes", job_id=7, status="in_progress", conclusion=None)
        self.put(f"JOBS.{run_id}.pass3", page("jobs", [again]))
        self.put("RUNS.3", page("workflow_runs", [{**RECORDED_RUN, "status": "in_progress", "conclusion": None}]))
        r = self.recorded("--watch")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(6, self.passes())

    def test_a_passing_conclusion_in_a_run_still_going_waits_for_the_run(self):
        # Its next jobs are not listed yet, so the run's own state is what says the head is done.
        going = {"status": "in_progress", "conclusion": None}
        more = [job("build", job_id=8, status="in_progress", conclusion=None)]
        r = self.recorded("--watch", run_more=going, others=more, PR_CHECKS_HELD_READS="2", PR_CHECKS_WATCH_SECONDS="0")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual([("CI", "pending"), ("build", "pending"), ("changes", "pending")], self.rows(r))
        r = self.recorded(run_more=going, others=more)
        self.assertEqual(8, r.returncode, r.stderr)

    def test_a_genuinely_pending_check_keeps_the_watch_past_a_stuck_one_nothing_settles(self):
        runs = [RECORDED_RUN, run(2, workflow=20, status="in_progress", conclusion=None, name="Slow")]
        self.put("RUNS.6", page("workflow_runs", [RECORDED_RUN, run(3, workflow=20)]))
        self.put(f"JOBS.{RECORDED_RUN['id']}.pass6", page("jobs", [{**RECORDED_JOB, "status": "completed"}]))
        self.put("JOBS.3", page("jobs", [job("slow", job_id=9)]))
        r = self.checks(
            "--watch",
            runs=runs,
            PR_CHECKS_HELD_READS="2",
            jobs={
                RECORDED_RUN["id"]: [{**RECORDED_JOB, "conclusion": None}],
                2: [job("slow", job_id=9, status="in_progress", conclusion=None)]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(6, self.passes())


class AStuckCheckThatFailedIsAFailedCheck(RecordedChecks):
    """A failing conclusion stands, whatever its run says."""

    def test_a_failing_conclusion_is_a_failed_check(self):
        # Whatever its run says: nothing a run answers makes a failed job a pass.
        for conclusion in ("failure", "cancelled", "timed_out"):
            for run_more in ({}, {"status": "in_progress", "conclusion": None}):
                for args in ((), ("--watch",)):
                    with self.subTest(conclusion=conclusion, run=run_more, args=args):
                        r = self.recorded(*args, run_more=run_more, job_more={"conclusion": conclusion})
                        self.assertEqual(1, r.returncode, r.stderr)
                        self.assertIn(("changes", conclusion), self.rows(r))


class AStuckCheckNothingSettlesEndsTheWatch(RecordedChecks):
    """The line names the job and its run, so a hand-back says what stands instead of standing to the limit."""

    def ends(self, result, *said):
        self.assertEqual(7, result.returncode, result.stderr)
        self.assertEqual(4, self.passes())
        for words in said:
            self.assertIn(words, result.stderr)
        self.assertIn("rerunning the job by its number", result.stderr)

    def setUp(self):
        super().setUp()
        self.few = {"PR_CHECKS_HELD_READS": "4"}

    def test_a_job_with_no_conclusion_is_never_settled(self):
        for status, completed_at in (
            ("in_progress", RECORDED_JOB["completed_at"]),
            ("queued", None),
            ("completed", RECORDED_JOB["completed_at"])
        ):
            with self.subTest(status=status, completed_at=completed_at):
                (self.bin / "passes").unlink(missing_ok=True)
                given = {"status": status, "conclusion": None, "completed_at": completed_at}
                r = self.recorded("--watch", job_more=given, **self.few)
                self.ends(
                    r,
                    "changes is stuck: GitHub leaves job 151524286499 of run 49251992665 unfinished, and it "
                    "holds no conclusion")
                self.assertEqual([("changes", "pending")], self.rows(r))
                self.assertEqual(8, self.recorded(job_more=given).returncode, "a single read settled it")

    def test_a_passing_conclusion_is_not_counted_against_its_own_runs_failure(self):
        r = self.recorded("--watch", run_more={"conclusion": "failure"}, **self.few)
        self.ends(r, "job 151524286499 of run 49251992665 unfinished, and its run ended failure")
        self.assertEqual([("changes", "pending")], self.rows(r))

    def test_a_run_that_never_completes_though_all_it_lists_is_over_is_named(self):
        r = self.recorded("--watch", run_more={"status": "in_progress", "conclusion": None}, **self.few)
        self.ends(
            r,
            "CI is stuck: GitHub leaves run 49251992665 unfinished, and every job it lists is over",
            "job 151524286499 of run 49251992665 unfinished, and its run has not completed")

    def test_another_apps_check_left_with_a_passing_conclusion_is_named(self):
        self.put("CHECKS", page("check_runs", [check_run(status="in_progress")]))
        r = self.recorded("--watch", job_more={"status": "completed"}, **self.few)
        self.ends(r, "CodeQL is stuck: GitHub leaves check run 900 of github-advanced-security unfinished")

    def test_a_merge_github_still_blocks_on_the_counted_check_ends_the_watch(self):
        # The cure did not help: the conclusion is counted here, and the server goes on holding the merge.
        r = self.recorded("--watch", STUB_MERGE="MERGEABLE BLOCKED", PR_CHECKS_HELD_READS="2")
        self.ends(r, "job 151524286499 of run 49251992665 unfinished, and still holds the merge (BLOCKED)")

    def test_a_blocked_merge_with_nothing_counted_is_no_stuck_check(self):
        # Another rule holds it, such as a required check this head never reported, which is the caller's to read.
        r = self.checks("--watch", STUB_MERGE="MERGEABLE BLOCKED")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(1, self.passes())


class AReadThatIsNotOneIsRefused(StubbedChecks):

    def refused(self, result, code, message):
        self.assertEqual(code, result.returncode, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertEqual("", result.stdout, "a refused read still printed checks")

    def test_a_listing_short_of_its_count_is_refused(self):
        self.refused(self.checks(runs=page("workflow_runs", [run()], total=2)), 4, "short of the count")

    def test_jobs_short_of_their_count_are_refused(self):
        self.refused(self.checks(jobs={1: page("jobs", [job()], total=2)}), 3, "did not arrive whole")

    def test_a_state_outside_the_vocabulary_is_refused(self):
        self.refused(self.checks(jobs={1: [job(conclusion="sideways")]}), 3, "did not arrive whole")
        self.refused(self.checks(statuses=[{"context": "x", "state": "sideways"}]), 3, "statuses")

    def test_a_listing_that_is_not_json_is_refused(self):
        self.refused(self.checks(runs="<html>"), 3, "did not arrive as the JSON expected")

    def test_each_failed_read_is_refused(self):
        for variable, message in (
            ("STUB_HEAD_EXIT", "cannot read the head"),
            ("STUB_RUNS_EXIT", "workflow runs"),
            ("STUB_JOBS_EXIT", "cannot read the jobs"),
            ("STUB_STATUS_EXIT", "statuses")
        ):
            with self.subTest(read=variable):
                self.refused(self.checks(**{variable: "1"}), 3, message)

    def test_a_head_that_is_not_a_commit_is_refused(self):
        self.refused(self.checks(STUB_HEAD="main"), 3, "did not arrive as a commit")

    def test_an_unresolved_repository_is_refused(self):
        self.refused(self.checks(STUB_OWNER=""), 2, "resolved to nothing")

    def test_arguments_outside_the_form_are_refused(self):
        for args in (["--watch", "--watch"], ["--interval"], ["9"]):
            with self.subTest(args=args):
                self.refused(self.checks(*args), 2, "usage: pr-checks.sh")
        r = subprocess.run([BASH, str(HELPER), "seven"], capture_output=True, text=True, encoding="utf-8")
        self.refused(r, 2, "pr must be a number")


class TheWatchWaitsForAVerdict(StubbedChecks):

    def test_a_watch_reads_again_until_the_pending_job_settles(self):
        self.put("RUNS.1", page("workflow_runs", [run(status="in_progress", conclusion=None)]))
        self.put("JOBS.2", page("jobs", [job()]))
        # The first pass lists run 1, whose job is pending; every later pass lists run 2, settled.
        r = self.checks(
            "--watch",
            runs=[run(2, number=2)],
            jobs={1: [job(status="in_progress", conclusion=None)], 2: [job()]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("harness-drift", "success")], self.rows(r))
        self.assertEqual("2", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_without_the_flag_a_pending_job_is_read_once(self):
        r = self.checks(jobs={1: [job(status="in_progress", conclusion=None)]})
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual("1", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_a_watch_stops_at_its_limit_and_says_so(self):
        # The run still goes on: a job queued in a completed one is stuck, and a fast host ends the watch on it first.
        r = self.checks(
            "--watch",
            runs=[run(status="in_progress", conclusion=None)],
            jobs={1: [job(status="queued", conclusion=None)]},
            PR_CHECKS_WATCH_SECONDS="0",
            PR_CHECKS_HELD_READS="1")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertIn("still pending after 0 s", r.stderr)
        self.assertEqual([("Gates", "pending"), ("harness-drift", "pending")], self.rows(r))

    def test_a_watch_stops_at_the_first_failure(self):
        r = self.checks(
            "--watch",
            jobs={1: [job("build", conclusion="failure"), job("e2e", status="in_progress", conclusion=None)]})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual("1", (self.bin / "passes").read_text(encoding="utf-8").strip())


class AWatchReadsAgainAfterAFailedRead(StubbedChecks):
    """One request timing out ended a wait of up to two hours, and the caller took that for a stop."""

    READS = ("repo", "head", "merge", "runs", "jobs", "status", "checks")

    def drop(self, read, times):
        (self.bin / f"FAIL.{read}").write_text(f"{times}\n", encoding="utf-8", newline="\n")

    def drop_jobs_on(self, passes):
        """Drop the jobs read of each pass a shell pattern names."""
        stub = self.bin / "gh"
        stub.write_text(
            stub.read_text(encoding="utf-8").replace(
                "    dropped jobs\n",
                f'    case "$(< "$STUB_DIR/passes")" in {passes}) echo 1 > "$STUB_DIR/FAIL.jobs" ;; esac\n'
                                     "    dropped jobs\n"),
            encoding="utf-8",
            newline="\n")

    def test_a_read_that_fails_once_and_then_answers_costs_the_watch_one_pass(self):
        for read in self.READS:
            with self.subTest(read=read):
                self.drop(read, 1)
                r = self.checks("--watch")
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertEqual([("harness-drift", "success")], self.rows(r))
                self.assertIn("TLS handshake timeout", r.stderr)
                self.assertIn("1 in a row", r.stderr)

    def test_a_failed_check_read_after_a_failed_read_is_still_a_failure(self):
        self.drop("jobs", 1)
        r = self.checks("--watch", jobs={1: [job("build", conclusion="failure")]})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([("build", "failure")], self.rows(r))

    def test_a_few_failed_in_a_row_end_the_watch_with_the_reads_own_code(self):
        for read in ("repo", "merge", "jobs"):
            with self.subTest(read=read):
                self.drop(read, 3)
                r = self.checks("--watch", PR_CHECKS_FAILED_READS="3")
                self.assertEqual(2 if read == "repo" else 3, r.returncode, r.stderr)
                self.assertEqual("", r.stdout)
                self.assertEqual(3, r.stderr.count("TLS handshake timeout"))
                self.assertEqual("0", (self.bin / f"FAIL.{read}").read_text(encoding="utf-8").strip())

    def test_a_failed_read_at_the_limit_ends_the_watch_as_pending(self):
        # Past its limit the watch would outlive its caller's timeout; a 3 there is a stop, where 8 is waited on again.
        self.drop("jobs", 1)
        r = self.checks("--watch", PR_CHECKS_WATCH_SECONDS="-1")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertIn("a read failed as the watch reached its limit of -1 s", r.stderr)
        self.assertEqual("", r.stdout)
        self.assertEqual(1, self.passes())

    def test_a_whole_pass_between_two_failed_reads_starts_the_count_over(self):
        # Pass one's jobs read is dropped, pass two is whole and pending, pass three's is dropped, and four settles.
        pending = page("jobs", [job(status="in_progress", conclusion=None)])
        self.put("RUNS.2", page("workflow_runs", [run(status="in_progress", conclusion=None)]))
        self.put("JOBS.1.pass2", pending)
        self.drop_jobs_on("1 | 3")
        r = self.checks("--watch", PR_CHECKS_FAILED_READS="2")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(4, self.passes())
        self.assertEqual(2, r.stderr.count("1 in a row"))

    def test_a_failed_read_neither_counts_a_stuck_check_nor_starts_its_count_over(self):
        # Pass one finds it stuck once, so a count begun again after pass two would take a fifth.
        self.drop_jobs_on("2")
        r = self.checks("--watch", runs=[RECORDED_RUN], jobs={RECORDED_RUN["id"]: [RECORDED_JOB]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("changes is counted as success", r.stderr)
        self.assertEqual(4, self.passes())

    def test_without_the_flag_a_failed_read_is_no_pass_to_make_again(self):
        self.drop("jobs", 1)
        r = self.checks()
        self.assertEqual(3, r.returncode, r.stderr)
        self.assertEqual("", r.stdout)
        self.assertNotIn("in a row", r.stderr)


class TheWatchEndsOnAHeadNoCheckWillReach(StubbedChecks):
    """A pull request in conflict gets no merge ref, so no workflow runs on it and the checks stay unreported."""

    def merge_reads(self):
        return self.called().count("mergeable,mergeStateStatus")

    def test_a_pull_request_in_conflict_ends_the_watch_on_its_first_pass(self):
        for state in ("CONFLICTING DIRTY", "CONFLICTING UNKNOWN", "UNKNOWN DIRTY"):
            with self.subTest(state=state):
                self.calls.unlink(missing_ok=True)
                r = self.checks("--watch", runs=[], jobs={}, STUB_MERGE=state, PR_CHECKS_WATCH_SECONDS="0")
                self.assertEqual(5, r.returncode, r.stderr)
                self.assertIn("rebase the branch on main", r.stderr)
                self.assertIn(state, r.stderr)
                self.assertEqual("", r.stdout)
                self.assertEqual(1, self.merge_reads())
                self.assertFalse((self.bin / "passes").exists(), "the checks were read on a head they cannot reach")

    def test_a_conflict_that_arrives_mid_watch_ends_it_on_that_pass(self):
        # The stub answers the merge read from a file the second runs listing writes: main moved after pass one.
        self.put("RUNS.2", page("workflow_runs", [run(status="in_progress", conclusion=None)]))
        stub = self.bin / "gh"
        stub.write_text(
            stub.read_text(encoding="utf-8").replace(
                '*mergeable*) printf',
                '*mergeable*) [ "$(cat "$STUB_DIR/passes" 2> /dev/null)" = 2 ] && STUB_MERGE="CONFLICTING DIRTY"; printf'),
            encoding="utf-8",
            newline="\n")
        r = self.checks(
            "--watch",
            runs=[run(status="in_progress", conclusion=None)],
            jobs={1: [job(status="in_progress", conclusion=None)]},
            PR_CHECKS_WATCH_SECONDS="300")
        self.assertEqual(5, r.returncode, r.stderr)
        self.assertEqual(3, self.merge_reads())
        self.assertEqual("2", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_no_check_on_a_mergeable_head_ends_the_watch_naming_its_workflows(self):
        root = Path(temp_root(self))
        flows = root / ".github" / "workflows"
        flows.mkdir(parents=True)
        (flows / "gates.yml").write_text("on:\n  pull_request:\n    branches: [main]\n", encoding="utf-8")
        (flows / "ci.yaml").write_text("on: [push, pull_request]\n", encoding="utf-8")
        (flows / "nightly.yml").write_text(
            "on:\n  schedule: []\nenv:\n  N: ${{ github.event.pull_request.number }}\n",
            encoding="utf-8")
        r = self.checks(
            "--watch",
            runs=[],
            jobs={},
            cwd=root,
            PR_CHECKS_QUIET_PASSES="3",
            PR_CHECKS_WATCH_SECONDS="300")
        self.assertEqual(6, r.returncode, r.stderr)
        self.assertIn("in 3 passes", r.stderr)
        self.assertIn("(gates.yml ci.yaml)", r.stderr)
        self.assertEqual("", r.stdout)
        self.assertEqual("3", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_no_check_while_mergeability_is_unknown_is_not_counted(self):
        # GitHub answers UNKNOWN until it has computed the merge, so those passes say nothing about the workflows.
        r = self.checks(
            "--watch",
            runs=[],
            jobs={},
            STUB_MERGE="UNKNOWN UNKNOWN",
            PR_CHECKS_QUIET_PASSES="1",
            PR_CHECKS_WATCH_SECONDS="0")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertIn("still pending after 0 s", r.stderr)

    def test_a_clean_pull_request_with_pending_checks_keeps_polling(self):
        self.put("RUNS.1", page("workflow_runs", [run(status="in_progress", conclusion=None)]))
        self.put("RUNS.2", page("workflow_runs", [run(status="in_progress", conclusion=None)]))
        self.put("JOBS.2", page("jobs", [job()]))
        r = self.checks(
            "--watch",
            runs=[run(2, number=2)],
            jobs={1: [job(status="in_progress", conclusion=None)], 2: [job()]},
            PR_CHECKS_QUIET_PASSES="1")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual("3", (self.bin / "passes").read_text(encoding="utf-8").strip())
        self.assertEqual(3, self.merge_reads())

    def test_a_merge_read_that_fails_or_is_not_its_shape_is_refused(self):
        for more, message in (
            ({"STUB_MERGE_EXIT": "1"}, "cannot read the mergeability"),
            ({"STUB_MERGE": "<html>"}, "did not arrive as the JSON expected")
        ):
            with self.subTest(more=more):
                r = self.checks("--watch", **more)
                self.assertEqual(3, r.returncode, r.stderr)
                self.assertIn(message, r.stderr)
                self.assertEqual("", r.stdout)

    def test_a_single_read_asks_nothing_of_mergeability(self):
        r = self.checks(runs=[], jobs={}, STUB_MERGE="CONFLICTING DIRTY")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual(0, self.merge_reads())


class ShipWaitsThroughIt(unittest.TestCase):
    SHIP = SCRIPTS.parent / "commands" / "ship.md"

    def test_it_is_the_runbooks_one_wait_on_checks(self):
        text = self.SHIP.read_text(encoding="utf-8")
        step = text.split("6. **Merge, then tear the workspace down.**")[1]
        self.assertLess(
            step.index("bash .claude/scripts/pr-checks.sh <n> --rerun"),
            step.index("bash .claude/scripts/main-red-open.sh"))
        self.assertNotRegex(text, r"gh pr checks[^`\n]*--watch", "a watch that reads a stuck check as pending for good")

    def test_step_six_stops_on_a_stuck_check_with_its_line(self):
        helper = HELPER.read_text(encoding="utf-8")
        self.assertIn("only stuck checks left that nothing settles", helper)
        self.assertTrue(any("code=7" in line for line in code_lines(helper)), "no line gives 7")
        step = " ".join(self.SHIP.read_text(encoding="utf-8").split("6. **Merge, then tear")[1].split())
        self.assertIn("exit 7, a stuck check, is the CI-not-green stop", step)
        self.assertIn("its line the `reason`", step)

    def test_step_six_sends_the_conflict_exit_to_its_rebase(self):
        # The helper's comment owns the codes; the runbook must name the conflict's before the rebase it takes.
        helper = HELPER.read_text(encoding="utf-8")
        self.assertIn("5, a pull request in conflict with its", helper)
        self.assertTrue(any("exit 5" in line for line in code_lines(helper)), "no line exits 5")
        step = self.SHIP.read_text(encoding="utf-8").split("6. **Merge, then tear the workspace down.**")[1]
        # The gate block names the code a conflict, and every CONFLICTING read takes the rebase.
        mapped = step.index("bash .claude/scripts/pr-checks.sh <n> --rerun   # exit 5 is a conflict")
        resolved = step.index("`CONFLICTING` read at any point, is a rebase:")
        self.assertLess(mapped, resolved)
        self.assertLess(resolved, step.index("bash .claude/scripts/git-rebase-onto-main.sh <branch> start"))

    def test_step_six_hands_back_on_the_runners_failure_with_its_line(self):
        self.assertIn("9, such a head past its tries", HELPER.read_text(encoding="utf-8"))
        step = " ".join(self.SHIP.read_text(encoding="utf-8").split("6. **Merge, then tear")[1].split())
        self.assertIn("Its 9 and the guard's 6 are no stop but a hand-back, the `runner:` line the `reason`", step)

    def test_ship_is_granted_it(self):
        front = self.SHIP.read_text(encoding="utf-8").split("---")[1]
        self.assertIn("Bash(bash .claude/scripts/pr-checks.sh:*)", front)


if __name__ == "__main__":
    unittest.main()
