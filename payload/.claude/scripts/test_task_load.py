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
import machine_load
import task_load as tl

GB = 1 << 30
# The programs of the made-up executor and one of another task, as a reading of the machine names who holds a work.
CLAUDE, SUITE, OTHER = [[10, 1]], [[11, 2], [10, 1]], [[99, 3]]


class LoadCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = self.tmp / f"A1{tl.SUFFIX}"

    def told(self):
        return json.loads(self.path.read_text(encoding="utf-8"))


class FigureCase(LoadCase):
    """Made-up readings ten seconds apart, on a machine of 24 threads."""

    def setUp(self):
        super().setUp()
        self.now, self.spent, self.cpu, self.machine = 1.8e9, 0.0, {}, None
        self.load = self.loaded()
        self.pass_by(0)

    def loaded(self, **mine):
        return tl.Load(
            1,
            self.path,
            None,
            lambda: self.reading,
            threads=24,
            mine=lambda: tl.Mine(**mine),
            shared=lambda at: self.machine)

    def pass_by(self, threads, seconds=10, memory=GB, live=None):
        """A reading after `seconds` in which the executor kept `threads` busy, of them `live` by its live program."""
        self.now += seconds
        self.spent += threads * seconds
        self.cpu["suite.exe"] = self.cpu.get("suite.exe", 0) + (threads if live is None else live) * seconds
        own = {10: tl.Taken("claude.exe", 1, 0, memory), 11: tl.Taken("suite.exe", 2, self.cpu["suite.exe"], 0)}
        self.reading = tl.Reading(self.spent, own)
        self.load.look(self.now)


class FigureTests(FigureCase):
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

    def test_the_largest_programs_are_named_and_an_ended_ones_work_is_in_the_sum_alone(self):
        self.pass_by(6, live=2)
        self.assertEqual(6, self.told()["threads"])
        self.assertEqual(
            [{"name": "suite", "threads": 2, "memory": 0}, {"name": "claude", "threads": 0, "memory": GB}],
            self.told()["programs"])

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


def work(kind, key, threads, memory=0, **owner):
    return machine_load._work(kind, key, threads, memory, key, **owner)


class ShareTests(FigureCase):
    """A task's part of made-up readings of the whole machine, each beside a reading of its executor."""

    def setUp(self):
        super().setUp()
        self.load = self.loaded(worktree="c:/shop/w/a", branch="fix/a", repo="me/shop")
        self.pass_by(0)

    def reads(self, *works, busy=20.0, engine=True):
        self.machine = {"busy": busy, "docker": 7.0, "docker_memory": 2 * GB, "engine": engine, "works": works}

    def parts(self):
        return {name: (part["threads"], part["memory"]) for name, part in self.told()["parts"].items()}

    def test_a_task_that_waits_while_its_check_runs_shows_the_checks_load(self):
        self.reads(work("runner", "runner:shop:fix/a", 9.0, 9 * GB, repo="Me/Shop", branch="fix/a", pr=7))
        for _ in range(6):
            self.pass_by(0)
        told = self.told()
        self.assertEqual({"own": (0, GB), "containers": (0, 0), "checks": (9, 9 * GB)}, self.parts())
        self.assertEqual(
            (9, 10 * GB, ["threads", "memory"], ["runner:shop:fix/a"]),
            tuple(told[key] for key in ("threads", "memory", "heavy", "claims")))

    def test_a_runner_on_a_job_of_no_task_here_is_not_its(self):
        self.reads(
            work("runner", "runner:shop:fix/b", 5.0, repo="me/shop", branch="fix/b", pr=8),
            work("runner", "runner:shed:fix/a", 4.0, repo="me/shed", branch="fix/a", pr=9),
            work("runner", "runner:idle:", 0.1, repo="", branch="", pr=None))
        self.pass_by(2)
        self.assertEqual((2, []), (self.told()["threads"], self.told()["claims"]))
        self.assertEqual(
            [("runner", "fix/b", 8, 5), ("runner", "fix/a", 9, 4), ("runner", "", None, 0.1)],
            [(one["kind"], one["branch"], one["pr"], one["threads"]) for one in self.told()["machine"]["works"]])

    def test_an_idle_runner_is_no_checks_of_a_task_with_no_branch(self):
        self.load = self.loaded()
        self.reads(work("runner", "runner:idle:", 3.0, repo="", branch="", pr=None))
        for _ in range(2):
            self.pass_by(0)
        self.assertEqual([], self.told()["claims"])

    def test_containers_of_one_image_are_told_apart_by_the_process_and_the_directory(self):
        self.reads(
            work("containers", "session:a", 3.0, GB, places=[], holders=[SUITE]),
            work("containers", "session:b", 5.0, GB, places=[], holders=[OTHER]),
            work("containers", "project:a", 1.0, GB, places=["c:/shop/w/a/deploy"], holders=[]),
            work("containers", "project:b", 2.0, GB, places=["c:/shop/w/ab"], holders=[]))
        self.pass_by(2)
        self.assertEqual({"own": (2, GB), "containers": (4, 2 * GB), "checks": (0, 0)}, self.parts())

    def test_containers_stay_the_tasks_once_its_test_process_ended(self):
        self.reads(work("containers", "session:a", 3.0, places=[], holders=[SUITE]))
        self.pass_by(0)
        self.load.read = lambda: tl.Reading(self.spent, {10: tl.Taken("claude.exe", 1, 0, GB)})
        for _ in range(2):
            self.pass_by(0)
        self.assertEqual(3, self.told()["parts"]["containers"]["threads"])

    def test_a_container_two_tasks_hold_is_neithers(self):
        self.reads(work("containers", "container:sql", 6.0, places=[], holders=[SUITE, OTHER]))
        self.pass_by(0)
        self.assertEqual((0, []), (self.told()["threads"], self.told()["claims"]))

    def test_a_container_of_another_tasks_worktree_is_not_its_by_a_connection(self):
        self.reads(work("containers", "project:b", 6.0, places=["c:/shop/.claude/worktrees/b"], holders=[SUITE]))
        self.pass_by(0)
        self.assertEqual([], self.told()["claims"])

    def test_a_project_raised_from_two_worktrees_is_neithers(self):
        tree = "c:/shop/.claude/worktrees"
        self.load = self.loaded(worktree=f"{tree}/a")
        for places, claims in (([f"{tree}/a", f"{tree}/b"], []), ([f"{tree}/a", "c:/shop/data"], ["project:shop"])):
            with self.subTest(places):
                self.reads(work("containers", "project:shop", 6.0, places=places, holders=[]))
                for _ in range(8):
                    self.pass_by(0)
                self.assertEqual(claims, self.told()["claims"])

    def test_a_client_never_seen_is_its_by_the_program_that_started_it(self):
        self.reads(work("containers", "container:sql", 6.0, places=[], holders=[[[50, 9], *SUITE]]))
        self.pass_by(0)
        self.assertEqual(6, self.told()["threads"])

    def test_a_pid_handed_out_again_is_not_its(self):
        self.reads(work("containers", "container:sql", 6.0, places=[], holders=[[[11, 9]]]))
        self.pass_by(0)
        self.assertEqual([], self.told()["claims"])

    def test_dockers_own_programs_are_dockers_whoever_started_them(self):
        def read(cpu):
            return tl.Reading(
                cpu * 1.5,
                {
                    10: tl.Taken("claude.exe", 1, cpu / 2, GB),
                    12: tl.Taken("com.docker.backend.exe", 2, cpu, 3 * GB)})
        self.reads(work("docker", "docker", 4.0, 3 * GB))
        for cpu in (0, 40):
            self.now += 10
            self.reading = read(cpu)
            self.load.look(self.now)
        told = self.told()
        self.assertEqual(
            (1, GB, ["claude"]),
            (told["threads"], told["memory"], [one["name"] for one in told["programs"]]))

    def test_a_build_and_the_programs_of_another_distribution_go_by_who_asked_now(self):
        self.reads(
            work("builds", "builds", 3.0, holders=[SUITE]),
            work("distribution", "distribution", 2.0, holders=[CLAUDE]))
        self.pass_by(1)
        self.assertEqual({"own": (3, GB), "containers": (3, 0), "checks": (0, 0)}, self.parts())
        self.reads(work("builds", "builds", 3.0, holders=[]), work("distribution", "distribution", 2.0, holders=[]))
        self.pass_by(1)
        self.assertEqual({"own": (2, GB), "containers": (1.5, 0), "checks": (0, 0)}, self.parts())

    def test_the_machine_is_told_over_the_same_minute(self):
        self.reads(work("system", "system", 4.0, GB), busy=20.0)
        self.pass_by(0)
        self.reads(work("antivirus", "antivirus", 2.0, GB), busy=10.0)
        self.pass_by(0)
        machine = self.told()["machine"]
        self.assertEqual((15, 7, 2 * GB), tuple(machine[key] for key in ("busy", "docker", "docker_memory")))
        self.assertEqual(
            {"system": (2, 0), "antivirus": (1, GB)},
            {one["key"]: (one["threads"], one["memory"]) for one in machine["works"]})

    def test_a_figure_with_no_containers_told_has_no_parts(self):
        self.pass_by(6)
        self.assertEqual((6, None, None), tuple(self.told()[key] for key in ("threads", "parts", "machine")))
        self.reads(work("docker", "docker", 7.0), engine=False)
        self.pass_by(6)
        self.assertEqual((6, None, 20), (self.told()["threads"], self.told()["parts"], self.told()["machine"]["busy"]))

    def test_an_engine_that_falls_silent_leaves_the_executors_figure_alone(self):
        works = (
            work("containers", "project:a", 6.0, GB, places=["c:/shop/w/a"], holders=[]),
            work("runner", "runner:shop:fix/a", 4.0, GB, repo="me/shop", branch="fix/a", pr=7),
            work("distribution", "distribution", 2.0, holders=[CLAUDE]))
        self.reads(*works)
        self.pass_by(1)
        self.assertEqual(13, self.told()["threads"])
        silent = {"busy": 20.0, "docker": 7.0, "docker_memory": 2 * GB, "engine": False, "works": ()}
        for machine in (silent, None):
            with self.subTest(machine):
                self.machine = machine
                self.pass_by(1)
                told = self.told()
                self.assertIsNone(told["parts"])
                self.assertEqual((GB, ["distribution"]), (told["memory"], told["claims"]))
        self.assertEqual(1.67, told["threads"], "one of its own, and the distribution's two for a third of the time")
        self.reads(*works)
        self.pass_by(1)
        self.assertEqual({"own": (2, GB), "containers": (3, GB), "checks": (2, GB)}, self.parts())

    def test_a_task_whose_repository_is_not_told_has_its_own_figure(self):
        def broken():
            raise OSError("no git")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.reads(work("system", "system", 4.0))
            self.load = tl.Load(
                1,
                self.path,
                None,
                lambda: self.reading,
                threads=24,
                mine=broken,
                shared=lambda at: self.machine)
            for _ in range(2):
                self.pass_by(6)
        self.assertIn("no git", said.getvalue())
        self.assertEqual(6, self.told()["threads"])

    def test_a_task_is_known_by_its_worktree_branch_and_repository(self):
        for url in ("https://github.com/me/shop.git\n", "git@github.com:me/shop\n"):
            with mock.patch.object(tl, "git", lambda *args, url=url: url):
                mine = tl.Mine.of(self.tmp, "fix/a")
            self.assertEqual(
                (machine_load.place(str(self.tmp.resolve())), "fix/a", "me/shop"),
                (mine.worktree, mine.branch, mine.repo))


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
