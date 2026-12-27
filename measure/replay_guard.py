"""Replay the Bash commands of Claude Code transcripts through one or more guard hooks, each `--guard` in turn.

Each distinct (command, cwd) runs through each hook's stdin contract; the first that does not admit it decides, and
every use counts. Not refusals: a crash (exit 1), a refusal only a removed worktree earns, and a command naming
CLAUDE_PROJECT_DIR (unjudged). Exit 2: an unreadable guard or no --project directory."""

import argparse
import concurrent.futures
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys

# Run as `py -3.12 measure/replay_guard.py`, `measure/` is on the path and its parent is not.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from measure.stops import _lines, _parts, _transcripts, require_project  # noqa: E402

GUARD_TIMEOUT = 120
PROGRESS_EVERY = 5000

# The guard's own fail-closed branch: a deny, but no judgement of the command.
_CRASHED_DENY = "crashed the guard"
_UNJUDGED_STDERR = ("Traceback (most recent call last)", "not judging")
_CLIMB = re.compile(r"(?<![\w.])\.\.(?![\w.])")
_PROJECT_DIR = "CLAUDE_PROJECT_DIR"
_SESSION_VARIABLES = frozenset({_PROJECT_DIR, "HARNESS_DISPATCHED"})
_TEMP_VARIABLES = ("TMPDIR", "TEMP", "TMP")
_WORKTREE = re.compile(r"(?i)^(.+?)[\\/]\.claude[\\/]worktrees[\\/][^\\/]+(?:[\\/](.*))?$")


def touched(project, since, root):
    # The files written since the day, so a session started earlier is read; bash_uses counts a command by its own
    # timestamp, so that session's earlier commands are dropped.
    for path in _transcripts(project, root):
        try:
            used = path.stat().st_mtime
        except OSError:
            # Deleted since the listing: skipped, and the totals still print.
            continue
        if datetime.datetime.fromtimestamp(used, datetime.UTC) >= since:
            yield path


def _before(entry, since):
    """Whether the entry is stamped before `since`; one with no stamp it can read is kept."""
    stamp = entry.get("timestamp")
    if since is None or not isinstance(stamp, str):
        return False
    try:
        return datetime.datetime.fromisoformat(stamp).astimezone(datetime.UTC) < since
    except ValueError:
        return False


def transcripts(project, since, root):
    # Subagents write their own files, under a directory touched() stops above.
    yield from touched(project, since, root)
    yield from touched(f"{project}/*/subagents", since, root)


def bash_uses(transcript, since=None):
    try:
        for entry in _lines(transcript):
            if entry.get("type") != "assistant" or _before(entry, since):
                continue
            for part in _parts(entry):
                if part.get("type") != "tool_use" or part.get("name") != "Bash":
                    continue
                command = (part.get("input") or {}).get("command")
                if isinstance(command, str):
                    yield command, entry.get("cwd") or "", entry.get("sessionId") or transcript.stem
    except OSError:
        # Deleted since the listing: skipped, and the totals still print.
        return


def event_for(command, cwd, session):
    return {
        "session_id": session,
        "cwd": cwd,
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
    }


def read_verdict(returncode, stdout, stderr):
    """Read the hook's contract: `("refused"|"admitted"|"crashed", detail)`."""
    if any(mark in stderr for mark in _UNJUDGED_STDERR):
        return "crashed", stderr.strip()[-500:]
    if returncode == 2:
        return "refused", stderr.strip()
    if returncode != 0:
        return "crashed", f"exit {returncode}: {stderr.strip()[-500:]}"
    if not stdout.strip():
        return "admitted", None
    try:
        decision = json.loads(stdout)["hookSpecificOutput"]
    except (ValueError, KeyError, TypeError):
        return "crashed", f"no verdict in stdout: {stdout[:500]}"
    if not isinstance(decision, dict):
        return "crashed", f"no verdict in stdout: {stdout[:500]}"
    if decision.get("permissionDecision") != "deny":
        return "admitted", None
    reason = decision.get("permissionDecisionReason", "")
    return ("crashed" if _CRASHED_DENY in reason else "refused"), reason


def run_guard(guard, command, cwd, session, temp_root=None):
    # The caller's CLAUDE_PROJECT_DIR and HARNESS_DISPATCHED are this run's, not the recorded session's.
    env = {k: v for k, v in os.environ.items() if k not in _SESSION_VARIABLES}
    if temp_root is not None:
        # The guard places a scratch path against the temp root, which is the recorded session's and not the caller's.
        env.update(dict.fromkeys(_TEMP_VARIABLES, temp_root))
    try:
        done = subprocess.run(
            [sys.executable, str(guard)],
            input=json.dumps(event_for(command, cwd, session)).encode("utf-8"),
            capture_output=True,
            timeout=GUARD_TIMEOUT,
            cwd=cwd if cwd and os.path.isdir(cwd) else None,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "crashed", f"no verdict in {GUARD_TIMEOUT}s"
    return read_verdict(
        done.returncode,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"),
    )


def image(cwd):
    """For a cwd in a removed worktree, the same place in the main checkout, else `None`."""
    found = _WORKTREE.match(cwd)
    if found is None:
        return None
    root, rest = found.group(1), found.group(2)
    place = os.path.join(root, rest) if rest else root
    return place if os.path.isdir(place) else None


def judge(guard, command, cwd, session, temp_root=None):
    """`read_verdict`'s pair, `"gone"` for a refusal only a removed worktree earns, `"unjudged"` for CLAUDE_PROJECT_DIR.

    One whose command holds no `..` to climb out of the worktree is judged again from the same place in the main
    checkout; run_guard strips CLAUDE_PROJECT_DIR, so a guard would place nothing spelled through it and admit it.
    """
    if _PROJECT_DIR in command:
        return "unjudged", f"names {_PROJECT_DIR}, which the replay cannot set to the recorded session's root"
    kind, detail = run_guard(guard, command, cwd, session, temp_root)
    gone = kind == "refused" and cwd and not os.path.isdir(cwd) and not _CLIMB.search(command)
    place = image(cwd) if gone else None
    if place is None:
        return kind, detail
    again = run_guard(guard, command, place, session, temp_root)
    return ("gone", detail) if again[0] == "admitted" else again


def judge_all(guards, command, cwd, session, temp_root=None):
    """`judge`'s pair from the first of `guards` that does not admit the command, else admitted.

    With more than one guard, the detail opens with the deciding hook's file name, so a row says whose verdict it is.
    """
    for guard in guards:
        kind, detail = judge(guard, command, cwd, session, temp_root)
        if kind != "admitted":
            return kind, f"{guard.name}: {detail}" if len(guards) > 1 else detail
    return "admitted", None


def replay(guards, uses, workers, temp_root=None):
    """`(commands, rows)`: every use counted, one row per distinct (command, cwd)."""
    total = 0
    distinct = {}
    for command, cwd, session in uses:
        total += 1
        row = distinct.setdefault((command, cwd), {"session": session, "count": 0})
        row["count"] += 1
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        verdicts = pool.map(
            lambda item: judge_all(guards, item[0][0], item[0][1], item[1]["session"], temp_root),
            distinct.items(),
        )
        for index, (item, verdict) in enumerate(zip(distinct.items(), verdicts), 1):
            (command, cwd), row = item
            rows.append({**row, "command": command, "cwd": cwd, "verdict": verdict})
            if index % PROGRESS_EVERY == 0:
                print(f"{index}/{len(distinct)} distinct", file=sys.stderr, flush=True)
    return total, rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True, help="project directory name or glob under --root")
    parser.add_argument("--since", required=True, type=datetime.date.fromisoformat)
    parser.add_argument(
        "--guard",
        required=True,
        type=pathlib.Path,
        action="append",
        help="a hook to run; repeated, each runs in order and the first refusal decides")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path.home() / ".claude" / "projects")
    parser.add_argument(
        "--temp-root",
        help="the recorded session's temp root, set as TMPDIR, TEMP and TMP for each "
        "guard; without it the caller's own is inherited")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    args = parser.parse_args(argv)
    require_project(parser, args.project, args.root)
    guards = [guard.resolve() for guard in args.guard]
    for guard in guards:
        try:
            guard.read_bytes()
        except OSError as error:
            print(f"replay_guard: cannot read the guard: {error}", file=sys.stderr)
            return 2
    temp_root = args.temp_root
    if temp_root is not None:
        # gettempdir() resolves a relative root against the guard's cwd and skips a missing one for the platform
        # default, so neither is the recorded root.
        temp_root = os.path.abspath(temp_root)
        if not os.path.isdir(temp_root):
            print(f"replay_guard: --temp-root is not an existing directory: {temp_root}", file=sys.stderr)
            return 2
    since = datetime.datetime.combine(args.since, datetime.time.min, datetime.UTC)
    uses = (use for path in transcripts(args.project, since, args.root) for use in bash_uses(path, since))
    commands, rows = replay(guards, uses, args.workers, temp_root)
    refused = crashed = gone = unjudged = 0
    for row in rows:
        kind, detail = row.pop("verdict")
        if kind == "admitted":
            continue
        if kind == "refused":
            refused += row["count"]
            print(json.dumps({**row, "reason": detail}))
        elif kind == "gone":
            gone += row["count"]
            print(json.dumps({**row, "gone": detail}))
        elif kind == "unjudged":
            unjudged += row["count"]
            print(json.dumps({**row, "unjudged": detail}))
        else:
            crashed += row["count"]
            print(json.dumps({**row, "crash": detail}))
    if gone:
        print(json.dumps({"gone": gone}))
    if unjudged:
        print(json.dumps({"unjudged": unjudged}))
    if crashed:
        print(json.dumps({"crashed": crashed}))
    print(json.dumps({"commands": commands, "refused": refused}))
    return 1 if crashed else 0


if __name__ == "__main__":
    sys.exit(main())
