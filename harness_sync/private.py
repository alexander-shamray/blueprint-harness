"""The private targets, which no tracked file names: this repository is public (README.md, *The private targets*).

They are one JSON list, `[{"repo": "owner/name", "checks": [...], "config": {...}, "runner": true}]`: in Actions the
repository secret `PRIVATE_TARGETS`, elsewhere the file `.private/harness-targets.json` beside the main checkout.
"""

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = "PRIVATE_TARGETS"
FILE = Path(".private") / "harness-targets.json"
# `sync.yml` holds each entry to the same shape before it names one.
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
KEYS = {"repo", "checks", "config", "runner"}


class PrivateError(Exception):
    """The list is missing or out of shape. The message never quotes it: a run's log here is public."""


@dataclass(frozen=True)
class Target:
    repo: str
    checks: tuple[str, ...]
    config: dict
    runner: bool = False

    @property
    def name(self) -> str:
        return self.repo.split("/")[1]


def in_actions(environ=os.environ) -> bool:
    return environ.get("GITHUB_ACTIONS") == "true"


def parse(text: str, source: str) -> list[Target]:
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise PrivateError(f"{source} is not JSON ({type(exc).__name__})") from None
    if not isinstance(raw, list):
        raise PrivateError(f"{source} is not a list")
    found = []
    for number, entry in enumerate(raw, start=1):
        where = f"{source}: private target {number}"
        if not isinstance(entry, dict) or not {"repo", "checks", "config"} <= set(entry) <= KEYS:
            raise PrivateError(f"{where} must hold repo, checks and config, and may hold runner")
        repo, checks, config = entry["repo"], entry["checks"], entry["config"]
        if not isinstance(repo, str) or not REPO.fullmatch(repo):
            raise PrivateError(f"{where}: repo is not owner/name")
        if not isinstance(checks, list) or not checks or not all(isinstance(c, str) and c for c in checks):
            raise PrivateError(f"{where}: checks is not a non-empty list of strings")
        if not isinstance(config, dict) or config.get("repo") != repo:
            raise PrivateError(f"{where}: config is not the config of its repo")
        if not isinstance(entry.get("runner", False), bool):
            raise PrivateError(f"{where}: runner is not true or false")
        found.append(Target(repo, tuple(checks), config, entry.get("runner", False)))
    if len({target.repo.casefold() for target in found}) != len(found):
        raise PrivateError(f"{source} lists one repository twice")
    return found


def location(root: Path = ROOT) -> Path:
    """The file beside the main checkout, from a linked worktree too."""
    done = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False)
    main = Path(done.stdout.strip()).parent if done.returncode == 0 else Path(root).resolve()
    return main.parent / FILE


def read(path: Path) -> list[Target]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PrivateError(f"cannot read the private targets from {path}: {exc.strerror}") from None
    return parse(text, str(path))


def targets(root: Path = ROOT, environ=os.environ) -> list[Target]:
    """Every private target. An unset secret raises in Actions, so no run there passes over them unread."""
    text = environ.get(ENV, "").strip()
    if not text:
        if in_actions(environ):
            raise PrivateError(f"{ENV} is not set: README.md, *The private targets*, says how the owner stores it")
        return read(location(root))
    if "\n" in text:
        # GitHub masks each line of a secret, so a brace on a line of its own is struck out of every log and empties
        # every job output that holds one.
        raise PrivateError(f"{ENV} is more than one line; store it as `jq -c` writes it")
    return parse(text, ENV)


def mask_commands(found: list[Target]) -> str:
    """The workflow commands that strike each name out of the job's log from then on."""
    return "\n".join(f"::add-mask::{name}" for target in found for name in (target.repo, target.name))


def label(number: int) -> str:
    """How a public run names the private target at this place in the list, counted from 1."""
    return f"private target {number}"
