"""The card of a group of tasks and what waits for it, worked in a browser as test_page_memory.py works the rest of the page."""

import os
import unittest

from viewer import task_graph, test_page_memory as pages
from viewer import cases, test_read_graph
from viewer.test_page_touch import InParts

CASES = r"""
const cases = {};
const many = n => `Task ${n} ${"with a title of many words ".repeat(8)}end`, home = "https://example.com/issues";
const near = [{ id: "shed#5", title: many(5), url: `${home}/5` }, { id: "shop#9", title: "ninth", url: null }];
const night = given.runs.nights[0], shown = (...groups) => ({ runs: { ...given.runs, nights: [{ ...night, groups }],
  links: { ...given.runs.links, ...Object.fromEntries([1, 2, 3].map(n => [`shop#${n}`, { url: `${home}/${n}`, pulls: given.runs.links["shop#7"].pulls.slice(0, 2) }])) } } });
const three = { id: "A1", title: [1, 2, 3].map(many).join("; "), status: "running", log: true, issues: [1, 2, 3], pr: 6, waited: { near, all: 7, each: { "shop#1": 2, "shop#2": 0, "shop#3": 1 } },
  tasks: [1, 2, 3].map(n => ({ id: `#${n}`, title: many(n), severity: "high", kind: "bug" })) };
const one = { id: "A2", title: "alone", status: "running", log: true, issues: [7], tasks: [{ id: "#7", title: "alone", severity: "high", kind: "bug" }], waited: { near: near.slice(0, 1), all: 1 } };
const cardOf = id => $(`#runs [data-key$="/${id}"]`), sized = width => { frame.style.width = `${width}px`; };
const uncut = e => { for (let at = e; at && at !== $("#runs"); at = at.parentElement) if (at.scrollWidth > at.clientWidth + 1 || at.scrollHeight > at.clientHeight + 1 && win.getComputedStyle(at).overflowY !== "visible") return false; return true; };
for (const width of [360, 1400]) {
  cases[`three tasks have a line each, whole, at ${width}`] = async () => {
    sized(width); await open("/", null, shown(three, one)); const card = cardOf("A1"), lines = [...card.parentElement.querySelectorAll(".line")];
    same(card.querySelector("b").textContent, "3 задачи в одной работе", "what it says first");
    same(lines.map(line => line.textContent), [1, 2, 3].map(n => `#${n} ${many(n)}${["", " ждут: 2", "", " ждут: 1"][n]}`), "the lines");
    same(lines.map(line => line.querySelector("a").href), [1, 2, 3].map(n => `${home}/${n}`), "the links");
    same(lines.map(line => [uncut(line), line.getBoundingClientRect().right <= doc.documentElement.clientWidth]), lines.map(() => [true, true]), "no title is cut");
    same(new Set(lines.map(line => Math.round(line.getBoundingClientRect().top))).size, 3, "one under the other");
    same(card.parentElement.querySelector(".led-by .way").innerText.replace(/\s+/g, " ").trim(), "#1 · #2 · #3 → PR #6 слит ещё 1", "the pull request, once, after its tasks");
    same(doc.documentElement.scrollWidth, doc.documentElement.clientWidth, "nothing goes sideways");
  };
  cases[`what waits is on the card and is told in words at ${width}`] = async () => {
    sized(width); await open("/", null, shown(three, one)); const count = id => [...cardOf(id).parentElement.querySelectorAll("span[title]")].find(e => /^ждут/.test(e.textContent));
    same([count("A1").textContent, count("A2").textContent], ["ждут: 2 (7)", "ждут: 1"], "the numbers");
    same(count("A1").title, `Открытых задач, которые ждут напрямую: 2, на всех уровнях: 7\nshed#5 ${many(5)}\nshop#9 ninth`, "the tooltip");
    await run("A1"); const told = $("#ways .waited"); same(told.checkVisibility(), width === 360, "a phone has them in the opened card");
    if (width === 360) { same([told.querySelector("a").href, told.querySelectorAll(".line").length], [`${home}/5`, 2], "its links");
      same(told.textContent, `Открытых задач, которые ждут напрямую: 2, на всех уровнях: 7shed#5 ${many(5)}shop#9 ninth`, "its words");
      same(told.getBoundingClientRect().right <= doc.documentElement.clientWidth, true, "in sight"); }
  };
}
const edge = e => e.getBoundingClientRect();
const picked = { light: "rgb(234, 240, 254)", dark: "rgb(26, 42, 68)" };
for (const width of [360, 1400]) for (const theme of ["light", "dark"]) cases[`one frame holds a card and stands off from the next at ${width} in ${theme}`] = async () => {
  sized(width); await open("/", null, shown({ ...three, last: "what it does now" }, { ...one, title: many(1), last: "now" }, { ...one, id: "A3", log: false })); wears(theme);
  const frames = $$("#runs .deal"), [group, lone, still] = frames; same(frames.length, 3, "the frames");
  for (const frame of frames) for (const e of frame.querySelectorAll("*")) { const [a, b] = [frame, e].map(edge);
    if (b.width && (b.left < a.left || b.right > a.right || b.top < a.top || b.bottom > a.bottom)) throw new Error(`out of its card: ${e.outerHTML}`); }
  const gaps = boxes => boxes.slice(1).map((e, at) => e.top - boxes[at].bottom), within = gaps([group.querySelector(".top"), ...group.querySelectorAll(".line")].map(edge));
  const between = gaps(frames.map(edge)); same([Math.min(...within) >= 0, Math.min(...between) > Math.max(...within)], [true, true], `the gaps, ${between} between the cards and ${within} within one`);
  const [, tasks, state] = group.children; same([tasks.querySelectorAll(".line").length, state.textContent.includes("what it does now"), edge(state).top >= edge(tasks).bottom], [3, true, true], "the tasks and then what it is at");
  same(cardOf("A1").getAttribute("aria-description").includes("what it does now"), true, "what a reader hears of the button");
  // Beside a title of five lines and more the badge is one line, at its top.
  await run("A2"); if (width === 360) { $("#back").click(); await until(() => cardOf("A2").checkVisibility(), "the list"); } const card = cardOf("A2"), badge = card.querySelector(".grade"), name = card.querySelector("b"); Object.assign(name.style, { display: "block", flex: "none", width: "160px" });
  same([edge(name).height > 80, edge(badge).height < 24, width === 360 || Math.abs(edge(badge).top - edge(name).top) < 4], [true, true, true], `the badge, ${edge(badge).height}, beside ${edge(name).height}`);
};
cases["a press anywhere on a card but on a link chooses it, and its colour goes round all of it"] = async () => {
  sized(1400); await open("/", null, shown(three, one, { ...one, id: "A3", log: false })); wears("dark"); const [group, lone, still] = $$("#runs .deal"), link = lone.querySelector("a");
  link.addEventListener("click", e => e.preventDefault()); link.click(); still.click(); same(chosen(), null, "a link, and a card with no journal");
  const colours = e => [e, e.querySelector(".task")].map(each => win.getComputedStyle(each).backgroundColor);
  group.querySelector(".line").click(); same(chosen()?.endsWith("/A1"), true, "a line of the group"); same(colours(group), [picked.dark, "rgba(0, 0, 0, 0)"], "its colour");
  $$("#runs .deal")[1].querySelector(".led-by").click(); same(chosen()?.endsWith("/A2"), true, "beside the links");
};
cases["a tap on what is told of a card with no journal brings its tooltip out"] = async () => {
  sized(360); await open("/", null, shown({ ...three, log: false }));
  const age = $$("#runs .deal span[title]").find(e => /^ждут/.test(e.textContent)); age.dispatchEvent(new win.PointerEvent("click", { bubbles: true, pointerType: "touch" }));
  same([$("#hint").hidden, $("#hint").textContent], [false, age.title], "the tooltip");
};
const ratio = (one, other) => { const [low, high] = [one, other].map(ink => { const [r, g, b] = ink.match(/[\d.]+/g).map(n => n / 255).map(n => n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; }).sort((a, b) => a - b); return (high + 0.05) / (low + 0.05); };
// The ground an element is drawn on: its own, or the nearest one behind it that has any.
const ground = e => { for (let at = e; at; at = at.parentElement) { const ink = win.getComputedStyle(at).backgroundColor; if (!/, 0\)$/.test(ink)) return ink; } };
for (const theme of ["light", "dark"]) cases[`each kind of card stands out from its panel, and its text from it, in ${theme}`] = async () => {
  sized(1400); await open("/", null, shown(three, one, { id: "S1", title: "sync", status: "running", sync: true, pr: 90, issues: [], log: true }, { ...one, id: "D1", status: "done" })); wears(theme);
  $("#yours h2 button").click(); $('#runs .repo > details:not(.idle) > summary').click(); $('#runs [data-key$="/D1/idle"]').click(); await until(() => cardOf("D1").checkVisibility() && $("#yours .job"), "the cards");
  const box = id => cardOf(id).closest(".deal") ?? cardOf(id), all = { group: box("A1"), one: box("A2"), sync: box("S1"), finished: box("D1"), conductor: $('#runs .total .task'), row: $("#yours .job") };
  for (const [name, e] of Object.entries(all)) { const [card, panel, page] = [e, e.parentElement, doc.body].map(ground), far = ratio(card, panel);
    same([far >= 1.15, panel !== page], [true, true], `${name}: ${card} on ${panel} is ${far}`);
    for (const part of [e, ...e.querySelectorAll(".dim, small, a, b, .run, .ok, .bad, .wait")].filter(part => part.textContent && !part.closest(".grade"))) { const seen = ratio(win.getComputedStyle(part).color, ground(part)); same(seen >= 4.5, true, `${name}: ${part.outerHTML.slice(0, 80)} is ${seen}`); } }
  await run("A2"); same([ground(box("A2")), new Set([box("A1"), box("A2"), $("#runs .repo")].map(ground)).size], [picked[theme], 3], "the chosen one");
};
// One group of each kind, the idle ones launched last, and the order they are to stand in.
const launched = hour => `2026-01-01T0${hour}:00:00Z`, bug = [{ id: "#7", title: "alone", severity: "high", kind: "bug" }];
const kinds = [{ ...one, id: "K1", status: "stopped", reason: "CI is red ".repeat(30), launched: launched(9), title: many(1), tasks: bug },
  { id: "K2", title: "harness sync", status: "unmerged", waits: "shop#3158", sync: true, pr: 90, issues: [], log: true, launched: launched(8) }, { ...one, id: "K3", status: "yielded", waits: "X3: 5 файлов", launched: launched(7) },
  { id: "K4", title: "older sync", status: "superseded", replaced: 3159, sync: true, pr: 89, issues: [], log: true, launched: launched(6) }, { ...one, id: "K5", status: "handed-back", reason: "which key", launched: launched(2) },
  { ...one, id: "K6", last: "what it does now", launched: launched(1) }];
const lineOf = id => $(`#runs [data-key$="/${id}/idle"]`), lit = e => win.getComputedStyle(e);
for (const width of [360, 1400]) for (const theme of ["light", "dark"]) cases[`a task nobody works on is a pale line after the cards at ${width} in ${theme}`] = async () => {
  sized(width); await open("/", null, shown(...kinds)); wears(theme); $('#runs .repo > details:not(.idle) > summary').click(); await until(() => lineOf("K4").checkVisibility(), "the fold");
  const seen = [...["K6", "K5"].map(id => cardOf(id).closest(".deal")), ...["K1", "K2", "K3", "K4"].map(lineOf)], tops = seen.map(e => edge(e).top), high = seen.map(e => edge(e).height);
  same(tops, [...tops].sort((a, b) => a - b), "the order"); same([Math.max(...high.slice(2)) < 32, Math.min(...high.slice(0, 2)) > 1.8 * Math.max(...high.slice(2))], [true, true], `the sizes, ${high}`);
  same($$("#runs .idle").map(e => [e.open, e.querySelector(".task").checkVisibility()]), Array(4).fill([false, false]), "each is shut");
  same(["K2", "K3", "K4"].map(id => lineOf(id).querySelector(".why").textContent), ["ждёт исправления shop#3158", "ждёт X3: 5 файлов", "заменён PR #3159"], "why each stands");
  for (const line of seen.slice(2)) { const name = line.querySelector(".what"), panel = ground($("#runs .repo"));
    same([ground(line), lit(name).color, lit(name).fontWeight, lit(line).opacity], [panel, lit(doc.body).color, "400", "1"], "its ground and its title");
    for (const part of [...line.children].filter(e => e.textContent && !e.matches(".grade") && e.checkVisibility())) { const far = ratio(lit(part).color, panel); same(far >= 4.5, true, `${part.className} is ${far}`); }
    const box = edge(line); same([...line.children].every(e => !e.checkVisibility() || edge(e).left >= box.left && edge(e).right <= box.right + 1), true, "all of it is in the line"); }
  const cut = lineOf("K1").querySelector(".what"); same([cut.scrollWidth > cut.clientWidth, cut.title, edge(cut).width > 80], [true, many(1), true], "a long title is cut, and whole in its tooltip");
  same(doc.documentElement.scrollWidth, doc.documentElement.clientWidth, "nothing goes sideways");
};
cases["the keyboard opens a line to its card, which stays open and shuts again"] = async () => {
  sized(1400); await open("/", null, shown(...kinds)); const line = () => lineOf("K3"), card = () => cardOf("K3"), isOpen = () => line().parentElement.open;
  // A page cannot press a real Enter, which clicks the summary that has the focus and does nothing else.
  line().focus(); same([doc.activeElement === line(), line().tagName, line().tabIndex], [true, "SUMMARY", 0], "the focus"); doc.activeElement.click();
  await until(() => card().checkVisibility(), "the card"); same([line().innerText, card().querySelector("b").textContent], ["свернуть", "alone"], "the card in the line's place");
  const old = line(); await post("/given", shown(...kinds.map(g => g.id === "K6" ? { ...g, last: "something else" } : g))); await until(() => line() !== old, "the next answer");
  same([isOpen(), doc.activeElement === line()], [true, true], "drawn again"); await reload(); same(isOpen(), true, "after a reload");
  await run("K3"); line().click(); await until(() => chosen() === null, "its journal is shut with it"); await pause(3 * POLL); same([isOpen(), card().checkVisibility()], [false, false], "shut");
};
cases["a task whose journal is open keeps it as its work stops"] = async () => {
  sized(1400); const night = kinds.at(-1); await open("/", null, shown(night)); await run("K6"); await post("/given", shown({ ...night, status: "stopped" }));
  await until(() => lineOf("K6"), "the line"); await pause(4 * POLL); same([chosen()?.endsWith("/K6"), lineOf("K6").parentElement.open], [true, true], "the journal and the card");
};
cases["a chosen card with the focus has one frame, the card's own"] = async () => {
  sized(1400); await open("/", null, shown(three, one)); await run("A2"); const button = cardOf("A2"), card = button.closest(".deal"), outlined = () => [card, ...card.querySelectorAll("*")].filter(e => win.getComputedStyle(e).outlineStyle !== "none");
  button.blur(); same(outlined().length, 0, "with no focus"); button.focus({ focusVisible: true }); same([outlined().length, outlined()[0] === card, win.getComputedStyle(card).outlineOffset], [1, true, "-1px"], "with it");
  const link = card.querySelector("a"); link.focus({ focusVisible: true }); same([outlined().length, outlined()[0] === link], [1, true], "a link has its own");
};
cases["a command with no description is in the tooltip of what the card is at"] = async () => {
  sized(1400); await open("/", null, shown({ ...one, last: "выполняет команду", command: "sed -i x" }, { ...one, id: "A3", last: "Run the suite", command: "" }));
  same(["A2", "A3"].map(id => cardOf(id).querySelector(".last")).map(e => [e.textContent, e.title]), [["выполняет команду", "sed -i x"], ["Run the suite", ""]], "the lines");
};
cases["the tooltip of the graph tells a task's pull request in the same words"] = async () => {
  sized(1400); const { graph } = given, pull = { number: 1234, title: "p", url: "https://example.com/pull/1234", state: "red", now: true };
  // The runs' answer tells the links too, and the later of the two answers is the one the page keeps.
  const links = Object.fromEntries(graph.nodes.map(t => [t.id, { url: null, pulls: [{ ...pull, number: 8, url: "https://example.com/pull/8" }, pull] }]));
  await open("/", null, { runs: { ...given.runs, links: { ...given.runs.links, ...links } }, graph: { ...graph, links } }); await toGraph(); await until(() => $("#blank").hidden, "the islands");
  const space = $("#space"), at = space.getBoundingClientRect(), over = (x, y) => { space.dispatchEvent(new win.PointerEvent("pointermove", { clientX: x, clientY: y, bubbles: true })); return !$("#tip").hidden; };
  let met = false; for (let y = at.top + 4; y < at.bottom && !met; y += 6) for (let x = at.left + 4; x < at.right && !met; x += 6) met = over(x, y);
  same([met, $("#tip .pulls").innerText.replace(/\s+/g, " ").trim(), $$("#tip button").length], [true, "PR #1234 проверки не прошли, исправляет текущий", 0], "the tooltip");
  const tip = $("#tip"); tip.style.left = 0; tip.style.fontSize = "14px"; same(tip.scrollWidth <= tip.clientWidth, true, "its line in its frame, in a wider type too");
};
cases["one task is as it was, and nothing that waits is not told"] = async () => {
  sized(1400); await open("/", null, shown({ ...one, waited: { near: [], all: 0 } }, { ...one, id: "A3", waited: undefined }));
  for (const id of ["A2", "A3"]) { const card = cardOf(id); same([card.querySelector("b").textContent, card.parentElement.querySelectorAll(".line").length, card.textContent.includes("ждут")], ["alone", 0, false], id);
    same(card.parentElement.querySelector(".led-by a").textContent, "#7", "its number"); }
};
for (const width of [360, 1400]) cases[`the merge-time guard is told whole on the card and in short in a row at ${width}`] = async () => {
  sized(width); const { runs } = shown(three, one), of = runs.links["shop#7"], begun = new Date(Date.now() - 3 * 6e4).toISOString(), url = "https://example.com/actions/runs/77";
  const pulls = of.pulls.map(p => p.now ? { ...p, state: "green", guard: { state: "running", since: begun, usual: [40, 525], url } } : p);
  await open("/", null, { runs: { ...runs, links: { ...runs.links, "shop#7": { ...of, pulls }, "shop#3": { ...of, pulls } } } }); const card = cardOf("A2").closest(".deal"), guard = card.querySelector(".guard");
  same([/последняя проверка перед слиянием, идёт [34] мин, обычно до 9 мин · запуск$/.test(guard.innerText.trim()), guard.querySelector("a").href], [true, url], `its words, ${guard.innerText}`);
  same([uncut(guard), edge(guard).right <= edge(card).right, guard.title.includes("вместе со свежим main")], [true, true, true], "none of it is cut");
  $("#yours h2 button").click(); const short = await until(() => $("#yours .job .guard"), "the row");
  same([short.querySelector(".rest").checkVisibility(), edge(short).right <= doc.documentElement.clientWidth, doc.documentElement.scrollWidth], [false, true, doc.documentElement.clientWidth], "in a row");
  await run("A2"); const ways = await until(() => $("#ways .guard"), "over the journal"); same(ways.checkVisibility(), true, "in sight");
  ways.dispatchEvent(new win.PointerEvent("click", { bubbles: true, pointerType: "touch" })); same([$("#hint").hidden, $("#hint").textContent], [false, ways.title], "a tap says what it is");
};
cases["the age of a guard goes on in the graph's card and over the journal with no new answer"] = async () => {
  sized(1400); const { graph } = given, begun = new Date(Date.now() - 3.2 * 6e4).toISOString(), guard = { state: "running", since: begun, usual: [null, null], url: "https://example.com/actions/runs/77" };
  const link = { url: null, pulls: [{ number: 9, title: "p", url: "https://example.com/pull/9", state: "green", now: true, guard }] }, links = { ...given.runs.links, "shop#1": link, "shop#7": link };
  await open("/", null, { runs: { ...shown(one).runs, links }, graph: { ...graph, links } }); await run("A2"); const age = () => $("#ways .guard").innerText.match(/идёт (\d+) мин/)[1];
  same(age(), "3", "over the journal"); const { Date: Real } = win; win.Date = class extends Real { constructor(...at) { super(...at.length ? at : [Real.now() + 5 * 6e4]); } };
  await until(() => age() === "8", "its next minutes"); win.Date = Real; await toGraph(); pick("shop#1"); const told = () => $("#card .guard")?.innerText ?? ""; await until(() => told().includes("идёт 3 мин"), "the graph's card");
  win.Date = class extends Real { constructor(...at) { super(...at.length ? at : [Real.now() + 5 * 6e4]); } }; await until(() => told().includes("идёт 8 мин"), "its next minutes there", 15000); win.Date = Real;
};
cases["a group whose rows have no titles keeps its own"] = async () => {
  sized(1400); await open("/", null, shown({ ...three, title: "joined", tasks: three.tasks.map(({ title, ...rest }) => rest) }));
  same([cardOf("A1").querySelector("b").textContent, cardOf("A1").parentElement.querySelectorAll(".line").length], ["joined", 0], "as before");
};
cases["a card in the graph has the server's count"] = async () => {
  sized(1400); const { graph } = given; await open("/", null, { graph: { ...graph, nodes: graph.nodes.map(t => t.id === "shop#1" ? { ...t, waited: { near, all: 7 } } : t) } });
  await toGraph(); pick("shop#1"); await until(() => $("#card").textContent.includes("ждут: 2 (7)"), "the count");
  pick("shed#1"); await until(() => $("#card h2").textContent.includes("shed#1"), "the other"); same($("#card").textContent.includes("ждут:"), false, "only a sync waits for it");
};
"""

PARTS = ("name => name.includes('at 360')", "name => !name.includes('at 360')")


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class GroupPageTests(InParts, unittest.TestCase):
    def test_the_card_of_a_group(self):
        self.hold(27, CASES, PARTS)


class RedMainTests(cases.Case):
    row, tasks, nodes = staticmethod(test_read_graph.GraphTests.row), test_read_graph.GraphTests.tasks, test_read_graph.GraphTests.nodes

    def test_a_red_main_whose_row_ends_on_paths_holds_the_rest(self):
        self.tasks(self.row(1, title="main is red; needs `a/b.yml`", group="B1"), self.row(2, group="B2"))
        nodes = self.nodes()
        self.assertEqual(
            ("main is red", "error", "main"),
            (nodes["shop#1"]["title"], nodes["shop#1"]["state"], nodes["shop#2"]["part"]))


class TitleTests(unittest.TestCase):
    PATHS = "; needs `a/b.yml`, `c/d.py`"

    def test_a_rows_title_is_without_the_paths_its_work_needs(self):
        for cell, title in (
            (f"Mend it{self.PATHS}", "Mend it"),
            ("One \\| two; needs `x`", "One | two"),
            ("It needs `x`; and more", "It needs `x`; and more")
        ):
            with self.subTest(cell):
                self.assertEqual(title, task_graph.titled(cell))

    def test_the_tasks_of_a_night_are_told_by_their_titles_alone(self):
        row = f"| 1 | A1 | 7 | Mend it{self.PATHS} | bug, medium | none | Opus | none |"
        self.assertEqual(
            {"#7": "Mend it"},
            {key: each["title"] for key, each in task_graph.told({"rows": [row]}).items()})

    def test_what_waits_is_counted_for_each_of_several_tasks(self):
        nodes = {f"shop#{n}": {
            "id": f"shop#{n}",
            "repo": "shop",
            "number": n,
            "title": "T",
            "url": None,
            "behind": behind}
                 for n, behind in ((1, {"shop#2": 1, "shop#3": 1, "shop#4": 2}), (2, {"shop#4": 1}), (3, {}), (4, {}))}
        self.assertEqual({"shop#1": 1, "shop#2": 1}, task_graph.waited(["shop#1", "shop#2"], nodes)["each"])
        self.assertNotIn("each", task_graph.waited(["shop#1"], nodes))


if __name__ == "__main__":
    unittest.main()
