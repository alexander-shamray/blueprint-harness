"""The copies of the targets' configs under `targets/` render against the real base, and `sync.yml` holds each copy
to the config its target has (plan 5 Task 5, plan 6 Task 4)."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from harness_sync.apply import glob_match
from harness_sync.config import load_config
from harness_sync.render import RETIRED_DENIES, render_settings
from harness_sync.tests.private_configs import config_paths
from harness_sync.tests.test_main_red_job import _jobs

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "payload" / ".harness" / "settings.base.json"
FRONTEND = ROOT / "targets" / "blueprint-frontend.config.json"
OTHERS = (ROOT / "targets" / "blueprint-backend.config.json", ROOT / ".harness" / "config.json")

# Frontend's config adds these to the base, beside any retired deny it has yet to drop, which renders as nothing. Its
# `Edit` denies went with phase 2 of the autonomy plan, since every file they held reaches `main` only through a pull
# request; the `Bash` one stays.
FRONTEND_DENIES = ("Bash(git *--no-index*)",)

ADMIN = ROOT / "targets" / "blueprint-admin.config.json"
# Admin's settings.json at c5ec185c denies these and the base does not; its `Edit` denies went as frontend's did.
ADMIN_DENIES = ("Bash(git *--no-index*)",)
# The forms admin's ship.md grants at the pin, where host-checks.sh takes a mode; the payload's /ship grants none.
ADMIN_ALLOWS = (
    "Bash(bash .claude/scripts/host-checks.sh:*)",
    "Bash(bash .claude/scripts/spa-ci.sh)",
    "Bash(bash .claude/scripts/harness-checks.sh:*)",
    "Bash(bash .claude/scripts/npm-checks.sh:*)",
)


def real_base() -> dict:
    return json.loads(BASE.read_text(encoding="utf-8"))


class EveryConfigTests(unittest.TestCase):
    def test_every_config_is_read(self) -> None:
        # The subject is the list the check below walks: a config it missed would be checked by nothing.
        names = {path.name for path in config_paths(self)}
        self.assertLessEqual({FRONTEND.name, ADMIN.name, *(path.name for path in OTHERS)}, names)

    def test_every_target_has_its_config_here(self) -> None:
        # The name is the one `sync.yml` looks for, so a copy under another is read by the suites and held to nothing.
        targets = {entry["repo"] for entry in json.loads((ROOT / "targets.json").read_text(encoding="utf-8"))}
        copies = sorted((ROOT / "targets").glob("*.config.json"))
        self.assertEqual(targets, {load_config(path).repo for path in [*copies, ROOT / ".harness" / "config.json"]})
        for path in copies:
            self.assertEqual(path.name, load_config(path).repo.split("/")[1] + ".config.json")

    def test_every_target_is_conducted(self) -> None:
        # Held here, not in the conduct suite: the windows and macos legs run that one, and `targets.json` reaches none.
        targets, conduct = (json.loads((ROOT / rel).read_text(encoding="utf-8"))
                            for rel in ("targets.json", ".harness/conduct.json"))
        self.assertEqual(sorted(entry["repo"].split("/")[1] for entry in targets), sorted(conduct["repos"]))
        # The private ones come from the owner's list, which /conduct reads only where this says so.
        self.assertIs(True, conduct["private"])

    def test_no_configs_local_globs_take_a_payload_file(self) -> None:
        """A glob that matched a payload file would leave that file unmanaged in its target, and stale after a sync."""
        payload = ROOT / "payload"
        files = [p.relative_to(payload).as_posix() for p in payload.rglob("*") if p.is_file()]
        self.assertGreater(len(files), 100)
        self.assertTrue(glob_match(".claude/scripts/test_*_frontend.py", ".claude/scripts/test_x_frontend.py"))
        self.assertTrue(glob_match(".claude/scripts/test_*_admin.py", ".claude/scripts/test_x_admin.py"))
        for path in config_paths(self):
            for glob in load_config(path).local:
                with self.subTest(config=path.name, glob=glob):
                    self.assertEqual([], [rel for rel in files if glob_match(glob, rel)])


class FrontendConfigTests(unittest.TestCase):
    def test_frontend_config_renders(self) -> None:
        base = real_base()
        cfg = load_config(FRONTEND)
        self.assertEqual(cfg.repo, "alexander-shamray/blueprint-frontend")
        self.assertEqual(tuple(rule for rule in cfg.settings["deny"] if rule not in RETIRED_DENIES), FRONTEND_DENIES)

        rendered = render_settings(base, cfg)
        deny = rendered["permissions"]["deny"]
        self.assertEqual(len(deny), len(set(deny)))
        for entry in base["permissions"]["deny"] + list(FRONTEND_DENIES):
            with self.subTest(deny=entry):
                self.assertIn(entry, deny)
        self.assertEqual(set(), RETIRED_DENIES & set(deny))
        self.assertEqual(deny[: len(base["permissions"]["deny"])], base["permissions"]["deny"])
        self.assertIn("Bash(bash .claude/scripts/npm-checks.sh:*)", rendered["permissions"]["allow"])
        self.assertEqual(rendered["hooks"], base["hooks"])
        self.assertEqual(rendered["env"], base["env"])

    def test_the_other_configs_render_none_of_frontends_denies(self) -> None:
        """Frontend's additions live in its config alone: backend's and the harness's own settings are unchanged."""
        base = real_base()
        for path in OTHERS:
            rendered = render_settings(base, load_config(path))
            with self.subTest(config=path.name):
                self.assertFalse(set(FRONTEND_DENIES) & set(rendered["permissions"]["deny"]))
                self.assertNotIn("Bash(bash .claude/scripts/npm-checks.sh:*)", rendered["permissions"]["allow"])


class AdminConfigTests(unittest.TestCase):
    def test_admin_config_renders(self) -> None:
        base = real_base()
        cfg = load_config(ADMIN)
        self.assertEqual(cfg.repo, "alexander-shamray/blueprint-admin")
        self.assertEqual(cfg.task_list, ".todo/blueprint-admin.md")
        self.assertEqual(tuple(cfg.settings["deny"]), ADMIN_DENIES)
        self.assertEqual(tuple(cfg.settings["allow"]), ADMIN_ALLOWS)
        self.assertEqual(cfg.settings["env"], {})
        self.assertEqual(cfg.exclude, ())

        rendered = render_settings(base, cfg)
        deny = rendered["permissions"]["deny"]
        self.assertEqual(len(deny), len(set(deny)))
        self.assertEqual(deny, base["permissions"]["deny"] + list(ADMIN_DENIES))
        for entry in ADMIN_ALLOWS:
            with self.subTest(allow=entry):
                self.assertIn(entry, rendered["permissions"]["allow"])
        self.assertEqual(rendered["hooks"], base["hooks"])
        self.assertEqual(rendered["env"], base["env"])

    def test_the_other_configs_render_none_of_admins_additions(self) -> None:
        """Admin's allows are in its config alone, but for `npm-checks.sh`, which frontend holds too."""
        base = real_base()
        admin_allows = set(ADMIN_ALLOWS) - {"Bash(bash .claude/scripts/npm-checks.sh:*)"}
        self.assertTrue(admin_allows)
        for path in (*OTHERS, FRONTEND):
            rendered = render_settings(base, load_config(path))
            with self.subTest(config=path.name):
                self.assertFalse(admin_allows & set(rendered["permissions"]["allow"]))


class NoConfigDeniesAnEditTests(unittest.TestCase):
    """What a config may still deny is a command: every tracked file reaches `main` through a pull request."""

    def test_no_config_carries_an_edit_deny_or_a_manifest_list(self) -> None:
        # The subject is every config a sync applies, so a target added later is held too.
        for path in config_paths(self):
            raw = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(config=path.name):
                self.assertEqual([], [rule for rule in raw.get("settings", {}).get("deny", [])
                                      if rule.startswith("Edit(")])
                self.assertNotIn("manifests", raw)

    def test_a_config_still_holding_a_manifest_list_loads(self) -> None:
        # A target's own config drops the key in its own pull request, after a sync, so a sync must not refuse it first.
        raw = json.loads(FRONTEND.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "config.json"
            for manifests in (["package.json"], ["pom.xml"], "package.json"):
                with self.subTest(manifests=manifests):
                    path.write_text(json.dumps({**raw, "manifests": manifests}), encoding="utf-8")
                    self.assertEqual(load_config(path).repo, raw["repo"])


class SyncHoldsTheCopiesTests(unittest.TestCase):
    """A target's config changes in a pull request there, which touches nothing here, so each `Sync` leg compares the two
    files it has checked out. The step is cut from the workflow and run."""

    STEP = "Hold the harness's copy to the target's config"

    def step(self) -> str:
        found = [s for s in _jobs(ROOT / ".github/workflows/sync.yml")["sync"].split("\n      - ")
                 if s.startswith(f"name: {self.STEP}\n")]
        self.assertEqual(1, len(found), "sync.yml's sync job has no such step")
        return found[0]

    def run_step(self, copy: str | None, live: str | None, repo: str = "o/t", label: str | None = None,
                 index: str = "", private: str = "") -> subprocess.CompletedProcess[str]:
        bash = shutil.which("bash")
        self.assertIsNotNone(bash, "bash is what the step runs under")
        script = textwrap.dedent(self.step().split("        run: |\n", 1)[1].split("\n\n", 1)[0])
        with tempfile.TemporaryDirectory() as scratch:
            for rel, text in (("targets/t.config.json", copy), ("target/.harness/config.json", live)):
                if text is not None:
                    (Path(scratch) / rel).parent.mkdir(parents=True)
                    (Path(scratch) / rel).write_text(text, encoding="utf-8")
            env = {**os.environ, "TARGET": repo, "GITHUB_REPOSITORY": "o/harness", "LABEL": label or repo,
                   "INDEX": index, "PRIVATE_TARGETS": private}
            return subprocess.run([bash, "-e", "-c", script], cwd=scratch, env=env, capture_output=True, text=True,
                                  encoding="utf-8", check=False)

    def test_a_copy_that_differs_fails_and_is_named(self) -> None:
        for copy in ('{"local": []}', None, "not json"):
            with self.subTest(copy=copy):
                done = self.run_step(copy, '{"local": ["secret-name.py"]}')
                self.assertEqual(1, done.returncode, done.stderr)
                self.assertIn("targets/t.config.json", done.stdout)
                # A run's log here is public, and a target may be private.
                self.assertNotIn("secret-name", done.stdout + done.stderr)

    def test_a_private_targets_copy_is_its_entrys_config_and_a_difference_names_neither(self) -> None:
        held = json.dumps([{"repo": "o/a", "config": {}}, {"repo": "o/secret-shop", "config": {"local": ["a"]}}])
        run = {"repo": "o/secret-shop", "label": "private target 2", "index": "1"}
        live = json.dumps({"local": ["a"], "own_words": ["ab" * 32]})
        self.assertEqual(0, self.run_step(None, live, private=held, **run).returncode)
        # The file is no copy of a private target's: one put there by mistake is not what is compared.
        for copy, private, config in ((None, held, '{"local": ["b"]}'), (live, "", live), (None, held, "not json")):
            with self.subTest(private=private, config=config):
                done = self.run_step(copy, config, private=private, **run)
                self.assertEqual(1, done.returncode, done.stderr)
                self.assertIn("private target 2", done.stdout)
                self.assertNotIn("secret-shop", done.stdout + done.stderr)

    def test_a_copy_that_holds_the_same_json_passes(self) -> None:
        done = self.run_step('{"repo": "o/t", "local": ["a"]}', '{\n  "local": ["a"],\n  "repo": "o/t"\n}\n')
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def test_the_copy_leaves_out_own_words_whose_digests_a_guess_confirms(self) -> None:
        live = json.dumps({"repo": "o/t", "own_words": ["ab" * 32]})
        done = self.run_step('{"repo": "o/t"}', live)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual(1, self.run_step(live, live).returncode, "a copy that publishes the digests passed")
        for path in (ROOT / "targets").glob("*.config.json"):
            with self.subTest(path=path.name):
                self.assertNotIn("own_words", json.loads(path.read_text(encoding="utf-8")))

    def test_a_config_jq_cannot_read_is_not_a_match(self) -> None:
        done = self.run_step("not json", "not json")
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn("o/t's .harness/config.json is not JSON", done.stdout)

    def test_this_repository_and_one_not_onboarded_have_no_copy_to_hold(self) -> None:
        self.assertEqual(0, self.run_step(None, '{"local": []}', repo="o/harness").returncode)
        self.assertEqual(0, self.run_step(None, None).returncode)

    def test_it_runs_after_the_sync_so_a_stale_copy_costs_no_target_its_sync(self) -> None:
        job = _jobs(ROOT / ".github/workflows/sync.yml")["sync"]
        self.assertLess(job.index("harness_sync open-pr"), job.index(self.STEP))
        self.assertEqual(["PRIVATE_TARGETS"], re.findall(r"secrets\.(\w+)", self.step()))


if __name__ == "__main__":
    unittest.main()
