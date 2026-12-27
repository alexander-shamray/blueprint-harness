"""The harness's hooks: how many shells each starts, the one Claude Code starts included.

Each bash Git Bash starts can wait seconds for the host name, so one past the first ends a hook at its limit. Why:
docs/harness-boundaries.md (*Index hint hooks and hook wiring*). Each hook runs as Claude Code runs it.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from review_helpers import BASH, HOOKS, SCRIPTS, hook_arguments, hook_command, setUpModule  # noqa: F401

BASE = SCRIPTS.parents[1] / ".harness" / "settings.base.json"
# The shell Claude Code starts for a hook's command: Git Bash on Windows and `sh` elsewhere.
SHELL = BASH if os.name == "nt" else shutil.which("sh")
# The wrappers written for bash, which bash runs where `sh` is another shell.
BASH_ONLY = ("hint-bound.sh", "index-hook.sh")
# The seconds a host name may take with every hook still inside its limit.
SLOW_HOST_NAME = 5
SESSION = uuid.uuid4().hex


def event(name, **fields):
    return {"hook_event_name": name, "session_id": SESSION, **fields}


def tool(name, given, when="PreToolUse"):
    return event(when, tool_name=name, tool_input=given, tool_use_id="toolu_x1")


REFUSED = {"command": "git push --force origin main"}
# Each hook command, by the script and the arguments it is wired with: the event that takes it past its early exits,
# and what its output holds then.
EVENTS = {
    ("run-guard.sh", "guard-git-argv.py", "rescue-snapshot.py", "guard-sed-crlf.py"):
        (tool("Bash", REFUSED), '"permissionDecision": "deny"'),
    ("run-guard.sh", "guard-git-argv.py"): (tool("PowerShell", REFUSED), '"permissionDecision": "deny"'),
    ("run-guard.sh", "guard-edit-target.py"): (tool("Write", {}), '"permissionDecision": "deny"'),
    ("hint-bound.sh", "PreToolUse", "index-search-hint.py"):
        (tool("Grep", {"pattern": "MoneyAmount"}), "MoneyAmount"),
    ("hint-bound.sh", "UserPromptSubmit", "index-query-hint.py"):
        (event("UserPromptSubmit", prompt="where is MoneyAmount defined?"), "query the code index"),
    ("index-hook.sh", "PreToolUse", "index-mcp-root.py"): (tool("mcp__codebase-index__healthcheck", {}), ""),
    ("index-hook.sh", "PostToolUse", "refresh-index.py"): (tool("Bash", {"command": "ls"}, "PostToolUse"), ""),
    ("index-hook.sh", "SessionStart", "refresh-index.py"): (event("SessionStart"), ""),
    ("hang-notice.sh",): (tool("Bash", {"command": "ls"}, "PostToolUseFailure"), "it hung"),
    ("result-owed.sh",): (event("Stop", background_tasks=[], session_crons=[]), '"decision":"block"'),
}


def wired():
    """Each hook the harness's own settings hold, as (script, *arguments), with its entry. Not the rendered file's, which
    holds a target's own hooks beside them; one wired in no shape `hook_command` spells reads as `unread`."""
    events = json.loads(BASE.read_text(encoding="utf-8"))["hooks"]
    for entries in events.values():
        for entry in entries:
            for hook in entry["hooks"]:
                script = re.search(r"/\.claude/hooks/([\w-]+\.sh)", hook["command"])
                arguments = script and hook_arguments(hook["command"], script[1])
                yield (hook["command"], "unread") if arguments is None else (script[1], *arguments), hook


def allowed(script):
    """The shells one hook may start: Claude Code's own, and bash where a bash script meets another `sh`."""
    asked = subprocess.run(
        [SHELL, "-c", 'printf %s "${BASH_VERSION:-}"'],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True)
    return 1 if asked.stdout or script not in BASH_ONLY else 2


class TheShellsAHookStarts(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory(prefix="hook-shells-", ignore_cleanup_errors=True)
        self.addCleanup(held.cleanup)
        # Resolved, as test_run_guard.py's checkouts are: a Windows runner's TEMP is an 8.3 alias.
        root = Path(os.path.realpath(held.name))
        self.project, self.log = root / "project", root / "shells"
        shutil.copytree(HOOKS, self.project / ".claude" / "hooks", ignore=shutil.ignore_patterns("__pycache__"))
        (self.project / ".claude" / "scripts").mkdir()
        for name in ("pick-python.sh", "gh-read-bound.sh"):
            shutil.copy2(SCRIPTS / name, self.project / ".claude" / "scripts" / name)
        # A bash not started as `sh` reads BASH_ENV, however it was found; an `sh` or a `dash` reads nothing, so each
        # is a stand-in on PATH. One started by an absolute path is not seen.
        counter, stand_ins = root / "counter", root / "bin"
        counter.write_text('echo bash >> "$SHELL_LOG"\n', encoding="utf-8", newline="\n")
        stand_ins.mkdir()
        for name in ("sh", "dash"):
            if real := shutil.which(name):
                real = f"/usr/bin/{name}" if os.name == "nt" else real
                (stand_ins / name).write_text(
                    f'#!/bin/sh\necho {name} >> "$SHELL_LOG"\nexec {real} "$@"\n',
                    encoding="utf-8",
                    newline="\n")
                (stand_ins / name).chmod(0o755)
        (root / "tmp").mkdir()
        transcript = root / "transcript.jsonl"
        transcript.write_text("", encoding="utf-8")
        self.fields = {"cwd": str(self.project), "transcript_path": str(transcript)}
        self.env = {
            **os.environ,
            "PATH": str(stand_ins) + os.pathsep + os.environ["PATH"],
            "BASH_ENV": counter.as_posix(),
            "SHELL_LOG": self.log.as_posix(),
            "CLAUDE_PROJECT_DIR": str(self.project),
            "TMPDIR": (root / "tmp").as_posix(),
            "HARNESS_HANG_NOTICE": (root / "notice").as_posix(),
            "HARNESS_EXECUTOR_SESSION": SESSION,
            "HARNESS_RESULT": "/work/artifacts/dispatch/night/G1.json"}
        (root / "notice.toolu_x1").write_text("it hung", encoding="ascii")

    def fire(self, command, given):
        """The run, and how many shells it started: Claude Code's own is a bash the counter sees on Windows alone."""
        self.log.write_text("", encoding="utf-8")
        done = subprocess.run(
            [SHELL, "-c", command],
            input=json.dumps({**given, **self.fields}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.env,
            cwd=self.project,
            timeout=120)
        return done, len(self.log.read_text(encoding="utf-8").splitlines()) + (os.name != "nt")

    def test_each_hook_starts_no_shell_but_claude_codes_own(self):
        for key, hook in wired():
            with self.subTest(hook=key):
                given, expected = EVENTS[key]
                # Twice for a guard: the call that probes for an interpreter, and the one that finds its mark.
                for call in range(2 if key[0] == "run-guard.sh" else 1):
                    done, shells = self.fire(hook["command"], given)
                    self.assertEqual(0, done.returncode, done.stderr)
                    self.assertIn(expected, done.stdout)
                    self.assertNotIn("did not run", done.stdout)
                    self.assertEqual(allowed(key[0]), shells, f"call {call}")

    def test_every_hook_has_an_event_here_and_none_is_left_over(self):
        # The subject: what the count above looks at. A hook wired another way reads as `unread` and is not in EVENTS.
        self.assertEqual(sorted(EVENTS), sorted({key for key, _ in wired()}))

    def test_one_more_shell_is_counted_however_it_is_started(self):
        path = '"$CLAUDE_PROJECT_DIR/.claude/hooks/%s"'
        given = tool("Bash", {"command": "ls"})
        for command in (
            f"sh {path % 'run-guard.sh'} guard-git-argv.py",
            f"bash {path % 'index-hook.sh'} PreToolUse index-mcp-root.py",
            f"bash -c :; {hook_command('run-guard.sh', 'guard-git-argv.py')}"
        ):
            with self.subTest(command=command):
                done, shells = self.fire(command, given)
                self.assertEqual((0, 2), (done.returncode, shells), done.stderr)

    def test_a_project_whose_hooks_are_gone_erases_no_prompt(self):
        # A checkout whose hooks went and whose settings stayed: `dash` leaves a missing file with 2, sourced as run,
        # which erases a prompt. A guard refuses either way, by that 2 or by `onFailure` on the 1 bash leaves.
        shutil.rmtree(self.project / ".claude")
        missing = subprocess.run([SHELL, "-c", ". ./gone.sh"], capture_output=True, cwd=self.project).returncode
        for key, hook in wired():
            with self.subTest(hook=key):
                done, _ = self.fire(hook["command"], EVENTS[key][0])
                self.assertEqual((missing if key[0] == "run-guard.sh" else 1, ""), (done.returncode, done.stdout))

    def test_a_hook_that_fails_blocks_only_where_it_is_a_guard(self):
        # Under UserPromptSubmit a block erases the prompt, and under SessionStart or PostToolUse it guards nothing.
        for key, hook in wired():
            with self.subTest(hook=key):
                self.assertEqual("block" if key[0] == "run-guard.sh" else None, hook.get("onFailure"))

    def test_one_slow_host_name_leaves_each_hook_inside_its_limit(self):
        bound = int(re.search(r"HINT_BOUND_SECONDS:-(\d+)", (HOOKS / "hint-bound.sh").read_text(encoding="utf-8"))[1])
        for key, hook in wired():
            if "timeout" in hook:
                with self.subTest(hook=key):
                    self.assertLess(SLOW_HOST_NAME, hook["timeout"])
                    if key[0] == "hint-bound.sh":
                        self.assertLessEqual(SLOW_HOST_NAME + bound, hook["timeout"])


if __name__ == "__main__":
    unittest.main()
