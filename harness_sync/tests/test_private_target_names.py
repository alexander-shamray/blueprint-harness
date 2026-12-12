"""No file here names a private target but those a tool reads the name from (docs/onboarding-a-target.md, *What a
private target changes*)."""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OWNER = "alexander-shamray"
# Any other target is taken for a private one, so a target added later is covered until it is listed here.
PUBLIC = {f"{OWNER}/{name}" for name in ("blueprint-harness", "blueprint-backend", "blueprint-frontend",
                                         "blueprint-admin")}
# The two documents are generated from `setup/manifest.json` and `targets.json`.
READ_BY_A_TOOL = {"targets.json", "rulesets/main.json", ".harness/conduct.json", "setup/manifest.json",
                  "docs/setup/README.md", "docs/setup/devops.md", "tools/ci-runner/ci-runner.py",
                  "tools/ci-runner/compose.yml"}


def targets() -> set[str]:
    return {entry["repo"] for entry in json.loads((ROOT / "targets.json").read_text(encoding="utf-8"))}


def subjects() -> list[str]:
    """Every file git holds or would add, but the config copies and a rendered copy, whose payload file is read."""
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                            capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    return sorted({rel for rel in listed if rel and (ROOT / rel).is_file() and not rel.startswith("targets/")
                   and not (ROOT / "payload" / rel).is_file()})


def naming(rel: str, private: set[str]) -> bool:
    """Wherever the name stands, so one joined to a runner's or a volume's by `-` or `_` is found too."""
    text = f"{rel}\n{(ROOT / rel).read_text(encoding='utf-8', errors='replace')}".casefold()
    return any(repo.split("/")[1].casefold() in text for repo in private)


class PrivateTargetNames(unittest.TestCase):
    def setUp(self) -> None:
        self.private = targets() - PUBLIC
        self.assertTrue(self.private, "targets.json lists no private target")

    def test_the_files_read_are_the_prose_and_the_suites(self) -> None:
        self.assertLessEqual({"README.md", "docs/onboarding-a-target.md", "tools/ci-runner/README.md",
                              "payload/docs/commands/ship.md", "harness_sync/tests/test_ruleset.py",
                              ".claude/scripts/test_conduct_board.py"}, set(subjects()))

    def test_only_a_file_a_tool_reads_names_a_private_target(self) -> None:
        # Equal both ways: a listed file that names none any more would let a name back in unseen.
        found = {rel for rel in subjects() if naming(rel, self.private)}
        self.assertEqual(sorted(READ_BY_A_TOOL), sorted(found), 'write "a private target" or an invented name')


if __name__ == "__main__":
    unittest.main()
