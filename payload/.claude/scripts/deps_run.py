"""The night that lands Dependabot's pull requests: sort each one, act on it through a fixed helper, report.

A script and not a session, since every step is a table lookup on GitHub's state (docs/commands/deps.md, *A script,
not a session*). The sorting half reads nothing and writes nothing; the helpers under `Tools` are the only route to
GitHub.
"""

import re

# The read helpers print a check as one of eleven words: these ten and `pending`.
GREEN_STATES = {"success", "skipped", "neutral"}
FAILED_STATES = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale", "error"}

ACTIONS = {"green": "merge", "red-first": "rerun", "red": "repair", "pending": "wait"}
PREFIX = re.compile(r"^\w+(?:\([^)]*\))?!?:\s*")
DIRECTORY = re.compile(r"\s+in\s+/\S*")


def failed_checks(pr: dict) -> list[str]:
    """The names of a pull request's failed checks, once each."""
    return sorted({check["name"] for check in pr["checks"] if check["state"] in FAILED_STATES})


def classify_pr(pr: dict, main_checks: dict[str, str], rerun_heads: set[str], asked_heads: set[str],
                main_red: bool) -> str:
    """One row of pr-dependabot-list.sh as `green`, `pending`, `stale`, `red-first`, `red-main`, `red` or `blocked`.

    A fork's row is the caller's to set aside before this. A failed check is read first: a rebase of a red head
    gives a new head and new runs, so nothing is learnt by asking for one before the rerun.
    """
    failed = failed_checks(pr)
    if failed:
        if pr["headRefOid"] not in rerun_heads:
            return "red-first"
        if main_red or all(main_checks.get(name) in FAILED_STATES for name in failed):
            return "red-main"
        return "red"
    states = [check["state"] for check in pr["checks"]]
    # Anything but a settled word waits, `pending` and a word this table has never seen alike.
    if any(state not in GREEN_STATES for state in states):
        return "pending"
    mergeable, merge = pr["mergeable"], pr["mergeStateStatus"]
    if "UNKNOWN" in (mergeable, merge):
        return "pending"
    if merge in ("DIRTY", "BEHIND") or mergeable == "CONFLICTING":
        return "stale"
    if merge != "CLEAN":
        return "blocked"
    if not states:
        return "pending"
    # gh-pr-merge-dependabot.sh refuses a rollup in which nothing succeeded, so this must not call one green.
    return "green" if "success" in states else "blocked"


def action_for(state: str, pr: dict, asked_heads: set[str]) -> str:
    """What the night does about a state: `merge`, `rebase`, `rerun`, `repair`, `report` or `wait`."""
    if state == "stale":
        return "wait" if pr["headRefOid"] in asked_heads else "rebase"
    return ACTIONS.get(state, "report")


def cause_of(title: str) -> str:
    """A bump's dependency and versions, without its commit prefix and directory: what two pull requests share."""
    return " ".join(DIRECTORY.sub("", PREFIX.sub("", title.strip())).lower().split())
