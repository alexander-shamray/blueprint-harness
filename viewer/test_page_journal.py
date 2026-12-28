import unittest

from viewer import shared
from viewer.cases import RunsCase, ScriptCase

DRIVER = r"""
process.stdout.write(JSON.stringify(given.map(e => {
  const row = entryRow({ title: "", ...e });
  return { body: row.kids[1].toString(), search: drawnRows.get(row).text };
})));
"""
STAND_DRIVER = r"""
globalThis.Option = class extends Node { constructor(text) { super("option"); this.kids = [text]; } };
$("kind").value = $("search").value = "";
fetch = async path => ({ ok: true, json: async () => path.startsWith("/api/runs") ? given
  : { reset: true, next: 1, session: "s", agents: [], agent: "", entries: [{ kind: "say", title: "", text: "line" }] } });
(async () => {
  await runs(); await new Promise(done => setImmediate(done));
  process.stdout.write(JSON.stringify({ key: standing?.key ?? null, whose: $("agent").kids[0]?.textContent ?? null, chosen, log: $("log").textContent }));
})();
"""
SETTLE_DRIVER = r"""
const seen = [], button = { dataset: { key: "x" }, setAttribute: (_, value) => { current = value; }, closest: () => hidden };
let hidden = null, listing = [button], current = "";
document.querySelectorAll = () => listing;
globalThis.Option = class extends Node { constructor() { super("option"); } };
$("kind").value = $("search").value = "";
const entries = [{ kind: "say", title: "", text: "line" }];
fetch = async path => ({ ok: true, json: async () => path.startsWith("/api/runs") ? given
  : { reset: true, next: 1, session: "s", agents: [], agent: "", entries } });
const pause = () => new Promise(done => setImmediate(done));
const note = () => seen.push([chosen?.key ?? null, $("log").textContent, $("agent").kids.length]);
const open = async () => { hidden = null; listing = [button]; choose({ key: "x", query: {} }); await pause(); note(); };
(async () => {
  const poll = async there => { listing = there ? [button] : []; await runs(); note(); };
  await open();
  for (const there of [true, false, true, false, false]) await poll(there);
  await open(); seen.push(current); hidden = {};
  for (const open of [true, false]) { $("list").ontoggle({ target: { open } }); note(); }
  seen.push(current);
  // An answer that was on its way when its task went is not shown.
  hidden = null; choose({ key: "x", query: {} }); listing = []; $("list").ontoggle({ target: {} }); await pause(); note();
  process.stdout.write(JSON.stringify(seen));
})();
"""
LOG_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
const box = $("log"), seen = [];
Object.defineProperty(box, "scrollHeight", { get: () => 100 * box.kids.length });
$("kind").value = $("search").value = ""; chosen = { key: "x", query: {} };
(async () => {
  for (const { texts, follow, top, reset, anew } of given) {
    $("follow").checked = follow ?? $("follow").checked; box.scrollTop = top; if (anew) cursor = 0;
    fetch = async () => !texts ? { ok: false, json: async () => ({ error: "none" }) } : ({ ok: true, json: async () => ({ reset, next: 1, session: "s", agents: [], agent: "",
      entries: texts.map(text => ({ kind: "say", title: "", text, place: text })) }) });
    await log();
    seen.push([box.kids.map(row => row.kids[1]?.textContent ?? row.textContent), box.scrollTop]);
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""
SIFT_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
$("kind").value = ""; $("search").value = given.words; $("follow").checked = true; chosen = { key: "x", query: {} };
const asked = [], pause = () => new Promise(done => setImmediate(done));
(async () => {
  let turn = 0;
  fetch = async path => { const ask = new URLSearchParams(path.split("?")[1]); asked.push([ask.has("from"), ask.get("q")]);
    return { ok: true, json: async () => ({ next: 1, session: "s", agents: [], agent: "", ...given.answers[turn++] }) }; };
  await log(); await log(); for (let n = 0; n < 9; n++) await pause();
  process.stdout.write(JSON.stringify({ asked, rows: $("log").querySelectorAll(".entry").map(row => row.kids[1].textContent) }));
})();
"""
DIG_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
Node.prototype.before = () => {}; Node.prototype.getBoundingClientRect = () => ({ top: 0 }); $("log").scrollHeight = 1e6; $("log").clientHeight = 0;
$("kind").value = "say"; $("search").value = ""; $("follow").checked = false; chosen = { key: "x", query: {} }; session = "s";
(async () => {
  const seen = [];
  for (const [act, answer] of [[log, given[0]], [dig, given[1]]]) {
    fetch = async () => ({ ok: true, json: async () => ({ next: 1, session: "s", agents: [], agent: "", ...answer }) });
    readAt = { at: "5.0", by: 0 }; $("follow").checked = act === dig; await act(); seen.push([brow.textContent, foot.textContent]);
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""
KEEP_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
Node.prototype.getBoundingClientRect = () => ({ top: 0 }); Node.prototype.offsetHeight = 10; $("log").scrollTop = 0;
$("kind").value = ""; $("search").value = "needel"; $("follow").checked = false; chosen = { key: "x", query: {} }; session = "s"; readAt = { at: "5.0", by: 0 };
const asked = [], pause = () => new Promise(done => setImmediate(done));
(async () => {
  let turn = 0;
  fetch = async path => { const ask = new URLSearchParams(path.split("?")[1]); asked.push([ask.get("q"), ask.has("from"), ask.get("at")]);
    if (turn === 0 && given.typed) $("search").value = given.typed;
    return { ok: true, json: async () => ({ next: 1, session: "s", agents: [], agent: "", ...given.answers[turn++] }) }; };
  await log(); for (let n = 0; n < 9; n++) await pause();
  if (!given.typed) { await log(); for (let n = 0; n < 9; n++) await pause(); }
  process.stdout.write(JSON.stringify({ asked, follow: $("follow").checked }));
})();
"""


class MarkdownTests(ScriptCase):
    def rows(self, *entries):
        return self.drive(DRIVER, entries)

    def shows(self, cases):
        rows = self.rows(*({"kind": "say", "text": text} for text in cases))
        for (text, body), row in zip(cases.items(), rows, strict=True):
            with self.subTest(text):
                self.assertEqual(f"<div>{body}</div>", row["body"])

    def test_blocks(self):
        self.shows({
            "## Use F#": "<h4>Use F#</h4>",
            "# closed ##\ntext": "<h3>closed</h3><p>text</p>",
            "a\n---\nb": "<p>a</p><hr></hr><p>b</p>",
            "> q\n> - i": "<blockquote><p>q</p><ul><li><p>i</p></li></ul></blockquote>",
            "- a\n  - b\n\n  c\n- d":
                "<ul><li><p>a</p><ul><li><p>b</p></li></ul><p>c</p></li><li><p>d</p></li></ul>",
            "1. x\n\n\n2. y\n\n": "<ol><li><p>x</p></li><li><p>y</p></li></ol>",
            "- x\n  ```\n  a\n\n\n  b\n  ```\n\n\nafter": "<ul><li><p>x</p><pre>a\n\n\nb</pre></li></ul><p>after</p>",
            "```py\n# **x**\n```\nafter": "<pre># **x**</pre><p>after</p>",
            "```\ncut off": "<pre>cut off</pre>",
            "| a | b |\n|---|:-:|\n| `x\\|y` | z |\nafter":
                "<table><tr><th>a</th><th>b</th></tr><tr><td><code>x|y</code></td><td>z</td></tr></table><p>after</p>",
        })

    def test_inline(self):
        self.shows({
            "snake_case_name 2*3*4": "<p>snake_case_name 2*3*4</p>",
            "**b `c**` d** *e* ~~f~~": "<p><strong>b <code>c**</code> d</strong> <em>e</em> <del>f</del></p>",
            r"\*a\* \**b** *c\* C:\d\*.py": r"<p>\*a\* \**b** *c\* C:\d\*.py</p>",
            "***both***": "<p><strong><em>both</em></strong></p>",
            "``b`c`` `` `d` `` ` `": "<p><code>b`c</code> <code>`d`</code> <code> </code></p>",
            "see https://a.b/c.": "<p>see <a https://a.b/c>https://a.b/c</a>.</p>",
            "(https://a.b/c_(d)).": "<p>(<a https://a.b/c_(d)>https://a.b/c_(d)</a>).</p>",
            "[x](https://a.b/c_(d))": "<p><a https://a.b/c_(d)>x</a></p>",
            "[`x` y](https://a.b)": "<p><a https://a.b><code>x</code> y</a></p>",
            "[https://a.b](https://c.d)": "<p><a https://c.d>https://a.b</a></p>",
        })

    def test_a_link_goes_to_the_web_only(self):
        for text in ("[a](javascript:x)", "[a](data:text/html,x)", "[a](file:///c:/x)"):
            self.shows({text: f"<p>{text}</p>"})

    def test_a_long_line_is_shown_at_once(self):
        # A pattern that tries every way to divide a run of spaces would still be at it when `rows` gives up.
        third = " " * (shared.CUT // 3)
        self.assertEqual(1, len(self.rows({"kind": "say", "text": f"|\n{third}-{third}x|"})))

    def test_any_nesting_is_shown(self):
        # An entry that throws takes every other entry of its answer with it.
        deep = (
            ">" * shared.CUT,
            "- + " * (shared.CUT // 4) + "x",
            "- " * (shared.CUT // 2) + "x",
            "a" + "*" * shared.CUT + "b",
            "**a " * (shared.CUT // 8) + "a** " * (shared.CUT // 8))
        self.assertEqual(len(deep), len(self.rows(*({"kind": "say", "text": text} for text in deep))))

    def test_the_search_finds_what_is_written_and_what_is_shown(self):
        for kind in ("say", "prompt"):
            found = self.rows({"kind": kind, "text": "First\n**Two** words"})[0]["search"]
            self.assertIn("**two** words", found)
            self.assertIn("first\ntwo words", found)

    def test_a_tools_output_stays_as_it_was(self):
        for kind in ("result", "error", "tool"):
            self.assertIn(
                "<pre># a\n**b**</pre>",
                self.rows({"kind": kind, "tool": "Bash", "text": "# a\n**b**"})[0]["body"])


class JournalPageTests(RunsCase):
    def test_with_nothing_chosen_the_conductors_journal_stands_open(self):
        def night(repo, run, is_open, *groups, conducted=True):
            return {
                "repo": repo,
                "run": run,
                "open": is_open,
                "conducted": conducted,
                "groups": [
                    {
                        "id": gid,
                        "title": gid,
                        "status": "done",
                        "log": log,
                        "launched": f"2026-01-01T{hour:02}:00:00+00:00"} for gid, hour, log in groups]}
        ran = lambda run, is_open, log: {**self.conduct("s", is_open), "run": run, "log": log}
        led = night("shop", "20260103-010101", False, ("A1", 5, True), ("A2", 7, True), ("A3", 9, False))
        lone = night("shed", "20260104-010101", False, ("B1", 1, True), conducted=False)
        late = night("shed", "20260104-010101", True, ("B1", 1, True), conducted=False)
        for name, conducts, nights, key, whose in (
                (
                    "the open run",
                    [ran("20260102-010101", True, True)],
                    [led, late],
                    "conduct/20260102-010101",
                    "оркестратор"),
                (
                    "a night of the owner's",
                    [ran("20260102-010101", False, True)],
                    [led, late],
                    "shed/20260104-010101/B1",
                    "последняя задача: B1"),
                (
                    "a night still open after its conductor's run",
                    [ran("20260102-010101", False, True)],
                    [{**led, "open": True}],
                    "shop/20260103-010101/A2",
                    "последняя задача: A2"),
                (
                    "the newest closed run",
                    [ran("20260102-010101", False, True)],
                    [led],
                    "conduct/20260102-010101",
                    "оркестратор"),
                (
                    "its last task, with no conductor's",
                    [ran("20260102-010101", False, False), ran("20260101-010101", False, True)],
                    [led],
                    "shop/20260103-010101/A2",
                    "последняя задача: A2"),
                ("a closed night", [], [lone, led], "shed/20260104-010101/B1", "последняя задача: B1"),
                ("nothing", [ran("20260102-010101", True, False)], [], None, None)):
            with self.subTest(name):
                shown = self.drive(STAND_DRIVER, {"conducts": conducts, "nights": nights})
                self.assertEqual([key, whose, None], [shown["key"], shown["whose"], shown["chosen"]])
                self.assertEqual("line" if key else "Журналов ещё нет.", shown["log"])

    def test_a_log_goes_with_its_task(self):
        held, gone = ["x", "line", 1], [None, "Журналов ещё нет.", 0]
        shown = self.drive(SETTLE_DRIVER, {"conducts": [], "nights": []})
        # One answer without the task may be a file the server met half-written; the second in a row is not.
        self.assertEqual([held, held, held, held, held, gone], shown[:6])
        self.assertEqual([held, "true", held, gone, "false", gone], shown[6:])

    def test_the_newest_entry_is_on_top_and_a_reader_below_keeps_the_place(self):
        shown = self.drive(
            LOG_DRIVER,
            [
                {"texts": ["a", "b"], "follow": True, "top": 0, "reset": True},
                {"texts": ["c", "d"], "follow": True, "top": 5},
                {"texts": ["e"], "follow": False, "top": 150}])
        self.assertEqual([[["b", "a"], 0], [["d", "c", "b", "a"], 0], [["e", "d", "c", "b", "a"], 250]], shown)

    def test_one_refusal_leaves_the_journal_as_it_is_and_a_second_in_a_row_clears_it(self):
        drawn, refused = {"texts": ["a"], "follow": True, "top": 0}, {"texts": None, "follow": True, "top": 0}
        shown = self.drive(LOG_DRIVER, [{**drawn, "reset": True}, refused, {**drawn, "texts": ["b"]}, refused, refused])
        self.assertEqual([["a"], ["a"], ["b", "a"], ["b", "a"], ["none"]], [rows for rows, _ in shown])
        # As one sifted by another word is asked for from its start, with the old entries still there.
        shown = self.drive(LOG_DRIVER, [refused, {**drawn, "reset": True}, {**refused, "anew": True}])
        self.assertEqual([["none"], ["a"], ["a"]], [rows for rows, _ in shown])

    def test_an_exact_entry_puts_the_similar_ones_away(self):
        entry = lambda text: {"kind": "say", "title": "", "text": text, "place": text}
        about = {"sifted": True, "numbers": {"all": 9, "found": 1, "before": 0, "after": 0}}
        shown = self.drive(
            SIFT_DRIVER,
            {
                "words": "needel",
                "answers": [
                    {**about, "reset": True, "similar": True, "entries": [entry("needle")]},
                    {**about, "reset": False, "similar": False, "entries": [entry("needel")]},
                    {**about, "reset": True, "similar": False, "entries": [entry("needel")]}]})
        self.assertEqual([[False, "needel"], [True, "needel"], [False, "needel"]], shown["asked"])
        self.assertEqual(["needel"], shown["rows"])

    def test_an_older_piece_leaves_what_is_newer_as_it_was(self):
        def answer(place, first, before, after, **more):
            return {
                "sifted": True,
                "older": True,
                "first": first,
                "numbers": {"all": 99, "found": 50, "before": before, "after": after},
                "entries": [{"kind": "say", "title": "", "text": place, "place": place}],
                **more}
        shown = self.drive(DIG_DRIVER, [answer("5.0", 5, 10, 39, reset=True, more=True), answer("4.0", 4, 9, 40)])
        self.assertEqual(
            [["новее: ещё 39 записей", "раньше: ещё 10 записей"], ["новее: ещё 39 записей", "раньше: ещё 9 записей"]],
            shown)

    def test_a_longer_journal_in_place_of_a_whole_one_is_sifted_as_it_was(self):
        entry = lambda text: {"kind": "say", "title": "", "text": text, "place": text}
        about = {"numbers": {"all": 9, "found": 1, "before": 0, "after": 0}}
        shown = self.drive(
            SIFT_DRIVER,
            {
                "words": "needle",
                "answers": [
                    {"reset": True, "entries": [entry("needle")]},
                    {"reset": True, "older": True, "first": 5, "entries": [entry("hay")]},
                    {**about, "reset": True, "sifted": True, "entries": [entry("needle 2")]}]})
        self.assertEqual([[False, "needle"], [True, None], [False, "needle"]], shown["asked"])
        self.assertEqual(["needle 2"], shown["rows"])

    def test_a_journal_sifted_anew_keeps_the_place_that_is_read(self):
        def answer(similar=False, **more):
            return {
                "sifted": True,
                "reset": True,
                "similar": similar,
                "numbers": {"all": 9, "found": 1, "before": 0, "after": 0},
                "entries": [{"kind": "say", "title": "", "text": "needle", "place": "5.0"}],
                **more}
        typed = self.drive(KEEP_DRIVER, {"typed": "needle", "answers": [answer(), answer()]})
        self.assertEqual({"asked": [["needel", False, "5.0"], ["needle", False, "5.0"]], "follow": False}, typed)
        met = self.drive(KEEP_DRIVER, {"answers": [answer(True), answer(reset=False, entries=[]), answer()]})
        self.assertEqual(
            {"asked": [["needel", False, "5.0"], ["needel", True, None], ["needel", False, "5.0"]], "follow": False},
            met)

    def test_a_log_that_starts_over_opens_at_its_newest_entry(self):
        # A long log comes in several answers, and only the first of them starts it over.
        first = {"texts": ["a", "b"], "follow": False, "top": 150, "reset": True}
        shown = self.drive(LOG_DRIVER, [first, {"texts": ["c"], "top": 0}])
        self.assertEqual([[["b", "a"], 0], [["c", "b", "a"], 0]], shown)


if __name__ == "__main__":
    unittest.main()
