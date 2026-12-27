"""Keeps Windows from its idle sleep while a night runs, and tells a sleep that came all the same.

`with Awake():` is a process's own power request, never a setting, so its end, a crash too, lets the machine go. Why,
and what on a battery: docs/commands/dispatch.md, *A machine that stays awake*.
"""

import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

# ES_CONTINUOUS alone clears a request; with ES_SYSTEM_REQUIRED it holds the system out of sleep, display or not.
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
CONFIG = Path(".harness") / "config.json"
# The key of CONFIG that names it, and the percent where it names none: on battery under it nothing is held.
FLOOR_KEY, FLOOR = "battery_floor", 30
# Seconds between two looks, and by how many more they must lie apart before the machine slept: a machine at its
# limit delays a thread by seconds, never by minutes.
BEAT, GAP = 15, 120
STARTING = 10
CLOCK = time.time


class _Power(ctypes.Structure):
    """SYSTEM_POWER_STATUS."""
    _fields_ = [
        ("line", ctypes.c_ubyte),
        ("flag", ctypes.c_ubyte),
        ("percent", ctypes.c_ubyte),
        ("saver", ctypes.c_ubyte),
        ("left", ctypes.c_uint32),
        ("full", ctypes.c_uint32)]


def floor(root):
    """The battery's percent the checkout's config names, or FLOOR where it names none that reads."""
    try:
        named = json.loads((Path(root) / CONFIG).read_text(encoding="utf-8")).get(FLOOR_KEY, FLOOR)
    except (OSError, ValueError, AttributeError):
        return FLOOR
    return named if type(named) is int else FLOOR


def discharging(kernel32):
    """The battery's percent while the machine runs on it; None on mains power, or where Windows cannot say."""
    power = _Power()
    if not kernel32.GetSystemPowerStatus(ctypes.byref(power)) or power.line != 0 or power.percent > 100:
        return None
    return power.percent


class Awake:
    """Holds the system out of its idle sleep while `wanted()` says so and the battery is not under its floor.

    A thread of its own asks, since Windows keeps a request by thread, and looks again every BEAT whatever its caller
    waits on. The request is Windows' alone; elsewhere a sleep is still found, and `look` gives each one once."""

    def __init__(self, kernel32=None, wanted=lambda: True, root=None):
        if kernel32 is None and os.name == "nt":
            kernel32 = ctypes.windll.kernel32
        self.kernel32, self.wanted = kernel32, wanted
        self.floor = floor(root or Path(__file__).resolve().parents[2])
        self.held, self.last, self.found = False, CLOCK(), []
        self._lock, self._done, self._looked = threading.Lock(), threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._beat, daemon=True)

    def __enter__(self):
        self.last = CLOCK()
        self._thread.start()
        self._looked.wait(STARTING)
        return self

    def __exit__(self, *raised):
        self._done.set()
        self._thread.join(STARTING)
        return False

    def look(self):
        """The sleeps found since the last call, each as (start, end) in epoch seconds, one that ended just now too."""
        with self._lock:
            self._note()
            found, self.found = self.found, []
        return found

    def _note(self):
        start, self.last = self.last, CLOCK()
        if self.last - start > BEAT + GAP:
            self.found.append((start, self.last))

    def _beat(self):
        try:
            while True:
                with self._lock:
                    self._note()
                self._ask()
                self._looked.set()
                if self._done.wait(BEAT):
                    return
        finally:
            if self.held:
                self.kernel32.SetThreadExecutionState(ES_CONTINUOUS)

    def _ask(self):
        if self.kernel32 is None:
            return
        try:
            left = discharging(self.kernel32)
            hold = (left is None or left >= self.floor) and self.wanted()
        except Exception as error:
            # What was asked last stands: a file read as it is replaced says nothing of the night.
            print(f"awake: {type(error).__name__}: {error}", file=sys.stderr)
            return
        if hold != self.held:
            self.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if hold else 0))
            self.held = hold
