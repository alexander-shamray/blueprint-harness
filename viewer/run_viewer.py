"""A local page that follows /conduct and /dispatch runs by their logs.

Usage: py -3.12 viewer/run_viewer.py [--port 5310] [--root <main checkout>] [--link], then open the link it prints.
It reads runs, task lists, transcripts and GitHub, and writes artifacts/viewer/ and the owner's answers, to a run's inbox.
"""

import argparse
import contextlib
import functools
import hmac
import json
import os
import re
import secrets
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / ".claude" / "scripts"), str(HERE.parent)]

import conduct_board  # noqa: E402
import gh_limit  # noqa: E402
import sync_pr  # noqa: E402
from conduct_board import MERGE_OK, RERUNS, TRIES, later as launched_after  # noqa: E402
from dispatch_board import DEPENDS, Group, OpenIssues, Refusal, _blocker, _rows, group_claim, parse_tasks  # noqa: E402
from dispatch_run import (  # noqa: E402
    ACTIVE,
    HANDBACKS,
    HANDED,
    MERGED_FROM,
    NIGHT_RESULT,
    PRE_LAUNCH,
    PROJECTS,
    RUN_NAME,
    TOKEN_KEYS,
    HANDOFF_SCRIPT,
    _created,
    _held_why,
    _parse_stamp,
    _parts,
    _sha256,
    _superseded,
    alive,
    project_slug)
from harness_sync import private, weekly_limit  # noqa: E402
from heavy_work import machine, overload  # noqa: E402
from viewer import search_index, task_graph, temperatures  # noqa: E402

PORT = 5310
# The key every request shows, as `key_of` makes it, and for how many seconds a browser keeps it: the longest it may.
KEY = re.compile(r"[\w-]{43}", re.ASCII)
# One exact name with its port, as a browser sends it in `Host`; its last part begins with a letter, so it is no address.
PHONE = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z](?:[a-z0-9-]*[a-z0-9])?(?::(?!443$)[1-9][0-9]{0,4})?",
    re.ASCII)
# What the page is installed as an app by, each file at its own address and none beside them.
APP = {f"/{name}": (HERE / "app" / name, kind) for name, kind in (
    ("manifest.webmanifest", "application/manifest+json"),
    ("icon-192.png", "image/png"),
    ("icon-512.png", "image/png"),
    ("icon-maskable-512.png", "image/png"),
    ("apple-touch-icon.png", "image/png"))}
# The parts of the page by what they show, each at its own address and none beside them, in the order the page names them.
PARTS = {f"/page/{name}{suffix}": (HERE / "page" / f"{name}{suffix}", kind) for suffix, kind, names in (
    (".css", "text/css", (
        "look", "resources", "frame", "lists", "owner", "tasks", "journal", "lookup", "graph", "screens")),
    (".js", "text/javascript", (
        "words", "record", "search", "tasks", "lists", "owner", "resources", "journal", "graph", "lookup", "frame",
        "start"))) for name in names}
KEY_KEPT = 400 * 24 * 60 * 60
SESSION = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
AGENT = re.compile(r"agent-[A-Za-z0-9_-]+")
# An issue as a hand-back names it, with its repository or without, and the word that makes it a pull request's number.
NAMED = re.compile(r"(\b(?:PR|pull request|sync) )?(?:[\w.-]+/)?([\w.-]*#\d+)\b", re.IGNORECASE)
SLUG = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)
# One answer reads this much of a transcript at most, and the page asks again from where it stopped.
CHUNK = 4 * 1024 * 1024
# Characters of one entry the page is given: a test run's output can be megabytes.
CUT = 20_000
# An executor's pid file is written as it starts, its transcript a moment later, by clocks that may round apart.
START_SLACK = 5
# Seconds between two readings of a repository's pull requests, and how many are read at once: the limit on GitHub's
# side is one for the page and for every executor.
PULLS_EVERY, PULLS_AT_ONCE = 120, 3
# How many times as long once most of that limit is used; past `gh_limit.HELD` percent the page asks nothing.
PULLS_SLOWER = 4
# For how many seconds the end of one rerun workflow run is waited on.
RERUN_TIMEOUT = 20
# The most open issues of one repository a reading takes, a hundred to a request.
ISSUES_LIMIT = "1000"
# For how many seconds one answer about the executors is used again: it reads every task list of the run, in about half a
# second, and the page asks every five.
POOL_KEPT = 15
# conduct_board.py and dispatch_board.py read their checkout off a module's ROOT, which the reading below changes for as
# long as it lasts, and the graph judges paths by it.
BOARD = threading.RLock()
# Seconds between two passes of the search's index over the journals, and between two readings of the machine while one has
# something to read.
INDEX_EVERY, CALM_EVERY = 30, 60
# The file `task_load.py` writes a running task's figures to beside its pid, and the seconds past which one is no longer
# of now: it writes every ten.
LOAD, LOAD_OLD = ".load.json", 60
# The statuses of a group whose work landed, which the page folds under the same name.
FINISHED = ("done", "verified")


# The most bytes of an answer's request, whose text is bounded in characters by what `question answer` takes, and the most
# of a longer one that is read off before it is refused, since a connection closed on unread bytes loses the refusal.
SENT_LIMIT, DRAINED = 8 * 1024, 1024 * 1024
ANSWER_LIMIT = conduct_board.issue_decisions.PART_LIMIT


class NotFound(Exception):
    """What was asked for is not there, in words for the page."""


class NotTaken(Exception):
    """An answer the page sent is not taken: the status of the reply, and why, in words for the page."""

    def __init__(self, status, why):
        super().__init__(why)
        self.status = status


READ = {}


def read_text(path):
    """A run's file, "" where it cannot be read. One that has not changed is not opened again: on Windows a reader
    holding a file refuses the dispatcher's removal of it, and each relaunch removes three."""
    try:
        stat = os.stat(path)
        version = (stat.st_mtime_ns, stat.st_size)
        if READ.get(str(path), (None,))[0] != version:
            READ[str(path)] = version, Path(path).read_text(encoding="utf-8")
        return READ[str(path)][1]
    except (OSError, ValueError):
        return ""


def read_json(path, kind=dict):
    """A run's file, empty where it is absent, half-written or out of shape: the next poll reads it again."""
    try:
        value = json.loads(read_text(path))
    except (ValueError, RecursionError):
        return kind()
    return value if isinstance(value, kind) else kind()


def count(value):
    """How many review rounds a result names: a list of them, or in older runs their number."""
    return len(value) if isinstance(value, list) else value if isinstance(value, int) else 0


def amounts(value, *names):
    """These numbers of a record, none of them negative, or None where one is missing."""
    found = [value.get(name) if isinstance(value, dict) else None for name in names]
    whole = all(type(each) in (int, float) and 0 <= each < 1e18 for each in found)
    return dict(zip(names, found)) if whole else None


def awaited(reason, repo, pr):
    """The issue a sync's hand-back waits for: the first its reason names that is no pull request, its own included."""
    return next((m[2] for m in NAMED.finditer(reason) if not m[1] and m[2] not in (f"#{pr}", f"{repo}#{pr}")), None)


# A command a hand-back's reason owes the owner. A reason is an executor's free text, so none but a helper of the
# repository's own, with numbers and commits for arguments, is offered from it to be copied; one that goes on with
# anything else is not offered cut short, so it ends at a closing mark, a sentence's end or the text's.
COMMAND = re.compile(
    r"!\s*(bash \.claude/scripts/[\w-]+\.sh(?: (?:[0-9a-f]{40}|\d+)\b)*)"
    r"(?=[`'\")](?![\w`'\"])|[.,;]?\s*(?:$|\n)|[.,;]\s)",
    re.ASCII)


def command(script, digest):
    """The line that runs a script in the owner's terminal, "" where it is of no kind they are given or is not, by its
    digest, the one they were asked about."""
    runner = {".sh": "bash", ".py": "py -3.12"}.get(script.suffix)
    if not runner or ".." in script.parts or not re.fullmatch(r"[\w ./:()~-]+", script.as_posix()):
        return ""
    try:
        same = isinstance(digest, str) and _sha256(script) == digest
    except (OSError, Refusal):
        return ""
    return f"! {runner} {shlex.quote(script.as_posix())}" if same else ""


# After how many seconds a reading is called old: by the page for a resource, GitHub's here, and the conductor's survey, which
# it makes as its nights go on and not by the clock.
OLD, SURVEY_OLD = 15 * 60, 60 * 60


def age_of(at):
    """How many seconds ago the time `at` was, None where it is none."""
    try:
        return time.time() - datetime.fromisoformat(at).timestamp()
    except (TypeError, ValueError):
        return None


def source(name, at=None, wrong="", old=None, note=""):
    """One of what the page is read from, as its sign lists them: `at`, when it was read, None for what is read anew for each
    answer; `wrong`, why it is not read or that it is `old` seconds old, "" where all is well; and a `note` that is no fault."""
    age = age_of(at)
    at = None if age is None else at
    if old and not wrong:
        wrong = "ещё не прочитано" if age is None else "давно не читалось" if age > old else ""
    return {"name": name, "at": at, "wrong": wrong, "note": note}


# How a night's record says that a group gave its seat up over a claim: the rendered dispatch_run.py this file imports
# is a sync behind the payload's, so its `YIELDED` cannot be.
YIELDED = "yielded"


def modified(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def last_write(transcript):
    """When a session last wrote: its transcript, or a file its subagents keep in the folder named as it, as dispatch's
    hang watch reads a session's silence."""
    folder = transcript.with_suffix("")
    files = [transcript, *(p for p in folder.rglob("*") if p.is_file())] if folder.is_dir() else [transcript]
    return max((at for at in map(modified, files) if at is not None), default=None)


# What a sync waits for where its hold names no issue, after "ждёт исправления".
OPEN_HOLDS = {"superseded": "в новой синхронизации", "closed": "связи с GitHub"}


def open_hold(entry):
    """Until when a hold that names no issue lasts, None for any other: a defect only a newer sync brings the fix of,
    or, `closed`, a network that failed, after which any night takes the sync again."""
    held = entry.get("held") if isinstance(entry.get("held"), dict) else {}
    return None if held.get("issues") else held.get("until")


def awaited_paths(waits):
    """`X3: 5 файлов` of what a group that gave its seat up waits for, None where its record does not say."""
    holders, paths = (waits.get(key) if isinstance(waits, dict) else None for key in ("holders", "paths"))
    if not (isinstance(holders, list) and holders and isinstance(paths, list) and paths):
        return None
    return f"{', '.join(map(str, holders))}: {task_graph.plural(len(paths), 'файл', 'файла', 'файлов')}"


# Pull requests

def behind(root, path):
    """How many commits of the harness's payload the checkout at `path` is without, None where that cannot be told."""
    try:
        manifest = sync_pr.read(["git", "-C", str(path), "show", f"{sync_pr.MAIN}:{sync_pr.MANIFEST}"])
        commit, _ = sync_pr.parse_manifest(manifest, path.name)
        return int(sync_pr.read([
            "git",
            "-C",
            str(root),
            "rev-list",
            "--count",
            f"{commit}..{sync_pr.MAIN}",
            "--",
            "payload"]))
    except (sync_pr.Refusal, ValueError):
        return None


def begun(root):
    """When the open conductor run was started, None with none open."""
    base = root / "artifacts" / "conduct"
    run = read_text(base / "open").strip()
    try:
        return datetime.fromisoformat(read_json(base / run / "state.json")["started"]) if RUN_NAME.fullmatch(run) else None
    except (LookupError, TypeError, ValueError):
        return None


def moved(slug, start=None):
    """What moved in a repository's issues since this day's local midnight, pull requests aside: the issues `filed`, those
    closed again included, `since`, how many were filed since `start`, None without one, and the numbers of those closed,
    `gone`. Raises `sync_pr.Refusal`."""
    day = date.today()
    midnight = datetime(day.year, day.month, day.day).astimezone(timezone.utc)
    utc = lambda at: at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    since = utc(midnight)
    # An issue opened or closed since then has changed since then, so this names them all.
    lines = sync_pr.read([
        "gh",
        "api",
        "--paginate",
        f"repos/{slug}/issues?state=all&per_page=100&since={since}",
        "--jq",
        ".[] | select(.pull_request | not) | [.number, .created_at, .closed_at, .title, [.labels[].name]] | @json"]).splitlines()
    try:
        rows = [(int(number), opened, closed, str(title), [str(label) for label in labels])
                for number, opened, closed, title, labels in map(json.loads, lines)]
        filed = [{"number": number, "at": opened, "title": title, "labels": labels, "closed": closed is not None}
                 for number, opened, closed, title, labels in rows if opened >= since]
        gone = [number for number, _, closed, *_ in rows if closed is not None and closed >= since]
        before = 0
        if start is not None and utc(start) < since:
            # GitHub's search counts the days before in one request, and what it has yet to index is of today, which is above.
            before = int(sync_pr.read([
                "gh",
                "api",
                "-X",
                "GET",
                "search/issues",
                "-f",
                f"q=repo:{slug} is:issue created:"
                f"{utc(start)}..{utc(midnight - timedelta(seconds=1))}",
                "-f",
                "per_page=1",
                "--jq",
                ".total_count"]))
    except (ValueError, TypeError):
        raise sync_pr.Refusal("gh api returned no list of issues") from None
    return {
        "day": day.isoformat(),
        "filed": filed,
        "gone": gone,
        "since": None if start is None else before + sum(each["at"] >= utc(start) for each in filed)}


# A repository's pull requests as the links of its tasks tell of them. A check that ends does not touch a pull request's
# `updatedAt`, so the open ones are asked for beside the latest changed.
LINKED = """query($owner: String!, $name: String!, $after: String) { repository(owner: $owner, name: $name) {
  open: pullRequests(states: OPEN, first: 100, orderBy: {field: CREATED_AT, direction: DESC}) {
    nodes { number commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } }
  changed: pullRequests(first: 100, after: $after, orderBy: {field: UPDATED_AT, direction: DESC}) {
    pageInfo { hasNextPage endCursor }
    nodes { number title state updatedAt
      closingIssuesReferences(first: 20) { nodes { number repository { nameWithOwner } } } } } } }"""


# What the checks of an open pull request make of its state, by GitHub's word for them all.
CHECKED = {"FAILURE": "red", "ERROR": "red", "PENDING": "checks", "EXPECTED": "checks", "SUCCESS": "green"}


def linked_pulls(slug, known):
    """{number: {"title", "state", "issues"}} of every pull request of a repository: `state` is "merged", "closed" or
    "open", and of an open one with checks what `CHECKED` calls them; `issues` those of the repository it closes. `known`
    keeps each as last read, so that only the first reading takes them all. Raises `sync_pr.Refusal`."""
    owner, name = slug.split("/")
    newest, found, checks, after = max((each["updated"] for each in known.values()), default=""), {}, {}, None
    try:
        while True:
            read = sync_pr.read_json([
                "gh",
                "api",
                "graphql",
                "-f",
                f"query={LINKED}",
                "-f",
                f"owner={owner}",
                "-f",
                f"name={name}",
                *(["-f", f"after={after}"] if after else [])])["data"]["repository"]
            for pull in read["open"]["nodes"]:
                for last in pull["commits"]["nodes"]:
                    said = (last["commit"]["statusCheckRollup"] or {}).get("state")
                    checks[int(pull["number"])] = CHECKED.get(said, "open")
            for pull in read["changed"]["nodes"]:
                closes = [int(issue["number"]) for issue in pull["closingIssuesReferences"]["nodes"]
                          if issue["repository"]["nameWithOwner"].lower() == slug.lower()]
                # Pages shift as pull requests change between them, so the first telling is the newer one.
                found.setdefault(
                    int(pull["number"]),
                    {
                        "title": str(pull["title"]),
                        "state": str(pull["state"]).lower(),
                        "updated": str(pull["updatedAt"]),
                        "issues": closes})
            page, last = read["changed"]["pageInfo"], read["changed"]["nodes"][-1:]
            if not page["hasNextPage"] or not last or last[0]["updatedAt"] < newest:
                break
            after = str(page["endCursor"])
    except (LookupError, TypeError, ValueError, AttributeError):
        raise sync_pr.Refusal("gh api graphql returned no list of pull requests") from None
    # Only a walk that reached what was known is kept: a gap left by a broken one would never be read again.
    known.update(found)
    return {number: {
        "title": pull["title"],
        "issues": pull["issues"],
        "state": checks.get(number, "open") if pull["state"] == "open" else pull["state"]}
            for number, pull in known.items()}


def open_pulls(root, path, slug, known=None):
    """What the graph shows of a repository's open pull requests into `main`: {"sync": the newest sync's number, commit
    and how far the repository is behind, or None, "bumps": Dependabot's, "approved": the issues whose pull request the
    owner has approved, by the label that says so, "labels": {open issue: its labels}, "today": `moved`, "pulls":
    `linked_pulls`, whose `known` this repository keeps in `known`}. Raises `sync_pr.Refusal`."""
    rows = sync_pr.read_json([
        "gh",
        "pr",
        "list",
        "--repo",
        slug,
        "--state",
        "open",
        "--base",
        "main",
        "--limit",
        sync_pr.LIST_LIMIT,
        "--json",
        "number,title,headRefName,isCrossRepository,body,author"])
    if not isinstance(rows, list) or not all(isinstance(row, dict) and type(row.get("number")) is int for row in rows):
        raise sync_pr.Refusal("gh pr list returned no list of pull requests")
    if len(rows) >= int(sync_pr.LIST_LIMIT):
        raise sync_pr.Refusal(f"gh pr list returned {len(rows)} pull requests, its limit, so the list may be cut")
    issues = sync_pr.read_json([
        "gh",
        "issue",
        "list",
        "--repo",
        slug,
        "--state",
        "open",
        "--limit",
        ISSUES_LIMIT,
        "--json",
        "number,labels"])
    try:
        labels = {int(row["number"]): [str(label["name"]) for label in row["labels"]] for row in issues}
    except (LookupError, TypeError, ValueError):
        raise sync_pr.Refusal("gh issue list returned no list of issues") from None
    if len(labels) >= int(ISSUES_LIMIT):
        raise sync_pr.Refusal(f"gh issue list returned {len(labels)} issues, its limit, so the list may be cut")
    syncs = [row for row in rows if row.get("isCrossRepository") is False and sync_pr.is_sync_body(str(row.get("body")))
             and sync_pr.SYNC_HEAD.fullmatch(str(row.get("headRefName")))]
    newest = max(syncs, key=lambda row: row["number"], default=None)
    return {
        "sync": newest and {
            "number": newest["number"],
            "commit": newest["headRefName"].rpartition("-")[2],
            "behind": behind(root, path)},
        "bumps": [{"number": row["number"], "title": str(row.get("title"))} for row in rows
                  if isinstance(row.get("author"), dict) and row["author"].get("login") == "app/dependabot"],
        "approved": [number for number, names in labels.items() if MERGE_OK in names],
        "labels": labels,
        "today": moved(slug, begun(root)),
        "pulls": linked_pulls(slug, {} if known is None else known.setdefault(slug, {}))}


def rerun_end(_root, _path, asked):
    """{"ended": when the last of the workflow runs `asked` names, (slug, ((run, attempt), ...)), ended, None while one
    goes}. Raises `sync_pr.Refusal`."""
    slug, attempts = asked
    ends = []
    for run, attempt in attempts:
        # Asked once: `status` waits for this, and the next one asks again.
        code, out, err = sync_pr.run(["gh", "api", f"repos/{slug}/actions/runs/{run}"], timeout=RERUN_TIMEOUT)
        try:
            if code:
                raise ValueError
            read = json.loads(out)
            if read["status"] != "completed" or read["run_attempt"] < attempt:
                return {"ended": None}
            ends.append(datetime.fromisoformat(read["updated_at"]))
        except (ValueError, LookupError, TypeError):
            raise sync_pr.Refusal(f"run {run} of {slug} did not read: {(err or out)[:200]}") from None
    return {"ended": max(ends).isoformat()}


# How the reason starts where it is the viewer that asks nothing.
UNASKED = "GitHub не спрашивают"


def unasked():
    """Why GitHub is not asked now, "" where it is: what is left of its hourly limit is a merge's."""
    window = gh_limit.worst()
    return "" if window is None or window.share < gh_limit.HELD else (
        f"{UNASKED} до {gh_limit.clock(window.reset)}: его часовой лимит использован на {window.share} %")


def api_limit():
    """GitHub's hourly limit as one of `weekly_limit.limits`, which the page shows beside them; none with no reading."""
    window = gh_limit.worst()
    if window is None:
        return []
    now, start = time.time(), window.reset - gh_limit.HOUR
    # A refusal that named no reset is noted under this name, with a time the harness only guessed.
    if window == gh_limit.reading().get("unknown"):
        level, lasts = "bad", (
            f"GitHub отказал и не сказал, когда сбросит лимит, следующая попытка в {gh_limit.clock(window.reset)}")
    else:
        # Past `HELD` only a merge's reads go on. Within a window's first ten minutes there is no pace to go by.
        pace = window.share / (window.at - start) if window.at - start >= 600 and window.share else 0
        ends = window.at if window.share >= gh_limit.HELD else (
            window.at + (gh_limit.HELD - window.share) / pace if pace else None)
        level, lasts = weekly_limit.pause(ends, window.reset, now)
    most = ", ".join(f"{who} {count}" for who, count in gh_limit.askers()[:3])
    detail = lasts + (f", больше всех спрашивали: {most}" if most else "")
    return [{
        "level": level,
        "name": "GitHub за час",
        "left": max(0, 100 - window.share),
        "detail": detail,
        "even": None if level == "bad" else weekly_limit.even(start, window.reset, window.at),
        "text": f"{weekly_limit.SIGNS[level]} GitHub за час: использовано {window.share} %, {detail}",
        "at": datetime.fromtimestamp(window.at, timezone.utc).isoformat()}]


# What the question says that `conduct_run.py` asks where a night ended on such a limit. Its step waits for the answer alone.
RESET_UNKNOWN = "whose reset is not known"


def standing(limits, nights, conducts, now=None):
    """`limits` with the first red where an open run stands and does not go on by itself: an account refused, a reset no
    one knows, or one that passed over `weekly_limit.STALE` ago with its night still waiting."""
    now, why = time.time() if now is None else now, []
    waits = [(f"{night['repo']} {group['id']}", group["status"], group.get("resets_at"))
             for night in nights if night["open"] for group in night["groups"]
             if group["status"] in ("account", "window", "week")]
    waits += [(step["id"], step["kind"], step["cond"].get("until")) for run in conducts if run["open"]
              for step in run["steps"] if step["status"] == "running" and isinstance(step["cond"], dict)
              and step["cond"].get("type") == "limit-reset"]
    why += [f"лимит или отказ аккаунту, время сброса неизвестно: продолжение ждёт ответа на {asked['id']}"
            for run in conducts if run["open"] for asked in run["questions"]
            if asked["answer"] is None and RESET_UNKNOWN in str(asked["text"])]
    for who, status, until in waits:
        reset = _parse_stamp(until)
        if status == "account":
            why.append(f"аккаунту отказано, {who} сама не продолжит: нужен новый вход")
        elif reset is None:
            why.append(f"время сброса неизвестно, {who} сама не продолжит")
        elif now - reset.timestamp() > weekly_limit.STALE:
            why.append(f"сброс {weekly_limit._clock(reset.timestamp())} прошёл, а {who} всё ещё стоит")
    if not why:
        return limits
    first, *rest = limits
    detail = "; ".join([*why, first["detail"]])
    return [
        {**first, "level": "bad", "detail": detail, "text": f"{weekly_limit.SIGNS['bad']} {first['name']}: {detail}"},
        *rest]


class Pulls:
    """The repositories' open pull requests, read behind the page's back, so that no answer waits for GitHub. Another
    `read` is asked of what it takes in the slug's place."""

    def __init__(self, read=None):
        self.read = read or functools.partial(open_pulls, known={})
        self.kept, self.lock, self.slots = {}, threading.Lock(), threading.Semaphore(PULLS_AT_ONCE)

    def of(self, root, path, slug):
        """(what the last reading that worked gave and when, `at`, {} before the first; why the last one did not work, or "")."""
        with self.lock:
            entry = self.kept.setdefault(slug, {"due": 0, "found": {}, "why": ""})
            if time.monotonic() >= entry["due"]:
                # No second reading starts beside this one, however long GitHub takes to answer.
                entry["due"] = float("inf")
                threading.Thread(target=self._ask, args=(entry, root, path, slug), daemon=True).start()
            return entry["found"], entry["why"]

    def _ask(self, entry, root, path, slug):
        found, why = None, "чтение прервалось"
        try:
            with self.slots:
                why = unasked()
                if not why:
                    found = {**self.read(root, path, slug), "at": datetime.now(timezone.utc).isoformat()}
        except sync_pr.Refusal as error:
            why = unasked() or str(error)
        finally:
            every = PULLS_EVERY * (PULLS_SLOWER if gh_limit.pace() > 1 else 1)
            with self.lock:
                entry.update(due=time.monotonic() + every, why=why, **{"found": found} if found else {})


# A conductor's steps

def superseded_steps(steps, children):
    """The ids of the failed nights and waits whose repository has since had a night done, launched after the failed
    night was launched or the failed wait ended. The plan is not in launch order, so only the times say which came
    after; a step with no such time stays, as does one a pending step is still after."""
    awaited_still = {str(a) for s in steps if s.get("status") == "pending" and isinstance(s.get("after"), list)
                     for a in s["after"]}
    timed = [(s, child) for s in steps if isinstance(child := children.get(str(s.get("id"))), dict)]
    done = [(s.get("repo"), child.get("launched")) for s, child in timed
            if s.get("kind") == "run" and s.get("status") == "done"]
    since = {"run": "launched", "wait": "ended"}
    return {str(s.get("id")) for s, child in timed
            if s.get("status") == "failed" and s.get("kind") in since and str(s.get("id")) not in awaited_still
            and any(repo == s.get("repo") and launched_after(at, child.get(since[s["kind"]])) for repo, at in done)}


# Transcripts

def cut(text):
    return text if len(text) <= CUT else text[:CUT] + f"\n… ещё {len(text) - CUT} символов"


def flat(content):
    """A tool result's content as text: a string, or a list of blocks."""
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(b["text"] if isinstance(b.get("text"), str) else f"[{b.get('type')}]"
                     for b in blocks if isinstance(b, dict))


def headline(name, given):
    """What a tool call is about, on one line, and its whole input where that line does not hold it."""
    for key in ("command", "file_path", "pattern", "skill", "description", "query", "url"):
        if isinstance(given.get(key), str):
            first, *rest = given[key].strip().splitlines() or [""]
            break
    else:
        first, rest = "", [1] if given else []
    if key == "command" and rest and isinstance(given.get("description"), str):
        first = given["description"]
    whole = given["command"] if key == "command" else json.dumps(given, ensure_ascii=False, indent=1)
    more = bool(rest) or key != "command" and len(given) > 1
    return first[:300], cut(whole) if more or len(first) > 300 else ""


# So many compactions of an executor's context within so many minutes are said on its card.
SQUEEZED, SQUEEZE = 3, timedelta(minutes=30)
# What Claude Code writes as a user's message: measure/transcript-shapes.md.
COMMAND_NAME = re.compile(r"\s*(?:<command-message>[^<]*</command-message>\s*)?<command-name>([^<]*)</command-name>")
COMMAND_ARGS = re.compile(r"<command-args>(.*)</command-args>", re.DOTALL)
TYPED = re.compile(r"<bash-input>(.*)</bash-input>", re.DOTALL)
NOTICE = "<task-notification>"
NOT_SAID = ("<local-command", "<bash-stdout>", "<bash-stderr>", "<system-reminder>", "[Request interrupted")
RELOADED = "(Reload of "
ENDINGS = {"completed": "закончена", "failed": "с ошибкой", "killed": "остановлена", "stopped": "остановлена"}


def is_compaction(record):
    return record.get("type") == "system" and record.get("subtype") == "compact_boundary"


def compaction(record):
    """The line of one compaction, without the numbers its record lacks."""
    about = record.get("compactMetadata") if isinstance(record.get("compactMetadata"), dict) else {}
    before, after, took = (count(about.get(key)) for key in ("preTokens", "postTokens", "durationMs"))
    minutes, seconds = divmod(round(took / 1000), 60)
    said = [f"{round(before / 1000)} → {round(after / 1000)} тыс. токенов"] if before and after else []
    said += [f"{minutes} мин {seconds} с" if minutes else f"{seconds} с"] if took else []
    return ": ".join(["Память сжата", *([", ".join(said)] if said else [])])


def squeezed(times):
    """How many of these compactions are of the last SQUEEZE, 0 where they are fewer than SQUEEZED."""
    since = datetime.now(timezone.utc) - SQUEEZE
    late = sum(at >= since for at in filter(None, map(conduct_board.moment, times)))
    return late if late >= SQUEEZED else 0


def ending(text):
    """What a background task's notification says: its name and how it ended."""
    summary, status = (found[1].strip() if (found := re.search(rf"<{tag}>(.*?)</{tag}>", text, re.DOTALL)) else ""
                       for tag in ("summary", "status"))
    name, code = re.search(r'"(.*)"', summary, re.DOTALL), re.search(r"exit code (\d+)\W*$", summary)
    if not name or not status:
        return " ".join(summary.split())
    return (f"«{' '.join(name[1].split())}» — {ENDINGS.get(status, status)}" + (f", код {code[1]}" if code else ""))


def received(record, text):
    """What a text on the user's side is: a task or a word somebody gave, or what Claude Code wrote there itself."""
    origin = record.get("origin").get("kind") if isinstance(record.get("origin"), dict) else None
    if record.get("isCompactSummary"):
        return {"kind": "fold", "tool": "Сводка", "title": "", "text": cut(text)}
    if origin == "task-notification" or text.startswith(NOTICE):
        return {"kind": "service", "tool": "Фоновая задача", "title": ending(text), "text": cut(text)}
    # A channel brings what a person wrote elsewhere, though its record is marked as Claude Code's own.
    if record.get("isMeta") and origin not in ("human", "channel"):
        return {
            "kind": "fold" if text.startswith(RELOADED) else "service",
            "tool": "Служебное",
            "title": "",
            "text": cut(text)}
    if text.startswith(NOT_SAID):
        return {"kind": "service", "tool": "Служебное", "title": "", "text": cut(text)}
    # A command line typed after `!` is somebody's as well.
    called, typed = COMMAND_NAME.match(text), TYPED.match(text)
    if called or typed:
        given = typed or COMMAND_ARGS.search(text)
        first, *rest = given[1].strip().splitlines() if given and given[1].strip() else [""]
        return {
            "kind": "prompt",
            "tool": called[1].strip() if called else "!",
            "title": first[:300],
            "text": cut(given[1].strip()) if rest or len(first) > 300 else ""}
    return {"kind": "prompt", "title": "", "text": cut(text)}


def entries(record):
    """What one transcript line shows on the page: nothing for the bookkeeping lines."""
    if not isinstance(record, dict):
        return []
    kind, at = record.get("type"), record.get("timestamp")
    if kind == "pr-link":
        return [{"at": at, "kind": "pr", "title": f"PR #{record.get('prNumber')}", "text": ""}]
    if is_compaction(record):
        return [{"at": at, "kind": "compact", "title": compaction(record), "text": ""}]
    message = record.get("message")
    if kind not in ("user", "assistant") or not isinstance(message, dict):
        return []
    content = message.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    found = []
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict):
            continue
        shape = block.get("type")
        if shape == "text" and str(block.get("text") or "").strip():
            text = str(block["text"]).strip()
            found.append({
                "at": at,
                **({"kind": "say", "title": "", "text": cut(text)} if kind == "assistant"
                   else received(record, text))})
        elif shape == "tool_use":
            given = block.get("input") if isinstance(block.get("input"), dict) else {}
            title, text = headline(block.get("name"), given)
            if block.get("name") == "Skill" and title:
                title = f"/{title} {given.get('args') or ''}".strip().splitlines()[0][:300]
            found.append({
                "at": at,
                "kind": "tool",
                "tool": str(block.get("name")),
                "id": block.get("id"),
                "title": title,
                "text": text})
        elif shape == "tool_result":
            found.append({
                "at": at,
                "kind": "error" if block.get("is_error") else "result",
                "id": block.get("tool_use_id"),
                "title": "",
                "text": cut(flat(block.get("content")).strip())})
    return found


def records(path, start):
    """(the whole lines from byte `start`, parsed; where this read began; where the next one does; the file's size)."""
    with open(path, "rb") as handle:
        size = handle.seek(0, 2)
        # A file shorter than what was read is another file: start over.
        start = start if 0 <= start <= size else 0
        handle.seek(start)
        data = handle.read(CHUNK)
        if b"\n" not in data and len(data) == CHUNK:
            data += handle.readline()
    data = data[:data.rfind(b"\n") + 1]
    found = []
    for line in data.splitlines():
        try:
            found.append(json.loads(line))
        except (ValueError, RecursionError):
            continue
    return found, start, start + len(data), size


# What an executor of `/ship` is at, by the helper it last ran with a pull request's number.
STAGE = re.compile(r"\bbash \S*\b(pr-checks|main-red-guard|gh-pr-merge)\.sh \d")
STAGES = {"pr-checks": "checks", "main-red-guard": "merge", "gh-pr-merge": "merge"}
COMMIT = re.compile(r"\bgit commit\b")
NOTES = re.compile(r"(^|[\\/])artifacts[\\/]")
# What a card says of a skill the executor called, and of agents it started, by whether they review.
SKILLS = {
    "branch": "создаёт ветку",
    "code-review": "проверяет код",
    "commit": "записывает изменения",
    "pr": "открывает pull request",
    "ship": "ведёт задачу до слияния"}
REVIEWERS = ("branch-reviewer", "check-auditor")


def in_words(name, given, started, review):
    """(what a tool call is, in the words of a card; the command, where those do not tell it) of a command, a skill or an
    agent, the last with how many that one message has `started` and whether all of them `review`; ("", "") of any other
    call."""
    command, about, skill = (given.get(key) if isinstance(given.get(key), str) else "" for key in (
        "command",
        "description",
        "skill"))
    if command:
        return (about.strip(), "") if about.strip() else ("выполняет команду", command[:1000])
    if name == "Skill" and skill:
        return SKILLS.get(skill, f"команда /{skill}"), ""
    if name in ("Agent", "Task"):
        return f"ждёт {'проверяющих' if review else 'агентов'}: {started}", ""
    return "", ""


class Progress:
    """What a running session's transcript says so far, read on from where the last poll stopped."""

    NEW = {
        "rounds": 0,
        "pr": None,
        "last": "",
        "command": "",
        "stage": "",
        "stage_since": None,
        "compactions": (),
        "started": (None, 0, True)}

    def __init__(self):
        self.seen, self.lock = {}, threading.Lock()

    def of(self, path):
        with self.lock:
            entry = self.seen.setdefault(str(path), {"next": 0, **self.NEW})
            while True:
                try:
                    found, begun, after, size = records(path, entry["next"])
                except OSError:
                    break
                if begun < entry["next"]:
                    entry.update(self.NEW)
                for record in found:
                    self._take(entry, record)
                entry["next"] = after
                if after == begun or after >= size:
                    break
            return {key: entry[key] for key in self.NEW}

    @staticmethod
    def _take(entry, record):
        if isinstance(record, dict) and record.get("type") == "pr-link":
            entry["pr"] = record.get("prNumber")
        if isinstance(record, dict) and is_compaction(record):
            entry["compactions"] += (record.get("timestamp"),)
        message = record.get("message") if isinstance(record, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        does, at = {}, record.get("timestamp") if isinstance(record, dict) else None
        if at and not entry["stage"]:
            entry.update(stage="write", stage_since=at)
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                given = block["input"]
                if given.get("subagent_type") == "branch-reviewer":
                    # Each round is counted from its own beginning.
                    entry.update(rounds=entry["rounds"] + 1, stage="review", stage_since=at)
                command, path = (given[name] if isinstance(given.get(name), str) else "" for name in (
                    "command",
                    "file_path"))
                # A red check or a group's next part takes it back to writing; a file under `artifacts/` is only a note.
                wrote = COMMIT.search(command) or block.get("name") in ("Edit", "Write") and not NOTES.search(path)
                if wrote and entry["stage"] in ("checks", "merge"):
                    entry.update(stage="write", stage_since=at)
                ran = STAGE.search(command)
                if ran and STAGES[ran[1]] != entry["stage"]:
                    entry.update(stage=STAGES[ran[1]], stage_since=at)
                if block.get("name") in ("Agent", "Task"):
                    # Those of one message were started together, and each is a record of its own.
                    of, count, review = entry["started"]
                    if not of or of != message.get("id"):
                        count, review = 0, True
                    review = review and given.get("subagent_type") in REVIEWERS
                    entry["started"] = message.get("id"), count + 1, review
                does[block.get("id")] = in_words(block.get("name"), given, *entry["started"][1:])
        for shown in entries(record):
            if shown["kind"] in ("say", "tool"):
                words, entry["command"] = does.get(shown.get("id"), ("", ""))
                said = words or shown["title"] or shown["text"]
                entry["last"] = said.splitlines()[0][:200] if said else shown.get("tool", "")


# Runs

# What a heading takes for a repository that went out of `.harness/conduct.json` while the page was being answered.
UNSEEN = {
    "error": "нет в списке",
    "syncs": 0,
    "syncing": 0,
    "unread": "",
    "today": None,
    "summary": task_graph.summary("", [], task_graph.Work(), False)}


class Unasked:
    """Stands in for `Pulls` where nothing may wait for GitHub or start a reading of it. A sync is then known only by the
    newest night, and shown only where that left it to be answered for."""

    @staticmethod
    def of(_root, _path, _slug):
        return {}, ""


class AtOnce:
    """Stands in for `Pulls` of `rerun_end` where one answer is made and nobody asks again: it waits for GitHub."""

    @staticmethod
    def of(root, path, asked):
        try:
            return rerun_end(root, path, asked), ""
        except sync_pr.Refusal as error:
            return {}, str(error)


def scoped(state):
    """The repositories a conductor run's state names."""
    return {name for name in state["repos"] if isinstance(name, str)} if isinstance(state.get("repos"), list) else set()


def asked_of(yours):
    """The tasks what waits for the owner is about."""
    items = yours["now"] + yours["dated"]
    return ({item["id"] for item in items} | {task["id"] for item in items for task in item["tasks"]} | set(yours["unsaid"])
            | {f"{each['repo']}#{each['number']}" for each in yours["conductor"]})


def held_syncs(held):
    """The pull requests of the syncs `Runs._held` holds."""
    return {int(key[1:]) for key, (_, _, entry) in held.items()
            if entry.get("kind") == "sync" and re.fullmatch(r"#[1-9][0-9]*", key, re.ASCII)}


def ended_today(at):
    """Whether an executor's session ended since this day's local midnight."""
    try:
        return datetime.fromisoformat(at).astimezone().date() == date.today()
    except (TypeError, ValueError):
        return False


class Runs:
    def __init__(self, root, projects=PROJECTS, pulls=None, filler=lambda: None, reruns=None, heat=lambda: None):
        self.root, self.projects, self.progress = Path(root).resolve(), Path(projects), Progress()
        self.filler, self.heat = filler, heat
        self.pulls, self.reruns = pulls or Pulls(), reruns or Pulls(rerun_end)
        self.nights, self.pooled, self.claims, self.linked = {}, {}, {}, {}
        self.answering = threading.Lock()

    def repos(self):
        conduct = read_json(self.root / ".harness" / "conduct.json")
        names, beside = conduct.get("repos"), self.root.parent
        if not isinstance(names, list):
            return {}
        if conduct.get("private"):
            # A list that cannot be read leaves the page the public ones; /conduct itself refuses to start without it.
            with contextlib.suppress(private.PrivateError):
                names = names + [target.name for target in private.read(beside / private.FILE)]
        return {name: beside / name for name in names if isinstance(name, str) and (beside / name).is_dir()}

    def _repo(self, name):
        path = self.repos().get(name)
        if path is None:
            raise NotFound(f"нет репозитория {name}")
        return path

    @staticmethod
    def _names(base):
        found = [p.name for p in base.iterdir() if RUN_NAME.fullmatch(p.name)] if base.is_dir() else []
        return sorted(found, reverse=True)

    @staticmethod
    def _working(directory, gid, entry):
        """Whether the group's executor is alive. A relaunch keeps the status its last session ended with, and that
        session's id, until it ends itself, so the status alone does not say; nor does a live pid beside a session
        record, which is another program's, since the executor had exited when `run` wrote that record."""
        if entry.get("status") not in ACTIVE or (directory / f"{gid}.session.json").exists():
            return False
        try:
            return alive(int(read_text(directory / f"{gid}.pid")))
        except ValueError:
            return False

    @staticmethod
    def _ended(entry):
        """A group's status, or how it ended: closing a group writes over that, and it is what the owner looks for. One
        closed while it waited for a limit had not ended."""
        if entry.get("status") in ("returned", "closed") and entry.get("closed_from") in (*HANDED, YIELDED, "verified"):
            return entry["closed_from"]
        return entry.get("status")

    def transcript(self, path, directory, gid, entry):
        """The session file of a group's last executor: the one its record names once `result` has read how that
        session ended, and until then the first its worktree got since it started; a later one is another's."""
        if not isinstance(entry.get("worktree"), str):
            return None
        folder = self.projects / project_slug(str(path / entry["worktree"]))
        names = (str(entry.get("session_id")), Path(str(entry.get("transcript"))).stem)
        recorded = next(
            (folder / f"{name}.jsonl" for name in names
             if SESSION.fullmatch(name) and (folder / f"{name}.jsonl").is_file()),
            None)
        pid = modified(directory / f"{gid}.pid")
        ended = read_json(directory / f"{gid}.session.json").get("started")
        if pid is None or recorded and ended and ended == entry.get("absorbed"):
            return recorded
        files = [(_created(f) or 0, f) for f in folder.glob("*.jsonl") if SESSION.fullmatch(f.stem)]
        return min((pair for pair in files if pair[0] >= pid - START_SLACK), default=(0, recorded))[1]

    @staticmethod
    def _title(gid, entry):
        rows = [r for r in entry.get("rows") if isinstance(r, str)] if isinstance(entry.get("rows"), list) else []
        cells = [[c.strip() for c in row.strip().strip("|").split(" | ")] for row in rows]
        titles = [task_graph.titled(row[3]) for row in cells if len(row) > 3]
        return "; ".join(titles) or ("синхронизация harness" if entry.get("kind") == "sync" else gid)

    def _group(self, path, directory, gid, entry):
        result = read_json(directory / f"{gid}.json")
        session = read_json(directory / f"{gid}.session.json")
        usage = entry.get("usage") if isinstance(entry.get("usage"), dict) else {}
        issues = entry.get("issues") if isinstance(entry.get("issues"), list) else []
        working, status = self._working(directory, gid, entry), self._ended(entry)
        # A sync handed back over an issue waits for its fix, which asks the owner nothing. One that names none may have
        # left a dirty tree or a refused session, and is theirs to look at.
        waits, landing = None, False
        if entry.get("kind") == "sync" and status == "handed-back":
            held = self._held_over(path, entry, str(result.get("reason") or entry.get("reason") or ""))
            waits = ", ".join(issue.rpartition("/")[2] for issue in held) or OPEN_HOLDS.get(open_hold(entry))
            status = "unmerged" if waits else status
        elif status == YIELDED:
            free = task_graph.on_nobody(entry.get("waits"))
            waits, landing = free or awaited_paths(entry.get("waits")), free is not None and task_graph.reviewed(entry)
        if status == "handed-back" and (entry.get("kind") == "sync"
                                        or task_graph.CONDUCTORS.fullmatch(str(entry.get("reason") or ""))):
            status = "conductor"
        shown = {
            "id": gid,
            "status": "running" if working else status,
            "model": entry.get("model"),
            "issues": issues,
            "title": self._title(gid, entry),
            "launched": entry.get("launched"),
            "ended": session.get("ended"),
            "reason": entry.get("reason"),
            "waits": waits,
            "landing": landing,
            "resets_at": entry.get("resets_at"),
            "sync": entry.get("kind") == "sync",
            "tasks": self._graded(entry, issues),
            "pr": entry.get("pr") or result.get("pr"),
            "rounds": count(result.get("rounds")),
            "tokens": sum(count(usage.get(k)) for k in TOKEN_KEYS) or None,
            "last": "",
            "command": "",
            "activity": None,
            "stage": "",
            "stage_since": None,
            "squeezed": 0,
            "load": self._load(directory, gid) if working else None}
        file = self.transcript(path, directory, gid, entry)
        shown.update(log=file is not None, alive=working)
        if working and file:
            live = self.progress.of(file)
            times, _ = live.pop("compactions"), live.pop("started")
            shown.update(
                {**live, "pr": shown["pr"] or live["pr"]},
                activity=last_write(file),
                squeezed=squeezed(times))
        return shown

    @staticmethod
    def _load(directory, gid):
        """What a running task takes of the machine, by its own runner's last reading, None where that is not of now, or
        not there: the first comes some ten seconds after a start, and an older runner writes none."""
        read = read_json(directory / f"{gid}{LOAD}")
        found, age = amounts(read, "threads", "of", "memory", "spent"), age_of(read.get("at"))
        if not found or not found["of"] or age is None or age > LOAD_OLD:
            return None
        heavy, programs = (read[name] if isinstance(read.get(name), list) else [] for name in ("heavy", "programs"))
        return {
            **found,
            "at": read["at"],
            "heavy": [why for why in ("threads", "memory") if why in heavy],
            "programs": [{"name": cut(str(one.get("name"))), **known} for one in programs
                         if (known := amounts(one, "threads", "memory"))],
            "machine": amounts(read.get("machine"), "busy", "docker", "docker_memory")}

    @staticmethod
    def _graded(entry, issues):
        """The title, severity and kind of each issue of a group, as its rows had them, the title "" where none did; none
        of a sync, which has no issue."""
        if entry.get("kind") == "sync":
            return []
        told = task_graph.told(entry)
        return [{"id": key, **told.get(key, {"title": "", **task_graph.graded(None)})}
                for key in (f"#{issue}" for issue in issues)]

    def _held_over(self, path, entry, reason):
        """What a handed-back sync waits for, nothing where that is the owner: the issues the dispatcher recorded,
        unless the task list keeps one from every session, or the one the reason names in a run from before it
        recorded any."""
        held = entry.get("held") if isinstance(entry.get("held"), dict) else {}
        issues = [i for i in held["issues"] if isinstance(i, str)] if isinstance(held.get("issues"), list) else []
        if open_hold(entry):
            return []
        if not issues:
            found = awaited(reason, path.name, entry.get("pr"))
            return [found] if found else []
        tasks, kept = self._tasks(path), ("waits on a human", "labelled paused", "labelled tracking")
        # Judged as the report judges it, but from the list alone: the page reads no issue from GitHub.
        owners = {row.key for row in (*tasks.paused, *tasks.tracking)} | {
            row.key for row in tasks.remaining if _blocker(row, OpenIssues(), date.today()) in kept} if tasks else set()
        # A payload finding is named with its repository, which in the harness is this one.
        repo = read_json(path / ".harness" / "config.json").get("repo")
        if {*owners, *(f"{repo}{key}" for key in owners)} & set(issues):
            return []
        return issues

    @staticmethod
    def _tasks(path):
        """The repository's task list, None where it is absent or `parse_tasks` refuses it."""
        name = read_json(path / ".harness" / "config.json").get("task_list")
        try:
            return parse_tasks(read_text(path.parent / name)) if isinstance(name, str) else None
        except (Refusal, ValueError):
            return None

    def _lists(self):
        """({repository: what the graph says of its tasks}, {task: its node}, what waits for the owner): every number of
        the journal and of `status` comes from here."""
        graph = self.graph()
        return (
            {repo["name"]: repo for repo in graph["repos"]},
            {node["id"]: node for node in graph["nodes"]},
            graph["yours"])

    def _work(self, path, runs):
        """(`task_graph.Work` of these nights of one repository, the oldest first; the issues they left standing). A sync
        has no keys, so it is in none of the sets."""
        done, today, running, closing, left, syncing, told = set(), set(), set(), set(), set(), 0, {}
        claimed, crews = set(), []
        for directory in (path / "artifacts" / "dispatch" / run for run in runs):
            groups = read_json(directory / "state.json").get("groups")
            for gid, entry in groups.items() if isinstance(groups, dict) else ():
                if not isinstance(entry, dict):
                    continue
                keys = entry.get("keys") if isinstance(entry.get("keys"), list) else []
                keys = {key for key in keys if isinstance(key, str)}
                told.update(task_graph.told(entry))
                if self._ended(entry) in FINISHED:
                    done, left = done | keys, left - keys
                    today |= keys if ended_today(read_json(directory / f"{gid}.session.json").get("ended")) else set()
                else:
                    left |= keys
                # Its issue closes with the merge, before the dispatcher has read how the session ended.
                if self._ended(entry) in (*ACTIVE, "merged-claimed"):
                    claimed |= keys
                if self._working(directory, gid, entry):
                    running |= keys
                    crews.append((gid, frozenset(keys)))
                    syncing += entry.get("kind") == "sync"
                # A merged group's rows stay in In progress until the dispatcher closes it. A night can end before that.
                if entry.get("status") == "verified":
                    closing |= keys
            if (directory / "report.md").is_file():
                # What was still open as the night ended, whichever night merged it. An older one left no such file.
                result = read_json(directory / NIGHT_RESULT)
                named = [result[name] for name in ("questions", "left") if isinstance(result.get(name), list)]
                still = {f"#{i['issue']}" for held in named for i in held if isinstance(i, dict) and type(i.get("issue")) is int}
                done, claimed, left = done - still, claimed - still, left | still
        return task_graph.Work(
            *map(frozenset, (done, done & today, running, closing)),
            syncing,
            told,
            frozenset(done | claimed),
            crews), left - done

    def _began(self, run, until, name, path, state, children):
        """The nights of a repository that a conductor run counts, the oldest first: every one begun from its start to
        `until`, when it closed or the next began, the owner's as well, and an older one it went on with while the step
        that did still names it: a step launched again forgets it. None where the run neither holds the repository nor
        had a night there."""
        base = path / "artifacts" / "dispatch"
        resumed = [child.get("run") for child in children.values() if isinstance(child, dict) and child.get("repo") == name]
        # The conductor keeps its answers in a run directory, and /deps opens one too: neither is a /dispatch night.
        began = [night for night in reversed(self._names(base)) if (run <= night < until or night in resumed)
                 and "kind" not in read_json(base / night / "state.json")]
        return began if began or name in scoped(state) else None

    def _now(self, name, path):
        """`_work` over the nights a repository's numbers go by now, wherever they are shown: the open conductor run's,
        and with none, or none that counts it, those of its own that are open."""
        directory = self.root / "artifacts" / "conduct"
        run, began = read_text(directory / "open").strip(), None
        if RUN_NAME.fullmatch(run) and scoped(state := read_json(directory / run / "state.json")):
            began = self._began(run, "~", name, path, state, read_json(directory / run / "children.json"))
        if began is None:
            base = path / "artifacts" / "dispatch"
            began = [night for night in reversed(self._names(base)) if (base / night / "state.json").is_file()
                     and not (base / night / "report.md").is_file()]
        return self._work(path, began)[0]

    @staticmethod
    def _heading(repos, absent=()):
        """`task_graph.total` of these repositories as the graph has them, with what a heading says beside it: the syncs,
        the ids of the issues `filed` today, None where that is known of no repository, how many of them are paused, how
        many were `filed_since` the open conductor run began, and the names of those whose list cannot be read, `untold`
        those whose issues of today are not known, and `stale`, since when GitHub does not answer, None where it does."""
        read = [(repo["name"], repo["today"]) for repo in repos if repo["today"]]
        filed = [(name, each) for name, today in read for each in today["filed"]]
        since = [today["since"] for _, today in read if today["since"] is not None]
        # One GitHub never told of has no such time. `at` is the oldest of theirs, `repos` None where that is all of them, and
        # `held` that the viewer itself did not ask, for the hourly limit, by the reason of the last try and not the limit now.
        late = [repo for repo in repos if repo["unread"] and repo["asked"]]
        return {
            **task_graph.total([repo["summary"] for repo in repos]),
            "syncing": sum(repo["syncing"] for repo in repos) or None,
            "syncs": sum(repo["syncs"] for repo in repos) or None,
            "unread": sorted({*absent, *(repo["name"] for repo in repos if repo["error"])}) or None,
            "stale": {
                "at": min(repo["asked"] for repo in late),
                "repos": None if len(late) == len(repos) else [repo["name"] for repo in late],
                "held": all(repo["unread"].startswith(UNASKED) for repo in late)} if late else None,
            "filed": [f"{name}#{each['number']}" for name, each in filed] if read else None,
            "filed_paused": sum(task_graph.on_hold(each) for _, each in filed) or None,
            "filed_since": sum(since) if since else None,
            "untold": sorted({*absent, *(repo["name"] for repo in repos if not repo["today"])}) or None}

    def _night(self, path, run):
        """A night's directory, its state, whether it is open, and its groups as (record, what the page is given)."""
        directory = path / "artifacts" / "dispatch" / run
        state = read_json(directory / "state.json")
        groups = state.get("groups") if isinstance(state.get("groups"), dict) else {}
        is_open = (directory / "state.json").is_file() and not (directory / "report.md").is_file()
        shown = [(e, self._group(path, directory, gid, e)) for gid, e in groups.items() if isinstance(e, dict)]
        # A sync that asks nothing of anyone any more: one stopped by its closed pull request, which the next sync
        # supersedes, as the report judges it, and, once a later sync of the night has begun, one held for a fix,
        # refused before its launch or stopped on its way to a merge, whose pull request that sync's opening closed as
        # stale. A claimed merge `verify` could not confirm may have landed, and a hand-back naming no issue is
        # something only a human settles, a refused session say, which the next sync may meet again.
        later = False
        for entry, group in reversed(shown):
            if entry.get("kind") != "sync":
                continue
            # A stop the dispatcher has not closed yet is judged as one it has.
            if (group["status"] == "stopped" and _superseded({**entry, "closed_from": "stopped"}, later)
                    or later and group["status"] in ("unmerged", PRE_LAUNCH)):
                group["status"] = "superseded"
            later = True
        return directory, state, is_open, shown

    def night(self, name, run, lists):
        path = self._repo(name)
        _, state, is_open, groups = self._night(path, run)
        if is_open:
            counts = self._heading([lists()[0].get(name) or {**UNSEEN, "name": name}])
        else:
            work, left = self._work(path, [run])
            counts = {"done": len(work.done), "standing": len(left)}
        # What an issue is labelled now, where that is known, is newer than the row its night took.
        nodes = {**lists()[1], **lists()[0].get(name, {}).get("labelled", {})}
        for _, group in groups:
            group["waited"] = task_graph.waited([f"{name}{task['id']}" for task in group["tasks"]], lists()[1])
        for task in (task for _, group in groups for task in group["tasks"]):
            now = nodes.get(f"{name}{task['id']}")
            if now and now["severity"] is not None:
                task.update({key: now[key] for key in ("severity", "kind")})
        return {
            "repo": name,
            "run": run,
            "started": state.get("started"),
            "conducted": state.get("conducted") is True,
            "open": is_open,
            "counts": counts,
            "groups": [shown for _, shown in groups]}

    def totals(self, run, lists=None):
        """The numbers of an open conductor run, of every repository it holds or a night of it ran in, for its heading
        and for `conduct_board.py status`: one whose list cannot be read is named in `unread` and adds only what its
        nights did. None where the run names no repository."""
        directory, found = self.root / "artifacts" / "conduct" / run, (lists or self._lists)()[0]
        state, children = read_json(directory / "state.json"), read_json(directory / "children.json")
        if not scoped(state):
            return None
        held = [found.get(name) or {**UNSEEN, "name": name} for name, path in self.repos().items()
                if self._began(run, "~", name, path, state, children) is not None]
        return self._heading(held, scoped(state) - self.repos().keys())

    def _closed(self, run, until):
        """What a closed conductor run says: how many issues it finished, and how many it left standing, by the survey it
        ended on, or, in a run that kept none, by its nights. An issue of two nights is one."""
        directory, done, standing = self.root / "artifacts" / "conduct" / run, 0, 0
        state, children, survey = (read_json(directory / name) for name in (
            "state.json",
            "children.json",
            "survey.json"))
        for name, path in self.repos().items():
            began = self._began(run, until, name, path, state, children)
            if began is None:
                continue
            work, left = self._work(path, began)
            issues = survey[name].get("issues") if isinstance(survey.get(name), dict) else None
            if isinstance(issues, list):
                left = {f"#{issue.get('number')}" for issue in issues if isinstance(issue, dict)
                        and issue.get("class") != "tracking"} - work.done
            done, standing = done + len(work.done), standing + len(left)
        return {"done": done, "standing": standing}

    @staticmethod
    def _minutes(directory):
        """What the page shows of the run's last reading of the Actions minutes and of each private target's runner, None
        before the first. The runner of a repository on pause is there only while something runs on it."""
        read = read_json(directory / "minutes.json")
        if not read:
            return None
        runners = read.get("runners") if isinstance(read.get("runners"), dict) else {}
        try:
            paused = conduct_board.paused(conduct_board.plan(directory))
        except (Refusal, LookupError, TypeError, AttributeError):
            paused = {}
        resting = {repo: repo.rpartition("/")[2] in paused for repo in runners}
        return {
            **{key: read.get(key) for key in ("at", "left", "included", "reserve", "bound", "ends", "advice", "why")},
            "runners": [{"name": repo.rpartition("/")[2], "paused": resting[repo], "why": q["why"]} if "why" in q else
                        {
                            "name": repo.rpartition("/")[2],
                            "paused": resting[repo],
                            "running": count(q.get("running")),
                            "queued": count(q.get("queued")),
                            **{key: q[key] if isinstance(q.get(key), (int, float)) else None for key in ("wait", "busy")}}
                        for repo, q in runners.items() if isinstance(q, dict) and (not resting[repo] or count(q.get("running")))]}

    @staticmethod
    def _machine(directory):
        """The machine's last reading by itself, or `why` there is none."""
        state = read_json(directory / "state.json")
        try:
            return conduct_board.machine_facts(state) if state else {"why": "state.json не читается"}
        except (LookupError, TypeError):
            return {"why": "запись в state.json не того вида"}

    def _pool(self, directory):
        """`conduct_board.pool_facts` of the open run, which `status` goes by, or `why` it cannot be told: a file met
        half-written, or a run begun by an older board, loses the executors' row alone and leaves the machine's."""
        with BOARD:
            at, facts = self.pooled.get(directory, (None, None))
            if at is not None and time.monotonic() - at < POOL_KEPT:
                return facts
            own, conduct_board.ROOT = conduct_board.ROOT, self.root
            try:
                facts = conduct_board.pool_facts(directory)
                for why in (why for part in facts["idle"] for why in part["why"] if why["kind"] == conduct_board.LIMITED):
                    why["text"] = unasked() or why["text"]
            except (Refusal, OSError, LookupError, TypeError, ValueError, AttributeError) as error:
                facts = {"why": f"{type(error).__name__}: {cut(str(error))}", "machine": self._machine(directory)}
            finally:
                conduct_board.ROOT = own
            self.pooled = {directory: (time.monotonic(), facts)}
            return facts

    def conduct(self, run, until, lists):
        directory = self.root / "artifacts" / "conduct" / run
        state, questions = read_json(directory / "state.json"), read_json(directory / "questions.json")
        steps = [s for s in read_json(directory / "plan.json", list) if isinstance(s, dict)]
        is_open = read_text(directory.parent / "open").strip() == run
        # A run's report is written as it closes, and a night's name is the local time it began.
        ended = None if is_open else modified(directory / "report.md")
        if ended:
            until = min(until, datetime.fromtimestamp(ended).strftime("%Y%m%d-%H%M%S"))
        log = self._conductor(run)
        children = read_json(directory / "children.json")
        superseded = superseded_steps(steps, children)

        def step(s):
            child = children.get(str(s.get("id")))
            child = child if isinstance(child, dict) else {}
            return {
                **{k: s.get(k) for k in ("id", "repo", "kind", "status", "cond", "after", "blocked_by")},
                "night": child.get("run"),
                "launched": child.get("launched"),
                "superseded": str(s.get("id")) in superseded}
        return {
            "run": run,
            "started": state.get("started"),
            "open": is_open,
            "activity": last_write(log) if is_open and log else None,
            "counts": self.totals(run, lists) if is_open else self._closed(run, until) if scoped(state) else None,
            "minutes": self._minutes(directory) if is_open else None,
            "pool": self._pool(directory) if is_open else None,
            "steps": [step(s) for s in steps],
            "questions": [{"id": q, **{k: v.get(k) for k in ("text", "repo", "issue", "answer")}}
                          for q, v in questions.items() if isinstance(v, dict)],
            "log": log is not None}

    @staticmethod
    def _recent(directory):
        """Whether a run was written in the days whose journals the search holds."""
        return (modified(directory / "state.json") or 0) >= time.time() - search_index.KEPT_DAYS * 86400

    def overview(self, limit, recent=False):
        """The newest `limit` runs of each repository, any older one still open and, where `recent`, each one the search
        may lead to."""
        # Judged once for all the numbers of this answer.
        nights, lists = [], functools.cache(self._lists)
        for name, path in self.repos().items():
            base = path / "artifacts" / "dispatch"
            taken = 0
            for run in self._names(base):
                if taken >= limit and (base / run / "report.md").is_file() and not (recent and self._recent(base / run)):
                    continue
                night = self.night(name, run, lists)
                # The conductor keeps its answers in a run directory with no groups, which is no night.
                if night["groups"] or night["open"]:
                    nights.append(night)
                    taken += 1
        base = self.root / "artifacts" / "conduct"
        runs = [run for n, run in enumerate(self._names(base)) if n < limit or recent and self._recent(base / run)]
        conducts = [self.conduct(run, until, lists) for run, until in zip(runs, ["~", *runs])]
        # What the parts of the headings name, once however many of them do.
        tasks = {key: about for repo in lists()[0].values() for key, about in repo["told"].items()}
        tasks |= {key: {
            "title": node["title"],
            "url": node["url"],
            "severity": node["severity"],
            "kind": node["kind"],
            "why": "; ".join(filter(None, (node["why"], node["reason"]))),
            **{name: node[name] for name in ("resume", "since", "late", "rerun") if node.get(name)}}
                 for key, node in lists()[1].items() if node["part"] or node["state"] == "work" and not node.get("sync")}
        # With nothing open, nothing waits on a red `main`.
        red = [each for repo in lists()[0].values() for each in repo["red"]] if any(
            run["open"] for run in (*conducts, *nights)) else []
        links = self._links(tasks.keys() | asked_of(lists()[2]) | {
            f"{night['repo']}#{number}" for night in nights for group in night["groups"]
            for number in ([group["pr"]] if group["sync"] else group["issues"])})
        weekly_limit.record(self.root)
        limits = weekly_limit.limits(self.root)
        return {
            "conducts": conducts,
            "nights": sorted(nights, key=lambda n: n["run"], reverse=True),
            "tasks": tasks,
            "links": links,
            "yours": lists()[2],
            "red": red,
            "limits": [*standing(limits, nights, conducts), *api_limit()],
            "heat": self.heat(),
            "sources": self._sources(lists()[0].values(), next((run for run in conducts if run["open"]), None), limits)}

    def _scope(self):
        """The repositories the open conductor run holds, None with no open run."""
        base = self.root / "artifacts" / "conduct"
        run = read_text(base / "open").strip()
        return scoped(read_json(base / run / "state.json")) if RUN_NAME.fullmatch(run) else None

    def _sources(self, repos, run, limits):
        """Every `source` of the page: each repository's list, pull requests and place in the conductor's survey, then the
        resources."""
        found, scope = [], self._scope()
        for repo in repos:
            name = repo["name"]
            found += [
                source(f"{name}: список задач", wrong="не читается" if repo["error"] else ""),
                source(f"{name}: GitHub", repo["asked"], repo["unread"], OLD)]
            if scope is not None and name in scope:
                found.append(source(f"{name}: обзор оркестратора", repo["read"], old=SURVEY_OLD))
            else:
                found.append(source(
                    f"{name}: обзор оркестратора",
                    repo["read"],
                    note="" if repo["read"] else
                    "вне открытого запуска: задачи, которых нет в списке, не показаны"))
        found += [source(name, wrong="репозитория нет в списке") for name in sorted((scope or set()) - self.repos().keys())]
        try:
            read = {weekly_limit.WINDOWS[key][0]: datetime.fromtimestamp(each["at"], timezone.utc).isoformat()
                    for key, each in weekly_limit._newest(self.root, time.time())[0].items()}
        except weekly_limit.NoReading:
            read = {}
        found += [source(
            f"Claude: {each['name']}",
            read.get(each["name"]),
            each["detail"] if each["left"] is None else "",
            weekly_limit.STALE) for each in limits]
        minutes, pool = (run or {}).get("minutes"), (run or {}).get("pool")
        if minutes:
            found.append(source(
                "Минуты GitHub",
                minutes["at"],
                "" if minutes["left"] is not None else
                str(minutes["why"] or "остаток неизвестен"),
                OLD))
            found += [source(f"Раннер {each['name']}", minutes["at"], str(each.get("why") or ""), OLD) for each in minutes["runners"]]
        if pool:
            found += [
                source("Агенты", wrong=str(pool.get("why") or "")),
                source(
                    "Ноутбук",
                    (pool.get("machine") or {}).get("at"),
                    str((pool.get("machine") or {}).get("why") or ""),
                    OLD)]
        return found

    def _held(self, path):
        """({issue key: (night's directory, group, record)} of the newest night that held each issue in a group, a sync
        by its pull request's number; {pull request: the issue the newest /deps night repairs or holds it under}; {issue
        key: `task_graph.seat_wait` of its last launch}; {issue key: {pull request a group of any night made for it:
        whether the group's record has it merged}})."""
        base, held, repairs, runner, made = path / "artifacts" / "dispatch", {}, {}, {}, {}
        for run in reversed(self._names(base)):
            path = base / run / "state.json"
            text = read_text(path)
            # Hundreds of nights are read at each poll and all but a few have ended, so what one held is kept.
            if self.nights.get(path, (None,))[0] is not text:
                state, found, waits, pulls = read_json(path), {}, [], {}
                groups = state.get("groups")
                entries = [(g, e) for g, e in groups.items() if isinstance(e, dict)] if isinstance(groups, dict) else []
                for gid, entry in sorted(entries, key=lambda each: str(each[1].get("launched") or "")):
                    keys = entry.get("keys") if isinstance(entry.get("keys"), list) else []
                    keys = [f"#{entry.get('pr')}"] if entry.get("kind") == "sync" else keys
                    found.update((key, (base / run, gid, entry)) for key in keys if isinstance(key, str))
                    waits += [(task_graph.seat_wait(entry), key) for key in keys if isinstance(key, str)]
                    for key in keys if entry.get("kind") != "sync" else ():
                        if isinstance(key, str):
                            pulls.setdefault(key, {}).update(self._made(base / run, gid, entry))
                # A record with no launch to tell of spends no wait.
                self.nights[path] = text, found, self._repairs(state), {key: wait for wait, key in sorted(waits) if wait[0]}, pulls
            held.update(self.nights[path][1])
            repairs.update(self.nights[path][2])
            runner.update(self.nights[path][3])
            for key, pulls in self.nights[path][4].items():
                known = made.setdefault(key, {})
                known.update((pr, merged or known.get(pr, False)) for pr, merged in pulls.items())
        return held, repairs, runner, made

    def _made(self, directory, gid, entry):
        """{pull request a group made: whether its record has it merged}; an executor's own file names one its night's
        record does not have yet."""
        pr = entry.get("pr") or read_json(directory / f"{gid}.json").get("pr")
        decisions = entry.get("decisions") if isinstance(entry.get("decisions"), list) else []
        merged = [MERGED_FROM.fullmatch(" ".join(line.split())) for line in decisions if isinstance(line, str)]
        return ({pr: self._ended(entry) in FINISHED} if type(pr) is int else {}) | {int(m[1]): True for m in merged if m}

    def _links(self, ids):
        """{task: {"url": its issue's, None for a sync, "pulls": its pull requests in the order they were opened, "now" on
        the one a live executor works on}} of each task of `ids` whose repository on GitHub is known. An address is made
        of that repository and a number alone, and a state is "" where neither GitHub nor a group's record tells it."""
        links = {}
        for key in ids:
            name, _, number = key.rpartition("#")
            slug, made, told, now, syncs = self.linked.get(name, (None, {}, {}, {}, ()))
            if slug is None or not re.fullmatch(r"[1-9][0-9]*", number, re.ASCII):
                continue
            number, home = int(number), f"https://github.com/{slug}"
            pulls = {number: False} if number in syncs else made.get(number, {})
            links[key] = {
                "url": None if number in syncs else f"{home}/issues/{number}",
                "pulls": [
                    {
                        "number": pr,
                        "url": f"{home}/pull/{pr}",
                        "title": told.get(pr, {}).get("title", ""),
                        "state": told[pr]["state"] if pr in told else "merged" if pulls[pr] else "",
                        # The next part of a group's work has no pull request until it opens one.
                        **({"now": True} if now.get(number) == pr and told.get(pr, {}).get("state") not in (
                            "merged",
                            "closed")
                           else {})} for pr in sorted(pulls)]}
        return links

    def _link(self, path, slug, held, made, pulls, sync):
        """What `_links` makes one repository's links of: its place on GitHub, {issue: {pull request: whether a record has
        it merged}} by the groups' records and by GitHub, what GitHub tells of each, {issue: the pull request worked on
        now} and the syncs, the open one `sync` among them, whose number is their pull request's own."""
        told = pulls.get("pulls", {})
        pulls, now, syncs = {}, {}, held_syncs(held) | ({sync.number} if sync else set())
        for key, each in made.items():
            if re.fullmatch(r"#[1-9][0-9]*", key, re.ASCII):
                pulls.setdefault(int(key[1:]), {}).update(each)
        for pr, each in told.items():
            for issue in each["issues"]:
                pulls.setdefault(issue, {}).setdefault(pr, False)
        for key, (directory, gid, entry) in held.items():
            if not re.fullmatch(r"#[1-9][0-9]*", key, re.ASCII) or not self._working(directory, gid, entry):
                continue
            file = self.transcript(path, directory, gid, entry)
            # A group that went on to another part has the last one's in its record, and its own in its transcript alone.
            pr = file and self.progress.of(file)["pr"] or entry.get("pr")
            if type(pr) is int:
                now[int(key[1:])] = pr
                pulls.setdefault(int(key[1:]), {}).setdefault(pr, False)
        return slug, pulls, told, now, syncs

    @staticmethod
    def _repairs(state):
        notes = state.get("deps") if isinstance(state.get("deps"), dict) else {}
        records = notes["repairs"].values() if isinstance(notes.get("repairs"), dict) else ()
        return {pr: record["issue"] for record in records if isinstance(record, dict)
                and type(record.get("issue")) is int and isinstance(record.get("prs"), list)
                for pr in record["prs"] if type(pr) is int}

    def _end(self, path, key, directory, gid, entry):
        alive = self._working(directory, gid, entry)
        # A sync's record is on no other card, so its log is led to after its end too.
        log = (alive or entry.get("kind") == "sync") and self.transcript(path, directory, gid, entry) is not None
        # Only a merge can leave a task to the owner with no failure to say why.
        left = _held_why(read_json(directory / "state.json").get("groups") or {}, entry, int(key[1:])) \
            if entry.get("status") == "done" and re.fullmatch(r"#\d+", key) else None
        past = {"past": True} if (directory / "report.md").is_file() else {}
        failed, whole = self._ended(entry) in HANDED, {}
        if failed:
            # The night's record keeps a long reason cut, and the executor's own file whole.
            whole = read_json(directory / f"{gid}.json")
        owed = self._script(path, entry) if failed else ""
        asks = COMMAND.search(str(whole.get("reason") or entry.get("reason") or "")) if failed and not owed else None
        pr = entry.get("pr") or whole.get("pr")
        return task_graph.End(
            alive,
            failed,
            entry.get("status") in ("returned", "closed"),
            cut(str(entry.get("reason") or "")),
            task_graph.group_cell(entry, key),
            {"repo": path.name, "run": directory.name, "group": gid, **past} if log else None,
            str(self._ended(entry) or ""),
            _parts(entry.get("decisions")).get(key),
            cut(re.sub(r"^#\d+ left open: *", "", left or "")),
            read_json(directory / f"{gid}.session.json").get("ended") or entry.get("absorbed"),
            (path.name, directory.name, gid),
            pr if type(pr) is int and failed else None,
            owed or (f"! {asks[1]}" if asks else ""),
            task_graph.group_cell(entry, key, DEPENDS))

    @staticmethod
    def _script(path, entry):
        """The command for the script the hand-back of this group left for the owner, by the repository's record, which a
        corrected one replaces in; "" where it left none or a later launch has spent it."""
        record = read_json(path / HANDBACKS).get(entry.get("worktree"))
        if not isinstance(record, dict) or record.get("issues") != entry.get("issues"):
            return ""
        script = str(record.get("script"))
        return command(path / entry["worktree"] / script, record.get("sha256")) if HANDOFF_SCRIPT.fullmatch(script) else ""

    def _holds(self, path, tasks, runner):
        """What keeps each ready row of the list from starting: what the repository's newest night says, while it is
        open, and paths no text names, by the texts the newest night that kept any read."""
        base = path / "artifacts" / "dispatch"
        states = ((base / run, read_json(base / run / "state.json")) for run in self._names(base))
        # The conductor's answers and /deps have run directories of their own, which hold no group.
        night, state = next(((night, state) for night, state in states if "kind" not in state), (None, {}))
        if tasks is None:
            return {}
        found = {}
        if night and not (night / "report.md").is_file():
            found = task_graph.holds(tasks, state, lambda number: read_text(night / "bodies" / f"{number}.txt"), runner)
        bodies = next((base / run / "bodies" for run in self._names(base) if (base / run / "bodies").is_dir()), None)
        for key, hold in self._pathless(path, tasks, bodies).items() if bodies else ():
            # Under a red `main` a night records that alone for every row, one it could not start for its paths included.
            if key not in found or not found[key].waits or found[key].kind == "main":
                found[key] = hold
        return found

    def _pathless(self, path, tasks, bodies):
        """{row key: Hold} of the groups whose texts under `bodies` name no path. One with a text missing there is left
        out: the next wake reads it. Which words are directories is read from the repository's own checkout, a walk of
        it, so one walk serves every group, and what a group's texts said is kept while they are the same."""
        waiting, found, kept, judged = {}, {}, self.claims.get(path, {}), {}
        for row in tasks.remaining:
            waiting.setdefault(row.group, []).append(row)
        for gid, rows in waiting.items():
            texts = {row.number: read_text(bodies / f"{row.number}.txt") for row in rows if row.number is not None}
            said = [tuple(row.cells) for row in rows], texts
            if texts and all(texts.values()):
                judged[gid] = kept[gid] if gid in kept and kept[gid][0] == said else (said, None)
        if any(unknown is None for _, unknown in judged.values()):
            with conduct_board.paths_of(path):
                for gid, (said, unknown) in judged.items():
                    if unknown is None:
                        group = Group(gid, waiting[gid][0].wave, tuple(waiting[gid]), "")
                        judged[gid] = said, group_claim(group, said[1]).unknown
        self.claims[path] = judged
        for gid, (_, unknown) in judged.items():
            if unknown:
                hold = task_graph.held_for(task_graph.UNKNOWN_HOLD)
                found.update((row.key, hold) for row in waiting[gid])
        return found

    def _sync(self, path, pull, held):
        """The open sync `pull` as the graph takes it, None once a night has landed it."""
        if not pull:
            return None
        sync = task_graph.Sync(pull["number"], pull["commit"], pull.get("behind"))
        if f"#{sync.number}" not in held:
            return sync
        directory, gid, entry = held[f"#{sync.number}"]
        sync.status = str(self._ended(entry) or "")
        if sync.status in FINISHED:
            return None
        if sync.status == "handed-back":
            reason = read_json(directory / f"{gid}.json").get("reason") or entry.get("reason") or ""
            sync.issues = [issue for issue in self._held_over(path, entry, str(reason))
                           if task_graph.ISSUE.fullmatch(issue)]
            hold = entry.get("held") if isinstance(entry.get("held"), dict) else {}
            sync.replaced = hold.get("until") == "superseded" and bool(sync.issues or open_hold(entry))
            if open_hold(entry) == "closed":
                sync.status = ""
        elif sync.status in (*ACTIVE, "merged-claimed") and (directory / "report.md").is_file():
            # Its night closed without reading how it ended or whether it merged, so nobody runs it.
            sync.status = ""
        return sync

    def _survey(self):
        """{repository: what the open conductor run's last survey holds of it}, empty with no open run or no survey."""
        base = self.root / "artifacts" / "conduct"
        run, found = read_text(base / "open").strip(), {}
        for name, read in (read_json(base / run / "survey.json") if RUN_NAME.fullmatch(run) else {}).items():
            if isinstance(read, dict) and isinstance(read.get("issues"), list) and isinstance(read.get("updated"), dict):
                issues = [i for i in read["issues"] if isinstance(i, dict) and type(i.get("number")) is int]
                found[name] = {**read, "issues": issues}
        return found

    def _questions(self):
        """{id: what the page shows of it} of the open conductor run's questions that have no answer yet."""
        base, found, blocks = self.root / "artifacts" / "conduct", {}, Counter()
        run = read_text(base / "open").strip()
        if not RUN_NAME.fullmatch(run):
            return {}
        for step in read_json(base / run / "plan.json", list):
            if isinstance(step, dict) and step.get("status") == "pending" and isinstance(step.get("blocked_by"), list):
                blocks.update(each for each in step["blocked_by"] if isinstance(each, str))
        for qid, asked in read_json(base / run / "questions.json").items():
            if not isinstance(asked, dict) or asked.get("answered") is not None:
                continue
            stood = re.fullmatch(r"([\w.-]+)#(\d+)@.*", str(asked.get("stood") or ""))
            # The conductor's own script is named from the main checkout, and a night's in full.
            owed = command(self.root / str(asked.get("script")), asked.get("sha256")) if asked.get("kind") == "script" else ""
            found[qid] = {
                "kind": asked.get("kind"),
                "text": asked.get("prompt") or asked.get("text") or "",
                "repo": stood[1] if stood else asked.get("repo"),
                "issue": asked.get("issue"),
                "pr": int(stood[2]) if stood else asked.get("pr"),
                "since": asked.get("asked") or asked.get("added"),
                "command": owed,
                "steps": blocks[qid],
                "until": str(asked.get("until") or ""),
                "card": asked.get("card") if isinstance(asked.get("card"), dict) else {}}
        return found

    def _opened(self):
        """The directory of the open conductor run, or None."""
        base = self.root / "artifacts" / "conduct"
        run = read_text(base / "open").strip()
        return base / run if RUN_NAME.fullmatch(run) and (base / run / "state.json").is_file() else None

    @staticmethod
    def _inbox(directory):
        try:
            return conduct_board.inbox(directory)
        except (Refusal, OSError, LookupError, TypeError, AttributeError):
            return {}

    def _answerable(self, yours, questions):
        """Give each item of what waits for the owner its `reply`, how the page is to take an answer to it, put an item
        the owner put off among the days to come, and say of the run what the page needs for its cards."""
        directory, today = self._opened(), date.today().isoformat()
        inbox, scope = self._inbox(directory) if directory else {}, (self._scope() or ()) if directory else ()
        for item in [*yours["now"], *yours["dated"]]:
            asked = questions.get(item["question"], {})
            if asked.get("until", "") > today:
                item["day"] = asked["until"]
            issue = conduct_board.ISSUE.fullmatch(item["id"])
            closed = ("approve" if asked and asked["kind"] != "answer" or item["command"] else "run" if not directory else
                      "" if asked else "hand" if item["by_hand"] else "" if issue and issue["repo"] in scope else "scope")
            to = item["question"] or item["id"]
            # An answer sent before the issue had its question is that question's.
            about = f"{asked.get('repo')}#{asked.get('issue')}"
            sent = next(
                (inbox[key] for key in (to, about) if key in inbox and (key == to or inbox[key]["state"] in (
                    "sent",
                    "refused"))),
                {})
            item["reply"] = {
                "to": to,
                "issue": about if asked else to,
                "closed": closed,
                "card": asked.get("card") or {},
                **{name: sent.get(name) or "" for name in ("state", "text", "until", "refused")}}
        put_off = [item for item in yours["now"] if item["day"]]
        yours["now"] = [item for item in yours["now"] if not item["day"]]
        yours["dated"] = sorted([*yours["dated"], *put_off], key=lambda each: (each["day"], -each["holds"], each["id"]))
        yours["desk"] = directory and {
            "run": directory.name,
            "limit": ANSWER_LIMIT,
            "conductor": self._conducted(directory),
            "given": self._given(directory, inbox)}

    @staticmethod
    def _conducted(directory):
        """Whether the session that holds the run is alive, to take an answer."""
        lock = read_json(directory / "lock.json")
        return conduct_board.conduct_watch.alive(lock.get("pid"), lock.get("started"))

    @staticmethod
    def _given(directory, inbox):
        """{what was asked, a question or its issue: `viewer` or `elsewhere`, by where its newest answer came from}."""
        found, at = {}, {}
        for qid, asked in read_json(directory / "questions.json").items():
            if not isinstance(asked, dict) or not isinstance(asked.get("answered"), str):
                continue
            for key in (qid, f"{asked.get('repo')}#{asked.get('issue')}"):
                if key not in at or launched_after(asked["answered"], at[key]):
                    found[key], at[key] = "viewer" if asked.get("by") == "viewer" else "elsewhere", asked["answered"]
        # One put off here may have been answered elsewhere since, and where it was answered is what counts.
        return {key: "viewer" for key, each in inbox.items() if each["state"] == "recorded"} | found

    def answer(self, given):
        """Put the owner's answer to one thing that waits for them into the run's inbox, where the conductor finds it, or
        say why it is not taken. Nothing else of the run is written."""
        if not isinstance(given, dict) or not all(isinstance(given.get(name), str) for name in (
            "run",
            "to",
            "text",
            "until")):
            raise NotTaken(400, "ответ не той формы")
        text = " ".join("".join(c if c.isprintable() else " " for c in given["text"]).split())
        to, until = given["to"], given["until"]
        if len(text) > ANSWER_LIMIT:
            raise NotTaken(400, f"ответ длиннее {ANSWER_LIMIT} знаков")
        if until:
            try:
                ahead = date.fromisoformat(until) > date.today() and date.fromisoformat(until).isoformat() == until
            except ValueError:
                ahead = False
            if not ahead:
                raise NotTaken(400, "отложить можно только до дня, который ещё не наступил")
        if not text and not until:
            raise NotTaken(400, "ответ пуст")
        with self.answering:
            directory = self._opened()
            if directory is None or directory.name != given["run"]:
                raise NotTaken(409, "этот запуск уже закрыт: обновите страницу")
            asked = read_json(directory / "questions.json").get(to)
            if isinstance(asked, dict) and asked.get("answered") is not None:
                raise NotTaken(409, "на этот вопрос уже ответили")
            yours = self.graph()["yours"]
            item = next((each for each in (*yours["now"], *yours["dated"]) if each["reply"]["to"] == to), None)
            if item is None:
                raise NotTaken(409, "это больше не ждёт вашего ответа")
            if item["reply"]["closed"]:
                raise NotTaken(
                    409,
                    "одобрение даётся только в запросе Claude Code" if item["reply"]["closed"] == "approve"
                    else "на это здесь не отвечают")
            if item["reply"]["state"] == "sent":
                raise NotTaken(409, "ответ на это уже отправлен и ждёт оркестратора")
            place = directory / conduct_board.INBOX
            try:
                place.mkdir(exist_ok=True)
                conduct_board.save(place, f"{to}.json", {"text": text, "until": until, "at": conduct_board.stamp()})
            except (Refusal, OSError) as error:
                raise NotTaken(500, f"ответ не записан: {error}") from None
        return {"to": to, "state": "sent"}

    def _turned(self):
        """{repository: {issue: when it last became the owner's}} by the news of the open conductor run."""
        base, found = self.root / "artifacts" / "conduct", {}
        run = read_text(base / "open").strip()
        for record in read_json(base / run / "news.json", list) if RUN_NAME.fullmatch(run) else ():
            repo, _, number = str(record.get("issue") if isinstance(record, dict) else "").rpartition("#")
            if not number.isdecimal():
                continue
            if record.get("class") == "owner":
                found.setdefault(repo, {}).setdefault(int(number), record.get("at"))
            else:
                found.get(repo, {}).pop(int(number), None)
        return found

    def _left_sync(self, path, held):
        """The newest night's last sync as GitHub would name it, where that night left it for a person: for a reading that
        asks GitHub nothing."""
        base = path / "artifacts" / "dispatch"
        night = next(
            (base / run for run in self._names(base) if "kind" not in read_json(base / run / "state.json")),
            None)
        numbers = [int(key[1:]) for key, (directory, _, entry) in held.items() if entry.get("kind") == "sync"
                   and directory == night and re.fullmatch(r"#\d+", key) and self._ended(entry) in HANDED
                   # Its pull request is closed, so the next sync brings what it did.
                   and not str(entry.get("reason") or "").startswith("closed unmerged")]
        return {"number": max(numbers), "commit": ""} if numbers else None

    def _asked(self):
        """{(repository, issue): its questions in the open conductor run, as (id, record), in the order asked}."""
        base, found = self.root / "artifacts" / "conduct", {}
        run = read_text(base / "open").strip()
        for qid, asked in (read_json(base / run / "questions.json") if RUN_NAME.fullmatch(run) else {}).items():
            if isinstance(asked, dict) and type(asked.get("issue")) is int:
                found.setdefault((asked.get("repo"), asked["issue"]), []).append((qid, asked))
        return found

    @staticmethod
    def _answers(questions, entry):
        """An issue's `_asked` as the graph takes it, by the record `entry` of the newest group that held the issue: an
        answer its executor launched after, or that was on the issue as the group ended, is spent, as a night judges."""
        waiting = [(qid, str(asked.get("text") or "")) for qid, asked in questions if asked.get("answered") is None]
        given = [(qid, asked) for qid, asked in questions if isinstance(asked.get("answered"), str)]
        found = task_graph.Asked(waiting[-1] if waiting else None)
        newest = given[0] if given else None
        for each in given[1:]:
            newest = newest if launched_after(newest[1]["answered"], each[1]["answered"]) else each
        if newest is None:
            return found
        (qid, asked), said = newest, str(newest[1].get("answer") or "")
        decided = entry.get("decided") if isinstance(entry.get("decided"), dict) else {}
        known = decided.get(f"{asked['issue']}")
        spent = (entry.get("launched") and not launched_after(asked["answered"], entry["launched"])
                 or asked.get("kind") == "answer" and isinstance(known, list)
                 and any(str(line).endswith(f": Q: {asked.get('text')} A: {said}") for line in known))
        # A merge or a script answered `no` frees nothing.
        if not spent and (asked.get("kind") == "answer" or said != "no"):
            found.answered, found.holds = qid, said if asked.get("holds") else ""
            found.merge = asked.get("kind") == "merge"
        elif not spent:
            found.refused = qid
        return found

    def graph(self):
        """Every repository's open tasks, for the page's second view."""
        with BOARD:
            return self._graph()

    def _graph(self):
        survey, questions, turned, repos, read_at = self._survey(), self._asked(), self._turned(), [], {}
        linked = {}
        for name, path in self.repos().items():
            config, read = read_json(path / ".harness" / "config.json"), survey.get(name, {})
            held, repairs, runner, made = self._held(path)
            slug, file = config.get("repo"), path.parent / str(config.get("task_list"))
            slug = slug if isinstance(slug, str) and SLUG.fullmatch(slug) else None
            pulls, unread = self.pulls.of(self.root, path, slug) if slug else ({}, "")
            read_at[name] = pulls.get("at")
            age = age_of(read_at[name])
            # A reading that failed is tried again, and until the last good one is old its numbers stand and nothing is said.
            unread = "" if age is not None and age <= OLD else unread
            today = pulls.get("today")
            sync = self._sync(path, self._left_sync(path, held) if self.pulls is Unasked else pulls.get("sync"), held)
            linked[name] = self._link(path, slug, held, made, pulls, sync)
            tasks, said = self._tasks(path), {f"#{issue['number']}": issue["number"] for issue in read.get("issues", ())}
            # A row's work can land after the survey that still calls its issue open.
            finished = {number for key, number in said.items() if key in held
                        and self._ended(held[key][2]) in (*FINISHED, "merged-claimed")
                        and launched_after(
                            read_json(held[key][0] / f"{held[key][1]}.session.json").get("ended"),
                            read.get("read"))}
            shown = said.keys() | {row.key for row in _rows(tasks)} if tasks else set()
            shown |= {f"#{sync.number}"} if sync else set()
            working = {key for key in {f"#{issue}" for issue in repairs.values()} if key in held
                       and self._working(*held[key])}
            bumps = [{
                **bump,
                "url": f"https://github.com/{slug}/pull/{bump['number']}",
                "issue": repairs.get(bump["number"]),
                "work": f"#{repairs.get(bump['number'])}" in working}
                     for bump in pulls.get("bumps", ())]
            asked = {number: self._answers(each, held[f"#{number}"][2] if f"#{number}" in held else {})
                     for (repo, number), each in questions.items() if repo == name}
            try:
                fresh = os.stat(file).st_mtime_ns == read.get("listed")
            except OSError:
                fresh = False
            repos.append(task_graph.Repo(
                name,
                slug,
                tasks,
                read,
                fresh,
                frozenset(finished),
                {key: self._end(path, key, *held[key]) for key in shown if key in held},
                self._holds(path, tasks, runner),
                sync,
                bumps,
                unread,
                asked,
                frozenset(pulls.get("approved", ())),
                # The last reading may be of the day before.
                today if today and today["day"] == date.today().isoformat() else None,
                self._now(name, path),
                turned.get(name, {}),
                pulls.get("labels", {})))
        asked = self._questions()
        graph, scope = task_graph.build(repos, date.today(), asked), self._scope() or ()
        self._answerable(graph["yours"], asked)
        for repo in graph["repos"]:
            repo.update(asked=read_at[repo["name"]], outside=repo["name"] not in scope)
        self._reran(graph, {repo.name: repo for repo in repos})
        self.linked = linked
        graph["links"] = self._links({node["id"] for node in graph["nodes"]} | asked_of(graph["yours"]))
        return graph

    def _reran(self, graph, repos):
        """Tell of each hand-back that waits for the conductor, and whose pull request it had the checks of run again since,
        that they go, `rerun`, which is an answer while they do; and count its wait from their end once they ended. Where
        GitHub does not say, it counts from the rerun, so that no silence hides one nobody looks at."""
        records, nodes = self._rerun_records(), {node["id"]: node for node in graph["nodes"]}
        # The issues of one group are handed back over one pull request, asked about once.
        read = functools.cache(lambda name, asked: self.reruns.of(self.root, self.repos()[name], asked))
        for each in graph["yours"]["conductor"] if records else ():
            repo, node = repos[each["repo"]], nodes[f"{each['repo']}#{each['number']}"]
            end = repo.ends.get(f"#{each['number']}")
            made = [record for record in records if end and end.pr and (record.get("repo"), record.get("pr")) == (
                repo.name,
                end.pr)
                    and launched_after(record.get("at"), end.at)]
            if not made or not repo.slug:
                continue
            last = functools.reduce(lambda a, b: b if launched_after(b["at"], a["at"]) else a, made)
            found, why = read(repo.name, (repo.slug, tuple((run["id"], run.get("attempt", 0)) for run in last["runs"])))
            if found and not why and not found["ended"]:
                told = {"late": False, "rerun": {"try": last.get("try"), "of": TRIES}}
            else:
                since = found.get("ended") or last["at"]
                minutes = task_graph._late(since, datetime.now(timezone.utc))
                told = {"since": since, "late": minutes >= task_graph.LATE.total_seconds() / 60}
                each["minutes"] = minutes
            node.update(told)
            each.update(told)

    def _rerun_records(self):
        """What the open conductor run had run again, but a try that no run is known to have begun of."""
        base = self.root / "artifacts" / "conduct"
        run = read_text(base / "open").strip()
        return [record for record in (read_json(base / run / RERUNS, list) if RUN_NAME.fullmatch(run) else ())
                if isinstance(record, dict) and isinstance(record.get("runs"), list) and record["runs"]]

    def _conductor(self, run):
        sessions = read_json(self.root / "artifacts" / "conduct" / run / "state.json").get("sessions")
        for session in reversed(sessions if isinstance(sessions, list) else []):
            file = self.projects / project_slug(str(self.root)) / f"{session}.jsonl"
            if SESSION.fullmatch(str(session)) and file.is_file():
                return file
        return None

    def _file(self, query):
        run = query.get("run", "")
        if not RUN_NAME.fullmatch(run):
            raise NotFound("нет такого запуска")
        if query.get("conduct"):
            return self._conductor(run)
        path = self._repo(query.get("repo"))
        directory = path / "artifacts" / "dispatch" / run
        groups = read_json(directory / "state.json").get("groups")
        entry = groups.get(query.get("group")) if isinstance(groups, dict) else None
        if not isinstance(entry, dict):
            raise NotFound("нет такой задачи в запуске")
        return self.transcript(path, directory, query["group"], entry)

    @staticmethod
    def _agents(folder):
        """The subagents of a session, the oldest first, as the page chooses among their logs."""
        agents = []
        for path in sorted(folder.glob("agent-*.jsonl"), key=lambda p: (_created(p) or 0, p.stem)):
            about = read_json(path.with_suffix(".meta.json"))
            agents.append({"id": path.stem, "title": about.get("description") or about.get("agentType") or path.stem})
        return agents

    def journals(self):
        """{file: what the page opens it by} of every journal the page can show of the last days: each group's, a
        conductor's and their subagents'. A session of two nights is the newer one's."""
        found = {}

        def add(file, *names):
            if file is None:
                return
            found[file] = search_index.Journal(*names, session=file.stem)
            folder = file.with_suffix("") / "subagents"
            for agent in self._agents(folder):
                found[folder / f"{agent['id']}.jsonl"] = search_index.Journal(
                    *names,
                    agent["id"],
                    str(agent["title"]),
                    file.stem)
        for name, path in self.repos().items():
            base = path / "artifacts" / "dispatch"
            for run in reversed(self._names(base)):
                if not self._recent(base / run):
                    continue
                groups = read_json(base / run / "state.json").get("groups")
                for gid, entry in groups.items() if isinstance(groups, dict) else ():
                    if isinstance(entry, dict):
                        add(self.transcript(path, base / run, gid, entry), name, run, gid, self._title(gid, entry))
        base = self.root / "artifacts" / "conduct"
        for run in reversed(self._names(base)):
            if self._recent(base / run):
                add(self._conductor(run), "conduct", run, "", "Оркестратор")
        return found

    def _index(self):
        return self.root / "artifacts" / "viewer" / "search.db"

    def fill(self):
        """Keep the search's index up with the journals for as long as this process runs."""
        index, read = search_index.Index(self._index(), entries), None

        def calm():
            nonlocal read
            while read is None or time.monotonic() - read >= CALM_EVERY:
                over, read = overload(machine()), time.monotonic()
                if over:
                    time.sleep(CALM_EVERY)
        while True:
            try:
                index.refresh(self.journals(), calm)
            except (OSError, sqlite3.Error) as error:
                print(f"the search's index: {error}", file=sys.stderr, flush=True)
            time.sleep(INDEX_EVERY)

    def search(self, query):
        self.filler()
        try:
            since = int(query.get("since", "0"))
        except ValueError:
            since = 0
        asked = search_index.Asked(
            query.get("q", ""),
            query.get("repo", ""),
            query.get("run", ""),
            tuple(query.get("kind", "").split()),
            max(0, min(since, 1 << 42)))
        return search_index.search(self._index(), asked, entries)

    def log(self, query):
        file = self._file(query)
        if file is None:
            raise NotFound("журнала ещё нет")
        folder = file.with_suffix("") / "subagents"
        agents = self._agents(folder)
        session, agent = file.stem, query.get("agent", "")
        # A relaunched group has a new transcript: an offset into the old one means nothing in it, nor does its agent.
        moved = query.get("session", "") not in ("", session)
        if moved:
            agent = ""
        if agent:
            if not AGENT.fullmatch(agent):
                raise NotFound("нет такого агента")
            file = folder / f"{agent}.jsonl"
        try:
            start = int(query.get("from", "0"))
        except ValueError:
            start = 0
        if moved:
            start = 0
        try:
            found, begun, after, size = records(file, start)
        except OSError:
            raise NotFound("журнал не читается") from None
        return {
            "session": session,
            "agent": agent,
            "agents": agents,
            "reset": begun == 0,
            "next": after,
            "more": begun < after < size,
            "entries": [e for r in found for e in entries(r)]}


# The page

def key_of(root):
    """The key of the viewer over `root`, made where there is none. Its file is the owner's alone to read, and stays over
    a restart, so that a browser is given the link once. One found where others could write is not taken."""
    folder = root / "artifacts" / "viewer"
    path = folder / "key"
    search_index.own(folder)
    with contextlib.suppress(FileNotFoundError, UnicodeDecodeError):
        if KEY.fullmatch(key := path.read_text(encoding="utf-8")):
            return key
    key, (opened, made) = secrets.token_urlsafe(32), tempfile.mkstemp(dir=folder)
    with open(opened, "w", encoding="utf-8") as handle:
        handle.write(key)
    os.replace(made, path)
    return key


def phone_of(root):
    """The one name besides this machine's own by which the viewer is read, through `tailscale serve`: the owner's, out of
    the repository, in artifacts/viewer/host. Empty where there is none."""
    path = root / "artifacts" / "viewer" / "host"
    try:
        name = path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        name = "?"
    if name and not PHONE.fullmatch(name):
        raise ValueError(f"{path} must hold one name in lower case and UTF-8, such as laptop.example.ts.net, with its "
                         "port where that is not 443, and no pattern")
    return name


def link(port, key, phone=""):
    """The link that opens the page, and under it the phone's, where it has a name."""
    here = f"http://127.0.0.1:{port}/?key={key}"
    return f"{here}\nhttps://{phone}/?key={key}" if phone else here


def same(given, secret):
    return hmac.compare_digest(given.encode("utf-8", "replace"), secret.encode())


NO_KEY = "этот браузер не показал ключ: откройте ссылку, которую печатает py -3.12 viewer/run_viewer.py --link"
# What a browser with no key yet is given at the page's address, and what the link gives for the key. The step to the page
# is this document's own, since a cookie for this site alone is not sent after a redirect that another site began.
DOOR = '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Запуски</title>{}</html>'
STEP = '<meta http-equiv="refresh" content="0;url={0}"><a href="{0}">Открыть</a>'
ENTER = DOOR.format(STEP.format("/")).encode()
# An installed app's start may count as another site's request, which leaves the cookie out, so the page's address asked
# without it takes one such step too. `again` marks the second request, which is told why and takes no third.
AGAIN = DOOR.format(STEP.format("/?again=1")
                    + f"<details><summary>Страница не открылась?</summary>{NO_KEY}</details>").encode()
SHUT = DOOR.format(f"<p>{NO_KEY}</p>").encode()


READ_ONLY = "по этому адресу страница только читается: ответьте в Telegram или с ноутбука"


def handler(runs, port, key, phone=""):
    """What answers for `runs`. By the name `phone` it is read alone: no answer is taken there, and no token given."""
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    # A cookie goes to every port of a name, so its own name says whose it is.
    cookie = f"viewer-{port}"
    # Another site's page cannot read it. Any process of this user can, so it does not prove who sent an answer:
    # docs/commands/conduct.md, *An answer from the run viewer*.
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "run-viewer", ""

        def log_message(self, *args):
            pass

        def _keyed(self):
            """Whether the request shows the key in its cookie. Other ports' cookies come with it, in any shape."""
            pairs = (part.strip().partition("=") for line in self.headers.get_all("Cookie", ()) for part in line.split(";"))
            return any(name == cookie and same(value, key) for name, _, value in pairs)

        def _own(self):
            """Whether this machine asks by its own name. `tailscale serve` passes on whatever Host a client wrote, so one
            on the tailnet can write this name; the headers a proxy adds are what it cannot leave out."""
            return self.headers.get("Host") in hosts and not any(
                name.lower().startswith(("x-forwarded-", "tailscale-")) for name in self.headers)

        def _phoned(self):
            return bool(phone) and self.headers.get("Host") == phone

        def _send(self, status, kind, body, policy="default-src 'none'", keep=False):
            self.send_response(status)
            kind = kind if kind.startswith("image/") else f"{kind}; charset=utf-8"
            for name, value in (
                ("Content-Type", kind),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("Cross-Origin-Resource-Policy", "same-origin"),
                (
                    "Content-Security-Policy",
                    f"{policy}; frame-ancestors 'none'; base-uri 'none'; "
                    "form-action 'none'")
            ):
                self.send_header(name, value)
            if keep:
                self.send_header(
                    "Set-Cookie",
                    f"{cookie}={key}; Path=/; Max-Age={KEY_KEPT}; HttpOnly; SameSite=Strict"
                    f"{'; Secure' if self._phoned() else ''}")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, value):
            self._send(status, "application/json", json.dumps(value, ensure_ascii=False).encode("utf-8", "replace"))

        def do_GET(self):
            # A page elsewhere whose name was rebound to this address still sends its own name.
            if not self._own() and not self._phoned():
                return self._json(403, {"error": "чужой адрес"})
            url = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(url.query).items()}
            try:
                if url.path.startswith("/api/") and self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
                    return self._json(403, {"error": "чужой сайт"})
                if url.path == "/" and same(query.get("key", ""), key):
                    return self._send(200, "text/html", ENTER, keep=True)
                if not self._keyed():
                    if url.path == "/":
                        return self._send(403, "text/html", SHUT if "again" in query else AGAIN)
                    return self._json(403, {"error": NO_KEY})
                if url.path == "/":
                    nonce = secrets.token_urlsafe(16)
                    page = (HERE / "page.html").read_text(encoding="utf-8").replace("NONCE", nonce).replace(
                        "ANSWER-TOKEN",
                        "" if self._phoned() else token)
                    return self._send(
                        200,
                        "text/html",
                        page.encode(),
                        f"default-src 'none'; connect-src 'self'; "
                        f"img-src 'self'; manifest-src 'self'; script-src 'nonce-{nonce}'; "
                        f"style-src 'nonce-{nonce}'",
                        keep=True)
                if served := {**APP, **PARTS}.get(url.path):
                    file, kind = served
                    return self._send(200, kind, file.read_bytes())
                if url.path == "/api/runs":
                    return self._json(200, runs.overview(*(50, True) if query.get("all") else (5,)))
                if url.path == "/api/graph":
                    return self._json(200, runs.graph())
                if url.path == "/api/search":
                    return self._json(200, runs.search(query))
                if url.path == "/api/log":
                    return self._json(200, runs.log(query))
                return self._json(404, {"error": "нет такой страницы"})
            except NotFound as missing:
                return self._json(404, {"error": str(missing)})
            except (BrokenPipeError, ConnectionError):
                return None

        def _sent(self):
            """The JSON of a request that writes, held to be the page's own before any of it is read as an answer."""
            length = self.headers.get("Content-Length") or ""
            size = int(length) if re.fullmatch(r"[0-9]{1,12}", length, re.ASCII) else None
            self.connection.settimeout(10)
            body = self.rfile.read(min(size or 0, DRAINED))
            host, given = self.headers.get("Host"), self.headers.get("X-Viewer-Token") or ""
            if self._phoned():
                raise NotTaken(403, READ_ONLY)
            if not self._own() or self.headers.get("Origin") != f"http://{host}":
                raise NotTaken(403, "чужой адрес")
            if not self._keyed():
                raise NotTaken(403, NO_KEY)
            if self.headers.get_content_type() != "application/json":
                raise NotTaken(415, "ответ принимается только как JSON")
            if not same(given, token):
                raise NotTaken(403, "страница открыта до перезапуска сервера: обновите её, текст сохранится")
            if size is None or size > SENT_LIMIT:
                raise NotTaken(413, "ответ слишком длинный")
            try:
                return json.loads(body)
            except (ValueError, RecursionError):
                raise NotTaken(400, "ответ не той формы") from None

        def do_POST(self):
            try:
                value = self._sent()
                if self.path != "/api/answer":
                    return self._json(404, {"error": "нет такой страницы"})
                return self._json(200, runs.answer(value))
            except NotTaken as refused:
                return self._json(refused.status, {"error": str(refused)})
            except (BrokenPipeError, ConnectionError, TimeoutError):
                return None

    return Handler


class Server(ThreadingHTTPServer):
    # On Windows the option lets a second server listen on a port already taken, and the browser reaches either.
    allow_reuse_address = os.name != "nt"
    # The page comes in many files, asked for at once: past the five connections Python lets wait, one is refused and the
    # page is drawn without it.
    request_queue_size = 128


class Filler:
    """The process that fills the search's index: at the lowest priority, begun again where it has ended, and ended with
    this one, whose end closes its input."""

    def __init__(self, root):
        self.root, self.child, self.lock = root, None, threading.Lock()

    def __call__(self):
        with self.lock:
            if self.child is None or self.child.poll() is not None:
                self.child = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "--root", str(self.root), "--fill"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    creationflags=subprocess.IDLE_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def fill(root):
    def ended():
        sys.stdin.read()
        # A step cut short is rolled back at the next opening.
        os._exit(0)
    if hasattr(os, "nice"):
        os.nice(19)
    threading.Thread(target=ended, daemon=True).start()
    Runs(root).fill()


def serve(root, port, projects=PROJECTS, filler=lambda: None, heat=lambda: None):
    server = Server(("127.0.0.1", port), None)
    try:
        server.key, server.phone = key_of(root), phone_of(root)
    except BaseException:
        server.server_close()
        raise
    server.RequestHandlerClass = handler(
        Runs(root, projects, filler=filler, heat=heat),
        server.server_address[1],
        server.key,
        server.phone)
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--root", type=Path, default=HERE.parent, help="blueprint-harness's main checkout")
    parser.add_argument("--link", action="store_true", help="print the link that opens the page, and end")
    parser.add_argument(
        "--fill",
        action="store_true",
        help="fill the search's index until the input ends, which the "
             "viewer starts by itself")
    args = parser.parse_args(argv)
    if not (args.root / ".harness" / "conduct.json").is_file():
        parser.error(f"{args.root} holds no .harness/conduct.json")
    if args.fill:
        return fill(args.root)
    if args.link:
        try:
            return print(link(args.port, key_of(args.root), phone_of(args.root)))
        except OSError as error:
            parser.error(f"the key cannot be kept: {error}")
        except ValueError as error:
            parser.error(str(error))
    filler, heat = Filler(args.root), temperatures.Temperatures()
    try:
        server = serve(args.root, args.port, filler=filler, heat=heat.now)
    except OSError as error:
        parser.error(f"port {args.port} is not free, or its key cannot be kept: {error}")
    except ValueError as error:
        parser.error(str(error))
    filler()
    heat.start()
    print(link(server.server_address[1], server.key, server.phone), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
