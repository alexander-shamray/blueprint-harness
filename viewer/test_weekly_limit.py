import itertools
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from viewer import read_nights
from viewer import run_viewer as rv
from harness_sync import weekly_limit as wl

DAY, HOUR = 86400, 3600
# A Thursday noon by the machine's own clock, and a reset three and a half days on.
NOW = datetime(2026, 1, 15, 12).timestamp()
RESET = NOW + 3.5 * DAY


def clock(at):
    return datetime.fromtimestamp(at).strftime("%d.%m %H:%M")


class LimitCase(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name).resolve()
        self.file = self.root / "usage.json"
        patch = mock.patch.object(wl, "FILE", str(self.file))
        patch.start()
        self.addCleanup(patch.stop)
        self.enterContext(mock.patch.dict(os.environ, {"GH_LIMIT_DIR": str(self.root / "gh-limit")}))

    def put(self, path, text):
        # Two writes of one length within the clock's tick would read as no change.
        wl.READ.clear()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def reads(self, left=40, at=NOW, reset=RESET, **others):
        """The first reading ever of its windows: what an earlier one left in the history is forgotten."""
        history = self.root / wl.HISTORY
        if history.is_file():
            try:
                points = [each for each in json.loads(history.read_text(encoding="utf-8")) if "window" not in each]
                self.put(history, json.dumps(points))
            except (ValueError, TypeError):
                pass
        self.writes(left, at, reset, **others)

    def writes(self, left=40, at=NOW, reset=RESET, session=None, **others):
        windows = {} if left is None else {"seven_day": {"percent_left": left, "resets_at": reset}}
        for name, (percent, ends) in others.items():
            windows[name] = {"percent_left": percent, "resets_at": ends}
        self.put(
            self.file,
            json.dumps({
                "at": datetime.fromtimestamp(at).astimezone().isoformat(),
                "windows": windows,
                **({"session": session} if session else {})}))

    def kept(self, *records, reset=RESET):
        self.put(
            self.root / wl.HISTORY,
            json.dumps([{"at": at, "left": left, "resets_at": reset} for at, left in records]))

    def history(self):
        return [(each["at"], each["left"]) for each in json.loads((self.root / wl.HISTORY).read_text(encoding="utf-8"))
                if "window" not in each]

    def line(self, now=NOW):
        return wl.line(self.root, now)


class ReadingTests(LimitCase):
    def test_one_window_is_the_week_alone_and_a_second_stands_beside_it(self):
        self.kept((NOW - DAY, 45))
        self.reads()
        week = f"✓ неделя: осталось 40 %, хватит до сброса {clock(RESET)}"
        self.assertEqual(
            [{
                "level": "ok",
                "left": 40,
                "text": week,
                "name": "неделя",
                "detail": f"хватит до сброса {clock(RESET)}",
                "even": 50.0,
                "at": datetime.fromtimestamp(NOW).astimezone().isoformat()}],
            wl.limits(self.root, NOW))
        self.reads(five_hour=(62.5, NOW + HOUR))
        self.assertEqual(
            f"{week} · ✓ 5 часов: осталось 62,5 %, сброс {clock(NOW + HOUR)}",
            self.line())
        self.reads(left=None, five_hour=(62.5, NOW + HOUR))
        self.assertTrue(self.line().startswith("? неделя: нет данных: в замере её нет · ✓ 5 часов: осталось 62,5 %"))

    def test_a_reading_older_than_fifteen_minutes_says_its_age(self):
        for age, said in ((15 * 60, None), (16 * 60, "16 мин"), (3 * HOUR + 300, "3 ч 5 мин"), (50 * HOUR, "2 д 2 ч")):
            with self.subTest(age=age):
                self.reads(at=NOW - age)
                self.assertEqual(
                    "" if said is None else f", замер {said} назад",
                    self.line().partition(clock(RESET))[2])
                # The viewer's card says the age by itself, from the time alone.
                [part] = wl.limits(self.root, NOW)
                self.assertNotIn("замер", part["detail"])
                self.assertEqual(NOW - age, datetime.fromisoformat(part["at"]).timestamp())

    def test_what_gives_no_reading_says_why_and_never_a_percent(self):
        week = {"percent_left": 40, "resets_at": RESET}
        whole = {"at": "2026-01-15T11:59:00", "windows": {"seven_day": week}}

        def shaped(**fields):
            return json.dumps({**whole, "windows": {"seven_day": {**week, **fields}}})
        cases = {
            "нет": [None],
            "записан не целиком или повреждён": ["", json.dumps(whole)[:-9], "\0" * 40],
            "не того вида": [
                "[]",
                "{}",
                json.dumps({**whole, "at": 5}),
                json.dumps({**whole, "windows": []}),
                json.dumps({**whole, "at": "2026-01-16T12:00:00"}),
                shaped(percent_left=None),
                shaped(percent_left=True),
                shaped(percent_left=-1),
                shaped(percent_left=101),
                shaped(percent_left=float("nan")),
                shaped(resets_at=0),
                shaped(resets_at="soon"),
                shaped(resets_at=RESET * 1000)]}
        for why, texts in cases.items():
            for text in texts:
                with self.subTest(why=why, text=text):
                    self.file.unlink(missing_ok=True)
                    if text is not None:
                        self.put(self.file, text)
                    [part] = wl.limits(self.root, NOW)
                    self.assertEqual(("dim", None), (part["level"], part["left"]))
                    self.assertTrue(part["text"].startswith("? неделя: нет данных: файл"), part)
                    self.assertTrue(part["text"].endswith(f"{self.file} {why}"), part)
                    wl.record(self.root, NOW)
                    self.assertFalse((self.root / wl.HISTORY).exists())

    def test_a_reading_past_its_reset_is_not_this_weeks(self):
        self.reads(at=NOW - DAY, reset=NOW, five_hour=(80, NOW + 60))
        week, five = wl.limits(self.root, NOW)
        self.assertEqual(
            ("dim", None, f"? неделя: нет данных: сброс {clock(NOW)} прошёл, а замера после него нет"),
            (week["level"], week["left"], week["text"]))
        self.assertEqual(
            ("неделя", f"нет данных: сброс {clock(NOW)} прошёл, а замера после него нет"),
            (week["name"], week["detail"]))
        self.assertEqual(80, five["left"])

    def test_the_files_path_is_a_key_of_the_settings_and_no_other_file_is_opened(self):
        other = self.root / "elsewhere.json"
        self.reads(left=70)
        self.file.rename(other)
        settings = self.root / ".harness" / "conduct.json"
        self.put(settings, json.dumps({"repos": ["shop"], wl.KEY: str(other)}))
        self.kept((NOW - DAY, 80))
        opened, read = [], Path.read_text
        with mock.patch.object(Path, "read_text", lambda path, **how: opened.append(path) or read(path, **how)):
            self.assertIn("осталось 70 %", self.line())
        self.assertEqual({settings, other, self.root / wl.HISTORY}, set(opened))
        with mock.patch.object(Path, "read_text", side_effect=AssertionError("opened again")):
            self.assertIn("осталось 70 %", self.line())
        for broken in ("[]", '{"usage_file": 5}', "{"):
            self.put(settings, broken)
            self.assertIn(f"файла {self.file} нет", self.line())


class IdleSessionTests(LimitCase):
    """Every open session writes the one file, an idle one the percent of hours ago under the present time."""

    def seen(self, now=NOW):
        return [part["left"] for part in wl.limits(self.root, now)]

    def test_the_readings_of_two_sessions_give_the_lowest_in_any_order(self):
        for order in itertools.permutations((38, 38, 41)):
            with self.subTest(order=order):
                (self.root / wl.HISTORY).unlink(missing_ok=True)
                for after, left in enumerate(order):
                    self.writes(left, NOW + after)
                    shown = self.seen(NOW + after)
                    wl.record(self.root, NOW + after)
                    self.assertEqual([min(order[:after + 1])], shown)
                self.assertEqual([38], self.seen(NOW + 3))

    def test_two_sessions_writing_in_turn_give_one_steady_number_also_from_another_process(self):
        said = set()
        for minute in range(0, 180):
            now = NOW + minute * 60
            self.writes(41 if minute % 2 else 38, now, five_hour=(70 if minute % 2 else 55, NOW + 4 * HOUR))
            wl.record(self.root, now)
            # The conductor's status is a process of its own, with nothing in memory.
            wl.READ.clear()
            said.add(tuple(self.seen(now)))
            self.assertNotIn("замер", self.line(now))
        self.assertEqual({(38, 55)}, said)
        self.assertEqual([(NOW, 38), (NOW + HOUR, 38), (NOW + 2 * HOUR, 38)], self.history())

    def test_a_percent_is_kept_with_when_it_was_first_and_last_seen(self):
        for minute, left in ((0, 40), (1, 38), (2, 41), (3, 38), (4, 41)):
            self.writes(left, NOW + minute * 60)
            self.seen(NOW + minute * 60)
        [kept] = json.loads((self.root / wl.HISTORY).read_text(encoding="utf-8"))
        self.assertEqual(
            {"at": NOW + 180, "since": NOW + 60, "left": 38, "resets_at": RESET, "window": "seven_day"},
            kept)

    def test_a_file_fed_by_idle_sessions_alone_is_told_as_old(self):
        self.writes(38)
        self.seen()
        self.writes(41, NOW + 2 * HOUR)
        self.assertIn("осталось 38 %", self.line(NOW + 2 * HOUR))
        self.assertTrue(self.line(NOW + 2 * HOUR).endswith("замер 2 ч 0 мин назад"))
        wl.record(self.root, NOW + 2 * HOUR)
        wl.record(self.root, NOW + 2 * HOUR)
        self.assertEqual([(NOW, 38)], self.history())

    def test_a_new_reset_starts_anew_and_an_earlier_one_is_passed_over(self):
        self.writes(5)
        self.assertEqual([5], self.seen())
        after = RESET + 60
        self.writes(100, after, RESET + 7 * DAY)
        self.assertEqual([100], self.seen(after))
        self.writes(3, after + 60, RESET)
        self.assertEqual([100], self.seen(after + 60))
        # One reset a few seconds apart is one window.
        self.writes(100, after + 120, RESET + 7 * DAY + 5)
        self.writes(99, after + 180, RESET + 7 * DAY - 5)
        self.assertEqual([99], self.seen(after + 180))

    def test_a_reading_from_ahead_of_the_clock_does_not_outlive_the_true_ones(self):
        ahead = NOW + 30 * DAY
        self.writes(90, ahead, ahead + DAY)
        self.assertEqual([90], self.seen(ahead))
        self.writes(40)
        self.assertEqual([40], self.seen())
        # As far ahead as a reading may be, in its time and its reset both.
        self.writes(39, NOW + wl.STALE, NOW + wl.STALE + 8 * DAY)
        self.assertEqual([39], self.seen())

    def test_a_history_holding_a_rise_is_read_by_its_running_minimum(self):
        # Fifty was seen before the day began, so ten went in it and the forty left last four days, not two and a half.
        self.kept((NOW - DAY - HOUR, 50), (NOW - DAY, 56), (NOW - HOUR, 41))
        self.reads()
        self.assertTrue(self.line().endswith(f"хватит до сброса {clock(RESET)}"), self.line())
        self.kept((NOW - HOUR, 38), (NOW - 60, 41))
        self.reads(41)
        self.assertEqual([38], self.seen())


class EarlyResetTests(LimitCase):
    """The owner may reset the week early: the percent comes back and the window's end stays."""

    def told(self, *readings, start=NOW):
        """What is shown after each (session, percent left), a minute apart, the viewer keeping its history."""
        shown = []
        for minute, (session, left) in enumerate(readings):
            now = start + minute * 60
            self.writes(left, now, session=session)
            wl.record(self.root, now)
            # `status` is a process of its own, with nothing in memory.
            wl.READ.clear()
            shown.append(wl.limits(self.root, now)[0]["left"])
        return shown

    def test_one_sessions_rise_is_a_reset(self):
        self.assertEqual([3, 72], self.told(("a", 3), ("a", 72)))

    def test_a_rise_of_a_session_that_was_behind_is_a_reset_too(self):
        self.assertEqual([41, 38, 60], self.told(("a", 41), ("b", 38), ("a", 60)))

    def test_a_session_opened_after_the_reset_shows_it_once_its_percent_changes(self):
        self.assertEqual(
            [3, 3, 3, 99, 99, 98],
            self.told(("a", 3), ("d", 100), ("a", 3), ("d", 99), ("a", 3), ("d", 98)))

    def test_a_small_rise_well_above_the_kept_percent_is_a_reset(self):
        self.assertEqual([70, 3, 3, 72], self.told(("b", 70), ("a", 3), ("b", 70), ("b", 72)))

    def test_a_percent_that_may_have_changed_before_the_kept_one_was_seen_is_no_reset(self):
        self.assertEqual([60, 40, 40, 39], self.told(("b", 60), ("a", 40), ("b", 55), ("b", 39)))

    def test_a_second_reset_shows_through_a_session_first_seen_after_the_first(self):
        self.assertEqual([3, 72, 50, 50, 100], self.told(("a", 3), ("a", 72), ("a", 50), ("c", 3), ("c", 100)))

    def test_another_sessions_higher_percent_is_an_old_one(self):
        self.assertEqual([38, 38, 38, 38], self.told(("a", 38), ("b", 41), ("a", 38), ("b", 41)))

    def test_answers_of_one_session_out_of_order_are_no_reset(self):
        self.assertEqual([40, 39, 39, 38], self.told(("a", 40), ("a", 39), ("a", 40), ("a", 38)))

    def test_an_idle_sessions_percent_of_before_the_reset_does_not_come_back(self):
        # `b` was seen before the reset, `c` and a reading that names no session were not.
        self.assertEqual(
            [3, 3, 72, 72, 72, 72, 72, 71],
            self.told(("b", 3), ("a", 3), ("a", 72), ("b", 3), ("c", 5), (None, 4), ("b", 3), ("a", 71)))

    def test_a_session_first_seen_after_the_reset_counts_once_its_percent_changes(self):
        self.assertEqual(
            [3, 72, 72, 69, 69, 68, 68],
            self.told(("a", 3), ("a", 72), ("c", 70), ("c", 69), ("b", 3), ("b", 68), ("a", 72)))

    def test_a_second_reset_is_told_as_the_first(self):
        self.assertEqual([3, 72, 50, 100], self.told(("a", 3), ("a", 72), ("a", 50), ("a", 100)))

    def test_the_next_window_forgets_the_reset(self):
        self.told(("a", 3), ("a", 72))
        after = RESET + 60
        for session, left, shown in (("a", 100, 100), ("b", 98, 98), ("a", 100, 98)):
            self.writes(left, after, RESET + 7 * DAY, session=session)
            self.assertEqual(shown, wl.limits(self.root, after)[0]["left"])

    def test_the_pace_is_counted_from_the_reset(self):
        self.kept((NOW - 2 * DAY, 60), (NOW - DAY, 30))
        self.told(("a", 3), ("a", 30))
        reset = NOW + 60
        self.assertEqual(f"✓ неделя: осталось 30 %, сброс {clock(RESET)}", self.line(reset))
        # Six went in three hours, so twenty-four last twelve hours more.
        self.writes(24, reset + 3 * HOUR, session="a")
        self.assertTrue(
            self.line(reset + 3 * HOUR).endswith(
                f": с {clock(reset + 15 * HOUR)} до сброса {clock(RESET)}, дальше продолжит само "
                "(по среднему с досрочного сброса)"),
            self.line(reset + 3 * HOUR))
        # Twelve in twelve hours, so eighteen last eighteen hours more, to the day's own pace.
        self.writes(18, reset + 12 * HOUR, session="a")
        self.assertTrue(
            self.line(reset + 12 * HOUR).endswith(
                f", пауза около 2 д 6 ч: с {clock(reset + 30 * HOUR)} до сброса {clock(RESET)}, дальше продолжит само"),
            self.line(reset + 12 * HOUR))

    def test_a_history_of_no_sessions_is_read(self):
        newest = {"since": NOW - HOUR, "at": NOW - 60, "left": 38, "resets_at": RESET, "window": "seven_day"}
        point = {"at": NOW - HOUR, "left": 38, "resets_at": RESET}
        self.put(self.root / wl.HISTORY, json.dumps([newest, point]))
        self.assertEqual([38, 37, 72], self.told(("a", 41), ("a", 37), ("a", 72)))
        self.assertEqual((NOW - HOUR, 38), self.history()[0])

    def test_a_history_whose_sessions_are_damaged_starts_again(self):
        newest = {"since": NOW, "at": NOW, "left": 3, "resets_at": RESET, "window": "seven_day"}
        for damaged in (
            {"sessions": 5},
            {"sessions": {"a": 3}},
            {"sessions": {"a": ["x", NOW, True]}},
            {"sessions": {"a": [3, None, True]}},
            {"from": NOW},
            {"from": {"at": NOW}}
        ):
            with self.subTest(damaged=damaged):
                self.put(self.root / wl.HISTORY, json.dumps([{**newest, **damaged}]))
                self.assertEqual([40], self.told(("a", 40)))


class PaceTests(LimitCase):
    def test_the_last_days_pace_says_whether_the_week_lasts(self):
        # Eight percent a day make thirty last to the reset; fifteen end them in two days, and a day and a half is lost.
        lasts = f"хватит до сброса {clock(RESET)}"
        for before, level, said in (
            (38, "ok", lasts),
            (
                45,
                "wait",
                f"пауза около 1 д 12 ч: с {clock(NOW + 2 * DAY)} до сброса {clock(RESET)}, дальше продолжит само"),
            (30, "ok", lasts)
        ):
            with self.subTest(before=before):
                self.kept((NOW - 3 * DAY, 99), (NOW - DAY, before), (NOW - HOUR, 31))
                self.reads(left=30)
                [part] = wl.limits(self.root, NOW)
                self.assertEqual((level, said), (part["level"], part["detail"]))

    def test_under_six_hours_of_this_weeks_history_the_weeks_mean_is_used_and_said(self):
        # Seventy percent went in three and a half days, so thirty go in one and a half.
        mean = f": с {clock(NOW + 1.5 * DAY)} до сброса {clock(RESET)}, дальше продолжит само (по среднему за неделю)"
        self.reads(left=30)
        self.assertTrue(self.line().endswith(mean), self.line())
        self.kept((NOW - 5 * HOUR, 31))
        self.assertTrue(self.line().endswith(mean))
        self.kept((NOW - 20 * HOUR, 31), reset=RESET - 7 * DAY)
        self.assertTrue(self.line().endswith(mean))
        self.kept((NOW - 6 * HOUR, 31), reset=RESET + 2)
        self.assertTrue(self.line().endswith(f", хватит до сброса {clock(RESET)}"))
        self.reads(left=30, reset=NOW + 2 * DAY)
        self.put(self.root / wl.HISTORY, "[{")
        self.assertTrue(self.line().endswith(f", хватит до сброса {clock(NOW + 2 * DAY)} (по среднему за неделю)"))

    def test_a_few_percent_used_early_in_the_week_are_no_warning_and_have_no_forecast(self):
        # Six percent in six hours would end the week's tokens days before the reset.
        reset = NOW + 7 * DAY - 6 * HOUR
        self.kept((NOW - 5 * HOUR, 99), reset=reset)
        self.reads(left=94, reset=reset)
        [part] = wl.limits(self.root, NOW)
        self.assertEqual(
            ("ok", f"✓ неделя: осталось 94 %, сброс {clock(reset)}", f"сброс {clock(reset)}"),
            (part["level"], part["text"], part["detail"]))

    def test_a_forecast_below_the_bound_has_no_sign_and_is_told_once_the_readings_span_a_day(self):
        for left, since, level, forecast in (
            (31, DAY, "ok", True),
            (31, DAY - 60, "ok", False),
            (30, DAY, "wait", True),
            (30, DAY - 60, "wait", True)
        ):
            with self.subTest(left=left, since=since):
                self.kept((NOW - since, left + 30))
                self.reads(left=left)
                [part] = wl.limits(self.root, NOW)
                self.assertEqual(
                    (level, wl.SIGNS[level], forecast),
                    (part["level"], part["text"][0], part["detail"].startswith("пауза около ")))
                if not forecast:
                    self.assertEqual(f"сброс {clock(RESET)}", part["detail"])

    def test_the_day_of_readings_is_counted_from_an_early_reset(self):
        reset = NOW + 6 * DAY
        for since, forecast in ((20 * HOUR, False), (DAY, True)):
            with self.subTest(since=since):
                self.put(
                    self.root / wl.HISTORY,
                    json.dumps([
                        {"at": NOW - 30 * HOUR, "left": 50, "resets_at": reset},
                        {
                            "since": NOW - HOUR,
                            "at": NOW - HOUR,
                            "left": 72,
                            "resets_at": reset,
                            "window": "seven_day",
                            "from": {"at": NOW - since, "left": 100},
                            "sessions": {"a": [72, NOW - HOUR, True]}}]))
                self.writes(70, reset=reset, session="a")
                [part] = wl.limits(self.root, NOW)
                self.assertEqual(("ok", forecast), (part["level"], part["detail"].startswith("пауза около ")))

    def test_the_five_hours_window_has_the_same_bound(self):
        reset = NOW + 3 * HOUR
        for left, level, said in ((31, "ok", f"сброс {clock(reset)}"), (30, "pause", "пауза около 2 ч: ")):
            with self.subTest(left=left):
                self.reads(five_hour=(left, reset))
                part = wl.limits(self.root, NOW)[1]
                self.assertEqual(level, part["level"])
                self.assertTrue(part["detail"].startswith(said), part)

    def test_the_colour_goes_by_the_hours_lost_and_not_by_the_percent(self):
        # Ninety-four percent used on the evening of 27 December, and the reset a night away.
        now, reset = datetime(2026, 12, 27, 18).timestamp(), datetime(2026, 12, 28, 2).timestamp()
        for spent, level, said in (
            # So many percent a day went, and six are left.
            (18, "ok", "✓ неделя: осталось 6 %, хватит до сброса 28.12 02:00"),
            (
                24 * 6 * 60 / 367,
                "pause",
                "‖ неделя: осталось 6 %, пауза около 2 ч: с 00:07 до сброса в 02:00, дальше продолжит само"),
            (72, "pause", "‖ неделя: осталось 6 %, пауза около 6 ч: с 20:00 до сброса в 02:00, дальше продолжит само"),
            (73, "wait", "⚠ неделя: осталось 6 %, пауза около 6 ч: с 19:58 до сброса в 02:00, дальше продолжит само")
        ):
            with self.subTest(spent=spent):
                self.kept((now - DAY, 6 + spent), reset=reset)
                self.reads(left=6, at=now, reset=reset)
                [part] = wl.limits(self.root, now)
                self.assertEqual((level, said), (part["level"], part["text"]))
                self.assertEqual(95.2, part["even"])

    def test_a_spent_window_is_a_pause_from_when_it_was_first_seen_so(self):
        for left_over, level in ((5 * HOUR, "pause"), (9 * HOUR, "wait")):
            with self.subTest(left_over=left_over):
                (self.root / wl.HISTORY).unlink(missing_ok=True)
                for at in (NOW, NOW + HOUR):
                    self.writes(0, at, NOW + left_over)
                    [part] = wl.limits(self.root, at)
                    self.assertEqual((level, wl.SIGNS[level]), (part["level"], part["text"][0]))
                    self.assertTrue(
                        part["detail"].startswith(f"пауза около {left_over // HOUR} ч: с 12:00 до сброса в "),
                        part)

    def test_the_five_hours_window_is_never_a_warning_and_has_no_forecast_in_its_first_hour(self):
        for left, reset, level, said in (
            (0, NOW + 2 * HOUR, "pause", "пауза около 2 ч: с 12:00 до сброса в 14:00, дальше продолжит само"),
            (
                10,
                NOW + 2 * HOUR,
                "pause",
                "пауза около 2 ч: с 12:20 до сброса в 14:00, дальше продолжит само (по среднему за 5 часов)"),
            (50, NOW + 4.5 * HOUR, "ok", f"сброс {clock(NOW + 4.5 * HOUR)}")
        ):
            with self.subTest(left=left):
                self.reads(five_hour=(left, reset))
                part = wl.limits(self.root, NOW)[1]
                self.assertEqual((level, said), (part["level"], part["detail"]))

    def test_an_old_readings_pause_that_has_begun_says_since_when(self):
        self.kept((NOW - 2 * DAY, 60))
        self.reads(left=10, at=NOW - DAY)
        self.assertIn(f": с {clock(NOW - 0.8 * DAY)} до сброса {clock(RESET)}, дальше", self.line())
        self.assertTrue(self.line().endswith("замер 1 д 0 ч назад"))


class HistoryTests(LimitCase):
    def test_a_new_reading_is_kept_an_hour_apart_for_two_weeks(self):
        self.kept((NOW - 15 * DAY, 90), (NOW - 13 * DAY, 80))
        for at, left in ((NOW, 40), (NOW, 40), (NOW + HOUR - 1, 39), (NOW + HOUR, 39)):
            self.reads(left, at)
            wl.record(self.root, at)
        self.assertEqual([(NOW - 13 * DAY, 80), (NOW, 40), (NOW + HOUR, 39)], self.history())

    def test_a_damaged_history_starts_again_and_a_reading_of_no_week_is_not_kept(self):
        self.reads(left=None, five_hour=(50, NOW + HOUR))
        wl.record(self.root, NOW)
        self.assertEqual([], self.history())
        for damaged in ("[{", '{"at": 1}', "[1]", '[{"at": "x", "left": 1, "resets_at": 1}]'):
            self.put(self.root / wl.HISTORY, damaged)
            self.reads()
            wl.record(self.root, NOW)
            with self.subTest(damaged=damaged):
                self.assertEqual([(NOW, 40)], self.history())

    def test_the_viewer_keeps_the_reading_it_shows(self):
        now = datetime.now().timestamp()
        self.reads(at=now, reset=now + 3 * DAY)
        # What this machine keeps of GitHub's hourly limit is shown beside it.
        with mock.patch.object(read_nights, "api_limit", return_value=[]):
            shown = rv.Runs(self.root, self.root / "projects", object()).overview(5)["limits"]
        self.assertEqual(wl.line(self.root), " · ".join(part["text"] for part in shown))
        self.assertEqual([40], [left for _, left in self.history()])


if __name__ == "__main__":
    unittest.main()
