"""Whether a run of `payload-suites` tests on its windows and macos legs: prints `test=true` or `test=false`.

They run the whole `.claude/scripts` suite, so the payload, `.gitignore`, `docs/harness-local.md`, this root's config
and its own scripts reach them. Only a pull request whose merge commit reads cleanly and reaches none of that skips; a
wrong skip loses a run.
"""

import subprocess
from collections.abc import Iterable
from pathlib import Path

REACH = (
    ".claude/scripts/conduct-watch-install.ps1",
    ".claude/scripts/conduct_watch.py",
    ".claude/scripts/test_conduct_watch.py",
    ".gitattributes",
    ".github/workflows/ci.yml",
    ".gitignore",
    ".harness/config.json",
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


def should_test(event: str, root: Path) -> bool:
    if event != "pull_request":
        return True
    paths = changed_paths(root)
    return not paths or reaches(paths)
