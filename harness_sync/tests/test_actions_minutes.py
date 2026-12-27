"""What is left of the included minutes and the advice on it, over answers GitHub's documents give the shape of."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from harness_sync import actions_minutes as am

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
SHOP, TILL = "o/secret-shop", "o/secret-till"
BOUNDS = am.Limits(included=2000, reserve=200, wait=10)


def item(minutes, price=0.006, net=0, **fields):
    return {
        "product": "Actions",
        "sku": "actions_linux",
        "unitType": "Minutes",
        "pricePerUnit": price,
        "grossQuantity": minutes,
        "grossAmount": minutes * price,
        "discountQuantity": minutes,
        "discountAmount": minutes * price,
        "netQuantity": 0,
        "netAmount": net,
        **fields}


def summary(*items, day=None, month=12, year=2026):
    period = {"year": year, "month": month, **({"day": day} if day else {})}
    return {"timePeriod": period, "user": "o", "usageItems": list(items)}


def billing(month, day=(), before=(2026, 12, 23)):
    """A `get` over each repository's items this month and on the day before; the paths it was asked are its `asked`."""
    def get(path):
        get.asked.append(path)
        repo = path.rpartition("repository=")[2].replace("%2F", "/")
        if "&day=" in path:
            year, of, on = before
            return summary(*dict(day).get(repo, ()), day=on, month=of, year=year)
        return summary(*month.get(repo, ()))
    get.asked = []
    return get


class LimitsTest(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as held:
            path = Path(held) / "conduct.json"
            path.write_text(text, encoding="utf-8")
            return am.limits(path)

    def test_an_unset_included_amount_is_unknown_and_the_reserve_still_stands(self):
        self.assertEqual(am.Limits(None, am.RESERVE, am.WAIT), self.read('{"repos": []}'))

    def test_no_value_allows_a_paid_minute(self):
        for actions in (
            {"reserve_minutes": 0},
            {"reserve_minutes": -1},
            {"included_minutes": 0},
            {"paid_minutes": 5},
            {"included_minutes": True},
            {"included_minutes": "2000"},
            [],
            None
        ):
            with self.subTest(actions=actions), self.assertRaises(am.Unread):
                self.read(json.dumps({"actions": actions}))
        with self.assertRaises(am.Unread):
            self.read("{")

    def test_this_repositorys_own_file_reads(self):
        self.assertGreater(am.limits(Path(__file__).resolve().parents[2] / ".harness" / "conduct.json").reserve, 0)


class UsageTest(unittest.TestCase):
    def test_a_summary_gives_the_minutes_used_and_left_and_when_they_end(self):
        get = billing({SHOP: [item(1000)], TILL: [item(138)]}, {SHOP: [item(431)]})
        read = am.usage(get, [SHOP, TILL], BOUNDS, NOW)
        self.assertEqual({"minutes": 1000, "gross": 6, "net": 0}, read["repos"][SHOP])
        self.assertEqual((862, 431, "2026-12-26"), (read["left"], read["pace"], read["ends"]))
        self.assertIn(
            "users/o/settings/billing/usage/summary?year=2026&month=12&product=Actions"
            "&repository=o%2Fsecret-shop",
            get.asked)
        self.assertIn("&month=12&day=23&", get.asked[1])

    def test_an_amount_that_outlasts_the_month_has_no_end(self):
        self.assertIsNone(am.usage(billing({}, {SHOP: [item(10)]}), [SHOP], BOUNDS, NOW)["ends"])
        self.assertIsNone(am.usage(billing({}), [SHOP], BOUNDS, NOW)["ends"])

    def test_the_day_before_the_first_is_the_last_months(self):
        get = billing({}, before=(2026, 12, 31))

        def january(path):
            answer = get(path)
            return answer if "&day=" in path else {**answer, "timePeriod": {"year": 2027, "month": 1}}
        self.assertEqual(2000, am.usage(january, [SHOP], BOUNDS, datetime(2027, 1, 1, 3, tzinfo=timezone.utc))["left"])
        self.assertIn("year=2026&month=12&day=31", get.asked[1])

    def test_a_dearer_runners_minute_takes_more_of_the_included_ones_and_storage_none(self):
        items = [item(100, 0.012), item(5000, unitType="GigabyteHours", sku="actions_storage")]
        read = am.usage(billing({SHOP: items}), [SHOP], BOUNDS, NOW)
        self.assertEqual((100, 1800), (read["repos"][SHOP]["minutes"], read["left"]))

    def test_a_minute_that_cost_money_leaves_none(self):
        self.assertEqual(0, am.usage(billing({SHOP: [item(5, net=0.03)]}), [SHOP], BOUNDS, NOW)["left"])

    def test_more_used_than_included_is_none_left_and_an_unset_amount_is_unknown(self):
        get = billing({SHOP: [item(3000)]})
        self.assertEqual(0, am.usage(get, [SHOP], BOUNDS, NOW)["left"])
        read = am.usage(get, [SHOP], am.Limits(), NOW)
        self.assertEqual((None, None, 3000), (read["left"], read["ends"], read["repos"][SHOP]["minutes"]))

    def test_an_answer_out_of_shape_is_unread_and_never_none_used(self):
        short = item(5)
        del short["grossAmount"]
        for answer in (
            None,
            [],
            {},
            summary(month=11),
            summary(day=3),
            {**summary(), "usageItems": None},
            summary(short),
            summary(item(5, unitType="ComputeUnits")),
            summary(item(5, grossAmount="1")),
            summary(item(5, grossAmount=float("nan"))),
            summary(item(5, grossQuantity=-5))
        ):
            with self.subTest(answer=answer), self.assertRaisesRegex(am.Unread, "out of shape"):
                am.usage(lambda path: answer, [SHOP], BOUNDS, NOW)

    def test_a_403_names_the_permission_it_lacks_and_a_rate_limit_is_not_one(self):
        self.assertIn("Plan, read-only", str(am.refused(403, "users/o/settings/billing/usage/summary?year=2026")))
        self.assertIn("Actions, read-only", str(am.refused(403, f"repos/{SHOP}/actions/runs")))
        self.assertIn("rate limit", str(am.refused(403, "users/o/settings/billing/x", "API rate limit exceeded")))
        self.assertEqual("GitHub answered 500", str(am.refused(500, "users/o/settings/billing/x")))


class AdviceTest(unittest.TestCase):
    def test_it_turns_at_each_bound_and_not_on_it(self):
        for left, wait, said in (
            (199, 0, "stop"),
            (199, 60, "stop"),
            (0, 60, "stop"),
            (200, 10, "local"),
            (200, 10.1, "overflow"),
            (2000, 0, "local"),
            (2000, 60, "overflow")
        ):
            with self.subTest(left=left, wait=wait):
                self.assertEqual(said, am.advice(left, BOUNDS, [None, wait]))

    def test_what_was_not_read_is_neither_plenty_nor_none(self):
        self.assertEqual("local", am.advice(None, BOUNDS, [60]))
        self.assertEqual("local", am.advice(2000, BOUNDS, [None]))
        self.assertEqual("stop", am.advice(100, BOUNDS, [None]))

    def test_no_check_overflows_on_an_unknown_amount_or_one_under_the_reserve(self):
        self.assertIn("not known", am.barred(None, BOUNDS))
        self.assertIn("under the reserve of 200", am.barred(199, BOUNDS))
        self.assertIsNone(am.barred(200, BOUNDS))


class RunnerTest(unittest.TestCase):
    def job(self, status, created, started=None, completed=None, labels=("self-hosted", am.LABEL), steps=({},)):
        at = lambda ago: None if ago is None else (NOW - timedelta(minutes=ago)).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        return {
            "status": status,
            "labels": list(labels),
            "steps": list(steps),
            "created_at": at(created),
            "started_at": at(started),
            "completed_at": at(completed)}

    def read(self, runs, total=None, updated=0):
        """The runs by the query that lists them, each {id: its jobs}, last changed `updated` minutes ago."""
        def get(path):
            if "/jobs?" in path:
                jobs = {k: v for each in runs.values() for k, v in each.items()}[int(path.split("/")[5])]
                return {"total_count": len(jobs), "jobs": jobs}
            listed = next(value for key, value in {
                **dict.fromkeys(("queued", "in_progress", "created"), {}),
                **runs}.items() if key in path.split("?")[1].split("&")[0])
            at = (NOW - timedelta(minutes=updated)).isoformat()
            page = int(path.rpartition("&page=")[2])
            return {
                "total_count": len(listed) if total is None else total,
                "workflow_runs": [{"id": n, "updated_at": at} for n in list(listed)[100 * (page - 1):100 * page]]}
        return am.runner(get, SHOP, NOW)

    def test_it_counts_the_jobs_on_the_runner_and_how_long_they_wait(self):
        read = self.read({
            "queued": {1: [
                self.job("queued", 14),
                self.job("queued", 5),
                self.job("queued", 50, labels=["ubuntu-latest"])]},
            "in_progress": {2: [self.job("in_progress", 20, 15)]},
            "created": {2: [self.job("in_progress", 20, 15)], 3: [self.job("completed", 50, 40, 10)]}})
        self.assertEqual({"queued": 2, "running": 1, "busy": 75, "wait": 14, "waited": 7.5}, read)

    def test_only_the_last_hour_counts_and_a_job_no_runner_took_is_no_work(self):
        read = self.read({
            "in_progress": {1: [self.job("in_progress", 200, 180)]},
            "created": {2: [self.job("completed", 50, 50, 5, steps=())]}})
        self.assertEqual((100, None, 0), (read["busy"], read["waited"], read["wait"]))

    def test_a_run_made_before_the_hour_counts_by_when_it_last_changed(self):
        made = {"created": {1: [self.job("completed", 90, 20, 5)]}}
        self.assertEqual((25, 70), tuple(self.read(made)[key] for key in ("busy", "waited")))
        self.assertEqual((0, None), tuple(self.read(made, updated=61)[key] for key in ("busy", "waited")))
        asked = []
        with self.assertRaises(am.Unread):
            am.runner(lambda path: asked.append(path), SHOP, NOW)
        with mock.patch.object(am, "_runs", side_effect=lambda get, repo, query: asked.append(query) or []):
            am.runner(None, SHOP, NOW)
        self.assertEqual("created=%3E%3D2026-12-23T12:00:00Z", asked[-1])

    def test_every_page_of_runs_is_read(self):
        self.assertEqual(150, self.read({"queued": {n: [self.job("queued", 5)] for n in range(150)}})["queued"])

    def test_a_list_cut_short_or_out_of_shape_is_unread(self):
        with self.assertRaisesRegex(am.Unread, "did not arrive whole"):
            self.read({"queued": {}}, total=101)
        with self.assertRaisesRegex(am.Unread, "did not arrive whole"):
            self.read({"queued": dict.fromkeys(range(1001), [])})
        for answer in (None, {}, {"total_count": 1, "workflow_runs": [{}]}):
            with self.subTest(answer=answer), self.assertRaisesRegex(am.Unread, "out of shape"):
                am.runner(lambda path: answer, SHOP, NOW)


if __name__ == "__main__":
    unittest.main()
