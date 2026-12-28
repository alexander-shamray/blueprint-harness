"""The private targets' list: where it is read from, what is refused, and what `sync.yml` and its sibling runs show."""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from harness_sync import private
from harness_sync.__main__ import main
from harness_sync.config import load_config
from harness_sync.pr import SyncError, SyncOutcome, _push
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
        subprocess.run(
            ["git", "-C", str(self.main), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            check=True,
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
        bad = (
            "secret-shop",
            json.dumps({"repo": "acme/secret-shop"}),
            json.dumps(["secret-shop"]),
            *(json.dumps([{**SHOP, **change}]) for change in (
                {"repo": "secret-shop"},
                {"repo": 1},
                {"checks": []},
                {"checks": "till"},
                {"checks": [1]},
                {"config": {"repo": "acme/secret-till"}},
                {"config": None},
                {"runner": "yes"},
                {"more": 1})),
            json.dumps([{"repo": "acme/secret-shop"}]),
            json.dumps([SHOP, {**SHOP, "repo": "acme/Secret-Shop", "config": {"repo": "acme/Secret-Shop"}}]))
        for text in bad:
            with self.subTest(text=text), self.assertRaises(private.PrivateError) as raised:
                private.parse(text, "the list")
            self.assertNotIn("secret", str(raised.exception).lower())

    def test_each_name_is_masked_whole_and_short(self) -> None:
        found = private.parse(json.dumps([SHOP]), "the list")
        self.assertEqual("::add-mask::acme/secret-shop\n::add-mask::secret-shop", private.mask_commands(found))


def _step(workflow: str, job: str, name: str) -> str:
    """The script of one named step, cut from the workflow."""
    found = [s for s in _jobs(WORKFLOWS / workflow)[job].split("\n      - ") if s.startswith(f"name: {name}\n")]
    if len(found) != 1:
        raise AssertionError(f"{workflow}'s {job} job has {len(found)} steps named {name!r}")
    return textwrap.dedent(found[0].split("        run: |\n", 1)[1].split("\n\n", 1)[0])


class APublicRunNamesNoneTests(unittest.TestCase):
    """The steps of `sync.yml` that read the list, cut from the workflow and run."""

    def run_step(
        self,
        job: str,
        name: str,
        env: dict[str, str],
        inputs: dict | None = None
    ) -> tuple[subprocess.CompletedProcess[str], str]:
        with tempfile.TemporaryDirectory() as scratch:
            event = Path(scratch) / "event.json"
            event.write_text(json.dumps({"inputs": inputs} if inputs else {}), encoding="utf-8")
            (Path(scratch) / "targets.json").write_text('[{"repo": "o/a"}, {"repo": "o/b"}]', encoding="utf-8")
            output = Path(scratch) / "output"
            output.touch()
            done = subprocess.run(
                [shutil.which("bash"), "-e", "-c", _step("sync.yml", job, name)],
                cwd=scratch,
                env={
                    **os.environ,
                    "GITHUB_OUTPUT": output.as_posix(),
                    "GITHUB_EVENT_PATH": event.as_posix(),
                    **env},
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False)
            return done, output.read_text(encoding="utf-8")

    def read(self, value: str, asked: str | None = None) -> tuple[subprocess.CompletedProcess[str], str]:
        inputs = None if asked is None else {"targets": asked}
        return self.run_step(
            "targets",
            "Read targets.json and count the private targets",
            {private.ENV: value},
            inputs)

    def matrix(self, value: str, asked: str | None = None) -> list[dict]:
        done, output = self.read(value, asked)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertNotIn("secret-shop", done.stdout + done.stderr + output)
        return json.loads(output.removeprefix("matrix="))

    def test_the_matrix_holds_a_private_target_by_its_place(self) -> None:
        public = [{"label": "o/a"}, {"label": "o/b"}]
        self.assertEqual(
            [*public, {"label": private.label(1), "index": 0}, {"label": private.label(2), "index": 1}],
            self.matrix(json.dumps([SHOP, TILL])))
        self.assertEqual(public, self.matrix("[]"))

    def test_a_start_with_names_covers_those_alone(self) -> None:
        both = json.dumps([SHOP, TILL])
        self.assertEqual([{"label": "o/b"}], self.matrix(both, "o/b"))
        self.assertEqual(
            [{"label": "o/a"}, {"label": private.label(2), "index": 1}],
            self.matrix(both, f" {private.label(2)},o/a "))
        self.assertEqual(4, len(self.matrix(both, "")))

    def test_a_name_no_list_has_starts_nothing_and_is_not_printed(self) -> None:
        for asked in ("acme/secret-shop", "o/a, acme/secret-shop", private.label(3), "o/a,", " "):
            with self.subTest(asked=asked):
                done, output = self.read(json.dumps([SHOP, TILL]), asked)
                self.assertEqual((1, ""), (done.returncode, output))
                self.assertIn("::error::the targets input names one no list has", done.stdout)
                self.assertNotIn("secret-shop", done.stdout + done.stderr)

    def test_no_expression_prints_what_a_start_asked_for(self) -> None:
        # A step's `env:` and script are printed in the public log, and a private name may be typed by mistake.
        text = (WORKFLOWS / "sync.yml").read_text(encoding="utf-8")
        self.assertEqual(["${{ inputs.targets != '' }}"], re.findall(r"\$\{\{[^}]*inputs[^}]*\}\}", text))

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
        self.assertLess(job.index("name: Name the target"), job.index("name: Fetch the target's main"))

    def test_each_job_whose_suite_or_check_reads_the_list_masks_it_first(self) -> None:
        for workflow, job, reader in (
            ("ci.yml", "sync-tool-suites", "unittest discover -s harness_sync/tests"),
            ("rulesets.yml", "rulesets", "harness_sync ruleset-check")
        ):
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
            gh.write_text(
                '#!/usr/bin/env bash\n[ "$2" = repos/o/harness/pulls/7 ] && printf "%s\\n" "$HEAD_REPO"\n',
                encoding="utf-8",
                newline="\n")
            gh.chmod(0o755)
            for head, code in (("o/harness", 0), ("fork/harness", 1), ("", 1)):
                with self.subTest(head=head):
                    env = {
                        **os.environ,
                        "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}",
                        "HEAD_REPO": head,
                        "GITHUB_REPOSITORY": "o/harness",
                        "PR": "7"}
                    done = subprocess.run(
                        [shutil.which("bash"), "-e", "-c", script],
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        check=False)
                    self.assertEqual(code, done.returncode, done.stdout + done.stderr)

    def test_the_guard_hands_ci_the_secret_a_called_run_does_not_inherit(self) -> None:
        self.assertIn(
            "      PRIVATE_TARGETS: ${{ secrets.PRIVATE_TARGETS }}\n",
            _jobs(WORKFLOWS / "main-red-guard.yml")["ci"] + "\n")
        self.assertRegex(
            (WORKFLOWS / "ci.yml").read_text(encoding="utf-8"),
            r"(?m)^    secrets:\n      PRIVATE_TARGETS:\n(?:        .+\n)*        required: true$")


class EveryReaderOfAPrivateTargetTests(unittest.TestCase):
    def test_the_workflows_that_can_read_one_are_the_ones_looked_at(self) -> None:
        # A workflow that joins them prints to a public log: look at every step of it before it is added here.
        secret = re.compile(r"secrets\.(PRIVATE_TARGETS|HARNESS_SYNC_TOKEN|RULESETS_READ_TOKEN)\b|secrets: inherit")
        self.assertEqual(
            {"ci.yml", "main-red-guard.yml", "python-next.yml", "rulesets.yml", "runner-watch.yml", "sync.yml"},
            {path.name for path in WORKFLOWS.glob("*.y*ml")
             if secret.search(path.read_text(encoding="utf-8"))})

    def test_no_checkout_action_takes_another_repository(self) -> None:
        # The action prints each ref it fetches and has no input that quiets git.
        steps = [step for path in sorted(WORKFLOWS.glob("*.y*ml")) for job in _jobs(path).values()
                 for step in job.split("\n      - ") if "uses: actions/checkout@" in step]
        self.assertGreater(len(steps), 5)
        self.assertEqual([], [step for step in steps if re.search(r"(?m)^\s+repository:", step)])


class TheFetchOfATargetTests(unittest.TestCase):
    """The step that fetches a target, run against a local repository that stands where github.com does."""

    BRANCH, TAG, TOKEN = "feature/secret-loyalty", "secret-v1", "invented-token"

    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(held.cleanup)
        self.root = Path(held.name).resolve()
        self.config = self.root / "gitconfig"
        self.config.write_text(
            f'[url "{self.root.as_uri()}/"]\n\tinsteadOf = https://github.com/\n'
            "[user]\n\tname = t\n\temail = t@t\n",
            encoding="utf-8")
        self.origin = self.root / "acme" / "secret-shop"
        self.origin.mkdir(parents=True)
        self.git(self.origin, "init", "-q", "-b", "main")
        for number in (1, 2):
            (self.origin / "a.txt").write_text(f"{number}\n", encoding="utf-8")
            self.git(self.origin, "add", "a.txt")
            self.git(self.origin, "commit", "-q", "-m", f"secret-subject {number}")
        self.git(self.origin, "tag", self.TAG)
        self.git(self.origin, "branch", self.BRANCH)

    def env(self) -> dict[str, str]:
        return {**os.environ, "GIT_CONFIG_GLOBAL": str(self.config), "GIT_CONFIG_NOSYSTEM": "1"}

    def git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=self.env(),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8").stdout

    def fetch(self, target: str, label: str, index: str) -> subprocess.CompletedProcess[str]:
        # The waits between tries are cut, nothing else.
        script = "sleep() { :; }\n" + _step("sync.yml", "sync", "Fetch the target's main")
        return subprocess.run(
            [shutil.which("bash"), "-e", "-c", script],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            env={
                **self.env(),
                "GH_TOKEN": self.TOKEN,
                "TARGET": target,
                "LABEL": label,
                "INDEX": index,
                "RUNNER_TEMP": self.root.as_posix(),
                "GIT_TERMINAL_PROMPT": "0"})

    def test_it_prints_the_mask_alone_and_brings_main_alone(self) -> None:
        done = self.fetch("acme/secret-shop", "private target 1", "0")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertRegex(done.stdout, r"\A::add-mask::\S+\n\Z")
        self.assertEqual("", done.stderr)
        target = self.root / "target"
        self.assertEqual("2\n", (target / "a.txt").read_text(encoding="utf-8"))
        self.assertEqual("main", self.git(target, "branch", "--show-current").strip())
        self.assertEqual("", self.git(target, "status", "--porcelain"))
        self.assertEqual(
            {"refs/heads/main", "refs/remotes/origin/main"},
            set(self.git(target, "for-each-ref", "--format=%(refname)").split()))
        self.assertEqual("1", self.git(target, "rev-list", "--count", "--all").strip())

    def test_no_token_stays_in_the_checkout(self) -> None:
        done = self.fetch("acme/secret-shop", "private target 1", "0")
        auth = done.stdout.strip().removeprefix("::add-mask::")
        self.assertGreater(len(auth), len(self.TOKEN))
        config = (self.root / "target/.git/config").read_text(encoding="utf-8")
        self.assertIn("https://github.com/acme/secret-shop", config)
        for path in (self.root / "target/.git").rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                self.assertFalse(auth.encode() in data or self.TOKEN.encode() in data, path)
        self.assertNotIn("extraheader", config.lower())

    def test_a_sync_branch_is_pushed_from_the_one_commit_it_brings(self) -> None:
        self.fetch("acme/secret-shop", "private target 1", "0")
        target = self.root / "target"
        self.git(target, "checkout", "-q", "-B", "chore/harness-sync-abcdef0")
        (target / "a.txt").write_text("3\n", encoding="utf-8")
        self.git(target, "commit", "-qam", "sync")
        with mock.patch.dict(os.environ, self.env()):
            _push(target, "chore/harness-sync-abcdef0", None)
        self.assertEqual("3", self.git(self.origin, "rev-list", "--count", "chore/harness-sync-abcdef0").strip())

    def test_a_failure_says_what_git_said_of_a_public_target_alone(self) -> None:
        self.git(self.origin, "branch", "-m", "main", "secret-trunk")
        for label, index, shown in (("private target 1", "0", False), ("acme/secret-shop", "", True)):
            with self.subTest(label=label):
                done = self.fetch("acme/secret-shop", label, index)
                self.assertEqual(1, done.returncode)
                self.assertIn(f"::error::main of {label} could not be fetched", done.stdout)
                self.assertEqual(shown, "fatal:" in done.stdout)
                if not shown:
                    self.assertNotIn("secret", done.stdout + done.stderr)


class ThePrivateLabelTests(unittest.TestCase):
    """open-pr under `--private-label`, which `sync.yml` passes for a private target alone."""

    def run_main(self, sync) -> tuple[int, str]:
        said = io.StringIO()
        with mock.patch("harness_sync.__main__.open_sync_pr", side_effect=sync), redirect_stdout(said), \
                redirect_stderr(said):
            code = main([
                "open-pr",
                "--payload",
                "p",
                "--target",
                "t",
                "--commit",
                "c" * 40,
                "--repo",
                "acme/secret-shop",
                "--private-label",
                "private target 2"])
        return code, said.getvalue()

    def test_a_refused_config_prints_its_kind_and_the_targets_number(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "config.json"
            path.write_text('{"secret-key": 1}', encoding="utf-8")
            code, said = self.run_main(lambda *a, **k: load_config(path))
        self.assertEqual(1, code)
        self.assertIn("private target 2: ConfigError", said)
        self.assertNotIn("secret", said)

    def test_no_error_and_no_outcome_prints_more(self) -> None:
        def noisy(*args, **kwargs):
            print("secret-path")
            raise KeyError("secret-key")

        for sync, code, wanted in (
            (noisy, 1, "KeyError"),
            (SyncError("push of secret-branch failed"), 1, "SyncError"),
            ([SyncOutcome("held", 7, [5], "secret-reason")], 0, "held")
        ):
            with self.subTest(wanted=wanted):
                done, said = self.run_main(sync)
                self.assertEqual(code, done)
                self.assertIn(f"private target 2: {wanted}", said)
                self.assertNotRegex(said, r"secret|#\d")

    def test_the_workflow_passes_it_for_a_private_target_alone_and_asked_for_a_named_start_alone(self) -> None:
        script = _step("sync.yml", "sync", "Open the sync pull request")
        for index, asked in (("0", "true"), ("0", "false"), ("", "true"), ("", "false")):
            with self.subTest(index=index, asked=asked), tempfile.TemporaryDirectory() as stubs:
                for name, text in (("python", 'printf "%s\\n" "$@"'), ("git", "echo abc")):
                    stub = Path(stubs) / name
                    stub.write_text(f"#!/usr/bin/env bash\n{text}\n", encoding="utf-8", newline="\n")
                    stub.chmod(0o755)
                env = {
                    **os.environ,
                    "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
                    "GH_TOKEN": "x",
                    "TARGET": "o/r",
                    "LABEL": "private target 1",
                    "INDEX": index,
                    "ASKED": asked,
                    "RUN_URL": "u"}
                done = subprocess.run(
                    [shutil.which("bash"), "-e", "-c", script],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(index == "0", "--private-label\nprivate target 1\n" in done.stdout)
                self.assertEqual(asked == "true", "\n--asked\n" in done.stdout)


class TheSuitesOverPrivateConfigsTests(unittest.TestCase):
    """`sync-tool-suites`' step over the private configs, run on an invented suite."""

    NAME = "The suites that read the private targets' configs, over those too"
    SUITE = """\
        import unittest
        {imports}

        class T(unittest.TestCase):
            def test_a(self):
                print("secret-print", flush=True)
                for rule in ("secret-rule", "secret-glob"):
                    with self.subTest(rule=rule):
                        self.assertEqual({wanted}, rule)
        """

    def run_step(self, wanted: str, imports: str = "from harness_sync.tests.private_configs import held"):
        with tempfile.TemporaryDirectory() as scratch:
            tests = Path(scratch) / "harness_sync/tests"
            tests.mkdir(parents=True)
            for package in (tests.parent, tests):
                (package / "__init__.py").touch()
            (tests / "private_configs.py").write_text("held = None\n", encoding="utf-8")
            (tests / "test_x.py").write_text(
                textwrap.dedent(self.SUITE).format(wanted=wanted, imports=imports),
                encoding="utf-8")
            script = f'python() {{ "{Path(sys.executable).as_posix()}" "$@"; }}\n' + _step(
                "ci.yml",
                "sync-tool-suites",
                self.NAME)
            return subprocess.run(
                [shutil.which("bash"), "-e", "-c", script],
                cwd=scratch,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                env={**os.environ, "RUNNER_TEMP": Path(scratch).as_posix()})

    def test_a_failure_prints_the_tests_name_and_nothing_it_said(self) -> None:
        done = self.run_step("None")
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn("FAIL: test_a (harness_sync.tests.test_x.T.test_a)\n", done.stdout)
        self.assertIn("::error::", done.stdout)
        self.assertNotIn("secret", done.stdout + done.stderr)

    def test_a_green_run_says_how_many_ran(self) -> None:
        done = self.run_step("rule")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertRegex(done.stdout, r"\ARan 1 test in [0-9.]+s\n\Z")

    def test_a_step_that_finds_no_suite_is_red(self) -> None:
        self.assertEqual(1, self.run_step("rule", imports="").returncode)

    def test_it_finds_every_suite_that_reads_the_list(self) -> None:
        # Another spelling of the import would leave the suite to the whole run, whose list is empty, and CI green.
        taken = re.search(
            r"grep -l '(.+?)' harness_sync/tests/test_\*\.py",
            _step("ci.yml", "sync-tool-suites", self.NAME))
        texts = {path.name: path.read_text(encoding="utf-8") for path in Path(__file__).parent.glob("test_*.py")
                 if path.name != Path(__file__).name}
        readers = {name for name, text in texts.items() if re.search(
            r"\bprivate_configs\b|\bprivate\.targets\(\)",
            text)}
        self.assertLessEqual({"test_target_configs.py", "test_private_target_names.py"}, readers)
        self.assertEqual(readers, {name for name, text in texts.items() if re.search(taken[1], text, re.MULTILINE)})

    def test_the_whole_run_reads_no_private_target(self) -> None:
        # That step prints a failure whole.
        step = next(s for s in _jobs(WORKFLOWS / "ci.yml")["sync-tool-suites"].split("\n      - ")
                    if "discover -s harness_sync/tests" in s)
        self.assertIn("PRIVATE_TARGETS: '[]'\n", step)


class TheMaskCommandTests(unittest.TestCase):
    def test_it_fails_where_the_list_cannot_be_read(self) -> None:
        with mock.patch.object(private, "targets", side_effect=private.PrivateError("PRIVATE_TARGETS is not set")), \
                mock.patch("builtins.print") as said:
            self.assertEqual(1, main(["private-mask"]))
        said.assert_called_once_with("::error::PRIVATE_TARGETS is not set")


if __name__ == "__main__":
    unittest.main()
