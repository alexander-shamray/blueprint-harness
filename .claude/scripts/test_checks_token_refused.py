"""The three reads a Dependabot night makes, where a check is settled by the Actions jobs.

The stub `gh` refuses the rollup and the check runs as a private repository refuses a fine-grained token. Each helper
must then answer from the jobs and the statuses, and only for that failure. `STUB_OPEN` answers both instead.
"""

import json
import os
import subprocess
import unittest
from pathlib import Path

from review_helpers import BASH, GH_STUB, SCRIPTS, setUpModule, temp_root  # noqa: F401
from test_dependabot_own import OID, OTHER, commit, view

REFUSAL = "Resource not accessible by personal access token"
SHA = "c" * 40

STUB = GH_STUB + """echo "$*" >> "$STUB_CALLS"
open() { [ -n "${STUB_OPEN-}" ] && cat "$STUB_DIR/$1.json" && exit 0; }
refuse() { echo "${STUB_FAILURE-GraphQL: $STUB_REFUSAL (repository.pullRequest.statusCheckRollup)}" >&2; exit 1; }
case "$1 $2" in
  "repo view") printf '%s' acme/widgets; exit 0 ;;
  "pr view")
    case "$*" in
      *statusCheckRollup*) open STATE; refuse ;;
      *author*) cat "$STUB_DIR/VIEW.json" ;;
      *) cat "$STUB_DIR/STATE.json" ;;
    esac
    exit "${STUB_STATE_EXIT:-0}" ;;
  "pr list")
    case "$*" in *statusCheckRollup*) open ROWS; refuse ;; esac
    cat "$STUB_DIR/ROWS.json"; exit 0 ;;
  "api repos/"*"/pulls/"*) cat "$STUB_DIR/COMMITS.json"; exit 0 ;;
  "api repos/"*"/commits/heads/main") printf '%s' "$STUB_SHA"; exit 0 ;;
  "api repos/"*"/check-runs"*) open CHECKS; refuse ;;
  "api repos/"*"/actions/runs/"*"/jobs"*)
    id="${2#*/actions/runs/}"; id="${id%%/*}"
    cat "$STUB_DIR/JOBS.$id.json"; exit "${STUB_JOBS_EXIT:-0}" ;;
  "api repos/"*"/actions/runs?"*)
    oid="${2#*head_sha=}"; oid="${oid%%&*}"
    cat "$STUB_DIR/RUNS.$oid.json"; exit 0 ;;
  "api repos/"*"/status"*) cat "$STUB_DIR/STATUS.json"; exit 0 ;;
  "pr merge") { echo --; printf '%s\\n' "$@"; } >> "$STUB_LOG"; exit 0 ;;
esac
echo "unexpected gh call: $*" >&2; exit 9
"""


def job(name="ci", status="completed", conclusion="success", job_id=100):
    return {"id": job_id, "name": name, "status": status, "conclusion": conclusion}


def row(number, oid, login="app/dependabot"):
    return {
        "number": number,
        "title": f"bump x to {number}",
        "author": {"is_bot": True, "login": login},
        "baseRefName": "main",
        "headRefName": f"dependabot/nuget/x-{number}",
        "headRefOid": oid,
        "headRepository": {"nameWithOwner": "acme/widgets"},
        "createdAt": "2026-12-01T00:00:00Z",
        "isCrossRepository": False,
        "mergeable": "MERGEABLE",
        "mergeStateStatus": "CLEAN"}


class APrivateRepository(unittest.TestCase):

    def setUp(self):
        self.bin = Path(temp_root(self))
        stub = self.bin / "gh"
        stub.write_text(STUB, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
        self.calls = self.bin / "calls"
        self.log = self.bin / "writes.log"
        self.run_id = 0
        self.put("STATUS", {"statuses": []})

    def put(self, name, body):
        (self.bin / f"{name}.json").write_text(json.dumps(body), encoding="utf-8", newline="\n")

    def head(self, oid, *jobs, status="completed", conclusion="success"):
        """Give the commit one workflow run holding the jobs; with no job, no run at all."""
        runs = []
        if jobs:
            self.run_id += 1
            runs = [{
                "id": self.run_id,
                "workflow_id": 10,
                "event": "pull_request",
                "run_number": 1,
                "status": status,
                "conclusion": conclusion,
                "name": "CI",
                "head_repository": {"full_name": "acme/widgets"}}]
            self.put(f"JOBS.{self.run_id}", {"total_count": len(jobs), "jobs": list(jobs)})
        self.put(f"RUNS.{oid}", {"total_count": len(runs), "workflow_runs": runs})

    def helper(self, name, *args, **more):
        env = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "STUB_DIR": self.bin.as_posix(),
            "STUB_CALLS": self.calls.as_posix(),
            "STUB_LOG": self.log.as_posix(),
            "STUB_SHA": SHA,
            "STUB_REFUSAL": REFUSAL,
            "PR_CHECKS_REREAD_SECONDS": "0",
            "GH_READ_PAUSES": "",
            **more}
        return subprocess.run(
            [BASH, str(SCRIPTS / name), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env)

    def called(self):
        return self.calls.read_text(encoding="utf-8")


class TheChecksOnMain(APrivateRepository):

    def test_refused_check_runs_are_read_as_the_jobs_and_the_statuses(self):
        self.head(SHA, job("build"), job("e2e", conclusion="failure"))
        self.put("STATUS", {"statuses": [{"context": "licence/cla", "state": "pending"}]})
        r = self.helper("pr-main-checks.sh")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(
            [
                {"name": "build", "state": "success"},
                {"name": "e2e", "state": "failure"},
                {"name": "licence/cla", "state": "pending"}],
            json.loads(r.stdout))
        self.assertIn(f"actions/runs?head_sha={SHA}", self.called())

    def test_a_failure_of_another_kind_is_not_read_elsewhere(self):
        self.head(SHA, job("build"))
        r = self.helper("pr-main-checks.sh", STUB_FAILURE="gh: HTTP 502")
        self.assertEqual(3, r.returncode, r.stderr)
        self.assertIn("HTTP 502", r.stderr)
        self.assertIn("cannot read the check runs on main", r.stderr)
        self.assertEqual("", r.stdout)
        self.assertNotIn("actions/runs", self.called())

    def test_jobs_that_cannot_be_read_print_nothing(self):
        self.head(SHA, job("build"))
        r = self.helper("pr-main-checks.sh", STUB_JOBS_EXIT="1")
        self.assertEqual(3, r.returncode, r.stderr)
        self.assertEqual("", r.stdout)

    def test_jobs_short_of_their_count_are_an_unread_list(self):
        self.head(SHA, job("build"))
        self.put(f"JOBS.{self.run_id}", {"total_count": 2, "jobs": [job("build")]})
        r = self.helper("pr-main-checks.sh")
        self.assertEqual(3, r.returncode, r.stderr)
        self.assertIn(f"the jobs of run {self.run_id} did not arrive whole", r.stderr)
        self.assertEqual("", r.stdout)

    def test_workflow_runs_short_of_their_count_exit_as_a_cut_listing(self):
        self.put(f"RUNS.{SHA}", {"total_count": 2, "workflow_runs": []})
        r = self.helper("pr-main-checks.sh")
        self.assertEqual(4, r.returncode, r.stderr)
        self.assertIn(f"the workflow runs of {SHA} are short of the count", r.stderr)
        self.assertEqual("", r.stdout)

    def test_no_workflow_run_beside_green_statuses_exits_as_a_cut_listing(self):
        self.head(SHA)
        self.put("STATUS", {"statuses": [{"context": "licence/cla", "state": "success"}]})
        r = self.helper("pr-main-checks.sh")
        self.assertEqual((4, ""), (r.returncode, r.stdout), r.stderr)


class TheOpenDependabotPullRequests(APrivateRepository):

    def test_each_row_carries_the_checks_of_its_own_head(self):
        self.put("ROWS", [row(1, OID), row(2, OTHER)])
        self.head(OID, job("build"))
        self.head(OTHER, job("build", conclusion="failure"), job("e2e", status="in_progress", conclusion=None))
        r = self.helper("pr-dependabot-list.sh")
        self.assertEqual(0, r.returncode, r.stderr)
        printed = {entry["number"]: entry["checks"] for entry in json.loads(r.stdout)}
        self.assertEqual(
            {
                1: [{"name": "build", "state": "success"}],
                2: [{"name": "build", "state": "failure"}, {"name": "e2e", "state": "pending"}]},
            printed)

    def test_the_rows_keep_the_fields_the_other_listing_gives(self):
        self.put("ROWS", [row(1, OID)])
        self.head(OID, job("build"))
        r = self.helper("pr-dependabot-list.sh")
        self.assertEqual(
            [{
                "number": 1,
                "title": "bump x to 1",
                "headRefName": "dependabot/nuget/x-1",
                "headRefOid": OID,
                "createdAt": "2026-12-01T00:00:00Z",
                "isCrossRepository": False,
                "mergeable": "MERGEABLE",
                "mergeStateStatus": "CLEAN",
                "checks": [{"name": "build", "state": "success"}]}],
            json.loads(r.stdout))

    def test_a_cancelled_duplicate_is_left_out_though_it_started_last(self):
        self.put("ROWS", [row(1, OID)])
        run = {
            "workflow_id": 10,
            "event": "pull_request",
            "status": "completed",
            "name": "CI",
            "head_repository": {"full_name": "acme/widgets"}}
        self.put("JOBS.1", {"total_count": 1, "jobs": [job("build")]})
        self.put("JOBS.2", {"total_count": 1, "jobs": [job("build", conclusion="cancelled")]})
        self.put(
            f"RUNS.{OID}",
            {
                "total_count": 2,
                "workflow_runs": [
                    {**run, "id": 1, "run_number": 1, "conclusion": "success"},
                    {**run, "id": 2, "run_number": 2, "conclusion": "cancelled"}]})
        r = self.helper("pr-dependabot-list.sh")
        self.assertEqual([{"name": "build", "state": "success"}], json.loads(r.stdout)[0]["checks"], r.stderr)
        # A job that failed before its run was cancelled is no part of the duplicate.
        self.put(
            "JOBS.2",
            {"total_count": 2, "jobs": [job("build", conclusion="cancelled"), job("lint", conclusion="failure")]})
        r = self.helper("pr-dependabot-list.sh")
        self.assertEqual(
            [{"name": "build", "state": "success"}, {"name": "lint", "state": "failure"}],
            json.loads(r.stdout)[0]["checks"],
            r.stderr)

    def test_a_head_with_no_run_has_no_checks(self):
        self.put("ROWS", [row(1, OID)])
        self.head(OID)
        r = self.helper("pr-dependabot-list.sh")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([[]], [entry["checks"] for entry in json.loads(r.stdout)])

    def test_a_failure_of_another_kind_is_not_read_elsewhere(self):
        self.put("ROWS", [row(1, OID)])
        self.head(OID, job("build"))
        r = self.helper("pr-dependabot-list.sh", STUB_FAILURE="gh: HTTP 502")
        self.assertEqual(3, r.returncode, r.stderr)
        self.assertIn("cannot list the open pull requests", r.stderr)
        self.assertEqual("", r.stdout)
        self.assertNotIn("actions/runs", self.called())

    def test_one_head_whose_jobs_cannot_be_read_prints_no_row(self):
        self.put("ROWS", [row(1, OID)])
        self.head(OID, job("build"))
        r = self.helper("pr-dependabot-list.sh", STUB_JOBS_EXIT="1")
        self.assertEqual(3, r.returncode, r.stderr)
        self.assertEqual("", r.stdout)

    def test_one_head_whose_runs_are_cut_is_an_unread_listing(self):
        # The library answers a cut listing with 4, which this helper's header gives another meaning.
        self.put("ROWS", [row(1, OID)])
        self.put(f"RUNS.{OID}", {"total_count": 2, "workflow_runs": []})
        r = self.helper("pr-dependabot-list.sh")
        self.assertEqual(3, r.returncode, r.stderr)
        self.assertIn(f"cannot read the checks of {OID}", r.stderr)
        self.assertEqual("", r.stdout)

    def test_a_head_that_is_not_a_commit_is_refused(self):
        # The second is hex to a locale whose `a-f` admits upper case, as Git Bash's en_US.UTF-8 does.
        for head in ("main", "A" * 40):
            with self.subTest(head=head):
                self.put("ROWS", [row(1, head)])
                r = self.helper("pr-dependabot-list.sh", LC_ALL="en_US.UTF-8")
                self.assertEqual(3, r.returncode, r.stderr)
                self.assertIn("did not arrive as a commit", r.stderr)
                self.assertEqual("", r.stdout)


class TheDependabotMerge(APrivateRepository):

    def setUp(self):
        super().setUp()
        self.put("VIEW", view())
        self.put("COMMITS", [commit()])
        self.put("STATE", {"headRefOid": OID, "mergeStateStatus": "CLEAN"})

    def merge(self, **more):
        return self.helper("gh-pr-merge-dependabot.sh", "7", OID, **more)

    def refused(self, result, message):
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.log.exists(), "the merge was reached anyway")

    def test_a_head_whose_jobs_are_green_merges(self):
        # The positive control: without it every refusal below passes on a helper that can no longer merge here.
        self.head(OID, job("build"), job("docs", conclusion="skipped"))
        r = self.merge()
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(
            ["pr", "merge", "--rebase", "--repo", "acme/widgets", "--match-head-commit", OID, "7"],
            self.log.read_text(encoding="utf-8").split("--\n")[1].splitlines())
        self.assertIn(f"actions/runs?head_sha={OID}", self.called())

    def test_a_failed_job_refuses(self):
        self.head(OID, job("build"), job("e2e", conclusion="failure"))
        self.refused(self.merge(), "check e2e ended FAILURE")

    def test_a_pending_job_refuses(self):
        self.head(OID, job("build"), job("e2e", status="queued", conclusion=None))
        self.refused(self.merge(), "check e2e is not settled")

    def test_a_run_still_going_refuses_though_its_jobs_settled(self):
        self.head(OID, job("build"), status="in_progress", conclusion=None)
        self.refused(self.merge(), "check CI is not settled")

    def test_a_head_with_no_run_refuses(self):
        self.head(OID)
        self.refused(self.merge(), "no check has run on this head")

    def test_only_skipped_jobs_refuse(self):
        self.head(OID, job("docs", conclusion="skipped"))
        self.refused(self.merge(), "no check succeeded")

    def test_a_merge_state_other_than_clean_refuses(self):
        self.head(OID, job("build"))
        self.put("STATE", {"headRefOid": OID, "mergeStateStatus": "BLOCKED"})
        self.refused(self.merge(), "its merge state is BLOCKED, not CLEAN")

    def test_a_head_that_moved_refuses(self):
        self.head(OID, job("build"))
        self.put("STATE", {"headRefOid": OTHER, "mergeStateStatus": "CLEAN"})
        self.refused(self.merge(), f"the head is {OTHER}, not {OID}")

    def test_a_failure_of_another_kind_refuses_and_is_not_read_elsewhere(self):
        self.head(OID, job("build"))
        self.refused(self.merge(STUB_FAILURE="gh: HTTP 502"), "cannot read the checks of pull request #7")
        self.assertNotIn("actions/runs", self.called())

    def test_jobs_that_cannot_be_read_refuse(self):
        self.head(OID, job("build"))
        self.refused(self.merge(STUB_JOBS_EXIT="1"), "cannot read the checks of pull request #7")


def left(name="e2e", conclusion="success", job_id=7):
    """A finished job GitHub leaves `in_progress` for good, as the Actions jobs give it."""
    return job(name, status="in_progress", conclusion=conclusion, job_id=job_id)


def rolled(one, **more):
    """That job's check run in a rollup, its id in the URL alone."""
    return {
        "__typename": "CheckRun",
        "name": one["name"],
        "workflowName": "CI",
        "status": one["status"].upper(),
        "conclusion": (one["conclusion"] or "").upper(),
        "startedAt": "2026-12-14T09:00:00Z",
        "detailsUrl": f"https://github.com/acme/widgets/actions/runs/1/job/{one['id']}",
        **more}


class AnUnfinishedJob(APrivateRepository):
    def setUp(self):
        super().setUp()
        self.put("VIEW", view())
        self.put("COMMITS", [commit()])

    def answered(self, *jobs, rollup=None, **run):
        """Give every read the head's jobs, over the rollup, the check runs and the jobs alike."""
        checks = [rolled(one) for one in jobs] if rollup is None else rollup
        self.calls.unlink(missing_ok=True)
        for oid in (OID, SHA):
            self.head(oid, *jobs, **run)
        self.put("ROWS", [{**row(1, OID), "statusCheckRollup": checks}])
        self.put("STATE", {"headRefOid": OID, "mergeStateStatus": "CLEAN", "statusCheckRollup": checks})
        self.put(
            "CHECKS",
            {"total_count": len(jobs), "check_runs": [{**one, "app": {"slug": "github-actions"}} for one in jobs]})

    def states(self, helper, **more):
        r = self.helper(helper, **more)
        self.assertEqual(0, r.returncode, r.stderr)
        answer = json.loads(r.stdout)
        return {check["name"]: check["state"] for check in (answer[0]["checks"] if "list" in helper else answer)}

    def merge(self, **more):
        return self.helper("gh-pr-merge-dependabot.sh", "7", OID, **more)

    ROUTES = ({"STUB_OPEN": "1"}, {})

    READS = ("pr-dependabot-list.sh", "pr-main-checks.sh")


class AJobGitHubLeftUnfinished(AnUnfinishedJob):
    """Each read settles it by its conclusion, as pr-checks.sh does, whether the token may read check runs or not."""

    def test_one_that_passed_is_green_to_every_read(self):
        for route in self.ROUTES:
            with self.subTest(route=route):
                self.answered(job("build"), left())
                for helper in self.READS:
                    self.assertEqual({"build": "success", "e2e": "success"}, self.states(helper, **route), helper)
                self.log.unlink(missing_ok=True)
                r = self.merge(**route)
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertTrue(self.log.exists())

    def test_one_that_failed_is_failed_to_every_read(self):
        for route in self.ROUTES:
            with self.subTest(route=route):
                self.answered(job("build"), left(conclusion="failure"))
                for helper in self.READS:
                    self.assertEqual("failure", self.states(helper, **route)["e2e"], helper)
                self.assertIn("check e2e ended FAILURE", self.merge(**route).stderr)
                self.assertFalse(self.log.exists())


class AnUnfinishedJobNothingSettlesYet(AnUnfinishedJob):
    """Its run goes on, its reads ran out, or a newer run stands in for it."""

    def test_one_whose_run_goes_on_is_still_pending(self):
        for route in self.ROUTES:
            with self.subTest(route=route):
                self.answered(job("build"), left(), status="in_progress", conclusion=None)
                for helper in self.READS:
                    self.assertEqual("pending", self.states(helper, **route)["e2e"], helper)
                self.assertIn("is not settled", self.merge(**route).stderr)
                self.assertFalse(self.log.exists())

    def test_one_that_failed_is_failed_though_its_run_goes_on(self):
        # Nothing a run answers makes a failed job a pass, and the night acts on a failure whatever else is pending.
        for route in self.ROUTES:
            with self.subTest(route=route):
                self.answered(job("build"), left(conclusion="failure"), status="in_progress", conclusion=None)
                for helper in self.READS:
                    self.assertEqual("failure", self.states(helper, **route)["e2e"], helper)
                self.assertFalse(self.log.exists())

    def test_it_is_found_so_by_three_reads_in_a_row(self):
        self.answered(left())
        for helper in self.READS:
            self.calls.unlink(missing_ok=True)
            self.states(helper, STUB_OPEN="1")
            # The listing reads the head's runs once more, for a fork's among them.
            reads = 4 if "list" in helper else 3
            self.assertEqual(reads, self.called().count("actions/runs?head_sha"), helper)

    def test_a_listing_out_of_time_leaves_it_pending_for_the_next(self):
        self.answered(left())
        for route, reads in zip(self.ROUTES, (1, 1)):
            with self.subTest(route=route):
                self.calls.unlink(missing_ok=True)
                self.assertEqual(
                    {"e2e": "pending"},
                    self.states("pr-dependabot-list.sh", **route, PR_DEPENDABOT_SETTLE_SECONDS="0"))
                self.assertEqual(reads, self.called().count("actions/runs?head_sha"))

    def test_a_check_still_going_costs_no_read_of_the_jobs(self):
        self.answered(job("build"), job("e2e", status="in_progress", conclusion=None, job_id=7))
        for helper in self.READS:
            self.assertEqual("pending", self.states(helper, STUB_OPEN="1")["e2e"], helper)
        self.assertIn("check e2e is not settled", self.merge(STUB_OPEN="1").stderr)
        self.assertNotIn("/jobs", self.called())

    def test_jobs_that_cannot_be_read_are_an_unread_answer(self):
        self.answered(left())
        for helper in self.READS:
            r = self.helper(helper, STUB_OPEN="1", STUB_JOBS_EXIT="1")
            self.assertEqual((3, ""), (r.returncode, r.stdout), helper)
        self.assertIn("cannot read the checks", self.merge(STUB_OPEN="1", STUB_JOBS_EXIT="1").stderr)
        self.assertFalse(self.log.exists())

    def test_one_a_newer_run_superseded_holds_nothing(self):
        # A rerun gives the job a new record, and the rollup keeps the one left unfinished beside it.
        new = job("e2e", job_id=8)
        self.answered(new, rollup=[rolled(left()), rolled(new, startedAt="2026-12-14T10:00:00Z")])
        self.assertEqual({"e2e": "success"}, self.states("pr-dependabot-list.sh", STUB_OPEN="1"))
        r = self.merge(STUB_OPEN="1")
        self.assertEqual(0, r.returncode, r.stderr)

    def test_another_apps_check_left_unfinished_is_not_settled(self):
        # No run says such a check is over, so nothing here does.
        self.answered(
            job("build"),
            rollup=[rolled(job("build")), rolled(left("CodeQL"), detailsUrl="https://github.com/acme/widgets/runs/7")])
        self.assertEqual("pending", self.states("pr-dependabot-list.sh", STUB_OPEN="1")["CodeQL"])
        self.assertIn("check CodeQL is not settled", self.merge(STUB_OPEN="1").stderr)


if __name__ == "__main__":
    unittest.main()
