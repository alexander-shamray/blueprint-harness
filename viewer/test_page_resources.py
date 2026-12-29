import re
import unittest
from datetime import datetime, timedelta, timezone

from viewer.cases import RUN, RunsCase
from viewer.whole_page import whole
import conduct_board

RESOURCES_DRIVER = r"""
const seen = [], every = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => every(kid, test))];
const names = () => every($("rows"), node => node.dataset?.key?.startsWith("card/"));
(async () => {
  for (const all of given) {
    fetch = async () => ({ ok: true, json: async () => all });
    await runs();
    const shut = $("rows").kids.map(card => card.kids[4]?.kids.length ?? 0);
    for (const name of names()) name.onclick();
    seen.push({ strip: $("strip").textContent, hints: $("strip").kids.map(brief => brief.title ?? "").filter(Boolean), journal: $("runs").textContent, shut, pool: $("pool").hidden ? null : $("pool").textContent, cards: Object.fromEntries($("rows").kids.map(card => {
      const [cap, figure, bar, line, rest] = card.kids, [title, age] = cap.kids, sign = title.kids[1];
      return [card.dataset.row, { name: title.kids[0].textContent, sign: sign ? [sign.className, sign.textContent] : null, age: age.textContent, old: card.className.includes("old"),
        figure: figure.textContent, bar: bar.kids.length ? [bar.className, bar.kids[0].style.width] : null, line: line.textContent, level: line.className, hint: figure.title ?? "",
        rest: (rest?.kids ?? []).map(li => li.textContent), marks: (rest?.kids ?? []).map(li => li.kids[0].className ?? ""), titles: [line, ...rest?.kids ?? []].map(e => e.kids[0]?.title ?? "") }];
    })) });
    for (const name of names()) name.onclick();
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""


class ResourcesPageTests(RunsCase):
    def resources(self, *given, limits=()):
        """What the panel shows for each of `given`, the fields of an open run."""
        run = {"run": RUN, "open": True, "questions": [], "steps": []}
        return self.drive(
            RESOURCES_DRIVER,
            [{"nights": [], "limits": list(limits), "conducts": [{**run, **each}]}
             for each in given])

    @staticmethod
    def ago(minutes):
        return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()

    def pool(self, **fields):
        read = {"at": self.ago(1), "use": 40, "queue": 3, "start": 0.06}
        return {
            "working": 4,
            "limit": 5,
            "range": [4, 8],
            "free": 0,
            "kept": False,
            "mode": "speed",
            "at": self.ago(0),
            "moves": [],
            "idle": [],
            "idled": None,
            "machine": {
                **read,
                "marks": dict.fromkeys(("use", "queue", "start"), "ok"),
                "room": {"use": 60, "queue": 20, "start": 0.15},
                "limits": {"use": None, "queue": 100, "start": 0.3}},
            **fields}

    def week(self, left=30, level="ok", **fields):
        return {
            "level": level,
            "left": left,
            "text": "as status says",
            "name": "неделя",
            "detail": "хватит до сброса, сброс 28.12 02:00",
            "at": self.ago(1),
            **fields}

    MINUTES = {
        "at": "2026-12-24T10:00:00+00:00",
        "left": 0,
        "included": 3000,
        "reserve": 200,
        "bound": 10,
        "ends": None,
        "advice": "stop",
        "why": None}

    def test_the_week_says_what_is_used_until_when_it_lasts_and_a_nearer_limit_before_it(self):
        five = {"level": "ok", "left": 62.5, "name": "5 часов", "detail": "сброс 13:00", "at": self.ago(1)}
        none = {"conducts": [], "nights": []}
        # The last two are servers started before the page was changed: one sends no name, one no limits.
        quiet, near, unread, old, no = self.drive(
            RESOURCES_DRIVER,
            [{**none, **each} for each in (
                {"limits": [self.week(29.5), five]},
                {"limits": [self.week(), {**five, "left": 5, "level": "bad"}]},
                {"limits": [self.week(None, "dim", detail="нет данных: файла нет")]},
                {"limits": [{"level": "ok", "left": 0, "text": "✓ неделя: осталось 0 %"}]},
                {})])
        card = quiet["cards"]["limit"]
        self.assertEqual(
            (
                "Неделя Claude",
                None,
                "использовано 70,5\u00a0%",
                ["fill dim", "70.5%"],
                "хватит до сброса, сброс 28.12 02:00",
                ["5 часов: использовано 37,5\u00a0%, сброс 13:00"]),
            tuple(card[key] for key in ("name", "sign", "figure", "bar", "line", "rest")))
        self.assertEqual("Неделя Claude использовано 70,5\u00a0%", quiet["strip"])
        card = near["cards"]["limit"]
        # The worse window has the card whole, so no sign stands beside a figure that is well.
        self.assertEqual(
            (
                ["sign bad", "✗"],
                "5 часов Claude",
                "использовано 95\u00a0%",
                ["fill bad", "95%"],
                "сброс 13:00",
                ["неделя: использовано 70\u00a0%, хватит до сброса, сброс 28.12 02:00"]),
            tuple(card[key] for key in ("sign", "name", "figure", "bar", "line", "rest")))
        self.assertEqual("✗5 часов Claude использовано 95\u00a0%", near["strip"])
        card = unread["cards"]["limit"]
        self.assertEqual(
            ("нет данных", None, None, "файла нет"),
            tuple(card[key] for key in ("figure", "bar", "sign", "line")))
        self.assertEqual(["fill dim", "100%"], old["cards"]["limit"]["bar"])
        self.assertEqual({}, no["cards"])

    def test_the_cards_stand_in_the_order_of_what_limits_the_work_and_folded_they_say_the_same(self):
        given = {
            "pool": self.pool(),
            "minutes": {
                **self.MINUTES,
                "at": self.ago(1),
                "runners": [
                    {"name": "till", "running": 1, "queued": 4, "wait": 4.2, "busy": 60}]}}
        [shown] = self.resources(given, limits=[self.week()])
        self.assertEqual(["agents", "machine", "limit", "checks"], list(shown["cards"]))
        self.assertEqual(
            "Агенты 4 из 5 работают · Ноутбук загружен на 40 % · Неделя Claude использовано 70\u00a0% · Проверки GitHub ждут до 4 мин",
            shown["strip"])
        self.assertEqual("4 из 5 агентов", shown["pool"])
        # Each is one line until its name is pressed, says nothing twice, and has no sign while all is well.
        self.assertEqual([0, 0, 0, 0], shown["shut"])
        for card in shown["cards"].values():
            said = [card["name"], card["figure"], card["line"], *card["rest"]]
            self.assertEqual((None, False, ""), (card["sign"], card["old"], card["age"]))
            self.assertEqual(sorted(set(said)), sorted(said))
            for text in said:
                self.assertNotRegex(text, r"\d ?\+ ?\d|undefined|\[object|NaN")

    def test_every_bar_fills_towards_its_limit(self):
        def widths(working, use, left, wait):
            marks = dict.fromkeys(("use", "queue", "start"), "ok")
            given = {
                "pool": self.pool(working=working, machine={**self.pool()["machine"], "use": use, "marks": marks}),
                "minutes": {
                    **self.MINUTES,
                    "runners": [{"name": "till", "running": 1, "queued": 1, "wait": wait, "busy": 1}]}}
            [shown] = self.resources(given, limits=[self.week(left)])
            return [float(card["bar"][1].rstrip("%")) for card in shown["cards"].values()]
        self.assertEqual(
            [[20, 10, 5, 10], [60, 55, 50, 50], [100, 100, 100, 100]],
            [widths(1, 10, 95, 1), widths(3, 55, 50, 5), widths(5, 100, 0, 10)])
        # With no runner the minutes are what is used up.
        for left, width in ((3000, "0%"), (750, "75%"), (0, "100%")):
            [shown] = self.resources({"minutes": {**self.MINUTES, "left": left, "runners": []}})
            self.assertEqual(
                (f"использовано {3000 - left} из 3000 минут", width),
                (shown["cards"]["checks"]["figure"], shown["cards"]["checks"]["bar"][1]))

    def test_an_old_reading_says_its_age_in_the_cards_first_line_and_fades_its_figure(self):
        machine = {**self.pool()["machine"], "at": self.ago(17)}
        fresh, old = self.resources(
            {"pool": self.pool()},
            {"pool": self.pool(machine=machine), "minutes": {**self.MINUTES, "at": self.ago(21), "runners": []}},
            limits=[self.week(at=self.ago(200))])
        self.assertEqual(
            {
                "agents": ("", False),
                "machine": ("данные 17 минут назад", True),
                "limit": ("данные 3 ч 20 мин назад", True),
                "checks": ("данные 21 минуту назад", True)},
            {key: (card["age"], card["old"]) for key, card in old["cards"].items()})
        self.assertEqual(("", False), tuple(fresh["cards"]["machine"][key] for key in ("age", "old")))
        # Folded, it is told from a fresh one too.
        self.assertIn("Ноутбук загружен на 40 %, данные 17 минут назад · ", old["strip"])
        self.assertIn("Ноутбук загружен на 40 % · ", fresh["strip"])

    def test_each_window_of_the_claude_limit_says_its_own_age(self):
        def said(week, five):
            [shown] = self.resources(
                {},
                limits=[
                    week,
                    {"level": "ok", "left": 62.5, "name": "5 часов", "detail": "сброс 13:00", "at": self.ago(five)}])
            return shown["cards"]["limit"]["age"], shown["cards"]["limit"]["rest"]
        line = "5 часов: использовано 37,5\u00a0%, сброс 13:00"
        self.assertEqual(("", [f"{line}, данные 40 минут назад"]), said(self.week(), 40))
        self.assertEqual(("данные 40 минут назад", [line]), said(self.week(at=self.ago(40)), 40))
        self.assertEqual(("", [f"{line}, данные 40 минут назад"]), said(self.week(None, "dim", at=None), 40))

    def test_the_agents_say_why_one_stands_idle_and_open_the_range_the_mode_and_the_day(self):
        idle = [{
            "seats": 1,
            "night": None,
            "stood": [7],
            "why": [{"kind": "overload", "repo": None, "names": [], "count": None, "text": "x"}]}]
        full, stands, fixed, over = (each["cards"]["agents"] for each in self.resources(
            {"pool": self.pool(idled={"minutes": 190, "why": "overload"})},
            {"pool": self.pool(idle=idle, idled={"minutes": 0, "why": None})},
            {"pool": self.pool(range=[5, 5], mode="economy", idled={"minutes": 40, "why": None})},
            {"pool": self.pool(working=6, limit=5, free=-1)}))
        self.assertEqual(
            (
                "4 из 5 работают",
                ["fill dim", "80%"],
                "за сутки простаивали 3 ч 10 мин, дольше всего ждали: ноутбук перегружен"),
            tuple(full[key] for key in ("figure", "bar", "line")))
        self.assertEqual("предел меняется сам, от 4 до 8, быстрый режим", full["rest"][0])
        self.assertEqual("1 без дела: ноутбук перегружен, новые ночи не запускаются, уже 7 мин", stands["line"])
        self.assertNotIn("за сутки", "".join([stands["line"], *stands["rest"]]))
        self.assertEqual(
            ("за сутки простаивали 40 мин", "предел постоянный, экономный режим"),
            (fixed["line"], fixed["rest"][0]))
        # Lowered under what ran: the bar is full, and the words say what becomes of the one over it.
        self.assertEqual(
            ("6 из 5 работают", ["fill dim", "100%"], None, "1 сверх предела доработает и закончится"),
            tuple(over[key] for key in ("figure", "bar", "sign", "line")))

    def test_a_repository_with_priority_says_what_it_holds_beside_the_limit_and_why_no_more(self):
        kinds = (*conduct_board.PRIORITY_KINDS, "a kind of tomorrow")
        first = [{
            "repo": "shop",
            "place": at,
            "of": len(kinds),
            "holds": 1,
            "could": 4,
            "why": {"kind": kind, "text": f"as status says {kind}"}}
                 for at, kind in enumerate(kinds, 1)]
        said, none = (each["cards"]["agents"] for each in self.resources(
            {"pool": self.pool(priority=first)},
            {"pool": self.pool()}))
        lines = [each for each in [said["line"], *said["rest"]] if "приоритет" in each]
        self.assertEqual(len(kinds), len(lines))
        self.assertTrue(
            all(line.startswith(f"приоритет {at} из {len(kinds)} у shop: держит 1 из 4 возможных, ") for at, line in enumerate(
                lines,
                1)),
            lines)
        # A kind the page has no words for is said as `status` says it.
        self.assertEqual(
            [f"приоритет {len(kinds)} из {len(kinds)} у shop: держит 1 из 4 возможных, as status says a kind of tomorrow"],
            [line for line in lines if "as status" in line])
        self.assertIn("as status says busy", said["titles"])
        # A run without one, or a server started before there was any.
        self.assertNotIn("приоритет", "".join([none["line"], *none["rest"]]))

    def test_the_moves_of_the_limit_are_told_newest_first_with_their_time_and_reason(self):
        first, last = self.ago(3 * 24 * 60), self.ago(0)
        self.clock = last
        clock = datetime.fromisoformat(last).astimezone().strftime("%H:%M")
        by_owner = {"at": first, "from": 5, "to": "4-8", "by": "the owner in Telegram", "kind": "telegram"}
        by_run = {"at": last, "from": 6, "to": 5, "by": "the run: the machine is overloaded: 127", "kind": "overload"}
        both, none = (each["cards"]["agents"] for each in self.resources(*({"pool": self.pool(moves=moves)} for moves in (
            [by_owner, by_run],
            []))))
        self.assertEqual(f"предел 6 → 5 в {clock}: ноутбук перегружен", both["rest"][0])
        self.assertRegex(both["rest"][1], r"^предел 5 → 4–8 в \d\d\.\d\d\.\d+, \d\d:\d\d: по вашему слову в Telegram$")
        self.assertIn(by_run["by"], both["titles"])
        # The page changes nothing itself, so it says who does.
        self.assertIn("conduct_board.py pairs", both["rest"][-1])
        self.assertEqual("предел не менялся", none["rest"][0])

    def test_every_reason_the_board_gives_an_idle_executor_or_a_move_has_words(self):
        board = conduct_board
        page = whole()
        words = re.search(r"const SEATS = \{(.*?)\};\n", page, re.S)[1]
        self.assertEqual(set(board.IDLE_KINDS), set(re.findall(r"(\w+): (?:w|\(\)) =>", words)))
        moved = re.search(r"const MOVED = \{(.*?)\};", page, re.S)[1]
        self.assertEqual({*board.MOVED_FOR.values(), *board.ASKED_IN}, set(re.findall(r'(\w+): "', moved)))
        idled = re.search(r"const IDLED = \{(.*?)\};", page, re.S)[1]
        self.assertEqual(set(board.IDLE_KINDS), set(re.findall(r'(\w+): "', idled)))
        idle = [{
            "seats": 1,
            "night": None,
            "stood": [],
            "why": [
                {"kind": kind, "repo": "shop", "names": ["s2"], "count": 2, "text": f"as status says {kind}"}]}
            for kind in (*board.IDLE_KINDS, "a kind of tomorrow")]
        idle[0]["stood"] = [3, 7]
        [shown] = self.resources({"pool": self.pool(idle=idle)})
        card = shown["cards"]["agents"]
        lines = [each for each in zip([card["line"], *card["rest"]], card["titles"]) if "без дела" in each[0]]
        self.assertEqual(len(idle), len(lines))
        self.assertTrue(lines[0][0].endswith(", уже 7 мин"), lines[0])
        self.assertEqual("1 без дела: as status says a kind of tomorrow", lines[-1][0])
        for text, title in lines:
            self.assertNotIn("undefined", text)
            self.assertTrue(title.startswith("as status says"), title)

    def test_the_machine_says_one_sentence_for_its_three_values_and_opens_each_with_its_bounds(self):
        read = self.pool()["machine"]
        near = {**read, "use": 85, "marks": {"use": "wait", "queue": "ok", "start": "ok"}}
        over = {
            **near,
            "start": 2.5,
            "marks": {"use": "wait", "queue": "ok", "start": "bad"},
            "trouble": {"level": "bad", "by": "start", "value": 2.5}}
        unbounded = {key: value for key, value in read.items() if key != "room"}
        cards = [each["cards"]["machine"] for each in self.resources(
            *({"pool": self.pool(machine=machine)} for machine in (
                read,
                near,
                over,
                unbounded,
                {"at": self.ago(45), "why": "no counter"},
                None)))]
        self.assertEqual(
            [
                (None, "fill dim", "есть место ещё одному агенту"),
                (None, "fill dim", "загружен работой, все места заняты"),
                (
                    ["sign bad", "✗"],
                    "fill bad",
                    "работа стоит, программы запускаются по 2,5 с уже минуту; новых агентов не добавляю")],
            [(card["sign"], card["bar"][0], card["line"]) for card in cards[:3]])
        self.assertEqual(
            ["загружен на 40 %", "загружен на 85 %", "тормозит: программы запускаются за 2,5 с"],
            [card["figure"] for card in cards[:3]])
        self.assertEqual(
            (
                [
                    "процессор занят на 85\u00a0%, место есть до 60\u00a0%",
                    "ждут процессора: 3, место есть до 20, предел 100",
                    "процесс стартует за 2,50\u00a0с, место есть до 0,15\u00a0с, предел 0,30\u00a0с"],
                ["", "", "bad"]),
            (cards[2]["rest"], cards[2]["marks"]))
        # A server started before the page was changed sends the limits alone.
        self.assertEqual("ждут процессора: 3, предел 100", cards[3]["rest"][1])
        self.assertEqual(
            [
                ("нет данных", None, "замера нет: no counter", "данные 45 минут назад"),
                ("нет данных", None, "замера ещё не было", "")],
            [(card["figure"], card["bar"], card["line"], card["age"]) for card in cards[4:]])

    def test_a_use_the_counter_did_not_give_says_so_in_its_line_alone(self):
        [shown] = self.resources({"pool": self.pool(machine={
            **self.pool()["machine"],
            "fallback": "PDH error 0xc0000bb8"})})
        self.assertEqual(
            [
                "процессор занят на 40\u00a0%, возможно, без виртуальной машины Docker, место есть до 60\u00a0%",
                "ждут процессора: 3, место есть до 20, предел 100"],
            shown["cards"]["machine"]["rest"][:2])

    def test_the_laptop_tells_the_value_that_is_in_trouble_and_what_follows_from_it(self):
        calm, more = self.pool()["machine"], "новых агентов не добавляю"
        full = "загружен работой, все места заняты"
        once = "последний замер выше предела, новые ночи пока не начинаю"
        # The values of the last reading, the trouble of the last minutes, the figure, the bar and the line.
        cases = (
            ({}, None, "загружен на 40 %", "40%", "есть место ещё одному агенту"),
            ({"use": 85}, None, "загружен на 85 %", "85%", full),
            ({"queue": 42}, None, "загружен на 40 %", "40%", full),
            ({"use": 100, "queue": 137}, None, "загружен на 100 %", "100%", once),
            (
                {"queue": 112},
                ("wait", "queue", 112),
                "112 потоков ждут процессора",
                "100%",
                f"процессора подолгу ждут, в очереди 112 потоков; {more}"),
            # The last reading is under the limit, and most of the five minutes' were over it.
            (
                {"queue": 90, "start": 0.24},
                ("wait", "start", 0.24),
                "программы запускаются за 0,24 с",
                "80%",
                "программы запускаются медленно, 0,24 с; последний замер уже в пределах"),
            (
                {"queue": 112, "start": 2.5},
                ("bad", "start", 2.5),
                "тормозит: программы запускаются за 2,5 с",
                "100%",
                f"работа стоит, программы запускаются по 2,5 с уже минуту; {more}"))
        for values, trouble, figure, width, line in cases:
            with self.subTest(values=values):
                read = {**calm, **values, "trouble": trouble and dict(zip(("level", "by", "value"), trouble))}
                read["marks"] = {
                    key: "bad" if read[key] > (calm["limits"][key] or 1000) else "ok" if read[key] < calm["room"][key] else "wait"
                    for key in calm["room"]}
                [shown] = self.resources({"pool": self.pool(machine=read)})
                card, level = shown["cards"]["machine"], trouble[0] if trouble else "dim"
                self.assertEqual(
                    (figure, [f"fill {level}", width], line),
                    tuple(card[key] for key in ("figure", "bar", "line")))
                self.assertEqual(
                    {"dim": None, "wait": ["sign wait", "⚠"], "bad": ["sign bad", "✗"]}[level],
                    card["sign"])
                self.assertEqual((line, [line]), (card["hint"], shown["hints"]))
                name = "Ноутбук:" if level == "wait" else "Ноутбук"
                self.assertTrue(shown["strip"].endswith(f"{name} {figure}"), shown["strip"])
                # Opened, the value in trouble alone has a colour, and it is the card's.
                over = trouble and read["marks"][trouble[1]] == "bad"
                self.assertEqual([level] if over else [], [mark for mark in card["marks"] if mark])

    def test_the_checks_tell_the_longest_wait_a_line_a_runner_and_one_of_the_minutes(self):
        till, shed, yard = (
            {"name": "till", "running": 1, "queued": 4, "wait": 4.2, "busy": 60},
            {"name": "shed", "running": 0, "queued": 0, "wait": 0, "busy": 0},
            {"name": "yard", "why": "403"})
        read = {**self.MINUTES, "runners": [shed, till, yard]}
        calm, late, unknown, empty, some, low, unread, resting = (each["cards"]["checks"] for each in self.resources(*({"minutes": {
            **read,
            **each}} for each in (
                {},
                {"runners": [shed, {**till, "wait": 14.2}], "advice": "overflow"},
                {"runners": [{**till, "wait": None}]},
                {"runners": [shed]},
                {"left": 900, "advice": "local", "ends": "2026-12-30"},
                {"left": 150},
                {
                    "left": None,
                    "why": "GitHub answered 403",
                    "runners": []},
                {"runners": [shed, {**till, "wait": 14.2, "paused": True}]}))))
        self.assertEqual(
            ("ждут до 4 мин", ["fill dim", "42%"], None, "минуты закончились, новые 1 января"),
            tuple(calm[key] for key in ("figure", "bar", "sign", "line")))
        self.assertEqual(
            [
                "shed: проверок нет",
                "till: идёт 1, ждут 4, до 4 мин",
                "yard: очередь не прочитана: 403",
                "проверки только на своём раннере"],
            calm["rest"])
        self.assertEqual(
            ("ждут до 14 мин", ["fill wait", "100%"], ["sign wait", "⚠"], "till: идёт 1, ждут 4, до 14 мин"),
            tuple(late[key] for key in ("figure", "bar", "sign", "line")))
        self.assertEqual(
            [
                "минуты закончились, новые 1 января",
                "shed: проверок нет",
                "очередь длинная, часть проверок можно отдать GitHub"],
            late["rest"])
        self.assertEqual(
            [("ждут 4 проверки", None), ("очереди нет", ["fill dim", "0%"])],
            [(card["figure"], card["bar"]) for card in (unknown, empty)])
        self.assertEqual("использовано 2100 из 3000 минут, хватит до 30 декабря, новые 1 января", some["line"])
        self.assertIn("осталось меньше запаса в 200", low["line"])
        # One on pause is named and asks for nothing, however long its queue waits.
        self.assertEqual(("очереди нет", None), (resting["figure"], resting["sign"]))
        self.assertIn("till: идёт 1, ждут 4, до 14 мин, на паузе", resting["rest"])
        self.assertEqual(
            ("нет данных", None, "минуты неизвестны: GitHub answered 403"),
            tuple(unread[key] for key in ("figure", "bar", "line")))

    def test_a_closed_run_or_one_that_cannot_be_counted_shows_none_of_the_others(self):
        closed = {"open": False, "pool": None, "minutes": None}
        shut, faulty = self.resources(closed, {"pool": {"why": "Refusal: broken", "machine": self.pool()["machine"]}})
        self.assertEqual({}, shut["cards"])
        self.assertEqual(
            {
                "agents": ("нет данных", "не прочитано: Refusal: broken"),
                "machine": ("загружен на 40 %", "есть место ещё одному агенту")},
            {key: (card["figure"], card["line"]) for key, card in faulty["cards"].items()})
        self.assertEqual([None, None], [shut["pool"], faulty["pool"]])

    def test_the_page_draws_no_chart_of_the_day(self):
        page = whole()
        for name in ("dayChart", "CHART_W", "keyline", "<progress", '"progress"'):
            self.assertNotIn(name, page)


if __name__ == "__main__":
    unittest.main()
