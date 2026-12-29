"""heavy_work.py: the machine's one lock for heavy work, over stand-ins for the sessions, the load and docker.

No case starts a container: docker is a stand-in that keeps the lines it was given.
"""

import contextlib
import ctypes
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import dispatch_run
import hang_watch
import heavy_work as hw

EASY = {"use": 60, "queue": 5, "start": 0.06}
FULL = {"use": 100, "queue": 137, "start": 0.4}
RESULTS = {
    "one": "C:/w/one/artifacts/dispatch/20261224-084938/L1.json",
    "two": "C:/w/two/artifacts/dispatch/20261224-090000/E2.json"}
# The owner's own stacks, which stand beside whatever a case raises.
OWNERS = ("blueprint-backend", "ci-runner", "harness-heavy")


class Machine(unittest.TestCase):
    """Two executors' sessions and one attended, each a `claude` process over the shell its helper runs in."""

    SESSIONS = {"one": 100, "two": 200, "attended": 300}

    def setUp(self):
        held = tempfile.TemporaryDirectory(prefix="heavy-")
        self.addCleanup(held.cleanup)
        self.home, self.load, self.downs, self.code = Path(held.name).resolve() / "heavy-work", EASY, [], 0
        self.stacks, self.clock, self.on_sleep = set(OWNERS), 0.0, []
        # The project each image was built for, and what a prune of them exits with.
        self.images, self.prunes, self.prune_code = set(OWNERS), [], 0
        self.procs, self.births = {1: hang_watch.Proc(1, 0, 1.0, 0, "explorer.exe")}, {}
        for pid in self.SESSIONS.values():
            self.live(pid)
        for patch in (
            mock.patch.object(hw, "HOME", self.home),
            mock.patch.object(hw, "machine", lambda: {"at": hw.stamp(), **self.load}),
            mock.patch.object(hw, "alive", lambda pid: pid in self.procs),
            mock.patch.object(hang_watch, "processes", lambda: dict(self.procs)),
            mock.patch.object(hang_watch, "birth", lambda pid: self.births.get(pid)),
            mock.patch.object(hw, "main_checkout", lambda root: Path("C:/dev/blueprint-admin")),
            mock.patch.object(hw, "path_which", lambda name: f"/bin/{name}"),
            mock.patch.object(hw, "run_bounded", self.docker),
            mock.patch.object(hw, "CLOCK", lambda: self.clock),
            mock.patch.object(hw, "SLEEP", self.sleep),
            mock.patch.dict(os.environ)
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.as_session("one")

    def live(self, pid, started=None):
        """A `claude` with the shell and the helper under it, the helper's pid this process's for its own session."""
        started = float(pid) if started is None else started
        self.procs[pid] = hang_watch.Proc(pid, 1, started, 0, "claude.exe")
        self.procs[pid + 1] = hang_watch.Proc(pid + 1, pid, started + 5, 0, "bash.exe")
        self.procs[pid + 2] = hang_watch.Proc(pid + 2, pid + 1, started + 5, 0, "python.exe")

    def as_session(self, name):
        pid = mock.patch.object(hw.os, "getpid", lambda: self.SESSIONS[name] + 2)
        pid.start()
        self.addCleanup(pid.stop)
        os.environ.pop(hw.RESULT_ENV, None)
        if name in RESULTS:
            os.environ[hw.RESULT_ENV] = RESULTS[name]

    def dies(self, name):
        for pid in range(self.SESSIONS[name], self.SESSIONS[name] + 3):
            del self.procs[pid]

    def docker(self, argv, cwd, timeout, env):
        if argv[1] == "image":
            self.prunes.append((argv, str(cwd), env))
            if not self.prune_code:
                self.images.discard(argv[-1].partition("project=")[2])
            return self.prune_code, b"", b"a prune operation is already running\n" if self.prune_code else b""
        self.downs.append((argv, str(cwd), env))
        if not self.code:
            self.stacks.discard(argv[argv.index("-p") + 1])
        return self.code, b"", b"Cannot connect to the Docker daemon\n" if self.code else b""

    def sleep(self, seconds):
        self.clock += seconds
        if self.on_sleep:
            self.on_sleep.pop(0)()

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = hw.main(list(argv))
        return code, out.getvalue().strip()

    def holder(self):
        return json.loads((self.home / "state.json").read_text(encoding="utf-8"))["holder"]

    def raised(self):
        """The project the session raised its stack as, by the name the lock gave it."""
        code, said = self.cli("take", "stack")
        self.assertEqual(0, code, said)
        project = re.search(r"docker compose -p (\S+)`", said)[1]
        self.stacks.add(project)
        self.images.add(project)
        return project

    def down_of(self, project):
        return ["/bin/docker", "compose", "-p", project, "down", "--volumes", "--remove-orphans"]

    def prune_of(self, project):
        return [
            "/bin/docker",
            "image",
            "prune",
            "--all",
            "--force",
            "--filter",
            f"label=com.docker.compose.project={project}"]


class TheReading(unittest.TestCase):
    """What `_sampled` makes of the counters, over a stand-in for the two libraries it calls."""

    BUSY, QUEUE = r"\Processor(_Total)\% Processor Time", r"\System\Processor Queue Length"

    def setUp(self):
        self.missing, self.values, self.idle = None, {self.BUSY: 99, self.QUEUE: 112}, 56
        self.names, self.collected, self.open, self.ticks = {}, {}, set(), 0
        pdh = mock.Mock()
        pdh.PdhOpenQueryW.side_effect = self.opens
        pdh.PdhAddEnglishCounterW.side_effect = self.adds
        pdh.PdhCollectQueryData.side_effect = self.collects
        pdh.PdhGetFormattedCounterValue.side_effect = self.reads
        pdh.PdhCloseQuery.side_effect = lambda query: self.open.remove(query.value)
        kernel = mock.Mock()
        kernel.GetSystemTimes.side_effect = self.times
        for patch in (
            mock.patch.object(ctypes, "WinDLL", {"pdh": pdh, "kernel32": kernel}.get, create=True),
            mock.patch.object(hw, "git_bash", lambda: "C:/Git/bin/bash.exe"),
            mock.patch.object(hw, "run_bounded", lambda *_: (0, b"", b"")),
            mock.patch.object(hw, "SAMPLE_PAUSE", 0)
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def opens(self, source, data, query):
        query._obj.value = len(self.collected) + 1
        self.open.add(query._obj.value)
        self.collected[query._obj.value] = 0
        return 0

    def adds(self, query, name, data, counter):
        if name == self.missing:
            return 0xC0000BB8 - (1 << 32)
        self.names[query.value] = name
        counter._obj.value = query.value
        return 0

    def collects(self, query):
        self.collected[query.value] += 1
        return 0

    def reads(self, counter, form, kind, value):
        name = self.names[counter.value]
        # A share of time is between two collections, and one alone has none.
        if self.values[name] is None or name == self.BUSY and self.collected[counter.value] != 2:
            return 0xC0000BC6 - (1 << 32)
        value._obj.large = self.values[name]
        return 0

    def times(self, *times):
        """Of each 100 ticks the processors were idle for `idle`, which the system's time holds."""
        for each, share in zip(times, (self.idle, 80, 20)):
            each._obj.dwLowDateTime = self.ticks * share
        self.ticks += 1
        return 1

    def test_the_use_is_the_counters_over_the_whole_reading(self):
        self.assertEqual({"use": 99, "queue": 112, "start": mock.ANY}, hw._sampled())
        self.assertEqual(set(), self.open)

    def test_without_the_counter_the_use_is_get_system_times_and_the_reading_says_so(self):
        for missing, values, code in ((self.BUSY, {}, "0xc0000bb8"), (None, {self.BUSY: None}, "0xc0000bc6")):
            with self.subTest(code=code):
                self.missing, self.values = missing, {**self.values, **values}
                self.assertEqual(
                    {
                        "use": 44,
                        "queue": 112,
                        "start": mock.ANY,
                        "fallback": f"the processor's counters could not be read: PDH error {code}"},
                    hw._sampled())
                self.assertEqual(set(), self.open)

    def test_without_the_queue_there_is_no_reading(self):
        self.missing = self.QUEUE
        with self.assertRaisesRegex(OSError, "0xc0000bb8"):
            hw._sampled()
        self.assertEqual(set(), self.open)


class TheLock(Machine):
    def test_a_second_stack_waits_for_the_first_and_says_so_in_status(self):
        first = self.raised()
        self.as_session("two")
        seen = []

        def freed():
            seen.extend(hw.lines())
            self.as_session("one")
            self.assertEqual(0, self.cli("release")[0])
            self.as_session("two")
        self.on_sleep = [lambda: self.assertEqual(first, self.holder()["project"]), freed]
        second = self.raised()
        self.assertNotEqual(first, second)
        self.assertEqual(60, self.clock)
        self.assertEqual("blueprint-admin 20261224-090000 E2", self.holder()["who"])
        self.assertRegex(
            seen[0],
            rf"^heavy work: a whole stack, {first}, held by blueprint-admin 20261224-084938 L1 "
            r"since \S+, counted as 2 more seats$")
        self.assertRegex(
            seen[1],
            r"^heavy work: blueprint-admin 20261224-090000 E2 waits since \S+: a whole stack is "
            r"held by blueprint-admin 20261224-084938 L1 since ")
        # It waits no more.
        self.assertEqual(1, len(hw.lines()))

    def test_a_queue_past_its_limit_counts_with_a_second_sign_or_far_past_it_alone(self):
        self.assertLess(hw.START_SLOW, hw.START_LIMIT)
        self.assertLess(hw.QUEUE_LIMIT, hw.QUEUE_ALONE)
        for read, queue, limit in (
            ({}, 120, None),
            ({}, hw.QUEUE_ALONE, None),
            ({}, hw.QUEUE_ALONE + 1, hw.QUEUE_ALONE),
            ({"start": hw.START_SLOW, "use": hw.USE_FULL}, 120, None),
            ({"start": hw.START_SLOW + 0.01}, 120, hw.QUEUE_LIMIT),
            ({"use": hw.USE_FULL + 1}, 120, hw.QUEUE_LIMIT),
            ({"start": hw.START_SLOW + 0.01, "use": 100}, hw.QUEUE_LIMIT, None)
        ):
            with self.subTest(read=read, queue=queue):
                self.assertEqual(
                    limit and f"the machine is overloaded: {queue} threads wait for the processor, over "
                              f"{limit}",
                    hw.overload({**EASY, **read, "queue": queue}))
        # A start past its own limit counts whatever waits, and each value past its limit is named.
        self.assertEqual(
            "the machine is overloaded: a process takes 0.40 s to start, over 0.3",
            hw.overload({**EASY, "start": 0.4}))
        self.assertEqual(
            "the machine is overloaded: 137 threads wait for the processor, over 100 and a process takes "
            "0.40 s to start, over 0.3",
            hw.overload(FULL))

    def test_none_starts_past_the_load_limits_and_the_wait_has_a_limit(self):
        for self.load in ({**EASY, "queue": 137, "use": 100}, {**EASY, "queue": 301}, {**EASY, "start": 0.4}):
            with self.subTest(load=self.load):
                self.clock = 0.0
                self.on_sleep = [lambda: self.assertIn("waits since", hw.lines()[0])]
                code, said = self.cli("take", "stack")
                self.assertEqual(3, code)
                self.assertIn("waits: the machine is overloaded: ", said)
                self.assertIn("not taken: 60 minutes passed", said)
                self.assertEqual(hw.WAIT_LIMIT, self.clock)
                self.assertIsNone(self.holder())
                self.assertEqual([], hw.lines())

    def test_a_lock_freed_as_it_is_looked_at_is_not_taken_with_the_load_unread(self):
        self.raised()
        self.as_session("two")
        self.load = FULL

        def freed_meanwhile(holder):
            hw._end(holder)
            return False
        with mock.patch.object(hw, "_dead", freed_meanwhile):
            holder, why = hw._try(hw._session(), "stack", "two")
        self.assertIsNone(holder)
        self.assertIn("the machine is overloaded", why)
        self.assertIsNone(self.holder())

    def test_it_starts_once_the_load_has_passed_and_where_no_load_can_be_read(self):
        self.load = FULL
        self.on_sleep = [lambda: setattr(self, "load", EASY)]
        self.raised()
        self.assertEqual(30, self.clock)
        self.cli("release")
        self.load = {"why": "only Windows is read"}
        self.assertEqual((0, "taken: a load run"), self.cli("take", "load"))

    def test_the_session_that_holds_it_is_given_the_same_project_again_and_a_load_run_may_add_a_stack(self):
        self.assertEqual((0, "taken: a load run"), self.cli("take", "load"))
        self.assertIsNone(self.holder()["project"])
        project = self.raised()
        self.assertEqual(project, self.raised())
        self.assertEqual(0.0, self.clock)

    def test_only_its_own_session_releases_it(self):
        self.raised()
        self.as_session("two")
        code, said = self.cli("release")
        self.assertEqual(2, code)
        self.assertIn("not this session's", said)
        self.assertEqual([], self.downs)

    def test_a_command_no_session_runs_takes_nothing(self):
        with mock.patch.object(hw.os, "getpid", lambda: 1):
            code, said = self.cli("take", "stack")
        self.assertEqual(2, code)
        self.assertIn("no Claude Code session", said)

    def test_a_state_file_nobody_can_read_is_no_free_lock(self):
        self.home.mkdir()
        shaped = {
            "id": "a",
            "kind": "stack",
            "who": "w",
            "since": "s",
            "pid": 1,
            "started": 1.0,
            "project": None,
            "result": None}
        for text in (
            "{",
            '{"holder": {"id": "a"}, "waiting": {}}',
            json.dumps({"holder": {**shaped, "pid": "1"}}),
            json.dumps({"holder": {**shaped, "started": None}}),
            json.dumps({"holder": {**shaped, "kind": []}})
        ):
            (self.home / "state.json").write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertEqual(2, self.cli("take", "stack")[0])
                self.assertEqual(0, hw.seats())
                self.assertIn("who holds the lock is unknown", hw.lines()[0])

    def test_it_counts_as_seats_only_while_its_session_lives(self):
        self.assertEqual(0, hw.seats())
        self.raised()
        self.assertEqual(hw.SEATS, hw.seats())
        self.dies("one")
        self.assertEqual(0, hw.seats())


class TheLockBesideASession(Machine):
    """`beside`: a run of the suites holds the lock as its own process, and goes on without it rather than wait."""

    def test_it_holds_the_lock_while_the_block_runs_and_frees_it_after_a_failure_too(self):
        with self.assertRaises(KeyError), hw.beside("the suites") as why:
            self.assertIsNone(why)
            self.assertEqual(hw.SEATS, hw.seats())
            self.assertRegex(
                hw.lines()[0],
                "^heavy work: a load run, held by blueprint-admin 20261224-084938 L1, "
                "the suites since ")
            raise KeyError
        self.assertIsNone(self.holder())
        self.assertEqual([], self.downs)

    def test_a_lock_held_elsewhere_or_a_loaded_machine_is_said_at_once_and_left_as_it_is(self):
        project = self.raised()
        self.as_session("two")
        with hw.beside("the suites") as why:
            self.assertIn("a whole stack is held by blueprint-admin 20261224-084938 L1", why)
        self.assertEqual(project, self.holder()["project"])
        self.as_session("one")
        self.cli("release")
        self.load = FULL
        with hw.beside("the suites") as why:
            self.assertIn("the machine is overloaded", why)
            self.assertIsNone(self.holder())
        self.assertEqual(0.0, self.clock)

    def test_the_lock_its_own_session_holds_stands_for_it_and_outlives_it(self):
        project = self.raised()
        with hw.beside("the suites") as why:
            self.assertIsNone(why)
        self.assertEqual(project, self.holder()["project"])
        self.assertEqual([], self.downs)

    def test_a_run_no_session_started_holds_it_until_its_process_ends(self):
        self.procs[900] = hang_watch.Proc(900, 1, 900.0, 0, "python.exe")
        with mock.patch.object(hw.os, "getpid", lambda: 900), hw.beside("the suites") as why:
            self.assertIsNone(why)
            del self.procs[900]
            self.assertEqual(0, hw.seats())

    def test_a_process_or_a_state_nobody_can_read_is_why_not(self):
        with mock.patch.object(hang_watch, "processes", dict), hw.beside("the suites") as why:
            self.assertIn("this process cannot be read", why)
        self.home.mkdir(exist_ok=True)
        (self.home / "state.json").write_text("{", encoding="utf-8")
        with hw.beside("the suites") as why:
            self.assertIn("who holds the lock is unknown", why)


class TheStack(Machine):
    """A stack goes by the name the lock gave it, and no other stack is ever touched."""

    def test_a_release_takes_down_its_own_project_and_no_other(self):
        project = self.raised()
        with mock.patch.dict(os.environ, {"COMPOSE_FILE": "/owner/compose.yml", "COMPOSE_PROJECT_NAME": OWNERS[0]}):
            self.assertEqual(0, self.cli("release")[0])
        (argv, cwd, env), = self.downs
        self.assertEqual(self.down_of(project), argv)
        # No Compose file of anyone's is read: neither one named to it nor one above where it runs.
        self.assertFalse([name for name in env if name.startswith("COMPOSE_")])
        self.assertEqual(self.home.anchor, cwd)
        self.assertEqual(set(OWNERS), self.stacks)

    def test_the_images_a_stack_built_go_with_it_and_no_other_does(self):
        project = self.raised()
        code, said = self.cli("release")
        self.assertEqual(0, code)
        self.assertTrue(said.endswith(f"{project} taken down"), said)
        self.assertEqual([self.prune_of(project)], [argv for argv, *_ in self.prunes])
        self.assertEqual(set(OWNERS), self.images)

    def test_images_that_would_not_go_are_said_and_keep_no_lock(self):
        self.raised()
        self.prune_code = 1
        code, said = self.cli("release")
        self.assertEqual(0, code)
        self.assertIn("taken down, but its images were not removed: a prune operation is already running", said)
        self.assertIsNone(self.holder())

    def test_a_prune_that_hangs_keeps_no_lock(self):
        self.raised()

        def hangs(argv, *rest):
            if argv[1] == "image":
                raise subprocess.TimeoutExpired("docker", 300)
            return self.docker(argv, *rest)
        with mock.patch.object(hw, "run_bounded", hangs):
            code, said = self.cli("release")
        self.assertEqual(0, code)
        self.assertIn("its images were not removed: ", said)
        self.assertIsNone(self.holder())

    def test_the_next_take_says_the_images_a_dead_session_left(self):
        left = self.raised()
        self.dies("one")
        self.as_session("two")
        self.prune_code = 1
        code, said = self.cli("take", "stack")
        self.assertEqual(0, code)
        self.assertIn(f"{left} taken down, but its images were not removed", said)

    def test_one_left_by_a_session_that_died_is_taken_down_before_the_next_is_raised(self):
        left = self.raised()
        self.dies("one")
        self.as_session("two")
        self.assertIn("whose session has ended", hw.lines()[0])
        mine = self.raised()
        self.assertEqual([self.down_of(left)], [argv for argv, *_ in self.downs])
        self.assertEqual({*OWNERS, mine}, self.stacks)

    def test_a_pid_handed_to_another_process_is_a_session_that_died(self):
        left = self.raised()
        self.dies("one")
        self.live(self.SESSIONS["one"], started=9000.0)
        self.assertIn(f"{left} taken down", hw.sweep())
        self.assertIsNone(hw.sweep())

    def test_a_clock_that_steps_takes_no_live_session_for_a_dead_one(self):
        pid = self.SESSIONS["one"]
        self.births[pid] = "boot 7"
        project = self.raised()
        # `ps` gives an age, so every start moves with the clock.
        self.live(pid, started=pid + 3600.0)
        self.assertIsNone(hw.sweep())
        self.assertEqual(project, self.raised())
        self.births.clear()
        self.assertIsNone(hw.sweep())
        self.assertEqual([], self.downs)

    def test_a_birth_that_differs_is_another_process_however_near_its_start(self):
        self.births[self.SESSIONS["one"]] = "boot 7"
        left = self.raised()
        self.births[self.SESSIONS["one"]] = "boot 8"
        self.assertIn(f"{left} taken down", hw.sweep())

    def test_a_live_session_that_cannot_be_read_keeps_its_stack(self):
        self.raised()
        with mock.patch.object(hang_watch, "processes", dict):
            self.assertIsNone(hw.sweep())
        self.assertEqual([], self.downs)

    def test_the_end_of_an_executors_session_takes_down_its_own_and_not_anothers(self):
        project = self.raised()
        self.assertIsNone(hw.ended(RESULTS["two"]))
        self.assertIsNone(hw.ended(None))
        self.assertEqual([], self.downs)
        self.assertIn(f"{project} taken down", hw.ended(RESULTS["one"]))
        self.assertIsNone(self.holder())

    def test_a_stack_that_would_not_go_down_keeps_the_lock_and_the_next_waits(self):
        left = self.raised()
        self.dies("one")
        self.as_session("two")
        self.code = 1
        self.on_sleep = [lambda: setattr(self, "code", 0)]
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.assertIn("taken: ", hw.take("stack"))
        self.assertIn(f"waits: {left} was not taken down: Cannot connect to the Docker daemon", out.getvalue())
        self.assertEqual(2, len(self.downs))
        # The first try left the stack standing, so its images stayed too.
        self.assertEqual([self.prune_of(left)], [argv for argv, *_ in self.prunes])

    def test_a_name_the_lock_never_gave_is_never_taken_down(self):
        self.raised()
        for name in (*OWNERS, "harness-heavy-0123456789ab-x", "-harness-heavy-0123456789ab", ""):
            kept = {"holder": {**self.holder(), "project": name}, "waiting": {}}
            (self.home / "state.json").write_text(json.dumps(kept), encoding="utf-8")
            with self.subTest(name=name):
                code, said = self.cli("release")
                self.assertEqual(2, code)
                self.assertIn("is no project name this lock gave", said)
        self.assertEqual([], self.downs + self.prunes)

    def test_a_docker_that_hangs_is_a_refusal(self):
        self.raised()
        with mock.patch.object(hw, "run_bounded", side_effect=subprocess.TimeoutExpired("docker", 300)):
            self.assertEqual(2, self.cli("release")[0])
        self.assertIsNotNone(self.holder())


class TheDispatcher(Machine):
    def test_a_night_of_its_own_counts_the_seats_and_a_conducted_one_leaves_them_to_the_pool(self):
        self.assertEqual(4, dispatch_run.shared_pairs({"pairs": 4}))
        self.raised()
        for state, pairs in (
            ({"pairs": 4}, 2),
            ({"pairs": 1}, 1),
            ({"pairs": 4, "conducted": True}, 4),
            ({"pairs": None}, None)
        ):
            with self.subTest(state=state):
                self.assertEqual(pairs, dispatch_run.shared_pairs(state))

    def test_a_take_down_that_fails_is_said_and_stops_nothing(self):
        self.raised()
        self.code = 1
        with contextlib.redirect_stderr(io.StringIO()) as err:
            dispatch_run._end_heavy(lambda work: work.ended(RESULTS["one"]))
        self.assertIn("was not taken down", err.getvalue())

    def test_a_wait_for_the_lock_is_a_named_wait_and_no_hang(self):
        self.assertTrue(hang_watch.NAMED_WAITS.search("py -3.14 .claude/scripts/heavy_work.py take stack"))
        self.assertFalse(hang_watch.NAMED_WAITS.search("py -3.14 .claude/scripts/heavy_work.py status"))


if __name__ == "__main__":
    unittest.main()
