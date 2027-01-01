"""Amber, red, ⚠ and ✗ on the page are for what harms or needs a hand: each place that sets them, ordinary work beside it,
and the bounds past which the laptop and a limit take them."""

import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from viewer import read_resources, run_viewer as rv
import conduct_run
from viewer import test_page_resources
from viewer.cases import RUN, ScriptCase
from viewer.test_page_resources import RESOURCES_DRIVER
from viewer.whole_page import whole

# Each place that sets a warning, by a piece of its line, with the script that draws ordinary work there. Where the piece
# itself is the condition, and the canvas or a whole view would have to be drawn, the piece stands alone.
NIGHT = '{ repo: "shop", run: "r", open: true }'
GROUP = '{ id: "A1", title: "t", status: "running", issues: [1], launched: ago(200), activity: ago(3) / 1e3 }'
PLACES = {
    'error: ["✗", "bad", "остановлена"': 'rows(TASKS, ["error", "conductor", "main"])',
    'conductor: ["◆", "wait"': 'rows(TASKS, ["error", "conductor", "main"])',
    'main: ["⚑", "wait"': 'rows(TASKS, ["error", "conductor", "main"])',
    'person: ["?", "wait"': 'rows(BUMPED, ["person"])',
    'account: ["✗", "bad"': "rows(STATES, STOPS)",
    'stopped: ["✗", "bad"': "rows(STATES, STOPS)",
    'failed: ["✗", "bad"': "rows(STATES, STOPS)",
    'late ? "wait" : "dim"': "[quiet(ago(14) / 1e3), quiet(ago(300) / 1e3, false)]",
    'green: ["⏳", "wait", "ждёт слияния"': 'rows(PULLS, ["green", "red"])',
    'red: ["✗", "bad", "проверки не прошли"': '[{ state: "red", now: true }, { state: "green", now: true }].map(p => el("b", pullState(p)[1], pullState(p)[0]))',
    'unread: ["✗", "bad"': 'rows(BETWEEN, ["unread", "lost"])',
    "g.squeezed ? `⚠": f'["checks", "merge"].map(stage => groupTask({NIGHT}, {{ ...{GROUP}, stage, activity: ago(90) / 1e3 }}))',
    't.late ? [" ", sketch("span", "bad"': '[lateFor({ since: ago(5) }), lateFor({ late: true, rerun: { try: 1, of: 3 } })]',
    'state === "refused" ? "bad"': None,
    "if (late.length) box.append": f'conductPart({{ run: "r", open: true, steps: STEPS, activity: ago(300) / 1e3 }}, {{}}, [{{ repo: "shop", number: 1, minutes: 5 }}])',
    'late ? "wait" : "", at: m.at': 'checksCard({ ...MINUTES, runners: [{ name: "a", running: 1, queued: 9, wait: 10 }] }).card',
    'blind ? "wait" : ""': 'resource(loadOf({ why: "no counter", at: iso(1), unread: iso(9) })).card',
    'blind ? "wait" : level': "resource(loadOf(BUSY)).card",
    'const follows = blind': "resource(loadOf(BUSY)).card",
    'colon: level !== "bad"': "resource(loadOf(BUSY)).card",
    'name === by && read.marks[name] === "bad"': "loadOf(BUSY).said",
    'past.includes("bad")': "resource(loadOf(BUSY)).card",
    'button.className = bad.length ? "wait"': None,
    'wrong ? "wait" : "ok"': None,
    '"✗ main красный: "': "(showRed([]), $('red'))",
    'error: "✗ Ошибка", result': '["say", "prompt", "tool", "result", "pr"].map(kind => entryRow({ kind, title: "t", text: "x" }))',
    '{ tool: "run", error: "bad" }': '["say", "prompt", "tool", "result", "pr"].map(kind => entryRow({ kind, title: "t", text: "x" }))',
    'error: ["bad", "✗ Ошибка"]': 'Object.entries(ENTRY).filter(([kind]) => kind !== "error").map(([, [cls, word]]) => el("b", cls, word))',
    'r.outside ? "dim" : "wait"': None,
    'tie.ringed ? "bad"': None,
    'faulty(r) ? "bad"': None,
    't.cycle ? "bad"': None,
    'if (t.reason) rows.push(el("p", "bad"': None,
    'if (t.cycle) rows.push(sketch("p", "bad"': None,
    '>= boundOf(limits, name) ? "wait" : ""': '["cpu", "gpu"].map(name => el("b", heated({ limits: { cpu: 88, gpu: 78 }, cpu: { temp: 87 }, gpu: { temp: 77 } }, name)))',
    '<span id="lost" class="wait"': None}
# The tables that name the colours and the signs, or put them in order, and set nothing.
TABLES = (
    "const ICONS =",
    '"…": "M3',
    "const SIGNS =",
    'LEVELS = ["", "wait", "bad"]',
    'const order = ["run", "bad"',
    'for (const each of ["bg"')
DRIVER = r"""
const ago = minutes => Date.now() - minutes * 6e4, iso = minutes => new Date(ago(minutes)).toISOString();
const STOPS = ["account", "handed-back", "conductor", "unmerged", "stopped", "crash-hand-back", "crashed-before-launch", "failed"];
const rows = (table, harm) => Object.entries(table).filter(([name]) => !harm.includes(name)).map(([, [sign, cls, word]]) => el("b", cls, `${sign} ${word}`));
const STEPS = Object.keys(WAITS).map((type, n) => ({ id: `s${n}`, repo: "shop", kind: "wait", status: "running", cond: { type, number: 1, until: "2026-12-28T02:00:00+05:00" } }));
const MINUTES = { at: iso(1), left: 0, included: 3000, reserve: 200, bound: 10, ends: null, advice: "stop", why: null };
const BUSY = { at: iso(1), use: 100, queue: 137, start: 0.4, marks: { use: "wait", queue: "bad", start: "bad" }, trouble: null, room: { use: 90, queue: 20, start: 0.15 }, limits: { use: null, queue: 100, start: 0.3 } };
const warned = node => node == null || node === false ? [] : typeof node !== "object" ? (/[⚠✗]/.test(node) ? [node] : [])
  : [.../(^| )(wait|bad)( |$)/.test(node.className ?? "") ? [node.className] : [], ...(Array.isArray(node) ? node : node.kids ?? []).flatMap(warned)];
process.stdout.write(JSON.stringify(given.map(code => { const drawn = eval(code); return [warned(drawn), [drawn].flat(9).length]; })));
"""


class PlaceTests(ScriptCase):
    def lines(self):
        page = whole()
        return [line for line in page.splitlines()
                if re.search(r'"(wait|bad)"|[⚠✗]', line) and not re.search(r'\.kind === "wait"', line)
                and not line.lstrip().startswith("//") and not any(table in line for table in TABLES)]

    def test_the_suite_knows_each_place_that_sets_a_warning(self):
        lines = self.lines()
        self.assertEqual([], [line.strip()[:160] for line in lines if not any(piece in line for piece in PLACES)])
        self.assertEqual([], [piece for piece in PLACES if not any(piece in line for line in lines)])

    def test_ordinary_work_has_no_warning_at_any_of_them(self):
        drawn = {piece: code for piece, code in PLACES.items() if code}
        for piece, (warned, count) in zip(drawn, self.drive(DRIVER, list(drawn.values()))):
            with self.subTest(piece=piece):
                self.assertTrue(count)
                self.assertEqual([], warned)


class LaptopTests(ScriptCase):
    resources, pool = test_page_resources.ResourcesPageTests.resources, test_page_resources.ResourcesPageTests.pool
    ago = staticmethod(test_page_resources.ResourcesPageTests.ago)
    KEYS = ("sign", "figure", "bar", "line")

    def laptop(self, *reads):
        base = self.pool()["machine"]
        shown = self.resources(*({"pool": {**self.pool(), "machine": {**base, **read}}} for read in reads))
        return [tuple(each["cards"]["machine"][key] for key in self.KEYS) for each in shown]

    def test_a_laptop_at_work_is_dim_and_one_reading_past_a_limit_is_no_warning(self):
        full = {"use": 100, "queue": 137, "marks": {"use": "wait", "queue": "ok", "start": "ok"}}
        for shown, line in zip(
                self.laptop({**full, "trouble": None}, {**full, "marks": {**full["marks"], "queue": "bad"}}),
                ("загружен работой, все места заняты", "последний замер выше предела, новые ночи пока не начинаю")):
            self.assertEqual((None, "загружен на 100 %", ["fill dim", "100%"], line), shown)

    def test_trouble_is_amber_a_stall_red_and_both_say_what_the_run_does(self):
        slow, stall = self.laptop(
            {
                "start": 0.4,
                "marks": {"use": "ok", "queue": "ok", "start": "bad"},
                "trouble": {"level": "wait", "by": "start", "value": 0.4}},
            {"start": 2.5, "trouble": {"level": "bad", "by": "start", "value": 2.5}})
        self.assertEqual((["sign wait", "⚠"], "fill wait"), (slow[0], slow[2][0]))
        self.assertEqual("программы запускаются медленно, 0,40 с; новых агентов не добавляю", slow[3])
        self.assertEqual((["sign bad", "✗"], "fill bad"), (stall[0], stall[2][0]))
        self.assertEqual("работа стоит, программы запускаются по 2,5 с уже минуту; новых агентов не добавляю", stall[3])

    def test_no_reading_is_a_warning_once_it_is_a_quarter_of_an_hour_old(self):
        said = "замера нет 20 мин, число агентов не увеличиваю"
        for read, sign, line in (
            ({"at": self.ago(14)}, None, "есть место ещё одному агенту"),
            ({"at": self.ago(20)}, ["sign wait", "⚠"], said),
            ({"why": "нет счётчика", "unread": self.ago(5)}, None, "замера нет: нет счётчика"),
            ({"why": "нет счётчика", "unread": self.ago(20)}, ["sign wait", "⚠"], said)
        ):
            with self.subTest(read=read):
                [shown] = self.laptop(read)
                self.assertEqual((sign, line), (shown[0], shown[3]))

    def test_a_limits_bar_has_the_colour_of_its_line_and_a_mark_at_an_even_use(self):
        limit = {"name": "неделя", "left": 6, "even": 95.2, "at": self.ago(1), "detail": "x"}
        colours = {
            "ok": (None, "dim"),
            "pause": (["sign pause", "‖"], "dim"),
            "wait": (["sign wait", "⚠"], "wait"),
            "bad": (["sign bad", "✗"], "bad")}
        shown = self.drive(
            RESOURCES_DRIVER,
            [{"conducts": [], "nights": [], "limits": [{**limit, "level": level}]} for level in colours])
        for (sign, colour), each in zip(colours.values(), shown):
            card = each["cards"]["limit"]
            self.assertEqual((sign, colour, [f"fill {colour}", "94%"]), (card["sign"], card["level"], card["bar"]))
            self.assertEqual("при ровном расходе было бы 95,2 %", card["hint"])
        marks = self.drive(
            'process.stdout.write(JSON.stringify([95.2, null].map(even => barOf("", 94, 100, even).kids.map(kid => kid.style))));',
            [])
        self.assertEqual([[{"width": "94%"}, {"left": "95.2%"}], [{"width": "94%"}]], marks)


class StandingTests(unittest.TestCase):
    NOW = 1_798_000_000
    LIMITS = [{"level": "ok", "name": "неделя", "detail": "хватит", "text": "✓"}, {"level": "ok", "name": "5 часов"}]

    def level(self, status=None, resets=None, cond=None, is_open=True, asked=()):
        at = None if resets is None else datetime.fromtimestamp(self.NOW + 60 * resets, timezone.utc).isoformat()
        nights = [{"repo": "shop", "open": is_open, "groups": [{"id": "A1", "status": status, "resets_at": at}]}]
        conducts = [{
            "open": is_open,
            "steps": [
                {"id": "s1", "kind": "wait", "status": "running", "cond": cond and {"type": cond, "until": at}}],
            "questions": [{"id": "q1", "text": text, "answer": answer} for text, answer in asked]}]
        first, second = read_resources.standing(self.LIMITS, nights, conducts, self.NOW)
        self.assertEqual(self.LIMITS[1], second)
        return first["level"]

    def test_only_what_does_not_go_on_by_itself_is_red(self):
        for given, level in (
            ({"status": "running"}, "ok"),
            ({"status": "window", "resets": 90}, "ok"),
            ({"status": "week", "resets": -14}, "ok"),
            ({"status": "week", "resets": -16}, "bad"),
            ({"status": "window"}, "bad"),
            ({"status": "account"}, "bad"),
            ({"status": "account", "is_open": False}, "ok"),
            ({"cond": "limit-reset", "resets": 90}, "ok"),
            ({"cond": "limit-reset", "resets": -16}, "bad"),
            ({"cond": "date", "resets": -16}, "ok")
        ):
            with self.subTest(given=given):
                self.assertEqual(level, self.level(**given))

    def test_a_night_that_ended_with_no_known_reset_is_red_until_its_question_is_answered(self):
        with mock.patch.object(conduct_run, "_move"), mock.patch.object(conduct_run, "_ask") as ask:
            conduct_run._limited(None, {"id": "s1", "repo": "shop"}, None)
        text = ask.call_args.args[2]
        self.assertEqual(
            ["bad", "ok", "ok", "ok"],
            [
                self.level(asked=[(text, None)]),
                self.level(asked=[(text, "yes")]),
                self.level(asked=[("May it?", None)]),
                self.level(asked=[(text, None)], is_open=False)])

    def test_an_overview_of_a_run_with_steps_of_every_shape_is_read(self):
        with tempfile.TemporaryDirectory() as held:
            root = Path(held)
            conduct = root / "artifacts" / "conduct"
            (conduct / RUN).mkdir(parents=True)
            (conduct / "open").write_text(RUN, encoding="utf-8")
            (conduct / RUN / "state.json").write_text('{"run": "%s"}' % RUN, encoding="utf-8")
            (conduct / RUN / "plan.json").write_text(
                '[{"id": "s1", "status": "running"}, {"id": "s2", "status": "running", "kind": "wait", "cond": {"type": "limit-reset"}}]',
                encoding="utf-8")
            limits = rv.Runs(root).overview(5)["limits"]
        self.assertEqual("bad", limits[0]["level"])
        self.assertIn("время сброса неизвестно, s2 сама не продолжит", limits[0]["detail"])


if __name__ == "__main__":
    unittest.main()
