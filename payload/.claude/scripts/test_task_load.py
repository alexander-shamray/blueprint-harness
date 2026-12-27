"""`task_load.py`: what an executor's programs took, the ended ones included, and when its task is heavy."""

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

import dispatch_run
import hang_watch
import task_load as tl

GB = 1 << 30


class LoadCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = self.tmp / f"A1{tl.SUFFIX}"

    def told(self):
        return json.loads(self.path.read_text(encoding="utf-8"))


class FigureTests(LoadCase):
    """The figures of made-up readings ten seconds apart, on a machine of 24 threads."""

    def setUp(self):
        super().setUp()
        self.now, self.spent, self.busy, self.docker, self.cpu = 1.8e9, 0.0, 0.0, 0.0, {}
        self.memory = GB
        self.load = tl.Load(1, self.path, None, lambda: self.reading, threads=24)
        self.pass_by(0)

    def pass_by(self, threads, seconds=10, memory=GB, live=None, busy=0, docker=0):
        """A reading after `seconds` in which the executor kept `threads` busy, of them `live` by its live program."""
        self.now += seconds
        self.spent += threads * seconds
        self.busy += busy * seconds
        self.docker += docker * seconds
        self.cpu["suite.exe"] = self.cpu.get("suite.exe", 0) + (threads if live is None else live) * seconds
        own = {10: tl.Taken("claude.exe", 1, 0, memory), 11: tl.Taken("suite.exe", 2, self.cpu["suite.exe"], 0)}
        self.reading = tl.Reading(self.spent, own, self.busy, {5: tl.Taken("vmmemWSL", 1, self.docker, 2 * GB)})
        self.load.look(self.now)

    def test_nothing_is_told_before_two_readings(self):
        self.assertFalse(self.path.exists())
        self.pass_by(6)
        self.assertEqual((6, 24, GB, 60), tuple(self.told()[key] for key in ("threads", "of", "memory", "spent")))

    def test_the_figure_is_the_last_minutes(self):
        for threads in (24, 0, 0, 6, 6, 6, 6):
            self.pass_by(threads)
        self.assertEqual(4, self.told()["threads"])

    def test_a_question_before_the_next_reading_is_due_reads_nothing(self):
        self.pass_by(6)
        was = self.path.read_text(encoding="utf-8")
        self.pass_by(20, seconds=5)
        self.assertEqual(was, self.path.read_text(encoding="utf-8"))

    def test_the_mark_comes_after_a_minute_and_goes_after_a_minute(self):
        marks = []
        for threads in [9] * 6 + [1] * 6:
            self.pass_by(threads)
            marks.append(self.told()["heavy"])
        self.assertEqual([[]] * 5 + [["threads"]] * 6 + [[]], marks)

    def test_a_third_of_the_threads_is_not_more_than_a_third(self):
        for _ in range(8):
            self.pass_by(8)
        self.assertEqual([], self.told()["heavy"])

    def test_a_pause_starts_the_minute_anew(self):
        for threads in (9, 9, 9, 9, 9, 1, 9, 9, 9, 9, 9):
            self.pass_by(threads)
            self.assertEqual([], self.told()["heavy"])
        self.pass_by(9)
        self.assertEqual(["threads"], self.told()["heavy"])

    def test_memory_alone_makes_a_task_heavy(self):
        for _ in range(6):
            self.pass_by(1, memory=9 * GB)
        self.assertEqual(["memory"], self.told()["heavy"])
        self.pass_by(9)
        self.assertEqual(["threads"], self.told()["heavy"], "what makes it so now")

    def test_a_sleep_of_the_machine_is_no_part_of_a_figure(self):
        for _ in range(6):
            self.pass_by(9)
        was = self.told()
        self.pass_by(0, seconds=3600)
        self.assertEqual(was, self.told())
        self.pass_by(6)
        self.assertEqual((6, ["threads"]), (self.told()["threads"], self.told()["heavy"]))

    def test_what_belongs_to_no_task_is_told_with_dockers_share(self):
        self.pass_by(6, busy=20, docker=7)
        self.assertEqual({"busy": 20, "docker": 7, "docker_memory": 2 * GB}, self.told()["machine"])

    def test_the_largest_programs_are_named_and_an_ended_ones_work_is_in_the_sum_alone(self):
        self.pass_by(6, live=2)
        self.assertEqual(6, self.told()["threads"])
        self.assertEqual(
            [{"name": "suite", "threads": 2, "memory": 0}, {"name": "claude", "threads": 0, "memory": GB}],
            self.told()["programs"])

    def test_a_pid_handed_out_again_is_another_program(self):
        before = {7: tl.Taken("a.exe", 1, 50)}
        self.assertEqual({7: 3}, tl._since(before, {7: tl.Taken("a.exe", 100, 3)}))
        self.assertEqual({7: 3}, tl._since(before, {7: tl.Taken("b.exe", 1, 3)}))
        self.assertEqual({7: 3}, tl._since(before, {7: tl.Taken("a.exe", 1, 53)}))

    def test_a_reading_that_fails_is_told_once_and_stops_nothing(self):
        said = io.StringIO()

        def broken():
            raise OSError("no reading")
        load = tl.Load(1, self.path, None, broken, threads=24)
        with contextlib.redirect_stderr(said):
            for at in range(0, 60, 10):
                load.look(at)
            load.close()
        self.assertEqual("task load: OSError: no reading\n", said.getvalue())
        self.assertFalse(self.path.exists())

    def test_no_reading_of_the_executor_writes_nothing(self):
        load = tl.Load(1, self.path, None, lambda: None, threads=24)
        for at in range(0, 60, 10):
            load.look(at)
        self.assertFalse(self.path.exists())


class RealTests(LoadCase):
    """Programs of this machine's own, under a process that stands for the executor."""

    BURN = "import sys, time\nwhile time.process_time() < float(sys.argv[1]): pass"
    # Without a job or a cgroup an orphan is known only by a reading made while its parent, this shell, lived.
    SHELL = '"$@" &' if os.name == "nt" else '"$@" & sleep 1'
    # Works, starts another through a shell that it does not wait for, and ends.
    FIRST = f"import subprocess, sys, time\nexec({BURN!r})\n" \
            "subprocess.Popen([sys.argv[2], '-c', sys.argv[4], 'sh', sys.executable, '-P', '-c', sys.argv[3], '1'])\n" \
            "time.sleep(1)"
    EXECUTOR = "import subprocess, sys; print('up', flush=True); input(); subprocess.run(sys.argv[1:]); input()"

    def executor(self):
        child = subprocess.Popen(
            [
                sys.executable,
                "-P",
                "-c",
                self.EXECUTOR,
                sys.executable,
                "-P",
                "-c",
                self.FIRST,
                "1",
                shutil.which("sh"),
                self.BURN,
                self.SHELL],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            start_new_session=True)
        for step in (child.stdin.close, child.stdout.close, child.wait):
            self.addCleanup(step)
        read = tl.source(child.pid, hang_watch.Account(child.pid))
        self.addCleanup(self.end, child, read)
        # Until its interpreter has loaded, a process holds a few hundred kilobytes.
        self.assertEqual(b"up", child.stdout.readline().strip())
        return child, read

    def end(self, child, read):
        own = read().own
        hang_watch.end_tree({pid: proc for pid, proc in hang_watch.processes().items() if pid in own})
        child.wait()
        # A cgroup is removed only once the last process has left it.
        deadline = time.time() + 10
        while read().own and time.time() < deadline:
            time.sleep(0.05)
        getattr(read, "close", lambda: None)()

    def test_the_work_of_a_program_and_of_one_it_started_through_a_shell_is_in_the_figure_after_both_ended(self):
        child, read = self.executor()
        before = read().spent
        child.stdin.write(b"go\n")
        child.stdin.flush()
        spent, deadline = 0.0, time.time() + 60
        # Each works for a second; the walk loses what one used between its last reading and its end.
        while spent < 1.5 and time.time() < deadline:
            time.sleep(0.2)
            spent = read().spent - before
        self.assertGreaterEqual(spent, 1.5)
        self.assertIsNone(child.poll(), "the executor lives on")

    def test_a_reading_names_this_process_with_its_memory(self):
        child, read = self.executor()
        own = read().own
        self.assertIn(child.pid, own)
        self.assertIn("python", own[child.pid].name.lower())
        self.assertGreater(own[child.pid].memory, 1 << 20)

    @unittest.skipUnless(os.name == "nt", "only Windows tells the whole machine's")
    def test_windows_tells_the_whole_machines_time_and_every_process(self):
        table, own = tl._windows_table(), hang_watch.processes()[os.getpid()]
        self.assertGreater(tl._windows_busy(), 0)
        # The system's own, which this user may not open.
        self.assertEqual("System", table[4].name)
        self.assertEqual(own.name, table[os.getpid()].name)
        self.assertAlmostEqual(own.cpu, table[os.getpid()].cpu, delta=1)

    @unittest.skipUnless(os.name == "nt", "only Windows tells Docker's")
    def test_a_docker_the_executor_started_is_its_own_and_a_client_is_nobodys(self):
        names = ("vmmemWSL", "com.docker.build.exe", "a.exe", "Docker Desktop.exe", "docker.exe", "docker-compose.exe")
        table = {pid: tl.Taken(name, 1, 9) for pid, name in enumerate(names, 1)}
        account = mock.Mock(spent=lambda procs, tree: (1.0, {2: procs[2]}))
        with mock.patch.object(tl, "_windows_table", lambda: table):
            self.assertEqual({1: table[1], 4: table[4]}, tl._windows(account)().docker)

    @unittest.skipUnless(os.name == "nt", "a job object is Windows' own")
    def test_an_executor_in_no_job_has_no_reading(self):
        self.assertIsNone(tl._windows(None)())
        self.assertIsNone(tl._windows(hang_watch.Job(0))())


class CgroupTests(LoadCase):
    def cgroup(self, line="0::/user.slice/a.scope\n"):
        own = self.tmp / "cgroup"
        own.write_text(line, encoding="utf-8")
        (self.tmp / "user.slice" / "a.scope").mkdir(parents=True, exist_ok=True)
        return tl.Cgroup(42, self.tmp, own)

    def test_the_executor_is_put_in_one_of_its_own_and_counted_there(self):
        made = self.cgroup()
        self.assertEqual(self.tmp / "user.slice" / "a.scope" / "harness-executor-42", made.path)
        self.assertEqual([42], made.pids())
        (made.path / "cpu.stat").write_text("usage_usec 2500000\nuser_usec 1\n", encoding="utf-8")
        self.assertEqual(2.5, made.spent())

    def test_where_none_can_be_made_the_tree_is_walked(self):
        with self.assertRaises(OSError):
            self.cgroup("12:cpu:/a\n")
        with mock.patch.object(hang_watch, "Waited", lambda executor: mock.Mock(spent=lambda procs, tree: (3.0, {}))):
            read = tl.Posix(os.getpid(), mock.Mock(side_effect=OSError("refused")))
            self.assertIsNone(read.group)
            self.assertEqual(3.0, read().spent)

    def test_the_walk_keeps_what_an_orphan_used_and_knows_it_after_its_parent_ended(self):
        def proc(pid, ppid):
            return hang_watch.Proc(pid, ppid, pid, 0, "sh")
        tables = [{1: proc(1, 0), 2: proc(2, 1), 3: proc(3, 2)}, {1: proc(1, 0), 3: proc(3, 0)}, {1: proc(1, 0)}]
        used = {1: 1.0, 2: 2.0, 3: 5.0}
        waited = mock.Mock(spent=lambda procs, tree: (sum(used[pid] for pid in tree), {}))
        with mock.patch.multiple(hang_watch, processes=lambda: tables.pop(0), Waited=lambda executor: waited), \
                mock.patch.object(tl, "_posix_memory", lambda pid: 0):
            read = tl.Posix(1, mock.Mock(side_effect=OSError("refused")))
            seen = [(sorted(now.own), now.spent) for now in (read(), read(), read())]
        self.assertEqual([([1, 2, 3], 8.0), ([1, 3], 8.0), ([1], 8.0)], seen)


class RunTests(LoadCase):
    def test_a_launch_clears_the_figures_of_the_one_before(self):
        self.assertIn(tl.SUFFIX, dispatch_run.LAUNCH_FILES)

    def test_the_wait_on_an_executor_reads_its_load(self):
        looks = []

        def step(current):
            pass
        load = mock.Mock(look=looks.append)
        child = mock.Mock(communicate=lambda given: [time.sleep(0.01) for _ in range(500) if len(looks) < 2] and
                          (given, b""))
        with mock.patch.object(dispatch_run, "HANG_STEP", 0.01):
            dispatch_run._wait_watching(child, b"x", mock.Mock(step=step), mock.Mock(look=list), None, load)
        self.assertGreaterEqual(len(looks), 2)
        self.assertAlmostEqual(time.time(), looks[-1], delta=60)


if __name__ == "__main__":
    unittest.main()
