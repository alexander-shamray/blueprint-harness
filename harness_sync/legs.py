"""Whether a run of `payload-suites` tests on its windows and macos legs: prints `test=true` or `test=false`.

They run the whole `.claude/scripts` suite, so what it reads reaches them. Only a pull request whose merge commit reads
cleanly and reaches none of that skips, and a leg `main` has passed over the same bytes, by `harness-legs.py`'s key.
"""

import importlib.util
import os
import subprocess
from collections.abc import Iterable
from pathlib import Path

REACH = (
    ".claude/commands/conduct.md",
    ".claude/scripts/conduct-watch-install.ps1",
    ".claude/scripts/conduct_board.py",
    ".claude/scripts/conduct_checks.py",
    ".claude/scripts/conduct_run.py",
    ".claude/scripts/conduct_watch.py",
    ".claude/scripts/copies_land.py",
    ".claude/scripts/local_commands.py",
    ".claude/scripts/test_conduct_approvals.py",
    ".claude/scripts/test_conduct_board.py",
    ".claude/scripts/test_conduct_checks.py",
    ".claude/scripts/test_conduct_range.py",
    ".claude/scripts/test_conduct_run.py",
    ".claude/scripts/test_conduct_watch.py",
    ".claude/scripts/test_copies_land.py",
    ".gitattributes",
    ".github/workflows/ci.yml",
    ".gitignore",
    ".harness/conduct.json",
    ".harness/config.json",
    "docs/commands/conduct.md",
    "docs/harness-local.md",
    "harness_sync/",
    "payload/",
    "targets/",
)


def _git(root: Path, *args: str) -> str | None:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=False)
    return done.stdout if done.returncode == 0 else None


def changed_paths(root: Path) -> list[str] | None:
    """What HEAD changes against its first parent, both sides of a move, or None unless HEAD is a merge."""
    if _git(root, "rev-parse", "--verify", "--quiet", "HEAD^2") is None:
        return None
    out = _git(root, "diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD")
    return None if out is None else [path for path in out.split("\0") if path]


def reaches(paths: Iterable[str]) -> bool:
    return any(path.startswith(REACH) for path in paths)


def _payload_legs():
    path = Path(__file__).resolve().parent.parent / "payload/.claude/scripts/harness-legs.py"
    spec = importlib.util.spec_from_file_location("payload_harness_legs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def proof_key(leg: str, root: Path) -> str | None:
    """The key of what `leg` reads, by `REACH`, or None where it is not all known."""
    return _payload_legs().proof_key(leg, root, lambda path: reaches([path]), os.environ)


def should_test(event: str, root: Path) -> bool:
    if event != "pull_request":
        return True
    paths = changed_paths(root)
    return not paths or reaches(paths)
