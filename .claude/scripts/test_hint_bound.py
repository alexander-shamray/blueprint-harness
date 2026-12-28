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

from review_helpers import (  # noqa: F401 - unittest calls setUpModule
    BASH,
    SCRIPTS,
    SETTINGS,
    assert_starts_no_program_the_shell_replaces,
    interpreter_stand_ins,
    setUpModule)

WRAPPER = SCRIPTS.parent / "hooks" / "hint-bound.sh"
HINTS = (("UserPromptSubmit", "index-query-hint.py"), ("PreToolUse", "index-search-hint.py"))


class HintBound(unittest.TestCase):
    def run_wrapper(self, event, hook, py_body, stdin="", bound="10", stand_ins=None, start=None):
        # A `py` shim on PATH, the shape every stubbed helper test here uses, whose `py_body` is the hook's run and
        # proves its start as pick-python.sh's `run_hook` reads it; or its stand-ins, named as
        # review_helpers.interpreter_stand_ins takes them.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        if stand_ins is None:
            py = Path(d) / "py"
            py.write_text("#!/usr/bin/env bash\n" + py_body, encoding="utf-8")
        else:
            interpreter_stand_ins(d, **stand_ins)
            py = Path(d) / "py"
        py.chmod(0o755)
        env = dict(os.environ)
        env["PATH"] = d + os.pathsep + env["PATH"]
        env["HINT_BOUND_SECONDS"] = bound
        env["CLAUDE_PROJECT_DIR"] = str(SCRIPTS.parent.parent)
        if start is not None:
            # A start that took its time, which the shell's own clock counts. The wrapper's shell reads it first and
            # drops the name, so no stub's shell does: bash 3.2 has not put the script in `$0` yet to be told by.
            slow = Path(d) / "start.sh"
            slow.write_text(f"unset BASH_ENV\n{start}\n", encoding="utf-8", newline="\n")
            env["BASH_ENV"] = slow.as_posix()
        began = time.monotonic()
        r = subprocess.run(
            [BASH, str(WRAPPER), event, hook],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        return r, time.monotonic() - began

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

    def test_a_shell_slow_to_start_leaves_the_hook_what_is_left_of_the_limit(self):
        # The harness counts its limit from before the shell starts: the whole bound on top of a slow start
        # passed it, and the line was discarded with the hook. `SECONDS=9` is a start of nine seconds, not waited for.
        for start, least, most in (("sleep 5", 1, 8), ("SECONDS=9", 1, 4), ("SECONDS=40", 1, 1), ("SECONDS=0", 9, 10)):
            with self.subTest(start=start):
                r, _ = self.run_wrapper("PreToolUse", "index-search-hint.py", "printf '\\n2'; exit 92\n", start=start)
                self.assertEqual(0, r.returncode, r.stderr)
                said = re.search(r"after at most (\d+) s", r.stdout)
                self.assertTrue(said and least <= int(said[1]) <= most, r.stdout)

    def test_the_hint_runs_under_the_python_the_shared_rule_chooses(self):
        # A `py` with no 3.14 failed every hint under a blind pinned `py`,
        # and so did a 3.13 `python3` beside a `py` that runs none.
        for stand_ins, chosen in (({"py": {"-3": (3, 13, 0)}}, "py -3"), ({"python3": (3, 13, 0)}, "python3")):
            with self.subTest(chosen=chosen):
                r, _ = self.run_wrapper("UserPromptSubmit", "index-query-hint.py", "", stand_ins=stand_ins)
                self.assertEqual((0, f"RAN {chosen}\n"), (r.returncode, r.stdout), r.stderr)

    def test_no_python_on_the_floor_leaves_the_line(self):
        r, _ = self.run_wrapper(
            "PreToolUse",
            "index-search-hint.py",
            "",
            stand_ins={"py": {"-3": (3, 11, 0)}, "python3": (3, 11, 0)})
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("did not run (exit 127", r.stdout)

    def test_a_hook_that_fails_leaves_the_line_and_still_exits_zero(self):
        # Exit 2 under these events blocks the prompt or the call.
        r, _ = self.run_wrapper("UserPromptSubmit", "index-query-hint.py", "echo half; printf '\\n2'; exit 92\n")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("did not run (exit 2 after", r.stdout)
        self.assertNotIn("half", r.stdout)

    def test_a_hook_that_answers_is_passed_through_with_its_input(self):
        # The positive control: `cat` is a hook that returns its input, so the payload crosses both ways.
        payload = '{"prompt":"where is the saga"}\n'
        r, _ = self.run_wrapper("UserPromptSubmit", "index-query-hint.py", "cat; exit 91\n", stdin=payload)
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(payload, r.stdout)

    def test_a_host_without_the_windows_launcher_runs_python3(self):
        # macOS and Linux have no `py`; a PATH holding only the shell's own tools and a `python3` stands for one.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        python3 = Path(d) / "python3"
        python3.write_text("#!/usr/bin/env bash\ncat; exit 91\n", encoding="utf-8")
        python3.chmod(0o755)
        # macOS splits these between /bin and /usr/bin, so each one `cat`'s directory lacks adds its own.
        tools = os.path.dirname(shutil.which("cat"))
        for tool in ("dirname", "mktemp", "rm", "sleep"):
            if shutil.which(tool, path=tools) is None:
                tools += os.pathsep + os.path.dirname(shutil.which(tool))
        self.assertIsNone(shutil.which("py", path=tools), "the shell's tools directories hold a `py`")
        env = dict(os.environ, PATH=d + os.pathsep + tools, CLAUDE_PROJECT_DIR=str(SCRIPTS.parent.parent))
        payload = '{"prompt":"where is the saga"}\n'
        r = subprocess.run(
            [BASH, str(WRAPPER), "UserPromptSubmit", "index-query-hint.py"],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env)
        self.assertEqual((0, payload), (r.returncode, r.stdout), r.stderr)

    def test_a_hook_that_answers_with_nothing_leaves_nothing(self):
        r, _ = self.run_wrapper("PreToolUse", "index-search-hint.py", "exit 91\n")
        self.assertEqual((0, ""), (r.returncode, r.stdout))

    def test_the_wrapper_starts_no_program_for_what_the_shell_does_itself(self):
        assert_starts_no_program_the_shell_replaces(self, WRAPPER)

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

    def test_the_limit_the_wrapper_counts_down_is_the_one_the_harness_holds(self):
        limit = re.search(r"^HINT_LIMIT_SECONDS=(\d+)$", WRAPPER.read_text(encoding="utf-8"), re.M)
        wrapped = {h["timeout"] for _, h in self.commands() if "hint-bound.sh" in h["command"]}
        self.assertEqual(wrapped, {int(limit[1])} if limit else None)


if __name__ == "__main__":
    unittest.main()
