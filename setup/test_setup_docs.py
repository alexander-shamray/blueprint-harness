"""This repository's own setup manifest and the documents committed beside it, read by the payload's generator.

The payload's copy, not the rendered root's, which is a sync behind this commit."""

from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "payload/.github/setup-gate"))

import setup_coverage  # noqa: E402  (the payload's copy, put on the path above)
import setup_docs  # noqa: E402

GENERATE = "run `py -3.14 payload/.github/setup-gate/setup_docs.py generate`"


class ThisRepositoryTests(unittest.TestCase):
    """This repository's own manifest and the documents committed beside it."""

    def test_the_committed_documents_are_what_generate_writes(self) -> None:
        for rel, text in setup_docs.documents(ROOT).items():
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"{rel} is missing; {GENERATE}")
            self.assertEqual(
                path.read_text(encoding="utf-8"),
                text,
                f"{rel} differs from what generate writes; {GENERATE}")

    def test_every_program_the_scripts_start_is_in_the_manifest(self) -> None:
        # The gate's step does not run here, where the rendered copy is a sync behind: this is its run.
        gaps = setup_coverage.missing(ROOT)
        self.assertEqual(gaps, {}, "name each in setup/manifest.json, or under a tool's `provides`")
        self.assertIn("git", setup_coverage.programs(ROOT), "the scan reads this repository's scripts")

    def test_every_tool_says_how_to_get_it_on_each_system_it_names(self) -> None:
        tools = setup_docs.load(ROOT)["tools"]
        for name, tool in tools.items():
            for system in tool["os"]:
                with self.subTest(tool=name, system=system):
                    self.assertTrue(tool.get("install", {}).get(system) or tool.get("download") or tool.get("steps"))
            with self.subTest(tool=name):
                self.assertIn("<version>", tool["output"])

    def test_the_link_check_reads_every_download_page(self) -> None:
        # The scan's subject, not its findings: a URL pattern that stopped matching would pass every run. The weekly
        # workflow that runs it is the payload's, held by the gate's own suite.
        found = setup_docs.links(ROOT)
        for name, tool in setup_docs.load(ROOT)["tools"].items():
            if "download" in tool:
                with self.subTest(tool=name):
                    named = found[tool["download"]]
                    self.assertTrue(any(rel.startswith("docs/setup/") for rel in named), named)

    def test_the_documents_keep_prose_to_the_generators_wrap(self) -> None:
        unwrappable = re.compile(r"^\s*(?:\||#|```)")
        for rel, text in setup_docs.documents(ROOT).items():
            fenced = False
            for number, line in enumerate(text.splitlines(), start=1):
                if line.startswith("```"):
                    fenced = not fenced
                if fenced or unwrappable.match(line):
                    continue
                width = len(re.sub(r"https?://\S+", "u", line))
                self.assertLessEqual(width, setup_docs.WRAP, f"{rel}:{number}")

    def test_the_generators_wrap_is_the_comment_gates_prose_limit(self) -> None:
        gate = ROOT / "payload/.github/comment-gate/comment_gate.py"
        spec = importlib.util.spec_from_file_location("setup_comment_gate", gate)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.PROSE_LIMIT, setup_docs.WRAP)
        for columns, refused in ((120, False), (121, True)):
            with self.subTest(columns=columns):
                self.assertEqual(refused, bool(module.prose_width("a.md", "x " * 59 + "x" * (columns - 118), {1})))


if __name__ == "__main__":
    unittest.main()
