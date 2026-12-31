"""`side_by_side.py`: a step's lines run at once, each to its end, and one that failed fails the step."""

import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from harness_sync import side_by_side


@unittest.skipUnless(shutil.which("bash"), "the lines run in bash")
class ALineEach(unittest.TestCase):
    def step(self, *lines: str) -> subprocess.CompletedProcess:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        script = Path(holder.name) / "step"
        script.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return subprocess.run(
            [sys.executable, side_by_side.__file__, script.name],
            cwd=holder.name,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60)

    def test_every_line_runs_and_a_failed_one_fails_the_step_wherever_it_stands(self) -> None:
        for lines, code in (
            (("echo one", "echo two"), 0),
            (("echo one; exit 3", "echo two"), 1),
            (("echo one", "echo two; exit 3"), 1)
        ):
            with self.subTest(lines=lines):
                done = self.step(*lines)
                self.assertEqual(code, done.returncode, done.stdout + done.stderr)
                self.assertLessEqual({"one", "two"}, set(done.stdout.splitlines()))

    def test_the_lines_run_at_once(self) -> None:
        # Each waits for the other's file, so one after the other the first would never end inside its bound.
        wait = "for _ in $(seq 200); do [ -e {} ] && exit 0; sleep 0.1; done; exit 1"
        done = self.step(f": > a; {wait.format('b')}", f": > b; {wait.format('a')}")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def test_no_more_lines_run_at_once_than_there_are_processors(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            script = Path(home) / "step"
            script.write_text("a\nb\nc\nd\ne\n", encoding="utf-8")
            on, most, held, full, bound = 0, [], threading.Lock(), threading.Event(), 0

            def ran(line: str) -> tuple[str, int, float, bytes]:
                nonlocal on
                with held:
                    on += 1
                    most.append(on)
                    if on == bound:
                        full.set()
                # Held until as many are on as may be, so a slow machine starts them late and loses none.
                full.wait(30)
                time.sleep(0.05)
                with held:
                    on -= 1
                return line, 0, 0.0, b""
            for processors, bound in ((3, 3), (1, 2), (64, 5)):
                most.clear()
                full.clear()
                with self.subTest(processors=processors), mock.patch.object(side_by_side, "ran", ran), \
                        mock.patch.object(side_by_side.os, "cpu_count", return_value=processors), \
                        mock.patch("builtins.print"), mock.patch.object(side_by_side.sys, "stdout"):
                    self.assertEqual(0, side_by_side.main(str(script)))
                    self.assertEqual((5, bound), (len(most), max(most)))

    def test_a_lines_output_is_whole_with_what_it_said_on_stderr(self) -> None:
        done = self.step("echo a1; sleep 0.3; echo a2 >&2", "echo b1; sleep 0.3; echo b2")
        self.assertIn("a1\na2\n", done.stdout.replace("\r", ""))
        self.assertIn("b1\nb2\n", done.stdout.replace("\r", ""))

    def test_a_step_that_names_nothing_is_no_pass(self) -> None:
        self.assertEqual(1, self.step("", "  ").returncode)


if __name__ == "__main__":
    unittest.main()
