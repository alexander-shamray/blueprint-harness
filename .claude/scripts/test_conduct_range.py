"""`conduct_board.py` as time passes: the range a run moves its executors in, what stands, and a night that sleeps.

Apart from test_conduct_board.py, whose workspace it uses, as test_conduct_approvals.py is.
"""

import json
import os
import shutil
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import conduct_board as cb
import dispatch_run as dr
import heavy_work
# A class with cases of its own is named through the module: `unittest` would run one imported by name here too.
import test_conduct_board as board
from test_conduct_board import ADMIN, BACKEND, EASY, FRONTEND, HARNESS, Workspace, step


class Later(Workspace):
    """A clock a case moves on by minutes."""

    def setUp(self):
        super().setUp()
        self.skew, clock = 0, cb.now
        patch = mock.patch.object(cb, "now", lambda: clock() + timedelta(minutes=self.skew))
        patch.start()
        self.addCleanup(patch.stop)


class TheRange(Later):
    """Between the owner's two ends the run moves its own number, by the readings since its last move."""

    dispatched, surveyed, ceiling = board.ThePool.dispatched, board.ThePool.surveyed, board.ThePool.ceiling
    ROOMY, FULL = {"use": 40, "queue": 3, "start": 0.06}, {"use": 95, "queue": 40, "start": 0.09}
    OVER = {"use": 100, "queue": 137, "start": 0.4}
    NIGHTS = {"s1": BACKEND, "s2": ADMIN}

    def opened(self, pairs="2-4", mode="speed", ready=6):
        """Two nights running, each with ready rows of its own beside what it runs."""
        self.start(4, "--mode", mode)
        self.planned(*(step(sid, repo) for sid, repo in self.NIGHTS.items()))
        self.wake()
        low = int(pairs.split("-")[0])
        cb.save(self.run_dir, "state.json", {**cb.load(self.run_dir, "state.json"), "pairs": low})
        self.main("pairs", pairs, "--by", "terminal", "--run", self.run_name)
        for repo in self.NIGHTS.values():
            if ready:
                self.surveyed(repo, *range(1, ready + 1))
        self.live = {"s1": 1, "s2": 1}
        self.nights = {sid: self.dispatched(sid, repo, 1, running=1) for sid, repo in self.NIGHTS.items()}

    def number(self):
        return cb.load(self.run_dir, "state.json")["pairs"]

    def moves(self):
        return [(each["from"], each["to"]) for each in cb.load(self.run_dir, "state.json").get("pairs_moved", [])]

    def passes(self, *loads, fill=True):
        """A pass of the listener every two minutes on each reading; with `fill`, each night then runs all it may."""
        for load in loads:
            self.skew += 2
            self.load = load
            cb.rebalance(self.run_dir)
            if fill and "why" not in load and not cb.overload(load):
                self.live = {sid: max(self.live[sid], self.ceiling(path)) for sid, path in self.nights.items()}
            for sid, repo in self.NIGHTS.items():
                self.dispatched(sid, repo, self.ceiling(self.nights[sid]), running=self.live[sid])

    def test_with_room_it_climbs_to_the_upper_end_one_at_a_time_and_no_further(self):
        self.opened()
        # Long enough for a third move, with ready rows left for it.
        self.passes(*[self.ROOMY] * 16)
        self.assertEqual(([(2, 3), (3, 4)], 4), (self.moves(), self.number()))
        self.assertEqual(4, sum(self.live.values()))

    def test_a_machine_at_work_with_no_room_or_a_seat_short_of_full_climbs_nowhere(self):
        self.opened()
        self.passes(*[self.FULL] * 8)
        self.assertEqual([], self.moves())
        # Two of four at work: what it reads says nothing of the machine under all four.
        self.main("pairs", "4-6", "--by", "terminal", "--run", self.run_name)
        self.passes(*[self.ROOMY] * 8, fill=False)
        self.assertEqual([], self.moves())

    def test_with_nothing_ready_that_could_start_no_seat_is_added(self):
        self.opened(ready=0)
        self.passes(*[self.ROOMY] * 10)
        self.assertEqual([], self.moves())

    def test_groups_a_running_night_holds_for_want_of_a_seat_are_work_for_one(self):
        self.opened()
        entries, steps = cb.load(self.run_dir, "children.json"), cb.plan(self.run_dir)
        self.assertEqual([], cb.candidates(self.run_dir, steps, entries, {}))
        self.assertEqual(6, cb.takers(self.run_dir, steps, entries, []))

    def test_one_slow_process_start_does_not_begin_the_wait_again(self):
        self.opened()
        self.passes(self.ROOMY, self.ROOMY, {**self.ROOMY, "start": 0.25}, self.ROOMY)
        self.assertEqual([(2, 3)], self.moves())

    def test_speed_climbs_sooner_than_economy(self):
        took = {}
        self.opened(mode="economy")
        for mode in ("economy", "speed"):
            self.main("mode", mode, "--by", "terminal", "--run", self.run_name)
            cb.save(self.run_dir, "readings.json", [])
            began, moved = self.skew, len(self.moves())
            while len(self.moves()) == moved and self.skew < began + 60:
                self.passes(self.ROOMY)
            took[mode] = self.skew - began
        self.assertEqual({"economy": 12, "speed": 8}, took)

    def test_one_reading_past_a_limit_starts_nothing_and_lowers_no_night_and_a_second_in_a_row_does(self):
        self.opened("4")
        numbers = lambda: [self.ceiling(path) for path in self.nights.values()]  # noqa: E731
        self.passes(self.ROOMY)
        before = numbers()
        self.assertGreater(max(before), 1)
        # Under the owner's number again, so a pass within the limits would raise a night.
        self.main("pairs", "8", "--by", "terminal", "--run", self.run_name)
        for _ in range(2):
            self.passes(self.OVER, fill=False)
            self.assertEqual(before, numbers())
            kept = cb.load(self.run_dir, "state.json")["machine"]
            self.assertIn("overloaded in this one reading", cb.machine_line(kept))
            # A second pass by the same reading is no second reading.
            with mock.patch.object(cb, "FRESH", 120):
                cb.rebalance(self.run_dir)
            self.assertEqual(before, numbers())
            # One between that is within the limits, or that fails, begins the count again.
            self.passes({"why": "no counter"}, fill=False)
            before = numbers()
        self.passes(self.OVER, self.OVER, fill=False)
        self.assertEqual([1, 1], numbers())
        self.assertIn("nothing more is started", cb.machine_line(cb.load(self.run_dir, "state.json")["machine"]))

    def test_githubs_limit_lowers_the_nights_at_once_beside_a_first_reading_past_one(self):
        self.opened("4")
        self.passes(self.ROOMY)
        self.assertGreater(max(self.ceiling(path) for path in self.nights.values()), 1)
        with mock.patch.object(cb.gh_limit, "held", lambda: "GitHub's hourly limit is nearly spent"):
            self.passes(self.OVER, fill=False)
        self.assertEqual([1, 1], [self.ceiling(path) for path in self.nights.values()])

    @unittest.skipUnless(hasattr(heavy_work, "queue_limit"), "the rendered heavy_work.py is a sync behind")
    def test_a_queue_past_its_limit_with_no_second_sign_holds_nothing_and_is_marked_by_the_higher_one(self):
        calm = {"use": 71, "queue": 120, "start": 0.17}
        for read, limit, mark in (
            (calm, heavy_work.QUEUE_ALONE, "wait"),
            ({**calm, "start": 0.25}, heavy_work.QUEUE_LIMIT, "bad"),
            ({**calm, "queue": 301}, heavy_work.QUEUE_ALONE, "bad")
        ):
            with self.subTest(read=read):
                facts = cb.machine_facts({"machine": read})
                self.assertEqual((limit, mark), (facts["limits"]["queue"], facts["marks"]["queue"]))
                self.assertEqual(mark == "bad", bool(cb.overload(read)))
        self.opened("4")
        self.passes(self.ROOMY)
        before = [self.ceiling(path) for path in self.nights.values()]
        self.passes(*[calm] * 4, fill=False)
        self.assertEqual(before, [self.ceiling(path) for path in self.nights.values()])
        self.assertNotIn("overloaded", (self.run_dir / "journal.md").read_text(encoding="utf-8"))

    def test_an_overload_takes_one_seat_sooner_than_room_gives_one_and_stops_no_executor(self):
        self.opened("1-4")
        cb.save(self.run_dir, "state.json", {**cb.load(self.run_dir, "state.json"), "pairs": 4})
        self.live = {"s1": 2, "s2": 2}
        self.passes(self.FULL, self.OVER, fill=False)
        self.assertEqual([], self.moves())
        self.passes(self.OVER, self.OVER)
        self.assertEqual([(4, 3)], self.moves())
        self.assertLess(cb.FALL, min(cb.CLIMB.values()))
        # Four still run, so the fall has not taken hold, and none follows it.
        self.passes(*[self.OVER] * 6)
        self.assertEqual([(4, 3)], self.moves())
        self.assertEqual(4, sum(cb._live(cb.load_state(path.parent)) for path in self.nights.values()))
        self.assertFalse(any((path.parent / "STOP").exists() for path in self.nights.values()))
        self.live["s1"] = 1
        self.passes(self.OVER, self.OVER)
        self.assertEqual([(4, 3), (3, 2)], self.moves())

    def facts(self):
        return cb.pool_facts(self.run_dir)

    def test_the_viewers_facts_are_what_status_prints_for_a_range_and_a_fixed_number(self):
        self.opened("2-4")
        self.passes(*[self.ROOMY] * 5)
        for pairs, spelled in (("2-4", "3 of 2-4"), ("3", "3")):
            with self.subTest(pairs=pairs):
                self.main("pairs", pairs, "--by", "telegram", "--run", self.run_name)
                facts, said = self.facts(), self.main("status", "--run", self.run_name)[1].splitlines()
                self.assertEqual(f"pairs {spelled}, free {facts['free']}", said[1])
                self.assertEqual((3, cb.pairs_range(pairs)), (facts["limit"], tuple(facts["range"])))
                self.assertEqual(
                    "idle: none" if not facts["idle"] else f"idle {sum(p['seats'] for p in facts['idle'])}",
                    said[2].partition(": ")[0] if facts["idle"] else said[2])
                for part in facts["idle"]:
                    for why in part["why"]:
                        self.assertIn(why["text"], said[2])

    def test_a_move_of_the_runs_and_one_of_the_owners_stand_in_the_order_they_came(self):
        self.opened("2-4")
        self.passes(*[self.ROOMY] * 5)
        self.main("pairs", "2-3", "--by", "telegram", "--run", self.run_name)
        self.passes(*[self.OVER] * 4)
        self.assertEqual(
            [("terminal", 4, "2-4"), ("room", 2, 3), ("telegram", "2-4", "2-3"), ("overload", 3, 2)],
            [(each["kind"], each["from"], each["to"]) for each in self.facts()["moves"]])
        # A day on, the last is told still, and those before it are not.
        self.skew += 25 * 60
        self.assertEqual(["overload"], [each["kind"] for each in self.facts()["moves"]])
        state = cb.load(self.run_dir, "state.json")
        cb.save(self.run_dir, "state.json", {**state, "machine": {"at": cb.stamp(), "why": "no counter"}, "pairs": 3})
        self.passes(*[{"why": "no counter"}] * 4)
        self.assertEqual("unread", self.facts()["moves"][-1]["kind"])
        self.assertTrue(self.facts()["kept"])

    def test_more_at_work_than_a_lowered_number_are_counted_whole(self):
        self.opened("1-4")
        self.live = {"s1": 2, "s2": 2}
        for sid, repo in self.NIGHTS.items():
            self.dispatched(sid, repo, 2, running=2)
        self.main("pairs", "3", "--by", "terminal", "--run", self.run_name)
        facts = self.facts()
        self.assertEqual((4, 3, -1, []), tuple(facts[key] for key in ("working", "limit", "free", "idle")))

    def test_the_days_counts_are_kept_once_for_equal_ones_and_for_a_day(self):
        self.opened("2-4", ready=0)
        # A fixed number is counted too, and equal counts ten minutes apart are one record each.
        self.passes(*[self.FULL] * 10)
        # The first is of the wake before the number was lowered.
        _, *day = cb.load(self.run_dir, "day.json", list)
        self.assertIn(len(day), (2, 3))
        self.assertEqual({(2, 2)}, {(each["limit"], each["working"]) for each in day})
        self.live["s1"] = 0
        self.passes(self.FULL, fill=False)
        self.passes(self.FULL, fill=False)
        self.assertEqual(1, cb.load(self.run_dir, "day.json", list)[-1]["working"])
        facts = self.facts()
        # A run of an hour has no whole day to tell of.
        self.assertIsNone(facts["idled"])
        self.assertIn(cb.load(self.run_dir, "day.json", list)[-1]["why"], cb.IDLE_KINDS)
        self.skew += 25 * 60
        self.assertIsNone(self.facts()["idled"])
        self.passes(self.FULL)
        self.assertEqual(1, len(cb.load(self.run_dir, "day.json", list)))

    def test_the_seats_heavy_work_holds_are_not_counted_as_idle(self):
        self.opened("2", ready=0)
        self.live["s1"] = 0
        kept = lambda: [cb.load(self.run_dir, "day.json", list)[-1][key] for key in ("limit", "working", "why")]  # noqa: E731
        with mock.patch.object(heavy_work, "seats", return_value=1):
            self.passes(self.FULL, self.FULL, fill=False)
            self.assertEqual([1, 1, None], kept())
        self.passes(self.FULL, fill=False)
        self.assertEqual([2, 1], kept()[:2])
        self.assertIn(kept()[2], cb.IDLE_KINDS)

    def test_a_whole_days_counts_say_how_long_an_executor_stood_idle_and_what_for_the_longest(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def counted(*idle, every=10, until=24 * 60, **left_out):
            """The counts of a day, three of three at work but in each (from, to, why) of `idle`, in minutes."""
            return [{
                "at": (start + timedelta(minutes=at)).isoformat(),
                "limit": 3,
                "working": 2 if why else 3,
                **({} if left_out and why else {"why": why})}
                    for at in range(0, until + 1, every)
                    for why in [next((why for low, high, why in idle if low <= at < high), None)]]
        spells = (0, 60, "overload"), (100, 160, "nothing"), (200, 230, "overload")
        self.assertEqual({"minutes": 150, "why": "overload"}, cb.day_idled(counted(*spells)))
        self.assertEqual({"minutes": 0, "why": None}, cb.day_idled(counted()))
        # Counts of before the reason was kept.
        self.assertEqual({"minutes": 150, "why": None}, cb.day_idled(counted(*spells, unsaid=True)))
        for part in (counted(until=20 * 60), counted()[:50] + counted()[54:], counted()[-1:]):
            self.assertIsNone(cb.day_idled(part))

    def test_the_facts_write_nothing(self):
        self.opened()
        self.passes(self.ROOMY)
        files = lambda: {path: path.read_bytes() for path in self.parent.rglob("*") if path.is_file()}  # noqa: E731
        before = files()
        self.facts()
        self.assertEqual(before, files())

    def test_the_fall_ends_at_the_lower_end(self):
        self.opened("2-4")
        self.passes(*[self.OVER] * 8)
        self.assertEqual(([], 2), (self.moves(), self.number()))

    def test_a_reading_that_hovers_at_a_limit_swings_nothing(self):
        past = {"over": {**self.ROOMY, "start": 0.31}, "under": {**self.ROOMY, "start": 0.29}}
        room = {"over": {**self.ROOMY, "use": 61}, "under": {**self.ROOMY, "use": 59}}
        self.opened("1-4")
        for name, sides in (("the overload's", past), ("the room's", room)):
            with self.subTest(limit=name):
                cb.save(self.run_dir, "state.json", {**cb.load(self.run_dir, "state.json"), "pairs": 2})
                cb.save(self.run_dir, "readings.json", [])
                self.passes(*[sides["over"], sides["under"]] * 8, fill=False)
                self.assertEqual([], self.moves())

    def test_a_machine_that_gives_no_reading_keeps_the_lower_end_and_says_so(self):
        self.opened()
        self.passes(*[self.ROOMY] * 11)
        # One read that fails is no machine without readings.
        self.passes({"why": "no Git bash"})
        self.assertNotIn("lower end", self.main("status", "--run", self.run_name)[1])
        self.passes(self.FULL)
        self.assertEqual(4, self.number())
        self.passes(*[{"why": "no Git bash"}] * 4)
        self.assertEqual((2, (4, 2)), (self.number(), self.moves()[-1]))
        self.passes(*[{"why": "no Git bash"}] * 10)
        self.assertEqual(2, self.number())
        said = self.main("status", "--run", self.run_name)[1].splitlines()
        self.assertTrue(said[1].startswith("pairs 2 of 2-4, "), said[1])
        self.assertTrue(said[1].endswith("kept at the lower end while the machine gives no reading"), said[1])

    def test_a_range_of_one_is_never_moved(self):
        self.opened("2")
        self.passes(*[self.ROOMY] * 10, *[self.OVER] * 10, *[{"why": "none"}] * 5)
        self.assertEqual(([], 2), (self.moves(), self.number()))

    def test_status_and_the_report_show_each_move_with_its_reading(self):
        self.opened()
        self.passes(*[self.ROOMY] * 11)
        moved = [f"{a['from']} to {a['to']} at {a['at']} by {a['by']}"
                 for a in cb.load(self.run_dir, "state.json")["pairs_moved"]]
        self.assertIn(
            "by the run: every executor at work and room for 5 min, now processor 40 %, 3 threads waiting, a "
            "process start 0.06 s",
            moved[0])
        said = self.main("status", "--run", self.run_name)[1].splitlines()
        self.assertIn(f"pairs moved: 2 times, last {moved[1]}", said)
        report = Path(self.main("report", "--run", self.run_name)[1]).read_text(encoding="utf-8").splitlines()
        self.assertEqual([f"- pairs moved {line}" for line in moved], [l for l in report if "pairs moved" in l])
        journal = (self.run_dir / "journal.md").read_text(encoding="utf-8")
        self.assertIn(" pairs 2 to 3: every executor at work", journal)

    def test_both_ends_are_the_owners_and_a_number_outside_them_goes_to_the_nearer(self):
        self.start("6")
        ranged = lambda text: self.main("pairs", text, "--by", "telegram", "--run", self.run_name)  # noqa: E731
        self.assertEqual((0, "pairs 6 of 4-8, free 6"), ranged("4-8"))
        self.assertEqual((0, "pairs 6 of 1-7, free 6"), ranged("1-7"))
        self.assertEqual((0, "pairs 3 of 2-3, free 3"), ranged("2-3"))
        self.assertEqual((0, "pairs 5, free 5"), ranged("5"))
        self.assertEqual(
            [(6, "4-8"), ("4-8", "1-7"), ("1-7", "2-3"), ("2-3", 5)],
            [(a["from"], a["to"]) for a in cb.load(self.run_dir, "state.json")["pairs_changed"]])
        for text, said in (
            ("8-4", "has its lower end above its upper one"),
            ("4-13", "is outside 1 to 12"),
            ("0-4", "is outside 1 to 12"),
            ("many", "is neither a number nor <min>-<max>"),
            ("4-", "is neither a number nor <min>-<max>")
        ):
            with self.subTest(text=text):
                self.assertEqual((2, f"refused: pairs {text} {said}"), ranged(text))

    def test_a_run_opened_before_there_were_ranges_takes_one(self):
        self.start("6")
        state = cb.load(self.run_dir, "state.json")
        del state["range"]
        cb.save(self.run_dir, "state.json", state)
        cb.rebalance(self.run_dir)
        self.assertEqual(
            (0, "pairs 6 of 4-8, free 6"),
            self.main("pairs", "4-8", "--by", "telegram", "--run", self.run_name))


class WhatStands(Later):
    """The listener wakes the session once for what has stood past its bound, and not for what passes."""

    dispatched, surveyed = board.ThePool.dispatched, board.ThePool.surveyed

    def night(self, live=1, **entry):
        self.start(4)
        self.planned(step("s1"))
        self.wake()
        self.surveyed(BACKEND, 1, 2, 3)
        self.path = self.dispatched("s1", BACKEND, 4, running=live)
        self.executor(**entry)

    def executor(self, **entry):
        """G0 as its run records it, launched now."""
        state = json.loads(self.path.read_text(encoding="utf-8"))
        state["groups"]["G0"].update(worktree=".claude/worktrees/a", launched=cb.stamp(), **entry)
        self.put(self.path, json.dumps(state))

    def wrote(self, name="a.jsonl"):
        folder = cb.PROJECTS / cb.project_slug(os.path.abspath(self.parent / BACKEND / ".claude/worktrees/a"))
        path = self.put(folder / name, "{}\n")
        at = cb.now().timestamp()
        os.utime(path, (at, at))

    def looks(self, minutes, writes=None):
        """What each look two minutes apart said, for so many minutes."""
        said = []
        for _ in range(minutes // 2):
            self.skew += 2
            if writes:
                self.wrote(writes)
            cb.save(
                self.run_dir,
                "state.json",
                {**cb.load(self.run_dir, "state.json"), "machine": {"at": cb.stamp(), **self.load}})
            said.append(cb.stands(self.run_dir))
        return [each for each in said if each]

    def test_executors_idle_over_work_that_could_start_are_told_once(self):
        self.night()
        said = self.looks(8, writes="a.jsonl")
        self.assertEqual([], said)
        said = self.looks(20, writes="a.jsonl")
        self.assertEqual(1, len(said), said)
        self.assertTrue(said[0].startswith("stands: idle 3: 3 held by s1"), said)
        self.assertTrue(said[0].endswith(", for 10 min"), said)
        # Taken and idle again, it is another.
        self.dispatched("s1", BACKEND, 4, running=4)
        self.assertEqual([], self.looks(2))
        self.dispatched("s1", BACKEND, 4, running=1)
        self.executor()
        self.assertEqual(1, len(self.looks(14, writes="a.jsonl")))

    def test_what_passes_before_its_bound_or_has_no_work_is_not_told(self):
        self.night()
        for _ in range(3):
            self.assertEqual([], self.looks(8, writes="a.jsonl"))
            self.dispatched("s1", BACKEND, 4, running=4)
            self.assertEqual([], self.looks(2))
            self.dispatched("s1", BACKEND, 4, running=1)
            self.executor()
        self.tasks(BACKEND)
        for number in (1, 2, 3):
            self.issue(BACKEND, number, is_open=False)
        self.main("survey", "--run", self.run_name)
        self.assertEqual([], self.looks(20, writes="a.jsonl"))

    def test_a_silent_executor_is_told_once_and_again_only_once_it_has_written(self):
        self.night(live=4)
        for gid in ("G1", "G2", "G3"):
            state = json.loads(self.path.read_text(encoding="utf-8"))
            state["groups"][gid]["status"] = "week"
            self.put(self.path, json.dumps(state))
        self.wrote()
        self.assertEqual([], self.looks(28))
        # A subagent's file is the executor's own writing.
        self.wrote("a/subagents/b.jsonl")
        self.assertEqual([], self.looks(28))
        self.assertEqual([f"stands: s1 {BACKEND} G0 has written nothing, for 30 min"], self.looks(40))
        self.wrote()
        self.assertEqual([f"stands: s1 {BACKEND} G0 has written nothing, for 30 min"], self.looks(40))

    def test_an_executor_whose_process_is_gone_is_told_as_ended_unseen(self):
        # Its night had lost the wake its exit made, and `has written nothing` read as a hung executor.
        self.night(live=4)
        pid = self.path.parent / "G0.pid"
        for text, said in (
            (f"{os.getpid()}\n", "has written nothing"),
            ("999999999\n", "ended unseen"),
            ("no pid\n", "has written nothing")
        ):
            with self.subTest(pid=text):
                self.put(pid, text)
                self.wrote()
                self.assertIn(f"s1 {BACKEND} G0 {said}, for 30 min", " ".join(self.looks(32)))
        # A relaunched group's read record says nothing of the session its relaunch is to start.
        self.put(self.path.parent / "G0.session.json", json.dumps({"started": "earlier"}))
        self.executor(absorbed="earlier")
        self.put(pid, "999999999\n")
        self.wrote()
        self.assertIn(f"s1 {BACKEND} G0 has written nothing, for 30 min", " ".join(self.looks(32)))

    def test_a_break_in_the_looks_counts_for_nothing_and_tells_nothing_twice(self):
        self.night()
        self.assertEqual(1, len(self.looks(14, writes="a.jsonl")))
        # The session was down for five hours, and nothing was looked at: no silence is known, and the idle was told.
        self.skew += 300
        self.assertEqual([], self.looks(28))
        self.assertEqual([f"stands: s1 {BACKEND} G0 has written nothing, for 30 min"], self.looks(10))

    def test_an_overload_that_lasts_is_told_once_and_one_that_passes_is_not(self):
        self.night(live=4)
        self.load = TheRange.OVER
        self.assertEqual([], self.looks(8, writes="a.jsonl"))
        self.load = EASY
        self.assertEqual([], self.looks(2, writes="a.jsonl"))
        self.load = TheRange.OVER
        said = self.looks(20, writes="a.jsonl")
        self.assertEqual([f"stands: {cb.overload(self.load)}, for 10 min"], said)

    def test_a_stopped_run_tells_nothing(self):
        self.night()
        self.main("stop", "--run", self.run_name)
        self.assertEqual([], self.looks(40))


class ASleepingNight(Later):
    """A night acts only when an executor or its watch ends: what it is given or could place wakes it, and an executor
    it leaves unused goes to a night that waits."""

    dispatched, surveyed, ceiling, idle_line = (
        board.ThePool.dispatched,
        board.ThePool.surveyed,
        board.ThePool.ceiling,
        board.WhatANightCanStart.idle_line)

    def night(self, repo=HARNESS, pairs=2, ready=(3,)):
        """The run, of `pairs` executors, with one night of one long group, G0, given them all."""
        self.start(pairs)
        self.planned(step("s1", repo))
        self.wake()
        self.issues.setdefault(repo, {})
        self.surveyed(repo, *ready)
        self.path = self.dispatched("s1", repo, pairs, running=1)
        self.wake()

    def group(self, repo, said="{}", ago=60):
        """G0 as its run records it, launched `ago` minutes ago, with a session that printed `said`, None for none."""
        state = json.loads(self.path.read_text(encoding="utf-8"))
        state["groups"]["G0"].update(
            worktree=".claude/worktrees/a",
            launched=(cb.now() - timedelta(minutes=ago)).isoformat())
        self.put(self.path, json.dumps(state))
        if said is not None:
            folder = cb.PROJECTS / cb.project_slug(os.path.abspath(self.parent / repo / ".claude/worktrees/a"))
            self.put(folder / "a.jsonl", said + "\n")

    def watched(self, repo, meanwhile):
        """What the night's own watch ends on, where `meanwhile` happens during its first step."""
        steps = []

        def sleep(_):
            steps.append(1)
            self.assertLess(len(steps), 3, "the watch slept through it")
            if len(steps) == 1:
                meanwhile()
        with mock.patch.object(dr, "SLEEP", sleep):
            return dr.watch(self.parent / repo, self.path.parent.name, self.parent / ".todo" / f"{repo}.md")

    def held(self):
        """Every executor the run's nights may run at once."""
        steps, entries = cb.plan(self.run_dir), cb.load(self.run_dir, "children.json")
        return sum(night.held for night in cb.holding(self.run_dir, steps, entries))

    def test_a_night_with_one_long_group_wakes_within_one_pass_of_being_given_an_executor(self):
        self.night(pairs=3, ready=())
        self.assertEqual(1, self.ceiling(self.path))

        def freed():
            self.surveyed(HARNESS, 3)
            self.assertEqual([], cb.rebalance(self.run_dir))
            self.assertLessEqual(self.held(), 3)
        self.assertEqual("pairs: 1 to 2", self.watched(HARNESS, freed))

    def test_an_issue_filed_beside_a_running_night_is_given_a_row_its_watch_ends_on_once(self):
        self.night(BACKEND, pairs=3, ready=())
        self.group(BACKEND, "the issue #2499 it was given")

        def filed():
            self.issue(BACKEND, 5, updated=cb.stamp())
            self.skew += 3
            self.assertEqual(0, self.main("survey", "--run", self.run_name)[0])
            cb.place_new(self.run_dir)
        self.assertEqual("to place: #5", self.watched(BACKEND, filed))
        self.assertIn(
            f"unplaced {BACKEND}#5: a row for s1 to place",
            (self.run_dir / "journal.md").read_text(encoding="utf-8"))
        cb.place_new(self.run_dir)
        self.assertEqual([(BACKEND, 5)], self.synced)

    def test_an_issue_a_running_executor_may_have_filed_waits_for_its_exit(self):
        # Its text may build on what that executor is still to merge.
        self.night(BACKEND, pairs=3, ready=())
        self.issue(BACKEND, 5, updated=cb.stamp())
        self.main("survey", "--run", self.run_name)
        for name, said, later in (
            ("its session printed the address", "https://github.com/o/r/issues/5", 3),
            ("its session names it", "filed as #5", 0),
            ("it has no session yet", None, 0)
        ):
            with self.subTest(name):
                shutil.rmtree(cb.PROJECTS, ignore_errors=True)
                self.skew += later
                self.group(BACKEND, said)
                cb.place_new(self.run_dir)
                self.assertEqual([], self.synced)
        # Filed a moment ago, it may not be in the session yet.
        self.issue(BACKEND, 5, updated=cb.stamp())
        self.main("survey", "--run", self.run_name)
        self.group(BACKEND)
        cb.place_new(self.run_dir)
        self.assertEqual([], self.synced)
        # One from before the launch is no filing of its own.
        self.group(BACKEND, "read #5", ago=-1)
        cb.place_new(self.run_dir)
        self.assertEqual([(BACKEND, 5)], self.synced)

    def test_no_row_is_added_with_no_executor_free_or_for_what_no_night_takes(self):
        self.night(BACKEND, pairs=1, ready=())
        self.group(BACKEND)
        self.issue(BACKEND, 5)
        self.issue(BACKEND, 6, "question")
        self.issue(ADMIN, 7)
        self.main("survey", "--run", self.run_name)
        self.skew += 3
        cb.place_new(self.run_dir)
        self.assertEqual([], self.synced)
        self.main("pairs", 2, "--by", "terminal", "--run", self.run_name)
        cb.save(
            self.run_dir,
            "state.json",
            {
                **cb.load(self.run_dir, "state.json"),
                "machine": {"at": cb.stamp(), "use": 99, "queue": 900, "start": 0.1}})
        cb.place_new(self.run_dir)
        self.assertEqual([], self.synced)
        cb.save(self.run_dir, "state.json", {**cb.load(self.run_dir, "state.json"), "machine": None})
        cb.place_new(self.run_dir)
        self.assertEqual([(BACKEND, 5)], self.synced)

    def test_an_issue_that_got_no_row_holds_back_no_other_and_is_read_again(self):
        self.night(BACKEND, pairs=3, ready=())
        self.group(BACKEND)
        self.issue(BACKEND, 5)
        self.issue(BACKEND, 6)
        self.main("survey", "--run", self.run_name)

        def sync(repo, number):
            if number == 5:
                raise cb.Refusal("#5 is not an issue in this repository")
            self.sync_row(repo, number)
        with mock.patch.object(cb, "sync_row", sync):
            cb.place_new(self.run_dir)
        self.assertEqual([(BACKEND, 6)], self.synced)
        # What makes the listener's next pass survey the repository again, which finds the issue gone.
        self.assertEqual(
            {"5": "#5 is not an issue in this repository"},
            cb.load(self.run_dir, "survey.json")[BACKEND]["unmoved"])
        del self.issues[BACKEND][5]
        self.main("survey", "--run", self.run_name)
        cb.place_new(self.run_dir)
        self.assertEqual(([(BACKEND, 6)], {}), (self.synced, cb.load(self.run_dir, "survey.json")[BACKEND]["unmoved"]))
        (self.parent / ".todo" / f"{BACKEND}.md").unlink()
        self.assertRaisesRegex(cb.Refusal, "a task list was not read", cb.place_new, self.run_dir)

    def test_an_executor_left_unused_past_the_bound_goes_to_a_night_that_waits(self):
        self.night()
        self.planned(*self.steps().values(), step("s2", FRONTEND))
        # A night that took what it was given on time took it within 4.2 minutes.
        self.skew += 4.5
        self.assertEqual(["none: s1 running"], self.wake())
        self.assertEqual([], cb.rebalance(self.run_dir))
        self.skew += 0.5
        # The listener names the night that can start now, and moves no number under it.
        self.assertEqual((["s2"], 2), (cb.rebalance(self.run_dir), self.ceiling(self.path)))
        self.assertEqual([f"pool s1 {HARNESS}: 2 to 1", f"launch s2 {FRONTEND} --pairs 1"], self.wake())
        self.assertEqual(2, self.held())
        # Given again once one is free, it counts from then.
        self.ended("s2")
        self.assertEqual([f"pool s1 {HARNESS}: 1 to 2", "none: s1 running"], self.wake())
        self.assertEqual([0], cb._unused_for(cb.load(self.run_dir, "seats.json")["s1"]))

    def test_an_executor_a_night_took_or_that_no_night_waits_for_is_not_lent(self):
        self.night(pairs=3, ready=(3, 4))
        self.assertEqual(3, self.ceiling(self.path))
        self.skew += 20
        self.assertEqual(["none: s1 running"], self.wake())
        # It takes one of the two, so one is left to lend, though more than one night waits.
        self.path = self.dispatched("s1", HARNESS, 3, running=2)
        self.planned(*self.steps().values(), step("s2", FRONTEND), step("s3", ADMIN))
        self.assertEqual([f"pool s1 {HARNESS}: 3 to 2", f"launch s2 {FRONTEND} --pairs 1"], self.wake())
        self.assertEqual(3, self.held())

    def test_an_executor_a_night_was_given_since_is_not_lent_with_one_left_unused_before(self):
        self.night(pairs=3, ready=(3, 4))
        self.dispatched("s1", HARNESS, 3, running=2)
        self.wake()
        self.skew += cb.SEAT_FOR
        # One of its two executors ends now, and the other place has stood unused for the bound.
        self.dispatched("s1", HARNESS, 3, running=1)
        self.wake()
        # It could run two, and is lent the one.
        self.surveyed(FRONTEND, 5, 6)
        self.planned(*self.steps().values(), step("s2", FRONTEND))
        self.assertEqual([f"pool s1 {HARNESS}: 3 to 2", f"launch s2 {FRONTEND} --pairs 1"], self.wake())

    def test_what_a_night_begins_to_run_as_it_is_lent_starts_no_night_past_the_runs_number(self):
        self.night()
        self.planned(*self.steps().values(), step("s2", FRONTEND))
        self.skew += cb.SEAT_FOR
        shared = cb.pool

        def launched(*args, **kwargs):
            found = shared(*args, **kwargs)
            self.path = self.dispatched("s1", HARNESS, 2, running=1, moved=1)
            return found
        with mock.patch.object(cb, "pool", launched):
            self.assertEqual(["none: s1 running"], self.wake())
        self.assertEqual((2, "pending"), (self.held(), self.steps()["s2"]["status"]))

    def test_what_a_night_begins_to_run_as_it_is_lowered_raises_no_other_past_the_runs_number(self):
        self.night(pairs=4, ready=())
        self.planned(*self.steps().values(), step("s2", BACKEND))
        self.wake()
        self.dispatched("s1", HARNESS, 2, running=1)
        self.dispatched("s2", BACKEND, 2, running=1)
        steps, entries = cb.plan(self.run_dir), cb.load(self.run_dir, "children.json")
        # The raise is named first, and s1 runs its second by the time it is lowered.
        moves = {"s2": 3, "s1": 1}
        self.dispatched("s1", HARNESS, 2, running=1, moved=1)
        self.assertEqual(([], 0), cb.move_ceilings(self.run_dir, steps, entries, moves, {"s1": 1, "s2": 1}))
        self.assertEqual(4, self.held())

    def test_status_names_how_long_each_executor_has_been_held_unused(self):
        self.night(pairs=3, ready=(3, 4))
        self.assertNotIn("unused", self.idle_line())
        self.skew += 12
        self.path = self.dispatched("s1", HARNESS, 3, running=2)
        self.wake()
        self.path = self.dispatched("s1", HARNESS, 3, running=1)
        self.wake()
        self.skew += 4
        self.assertIn(
            f"2 held by s1 {HARNESS} for 2 ready there, launched at its next wake, an executor's exit or its "
            "watch's, unused for 16 and 4 min",
            self.idle_line())
        # What it takes is the one that stood the longest.
        self.path = self.dispatched("s1", HARNESS, 3, running=2)
        self.assertIn("unused for 4 min", self.idle_line())


if __name__ == "__main__":
    unittest.main()
