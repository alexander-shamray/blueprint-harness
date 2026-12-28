"""One Python version over this repository, by the payload's gate and the payload's `.harness/python-version`.

The rendered root is a sync behind the payload, so the files the manifest names are left to the drift gate."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "payload/.github/python-version-gate"))

import python_version_gate as gate  # noqa: E402  (the payload's copy, put on the path above)

# This repository's own history: what was taken from backend, and the baseline's commands as they ran.
HISTORY = {"IMPORT.md", "docs/baseline-2026-11.md"}


class ThisRepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        manifest = json.loads((ROOT / ".harness/manifest.json").read_text(encoding="utf-8"))
        cls.skip = HISTORY | set(manifest["files"])
        cls.places = gate.places(ROOT, cls.skip)

    def test_no_file_names_another_version(self) -> None:
        version = gate.expected(ROOT / "payload")
        self.assertEqual(
            [],
            [place for place in self.places if place.version != version
             and (place.path, place.line) not in self.asked_of_the_version_being_left()])

    def asked_of_the_version_being_left(self) -> set[tuple[str, int]]:
        """The `ask` rules for a hand-back script under the old version, which a session launched before the sync still
        spells: without them its script would run with no prompt."""
        path, old = "payload/.harness/settings.base.json", gate.before(ROOT / "payload")
        lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
        rules = {f"Bash(py -{old} {under}artifacts/handoff/*)" for under in ("", ".claude/worktrees/*/")}
        return {(path, at) for at, line in enumerate(lines, 1) if old and line.strip().strip('",') in rules}

    def test_the_version_being_left_still_asks_before_a_hand_back_script(self) -> None:
        self.assertEqual(2 if gate.before(ROOT / "payload") else 0, len(self.asked_of_the_version_being_left()))

    def test_the_gate_reads_every_kind_of_file_that_names_one(self) -> None:
        # Its subject, not its findings: a kind that dropped out of the scan would pass every run.
        read = {place.path for place in self.places}
        for path in (
            ".github/workflows/ci.yml",
            "payload/.github/workflows/gates.yml",
            "payload/.claude/commands/ship.md",
            "payload/.claude/scripts/pick-python.sh",
            "payload/.claude/skills/codebase-index/scripts/cbx.ps1",
            "payload/.harness/settings.base.json",
            "payload/.harness/agent-rules.md",
            "README.md",
            "setup/manifest.json",
            "payload/.github/setup-gate/site-requirements.txt",
        ):
            with self.subTest(path=path):
                self.assertIn(path, read)

    def test_every_payload_workflow_that_sets_python_up_is_read(self) -> None:
        for directory in (ROOT / ".github/workflows", ROOT / "payload/.github/workflows"):
            for file in directory.glob("*.y*ml"):
                path = file.relative_to(ROOT).as_posix()
                pins = file.read_text(encoding="utf-8").count("uses: actions/setup-python@")
                if pins and path not in self.skip:
                    with self.subTest(path=path):
                        read = [p for p in self.places if p.path == path and "python-version" in p.says]
                        self.assertEqual(pins, len(read))


if __name__ == "__main__":
    unittest.main()
