"""`awake.py`: when a night keeps the machine from its idle sleep, when it lets go, and a sleep that came all the same."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import awake

HOLD, RELEASE = 0x80000001, 0x80000000


class FakeKernel32:
    """Windows with a battery at `percent`, on mains power unless `line` is 0; `asked` is each request made."""

    def __init__(self, line=1, percent=50):
        self.line, self.percent, self.asked = line, percent, []

    def SetThreadExecutionState(self, flags):
        self.asked.append(flags)
        return RELEASE

    def GetSystemPowerStatus(self, reference):
        power = reference._obj
        power.line, power.percent = self.line, self.percent
        return 1


class TheRequest(unittest.TestCase):
    def test_it_is_held_while_a_night_runs_and_let_go_at_its_end(self):
        kernel32 = FakeKernel32()
        with awake.Awake(kernel32):
            self.assertEqual([HOLD], kernel32.asked)
        self.assertEqual([HOLD, RELEASE], kernel32.asked)

    def test_it_is_let_go_when_the_night_raises(self):
        kernel32 = FakeKernel32()
        with self.assertRaises(RuntimeError):
            with awake.Awake(kernel32):
                raise RuntimeError("the night failed")
        self.assertEqual([HOLD, RELEASE], kernel32.asked)

    def test_a_process_that_dies_is_not_kept_by_the_thread_that_asks(self):
        # Windows drops a request with its process, so the thread must never keep the process alive.
        code = "import sys; sys.path.append(sys.argv[1]); import awake; awake.Awake().__enter__(); sys.exit(3)"
        said = subprocess.run([sys.executable, "-P", "-c", code, str(Path(awake.__file__).parent)], timeout=60)
        self.assertEqual(3, said.returncode)

    def test_on_battery_it_is_held_down_to_the_floor_and_not_under_it(self):
        for line, percent, held in ((0, 30, True), (0, 29, False), (1, 5, True), (255, 5, True), (0, 255, True)):
            with self.subTest(line=line, percent=percent):
                kernel32 = FakeKernel32(line, percent)
                with awake.Awake(kernel32, root="nowhere"):
                    pass
                self.assertEqual([HOLD, RELEASE] if held else [], kernel32.asked)

    def looked(self, kernel32, change, wanted=lambda: True):
        """What is asked at each of two looks, `change` made between them."""
        held = awake.Awake(kernel32, wanted, "nowhere")
        held._ask()
        change()
        held._ask()
        held._ask()
        return kernel32.asked

    def test_a_battery_that_falls_under_the_floor_lets_go_and_the_mains_take_hold_again(self):
        kernel32 = FakeKernel32(0, 31)
        self.assertEqual([HOLD, RELEASE], self.looked(kernel32, lambda: setattr(kernel32, "percent", 29)))
        kernel32 = FakeKernel32(0, 10)
        self.assertEqual([HOLD], self.looked(kernel32, lambda: setattr(kernel32, "line", 1)))

    def test_it_is_held_only_while_it_is_wanted_and_a_look_that_fails_changes_nothing(self):
        kernel32, wanted = FakeKernel32(), mock.Mock(side_effect=[True, False, False])
        self.assertEqual([HOLD, RELEASE], self.looked(kernel32, lambda: None, wanted))
        kernel32, wanted = FakeKernel32(), mock.Mock(side_effect=[True, OSError("replaced"), True])
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual([HOLD], self.looked(kernel32, lambda: None, wanted))
        self.assertIn("replaced", said.getvalue())

    def test_off_windows_it_asks_nothing(self):
        with mock.patch.object(awake.os, "name", "posix"), mock.patch.object(awake, "floor", return_value=30):
            held = awake.Awake(root="nowhere")
        with held:
            self.assertIsNone(held.kernel32)

    @unittest.skipUnless(os.name == "nt", "the real calls are Windows's")
    def test_the_real_calls_are_accepted(self):
        with awake.Awake(root="nowhere") as held:
            left = awake.discharging(held.kernel32)
            self.assertEqual(left is None or left >= awake.FLOOR, held.held)


class TheFloor(unittest.TestCase):
    def test_it_is_the_one_the_config_names_or_thirty(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / awake.CONFIG
            self.assertEqual(30, awake.floor(root))
            path.parent.mkdir()
            for text, floor in (
                ({"battery_floor": 55}, 55),
                ({"battery_floor": 0}, 0),
                ({}, 30),
                ([], 30),
                ({"battery_floor": "55"}, 30)
            ):
                with self.subTest(text=text):
                    path.write_text(json.dumps(text), encoding="utf-8")
                    self.assertEqual(floor, awake.floor(root))


class ASleep(unittest.TestCase):
    def setUp(self):
        self.at = 1000.0
        self.enterContext(mock.patch.object(awake, "CLOCK", lambda: self.at))

    def test_a_gap_between_two_looks_is_found_once(self):
        with awake.Awake(FakeKernel32()) as held:
            self.assertEqual([], held.look())
            self.at += awake.BEAT + awake.GAP
            self.assertEqual([], held.look(), "a slow machine is no sleep")
            slept, self.at = self.at, self.at + 3060
            self.assertEqual([(slept, self.at)], held.look())
            self.assertEqual([], held.look())

    def test_one_its_own_thread_found_first_waits_for_the_caller(self):
        held = awake.Awake(FakeKernel32())
        self.at += 3060
        held._note()
        self.at += 1
        self.assertEqual([(1000.0, 4060.0)], held.look())


if __name__ == "__main__":
    unittest.main()
