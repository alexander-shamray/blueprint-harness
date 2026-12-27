"""The code-scanning workflow as it is written: what starts it, what it asks to have read, and its own check that it
was."""

import fnmatch
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from harness_sync.tests.test_main_red_job import ROOT, _jobs, _script

CODEQL = ROOT / ".github" / "workflows" / "codeql.yml"
WORKSPACE = "/home/runner/work/h/h"
RULE = "actions/cache-poisoning/poisonable-step"
GUARD, CI = ".github/workflows/main-red-guard.yml", ".github/workflows/ci.yml"


def _tracked(*patterns: str, root: Path = ROOT) -> list[str]:
    done = subprocess.run(["git", "ls-files", "--", *patterns], cwd=root, capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


def _step(name: str) -> str:
    """The `run` script of the analyze job's step of that name."""
    return _script(_jobs(CODEQL)["analyze"].split(f"      - name: {name}\n", 1)[1])


def _filter() -> list[str]:
    """The `pull_request` trigger's `paths`."""
    found = re.search(r"(?m)^  pull_request:\n    paths:\n((?:      - '[^']+'\n)+)", CODEQL.read_text(encoding="utf-8"))
    if found is None:
        raise AssertionError("codeql.yml spells no pull_request paths")
    return re.findall(r"'([^']+)'", found.group(1))


def _files() -> dict[str, list[str]]:
    """Each language's `files`, the patterns its last step holds the database to."""
    legs = re.findall(r"(?ms)^          - language: (\w+)\n.*?^            files: (.+?)$", _jobs(CODEQL)["analyze"])
    return {language: files.strip("'").split() for language, files in legs}


class WhatItReads(unittest.TestCase):
    def test_both_languages_hold_their_payload_files(self) -> None:
        files = _files()
        self.assertEqual({"actions", "python"}, set(files))
        for language, patterns in files.items():
            with self.subTest(language=language):
                self.assertTrue([path for path in _tracked(*patterns) if path.startswith("payload/")])

    def test_every_workflow_action_and_python_file_is_held(self) -> None:
        held = {path for patterns in _files().values() for path in _tracked(*patterns)}
        wanted = {path for path in _tracked() if path.endswith((".py", ".pyi", ".pyw"))
                  or re.search(r"(^|/)(\.github/workflows/[^/]+|action)\.ya?ml$", path)}
        self.assertEqual(set(), wanted - held)

    def test_an_action_added_anywhere_is_held(self) -> None:
        # None is tracked today, so the case above holds nothing of one.
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(["git", "init", "-q"], cwd=temp, check=True)
            added = ["action.yml", "payload/.github/actions/x/action.yaml", "payload/reaction.yml"]
            for path in added:
                Path(temp, path).parent.mkdir(parents=True, exist_ok=True)
                Path(temp, path).write_text("name: x\n", encoding="utf-8", newline="\n")
            subprocess.run(["git", "add", "."], cwd=temp, check=True)
            self.assertEqual(added[:2], _tracked(*_files()["actions"], root=Path(temp)))

    def test_a_pull_request_touching_a_held_file_starts_it(self) -> None:
        # `fnmatch` lets one star cross a `/` as a filter's double star does, so each pattern must spell the double.
        patterns = _filter()
        self.assertTrue(all("**" in pattern for pattern in patterns), patterns)
        for path in (path for held in _files().values() for path in _tracked(*held)):
            self.assertTrue(any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns), path)

    def test_each_path_asked_for_is_a_pattern(self) -> None:
        # A plain directory among them replaces the root as the place walked, so a pattern beside it finds nothing else.
        asked = re.search(r"(?m)^              paths:\n((?:                - .+\n)+)", _jobs(CODEQL)["analyze"])
        self.assertIsNotNone(asked, "the actions leg spells no paths")
        paths = [line.strip()[2:].strip("'") for line in asked.group(1).splitlines()]
        self.assertIn("payload/.github/workflows/**", paths)
        self.assertEqual([], [path for path in paths if "*" not in path])

    def test_the_suite_is_the_default_the_targets_run(self) -> None:
        self.assertNotRegex(_jobs(CODEQL)["analyze"], r"(?m)^\s+(queries|query-filters|packs|paths-ignore):")


def _result(rule: str = RULE, path: str = CI, triggers: tuple = (("workflow_dispatch", GUARD),)) -> dict:
    """This rule's result as the analysis writes it: links to the ref and to each trigger, then a bare location."""
    def at(uri: str) -> dict:
        return {"physicalLocation": {"artifactLocation": {"uri": uri}}}
    linked = (("inputs.ref", path), *triggers)
    links = [{"id": n, **at(uri), "message": {"text": text}} for n, (text, uri) in enumerate(linked, 1)]
    return {"ruleId": rule, "locations": [at(path)], "relatedLocations": [*links, at(path)]}


class WhatIsLeftOut(unittest.TestCase):
    """What the filter leaves out rests on the guard's `cache-mode: read`, which `test_main_red_guard.py` holds."""

    def kept(self, *results: dict) -> list[dict]:
        with tempfile.TemporaryDirectory() as temp:
            sarif = Path(temp, "results", "actions.sarif")
            sarif.parent.mkdir()
            whole = {"version": "2.1.0", "runs": [{"tool": {}, "results": results}]}
            sarif.write_text(json.dumps(whole), encoding="utf-8")
            env = {**os.environ, "SARIF": sarif.parent.as_posix(), "RUNNER_TEMP": Path(temp).as_posix()}
            done = subprocess.run(
                [shutil.which("bash"), "-c", _step("Leave out what the guard's cache-mode answers")],
                env=env,
                capture_output=True,
                text=True,
                check=False)
            self.assertEqual(0, done.returncode, done.stderr)
            written = json.loads(sarif.read_text(encoding="utf-8"))
            self.assertEqual(("2.1.0", {}), (written["version"], written["runs"][0]["tool"]))
            return written["runs"][0]["results"]

    def test_the_rule_through_the_guards_trigger_is_left_out(self) -> None:
        self.assertEqual([], self.kept(_result(), _result(path=GUARD)))

    def test_everything_else_is_kept(self) -> None:
        unlinked = _result()
        del unlinked["relatedLocations"]
        cases = {
            "another rule": _result(rule="actions/untrusted-checkout/high"),
            "another workflow's trigger": _result(triggers=(("workflow_dispatch", CI),)),
            "the guard's trigger and another's": _result(
                triggers=(("workflow_dispatch", GUARD), ("workflow_dispatch", CI))),
            "the guard's trigger and another event elsewhere": _result(
                triggers=(("workflow_dispatch", GUARD), ("schedule", CI))),
            "another event of the guard": _result(triggers=(("schedule", GUARD),)),
            "the payload": _result(path="payload/x.yml", triggers=(("workflow_dispatch", f"payload/{GUARD}"),)),
            "no linked trigger": unlinked,
        }
        for name, result in cases.items():
            with self.subTest(name):
                self.assertEqual([result], self.kept(_result(), result))

    def test_no_sarif_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            env = {**os.environ, "SARIF": Path(temp).as_posix(), "RUNNER_TEMP": Path(temp).as_posix()}
            done = subprocess.run(
                [shutil.which("bash"), "-c", _step("Leave out what the guard's cache-mode answers")],
                env=env,
                capture_output=True,
                text=True,
                check=False)
        self.assertNotEqual(0, done.returncode)
        self.assertRegex(done.stderr, r"Could not open file .*/\*\.sarif")

    def test_the_filtered_file_is_the_one_uploaded(self) -> None:
        job = _jobs(CODEQL)["analyze"].split("github/codeql-action/analyze@", 1)[1]
        analyze, rest = job.split("- name: Leave out", 1)
        upload = rest.split("github/codeql-action/upload-sarif@", 1)[1].split("- name:", 1)[0]
        self.assertIn("upload: failure-only\n", analyze)
        self.assertIn("sarif_file: ${{ steps.analyze.outputs.sarif-output }}\n", upload)
        category = "category: /language:${{ matrix.language }}\n"
        self.assertIn(category, analyze)
        self.assertIn(category, upload)


class TheLastStep(unittest.TestCase):
    def run_step(self, read: list[str], files: str = "*.py") -> subprocess.CompletedProcess[str]:
        """The step's result over a repository tracking `a.py` and `payload/.claude/b.py`, the database holding
        `read`."""
        bash = shutil.which("bash")
        self.assertIsNotNone(bash, "bash is what the step runs under")
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp, "repo")
            for path in ("a.py", "payload/.claude/b.py", "c.md"):
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "-c", "core.autocrlf=false", "add", "."], cwd=repo, check=True)
            with zipfile.ZipFile(Path(temp, "src.zip"), "w") as archive:
                for path in read:
                    archive.writestr(f"{WORKSPACE}/{path}".lstrip("/"), "x = 1\n")
            # A leading `/` in an argument or variable is a path Git Bash would rewrite for a Windows program; bash's
            # own expansions leave it, so the workspace is set inside the script.
            script = f"GITHUB_WORKSPACE={WORKSPACE}\n" + _step("The analysis read every file it is here for")
            env = {
                **os.environ,
                "DATABASE": Path(temp).as_posix(),
                "FILES": files,
                "RUNNER_TEMP": Path(temp).as_posix()}
            return subprocess.run([bash, "-c", script], cwd=repo, env=env, capture_output=True, text=True, check=False)

    def test_a_whole_read_passes(self) -> None:
        done = self.run_step(["a.py", "payload/.claude/b.py", "stub/builtins.py"])
        self.assertEqual((0, "CodeQL read all 2 files\n"), (done.returncode, done.stdout), done.stderr)

    def test_a_payload_file_left_out_fails_and_is_named(self) -> None:
        done = self.run_step(["a.py"])
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn("\npayload/.claude/b.py\n", done.stdout)
        self.assertNotIn("\na.py\n", done.stdout)

    def test_patterns_that_match_nothing_fail(self) -> None:
        done = self.run_step(["a.py"], files="*.rb")
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn("git tracks no file", done.stdout)


if __name__ == "__main__":
    unittest.main()
