"""The run viewer's task graph: every open task of every repository, its state, and what waits on what.

It reads no file: `run_viewer.Runs.graph` hands it each repository's parsed list, survey and nights. What holds a row is
the dispatcher's and the conductor's own rule, so a task is ready here where a night would take it.
"""

import re
from collections import Counter
from dataclasses import dataclass, field

from conduct_board import _class, _group_class
from dispatch_board import DEPENDS, LABELS, NOT_OWNERS, TASK_AT, Issue, OpenIssues, Refusal, Tasks, _refs, _row, _rows

SEVERITIES = ("critical", "high", "medium", "low")
STATES = {"ready": "ready", "owner": "owner", "paused": "paused", "tracking": "tracking", "blocked": "waits",
          "dated": "waits"}
# The classes the survey gives an issue with no row: any other was read from a row the list has lost since, so its
# issue is closed.
ROWLESS = ("ready", "owner", "paused", "tracking")
RED = re.compile(r"main is red(: .*)?")
# The rule's reasons in the page's language; one not here is shown as it is.
REASONS = [(re.compile(pattern), text) for pattern, text in (
    (r"depends on open (.+)", "ждёт {}"),
    (r"waits until (.+)", "ждёт до {}"),
    (r"waits on a human", "ждёт вас"),
    (r"grouped with (#\d+)", "в одной группе с {}, а та не готова"),
    (r"grouped with a row not filed yet", "в одной группе с задачей, которой ещё нет на GitHub"),
    (r"depends on (\S+), which could not be read: .*", "не видно, закрыта ли {}"),
    (r"depends on (.+), which no issue in the list holds", "ждёт {}, а такой задачи нет"),
    (r"depends on text .*", "по «Depends on» не понять, чего ждёт"),
    (r"depends on an impossible date (.+)", "ждёт невозможной даты {}"),
    (r"model (.+) is not one of .*", "модель {} не из списка"),
    (r"labelled (.+)", "метка {}"),
    (re.escape(NOT_OWNERS), "заведена не вами"))]


@dataclass
class End:
    """How the newest night that held an issue left it."""
    alive: bool
    failed: bool
    # Whether the night gave the row back, so one in progress now was begun again since.
    returned: bool
    reason: str = ""
    labels: str = ""
    log: dict | None = None


@dataclass
class Repo:
    name: str
    slug: str | None
    # None where the list cannot be read.
    tasks: Tasks | None
    # What the open conductor run's survey holds of it, and whether the list is as that survey read it.
    survey: dict = field(default_factory=dict)
    fresh: bool = False
    # The issues whose work ended after the survey, which it still calls open.
    finished: frozenset = frozenset()
    ends: dict = field(default_factory=dict)

    def __post_init__(self):
        self.key = (self.slug or self.name).casefold()
        self.rows = _rows(self.tasks) if self.tasks else []
        self.said = {issue["number"]: issue for issue in self.survey.get("issues", ())}
        listed = {row.number for row in self.rows}
        self.outside = [issue for number, issue in self.said.items() if self.tasks and number not in listed
                        and number not in self.finished and issue.get("class") in ROWLESS]
        self.open = (listed | {issue["number"] for issue in self.outside}) - {None}
        self.seen = {int(number) for number in self.survey.get("updated", ()) if number.isdecimal()}
        self.newest = max(self.seen | self.open, default=0)


def group_labels(entry, key):
    """The *Labels* cell the issue's row had as the night took it, which its *In progress* row no longer holds."""
    rows = entry.get("rows")
    for line in rows if isinstance(rows, list) else ():
        try:
            row = _row("Remaining", line)
        except (Refusal, AttributeError):
            continue
        if row.key == key:
            return row.cells[LABELS]
    return ""


def russian(why):
    found = ((pattern.fullmatch(why), text) for pattern, text in REASONS)
    return next((text.format(*match.groups()) for match, text in found if match), why)


def _judged(repo, repos, today):
    """{row key: (class, why)} of the *Remaining* rows, by the rules a night launches by."""
    def foreign(slug, number):
        other = repos.get(slug.casefold())
        if other is None or other.tasks is None:
            return "its list is not read"
        # An issue filed after everything read there may be open.
        return "OPEN" if number in other.open else "CLOSED" if number <= other.newest else "not read yet"
    remaining = repo.tasks.remaining
    known = None
    if repo.seen:
        later = {number for row in remaining for _, number in _refs(row.cells[DEPENDS], repo.key) if number > repo.newest}
        known = repo.seen | repo.open | later
    open_set = OpenIssues(repo.open, known=known, foreign=foreign)
    owned = {number for number in repo.open if repo.said.get(number, {}).get("why") != NOT_OWNERS}
    judged = {}
    for row in remaining:
        if row.number is None:
            continue
        labels = tuple(label.strip().casefold() for label in row.cells[LABELS].split(","))
        judged[row.number] = _class(row, Issue(row.number, "", True, labels), owned, open_set, today, {})
        said = repo.said.get(row.number, {})
        # A label put on the issue since its row was written holds it too, and only the survey has seen that.
        if repo.fresh and judged[row.number][0] == "ready" and said.get("class") in ("owner", "paused", "tracking"):
            judged[row.number] = said["class"], str(said.get("why") or "")
    result = {}
    for row in remaining:
        if row.number is None:
            result[row.key] = "owner", "ещё не заведена на GitHub"
        elif judged[row.number][0] == "ready":
            result[row.key] = _group_class(row, remaining, judged)
        else:
            result[row.key] = judged[row.number]
    return result


def _state(section, title, end, kind):
    if end and end.alive:
        return "work"
    if RED.fullmatch(title):
        return "error"
    if section in ("Paused", "Tracking"):
        return section.casefold()
    if end and end.failed and not (section == "In progress" and end.returned):
        return "error"
    return "work" if section == "In progress" else STATES[kind]


def _node(repo, key, number, title, state, why, **more):
    end = repo.ends.get(key)
    return {"id": f"{repo.name}{key if number else f' {key}'}", "repo": repo.name, "number": number, "title": title,
            "state": state, "why": russian(why), "reason": end.reason if end and state == "error" else "",
            "new": end is None and state not in ("work", "paused", "tracking"),
            "url": f"https://github.com/{repo.slug}/issues/{number}" if repo.slug and number else None,
            "log": end.log if end and state == "work" else None, "severity": None, "group": None, "waits": [], **more}


def _nodes(repo, repos, today):
    judged = _judged(repo, repos, today)
    for row in repo.rows:
        end = repo.ends.get(row.key)
        title = row.cells[TASK_AT[row.section]].replace("\\|", "|")
        kind, why = judged.get(row.key, ("ready", ""))
        if row.section == "Paused":
            why = "; ".join(cell for cell in (row.cells[3], row.cells[4] and f"вернуть, когда: {row.cells[4]}") if cell)
        labels = row.cells[2] if row.section == "Paused" else row.cells[LABELS] if len(row.cells) > LABELS + 1 else (
            end.labels if end else "")
        words = {label.strip().casefold() for label in labels.split(",")}
        depends = row.cells[DEPENDS] if row.section in ("Remaining", "Tracking") else ""
        waits = sorted(f"{repos[slug].name}#{number}" for slug, number in _refs(depends, repo.key)
                       if slug in repos and number in repos[slug].open)
        yield _node(repo, row.key, row.number, title, _state(row.section, title, end, kind), why, waits=waits,
                    severity=next((each for each in SEVERITIES if each in words), None),
                    group=row.group if row.group not in ("", "—", "-") else None)
    for issue in repo.outside:
        title, key = str(issue.get("title") or ""), f"#{issue['number']}"
        state = _state("", title, repo.ends.get(key), issue["class"])
        yield _node(repo, key, issue["number"], title, state, str(issue.get("why") or ""), outside=True)


def levels(start, following):
    """{task: its steps from `start`}, the fewest where several paths lead to it. `start` is in it only on a ring."""
    found, edge, step = {}, {start}, 0
    while edge:
        step += 1
        edge = {after for each in edge for after in following.get(each, ())} - found.keys()
        found.update(dict.fromkeys(edge, step))
    return found


def build(repos, today):
    """{"repos", "nodes"}: a node's `level` is its height, one under the lowest task it waits on, and `ahead` and
    `behind` are the steps to each task it waits on and to each that waits on it."""
    by_key = {repo.key: repo for repo in repos}
    nodes = [node for repo in repos if repo.tasks for node in _nodes(repo, by_key, today)]
    waits, holds = {node["id"]: node["waits"] for node in nodes}, {}
    for each, others in waits.items():
        for other in others:
            holds.setdefault(other, []).append(each)
    for node in nodes:
        node["ahead"], node["behind"] = levels(node["id"], waits), levels(node["id"], holds)
        node["cycle"] = node["id"] in node["ahead"]
    level = {}
    # What a task waits on has fewer tasks ahead than it, or as many where that one is on a ring and it is not.
    for node in sorted(nodes, key=lambda each: (len(each["ahead"]), not each["cycle"])):
        level[node["id"]] = node["level"] = max(
            (level[other] + 1 for other in node["waits"] if other not in node["behind"]), default=0)
    for node in nodes:
        node["ahead"].pop(node["id"], None)
        node["behind"].pop(node["id"], None)
    shown = []
    for repo in repos:
        own = [node for node in nodes if node["repo"] == repo.name]
        shown.append({"name": repo.name, "error": None if repo.tasks else "список задач не читается",
                      "read": repo.survey.get("read"), "new": sum(node["new"] for node in own),
                      "counts": Counter(node["state"] for node in own)})
    return {"repos": shown, "nodes": nodes}
