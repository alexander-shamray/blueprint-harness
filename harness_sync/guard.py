"""What `main-red-guard.yml` runs at merge time: prints `legs=true|false` and `causes=<json>` for `$GITHUB_OUTPUT`.

A pull request's run skips the windows and macos legs `main`'s push runs where `legs.py` finds nothing it reaches; the
guard runs them on the merge ref, and each recurring cause's check in `causes.json` whose paths the pull request touches.
"""

import json
from pathlib import Path

from harness_sync.legs import _git, changed_paths, should_test

CAUSES = ".github/main-red-guard/causes.json"
RUNNERS = ("ubuntu-latest", "macos-latest", "windows-latest")
# What decides which legs a pull request's own run skipped, and which legs there are.
RULE = (".github/workflows/ci.yml", "harness_sync/legs.py")


class GuardError(Exception):
    pass


def load_causes(root: Path) -> list[dict]:
    """Each cause as the file writes it, refused whole on any entry the guard's matrix could not run."""
    try:
        data = json.loads((root / CAUSES).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GuardError(f"{CAUSES}: {exc}") from exc
    causes = data.get("causes") if isinstance(data, dict) else None
    if not isinstance(causes, list):
        raise GuardError(f"{CAUSES}: no `causes` list")
    for n, cause in enumerate(causes):
        where = f"{CAUSES}: cause {n}"
        if not isinstance(cause, dict) or set(cause) != {"issue", "paths", "os", "run"}:
            raise GuardError(f"{where} must hold exactly issue, paths, os and run")
        if type(cause["issue"]) is not int or cause["issue"] <= 0:
            raise GuardError(f"{where}: issue is not an issue number")
        paths = cause["paths"]
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p for p in paths):
            raise GuardError(f"{where}: paths is not a list of path prefixes")
        if cause["os"] not in RUNNERS:
            raise GuardError(f"{where}: os is not one of {', '.join(RUNNERS)}")
        if not isinstance(cause["run"], str) or not cause["run"].strip():
            raise GuardError(f"{where}: run is empty")
    return causes


def _since(root: Path, since: str) -> list[str] | None:
    """What the pull request's head changed after `since`, or None where `since` lacks a commit of the merge's base, so
    what its pass read of `main` is unknown, or where this clone lacks `since`, as after a rebase."""
    if _git(root, "merge-base", "--is-ancestor", "HEAD^1", since) is None:
        return None
    out = _git(root, "diff", "--name-only", "--no-renames", "-z", since, "HEAD^2")
    return None if out is None else [path for path in out.split("\0") if path]


def _moved(root: Path, commits: str, *paths: str) -> bool:
    """Whether the range changes one of `paths`, or cannot be read."""
    return _git(root, "diff", "--name-only", "--no-renames", commits, "--", *paths) != ""


def decide(root: Path, since: str = "", newest: str = "") -> dict:
    """The legs to run, and the causes, for the merge ref at `root`, refused where `main`, at `newest`, has since
    changed what judges it: GitHub does not rebuild a merge ref when `main` moves.

    `since` narrows the legs, and the causes where its `causes.json` is the merge ref's, to what changed after it, and
    only where it holds every commit of `main` the merge does."""
    paths = changed_paths(root)
    if paths is None:
        raise GuardError("HEAD is not a merge commit, so it is not a pull request's merge ref")
    # Three dots, so a merge built on a later `main` than `newest` is not stale.
    if newest and _moved(root, f"HEAD^1...{newest}", *RULE, CAUSES, "harness_sync/guard.py"):
        raise GuardError("main changed the skip rule, the causes or the guard after this merge was built: "
                         "rebase the branch onto main")
    # The pull request's own run decided its legs over the whole merge, so `since` narrows what is run, not whether
    # that run skipped them. It may have decided on an earlier merge, by the rule `main` has changed since the fork.
    skipped = not should_test("pull_request", root) or _moved(root, "HEAD^2...HEAD^1", *RULE)
    whole = paths
    if since:
        delta = _since(root, since)
        paths = paths if delta is None else delta
    # A cause the pull request added after the guard passed on `since` never ran on the commits before it, so the
    # causes are narrowed only where `since` held the merge ref's.
    same = not since or _git(root, "show", f"{since}:{CAUSES}") == _git(root, "show", f"HEAD:{CAUSES}")
    reach = paths if same else whole
    causes = [cause for cause in load_causes(root) if any(path.startswith(tuple(cause["paths"])) for path in reach)]
    return {"legs": bool(paths) and skipped, "causes": causes}


def outputs(decision: dict) -> str:
    return f"legs={str(decision['legs']).lower()}\ncauses={json.dumps(decision['causes'], separators=(',', ':'))}"
