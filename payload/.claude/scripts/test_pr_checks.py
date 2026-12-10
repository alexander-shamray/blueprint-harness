"""pr-checks.sh: a pull request's checks read from the Actions jobs, for a target whose check runs cannot be read.

The stub `gh` refuses check runs and `gh pr checks` as a private repository refuses a fine-grained token, so every
case here is that target's: the helper answers from the workflow runs, their jobs and the commit statuses alone.
"""

import json
import os
import subprocess
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, code_lines, setUpModule, temp_root  # noqa: F401

HELPER = SCRIPTS / "pr-checks.sh"
SHA = "c" * 40
REFUSAL = "Resource not accessible by personal access token"

# The runs listing is counted, so a watch can be answered differently on its second pass: `RUNS.<pass>.json` where
# it exists, `RUNS.json` otherwise.
STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_CALLS"
case "$1 $2" in
  "repo view") printf '%s' "${STUB_OWNER-acme/widgets}"; exit "${STUB_OWNER_EXIT:-0}" ;;
  "pr view")
    case "$*" in *mergeable*) printf '%s' "${STUB_MERGE-MERGEABLE CLEAN}"; exit "${STUB_MERGE_EXIT:-0}" ;; esac
    printf '%s' "${STUB_HEAD-$STUB_SHA}"; exit "${STUB_HEAD_EXIT:-0}" ;;
  "pr checks") echo "GraphQL: $STUB_REFUSAL" >&2; exit 1 ;;
  "api repos/"*"/check-runs"*) echo "gh: $STUB_REFUSAL (HTTP 403)" >&2; exit 1 ;;
  "api repos/"*"/actions/runs/"*"/jobs"*)
    id="${2#*/actions/runs/}"; id="${id%%/*}"
    cat "$STUB_DIR/JOBS.$id.json"; exit "${STUB_JOBS_EXIT:-0}" ;;
  "api repos/"*"/actions/runs?"*)
    pass=$(( $(cat "$STUB_DIR/passes" 2> /dev/null || echo 0) + 1 )); echo "$pass" > "$STUB_DIR/passes"
    if [ -e "$STUB_DIR/RUNS.$pass.json" ]; then cat "$STUB_DIR/RUNS.$pass.json"; else cat "$STUB_DIR/RUNS.json"; fi
    exit "${STUB_RUNS_EXIT:-0}" ;;
  "api repos/"*"/status"*) cat "$STUB_DIR/STATUS.json"; exit "${STUB_STATUS_EXIT:-0}" ;;
esac
echo "unexpected gh call: $*" >&2; exit 9
"""


def run(run_id=1, workflow=10, event="pull_request", number=1, status="completed", conclusion="success", name="Gates"):
    return {"id": run_id, "workflow_id": workflow, "event": event, "run_number": number, "status": status,
            "conclusion": conclusion, "name": name}


def job(name="harness-drift", status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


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
        env = {**os.environ, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "STUB_DIR": self.bin.as_posix(),
               "STUB_CALLS": self.calls.as_posix(), "STUB_SHA": SHA, "STUB_REFUSAL": REFUSAL,
               "PR_CHECKS_INTERVAL_SECONDS": "0", **more}
        return subprocess.run([BASH, str(HELPER), "7", *args], capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=cwd)

    def rows(self, result):
        return [tuple(line.split("\t")) for line in result.stdout.splitlines()]

    def called(self):
        return self.calls.read_text(encoding="utf-8")


class TheChecksComeFromTheJobs(StubbedChecks):

    def test_every_job_settled_green_exits_zero_and_names_each(self):
        r = self.checks(jobs={1: [job("harness-drift"), job("commit-gate"), job("main-red", conclusion="skipped")]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("commit-gate", "success"), ("harness-drift", "success"), ("main-red", "skipped")],
                         self.rows(r))

    def test_no_read_asks_for_a_check_run(self):
        # The premise of the helper: the two reads a private target refuses are never made, so the stub's refusal
        # is never met.
        r = self.checks()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertNotIn("check-runs", self.called())
        self.assertNotIn("pr checks", self.called())
        self.assertNotIn(REFUSAL, r.stderr)

    def test_the_stub_refuses_what_a_private_target_refuses(self):
        # The fixture's own premise, so the case above cannot pass on a stub that would have answered.
        env = {**os.environ, "STUB_CALLS": self.calls.as_posix(), "STUB_REFUSAL": REFUSAL}
        for argv in (["pr", "checks", "7"], ["api", "repos/acme/widgets/commits/x/check-runs"]):
            with self.subTest(argv=argv):
                r = subprocess.run([BASH, str(self.bin / "gh"), *argv], capture_output=True, text=True,
                                   encoding="utf-8", env=env)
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
        r = self.checks(runs=[run(1, number=1), run(2, number=2)],
                        jobs={1: [job("closure-gate", conclusion="failure")], 2: [job("closure-gate")]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("closure-gate", "success")], self.rows(r))
        self.assertNotIn("actions/runs/1/jobs", self.called())

    def test_two_workflows_on_one_head_are_both_read(self):
        r = self.checks(runs=[run(1, workflow=10), run(2, workflow=20, name="CI")],
                        jobs={1: [job("harness-drift")], 2: [job("build", conclusion="failure")]})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([("build", "failure"), ("harness-drift", "success")], self.rows(r))

    def test_a_commit_status_is_a_check_too(self):
        r = self.checks(statuses=[{"context": "licence/cla", "state": "failure"}])
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertIn(("licence/cla", "failure"), self.rows(r))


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
        for variable, message in (("STUB_HEAD_EXIT", "cannot read the head"), ("STUB_RUNS_EXIT", "workflow runs"),
                                  ("STUB_JOBS_EXIT", "cannot read the jobs"), ("STUB_STATUS_EXIT", "statuses")):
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
        r = self.checks("--watch", runs=[run(2, number=2)],
                        jobs={1: [job(status="in_progress", conclusion=None)], 2: [job()]})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("harness-drift", "success")], self.rows(r))
        self.assertEqual("2", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_without_the_flag_a_pending_job_is_read_once(self):
        r = self.checks(jobs={1: [job(status="in_progress", conclusion=None)]})
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual("1", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_a_watch_stops_at_its_limit_and_says_so(self):
        r = self.checks("--watch", jobs={1: [job(status="queued", conclusion=None)]}, PR_CHECKS_WATCH_SECONDS="0")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertIn("still pending after 0 s", r.stderr)
        self.assertEqual([("harness-drift", "pending")], self.rows(r))

    def test_a_watch_stops_at_the_first_failure(self):
        r = self.checks("--watch", jobs={1: [job("build", conclusion="failure"),
                                             job("e2e", status="in_progress", conclusion=None)]})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual("1", (self.bin / "passes").read_text(encoding="utf-8").strip())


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
        stub.write_text(stub.read_text(encoding="utf-8").replace(
            '*mergeable*) printf', '*mergeable*) [ "$(cat "$STUB_DIR/passes" 2> /dev/null)" = 2 ] && STUB_MERGE="CONFLICTING DIRTY"; printf'),
            encoding="utf-8", newline="\n")
        r = self.checks("--watch", runs=[run(status="in_progress", conclusion=None)],
                        jobs={1: [job(status="in_progress", conclusion=None)]}, PR_CHECKS_WATCH_SECONDS="10")
        self.assertEqual(5, r.returncode, r.stderr)
        self.assertEqual(3, self.merge_reads())
        self.assertEqual("2", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_no_check_on_a_mergeable_head_ends_the_watch_naming_its_workflows(self):
        root = Path(temp_root(self))
        flows = root / ".github" / "workflows"
        flows.mkdir(parents=True)
        (flows / "gates.yml").write_text("on:\n  pull_request:\n    branches: [main]\n", encoding="utf-8")
        (flows / "ci.yaml").write_text("on: [push, pull_request]\n", encoding="utf-8")
        (flows / "nightly.yml").write_text("on:\n  schedule: []\nenv:\n  N: ${{ github.event.pull_request.number }}\n",
                                           encoding="utf-8")
        r = self.checks("--watch", runs=[], jobs={}, cwd=root, PR_CHECKS_QUIET_PASSES="3",
                        PR_CHECKS_WATCH_SECONDS="10")
        self.assertEqual(6, r.returncode, r.stderr)
        self.assertIn("in 3 passes", r.stderr)
        self.assertIn("(gates.yml ci.yaml)", r.stderr)
        self.assertEqual("", r.stdout)
        self.assertEqual("3", (self.bin / "passes").read_text(encoding="utf-8").strip())

    def test_no_check_while_mergeability_is_unknown_is_not_counted(self):
        # GitHub answers UNKNOWN until it has computed the merge, so those passes say nothing about the workflows.
        r = self.checks("--watch", runs=[], jobs={}, STUB_MERGE="UNKNOWN UNKNOWN", PR_CHECKS_QUIET_PASSES="1",
                        PR_CHECKS_WATCH_SECONDS="0")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertIn("still pending after 0 s", r.stderr)

    def test_a_clean_pull_request_with_pending_checks_keeps_polling(self):
        self.put("RUNS.1", page("workflow_runs", [run(status="in_progress", conclusion=None)]))
        self.put("RUNS.2", page("workflow_runs", [run(status="in_progress", conclusion=None)]))
        self.put("JOBS.2", page("jobs", [job()]))
        r = self.checks("--watch", runs=[run(2, number=2)],
                        jobs={1: [job(status="in_progress", conclusion=None)], 2: [job()]},
                        PR_CHECKS_QUIET_PASSES="1")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual("3", (self.bin / "passes").read_text(encoding="utf-8").strip())
        self.assertEqual(3, self.merge_reads())

    def test_a_merge_read_that_fails_or_is_not_its_shape_is_refused(self):
        for more, message in (({"STUB_MERGE_EXIT": "1"}, "cannot read the mergeability"),
                              ({"STUB_MERGE": "<html>"}, "did not arrive as the JSON expected")):
            with self.subTest(more=more):
                r = self.checks("--watch", **more)
                self.assertEqual(3, r.returncode, r.stderr)
                self.assertIn(message, r.stderr)
                self.assertEqual("", r.stdout)

    def test_a_single_read_asks_nothing_of_mergeability(self):
        r = self.checks(runs=[], jobs={}, STUB_MERGE="CONFLICTING DIRTY")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertEqual(0, self.merge_reads())


class ShipWaitsThroughItWhereTheReadIsRefused(unittest.TestCase):
    SHIP = SCRIPTS.parent / "commands" / "ship.md"

    def test_the_runbook_names_it_after_the_read_it_stands_in_for(self):
        step = self.SHIP.read_text(encoding="utf-8").split("6. **Merge, then tear the workspace down.**")[1]
        wait, fallback, red = (step.index(line) for line in (
            "gh pr checks <n> --watch", "bash .claude/scripts/pr-checks.sh <n> --watch",
            "bash .claude/scripts/main-red-open.sh"))
        self.assertLess(wait, fallback)
        self.assertLess(fallback, red)

    def test_step_six_sends_the_conflict_exit_to_its_rebase(self):
        # The helper's comment owns the codes; the runbook must name the conflict's before the rebase it takes.
        helper = HELPER.read_text(encoding="utf-8")
        self.assertIn("5 a pull request in conflict with its", helper)
        self.assertTrue(any("exit 5" in line for line in code_lines(helper)), "no line exits 5")
        step = self.SHIP.read_text(encoding="utf-8").split("6. **Merge, then tear the workspace down.**")[1]
        # The gate block names the code a conflict, and every CONFLICTING read takes the rebase.
        mapped = step.index("bash .claude/scripts/pr-checks.sh <n> --watch   # if that read is refused; exit 5 is "
                            "a conflict")
        resolved = step.index("`CONFLICTING` read at any point, is a rebase:")
        self.assertLess(mapped, resolved)
        self.assertLess(resolved, step.index("bash .claude/scripts/git-rebase-onto-main.sh <branch> start"))

    def test_ship_is_granted_it(self):
        front = self.SHIP.read_text(encoding="utf-8").split("---")[1]
        self.assertIn("Bash(bash .claude/scripts/pr-checks.sh:*)", front)


if __name__ == "__main__":
    unittest.main()
