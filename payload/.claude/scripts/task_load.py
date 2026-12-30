"""What one task takes of the machine, which `dispatch_run.py run` writes to `<group>.load.json` and the run viewer
reads: the threads kept busy over the last minute by its executor's programs, ended ones included, by the containers it
started and by its pull request's checks on this machine's own runners, their memory, and whether the task is heavy.
Why it is counted so: docs/commands/dispatch.md, *What a task takes of the machine*.
"""

import contextlib
import ctypes
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import hang_watch
import machine_load
from dispatch_board import _write, git
from machine_load import GAP, READ_EVERY, Taken, since, windows_table

SUFFIX = ".load.json"
# Where the harness forks the worktrees of its tasks.
WORKTREES = "/.claude/worktrees/"
# The seconds a figure is of.
SPAN = 60.0
# A task is heavy once every reading of a SPAN is past either, and no more once none of a SPAN is.
HEAVY_SHARE, HEAVY_MEMORY = 1 / 3, 8 << 30
PROGRAMS = 3
PARTS = ("own", "containers", "checks")
CGROUPS = Path("/sys/fs/cgroup")


@dataclass(frozen=True)
class Reading:
    """`spent` is the processor time of every process the executor ever had, `own` those it has now."""
    spent: float
    own: dict


@dataclass(frozen=True)
class Mine:
    """What tells a task's containers and checks from another's: its worktree, its branch and its repository."""
    worktree: str = ""
    branch: str = ""
    repo: str = ""

    @classmethod
    def of(cls, worktree, branch):
        found = re.search(r"[/:]([^/:]+/[^/]+?)(?:\.git)?/?$", git(worktree, "remote", "get-url", "origin").strip())
        return cls(machine_load.place(str(Path(worktree).resolve())), branch or "", found[1] if found else "")

    def part(self, work, known):
        """The part of this task a work of the machine is, None where it is not this task's. `known` is every program
        its executor was ever seen with, by pid and start. No work is two tasks': its directory names one, and where
        that names none, all who hold it must be this one's."""
        if work["kind"] == "runner":
            same = self.branch and work["branch"] == self.branch and work["repo"].lower() == self.repo.lower()
            return "checks" if same else None
        places, holders = (work.get(name, ()) for name in ("places", "holders"))
        ours = [at for at in places if self.worktree and f"{at}/".startswith(f"{self.worktree}/")]
        # Two worktrees may raise one Compose project between them.
        others = any(WORKTREES in f"{at}/" for at in places if at not in ours)
        alone = holders and all(any(tuple(one) in known for one in line) for line in holders)
        if not others and (ours or alone):
            # What it runs in another distribution is its programs as any other.
            return "own" if work["kind"] == "distribution" else "containers"
        return None


# Windows

def _windows(account):
    """Reads by `account`, the job object the hang watch put the executor in as it started."""
    def read():
        counted = account.spent(windows_table(), {}) if account else None
        return Reading(*counted) if counted else None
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

def _by_name(own, used):
    found = {}
    for pid, one in own.items():
        name = hang_watch._kind(one.name)
        found[name] = found.get(name, 0.0) + used[pid]
    return found


class Load:
    """One task's figures, read once a READ_EVERY and written to `path`. Nothing here stops the executor or its `run`: a
    reading that fails is told once and leaves the file as it was. `shared` gives the machine's reading, or None."""

    def __init__(self, executor, path, account, read=None, threads=None, mine=None, shared=None):
        self.path, self.threads = Path(path), threads or os.cpu_count() or 1
        self.at = self.last = self.read = None
        # Each reading of the last SPAN.
        self.steps = []
        self.over, self.turned, self.heavy, self.told = [], None, [], False
        self.shared = shared or (machine_load.Shared() if read is None and os.name == "nt" else lambda at: None)
        self.mine, self.whose, self.known = Mine(), mine, set()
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
            now, machine = self.read(), self.shared(at)
            if machine and self.whose:
                # Asked once, and only where there is something to tell apart: without it the task has its own programs.
                whose, self.whose = self.whose, None
                with self._guarded():
                    self.mine = whose()
            self._take(at, now, machine)

    def _take(self, at, now, machine):
        before, was, self.last, self.at = self.last, self.at, now, at
        if now is None:
            return
        if before is None or not 0 < at - was <= GAP:
            # The first one, or one after a sleep: nothing to count from.
            self.steps, self.turned = [], None
            return
        span, docker = at - was, 0.0
        used = since(before.own, now.own)
        if machine:
            # Docker's own programs serve every task, and stand in Docker's line whoever started them.
            own = {pid: one for pid, one in now.own.items() if not machine_load.DOCKER.match(one.name)}
            docker, now = sum(used[pid] for pid in now.own.keys() - own.keys()), Reading(now.spent, own)
        step = {
            "span": span,
            "threads": {"own": max(0.0, now.spent - before.spent - docker) / span},
            "memory": {"own": sum(one.memory for one in now.own.values())},
            "programs": _by_name(now.own, used),
            "claims": set(),
            "machine": machine}
        self.known |= {(pid, one.started) for pid, one in now.own.items()}
        for work in machine["works"] if machine else ():
            part = self.mine.part(work, self.known)
            if part:
                step["claims"].add((part, work["key"]))
                for name in ("threads", "memory"):
                    step[name][part] = step[name].get(part, 0) + work[name]
        self.steps.append(step)
        while sum(step["span"] for step in self.steps[1:]) >= SPAN - 1:
            self.steps.pop(0)
        self._judge(at, step)
        _write(self.path, json.dumps(self._told(at, now), ensure_ascii=False) + "\n")

    def _judge(self, at, step):
        over = ["threads"] * (sum(step["threads"].values()) > self.threads * HEAVY_SHARE)
        over += ["memory"] * (sum(step["memory"].values()) > HEAVY_MEMORY)
        if self.turned is None or bool(over) != bool(self.over):
            self.turned = at - step["span"]
        self.over = over
        # What makes a heavy task so may change while it is one.
        if at - self.turned >= SPAN - 1 or over and self.heavy:
            self.heavy = over

    def _told(self, at, now):
        span, last = sum(step["span"] for step in self.steps), self.steps[-1]
        programs, memory = {}, {}
        for name, used in (pair for step in self.steps for pair in step["programs"].items()):
            programs[name] = programs.get(name, 0.0) + used / span
        for one in now.own.values():
            name = hang_watch._kind(one.name)
            memory[name] = memory.get(name, 0) + one.memory
        largest = sorted(memory, key=lambda name: (programs.get(name, 0.0), memory[name]), reverse=True)[:PROGRAMS]
        # With the containers not told now, the figure is of the executor alone, whatever the minute's readings held.
        told = bool(last["machine"] and last["machine"]["engine"])
        shown = PARTS if told else ("own",)
        threads = {part: sum(step["threads"].get(part, 0.0) * step["span"] for step in self.steps) / span
                   for part in shown}
        parts = {part: {"threads": round(threads[part], 2), "memory": last["memory"].get(part, 0)} for part in shown}
        return {
            "at": datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds"),
            "of": self.threads,
            "threads": round(sum(threads.values()), 2),
            "memory": sum(last["memory"].values()),
            "spent": round(now.spent, 1),
            "heavy": self.heavy,
            "programs": [{"name": name, "threads": round(programs.get(name, 0.0), 2), "memory": memory[name]}
                         for name in largest],
            "parts": parts if told else None,
            # What the figure leaves out is nobody's, so the tasks and the rest still add up to the machine.
            "claims": sorted({key for step in self.steps for part, key in step["claims"] if part in shown}),
            "machine": self._machine()}

    def _machine(self):
        """The whole machine over the same minute, by the readings of it there were, and what each work took of it."""
        read = [(step["span"], step["machine"]) for step in self.steps if step["machine"]]
        if not read:
            return None
        span, works = sum(each for each, _ in read), {}
        for each, machine in read:
            for work in machine["works"]:
                held = works.setdefault(work["key"], {"threads": 0.0})
                works[work["key"]] = {**work, "threads": held["threads"] + work["threads"] * each / span}
        live = {work["key"] for work in read[-1][1]["works"]}
        return {
            **{name: round(sum(machine[name] * each for each, machine in read) / span, 2) for name in (
                "busy",
                "docker")},
            "docker_memory": read[-1][1]["docker_memory"],
            "works": [{
                "key": key,
                "kind": work["kind"],
                "name": work["name"],
                "branch": work.get("branch", ""),
                "pr": work.get("pr"),
                "threads": round(work["threads"], 2),
                "memory": work["memory"] if key in live else 0} for key, work in works.items()]}

    def close(self):
        with self._guarded():
            getattr(self.read, "close", lambda: None)()
