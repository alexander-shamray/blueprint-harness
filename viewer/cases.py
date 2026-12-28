"""What the suites of the viewer share: the made-up runs, the server they ask, and the page's script run in Node."""

import contextlib
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from viewer import read_answers, read_graph, read_nights, read_pulls, run_viewer as rv, task_graph
from viewer.whole_page import whole
from dispatch_board import HEADERS, NUMBER_AT, SECTIONS, WAVE
from dispatch_run import project_slug
from harness_sync import weekly_limit

SESSION = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
RUN = "20260101-010101"


def said(text, at="2026-01-01T01:02:03Z"):
    return {"type": "assistant", "timestamp": at, "message": {"content": [{"type": "text", "text": text}]}}


def called(name, **given):
    return {
        "type": "assistant",
        "message": {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": given}]}}


def returned(content, error=False):
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": content, "is_error": error}]}}


def brief(counts):
    """A heading's numbers, without what is empty and says nothing, the ids of what is in work and done, the agents and
    the repositories GitHub was not asked of."""
    return counts and {key: value for key, value in counts.items()
                       if value not in (None, [], {}) and key not in ("busy", "past", "agents", "crews", "untold")
                       and (value or key not in ("done_today", "others", "tracking"))}


@contextlib.contextmanager
def fixed_day():
    day = date.today()
    with contextlib.ExitStack() as held:
        for each in (read_answers, read_graph, read_nights, read_pulls):
            held.enter_context(mock.patch.object(each, "date", mock.Mock(wraps=date, today=lambda: day)))
        yield day


def noon(day):
    return datetime.combine(day, datetime.min.time().replace(hour=12)).astimezone(timezone.utc).isoformat()


class Case(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        base = Path(held.name).resolve()
        self.root, self.repo, self.projects = base / "harness", base / "shop", base / "projects"
        self.put(self.root / ".harness" / "conduct.json", {"repos": ["shop", "absent"]})
        usage = mock.patch.object(weekly_limit, "FILE", str(base / "usage.json"))
        usage.start()
        self.addCleanup(usage.stop)
        self.enterContext(mock.patch.dict(os.environ, {"GH_LIMIT_DIR": str(base / "gh-limit")}))
        self.night = self.repo / "artifacts" / "dispatch" / RUN
        self.entry = {
            "status": "done",
            "issues": [7],
            "worktree": ".claude/worktrees/a",
            "session_id": SESSION,
            "rows": ["| 1 | A1 | 7 | A title | bug | none | Opus | none |"],
            "pr": None,
            "usage": {"input_tokens": 1, "output_tokens": 2},
            "launched": "2026-01-01T01:01:01+00:00"}
        self.state()
        self.folder = self.projects / project_slug(str(self.repo / ".claude/worktrees/a"))
        # What GitHub would answer for each repository, by its slug: (what is open, why it could not be read).
        self.pulls = {}
        reader = types.SimpleNamespace(of=lambda root, path, slug: self.pulls.get(slug, ({}, "")))
        self.runs = rv.Runs(self.root, self.projects, reader)
        self.ask = {"repo": "shop", "run": RUN, "group": "A1"}

    def one_day(self):
        """Today, which the viewer takes for today until the test ends, so a midnight between the two reads changes nothing."""
        return self.enterContext(fixed_day())

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

    def state(self, **fields):
        self.entry.update(fields)
        self.put(self.night / "state.json", {"run": RUN, "groups": {"A1": self.entry}})

    def transcript(self, *records, session=SESSION):
        path = self.folder / f"{session}.jsonl"
        self.put(path, "".join(json.dumps(r) + "\n" for r in records))
        return path

    def working(self, *records, session=SESSION, started=timedelta(0)):
        """A transcript begun `started` after the executor's pid file, as its first entry and the file itself say."""
        at = datetime.now(timezone.utc) + started
        path = self.transcript({"type": "mode", "timestamp": at.isoformat()}, *records, session=session)
        return path, at.timestamp()

    def group(self):
        return self.runs.overview(5)["nights"][0]["groups"][0]


class ListCase(Case):
    def setUp(self):
        super().setUp()
        self.put(self.repo / ".harness" / "config.json", {"task_list": ".todo/shop.md"})
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")

    def tasks(self, repo="shop", **numbers):
        """A list whose sections, named as `Tasks` names them, hold these issues."""
        text = ""
        for section in SECTIONS:
            rows = [HEADERS[section], ["---"] * len(HEADERS[section])]
            for number in numbers.get(section.lower().replace(" ", "_"), ()):
                row = ["—"] * len(HEADERS[section])
                row[NUMBER_AT[section]] = str(number)
                if section in ("Remaining", "Tracking"):
                    row[WAVE] = "1"
                rows.append(row)
            text += f"## {section}\n\n" + "".join(f"| {' | '.join(row)} |\n" for row in rows) + "\n"
        self.put(self.root.parent / ".todo" / f"{repo}.md", text)


class ServerCase(Case):
    def setUp(self):
        super().setUp()
        self.server = rv.serve(self.root, 0, self.projects)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port, self.key = self.server.server_address[1], self.server.key
        self.cookie = f"viewer-{self.port}={self.key}"

    def get(self, path, host=None, **headers):
        """What is answered to a browser that has the key, but for the `headers` given, None being none."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        sent = {
            "Host": host or f"127.0.0.1:{self.port}",
            "Cookie": self.cookie,
            **{name.replace("_", "-"): value for name, value in headers.items()}}
        connection.request("GET", path, headers={name: value for name, value in sent.items() if value is not None})
        answer = connection.getresponse()
        return answer, answer.read().decode()


def scripts(page):
    return "".join(re.findall(r'<script nonce="NONCE">(.*?)</script>', page, re.S))


# The least of a document the page's script needs: it writes an element as its tag, its link and what it holds.
DOCUMENT = r"""
class Node {
  constructor(tag) { this.tag = tag; this.kids = []; this.dataset = {}; this.style = {}; }
  append(...kids) { this.kids.push(...kids); }
  prepend(...kids) { this.kids.unshift(...kids); }
  replaceChildren(...kids) { this.kids = kids; }
  querySelectorAll() { return this.kids; }
  checkVisibility() { return !this.hidden; }
  get childNodes() { return this.kids.map(kid => typeof kid === "string" ? { nodeType: 3, data: kid } : kid); }
  get firstChild() { return this.kids[0] ??= new Node("span"); }
  get lastChild() { return this.kids.at(-1); }
  get selectedOptions() { return []; }
  get tagName() { return this.tag.toUpperCase(); }
  setAttribute(name, value) { (this.attrs ??= {})[name] = value; }
  addEventListener(name, act, capture) { if (capture) this[`on${name}`] = act; }
  set textContent(text) { this.kids = [text]; }
  get textContent() { return this.kids.map(k => k.textContent ?? k).join(""); }
  toString() { return `<${this.tag}${this.href ? ` ${this.href}` : ""}>${this.kids.join("")}</${this.tag}>`; }
}
const given = JSON.parse(require("fs").readFileSync(0, "utf8"));
const held = {}, setTimeout = () => {}, kept = { side: given.side, ...given.flat && { flat: "1" } };
let innerWidth = 1000, innerHeight = 900;
let fetch = () => { throw new Error("no server"); };
const localStorage = { getItem: key => kept[key] ?? null, setItem: (key, value) => { kept[key] = String(value); },
  removeItem: key => { delete kept[key]; } };
const style = { setProperty: (name, value) => { style[name] = value; }, removeProperty: name => { delete style[name]; } };
// An icon reads as the character it is drawn for.
class Sign extends Node { toString() { return this.textContent; } }
class Path2D {}
globalThis.getComputedStyle = node => ({ color: node.style?.color, getPropertyValue: () => "" });
const document = { documentElement: { dataset: {} }, createElement: tag => new Node(tag), createElementNS: (_, tag) => new Sign(tag), getElementById: id => held[id] ??= new Node(id),
  createDocumentFragment: () => new Node("part"), querySelectorAll: () => [], querySelector: tag => document.getElementById(tag),
  body: { style }, hasFocus: () => true };
const location = { hash: "", pathname: "/" }, history = { replaceState: () => {}, pushState: () => {} }, addEventListener = () => {};
const matchMedia = () => ({ addEventListener }), clearTimeout = () => {}, requestAnimationFrame = () => {};
document.getElementById("graph").hidden = document.getElementById("lookup").hidden = true;
// The list is as wide as it was last set, within the bounds its window gives it.
Object.defineProperty(document.getElementById("list"), "offsetWidth",
  { get: () => Math.min(Math.max(parseFloat(style["--side"] ?? 560), 240), 680) });
"""


LIST_DRIVER = r"""
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => process.stdout.write(JSON.stringify({ open: $("runs").textContent, past: $("past").textContent,
  count: $("pastcount").textContent, hidden: !!$("archive").hidden, net: broken[SERVER] ?? "" })));
"""
ONCE_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))];
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => {
  const lines = $("runs").kids.filter(kid => kid.tag === "p"), fold = all($("runs"), node => node.tag === "details" && node.kids[0].dataset.key.startsWith("steps/"))[0];
  process.stdout.write(JSON.stringify({ net: broken[SERVER] ?? "", open: $("runs").textContent.replace(fold?.textContent ?? "", ""), folded: fold?.textContent ?? "",
    cards: all($("runs"), node => node.className === "repo").map(box => box.kids[0].textContent), since: all($("runs"), node => node.className === "repo").map(box => box.kids[0].kids[0].kids.at(-1).title), lines: lines.map(p => p.textContent),
    queue: lines.map(p => [p.textContent, p.kids.filter(kid => kid.tag).map(kid => kid.title)]), titles: all($("runs"), node => node.tag === "b" && node.title).map(b => b.title) }));
});
"""


SEARCH_DRIVER = r"""
process.stdout.write(JSON.stringify(given.map(([query, ...rounds]) => {
  const quest = searchFor(query), known = lexicon();
  return rounds.map(texts => {
    for (const _ of quest.over(texts.map(text => findable(text, known, { shown: text })))) ;
    const all = [...quest.found().keys()].map(thing => thing.shown);
    return { all, best: quest.best().map(thing => thing.shown), said: quest.said(),
      marks: all.map(text => quest.marks(text).map(([from, to]) => text.slice(from, to))) };
  });
})));
"""


# A runner without Node would pass over the page's script unseen, so only a machine outside CI may skip this.
@unittest.skipUnless(shutil.which("node") or os.environ.get("CI"), "needs Node")
class ScriptCase(unittest.TestCase):
    # Where a test sets it, the ISO time the page's clock stands at, so a midnight before Node starts changes nothing.
    clock = None

    def drive(self, driver, given):
        page = whole()
        script = scripts(page)
        if self.clock:
            script = ("globalThis.Date = class extends Date { constructor(...at) { super(...at.length ? at : [%s]); } };\n"
                      % json.dumps(self.clock)) + script
        with tempfile.TemporaryDirectory() as held:
            path = Path(held) / "page.js"
            path.write_text(DOCUMENT + script + driver, encoding="utf-8")
            done = subprocess.run(
                [shutil.which("node") or "node", str(path)],
                input=json.dumps(given),
                capture_output=True,
                encoding="utf-8",
                timeout=60)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)


class RunsCase(ScriptCase):
    def night(self, repo, is_open):
        return {
            "repo": repo,
            "run": RUN,
            "open": is_open,
            "groups": [{"id": "A1", "title": f"{repo} task", "status": "done"}]}

    def conduct(self, step, is_open):
        return {"run": RUN, "open": is_open, "questions": [], "steps": [{"id": step, "status": "done"}]}


# `sent` patches a function of the module, and two patches undone out of turn leave one of them in place for good.
SENDING = threading.Lock()


def sent(waits, names=("shop", "shed"), **more):
    """What the server sends for these tasks, {id: what it waits on}, with `more` fields by id."""
    repos = [task_graph.Repo(name, f"own/{name}", None) for name in names]
    with SENDING, mock.patch.object(
        task_graph,
        "_nodes",
        side_effect=lambda repo, *_: [
                {
                    "id": key,
                    "repo": repo.name,
                    "number": int(key.split("#")[1]),
                    "title": f"title {key}",
                    "state": "ready",
                    "why": "",
                    "reason": "",
                    "new": False,
                    "url": None,
                    "log": None,
                    "severity": None,
                    "group": None,
                    "waits": held,
                    **{"part": task_graph.part(more.get(key, {}).get("state", "ready"))},
                    **more.get(key, {})} for key, held in waits.items() if key.split("#")[0] == repo.name]
    ):
        for repo in repos:
            repo.tasks = task_graph.Tasks()
        return json.loads(json.dumps(task_graph.build(repos, None)))
