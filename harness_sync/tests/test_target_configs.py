"""The copies of the targets' configs under `targets/` render against the real base, and `sync.yml` judges a
private target's own (plan 5 Task 5, plan 6 Task 4)."""

import json
import os
import re
import shutil
import subprocess
import sys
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
# Admin's settings.json at 38815924 denies these and the base does not; its `Edit` denies went as frontend's did.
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
                self.assertEqual(
                    [],
                    [rule for rule in raw.get("settings", {}).get("deny", [])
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


class CopiesHoldNoOwnWords(unittest.TestCase):
    def test_no_copy_publishes_the_digests_a_guess_confirms(self) -> None:
        for path in (ROOT / "targets").glob("*.config.json"):
            with self.subTest(path=path.name):
                self.assertNotIn("own_words", json.loads(path.read_text(encoding="utf-8")))


class SyncJudgesAPrivateConfigTests(unittest.TestCase):
    """No workflow may write the owner's list, so a private target's leg runs the suites over the config the target has.
    The step is cut from the workflow and run on an invented suite; `test_copies.py` has the public targets'."""

    STEP = "Judge a private target's own config"
    HELD = json.dumps([
        {"repo": "o/a", "config": {}},
        {"repo": "o/secret-shop", "config": {"runner_steps": ["secret-old"], "own_words": ["ab" * 32]}}])
    SUITE = """\
        import json
        import os
        import unittest
        from harness_sync.tests.private_configs import config_paths

        class T(unittest.TestCase):
            def test_a(self):
                [entry] = json.loads(os.environ["PRIVATE_TARGETS"])
                with self.subTest(entry=entry):
                    self.assertNotIn("secret-bad", entry["config"].get("local", []), entry)
        """

    def step(self) -> str:
        found = [s for s in _jobs(ROOT / ".github/workflows/sync.yml")["sync"].split("\n      - ")
                 if s.startswith(f"name: {self.STEP}\n")]
        self.assertEqual(1, len(found), "sync.yml's sync job has no such step")
        return found[0]

    def run_step(self, live: str | None, index: str = "1", suite: str = SUITE) -> subprocess.CompletedProcess[str]:
        bash = shutil.which("bash")
        self.assertIsNotNone(bash, "bash is what the step runs under")
        script = textwrap.dedent(self.step().split("        run: |\n", 1)[1].split("\n\n", 1)[0])
        with tempfile.TemporaryDirectory() as scratch:
            tests = Path(scratch) / "harness_sync/tests"
            tests.mkdir(parents=True)
            for package in (tests.parent, tests):
                (package / "__init__.py").touch()
            (tests / "private_configs.py").write_text("config_paths = None\n", encoding="utf-8")
            (tests / "test_x.py").write_text(textwrap.dedent(suite), encoding="utf-8")
            if live is not None:
                path = Path(scratch) / "target/.harness/config.json"
                path.parent.mkdir(parents=True)
                path.write_text(live, encoding="utf-8")
            return subprocess.run(
                [bash, "-e", "-c", f'python() {{ "{Path(sys.executable).as_posix()}" "$@"; }}\n{script}'],
                cwd=scratch,
                env={
                    **os.environ,
                    "LABEL": "private target 2",
                    "INDEX": index,
                    "PRIVATE_TARGETS": self.HELD,
                    "RUNNER_TEMP": Path(scratch).as_posix()},
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False)

    def test_a_config_that_moved_is_a_notice_on_a_green_leg(self) -> None:
        done = self.run_step('{"runner_steps": ["secret-new"]}')
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertRegex(done.stdout, r"(?m)^::notice::private target 2 is synced, and its config has moved")
        self.assertIn("Ran 1 test in", done.stdout)
        self.assertNotIn("::error::", done.stdout)
        self.assertNotIn("secret-", done.stdout + done.stderr)

    def test_a_config_the_list_still_holds_says_nothing_of_it(self) -> None:
        # The list may keep `own_words` and the target drop them, or the other way about.
        done = self.run_step('{"runner_steps": ["secret-old"]}')
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertNotIn("::notice::", done.stdout)

    def test_a_config_a_suite_refuses_is_red_and_names_neither(self) -> None:
        for live in ('{"local": ["secret-bad"]}', '{"secret-key": '):
            with self.subTest(live=live):
                done = self.run_step(live)
                self.assertEqual(1, done.returncode, done.stdout + done.stderr)
                self.assertRegex(done.stdout, r"(?m)^::error::private target 2")
                self.assertNotIn("secret-", done.stdout + done.stderr)
        self.assertIn("FAIL: test_a (", self.run_step('{"local": ["secret-bad"]}').stdout)

    def test_the_first_private_target_is_judged_too(self) -> None:
        # Its index is 0, which a workflow expression reads as an empty string.
        self.assertEqual(0, self.run_step("{}", "0").returncode)
        self.assertEqual(1, self.run_step('{"local": ["secret-bad"]}', "0").returncode)

    def test_a_public_target_and_one_not_onboarded_run_no_suite(self) -> None:
        for live, index in (('{"local": ["secret-bad"]}', ""), (None, "1")):
            with self.subTest(live=live, index=index):
                done = self.run_step(live, index)
                self.assertEqual((0, ""), (done.returncode, done.stdout))

    def test_it_runs_every_suite_that_reads_a_config(self) -> None:
        self.assertEqual(1, self.run_step("{}", suite="").returncode, "a step that finds no suite is red")
        taken = re.search(r"grep -l '(.+?)' harness_sync/tests/test_\*\.py", self.step())
        texts = {path.name: path.read_text(encoding="utf-8") for path in Path(__file__).parent.glob("test_*.py")}
        readers = {name for name, text in texts.items() if re.search(r"\bconfig_paths\(self\)", text)}
        self.assertLessEqual({"test_always_loaded.py", Path(__file__).name}, readers)
        self.assertEqual(readers, {name for name, text in texts.items() if re.search(taken[1], text, re.MULTILINE)})

    def test_it_runs_after_the_sync_so_a_refused_config_costs_no_target_its_sync(self) -> None:
        job = _jobs(ROOT / ".github/workflows/sync.yml")["sync"]
        self.assertLess(job.index("harness_sync open-pr"), job.index(self.STEP))
        self.assertEqual(["PRIVATE_TARGETS"], re.findall(r"secrets\.(\w+)", self.step()))
        # A step with a condition of its own that heard a failure would run, and could pass, over a sync that failed.
        self.assertEqual(["steps.token.outputs.present == 'true'"], re.findall(r"(?m)^        if: (.+)$", self.step()))
        self.assertNotIn("continue-on-error", job)


if __name__ == "__main__":
    unittest.main()
