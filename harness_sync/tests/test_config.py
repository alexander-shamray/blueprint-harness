"""Tests for the target config loader."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from harness_sync.config import Config, ConfigError, load_config

MINIMAL = {"repo": "o/r", "task_list": ".todo/r.md"}


class ConfigTests(unittest.TestCase):
    def load(self, data: object) -> Config:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return load_config(path)

    def test_minimal_config_gets_defaults(self) -> None:
        cfg = self.load(MINIMAL)
        self.assertEqual(cfg.settings, {"env": {}, "allow": [], "deny": [], "hooks": {}})
        self.assertEqual((cfg.local, cfg.exclude), ((), ()))

    def test_full_config(self) -> None:
        cfg = self.load({**MINIMAL, "settings": {"allow": ["a"]}, "local": ["x/*"], "exclude": ["y"]})
        self.assertEqual(cfg.settings["allow"], ["a"])
        self.assertEqual(cfg.local, ("x/*",))
        self.assertEqual(cfg.exclude, ("y",))

    def test_config_rejects_unknown_key(self) -> None:
        with self.assertRaises(ConfigError) as ctx:
            self.load({**MINIMAL, "extra": 1})
        self.assertIn("extra", str(ctx.exception))

    def test_rejects_unknown_settings_key(self) -> None:
        with self.assertRaises(ConfigError) as ctx:
            self.load({**MINIMAL, "settings": {"mcp": {}}})
        self.assertIn("mcp", str(ctx.exception))

    def test_missing_required_key(self) -> None:
        with self.assertRaises(ConfigError) as ctx:
            self.load({"repo": "o/r"})
        self.assertIn("task_list", str(ctx.exception))

    def test_type_errors_name_the_key(self) -> None:
        bad = [
            ({"repo": 1, "task_list": "t"}, "repo"),
            ({**MINIMAL, "local": "x"}, "local"),
            ({**MINIMAL, "exclude": [1]}, "exclude"),
            ({**MINIMAL, "settings": []}, "settings"),
            ({**MINIMAL, "settings": {"allow": "a"}}, "allow"),
            ({**MINIMAL, "settings": {"deny": [1]}}, "deny"),
            ({**MINIMAL, "settings": {"env": {"A": 1}}}, "env"),
            ({**MINIMAL, "settings": {"hooks": {"Stop": {}}}}, "hooks"),
            ({**MINIMAL, "settings": {"hooks": {"Stop": [1]}}}, "hooks"),
            ({**MINIMAL, "settings": {"hooks": {"Stop": [{"matcher": "x"}]}}}, "hooks"),
            ({**MINIMAL, "settings": {"hooks": {"Stop": [{"hooks": [{"type": "command"}]}]}}}, "hooks"),
        ]
        for data, key in bad:
            with self.subTest(key=key):
                with self.assertRaises(ConfigError) as ctx:
                    self.load(data)
                self.assertIn(key, str(ctx.exception))

    def test_own_words_are_sha256_digests(self) -> None:
        self.assertEqual(self.load(MINIMAL).own_words, ())
        self.assertEqual(self.load({**MINIMAL, "own_words": ["ab" * 32]}).own_words, ("ab" * 32,))
        for value in ("ab" * 32, ["bluefin"], ["AB" * 32], ["ab" * 31]):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as ctx:
                    self.load({**MINIMAL, "own_words": value})
                self.assertIn("own_words", str(ctx.exception))

    def test_deps_hold_is_a_list_of_one_word_names(self) -> None:
        self.assertEqual(self.load(MINIMAL).deps_hold, ())
        self.assertEqual(self.load({**MINIMAL, "deps_hold": ["MassTransit*"]}).deps_hold, ("MassTransit*",))
        for value in ("MassTransit", [1], [""], ["left pad"], ["x", "\t"]):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as ctx:
                    self.load({**MINIMAL, "deps_hold": value})
                self.assertIn("deps_hold", str(ctx.exception))

    def test_shared_documents_are_whole_file_paths(self) -> None:
        self.assertEqual(self.load(MINIMAL).shared_documents, ())
        self.assertEqual(self.load({**MINIMAL, "shared_documents": ["docs/adr.md"]}).shared_documents, ("docs/adr.md",))
        for value in (
            "docs/adr.md",
            [1],
            [""],
            ["docs/*.md"],
            ["/docs/adr.md"],
            ["docs\\adr.md"],
            ["docs/"],
            ["./docs/adr.md"],
            ["docs/../adr.md"]
        ):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as ctx:
                    self.load({**MINIMAL, "shared_documents": value})
                self.assertIn("shared_documents", str(ctx.exception))

    def test_runner_steps_are_step_names_whole_or_by_their_opening(self) -> None:
        self.assertEqual(self.load(MINIMAL).runner_steps, ())
        named = ["Install the tools", "Run actions/checkout@*"]
        self.assertEqual(self.load({**MINIMAL, "runner_steps": named}).runner_steps, tuple(named))
        for value in ("Install", [1], [""], [" "], ["*"], ["**"], ["* tools"], ["Install **"]):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as ctx:
                    self.load({**MINIMAL, "runner_steps": value})
                self.assertIn("runner_steps", str(ctx.exception))

    def test_local_suites_are_globs_by_job_and_those_that_run_alone(self) -> None:
        self.assertEqual(self.load(MINIMAL).local_suites, {})
        named = {"ci": {"sync-tool": ["measure/test_*.py"]}, "alone": ["viewer/test_a.py"]}
        self.assertEqual(self.load({**MINIMAL, "local_suites": named}).local_suites, named)
        for value in (
            [],
            {"jobs": {}},
            {"ci": []},
            {"ci": {"sync-tool": []}},
            {"ci": {"": ["a"]}},
            {"ci": {"sync-tool": "a"}},
            {"alone": ["/a"]},
            {"alone": "a"}
        ):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as ctx:
                    self.load({**MINIMAL, "local_suites": value})
                self.assertIn("local_suites", str(ctx.exception))

    def test_the_battery_floor_is_a_whole_percent(self) -> None:
        self.assertEqual(self.load(MINIMAL).battery_floor, 30)
        self.assertEqual(self.load({**MINIMAL, "battery_floor": 0}).battery_floor, 0)
        for value in ("30", 30.0, True, -1, 101, None):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as ctx:
                    self.load({**MINIMAL, "battery_floor": value})
                self.assertIn("battery_floor", str(ctx.exception))

    def test_a_batch_part_is_a_whole_number_of_items(self) -> None:
        self.assertEqual(self.load(MINIMAL).batch_part, 15)
        self.assertEqual(self.load({**MINIMAL, "batch_part": 1}).batch_part, 1)
        for value in ("15", 15.0, True, 0, -1, None):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as ctx:
                    self.load({**MINIMAL, "batch_part": value})
                self.assertIn("batch_part", str(ctx.exception))

    def test_each_runner_step_of_this_repository_is_a_step_its_workflows_have(self) -> None:
        # One a rename left behind matches nothing, and what it named is the change's red again with no word of it.
        root, found = Path(__file__).resolve().parents[2], set()
        for path in (root / ".github" / "workflows").glob("*.yml"):
            for step in re.split(r"^ {6}- ", path.read_text(encoding="utf-8"), flags=re.M)[1:]:
                keys = dict(re.findall(r"^(?: {8})?(name|uses): (.+?)(?: # .*)?$", step, re.M))
                # GitHub shows a step by its `name`, and by what it uses only where it has none.
                shown = keys.get("name") or f"Run {keys.get('uses')}"
                found.update((shown, f"Post {shown}"))
        named = load_config(root / ".harness" / "config.json").runner_steps
        self.assertTrue(named)
        for step in named:
            with self.subTest(step):
                self.assertTrue(any(each.startswith(step[:-1]) if step.endswith("*") else each == step for each in found))

    def test_non_object_top_level(self) -> None:
        with self.assertRaises(ConfigError):
            self.load([])

    def test_invalid_json_is_config_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
