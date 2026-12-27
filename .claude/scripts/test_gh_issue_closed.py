"""gh-issue-closed.sh: whether an issue is open, and whether a merge into main closed it, behind a stubbed `gh`."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, setUpModule, temp_root  # noqa: F401

HELPER = SCRIPTS / "gh-issue-closed.sh"
# The helper's own --jq filter, its last argument, runs over the answer, as `gh` runs it.
STUB = ('#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$STUB_LOG"\n[ -z "${STUB_FAIL:-}" ] || exit 1\n'
        'printf "%s" "$STUB_ANSWER" | jq -r "${@: -1}"\n')
AT = "2026-12-09T02:49:10Z"


def answer(state="CLOSED", closer=None, at=AT):
    nodes = [{"createdAt": at, "closer": closer}] if state == "CLOSED" else []
    return {"data": {"repository": {"issue": {"state": state, "timelineItems": {"nodes": nodes}}}}}


def pull(merged=True, base="main"):
    return {"__typename": "PullRequest", "merged": merged, "baseRefName": base}


class GhIssueClosed(unittest.TestCase):
    def setUp(self):
        self.bin = Path(temp_root(self))
        (self.bin / "gh").write_text(STUB, encoding="utf-8", newline="\n")
        (self.bin / "gh").chmod(0o755)
        self.log = self.bin / "calls"

    def run_helper(self, *args, said=None, fail=""):
        path = os.pathsep.join((str(self.bin), os.environ["PATH"]))
        return subprocess.run(
            [BASH, str(HELPER), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=os.environ | {
                "PATH": path,
                "STUB_LOG": str(self.log),
                "STUB_ANSWER": json.dumps(said or {}),
                "STUB_FAIL": fail})

    def test_only_a_merge_into_main_is_a_landing(self):
        for said, printed in (
            (answer("OPEN"), "OPEN"),
            (answer(closer=pull()), f"LANDED {AT}"),
            (answer(closer={"__typename": "Commit"}), f"LANDED {AT}"),
            (answer(closer=None), f"CLOSED {AT}"),
            (answer(closer=pull(merged=False)), f"CLOSED {AT}"),
            (answer(closer=pull(base="release")), f"CLOSED {AT}")
        ):
            with self.subTest(said=said):
                result = self.run_helper("847", said=said)
                self.assertEqual((0, f"{printed}\n"), (result.returncode, result.stdout), result.stderr)
        self.assertIn("-F issue=847", self.log.read_text(encoding="utf-8"))

    def test_a_read_that_fails_or_answers_out_of_shape_prints_nothing(self):
        for said, fail, why in (
            (None, "1", "cannot read #847"),
            ({"data": {"repository": {"issue": None}}}, "", "#847"),
            (answer(at="yesterday"), "", "#847 reads 'CLOSED yesterday'")
        ):
            with self.subTest(why=why):
                result = self.run_helper("847", said=said, fail=fail)
                self.assertEqual((3, ""), (result.returncode, result.stdout))
                self.assertIn(why, result.stderr)

    def test_another_shape_of_argument_reads_nothing(self):
        for args, why in (
            ((), "usage"),
            (("1", "2"), "usage"),
            (("0847",), "positive number"),
            (("847/x",), "positive number"),
            (("-f",), "positive number")
        ):
            with self.subTest(args=args):
                result = self.run_helper(*args)
                self.assertEqual(2, result.returncode)
                self.assertIn(why, result.stderr)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
