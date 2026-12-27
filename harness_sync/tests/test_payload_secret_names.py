"""No payload file assigns a credential-shaped name a quoted literal, which a target's secret scan refuses.

A target cannot mend the line, since the file is managed; short of allowing the path, its syncs stay red.
"""

import re
import unittest
from pathlib import Path

PAYLOAD = Path(__file__).resolve().parents[2] / "payload"
# The rule `credential-assignment` of blueprint-backend's secret scan, restated: no payload gate carries it.
WORDS = (r"passwd|password(?!less)|pwd|secret|token|api[_\-]?key|apikey|client[_\-]?secret|connection[_\-]?string|"
         r"conn[_\-]?str")
ASSIGNED = re.compile(
    rf"[\"']?\b[A-Za-z0-9_.\-]*(?:{WORDS})[A-Za-z0-9_.\-]*\b[\"']?\s*[:=]\s*([\"'])(?P<value>[^\"'\r\n]{{8,}})\1",
    re.IGNORECASE)
# A value that only names a variable or runs a command carries no literal.
REFERENCE = re.compile(r"\$\w+|\$\{\w+\}|\$\([^)]*\)")


def assigned(text):
    """The lines of `text`, numbered from 1, that the rule reads as a credential."""
    return [number for number, line in enumerate(text.splitlines(), 1)
            for match in ASSIGNED.finditer(line) if not REFERENCE.fullmatch(match["value"].strip())]


class ThePayloadsNames(unittest.TestCase):

    def test_no_file_assigns_a_credential_shaped_name_a_literal(self):
        read, found = set(), []
        for path in sorted(p for p in PAYLOAD.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            name = path.relative_to(PAYLOAD).as_posix()
            read.add(name)
            found += [f"{name}:{line}" for line in assigned(path.read_text(encoding="utf-8"))]
        self.assertLessEqual(
            {
                ".claude/scripts/gh-checks-actions.sh",
                ".claude/scripts/test_dispatch_run.py",
                ".github/workflows/gates.yml"},
            read)
        self.assertEqual([], found, "rename it, or build the value at run time")

    def test_the_rule_reads_the_shapes_that_turned_a_sync_red(self):
        value = "not a credential"
        for line in (f"REFUSED_TOKEN='{value}'", f'{{"ANTHROPIC_API_KEY": "{value}"}}', f'client_secret = "{value}"'):
            with self.subTest(line=line):
                self.assertEqual([2], assigned(f"first\n{line}\n"))

    def test_the_rule_passes_a_plain_name_a_reference_and_a_short_value(self):
        for line in ("READ_REFUSAL='not a credential'", 'GH_TOKEN="${GITHUB_PAT}"', "token = 'short'"):
            with self.subTest(line=line):
                self.assertEqual([], assigned(line))


if __name__ == "__main__":
    unittest.main()
