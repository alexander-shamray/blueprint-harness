#!/usr/bin/env python3
"""Run the `.claude/scripts` suite as parallel class shards, covering what a serial run covers.

`docs/harness-boundaries.md`, *The suite's shard runner*, holds the argument: nothing reports a pass it has not earned.
"""

import collections
import contextlib
import faulthandler
import getpass
import importlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

import harness_timings  # noqa: E402
import suite_select  # noqa: E402
import suite_side  # noqa: E402

# The one tree every target holds. A gate's suite or a stack's root is that
# target's to run beside this, and `test_harness_shards.py` holds the list to it.
ROOTS = ((".claude/scripts", "test_*.py"),)

# The module a target keeps beside these suites, listed under `local`, to pin classes only it has: `SERIAL_CLASSES`, a
# collection of class names, and `TOGETHER_CLASSES`, a dict of class name to group. Its `PROGRAMS` maps a suite's module
# to the programs it needs beyond those `suite_side.py` sets a distribution up with. It is `local_commands`, which the
# payload's command suites read for the target's own commands, and a target with none pins nothing of its own.
LOCAL_PINS = "local_commands"


def local_pins(name=LOCAL_PINS):
    """The target's own `(serial, together)` pins, refusing a shape that would read as something other than it says.

    Absent the module, or either name in it, that pin is empty. A module whose own import fails is raised, since a
    pin that silently stopped applying reads exactly like one that is working.
    """
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name:
            raise
        return frozenset(), {}
    serial = getattr(module, "SERIAL_CLASSES", ())
    together = getattr(module, "TOGETHER_CLASSES", {})
    if isinstance(serial, (str, bytes)) or not all(isinstance(n, str) for n in serial):
        raise TypeError(f"SERIAL_CLASSES must be a collection of class names, not {serial!r}")
    if not isinstance(together, dict) or not all(
            isinstance(n, str) and isinstance(g, str) for n, g in together.items()):
        raise TypeError(f"TOGETHER_CLASSES must map class names to group names, not {together!r}")
    return frozenset(serial), dict(together)


def local_programs(name=LOCAL_PINS):
    """The target's own `{module: the programs its suite needs}`, refused in another shape as `local_pins` refuses."""
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name:
            raise
        return {}
    programs = getattr(module, "PROGRAMS", {})
    if not isinstance(programs, dict) or not all(
            isinstance(suite, str) and isinstance(needed, (list, tuple, set, frozenset))
            and all(isinstance(each, str) and suite_side.NAME.fullmatch(each) for each in needed)
            for suite, needed in programs.items()):
        raise TypeError(f"PROGRAMS must map module names to collections of program names, not {programs!r}")
    return {suite: frozenset(needed) for suite, needed in programs.items()}


def pinned(serial, together, local):
    """The runner's tables with a target's `local` pins added.

    A class pinned both ways, or already pinned by the payload, is refused.
    """
    local_serial, local_together = local
    regrouped = sorted((local_serial & serial) | (set(local_together) & set(together)))
    if regrouped:
        raise ValueError(f"{regrouped} already pinned by the payload; a target pins only a class of its own")
    serial, together = serial | local_serial, {**together, **local_together}
    both = sorted(serial & set(together))
    if both:
        raise ValueError(f"{both} pinned both serial and together; a serial class is in no unit to share")
    return serial, together


# Whose subject is elapsed time, and so cannot share a box with seven workers.
# The wrapper's bound is the thing `HintBound` measures, and the second asserts a
# stalled `gh` read ends inside twenty seconds, which it missed at thirty-two
# beside seven workers.
_SERIAL = frozenset({
    "test_hint_bound.HintBound",
    "test_pr_helpers.AStalledGhReadEndsAtTheBound",
})

# Who shares state outside their own fixture, and therefore shares a unit. Each makes a detached sweep worktree of
# this checkout in the shared temp root's `secsweep-*` namespace, and the first lists that namespace. Classes using
# a repository and a temp root of their own, as `test_sweep_slices.ASmallRepository` does, run wherever dealt.
_TOGETHER = {
    "test_git_worktree_detach.SweepWorktreeShape": "the checkout",
    "test_sweep_slices.TheCheckout": "the checkout",
    "test_sweep_slices.TheCheckoutReadsEachFileOnce": "the checkout",
}

# What the plan reads: the two tables above and the target's own, whose names `test_harness_shards.py` resolves.
SERIAL, TOGETHER = pinned(_SERIAL, _TOGETHER, local_pins())

# The seconds each class took on each system, by `sys.platform`: the median over the last green runs of
# `blueprint-harness`'s `main` there. Its own `python -m harness_sync suite-seconds --write` renews the file whole,
# which is never edited by hand.
SECONDS = HERE.with_name("suite-seconds.json")


def recorded(system=sys.platform, path=SECONDS):
    """Each class's recorded seconds on `system`; one the file does not name costs `UNMEASURED` a test, and still runs.

    A file that cannot be read orders nothing and loses nothing: every class is then unmeasured, said.
    """
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["seconds"]
        return {name: float(row[system]) for name, row in rows.items() if system in row}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(
            f"shard-harness-suite.py: {path.name} gives no times, so every class is dealt by its test count: "
            f"{error!r}",
            file=sys.stderr)
        return {}


# They order the queue, longest first, and balance the slices; a class whose time is stale or absent still runs.
WEIGHT = recorded()

# How many queued seconds one second of a `SERIAL` class stands for in a slice: it runs with every other worker idle,
# and a hosted Windows runner has four. A constant, since a count read off the host could cut two hosts differently.
SERIAL_WORKERS = 4

# What an unmeasured class is assumed to cost per test. Deliberately coarse:
# a wrong guess costs a later turn in the queue, or a slice longer than its
# share, until the file is next renewed, and nothing else.
UNMEASURED = 1.0

# Every name a program a test starts may read its temp directory from.
TEMP_NAMES = ("TMP", "TEMP", "TMPDIR")
# The tries at removing the run's directory, half a second apart: on Windows a process a suite started and left holds its
# worker's log open, and the whole directory with it, until it ends.
HELD_TRIES = 20

# How often the parent looks at the queue while its workers run, and how long it lets pass with no unit finished
# before naming the units claimed and not finished. A stalled worker then names its classes while it stalls, rather
# than the run printing nothing until it ends, which is how a hang a watchdog ended went undiagnosed.
POLL = 5.0
QUIET = 300.0

# How long one class, or a worker's discovery, may take before its worker prints where every thread stands and exits. A
# hung class otherwise holds a CI job to its limit, and the log that names it can go with the job. A hosted runner's
# slowest is far under that (`suite-seconds.json`); on a developer's loaded machine a healthy one has taken 32 minutes.
CLASS_BOUND = 600.0 if os.environ.get("GITHUB_ACTIONS") == "true" else 3600.0
# How long with no unit finished before the parent ends the workers itself, since a stopped one cannot.
STALL = 2 * CLASS_BOUND
# The most one look counts towards it: the clock runs on through a laptop's sleep, in which nothing could finish.
LOOK = 60.0

# Eight workers was the knee: sixteen bought twenty-five seconds and produced
# failures. The host's own core count caps it below that.
CAP = 8
# What a run that would take `CAP` workers takes where the machine's heavy work is another's, or it is overloaded.
FEWER = CAP // 2

# The most recorded seconds a `--selective` run takes on; past it the farther suites are CI's. The whole suite records
# several times this on Windows, and a loaded laptop took seven to ten times what is recorded, over eight workers.
BOUND = 900.0


class NothingDiscovered(RuntimeError):
    """A root that matches nothing is not an empty suite to report green."""


def workers():
    """How many parallel workers this host gets: a dispatched executor's no more than the share of the processors
    `dispatch_run.py` gave it."""
    share = os.environ.get("HARNESS_PROCESSORS", "")
    bound = int(share) if share.isdecimal() else CAP
    return max(1, min(CAP, bound, os.cpu_count() or 1))


def walk(suite):
    """Every test case under a suite, however deeply nested."""
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from walk(item)
        else:
            yield item


def discovered():
    """Every test the run covers, in discovery order.

    An import failure arrives as a loader placeholder, so a broken module stays a red test in some worker. A root
    yielding nothing refuses the run: the case that would catch a renamed directory is among the tests it lost.
    """
    found = []
    for start, pattern in ROOTS:
        where = str(ROOT / start)
        suite = unittest.TestLoader().discover(where, pattern=pattern, top_level_dir=where)
        ids = [test.id() for test in walk(suite)]
        if not ids:
            raise NothingDiscovered(
                f"{start} matching {pattern!r} discovered no tests at all")
        found.extend(ids)
    return found


def owner(test_id):
    """The class an id belongs to — the unit everything here schedules."""
    return test_id.rsplit(".", 1)[0]


def costed(found):
    """Each unit's ids and seconds, keyed by unit: one class, or every class one `TOGETHER` group names.

    A `SERIAL` class is a unit of its own, which `plan()` sets aside before it calls this; `partition()` does not.
    """
    members, cost = {}, {}
    for name in dict.fromkeys(owner(test_id) for test_id in found):
        group = [test_id for test_id in found if owner(test_id) == name]
        unit = name if name in SERIAL else TOGETHER.get(name, name)
        members.setdefault(unit, []).extend(group)
        seconds = WEIGHT.get(name, UNMEASURED * len(group))
        cost[unit] = cost.get(unit, 0.0) + seconds * (SERIAL_WORKERS if name in SERIAL else 1)
    return members, cost


def plan(found):
    """Cut every id into the units the queue deals, longest first, and the serial tail.

    Between them the units and the tail hold `found` exactly once, which `test_harness_shards.py` checks rather than
    takes.
    """
    tail = [test_id for test_id in found if owner(test_id) in SERIAL]
    members, cost = costed([test_id for test_id in found if owner(test_id) not in SERIAL])
    order = sorted(members, key=lambda u: (-cost[u], u))
    return [members[unit] for unit in order], tail


def partition(found, count):
    """`found` cut into `count` slices of whole units, each slice's ids in discovery order.

    Longest first, each unit goes to the slice holding the fewest seconds so far, the lower number on a tie. It reads
    only the set of ids and this system's recorded seconds, so every host of one system handed one commit cuts it alike.
    """
    members, cost = costed(found)
    loads, chosen = [0.0] * count, [set() for _ in range(count)]
    for unit in sorted(members, key=lambda u: (-cost[u], u)):
        lightest = min(range(count), key=lambda n: (loads[n], n))
        loads[lightest] += cost[unit]
        chosen[lightest].update(members[unit])
    return [[test_id for test_id in found if test_id in ids] for ids in chosen]


def slice_of(text):
    """`(first, last, count)` from `i/N` or `i-j/N`, one-based, or None for anything else."""
    read = re.fullmatch(r"(\d+)(?:-(\d+))?/(\d+)", text, re.ASCII)
    if read is None:
        return None
    first, last, count = int(read[1]), int(read[2] or read[1]), int(read[3])
    return (first, last, count) if 1 <= first <= last <= count else None


def slice_name(part):
    """A part as `slice_of` reads it."""
    first, last, count = part
    return f"{first}/{count}" if first == last else f"{first}-{last}/{count}"


def unplaced(found, phases):
    """What discovery holds that the runs do not, and the reverse.

    `plan()` covering everything and the runs covering everything are two claims; this is the second, checked where
    the plan becomes subprocesses.
    """
    placed = [test_id for _, ids in phases for test_id in ids]
    missing = sorted(set(found) - set(placed))
    extra = sorted(set(placed) - set(found))
    if not missing and not extra and len(placed) != len(found):
        # Same set, different multiset: something is placed twice.
        extra = sorted({i for i in placed if placed.count(i) > 1})
    return missing, extra


def unfinished(work, units):
    """The units of a queued run that never reached `done/`.

    A worker that died mid-unit leaves its unit in `taken/` alone, one that refused an id does too, and a unit no
    worker reached is in neither: all three are tests that did not run, however every worker exited.
    """
    done = {path.name for path in (work / "done").glob("*.ids")}
    return [name for name in units if name not in done]


def settle_streams():
    """Write UTF-8 to a log file, whatever the code page says.

    A worker's streams are a file and the parent's often a pipe, which on Windows makes them the ANSI code page. An
    inherited `PYTHONIOENCODING` would reach every process the tests spawn, whose unaided behaviour is the subject.
    """
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")


def loaded():
    """Every discovered test case, by id, in discovery order."""
    tests = {}
    for start, pattern in ROOTS:
        where = str(ROOT / start)
        suite = unittest.TestLoader().discover(where, pattern=pattern, top_level_dir=where)
        for test in walk(suite):
            tests[test.id()] = test
    return tests


@contextlib.contextmanager
def bounded(seconds):
    """End this process, each thread's place printed, once what this holds has run `seconds`; None sets no bound.

    `faulthandler`'s own timer needs no Python to run, so it ends one C call that never returns. A process has one, which
    `test_git_argv_guard.py` takes for each verdict and then cancels, so a thread a moment behind it ends what is left.
    """
    if seconds is None:
        yield
        return

    def end():
        faulthandler.dump_traceback(file=sys.__stderr__)
        os._exit(1)

    behind = threading.Timer(seconds + 1, end)
    behind.daemon = True
    behind.start()
    faulthandler.dump_traceback_later(seconds, exit=True, file=sys.__stderr__)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()
        behind.cancel()


def skipped_of(result, ids):
    """Which of `ids`, one class's, `result` says skipped, whole or in one of their subtests: all of them where what
    skipped is no test of the class, as its `setUpClass` or its module's is not."""
    named = {getattr(test, "test_case", test).id() for test, _ in result.skipped}
    return ids if named - set(ids) else [test_id for test_id in ids if test_id in named]


def run_classes(tests, ids, times, bound=None):
    """Run `ids` one class at a time, each its own suite, and write each class's seconds to `times`; whether all passed.

    A class past `bound` seconds ends this process. Only a worker passes one, since it is the worker's own to end.
    The tests that skipped themselves go beside the times, for a run whose other side may not skip them.
    """
    rows, skips, passed = [], [], True
    for cls in dict.fromkeys(owner(test_id) for test_id in ids):
        began = time.monotonic()
        with bounded(bound):
            result = unittest.TextTestRunner(verbosity=2).run(
                unittest.TestSuite(tests[i] for i in ids if owner(i) == cls))
        rows.append(f"{time.monotonic() - began:.1f}\t{cls}\n")
        skips += skipped_of(result, [i for i in ids if owner(i) == cls])
        passed = passed and result.wasSuccessful()
    times.with_suffix(".skips").write_text("".join(f"{test_id}\n" for test_id in skips), encoding="utf-8")
    times.write_text("".join(rows), encoding="utf-8")
    return passed


def run_listed(listing):
    """Run exactly the ids `listing` holds, alone, and refuse the run if discovery lost one.

    A worker handed a name nothing discovers, or handed nothing, has been told to run what does not exist, and
    reporting that as a pass is the failure this file exists to avoid. The serial tail runs this way.
    """
    settle_streams()
    wanted = listing.read_text(encoding="utf-8").split()
    if not wanted:
        print("shard-harness-suite.py: this worker was given no ids to run", file=sys.stderr)
        return 2
    with bounded(CLASS_BOUND):
        tests = loaded()
    outstanding = sorted(set(wanted) - set(tests))
    if outstanding:
        print(
            "shard-harness-suite.py: discovery does not hold "
            f"{len(outstanding)} of the ids this worker was given: "
            f"{outstanding[:5]}",
            file=sys.stderr)
        return 2
    return 0 if run_classes(tests, wanted, listing.with_name(f"{listing.name}.times"), CLASS_BOUND) else 1


def claims(work):
    """The units this worker wins, longest first, each claimed once.

    Creating `taken/<unit>` exclusively is the claim, atomic on NTFS as on POSIX. A rename is not: on Windows two
    workers that opened one file both succeeded and ran the unit twice. Every worker walks the whole list.
    """
    for name in sorted(path.name for path in (work / "units").glob("*.ids")):
        try:
            os.close(os.open(work / "taken" / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            continue
        yield name


def run_queue(work):
    """Run every unit in `work` this worker can claim.

    Each class runs as its own suite, so its time is measured whole, and module cleanups run between classes. A unit
    holding an id discovery does not hold is refused and never reaches `done/`, so the parent's check names it.
    """
    settle_streams()
    with bounded(CLASS_BOUND):
        tests = loaded()
    status = 0
    for name in claims(work):
        ids = (work / "units" / name).read_text(encoding="utf-8").split()
        outstanding = sorted(set(ids) - set(tests))
        if not ids or outstanding:
            print(
                f"shard-harness-suite.py: unit {name}: discovery does not "
                f"hold {len(outstanding)} of its ids: {outstanding[:5]}",
                file=sys.stderr)
            status = 2
            continue
        if not run_classes(tests, ids, work / "done" / f"{name}.times", CLASS_BOUND):
            status = max(status, 1)
        # Exclusively, like the claim: a unit finished twice is a unit run
        # twice, and that fails this worker loudly rather than passing.
        os.close(os.open(work / "done" / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    return status


def spawn(args, log, temp):
    """One worker process, writing everything to one log, reading nothing.

    The environment is this process's but for the temp directory, `temp`: a killed class runs no cleanup, so what it made
    has to lie where the run removes it. Its input is empty: a child that reads stdin for an answer reads end of file.
    """
    return subprocess.Popen(
        [sys.executable, str(HERE), *args],
        env={**os.environ, **dict.fromkeys(TEMP_NAMES, str(temp))},
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT)


def tell_left(temp):
    """Name what the suites left in `temp`, which goes with it: a class that leaves something on a green run leaves it
    in the user's own temp directory when it is run by hand."""
    left = sorted(entry.name for entry in os.scandir(temp))
    if left:
        print(
            f"\nshard-harness-suite.py: the suites left {len(left)} in their temp directory, removed with it: "
            f"{', '.join(left[:20])}{', …' if len(left) > 20 else ''}",
            flush=True)


def classes_of(work, name):
    """The classes unit <name> holds, in its order."""
    try:
        ids = (work / "units" / name).read_text(encoding="utf-8").split()
    except OSError:
        return []
    return list(dict.fromkeys(owner(test_id) for test_id in ids))


def announce(work, names, seen, began):
    """Print each unit that reached `done/` since the last call, with its classes' seconds; whether any did.

    The worker writes a unit's times before its marker, so a marker read here has its times beside it.
    """
    fresh = [name for name in names if name not in seen and (work / "done" / name).exists()]
    for name in fresh:
        seen.add(name)
        try:
            rows = (work / "done" / f"{name}.times").read_text(encoding="utf-8").splitlines()
        except OSError:
            rows = []
        times = ", ".join(f"{cls} {float(seconds):.1f}s" for seconds, cls in (row.split("\t") for row in rows))
        print(
            f"shard-harness-suite.py: [{len(seen)}/{len(names)}] unit {name} finished at "
            f"{time.monotonic() - began:.0f}s: {times or ', '.join(classes_of(work, name))}",
            flush=True)
    return bool(fresh)


def still_running(work, names, quiet, told):
    """Name each unit a worker claimed and has not finished, with its classes, after <quiet> seconds with none.

    A unit is named once, in `told`, since one that is slow under load is no news the second time."""
    held = [name for name in names
            if (work / "taken" / name).exists() and not (work / "done" / name).exists()]
    fresh = [name for name in held if name not in told]
    if told and not fresh:
        return
    held = fresh
    told.update(held or [""])
    print(
        f"shard-harness-suite.py: no unit finished in {quiet:.0f}s; claimed and not finished: "
        + ("; ".join(f"unit {name} ({', '.join(classes_of(work, name))})" for name in held) or "none claimed"),
        flush=True)


def drain(work, names, running, began, poll=None, quiet=None, stall=None):
    """Wait for every worker, printing each unit as it finishes and naming the running ones through a quiet spell.

    Each worker's exit code, in spawn order, or none at all where no unit finished in `stall` seconds and the workers
    still running were ended.
    """
    poll = POLL if poll is None else poll
    quiet = QUIET if quiet is None else quiet
    stall = STALL if stall is None else stall
    seen, told, last = set(), set(), time.monotonic()
    looked, stood = last, 0.0
    while any(proc.poll() is None for proc in running):
        now = time.monotonic()
        looked, stood = now, stood + min(now - looked, LOOK)
        if announce(work, names, seen, began):
            last, stood = time.monotonic(), 0.0
        elif stood >= stall:
            # Every one it ends, those told already among them.
            still_running(work, names, stall, set())
            print("shard-harness-suite.py: ending every worker still running", flush=True)
            for proc in running:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
            return []
        elif time.monotonic() - last >= quiet:
            still_running(work, names, quiet, told)
            last = time.monotonic()
        time.sleep(poll)
    codes = [proc.wait() for proc in running]
    announce(work, names, seen, began)
    return codes


def report(logs):
    """Print what each worker wrote, whatever ended the run.

    Called from a `finally`, so an interrupted run still shows its logs. Bytes straight through, since decoding a
    worker's output only to encode it again once killed the parent printing a run it had finished.
    """
    for title, log in logs:
        if not log.exists():
            continue
        print(f"\n===== {title} =====", flush=True)
        sys.stdout.buffer.write(log.read_bytes())
        sys.stdout.buffer.flush()


def slowest(work):
    """Every class's time, longest first, from every queued unit that finished and from the serial tail.

    Printed at the end of every run, and recorded, which is what `suite-seconds.json` is renewed from.
    """
    rows = []
    for path in [*(work / "done").glob("*.times"), *work.glob("*.times")]:
        for line in path.read_text(encoding="utf-8").splitlines():
            seconds, cls = line.split("\t")
            rows.append((float(seconds), cls))
    return sorted(rows, reverse=True)


def lock_path():
    """Where the lock lives: a directory of the user's own in the temp directory, under the user's name.

    The temp directory, because two checkouts contend for one host's cores. A 0700 directory of the user's, because in a
    shared `/tmp` another user could otherwise hold the name first, or plant a link for the open to follow.
    """
    try:
        user = getpass.getuser()
    except Exception:
        user = "unknown"
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in user)
    return Path(tempfile.gettempdir()) / f"blueprint-harness-{safe}" / "suite.lock"


LOCK = lock_path()
# How long a run waits on another before refusing: past it the holder is taken as stalled, not merely long.
LOCK_WAIT = 3600


class LockUnavailable(RuntimeError):
    """The lock cannot be taken safely or in time, so the run cannot know it is alone."""


def private_directory(directory):
    """Make <directory> the user's own: created 0700, and refused when it is a link, another user's or open to others.

    Windows keeps a temp directory per user, and its modes and owners are not POSIX ones, so there it is only created.
    """
    try:
        os.mkdir(directory, 0o700)
    except FileExistsError:
        pass
    except OSError as refused:
        raise LockUnavailable(f"cannot make the lock directory {directory}: {refused}")
    if not hasattr(os, "getuid"):
        return
    found = os.lstat(directory)
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid() or found.st_mode & 0o077:
        raise LockUnavailable(f"{directory} is not a directory only you own and can open")


def open_lock(path):
    """The lock file, opened without following a link and refused unless it is a regular file of the user's."""
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as refused:
        raise LockUnavailable(f"cannot open the run lock {path}: {refused}")
    found = os.fstat(descriptor)
    if not stat.S_ISREG(found.st_mode) or (hasattr(os, "getuid") and found.st_uid != os.getuid()):
        os.close(descriptor)
        raise LockUnavailable(f"the run lock {path} is not a file of yours")
    return os.fdopen(descriptor, "r+b")


def try_lock(handle):
    """Take the lock on <handle> if it is free; whether it was taken.

    Both are locks the operating system drops when the process holding them
    exits, killed or not, which is why there is no stale-lock recovery here.
    """
    try:
        if os.name == "nt":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def unlock(handle):
    if os.name == "nt":
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def host_lock(path=None, poll=5.0, bound=LOCK_WAIT):
    """Hold the user's harness lock, waiting up to <bound> seconds for another run first; yields the seconds it waited.

    No <path> is the user's own lock, whose directory is made private first; a case names a file of its own.
    """
    if path is None:
        path = LOCK
        private_directory(path.parent)
    handle = open_lock(path)
    with handle:
        began = time.monotonic()
        if not try_lock(handle):
            print(
                f"shard-harness-suite.py: another harness run of yours "
                f"holds {path}; waiting for it rather than running beside "
                f"it",
                flush=True)
            while not try_lock(handle):
                if time.monotonic() - began >= bound:
                    raise LockUnavailable(f"another run still holds {path} after {bound:.0f}s")
                time.sleep(poll)
            print(
                f"shard-harness-suite.py: the lock came free after "
                f"{time.monotonic() - began:.0f}s, which no time below "
                f"includes",
                flush=True)
        try:
            yield round(time.monotonic() - began, 1)
        finally:
            unlock(handle)


def standing():
    """What this run is matched to an earlier one by, or None where it may neither skip nor be skipped for: on CI, whose
    run is the proof the local ones rest on, and where git cannot say what the checkout holds."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return None
    found = suite_select.standing(ROOT)
    return found and {
        **harness_timings.checkout(ROOT),
        "host": platform.node(),
        "python": platform.python_version(),
        **found}


def green_before(now, selective):
    """The last green run whose result still stands for what `now` did not change, from the recorded lines, or None.

    A selection rests on a whole run or a selection; the whole suite, on a whole run alone.
    """
    if now is None:
        return None
    try:
        text = harness_timings.timings_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    runs, _ = harness_timings.entries("\n".join(line for line in text.splitlines() if now["fork"] in line))
    return suite_select.last_green(runs, now, ("whole", "selective") if selective else ("whole",))


def unchanged(now, green):
    """Whether `green` ran over the very tree `now` names: said, and recorded as a run that was not made."""
    if green is None or green["tree"] != now["tree"]:
        return False
    left = green.get("left")
    print(
        f"shard-harness-suite.py: skipped: nothing changed since the green {green['mode']} run of {green['at']} over "
        f"tree {now['tree'][:12]}, {green.get('tests', 0)} tests"
        f"{', which left to CI, whole or in part: ' + ', '.join(left) if left else ''}. One suite still runs by itself "
        f"with `-m unittest`",
        flush=True)
    harness_timings.record({"script": HERE.name, "mode": "unchanged", **now, "wall": 0.0, "exit": 0, "tree": None})
    return True


def run_given():
    """Run the ids an order on stdin names over the workers it gives, and leave a record of it in the home directory.

    `suite_side.py` starts this in the distribution, over a copy it has proved. The order's own process holds the
    machine's locks and has checked its plan against discovery, and each worker still refuses an id it cannot find."""
    order = json.loads(sys.stdin.readline())
    suite_side.ends_with(0)
    record = Path.home() / "run.json"
    record.unlink(missing_ok=True)
    facts = {}
    units, tail = plan(order["ids"])
    code = run_all(units, tail, max(1, min(order["workers"], len(units))), facts)
    record.write_text(json.dumps({**facts, "exit": code, "tests": len(order["ids"])}), encoding="utf-8")
    return code


def main(argv):
    if argv[1:] == ["--given"]:
        return run_given()
    if len(argv) == 3 and argv[1] == "--ids":
        return run_listed(Path(argv[2]))
    if len(argv) == 3 and argv[1] == "--queue":
        return run_queue(Path(argv[2]))
    part = slice_of(argv[2]) if len(argv) == 3 and argv[1] == "--slice" else None
    if argv[1:] not in ([], ["--selective"]) and part is None:
        print(
            "usage: shard-harness-suite.py [--selective]        (the whole suite, or what the change reaches)\n"
            "       shard-harness-suite.py --slice <i>/<N>      (slice i of the whole suite cut N ways, 1 <= i <= N)\n"
            "       shard-harness-suite.py --slice <i>-<j>/<N>  (slices i to j of it, as one run)",
            file=sys.stderr)
        return 2

    # The lock before discovery, not after it: a run that waits out another
    # one may wait a whole suite, and a plan made before the wait would deal
    # the tree as it was, leaving a test added meanwhile in no unit at all.
    selective = argv[1:] == ["--selective"]
    mode = "selective" if selective else f"slice {slice_name(part)}" if part else "whole"
    facts = {"script": HERE.name, "mode": mode}
    # Asked before the lock too, since a run with nothing to do has no reason to wait for another's.
    now = None if part else standing()
    if unchanged(now, green_before(now, selective)):
        return 0
    try:
        with host_lock() as waited:
            began = time.monotonic()
            now = None if part else standing()
            green = green_before(now, selective)
            if unchanged(now, green):
                return 0
            code = discover_and_run(selective=selective, facts=facts, part=part, green=green and {**green, "now": now})
            # A tree edited while the run went on is one no run has read whole.
            if now and standing() == now:
                facts.update((key, now[key]) for key in ("tree", "fork", "python"))
            facts.pop("skipped", None)
            # Inside the lock, so two runs' lines never interleave.
            harness_timings.record({
                **facts,
                **harness_timings.checkout(ROOT),
                "lock_wait": waited,
                "wall": round(time.monotonic() - began, 1),
                "exit": code})
            return code
    except LockUnavailable as refused:
        print(
            f"shard-harness-suite.py: {refused}. Refusing the run rather "
            f"than running beside one it cannot see.",
            file=sys.stderr)
        return 2


def within_bound(costs):
    """The names a run past `BOUND` keeps of `costs`, `{name: (tier, seconds)}`: every one of tier 0, the change's own,
    and of the rest the shortest first, while they fit."""
    kept, spent = set(), 0.0
    for name, (tier, seconds) in sorted(costs.items(), key=lambda item: (item[1], item[0])):
        if tier == 0 or spent + seconds <= BOUND:
            kept.add(name)
            spent += seconds
    return kept


def seconds_of(ids):
    """The seconds `ids`' classes are recorded at, none weighed for running alone, as a slice's cut weighs one."""
    counts = collections.Counter(map(owner, ids))
    return sum(WEIGHT.get(name, UNMEASURED * count) for name, count in counts.items())


def still_left(earlier, found, run, suites, ran):
    """What of `earlier`, the names a green run left to CI, no local run has read whole yet: `run` are the ids of
    `found` this run keeps, and `ran` the ones it runs of `suites`, those outside."""
    kept = set(run)
    missed = {i.partition(".")[0] for i in found if i not in kept} | {suite for suite in suites if suite not in ran}
    return [name for name in earlier if name in missed]


def selection(found, green=None, facts=None):
    """The ids a `--selective` run keeps of `found` and the suites outside `ROOTS` it runs beside them, said with why.

    The change is what differs from `green`, the last green run, or with none from the fork off `main`; with no change
    read, all of `found`. `suite_select.py` decides and names what is left to CI, in `facts` too; the runner only filters.
    """
    modules = {}
    for module in dict.fromkeys(test_id.partition(".")[0] for test_id in found):
        source = HERE.parent / f"{module}.py"
        if module.startswith("test_") and source.is_file():
            modules[module] = source.read_text(encoding="utf-8", errors="replace")
    facts = {} if facts is None else facts
    paths = suite_select.since(green["tree"], green["now"]["tree"], ROOT) if green else None
    # Git may have cleaned the older tree away, and the whole branch is then the change again.
    tree, after = (green["tree"], f" since the green run of {green['at']}") if paths else (None, "")
    if tree is None:
        paths = suite_select.changed(ROOT)
    earlier = green.get("left") or [] if tree else []
    keys = suite_select.config_keys(ROOT, tree=tree) if suite_select.CONFIG in (paths or ()) else None
    suites = suite_select.outside_suites(ROOT) if paths else {}
    placed = suite_select.outside(paths, suites, ROOT)
    selectors, why = suite_select.select(paths, modules, ROOT, keys=keys, placed=placed)
    if not paths:
        print(f"shard-harness-suite.py: --selective runs the whole suite: {why}", flush=True)
        return found, []
    beside = sorted(set().union(*placed.values()))
    kept = found if selectors is None else [i for i in found if suite_select.chosen(i, selectors)]
    reached = f"the whole suite ({why})" if selectors is None else f"{len(selectors)} module(s) or class(es)"
    # No time is recorded for a suite outside, so each of its tests costs what an unmeasured one does.
    costs = {suite: UNMEASURED * len(re.findall(r"(?m)^\s+def test_", suites[suite])) for suite in beside}
    total = seconds_of(kept) + sum(costs.values())
    if total <= BOUND:
        facts["left"] = still_left(earlier, found, kept, suites, beside)
        rest = f"\nshard-harness-suite.py: left to CI before and not run since: {', '.join(facts['left'])}"
        print(
            f"shard-harness-suite.py: --selective: {len(paths)} changed path(s){after} reach {reached}, {len(kept)} of "
            f"{len(found)} tests; CI runs them all: "
            f"{', '.join([*(sorted(selectors) if selectors is not None else modules), *beside]) or 'none'}"
            f"{rest if facts['left'] else ''}",
            flush=True)
        return kept, beside

    own, closest, groups = suite_select.own(paths), suite_select.near(paths, modules, keys), {}
    for test_id in kept:
        if suite_select.chosen(test_id, closest):
            groups.setdefault(test_id.partition(".")[0], []).append(test_id)
    # A module that failed to import is no `test_` one, and its red runs in every selection.
    tiers = {name: (int(name.startswith("test_") and name not in own), seconds_of(ids)) for name, ids in groups.items()}
    tiers.update({suite: (int(Path(suite).stem not in own), cost) for suite, cost in costs.items()})
    names = within_bound(tiers)
    run = {test_id for name in names for test_id in groups.get(name, ())}
    left = [*dict.fromkeys(i.partition(".")[0] for i in kept if i not in run), *(s for s in beside if s not in names)]
    facts["left"] = left = list(dict.fromkeys([*still_left(earlier, found, run, suites, names), *left]))
    print(
        f"shard-harness-suite.py: --selective: {len(paths)} changed path(s){after} reach {reached}, {len(kept)} of "
        f"{len(found)} tests and {len(beside)} suite(s) outside, {total:.0f} recorded seconds, past the {BOUND:.0f} "
        f"a local run takes. It runs what is nearest the change, {len(run)} tests: "
        f"{', '.join(sorted(names)) or 'none'}\n"
        f"shard-harness-suite.py: left to CI, which runs them all, whole or in part: {', '.join(left)}",
        flush=True)
    return [test_id for test_id in kept if test_id in run], [suite for suite in beside if suite in names]


def sliced(found, part):
    """The ids `part`, a slice or a span, runs of `found`, or None, said, when the slices lose any or it is empty.

    Every slice checks that all of them hold `found` exactly once, since a slice can see only its own ids run, and an
    empty slice refuses rather than reporting a pass over nothing.
    """
    first, last, count = part
    slices = partition(found, count)
    missing, extra = unplaced(found, [("slice", ids) for ids in slices])
    if missing or extra:
        print(
            f"shard-harness-suite.py: the {count} slices do not cover discovery — {len(missing)} test(s) in none "
            f"{missing[:5]}, {len(extra)} in more than one {extra[:5]}",
            file=sys.stderr)
        return None
    held = {test_id for ids in slices[first - 1:last] for test_id in ids}
    mine = [test_id for test_id in found if test_id in held]
    if not mine:
        print(
            f"shard-harness-suite.py: slice {slice_name(part)} holds no test, since the suite has fewer units than "
            f"{count}. Refusing the run rather than reporting a pass over nothing.",
            file=sys.stderr)
        return None
    print(
        f"shard-harness-suite.py: slice {slice_name(part)}: {len(mine)} of {len(found)} tests; the other "
        f"{count - 1 - last + first} slice(s) run the rest",
        flush=True)
    return mine


def discover_and_run(selective=False, facts=None, part=None, green=None):
    """Discover, select under `--selective` or slice under `--slice`, and run what was kept."""
    facts = {} if facts is None else facts
    try:
        found = discovered()
    except NothingDiscovered as empty:
        print(
            f"shard-harness-suite.py: {empty}. Refusing the run rather than "
            f"reporting a pass over nothing.",
            file=sys.stderr)
        return 2
    facts["discovered"] = len(found)
    outside = []
    if selective:
        found, outside = selection(found, green, facts)
        if not found and not outside:
            print("shard-harness-suite.py: no changed path reaches a test, so nothing ran", flush=True)
            facts["tests"] = 0
            return 0
    if part:
        found = sliced(found, part)
        if found is None:
            return 2
    facts["tests"] = len(found)
    code = run_found(found, facts) if found else 0
    # A refusal is no red to add to.
    return code if code == 2 else max(code, run_outside(outside))


def run_outside(suites):
    """Run each suite file as `sync_pr.py` runs a target's own, a few at once; the exit, 1 where one failed."""
    if not suites:
        return 0
    import sync_pr
    try:
        failed = sync_pr.run_suites(suites, sync_pr.suite_rules()[1])
    except sync_pr.Refusal as refused:
        print(f"shard-harness-suite.py: {refused}, so {', '.join(suites)} did not run", file=sys.stderr)
        return 2
    print(
        f"shard-harness-suite.py: {len(suites)} suite(s) outside {ROOTS[0][0]}: "
        f"{', '.join(failed) + ' failed' if failed else 'all green'}",
        flush=True)
    return 1 if failed else 0


@contextlib.contextmanager
def heavy(count):
    """The workers a run may take: `count`, the machine's heavy-work lock held where that is `CAP`, so the pool of
    executors counts the run, or `FEWER` where the lock is not to be had."""
    if count < CAP:
        yield count
        return
    import heavy_work  # here, since it loads the dispatcher's modules and no worker needs them
    with heavy_work.beside(HERE.name) as why:
        if why:
            print(f"shard-harness-suite.py: {FEWER} workers rather than {count}: {why}", flush=True)
        yield FEWER if why else count


def run_found(found, facts):
    """Plan `found`, check the plan covers it, and run it."""
    units, tail = plan(found)
    phases = [("unit", ids) for ids in units]
    if tail:
        phases.append(("serial", tail))

    missing, extra = unplaced(found, phases)
    if missing or extra:
        print(
            "shard-harness-suite.py: the runs do not cover discovery — "
            f"{len(missing)} test(s) would never run {missing[:5]}, "
            f"{len(extra)} unaccounted for {extra[:5]}",
            file=sys.stderr)
        return 2

    with heavy(max(1, min(workers(), len(units)))) as count:
        facts["workers"] = count
        print(
            f"shard-harness-suite.py: {len(found)} tests in {len(units)} units "
            f"over {count} parallel workers, then {len(tail)} serial",
            flush=True)
        try:
            side = suite_side.side_for(ROOT)
        except suite_side.Mismatch as differs:
            print(
                f"shard-harness-suite.py: {differs}. Refusing the run rather than reporting on another tree.",
                file=sys.stderr)
            return 2
        return run_sides(side, found, count, facts) if side else run_all(units, tail, count, facts)


def run_sides(side, found, count, facts):
    """Run `found` in the distribution, then here what is about Windows and what skipped itself there; the worse exit.

    One side after the other, so the workers and the locks this process holds bound them both."""
    sources = {source.stem: source.read_text(encoding="utf-8", errors="replace")
               for source in HERE.parent.glob("test_*.py")}
    here = suite_side.kept_here(found, sources)
    programs = local_programs()
    needs = {test_id: programs[module] for test_id in found if (module := test_id.partition(".")[0]) in programs}
    lacking = side.lacks(frozenset().union(*needs.values()))
    here |= {test_id for test_id, needed in needs.items() if needed & lacking}
    there = [test_id for test_id in found if test_id not in here]
    code, kept = 0, {}
    if there:
        print(f"shard-harness-suite.py: {len(there)} tests run in {side.name}", flush=True)
        code, kept = side.run(there, count)
        if code == 2:
            return 2
    skipped = set(kept.get("skipped", ()))
    again = [test_id for test_id in found if test_id in here or test_id in skipped]
    seconds = dict(kept.get("classes", {}))
    if again:
        print(
            f"shard-harness-suite.py: {len(again)} tests run on Windows, {len(here)} for what they name of it or need "
            f"and {len(again) - len(here)} that skipped themselves in {side.name}",
            flush=True)
        units, tail = plan(again)
        ours = {}
        code = max(code, run_all(units, tail, max(1, min(count, len(units))), ours))
        for cls, took in ours.get("classes", {}).items():
            seconds[cls] = round(seconds.get(cls, 0.0) + took, 1)
    facts.update(classes=seconds, mode=f"{facts.get('mode', 'whole')} in {side.name}", there=len(there))
    print(
        f"shard-harness-suite.py: {len(there)} tests ran in {side.name} and {len(again)} on Windows: "
        f"{'a test failed' if code else 'all green'}",
        flush=True)
    return code


def queue_units(work, units):
    """Lay out a queue in `work`: each unit's ids, in the order they are dealt."""
    for part in ("units", "taken", "done"):
        (work / part).mkdir()
    names = [f"{n:04d}.ids" for n in range(len(units))]
    for name, ids in zip(names, units):
        (work / "units" / name).write_text("\n".join(ids), encoding="utf-8")
    return names


def run_all(units, tail, count, facts=None):
    """Queue the units, drain the queue with `count` workers, then the tail; each class's seconds go in `facts`."""
    facts = {} if facts is None else facts
    work = Path(tempfile.mkdtemp(prefix="harness-shards-"))
    names = queue_units(work, units)
    temp = work / "t"
    temp.mkdir()

    logs = [(f"worker {n}", work / f"worker-{n}.log") for n in range(count)]
    if tail:
        logs.append((f"serial: {len(tail)} tests", work / "serial.log"))
    began = time.monotonic()
    codes, running, left, times = [], [], [], []
    try:
        with contextlib.ExitStack() as open_logs:
            for _, path in logs[:count]:
                log = open_logs.enter_context(path.open("wb"))
                running.append(spawn(["--queue", str(work)], log, temp))
            codes.extend(drain(work, names, running, began))

        # The tail goes last and alone, which is what "serial" means here.
        if tail and codes:
            listing = work / "serial.ids"
            listing.write_text("\n".join(tail), encoding="utf-8")
            print(
                f"shard-harness-suite.py: serial: {len(tail)} tests of "
                f"{', '.join(dict.fromkeys(owner(test_id) for test_id in tail))}",
                flush=True)
            with logs[-1][1].open("wb") as log:
                serial = spawn(["--ids", str(listing)], log, temp)
                running.append(serial)
                try:
                    codes.append(serial.wait(timeout=STALL))
                except subprocess.TimeoutExpired:
                    print(f"shard-harness-suite.py: serial did not finish in {STALL:.0f}s; ending it", flush=True)
                    serial.kill()
                    codes.append(serial.wait() or 1)
            print(
                f"shard-harness-suite.py: serial finished at {time.monotonic() - began:.0f}s, "
                f"exit {codes[-1]}",
                flush=True)
        left = [f"{name} ({', '.join(classes_of(work, name))})" for name in unfinished(work, names)]
        times = slowest(work)
        facts["classes"] = {cls: seconds for seconds, cls in times}
        facts["skipped"] = [test_id for path in [*(work / "done").glob("*.skips"), *work.glob("*.skips")]
                            for test_id in path.read_text(encoding="utf-8").splitlines()]
    finally:
        # A worker still running here is one this process is abandoning, and
        # several of them drive `git worktree` against this checkout.
        for proc in running:
            if proc.poll() is None:
                proc.terminate()
                # Its open log would hold the whole directory on Windows.
                proc.wait()
        report(logs)
        tell_left(temp)
        import dispatch_run  # here, since it loads the dispatcher and no worker needs it
        if not dispatch_run._remove_temp(work, tries=HELD_TRIES):
            print(f"shard-harness-suite.py: {work} is still in use, so it is left", file=sys.stderr)

    print("\nshard-harness-suite.py: every class that finished, slowest first, in seconds:")
    for seconds, cls in times:
        print(f"  {seconds:7.1f}  {cls}")
    bad = [title for (title, _), code in zip(logs, codes) if code != 0]
    if len(codes) != len(logs):
        print(
            f"\nshard-harness-suite.py: {len(codes)} of {len(logs)} runs "
            f"reported at all",
            file=sys.stderr)
        return 1
    if left:
        print(
            f"\nshard-harness-suite.py: {len(left)} of {len(names)} units "
            f"never finished, so their tests did not run: {left[:5]}",
            file=sys.stderr)
        return 1
    print(f"\nshard-harness-suite.py: {len(units)} units and "
          f"{1 if tail else 0} serial run in "
          f"{time.monotonic() - began:.0f}s, "
          f"{', '.join(bad) + ' failed' if bad else 'all green'}")
    return 1 if bad else 0


if __name__ == "__main__":
    settle_streams()
    sys.exit(main(sys.argv))
