"""What the whole machine does, read once for every task at work and shared through one file under the home directory:
the containers with whom each works for, the jobs of this machine's own runners, the antivirus and the system.
`task_load.py` takes a task's share out of it, and what no task takes stays a named line. Windows alone is read so.
"""

import ctypes
import io
import json
import re
import socket
import struct
import subprocess
import sys
import tarfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import hang_watch
from dispatch_board import _write

# Outside every checkout, since the reading is the machine's and not a repository's.
HOME = Path.home() / ".claude" / "task-load"
# Seconds between two readings, the gap past which the machine slept between two of them, and how long one that began
# and never ended keeps the others from beginning theirs.
READ_EVERY, GAP, CLAIM = 10.0, 45.0, 30.0
# The machine Docker's containers run in, which Windows names `vmmem` or `vmmemWSL`, and Docker's own programs, not the
# clients a task runs, `docker` and its plugins.
MACHINE = re.compile(r"vmmem", re.IGNORECASE)
DOCKER = re.compile(r"vmmem|com\.docker\.|dockerd|docker[ -](desktop|agent)", re.IGNORECASE)
ANTIVIRUS = re.compile(r"(MsMpEng|MpDefenderCoreService|NisSrv)\.exe$", re.IGNORECASE)
SYSTEM = re.compile(
    r"(System|Registry|Secure System|Memory Compression)$"
    r"|(svchost|services|lsass|csrss|smss|wininit|winlogon|dwm|fontdrvhost|WmiPrvSE)\.exe$",
    re.IGNORECASE)
PIPES = (r"\\.\pipe\docker_engine", r"\\.\pipe\dockerDesktopLinuxEngine")
# The Compose project of `tools/ci-runner/` and the directory each of its runners works in, by the service's name.
RUNNERS, RUNNER_HOME = "ci-runner", "/var/lib/ci-runner/"
# A label is whatever its image says, and only a plain name is a service's here.
SERVICE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
SESSION = re.compile(r"testcontainers-ryuk-([0-9a-f-]{32,36})$")
# Docker Desktop's name for a drive of Windows, as a container's mount has it.
DRIVE = re.compile(r"/(?:run/desktop/mnt/host|host_mnt)/([a-z])/")
# How many readings look for a container's client in the runners before it is let be.
TRIES = 6
# The most the virtual machine's own work adds to what the containers used. What is past it is Docker's own line.
MOST = 2.0
# Below so many threads nobody asks whose the image builds are.
LITTLE = 0.05
SLICES = "/sys/fs/cgroup/"
BUILDS, OTHERS = "docker/buildkit", ("init.scope", "system.slice", "user.slice")


@dataclass(frozen=True)
class Taken:
    """A process: what it used of the processor since it started, in seconds, and its memory now, in bytes."""
    name: str
    started: float
    cpu: float
    memory: int = 0
    parent: int = 0


@dataclass(frozen=True)
class Container:
    """`places` are the directories it was raised from or mounts, `ports` those it publishes on this machine."""
    id: str
    name: str
    group: str
    service: str
    places: tuple
    ports: frozenset
    created: float
    cpu: float
    memory: int


def since(before, now):
    """What each process of `now` used since `before`, by pid: all it used where it started in between."""
    def was(pid, one):
        old = before.get(pid)
        same = old and old.name == one.name and abs(old.started - one.started) <= hang_watch.START_TOLERANCE
        return old.cpu if same else 0.0
    return {pid: max(0.0, one.cpu - was(pid, one)) for pid, one in now.items()}


# Windows

def windows_table():
    """Every process by its pid. One call tells them all, even those this user may not open, as Docker's machine."""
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
        # place at 56 and 64, the pid at 80 and its parent's at 88.
        memory, = struct.unpack_from("<q", raw, at + 8)
        created, user, system = struct.unpack_from("<qqq", raw, at + 32)
        length, name = struct.unpack_from("<H6xQ", raw, at + 56)
        pid, parent = struct.unpack_from("<QQ", raw, at + 80)
        # Pid 0 is the idle time.
        if pid:
            text = raw[name - base:name - base + length].decode("utf-16-le", "replace") if name else ""
            found[pid] = Taken(text, created / 1e7, (user + system) / 1e7, memory, parent)
        step, = struct.unpack_from("<I", raw, at)
        if not step:
            return found
        at += step


def windows_busy():
    from ctypes import wintypes
    idle, system, user = (wintypes.FILETIME() for _ in range(3))
    if not ctypes.WinDLL("kernel32").GetSystemTimes(*map(ctypes.byref, (idle, system, user))):
        raise OSError("the processor's times could not be read")
    # The system's time holds the idle time.
    return (hang_watch._filetime(system) + hang_watch._filetime(user) - hang_watch._filetime(idle)) / 1e7


def windows_clients():
    """The pids that hold a connection to a port of this same machine, by the port."""
    library, found = ctypes.WinDLL("iphlpapi"), {}
    # The rows of IPv4 and of IPv6: their length, and where the local address, its length, the remote one, its port and
    # the pid stand.
    for family, length, near, wide, far, port, owner in ((2, 24, 4, 4, 12, 16, 20), (23, 56, 0, 16, 24, 44, 52)):
        size = ctypes.c_ulong(1 << 16)
        while True:
            held = ctypes.create_string_buffer(size.value)
            code = library.GetExtendedTcpTable(held, ctypes.byref(size), 0, family, 4, 0)
            if code != 122:  # ERROR_INSUFFICIENT_BUFFER
                break
        if code:
            raise OSError(f"the connections could not be read: {code}")
        raw = held.raw
        for at in range(4, 4 + length * struct.unpack_from("<I", raw)[0], length):
            if raw[at + near:at + near + wide] == raw[at + far:at + far + wide]:
                to = socket.ntohs(struct.unpack_from("<I", raw, at + port)[0] & 0xFFFF)
                found.setdefault(to, set()).add(struct.unpack_from("<I", raw, at + owner)[0])
    return found


# Docker

class Engine:
    """Docker's engine by its pipe, with no program started for a question."""

    def ask(self, path, body=None):
        """(status, body) of an answer; a pipe that is busy is asked again, and one not there is an OSError."""
        # Nothing stands between this line and the engine, so a break in the path would write a header of its own.
        if re.search(r"[^!-~]", path):
            raise ValueError(f"no path of a request: {path!r}")
        given = b"" if body is None else json.dumps(body).encode()
        order = (f"{'GET' if body is None else 'POST'} {path} HTTP/1.0\r\nHost: docker\r\n"
                 f"Content-Type: application/json\r\nContent-Length: {len(given)}\r\n\r\n").encode() + given
        for attempt in range(6):
            try:
                with open(PIPES[attempt % 2], "r+b", buffering=0) as pipe:
                    pipe.write(order)
                    answer = b""
                    while piece := pipe.read(1 << 16):
                        answer += piece
                break
            except OSError:
                if attempt == 5:
                    raise
                time.sleep(0.05)
        head, _, rest = answer.partition(b"\r\n\r\n")
        return int(head.split(None, 2)[1]), rest

    def _told(self, path, body=None):
        status, answer = self.ask(path, body)
        return json.loads(answer) if status < 300 else None

    def containers(self):
        listed = self._told("/containers/json")
        if listed is None:
            raise OSError("Docker's engine did not list its containers")
        read = [(one, self._told(f"/containers/{one['Id']}/stats?stream=false&one-shot=true")) for one in listed]
        # One that ended since it was listed has no figures.
        return [container(one, stats) for one, stats in read if stats and stats.get("memory_stats", {}).get("usage")]

    def job(self, one):
        """What the job a runner is on was started by, None where it is on none: the file is there for a job alone."""
        path = f"{RUNNER_HOME}{one.service}/_temp/_github_workflow/event.json"
        status, answer = self.ask(f"/containers/{one.id}/archive?path={quote(path)}")
        if status != 200:
            return None
        with tarfile.open(fileobj=io.BytesIO(answer)) as packed:
            return job_of(json.load(packed.extractfile("event.json")))

    def programs(self, one):
        return [row[-1] for row in (self._told(f"/containers/{one.id}/top") or {}).get("Processes") or []]

    def remotes(self, one):
        """The ports the programs in a container hold a connection to."""
        made = self._told(
            f"/containers/{one.id}/exec",
            {"AttachStdout": True, "Tty": True, "Cmd": ["cat", "/proc/net/tcp", "/proc/net/tcp6"]})
        answer = self.ask(f"/exec/{made['Id']}/start", {"Detach": False, "Tty": True})[1] if made else b""
        live = re.findall(rb"^ *\d+: \S+ [0-9A-F]+:([0-9A-F]{4}) 01 ", answer, re.MULTILINE)
        return {int(port, 16) for port in live}


def job_of(event):
    """The repository, branch and pull request of a job by the event that started it, "" and None where it has none."""
    def part(value, *names):
        for name in names:
            value = value.get(name) if isinstance(value, dict) else None
        return value
    branch = part(event, "pull_request", "head", "ref") or part(event, "workflow_run", "head_branch") or \
        str(part(event, "ref") or "").removeprefix("refs/heads/")
    return {
        "repo": part(event, "repository", "full_name") or "",
        "branch": branch,
        "pr": part(event, "pull_request", "number")}


def place(path):
    """A directory as every side of the machine names it alike: a drive's in small letters with forward slashes."""
    path = DRIVE.sub(r"\1:/", path.replace("\\", "/"))
    return path.lower().rstrip("/") if path[1:2] == ":" else path.rstrip("/")


def container(one, stats):
    """A container of the engine's list and its figures. What one test process or one Compose project started is one
    group. A label an image built by Compose carries names no directory, so it raises none."""
    labels, name = one.get("Labels") or {}, (one.get("Names") or [""])[0].lstrip("/")
    raised, reaper = labels.get("com.docker.compose.project.working_dir"), SESSION.search(name)
    project = labels.get("com.docker.compose.project") if raised else None
    session = labels.get("org.testcontainers.session-id") or labels.get("org.testcontainers.sessionId") or \
        (reaper[1] if reaper else None)
    service = labels.get("com.docker.compose.service", "") if project == RUNNERS else ""
    memory = stats["memory_stats"]
    return Container(
        one["Id"],
        name,
        f"session:{session}" if session else f"project:{project}" if project else f"container:{one['Id']}",
        service if SERVICE.fullmatch(service) else "",
        tuple(place(each) for each in [raised, *(m.get("Source") for m in one.get("Mounts") or [])] if each),
        frozenset(port["PublicPort"] for port in one.get("Ports") or [] if port.get("PublicPort")),
        one.get("Created") or 0,
        stats["cpu_stats"]["cpu_usage"]["total_usage"] / 1e9,
        # What the kernel can take back at once is no memory a container holds.
        max(0, memory["usage"] - (memory.get("stats") or {}).get("inactive_file", 0)))


def inner():
    """The processor seconds of what shares the virtual machine with the containers, by its kernel's own count: image
    builds, and the programs of another WSL distribution. None where Docker's distribution does not answer."""
    asked = [f"{SLICES}{name}/cpu.stat" for name in (BUILDS, *OTHERS)]
    try:
        done = subprocess.run(
            ["wsl", "-d", "docker-desktop", "--exec", "grep", "-H", "^usage_usec", *asked],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    read = {path.decode(): int(used) / 1e6 for path, used in
            re.findall(rb"^/sys/fs/cgroup/(\S+)/cpu\.stat:usage_usec (\d+)", done.stdout, re.MULTILINE)}
    # A slice is there only once something ran in it, and `grep` says so by its exit.
    if not read:
        return None
    return {"builds": read.get(BUILDS, 0.0), "distribution": sum(read.get(name, 0.0) for name in OTHERS)}


# The figures

def _apart(table):
    """The processes that are no task's by their name, by what they are."""
    found = {"machine": {}, "docker": {}, "antivirus": {}, "system": {}}
    for pid, one in table.items():
        kind = "machine" if MACHINE.match(one.name) else "docker" if DOCKER.match(one.name) else \
            "antivirus" if ANTIVIRUS.match(one.name) else "system" if SYSTEM.match(one.name) else None
        if kind:
            found[kind][pid] = one
    return found


def _roots(table, name):
    """The pids of the programs of this name that neither another of it nor Docker started."""
    def by(one):
        parent = table.get(one.parent)
        return parent.name if parent else ""
    return [pid for pid, one in table.items() if one.name.lower() == name and by(one).lower() != name
            and not DOCKER.match(by(one))]


def _lines(table, pids):
    """Each of these programs with those that started it, nearest first, every one as its pid and when it started: a
    client that lived between two readings of a task is known by the program of the task that started it."""
    found = []
    for pid in sorted(pids):
        line, one = [], table.get(pid)
        while one and [pid, one.started] not in line:
            line.append([pid, one.started])
            pid, parent = one.parent, table.get(one.parent)
            # A pid handed out again is no parent of what started before it.
            one = parent if parent and parent.started <= one.started else None
        found.append(line)
    return found


class Source:
    """What a reading is made of, each as this machine gives it."""
    table, busy, clients, inner = map(staticmethod, (windows_table, windows_busy, windows_clients, inner))

    def __init__(self):
        self.engine = Engine()


def _shared(used, whole, counted):
    """`used`, seconds by what used them inside the virtual machine, as parts of the `whole` it took of the processor,
    and what is left of that. Its own work goes to each by what it used, up to `MOST`, and only where all in it is
    `counted`: with a build unseen, a small container would be given the build's."""
    total = sum(used.values())
    factor = min(whole / total, MOST if counted else 1.0) if total else 0.0
    return {key: value * factor for key, value in used.items()}, max(0.0, whole - total * factor)


def _runner_of(group, runners, jobs, kept, homes, engine):
    """The runner whose job started a group, by the directory it mounts or a connection held to a port of it."""
    key = group[0].group
    # The runner may be gone, or on its next job, while what the job started is still up.
    on = {name: "{repo}:{branch}:{pr}".format(**jobs[name]) for name in runners}
    # Kept by the container and not the group: a project the next job raises anew has the old name and new containers.
    mounted = {name for name in runners for each in group
               if any(at == homes[name] or at.startswith(f"{homes[name]}/") for at in each.places)
               and kept["runners"].setdefault(each.id, f"{name}:{on[name]}") == f"{name}:{on[name]}"}
    if mounted:
        return min(mounted)
    was = kept["runners"].get(key)
    for name, job in on.items():
        if was == f"{name}:{job}":
            return name
    ports = frozenset().union(*(each.ports for each in group))
    if any(at[1:2] == ":" for each in group for at in each.places) or not ports or kept["tries"].get(key, 0) >= TRIES:
        return None
    kept["tries"][key] = kept["tries"].get(key, 0) + 1
    for name, one in runners.items():
        if name not in kept["remotes"]:
            kept["remotes"][name] = engine.remotes(one)
        if ports & kept["remotes"][name]:
            kept["runners"][key] = f"{name}:{on[name]}"
            return name
    return None


def take(kept, at, source=None):
    """The next reading after `kept`, whose `now` is None where there is nothing to count from."""
    source = source or Source()
    table, busy = source.table(), source.busy()
    apart, inside = _apart(table), None
    try:
        containers = source.engine.containers() if apart["machine"] else []
        inside = source.inner() if apart["machine"] else None
    except (OSError, ValueError, LookupError):
        # Docker is not up, as where another distribution runs alone. The reading says so by its `engine`.
        containers = None
    now = {
        "at": at,
        "busy": busy,
        "apart": {kind: {str(pid): [one.name, one.started, one.cpu] for pid, one in those.items()}
                  for kind, those in apart.items()},
        "containers": None if containers is None else {one.id: one.cpu for one in containers},
        "inside": inside}
    # Whose each container is stands over a sleep, and over a reading the engine did not answer.
    lasting = {name: dict(kept.get(name) or {}) for name in ("runners", "tries", "holders")}
    was, next_one = kept.get("was"), {"at": at, "was": now, "now": None, **lasting}
    if not was or not 0 < at - was["at"] <= GAP:
        return next_one
    span = at - was["at"]
    threads = {}
    for kind, those in apart.items():
        before = {int(pid): Taken(*one) for pid, one in was["apart"].get(kind, {}).items()}
        threads[kind] = sum(since(before, those).values()) / span
    memory = {kind: sum(one.memory for one in those.values()) for kind, those in apart.items()}
    works = []
    left, held = threads["machine"], 0
    if containers is not None:
        seen = {"remotes": {}, **lasting}
        works, left = _works(was, now, containers, table, threads["machine"], seen, source)
        held = sum(work["memory"] for work in works)
        live = {key for one in containers for key in (one.group, one.id)}
        for name in lasting:
            next_one[name] = {key: value for key, value in lasting[name].items() if key in live}
    whole = memory["machine"] + memory["docker"]
    works += [
        _work("docker", "docker", left + threads["docker"], max(0, whole - held)),
        *(_work(kind, kind, threads[kind], memory[kind]) for kind in ("antivirus", "system"))]
    next_one["now"] = {
        "busy": max(0.0, busy - was["busy"]) / span,
        "docker": threads["machine"] + threads["docker"],
        "docker_memory": whole,
        # Whether the engine told its containers: with none told, a task's figure is its executor's alone.
        "engine": containers is not None,
        "works": works}
    return next_one


def _work(kind, key, threads, memory=0, name="", **owner):
    return {"kind": kind, "key": key, "name": name, "threads": threads, "memory": memory, **owner}


def _works(was, now, containers, table, whole, seen, source):
    """What each runner's job, group of containers, build and other distribution took, with what tells whose it is, and
    the rest of the virtual machine's `whole` threads."""
    span, before = now["at"] - was["at"], was["containers"]

    def rate(one):
        # One met for the first time worked since the last reading only where it was made after it.
        first = 0.0 if before is not None and one.created >= was["at"] - 1 else one.cpu
        return max(0.0, one.cpu - (before or {}).get(one.id, first)) / span
    counted = None not in (was["inside"], now["inside"])
    used = {one.id: rate(one) for one in containers}
    if counted:
        used.update({name: max(0.0, spent - was["inside"][name]) / span for name, spent in now["inside"].items()})
    given, left = _shared(used, whole, counted)
    runners = {one.service: one for one in containers if one.service}
    homes = {name: f"{RUNNER_HOME}{name}" for name in runners}
    jobs = {name: source.engine.job(one) for name, one in runners.items()}
    busy = {name: one for name, one in runners.items() if jobs[name]}
    found = {}
    for name, one in runners.items():
        job = jobs[name] or {"repo": "", "branch": "", "pr": None}
        found[name] = _work(
            "runner",
            f"runner:{name}:{job['branch']}",
            given[one.id],
            one.memory,
            name,
            **job)
    groups, clients = {}, source.clients()
    for one in containers:
        if not one.service:
            groups.setdefault(one.group, []).append(one)
    works = []
    for key, group in groups.items():
        pids = {pid for one in group for port in one.ports for pid in clients.get(port, ())
                if pid in table and not DOCKER.match(table[pid].name) and not table[pid].name.lower().startswith("wsl")}
        runner = None if pids else _runner_of(group, busy, jobs, seen, homes, source.engine)
        threads, memory = sum(given[one.id] for one in group), sum(one.memory for one in group)
        if runner:
            found[runner]["threads"] += threads
            found[runner]["memory"] += memory
        else:
            # Its last holders stand once they ended: a test process ends before its containers do.
            if pids:
                seen["holders"][key] = _lines(table, pids)
            works.append(_work(
                "containers",
                key,
                threads,
                memory,
                key.partition(":")[2] if key.startswith("project:") else group[0].name,
                places=sorted({at for one in group for at in one.places if at[1:2] == ":"}),
                holders=seen["holders"].get(key, [])))
    if used.get("builds", 0.0) >= LITTLE:
        asked = _roots(table, "docker-buildx.exe")
        inside = [name for name, one in busy.items()
                  if any("docker-buildx" in line for line in source.engine.programs(one))]
        if len(inside) == 1 and not asked:
            found[inside[0]]["threads"] += given["builds"]
        else:
            # With several at once nothing says which took how much.
            alone = len(asked) == 1 and not inside
            works.append(_work("builds", "builds", given["builds"], holders=_lines(table, asked) if alone else []))
    elif "builds" in given:
        left += given["builds"]
    if "distribution" in given:
        asked = _roots(table, "wsl.exe")
        works.append(_work(
            "distribution",
            "distribution",
            given["distribution"],
            holders=_lines(table, asked) if len(asked) == 1 else []))
    return [*found.values(), *works], left


class Shared:
    """The one reading of the machine for every `run` on it. Whoever finds it old makes the next one, on a thread of its
    own, so an engine that does not answer holds up no executor; the others go by the file."""

    def __init__(self, home=HOME, take=take):
        self.home, self.take, self.thread, self.told = Path(home), take, None, False

    @property
    def path(self):
        return self.home / "machine.json"

    def _kept(self):
        try:
            kept = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = None
        return kept if isinstance(kept, dict) else {}

    @staticmethod
    def _due(kept, at):
        begun = kept.get("claimed", 0)
        return not 0 <= at - begun < (READ_EVERY - 1 if kept.get("at", 0) >= begun else CLAIM)

    def __call__(self, at):
        """The last reading, None where it is not of now. It asks for the next one and does not wait for it."""
        kept = self._kept()
        if self._due(kept, at) and not (self.thread and self.thread.is_alive()):
            self.thread = threading.Thread(target=self._read, args=(at,), daemon=True)
            self.thread.start()
        return kept.get("now") if abs(at - kept.get("at", 0)) <= GAP else None

    def _read(self, at):
        # Here, since dispatch_run.py imports this module's own reader.
        from dispatch_run import state_lock
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            with state_lock(self.home):
                kept = self._kept()
                if not self._due(kept, at):
                    return
                _write(self.path, json.dumps({**kept, "claimed": at}))
            # Unlocked: another whose turn comes while this one hangs must not hang with it.
            found = json.dumps({**self.take(kept, at), "claimed": at})
            with state_lock(self.home):
                if self._kept().get("claimed") == at:
                    _write(self.path, found)
        except Exception as error:
            if not self.told:
                self.told = True
                print(f"machine load: {type(error).__name__}: {error}", file=sys.stderr)
