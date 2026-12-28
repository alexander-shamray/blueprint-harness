"""The journals: the entries of a transcript, its parts as the page asks for them, and the search in all."""

import contextlib
import json
import re
import sqlite3
import sys
import threading
import time
import zlib
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache

from conduct_board import is_compaction
from dispatch_run import RUN_NAME, _created, project_slug
from heavy_work import machine, overload
from viewer import search_index
from viewer.shared import SESSION, NotFound, count, cut, read_json

AGENT = re.compile(r"agent-[A-Za-z0-9_-]+")
# One answer reads this much of a transcript at most, and the page asks again from where it stopped.
CHUNK = 4 * 1024 * 1024
# The most entries one answer gives of what was written before, and how many of them stand before a place it is opened at.
PIECE, BEFORE = 200, 50
# Seconds between two passes of the search's index over the journals, and between two readings of the machine while one has
# something to read.
INDEX_EVERY, CALM_EVERY = 30, 60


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


# What Claude Code writes as a user's message: measure/transcript-shapes.md.
COMMAND_NAME = re.compile(r"\s*(?:<command-message>[^<]*</command-message>\s*)?<command-name>([^<]*)</command-name>")
COMMAND_ARGS = re.compile(r"<command-args>(.*)</command-args>", re.DOTALL)
TYPED = re.compile(r"<bash-input>(.*)</bash-input>", re.DOTALL)
NOTICE = "<task-notification>"
NOT_SAID = ("<local-command", "<bash-stdout>", "<bash-stderr>", "<system-reminder>", "[Request interrupted")
RELOADED = "(Reload of "
ENDINGS = {"completed": "закончена", "failed": "с ошибкой", "killed": "остановлена", "stopped": "остановлена"}


def compaction(record):
    """The line of one compaction, without the numbers its record lacks."""
    about = record.get("compactMetadata") if isinstance(record.get("compactMetadata"), dict) else {}
    before, after, took = (count(about.get(key)) for key in ("preTokens", "postTokens", "durationMs"))
    minutes, seconds = divmod(round(took / 1000), 60)
    said = [f"{round(before / 1000)} → {round(after / 1000)} тыс. токенов"] if before and after else []
    said += [f"{minutes} мин {seconds} с" if minutes else f"{seconds} с"] if took else []
    return ": ".join(["Память сжата", *([", ".join(said)] if said else [])])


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


def told(line, at):
    """The entries of the line at byte `at`, each with its place, by which the page knows it: that byte and its number in
    the line."""
    try:
        found = entries(json.loads(line))
    except (ValueError, RecursionError):
        return []
    return [{**entry, "place": f"{at}.{part}"} for part, entry in enumerate(found)]


def earlier(path, end=None, most=PIECE):
    """(the last entries before byte `end`, or of the file, `most` of them or what `CHUNK` bytes hold; the byte they begin
    at; the one they end at). A line is given whole, however long it is."""
    with open(path, "rb") as handle:
        end, room = handle.seek(0, 2) if end is None else end, CHUNK
        while True:
            start = max(0, end - room)
            handle.seek(start)
            data = handle.read(end - start)
            data = data[:data.rfind(b"\n") + 1]
            # The first line read may have begun before `start`.
            skipped = data.find(b"\n") + 1 if start else 0
            if not start or skipped < len(data):
                break
            room *= 2
    end = at = start + len(data)
    found, count = [], 0
    for line in reversed(data[skipped:].splitlines(keepends=True)):
        at -= len(line)
        found.append(told(line, at))
        count += len(found[-1])
        if count >= most:
            break
    return [entry for each in reversed(found) for entry in each], at, end


def later(path, start):
    """(the entries from byte `start` on, as far as `CHUNK` bytes go; where they end; whether there may be more)."""
    found, after, more = search_index.lines(path, start, CHUNK)
    return [entry for at, line in found for entry in told(line, at)], after, more


# The marks of the Markdown a session writes, and a link's address: what `inline` of `journal.js` does not show.
MARKS = re.compile(r"\*\*|~~|`+|(?<!\w)\*(?=\S)|(?<=\S)\*(?!\w)|\[(?=[^\[\]\n]+\]\()|(?<=\w)\]\(https?://[^\s()]*\)")


def both(entry):
    """An entry's text as it was written and, where that is another, as the page shows it."""
    written = search_index.shown_text(entry)
    shown = MARKS.sub("", written) if entry["kind"] in ("say", "prompt", "fold") else written
    return written if shown == written else f"{written}\n{shown}"


@dataclass
class Row:
    """A row the page draws: the places of its entries, a compaction having those that stand under it too, and their
    texts as the search compares them, packed."""
    kind: str
    places: list
    texts: list

    @property
    def begins(self):
        return self.places[0][0]

    def data(self):
        return b"\n".join(map(zlib.decompress, self.texts))


class Shelf:
    """All the rows of one journal, by which a page that holds a part of them is told how many there are and which are
    found. It reads the file itself and not the search's index, which is behind it, and on a busy machine by hours."""

    def __init__(self, path):
        self.path, self.lock, self.reading = path, threading.Lock(), False
        self._begin()

    def _begin(self):
        self.next, self.rows, self.pull, self.squeezed = 0, [], "", None
        self.asked, self.words, self.worded = None, None, 0

    def read(self):
        """Take in what was written since the last time."""
        size = self.path.stat().st_size
        if size < self.next:
            self._begin()
        while self.next < size:
            found, after, _ = search_index.lines(self.path, self.next, CHUNK)
            if after == self.next:
                break
            for at, line in found:
                for entry in told(line, at):
                    self._add(entry)
            self.next = after

    def _add(self, entry):
        # A session records its pull request again at every push.
        if entry["kind"] == "pr":
            if self.pull == entry["title"]:
                return
            self.pull = entry["title"]
        place = tuple(map(int, entry["place"].split(".")))
        text = zlib.compress(search_index.plain(both(entry)).encode(), 1)
        if entry["kind"] == "fold" and self.squeezed is not None:
            self.rows[self.squeezed].places.append(place)
            self.rows[self.squeezed].texts.append(text)
            self._again(self.squeezed)
            return
        if entry["kind"] == "compact":
            self.squeezed = len(self.rows)
        self.rows.append(Row(entry["kind"], [place], [text]))

    def _again(self, number):
        """Row `number` says more than it did, so it and those after it are judged anew."""
        self.worded = min(self.worded, number)
        if self.asked:
            for alike, found in self.found.items():
                self.judged[alike] = min(self.judged[alike], number)
                del found[bisect_left(found, number):]

    def _near(self, terms):
        """The beginnings of this journal's words that are similar to each of `terms`."""
        if self.words is None:
            self.words = sqlite3.connect(":memory:", check_same_thread=False)
            self.words.execute("CREATE TABLE words(word TEXT PRIMARY KEY) WITHOUT ROWID")
        runs = {run for row in self.rows[self.worded:] for run in search_index.RUN.findall(row.data().decode())}
        self.words.executemany(
            "INSERT OR IGNORE INTO words VALUES(?)",
            ((word,) for run in runs for _, word in search_index.words_of(run)))
        self.worded = len(self.rows)
        for form in (form for term in terms for form in term):
            form.near = search_index.similar(self.words, form.text, form.most) if form.most else ()

    def sift(self, text, kinds):
        """The numbers of the rows of `kinds` that hold every word of `text`, by the rules of README.md, *What a search
        finds*. The rows come since the last time alone are judged where the same is asked again."""
        if self.asked != (text, kinds):
            self.asked, self.terms = (text, kinds), search_index.Asked(text).terms
            self.found, self.judged = {False: [], True: []}, {False: 0, True: 0}
        for alike in (False, True):
            if alike:
                if self.found[False] or not any(term[0].most for term in self.terms):
                    break
                self._near(self.terms)
            self.found[alike] += [
                number for number, row in enumerate(self.rows[self.judged[alike]:], self.judged[alike])
                if (not kinds or row.kind in kinds) and search_index.holds(row.data(), self.terms, alike)]
            self.judged[alike] = len(self.rows)
        return self.found[False] or self.found[True]

    def given(self, rows):
        """The entries of `rows` as the page is given them."""
        found = []
        with open(self.path, "rb") as handle:
            for at, part in (place for row in rows for place in row.places):
                handle.seek(at)
                found += told(handle.readline(), at)[part:part + 1]
        return found

    def sifted(self, text, kinds, first, place, before, start):
        """An answer of the rows found alone: those after byte `start`, those before byte `before`, those about byte
        `place`, or the last. `first` is where what the page holds begins."""
        with self.lock:
            self.read()
            numbers = self.sift(text, kinds)
            found = [self.rows[number] for number in numbers]
            begins = lambda at: bisect_left(found, at, key=lambda row: row.begins)
            if start is not None:
                low = begins(start)
                # A compaction the page may have is given again with what has come under it since.
                again = [row for row in found[:low] if row.places[-1][0] >= start]
                high = low + PIECE
            else:
                again = []
                high = begins(before) if before is not None else len(found)
                if place is not None:
                    high = min(high, max(0, begins(place) - BEFORE) + PIECE)
                low = max(0, high - PIECE)
                # What is before a piece is asked for by the byte it begins at, so none begins within a line.
                low = begins(found[low].begins) if low < high else low
            shown, more = found[low:high], high < len(found)
            if start is None:
                first = shown[0].begins if shown and low else 0
            return {
                "sifted": True,
                "similar": bool(numbers) and not self.found[False],
                "first": first,
                "older": low > 0,
                "next": found[high].begins if more else self.next,
                "more": more,
                "entries": self.given(again + shown),
                "numbers": {
                    "all": len(self.rows),
                    "found": len(found),
                    "before": begins(first),
                    "after": len(found) - min(high, len(found))}}

    def numbers(self, first, after):
        """How many rows there are, and how many before byte `first` and from byte `after` on. None while the journal is
        read for the first time, which a long one takes seconds of and no answer waits for."""
        if not self.lock.acquire(blocking=False):
            return None
        try:
            if not self.next:
                if not self.reading:
                    self.reading = True
                    threading.Thread(target=self._whole, daemon=True).start()
                return None
            self.read()
            before, last = (bisect_left(self.rows, at, key=lambda row: row.begins) for at in (first, after))
            return {"all": len(self.rows), "found": len(self.rows), "before": before, "after": len(self.rows) - last}
        finally:
            self.lock.release()

    def _whole(self):
        try:
            with self.lock, contextlib.suppress(OSError):
                self.read()
        finally:
            self.reading = False


# The journals a few pages have open: what one of 100 MB takes here is some 5 MB.
shelf = lru_cache(maxsize=8)(Shelf)


def byte(query, name, size):
    """A place of the file as it is asked for, or None for one it does not have."""
    found = re.fullmatch(r"([0-9]{1,15})(\.[0-9]{1,6})?", query.get(name, ""), re.ASCII)
    return int(found[1]) if found and int(found[1]) <= size else None


def part(file, query):
    """The part of a journal a page asks for. `from` a byte: what was written since. `before` one: the piece that ends
    there. With neither it opens, about the place `at` or at its newest entries. Under a filter, which `q` and `kind` are,
    a journal of one piece is given whole, since the page sifts that itself, and of a longer one what is found alone."""
    size = file.stat().st_size
    place, before, start = (byte(query, name, size) for name in ("at", "before", "from"))
    first = byte(query, "first", size) or 0
    text, kinds = query.get("q", ""), tuple(query.get("kind", "").split())
    asked = bool(text.strip() or kinds)
    if start is not None:
        if asked:
            return {"reset": False, **shelf(file).sifted(text, kinds, first, None, None, start)}
        found, after, more = later(file, start)
        return {
            "reset": False,
            "next": after,
            "more": more and after > start,
            "entries": found,
            "numbers": shelf(file).numbers(first, after) if query.get("count") else None}
    more = False
    if before is not None:
        if asked:
            return {"reset": False, **shelf(file).sifted(text, kinds, 0, None, before, None)}
        found, first, after = earlier(file, before)
    else:
        found, first, after = earlier(file)
        if asked and first:
            return {"reset": True, **shelf(file).sifted(text, kinds, 0, place, None, None)}
        if place is not None and place < first:
            found, first, after = earlier(file, place, BEFORE)
            newer, after, more = later(file, after)
            found += newer
    return {
        "reset": before is None,
        "sifted": False,
        "first": first,
        "older": first > 0,
        "next": after,
        "more": more,
        "entries": found,
        "numbers": None}


class Journal:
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
        if moved:
            query = {name: query[name] for name in ("q", "kind") if name in query}
        try:
            return {"session": session, "agent": agent, "agents": agents, **part(file, query)}
        except OSError:
            raise NotFound("журнал не читается") from None
