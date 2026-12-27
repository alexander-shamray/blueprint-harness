"""The card of a group of tasks and what waits for it, worked in a browser as test_page_memory.py works the rest of the page."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from viewer import test_page_memory as pages
from viewer import test_run_viewer as base
from viewer.run_viewer import task_graph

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
    same([...card.parentElement.querySelectorAll("a")].map(a => a.textContent.trim().replace(/ .$/, "").slice(0, 5)).filter(text => text.startsWith("PR")), ["PR #6"], "the pull request, once");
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
const edge = e => e.getBoundingClientRect(), PATHS = "; needs `a/b.yml`, `c/d.py`";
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
  const known = "2026-01-02T00:00:00+00:00", { runs } = shown({ ...one, log: false }); sized(360); await open("/", null, { runs: { ...runs, links: { ...runs.links, "shop#7": { ...runs.links["shop#7"], known } } } });
  const age = $("#runs .deal .pulls small"); age.dispatchEvent(new win.PointerEvent("click", { bubbles: true, pointerType: "touch" }));
  same([$("#hint").hidden, $("#hint").textContent], [false, age.title], "the tooltip");
};
cases["no title holds the paths its work needs"] = async () => {
  sized(1400); const { search } = given, group = { ...three, title: [1, 2, 3].map(n => many(n) + PATHS).join("; "), tasks: three.tasks.map(({ title, ...rest }) => rest) }, lone = { ...one, title: `alone${PATHS}` };
  await open("/", null, { ...shown(group, lone), search: { ...search, groups: search.groups.map(g => ({ ...g, title: `found${PATHS}` })) } });
  same([cardOf("A1"), cardOf("A2")].map(card => card.querySelector("b").title), [[1, 2, 3].map(many).join("; "), "alone"], "the cards'"); await run("A2"); same($("#whose").textContent, "alone", "over the journal");
  await toSearch(); type($("#look"), "line"); await until(() => $$("#hits .hit").length, "the hits"); same([$("#hits h2").textContent.includes("found"), $("#hits").textContent.includes("; needs")], [true, false], "what was found");
};
cases["one task is as it was, and nothing that waits is not told"] = async () => {
  sized(1400); await open("/", null, shown({ ...one, waited: { near: [], all: 0 } }, { ...one, id: "A3", waited: undefined }));
  for (const id of ["A2", "A3"]) { const card = cardOf(id); same([card.querySelector("b").textContent, card.parentElement.querySelectorAll(".line").length, card.textContent.includes("ждут")], ["alone", 0, false], id);
    same(card.parentElement.querySelector(".led-by a").textContent, "#7", "its number"); }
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

# In parts that share nothing, each with a browser and a server of its own.
PARTS = ("name => name.includes('at 360')", "name => !name.includes('at 360')")


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class GroupPageTests(unittest.TestCase):
    def test_the_card_of_a_group(self):
        with mock.patch.multiple(pages, CONTROLS="", CASES=CASES), ThreadPoolExecutor(len(PARTS)) as pool:
            found = {name: wrong for part in pool.map(pages.browse, PARTS) for name, wrong in part.items()}
        for name, wrong in found.items():
            with self.subTest(name):
                self.assertEqual("", wrong)
        self.assertEqual(14, len(found))


class RedMainTests(base.Case):
    row, tasks, nodes = staticmethod(base.GraphTests.row), base.GraphTests.tasks, base.GraphTests.nodes

    def test_a_red_main_whose_row_ends_on_paths_holds_the_rest(self):
        self.tasks(self.row(1, title="main is red; needs `a/b.yml`", group="B1"), self.row(2, group="B2"))
        nodes = self.nodes()
        self.assertEqual(("main is red", "error", "main"), (nodes["shop#1"]["title"], nodes["shop#1"]["state"], nodes["shop#2"]["part"]))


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
