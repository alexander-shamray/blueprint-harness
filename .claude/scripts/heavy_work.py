"""One lock for the machine's heavy work, a whole Compose stack or a load run, over every repository on it.

Usage: py -3.14 .claude/scripts/heavy_work.py take stack|load, release or status. Exit 2 is a refusal, and 3 a `take`
that waited to WAIT_LIMIT and took nothing. Why it is shaped so is docs/commands/ship.md's, *Step 2: a whole stack*.
"""

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from statistics import median

import hang_watch
from dispatch_board import Refusal, _write, git_bash, main_checkout, one_line, path_which, run_bounded
from dispatch_run import RESULT_ENV, alive, state_lock

# Outside every checkout, since the lock is the machine's and not a repository's.
HOME = Path.home() / ".claude" / "heavy-work"
KINDS = {"stack": "a whole stack", "load": "a load run"}
# The only names a take-down is ever given: made here, so no stack a person raised can carry one.
PROJECT = re.compile(r"harness-heavy-[0-9a-f]{12}")
# What the work counts as beside the seat its executor holds.
SEATS = 2
WAIT_LIMIT, POLL = 3600, 30
# How long each of a take-down's two steps may run: the stack's end and the removal of its images.
DOWN_TIMEOUT = 300
SESSIONS = frozenset({"claude", "node"})
SLEEP, CLOCK = time.sleep, time.monotonic

# Past either of these the machine is overloaded and nothing more is started: how many threads wait for a processor, and
# how many seconds a process takes to start, each the median of `SAMPLES`. They were measured on the owner's laptop.
QUEUE_LIMIT, START_LIMIT = 100, 0.3
# A queue counts past its limit only with a second sign, a process start over `START_SLOW` seconds or the processor over
# `USE_FULL` percent busy: a machine working well reads 101 to 120 at times. Without one it counts past `QUEUE_ALONE`.
QUEUE_ALONE, START_SLOW, USE_FULL = 250, 0.2, 95
# How many samples a reading takes, how many seconds apart, and after how many a process start is given up.
SAMPLES, SAMPLE_PAUSE, START_TIMEOUT = 5, 0.4, 5


def stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


# The machine

def machine():
    """The machine's load now, the one place it is read: `use`, the processor's percent busy, `queue`, the threads
    waiting for it, and `start`, the seconds a process takes to start; or `why` there is no reading. `fallback` says why
    `use` is GetSystemTimes' and not the counter's, so it may leave out what a virtual machine uses, as Docker's."""
    if os.name != "nt":
        return {"at": stamp(), "why": "only Windows is read"}
    try:
        return {"at": stamp(), **_sampled()}
    except (Refusal, OSError, AttributeError, subprocess.SubprocessError) as error:
        return {"at": stamp(), "why": one_line(error, 200)}


def _sampled():
    import ctypes
    from ctypes import wintypes
    kernel, pdh = ctypes.WinDLL("kernel32"), ctypes.WinDLL("pdh")

    class Value(ctypes.Structure):
        _fields_ = [("status", wintypes.DWORD), ("large", ctypes.c_longlong)]
    opened = []
    pdh.PdhOpenQueryW.argtypes = (wintypes.LPCWSTR, ctypes.c_size_t, ctypes.c_void_p)
    pdh.PdhAddEnglishCounterW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.c_void_p)
    pdh.PdhGetFormattedCounterValue.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)
    pdh.PdhCollectQueryData.argtypes = pdh.PdhCloseQuery.argtypes = (ctypes.c_void_p,)
    pdh_fmt_large = 0x400

    def counted(code):
        if code:
            raise OSError(f"the processor's counters could not be read: PDH error {code & 0xffffffff:#x}")

    def counter_of(name):
        query, counter = ctypes.c_void_p(), ctypes.c_void_p()
        counted(pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)))
        opened.append(query)
        counted(pdh.PdhAddEnglishCounterW(query, name, 0, ctypes.byref(counter)))
        return query, counter

    def value_of(counter):
        value = Value()
        counted(pdh.PdhGetFormattedCounterValue(counter, pdh_fmt_large, None, ctypes.byref(value)))
        return value.large

    def times():
        idle, system, user = (wintypes.FILETIME() for _ in range(3))
        if not kernel.GetSystemTimes(*map(ctypes.byref, (idle, system, user))):
            raise OSError("the processor's times could not be read")
        return [(each.dwHighDateTime << 32) + each.dwLowDateTime for each in (idle, system, user)]
    # Git's own dash, which each helper and hook starts, as every executor does all day.
    dash, queues, starts = str(Path(git_bash()).parents[1] / "usr" / "bin" / "dash.exe"), [], []
    fallback = None
    try:
        query, length = counter_of(r"\System\Processor Queue Length")
        before = times()
        # The counter followed the physical processors under Hyper-V in every sample taken. It gives the share between
        # two collections, so a query of its own makes that the whole reading's.
        try:
            span, busy = counter_of(r"\Processor(_Total)\% Processor Time")
            counted(pdh.PdhCollectQueryData(span))
        except OSError as error:
            fallback = str(error)
        for _ in range(SAMPLES):
            counted(pdh.PdhCollectQueryData(query))
            queues.append(value_of(length))
            began = time.perf_counter()
            # One that takes longer still is past every limit, and is no failed reading.
            with contextlib.suppress(subprocess.TimeoutExpired):
                run_bounded([dash, "-c", ":"], Path(__file__).resolve().parent, START_TIMEOUT)
            starts.append(time.perf_counter() - began)
            time.sleep(SAMPLE_PAUSE)
        # The system's time holds the idle time.
        idle, system, user = (after - was for after, was in zip(times(), before))
        use = round(100 * (1 - idle / max(1, system + user)))
        if not fallback:
            try:
                counted(pdh.PdhCollectQueryData(span))
                use = value_of(busy)
            except OSError as error:
                fallback = str(error)
    finally:
        for each in opened:
            pdh.PdhCloseQuery(each)
    return {
        "use": use,
        "queue": median(queues),
        "start": round(median(starts), 3),
        **({"fallback": fallback} if fallback else {})}


def queue_limit(read):
    """How many waiting threads this reading may show: fewer where another of its values is a sign of overload too."""
    return QUEUE_LIMIT if read["start"] > START_SLOW or read["use"] > USE_FULL else QUEUE_ALONE


def overload(read):
    """How the reading is past a limit, or None. With no reading there is none to be past."""
    if not isinstance(read, dict) or "why" in read:
        return None
    most = queue_limit(read)
    past = [f"{read['queue']} threads wait for the processor, over {most}"] * (read["queue"] > most)
    past += [f"a process takes {read['start']:.2f} s to start, over {START_LIMIT}"] * (read["start"] > START_LIMIT)
    return f"the machine is overloaded: {' and '.join(past)}" if past else None


# The lock's file

def _load():
    """(the holder's record or None, {waiter: its record})"""
    try:
        kept = json.loads((HOME / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, {}
    except (OSError, ValueError) as error:
        raise Refusal(f"{HOME / 'state.json'} cannot be read, so who holds the lock is unknown: {error}") from None
    holder, waiting = (kept.get("holder"), kept.get("waiting")) if isinstance(kept, dict) else (None, None)
    if holder is not None and not (
            isinstance(holder, dict) and {"id", "who", "since", "project", "result"} <= holder.keys()
            and holder.get("kind") in tuple(KINDS) and type(holder.get("pid")) is int
            and type(holder.get("started")) in (int, float)):
        raise Refusal(f"{HOME / 'state.json'} holds a holder out of shape, so who holds the lock is unknown")
    return holder, waiting if isinstance(waiting, dict) else {}


def _save(holder, waiting):
    _write(HOME / "state.json", json.dumps({"holder": holder, "waiting": waiting}, ensure_ascii=False, indent=1) + "\n")


@contextlib.contextmanager
def _locked():
    try:
        HOME.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise Refusal(f"could not make {HOME}: {error}") from None
    with state_lock(HOME):
        yield


def _dead(holder):
    """Whether the session that took the lock has ended: its pid is no process's, or another's by now. A process that
    lives and cannot be read is taken for the session, so its stack stays."""
    if not alive(holder["pid"]):
        return True
    found = hang_watch.processes().get(holder["pid"])
    return found is not None and not _began(holder, found)


def _began(holder, proc):
    """Whether the live process `proc`, of the holder's pid, is the one that took the lock. Its birth decides where the
    record has one: a table that counts the start back from the clock moves it with the clock."""
    if holder.get("birth"):
        return hang_watch.birth(proc.pid) in (None, holder["birth"])
    return abs(holder["started"] - proc.started) <= hang_watch.START_TOLERANCE


def _session():
    """The Claude Code process this command runs under, whose end is the session's."""
    procs = hang_watch.processes()
    proc, seen = procs.get(os.getpid()), set()
    while proc and proc.pid not in seen:
        if hang_watch._kind(proc.name) in SESSIONS:
            return proc
        seen.add(proc.pid)
        parent = procs.get(proc.ppid)
        proc = parent if parent and parent.started <= proc.started + hang_watch.START_TOLERANCE else None
    raise Refusal("no Claude Code session runs this command, so nothing would say when the lock is over")


def _held_by(holder, me):
    return holder["pid"] == me.pid and _began(holder, me)


def _who():
    """The repository, and an executor's run and group, as `status` names them."""
    name, result = main_checkout(".").name, os.environ.get(RESULT_ENV)
    return f"{name} {Path(result).parent.name} {Path(result).stem}" if result else f"{name}, an attended session"


def _down(project):
    """Take the stack of `project` down, its volumes included, by the name alone: Compose finds what carries it. Then
    remove the images it built, and return why they stay, or None: a stack that is down holds no lock for them."""
    if not isinstance(project, str) or not PROJECT.fullmatch(project):
        raise Refusal(f"{one_line(project, 80)!r} is no project name this lock gave, so nothing was taken down")
    docker = path_which("docker")
    if not docker:
        raise Refusal(f"no docker on PATH, so {project} was not taken down")
    argv = [docker, "compose", "-p", project, "down", "--volumes", "--remove-orphans"]
    # Compose looks for a file here and in every directory above, and takes one COMPOSE_FILE names: a volume such a file
    # names would go too, whoever's it is. With none it goes by the project's label alone.
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("COMPOSE_")}
    try:
        code, _, err = run_bounded(argv, HOME.anchor, DOWN_TIMEOUT, env)
    except (OSError, subprocess.SubprocessError) as error:
        raise Refusal(f"{project} was not taken down: {one_line(error, 200)}") from None
    if code:
        raise Refusal(f"{project} was not taken down: {one_line(err.decode('utf-8', errors='replace'), 200)}")
    # Compose labels each image it builds with its project, and `down --rmi local` skips one with a tag of its own.
    argv = [docker, "image", "prune", "--all", "--force", "--filter", f"label=com.docker.compose.project={project}"]
    try:
        code, _, err = run_bounded(argv, HOME.anchor, DOWN_TIMEOUT, env)
    except (OSError, subprocess.SubprocessError) as error:
        return one_line(error, 200)
    return one_line(err.decode("utf-8", errors="replace"), 200) or f"exit {code}" if code else None


def _end(holder):
    """Take the holder's stack down, free the lock and say so, with why the stack's images stay where they do. The lock
    stays held where the stack may still stand."""
    kept = _down(holder["project"]) if holder["project"] is not None else None
    with _locked():
        now, waiting = _load()
        if now and now["id"] == holder["id"]:
            _save(None, waiting)
    return f"released: {KINDS[holder['kind']]}, {holder['who']}" + (
        f", {holder['project']} taken down" if holder["project"] else "") + (
        f", but its images were not removed: {kept}" if kept else "")


# What a session asks

def _given(holder):
    if holder["project"] is None:
        return f"taken: {KINDS[holder['kind']]}"
    return (f"taken: {KINDS[holder['kind']]}, its project {holder['project']}: raise it with "
            f"`docker compose -p {holder['project']}` and no other name")


def _try(me, kind, who):
    """(the holder's record where this session holds the lock now, else None, why it waits). The load is read only
    where the lock is free, and outside its file's lock, since a reading takes seconds."""
    holder, _ = _load()
    if holder and not _held_by(holder, me) and _dead(holder):
        print(_end(holder), file=sys.stderr, flush=True)
        holder = None
    read = machine() if holder is None else None
    with _locked():
        holder, waiting = _load()
        if holder and _held_by(holder, me):
            # It asks again, or for a stack beside its load run.
            if kind == "stack" and holder["project"] is None:
                holder = {**holder, "kind": kind, "project": _project()}
                _save(holder, waiting)
            return holder, None
        if holder:
            return None, f"{KINDS[holder['kind']]} is held by {holder['who']} since {holder['since']}"
        if overload(read):
            return None, overload(read)
        if read:
            holder = {
                "id": uuid.uuid4().hex,
                "kind": kind,
                "who": who,
                "since": stamp(),
                "pid": me.pid,
                "started": me.started,
                "birth": hang_watch.birth(me.pid),
                "project": _project() if kind == "stack" else None,
                "result": os.environ.get(RESULT_ENV)}
            _save(holder, waiting)
            return holder, None
    # Freed since the first look, so no load was read for it yet.
    return _try(me, kind, who)


def _project():
    return f"harness-heavy-{uuid.uuid4().hex[:12]}"


def _wait_as(key, record):
    """Keep this waiter's record, or drop it with None, and every one nothing renewed for three polls."""
    with _locked():
        holder, waiting = _load()
        waiting = {name: each for name, each in waiting.items() if name != key and _fresh(each)}
        _save(holder, {**waiting, key: record} if record else waiting)


def _fresh(record):
    try:
        return time.time() - record["seen"] < 3 * POLL + 2 * DOWN_TIMEOUT
    except (KeyError, TypeError):
        return False


def take(kind):
    """The line that says the lock is held, once it is; None where WAIT_LIMIT passed first."""
    if kind == "stack" and not path_which("docker"):
        raise Refusal("no docker on PATH, so there is no stack to raise")
    me, who, key, since = _session(), _who(), uuid.uuid4().hex, stamp()
    until, said = CLOCK() + WAIT_LIMIT, None
    try:
        while True:
            try:
                holder, why = _try(me, kind, who)
            except Refusal as refused:
                # A dead session's stack that would not go down, as while Docker starts: the next try may pass.
                holder, why = None, str(refused)
            if holder:
                return _given(holder)
            if why != said:
                print(f"waits: {why}", flush=True)
                said = why
            if CLOCK() >= until:
                return None
            _wait_as(key, {"who": who, "kind": kind, "since": since, "why": why, "seen": time.time()})
            SLEEP(POLL)
    finally:
        with contextlib.suppress(Refusal):
            _wait_as(key, None)


def release():
    """Take down what this session raised and free the lock; another session's is refused."""
    me, (holder, _) = _session(), _load()
    if not holder:
        return "released: nothing was held"
    if not _held_by(holder, me):
        raise Refusal(f"the lock is {holder['who']}'s, not this session's")
    return _end(holder)


@contextlib.contextmanager
def beside(what):
    """Hold the lock as this process's own while the block runs, for work that goes on without it rather than wait.

    Yields None where it is held, by this process or by its session already, and else why it is not. The kind is
    `load`, since a repository a sync behind reads the same file and refuses a kind it does not know."""
    holder = why = None
    try:
        me = hang_watch.processes().get(os.getpid())
        if me is None:
            raise Refusal("this process cannot be read, so nothing would say when the lock is over")
        if not _session_holds():
            holder, why = _try(me, "load", f"{_who()}, {what}")
    except (Refusal, OSError) as refused:
        why = one_line(refused, 500)
    try:
        yield why
    finally:
        if holder:
            try:
                _end(holder)
            except (Refusal, OSError) as refused:
                print(f"heavy work: not released, and over once this process ends: {refused}", file=sys.stderr)


def _session_holds():
    holder, _ = _load()
    try:
        return bool(holder) and _held_by(holder, _session())
    except Refusal:
        return False


# What the dispatcher and the pool ask

def ended(result):
    """Free what the executor whose result path is `result` left held, its stack taken down, and the line that says so,
    or None. `dispatch_run.py run` calls it once the session has exited, however it did."""
    holder, _ = _load()
    return _end(holder) if holder and result and holder["result"] == result else None


def sweep():
    """Free what a session that died left held where no `run` outlived it to call `ended`, or None."""
    holder, _ = _load()
    return _end(holder) if holder and _dead(holder) else None


def seats():
    """How many seats the pool is without while a session holds the lock. A file nobody can read holds none."""
    with contextlib.suppress(Refusal):
        holder, _ = _load()
        return SEATS if holder and not _dead(holder) else 0
    return 0


def lines():
    """What `status` says: the holder, and each session that waits and why. Nothing where there is neither."""
    try:
        holder, waiting = _load()
    except Refusal as refused:
        return [f"heavy work: {refused}"]
    said = []
    if holder:
        named = f", {holder['project']}" if holder["project"] else ""
        over = (", whose session has ended: the next `take` or `wake` takes it down" if _dead(holder)
                else f", counted as {SEATS} more seats")
        said.append(f"heavy work: {KINDS[holder['kind']]}{named}, held by {holder['who']} since "
                    f"{holder['since']}{over}")
    return said + [f"heavy work: {each['who']} waits since {each['since']}: {each['why']}"
                   for each in waiting.values() if _fresh(each)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("take").add_argument("kind", choices=KINDS)
    sub.add_parser("release")
    sub.add_parser("status")
    args = parser.parse_args(argv)
    try:
        if args.command == "take":
            said = take(args.kind)
            if said is None:
                print(f"not taken: {WAIT_LIMIT // 60} minutes passed; go on without it, and say what was not tried")
                return 3
            print(said)
        elif args.command == "release":
            print(release())
        else:
            print("\n".join(lines()) or "heavy work: none")
    except Refusal as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
