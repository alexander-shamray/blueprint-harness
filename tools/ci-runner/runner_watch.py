"""Files an issue here while a private target's jobs queue for a self-hosted runner that takes none: `runner_watch.py`.

It runs on GitHub's own runner (`.github/workflows/runner-watch.yml`), since a job on the runner's label queues behind
the outage it would report. The log and the issue are public, so each target is named by its place in the list alone.
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harness_sync import private  # noqa: E402

LABEL = "ci-runner"
# An idle runner takes a job within seconds, so an hour queued with none running is an outage and no backlog.
QUEUED_LIMIT = 3600
# A runner between two jobs of a backlog runs none for a moment, so a second look has to agree.
CONFIRM = 60
TRIES = 3
# A run made up to this many days before an issue may be rerun after it, and this many pages of those are read.
RERUN_DAYS = 7
PAGES = 10
AUTHOR = "app/github-actions"
SIGNED = "by the runner-watch workflow, not by hand or by a sweep."


class Failed(Exception):
    """A call that did not succeed. The message never quotes gh, whose errors spell the repository."""


def run_gh(args: list[str], token: str, text: str | None = None) -> str:
    done = subprocess.run(["gh", *args], input=text, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "GH_TOKEN": token}, check=False)
    if done.returncode != 0:
        raise Failed(f"gh {args[0]} exited {done.returncode}")
    return done.stdout


def title(number: int) -> str:
    return f"No runner is taking the jobs of {private.label(number)}"


def seconds(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


class Target:
    """One private target's jobs that ask for the runner."""

    def __init__(self, repo: str, token: str, gh, sleep) -> None:
        self._repo, self._token, self._gh, self._sleep = repo, token, gh, sleep

    def _get(self, path: str) -> dict:
        for attempt in range(1, TRIES + 1):
            try:
                return json.loads(self._gh(["api", f"repos/{self._repo}/actions/{path}"], self._token))
            except Failed:
                if attempt == TRIES:
                    raise
                self._sleep(attempt * 10)
        raise AssertionError("unreachable")

    def _runs(self, query: str) -> list[dict]:
        return self._get(f"runs?{query}&per_page=100")["workflow_runs"]

    def _jobs(self, runs: set[int]):
        for run in sorted(runs):
            yield from (job for job in self._get(f"runs/{run}/jobs?per_page=100")["jobs"] if LABEL in job["labels"])

    def waiting(self, now: float) -> dict[int, float]:
        """The jobs queued past the limit, each with its seconds in the queue; none while the runner runs a job."""
        jobs = list(self._jobs({run["id"] for state in ("queued", "in_progress")
                                for run in self._runs(f"status={state}")}))
        if any(job["status"] == "in_progress" for job in jobs):
            return {}
        waits = {job["id"]: now - seconds(job["created_at"]) for job in jobs if job["status"] == "queued"}
        return {job: wait for job, wait in waits.items() if wait >= QUEUED_LIMIT}

    def took_one_since(self, moment: float) -> bool:
        """Whether the runner began a job after `moment`: a job no runner took has a start as well, but no step."""
        runs = {run["id"] for run in self._runs("status=in_progress")}
        since = datetime.fromtimestamp(moment, timezone.utc).date() - timedelta(days=RERUN_DAYS)
        for page in range(1, PAGES + 1):
            listed = self._runs(f"created=%3E%3D{since}&page={page}")
            runs |= {run["id"] for run in listed if seconds(run["updated_at"]) > moment}
            if len(listed) < 100:
                break
        return any(job["steps"] and seconds(job["started_at"]) > moment for job in self._jobs(runs))


def open_issues(gh, token: str) -> dict[str, tuple[int, float]]:
    """Each open issue this workflow filed, by title. Anyone can file here, so another author's silences nothing."""
    listed = json.loads(gh(["issue", "list", "--state", "open", "--label", "bug", "--limit", "1000",
                            "--json", "number,title,author,createdAt"], token))
    if len(listed) >= 1000:
        raise Failed("the issue list reached its limit and may be cut")
    return {issue["title"]: (issue["number"], seconds(issue["createdAt"])) for issue in listed
            if issue["author"]["login"] == AUTHOR}


def body(number: int, waits: dict[int, float], run_url: str) -> str:
    hours, minutes = divmod(int(max(waits.values())) // 60, 60)
    name = private.label(number)
    return f"""{len(waits)} job(s) of {name} have queued for its self-hosted runner for up to {hours} h {minutes} min, \
and it is running none, so it is offline: {run_url}

Its CI judges nothing until the runner is back. GitHub cancels each job after 24 hours in the queue, and a run of \
`main` cancelled so may be filed there as a red `main`, with no commit to revert.

## Severity

medium

Only the owner can answer this: start the machine and Docker, read `ci-runner.py status` and, where the runner is not \
online, run `on`, or run `off` to move the jobs to GitHub's runners (tools/ci-runner/README.md, *Turning it on and \
off*). {name.capitalize()} is entry {number} of the owner's list. Then rerun what was cancelled.

The workflow closes this issue once the runner has taken a job.

Filed {SIGNED}
"""


def watch(target: Target, number: int, issue: tuple[int, float] | None, gh, token: str, run_url: str, sleep,
          clock) -> str:
    waits = target.waiting(clock())
    if waits:
        sleep(CONFIRM)
        waits = {job: wait for job, wait in target.waiting(clock()).items() if job in waits}
    if waits:
        if issue:
            return f"still taking no job, as #{issue[0]} says"
        gh(["issue", "create", "--title", title(number), "--label", "bug", "--label", "code", "--label", "medium",
            "--label", "agent-skip", "--body-file", "-"], token, body(number, waits, run_url))
        return "taking no job: filed"
    if issue and target.took_one_since(issue[1]):
        gh(["issue", "close", str(issue[0]), "--comment", f"The runner has taken a job since: {run_url}\n\nClosed "
            f"{SIGNED}"], token)
        return f"taking jobs again: closed #{issue[0]}"
    return "no job has waited past the limit" + (f"; #{issue[0]} stays open until one is taken" if issue else "")


def main(environ=os.environ, gh=run_gh, sleep=time.sleep, clock=lambda: datetime.now(timezone.utc).timestamp()) -> int:
    reader, writer = environ.get("TARGETS_TOKEN", ""), environ["GH_TOKEN"]
    if not reader:
        print("::notice::HARNESS_SYNC_TOKEN is not set, so no runner is watched")
        return 0
    try:
        found = private.targets(environ=environ)
        print(private.mask_commands(found))
        issues = open_issues(gh, writer)
    except (private.PrivateError, Failed) as error:
        print(f"::error::{error}")
        return 1
    failed = False
    for number, entry in enumerate(found, start=1):
        if not entry.runner:
            continue
        try:
            said = watch(Target(entry.repo, reader, gh, sleep), number, issues.get(title(number)), gh, writer,
                         environ["RUN_URL"], sleep, clock)
            print(f"{private.label(number)}: {said}")
        except Failed as error:
            print(f"::error::{private.label(number)}: {error}, so its runner was not judged")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
