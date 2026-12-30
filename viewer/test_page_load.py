"""What a task takes of the machine: the record its runner writes, as the server gives it and as the page shows it."""

import contextlib
import importlib.util
import io
import os
import sys
import time
import unittest
from datetime import datetime
from unittest import mock

from viewer import cases, read_nights, run_viewer as rv, test_page_memory as pages
from viewer.test_page_touch import InParts

GB = 1 << 30


def runner():
    """The payload's `task_load.py`, which writes the record, and the `machine_load.py` it reads the machine by: the
    rendered copies are a sync behind them."""
    with mock.patch.dict("sys.modules"):
        for name in ("machine_load", "task_load"):
            path = rv.HERE.parent / "payload" / ".claude" / "scripts" / f"{name}.py"
            spec = importlib.util.spec_from_file_location(name, path)
            sys.modules[name] = module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
    return module


def record(**fields):
    return {
        "at": datetime.now().astimezone().isoformat(),
        "of": 24,
        "threads": 6.13,
        "memory": 3 * GB,
        "spent": 3900.0,
        "heavy": [],
        "programs": [{"name": "testhost", "threads": 2.1, "memory": GB}],
        "parts": {name: {"threads": 2, "memory": GB} for name in ("own", "containers", "checks")},
        "claims": ["runner:shop:fix/a"],
        "machine": {
            "busy": 20,
            "docker": 7,
            "docker_memory": 12 * GB,
            "works": [{
                "key": "runner:shop:fix/a",
                "kind": "runner",
                "name": "shop",
                "branch": "fix/a",
                "pr": 7,
                "threads": 2,
                "memory": GB}]},
        **fields}


class RecordTests(cases.Case):
    def setUp(self):
        super().setUp()
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)
        self.path = self.night / f"A1{read_nights.LOAD}"

    def test_a_running_task_has_its_figures(self):
        given = record()
        self.put(self.path, given)
        self.assertEqual(given, self.group()["load"])

    def test_a_task_with_no_figure_has_none(self):
        self.assertIsNone(self.group()["load"])
        for wrong in (
            "{",
            "[]",
            record(threads="6"),
            record(of=0),
            record(memory=None),
            record(threads=-1),
            record(threads=True),
            record(at="now"),
            record(at=datetime.fromtimestamp(time.time() - 61).astimezone().isoformat())
        ):
            with self.subTest(wrong):
                self.put(self.path, wrong)
                self.assertIsNone(self.group()["load"])

    def test_a_part_of_another_shape_is_left_out(self):
        self.put(self.path, record(heavy=["else", "memory"], programs=[{"name": "a"}, 5], machine={"busy": 1}))
        read = self.group()["load"]
        self.assertEqual((["memory"], [], None), (read["heavy"], read["programs"], read["machine"]))

    def test_an_older_runners_record_is_of_the_executor_alone(self):
        old = record(machine={"busy": 20, "docker": 7, "docker_memory": GB})
        del old["parts"], old["claims"]
        self.put(self.path, old)
        self.assertEqual(
            {**old, "parts": None, "claims": [], "machine": {**old["machine"], "works": None}},
            self.group()["load"])

    def test_a_part_or_a_work_of_another_shape_is_left_out(self):
        machine = {"busy": 1, "docker": 0, "docker_memory": 0}
        self.put(
            self.path,
            record(parts={"own": {"threads": 1}}, claims="a", machine={**machine, "works": [5, {"key": "a"}]}))
        read = self.group()["load"]
        self.assertEqual((None, [], {**machine, "works": []}), (read["parts"], read["claims"], read["machine"]))

    def test_a_task_that_ended_has_none(self):
        self.put(self.path, record())
        self.put(self.night / "A1.session.json", {"ended": "2026-01-01T02:00:00+00:00"})
        self.assertIsNone(self.group()["load"])

    def test_the_mark_comes_after_a_minute_and_goes_after_a_minute(self):
        written, now, spent, marks = runner(), 1.8e9, 0.0, []
        self.assertEqual(written.SUFFIX, read_nights.LOAD)
        load = written.Load(1, self.path, None, lambda: written.Reading(spent, {}), threads=24)
        with mock.patch.object(time, "time", lambda: now), contextlib.redirect_stderr(io.StringIO()) as said:
            load.look(now)
            for threads in [9] * 6 + [1] * 6:
                now, spent = now + 10, spent + threads * 10
                load.look(now)
                # Read as the server does, with nothing else of the page's that goes by the clock.
                marks.append(self.runs._load(self.night, "A1")["heavy"])
        self.assertEqual("", said.getvalue())
        self.assertEqual([[]] * 5 + [["threads"]] * 6 + [[]], marks)


CASES = r"""
const cases = {}, GB = 2 ** 30, home = given.runs.nights[0], held = given.runs.conducts[0];
const load = fields => ({ at: "2026-01-01T12:00:00+00:00", of: 24, threads: 6.13, memory: 3.1 * GB, spent: 3900, heavy: [], programs: [{ name: "testhost", threads: 2.1, memory: GB }], parts: null, claims: [], machine: null, ...fields });
const taken = (threads, memory = 0) => ({ threads, memory }), parts = (own, containers = 0, checks = 0) => ({ threads: own + containers + checks, parts: { own: taken(own, GB), containers: taken(containers, 2 * GB), checks: taken(checks) } });
const work = (kind, threads, fields) => ({ key: kind, kind, name: "", branch: "", pr: null, threads, memory: 0, ...fields });
const task = (n, fields) => ({ id: `A${n}`, title: `task ${n}`, status: "running", log: true, issues: [n], load: fields && load(fields) });
const machine = { at: new Date().toISOString(), use: 40, queue: 3, start: 0.06, marks: { use: "ok", queue: "ok", start: "ok" }, room: { use: 60, queue: 20, start: 0.15 }, limits: { use: null, queue: 100, start: 0.3 } };
const shown = (groups, others = [], read = machine) => ({ runs: { ...given.runs, conducts: [{ ...held, pool: { ...held.pool, machine: read } }], nights: [{ ...home, groups }, { ...home, repo: "shed", groups: others }] } });
const cardOf = id => $(`#runs [data-key="shop/${home.run}/${id}"]`), loadOn = id => cardOf(id).querySelector(".load");
const colour = name => { const e = doc.createElement("i"); e.style.color = `var(--${name})`; doc.body.append(e); const is = win.getComputedStyle(e).color; e.remove(); return is; };
const laptop = () => $('#rows [data-row="machine"]'), line = () => laptop().children[3].textContent;
const rest = () => { const name = laptop().querySelector("button"); if (name.ariaExpanded !== "true") name.click(); return [...laptop().querySelectorAll("li")].map(li => li.textContent); };
for (const width of [360, 1400]) cases[`a card with no figure, a small one, one at work and a heavy one at ${width}`] = async () => {
  frame.style.width = `${width}px`;
  await open("/", null, shown([task(1), task(2, { threads: 0.34, memory: 0.4 * GB }), task(3, {}), task(4, { threads: 11.4, memory: 9 * GB, heavy: ["threads", "memory"] })]));
  same(loadOn("A1"), null, "no figure"); const texts = ["A2", "A3", "A4"].map(id => loadOn(id).textContent.replaceAll("\u00a0", " "));
  same(texts, ["0,3 из 24 потоков · 0,4 ГБ · только агент", "6 из 24 потоков · 3,1 ГБ · только агент", "11 из 24 потоков · 9 ГБ · только агенттяжёлая"], "the words");
  same(["A2", "A3", "A4"].map(id => win.getComputedStyle(loadOn(id)).color), [colour("dim"), ...["A3", "A4"].map(id => win.getComputedStyle(cardOf(id)).color)], "the colours, a heavy one's no warning");
  same(["A2", "A3", "A4"].map(id => loadOn(id).querySelector(".fill span").style.width), ["1.4%", "25.5%", "47.5%"], "the bars");
  for (const id of ["A2", "A3", "A4"]) { const bar = loadOn(id).querySelector(".fill").getBoundingClientRect(), all = loadOn(id).getBoundingClientRect(), card = cardOf(id).getBoundingClientRect();
    same([bar.width > 20, bar.height > 3, all.right <= card.right, all.bottom <= card.bottom], [true, true, true, true], `${id} is in its card`); }
  same(doc.documentElement.scrollWidth, doc.documentElement.clientWidth, "nothing goes sideways");
};
for (const width of [360, 1400]) cases[`a card shows the share of the whole processor with its containers and its checks at ${width}`] = async () => {
  frame.style.width = `${width}px`;
  await open("/", null, shown([task(1, { ...parts(1.2, 3.6, 0), heavy: ["threads"] }), task(2, parts(0, 0, 4.56)), task(3, parts(0.05))]));
  same(["A1", "A2", "A3"].map(id => loadOn(id).textContent.replaceAll("\u00a0", " ")), ["20 % процессора · 3,1 ГБтяжёлая", "19 % процессора · 3,1 ГБ", "0,2 % процессора · 3,1 ГБ"], "the words");
  same(loadOn("A2").querySelector(".fill span").style.width, "19%", "the bar of one that waits for its check");
  same(loadOn("A1").title.replaceAll("\u00a0", " ").split("\n").slice(1, 5), ["Свои процессы: 5 %, 1 поток, 1 ГБ", "Контейнеры и сборки образов: 15 %, 4 потока, 2 ГБ", "Проверки её PR на этом ноутбуке: 0 %, 0 потоков, 0 ГБ", "Больше всего из своих: testhost 2 потока, 1 ГБ"], "the parts");
  same(loadOn("A1").getBoundingClientRect().right <= cardOf("A1").getBoundingClientRect().right, true, "in its card");
};
cases["the tooltip names the largest programs and the time since the start, and why a task is heavy"] = async () => {
  await open("/", null, shown([task(1, {}), task(2, { heavy: ["threads"] })])); const says = id => loadOn(id).title.replaceAll("\u00a0", " ").split("\n");
  same(says("A1").slice(1), ["Больше всего: testhost 2 потока, 1 ГБ", "Время процессора с начала: 1 ч 5 мин"], "a task at work");
  same(says("A2").at(-1).startsWith("Тяжёлая:"), true, "a heavy one");
};
cases["the head names the heaviest of the heavy, whichever repository it is of"] = async () => {
  await open("/", null, shown([task(1, { threads: 10, heavy: ["threads"] }), task(2, { threads: 20 })], [task(3083, { threads: 11.2, heavy: ["threads"] })]));
  same(line().replaceAll("\u00a0", " "), "есть место ещё одному агенту; больше всех: #3083, 11 потоков", "the line");
  same(laptop().children[3].querySelector("[title]").title, "shed#3083: task 3083", "whose it is");
  await open("/", null, shown([task(1, { threads: 10, heavy: ["threads"] }), task(2, { threads: 1, memory: 30 * GB, heavy: ["memory"] })]));
  same(line().replaceAll("\u00a0", " ").split("; ")[1], "больше всех: #2, 1 поток, 30 ГБ", "one heavy by its memory");
  await open("/", null, shown([task(1, { threads: 10, heavy: ["threads"] }), task(2, { ...parts(1, 2, 9), heavy: ["threads"] })]));
  same(line().replaceAll("\u00a0", " ").split("; ")[1], "больше всех: #2, 50 %", "by the whole of what it takes");
  await open("/", null, shown([task(1, { threads: 10 })])); same(line(), "есть место ещё одному агенту", "none is heavy");
  await open("/", null, shown([task(1, { heavy: ["threads"] })], [], null)); same(line().startsWith("замера ещё не было; больше всех: #1"), true, "with no reading of the laptop");
};
cases["with the temperatures on the laptop's card both lines stand where they do without them"] = async () => {
  const heat = temp => ({ at: new Date().toISOString(), cpu: { temp }, gpu: { why: "нет карты NVIDIA" }, limits: { cpu: 88, gpu: 78 }, line: [[1000, temp, null], [1005, temp, null]] });
  const all = shown([task(1, { threads: 10, heavy: ["threads"], machine: { busy: 20, docker: 7, docker_memory: 12 * GB } })]), said = "больше всех: #1, 10 потоков";
  for (const [temp, first] of [[60, "есть место ещё одному агенту"], [95, "ЦП горячо: 95 °C, предел 88 °C"]]) {
    await open("/", null, { runs: { ...all.runs, heat: heat(temp) } }); same(line().replaceAll("\u00a0", " "), `${first}; ${said}`, `the line at ${temp}`);
    same(rest()[0].replaceAll("\u00a0", " ").startsWith("вне задач: 10 потоков"), true, `the rest at ${temp}`); }
};
cases["the tasks and the named lines of the rest come to the machine's load"] = async () => {
  const works = [work("runner", 3, { key: "runner:shop:a", name: "shop", branch: "a", pr: 7 }), work("runner", 2.4, { key: "runner:shed:b", name: "shed", branch: "b", pr: 8, memory: GB }), work("runner", 0.01, { key: "runner:idle:", name: "idle" }),
    work("containers", 1.2, { key: "project:x", name: "x" }), work("docker", 0.6), work("antivirus", 1.8), work("system", 1.2)];
  const machine = (busy, some = works) => ({ busy, docker: 7, docker_memory: 12 * GB, works: some }), mine = { ...parts(3, 0, 3), claims: ["runner:shop:a"] };
  const read = () => rest().map(li => li.replaceAll("\u00a0", " ")), till = lines => lines.slice(0, lines.findIndex(li => li.startsWith("процессор занят")));
  await open("/", null, shown([task(1, { ...mine, machine: machine(20.4) })], [task(3, { ...parts(4.8), at: "2026-01-01T11:59:55+00:00", machine: machine(1) })]));
  same(till(read()), ["вне задач: 40 %, 10 потоков", "раннер shed, PR #8: 10 %, 2 потока, 1 ГБ", "антивирус: 8 %, 2 потока", "контейнеры x: 5 %, 1 поток", "система: 5 %, 1 поток", "сам Docker: 3 %, 0,6 потока", "остальное, не разделить: 10 %, 2 потока"], "the lines");
  await open("/", null, shown([task(1, { ...mine, machine: machine(9.6) }), task(2)])); const held = till(read());
  same(held[0], "вне задач: 15 %, 4 потока, с задачами без замера: 1", "the rest of a machine that did less"); same(Math.abs(held.slice(1).map(li => +li.match(/: ([\d,]+) %/)[1].replace(",", ".")).reduce((a, b) => a + b, 0) - 15) <= 2, true, "the named are held to it, but for the rounding");
  await open("/", null, shown([task(1, { ...mine, machine: machine(4) })])); same(till(read()), ["вне задач: 0 %, 0 потоков"], "tasks past the machine's load");
};
cases["what belongs to no task is one number with Docker's share, by the newest reading"] = async () => {
  const at = (minute, busy) => ({ at: `2026-01-01T12:0${minute}:00+00:00`, machine: { busy, docker: 7, docker_memory: 12.5 * GB } });
  await open("/", null, shown([task(1, { threads: 6, ...at(2, 20) }), task(2)], [task(3, { threads: 3, ...at(1, 24) })]));
  same(rest()[0].replaceAll("\u00a0", " "), "вне задач: 11 потоков, из них Docker 7 и 12,5 ГБ, с задачами без замера: 1", "the line");
  same(laptop().querySelector("li [title]").title.includes("Docker"), true, "why Docker's is not told by task");
  await open("/", null, shown([task(1, { threads: 16, ...at(2, 20) })])); same(rest()[0].startsWith("вне задач: 7"), true, "never under Docker's own");
  await open("/", null, shown([task(1, {})])); same(rest()[0].startsWith("процессор занят"), true, "where the runner reads no machine");
};
"""


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class LoadPageTests(InParts, unittest.TestCase):
    def test_what_the_page_shows_of_it(self):
        self.hold(9, CASES, ("name => name.startsWith('a card')", "name => !name.startsWith('a card')"))


if __name__ == "__main__":
    unittest.main()
