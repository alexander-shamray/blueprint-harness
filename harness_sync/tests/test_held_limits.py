"""The payload under the limits its targets' own comment gates still hold.

CI in a target judges a sync by the gate of its base commit, so a limit the payload's gate loosens is no use to the
payload's own text until every target has taken that gate (docs/harness-local.md, *Ship checks*).
"""

import importlib.util
import re
import subprocess
import unittest
from pathlib import Path

from measure.lines import targets

ROOT = Path(__file__).resolve().parents[2]
GATE = ".github/comment-gate/comment_gate.py"

# The limits a target may still hold below the payload's gate, by the value it holds. CI has no checkout of another
# target to read, so an entry goes only once a run beside every target's fetched checkout passes without it.
OLDER: dict[str, int] = {}


def limits(source: str) -> dict[str, int]:
    """The gate's `*_LIMIT` constants; one may name another assigned above it."""
    found: dict[str, int] = {}
    for name, value in re.findall(r"^(\w+_LIMIT) = (\w+)", source, re.MULTILINE):
        found[name] = int(value) if value.isdigit() else found[value]
    return found


def readable() -> list[dict[str, int]]:
    """The limits of this repository's rendered gate, and of each target checked out beside it, at its `main`."""
    found = [limits((ROOT / GATE).read_text(encoding="utf-8"))]
    for _, checkout in targets(ROOT):
        if not (checkout / ".git").exists():
            continue
        shown = subprocess.run(
            ["git", "-C", str(checkout), "show", f"origin/main:{GATE}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=60)
        if shown.returncode == 0:
            found.append(limits(shown.stdout))
    return found


def lowest(own: dict[str, int], others: list[dict[str, int]]) -> dict[str, int]:
    """Each of the payload's limits at the least any of the others holds; one none of them has stays its own."""
    return {name: min([value, *(other[name] for other in others if name in other)]) for name, value in own.items()}


def unrecorded(own: dict[str, int], rendered: dict[str, int], older: dict[str, int]) -> list[str]:
    """The limits the payload's gate loosens past this repository's own copy with no older value recorded."""
    return [name for name, value in own.items()
            if name in rendered and value > rendered[name] and older.get(name, value) > rendered[name]]


def judge(text_of: dict[str, str], held: dict[str, int]) -> list[tuple[str, int, str]]:
    """What a gate at these limits finds on every line of the files, each named by its path in this repository."""
    spec = importlib.util.spec_from_file_location("held_comment_gate", ROOT / "payload" / GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    for name, value in held.items():
        setattr(gate, name, value)
    found = []
    for path, text in text_of.items():
        if gate.is_prose(path):
            found += gate.prose_width(path, text, set(range(1, text.count("\n") + 2)))
        elif gate.reader_for(path):
            lines = gate.scan(path, text)
            found += gate.findings(path, lines, {line.number for line in lines})
    return found


def payload_files(code: bool) -> dict[str, str]:
    """The payload's Markdown, and with `code` its other text, which takes the gate's readers a minute to scan."""
    found = {}
    for path in sorted((ROOT / "payload").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and (code or path.suffix == ".md"):
            try:
                found[path.relative_to(ROOT).as_posix()] = path.read_bytes().decode("utf-8-sig")
            except UnicodeDecodeError:
                continue
    return found


class HeldLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.own = limits((ROOT / "payload" / GATE).read_text(encoding="utf-8"))
        self.held = lowest(self.own, [OLDER, *readable()])

    def test_the_payload_passes_under_the_limits_the_targets_hold(self) -> None:
        # Only a comment or a line of code breaks the other limits, so with none of those held lower none is read.
        code = any(value < self.own[name] for name, value in self.held.items() if name != "PROSE_LIMIT")
        self.assertEqual(
            [],
            judge(payload_files(code), self.held),
            f"a target's own gate, at {self.held}, would refuse the sync that delivers these lines")

    def test_what_is_judged_is_what_a_sync_delivers(self) -> None:
        prose, every = payload_files(code=False), payload_files(code=True)
        for path in (
            "payload/docs/commands/ship.md",
            "payload/docs/harness/working-rules.md",
            "payload/.claude/commands/ship.md"
        ):
            self.assertIn(path, prose)
        self.assertIn("payload/.claude/scripts/dispatch_board.py", every)
        self.assertEqual({"BLOCK_LIMIT", "WIDTH_LIMIT", "PROSE_LIMIT"}, set(self.own))
        self.assertLessEqual(self.held["PROSE_LIMIT"], OLDER.get("PROSE_LIMIT", self.own["PROSE_LIMIT"]))

    def test_each_limit_is_what_refuses(self) -> None:
        wide = {"payload/docs/a.md": "x " * 40 + "x\n"}
        block = {"payload/a.py": "# a\n" * 5}
        self.assertEqual(
            [("payload/docs/a.md", 1, "a prose line runs 81 columns, over 80")],
            judge(wide, {"PROSE_LIMIT": 80}))
        self.assertEqual([], judge(wide, {"PROSE_LIMIT": 81}))
        self.assertTrue(judge(block, {"BLOCK_LIMIT": 4}))
        self.assertEqual([], judge(block, {"BLOCK_LIMIT": 5}))

    def test_a_loosened_limit_is_recorded_before_it_is_used(self) -> None:
        rendered = limits((ROOT / GATE).read_text(encoding="utf-8"))
        self.assertEqual(
            [],
            unrecorded(self.own, rendered, OLDER),
            "the payload's gate loosens this limit: put the value the targets hold in OLDER")

    def test_the_lowest_and_the_unrecorded(self) -> None:
        source = "WIDTH_LIMIT = 120\nPROSE_LIMIT = WIDTH_LIMIT\nOTHER = 3\n"
        self.assertEqual({"WIDTH_LIMIT": 120, "PROSE_LIMIT": 120}, limits(source))
        self.assertEqual({"A": 80, "B": 5}, lowest({"A": 120, "B": 5}, [{"A": 120}, {"A": 80}, {"B": 9}]))
        self.assertEqual(["A"], unrecorded({"A": 120, "B": 5}, {"A": 80, "B": 5}, {}))
        self.assertEqual(["A"], unrecorded({"A": 120}, {"A": 80}, {"A": 100}))
        self.assertEqual([], unrecorded({"A": 120, "B": 4, "C": 1}, {"A": 80, "B": 5}, {"A": 80}))


if __name__ == "__main__":
    unittest.main()
