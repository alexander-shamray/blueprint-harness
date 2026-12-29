"""The page's own version: what the foot tells, and how an open page takes a new one."""

import os
import unittest

from viewer import test_page_memory as pages, test_page_phone as phone
from viewer.test_page_fit import SHARED, given
from viewer.test_page_touch import InParts

CASES = SHARED + r"""
// A page of a version the server no longer has. What the reader does is what a real one's events say.
// Each is a version of its own, since the tab remembers over the cases what it has taken.
let versions = 0;
const newer = (more = {}) => post("/given", { ...more, runs: { ...given.runs, page: `another ${++versions}` } });
const mark = () => { win.stood = true; }, stood = () => frame.contentWindow.stood === true;
const holds = async what => { await pause(6500); same(stood(), true, `the page stays with ${what}`); };
const renewed = async () => { await until(() => !stood() && frame.contentDocument.querySelector("#view"), "the new page", 12000); win = frame.contentWindow; doc = frame.contentDocument; await ready(); };
const act = () => doc.body.dispatchEvent(new win.PointerEvent("pointerdown", { bubbles: true }));
cases["renew: a journal is taken anew at its task and its place, and once"] = async () => {
  sized(390, 800); await open(); await chosenTask(); await scroll(doc.documentElement, 900); const task = chosen(), at = top("html"), entry = () => entries().find(e => e.getBoundingClientRect().top > 70)?.textContent, was = entry();
  mark(); await newer(); await renewed(); await until(() => entries().length > 150 && Math.abs(top("html") - at) < 40, `the place ${at}`);
  same([chosen(), doc.documentElement.dataset.screen, entry()], [task, "journal", was], "where it was"); mark(); await holds("a version it has taken");
};
cases["renew: the graph is taken anew with its task, its view and its place"] = async () => {
  sized(390, 800); await open(); await toGraph(); pick("shop#1"); wheel($("#space")); await pause(400); await scroll(doc.documentElement, 300); const at = top("html"), view = camera();
  mark(); await newer(); await renewed(); await until(() => Math.abs(top("html") - at) < 3, `the place ${at}`); same([part("task"), place(), camera().dist], ["shop#1", "graph", view.dist], "where it was");
};
cases["renew: what was found is taken anew at its place"] = async () => {
  sized(390, 500); const search = given.search, [group] = search.groups; await open("/", null, { search: { ...search, groups: Array.from({ length: 30 }, () => group) } });
  await toSearch(); type($("#look"), "line"); await until(() => $$("#hits .hit").length > 40, "the hits"); $("#look").blur(); await scroll(doc.documentElement, 700); const at = top("html");
  mark(); await newer({ search: { ...search, groups: Array.from({ length: 30 }, () => group) } }); await renewed();
  await until(() => Math.abs(top("html") - at) < 3, `the place ${at}`); same([place(), $("#look").value, doc.activeElement === $("#look")], ["search", "line", false], "where it was");
};
cases["renew: a page waits while the reader types, answers, chooses or reads a menu"] = async () => {
  sized(390, 800); await open(); $("#themes").click(); await until(menu, "the menu"); mark(); await newer(); await holds("a menu"); $("#theme").hidePopover();
  $("#seek input").focus(); type($("#seek input"), "wo", "change"); act(); await holds("a word begun"); $("#seek input").value = ""; $("#seek input").blur();
  win.getSelection().selectAllChildren($("h1")); act(); await holds("a text selected"); win.getSelection().removeAllRanges(); await renewed();
};
cases["renew: an answer that was not sent holds the page"] = async () => {
  sized(390, 800); await open("/", { drafts: { [`${given.runs.yours.desk.run}/Q1`]: { text: "a", day: "", title: "t" } } }); if (!localStorage.getItem("viewer").includes('"text":"a"')) throw new Error("no draft"); mark(); await newer(); await holds("a draft");
};
cases["renew: an answer written anew after it was sent holds the page, and one that was only sent does not"] = async () => {
  const draft = { text: "a", day: "", title: "t", typed: 1, went: 2 }, key = `${given.runs.yours.desk.run}/Q1`;
  sized(390, 800); await open("/", { drafts: { [key]: { ...draft, typed: 3 } } }); mark(); await newer(); await holds("a new answer");
  await open("/", { drafts: { [key]: draft } }); mark(); await newer(); await renewed();
};
cases["renew: an entry the reader unfolded holds the page until it is folded"] = async () => {
  sized(390, 800); await open(); await chosenTask(); const fold = $('#log .entry:not([data-kind="error"]) details'); fold.open = true;
  mark(); await newer(); await holds("an unfolded entry"); fold.open = false; await renewed();
};
cases["renew: a tab that can keep nothing takes no version, and one of the same version stays"] = async () => {
  sized(390, 800); await open("/?full"); mark(); await newer(); await holds("no storage"); await open(); mark(); await holds("its own version");
};
cases["foot: the version stands under the list, and a tap on it tells the window"] = async () => {
  for (const [width, height] of [[390, 800], [820, 700]]) { sized(width, height); await open(); const foot = $("#version"); same(/^версия [0-9a-f]{7}$/.test(foot.textContent), true, "the version");
    foot.click(); same(foot.textContent.includes(` · окно ${width} × ${height} · экран `), true, foot.textContent); sized(width - 20, height); await until(() => foot.textContent.includes(`окно ${width - 20} ×`), "the window it is now"); foot.click(); same(foot.textContent.includes("окно"), false, "put away"); }
};
"""


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class RenewPageTests(InParts, unittest.TestCase):
    maxDiff = None

    def test_an_open_page_takes_a_new_version_at_a_quiet_moment(self):
        parts = (
            "name => /journal|version stands/.test(name)",
            "name => /waits|graph is|only sent/.test(name)",
            "name => !/journal|version stands|waits|graph is|only sent/.test(name)")
        self.hold(9, CASES, parts, handler=phone.handler, given=given)


if __name__ == "__main__":
    unittest.main()
