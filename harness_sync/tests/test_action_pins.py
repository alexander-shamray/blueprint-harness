"""`action-pins`: which pins it looks at, which it calls behind, and the one issue it files."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness_sync import action_pins
from harness_sync.tests.test_main_red_job import ROOT

OLD, NEW, TAG_OBJECT = "a" * 40, "b" * 40, "c" * 40


def listing(*tags: tuple[str, str]) -> str:
    return "".join(f"{commit}\trefs/tags/{tag}\n" for commit, tag in tags)


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, path: str, *uses: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(f"      - uses: {line}\n" for line in uses), encoding="utf-8", newline="\n")

    def behind(self, tags) -> list[str]:
        return action_pins.behind(self.root, tags, lambda seconds: None)


class WhatItLooksAt(Tree):
    def test_every_action_in_this_repository_is_looked_at_and_pinned(self) -> None:
        # What a sweep of the text finds, counted against what the comparison reads: a spelling it missed would leave
        # that pin to go stale in silence.
        wanted = set()
        for base in (ROOT / "payload", ROOT):
            for path in (base / ".github").rglob("*.y*ml"):
                rendered = base == ROOT and (ROOT / "payload" / path.relative_to(ROOT)).exists()
                for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if not rendered and re.search(r"\buses:", line.split("#")[0]) and "uses: ./" not in line:
                        wanted.add(f"{path.relative_to(ROOT).as_posix()}:{number}")
        found = action_pins.pins(ROOT)
        self.assertEqual(wanted, {where for where, *_ in found})
        self.assertTrue([where for where in wanted if where.startswith("payload/")])
        self.assertTrue([where for where in wanted if where.startswith(".github/")])
        for where, _, commit, tag in found:
            with self.subTest(where=where):
                self.assertRegex(commit, r"^[0-9a-f]{40}$")
                self.assertRegex(tag, r"^v\d+\.\d+\.\d+$")

    def test_a_root_workflow_the_payload_ships_is_the_sync_s_to_move(self) -> None:
        self.write("payload/.github/workflows/gates.yml", f"a/b@{NEW} # v1.0.1")
        self.write(".github/workflows/gates.yml", f"a/b@{OLD} # v1.0.0")
        self.write(".github/workflows/ci.yml", f"a/b/sub@{OLD} # v1.0.0", "./.github/actions/x", "docker://x:1")
        self.assertEqual(
            [
                ("payload/.github/workflows/gates.yml:1", "a/b", NEW, "v1.0.1"),
                (".github/workflows/ci.yml:1", "a/b", OLD, "v1.0.0")],
            action_pins.pins(self.root))

    def test_a_tree_with_no_pin_is_an_error_and_not_current(self) -> None:
        with self.assertRaises(action_pins.PinError):
            self.behind(lambda repo: "")


class WhatIsBehind(Tree):
    def test_the_newest_release_is_the_highest_version_and_an_annotated_tag_s_commit(self) -> None:
        self.assertEqual(
            ("v10.0.0", NEW),
            action_pins.newest(listing(
                (OLD, "v9.9.9"),
                (TAG_OBJECT, "v10.0.0"),
                (NEW, "v10.0.0^{}"),
                (OLD, "v11"),
                (OLD, "v11.0.0-beta.1"),
                (OLD, "codeql-bundle-v99.0.0"))))
        self.assertIsNone(action_pins.newest(listing((OLD, "v7"))))

    def test_a_pin_is_current_only_with_the_release_s_commit_and_tag(self) -> None:
        cases = {
            f"a/b@{NEW} # v1.0.1": False,
            f"a/b@{OLD} # v1.0.0": True,
            f"a/b@{OLD} # v1.0.1": True,
            f"a/b@{NEW} # v1.0.0": True,
            f"a/b@{NEW}": True,
            "a/b@v1": True}
        for uses, stale in cases.items():
            with self.subTest(uses=uses):
                self.write(".github/workflows/ci.yml", uses)
                lines = self.behind(lambda repo: listing((OLD, "v1.0.0"), (NEW, "v1.0.1")))
                self.assertEqual(stale, bool(lines), lines)
                if stale:
                    self.assertIn(f"newest v1.0.1 (`{NEW}`)", lines[0])

    def test_an_action_whose_releases_cannot_be_read_is_named_and_the_rest_compared(self) -> None:
        self.write(".github/workflows/ci.yml", f"a/b@{OLD} # v1.0.0", f"c/d@{OLD} # v1.0.0")
        asked = []

        def tags(repo: str) -> str:
            asked.append(repo)
            if repo == "a/b":
                raise action_pins.PinError("no answer")
            return listing((NEW, "v2.0.0"))
        lines = self.behind(tags)
        self.assertEqual("`a/b`: no release could be read", lines[0])
        self.assertIn("newest v2.0.0", lines[1])
        self.assertEqual(action_pins.TRIES, asked.count("a/b"))


class TheIssue(unittest.TestCase):
    def file(self, issues: list[dict]) -> list[tuple[list[str], str | None]]:
        calls = []

        def gh(args, text=None):
            calls.append((args, text))
            return json.dumps(issues) if args[1] == "list" else "https://github.com/o/r/issues/9\n"
        action_pins.file(["`x`: behind"], "https://run/1", gh)
        return calls[1:]

    def test_it_is_filed_once_and_then_rewritten(self) -> None:
        (args, text), = self.file([])
        self.assertEqual(["issue", "create", "--title", action_pins.TITLE], args[:4])
        self.assertIn("- `x`: behind\n", text)
        ours = {"number": 5, "title": action_pins.TITLE, "author": {"login": action_pins.AUTHOR}}
        (args, _), = self.file([ours])
        self.assertEqual(["issue", "edit", "5"], args[:3])

    def test_another_author_s_issue_of_that_title_silences_nothing(self) -> None:
        (args, _), = self.file([{"number": 5, "title": action_pins.TITLE, "author": {"login": "mallory"}}])
        self.assertEqual("create", args[1])

    def test_dispatch_may_launch_it(self) -> None:
        owned = (ROOT / "payload/.claude/scripts/gh-issue-owned.sh").read_text(encoding="utf-8")
        self.assertIn(f'\n  "{action_pins.TITLE}"\n', owned)

    def test_the_exit_says_behind_unless_it_was_filed(self) -> None:
        for lines, url, code in (([], None, 0), (["x"], None, 1), (["x"], "https://run/1", 0), ([], "https://run/1", 0)):
            with self.subTest(lines=lines, url=url), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(action_pins, "behind", return_value=lines), \
                    mock.patch.object(action_pins, "file", return_value="filed") as filed:
                self.assertEqual(code, action_pins.run(ROOT, url))
                self.assertEqual(bool(lines and url), filed.called)

    def test_the_workflow_runs_it_every_week_on_main(self) -> None:
        text = (ROOT / ".github/workflows/action-pins.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^  schedule:\n    - cron: '\d+ \d+ \* \* 1'$")
        self.assertIn("    if: github.ref == 'refs/heads/main'\n", text)
        self.assertIn('        run: python -m harness_sync action-pins --file "$RUN_URL"\n', text)
