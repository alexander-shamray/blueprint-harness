"""hint-bound.sh: a hint hook that stalls or fails leaves a visible line, and one that answers is passed through.

The harness discards the output of a hook it kills at its timeout, so the line has to come from a bound this wrapper
holds below that timeout; `settings.json` must route both hint hooks through it and give them room above the bound.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, SETTINGS, code_lines, interpreter_stand_ins, setUpModule

WRAPPER = SCRIPTS.parent / "hooks" / "hint-bound.sh"
# A shim's answer to pick-python.sh's version probe, ahead of what it does when the hook runs.
PROBE_PASSES = "case \"$*\" in *'sys.version_info < (3, 12)'*) exit 0 ;; esac\n"
HINTS = (("UserPromptSubmit", "index-query-hint.py"), ("PreToolUse", "index-search-hint.py"))


class HintBound(unittest.TestCase):
    # The program gh-read-bound.sh's `bounded` looks for; None leaves GNU `timeout` to answer where it is installed.
    TIMEOUT = None

    def run_wrapper(self, event, hook, py_body, stdin="", bound="10", probe=PROBE_PASSES, stand_ins=None):
        # A `py` shim on PATH, the shape every stubbed helper test here uses, which passes pick-python.sh's probe
        # unless told otherwise, so `py_body` is the hook's run; or pick-python.sh's stand-ins, named as
        # review_helpers.interpreter_stand_ins takes them.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        if stand_ins is None:
            py = Path(d) / "py"
            py.write_text("#!/usr/bin/env bash\n" + probe + py_body, encoding="utf-8")
        else:
            interpreter_stand_ins(d, **stand_ins)
            py = Path(d) / "py"
        py.chmod(0o755)
        env = dict(os.environ)
        env["PATH"] = d + os.pathsep + env["PATH"]
        env["HINT_BOUND_SECONDS"] = bound
        env["CLAUDE_PROJECT_DIR"] = str(SCRIPTS.parent.parent)
        if self.TIMEOUT is not None:
            env["GH_READ_TIMEOUT"] = self.TIMEOUT
        start = time.monotonic()
        r = subprocess.run(
            [BASH, str(WRAPPER), event, hook],
            input=stdin, capture_output=True, text=True, encoding="utf-8", env=env,
        )
        return r, time.monotonic() - start

    def test_a_stalled_hook_leaves_a_line_naming_it_at_the_bound(self):
        for event, hook in HINTS:
            with self.subTest(hook=hook):
                r, took = self.run_wrapper(event, hook, "exec sleep 90\n", bound="1")
                self.assertLess(took, 60)
                self.assertEqual(0, r.returncode, r.stderr)
                out = json.loads(r.stdout)["hookSpecificOutput"]
                self.assertEqual(event, out["hookEventName"])
                self.assertIn(hook, out["additionalContext"])
                self.assertIn("did not run", out["additionalContext"])

    def test_a_probe_that_stalls_is_held_by_the_same_bound(self):
        # The interpreter is chosen inside the bound, since its probes start the launcher a stall would hold.
        r, took = self.run_wrapper("UserPromptSubmit", "index-query-hint.py", "exec sleep 90\n", bound="1", probe="")
        self.assertLess(took, 60)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("did not run", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_the_hint_runs_under_the_python_the_shared_rule_chooses(self):
        # A `py` with no 3.12 failed every hint under a blind `py -3.12`,
        # and so did a 3.13 `python3` beside a `py` that runs none.
        for stand_ins, chosen in (({"py": {"-3": (3, 13, 0)}}, "py -3"), ({"python3": (3, 13, 0)}, "python3")):
            with self.subTest(chosen=chosen):
                r, _ = self.run_wrapper("UserPromptSubmit", "index-query-hint.py", "", stand_ins=stand_ins)
                self.assertEqual((0, f"RAN {chosen}\n"), (r.returncode, r.stdout), r.stderr)

    def test_no_python_on_the_floor_leaves_the_line(self):
        r, _ = self.run_wrapper("PreToolUse", "index-search-hint.py", "",
                                stand_ins={"py": {"-3": (3, 11, 0)}, "python3": (3, 11, 0)})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("did not run (exit 127", r.stdout)

    def test_a_hook_that_fails_leaves_the_line_and_still_exits_zero(self):
        # Exit 2 under these events blocks the prompt or the call.
        r, _ = self.run_wrapper("UserPromptSubmit", "index-query-hint.py", "echo half; exit 2\n")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("did not run", r.stdout)
        self.assertNotIn("half", r.stdout)

    def test_a_hook_that_answers_is_passed_through_with_its_input(self):
        # The positive control: `cat` is a hook that returns its input, so the payload crosses both ways.
        payload = '{"prompt":"where is the saga"}\n'
        r, _ = self.run_wrapper("UserPromptSubmit", "index-query-hint.py", "cat\n", stdin=payload)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(payload, r.stdout)

    def test_a_host_without_the_windows_launcher_runs_python3(self):
        # macOS and Linux have no `py`; a PATH holding only the shell's own tools and a `python3` stands for one.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        python3 = Path(d) / "python3"
        python3.write_text("#!/usr/bin/env bash\ncat\n", encoding="utf-8")
        python3.chmod(0o755)
        # macOS splits these between /bin and /usr/bin, so each one `cat`'s directory lacks adds its own.
        tools = os.path.dirname(shutil.which("cat"))
        for tool in ("dirname", "mktemp", "rm", "sleep"):
            if shutil.which(tool, path=tools) is None:
                tools += os.pathsep + os.path.dirname(shutil.which(tool))
        self.assertIsNone(shutil.which("py", path=tools), "the shell's tools directories hold a `py`")
        env = dict(os.environ, PATH=d + os.pathsep + tools, CLAUDE_PROJECT_DIR=str(SCRIPTS.parent.parent))
        payload = '{"prompt":"where is the saga"}\n'
        r = subprocess.run([BASH, str(WRAPPER), "UserPromptSubmit", "index-query-hint.py"], input=payload,
                           capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual((0, payload), (r.returncode, r.stdout), r.stderr)

    def test_a_hook_that_answers_with_nothing_leaves_nothing(self):
        r, _ = self.run_wrapper("PreToolUse", "index-search-hint.py", "exit 0\n")
        self.assertEqual((0, ""), (r.returncode, r.stdout))

    def test_the_wrapper_starts_no_program_for_what_the_shell_does_itself(self):
        # Git Bash starts two processes for each program it runs, on every call of every session: the wrapper cuts
        # its own directory, reads its file back itself, and reaches `mktemp` only off Git Bash or past a failure.
        code = code_lines(WRAPPER.read_text(encoding="utf-8"))
        for program in ("dirname", "cat", "basename"):
            with self.subTest(program=program):
                self.assertEqual([], [line for line in code if re.search(rf"(?<![\w-]){program}(?![\w-])", line)])
        self.assertEqual(2, sum("$(mktemp)" in line for line in code), code)
        # Git Bash alone: Cygwin's `/tmp` is one directory for every user.
        self.assertEqual(1, sum(line.strip() == "msys)" for line in code))
        self.assertEqual([], [line for line in code if "cygwin" in line])

    def test_a_hook_outside_the_set_starts_nothing(self):
        # A `py` that leaves a mark if it runs at all: a name outside the two hints must not reach an interpreter.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        mark = Path(d) / "ran"
        for hook in ("../scripts/sync_pr.py", "index-hook.sh", "refresh-index.py"):
            with self.subTest(hook=hook):
                r, _ = self.run_wrapper("PreToolUse", hook, f'touch "{mark.as_posix()}"\n')
                self.assertEqual((0, ""), (r.returncode, r.stdout), r.stderr)
                self.assertIn("not a hook this launcher runs", r.stderr)
                self.assertFalse(mark.exists())


class HintBoundUnderTheWatchdog(HintBound):
    """Every case above where no `timeout` is installed, as on macOS, so the bound is the watchdog's."""

    TIMEOUT = "no-such-timeout"


class HintHooksAreWired(unittest.TestCase):
    def commands(self):
        events = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        for event, groups in events.items():
            for group in groups:
                for hook in group["hooks"]:
                    yield event, hook

    # Which hooks are routed through it, and how they start, is held by the two hint suites' wiring cases.
    def test_the_default_bound_is_below_every_wrapped_hooks_timeout(self):
        default = int(re.search(r"HINT_BOUND_SECONDS:-(\d+)", WRAPPER.read_text(encoding="utf-8")).group(1))
        wrapped = [h for _, h in self.commands() if "hint-bound.sh" in h["command"]]
        self.assertEqual(2, len(wrapped))
        for hook in wrapped:
            with self.subTest(command=hook["command"]):
                self.assertLess(default, hook["timeout"])


if __name__ == "__main__":
    unittest.main()
