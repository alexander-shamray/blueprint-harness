"""`suite-seconds`: which runs it believes, the file it writes, and when it asks for a new cut."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness_sync import suite_seconds
from harness_sync.action_pins import AUTHOR, PinError
from harness_sync.tests.test_main_red_job import ROOT

SHA = "a" * 40


def line(classes: dict[str, float], part: str | None = None, system: str = "win32", **facts) -> dict:
    return {
        "os": system,
        "mode": f"slice {part}" if part else "whole",
        "exit": 0,
        "wall": 100.0,
        "classes": classes,
        "tests": len(classes),
        "discovered": len(classes),
        **facts}


def slices(*cut: dict[str, float], system: str = "win32", wall: float = 100.0) -> list[dict]:
    total = sum(len(classes) for classes in cut)
    return [line(classes, f"{n}/{len(cut)}", system, discovered=total, wall=wall) for n, classes in enumerate(cut, 1)]


class WhichRunsItBelieves(unittest.TestCase):
    def test_a_whole_green_suite_is_believed_whole_or_in_slices(self) -> None:
        one, cut = [line({"m.A": 1.0})], slices({"m.A": 1.0}, {"m.B": 2.0})
        self.assertEqual(one, suite_seconds.whole(one))
        self.assertEqual(cut, suite_seconds.whole(cut[::-1]))
        cut = [{**one, "mode": f"slice {part}"} for one, part in zip(
            slices({"m.A": 1.0}, {"m.B": 2.0}, {"m.C": 2.0}),
            ("1-9/12", "10-11/12", "12/12"))]
        self.assertEqual(cut, suite_seconds.whole(cut[::-1]))

    def test_anything_less_than_the_suite_once_is_not(self) -> None:
        cut = slices({"m.A": 1.0}, {"m.B": 2.0})
        cases = {
            "nothing": [],
            "a slice short": cut[:1],
            "a slice twice": [cut[0], cut[0]],
            "a slice twice beside the rest": [*cut, cut[0]],
            "a red slice": [cut[0], {**cut[1], "exit": 1}],
            "a red whole": [line({"m.A": 1.0}, exit=1)],
            "spans that overlap": [{**cut[0], "mode": "slice 1-2/3"}, {**cut[1], "mode": "slice 2-3/3"}],
            "spans that miss a slice": [{**cut[0], "mode": "slice 1-2/4"}, {**cut[1], "mode": "slice 4/4"}],
            "two counts": [cut[0], {**cut[1], "mode": "slice 2/3"}],
            "tests in no slice": [cut[0], {**cut[1], "tests": 0}],
            "a selection": [line({}, mode="selective")]}
        for name, lines in cases.items():
            with self.subTest(name):
                self.assertIsNone(suite_seconds.whole(lines))

    def test_each_system_takes_its_own_last_run_that_timed_it(self) -> None:
        # A leg `main` had proved ran nothing, so the newest run may time one system and not another. Its commit is the
        # newest that timed it, and its seconds the median of both.
        kept = {
            3: [line({"m.A": 3.0}, system="linux")],
            2: [],
            1: [line({"m.A": 1.0}, system=system) for system in suite_seconds.SYSTEMS]}
        listed = json.dumps([{"databaseId": n, "headSha": str(n) * 40} for n in (3, 2, 1)])
        timed = suite_seconds.newest(lambda args: listed, lambda run, gh: kept[run])
        self.assertEqual(
            {"darwin": "1" * 40, "linux": "3" * 40, "win32": "1" * 40},
            {system: one.commit for system, one in timed.items()})
        self.assertEqual({"m.A": 2.0}, timed["linux"].classes)

    def test_a_class_is_the_median_of_the_last_runs_that_timed_it(self) -> None:
        # The newest names the classes: one since dropped is no row, and one just added is what the newest took. The run
        # past `SAMPLES` is not read.
        seconds = [{"m.A": 9.0, "m.New": 4.0}] + [{"m.A": took, "m.Gone": 1.0} for took in (1.0, 2.0, 3.0, 5.0, 100.0)]
        kept = {n: [line(classes, system=system) for system in suite_seconds.SYSTEMS]
                for n, classes in enumerate(seconds)}
        listed = json.dumps([{"databaseId": n, "headSha": str(n) * 40} for n in kept])
        read = []
        timed = suite_seconds.newest(lambda args: listed, lambda run, gh: read.append(run) or kept[run])
        self.assertEqual(list(range(suite_seconds.SAMPLES)), read)
        self.assertEqual(("0" * 40, {"m.A": 3.0, "m.New": 4.0}), (timed["win32"].commit, timed["win32"].classes))

    def test_a_system_no_run_timed_is_an_error_and_not_an_empty_column(self) -> None:
        with self.assertRaisesRegex(PinError, "darwin, win32"):
            suite_seconds.newest(
                lambda args: json.dumps([{"databaseId": 1, "headSha": SHA}]),
                lambda run, gh: [line({"m.A": 1.0}, system="linux")])

    def test_a_run_whose_times_are_gone_is_passed_over(self) -> None:
        asked = []

        def gh(args: list[str]) -> str:
            asked.append(args[0])
            return json.dumps({"artifacts": [
                {"name": "harness-timings-x", "expired": True},
                {"name": "other", "expired": False}]})
        self.assertEqual([], suite_seconds.downloaded(1, gh))
        self.assertEqual(["api"], asked)

    def test_every_line_a_run_kept_is_read(self) -> None:
        def gh(args: list[str]) -> str:
            if args[0] == "api":
                return json.dumps({"artifacts": [{"name": "harness-timings-x", "expired": False}]})
            for name in ("harness-timings-x", "harness-timings-y"):
                kept = Path(args[args.index("--dir") + 1]) / name
                kept.mkdir()
                (kept / "harness-timings.jsonl").write_text(json.dumps({"at": name}) + "\n", encoding="utf-8")
            return ""
        self.assertEqual([{"at": "harness-timings-x"}, {"at": "harness-timings-y"}], suite_seconds.downloaded(1, gh))


class TheFile(unittest.TestCase):
    def test_it_holds_each_systems_seconds_a_class_a_line(self) -> None:
        timed = {
            "linux": suite_seconds.Timed(SHA, [line({"m.A": 1.0, "m.B": 0.0, "not a class": 9.0})]),
            "win32": suite_seconds.Timed(SHA, slices({"m.A": 4.0}, {"m.C": 5.0}))}
        text = suite_seconds.text(timed)
        self.assertEqual(
            {
                "commit": {"linux": SHA, "win32": SHA},
                "seconds": {"m.A": {"linux": 1.0, "win32": 4.0}, "m.B": {"linux": 0.0}, "m.C": {"win32": 5.0}}},
            json.loads(text))
        self.assertIn('\n    "m.A": {"linux": 1.0, "win32": 4.0},\n', text)

    def test_the_committed_file_is_as_the_command_writes_it(self) -> None:
        committed = (ROOT / suite_seconds.SECONDS).read_text(encoding="utf-8")
        held = json.loads(committed)
        timed = {system: suite_seconds.Timed(
            commit,
            [{"classes": {
                name: row[system] for name, row in held["seconds"].items() if system in row}}])
            for system, commit in held["commit"].items()}
        self.assertEqual(sorted(suite_seconds.SYSTEMS), sorted(timed))
        self.assertEqual(committed, suite_seconds.text(timed))


class WhenItAsksForANewCut(unittest.TestCase):
    def asks(self, *cut: dict[str, float], wall: float = 100.0) -> list[str]:
        return suite_seconds.lopsided(ROOT, {"win32": suite_seconds.Timed(SHA, slices(*cut, wall=wall))})

    def test_an_even_cut_inside_the_bound_asks_nothing(self) -> None:
        self.assertEqual([], self.asks({"m.A": 10.0}, {"m.B": 6.0, "m.C": 5.0}))

    def test_a_slower_machine_is_not_a_lopsided_cut(self) -> None:
        # What an even cut of five came back as on hosted Windows: 999 s of classes on one slice, 838 the even share.
        self.assertEqual([], self.asks({"m.A": 6.0, "m.B": 6.0}, {"m.C": 4.0, "m.D": 4.0}))

    def test_legs_cut_unlike_on_purpose_are_judged_by_their_own_spans(self) -> None:
        # Two thirds beside one: 20 s against 10 is even for those spans, and 1.33 times the even cut in two halves.
        cut = slices({"m.A": 10.0, "m.B": 10.0}, {"m.C": 5.0, "m.D": 5.0})
        for spans, asked in ((("1-2/3", "3/3"), 0), (("1/2", "2/2"), 1)):
            with self.subTest(spans=spans):
                legs = [{**one, "mode": f"slice {span}"} for one, span in zip(cut, spans)]
                found = suite_seconds.lopsided(ROOT, {"darwin": suite_seconds.Timed(SHA, legs)})
                self.assertEqual(asked, len(found), found)

    def test_a_cut_a_renewal_would_even_out_asks_for_one(self) -> None:
        found = self.asks({"m.A": 10.0, "m.B": 6.0}, {"m.C": 4.0})
        self.assertEqual(1, len(found), found)
        self.assertIn("cost 1.60 times what an even cut's longest would", found[0])

    def test_an_even_cut_over_the_bound_asks_for_another_slice(self) -> None:
        found = self.asks({"m.A": 10.0}, {"m.B": 10.0}, wall=suite_seconds.WALL + 60)
        self.assertEqual(1, len(found), found)
        self.assertIn("needs another slice", found[0])

    def test_a_lopsided_cut_a_renewal_brings_inside_the_bound_asks_for_no_slice(self) -> None:
        found = self.asks({"m.A": 10.0, "m.B": 6.0}, {"m.C": 4.0}, wall=suite_seconds.WALL + 60)
        self.assertEqual(1, len(found), found)
        self.assertNotIn("needs another slice", found[0])

    def test_a_system_run_whole_has_no_cut_to_judge(self) -> None:
        self.assertEqual(
            [],
            suite_seconds.lopsided(ROOT, {"linux": suite_seconds.Timed(SHA, [line({"m.A": 9.0}, wall=9999.0)])}))


class TheIssue(unittest.TestCase):
    def test_dispatch_may_launch_it(self) -> None:
        owned = (ROOT / "payload/.claude/scripts/gh-issue-owned.sh").read_text(encoding="utf-8")
        self.assertIn(f'\n  "{suite_seconds.TITLE}"\n', owned)

    def test_it_is_filed_under_its_own_title_and_rewrites_no_other(self) -> None:
        calls = []

        def gh(args, text=None):
            calls.append((args, text))
            return (json.dumps([{
                "number": 5,
                "title": "Action pins are behind their newest release",
                "author": {"login": AUTHOR}}]) if args[1] == "list" else "https://x/issues/9\n")
        suite_seconds.file(["`win32`: slow"], "https://run/1", gh, suite_seconds.TITLE, suite_seconds.body)
        args, text = calls[-1]
        self.assertEqual(["issue", "create", "--title", suite_seconds.TITLE], args[:4])
        self.assertIn("- `win32`: slow\n", text)
        self.assertIn("suite-seconds --write", text)

    def test_the_exit_says_out_of_balance_unless_it_was_filed(self) -> None:
        for lines, url, code in (([], None, 0), (["x"], None, 1), (["x"], "https://run/1", 0), ([], "https://run/1", 0)):
            with self.subTest(lines=lines, url=url), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(suite_seconds, "newest", return_value={}), \
                    mock.patch.object(suite_seconds, "lopsided", return_value=lines), \
                    mock.patch.object(suite_seconds, "file", return_value="filed") as filed:
                self.assertEqual(code, suite_seconds.run(ROOT, url))
                self.assertEqual(bool(lines and url), filed.called)

    def test_a_write_renews_the_file_and_files_nothing(self) -> None:
        timed = {"linux": suite_seconds.Timed(SHA, [line({"m.A": 1.0})])}
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(suite_seconds, "newest", return_value=timed), \
                mock.patch.object(suite_seconds, "file") as filed:
            target = Path(temp) / suite_seconds.SECONDS
            target.parent.mkdir(parents=True)
            self.assertEqual(0, suite_seconds.run(Path(temp), None, write=True))
            self.assertEqual(suite_seconds.text(timed).encode(), target.read_bytes())
        filed.assert_not_called()

    def test_the_workflow_runs_it_every_week_on_main(self) -> None:
        text = (ROOT / ".github/workflows/suite-seconds.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^  schedule:\n    - cron: '\d+ \d+ \* \* 1'$")
        self.assertIn("    if: github.ref == 'refs/heads/main'\n", text)
        self.assertIn('        run: python -m harness_sync suite-seconds --file "$RUN_URL"\n', text)


if __name__ == "__main__":
    unittest.main()
