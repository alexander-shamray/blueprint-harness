"""The payload's shard runner ends what hangs and names it, well inside the CI job's limit: a job that runs to its limit
can lose the log that would say which class hung."""

import contextlib
import importlib.util
import io
import itertools
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

RUNNER = Path(__file__).resolve().parents[2] / "payload" / ".claude" / "scripts" / "shard-harness-suite.py"

HANGS = """import faulthandler, os, threading, unittest

class Hangs(unittest.TestCase):
    def test_never_ends(self):
        if os.environ.get("CANCELS"): faulthandler.cancel_dump_traceback_later()
        threading.Event().wait()

class Passes(unittest.TestCase):
    def test_it(self):
        pass
"""

# The runner over a directory of its own, as each of its workers is too, with bounds a case can wait out.
STAND_IN = """import importlib.util, pathlib, sys
spec = importlib.util.spec_from_file_location("runner", sys.argv[1])
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
r.ROOT, r.ROOTS, r.CLASS_BOUND = pathlib.Path(sys.argv[2]), ((".", "test_*.py"),), 3.0
r.SERIAL = frozenset(filter(None, [sys.argv[3]]))
r.POLL = 0.1
def spawn(args, log, _temp):
    return r.subprocess.Popen([sys.executable, *sys.argv[:4], *args], cwd=r.ROOT,
                              stdin=r.subprocess.DEVNULL, stdout=log, stderr=r.subprocess.STDOUT)
r.spawn = spawn
args = sys.argv[4:]
if args:
    sys.exit(r.main(["runner", *args]))
sys.exit(r.discover_and_run())
"""


def loaded(environ=None):
    spec = importlib.util.spec_from_file_location("shard_harness_suite", RUNNER)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict("os.environ", environ or {}):
        spec.loader.exec_module(module)
    return module


SHARD = loaded()


class AHungClassIsEndedAndNamed(unittest.TestCase):

    def run_over(self, serial="", **environ):
        """A whole run over one class that hangs and one that passes."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "test_fixture.py").write_text(HANGS, encoding="utf-8")
            stand_in = Path(tmp) / "stand_in.py"
            stand_in.write_text(STAND_IN, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(stand_in), str(RUNNER), tmp, serial],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
                env={**os.environ, **environ})

    def test_a_queued_class_that_never_ends_fails_the_run_by_name_and_the_rest_still_runs(self):
        done = self.run_over()
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertRegex(done.stderr, r"1 of 2 units never finished.*test_fixture\.Hangs")
        self.assertIn("test_fixture.Passes", done.stdout)
        # The worker's log says which line it stood on.
        self.assertIn("Timeout (0:00:03)!", done.stdout)
        self.assertRegex(done.stdout, r'test_fixture\.py", line 6 in test_never_ends')

    def test_a_class_that_cancels_the_process_timer_is_ended_all_the_same(self):
        done = self.run_over(CANCELS="1")
        self.assertRegex(done.stderr, r"1 of 2 units never finished.*test_fixture\.Hangs")
        self.assertNotIn("Timeout (", done.stdout)
        self.assertRegex(done.stdout, r'test_fixture\.py", line 6 in test_never_ends')
        self.assertNotIn("ending every worker", done.stdout)

    def test_a_serial_class_that_never_ends_fails_the_run_too(self):
        done = self.run_over("test_fixture.Hangs")
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertIn("serial: 1 tests failed", done.stdout)
        self.assertRegex(done.stdout, r'test_fixture\.py", line 6 in test_never_ends')


class AWorkerThatCannotEndItselfIsEnded(unittest.TestCase):

    def test_the_parent_ends_it_and_names_its_unit(self):
        # It sleeps, as one a signal stopped does, and arms no timer of its own.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            names = SHARD.queue_units(work, [["a.Done.x"], ["b.Hangs.x"]])
            (work / "taken" / names[1]).write_bytes(b"")
            worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(100)"])
            self.addCleanup(worker.wait)
            self.addCleanup(worker.kill)
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                codes = SHARD.drain(work, names, [worker], time.monotonic(), poll=0.05, stall=0.3)
        self.assertEqual([], codes)
        self.assertIsNotNone(worker.poll())
        self.assertIn("unit 0001.ids (b.Hangs)", said.getvalue())

    def test_a_sleep_of_the_machine_ends_no_worker(self):
        # Three looks, then done; the clock leaps a day between the first two.
        worker = mock.Mock(**{"poll.side_effect": [None, None, None, 0], "wait.return_value": 0})
        clock = itertools.chain([0.0, 0.0, 0.0], itertools.repeat(86400.0))
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(SHARD.time, "sleep"), mock.patch.object(SHARD.time, "monotonic", lambda: next(clock)):
            names = SHARD.queue_units(Path(tmp), [["a.A.x"]])
            self.assertEqual([0], SHARD.drain(Path(tmp), names, [worker], 0.0))
        worker.kill.assert_not_called()

    def test_a_run_whose_workers_were_ended_fails_without_its_serial_tail(self):
        spawned = []
        with mock.patch.object(SHARD, "spawn", lambda args, _log, _temp: spawned.append(args) or mock.Mock()), \
                mock.patch.object(SHARD, "drain", return_value=[]), mock.patch.object(SHARD, "report"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(1, SHARD.run_all([["a.A.x"]], ["b.Serial.x"], 1))
        self.assertEqual(["--queue"], [args[0] for args in spawned])
        self.assertIn("0 of 2 runs reported at all", err.getvalue())


class TheBoundLeavesTheJobTimeToReport(unittest.TestCase):

    def test_a_ci_host_ends_a_hang_well_inside_the_jobs_limit(self):
        ci = loaded({"GITHUB_ACTIONS": "true"})
        # A hang in the queue and then one in the tail, the longest a run can stand, inside `payload-suites`' 45 minutes.
        self.assertLessEqual(ci.CLASS_BOUND + ci.STALL, 35 * 60)
        for system in ("darwin", "linux", "win32"):
            with self.subTest(system=system):
                self.assertLess(3 * max(ci.recorded(system).values()), ci.CLASS_BOUND)

    def test_a_developers_machine_gives_a_slow_class_longer(self):
        self.assertGreater(loaded({"GITHUB_ACTIONS": ""}).CLASS_BOUND, 1901)


if __name__ == "__main__":
    unittest.main()
