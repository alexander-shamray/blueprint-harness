"""What the page keeps over a reload and over a switch between its pages, held in a browser.

A page of the suite's own shows the viewer in a frame, works its controls and sends back what each case found, so the
browser needs no driver.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from viewer import run_viewer as rv, shared
from viewer.cases import RUN, sent

ARCHIVED, OLD = "20251201-010101", "20251101-010101"
PLACES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
BROWSER = next(
    filter(
        None,
        [shutil.which(name) for name in ("google-chrome", "chromium", "chrome", "msedge")]
        + [place for place in PLACES if os.path.exists(place)]),
    None)
# How often the page asks the server, in milliseconds, in place of its own five seconds.
POLL = 200
# How many browsers work at once: with one for each part, a busy machine brings a long journal past the page's bound.
AT_ONCE = 4


def given():
    """What the server answers with: the runs, the graph and the log's entries."""
    def group(gid, title, status="running"):
        return {"id": gid, "title": title, "status": status, "log": True, "issues": [7]}

    def night(repo, run, is_open, *groups):
        return {"repo": repo, "run": run, "open": is_open, "groups": groups}
    graph = sent(
        {"shop#1": [], "shop#2": ["shop#1"], "shop#3": [], "shop#4": [], "shed#1": [], "shed#2": ["shed#1"]},
        ("shop", "shed", "yard"),
        **{
            "shop#3": {"state": "paused"},
            "shop#4": {"state": "tracking"},
            "shed#1": {"new": True},
            "shop#1": {"state": "work", "log": {"repo": "shop", "run": RUN, "group": "A2"}},
            "shed#2": {"state": "waits", "sync": True}})
    for repo in graph["repos"][1:]:
        repo["bumps"] = [{"number": 5, "title": "Bump", "url": "https://example.com/5", "issue": 1, "work": False}]
    says = [{"kind": "tool", "tool": "Bash", "title": f"command {n}", "text": "output\n" * 3} if n % 5 == 0 else
            {"kind": "say", "title": "", "text": f"line {n}"} for n in range(150)]
    steps = [{"id": "S1", "status": "done", "kind": "run", "repo": "shop"}]
    # The executors of the made-up run, with a move for the button that opens the day's.
    pool = {
        "working": 1,
        "limit": 2,
        "range": [1, 4],
        "free": 1,
        "kept": False,
        "mode": "speed",
        "moves": [
            {"at": "2026-01-01T10:00:00+00:00", "from": 3, "to": 2, "by": "the run", "kind": "overload"}],
        "idle": [],
        "machine": None,
        "idled": None,
        "at": "2026-01-01T12:00:00+00:00"}
    # More that are ready than a list shows at first, the longest title first.
    able = [f"shed#{n}" for n in range(1, 13)]
    counts = {
        "ready": 12,
        "running": 1,
        "standing": 2,
        "done": 1,
        "able": able,
        "parts": {"tasks": ["shop#2"], "paused": ["shop#3"]},
        "stale": {"at": "2026-01-01T12:00:00+00:00", "repos": ["shop"]}}
    tasks = {
        **{key: {
            "title": f"title {n} {'of many words ' * (20 if n == 0 else 1)}".strip(),
            "why": "ready",
            "url": f"https://example.com/{n}",
            "severity": "low" if n > 9 else "high",
            "kind": "bug"} for n, key in enumerate(able)},
        "shop#2": {"title": "second", "why": "ждёт #1", "url": "https://example.com/2"}}
    # What the search over every journal finds of the log above: a command and a line, by their places in it.
    hits = [{
        "at": 1767225600000,
        "kind": kind,
        "place": f"{nth}.0",
        "session": "s1",
        "agent": "",
        "about": "",
        "text": text}
            for kind, nth, text in (("tool", 30, "Bash command 30 output"), ("say", 33, "  line 33"))]
    search = {
        "groups": [{"repo": "shop", "run": RUN, "group": "A1", "title": "task 1", "more": True, "hits": hits}],
        "similar": False,
        "cut": False,
        "full": False,
        "state": {"until": 1767225600000, "left": 0, "floor": 0},
        "runs": [{"repo": "shop", "run": RUN}, {"repo": "shed", "run": ARCHIVED}, {"repo": "conduct", "run": RUN}]}
    item = {
        "title": "Title",
        "question": "",
        "since": None,
        "day": "",
        "holds": 1,
        "steps": 0,
        "command": "",
        "url": None,
        "pr": None,
        "held": ["shop#2"],
        "by_hand": False,
        "tasks": [{"id": "shop#3", "severity": "high", "kind": "bug"}]}
    yours = {
        "now": [{**item, "id": "shop#3", "what": "Which operator is it to be", "command": "! bash x.sh"}],
        "dated": [{**item, "id": "shop#4", "what": "Rewrite the history", "day": "2099-01-01"}],
        "conductor": [],
        "unsaid": []}
    pulls = [{
        "number": number,
        "title": f"pull {number}",
        "url": f"https://example.com/pull/{number}",
        "state": state,
        **now}
             for number, state, now in ((4, "closed", {}), (6, "merged", {}), (9, "red", {"now": True}))]
    links = {key: {"url": "https://example.com/issue", "pulls": some} for key, some in (
        ("shop#7", pulls),
        ("shop#3", pulls[:1]),
        ("shed#1", pulls[1:2]))}
    sources = [
        {"name": "shop: список задач", "at": None, "wrong": "", "note": ""},
        {"name": "shop: GitHub", "at": "2026-01-01T12:00:00+00:00", "wrong": "HTTP 502", "note": ""}]
    return {
        "search": search,
        "runs": {
            "tasks": tasks,
            "links": links,
            "yours": yours,
            "sources": sources,
            "conducts": [{
                "run": RUN,
                "open": True,
                "questions": [],
                "steps": steps,
                "log": True,
                "counts": counts,
                "pool": pool}],
            "nights": [
                night(
                    "shop",
                    RUN,
                    True,
                    *[group(f"A{n}", f"task {n}") for n in range(1, 30)],
                    group("D1", "finished", "done")),
                night("shed", ARCHIVED, False, group("B1", "archived", "done"))]},
        "old": [night("yard", OLD, False, group("C1", "old", "done"))],
        "graph": {**graph, "links": links},
        "log": says,
        "agents": [{"id": "agent-one", "title": "reviewer"}],
        "session": "s1"}


class Runs:
    """The answers of `run_viewer.Runs` from what the case has given."""

    def __init__(self):
        self.given = given()

    def overview(self, limit, recent=False):
        runs = self.given["runs"]
        return {**runs, "nights": runs["nights"] + (self.given["old"] if limit > 5 else [])}

    def graph(self):
        return self.given["graph"]

    def search(self, query):
        """What was given, for any words, with what was asked for as the task's name."""
        found = self.given["search"]
        asked = " ".join(f"{name}={query[name]}" for name in ("repo", "run", "kind") if query.get(name))
        return {
            **found,
            "groups": [{**group, "title": asked or group["title"]} for group in found["groups"]] if query.get("q") else []}

    def log(self, query):
        """A log each entry of which is a byte long. It is one piece, or as many entries to a piece as `piece` says."""
        agent, session = query.get("agent", ""), self.given["session"]
        if agent and agent not in [each["id"] for each in self.given["agents"]]:
            raise shared.NotFound("журнал не читается")
        log, moved = self.given["log"], query.get("session", "") not in ("", session)
        start, end = (None if moved or name not in query else int(query[name]) for name in ("from", "before"))
        first = max(0, (len(log) if end is None else end) - self.given.get("piece", len(log))) if start is None else start
        after = len(log) if end is None else end
        return {
            "session": session,
            "agent": agent,
            "agents": self.given["agents"],
            "reset": start is None and end is None,
            "sifted": False,
            "first": first,
            "older": first > 0,
            "next": after,
            "more": False,
            "entries": [{**entry, "place": f"{n}.0"} for n, entry in enumerate(log[first:after], first)],
            "numbers": {"all": len(log), "found": len(log), "before": first, "after": 0}}


# What a page asked for with the word does before its own script: its storage fails, or its runs come last.
STORAGE = {
    "late": 'const answer = window.fetch; window.fetch = async path => { if (path.startsWith("/api/runs")) '
            'await new Promise(done => setTimeout(done, 600)); return answer(path); };',
    "off": 'Object.defineProperty(window, "localStorage", { get() { throw new DOMException("off", "SecurityError"); } });',
    "full": 'Storage.prototype.setItem = () => { throw new DOMException("full", "QuotaExceededError"); };'}


# A script that does not even start says so at once.
WATCH = """onerror = said => { fetch("/done", { method: "POST", body: JSON.stringify({ "the suite's script": said, "": "" }) }); };"""


KEY = "k" * 43


# What a case needs of the page in the frame. A top-level function of a module is no property of its window, so the part
# that has one of these puts it there.
ASKED = ("bring", "findable", "searcher", "snap", "take", "turnTo", "write")


def asked(text):
    here = [name for name in ASKED if re.search(rf"^(?:async )?function {name}\(", text, re.M)]
    return f"{text}Object.assign(window, {{ {', '.join(here)} }});\n" if here else text


def handler(runs, port, script, done):
    class Handler(rv.handler(runs, port, KEY)):
        def send_header(self, name, value):
            super().send_header(name, value.replace("frame-ancestors 'none'", "frame-ancestors 'self'"))

        def _send(self, status, kind, body, policy="default-src 'none'", keep=False):
            if kind == "text/html" and self.path != "/suite":
                text, broken = body.decode(), STORAGE.get(self.path.partition("?")[2])
                body = (text.replace('">\n"use strict";', f'">\n"use strict";\n{broken}', 1) if broken else text).encode()
            elif kind == "text/javascript":
                body = asked(body.decode().replace("5000)", f"{POLL})").replace("wait = 5000", f"wait = {POLL}")).encode()
            super()._send(status, kind, body, policy, keep)

        def do_GET(self):
            if self.path != "/suite":
                return super().do_GET()
            page = ('<!doctype html><meta charset="utf-8"><style>body { margin: 0 } iframe { border: 0; width: 1500px; height: 850px }'
                    f"</style><iframe></iframe><script>{WATCH}</script><script>(() => {{{script}}})();</script>")
            return self._send(200, "text/html", page.encode(), "default-src 'self' 'unsafe-inline'", keep=True)

        def do_POST(self):
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/given":
                runs.given = {**given(), **value}
            else:
                done.update(value)
            self._json(200, {})

    return Handler


# What a case works the page with, and reads off what it shows.
TOOLS = r"""
const frame = document.querySelector("iframe"), POLL = %d;
let win, doc;
const pause = ms => new Promise(done => setTimeout(done, ms)), $$ = (selector, of = doc) => [...of.querySelectorAll(selector)], $ = selector => doc.querySelector(selector);
const same = (got, want, what) => { const [a, b] = [got, want].map(v => JSON.stringify(v)); if (a !== b) throw new Error(`${what}: ${a}, not ${b}`); };
const until = async (test, what, bound = 8000) => { for (const end = performance.now() + bound; performance.now() < end; await pause(10)) { try { const got = test(); if (got) return got; } catch {} }
  throw new Error(`never came: ${what}`); };
const post = (path, value) => fetch(path, { method: "POST", body: JSON.stringify(value) });
const showing = () => !$("#graph").hidden, chosen = () => $('.task[aria-current="true"]')?.dataset.key ?? null;
const part = name => new URLSearchParams(win.location.hash.split("&").slice(1).join("&")).get(name);
const entries = () => $$("#log .entry");
// The list is drawn, the log has come whole, and the graph has been laid out and drawn.
async function ready(of = win) {
  await until(() => of.document.readyState === "complete" && $$("#runs h2", of.document).length, "the list");
  await until(() => !$("#runs .task[aria-current=true], #past .task[aria-current=true]") || entries().length >= 150, "the log");
  if (showing()) await until(() => $$("#islands .chip").length, "the graph");
  await pause(60);
}
async function away() { frame.src = "about:blank"; await until(() => frame.contentWindow.location.href === "about:blank" && !frame.contentDocument.scripts.length, "a blank page"); }
async function open(path = "/", record = null, changed = {}) {
  await away(); localStorage.clear(); await post("/given", changed);
  if (record !== null) localStorage.setItem("viewer", typeof record === "string" ? record : JSON.stringify({ v: 1, ...record }));
  await enter(path);
}
async function enter(path) { frame.src = path; await until(() => frame.contentWindow.location.pathname === "/" && frame.contentDocument.querySelector("#view"), path);
  win = frame.contentWindow; doc = frame.contentDocument; await ready(); }
async function reload() { const old = win.document; win.location.reload(); await until(() => frame.contentDocument !== old && frame.contentDocument.querySelector("#view"), "a reload");
  win = frame.contentWindow; doc = frame.contentDocument; await ready(); }
const place = () => showing() ? "graph" : $("#lookup").hidden ? "log" : "search";
const slash = box => box.dispatchEvent(new win.KeyboardEvent("keydown", { key: "/", code: "Slash", bubbles: true, cancelable: true }));
const to = async page => { if (place() !== page) { if (page === "search") slash(doc.body); else $(page === "log" ? "#tolog" : "#tograph").click(); await ready(); } };
const pressed = () => $$("#view button").map(b => b.getAttribute("aria-pressed"));
const toGraph = () => to("graph"), toLog = () => to("log"), toSearch = async () => { await to("search"); await until(() => $("#lookrun").options.length > 1, "the choices"); };
const type = (box, text, name = "input") => { box.value = text; box.dispatchEvent(new win.Event(name, { bubbles: true })); };
const wheel = (box, deltaY = -100) => box.dispatchEvent(new win.WheelEvent("wheel", { deltaY, clientX: 400, clientY: 300, bubbles: true, cancelable: true }));
const key = (box, name) => { for (const each of ["keydown", "keyup"]) box.dispatchEvent(new win.KeyboardEvent(each, { key: name, bubbles: true, cancelable: true })); };
const scroll = async (box, top) => { box.scrollTop = top; wheel(box, 0); await pause(60); };
const pick = id => { type($("#find"), id); key($("#find"), "Enter"); };
const counted = async shown => { await until(() => $("#count").textContent.startsWith(`${shown} из `), `${shown} entries`); await pause(60); };
const button = (row, text) => $$(`${row} button`).find(b => b.textContent.includes(text));
const boxes = () => $$(FILTERS).map(chip => chip.getAttribute("aria-pressed") === "true");
const rough = view => view && { ...view, by: view.by.map(Math.round), dist: Math.round(view.dist), first: 0, whole: Math.round(view.whole) };
const camera = () => rough(win.snap());
const top = box => Math.round($(box).scrollTop);
const run = async (name = "A1") => { $(`[data-key$="/${name}"]`).click(); await until(() => entries().length >= 150, "the log"); };
// The theme by its choice in the menu, and all that shows which is on.
const wears = name => $(`#theme [value=${name}]`).click(), menu = () => $("#theme").matches(":popover-open");
const worn = () => [$("#theme :checked").value, doc.documentElement.dataset.theme ?? null, win.getComputedStyle(doc.body).backgroundColor];
const GROUND = { light: "rgb(241, 243, 246)", dark: "rgb(18, 20, 23)" }, dressed = name => [name, name, GROUND[name]];
// A run at work on two tasks, one of them with a title of 120 characters, and what each row of theirs shows.
const TITLE = "Строка задачи на телефоне показывает название целиком и говорит, что с задачей происходит сейчас и с какого времени ".padEnd(120, "и");
const ago = minutes => new Date(Date.now() - minutes * 6e4).toISOString();
const atWork = () => { const { runs } = given, [night, ...rest] = runs.nights, [first, second, ...others] = night.groups, [run] = runs.conducts;
  const groups = [{ ...first, alive: true, stage: "review", rounds: 2, stage_since: ago(75) }, { ...second, issues: [3], alive: true, stage: "", launched: ago(5) }, ...others.map(g => ({ ...g, issues: [] }))];
  const tasks = { ...runs.tasks, "shop#7": { title: TITLE, url: "https://example.com/7", severity: "critical", kind: "bug", why: "" }, "shop#3": { title: "Коротко", url: "https://example.com/3", severity: "low", kind: "documentation", why: "" } };
  return { runs: { ...runs, tasks, nights: [{ ...night, groups }, ...rest], conducts: [{ ...run, counts: { ...run.counts, running: 2, busy: ["shop#7", "shop#3"] } }] } }; };
// A typeface as wide as any a system puts in the place of the page's own.
const wide = () => { doc.body.style.fontFamily = "Verdana, 'DejaVu Sans', sans-serif"; };
const middle = e => { const { top, bottom } = e.getBoundingClientRect(); return (top + bottom) / 2; };
const rowsAtWork = async () => { button("#runs", "в работе").click(); return until(() => $$("#runs .job").length === 2 && $$("#runs .job"), "the rows"); };
const spread = row => { const at = [".grade", ".kind", ".where > a"].map(part => middle(row.querySelector(part))); return Math.max(...at) - Math.min(...at); };
const moved = async () => { await toGraph(); await until(() => $("#blank").hidden, "the islands"); wheel($("#space")); key($("#space"), "ArrowLeft"); await pause(60); };
""" % POLL

# Every control of the three pages by a selector: what sets it, and what it then shows. One that is not kept says why.
CONTROLS = r"""
const chooses = (box, value) => ({ set: async () => { await toSearch(); type($("#look"), "line"); type($(box), value, "change"); await until(() => $$("#hits .hit").length, "the hits"); },
  read: () => [$(box).value, $("#hits h2")?.textContent], late: () => $$("#hits .hit").length });
// The list of what is ready, opened.
const ready12 = async () => { $("#runs button.num").click(); await until(() => $$("#runs .job").length === 10, "the rows"); };
const KEPT = {
  "#look": { set: async () => { await toSearch(); type($("#look"), "line 33"); }, read: () => [$("#look").value, $$("#hits mark").map(m => m.textContent)], late: () => $$("#hits mark").length },
  "#lookrepo": chooses("#lookrepo", "shed"), "#lookrun": chooses("#lookrun", `conduct/${RUN}`), "#lookkind": chooses("#lookkind", "error"), "#lookdays": chooses("#lookdays", "30"),
  "#hits .hit": { set: async () => { await toSearch(); type($("#look"), "line"); (await until(() => $$("#hits .hit")[1], "the hits")).click(); await until(() => $(".entry.at"), "the entry"); await pause(60); },
    read: () => [chosen(), part("run"), top("#log"), $("#follow").checked] },
  "#view button": { set: toGraph, read: () => [showing(), pressed()] },
  "#runs .task, #past .task": { set: () => run("A2"), read: () => [chosen(), part("run")] },
  "#runs details > summary": { set: () => $("#runs details > summary").click(), read: () => $$("#runs details").map(d => d.open) },
  "#past details > summary": { set: () => { $("#archive > summary").click(); $("#past .idle > summary").click(); }, read: () => $$("#past .idle").map(d => d.open) },
  "#theme input": { set: () => { $("#themes").click(); wears("dark"); }, read: worn },
  "#data": { set: () => $("#data").click(), read: () => [$("#data").getAttribute("aria-expanded"), $("#sources").offsetHeight > 0] },
  "#yours h2 button": { set: () => $("#yours h2 button").click(), read: () => [$("#yours h2 button").getAttribute("aria-expanded"), $("#yours h2").textContent, $$("#yours .job").length] },
  "#yours .job .name": { set: () => { $("#yours h2 button").click(); $("#yours .job .name").click(); }, read: () => $$("#yours .job").map(li => li.textContent) },
  "#yours .tally button": { set: () => { $("#yours h2 button").click(); $("#yours .tally button").click(); }, read: () => $$("#yours .tally button").map(b => b.getAttribute("aria-pressed")) },
  "#runs button.num": { set: () => $("#runs button.num").click(), read: () => $$("#runs button.num").map(b => [b.getAttribute("aria-expanded"), b.textContent]) },
  "#runs .chip": { set: () => { $$("#runs button.num")[1].click(); $("#runs .chip + .chip").click(); },
    read: () => [$$("#runs .chip").map(b => b.getAttribute("aria-expanded")), $$("#runs .parts").map(ul => ul.hidden ? "" : ul.textContent)] },
  "#runs .tally button": { set: async () => { await ready12(); $$("#runs .tally button")[1].click(); }, read: () => [$$("#runs .tally button").map(b => b.getAttribute("aria-pressed")), $$("#runs .job").length] },
  "#runs .job .name": { set: async () => { await ready12(); $("#runs .job .name").click(); }, read: () => $$("#runs .job").map(li => [li.querySelector(".name").getAttribute("aria-expanded"), li.textContent]) },
  "#runs .tasks > .dim, #yours .tasks > .dim": { set: async () => { await ready12(); $("#runs .tasks > button").click(); }, read: () => [$$("#runs .job").length, $("#runs .tasks > button")?.textContent] },
  ".pulls button": { set: () => $("#runs .pulls button").click(), read: () => [$("#runs .pulls button").getAttribute("aria-expanded"), $("#runs .pulls").innerText] },
  "#resources > summary": { set: () => $("#resources > summary").click(), read: () => [$("#resources").open, $("#strip").offsetWidth > 0] },
  "#resources .cap button": { set: () => $("#resources .cap button").click(),
    read: () => [$("#resources .cap button").getAttribute("aria-expanded"), $("#resources .rest-of").textContent] },
  "#archive > summary": { set: () => $("#archive > summary").click(), read: () => $("#archive").open },
  "#all": { set: () => $("#all").click(), read: () => [$("#all").checked, $$("#past .task").length], late: () => $$("#past .task").length === 2 },
  "#split": { set: () => key($("#split"), "ArrowRight"), read: () => $("#list").offsetWidth },
  "#agent": { set: async () => { await run(); type($("#agent"), "agent-one", "change"); await until(() => entries().length >= 150, "the agent's log"); },
    read: () => [$("#agent").value, chosen()] },
  "#kind": { set: async () => { await run(); type($("#kind"), "tool", "change"); }, read: () => [$("#kind").value, $("#count").textContent] },
  "#search": { set: async () => { await run(); type($("#search"), "line 14"); await counted(10); }, read: () => [$("#search").value, $("#count").textContent] },
  "#follow": { set: async () => { await run(); $("#follow").click(); }, read: () => $("#follow").checked },
  "#log": { set: async () => { await run(); await scroll($("#log"), 900); }, read: () => [top("#log"), $("#follow").checked] },
  "#find": { set: async () => { await toGraph(); type($("#find"), "shed"); }, read: () => $("#find").value },
  "#reset": { set: async () => { await toGraph(); $("#states button").click(); $("#reset").click(); }, read: () => [boxes(), $("#hid").textContent, $("#reset").hidden] },
  "#home": { set: async () => { await moved(); $("#home").click(); await pause(60); }, read: camera },
  "#centre": { set: async () => { await moved(); $("#centre").click(); await pause(60); }, read: camera },
  "#flat": { set: async () => { await toGraph(); $("#flat").click(); await pause(60); }, read: () => [$("#flat").ariaLabel, $("#how").textContent] },
  "#near": { set: async () => { await toGraph(); $("#near").click(); await pause(60); }, read: camera },
  "#far": { set: async () => { await toGraph(); $("#far").click(); await pause(60); }, read: camera },
  "#help": { set: async () => { await toGraph(); $("#help").click(); }, read: () => [$("#how").hidden, $("#help").ariaExpanded] },
  "#whole": { set: async () => { await toGraph(); pick("shop#1"); button("#card", "Только").click(); $("#whole").click(); await pause(60); },
    read: () => [$("#whole").hidden, $("#hid").textContent, part("task")] },
  "#space": { set: moved, read: camera },
  "#card button": { set: async () => { await toGraph(); pick("shop#1"); button("#card", "Только").click(); await pause(60); },
    read: () => [$("#card").textContent, $("#whole").hidden, $("#hid").textContent, part("task")] },
  "#foot button": { set: async () => { await toGraph(); $("#foot button").click(); }, read: () => $("#card").textContent },
};
// Each chip of the filters is a control of its own.
const FILTERS = "#states button, #islands button";
const PASSED = { "a": "leads out of the page", ".lack": "opens the sources, kept as #data's", "#themes": "opens the menu, which closes by itself", "#mine": "leads to the journal, which is kept as #view's", "#pool": "opens the panel, which is kept as its summary's", "#yours": "takes the focus alone", "#back": "leads back a step", "#log .edge": "brings the rest of the journal, whose place is kept", "#sifts": "unfolds the journal's selects, which are kept as their own", "#filters": "unfolds the graph's filters, which are kept as their own", "#version": "tells the window under the list", "#yours .owed button": "copies", "#log .entry summary": "one entry's own output, of thousands" };
const CONTROL = "button, input, select, textarea, summary, a, canvas, [tabindex], [contenteditable]";
const unnamed = () => $$(CONTROL).filter(e => ![...Object.keys(KEPT), FILTERS, ...Object.keys(PASSED)].some(names => e.matches(names)));
"""

CASES = r"""
const cases = {};
async function keeps({ set, read, late }) {
  await open(); const before = read(); await set(); if (late) await until(late, "the change"); await pause(60);
  const want = read(), page = place(), other = page === "graph" ? "log" : "graph";
  await reload(); if (late) await until(late, "the change after a reload");
  same(read(), want, "after a reload"); same(place(), page, "the page after a reload");
  await to(other); await pause(2 * POLL); await to(page); if (late) await until(late, "the change after a switch"); same(read(), want, "after a switch and back");
  // Set on one page, reloaded on the other.
  await to(other); await reload(); await to(page); if (late) await until(late, "the change after both");
  same(read(), want, "after a switch, a reload and back");
  return [before, want];
}
// An action that takes the page back to how it opens leaves nothing to tell from the first view.
const BACK = ["#reset", "#home"];
for (const [selector, control] of Object.entries(KEPT)) cases[`kept: ${selector}`] = async () => {
  const [before, want] = await keeps(control);
  if (!BACK.includes(selector) && JSON.stringify(before) === JSON.stringify(want)) throw new Error("the case sets nothing");
};
// The rows hold thirteen states, the syncs, the new alone, and three repositories.
for (let n = 0; n < 18; n++) cases[`kept: filter ${n}`] = () => keeps({ read: boxes,
  set: async () => { await toGraph(); same($$(FILTERS).length, 18, "the chips"); $$(FILTERS)[n].click(); } });
cases["kept: the scroll of the list"] = () => keeps({ set: () => scroll($("#list"), 300), read: () => top("#list") });

cases["owner: the header's button opens the list from the graph, and says how long it is"] = async () => {
  await open(); await scroll($("#list"), 300); await toGraph(); same($("#mine").textContent, "ждёт вас 1", "the number"); $("#mine").click(); await pause(60);
  same([showing(), top("#list"), doc.activeElement.id, $$("#yours .job").length], [false, 0, "yours", 2], "the list");
  const what = $("#yours .job .name"); same(what.offsetHeight < 30, true, "one line"); what.click(); same($("#yours code").textContent, "! bash x.sh", "the command");
};
cases["owner: what waits is one line, and a question asked now stands beside it, at every width"] = async () => {
  const { yours: { now: [item], dated }, ...runs } = given.runs, asked = { ...item, id: "Q7", question: "Q7", title: "", tasks: [], what: "Approve the merge ".repeat(20).trim() };
  for (const [side, narrow] of [[620, false], [320, true]]) {
    await open("/", { side }, { runs: { ...runs, yours: { now: [asked, item], dated, conductor: [], unsaid: [] } } });
    const line = () => $("#yours h2 button"), at = e => e.getBoundingClientRect(), wide = () => $("#list").scrollWidth <= $("#list").clientWidth, seen = () => $$("#yours .job").map(li => li.querySelector(".name").textContent);
    same([seen().length, $("#yours .asked .name").textContent, wide()], [1, asked.what, true], `folded at ${side}`);
    if (!narrow) same(line().offsetHeight < 30, true, "one line");
    line().focus(); line().click(); same([seen().length, $("#yours .asked").hidden, wide()], [3, true, true], `opened at ${side}`);
    const ages = $$("#yours .age").filter(e => e.textContent); same(ages.length, 1, "the day"); same(Math.abs(at(ages[0]).top - at(ages[0].closest("li").querySelector(".grade")).top) < 8, true, `beside the number at ${side}`);
    await pause(3 * POLL); same([line().getAttribute("aria-expanded"), seen().length, doc.activeElement === line()], ["true", 3, true], "after new answers");
  }
};
// The run and its three cards: what one repository has of one digit another has of three, and one was not read today.
const fourHeads = () => { const { nights, conducts, ...runs } = given.runs, week = Array.from({ length: 14 }, (_, n) => `shop#${n + 1}`), some = { able: ["shop#2"], busy: ["shop#2"], past: ["shop#2"], parts: { tasks: ["shop#2"] }, agents: 1 };
  const card = (repo, counts) => ({ ...nights[0], repo, started: new Date().toISOString(), counts: { ...some, ...counts } });
  const cards = [card("blueprint-harness", { ready: 114, running: 12, standing: 126, done: 548, done_today: 42, others: 8, filed: week, tracking: 2, syncs: 1 }),
    card("shop", { ready: 1, running: 1, standing: 7, done: 4, done_today: 0, others: 0, filed: [] }), card("shed", { ready: 0, running: 0, standing: 21, done: 13, done_today: 1, others: null, filed: null, untold: ["shed"] })];
  return { runs: { ...runs, nights: cards, conducts: [{ ...conducts[0], started: "2026-01-01T10:00:00Z", counts: { ...some, ready: 115, running: 13, standing: 154, done: 565, done_today: 43, others: 8, filed: week, untold: ["shed"], tracking: 2 } }] } }; };
cases["head: what the numbers lack is said under them, and pressed it opens the sources"] = async () => {
  const told = fourHeads(), [run] = told.runs.conducts, at = new Date(Date.now() - 2e6).toISOString(), lines = () => $$("#runs .total > .head .lack");
  try { for (const width of [1920, 1050, 360]) {
    frame.style.width = `${width}px`; Object.assign(run.counts, { stale: { at, repos: ["blueprint-harness", "a-much-longer-shop-frontend"] }, unread: ["a-shop-admin"] });
    await open("/", null, told); await until(() => lines().length === 2, "the lines"); const figures = edges($("#runs .total .figures")), list = edges($("#list"));
    for (const line of lines()) { const { top, right } = edges(line); same([top >= figures.bottom - 1, right <= list.right, line.scrollWidth <= line.clientWidth], [true, true, true], `under the numbers and whole at ${width}: ${line.textContent}`); }
    // Wider letters are cut by design, so a wide typeface, as a Linux runner's own is, is drawn in to the width the column is for.
    for (const face of ["", "Verdana, DejaVu Sans, sans-serif"]) { doc.body.style.fontFamily = face;
      for (const day of $$("#runs .day")) { const pen = doc.createElement("canvas").getContext("2d"), text = "сегодня 43 (+8 сторонних)", { fontSize, fontFamily } = win.getComputedStyle(day); pen.font = `${fontSize} ${fontFamily}`;
        day.style.letterSpacing = `${Math.min(0, (134 - pen.measureText(text).width) / text.length)}px`; }
      for (const day of $$("#runs .day, #runs .day > span")) same(day.scrollWidth <= day.clientWidth + 1, true, `whole at ${width}: ${day.textContent}`); }
    doc.body.style.fontFamily = "";
    same($("#sources").hidden, true, "closed"); for (const line of lines()) { line.click(); same([$("#sources").hidden, doc.activeElement.id], [false, "data"], "the sources"); }
    $("#data").click(); run.counts.stale = run.counts.unread = null; await post("/given", told); await until(() => !lines().length, "the lines gone"); }
  } finally { frame.style.width = ""; }
};
const edges = e => e.getBoundingClientRect(), whole = n => Math.round(n), heads = () => $$("#runs .head");
cases["head: the figures stand in the same columns on one line in every card, and nothing wraps, at every width"] = async () => {
  try { for (const [width, side, lines] of [[1920, null, 2], [1050, null, 4], [360, null, 5]]) {
    frame.style.width = `${width}px`; await open("/", side, fourHeads()); await until(() => heads().length === 4, "the heads");
    const lefts = heads().map(head => $$(".num", head).map(num => whole(edges(num.querySelector("b")).left)));
    same(lefts, lefts.map(() => lefts[0]), `the columns at ${width}`);
    const steps = lefts[0].slice(1).map((left, n) => left - lefts[0][n]); same(Math.max(...steps) - Math.min(...steps) <= 2, true, `columns as wide at ${width}: ${steps}`);
    for (const head of heads()) {
      const tops = part => new Set($$(part, head).map(e => whole(edges(e).top))).size, name = head.textContent;
      same([tops(".num b"), tops(".num .line"), new Set($$(".num b", head).map(b => win.getComputedStyle(b).fontSize)).size], [1, 1, 1], `one line and one size at ${width} in ${name}`);
      for (const e of $$(".num b, .num .line, .crew, .day > span", head)) same(new Set([...e.getClientRects()].map(r => whole(r.top))).size === 1 && edges(e).height < 32, true, `one line at ${width}: ${e.textContent}`);
    }
    const under = whole(edges($(".figures")).top) >= whole(edges($(".head h2")).bottom); same(under, lines > 2, `the figures under the name at ${width}`);
    if (lines === 2) same(edges(heads()[1]).height < 60, true, `two lines: ${edges(heads()[1]).height}`);
    same([$("#list").scrollWidth <= $("#list").clientWidth, doc.documentElement.scrollWidth <= win.innerWidth], [true, true], `nothing to scroll sideways at ${width}`);
  } } finally { frame.style.width = ""; }
};
cases["head: the keyboard goes through the four, each opens its own, and the open one is marked"] = async () => {
  await open("/", null, fourHeads()); await until(() => heads().length === 4, "the heads"); const four = () => $$("button.num", heads()[1]); same(four().length, 4, "the buttons");
  const order = [...doc.querySelectorAll("button, summary, input, select")].filter(e => four().includes(e)); same(order.map(e => e.dataset.key.split("/").at(-1)), ["ready", "running", "standing", "done"], "the order");
  for (const at of [0, 1, 2, 3]) {
    const b = four()[at], shut = win.getComputedStyle(b).backgroundColor; b.focus({ focusVisible: true }); same([doc.activeElement === b, b.tabIndex, win.getComputedStyle(b).outlineStyle], [true, 0, "solid"], `the frame of ${at}`);
    b.click(); same(four().map(e => e.getAttribute("aria-expanded") === "true"), [0, 1, 2, 3].map(n => n === at), `opened ${at}`); same(win.getComputedStyle(four()[at]).backgroundColor !== shut, true, "the mark");
    if (at === 3) same([$("#runs .filed").textContent, $$("#runs .filed + .tasks .job").length], ["Заведены сегодня: 14", 10], "what was filed today");
    await pause(2 * POLL); same(doc.activeElement === four()[at], true, "the focus after an answer"); four()[at].click();
  }
};
cases["owner: the list has no frame before the first answer"] = async () => {
  const page = await (await fetch("/")).text(); same(new DOMParser().parseFromString(page, "text/html").getElementById("yours").hidden, true, "the block");
};
cases["every control is kept or named as not kept"] = async () => {
  await open(); await run(); const seen = new Set(), look = () => { same(unnamed().map(e => e.outerHTML), [], "controls named nowhere");
    for (const names of [...Object.keys(KEPT), FILTERS, ...Object.keys(PASSED)]) if ($(names)) seen.add(names); };
  $("#runs button.num").click(); $$("#runs button.num")[1].click(); $("#yours h2 button").click(); $("#yours .job .name").click(); look(); await toSearch(); type($("#look"), "line"); await until(() => $$("#hits .hit").length, "the hits"); look(); await toGraph(); look(); pick("shop#1"); look(); button("#card", "Только").click(); await pause(60); look(); $("#foot button").click(); look();
  const { fetch } = win; win.fetch = path => path.includes("before=") ? new Promise(() => {}) : fetch(path); await post("/given", { piece: 100 }); await toLog(); $('[data-key$="/A3"]').click(); await until(() => $("#log .edge"), "the edge"); look();
  same([...Object.keys(KEPT), FILTERS, ...Object.keys(PASSED)].filter(names => !seen.has(names)), [], "names of no control");
  $("#sift").append(doc.createElement("button")); same(unnamed().length, 1, "a control added");
};
cases["all of it at once"] = async () => {
  await open(); await run("A3"); type($("#kind"), "say prompt pr compact", "change"); type($("#search"), "line"); await counted(120); await scroll($("#log"), 700); await scroll($("#list"), 200);
  await toGraph(); $$(FILTERS)[4].click(); pick("shop#1"); wheel($("#space")); await pause(60);
  const read = () => [boxes(), camera(), part("task"), part("run"), $("#kind").value, $("#search").value], want = read();
  await reload(); same(read(), want, "the graph"); await toLog(); same([top("#log"), top("#list"), chosen()], [700, 200, `shop/${RUN}/A3`], "the journal");
};
cases["a reader's place holds as entries come in while the graph is shown, and over a reload"] = async () => {
  await open(); await run(); await scroll($("#log"), 900);
  const at = () => { const box = $("#log").getBoundingClientRect(); return entries().find(e => e.getBoundingClientRect().bottom > box.top + 1).textContent; }, want = at();
  const more = [...given.log, ...Array.from({ length: 9 }, (_, n) => ({ kind: "say", title: "", text: `later ${n}` }))];
  await toGraph(); await post("/given", { log: more }); await until(() => entries().length === 159, "the new entries"); await toLog(); same(at(), want, "after the graph");
  await reload(); await until(() => entries().length === 159, "the log"); await pause(60); same(at(), want, "after a reload");
};
const whose = () => $("#agent").selectedOptions[0]?.textContent;
cases["with nothing chosen the conductor's journal stands open, and its controls act on it"] = async () => {
  await open(); const stands = () => until(() => entries().length === 150 && whose() === "оркестратор", "the conductor's journal"); await stands(); same([chosen(), part("run")], [null, ""], "nothing is chosen");
  type($("#search"), "line 14"); await counted(10); type($("#search"), ""); await counted(150); type($("#kind"), "tool", "change"); await counted(30); type($("#kind"), "", "change"); await counted(150);
  type($("#agent"), "agent-one", "change"); await until(() => entries().length === 150, "the agent's log"); await scroll($("#log"), 900); const was = [whose(), top("#log"), $("#follow").checked];
  // The reader's place in it is kept as in a chosen one.
  await reload(); await until(() => entries().length === 150 && top("#log") === 900, "the place"); same([whose() === "агент: reviewer", top("#log"), $("#follow").checked], [was[0] === "агент: reviewer", ...was.slice(1)], "after a reload"); same(chosen(), null, "still nothing chosen");
  // It gives way to a task, and is back once that is let go.
  await run("A2"); same(whose(), "сама задача", "a task's"); win.history.back(); await until(() => chosen() === null, "nothing chosen again"); await stands();
};
cases["a new run's conductor takes the place of the one before, but not from under a reader"] = async () => {
  await open(); await until(() => entries().length === 150, "the journal"); const { conducts: [now], ...runs } = given.runs, next = "20260202-020202", asked = [];
  const fetched = win.fetch; win.fetch = path => { if (path.startsWith("/api/log")) asked.push(new URLSearchParams(path.split("?")[1]).get("run")); return fetched.call(win, path); };
  await scroll($("#log"), 900); await post("/given", { runs: { ...runs, conducts: [{ ...now, run: next }, { ...now, open: false }] } }); await pause(6 * POLL); same([asked.includes(next), top("#log")], [false, 900], "while it is read");
  await scroll($("#log"), 0); await until(() => asked.includes(next), "the new conductor's");
};
cases["a long title is two lines in the list, and whole in the open task and in its tooltip"] = async () => {
  const { nights: [night, ...rest], ...runs } = given.runs, title = "a long title of many words ".repeat(20).trim();
  await open("/", null, { runs: { ...runs, nights: [{ ...night, groups: [{ ...night.groups[0], title }, ...night.groups.slice(1)] }, ...rest] } });
  const name = () => $(`[data-key$="/A1"] .top b`), line = parseFloat(win.getComputedStyle(name()).lineHeight), tall = () => Math.round(name().offsetHeight / line); same([tall(), name().title], [2, title], "in the list");
  await run("A1"); same([tall() > 2, name().scrollHeight <= name().offsetHeight + 1], [true, true], "in the open task");
};
cases["a task's row is one line, or has its title under the number, and the pointer, the focus and a click bring the whole title out"] = async () => {
  for (const [side, under] of [[620, false], [320, true]]) {
    await open("/", { side }); await ready12(); const row = $("#runs .job"), name = row.querySelector(".name"), whole = given.runs.tasks["shed#1"].title, line = parseFloat(win.getComputedStyle(name).lineHeight);
    const at = e => e.getBoundingClientRect(), tall = () => Math.round(name.offsetHeight / line), told = () => $("#hint").hidden ? null : $("#hint").textContent;
    same([tall(), name.scrollWidth > name.clientWidth || name.scrollHeight > name.clientHeight, told()], [under ? 4 : 1, true, null], `cut at ${side}`); same(at(name).top >= at(row.querySelector("a")).bottom - 1, under, `under the number at ${side}`);
    name.focus(); same(told(), whole, "on focus"); name.blur(); same(told(), null, "left"); name.dispatchEvent(new win.PointerEvent("pointerenter")); same(told(), whole, "on hover");
    name.click(); same([tall() > (under ? 4 : 1), name.scrollWidth <= name.clientWidth + 1, told()], [true, true, null], "opened");
    same([$("#list").scrollWidth <= $("#list").clientWidth, $$("#runs .job > *").every(e => at(e).right <= at($("#runs .tasks")).right + 1)], [true, true], `sideways at ${side}`);
    // The columns of all rows line up.
    if (!under) same([".grade", ".kind", "a:not(.pulls a)", ".name"].map(part => new Set($$(`#runs .job ${part}`).map(e => Math.round(at(e).left))).size), [1, 1, 1, 1], "the columns");
    await pause(3 * POLL); same($("#runs .job .name").getAttribute("aria-expanded"), "true", "after new answers");
  }
};
cases["row: a desktop's is one line with its stage, since when and its pull request at the right of the title"] = async () => {
  try { for (const width of [1100, 1500]) for (const theme of ["light", "dark"]) {
    frame.style.width = `${width}px`; await open("/", { theme }, atWork()); if (theme === "dark") wide(); const rows = await rowsAtWork(), edge = $("#list").getBoundingClientRect().right;
    same(worn(), dressed(theme), "the theme"); same(rows.map(row => row.querySelector(".doing").textContent), ["в ревью, круг 2 · 1 ч 15 мин", "в работе · 5 мин"], "what they are at");
    for (const row of rows) { const [name, doing, pulls] = [".name", ".doing", ".pulls"].map(part => row.querySelector(part)), all = [...row.children].filter(e => e.offsetWidth);
      same([spread(row) <= 1, all.every(e => Math.abs(middle(e) - middle(name)) <= 2), name.offsetWidth >= 80, doing.offsetWidth >= 60, width < 1500 || doing.scrollWidth <= doing.clientWidth], [true, true, true, true, true], `one line at ${width}`);
      const at = [name, doing, pulls].map(e => e.getBoundingClientRect()); same([at[0].right <= at[1].left, at[1].right <= at[2].left, at[2].right <= edge], [true, true, true], `in order at ${width}`); }
    same($("#list").scrollWidth <= $("#list").clientWidth, true, `sideways at ${width}`);
  } } finally { frame.style.width = ""; }
};
// Long names of repositories, and a pull request with all it can say, in the list over all of them and in a card's own.
const LONG = ["imaginary-warehouse-frontend", "imaginary-warehouse-backend"];
const longNames = () => { const { runs, ...rest } = atWork(), own = [`${LONG[0]}#1234`, `${LONG[1]}#1235`], task = runs.tasks["shop#7"], links = runs.links["shop#7"], [night] = runs.nights;
  const keyed = value => Object.fromEntries(own.map(id => [id, value])), counts = { ready: 0, running: 2, standing: 2, done: 0, done_today: 0, others: 0, filed: [], able: [], past: [], parts: {}, agents: 2, busy: own };
  const groups = night.groups.slice(0, 2).map((g, n) => ({ ...g, issues: [1234 + n], alive: true, stage: "review", rounds: 2, stage_since: ago(75) }));
  return { ...rest, runs: { ...runs, tasks: { ...runs.tasks, ...keyed(task) }, links: { ...runs.links, ...keyed({ ...links, pulls: links.pulls.map(p => ({ ...p, number: p.number + 1600 })) }) },
    nights: LONG.map((repo, n) => ({ ...night, repo, started: new Date().toISOString(), groups: [groups[n]], counts: { ...counts, running: 1, busy: [own[n]] } })), conducts: runs.conducts.map(c => ({ ...c, counts })) } }; };
cases["row: a desktop's stays one line under long names of repositories, and in a repository's card"] = async () => {
  try { for (const width of [1100, 1280, 1500]) for (const [place, many] of [["#runs .total", 2], ["#runs .repo", 1]]) for (const face of ["own", "wide"]) {
    frame.style.width = `${width}px`; await open("/", null, longNames()); if (face === "wide") wide(); button(place, "в работе").click(); const rows = await until(() => $$(`${place} .job`).length === many && $$(`${place} .job`), "the rows");
    for (const row of rows) { const name = row.querySelector(".name"), all = [...row.children].filter(e => e.offsetWidth), at = all.map(e => e.getBoundingClientRect()), list = row.closest(".tasks").getBoundingClientRect();
      const what = `${place} at ${width} in the ${face} typeface, a list of ${Math.round(list.width)}: ${at.map(r => Math.round(r.width))}`; same(all.every(e => Math.abs(middle(e) - middle(name)) <= 2), true, `one line in ${what}`);
      same([at.every((r, n) => !n || at[n - 1].right <= r.left), at.at(-1).right <= list.right + 1, name.offsetWidth >= 70], [true, true, true], `in its place in ${what}`);
      same(many === 2 || row.querySelector(".doing").offsetWidth >= 60, true, `its stage in ${what}`); }
    same($("#list").scrollWidth <= $("#list").clientWidth, true, `sideways at ${width}`);
  } } finally { frame.style.width = ""; }
};
cases["row: a click anywhere on it but on a link opens it"] = async () => {
  await open("/", null, atWork()); const [row] = await rowsAtWork(), name = row.querySelector(".name"), is = () => name.getAttribute("aria-expanded");
  row.querySelector(".doing").click(); same(is(), "true", "opened"); row.querySelector(".more").click(); same(is(), "true", "what it opened is not a button");
  row.querySelector(".grade").click(); same(is(), "false", "folded"); name.click(); same(is(), "true", "by its title once");
};
cases["following wins over the scroll"] = async () => {
  await open("/", { run: `shop/${RUN}/A1`, session: "s1", follow: true, read: { at: "20.0", by: 5 } }); same([top("#log"), $("#follow").checked], [0, true], "the log");
};
cases["a log begun anew is read from its newest entry"] = async () => {
  await open("/", { run: `shop/${RUN}/A1`, session: "s0", follow: false, read: { at: "20.0", by: 5 } }); same([top("#log"), $("#follow").checked], [0, true], "the log");
};
cases["back returns to the task, the run and the page"] = async () => {
  await open(); const start = history.length; await run("A1"); await run("A2"); await toGraph(); pick("shop#1"); await pause(60); pick("shed#1"); await pause(60);
  same(history.length - start, 5, "the steps"); const step = async n => { const gone = new Promise(done => win.addEventListener("popstate", done, { once: true })); win.history.go(n); await gone; await pause(60); };
  await step(-1); same([part("task"), showing()], ["shop#1", true], "one back"); if (!$("#card").textContent.includes("shop#1")) throw new Error("the card is another's");
  await step(-1); same([part("task"), showing()], ["", true], "two back"); await step(-1); same([chosen(), showing()], [`shop/${RUN}/A2`, false], "three back");
  await step(-1); same(chosen(), `shop/${RUN}/A1`, "four back"); await step(4); same([part("task"), chosen(), showing()], ["shed#1", `shop/${RUN}/A2`, true], "forward");
};
cases["one click that turns the page and opens a log is one step"] = async () => {
  await open("/#graph&task=shop%231"); const start = history.length; button("#card", "Журнал").click(); await pause(60);
  same([history.length - start, showing(), part("run")], [1, false, `shop/${RUN}/A2`], "the step");
};
cases["the link with the key leads to the page, and the key is not left in the address"] = async () => {
  await open(`/?key=${KEY}`); await until(() => win.location.search === "", "the page's own address");
  same([win.location.pathname, doc.cookie, $$("#runs h2").length > 0], ["/", "", true], "the page");
};
cases["a link wins over the record, and what it leaves out is as it was"] = async () => {
  const record = { page: "log", off: ["tracking", "waits"], task: "shed#1", search: "line", run: `shop/${RUN}/A1` };
  await open("/#graph&task=shop%232", record); same([showing(), part("task"), part("run")], [true, "shop#2", `shop/${RUN}/A1`], "the link");
  await open("/#graph&task=", record); same([showing(), part("task")], [true, ""], "an empty name");
  await open("/#graph", record); same([showing(), part("task")], [true, "shed#1"], "the page alone");
  // A task the filters hide is let through, and they alone that hide it.
  await open("/#graph&task=shop%234", { off: ["tracking", "paused"] }); same([part("task"), JSON.parse((win.write(), localStorage.viewer)).off], ["shop#4", ["paused"]], "a hidden task");
};
cases["a kept task its filters have come to hide is let go of, and they stay"] = async () => {
  await open("/", { page: "graph", task: "shop#3", off: ["tracking", "paused"] });
  same([part("task"), boxes()[11], $("#lost").textContent.includes("shop#3")], ["", false, true], "the task");
};
cases["a link to a run brings its line out"] = async () => {
  await open(`/#log&run=shed/${ARCHIVED}/B1`); same([chosen(), $("#archive").open, $("#all").checked], [`shed/${ARCHIVED}/B1`, true, false], "an archived run");
  await open(`/#log&run=shop/${RUN}/D1`); same([chosen(), $("#runs .task[aria-current=true]").closest("details").open], [`shop/${RUN}/D1`, true], "a finished one");
  await open(`/#log&run=yard/${OLD}/C1`); await until(chosen, "the old run"); await pause(3 * POLL); same([chosen(), $("#all").checked], [`yard/${OLD}/C1`, true], "an old one");
};
cases["what is gone is let go of alone, and said"] = async () => {
  await open("/", { page: "graph", task: "shop#77", off: ["tracking", "waits"], run: `shop/${RUN}/Z9` });
  await until(() => part("run") === "" && ["shop#77", "Z9"].every(name => $("#lost").textContent.includes(name)), "the word");
  same([part("task"), $("#all").checked, boxes().slice(5, 11), showing()], ["", false, Array(6).fill(false), true], "the rest");
  pick("shop#1"); if ($("#lost").textContent.includes("shop#77")) throw new Error("it is said still");
  await open("/", { run: `shop/${RUN}/A1`, agent: "agent-two", session: "s1" }); await until(() => $("#lost").textContent.includes("агента"), "the agent's word");
  same([$("#agent").value, chosen(), entries().length], ["", `shop/${RUN}/A1`, 150], "the task's own log");
  // Gone while the page is open, with the filters and the camera left as they are.
  await open("/"); await moved(); pick("shop#1"); const view = () => [boxes(), win.snap().yaw, win.snap().pitch], was = view();
  await post("/given", { graph: { ...given.graph, nodes: given.graph.nodes.filter(t => t.id !== "shop#1").map(t => ({ ...t, waits: [], ahead: {}, behind: {} })) } });
  await until(() => $("#lost").textContent.includes("shop#1") && part("task") === "", "the word while open"); await pause(60); same(view(), was, "the filters and the turn");
};
// Two repositories whose names and numbers are of unlike widths, the second with a list that cannot be read.
const headed = () => { const ids = (n, repo) => Array.from({ length: n }, (_, i) => `${repo}#${i + 1}`), [night] = given.runs.nights;
  const counts = { ready: 10, running: 4, standing: 202, done: 503, done_today: 24, others: 128, agents: 3, untold: ["shed"], able: ids(10, "shop"), parts: { tasks: ids(200, "shop"), date: ids(1, "shop"), owner: ids(1, "shop") }, tracking: 35 };
  return { runs: { ...given.runs, nights: [{ ...night, groups: night.groups.slice(0, 1), counts }, { ...night, repo: "a-much-longer-warehouse-backend", groups: [], counts: { ready: null, running: 0, standing: null, done: 7, able: [], parts: {} } }] } }; };
const box = e => e.getBoundingClientRect();
cases["the numbers stand under one another whatever the names and what cannot be read, beside the name where there is room"] = async () => {
  const sides = () => $$("#runs .repo").map(repo => $$(".num", repo).map(n => [Math.round(box(n).left), Math.round(box(n).right)]));
  for (const [width, row] of [[1920, true], [1500, false], [761, false], [700, false]]) {
    frame.style.width = `${width}px`; await open("/", null, headed()); const [one, two] = sides(); same(one, two, `the columns at ${width}`); same(one.length, 4, "the numbers");
    const [name, number] = [$(".repo h2"), $(".repo .num")].map(box); same(number.top < name.bottom, row, `a row at ${width}`);
    const fits = what => same($("#list").scrollWidth <= $("#list").clientWidth, true, `the list's width at ${width}${what}`); fits("");
    // Another system's letters are wider than these.
    if (width > 1000) { doc.body.style.letterSpacing = "1.5px"; fits(" in wide letters");
      const long = $$(".repo h2")[1]; if (row) same([long.scrollWidth > long.clientWidth, win.getComputedStyle(long).overflowX], [true, "hidden"], "a name too long for its place, cut before the numbers"); } }
  frame.style.width = "";
};
cases["a chip says its state, opens its list under them all, and is found again after a refresh"] = async () => {
  frame.style.height = "300px"; await open("/", null, headed()); const repo = () => $("#runs .repo"), chips = () => $$(".chip", repo()), lists = () => $$(".parts:not([hidden])", repo());
  const numbers = () => $$(".num", repo()); same([chips().length, numbers().map(n => n.textContent)], [0, ["10 ▸ готовы", "4 ● в работе 3 агента", "202 ⊘ стоят", "503 ☑ выполнено сегодня 24 (+128 сторонних)"]], "the numbers");
  const heavy = numbers().map(n => Number(win.getComputedStyle(n.querySelector("b")).fontWeight)); same(heavy.slice(1).every(each => each < heavy[0]), true, "the first is the heaviest"); same(heavy.slice(0, 3).every(each => each > heavy[3]), true, "what is done is the lightest");
  numbers()[2].click(); same(chips().map(b => b.textContent), ["⛓ Ждут задач 200", "◷ Ждут даты 1", "? Ждут вас 1"], "the chips");
  same([chips().every(b => b.tagName === "BUTTON" && b.tabIndex === 0), $(".shares").ariaHidden], [true, "true"], "what the keyboard and a reader reach");
  if (!$$(".shares span", repo()).every(e => box(e).width >= 3)) throw new Error("a piece is narrower than 3 px");
  chips()[0].focus(); chips()[0].click(); const old = repo(); await scroll($("#list"), 40);
  const { nights: [night, ...rest], ...runs } = headed().runs; await post("/given", { runs: { ...runs, nights: [{ ...night, counts: { ...night.counts, done: 504 } }, ...rest] } });
  await until(() => repo() !== old && numbers()[3].textContent.startsWith("504"), "the refresh");
  same([chips().map(b => b.getAttribute("aria-expanded")), lists().length, doc.activeElement.textContent, top("#list")], [["true", "false", "false"], 1, "⛓ Ждут задач 200", 40], "the chip");
  if (box(lists()[0]).top < Math.max(...chips().map(b => box(b).bottom))) throw new Error("the list is among the chips");
  const looks = e => { const { backgroundColor, color } = win.getComputedStyle(e); return [backgroundColor, color]; };
  const [pressed, other] = chips().map(looks); if (pressed[0] === other[0] || pressed[0] === pressed[1]) throw new Error("a pressed chip is not filled");
  frame.style.height = "";
};
const unread = () => { const [shop, ...rest] = given.graph.repos;
  return { repos: [{ ...shop, error: "не читается", counts: {} }, ...rest], nodes: given.graph.nodes.filter(t => t.repo !== "shop") }; };
cases["a list the server cannot read loses no choice"] = async () => {
  await open("/", { page: "graph", task: "shop#2" }, { graph: unread() }); same([part("task"), $("#lost").textContent], ["shop#2", ""], "unread");
  await post("/given", {}); await until(() => $("#card").textContent.includes("shop#2"), "the card");
};
cases["back to a task of a list that cannot be read keeps it, and to one that is gone says so"] = async () => {
  await open(); await toGraph(); pick("shop#2"); await pause(60); pick("shed#1"); await pause(60); await post("/given", { graph: unread() });
  await until(() => $("#hid").textContent === "", "the graph without shop"); win.history.back(); await pause(3 * POLL);
  same([part("task"), $("#lost").textContent], ["shop#2", ""], "unread"); await post("/given", {}); await until(() => $("#card").textContent.includes("shop#2"), "the card");
  win.location.hash = "#graph&task=shop%2377"; await until(() => $("#lost").textContent.includes("shop#77") && part("task") === "", "the word");
};
cases["a camera that shows no island falls to the whole"] = async () => {
  await open(); await moved(); const view = win.snap(); view.by = view.by.map(n => n + 1e5); await open("/", { page: "graph", cam: view }); await pause(60);
  const now = win.snap(); same([now.yaw, now.put, now.held, Math.abs(now.dist / now.whole - 1) < 0.01], [view.yaw, false, "", true], "the view");
};
cases["a moved view is as it was however late the panel over it is filled"] = async () => {
  await open(); await moved(); const was = camera(); win.write(); const kept = localStorage.viewer;
  await away(); frame.src = "/?late"; await until(() => frame.contentDocument.querySelector("#rows .res"), "the panel"); win = frame.contentWindow; doc = frame.contentDocument;
  localStorage.setItem("viewer", kept); await ready(); await pause(3 * POLL); same(camera(), was, "the view");
};
cases["a filter value of another day starts on, and what is hidden is counted"] = async () => {
  await open("/", { page: "graph", off: ["tracking", "a state of old"], gone: ["a repository of old"], kind: "a kind of old" });
  same([boxes().slice(0, 13), $("#reset").hidden, $("#hid").textContent, $("#kind").value], [[...Array(12).fill(true), false], true, "скрыто 1 из 6", ""], "the filters");
  same(JSON.parse((win.write(), localStorage.viewer)).off, ["tracking"], "the record"); $("#islands button").click();
  same([$("#hid").textContent, $("#reset").hidden], ["скрыто 4 из 6", false], "a repository hidden"); $("#islands button").click(); $$("#states button")[12].click();
  same([$("#hid").textContent, $("#reset").hidden], ["", false], "nothing hidden, and not as it opens");
};
cases["the filters kept by the boxes of before are read into the chips"] = async () => {
  await open("/", { page: "graph", legend: false, off: ["tracking", "waits", "paused"], gone: ["shed"], only: true, synced: false });
  same($$(FILTERS).filter((chip, n) => !boxes()[n]).map(chip => chip.textContent),
    ["◆ Ответ нужен оркестратору 0", "✓ Ответ получен 0", "⛓ Ждут задач 0", "◷ Ждут даты 0", "▤ Ждут файлов 0", "⚑ Ждут зелёного main 0", "◌ Не размещены 0", "‖ На паузе 1", "◎ Отслеживаются 1", "■ Синхронизации 1", "shed 1"], "what is let go");
  same([$$("#states button")[14].ariaPressed, $("#hid").textContent], ["true", "скрыто 6 из 6"], "the new alone");
};
cases["the camera's buttons are all in the scene, however low it is"] = async () => {
  for (const [width, height] of [[1500, 850], [1500, 450], [700, 700]]) {
    frame.style.width = `${width}px`; frame.style.height = `${height}px`; await open("/#graph", null); const scene = box($("#scene")), all = $$("#views button").map(box);
    same([all.length, all.every(b => b.width === 32 && b.top >= scene.top && b.bottom <= scene.bottom && b.left >= scene.left && b.right <= scene.right)], [6, true], `at ${width} by ${height}, ${Math.round(scene.height)} high`);
    same(new Set(all.map(b => `${b.left} ${b.top}`)).size, 6, "places of their own");
    $("#help").click(); const how = box($("#how")); same([how.width > 0, all.every(b => b.left >= how.right)], [true, true], `the help beside them at ${height}`); }
  frame.style.width = frame.style.height = "";
};
cases["what a chip and a camera's button mean is brought out by the keyboard and put away by Escape"] = async () => {
  frame.style.height = "400px"; await open("/", null, headed()); $$("#runs .repo .num")[2].click(); const hint = () => $("#hint").hidden ? null : $("#hint").textContent;
  $("#runs .repo .chip").focus(); same(hint().startsWith("Её держит другая задача"), true, "the journal's chip"); same($("#runs .repo .chip").getAttribute("aria-description"), hint(), "what a reader says");
  // The list drawn again gives the chip its focus back, and the tooltip only where it stood.
  const again = async done => { const old = $("#runs .repo"), { nights: [night, ...rest], ...runs } = headed().runs;
    await post("/given", { runs: { ...runs, nights: [{ ...night, counts: { ...night.counts, done } }, ...rest] } }); await until(() => $("#runs .repo") !== old, "the refresh"); };
  // Under its chip, or over it where there is no room under.
  const gap = () => { const [tip, own] = ["#hint", "#runs .repo .chip"].map(each => box($(each))); return Math.round(Math.max(tip.top - own.bottom, own.top - tip.bottom)); };
  const at0 = top("#list"); await scroll($("#list"), at0 ? at0 - 20 : 20); same([top("#list") !== at0, gap()], [true, 4], "it goes with its chip");
  await again(504); same([hint()?.startsWith("Её держит другая задача"), doc.activeElement.className], [true, "chip"], "after a refresh");
  key(doc.activeElement, "Escape"); await again(505); same([hint(), doc.activeElement.className], [null, "chip"], "put away, and after a refresh"); frame.style.height = "";
  await toGraph(); pick("shop#1"); await pause(60); $("#states button").focus(); same(hint().startsWith("Её ведёт ночь"), true, "the graph's chip");
  const at = box($("#hint")); same([at.left >= 0, at.right <= win.innerWidth, at.bottom <= win.innerHeight], [true, true, true], "in the window");
  key(doc.activeElement, "Escape"); same([hint(), part("task")], [null, "shop#1"], "Escape puts it away alone"); key(doc.activeElement, "Escape"); await pause(60); same(part("task"), "", "and then the task");
  for (const [id, name] of [["centre", "Весь граф, без смены поворота"], ["home", "Исходный вид"], ["flat", "Плоский вид"], ["near", "Ближе"], ["far", "Дальше"], ["help", "Как двигать граф и что значат линии"]]) {
    $(`#${id}`).focus(); same([hint(), $(`#${id}`).ariaLabel], [name, name], id); const at = box($("#hint")); same([at.right <= win.innerWidth, at.bottom <= win.innerHeight], [true, true], `${id} in the window`); }
  $("#help").blur(); same(hint(), null, "left");
};
cases["the filters' reset leaves the camera, and the camera's the filters"] = async () => {
  await open(); await moved(); const { yaw, pitch } = win.snap(); $$(FILTERS)[13].click(); $("#reset").click(); await pause(60); same([win.snap().yaw, win.snap().pitch], [yaw, pitch], "the turn");
  $$(FILTERS)[4].click(); const was = boxes(); $("#home").click(); await pause(60); same([boxes(), win.snap()], [was, null], "the filters");
};
cases["the header's count of the agents opens the panel at their card"] = async () => {
  await open(); await toGraph(); $("#resources > summary").click(); same([$("#pool").textContent, $("#resources").open], ["1 из 2 агентов", false], "folded");
  $("#pool").click(); same([$("#resources").open, doc.activeElement.dataset.key, showing()], [true, "card/agents", true], "opened");
};
cases["the search opens from any page by its key and by the words typed, and a field keeps the sign"] = async () => {
  await open(); same([place(), pressed()], ["log", ["true", "false"]], "the journal"); slash($("#search")); await pause(60); same(place(), "log", "in a field");
  await toGraph(); same(pressed(), ["false", "true"], "the graph"); doc.body.dispatchEvent(new win.KeyboardEvent("keydown", { key: ".", code: "Slash", bubbles: true, cancelable: true })); await pause(60);
  same([place(), doc.activeElement.id, pressed()], ["search", "look", ["false", "false"]], "in the other layout");
  await toLog(); type($("#look"), "  "); same(place(), "log", "no words"); type($("#look"), "line"); same(place(), "search", "words"); await until(() => $$("#hits .hit").length, "the hits");
  await toLog(); key($("#look"), "Enter"); same(place(), "search", "Enter");
};
cases["the cards hold all their parts, of one height and with their figures in line, at any width"] = async () => {
  const { conducts: [run], ...runs } = given.runs, at = "2026-01-01T12:00:00+00:00", long = "a-repository-of-a-very-long-name-that-goes-on-and-on-and-on", now = new Date().toISOString();
  const pool = { ...run.pool, idled: { minutes: 190, why: "overload" }, machine: { at, again: true, use: 99, queue: 120, start: 0.31, marks: { use: "wait", queue: "bad", start: "bad" },
    room: { use: 60, queue: 20, start: 0.15 }, limits: { use: null, queue: 100, start: 0.3 } } };
  const minutes = { at, left: 0, included: 3000, reserve: 200, bound: 10, ends: null, advice: "stop", runners: [{ name: long, running: 1, queued: 4, wait: 14, busy: 60 }, { name: "shed", why: `HTTP 403 ${"x".repeat(90)}` }] };
  const limits = [{ level: "ok", left: 29.5, text: "", name: "неделя", detail: "хватит до 26.12 15:42 (по среднему за неделю), сброс 28.12 02:00", at: now }];
  const cards = () => $$(".res"), each = part => cards().map(card => Math.round(box(card)[part]));
  const outside = () => cards().flatMap(card => { const a = box(card); return [...card.querySelectorAll("*")].filter(e => { const b = box(e);
    return b.width && (b.left < a.left - 1 || b.right > a.right + 1 || b.top < a.top - 1 || b.bottom > a.bottom + 1); }).map(e => e.outerHTML); });
  for (const [width, across] of [[2570, 4], [1280, 4], [700, 2], [400, 1]]) {
    frame.style.width = `${width}px`; await open("/", null, { runs: { ...runs, limits, conducts: [{ ...run, pool, minutes }] } });
    same([cards().length, outside(), new Set(each("height")).size, new Set(each("top")).size], [4, [], 1, 4 / across], `closed at ${width}`);
    same([new Set($$(".fig").map(e => Math.round(box(e).top))).size, $$(".fill").every(e => e.offsetHeight >= 6)], [4 / across, true], `the figures and the bars at ${width}`);
    same([Math.max(...each("right")) <= Math.min(width, 1416), doc.documentElement.scrollWidth <= width], [true, true], `the page at ${width}`);
    $$(".cap button").forEach(b => b.click()); same([outside(), $$(".rest-of li").length > 8], [[], true], `opened at ${width}`);
    // The frame the focus draws is of the panel's name, and not of the page.
    const summary = $("#resources > summary"); same(summary.offsetWidth < 200, true, "the panel's name"); summary.click(); same($("#strip").textContent.split(" · ").length, 4, "the four, folded");
  }
  frame.style.width = "";
};
cases["a record of another version, or none that reads, opens the page as new"] = async () => {
  await open(); await toGraph(); const fresh = [boxes(), $("#how").hidden, $("#flat").ariaLabel];
  for (const text of ["{", "null", "7", JSON.stringify({ v: 2, page: "graph", off: [], help: true, flat: true })]) {
    await open("/", text); same(showing(), false, text); await toGraph(); same([boxes(), $("#how").hidden, $("#flat").ariaLabel], fresh, text); }
  await open("/", { page: "graph", off: "all", unfolded: 7, find: null }); same([showing(), boxes()], [true, fresh[0]], "fields of another kind");
};
cases["a task's links are worked by the keyboard at any width, and a click on one neither opens nor folds its row"] = async () => {
  try { for (const width of [1400, 380]) {
    frame.style.width = `${width}px`; await open(); await run("A2"); await ready12(); $("#yours h2 button").click(); $("#yours .job .name").click();
    const rows = () => [chosen(), win.location.hash, ...$$("[aria-expanded]").map(b => b.getAttribute("aria-expanded"))], held = chosen();
    // A phone shows the list or the journal, so each is brought before its links are worked.
    for (const place of ["#runs .led-by", "#runs .job", "#yours .job", "#ways"]) {
      if (!$(place).checkVisibility()) { if (place === "#ways") await run("A2"); else $("#back").click(); await until(() => $(place).checkVisibility(), `the screen of ${place}`); await pause(60); }
      const was = rows();
      const all = $$(`${place} .pulls a`).filter(a => a.checkVisibility()), here = `${place} at ${width}`; same(all.length > 0, true, `links in ${here}`);
      for (const a of all) { a.focus(); same([doc.activeElement === a, a.target, a.rel.includes("noreferrer"), a.closest("button")], [true, "_blank", true, null], here);
        same(box(a).right <= doc.documentElement.clientWidth, true, `${here} is in sight`); a.addEventListener("click", event => event.preventDefault()); a.click(); }
      same(rows(), was, `a click in ${here}`); }
    const own = $("#ways .pulls button"), link = () => $("#ways .pulls a"); same(own.textContent, "ещё 2", "the older ones"); own.focus(); own.click();
    same([$$("#ways .pulls a").filter(a => a.offsetWidth).map(a => a.textContent), chosen()], [["PR #4", "PR #6", "PR #9"], held], "opened in order");
    // The journal's links are drawn again only when they say something new, and the focus stays on one either way.
    link().focus(); const { links, ...runs } = given.runs, more = { ...links, "shop#7": { ...links["shop#7"], pulls: links["shop#7"].pulls.map(p => ({ ...p, state: "merged" })) } };
    await post("/given", { runs: { ...runs, links: more } }); await until(() => !$("#ways").textContent.includes("не прошли"), "the refresh"); same($$("#ways .pulls a").length, 3, "still open");
    same(doc.activeElement.dataset.key, link().dataset.key, "the focus");
    await toGraph(); type($("#find"), "PR 4"); await until(() => $$("#finds li").length === 1, "the task"); key($("#find"), "Enter"); await until(() => part("task") === "shop#3", "found by its pull request");
    const card = $("#card .pulls a"); card.focus(); await post("/given", { graph: { ...given.graph, nodes: given.graph.nodes.map(t => ({ ...t, title: `${t.title} again` })) } });
    await until(() => $("#card").textContent.includes("again"), "the card anew"); same(doc.activeElement === $("#card .pulls a") && doc.activeElement !== card, true, "the card's focus"); } }
  finally { frame.style.width = ""; }
};
cases["the four keys of before go into the record"] = async () => {
  await away(); localStorage.clear(); for (const [name, value] of [["side", "444"], ["flat", "1"], ["legend", "closed"]]) localStorage.setItem(name, value);
  await enter("/#graph"); same([showing(), $("#flat").ariaLabel], [true, "Объёмный вид"], "the page"); win.write();
  same(Object.keys(localStorage), ["viewer"], "the keys"); same(JSON.parse(localStorage.viewer).side, 444, "the width");
};
cases["it is written once a change has settled"] = async () => {
  await open(); await toGraph(); await pause(400); let times = 0; const put = win.Storage.prototype.setItem; win.Storage.prototype.setItem = function (...all) { times++; put.apply(this, all); };
  for (let n = 0; n < 20; n++) { wheel($("#space"), 20); await pause(10); } same(times, 0, "while it moves"); await pause(450); same(times, 1, "after");
  await pause(3 * POLL + 300); same(times, 1, "while nothing is done");
};
cases["another tab moves nothing here"] = async () => {
  await open(); await moved(); const was = win.snap(), first = [win, doc], other = document.createElement("iframe"); document.body.append(other); other.src = "/#graph";
  await until(() => other.contentDocument.querySelector("#islands .chip"), "the other"); [win, doc] = [other.contentWindow, other.contentDocument]; await ready();
  key($("#space"), "ArrowUp"); $("#states button").click(); win.write(); [win, doc] = first; await pause(3 * POLL); same([win.snap(), boxes()[0]], [was, true], "this one"); other.remove();
};
cases["theme: each of the three is put on at once, and the system's is the system's"] = async () => {
  await open(); const own = GROUND[win.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"]; same(worn(), ["system", null, own], "at first");
  for (const name of ["light", "dark"]) { wears(name); same([worn(), JSON.parse(localStorage.viewer).theme], [dressed(name), name], name); }
  wears("system"); same([worn(), JSON.parse(localStorage.viewer).theme], [["system", null, own], "system"], "the system's again");
};
cases["theme: it is put on by the head, before there is anything to paint"] = async () => {
  await open("/", { theme: "dark" }); same(worn(), dressed("dark"), "kept");
  const page = new DOMParser().parseFromString(await (await fetch("/")).text(), "text/html"), script = page.head.querySelector("script");
  same([/^wear\(/m.test(script.textContent), script.async || script.defer || script.type], [true, ""], "a script of the head that the page waits for");
};
cases["theme: a record that has none, or another's, is the system's"] = async () => {
  for (const record of [{ theme: "sepia" }, { theme: 5 }, {}, { v: 9, theme: "dark" }, "no JSON"]) { await open("/", record); same(worn().slice(0, 2), ["system", null], JSON.stringify(record)); }
};
cases["theme: every open tab takes it, both ways, and a tab that has not yet heard of it does not put its own back"] = async () => {
  await open("/", { theme: "light" }); await toGraph(); const first = [win, doc], other = document.createElement("iframe"); document.body.append(other); other.src = "/#log";
  try {
    await until(() => other.contentDocument.querySelector("#theme :checked"), "the other"); const second = [other.contentWindow, other.contentDocument], as = tab => { [win, doc] = tab; };
    const drawn = []; const { fillText } = first[0].CanvasRenderingContext2D.prototype; first[0].CanvasRenderingContext2D.prototype.fillText = function (...all) { drawn.push(this.fillStyle); return fillText.apply(this, all); };
    as(second); same(worn(), dressed("light"), "the other at first"); wears("dark"); as(first); await until(() => worn()[1] === "dark", "the theme here"); same([worn(), place()], [dressed("dark"), "graph"], "all of it here");
    await until(() => drawn.includes("#e4e6ea"), "the graph in the dark"); same(drawn.includes("#1c1f24"), false, "the graph in the light");
    wears("light"); as(second); await until(() => worn()[1] === "light", "the theme there"); same(worn(), dressed("light"), "all of it there");
    // The record says another before the event of it has come.
    localStorage.setItem("viewer", JSON.stringify({ ...JSON.parse(localStorage.viewer), theme: "dark" })); win.write(); same([worn(), JSON.parse(localStorage.viewer).theme], [dressed("dark"), "dark"], "a write that comes first");
    as(first); await until(() => worn()[1] === "dark", "the theme here again"); localStorage.setItem("viewer", "another's"); await pause(100); same(worn(), dressed("dark"), "a record that does not read");
  } finally { [win, doc] = first; other.remove(); }
};
cases["theme: with storage off or full it is this tab's until it closes"] = async () => {
  for (const how of ["off", "full"]) { await open(`/?${how}`); wears("dark"); same(worn(), dressed("dark"), how); await pause(400); same(worn(), dressed("dark"), `${how}, after the page has written`); }
  // A record that reads and takes no write does not bring the old theme back; another tab's choice still comes.
  await open("/?full", { theme: "light" }); same(worn(), dressed("light"), "kept"); wears("dark"); await pause(400); win.write(); same(worn(), dressed("dark"), "over the record");
  localStorage.setItem("viewer", JSON.stringify({ ...JSON.parse(localStorage.viewer), theme: "light", page: "graph" })); await until(() => worn()[1] === "light", "another tab's"); same(worn(), dressed("light"), "another tab's");
};
cases["theme: the menu opens under its button, in the window at any width, and its Escape lets go of no task"] = async () => {
  try { for (const width of [1500, 700, 360]) {
    frame.style.width = `${width}px`; await open("/#graph"); pick("shop#1"); await pause(60); $("#themes").focus(); same([$("#hint").textContent, $("#themes").ariaLabel], ["Оформление", "Оформление"], "its name");
    $("#themes").click(); const [box, own] = ["#theme", "#themes"].map(each => $(each).getBoundingClientRect()); same([menu(), $("#hint").hidden], [true, true], "open");
    same([box.left >= 0, box.right <= win.innerWidth, Math.round(box.top - own.bottom), box.left < own.right && box.right > own.left], [true, true, 4, true], `at ${width}`);
    key(doc.activeElement, "Escape"); await pause(60); same([menu(), part("task")], [false, "shop#1"], "Escape closes it alone"); key(doc.body, "Escape"); await pause(60); same(part("task"), "", "and then the task");
  } } finally { frame.style.width = ""; }
};
// The skin and the density by the menu, the page's own mark of each, and what of them is seen: the ground and a space.
const attire = () => { const { skin = null, density = null } = doc.documentElement.dataset; return [...["skin", "density"].map(name => $(`#theme [name=${name}]:checked`).value), skin, density]; };
const ground = () => win.getComputedStyle(doc.body).backgroundColor, gap = () => win.getComputedStyle($("header")).paddingLeft;
cases["theme: a skin is put on at once in both themes, and the density changes the spaces alone"] = async () => {
  await open(); const seen = new Set(), wide = gap();
  for (const theme of ["light", "dark"]) { wears(theme); for (const skin of ["graphite", "midnight", "paper", "contrast"]) { wears(skin); seen.add(ground() + win.getComputedStyle(doc.body).color);
    same([attire(), JSON.parse(localStorage.viewer).skin, gap()], [[skin, "roomy", skin === "graphite" ? null : skin, null], skin, wide], skin); } }
  same(seen.size, 8, "a ground and a text of its own each"); const was = ground(); wears("tight");
  same([attire(), JSON.parse(localStorage.viewer).density, ground()], [["contrast", "tight", "contrast", "tight"], "tight", was], "tight"); same(parseFloat(gap()) < parseFloat(wide), true, "less space");
};
cases["theme: a skin and a density are kept over a reload, and one that is not known is the first"] = async () => {
  await open("/", { skin: "paper", density: "tight" }); same(attire(), ["paper", "tight", "paper", "tight"], "kept");
  await open("/", { skin: "sepia", density: "tight" }); same(attire(), ["graphite", "tight", null, "tight"], "the density alone");
};
cases["theme: a skin and a density chosen in one tab are on in the other, and its graph is drawn anew"] = async () => {
  await open("/", { theme: "light" }); await toGraph(); await until(() => $("#blank").hidden, "the islands"); const first = [win, doc], other = document.createElement("iframe"); document.body.append(other); other.src = "/#log";
  try {
    await until(() => other.contentDocument.querySelector("#theme :checked"), "the other"); const drawn = new Set(), { prototype } = first[0].CanvasRenderingContext2D, { fill } = prototype;
    prototype.fill = function (...all) { drawn.add(this.fillStyle); return fill.apply(this, all); };
    [win, doc] = [other.contentWindow, other.contentDocument]; wears("midnight"); wears("tight"); const there = ground(); [win, doc] = first;
    await until(() => attire()[2] === "midnight" && attire()[3] === "tight", "both here"); same(ground(), there, "one ground");
    const hex = `#${there.match(/\d+/g).map(part => (+part).toString(16).padStart(2, "0")).join("")}`; await until(() => drawn.has(hex), "the graph on the new ground");
  } finally { [win, doc] = first; other.remove(); }
};
cases["bones stand where the runs and the graph will be, and go as those come"] = async () => {
  const page = new DOMParser().parseFromString(await (await fetch("/")).text(), "text/html"); same(["#runs .bones", "#log .bones", "#rows .bones", "#blank.bones"].map(each => page.querySelectorAll(each).length), [1, 1, 1, 1], "before the first answer");
  await open(); await until(() => $$("#runs .task").length, "the runs"); same($$("#runs .bones, #rows .bones").length, 0, "the runs' are gone");
  await toGraph(); await until(() => $("#blank").hidden, "the islands"); same($("#blank").checkVisibility(), false, "the graph's are gone"); $("#tolog").click(); await run(); same($$("#log .bones").length, 0, "the journal's are gone");
};
cases["a tab nobody is in leaves the record to the one in use"] = async () => {
  await open(); await toGraph(); pick("shop#1"); await pause(400); doc.hasFocus = () => false; localStorage.setItem("viewer", "another's");
  await post("/given", { graph: { ...given.graph, nodes: [] } }); await until(() => part("task") === "", "the task gone");
  await pause(400); same(localStorage.viewer, "another's", "the record");
};
// A journal of 5000 entries, each of its own words out of 20000, and the milliseconds from a key's rest to its answer.
const LETTERS = "abcdefghijklmnopqrstuvwxyz", made = n => Array.from({ length: 7 }, (_, i) => LETTERS[Math.floor(n * 7919 % 456976 / 26 ** (i % 4) + i * n) % 26]).join("");
const journal = () => Array.from({ length: 5000 }, (_, n) => ({ kind: "say", title: "", text: `entry${n % 2 ? "" : " needles"} ${Array.from({ length: 60 }, (_, k) => made((n * 61 + k * 37) % 20000)).join(" ")}` }));
const answered = text => new Promise((done, fail) => {
  const box = $("#count"), was = box.textContent, from = performance.now();
  const seen = new win.MutationObserver(() => { seen.disconnect(); done(performance.now() - from - 150); }); seen.observe(box, { childList: true });
  setTimeout(() => fail(new Error(`no answer to ${text}, ${was}`)), 5000); type($("#search"), text); });
cases["search: a key is answered within 100 ms over 5000 entries, an exact word and a similar one"] = async () => {
  await open("/", { run: `shop/${RUN}/A1` }, { log: journal() }); await until(() => entries().length === 5000, "the log", 60000);
  await pause(300);
  // The least of a few, since what else the machine does only adds to one.
  for (const [text, shown] of [["needles", 2500], ["needlse", 2500], ["needlse entyr", 2500], ["совсем другое", 0]]) { const times = [];
    for (let n = 0; n < 4; n++) { times.push(await answered(text)); same($("#count").textContent, `${shown} из 5000`, text); await answered(""); await pause(30); }
    if (!(Math.min(...times) < 100)) throw new Error(`${text}: ${times.map(Math.round)} ms`); }
};
cases["search: it starts once the keys rest, gives way as it works, and a newer key ends the one before"] = async () => {
  await open(); await run(); const box = $("#search"), count = () => $("#count").textContent;
  for (const text of ["l", "li", "line 1"]) { type(box, text); await pause(50); same(count(), "150 из 150", `right after ${text}`); }
  await counted(57);
  let turns = 0, shown = []; const field = { value: "one" }, slow = function* () { for (let n = 0; n < 8; n++) { const end = performance.now() + 6; while (performance.now() < end); yield win.findable("one two", { numbers: new Map(), words: [] }); } };
  const things = [...slow()], heavy = things.map(thing => ({ ...thing, get text() { const end = performance.now() + 6; while (performance.now() < end); return "one two"; } }));
  const seek = win.searcher(field, () => heavy, quest => shown.push([field.value, quest.found().size])), beat = setInterval(() => turns++);
  seek.soon(0); await until(() => shown.length, "the answer"); clearInterval(beat); same([shown, turns > 1], [[["one", 8]], true], "the page's turns");
  seek.soon(0); await pause(15); field.value = "two"; seek.soon(0); await until(() => shown.length > 1, "the second"); await pause(120); same(shown.slice(1), [["two", 8]], "the answers");
  same([seek.now(), shown.length], [false, 2], "nothing owed");
};
const lit = () => [...win.CSS.highlights.get("found") ?? []].map(range => { const live = doc.createRange(); live.setStart(range.startContainer, range.startOffset); live.setEnd(range.endContainer, range.endOffset); return live.toString(); });
cases["search: what was found is marked in the journal, and one exact entry that comes later puts the similar away"] = async () => {
  const log = [{ kind: "say", title: "", text: "a **red** pan`el`" }, { kind: "tool", tool: "Bash", title: "list panels", text: "panel\nother" }, { kind: "say", title: "", text: "nothing" }];
  await open("/", null, { log }); $(`[data-key$="/A1"]`).click(); await until(() => entries().length === 3, "the log"); same(lit(), [], "before");
  type($("#search"), "panel"); await until(() => lit().length === 3, "the marks"); same([lit().sort(), $("#count").textContent, $("#alike").textContent], [["panel", "panel", "panel"], "2 из 3", ""], "exact");
  type($("#search"), "pnael"); await until(() => $("#alike").textContent, "the word"); await until(() => lit().includes("panels"), "the similar marks");
  same([lit().sort(), $("#count").textContent, $("#alike").textContent], [["panel", "panel", "panels"], "2 из 3", "точных совпадений нет, показаны похожие"], "similar");
  await post("/given", { log: [...log, { kind: "say", title: "", text: "the pnael" }] }); await until(() => entries().length === 4, "a new entry"); await until(() => lit().length === 1, "its mark");
  same([lit(), $("#count").textContent, $("#alike").textContent], [["pnael"], "1 из 4", ""], "the exact alone");
  type($("#search"), "куы"); await until(() => $("#count").textContent === "0 из 4", "none"); type($("#search"), "кув"); await until(() => $("#alike").textContent === "искали также: red", "the other layout");
  type($("#search"), ""); await until(() => $("#count").textContent === "4 из 4" && !lit().length, "all of it"); same($("#alike").textContent, "", "nothing said");
};
cases["search: one over every journal marks what it found, and a click opens the journal at that entry"] = async () => {
  await open(); await run("A2"); type($("#kind"), "error", "change"); type($("#search"), "zebra"); await toSearch(); same($$("#hits .hit").length, 0, "with nothing asked");
  type($("#look"), "output 30"); await until(() => $$("#hits .hit").length === 2, "the hits");
  same($$("mark", $("#hits .hit")).map(m => m.textContent), ["30", "output"], "the marks"); same($("#hits h2").textContent.startsWith("shop · task 1"), true, "the task");
  same($("#hits p").textContent, "в этом журнале есть ещё", "what is left out"); const steps = history.length;
  $("#hits .hit").click(); await until(() => $(".entry.at"), "the entry"); await pause(60); const at = $(".entry.at"), log = box($("#log"));
  same([at.textContent.includes("command 30"), at.querySelector("details").open, place(), chosen(), history.length - steps], [true, true, "log", `shop/${RUN}/A1`, 1], "the entry");
  same([box(at).top >= log.top, box(at).bottom <= log.bottom, $("#follow").checked, $("#kind").value, $("#search").value], [true, true, false, "", ""], "in sight");
  win.history.back(); await until(() => place() === "search" && $("#look").value === "output 30", "the search again");
};
cases["search: the page of it says how far the index has come and what an answer leaves out"] = async () => {
  const told = async (search, want) => { await post("/given", { search: { ...given.search, ...search } }); type($("#look"), "line"); key($("#look"), "Enter");
    await until(() => want.every(words => $("#where").textContent.includes(words)), want.join()); };
  const state = given.search.state, now = new Date(); await open("/#search"); await toSearch(); same(place(), "search", "a link");
  // The page's clock stands at `now`: past a midnight it would say the day beside the time.
  win.Date = class extends win.Date { constructor(...at) { super(...at.length ? at : [now.getTime()]); } };
  await told({ state: { ...state, until: now.getTime() } }, [`проиндексировано до ${now.toLocaleTimeString("ru", { timeStyle: "short" })}`]);
  await told({ state: { ...state, left: 1234e6 } }, ["проиндексировано не всё, осталось 1,2 ГБ"]); await told({ state: null }, ["индекс ещё не создан"]);
  await told({ state: { ...state, floor: now.getTime() - 2 * 864e5 } }, ["записи раньше"]); await told({ full: true }, ["показаны 2 новейших"]);
  await told({ cut: true, groups: [] }, ["поиск прерван по времени"]); same($("#looksaid").textContent.includes("ничего"), false, "nothing is claimed"); await told({ groups: [] }, ["ничего не найдено"]);
  // A question that met no answer is asked again by itself.
  const fetched = win.fetch; win.fetch = async () => { throw new Error("no server"); }; type($("#look"), "line 33"); await until(() => $("#fresh").textContent === "Сервер не отвечает", "the word");
  await post("/given", {}); same($$("#hits .hit").length, 0, "no answer yet"); win.fetch = fetched; await until(() => $$("#hits .hit").length === 2, "the answer");
  type($("#look"), "дшту"); key($("#look"), "Enter"); await until(() => $("#looksaid").textContent === "искали также: line", "the other layout");
};
cases["search: the graph's list is worked by the arrows, Enter and Escape, and the mouse"] = async () => {
  await open(); await toGraph(); const find = $("#find"), shown = () => $("#found").hidden ? null : $$("#finds li").map(li => li.dataset.id), aimed = () => $("#finds [aria-selected=true]")?.dataset.id;
  const ask = async (text, want) => { type(find, text); await until(() => JSON.stringify(shown()) === JSON.stringify(want), `${want} for ${text}`); };
  find.focus(); await ask("title shed", ["shed#1", "shed#2"]); same([aimed(), find.getAttribute("aria-activedescendant"), find.getAttribute("aria-expanded")], ["shed#1", "find-0", "true"], "the first");
  same($$("#finds li:first-child mark").map(m => m.textContent), ["shed", "title", "shed"], "the marks");
  const [at, below] = [find, $("#found")].map(box); same([below.top >= at.bottom, box($("#found")).bottom > box($("#sift")).bottom], [true, true], "the list is under the field and is not cut off");
  key(find, "ArrowDown"); same(aimed(), "shed#2", "down"); key(find, "ArrowDown"); same(aimed(), "shed#1", "round"); key(find, "ArrowUp"); same(aimed(), "shed#2", "up");
  await post("/given", { graph: { ...given.graph, nodes: given.graph.nodes.map(t => t.id === "shed#2" ? { ...t, title: "title shed again" } : t) } });
  await until(() => $("#finds").textContent.includes("again"), "the refresh"); same(aimed(), "shed#2", "what was aimed at");
  key(find, "Enter"); same([find.value, shown()], ["", null], "taken"); await until(() => part("task") === "shed#2", "the task");
  await ask("shop", ["shop#1", "shop#2", "shop#3", "shop#4"]); key(find, "Escape"); await pause(60); same([shown(), part("task"), find.value], [null, "shed#2", "shop"], "Escape shuts the list alone");
  key(find, "ArrowDown"); await until(() => shown()?.length === 4, "the list again"); $("#finds li:nth-child(3)").click(); await until(() => part("task") === "shop#3", "a click");
  await ask("ыщз", []); same($("#foundsaid").textContent, "ничего не найдено", "nothing"); await ask("ырув", ["shed#1", "shed#2"]); same($("#foundsaid").textContent, "искали также: shed", "the other layout");
  // The tasks are read again while the first answer is owed, which has them once.
  const timer = win.setTimeout, waits = []; win.setTimeout = (act, wait) => { waits.push(wait); return timer.call(win, act, wait); };
  key(find, "Escape"); type(find, "shed"); win.take(given.graph); win.setTimeout = timer; same([shown(), waits.filter(wait => wait < 300)], [null, [150, 0]], "begun anew"); await until(() => shown()?.length === 2, "each once");
  // One similar is not taken before it was shown.
  type(find, "titel shed#1"); key(find, "Enter"); same([shown(), part("task")], [["shed#1"], "shop#3"], "seen first"); key(find, "Enter"); await until(() => part("task") === "shed#1", "then taken");
  await ask("shop", ["shop#1", "shop#2", "shop#3", "shop#4"]); find.blur(); same(shown(), null, "left");
};
for (const how of ["off", "full"]) cases[`storage that is ${how} loses the memory alone`] = async () => {
  await open(`/?${how}`); await run(); await toGraph(); pick("shop#1"); $("#flat").click(); win.write(); await pause(60);
  same([part("task"), $("#data").textContent, $("#flat").ariaLabel], ["shop#1", "прочитано не всё: 1", "Объёмный вид"], "the page");
};
"""

RUNNER = r"""
(async () => {
  const only = %s;
  for (const [name, act] of Object.entries(cases)) if (only(name)) { let said = "";
    try { await act(); } catch (error) { said = String(error.message) || "failed"; }
    await post("/done", { [name]: said }); }
  await post("/done", { "": "" });
})();
"""


# The cases in parts that share nothing, each with a browser and a server of its own: a JavaScript test of a case's name,
# and the least number of cases it lets through.
PARTS = {
    "controls": ('name => /^kept: (?!filter|#look|#hits)/.test(name)', 30),
    "looks": ('name => /^kept: #(look|hits)/.test(name)', 6),
    "search": ('name => /^search: (?!a key is answered within)/.test(name)', 5),
    "rules": ('name => !/^(kept|search|owner|head|theme|row): /.test(name)', 30),
    "theme": ('name => name.startsWith("theme: ")', 9),
    "rows": ('name => name.startsWith("row: ")', 3),
    "owner": ('name => /^(owner|head): /.test(name)', 5),
    "filters": ('name => /^kept: filter .$/.test(name)', 10),
    "more filters": ('name => /^kept: filter ..$/.test(name)', 8)}
# The case that holds the page to a time works before the rest, since a browser beside it slows the page.
TIMED = {"search in time": ('name => name.startsWith("search: a key is answered within")', 1)}


def browse(only):
    """What the cases `only` lets through have found, by name: nothing, or what is wrong."""
    done, held, names = {}, tempfile.mkdtemp(), {
        "RUN": RUN,
        "ARCHIVED": ARCHIVED,
        "OLD": OLD,
        "KEY": KEY,
        "given": given()}
    server = rv.Server(("127.0.0.1", 0), None)
    port = server.server_address[1]
    told = "".join(f"const {name} = {json.dumps(value)};" for name, value in names.items()).replace("</", "<\\/")
    server.RequestHandlerClass = handler(Runs(), port, told + TOOLS + CONTROLS + CASES + RUNNER % only, done)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with open(Path(held) / "said.txt", "w", encoding="utf-8") as said:
            browser = subprocess.Popen(
                [
                    BROWSER or "google-chrome",
                    "--headless=new",
                    f"--user-data-dir={held}/profile",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-extensions",
                    "--disable-background-networking",
                    "--disable-gpu",
                    # A network service of its own process may die alone, and the page then waits for an answer for ever.
                    "--enable-features=NetworkServiceInProcess2",
                    "--window-size=1600,1000",
                    f"http://127.0.0.1:{port}/suite"],
                stdout=said,
                stderr=said)
            try:
                end = time.monotonic() + 180
                # The last answer has no name.
                while "" not in done and browser.poll() is None and time.monotonic() < end:
                    time.sleep(0.05)
                ended = browser.poll()
            finally:
                browser.kill()
                browser.wait()
        if "" not in done:
            log = (Path(held) / "said.txt").read_text(encoding="utf-8", errors="replace")
            how = "was silent to the bound" if ended is None else f"ended with {ended}"
            return {**done, f"the browser {how} after {list(done)[-1:]}": log[-2000:] or "with no word"}
        return {name: wrong for name, wrong in done.items() if name}
    finally:
        server.shutdown()
        server.server_close()
        # On Windows the browser's own children hold the profile for a moment after it.
        for _ in range(50):
            shutil.rmtree(held, ignore_errors=True)
            if not os.path.exists(held):
                break
            time.sleep(0.1)


# A runner without a browser would pass over all of this unseen, so only a machine outside CI may skip it.
@unittest.skipUnless(BROWSER or os.environ.get("CI"), "needs Chrome")
class MemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = {part: browse(only) for part, (only, _) in TIMED.items()}
        with ThreadPoolExecutor(AT_ONCE) as pool:
            cls.found |= zip(PARTS, pool.map(browse, [only for only, _ in PARTS.values()]))

    def hold(self, part):
        for name, wrong in self.found[part].items():
            with self.subTest(name):
                self.assertEqual("", wrong)
        self.assertGreaterEqual(len(self.found[part]), {**TIMED, **PARTS}[part][1])

    def test_each_control_is_as_it_was_after_a_reload_and_after_the_other_page(self):
        self.hold("controls")

    def test_each_control_of_the_search_is_as_it_was_after_a_reload_and_after_the_other_page(self):
        self.hold("looks")

    def test_each_filter_is_as_it_was_after_a_reload_and_after_the_other_page(self):
        self.hold("filters")
        self.hold("more filters")

    def test_the_row_of_a_task_at_work(self):
        self.hold("rows")

    def test_the_two_searches_at_work(self):
        self.hold("search in time")
        self.hold("search")

    def test_what_waits_for_the_owner_is_a_line_that_opens_and_the_heads_line_up(self):
        self.hold("owner")

    def test_the_theme_is_chosen_in_the_menu_and_held_in_every_tab(self):
        self.hold("theme")

    def test_the_rules_the_memory_goes_by(self):
        self.hold("rules")


class BrowseTests(unittest.TestCase):
    def test_a_browser_that_ends_before_a_case_says_with_what(self):
        with mock.patch.object(sys.modules[__name__], "BROWSER", sys.executable):
            found = browse("name => true")
        self.assertEqual(["the browser ended with 2 after []"], list(found))


if __name__ == "__main__":
    unittest.main()
