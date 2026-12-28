"""Tests for the counter of suite runs and waits, against synthetic transcripts."""

import contextlib
import io
import json
import pathlib
import tempfile
import unittest

from measure import runs


def at(minute):
    return f"2026-12-28T10:{minute:02}:00Z"


def call(minute, name, command, behind=False):
    given = {"command": command, **({"run_in_background": True} if behind else {})}
    part = {"type": "tool_use", "name": "Bash", "id": name, "input": given}
    return {"type": "assistant", "timestamp": at(minute), "message": {"content": [part]}}


def result(minute, name, error=False):
    part = {"type": "tool_result", "tool_use_id": name, "content": "ok", "is_error": error}
    return {"type": "user", "timestamp": at(minute), "message": {"content": [part]}}


def notice(minute, name):
    said = f"<task-notification><tool-use-id>{name}</tool-use-id></task-notification>"
    return {"type": "user", "timestamp": at(minute), "message": {"content": said}}


class WhatACommandRuns(unittest.TestCase):
    def test_a_class_is_told_from_a_module_and_a_module_from_a_whole_suite(self):
        for command, kind in (
            ("py -3.12 -m unittest viewer.test_page_tasks.TheCard", "class"),
            ("py -3.12 -m unittest test_x.A.test_y -v", "class"),
            ("py -3.12 -m unittest discover -s viewer -t . -k card", "class"),
            ("cd s && py -3.12 -m unittest test_a test_b 2>&1 | tail -5", "module"),
            ("py -3.12 -m unittest discover -s viewer -t . -p test_page_tasks.py", "module"),
            ("py -3.12 payload/.claude/scripts/test_pr_checks.py", "module"),
            ("py -3.12 -m unittest discover -s viewer -t .", "suite"),
            ("py -3.12 -m unittest discover -s s -p 'test_*.py'", "suite"),
            ("py -3.12 .claude/scripts/shard-harness-suite.py --selective", "selective"),
            ("py -3.12 .claude/scripts/shard-harness-suite.py", "whole"),
            ("grep -n main .claude/scripts/shard-harness-suite.py", None),
            ("sed -n 1,9p viewer/test_page_tasks.py", None)
        ):
            with self.subTest(command=command):
                self.assertEqual(kind, runs.kind_of(command))


class OneSession(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)
        (self.root / "p").mkdir()

    def write(self, *lines, name="s"):
        path = self.root / "p" / f"{name}.jsonl"
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        return path

    SESSION = (
        call(0, "a", "py -3.12 -m unittest test_x"),
        result(2, "a"),
        call(3, "b", "bash .claude/scripts/gh-pr-create.sh x"),
        result(3, "b"),
        call(4, "c", "bash .claude/scripts/pr-checks.sh 7 --rerun", behind=True),
        result(4, "c"),
        call(6, "d", "git push origin fix/x"),
        notice(10, "c"),
        call(12, "e", "bash .claude/scripts/pr-checks.sh 7 --rerun", behind=True),
        notice(20, "e"),
        call(23, "f", "bash .claude/scripts/gh-pr-merge.sh 7 abc"),
        result(24, "f"))

    def test_a_wait_ends_at_its_notice_and_one_pushed_over_is_on_a_replaced_head(self):
        self.assertEqual(
            {"runs": [("module", 120.0)], "waits": [(360.0, True), (480.0, False)], "landing": 1200.0},
            runs.read(self.write(*self.SESSION)))

    def test_a_session_that_merged_nothing_is_not_counted(self):
        self.assertIsNone(runs.read(self.write(*self.SESSION[:-2])))

    def test_a_merge_only_named_or_refused_is_no_merge_and_a_create_only_named_opens_nothing(self):
        named = call(23, "f", "grep -n oid .claude/scripts/gh-pr-merge.sh")
        for landing in ((named, result(24, "f")), (self.SESSION[-2], result(24, "f", error=True))):
            with self.subTest(landing=landing):
                self.assertIsNone(runs.read(self.write(*self.SESSION[:-2], *landing)))
        early = (call(0, "g", "cat .claude/scripts/gh-pr-create.sh"), result(1, "g"))
        self.assertEqual(1200.0, runs.read(self.write(*early, *self.SESSION))["landing"])

    def test_a_run_with_no_end_is_counted_with_no_time(self):
        row = runs.read(self.write(call(0, "a", "py -m unittest test_x"), *self.SESSION[-2:]))
        self.assertEqual(([("module", None)], None), (row["runs"], row["landing"]))
        self.assertEqual({"calls": 1, "hours": 0.0}, runs.summarise([row])["runs"]["module"])

    def test_the_command_sums_the_newest_sessions_that_merged(self):
        self.write(*self.SESSION, name="one")
        self.write(*self.SESSION[:-2], name="unmerged")
        for more, counted in (([], 1), (["--last", "1"], 1), (["--until", "2026-12-27", "--since", "2026-12-27"], 0)):
            with self.subTest(more=more), contextlib.redirect_stdout(io.StringIO()) as said:
                runs.main(["--project", "p", "--root", str(self.root), "--since", "2026-12-28", *more])
                found = json.loads(said.getvalue())
                self.assertEqual(counted, found["sessions"])
        self.assertEqual({"median": None, "p90": None}, found["waits a session"])


if __name__ == "__main__":
    unittest.main()
