"""Tests for the coverage run: its report and summary readers, what it runs where, and which lines it scores."""

import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

from measure import coverage
from measure.test_lines import commit, git


def report(source, classes):
    """A Cobertura report: `classes` maps a file name to {line: hits}, each file one class."""
    body = "".join(
        f'<class filename="{name}"><methods/><lines>'
        + "".join(f'<line number="{n}" hits="{h}"/>' for n, h in hits.items()) + "</lines></class>"
        for name, hits in classes)
    sources = f"<sources><source>{source}</source></sources>" if source else ""
    return f'<?xml version="1.0"?><coverage>{sources}<packages><package><classes>{body}</classes></package>' \
           "</packages></coverage>"


class ReadTest(unittest.TestCase):
    def test_a_report_gives_each_file_by_absolute_path_and_merges_its_classes(self):
        with tempfile.TemporaryDirectory() as folder:
            base = pathlib.Path(folder)
            found = coverage.cobertura(
                report(
                    str(base),
                    [("src/a.ts", {1: 2, 2: 0}), ("src/a.ts", {2: 1, 3: 0}), (str(base / "b.cs"), {5: 0})]),
                base)
        self.assertEqual(found[os.path.normcase(str(base / "src" / "a.ts"))], {1: True, 2: True, 3: False})
        self.assertEqual(found[os.path.normcase(str(base / "b.cs"))], {5: False})

    def test_a_report_with_no_sources_is_read_against_the_folder_its_run_ran_in(self):
        base = pathlib.Path(tempfile.gettempdir())
        found = coverage.cobertura(report("", [("a.py", {1: 1})]), base)
        self.assertEqual(list(found), [os.path.normcase(str(base / "a.py"))])

    def test_each_runner_summary_gives_passed_and_failed(self):
        mtp = "Test run summary: Failed!\n  total: 1938\n  failed: 3\n  succeeded: 1935\n  skipped: 0\n"
        self.assertEqual(coverage.results(mtp), (1935, 3))
        vitest = coverage.COLOUR.sub("", "\x1b[2m      Tests \x1b[22m \x1b[1m\x1b[32m1180 passed\x1b[39m (1180)")
        self.assertEqual(coverage.results(vitest), (1180, 0))
        self.assertEqual(coverage.results("      Tests  2 failed | 1178 passed (1180)"), (1178, 2))
        self.assertEqual(coverage.results("Ran 40 tests in 1.2s\n\nOK\n"), (40, 0))
        self.assertEqual(coverage.results("Ran 40 tests in 1.2s\n\nFAILED (failures=2, errors=1)\n"), (37, 3))
        self.assertEqual(coverage.results("Ran 9 tests in 1s\n\nOK (skipped=3)\n"), (6, 0))
        self.assertEqual(coverage.results("Ran 9 tests in 1s\n\nFAILED (failures=1, skipped=3)\n"), (5, 1))
        vstest = ("Passed!  - Failed:     0, Passed:    42, Skipped:     0, Total:    42 - A.Tests.dll\n"
                  "Failed!  - Failed:     2, Passed:     8, Skipped:     0, Total:    10 - B.Tests.dll\n")
        self.assertEqual(coverage.results(vstest), (50, 2))
        self.assertIsNone(coverage.results("Build FAILED.\n"))


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.repo / "out"
        self.enterContext(mock.patch.object(coverage.shutil, "which", lambda name: name))

    def write(self, path, text):
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(text, "utf-8")

    def test_a_solution_runs_its_unit_tests_under_dotnet_coverage_in_the_runner_its_global_json_names(self):
        self.write("Shop.slnx", "<Solution/>")
        self.write("global.json", '{"test": {"runner": "Microsoft.Testing.Platform"}}')
        (stack, command, folder, written), = coverage.plan(self.repo, self.out)[0]
        self.assertEqual(
            (stack, command[:2], folder, written.name),
            (".NET", ["dotnet-coverage", "collect"], self.repo, "Shop.cobertura.xml"))
        self.assertEqual(
            command[-1],
            'dotnet test --solution Shop.slnx --filter '
            f'"{coverage.DOTNET_FILTER}" --ignore-exit-code 8')
        (self.repo / "global.json").unlink()
        self.assertEqual(
            coverage.plan(self.repo, self.out)[0][0][1][-1],
            f'dotnet test Shop.slnx --filter "{coverage.DOTNET_FILTER}"')

    def test_an_angular_app_runs_where_its_packages_are_installed_and_is_named_where_they_are_not(self):
        self.write("package.json", '{"scripts": {"test": "ng test"}}')
        self.write("src/Web/package.json", '{"scripts": {"test": "ng test --watch=false"}}')
        self.write("tools/x/package.json", '{"scripts": {"test": "ng test"}}')
        self.write("src/Lib/package.json", '{"scripts": {"test": "node --test"}}')
        (self.repo / "node_modules").mkdir()
        steps, notes = coverage.plan(self.repo, self.out)
        self.assertEqual([(s[0], s[2], s[3]) for s in steps], [("Angular", self.repo, self.repo / "coverage")])
        self.assertIn("--coverage-reporters=cobertura", steps[0][1])
        self.assertEqual(notes, ["src/Web skipped: no node_modules (npm ci)"])

    def test_the_harness_runs_each_suite_readme_lists_under_coverage_py(self):
        self.write("harness_sync/__init__.py", "")
        with mock.patch.object(coverage.importlib.util, "find_spec", lambda name: object()):
            steps, _ = coverage.plan(self.repo, self.out)
        runs = [s[1][s[1].index("discover") + 1:] for s in steps if "discover" in s[1]]
        self.assertEqual(runs, [["-s", start, "-t", top] for start, top in coverage.PYTHON_SUITES])
        self.assertEqual(steps[-1][3], self.out / "python.cobertura.xml")

    def test_the_suites_are_the_ones_readme_tells_a_reader_to_run(self):
        readme = (pathlib.Path(coverage.__file__).parent.parent / "README.md").read_text("utf-8")
        tests = readme.split("\n## Tests\n", 1)[1].split("```", 2)[1]
        listed = re.findall(r"^py -3\.14 -m unittest discover -s (\S+) -t (\S+)$", tests, re.M)
        self.assertEqual(listed, list(coverage.PYTHON_SUITES))

    def test_a_missing_tool_is_named_and_its_stack_skipped(self):
        self.write("Shop.sln", "")
        with mock.patch.object(coverage.shutil, "which", lambda name: None):
            steps, notes = coverage.plan(self.repo, self.out)
        self.assertEqual(steps, [])
        self.assertEqual(notes, [".NET skipped: no dotnet-coverage (dotnet tool install -g dotnet-coverage)"])
        (self.repo / "Shop.sln").unlink()
        self.write("harness_sync/__init__.py", "")
        with mock.patch.object(coverage.importlib.util, "find_spec", lambda name: None):
            self.assertEqual(
                coverage.plan(self.repo, self.out),
                ([], ["Python skipped: no coverage.py (py -3.14 -m pip install coverage)"]))


class MeasureTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory())) / "shop"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        commit(
            self.repo,
            {
                "src/Order.cs": "a\nb\nc\nd\n",
                "tests/OrderTests.cs": "t\n",
                "src/Api.g.cs": "g\n",
                "src/Seed.cs": "// <auto-generated/>\nx\n",
                "src/Rule.cs": "r\n",
                ".claude/hooks/guard.py": "h\n",
                ".harness/manifest.json": '{"files": {".claude/hooks/guard.py": "x"}}'},
            None)
        self.out = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))

    def step(self, classes, summary):
        """A test run that prints `summary` and writes a report over `classes`."""
        written = self.out / "fake.xml"
        script = (f"import pathlib; pathlib.Path({str(written)!r}).write_text({report(str(self.repo), classes)!r}); "
                  f"print({summary!r})")
        return (".NET", [sys.executable, "-c", script], self.repo, written)

    def test_only_the_repositorys_own_tracked_code_is_scored(self):
        classes = [
            ("src/Order.cs", {1: 1, 2: 1, 3: 0}),
            ("src/Order.cs", {4: 0}),
            ("tests/OrderTests.cs", {1: 1}),
            ("src/Api.g.cs", {1: 0}),
            ("src/Seed.cs", {2: 0}),
            ("obj/Gen.cs", {1: 0}),
            (".claude/hooks/guard.py", {1: 0}),
            ("src/Rule.cs", {1: 1})]
        with mock.patch.object(
            coverage,
            "plan",
            lambda repo, out: ([self.step(classes, "  failed: 1\n  succeeded: 9\n")], ["note"])
        ):
            row = coverage.measure("shop", self.repo, self.out)
        self.assertEqual((row["covered"], row["valid"], row["passed"], row["failed"]), (3, 5, 9, 1))
        self.assertEqual((row["stacks"], row["branch"], row["notes"]), ([".NET"], "main", ["note"]))

    def test_an_angular_report_an_earlier_run_left_is_not_scored(self):
        stale = self.repo / "coverage" / "cobertura-coverage.xml"
        stale.parent.mkdir(parents=True)
        stale.write_text(report(str(self.repo), [("src/Rule.cs", {1: 1})]))
        os.utime(stale, (0, 0))
        run = ("Angular", [sys.executable, "-c", "print('Tests  1 passed (1)')"], self.repo, self.repo / "coverage")
        with mock.patch.object(coverage, "plan", lambda repo, out: ([run], [])):
            row = coverage.measure("shop", self.repo, self.out)
        self.assertEqual((row["valid"], row["passed"]), (0, 1))
        self.assertRegex(row["notes"][0], r"^Angular wrote no report \(exit 0\)")

    def test_an_error_in_one_repository_is_a_note_on_its_row(self):
        broken = (
            ".NET",
            [sys.executable, "-c", f"open({str(self.out / 'cut.xml')!r}, 'w').write('<coverage')"],
            self.repo,
            self.out / "cut.xml")
        with mock.patch.object(coverage, "plan", lambda repo, out: ([broken], [])):
            row = coverage.attempt("shop", self.repo, self.out)
        self.assertEqual(row["valid"], 0)
        self.assertRegex(row["notes"][0], r"^stopped: ")

    def test_a_run_that_writes_no_report_is_named_with_its_log(self):
        missing = (".NET", [sys.executable, "-c", "print('Build FAILED.')"], self.repo, self.out / "none.xml")
        with mock.patch.object(coverage, "plan", lambda repo, out: ([missing], [])):
            row = coverage.measure("shop", self.repo, self.out)
        self.assertEqual(row["valid"], 0)
        self.assertRegex(row["notes"][0], r"^\.NET gave no test summary \(exit 0\): .*step0\.log$")
        self.assertRegex(row["notes"][1], r"^\.NET wrote no report \(exit 0\): .*step0\.log$")

    def test_a_target_with_no_checkout_is_a_row_that_says_so(self):
        gone = (self.repo.parent / "gone").resolve()
        row = coverage.measure("gone", gone, self.out)
        self.assertEqual((row["valid"], row["notes"]), (0, [f"no checkout at {gone}"]))

    def test_the_table_gives_each_share_and_the_total(self):
        rows = [
            {
                "repo": "a",
                "stacks": [".NET"],
                "covered": 1,
                "valid": 4,
                "passed": 3,
                "failed": 0,
                "minutes": 1.0,
                "notes": []},
            {
                "repo": "b",
                "stacks": [],
                "covered": 0,
                "valid": 0,
                "passed": 0,
                "failed": 0,
                "minutes": 0.0,
                "notes": ["skipped"]}]
        text = coverage.report(rows, self.out)
        self.assertRegex(text, r"\ba\s+\.NET\s+1\s+4\s+25\.0%")
        self.assertRegex(text, r"\btotal\s+1\s+4\s+25\.0%")
        self.assertIn("  b: skipped", text)


if __name__ == "__main__":
    unittest.main()
