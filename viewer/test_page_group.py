"""The card of a group of tasks and what waits for it, worked in a browser as test_page_memory.py works the rest of the page."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from viewer import test_page_memory as pages

CASES = r"""
const cases = {};
const many = n => `Task ${n} ${"with a title of many words ".repeat(8)}end`, home = "https://example.com/issues";
const near = [{ id: "shed#5", title: many(5), url: `${home}/5` }, { id: "shop#9", title: "ninth", url: null }];
const night = given.runs.nights[0], shown = (...groups) => ({ runs: { ...given.runs, nights: [{ ...night, groups }],
  links: { ...given.runs.links, ...Object.fromEntries([1, 2, 3].map(n => [`shop#${n}`, { url: `${home}/${n}`, pulls: given.runs.links["shop#7"].pulls.slice(0, 2) }])) } } });
const three = { id: "A1", title: [1, 2, 3].map(many).join("; "), status: "running", log: true, issues: [1, 2, 3], pr: 6, waited: { near, all: 7 },
  tasks: [1, 2, 3].map(n => ({ id: `#${n}`, title: many(n), severity: "high", kind: "bug" })) };
const one = { id: "A2", title: "alone", status: "running", log: true, issues: [7], tasks: [{ id: "#7", title: "alone", severity: "high", kind: "bug" }], waited: { near: near.slice(0, 1), all: 1 } };
const cardOf = id => $(`#runs [data-key$="/${id}"]`), sized = width => { frame.style.width = `${width}px`; };
const uncut = e => { for (let at = e; at && at !== $("#runs"); at = at.parentElement) if (at.scrollWidth > at.clientWidth + 1 || at.scrollHeight > at.clientHeight + 1 && win.getComputedStyle(at).overflowY !== "visible") return false; return true; };
for (const width of [360, 1400]) {
  cases[`three tasks have a line each, whole, at ${width}`] = async () => {
    sized(width); await open("/", null, shown(three, one)); const card = cardOf("A1"), lines = [...card.parentElement.querySelectorAll(".line")];
    same(card.querySelector("b").textContent, "3 задачи в одной работе", "what it says first");
    same(lines.map(line => line.textContent), [1, 2, 3].map(n => `#${n} ${many(n)}`), "the lines");
    same(lines.map(line => line.querySelector("a").href), [1, 2, 3].map(n => `${home}/${n}`), "the links");
    same(lines.map(line => [uncut(line), line.getBoundingClientRect().right <= doc.documentElement.clientWidth]), lines.map(() => [true, true]), "no title is cut");
    same(new Set(lines.map(line => Math.round(line.getBoundingClientRect().top))).size, 3, "one under the other");
    same([...card.parentElement.querySelectorAll("a")].map(a => a.textContent.trim().replace(/ .$/, "").slice(0, 5)).filter(text => text.startsWith("PR")), ["PR #6"], "the pull request, once");
    same(doc.documentElement.scrollWidth, doc.documentElement.clientWidth, "nothing goes sideways");
  };
  cases[`what waits is on the card and is told in words at ${width}`] = async () => {
    sized(width); await open("/", null, shown(three, one)); const count = id => [...cardOf(id).querySelectorAll("span")].find(e => /^ждут/.test(e.textContent));
    same([count("A1").textContent, count("A2").textContent], ["ждут: 2 (7)", "ждут: 1"], "the numbers");
    same(count("A1").title, `Открытых задач, которые ждут напрямую: 2, на всех уровнях: 7\nshed#5 ${many(5)}\nshop#9 ninth`, "the tooltip");
    await run("A1"); const told = $("#ways .waited"); same(told.checkVisibility(), width === 360, "a phone has them in the opened card");
    if (width === 360) { same([told.querySelector("a").href, told.querySelectorAll(".line").length], [`${home}/5`, 2], "its links");
      same(told.textContent, `Открытых задач, которые ждут напрямую: 2, на всех уровнях: 7shed#5 ${many(5)}shop#9 ninth`, "its words");
      same(told.getBoundingClientRect().right <= doc.documentElement.clientWidth, true, "in sight"); }
  };
}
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
PARTS = ("name => name.endsWith('at 360')", "name => !name.endsWith('at 360')")


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class GroupPageTests(unittest.TestCase):
    def test_the_card_of_a_group(self):
        with mock.patch.multiple(pages, CONTROLS="", CASES=CASES), ThreadPoolExecutor(len(PARTS)) as pool:
            found = {name: wrong for part in pool.map(pages.browse, PARTS) for name, wrong in part.items()}
        for name, wrong in found.items():
            with self.subTest(name):
                self.assertEqual("", wrong)
        self.assertEqual(7, len(found))


if __name__ == "__main__":
    unittest.main()
