"""copies_land.py: what stands before the merge of the pull request that refreshes `targets/`, each gate failing alone.

`judge`, which reads the pull request itself, is a stand-in here; harness_sync/tests/test_copies.py holds it.
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import copies_land
import dispatch_run
import sync_pr
from harness_sync.copies import Judged
from harness_sync.pr import SyncError

NIGHT, EARLIER = "20261230-010000", "20261229-010000"
OID, REBASED, LANDED = "a" * 40, "b" * 40, "c" * 40
MERGE = ["pr", "merge", "42", "--rebase", "--match-head-commit", OID]


class Lands(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "checkout"
        self.put(".harness/config.json", json.dumps({"repo": "o/harness", "task_list": "tasks.md"}))
        self.night(NIGHT)
        self.judged = [Judged(42, OID, [])]  # each look takes the next, and the last answers again
        self.git = {"branch": "main\n", "status": "", "log": ""}
        self.checks = [(0, "sync-tool\tsuccess\nrulesets\tsuccess\n", None)]
        self.red = [(0, "", "")]
        self.guard = [(0, "", "")]
        self.state = "MERGED"
        self.refuses = None
        self.writes, self.order = [], []
        for owner, name, value in (
            (copies_land, "ROOT", self.root),
            (copies_land, "judge", lambda *_: self.next(self.judged)),
            (copies_land, "GhCli", lambda *_: mock.Mock(run=self.write)),
            (sync_pr, "run", self.run_child),
            (sync_pr, "read", lambda argv, timeout=60: self.git[argv[1]]),
            (sync_pr, "required_contexts", lambda: {"sync-tool", "rulesets"}),
            (sync_pr, "read_json", lambda argv: {"state": self.state, "mergeCommit": {"oid": LANDED}})
        ):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def night(self, run, **fields):
        self.put(f"artifacts/dispatch/{run}/state.json", json.dumps({"run": run, "groups": {}, **fields}))

    @staticmethod
    def next(answers):
        return answers.pop(0) if len(answers) > 1 else answers[0]

    def run_child(self, argv, cwd=None, timeout=60):
        script = argv[1].rpartition("/")[2]
        self.order.append(script)
        if script == "pr-checks.sh":
            self.assertEqual(["42", "--rerun"], argv[2:])
            code, out, err = self.next(self.checks)
            return code, out, err or f"the checks of {OID}\n"
        return self.next({"main-red-open.sh": self.red, "main-red-guard.sh": self.guard}[script])

    def write(self, argv):
        self.writes.append(argv)
        self.order.append(argv[1])
        if self.refuses and argv[1] == "merge":
            raise SyncError(self.refuses)
        return ""

    def land(self, run=NIGHT):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = copies_land.main([run])
        self.assertEqual(1, out.getvalue().count("\n"))
        return code, out.getvalue().strip()

    def held(self, code, text, run=NIGHT):
        """It ended with `code` on a line holding `text`, and merged nothing."""
        got, line = self.land(run)
        self.assertEqual(code, got, line)
        self.assertTrue(line.startswith({1: "owner: ", 3: "waits: "}[code]), line)
        self.assertIn(text, line)
        self.assertNotIn("merge", [argv[1] for argv in self.writes])

    def test_a_proved_green_one_is_merged_at_the_head_it_proved(self):
        self.assertEqual((0, f"landed: #42 as {LANDED}"), self.land())
        self.assertEqual([MERGE], self.writes)
        # The guard may take over an hour, so main's colour is read again after it.
        self.assertEqual(
            ["pr-checks.sh", "main-red-open.sh", "main-red-guard.sh", "main-red-open.sh", "merge"],
            self.order)

    def test_only_the_night_open_here_lands_it(self):
        self.night(EARLIER)
        for run in (EARLIER, "20270101-000000", "../x", ""):
            with self.subTest(run=run):
                self.held(3, "is not the night open here", run)
        self.put(f"artifacts/dispatch/{NIGHT}/result.json", "{}")
        for run in (EARLIER, NIGHT):
            with self.subTest(ended=run):
                self.held(3, "is not the night open here", run)
        self.assertEqual(([], []), (self.order, self.writes))

    def test_a_resumed_night_that_has_reported_once_still_lands_it(self):
        # It writes report.md over the first, and only its result says that it ended.
        self.put(f"artifacts/dispatch/{NIGHT}/report.md", "x")
        self.assertEqual(0, self.land()[0])

    def test_a_dependabot_night_is_not_one(self):
        self.night("20261230-020000", kind="deps")
        self.assertEqual(0, self.land()[0], "one beside it takes nothing from the night")
        self.writes.clear()
        self.held(3, "is not the night open here", "20261230-020000")

    def test_a_night_that_ends_or_is_stopped_while_the_gates_run_merges_nothing(self):
        for name, text in (("STOP", "the owner stopped the night"), ("result.json", "is not the night open here")):
            path = f"artifacts/dispatch/{NIGHT}/{name}"
            looks = iter([lambda: None, lambda: self.put(path, "x")])

            def look(*_):
                next(looks)()
                return Judged(42, OID, [])
            with self.subTest(name=name), mock.patch.object(copies_land, "judge", look):
                self.held(3, text)
            (self.root / path).unlink()

    def test_it_takes_one_run_and_nothing_else(self):
        for argv in ([], [NIGHT, "42"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(2, copies_land.main(argv))
        self.assertEqual([], self.order)

    def test_none_open_is_no_failure(self):
        self.judged = [None]
        self.assertEqual((0, "none: no pull request refreshes targets/"), self.land())
        self.assertEqual([], self.order)

    def test_one_that_fails_the_proof_is_the_owners_with_the_reason_and_no_gate_is_read(self):
        self.judged = [Judged(42, OID, ["it changes 'README.md', no copy of a target's config"])]
        self.held(1, "it changes 'README.md'")
        self.assertEqual([], self.order)

    def test_a_red_check_is_the_owners(self):
        self.checks = [(1, "sync-tool\tfailure\n", None)]
        self.held(1, "checks did not pass")

    def test_checks_that_end_with_no_verdict_wait(self):
        for code in (5, 7, 8, 9):
            with self.subTest(code=code):
                self.checks = [(code, "", None)]
                self.held(3, "checks did not pass")

    def test_green_checks_of_another_head_wait(self):
        self.checks = [(0, "sync-tool\tsuccess\nrulesets\tsuccess\n", f"the checks of {REBASED}\n")]
        self.held(3, "head moved")

    def test_a_required_check_that_never_reported_waits(self):
        self.checks = [(0, "sync-tool\tsuccess\n", None)]
        self.held(3, "no rulesets on its head")

    def test_a_red_main_waits_before_the_guard_and_after_it(self):
        red = (3, "7 https://x", "")
        for reads in ([red], [(0, "", ""), red]):
            with self.subTest(reads=len(reads)):
                self.red = reads
                self.held(3, "waits for a green main: 7 https://x")

    def test_a_guard_that_did_not_pass_waits(self):
        for code in (2, 3, 4):
            with self.subTest(code=code):
                self.guard = [(code, "", "the guard's reason")]
                self.held(3, "the guard's reason")

    def test_a_config_or_a_head_that_moved_while_the_gates_ran_waits(self):
        for later in (Judged(42, OID, ["it is not what o/shop's main gives now"]), Judged(42, REBASED, []), None):
            with self.subTest(later=later):
                self.judged = [Judged(42, OID, []), later]
                self.held(3, "moved while its checks ran")

    def test_a_rebase_the_guard_asks_for_is_made_once_and_all_is_proved_again(self):
        self.guard = [(5, "", ""), (0, "", "")]
        self.assertEqual(0, self.land()[0])
        self.assertEqual([["pr", "update-branch", "42", "--rebase"], MERGE], self.writes)
        self.assertEqual(2, self.order.count("pr-checks.sh"))
        self.writes.clear()
        self.guard = [(5, "", "")]
        self.held(3, "main moved again")
        self.assertEqual(1, len(self.writes))

    def test_only_a_clean_main_as_pushed_may_prove_it(self):
        for key, said, text in (
            ("branch", "fix/x\n", "not on main"),
            ("status", " M harness_sync/copies.py\n", "not clean"),
            ("log", "abc1234\n", "ahead of origin")
        ):
            with self.subTest(key=key), mock.patch.dict(self.git, {key: said}):
                self.held(3, text)
                self.assertEqual([], self.order)

    def test_a_refused_merge_is_told_and_one_whose_answer_was_lost_is_read(self):
        self.refuses = "gh pr merge failed: policy"
        self.assertEqual(0, self.land()[0])
        self.state = "OPEN"
        code, line = self.land()
        self.assertEqual((3, True), (code, "policy" in line), line)

    def test_a_read_that_fails_waits(self):
        lost = [refusal("no network") for refusal in (SyncError, sync_pr.Refusal, dispatch_run.Refusal)]
        for error in (*lost, json.JSONDecodeError("bad", "", 0)):
            with self.subTest(error=type(error).__name__), mock.patch.object(copies_land, "judge", side_effect=error):
                self.held(3, "")


if __name__ == "__main__":
    unittest.main()
