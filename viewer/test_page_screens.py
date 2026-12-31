"""The screens of a phone, which scrolls the page alone: the list, the journal a tap opens and the search, and the way back."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from viewer import test_page_memory as pages
from viewer.test_page_phone import handler

CASES = r"""
const cases = {}, WIDTHS = [360, 412, 430];
const sized = (width, height = 800) => { frame.style.width = `${width}px`; frame.style.height = `${height}px`; };
const shown = e => e.checkVisibility({ visibilityProperty: true }) && e.getBoundingClientRect().width > 0;
const known = e => `${e.tagName}#${e.id}.${e.className} ${e.textContent.slice(0, 30)}`;
const page = () => doc.documentElement, at = () => Math.round(win.scrollY), tall = () => page().scrollHeight - page().clientHeight;
const goes = async top => { win.scrollTo(0, top); await pause(80); };
const row = name => $(`#runs [data-key$="/${name}"]`);
const tap = async e => { const { left, top, width, height } = e.getBoundingClientRect(), x = left + width / 2, y = top + height / 2, met = doc.elementFromPoint(x, y);
  same(e.contains(met), true, `the finger meets ${known(e)}`); met.dispatchEvent(new win.PointerEvent("click", { pointerType: "touch", clientX: x, clientY: y, bubbles: true, cancelable: true })); await pause(80); };
const screen = () => ["list", "log", "lookup", "graph"].filter(id => shown($(`#${id}`)));
const whole = () => until(() => entries().length >= 150, "the log");
// The row is brought to the middle, so that the list has a place of its own to come back to.
const opens = async name => { row(name).scrollIntoView({ block: "center" }); await pause(80); const was = at(); await tap(row(name)); await whole(); await pause(80); return was; };
const inner = () => $$("body *").filter(e => shown(e) && !e.closest("#graph") && !e.matches("textarea") && e.scrollHeight > e.clientHeight + 1 && ["auto", "scroll"].includes(win.getComputedStyle(e).overflowY));
const entryAt = () => { const y = $("#top").getBoundingClientRect().bottom + 2, e = entries().find(each => each.getBoundingClientRect().bottom > y); return [e.textContent, e.getBoundingClientRect().top]; };
// The page scrolls by whole pixels and what grows need not be of them, so a place kept is one within a pixel of `was`.
const kept = was => { const now = entryAt(); return now[0] === was[0] && Math.abs(now[1] - was[1]) < 1 ? was : now; };

cases["only the page scrolls in the list, the journal and the search"] = async () => {
  for (const width of WIDTHS) { sized(width); await open(); same(inner().map(known), [], `the list at ${width}`); same([screen(), tall() > 400], [["list"], true], `the list alone at ${width}`);
    $("#resources > summary").click(); $("#runs button.num").click(); await pause(80); same(inner().map(known), [], `the list unfolded at ${width}`);
    await opens("A9"); same([inner().map(known), screen(), tall() > 400], [[], ["log"], true], `the journal at ${width}`);
    await toSearch(); type($("#look"), "line"); await until(() => $$("#hits .hit").length, "the hits"); same([inner().map(known), screen()], [[], ["lookup"]], `the search at ${width}`); }
};
cases["no text is cut at an edge at any place of the list"] = async () => {
  for (const width of WIDTHS) { sized(width); await open(); $("#runs button.num").click(); await pause(80);
    // A title past three lines ends in an ellipsis, and a tap unfolds it.
    const boxes = $$("#list, #list *").filter(e => shown(e) && !e.matches('.job > .name[aria-expanded="false"]')), cut = boxes.filter(e => win.getComputedStyle(e).overflowY !== "visible" && e.scrollHeight > e.clientHeight + 1); same(cut.map(known), [], `cut from below at ${width}`);
    for (let top = 0; top <= tall(); top += 400) { await goes(top); const out = $$("#list .task, #list h2, #list .job").filter(shown).filter(e => { const { left, right } = e.getBoundingClientRect(); return left < -0.5 || right > width + 0.5; });
      same(out.map(known), [], `past the edge at ${width}, ${top} down`); } }
};
cases["a tap opens the journal from its top, and Back returns to the same place of the list"] = async () => {
  for (const width of WIDTHS) for (const back of ["the phone's", "the page's"]) { sized(width); await open(); const was = await opens("A20"); same(was > 200, true, "down the list");
    same([screen(), at(), chosen().endsWith("/A20"), $("#whose").textContent], [["log"], 0, true, "task 20"], `opened at ${width}`);
    await goes(700); if (back === "the phone's") win.history.back(); else await tap($("#back")); await until(() => screen()[0] === "list", "the list"); await pause(80);
    same(at(), was, `${back} Back at ${width}`); }
};
cases["another task's journal is from its top too, and the way back is a step at a time"] = async () => {
  sized(390); await open(); await opens("A20"); await goes(900); await tap($("#back")); const was = await opens("A25"); same([at(), $("#whose").textContent], [0, "task 25"], "the second");
  win.history.back(); await until(() => screen()[0] === "list", "the list"); await pause(80); same(at(), was, "the list"); await pause(3 * POLL); same(at(), was, "after an answer");
};
cases["the newest line is followed, and a place read is kept as new ones come"] = async () => {
  sized(390); await open(); await opens("A3"); const more = [...given.log, { kind: "say", title: "", text: "the newest" }]; await post("/given", { log: more });
  await until(() => entries()[0].textContent.includes("the newest"), "the line"); await pause(80); same([at(), $("#follow").checked, shown(entries()[0])], [0, true, true], "followed");
  await goes(1200); same($("#follow").checked, false, "no longer"); const read = entryAt(); await post("/given", { log: [...more, { kind: "say", title: "", text: "later still" }] });
  await until(() => entries()[0].textContent.includes("later still"), "the next"); await pause(80); same(kept(read), read, "the place read");
};
cases["the selects of the journal are one line until asked for"] = async () => {
  for (const width of WIDTHS) { sized(width); await open(); await opens("A2"); const all = ["#agent", "#kind", "#search", "#follow"], inSight = () => all.map(id => shown($(id)));
    same([inSight(), $("#sifts").ariaExpanded, $("#sifts").textContent], [[false, false, false, false], "false", "сама задача · всё"], `folded at ${width}`);
    await tap($("#sifts")); same([inSight(), $("#sifts").ariaExpanded], [[true, true, true, true], "true"], "unfolded"); type($("#kind"), "tool", "change"); type($("#search"), "command 30"); await pause(400);
    await tap($("#sifts")); same([inSight().includes(true), $("#sifts").textContent.endsWith("· «command 30»"), $("#sifts").textContent.includes($("#kind").selectedOptions[0].text)], [false, true, true], "what it is sifted by"); }
};
cases["the search is a screen from its top, a hit opens the journal at its entry, and Back returns to the hits and to the list"] = async () => {
  sized(390); await open(); await goes(500); const was = at(); await toSearch(); same([screen(), at()], [["lookup"], 0], "opened"); type($("#look"), "line"); const hit = await until(() => $$("#hits .hit")[1], "the hits");
  await tap(hit); await until(() => $(".entry.at"), "the entry"); await pause(80); const { top, bottom } = $(".entry.at").getBoundingClientRect(); same([screen(), top >= $("#top").getBoundingClientRect().bottom - 1, bottom > 0 && top < 800], [["log"], true, true], "the entry in sight");
  win.history.back(); await until(() => screen()[0] === "lookup", "the hits again"); same($$("#hits .hit").length, 2, "the same hits");
  await tap($("#back")); await until(() => screen()[0] === "list", "the list"); await pause(80); same(at(), was, "where the list was");
};
cases["a journal opened by its address, and one read over a reload, go back to the list"] = async () => {
  sized(390); await open(); await opens("A4"); await goes(1000); const read = entryAt(); await reload(); await whole(); await pause(80); same([screen(), kept(read)], [["log"], read], "after a reload");
  const hash = win.location.hash; await open(`/${hash}`); await whole(); same([screen(), win.history.state], [["log"], 0], "by the address"); await tap($("#back")); same([screen(), at()], [["list"], 0], "the list");
  await reload(); await pause(80); same(screen(), ["list"], "the list over a reload");
  await open(`/${hash.replace("#journal", "#log")}`); await whole(); same([screen(), chosen().endsWith("/A4")], [["log"], true], "by a wide window's address"); await tap($("#back")); same(screen(), ["list"], "the list again");
  sized(900); await open(`/${hash.replace("#journal", "#log")}`); await whole(); sized(390); await pause(80); same(screen(), ["list"], "a wide window made narrow");
  await opens("A7"); win.history.back(); await until(() => screen()[0] === "list", "the list, and not the journal of the address"); await reload(); await pause(80); same(screen(), ["list"], "and over a reload");
};
cases["the signs of the head stand over each screen, and the count of agents leads to its card from any"] = async () => {
  sized(390); const red = [{ id: "shop#9", title: "main is red", url: "https://example.com/9", ready: 2 }], signs = () => ["red", "data", "pool", "mine"].filter(id => shown($(`#${id}`)));
  for (const enters of [() => {}, () => opens("A9"), toSearch]) { await open("/", null, { runs: { ...given.runs, red } }); await enters(); same(signs(), ["red", "data", "pool", "mine"], `over ${screen()}`);
    await tap($("#pool")); const { top, bottom } = $('[data-key="card/agents"]').getBoundingClientRect(); same([screen(), bottom > 0 && top < 800], [["list"], true], "the card"); }
};
cases["what grows over the list or the journal moves neither from what is read"] = async () => {
  sized(390); const { runs } = given, red = ["shop#9", "shed#9"].map(id => ({ id, title: "main is red", url: "https://example.com/9", ready: 2 })), tells = () => until(() => shown($("#red")), "the red line");
  const over = name => row(name).getBoundingClientRect().top, near = was => Math.abs(over("A20") - was) <= 1;
  await open(); await opens("A20"); win.history.back(); await until(() => screen()[0] === "list", "the list"); await pause(80); const was = over("A20"); await tap(row("A20")); await whole(); await goes(1200); const read = entryAt();
  await post("/given", { runs: { ...runs, red } }); await tells(); await pause(80); same(kept(read), read, "the entry, a red line over it");
  const real = win.fetch, head = $("#log").offsetTop; win.fetch = async () => { throw new TypeError("Failed to fetch"); }; await until(() => $("#lost").textContent, "the word"); await pause(80);
  same([$("#log").offsetTop > head, kept(read)], [true, read], "the entry, with no connection"); win.fetch = real; await until(() => !$("#lost").textContent, "the connection"); await pause(80); same(kept(read), read, "and with one again");
  await tap($("#back")); await until(() => screen()[0] === "list", "the list"); await pause(80); same(near(was), true, "the row Back returns to");
  await post("/given", { runs }); await until(() => !shown($("#red")), "no red line"); await pause(80); same(near(was), true, "the row, the line gone");
};
cases["the title in a row of a night has a line of its own"] = async () => {
  for (const width of WIDTHS) { sized(width); await open(); const e = row("A7"), title = e.querySelector(".top b").getBoundingClientRect(), line = e.querySelector(".top").getBoundingClientRect();
    const others = $$(".top > :not(b)", e).filter(shown).map(each => each.getBoundingClientRect().bottom); same([Math.round(title.width - line.width), others.length > 0, others.every(bottom => bottom <= title.top + 0.5)], [0, true, true], `at ${width}`); }
};
cases["a window that grows past a phone, and shrinks back, keeps the entry read"] = async () => {
  sized(390); await open(); await opens("A5"); await goes(1500); const [text] = entryAt(); await pause(700);
  sized(900); await pause(200); const box = $("#log"), first = () => entries().find(e => e.getBoundingClientRect().bottom > box.getBoundingClientRect().top + 2).textContent; same([screen(), first()], [["list", "log"], text], "wide");
  sized(390); await pause(200); same([screen(), entryAt()[0]], [["log"], text], "and narrow");
};
// A poll's answer, a save or a scroll may come once the width is another and before the page is told so.
for (const [what, comes] of [["a save", () => win.write()], ["a scroll", () => { for (const e of [doc, $("#log")]) e.dispatchEvent(new win.Event("scroll")); }]])
  cases[`${what} between a new width and its word keeps the entry read`] = async () => {
    sized(390); await open(); await opens("A5"); await pause(400); await goes(1500); await pause(120); const [text] = entryAt(), box = $("#log");
    sized(900); comes(); await pause(200); same([entries().find(e => e.getBoundingClientRect().bottom > box.getBoundingClientRect().top + 2).textContent, $("#follow").checked], [text, false], "wide");
    sized(390); comes(); await pause(200); same([entryAt()[0], $("#follow").checked], [text, false], "and narrow");
  };
cases["from 600 px on the list and the journal stand side by side, each with its own scroll"] = async () => {
  for (const width of [600, 1400]) { sized(width); await open(); await run("A9"); const has = id => shown($(id));
    same([screen(), ["#back", "#whose", "#sifts"].map(has), ["#agent", "#kind", "#search", "#follow", "#top h1"].map(has), $("#log").scrollHeight > $("#log").clientHeight, tall(), win.location.hash.startsWith("#log&")],
      [["list", "log"], [false, false, false], [true, true, true, true, true], true, 0, true], `at ${width}`); }
};
"""

# In two parts that share nothing, each with a browser and a server of its own.
PARTS = ("name => /^(a tap|no text|only)/.test(name)", "name => !/^(a tap|no text|only)/.test(name)")


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class ScreensPageTests(unittest.TestCase):
    def test_the_screens_of_a_phone(self):
        with mock.patch.multiple(pages, handler=handler, CONTROLS="", CASES=CASES):
            with ThreadPoolExecutor(len(PARTS)) as pool:
                found = {name: wrong for part in pool.map(pages.browse, PARTS) for name, wrong in part.items()}
        for name, wrong in found.items():
            with self.subTest(name):
                self.assertEqual("", wrong)
        self.assertEqual(15, len(found))


if __name__ == "__main__":
    unittest.main()
