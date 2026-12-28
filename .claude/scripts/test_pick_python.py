"""pick-python.sh: the one rule every shell launcher takes to choose Python, and the cases that keep it one.

The rule runs against stand-in interpreters, run-guard.sh's and cbx.ps1's copies are pinned to it, and a launcher
that names an interpreter itself is refused, bar a target's `local` ones. Why: docs/harness-boundaries.md (*The guard
launcher*)."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, bash_path, code_lines, interpreter_stand_ins, setUpModule  # noqa: F401

HELPER = SCRIPTS / "pick-python.sh"
CLAUDE = SCRIPTS.parent
ROOT = CLAUDE.parent
RUN_GUARD = CLAUDE / "hooks" / "run-guard.sh"
CBX_PS1 = CLAUDE / "skills" / "codebase-index" / "scripts" / "cbx.ps1"
ORDER = ["py -3.14", "py -3", "python3", "python"]
FLOOR = "sys.exit(sys.version_info < (3, 12))"


def pick(directory, *module):
    """What `pick_python` answers with the stand-ins in `directory` first on PATH: (status, `$python`)."""
    script = '. "$HELPER"; pick_python "$@"; status=$?; printf "%s|%s" "$status" "$python"'
    done = subprocess.run(
        [BASH, "-c", 'PATH="$SHIM:$PATH"; ' + script, "pick", *module],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={**os.environ, "HELPER": HELPER.as_posix(), "SHIM": bash_path(directory)})
    status, python = done.stdout.split("|", 1)
    return int(status), python


class TheRule(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory(prefix="pick-python-")
        self.addCleanup(held.cleanup)
        self.dir = Path(held.name)

    def test_a_launcher_with_no_312_reaches_its_newer_python_through_py_3(self):
        interpreter_stand_ins(self.dir, py={"-3": (3, 13, 0)})
        self.assertEqual((0, "py -3"), pick(self.dir))

    def test_py_3_12_comes_first_where_the_launcher_holds_it(self):
        interpreter_stand_ins(self.dir, py={"-3.14": (3, 12, 1), "-3": (3, 13, 0)}, python3=(3, 13, 0))
        self.assertEqual((0, "py -3.14"), pick(self.dir))

    def test_a_python3_newer_than_312_is_taken(self):
        interpreter_stand_ins(self.dir, python3=(3, 13, 0), python=(3, 12, 0))
        self.assertEqual((0, "python3"), pick(self.dir))

    def test_an_interpreter_below_the_floor_is_passed_over(self):
        interpreter_stand_ins(self.dir, py={"-3": (3, 11, 9)}, python3=(3, 11, 9), python=(3, 12, 0))
        self.assertEqual((0, "python"), pick(self.dir))

    def test_none_on_the_floor_is_a_refusal_with_nothing_chosen(self):
        interpreter_stand_ins(self.dir, py={"-3": (3, 11, 9)}, python3=(3, 10, 0), python=(3, 11, 0))
        self.assertEqual((1, ""), pick(self.dir))

    def test_a_named_module_must_import_as_well(self):
        interpreter_stand_ins(self.dir, python3=(3, 13, 0))
        self.assertEqual((1, ""), pick(self.dir, "codebase_index"))
        interpreter_stand_ins(self.dir, python3=(3, 13, 0), modules=("codebase_index",))
        self.assertEqual((0, "python3"), pick(self.dir, "codebase_index"))

    def test_a_module_does_not_lower_the_floor(self):
        interpreter_stand_ins(self.dir, python3=(3, 11, 0), modules=("codebase_index",))
        self.assertEqual((1, ""), pick(self.dir, "codebase_index"))

    def test_no_probe_reaches_the_log_and_so_none_counts_as_a_run(self):
        log = interpreter_stand_ins(self.dir, py={"-3": (3, 13, 0)}, python3=(3, 13, 0))
        pick(self.dir)
        self.assertFalse(log.exists(), log.read_text(encoding="utf-8") if log.exists() else "")


def run(directory, hook, root=None):
    """What `run_hook` answers for `hook` under the candidates in `directory`, first on PATH, and `root` as the
    project: (status, `$python`, stdout, stderr)."""
    script = '. "$HELPER"; run_hook "$1"; status=$?; printf "|%s|%s" "$status" "$python"'
    done = subprocess.run(
        [BASH, "-c", 'PATH="$SHIM:$PATH"; ' + script, "run", hook],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        stdin=subprocess.DEVNULL,
        env={
            **os.environ,
            "HELPER": HELPER.as_posix(),
            "SHIM": bash_path(directory),
            "CLAUDE_PROJECT_DIR": str(root or directory)})
    out, status, python = done.stdout.rsplit("|", 2)
    return int(status), python, out, done.stderr


class TheRun(unittest.TestCase):
    """`run_hook` proves the floor in the run it starts, so no probe starts first, and passes over what proves nothing."""

    def setUp(self):
        held = tempfile.TemporaryDirectory(prefix="pick-python-")
        self.addCleanup(held.cleanup)
        self.dir = Path(held.name)

    def test_the_first_candidate_on_the_floor_runs_the_hook_once_with_no_probe(self):
        log = interpreter_stand_ins(self.dir, py={"-3": (3, 11, 9)}, python3=(3, 13, 0), python=(3, 12, 0))
        self.assertEqual((0, "python3", "RAN python3\n"), run(self.dir, "x.py")[:3])
        # The run's program spans lines, so a call is a line opening on a candidate's name.
        calls = [line for line in log.read_text(encoding="utf-8").splitlines() if line.startswith(("py", "python"))]
        self.assertEqual(1, len(calls), calls)
        self.assertTrue(calls[0].startswith("python3 -P -c "), calls)
        self.assertTrue(log.read_text(encoding="utf-8").endswith(" x.py\n"), "the hook's name, after the program")

    def test_none_on_the_floor_is_127_with_nothing_chosen(self):
        log = interpreter_stand_ins(self.dir, py={"-3": (3, 11, 9)}, python3=(3, 10, 0), python=(3, 11, 0))
        self.assertEqual((127, ""), run(self.dir, "x.py")[:2])
        self.assertFalse(log.exists())

    def real_python3(self, hook_source):
        """This host's own interpreter as the only `python3`, beside a `py` and a `python` that fail, and a hook."""
        for name, body in (
            ("py", "exit 103\n"),
            ("python", "exit 103\n"),
            ("python3", f"exec '{Path(sys.executable).as_posix()}' \"$@\"\n")
        ):
            (self.dir / name).write_text("#!/bin/sh\n" + body, encoding="utf-8")
            (self.dir / name).chmod(0o755)
        hooks = self.dir / "project" / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        (hooks / "x.py").write_text(hook_source, encoding="utf-8")
        return self.dir / "project"

    def test_the_hook_s_status_is_proved_by_the_run_on_a_real_interpreter(self):
        # The program itself, not a stand-in's reading of it: each way a hook can leave, and what the run says of it.
        for source, status, out, err in (
                ("import sys\nprint('said')\nprint(sys.argv[1:])\n", 0, "said\n[]\n", ""),
                ("import sys\nprint('half')\nsys.exit(0)\n", 0, "half\n", ""),
                ("import sys\nprint('half')\nsys.exit(3)\n", 92, "half\n\n3", ""),
                ("import sys\nsys.exit('gone')\n", 92, "\n1", "gone"),
                ("raise ValueError('broke')\n", 92, "\n1", "ValueError: broke")):
            with self.subTest(source=source):
                shutil.rmtree(self.dir, ignore_errors=True)
                self.dir.mkdir()
                root = self.real_python3(source)
                done = run(self.dir, "x.py", root)
                self.assertEqual((status, "python3", out), done[:3], done[3])
                self.assertIn(err, done[3])


class TheCopies(unittest.TestCase):
    """run-guard.sh unrolls the rule for its marks and cbx.ps1 restates it for PowerShell; both are held to it."""

    def test_the_helper_holds_the_order_and_the_floor(self):
        text = HELPER.read_text(encoding="utf-8")
        loops = re.findall(r"for python in (.+); do", text)
        self.assertEqual(2, len(loops), "the probe's and the run's")
        for listed in loops:
            self.assertEqual(ORDER, [quoted or bare for quoted, bare in re.findall(r"'([^']+)'|(\S+)", listed)])
        self.assertEqual(2, text.count(FLOOR), "both probes, bare and with a module, hold the floor")
        self.assertIn("if sys.version_info < (3, 12):\n    sys.exit(1)", text, "and the run holds it")

    def test_run_guard_probes_in_the_same_order_against_the_same_floor(self):
        text = RUN_GUARD.read_text(encoding="utf-8")
        self.assertIn(f"probe='import sys; {FLOOR}'", text)
        # Each with `-S -P`, which no other launcher's copy takes: a guard's start reads no site directory, and
        # nothing beside the guards.
        probed = re.findall(r'^if command -v \S+ >/dev/null 2>&1 && (.+?) -S -P -c "\$probe"', text, re.M)
        self.assertEqual(ORDER, probed)

    def test_cbx_ps1_lists_the_same_order_against_the_same_floor(self):
        text = CBX_PS1.read_text(encoding="utf-8")
        listed = re.search(r'foreach \(\$candidate in @\(([^)]*)\)\)', text).group(1)
        self.assertEqual(ORDER, re.findall(r'"([^"]+)"', listed))
        self.assertEqual(2, text.count(FLOOR), "both probes, bare and with a module, hold the floor")


# An interpreter named as a command, not a `$python` the rule chose: `py -3.14`, `py -3`, `python3` or `python`,
# not inside a longer word or a name being assigned.
NAMED = re.compile(r"(?<![${\w./-])(?:py\s+-3(?:\.\d+)?|python3?)(?![\w.=-])")
# A message's quoted text, which tells a reader what to run and never runs it; cut out before the line is read, so
# what the rest of the line runs, a pipe out of a `printf` included, is still read.
MESSAGE = re.compile(r"""\b(?:echo|printf)(?:\s+(?:"[^"]*"|'[^']*'))+|WriteLine\("[^"]*"\)""")


# `local` is matched as the drift gate matches it, which every target is shipped: `**` crosses `/`, `*` does not, and
# case folds.
_spec = importlib.util.spec_from_file_location("drift_gate", ROOT / ".github" / "harness-drift" / "drift_gate.py")
_drift_gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_drift_gate)


def local_globs(root):
    config = root / ".harness" / "config.json"
    return tuple(json.loads(config.read_text(encoding="utf-8")).get("local", [])) if config.is_file() else ()


def launchers(root=ROOT):
    """Every shell file under .claude/ that is not a suite: the surface a new copy of the choice would appear on.

    A path the root's config lists as `local` is the target's own, to adopt the rule once a sync has brought it and
    held by the target's suite: this suite arrives in the same sync as `pick-python.sh`, before the target can
    source it."""
    claude, globs = root / ".claude", local_globs(root)
    for path in sorted(claude.rglob("*")):
        if path.is_file() and (path.suffix in (".sh", ".ps1") or path.name == "cbx"):
            parts = path.relative_to(claude).parts
            if "cache" not in parts and "worktrees" not in parts and not _drift_gate.is_local(
                globs,
                path.relative_to(root).as_posix()
            ):
                yield path


class NoOtherCopy(unittest.TestCase):
    def test_the_scan_reaches_every_launcher_issue_723_named(self):
        # The subject is the surface, not what the scan found: a scan that stopped reading a directory passes empty.
        names = {path.name for path in launchers()}
        for name in (
            "run-guard.sh",
            "hint-bound.sh",
            "index-hook.sh",
            "gate.sh",
            "cbx",
            "cbx.ps1",
            "git-worktree-remove.sh",
            "git-worktree-fork.sh",
            "gh-issue-create.sh"
        ):
            self.assertIn(name, names)

    def test_a_local_launcher_is_the_target_s_and_is_not_scanned(self):
        with tempfile.TemporaryDirectory(prefix="pick-python-") as held:
            root = Path(held)
            for rel in (
                ".claude/scripts/harness-checks.sh",
                ".claude/scripts/Nested/npm-checks.sh",
                ".claude/scripts/kept.sh"
            ):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("python3 -c 'pass'", encoding="utf-8")
            every = {path.relative_to(root).as_posix() for path in launchers(root)}
            self.assertEqual(
                {
                    ".claude/scripts/Nested/npm-checks.sh",
                    ".claude/scripts/harness-checks.sh",
                    ".claude/scripts/kept.sh"},
                every)
            (root / ".harness").mkdir()
            (root / ".harness" / "config.json").write_text(
                json.dumps({"local": [".claude/scripts/harness-checks.sh", ".claude/scripts/nested/**"]}),
                encoding="utf-8")
            # Matched as the drift gate matches: `**` crosses into the folder and case folds onto `Nested`.
            self.assertEqual([root / ".claude/scripts/kept.sh"], list(launchers(root)))

    def test_no_launcher_but_the_rule_s_copies_names_an_interpreter(self):
        found = []
        for path in launchers():
            if path in (HELPER, RUN_GUARD, CBX_PS1):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                if NAMED.search(MESSAGE.sub("", line)):
                    found.append(f"{path.relative_to(CLAUDE).as_posix()}:{number}: {line.strip()}")
        self.assertEqual([], found)

    def test_the_scan_sees_each_way_a_copy_is_spelled(self):
        for spelled in (
            'python=(py -3.14)',
            'command -v py >/dev/null 2>&1 && python="py -3.14"',
            "exec python3 -P -m codebase_index",
            "  $gate_python -I x || python -c 'pass'",
            "if py -3 -c x; then",
            """printf '%s' "$body" | python3 -c 'import sys'"""
        ):
            with self.subTest(spelled):
                self.assertRegex(MESSAGE.sub("", spelled), NAMED)
        for spared in (
            "$python -I -c x",
            "python=",
            "pick_python codebase_index",
            "PYTHONSAFEPATH=1",
            "dispatch_board.py tasks place",
            "${python%% *}",
            """echo "filed, but run py -3.14 x.py to place it" >&2""",
            """[Console]::Error.WriteLine("cbx: no Python 3.12 or newer can import it")"""
        ):
            with self.subTest(spared):
                self.assertNotRegex(MESSAGE.sub("", spared), NAMED)

    def test_every_launcher_running_a_chosen_python_sources_the_rule(self):
        for path in launchers():
            if path in (HELPER, CBX_PS1):
                continue
            text = path.read_text(encoding="utf-8")
            if re.search(r"(?<![\w{])\$python\b", "\n".join(code_lines(text))):
                with self.subTest(path.name):
                    # gate.sh sources it for cbx, which runs the second `$python` it chooses.
                    sourcing = path.with_name("gate.sh") if path.name == "cbx" else path
                    self.assertIn("pick-python.sh", "\n".join(code_lines(sourcing.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    unittest.main()
