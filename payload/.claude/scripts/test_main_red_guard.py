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
from review_helpers import BASH, GH_STUB, SCRIPTS, setUpModule  # noqa: F401

HELPER = SCRIPTS / "main-red-guard.sh"
OID = "a" * 40
SINCE = "b" * 40
STUB = (
    GH_STUB +
    'echo "$*" >> "$STUB_DIR/calls"\n'
    # The first line of a queue of answers, taken off it, with no process started.
    'take() { local rest; { IFS= read -r line || :; IFS= read -r -d "" rest || :; } < "$STUB_DIR/$1"\n'
    '  printf "%s" "$rest" > "$STUB_DIR/$1"; }\n'
    # A refusal by GitHub's hourly limit, which resets a second later, as gh logs it.
    'spent() { printf "%s\\n" "* Request at x" "< HTTP/2.0 403 Forbidden" "< X-Ratelimit-Limit: 5000" '
    '"< X-Ratelimit-Remaining: 0" "< X-Ratelimit-Reset: $(($(date +%s) + 1))" "< X-Ratelimit-Resource: core" '
    '"< X-Ratelimit-Used: 5000" "" "* Request took 1s" "gh: API rate limit exceeded (HTTP 403)" >&2; exit 1; }\n'
    'case "$1 $2" in\n'
    '  "workflow list") [ -z "${STUB_LIST_FAIL:-}" ] || exit 1\n'
    '    printf "%s\\n" "${STUB_WORKFLOWS-.github/workflows/main-red-guard.yml active}" ;;\n'
    '  "pr view") echo "${STUB_VIEW-' + OID + '}" ;;\n'
    '  "repo view") [ -z "${STUB_REPO_FAIL:-}" ] || exit 1; echo "${STUB_DEFAULT-main}" ;;\n'
    '  "workflow run") [ -z "${STUB_RUN_FAIL:-}" ] || exit 1\n'
    '    for a; do case "$a" in nonce=*) printf "%s" "${a#nonce=}" > "$STUB_DIR/nonce" ;; esac; done\n'
    '    take starts; [ "$line" != lost ] || { echo "net/http: TLS handshake timeout" >&2; exit 1; } ;;\n'
    '  "run list") read -r nonce < "$STUB_DIR/nonce"; take lists; line=${line:-${STUB_LAST_LIST-found}}\n'
    '    printf "%s\\n" "$line" > "$STUB_DIR/listed"; [ "$line" != fail ] || exit 1\n'
    '    if [ "$line" = none ]; then echo "[{\\"databaseId\\":8,\\"displayTitle\\":\\"other (x)\\"}]"\n'
    '    else printf "[{\\"databaseId\\":8,\\"displayTitle\\":\\"other (x)\\"},'
    '{\\"databaseId\\":9,\\"displayTitle\\":\\"main-red-guard (%s)\\"}]\\n" "$nonce"; fi ;;\n'
    '  "run view") case "$*" in *"--json jobs"*)\n'
    '      take drops; [ "${line:-${STUB_JOBS_DROP:-}}" != drop ] || { echo "net/http: TLS handshake timeout" >&2; exit 1; }\n'
    '      [ "$line" != limited ] || spent\n'
    '      [ "$line" != refuse ] || { echo "HTTP 403: Forbidden" >&2; exit 1; }\n'
    '      [ -z "${STUB_JOBS_FAIL:-}" ] || exit 1\n'
    '      src=jobs; [ ! -s "$STUB_DIR/later" ] || [ "$(grep -c "^workflow run" "$STUB_DIR/calls")" -lt 2 ] || src=later\n'
    '      for a; do f=$a; done; read -r rows < "$STUB_DIR/$src"; printf "%s" "$rows" | jq -r "$f"; exit ;; esac\n'
    '    take states; line=${line:-${STUB_LAST-completed|success|https://run/9}}\n'
    '    [ "$line" != limited ] || spent; [ "$line" != fail ] || exit 1; echo "$line" ;;\n'
    # The second listing answers as the first just did, unless a case sets it apart.
    '  "api repos/{owner}/{repo}/actions/workflows/main-red-guard.yml/runs?per_page=100")\n'
    '    read -r nonce < "$STUB_DIR/nonce"; read -r line < "$STUB_DIR/listed"; line=${STUB_SECOND_LIST:-$line}\n'
    '    [ "$line" != fail ] || exit 1; [ "$line" != none ] || nonce=x; for a; do f=$a; done\n'
    '    printf "{\\"workflow_runs\\":[{\\"id\\":9,\\"event\\":\\"%s\\",\\"display_title\\":\\"guard (%s)\\"}]}"'
    ' "${STUB_EVENT:-workflow_dispatch}" "$nonce" | jq -r "$f" ;;\n'
    '  "api --help") [ "${STUB_GH:-}" = old ] || echo "      --allow-escape-sequences   Allow them" ;;\n'
    '  "api repos/{owner}/{repo}/actions/jobs/21/logs") [ -z "${STUB_LOG_FAIL:-}" ] || exit 1\n'
    '    [ -z "${STUB_LOG_DROP:-}" ] || { echo "net/http: TLS handshake timeout" >&2; exit 1; }\n'
    '    case "${STUB_GH:-new} $*" in\n'
    '      old*--allow-escape-sequences*) echo "unknown flag: --allow-escape-sequences" >&2; exit 1 ;;\n'
    '      old*|*--allow-escape-sequences*) ;;\n'
    "      *) [[ $STUB_LOG != *$'\\033'* ]] || { echo \"the response contains terminal escape sequences; pass "
    '--allow-escape-sequences to output it anyway" >&2; exit 1; } ;;\n'
    '    esac\n'
    '    if [ -f "$STUB_DIR/log" ]; then command cat "$STUB_DIR/log"; else printf "%s\\n" "$STUB_LOG"; fi ;;\n'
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


def jobs(*named: tuple[str, str], steps: tuple[tuple[str, str], ...] = (("Set up job", "success"),)) -> str:
    """`gh run view --json jobs` for these, the first holding the one id the stub has a log for; `steps` are each's."""
    ran = [{"name": name, "conclusion": conclusion} for name, conclusion in steps]
    return json.dumps({"jobs": [{"databaseId": 21 + n, "name": name, "conclusion": conclusion, "steps": ran}
                                for n, (name, conclusion) in enumerate(named)]})


class GuardRun(unittest.TestCase):
    """The helper behind the stub, and what it asked of `gh`."""

    helper = HELPER

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="ghstub-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        stub = self.dir / "gh"
        stub.write_text(STUB, encoding="utf-8", newline="\n")
        stub.chmod(0o755)

    def run_helper(
        self,
        *args: str,
        states: tuple[str, ...] = (),
        lists: tuple[str, ...] = (),
        starts: tuple[str, ...] = (),
        drops: tuple[str, ...] = (),
        later: tuple[str, ...] = (),
        **env_extra: str
    ):
        held = env_extra.pop("STUB_JOBS", jobs(*REFUSED))
        for name, answers in (
            ("states", states),
            ("lists", lists),
            ("starts", starts),
            ("jobs", (held,)),
            ("drops", drops),
            ("later", later)
        ):
            (self.dir / name).write_text("".join(f"{a}\n" for a in answers), encoding="utf-8", newline="\n")
        env = {
            **{name: value for name, value in os.environ.items() if name != "HARNESS_DISPATCHED"},
            "PATH": str(self.dir) + os.pathsep + os.environ["PATH"],
            "STUB_DIR": str(self.dir),
            "MAIN_RED_GUARD_INTERVAL": "0",
            "STUB_LOG": "",
            **env_extra}
        argv = [BASH, str(self.helper), *args]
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


class MergeTurn(GuardRun):
    """A dispatched group asks whether a sync beside it merges first, before the guard starts."""

    def setUp(self) -> None:
        super().setUp()
        beside = self.dir / "scripts"
        beside.mkdir()
        for name in (HELPER.name, "gh-read-bound.sh", "pick-python.sh"):
            shutil.copy(SCRIPTS / name, beside)
        self.helper = beside / HELPER.name

    def board(self, code: int) -> None:
        (self.dir / "scripts" / "dispatch_board.py").write_text(
            "import os, sys\n"
            "with open(os.path.join(os.environ['STUB_DIR'], 'calls'), 'a') as calls:\n"
            "    calls.write(' '.join(sys.argv[1:]) + '\\n')\n"
            f"sys.exit({code})\n",
            encoding="utf-8",
            newline="\n")

    def test_the_turn_is_asked_before_the_guard_starts_and_only_by_a_dispatched_session(self) -> None:
        self.board(0)
        self.assertEqual(0, self.run_helper("12", OID).returncode)
        self.assertNotIn("merge-turn", self.calls())
        result = self.run_helper("12", OID, HARNESS_DISPATCHED="1")
        self.assertEqual((0, ""), (result.returncode, result.stderr))
        calls = self.calls()
        self.assertLess(calls.index("merge-turn"), calls.index(self.dispatched()[1]))

    def test_the_turn_is_asked_where_there_is_no_guard_to_run(self) -> None:
        self.board(0)
        result = self.run_helper("12", OID, HARNESS_DISPATCHED="1", STUB_WORKFLOWS="")
        self.assertIn("nothing to guard", result.stdout)
        self.assertEqual("merge-turn", self.calls()[0])

    def test_a_turn_that_cannot_be_read_is_said_and_the_guard_goes_on(self) -> None:
        self.board(2)
        result = self.run_helper("12", OID, HARNESS_DISPATCHED="1")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("merge turn: whether a sync goes first could not be read", result.stderr)


class MainRedGuard(GuardRun):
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

    def test_the_refusal_is_read_by_either_gh_in_a_log_holding_escape_sequences_and_said_without_them(self) -> None:
        # A newer gh refuses such a log without its flag, and an older one refuses the flag.
        coloured = "\x1b[1;31mrebase\x1b[0m \x1b(B\x1b]0;title\x07\x1bPdata\x1b\\the"
        asks = ASKS.replace("rebase the", coloured) + "\x1b[K\x08\x9d\x9b0m"
        for gh in ("new", "old"):
            with self.subTest(gh=gh):
                result = self.run_helper(
                    "12",
                    OID,
                    states=RED,
                    STUB_GH=gh,
                    STUB_LOG=f"2026-12-14T10:05:21Z \x1b[36;1msetup\x1b[0m\n{asks}\nafter")
                self.assertEqual(5, result.returncode, result.stderr)
                self.assertIn(ASKS.partition("##[error]")[2], result.stdout)
                self.assertNotRegex(result.stdout + result.stderr, r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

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
        for named in (
            (("ci / suites", "failure"), ("decide", "success"), ("verdict", "failure")),
            (("decide", "failure"), ("legs", "failure"), ("verdict", "failure")),
            (("decide", "failure"), ("legs", "cancelled"), ("verdict", "failure")),
            (("decide", "timed_out"), ("verdict", "failure")),
            (("verdict", "failure"), ("decide", "success")),
            ()
        ):
            with self.subTest(named=named):
                result = self.run_helper("12", OID, states=RED, STUB_JOBS=jobs(*named), STUB_LOG=ASKS)
                self.assertEqual(3, result.returncode, result.stderr)

    def test_a_cancelled_run_is_never_the_refusal(self) -> None:
        result = self.run_helper("12", OID, states=("completed|cancelled|u",), STUB_LOG=ASKS)
        self.assertEqual(3, result.returncode)

    def test_a_decide_job_red_for_another_reason_exits_3(self) -> None:
        # The step's own text is printed into the log before it runs, so the words outside an error are no refusal.
        for log in (
            "",
            "2026-12-14T10:05:21Z ##[error]main-red-guard: causes.json: no `causes` list",
            "2026-12-14T10:05:21Z   echo \"::error::rebase the branch onto main\"",
            "2026-12-14T10:05:21Z ##[notice]rebase the branch onto main"
        ):
            with self.subTest(log=log):
                self.assertEqual(3, self.run_helper("12", OID, states=RED, STUB_LOG=log).returncode)

    def test_a_red_run_whose_jobs_or_log_cannot_be_read_stays_red(self) -> None:
        for env in ({"STUB_JOBS_FAIL": "1"}, {"STUB_LOG_FAIL": "1"}):
            with self.subTest(env=env):
                result = self.run_helper("12", OID, states=RED, STUB_LOG=ASKS, **env)
                self.assertEqual(3, result.returncode)
                self.assertIn("so it stays red", result.stderr)

    def test_a_red_run_whose_jobs_the_network_dropped_is_unread_and_not_red(self) -> None:
        result = self.run_helper("12", OID, states=RED, STUB_JOBS_DROP="drop")
        self.assertEqual((2, 1), (result.returncode, len(self.dispatched())), result.stdout)
        self.assertRegex(result.stderr, "(?m)^network: ")
        self.assertNotIn("main-red-guard is", result.stdout)
        self.assertNotIn("stays red", result.stderr)

    def test_a_drop_the_guard_went_on_from_is_not_why_a_later_red_exits(self) -> None:
        # The first read of the jobs drops, the next says the runner failed, and the second run is red by its own step.
        result = self.run_helper(
            "12",
            OID,
            states=RED * 2,
            drops=("drop",),
            later=(jobs(("ci", "failure")),),
            STUB_JOBS=jobs(("decide", "cancelled"), steps=()))
        self.assertEqual((3, 2), (result.returncode, len(self.dispatched())), result.stderr)
        self.assertNotRegex(result.stderr, "(?m)^network: ")

    def test_a_drop_the_next_read_was_refused_after_still_leaves_the_red_unread(self) -> None:
        for env in ({"drops": ("drop", "refuse")}, {"drops": ("", "refuse"), "STUB_LOG_DROP": "1"}):
            with self.subTest(env=env):
                (self.dir / "calls").unlink(missing_ok=True)
                result = self.run_helper("12", OID, states=RED, GH_READ_PAUSES="", **env)
                self.assertEqual((2, 2), (result.returncode, self.reads("run view 9 --json jobs")), result.stdout)
                self.assertRegex(result.stderr, "(?m)^network: ")
                self.assertNotIn("main-red-guard is", result.stdout)

    def test_a_cancelled_run_is_no_green(self) -> None:
        self.assertEqual(3, self.run_helper("12", OID, states=("completed|cancelled|u",)).returncode)


class ARunnerThatFailedIsStartedOnceMore(GuardRun):
    """A red the runner made and not the change is one more run, and never a third."""

    CANCELLED = ("completed|cancelled|https://run/9",)

    def test_a_run_whose_runner_failed_before_a_step_of_its_own_is_started_once_more(self) -> None:
        # The run is `failure` where `verdict` is red over the cancelled job, and `cancelled` where the whole run was.
        named = (("decide", "cancelled"), ("verdict", "failure"), ("ci", "skipped"))
        for steps in (
            (("Set up job", "cancelled"),),
            (("Set up job", "failure"), ("Complete job", "success")),
            (("Set up job", "cancelled"), ("Decide", "cancelled")),
            ()
        ):
            for ended in (self.CANCELLED, RED):
                with self.subTest(steps=steps, ended=ended):
                    (self.dir / "calls").unlink(missing_ok=True)
                    result = self.run_helper("12", OID, SINCE, states=ended, STUB_JOBS=jobs(*named, steps=steps))
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertIn("the runner failed and not the change: decide", result.stdout)
                    first, second = self.dispatched()
                    self.assertNotEqual(first, second, "the second run is found by a name of its own")
                    self.assertIn(f"-f since={SINCE}", second)

    def test_it_is_started_no_third_time(self) -> None:
        result = self.run_helper(
            "12",
            OID,
            STUB_LAST=self.CANCELLED[0],
            STUB_JOBS=jobs(("decide", "cancelled"), steps=(("Set up job", "cancelled"),)))
        self.assertEqual((6, 2), (result.returncode, len(self.dispatched())), result.stderr)
        self.assertRegex(result.stderr, "(?m)^runner: main-red-guard's decide ended before a step of its own")

    def test_both_runs_share_the_one_limit(self) -> None:
        # The first run is over by the first read, and the search for the second takes longer than the limit leaves.
        result = self.run_helper(
            "12",
            OID,
            states=self.CANCELLED,
            STUB_LAST="in_progress||u",
            MAIN_RED_GUARD_LIMIT="2",
            MAIN_RED_GUARD_INTERVAL="1",
            lists=("found", "none", "none"),
            STUB_JOBS=jobs(("decide", "cancelled"), steps=()))
        self.assertEqual((2, 2), (result.returncode, len(self.dispatched())), result.stderr)
        self.assertEqual(
            2,
            sum("--json status" in call for call in self.calls()),
            "the second run got a limit of its own")

    def test_a_run_red_or_cancelled_in_a_step_of_its_own_is_not_started_again(self) -> None:
        for steps in (
            (("Set up job", "success"), ("Decide", "failure")),
            (("Set up job", "success"), ("Decide", "cancelled")),
            (("Set up job", "success"),)
        ):
            for ended in (self.CANCELLED, RED):
                with self.subTest(steps=steps, ended=ended):
                    (self.dir / "calls").unlink(missing_ok=True)
                    result = self.run_helper("12", OID, states=ended, STUB_JOBS=jobs(("ci", "failure"), steps=steps))
                    self.assertEqual((3, 1), (result.returncode, len(self.dispatched())), result.stderr)

    def test_one_red_job_beside_a_failed_runner_is_red(self) -> None:
        held = {"jobs": [
            {"databaseId": 21, "name": "ci / a", "conclusion": "cancelled", "steps": []},
            {
                "databaseId": 22,
                "name": "ci / b",
                "conclusion": "failure",
                "steps": [{"name": "Set up job", "conclusion": "success"}, {"name": "t", "conclusion": "failure"}]}]}
        result = self.run_helper("12", OID, states=RED, STUB_JOBS=json.dumps(held))
        self.assertEqual((3, 1), (result.returncode, len(self.dispatched())), result.stderr)


class AReadOrStartThatFailsIsMadeAgain(GuardRun):
    """A lost answer is asked for again inside a bound, and what no read answers cannot say."""

    def test_a_start_whose_answer_was_lost_is_looked_for_before_it_is_made_again(self) -> None:
        result = self.run_helper("12", OID, starts=("lost",))
        self.assertEqual((0, 1), (result.returncode, len(self.dispatched())), result.stderr)
        (self.dir / "calls").unlink()
        result = self.run_helper("12", OID, starts=("lost",), lists=("none",) * 2, MAIN_RED_GUARD_FIND="2")
        self.assertEqual((0, 2), (result.returncode, len(self.dispatched())), result.stderr)
        self.assertEqual(*self.dispatched())
        (self.dir / "calls").unlink()
        result = self.run_helper("12", OID, starts=("lost", "lost"), STUB_LAST_LIST="none", MAIN_RED_GUARD_FIND="2")
        self.assertEqual((2, 2), (result.returncode, len(self.dispatched())))
        self.assertRegex(result.stderr, "(?m)^network: ")

    def test_a_running_guard_is_waited_for(self) -> None:
        result = self.run_helper("12", OID, states=("queued||u", "in_progress||u", "completed|success|u"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(3, sum(call.startswith("run view") for call in self.calls()))

    def test_a_guard_past_its_limit_cannot_say(self) -> None:
        result = self.run_helper(
            "12",
            OID,
            states=("in_progress||u",) * 3,
            MAIN_RED_GUARD_LIMIT="0",
            STUB_LAST="in_progress||u")
        self.assertEqual(2, result.returncode)
        self.assertIn("still in_progress", result.stderr)

    def test_a_read_of_the_run_that_fails_is_made_again(self) -> None:
        # The second sequence misses eight reads, so it passes only where the one that answers sets the count back.
        for states in (
            ("fail", "completed|success|u"),
            ("fail",) * 4 + ("in_progress||u",) + ("fail",) * 4 + ("completed|success|u",)
        ):
            with self.subTest(states=states):
                (self.dir / "calls").unlink(missing_ok=True)
                result = self.run_helper("12", OID, states=states)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(len(states), self.reads("run view"))
                self.assertEqual(1, len(self.dispatched()))

    def limited(self, **more):
        return self.run_helper("12", OID, GH_LIMIT_DIR=(self.dir / "limit").as_posix(), GH_LIMIT_SPREAD="0", **more)

    def test_a_read_githubs_limit_refused_is_made_again_after_the_reset_and_is_no_miss(self) -> None:
        result = self.limited(states=("limited",) * 6 + ("completed|success|u",))
        self.assertEqual((0, 1), (result.returncode, len(self.dispatched())), result.stderr)
        self.assertEqual(6, result.stderr.count("past the limit's reset, and goes on"))

    def test_a_red_whose_reason_the_limit_hid_is_read_again_and_not_called_red(self) -> None:
        result = self.limited(drops=("limited",), STUB_LAST=RED[0], STUB_LOG=ASKS)
        self.assertEqual((5, 1), (result.returncode, len(self.dispatched())), result.stderr)
        self.assertNotIn("so it stays red", result.stderr)

    def test_a_reset_past_the_guards_own_limit_ends_with_the_limits_code(self) -> None:
        result = self.limited(states=("limited",), MAIN_RED_GUARD_LIMIT="-1")
        self.assertEqual(75, result.returncode, result.stderr)
        self.assertRegex(result.stderr, "(?m)^limit until ")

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
        result = self.run_helper("12", OID, STUB_LAST_LIST="fail", MAIN_RED_GUARD_FIND="2", MAIN_RED_GUARD_LIMIT="0")
        self.assertEqual(2, result.returncode)
        self.assertIn("after 2 passes", result.stderr)
        self.assertEqual(2, self.reads("run list"))
        result = self.run_helper("12", OID, STUB_LAST="fail", MAIN_RED_GUARD_LIMIT="0")
        self.assertEqual(2, result.returncode)
        self.assertIn("main-red-guard still unread after 0 s: run 9", result.stderr)
        self.assertEqual(1, self.reads("run view"))

    def test_a_run_it_cannot_find_is_not_taken_for_another(self) -> None:
        result = self.run_helper("12", OID, STUB_LAST_LIST="none", MAIN_RED_GUARD_FIND="2", MAIN_RED_GUARD_LIMIT="0")
        self.assertEqual(2, result.returncode)
        self.assertEqual(2, sum(call.startswith("run list") for call in self.calls()))
        self.assertFalse(any(call.startswith("run view") for call in self.calls()))

    def test_a_run_listed_only_after_the_tenth_read_ends_on_its_own_verdict(self) -> None:
        # GitHub listed one seven minutes after its start was answered, past the ten passes the helper then made.
        for state, code in (("completed|success|https://run/9", 0), ("completed|failure|https://run/9", 3)):
            with self.subTest(state=state):
                (self.dir / "calls").unlink(missing_ok=True)
                result = self.run_helper("12", OID, lists=("none",) * 12, states=(state,))
                self.assertEqual((code, 1), (result.returncode, len(self.dispatched())), result.stderr)
                self.assertIn("https://run/9", result.stdout)
                self.assertEqual(13, self.reads("run list"))

    def test_a_run_the_first_listing_never_names_is_found_by_the_second(self) -> None:
        for first in ("none", "fail"):
            with self.subTest(first=first):
                (self.dir / "calls").unlink(missing_ok=True)
                result = self.run_helper("12", OID, STUB_LAST_LIST=first, STUB_SECOND_LIST="found")
                self.assertEqual((0, 1), (result.returncode, self.reads("run list")), result.stderr)

    def test_a_run_of_another_event_named_for_the_nonce_is_not_the_guards(self) -> None:
        result = self.run_helper(
            "12",
            OID,
            STUB_LAST_LIST="none",
            STUB_SECOND_LIST="found",
            STUB_EVENT="pull_request",
            MAIN_RED_GUARD_FIND="2",
            MAIN_RED_GUARD_LIMIT="0")
        self.assertEqual((2, 0), (result.returncode, self.reads("run view")), result.stdout)
        self.assertIn("after 2 passes", result.stderr)

    def test_a_pass_one_listing_answered_is_no_missed_read(self) -> None:
        result = self.run_helper("12", OID, lists=("none",) * 8, STUB_SECOND_LIST="fail")
        self.assertEqual((0, 9), (result.returncode, self.reads("run list")), result.stderr)

    def test_a_run_never_listed_is_looked_for_until_the_limit(self) -> None:
        result = self.run_helper(
            "12",
            OID,
            STUB_LAST_LIST="none",
            MAIN_RED_GUARD_FIND="1",
            MAIN_RED_GUARD_INTERVAL="1",
            MAIN_RED_GUARD_LIMIT="20")
        self.assertEqual((2, 1), (result.returncode, len(self.dispatched())), result.stderr)
        self.assertRegex(result.stderr, "no run of main-red-guard.yml named for [0-9-]+ after ([2-9]|[12][0-9]) passes")

    def test_the_search_for_the_run_is_inside_its_limit(self) -> None:
        # Found as the limit ends, a run still going is read once and not waited for again.
        result = self.run_helper(
            "12",
            OID,
            lists=("none",) * 2,
            STUB_LAST="in_progress||u",
            MAIN_RED_GUARD_FIND="5",
            MAIN_RED_GUARD_INTERVAL="1",
            MAIN_RED_GUARD_LIMIT="2")
        self.assertEqual((2, 1), (result.returncode, self.reads("run view")), result.stderr)
        self.assertIn("still in_progress after 2 s", result.stderr)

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
        for env in ({"STUB_LIST_FAIL": "1"}, {"STUB_RUN_FAIL": "1"}, {"STUB_REPO_FAIL": "1"}, {"STUB_DEFAULT": ""}):
            with self.subTest(env=env):
                self.assertEqual(2, self.run_helper("12", OID, **env).returncode)

    def test_a_malformed_argument_is_a_usage_error_before_any_call(self) -> None:
        for args in ((), ("12",), ("x", OID), ("12", "abc"), ("12", OID, "zz"), ("12", OID, SINCE, "extra")):
            with self.subTest(args=args):
                self.assertEqual(2, self.run_helper(*args).returncode)
        self.assertEqual([], self.calls())


if __name__ == "__main__":
    unittest.main()
