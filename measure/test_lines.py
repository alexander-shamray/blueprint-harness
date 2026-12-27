"""Tests for the line counter, on single files and on scratch repositories with dated commits."""

import contextlib
import datetime
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest

from measure import lines

NOW = datetime.datetime(2026, 12, 10, 12, tzinfo=datetime.timezone.utc)


def kinds(path, text):
    return {k: v for k, v in lines.count(path, text).items() if v}


class CountTest(unittest.TestCase):
    def test_a_source_file_splits_into_code_and_comments_and_skips_blanks(self):
        text = "// one\nint a = 1;\n\n/* two\n\n   three */\nint b = 2; // trailing\n/** four */\n"
        self.assertEqual(kinds("src/A.cs", text), {"code": 2, "comments": 4})

    def test_a_block_comment_counts_only_where_a_line_opens_with_it(self):
        self.assertEqual(kinds("a.ts", 'const glob = "src/**/*.ts"; /* open\nstill code\n'), {"code": 2})

    def test_python_hash_lines_and_docstrings_are_comments_and_an_assigned_string_is_code(self):
        text = '"""Doc."""\n# why\nx = 1\ndef f():\n    """Two\n    lines."""\ny = """not\na docstring\n"""\nz = 2\n'
        self.assertEqual(kinds("tool.py", text), {"code": 6, "comments": 4})
        text = 'r"""Raw\ndoc."""\nx = rb"""\n"""\nf"""{x}\n"""\n'
        self.assertEqual(kinds("hook.py", text), {"code": 4, "comments": 2})

    def test_dotnet_framework_languages_and_formats_count(self):
        self.assertEqual(
            kinds("App/Order.vb", "' why\n''' <summary/>\nREM old\nDim a = 1\n"),
            {"code": 1, "comments": 3})
        self.assertEqual(
            kinds("Web/Page.aspx", "<%-- note --%>\n<%@ Page %>\n<!--\nx\n-->\n<div/>\n"),
            {"code": 2, "comments": 4})
        self.assertEqual(kinds("Lib/Calc.fs", "(* a\nb *)\nlet x = 1\n"), {"code": 1, "comments": 2})
        self.assertEqual(kinds("Model.edmx", "<Edmx>\n</Edmx>\n"), {"config": 2})
        self.assertEqual(kinds("Specs/Order.feature", "# c\nFeature: order\n"), {"tests": 1, "comments": 1})
        for path in ("BillingTests/A.cs", "Shop.Web.Test/A.vb", "App/OrderTests.vb"):
            with self.subTest(path=path):
                self.assertEqual(kinds(path, "x\n"), {"tests": 1})

    def test_a_block_comment_wins_over_a_line_comment_that_opens_it(self):
        self.assertEqual(kinds("a.lua", "--[[\nnote\n]]\nprint(1)\n"), {"code": 1, "comments": 3})

    def test_a_test_file_counts_as_tests_by_its_path(self):
        for path in ("tests/Api.Tests/OrderTests.cs", "src/a.spec.ts", "measure/test_lines.py", "e2e/flow.ts"):
            with self.subTest(path=path):
                self.assertEqual(kinds(path, "x\n# c\n// c\n"), {"tests": 2, "comments": 1})
        for path in (
            "src/GetLatest.cs",
            "app/Contest.kt",
            "ios/latest.swift",
            "src/Latest/A.cs",
            "src/Commands/PromoteBuildToTest/Validator.cs"
        ):
            with self.subTest(path=path):
                self.assertEqual(kinds(path, "x\n"), {"code": 1})

    def test_docs_and_config_count_every_line_that_is_not_blank(self):
        self.assertEqual(kinds("docs/a.md", "# Title\n\ntext <!-- note -->\n"), {"docs": 2})
        self.assertEqual(kinds("app.json", '{\n\n  "a": 1\n}\n'), {"config": 3})
        self.assertEqual(kinds(".editorconfig", "root = true\n"), {"config": 1})

    def test_a_script_with_no_suffix_is_source_by_its_shebang_and_other_text_is_nothing(self):
        self.assertEqual(kinds("bin/run", "#!/bin/sh\necho hi\n"), {"code": 1, "comments": 1})
        self.assertEqual(kinds("NOTICE", "Copyright\n"), {})
        self.assertEqual(kinds("data.csv", "a,b\n"), {})

    def test_a_powershell_block_comment_and_sql_line_comment(self):
        self.assertEqual(kinds("a.ps1", "<#\nhelp\n#>\nWrite-Host 1\n"), {"code": 1, "comments": 3})
        self.assertEqual(kinds("a.sql", "-- why\nselect 1;\n"), {"code": 1, "comments": 1})


def git(repo, *args, when=None):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1"}
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when.isoformat()
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "core.autocrlf=false",
            *args],
        check=True,
        capture_output=True,
        env=env)


def commit(repo, files, when):
    for path, data in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "c", when=when)


class SurveyTest(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))

    def repo(self, name):
        path = self.folder / name
        path.mkdir()
        git(path, "init", "-q", "-b", "main")
        return path

    def test_the_count_now_and_the_count_before_the_cutoff_come_from_their_commits(self):
        old = self.repo("old")
        commit(old, {"a.py": "x = 1\n", "README.md": "# A\n"}, NOW - datetime.timedelta(days=40))
        commit(
            old,
            {"a.py": "x = 1\n# why\ny = 2\n", "tests/test_a.py": "assert 1\n"},
            NOW - datetime.timedelta(days=2))
        fresh = self.repo("fresh")
        commit(fresh, {"b.ts": "let b = 1;\n"}, NOW - datetime.timedelta(days=3))
        result = lines.survey([("old", old), ("fresh", fresh), ("gone", self.folder / "gone")], "main", 30, now=NOW)
        old_row, fresh_row, gone_row = result["repos"]
        self.assertEqual(
            old_row["now"]["lines"],
            {"code": 2, "tests": 1, "comments": 1, "docs": 1, "config": 0, "harness": 0, "generated": 0})
        self.assertEqual(
            old_row["then"]["lines"],
            {"code": 1, "tests": 0, "comments": 0, "docs": 1, "config": 0, "harness": 0, "generated": 0})
        self.assertEqual(old_row["then"]["date"], (NOW - datetime.timedelta(days=40)).date().isoformat())
        self.assertIsNone(fresh_row["then"])
        self.assertIn("no checkout", gone_row["error"])
        text = lines.report(result)
        self.assertRegex(text, r"old +2 +\+1 +1 +\+1 +1 +\+1 +1 +\+0")
        self.assertRegex(text, r"fresh +1 +new")
        self.assertRegex(text, r"total +3 +\+2")
        self.assertIn("gone: no checkout", text)

    def test_the_committed_tree_is_counted_not_the_working_tree(self):
        repo = self.repo("r")
        commit(repo, {"a.py": "x = 1\n"}, NOW - datetime.timedelta(days=1))
        (repo / "a.py").write_text("x = 1\ny = 2\nz = 3\n")
        (repo / "b.py").write_text("w = 0\n")
        self.assertEqual(lines.measure(repo, "main")["code"], 1)

    def test_lock_binary_and_oversized_files_count_as_nothing(self):
        repo = self.repo("r")
        commit(
            repo,
            {"package-lock.json": "{\n}\n", "blob.js": b"a;\0\n", "big.js": "a;\n" * 400_000, "a.js": "a;\n"},
            NOW - datetime.timedelta(days=1))
        self.assertEqual(
            lines.measure(repo, "main"),
            {"code": 1, "tests": 0, "comments": 0, "docs": 0, "config": 0, "harness": 0, "generated": 0})

    def test_the_files_the_harness_manifest_names_count_apart_as_harness(self):
        repo = self.repo("r")
        manifest = '{"harness_commit": "x", "files": {".claude/scripts/a.py": "s", "docs/harness/b.md": "s"}}'
        commit(
            repo,
            {
                ".harness/manifest.json": manifest,
                ".claude/scripts/a.py": "# why\nx = 1\n",
                "docs/harness/b.md": "# B\n",
                ".claude/local.py": "y = 2\n",
                "src/c.py": "z = 3\n"},
            NOW - datetime.timedelta(days=1))
        self.assertEqual(
            lines.measure(repo, "main"),
            {"code": 2, "tests": 0, "comments": 0, "docs": 0, "config": 0, "harness": 4, "generated": 0})
        text = lines.report(lines.survey([("r", repo)], "main", 30, now=NOW))
        self.assertRegex(
            text,
            r"harness +Δ +generated +Δ\n.*\n"
            r"r +2 +new .* 4 +new +0 +new\ntotal +2 .* - +- +0 +\+0\n")

    def test_from_head_counts_back_from_the_newest_commit_with_its_commits_and_authors(self):
        repo = self.repo("quiet")
        commit(repo, {"a.py": "x = 1\n"}, NOW - datetime.timedelta(days=100))
        commit(repo, {"a.py": "x = 1\ny = 2\n"}, NOW - datetime.timedelta(days=80))
        commit(repo, {"a.py": "x = 1\ny = 2\nz = 3\n"}, NOW - datetime.timedelta(days=60))
        result = lines.survey([("quiet", repo)], "main", 30, now=NOW, from_head=True)
        row = result["repos"][0]
        self.assertIsNone(result["since"])
        self.assertEqual(row["since"], (NOW - datetime.timedelta(days=90)).date().isoformat())
        self.assertEqual((row["now"]["lines"]["code"], row["then"]["lines"]["code"]), (3, 1))
        self.assertEqual((row["commits"], row["authors"]), (2, 1))
        row = lines.survey([("quiet", repo)], "main", 30, now=NOW)["repos"][0]
        self.assertEqual((row["now"]["lines"]["code"], row["then"]["lines"]["code"], row["commits"]), (3, 3, 0))

    def test_a_head_that_renames_a_file_a_partial_clone_left_out_is_counted(self):
        repo = self.repo("partial")
        git(repo, "config", "diff.renames", "true")
        text = "".join(f"x{number} = {number}\n" for number in range(40))
        commit(repo, {"old.py": text}, NOW - datetime.timedelta(days=2))
        blob = lines.git(repo, "rev-parse", "HEAD:old.py").decode().strip()
        (repo / "old.py").unlink()
        commit(repo, {"new.py": text + "y = 1\n"}, NOW - datetime.timedelta(days=1))
        loose = repo / ".git" / "objects" / blob[:2] / blob[2:]
        loose.chmod(0o600)
        loose.unlink()
        for from_head in (True, False):
            with self.subTest(from_head=from_head):
                row = lines.survey([("partial", repo)], "main", 30, now=NOW, from_head=from_head)["repos"][0]
                self.assertIsNone(row["error"])
                self.assertEqual(41, row["now"]["lines"]["code"])

    def test_checkouts_named_on_the_command_line_replace_the_targets(self):
        repo = self.repo("named")
        commit(repo, {"a.py": "x = 1\n"}, NOW - datetime.timedelta(days=1))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            lines.main(["--json", str(repo)])
        self.assertEqual([r["repo"] for r in json.loads(out.getvalue())["repos"]], ["named"])

    def test_what_a_tool_wrote_counts_apart_as_generated(self):
        repo = self.repo("r")
        commit(
            repo,
            {
                "Migrations/20261201093000_Init.cs": "using A;\n#nullable disable\n",
                "Migrations/20261201093000_Init.Designer.cs": "// <auto-generated />\nclass M {}\n",
                "Data/Seed.cs": "// <auto-generated>\nclass Seed {}\n",
                "Forms/Main.Designer.vb": "Partial Class Main\nEnd Class\n",
                "Data/ShopModelSnapshot.cs": "class S {}\n",
                "obj/Api.g.cs": "class G {}\n",
                "src/Hand.cs": "// Generated by hand, carefully.\nclass H {}\n"},
            NOW - datetime.timedelta(days=1))
        self.assertEqual(
            lines.measure(repo, "main"),
            {"code": 1, "tests": 0, "comments": 1, "docs": 0, "config": 0, "harness": 0, "generated": 10})

    def test_a_manifest_in_another_shape_is_reported_for_its_target_alone(self):
        bad, good = self.repo("bad"), self.repo("good")
        commit(bad, {".harness/manifest.json": "[1]"}, NOW - datetime.timedelta(days=1))
        commit(good, {"a.py": "x = 1\n"}, NOW - datetime.timedelta(days=1))
        result = lines.survey([("bad", bad), ("good", good)], "main", 30, now=NOW)
        self.assertIn("holds no files object", result["repos"][0]["error"])
        self.assertEqual(result["repos"][1]["now"]["lines"]["code"], 1)

    def test_targets_sit_beside_the_main_checkout_even_from_a_worktree(self):
        main = self.repo("blueprint-harness")
        (main / "targets.json").write_text('[{"repo": "o/blueprint-harness"}, {"repo": "o/other"}]')
        commit(main, {}, NOW)
        git(main, "worktree", "add", "-q", str(main / "wt"), "-b", "wt")
        here = [("blueprint-harness", main.resolve()), ("other", (self.folder / "other").resolve())]
        with contextlib.redirect_stderr(io.StringIO()) as said:
            found = lines.targets(main / "wt")
        self.assertEqual([(n, p.resolve()) for n, p in found], here)
        self.assertIn("the private targets are left out", said.getvalue())
        (self.folder / ".private").mkdir()
        (self.folder / ".private" / "harness-targets.json").write_text(
            '[{"repo": "o/secret-shop", "checks": ["build"], "config": {"repo": "o/secret-shop"}}]')
        self.assertEqual(
            [(n, p.resolve()) for n, p in lines.targets(main / "wt")],
            [*here, ("secret-shop", (self.folder / "secret-shop").resolve())])


if __name__ == "__main__":
    unittest.main()
