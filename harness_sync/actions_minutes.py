"""What is left of the account's included GitHub Actions minutes, and where a private target's checks are to run.

`/conduct` and the runner's switch both judge by it (tools/ci-runner/README.md, *The included minutes*). It calls no
GitHub itself: each caller hands it a `get`, which takes a REST path and returns the JSON or raises `Unread`.
"""

import json
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

KEYS = {"included_minutes", "reserve_minutes", "overflow_wait_minutes"}
RESERVE, WAIT = 200, 10
# GitHub gives the included amount in dollars and guides by this price of a minute on its standard Linux runner, so a
# minute on a dearer runner takes more than one of them.
LINUX_MINUTE = 0.006
LABEL = "ci-runner"
WINDOW = timedelta(hours=1)
PAGE, PAGES = 100, 10
# How far back a run may be created and still have run a job in the window: GitHub drops a job queued for longer.
BACK = timedelta(days=1)
ADVICE = ("local", "overflow", "stop")

Get = Callable[[str], object]


class Unread(Exception):
    """What was asked for is not known, and why: never none left, and never plenty."""


@dataclass(frozen=True)
class Limits:
    included: int | None = None
    reserve: int = RESERVE
    wait: int = WAIT


def limits(path: Path) -> Limits:
    """The `actions` of `.harness/conduct.json`. No key lets a paid minute be used: a reserve of none is refused too."""
    try:
        said = json.loads(path.read_text(encoding="utf-8")).get("actions", {})
    except (OSError, ValueError, AttributeError) as error:
        raise Unread(f"{path.name} does not read: {type(error).__name__}") from None
    if not isinstance(said, dict) or not set(said) <= KEYS:
        raise Unread(f"{path.name}: actions may hold {', '.join(sorted(KEYS))} alone")
    if not all(type(value) is int and value > 0 for value in said.values()):
        raise Unread(f"{path.name}: each value under actions must be a whole number above zero")
    return Limits(
        said.get("included_minutes"),
        said.get("reserve_minutes", RESERVE),
        said.get("overflow_wait_minutes", WAIT))


def refused(status: int, path: str, text: str = "") -> Unread:
    """The answer to a read GitHub turned down with this status."""
    if status in (403, 429) and "rate limit" in text.lower():
        return Unread(f"GitHub answered {status}: its rate limit is used up")
    if status == 403:
        lacks = ("the account permission Plan, read-only" if "/settings/billing/" in path
                 else "the repository permission Actions, read-only")
        return Unread(f"GitHub answered 403: the token lacks {lacks}")
    return Unread(f"GitHub answered {status}")


def _amount(item: dict, key: str) -> float:
    value = item[key]
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(key)
    return value


def _summary(get: Get, repo: str, year: int, month: int, day: int | None = None) -> dict:
    """What the repository's Actions minutes came to over a month, or a day of it."""
    path = (f"users/{repo.split('/')[0]}/settings/billing/usage/summary?year={year}&month={month}"
            + (f"&day={day}" if day else "") + f"&product=Actions&repository={quote(repo, safe='')}")
    answer = get(path)
    total = {"minutes": 0, "gross": 0, "net": 0}
    try:
        period = answer["timePeriod"]
        if (period["year"], period["month"], period.get("day")) != (year, month, day):
            raise ValueError("timePeriod")
        for item in answer["usageItems"]:
            unit = item["unitType"].casefold()
            if item["product"].casefold() != "actions" or unit.startswith(("gigabyte", "gb")):
                continue
            # A unit nobody knows may be the minutes under a new name, and passing over it would read as none used.
            if not unit.startswith("minute"):
                raise ValueError("unitType")
            for key, field in (("minutes", "grossQuantity"), ("gross", "grossAmount"), ("net", "netAmount")):
                total[key] += _amount(item, field)
    except (LookupError, TypeError, ValueError, AttributeError) as error:
        raise Unread(f"GitHub's usage summary is out of shape ({type(error).__name__}: {error})") from None
    return total


def usage(get: Get, repos: Iterable[str], bounds: Limits, now: datetime) -> dict:
    """This month's minutes and cost of each repository; `left` of the included amount, None where that is not set;
    `pace`, the last whole day's; and `ends`, the day it runs out at that pace, None where the month ends first."""
    today = now.astimezone(timezone.utc).date()
    before = today - timedelta(days=1)
    spent, pace = {}, 0
    for repo in repos:
        spent[repo] = _summary(get, repo, today.year, today.month)
        pace += _summary(get, repo, before.year, before.month, before.day)["gross"] / LINUX_MINUTE
    left = ends = None
    if bounds.included is not None:
        # Rounded first: a sum of prices is a hair off, and would lose or give a minute at a bound.
        left = max(0, math.floor(round(bounds.included - sum(s["gross"] for s in spent.values()) / LINUX_MINUTE, 6)))
        # A minute that cost money was a paid one, so none is left whatever the sum says.
        if any(s["net"] > 0 for s in spent.values()):
            left = 0
        if pace and left / pace < 31:
            last = today + timedelta(days=math.floor(left / pace))
            ends = last.isoformat() if last.month == today.month else None
    return {"repos": spent, "left": left, "pace": round(pace), "ends": ends}


def barred(left: int | None, bounds: Limits) -> str | None:
    """Why no check may overflow onto the included minutes, or None. `left` is what `usage` read."""
    if left is None:
        return "included_minutes is not set, so what is left is not known"
    if left < bounds.reserve:
        return f"{left} included minutes are left, under the reserve of {bounds.reserve}"
    return None


def advice(left: int | None, bounds: Limits, waits: Iterable[float | None]) -> str:
    """One of ADVICE, by what is left and how many minutes the longest queued job of each runner has waited; None for
    either is one that was not read, which moves nothing."""
    if left is not None and left < bounds.reserve:
        return "stop"
    return "overflow" if left is not None and any(w is not None and w > bounds.wait for w in waits) else "local"


def _runs(get: Get, repo: str, query: str) -> list[dict]:
    """Every workflow run the query lists; a list too long to read whole is unread."""
    found = []
    for page in range(1, PAGES + 1):
        answer = get(f"repos/{repo}/actions/runs?{query}&per_page={PAGE}&page={page}")
        found += answer["workflow_runs"]
        if len(answer["workflow_runs"]) < PAGE:
            if answer["total_count"] > len(found):
                break
            return found
    raise Unread(f"its workflow runs did not arrive whole, {len(found)} read")


def runner(get: Get, repo: str, now: datetime) -> dict:
    """The jobs that ask for the repository's own runner: how many are queued and running, the part of the last hour the
    runner was busy, and in minutes the longest wait of a queued one and the mean wait of those begun in that hour. A
    finished rerun of a run made over a day ago is not in the last two."""
    since = now - WINDOW
    try:
        runs = {run["id"] for state in ("queued", "in_progress") for run in _runs(get, repo, f"status={state}")}
        made = f"created=%3E%3D{(now - BACK).astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
        runs |= {run["id"] for run in _runs(get, repo, made) if datetime.fromisoformat(run["updated_at"]) >= since}
        jobs = []
        for run in sorted(runs):
            answer = get(f"repos/{repo}/actions/runs/{run}/jobs?per_page={PAGE}")
            if answer["total_count"] > len(answer["jobs"]):
                raise Unread(f"over {PAGE} jobs in one run, more than one page holds")
            jobs += [job for job in answer["jobs"] if LABEL in job["labels"]]
        queued = [job for job in jobs if job["status"] == "queued"]
        # A job no runner took has a start as well, but no step.
        begun = [job for job in jobs if job["status"] == "in_progress" or job["status"] == "completed" and job["steps"]]
        busy, waited = timedelta(), []
        for job in begun:
            start = datetime.fromisoformat(job["started_at"])
            end = now if job["status"] == "in_progress" else datetime.fromisoformat(job["completed_at"])
            busy += max(timedelta(), min(end, now) - max(start, since))
            if start >= since:
                waited.append((start - datetime.fromisoformat(job["created_at"])).total_seconds() / 60)
        longest = max(
            ((now - datetime.fromisoformat(job["created_at"])).total_seconds() / 60 for job in queued),
            default=0)
    except (LookupError, TypeError, ValueError, AttributeError) as error:
        raise Unread(f"GitHub's jobs are out of shape ({type(error).__name__})") from None
    return {
        "queued": len(queued),
        "running": sum(job["status"] == "in_progress" for job in jobs),
        "busy": min(100, round(100 * busy / WINDOW)),
        "wait": round(max(0, longest), 1),
        "waited": round(max(0, sum(waited) / len(waited)), 1) if waited else None}
