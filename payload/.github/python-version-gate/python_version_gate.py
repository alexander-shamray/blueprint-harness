"""The Python version gate: `.harness/python-version` names the one version, and no file names another.

Read are a workflow's `python-version`, a `py -3.x` or `python3.x` in any text file, and a pinned set's `Locked for`.
Prose is not: "Python 3.12 or newer" is a floor. While `.harness/python-version-before` is there, the version it names
is passed too, unless `--strict` is given."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Collection
from pathlib import Path
from typing import NamedTuple

VERSION_FILE = ".harness/python-version"
# The version being left. A sync brings the new one to a target whose own files still name the old.
BEFORE_FILE = ".harness/python-version-before"
# History says what was true when it was written: decision records, changelogs, archived plans, a dated baseline with
# its commands as they ran, and recorded reviews, which quote the files of their day.
HISTORY = re.compile(
    r"(?i)(?:^|/)(?:docs/superpowers|adrs?|archive)/"
    r"|(?:^|/)(?:changelog(?:[^/]*\.(?:md|rst|txt))?|baseline-\d{4}-\d{2}(?:-\d{2})?\.md|reviews\.json)$")
# A suite's literals are its cases, and some name another version on purpose.
SUITE = re.compile(r"(?:^|/)test_[^/]*\.py$")
WORKFLOW = re.compile(r"(?:^|/)(?:\.github/.*|action)\.ya?ml$")
REQUIREMENTS = re.compile(r"(?i)(?:^|/)[^/]*requirements[^/]*\.txt$")
# The launcher and its version, as a command or as an argv list's two strings, over a line break too.
_LAUNCHER = re.compile(r"(?<![\w.-])py(?:\.exe)?[\\\"'`\s,]*-(?:V:)?(\d+\.\d+)")
# `python3.14`, `python@3.14` of Homebrew, `python:3.14` of an image and winget's `Python.Python.3.14`.
_INTERPRETER = re.compile(r"(?<![\w-])(?:python[@:-]?|Python\.Python\.)(\d+\.\d+)")
_KEY = re.compile(r"^[ \t]*(?:- )?[\"']?python-version(?P<file>-file)?[\"']?:(?P<value>[^\n]*)$", re.MULTILINE)
_SETUP = re.compile(r"^(?P<indent> *)(?P<dash>- )?uses: *[\"']?actions/setup-python@", re.MULTILINE)
_PINNED = re.compile(r"^[A-Za-z0-9][\w.-]*(?:\[[^\]]*\])? *==", re.MULTILINE)
_LOCKED_FOR = re.compile(r"^#.*\bPython (\d+\.\d+)", re.MULTILINE | re.IGNORECASE)


class GateError(Exception):
    """The gate could not judge: no version to hold the files to, or no files."""


class Place(NamedTuple):
    """One place a version is named; `version` is `None` where it names none this gate can read."""

    path: str
    line: int
    version: str | None
    says: str


def expected(root: Path, file: str = VERSION_FILE) -> str:
    try:
        text = (root / file).read_text(encoding="utf-8")
    except OSError as error:
        raise GateError(f"{file} was not read: {error}") from error
    if not re.fullmatch(r"\d+\.\d+\r?\n?", text):
        raise GateError(f"{file} must hold one version, as 3.14, and nothing else")
    return text.strip()


def before(root: Path) -> str | None:
    """The version being left, or `None` where no move is under way."""
    return expected(root, BEFORE_FILE) if (root / BEFORE_FILE).exists() else None


def files(root: Path) -> list[str]:
    """Every file git tracks or would add, so a new one is judged before its first commit."""
    done = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        check=False)
    if done.returncode:
        raise GateError(f"git listed no files: {done.stderr.decode(errors='replace').strip()}")
    return sorted(set(done.stdout.decode("utf-8", "surrogateescape").split("\0")) - {""})


def _line(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def _workflow(path: str, text: str) -> list[Place]:
    places = []
    for found in _KEY.finditer(text):
        value = re.sub(r"(?:^|\s)#.*$", "", found["value"]).strip()
        line, says = _line(text, found.start()), found[0].strip()
        if found["file"]:
            if value.strip("\"'") != VERSION_FILE:
                places.append(Place(path, line, None, says))
            continue
        for item in value.removeprefix("[").removesuffix("]").split(","):
            version = re.fullmatch(r"(\d+\.\d+)(?:\.\d+)?", item.strip().strip("\"'"))
            places.append(Place(path, line, version[1] if version else None, says))
    lines = text.split("\n")
    for found in _SETUP.finditer(text):
        at = _line(text, found.start()) - 1
        # The column of the step's keys: its lines are those indented as far, its first the one with the dash.
        column = len(found["indent"]) + len(found["dash"] or "")
        first = at
        while first and not lines[first].startswith(" " * (column - 2) + "- "):
            first -= 1
        last = at + 1
        while last < len(lines) and (not lines[last].strip() or lines[last].startswith(" " * column)):
            last += 1
        if not _KEY.search("\n".join(lines[first:last])):
            places.append(Place(path, at + 1, None, "setup-python with no python-version on a line of its own"))
    return places


def places(root: Path, skip: Collection[str] = ()) -> list[Place]:
    """Every place a version is named in the files judged, `skip` naming files to leave out."""
    found = []
    for path in files(root):
        if path in skip or HISTORY.search(path) or SUITE.search(path):
            continue
        file = root / path
        # A tracked file the tree has deleted, a submodule and a link hold nothing of their own to read.
        if file.is_symlink() or not file.is_file():
            continue
        data = file.read_bytes()
        if b"\0" in data:
            continue
        text = data.decode("utf-8", "replace").replace("\r\n", "\n")
        for pattern in (_LAUNCHER, _INTERPRETER):
            found += [Place(path, _line(text, m.start()), m[1], " ".join(m[0].split())) for m in pattern.finditer(text)]
        if WORKFLOW.search(path):
            found += _workflow(path, text)
        if "--hash=" in text and path.endswith(".txt") or REQUIREMENTS.search(path) and _PINNED.search(text):
            locked = _LOCKED_FOR.search(text)
            found.append(Place(
                path,
                _line(text, locked.start()) if locked else 1,
                locked[1] if locked else None,
                locked[0] if locked else "a pinned set with no `# ... Python <version>` line"))
    return found


def audit(root: Path, version: str, old: str | None = None) -> tuple[list[str], int]:
    """What is refused, a line each, and how many places name `old`, which is passed.

    A scan that saw no version anywhere is refused too: it looked at nothing."""
    seen = places(root)
    if not seen:
        raise GateError("no file names a Python version, so nothing was judged")
    wrong = [at for at in seen if at.version != version]
    lines = [f"{at.path}:{at.line}: {at.says!a} " + (f"names {at.version}" if at.version else "names no version to read")
            + f", not {version}" for at in sorted(wrong, key=lambda at: at[:2]) if old is None or at.version != old]
    return lines, len(wrong) - len(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--strict", action="store_true", help=f"refuse the version {BEFORE_FILE} names too")
    args = parser.parse_args(argv)
    root = args.repo
    try:
        version = expected(root)
        old = None if args.strict else before(root)
        lines, left = audit(root, version, old)
    except GateError as error:
        print(f"python-version-gate: {error}", file=sys.stderr)
        return 1
    for line in lines:
        print(ascii(line)[1:-1] if not line.isascii() else line)
    if lines:
        print(f"python-version-gate: {len(lines)} refused; {VERSION_FILE} names {version}", file=sys.stderr)
        return 1
    print(f"python-version-gate: every file names {version}"
          + (f", but for {left} places still on {old}, which --strict lists" if left else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
