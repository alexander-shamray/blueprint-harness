"""What one executor takes of the machine, which `dispatch_run.py run` writes to `<group>.load.json` and the run viewer
reads: the threads its programs kept busy over the last minute, ended ones included, their memory, and whether the task
is heavy. Why it is counted so: docs/commands/dispatch.md, *What a task takes of the machine*.
"""

import contextlib
import ctypes
import json
import os
import re
import struct
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import hang_watch
from dispatch_board import _write

SUFFIX = ".load.json"
# Seconds between two readings, the span a figure is of, and the gap past which the machine slept between two of them.
READ_EVERY, SPAN, GAP = 10.0, 60.0, 45.0
# A task is heavy once every reading of a SPAN is past either, and no more once none of a SPAN is.
HEAVY_SHARE, HEAVY_MEMORY = 1 / 3, 8 << 30
PROGRAMS = 3
# Docker's own programs, not the clients a task runs, `docker` and its plugins, and the machine its containers run in,
# which Windows names `vmmem` or `vmmemWSL`.
DOCKER = re.compile(r"vmmem|com\.docker\.|dockerd|docker[ -](desktop|agent)", re.IGNORECASE)
CGROUPS = Path("/sys/fs/cgroup")


@dataclass(frozen=True)
class Taken:
    """A process: what it used of the processor since it started, in seconds, and its memory now, in bytes."""
    name: str
    started: float
    cpu: float
    memory: int = 0


@dataclass(frozen=True)
class Reading:
    """`spent` is the processor time of every process the executor ever had, `own` those it has now. `busy`, that of
    the whole machine, and `docker`, Docker's processes, are None and empty where they are not read."""
    spent: float
    own: dict
    busy: float | None = None
    docker: dict = field(default_factory=dict)


# Windows

def _windows_table():
    """Every process by its pid. One call tells them all, those this user may not open, as Docker's machine, among them."""
    ntdll, size = ctypes.WinDLL("ntdll"), ctypes.c_ulong(1 << 20)
    while True:
        held = ctypes.create_string_buffer(size.value)
        code = ntdll.NtQuerySystemInformation(5, held, size, ctypes.byref(size)) & 0xFFFFFFFF
        if code == 0:
            break
        if code != 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH: more started since
            raise OSError(f"the processes could not be read: {code:#x}")
        size = ctypes.c_ulong(size.value + (1 << 16))
    raw, base, at, found = held.raw, ctypes.addressof(held), 0, {}
    while True:
        # SYSTEM_PROCESS_INFORMATION in 64 bits: the private working set at 8, the times from 32, the name's length and
        # place at 56 and 64, the pid at 80.
        memory, = struct.unpack_from("<q", raw, at + 8)
        created, user, system = struct.unpack_from("<qqq", raw, at + 32)
        length, name = struct.unpack_from("<H6xQ", raw, at + 56)
        pid, = struct.unpack_from("<Q", raw, at + 80)
        # Pid 0 is the idle time.
        if pid:
            text = raw[name - base:name - base + length].decode("utf-16-le", "replace") if name else ""
            found[pid] = Taken(text, created / 1e7, (user + system) / 1e7, memory)
        step, = struct.unpack_from("<I", raw, at)
        if not step:
            return found
        at += step


def _windows_busy():
    from ctypes import wintypes
    idle, system, user = (wintypes.FILETIME() for _ in range(3))
    if not ctypes.WinDLL("kernel32").GetSystemTimes(*map(ctypes.byref, (idle, system, user))):
        return None
    # The system's time holds the idle time.
    return (hang_watch._filetime(system) + hang_watch._filetime(user) - hang_watch._filetime(idle)) / 1e7


def _windows(account):
    """Reads by `account`, the job object the hang watch put the executor in as it started."""
    def read():
        table = _windows_table()
        counted = account.spent(table, {}) if account else None
        if counted is None:
            return None
        # One the executor started is its own.
        docker = {pid: one for pid, one in table.items() if DOCKER.match(one.name) and pid not in counted[1]}
        return Reading(*counted, _windows_busy(), docker)
    return read


# Linux and macOS

class Cgroup:
    """A cgroup of the executor's own under this process's, with no limit. Made only where this user may, as under a
    systemd session, and an OSError otherwise."""

    def __init__(self, executor, root=CGROUPS, own=Path("/proc/self/cgroup")):
        line = next((line for line in own.read_text(encoding="utf-8").splitlines() if line.startswith("0::")), None)
        if line is None:
            raise OSError("no cgroup of version 2")
        self.path = root / line[3:].lstrip("/") / f"harness-executor-{executor}"
        self.path.mkdir()
        try:
            (self.path / "cgroup.procs").write_text(str(executor), encoding="utf-8")
        except OSError:
            self.close()
            raise

    def spent(self):
        stat = (self.path / "cpu.stat").read_text(encoding="utf-8")
        return int(re.search(r"^usage_usec (\d+)$", stat, re.MULTILINE)[1]) / 1e6

    def pids(self):
        return [int(pid) for pid in (self.path / "cgroup.procs").read_text(encoding="utf-8").split()]

    def close(self):
        # Refused while a process is left in it, which then lives on as it would have.
        with contextlib.suppress(OSError):
            self.path.rmdir()


def _posix_memory(pid):
    if sys.platform == "darwin":
        # rusage_info_v1 in 64-bit words, the physical footprint the tenth.
        words = (ctypes.c_uint64 * 18)()
        return 0 if ctypes.CDLL(None).proc_pid_rusage(pid, 1, words) else words[9]
    with contextlib.suppress(OSError):
        found = re.search(
            r"^RssAnon:\s+(\d+) kB$",
            Path(f"/proc/{pid}/status").read_text(encoding="utf-8"),
            re.MULTILINE)
        return int(found[1]) * 1024 if found else 0
    return 0


class Posix:
    """Reads by a cgroup where one can be made. Elsewhere it reads the tree under the executor, with any process once
    seen in it whose parent has ended since; each holds what the children it waited for used."""

    def __init__(self, executor, group=Cgroup):
        self.executor, self.group = executor, None
        self.seen, self.was, self.spent = {}, 0.0, 0.0
        with contextlib.suppress(OSError):
            self.group = group(executor)

    def __call__(self):
        procs = hang_watch.processes()
        if self.group:
            own, spent = {pid: procs[pid] for pid in self.group.pids() if pid in procs}, self.group.spent()
        else:
            own = hang_watch.descendants(procs, self.executor)
            for pid, was in self.seen.items():
                now = procs.get(pid)
                if pid not in own and now and abs(now.started - was.started) <= hang_watch.START_TOLERANCE:
                    own.update(hang_watch.descendants(procs, pid))
            total = hang_watch.Waited(self.executor).spent(procs, own)[0]
            # It falls where an orphan ended, whose time no parent took over.
            self.spent += max(0.0, total - self.was)
            self.seen, self.was, spent = own, total, self.spent
        return Reading(
            spent,
            {pid: Taken(one.name, one.started, one.cpu, _posix_memory(pid))
             for pid, one in own.items()})

    def close(self):
        if self.group:
            self.group.close()


def source(executor, account):
    return _windows(account) if os.name == "nt" else Posix(executor)


# The figures

def _since(before, now):
    """What each process of `now` used since `before`, by pid: all it used where it started in between."""
    def was(pid, one):
        old = before.get(pid)
        return old.cpu if old and old.name == one.name and abs(old.started - one.started) <= hang_watch.START_TOLERANCE \
            else 0.0
    return {pid: max(0.0, one.cpu - was(pid, one)) for pid, one in now.items()}


def _by_name(own, used):
    found = {}
    for pid, one in own.items():
        name = hang_watch._kind(one.name)
        found[name] = found.get(name, 0.0) + used[pid]
    return found


class Load:
    """One executor's figures, read once a READ_EVERY and written to `path`. Nothing here stops the executor or its
    `run`: a reading that fails is told once and leaves the file as it was."""

    def __init__(self, executor, path, account, read=None, threads=None):
        self.path, self.threads = Path(path), threads or os.cpu_count() or 1
        self.at = self.last = self.read = None
        # Each reading of the last SPAN: its length, the executor's seconds, the machine's, Docker's, and by program.
        self.steps = []
        self.over, self.turned, self.heavy, self.told = [], None, [], False
        with self._guarded():
            self.read = read or source(executor, account)

    @contextlib.contextmanager
    def _guarded(self):
        try:
            yield
        except Exception as error:
            if not self.told:
                self.told = True
                print(f"task load: {type(error).__name__}: {error}", file=sys.stderr)

    def look(self, at):
        # `run` asks every few seconds, which need not fall on this one's.
        if self.read is None or self.at is not None and 0 <= at - self.at < READ_EVERY - 1:
            return
        with self._guarded():
            self._take(at, self.read())

    def _take(self, at, now):
        before, since, self.last, self.at = self.last, self.at, now, at
        if now is None:
            return
        if before is None or not 0 < at - since <= GAP:
            # The first one, or one after a sleep: nothing to count from.
            self.steps, self.turned = [], None
            return
        span, used = at - since, _since(before.own, now.own)
        busy = None if None in (before.busy, now.busy) else max(0.0, now.busy - before.busy)
        self.steps.append((
            span,
            max(0.0, now.spent - before.spent),
            busy,
            sum(_since(before.docker, now.docker).values()),
            _by_name(now.own, used)))
        while sum(step[0] for step in self.steps[1:]) >= SPAN - 1:
            self.steps.pop(0)
        self._judge(at, span, now)
        _write(self.path, json.dumps(self._told(at, now), ensure_ascii=False) + "\n")

    def _judge(self, at, span, now):
        over = ["threads"] * (self.steps[-1][1] / span > self.threads * HEAVY_SHARE)
        over += ["memory"] * (sum(one.memory for one in now.own.values()) > HEAVY_MEMORY)
        if self.turned is None or bool(over) != bool(self.over):
            self.turned = at - span
        self.over = over
        # What makes a heavy task so may change while it is one.
        if at - self.turned >= SPAN - 1 or over and self.heavy:
            self.heavy = over

    def _told(self, at, now):
        span = sum(step[0] for step in self.steps)
        programs, memory = {}, {}
        for name, used in (pair for step in self.steps for pair in step[4].items()):
            programs[name] = programs.get(name, 0.0) + used / span
        for one in now.own.values():
            name = hang_watch._kind(one.name)
            memory[name] = memory.get(name, 0) + one.memory
        largest = sorted(memory, key=lambda name: (programs.get(name, 0.0), memory[name]), reverse=True)[:PROGRAMS]
        busy = [step[2] for step in self.steps]
        return {
            "at": datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds"),
            "of": self.threads,
            "threads": round(sum(step[1] for step in self.steps) / span, 2),
            "memory": sum(memory.values()),
            "spent": round(now.spent, 1),
            "heavy": self.heavy,
            "programs": [{"name": name, "threads": round(programs.get(name, 0.0), 2), "memory": memory[name]}
                         for name in largest],
            "machine": None if None in busy else {
                "busy": round(sum(busy) / span, 2),
                "docker": round(sum(step[3] for step in self.steps) / span, 2),
                "docker_memory": sum(one.memory for one in now.docker.values())}}

    def close(self):
        with self._guarded():
            getattr(self.read, "close", lambda: None)()
