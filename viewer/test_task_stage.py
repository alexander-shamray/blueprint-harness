"""What a running group is at, as its executor's transcript shows it."""

import json
import os
import unittest

from viewer.test_run_viewer import Case, called


def at(minute, record):
    return {**record, "timestamp": f"2026-01-01T10:{minute:02}:00Z"}


def ran(command):
    return called("Bash", command=command)


REVIEW = called("Agent", subagent_type="branch-reviewer")


class StageTests(Case):
    def setUp(self):
        super().setUp()
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)

    def stage(self):
        group = self.group()
        return group["stage"], (group["stage_since"] or "")[14:16]

    def test_the_stage_and_its_beginning_follow_what_the_executor_runs(self):
        path, _ = self.working()
        begun = self.stage()
        self.assertEqual("write", begun[0])
        checks = ran("bash .claude/scripts/pr-checks.sh 12 --rerun")
        steps = (
            (ran("py -3.12 -m unittest"), begun),
            (REVIEW, ("review", "02")),
            (ran("git push"), ("review", "02")),
            (REVIEW, ("review", "04")),
            (checks, ("checks", "05")),
            (checks, ("checks", "05")),
            (ran("bash .claude/scripts/main-red-guard.sh 12 abc"), ("merge", "07")),
            (ran("bash .claude/scripts/gh-pr-merge.sh 12 abc"), ("merge", "07")),
            (REVIEW, ("review", "09")),
            # Reading a helper is not running it.
            (ran("cat .claude/scripts/pr-checks.sh"), ("review", "09")))
        for minute, (record, stage) in enumerate(steps, 1):
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(at(minute, record)) + "\n")
            with self.subTest(minute=minute):
                self.assertEqual(stage, self.stage())

    def anew(self, *records):
        """The transcript from its beginning, which the viewer goes back to only once it has seen it shorter."""
        self.working()
        self.stage()
        self.working(*records)

    def test_writing_after_the_checks_or_the_merge_is_writing_again(self):
        checks, merge = (ran(f"bash .claude/scripts/{name}.sh 12 abc") for name in ("pr-checks", "gh-pr-merge"))
        edit, note = (called("Edit", file_path=path) for path in (
            "C:\\shop\\src\\a.py",
            "C:\\shop\\artifacts\\pr\\body.md"))
        for before, stage in ((checks, "checks"), (merge, "merge")):
            for then, after in (
                (edit, ("write", "03")),
                (ran("git commit -F -"), ("write", "03")),
                (note, (stage, "02")),
                (ran("git log -3"), (stage, "02"))
            ):
                with self.subTest(stage=stage, then=then):
                    self.anew(at(2, before), at(3, then))
                    self.assertEqual(after, self.stage())
        self.anew(at(2, REVIEW), at(3, edit))
        self.assertEqual(("review", "02"), self.stage())

    def test_a_transcript_begun_anew_begins_the_stage_anew(self):
        self.working(at(2, REVIEW))
        self.assertEqual(("review", "02"), self.stage())
        self.working()
        self.assertEqual("write", self.group()["stage"])

    def test_a_group_with_no_transcript_or_no_executor_has_no_stage(self):
        self.assertEqual(("", ""), self.stage())
        self.working()
        self.state(status="done")
        self.assertEqual(("", ""), self.stage())


if __name__ == "__main__":
    unittest.main()
