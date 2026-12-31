"""The splitter's subject is what it is looking at, not what it found.

The units are compared back against discovery, never against a list written here, and each table's names against
discovery too. Each way of reporting a pass over tests that never ran has a case, and so does the run lock.
"""

import contextlib
import importlib.util
import io
import itertools
import json
import random
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent.parent
RUNNER = SCRIPTS / "shard-harness-suite.py"


def loaded():
    """The runner, whose filename is not an importable module name."""
    spec = importlib.util.spec_from_file_location("shard_harness_suite", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SHARD = loaded()
_found = []


def setUpModule():
    # A machine may name a WSL distribution, and a case here that runs what it stands in for would start it.
    unittest.enterModuleContext(mock.patch.dict(os.environ, {SHARD.suite_side.ENV: os.devnull}))


def found():
    """Discovery, once per process: it imports every module in every root."""
    if not _found:
        _found.extend(SHARD.discovered())
    return _found


def run_nested(*cases):
    """Whether `run_classes` passes `cases` in this process.

    Their classes are named out of this module: a suite that ends on a class of it runs its module cleanups, and
    `setUpModule`'s setting would be gone for every later case.
    """
    for case in cases:
        type(case).__module__ = "m"
    tests = {f"m.{type(case).__name__}.{case._testMethodName}": case for case in cases}
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
        return SHARD.run_classes(tests, list(tests), Path(tmp) / "times")


def queued(tmp, units):
    """A queue directory holding <units>, laid out as `run_all` lays one."""
    work = Path(tmp)
    return work, SHARD.queue_units(work, units)


class ThePlacementIsDerivedFromDiscovery(unittest.TestCase):

    def test_every_discovered_test_is_placed_exactly_once(self):
        # The whole claim. Placed twice is a test run twice, which is slow;
        # placed never is a test that stopped being a gate, which is worse.
        self.assertTrue(found(), "discovery returned nothing to place")
        units, tail = SHARD.plan(found())
        placed = [i for unit in units for i in unit] + tail
        self.assertEqual(len(placed), len(set(placed)), "placed twice")
        self.assertEqual(sorted(found()), sorted(placed))

    def test_a_class_no_table_mentions_is_placed_all_the_same(self):
        # What happens when somebody adds a file: the splitter must not need
        # telling, or the tables become the thing that decides coverage.
        stranger = "test_nobody_has_written_yet.AClass.test_it"
        units, tail = SHARD.plan([*found(), stranger])
        self.assertIn([stranger], units)

    def test_the_units_come_longest_first(self):
        # The one guess a queue still pays for in full is a long class dealt
        # last, so the order is the cost: a measured weight, else the test
        # count at UNMEASURED a test, and the name to break a tie.
        ids = ["m.Three.a", "m.Three.b", "m.Three.c", "m.One.a", "m.Weighed.a", "m.Tied.a"]
        with mock.patch.object(SHARD, "WEIGHT", {"m.Weighed": 10.0}), \
                mock.patch.object(SHARD, "TOGETHER", {}), \
                mock.patch.object(SHARD, "SERIAL", frozenset()), \
                mock.patch.object(SHARD, "UNMEASURED", 1.0):
            units, tail = SHARD.plan(ids)
        self.assertEqual([["m.Weighed.a"], ["m.Three.a", "m.Three.b", "m.Three.c"], ["m.One.a"], ["m.Tied.a"]], units)
        self.assertEqual([], tail)

    def test_every_root_contributes(self):
        # A root that stops being discovered — a renamed directory, a pattern
        # that stops matching — is otherwise an empty set nobody misses.
        for start, pattern in SHARD.ROOTS:
            with self.subTest(root=start):
                where = str(ROOT / start)
                suite = unittest.TestLoader().discover(where, pattern=pattern, top_level_dir=where)
                ids = {test.id() for test in SHARD.walk(suite)}
                self.assertTrue(ids, f"{start} discovered nothing")
                self.assertEqual(set(), ids - set(found()))

    def test_the_only_root_is_the_scripts_directory(self):
        # Every target renders this file, and `.claude/scripts` is the one
        # tree they all hold. A gate suite or a stack root is the target's to
        # run, and a root some target lacks refuses that target's whole run.
        self.assertEqual(((".claude/scripts", "test_*.py"),), SHARD.ROOTS)

    def test_every_name_the_tables_pin_still_exists(self):
        # A renamed class loses its pinning, and a pinning that has stopped
        # applying reads exactly like one that is working.
        classes = {SHARD.owner(i) for i in found()}
        tables = (("SERIAL", SHARD.SERIAL), ("TOGETHER", SHARD.TOGETHER))
        for name, table in tables:
            for pinned in table:
                with self.subTest(table=name, pinned=pinned):
                    self.assertIn(pinned, classes)

    def test_the_classes_that_share_state_share_a_unit(self):
        # One unit runs on one worker, start to finish, so a group in one unit
        # never has two of its classes running at once.
        self.assertTrue(SHARD.TOGETHER, "nothing is pinned together any more")
        units, _ = SHARD.plan(found())
        for group in sorted(set(SHARD.TOGETHER.values())):
            names = {n for n, g in SHARD.TOGETHER.items() if g == group}
            landed = {n for n, unit in enumerate(units)
                      for i in unit if SHARD.owner(i) in names}
            with self.subTest(group=group):
                self.assertEqual(1, len(landed), landed)

    def test_the_serial_classes_reach_no_unit(self):
        units, tail = SHARD.plan(found())
        parallel = {SHARD.owner(i) for unit in units for i in unit}
        self.assertEqual(set(), parallel & set(SHARD.SERIAL))
        self.assertEqual(set(), set(SHARD.SERIAL) - {SHARD.owner(i) for i in tail})

    def test_the_worker_count_follows_the_host_up_to_the_cap(self):
        # Asserting only that the answer sits between one and the cap is an
        # assertion the expression's own shape already guarantees: a
        # `workers()` that ignored the host and always returned 1 would pass
        # it, turning the whole design back into one serial worker while
        # everything stayed green.
        for cores, expected in (
            (1, 1),
            (2, 2),
            (4, 4),
            (SHARD.CAP, SHARD.CAP),
            (SHARD.CAP + 1, SHARD.CAP),
            (64, SHARD.CAP),
            (None, 1),
            (0, 1)
        ):
            with self.subTest(cores=cores):
                with mock.patch.object(SHARD.os, "cpu_count", return_value=cores), mock.patch.dict(os.environ):
                    os.environ.pop("HARNESS_PROCESSORS", None)
                    self.assertEqual(expected, SHARD.workers())

    def test_an_executors_share_bounds_the_workers_and_never_raises_them(self):
        for share, cores, expected in (
            ("4", 24, 4),
            ("2", 24, 2),
            ("24", 24, SHARD.CAP),
            ("4", 2, 2),
            ("0", 24, 1),
            ("", 24, SHARD.CAP),
            ("half", 24, SHARD.CAP)
        ):
            with self.subTest(share=share, cores=cores), mock.patch.object(SHARD.os, "cpu_count", return_value=cores), \
                    mock.patch.dict(os.environ, {"HARNESS_PROCESSORS": share}):
                self.assertEqual(expected, SHARD.workers())


class TheRunnerRefusesRatherThanReportingAPass(unittest.TestCase):

    def test_a_root_that_discovers_nothing_refuses_the_run(self):
        # A renamed directory or a pattern that stopped matching looks exactly
        # like an empty suite, and `test_every_root_contributes` cannot catch
        # it — that case is among the tests that stopped being discovered. So
        # the runner has to refuse rather than report zero tests and exit 0.
        with mock.patch.object(SHARD, "ROOTS", (("docs", "test_*.py"),)):
            with self.assertRaises(SHARD.NothingDiscovered):
                SHARD.discovered()

    def test_a_run_that_loses_a_unit_is_caught_before_it_starts(self):
        # `plan()` covering everything and the runs covering everything are
        # two claims, and the gate above can only see the first. This is the
        # slip it cannot see: a unit that never becomes a phase.
        units, tail = SHARD.plan(found())
        phases = [("unit", u) for u in units[:-1]]
        if tail:
            phases.append(("serial", tail))
        missing, extra = SHARD.unplaced(found(), phases)
        self.assertTrue(missing, "a dropped unit went unnoticed")
        self.assertEqual([], extra)

    def test_a_run_that_covers_discovery_is_not_flagged(self):
        # The control: the check must be quiet on the plan the runner makes,
        # or it would refuse every run and teach everyone to ignore it.
        units, tail = SHARD.plan(found())
        phases = [("unit", u) for u in units]
        if tail:
            phases.append(("serial", tail))
        self.assertEqual(([], []), SHARD.unplaced(found(), phases))

    def test_a_test_placed_twice_is_caught(self):
        units, tail = SHARD.plan(found())
        phases = [("unit", u) for u in units]
        phases.append(("unit", list(units[0])))
        if tail:
            phases.append(("serial", tail))
        missing, extra = SHARD.unplaced(found(), phases)
        self.assertEqual([], missing)
        self.assertTrue(extra, "a unit run twice went unnoticed")

    def test_a_unit_that_never_reached_done_is_named(self):
        # What came back, not what went out: a unit still queued, one a dead
        # worker left claimed, and one that finished. Only the last ran.
        with tempfile.TemporaryDirectory() as tmp:
            work, names = queued(tmp, [["a.A.x"], ["b.B.x"], ["c.C.x"]])
            (work / "taken" / names[1]).write_bytes(b"")
            (work / "taken" / names[2]).write_bytes(b"")
            (work / "done" / names[2]).write_bytes(b"")
            self.assertEqual(names[:2], SHARD.unfinished(work, names))

    def test_the_queue_is_dealt_once_each_in_order(self):
        # Two workers' views of one queue: the second takes only what the
        # first has not, and neither takes anything twice.
        with tempfile.TemporaryDirectory() as tmp:
            work, names = queued(tmp, [["a.A.x"], ["b.B.x"], ["c.C.x"]])
            first, second = SHARD.claims(work), SHARD.claims(work)
            self.assertEqual(names[0], next(first))
            self.assertEqual(names[1], next(second))
            self.assertEqual([names[2]], list(first))
            self.assertEqual([], list(second))

    def test_racing_workers_finish_every_unit(self):
        # The condition the windows-latest runner failed under: several
        # workers claiming from one queue at once, many small units, every
        # claim a race. Every unit has to come back, and every worker green.
        ids = [i for i in found() if i.startswith("test_dispatch_board.")]
        self.assertGreater(len(ids), 40, "the suite this case borrows shrank")
        # Logs to files, as `run_all` does: a worker writes its whole run to
        # stderr, which would fill a pipe nobody reads until `wait` returns.
        with tempfile.TemporaryDirectory() as tmp:
            work, names = queued(tmp, [[i] for i in ids])
            logs = [work / f"worker-{n}.log" for n in range(4)]
            with contextlib.ExitStack() as open_logs:
                workers = [subprocess.Popen(
                    [sys.executable, str(RUNNER), "--queue", str(work)],
                    cwd=str(ROOT),
                    stdout=open_logs.enter_context(log.open("wb")),
                    stderr=subprocess.STDOUT) for log in logs]
                codes = [worker.wait(timeout=600) for worker in workers]
            text = [log.read_text(encoding="utf-8", errors="replace")
                    for log in logs]
            self.assertEqual([0, 0, 0, 0], codes, [t[-2000:] for t in text])
            self.assertEqual([], SHARD.unfinished(work, names))
            # Finished is not enough: a unit two workers both claimed would
            # finish too. Each test has to have run exactly once.
            ran = "".join(text)
            twice = [i for i in ids if ran.count(f"({i})") != 1]
            self.assertEqual([], twice, "run other than exactly once")

    def test_a_unit_holding_an_id_discovery_does_not_hold_stays_unfinished(self):
        # The queue's half of the runtime coverage rule: the worker refuses
        # the unit, and the unit stays where the parent's check names it.
        with tempfile.TemporaryDirectory() as tmp:
            work, names = queued(tmp, [["test_nothing_at_all.AClass.test_it"]])
            out = subprocess.run(
                [sys.executable, str(RUNNER), "--queue", str(work)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=600)
            self.assertEqual(2, out.returncode, out.stdout + out.stderr)
            self.assertIn("discovery does not hold", out.stderr)
            self.assertEqual(names, SHARD.unfinished(work, names))

    def test_a_unit_that_runs_reaches_done_with_its_time(self):
        # The control for the case above, on a real class: the unit moves to
        # `done/` and carries the seconds its class took, which is what the
        # parent prints the slowest classes from.
        ids = [i for i in found() if SHARD.owner(i) == "test_dispatch_board.ParseTests"]
        self.assertTrue(ids, "the class this case borrows is gone")
        with tempfile.TemporaryDirectory() as tmp:
            work, names = queued(tmp, [ids])
            out = subprocess.run(
                [sys.executable, str(RUNNER), "--queue", str(work)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=600)
            self.assertEqual(0, out.returncode, out.stdout + out.stderr)
            self.assertEqual([], SHARD.unfinished(work, names))
            self.assertEqual(["test_dispatch_board.ParseTests"], [cls for _, cls in SHARD.slowest(work)])

    def test_the_serial_tail_leaves_each_class_its_time(self):
        ids = [i for i in found() if SHARD.owner(i) in (
            "test_dispatch_board.ParseTests",
            "test_issue_decisions.Shapes")]
        with tempfile.TemporaryDirectory() as tmp:
            listing = Path(tmp) / "serial.ids"
            listing.write_text("\n".join(ids), encoding="utf-8")
            out = subprocess.run(
                [sys.executable, str(RUNNER), "--ids", str(listing)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=600)
            self.assertEqual(0, out.returncode, out.stdout + out.stderr)
            self.assertEqual(ids, [i for i in ids if f"({i})" in out.stderr])
            rows = (Path(tmp) / "serial.ids.times").read_text(encoding="utf-8").splitlines()
        self.assertEqual({SHARD.owner(i) for i in ids}, {row.split("\t")[1] for row in rows})

    def test_a_failing_class_fails_the_run_and_the_next_still_runs(self):
        class Fails(unittest.TestCase):
            def test_it(self):
                self.fail("on purpose")

        class Passes(unittest.TestCase):
            ran = False

            def test_it(self):
                Passes.ran = True

        self.assertFalse(run_nested(Fails("test_it"), Passes("test_it")))
        self.assertTrue(Passes.ran)

    def test_a_nested_run_leaves_the_distribution_off(self):
        class Passes(unittest.TestCase):
            def test_it(self):
                pass

        self.assertTrue(run_nested(Passes("test_it")))
        self.assertEqual(os.devnull, os.environ.get(SHARD.suite_side.ENV))

    def test_an_id_discovery_does_not_hold_stops_the_worker(self):
        # The runtime half of the coverage rule. A worker told to run a name
        # nothing discovers has nothing to run, and reporting that as a pass
        # is the one outcome this file exists to prevent.
        with tempfile.TemporaryDirectory() as tmp:
            listing = Path(tmp) / "ids"
            listing.write_text("test_nothing_at_all.AClass.test_it\n", encoding="utf-8")
            out = subprocess.run(
                [sys.executable, str(RUNNER), "--ids", str(listing)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=600)
        self.assertEqual(2, out.returncode, out.stdout + out.stderr)
        self.assertIn("discovery does not hold", out.stderr)

    def test_a_worker_given_no_ids_at_all_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            listing = Path(tmp) / "ids"
            listing.write_text("", encoding="utf-8")
            out = subprocess.run(
                [sys.executable, str(RUNNER), "--ids", str(listing)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=600)
        self.assertEqual(2, out.returncode, out.stdout + out.stderr)
        self.assertIn("no ids to run", out.stderr)

    def test_it_takes_no_arguments_of_its_own_but_the_selective_switch_and_a_slice(self):
        # The shard count is the host's, capped; a caller who could set it
        # would be a second opinion about what the suite is. A slice says
        # which part of the whole this host runs, and nothing else.
        for args in (
            ["--shards", "3"],
            ["--selective", "x"],
            ["--selective=yes"],
            ["--slice"],
            ["--slice", "0/3"],
            ["--slice", "4/3"],
            ["--slice", "1/0"],
            ["--slice", "x/3"],
            ["--slice=1/3"],
            ["--slice", "1/3", "--selective"],
            ["--selective", "--slice", "1/3"]
        ):
            with self.subTest(args=args):
                out = subprocess.run(
                    [sys.executable, str(RUNNER), *args],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=120)
                self.assertEqual(2, out.returncode, out.stdout)
                self.assertIn("usage: shard-harness-suite.py [--selective]", out.stderr)


class ATargetPinsItsOwnClasses(unittest.TestCase):
    """A class only one target has is pinned from that target's `local` module, never from the managed tables."""

    def declared(self, body):
        """A `local_commands` module holding `body`, on a path of its own, and the runner's read of it."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        name = "local_pins_fixture_" + uuid.uuid4().hex
        (Path(tmp) / f"{name}.py").write_text(body, encoding="utf-8")
        sys.path.insert(0, tmp)
        self.addCleanup(sys.path.remove, tmp)
        self.addCleanup(sys.modules.pop, name, None)
        return SHARD.local_pins(name)

    def test_a_target_with_no_module_pins_nothing(self):
        self.assertEqual((frozenset(), {}), SHARD.local_pins("no_such_local_module_here"))

    def test_its_pins_reach_the_plan(self):
        serial, together = self.declared(
            'SERIAL_CLASSES = ["t_a.Timed"]\nTOGETHER_CLASSES = {"t_b.One": "g", "t_b.Two": "g"}\n')
        ids = ["t_a.Timed.x", "t_b.One.x", "t_b.Two.x", "t_c.Free.x"]
        with mock.patch.object(SHARD, "SERIAL", frozenset(serial)), mock.patch.object(SHARD, "TOGETHER", together):
            units, tail = SHARD.plan(ids)
        self.assertEqual(["t_a.Timed.x"], tail)
        self.assertIn(["t_b.One.x", "t_b.Two.x"], units)
        self.assertIn(["t_c.Free.x"], units)

    def test_a_module_naming_only_one_table_pins_the_other_empty(self):
        self.assertEqual((frozenset({"t_a.Timed"}), {}), self.declared('SERIAL_CLASSES = {"t_a.Timed"}\n'))

    def test_the_payloads_tables_keep_their_names_beside_the_targets(self):
        serial, together = SHARD.pinned(frozenset({"a.A"}), {"b.B": "g"}, (frozenset({"c.C"}), {"d.D": "g"}))
        self.assertEqual(frozenset({"a.A", "c.C"}), serial)
        self.assertEqual({"b.B": "g", "d.D": "g"}, together)

    def test_a_class_the_payload_already_pins_is_refused(self):
        with self.assertRaises(ValueError):
            SHARD.pinned(frozenset({"a.A"}), {"b.B": "g"}, (frozenset({"a.A"}), {}))
        with self.assertRaises(ValueError):
            SHARD.pinned(frozenset({"a.A"}), {"b.B": "g"}, (frozenset(), {"b.B": "other"}))

    def test_the_tables_the_plan_reads_hold_what_a_fresh_load_reads_from_the_target(self):
        # Reverting the module's own `pinned(...)` line would leave every case above green and a target's pins
        # silently unapplied, so the runner is loaded afresh over a declaration module and its tables read.
        fixture = types.SimpleNamespace(SERIAL_CLASSES=["t_x.Timed"], TOGETHER_CLASSES={"t_x.Shared": "g"})
        with mock.patch("importlib.import_module", return_value=fixture):
            fresh = loaded()
        self.assertIn("t_x.Timed", fresh.SERIAL)
        self.assertEqual("g", fresh.TOGETHER["t_x.Shared"])
        self.assertLessEqual(set(SHARD._SERIAL), set(fresh.SERIAL))

    def test_a_class_pinned_both_ways_is_refused(self):
        with self.assertRaises(ValueError):
            SHARD.pinned(frozenset({"a.A"}), {}, (frozenset(), {"a.A": "g"}))

    def test_a_shape_that_would_read_as_something_else_is_refused(self):
        for body in (
            'SERIAL_CLASSES = "t_a.Timed"\n',
            "SERIAL_CLASSES = [1]\n",
            'TOGETHER_CLASSES = ["t_a.A"]\n',
            'TOGETHER_CLASSES = {"t_a.A": 3}\n'
        ):
            with self.subTest(body=body), self.assertRaises(TypeError):
                self.declared(body)

    def test_the_programs_a_targets_suites_need_are_read_and_another_shape_is_refused(self):
        with mock.patch("importlib.import_module", return_value=types.SimpleNamespace(PROGRAMS={"test_x": ["node"]})):
            self.assertEqual({"test_x": {"node"}}, SHARD.local_programs())
        self.assertEqual({}, SHARD.local_programs("no_such_local_module_here"))
        for programs in (["node"], {"test_x": "node"}, {"test_x": ["$(id)"]}, {3: ["node"]}):
            with self.subTest(programs=programs), self.assertRaises(TypeError), \
                    mock.patch("importlib.import_module", return_value=types.SimpleNamespace(PROGRAMS=programs)):
                SHARD.local_programs()

    def test_a_module_whose_own_import_fails_is_raised(self):
        with self.assertRaises(ModuleNotFoundError):
            self.declared("import a_module_nobody_has\n")


class Worker:
    """What `run_all` waits on, standing in for a process, which exits with <code>."""

    def __init__(self, code):
        self.code = code

    def wait(self):
        return self.code

    def poll(self):
        return self.code


class TheRunItselfRefuses(unittest.TestCase):
    """The checks where the plan becomes workers and the workers come back, driven through `run_all` and
    `discover_and_run` rather than called apart from them."""

    def run_all(self, finish, code=0, left=()):
        """`run_all` over two units whose workers exit <code>, having finished the units <finish> names."""

        def spawn(args, _log, temp):
            work = Path(args[1])
            self.work = work
            # What a class that was killed, or whose cleanup failed, leaves: git's objects are read-only.
            for name in left:
                (temp / name).mkdir()
                (temp / name / "object").write_bytes(b"x")
                (temp / name / "object").chmod(stat.S_IREAD)
            for name in finish:
                (work / "done" / f"{name}.ids").write_bytes(b"")
            return Worker(code)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(SHARD, "spawn", spawn), mock.patch.object(SHARD, "report"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = SHARD.run_all([["a.A.x"], ["b.B.x"]], [], 1)
        return status, out.getvalue(), err.getvalue()

    def discover_and_run(self):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            status = SHARD.discover_and_run()
        return status, err.getvalue()

    def test_workers_that_exit_zero_on_an_unfinished_unit_fail_the_run(self):
        status, _, err = self.run_all(["0000"])
        self.assertEqual(1, status)
        self.assertIn("1 of 2 units never finished", err)

    def test_a_worker_that_exits_non_zero_fails_the_run(self):
        status, out, _ = self.run_all(["0000", "0001"], code=1)
        self.assertEqual(1, status)
        self.assertIn("worker 0 failed", out)

    def test_every_unit_finished_by_green_workers_passes(self):
        status, out, err = self.run_all(["0000", "0001"])
        self.assertEqual(0, status, err)
        self.assertIn("all green", out)

    def test_what_the_suites_left_is_named_and_removed_with_the_runs_own_directory(self):
        status, out, err = self.run_all(["0000", "0001"], left=["guard-root-aaaaaaaa", "tmpbbbbbbbb"])
        self.assertEqual(0, status, err)
        self.assertIn(
            "the suites left 2 in their temp directory, removed with it: guard-root-aaaaaaaa, tmpbbbbbbbb",
            out)
        self.assertEqual([], list(self.work.parent.glob(f"{self.work.name}*")))
        self.assertNotIn("the suites left", self.run_all(["0000", "0001"])[1])

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to rename a directory in use")
    def test_a_log_an_orphan_holds_past_the_run_is_waited_for(self):
        def spawn(args, _log, _temp):
            self.work = Path(args[1])
            (self.work / "done" / "0000.ids").write_bytes(b"")
            held = open(self.work / "worker-9.log", "wb")
            # Longer than an executor's folder is tried for.
            release = threading.Timer(3, held.close)
            release.start()
            self.addCleanup(release.join)
            return Worker(0)

        err = io.StringIO()
        with mock.patch.object(SHARD, "spawn", spawn), mock.patch.object(SHARD, "report"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(0, SHARD.run_all([["a.A.x"]], [], 1))
        self.assertEqual("", err.getvalue())
        self.assertFalse(self.work.exists())

    def test_a_plan_that_drops_a_unit_runs_nothing(self):
        units, tail = SHARD.plan(found())
        with mock.patch.object(SHARD, "discovered", return_value=found()), \
                mock.patch.object(SHARD, "plan", return_value=(units[:-1], tail)), \
                mock.patch.object(SHARD, "run_all") as run_all:
            status, err = self.discover_and_run()
        self.assertEqual(2, status)
        self.assertIn("the runs do not cover discovery", err)
        run_all.assert_not_called()

    def test_a_root_that_discovers_nothing_runs_nothing(self):
        with mock.patch.object(SHARD, "ROOTS", (("docs", "test_*.py"),)), \
                mock.patch.object(SHARD, "run_all") as run_all:
            status, err = self.discover_and_run()
        self.assertEqual(2, status)
        self.assertIn("Refusing the run", err)
        run_all.assert_not_called()

    def test_every_class_time_is_there_for_the_refresh(self):
        # A renewal records every class that finished, the serial tail's too, which no short list could hold.
        with tempfile.TemporaryDirectory() as tmp:
            work, _ = queued(tmp, [["a.A.x"]])
            (work / "done" / "0000.ids.times").write_text(
                "".join(f"{n}.0\tm.C{n}\n" for n in range(30)),
                encoding="utf-8")
            (work / "serial.ids.times").write_text("40.0\tm.Serial\n", encoding="utf-8")
            self.assertEqual(31, len(SHARD.slowest(work)))
            self.assertEqual([(40.0, "m.Serial"), (29.0, "m.C29")], SHARD.slowest(work)[:2])


class Stalling:
    """A worker that runs for <turns> polls, then exits 0, doing <each> on every poll it is still running."""

    def __init__(self, turns, each=lambda: None):
        self.turns, self.each = turns, each

    def poll(self):
        if self.turns <= 0:
            return 0
        self.turns -= 1
        self.each()
        return None

    def wait(self):
        return 0


class EachUnitIsNamedWhileTheRunGoesOn(unittest.TestCase):
    """A stalled worker names its classes while it stalls: a run that printed only its plan line until a watchdog
    ended it left nobody knowing which test hung."""

    def drain(self, units, workers, quiet=60.0):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out), \
                mock.patch.object(SHARD.time, "sleep"):
            work, names = queued(tmp, units)
            codes = SHARD.drain(work, names, workers(work), time.monotonic(), poll=0, quiet=quiet)
        return codes, out.getvalue()

    def test_each_unit_is_printed_as_it_finishes_with_its_classes_times(self):
        def workers(work):
            def finish():
                done = sorted(p.name for p in (work / "done").glob("*.ids"))
                name = f"{len(done):04d}.ids"
                if len(done) < 2:
                    (work / "done" / f"{name}.times").write_text(
                        f"{len(done) + 1}.5\ta.A{len(done)}\n",
                        encoding="utf-8")
                    (work / "done" / name).write_bytes(b"")
            return [Stalling(3, finish)]

        codes, out = self.drain([["a.A0.x"], ["a.A1.x"]], workers)
        self.assertEqual([0], codes)
        self.assertIn("[1/2] unit 0000.ids finished", out)
        self.assertIn("a.A0 1.5s", out)
        self.assertIn("[2/2] unit 0001.ids finished", out)
        self.assertIn("a.A1 2.5s", out)

    def test_a_quiet_spell_names_the_claimed_unit_still_running_and_its_classes(self):
        def workers(work):
            (work / "taken" / "0001.ids").write_bytes(b"")
            return [Stalling(2)]

        with mock.patch.object(SHARD.time, "monotonic", side_effect=itertools.count(0, 100)):
            codes, out = self.drain([["a.A.x"], ["b.Hangs.x", "b.Hangs.y", "c.Too.z"]], workers)
        self.assertEqual([0], codes)
        self.assertIn("claimed and not finished: unit 0001.ids (b.Hangs, c.Too)", out)
        self.assertNotIn("0000.ids", out)

    def test_a_unit_slow_through_several_quiet_spells_is_named_once(self):
        def workers(work):
            (work / "taken" / "0000.ids").write_bytes(b"")
            turns = iter(range(9))
            return [Stalling(9, lambda: next(turns) == 5 and (work / "taken" / "0001.ids").write_bytes(b""))]

        with mock.patch.object(SHARD.time, "monotonic", side_effect=itertools.count(0, 100)):
            _, out = self.drain([["a.Slow.x"], ["b.Later.x"]], workers)
        self.assertEqual([1, 1], [out.count("(a.Slow)"), out.count("(b.Later)")], out)
        self.assertEqual(2, out.count("no unit finished"), out)

    def test_a_unit_told_as_slow_is_named_again_where_the_run_ends_it(self):
        class Endless(Stalling):
            ended = False

            def poll(self):
                return 1 if self.ended else None

            def kill(self):
                self.ended = True

        def workers(work):
            (work / "taken" / "0000.ids").write_bytes(b"")
            return [Endless(0)]

        with mock.patch.object(SHARD.time, "monotonic", side_effect=itertools.count(0, 100)), \
                mock.patch.object(SHARD, "STALL", 5 * SHARD.LOOK):
            codes, out = self.drain([["a.Hangs.x"]], workers)
        self.assertEqual([], codes)
        told, ended = [line for line in out.splitlines() if "(a.Hangs)" in line]
        self.assertIn("no unit finished in 60s", told)
        self.assertIn(f"no unit finished in {5 * SHARD.LOOK:.0f}s", ended)

    def test_a_unit_that_finishes_before_the_last_poll_is_still_printed(self):
        def workers(work):
            (work / "done" / "0000.ids").write_bytes(b"")
            return [Worker(0)]

        _, out = self.drain([["a.A.x"]], workers)
        self.assertIn("[1/1] unit 0000.ids finished", out)
        self.assertIn("a.A", out)

    def test_a_worker_reads_nothing_from_the_runners_console(self):
        with mock.patch.object(SHARD.subprocess, "Popen") as popen:
            SHARD.spawn(["--queue", "w"], io.BytesIO(), "w/t")
        self.assertIs(subprocess.DEVNULL, popen.call_args.kwargs["stdin"])

    def test_a_workers_temp_directory_is_the_runs_own_and_nothing_else_of_its_environment_changes(self):
        with mock.patch.object(SHARD.subprocess, "Popen") as popen:
            SHARD.spawn(["--queue", "w"], io.BytesIO(), "w/t")
        self.assertEqual({**os.environ, "TMP": "w/t", "TEMP": "w/t", "TMPDIR": "w/t"}, popen.call_args.kwargs["env"])


class ASelectiveRunKeepsWhatTheChangeReaches(unittest.TestCase):
    """`--selective` filters discovery and nothing else: every check after it holds over what it kept."""

    def selection(self, paths):
        out = io.StringIO()
        with mock.patch.object(SHARD.suite_select, "changed", return_value=paths), contextlib.redirect_stdout(out):
            kept, outside = SHARD.selection(found())
        self.assertEqual([], outside)
        return kept, out.getvalue()

    def chosen(
        self,
        ids,
        selectors,
        near,
        paths=(".claude/scripts/tool.py",),
        placed=None,
        sources=None,
        weight=None,
        why=None
    ):
        """What `selection` keeps of `ids` where the selector answers `selectors`, `near` the closest of them."""
        out, select = io.StringIO(), SHARD.suite_select
        with mock.patch.object(select, "changed", return_value=list(paths)), \
                mock.patch.object(select, "outside_suites", return_value=sources or {}), \
                mock.patch.object(select, "outside", return_value=placed or {}), \
                mock.patch.object(select, "select", return_value=(selectors, why)), \
                mock.patch.object(select, "near", return_value=near), \
                mock.patch.object(SHARD, "WEIGHT", weight or {}), mock.patch.object(SHARD, "BOUND", 10.0), \
                contextlib.redirect_stdout(out):
            return *SHARD.selection(ids), out.getvalue()

    IDS = ["test_tool.A.x", "test_near.B.x", "test_long.C.x", "test_far.D.x", "test_else.E.x"]
    REACHED = {"test_tool", "test_near", "test_long", "test_far"}

    def test_a_selection_under_the_bound_runs_whole(self):
        kept, outside, said = self.chosen(self.IDS, self.REACHED, {"test_tool"}, weight={"test_far.D": 7.0})
        self.assertEqual((self.IDS[:4], []), (kept, outside))
        self.assertNotIn("left to CI", said)

    def test_a_selection_past_the_bound_runs_the_nearest_and_names_what_ci_has_to_run(self):
        # The suite named for the changed file runs whatever it costs, and a near one too long for the rest is left.
        weight = {"test_tool.A": 8.0, "test_near.B": 2.0, "test_long.C": 9.0}
        kept, outside, said = self.chosen(
            self.IDS,
            self.REACHED,
            {"test_tool", "test_near", "test_long"},
            weight=weight)
        self.assertEqual((["test_tool.A.x", "test_near.B.x"], []), (kept, outside))
        self.assertIn("left to CI, which runs them all, whole or in part: test_long, test_far\n", said)
        kept, _, _ = self.chosen(
            self.IDS,
            self.REACHED,
            {"test_tool", "test_near"},
            weight={**weight, "test_tool.A": 50.0})
        self.assertEqual(["test_tool.A.x"], kept)

    def test_the_bound_counts_a_serial_class_at_its_recorded_seconds(self):
        with mock.patch.object(SHARD, "SERIAL", frozenset({"m.Alone"})), \
                mock.patch.object(SHARD, "WEIGHT", {"m.Alone": 5.0}):
            self.assertEqual(7.0, SHARD.seconds_of(["m.Alone.x", "m.Alone.y", "m.New.x", "m.New.y"]))

    def test_a_change_that_reaches_everything_is_bounded_too(self):
        kept, _, said = self.chosen(self.IDS, None, {"test_near"}, weight={"test_far.D": 30.0}, why="no suite names x")
        self.assertEqual(["test_near.B.x"], kept)
        self.assertIn("the whole suite (no suite names x)", said)
        self.assertIn(
            "left to CI, which runs them all, whole or in part: test_tool, test_long, test_far, test_else\n",
            said)

    def test_a_module_that_failed_to_import_runs_past_the_bound(self):
        broken = "unittest.loader._FailedTest.test_c"
        kept, _, _ = self.chosen([*self.IDS, broken], self.REACHED, set(), weight={"test_far.D": 30.0})
        self.assertEqual([broken], kept)

    def test_the_suites_outside_run_beside_what_is_kept_and_count_in_the_bound(self):
        page = {
            "paths": ("viewer/page.html",),
            "placed": {"viewer/page.html": {"viewer/test_a.py", "viewer/test_b.py"}}}
        cases = "    def test_x(self):\n"
        kept, outside, said = self.chosen(
            self.IDS,
            {"test_near"},
            set(),
            **page,
            sources={"viewer/test_a.py": cases, "viewer/test_b.py": cases * 3})
        self.assertEqual((["test_near.B.x"], ["viewer/test_a.py", "viewer/test_b.py"]), (kept, outside))
        self.assertIn("CI runs them all: test_near, viewer/test_a.py, viewer/test_b.py\n", said)
        kept, outside, said = self.chosen(
            self.IDS,
            {"test_near"},
            {"test_near"},
            **page,
            sources={"viewer/test_a.py": cases, "viewer/test_b.py": cases * 30})
        self.assertEqual((["test_near.B.x"], ["viewer/test_a.py"]), (kept, outside))
        self.assertIn("whole or in part: viewer/test_b.py\n", said)

    def test_what_an_outside_suite_prints_is_no_error_on_a_narrow_code_page(self):
        # The parent prints those suites' text itself, and a file or a pipe is the ANSI code page's on Windows.
        child = ("import runpy, sys\nsys.argv = [sys.argv[1], '--no-such']\n"
                 "try:\n    runpy.run_path(sys.argv[0], run_name='__main__')\n"
                 "except SystemExit:\n    print('\\u2192\\ufffd')\n")
        out = subprocess.run(
            [sys.executable, "-P", "-c", child, str(RUNNER)],
            capture_output=True,
            timeout=120,
            env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
        self.assertEqual("\u2192\ufffd", out.stdout.decode("utf-8").strip(), out.stderr)

    def test_suites_outside_run_where_nothing_inside_does_and_their_red_is_the_runs(self):
        import sync_pr
        for inside, failed, expected in (([], [], 0), ([], ["viewer/test_a.py"], 1), (["test_near.B.x"], [], 0)):
            with self.subTest(inside=inside, failed=failed), \
                    mock.patch.object(SHARD, "discovered", return_value=found()), \
                    mock.patch.object(SHARD, "selection", return_value=(inside, ["viewer/test_a.py"])), \
                    mock.patch.object(SHARD, "run_all", return_value=0) as run_all, \
                    mock.patch.object(sync_pr, "suite_rules", return_value=({}, ["viewer/**"])), \
                    mock.patch.object(sync_pr, "run_suites", return_value=failed) as ran, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(expected, SHARD.discover_and_run(selective=True))
            ran.assert_called_once_with(["viewer/test_a.py"], ["viewer/**"])
            self.assertEqual(bool(inside), run_all.called)

    def test_a_helper_keeps_its_own_suite_and_drops_the_unrelated(self):
        kept, said = self.selection([".claude/scripts/git-branch-drop.sh"])
        modules = {test_id.partition(".")[0] for test_id in kept}
        self.assertIn("test_git_branch_drop", modules)
        self.assertNotIn("test_refresh_index", modules)
        self.assertLess(len(kept), len(found()))
        self.assertTrue(set(kept) <= set(found()))
        # Under the bound or past it, by what this system records.
        self.assertRegex(said, "CI(, which)? runs them all")

    # One suite the change below runs whole, and one it does not reach.
    LEFT = ["test_harness_timings", "test_refresh_index"]
    GREEN = {"tree": "old", "at": "10:00", "left": LEFT, "now": {"tree": "new"}}

    def test_after_a_green_run_the_change_is_what_differs_from_its_tree(self):
        facts, out = {}, io.StringIO()
        with mock.patch.object(SHARD.suite_select, "since", return_value=[".claude/scripts/harness_timings.py"]) as since, \
                mock.patch.object(SHARD.suite_select, "changed", side_effect=AssertionError("read the branch")), \
                contextlib.redirect_stdout(out):
            kept, _ = SHARD.selection(found(), self.GREEN, facts)
        self.assertEqual(("old", "new"), since.call_args.args[:2])
        self.assertTrue(any(test_id.startswith("test_harness_timings.") for test_id in kept))
        self.assertIn("1 changed path(s) since the green run of 10:00", out.getvalue())

    def test_what_a_green_run_left_to_ci_is_named_until_a_run_takes_it_whole(self):
        for bound in (0.0, float("inf")):
            facts, out = {}, io.StringIO()
            with self.subTest(bound=bound), mock.patch.object(SHARD, "BOUND", bound), \
                    mock.patch.object(SHARD.suite_select, "since", return_value=[".claude/scripts/harness_timings.py"]), \
                    contextlib.redirect_stdout(out):
                SHARD.selection(found(), self.GREEN, facts)
                self.assertIn("test_refresh_index", facts["left"])
                self.assertNotIn("test_harness_timings", facts["left"])
                self.assertRegex(out.getvalue(), r"left to CI.*: .*test_refresh_index")

    def test_an_older_tree_git_no_longer_holds_leaves_the_branch_as_the_change(self):
        facts = {}
        with mock.patch.object(SHARD.suite_select, "since", return_value=None), \
                mock.patch.object(SHARD.suite_select, "changed", return_value=None) as changed, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(found(), SHARD.selection(found(), self.GREEN, facts)[0])
        changed.assert_called_once()
        self.assertEqual({}, facts)

    def test_a_change_it_cannot_read_keeps_the_whole_suite(self):
        kept, said = self.selection(None)
        self.assertEqual(found(), kept)
        self.assertIn("runs the whole suite", said)

    def test_a_selection_of_nothing_runs_nothing_and_says_so(self):
        out = io.StringIO()
        with mock.patch.object(SHARD, "discovered", return_value=found()), \
                mock.patch.object(SHARD, "selection", return_value=([], [])), \
                mock.patch.object(SHARD, "run_all") as run_all, contextlib.redirect_stdout(out):
            status = SHARD.discover_and_run(selective=True)
        self.assertEqual(0, status)
        self.assertIn("nothing ran", out.getvalue())
        run_all.assert_not_called()

    def test_a_kept_set_the_plan_drops_from_is_still_refused(self):
        kept = [test_id for test_id in found() if test_id.startswith("test_harness_timings.")]
        units, tail = SHARD.plan(kept)
        with mock.patch.object(SHARD, "discovered", return_value=found()), \
                mock.patch.object(SHARD, "selection", return_value=(kept, [])), \
                mock.patch.object(SHARD, "plan", return_value=(units[:-1], tail)), \
                mock.patch.object(SHARD, "run_all") as run_all, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, SHARD.discover_and_run(selective=True))
        run_all.assert_not_called()


class AFullRunHoldsTheHeavyWorkLock(unittest.TestCase):

    def run_found(self, cores, why=None):
        """(the workers the run took, whether the lock was held as it ran and after, what it said)"""
        import heavy_work
        held, during, out = [], [], io.StringIO()

        @contextlib.contextmanager
        def beside(_what):
            held.append(True)
            yield why
            held.pop()

        def run_all(_units, _tail, count, _facts):
            during.append((count, bool(held)))
            return 0

        ids = [f"m.C{n}.x" for n in range(20)]
        with mock.patch.object(heavy_work, "beside", beside), mock.patch.object(SHARD, "run_all", run_all), \
                mock.patch.object(SHARD.os, "cpu_count", return_value=cores), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ):
            os.environ.pop("HARNESS_PROCESSORS", None)
            self.assertEqual(0, SHARD.run_found(ids, {}))
        return *during[0], bool(held), out.getvalue()

    def test_eight_workers_hold_it_while_they_run_and_fewer_never_ask(self):
        self.assertEqual((SHARD.CAP, True, False), self.run_found(24)[:3])
        self.assertEqual((4, False, False), self.run_found(4)[:3])

    def test_without_it_the_run_goes_on_over_fewer_workers_and_says_why(self):
        count, _, _, said = self.run_found(24, "a whole stack is held by another")
        self.assertEqual(SHARD.FEWER, count)
        self.assertIn("4 workers rather than 8: a whole stack is held by another", said)


class TheSlicesAreTheWholeSuiteOnce(unittest.TestCase):
    """`--slice i/N` runs one part of the whole on each of N hosts, so a slice can only be trusted beside the others:
    each test in exactly one, on every host's reading of one commit."""

    def ran(self, part, found_ids=None):
        """The ids `discover_and_run` hands its workers under `--slice <part>`, a slice's `(index, count)` or a span's
        `(first, last, count)`, and its status."""
        handed = []

        def run_all(units, tail, _count, _facts):
            handed.extend([i for unit in units for i in unit] + tail)
            return 0

        # Not the machine's own lock, which the run this case is part of holds.
        with mock.patch.object(SHARD, "discovered", return_value=list(found_ids or found())), \
                mock.patch.object(SHARD, "heavy", contextlib.nullcontext), \
                mock.patch.object(SHARD, "run_all", side_effect=run_all), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            status = SHARD.discover_and_run(part=(part[0], *part) if len(part) == 2 else part)
        return status, handed, err.getvalue()

    def test_the_slices_runs_between_them_hold_every_discovered_test_once(self):
        # The whole claim, through the path the runner takes rather than the partition alone: what N hosts hand
        # their workers adds up to discovery, nothing in two slices and nothing in none.
        for count in (1, 2, 3, 5):
            with self.subTest(count=count):
                handed = []
                for index in range(1, count + 1):
                    status, ids, err = self.ran((index, count))
                    self.assertEqual(0, status, err)
                    self.assertTrue(ids, f"slice {index}/{count} ran nothing")
                    handed.extend(ids)
                self.assertEqual(len(handed), len(set(handed)), "a test in two slices")
                self.assertEqual(sorted(found()), sorted(handed))

    def test_spans_of_slices_hold_every_discovered_test_once(self):
        # Legs of unlike length: each runs what its slices would have, so spans that name each slice once lose nothing.
        handed = []
        for first, last in ((1, 5), (6, 10), (11, 12)):
            status, ids, err = self.ran((first, last, 12))
            self.assertEqual(0, status, err)
            alone = [test_id for index in range(first, last + 1) for test_id in self.ran((index, 12))[1]]
            self.assertEqual(sorted(alone), sorted(ids))
            handed.extend(ids)
        self.assertEqual(sorted(found()), sorted(handed))

    def test_one_slice_is_the_whole_suite(self):
        self.assertEqual([found()], SHARD.partition(found(), 1))

    def test_a_unit_never_straddles_two_slices(self):
        # One `TOGETHER` group shares state, so its classes run in one unit on one host, never on two at once.
        slices = SHARD.partition(found(), 3)
        where = {}
        for n, ids in enumerate(slices):
            for test_id in ids:
                name = SHARD.owner(test_id)
                where.setdefault(SHARD.TOGETHER.get(name, name), set()).add(n)
        self.assertEqual({}, {unit: hosts for unit, hosts in where.items() if len(hosts) != 1})
        for group in set(SHARD.TOGETHER.values()):
            with self.subTest(group=group):
                self.assertIn(group, where)

    def test_every_host_cuts_the_same_slices_whatever_order_it_discovers_in(self):
        # Each host discovers on its own, and a directory listing's order is the file system's.
        shuffled = list(found())
        random.Random(784).shuffle(shuffled)
        self.assertEqual(
            [set(ids) for ids in SHARD.partition(found(), 3)],
            [set(ids) for ids in SHARD.partition(shuffled, 3)])

    def test_each_unit_goes_to_the_slice_holding_the_fewest_seconds(self):
        # Longest first, to the lightest, the lower number on a tie: A 10 to slice 1, B 6 and C 5 to slice 2, the
        # serial class's one second to slice 1. Ids stay in discovery order within a slice.
        ids = ["m.C.a", "m.Serial.a", "m.A.a", "m.B.a"]
        with mock.patch.object(SHARD, "WEIGHT", {"m.A": 10.0, "m.B": 6.0, "m.C": 5.0}), \
                mock.patch.object(SHARD, "TOGETHER", {}), \
                mock.patch.object(SHARD, "SERIAL", frozenset({"m.Serial"})), \
                mock.patch.object(SHARD, "UNMEASURED", 1.0):
            self.assertEqual([["m.Serial.a", "m.A.a"], ["m.C.a", "m.B.a"]], SHARD.partition(ids, 2))
            # A serial class sliced in still runs alone, in its slice's tail.
            self.assertEqual(([["m.A.a"]], ["m.Serial.a"]), SHARD.plan(SHARD.partition(ids, 2)[0]))

    def test_a_serial_second_holds_every_worker_of_its_slice(self):
        # Five serial seconds stop four workers, so they fill a slice as twenty queued ones do.
        ids = ["m.Serial.a", "m.A.a", "m.B.a"]
        with mock.patch.object(SHARD, "WEIGHT", {"m.Serial": 5.0, "m.A": 12.0, "m.B": 6.0}), \
                mock.patch.object(SHARD, "TOGETHER", {}), \
                mock.patch.object(SHARD, "SERIAL", frozenset({"m.Serial"})):
            self.assertEqual([["m.Serial.a"], ["m.A.a", "m.B.a"]], SHARD.partition(ids, 2))

    def test_a_slice_beyond_the_units_refuses_rather_than_passing_over_nothing(self):
        status, ids, err = self.ran((3, 3), ["m.A.a", "m.B.a"])
        self.assertEqual((2, []), (status, ids))
        self.assertIn("slice 3/3 holds no test", err)

    def test_slices_that_lose_a_unit_run_nothing(self):
        def lossy(found_ids, count):
            return [found_ids[1:]] + [[] for _ in range(count - 1)]

        with mock.patch.object(SHARD, "partition", side_effect=lossy):
            status, ids, err = self.ran((1, 2))
        self.assertEqual((2, []), (status, ids))
        self.assertIn("the 2 slices do not cover discovery", err)

    def test_slices_that_place_a_test_twice_run_nothing(self):
        def doubled(found_ids, count):
            return [list(found_ids), [found_ids[0]]]

        with mock.patch.object(SHARD, "partition", side_effect=doubled):
            status, ids, err = self.ran((1, 2))
        self.assertEqual((2, []), (status, ids))
        self.assertIn("in more than one", err)

    def test_a_slice_is_read_as_one_based_index_over_count(self):
        for text, expected in (
            ("1/1", (1, 1, 1)),
            ("2/3", (2, 2, 3)),
            ("3/3", (3, 3, 3)),
            ("1-5/12", (1, 5, 12)),
            ("2-2/3", (2, 2, 3)),
            ("3-2/3", None),
            ("0-2/3", None),
            ("2-4/3", None),
            ("1-/3", None),
            ("1-2-3/3", None),
            ("1/3\n", None),
            ("0/3", None),
            ("4/3", None),
            ("1/0", None),
            ("-1/3", None),
            ("1/3/3", None),
            ("a/3", None),
            ("1", None),
            ("", None),
            ("١/3", None)
        ):
            with self.subTest(text=text):
                self.assertEqual(expected, SHARD.slice_of(text))


class TheRecordedSeconds(unittest.TestCase):
    """`suite-seconds.json` orders and balances the suite, and decides nothing about what runs."""

    def read(self, text, system="linux"):
        """What the runner reads of a file holding `text`, or of none where it is None, and what it says."""
        said = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(said):
            path = Path(tmp) / "suite-seconds.json"
            if text is not None:
                path.write_text(text, encoding="utf-8")
            return SHARD.recorded(system, path), said.getvalue()

    def test_each_system_reads_its_own_seconds(self):
        text = json.dumps({"seconds": {"m.A": {"linux": 1, "win32": 9.5}, "m.B": {"win32": 2.0}}})
        self.assertEqual(({"m.A": 1.0}, ""), self.read(text))
        self.assertEqual(({"m.A": 9.5, "m.B": 2.0}, ""), self.read(text, "win32"))

    def test_the_committed_file_times_most_of_the_suite_on_each_ci_system(self):
        # A file that stopped matching the suite, or a system it stopped naming, would leave the slices cut by count.
        classes = {SHARD.owner(i) for i in found()}
        for system in ("darwin", "linux", "win32"):
            with self.subTest(system=system):
                self.assertGreater(len(classes & set(SHARD.recorded(system))), len(classes) / 2)

    def test_the_committed_file_times_each_serial_class_on_each_ci_system(self):
        # Such a class weighs `SERIAL_WORKERS` times its seconds in a slice, so one costed by its count skews the cut.
        for system in ("darwin", "linux", "win32"):
            with self.subTest(system=system):
                self.assertEqual(set(), SHARD._SERIAL - set(SHARD.recorded(system)))

    def test_a_file_that_gives_no_times_is_said_and_loses_no_test(self):
        for text in (
            None,
            "{",
            "[]",
            "{}",
            '{"seconds": []}',
            '{"seconds": {"m.A": 3}}',
            '{"seconds": {"m.A": {"linux": "x"}}}'
        ):
            with self.subTest(text=text):
                times, said = self.read(text)
                self.assertEqual({}, times)
                self.assertIn("suite-seconds.json gives no times", said)
        with mock.patch.object(SHARD, "WEIGHT", {}):
            slices = SHARD.partition(found(), 5)
        self.assertEqual(sorted(found()), sorted(i for ids in slices for i in ids))

    def test_a_unit_with_no_recorded_time_lands_in_exactly_one_slice(self):
        stranger = "test_nobody_has_written_yet.AClass.test_it"
        self.assertNotIn(SHARD.owner(stranger), SHARD.WEIGHT)
        slices = SHARD.partition([*found(), stranger], 5)
        self.assertEqual(1, sum(ids.count(stranger) for ids in slices))
        self.assertEqual(sorted([*found(), stranger]), sorted(i for ids in slices for i in ids))


class EachRunIsRecorded(unittest.TestCase):

    def test_run_all_hands_back_every_class_time(self):
        facts = {}

        def spawn(args, _log, _temp):
            work = Path(args[1])
            (work / "done" / "0000.ids").write_bytes(b"")
            (work / "done" / "0000.ids.times").write_text("2.5\ta.A\n", encoding="utf-8")
            return Worker(0)

        with mock.patch.object(SHARD, "spawn", spawn), mock.patch.object(SHARD, "report"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, SHARD.run_all([["a.A.x"]], [], 1, facts))
        self.assertEqual({"a.A": 2.5}, facts["classes"])

    def test_main_records_one_line_with_the_mode_the_wait_and_the_exit(self):
        @contextlib.contextmanager
        def held(*_args, **_kwargs):
            yield 7.5

        asked = []

        def ran(selective, facts, part, green):
            asked.append((selective, part))
            facts.update(tests=3, workers=2, classes={"a.A": 1.0})
            return 1

        lines = []
        for args in (["--selective"], ["--slice", "2/3"], ["--slice", "1-2/3"], []):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "t.jsonl"
                with mock.patch.dict("os.environ", {SHARD.harness_timings.ENV: str(path)}), \
                        mock.patch.object(SHARD, "host_lock", held), \
                        mock.patch.object(SHARD, "discover_and_run", side_effect=ran):
                    self.assertEqual(1, SHARD.main(["shard-harness-suite.py", *args]))
                lines.append(json.loads(path.read_text(encoding="utf-8")))
        line = lines[0]
        self.assertEqual(
            ("shard-harness-suite.py", "selective", 7.5, 1, 3, {"a.A": 1.0}),
            (line["script"], line["mode"], line["lock_wait"], line["exit"], line["tests"], line["classes"]))
        self.assertLessEqual({"repository", "branch", "commit", "wall", "at", "host"}, set(line))
        # A slice's seconds are a part's, so its mode keeps them apart from a whole run's in the report.
        self.assertEqual(["selective", "slice 2/3", "slice 1-2/3", "whole"], [line["mode"] for line in lines])
        self.assertEqual([(True, None), (False, (2, 2, 3)), (False, (1, 2, 3)), (False, None)], asked)


class ARunOverAnUnchangedTreeIsSkipped(unittest.TestCase):
    """`main` over a stand-in suite and checkout: what it runs, what it skips and what each leaves for the next."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.timings = Path(temp.name) / "t.jsonl"
        self.tree, self.code, self.left, self.during = "a" * 40, 0, None, None
        self.greens, self.locks = [], 0
        self.enterContext(mock.patch.dict(
            os.environ,
            {SHARD.harness_timings.ENV: str(self.timings), "GITHUB_ACTIONS": ""}))
        self.enterContext(mock.patch.object(SHARD, "discover_and_run", self.ran))
        self.enterContext(mock.patch.object(SHARD, "host_lock", self.lock))
        self.enterContext(mock.patch.object(
            SHARD.suite_select,
            "standing",
            lambda _root: {"tree": self.tree, "fork": "f" * 40}))

    @contextlib.contextmanager
    def lock(self):
        self.locks += 1
        yield 0.0

    def ran(self, selective, facts, part, green):
        self.greens.append(green and green["tree"])
        facts["tests"] = 3
        if self.left:
            facts["left"] = self.left
        self.tree = self.during or self.tree
        return self.code

    def run_main(self, *args):
        """(the exit, whether the suite ran, what was said)."""
        before = len(self.greens)
        with contextlib.redirect_stdout(io.StringIO()) as said:
            code = SHARD.main(["shard-harness-suite.py", *args])
        return code, len(self.greens) > before, said.getvalue()

    def test_a_second_run_is_skipped_says_so_and_waits_for_no_lock(self):
        self.assertEqual((0, True, ""), self.run_main("--selective"))
        code, ran, said = self.run_main("--selective")
        self.assertEqual((0, False), (code, ran))
        self.assertRegex(said, r"skipped: nothing changed since the green selective run of .* over tree a{12}, 3 tests")
        self.assertEqual(1, self.locks)
        lines = [json.loads(line) for line in self.timings.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(
            [("selective", "a" * 40), ("unchanged", None)],
            [(line["mode"], line["tree"]) for line in lines])

    def test_what_the_green_run_left_to_ci_is_said_again(self):
        self.left = ["test_far"]
        self.run_main("--selective")
        self.assertIn("left to CI, whole or in part: test_far", self.run_main("--selective")[2])

    def test_a_changed_tree_runs_from_the_green_one(self):
        self.run_main("--selective")
        self.tree = "b" * 40
        self.assertTrue(self.run_main("--selective")[1])
        self.assertEqual([None, "a" * 40], self.greens)

    def test_a_red_run_is_never_skipped_over(self):
        self.code = 1
        self.assertEqual((1, True), self.run_main("--selective")[:2])
        self.assertEqual((1, True), self.run_main("--selective")[:2])

    def test_a_tree_edited_during_its_run_was_read_whole_by_none(self):
        self.during = "b" * 40
        self.run_main("--selective")
        self.assertTrue(self.run_main("--selective")[1])

    def test_a_selection_skips_no_whole_run_and_a_whole_run_skips_both(self):
        self.run_main("--selective")
        self.assertTrue(self.run_main()[1])
        self.assertFalse(self.run_main()[1])
        self.assertFalse(self.run_main("--selective")[1])

    def test_ci_and_a_slice_always_run(self):
        self.run_main()
        self.assertTrue(self.run_main("--slice", "1/2")[1])
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertTrue(self.run_main()[1])

    def test_a_checkout_git_cannot_read_always_runs(self):
        with mock.patch.object(SHARD.suite_select, "standing", return_value=None):
            self.assertTrue(self.run_main()[1])
            self.assertTrue(self.run_main()[1])


class OneRunAtATime(unittest.TestCase):
    """The lock two runs would otherwise interleave without.

    Every case takes a lock file of its own: the real one is held by the run
    this case is part of, and a case that waited on it would wait on itself.
    """

    def test_the_lock_lives_in_the_temp_directory_under_the_users_name(self):
        # Not the checkout: two worktrees are two checkouts and one host. And
        # a directory of the user's own, which another user cannot hold first.
        self.assertEqual(Path(tempfile.gettempdir()), SHARD.LOCK.parent.parent)
        with mock.patch.object(SHARD.getpass, "getuser", return_value="a b/c"):
            found = SHARD.lock_path()
        self.assertEqual(("blueprint-harness-a_b_c", "suite.lock"), (found.parent.name, found.name))

    def test_the_users_lock_directory_is_made_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "mine" / "suite.lock"
            with mock.patch.object(SHARD, "LOCK", lock), SHARD.host_lock():
                self.assertTrue(lock.is_file())
            if hasattr(os, "getuid"):
                self.assertEqual(0o700, stat.S_IMODE(os.stat(lock.parent).st_mode))

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX owners and modes")
    def test_a_lock_directory_open_to_others_or_a_link_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / "shared"
            shared.mkdir()
            shared.chmod(0o777)
            linked = Path(tmp) / "linked"
            linked.symlink_to(Path(tmp) / "elsewhere", target_is_directory=True)
            (Path(tmp) / "elsewhere").mkdir(mode=0o700)
            for directory in (shared, linked):
                with self.subTest(directory=directory.name), \
                        mock.patch.object(SHARD, "LOCK", directory / "suite.lock"):
                    with self.assertRaisesRegex(SHARD.LockUnavailable, "only you own"):
                        with SHARD.host_lock():
                            pass
                    self.assertFalse((directory / "suite.lock").exists())

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX owners and modes")
    def test_a_lock_directory_another_user_owns_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "theirs" / "suite.lock"
            lock.parent.mkdir(mode=0o700)
            with mock.patch.object(SHARD, "LOCK", lock), \
                    mock.patch.object(SHARD.os, "getuid", return_value=os.getuid() + 1):
                with self.assertRaisesRegex(SHARD.LockUnavailable, "only you own"):
                    with SHARD.host_lock():
                        pass

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "an open that can refuse a link")
    def test_a_lock_file_that_is_a_link_is_never_followed(self):
        # Followed, the open would create the file the link names, wherever another user pointed it.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "chosen"
            path = Path(tmp) / "lock"
            path.symlink_to(target)
            with self.assertRaises(SHARD.LockUnavailable):
                with SHARD.host_lock(path):
                    pass
            self.assertFalse(target.exists())

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX owners")
    def test_a_lock_file_another_user_owns_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(SHARD.os, "getuid", return_value=os.getuid() + 1):
                with self.assertRaisesRegex(SHARD.LockUnavailable, "not a file of yours"):
                    with SHARD.host_lock(Path(tmp) / "lock"):
                        pass

    def test_a_wait_past_the_bound_refuses_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lock"
            with open(path, "a+b") as first:
                self.assertTrue(SHARD.try_lock(first))
                try:
                    began = time.monotonic()
                    with mock.patch("builtins.print"), \
                            self.assertRaisesRegex(SHARD.LockUnavailable, "still holds"):
                        with SHARD.host_lock(path, poll=0.05, bound=0.3):
                            pass
                    self.assertGreaterEqual(time.monotonic() - began, 0.3)
                finally:
                    SHARD.unlock(first)

    def test_main_refuses_a_lock_it_cannot_take_with_exit_2(self):
        def refused(*_args, **_kwargs):
            raise SHARD.LockUnavailable("another run still holds x after 3600s")

        with mock.patch.object(SHARD, "host_lock", refused), \
                mock.patch.object(SHARD, "discover_and_run") as ran, \
                contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(2, SHARD.main(["shard-harness-suite.py"]))
        ran.assert_not_called()
        self.assertIn("still holds", said.getvalue())

    def test_a_lock_that_cannot_be_opened_refuses_the_run(self):
        # A run that cannot take the lock cannot know it is alone; carrying on
        # would be the interleaving the lock exists to stop, said nothing of.
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "no-such-directory" / "lock"
            with self.assertRaises(SHARD.LockUnavailable):
                with SHARD.host_lock(missing):
                    pass

    def test_a_second_holder_is_refused_until_the_first_lets_go(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lock"
            with SHARD.host_lock(path):
                with open(path, "a+b") as other:
                    self.assertFalse(SHARD.try_lock(other))
            with open(path, "a+b") as other:
                self.assertTrue(SHARD.try_lock(other))
                SHARD.unlock(other)

    def test_a_second_run_waits_and_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lock"
            with open(path, "a+b") as first:
                self.assertTrue(SHARD.try_lock(first))
                released = threading.Timer(0.5, SHARD.unlock, (first,))
                released.start()
                began = time.monotonic()
                with mock.patch("builtins.print") as said:
                    with SHARD.host_lock(path, poll=0.05) as reported:
                        waited = time.monotonic() - began
                released.join()
            self.assertGreaterEqual(waited, 0.4)
            # The wait is said as it starts and as it ends, and handed to the record, since no run time includes it.
            lines = [call.args[0] for call in said.call_args_list]
            self.assertIn("waiting for it", lines[0])
            self.assertIn("came free", lines[-1])
            self.assertGreaterEqual(reported, 0.4)

    def test_a_lock_free_at_once_reports_no_wait_worth_naming(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("builtins.print") as said:
                with SHARD.host_lock(Path(tmp) / "lock") as reported:
                    pass
        said.assert_not_called()
        self.assertLess(reported, 1.0)

    def test_a_holder_that_dies_leaves_no_lock_behind(self):
        # Why there is no stale-lock recovery: the operating system drops the
        # lock with the process, however the process ended.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lock"
            child = (
                "import importlib.util, os, sys\n"
                "spec = importlib.util.spec_from_file_location('r', sys.argv[1])\n"
                "r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)\n"
                "h = open(sys.argv[2], 'a+b')\n"
                "sys.exit(0 if not r.try_lock(h) else os._exit(7))\n")
            out = subprocess.run([sys.executable, "-P", "-c", child, str(RUNNER), str(path)], timeout=120)
            self.assertEqual(7, out.returncode, "the child never held the lock")
            with open(path, "a+b") as after:
                self.assertTrue(SHARD.try_lock(after))
                SHARD.unlock(after)


if __name__ == "__main__":
    unittest.main()
