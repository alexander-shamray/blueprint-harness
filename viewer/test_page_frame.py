import re
import unittest
from unittest import mock

from viewer.cases import RunsCase
from viewer.whole_page import whole

SIGN_DRIVER = r"""
(async () => {
  const seen = [];
  for (const all of given) {
    fetch = async () => { if (!all) throw new Error("silent"); return { ok: true, json: async () => all }; }; await runs();
    if (!unfolded.has("sources")) $("data").onclick();
    seen.push([!!$("data").hidden, $("data").textContent, $("data").className, $("sources").kids.map(li => [li.kids[0].className, li.textContent])]);
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""
LEFT_DRIVER = r"""
(async () => {
  const seen = [], note = () => seen.push([place(), $("data").textContent, $("sources").kids.map(li => li.textContent)]); let fail = null;
  $("list").scrollTop = 0; unfolded.add("sources");
  fetch = path => path === "/api/graph" ? new Promise((_, no) => { fail = () => no(new Error("silent")); }) : Promise.resolve({ ok: true, json: async () => given });
  await runs(); note(); const pause = () => new Promise(done => setImmediate(done));
  turnTo("graph"); fail(); await pause(); note(); turnTo("log"); note();
  // An answer that was on its way as the graph was left says nothing of it either.
  turnTo("graph"); turnTo("log"); fail(); await pause(); note();
  process.stdout.write(JSON.stringify(seen));
})();
"""
RED_DRIVER = r"""
(async () => {
  const seen = [];
  for (const all of given) {
    fetch = async () => ({ ok: true, json: async () => all }); await runs();
    seen.push([$("red").hidden, $("red").kids.map(line => line.textContent), $("red").kids.map(line => line.kids.find(kid => kid.href)?.href ?? null)]);
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""
WIDTH_DRIVER = r"""
const seen = [style["--side"] ?? null], note = () => { write(); seen.push([style["--side"] ?? null, JSON.parse(kept.viewer).side || null, kept.side ?? null]); };
let captured = false;
split.setPointerCapture = () => { captured = true; };
split.hasPointerCapture = () => captured;
split.onpointermove({ clientX: 500 }); note();
split.onpointerdown({ button: 0, pointerId: 1 });
split.onpointermove({ clientX: 500 }); note();
split.onpointermove({ clientX: 5000 }); note();
split.onkeydown({ key: "ArrowLeft", preventDefault() {} }); note();
split.ondblclick(); note();
process.stdout.write(JSON.stringify(seen));
"""


class FramePageTests(RunsCase):
    def test_a_red_main_stands_over_both_views_with_its_count_and_goes_with_it(self):
        none = {"conducts": [], "nights": []}
        red = {"id": "shop#4", "title": "main is red: <b>", "url": "https://github.com/own/shop/issues/4", "ready": 7}
        # The last is a server started before the page was changed.
        shown = self.drive(
            RED_DRIVER,
            [
                {**none, "red": [red, {**red, "id": "shed#1", "url": None}]},
                {**none, "red": []},
                {**none, "red": [red]},
                none])
        self.assertEqual(
            [
                [
                    False,
                    [
                        "✗ main красный: shop#4 main is red: <b> — держит готовых задач: 7",
                        "✗ main красный: shed#1 main is red: <b> — держит готовых задач: 7"],
                    ["https://github.com/own/shop/issues/4", None]],
                [True, [], []],
                [False, mock.ANY, mock.ANY],
                [True, [], []]],
            shown)
        page = whole()
        # The header is over the journal and the graph alike, and this is the first thing under its bar.
        header = re.search(r"<header>.*?</header>", page, re.S)[0]
        self.assertIn('<div id="rest"><div id="red" role="alert" hidden></div>', header)

    SOURCES = [
        {"name": "shop: список задач", "at": None, "wrong": "", "note": ""},
        {"name": "shop: GitHub", "at": "2026-01-01T01:00:00+00:00", "wrong": "HTTP 502", "note": ""},
        {"name": "shed: обзор оркестратора", "at": None, "wrong": "", "note": "вне открытого запуска"}]

    def test_one_sign_of_the_data_lists_each_source_with_its_age_and_what_is_wrong(self):
        fresh = {"conducts": [], "nights": [], "sources": [self.SOURCES[0], self.SOURCES[2]]}
        good, bad, dead, old = self.drive(
            SIGN_DRIVER,
            [fresh, {**fresh, "sources": self.SOURCES}, None, {"conducts": [], "nights": []}])
        self.assertEqual([False, "данные свежие", "dim"], good[:3])
        self.assertEqual(
            ["✓ shop: список задач: читается при каждом ответе", "✓ shed: обзор оркестратора: вне открытого запуска"],
            [text for _, text in good[3]])
        self.assertEqual([False, "прочитано не всё: 1", "wait"], bad[:3])
        # What is wrong comes first, in amber and never in red.
        self.assertEqual(["wait", "ok", "ok"], [colour for colour, _ in bad[3]])
        self.assertRegex(bad[3][0][1], r"^⚠ shop: GitHub: HTTP 502, прочитано \d+ ч \d+ мин назад$")
        # A server that has gone silent is one more of what is not read, and what it said last is not called fresh.
        self.assertEqual([False, "прочитано не всё: 2", "wait"], dead[:3])
        self.assertIn("⚠ Сервер страницы: не отвечает", [text for _, text in dead[3]])
        # One started before the page was changed names no source.
        self.assertTrue(old[0])

    def test_a_graph_that_was_not_read_is_in_the_sign_only_while_it_is_shown(self):
        shown = self.drive(LEFT_DRIVER, {"conducts": [], "nights": [], "sources": [self.SOURCES[0]]})
        fresh = ["log", "данные свежие", ["✓ shop: список задач: читается при каждом ответе"]]
        self.assertEqual(
            [fresh, ["graph", "прочитано не всё: 1", ["⚠ Граф задач: не отвечает", *fresh[2]]], fresh, fresh],
            shown)

    def test_the_width_of_the_list_is_set_by_hand_and_kept(self):
        first, idle, dragged, far, key, reset = self.drive(WIDTH_DRIVER, {"side": "400"})
        self.assertEqual(("400px", ["400px", 400, None]), (first, idle))
        self.assertEqual(["500px", 500, None], dragged)
        # What is kept is the width the window allowed, not where the pointer went.
        self.assertEqual(680, far[1])
        self.assertEqual(["660px", 660, None], key)
        self.assertEqual([None, None, None], reset)

    def test_a_kept_width_that_is_no_number_is_passed_over(self):
        for side in (None, "wide"):
            self.assertIsNone(self.drive(WIDTH_DRIVER, {"side": side})[0])


if __name__ == "__main__":
    unittest.main()
