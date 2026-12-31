"""The recorded seconds the harness suite's slices are cut by: the medians of `main`'s last green runs, and the one
issue filed when the cut has grown lopsided or too long. Committed, not read at run time: each slice cuts the suite on
its own, so all must read the same seconds, and a leg's proof (`harness-legs.py`) has to move with them."""

import importlib.util
import json
import re
import statistics
import subprocess
import tempfile
from pathlib import Path

from harness_sync.action_pins import PinError, file, run_gh

SECONDS = "payload/.claude/scripts/suite-seconds.json"
RUNNER = "payload/.claude/scripts/shard-harness-suite.py"
SYSTEMS = ("darwin", "linux", "win32")
ARTEFACT = "harness-timings-"
CLASS = re.compile(r"\w+(?:\.\w+)+", re.ASCII)
SLICE = re.compile(r"slice (\d+)(?:-(\d+))?/(\d+)")
# A leg `main` had proved ran nothing and kept no time, so a system's last timed run may be several pushes back.
RUNS = 40
# How many of them a class's seconds are the median of. One hosted Windows machine ran the same slice in 737 s of
# classes where another took 1235, so the seconds of one run cut the suite by which machine each class happened to meet.
SAMPLES = 5
# How many times an even cut's longest slice the longest has to cost before a renewal is worth a pull request and a sync
# to every target. Both costs are of the medians, so one slow hosted machine does not reach it.
GAIN = 1.3
# The wall a slice's suite stays under, so its job, with the setup around it, leaves the guard inside six minutes.
WALL = 240
# `gh-issue-owned.sh` admits this title, so /dispatch may launch the issue: nothing but numbers, a system's name and a
# commit goes in the body.
TITLE = "The harness suite's slices are out of balance"


class Timed:
    """One system's whole suite as `main` last timed it: that run's commit and slices' lines, in order, and each of its
    classes' median seconds over it and the runs before it."""

    def __init__(self, commit: str, lines: list[dict], before: tuple[list[dict], ...] = ()):
        self.commit, self.lines = commit, lines
        taken = [{name: seconds for line in run for name, seconds in line["classes"].items()} for run in (
            lines,
            *before)]
        self.classes = {name: round(statistics.median(run[name] for run in taken if name in run), 3)
                        for name in taken[0] if CLASS.fullmatch(name)}


def span(line: dict) -> tuple[int, int, int] | None:
    """The first and last slice a timing line ran and how many there are, or None where it ran no slice."""
    part = SLICE.fullmatch(line["mode"])
    return part and (int(part[1]), int(part[2] or part[1]), int(part[3]))


def whole(lines: list[dict]) -> list[dict] | None:
    """One system's lines in slice order when they are the whole suite once, each green; None for anything less."""
    if len(lines) == 1 and lines[0]["mode"] == "whole":
        return lines if lines[0]["exit"] == 0 else None
    if not lines or any(span(line) is None or line["exit"] != 0 for line in lines):
        return None
    ordered = sorted(lines, key=span)
    # Each slice once: one timed twice in a run is two times for its classes, and neither is chosen here.
    ran = [index for first, last, _ in map(span, ordered) for index in range(first, last + 1)]
    counts = {count for _, _, count in map(span, ordered)}
    if len(counts) != 1 or ran != list(range(1, counts.pop() + 1)):
        return None
    return ordered if sum(line["tests"] for line in ordered) == ordered[0]["discovered"] else None


def downloaded(run: int, gh=run_gh) -> list[dict]:
    """Every timing line a run kept, [] where it kept none or GitHub has since dropped them."""
    kept = json.loads(gh(["api", f"repos/{{owner}}/{{repo}}/actions/runs/{run}/artifacts?per_page=100"]))["artifacts"]
    if not any(one["name"].startswith(ARTEFACT) and not one["expired"] for one in kept):
        return []
    with tempfile.TemporaryDirectory() as temp:
        gh(["run", "download", str(run), "--pattern", f"{ARTEFACT}*", "--dir", temp])
        return [json.loads(line) for path in sorted(Path(temp).rglob("*.jsonl"))
                for line in path.read_text(encoding="utf-8").splitlines()]


def newest(gh=run_gh, read=downloaded) -> dict[str, Timed]:
    """Each system's suite as `main`'s last green push runs timed it whole, `SAMPLES` of them if there are as many."""
    runs = json.loads(gh([
        "run",
        "list",
        "--workflow",
        "ci.yml",
        "--branch",
        "main",
        "--event",
        "push",
        "--status",
        "success",
        "--limit",
        str(RUNS),
        "--json",
        "databaseId,headSha"]))
    found = {system: [] for system in SYSTEMS}
    for run in runs:
        if all(len(taken) == SAMPLES for taken in found.values()):
            break
        lines = read(run["databaseId"], gh)
        for system, taken in found.items():
            ordered = whole([line for line in lines if line["os"] == system]) if len(taken) < SAMPLES else None
            if ordered:
                taken.append((run["headSha"], ordered))
    missing = ", ".join(system for system, taken in found.items() if not taken)
    if missing:
        raise PinError(f"none of main's last {len(runs)} green runs timed the whole suite on {missing}")
    return {system: Timed(*taken[0], tuple(lines for _, lines in taken[1:])) for system, taken in found.items()}


def text(timed: dict[str, Timed]) -> str:
    """The file: a class a line, so a renewal's diff reads as one."""
    names = sorted({name for one in timed.values() for name in one.classes})
    rows = ",\n".join(f"    {json.dumps(name)}: " + json.dumps(
        {system: timed[system].classes[name] for system in sorted(timed) if name in timed[system].classes})
        for name in names)
    commits = json.dumps({system: timed[system].commit for system in sorted(timed)})
    return f'{{\n  "commit": {commits},\n  "seconds": {{\n{rows}\n  }}\n}}\n'


def loads(
    root: Path,
    seconds: dict[str, float],
    legs: list[list[str]],
    spans: list[tuple[int, int, int]]
) -> tuple[list[float], list[float]]:
    """What each of `legs`, the classes a leg ran, costs at `seconds`, and what each would were the runner to cut by
    them, by its own rule, each leg running its slices of `spans`."""
    spec = importlib.util.spec_from_file_location("shard_harness_suite_costs", root / RUNNER)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    runner.WEIGHT = seconds
    cut = runner.partition([f"{name}.x" for name in sorted(seconds)], spans[0][2])
    recut = [[test_id for ids in cut[first - 1:last] for test_id in ids] for first, last, _ in spans]
    ran = [[f"{name}.x" for name in names] for names in legs]
    return tuple([sum(runner.costed(ids)[1].values()) for ids in cut] for cut in (ran, recut))


def lopsided(root: Path, timed: dict[str, Timed]) -> list[str]:
    """A line for each sliced system whose longest slice costs `GAIN` times an even cut's, and one for each
    needing another slice."""
    found = []
    for system, one in sorted(timed.items()):
        count = len(one.lines)
        if count == 1:
            continue
        ran, recut = loads(
            root,
            one.classes,
            [[name for name in line["classes"] if name in one.classes]
             for line in one.lines],
            [span(line) for line in one.lines])
        gain, wall = max(ran) / max(recut), max(line["wall"] for line in one.lines)
        at = f"`{system}`, {count} legs at `{one.commit}`"
        if gain >= GAIN:
            found.append(f"{at}: the longest took {wall:.0f} s, and its classes cost {gain:.2f} times what an even "
                         f"cut's longest would")
        if wall / gain > WALL:
            found.append(f"{at}: the longest would take {wall / gain:.0f} s evenly cut, over {WALL}, so "
                         f"`.github/workflows/ci.yml` needs another leg")
    return found


def body(lines: list[str], run_url: str) -> str:
    rows = "\n".join(f"- {line}" for line in lines)
    return f"""The harness suite's slices no longer share it evenly, or no longer fit their bound:

{rows}

Severity: medium.

Run `py -3.14 -m harness_sync suite-seconds --write` and commit `{SECONDS}` as it writes it. For a line that asks for \
another leg, cut the system's slices anew in the matrix of `.github/workflows/ci.yml` too, one slice more, or other \
spans where its legs run spans (docs/harness-boundaries.md, *The suite's shard runner*).

Filed by `.github/workflows/suite-seconds.yml`, which rewrites this list each week while the issue is open: {run_url}
"""


def run(root: Path, run_url: str | None, write: bool = False) -> int:
    """Print what is out of balance; with `write`, renew the file; with a run's URL, file it. 0 when nothing is, or
    it was written or filed, 1 otherwise."""
    try:
        timed = newest()
        if write:
            (root / SECONDS).write_text(text(timed), encoding="utf-8", newline="\n")
            print(f"{SECONDS}: " + ", ".join(f"{system} at {one.commit[:7]}" for system, one in sorted(timed.items())))
            return 0
        lines = lopsided(root, timed)
        print("\n".join(lines) or "every system's slices share the suite evenly, inside their bound")
        if lines and run_url:
            print(file(lines, run_url, title=TITLE, wording=body))
            return 0
    except (PinError, subprocess.TimeoutExpired) as error:
        print(f"::error::{error}")
        return 1
    return 1 if lines else 0
