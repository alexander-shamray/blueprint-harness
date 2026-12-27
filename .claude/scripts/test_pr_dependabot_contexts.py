"""A head's checks past the hundredth, which `gh pr list` leaves out unsaid and `gh pr view` pages through.

The stub `gh` answers as GitHub does: the listing holds each head's first hundred checks, and a view holds them all.
"""

import json
import unittest

from review_helpers import setUpModule  # noqa: F401
from test_pr_dependabot_reads import LIST, StubbedReads, check_run, row

PAGE = 100
STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_CALLS"
case "$1 $2" in
  "repo view") printf '%s' acme/widgets; exit 0 ;;
  "pr list") cat "$STUB_ROWS_FILE"; exit 0 ;;
  "pr view") cat "${STUB_ROWS_FILE%/*}/VIEW.$3.json"; exit "${STUB_VIEW_EXIT:-0}" ;;
esac
echo "unexpected gh call: $*" >&2; exit 9
"""


def passed(count):
    return [check_run(f"check-{n}") for n in range(1, count + 1)]


class AHeadPastTheFirstHundredChecks(StubbedReads, unittest.TestCase):

    def setUp(self):
        super().setUp()
        (self.bin / "gh").write_text(STUB, encoding="utf-8", newline="\n")

    def view(self, number, body):
        (self.bin / f"VIEW.{number}.json").write_text(json.dumps(body), encoding="utf-8", newline="\n")

    def listing(self, *rows, **more):
        """Each row as a view gives it, and in the listing with its checks cut at the hundredth."""
        for whole in rows:
            self.view(whole["number"], whole)
        cut = [{**whole, "statusCheckRollup": whole["statusCheckRollup"][:PAGE]} for whole in rows]
        return self.run_helper(LIST, rows=cut, **more)

    def listed(self, *rows):
        result = self.listing(*rows)
        self.assertEqual(0, result.returncode, result.stderr)
        return {printed["number"]: printed for printed in json.loads(result.stdout)}

    def views(self):
        return [line for line in self.calls.read_text(encoding="utf-8").splitlines() if line.startswith("pr view")]

    def test_check_101_is_listed_with_its_state(self):
        for last, state in (
            (check_run("last", conclusion="FAILURE"), "failure"),
            (check_run("last", status="IN_PROGRESS", conclusion=None), "pending")
        ):
            with self.subTest(state=state):
                checks = self.listed(row(7, checks=[*passed(PAGE), last]))[7]["checks"]
                self.assertEqual(PAGE + 1, len(checks))
                self.assertEqual({"name": "last", "state": state}, checks[-1])

    def test_a_cancelled_run_at_100_yields_to_its_replacement_at_101(self):
        def gates(second, conclusion):
            return {
                **check_run("gates", conclusion=conclusion),
                "workflowName": "Gates",
                "startedAt": f"2026-12-10T01:00:0{second}Z"}
        checks = self.listed(row(7, checks=[*passed(PAGE - 1), gates(0, "CANCELLED"), gates(5, "SUCCESS")]))[7]["checks"]
        self.assertEqual(["success"], [check["state"] for check in checks if check["name"] == "gates"])

    def test_only_a_head_at_the_hundredth_is_read_again(self):
        printed = self.listed(
            row(1, checks=passed(PAGE - 1)),
            row(2, checks=passed(PAGE)),
            row(3, checks=passed(PAGE + 1)),
            row(4))
        self.assertEqual(
            {1: PAGE - 1, 2: PAGE, 3: PAGE + 1, 4: 0},
            {number: len(entry["checks"]) for number, entry in printed.items()})
        self.assertEqual(["2", "3"], [line.split()[2] for line in self.views()])
        for line in self.views():
            self.assertIn("--repo acme/widgets", line)

    def test_a_head_that_moved_between_the_reads_is_listed_as_the_second_found_it(self):
        # The checks of one commit under the oid of another would merge, or rerun, what nobody read.
        moved = {
            **row(7, checks=[check_run("fresh", status="QUEUED", conclusion=None)]),
            "headRefOid": "d" * 40,
            "mergeStateStatus": "BLOCKED"}
        self.view(7, moved)
        result = self.run_helper(LIST, rows=[row(7, checks=passed(PAGE))])
        self.assertEqual(0, result.returncode, result.stderr)
        printed = json.loads(result.stdout)[0]
        self.assertEqual(
            ("d" * 40, "BLOCKED", [{"name": "fresh", "state": "pending"}]),
            (printed["headRefOid"], printed["mergeStateStatus"], printed["checks"]))

    def test_a_second_read_that_fails_is_an_unread_listing(self):
        self.assert_exit(
            self.listing(row(7, checks=passed(PAGE)), STUB_VIEW_EXIT="1"),
            3,
            "cannot read the checks of pull request #7")

    def test_a_second_read_that_is_not_the_row_is_an_unread_listing(self):
        for body in ([], {"message": "Not Found"}, row(8, checks=passed(PAGE)), {**row(7), "statusCheckRollup": None}):
            with self.subTest(body=str(body)[:40]):
                self.view(7, body)
                self.assert_exit(self.run_helper(LIST, rows=[row(7, checks=passed(PAGE))]), 3, "did not arrive as")


if __name__ == "__main__":
    unittest.main()
