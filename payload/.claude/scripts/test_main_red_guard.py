"""main-red-guard.sh: how `/ship` step 6 starts the target's merge-time guard and reads its verdict.

Behind a stubbed `gh` that records each call: the helper's risks are a green read for a run it did not start or a head
it was not asked about, and a wait that never ends.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatch_board import run_bounded
from review_helpers import BASH, SCRIPTS, setUpModule  # noqa: F401

HELPER = SCRIPTS / "main-red-guard.sh"
OID = "a" * 40
SINCE = "b" * 40
STUB = (
    "#!/usr/bin/env bash\n"
    'echo "$*" >> "$STUB_DIR/calls"\n'
    'take() { line=$(head -n 1 "$STUB_DIR/$1"); tail -n +2 "$STUB_DIR/$1" > "$STUB_DIR/rest"\n'
    '  mv "$STUB_DIR/rest" "$STUB_DIR/$1"; }\n'
    'case "$1 $2" in\n'
    '  "workflow list") [ -z "${STUB_LIST_FAIL:-}" ] || exit 1\n'
    '    printf "%s\\n" "${STUB_WORKFLOWS-.github/workflows/main-red-guard.yml active}" ;;\n'
    '  "pr view") echo "${STUB_VIEW-' + OID + '}" ;;\n'
    '  "repo view") [ -z "${STUB_REPO_FAIL:-}" ] || exit 1; echo "${STUB_DEFAULT-main}" ;;\n'
    '  "workflow run") [ -z "${STUB_RUN_FAIL:-}" ] || exit 1\n'
    '    for a; do case "$a" in nonce=*) printf "%s" "${a#nonce=}" > "$STUB_DIR/nonce" ;; esac; done ;;\n'
    '  "run list") nonce=$(cat "$STUB_DIR/nonce"); take lists; line=${line:-${STUB_LAST_LIST-found}}\n'
    '    [ "$line" != fail ] || exit 1\n'
    '    if [ "$line" = none ]; then echo "[{\\"databaseId\\":8,\\"displayTitle\\":\\"other (x)\\"}]"\n'
    '    else printf "[{\\"databaseId\\":8,\\"displayTitle\\":\\"other (x)\\"},'
    '{\\"databaseId\\":9,\\"displayTitle\\":\\"main-red-guard (%s)\\"}]\\n" "$nonce"; fi ;;\n'
    '  "run view") case "$*" in *"--json jobs"*)\n'
    '      [ -z "${STUB_JOBS_FAIL:-}" ] || exit 1\n'
    '      for a; do f=$a; done; printf "%s" "$STUB_JOBS" | jq -r "$f"; exit ;; esac\n'
    '    take states; line=${line:-${STUB_LAST-completed|success|https://run/9}}\n'
    '    [ "$line" != fail ] || exit 1; echo "$line" ;;\n'
    '  "api repos/{owner}/{repo}/actions/jobs/21/logs") [ -z "${STUB_LOG_FAIL:-}" ] || exit 1\n'
    '    if [ -f "$STUB_DIR/log" ]; then cat "$STUB_DIR/log"; else printf "%s\\n" "$STUB_LOG"; fi ;;\n'
    "  *) exit 9 ;;\n"
    "esac\n"
)

LIMIT = 120
RED = ("completed|failure|https://run/9",)
# What a run whose `decide` refused holds, as blueprint-backend's run 49261103522 did: nothing after it ran.
REFUSED = (("decide", "failure"), ("verdict", "failure"), ("cause", "skipped"), ("ci", "skipped"))
ASKS = ("2026-12-14T10:05:21.6576554Z ##[error]main-red-guard: GitHub's merge is into 1111111, older than main's "
        "2222222, whose .github/workflows/ci.yml it lacks: rebase the branch onto main, whose push has GitHub build "
        "the merge again")


def jobs(*named: tuple[str, str]) -> str:
    """`gh run view --json jobs` for these, the first holding the one id the stub has a log for."""
    return json.dumps({"jobs": [{"databaseId": 21 + n, "name": name, "conclusion": conclusion}
                                for n, (name, conclusion) in enumerate(named)]})


class MainRedGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="ghstub-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        stub = self.dir / "gh"
        stub.write_text(STUB, encoding="utf-8", newline="\n")
        stub.chmod(0o755)

    def run_helper(self, *args: str, states: tuple[str, ...] = (), lists: tuple[str, ...] = (), **env_extra: str):
        for name, answers in (("states", states), ("lists", lists)):
            (self.dir / name).write_text("".join(f"{a}\n" for a in answers), encoding="utf-8", newline="\n")
        env = {**os.environ, "PATH": str(self.dir) + os.pathsep + os.environ["PATH"], "STUB_DIR": str(self.dir),
               "MAIN_RED_GUARD_INTERVAL": "0", "STUB_JOBS": jobs(*REFUSED), "STUB_LOG": "", **env_extra}
        argv = [BASH, str(HELPER), *args]
        try:
            code, out, err = run_bounded(argv, self.dir, LIMIT, env=env)
        except subprocess.TimeoutExpired:
            self.fail(f"the helper did not return within {LIMIT} s")
        return subprocess.CompletedProcess(argv, code, out.decode("utf-8"), err.decode("utf-8"))

    def calls(self) -> list[str]:
        path = self.dir / "calls"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def dispatched(self) -> list[str]:
        return [call for call in self.calls() if call.startswith("workflow run")]

    def reads(self, command: str) -> int:
        return sum(call.startswith(command) for call in self.calls())

    def test_a_green_run_exits_0_and_was_started_on_the_default_branch_for_the_reviewed_head(self) -> None:
        # A branch forked before the guard landed holds no workflow to start, and one behind runs an older CI.
        result = self.run_helper("12", OID)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("https://run/9", result.stdout)
        (call,) = self.dispatched()
        nonce = (self.dir / "nonce").read_text(encoding="utf-8")
        self.assertEqual(f"workflow run main-red-guard.yml --ref main -f pr=12 -f head={OID} -f nonce={nonce}", call)
        self.assertIn("run view 9 --json status,conclusion,url", "\n".join(self.calls()))

    def test_the_guarded_head_is_passed_on(self) -> None:
        self.assertEqual(0, self.run_helper("12", OID, SINCE).returncode)
        self.assertTrue(self.dispatched()[0].endswith(f"-f since={SINCE}"))

    def test_a_red_run_exits_3_naming_it(self) -> None:
        result = self.run_helper("12", OID, states=("completed|failure|https://run/9",))
        self.assertEqual(3, result.returncode)
        self.assertIn("failure", result.stdout)
        self.assertIn("https://run/9", result.stdout)

    def test_a_guard_that_refuses_a_merge_into_an_older_main_exits_5(self) -> None:
        result = self.run_helper("12", OID, states=RED, STUB_LOG=f"2026-12-14T10:05:21Z setup\n{ASKS}\nafter")
        self.assertEqual(5, result.returncode, result.stderr)
        self.assertIn("https://run/9", result.stdout)
        self.assertIn("whose .github/workflows/ci.yml it lacks", result.stdout)

    def test_the_refusal_is_read_in_a_log_past_a_pipes_size(self) -> None:
        # A here-string of 65,541 bytes hung Git Bash (docs/harness/pitfalls.md), and a job's log is often longer.
        line = "2026-12-14T10:05:20Z fetched\n"
        for size in (65_541, 400_000):
            with self.subTest(size=size):
                padding = (line * (size // len(line) + 1))[:size - len(ASKS) - 2]
                (self.dir / "log").write_text(f"{padding}\n{ASKS}\n", encoding="utf-8", newline="\n")
                self.assertEqual(size, (self.dir / "log").stat().st_size)
                self.assertEqual(5, self.run_helper("12", OID, states=RED).returncode)

    def test_a_red_run_that_tested_the_change_exits_3_whatever_a_log_says(self) -> None:
        # The log is the first job's, so a helper that read any failed job's would answer 5 here.
        for named in ((("ci / suites", "failure"), ("decide", "success"), ("verdict", "failure")),
                      (("decide", "failure"), ("legs", "failure"), ("verdict", "failure")),
                      (("decide", "failure"), ("legs", "cancelled"), ("verdict", "failure")),
                      (("decide", "timed_out"), ("verdict", "failure")),
                      (("verdict", "failure"), ("decide", "success")),
                      ()):
            with self.subTest(named=named):
                result = self.run_helper("12", OID, states=RED, STUB_JOBS=jobs(*named), STUB_LOG=ASKS)
                self.assertEqual(3, result.returncode, result.stderr)

    def test_a_cancelled_run_is_never_the_refusal(self) -> None:
        result = self.run_helper("12", OID, states=("completed|cancelled|u",), STUB_LOG=ASKS)
        self.assertEqual(3, result.returncode)

    def test_a_decide_job_red_for_another_reason_exits_3(self) -> None:
        # The step's own text is printed into the log before it runs, so the words outside an error are no refusal.
        for log in ("", "2026-12-14T10:05:21Z ##[error]main-red-guard: causes.json: no `causes` list",
                    "2026-12-14T10:05:21Z   echo \"::error::rebase the branch onto main\"",
                    "2026-12-14T10:05:21Z ##[notice]rebase the branch onto main"):
            with self.subTest(log=log):
                self.assertEqual(3, self.run_helper("12", OID, states=RED, STUB_LOG=log).returncode)

    def test_a_red_run_whose_jobs_or_log_cannot_be_read_stays_red(self) -> None:
        for env in ({"STUB_JOBS_FAIL": "1"}, {"STUB_LOG_FAIL": "1"}):
            with self.subTest(env=env):
                result = self.run_helper("12", OID, states=RED, STUB_LOG=ASKS, **env)
                self.assertEqual(3, result.returncode)
                self.assertIn("so it stays red", result.stderr)

    def test_a_cancelled_run_is_no_green(self) -> None:
        self.assertEqual(3, self.run_helper("12", OID, states=("completed|cancelled|u",)).returncode)

    def test_a_running_guard_is_waited_for(self) -> None:
        result = self.run_helper("12", OID, states=("queued||u", "in_progress||u", "completed|success|u"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(3, sum(call.startswith("run view") for call in self.calls()))

    def test_a_guard_past_its_limit_cannot_say(self) -> None:
        result = self.run_helper("12", OID, states=("in_progress||u",) * 3, MAIN_RED_GUARD_LIMIT="0",
                                 STUB_LAST="in_progress||u")
        self.assertEqual(2, result.returncode)
        self.assertIn("still in_progress", result.stderr)

    def test_a_read_of_the_run_that_fails_is_made_again(self) -> None:
        # The second sequence misses eight reads, so it passes only where the one that answers sets the count back.
        for states in (("fail", "completed|success|u"),
                       ("fail",) * 4 + ("in_progress||u",) + ("fail",) * 4 + ("completed|success|u",)):
            with self.subTest(states=states):
                (self.dir / "calls").unlink(missing_ok=True)
                result = self.run_helper("12", OID, states=states)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(len(states), self.reads("run view"))
                self.assertEqual(1, len(self.dispatched()))

    def test_a_run_no_read_answers_for_cannot_say(self) -> None:
        result = self.run_helper("12", OID, STUB_LAST="fail")
        self.assertEqual(2, result.returncode)
        self.assertIn("cannot read run 9 of main-red-guard.yml, 5 reads in a row", result.stderr)
        self.assertEqual(5, self.reads("run view"))

    def test_a_failed_read_of_the_run_list_is_made_again(self) -> None:
        for lists in (("fail", "found"), ("fail",) * 4 + ("none",) + ("fail",) * 4 + ("found",)):
            with self.subTest(lists=lists):
                (self.dir / "calls").unlink(missing_ok=True)
                result = self.run_helper("12", OID, lists=lists)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(len(lists), self.reads("run list"))
                self.assertEqual(1, len(self.dispatched()))

    def test_a_run_list_no_read_answers_for_cannot_say(self) -> None:
        result = self.run_helper("12", OID, STUB_LAST_LIST="fail")
        self.assertEqual(2, result.returncode)
        self.assertIn("cannot list the runs of main-red-guard.yml, 5 reads in a row", result.stderr)
        self.assertEqual(5, self.reads("run list"))

    def test_the_reads_missed_while_finding_the_run_are_not_counted_against_it(self) -> None:
        result = self.run_helper("12", OID, lists=("fail",) * 4, states=("fail",) * 4)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_a_failed_read_stays_inside_each_loops_bound(self) -> None:
        # The list first, so that each count holds one run's reads alone.
        result = self.run_helper("12", OID, STUB_LAST_LIST="fail", MAIN_RED_GUARD_FIND="2")
        self.assertEqual(2, result.returncode)
        self.assertIn("after 2 reads", result.stderr)
        self.assertEqual(2, self.reads("run list"))
        result = self.run_helper("12", OID, STUB_LAST="fail", MAIN_RED_GUARD_LIMIT="0")
        self.assertEqual(2, result.returncode)
        self.assertIn("main-red-guard still unread after 0 s: run 9", result.stderr)
        self.assertEqual(1, self.reads("run view"))

    def test_a_run_it_cannot_find_is_not_taken_for_another(self) -> None:
        result = self.run_helper("12", OID, STUB_LAST_LIST="none", MAIN_RED_GUARD_FIND="2")
        self.assertEqual(2, result.returncode)
        self.assertEqual(2, sum(call.startswith("run list") for call in self.calls()))
        self.assertFalse(any(call.startswith("run view") for call in self.calls()))

    def test_a_target_without_the_workflow_has_nothing_to_guard(self) -> None:
        for listed in (".github/workflows/ci.yml active", ".github/workflows/main-red-guard.yml disabled_manually"):
            with self.subTest(listed=listed):
                result = self.run_helper("12", OID, STUB_WORKFLOWS=listed)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn("nothing to guard", result.stdout)
                self.assertEqual([], self.dispatched())

    def test_a_workflow_list_as_long_as_its_limit_cannot_say(self) -> None:
        # Cut, it could leave the guard out and read as a target without one.
        listed = "\n".join(f".github/workflows/w{n}.yml active" for n in range(1000))
        result = self.run_helper("12", OID, STUB_WORKFLOWS=listed)
        self.assertEqual(2, result.returncode)
        self.assertIn("--limit 1000", self.calls()[0])
        self.assertEqual([], self.dispatched())

    def test_a_moved_head_exits_4_and_starts_nothing(self) -> None:
        result = self.run_helper("12", OID, STUB_VIEW="c" * 40)
        self.assertEqual(4, result.returncode)
        self.assertEqual([], self.dispatched())

    def test_a_failed_read_or_start_cannot_say(self) -> None:
        for env in ({"STUB_LIST_FAIL": "1"}, {"STUB_RUN_FAIL": "1"}, {"STUB_REPO_FAIL": "1"},
                    {"STUB_DEFAULT": ""}):
            with self.subTest(env=env):
                self.assertEqual(2, self.run_helper("12", OID, **env).returncode)

    def test_a_malformed_argument_is_a_usage_error_before_any_call(self) -> None:
        for args in ((), ("12",), ("x", OID), ("12", "abc"), ("12", OID, "zz"), ("12", OID, SINCE, "extra")):
            with self.subTest(args=args):
                self.assertEqual(2, self.run_helper(*args).returncode)
        self.assertEqual([], self.calls())


if __name__ == "__main__":
    unittest.main()
