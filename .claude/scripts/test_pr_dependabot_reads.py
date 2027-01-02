"""The reads a Dependabot night is built on: the open pull requests with their checks, `main`'s, and a head's files.

A pull request the night did not read is never green, so what these cases hold is each way a read can fail to be one:
a listing that is not a list, one cut at its limit, and a check state outside the words the night's table knows.
"""

import json
import os
import subprocess
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, setUpModule, temp_root  # noqa: F401
from test_dependabot_own import StubbedGh

LIST = SCRIPTS / "pr-dependabot-list.sh"
MAIN = SCRIPTS / "pr-main-checks.sh"
SHA = "c" * 40
WORDS = (
    "success",
    "skipped",
    "neutral",
    "failure",
    "cancelled",
    "timed_out",
    "action_required",
    "startup_failure",
    "stale",
    "error",
    "pending")

STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_CALLS"
case "$1 $2" in
  "repo view") printf '%s' "${STUB_OWNER-acme/widgets}"; exit "${STUB_OWNER_EXIT:-0}" ;;
  "pr list") cat "$STUB_ROWS_FILE"; exit "${STUB_ROWS_EXIT:-0}" ;;
  "api repos/"*"/commits/heads/main") printf '%s' "${STUB_HEAD-$STUB_SHA}"; exit "${STUB_HEAD_EXIT:-0}" ;;
  "api repos/"*"/actions/runs?"*) printf '%s' "$STUB_HEAD_RUNS"; exit 0 ;;
  "api repos/"*"/check-runs"*) cat "$STUB_RUNS_FILE"; exit "${STUB_RUNS_EXIT:-0}" ;;
  "api repos/"*"/status"*) cat "$STUB_STATUS_FILE"; exit "${STUB_STATUS_EXIT:-0}" ;;
esac
echo "unexpected gh call: $*" >&2; exit 9
"""


class StubbedReads:

    def setUp(self):
        self.bin = Path(temp_root(self))
        stub = self.bin / "gh"
        stub.write_text(STUB, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
        self.calls = self.bin / "calls"

    def run_helper(self, helper, *args, rows="[]", runs="", status="", **more):
        # The answers travel in files: two hundred rows overrun an environment block.
        files = {"ROWS": rows, "RUNS": runs, "STATUS": status}
        for name, body in files.items():
            text = body if isinstance(body, str) else json.dumps(body)
            (self.bin / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        env = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            **{f"STUB_{name}_FILE": (self.bin / f"{name}.json").as_posix() for name in files},
            "STUB_CALLS": self.calls.as_posix(),
            "STUB_SHA": SHA,
            "STUB_HEAD_RUNS": json.dumps({"total_count": 0, "workflow_runs": []}),
            **more}
        return subprocess.run([BASH, str(helper), *args], capture_output=True, text=True, encoding="utf-8", env=env)

    def assert_exit(self, result, code, message):
        self.assertEqual(code, result.returncode, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertEqual("", result.stdout, "a refused read still printed rows")


def check_run(name="ci", status="COMPLETED", conclusion="SUCCESS"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def status_context(name="legacy", state="SUCCESS"):
    return {"__typename": "StatusContext", "context": name, "state": state}


def row(number, login="app/dependabot", base="main", owner="acme/widgets", cross=False, checks=()):
    return {
        "number": number,
        "title": f"bump x to {number}",
        "author": {"is_bot": True, "login": login},
        "baseRefName": base,
        "headRefName": f"dependabot/nuget/x-{number}",
        "headRefOid": f"{number:040x}",
        "headRepository": None if owner is None else {"nameWithOwner": owner},
        "createdAt": "2026-12-01T00:00:00Z",
        "isCrossRepository": cross,
        "mergeable": "MERGEABLE",
        "mergeStateStatus": "CLEAN",
        "statusCheckRollup": list(checks)}


class TheOpenDependabotPullRequests(StubbedReads, unittest.TestCase):

    def listing(self, *rows, **more):
        return self.run_helper(LIST, rows=list(rows), **more)

    def listed(self, *rows):
        result = self.listing(*rows)
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout)

    def test_a_row_is_printed_with_exactly_its_fields(self):
        printed = self.listed(row(7, checks=[check_run()]))
        self.assertEqual(
            [{
                "number": 7,
                "title": "bump x to 7",
                "headRefName": "dependabot/nuget/x-7",
                "headRefOid": f"{7:040x}",
                "createdAt": "2026-12-01T00:00:00Z",
                "isCrossRepository": False,
                "mergeable": "MERGEABLE",
                "mergeStateStatus": "CLEAN",
                "checks": [{"name": "ci", "state": "success"}]}],
            printed)

    def test_the_listing_asks_for_open_dependabot_pull_requests_into_main_here(self):
        self.listed()
        asked = [line for line in self.calls.read_text(encoding="utf-8").splitlines() if line.startswith("pr list")]
        self.assertEqual(1, len(asked), asked)
        for flag in ("--repo acme/widgets", "--state open", "--author app/dependabot", "--base main", "--limit 200"):
            self.assertIn(flag, asked[0])

    def test_only_dependabot_rows_survive(self):
        # The filter is asked of GitHub and asked again here, so the output does not rest on a flag being honoured.
        printed = self.listed(row(1), row(2, login="someone"), row(3, login="dependabot"), row(4))
        self.assertEqual([1, 4], [r["number"] for r in printed])

    def test_a_base_other_than_main_is_dropped(self):
        self.assertEqual([2], [r["number"] for r in self.listed(row(1, base="release"), row(2))])

    def test_a_fork_head_row_keeps_its_cross_repository_flag(self):
        # Kept and flagged, not dropped: the night reports a fork's pull request as foreign and touches nothing.
        printed = self.listed(row(1, cross=True, owner="mallory/widgets"), row(2))
        self.assertEqual([(1, True), (2, False)], [(r["number"], r["isCrossRepository"]) for r in printed])

    def test_a_head_repository_that_is_not_this_one_is_flagged_whatever_the_flag_says(self):
        printed = self.listed(row(1, owner="mallory/widgets"), row(2, owner=None), row(3, cross=None))
        self.assertEqual([True, True, True], [r["isCrossRepository"] for r in printed])

    def test_states_are_normalised(self):
        graphql = {
            "SUCCESS": "success",
            "SKIPPED": "skipped",
            "NEUTRAL": "neutral",
            "FAILURE": "failure",
            "CANCELLED": "cancelled",
            "TIMED_OUT": "timed_out",
            "ACTION_REQUIRED": "action_required",
            "STARTUP_FAILURE": "startup_failure",
            "STALE": "stale"}
        checks = [check_run(word, conclusion=conclusion) for conclusion, word in graphql.items()]
        checks += [
            check_run("unsettled", status="IN_PROGRESS", conclusion=None),
            check_run("queued", status="QUEUED", conclusion=""),
            check_run("settled-late", status="IN_PROGRESS", conclusion="SUCCESS"),
            check_run("no-conclusion", conclusion=None),
            status_context("context-success"),
            status_context("context-error", "ERROR"),
            status_context("context-failure", "FAILURE"),
            status_context("context-pending", "PENDING"),
            status_context("context-expected", "EXPECTED")]
        states = {check["name"]: check["state"] for check in self.listed(row(1, checks=checks))[0]["checks"]}
        expected = {word: word for word in graphql.values()}
        expected.update({
            "unsettled": "pending",
            "queued": "pending",
            "settled-late": "pending",
            "no-conclusion": "pending",
            "context-success": "success",
            "context-error": "error",
            "context-failure": "failure",
            "context-pending": "pending",
            "context-expected": "pending"})
        self.assertEqual(expected, states)
        self.assertEqual(set(WORDS), set(states.values()), "a word of the vocabulary has no case")

    def test_checks_of_one_name_are_each_kept(self):
        # As the Actions jobs give them, with no start time: each workflow's newest run already.
        printed = self.listed(row(1, checks=[check_run("gates"), check_run("gates", conclusion="FAILURE")]))
        self.assertEqual(["success", "failure"], [check["state"] for check in printed[0]["checks"]])

    def test_a_check_superseded_on_the_same_head_is_listed_at_its_newest_run(self):
        # The rollup keeps a run Gates' concurrency group cancelled beside the run that superseded it.
        def started(at, **kw):
            return {**check_run("gates", **kw), "workflowName": "Gates", "startedAt": at}
        checks = [
            started("2026-12-10T01:00:00Z", conclusion="CANCELLED"),
            started("2026-12-10T01:00:05Z"),
            {**started("2026-12-10T01:00:01Z", conclusion="FAILURE"), "workflowName": "ci"}]
        printed = self.listed(row(1, checks=checks))[0]["checks"]
        self.assertEqual(sorted(["success", "failure"]), sorted(check["state"] for check in printed))

    def test_a_cancelled_duplicate_is_left_out_though_it_started_last(self):
        def of(run_id, conclusion):
            return {
                **check_run("gates", conclusion=conclusion),
                "workflowName": "Gates",
                "startedAt": f"2026-12-10T01:00:{run_id}Z",
                "detailsUrl": f"https://github.com/acme/widgets/actions/runs/{run_id}/job/1"}
        printed = self.listed(row(1, checks=[of(11, "SUCCESS"), of(12, "CANCELLED")]))
        self.assertEqual([{"name": "gates", "state": "success"}], printed[0]["checks"])

    def test_a_forks_run_at_the_head_is_left_out_before_the_newest_is_taken(self):
        def of(run_id, conclusion):
            return {
                **check_run("gates", conclusion=conclusion),
                "workflowName": "Gates",
                "startedAt": f"2026-12-10T01:00:{run_id}Z",
                "detailsUrl": f"https://github.com/acme/widgets/actions/runs/{run_id}/job/1"}

        def runs(*owners):
            listed = [{"id": 11 + n, "head_repository": {"full_name": owner}} for n, owner in enumerate(owners)]
            return json.dumps({"total_count": len(listed), "workflow_runs": listed})

        rows = [row(1, checks=[of(11, "FAILURE"), of(12, "SUCCESS")]), row(2, checks=[of(12, "SUCCESS")])]
        result = self.listing(*rows, STUB_HEAD_RUNS=runs("Acme/widgets", "someone/widgets"))
        self.assertEqual(0, result.returncode, result.stderr)
        checks = [printed["checks"] for printed in json.loads(result.stdout)]
        self.assertEqual([[{"name": "gates", "state": "failure"}], []], checks)
        self.assert_exit(self.listing(*rows, STUB_HEAD_RUNS="oops"), 3, "cannot read the checks of")

    def test_no_rollup_is_no_checks(self):
        bare = row(1)
        bare["statusCheckRollup"] = None
        self.assertEqual([], self.listed(bare)[0]["checks"])

    def test_a_state_outside_the_vocabulary_is_an_unread_listing(self):
        for check in (check_run(conclusion="SHINY"), status_context(state="SHINY"), {"__typename": "Other"}, "ci"):
            with self.subTest(check=check):
                self.assert_exit(self.listing(row(1, checks=[check])), 3, "did not arrive as")

    def test_a_listing_that_is_not_an_array_exits_3(self):
        for body in ("oops", "", '{"message": "Bad credentials"}', "[1, 2]"):
            with self.subTest(rows=body):
                self.assert_exit(self.run_helper(LIST, rows=body), 3, "did not arrive as")
        self.assert_exit(self.listing(STUB_ROWS_EXIT="1"), 3, "cannot list")

    def test_a_listing_at_the_limit_exits_4(self):
        self.assert_exit(self.listing(*[row(n) for n in range(1, 201)]), 4, "may be cut")
        self.assertEqual(199, len(self.listed(*[row(n) for n in range(1, 200)])))

    def test_a_listing_of_other_rows_at_the_limit_exits_4_too(self):
        # The cut is judged before the filter: two hundred rows that are not Dependabot's hide the one that is.
        self.assert_exit(self.listing(*[row(n, login="someone") for n in range(1, 201)]), 4, "may be cut")

    def test_any_argument_exits_2(self):
        for args in (("7",), ("--limit", "5"), ("",)):
            with self.subTest(args=args):
                self.assert_exit(self.run_helper(LIST, *args), 2, "usage:")
        self.assertFalse(self.calls.exists(), "an argument still asked GitHub something")

    def test_an_unresolved_repository_exits_2(self):
        self.assert_exit(self.listing(STUB_OWNER=""), 2, "resolved to nothing")
        self.assert_exit(self.listing(STUB_OWNER_EXIT="1"), 2, "cannot resolve this checkout")


def rest_run(name="ci", status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


def runs_page(*runs, total=None):
    return {"total_count": len(runs) if total is None else total, "check_runs": list(runs)}


def status_page(*statuses):
    return {
        "state": "success",
        "total_count": len(statuses),
        "statuses": [{"context": name, "state": state} for name, state in statuses]}


class TheChecksOnMain(StubbedReads, unittest.TestCase):

    def read(self, runs=None, status=None, **more):
        return self.run_helper(
            MAIN,
            runs=runs_page(rest_run()) if runs is None else runs,
            status=status_page() if status is None else status,
            **more)

    def checks(self, **kw):
        result = self.read(**kw)
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout)

    def test_runs_and_statuses_are_one_list(self):
        printed = self.checks(
            runs=runs_page(rest_run(), rest_run("build", conclusion="failure")),
            status=status_page(("legacy", "success")))
        self.assertEqual(
            [
                {"name": "ci", "state": "success"},
                {"name": "build", "state": "failure"},
                {"name": "legacy", "state": "success"}],
            printed)

    def test_main_is_resolved_once_and_both_reads_name_that_commit(self):
        # `heads/main`, since a bare `main` is also what a tag of that name answers to; and one commit for both
        # reads, since each resolving the branch itself would mix two heads' checks when `main` moves between them.
        self.checks()
        asked = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(4, len(asked), asked)
        self.assertIn("api repos/acme/widgets/commits/heads/main ", asked[1] + " ")
        self.assertIn(f"api repos/acme/widgets/commits/{SHA}/check-runs", asked[2])
        self.assertIn(f"api repos/acme/widgets/commits/{SHA}/status", asked[3])
        for line in asked[2:]:
            self.assertIn("--paginate", line)
        self.assertEqual(1, sum("heads/main" in line for line in asked), asked)

    def test_a_head_that_is_not_a_commit_exits_3(self):
        for head in ("", "main", "c" * 39, '{"message": "Not Found"}'):
            with self.subTest(head=head):
                self.assert_exit(self.read(STUB_HEAD=head), 3, "did not arrive as a commit")
        self.assert_exit(self.read(STUB_HEAD_EXIT="1"), 3, "cannot read the head of main")

    def test_states_are_normalised(self):
        conclusions = [word for word in WORDS if word not in ("error", "pending")]
        runs = [rest_run(word, conclusion=word) for word in conclusions]
        runs += [
            rest_run("unsettled", status="in_progress", conclusion=None),
            rest_run("queued", status="queued", conclusion=None),
            rest_run("no-conclusion", conclusion=None)]
        status = status_page(
            ("context-success", "success"),
            ("context-error", "error"),
            ("context-failure", "failure"),
            ("context-pending", "pending"))
        states = {check["name"]: check["state"] for check in self.checks(runs=runs_page(*runs), status=status)}
        expected = {word: word for word in conclusions}
        expected.update({
            "unsettled": "pending",
            "queued": "pending",
            "no-conclusion": "pending",
            "context-success": "success",
            "context-error": "error",
            "context-failure": "failure",
            "context-pending": "pending"})
        self.assertEqual(expected, states)
        self.assertEqual(set(WORDS), set(states.values()), "a word of the vocabulary has no case")

    def test_a_state_outside_the_vocabulary_is_an_unread_listing(self):
        self.assert_exit(self.read(runs=runs_page(rest_run(conclusion="shiny"))), 3, "did not arrive as")
        self.assert_exit(self.read(status=status_page(("legacy", "shiny"))), 3, "did not arrive as")

    def test_pages_are_one_listing(self):
        pages = json.dumps(runs_page(rest_run("a"), total=2)) + "\n" + json.dumps(runs_page(rest_run("b"), total=2))
        self.assertEqual(["a", "b"], [check["name"] for check in self.checks(runs=pages)])

    def test_a_listing_that_is_not_the_json_expected_exits_3(self):
        for body in ("oops", "", "[]", '{"message": "Not Found"}', '{"total_count": 1, "check_runs": ["ci"]}'):
            with self.subTest(runs=body):
                self.assert_exit(self.read(runs=body), 3, "did not arrive as")
        for body in ("oops", "", "[]", '{"message": "Not Found"}', '{"statuses": ["legacy"]}'):
            with self.subTest(status=body):
                self.assert_exit(self.read(status=body), 3, "did not arrive as")
        self.assert_exit(self.read(STUB_RUNS_EXIT="1"), 3, "cannot read")
        self.assert_exit(self.read(STUB_STATUS_EXIT="1"), 3, "cannot read")

    def test_a_listing_short_of_its_own_count_exits_4(self):
        self.assert_exit(self.read(runs=runs_page(rest_run(), total=2)), 4, "may be cut")

    def test_no_checks_at_all_is_an_empty_list(self):
        self.assertEqual([], self.checks(runs=runs_page()))

    def test_any_argument_exits_2(self):
        for args in (("7",), ("release",), ("",)):
            with self.subTest(args=args):
                self.assert_exit(self.run_helper(MAIN, *args), 2, "usage:")
        self.assertFalse(self.calls.exists(), "an argument still asked GitHub something")

    def test_an_unresolved_repository_exits_2(self):
        self.assert_exit(self.read(STUB_OWNER=""), 2, "resolved to nothing")
        self.assert_exit(self.read(STUB_OWNER_EXIT="1"), 2, "cannot resolve this checkout")


class TheFilesOfAPullRequest(StubbedGh, unittest.TestCase):

    def setUp(self):
        self.stub_gh()

    def test_every_page_s_names_are_printed_and_a_rename_s_old_one(self):
        pages = '[{"filename": "a.yml"}, {"filename": "b.yml", "previous_filename": "old.yml"}]\n[{"filename": "c"}]'
        result = self.run_helper("pr-dependabot-files.sh", "7", files=pages)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(["a.yml", "b.yml", "old.yml", "c"], json.loads(result.stdout))
        self.assertIn(
            "api repos/acme/widgets/pulls/7/files?per_page=100 --paginate",
            self.calls.read_text(encoding="utf-8"))

    def test_a_list_that_is_not_whole_is_refused(self):
        cut = [{"filename": f"f{n}"} for n in range(3000)]
        for files, code in (
            ("oops", 3),
            ("", 3),
            ([], 3),
            ({"message": "Not Found"}, 3),
            ([{"name": "x"}], 3),
            ([{"filename": None}], 3),
            (cut, 4)
        ):
            with self.subTest(files=str(files)[:40]):
                result = self.run_helper("pr-dependabot-files.sh", "7", files=files)
                self.assertEqual((code, ""), (result.returncode, result.stdout), result.stderr)

    def carried(self, payload, patch="@@ -1,2 +1,2 @@\n on: push\n-  uses: a/b@old # v4\n+  uses: a/b@new # v5", **more):
        files = [{"filename": ".github/workflows/site build.yml", "status": "modified", "patch": patch, **more}]
        result = self.run_helper("pr-dependabot-files.sh", "7", "carried", files=files, payload=payload)
        self.assertEqual(0, result.returncode, result.stderr)
        return json.loads(result.stdout)

    def test_a_pin_the_payload_already_holds_is_carried(self):
        self.assertTrue(self.carried("on: push\r\n  uses: a/b@new # v5\r\n"))
        self.assertIn(
            "api repos/alexander-shamray/blueprint-harness/contents/payload/.github/workflows/site%20build.yml",
            self.calls.read_text(encoding="utf-8"))

    def test_a_bump_the_payload_does_not_hold_whole_is_not_carried(self):
        for payload in ("  uses: a/b@old # v4\n", "  uses: a/b@new # v5\n  uses: a/b@old # v4\n", "on: push\n", ""):
            with self.subTest(payload=payload):
                self.assertFalse(self.carried(payload))

    def test_a_change_with_nothing_to_compare_is_not_carried(self):
        held = "  uses: a/b@new # v5\n"
        for more in ({"status": "added"}, {"status": "renamed"}, {"patch": None}, {"patch": "@@ -1 +0,0 @@\n-x"}):
            with self.subTest(more=more):
                self.assertFalse(self.carried(held, **more))

    def test_a_payload_that_cannot_be_read_is_exit_3(self):
        files = [{"filename": "a.yml", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        result = self.run_helper("pr-dependabot-files.sh", "7", "carried", files=files, STUB_PAYLOAD_EXIT="1")
        self.assertEqual((3, ""), (result.returncode, result.stdout), result.stderr)

    def test_bad_arguments_exit_2(self):
        for args in ((), ("7", "8"), ("7", "carried", "x"), ("7a",)):
            with self.subTest(args=args):
                self.assertEqual(2, self.run_helper("pr-dependabot-files.sh", *args).returncode)


if __name__ == "__main__":
    unittest.main()
