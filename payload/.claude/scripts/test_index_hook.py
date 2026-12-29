"""index-hook.sh: the root check and the index refresh start on whatever Python the host has, and never exit 2.

A raw `py -3.14` exits 127 where the Windows launcher is absent, so on macOS and Linux neither hook ran. These cases
run each registered command's arguments through the launcher with stand-in interpreters on a PATH built here.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from review_helpers import (  # noqa: F401 - unittest calls setUpModule
    BASH,
    SCRIPTS,
    SETTINGS,
    assert_starts_no_program_the_shell_replaces,
    hook_arguments,
    interpreter_stand_ins,
    setUpModule)

WRAPPER = SCRIPTS.parent / "hooks" / "index-hook.sh"
HOOKS = ("index-mcp-root.py", "refresh-index.py")
# Each hook under the events it has to run under, and the matcher it runs with there.
WIRED = {
    ("PreToolUse", "index-mcp-root.py"): "mcp__codebase-index__.*",
    ("PostToolUse", "refresh-index.py"): "Edit|Write|NotebookEdit|MultiEdit|Bash|PowerShell",
    ("SessionStart", "refresh-index.py"): None,
}


def registered():
    """(event, matcher, command) for every hook command settings.json holds."""
    events = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
    return [(event, entry.get("matcher"), hook.get("command", ""))
            for event, entries in events.items() for entry in entries for hook in entry.get("hooks", [])]


class TheWiring(unittest.TestCase):
    def test_every_command_naming_an_index_hook_goes_through_the_launcher(self):
        # The subject: every command these cases have to judge, found by the hook it names, not by the launcher.
        found = [(event, command) for event, _, command in registered() if any(h in command for h in HOOKS)]
        self.assertEqual(len(WIRED), len(found), found)
        for event, command in found:
            with self.subTest(event=event, command=command):
                self.assertTrue(hook_arguments(command, WRAPPER.name), command)
                self.assertNotIn("py -3.14", command)

    def test_each_hook_runs_under_its_events_and_names_the_event_it_runs_under(self):
        wired = {}
        for event, matcher, command in registered():
            if arguments := hook_arguments(command, WRAPPER.name):
                named, hook = arguments
                self.assertEqual(event, named, command)
                wired[(event, hook)] = matcher
        self.assertEqual(WIRED, wired)


class TheLauncher(unittest.TestCase):
    def path_with(self, **programs):
        """A PATH holding the shell's own tools and stand-ins named by `programs`, each a bash body, and no other
        interpreter the launcher looks for."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        for name, body in programs.items():
            program = Path(d) / name
            program.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
            program.chmod(0o755)
        # macOS splits these between /bin and /usr/bin, so each one `cat`'s directory lacks adds its own.
        tools = os.path.dirname(shutil.which("cat"))
        for tool in ("dirname", "mktemp", "rm"):
            if shutil.which(tool, path=tools) is None:
                tools += os.pathsep + os.path.dirname(shutil.which(tool))
        if any(shutil.which(name, path=tools) for name in ("py", "python3", "python")):
            # Linux and macOS keep a real `python3` beside `cat`, which the launcher would reach before a stand-in
            # `python`, so the tools go in through links of their own; Windows' Git tools hold none.
            linked = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, linked, ignore_errors=True)
            for tool in ("bash", "cat", "dirname", "mktemp", "rm", "touch"):
                os.symlink(shutil.which(tool), Path(linked) / tool)
            tools = linked
        for interpreter in ("py", "python3", "python"):
            self.assertIsNone(shutil.which(interpreter, path=tools), f"the tools directories hold a `{interpreter}`")
        return d + os.pathsep + tools, Path(d)

    def launch(self, path, event, hook, stdin='{"cwd":"x"}\n'):
        env = dict(os.environ, PATH=path, CLAUDE_PROJECT_DIR=str(SCRIPTS.parent.parent))
        return subprocess.run(
            [BASH, str(WRAPPER), event, hook],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=60)

    def test_each_registered_command_runs_where_there_is_no_windows_launcher(self):
        # macOS and Linux: no `py`, a `python3`. The stand-in returns its input and proves its start with 91, so the
        # payload crossing both ways says the command started an interpreter and handed it the event.
        for (event, hook) in WIRED:
            for interpreter in ("python3", "python"):
                with self.subTest(event=event, hook=hook, interpreter=interpreter):
                    path, d = self.path_with(**{interpreter: 'echo "$@" > "$(dirname "$0")/argv"; cat; exit 91\n'})
                    r = self.launch(path, event, hook)
                    self.assertEqual((0, '{"cwd":"x"}\n'), (r.returncode, r.stdout), r.stderr)
                    argv = (d / "argv").read_text(encoding="utf-8")
                    self.assertTrue(argv.startswith("-P -c "), argv)
                    self.assertTrue(argv.endswith(f" {hook}\n"), argv)

    def test_py_is_taken_before_python3(self):
        # Windows' `python3` is the Store alias: on PATH and not Python.
        path, _ = self.path_with(
            py='[ "$1" = -3.14 ] && echo from-py && exit 91\n',
            python3="echo from-python3; exit 91\n")
        r = self.launch(path, "SessionStart", "refresh-index.py")
        self.assertEqual((0, "from-py\n"), (r.returncode, r.stdout), r.stderr)

    def test_a_hook_that_fails_leaves_a_line_naming_it_and_still_exits_zero(self):
        # Exit 2 under PreToolUse refuses every index call; an interpreter too old for `-P` exits 2 on it.
        for (event, hook) in WIRED:
            with self.subTest(event=event, hook=hook):
                # It proves its start with 92 and ends its output on the hook's status, so the exit is the hook's.
                path, _ = self.path_with(python3="echo half; printf '\\n2'; exit 92\n")
                r = self.launch(path, event, hook)
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertNotIn("half", r.stdout)
                out = json.loads(r.stdout)["hookSpecificOutput"]
                self.assertEqual(event, out["hookEventName"])
                self.assertNotIn("permissionDecision", out)
                self.assertIn(f"{hook} did not run (exit 2 under python3)", out["additionalContext"])

    def test_a_run_whose_status_was_not_written_is_named_unknown(self):
        path, _ = self.path_with(python3="echo half; exit 92\n")
        r = self.launch(path, "PreToolUse", "index-mcp-root.py")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn(
            "did not run (exit unknown under python3)",
            json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_a_status_that_proves_nothing_passes_to_the_next_candidate(self):
        # A Python below 3.11 refuses `-P` with 2 and the Store alias leaves 49, neither of them the hook's.
        path, _ = self.path_with(py="exit 49\n", python3="exit 2\n", python="echo from-python; exit 91\n")
        r = self.launch(path, "SessionStart", "refresh-index.py")
        self.assertEqual((0, "from-python\n"), (r.returncode, r.stdout), r.stderr)

    def test_a_run_ended_by_a_signal_is_not_run_again(self):
        # The hook may have run, so the next candidate is not started: the line names the status and the candidate.
        path, d = self.path_with(py="exit 137\n", python3='touch "$(dirname "$0")/ran"; exit 91\n')
        r = self.launch(path, "PreToolUse", "index-mcp-root.py")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn(
            "did not run (exit 137 under py -3.14)",
            json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])
        self.assertFalse((d / "ran").exists())

    def test_each_hook_runs_under_the_python_the_shared_rule_chooses(self):
        # A `py` with no 3.14 ran neither hook under a blind pinned `py`,
        # nor did a 3.13 `python3` beside a `py` that runs none.
        for stand_ins, chosen in (({"py": {"-3": (3, 13, 0)}}, "py -3"), ({"python3": (3, 13, 0)}, "python3")):
            for (event, hook) in WIRED:
                with self.subTest(chosen=chosen, event=event, hook=hook):
                    path, d = self.path_with()
                    interpreter_stand_ins(d, **stand_ins)
                    r = self.launch(path, event, hook)
                    self.assertEqual((0, f"RAN {chosen}\n"), (r.returncode, r.stdout), r.stderr)

    def test_no_python_on_the_floor_leaves_a_line_naming_the_want(self):
        path, d = self.path_with()
        interpreter_stand_ins(d, py={"-3": (3, 11, 0)}, python3=(3, 11, 0), python=(3, 10, 0))
        r = self.launch(path, "PreToolUse", "index-mcp-root.py")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn(
            "did not run (exit 127 under no Python 3.12 or newer)",
            json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_the_real_hook_runs_through_it(self):
        # The positive control on the shipped files and this host's own interpreters: the root check, handed an
        # event naming no tool, lets it through and says nothing, so any output here is the failure line. Not the
        # refresh, which would refresh the checkout this suite runs in.
        r = subprocess.run(
            [BASH, str(WRAPPER), "PreToolUse", "index-mcp-root.py"],
            input="{}",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            env=dict(os.environ, CLAUDE_PROJECT_DIR=str(SCRIPTS.parent.parent)))
        self.assertEqual((0, ""), (r.returncode, r.stdout), r.stderr)

    def test_the_wrapper_starts_no_program_for_what_the_shell_does_itself(self):
        assert_starts_no_program_the_shell_replaces(self, WRAPPER)

    def test_a_hook_outside_the_set_starts_nothing(self):
        path, d = self.path_with(python3='touch "$(dirname "$0")/ran"\n')
        r = self.launch(path, "PreToolUse", "guard-git-argv.py")
        self.assertEqual((0, ""), (r.returncode, r.stdout), r.stderr)
        self.assertIn("not a hook this launcher runs", r.stderr)
        self.assertFalse((d / "ran").exists())



@unittest.skipUnless(os.name == "nt", "every other host's file is mktemp's, whose name says nothing of its maker")
class TheLeftOverFiles(unittest.TestCase):
    """A wrapper killed at its hook's limit leaves its held-output file, which the next one clears."""

    def sh(self, script, *args):
        r = subprocess.run(
            [BASH, "-c", script, "held", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60)
        self.assertEqual(0, r.returncode, r.stderr)
        return r.stdout.split()

    def test_each_wrapper_clears_the_files_of_ended_processes_and_no_other(self):
        for name in ("hint-bound", "index-hook"):
            with self.subTest(wrapper=name):
                wrapper = (SCRIPTS.parent / "hooks" / f"{name}.sh").as_posix()
                hook = {"hint-bound": "index-query-hint.py", "index-hook": "index-mcp-root.py"}[name]
                # The pid of a shell that has ended, and this one's, which lives until its wrapper's run is over. Several
                # runs, since one takes fifty and the machine's own leftovers may come first.
                said = self.sh(
                    'dead=$(sh -c "echo \\$\\$"); d="/tmp/$1.$dead.7"; l="/tmp/$1.$$.7"; o="/tmp/$1.notes"; : > "$d"; : > "$l"; '
                    ': > "$o"; for i in {1..20}; do [ -e "$d" ] || break; '
                    'PATH=/usr/bin bash "$2" E "$3" < /dev/null > /dev/null 2>&1; done; '
                    'for f in "$d" "$l" "$o"; do [ -e "$f" ] && echo kept || echo gone; done; rm -f "$d" "$l" "$o"',
                    name,
                    wrapper,
                    hook)
                self.assertEqual(["gone", "kept", "kept"], said)

    def test_a_run_takes_at_most_fifty(self):
        helper = (SCRIPTS.parent / "hooks" / "held-output.sh").as_posix()
        name = f"held-{os.getpid()}-{os.urandom(4).hex()}"
        said = self.sh(
            'dead=$(sh -c "echo \\$\\$"); for i in {1..60}; do : > "/tmp/$2.$dead.$i"; done; . "$1"; hold_output "$2"; '
            'echo "${#left_over[@]}"; rm -f "/tmp/$2".*',
            helper,
            name)
        self.assertEqual(["50"], said)

    def test_a_bash_built_for_cygwin_is_git_bash_where_msystem_is_set(self):
        helper = (SCRIPTS.parent / "hooks" / "held-output.sh").as_posix()
        for system, own in (("MINGW64", "own"), ("", "mktemp")):
            with self.subTest(msystem=system):
                name = f"held-{os.getpid()}-{os.urandom(4).hex()}"
                said = self.sh(
                    'OSTYPE=cygwin MSYSTEM="$3"; . "$1"; hold_output "$2"; '
                    'case "$out" in "/tmp/$2."*) echo own ;; *) echo mktemp ;; esac; rm -f "$out"',
                    helper,
                    name,
                    system)
                self.assertEqual([own], said)


class TheHeldStatus(unittest.TestCase):
    """held-output.sh's `held_status`: a failed run's status is the held file's last line, and anything else there,
    a run that could not write one, is `unknown` rather than a number read from the hook's own output."""

    def test_the_last_line_is_the_status_and_any_other_is_unknown(self):
        helper = (SCRIPTS.parent / "hooks" / "held-output.sh").as_posix()
        for held, status in (
            ("half\n\n3", "3"),
            ("\n1", "1"),
            ("half\n", "unknown"),
            ("half 2", "unknown"),
            ("\n2x", "unknown"),
            ("", "unknown")
        ):
            with self.subTest(held=held):
                with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="") as file:
                    file.write(held)
                self.addCleanup(os.unlink, file.name)
                r = subprocess.run(
                    [
                        BASH,
                        "-c",
                        '. "$1"; out="$2"; held_status; printf %s "$rc"',
                        "held",
                        helper,
                        Path(file.name).as_posix()],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60)
                self.assertEqual((0, status), (r.returncode, r.stdout), r.stderr)

if __name__ == "__main__":
    unittest.main()
