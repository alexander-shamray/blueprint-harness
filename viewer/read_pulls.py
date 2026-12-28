"""The pull requests, the issues and the rerun runs of a repository, asked of GitHub."""

import contextlib
import functools
import json
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

import gh_limit
import sync_pr
from conduct_board import MERGE_OK
from dispatch_run import RUN_NAME
from viewer.shared import OLD, read_json, read_text

# Seconds between two readings of a repository's pull requests, and how many are read at once: the limit on GitHub's
# side is one for the page and for every executor.
PULLS_EVERY, PULLS_AT_ONCE = 120, 3
# How many times as long once most of that limit is used; past `gh_limit.HELD` percent the page asks nothing.
PULLS_SLOWER = 4
# For how many seconds the end of one rerun workflow run is waited on.
RERUN_TIMEOUT = 20
# The most open issues of one repository a reading takes, a hundred to a request.
ISSUES_LIMIT = "1000"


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
    nodes { number headRefOid commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } }
  changed: pullRequests(first: 100, after: $after, orderBy: {field: UPDATED_AT, direction: DESC}) {
    pageInfo { hasNextPage endCursor }
    nodes { number title state updatedAt
      closingIssuesReferences(first: 20) { nodes { number repository { nameWithOwner } } } } } } }"""


# What the checks of an open pull request make of its state, by GitHub's word for them all.
CHECKED = {"FAILURE": "red", "ERROR": "red", "PENDING": "checks", "EXPECTED": "checks", "SUCCESS": "green"}


def linked_pulls(slug, known):
    """{number: {"title", "state", "issues"}} of every pull request of a repository: `state` is "merged", "closed" or
    "open", and of an open one with checks what `CHECKED` calls them; `issues` those of the repository it closes; an open
    one has its `head` too. `known` keeps each as last read, so that only the first reading takes them all. Raises
    `sync_pr.Refusal`."""
    owner, name = slug.split("/")
    newest, found, checks, after = max((each["updated"] for each in known.values()), default=""), {}, {}, None
    heads = {}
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
                heads[int(pull["number"])] = str(pull["headRefOid"])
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
        "state": checks.get(number, "open") if pull["state"] == "open" else pull["state"],
        **({"head": heads[number]} if pull["state"] == "open" and number in heads else {})}
            for number, pull in known.items()}


# The merge-time guard: a run on `main`, which no pull request's page shows, so it is known by the name it gives itself.
GUARD = "main-red-guard.yml"
GUARDED = re.compile(r"main-red-guard for pull request ([1-9][0-9]*) at ([0-9a-f]{40}) \([0-9-]+\)")
# In seconds, what a guard that had nothing to repeat stays under: it is two short jobs, and any check takes minutes.
GUARD_SHORT = 120
# Of how many newest guards of a kind the usual length is taken, and with how many it is not yet known.
GUARD_NEWEST, GUARD_FEW = 10, 3


def usual(lengths):
    """What nine of ten of the newest `lengths` keep within, so that one stuck run does not count; None of too few."""
    newest = sorted(lengths[:GUARD_NEWEST])
    return newest[(len(newest) * 9 + 9) // 10 - 1] if len(newest) >= GUARD_FEW else None


def guards(slug):
    """{(pull request, head): {"state": "running" or "failed", "run": its number, "since", "usual": the usual seconds of one
    that had nothing to repeat and of one that ran checks}} of each head whose newest guard has not passed, {} in a
    repository that has none. Raises `sync_pr.Refusal`."""
    # Not filtered by event in the request: such a listing can go minutes without a run that has begun.
    code, out, err = sync_pr.run([
        "gh",
        "api",
        f"repos/{slug}/actions/workflows/{GUARD}/runs?per_page=100",
        "--jq",
        '[.workflow_runs[] | select(.event == "workflow_dispatch")'
        " | [.id, .display_title, .status, .conclusion, .run_started_at, .updated_at]]"])
    if code and "HTTP 404" in err:
        return {}
    newest, lengths = {}, ([], [])
    try:
        if code:
            raise ValueError
        for run, title, status, conclusion, began, ended in sorted(json.loads(out), key=lambda row: -row[0]):
            if status == "completed" and conclusion == "success":
                took = round((datetime.fromisoformat(ended) - datetime.fromisoformat(began)).total_seconds())
                lengths[took >= GUARD_SHORT].append(took)
            if named := GUARDED.fullmatch(title):
                state = "running" if status != "completed" else "" if conclusion == "success" else "failed"
                newest.setdefault((int(named[1]), named[2]), {"state": state, "run": int(run), "since": str(began)})
    except (ValueError, TypeError):
        raise sync_pr.Refusal(f"the runs of {GUARD} did not read: {(err or out)[:200]}") from None
    return {key: {**each, "usual": [usual(kind) for kind in lengths]} for key, each in newest.items() if each["state"]}


def guarded_pulls(slug, known, last):
    """`linked_pulls`, each open one with the `guard` of its head from `guards`. A guard begins once every check has passed,
    so with no such pull request nothing more is asked. A refused listing leaves the rest of the reading whole, with
    the guards `last` keeps of the listing before it, {"at", "found"}, until they are too old for the page."""
    pulls = linked_pulls(slug, known)
    green = {number: pull for number, pull in pulls.items() if pull["state"] == "green"}
    if green:
        with contextlib.suppress(sync_pr.Refusal):
            last.update(at=time.monotonic(), found=guards(slug))
    found = last["found"] if last and time.monotonic() - last["at"] <= OLD else {}
    for number, pull in green.items():
        if guard := found.get((number, pull.get("head"))):
            pull["guard"] = guard
    return pulls


def open_pulls(root, path, slug, known=None, guarded=None):
    """What the graph shows of a repository's open pull requests into `main`: {"sync": the newest sync's number, commit
    and how far the repository is behind, or None, "bumps": Dependabot's, "approved": the issues whose pull request the
    owner has approved, by the label that says so, "labels": {open issue: its labels}, "today": `moved`, "pulls":
    `guarded_pulls`, whose `known` and `last` this repository keeps in `known` and `guarded`}. Raises `sync_pr.Refusal`."""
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
        "pulls": guarded_pulls(
            slug,
            {} if known is None else known.setdefault(slug, {}),
            {} if guarded is None else guarded.setdefault(slug, {}))}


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


class Pulls:
    """The repositories' open pull requests, read behind the page's back, so that no answer waits for GitHub. Another
    `read` is asked of what it takes in the slug's place."""

    def __init__(self, read=None):
        self.read = read or functools.partial(open_pulls, known={}, guarded={})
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
