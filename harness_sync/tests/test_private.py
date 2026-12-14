"""The private targets' list: where it is read from, what is refused, and what `sync.yml` and its sibling runs show."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from harness_sync import private
from harness_sync.tests.test_main_red_job import _jobs

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
SHOP = {"repo": "acme/secret-shop", "checks": ["till"], "config": {"repo": "acme/secret-shop"}, "runner": True}
TILL = {"repo": "acme/secret-till", "checks": ["till"], "config": {"repo": "acme/secret-till"}}


class TheListIsReadTests(unittest.TestCase):
    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.above = Path(held.name).resolve()
        self.main = self.above / "harness"
        self.main.mkdir()
        self.file = self.above / private.FILE

    def write(self, *entries: dict) -> None:
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.main), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True)

    def test_the_file_sits_beside_the_main_checkout_from_a_worktree_too(self) -> None:
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        self.git("worktree", "add", "-q", ".claude/worktrees/w")
        self.write(SHOP, TILL)
        for root in (self.main, self.main / ".claude/worktrees/w"):
            with self.subTest(root=root.name):
                found = private.targets(root, {})
                self.assertEqual([("secret-shop", True), ("secret-till", False)], [(t.name, t.runner) for t in found])

    def test_the_secret_is_read_in_place_of_the_file(self) -> None:
        self.write(SHOP)
        found = private.targets(self.main, {private.ENV: json.dumps([TILL])})
        self.assertEqual(["acme/secret-till"], [t.repo for t in found])

    def test_an_unset_secret_raises_in_actions_whatever_the_file_holds(self) -> None:
        self.write(SHOP)
        for value in ({}, {private.ENV: " \n"}):
            with self.subTest(value=value), self.assertRaisesRegex(private.PrivateError, "PRIVATE_TARGETS is not set"):
                private.targets(self.main, {"GITHUB_ACTIONS": "true", **value})

    def test_a_missing_file_is_named(self) -> None:
        with self.assertRaisesRegex(private.PrivateError, "harness-targets.json"):
            private.targets(self.main, {})

    def test_a_secret_of_several_lines_is_refused(self) -> None:
        # GitHub masks each line by itself, so a lone `{` or `"build",` would be struck out of every log and output.
        with self.assertRaisesRegex(private.PrivateError, "more than one line"):
            private.targets(self.main, {private.ENV: json.dumps([SHOP], indent=2)})
        self.assertEqual(1, len(private.targets(self.main, {private.ENV: json.dumps([SHOP]) + "\n"})))

    def test_a_list_out_of_shape_is_refused_and_not_quoted(self) -> None:
        bad = ("secret-shop", json.dumps({"repo": "acme/secret-shop"}), json.dumps(["secret-shop"]),
               *(json.dumps([{**SHOP, **change}]) for change in (
                   {"repo": "secret-shop"}, {"repo": 1}, {"checks": []}, {"checks": "till"}, {"checks": [1]},
                   {"config": {"repo": "acme/secret-till"}}, {"config": None}, {"runner": "yes"}, {"more": 1})),
               json.dumps([{"repo": "acme/secret-shop"}]), json.dumps([SHOP, {**SHOP, "repo": "acme/Secret-Shop",
                                                                             "config": {"repo": "acme/Secret-Shop"}}]))
        for text in bad:
            with self.subTest(text=text), self.assertRaises(private.PrivateError) as raised:
                private.parse(text, "the list")
            self.assertNotIn("secret", str(raised.exception).lower())

    def test_each_name_is_masked_whole_and_short(self) -> None:
        found = private.parse(json.dumps([SHOP]), "the list")
        self.assertEqual("::add-mask::acme/secret-shop\n::add-mask::secret-shop", private.mask_commands(found))


class APublicRunNamesNoneTests(unittest.TestCase):
    """The steps of `sync.yml` that read the list, cut from the workflow and run."""

    def step(self, job: str, name: str) -> str:
        found = [s for s in _jobs(WORKFLOWS / "sync.yml")[job].split("\n      - ") if s.startswith(f"name: {name}\n")]
        self.assertEqual(1, len(found), f"sync.yml's {job} job has no step {name!r}")
        return textwrap.dedent(found[0].split("        run: |\n", 1)[1].split("\n\n", 1)[0])

    def run_step(self, job: str, name: str, env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], str]:
        with tempfile.TemporaryDirectory() as scratch:
            (Path(scratch) / "targets.json").write_text('[{"repo": "o/a"}, {"repo": "o/b"}]', encoding="utf-8")
            output = Path(scratch) / "output"
            output.touch()
            done = subprocess.run([shutil.which("bash"), "-e", "-c", self.step(job, name)], cwd=scratch,
                                  env={**os.environ, "GITHUB_OUTPUT": output.as_posix(), **env}, capture_output=True,
                                  text=True, encoding="utf-8", check=False)
            return done, output.read_text(encoding="utf-8")

    def matrix(self, value: str) -> list[dict]:
        done, output = self.run_step("targets", "Read targets.json and count the private targets", {private.ENV: value})
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertNotIn("secret-shop", done.stdout + done.stderr + output)
        return json.loads(output.removeprefix("matrix="))

    def test_the_matrix_holds_a_private_target_by_its_place(self) -> None:
        public = [{"label": "o/a"}, {"label": "o/b"}]
        self.assertEqual([*public, {"label": private.label(1), "index": 0}, {"label": private.label(2), "index": 1}],
                         self.matrix(json.dumps([SHOP, TILL])))
        self.assertEqual(public, self.matrix("[]"))

    def test_an_unreadable_secret_still_gets_a_leg_and_the_leg_is_red(self) -> None:
        for value in ("", "not json secret-shop", '{"repo": "acme/secret-shop"}'):
            with self.subTest(value=value):
                self.assertEqual({"label": "private target 1", "index": 0}, self.matrix(value)[-1])
                done, output = self.name("private target 1", "0", value)
                self.assertEqual((1, ""), (done.returncode, output))
                self.assertIn("names no repository for private target 1", done.stdout)
                self.assertNotIn("secret-shop", done.stdout + done.stderr)

    def name(self, label: str, index: str, value: str) -> tuple[subprocess.CompletedProcess[str], str]:
        return self.run_step("sync", "Name the target", {"LABEL": label, "INDEX": index, private.ENV: value})

    def test_a_leg_masks_the_private_name_it_reads_before_it_hands_it_on(self) -> None:
        done, output = self.name("private target 2", "1", json.dumps([SHOP, TILL]))
        self.assertEqual((0, "repo=acme/secret-till\n"), (done.returncode, output), done.stderr)
        self.assertEqual(["::add-mask::acme/secret-till", "::add-mask::secret-till"], done.stdout.splitlines())
        self.assertEqual("repo=o/a\n", self.name("o/a", "", "")[1])

    def test_a_name_that_is_no_slug_reaches_no_output(self) -> None:
        done, output = self.name("private target 1", "0", json.dumps([{"repo": "a/b\nrepo=c/d"}]))
        self.assertEqual((1, ""), (done.returncode, output))

    def test_the_job_is_named_grouped_and_matrixed_by_the_label(self) -> None:
        job = _jobs(WORKFLOWS / "sync.yml")["sync"]
        self.assertIn("\n    name: sync (${{ matrix.target.label }})\n", job)
        self.assertIn("\n      group: harness-sync-${{ matrix.target.label }}\n", job)
        self.assertEqual({"label", "index"}, set(re.findall(r"matrix\.target\.(\w+)", job)))
        self.assertLess(job.index("name: Name the target"), job.index("uses: actions/checkout"))

    def test_each_job_whose_suite_or_check_reads_the_list_masks_it_first(self) -> None:
        for workflow, job, reader in (("ci.yml", "sync-tool", "unittest discover -s harness_sync/tests"),
                                      ("rulesets.yml", "rulesets", "harness_sync ruleset-check")):
            with self.subTest(workflow=workflow):
                text = _jobs(WORKFLOWS / workflow)[job]
                self.assertLess(text.index("harness_sync private-mask"), text.index(reader))

    def test_the_guard_refuses_a_forks_pull_request_before_its_code_runs(self) -> None:
        # The guard runs on `main`, where a secret GitHub keeps from a fork's own runs would reach the fork's suites.
        job = _jobs(WORKFLOWS / "main-red-guard.yml")["decide"]
        name = "name: The pull request's head is in this repository\n"
        self.assertLess(job.index(name), job.index("uses: actions/checkout"))
        script = textwrap.dedent(job.split(name, 1)[1].split("        run: |\n", 1)[1].split("\n\n", 1)[0])
        with tempfile.TemporaryDirectory() as stub:
            gh = Path(stub) / "gh"
            gh.write_text('#!/usr/bin/env bash\n[ "$2" = repos/o/harness/pulls/7 ] && printf "%s\\n" "$HEAD_REPO"\n',
                          encoding="utf-8", newline="\n")
            gh.chmod(0o755)
            for head, code in (("o/harness", 0), ("fork/harness", 1), ("", 1)):
                with self.subTest(head=head):
                    env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", "HEAD_REPO": head,
                           "GITHUB_REPOSITORY": "o/harness", "PR": "7"}
                    done = subprocess.run([shutil.which("bash"), "-e", "-c", script], env=env, capture_output=True,
                                          text=True, encoding="utf-8", check=False)
                    self.assertEqual(code, done.returncode, done.stdout + done.stderr)

    def test_the_guard_hands_ci_the_secret_a_called_run_does_not_inherit(self) -> None:
        self.assertIn("      PRIVATE_TARGETS: ${{ secrets.PRIVATE_TARGETS }}\n",
                      _jobs(WORKFLOWS / "main-red-guard.yml")["ci"] + "\n")
        self.assertRegex((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"),
                         r"(?m)^    secrets:\n      PRIVATE_TARGETS:\n(?:        .+\n)*        required: true$")


class TheMaskCommandTests(unittest.TestCase):
    def test_it_fails_where_the_list_cannot_be_read(self) -> None:
        from harness_sync.__main__ import main

        with mock.patch.object(private, "targets", side_effect=private.PrivateError("PRIVATE_TARGETS is not set")), \
                mock.patch("builtins.print") as said:
            self.assertEqual(1, main(["private-mask"]))
        said.assert_called_once_with("::error::PRIVATE_TARGETS is not set")


if __name__ == "__main__":
    unittest.main()
