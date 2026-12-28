"""The journals: the entries of a transcript, its parts as the page asks for them, and the search in all."""

import json
import re
import sqlite3
import sys
import time

from dispatch_run import RUN_NAME, _created, project_slug
from heavy_work import machine, overload
from viewer import search_index
from viewer.shared import SESSION, NotFound, count, cut, read_json

AGENT = re.compile(r"agent-[A-Za-z0-9_-]+")
# One answer reads this much of a transcript at most, and the page asks again from where it stopped.
CHUNK = 4 * 1024 * 1024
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
