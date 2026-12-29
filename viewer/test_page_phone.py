"""The page as a phone shows it, worked in a browser as test_page_memory.py works the rest of it."""

import json
import os
import re
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from viewer import test_page_memory as pages
from viewer.test_page_answers import DESK, ITEM, REPLY


def handler(runs, port, script, done, made=pages.handler):
    """The page as by the phone's name, with no token, and with the rules of a finger, which no desktop's browser has."""
    class Handler(made(runs, port, script, done)):
        def _send(self, status, kind, body, policy="default-src 'none'", keep=False):
            if kind == "text/html" and self.path != "/suite":
                text = body.decode()
                assert "(pointer: coarse)" in text
                body = re.sub('const TOKEN = "[^"]*"', 'const TOKEN = ""', text.replace("(pointer: coarse)", "all")).encode()
            super()._send(status, kind, body, policy, keep)

    return Handler


CASES = r"""
const cases = {};
const sized = (width, height = 800) => { frame.style.width = `${width}px`; frame.style.height = `${height}px`; };
const seen = e => e.checkVisibility({ visibilityProperty: true }) && e.getBoundingClientRect().width > 0;
const known = e => `${e.tagName}#${e.id}.${e.className} ${e.textContent.slice(0, 30)}`;
const LONG = "x".repeat(400);
// The head with what its numbers lack told under them.
const lacking = () => { const [run, ...rest] = given.runs.conducts; return { ...given.runs, conducts: [{ ...run, counts: { ...run.counts, unread: ["a-much-longer-shop-frontend"],
  stale: { at: new Date(Date.now() - 2e6).toISOString(), repos: ["blueprint-harness", "a-much-longer-shop-backend"] } } }, ...rest] }; };
const wordy = [{ kind: "say", title: "", text: LONG }, { kind: "tool", tool: "Bash", title: LONG, text: LONG }, ...given.log];
// Each page with all it can unfold.
const PAGES = {
  list: async () => { await open("/", null, { log: wordy, runs: lacking() }); same($$("#runs .lack").length, 2, "what the numbers lack"); $("#data").click(); $("#yours h2 button").click(); $("#yours .name").click(); $("#runs button.num").click(); $("#runs .job .name").click(); $("#runs .led-by .pulls button").click(); $("#resources .cap button").click(); },
  journal: async () => { await open("/", null, { log: wordy }); await run(); for (const e of $$("#log summary")) e.click(); $("#ways .pulls button").click(); },
  search: async () => { await open(); await toSearch(); type($("#look"), "line"); await until(() => $$("#hits .hit").length, "the hits"); },
  graph: async () => { const { graph } = given; await open("/", null, { graph: { ...graph, links: { ...graph.links, "shop#1": graph.links["shop#7"] } } });
    await toGraph(); pick("shop#1"); $("#card .pulls button").click(); $("#filters").click(); $("#help").click(); },
  theme: async () => { await open(); $("#themes").click(); await until(menu, "the menu"); },
};
for (const [name, enters] of Object.entries(PAGES)) {
  cases[`nothing of the ${name} goes sideways`] = async () => {
    for (const width of [360, 390, 430]) { sized(width); await enters(); await pause(60);
      const { scrollWidth, clientWidth } = doc.documentElement; same(scrollWidth, clientWidth, `the page at ${width}`);
      const wide = $$("body *").filter(e => seen(e) && e.id !== "space" && e.scrollWidth > e.clientWidth + 1 && ["auto", "scroll"].includes(win.getComputedStyle(e).overflowX));
      same(wide.map(known), [], `what scrolls at ${width}`);
      const out = $$(CONTROL).filter(e => seen(e) && (e.getBoundingClientRect().right > clientWidth + 0.5 || e.getBoundingClientRect().left < -0.5)); same(out.map(known), [], `past the edge at ${width}`); }
  };
  cases[`a finger meets each control of the ${name}`] = async () => {
    for (const width of [360, 820]) { sized(width); await enters(); await pause(60);
      const small = $$(CONTROL).filter(seen).filter(e => { const { width, height } = (e.matches("[type=checkbox], [type=radio]") ? e.closest("label") : e).getBoundingClientRect();
        return e.id !== "split" && (width < 43.9 || height < 43.9); });
      same(small.map(e => `${known(e)} ${Math.round(e.offsetWidth)}x${Math.round(e.offsetHeight)}`), [], `at ${width}`); }
  };
}
cases["a task's row has its signs and number on one line, its whole title, and what it is at"] = async () => {
  for (const width of [360, 412, 720]) for (const theme of ["light", "dark"]) {
    sized(width); await open("/", { theme }, atWork()); const rows = await rowsAtWork(); same(worn(), dressed(theme), "the theme");
    same(rows.map(row => row.querySelector(".doing").textContent), ["в ревью, круг 2 · 1 ч 15 мин", "в работе · 5 мин"], `what they are at, at ${width}`);
    const lefts = new Set(), size = e => parseFloat(win.getComputedStyle(e).fontSize);
    for (const row of rows) { const [name, doing, pulls, where] = [".name", ".doing", ".pulls", ".where"].map(part => row.querySelector(part)), box = e => e.getBoundingClientRect();
      same(spread(row) <= 1, true, `one line at ${width}`);
      same([name.scrollHeight <= name.clientHeight + 1, name.scrollWidth <= name.clientWidth + 1], [true, true], `the whole title at ${width}`);
      // Beside the journal of an opened foldable the list is some 300 pixels, and a wide typeface takes a fourth line there.
      const words = doc.createRange(), most = row.closest(".tasks").offsetWidth <= 310 ? 4 : 3, lines = () => { words.selectNodeContents(name); return new Set([...words.getClientRects()].map(r => Math.round(r.top))).size; };
      same(lines() <= most, true, `${most} lines at ${width}`);
      wide(); same([name.scrollHeight <= name.clientHeight + 1, lines() <= most], [true, true], `the whole title at ${width} in a wide typeface`); doc.body.style.fontFamily = "";
      same([box(where).bottom <= box(name).top + 1, box(name).bottom <= box(doing).top + 1, box(name).bottom <= box(pulls).top + 1, size(doing) < size(name)], [true, true, true, true], `the parts under each other at ${width}`);
      lefts.add([".grade", ".kind", ".where", ".name", ".doing"].map(part => Math.round(box(row.querySelector(part)).left)).join()); }
    same(lefts.size, 1, `each part in one place at ${width}`); same(doc.documentElement.scrollWidth, doc.documentElement.clientWidth, `sideways at ${width}`);
  }
};
cases["an opened foldable has the list beside the journal"] = async () => {
  for (const width of [600, 700, 760, 820, 900]) { sized(width); await open(); await run(); const list = $("nav").getBoundingClientRect(), log = $("main").getBoundingClientRect();
    same([doc.documentElement.scrollWidth, list.right <= log.left, list.width >= 240, log.width >= 280, log.right <= width && log.right > width - 20], [width, true, true, true, true], `at ${width}`); }
};
cases["a phone scrolls the page, and a task chosen brings its journal"] = async () => {
  sized(390); await open(); same(doc.documentElement.scrollHeight > 900, true, "the page is long"); await run();
  await until(() => { const signs = $("#rest").getBoundingClientRect().bottom; return signs > 0 && Math.abs($("main").getBoundingClientRect().top - signs) < 24; }, "the journal under the signs");
};
cases["an answer is not offered, and it says where one is given"] = async () => {
  const item = { ...ITEM, reply: REPLY }; sized(390);
  await open("/", null, { runs: { ...given.runs, yours: { now: [item], dated: [], conductor: [], unsaid: [], desk: DESK } } });
  $("#yours h2 button").click(); $("#yours .name").click(); await pause(60);
  same([$$(".reply, textarea, #yours input").length, $("#yours").textContent.includes("Здесь только читают: ответьте в Telegram или с ноутбука.")], [0, true], "the card");
};
cases["what takes no answer on the laptop either says so in the same words"] = async () => {
  for (const [closed, says] of [["run", "Открытого запуска нет"], ["scope", "Этого репозитория нет в открытом запуске"], ["approve", "Здесь не одобряют"], ["hand", ""]]) {
    const item = { ...ITEM, reply: { ...REPLY, closed } }; sized(390);
    await open("/", null, { runs: { ...given.runs, yours: { now: [item], dated: [], conductor: [], unsaid: [], desk: DESK } } });
    if (!$("#yours .name")) $("#yours h2 button").click(); $("#yours .name").click(); await pause(60);
    const text = $("#yours").textContent; same([$$(".reply, textarea, #yours input").length, text.includes(says), text.includes("Здесь только читают")], [0, true, false], closed); }
};
// The frame is always in front, so what the page asks of its being there is answered for it.
const look = there => { Object.defineProperty(doc, "visibilityState", { configurable: true, value: there ? "visible" : "hidden" }); doc.dispatchEvent(new win.Event("visibilitychange", { bubbles: true })); };
const listened = () => { const asked = [], real = win.fetch; win.fetch = (...of) => { asked.push(of[0]); return real(...of); }; return asked; };
cases["nothing is asked while the page is hidden, and all of it as soon as it is back"] = async () => {
  await open(); await toGraph(); const asked = listened(); await until(() => asked.length > 3, "the polls");
  look(false); await pause(2 * POLL); asked.length = 0; await pause(6 * POLL); same(asked, [], "while hidden");
  look(true); await pause(POLL / 2); same(["/api/runs", "/api/graph"].filter(path => !asked.some(each => each.startsWith(path))), [], "on the return");
};
cases["a request that hung while the page was away is made anew"] = async () => {
  await open(); const real = win.fetch; let hung = 0;
  win.fetch = (path, { signal }) => { hung++; return new Promise((_, no) => signal.addEventListener("abort", () => no(signal.reason))); };
  await until(() => hung, "a request"); await pause(2 * POLL); const all = hung; await pause(3 * POLL); same([hung, $("#lost").textContent], [all, ""], "it hangs");
  win.fetch = real; const asked = listened(); look(false); look(true); await until(() => asked.length > 1, "another"); same($("#lost").textContent, "", "and no loss is told of");
};
cases["with no connection it says since when what it shows stands, and reads again by itself"] = async () => {
  await open(); const real = win.fetch, shown = $("#runs").textContent; win.fetch = async () => { throw new TypeError("Failed to fetch"); };
  await until(() => /Нет связи, показанное — на .*\d\d:\d\d/.test($("#lost").textContent), "the word"); const said = $("#lost").textContent; await pause(4 * POLL);
  same([$("#runs").textContent, $("#lost").textContent], [shown, said], "what is shown stays"); win.fetch = real; await until(() => !$("#lost").textContent, "the connection");
};
const finger = (name, id, x, y) => { const box = $("#space").getBoundingClientRect();
  $("#space").dispatchEvent(new win.PointerEvent(name, { pointerId: id, pointerType: "touch", clientX: box.left + x, clientY: box.top + y, bubbles: true, cancelable: true })); };
cases["one finger leaves the graph to the page, and two move it and bring it nearer"] = async () => {
  sized(390); await open(); await moved(); const before = camera();
  finger("pointerdown", 1, 100, 100); finger("pointermove", 1, 100, 200); finger("pointercancel", 1, 100, 200); await pause(60); same(camera(), before, "one finger");
  finger("pointerdown", 1, 100, 100); finger("pointerdown", 2, 200, 100); finger("pointermove", 1, 100, 150); finger("pointermove", 2, 200, 150); await pause(60);
  const near = camera(); same([JSON.stringify(near.by) !== JSON.stringify(before.by), Math.abs(near.dist - before.dist) < before.dist * 0.05], [true, true], "two together");
  finger("pointermove", 1, 50, 150); finger("pointermove", 2, 250, 150); await pause(60); same(camera().dist < near.dist * 0.7, true, "two apart");
  const after = camera(), card = $("#card").textContent; finger("pointerup", 1, 50, 150); finger("pointermove", 2, 100, 300); finger("pointerup", 2, 100, 300); await pause(60); same([camera(), $("#card").textContent], [after, card], "the one left");
};
cases["two fingers are kept from the browser, and one is not"] = async () => {
  await open(); await toGraph();
  const kept = many => { const all = Array.from({ length: many }, (_, identifier) => new win.Touch({ identifier, target: $("#space"), clientX: 9, clientY: 9 }));
    return !$("#space").dispatchEvent(new win.TouchEvent("touchmove", { touches: all, cancelable: true, bubbles: true })); };
  same([kept(1), kept(2), win.getComputedStyle($("#space")).touchAction], [false, true, "pan-x pan-y"], "whose they are");
};
cases["a tap picks a task and shows a title"] = async () => {
  sized(390); await open(); await toGraph(); $("#space").scrollIntoView(); const box = $("#space").getBoundingClientRect(); const none = $("#card").textContent; let picked = false;
  for (let y = 10; y < box.height && !picked; y += 12) for (let x = 10; x < box.width - 60 && !picked; x += 12) { finger("pointerdown", 1, x, y); finger("pointerup", 1, x, y); picked = $("#card").textContent !== none; }
  same(picked, true, "a task");
  const of = doc.createElement("span"); of.title = "what it is"; $("#graph").append(of); of.dispatchEvent(new win.PointerEvent("click", { pointerType: "touch", bubbles: true, cancelable: true })); same([$("#hint").hidden, $("#hint").textContent], [false, of.title], "the title");
  doc.body.dispatchEvent(new win.PointerEvent("click", { pointerType: "touch", bubbles: true })); same($("#hint").hidden, true, "put away");
};
cases["the bar over an installed page has the colour of the theme chosen"] = async () => {
  await open(); const bars = () => $$('[name="theme-color"]').map(bar => win.matchMedia(bar.media).matches), dark = win.matchMedia("(prefers-color-scheme: dark)").matches;
  same(bars(), [!dark, dark], "the system's");
  for (const [name, wanted] of [["dark", [false, true]], ["light", [true, false]], ["system", [!dark, dark]]]) { $(`#theme [value=${name}]`).click(); same(bars(), wanted, name); }
};
cases["the bar stays at the top as the page goes under it, in either density"] = async () => {
  for (const density of ["roomy", "tight"]) { sized(390); await open("/", { density }); const tall = $("#top").offsetHeight; win.scrollTo(0, 500); await pause(60);
    same([win.scrollY > 400, Math.round($("#top").getBoundingClientRect().top), $("#top").offsetHeight], [true, 0, tall], density);
    const { width, left, bottom } = $("#themes").getBoundingClientRect(); same(doc.elementFromPoint(left + width / 2, bottom - 8).closest("button")?.id, "themes", "nothing over it"); }
};
cases["the page may read what it is installed by"] = async () => {
  await open(); const refused = []; doc.addEventListener("securitypolicyviolation", e => refused.push(e.blockedURI));
  same([$("[rel=manifest]").crossOrigin, $("[name=viewport]").content.includes("viewport-fit=cover")], ["use-credentials", true], "the head");
  const told = await (await win.fetch($("[rel=manifest]").href)).json();
  for (const src of [...told.icons.map(icon => icon.src), $("[rel=icon]").href, $("[rel=apple-touch-icon]").href]) { const image = doc.createElement("img"); image.src = src; await image.decode(); same(image.naturalWidth >= 180, true, src); }
  const other = doc.createElement("img"); other.src = "https://example.com/x.png"; await until(() => refused.length, "a refusal"); same(refused, ["https://example.com/x.png"], "another host's");
};
"""
CONTROL = "const CONTROL = 'button, input, select, textarea, summary, a, [tabindex]:not(#log, #hits, #scene, #space)';"

# In parts that share nothing, each with a browser and a server of its own.
PARTS = (
    "name => /^nothing of/.test(name)",
    "name => /^a finger/.test(name)",
    "name => !/^(nothing of|a finger)/.test(name)")


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class PhonePageTests(unittest.TestCase):
    def test_the_page_on_a_phone(self):
        told = CONTROL + "".join(f"const {name} = {json.dumps(value)};" for name, value in (
            ("ITEM", ITEM),
            ("REPLY", REPLY),
            ("DESK", DESK)))
        with mock.patch.multiple(pages, handler=handler, CONTROLS=told, CASES=CASES):
            with ThreadPoolExecutor(len(PARTS)) as pool:
                found = {name: wrong for part in pool.map(pages.browse, PARTS) for name, wrong in part.items()}
        for name, wrong in found.items():
            with self.subTest(name):
                self.assertEqual("", wrong)
        self.assertEqual(24, len(found))


if __name__ == "__main__":
    unittest.main()
