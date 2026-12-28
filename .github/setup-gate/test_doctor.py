"""The setup doctor on a built tree, its installs and sign-ins on fakes, and its two starting scripts on stub programs."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import doctor
import setup_docs
from test_setup_docs import Tree, manifest

HERE = Path(doctor.__file__).resolve().parent
FOUND = {"git": (0, "git version 2.45.1"), "python3.14": (0, "Python 3.14.10"), "py": (0, "Python 3.14.10")}


def runner(**answers):
    """A check's `run`: each program's answer, the good one by default, None where it is not installed."""
    known = {**FOUND, **{name.replace("python314", "python3.14"): answer for name, answer in answers.items()}}
    return lambda argv: known.get(argv[0])


class DoctorTree(Tree):
    """The harness's clone at `blueprint-harness`, the other repositories beside it."""

    def setUp(self) -> None:
        super().setUp()
        self.above = self.root
        self.root = self.above / "blueprint-harness"
        self.root.mkdir()
        for name in ("ci.yml", "targets.json", "setup"):
            shutil.move(self.above / name, self.root / name)
        (self.root / ".git").mkdir()
        for target in (
            mock.patch.object(doctor, "home", lambda root: self.above),
            mock.patch.object(doctor, "refresh_path", lambda system: None),
            mock.patch.object(doctor, "runnable", lambda line: True)
        ):
            target.start()
            self.addCleanup(target.stop)
        self.out = io.StringIO()
        redirect = contextlib.redirect_stdout(self.out)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def own(self) -> list[doctor.Repo]:
        return doctor.selected(self.root, None, False)

    def sibling(self, name: str, body: dict | None) -> None:
        (self.above / name / ".git").mkdir(parents=True)
        if body is not None:
            for rel, text in (
                ("setup/manifest.json", json.dumps({**body, "repo": f"owner/{name}"})),
                ("ci.yml", "python-version: '3.14'\n")
            ):
                path = self.above / name / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")

    def edit(self, change) -> None:
        body = manifest()
        change(body)
        self.write_manifest(body)


class SelectionTests(DoctorTree):
    def test_all_is_every_repository_in_the_index_s_order_each_beside_this_one(self) -> None:
        repos = doctor.selected(self.root, None, True)
        self.assertEqual([repo.name for repo in repos], ["blueprint-harness", "blueprint-backend", "example-backend"])
        self.assertEqual(repos[0].path, self.root)
        self.assertEqual(repos[2].path, self.above / "example-backend")

    def test_a_repository_is_named_short_or_whole_and_an_unknown_one_is_refused(self) -> None:
        for name in ("example-backend", "owner/example-backend"):
            self.assertEqual([repo.slug for repo in doctor.selected(self.root, name, False)], ["owner/example-backend"])
        with self.assertRaisesRegex(setup_docs.SetupError, "no repository 'nothing'"):
            doctor.selected(self.root, "nothing", False)

    def test_the_private_targets_of_the_owners_list_come_last(self) -> None:
        path = self.above / doctor.PRIVATE
        path.parent.mkdir()
        path.write_text(json.dumps([{"repo": "owner/secret-shop"}]), encoding="utf-8")
        self.assertEqual(
            [repo.name for repo in doctor.selected(self.root, None, True)],
            ["blueprint-harness", "blueprint-backend", "example-backend", "secret-shop"])
        self.assertEqual(
            [repo.path for repo in doctor.selected(self.root, "secret-shop", False)],
            [self.above / "secret-shop"])
        path.write_text("[1]", encoding="utf-8")
        with self.assertRaisesRegex(setup_docs.SetupError, "not the list of private targets"):
            doctor.selected(self.root, None, True)

    def test_a_clone_with_no_targets_list_reads_itself_alone(self) -> None:
        (self.root / setup_docs.TARGETS).unlink()
        self.assertEqual(
            [repo.name for repo in doctor.selected(self.root, "blueprint-harness", False)],
            ["blueprint-harness"])
        with self.assertRaisesRegex(setup_docs.SetupError, "run this from its clone"):
            doctor.selected(self.root, None, True)


class HomeTests(unittest.TestCase):
    def test_a_worktree_s_clones_sit_beside_its_main_checkout(self) -> None:
        with mock.patch.object(setup_docs, "run", lambda argv: (0, "/work/harness/.git\n")):
            self.assertEqual(doctor.home(Path("/work/harness/.claude/worktrees/x")), Path("/work"))

    def test_without_git_they_sit_beside_the_directory_itself(self) -> None:
        root = Path(tempfile.gettempdir()).resolve() / "harness"
        with mock.patch.object(setup_docs, "run", lambda argv: None):
            self.assertEqual(doctor.home(root), root.parent)


class CheckTests(DoctorTree):
    def check(self, repos=None, run=None, environ=None, system="linux") -> dict:
        return doctor.check(
            repos or self.own(),
            None,
            system,
            "bash doctor.sh",
            "owner/blueprint-harness",
            run or runner(),
            environ or {})

    def test_the_report_holds_the_clone_the_tools_and_the_secrets(self) -> None:
        report = self.check()
        entry = report["repos"]["blueprint-harness"]
        self.assertTrue(report["ok"])
        self.assertEqual([item["item"] for item in entry["items"]], ["clone"])
        self.assertEqual(
            [(item["item"], item["status"]) for item in entry["roles"]["developer"]["items"]],
            [("Git", "ok"), ("Python", "ok"), ("GH_TOKEN", "by hand")])

    def test_a_missing_tool_names_its_install_line_and_fails_the_whole(self) -> None:
        report = self.check(run=runner(git=None))
        self.assertFalse(report["ok"])
        self.assertEqual(
            report["repos"]["blueprint-harness"]["roles"]["developer"]["items"][0],
            {
                "item": "Git",
                "found": "-",
                "wanted": "2.31 or newer",
                "status": "missing",
                "fix": "sudo apt install git"})

    def test_a_secret_is_read_for_presence_and_its_value_is_nowhere_in_the_report(self) -> None:
        self.edit(lambda body: body["roles"]["developer"]["secrets"][0].update(
            env="GH_TOKEN",
            store=doctor.USER_ENVIRONMENT))
        report = self.check(environ={"GH_TOKEN": "s3cret"})
        self.assertTrue(report["ok"])
        self.assertNotIn("s3cret", json.dumps(report))
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertEqual(
            report["repos"]["blueprint-harness"]["roles"]["developer"]["items"][-1],
            {
                "item": "GH_TOKEN",
                "found": "-",
                "wanted": "present",
                "status": "missing",
                "fix": "bash doctor.sh secrets --role developer"})

    def test_the_fix_for_another_repository_s_secret_names_that_repository(self) -> None:
        body = manifest()
        body["roles"]["developer"]["secrets"][0].update(env="GH_TOKEN", store=doctor.USER_ENVIRONMENT)
        self.sibling("example-backend", body)
        self.write_manifest(body)
        one = doctor.selected(self.root, "example-backend", False)
        self.assertEqual(
            self.check(one)["repos"]["example-backend"]["roles"]["developer"]["items"][-1]["fix"],
            "bash doctor.sh secrets --role developer --repo example-backend")
        own = self.check([*self.own(), *one])["repos"]["blueprint-harness"]["roles"]["developer"]["items"][-1]
        self.assertEqual(own["fix"], "bash doctor.sh secrets --role developer")

    def test_an_optional_secret_is_reported_and_leaves_the_check_passing(self) -> None:
        self.edit(lambda body: body["roles"]["developer"]["secrets"][0].update(env="GH_TOKEN", optional=True))
        report = self.check()
        self.assertTrue(report["ok"])
        self.assertEqual(
            report["repos"]["blueprint-harness"]["roles"]["developer"]["items"][-1]["status"],
            "missing, optional")

    def test_every_repository_is_reported_one_not_cloned_with_the_line_that_clones_it(self) -> None:
        self.sibling("blueprint-backend", None)
        report = self.check(doctor.selected(self.root, None, True))
        self.assertFalse(report["ok"])
        self.assertTrue(report["repos"]["blueprint-backend"]["ok"])
        self.assertEqual([item["status"] for item in report["repos"]["blueprint-backend"]["items"]], ["ok", "none yet"])
        self.assertEqual(
            report["repos"]["example-backend"]["items"][0]["fix"],
            "bash doctor.sh clone --repo example-backend")

    def test_json_is_the_whole_output_and_the_exit_code_its_verdict(self) -> None:
        for git, code in ((FOUND["git"], 0), (None, 1)):
            self.out.truncate(0)
            self.out.seek(0)
            with mock.patch.object(setup_docs, "run", runner(git=git)), \
                    mock.patch.object(setup_docs, "system", lambda: "linux"):
                self.assertEqual(doctor.main(["check", "--json", "--root", str(self.root)]), code)
            self.assertEqual(json.loads(self.out.getvalue())["ok"], code == 0)

    def test_an_unknown_role_exits_2(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(doctor.main(["check", "--role", "tester", "--root", str(self.root)]), 2)
        self.assertIn("no role 'tester'", err.getvalue())

    def test_the_table_names_the_repository_and_the_role_of_each_row(self) -> None:
        doctor.print_check(self.check(run=runner(git=None)))
        row = next(line for line in self.out.getvalue().splitlines() if " Git " in line)
        self.assertRegex(row, r"^blueprint-harness developer +Git +- +2\.31 or newer +missing +sudo apt install git$")


class SecretStatusTests(unittest.TestCase):
    def test_a_command_s_exit_code_or_the_name_in_its_list_says_whether_it_is_there(self) -> None:
        signed = {"check": {"run": ["gh", "auth", "status"]}}
        listed = {"check": {"run": ["gh", "secret", "list"], "names": "TOKEN"}}
        for secret, answer, status in (
            (signed, (0, ""), "ok"),
            (signed, (1, ""), "missing"),
            (signed, None, "missing"),
            (listed, (0, "TOKEN\t2026-01-01\n"), "ok"),
            (listed, (0, "TOKEN_OLD\t2026-01-01\n"), "missing"),
            (listed, (1, "HTTP 403"), "unknown"),
            ({}, (0, ""), "by hand")
        ):
            with self.subTest(secret=secret, answer=answer):
                item = doctor.Listed("TOKEN", "A token.", "Ask for one.", **secret)
                self.assertEqual(doctor.presence(item, lambda argv, answer=answer: answer, {}), status)


class InstallTests(DoctorTree):
    def install(
        self,
        missing: set[str],
        system: str = "linux",
        yes: bool = False,
        optional: bool = False,
        answers=(),
        heals: bool = True
    ) -> tuple[int, list[list[str]], list[str], list[str]]:
        """The exit code, the programs run, the questions asked and the pages opened; `heals` says whether what ran
        installed what was missing."""
        ran, asked, opened, replies = [], [], [], iter(answers)

        def execute(argv):
            ran.append(argv)
            if heals:
                missing.clear()
            return 0

        def ask(question):
            asked.append(question)
            return next(replies)

        code = doctor.install(
            self.own(),
            None,
            system,
            yes,
            optional,
            lambda argv: None if argv[0] in missing else FOUND.get(argv[0]),
            ask,
            execute,
            opened.append)
        return code, ran, asked, opened

    def test_nothing_missing_runs_and_asks_nothing(self) -> None:
        self.assertEqual(self.install(set()), (0, [], [], []))

    def test_every_apt_package_goes_in_one_elevated_run_after_one_question(self) -> None:
        code, ran, asked, _ = self.install({"git", "python3.14"}, answers=[True])
        self.assertEqual((code, len(asked)), (0, 1))
        self.assertEqual(ran, [["sudo", "sh", "-c", doctor.APT_SCRIPT, "sh", "git", "python3.14"]])

    def test_a_no_runs_nothing(self) -> None:
        self.assertEqual(self.install({"git"}, answers=[False])[:2], (1, []))
        self.assertIn("nothing was installed", self.out.getvalue())

    def test_yes_asks_nothing_but_for_a_change_to_the_system_s_settings(self) -> None:
        self.assertEqual(self.install({"git"}, yes=True)[:3:2], (0, []))
        self.edit(lambda body: body["tools"]["git"].update(settings=["linux"]))
        code, ran, asked, _ = self.install({"git"}, yes=True, answers=[False], heals=False)
        self.assertEqual((code, ran, len(asked)), (1, [], 1))
        self.assertIn("change this system's settings", self.out.getvalue())

    def test_a_tool_still_missing_has_its_page_opened_and_its_steps_printed(self) -> None:
        def no_package(body):
            body["tools"]["git"].update(install={}, download="https://example.com/git", steps="Run the installer.")

        self.edit(no_package)
        code, ran, asked, opened = self.install({"git"}, heals=False)
        self.assertEqual((code, ran, asked, opened), (1, [], [], ["https://example.com/git"]))
        self.assertIn("Run the installer.", self.out.getvalue())
        # Unattended, a page is named and no browser opened.
        self.assertEqual(self.install({"git"}, yes=True, heals=False)[3], [])

    def test_a_tool_another_shadows_is_not_installed_again_but_its_fix_is_printed(self) -> None:
        self.edit(lambda body: body["tools"]["git"].update(require={"linux": {"text": "ours", "fix": "Mend PATH."}}))
        self.assertEqual(self.install(set()), (1, [], [], []))
        self.assertIn("- Git: wrong, found 2.45.1, wanted 2.31 or newer. Mend PATH.", self.out.getvalue())

    def test_an_optional_tool_waits_for_the_option(self) -> None:
        self.edit(lambda body: body["tools"]["git"].update(optional=True))
        self.assertEqual(self.install({"git"})[:2], (0, []))
        self.assertIn("every tool not marked optional is installed", self.out.getvalue())
        code, ran, _, _ = self.install({"git"}, optional=True, answers=[True], heals=False)
        self.assertEqual((code, len(ran)), (0, 1))

    def test_the_windows_lines_that_need_an_administrator_share_one_run(self) -> None:
        tools = [{"name": name, "install": {"windows": f"winget install --id {name} -e"}, "elevated": ["windows"]}
                 for name in ("One", "Two")]
        tools.append({"name": "Three", "install": {"windows": "winget install --id Three -e"}})
        packages, steps = doctor.plan(tools, "windows")
        self.assertEqual(packages, [])
        ran = []
        doctor.run_plan(packages, steps, "windows", lambda argv: ran.append(argv) or 0, administrator=lambda: False)
        self.assertEqual(len(ran), 2)
        self.assertIn("-Verb RunAs", ran[0][-1])
        script = base64.b64decode(ran[0][-1].split("'")[-2]).decode("utf-16-le")
        for name in ("One", "Two"):
            self.assertIn(f"winget install --id {name} -e --accept-package-agreements", script)
        self.assertNotIn("Three", script)
        self.assertIn("winget install --id Three -e --accept-package-agreements", ran[1][-1])
        ran.clear()
        doctor.run_plan(packages, steps, "windows", lambda argv: ran.append(argv) or 0, administrator=lambda: True)
        self.assertEqual(base64.b64decode(ran[0][-1]).decode("utf-16-le"), script)


class PlanTests(unittest.TestCase):
    def plan(self, *lines: str, system: str = "linux", **extra) -> tuple[list[str], list[str]]:
        packages, steps = doctor.plan([{"install": {system: line}, **extra} for line in lines], system)
        return packages, [step.line for step in steps]

    def test_what_follows_an_apt_install_runs_after_it_and_any_other_line_runs_as_it_is(self) -> None:
        piped = "curl -fsSL https://example.com/install.sh | bash"
        self.assertEqual(
            self.plan("sudo apt install nodejs npm", "sudo apt install pipx && pipx ensurepath", piped),
            (["nodejs", "npm", "pipx"], ["pipx ensurepath", piped]))

    def test_a_line_two_tools_share_runs_once_and_prose_never(self) -> None:
        self.assertEqual(
            self.plan("brew install git", "brew install git", "Ships with macOS.", "", system="macos"),
            ([], ["brew install git"]))

    def test_an_apt_line_with_an_option_or_a_second_command_word_is_not_taken_apart(self) -> None:
        for line in ("sudo apt install --reinstall git", "sudo apt install git; reboot", "sudo apt install $(x)"):
            with self.subTest(line=line):
                self.assertEqual(self.plan(line), ([], [line]))

    def test_the_package_manager_is_told_not_to_ask_again(self) -> None:
        self.assertEqual(
            doctor.unattended("winget install --id X -e"),
            "winget install --id X -e --accept-package-agreements --accept-source-agreements")
        self.assertEqual(doctor.unattended("sudo apt install x && y"), "sudo apt-get install -y x && y")
        self.assertEqual(doctor.unattended("brew install x"), "brew install x")


class StepTests(DoctorTree):
    """The clone's steps and the smoke, each step's run recorded rather than made."""

    def setUp(self) -> None:
        super().setUp()
        self.ran: list[tuple] = []

    def step(self, argv, cwd, seconds, ready) -> str:
        self.ran.append((argv[-1], cwd, seconds, ready))
        return "exit 1" if "fails" in argv[-1] else ""

    def test_smoke_runs_each_step_bounded_and_reports_the_one_that_failed(self) -> None:
        def steps(body):
            body["roles"]["developer"]["steps"] = [
                {"title": "First build", "text": "x", "commands": ["make", "make check"], "minutes": 2},
                {"title": "First run", "text": "x", "commands": ["serve"], "ready": "http://localhost:1/"},
                {"title": "Sign in", "text": "x", "commands": ["ask me"], "smoke": []},
                {"title": "First test", "text": "x", "commands": ["never"], "smoke": ["fails"]}]

        self.edit(steps)
        self.assertEqual(doctor.smoke(self.own(), None, "linux", self.step), 1)
        self.assertEqual(
            self.ran,
            [
                ("make\nmake check", self.root, 120, ""),
                ("serve", self.root, 60 * doctor.MINUTES, "http://localhost:1/"),
                ("fails", self.root, 60 * doctor.MINUTES, "")])
        table = self.out.getvalue()
        self.assertRegex(table, r"First build +0 +ok\n")
        self.assertRegex(table, r"Sign in +- +by hand\n")
        self.assertRegex(table, r"First test +0 +exit 1\n")

    def test_smoke_of_all_fails_on_one_not_cloned_and_passes_one_with_no_manifest_yet(self) -> None:
        self.sibling("blueprint-backend", None)
        self.assertEqual(doctor.smoke(doctor.selected(self.root, None, True), None, "linux", self.step), 1)
        self.sibling("example-backend", manifest())
        self.assertEqual(doctor.smoke(doctor.selected(self.root, None, True), None, "linux", self.step), 0)

    def clone(self, code: int = 0, repos=None, run=None) -> tuple[int, list[list[str]]]:
        started = []

        def execute(argv):
            started.append(argv)
            if code == 0:
                body = manifest()
                body["clone"]["steps"] = [
                    {"text": "x", "commands": ["restore"]},
                    {"text": "x", "commands": ["seed"], "tool": "git"}]
                self.sibling(argv[3].split("/")[-1], body)
            return code

        return doctor.clone(
            repos or doctor.selected(self.root, None, True),
            "linux",
            run or runner(),
            execute,
            self.step), started

    def test_each_missing_repository_is_cloned_in_order_then_its_first_time_steps_run(self) -> None:
        code, started = self.clone()
        self.assertEqual(code, 0)
        self.assertEqual(
            started,
            [["gh", "repo", "clone", f"owner/{name}", str(self.above / name)]
             for name in ("blueprint-backend", "example-backend")])
        self.assertEqual(
            [(script, cwd.name) for script, cwd, _, _ in self.ran],
            [
                ("restore", "blueprint-backend"),
                ("seed", "blueprint-backend"),
                ("restore", "example-backend"),
                ("seed", "example-backend")])
        # A second run clones nothing and runs the steps again, which a clone cut short is owed.
        self.ran.clear()
        self.assertEqual(self.clone(), (0, []))
        self.assertEqual(len(self.ran), 4)

    def test_a_step_whose_tool_is_not_installed_is_skipped(self) -> None:
        self.assertEqual(self.clone(run=runner(git=None))[0], 0)
        self.assertEqual({script for script, *_ in self.ran}, {"restore"})

    def test_a_repository_that_cannot_be_cloned_is_named_and_the_rest_go_on(self) -> None:
        code, started = self.clone(code=1)
        self.assertEqual((code, len(started)), (1, 2))
        self.assertIn("not finished: blueprint-backend, example-backend", self.out.getvalue())


class ShellTests(unittest.TestCase):
    def test_python_is_spelt_as_the_system_spells_it(self) -> None:
        self.assertEqual(
            doctor.step_argv(["py -3.14 -m x", "py -3.14"], "bash", "linux")[-1],
            "python3.14 -m x\npython3.14")
        self.assertEqual(doctor.step_argv(["py -3.14 -m x"], "bash", "windows")[-1], "py -3.14 -m x")

    def test_a_bash_step_stops_at_the_first_failure(self) -> None:
        argv = doctor.step_argv(["false | true", "echo reached"], "bash", "windows")
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((done.returncode, done.stdout), (1, ""))

    @unittest.skipUnless(shutil.which("pwsh") or shutil.which("powershell"), "no PowerShell here")
    def test_a_powershell_step_stops_at_the_first_program_that_fails(self) -> None:
        failing = f"& '{sys.executable}' -P -c 'raise SystemExit(3)'"
        done = subprocess.run(
            doctor.step_argv([failing, "echo reached"], "powershell", "windows"),
            capture_output=True,
            text=True,
            encoding="utf-8")
        self.assertEqual((done.returncode, done.stdout.strip()), (3, ""))


class BoundedTests(unittest.TestCase):
    """Real processes: the bound and the stop are the claim."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def python(self, source: str) -> list[str]:
        return [sys.executable, "-P", "-c", source]

    def test_the_exit_code_is_the_result_and_input_is_closed(self) -> None:
        self.assertEqual(doctor.bounded(self.python("pass"), self.cwd, 60), "")
        self.assertEqual(doctor.bounded(self.python("raise SystemExit(4)"), self.cwd, 60), "exit 4")
        self.assertEqual(doctor.bounded(self.python("input()"), self.cwd, 60), "exit 1")

    def test_a_step_past_its_bound_is_stopped_with_what_it_started(self) -> None:
        beat = ("import pathlib, time\nfor n in range(600):\n"
                "    pathlib.Path('beat').write_text(str(n))\n    time.sleep(0.1)\n")
        parent = f"import subprocess, sys\nsubprocess.run([sys.executable, '-P', '-c', {beat!r}])\n"
        self.assertEqual(doctor.bounded(self.python(parent), self.cwd, 3), "did not end in 0.05 minutes")
        self.assertTrue((self.cwd / "beat").is_file(), "the step's own child ran")
        last = (self.cwd / "beat").read_text()
        time.sleep(1)
        self.assertEqual((self.cwd / "beat").read_text(), last, "the child still beats")

    def test_a_step_run_in_the_shell_is_stopped_with_what_the_shell_started(self) -> None:
        beat = ("import pathlib, time\nfor n in range(600):\n"
                "    pathlib.Path('beat').write_text(str(n))\n    time.sleep(0.1)\n")
        (self.cwd / "beat.py").write_text(beat, encoding="utf-8")
        line = f"'{Path(sys.executable).as_posix()}' beat.py"
        answering = lambda url: (self.cwd / "beat").exists()  # noqa: E731
        self.assertEqual(
            doctor.bounded(
                doctor.step_argv([line, "echo never"], "bash", setup_docs.system()),
                self.cwd,
                60,
                "http://u/",
                answering),
            "")
        last = (self.cwd / "beat").read_text()
        time.sleep(1)
        self.assertEqual((self.cwd / "beat").read_text(), last, "the shell's child still beats")

    def test_a_step_with_a_ready_url_passes_once_it_answers_and_is_stopped(self) -> None:
        serve = "import pathlib, time\npathlib.Path('up').touch()\ntime.sleep(600)\n"
        answering = lambda url: (self.cwd / "up").exists()  # noqa: E731
        start = time.monotonic()
        self.assertEqual(doctor.bounded(self.python(serve), self.cwd, 60, "http://localhost:1/", answering), "")
        self.assertLess(time.monotonic() - start, 50)
        self.assertIn(
            "another program holds it",
            doctor.bounded(self.python(serve), self.cwd, 60, "http://localhost:1/", answering))

    def test_a_server_that_dies_or_never_answers_fails(self) -> None:
        never = lambda url: False  # noqa: E731
        self.assertEqual(
            doctor.bounded(self.python("raise SystemExit(5)"), self.cwd, 60, "http://u/", never),
            "exit 5 before http://u/ answered")
        self.assertEqual(
            doctor.bounded(self.python("import time; time.sleep(600)"), self.cwd, 1.5, "http://u/", never),
            "http://u/ did not answer in 0.025 minutes")


class SecretsTests(DoctorTree):
    def secrets(self, change, value: str = "", agree: bool = False, run=None, keeper=None) -> tuple[int, list, list]:
        self.edit(lambda body: body["roles"]["developer"]["secrets"][0].update(change))
        ran, kept, environ = [], [], {}

        def keep(item, value, system, environ):
            kept.append((item.name, value))
            environ["GH_TOKEN"] = value
            return ""

        code = doctor.secrets(
            self.own(),
            None,
            "linux",
            run or runner(),
            environ,
            lambda question: agree,
            lambda name: value,
            lambda argv: ran.append(argv) or 0,
            keeper or keep)
        return code, ran, kept

    def test_a_missing_one_is_read_and_kept_and_its_value_never_printed(self) -> None:
        change = {"env": "GH_TOKEN", "store": doctor.USER_ENVIRONMENT, "create": "https://example.com/new"}
        self.assertEqual(self.secrets(change, "s3cret"), (0, [], [("GH_TOKEN", "s3cret")]))
        self.assertIn("Create it at https://example.com/new", self.out.getvalue())
        self.assertNotIn("s3cret", self.out.getvalue())

    def test_a_key_of_a_newer_manifest_is_passed_over(self) -> None:
        self.assertEqual(self.secrets({"env": "GH_TOKEN", "expires": "yearly"}), (1, [], []))
        self.assertIn("GH_TOKEN (blueprint-harness developer): missing", self.out.getvalue())

    def test_an_empty_answer_keeps_nothing_and_the_secret_is_named_as_missing(self) -> None:
        self.assertEqual(self.secrets({"env": "GH_TOKEN", "store": doctor.USER_ENVIRONMENT}), (1, [], []))
        self.assertIn("still missing: GH_TOKEN", self.out.getvalue())

    def test_one_just_stored_stands_where_the_list_that_would_name_it_cannot_be_read(self) -> None:
        change = {"check": {"run": ["gh", "secret", "list"], "names": "GH_TOKEN"}, "store": ["gh", "secret", "set"]}
        refused = runner(gh=(1, "HTTP 403"))
        self.assertEqual(self.secrets(change, "s3cret", run=refused), (0, [], [("GH_TOKEN", "s3cret")]))
        self.assertEqual(self.secrets(change, "s3cret", run=refused, keeper=lambda *_: "HTTP 403")[0], 1)
        self.assertIn("not stored: HTTP 403", self.out.getvalue())

    def test_a_sign_in_runs_once_agreed(self) -> None:
        change = {"check": {"run": ["gh", "auth", "status"]}, "login": "gh auth login"}
        self.assertEqual(self.secrets(change)[:2], (1, []))
        self.assertEqual(self.secrets(change, agree=True)[1], [["gh", "auth", "login"]])
        self.assertEqual(self.secrets(change, agree=True, run=runner(gh=(0, "")))[:2], (0, []))

    def test_one_with_no_place_to_keep_it_is_named_and_not_asked_for(self) -> None:
        self.assertEqual(self.secrets({}, "s3cret"), (0, [], []))
        self.assertIn("gh auth login", self.out.getvalue())

    def test_the_command_refuses_to_read_a_value_outside_a_terminal(self) -> None:
        with mock.patch.object(sys, "stdin", io.StringIO("s3cret\n")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(doctor.main(["secrets", "--root", str(self.root)]), 2)
        self.assertIn("in a terminal", err.getvalue())


class KeepTests(unittest.TestCase):
    @staticmethod
    def listed(**fields) -> doctor.Listed:
        return doctor.Listed("TOKEN", "A token.", "Ask for one.", **fields)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def test_the_profile_holds_one_quoted_export_and_every_line_it_had(self) -> None:
        path = self.home / ".zshrc"
        path.write_text("alias x=y\nexport TOKEN=by-hand\n", encoding="utf-8")
        doctor.keep_in_profile("TOKEN", "old", path)
        doctor.keep_in_profile("TOKEN", "it's $new", path)
        self.assertEqual(
            path.read_text(encoding="utf-8").splitlines(),
            ["alias x=y", "export TOKEN=by-hand", f"export TOKEN='it'\"'\"'s $new' {doctor.MARK}"])
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_the_profile_is_the_one_the_user_s_shell_reads(self) -> None:
        bash = ".bash_profile" if sys.platform == "darwin" else ".bashrc"
        for shell, name in (("/bin/zsh", ".zshrc"), ("/bin/bash", bash), ("/bin/sh", ".profile")):
            with self.subTest(shell=shell), mock.patch.dict(os.environ, {"SHELL": shell}), \
                    mock.patch.object(Path, "home", lambda: self.home):
                self.assertEqual(doctor.profile(), self.home / name)

    def test_on_macos_bash_keeps_the_login_file_it_reads_already(self) -> None:
        with mock.patch.dict(os.environ, {"SHELL": "/bin/bash"}), \
                mock.patch.object(Path, "home", lambda: self.home), mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(doctor.profile(), self.home / ".bash_profile")
            for name in (".profile", ".bash_login", ".bash_profile"):
                (self.home / name).touch()
                with self.subTest(name=name):
                    self.assertEqual(doctor.profile(), self.home / name)

    def test_a_dotnet_tool_just_installed_is_on_the_path(self) -> None:
        for system in ("macos", "linux"):
            with self.subTest(system=system), mock.patch.dict(os.environ, {"PATH": "/usr/bin"}), \
                    mock.patch.object(Path, "home", lambda: self.home):
                doctor.refresh_path(system)
                self.assertIn(str(self.home / ".dotnet/tools"), os.environ["PATH"].split(os.pathsep))

    def test_a_shell_that_reads_another_file_is_told_of_and_nothing_is_stored(self) -> None:
        environ = {}
        with mock.patch.dict(os.environ, {"SHELL": "/usr/bin/fish"}), \
                mock.patch.object(Path, "home", lambda: self.home):
            reason = doctor.keep(self.listed(store=doctor.USER_ENVIRONMENT, env="TOKEN"), "s3cret", "linux", environ)
        self.assertEqual((reason, environ), ("set TOKEN where /usr/bin/fish reads it", {}))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_a_program_is_handed_the_value_on_its_input_and_a_failure_hides_it(self) -> None:
        store = [sys.executable, "-P", "-c", "import sys; sys.exit(0 if sys.stdin.read() == 's3cret' else 1)"]
        self.assertEqual(doctor.keep(self.listed(store=store), "s3cret", "linux", {}), "")
        echo = [sys.executable, "-P", "-c", "import sys; sys.exit('refused ' + sys.stdin.read())"]
        self.assertEqual(doctor.keep(self.listed(store=echo), "s3cret", "linux", {}), "refused ***")
        self.assertEqual(
            doctor.keep(self.listed(store=["no-such-program"]), "s3cret", "linux", {}),
            "no-such-program is not installed")


def bash() -> str | None:
    return doctor.git_bash() if os.name == "nt" else shutil.which("bash")


class StartTests(unittest.TestCase):
    """The starting scripts over stub programs, the PATH holding no Python 3.14 but a stub's."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)

    def stub(self, name: str, text: str) -> None:
        path = self.bin / name
        path.write_text(text, encoding="utf-8", newline="\n")
        path.chmod(0o755)

    def start_bash(self, *argv: str, answer: str = "") -> subprocess.CompletedProcess:
        path = [str(self.bin)]
        if os.name == "nt":
            path.append(str(Path(bash()).parents[1] / "usr/bin"))
        else:
            for name in ("bash", "dirname", "cp"):
                if not (self.bin / name).exists():
                    (self.bin / name).symlink_to(shutil.which(name))
        # In bytes: text mode would end the answer with the `\r` no terminal sends.
        done = subprocess.run(
            [bash(), str(HERE / "doctor.sh"), *argv],
            input=answer.encode(),
            capture_output=True,
            env={**os.environ, "PATH": os.pathsep.join(path)})
        return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode(), done.stderr.decode())

    PYTHON = "#!/usr/bin/env bash\nprintf '%s\\n' \"${1##*/}\" \"${@:2}\"\n"

    def test_bash_hands_every_word_to_the_doctor(self) -> None:
        self.stub("python3.14", self.PYTHON)
        done = self.start_bash("check", "--role", "a b")
        self.assertEqual(
            (done.returncode, done.stdout.split("\n")),
            (0, ["doctor.py", "check", "--role", "a b", ""]),
            done.stderr)

    def test_bash_installs_python_once_agreed_and_keeps_its_output_off_stdout(self) -> None:
        self.stub("python-stub", self.PYTHON)
        here = self.bin.as_posix()
        self.stub("brew", f"#!/usr/bin/env bash\necho \"brew $*\"\ncp '{here}/python-stub' '{here}/python3.14'\n")
        for argv, answer in ((["check"], ""), (["check"], "n\n")):
            done = self.start_bash(*argv, answer=answer)
            self.assertEqual((done.returncode, done.stdout), (2, ""))
            self.assertIn("nothing was installed", done.stderr)
        for argv, answer in ((["check"], "y\n"), (["install", "--yes"], "")):
            done = self.start_bash(*argv, answer=answer)
            self.assertEqual((done.returncode, done.stdout.split()), (0, ["doctor.py", *argv]), done.stderr)
            self.assertIn("brew install python@3.14", done.stderr)
            (self.bin / "python3.14").unlink()

    def test_bash_with_no_package_manager_names_the_download_page(self) -> None:
        done = self.start_bash("install", "--yes")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("https://www.python.org/downloads/", done.stderr)
        # A name that starts nothing is no Python.
        self.stub("python3.14", "#!/usr/bin/env bash\nexit 1\n")
        self.assertEqual(self.start_bash("install", "--yes").returncode, 2)

    def start_powershell(self, *argv: str, answer: str = "") -> subprocess.CompletedProcess:
        path = os.pathsep.join([str(self.bin), r"C:\Windows\System32", r"C:\Windows\System32\WindowsPowerShell\v1.0"])
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "doctor.ps1"), *argv],
            input=answer,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PATH": path})

    PY = "@echo off\nif \"%2\"==\"--version\" exit /b 0\necho %~nx2 %3 %4 %5\nexit /b 1\n"

    @unittest.skipUnless(os.name == "nt", "Windows alone starts it by PowerShell")
    def test_powershell_hands_every_word_and_the_exit_code_through(self) -> None:
        self.stub("py.cmd", self.PY)
        done = self.start_powershell("check", "--role", "developer")
        self.assertEqual(
            (done.returncode, done.stdout.split()),
            (1, ["doctor.py", "check", "--role", "developer"]),
            done.stderr)

    @unittest.skipUnless(os.name == "nt", "Windows alone starts it by PowerShell")
    def test_powershell_installs_python_once_agreed_and_keeps_its_output_off_stdout(self) -> None:
        done = self.start_powershell("check")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("no winget", done.stderr)
        self.stub("py-stub.cmd", self.PY)
        self.stub("winget.cmd", "@echo off\necho winget %*\ncopy /y \"%~dp0py-stub.cmd\" \"%~dp0py.cmd\" >nul\n")
        done = self.start_powershell("check", answer="n\n")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("nothing was installed", done.stderr)
        done = self.start_powershell("check", "--yes")
        self.assertEqual((done.returncode, done.stdout.split()), (1, ["doctor.py", "check", "--yes"]), done.stderr)
        self.assertIn("winget install --id Python.Python.3.14", done.stderr)


if __name__ == "__main__":
    unittest.main()
