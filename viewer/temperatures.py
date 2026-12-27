"""The temperatures of the processor and the NVIDIA card with the card's load, read in this process: it starts no other, and
needs no package and no administrator's rights. The processor's load is `heavy_work.machine`'s alone."""

import ctypes
import os
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

# Seconds between two readings while a page is open and while none is, and how long after its last request one counts as
# open: it asks every five.
OPEN_EVERY, IDLE_EVERY, OPEN_FOR = 5, 30, 15
# Seconds of readings that are kept.
KEPT = 600
# From these whole degrees on the heat does harm, and the page warns of it. Below them a machine at work is only warm.
LIMITS = {"cpu": 88, "gpu": 78}
# A sensor that is there and does not work reads zero kelvin, or a number no machine runs at.
SANE = range(1, 150)
ZONES = r"\Thermal Zone Information(*)\High Precision Temperature"
PDH_FMT_DOUBLE, PDH_FMT_NOCAP100, PDH_MORE_DATA = 0x200, 0x8000, 0x800007D2
# A value is good as it was and good as a new one; any other status is an error.
PDH_GOOD = 0, 1
# The zones of Linux that are a processor's, by their type; the others are of a battery, a radio or the board.
OF_PROCESSOR = re.compile(r"x86_pkg_temp|k10temp|coretemp|cpu|soc", re.IGNORECASE)
NO_DRIVER = 9


class Unread(Exception):
    """Why there is no reading, in words for the page."""


def hottest(degrees):
    """The highest of `degrees` in whole ones, as it is shown and judged."""
    sane = [round(each) for each in degrees if round(each) in SANE]
    if not sane:
        raise Unread("система не сообщает температуру ни одной зоны")
    return max(sane)


class _Value(ctypes.Structure):
    _fields_ = [("status", ctypes.c_uint32), ("double", ctypes.c_double)]


class _Item(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("value", _Value)]


class WindowsZones:
    """The hottest thermal zone Windows reports. The query stays open, since the first one of a process takes a second."""

    def __init__(self, load=lambda: ctypes.WinDLL("pdh")):
        self.load, self.pdh, self.query, self.counter = load, None, None, None

    def _done(self, code, *well):
        code &= 0xFFFFFFFF
        if code and code not in well:
            raise Unread(f"счётчик температуры Windows не читается: ошибка PDH {code:#x}")

    def _open(self):
        self.pdh, self.query, self.counter = self.pdh or self.load(), ctypes.c_void_p(), ctypes.c_void_p()
        self._done(self.pdh.PdhOpenQueryW(None, ctypes.c_size_t(0), ctypes.byref(self.query)))
        self._done(self.pdh.PdhAddEnglishCounterW(
            self.query,
            ctypes.c_wchar_p(ZONES),
            ctypes.c_size_t(0),
            ctypes.byref(self.counter)))

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
        self.query = None

    def __call__(self):
        try:
            if not self.query:
                self._open()
            self._done(self.pdh.PdhCollectQueryData(self.query))
            size, count, form = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32(PDH_FMT_DOUBLE | PDH_FMT_NOCAP100)
            asked = self.counter, form, ctypes.byref(size), ctypes.byref(count)
            self._done(self.pdh.PdhGetFormattedCounterArrayW(*asked, None), PDH_MORE_DATA)
            # Whole items, so that it is aligned as they are; the names stand behind them.
            held = (_Item * (size.value // ctypes.sizeof(_Item) + 1))()
            self._done(self.pdh.PdhGetFormattedCounterArrayW(*asked, held))
            # The counter is in tenths of a kelvin.
            values = [held[n].value for n in range(count.value)]
            return hottest(value.double / 10 - 273.15 for value in values if value.status in PDH_GOOD)
        except BaseException:
            self.close()
            raise


def linux_zones(root=Path("/sys/class/thermal")):
    """The hottest zone of the processor, or of all where none says it is one."""
    found = []
    for zone in root.glob("thermal_zone*"):
        try:
            found.append((
                bool(OF_PROCESSOR.search((zone / "type").read_text())),
                int((zone / "temp").read_text()) / 1000))
        except (OSError, ValueError):
            continue
    own = [degrees for of_processor, degrees in found if of_processor]
    return hottest(own or [degrees for _, degrees in found])


def nowhere():
    raise Unread("температура процессора читается только в Windows и Linux")


class _Use(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


def _driver():
    return ctypes.WinDLL("nvml") if os.name == "nt" else ctypes.CDLL("libnvidia-ml.so.1")


class Card:
    """The first NVIDIA card by its driver's own library, which stays open and is opened anew after a failed reading, as
    the driver may have been replaced."""

    def __init__(self, load=_driver):
        self.load, self.nvml, self.device, self.name = load, None, None, ""

    def _done(self, code):
        if code:
            self.nvml.nvmlErrorString.restype = ctypes.c_char_p
            said = self.nvml.nvmlErrorString(code) or b""
            raise Unread(
                "драйвер NVIDIA не загружен" if code == NO_DRIVER
                else f"драйвер NVIDIA ответил: {said.decode('utf-8', 'replace') or code}")

    def _open(self):
        try:
            nvml = self.load()
        except OSError:
            raise Unread("нет драйвера NVIDIA") from None
        self.nvml, cards, device, name = nvml, ctypes.c_uint(), ctypes.c_void_p(), ctypes.create_string_buffer(96)
        self._done(nvml.nvmlInit_v2())
        try:
            self._done(nvml.nvmlDeviceGetCount_v2(ctypes.byref(cards)))
            if not cards.value:
                raise Unread("нет карты NVIDIA")
            self._done(nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(device)))
        except Unread:
            nvml.nvmlShutdown()
            raise
        self.name = "" if nvml.nvmlDeviceGetName(device, name, len(name)) else name.value.decode("utf-8", "replace")
        self.device = device

    def close(self):
        if self.device:
            self.nvml.nvmlShutdown()
        self.device = None

    def _of(self, ask, *more, kind=ctypes.c_uint):
        value = kind()
        self._done(getattr(self.nvml, ask)(self.device, *more, ctypes.byref(value)))
        return value

    def __call__(self):
        """What the card tells, and under `lacks` why it does not tell the rest."""
        try:
            if not self.device:
                self._open()
            found, lacks = {"name": self.name}, {}
            asks = {
                "temp": lambda: round(self._of("nvmlDeviceGetTemperature", 0).value),
                "use": lambda: self._of("nvmlDeviceGetUtilizationRates", kind=_Use).gpu,
                "memory": lambda: [(held := self._of("nvmlDeviceGetMemoryInfo", kind=_Memory)).used, held.total],
                # In thousandths of a watt, and in megahertz of the graphics clock.
                "power": lambda: self._of("nvmlDeviceGetPowerUsage").value / 1000,
                "power_limit": lambda: self._of("nvmlDeviceGetEnforcedPowerLimit").value / 1000,
                "clock": lambda: self._of("nvmlDeviceGetClockInfo", 0).value,
                "clock_limit": lambda: self._of("nvmlDeviceGetMaxClockInfo", 0).value}
            for key, ask in asks.items():
                try:
                    found[key] = ask()
                except Unread as error:
                    lacks[key] = str(error)
                except AttributeError:
                    lacks[key] = "этот драйвер NVIDIA этого не сообщает"
            if len(lacks) == len(asks):
                raise Unread(lacks["temp"])
            return {**found, "lacks": lacks}
        except BaseException:
            self.close()
            raise


def _processor():
    return WindowsZones() if os.name == "nt" else linux_zones if sys.platform == "linux" else nowhere


class Temperatures:
    """The one reader: `start` keeps it reading, and `now` is what the page is given and what tells it that one is open."""

    def __init__(self, processor=None, card=None, clock=time.time):
        self.processor, self.card, self.clock = processor or _processor(), card or Card(), clock
        self.line, self.last, self.asked, self.woken = deque(), None, None, threading.Event()

    @staticmethod
    def _of(read):
        try:
            return read()
        except Unread as error:
            return {"why": str(error)}
        # The library is not this program's, so it may be there and lack a call.
        except (OSError, AttributeError, ValueError) as error:
            return {"why": f"{type(error).__name__}: {error}"[:200]}

    def read(self):
        cpu, gpu = self._of(self.processor), self._of(self.card)
        cpu = cpu if isinstance(cpu, dict) else {"temp": cpu}
        at = self.clock()
        # A clock set back leaves points that are yet to come.
        line = [point for point in self.line if 0 <= at - point[0] < KEPT]
        self.line = deque([*line, [round(at), cpu.get("temp"), gpu.get("temp")]])
        self.last = {
            "at": datetime.fromtimestamp(at, timezone.utc).isoformat(),
            "cpu": cpu,
            "gpu": gpu,
            "limits": LIMITS,
            "line": list(self.line)}

    def _open(self):
        return self.asked is not None and time.monotonic() - self.asked < OPEN_FOR

    def now(self):
        """The last reading with the line of ten minutes, None before the first. A page that has just opened has one taken
        at once."""
        was, self.asked = self._open(), time.monotonic()
        if not was:
            self.woken.set()
        return self.last

    def _keep(self):
        while True:
            self.read()
            self.woken.wait(OPEN_EVERY if self._open() else IDLE_EVERY)
            self.woken.clear()

    def start(self):
        threading.Thread(target=self._keep, daemon=True).start()
