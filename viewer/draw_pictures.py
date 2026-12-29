"""Draws the pictures of the viewer README.md links, and their other themes and skins, over a made-up run.

`py -3.14 -m viewer.draw_pictures` draws every one of `PICTURES`, and with names, as `resources-light`, those alone. A
browser shows a sheet of the page's frames, each at its size, and takes the picture of it once every frame stands as it
is to be shown.
"""

import argparse
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from viewer import run_viewer as rv, task_graph, temperatures, test_page_memory as pages
from viewer.cases import RUN, sent
from viewer.test_page_graph import crowd

IMAGES = Path(__file__).resolve().parent.parent / "docs" / "images"
THEMES, SKINS = ("light", "dark"), ("graphite", "midnight", "paper", "contrast")
# The time on the page's clock. It and every time below name no zone, so a picture tells the same ones wherever it is drawn.
NOW = datetime(2026, 3, 12, 15, 10)
GIB, HOME = 1 << 30, "https://example.com"


def ago(minutes):
    return (NOW - timedelta(minutes=minutes)).isoformat()


# The tasks of the made-up run: the title, the state, the severity, the kind, and what each waits on.
TASKS = {
    "shop#1": ("Корзина помнит выбранный магазин", "work", "critical", "bug"),
    "shop#2": ("Скидка считается до округления", "waits", "high", "bug", "shop#1"),
    "shop#3": ("Письмо о заказе с номером чека", "waits", "low", "enhancement", "shop#2"),
    "shop#4": ("Поиск не чувствителен к регистру", "ready", "medium", "enhancement"),
    "shop#5": ("Возврат по частям", "waits", "medium", "enhancement", "shop#2"),
    "shop#6": ("Оплата картой через новый шлюз", "owner", "medium", "enhancement"),
    "shop#7": ("Чек для юридического лица", "waits", "low", "enhancement", "shop#6"),
    "shop#8": ("Тёмная тема витрины", "paused", "low", "enhancement"),
    "shed#1": ("Полки считаются по объёму", "work", "high", "bug"),
    "shed#2": ("Подсказка свободной полки", "waits", "medium", "enhancement", "shed#1"),
    "shed#3": ("Отчёт о заполнении склада", "waits", "low", "documentation", "shed#2"),
    "shed#4": ("Перемещение между зонами", "waits", "medium", "enhancement", "shop#1"),
    "shed#5": ("Этикетки для мелких коробок", "error", "high", "bug"),
    "shed#6": ("Журнал списаний", "ready", "medium", "test-gap"),
    "yard#1": ("Маршрут курьера с окнами доставки", "waits", "high", "enhancement", "shed#4"),
    "yard#2": ("Летнее расписание ворот", "date", "medium", "enhancement"),
    "yard#3": ("Табло у ворот", "waits", "low", "enhancement", "yard#2"),
    "yard#4": ("Пропуск по номеру машины", "ready", "medium", "security"),
    "yard#5": ("Уведомление о задержке", "waits", "low", "enhancement", "yard#1"),
    "yard#6": ("Стоянка для прицепов", "work", "high", "bug"),
    "yard#7": ("Въезд по расписанию", "work", "medium", "bug")}
NEW = ("shop#4", "yard#4")
# The groups of each repository's night: the tasks, the state, and what else its card shows.
GROUPS = {
    "shop": [
        ("A1", ["shop#1"], "running", {"stage": "review", "rounds": 2, "stage_since": ago(12), "launched": ago(48)}),
        ("A2", ["shop#11"], "done", {"launched": ago(190), "ended": ago(95)})],
    "shed": [
        ("B1", ["shed#1"], "running", {"stage": "checks", "stage_since": ago(6), "launched": ago(41)}),
        ("B2", ["shed#5"], "handed-back", {"launched": ago(74), "ended": ago(35)})],
    "yard": [("C1", ["yard#6", "yard#7"], "running", {"stage": "write", "launched": ago(27)})]}
# The pull requests of a task, the oldest first, and the state of each. The last is the one worked on where its task is.
PULLS = {
    "shop#1": ((31, "closed"), (36, "merged"), (44, "open")),
    "shop#3": ((36, "merged"),),
    "shop#11": ((38, "merged"),),
    "shed#1": ((9, "merged"), (14, "checks")),
    "shed#5": ((12, "red"),),
    "yard#6": ((21, "red"),),
    "yard#7": ((21, "red"),)}
DONE = {"shop": range(11, 16), "shed": range(11, 13), "yard": range(11, 15)}
LOG = (
    ("prompt", "", "", "Сделай задачу #1: корзина помнит выбранный магазин."),
    ("say", "", "", "Читаю, как корзина хранит **магазин** сейчас, и какие проверки это держат."),
    ("tool", "Grep", "store_id в src/cart", "src/cart/state.py:14"),
    (
        "say",
        "",
        "",
        "Магазин живёт только в памяти. Сохраню его рядом с корзиной:\n\n```\ncart.store = store.id\ncart.save()\n```"),
    ("tool", "Edit", "src/cart/state.py", "+ cart.store = store.id"),
    ("tool", "Bash", "py -3.14 -m unittest cart", "Ran 12 tests"),
    ("error", "", "test_store_is_kept: None != 7", "AssertionError: None != 7"),
    ("say", "", "", "Проверка нашла старую запись без магазина. Для неё беру магазин по умолчанию."),
    ("tool", "Bash", "py -3.14 -m unittest cart", "Ran 13 tests"),
    ("pr", "", "", f"{HOME}/shop/pull/44"),
    ("say", "", "", "Открыл PR #44, жду проверок."))


def address(key, kind="issues", number=None):
    repo, own = key.split("#")
    return f"{HOME}/{repo}/{kind}/{number or own}"


def graph_of():
    more = {}
    for key, (title, state, severity, _, *_) in TASKS.items():
        parted = state in task_graph.WAITING.values()
        more[key] = {
            "title": title,
            "severity": severity,
            "url": address(key),
            "new": key in NEW,
            **({"state": "waits", "part": state} if parted else {"state": state})}
    for repo, groups in GROUPS.items():
        for gid, keys, status, _ in groups:
            for key in keys if status != "done" else ():
                more[key]["log"] = {"repo": repo, "run": RUN, "group": gid}
    graph = sent({key: told[4:] for key, told in TASKS.items()}, tuple(GROUPS), **more)
    graph["repos"][-1]["bumps"] = [
        {"number": 23, "title": "Bump the parser", "url": address("yard#23", "pull"), "issue": None, "work": False}]
    return graph


def owed(graph):
    """What waits for the owner, by the graph's own tasks."""
    return [{
        "id": node["id"],
        "title": node["title"],
        "what": "Какой шлюз берём",
        "question": "",
        "since": ago(130),
        "day": "",
        "holds": len(node["behind"]),
        "held": sorted(node["behind"]),
        "steps": 0,
        "command": "",
        "url": node["url"],
        "pr": None,
        "by_hand": False,
        "tasks": [{"id": node["id"], "title": node["title"], "severity": node["severity"], "kind": "enhancement"}]}
            for node in graph["nodes"] if node["state"] == "owner"]


def heat(cpu, gpu):
    """Ten minutes in which both parts come to these degrees."""
    end = round(NOW.timestamp())
    return {
        "at": NOW.isoformat(),
        "cpu": {"temp": cpu},
        "gpu": {
            "name": "RTX",
            "temp": gpu,
            "use": 34,
            "memory": [GIB * 1.5, GIB * 16],
            "power": 18.4,
            "power_limit": 129.3,
            "clock": 210,
            "clock_limit": 2100,
            "lacks": {}},
        "limits": temperatures.LIMITS,
        "line": [[end - 600 + 5 * n, cpu - (120 - n) // 10 + n % 40 // 25, gpu - (120 - n) // 11 + n % 30 // 20]
                 for n in range(120)] + [[end, cpu, gpu]]}


def machine(**read):
    return {
        "at": ago(0),
        "use": 82,
        "queue": 3,
        "start": 0.06,
        "marks": dict.fromkeys(("use", "queue", "start"), "ok"),
        "room": {"use": 90, "queue": 20, "start": 0.15},
        "limits": {"use": None, "queue": 100, "start": 0.3},
        "trouble": None,
        **read}


def made_up():
    """What the server answers with, in the shape of `test_page_memory.given`."""
    graph = graph_of()
    summaries = {}
    for repo in graph["repos"]:
        name, done = repo["name"], [f"{repo['name']}#{n}" for n in DONE[repo["name"]]]
        summaries[name] = repo["summary"] = {
            **repo["summary"],
            "done": len(done),
            "past": done,
            "done_today": len(done) - 1,
            "others": 1,
            "agents": sum(status == "running" for _, _, status, _ in GROUPS[name]),
            "filed": [key for key in NEW if key.startswith(name)]}
    whole = {**task_graph.total(summaries.values()), "filed": list(NEW)}
    waited = {node["id"]: node["waited"] for node in graph["nodes"]}
    known = {node["id"]: node for node in graph["nodes"]}
    tasks = {
        key: {"title": title, "severity": severity, "kind": kind, "url": address(key), "why": ""}
        for key, (title, _, severity, kind, *_) in TASKS.items()}
    tasks |= {f"{repo}#{n}": {
        "title": f"Готовая задача {n}",
        "severity": "medium",
        "kind": "bug",
        "url": address(f"{repo}#{n}")}
              for repo, numbers in DONE.items() for n in numbers}
    nights = [{
        "repo": repo,
        "run": RUN,
        "open": True,
        "started": ago(200),
        "groups": [{
            "id": gid,
            "title": tasks[keys[0]]["title"],
            "status": status,
            "log": True,
            "issues": [int(key.split("#")[1]) for key in keys],
            "tasks": [{"id": key[key.index("#"):], **{name: tasks[key][name] for name in ("title", "severity", "kind")}} for key in keys],
            "waited": task_graph.waited(keys, known) if len(keys) > 1 else waited.get(keys[0]),
            **more} for gid, keys, status, more in groups]} for repo, groups in GROUPS.items()]
    links = {key: {
        "url": address(key),
        "pulls": [{
            "number": number,
            "title": tasks[key]["title"],
            "url": address(key, "pull", number),
            "state": state,
            **({"now": True} if (number, state) == PULLS[key][-1] and TASKS.get(key, ("", ""))[1] == "work" else {})}
                  for number, state in PULLS.get(key, ())]} for key in tasks}
    pool = {
        "working": 3,
        "limit": 4,
        "range": [2, 6],
        "free": 1,
        "kept": False,
        "mode": "speed",
        "moves": [],
        "idle": [],
        "idled": None,
        "machine": machine(),
        "at": ago(0)}
    limits = [{
        "level": "ok",
        "left": 29.5,
        "text": "",
        "name": "неделя",
        "detail": "хватит до сброса, сброс 16.03 02:00",
        "at": ago(1)}]
    return {
        "search": pages.given()["search"],
        "runs": {
            "tasks": tasks,
            "links": links,
            "yours": {"now": owed(graph), "dated": [], "conductor": [], "unsaid": []},
            "sources": [{"name": f"{repo}: список задач", "at": ago(1), "wrong": "", "note": ""} for repo in GROUPS],
            "limits": limits,
            "heat": heat(70, 51),
            "conducts": [{
                "run": RUN,
                "open": True,
                "started": ago(205),
                "questions": [],
                "steps": [{"id": f"S{n}", "status": "running", "kind": "run", "repo": repo}
                          for n, repo in enumerate(GROUPS, 1)],
                "log": True,
                "counts": whole,
                "pool": pool}],
            "nights": [{**night, "counts": summaries[night["repo"]]} for night in nights]},
        "old": [],
        "graph": {**graph, "links": links},
        "log": [{"kind": kind, "tool": tool, "title": title, "text": text, "at": ago(len(LOG) - n)}
                for n, (kind, tool, title, text) in enumerate(LOG)],
        "agents": [],
        "session": "s1"}


def busy(answers):
    """A machine and a pool with every place taken, and a queue of checks read a while ago."""
    [run] = answers["runs"]["conducts"]
    run["pool"].update(
        working=5,
        limit=6,
        free=1,
        machine=machine(
            use=99,
            queue=112,
            marks={"use": "wait", "queue": "bad", "start": "ok"},
            trouble={"level": "wait", "by": "queue", "value": 112}),
        idle=[{
            "seats": 1,
            "night": None,
            "stood": [7],
            "why": [{"kind": "overload", "repo": None, "names": [], "count": None, "text": "overload"}]}])
    run["minutes"] = {
        "at": ago(17),
        "left": 0,
        "included": 3000,
        "reserve": 200,
        "bound": 10,
        "ends": None,
        "advice": "stop",
        "why": None,
        "runners": [{"name": "till", "running": 1, "queued": 4, "wait": 4.2, "busy": 60}]}
    answers["runs"]["sources"][0].update(at=ago(21), wrong="список не читается")
    del answers["runs"]["heat"]


def hot(answers):
    answers["runs"]["heat"] = heat(91, 80)


# Titles of several lengths for the hundred tasks.
NAMES = (
    "Держать бронь посылки, пока переносят окно доставки",
    "Сверка остатков",
    "Повторная отправка письма о возврате",
    "Адрес без номера дома",
    "Печать накладной на узкой ленте",
    "Вес коробки с упаковкой",
    "Пропуск пустых строк при загрузке прайса")


def hundred(answers):
    graph = crowd()
    for node in graph["nodes"]:
        node["title"] = NAMES[node["number"] % len(NAMES)]
    runs = answers["runs"]
    runs["yours"]["now"] = owed(graph)
    answers["graph"] = {**graph, "links": {}}
    runs["conducts"][0]["pool"].update(working=6, limit=6, free=0)


@dataclass
class Frame:
    """A window of the page on the sheet: its place, its size, how far it is drawn down, the page's address after `#`, the
    fields of its record, what is done in it, and the element whose corner stands in the frame's own."""
    x: int
    y: int
    width: int
    height: int
    scale: float = 1
    hash: str = ""
    record: dict = field(default_factory=dict)
    act: str = ""
    corner: str = ""


@dataclass
class Picture:
    width: int
    height: int
    frames: list
    theme: str
    skin: str = "graphite"
    given: object = None


JOURNAL, FOLDED = f"log&run=shop/{RUN}/A1", {"resources": False}
CHOSEN = f"graph&task={'shop#1'.replace('#', '%23')}"
FIND = """const find = $("#find"); win.focus(); find.focus(); find.value = "PR 36"; find.dispatchEvent(new win.Event("input", { bubbles: true }));
await until(() => doc.querySelectorAll("#finds li").length === 2, "the two found");"""


def skin_sheet():
    """The journal, the graph and an open task, wide and under it at 700 px."""
    shown, frames = (("log", {}), ("graph", FOLDED), (CHOSEN, FOLDED)), []
    for n, (hash, record) in enumerate(shown):
        frames.append(Frame(12 + 912 * n, 12, 1500, 940, 0.6, hash, record))
        frames.append(Frame(132 + 912 * n, 588, 700, 942, 660 / 700, hash, record))
    return frames


def heat_sheet():
    """The panel folded and with the laptop's card open, at a desktop's width and at a phone's."""
    opened = {"unfolded": ["card/machine"]}
    return [
        Frame(0, 0, 1280, 95, record=FOLDED),
        Frame(0, 111, 1280, 800, record=opened),
        Frame(1296, 0, 500, 200, record=FOLDED),
        Frame(1296, 216, 500, 895, record=opened)]


PICTURES = {
    "resources-light": Picture(1280, 256, [Frame(0, 0, 1280, 800)], "light", given=busy),
    "journal-counts-light": Picture(1050, 620, [Frame(0, 0, 1050, 620)], "light"),
    "task-graph-after": Picture(1920, 1080, [Frame(0, 0, 1920, 1080, hash="graph")], "light", given=hundred),
    **{f"viewer-temperatures-{theme}": Picture(1796, 1111, heat_sheet(), theme, given=given)
       for theme, given in zip(THEMES, (None, hot))},
    **{f"viewer-skin-{skin}-{theme}": Picture(2748, 1488, skin_sheet(), theme, skin) for skin in SKINS for theme in THEMES}}
for each in THEMES:
    PICTURES |= {
        f"viewer-pulls-list-{each}": Picture(1400, 1100, [Frame(0, 0, 1400, 1100, hash=JOURNAL)], each),
        f"viewer-pulls-card-{each}": Picture(
            340,
            300,
            [Frame(0, 0, 1500, 800, hash=CHOSEN, record=FOLDED, corner="#card")],
            each),
        f"viewer-pulls-graph-{each}": Picture(
            1500,
            800,
            [Frame(0, 0, 1500, 800, hash=CHOSEN, record=FOLDED, act=FIND)],
            each)}

# The page's clock starts at NOW, and its storage is the frame's name, so that no frame's record is another's.
DRESS = """{ const began = new Date(%s).getTime() - performance.now(), at = () => Math.round(began + performance.now());
globalThis.Date = class extends Date { constructor(...given) { super(...given.length ? given : [at()]); } static now() { return at(); } };
const kept = window.name; Object.defineProperty(window, "localStorage", { value: { getItem: key => key === "viewer" ? kept : null, setItem() {}, removeItem() {} } }); }
""" % json.dumps(NOW.isoformat())

SHEET = r"""
const pause = ms => new Promise(done => setTimeout(done, ms));
const until = async (test, what) => { for (const end = performance.now() + 20000; performance.now() < end; await pause(20)) { try { if (test()) return; } catch {} }
  throw new Error(`never came: ${what}`); };
async function stand({ x, y, width, height, scale, hash, record, corner }, act) {
  const box = document.createElement("div"), frame = document.createElement("iframe");
  box.style.cssText = `left: ${x}px; top: ${y}px; width: ${width * scale}px; height: ${height * scale}px`;
  frame.style.cssText = `width: ${width}px; height: ${height}px; transform: scale(${scale})`;
  frame.name = JSON.stringify({ v: 1, ...record }); frame.src = `/${hash && `#${hash}`}`; box.append(frame); document.body.append(box);
  await until(() => frame.contentDocument.querySelector("#runs h2") && frame.contentDocument.readyState === "complete", "the runs");
  const win = frame.contentWindow, doc = frame.contentDocument, $ = selector => doc.querySelector(selector);
  if ($("#graph").hidden) await until(() => $("#log .entry"), "the journal");
  else await until(() => $("#islands .chip") && $("#blank").hidden && (!hash.includes("task=") || $("#card h2")), "the graph");
  await doc.fonts.ready; await act({ win, doc, $ });
  if (corner) { const { left, top } = $(corner).getBoundingClientRect(); frame.style.translate = `${-left}px ${-top}px`; }
}
(async () => {
  let wrong = "";
  try { for (const [frame, act] of FRAMES) await stand(frame, act); await pause(400); } catch (error) { wrong = String(error.message) || "failed"; }
  await fetch("/done", { method: "POST", body: JSON.stringify({ wrong }) });
})();
"""


def sheet_of(picture):
    """The page that shows the frames. Its image comes last of all, once they stand, and the browser waits for it."""
    worn = {"theme": picture.theme, "skin": picture.skin}
    frames = ", ".join(
        "[{}, async ({{ win, doc, $ }}) => {{ {} }}]".format(
            json.dumps({**vars(frame), "record": {**worn, **frame.record}}, ensure_ascii=False),
            frame.act) for frame in picture.frames)
    return (
        '<!doctype html><meta charset="utf-8"><style>body { margin: 0; background: #808080; overflow: hidden } '
        "div { position: absolute; overflow: hidden } iframe { border: 0; transform-origin: 0 0 } img { position: absolute }</style>"
        f'<body><img src="/drawn" alt=""><script>const FRAMES = [{frames}];{SHEET}</script>')


def handler(answers, port, sheet, stood):
    """The page over `answers`, beside the sheet of its frames."""
    runs, done = pages.Runs(), {}
    runs.given = answers

    class Handler(pages.handler(runs, port, "", done)):
        def _send(self, status, kind, body, *more, **named):
            if kind == "text/html" and self.path == "/":
                body = body.decode().replace('">\n"use strict";', f'">\n"use strict";\n{DRESS}', 1).encode()
            super()._send(status, kind, body, *more, **named)

        def do_GET(self):
            if self.path == "/sheet":
                return self._send(200, "text/html", sheet.encode(), "default-src 'self' 'unsafe-inline'", keep=True)
            if self.path == "/drawn":
                stood.wait(120)
                return self._send(
                    200,
                    "image/svg+xml",
                    b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
            return super().do_GET()

        def do_POST(self):
            super().do_POST()
            stood.set()

    return Handler, done


def size_of(png):
    """The width and the height a PNG says it has."""
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def draw(name, into=IMAGES):
    picture, answers, stood = PICTURES[name], copy.deepcopy(made_up()), threading.Event()
    if picture.given:
        picture.given(answers)
    server, held = rv.Server(("127.0.0.1", 0), None), tempfile.mkdtemp()
    port, shot = server.server_address[1], Path(held) / "shot.png"
    server.RequestHandlerClass, done = handler(answers, port, sheet_of(picture), stood)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        ran = subprocess.run(
            [
                pages.BROWSER or "google-chrome",
                "--headless=new",
                f"--user-data-dir={held}/profile",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-gpu",
                "--enable-features=NetworkServiceInProcess2",
                "--force-device-scale-factor=1",
                "--force-prefers-reduced-motion",
                "--hide-scrollbars",
                f"--window-size={picture.width},{picture.height}",
                f"--screenshot={shot}",
                f"http://127.0.0.1:{port}/sheet"],
            capture_output=True,
            timeout=180)
        if done.get("wrong", "the sheet never said it stands"):
            raise RuntimeError(f"{name}: {done.get('wrong', 'the sheet never said it stands')}")
        if not shot.exists():
            raise RuntimeError(f"{name}: the browser took no picture: {ran.stderr.decode(errors='replace')[-1000:]}")
        png = shot.read_bytes()
        if size_of(png) != (picture.width, picture.height):
            raise RuntimeError(f"{name}: the picture is {size_of(png)}, not {(picture.width, picture.height)}")
        (Path(into) / f"{name}.png").write_bytes(png)
    finally:
        stood.set()
        server.shutdown()
        server.server_close()
        # On Windows the browser's own children hold the profile for a moment after it.
        for _ in range(50):
            shutil.rmtree(held, ignore_errors=True)
            if not Path(held).exists():
                break
            time.sleep(0.1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "names",
        nargs="*",
        metavar="name",
        help="a picture's file name without .png; with none, every one")
    parser.add_argument("--into", type=Path, default=IMAGES, help="the directory the pictures go to")
    args = parser.parse_args(argv)
    if unknown := [name for name in args.names if name not in PICTURES]:
        parser.error(f"no such picture: {', '.join(unknown)}; there are {', '.join(PICTURES)}")
    names = args.names or list(PICTURES)
    with ThreadPoolExecutor(pages.AT_ONCE) as pool:
        for name, _ in zip(names, pool.map(lambda each: draw(each, args.into), names)):
            print(f"drew {name}.png", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
