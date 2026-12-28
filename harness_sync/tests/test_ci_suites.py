"""This repository's `sync-tool` parts run the suites a sync's local run is to skip once they passed.

The judge is the payload's own suite, `test_ci_suites.py`, which every target runs over its config."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "payload/.claude/scripts"


def loaded():
    """The payload's judge, which imports `sync_pr` from beside it."""
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location("ci_suites_under_test", SCRIPTS / "test_ci_suites.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


class TheSyncToolParts(unittest.TestCase):
    def test_each_runs_every_suite_the_config_names_it_for(self) -> None:
        judge = loaded()
        config = json.loads((ROOT / ".harness/config.json").read_text(encoding="utf-8"))
        self.assertEqual(judge.of_checkout(ROOT, config["local_suites"]["ci"]), [])
        self.assertTrue(judge.of_checkout(ROOT, {"sync-tool-suites": [".claude/scripts/test_*.py"]}))


if __name__ == "__main__":
    unittest.main()
