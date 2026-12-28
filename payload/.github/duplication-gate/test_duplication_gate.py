"""The duplication gate's suite. It needs git and not node: a Python program stands in for jscpd's.

    py -3.14 -m unittest discover -s .github/duplication-gate
"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import duplication_gate as dg

HERE = Path(__file__).resolve().parent

# What jscpd leaves beside its config: every file under the tree but those named `unread`, and as many duplicated lines
# as the files hold `dup` lines, the clone between the first two.
FAKE_JSCPD = '''
import json, pathlib
config = json.loads(pathlib.Path("config.json").read_text())
files = sorted(p for p in pathlib.Path("tree").rglob("*") if p.is_file())
assert not any(b"\\r" in p.read_bytes() for p in files)
read = [p for p in files if "unread" not in p.name]
count = sum(p.read_text().splitlines().count("dup") for p in read)
sides = [{"name": str(p), "start": 1, "end": 9} for p in (read * 2)[:2]]
pathlib.Path(config["output"], "jscpd-report.json").write_text(json.dumps({
    "statistics": {"total": {"lines": 100, "duplicatedLines": count},
                   "formats": {"x": {"sources": {str(p): {} for p in read}}}},
    "duplicates": [{"lines": 9, "firstFile": sides[0], "secondFile": sides[1]}] if count else []}))
'''


def lines(dup: int = 0, plain: int = 10) -> str:
    return "dup\n" * dup + "plain\n" * plain


class Repository(unittest.TestCase):
    """A git checkout with a baseline, judged by the gate through its own command line."""

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "repo"
        self.reports = Path(scratch.name) / "reports"
        self.jscpd = Path(scratch.name) / "tool"
        program = self.jscpd / "node_modules" / "jscpd" / "bin" / "jscpd"
        program.parent.mkdir(parents=True)
        program.write_text(FAKE_JSCPD, encoding="utf-8")
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("src/a.ts", lines(dup=5))
        self.write("src/a.spec.ts", lines(dup=40))
        self.write("e2e/b.ts", lines())

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True)
        return done.stdout.strip()

    def write(self, path: str, text: str) -> None:
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text, encoding="utf-8")
        self.git("add", "-A")

    def baseline(self, production: object = 5, tests: object = 40, **more: object) -> None:
        self.write(
            dg.BASELINE,
            json.dumps({
                "slices": {
                    "production": {
                        "files": ["src/**/*.ts"],
                        "except": ["**/*.spec.ts", "e2e/**/*.ts"],
                        "duplicated_lines": production},
                    "tests": {"files": ["src/**/*.spec.ts", "e2e/**/*.ts"], "duplicated_lines": tests}},
                **more}))

    def recorded(self) -> dict[str, object]:
        data = json.loads((self.root / dg.BASELINE).read_text(encoding="utf-8"))
        return {name: part.get("duplicated_lines", "absent") for name, part in data["slices"].items()}

    def gate(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch.object(dg.shutil, "which", lambda _: sys.executable),
            redirect_stdout(out),
            redirect_stderr(out)
        ):
            rc = dg.main(["--root", str(self.root), *args, "--reports", str(self.reports)])
        return rc, out.getvalue()

    def measure(self) -> tuple[int, str]:
        return self.gate("measure", "--jscpd", str(self.jscpd))

    def judge(self, *args: str) -> tuple[int, str]:
        rc, out = self.measure()
        self.assertEqual(0, rc, out)
        return self.gate("check", *args)


class TheRatchet(Repository):
    def test_a_slice_at_its_baseline_passes(self) -> None:
        self.baseline()
        rc, out = self.judge()
        self.assertEqual(0, rc, out)
        self.assertIn("production: 5 duplicated lines of 100 in 1 files, baseline 5", out)
        self.assertIn("tests: 40 duplicated lines", out)

    def test_one_line_over_fails_and_names_a_clone(self) -> None:
        self.baseline(production=4)
        rc, out = self.judge()
        self.assertEqual(1, rc, out)
        self.assertIn("::error::duplication-gate: production holds 5 duplicated lines, over its baseline of 4", out)
        self.assertIn("9 lines: src/a.ts:1 = src/a.ts:1", out)

    def test_slices_do_not_lend_each_other_room(self) -> None:
        # Production over by one while the tests sit far under theirs: one number over both would pass.
        self.baseline(production=4, tests=400)
        rc, out = self.judge()
        self.assertEqual(1, rc, out)
        self.assertNotIn("tests holds", out)

    def test_a_slice_under_its_baseline_passes_and_says_to_record(self) -> None:
        self.baseline(production=9)
        rc, out = self.judge()
        self.assertEqual(0, rc, out)
        self.assertIn("::notice::duplication-gate: production is 4 lines under its baseline", out)

    def test_a_null_baseline_is_measured_and_never_fails(self) -> None:
        self.baseline(tests=None)
        rc, out = self.judge()
        self.assertEqual(0, rc, out)
        self.assertIn("tests: 40 duplicated lines of 100 in 2 files, unbounded", out)

    def test_a_target_with_no_baseline_is_not_judged(self) -> None:
        rc, out = self.gate("check")
        self.assertEqual(0, rc, out)
        self.assertIn("nothing to judge", out)

    def test_the_clones_in_changed_files_come_first(self) -> None:
        out = io.StringIO()
        clones = [
            {"lines": 90, "at": [("old.ts", 1), ("older.ts", 1)]},
            {"lines": 9, "at": [("old.ts", 1), ("new.ts", 1)]}]
        with redirect_stdout(out):
            dg.show(clones, {"new.ts"})
        self.assertIn("new.ts", out.getvalue().splitlines()[0])


class WhatItLooksAt(Repository):
    """The files the gate reads, since a slice that reads fewer than it should passes."""

    def slices(self) -> dict[str, list[str]]:
        return dg.select(self.root, dg.load(self.root)[0])

    def test_each_slice_reads_its_globs_less_its_exceptions(self) -> None:
        # `e2e/**` under a slice rooted at `src/` is the pair git's own `:(exclude)` answers with nothing.
        self.baseline()
        self.assertEqual({"production": ["src/a.ts"], "tests": ["e2e/b.ts", "src/a.spec.ts"]}, self.slices())

    def test_an_untracked_file_is_not_read(self) -> None:
        self.baseline()
        (self.root / "src" / "built.ts").write_text(lines(dup=50), encoding="utf-8")
        self.assertEqual(["src/a.ts"], self.slices()["production"])

    def test_a_slice_that_matches_nothing_is_refused(self) -> None:
        self.baseline()
        self.git("rm", "-q", "--cached", "src/a.ts")
        rc, out = self.measure()
        self.assertEqual(2, rc, out)
        self.assertIn("production matches no tracked file", out)

    def test_a_file_in_two_slices_is_refused(self) -> None:
        self.write(
            dg.BASELINE,
            json.dumps({"slices": {
                "production": {"files": ["src/**/*.ts"]},
                "tests": {"files": ["src/**/*.spec.ts"]}}}))
        rc, out = self.measure()
        self.assertEqual(2, rc, out)
        self.assertIn("src/a.spec.ts is in both production and tests", out)

    def test_a_file_jscpd_left_out_is_refused(self) -> None:
        # jscpd drops a file over its limits without a word, which lowers the count.
        self.baseline()
        self.write("src/unread.ts", lines())
        rc, out = self.judge()
        self.assertEqual(2, rc, out)
        self.assertIn("did not read 1 of slice production's files, src/unread.ts", out)

    def test_a_file_too_short_for_a_clone_may_be_left_out(self) -> None:
        self.baseline()
        self.write("src/unread.ts", "one\n")
        rc, out = self.judge()
        self.assertEqual(0, rc, out)

    def test_a_new_directory_no_slice_reads_is_named(self) -> None:
        self.baseline()
        self.write("tools/new.ts", lines(dup=30))
        rc, out = self.judge()
        self.assertEqual(0, rc, out)
        self.assertIn("::warning::duplication-gate: 1 files of a kind a slice reads are in no slice, tools/new.ts", out)

    def test_a_directory_declared_outside_is_not(self) -> None:
        self.baseline(outside=["tools/**"])
        self.write("tools/new.ts", lines(dup=30))
        _, out = self.judge()
        self.assertNotIn("::warning::", out)

    def test_jscpds_own_limits_are_lifted_and_the_repositorys_files_do_not_steer_it(self) -> None:
        self.baseline()
        self.write(".jscpd.json", '{"minTokens": 1000000}')
        self.assertEqual(0, self.measure()[0])
        place = self.reports / "production"
        config = json.loads((place / "config.json").read_text(encoding="utf-8"))
        self.assertEqual((dg.MIN_TOKENS, dg.MIN_LINES), (config["minTokens"], config["minLines"]))
        self.assertGreaterEqual(config["maxLines"], 1_000_000)
        self.assertEqual("1gb", config["maxSize"])
        self.assertIs(False, config["gitignore"])
        self.assertEqual({"config.json", "files.json", dg.REPORT, "tree"}, {p.name for p in place.iterdir()})


class WhatItRefuses(Repository):
    def test_a_slice_not_recorded_is_refused_by_check(self) -> None:
        self.write(dg.BASELINE, '{"slices": {"production": {"files": ["src/*.ts"]}}}')
        rc, out = self.judge()
        self.assertEqual(2, rc, out)
        self.assertIn("has no duplicated_lines", out)

    def test_a_missing_or_foreign_report_is_refused(self) -> None:
        self.baseline()
        rc, out = self.gate("check")
        self.assertEqual(2, rc, out)
        self.measure()
        for broken in (
            "",
            "[]",
            '{"statistics": {}}',
            '{"statistics": {"total": {"lines": 1, "duplicatedLines": null}, "formats": {}}, "duplicates": []}'
        ):
            with self.subTest(broken=broken):
                (self.reports / "production" / dg.REPORT).write_text(broken, encoding="utf-8")
                rc, out = self.gate("check")
                self.assertEqual(2, rc, out)

    def test_a_jscpd_that_fails_is_refused(self) -> None:
        self.baseline()
        (self.jscpd / "node_modules" / "jscpd" / "bin" / "jscpd").write_text("raise SystemExit(3)", encoding="utf-8")
        rc, out = self.measure()
        self.assertEqual(2, rc, out)
        self.assertIn("exit 3", out)

    def test_a_baseline_of_another_shape_is_refused(self) -> None:
        for text in (
            "{",
            "[]",
            "{}",
            '{"slices": {}}',
            '{"slices": {"A": {"files": ["a"]}}}',
            '{"slices": {"a": {}}}',
            '{"slices": {"a": {"files": []}}}',
            '{"slices": {"a": {"files": ["/a"]}}}',
            '{"slices": {"a": {"files": [":(top)a"]}}}',
            '{"slices": {"a": {"files": ["a"], "duplicated_lines": true}}}',
            '{"slices": {"a": {"files": ["a"], "duplicated_lines": -1}}}',
            '{"slices": {"a": {"files": ["a"], "duplicate_lines": 1}}}',
            '{"slices": {"a": {"files": ["a"]}}, "outsides": []}'
        ):
            with self.subTest(text=text), self.assertRaises(dg.Refused):
                dg.parse(text)


class TheRecord(Repository):
    def record(self, *args: str) -> tuple[int, str]:
        self.assertEqual(0, self.measure()[0])
        return self.gate("record", *args)

    def test_it_lowers_and_leaves_an_unbounded_slice_alone(self) -> None:
        self.baseline(production=9, tests=None)
        rc, out = self.record()
        self.assertEqual(0, rc, out)
        self.assertEqual({"production": 5, "tests": None}, self.recorded())

    def test_it_records_a_slice_that_has_no_number(self) -> None:
        self.write(dg.BASELINE, '{"slices": {"production": {"files": ["src/a.ts"]}}}')
        rc, out = self.record()
        self.assertEqual(0, rc, out)
        self.assertEqual({"production": 5}, self.recorded())

    def test_a_rise_is_written_only_when_asked_for_by_name(self) -> None:
        self.baseline(production=4, tests=90)
        rc, out = self.record()
        self.assertEqual(1, rc, out)
        self.assertEqual({"production": 4, "tests": 90}, self.recorded())
        rc, out = self.record("--raise", "production")
        self.assertEqual(0, rc, out)
        self.assertEqual({"production": 5, "tests": 40}, self.recorded())

    def test_raising_a_slice_that_does_not_exist_is_refused(self) -> None:
        self.baseline()
        self.assertEqual(2, self.record("--raise", "prod")[0])


class TheBase(Repository):
    """The baseline is the pull request's own, so what it gives up against the base's is said."""

    def against_base(self) -> str:
        rc, out = self.judge("--base", self.base)
        self.assertEqual(0, rc, out)
        return out

    def setUp(self) -> None:
        super().setUp()
        self.baseline()
        self.git("commit", "-q", "-m", "base")
        self.base = self.git("rev-parse", "HEAD")

    def test_an_unchanged_or_lowered_baseline_says_nothing(self) -> None:
        self.assertNotIn("::warning::", self.against_base())

    def test_a_raised_or_unbounded_baseline_is_named(self) -> None:
        self.baseline(production=50, tests=None)
        out = self.against_base()
        self.assertIn("slice production goes from 5 duplicated lines to 50", out)
        self.assertIn("slice tests goes from 40 duplicated lines to unbounded", out)

    def test_a_slice_that_reads_other_files_or_is_gone_is_named(self) -> None:
        self.write(dg.BASELINE, '{"slices": {"production": {"files": ["src/a.ts"], "duplicated_lines": 5}}}')
        out = self.against_base()
        self.assertIn("slice production reads other files", out)
        self.assertIn("slice tests is gone", out)

    def test_a_deleted_baseline_is_named(self) -> None:
        (self.root / dg.BASELINE).unlink()
        rc, out = self.gate("check", "--base", self.base)
        self.assertEqual(0, rc, out)
        self.assertIn("slice production is gone", out)

    def test_a_base_with_no_baseline_has_nothing_to_compare(self) -> None:
        self.git("rm", "-q", "--cached", dg.BASELINE)
        self.git("commit", "-q", "-m", "none")
        self.base = self.git("rev-parse", "HEAD")
        self.assertNotIn("::warning::", self.against_base())

    def test_a_pull_request_repairing_a_broken_baseline_is_judged(self) -> None:
        self.write(dg.BASELINE, "{")
        self.git("commit", "-q", "-m", "broken")
        self.base = self.git("rev-parse", "HEAD")
        self.baseline()
        self.assertIn("::warning::duplication-gate: the base commit's baseline is not compared", self.against_base())

    def test_a_base_that_is_not_there_is_refused(self) -> None:
        self.assertEqual(0, self.measure()[0])
        self.assertEqual(2, self.gate("check", "--base", "b" * 40)[0])


class ThePin(unittest.TestCase):
    def test_jscpd_is_one_exact_version_and_the_lock_file_holds_it(self) -> None:
        wanted = json.loads((HERE / "package.json").read_text(encoding="utf-8"))["dependencies"]
        self.assertEqual(["jscpd"], list(wanted))
        self.assertRegex(wanted["jscpd"], r"^\d+\.\d+\.\d+$")
        packages = json.loads((HERE / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        self.assertEqual(wanted, packages[""]["dependencies"])
        self.assertEqual(wanted["jscpd"], packages["node_modules/jscpd"]["version"])
        for name, package in packages.items():
            if name:
                with self.subTest(package=name):
                    self.assertTrue(package["integrity"].startswith("sha512-"))
                    self.assertTrue(package["resolved"].startswith("https://registry.npmjs.org/"))


if __name__ == "__main__":
    unittest.main()
