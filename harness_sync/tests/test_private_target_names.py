"""No tracked file names a private target (README.md, *The private targets*): the repository is public."""

import json
import subprocess
import unittest
from pathlib import Path

from harness_sync.tests.private_configs import held

ROOT = Path(__file__).resolve().parents[2]
OWNER = "alexander-shamray"
# Listed here too, so a private target put in `targets.json` is refused with no list to know its name by.
PUBLIC = {f"{OWNER}/{name}" for name in (
    "blueprint-harness",
    "blueprint-backend",
    "blueprint-frontend",
    "blueprint-admin",
    "guidance-assistant")}


def subjects() -> list[str]:
    """Every file git holds or would add, but a rendered copy, whose payload file is read and which the next sync
    writes again."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True).stdout.decode("utf-8").split("\0")
    return sorted({rel for rel in listed if rel and (ROOT / rel).is_file() and not (ROOT / "payload" / rel).is_file()})


def naming(rel: str, text: str, names: list[str]) -> bool:
    """Wherever the name stands, its path included, so one joined to a volume's or a config's by `-`, `_` or `.` is
    found too."""
    return any(name.casefold() in f"{rel}\n{text}".casefold() for name in names)


class PrivateTargetNames(unittest.TestCase):
    def test_the_files_read_are_the_tools_the_prose_and_the_suites(self) -> None:
        self.assertLessEqual(
            {
                "targets.json",
                "rulesets/main.json",
                ".harness/conduct.json",
                "setup/manifest.json",
                "targets/blueprint-admin.config.json",
                "docs/setup/README.md",
                "docs/setup/devops.md",
                "tools/ci-runner/ci-runner.py",
                "tools/ci-runner/compose.yml",
                "README.md",
                "docs/onboarding-a-target.md",
                "payload/docs/commands/ship.md",
                "harness_sync/tests/test_ruleset.py",
                ".claude/scripts/test_conduct_board.py"},
            set(subjects()))

    def test_a_name_is_found_in_a_path_and_joined_to_another_word(self) -> None:
        for rel, text in (
            ("targets/secret-shop.config.json", ""),
            ("a.yml", "ci-runner_Secret-Shop:"),
            ("a.md", "acme/secret-shop#3")
        ):
            with self.subTest(rel=rel, text=text):
                self.assertTrue(naming(rel, text, ["secret-shop"]))
        self.assertFalse(naming("a.md", "a private target", ["secret-shop"]))

    def test_targets_json_lists_the_public_ones_alone(self) -> None:
        listed = {entry["repo"] for entry in json.loads((ROOT / "targets.json").read_text(encoding="utf-8"))}
        self.assertEqual(PUBLIC, listed, "a private target goes in the owner's list; a public one in PUBLIC too")

    def test_no_file_names_a_private_target(self) -> None:
        names = [target.name for target in held()]
        if not names:
            self.skipTest("no private target is known here: CI reads them from PRIVATE_TARGETS")
        self.assertFalse(PUBLIC & {target.repo for target in held()})
        found = [rel for rel in subjects()
                 if naming(rel, (ROOT / rel).read_text(encoding="utf-8", errors="replace"), names)]
        self.assertEqual([], found, 'write "a private target" or an invented name')


if __name__ == "__main__":
    unittest.main()
