#!/usr/bin/env python3
"""Fail the build when a slice of the repository holds more duplicated lines than its recorded baseline.

`measure` runs the pinned jscpd over each slice, `check` judges its reports and `record` lowers the baseline to them.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

BASELINE = ".github/duplication-gate/baseline.json"
REPORT = "jscpd-report.json"
NAMES = "files.json"

# What a clone is. Changing either moves every target's count, so it is a change to every baseline.
MIN_TOKENS = 70
MIN_LINES = 8
# jscpd's defaults leave out a file over 1000 lines or 100 KB without a word, so a file could grow out of the count.
MAX_LINES = 10_000_000
MAX_SIZE = "1gb"

SLICE_NAME = re.compile(r"[a-z][a-z0-9-]*")
SHOWN = 10


class Refused(Exception):
    """The gate cannot judge, which is never a pass."""


@dataclass(frozen=True)
class Slice:
    name: str
    files: tuple[str, ...]
    without: tuple[str, ...]
    recorded: bool
    # None once recorded is a slice the target leaves unbounded.
    limit: int | None


@dataclass(frozen=True)
class Measured:
    sources: int
    lines: int
    duplicated: int
    clones: list[dict]


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, check=False)
    if done.returncode != 0:
        raise Refused(f"git {args[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8", "surrogateescape")


def globs_of(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(g, str) and g and g[0] not in "/:" for g in value):
        raise Refused(f"{where} is not a list of globs relative to the repository's root")
    return tuple(value)


def parse(text: str) -> tuple[list[Slice], tuple[str, ...]]:
    """The baseline's slices, and the globs it declares outside every one."""
    try:
        data = json.loads(text)
    except ValueError as error:
        raise Refused(f"{BASELINE} is not JSON: {error}") from error
    if not isinstance(data, dict) or set(data) - {"slices", "outside"} or not isinstance(data.get("slices"), dict):
        raise Refused(f"{BASELINE} is an object of `slices` and, if wanted, `outside`")
    if not data["slices"]:
        raise Refused(f"{BASELINE} names no slice, so nothing would be read")
    slices = []
    for name, entry in data["slices"].items():
        if not SLICE_NAME.fullmatch(name):
            raise Refused(f"the slice name {name!r} is not lowercase letters, digits and hyphens")
        if not isinstance(entry, dict) or set(entry) - {"files", "except", "duplicated_lines"}:
            raise Refused(f"slice {name} is an object of `files`, `except` and `duplicated_lines`")
        limit = entry.get("duplicated_lines")
        if limit is not None and (type(limit) is not int or limit < 0):
            raise Refused(f"slice {name}: duplicated_lines is not a count of lines, or null for unbounded")
        files = globs_of(entry.get("files"), f"slice {name}: files")
        if not files:
            raise Refused(f"slice {name}: files is empty, so it would read every file")
        slices.append(Slice(
            name,
            files,
            globs_of(entry.get("except", []), f"slice {name}: except"),
            "duplicated_lines" in entry,
            limit))
    return slices, globs_of(data.get("outside", []), "outside")


def load(root: Path) -> tuple[list[Slice], tuple[str, ...]] | None:
    path = root / BASELINE
    return parse(path.read_text(encoding="utf-8")) if path.is_file() else None


def tracked(root: Path, files: tuple[str, ...], without: tuple[str, ...] = ()) -> list[str]:
    """The regular files git tracks under the globs, sorted: a link or a submodule holds no code of its own."""
    if not files:
        return []
    # Two listings, not one with `:(exclude)`: git answers a glob under `src/` less one under `e2e/` with no file.
    left = set(tracked(root, without))
    found = []
    for row in git(root, "ls-files", "-s", "-z", "--", *(f":(glob){g}" for g in files)).split("\0"):
        mode, _, path = row.partition(" ")
        if mode in ("100644", "100755"):
            name = path.split("\t", 1)[1]
            if name not in left and (root / name).is_file():
                found.append(name)
    return sorted(set(found))


def select(root: Path, slices: list[Slice]) -> dict[str, list[str]]:
    """Each slice's files. A slice that reads nothing is refused, and so is a file two slices would both count."""
    chosen: dict[str, list[str]] = {}
    owner: dict[str, str] = {}
    for part in slices:
        chosen[part.name] = tracked(root, part.files, part.without)
        if not chosen[part.name]:
            raise Refused(f"slice {part.name} matches no tracked file, so it would pass unread")
        for path in chosen[part.name]:
            if path in owner:
                raise Refused(f"{path} is in both {owner[path]} and {part.name}")
            owner[path] = part.name
    return chosen


def unread(root: Path, chosen: dict[str, list[str]], outside: tuple[str, ...]) -> list[str]:
    """Tracked files of a kind some slice reads that no slice does and `outside` does not name."""
    read = {path for paths in chosen.values() for path in paths}
    kinds = sorted({PurePosixPath(path).suffix for path in read} - {""})
    return [path for path in tracked(root, tuple(f"**/*{kind}" for kind in kinds), outside) if path not in read]


def measure(root: Path, slices: list[Slice], jscpd: Path, reports: Path) -> None:
    program = jscpd / "node_modules" / "jscpd" / "bin" / "jscpd"
    if not program.is_file():
        raise Refused(f"{program} is not there: run `npm ci --ignore-scripts` in {jscpd}")
    node = shutil.which("node")
    if node is None:
        raise Refused("node is not on PATH")
    for name, paths in select(root, slices).items():
        place = reports / name
        shutil.rmtree(place, ignore_errors=True)
        # A copy, so no `.jscpd.json`, `package.json` or ignore file of the repository's steers the count, under
        # numbered directories, so every host walks it in one order. Line endings are folded for the same reason.
        for number, path in enumerate(paths):
            copy = place / "tree" / f"{number:06}" / PurePosixPath(path).name
            copy.parent.mkdir(parents=True)
            copy.write_bytes((root / path).read_bytes().replace(b"\r\n", b"\n"))
        (place / NAMES).write_text(json.dumps(paths, indent=1), encoding="utf-8")
        (place / "config.json").write_text(
            json.dumps({
                "minTokens": MIN_TOKENS,
                "minLines": MIN_LINES,
                "maxLines": MAX_LINES,
                "maxSize": MAX_SIZE,
                "mode": "mild",
                "reporters": ["json"],
                "output": ".",
                "gitignore": False,
                "noTips": True}),
            encoding="utf-8")
        done = subprocess.run(
            [node, str(program.resolve()), "--config", "config.json", "tree"],
            cwd=place,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False)
        if done.returncode != 0 or not (place / REPORT).is_file():
            raise Refused(f"jscpd left no report for {name}, exit {done.returncode}: {done.stdout}{done.stderr}")


def read_report(reports: Path, name: str) -> Measured:
    """A slice's counts, each file under its own name, refused unless jscpd read every file that could hold a clone."""
    place = reports / name
    try:
        paths = json.loads((place / NAMES).read_text(encoding="utf-8"))
        report = json.loads((place / REPORT).read_text(encoding="utf-8"))
        total = report["statistics"]["total"]
        sources = {source for entry in report["statistics"]["formats"].values() for source in entry["sources"]}
        seen = {number_of(source) for source in sources}
        clones = [{
            "lines": clone["lines"],
            "at": [(paths[number_of(side["name"])], side["start"])
                   for side in (clone["firstFile"], clone["secondFile"])]}
                  for clone in report["duplicates"]]
        counted = Measured(len(seen), total["lines"], total["duplicatedLines"], clones)
        if not all(type(n) is int and n >= 0 for n in (counted.lines, counted.duplicated)):
            raise ValueError("a count that is not a whole number")
        copies = {number: place / "tree" / f"{number:06}" / PurePosixPath(path).name
                  for number, path in enumerate(paths)}
        missed = [paths[number] for number, copy in copies.items()
                  if number not in seen and copy.read_bytes().count(b"\n") + 1 >= MIN_LINES]
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        raise Refused(f"slice {name} has no report that reads as jscpd's, so `measure` it: {error!r}") from error
    if missed:
        raise Refused(f"jscpd did not read {len(missed)} of slice {name}'s files, {', '.join(missed[:SHOWN])} among them")
    return counted


def number_of(source: str) -> int:
    """The numbered directory a path in the report sits in, whichever separator the host writes."""
    found = re.search(r"(?:^|[\\/])tree[\\/](\d{6})[\\/]", source)
    if found is None:
        raise ValueError(f"{source} is not a file of the measured tree")
    return int(found.group(1))


def loosened(before: list[Slice], after: list[Slice]) -> list[str]:
    """What a pull request's own baseline gives up against its base's."""
    now = {part.name: part for part in after}
    notes = []
    for old in before:
        new = now.get(old.name)
        if new is None:
            notes.append(f"slice {old.name} is gone from the baseline")
            continue
        if (old.files, old.without) != (new.files, new.without):
            notes.append(f"slice {old.name} reads other files than its base's")
        if old.limit is not None and (new.limit is None or new.limit > old.limit):
            notes.append(f"slice {old.name} goes from {old.limit} duplicated lines to "
                         f"{'unbounded' if new.limit is None else new.limit}")
    return notes


def base_slices(root: Path, base: str) -> list[Slice]:
    """The base commit's slices, none where it has no baseline or one the pull request may be there to repair."""
    if not git(root, "ls-tree", "--name-only", base, "--", BASELINE).strip():
        return []
    text = git(root, "show", f"{base}:{BASELINE}")
    try:
        return parse(text)[0]
    except Refused as error:
        print(f"::warning::duplication-gate: the base commit's baseline is not compared: {error}")
        return []


def show(clones: list[dict], changed: set[str]) -> None:
    """The clones likeliest to be the rise: those in a file the pull request changes, the longest first."""
    ranked = sorted(clones, key=lambda c: (not any(path in changed for path, _ in c["at"]), -c["lines"]))
    for clone in ranked[:SHOWN]:
        # Starts and no ends: where a third file carries a match on, jscpd gives its end line to the second.
        print(f"  {clone['lines']} lines: " + " = ".join(f"{path}:{start}" for path, start in clone["at"]))


def check(root: Path, reports: Path, base: str | None) -> int:
    loaded = load(root)
    before = base_slices(root, base) if base else []
    slices, outside = loaded or ([], ())
    for note in loosened(before, slices):
        print(f"::warning::duplication-gate: {note}")
    if loaded is None:
        print(f"duplication-gate: no {BASELINE}, so there is nothing to judge")
        return 0
    stray = unread(root, select(root, slices), outside)
    if stray:
        print(f"::warning::duplication-gate: {len(stray)} files of a kind a slice reads are in no slice, "
              f"{', '.join(stray[:SHOWN])} among them; add them to a slice, or to `outside`")
    changed = set(git(root, "diff", "--name-only", "-z", f"{base}...HEAD").split("\0")) if base else set()
    failed = False
    for part in slices:
        counted = read_report(reports, part.name)
        if not part.recorded:
            raise Refused(f"slice {part.name} has no duplicated_lines: `record` it, or set null to leave it unbounded")
        bound = "unbounded" if part.limit is None else f"baseline {part.limit}"
        print(f"duplication-gate: {part.name}: {counted.duplicated} duplicated lines of {counted.lines} in "
              f"{counted.sources} files, {bound}")
        if part.limit is None:
            continue
        if counted.duplicated > part.limit:
            failed = True
            print(f"::error::duplication-gate: {part.name} holds {counted.duplicated} duplicated lines, over its "
                  f"baseline of {part.limit}")
            show(counted.clones, changed)
        elif counted.duplicated < part.limit:
            print(f"::notice::duplication-gate: {part.name} is {part.limit - counted.duplicated} lines under its "
                  f"baseline; `record` lowers it")
    return 1 if failed else 0


def record(root: Path, reports: Path, allowed: list[str]) -> int:
    loaded = load(root)
    if loaded is None:
        raise Refused(f"no {BASELINE} to record into: write its slices first")
    unknown = set(allowed) - {part.name for part in loaded[0]}
    if unknown:
        raise Refused(f"no slice named {', '.join(sorted(unknown))}")
    path = root / BASELINE
    data = json.loads(path.read_text(encoding="utf-8"))
    refused = False
    for part in loaded[0]:
        counted = read_report(reports, part.name).duplicated
        if part.recorded and part.limit is None:
            print(f"{part.name}: unbounded, {counted} measured")
        elif part.limit is not None and counted > part.limit and part.name not in allowed:
            refused = True
            print(
                f"{part.name}: {counted} measured, over {part.limit}; `--raise {part.name}` records a rise",
                file=sys.stderr)
        else:
            data["slices"][part.name]["duplicated_lines"] = counted
            print(f"{part.name}: {'unrecorded' if part.limit is None else part.limit} -> {counted}")
    if refused:
        return 1
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."), help="the checkout's root")
    verbs = parser.add_subparsers(dest="verb", required=True)
    measuring = verbs.add_parser("measure")
    measuring.add_argument("--jscpd", type=Path, required=True, help="the directory `npm ci` ran in")
    checking = verbs.add_parser("check")
    checking.add_argument("--base", help="the pull request's base commit, to say what its baseline gives up")
    recording = verbs.add_parser("record")
    recording.add_argument("--raise", dest="allowed", action="append", default=[], metavar="SLICE")
    for verb in (measuring, checking, recording):
        verb.add_argument("--reports", type=Path, required=True, help="the directory `measure` writes")
    args = parser.parse_args(argv)
    try:
        if args.verb == "check":
            return check(args.root, args.reports, args.base)
        if args.verb == "record":
            return record(args.root, args.reports, args.allowed)
        loaded = load(args.root)
        if loaded is None:
            raise Refused(f"no {BASELINE}, so there is no slice to measure")
        measure(args.root, loaded[0], args.jscpd, args.reports)
        return 0
    except Refused as error:
        print(f"::error::duplication-gate: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
