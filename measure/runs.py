"""Count what a merged task's session waited for and which suites it ran, from Claude Code transcripts.

`kind_of` tells one test class from a whole suite, which a count of calls alone does not. Field shapes:
transcript-shapes.md.
"""

import argparse
import collections
import datetime
import json
import pathlib
import re
import statistics
import sys

from measure import stops

_RUNNER = re.compile(r"\bpy(?:thon)?[\d.]*(?:\.exe)?(?: -\S+)* \S*shard-harness-suite\.py")
_SUITE = re.compile(r"-m unittest\b|\bpy(?:thon)?[\d.]*(?:\.exe)?(?: -\S+)* \S*\btest_\w+\.py")
_DISCOVER = re.compile(r"-m unittest\b[^\n;|&]*\bdiscover\b([^\n;|&]*)")
_ONE_FILE = re.compile(r"-p[ =]?[\"']?(?!test_?\*\.py)[\w*.]+")
# `test_x.Class`, `test_x.py Class`, or a name filter: less than a module.
_CLASS = re.compile(r"\btest_\w+(?:\.py)?[. ][A-Z]\w*|\s-k\s")
_WAIT = re.compile(r"\bpr-checks\.sh\b[^\n;|&]*--(?:watch|rerun)")
_MOVES = re.compile(r"\bgit push\b|git-push-force\.sh|git-rebase-onto-main\.sh|git-reword-pr\.sh|git-trailer-pr\.sh")
# The helper run with its arguments, not a search for its name.
_OPENS = re.compile(r"\bbash\s+\S*gh-pr-create\.sh[\"']?\s+\w")
_LANDS = re.compile(r"\bbash\s+\S*gh-pr-merge\.sh[\"']?\s+\d+\s+\w")
_ENDED = re.compile(r"<tool-use-id>([\w-]+)</tool-use-id>")
KINDS = ("class", "module", "suite", "selective", "whole")


def kind_of(command):
    """Which of `KINDS` a shell command runs, or None: a class or a filter, whole modules, a directory's suites, and the
    shard runner's selection or its whole suite."""
    if _RUNNER.search(command):
        return "selective" if "--selective" in command else "whole"
    if not _SUITE.search(command):
        return None
    if _CLASS.search(command):
        return "class"
    found = _DISCOVER.search(command)
    return "suite" if found and not _ONE_FILE.search(found.group(1)) else "module"


def _seconds(entry):
    try:
        return datetime.datetime.fromisoformat(entry["timestamp"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def read(transcript):
    """What one session ran: `{"runs": [(kind, seconds)], "waits": [(seconds, replaced)], "landing": seconds}`, or None
    where it merged nothing. A run whose end is not in the transcript has None for its seconds."""
    calls, ends, notices, refused = {}, {}, {}, set()
    for entry in stops._lines(transcript):
        at = _seconds(entry)
        if at is None or entry.get("isSidechain"):
            continue
        for part in stops._parts(entry):
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_use" and part.get("name") in ("Bash", "PowerShell"):
                given = part.get("input") or {}
                calls[part.get("id")] = (at, str(given.get("command", "")), bool(given.get("run_in_background")))
            elif part.get("type") == "tool_result":
                ends.setdefault(part.get("tool_use_id"), at)
                if part.get("is_error"):
                    refused.add(part.get("tool_use_id"))
        # A background task's result comes at once and its end in a notice.
        kinds = {part.get("type") for part in stops._parts(entry) if isinstance(part, dict)}
        if entry.get("type") == "user" and "tool_result" not in kinds:
            for name in _ENDED.findall(stops._flatten((entry.get("message") or {}).get("content") or "")):
                notices.setdefault(name, at)
    done = [(at, command) for name, (at, command, _) in calls.items() if name in ends and name not in refused]
    lands = [at for at, command in done if _LANDS.search(command)]
    if not lands:
        return None
    opens = [at for at, command in done if _OPENS.search(command)]
    moves = [at for at, command, _ in calls.values() if _MOVES.search(command)]
    runs, waits = [], []
    for name, (at, command, behind) in calls.items():
        end = (notices if behind else ends).get(name)
        took = None if end is None else end - at
        if _WAIT.search(command):
            waits.append((took, any(moved > at for moved in moves)))
        elif kind := kind_of(command):
            runs.append((kind, took))
    return {"runs": runs, "waits": waits, "landing": max(lands) - min(opens) if opens else None}


def _spread(values):
    if not values:
        return {"median": None, "p90": None}
    ordered = sorted(values)
    return {"median": statistics.median(ordered), "p90": ordered[max(0, -(-9 * len(ordered) // 10) - 1)]}


def summarise(rows):
    """The totals over the sessions that merged: runs by kind, waits, those on a head replaced later, and the landing."""
    hours, calls = collections.Counter(), collections.Counter()
    for row in rows:
        for kind, took in row["runs"]:
            calls[kind] += 1
            hours[kind] += took or 0
    waits = [wait for row in rows for wait in row["waits"]]
    return {
        "sessions": len(rows),
        "runs": {kind: {"calls": calls[kind], "hours": round(hours[kind] / 3600, 1)} for kind in KINDS},
        "runs a session": _spread([len(row["runs"]) for row in rows]),
        "waits": {
            "calls": len(waits),
            "hours": round(sum(took or 0 for took, _ in waits) / 3600, 1),
            "on a head replaced later": sum(replaced for _, replaced in waits),
            "hours on those": round(sum(took or 0 for took, replaced in waits if replaced) / 3600, 1)},
        "waits a session": _spread([len(row["waits"]) for row in rows]),
        "minutes from opening to merge": _spread(
            [round(row["landing"] / 60, 1) for row in rows if row["landing"] is not None])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True, help="project directory name or glob under --root")
    parser.add_argument("--since", required=True, type=datetime.date.fromisoformat, help="the first day, in UTC")
    parser.add_argument("--until", type=datetime.date.fromisoformat, help="the last day, itself included")
    parser.add_argument("--last", type=int, help="only the newest so many sessions that merged")
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path.home() / ".claude" / "projects")
    args = parser.parse_args(argv)
    if args.last is not None and args.last < 1:
        parser.error("--last takes a count of one or more")
    stops.require_project(parser, args.project, args.root)
    day = lambda date: datetime.datetime.combine(date, datetime.time.min, datetime.UTC)  # noqa: E731
    before = day(args.until + datetime.timedelta(days=1)) if args.until else None
    rows = []
    for path in stops.sessions(args.project, day(args.since), args.root, before):
        try:
            row = read(path)
        except OSError:
            # Deleted since the listing.
            continue
        if row:
            rows.append((stops._started(path), row))
    rows.sort(key=lambda item: item[0])
    print(json.dumps(summarise([row for _, row in rows][-(args.last or 0):]), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
