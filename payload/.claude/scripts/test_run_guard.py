"""`run-guard.sh` and `run-guard.py`: each guard hook runs through one launcher, on every host, and only exit 2 refuses.

Ported from frontend's launcher suite. The wiring cases read `settings.json`; the mark cases run copies of the launcher
under stand-in interpreters that log every start, and the remembered-path cases hand those starts to a real one.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from review_helpers import (  # noqa: F401 - unittest calls setUpModule
    BASH,
    SCRIPTS,
    SETTINGS,
    hook_arguments,
    hook_command,
    setUpModule)

# The guards, and the rescue hook the launcher runs as it runs them, though it never judges a command.
GUARD = re.compile(r"(?:guard-[A-Za-z0-9-]+|rescue-snapshot)\.py")
# What the guards load from beside themselves: the git guard's body and the path grammar.
BODIES = ("git_argv_guard.py", "path_grammar.py")


def bash_event(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}}


# One event each guard lets through, and one each refuses that can refuse anywhere: `guard-sed-crlf.py` refuses only
# where Git Bash's sed drops the CR, and only for a tracked file.
ALLOWS = (
    ("guard-git-argv.py", bash_event("ls")),
    ("guard-sed-crlf.py", bash_event("sed -i s/a/b/ notes.txt")),
    ("guard-edit-target.py", {"tool_name": "Write", "tool_input": {"file_path": "notes.txt"}}),
    ("rescue-snapshot.py", bash_event("ls")),
)
REFUSES = (
    ("guard-git-argv.py", bash_event("git push --force origin main")),
    ("guard-edit-target.py", {"tool_name": "Write", "tool_input": {}}),
)


class LauncherMarkCases:
    """What the classes below share: a checkout, the shells, the prover."""

    HOOKS = SCRIPTS.parent / "hooks"
    LAUNCHER = HOOKS / "run-guard.sh"
    PROVER = HOOKS / "run-guard.py"
    SH = shutil.which("sh")

    PROBED = ["python3 probe", "python3 runs guard-git-argv.py"]
    PROVED = ["python3 proves guard-git-argv.py"]

    def checkout(self, **options):
        return ALauncherCheckout(self, **options)

    def shells(self):
        """The `sh` the hook wirings name, which is `dash` on Linux, then `bash` where it is another shell."""
        if os.name == "posix":
            self.assertIsNotNone(self.SH, "no `sh` on PATH, which is what the hook wirings run")
        found = [self.SH or BASH]
        if os.path.realpath(found[0]) != os.path.realpath(BASH):
            found.append(BASH)
        return found

    def prover(self):
        # Without bytecode beside the hooks: the launcher runs this file as a script, never as an import.
        spec = importlib.util.spec_from_file_location("run_guard", self.PROVER)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "dont_write_bytecode", True):
            spec.loader.exec_module(module)
        return module

    def code(self):
        return [line for line in self.LAUNCHER.read_text(encoding="utf-8").splitlines()
                if not line.lstrip().startswith("#")]

    def admitted(self):
        """The guard names the launcher's closed set admits, read from its one `case "$guard"` arm."""
        code = self.code()
        opens = [index for index, line in enumerate(code) if line.strip() == 'case "$guard" in']
        self.assertEqual(1, len(opens), opens)
        arm = code[opens[0] + 1].strip()
        self.assertTrue(arm.endswith(") ;;"), arm)
        return set(arm[:-len(") ;;")].split("|"))


class ALauncherCheckout:
    """A throwaway `.claude/` holding the launcher, and a PATH of stand-ins.

    Its own tree, because the launcher keeps its mark in its own checkout's `.claude/cache/`; and its own PATH,
    because the tools' directory carries a real `python3` on Linux. Run under `sh` by default, as the wirings are.
    """

    def __init__(self, case, guards=False):
        # Resolved: a Windows runner's TEMP is an 8.3 alias (`RUNNER~1`), which `pwd -W` hands the guard expanded,
        # so the `cwd` below would be a spelling of the copy's root that its anchor does not recognise, and refused.
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="launcher-mark-")))
        case.addCleanup(shutil.rmtree, str(self.root), ignore_errors=True)
        self.source = SCRIPTS.parent / "hooks"
        self.hooks = self.root / ".claude" / "hooks"
        self.hooks.mkdir(parents=True)
        for path in self.source.glob("run-guard.*"):
            shutil.copy2(path, self.hooks / path.name)
        if guards:
            for path in [
                *self.source.glob("guard-*.py"),
                self.source / "rescue-snapshot.py",
                *(self.source / name for name in BODIES)
            ]:
                shutil.copy2(path, self.hooks / path.name)
        self.launcher = self.hooks / "run-guard.sh"
        self.cache = self.root / ".claude" / "cache"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "log"
        self.gate = self.root / "gate"
        # `rm` is there although the launcher never calls it, so a launcher that did is caught by its case.
        for tool in ("dirname", "mkdir", "rmdir", "rm", "sleep"):
            self.tool(tool)
        self.env = {**os.environ, "PATH": str(self.bin)}
        self.shell = case.shells()[0]

    @staticmethod
    def quoted(path):
        return "'" + Path(path).as_posix().replace("'", "'\\''") + "'"

    def script(self, name, body):
        target = self.bin / name
        target.write_text("#!/bin/sh\n" + body, encoding="utf-8", newline="\n")
        target.chmod(0o755)

    def tool(self, name):
        """Put one real tool on the PATH, and nothing that sits beside it."""
        self.script(name, f'exec {self.quoted(shutil.which(name))} "$@"\n')

    def stand_in(self, name, probe=0, proves=91, runs=0, real=None, hold=False):
        """A candidate that logs what it was asked for, then leaves with `probe`, `proves` or `runs`.

        `probe` may be keyed by `py`'s selector, `real` hands each call on to a real interpreter, `hold` keeps a
        probe waiting for the gate file, and a start without `-S -P` is logged, so each log comparison asks for both.
        """
        def leave(status):
            if real is not None:
                return f'exec {self.quoted(real)} $site "$@"'
            if isinstance(status, dict):
                arms = " ".join(f'"{key}") exit {value} ;;' for key, value in status.items())
                return f'case "$selector" in {arms} esac; exit 1'
            return f"exit {status}"

        wait = 'while [ ! -e "$gate" ]; do sleep 0.05; done; ' if hold else ""
        self.script(
            name,
            (
                f"log={self.quoted(self.log)}\n"
                f"gate={self.quoted(self.gate)}\n"
                "selector=\n"
                'case "$1" in -3.14|-3) selector="$1"; shift ;; esac\n'
                f'said="{name}${{selector:+ $selector}}"\n'
                'site=\n'
                'case "$1 $2" in "-S -P") site="-S -P"; shift 2 ;; *) echo "$said starts without -S -P" >> "$log" ;; esac\n'
                'case "$1" in\n'
                f'  -c) echo "$said probe" >> "$log"; {wait}{leave(probe)} ;;\n'
                f'  */run-guard.py) echo "$said proves $2" >> "$log"; {leave(proves)} ;;\n'
                f'  *) echo "$said runs ${{1##*/}}" >> "$log"; {leave(runs)} ;;\n'
                "esac\n"))

    def launch(self, guard="guard-git-argv.py", event="{}", shell=None, timeout=120, env=None):
        return subprocess.run(
            [shell or self.shell, str(self.launcher), guard],
            input=event,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=env or self.env,
            timeout=timeout)

    def start(self, guard="guard-git-argv.py", event="{}"):
        child = subprocess.Popen(
            [self.shell, str(self.launcher), guard],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.env)
        child.stdin.write(event.encode("utf-8"))
        child.stdin.close()
        # Closed here, so `communicate` has nothing of its own to flush.
        child.stdin = None
        return child

    def ran(self):
        """Every interpreter start so far, in order, as the stand-ins saw it."""
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()

    def since(self, before):
        return self.ran()[len(before):]

    def mark(self, spelling="python3"):
        """Where the launcher's mark for `spelling` goes."""
        return self.cache / f"run-guard.{spelling.replace(' ', '-')}"

    def marks(self):
        """What the cache holds that is named like a mark, whatever it is."""
        if not self.cache.is_dir():
            return []
        return sorted(p.name for p in self.cache.iterdir() if p.name.startswith("run-guard."))

    def forge(self, spelling="python3", inside=None):
        """Make the mark as a session could: `mkdir`, or a `Write` into it."""
        self.mark(spelling).mkdir(parents=True)
        if inside is not None:
            (self.mark(spelling) / inside).write_bytes(b"planted\n")


class TheHookWiringRunsOnMoreThanOneOperatingSystem(LauncherMarkCases, unittest.TestCase):
    """A guard wired to `py -3.14` cannot start where `py` is absent, and a hook that cannot start does not block.

    `python -m unittest` runs the guards' modules and never the wiring, so these cases are the wiring's own.
    """

    def commands_by_event(self):
        # Every event the file registers, not `PreToolUse` alone: a guard wired under another event past the
        # launcher would otherwise pass every case below.
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return {event: [h.get("command", "") for entry in entries for h in entry.get("hooks", [])]
                for event, entries in settings.get("hooks", {}).items()}

    def commands(self):
        return [command for found in self.commands_by_event().values() for command in found]

    def guard_commands(self):
        return [command for command in self.commands() if GUARD.search(command)]

    def test_every_registered_event_holds_a_command_these_cases_judge(self):
        # The subject test: what the cases below look at, not what they found.
        by_event = self.commands_by_event()
        self.assertLessEqual({"PreToolUse", "PostToolUse", "SessionStart", "UserPromptSubmit"}, set(by_event))
        for event, found in by_event.items():
            with self.subTest(event=event):
                self.assertTrue(found, f"{event} is registered with no command")

    def test_the_settings_wire_the_guards_the_launcher_admits(self):
        # Both ways: a guard wired past the closed set is refused on every call, and one admitted but unwired is
        # a guard that never runs.
        wired = {name for command in self.guard_commands() for name in GUARD.findall(command)}
        self.assertEqual(self.admitted(), wired)
        self.assertEqual(
            {"guard-git-argv.py", "guard-sed-crlf.py", "guard-edit-target.py", "rescue-snapshot.py"},
            wired)
        for command in self.commands():
            if "run-guard.sh" in command:
                with self.subTest(command=command):
                    self.assertIn(command, self.guard_commands())

    def test_the_launcher_runs_a_hook_from_a_path_holding_an_apostrophe(self):
        # Under MSYS the launcher handed the interpreter `/c/dev/O'Brien/...`, which MSYS leaves unconverted for an
        # argument holding an apostrophe. On a POSIX host the case passes either way; on Windows it needs `pwd -W`.
        parent = Path(tempfile.mkdtemp(prefix="launcher-apos-"))
        self.addCleanup(shutil.rmtree, str(parent), ignore_errors=True)
        hooks = parent / "O'Brien" / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        for name in ("run-guard.sh", "run-guard.py", "guard-git-argv.py", "git_argv_guard.py", "path_grammar.py"):
            shutil.copy2(self.LAUNCHER.parent / name, hooks / name)
        event = json.dumps(REFUSES[0][1])
        for shell in sorted({BASH, shutil.which("sh")} - {None}):
            with self.subTest(shell=shell):
                # In the environment, as `${CLAUDE_PROJECT_DIR}` travels: as an argument MSYS drops the apostrophe.
                out = subprocess.run(
                    [shell, "-c", 'sh "$LAUNCHER" guard-git-argv.py'],
                    input=event,
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    env={**os.environ, "LAUNCHER": str(hooks / "run-guard.sh")})
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertIn("permissionDecision", out.stdout)
                self.assertNotIn("Traceback", out.stderr)

    def test_the_wired_line_finds_the_guards_by_the_project_and_refuses_without_one(self):
        # Sourced, the launcher's `$0` is the shell's own name, so only the environment says where the guards are.
        parent = Path(tempfile.mkdtemp(prefix="launcher-sourced-"))
        self.addCleanup(shutil.rmtree, str(parent), ignore_errors=True)
        hooks = parent / "O'Brien" / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        for name in ("run-guard.sh", "run-guard.py", "guard-git-argv.py", *BODIES):
            shutil.copy2(self.LAUNCHER.parent / name, hooks / name)
        env = {name: value for name, value in os.environ.items() if name != "CLAUDE_PROJECT_DIR"}
        project = str(parent / "O'Brien")
        line = hook_command("run-guard.sh", "guard-git-argv.py")
        for shell in self.shells():
            # Twice: the probed call, then the remembered one.
            for call in ("probed", "remembered"):
                with self.subTest(shell=shell, call=call):
                    out = subprocess.run(
                        [shell, "-c", line],
                        input=json.dumps(REFUSES[0][1]),
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        env={**env, "CLAUDE_PROJECT_DIR": project})
                    self.assertEqual(0, out.returncode, out.stderr)
                    self.assertIn("permissionDecision", out.stdout)
            with self.subTest(shell=shell, call="no project"):
                out = subprocess.run(
                    [shell, "-c", 'set -- guard-git-argv.py && . "$LAUNCHER"'],
                    input="{}",
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    env={**env, "LAUNCHER": (hooks / "run-guard.sh").as_posix()})
                self.assertEqual((2, ""), (out.returncode, out.stdout), out.stderr)
                self.assertIn("no CLAUDE_PROJECT_DIR", out.stderr)

    def test_no_hook_command_names_a_windows_only_interpreter(self):
        # Every hook, not the guards alone: an index hook wired as a raw `py -3.14` exited 127 on every call where
        # `py` is absent, and each one's launcher picks the interpreter instead.
        found = self.commands()
        self.assertTrue(self.guard_commands(), "no guard is registered at all")
        self.assertGreater(len(found), len(self.guard_commands()), "only the guards were read")
        for command in found:
            with self.subTest(command=command):
                self.assertNotIn("py -3.14", command)
                # Nor `python3`, which on Windows is the Store's execution alias: on PATH and not Python.
                self.assertNotRegex(command, r"(^|\s)python3(\s|$)")

    def test_every_guard_goes_through_the_launcher(self):
        for command in self.guard_commands():
            with self.subTest(command=command):
                self.assertIn("run-guard.sh", command)
                self.assertIn("${CLAUDE_PROJECT_DIR}", command)
                # One guard or the guards of one event, and nothing else: a name alone, never a path or an option.
                words = hook_arguments(command, "run-guard.sh")
                self.assertTrue(words, command)
                for word in words:
                    self.assertRegex(word, rf"\A{GUARD.pattern}\Z")

    def test_the_launcher_probes_py_before_python3(self):
        # On Windows `python3` is the Store alias, so a launcher probing it first finds the wrong thing there. The
        # probe lines, not the first mention: the `command -v` block above them names the remembered candidate.
        code = "\n".join(self.code())
        # Present first: `find` answers -1 for a missing probe, which is less than any position.
        self.assertIn('py -3.14 -S -P -c "$probe"', code)
        self.assertIn('python3 -S -P -c "$probe"', code)
        self.assertLess(code.find('py -3.14 -S -P -c "$probe"'), code.find('python3 -S -P -c "$probe"'))
        self.assertIn("judge py -3.14", code)
        self.assertIn("judge python3", code)

    def test_the_launcher_reaches_a_host_that_only_has_python(self):
        # A host may expose 3.12 as `python` alone; `python3` is probed first, so a host with both keeps it.
        code = "\n".join(self.code())
        self.assertIn('python3 -S -P -c "$probe"', code)
        self.assertIn('python -S -P -c "$probe"', code)
        self.assertIn("judge python ", code)
        self.assertLess(code.find('python3 -S -P -c "$probe"'), code.find('python -S -P -c "$probe"'))

    def test_a_launcher_that_is_present_but_broken_is_passed_over(self):
        # `command -v` proves a name exists, not that it runs: a `py` with no 3.14, or the Store alias. Stand-ins
        # on a PATH of their own, in a copy of the launcher, so that neither meets this checkout's mark.
        bin_dir = Path(tempfile.mkdtemp(prefix="launcher-"))
        self.addCleanup(shutil.rmtree, str(bin_dir), ignore_errors=True)
        hooks = bin_dir / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        for file in self.LAUNCHER.parent.glob("run-guard.*"):
            shutil.copy2(file, hooks / file.name)
        launcher = hooks / "run-guard.sh"

        def stand_in(name, probe_ok):
            script = bin_dir / name
            script.write_text(
                "#!/bin/sh\n"
                'if [ "$1" = -3.14 ] || [ "$1" = -3 ]; then shift; fi\n'
                'if [ "$1 $2" = "-S -P" ]; then shift 2; else exit 3; fi\n'
                f'if [ "$1" = -c ]; then exit {0 if probe_ok else 1}; fi\n'
                f'echo "ran {name} $(basename "$1")"\n',
                encoding="utf-8",
                newline="\n")
            script.chmod(0o755)

        tools = {os.path.dirname(shutil.which(t)) for t in ("dirname", "sh")}
        path = os.pathsep.join([str(bin_dir), *sorted(tools)])

        def launch():
            return subprocess.run(
                [BASH, str(launcher), "guard-git-argv.py"],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PATH": path})

        for broken in ("py", "python3"):
            for name in ("py", "python3", "python"):
                (bin_dir / name).unlink(missing_ok=True)
            stand_in(broken, probe_ok=False)
            if broken == "py":
                stand_in("python3", probe_ok=True)
                expected = "ran python3 guard-git-argv.py"
            else:
                stand_in("python", probe_ok=True)
                expected = "ran python guard-git-argv.py"
            with self.subTest(broken=broken):
                out = launch()
                self.assertEqual(expected, out.stdout.strip(), out.stderr)

        # None that runs is a refusal, and only exit 2 refuses: any other status lets the tool run unguarded.
        for name in ("py", "python3", "python"):
            (bin_dir / name).unlink(missing_ok=True)
            stand_in(name, probe_ok=False)
        with self.subTest(broken="all"):
            out = launch()
            self.assertEqual(2, out.returncode, out.stderr)
            self.assertEqual("", out.stdout.strip())
            self.assertIn("no Python 3.12", out.stderr)

        # A `py` with 3.13 and no 3.14 satisfies the floor: the exact selector fails and the generic one runs.
        for name in ("py", "python3", "python"):
            (bin_dir / name).unlink(missing_ok=True)
        (bin_dir / "py").write_text(
            "#!/bin/sh\n"
            'if [ "$1" = -3.14 ]; then exit 1; fi\n'
            'if [ "$1" = -3 ]; then shift; fi\n'
            'if [ "$1 $2" = "-S -P" ]; then shift 2; else exit 3; fi\n'
            'if [ "$1" = -c ]; then exit 0; fi\n'
            'echo "ran py -3 $(basename "$1")"\n',
            encoding="utf-8",
            newline="\n")
        (bin_dir / "py").chmod(0o755)
        with self.subTest(broken="py -3.14 only"):
            out = launch()
            self.assertEqual("ran py -3 guard-git-argv.py", out.stdout.strip(), out.stderr)

    def test_a_pth_planted_in_the_user_site_runs_in_no_guard(self):
        # Python runs each `.pth` in the user site at startup, so one planted there would run inside every guard.
        # `PYTHONUSERBASE` moves the user site into a scratch directory, and the plant leaves a file when it runs.
        root = Path(tempfile.mkdtemp(prefix="launcher-usersite-"))
        self.addCleanup(shutil.rmtree, str(root), ignore_errors=True)
        hooks = root / "checkout" / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        for name in ("run-guard.sh", "run-guard.py", "guard-git-argv.py", "git_argv_guard.py", "path_grammar.py"):
            shutil.copy2(self.LAUNCHER.parent / name, hooks / name)
        canary = root / "canary"
        env = {name: value for name, value in os.environ.items() if name != "PYTHONNOUSERSITE"}
        env["PYTHONUSERBASE"] = str(root / "userbase")
        # Each interpreter the launcher could choose here, and this one, which proves the plant runs at all.
        sites = set()
        for command in ([sys.executable], ["py", "-3.14"], ["python3"], ["python"]):
            if shutil.which(command[0]) is None:
                continue
            found = subprocess.run(
                [
                    *command,
                    "-P",
                    "-c",
                    "import site, sys; sys.version_info >= (3, 12) and print("
                    "site.getusersitepackages())"],
                capture_output=True,
                encoding="utf-8",
                env=env)
            if found.returncode == 0 and found.stdout.strip():
                sites.add(found.stdout.strip())
        self.assertTrue(sites, "no interpreter here names a user site")
        for site in sites:
            os.makedirs(site, exist_ok=True)
            Path(site, "planted.pth").write_text(f"import os; open({str(canary)!r}, 'a').close()\n", encoding="utf-8")
        subprocess.run([sys.executable, "-P", "-c", "pass"], env=env, check=True)
        self.assertTrue(canary.exists(), "the plant did not run in a plain start, so this case has no subject")
        canary.unlink()
        # Twice per shell: the first call probes and leaves the mark, the second runs `run-guard.py`.
        for shell in self.shells():
            for call in ("probed", "remembered"):
                with self.subTest(shell=shell, call=call):
                    out = subprocess.run(
                        [shell, str(hooks / "run-guard.sh"), "guard-git-argv.py"],
                        input=json.dumps(REFUSES[0][1]),
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        env=env)
                    self.assertEqual(0, out.returncode, out.stderr)
                    self.assertIn("permissionDecision", out.stdout)
                    self.assertFalse(canary.exists(), "the planted .pth ran inside the launcher or the guard")

    def judges_twice_without(self, box, canary):
        """The launcher refuses the refusable event on both paths, and nothing planted leaves its `canary`."""
        event = json.dumps({**REFUSES[0][1], "cwd": str(box.root)})
        # Twice: the first call probes and leaves the mark, the second runs `run-guard.py`.
        for call in ("probed", "remembered"):
            with self.subTest(call=call):
                out = box.launch(event=event)
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertIn("permissionDecision", out.stdout)
                self.assertFalse(canary.exists(), "what was planted ran inside the launcher or the guard")

    def test_a_pth_planted_in_the_interpreters_own_site_packages_runs_in_no_guard(self):
        # pyenv's, conda's and uv's installs read their own site-packages whatever `PYTHONNOUSERSITE` says. A
        # venv stands in for one: the only candidate on PATH, its site-packages planted, the plant leaving a file.
        box = self.checkout(guards=True)
        venv = box.root / "venv"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, capture_output=True)
        python = next(path for path in (venv / "Scripts" / "python.exe", venv / "bin" / "python") if path.exists())
        site = subprocess.run(
            [str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
            capture_output=True,
            encoding="utf-8",
            check=True).stdout.strip()
        canary = box.root / "canary"
        Path(site, "planted.pth").write_text(f"import os; open({str(canary)!r}, 'a').close()\n", encoding="utf-8")
        subprocess.run([str(python), "-c", "pass"], check=True, env={**box.env, "PYTHONNOUSERSITE": "1"})
        self.assertTrue(canary.exists(), "the plant did not run in a plain start, so this case has no subject")
        canary.unlink()
        box.stand_in("python3", real=python)
        self.judges_twice_without(box, canary)
        self.assertEqual(
            ["python3 probe", "python3 runs guard-git-argv.py", "python3 proves guard-git-argv.py"],
            box.ran())

    def test_a_module_planted_beside_the_guards_shadows_none_of_the_standard_library(self):
        # Python puts a script's own directory first on its path, so a `json.py` there would be every guard's.
        box = self.checkout(guards=True)
        canary = box.root / "canary"
        for name in ("json", "threading"):
            (box.hooks / f"{name}.py").write_text(f"open({str(canary)!r}, 'a').close()\n", encoding="utf-8")
        subprocess.run([sys.executable, "-S", str(box.hooks / "guard-git-argv.py")], input=b"{}", capture_output=True)
        self.assertTrue(canary.exists(), "the plant did not run in a plain start, so this case has no subject")
        canary.unlink()
        box.stand_in("python3", real=sys.executable)
        self.judges_twice_without(box, canary)

    def test_the_launcher_judges_once_rather_than_falling_back(self):
        # `py -3.14 … || python3 …` re-runs the guard whenever it exits non-zero, so a refusal is judged twice.
        # Asked of the `judge` lines: the argument check and the closed set use `||` for their own refusals.
        code = self.code()
        runs = [line for line in code if "judge " in line]
        for line in runs:
            with self.subTest(line=line):
                self.assertNotIn("||", line)
                self.assertNotIn("&&", line)
        self.assertEqual(4, len(runs), runs)

    def test_each_guard_runs_through_the_wrapper(self):
        # End to end on a copy, with the host's PATH, so the mark it leaves is the copy's: every guard the closed
        # set admits gives its verdict. Refusals are a deny on stdout, which a launcher answering 0 never prints.
        self.assertEqual(self.admitted(), {guard for guard, _ in ALLOWS})
        self.assertLessEqual({guard for guard, _ in REFUSES}, self.admitted())
        for shell in self.shells():
            box = self.checkout(guards=True)
            (box.root / "notes.txt").write_bytes(b"a\r\n")
            for guard, event in ALLOWS + REFUSES:
                denies = (guard, event) in REFUSES
                with self.subTest(shell=shell, guard=guard, denies=denies):
                    out = box.launch(
                        guard,
                        json.dumps({**event, "cwd": str(box.root)}),
                        shell=shell,
                        env=dict(os.environ))
                    self.assertEqual(0, out.returncode, out.stderr)
                    self.assertNotIn("Traceback", out.stderr)
                    if denies:
                        self.assertEqual("deny", json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"])
                    else:
                        self.assertEqual("", out.stdout)

    def test_a_missing_interpreter_blocks_a_guard(self):
        # A PATH that reaches no interpreter at all: every guard is refused with 2 rather than run unguarded.
        for shell in self.shells():
            box = self.checkout(guards=True)
            for guard in sorted(self.admitted()):
                with self.subTest(shell=shell, guard=guard):
                    out = box.launch(guard, json.dumps(REFUSES[0][1]), shell=shell)
                    self.assertEqual(2, out.returncode, out.stderr)
                    self.assertEqual("", out.stdout)
                    self.assertIn("no Python 3.12", out.stderr)
                    self.assertEqual([], box.marks())

    def test_an_unknown_hook_exits_2(self):
        # A launcher that took any path would run any script through the hook wiring. The names that exist
        # beside the guards are copied in, so the refusal is the closed set's and not a missing file's.
        for shell in self.shells():
            box = self.checkout(guards=True)
            for name in ("refresh-index.py", "index-query-hint.py"):
                shutil.copy2(box.source / name, box.hooks / name)
            scripts = box.root / ".claude" / "scripts"
            scripts.mkdir()
            (scripts / "x.sh").write_text(f"echo 'x.sh ran' >> {box.quoted(box.log)}\n", encoding="utf-8")
            box.stand_in("python3")
            for bad in (
                "index-refresh.py",
                "refresh-index.py",
                "index-query-hint.py",
                "../scripts/x.sh",
                "/etc/passwd",
                "",
                "guard-git-argv.py extra"
            ):
                with self.subTest(shell=shell, argument=bad):
                    out = box.launch(bad, shell=shell)
                    self.assertEqual(2, out.returncode, out.stderr)
                    self.assertEqual("", out.stdout)
                    self.assertIn("not a guard this launcher runs", out.stderr)
            for arguments, said in (
                ((), "usage: run-guard.sh"),
                (("guard-git-argv.py", "extra"), "not a guard this launcher runs: extra")
            ):
                with self.subTest(shell=shell, arguments=arguments):
                    out = subprocess.run(
                        [shell, str(box.launcher), *arguments],
                        input="{}",
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        env=box.env)
                    self.assertEqual(2, out.returncode, out.stderr)
                    self.assertIn(said, out.stderr)
            self.assertEqual([], box.ran())
            self.assertEqual([], box.marks())
            # The control: the same checkout runs a guard it admits, so the silence above is the refusal's.
            self.assertEqual(0, box.launch(shell=shell).returncode)
            self.assertEqual(self.PROBED, box.ran())


class TheLauncherProvesWhatItRemembers(LauncherMarkCases, unittest.TestCase):
    """The launcher remembers that its first candidate passed its probe, which saves a Python start per call.

    A mark is an empty directory named for the first candidate, so it names no program; a remembered interpreter is
    believed only on a status `run-guard.py` alone leaves, no second candidate is tried, and the mark is never opened.
    """

    def test_no_interpreter_is_reachable_beside_the_stand_ins(self):
        # The premise: a real `python3` the shell could still find would be probed in a stand-in's place. One name
        # at a time, because `dash` stops at the first it cannot find.
        look = "for name in py python3 python; do command -v $name; done; :"
        for shell in self.shells():
            with self.subTest(shell=shell):
                box = self.checkout()
                found = subprocess.run(
                    [shell, "-c", look],
                    capture_output=True,
                    encoding="utf-8",
                    env=box.env,
                    check=True)
                self.assertEqual("", found.stdout)
                # The control: the same question finds a stand-in.
                box.stand_in("python3")
                found = subprocess.run(
                    [shell, "-c", look],
                    capture_output=True,
                    encoding="utf-8",
                    env=box.env,
                    check=True)
                self.assertEqual(1, len(found.stdout.splitlines()), found.stdout)

    def test_the_second_call_starts_one_interpreter(self):
        for shell in self.shells():
            with self.subTest(shell=shell):
                box = self.checkout()
                box.stand_in("python3")

                first = box.launch(shell=shell)
                self.assertEqual(0, first.returncode, first.stderr)
                self.assertEqual(self.PROBED, box.ran())
                self.assertEqual(["run-guard.python3"], box.marks())
                self.assertEqual([], list(box.mark().iterdir()))

                before = box.ran()
                second = box.launch(shell=shell)
                self.assertEqual(0, second.returncode, second.stderr)
                self.assertEqual(self.PROVED, box.since(before))
                self.assertEqual(["run-guard.python3"], box.marks())

    def test_only_the_candidate_probed_first_is_ever_remembered(self):
        # A mark that could name a later candidate would choose, so a host whose first candidate fails its probe
        # is never remembered and pays the probe on every call.
        with self.subTest(first="py -3.14"):
            box = self.checkout()
            box.stand_in("py")
            box.stand_in("python3")
            box.launch()
            self.assertEqual(["run-guard.py-3.14"], box.marks())
            before = box.ran()
            self.assertEqual(0, box.launch().returncode)
            self.assertEqual(["py -3.14 proves guard-git-argv.py"], box.since(before))

        with self.subTest(first="python"):
            box = self.checkout()
            box.stand_in("python")
            box.launch()
            self.assertEqual(["run-guard.python"], box.marks())
            before = box.ran()
            self.assertEqual(0, box.launch().returncode)
            self.assertEqual(["python proves guard-git-argv.py"], box.since(before))

        with self.subTest(chosen="py -3", first="py -3.14"):
            box = self.checkout()
            box.stand_in("py", probe={"-3.14": 1, "-3": 0})
            for _ in range(2):
                before = box.ran()
                self.assertEqual(0, box.launch().returncode)
                self.assertEqual(["py -3.14 probe", "py -3 probe", "py -3 runs guard-git-argv.py"], box.since(before))
            self.assertEqual([], box.marks())

        with self.subTest(chosen="python", first="python3"):
            box = self.checkout()
            box.stand_in("python3", probe=1)
            box.stand_in("python")
            for _ in range(2):
                before = box.ran()
                self.assertEqual(0, box.launch().returncode)
                self.assertEqual(["python3 probe", "python probe", "python runs guard-git-argv.py"], box.since(before))
            self.assertEqual([], box.marks())

    def test_a_remembered_interpreter_that_does_not_prove_itself_refuses_the_call(self):
        # What a remembered candidate leaves with once the host moved: 127 vanished, 1 below the floor, 103 an
        # unregistered `py`, 49 the Store alias, 120 a failed flush, 126, 137 and 255 the shell's. And 0 and 2,
        # which a program that ran nothing answers; 3, 90 and 94 sit beside the proven three.
        box = self.checkout()
        box.stand_in("python")
        for status in (0, 1, 2, 3, 49, 90, 94, 103, 120, 126, 127, 137, 255):
            with self.subTest(status=status):
                box.forge()
                box.stand_in("python3", probe=1, proves=status)
                before = box.ran()
                out = box.launch()
                self.assertEqual(2, out.returncode, out.stderr)
                self.assertEqual("", out.stdout)
                self.assertIn("refusing the call", out.stderr)
                self.assertIn("forgotten", out.stderr)
                # One start, the remembered one: `python` is good and not tried, as the first may have read the event.
                self.assertEqual(self.PROVED, box.since(before))
                self.assertEqual([], box.marks())

        # Forgotten, so the next call probes, and moves on to the next candidate as the probe always has.
        before = box.ran()
        out = box.launch()
        self.assertEqual(0, out.returncode, out.stderr)
        self.assertEqual(["python3 probe", "python probe", "python runs guard-git-argv.py"], box.since(before))

    def test_the_three_proven_statuses_keep_the_mark_and_only_an_admission_passes(self):
        # A guard's 1 is a crash, never a verdict, and a PreToolUse hook blocks on 2 alone.
        prover = self.prover()
        box = self.checkout()
        box.forge()
        for proved, status in ((prover.ALLOWED, 0), (prover.REFUSED, 2), (prover.ERRORED, 2)):
            with self.subTest(proved=proved):
                box.stand_in("python3", proves=proved)
                before = box.ran()
                out = box.launch()
                self.assertEqual(status, out.returncode, out.stderr)
                self.assertEqual(self.PROVED, box.since(before))
                self.assertEqual(["run-guard.python3"], box.marks())

    def test_a_probed_guard_that_does_not_admit_is_a_refusal(self):
        # A guard run straight after its probe leaves through the launcher too: 1, a crash's, and every other
        # status but 0 leave as 2, since an interpreter's own status would let the tool run unguarded.
        for runs, status in ((0, 0), (1, 2), (2, 2), (3, 2), (120, 2), (139, 2)):
            with self.subTest(runs=runs):
                box = self.checkout()
                box.stand_in("python3", runs=runs)
                before = box.ran()
                out = box.launch()
                self.assertEqual(status, out.returncode, out.stderr)
                self.assertEqual(["python3 probe", "python3 runs guard-git-argv.py"], box.since(before))

    def test_the_proven_statuses_are_clear_of_everything_else_known(self):
        # `run-guard.py` says what the three are chosen clear of; moving one onto another program's status is red.
        prover = self.prover()
        proven = {prover.ALLOWED, prover.REFUSED, prover.ERRORED}
        self.assertEqual(3, len(proven))
        foreign = {0, 1, 2, 49, 120, 126, 127} | set(range(100, 115)) | set(range(128, 256))
        self.assertEqual(set(), proven & foreign)

    def test_a_remembered_interpreter_that_was_repointed_is_judged_as_it_is_now(self):
        # `update-alternatives --set python3` moves what the name means while its path stays put. Nothing here
        # reads either, so a repointed interpreter that still proves itself judges.
        box = self.checkout()
        box.stand_in("python3")
        box.launch()
        box.stand_in("python3", probe=1, proves=92)
        before = box.ran()
        out = box.launch()
        self.assertEqual(2, out.returncode, out.stderr)
        self.assertEqual(self.PROVED, box.since(before))
        self.assertEqual(["run-guard.python3"], box.marks())

    def test_a_forged_mark_naming_the_store_alias_refuses_instead_of_running_unguarded(self):
        # A mark for `python3`, which on Windows is the Store alias: it prints its message and exits 49, which a
        # `PreToolUse` hook reads as leave to run the tool.
        for shell in self.shells():
            with self.subTest(shell=shell):
                box = self.checkout()
                box.script(
                    "python3",
                    (
                        f"echo 'python3 alias' >> {box.quoted(box.log)}\n"
                        "echo 'Python was not found; run without arguments to install from the Microsoft Store' >&2\n"
                        "exit 49\n"))
                box.stand_in("python")
                box.forge()

                out = box.launch(shell=shell)
                self.assertEqual(2, out.returncode, out.stderr)
                self.assertEqual("", out.stdout)
                self.assertIn("Python was not found", out.stderr)
                self.assertEqual(["python3 alias"], box.ran())
                self.assertEqual([], box.marks())

                before = box.ran()
                out = box.launch(shell=shell)
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertEqual(["python3 alias", "python probe", "python runs guard-git-argv.py"], box.since(before))

    def test_a_mark_with_something_inside_cannot_be_forgotten_and_keeps_refusing(self):
        # `rmdir` removes an empty directory and nothing else, so a mark with a file in it stays and keeps
        # refusing, which is the closed direction. Nothing here deletes recursively: the planted file survives.
        box = self.checkout()
        box.stand_in("python3", proves=127)
        box.stand_in("python")
        box.forge(inside="planted")
        for _ in range(2):
            before = box.ran()
            out = box.launch()
            self.assertEqual(2, out.returncode, out.stderr)
            self.assertIn("could not be removed", out.stderr)
            self.assertIn(box.mark().name, out.stderr)
            self.assertEqual(self.PROVED, box.since(before))
        self.assertEqual(["run-guard.python3"], box.marks())
        self.assertEqual(b"planted\n", (box.mark() / "planted").read_bytes())

    def test_a_mark_cannot_choose_a_candidate_or_a_command(self):
        # `python3` is first and fails its probe; `python` is good. A mark for `python` would skip the probe if a
        # mark chose, and one for `canary` would run it. Not a differently-cased `python3`, which folds onto it.
        box = self.checkout()
        box.stand_in("python3", probe=1)
        box.stand_in("python")
        box.script("canary", f"echo 'canary ran' >> {box.quoted(box.log)}\n")
        for spelling in ("python", "py -3.14", "canary", "sh -c canary"):
            with self.subTest(spelling=spelling):
                box.forge(spelling)
                before = box.ran()
                out = box.launch()
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertEqual(["python3 probe", "python probe", "python runs guard-git-argv.py"], box.since(before))
                self.assertTrue(box.mark(spelling).is_dir())
        self.assertNotIn("run-guard.python3", box.marks())

    def test_what_is_not_a_directory_is_not_a_mark_and_is_never_opened(self):
        # A FIFO at the mark, or a file with no newline for `read`, blocks a launcher that opens it until the hook
        # times out, which does not block the tool. Each is left as found and the call returns well in time.
        box = self.checkout()
        box.stand_in("python3")
        box.cache.mkdir()
        things = {
            "an empty file": lambda p: p.write_bytes(b""),
            "a file with no newline, four mebibytes of it": lambda p: p.write_bytes(b"x" * (4 << 20)),
        }
        if hasattr(os, "mkfifo"):
            things["a FIFO nobody will ever write"] = os.mkfifo
        try:
            os.symlink(box.root / "nowhere", box.root / "probe-link")
        except OSError:
            self.assertEqual("nt", os.name, "a POSIX host could not make a symbolic link in its temp root")
        else:
            things["a link to nothing"] = lambda p: os.symlink(box.root / "nowhere", p)
        for name, make in things.items():
            with self.subTest(thing=name):
                if box.mark().exists() or box.mark().is_symlink():
                    box.mark().unlink()
                make(box.mark())
                was = os.lstat(box.mark())
                before = box.ran()
                started = time.monotonic()
                out = box.launch(timeout=60)
                self.assertLess(time.monotonic() - started, 30)
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertEqual(self.PROBED, box.since(before))
                now = os.lstat(box.mark())
                self.assertEqual((was.st_mode, was.st_size), (now.st_mode, now.st_size))

    def test_a_mark_that_cannot_be_kept_costs_the_probe_and_nothing_else(self):
        with self.subTest(obstacle="a file where the cache directory goes"):
            box = self.checkout()
            box.stand_in("python3")
            box.cache.write_bytes(b"")
            for _ in range(2):
                before = box.ran()
                out = box.launch()
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertEqual(self.PROBED, box.since(before))
            self.assertEqual(b"", box.cache.read_bytes())

        # A mark with no `run-guard.py` to run would refuse every second call: remembered, unproven, forgotten.
        with self.subTest(obstacle="no prover beside the launcher"):
            box = self.checkout()
            box.stand_in("python3")
            (box.hooks / "run-guard.py").unlink()
            for _ in range(2):
                before = box.ran()
                out = box.launch()
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertEqual(self.PROBED, box.since(before))
            self.assertEqual([], box.marks())

    def test_racing_first_calls_leave_one_empty_mark_and_nothing_beside_it(self):
        # Every launcher is held inside its probe until all are there, then let go at once. `mkdir` makes the
        # directory or finds it, so no interleaving leaves a different cache; what this holds is that each call
        # ran its guard once, the cache holds one empty mark, and the next call is remembered.
        racers = 6
        box = self.checkout()
        box.stand_in("python3", hold=True)
        box.cache.mkdir()
        children = [box.start() for _ in range(racers)]
        try:
            for _ in range(1200):
                if len(box.ran()) == racers:
                    break
                time.sleep(0.05)
            self.assertEqual(["python3 probe"] * racers, box.ran(), "not every launcher reached its probe")
            self.assertEqual([], box.marks())
        finally:
            box.gate.write_bytes(b"")
            outs = []
            for child in children:
                try:
                    outs.append(child.communicate(timeout=120))
                except subprocess.TimeoutExpired:
                    child.kill()
                    outs.append(child.communicate())
        for child, (_, stderr) in zip(children, outs):
            self.assertEqual(0, child.returncode, stderr)
        self.assertEqual(
            sorted(["python3 probe"] * racers + ["python3 runs guard-git-argv.py"] * racers),
            sorted(box.ran()))
        self.assertEqual(["run-guard.python3"], sorted(p.name for p in box.cache.iterdir()))
        self.assertEqual([], list(box.mark().iterdir()))

        before = box.ran()
        self.assertEqual(0, box.launch().returncode)
        self.assertEqual(self.PROVED, box.since(before))

    def test_a_shell_that_dies_on_the_way_refuses_the_call(self):
        # A `$0` naming a directory that is not there fails the launcher's own `cd`, and `set -e` would leave with
        # 1, which a `PreToolUse` hook reads as leave to run the tool. The trap makes it 2.
        for shell in self.shells():
            with self.subTest(shell=shell):
                box = self.checkout()
                box.stand_in("python3")
                out = subprocess.run(
                    [
                        shell,
                        "-c",
                        f". {box.quoted(box.launcher)}",
                        "/no/such/directory/run-guard.sh",
                        "guard-git-argv.py"],
                    input="{}",
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    env=box.env)
                self.assertEqual(2, out.returncode, out.stderr)
                self.assertIn("/no/such/directory", out.stderr)
                self.assertEqual([], box.ran())

    def test_a_refusal_nobody_is_reading_is_still_a_refusal(self):
        # A refusal's stderr line into a pipe nobody reads is a SIGPIPE, 141; into a closed stream, an error under
        # `set -e`. Either way the trap makes it 2.
        for shell in self.shells():
            for remembered in (True, False):
                with self.subTest(shell=shell, remembered=remembered):
                    box = self.checkout()
                    box.stand_in("python3", probe=1, proves=127)
                    if remembered:
                        box.forge()
                    # A pipe of the case's own, its reading end closed, so no reader thread meets a closed file.
                    unread, stderr = os.pipe()
                    child = subprocess.Popen(
                        [shell, str(box.launcher), "guard-git-argv.py"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=stderr,
                        env=box.env)
                    os.close(stderr)
                    os.close(unread)
                    stdout, _ = child.communicate(timeout=120)
                    self.assertEqual(2, child.returncode)
                    # Not an empty stdout: macOS's bash 3.2 flushes the refusal there on the way out.
                    self.assertNotIn(b"permissionDecision", stdout)
                    self.assertEqual(self.PROVED if remembered else ["python3 probe"], box.ran())

                    # The refusal forgot the mark, so it is made again for the second half to reach the same one.
                    if remembered:
                        box.forge()
                    before = box.ran()
                    out = subprocess.run(
                        [shell, "-c", '"$0" "$1" "$2" 2>&-', shell, str(box.launcher), "guard-git-argv.py"],
                        input="{}",
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        env=box.env)
                    self.assertEqual(2, out.returncode, out.stdout)
                    self.assertEqual(self.PROVED if remembered else ["python3 probe"], box.since(before))

    def test_no_exit_in_the_launcher_lets_a_call_through_unproven(self):
        prover = self.prover()
        code = "\n".join(self.code())
        arms = dict(re.findall(r"^\s*(\d+)\) trap - EXIT; exit (\d+) ;;$", code, re.MULTILINE))
        self.assertEqual({str(prover.ALLOWED): "0", str(prover.REFUSED): "2", str(prover.ERRORED): "2"}, arms)
        # Six `trap`s, two set, three lifted on those arms and one in `judge`, and set before anything the shell does.
        self.assertEqual(4, code.count("trap - EXIT"))
        self.assertEqual(6, len(re.findall(r"\btrap\b", code)))
        self.assertIn("set -eu", code)
        self.assertLess(code.index("trap 'exit 2' EXIT"), code.index('[ "$#"'))
        self.assertIn("trap 'exit 2' PIPE", code)
        # Every `exit` names a literal, and every literal but the proven admission and `judge`'s is a 2.
        self.assertEqual([], re.findall(r"\bexit\s+(?![0-9])\S", code))
        exits = re.findall(r"\bexit (\d+)", code)
        self.assertEqual({"0", "2"}, set(exits))
        self.assertEqual(2, exits.count("0"))
        # Nothing hands the process over, so no interpreter's own status leaves the launcher unmapped.
        self.assertNotRegex(code, r"\bexec\b")

    def test_the_mark_is_never_opened(self):
        # Of the text as well as of the FIFO above: no redirection names the mark, and nothing reads anything.
        code = "\n".join(self.code())
        self.assertNotRegex(code, r'[<>]\s*"?\$mark')
        self.assertNotRegex(code, r"\bread\b")
        self.assertNotRegex(code, r"\bcat\b")
        self.assertRegex(code, r'\[ -d "\$mark" \]')

    def test_the_remembered_interpreter_is_never_execed(self):
        # An `exec` cannot fail closed, which is why the remembered path is a child and a status, and so is the
        # probed path's one line for several guards.
        proving = [line for line in self.code() if "run-guard.py" in line and "[" not in line]
        self.assertEqual(4, len(proving), proving)
        for line in proving:
            with self.subTest(line=line):
                self.assertNotIn("exec", line)
                self.assertNotIn("&&", line)
                self.assertRegex(line, r'("\$@" \|\| status=\$\? ;;|\$guards \|\| status=\$\?)$')


class ARememberedGuardAnswersAsAProbedOne(LauncherMarkCases, unittest.TestCase):
    """A probed guard runs as the launcher's child and a remembered one through `run-guard.py`: one answer.

    These cases hand each call to the interpreter running this suite, so the guards themselves judge. A status the
    two paths reach differently, a verdict that cannot be written or a guard that does not compile, is 2 on both.
    """

    # Every guard the closed set admits, the guards that load a sibling by path last, since they leave its bytecode.
    EVENTS = (
        ("rescue-snapshot.py", bash_event("ls")),
        ("rescue-snapshot.py", "not json"),
        ("guard-sed-crlf.py", bash_event("sed -i s/a/b/ notes.txt")),
        ("guard-sed-crlf.py", "not json"),
        ("guard-git-argv.py", bash_event("ls")),
        ("guard-git-argv.py", bash_event("git push --force origin main")),
        ("guard-edit-target.py", {"tool_name": "Write", "tool_input": {}}),
        ("guard-edit-target.py", {"tool_name": "Write", "tool_input": {"file_path": "notes.txt"}}),
    )
    # `guard-git-argv.py` among them: it imports its body, so that body's bytecode is kept.
    SIBLING_LOADERS = ("guard-git-argv.py", "guard-edit-target.py")
    LOADED_BY_A_SIBLING = ("git_argv_guard.",)

    def both(self, box, guard="guard-git-argv.py", event="{}"):
        """One probed call and one remembered call, with their log lines."""
        if box.mark().is_dir():
            box.mark().rmdir()
        before = box.ran()
        probed = box.launch(guard, event)
        self.assertEqual(["python3 probe", f"python3 runs {guard}"], box.since(before))
        before = box.ran()
        remembered = box.launch(guard, event)
        self.assertEqual([f"python3 proves {guard}"], box.since(before))
        return probed, remembered

    def test_the_remembered_path_answers_as_the_probed_one_does(self):
        # Every guard the closed set admits, through both paths: the same stdout, stderr and status.
        box = self.checkout(guards=True)
        box.stand_in("python3", real=sys.executable)
        (box.root / "notes.txt").write_bytes(b"a\r\n")
        self.assertEqual(self.admitted(), {guard for guard, _ in self.EVENTS})
        cache = box.hooks / "__pycache__"
        seen = set()
        first_loader = next(index for index, (guard, _) in enumerate(self.EVENTS) if guard in self.SIBLING_LOADERS)
        self.assertGreater(first_loader, 0)
        for index, (guard, event) in enumerate(self.EVENTS):
            if index == first_loader:
                # Compiled from source, as `python guard.py` compiles it: until a guard loads a sibling, no cache.
                self.assertFalse(cache.exists(), sorted(p.name for p in cache.iterdir()) if cache.exists() else "")
            if isinstance(event, dict):
                event = json.dumps({**event, "cwd": str(box.root)})
            with self.subTest(guard=guard, event=event):
                probed, remembered = self.both(box, guard, event)
                self.assertEqual(
                    (probed.returncode, probed.stdout, probed.stderr),
                    (remembered.returncode, remembered.stdout, remembered.stderr))
                seen.add((remembered.returncode, "permissionDecision" in remembered.stdout))
        # The control: the comparison passes on two paths that both answer nothing, so both shapes were seen.
        self.assertEqual({(0, False), (0, True)}, seen)
        cached = sorted(p.name for p in cache.iterdir()) if cache.exists() else []
        for name in cached:
            with self.subTest(cached=name):
                self.assertTrue(name.startswith(self.LOADED_BY_A_SIBLING), cached)

    def test_a_guard_sees_the_same_main_module_on_both_paths(self):
        # What `python guard.py` gives a guard: its own `__main__`, its path as `__file__` and `sys.argv[0]`;
        # but for `-P`, which leaves its directory off `sys.path`. Spelled by the guard itself.
        box = self.checkout()
        box.stand_in("python3", real=sys.executable)
        (box.hooks / "guard-git-argv.py").write_text(
            "import json, os, sys\n"
            "print(json.dumps(["
            "__name__, "
            "os.path.normcase(os.path.abspath(__file__)), "
            "os.path.normcase(os.path.abspath(sys.argv[0])), "
            "len(sys.argv), "
            "sys.modules['__main__'].__dict__ is globals(), "
            "[p for p in sys.path if os.path.isdir(p) and os.path.samefile(p, os.path.dirname(__file__))]]))\n",
            encoding="utf-8",
            newline="\n")
        probed, remembered = self.both(box)
        self.assertEqual((0, 0), (probed.returncode, remembered.returncode))
        self.assertEqual(probed.stdout, remembered.stdout)
        guard = box.hooks / "guard-git-argv.py"
        seen = json.loads(remembered.stdout)
        self.assertEqual(["__main__", 1, True], [seen[0], seen[3], seen[4]])
        # Asked to be the file or directory, not to be spelled like it: macOS links its temp root into
        # `/private`, and `pwd -W` expands a Windows runner's short `RUNNER~1`.
        self.assertTrue(os.path.samefile(seen[1], guard), seen[1])
        self.assertTrue(os.path.samefile(seen[2], guard), seen[2])
        self.assertEqual([], seen[5])

    def test_a_guard_that_fails_falls_the_same_way_on_both_paths(self):
        # A guard's crash is never its verdict, and a PreToolUse hook blocks on 2 alone, so every status but 0 leaves
        # both paths as 2. A guard that ran and failed still ran: the mark is kept.
        bodies = {
            "raises": ("raise RuntimeError('boom')\n", 1, "RuntimeError: boom"),
            "raises outside Exception": ("class Stop(BaseException):\n    pass\nraise Stop('halt')\n", 1, "Stop: halt"),
            "exits with words": ("import sys\nsys.exit('in words')\n", 1, "in words"),
            "exits with nothing": ("import sys\nsys.exit()\n", 0, ""),
            "does not compile": ("def (:\n", 1, "SyntaxError"),
            "exits 3": ("import sys\nsys.exit(3)\n", 3, ""),
            "exits 2": ("import sys\nprint('no', file=sys.stderr)\nsys.exit(2)\n", 2, "no"),
        }
        box = self.checkout()
        box.stand_in("python3", real=sys.executable)
        for name, (body, status, said) in bodies.items():
            with self.subTest(guard=name):
                (box.hooks / "guard-git-argv.py").write_text(body, encoding="utf-8", newline="\n")
                probed, remembered = self.both(box)
                # Every status but 0 and 2 is a non-blocking error to the harness, and leaves the launcher as 2.
                status = 0 if status == 0 else 2
                self.assertEqual(status, probed.returncode, probed.stderr)
                self.assertIn(said, probed.stderr)
                self.assertEqual(status, remembered.returncode, remembered.stderr)
                self.assertIn(said, remembered.stderr)
                self.assertEqual("", remembered.stdout)
                self.assertEqual(["run-guard.python3"], box.marks())

    def test_a_guard_that_is_missing_is_refused_on_both_paths(self):
        # `python` answers a script it cannot open with 2; the remembered path has nothing to prove and refuses.
        box = self.checkout()
        box.stand_in("python3", real=sys.executable)
        probed, remembered = self.both(box)
        self.assertEqual((2, 2), (probed.returncode, remembered.returncode))
        self.assertEqual([], box.marks())

    def test_a_verdict_that_cannot_be_written_is_refused_on_both_paths(self):
        # A stdout that will not flush: the interpreter leaves with 120, a non-blocking error that would let the tool
        # run. The probed path maps it to 2; under `run-guard.py` the same 120 proves nothing, and the launcher refuses.
        box = self.checkout()
        box.stand_in("python3", real=sys.executable)
        (box.hooks / "guard-git-argv.py").write_text(
            "import sys\n"
            "class Full:\n"
            "    def write(self, text):\n        return len(text)\n"
            "    def flush(self):\n        raise OSError(28, 'full')\n"
            "sys.stdout = Full()\n"
            "sys.exit(0)\n",
            encoding="utf-8",
            newline="\n")
        probed, remembered = self.both(box)
        self.assertEqual(2, probed.returncode, probed.stderr)
        self.assertEqual(2, remembered.returncode, remembered.stderr)
        self.assertEqual([], box.marks())

    def test_a_closed_stream_is_not_the_remembered_paths_own_failure(self):
        # A stream closed before the interpreter started is `None`, and a `.flush()` on it would be the remembered
        # path's own crash. The interpreter leaves with the guard's 2, or 120 where Windows cannot flush at exit, and
        # the launcher leaves with 2 on both paths.
        box = self.checkout(guards=True)
        box.stand_in("python3", real=sys.executable)
        # The shipped guards fail open on an unreadable event, so the refusal is this copy's own.
        guard = box.hooks / "guard-git-argv.py"
        guard.write_text("import sys\nsys.stdin.read()\nsys.exit(2)\n", encoding="utf-8", newline="\n")
        for closed in ("1>&-", "2>&-"):
            with self.subTest(closed=closed):
                if box.mark().is_dir():
                    box.mark().rmdir()
                # What the interpreter itself leaves with, which the launcher's 2 no longer shows.
                coped = subprocess.run(
                    [box.shell, "-c", f'"$0" "$1" {closed}', Path(sys.executable).as_posix(), guard.as_posix()],
                    input="not json",
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace").returncode
                self.assertIn(coped, (2, 120))
                statuses = []
                for _ in range(2):
                    out = subprocess.run(
                        [
                            box.shell,
                            "-c",
                            f'"$0" "$1" "$2" {closed}',
                            box.shell,
                            str(box.launcher),
                            "guard-git-argv.py"],
                        input="not json",
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        env=box.env)
                    statuses.append(out.returncode)
                self.assertEqual([2, 2], statuses)
                self.assertEqual(
                    ["python3 probe", "python3 runs guard-git-argv.py", "python3 proves guard-git-argv.py"],
                    box.ran()[-3:])
                # Where the interpreter coped, the 2 is the guard's own and the mark stays; after a 120 the
                # remembered path forgot it, and the next call probes.
                self.assertEqual(["run-guard.python3"] if coped == 2 else [], box.marks())

    def run_prover(self, *arguments, version=None, event="{}"):
        """Run `run-guard.py` here, optionally claiming an older version, then `cat` what it left on stdin."""
        box = self.checkout(guards=True)
        prover = str(box.hooks / "run-guard.py")
        # Compiled by hand, as `runpy` imports modules of its own after the version is replaced; in a file, as
        # Git's `bash` rewrites a `-c` program's backslashes on the way to a native interpreter.
        program = box.root / "claim.py"
        program.write_text(
            "import sys\n"
            f"path = {prover!r}\n"
            "code = compile(open(path, 'rb').read(), path, 'exec')\n"
            f"sys.version_info = {version!r} or sys.version_info\n"
            f"sys.argv = {[prover, *arguments]!r}\n"
            "exec(code, {'__name__': '__main__', '__file__': path})\n",
            encoding="utf-8",
            newline="\n")
        return subprocess.run(
            [
                BASH,
                "-c",
                '"$0" "$1"; status=$?; echo; echo "--stdin--"; cat; exit $status',
                sys.executable,
                program.as_posix()],
            input=event,
            capture_output=True,
            encoding="utf-8",
            errors="replace")

    @staticmethod
    def split(out):
        """The prover's own stdout, and what it left unread on stdin."""
        own, _, left = out.stdout.rpartition("\n--stdin--\n")
        return own, left

    def test_an_interpreter_below_the_floor_judges_nothing(self):
        # The prover claims 3.11 and is handed an event `guard-git-argv.py` refuses: a guard that ran anyway would
        # show a deny on stdout, and the event is still whole on stdin for what the launcher does next.
        event = json.dumps(bash_event("git push --force origin main"))
        prover = self.prover()
        proven = {prover.ALLOWED, prover.REFUSED, prover.ERRORED}

        control = self.run_prover("guard-git-argv.py", event=event)
        own, left = self.split(control)
        self.assertEqual(prover.ALLOWED, control.returncode, control.stderr)
        self.assertIn("permissionDecision", own)
        self.assertEqual("", left)

        old = self.run_prover("guard-git-argv.py", event=event, version=(3, 11, 9, "final", 0))
        own, left = self.split(old)
        self.assertNotIn(old.returncode, proven | {0, 2})
        self.assertEqual("", own)
        self.assertEqual(event, left)
        self.assertIn("3.12", old.stderr)

        # A floor, not a pin: a prover that asked for 3.12 exactly would refuse every call on a newer host.
        newer = self.run_prover("guard-git-argv.py", event=event, version=(3, 14, 0, "final", 0))
        own, left = self.split(newer)
        self.assertEqual(prover.ALLOWED, newer.returncode, newer.stderr)
        self.assertIn("permissionDecision", own)

    def test_the_prover_runs_a_bare_name_beside_itself_and_nothing_else(self):
        prover = self.prover()
        proven = {prover.ALLOWED, prover.REFUSED, prover.ERRORED}
        for arguments in (
            (),
            ("guard-git-argv.py", "extra"),
            ("",),
            ("../hooks/guard-git-argv.py",),
            (str(self.HOOKS / "guard-git-argv.py"),),
            ("no-such-guard.py",)
        ):
            with self.subTest(arguments=arguments):
                out = self.run_prover(*arguments)
                own, _ = self.split(out)
                self.assertNotIn(out.returncode, proven | {0})
                self.assertEqual("", own)

    def test_the_launcher_and_the_prover_state_one_floor(self):
        floors = set(re.findall(r"sys\.version_info < \((\d+), (\d+)\)", "\n".join(self.code())))
        self.assertEqual({tuple(str(n) for n in self.prover().FLOOR)}, floors)


class SeveralGuardsShareOneInterpreter(LauncherMarkCases, unittest.TestCase):
    """One hook command names every guard of its event, and `run-guard.py` runs them in one interpreter.

    Each still decides alone: every guard runs on the whole event whatever another said, and the call is admitted
    only where each left 0 and at most one wrote a verdict. The guards here are stand-ins under the set's names.
    """

    NAMES = ("guard-git-argv.py", "rescue-snapshot.py", "guard-sed-crlf.py")
    DENY = 'print(\'{"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "%s"}}\')\n'

    def box_of(self, **bodies):
        """A checkout whose three guards each append what they read to `<name>.saw`, then run their own body."""
        box = self.checkout()
        box.stand_in("python3", real=sys.executable)
        for name in self.NAMES:
            body = bodies.get(name.replace("-", "_").removesuffix(".py"), "")
            (box.hooks / name).write_text(
                "import os, sys\n"
                "with open(__file__ + '.saw', 'a', encoding='utf-8') as saw:\n"
                "    saw.write(sys.stdin.buffer.read().decode('utf-8') + '\\n')\n" + body,
                encoding="utf-8",
                newline="\n")
        return box

    def launch(self, box, *guards, event='{"n": 1}'):
        return subprocess.run(
            [box.shell, str(box.launcher), *(guards or self.NAMES)],
            input=event,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=box.env,
            timeout=120)

    def saw(self, box):
        return {name: (box.hooks / (name + ".saw")).read_text(encoding="utf-8").splitlines()
                for name in self.NAMES if (box.hooks / (name + ".saw")).exists()}

    def both(self, box, **options):
        """One probed call and one remembered one, each of which must start the guards in one interpreter."""
        if box.mark().is_dir():
            box.mark().rmdir()
        before = box.ran()
        probed = self.launch(box, **options)
        self.assertEqual(["python3 probe", "python3 proves guard-git-argv.py"], box.since(before))
        before = box.ran()
        remembered = self.launch(box, **options)
        self.assertEqual(["python3 proves guard-git-argv.py"], box.since(before))
        self.assertEqual((probed.returncode, probed.stdout), (remembered.returncode, remembered.stdout))
        return remembered

    def test_the_settings_name_every_bash_guard_in_one_command(self):
        # The wiring this class is about: three commands would start three interpreters for one call.
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        commands = [hook["command"] for entry in settings["hooks"]["PreToolUse"] if entry.get("matcher") == "Bash"
                    for hook in entry["hooks"] if "run-guard.sh" in hook["command"]]
        self.assertEqual(1, len(commands), commands)
        self.assertEqual(sorted(self.NAMES), sorted(hook_arguments(commands[0], "run-guard.sh")))

    def test_each_guard_reads_the_whole_event_once_and_the_call_is_admitted(self):
        box = self.box_of()
        out = self.both(box, event='{"n": "событие"}')
        self.assertEqual((0, "", ""), (out.returncode, out.stdout, out.stderr))
        self.assertEqual({name: ['{"n": "событие"}'] * 2 for name in self.NAMES}, self.saw(box))

    def test_one_verdict_is_written_as_the_guard_wrote_it_and_the_others_still_run(self):
        for denier in ("guard_git_argv", "rescue_snapshot", "guard_sed_crlf"):
            with self.subTest(denier=denier):
                box = self.box_of(**{denier: self.DENY % denier})
                out = self.both(box)
                self.assertEqual(0, out.returncode, out.stderr)
                self.assertEqual(denier, json.loads(out.stdout)["hookSpecificOutput"]["permissionDecisionReason"])
                self.assertEqual(set(self.NAMES), set(self.saw(box)))

    def test_a_guard_that_fails_refuses_the_call_whatever_the_others_said(self):
        bodies = {
            "exits 2": "sys.exit(2)\n",
            "exits 3": "sys.exit(3)\n",
            "raises": "raise RuntimeError('boom')\n",
            "does not compile": "def (:\n"}
        for failing in ("guard_git_argv", "guard_sed_crlf"):
            for name, body in bodies.items():
                with self.subTest(failing=failing, how=name):
                    box = self.box_of(**{failing: body, "rescue_snapshot": self.DENY % "rescue"})
                    out = self.both(box)
                    self.assertEqual((2, ""), (out.returncode, out.stdout), out.stderr)
                    # The verdict another guard wrote is still said, on the stream exit 2 is read from.
                    self.assertIn("rescue-snapshot.py: ", out.stderr)
                    self.assertEqual(["run-guard.python3"], box.marks())
                    if name != "does not compile":
                        self.assertEqual(set(self.NAMES), set(self.saw(box)))

    def test_two_verdicts_refuse_rather_than_print_what_would_parse_as_none(self):
        box = self.box_of(guard_git_argv=self.DENY % "first", guard_sed_crlf=self.DENY % "second")
        out = self.both(box)
        self.assertEqual((2, ""), (out.returncode, out.stdout), out.stderr)
        self.assertIn("first", out.stderr)
        self.assertIn("second", out.stderr)

    def test_what_one_guard_changes_is_not_the_next_ones_start(self):
        spoil = ("os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
                 "os.environ['SPOILED'] = '1'\nsys.path.insert(0, 'spoiled')\nsys.stdout = None\nsys.stdin = None\n")
        tell = ("import json\n"
                "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'deny', 'permissionDecisionReason': "
                "[os.getcwd(), os.environ.get('SPOILED'), 'spoiled' in sys.path, sys.argv, __name__]}}))\n")
        box = self.box_of(guard_git_argv=spoil, guard_sed_crlf=tell)
        out = subprocess.run(
            [box.shell, str(box.launcher), *self.NAMES],
            input="{}",
            capture_output=True,
            encoding="utf-8",
            env=box.env,
            cwd=str(box.root),
            timeout=120)
        self.assertEqual(0, out.returncode, out.stderr)
        cwd, spoiled, on_path, argv, name = json.loads(out.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertTrue(os.path.samefile(cwd, box.root), cwd)
        self.assertEqual((None, False, "__main__"), (spoiled, on_path, name))
        self.assertEqual(1, len(argv), argv)
        self.assertTrue(os.path.samefile(argv[0], box.hooks / "guard-sed-crlf.py"), argv)

    def test_a_guard_that_is_missing_runs_none_and_refuses(self):
        box = self.box_of()
        (box.hooks / "guard-sed-crlf.py").unlink()
        for _ in range(2):
            out = self.launch(box)
            self.assertEqual((2, ""), (out.returncode, out.stdout), out.stderr)
        self.assertEqual({}, self.saw(box))
        self.assertEqual([], box.marks())

    def test_a_name_outside_the_set_refuses_every_guard_named_beside_it(self):
        box = self.box_of()
        for guards in (
            ("guard-git-argv.py", "extra"),
            ("../hooks/guard-git-argv.py", "guard-sed-crlf.py"),
            ("guard-git-argv.py", ""),
            ("guard-git-argv.py", "refresh-index.py")
        ):
            with self.subTest(guards=guards):
                out = self.launch(box, *guards)
                self.assertEqual((2, ""), (out.returncode, out.stdout), out.stderr)
                self.assertIn("not a guard this launcher runs", out.stderr)
        self.assertEqual(([], {}), (box.ran(), self.saw(box)))

    def test_guards_that_overrun_their_shared_budget_refuse_rather_than_time_out(self):
        # The harness ends a hook at its timeout and drops what it held, so the first guard's verdict would be lost
        # while a later one ran on. The copy's budget is cut to a second; the shipped one is held below.
        box = self.box_of(guard_git_argv=self.DENY % "held", rescue_snapshot="import time\ntime.sleep(60)\n")
        prover = box.hooks / "run-guard.py"
        shipped = prover.read_text(encoding="utf-8")
        self.assertEqual(1, shipped.count("\nBUDGET = 50\n"))
        prover.write_text(shipped.replace("\nBUDGET = 50\n", "\nBUDGET = 1\n"), encoding="utf-8", newline="\n")
        for path in ("probed", "remembered"):
            with self.subTest(path=path):
                start = time.monotonic()
                out = self.launch(box)
                self.assertLess(time.monotonic() - start, 30)
                self.assertEqual((2, ""), (out.returncode, out.stdout), out.stderr)
                self.assertIn("did not finish within 1 s together", out.stderr)
        self.assertEqual(["run-guard.python3"], box.marks())

    def test_the_shared_budget_is_below_the_timeout_the_guards_run_under(self):
        # No guard command sets a timeout, so each runs under the harness's default: ten minutes by its reference,
        # sixty seconds once, and the budget stays below either.
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        guards = [hook for entries in settings["hooks"].values() for entry in entries for hook in entry["hooks"]
                  if "run-guard.sh" in hook["command"]]
        self.assertEqual(3, len(guards), guards)
        for hook in guards:
            self.assertNotIn("timeout", hook)
        self.assertLess(self.prover().BUDGET, 60)

    def test_a_guard_the_harness_gets_no_verdict_from_refuses_the_call(self):
        # A guard ended at its limit, or whose shell or launcher never started, never reaches the launcher's exit 2.
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        guards = [(event, hook) for event, entries in settings["hooks"].items() for entry in entries
                  for hook in entry["hooks"] if "run-guard.sh" in hook["command"]]
        self.assertEqual(["PreToolUse"] * 3, [event for event, _ in guards], guards)
        for _, hook in guards:
            with self.subTest(command=hook["command"]):
                self.assertEqual("block", hook.get("onFailure"))
                # The field does nothing on a background hook.
                self.assertFalse(hook.get("async") or hook.get("asyncRewake"))

    def test_a_verdict_that_cannot_be_written_refuses(self):
        box = self.box_of(guard_sed_crlf=self.DENY % "unwritten")
        self.launch(box)
        out = subprocess.run(
            [box.shell, "-c", '"$0" "$@" 1>&-', box.shell, str(box.launcher), *self.NAMES],
            input="{}",
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=box.env)
        self.assertEqual(2, out.returncode, out.stderr)


if __name__ == "__main__":
    unittest.main()
