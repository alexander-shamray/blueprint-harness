"""The task list as /dispatch reads and writes it, and the one command line of /dispatch's helpers.

`board`, `tasks move|done|back|place|split` and a day session's run-less `tasks start|state|done|back <issue>` are here;
the run's commands are dispatch_run.py's, reached from here so one grant covers them all. Exit 2: nothing written.
"""

import argparse
import collections
import contextlib
import functools
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

import gh_limit

SECTIONS = ("In progress", "Remaining", "Tracking", "Paused")
WAVE_COLUMNS = ("Wave", "Group", "#", "Task", "Labels", "Depends on", "Model", "Parallel with / conflicts")
HEADERS = {
    "In progress": ("Group", "#", "What", "Branch or PR", "State"),
    "Remaining": WAVE_COLUMNS,
    "Tracking": WAVE_COLUMNS,
    "Paused": ("#", "Task", "Labels", "Why paused", "Resume when"),
}
# Where the task and the issue number sit in each section's row.
TASK_AT = {"In progress": 2, "Remaining": 3, "Tracking": 3, "Paused": 1}
NUMBER_AT = {"In progress": 1, "Remaining": 2, "Tracking": 2, "Paused": 0}
WAVE, GROUP, TASK, LABELS, DEPENDS, MODEL, CONFLICTS = 0, 1, 3, 4, 5, 6, 7
MODELS = {"Opus": "opus", "Sonnet": "sonnet"}
# Common source and config types of the backend and the frontend: a path this misses narrows a claim.
EXTENSIONS = ("cs|csproj|py|sh|md|json|ya?ml|sql|ps1|props|slnx|toml|tsx?|[mc]?js|html|s?css|xml|gradle|kts?|java|"
              "swift|plist|properties|pbxproj|xcconfig|storyboard")
# A slashless `<name>.js`, `Node.js` or `zone.js`, is as often a product or a package as a file: read as one, it
# would make an empty claim look known. A script still claims by a path with a slash, but for the bare pair of
# product names `_product_pair` reads.
PRODUCT = re.compile(r"[^/]+\.[mc]?js")
# Lower-case first names of such a pair, beside a `PRODUCT` one; any other lower-case first segment may be a
# directory the task creates.
PRODUCT_TOOLS = frozenset({"bun", "deno", "node", "npm", "pnpm", "yarn"})
BARE_PATH = re.compile(rf"(?<![\w./\\-])([\w.\\/-]+\.(?:{EXTENSIONS}))(?!\w)", re.IGNORECASE)
KNOWN_FILE = re.compile(rf"\.(?:{EXTENSIONS})$", re.IGNORECASE)
# A code span may cross a line break inside a paragraph, but no block boundary: a fence's delimiter line, a blank
# line, or a line opening a list item, heading or block quote. Its backticks are paired within what lies between them.
FENCE_LINE = re.compile(r"^[ \t]*(?:`{3,}|~{3,}).*$", re.MULTILINE)
BLOCK_BREAK = re.compile(r"\n[^\S\n]*\n|\n(?=[ \t]*(?:(?:[-*+]|\d{1,9}[.)]|#{1,6})[ \t]|>))")
# An issue in Depends on is written #n, after n, waits on n or n's; a bare number is a count, not an issue.
# Without a # it takes two digits, so a count of 3 is none; after an explicit # one digit names an issue.
# A #n written straight after a name is another repository's, `FOREIGN_REF`'s to read or left as text, and the far end
# of a range, `#n-#m`, is left as text too, since its two ends are not every issue it names. Only a bare number may be
# a length of time, whose unit is a whole word: `after 71 Minimal` names an issue.
ISSUE_REF = re.compile(
    r"(?:(?<![\w-])#(\d{1,6})|\b(?:after|waits on|wait on|waiting on|blocked by)\s+"
    r"(?:#(\d{2,6})|(\d{2,6})\b(?!\s*(?:days?|weeks?|hours?|months?|min(?:ute)?s?)\b)))\b"
    r"|(?<![\w/#-])(\d{2,6})'s\b",
    re.IGNORECASE)
# The one form of another repository's issue the board reads. A range or a `/#m` after it is no such form, since what
# follows may be that repository's too, and so stays text.
FOREIGN_REF = re.compile(r"(?<![\w./-])([A-Za-z0-9][A-Za-z0-9-]*/[\w.-]+)#(\d{1,6})(?![\w/-])", re.ASCII)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# The conflicts cell's issues: a `<repo>#n` names none of this repository's.
NUMBER = re.compile(r"(?<![\w#-])(?:#(\d{1,6})|(\d{2,6}))(?![\w-])")
OWNER = re.compile(r"\bOWNER\b")
# What `tasks back` adds on a --berserk run: OWNER alone is a question, which the next flagged run would lift.
SENT_BACK = "sent back under --berserk"
# A task-list group. A sync's is a run's alone, since no row ever holds one, so `tasks` takes only this.
ROW_GROUP = re.compile(r"\b[A-Z]\d+\b")
GROUP_ID = re.compile(rf"{ROW_GROUP.pattern}|\bsync-[1-9][0-9]*\b")
SEPARATOR = re.compile(r"\|[\s:|-]+\|")
OWED = "owed (not filed)"
NOT_OWNERS = "not opened by the repository owner"
# The text cells of a row `tasks place` adds, read from a file under the run.
PLACED = ("task", "labels", "depends", "model", "conflicts")
BRANCH_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/()-]*")
CHILD_TIMEOUT = 120
# The helpers that only read GitHub, so a failure on GitHub's side may be read again; a helper that writes never is.
READ_HELPERS = frozenset({
    "gh-issue-text.sh",
    "gh-issue-list.sh",
    "gh-issue-state.sh",
    "gh-issue-owned.sh",
    "gh-issue-closed.sh",
    "gh-issue-depends.sh",
    "pr-for-branch.sh",
    "pr-state.sh",
    "pr-closure-input.sh"})
# GitHub answering 5xx, as gh words it for REST and for GraphQL, or a connection that dropped; such a read is made again
# after each pause here. The words are gh-read-bound.sh's DROPPED, which a test holds equal.
GITHUB_DROPPED = re.compile(
    r"HTTP 5[0-9][0-9]|status code: 5[0-9][0-9]|returned error: 5[0-9][0-9]|TLS handshake timeout|i/o timeout"
    r"|[Cc]onnection (timed out|reset|refused|was reset|was aborted)|error connecting to|no such host"
    r"|[Cc]ould not resolve host|[Ff]ailed to connect|[Nn]etwork is unreachable|unexpected EOF|early EOF|: EOF"
    r"|connectex|wsarecv|wsasend|forcibly closed|server misbehaving|Client\.Timeout|Operation timed out"
    r"|Recv failure|SSL_ERROR_SYSCALL|SSL connection timeout|hung up unexpectedly")
READ_RETRIES = (5, 15)
RETRY_SLEEP = time.sleep
# A read GitHub did not answer: one of those left after the retries, or gh-read-bound.sh's line past its bound, which
# has waited long enough already and is not made again.
GITHUB_DOWN = re.compile(rf"{GITHUB_DROPPED.pattern}|did not answer within")
# How long a timed-out child's output may take to close once its tree is ended.
DRAIN_TIMEOUT = 10
# The checkout this file is in, whose directory names say which backticked slash tokens are paths.
ROOT = Path(__file__).resolve().parents[2]
UNWALKED = {".git", "worktrees", "artifacts", "bin", "obj", "node_modules", "testresults", "__pycache__"}


def __getattr__(name):
    # The executor's result contract is dispatch_run's; /ship's suite reads it from here, the command it is given.
    if name == "RESULT_KEYS":
        import dispatch_run
        return dispatch_run.RESULT_KEYS
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class Refusal(Exception):
    pass


class Unanswered(Refusal):
    """A child that never answered, timed out or not started, which says nothing of what it was asked."""


class GitHubDown(Refusal):
    """A GitHub read that failed on GitHub's side, after its retries: an outage, which nobody needs to answer."""


@dataclass(frozen=True)
class Row:
    section: str
    wave: int | None
    group: str | None
    number: int | None
    key: str
    cells: tuple[str, ...]
    line: str


@dataclass
class Tasks:
    in_progress: list[Row] = field(default_factory=list)
    remaining: list[Row] = field(default_factory=list)
    tracking: list[Row] = field(default_factory=list)
    paused: list[Row] = field(default_factory=list)


@dataclass(frozen=True)
class Group:
    id: str
    wave: int
    rows: tuple[Row, ...]
    model: str


@dataclass(frozen=True)
class Claim:
    paths: frozenset[str]
    groups: frozenset[str]
    issues: frozenset[int]
    unknown: bool
    # The group letter a running group's In progress row still carries, so a conflicts cell naming it holds.
    ident: str = ""
    # What `clashes` alone reads: the group ids and issues it is kept apart from for more than a file they share, the
    # code names its texts give, and whether anything it overlaps waits, as beside another session's half-done files.
    firm: frozenset = frozenset()
    names: frozenset = frozenset()
    alone: bool = False


# Parsing

def _lines(text):
    # Splitting on the newline alone keeps a CRLF file's carriage returns on their lines, so a write round-trips.
    return text.split("\n")


def _cr(lines):
    return "\r" if lines and lines[0].endswith("\r") else ""


def _cells(line):
    body = line.strip()
    if not (body.startswith("|") and body.endswith("|")) or len(body) < 2:
        raise Refusal(f"not a table row: {body[:60]}")
    return tuple(cell.strip() for cell in re.split(r"(?<!\\)\|", body[1:-1]))


def _scan(lines):
    """Each section's name -> (heading index, body start, body end), refusing a missing, extra or misordered one."""
    heads = [(i, line.rstrip("\r")[3:].strip()) for i, line in enumerate(lines) if line.startswith("## ")]
    names = [name for _, name in heads]
    for name in names:
        if name not in SECTIONS:
            raise Refusal(f"unexpected section {name!r}; the task list has {', '.join(SECTIONS)}")
    for name in SECTIONS:
        if name not in names:
            raise Refusal(f"section {name!r} is missing")
    if names != list(SECTIONS):
        raise Refusal(f"sections are {', '.join(names)}, not {', '.join(SECTIONS)} in that order")
    ends = [i for i, _ in heads[1:]] + [len(lines)]
    return {name: (i, i + 1, end) for (i, name), end in zip(heads, ends)}


def _table(lines, scan, name):
    """(header index, separator index, row indexes, bare-none index) of one section."""
    _, start, end = scan[name]
    table, none = [], None
    for i in range(start, end):
        stripped = lines[i].strip()
        if not stripped:
            continue
        if stripped.startswith("|"):
            table.append(i)
        elif stripped == "none":
            none = i
        else:
            raise Refusal(f"{name} holds text that is neither a table nor none: {stripped[:60]}")
    if none is not None:
        if table:
            raise Refusal(f"{name} holds both a table and none")
        return None, None, [], none
    if len(table) < 2:
        raise Refusal(f"{name} has no table")
    if _cells(lines[table[0]]) != HEADERS[name]:
        raise Refusal(f"{name} header is {' | '.join(_cells(lines[table[0]]))}, not {' | '.join(HEADERS[name])}")
    if not SEPARATOR.fullmatch(lines[table[1]].strip()):
        raise Refusal(f"{name} header is not followed by a separator row")
    return table[0], table[1], table[2:], None


def _row(section, line):
    line = line.rstrip("\r")
    cells = _cells(line)
    if len(cells) != len(HEADERS[section]):
        raise Refusal(f"{section} row has {len(cells)} cells, the header {len(HEADERS[section])}: {line[:60]}")
    first = re.fullmatch(r"#?(\d+)", cells[NUMBER_AT[section]])
    if first:
        number, key = int(first.group(1)), f"#{int(first.group(1))}"
    elif "owed" in cells[NUMBER_AT[section]].casefold():
        number = None
        key = "owed:" + hashlib.sha1(cells[TASK_AT[section]].encode("utf-8")).hexdigest()[:8]
    else:
        raise Refusal(f"{section} row names no issue number and is not owed: {line[:60]}")
    wave = group = None
    if section in ("Remaining", "Tracking"):
        if not re.fullmatch(r"\d+", cells[WAVE]):
            raise Refusal(f"{key} has wave {cells[WAVE]!r}, not a number")
        wave, group = int(cells[WAVE]), cells[GROUP]
        # A dash or an empty cell is no group, which `groups` reports for Remaining; anything else is a group id.
        if group not in ("", "—", "-") and not re.fullmatch(ROW_GROUP.pattern, group):
            raise Refusal(f"{key} has Group {group!r}, not a group id or a dash")
    elif section == "In progress":
        # The group it carried in Remaining, kept so a conflicts cell naming it still sees it; a dash is none.
        if cells[0] != "—" and not re.fullmatch(ROW_GROUP.pattern, cells[0]):
            raise Refusal(f"{key} has Group {cells[0]!r}, not a group id or a dash")
        group = None if cells[0] == "—" else cells[0]
    return Row(section, wave, group, number, key, cells, line)


def parse_tasks(text):
    lines = _lines(text)
    scan = _scan(lines)
    tasks = Tasks()
    seen = {}
    for name, bucket in zip(SECTIONS, (tasks.in_progress, tasks.remaining, tasks.tracking, tasks.paused)):
        for i in _table(lines, scan, name)[2]:
            row = _row(name, lines[i])
            if row.key in seen:
                raise Refusal(f"{row.key} is in {seen[row.key]} and {name}; a row lives in one table only")
            seen[row.key] = name
            bucket.append(row)
    return tasks


def groups(tasks):
    """The Remaining groups in table order; a group never spans a wave or a model."""
    order, members = [], {}
    for row in tasks.remaining:
        if row.group in ("", "—", "-"):
            raise Refusal(f"{row.key} is in Remaining with no group")
        if row.group not in members:
            order.append(row.group)
        members.setdefault(row.group, []).append(row)
    result = []
    for gid in order:
        rows = members[gid]
        waves = sorted({r.wave for r in rows})
        models = sorted({r.cells[MODEL] for r in rows})
        if len(waves) > 1:
            raise Refusal(f"{gid} spans waves {' and '.join(map(str, waves))}")
        if len(models) > 1:
            raise Refusal(f"{gid} spans models {' and '.join(models)}")
        result.append(Group(gid, waves[0], tuple(rows), models[0]))
    return result


# Paths and claims

def _normalise(token):
    token = token.strip().lstrip("(['\"<").rstrip(".,;:)]>'\"").replace("\\", "/").lower()
    token = re.sub(r":\d+(?:-\d+)?$", "", token)
    return re.sub(r"^(?:\./)+", "", token).rstrip("/")


def _raise(error):
    raise error


@functools.cache
def _directory_names():
    """Every directory name in the checkout, lower-cased, or None when it cannot be walked.

    Read from the checkout, not listed here, so a directory added later counts. Copies of the tree and build output
    are named but not walked: their names are the checkout's own again.
    """
    names = set()
    try:
        for _here, dirs, _files in os.walk(ROOT, onerror=_raise):
            names.update(d.lower() for d in dirs)
            dirs[:] = [d for d in dirs if d.lower() not in UNWALKED]
    except OSError:
        return None
    return frozenset(names)


def _slash_path(path):
    # A dot, or a first segment naming a directory anywhere in the checkout, makes a slash token a path and `and/or`
    # not, so `Services/Ordering` still claims (the argument page: the extraction errs towards exclusive).
    if "/" not in path or path.startswith("/"):
        return False
    names = _directory_names()
    return names is None or "." in path or path.split("/", 1)[0] in names


def extract_paths(text):
    found = set()
    # Paired across the whole body, a fence's backticks would shift every later span and drop the directory it names;
    # a fence's content stays, so a path quoted inside it still claims.
    blocks = BLOCK_BREAK.split(FENCE_LINE.sub("", text))
    for quoted in (span for block in blocks for span in re.findall(r"`([^`]+)`", block)):
        for piece in quoted.split():
            path = _normalise(piece)
            # A slash command or a dotted identifier is not a file: it would make an empty claim look known. A trailing
            # slash names a directory, top-level ones included, which `_normalise` has stripped.
            directory = re.search(r"[/\\][.,;:)\]>'\"]*$", piece) is not None
            if PRODUCT.fullmatch(path):
                continue
            if KNOWN_FILE.search(path) or _slash_path(path + "/" if directory else path):
                found.add(path)
    found.update(_bare_paths(text))
    found.discard("")
    return frozenset(found)


# An issue's body is anyone's text, up to 65,536 characters of it, so each reader below makes one bounded pass over it.
# A path is parted at its first `SEGMENT_CAP` segments, and past them claims whole alone; a span gives its code names
# from its first `SPAN_CAP` characters, and its paths from all of it.
SEGMENT_CAP = 32
SPAN_CAP = 2000


def _bare_paths(text):
    for raw in BARE_PATH.findall(text):
        path = _normalise(raw)
        parts = path.split("/")
        # The match is greedy across a slash, so `README.md/client.ts` names two files: at each segment ending in a
        # known type, what lies before and after it claims too, or either file would drop out of the claim.
        for end in range(1, min(len(parts), SEGMENT_CAP + 1)):
            if KNOWN_FILE.search(parts[end - 1]):
                yield from (side for side in ("/".join(parts[:end]), "/".join(parts[end:]))
                            if side and not PRODUCT.fullmatch(side))
        if not PRODUCT.fullmatch(path) and not _product_pair(raw, parts):
            yield path


def _product_pair(raw, parts):
    """Whether a bare match is two product names, `npm/Node.js` or `React.js/Next.js`, and so no path.

    Only a capitalised second name under a product first, capitalised, in `PRODUCT_TOOLS` or a `PRODUCT` name,
    that names no directory; anything else claims, as does every pair when the checkout cannot be walked, since
    `_slash_path` errs towards exclusive too."""
    if len(parts) != 2 or not PRODUCT.fullmatch(parts[1]):
        return False
    first, second = raw.replace("\\", "/").rsplit("/", 1)
    product = first[:1].isupper() or parts[0] in PRODUCT_TOOLS or PRODUCT.fullmatch(parts[0])
    if not second[:1].isupper() or not product:
        return False
    names = _directory_names()
    return names is not None and parts[0] not in names


def _directories(parent):
    """{lower-cased name: path} of each directory in `parent`; none when it cannot be read, so each still claims."""
    try:
        return {path.name.lower(): path for path in parent.iterdir() if path.is_dir()}
    except OSError:
        return {}


def _may_lie_under(path, name, top, below):
    """Whether `path` may be a file or directory under the top-level directory `name`: it starts there, or starts at
    no top-level directory and so is partial, or starts at one `name` has a copy of, as `payload/docs` is of `docs`.
    `below` gives the directories in `name`."""
    first = path.split("/", 1)[0]
    return first == name or first not in top or first in below(name)


def issue_paths(task, body):
    """What an issue may touch by its row's task cell and its `body`. A top-level directory named beside a path that may
    lie under it says where the work lies, not that it reaches everything there, so it claims nothing by itself; with
    no such path it is all the issue says of that tree, and claims whole. Each text a `TEXT_BREAK` joined is judged
    alone, so an edit that adds a path drops no directory an earlier text claimed."""
    top, found, named = _directories(ROOT), set(), extract_paths(task)
    # Each directory is read once, however many paths the body names beside it.
    below = functools.cache(lambda name: _directories(top[name]))
    for text in body.split(TEXT_BREAK):
        paths = named | extract_paths(text)
        wide = paths & top.keys()
        found |= paths - {name for name in wide if any(_may_lie_under(p, name, top, below) for p in paths - wide)}
    return frozenset(found)


def shared_documents(root):
    """The documents `.harness/config.json` names under `shared_documents`, which many changes amend by addition. None
    where the config cannot be read, so each still claims; the drift gate is what refuses its shape."""
    try:
        named = json.loads(_read(Path(root) / ".harness" / "config.json")).get("shared_documents", [])
        return frozenset(_normalise(path) for path in named) - {""} if isinstance(named, list) else frozenset()
    except (Refusal, OSError, ValueError, AttributeError, TypeError):
        return frozenset()


@functools.cache
def _files(root):
    """Every file in the checkout `root`, lower-cased and relative, or None when it cannot be walked."""
    found = set()
    try:
        for here, dirs, files in os.walk(root, onerror=_raise):
            dirs[:] = [d for d in dirs if d.lower() not in UNWALKED]
            found.update((Path(here) / name).relative_to(root).as_posix().lower() for name in files)
    except OSError:
        return None
    return frozenset(found)


def unshared(paths):
    """`paths` without the shared documents, which are no claim (docs/commands/dispatch.md, *Shared documents*). A
    partial name is one only where every file of the checkout it may mean is, so a bare `readme.md` still claims."""
    shared = shared_documents(ROOT)

    def partial(path):
        files = _files(ROOT) if any(document.endswith(f"/{path}") for document in shared) else None
        return files is not None and all(f in shared for f in files if f"/{f}".endswith(f"/{path}"))
    return frozenset(path for path in paths if path not in shared and not partial(path))


def _numbers(text):
    return {int("".join(groups)) for groups in NUMBER.findall(DATE.sub(" ", text))}


# A name in backticks that only code has: called, or spelled with an underscore or a capital inside.
CODE_NAME = re.compile(r"(?:\w+\.)*([A-Za-z_]\w*)(\(\))?")
MIGRATION = re.compile(r"\bmigrations?\b|\bchange(?:log|set)s?\b", re.IGNORECASE)


def _bare_calls(span):
    """`span` with each call's arguments cut, the calls nested in them included, in one pass."""
    kept, opened = [], []
    for piece in re.split(r"([()])", span):
        if piece == "(":
            opened.append(len(kept))
        elif piece == ")" and opened:
            del kept[opened.pop() + 1:]
        kept.append(piece)
    return "".join(kept)


def code_names(text):
    """The functions, types and columns `text` names in backticks, by their last part, so `Refunds.Add()` is `Add`. A
    text about a migration gives each plain word in backticks too, as a table's name is one."""
    found, migrates = set(), MIGRATION.search(text)
    for block in BLOCK_BREAK.split(FENCE_LINE.sub("", text)):
        # A call's arguments go first, since a space between two would part its name from its brackets.
        for piece in (piece for span in re.findall(r"`([^`]+)`", block)
                      for piece in _bare_calls(span[:SPAN_CAP]).split()):
            match = CODE_NAME.fullmatch(piece.strip(".,;:"))
            if match is None or KNOWN_FILE.search(match[0]):
                continue
            if match[2] or "_" in match[1].strip("_") or (
                    re.search(r"[A-Z]", match[1][1:]) and re.search(r"[a-z]", match[1])):
                found.add(match[1])
            elif migrates:
                found.add(f"migrated {match[1].casefold()}")
    return frozenset(found)


# The words of a clause that says two groups share a file and no more.
SHARES = frozenset("conflict conflicts with on over in and both all change changes edit edits touch touches".split())


def _firm(cell):
    """The group ids and issue numbers a conflicts cell names for more than a file. A clause says only what the overlap
    of their paths does where it holds nothing but ids, paths and the words of `SHARES`, each id beside a path in its
    own part of it; a semicolon parts them, and a reason after one is about the ids before it."""
    def shares(part):
        words = [word for word in re.split(r"[\s,:`.]+(?=\s|$)|[\s,:`]+", part) if word]
        paths = [word for word in words if extract_paths(f"`{word}`")]
        ids = [word for word in words if ROW_GROUP.fullmatch(word) or NUMBER.fullmatch(word)]
        return all(word in paths or word in ids or word.casefold() in SHARES for word in words) and bool(paths or not ids)
    clauses = [text for text in re.split(r"\band with\b|\bconflicts with\b", cell) if not all(map(
        shares,
        text.split(";")))]
    return {name for text in clauses for name in (*ROW_GROUP.findall(text), *_numbers(text))}


class Part(frozenset):
    """The paths a group's later part holds. Its issues' texts name the merged parts' files too, so a claim made of
    these reads no text."""


def group_claim(group, bodies, own=frozenset(), alone=False):
    """What a group may touch: what its rows and their issues' `bodies` name, and `own`, what a running group's executor
    has made its own (`dispatch_run.executor_paths`), or that alone where it is a `Part`. A conflicts cell declares a
    directory it names, so it claims. One that names shared documents alone is known and holds no path. `alone` is one
    that waits for a path another group holds, so no mode launches it beside that group."""
    paths, named, issues, unknown, later = set(own), set(), set(), False, isinstance(own, Part)
    firm, names = set(), set()
    own = {r.number for r in group.rows}
    for row in group.rows:
        named |= set(ROW_GROUP.findall(row.cells[CONFLICTS])) - {group.id}
        issues |= _numbers(row.cells[CONFLICTS]) - own
        firm |= _firm(row.cells[CONFLICTS]) - own - {group.id}
        body = part_text(bodies.get(row.number, ""))
        names |= code_names(f"{row.cells[TASK]}\n\n{body}")
        if later:
            continue
        unknown = unknown or (row.number is not None and row.number not in bodies)
        paths |= issue_paths(row.cells[TASK], body)
        # A batch's cell was written of the whole batch, or of a part landed since.
        if not (is_batch(body) and extract_paths(body)):
            paths |= extract_paths(row.cells[CONFLICTS])
    return Claim(
        unshared(paths),
        frozenset(named),
        frozenset(issues),
        unknown or not paths or EVERYWHERE in paths,
        firm=frozenset(firm),
        names=frozenset(names),
        alone=alone)


def row_branch(row):
    """The branch an In progress row's Branch or PR cell names first in backticks, or None."""
    quoted = re.search(r"`([^`]+)`", row.cells[HEADERS["In progress"].index("Branch or PR")])
    token = quoted.group(1).split()[0] if quoted and quoted.group(1).split() else ""
    return token if BRANCH_NAME.fullmatch(token) else None


# How a branch says its whole work is a document: `/branch` names one so, and no other kind of branch says it.
DOCS_BRANCH = "docs/"


def documents_alone(branch, paths):
    """Whether a branch that changed `paths` is about documents and nothing more: it is named `docs/…` and each path is
    under `docs/`, or a Markdown file outside `.claude/`, whose Markdown is commands. One that changed nothing yet has
    only begun, so nothing says what it will hold."""
    return bool(paths) and (branch or "").startswith(DOCS_BRANCH) and all(
        f"{path}/".startswith("docs/") or path.endswith(".md") and ".claude" not in path.split("/") for path in paths)


def in_progress_claim(row, bodies, branch_paths=frozenset()):
    # Another session's row often names no file; what its branch already changed is the best claim there is.
    task, body = row.cells[TASK_AT["In progress"]], part_text(bodies.get(row.number, ""))
    # Only an executor asks `held` before a file `issue_paths` leaves out, so another session's row claims every path.
    dispatched = row.cells[HEADERS["In progress"].index("State")].startswith("dispatched")
    paths = (issue_paths(task, body) if dispatched else extract_paths(task) | extract_paths(body)) | set(branch_paths)
    unknown = row.number is not None and row.number not in bodies
    if isinstance(branch_paths, Part):
        paths, unknown = branch_paths, EVERYWHERE in branch_paths
    elif not dispatched and documents_alone(row_branch(row), branch_paths):
        # Code its issue names is what the document is about, and a change to any ends this reading.
        paths, unknown = frozenset(branch_paths) | {"docs"}, False
    left = unshared(paths)
    # Another session asks nothing, so where shared documents are all its row names, the rest of its work is unknown.
    unknown = unknown or not (paths if dispatched else left) or EVERYWHERE in paths
    issues = frozenset() if row.number is None else frozenset({row.number})
    ident = row.group or ""
    return Claim(
        left,
        frozenset({ident} - {""}),
        issues,
        unknown,
        ident,
        firm=issues | ({ident} - {""}),
        names=code_names(f"{task}\n\n{body}"),
        alone=not dispatched)


# The pull request body `/pr` writes in a checkout before it opens or edits the pull request.
PR_BODY = Path("artifacts") / "pr" / "body.md"
TOUCH_ROW = re.compile(r"^\| *Touch set *\|(.*)$", re.MULTILINE)
# A Touch set glob that ranges over the whole tree, as `*.md` does: a claim holding it overlaps every other.
EVERYWHERE = ""


def _touch_tokens(cell):
    """The tokens of a Touch set cell in pr-locality.sh's grammar: in backticks or bare, parted by commas outside braces,
    a reason in parentheses after a space left out, and a brace glob spelled out as each path it stands for."""
    bare = re.sub(r"`[^`]+`|\s\((?:[^()]|\([^()]*\))*\)", " ", cell)
    # A bare word holding neither is no path there, so it is prose.
    tokens = [token for token in re.findall(r"(?:\{(?:[^{}]|\{[^{}]*\})*\}|[^,\s])+", bare)
              if re.search(r"[/.]", token.rstrip("."))]
    tokens += [token for span in re.findall(r"`([^`]+)`", cell) for token in span.split()]
    while tokens:
        token = tokens.pop()
        group = re.search(r"\{([^{}]*)\}", token)
        if group:
            tokens += [token[:group.start()] + part + token[group.end():] for part in group[1].split(",")]
        else:
            yield token


def touch_set(tree):
    """The paths the Touch set row of the body `/pr` wrote in `tree` declares, none before it wrote one. A glob is cut
    at its first wildcard segment, so it claims the whole directory it ranges over, and one cut at the root is
    `EVERYWHERE`, which errs towards exclusive."""
    body = Path(tree) / PR_BODY
    if not body.is_file():
        return frozenset()
    found = set()
    for row in TOUCH_ROW.findall(_read(body)):
        for piece in _touch_tokens(row):
            parts = _normalise(piece).split("/")
            cut = next((i for i, part in enumerate(parts) if re.search(r"[*?\[{}]", part)), len(parts))
            found.add("/".join(parts[:cut]))
    return frozenset(found)


def held_paths(text, group, paths, bodies_from, branch_source):
    """What a dispatched widening asks before it adds `paths` to an open pull request's Touch set: each In progress row
    of another group whose claim touches one, as `<who> holds <path>`, and one whose claim names no path as `<who>
    holds paths it does not name`, since when in doubt two claims may not run together. Empty is free, as a shared
    document always is."""
    tasks = parse_tasks(text)
    others = [row for row in tasks.in_progress if row.group != group]
    bodies = {row.number: bodies_from(row.number) for row in others if row.number is not None}
    wanted = sorted({_normalise(path) for path in paths} - {""})
    if not wanted:
        raise Refusal("held takes the paths the widening adds")
    wanted = sorted(unshared(wanted))
    if not wanted:
        return []
    out = []
    for claim, row in _held(Tasks(in_progress=others), bodies, branch_source):
        who = claim.ident or row.key
        if claim.unknown:
            out.append(f"{who} holds paths it does not name")
        else:
            out += [f"{who} holds {path}" for path in wanted if any(_touch(path, q) for q in claim.paths)]
    return out


def _touch(a, b):
    if a == b:
        return True
    if "/" in a and "/" in b:
        # Either may be partial, named from below the root, so one matches the other at any run of whole segments.
        return f"/{b}/" in f"/{a}/" or f"/{a}/" in f"/{b}/"
    # A slash-free name is a file or a directory, so it touches a path holding it as any whole segment.
    if "/" in b:
        return a in b.split("/")
    return "/" in a and b in a.split("/")


def overlaps(a, a_id, a_issues, b, b_id, b_issues):
    """Whether two claims may not run together: when in doubt they may not."""
    if a.unknown or b.unknown:
        return True
    if a_id in b.groups or b_id in a.groups or a.issues & b_issues or b.issues & a_issues:
        return True
    return any(_touch(p, q) for p in a.paths for q in b.paths)


def clashes(a, a_id, a_issues, b, b_id, b_issues):
    """Whether two claims that overlap are sure to lose work, which is what `speed` still keeps apart: one names a
    function, a type or a migrated table the other names too, or names the other for more than a file, or what one of
    them touches is not known. Other parts of one file rebase, and the later to land is rechecked."""
    if not overlaps(a, a_id, a_issues, b, b_id, b_issues):
        return False
    return (a.unknown or b.unknown or a.alone or b.alone or bool(a.names & b.names)
            or bool(a.firm & {b_id, *b_issues}) or bool(b.firm & {a_id, *a_issues}))


# What a run of each mode keeps apart; one that names no mode is `economy`.
MODES = {"speed": clashes, "economy": overlaps}


def mode_of(state):
    """The run's mode, `economy` where its state names none or one this file does not know."""
    mode = state.get("mode")
    return mode if isinstance(mode, str) and mode in MODES else "economy"


# Readiness and choice

# What a *Depends on* cell takes: its known forms, and after a `;` a reason in words.
KNOWN_FORMS = ("write `none`, issues (`#n`, `<owner>/<repo>#n`), a date (`yyyy-mm-dd`) or `OWNER`, and any words after a "
               "`;`; a wait on something no issue tracks is a date to look again on, such as "
               "`2026-01-31; the supplier's release`")
WAIT_WORDS = r"(?:after|waits on|wait on|waiting on|blocked by|depends on|waits until|until)"
# How a part of the cell that is no reason opens. Any `#<n>` counts, one the board cannot read too: a dependency
# misspelt holds its row, where one taken for a reason would hold nothing. So does a bare number after a wait word, but
# for a length of time.
FORM_OPENS = re.compile(rf"[\s(]*(?:and\s+)?(?:(?:(?i:{WAIT_WORDS})\s+)?(?:OWNER\b|\d{{4}}-\d{{2}}-\d{{2}}|[\w./-]*#\d)"
                        rf"|(?i:{WAIT_WORDS}\s+(?:issue\s+)?#?\d+\b(?!\s*(?:day|week|hour|month|min|sec|year))))")
# What may stand beside a date in its part and make no sentence of it.
BESIDE_DATE = re.compile(rf"\b(?:{WAIT_WORDS}|and)\b|[\W_]+", re.IGNORECASE)


def _is_form(part):
    """Whether a part of a *Depends on* cell, what stands between two `;`, is one the board judges and no reason."""
    part = part.strip()
    return (part.casefold() == "none" or SENT_BACK in part or UNPLACED in part or bool(FORM_OPENS.match(part))
            or bool(ISSUE_REF.match(part)))


def _split_depends(cell):
    """[(part, whether it is judged)] of a *Depends on* cell. A cell that opens on words is written the old way, so
    every part of it is judged, and the words hold its row."""
    parts = [part.strip() for part in cell.split(";") if part.strip()]
    old = bool(parts) and not _is_form(parts[0])
    return [(part, old or _is_form(part)) for part in parts]


def _judged(cell):
    """A *Depends on* cell without the reason a `;` parts from its forms, which no rule reads."""
    return "; ".join(part for part, judged in _split_depends(cell) if judged)


def depends_reason(cell):
    """The words a *Depends on* cell gives as its reason, or all of it where it is written the old way; else empty."""
    parts = _split_depends(cell)
    if parts and not _is_form(parts[0][0]):
        return cell.strip()
    return "; ".join(part for part, judged in parts if not judged)


def _joined(parts):
    """A *Depends on* cell of `parts`, (text, whether it is a form), opening on `none` where only a reason would."""
    parts = [(text, form) for text, form in parts if text]
    lead = [] if parts and parts[0][1] else ["none"]
    return "; ".join(lead + [text for text, _ in parts])


def _beside(mark, cell):
    """`cell` with `mark` put first, in place of a `none` that would say nothing waits. After a `;` the words of a cell
    written the old way would turn into a reason, and hold nothing once the mark is lifted."""
    parts = [part for part, _ in _split_depends(cell) if part.casefold() != "none"]
    return (", " if parts and not _is_form(parts[0]) and parts[0] == cell.split(";")[0].strip() else "; ").join(
        [mark, "; ".join(parts)] if parts else [mark])


def _unmarked(cell, *marks):
    """A *Depends on* cell with each of `marks`, patterns, gone from it, so the rest reads as it would alone: `none`
    where nothing is left to judge."""
    if not any(re.search(mark, cell) for mark in marks):
        return cell
    left = []
    for part, judged in _split_depends(cell):
        rest = part
        for mark in marks:
            rest = re.sub(mark, " ", rest)
        # Words left beside a mark in one part are no reason: they opened on none of the forms and hold the row.
        left.append((rest.strip(" ,:.—–-") if rest != part else part, judged))
    return _joined(left)


def _without_owner(depends):
    """*Depends on* with its OWNER gone; a cell of OWNER and nothing else is none."""
    return _unmarked(depends, OWNER.pattern)


def _unread_part(part):
    """Why the board cannot judge a part of a *Depends on* cell that is no reason, or None."""
    left = OWNER.sub(" ", part.replace(SENT_BACK, " ").replace(UNPLACED, " "))
    if left.strip().casefold() == "none" or left != part and not left.strip(" ,:.—–-"):
        return None
    dates = DATE.findall(left)
    # A `;` in its place, so the word before it, `after`, cannot reach a bare number behind it.
    here = DATE.sub(" ", FOREIGN_REF.sub(" ; ", left))
    if not dates and not ISSUE_REF.search(here) and not FOREIGN_REF.search(left):
        return "words with no issue and no date"
    rest = ISSUE_REF.sub(" ", here)
    if re.search(r"\d", rest):
        return "a number that names no issue"
    return "a date inside a sentence" if dates and BESIDE_DATE.sub("", rest) else None


def depends_problem(cell):
    """Why a *Depends on* cell is none of its known forms, or None: what a `tasks` write refuses, and `reconcile` names
    in a row written before one did."""
    parts = _split_depends(cell)
    if not parts:
        return "nothing"
    if not _is_form(parts[0][0]) and _unread_part(parts[0][0]) is None:
        # An issue in the middle of words, which no part after a `;` could tell from a reason.
        return "words before the issue it names"
    if any(OWNER.search(part) for part, judged in parts if not judged):
        # Every reader of the mark takes it from the whole cell, and a lift would cut it out of the reason.
        return "a reason that holds the mark OWNER"
    found = next((why for part, judged in parts if judged and (why := _unread_part(part))), None)
    if found:
        return found
    for text in DATE.findall(_judged(cell)):
        try:
            date.fromisoformat(text)
        except ValueError:
            return f"an impossible date {text}"
    return None


def _known_form(cell, what="--depends"):
    """`cell`, refused where it is none of the known forms."""
    why = depends_problem(cell)
    if why:
        raise Refusal(f"{what} {cell!r} is {why}; {KNOWN_FORMS}")
    return cell


def _known_forms(tasks):
    """Refuse a rewrite that leaves a *Depends on* no form reads, so the old way ends with the first re-cut."""
    for row in tasks.remaining + tasks.tracking:
        _known_form(row.cells[DEPENDS], f"{row.key}'s Depends on")


def model_problem(model):
    return None if model in MODELS else f"model {model!r} is not one of {', '.join(MODELS)}"


# The labels that hold a launch whatever --berserk says; `question`, a human wait, is the one it lifts.
HOLDING_LABELS = ("paused", "tracking")
# The label that says no agent takes the issue: its row is the owner's whatever its cell, a date or an answer says.
OWNERS_LABEL = "agent-skip"


def _labels(row):
    # GitHub's label names are case-insensitive: `Question` asks as `question` does.
    return {label.strip().casefold() for label in row.cells[LABELS].split(",")}


def _blocker(row, open_issues, today, berserk=False, restored=None):
    """Why a row cannot launch, or None. `berserk` lifts the human wait and nothing else; `restored`, for a
    row whose owner ran its hand-back script, is *Depends on* as it read before `tasks back` marked it, so the lift
    is those marks and nothing a human wrote."""
    if row.number is None:
        return "owed, not filed"
    cell = row.cells[DEPENDS] if restored is None else restored
    labels = _labels(row)
    # The cell may be behind GitHub, since not every write of the row refreshes it; a label added there still holds it.
    labels |= getattr(open_issues, "labels", {}).get(row.number, frozenset())
    if OWNERS_LABEL in labels:
        return "waits on a human"
    # *Depends on* alone carries the mark: *Task* is often the issue's title, which may name the word itself.
    if not berserk and ("question" in labels or OWNER.search(cell)):
        return "waits on a human"
    for label in HOLDING_LABELS:
        if label in labels:
            return f"labelled {label}"
    if SENT_BACK in cell:
        return SENT_BACK
    depends = _without_owner(cell) if berserk else cell
    parts = _split_depends(depends)
    if not parts or not _is_form(parts[0][0]) or any(_unread_part(part) for part, judged in parts if judged):
        # Never judged here; `reconcile` names such a cell, and step 0 mends it.
        return "depends on text the helper cannot judge"
    depends = _judged(depends)
    if depends.casefold() != "none":
        elsewhere = sorted({(repo, int(number)) for repo, number in FOREIGN_REF.findall(depends)})
        # A `;` in its place, so the word before it, `after`, cannot reach a bare number behind it.
        here = FOREIGN_REF.sub(" ; ", depends)
        dates = DATE.findall(here)
        numbers = {int("".join(groups)) for groups in ISSUE_REF.findall(DATE.sub(" ", here))}
        # A typo, a deleted or moved issue or a pull request is in no list: a closed issue's pass is not its own.
        known = getattr(open_issues, "known", None)
        unknown = sorted(n for n in numbers if known is not None and n not in known)
        if unknown:
            return "depends on " + ", ".join(f"#{n}" for n in unknown) + ", which no issue in the list holds"
        blocking = sorted(n for n in numbers if n in open_issues)
        if blocking:
            return "depends on open " + ", ".join(f"#{n}" for n in blocking)
        for text in dates:
            try:
                due = date.fromisoformat(text)
            except ValueError:
                return f"depends on an impossible date {text}"
            if due > today:
                return f"waits until {text}"
        # Last, so a row anything else holds costs no read of another repository.
        read = getattr(open_issues, "foreign", None)
        for repo, number in elsewhere:
            state = read(repo, number) if read else "no reader"
            if state == "OPEN":
                return f"depends on open {repo}#{number}"
            if state != "CLOSED":
                return f"depends on {repo}#{number}, which could not be read: {state}"
    # After the rest, since /conduct and /deps take this answer for a row a night may place and start now.
    if UNPLACED in depends:
        return UNPLACED
    # Here as well as at `launch`, which runs after the fork and `tasks move`: its refusal leaves an empty worktree.
    return model_problem(row.cells[MODEL])


def ready(group, open_issues, today, berserk=False, kept=frozenset(), restored=None):
    """Whether every row may launch, and the first that may not. A row in `kept` is one the flag does not lift;
    `restored` maps a resumed row's key to its *Depends on* before `tasks back`."""
    for row in group.rows:
        why = _blocker(row, open_issues, today, berserk and row.key not in kept, (restored or {}).get(row.key))
        if why:
            return False, why
    return True, ""


def strangers(group, owned):
    """The key of each row whose issue the repository owner did not open."""
    return [row.key for row in group.rows if row.number is not None and row.number not in owned]


def runnable(group, owned, open_issues, today, berserk=False, kept=frozenset(), restored=None):
    """`ready`, behind the gate no flag lifts: on a public repository an issue is a work order only from the owner."""
    held = strangers(group, owned)
    if held:
        return False, f"{NOT_OWNERS}: {', '.join(held)}"
    return ready(group, open_issues, today, berserk, kept, restored)


# The one issue per repository `gh-issue-batch.sh` puts a pull request's low findings on, an item each, and what makes
# it worth an executor beside other ready work: this many open items, or one this many days old.
BATCH_TITLE = "Low findings batch"
BATCH_ITEMS = 5
BATCH_DAYS = 3
# The most open items one pull request takes, unless `.harness/config.json` sets its own under `batch_part`.
BATCH_PART = 15
# What opens the reason a batch is held for, by which `wake` tells it from a row's own.
BATCH_HELD = "a low findings batch"
OPEN_ITEM = re.compile(r"^[ \t]*[-*+][ \t]+\[ \][ \t]+(\S.*)$", re.MULTILINE)
TICKED_ITEM = re.compile(r"^[ \t]*[-*+][ \t]+\[[xX]\][ \t]+\S", re.MULTILINE)
# The date that helper ends an item on.
ITEM_ADDED = re.compile(r"\(added (\d{4}-\d{2}-\d{2})\)\s*$")


def batch_items(text):
    """The day each open item of a batch's text was added, None for one that gives no day."""
    days = []
    for item in OPEN_ITEM.findall(text):
        added = ITEM_ADDED.search(item)
        try:
            days.append(date.fromisoformat(added[1]) if added else None)
        except ValueError:
            days.append(None)
    return days


# What `gh-issue-batch.sh tick` knows an item by where it opens on one.
ITEM_KEY = re.compile(r"`?([\w./][^`\s]*:\d+)`?(?!\d)")


def _item_key(item):
    match = ITEM_KEY.match(item)
    return match[1] if match else None


def is_batch(text):
    """Whether an issue's text, its title the first line, is the `Low findings batch`."""
    return text.split("\n", 1)[0].strip() == BATCH_TITLE


def part_size(root):
    """The most items a part takes: `BATCH_PART`, or the target's own. One out of shape is the drift gate's to refuse."""
    try:
        own = json.loads(_read(Path(root) / ".harness" / "config.json")).get("batch_part")
    except (Refusal, OSError, ValueError, AttributeError):
        own = None
    return own if type(own) is int and own > 0 else BATCH_PART


def _above(paths):
    """Every directory over a file of `paths`, so that how near two sets lie is one intersection however many files a
    text names."""
    parted = [path.split("/")[:-1][:SEGMENT_CAP] for path in paths]
    return {"/".join(parts[:n]) for parts in parted for n in range(1, len(parts) + 1)}


@functools.lru_cache(maxsize=64)
def batch_part(text, size):
    """(the open items of a batch's text one pull request takes, those it leaves), each in the text's order. A part
    starts on the file most items name and grows by the item that shares a file with it and adds the fewest others;
    where none shares one, it starts so again, on the nearest directory of files named as often. An item naming no
    file comes after every one that does."""
    items = tuple(item.rstrip() for item in OPEN_ITEM.findall(text))
    files = [extract_paths(item) for item in items]
    above = [_above(paths) for paths in files]
    left, taken, held, near = list(range(len(items))), set(), set(), set()
    while left and len(taken) < size:
        named = collections.Counter(path for i in left for path in files[i])

        def worth(i):
            shares, new = bool(files[i] & held), -len(files[i] - held)
            most = max((named[path] for path in files[i]), default=0)
            deepest = max((each.count("/") + 1 for each in above[i] & near), default=0)
            return (shares, new, most, -i) if shares else (shares, most, deepest, new, -i)
        best = max(left, key=worth)
        left.remove(best)
        taken.add(best)
        held |= files[best]
        near |= above[best]
    return tuple(items[i] for i in sorted(taken)), tuple(items[i] for i in left)


def part_text(text):
    """What of an issue's text its claim is read from: of a batch, the items its next pull request takes, and of any
    other issue all of it. Each text a `TEXT_BREAK` joined has a part of its own, since an executor started on one."""
    if not is_batch(text):
        return text
    parts = [(each, batch_part(each, part_size(ROOT))[0]) for each in text.split(TEXT_BREAK)]
    return TEXT_BREAK.join("\n\n".join((BATCH_TITLE, *part)) if part else each for each, part in parts)


def part_lines(number, text, size):
    """What `batch` prints: the part's items whole, then the opening of each item left on a file of theirs, which one
    fix may settle too, and each `file:line` that two open items open on, by which `tick` would settle both."""
    if not is_batch(text):
        raise Refusal(f"#{number} is not a `{BATCH_TITLE}`")
    part, left = batch_part(text, size)
    if not part:
        return [f"#{number} holds no open item in its body: what the owner's comments hold is the part"]
    held = frozenset().union(*map(extract_paths, part))
    beside = [item for item in left if extract_paths(item) & held]
    keys = collections.Counter(map(_item_key, (*part, *left)))
    twice = sorted({key for item in (*part, *beside) if (key := _item_key(item)) and keys[key] > 1})
    out = [f"part of #{number}: {len(part)} of {_items(len(part) + len(left))}, {len(left)} left for later parts"]
    out += [f"- [ ] {item}" for item in part]
    out += [f"tick by its whole line, since two open items open so: {key}" for key in twice]
    if beside:
        out += ["left on the same files, for a fix of the part that settles one too:"]
        for item in beside:
            key = _item_key(item)
            if key is None or keys[key] > 1:
                # Only its whole line ticks it, so it is printed as `tick` takes one.
                out.append(f"- [ ] {item}")
            else:
                out.append(f"  {item[:ITEM_SHOWN]}{'…' if len(item) > ITEM_SHOWN else ''}")
    return out


# How much of an item left for a later part `batch` prints.
ITEM_SHOWN = 160


def ticked_items(text):
    """How many items of an issue's checklist are ticked, or None where its text is no checklist: one holds items and no
    heading above the owner's decisions, as a batch does. A form's answers may hold boxes too, which no merge ticks."""
    from issue_decisions import ANY_HEADING, HEADING
    lines = [line.rstrip("\r") for line in text.split("\n")]
    above = lines[:lines.index(HEADING)] if HEADING in lines else lines
    own = "\n".join(above)
    if any(map(ANY_HEADING.match, above)) or not (OPEN_ITEM.search(own) or TICKED_ITEM.search(own)):
        return None
    # The whole text, since a tick adds an item only a comment held at the end, below the decisions.
    return len(TICKED_ITEM.findall(text))


def _small_batch(group, open_issues, today):
    """Why a group of nothing but `Low findings batch` issues waits for other ready work, or None where it holds enough
    open items, one old enough or one with no day to tell its age by, or any other issue."""
    batches = getattr(open_issues, "batches", frozenset())
    if not all(row.number in batches for row in group.rows):
        return None
    try:
        days = [day for row in group.rows for day in open_issues.items(row.number)]
    except Refusal as error:
        return f"{BATCH_HELD} whose items could not be read: {error}"
    if len(days) >= BATCH_ITEMS or any(day is None or (today - day).days >= BATCH_DAYS for day in days):
        return None
    return f"{BATCH_HELD} of {_items(len(days))}, held while other work is ready"


def _items(count):
    return f"{count} open item{'' if count == 1 else 's'}"


def ready_groups(
    candidates,
    owned,
    open_issues,
    today,
    berserk=False,
    kept=frozenset(),
    restored=None,
    first=(),
    mode="economy",
    waiting=None
):
    """{group id: (whether it may launch, why not)}: `runnable` of each, and then a small `Low findings batch` held
    while any other group is ready. One in `first`, which the owner's script or approval resumed, is never held so, nor
    is any in `speed`, where a free pair goes to whatever can start. `waiting` is {group id: why} for each that waits on
    the runner, which no row says."""
    found = {g.id: runnable(g, owned, open_issues, today, berserk, kept, restored) for g in candidates}
    found.update({gid: (False, why) for gid, why in (waiting or {}).items() if gid in found and found[gid][0]})
    small = {g.id: why for g in candidates if mode != "speed" and found[g.id][0] and g.id not in first
             and (why := _small_batch(g, open_issues, today))}
    if any(ok for gid, (ok, _) in found.items() if gid not in small):
        found.update({gid: (False, why) for gid, why in small.items()})
    return found


def released(candidates, ready_map, open_issues, today, restored=None):
    """Each group `ready_map` holds ready that would not be without the flag, with what the flag lifted; a resumed
    row is judged with its resume, since that lift is the owner's own and not the flag's."""
    plain = ((g.id, ready(g, open_issues, today, restored=restored)) for g in candidates if ready_map[g.id][0])
    return {gid: why for gid, (ok, why) in plain if not ok}


def _own_issues(group):
    return {r.number for r in group.rows if r.number is not None}


# A recurring red main's title opens so, whether `.github/main-red/record.sh` filed it with a
# test's id, under the pattern `gh-issue-owned.sh`'s `RECURS` admits, or whoever stated a cause filed it by hand
# (`docs/harness/working-rules.md`, *CI*).
RECURS = "A red main's cause recurs: "
# A cause the runner failed pull requests by three times in a day, as gh-checks-rerun.sh files it.
RUNNER_RECURS = "A runner's failure recurs: "


def recurring(groups, bodies, owned):
    """The ids of the groups holding an issue `owned` admits whose live title, the first line of its text in
    `bodies`, names a cause that has turned `main` red again, or one the runner keeps failing by: removing it is the
    work ahead of the rest. `owned` holds a workflow's issue only under a title its helper admits, so no stranger's
    title moves a group up."""
    def names_one(n):
        title = bodies.get(n, "").split("\n", 1)[0]
        return any(title.startswith(opens) and title[len(opens):].strip() for opens in (RECURS, RUNNER_RECURS))
    return {g.id for g in groups if any(n in owned and names_one(n) for n in _own_issues(g))}


# Weight: how much a row's merge unblocks

# Open rows waiting on an issue, from which `to-place` asks for it to be split where its parts stand alone.
HEAVY = 5


@dataclass(frozen=True, order=True)
class Weight:
    """The open rows that wait on some rows, directly or through others: those of another repository, counted above
    those of the rows' own, then the longest chain of rows behind them, the critical path, as the tie-break."""
    cross: int = 0
    same: int = 0
    chain: int = 0

    @property
    def rank(self):
        """The sort key that puts the heaviest first."""
        return -self.cross, -self.same, -self.chain


def _refs(cell, slug):
    """(repository, number) of each issue a *Depends on* cell waits for, read as `_blocker` reads it: a bare #n is
    `slug`'s, an `<owner>/<repo>#n` that repository's, and one its reason names is no wait."""
    return _named(_judged(cell), slug)


def _named(cell, slug):
    """`_refs` of a text that is no whole cell."""
    elsewhere = {(repo.casefold(), int(number)) for repo, number in FOREIGN_REF.findall(cell)}
    here = FOREIGN_REF.sub(" ; ", cell)
    return elsewhere | {(slug, int("".join(found))) for found in ISSUE_REF.findall(DATE.sub(" ", here))}


class Weights:
    """The weights of the open rows of `lists`, {repository slug: Tasks}. A row waits on each issue its *Depends on*
    names that is a row of some list, or one of `unplaced`, (slug, number) of open issues no list holds yet: a closed
    issue is in none and holds nothing, and a part-landed issue, whose row is placed again for what is left, keeps the
    rows behind it and so its weight."""

    def __init__(self, lists, unplaced=()):
        rows = {(slug.casefold(), row.number): row for slug, tasks in lists.items() for row in _rows(tasks)
                if row.number is not None}
        known = rows.keys() | {(slug.casefold(), number) for slug, number in unplaced}
        self.waits = {key: {ref for ref in _refs(row.cells[DEPENDS], key[0]) if ref in known and ref != key}
                      for key, row in rows.items() if row.section in ("Remaining", "Tracking")}
        self.behind = collections.defaultdict(set)
        for key, refs in self.waits.items():
            for ref in refs:
                self.behind[ref].add(key)
        self.chains = {}

    def dependents(self, keys):
        """Every row that waits on one of `keys`, directly or through others, but `keys` themselves."""
        seen, todo = set(), list(keys)
        while todo:
            for other in self.behind.get(todo.pop(), ()):
                if other not in seen:
                    seen.add(other)
                    todo.append(other)
        return seen - set(keys)

    def chain(self, key, path=frozenset()):
        """The rows in the longest chain behind `key`. Rows that wait on each other in a ring are a list's mistake,
        and the ring is cut where it closes, so the count stays finite."""
        if key not in self.chains:
            path = path | {key}
            self.chains[key] = max(
                (1 + self.chain(other, path) for other in self.behind.get(key, ())
                 if other not in path),
                default=0)
        return self.chains[key]

    def of(self, slug, numbers):
        """The weight of `slug`'s rows `numbers` together: what the merge of all of them unblocks."""
        slug = slug.casefold()
        keys = {(slug, number) for number in numbers}
        found = self.dependents(keys)
        cross = sum(1 for other, _ in found if other != slug)
        return Weight(cross, len(found) - cross, max((self.chain(key) for key in keys), default=0))

    def freed(self, key):
        """The rows that wait on `key` and on no other open row, which its close frees."""
        return sorted(other for other in self.behind.get(key, ()) if self.waits[other] == {key})

    def top(self, count):
        """(key, weight) of the `count` heaviest rows any row waits on, heaviest first."""
        weighed = [(key, self.of(key[0], [key[1]])) for key in self.behind]
        return sorted(weighed, key=lambda each: (each[1].rank, each[0]))[:count]

    def critical(self, slug, numbers):
        """Whether one of `slug`'s rows `numbers` heads the longest chain of the lists: the critical path."""
        longest = max((self.chain(key) for key in self.behind), default=0)
        return longest > 0 and any(self.chain((slug.casefold(), number)) == longest for number in numbers)


def _own_slug(main):
    return json.loads(_read(main / ".harness" / "config.json"))["repo"].casefold()


def scope_lists(root, tasks):
    """(this repository's slug, {slug: Tasks}) over the task lists of the checkouts beside the main checkout, this
    one's being `tasks`, the list as just read: the scope a weight is counted across. A checkout whose config or list
    does not read adds nothing, since a weight orders work and holds none; outside a checkout the scope is `tasks`
    alone, under the empty slug."""
    try:
        main = main_checkout(root)
        own = _own_slug(main)
        beside = sorted(path for path in main.parent.iterdir() if path.is_dir() and path != main)
    except (Refusal, OSError, ValueError, LookupError, TypeError, AttributeError):
        return "", {"": tasks}
    lists = {}
    for path in beside:
        try:
            config = json.loads(_read(path / ".harness" / "config.json"))
            lists[config["repo"].casefold()] = parse_tasks(_read(main.parent / config["task_list"]))
        except (Refusal, OSError, ValueError, LookupError, TypeError, AttributeError):
            continue
    return own, {**lists, own: tasks}


# How often the rest of an issue landed in parts is passed over before it goes ahead of what outweighs it.
REST_PASSES = 2
# What `rests` counts a group that yielded its seat as: due at once, and not for having been passed over.
YIELD_DUE = float("inf")


def pick(
    candidates,
    ready_map,
    claims,
    running,
    taken,
    slots,
    lifted=(),
    first=(),
    weights=None,
    urgent=(),
    rests=None,
    waited=None,
    mode="economy",
    landing=(),
    reserved=()
):
    """Up to `slots` group ids to launch, of `candidates`, running ones included, in this order: `landing`, which has
    only to be merged and waits for no claim; `first`; `urgent`, whose cause turns `main` red; the heaviest by
    `weights`, {group id: Weight}; the earliest wave, in it one in `lifted` last; what overlaps fewest of the free
    ones. `rests` and `waited` are docs/commands/dispatch.md's, *When a session goes on to another part*, and `mode`,
    *The mode*. What overlaps one in `reserved`, which waits for its merge, is not launched."""
    meets = MODES[mode]
    held = [(claims[g.id], g.id, _own_issues(g)) for g in candidates if g.id in running and g.id in claims]
    held += [(claim, claim.ident, set(claim.issues)) for claim in taken]
    held += _reserved(candidates, claims, reserved)
    unknown = Claim(frozenset(), frozenset(), frozenset(), True)
    chosen = []
    weights, rests, waited = weights or {}, rests or {}, waited or {}

    def rank(i):
        gid = candidates[i].id
        ahead = tuple(gid not in group for group in (landing, first, urgent))
        return *ahead, rests.get(gid, 0) < REST_PASSES, weights.get(gid, Weight()).rank

    def meet(i, j):
        a, b = candidates[i], candidates[j]
        return meets(claims.get(a.id, unknown), a.id, _own_issues(a), claims.get(b.id, unknown), b.id, _own_issues(b))

    waiting = {i for i, g in enumerate(candidates) if g.id not in running and ready_map.get(g.id, (False, ""))[0]}
    # What a running group or an In progress row holds waits whichever of the others launches, so it counts for none.
    free = [i for i in waiting if candidates[i].id in landing or not any(meets(
        claims.get(candidates[i].id, unknown),
        candidates[i].id,
        _own_issues(candidates[i]),
        *other) for other in held)]
    holds = {i: sum(meet(i, j) for j in free if j != i) for i in free}
    order = sorted(
        range(len(candidates)),
        key=lambda i: (*rank(i), candidates[i].wave, candidates[i].id in lifted, holds.get(i, 0), i))
    for rest in [i for i in order if i in waiting and 0 <= rests.get(candidates[i].id, -1) < REST_PASSES]:
        spots = [at for at, i in enumerate(order)
                 if i == rest or i in waiting and rank(i) == rank(rest) and meet(i, rest)]
        # "~" sorts after every stamp: a group no wake has left waiting yet has waited least, and a rest least of all.
        turns = sorted(
            (order[at] for at in spots),
            key=lambda i: (waited.get(candidates[i].id, "~"), candidates[i].id in rests))
        for at, i in zip(spots, turns):
            order[at] = i
    for i in order:
        group = candidates[i]
        if len(chosen) >= slots:
            break
        if group.id in running or not ready_map.get(group.id, (False, ""))[0]:
            continue
        claim, issues = claims.get(group.id, unknown), _own_issues(group)
        by = [oid for other, oid, oissues in held
              if group.id not in landing and meets(claim, group.id, issues, other, oid, oissues)]
        if by:
            if _reserves(group, claim, by, {*running, *chosen, *reserved}, rests):
                held.append((claim, group.id, issues))
            continue
        chosen.append(group.id)
        held.append((claim, group.id, issues))
    return chosen


def _reserved(candidates, claims, reserved):
    """The claims `pick` keeps for the groups in `reserved`. One whose paths are unknown would hold every other, so it
    keeps none."""
    return [(claims[g.id], g.id, _own_issues(g)) for g in candidates
            if g.id in reserved and g.id in claims and not claims[g.id].unknown]


def _reserves(group, claim, by, ours, rests):
    """Whether a rest that the groups `by` hold keeps what overlaps it from launching round it: once it is due, and only
    behind `ours`, this run's groups, since another session's row may hold its files all night."""
    return rests.get(group.id, 0) >= REST_PASSES and not claim.unknown and bool(by) and set(by) <= ours


# Why a ready group of unknown paths waits, whoever holds it.
PATHS_UNKNOWN = "its paths are unknown, so it runs beside nothing"


def held_back(
    candidates,
    ready_map,
    claims,
    running,
    taken,
    chosen,
    rests=None,
    mode="economy",
    landing=(),
    reserved=()
):
    """{group id: why} for each ready group `pick` left out of `chosen`, as `pick`'s arguments read: the running group,
    In progress row or chosen group whose claim its own overlaps, its own paths unknown, a group in `reserved` or a rest
    in `rests` it overlaps that goes next, or no slot left, the one thing one in `landing` waits for."""
    meets = MODES[mode]
    held = [(claims[g.id], g.id, _own_issues(g)) for g in candidates
            if (g.id in running or g.id in chosen) and g.id in claims]
    held += [(claim, claim.ident, set(claim.issues)) for claim in taken]
    unknown = Claim(frozenset(), frozenset(), frozenset(), True)
    waiting = [(g, claims.get(g.id, unknown), _own_issues(g)) for g in candidates
               if g.id not in running and g.id not in chosen and ready_map.get(g.id, (False, ""))[0]]

    def met(others, group, claim, issues):
        return [oid for other, oid, oissues in others if group.id not in landing and oid != group.id
                and meets(claim, group.id, issues, other, oid, oissues)]
    holders = {g.id: met(held, g, claim, issues) for g, claim, issues in waiting}
    kept = _reserved(candidates, claims, reserved)
    due = [(claim, g.id, issues) for g, claim, issues in waiting if _reserves(
        g,
        claim,
        holders[g.id] + met(kept, g, claim, issues),
        {*running, *chosen, *reserved},
        rests or {})]
    out = {}
    for group, claim, issues in waiting:
        by = [oid or "an In progress row" for oid in holders[group.id]]
        merges, after = met(kept, group, claim, issues), met(due, group, claim, issues)
        yielded = after and rests[after[0]] == YIELD_DUE
        turn = "it yielded its seat" if yielded else f"a rest passed over {REST_PASSES} times"
        out[group.id] = (f"{merges[0]} goes next, it is ready to merge" if merges and not by
                         else f"{after[0]} goes next, {turn}" if after and not by
                         else "no slot left" if not by else PATHS_UNKNOWN
                         if claim.unknown else f"overlaps {', '.join(dict.fromkeys(by))}")
    return out


# Writes

def _line(cells, cr):
    return "| " + " | ".join(cells) + " |" + cr


def _remove(lines, name, wanted):
    """Remove the section's rows whose key is in `wanted`; the table becomes a bare none if it empties."""
    scan = _scan(lines)
    head, sep, rows, _ = _table(lines, scan, name)
    keyed = {_row(name, lines[i]).key: i for i in rows}
    missing = sorted(wanted - keyed.keys())
    if missing:
        raise Refusal(f"{', '.join(missing)} is not in {name}")
    for i in sorted((keyed[k] for k in wanted), reverse=True):
        del lines[i]
    if wanted and len(rows) == len(wanted):
        lines[head:sep + 1] = ["none" + _cr(lines)]


def _append(lines, name, new):
    scan = _scan(lines)
    head, sep, rows, none = _table(lines, scan, name)
    if none is not None:
        lines[none:none + 1] = [_line(HEADERS[name], _cr(lines)), "|" + "---|" * len(HEADERS[name]) + _cr(lines)] + new
    else:
        at = (rows[-1] if rows else sep) + 1
        lines[at:at] = new


def _place(lines, new_line, name="Remaining"):
    """Insert a Remaining or Tracking row after its group, else after its wave, else before the first later wave."""
    scan = _scan(lines)
    _, sep, rows, none = _table(lines, scan, name)
    if none is not None:
        _append(lines, name, [new_line])
        return
    row = _row(name, new_line)
    parsed = [(i, _row(name, lines[i])) for i in rows]
    same_group = [i for i, r in parsed if r.group == row.group and re.fullmatch(ROW_GROUP.pattern, r.group or "")]
    same_wave = [i for i, r in parsed if r.wave == row.wave]
    later = [i for i, r in parsed if r.wave > row.wave]
    if same_group:
        at = same_group[-1] + 1
    elif same_wave:
        at = same_wave[-1] + 1
    elif later:
        at = later[0]
    else:
        at = (rows[-1] if rows else sep) + 1
    lines.insert(at, new_line)


def move_to_in_progress(text, group, branch, worktree, today):
    # `start_issue`'s checks: a pipe, a line break or a backtick in either cell would split or misread the row.
    if not BRANCH_NAME.fullmatch(branch):
        raise Refusal(f"branch {branch!r} is not a branch name")
    if "`" in _one_line(worktree, "worktree"):
        raise Refusal(f"worktree {worktree!r} holds a backtick")
    lines = _lines(text)
    cr = _cr(lines)
    _, _, rows, _ = _table(lines, _scan(lines), "Remaining")
    present = {lines[i].rstrip("\r") for i in rows}
    for row in group.rows:
        if row.line not in present:
            raise Refusal(f"{row.key} is not in Remaining as {group.id} expects it")
    new = [_line(
        (
            group.id,
            f"#{r.number}" if r.number is not None else OWED,
            r.cells[TASK],
            f"`{branch}`, `{worktree}`",
            f"dispatched {today.isoformat()}"),
        cr)
           for r in group.rows]
    _remove(lines, "Remaining", {r.key for r in group.rows})
    _append(lines, "In progress", new)
    return _checked("\n".join(lines), text)


def delete_in_progress(text, keys):
    lines = _lines(text)
    _remove(lines, "In progress", set(keys))
    return "\n".join(lines)


def _owner_marked(cells, sent_back=False):
    cells = list(cells)
    depends = cells[DEPENDS]
    if sent_back and SENT_BACK not in depends:
        cells[DEPENDS] = depends = _beside(SENT_BACK, _without_owner(depends))
    if not OWNER.search(depends):
        cells[DEPENDS] = _beside("OWNER", depends)
    return cells


def return_to_remaining(text, rows, keys, sent_back=False, marked=True):
    """Put a stopped group's rows back in their wave, marked OWNER so no later pass relaunches them unseen; unmarked,
    as the move took them, where nothing about the group waits on a person."""
    lines = _lines(text)
    cr = _cr(lines)
    returning = [_row("Remaining", r) for r in rows]
    taken = {r.key for name in ("Remaining", "Tracking", "Paused") for r in
             (_row(name, lines[i]) for i in _table(lines, _scan(lines), name)[2])}
    clash = sorted(r.key for r in returning if r.key in taken)
    if clash:
        raise Refusal(f"{', '.join(clash)} is already in a table; a row lives in one table only")
    _remove(lines, "In progress", set(keys))
    for row in returning:
        _place(lines, _line(_owner_marked(row.cells, sent_back) if marked else row.cells, cr))
    return "\n".join(lines)


NEEDS = re.compile(r"; needs `[^`]+`(?:, `[^`]+`)*$")


def lifted_to(line, depends):
    """A Remaining row's line with `depends` as its *Depends on*, or as it is where that is no text: a group launched on
    the owner's script or approval was moved with the marks that answer lifted."""
    cells = list(_row("Remaining", line).cells)
    cells[DEPENDS] = depends if isinstance(depends, str) else cells[DEPENDS]
    return _line(cells, "")


def needing(line, paths):
    """A Remaining row's line with its *Task* ending on the paths its group yielded its seat over, in place of an earlier
    yield's. The cell and not *conflicts*, which the row loses as it goes to In progress: named there, the paths are the
    group's claim in both sections. Who held them stays in state.json, since a group named in a row keeps the two apart
    for as long as that group runs, whatever it still holds."""
    cells = list(_row("Remaining", line).cells)
    needs = f"; needs {', '.join(f'`{path}`' for path in paths)}" if paths else ""
    cells[TASK] = NEEDS.sub("", cells[TASK]) + needs
    return _line(cells, "")


def lift(text, numbers):
    """`text` with each Remaining row of `numbers` freed of its human wait: OWNER and a --berserk send-back gone from
    *Depends on* and `question` from *Labels*, since either holds the row by itself. *Task* holds nothing and is kept,
    and a row labelled `agent-skip` is left whole: no answer makes it an agent's."""
    lines = _lines(text)
    for i in _table(lines, _scan(lines), "Remaining")[2]:
        row = _row("Remaining", lines[i])
        if row.number not in numbers or OWNERS_LABEL in _labels(row):
            continue
        cells = list(row.cells)
        cells[DEPENDS] = _unmarked(cells[DEPENDS], OWNER.pattern, re.escape(SENT_BACK))
        kept = [label.strip() for label in cells[LABELS].split(",") if label.strip().casefold() != "question"]
        cells[LABELS] = ", ".join(label for label in kept if label) or "code"
        lines[i] = _line(cells, _cr([lines[i]]))
    return "\n".join(lines)


def settled_lines(tasks, numbers):
    """Each Remaining row of `numbers` as {number: line}, the line its answer was read for."""
    return {row.number: row.line for row in tasks.remaining if row.number in numbers}


def lift_settled(text, settled, judge):
    """(`text` with each Remaining row of `settled` freed as `lift` frees it, a line said for each). `text` is the list
    read again after the GitHub reads the answers took, and `settled` is `settled_lines` of the copy read before them.
    A row whose line changed in between may hold a mark made after the answer, so it is left to `judge`."""
    rows = [row for row in parse_tasks(text).remaining if row.number in settled]
    freed = [row.number for row in rows if row.line == settled[row.number]]
    result = _checked(lift(text, set(freed)), text)
    shown = {row.number: row.cells[DEPENDS] for row in parse_tasks(result).remaining}
    return result, ([f"freed #{n}: depends on {shown[n]}" for n in freed]
                    + [f"held #{row.number}: its row changed while its answer was read; the next {judge} judges it"
                       for row in rows if row.number not in freed])


def place(text, wave, group, issue, task=None, labels=None, depends=None, model=None, conflicts=None, sent_back=None):
    """Add a filed issue's row to Remaining. Anything the caller leaves out is the cautious value: the row
    waits on OWNER until someone fills it in. `sent_back` is None but for an issue its group's merge left open and a
    human must see, whose row is marked whatever the caller gave: True under --berserk, as for `return_to_remaining`.
    An unplaced row is replaced, keeping an omitted task, labels, conflicts and dependency, and its model in a new
    group."""
    _known_form(depends or "OWNER", "depends")
    tasks = parse_tasks(text)
    key = f"#{issue}"
    old = next((r for r in _rows(tasks) if r.key == key), None)
    if old is not None and old not in unplaced(tasks):
        raise Refusal(f"{key} already has a row; a row lives in one table only")
    lines = _lines(text)
    if old is not None:
        _remove(lines, "Remaining", {key})
        tasks = parse_tasks("\n".join(lines))
    existing = next((g for g in groups(tasks) if g.id == group), None)
    if not depends:
        depends = _beside_mark(old) if old else "none"
        if _judged(depends).casefold() == "none":
            depends = _beside("OWNER", depends)
    cells = (
        str(wave),
        group,
        str(issue),
        task or (old.cells[TASK] if old else "Filed by /dispatch; read the issue"),
        labels or (old.cells[LABELS] if old else "code"),
        depends,
        model or (existing.model if existing else old.cells[MODEL] if old else "Opus"),
        conflicts or (old.cells[CONFLICTS] if old else "none"))
    if sent_back is not None:
        cells = _owner_marked(cells, sent_back)
    _place(lines, _line(cells, _cr(lines)))
    result = "\n".join(lines)
    groups(parse_tasks(result))
    unheld(tasks, parse_tasks(result))
    return result


def fresh_groups(tasks, letter, count, taken):
    """`count` group ids of `letter` that no row of the list carries and none of `taken`, a run's own groups, is."""
    used = {int(gid[1:]) for gid in {r.group for r in _rows(tasks)} | set(taken)
            if gid and gid[0] == letter and gid[1:].isdecimal()}
    first = max(used, default=0) + 1
    return [f"{letter}{first + i}" for i in range(count)]


def split_rows(text, number, parts, taken):
    """(the list with issue `number`'s row split, a line saying how): a row in a group of its own for each of `parts`,
    (issue, title, labels), in the row's wave, on its model and with its conflicts, and the row itself behind them,
    waiting for them all. A part that has a row already, from a split cut short, keeps it. Every group that named the
    row for more than a file, in the list or among `taken`, a run's groups, is named by each part, whose own group and
    number that group's cell does not know."""
    tasks, key = parse_tasks(text), f"#{number}"
    row = next((r for r in tasks.remaining if r.key == key), None)
    if row is None:
        raise Refusal(f"{key} is not in Remaining")
    gids = fresh_groups(tasks, row.group[0], len(parts), taken)
    placed = {r.key: r.group for r in _rows(tasks) if r not in unplaced(tasks)}
    others = [(r.group, r) for r in tasks.remaining if r is not row]
    others += [(gid, _row("Remaining", line)) for gid, entry in taken.items() if isinstance(entry, dict)
               and entry.get("status") not in ("done", "returned", "closed") for line in entry.get("rows") or []]
    firm = sorted({gid for gid, other in others if gid != row.group
                   and _firm(other.cells[CONFLICTS]) & {row.group, number}} - _firm(row.cells[CONFLICTS]))
    apart = "; ".join(([] if row.cells[CONFLICTS].casefold() == "none" else [row.cells[CONFLICTS]])
                      + ([f"conflicts with {', '.join(firm)}"] if firm else [])) or "none"
    lines = _lines(text)
    _remove(lines, "Remaining", {key})
    result, said = "\n".join(lines), []
    for (issue, title, labels), gid in zip(parts, gids):
        if f"#{issue}" not in placed:
            result = place(result, row.wave, gid, issue, title.strip(), labels, "none", row.cells[MODEL], apart)
        said.append(f"#{issue} as {placed.get(f'#{issue}', gid)}")
    cells = list(row.cells)
    cells[TASK] += "; split into parts, so once they are closed check that nothing is left, and close it"
    cells[DEPENDS] = ", ".join(f"#{issue}" for issue, *_ in parts)
    lines = _lines(result)
    _place(lines, _line(cells, _cr(lines)))
    return _checked("\n".join(lines), text), f"split {key} into {', '.join(said)}; {key} waits for them"


def unheld(before, after):
    """Refuse a Remaining or Tracking row of `after` in a group an In progress row holds, unless it carried that
    group in `before`: a re-cut never reuses a held letter and number, which the night reads as one claim.

    An owed row's key is its task's wording, which a rewrite may change, so owed rows are counted by group instead:
    a held group may keep or reword its owed rows, never gain one."""
    held = {r.group for r in after.in_progress if r.group}
    carried = {(r.key, r.group) for r in before.remaining + before.tracking + before.in_progress}
    for row in after.remaining + after.tracking:
        if row.number is not None and row.group in held and (row.key, row.group) not in carried:
            raise Refusal(f"{row.group} is held by an In progress row; a re-cut never reuses its letter and number")

    def owed(tasks):
        return collections.Counter(r.group for r in tasks.remaining + tasks.tracking + tasks.in_progress
                                   if r.number is None)

    was, now = owed(before), owed(after)
    gained = sorted(g for g in held if now[g] > was[g])
    if gained:
        raise Refusal(f"{gained[0]} is held by an In progress row; a re-cut never reuses its letter and number")


# A day session's moves: one issue's row, keyed by its number, with no run

def _checked(text, before=None):
    """The list a write would leave, refused unless `board`'s parser reads it, so the night never stops on it, or,
    given the list `before` it, where it puts a row in a group In progress holds."""
    try:
        groups(parse_tasks(text))
    except Refusal as refusal:
        raise Refusal(f"the list this write leaves is one board refuses: {refusal}") from None
    if before is not None:
        unheld(parse_tasks(before), parse_tasks(text))
    return text


def _in_progress_row(tasks, key, branch=None):
    """`key`'s In progress row; for work with no issue (key None), the owed row whose branch is `branch`."""
    if key is None:
        return next((r for r in tasks.in_progress if r.number is None and row_branch(r) == branch), None)
    return next((r for r in tasks.in_progress if r.key == key), None)


def _key(number):
    return None if number is None else f"#{number}"


def _name(number, branch):
    return f"#{number}" if number is not None else f"the owed work on {branch}"


def _a_day_row(row):
    # A row a /dispatch run moved is that run's to end: its state.json records it, and a day write would orphan that.
    if row.cells[HEADERS["In progress"].index("State")].startswith("dispatched"):
        raise Refusal(f"{row.key} was moved by a /dispatch run, which ends it; a day session changes nothing there")
    return row


def _one_line(value, what):
    if not value.strip() or "|" in value or "\n" in value or "\r" in value:
        raise Refusal(f"{what} {value!r} is not one line of text without a pipe")
    return value.strip()


def start_issue(text, number, branch, worktree, what=None):
    """(the list with `#number` in progress, the Remaining line it left), or (None, None) when this branch holds it.

    The row keeps the group it had in Remaining; an issue with no row starts under `—` with `what` as its text, and
    work with no issue (number None) as `owed (not filed)`, found again by its branch."""
    if not BRANCH_NAME.fullmatch(branch):
        raise Refusal(f"branch {branch!r} is not a branch name")
    if "`" in _one_line(worktree, "worktree"):
        raise Refusal(f"worktree {worktree!r} holds a backtick")
    tasks, key = parse_tasks(text), _key(number)
    held = _in_progress_row(tasks, key, branch)
    if held is not None:
        if row_branch(held) == branch:
            return None, None
        raise Refusal(f"{key} is already in progress as {held.cells[3]}; a second branch starts nothing")
    if key is None:
        if what is None:
            raise Refusal("work with no issue takes --what for its In progress row")
        lines = _lines(text)
        _append(
            lines,
            "In progress",
            [_line(("—", OWED, _one_line(what, "--what"), f"`{branch}`, `{worktree.strip()}`", "started"), _cr(lines))])
        return _checked("\n".join(lines)), None
    for name, bucket in (("Tracking", tasks.tracking), ("Paused", tasks.paused)):
        if any(r.key == key for r in bucket):
            raise Refusal(f"{key} is in {name}; a row moves to In progress only from Remaining")
    source = next((r for r in tasks.remaining if r.key == key), None)
    lines = _lines(text)
    if source is None:
        if what is None:
            raise Refusal(f"{key} has no row in Remaining; give --what for its In progress row")
        group, task = "—", _one_line(what, "--what")
    else:
        group, task = source.group if re.fullmatch(ROW_GROUP.pattern, source.group) else "—", source.cells[TASK]
        _remove(lines, "Remaining", {key})
    _append(
        lines,
        "In progress",
        [_line((group, key, task, f"`{branch}`, `{worktree.strip()}`", "started"), _cr(lines))])
    return _checked("\n".join(lines)), source.line if source else None


def finish_issue(text, number, branch=None):
    """The list without `#number`'s In progress row, or None when it has none: a merge leaves nothing to undo."""
    held = _in_progress_row(parse_tasks(text), _key(number), branch)
    if held is None:
        return None
    return _checked(delete_in_progress(text, {_a_day_row(held).key}))


def return_issue(text, number, saved, issue=None, cells=None, owned=frozenset()):
    """The list with `#number` back where `start` took it from, `saved` being that Remaining line; None when it is
    not in progress. With no saved line, a row written by hand or started with --what, the row goes where `settle`
    adds the live `issue`'s, keeping its text: in the caller's wave and group, or unplaced when it names none."""
    held = _in_progress_row(parse_tasks(text), f"#{number}")
    if held is None:
        return None
    key = _a_day_row(held).key
    cells = _caller_cells(cells)
    lines = _lines(text)
    if saved is None:
        if issue is None:
            raise Refusal(f"{key} has no Remaining line saved by tasks start and is not an issue in this repository; "
                          "it stays In progress")
        target = where(issue)
        if target is None:
            raise Refusal(f"{key} is closed; tasks done {number} ends its row")
        _remove(lines, "In progress", {key})
        _insert(lines, target, _cells_for(target, issue, parse_tasks("\n".join(lines)), cells, held, owned))
        return _checked("\n".join(lines), text)
    if cells:
        raise Refusal(f"{key}'s row goes back as tasks start saved it; --{', --'.join(sorted(cells))} is for a row "
                      "with no saved line")
    _remove(lines, "In progress", {key})
    row = _row("Remaining", saved)
    if row.key != key:
        raise Refusal(f"the row saved for {key} is {row.key}'s")
    # A re-cut since the start may have moved its group, which spans no wave and no model, so the row follows it.
    group = next((g for g in groups(parse_tasks("\n".join(lines))) if g.id == row.group), None)
    kept = list(row.cells)
    if group is not None:
        kept[WAVE], kept[MODEL] = str(group.wave), group.model
    _place(lines, _line(kept, _cr(lines)))
    # A row someone wrote for the issue since its start is a clash `board`'s parser names here.
    return _checked("\n".join(lines), text)


def set_issue_state(text, number, state, branch=None):
    """The list with only `#number`'s State cell changed, or None when it already reads `state`."""
    state = _one_line(state, "state")
    if state.startswith("dispatched"):
        raise Refusal(f"state {state!r} opens on `dispatched`, which marks a /dispatch run's row, no day session's")
    held = _in_progress_row(parse_tasks(text), _key(number), branch)
    if held is None:
        raise Refusal(f"{_name(number, branch)} has no In progress row; tasks start writes one")
    at = HEADERS["In progress"].index("State")
    if _a_day_row(held).cells[at] == state:
        return None
    lines = _lines(text)
    index = next(i for i in _table(lines, _scan(lines), "In progress")[2] if lines[i].rstrip("\r") == held.line)
    lines[index] = _line(held.cells[:at] + (state,) + held.cells[at + 1:], _cr(lines))
    return _checked("\n".join(lines))


# The events that place, move or delete a row by an issue's live state, and the whole-list rebuild

@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    open: bool
    labels: tuple[str, ...]
    # The open items of a `Low findings batch`, None for any other issue.
    items: int | None = None


# The Depends on cell of a row no session has placed yet: free text, so `board` holds it until one does.
UNPLACED = "unplaced: no session has chosen its wave and group"
# The letter a row the helper adds with no group is given, the number the lowest no table holds.
UNPLACED_LETTER = "U"
PAUSED_WHY = "labelled paused; the issue's pause comment says why"
PAUSED_RESUME = "the paused label is removed"
# The cells a caller may give a row `tasks place` or `tasks sync` adds; everything else comes from the issue.
CALLER_CELLS = ("wave", "group", "task", "depends", "model", "conflicts", "why", "resume")
# Set in a /dispatch executor's environment: the dispatcher is the list's one writer while it runs.
DISPATCHED = "HARNESS_DISPATCHED"
# The `tasks` actions that take --run, every one refused under DISPATCHED.
RUN_ACTIONS = ("move", "done", "back", "place", "rewrite", "lift", "split")


def issues_from(data):
    """{number: Issue} from gh-issue-list.sh's JSON, refusing anything that is not that list."""
    if not isinstance(data, list):
        raise Refusal("the issue list is not a list")
    found = {}
    for item in data:
        if not isinstance(item, dict) or not _number(item.get("number")) or not isinstance(item.get("title"), str):
            raise Refusal("the issue list holds an entry that is not an issue")
        labels = item.get("labels") or []
        if not isinstance(labels, list):
            raise Refusal(f"#{item['number']}'s labels are not a list")
        names = (label.get("name") if isinstance(label, dict) else label for label in labels)
        # GitHub's label names are case-insensitive, so `Paused` files a row as `paused` does.
        names = (name.casefold() if isinstance(name, str) else name for name in names)
        found[item["number"]] = Issue(
            item["number"],
            item["title"],
            item.get("state") == "OPEN",
            tuple(name for name in names if isinstance(name, str) and name))
    return found


def where(issue):
    """The section an issue's row belongs in, or None for a closed one, which has no row."""
    if not issue.open:
        return None
    if "paused" in issue.labels:
        return "Paused"
    return "Tracking" if "tracking" in issue.labels else "Remaining"


def _piped(text):
    # A title or a label can hold a pipe, which would split the row; `_cells` reads an escaped one as text.
    return text.replace("|", "\\|")


def _title_cell(title):
    text = " ".join(title.split())
    if not text:
        raise Refusal("the issue's title is empty")
    return _piped(text)


ITEM_COUNT = re.compile(r" \(\d+ open items?\)$")


def _counted(task, issue):
    """The *Task* cell with a batch's open items counted at its end, in place of an earlier count."""
    return task if issue.items is None else f"{ITEM_COUNT.sub('', task)} ({_items(issue.items)})"


def _caller_cells(cells):
    cells = {k: v for k, v in (cells or {}).items() if v is not None}
    unknown = set(cells) - set(CALLER_CELLS)
    if unknown:
        raise Refusal(f"no cell named {', '.join(sorted(unknown))}")
    checked = {k: _one_line(str(v), f"--{k}") for k, v in cells.items()}
    if "wave" in checked and not re.fullmatch(r"\d+", checked["wave"]):
        raise Refusal(f"--wave {checked['wave']!r} is not a number")
    if "group" in checked and not re.fullmatch(ROW_GROUP.pattern, checked["group"]):
        raise Refusal(f"--group {checked['group']!r} is not a group id")
    if "model" in checked and checked["model"] not in MODELS:
        raise Refusal(model_problem(checked["model"]))
    if "depends" in checked:
        _known_form(checked["depends"])
    return checked


def _rows(tasks):
    return tasks.in_progress + tasks.remaining + tasks.tracking + tasks.paused


def unplaced(tasks):
    """The Remaining rows a filing helper added that no session has placed: `board` never launches one."""
    return [r for r in tasks.remaining if r.number is not None and UNPLACED in r.cells[DEPENDS]]


def _beside_mark(row):
    """What an unplaced row depends on beside its mark, or `none`."""
    return _unmarked(row.cells[DEPENDS], re.escape(UNPLACED))


def to_place(text, open_issues, holds=None, scope=("", None)):
    """One line per issue a night places after an exit, by number: each open one with no row, and each row a filing
    helper left unplaced but for a closed issue's, which an issue filed after `open_issues` was read keeps, with what it
    depends on already, which the night's own cell would replace unseen. One with no
    row that `holds` names prints held, with the groups it waits on, so it never launches ahead of the merge it builds
    on. One `HEAVY` rows of `scope`, (slug, {slug: Tasks}) from `scope_lists`, wait on is flagged for splitting."""
    tasks = parse_tasks(text)
    known = getattr(open_issues, "known", None)
    closed = frozenset() if known is None else known - open_issues
    holds = holds or {}
    found = {n: f"#{n}: held until {', '.join(holds[n])} exit" if n in holds else f"#{n}: no row"
             for n in set(open_issues) - {r.number for r in _rows(tasks)}}
    for r in unplaced(tasks):
        if r.number not in closed:
            depends = _beside_mark(r)
            waits = f"; depends on {depends}" if depends != "none" else ""
            found[r.number] = f"#{r.number}: unplaced as {r.group}{waits}"
    slug, lists = scope
    weights = Weights({**(lists or {}), slug: tasks}, {(slug, number) for number in found})
    for number in found:
        weight = weights.of(slug, [number])
        if weight.cross + weight.same >= HEAVY:
            found[number] += (f"; heavy: {weight.cross + weight.same} open wait on it, {weight.cross} in other "
                              f"repositories, chain {weight.chain}: split it where its parts stand alone")
    return [found[n] for n in sorted(found)]


def _fresh_group(tasks):
    held = {r.group for r in _rows(tasks) if r.group}
    k = 1
    while f"{UNPLACED_LETTER}{k}" in held:
        k += 1
    return f"{UNPLACED_LETTER}{k}"


def _cells_for(section, issue, tasks, cells, old=None, owned=frozenset()):
    """The cells of `issue`'s row in `section`: the caller's first, then what the row had in Remaining or Tracking,
    then what the issue says. A row nobody placed waits as unplaced, and a `question` as OWNER. A title neither the
    owner nor an admitted workflow wrote never reaches the list, which the dispatcher reads: the cell says whose it is
    instead."""
    labels = _piped(", ".join(issue.labels)) or "none"
    title = _title_cell(issue.title) if issue.number in owned else f"Issue #{issue.number}, {NOT_OWNERS}"
    task = _counted(cells.get("task") or (old.cells[TASK_AT[old.section]] if old else title), issue)
    if section == "Paused":
        return str(issue.number), task, labels, cells.get("why", PAUSED_WHY), cells.get("resume", PAUSED_RESUME)
    kept = old if old is not None and old.section in ("Remaining", "Tracking") else None
    waves = [r.wave for r in tasks.remaining + tasks.tracking if r.wave is not None]
    group = cells.get("group") or (kept.group if kept else None)
    fresh = section == "Remaining" and not (group and re.fullmatch(ROW_GROUP.pattern, group))
    if fresh:
        group = _fresh_group(tasks)
    existing = next((g for g in groups(tasks) if g.id == group), None) if section == "Remaining" else None
    # A group never spans a wave, so a row joining one already in Remaining takes its wave unless the caller names one.
    wave = cells.get("wave") or (str(existing.wave) if existing else str(kept.wave) if kept
                                 else str(max(waves, default=1)))
    # A group the helper made up is no session's placement, so the row waits until one regroups it, whatever else it
    # depends on: only a group the caller chose ends that wait.
    before = kept.cells[DEPENDS] if kept else "none"
    waits = not cells.get("group") and (fresh or UNPLACED in before)
    depends = cells.get("depends") or (before if waits else _unmarked(before, re.escape(UNPLACED)))
    if waits and UNPLACED not in depends:
        depends = _beside(UNPLACED, depends)
    if "question" in issue.labels and not OWNER.search(depends):
        depends = _beside("OWNER", depends)
    model = cells.get("model") or (existing.model if existing else None) or (kept.cells[MODEL] if kept else None)
    if section == "Remaining" and model not in MODELS:
        model = "Opus"
    return (
        wave,
        group or "—",
        str(issue.number),
        task,
        labels,
        depends,
        model or "—",
        cells.get("conflicts") or (kept.cells[CONFLICTS] if kept else "none"))


def _insert(lines, section, cells):
    line = _line(cells, _cr(lines))
    if section == "Paused":
        _append(lines, section, [line])
    else:
        _place(lines, line, section)


def drop_gone(text, number):
    """The list without the row of `#number`, which the whole issue list does not hold, a deleted issue's; None where it
    has no row. An In progress one is its session's to end with `done`."""
    row = next((r for r in _rows(parse_tasks(text)) if r.number == number), None)
    if row is None:
        return None
    if row.section == "In progress":
        _a_day_row(row)
        raise Refusal(f"#{number} is not an issue in this repository; tasks done {number} ends its In progress row")
    lines = _lines(text)
    _remove(lines, row.section, {row.key})
    return _checked("\n".join(lines), text)


def _rewrite_cells(text, row, issue, cells, owned):
    """(the list with the caller's `cells` written on `row`, which stays in its section, and what each changed cell
    was), or (None, why nothing was). *Labels* is GitHub's, as in any row the helper writes."""
    section, columns = row.section, HEADERS[row.section]
    other = ("why", "resume") if section != "Paused" else ("wave", "group", "depends", "model", "conflicts")
    stray = [name for name in other if name in cells]
    if stray:
        raise Refusal(f"{row.key} is in {section}, whose rows have no cell for --{', --'.join(stray)}")
    lines = _lines(text)
    index = next(i for i in _table(lines, _scan(lines), section)[2] if lines[i].rstrip("\r") == row.line)
    rest = lines[:index] + lines[index + 1:]
    _remove(lines, section, {row.key})
    if section == "Paused":
        cells = {"why": row.cells[3], "resume": row.cells[4], **cells}
    new = list(_cells_for(section, issue, parse_tasks("\n".join(lines)), cells, row, owned))
    # The same number however the row spells it, so its spelling is no change.
    new[NUMBER_AT[section]] = row.cells[NUMBER_AT[section]]
    was = [f"{name} was {old!r}" for name, old, now in zip(columns, row.cells, new) if old != now]
    asks = ("; it is labelled question, so its Depends on keeps OWNER"
            if "question" in issue.labels and "depends" in cells and not OWNER.search(cells["depends"]) else "")
    if section == "Remaining" and "depends" in cells and UNPLACED in new[DEPENDS] and UNPLACED not in cells["depends"]:
        asks += "; no --group is given, so it stays unplaced"
    if not was:
        return None, f"{row.key} is already in {section} with those cells{asks}"
    if section == "Paused" or list(row.cells[:TASK_AT[section] - 1]) == new[:TASK_AT[section] - 1]:
        lines = rest[:index] + [_line(new, _cr(rest))] + rest[index:]
    else:
        _insert(lines, section, new)
    return _checked("\n".join(lines), text), f"changed {row.key} in {section}: {'; '.join(was)}{asks}"


def settle(text, issue, cells=None, new=False, owned=frozenset()):
    """(the list with `issue`'s row where its live state puts it, what was done), or (None, why nothing was).

    A closed issue's row is deleted; an open one's added, or moved by its labels, and one already in its section takes
    the `cells` given. An In progress row is its session's
    to end with `done` or `back`, so nothing here moves it (spec section 4). `new` is a filing: a row there is refused."""
    cells = _caller_cells(cells)
    tasks, key = parse_tasks(text), f"#{issue.number}"
    row = next((r for r in _rows(tasks) if r.key == key), None)
    target = where(issue)
    if new and row is not None:
        raise Refusal(f"{key} already has a row in {row.section}; tasks sync moves it")
    if new and target is None:
        raise Refusal(f"{key} is closed, so it has no row")
    lines = _lines(text)
    if row is not None and row.section == "In progress":
        return None, f"{key} is in progress; its row stays until the work ends with tasks done or back"
    if target is None:
        if row is None:
            return None, f"{key} is closed and has no row"
        _remove(lines, row.section, {key})
        return _checked("\n".join(lines), text), f"deleted {key} from {row.section}: the issue is closed"
    if row is not None and row.section == target and cells:
        return _rewrite_cells(text, row, issue, cells, owned)
    if row is not None and row.section == target:
        at = TASK_AT[target]
        task = _counted(row.cells[at], issue)
        if task == row.cells[at]:
            return None, f"{key} is already in {target}"
        index = next(i for i in _table(lines, _scan(lines), target)[2] if lines[i].rstrip("\r") == row.line)
        lines[index] = _line(row.cells[:at] + (task,) + row.cells[at + 1:], _cr(lines))
        return _checked("\n".join(lines), text), f"counted {key}'s items: {_items(issue.items)}"
    if row is not None:
        _remove(lines, row.section, {key})
        tasks = parse_tasks("\n".join(lines))
    _insert(lines, target, _cells_for(target, issue, tasks, cells, row, owned))
    done = f"moved {key} from {row.section} to {target}" if row else f"added {key} to {target}"
    return _checked("\n".join(lines), text), done


DEPENDS_HEADING = re.compile(r"#{1,6}[ \t]+depends on:?[ \t#]*", re.IGNORECASE)
# What stands between two entries of a *Depends on* cell, kept as written where an entry beside it goes.
BETWEEN = re.compile(r"(\s*[;,]\s*|\s+and\s+)")
# The words a reference is written with and no reason of a session's: `after #n` says no more than `#n`.
REF_WORDS = re.compile(r"(?:\b(?:after|waits on|wait on|waiting on|blocked by|depends on)\b|[\s.])*", re.IGNORECASE)


def section_refs(text, slug):
    """The issues `text`'s *Depends on* sections name, as `_refs` reads a cell, or None where it has no such section."""
    # At call time: a workflow and a script's suite take this module without that one.
    from issue_decisions import ANY_HEADING, fenced
    lines = [line.rstrip("\r") for line in text.split("\n")]
    code, inside, found = fenced(lines)[0], False, None
    for i, line in enumerate(lines):
        if i in code:
            continue
        if ANY_HEADING.match(line):
            inside = bool(DEPENDS_HEADING.fullmatch(line))
            found = set() if inside and found is None else found
        elif inside:
            found |= _named(line, slug)
    return found


def _without_refs(cell, gone, slug):
    """`cell` less each entry that is a reference of `gone` and nothing more. An entry holding other words is a
    session's, and is kept whole, and so is its reason, after `none` where nothing else is left."""
    parts = BETWEEN.split(cell)
    judged = iter([each for part, each in _split_depends(cell)])
    reason, kept = not next(judged, True), []
    for before, entry in zip(["", *parts[1::2]], parts[::2]):
        if ";" in before and entry.strip():
            reason = not next(judged, True)
        named = _named(entry, slug)
        words = ISSUE_REF.sub(" ", FOREIGN_REF.sub(" ", entry))
        if reason or not (named and named <= gone and REF_WORDS.fullmatch(words)):
            kept.append((before, entry, reason))
    result = "".join((before if i else "") + entry for i, (before, entry, _) in enumerate(kept)) or "none"
    if kept and kept[0][2]:
        result = f"none; {result}"
    # `after 71, 72` reads apart as it does not together, so a cell that loses more than was asked is left alone.
    return result if _refs(result, slug) - gone == _refs(cell, slug) - gone else cell


def settle_depends(text, sections, slug, is_open=lambda _ref: True):
    """(the list less each dependency a row copied from its issue and the issue has dropped, a line per one, a line per
    other open one the two disagree on). `sections` is {issue: its texts, newest first}. One an earlier text's section
    named was copied from it; one none ever named a session wrote, and it stays. An issue whose texts never had the
    section says nothing."""
    notes, kept = [], []

    def shown(ref):
        return f"#{ref[1]}" if ref[0] == slug else f"{ref[0]}#{ref[1]}"
    lines = _lines(text)
    for section in ("Remaining", "Tracking"):
        for i in _table(lines, _scan(lines), section)[2]:
            row = _row(section, lines[i])
            texts = [section_refs(each, slug) for each in sections.get(row.number, ())]
            if all(each is None for each in texts):
                continue
            named, once = texts[0] or set(), set().union(*(each or () for each in texts[1:]))
            cell = row.cells[DEPENDS]
            held = _refs(cell, slug)
            result = _without_refs(cell, (held & once) - named, slug)
            left = _refs(result, slug)
            if result != cell:
                cells = list(row.cells)
                cells[DEPENDS] = result
                lines[i] = _line(cells, _cr([lines[i]]))
            for ref in sorted(held - named):
                if ref not in left:
                    notes.append(f"dropped {shown(ref)} from {row.key}'s Depends on: its issue named it there and no "
                                 "longer does")
                elif not is_open(ref):
                    continue
                elif ref in once:
                    kept.append(f"kept {shown(ref)} in {row.key}'s Depends on: its issue no longer names it there, but "
                                "the cell gives it words of a session's")
                else:
                    kept.append(f"kept {shown(ref)} in {row.key}'s Depends on: a session wrote it, its issue never "
                                "named it there")
            kept.extend(f"{row.key}'s issue depends on open {shown(ref)}, which its row does not name"
                        for ref in sorted(named - held) if ref != (slug, row.number) and is_open(ref))
    return _checked("\n".join(lines), text) if notes else text, notes, kept


def odd_depends(tasks, today):
    """A line for each row whose *Depends on* a session has to settle: one that is none of the known forms, and one
    whose date to look again on has come, which no longer holds the row though nobody has looked."""
    found = []
    for row in tasks.remaining + tasks.tracking:
        cell = row.cells[DEPENDS]
        why = depends_problem(cell)
        if why:
            found.append(f"{row.key}'s Depends on {cell!r} is written the old way, {why}: {KNOWN_FORMS}")
            continue
        dates, reason = DATE.findall(_judged(cell)), depends_reason(cell)
        if (row.section == "Remaining" and dates and reason and not OWNER.search(cell) and OWNERS_LABEL not in _labels(row)
                and all(date.fromisoformat(text) <= today for text in dates)):
            found.append(f"{row.key}'s date to look again on, {max(dates)}, has come: {reason}; set the next date, or take "
                         "this one out where that wait is over")
    return found


def reconcile(
    text,
    issues,
    merged=lambda _branch: False,
    owned=frozenset(),
    ends=lambda _row: None,
    depends=lambda text: (text, [], []),
    today=None
):
    """(the list with every deterministic rule applied, one line per change, one per row left for a person).

    `issues` is every issue; `merged(branch)` whether its pull request merged; `owned` the issues `gh-issue-owned.sh`
    names, whose titles alone a new row may carry; `ends(row)` how the run that moved a row ends it, or None while its
    executor works; `depends` is `settle_depends` over what the issues say, last. `today` is `odd_depends`'."""
    notes, kept = [], []
    tasks = parse_tasks(text)
    # In progress is never rebuilt: each row is its session's or its run's to end, so a stale one is only named.
    for row in tasks.in_progress:
        if row.cells[HEADERS["In progress"].index("State")].startswith("dispatched"):
            # An open issue's is its run's to end; a closed one's may outlive a run that stopped before ending it.
            how = ends(row) if row.number in issues and not issues[row.number].open else None
            if how:
                kept.append(f"kept {row.key} in In progress: the issue is closed; {how}")
            continue
        branch = row_branch(row)
        if row.number is None:
            if branch and merged(branch):
                kept.append(f"kept the owed row on {branch} in In progress: its pull request merged; "
                            f"tasks done owed --branch {branch} ends it")
        elif row.number not in issues:
            kept.append(f"kept {row.key} in In progress: no such issue here")
        elif not issues[row.number].open:
            kept.append(f"kept {row.key} in In progress: the issue is closed; tasks done {row.number} ends it")
        elif branch and merged(branch):
            kept.append(f"kept {row.key} in In progress: its pull request merged and the issue is open; "
                        "tasks back or close the issue")
    for section in ("Remaining", "Tracking", "Paused"):
        for row in getattr(parse_tasks(text), section.lower().replace(" ", "_")):
            if row.number is None:
                continue
            if row.number not in issues:
                kept.append(f"kept {row.key} in {section}: no such issue here; tasks sync {row.number} deletes its row")
                continue
            result, done = settle(text, issues[row.number], owned=owned)
            if result is not None:
                text = result
                notes.append(done)
    present = {r.number for r in _rows(parse_tasks(text))}
    for number in sorted(n for n, issue in issues.items() if issue.open and n not in present):
        text, done = settle(text, issues[number], new=True, owned=owned)
        notes.append(f"{done}{', unplaced' if where(issues[number]) == 'Remaining' else ''}")
    text, dropped, differ = depends(text)
    return text, notes + dropped, kept + differ + (odd_depends(parse_tasks(text), today) if today else [])


def _same_issues(before, after):
    """Refuse a rewrite that adds, drops or moves an issue's row: GitHub decides those, through `settle` and
    `reconcile`. An owed row has no issue to read, so a rewrite may add, drop or reword one."""
    for name in ("Remaining", "Tracking", "Paused"):
        attr = name.lower()
        was = {r.key for r in getattr(before, attr) if r.number is not None}
        now = {r.key for r in getattr(after, attr) if r.number is not None}
        if was != now:
            raise Refusal(f"the rewrite adds, drops or moves {', '.join(sorted(was ^ now))} in {name}; "
                          "tasks sync and reconcile do that from GitHub")


def rewrite_day(live, read, rebuilt):
    """A session's regrouping of the list, refused unless it starts from the list as it is, each issue's row stays in
    its section and In progress is as it was: a rewrite re-cuts waves, groups and cells, and only `settle` and
    `reconcile` add, move or delete."""
    if live != read:
        raise Refusal("the task list changed since the --read copy was taken; copy it again and regroup from that")
    cr = _cr(_lines(live))
    rebuilt = rebuilt.replace("\r\n", "\n").replace("\n", cr + "\n")
    before, after = parse_tasks(live), parse_tasks(rebuilt)
    _checked(rebuilt, live)
    _known_forms(after)
    if sorted(r.line for r in before.in_progress) != sorted(r.line for r in after.in_progress):
        raise Refusal("the rewrite changes In progress; its rows change only through start, state, done and back")
    _same_issues(before, after)
    return None if rebuilt == live else rebuilt


# What `tasks init` puts above the sections: where the rules are, never the rules themselves.
PREAMBLE = (
    "# Task list",
    "",
    "Written only through `dispatch_board.py tasks`; the shape and the rules are "
    "`docs/harness/task-list.md`.",
    "")
EMPTY = "\n".join((*PREAMBLE, *(part for name in SECTIONS for part in (f"## {name}", "", "none", "")))).rstrip("\n") \
    + "\n"


def init(text):
    """An empty list, or `text` with whatever sits above its first section replaced by the preamble."""
    if text is None:
        return EMPTY
    lines = _lines(text)
    first = _scan(lines)[SECTIONS[0]][0]
    cr = _cr(lines)
    result = "\n".join([line + cr for line in PREAMBLE] + lines[first:])
    parse_tasks(result)
    return None if result == text else _checked(result)


def _read_or_refuse(path):
    try:
        return _read(path)
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(f"could not read {path}: {error}") from None


# How many times a day write starts again from a list another session changed under it.
SWAP_TRIES = 5


def _swap(path, edit):
    """Write `edit`'s result over the list, unless the file changed since it was read: then the edit starts again
    from the fresh copy. That narrows the window another writer's edit is lost in to the moment between the last
    compare and the replace; it does not close it. False: nothing to do."""
    for _ in range(SWAP_TRIES):
        text = _read_or_refuse(path)
        result = edit(text)
        if result is None:
            return False
        if _read_or_refuse(path) != text:
            continue
        _write(path, result)
        return True
    raise Refusal(f"{path} changed under another writer {SWAP_TRIES} times running; nothing was written")


def main_checkout(root):
    return Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).parent


def task_list(root):
    """The path `.harness/config.json` names under `task_list`, in the main checkout's parent, from any worktree."""
    main = main_checkout(root)
    config = main / ".harness" / "config.json"
    try:
        name = json.loads(_read(config)).get("task_list")
    except (OSError, ValueError, AttributeError) as error:
        raise Refusal(f"could not read task_list from {config}: {error}") from None
    if not isinstance(name, str) or not name.strip():
        raise Refusal(f"{config} names no task_list")
    return main.parent / name


def _issue(value):
    found = re.fullmatch(r"#?([1-9]\d{0,6})", value)
    if not found:
        raise Refusal(f"{value!r} is not an issue number")
    return int(found.group(1))


def _work(value):
    """An issue number, or None for `owed`: work with no issue, which its branch names instead."""
    return None if value == "owed" else _issue(value)


def _whole_list(args, path, issues_source, merged_source, owned_source, sections_source):
    """init, reconcile and rewrite: the commands that read or rebuild the whole list rather than one issue's row."""
    if args.action == "init":
        if not path.exists():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise Refusal(f"could not make {path.parent}: {error}") from None
            _write(path, EMPTY)
            print(f"wrote an empty list at {path}")
            return
        wrote = _swap(path, init)
        print("replaced the text above the sections" if wrote else "the list already opens on the preamble")
        return
    if args.action == "rewrite":
        if args.read is None:
            raise Refusal("tasks rewrite without --run takes --read, the copy of the list the new one was made from")
        read, source = _read_or_refuse(args.read), _read_or_refuse(args.source)
        if Path(args.read).resolve() == path.resolve():
            raise Refusal(f"{args.read} is the list itself; --read takes the copy the new one was made from")
        wrote = _swap(path, lambda text: rewrite_day(text, read, source))
        print("rewrote the list" if wrote else "the rewrite matches the list; nothing written")
        return
    # Its runs' state.json files are dispatch_run's, which imports this module, so it is reached at call time.
    from dispatch_run import row_end
    issues, owned, notes = issues_source(), owned_source(), []
    # A stranger's section may name any number of repositories, each a read here and a line the dispatcher reads.
    sections = {number: texts for number, texts in sections_source().items() if number in owned}
    try:
        slug = _own_slug(main_checkout("."))
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        # Its own issues are still told by a bare #n; only one written with the repository's name is not.
        slug = ""

    @functools.cache
    def is_open(ref):
        if ref[0] == slug:
            # A number no issue holds is a pull request's or a typo, which a row naming it would wait on for good.
            return ref[1] in issues and issues[ref[1]].open
        return foreign_state(".", *ref) == "OPEN"

    def edit(text):
        result, done, kept = reconcile(
            text,
            issues,
            merged_source,
            owned,
            lambda row: row_end(main_checkout("."), path, row),
            lambda text: settle_depends(text, sections, slug, is_open),
            date.today())
        notes[:] = done + kept
        return result if result != text else None
    _swap(path, edit)
    print("\n".join(notes) or "the list already matches GitHub; nothing written")


def _day_command(args, issues_source, merged_source, owned_source, sections_source):
    # The settings base grants every session these prefixes, so the run-less forms write only the list the config
    # names. The same `done`, `back`, `place` and `rewrite` prefixes reach the --run forms, which refuse without the
    # run's state.json, and refuse under the executor's mark in `main`.
    if getattr(args, "tasks", None) or args.root != ".":
        raise Refusal(f"tasks {args.action} without --run writes only the list .harness/config.json names; "
                      "it takes no --tasks or --root")
    # Present at all is set: an empty value is still the dispatcher's mark, never a way past it.
    if DISPATCHED in os.environ:
        raise Refusal("a /dispatch executor writes no task list: the dispatcher is its one writer, and places what "
                      "the result's filed names")
    path = task_list(".")
    if args.action in ("init", "reconcile", "rewrite"):
        _whole_list(args, path, issues_source, merged_source, owned_source, sections_source)
        return
    if args.action in ("place", "sync"):
        number = _issue(args.issue)
        issues = issues_source()
        issue = issues.get(number)
        cells = {name: getattr(args, name, None) for name in CALLER_CELLS}
        if issue is None:
            # gh-issue-list.sh refuses a list that may be cut, but one with nothing in it says nothing of any row.
            if args.action == "sync" and issues and not any(cells.values()) and _swap(
                    path,
                    lambda text: drop_gone(text, number)):
                print(f"deleted #{number}: no such issue here")
                return
            raise Refusal(f"#{number} is not an issue in this repository")
        owned, said = owned_source(), []

        def settled(text):
            result, done = settle(text, issue, cells, new=args.action == "place", owned=owned)
            said[:] = [done]
            return result
        wrote = _swap(path, settled)
        print(said[0] if wrote else f"{said[0]}; nothing written")
        return
    number = _work(args.issue)
    branch = getattr(args, "branch", None)
    if number is None:
        if args.action == "back":
            raise Refusal("work with no issue has no wave to go back to; tasks done owed --branch ends its row")
        if not branch:
            raise Refusal(f"tasks {args.action} owed takes --branch, the branch its row names")
        where_ = f"the owed work on {branch}"
        if args.action == "state":
            wrote = _swap(path, lambda text: set_issue_state(text, None, args.text, branch))
            print(f"{where_} reads {args.text.strip()!r}" if wrote else f"{where_} already reads that; nothing written")
        elif args.action == "done":
            wrote = _swap(path, lambda text: finish_issue(text, None, branch))
            print(f"done {where_}" if wrote else f"{where_} has no In progress row; nothing written")
        else:
            wrote = _swap(path, lambda text: start_issue(text, None, branch, args.worktree, args.what)[0])
            print(f"started {where_}" if wrote else f"{where_} is already in progress; nothing written")
        return
    # What `start` took out of Remaining, kept beside the list so `back` puts the whole row back, cells and all.
    saved = path.with_name(f"{path.stem}.started") / f"{number}.md"
    if args.action == "start":
        try:
            saved.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise Refusal(f"could not make {saved.parent}: {error}") from None
        took = [None]

        def edit(text):
            result, took[0] = start_issue(text, number, args.branch, args.worktree, args.what)
            return result
        # The row is saved only once the list holds this start: a session that loses the race to another branch
        # refuses inside `_swap`, and a file it wrote or removed on the way would be the winner's only copy.
        wrote = _swap(path, edit)
        if wrote and took[0] is not None:
            try:
                _write(saved, took[0])
            except Refusal as error:
                raise Refusal(f"started #{number}, but its Remaining row was not kept, so tasks back will place it "
                              f"from the live issue and its cells are lost: {error}") from None
        print(f"started #{number}" if wrote else f"#{number} is already in progress on {args.branch}; nothing written")
        return
    if args.action == "state":
        wrote = _swap(path, lambda text: set_issue_state(text, number, args.text))
        print(f"#{number} reads {args.text.strip()!r}" if wrote else f"#{number} already reads that; nothing written")
        return
    if args.action == "done":
        wrote = _swap(path, lambda text: finish_issue(text, number))
    else:
        line = _read_or_refuse(saved).rstrip("\r\n") if saved.is_file() else None
        # With no saved line the row is placed from the live issue, as `tasks place` would place it.
        issue, owned = (None, frozenset()) if line is not None else (issues_source().get(number), owned_source())
        cells = _cells_given(args)
        wrote = _swap(path, lambda text: return_issue(text, number, line, issue, cells, owned))
    if wrote or args.action == "done":
        with contextlib.suppress(FileNotFoundError):
            saved.unlink()
    if wrote and args.action == "back" and line is None:
        # No saved line: say where the row landed, so a row left unplaced is named for regrouping.
        row = next((r for r in _rows(parse_tasks(_read_or_refuse(path))) if r.key == f"#{number}"), None)
        if row is not None:
            waits = ("; it waits unplaced until a session regroups it"
                     if row.section == "Remaining" and UNPLACED in row.cells[DEPENDS] else "")
            print(f"back #{number}: no saved line, placed in {row.section} as {row.group or '—'}{waits}")
            return
    print(f"{args.action} #{number}" if wrote else f"#{number} has no In progress row; nothing written")


# Command line

# Windows refuses a replace while any other handle on the target withholds delete sharing, which Python's own `open`
# always does, so a process reading the file for a moment fails the write with ERROR_ACCESS_DENIED or
# ERROR_SHARING_VIOLATION. The replace is tried again this many times, this far apart, before that is a refusal, and so
# is a read, which meets the same refusal where it lands inside another process's replace.
REPLACE_TRIES = 10
REPLACE_PAUSE = 0.1
HELD_OPEN = (5, 32)


def _read(path):
    for attempt in range(1, REPLACE_TRIES + 1):
        try:
            with open(path, encoding="utf-8", newline="") as handle:
                return handle.read()
        except PermissionError:
            # `open` gives no winerror, so a directory, refused the same way, is told apart here.
            if os.name != "nt" or attempt == REPLACE_TRIES or os.path.isdir(path):
                raise
        time.sleep(REPLACE_PAUSE)


def _replace(source, target):
    for attempt in range(1, REPLACE_TRIES + 1):
        try:
            os.replace(source, target)
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in HELD_OPEN or attempt == REPLACE_TRIES:
                raise
        time.sleep(REPLACE_PAUSE)


def _write(path, text):
    temporary = f"{path}.{os.getpid()}.tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        _replace(temporary, path)
    except OSError as error:
        # A lock that outlasted every try, or any other failure: the target keeps its old text.
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise Refusal(f"could not write {path}: {error}") from None


def _kept(cache, number, now):
    """The run's copy of an issue's text in `cache`, or None without one or once the issue moved past it."""
    copy, stamp = cache / f"{number}.txt", cache / f"{number}.updated"
    return _read(copy) if copy.is_file() and (now is None or (stamp.is_file() and _read(stamp) == now)) else None


# How gh answers for an issue that is deleted, or a number no issue holds.
ISSUE_GONE = re.compile(r"HTTP 410|Could not resolve to an? issue|issue was deleted", re.IGNORECASE)


def _bodies(tasks, run, fetch, updated=None):
    """Each row's issue text, from the run's copy while the list's `updatedAt` for it is the one the copy was read
    at, and read again once it moves: an edit made during the night, adding a file another group claims, reaches the
    next launch decision. A source that gives no `updatedAt` keeps the copy as it was read."""
    numbers = sorted({r.number for r in tasks.remaining + tasks.in_progress if r.number is not None})
    cache = Path(run) / "bodies" if run else None
    updated = updated or {}
    found = {}
    for n in numbers:
        cached = cache / f"{n}.txt" if cache else None
        stamp = cache / f"{n}.updated" if cache else None
        now = updated.get(n)
        kept = _kept(cache, n, now) if cache else None
        if kept is not None:
            found[n] = kept
            continue
        try:
            found[n] = fetch(n)
        except Refusal as refused:
            if type(refused) is Refusal and ISSUE_GONE.search(str(refused)):
                raise Refusal(f"{refused}; if #{n} was deleted, tasks sync {n} deletes its row") from None
            raise
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            earlier = cache / f"{n}.earlier.txt"
            old = _read(cached) if cached.is_file() else None
            if old is not None and old != found[n]:
                _write(earlier, (_read(earlier) + TEXT_BREAK if earlier.is_file() else "") + old)
            _write(cached, found[n])
            if now is not None:
                _write(stamp, now)
    return found


def _every_text(run, bodies):
    """The bodies a running claim is read from: each with every earlier text the run read of it, so an edit made
    while an executor works can widen the paths that executor holds but never narrow them."""
    cache = Path(run) / "bodies" if run else None
    if cache is None:
        return bodies
    earlier = {n: cache / f"{n}.earlier.txt" for n in bodies}
    return {n: f"{text}{TEXT_BREAK}{_read(earlier[n])}" if earlier[n].is_file() else text
            for n, text in bodies.items()}


# A blank line is a `BLOCK_BREAK`, so each joined text pairs its own backticks: an unclosed one in the newer text
# cannot shift the spans of the one before it and drop a path it named. The form feed tells the break from a blank
# line of a body's own, so `issue_paths` can judge each text alone.
TEXT_BREAK = "\n\n\f\n\n"


def _low(row, open_issues):
    """Whether the row's issue is labelled `low`: by GitHub where the list gives its labels, else by the cell, which
    may be behind GitHub."""
    live = getattr(open_issues, "labels", {}).get(row.number)
    return "low" in ({label.strip().casefold() for label in row.cells[LABELS].split(",")} if live is None else live)


def _held(tasks, bodies, branch_source, narrow=None, current=None):
    """Each In progress row's claim, with the row. A row of a group in `narrow`, {group id: paths}, whose executor has
    a branch, claims those paths and what `current`, the bodies as they read now, name, rather than `bodies`, which
    keep every earlier text a running claim was read from before its executor had a branch."""
    claims, narrow = [], narrow or {}
    for row in tasks.in_progress:
        if row.group in narrow:
            claims.append((in_progress_claim(row, bodies if current is None else current, narrow[row.group]), row))
            continue
        branch = row_branch(row)
        claims.append((in_progress_claim(row, bodies, branch_source(branch) if branch else frozenset()), row))
    return claims


def _resume_held(gid, resume, why):
    """`board`'s line for a group that goes on where it stopped, `resume` its (line, worktree), and is not ready."""
    line, worktree = resume
    held_by = {"approved": "approval", "green": "green", "yielded": "yield"}.get(line.split()[0], "resume")
    return f"{held_by} held {worktree}: {gid} is not ready: {why}"


def board(
    text,
    today,
    bodies,
    open_issues,
    branch_source=lambda _branch: frozenset(),
    berserk=False,
    kept=frozenset(),
    *,
    owned,
    resumed=None,
    restored=None,
    held_bodies=None,
    narrow=None,
    running=None,
    yielded=None,
    mode="economy",
    waiting=None,
    landing=(),
    reserved=None,
    red=frozenset()
):
    """One line per Remaining group, then a `low batch` line per wave and model where two or more groups, each ready,
    free and labelled `low`, may share one, a `Low findings batch` never among them, then, from `resumed` (group id to
    its line and its worktree), that line for each such group that is ready and a `resume held` or like one for each
    that is not. `narrow` is `_held`'s and `running` `dispatch_run.running_holds`', so a group holds here what `wake`
    holds it to by `mode`, as do `pick`'s `landing` and `reserved`, {group id: paths}, which bar all but the fix of `red`."""
    tasks = parse_tasks(text)
    held = _held(tasks, bodies if held_bodies is None else held_bodies, branch_source, narrow, bodies)
    out, resumed, ready_resumed, lows, reserved = [], resumed or {}, [], {}, reserved or {}
    ready_map = ready_groups(groups(tasks), owned, open_issues, today, berserk, kept, restored, resumed, mode, waiting)
    gone_on = {**reserved, **(yielded or {})}
    kept = [(group_claim(g, bodies, reserved[g.id], True), g.id, _own_issues(g)) for g in groups(tasks)
            if g.id in reserved and ready_map[g.id] == (False, (waiting or {}).get(g.id))]
    for group in groups(tasks):
        # A stranger's group never launches, so nothing is read from the text of its issues.
        if strangers(group, owned):
            out.append(f"{group.id} | wave {group.wave} | not ready: {ready_map[group.id][1]} | no claim read")
            if group.id in resumed:
                ready_resumed.append(_resume_held(group.id, resumed[group.id], ready_map[group.id][1]))
            continue
        # `yielded`: the paths a group that gave its seat up claims beside its texts, as `wake` reads it.
        claim = group_claim(group, bodies, gone_on.get(group.id, frozenset()), group.id in gone_on)
        ok, why = ready_map[group.id]
        lifted = released([group], {group.id: (ok, why)}, open_issues, today, restored).get(group.id)
        own = _own_issues(group)
        # A running group's recorded rows hold first, as `wake` reads them, then each In progress row.
        holders = [(c, gid, issues) for gid, (c, issues) in (running or {}).items()]
        holders += [(c, c.ident or r.key, set(c.issues)) for c, r in held]
        fixes = len(red) == 1 and own == red
        holders += [each for each in kept if each[1] != group.id and not each[0].unknown and not fixes]
        by = next(
            (who for c, who, issues in holders
             if group.id not in landing and MODES[mode](claim, group.id, own, c, who, issues)),
            None)
        # The line opens on which of the four it is, `resumed`, `approved`, `green` or `yielded`.
        lifting = resumed[group.id][0].split()[0] if group.id in resumed else None
        readiness = (f"released: {lifted}" if lifted else lifting if ok and lifting
                     else "ready" if ok else f"not ready: {why}")
        out.append(" | ".join((
            group.id,
            f"wave {group.wave}",
            readiness,
            "free" if by is None else f"taken by {by}",
            f"{len(claim.paths)} paths")))
        if (readiness == "ready" and by is None and len(group.rows) == 1 and _low(group.rows[0], open_issues)
                and group.rows[0].number not in getattr(open_issues, "batches", ())):
            lows.setdefault((group.wave, group.model), []).append(group.id)
        if group.id in resumed:
            ready_resumed.append(resumed[group.id][0] if ok else _resume_held(group.id, resumed[group.id], why))
    batches = [f"low batch: {', '.join(ids)} are each one ready low in wave {wave} on {model}"
               for (wave, model), ids in lows.items() if len(ids) > 1]
    return (out or ["no groups in Remaining"]) + batches + ready_resumed


READ_COPY = "tasks.read.md"


def _note(text):
    return text[:text.find("\n## ")] if "\n## " in text else text


def rewrite(live, read, rebuilt):
    """The session's rebuild of the list, refused unless it starts from what `board` read, keeps the owner's note,
    parses into groups and leaves In progress as it was: those rows change only through move, done and back."""
    if read is None:
        raise Refusal(f"no {READ_COPY} under the run; run board --run first and rebuild from what it read")
    if live != read:
        raise Refusal("the task list changed since board read it; run board --run again and rebuild from that")
    cr = _cr(_lines(live))
    rebuilt = rebuilt.replace("\r\n", "\n").replace("\n", cr + "\n")
    if _note(rebuilt).replace("\r", "") != _note(live).replace("\r", ""):
        raise Refusal("the rebuild changes the note above the sections, which is the owner's")
    before, after = parse_tasks(live), parse_tasks(rebuilt)
    groups(after)
    _known_forms(after)
    unheld(before, after)
    # Another session's row is never the dispatcher's to drop or edit (spec section 4), whatever state.json holds.
    if sorted(r.line for r in before.in_progress) != sorted(r.line for r in after.in_progress):
        raise Refusal("the rebuild changes the In progress section; its rows change only through move, done and back")
    _same_issues(before, after)
    return rebuilt


def _placement(directory, issue):
    """The cells `<run>/place-<n>.json` gives a new row, or none: an issue's text never reaches a shell."""
    path = Path(directory) / f"place-{issue}.json"
    if not path.is_file():
        return {}
    try:
        cells = json.loads(_read(path))
    except (OSError, ValueError) as error:
        raise Refusal(f"could not read {path}: {error}") from None
    if not isinstance(cells, dict) or set(cells) - set(PLACED) or not all(isinstance(v, str) for v in cells.values()):
        raise Refusal(f"{path} is not an object holding {', '.join(PLACED)} as text")
    return cells


def _tasks_command(args, today, open_from, bodies_from, owned_from, branch_from):
    # The run's state.json is dispatch_run's, which imports this module, so it is reached at call time.
    from dispatch_run import (
        GITHUB_WAIT,
        RESUME_RECORD,
        YIELDED,
        _close,
        _field,
        _note_held,
        _note_placed,
        _note_ticked,
        _record_move,
        _split_records,
        _texts,
        answered,
        bare_answered,
        berserk,
        cut_short,
        left_open,
        load_state,
        launch_ticks,
        looped,
        note_loop,
        owners_rows,
        part_lines,
        parts_spent,
        record_handback,
        record_stop,
        rest_held,
        reused,
        run_dir,
        split_issue,
        split_placed,
        still_blocked,
        ticked_since)
    directory = run_dir(args.root, args.run)
    # Only a run `start` opened is written to, so a mistyped name leaves no phantom state.json behind.
    state = load_state(directory)
    after, undo, returned = [], [], []
    # Filed before the list is read for its write, since a filing takes as long as GitHub does.
    parts = (split_issue(
        args.root,
        args.run,
        _issue(args.issue),
        args.tasks,
        today,
        bodies_from,
        open_from,
        owned_from,
        branch_from) if args.action == "split" else [])
    settled, notes = {}, []
    # Read before the list is, as every GitHub read is.
    answered_since = args.action == "place" and bare_answered(
        left_open(state.get("groups", {}), args.issue),
        args.issue,
        bodies_from)
    # Kept in this copy of the state, which `parts_spent` reads below, and in the file once the list is written.
    ticked = (ticked_since(left_open(state.get("groups", {}), args.issue), args.issue, bodies_from)
              if args.action == "place" else None)
    if args.action == "lift":
        # Step 0.5's release, made here so a dispatcher that skips reading an answer cannot leave its row held.
        if state.get("conducted") is not True:
            raise Refusal("tasks lift frees what a conductor's answers settle, and this run is not --conducted")
        # Every GitHub read is made on a first copy of the list, since another session may write it meanwhile.
        text = _read_or_refuse(args.tasks)
        tasks, listed = parse_tasks(text), OpenIssues.of(open_from())
        bodies = _bodies(tasks, directory, bodies_from, listed.updated)
        freed, kept = answered(args.root, owners_rows(tasks, bodies, owned_from), bodies, listed)
        settled = settled_lines(tasks, freed)
        notes = kept + still_blocked(parse_tasks(lift(text, set(freed))), bodies, listed, today, owned_from)

    def update(text):
        if args.action == "split":
            result, said = split_rows(text, _issue(args.issue), parts, state.get("groups", {}))
            after.extend((lambda: split_placed(directory, _issue(args.issue)), lambda: print(said)))
            return result
        if args.action == "rewrite":
            copy = directory / READ_COPY
            try:
                source = _read(args.source)
            except OSError as error:
                raise Refusal(f"could not read {args.source}: {error}") from None
            return rewrite(text, _read(copy) if copy.is_file() else None, source)
        if args.action == "lift":
            result, told = lift_settled(text, settled, "tasks lift")
            after.extend(functools.partial(print, said) for said in told + notes)
            return result
        tasks = parse_tasks(text)
        if args.action == "place":
            # The placed issue has no row yet, or an unplaced one no group ever moved, so no sent-back group held it.
            reason = reused(state, args.group, [f"#{args.issue}"])
            if reason is not None:
                raise Refusal(reason)
            cells = _placement(directory, args.issue)
            merges = left_open(state.get("groups", {}), args.issue)
            if merges:
                if ticked is not None:
                    after.append(lambda: _note_ticked(directory, next(reversed(merges)), args.issue, ticked))
                why = rest_held(merges, args.issue, answered_since)
                if why:
                    after.append(lambda: print(f"#{args.issue} waits on the owner: {why}"))
                    # Only the part limit: a merge that named no part left nothing for the conductor to read.
                    if state.get("conducted") is True and why == parts_spent(merges, args.issue):
                        after.append(lambda: _note_held(directory, args.issue, why))
                # Left out over an obstacle, or its rest a human's, it is marked as `back` marks; else placed as given.
                mark = why or OWNER.search(cells.get("depends") or "OWNER")
                return place(
                    text,
                    args.wave,
                    args.group,
                    args.issue,
                    sent_back=berserk(state)[0] if mark else None,
                    **cells)
            after.append(lambda: _note_placed(directory, args.issue))
            return place(text, args.wave, args.group, args.issue, **cells)
        if args.action == "move":
            group = next((g for g in groups(tasks) if g.id == args.group), None)
            if group is None:
                raise Refusal(f"{args.group} is not a group in Remaining")
            # An earlier `wake` may have named the group before its split was tried and filed some of the parts.
            cut = cut_short(_split_records(args.root), group)
            if cut:
                raise Refusal(f"split cut short: {', '.join(f'#{n}' for n in cut)}; {args.group} stays in Remaining "
                              "until its split is run again")
            slug = args.group.lower()
            result = move_to_in_progress(
                text,
                group,
                args.branch or f"chore/dispatch-{slug}",
                args.worktree or f".claude/worktrees/dispatch-{slug}",
                today)
            moved = {"keys": [r.key for r in group.rows], "rows": [r.line for r in group.rows]}
            ticks = launch_ticks(directory, group)
            if ticks:
                moved["launch_ticks"] = ticks
            undo.append(_record_move(directory, args.group, moved))
            return result
        # Another session's row may carry the same letter, so only the keys this run's move recorded are touched.
        entry = state.get("groups", {}).get(args.group)
        if not isinstance(entry, dict) or "rows" not in entry:
            raise Refusal(f"{directory / 'state.json'} does not record {args.group}; it was not moved by this run")
        keys = set(_field(entry, args.group, "keys", _texts))
        rows = _field(entry, args.group, "rows", _texts)
        if sorted(keys) != sorted(_row("Remaining", line).key for line in rows):
            raise Refusal(f"{args.group}'s keys and rows in state.json do not name the same issues")
        status = entry.get("status")
        held = {r.key for r in tasks.in_progress if r.group == args.group}
        if not keys <= held:
            raise Refusal(f"In progress does not hold {args.group}'s rows {', '.join(sorted(keys - held))}")
        if args.action == "done":
            # A row is deleted only once GitHub showed the merge; anything less would hide a claim never checked.
            if status != "verified":
                raise Refusal(f"{args.group} is {status or 'not launched'}, not a verified merge")
            after.append(lambda: _close(directory, args.group, "done"))
            # Printed here and not by `result`, which a night resumed after it never runs again for this group.
            after.extend(functools.partial(print, said) for said in part_lines(entry))
            return delete_in_progress(text, keys)
        if status in ("verified", "merged-claimed"):
            raise Refusal(f"{args.group} is {status}: a claimed merge is verified and done, never sent back")
        # A launch GitHub's outage refused waits on GitHub, not on a person: its rows go back as the move took them and
        # the group stays pending, so the next wake launches it again; its hand-back record, if any, is kept.
        pending = status is None and entry.get(GITHUB_WAIT) is True
        reason = entry.get("launch_refused") or ("sent back before its launch, with no refusal recorded"
                                                 if status is None else None)
        after.append(lambda: _close(directory, args.group, "pending" if pending else "returned", reason))
        if pending:
            return _checked(return_to_remaining(text, rows, keys, marked=False), text)
        if status == YIELDED:
            # Nobody is asked anything: the row says which paths the group needs, and `wake` when they are free.
            waited = _field(entry, args.group, "waits", lambda w: isinstance(w, dict) and _texts(w.get("paths")))
            lifted = entry.get("restored") if isinstance(entry.get("restored"), dict) else {}
            first, *rest = (lifted_to(line, lifted.get(_row("Remaining", line).key)) for line in rows)
            return _checked(
                return_to_remaining(text, [needing(first, waited["paths"]), *rest], keys, marked=False),
                text)
        # The In progress row no longer holds the wave, labels, depends, model or conflicts, so `back` needs these.
        returned.append(entry)
        # An executor that ended with no reason recorded and no script for the owner asked nothing, so its rows go back
        # ready: marked, they read as an owner wait nobody can answer. One still running is marked.
        worktree = entry.get("worktree")
        script = isinstance(worktree, str) and (Path(args.root) / worktree / RESUME_RECORD).exists()
        if status != "running" and not (reason or entry.get("reason") or entry.get("verdict_sha256") or script):
            return _checked(return_to_remaining(text, rows, keys, marked=False), text)
        # Answered already and back for the same reason, it asks nobody again: `wake` holds it, and the conductor hears.
        loop = None if status == "running" or script or entry.get("verdict_sha256") else looped(
            args.root,
            args.run,
            args.group,
            reason or entry.get("reason"))
        if loop:
            after.append(lambda: note_loop(directory, args.group, loop))
            return _checked(return_to_remaining(text, rows, keys, marked=False), text)
        return _checked(return_to_remaining(text, rows, keys, berserk(state)[0]), text)

    # The file is read here, at the moment of the write, so another session's edit since `board` is kept. A move's
    # record is written first and undone if the list write is refused, so neither is left without the other.
    before = _read_or_refuse(args.tasks)
    text = update(before)
    try:
        if text != before:
            _write(args.tasks, text)
    except Refusal as refused:
        failed = []
        for step in undo:
            try:
                step()
            except (OSError, Refusal) as error:
                failed.append(str(error))
        if failed:
            # The record then names a move the list never got, so the refusal says so beside its own cause.
            raise Refusal(f"{refused}; and the move's record in state.json was not undone: {'; '.join(failed)}") \
                from None
        raise
    for step in after:
        step()
    for entry in returned:
        # Made here, by the list's one writer and after the executor exited, never from what the executor wrote alone.
        record_stop(directory, args.group, text)
        line = record_handback(args.root, args.run, args.group, entry, text)
        if line:
            print(line)


# The helpers both halves read GitHub and git through

def one_line(text, limit=300):
    # Executor and GitHub text reaches one printed line the dispatcher reads; a line break could forge another.
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _number(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _bash_beside(git):
    """Git for Windows' bin/bash.exe for the git at `git`, walking up its install; None if there is none."""
    here = Path(git).resolve().parent
    for folder in (here, *here.parents)[:3]:
        candidate = folder / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _no_relay(found):
    # From Python a bare `bash` on Windows is System32's WSL relay, which runs none of this repository's helpers.
    if not found:
        raise Refusal("no Git bash found beside the git on PATH")
    if "system32" in found.replace("/", "\\").casefold():
        raise Refusal(f"{found} is under System32, the WSL relay, not Git's bash")
    return found


def path_which(name):
    """The first executable `name` on PATH, never one in the current directory, or None.

    shutil.which looks in the current directory first on Windows, and the checkout is writable by any merged change,
    so a planted gh.cmd or claude.exe would run in place of the real one. The search is done here, PATH entries only.
    """
    here = os.path.normcase(os.path.realpath(os.getcwd()))
    if os.name == "nt":
        exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if e]
        names = [name] if os.path.splitext(name)[1].upper() in (e.upper() for e in exts) else [name + e for e in exts]
    else:
        names = [name]
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        # A relative entry resolves against the working directory, which the checkout controls.
        if not os.path.isabs(directory) or os.path.normcase(os.path.realpath(directory)) == here:
            continue
        for candidate in names:
            path = os.path.join(directory, candidate)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                real = os.path.normcase(os.path.realpath(path))
                if real != here and not real.startswith(os.path.join(here, "")):
                    return path
    return None


def git_bash():
    if os.name != "nt":
        return _no_relay(path_which("bash"))
    git = path_which("git")
    # `_bash_beside("")` would walk up from the working directory, which the checkout controls.
    if git is None:
        raise Refusal("no Git bash found beside the git on PATH")
    return _no_relay(_bash_beside(git))


@functools.cache
def _kernel32():
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
    ntdll.NtResumeProcess.restype = wintypes.LONG
    return kernel32, ntdll


# Popen's creationflags for a child that runs nothing until it is resumed.
CREATE_SUSPENDED = 0x00000004


def _start(argv, cwd, env, piped=False):
    """(process, job): the child, and on Windows the job holding it from its first instruction, so each process it
    starts joins the job whatever its parent. Parentage cannot do this: msys's `exec` leaves its process under a parent
    that has exited, which `taskkill /T` cannot walk past. The job is None off Windows, or where none can be made."""
    pipes = {
        "cwd": cwd,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
        "stdin": subprocess.PIPE if piped else None}
    if os.name != "nt":
        return subprocess.Popen(argv, start_new_session=True, **pipes), None
    try:
        kernel32, ntdll = _kernel32()
        job = kernel32.CreateJobObjectW(None, None)
    except (OSError, AttributeError):
        job = None
    if not job:
        return subprocess.Popen(argv, **pipes), None
    try:
        process = subprocess.Popen(argv, creationflags=CREATE_SUSPENDED, **pipes)
    except BaseException:
        kernel32.CloseHandle(job)
        raise
    if not kernel32.AssignProcessToJobObject(job, int(process._handle)):
        kernel32.CloseHandle(job)
        job = None
    if ntdll.NtResumeProcess(int(process._handle)) != 0:
        _end_tree(process, job)
        if job:
            kernel32.CloseHandle(job)
        raise OSError(f"could not resume {Path(argv[0]).name} after starting it suspended")
    return process, job


def _end_tree(process, job):
    """End `process` and every process it started: its job on Windows, `taskkill /T` where it has none, and its
    session elsewhere. `kill` alone ends the direct child, which for Git's `bin/bash.exe` is a launcher."""
    if job:
        with contextlib.suppress(OSError):
            _kernel32()[0].TerminateJobObject(job, 1)
    elif os.name == "nt":
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [taskkill, "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                timeout=DRAIN_TIMEOUT,
                check=False)
    else:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(OSError):
        process.kill()


def run_bounded(argv, cwd, timeout, env=None, stdin=None):
    """`_run_bounded`, whose every call of gh notes what its answers say of GitHub's hourly limit, and exits
    `gh_limit.CODE` with the limit's own line where that refused it."""
    if not gh_limit.is_gh(argv):
        return _run_bounded(argv, cwd, timeout, env, stdin)
    env = {**(os.environ if env is None else env), "GH_DEBUG": "api"}
    return gh_limit.answered(*_run_bounded(argv, cwd, timeout, env, stdin))


def _run_bounded(argv, cwd, timeout, env, stdin):
    """(code, stdout, stderr) as bytes, or subprocess.TimeoutExpired once `timeout` has passed and the child's tree is
    ended. `subprocess.run`'s own timeout kills the direct child and then, on Windows, waits with no limit for pipes a
    grandchild still holds, so the wait after the kill is bounded here too (docs/harness/pitfalls.md)."""
    if timeout <= CHILD_TIMEOUT:
        # The end would come inside the pauses gh-read-bound.sh makes, so its reads are made once, and a caller here
        # that has retries of its own makes those.
        env = {"GH_READ_PAUSES": "", **(os.environ if env is None else env)}
    process, job = _start(argv, cwd, env, stdin is not None)
    try:
        out, err = process.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        _end_tree(process, job)
        # Output already read is dropped: the caller refuses the read either way.
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=DRAIN_TIMEOUT)
        raise subprocess.TimeoutExpired(argv, timeout) from None
    except BaseException:
        # An interrupt leaves the child running otherwise, and on POSIX its own session keeps Ctrl-C from it.
        _end_tree(process, job)
        raise
    finally:
        if job:
            _kernel32()[0].CloseHandle(job)
    return process.returncode, out, err


def _child(argv, cwd):
    # A hung gh or git would stall the wake the dispatcher is waiting on; an executor never runs through here.
    try:
        code, out, err = run_bounded(argv, cwd, CHILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Unanswered(f"{' '.join(Path(a).name if i == 0 else a for i, a in enumerate(argv))} "
                         f"took over {CHILD_TIMEOUT} s") from None
    except OSError as error:
        raise Unanswered(f"could not start {Path(argv[0]).name}: {error}") from None
    # Never text=True: on Windows that is cp1252, which drops an em dash or Cyrillic from the output.
    return code, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")


def _read_github(argv, cwd, ok=(0,), child=None):
    """`child`'s (code, out, err) for a read, `_child`'s by default, made again after each of READ_RETRIES while
    GitHub answers 5xx or the connection drops."""
    for pause in (*READ_RETRIES, None):
        code, out, err = (child or _child)(argv, cwd)
        if code in ok or pause is None or not GITHUB_DROPPED.search(f"{err}\n{out}"):
            return code, out, err
        RETRY_SLEEP(pause)


def _failed(code, out, err, text):
    """The refusal for a read that failed: GitHubDown where GitHub's side failed it, its hourly limit included, a plain
    Refusal otherwise."""
    return (GitHubDown if code in (124, gh_limit.CODE) or GITHUB_DOWN.search(f"{err}\n{out}") else Refusal)(text)


def helper(root, script, *args):
    """A repository helper's stdout, run from the main checkout through Git's bash, as the grants name it."""
    argv = [git_bash(), f".claude/scripts/{script}", *args]
    reads = script in READ_HELPERS
    code, out, err = _read_github(argv, root) if reads else _child(argv, root)
    if code:
        text = f"{' '.join((script, *args))} exited {code}: {one_line(err or out, 200)}"
        raise _failed(code, out, err, text) if reads else Refusal(text)
    return out


def git(root, *args):
    exe = path_which("git")
    if not exe:
        raise Refusal("no git on PATH")
    code, out, err = _child([exe, *args], root)
    if code:
        raise Refusal(f"git {' '.join(args)} exited {code}: {one_line(err, 200)}")
    return out


def branch_paths(root, branch):
    """What a branch has changed since it left origin/main, local first, then its remote copy; none if neither
    is there, and `EVERYWHERE` where git never answered, since then nothing says what it changed."""
    if not branch or not BRANCH_NAME.fullmatch(branch):
        return frozenset()
    for ref in (branch, f"origin/{branch}"):
        try:
            # --no-renames lists a move's vacated path too, and -z leaves a non-ASCII name unquoted.
            out = git(root, "diff", "--name-only", "--no-renames", "-z", f"origin/main...{ref}", "--")
        except Unanswered:
            return frozenset({EVERYWHERE})
        except Refusal:
            continue
        return frozenset(path for path in (_normalise(p) for p in out.split("\0")) if path)
    return frozenset()


def issue_body(root, number):
    try:
        data = json.loads(helper(root, "gh-issue-text.sh", str(number)))
    except ValueError:
        raise Refusal(f"gh-issue-text.sh {number} did not print JSON") from None
    if not isinstance(data, dict):
        raise Refusal(f"gh-issue-text.sh {number} did not print an issue")
    return f"{data.get('title') or ''}\n{data.get('body') or ''}"


class OpenIssues(frozenset):
    """The open issues' numbers, as `known` every number the list holds, open or closed, as `labels` each
    listed issue's live labels, casefolded, as `updated` each one's `updatedAt`, where the list gave one, as
    `foreign` the reader of another repository's issue, asked once for each, as `batches` each open `Low findings
    batch`, and as `items` the reader of one's open items, asked once for each too."""

    def __new__(cls, numbers=(), known=None, labels=None, updated=None, foreign=None, batches=(), items=None):
        made = super().__new__(cls, numbers)
        made.known = None if known is None else frozenset(known)
        made.labels = {number: frozenset(names) for number, names in (labels or {}).items()}
        made.updated = dict(updated or {})
        made.foreign = functools.cache(foreign) if foreign else None
        made.batches = frozenset(batches)
        made.items = functools.cache(items) if items else None
        return made

    @classmethod
    def of(cls, numbers):
        # A source that knows only the open ones, as a test's set does, judges no number unknown.
        return numbers if isinstance(numbers, cls) else cls(numbers)


def open_issues(root):
    try:
        data = json.loads(helper(root, "gh-issue-list.sh"))
    except ValueError:
        raise Refusal("gh-issue-list.sh did not print JSON") from None
    if not isinstance(data, list):
        raise Refusal("gh-issue-list.sh did not print a list")
    issues = [item for item in data if isinstance(item, dict) and _number(item.get("number"))]
    return OpenIssues(
        (item["number"] for item in issues if item.get("state") == "OPEN"),
        known=(item["number"] for item in issues),
        labels={item["number"]: _label_names(item) for item in issues},
        updated={item["number"]: item["updatedAt"] for item in issues
                 if isinstance(item.get("updatedAt"), str) and item["updatedAt"]},
        foreign=lambda repo, number: foreign_state(root, repo, number),
        batches=(item["number"] for item in issues
                 if item.get("state") == "OPEN" and item.get("title") == BATCH_TITLE),
        items=lambda number: batch_items(issue_body(root, number)))


def foreign_state(root, repo, number):
    """`OPEN` or `CLOSED` for another repository's issue, or why it could not be read, which holds its own row: a typo
    there must not refuse the whole board, as a failed read of this repository does."""
    try:
        return helper(root, "gh-issue-state.sh", repo, str(number)).strip()
    except Refusal as error:
        return str(error)


def _label_names(item):
    labels = item.get("labels")
    names = (label.get("name") if isinstance(label, dict) else label for label in labels or ())
    return {name.casefold() for name in names if isinstance(name, str) and name} if isinstance(labels, list) else set()


def all_issues(root):
    """Every issue, open and closed, with its labels, and an open batch with its items counted: what each task-list
    event re-derives a row from. Only one labelled `low`, which a stranger cannot set, costs the read of its text."""
    try:
        issues = issues_from(json.loads(helper(root, "gh-issue-list.sh")))
    except ValueError:
        raise Refusal("gh-issue-list.sh did not print JSON") from None
    return {number: replace(issue, items=len(batch_items(issue_body(root, number))))
            if issue.open and issue.title == BATCH_TITLE and "low" in issue.labels else issue
            for number, issue in issues.items()}


def pr_merged(root, branch):
    """Whether the branch's pull request into main merged and none is open, read as /ship step 0 reads it."""
    try:
        rows = json.loads(helper(root, "pr-for-branch.sh", branch))
    except ValueError:
        raise Refusal(f"pr-for-branch.sh {branch} did not print JSON") from None
    states = {row.get("state") for row in rows if isinstance(row, dict)} if isinstance(rows, list) else set()
    return "MERGED" in states and "OPEN" not in states


def owned_issues(root):
    """The issues the repository owner opened, and those an admitted workflow opened, as `gh-issue-owned.sh` names
    them; a failed read leaves them refused rather than empty or assumed."""
    try:
        data = json.loads(helper(root, "gh-issue-owned.sh"))
    except ValueError:
        raise Refusal("gh-issue-owned.sh did not print JSON") from None
    if not isinstance(data, list) or not all(_number(number) for number in data):
        raise Refusal("gh-issue-owned.sh did not print a list of issue numbers")
    return frozenset(data)


def issue_sections(root):
    """{issue: its texts, newest first} for each open issue any of whose texts says `Depends on`."""
    refused = Refusal("gh-issue-depends.sh did not print a list of issues with their texts")
    try:
        found = {item["number"]: item["texts"] for item in json.loads(helper(root, "gh-issue-depends.sh"))}
    except (ValueError, LookupError, TypeError):
        raise refused from None
    if not all(_number(number) and isinstance(texts, list) and all(isinstance(each, str) for each in texts)
               for number, texts in found.items()):
        raise refused
    return found


def main_red(root):
    """Each open `main is red` line, none for a green `main`; a read that cannot say green is refused, never read so."""
    code, out, err = _read_github([git_bash(), ".claude/scripts/main-red-open.sh"], root, ok=(0, 3))
    lines = out.splitlines()
    if (code == 0 and not lines) or (code == 3 and lines):
        return lines
    raise _failed(code, out, err, f"main-red-open.sh exited {code}: {one_line(err or out, 200)}")


# Command line

def _cell_options(command):
    for name in CALLER_CELLS:
        command.add_argument(f"--{name}")


def _cells_given(args):
    """The cells `tasks place` or `tasks back` was given, whose --wave and --group sit beside a positional group."""
    return {name: getattr(args, f"{name}_cell" if name in ("wave", "group") else name, None) for name in CALLER_CELLS}


def _run_less_place(args):
    """`tasks place <n>` with no run is a filing; with a run, `<wave> <group> <n>` as /dispatch step 2 gives it."""
    if args.run is None:
        if len(args.spec) != 1:
            raise Refusal("tasks place without --run takes one issue number; --wave and --group place it")
        args.issue, args.wave, args.group = args.spec[0], args.wave_cell, args.group_cell
        return
    if len(args.spec) != 3 or not re.fullmatch(r"\d+", args.spec[0]) or not re.fullmatch(r"\d+", args.spec[2]):
        raise Refusal("tasks place --run takes <wave> <group> <issue>")
    given = [name for name, value in _cells_given(args).items() if value is not None]
    if given:
        raise Refusal(f"tasks place --run reads its cells from place-<n>.json, not --{', --'.join(given)}")
    args.wave, args.group, args.issue = int(args.spec[0]), args.spec[1], int(args.spec[2])


def _parser():
    import dispatch_run
    parser = argparse.ArgumentParser(prog="dispatch_board.py")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("board")
    b.add_argument("--tasks", required=True)
    b.add_argument("--today")
    b.add_argument("--run")
    b.add_argument("--berserk", action="store_true")
    p = sub.add_parser("to-place")
    p.add_argument("--tasks", required=True)
    p.add_argument("--run")
    # A dispatched widening's check: the task list the config names unless --tasks gives one.
    h = sub.add_parser("held")
    h.add_argument("group")
    h.add_argument("paths", nargs="+")
    h.add_argument("--tasks")
    # The run directory of an executor that has merged a part of its issue and would start the next on `paths`.
    h.add_argument("--part", metavar="RUN_DIR")
    h.add_argument("--today")
    # What /ship takes of the `Low findings batch` before it reads any code.
    sub.add_parser("batch").add_argument("issue", type=int)
    t = sub.add_parser("tasks")
    actions = t.add_subparsers(dest="action", required=True)
    # A day session's `done`, `back`, `place` and `rewrite` name no run; its list is the one the config names.
    day = {"done", "back", "place", "rewrite"}
    for action in ("start", "state", "sync"):
        s = actions.add_parser(action)
        s.add_argument("issue")
        if action == "start":
            s.add_argument("--branch", required=True)
            s.add_argument("--worktree", required=True)
            s.add_argument("--what")
        elif action == "state":
            s.add_argument("text")
            s.add_argument("--branch")
        else:
            _cell_options(s)
    for action in ("init", "reconcile"):
        actions.add_parser(action)
    for action in RUN_ACTIONS:
        s = actions.add_parser(action)
        s.add_argument("--tasks", required=action not in day)
        s.add_argument("--run", required=action not in day)
        s.add_argument("--today")
        if action == "rewrite":
            s.add_argument("--from", dest="source", required=True)
            # What the new list was made from; under a run that is the copy `board` kept.
            s.add_argument("--read", metavar="COPY")
        elif action == "place":
            s.add_argument("spec", nargs="+")
        elif action == "split":
            s.add_argument("issue")
        elif action != "lift":
            s.add_argument("group")
        if action in ("place", "back"):
            for name in CALLER_CELLS:
                s.add_argument(f"--{name}", dest=f"{name}_cell" if name in ("wave", "group") else name)
        if action in ("move", "done"):
            s.add_argument("--branch")
        if action == "move":
            s.add_argument("--worktree")
    dispatch_run.add_commands(sub)
    # The task actions resolve their run under the root too, so each takes it after its own name.
    for command in [c for name, c in sub.choices.items() if name != "tasks"] + list(actions.choices.values()):
        command.add_argument("--root", default=".")
    return parser


def main(
    argv=None,
    body_source=None,
    open_source=None,
    branch_source=None,
    weekly_source=None,
    owned_source=None,
    red_source=None,
    issues_source=None,
    merged_source=None,
    resumes_source=None,
    sections_source=None
):
    import dispatch_run
    args = _parser().parse_args(argv)
    if args.command == "tasks" and args.action in ("done", "back") and args.run is None:
        args.issue, args.group = args.group, None
    root = args.root
    bodies_from = body_source or (lambda number: issue_body(root, number))
    open_from = open_source or (lambda: open_issues(root))
    branch_from = branch_source or (lambda branch: dispatch_run.row_paths(root, branch))
    owned_from = owned_source or (lambda: owned_issues(root))
    red_from = red_source or (lambda: main_red(root))
    issues_from_ = issues_source or (lambda: all_issues(root))
    merged_from = merged_source or (lambda branch: pr_merged(root, branch))
    resumes_from = resumes_source or (lambda candidates: dispatch_run.resumes(root, candidates))
    try:
        if args.command == "tasks" and args.action == "place":
            _run_less_place(args)
        if args.command == "tasks" and args.action == "back" and args.run is not None:
            given = [name for name, value in _cells_given(args).items() if value is not None]
            if given:
                raise Refusal(f"tasks back --run returns the rows its run saved, not --{', --'.join(given)}")
        # A group names files under the run, so only a group letter and number, or a sync's, may reach a path.
        known = ROW_GROUP if args.command == "tasks" else GROUP_ID
        if getattr(args, "group", None) is not None and not re.fullmatch(known.pattern, args.group):
            raise Refusal(f"{args.group!r} is not a group id")
        try:
            today = date.fromisoformat(args.today) if getattr(args, "today", None) else date.today()
        except ValueError:
            raise Refusal(f"--today {args.today!r} is not an ISO date") from None
        if args.command == "board":
            # Only a run `start` opened takes the copy and the bodies, so a mistyped --run creates nothing.
            directory = dispatch_run.run_dir(root, args.run) if args.run else None
            flag = args.berserk, frozenset()
            if directory is not None:
                if args.berserk:
                    raise Refusal("--berserk is a dry run's: a run holds its own in state.json")
                flag = dispatch_run.berserk(dispatch_run.load_state(directory))
            text = _read_or_refuse(args.tasks)
            if directory is not None:
                # What this board read is the only base `tasks rewrite` accepts a rebuild from, so it is kept
                # before anything below can refuse: a list the board refuses is the one a rebuild must repair.
                _write(directory / READ_COPY, text)
            tasks = parse_tasks(text)
            listed = OpenIssues.of(open_from())
            bodies = _bodies(tasks, directory, bodies_from, listed.updated)
            found, holds = resumes_from(groups(tasks))
            approved, unapproved = dispatch_run.approvals(root, args.run, groups(tasks), listed, found)
            gone_on, stranded = dispatch_run.yields(root, groups(tasks), branch_from, listed)
            stuck = {}
            green, red = dispatch_run.greens(root, groups(tasks), {**found, **approved}, bodies.__getitem__, stuck)
            found, holds = (
                {**gone_on, **found, **approved, **green},
                holds + dispatch_run.approval_lines(unapproved) + stranded + red)
            stuck = {**dispatch_run.loop_holds(root, groups(tasks), found, bodies.__getitem__), **stuck}
            lines = {gid: (dispatch_run.resumed_line(gid, r), r.worktree) for gid, r in found.items()}
            narrow = dispatch_run.narrowed(root, directory, tasks, branch_from) if directory is not None else None
            running = (dispatch_run.running_holds(root, directory, tasks, bodies, branch_from)
                       if directory is not None else None)
            out = board(
                text,
                today,
                bodies,
                listed,
                branch_from,
                *flag,
                owned=owned_from(),
                resumed=lines,
                restored=dispatch_run.restored(found),
                held_bodies=_every_text(directory, bodies),
                narrow=narrow,
                running=running,
                yielded=dispatch_run.yielded_claims(found),
                waiting={**stuck, **dispatch_run.runner_waits(found)},
                landing=dispatch_run.landing(found),
                reserved=dispatch_run.reserving(found),
                red=dispatch_run.awaited_red(found) & set(listed),
                mode=mode_of(dispatch_run.load_state(directory) if directory is not None else {})) + holds
            if directory is not None and dispatch_run.load_state(directory).get("conducted") is True:
                out += dispatch_run.unanswered(root, tasks, bodies)
            if resumes_source is None:
                # Last, so nothing above can refuse once a record is dropped and leave its one line unprinted. A board
                # with no --run is a dry run, which writes nothing.
                out += dispatch_run.gone_records(root, directory is not None)
            print("\n".join(out))
        elif args.command == "to-place":
            listed = OpenIssues.of(open_from())
            holds = dispatch_run.filing_holds(
                dispatch_run.load_state(dispatch_run.run_dir(root, args.run)),
                listed) if args.run else None
            text = _read_or_refuse(args.tasks)
            print("\n".join(to_place(text, listed, holds, scope_lists(root, parse_tasks(text))) or ["none"]))
        elif args.command == "batch":
            print("\n".join(part_lines(args.issue, bodies_from(args.issue), part_size(ROOT))))
        elif args.command == "held":
            # What another executor holds uncommitted, or declared in its Touch set, is held as its commits are.
            held_from = branch_source or (lambda branch: dispatch_run.held_by(root, branch))
            text = _read_or_refuse(args.tasks or task_list(root))
            lines = held_paths(text, args.group, args.paths, bodies_from, held_from)
            if args.part is not None and not lines:
                lines = dispatch_run.next_part(
                    root,
                    args.part,
                    args.group,
                    args.paths,
                    text,
                    today,
                    bodies_from,
                    open_from,
                    branch_from,
                    owned_from,
                    merged_from)
            print("\n".join(lines or ["free" if args.part is None else "go on"]))
            return 1 if lines else 0
        elif args.command == "tasks" and getattr(args, "run", None) is None:
            _day_command(args, issues_from_, merged_from, owned_from, sections_source or (lambda: issue_sections(root)))
        elif args.command == "tasks":
            # The granted `tasks` prefixes reach --run, whose state.json and handbacks.json decide what the
            # dispatcher launches; an executor's `--root` could name the main checkout's.
            if DISPATCHED in os.environ:
                raise Refusal("a /dispatch executor writes no run: the dispatcher alone writes its state.json and "
                              "handbacks.json")
            if not args.tasks:
                raise Refusal(f"tasks {args.action} --run takes --tasks")
            if getattr(args, "read", None) is not None:
                raise Refusal(f"tasks rewrite --run starts from the {READ_COPY} its board kept, not --read")
            _tasks_command(args, today, open_from, bodies_from, owned_from, branch_from)
        else:
            return dispatch_run.command(
                args,
                today,
                bodies_from,
                open_from,
                branch_from,
                weekly_source,
                owned_from,
                red_from)
    except Refusal as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    except (OSError, UnicodeDecodeError) as error:
        # A traceback exits 1, which is `held`'s answer that a path is held.
        print(f"refused: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    # Executor and GitHub text is UTF-8; a piped stdout on Windows would otherwise be cp1252 and raise on it.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    # dispatch_run imports this file as dispatch_board; running that copy keeps one Refusal class, not two.
    import dispatch_board
    sys.exit(dispatch_board.main())
