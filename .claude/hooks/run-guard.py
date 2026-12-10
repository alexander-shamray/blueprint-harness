#!/usr/bin/env python3
"""Run an event's guards in this interpreter and prove by the exit status that they ran: `run-guard.py <guard>.py...`.

For an interpreter `run-guard.sh` remembered rather than probed, and for several guards on either path; it checks the
floor and answers in three statuses only it leaves. Why: docs/harness-boundaries.md (*The guard launcher*)."""

import io
import os
import sys
import threading

FLOOR = (3, 12)

# Clear of what a candidate that never ran this file leaves with: 0 to 2, the Store alias's 49, the `py` launcher's
# 100 and up, a failed flush's 120, the shell's 126 and 127, and a signal's over 128.
ALLOWED = 91
REFUSED = 92
ERRORED = 93

# Seconds several guards may take together, under the hook's sixty: they share one timeout, and a hook the harness
# ends at it admits the call, a verdict one of them already held included, so past this the run refuses instead.
BUDGET = 50


def sourced(name):
    """The path and the source of the guard called `name`, beside this file."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    # Outside every `try`: a guard that cannot be opened ran nothing, so this leaves with a status that proves nothing.
    with open(path, "rb") as handle:
        return path, handle.read()


def ran(path, source):
    """Run one guard's source as `__main__`, as `python <guard>` would, and return the status it leaves."""
    # Its own `__main__`, `__file__` and `argv[0]`, which `guard-edit-target.py` finds its checkout from.
    module = type(sys)("__main__")
    module.__file__ = path
    sys.modules["__main__"] = module
    sys.argv = [path]

    try:
        exec(compile(source, path, "exec"), module.__dict__)
        status = 0
    except SystemExit as stop:
        status = stop.code
    except BaseException:  # noqa: BLE001 - reported as the interpreter would
        sys.excepthook(*sys.exc_info())
        status = 1

    # `sys.exit`'s own rules: nothing is success, a number is itself, and anything else is printed and is a failure.
    if status is None:
        status = 0
    elif not isinstance(status, int):
        sys.stderr.write("%s\n" % (status,))
        status = 1

    return status


def proven(status):
    if status == 0:
        return ALLOWED
    if status == 2:
        return REFUSED
    return ERRORED


def judged(name):
    """Run the guard called `name` on this process's own streams, and return its proven status."""
    # No flush here: the interpreter's own, on the way out, leaves with 120 when it fails, which proves nothing.
    return proven(ran(*sourced(name)))


def overrun(names):
    """Refuse from the timer's thread, at once, whatever the guard still running is doing."""
    sys.stderr.write("run-guard.py: %s did not finish within %d s together; refusing the call rather than leaving "
                     "it to the hook's timeout, which admits it\n" % (" ".join(names), BUDGET))
    sys.stderr.flush()
    os._exit(REFUSED)


def judged_together(names):
    """Run each guard in turn on the one event, every one of them whatever the others said, and return one proven
    status: an admission only where each left 0, and at most one of them wrote a verdict, which is then written."""
    guards = [sourced(name) for name in names]
    timer = threading.Timer(BUDGET, overrun, [names])
    timer.daemon = True
    timer.start()
    event = sys.stdin.buffer.read()
    stdin, stdout = sys.stdin, sys.stdout
    kept = (sys.path[:], os.getcwd(), sys.pycache_prefix, sys.dont_write_bytecode, dict(os.environ))
    statuses, verdicts = [], []
    for path, source in guards:
        held = io.BytesIO()
        sys.stdin = io.TextIOWrapper(io.BytesIO(event), encoding="utf-8", errors="replace")
        sys.stdout = writer = io.TextIOWrapper(held, encoding=getattr(stdout, "encoding", None) or "utf-8",
                                               errors=getattr(stdout, "errors", None) or "strict")
        try:
            statuses.append(ran(path, source))
            writer.flush()
            verdict = held.getvalue()
        finally:
            # What one guard changed is not the next one's start: each began in a process of its own.
            sys.stdin, sys.stdout = stdin, stdout
            sys.path[:] = kept[0]
            os.chdir(kept[1])
            sys.pycache_prefix, sys.dont_write_bytecode = kept[2], kept[3]
            os.environ.clear()
            os.environ.update(kept[4])
        if verdict.strip():
            verdicts.append((os.path.basename(path), verdict))

    failed = [status for status in statuses if status != 0]
    if failed or len(verdicts) > 1:
        # Exit 2 is read from stderr alone, so each verdict goes there; two on stdout would parse as none.
        for name, verdict in verdicts:
            sys.stderr.write("%s: %s\n" % (name, verdict.decode("utf-8", "replace").strip()))
        return REFUSED if all(status == 2 for status in failed) else ERRORED
    try:
        for _, verdict in verdicts:
            stdout.buffer.write(verdict)
        stdout.flush()
        # Only once the verdict is out: a write that stalled is still inside the budget.
        timer.cancel()
    except Exception:  # noqa: BLE001 - a verdict that could not be written admits nothing
        sys.excepthook(*sys.exc_info())
        return ERRORED
    return ALLOWED


def main(argv):
    if sys.version_info < FLOOR:
        sys.stderr.write(
            "run-guard.py: Python %d.%d or newer is required and this is "
            "%d.%d; judging nothing\n" % (FLOOR + tuple(sys.version_info[:2])))
        return 1
    if len(argv) < 2 or any(os.path.basename(name) != name or not name for name in argv[1:]):
        sys.stderr.write("usage: run-guard.py <guard file name>...\n")
        return 1
    if len(argv) == 2:
        return judged(argv[1])
    return judged_together(argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
