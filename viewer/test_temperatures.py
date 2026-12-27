"""The temperatures of the processor and the card: how they are read, over made-up libraries, and what the page shows of them."""

import ctypes
import itertools
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from viewer import run_viewer as rv
from viewer import temperatures
from viewer import test_page_memory as pages
from viewer import test_page_phone as phone
from viewer.test_page_touch import InParts
from viewer.test_run_viewer import RUN, ScriptCase

GIB = 1 << 30


class Pdh:
    """`pdh.dll` with the zones it is given, [(tenths of a kelvin, status)], and the calls that are to fail once."""

    def __init__(self, *zones):
        self.zones, self.fails, self.opened, self.closed = zones, {}, 0, 0

    def _code(self, call):
        return self.fails.pop(call, 0)

    def PdhOpenQueryW(self, source, user, query):
        self.opened += 1
        query._obj.value = self.opened
        return self._code("open")

    def PdhAddEnglishCounterW(self, query, name, user, counter):
        assert name.value == r"\Thermal Zone Information(*)\High Precision Temperature", name
        counter._obj.value = 1
        return self._code("add")

    def PdhCollectQueryData(self, query):
        return self._code("collect")

    def PdhGetFormattedCounterArrayW(self, counter, form, size, count, held):
        count._obj.value = len(self.zones)
        size._obj.value = len(self.zones) * 24 + 7
        if held is None:
            return -(1 << 32) + temperatures.PDH_MORE_DATA
        for item, (value, status) in zip(held, self.zones):
            item.value.double, item.value.status = value, status
        return self._code("array")

    def PdhCloseQuery(self, query):
        self.closed += 1


class Nvml:
    """`nvml.dll` with the numbers of one card, a code for what the card does not tell."""

    def __init__(self, **tells):
        self.tells = {
            "temp": 51,
            "use": 7,
            "memory": (16 * GIB, 15 * GIB, GIB),
            "power": 18_500,
            "power_limit": 129_000,
            "clock": 210,
            "clock_limit": 2100,
            **tells}
        self.init, self.cards, self.handle, self.on, self.begun = 0, 1, 0, False, 0
        self.nvmlErrorString = mock.Mock(side_effect=lambda code: f"code {code}".encode())
        for name, key in (
            ("Temperature", "temp"),
            ("PowerUsage", "power"),
            ("EnforcedPowerLimit", "power_limit"),
            ("ClockInfo", "clock"),
            ("MaxClockInfo", "clock_limit"),
            ("UtilizationRates", "use"),
            ("MemoryInfo", "memory")
        ):
            setattr(self, f"nvmlDeviceGet{name}", lambda device, *more, key=key: self._tell(key, more[-1]._obj))

    def _tell(self, key, held):
        value = self.tells[key]
        if isinstance(value, Exception):
            raise value
        if isinstance(value, str):
            return int(value)
        if key == "use":
            held.gpu = value
        elif key == "memory":
            held.total, held.free, held.used = value
        else:
            held.value = value
        return 0

    def nvmlInit_v2(self):
        self.on, self.begun = not self.init, self.begun + (not self.init)
        return self.init

    def nvmlShutdown(self):
        assert self.on
        self.on = False

    def nvmlDeviceGetCount_v2(self, count):
        count._obj.value = self.cards
        return 0

    def nvmlDeviceGetHandleByIndex_v2(self, index, device):
        device._obj.value = 1
        # An index past the last card is an invalid argument.
        return self.handle if index < self.cards else 2

    def nvmlDeviceGetName(self, device, name, size):
        name.value = b"RTX of the suite"
        return 0


class SensorTests(unittest.TestCase):
    def test_the_processor_is_the_hottest_zone_that_works_in_whole_degrees(self):
        pdh = Pdh((3231.5, 0), (3442.0, 1), (3999.0, 0xC0000BC6), (0, 0))
        zones = temperatures.WindowsZones(lambda: pdh)
        self.assertEqual([71, 71], [zones(), zones()])
        # One query serves every reading: the first of a process takes about a second.
        self.assertEqual((1, 0), (pdh.opened, pdh.closed))

    def test_a_counter_that_fails_once_is_opened_anew(self):
        for call in ("open", "add", "collect", "array"):
            with self.subTest(call):
                pdh = Pdh((3431.5, 0))
                pdh.fails = {call: -(1 << 32) + 0x800007D5}
                zones = temperatures.WindowsZones(lambda pdh=pdh: pdh)
                with self.assertRaisesRegex(temperatures.Unread, "0x800007d5"):
                    zones()
                self.assertEqual((70, 2, 1), (zones(), pdh.opened, pdh.closed))

    def test_no_zone_or_one_at_zero_kelvin_is_no_temperature(self):
        for zones in ((), ((0, 0),), ((3431.5, 0xC0000BC6),)):
            with self.subTest(zones), self.assertRaisesRegex(temperatures.Unread, "ни одной зоны"):
                temperatures.WindowsZones(lambda zones=zones: Pdh(*zones))()

    def test_linux_tells_the_processors_zone_from_the_others_and_takes_the_hottest_where_none_is_one(self):
        with tempfile.TemporaryDirectory() as held:
            def zone(at, kind, temp):
                folder = Path(held) / f"thermal_zone{at}"
                folder.mkdir(exist_ok=True)
                (folder / "type").write_text(f"{kind}\n")
                (folder / "temp").write_text(temp)
            with self.assertRaises(temperatures.Unread):
                temperatures.linux_zones(Path(held))
            zone(0, "acpitz", "27800\n")
            zone(1, "iwlwifi_1", "91000\n")
            self.assertEqual(91, temperatures.linux_zones(Path(held)))
            zone(2, "x86_pkg_temp", "64400\n")
            zone(3, "cpu-thermal", "not a number")
            self.assertEqual(64, temperatures.linux_zones(Path(held)))

    def test_the_card_tells_its_numbers_and_why_it_keeps_one_back(self):
        whole = temperatures.Card(lambda: Nvml())()
        self.assertEqual(
            {
                "name": "RTX of the suite",
                "temp": 51,
                "use": 7,
                "memory": [GIB, 16 * GIB],
                "power": 18.5,
                "power_limit": 129,
                "clock": 210,
                "clock_limit": 2100,
                "lacks": {}},
            whole)
        some = temperatures.Card(lambda: Nvml(power_limit="3", clock=AttributeError("no such call")))()
        self.assertEqual(
            {"power_limit": "драйвер NVIDIA ответил: code 3", "clock": "этот драйвер NVIDIA этого не сообщает"},
            some["lacks"])
        self.assertEqual((51, False), (some["temp"], "clock" in some))

    def test_no_driver_and_no_card_are_told_apart(self):
        def absent():
            raise FileNotFoundError("nvml.dll")
        for load, why in (
            (absent, "нет драйвера NVIDIA"),
            (self.nvml(init=9), "драйвер NVIDIA не загружен"),
            (self.nvml(cards=0), "нет карты NVIDIA"),
            (self.nvml(handle=999), "драйвер NVIDIA ответил: code 999")
        ):
            with self.subTest(why), self.assertRaises(temperatures.Unread) as raised:
                temperatures.Card(load)()
            self.assertEqual(why, str(raised.exception))

    @staticmethod
    def nvml(**fields):
        made = Nvml()
        made.__dict__.update(fields)
        return lambda: made

    def test_a_card_that_is_lost_is_found_again(self):
        nvml = Nvml()
        card, kept = temperatures.Card(lambda: nvml), dict(nvml.tells)
        self.assertEqual((51, 51, 1), (card()["temp"], card()["temp"], nvml.begun))
        nvml.tells = dict.fromkeys(kept, "15")
        with self.assertRaisesRegex(temperatures.Unread, "code 15"):
            card()
        self.assertFalse(nvml.on)
        nvml.tells = kept
        self.assertEqual((51, 2), (card()["temp"], nvml.begun))


class ReaderTests(unittest.TestCase):
    def reader(self, *cpu, gpu=None, clock=None):
        """One whose processor gives each of `cpu` in turn, and fails where that is words."""
        given = iter(cpu)

        def processor():
            value = next(given)
            if isinstance(value, str):
                raise temperatures.Unread(value)
            return value
        return temperatures.Temperatures(
            processor,
            gpu or (lambda: {"temp": 50, "lacks": {}}),
            clock or itertools.count(1000, 5).__next__)

    def test_a_reading_that_fails_once_says_why_leaves_a_hole_in_the_line_and_comes_back(self):
        reader, told = self.reader(70, "нет зоны", 72), []
        for _ in range(3):
            reader.read()
            told.append(reader.now()["cpu"])
        self.assertEqual([{"temp": 70}, {"why": "нет зоны"}, {"temp": 72}], told)
        self.assertEqual([[1000, 70, 50], [1005, None, 50], [1010, 72, 50]], reader.now()["line"])
        self.assertEqual("1970-01-01T00:16:50+00:00", reader.now()["at"])

    def test_a_library_that_lacks_a_call_ends_no_reading(self):
        def broken():
            raise AttributeError("function 'x' not found")
        reader = self.reader(70, gpu=broken)
        reader.read()
        self.assertEqual({"why": "AttributeError: function 'x' not found"}, reader.now()["gpu"])

    def test_ten_minutes_are_kept_and_none_that_are_yet_to_come(self):
        reader = self.reader(*[70] * 5, clock=iter([1000, 1300, 1601, 1900, 1200]).__next__)
        kept = []
        for _ in range(5):
            reader.read()
            kept.append([at for at, *_ in reader.now()["line"]])
        self.assertEqual([[1000], [1000, 1300], [1300, 1601], [1601, 1900], [1200]], kept)

    def test_it_reads_each_five_seconds_while_a_page_asks_and_each_thirty_otherwise(self):
        reader, waits, asks = self.reader(*[70] * 5), [], iter([False, True, True, False])
        now = mock.Mock(return_value=0)

        def wait(seconds):
            waits.append(seconds)
            now.return_value += seconds
            asked = next(asks, None)
            if asked is None:
                raise StopAsyncIteration
            if asked:
                reader.now()
        reader.woken = mock.Mock(wait=wait)
        with mock.patch.object(temperatures.time, "monotonic", now), self.assertRaises(StopAsyncIteration):
            reader._keep()
        self.assertEqual([30, 30, 5, 5, 5], waits)
        # The first page to ask is what woke it.
        self.assertEqual(1, reader.woken.set.call_count)

    def test_the_server_gives_the_page_what_the_reader_has_and_none_without_one(self):
        with tempfile.TemporaryDirectory() as held:
            for given, heat in (({}, None), ({"heat": lambda: {"at": "now"}}, {"at": "now"})):
                self.assertEqual(heat, rv.Runs(held, held, object(), **given).overview(5)["heat"])

    def test_a_reading_starts_no_process(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a process")), mock.patch(
            "os.system",
            side_effect=AssertionError("a process")
        ):
            reader = temperatures.Temperatures()
            reader.read()
        # Whatever this machine has, each of the two is a number or a reason.
        self.assertTrue(
            all(each.get("why") or "temp" in each or each.get("lacks") for each in (
                reader.last["cpu"],
                reader.last["gpu"])),
            reader.last)

    @unittest.skipUnless(os.name == "nt", "the counter is Windows'")
    def test_the_items_of_the_counter_are_as_wide_as_windows_writes_them(self):
        self.assertEqual((24, 16), (ctypes.sizeof(temperatures._Item), temperatures._Value.double.offset + 8))


def heat(cpu=70, gpu=51, minutes=0, **more):
    """A reading as the server gives it; words in the place of a number are why there is none."""
    at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    end = round(at.timestamp())
    card = {
        "name": "RTX",
        "temp": gpu,
        "use": 0,
        "memory": [GIB * 1.5, GIB * 16],
        "power": 18.4,
        "power_limit": 129.3,
        "clock": 210,
        "clock_limit": 2100,
        "lacks": {}}
    return {
        "at": at.isoformat(),
        "cpu": {"why": cpu} if isinstance(cpu, str) else {"temp": cpu},
        "gpu": {"why": gpu} if isinstance(gpu, str) else {**card, **more},
        "limits": temperatures.LIMITS,
        "line": [[
            end - 600 + 5 * n,
            None if isinstance(cpu, str) else cpu - 8 + n % 9,
            None if isinstance(gpu, str) else gpu - 1]
                  for n in range(120)] + [[
                      end,
                      None if isinstance(cpu, str) else cpu,
                      None if isinstance(gpu, str) else gpu]]}


DRIVER = r"""
const seen = [], every = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => every(kid, test))];
const spaced = text => text.replaceAll("\u00a0", " ");
(async () => {
  for (const all of given) {
    fetch = async () => ({ ok: true, json: async () => all }); drawn = "";
    await runs();
    const card = $("rows").kids.find(card => card.dataset.row === "machine"), brief = $("strip").kids.find(kid => kid.kids && !/Агенты/.test(kid.textContent));
    if (!card) { seen.push(null); continue; }
    const name = every(card, node => node.dataset?.key === "card/machine")[0]; if (name && !unfolded.has("card/machine")) name.onclick(); else if (name) { name.onclick(); name.onclick(); }
    const [cap, figure, bar, line, rest] = card.kids, warm = node => every(node, each => /^warm/.test(each.className ?? "")).map(part => [part.className.trim(), spaced(part.textContent)]);
    seen.push({ strip: spaced(brief.textContent), state: brief.className, parts: warm(brief), same: JSON.stringify(warm(brief)) === JSON.stringify(warm(figure)), figure: spaced(figure.textContent), hint: figure.title ?? "", sign: cap.kids[0].kids[1]?.className ?? null,
      bar: [bar.className, bar.kids[0]?.style.width ?? null], line: spaced(line.textContent), chart: every(card, node => node.attrs?.class === "heat").length,
      gauges: every(card, node => node.className === "gauge").map(row => [spaced(row.kids[0].textContent), spaced(row.kids[1].textContent), row.kids[2]?.kids[0].style.width ?? null]), rest: (rest?.kids ?? []).map(li => spaced(li.textContent)) });
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""


class PageTests(ScriptCase):
    def shown(self, *given):
        """The machine's card for each (heat, the conductor's reading, None with no run open and "" with none made yet)."""
        run = {"run": RUN, "open": True, "questions": [], "steps": []}
        pool = {
            "working": 1,
            "limit": 2,
            "range": [2, 2],
            "free": 1,
            "kept": False,
            "mode": "speed",
            "moves": [],
            "idle": [],
            "idled": None}
        return self.drive(
            DRIVER,
            [{
                "nights": [],
                "limits": [],
                "heat": warm,
                "conducts": [] if read is None else [{**run, "pool": {**pool, "machine": read or None}}]}
             for warm, read in given])

    @staticmethod
    def load(use=82, minutes=1, **fields):
        read = {"use": use, "queue": 3, "start": 0.06, **fields}
        room, limits = {"use": 90, "queue": 20, "start": 0.15}, {"use": None, "queue": 100, "start": 0.3}
        marks = {key: "bad" if read[key] > (limits[key] or 1000) else "ok" if read[key] < room[key] else "wait" for key in room}
        return {
            "at": (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(),
            **read,
            "marks": marks,
            "room": room,
            "limits": limits}

    def test_both_stand_in_the_place_of_the_laptop_with_the_load_the_conductor_read(self):
        [both] = self.shown((heat(), self.load()))
        self.assertEqual(
            ("ЦП 70° · 82 % · ГП 51° · 0 %", "", [["warm", "ЦП 70° · 82 %"], ["warm", "ГП 51° · 0 %"]], True, None),
            tuple(both[key] for key in ("strip", "state", "parts", "same", "sign")))
        self.assertEqual(
            ("есть место ещё одному агенту", ["fill dim", "82%"], 1),
            (both["line"], both["bar"], both["chart"]))
        self.assertEqual(
            [
                ["ЦП, температура", "70 °C", "79.5%"],
                ["ЦП, загрузка", "82 %", "82%"],
                ["ГП, температура", "51 °C", "65.4%"],
                ["ГП, загрузка", "0 %", "0%"],
                ["ГП, память", "1,5 из 16 ГБ", "9.4%"],
                ["ГП, мощность", "18 из 129 Вт", "14.2%"],
                ["ГП, частота", "210 из 2100 МГц", "10%"]],
            both["gauges"])
        self.assertIn("самая горячая из зон, о которых сообщает Windows", both["hint"])

    def test_each_colour_begins_at_its_bound_with_a_sign_and_a_word(self):
        cases = (
            (78, 65, "", ""),
            (87, 77, "", ""),
            (88, 77, "wait", ""),
            (60, 78, "", "wait"),
            (100, 95, "wait", "wait"))
        words = {"": "", "wait": " горячо"}
        signs = {"": "", "wait": "⚠"}
        for (cpu, gpu, one, other), shown in zip(
            cases,
            self.shown(*((heat(cpu, gpu), self.load()) for cpu, gpu, *_ in cases))
        ):
            with self.subTest(cpu=cpu, gpu=gpu):
                self.assertEqual(
                    [
                        [f"warm {one}".strip(), f"{signs[one]}ЦП {cpu}°{words[one]} · 82 %"],
                        [f"warm {other}".strip(), f"{signs[other]}ГП {gpu}°{words[other]} · 0 %"]],
                    shown["parts"])
                worst = one or other
                self.assertEqual(
                    (f"sign {worst}" if worst else None, f"fill {worst or 'dim'}"),
                    (shown["sign"], shown["bar"][0]))
                self.assertEqual("горячо" in shown["line"], bool(worst))
                # The state of the load is well, so the whole line is not coloured for a hot part.
                self.assertEqual("", shown["state"])

    def test_trouble_of_the_load_is_told_beside_the_heat(self):
        slow = {"level": "wait", "by": "queue", "value": 120}
        stands = {"level": "bad", "by": "start", "value": 2.4}
        busy, wait, bad, both, cooler = self.shown(
            (heat(), self.load(queue=42)),
            (heat(), self.load(queue=120, trouble=slow)),
            (heat(90), self.load(start=2.4, trouble=stands)),
            (heat(90), self.load(queue=120, trouble=slow)),
            (heat(90), self.load(queue=42)))
        # A machine at work, with no room for one more, has neither sign nor colour.
        self.assertEqual(
            ("", None, "ЦП 70° · 82 % · ГП 51° · 0 %", "загружен работой, все места заняты", ["fill dim", "82%"]),
            tuple(busy[key] for key in ("state", "sign", "strip", "line", "bar")))
        said = "120 потоков ждут процессора, процессора подолгу ждут, в очереди 120 потоков; новых агентов не добавляю"
        self.assertEqual(
            (
                "wait",
                "sign wait",
                "⚠ЦП 70° · 82 % · ГП 51° · 0 %, 120 потоков ждут процессора",
                said,
                ["fill wait", "100%"]),
            tuple(wait[key] for key in ("state", "sign", "strip", "line", "bar")))
        # The graver of the two has the bar and the line, and the other is told under it.
        self.assertEqual(("bad", "sign bad", ["fill bad", "100%"]), tuple(bad[key] for key in ("state", "sign", "bar")))
        self.assertIn("работа стоит, программы запускаются по 2,4 с уже минуту; новых агентов", bad["line"])
        self.assertEqual(said, both["line"])
        self.assertEqual("ЦП горячо: 90 °C, предел 88 °C", cooler["line"])
        self.assertIn("загружен работой, все места заняты", cooler["rest"])
        for shown in (bad, both):
            self.assertIn("ЦП горячо: 90 °C, предел 88 °C", shown["rest"])

    def test_what_cannot_be_read_is_left_out_and_said_with_its_reason(self):
        no_card, no_zone, neither, some = self.shown(
            (heat(gpu="нет карты NVIDIA"), self.load()),
            (heat("нет зоны"), self.load()),
            (heat("нет зоны", "нет драйвера NVIDIA"), None),
            (heat(clock=None, lacks={"clock": "code 3", "clock_limit": "code 3"}), None))
        self.assertEqual("ЦП 70° · 82 %", no_card["strip"])
        self.assertEqual(["ЦП, температура", "ЦП, загрузка"], [name for name, *_ in no_card["gauges"]])
        self.assertIn("не прочитано: ГП: нет карты NVIDIA", no_card["hint"])
        self.assertIn("не прочитано: ГП: нет карты NVIDIA", no_card["rest"])
        self.assertEqual("ЦП 82 % · ГП 51° · 0 %", no_zone["strip"])
        self.assertIn("не прочитано: ЦП: нет зоны", no_zone["hint"])
        self.assertNotIn("самая горячая", no_zone["hint"])
        self.assertEqual(
            ("нет данных", "не прочитано: ЦП: нет зоны", 0, ["fill unread", None]),
            tuple(neither[key] for key in ("figure", "line", "chart", "bar")))
        self.assertIn("не прочитано: ГП, частота: code 3", some["rest"])
        self.assertNotIn("ГП, частота", [name for name, *_ in some["gauges"]])

    def test_with_no_run_open_the_temperatures_stand_alone_and_an_old_load_leaves_their_line(self):
        alone, late, unread, first, stale = self.shown(
            (heat(), None),
            (heat(), self.load(minutes=17)),
            (heat(), {"at": None, "why": "no counter"}),
            (heat(), ""),
            (heat(minutes=17), self.load()))
        self.assertEqual(
            ("ЦП 70° · ГП 51° · 0 %", "за 10 минут: ЦП 62–70°, ГП 50–51°", ["fill dim", "79.5%"]),
            tuple(alone[key] for key in ("strip", "line", "bar")))
        self.assertEqual(
            ("⚠ЦП 70° · ГП 51° · 0 %", "замера нет 17 мин, число агентов не увеличиваю"),
            (late["strip"], late["line"]))
        self.assertIn(["ЦП, загрузка, данные 17 минут назад", "82 %", "82%"], late["gauges"])
        self.assertEqual("замера нет: no counter", unread["line"])
        self.assertEqual(("ЦП 70° · ГП 51° · 0 %", "замера ещё не было"), (first["strip"], first["line"]))
        self.assertTrue(stale["strip"].endswith("0 %, данные 17 минут назад"), stale["strip"])
        self.assertIn("old", stale["state"])

    def test_with_no_reading_of_its_own_the_card_is_the_laptops_as_before(self):
        before, none = self.shown((None, self.load()), (None, None))
        self.assertEqual(("Ноутбук загружен на 82 %", 0, None), (before["strip"], before["chart"], none))


CASES = r"""
const cases = {}, SINCE = new Date().toISOString(), FACTS = { use: 82, queue: 3, start: 0.06, marks: { use: "ok", queue: "ok", start: "ok" }, room: { use: 90, queue: 20, start: 0.15 }, limits: { use: null, queue: 100, start: 0.3 } };
const warmed = (changed = {}) => { const { conducts: [run], ...runs } = given.runs, now = new Date().toISOString();
  return { runs: { ...runs, heat: { ...HEAT, at: now, ...changed }, limits: [{ level: "ok", left: 29.5, text: "", name: "неделя", detail: "хватит до сброса", at: SINCE }], conducts: [{ ...run, pool: { ...run.pool, machine: { ...FACTS, at: SINCE } } }] } }; };
const machine = () => $('[data-row="machine"]'), name = () => machine().querySelector(".cap button"), box = e => e.getBoundingClientRect();
const outside = card => { const a = box(card); return [...card.querySelectorAll("*")].filter(e => { const b = box(e); return b.width && (b.left < a.left - 1 || b.right > a.right + 1 || b.bottom > a.bottom + 1); }).map(e => e.outerHTML.slice(0, 120)); };
for (const hot of [false, true]) cases[`the card and its chart fit at every width${hot ? ", hot" : ""}`] = async () => {
  const cpu = { temp: 91 }, gpu = { ...HEAT.gpu, temp: 80 }, end = HEAT.line.at(-1)[0];
  for (const width of [1600, 1280, 700, 390, 360]) { frame.style.width = `${width}px`; await open("/", null, warmed(hot ? { cpu, gpu, line: [...HEAT.line.slice(0, -1), [end, 91, 80]] } : {})); wide();
    same([outside(machine()), new Set($$(".res").map(e => Math.round(box(e).height))).size], [[], 1], `closed at ${width}`);
    same($$(".fig .warm .sign").filter(e => { const words = doc.createRange(), at = box(e); words.selectNodeContents(e.nextSibling); const [first] = words.getClientRects(); return first.top > (at.top + at.bottom) / 2; }).length, 0, `a sign beside its words at ${width}`); name().click();
    same([outside(machine()), $$(".gauge").length, box($(".heat")).width > 200, doc.documentElement.scrollWidth <= width], [[], 7, true, true], `opened at ${width}`);
    const ends = $$(".heat .end").map(e => box(e)); same([ends.length, ends.every(e => e.right <= box($(".heat")).right + 1), ends[1].top - ends[0].top > 8 || ends[0].top - ends[1].top > 8], [2, true, true], `the names at ${width}`);
    $("#resources > summary").click(); same([$("#strip").offsetWidth > 0, box($("#resources > summary")).right <= width], [true, true], `folded at ${width}`); }
  frame.style.width = "";
};
cases["a new reading changes the card alone, and keeps its focus, its fold and the point told"] = async () => {
  await open("/", null, warmed()); name().click(); name().focus(); const row = $("#runs .task"), agents = $('[data-row="agents"]'), was = machine(), told = () => $(".heat").nextElementSibling.textContent;
  const send = type => { const { left, top, width } = box($(".heat")); $(".heat").dispatchEvent(new win.PointerEvent(type, { clientX: left + width * 100 / 320, clientY: top + 20, bubbles: true })); };
  same(told(), "за 10 минут: ЦП 62–70°, ГП 50–51°", "the range"); send("pointermove"); const point = told(); same([/^\d\d:\d\d:\d\d: ЦП \d\d°, ГП 50°$/.test(point), $(".probe").getAttribute("d") !== ""], [true, true], `the point: ${point}`);
  await post("/given", warmed({ cpu: { temp: 89 } })); await until(() => machine() !== was && machine().textContent.includes("горячо"), "the new reading");
  // The minute turning draws the whole page anew, which is no fault of the reading.
  same([name().getAttribute("aria-expanded"), doc.activeElement === name(), told()], ["true", true, point], "as it was");
  if (new Date().getSeconds() > 5) same([$("#runs .task") === row, $('[data-row="agents"]') === agents], [true, true], "the rest of the page");
  same($("#strip").textContent.includes("89°"), true, "the line of the folded panel"); $(".heat").dispatchEvent(new win.PointerEvent("pointerleave")); same(told().startsWith("за 10 минут"), true, "left");
};
cases["a line is broken where a reading is missing, and one with no card is one line"] = async () => {
  const line = HEAT.line.map(([at, cpu], n) => [at, n > 40 && n < 60 ? null : cpu, null]);
  await open("/", null, warmed({ gpu: { why: "нет карты NVIDIA" }, line })); name().click();
  same([$(".heat .cpu").getAttribute("d").match(/M/g).length, $$(".heat .gpu").length, $$(".heat .end").length], [2, 0, 1], "the lines");
};
"""


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class BrowserTests(InParts, unittest.TestCase):
    def test_the_card_in_a_browser(self):
        with mock.patch.object(pages, "TOOLS", f"const HEAT = {pages.json.dumps(heat())};" + pages.TOOLS):
            self.hold(4, CASES, ("name => /fit/.test(name)", "name => !/fit/.test(name)"), handler=phone.handler)


if __name__ == "__main__":
    unittest.main()
