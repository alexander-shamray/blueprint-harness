"""The conductor's runs and the nights: each group, what its executor does now, and the counts."""

import contextlib
import functools
import re
import threading
import time
from datetime import date, datetime
from pathlib import Path

import conduct_board
from conduct_board import is_compaction, later as launched_after, squeezed
from dispatch_board import OpenIssues, Refusal, _blocker, parse_tasks
from dispatch_run import (
    ACTIVE,
    HANDED,
    NIGHT_RESULT,
    PRE_LAUNCH,
    RUN_NAME,
    TOKEN_KEYS,
    _created,
    _superseded,
    alive,
    project_slug)
from harness_sync import private, weekly_limit
from viewer import group_state, search_index, task_graph
from viewer.read_bumps import bumps
from viewer.read_journal import entries, records
from viewer.read_pulls import UNASKED
from viewer.read_resources import api_limit, standing
from viewer.shared import FINISHED, SESSION, NotFound, age_of, asked_of, count, cut, open_hold, read_json, read_text

# An issue as a hand-back names it, with its repository or without, and the word that makes it a pull request's number.
NAMED = re.compile(r"(\b(?:PR|pull request|sync) )?(?:[\w.-]+/)?([\w.-]*#\d+)\b", re.IGNORECASE)
# How the graph says that a task waits for the decision about another, and what a decided one may wait for in place of a night,
# what ends the soonest first.
SAME = re.compile(r"ждёт того же решения, что и (#\d+)")
PUT_OFF = ("main", "tasks", "date", "held", "paused", "tracking")
# An executor's pid file is written as it starts, its transcript a moment later, by clocks that may round apart.
START_SLACK = 5
# The file `task_load.py` writes a running task's figures to beside its pid, and the seconds past which one is no longer
# of now: it writes every ten.
LOAD, LOAD_OLD = ".load.json", 60


def amounts(value, *names):
    """These numbers of a record, none of them negative, or None where one is missing."""
    found = [value.get(name) if isinstance(value, dict) else None for name in names]
    whole = all(type(each) in (int, float) and 0 <= each < 1e18 for each in found)
    return dict(zip(names, found)) if whole else None


def listed(value, name):
    return value[name] if isinstance(value.get(name), list) else []


def awaited(reason, repo, pr):
    """The issue a sync's hand-back waits for: the first its reason names that is no pull request, its own included."""
    return next((m[2] for m in NAMED.finditer(reason) if not m[1] and m[2] not in (f"#{pr}", f"{repo}#{pr}")), None)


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


def awaited_paths(waits):
    """`X3: 5 файлов` of what a group that gave its seat up waits for, None where its record does not say."""
    holders, paths = (waits.get(key) if isinstance(waits, dict) else None for key in ("holders", "paths"))
    if not (isinstance(holders, list) and holders and isinstance(paths, list) and paths):
        return None
    return f"{', '.join(map(str, holders))}: {task_graph.plural(len(paths), 'файл', 'файла', 'файлов')}"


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


def waits_for_days(steps):
    """{night's step: the `wait` steps for a day still to come that it stands behind}, by their ids, of the nights to come;
    none of a plan that cannot be read so."""
    by_id, found = {step.get("id"): step for step in steps}, {}
    for step in steps:
        if step.get("kind") != "run" or step.get("status") != "pending":
            continue
        with contextlib.suppress(Refusal, LookupError, TypeError, AttributeError):
            before = [by_id[each] for each in sorted(conduct_board.ancestors(step["id"], by_id))]
            found[step["id"]] = [each["id"] for each in before if each["kind"] == "wait" and each["cond"]["type"] == "date"
                                 and each["status"] in ("pending", "running")
                                 and conduct_board.moment(each["cond"]["until"]) > conduct_board.now()]
    return found


def day_of(at):
    return f"{at:%d.%m}"


ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def starts(steps, names, working, asked=()):
    """{repository: {"place", "say", "why"}} of the `names` an open conductor run holds: whether what is ready there will
    start `soon`, by a night that runs, stands in the plan, `planned`, is `held` by a wait for a day before every night to
    come, or is in no night, `none`; that in the page's words, and the wait's own. A repository of `working` has a night open
    now, whoever began it, and `asked` are the questions with no answer yet."""
    try:
        paused = conduct_board.paused(steps)
    except (Refusal, LookupError, TypeError, AttributeError, ValueError):
        paused = {}
    by_id, days, found = {step.get("id"): step for step in steps}, waits_for_days(steps), {}

    def until(step):
        cond = step.get("cond") if isinstance(step.get("cond"), dict) else {}
        return conduct_board.moment(cond.get("until")) if cond.get("type") == "date" else None

    def after(step):
        ahead = [by_id[each] for each in step.get("after") or ()
                 if each in by_id and by_id[each].get("status") not in FINISHED]
        said = [f"после {each['id']}" + (f", до {day_of(until(each))}" if until(each) else "") for each in ahead]
        return ", ".join([*said, *(f"после ответа на {q}" for q in step.get("blocked_by") or () if q in asked)])
    for name in names:
        nights = [step for step in steps if step.get("kind") == "run" and step.get("repo") == name]
        coming = [step for step in nights if step.get("status") == "pending"]
        if name in working or any(step.get("status") == "running" for step in nights):
            found[name] = {"place": "soon", "say": "", "why": ""}
        elif name in paused:
            wait = next(by_id[each] for step in coming for each in days[step["id"]] if until(by_id[each]) == paused[name])
            why, today = str(wait.get("why") or ""), date.today().isoformat()
            # The wait's words name the day of the decision, and may name others that are still to come.
            decided = next((day for day in ISO_DAY.findall(why) if day <= today and conduct_board.moment(day)), None)
            end = day_of(paused[name])
            found[name] = {
                "place": "held",
                "say": f"на паузе по решению от {day_of(conduct_board.moment(decided))}" if decided else f"на паузе до {end}",
                "why": f"{wait['id']}, до {end}: {why}"}
        elif coming:
            # Of several, the one that can begin first: behind no day, and then behind nothing.
            first = min(coming, key=lambda step: (bool(days.get(step["id"])), bool(after(step))))
            said = after(first) or f"{first.get('id')}, когда освободится место"
            found[name] = {"place": "planned", "say": f"в плане: {said}", "why": str(first.get("why") or "")}
        else:
            found[name] = {"place": "none", "say": "без плана", "why": ""}
    return found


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
        if is_compaction(record):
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


# What a heading takes for a repository that went out of `.harness/conduct.json` while the page was being answered.
UNSEEN = {
    "error": "нет в списке",
    "syncs": 0,
    "syncing": 0,
    "unread": "",
    "today": None,
    "summary": task_graph.summary("", [], task_graph.Work(), False)}


def scoped(state):
    """The repositories a conductor run's state names."""
    return {name for name in state["repos"] if isinstance(name, str)} if isinstance(state.get("repos"), list) else set()


def ended_today(at):
    """Whether an executor's session ended since this day's local midnight."""
    try:
        return datetime.fromisoformat(at).astimezone().date() == date.today()
    except (TypeError, ValueError):
        return False


class Nights:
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

    def _at(self, path, directory, gid, entry):
        """What a group whose executor is not alive is at, by `group_state`, None where its status says it."""
        if entry.get("status") not in ACTIVE or self._working(directory, gid, entry):
            return None
        file = self.transcript(path, directory, gid, entry)
        # A group that went on to another part has the last one's pull request in its record.
        pr = file and self.progress.of(file)["pr"] or read_json(directory / f"{gid}.json").get("pr") or entry.get("pr")
        told = self.linked.get(path.name, (None, {}, {}))[2]
        return group_state.at(
            path,
            directory,
            gid,
            entry,
            working=False,
            merged=type(pr) is int and told.get(pr, {}).get("state") == "merged",
            wrote=last_write(file) if file else None)

    def _in_work(self, path, directory, gid, entry):
        """Whether a group is in work: its executor is alive, or is not there yet or any more in an ordinary life."""
        at = self._at(path, directory, gid, entry)
        return at.state in group_state.IN_WORK if at else self._working(directory, gid, entry)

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
        at = self._at(path, directory, gid, entry)
        shown.update(log=file is not None, at=at and at._asdict())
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
        heavy, programs, claims = (listed(read, name) for name in ("heavy", "programs", "claims"))
        parts = read.get("parts") if isinstance(read.get("parts"), dict) else {}
        shares = {part: amounts(parts.get(part), "threads", "memory") for part in ("own", "containers", "checks")}
        machine = amounts(read.get("machine"), "busy", "docker", "docker_memory")
        if machine:
            # None of an older runner, whose reading names Docker's share alone.
            works = read["machine"].get("works")
            machine["works"] = [
                {
                    **{name: cut(str(one.get(name) or "")) for name in ("key", "kind", "name", "branch")},
                    "pr": count(one.get("pr")) or None,
                    **known} for one in works if (known := amounts(one, "threads", "memory"))] \
                if isinstance(works, list) else None
        return {
            **found,
            "at": read["at"],
            "heavy": [why for why in ("threads", "memory") if why in heavy],
            "programs": [{"name": cut(str(one.get("name"))), **known} for one in programs
                         if (known := amounts(one, "threads", "memory"))],
            # None of an older runner and of one that Docker told nothing: the figure is the executor's alone.
            "parts": shares if all(shares.values()) else None,
            "claims": [cut(str(key)) for key in claims],
            "machine": machine}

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
                if self._in_work(path, directory, gid, entry):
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
        # A sync that asks nothing of anyone any more: one stopped by its closed pull request, as the report judges it,
        # and, once a later sync of the night has begun or GitHub has its pull request closed and a newer one is known,
        # one held for a fix, refused before its launch or stopped on its way to a merge: the newer one closed it as
        # stale. A claimed merge `verify` could not confirm may have landed, and a hand-back naming no issue is only a
        # human's to settle, a refused session say, which the next sync may meet again.
        later = None
        for entry, group in reversed(shown):
            if entry.get("kind") != "sync":
                continue
            # A stop the dispatcher has not closed yet is judged as one it has.
            newer = self._newer_sync(path.name, group["pr"])
            if (group["status"] == "stopped" and _superseded({**entry, "closed_from": "stopped"}, bool(later or newer))
                    or (later or newer) and group["status"] in ("unmerged", PRE_LAUNCH)):
                group.update(status="superseded", replaced=newer or later and later["pr"])
            later = group
        return directory, state, is_open, shown

    def _newer_sync(self, name, pr):
        """The sync opened next after the sync `pr`, whose opening closed it, or None where GitHub, as last read, does not
        have `pr` closed or no later one is known: no night need have taken that one yet."""
        _, _, told, _, syncs = self.linked.get(name, (None, {}, {}, {}, ()))
        if type(pr) is not int or told.get(pr, {}).get("state") != "closed":
            return None
        return min((each for each in syncs if each > pr), default=None)

    def _settled(self, name, group, nodes):
        """Tell of a group a night handed back what its issues and questions say now, in place of how it ended: all of its
        issues are closed, `unchanged` where that is known to be with no merge; the owner is to decide; the conductor is;
        or it is decided, and waits for a night or for what its rows say. What is not known leaves it as it ended."""
        if group["sync"] or group["status"] not in ("handed-back", "conductor") or not group["tasks"]:
            return
        since = group["ended"] or group["launched"]
        closed = [task for task in group["tasks"] if self._closed_since(name, task["id"], since)]
        left = [task for task in group["tasks"] if task not in closed]
        if left:
            for task in closed:
                task["closed"] = True
            now = {self._standing(name, task["id"], nodes) for task in left}
            if "owner" in now:
                group["status"] = "handed-back"
                return
            if now & {"", "stopped"}:
                return
            if "conductor" in now:
                group["status"] = "conductor"
                return
            # One the next night can take is taken without the rest, which stand in other groups by now.
            waits = next((each for each in PUT_OFF if each in now), "") if now <= {*PUT_OFF} else ""
            group["status"] = "retaken" if "work" in now else waits or "decided"
        else:
            links = self._links({f"{name}{task['id']}" for task in closed}).values()
            merged = any(pull["state"] in ("merged", "") for link in links for pull in link["pulls"])
            group["status"] = "shut" if merged else "unchanged"
        # What it asked is asked no more.
        group["reason"] = ""
        answers = self.answered.get(name, {})
        group["answers"] = sorted({answers[task["id"]][0] for task in left or closed if task["id"] in answers})

    def _standing(self, name, key, nodes):
        """The part of what stands an issue is, or its state where it is of none, "" where no list holds it, and `held`
        where an answer is what holds it, its own or another's of its row's group, which a night launches whole or not at
        all. One that waits for the decision about another is where that one is."""
        node = nodes.get(f"{name}{key}")
        if node and (lead := SAME.fullmatch(node["why"])):
            node = nodes.get(f"{name}{lead[1]}", node)
        if node and node["part"] in ("answered", "ready"):
            holding = [nodes.get(f"{name}{other}") for other, (_, holds) in self.answered.get(name, {}).items() if holds]
            if any(each and each["part"] == "answered" and (each is node or node["group"] and each["group"] == node["group"])
                   for each in holding):
                return "held"
        return (node["part"] or node["state"]) if node else ""

    def night(self, name, run, lists):
        path = self._repo(name)
        # They read which pull requests are merged, which a group's state goes by.
        lists()
        directory, state, is_open, groups = self._night(path, run)
        notes = state.get("deps") if state.get("kind") == "deps" and isinstance(state.get("deps"), dict) else None
        # A /deps night that reported tells of no pull request any more, but a later one may have resumed its repair.
        told = bumps(notes, self.linked.get(name, (None,))[0]) if notes and is_open else []
        is_open = is_open or notes is not None and any(
            self._in_work(path, directory, group["id"], entry) for entry, group in groups)
        if notes is not None and is_open:
            # The repository's numbers are its /dispatch night's to say.
            counts = None
        elif is_open:
            counts = self._heading([lists()[0].get(name) or {**UNSEEN, "name": name}])
        else:
            work, left = self._work(path, [run])
            counts = {"done": len(work.done), "standing": len(left)}
        # What an issue is labelled now, where that is known, is newer than the row its night took.
        nodes = {**lists()[1], **lists()[0].get(name, {}).get("labelled", {})}
        for _, group in groups:
            self._settled(name, group, lists()[1])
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
            # None of a /dispatch night.
            "deps": None if notes is None else told,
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
        superseded, behind = superseded_steps(steps, children), waits_for_days(steps)

        def step(s):
            child = children.get(str(s.get("id")))
            child = child if isinstance(child, dict) else {}
            return {
                **{k: s.get(k) for k in ("id", "repo", "kind", "status", "cond", "after", "blocked_by")},
                "night": child.get("run"),
                "launched": child.get("launched"),
                "superseded": str(s.get("id")) in superseded,
                "behind": behind.get(s.get("id"), [])}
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
            **{name: node[name] for name in ("resume", "since", "late", "rerun", "held") if node.get(name)}}
                 for key, node in lists()[1].items() if node["part"] or node["state"] == "work" and not node.get("sync")}
        red, places = self._reds(lists()[0].values(), nights)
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
            "places": places,
            "limits": [*standing(limits, nights, conducts), *api_limit()],
            "heat": self.heat(),
            "sources": self._sources(lists()[0].values(), next((run for run in conducts if run["open"]), None), limits)}

    def _starts(self):
        """`starts` of the repositories the open conductor run holds, none with no open run. A night is open until it has
        its report, between two executors as well, and the plan need not hold it."""
        working = set()
        for name, path in self.repos().items():
            base = path / "artifacts" / "dispatch"
            # The conductor's answers and /deps have run directories of their own, which are no night.
            night = next((run for run in self._names(base) if "kind" not in read_json(base / run / "state.json")), None)
            if night and (base / night / "state.json").is_file() and not (base / night / "report.md").is_file():
                working.add(name)
        directory = self.root / "artifacts" / "conduct" / read_text(self.root / "artifacts" / "conduct" / "open").strip()
        questions = read_json(directory / "questions.json")
        return starts(
            [s for s in read_json(directory / "plan.json", list) if isinstance(s, dict)],
            self._scope() or (),
            working,
            {q for q, each in questions.items() if isinstance(each, dict) and each.get("answer") is None})

    @staticmethod
    def _reds(repos, nights):
        """(each red `main` that holds what would start otherwise, for the head of the page; {repository: its `start`, with
        the `red` that is said there instead}). One on pause or in no night of the open run holds nothing. A repository the
        run does not hold, or with no such run, is told of while a /dispatch night of its own is open."""
        opened = {night["repo"] for night in nights if night["open"] and night["deps"] is None}
        head, places = [], {}
        for repo in repos:
            start = repo["start"]
            first = start["place"] in ("soon", "planned") if start else repo["name"] in opened
            head += repo["red"] if first else []
            if start:
                places[repo["name"]] = {
                    **start,
                    "red": [] if first else [each["id"].rpartition("#")[2] for each in repo["red"]]}
        return head, places

    def _scope(self):
        """The repositories the open conductor run holds, None with no open run."""
        base = self.root / "artifacts" / "conduct"
        run = read_text(base / "open").strip()
        return scoped(read_json(base / run / "state.json")) if RUN_NAME.fullmatch(run) else None
