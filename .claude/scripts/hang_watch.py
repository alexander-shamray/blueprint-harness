"""A dispatched executor's hung command, noticed by more than silence and ended alone.

`dispatch_run.py run` stands beside each executor and asks `Watch.step` every TRACK seconds while it waits, which
judges once a JUDGE, at no token cost. Why each sign and limit is what it is: docs/commands/dispatch.md, *A hung command*.
"""

import contextlib
import ctypes
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# What an executor is started with, whatever its dispatcher inherited: a conducted night's twelve hours would hold a
# hung foreground command as long. Two hours is the longest wait the runbooks name, `/ship` step 6's.
COMMAND_DEFAULT_MS = 600000
COMMAND_MAX_MS = 7200000
LIMITS = {"BASH_DEFAULT_TIMEOUT_MS": str(COMMAND_DEFAULT_MS), "BASH_MAX_TIMEOUT_MS": str(COMMAND_MAX_MS)}
NOTICE_ENV = "HARNESS_HANG_NOTICE"
TOLD = ".told"

COMMAND_TOOLS = ("Bash", "PowerShell")
# A command is hung only when all three hold: it has stood this long, nothing the session or a subagent of it wrote
# moved for QUIET, and it was idle over the last IDLE_SPAN: its processes, as read, used under IDLE_SHARE of one core,
# and by the system's own total, which also holds those that exited between two reads, under TOTAL_SHARE.
HANG_AFTER = 30 * 60
QUIET = 15 * 60
IDLE_SPAN = 10 * 60
IDLE_SHARE = 0.10
# Measured: above a loop that polls once a second, each pass starting processes, and below a working suite's least.
TOTAL_SHARE = 0.20
# A wait a runbook names stands past COMMAND_MAX_MS before it is judged, so Claude Code's own limit always ends it
# first: a silent wait on CI is never ended here.
WAIT_HANG_AFTER = COMMAND_MAX_MS / 1000 + 15 * 60
NAMED_WAITS = re.compile(r"\bgh\s+pr\s+checks\b|\bpr-checks\.sh\b|\bgh\s+run\s+watch\b|\brun-local-suites\b"
                         r"|--watch\b|\bheavy_work\.py\s+take\b|\bgh_limit\.py\s+wait\b")
# A background wait on one pull request's checks, the runbook's and the read it replaced, its number first. It is ended
# once it has outlived every run of that pull request by this long: nothing it could still wait for is coming.
CHECKS_WAIT = re.compile(r"(?:\bgh\s+pr\s+checks|\bpr-checks\.sh)\s+([1-9][0-9]{0,8})\b")
CHECKS_OVER = 15 * 60
# What may stand beside that wait in one command line and is no work of its own: it shows or keeps the wait's answer.
STEPS = re.compile(r"&&|\|\|?|;|\n|(?<!>)&(?!>)")
SHOWS = re.compile(r"\s*(?:(?:echo|printf|cat|sort|uniq|cut|head|tail|grep|tee|exit|true|:)(?:\s|$)|\w+=\S*\s*$|$)")
# An executor that hangs this often, or writes nothing for SILENT_AFTER once its command was ended, is ended itself,
# and `absorb` reads its session as a crash.
EXECUTOR_HANGS = 3
SILENT_AFTER = 10 * 60
# An executor whose final turn ended, its Stop hooks run and its result written, exits within seconds as a rule; one
# still alive with nothing written for this long is ended, so its pair is free for the next group.
LINGER_GRACE = 60
STOP_SUMMARY = "stop_hook_summary"
# A command's own processes start within seconds of its tool call; one started before is the session's, an MCP
# server's or another command's.
SPAWN_BEFORE = 5.0
SPAWN_AFTER = 30.0
START_TOLERANCE = 2.0
# `Watch.step` is asked every TRACK seconds and judges once a JUDGE: each ask records every process under the
# executor, so an orphan's parent that lived between two judgements is still known to have been the command's.
TRACK = 5.0
JUDGE = 60.0
# How many times end_tree reads the table again for a child a stopped process started before it stopped.
SWEEPS = 10
# What Claude Code runs a command under, and the npm shim a Windows `claude.cmd` starts first.
SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "pwsh", "powershell"})
SHIMS = frozenset({"cmd"})
TAIL = 4 << 20
TOOL_USE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
MOVED = re.compile(
    r"^Command (?:did not complete within its \d+s timeout and )?was moved to the background \(ID: ",
    re.M)
NOTIFIED = re.compile(r"<tool-use-id>([A-Za-z0-9_-]{1,128})</tool-use-id>")


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    started: float
    cpu: float
    name: str = ""


@dataclass(frozen=True)
class Pending:
    id: str
    tool: str
    command: str
    started: float
    message: str = ""


# Processes

def _filetime(value):
    return (value.dwHighDateTime << 32) + value.dwLowDateTime


def _kernel():
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    kernel.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.QueryInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    return kernel


def _times(kernel, handle):
    """(started in epoch seconds, CPU seconds) of an open process handle, or None."""
    from ctypes import wintypes
    created, exited, system, user = (wintypes.FILETIME() for _ in range(4))
    if not kernel.GetProcessTimes(handle, *map(ctypes.byref, (created, exited, system, user))):
        return None
    # A FILETIME counts 100 ns from 1601, the epoch from 1970.
    return _filetime(created) / 1e7 - 11644473600, (_filetime(system) + _filetime(user)) / 1e7


def _windows_processes():
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260)]

    kernel = _kernel()
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return {}
    rows = []
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            rows.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile))
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    found = {}
    for pid, ppid, name in rows:
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            # A process this user may not query cannot be known by its start time, so it is none of an executor's.
            continue
        try:
            times = _times(kernel, handle)
        finally:
            kernel.CloseHandle(handle)
        if times:
            found[pid] = Proc(pid, ppid, *times, name)
    return found


def _clock(text):
    """Seconds in ps's `[[dd-]hh:]mm:ss[.ff]`, as etime and time print them on Linux and macOS."""
    days, _, rest = text.rpartition("-")
    seconds = 0.0
    for part in rest.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds + (int(days) * 86400 if days else 0)


def _posix_processes():
    try:
        done = subprocess.run(
            ["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "etime=", "-o", "time=", "-o", "comm="],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60)
    except (OSError, subprocess.SubprocessError):
        return {}
    current, found = time.time(), {}
    for line in done.stdout.splitlines():
        try:
            pid, ppid, elapsed, cpu, name = line.split(None, 4)
            found[int(pid)] = Proc(int(pid), int(ppid), current - _clock(elapsed), _clock(cpu), name)
        except ValueError:
            continue
    return found


def processes():
    """Every process this user can read, by pid; empty where none can be listed."""
    return _windows_processes() if os.name == "nt" else _posix_processes()


def birth(pid):
    """The start of a process as the system itself keeps it, a text that stays the same while the process lives; None
    where it cannot be read, and on Windows, whose table already holds it. Linux counts it from the boot, so the boot's
    own id is in it."""
    if os.name == "nt":
        return None
    try:
        if sys.platform.startswith("linux"):
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
            boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
            # The 22nd field; the name before the last ")" may hold spaces.
            return f"{boot} {stat.rpartition(')')[2].split()[19]}"
        done = subprocess.run(
            ["ps", "-p", str(pid), "-o", "lstart="],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
        return " ".join(done.stdout.split()) or None
    except (OSError, IndexError, subprocess.SubprocessError):
        return None


def descendants(procs, root):
    """`root` and every process under it. A child is one started after its parent: a parent pid alone may be a
    process that exited and whose pid was handed out again, and a process then started under it is nobody's child
    here."""
    children = {}
    for proc in procs.values():
        children.setdefault(proc.ppid, []).append(proc)
    found, queue = {}, [procs[root]] if root in procs else []
    while queue:
        proc = queue.pop()
        if proc.pid in found:
            continue
        found[proc.pid] = proc
        queue += [child for child in children.get(proc.pid, ())
                  if child.pid != proc.pid and child.started >= proc.started - START_TOLERANCE]
    return found


def _kind(name):
    return Path(name.replace("\\", "/")).name.lower().lstrip("-").removesuffix(".exe")


def _host(under, executor):
    """Claude Code among the processes `under` the executor: it, or the one process its Windows shim started."""
    host = executor
    while host in under and _kind(under[host].name) in SHIMS:
        children = [proc.pid for proc in under.values() if proc.ppid == host and proc.pid != host]
        if len(children) != 1:
            break
        host = children[0]
    return host


def command_tree(procs, executor, group, calls=()):
    """The processes of `group`'s commands, the standing foreground calls of one message: each shell Claude Code started
    within seconds of one of them, and everything under it. Claude Code is the executor, or the one process its Windows
    shim started; the executor, its MCP servers, what those start and every earlier command are left out. A shell
    nearer another of `calls`, the session's standing calls with their start times, is that call's: another message's,
    or a background one's."""
    under = descendants(procs, executor)
    host, own = _host(under, executor), {call.id for call in group}

    def theirs(proc):
        near = [abs(call.started - proc.started) for call in group
                if call.started - SPAWN_BEFORE <= proc.started <= call.started + SPAWN_AFTER]
        return near and not any(call.id not in own and abs(call.started - proc.started) < min(near) for call in calls)

    roots = [pid for pid, proc in under.items() if proc.ppid == host and pid != host and _kind(proc.name) in SHELLS
             and theirs(proc)]
    tree = {}
    for pid in roots:
        tree.update(descendants(under, pid))
    return tree


def running(group, message, tree):
    """The calls of `group` whose shells stand: of `message`, every standing call of the group's message, the first as
    many as `tree`, theirs together, has shells. The shells of one message all start once it has streamed, so nothing
    ties one to its call; but Claude Code starts them in order, and a command it does not run beside another waits for
    the one before it. A background call without a shell is over, so a shell left is a foreground call's."""
    started = {call.id for call in message[:sum(proc.ppid not in tree for proc in tree.values())]}
    return [call for call in group if call.id in started] or group[:1]


def background_tree(procs, executor, pending, answered, job):
    """The processes of a background call: each shell Claude Code started between the call and its answer, which
    comes as the shell starts, and everything under it. A shell starts only once the whole message has streamed, so
    nearness to the call would give it to a later one of the same message. An msys `exec` leaves the script such a
    shell runs an orphan, so a shell of `job`, the executor's own processes, started just after one is its too."""
    under = descendants(procs, executor)
    host, until = _host(under, executor), (answered or pending.started + SPAWN_AFTER) + START_TOLERANCE
    roots = [proc for pid, proc in under.items() if proc.ppid == host and pid != host and _kind(proc.name) in SHELLS
             and pending.started - SPAWN_BEFORE <= proc.started <= until]
    roots += [proc for proc in job.values() if proc.ppid not in procs and _kind(proc.name) in SHELLS
              and any(0 <= proc.started - root.started <= SPAWN_BEFORE for root in roots)]
    tree = {}
    for proc in roots:
        tree.update(descendants(procs, proc.pid))
    return tree


def orphans(procs, pending, seen, lineage=None):
    """Processes started since the call whose parent has exited and was read in the command's tree, `seen`, or
    descends through `lineage`, every process once read under the executor, from one that was. An msys `exec` on
    Windows leaves a command's own process so, out of every tree; it is counted for the idle sign, so a busy one is
    never read as idle, but never ended. Another executor's orphan is never this command's."""
    lineage = lineage or {}

    def tied(proc):
        walked = set()
        while proc.ppid not in seen:
            parent = lineage.get(proc.ppid)
            if parent is None or parent.pid in walked or proc.started < parent.started - START_TOLERANCE:
                return False
            walked.add(parent.pid)
            proc = parent
        return True

    return {pid: proc for pid, proc in procs.items()
            if proc.ppid not in procs and proc.started >= pending.started - SPAWN_BEFORE and tied(proc)}


@contextlib.contextmanager
def _opened(kernel, proc, access):
    """A handle to `proc` with `access`, or None where it cannot be had or the pid is another process's by now. The
    handle holds the process, so the one whose start time matched is the one acted on."""
    handle = kernel.OpenProcess(access | 0x1000, False, proc.pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    try:
        times = _times(kernel, handle) if handle else None
        yield handle if times and abs(times[0] - proc.started) <= START_TOLERANCE else None
    finally:
        if handle:
            kernel.CloseHandle(handle)


def _end_windows(proc):
    kernel = _kernel()
    with _opened(kernel, proc, 0x1) as handle:  # PROCESS_TERMINATE
        return bool(handle and kernel.TerminateProcess(handle, 1))


def _signal(proc, number):
    try:
        os.kill(proc.pid, number)
    except OSError:
        return False
    return True


def _end_posix(ordered, read):
    """Stop each process still the one recorded, then each child a stopped one started before it stopped, until a
    read finds none; then kill them all, children first. A stopped process starts nothing and keeps its children its
    own, where a killed one's go to init, out of reach of any parent pid. Killed first, it would hand init a child still
    stopped, and macOS can answer that with SIGHUP to every process of its group, which may be this one's own."""
    now, stopped = read(), {}
    found = [proc for proc in ordered
             if proc.pid in now and abs(now[proc.pid].started - proc.started) <= START_TOLERANCE]
    for _ in range(SWEEPS):
        stopped.update((proc.pid, proc) for proc in found if _signal(proc, signal.SIGSTOP))
        found = [proc for proc in read().values() if proc.ppid in stopped and proc.pid not in stopped
                 and proc.started >= stopped[proc.ppid].started - START_TOLERANCE]
        if not found:
            break
    return [proc for proc in reversed(stopped.values()) if _signal(proc, signal.SIGKILL)]


def end_tree(tree, read=processes):
    """End each process of `tree` that is still the one recorded, by pid and start time, and any child one of them
    started meanwhile: on Windows parents first, so none starts another, and such a child by its parent's pid once the
    parents are ended; on Linux and macOS by stopping the tree, parents first, before any of it is killed. Returns the
    processes ended."""
    def depth(proc):
        steps, seen = 0, {proc.pid}
        while proc.ppid in tree and proc.ppid not in seen:
            proc = tree[proc.ppid]
            seen.add(proc.pid)
            steps += 1
        return steps

    ordered = sorted(tree.values(), key=depth)
    if os.name != "nt":
        return _end_posix(ordered, read)
    ended = [proc for proc in ordered if _end_windows(proc)]
    gone = {proc.pid: proc for proc in ended}
    late = [proc for proc in read().values() if proc.ppid in gone and proc.pid not in tree
            and proc.started >= gone[proc.ppid].started - START_TOLERANCE]
    return ended + [proc for proc in late if _end_windows(proc)]


# What the system counts, exited processes included

class Job:
    """A Windows job object `executor` is put in as it starts: whatever it starts after that is in it too, and its
    total keeps what each used once it has exited. A command's own processes would join too late, since `py.exe` puts
    its Python in a job of its own, and a process in another job is refused; one made inside this job is not. It sets
    no limit, breakaway included, since an msys process leaves a job that lets it, and its end ends nothing."""

    class Pids(ctypes.Structure):
        _fields_ = [("assigned", ctypes.c_uint32), ("listed", ctypes.c_uint32), ("pids", ctypes.c_size_t * 8192)]

    def __init__(self, executor):
        self.kernel = _kernel()
        self.handle = self.kernel.CreateJobObjectW(None, None)
        found = processes().get(executor)
        self.held = found is not None and self._take(found)
        # What it started before it joined.
        for proc in descendants(processes(), executor).values():
            self._take(proc)

    def _take(self, proc):
        with _opened(self.kernel, proc, 0x101) as handle:  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
            return bool(handle and self.kernel.AssignProcessToJobObject(self.handle, handle))

    def _ask(self, number, answer):
        return self.kernel.QueryInformationJobObject(
            self.handle,
            number,
            ctypes.byref(answer),
            ctypes.sizeof(answer),
            None)

    def spent(self, procs, tree):
        """(CPU seconds of every process ever in the job, those of `procs` in it now), or None where it holds no
        executor. The command's are the total's less the live others'."""
        # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, user and kernel time in 100 ns first, then the process id list.
        times, members = (ctypes.c_longlong * 6)(), self.Pids()
        if not self.held or not self._ask(1, times) or not self._ask(3, members):
            return None
        held = members.pids[:members.listed]
        return (times[0] + times[1]) / 1e7, {pid: procs[pid] for pid in held if pid in procs}


def _linux_spent(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()
    except OSError:
        return 0.0
    # utime, stime, cutime and cstime, the 14th to the 17th; the name before the last ")" may hold spaces.
    return sum(map(int, fields[11:15])) / os.sysconf("SC_CLK_TCK")


def _macos_spent(pid):
    system = ctypes.CDLL(None)
    # rusage_info_v1 in 64-bit words: a uuid of two, then its user and system time; its children's are at 12 and 13.
    # They count the machine's own ticks.
    words, base = (ctypes.c_uint64 * 18)(), (ctypes.c_uint32 * 2)()
    if system.proc_pid_rusage(pid, 1, words) or system.mach_timebase_info(base):
        return 0.0
    return (words[2] + words[3] + words[12] + words[13]) * base[0] / base[1] / 1e9


class Waited:
    """Linux's and macOS's own total: each process holds what the children it waited for used, theirs included, so a
    command's tree holds the command's and nobody else's."""

    def __init__(self, executor):
        pass

    def spent(self, procs, tree):
        return sum(map(_macos_spent if sys.platform == "darwin" else _linux_spent, tree)), {}


Account = Job if os.name == "nt" else Waited


# The session's own record

def _stamp(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError, TypeError):
        return None


def _tail_lines(path, tail):
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - tail))
            data = handle.read()
    except OSError:
        return []
    # Not `splitlines`, which also cuts at U+0085, U+2028 and U+2029: a JSON string may hold them raw.
    lines = data.decode("utf-8", errors="replace").split("\n")
    return lines[1:] if size > tail else lines


def pending_commands(path, tail=TAIL):
    """Each foreground command the transcript at `path` started and holds no result for, oldest first. A tool result
    comes after its call, so a call in the tail has its result there too."""
    calls, answered, background = command_calls(path, tail)
    return [call for key, call in calls.items() if key not in answered and key not in background]


def _moved(result, content):
    """Whether a foreground call past its limit was answered and goes on in the background. The session's own record
    has a field for it; a subagent's has none, so its text is read, which a command's output may hold too."""
    if result is not None:
        return isinstance(result, dict) and bool(result.get("backgroundTaskId"))
    parts = content if isinstance(content, list) else [{"text": content}]
    return any(MOVED.search(part["text"]) for part in parts
               if isinstance(part, dict) and isinstance(part.get("text"), str))


def command_calls(path, tail=TAIL):
    """Every command call in the transcript's tail by id, when each answered id was, None where its record gives no
    time, and the ids run in the background, from the start or once moved there."""
    calls, answered, background = {}, {}, set()
    for line in _tail_lines(path, tail):
        try:
            record = json.loads(line)
            parts = record["message"]["content"]
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
        for part in parts if isinstance(parts, list) else ():
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_result" and isinstance(part.get("tool_use_id"), str):
                answered[part["tool_use_id"]] = _stamp(record.get("timestamp"))
                if _moved(record.get("toolUseResult"), part.get("content")):
                    background.add(part["tool_use_id"])
                continue
            given = part.get("input")
            if (part.get("type") != "tool_use" or part.get("name") not in COMMAND_TOOLS or not isinstance(given, dict)
                    or not isinstance(given.get("command"), str) or not TOOL_USE_ID.fullmatch(str(part.get("id")))):
                continue
            started = _stamp(record.get("timestamp"))
            if started is not None:
                calls[part["id"]] = Pending(
                    part["id"],
                    part["name"],
                    given["command"],
                    started,
                    str(record["message"].get("id") or part["id"]))
                if given.get("run_in_background") is True:
                    background.add(part["id"])
    return calls, answered, background


def notified(path, tail=TAIL):
    """The ids of the background calls the transcript's tail says are over: each ends with a notification, queued and
    then given to the session, as text no tool result or assistant's message is read for."""
    found = set()
    for line in _tail_lines(path, tail):
        try:
            record = json.loads(line)
            given = record["content"] if record.get("type") == "queue-operation" else record["message"]["content"]
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
        if isinstance(given, str) and record.get("type") != "assistant" and "<task-notification>" in given:
            found.update(NOTIFIED.findall(given))
    return found


def standing_calls(path, tail=TAIL):
    """The calls that may still hold a shell. One that is over, answered and not in the background, holds none, so it
    cannot take a shell nearer to it than to the standing call of the same message, whose shells all start once the
    message has streamed."""
    calls, answered, background = command_calls(path, tail)
    over = (answered.keys() - background) | (notified(path, tail) if background else set())
    return [call for key, call in calls.items() if key not in over]


def turn_ended(path, tail=TAIL):
    """Whether the transcript's last turn has ended: its last message is the assistant's, with no tool call, and its
    Stop hook summary follows it. A turn a background task, a plugin or a blocking Stop hook started again writes a
    message after the summary."""
    last = []
    for line in _tail_lines(path, tail):
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(record, dict):
            continue
        if record.get("type") in ("user", "assistant") or (record.get("type") == "system"
                                                          and record.get("subtype") == STOP_SUMMARY):
            last = [*last[-1:], record]
    if len(last) < 2 or last[1].get("type") != "system" or last[0].get("type") != "assistant":
        return False
    message = last[0].get("message")
    parts = message.get("content") if isinstance(message, dict) else None
    return isinstance(parts, list) and not any(isinstance(p, dict) and p.get("type") == "tool_use" for p in parts)


def session_files(transcript):
    """The session's transcript and every file its subagents wrote, under the folder named as the session."""
    found = [Path(transcript)]
    folder = Path(transcript).with_suffix("")
    if folder.is_dir():
        found += [path for path in folder.rglob("*") if path.is_file()]
    return found


def last_write(paths):
    stamps = []
    for path in paths:
        try:
            stamps.append(os.stat(path).st_mtime)
        except OSError:
            continue
    return max(stamps, default=None)


def checks_waited(command):
    """The pull request whose checks `command` does nothing but wait on, or None. A step not known to be idle, a guard
    or a suite after the wait, makes it work; so does a spelling this cannot split, such as a quoted separator."""
    waits = [step for step in STEPS.split(command) if not SHOWS.match(step)]
    named = CHECKS_WAIT.search(waits[0]) if len(waits) == 1 else None
    return int(named[1]) if named else None


def limit_for(command):
    return WAIT_HANG_AFTER if NAMED_WAITS.search(command) else HANG_AFTER


def notice_text(pending, stood):
    return (f"dispatch_run ended this {pending.tool} command as hung after {round(stood / 60)} min: it had stood "
            f"past its limit, nothing in the session moved for {QUIET // 60} min and over {IDLE_SPAN // 60} min its "
            f"processes used under {IDLE_SHARE:.0%} of one core, and under {TOTAL_SHARE:.0%} with those that exited "
            "where the system counts them. It did not fail: it proves nothing, so do not count it as a result. Find why "
            "it hung, then fix the defect or file it, as /ship says of a command ended as hung.")


def _notice_for(path, key):
    return Path(f"{path}.{key}")


def write_notice(path, pending, stood):
    """The notice `.claude/hooks/hang-notice.sh` hands the executor beside the ended command's result, a file of that
    command's own, named by its id, since two of one message end together: the text JSON-escaped on one line, written
    whole or not at all."""
    text = json.dumps(notice_text(pending, stood), ensure_ascii=True)[1:-1]
    own = _notice_for(path, pending.id)
    staged = Path(f"{own}.new")
    staged.write_text(f"{text}\n", encoding="ascii", newline="\n")
    os.replace(staged, own)


def _told(path, key):
    return Path(f"{_notice_for(path, key)}{TOLD}").is_file()


class Watch:
    """One executor's commands, read every step and judged once a JUDGE. `find` names the session's transcript or None;
    `read` lists processes; a step that fails to read either judges nothing. `done` says whether the executor's result
    is written, and `over(pr, by)` whether every run of a pull request had completed by then; without the one no
    executor past its final turn is ended, without the other no background wait. `account` makes, for the executor,
    what totals a command's CPU with its exited processes' in."""

    def __init__(self, executor, find, notice, read=processes, done=None, account=Account, over=None):
        self.executor, self.find, self.notice, self.read, self.done = executor, find, notice, read, done
        self.over = over
        self.samples, self.hangs, self.ended, self.lingered = {}, [], None, None
        # How often something hung: two commands of one message that hung together are once.
        self.times = 0
        self.account = None
        # Made here, as the executor starts. The reads alone judge without it, and the executor outweighs it.
        with contextlib.suppress(Exception):
            self.account = account(executor)
        # Each message's tree pids, as read at every judgement, which ties an orphan to its commands.
        self.seen = {}
        # Every process read under the executor at any step, by pid: one that has exited still names its parent.
        self.lineage = {}
        self.last_end = self.judged = None
        # When the machine last woke from a sleep, set by the caller: nothing could move in one, so every silence and
        # stand is counted from there at the earliest.
        self.woke = 0.0

    def _idle(self, key, current, procs, measured):
        """Whether the processes in `measured` used under IDLE_SHARE of a core since a reading at least IDLE_SPAN old,
        and the system's total of the command under TOTAL_SHARE. Between each two readings a process counts what it
        used since the first, or all it used where it started since: a sum over the tree would fall when a busy child
        exits, and read a working build as idle. One that started and exited between them is in the total alone."""
        reading = dict(measured)
        total = self.account and self.account.spent(procs, measured)
        samples = [sample for sample in self.samples.get(key, [])
                   if current - sample[0] <= IDLE_SPAN * 2 and sample[0] >= self.woke]
        samples.append((current, reading, total))
        self.samples[key] = samples
        start = max((at for at, sample in enumerate(samples) if current - sample[0] >= IDLE_SPAN), default=None)
        if start is None:
            return False

        def since(earlier, proc):
            was = earlier.get(proc.pid)
            same = was is not None and abs(was.started - proc.started) <= START_TOLERANCE
            return max(0.0, proc.cpu - was.cpu) if same else proc.cpu

        pairs = list(zip(samples[start:], samples[start + 1:]))
        used = sum(since(earlier, proc) for (_, earlier, _), (_, later, _) in pairs for proc in later.values())
        spent = 0.0
        for (_, _, earlier), (_, reading, later) in pairs:
            if earlier and later:
                others = sum(since(earlier[1], proc) for pid, proc in later[1].items() if pid not in reading)
                # It falls only where a process left a total uncounted, such as one handed to init.
                spent += max(0.0, later[0] - earlier[0] - others)
        span = current - samples[start][0]
        return used < IDLE_SHARE * span and spent < TOTAL_SHARE * span

    def _end_executor(self, procs, why):
        tree = descendants(procs, self.executor)
        ended = end_tree(tree, self.read)
        if ended:
            self.ended = why
        return bool(ended)

    def step(self, current):
        if self.ended or self.lingered:
            return
        procs = self.read()
        if self.executor not in procs:
            return
        self.lineage.update(descendants(procs, self.executor))
        if self.judged is not None and current - self.judged < JUDGE:
            return
        transcript = self.find()
        if transcript is None:
            return
        self.judged = current
        files = session_files(transcript)
        wrote = last_write(files) or 0.0
        silent = current - max(wrote, self.woke)
        # The result is asked last: a turn still going costs no read of it.
        if silent >= LINGER_GRACE and self.done is not None and turn_ended(transcript) and self.done():
            if end_tree(descendants(procs, self.executor), self.read):
                self.lingered = (f"it stayed alive {round(silent)} s after its final turn's Stop hooks ran and its "
                                 "result was written")
            return
        for hang in self.hangs:
            hang["told"] = hang["told"] or _told(self.notice, hang["id"])
        if self.last_end is not None and wrote > self.last_end:
            # It went on: a later silence is a wait of its own, judged as any other.
            self.last_end = None
        if self.last_end is not None and current - max(self.last_end, self.woke) >= SILENT_AFTER:
            if self._end_executor(
                procs,
                f"it wrote nothing for {SILENT_AFTER // 60} min after its hung command "
                "was ended"
            ):
                return
        quiet = silent >= QUIET
        transcripts = [path for path in files if path.suffix == ".jsonl"]
        calls = [call for path in transcripts for call in standing_calls(path)]
        recorded = {hang["id"] for hang in self.hangs}
        for path in transcripts:
            messages = {}
            for pending in pending_commands(path):
                if pending.id not in recorded:
                    messages.setdefault(pending.message, []).append(pending)
            for message, group in messages.items():
                # Judged and ended together: which of a message's shells is which call's cannot be read.
                tree = command_tree(procs, self.executor, group, calls)
                if not tree:
                    continue
                seen = self.seen.setdefault(message, set())
                seen.update(tree)
                idle = self._idle(message, current, procs, {**tree, **orphans(procs, group[0], seen, self.lineage)})
                standing = [call for call in calls if call.message == message and call.id not in recorded]
                hung = running(group, standing, command_tree(procs, self.executor, standing, calls))
                limit = max(limit_for(call.command) for call in hung)
                if current - max(hung[-1].started, self.woke) < limit or not quiet or not idle:
                    continue
                self._hung(procs, hung, tree, current)
                if self.ended:
                    return
        if quiet and self.over is not None:
            self._outlived(procs, transcripts, current)

    def _outlived(self, procs, transcripts, current):
        """End a background wait on checks that is the session's only open command and has outlived its runs."""
        ended, found = {hang["id"] for hang in self.hangs}, []
        for path in transcripts:
            calls, answered, background = command_calls(path)
            over = ended | notified(path)
            for key, pending in calls.items():
                if key not in background and key not in answered:
                    return
                if key in background and key not in over:
                    tree = background_tree(procs, self.executor, pending, answered.get(key), self._job(procs))
                    if tree:
                        found.append((pending, tree))
        if len(found) != 1:
            return
        pending, tree = found[0]
        named = checks_waited(pending.command)
        if named and current - max(pending.started, self.woke) >= CHECKS_OVER and self.over(
            named,
            current - CHECKS_OVER
        ):
            self._hung(
                procs,
                [pending],
                tree,
                current,
                "it was a background wait on checks, and every run of "
                f"pull request #{named} had been over for {CHECKS_OVER // 60} min")

    def _job(self, procs):
        """The processes the system counts as the executor's, orphans among them, where it says; else none."""
        counted = self.account and self.account.spent(procs, {})
        return counted[1] if counted else {}

    def _hung(self, procs, hung, tree, current, followed=None):
        """End the `hung` commands, whose processes `tree` holds, or the executor on its last allowed hang. Where
        nothing could be ended, nothing is recorded, so the calls are judged again at the next judgement. `followed` is
        a background wait's: its end wakes the session, and no hook hands that a notice, so none is written."""
        def record(count, followed):
            self.times += 1
            self.hangs += [self._record(call, current - call.started, count, current, followed) for call in hung]

        if self.times + 1 >= EXECUTOR_HANGS:
            why = f"its commands hung {EXECUTOR_HANGS} times"
            if self._end_executor(procs, why):
                record(len(tree), "the executor was ended: " + why)
            return
        # Written first, so each notice is waiting when its ended call's result reaches the hook.
        if followed is None:
            for call in hung:
                write_notice(self.notice, call, current - call.started)
        ended = end_tree(tree, self.read)
        if not ended:
            if followed is None:
                for call in hung:
                    _notice_for(self.notice, call.id).unlink(missing_ok=True)
            return
        record(len(ended), followed)
        self.last_end = current

    @staticmethod
    def _record(pending, stood, count, current, followed):
        return {
            "id": pending.id,
            "tool": pending.tool,
            "command": pending.command,
            "seconds": round(stood),
            "processes": count,
            "ended": datetime.fromtimestamp(current).astimezone().isoformat(),
            "told": False,
            "followed": followed}

    def report(self):
        """The hangs as `run` writes them into the session record."""
        return [{key: value for key, value in hang.items() if key != "id"} | {
            "followed": hang["followed"] or ("the executor was told and went on" if hang["told"]
                                             else "the executor was not told")} for hang in self.hangs]
