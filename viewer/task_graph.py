"""The run viewer's task graph: every open task of every repository, its state, and what waits on what.

It reads no file: `run_viewer.Runs.graph` hands it each repository's parsed list, survey and nights. What holds a row is
the dispatcher's and the conductor's own rule, so a task is ready here where a night would take it.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import dispatch_board
from conduct_board import (
    GREEN_AGAIN,
    LOOPS,
    OWNERS_LABEL,
    _class,
    _group_class,
    is_stranger,
    owners_days,
    owners_words,
    put_to_a_day)
from dispatch_board import (
    DEPENDS,
    LABELS,
    NEEDS,
    NOT_OWNERS,
    OWNER,
    TASK_AT,
    Group,
    Issue,
    OpenIssues,
    Refusal,
    Tasks,
    _refs,
    _row,
    _rows,
    _touch,
    _without_owner,
    group_claim,
    unplaced)
from dispatch_run import ACTIVE, HANDED, PRE_LAUNCH, _runner_of, _without_sent_back, _yield_of

# It comes with a sync; before one the page gives no reason but for a cell the rule cannot read.
depends_reason = getattr(dispatch_board, "depends_reason", lambda _cell: "")
SEVERITIES = ("critical", "high", "medium", "low")
# The last is an area too, so another kind goes before it.
KINDS = ("security", "bug", "test-gap", "enhancement", "documentation")
STATES = {
    "ready": "ready",
    "owner": "owner",
    "paused": "paused",
    "tracking": "tracking",
    "blocked": "waits",
    "dated": "waits",
    "answered": "waits"}
# The classes the survey gives an issue with no row: any other was read from a row the list has lost since, so its
# issue is closed.
ROWLESS = ("ready", "owner", "paused", "tracking")
# The parts of what stands, and `ready`: by the state of a task, and of one that waits by its class, any other class being
# "tasks".
PARTS = {"ready": "ready", "owner": "owner", "error": "stopped", "paused": "paused"}
WAITING = {
    "dated": "date",
    "answered": "answered",
    "files": "files",
    "main": "main",
    "unplaced": "unplaced",
    "conductor": "conductor"}
# What keeps a row that is ready by its list from a night with a seat free, and is in no cell of the row.
RED_HOLD, UNKNOWN_HOLD = "main is red, and only its fix launches", "its paths are unknown, so it runs beside nothing"
# How the page opens what it says of a group whose reviewed pull request has only to be merged, and how the dispatcher
# opens its reason where a red `main` alone holds it.
READY, READY_ON_RED, ON_RED = "готов к слиянию", "ready to merge: waits on the red main", "зелёного main"
HELD_FOR = {RED_HOLD: "main", UNKNOWN_HOLD: "files"}
NOT_PLACED = "ещё не размещена: волну и группу ей выберет ночь"
RED = re.compile(r"main is red(: .*)?")
# What the rule says of a cell in none of its forms: the page shows the cell itself.
UNREAD = re.compile(r"depends on text .*")
# The rule's reasons that are a row's own *Depends on*, and not its group's or its author's.
OWN_WAIT = re.compile(r"(?:waits|depends) .*|labelled agent-skip")
# The rule's one reason that is the row's `OWNER` mark, or its `question` label.
ON_OWNER, YOURS = "waits on a human", "ждёт вас"
# A hand-back that asks the owner nothing: over the runner, the network or a check, a stop the conductor made itself, or a
# rest held at a night's part limit. A sync's is one too.
CONDUCTORS = re.compile(
    r"(?:(?:it yielded its seat \d+ times in a row and is held again|stopped mid-run): )?"
    r"(?:runner:|network:|checks:|CI is (?:not green|red)\b|main-red-guard\b).*|stopped mid-run: .*|\S+ merged without saying that a part .*"
    r"|(?:\d+ (?:merges|parts)|the last part) of this run .*",
    re.DOTALL)
AT_CONDUCTOR, UNSAID = "ответ нужен оркестратору", "помечена OWNER, но не сказано, что вам решать"
# After how long such a one with no answer is late.
LATE = timedelta(minutes=30)
# The labels that make an issue the owner's by themselves, and what each asks of them.
OWNERS_LABELS = {
    "question": "Ответить на вопрос, который ставит сама задача",
    OWNERS_LABEL: "Сделать самому: агенты эту задачу не берут"}
TAKE_IT = "Решить, брать ли в работу: задачу завели не вы"
# What an answer to such a one leaves: no night takes it, whatever was answered.
NOT_TAKEN = "завели её не вы, и ночь её не берёт"
# The one question the conductor words by itself, `conduct_board.ask_stood`'s.
STOOD = re.compile(r"Dependabot's pull request (\S+) was left to a person two /deps nights running(?:: (.+)|, .+)\. "
                   r"What should be done with it\?")
ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
# A *Resume when* cell: a day it names, which counts while it is ahead; its label's removal and nothing more; and
# something outside the repository that is not there yet, by the first of these the cell names.
RESUME_DAY = re.compile(rf"(?:^|\b(?:before|until|till|after|from|on)\s+){ISO_DATE.pattern}", re.IGNORECASE)
UNLABELLED = re.compile(
    r"(?:the owner (?:removes|lifts|takes off) )?(?:the )?`?paused`? label(?: is (?:removed|lifted|taken off))?\.?"
    r"|[-—]?|none",
    re.IGNORECASE)
OUTSIDE = [(re.compile(pattern, re.IGNORECASE), text) for pattern, text in (
    (r"\b(?:devices?|phones?|simulator|hardware)\b", "ждёт устройства, которого ещё нет"),
    (r"\b(?:domains?|DNS)\b", "ждёт домена, которого ещё нет"),
    (r"\b(?:deployed|deployment|deploys|environment|staging|production)\b", "ждёт развёрнутой среды, которой ещё нет"),
    (r"\bexists?\b", "ждёт того, чего ещё нет"))]
# A *Depends on* cell that waits for its own repository's sync in words, as `after the next harness sync`.
SYNC_WORD = re.compile(
    r"\b(?:after|until|for|on)\s+(?:(?:the|a|next|new|newest|harness)\s+)*sync\b"
    r"(?!-|\.\w|\s+(?:of|in|to)\b)",
    re.IGNORECASE)
# An issue as a sync's hold names it: with its repository, with that one's name alone, or bare.
ISSUE = re.compile(r"([\w./-]*)#(\d+)")
# The rule's reasons in the page's language; one not here is shown as it is.
REASONS = [(re.compile(pattern), text) for pattern, text in (
    (r"depends on open (.+)", "ждёт {}"),
    (r"waits until (.+)", "ждёт до {}"),
    (ON_OWNER, YOURS),
    (r"grouped with (#\d+)", "в одной группе с {}, а та не готова"),
    (r"grouped with a row not filed yet", "в одной группе с задачей, которой ещё нет на GitHub"),
    (r"depends on (\S+), which could not be read: .*", "не видно, закрыта ли {}"),
    (r"depends on (.+), which no issue in the list holds", "ждёт {}, а такой задачи нет"),
    (UNREAD.pattern, "ждёт"),
    (r"depends on an impossible date (.+)", "ждёт невозможной даты {}"),
    (r"model (.+) is not one of .*", "модель {} не из списка"),
    (r"labelled agent-skip", YOURS),
    (r"labelled (.+)", "метка {}"),
    (re.escape(NOT_OWNERS), "заведена не вами"),
    (r"no slot left", "ждёт свободного исполнителя"),
    (RED_HOLD, "main красный, и запускается только его починка"),
    (r"main is green again by .*, and a check had failed: .*", "main снова зелёный; назовите причину и закройте"),
    (UNKNOWN_HOLD, "неизвестно, какие файлы она тронет, поэтому идёт только одна"),
    (f"{READY_ON_RED}, .+", f"{READY}, ждёт {ON_RED}"),
    (r"ready to merge: waits on the runner for PR (#\d+).*", f"{READY}, ждёт раннера для PR {{}}"),
    (r"(\S+) goes next, it is ready to merge", "раньше неё пойдёт {}: её PR готов к слиянию"),
    (r"(\S+) goes next, it yielded its seat", "раньше неё пойдёт {}, уступившая своё место"),
    (r"(\S+) goes next, a rest passed over \d+ times", "раньше неё пойдёт {}, которую уже обходили"),
    (
        r"a low findings batch of (\d+) open items?, held while other work is ready",
        "пунктов мелких замечаний: {}; ждёт, пока есть другая работа"),
    (r"loops: answered (?:once|(\d+) times), still (.+)", "у оркестратора: ответ был, а причина та же: {1}"),
    (r"a low findings batch whose items could not be read: (.+)", "не прочитать пункты мелких замечаний: {}"))]
# How the dispatcher words a night's end. What an executor wrote itself is in none of these.
ENDS = [(re.compile(pattern), text) for pattern, text in (
    (
        r"merge not verified: none of the merges it names is from (.+)",
        "слияние не подтверждено: ни одно из названных не из ветки {}"),
    (r"merge not verified: (#\d+) is not a pull request from (.+)", "слияние не подтверждено: {} не из ветки {}"),
    (r"merge not verified: (#\d+) is (\S+), not MERGED", "слияние не подтверждено: {} не влит, а {}"),
    (r"merge not verified: (.+)", "слияние не подтверждено: {}"),
    (r"the session was refused (.+) and wrote no result", "сессии отказали в {}, и итога она не записала"),
    (r"a second crash: no result; exit (.+)", "сессия второй раз упала без итога, код {}"),
    (r"a second crash: invalid result: (.+); exit (.+)", "сессия второй раз упала, её итог негоден: {}; код {}"),
    (r"a second crash: run ended it: (.+)", "сессия второй раз зависла, и её остановили: {}"),
    (r"it wrote no result, and its last message ends: (.+)", "итога нет, а последнее сообщение кончается так: {}"),
    (r"it wrote (?:no|an invalid) result.* and ended asking the owner to run (.+), which .+", "просит вас запустить {}"),
    (
        r"a second session: it wrote .+ and ended its turn on a verdict line naming (.+)",
        "вторая сессия тоже кончилась просьбой запустить {}"),
    (r"stopped mid-run: (.+)", "остановлена на ходу: {}"),
    (
        r"it yielded its seat (\d+) times in a row and is held again: (.+)",
        "уступала место подряд, раз: {}, и её снова держат: {}"),
    (r"closed unmerged", "PR закрыт без слияния"),
    (r"closed unmerged: (.+)", "PR закрыт без слияния: {}"),
    (r"checks: (.+)", "не прошли проверки: {}"),
    (r"network: (.+)", "GitHub не отвечал: {}"),
    (r"merged with no review round", "влита без ревью"),
    (r"(\S+) merged without saying that a part of it landed", "{} влита, но не сказала, какая часть сделана"),
    (
        r"(\d+) merges of this run left it open, and a night takes at most \d+",
        "слияний за ночь: {}, больше ночь на неё не тратит, а она всё открыта"),
    (
        r"(\d+) parts of this run landed and the last left no less to do than the one before it",
        "частей за ночь: {}, и после последней осталось не меньше, чем до неё"),
    (
        r"the last part of this run to land ticked no item of its checklist",
        "последняя часть за ночь не закрыла ни одного пункта списка"),
    (r"its worktree is gone, so how its executor ended is unknown", "её каталога нет, и чем она кончилась, не видно"),
    (r"its executor ran and left no session record: (.+)", "исполнитель работал, но записи о сессии не оставил: {}"),
    (r"run refused before launch(?:, its marker unwritten)?: (.+)", "запуск отклонён: {}"))]
HANDED_AS = {
    "handed-back": "вернула её вам",
    "stopped": "остановилась",
    "crash-hand-back": "упала",
    PRE_LAUNCH: "не запустила её"}
# How `held_back` names the holder whose *In progress* row carries no group.
UNGROUPED = "an In progress row"


@dataclass
class End:
    """How the newest night that held an issue left it."""
    # Whether its group is in work, by `Runs._in_work`.
    alive: bool
    failed: bool
    # Whether the night gave the row back, so one in progress now was begun again since.
    returned: bool
    reason: str = ""
    labels: str = ""
    log: dict | None = None
    # A status of `HANDED` where it failed.
    how: str = ""
    # What landed of the issue and what is left, where the night landed a part of it.
    part: tuple | None = None
    # Why it keeps the issue for the owner, where the night merged its group and left it open.
    left: str = ""
    # When it ended, the night and the group, the pull request it left open, the command it asks the owner to run, and the
    # issue's *Depends on* as the group was launched, whose words say nothing of what came after.
    at: str | None = None
    group: tuple = ()
    pr: int | None = None
    command: str = ""
    depends: str = ""
    # `group_state.At` of a group whose process is not there.
    absent: dict | None = None


@dataclass
class Asked:
    """What the open conductor run has asked the owner about an issue."""
    # The id and the text of the question that has no answer yet.
    open: tuple | None = None
    # The id of the newest answer, where no night has begun on the issue since, and its text where it holds the row.
    answered: str = ""
    holds: str = ""
    # Whether that answer approved a pull request, which is of the row's whole group.
    merge: bool = False
    # The id of the newest answer where it refused a merge or a script, which frees nothing and leaves the next step to the
    # conductor.
    refused: str = ""


@dataclass
class Need:
    """What a task no night starts waits for a person to say, and since when."""
    # `owner`, `dated`, the owner's too but on a day to come, `conductor`, or `answered`.
    who: str
    what: str = ""
    since: str | None = None
    day: str = ""
    # The id of the open question that asks it.
    question: str = ""
    pr: int | None = None
    command: str = ""
    # What other tasks of the repository that wait for this same decision have in common with it, None where nothing.
    shared: tuple | None = None
    # The dispatcher's words of a hand-back the conductor is to answer, and whether nothing says what is to be decided.
    back: str = ""
    unsaid: bool = False
    # Whether it is work the owner does by hand, and no answer lets a night take it.
    by_hand: bool = False


@dataclass
class Hold:
    """What the open night says keeps a ready row from starting, and the keys of the rows of the groups that hold it."""
    why: str
    by: list = field(default_factory=list)
    # False where it lacks an executor and nothing else.
    waits: bool = True
    # The part of what stands it puts the row in, as `part` takes it.
    kind: str = ""


@dataclass
class Work:
    """What the nights a repository's numbers are counted over did, by issue key: those they `done`, of them those `today`,
    those `running` now, and those merged whose rows still wait to be closed; `syncing` is how many syncs run, and `told` what
    their rows said of them as the nights took them, by key. `own` are those whose closing on GitHub is the nights' work,
    a claimed merge included, and `crews` each group an executor works on now, (its name, its issues), a sync with none."""
    done: frozenset = frozenset()
    today: frozenset = frozenset()
    running: frozenset = frozenset()
    closing: frozenset = frozenset()
    syncing: int = 0
    told: dict = field(default_factory=dict)
    own: frozenset = frozenset()
    crews: list = field(default_factory=list)


@dataclass
class Sync:
    """The newest open harness sync of a repository, a pull request that is in no list and has no issue."""
    number: int
    # The harness commit it brings, as its branch names it, and how many the repository is behind, None where unknown.
    commit: str
    behind: int | None = None
    # How the newest night that held it left it, "" where none did or a closed night left it running.
    status: str = ""
    # The issues its hand-back waits for, none where that is the owner, and whether only a newer sync ends the wait.
    issues: list = field(default_factory=list)
    replaced: bool = False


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
    holds: dict = field(default_factory=dict)
    sync: Sync | None = None
    # Its open Dependabot pull requests, as the page lists them, and why its pull requests cannot be read.
    bumps: list = field(default_factory=list)
    unread: str = ""
    # {issue: Asked}, and the issues whose pull request the owner has approved, by their label on GitHub.
    asked: dict = field(default_factory=dict)
    approved: frozenset = frozenset()
    # Its issues `filed` since midnight, how many were since the conductor's run began, and the numbers of those closed since
    # midnight, as `run_viewer.moved` reads them; None where that is not read.
    today: dict | None = None
    work: Work = field(default_factory=Work)
    # {issue: when the open conductor run saw it turn the owner's}.
    turned: dict = field(default_factory=dict)
    # {issue: its labels on GitHub}, of the open ones.
    labels: dict = field(default_factory=dict)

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
        # GitHub numbers pull requests with the issues, so a row that names the sync waits on it as on an open issue.
        if self.sync:
            self.open.add(self.sync.number)


def group_cell(entry, key, at=LABELS):
    """A cell the issue's row had as the night took it, by default *Labels*, which its *In progress* row no longer holds."""
    rows = entry.get("rows")
    for line in rows if isinstance(rows, list) else ():
        try:
            row = _row("Remaining", line)
        except (Refusal, AttributeError):
            continue
        if row.key == key:
            return row.cells[at]
    return ""


def graded(labels):
    """The severity and the kind these labels give an issue: "" where none of them is one, None where `labels` is None,
    which is an issue whose labels nobody has read."""
    if labels is None:
        return {"severity": None, "kind": None}
    words = {label.strip().casefold() for label in labels}
    return {name: next((each for each in known if each in words), "") for name, known in (
        ("severity", SEVERITIES),
        ("kind", KINDS))}


def titled(cell):
    """The title a row's *Task* cell holds, without the paths the board ends it on, which are the group's claim."""
    return NEEDS.sub("", cell).replace("\\|", "|")


def told(entry):
    """{key: its title, severity and kind} of a group's issues, by the rows the night took."""
    found, rows = {}, entry.get("rows")
    for line in rows if isinstance(rows, list) else ():
        try:
            row = _row("Remaining", line)
        except (Refusal, AttributeError):
            continue
        found[row.key] = {"title": titled(row.cells[TASK_AT["Remaining"]]), **graded(row.cells[LABELS].split(","))}
    return found


def russian(why, table=REASONS, lead=""):
    found = ((pattern.fullmatch(why), text) for pattern, text in table)
    return next((text.format(*match.groups()) for match, text in found if match), why and lead + why)


def _day(found, today):
    year, month, day = found.groups()
    return f"{day}.{month}" + (f".{year}" if int(year) != today.year else "")


def paused_for(cell, today):
    """Why a task is paused, in short and in the page's words, by its *Resume when* cell."""
    # A day behind is one a decision was taken on, or a term that has run out and holds nothing.
    if found := next((each for each in RESUME_DAY.finditer(cell) if "-".join(each.groups()) > today.isoformat()), None):
        return f"отложена до {_day(found, today)}"
    if UNLABELLED.fullmatch(cell.strip()):
        return "отложена вами, срока нет"
    return next((text for pattern, text in OUTSIDE if pattern.search(cell)), "отложена до условия")


def waits_for(why, cell, today):
    """What holds a row by its own *Depends on*, in the page's words, and the reason the cell gives, as written."""
    said = ISO_DATE.sub(lambda found: _day(found, today), russian(why)) if why.startswith("waits until ") else russian(why)
    reason = cell.strip() if UNREAD.fullmatch(why) else depends_reason(cell)
    return f"{said}: {reason}" if reason else said


def ended(reason):
    return russian(reason, ENDS, "ночь записала: ")


def last(end, failed):
    """How the newest night left a task whose state does not say it; with `failed` false, only what landed of it."""
    said = ["часть сделана: {}; осталось: {}".format(*end.part)] if end.part else []
    if failed and end.failed:
        said.append(": ".join(filter(None, (HANDED_AS.get(end.how, end.how), ended(end.reason)))))
    return f"Последняя ночь: {'; '.join(said)}" if said else ""


def plural(number, one, few, many):
    if number % 10 not in (1, 2, 3, 4) or number % 100 in (11, 12, 13, 14):
        return f"{number} {many}"
    return f"{number} {one if number % 10 == 1 else few}"


def strings(value):
    return [each for each in value if isinstance(each, str)] if isinstance(value, list) else []


def held_for(why):
    """The Hold of a group nothing named holds, by the dispatcher's own reason."""
    return Hold(
        russian(why),
        waits=why != "no slot left",
        kind="conductor" if why.startswith(LOOPS) else "main" if why.startswith(READY_ON_RED) else HELD_FOR.get(why, ""))


def on_runner(waits):
    """What a recorded wait on the runner waits for, its pull request and any cause named, or None for another wait."""
    runner = _runner_of(waits)
    cause = runner and runner.get("issue")
    return runner and f"раннера для PR #{runner['pr']}" + (f", причина — #{cause}" if cause else "")


def on_nobody(waits):
    """What a recorded wait that is on no other group's files waits for, the runner, a red `main` or GitHub, else None."""
    waits = waits if isinstance(waits, dict) else {}
    red = ON_RED if isinstance(waits.get("red"), list) and waits["red"] else None
    return on_runner(waits) or red or ("связи с GitHub" if waits.get("network") is True else None)


def reviewed(entry):
    """Whether a group's record names a pull request whose review has ended."""
    read = entry.get("reviewed")
    return isinstance(read, dict) and isinstance(read.get("pr"), int)


def seat_wait(entry):
    """(When the launch a group's record tells of was made, how the page says what it has waited for since, or "", where
    that is no other group's files)."""
    sent = _yield_of(entry)
    awaited = on_nobody(sent["waits"]) if sent else None
    said = f"{f'{READY}, ' if reviewed(sent) else ''}ждёт {awaited}" if awaited else ""
    return str((sent or entry).get("launched") or ""), said


def holds(tasks, state, text, runner, claim=group_claim):
    """{row key: Hold} of the *Remaining* rows, from the open night's `state` and `text`, its copy of an issue's text by
    number. The last `wake` judged every ready group, by the run's mode, so a conflicts cell counts only where it
    held the group back, and then with no file to name; a group that ended since then holds nothing either. `runner` is
    the `seat_wait` of each row key's last launch in any night, as such a wait outlives the night it began in. `claim`
    is `group_claim`, by the repository's own checkout."""
    entries, back = (state.get(key) if isinstance(state.get(key), dict) else {} for key in ("groups", "held_back"))
    entries = {gid: entry for gid, entry in entries.items() if isinstance(entry, dict)}
    progress, waiting, found = {}, {}, {}
    for row in tasks.in_progress:
        progress.setdefault(row.group or UNGROUPED, []).append(row.key)
    for row in tasks.remaining:
        waiting.setdefault(row.group, []).append(row)
    # A group's id may be an earlier session's too, and this night's record of it says whether it still runs.
    active = {gid: keys for gid, keys in progress.items() if gid not in entries or entries[gid].get("status") in ACTIVE}
    for gid, rows in waiting.items():
        why, entry = str(back.get(gid) or ""), entries.get(gid, {})
        yielded = "yielded" in (entry.get("status"), entry.get("closed_from")) and isinstance(entry.get("waits"), dict)
        waits = entry["waits"] if yielded else {}
        over = why.removeprefix("overlaps ").split(", ") if why.startswith("overlaps ") else []
        holders, paths = strings(waits.get("holders")), frozenset(strings(waits.get("paths")))
        by = [each for each in dict.fromkeys(holders + over) if each in active]
        if by:
            texts = {row.number: text(row.number) for row in rows if row.number is not None}
            own = claim(Group(gid, rows[0].wave, tuple(rows), ""), texts).paths
            # What a holder's branch changed since its launch is not in the state, so the count is the least there is.
            theirs = [path for each in by for path in strings(entries.get(each, {}).get("launch_paths"))]
            shared = {path for path in own if any(_touch(path, other) for other in theirs)}
            # The executor named these against all its holders together, so they count while all of them hold.
            shared |= paths if set(holders) <= set(by) else set()
            names = ", ".join("задача без группы" if each == UNGROUPED else each for each in by)
            count = f": {plural(len(shared), 'общий файл', 'общих файла', 'общих файлов')} или больше" if shared else ""
            hold = Hold(
                f"{'держит' if len(by) == 1 else 'держат'} {names}{count}",
                [k for each in by for k in active[each]],
                kind="files")
        elif why and not over:
            hold = held_for(why)
        # `wake` gives a group whose wait is over a reason of its own. With none the wait stands, or the last `wake` ended
        # before it judged any group, and then the record is all there is to go by.
        elif not why and (awaited := max((runner[row.key] for row in rows if row.key in runner), default=("", ""))[1]):
            hold = Hold(awaited, kind="main" if awaited.endswith(ON_RED) else "")
        else:
            continue
        found.update((row.key, hold) for row in rows)
    return found


def _foreign(repos, slug, number):
    other = repos.get(slug.casefold())
    if other is None or other.tasks is None:
        return "its list is not read"
    # An issue filed after everything read there may be open.
    return "OPEN" if number in other.open else "CLOSED" if number <= other.newest else "not read yet"


def _answer(repo, row):
    """What the page says of the answer that settles a row's `OWNER`, or "": the mark stays until a night takes it off."""
    asked = repo.asked.get(row.number, Asked())
    # No answer frees an issue labelled `agent-skip`, and a label newer than the row is in the survey alone.
    if asked.open or not OWNER.search(row.cells[DEPENDS]) \
            or repo.said.get(row.number, {}).get("why") == f"labelled {OWNERS_LABEL}":
        return ""
    if asked.answered:
        return f"ответ получен ({asked.answered})"
    # One approval sends the whole group to its merge, whichever of its issues carries it.
    group = [mate.number for mate in repo.tasks.remaining if mate.group == row.group]
    given = next((each.answered for each in map(repo.asked.get, group) if each and each.merge and not each.open), "")
    return f"ответ получен ({given})" if given else "слияние одобрено" if repo.approved & {*group} else ""


def _strange(repo, number):
    """Whether the repository's owner did not open the issue, by the survey."""
    return is_stranger(repo.said.get(number, {}))


def _settled(repo, number):
    """What the page says of the answer that settles an issue of a stranger's, or "": `Runs._strangers` leaves it one only
    until something new happens there."""
    asked = repo.asked.get(number, Asked())
    return f"ответ получен ({asked.answered})" if asked.answered and not asked.open and _strange(repo, number) else ""


def _judged(repo, repos, today):
    """({row key: (class, why)} of the *Remaining* rows, by the rules a night launches by; {row key: (`_answer`,
    *Depends on* without its `OWNER`)} of those the owner has answered, which are judged by the rest of the cell)."""
    remaining = repo.tasks.remaining
    known = None
    if repo.seen:
        later = {number for row in remaining for _, number in _refs(row.cells[DEPENDS], repo.key) if number > repo.newest}
        known = repo.seen | repo.open | later
    open_set = OpenIssues(repo.open, known=known, foreign=lambda slug, number: _foreign(repos, slug, number))
    owned = {number for number in repo.open if not _strange(repo, number)}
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
    # A row beside an answered one still waits for it, so only the answered are judged by each other's answers.
    lifted, answers = dict(judged), {}
    for row in remaining:
        settled = judged.get(row.number) == ("owner", NOT_OWNERS) and _settled(repo, row.number)
        if said := settled or judged.get(row.number) == ("owner", ON_OWNER) and _answer(repo, row):
            cell = _without_sent_back(_without_owner(row.cells[DEPENDS]))
            labels = tuple(label.strip().casefold() for label in row.cells[LABELS].split(","))
            found = _class(row, Issue(row.number, "", True, labels), owned, open_set, today, {row.key: cell})
            said_of = repo.said.get(row.number, {})
            if repo.fresh and said_of.get("class") in ("paused", "tracking"):
                found = said_of["class"], str(said_of.get("why") or "")
            if settled and found[0] == "owner":
                found = "answered", f"{said}; {NOT_TAKEN}"
            # `question` in its labels holds it whatever was answered.
            if found[0] != "owner":
                lifted[row.number], answers[row.key] = found, (said, cell)
    result = {}
    for row in remaining:
        if row.key in answers:
            kind, why = lifted[row.number]
            if holds := repo.asked.get(row.number, Asked()).holds:
                kind, why = "answered", f"{answers[row.key][0]}, задача отложена: {holds}"
            elif kind == "ready":
                kind, why = _group_class(row, remaining, lifted)
            if kind == "ready":
                kind, why = "answered", f"{answers[row.key][0]}, возьмёт следующая ночь"
            result[row.key] = kind, why
        elif row.number is None:
            result[row.key] = "owner", "ещё не заведена на GitHub"
        elif judged[row.number][0] == "ready":
            result[row.key] = _group_class(row, remaining, judged)
        else:
            result[row.key] = judged[row.number]
    return result, answers


def _state(section, title, end, kind, depends=""):
    if end and end.alive:
        return "work"
    if RED.fullmatch(title):
        return "error"
    if section in ("Paused", "Tracking"):
        return section.casefold()
    # A failure gives its row back marked `OWNER`, so one without the mark has been answered or placed anew since.
    if end and end.failed and not (section == "In progress" and end.returned
                                   or section == "Remaining" and not OWNER.search(depends)):
        return "error"
    return "work" if section == "In progress" else STATES[kind]


def part(state, kind="", said=None):
    """Whether a task is `ready` or which part of what stands it is, for the graph, the journal and `status` alike: by
    its state and, where it waits, by the class it was judged. One paused until a day to come waits for a date, by what
    the survey `said` of its issue. None for one in work or tracked."""
    if state == "paused" and said and put_to_a_day(said):
        return "date"
    return WAITING.get(kind, "tasks") if state == "waits" else PARTS.get(state)


def _yours(repo, number, end, state, why):
    """(`why` with what the owner is waited on for, where it does not say it itself: the open question, else why the
    newest night left the task with them; whether that is how the night ended, which the card says on its own line)."""
    asked = repo.asked.get(number, Asked()).open
    if state not in ("owner", "error") or why not in (YOURS, "метка question"):
        return why, False
    if asked:
        return f"{why}: {asked[0]}: {asked[1]}", False
    # An error's card gives its reason apart.
    if state == "error" or not end or not (end.left or end.failed and end.reason):
        return why, False
    return f"{why}: {ended(end.left or end.reason)}", not end.left


def _need(repo, row_number, end, state, why, words, depends, today, group=None):
    """What the owner or the conductor is to say of a task that waits for a person, or None where it waits for none: what
    an open question asks, which stands for the decision the task would wait for without it."""
    need = _said_need(repo, row_number, end, state, why, words, depends, today, group)
    if asked := repo.asked.get(row_number, Asked()).open:
        return Need(
            "owner",
            question=asked[0],
            shared=need and need.shared or (end.group if end and end.failed else None))
    return need


def _said_need(repo, row_number, end, state, why, words, depends, today, group):
    """`_need` of a task, whatever question is open about it. The
    mark `OWNER` says who holds a row and not what for, so only its cell, a question, a hand-back or a label that asks by
    itself makes the task the owner's."""
    asked, survey = repo.asked.get(row_number, Asked()), repo.said.get(row_number, {}).get("why")
    if state not in ("owner", "error"):
        return None
    left = end if end and (end.failed or end.left) else None
    since = left.at if left else repo.turned.get(row_number)
    if row_number is None:
        return Need("conductor", why)
    if asked.refused:
        return Need("conductor", f"вы ответили «нет» ({asked.refused}), и дальше решает он", since)
    label = next((name for name in OWNERS_LABELS if name in words or f"labelled {name}" in (why, survey)), None)
    by_hand = OWNERS_LABEL in words or f"labelled {OWNERS_LABEL}" in (why, survey)
    # No answer frees a labelled one, so no night takes it.
    if state == "error" and (settled := _settled(repo, row_number)):
        return Need("answered", f"{settled}; {NOT_TAKEN}")
    if asked.answered and state == "error" and not label:
        return Need("answered", f"ответ получен ({asked.answered}), возьмёт следующая ночь")
    if str(survey).startswith(GREEN_AGAIN):
        return Need("owner", russian(survey), repo.turned.get(row_number))
    # Beside no mark the words say why the row waits, and not what is to be decided.
    days, said = owners_days(depends), owners_words(depends) if OWNER.search(depends) else ""
    if left and said == owners_words(left.depends):
        said = ""
    if days and days[-1] > today:
        return Need("dated", said, day=days[-1].isoformat())
    if said:
        return Need(
            "owner",
            said,
            days[-1].isoformat() if days else repo.turned.get(row_number) or since,
            shared=(group, said) if group else None,
            by_hand=by_hand)
    reason = (left.left or left.reason) if left else ""
    if reason and not CONDUCTORS.fullmatch(reason):
        how = "оставила её вам" if left.left else HANDED_AS.get(left.how, left.how)
        return Need(
            "owner",
            f"Ночь {how}: {russian(reason, ENDS)}",
            since,
            pr=left.pr,
            command=left.command,
            shared=None if left.left else left.group,
            by_hand=by_hand)
    if label:
        return Need("owner", OWNERS_LABELS[label], repo.turned.get(row_number), by_hand=by_hand)
    if NOT_OWNERS in (why, survey):
        # Asked again, it waits since what is new there.
        return Need("owner", TAKE_IT, repo.said.get(row_number, {}).get("news") or repo.turned.get(row_number))
    if reason:
        return Need("conductor", ended(reason), since, back=reason)
    # A red `main` nobody marked is a night's to mend.
    return Need("conductor", UNSAID, since, unsaid=True) if state == "owner" or OWNER.search(depends) else None


def _placed_by(need, state, kind, why, today):
    """(state, class, why) of a task as `need` places it."""
    if need and need.question and state in ("ready", "waits"):
        # Whatever a night would make of it, the conductor has asked the owner first.
        return "owner", "owner", YOURS
    if need is None or need.who == "owner":
        return state, kind, why
    if need.who == "dated":
        return "waits", "dated", f"{YOURS} {ISO_DATE.sub(lambda found: _day(found, today), need.day)}" + (
            f": {need.what}" if need.what else "")
    return "waits", need.who, need.what if need.who == "answered" else f"{AT_CONDUCTOR}: {need.what}"


def _id(repo, key):
    return f"{repo.name}{key if key.startswith('#') else f' {key}'}"


def _node(repo, key, number, title, state, why, **more):
    end = repo.ends.get(key)
    why, told = _yours(repo, number, end, state, russian(why))
    return {
        "id": _id(repo, key),
        "repo": repo.name,
        "number": number,
        "title": title,
        "state": state,
        "part": part(state),
        "why": why,
        "reason": ended(end.reason) if end and state == "error" else "",
        "last": last(end, state != "error" and not told) if end and state != "work" else "",
        "new": end is None and state not in ("work", "paused", "tracking"),
        "url": f"https://github.com/{repo.slug}/issues/{number}" if repo.slug and number else None,
        "log": end.log if end and state == "work" else None,
        "at": end.absent if end and state == "work" else None,
        **graded(repo.labels.get(number)),
        "group": None,
        "waits": [],
        "held": [],
        "need": None,
        **more}


def _of_owner(need, found):
    """The part of what stands that `found` is, or the owner's where they are asked about it whatever else holds it."""
    return "owner" if need and need.who == "owner" and found else found


def _late(since, now):
    """How many minutes since `since`, None where it is not known."""
    at = _time(since)
    return None if at is None else int((now - at).total_seconds() // 60)


def _time(text):
    try:
        found = datetime.fromisoformat(text)
        # Windows knows no local time of a day before 1970.
        return found if found.tzinfo else found.astimezone()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _sync_state(repo, repos):
    """(state, why, the tasks it waits on) of the repository's sync."""
    sync, end = repo.sync, repo.ends.get(f"#{repo.sync.number}")
    if end and end.alive or sync.status in (*ACTIVE, "merged-claimed"):
        return "work", "", []
    asked = repo.asked.get(sync.number, Asked())
    if sync.status in HANDED and asked.open:
        return "owner", f"{YOURS}: {asked.open[0]}: {asked.open[1]}", []
    if sync.status == "handed-back" and (sync.issues or sync.replaced):
        named = {each.name.casefold(): each.key for each in repos.values()}
        waits, still = [], []
        for issue in sync.issues:
            place, number = ISSUE.fullmatch(issue).groups()
            slug = named.get(place.casefold(), place.casefold()) if place else repo.key
            state = _foreign(repos, slug, int(number))
            if state != "CLOSED":
                still.append(issue.rpartition("/")[2])
            if state == "OPEN":
                waits.append(f"{repos[slug].name}#{number}")
        if still:
            return "waits", f"ждёт {', '.join(still)}", sorted(waits)
        if sync.replaced:
            return "waits", "ждёт следующей синхронизации: исправление принесёт только она", []
    elif sync.status == PRE_LAUNCH:
        return "error", "", []
    elif sync.status in HANDED and asked.answered:
        return "waits", f"ответ получен ({asked.answered})", []
    elif sync.status in HANDED:
        return "waits", f"{AT_CONDUCTOR}: {ended(end.reason) if end else ''}", []
    return "ready", "ждёт свободного исполнителя", []


def _sync_node(repo, repos):
    sync, key = repo.sync, f"#{repo.sync.number}"
    end = repo.ends.get(key)
    state, why, waits = _sync_state(repo, repos)
    late = plural(sync.behind, "коммит", "коммита", "коммитов") if sync.behind else ""
    need = Need("owner", question=repo.asked[sync.number].open[0]) if state == "owner" else None
    if end and why.startswith(AT_CONDUCTOR):
        need = Need("conductor", since=end.at, back=end.reason or sync.status)
    behind = f"; репозиторий отстаёт на {late} в payload, считая от последнего git fetch" if late else ""
    return _node(
        repo,
        key,
        sync.number,
        f"синхронизация harness {sync.commit}",
        state,
        why,
        waits=waits,
        sync=True,
        need=need,
        part=need and need.who,
        **({"last": ""} if need else {}),
        note=f"Приносит коммит harness {sync.commit}{behind}",
        url=f"https://github.com/{repo.slug}/pull/{sync.number}",
        log=repo.ends[key].log if key in repo.ends else None)


def _kept_back(repo, key, title, hold, waiting, red):
    """The class and the reason of a row its list calls ready and a night with a seat free would not start, or would
    start only alone, its paths being unknown; or None."""
    if key in waiting:
        return "unplaced", NOT_PLACED
    if hold and hold.waits:
        return hold.kind, hold.why
    return ("main", russian(RED_HOLD)) if red and not RED.fullmatch(title) else None


def _says_red(repo, number, title):
    """Whether a task says its repository's `main` is red. A row whose issue the survey found closed stays in the list
    until a night's reconcile, and says nothing."""
    return bool(RED.fullmatch(title)) and (number in repo.said or number not in repo.seen)


def _nodes(repo, repos, today):
    judged, answers = _judged(repo, repos, today) if repo.tasks else ({}, {})
    waiting = {row.key for row in unplaced(repo.tasks)} if repo.tasks else set()
    said_red = [_says_red(repo, number, title) for number, title in (
        *((row.number, titled(row.cells[TASK_AT[row.section]])) for row in repo.rows),
        *((issue["number"], str(issue.get("title") or "")) for issue in repo.outside)) if RED.fullmatch(title)]
    red = any(said_red)
    for row in repo.rows:
        end = repo.ends.get(row.key)
        title = titled(row.cells[TASK_AT[row.section]])
        (kind, why), more = judged.get(row.key, ("ready", "")), {}
        if row.section == "Paused":
            cause, resume = (cell.replace("\\|", "|") for cell in row.cells[3:5])
            why, more = paused_for(resume, today), {"cause": cause, "resume": resume}
        labels = row.cells[2] if row.section == "Paused" else row.cells[LABELS] if len(row.cells) > LABELS + 1 else (
            end.labels if end else "")
        words = {label.strip().casefold() for label in labels.split(",")}
        depends = row.cells[DEPENDS] if row.section in ("Remaining", "Tracking") else ""
        answer, depends = answers.get(row.key, ("", depends))
        waits = sorted(f"{repos[slug].name}#{number}" for slug, number in _refs(depends, repo.key)
                       if slug in repos and number in repos[slug].open)
        state, held = _state(row.section, title, end, kind, depends), []
        if why == "grouped with a row not filed yet":
            state = "waits"
        group = row.group if row.group not in ("", "—", "-") else None
        need = _need(repo, row.number, end, state, why, words, depends, today, group)
        if repo.sync and state != "ready" and SYNC_WORD.search(depends):
            waits = sorted({*waits, _id(repo, f"#{repo.sync.number}")})
        if row.section == "Remaining" and OWN_WAIT.fullmatch(why):
            why = waits_for(why, depends.replace("\\|", "|"), today)
        if answer and kind != "answered":
            why = f"{russian(why)}; {answer}"
        hold = repo.holds.get(row.key)
        # The night's last wake held it for a red issue that is closed since. One no list names yet may be newer than both.
        if hold and hold.kind == "main" and said_red and not red:
            hold = None
        if state == "ready" and hold:
            why, held = hold.why, sorted(_id(repo, key) for key in hold.by)
        if state == "ready" and (back := _kept_back(repo, row.key, title, hold, waiting, red)):
            state, (kind, why) = "waits", back
        if state == "paused" and not more:
            why = paused_for("", today)
        state, kind, why = _placed_by(need, state, kind, why, today)
        if need and need.who != "owner":
            # Its own line says it all.
            more["last"] = last(end, False) if end else ""
        yield _node(
            repo,
            row.key,
            row.number,
            title,
            state,
            why,
            waits=waits,
            held=held,
            need=need,
            part=_of_owner(need, part(state, kind, repo.said.get(row.number))),
            **graded(repo.labels.get(row.number, labels.split(",") if labels else None)),
            group=group,
            **more)
    for issue in repo.outside:
        title, key = str(issue.get("title") or ""), f"#{issue['number']}"
        state, kind, why = _state("", title, repo.ends.get(key), issue["class"]), "", str(issue.get("why") or "")
        if state == "ready":
            state, kind, why = "waits", "unplaced", NOT_PLACED
        elif state == "owner" and (settled := _settled(repo, issue["number"])):
            state, kind, why = "waits", "answered", f"{settled}; {NOT_TAKEN}"
        need = _need(repo, issue["number"], repo.ends.get(key), state, why, (), "", today)
        if state == "paused":
            why = paused_for("", today)
        state, kind, why = _placed_by(need, state, kind, why, today)
        yield _node(
            repo,
            key,
            issue["number"],
            title,
            state,
            why,
            need=need,
            part=_of_owner(need, part(state, kind, issue)),
            outside=True)
    if repo.sync:
        yield _sync_node(repo, repos)


def _ids(name, keys):
    return [f"{name}{key if key.startswith('#') else f' {key}'}" for key in sorted(
        keys,
        key=lambda key: (len(key), key))]


def summary(name, tasks, work, read=True, gone=None):
    """The numbers of one repository, wherever they are shown: `ready`, what a night with a seat free could start now;
    `running`, with its `agents`, a sync's too, and the `crews` of several tasks; `standing`, every other open task, by
    `parts`, the most first; `done`, with those of it `done_today` and how many `others` closed of the issues `gone` today.
    `tracking` is in none of them. `able`, `busy`, `parts` and `past` hold the ids of the tasks that are ready, in work,
    standing and done. What is not known, by a list not `read` or no `gone`, is None."""
    beside = {
        "others": None if gone is None else len({f"#{number}" for number in gone} - work.own),
        "agents": len(work.crews),
        "crews": [{"repo": name, "group": group, "tasks": _ids(name, keys)} for group, keys in work.crews if len(keys) > 1]}
    if not read:
        return {
            **beside,
            "ready": None,
            "running": len(work.running),
            "standing": None,
            "done": len(work.done - work.running),
            "done_today": len(work.today - work.running),
            "tracking": None,
            "able": [],
            "parts": {},
            "busy": _ids(name, work.running),
            "past": _ids(name, work.done - work.running)}
    # A merged group's rows stay in *In progress* until the dispatcher closes it, and it is done by then.
    still = [node for node in tasks if node["state"] != "work" or f"#{node['number']}" not in work.closing]
    listed, parts = {f"#{node['number']}" for node in still}, {}
    for node in still:
        if node["part"]:
            parts.setdefault(node["part"], []).append(node["id"])
    able = parts.pop("ready", [])
    # An issue that is listed again was left open by its group's merge.
    done, by_state = work.done - work.running - listed, Counter(node["state"] for node in still)
    return {
        **beside,
        "ready": len(able),
        "running": by_state["work"] + len(work.running - listed),
        "standing": sum(map(len, parts.values())),
        "done": len(done),
        "done_today": len(done & work.today),
        "tracking": by_state["tracking"],
        "able": able,
        "parts": _most_first(parts),
        "busy": [node["id"] for node in still if node["state"] == "work"] + _ids(name, work.running - listed),
        "past": _ids(name, done)}


def _most_first(parts):
    return dict(sorted(parts.items(), key=lambda each: -len(each[1])))


def total(summaries):
    """`summary` of several repositories together; a number is None where none of them has it."""
    parts = {}
    for name, ids in (each for one in summaries for each in one["parts"].items()):
        parts[name] = parts.get(name, []) + ids
    numbers = {key: [one[key] for one in summaries if one[key] is not None]
               for key in ("ready", "running", "standing", "done", "done_today", "others", "agents", "tracking")}
    return {
        **{key: sum(found) if found else None for key, found in numbers.items()},
        **{key: [each for one in summaries for each in one[key]] for key in ("able", "busy", "past", "crews")},
        "parts": _most_first(parts)}


def levels(start, following):
    """{task: its steps from `start`}, the fewest where several paths lead to it, and by id within a step. `start` is in it only on a ring."""
    found, edge, step = {}, {start}, 0
    while edge:
        step += 1
        edge = {after for each in edge for after in following.get(each, ())} - found.keys()
        found.update(dict.fromkeys(sorted(edge), step))
    return found


def waited(ids, nodes):
    """{"near": the open tasks that wait for one of `ids` directly, "all": how many wait for one at any step}, by the
    `behind` of the nodes, and of several `ids` "each": {task: how many wait for it directly}. A task is counted once
    however many ways lead to it, never one of `ids`, and no sync is."""
    steps, direct = {}, Counter()
    for each in ids:
        for task, step in nodes.get(each, {"behind": {}})["behind"].items():
            if task not in ids and not nodes[task].get("sync"):
                steps[task] = min(step, steps.get(task, step))
                direct[each] += step == 1
    # A row not filed yet has no number.
    near = sorted(
        (nodes[task] for task, step in steps.items() if step == 1),
        key=lambda node: (node["repo"], node["number"] or float("inf"), node["id"]))
    return {
        "near": [{key: node[key] for key in ("id", "title", "url")} for node in near],
        "all": len(steps),
        **({"each": {each: direct[each] for each in ids}} if len(ids) > 1 else {})}


def on_hold(filed):
    """Whether an issue filed today is paused by its label, which a closed one may still have."""
    return not filed["closed"] and "paused" in {label.strip().casefold() for label in filed["labels"]}


def _told(repo):
    """{id: what the page says of it} of the tasks the nights did or have in work and of the issues filed today, which may
    be in no list any more."""
    now = {f"#{number}": graded(labels) for number, labels in repo.labels.items()}
    rows = {key: about | now.get(key, {}) for key, about in repo.work.told.items()}
    link = lambda key: f"https://github.com/{repo.slug}/issues/{key[1:]}" if repo.slug else None
    filed = {f"#{each['number']}": {
        "title": each["title"],
        **graded(each["labels"]),
        "why": "закрыта" if each["closed"] else
        "на паузе" if on_hold(each) else ""} for each in (repo.today or {}).get("filed", ())}
    return {f"{repo.name}{key}": {**about, "url": link(key)} for key, about in (
        *filed.items(),
        *((key, {**rows[key], "why": ""}) for key in repo.work.done | repo.work.running
          if key.startswith("#") and key in rows))}


def reds(repo, tasks):
    """The tasks among `tasks`, the repository's, that say its `main` is red, each with how many are held for it.
    A row the open night held for it may overlap a running group too: the night records the red alone."""
    ready = sum(node["part"] == "main" for node in tasks)
    return [{**{key: node[key] for key in ("id", "title", "url")}, "ready": ready} for node in tasks
            if _says_red(repo, node["number"], node["title"])]


def _decided_once(own):
    """Let one task of those one decision settles stand for the rest of them: the one a question names, else the first."""
    groups = {}
    for node in own:
        if (need := node.get("need")) and need.who == "owner" and need.shared:
            groups.setdefault(need.shared, []).append(node)
    for mates in groups.values():
        lead = min(mates, key=lambda node: (not node["need"].question, node["number"]))
        for node in mates:
            if node is not lead and not node["need"].question:
                node.update(
                    state="waits",
                    part="tasks",
                    need=None,
                    reason="",
                    last="",
                    mate=lead["id"],
                    why=f"ждёт того же решения, что и #{lead['number']}")


def _question(asked):
    """What an open question asks, in the page's words, one line."""
    text = " ".join(str(asked["text"]).split())
    if stood := STOOD.fullmatch(text):
        text = f"Решить, что делать с PR {stood[1]} от Dependabot" + (f": {stood[2]}" if stood[2] else "")
    return {"merge": f"Одобрить слияние PR #{asked['pr']}: {text}", "script": f"Разрешить запуск скрипта: {text}"}.get(
        asked["kind"],
        text)


def yours(repos, nodes, questions, now):
    """What waits for the owner, an item for each thing to decide however many places know of it: {"now": what does today,
    by what it holds and then the oldest first, "dated": what waits for a day agreed with them, "conductor": the
    hand-backs the conductor is to answer, "unsaid": the rows marked `OWNER` that do not say what for}. The page, the graph
    and `conduct_board.py status` take the list and its length from here."""
    labels = {repo.name: repo.labels for repo in repos}
    slugs, places = {repo.name: repo.slug for repo in repos}, {node["id"]: node for node in nodes}
    found, mates = {"now": [], "dated": [], "conductor": [], "unsaid": []}, {}
    for node in nodes:
        mates.setdefault(node.pop("mate", None), []).append(node)

    def item(key, node, need):
        asked = questions.get(need.question, {})
        repo = node["repo"] if node else asked.get("repo")
        group = [node, *mates.get(node["id"], [])] if node else []
        held = {each for one in group for each in (one["id"], *one["behind"])} - {key}
        pr, slug = asked.get("pr") or need.pr, slugs.get(repo)
        about = [one for one in group if not one.get("sync")] if group else [
            {"id": f"{repo}#{asked['issue']}", **graded(labels.get(repo, {}).get(asked["issue"]))}] if asked.get("issue") else []
        return {
            "id": key,
            "repo": repo or "",
            "title": node["title"] if node else "",
            "what": _question(asked) if asked else need.what,
            "question": need.question,
            "since": asked.get("since") or need.since,
            "day": need.day,
            "tasks": [{key: one[key] for key in ("id", "severity", "kind")} for one in about],
            "by_hand": need.by_hand,
            "holds": len(held),
            "held": sorted(held),
            "steps": asked.get("steps", 0),
            "command": asked.get("command") or need.command,
            "url": node["url"] if node else slug and asked.get("issue") and f"https://github.com/{slug}/issues/{asked['issue']}",
            "pr": {"number": pr, "url": f"https://github.com/{slug}/pull/{pr}"} if pr and slug else None}
    for node in nodes:
        need = node.pop("need", None)
        if need is None:
            continue
        if need.who in ("owner", "dated"):
            found["now" if need.who == "owner" else "dated"].append(item(node["id"], node, need))
        elif need.who == "conductor":
            minutes = _late(need.since, now)
            node.update(since=need.since, late=minutes is not None and minutes >= LATE.total_seconds() / 60)
            if need.back:
                found["conductor"].append({
                    "repo": node["repo"],
                    "number": node["number"],
                    "why": need.back,
                    "minutes": minutes,
                    "late": node["late"]})
            elif need.unsaid:
                found["unsaid"].append(node["id"])
    # A question about no issue, about one no list holds, or a second one about the same issue is a thing of its own.
    told = {each["question"] for each in found["now"]}
    for qid in questions.keys() - told:
        about = f"{questions[qid]['repo']}#{questions[qid]['issue']}"
        found["now"].append({
            **item(about if about in places else qid, places.get(about), Need("owner", question=qid)),
            "id": qid})
    last_of_all = datetime.max.replace(tzinfo=timezone.utc)
    found["now"].sort(key=lambda each: (-each["holds"], -each["steps"], _time(each["since"]) or last_of_all, each["id"]))
    found["dated"].sort(key=lambda each: (each["day"], -each["holds"], each["id"]))
    return found


def build(repos, today, questions=None):
    """{"repos", "nodes", "yours"}: a repository's `counts` are of its tasks by state and its `summary` the numbers of them, and an
    open sync is no task, so it is in neither and in `syncs`. A node's `level` is its height, one under the lowest task it waits on, and `ahead` and
    `behind` are the steps to each task it waits on and to each that waits on it, which `waited` counts. `held`, the tasks of the groups that
    hold it, is in none of these: that ends with the group, and is no dependency."""
    by_key = {repo.key: repo for repo in repos}
    nodes = [node for repo in repos for node in _nodes(repo, by_key, today)]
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
            (level[other] + 1 for other in node["waits"] if other not in node["behind"]),
            default=0)
    for node in nodes:
        node["ahead"].pop(node["id"], None)
        node["behind"].pop(node["id"], None)
    known = {node["id"]: node for node in nodes}
    for node in nodes:
        node["waited"] = waited([node["id"]], known)
    for repo in repos:
        _decided_once([node for node in nodes if node["repo"] == repo.name])
    waiting, shown = yours(repos, nodes, questions or {}, datetime.now(timezone.utc)), []
    for repo in repos:
        own = [node for node in nodes if node["repo"] == repo.name]
        tasks = [node for node in own if not node.get("sync")]
        shown.append({
            "name": repo.name,
            "error": None if repo.tasks else "список задач не читается",
            "read": repo.survey.get("read"),
            "new": sum(node["new"] for node in own),
            "counts": Counter(node["state"] for node in tasks),
            "syncs": len(own) - len(tasks),
            "summary": summary(repo.name, tasks, repo.work, repo.tasks is not None, repo.today and repo.today["gone"]),
            "told": _told(repo),
            "labelled": {f"{repo.name}#{number}": graded(labels) for number, labels in repo.labels.items()},
            "red": reds(repo, tasks),
            "today": repo.today,
            "syncing": repo.work.syncing,
            "bumps": repo.bumps,
            "unread": repo.unread})
    return {"repos": shown, "nodes": nodes, "yours": waiting}
