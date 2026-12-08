"""gh-issue-state.sh: another repository's issue as `OPEN` or `CLOSED`, behind a stubbed `gh`."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, setUpModule  # noqa: F401

HELPER = SCRIPTS / "gh-issue-state.sh"
# The helper's own --jq filter runs over the issue, as `gh` runs it.
STUB = ('#!/usr/bin/env bash\necho "$1 $2 $3" >> "$STUB_LOG"\n[ -z "${STUB_FAIL:-}" ] || exit 1\n'
        'printf "%s" "$STUB_ISSUE" | jq -r "$4"\n')


class GhIssueState(unittest.TestCase):
    def setUp(self):
        self.bin = Path(tempfile.mkdtemp(prefix="ghstub-"))
        self.addCleanup(shutil.rmtree, self.bin, ignore_errors=True)
        self.log = self.bin / "calls"
        stub = self.bin / "gh"
        stub.write_text(STUB, encoding="utf-8", newline="\n")
        stub.chmod(0o755)

    def run_helper(self, *args, issue=None, **env_extra):
        env = {**os.environ, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "STUB_LOG": str(self.log),
               "STUB_ISSUE": json.dumps(issue or {}), **env_extra}
        return subprocess.run([BASH, str(HELPER), *args], capture_output=True, text=True, encoding="utf-8", env=env)

    def test_an_open_and_a_closed_issue_print_their_state_alone(self):
        for state in ("open", "closed"):
            with self.subTest(state=state):
                result = self.run_helper("own/api.v2", "12", issue={"state": state, "title": "x", "body": "y"})
                self.assertEqual((0, f"{state.upper()}\n"), (result.returncode, result.stdout), result.stderr)
        self.assertEqual({"api repos/own/api.v2/issues/12 --jq"},
                         set(self.log.read_text(encoding="utf-8").splitlines()))

    def test_a_closed_pull_request_is_no_closed_issue(self):
        result = self.run_helper("own/api", "12", issue={"state": "closed", "pull_request": {"url": "u"}})
        self.assertEqual((3, ""), (result.returncode, result.stdout))
        self.assertIn("own/api#12 reads 'pull request', not an open or closed issue", result.stderr)

    def test_a_read_that_fails_or_answers_out_of_shape_prints_no_state(self):
        for extra, why in (({"STUB_FAIL": "1"}, "cannot read own/api#12"), ({}, "own/api#12 reads 'null'")):
            with self.subTest(why=why):
                result = self.run_helper("own/api", "12", **extra)
                self.assertEqual((3, ""), (result.returncode, result.stdout))
                self.assertIn(why, result.stderr)

    def test_another_shape_of_argument_reads_nothing(self):
        for args, why in ((("own/api",), "usage"), (("own", "12"), "not an <owner>/<repo>"),
                          (("own/..", "12"), "not an <owner>/<repo>"),
                          (("own/api/pulls", "12"), "not an <owner>/<repo>"),
                          (("-X/api", "12"), "not an <owner>/<repo>"), (("own/api", "012"), "positive number"),
                          (("own/api", "12/comments"), "positive number")):
            with self.subTest(args=args):
                result = self.run_helper(*args)
                self.assertEqual(2, result.returncode)
                self.assertIn(why, result.stderr)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
