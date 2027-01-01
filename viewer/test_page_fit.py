"""The page on two phones: a tall one, and a foldable closed and opened, each upright and on its side.

What a picture showed wrong is held by a measure of the page as it is laid out, never by comparing pictures. The system's
larger type reaches a page as a narrower window, so each size is measured again a third narrower.
"""

import copy
import json
import os
import unittest

from viewer import draw_pictures, test_page_memory as pages, test_page_phone as phone
from viewer.test_page_answers import DESK, REPLY
from viewer.test_page_touch import InParts

SIZES = {
    "tall": (412, 915),
    "tall on its side": (915, 412),
    "folded": (344, 882),
    "folded on its side": (882, 344),
    "opened": (690, 829),
    "opened on its side": (829, 690),
    "narrow opened": (600, 760),
    "wide opened": (760, 860)}
LARGER = {f"{name}, larger type": (round(width / 1.3), round(height / 1.3)) for name, (width, height) in SIZES.items()}


def made():
    """The made-up run of the pictures, with a group of three tasks, a question for the owner and a journal that scrolls."""
    answers = draw_pictures.made_up()
    runs = answers["runs"]
    group = next(night for night in runs["nights"] if night["repo"] == "yard")["groups"][0]
    title = "Повторная отправка письма о возврате, когда почтовый сервер отвечает отказом дольше часа подряд"
    group["tasks"].append({**group["tasks"][0], "id": "#8", "title": title, "severity": "low"})
    group["issues"].append(8)
    runs["tasks"]["yard#8"] = {
        "title": title,
        "severity": "low",
        "kind": "bug",
        "url": "https://example.com/8",
        "why": ""}
    busy = runs["conducts"][0]["counts"]["busy"]
    runs["conducts"][0]["counts"]["busy"] = [*busy, "yard#8"]
    # A /deps night beside the other one of its repository, and one alone, with a line of every state the page words.
    states = ("person", "repair", "prepare", "given", "rerun", "checks", "rebase", "young", "waits", "new", "merged")
    pulls = [{
        "number": 1390 + n,
        "title": "bump @a-long-scope/and-a-longer-package-name from 10.14.0-preview.1 to 10.16.0 in /src/Admin.Web",
        "url": f"https://example.com/pull/{1390 + n}",
        "state": state,
        "why": "said by the night",
        "issue": {"number": 7, "url": "https://example.com/7"} if state == "repair" else None}
             for n, state in enumerate(states)]
    runs["nights"] += [{
        "repo": repo,
        "run": "20270101-101210",
        "open": True,
        "started": runs["nights"][0]["started"],
        "counts": None,
        "deps": pulls,
        "groups": []} for repo in ("yard", "a-much-longer-shop-frontend")]
    question = "Какой шлюз берём для оплаты картой? Старый закрывают в мае, новый просит договор и проверку магазина."
    runs["yours"]["now"][0].update(question=question, reply=REPLY)
    runs["yours"]["desk"] = DESK
    answers["log"] = [*answers["log"], *({"kind": "say", "title": "", "text": f"Запись {n}"} for n in range(150))]
    return answers


# Made before a case puts it in the place of what the other suites are given, which the pictures' run takes its search from.
GIVEN = made()


def given():
    return copy.deepcopy(GIVEN)


# What the cases of the page's version take as well.
SHARED = r"""
const cases = {};
const sized = (width, height) => { frame.style.width = `${width}px`; frame.style.height = `${height}px`; };
const seen = e => e.checkVisibility({ visibilityProperty: true }) && e.getBoundingClientRect().width > 0;
const known = e => `${e.tagName}#${e.id}.${e.className} ${e.textContent.trim().slice(0, 40)}`;
const CONTROL = "button, input, select, textarea, summary, a, [tabindex]:not(#log, #hits, #scene, #space, #split)";
const style = e => win.getComputedStyle(e), figure = name => button("#runs", name);
const chosenTask = async () => { $('#runs .task:not([data-key^="conduct"])').click(); await until(() => entries().length > 150, "the journal"); };
"""

CASES = SHARED + r"""
// Each screen of the page, from the list as it opens.
const SCREENS = {
  "the list": async () => {},
  "what is at work": async () => { figure("в работе").click(); await until(() => $("#runs .job .name"), "the rows"); $("#runs .job .name").click(); },
  "what stands": async () => { figure("стоят").click(); (await until(() => $("#runs .reasons .chip"), "the reasons")).click(); },
  "the owner's question": async () => { $("#yours h2 button").click(); $("#yours .name").click(); },
  "the resources": async () => { $("#resources").open = true; for (const b of $$("#resources .cap button")) b.click(); },
  "the sources": async () => { $("#data").click(); },
  "the menu": async () => { $("#themes").click(); await until(menu, "the menu"); },
  "a journal": chosenTask,
  "a journal's filters": async () => { await chosenTask(); if (seen($("#sifts"))) $("#sifts").click(); },
  "the search": async () => { await toSearch(); type($("#look"), "line"); await until(() => $$("#hits .hit").length, "the hits"); },
  "the graph": toGraph,
  "the graph's filters": async () => { await toGraph(); $("#filters")?.click(); },
  "a task's card": async () => { await toGraph(); pick("shop#1"); },
};
// The lines a text stands in, by where each begins, and how wide the widest is.
const lines = range => { const at = new Map(); for (const { top, left, right } of range.getClientRects()) if (right > left) { const line = [...at.keys()].find(y => Math.abs(y - top) < 4) ?? top, was = at.get(line) ?? [left, right]; at.set(line, [Math.min(was[0], left), Math.max(was[1], right)]); }
  return [...at.values()].map(([left, right]) => right - left); };
const LEAST = 100, SCROLLS = ["auto", "scroll"];
function faults(name) {
  const wrong = [], tell = (what, of) => { for (const e of of) wrong.push(`${name}: ${what}: ${e}`); }, { clientWidth, clientHeight, scrollWidth } = doc.documentElement;
  const texts = [], walk = doc.createTreeWalker(doc.body, 4); while (walk.nextNode()) if (walk.currentNode.data.trim() && !walk.currentNode.parentElement.closest("option, script, style") && seen(walk.currentNode.parentElement)) texts.push(walk.currentNode);
  const range = doc.createRange(), narrow = [], broken = [], out = [];
  for (const text of texts) { const e = text.parentElement; range.selectNodeContents(text); const each = lines(range);
    if (each.length > 2 && Math.max(...each) < LEAST && !e.closest("pre")) narrow.push(known(e));
    for (const word of text.data.matchAll(/\S+/g)) { const [, before, letters] = /^(\p{P}*)(\p{L}{2,20})\p{P}*$/u.exec(word[0]) ?? []; if (!letters) continue; const from = word.index + before.length; range.setStart(text, from); range.setEnd(text, from + letters.length); if (lines(range).length > 1) broken.push(`${word[0]} in ${known(e)}`); }
    // What is cut on purpose is measured by its own box.
    range.selectNodeContents(text); const cut = e.closest(".last, .name, .where small, .doing, h1, #sifts, .top, pre, select"), card = e.closest(".repo, .task, #yours, main, #card") ?? doc.body, right = Math.min(card.getBoundingClientRect().right, clientWidth);
    if (!cut && [...range.getClientRects()].some(r => r.right > right + 1)) out.push(known(e)); }
  tell(`a column under ${LEAST} pixels`, narrow); tell("a word broken", broken); tell("text past its card", out);
  if (scrollWidth > clientWidth) wrong.push(`${name}: the page goes sideways: ${scrollWidth} in ${clientWidth}`);
  const numbers = $$("#runs .figures").filter(seen).flatMap(row => { const marks = [...row.querySelectorAll(".num .line")].map(e => { range.selectNodeContents(e); return [e, range.getBoundingClientRect()]; });
    return marks.filter(([, a], n) => marks.some(([, b], m) => m > n && Math.abs(a.top - b.top) < 9 && a.right > b.left - 1)).map(([e]) => known(e)); });
  tell("a number runs into the next", numbers);
  tell("a title cut to a few letters", $$("#runs .job .name, #sifts span, .idle .what, .top b").filter(e => seen(e) && e.clientWidth < LEAST && e.scrollWidth > e.clientWidth + 1).map(known));
  // The menu and the graph's help lie over the page, and no scroll of theirs is within another.
  const rolls = $$("body *").filter(e => seen(e) && !e.closest("#theme, #how, #found, textarea, select, pre") && SCROLLS.includes(style(e).overflowY) && e.scrollHeight > e.clientHeight + 1);
  const page = doc.documentElement.scrollHeight > clientHeight + 1;
  tell("a scroll within a scroll", rolls.filter(e => page || rolls.some(o => o !== e && o.contains(e))).map(known));
  tell("cut with no sign of more", $$("body *").filter(e => seen(e) && style(e).overflowX === "hidden" && e.scrollWidth > e.clientWidth + 1 && e.textContent.trim() && style(e).textOverflow !== "ellipsis" && style(e).webkitLineClamp === "none" && !e.closest("#graph #scene")).map(known));
  const controls = $$(CONTROL).filter(seen);
  tell("past the edge", controls.filter(e => { const { left, right } = e.getBoundingClientRect(); return right > clientWidth + 0.5 || left < -0.5; }).map(known));
  // A link within a journal's text is as tall as its line, as any in a text is.
  tell("under a finger's 44 pixels", controls.filter(e => !e.matches("#log a")).filter(e => { const { width, height } = (e.matches("[type=checkbox], [type=radio]") ? e.closest("label") : e).getBoundingClientRect(); return width < 43.9 || height < 43.9; }).map(known));
  if (name === "the graph") { const { top, bottom } = $("#scene").getBoundingClientRect(), shown = Math.min(bottom, clientHeight) - top; if (shown < Math.min(clientHeight / 4, 200)) wrong.push(`${name}: ${Math.round(shown)} pixels of it are in sight`); }
  const head = $("#top").getBoundingClientRect(); if (page && head.height > 64) wrong.push(`${name}: the head that stays takes ${Math.round(head.height)} pixels`);
  return wrong;
}
for (const [size, [width, height]] of Object.entries(SIZES)) cases[`fit: ${size}`] = async () => {
  const wrong = [], theme = width > height ? "dark" : "light"; sized(width, height);
  for (const [name, enters] of Object.entries(SCREENS)) { await open("/", { theme }); await enters(); await pause(80); wrong.push(...faults(name)); }
  if (wrong.length) throw new Error(`${wrong.length} wrong\n${[...new Set(wrong)].slice(0, 25).join("\n")}`);
};
"""

FIT = 'name => Object.keys(cases).indexOf(name) %% 3 === %d'


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class FitPageTests(InParts, unittest.TestCase):
    maxDiff = None

    def hold_sizes(self, sizes):
        told = f"const SIZES = {json.dumps(sizes)};"
        self.hold(len(sizes), f"{told}{CASES}", [FIT % n for n in range(3)], handler=phone.handler, given=given)

    def test_every_screen_fits_both_phones(self):
        self.hold_sizes(SIZES)

    def test_every_screen_fits_them_with_larger_type(self):
        self.hold_sizes(LARGER)


if __name__ == "__main__":
    unittest.main()
