"""What a tap brings out on the page: a tooltip where a finger has nothing else to do, and none on what acts."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from viewer import test_page_memory as pages, test_page_phone as phone

CASES = r"""
const cases = {};
const told = () => $("#hint").hidden ? null : $("#hint").textContent;
const send = (e, name, pointerType = "touch") => e.dispatchEvent(new win.PointerEvent(name, { bubbles: !/enter|leave/.test(name), cancelable: true, pointerId: 1, pointerType }));
// A tap as the browser tells of one, with the focus it gives.
const tap = e => { for (const name of ["pointerover", "pointerenter", "pointerdown", "pointerup", "pointerout", "pointerleave"]) send(e, name);
  const on = e.closest("a, button, summary"); if (on) on.focus(); else doc.activeElement.blur(); send(e, "click"); };
// The page on a phone, where no link is followed. Its minute is turned here and then stands: a turn draws the list
// again, and an element a case holds would then be no longer of the page.
const phoned = async (width = 390) => { frame.style.width = `${width}px`; frame.style.height = "800px";
  await open(); doc.addEventListener("click", e => { if (e.target.closest("a")) e.preventDefault(); });
  const at = win.Date.now() + 6e4; await anew(() => { win.Date.now = () => at; }); };
// What has the list drawn again, and the list it was drawn as.
const anew = async change => { const was = $("#runs h2"); await change(); await until(() => !was.isConnected && $("#runs h2"), "the list drawn again"); };
// A part of the bar of what stands: a sign with nothing to tap.
const sign = async () => { $$("#runs button.num").find(b => b.textContent.includes("стоят")).click(); const part = await until(() => $("#runs .shares span"), "the bar"); await pause(60); return part; };
const shown = async () => { const part = await sign(); tap(part); same(told(), part.title, "the sign's"); return part; };
cases["a tap on what acts brings no tooltip out"] = async () => {
  await phoned(); await sign(); $("#yours h2 button").click(); $("#runs button.num").click();
  for (const name of ["#runs .led-by .pulls a", "#runs .led-by a", "#runs .job .name", "#runs button.num", "#runs .chip", "#themes", "#runs .task b"]) {
    const e = await until(() => $(name), name); tap(e); same(told(), null, name); if (menu()) $("#theme").hidePopover(); }
  same($("#runs .chip").getAttribute("aria-description")?.length > 0, true, "what a reader says of a chip");
  await toGraph(); for (const name of ["#states button", "#centre", "#help"]) { tap($(name)); same(told(), null, name); }
};
cases["a tap on a badge of a row says its title where the row does not open by it, and not where it does"] = async () => {
  await phoned(); await sign(); $("#yours h2 button").click(); $("#runs button.num").click(); const badge = await until(() => $("#runs .job .grade[title]"), "a badge"), row = badge.closest(".job");
  row.onclick = null; tap(badge); same(told(), badge.title, "a row that stands"); row.onclick = () => {}; tap(badge); same(told(), null, "a row that opens");
};
cases["a tap puts away the tooltip of another, on what acts too"] = async () => {
  await phoned(); await shown(); tap($("#runs .chip")); same(told(), null, "a chip");
};
cases["a tap on a title that stands whole says nothing, and on one that is cut says it"] = async () => {
  await phoned(); const e = doc.createElement("div"); e.title = e.textContent = "all of these words"; $("#top").append(e);
  tap(e); same(told(), null, "whole"); e.style.cssText = "width: 40px; overflow: hidden; white-space: nowrap"; tap(e); same(told(), e.title, "cut");
};
cases["the first scroll of the page, or of a list in a window wide enough to have one, puts it away"] = async () => {
  await phoned(); const part = await shown(); await pause(60); same(told(), part.title, "before a scroll");
  const from = win.scrollY; win.scrollTo(0, from + (from ? -40 : 40)); await pause(60); same([win.scrollY !== from, told()], [true, null], "the page");
  await phoned(1000); await anew(run); const wide = await shown(); await pause(60); same(told(), wide.title, "before a list's scroll"); const was = top("#log"); $("#log").scrollTop = was + 200; await pause(60); same([top("#log") !== was, told()], [true, null], "the journal's list");
};
cases["another view, and leaving the page, put it away"] = async () => {
  await phoned(); const part = await shown(); win.turnTo("graph"); same(told(), null, "the graph"); win.turnTo("log");
  tap(part); same(told(), part.title, "on the list"); win.bring(true); same(told(), null, "a phone's journal"); win.bring(false);
  tap(part); same(told(), part.title, "again"); doc.dispatchEvent(new win.Event("visibilitychange", { bubbles: true })); same(told(), null, "left");
  tap(part); same(told(), part.title, "once more"); win.dispatchEvent(new win.Event("pagehide")); same(told(), null, "gone");
};
cases["it goes by itself after some five seconds, counted from the last tap"] = async () => {
  await phoned(); const e = doc.createElement("span"); e.title = "a sign"; $("#top").append(e); tap(e); await pause(2500); tap(e);
  await pause(3500); same(told(), "a sign", "still there"); await pause(2500); same(told(), null, "gone");
};
cases["a mouse and the keyboard bring theirs out as before, after a finger too, and a scroll leaves it"] = async () => {
  await phoned(); await sign(); const chip = $("#runs .chip"), says = chip.getAttribute("aria-description"); tap(chip); same(told(), null, "a finger");
  for (const name of ["pointerover", "pointerenter"]) send(chip, name, "mouse"); same(told(), says, "the mouse");
  const from = win.scrollY; win.scrollTo(0, from + 40); await pause(60); same([win.scrollY !== from, told()], [true, says], "after a scroll"); send(chip, "pointerleave", "mouse"); same(told(), null, "left");
  tap(chip); chip.blur(); key(doc.body, "Tab"); chip.focus(); same(told(), says, "the keyboard"); await pause(5500); same(told(), says, "and it stays");
  const part = await until(() => $("#runs .shares span"), "a sign"); for (const by of ["the mouse", "the keyboard"]) {
    chip.blur(); tap(part); same(told(), part.title, `a finger before ${by}`); if (by === "the mouse") for (const name of ["pointerover", "pointerenter"]) send(chip, name, "mouse"); else { key(doc.body, "Tab"); chip.focus(); }
    same(told(), says, `${by} at once after`); win.scrollTo(0, win.scrollY + (win.scrollY ? -40 : 40)); await pause(60); same(told(), says, `${by}, scrolled`); }
  await pause(5500); same(told(), says, "a tap's clock is not its own");
};
"""


class InParts:
    def hold(self, count, cases, parts, **patched):
        """Work the cases in parts that share nothing, each with a browser and a server of its own."""
        with mock.patch.multiple(pages, CONTROLS="", CASES=cases, **patched), ThreadPoolExecutor(len(parts)) as pool:
            found = {name: wrong for part in pool.map(pages.browse, parts) for name, wrong in part.items()}
        for name, wrong in found.items():
            with self.subTest(name):
                self.assertEqual("", wrong)
        self.assertEqual(count, len(found))


PARTS = ("name => /^(it goes|a mouse)/.test(name)", "name => !/^(it goes|a mouse)/.test(name)")


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class TouchPageTests(InParts, unittest.TestCase):
    def test_what_a_tap_brings_out(self):
        self.hold(8, CASES, PARTS, handler=phone.handler)


if __name__ == "__main__":
    unittest.main()
