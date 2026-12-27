"""gh-issue-depends.sh: the open issues that say or said `Depends on`, with their texts, behind a stubbed `gh`."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, setUpModule, temp_root  # noqa: F401

HELPER = SCRIPTS / "gh-issue-depends.sh"
# The helper's own --jq filter runs over each page, as `gh api graphql --paginate` runs it.
STUB = ('#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> "$STUB_LOG"\n[ -z "${STUB_FAIL:-}" ] || exit 1\n'
        'printf "%s" "$STUB_PAGES" | jq -c ".[]" | jq -r "${@: -1}"\n')


def page(*issues):
    nodes = [{
        "number": number,
        "body": texts[0],
        "userContentEdits": None if edits is None else {"nodes": [{"diff": each} for each in edits]}}
             for number, texts, edits in issues]
    return {"data": {"repository": {"issues": {"pageInfo": {}, "nodes": nodes}}}}


class GhIssueDepends(unittest.TestCase):
    def run_helper(self, *args, pages=(), fail=""):
        root = Path(temp_root(self))
        (root / "gh").write_text(STUB, encoding="utf-8", newline="\n")
        (root / "gh").chmod(0o755)
        self.log = root / "calls"
        path = os.pathsep.join((str(root), os.environ["PATH"]))
        return subprocess.run(
            [BASH, str(HELPER), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=os.environ | {
                "PATH": path,
                "STUB_LOG": str(self.log),
                "STUB_PAGES": json.dumps(pages),
                "STUB_FAIL": fail})

    def test_every_page_is_one_list_of_the_issues_that_say_or_said_it(self):
        now, then = "## Depends on\r\n\r\n#7", "## depends on\n#8"
        result = self.run_helper(pages=[
            page((1, [now], None), (2, ["No more"], ["No more", None, then]), (3, ["Neither"], ["Neither"])),
            page((4, [None], []), (5, [now], []))])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [
                {"number": 1, "texts": [now]},
                {"number": 2, "texts": ["No more", "No more", then]},
                {"number": 5, "texts": [now]}],
            json.loads(result.stdout))
        self.assertIn("--paginate", self.log.read_text(encoding="utf-8").splitlines())

    def test_no_issue_is_an_empty_list(self):
        self.assertEqual("[]\n", self.run_helper(pages=[page()]).stdout)

    def test_a_failed_read_is_no_empty_list(self):
        result = self.run_helper(fail="1")
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("", result.stdout)

    def test_it_takes_no_argument(self):
        result = self.run_helper("7")
        self.assertEqual(2, result.returncode)
        self.assertIn("usage", result.stderr)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
