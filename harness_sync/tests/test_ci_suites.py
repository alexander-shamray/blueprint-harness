"""This repository's `sync-tool` job runs the suites a sync's local run is to skip once it passed.

The judge is the payload's own suite, `test_ci_suites.py`, which every target runs over its config."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "payload/.claude/scripts"
# `.harness/config.json` takes this as its `local_suites` once the rendered drift gate knows the key.
SYNC_TOOL = {"sync-tool": ["harness_sync/tests/test_*.py", "measure/test_*.py", "viewer/test_*.py"]}


class TheSyncToolJob(unittest.TestCase):
    def test_it_runs_each_suite_the_config_names_it_for(self) -> None:
        sys.path.insert(0, str(SCRIPTS))
        try:
            spec = importlib.util.spec_from_file_location("ci_suites_under_test", SCRIPTS / "test_ci_suites.py")
            judge = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(judge)
        finally:
            sys.path.remove(str(SCRIPTS))
        config = json.loads((ROOT / ".harness/config.json").read_text(encoding="utf-8"))
        claims = config.get("local_suites", {}).get("ci", SYNC_TOOL)
        self.assertEqual(judge.of_checkout(ROOT, claims), [])
        self.assertTrue(judge.of_checkout(ROOT, {"sync-tool": [".claude/scripts/test_*.py"]}))


if __name__ == "__main__":
    unittest.main()
