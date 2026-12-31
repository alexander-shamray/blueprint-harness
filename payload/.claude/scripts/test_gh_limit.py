"""gh_limit.py and gh-read-bound.sh's half of it: GitHub's hourly limit read off the answers got anyway.

The stand-in `gh` prints what the real one prints under `GH_DEBUG=api`, taken from gh 2.92.0 on 2026-12-26, and only
then. Every case has a log of its own, so none reads or writes the machine's.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import deps_run
import dispatch_board
import dispatch_run
import gh_limit
import hang_watch
import issue_decisions
import sync_pr
import test_pr_checks_rerun
from review_helpers import BASH, GH_STUB, SCRIPTS, setUpModule, temp_root  # noqa: F401
from test_pr_checks import StubbedChecks, job

LIMITED = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"
PLAIN = "gh: Resource not accessible by personal access token (HTTP 403)"


def debug(used, reset, status="200 OK", resource="core", limit=5000, body='{\n  "a": 1\n}'):
    """One request as gh logs it."""
    return (f"* Request at 2026-12-26 02:04:17 +0500 +05 m=+0.27\n* Request to https://api.github.com/x\n"
            f"> GET /x HTTP/1.1\n> Authorization: token ████\n\n< HTTP/2.0 {status}\n< Content-Type: application/json\n"
            f"< X-Ratelimit-Limit: {limit}\n< X-Ratelimit-Remaining: {limit - used}\n< X-Ratelimit-Reset: {reset}\n"
            f"< X-Ratelimit-Resource: {resource}\n< X-Ratelimit-Used: {used}\n\n{body}\n\n* Request took 1.3s\n")


class Logged(unittest.TestCase):
    def setUp(self):
        self.home = Path(temp_root(self)) / "gh-limit"
        self.enterContext(mock.patch.dict(os.environ, {"GH_LIMIT_DIR": self.home.as_posix(), "GH_LIMIT_SPREAD": "0"}))
        self.now = int(time.time())
        self.reset = self.now + 1500

    def lines(self):
        return [line.split(" ") for path in sorted(self.home.glob("*.log"))
                for line in path.read_text(encoding="utf-8").splitlines()]

    def spend(self, share, reset=None, who="viewer", count=1, resource="core"):
        gh_limit.note(who, count, resource, 50 * share, 5000, reset or self.reset)


class AnAnswerIsRead(Logged):
    def answered(self, code, err, out=b"out"):
        return gh_limit.answered(code, out, err.encode(), "case.py")

    def test_the_headers_are_noted_and_only_ghs_own_words_are_left(self):
        said = "[git.exe remote -v]\n" + debug(76, self.reset) + debug(77, self.reset) + debug(
            9,
            self.reset + 5,
            resource="graphql")
        self.assertEqual((0, b"out", b""), self.answered(0, said))
        self.assertEqual(
            [
                ["case.py", "2", "core", "77", "5000", str(self.reset)],
                ["case.py", "1", "graphql", "9", "5000", str(self.reset + 5)]],
            [line[1:] for line in self.lines()])
        self.assertEqual(
            (1, b"out", b"gh: Not Found (HTTP 404)\n"),
            self.answered(1, debug(78, self.reset, "404 Not Found") + "gh: Not Found (HTTP 404)\n"))

    def test_a_refusal_by_the_limit_has_a_code_and_a_word_of_its_own(self):
        for said in (LIMITED, "X Failed to log in to github.com\n- The token in keyring is invalid."):
            with self.subTest(said=said):
                code, _, err = self.answered(1, debug(5000, self.reset, "403 Forbidden") + said)
                self.assertEqual(gh_limit.CODE, code)
                self.assertEqual(gh_limit.word(self.reset) + "\n", err.decode())
                self.assertNotIn("HTTP", err.decode())
        self.assertRegex(gh_limit.word(self.reset), r"\Alimit until \d\d:\d\d: .*no new sign-in is needed\Z")

    def test_a_plain_403_is_the_failure_it_was(self):
        for used in (77, 4999):
            self.assertEqual(
                (1, b"out", f"{PLAIN}\n".encode()),
                self.answered(1, debug(used, self.reset, "403 Forbidden") + PLAIN))
        self.assertEqual((1, b"out", f"{PLAIN}\n".encode()), self.answered(1, PLAIN))

    def test_an_answers_text_is_no_header_and_no_word_of_ghs(self):
        body = f"< X-Ratelimit-Used: 5000\n< HTTP/2.0 403 Forbidden\n{LIMITED}\nHTTP 502"
        self.assertEqual((1, b"out", b"no\n"), self.answered(1, debug(77, self.reset, body=body) + "no\n"))
        self.assertEqual(["77"], [line[4] for line in self.lines()])

    def test_a_refusal_that_names_no_reset_takes_a_known_one_or_a_guess(self):
        code, _, err = self.answered(1, LIMITED)
        self.assertEqual((gh_limit.CODE, 1), (code, len(self.lines())))
        self.assertAlmostEqual(self.now + gh_limit.UNKNOWN, gh_limit.met(), delta=5)
        self.spend(100)
        self.assertEqual(f"{gh_limit.word(self.reset)}\n", self.answered(1, LIMITED)[2].decode())

    def test_a_ci_jobs_answers_are_its_own_tokens(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "GH_LIMIT_DIR": ""}):
            self.assertIsNone(gh_limit.home())
            self.assertEqual({}, gh_limit.reading())


class TheReading(Logged):
    def test_the_fullest_window_that_has_not_ended_answers(self):
        # GitHub answers one resource from several windows, seen on 2026-12-26: 507 used, then 21, then 519.
        self.spend(96)
        self.spend(1, self.reset + 1200)
        self.assertEqual((96, self.reset), (gh_limit.worst().share, gh_limit.worst().reset))
        self.spend(100, self.now - 5)
        self.assertEqual(96, gh_limit.worst().share)
        self.assertIsNone(gh_limit.met())
        self.assertTrue(gh_limit.met_since(self.now - 60))
        self.assertFalse(gh_limit.met_since(self.now + 60))

    def test_the_thresholds(self):
        self.assertEqual((1, None, None), (gh_limit.pace(), gh_limit.held(), gh_limit.met()))
        for share, pace, held, met in (
            (79, 1, False, False),
            (80, 2, False, False),
            (94, 2, False, False),
            (95, 2, True, False),
            (100, 2, True, True)
        ):
            self.spend(share)
            with self.subTest(share=share):
                self.assertEqual(
                    (pace, held, met),
                    (gh_limit.pace(), gh_limit.held() is not None, gh_limit.met() is not None))

    def test_the_log_names_who_asked_and_a_torn_line_costs_nothing(self):
        self.spend(10, who="a", count=3)
        self.spend(11, who="b", count=5)
        self.spend(12, who="a", count=4)
        with next(self.home.glob("*.log")).open("ab") as log:
            log.write(b"17 torn\n\xff\n1 a 2 core 1 0 5\n")
        self.assertEqual([("a", 7), ("b", 5)], gh_limit.askers())
        self.assertIn("core 600 of 5000 (12 %)", gh_limit.line())
        self.assertIn("asked most in the last hour: a 7, b 5", gh_limit.line())

    def test_a_new_hour_drops_the_files_no_reading_opens(self):
        self.home.mkdir()
        hour = self.now // 3600
        for name in (hour - 5, hour - 2, hour - 1, "notes"):
            (self.home / f"{name}.log").write_text("", encoding="utf-8")
        for half in ("python", "shell"):
            with self.subTest(half=half):
                (self.home / f"{hour}.log").unlink(missing_ok=True)
                (self.home / f"{hour - 5}.log").write_text("", encoding="utf-8")
                if half == "python":
                    self.spend(1)
                else:
                    subprocess.run(
                        [BASH, "-c", '. "$0"; limit_note 1 core 1 5000 9', str(SCRIPTS / "gh-read-bound.sh")],
                        check=True)
                self.assertEqual(
                    {f"{hour - 1}.log", f"{hour}.log", "notes.log"},
                    {path.name for path in self.home.iterdir()} - {f"{hour + 1}.log"})

    def test_the_wait_sleeps_to_the_reset_and_a_moment_more(self):
        clock, slept = [float(self.now)], []

        def sleep(seconds):
            slept.append(seconds)
            clock[0] += seconds
        self.spend(100)
        with mock.patch.object(gh_limit.time, "time", lambda: clock[0]), mock.patch.object(gh_limit, "SLEEP", sleep), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, gh_limit.main(["wait"]))
            self.assertIn("limit until ", out.getvalue())
            self.assertTrue(1505 <= sum(slept) < 1565, sum(slept))
            slept.clear()
            self.assertEqual("the limit is not spent", gh_limit.wait())
        self.assertEqual([], slept)

    def test_the_two_halves_hold_one_set_of_numbers(self):
        library = (SCRIPTS / "gh-read-bound.sh").read_text(encoding="utf-8")
        self.assertIn(f"\nLIMIT_CODE={gh_limit.CODE}\nLIMIT_SLOW={gh_limit.SLOW}\n", library)
        self.assertIn(f"now + {gh_limit.WINDOW} ", library)
        self.assertIn(f" + {gh_limit.UNKNOWN}))", library)


class Shell(Logged):
    """The library over a stand-in `gh` that says `SAID` under the debug mode, and `ERR` with it."""

    def setUp(self):
        super().setUp()
        self.bin = Path(temp_root(self))
        stub = self.bin / "gh"
        stub.write_text(
            GH_STUB + 'echo "$*" >> "$STUB/calls"\n[ "${GH_DEBUG-}" != api ] || cat "$STUB/said" >&2\n'
            '[ -z "$ERR" ] || echo "$ERR" >&2\nprintf "%s" "$OUT"\nexit "$CODE"\n',
            encoding="utf-8",
            newline="\n")
        stub.chmod(0o755)

    def shell(self, script, said="", err="", code=0, out="out", name="helper.sh", **more):
        (self.bin / "said").write_text(said, encoding="utf-8", newline="\n")
        (self.bin / "calls").unlink(missing_ok=True)
        helper = self.bin / name
        helper.write_text(
            f'set -euo pipefail\n. "{(SCRIPTS / "gh-read-bound.sh").as_posix()}"\n{script}\n',
            encoding="utf-8",
            newline="\n")
        env = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "STUB": self.bin.as_posix(),
            "ERR": err,
            "CODE": str(code),
            "OUT": out,
            "GH_READ_PAUSES": "",
            **more}
        return subprocess.run([BASH, helper.as_posix()], capture_output=True, text=True, encoding="utf-8", env=env)

    def called(self):
        return (self.bin / "calls").read_text(encoding="utf-8").splitlines()


class TheShellReadsTheSame(Shell):
    def test_both_halves_part_an_answer_alike(self):
        inside = f"< X-Ratelimit-Used: 5000\n{LIMITED}"
        for name, said, err, code in (
                ("answered", "[git.exe remote -v]\n" + debug(76, self.reset) + debug(77, self.reset), "", 0),
                ("graphql too", debug(5, self.reset) + debug(9, self.reset, resource="graphql"), "", 0),
                ("missing", debug(78, self.reset, "404 Not Found"), "gh: Not Found (HTTP 404)", 1),
                ("plain 403", debug(78, self.reset, "403 Forbidden"), PLAIN, 1),
                ("the limit", debug(5000, self.reset, "403 Forbidden"), LIMITED, 1),
                ("the limit, called a bad token", debug(5000, self.reset, "403 Forbidden"), "invalid token", 1),
                ("text of an answer", debug(77, self.reset, body=inside), "no", 1)):
            with self.subTest(name=name):
                for path in self.home.glob("*.log"):
                    path.unlink()
                r = self.shell("bounded 60 gh api x", said, err, code)
                ours = self.lines()
                for path in self.home.glob("*.log"):
                    path.unlink()
                theirs = gh_limit.answered(code, b"out", (said + (f"{err}\n" if err else "")).encode(), "helper.sh")
                self.assertEqual((theirs[0], "out", theirs[2].decode()), (r.returncode, r.stdout, r.stderr))
                self.assertEqual([line[1:] for line in self.lines()], [line[1:] for line in ours])
                self.assertEqual(["api x"], self.called())

    def test_both_halves_read_one_share_of_one_log(self):
        for share, reset, resource in (
            (30, self.reset, "core"),
            (96, self.reset - 60, "graphql"),
            (2, self.reset + 900, "graphql"),
            (100, self.now - 9, "core")
        ):
            self.spend(share, reset, resource=resource)
            window = gh_limit.worst()
            self.assertEqual(
                f"{window.share} {window.reset}" if window else "",
                self.shell("limit_reading").stdout.strip())
        self.assertEqual("120\n0.5", self.shell('limit_pace 60; limit_pace 0.5').stdout.strip())

    def test_a_helpers_own_code_gives_way_to_the_limits_and_to_nothing_else(self):
        script = 'got=$(gh_read api x) || { echo "cannot read it" >&2; exit 3; }'
        spent = debug(5000, self.reset, "403 Forbidden")
        r = self.shell(script, spent, LIMITED, 1)
        self.assertEqual(gh_limit.CODE, r.returncode)
        self.assertTrue(r.stderr.startswith("limit until "), r.stderr)
        self.assertNotIn("network:", r.stderr)
        self.assertEqual(3, self.shell(script, debug(9, self.reset, "403 Forbidden"), PLAIN, 1).returncode)
        # One it goes on without is not why it ends.
        self.assertEqual(0, self.shell("gh_read api x || :", spent, LIMITED, 1).returncode)

    def test_the_limit_is_asked_once_and_never_as_a_dropped_read(self):
        r = self.shell("gh_read api x", debug(5000, self.reset, "403 Forbidden"), LIMITED, 1, GH_READ_PAUSES="0 0 0")
        self.assertEqual((gh_limit.CODE, ["api x"]), (r.returncode, self.called()))
        r = self.shell(
            'gh_write api x || echo "dropped $NETWORK_DROPPED"',
            debug(5000, self.reset, "403 Forbidden"),
            LIMITED,
            1)
        self.assertEqual("outdropped 0", r.stdout.strip())

    def test_a_mark_that_is_no_time_is_dropped_and_never_run(self):
        ran = self.bin / "ran"
        r = self.shell(f"""mkdir -p "$LIMIT_DIR"; echo 'x[$(echo > "{ran.as_posix()}")]' > "$LIMIT_MARK"
limit_slept 60 || echo "$?"; [ -e "$LIMIT_MARK" ] || echo gone""")
        self.assertEqual((["1", "gone"], False), (r.stdout.split(), ran.exists()), r.stderr)

    def test_the_log_names_the_helper(self):
        self.shell("gh_read api x", debug(9, self.reset), name="pr-state.sh")
        self.assertEqual([("pr-state.sh", 1)], gh_limit.askers())

    def test_every_helper_that_calls_gh_does_it_through_the_library(self):
        # A bare call is counted by nobody, and its refusal reads as a bad token.
        for path in sorted(SCRIPTS.glob("*.sh")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split(" #")[0] if not line.lstrip().startswith("#") else ""
                for opening in ("$(gh ", "| gh ", "' gh ", "! gh ", "&& gh "):
                    self.assertNotIn(opening, code, f"{path.name}:{number}")
                self.assertFalse(code.lstrip().startswith("gh "), f"{path.name}:{number}")


    def test_every_exit_trap_beside_the_library_ends_on_the_limits(self):
        # A trap takes the place of the one before, so a helper's own would give the limit's refusal a code of its own.
        texts = {path.name: path.read_text(encoding="utf-8") for path in SCRIPTS.glob("*.sh")}
        holding, before = {"gh-read-bound.sh"}, set()
        while holding != before:
            before = set(holding)
            holding |= {name for name, text in texts.items()
                        if any(re.search(rf"^\s*\. .*/{re.escape(held)}", text, re.M) for held in before)}
        self.assertLessEqual({"git-pr-rewrite.sh", "git-trailer-pr.sh", "pr-checks.sh"}, holding)
        for name in sorted(holding):
            for line in re.findall(r"^\s*trap '.*' EXIT", texts[name], re.M):
                self.assertRegex(line, r"""limit_ends "\$(ended|\?)"' EXIT\Z""", name)

    def test_a_call_makes_its_files_without_a_program_under_git_bash_and_leaves_none(self):
        counted = 'mktemp() { echo made >> "$GH_LIMIT_DIR.made"; command mktemp "$@"; }\n'
        for call in ("gh_read api x", "gh_write api x"):
            for code, err in ((0, ""), (1, "gh: Not Found (HTTP 404)\n")):
                with self.subTest(call=call, code=code):
                    result = self.shell(
                        f'{counted}rc=0; {call} || rc=$?; ls /tmp/gh-read.* 2> /dev/null | grep -F "gh-read.$$." '
                        '|| :; exit "$rc"',
                        err=err,
                        code=code)
                    self.assertEqual((code, "out", err), (result.returncode, result.stdout.strip(), result.stderr))
        made = Path(f"{self.home.as_posix()}.made")
        self.assertEqual(os.name != "nt", made.exists())

    def test_a_file_the_shell_cannot_make_is_mktemps(self):
        # A name already taken, a link's among them, is never written through. macOS's bash 3.2 has no `BASHPID`, and
        # never takes this branch but here.
        result = self.shell(
            'BASHPID=${BASHPID:-$$}; RANDOM=1; at="/tmp/gh-read.$BASHPID.$RANDOM$RANDOM"; '
            'echo kept > "$at"; RANDOM=1; MSYSTEM=x; OSTYPE=msys; hold_said; '
            '[ "$held" != "$at" ] && [ -f "$held" ] && cat "$at"; rm -f "$at" "$held"')
        self.assertEqual((0, "kept"), (result.returncode, result.stdout.strip()), result.stderr)

    def test_the_library_is_read_by_a_shell_in_posix_mode(self):
        # hint-bound.sh is sourced into macOS's `sh`, a bash 3.2 there, which stops at a process substitution.
        text = "\n".join(line for line in (SCRIPTS / "gh-read-bound.sh").read_text(encoding="utf-8").splitlines()
                         if not line.lstrip().startswith("#"))
        self.assertNotRegex(text, r"[<>]\(|<<<")


class AWatchWaitsForTheReset(StubbedChecks):
    """pr-checks.sh over a limit that refuses some of its reads and then resets."""

    def setUp(self):
        super().setUp()
        self.home = self.bin / "limit"
        stub = self.bin / "gh"
        # LIMITED.<read> holds how many of that read's next calls the limit refuses.
        text = stub.read_text(encoding="utf-8").replace(
            "dropped() {\n",
            """dropped() {
  if [ -e "$STUB_DIR/LIMITED.$1" ] && read -r left < "$STUB_DIR/LIMITED.$1" && [ "$left" -gt 0 ]; then
    echo $((left - 1)) > "$STUB_DIR/LIMITED.$1"
    [ "${GH_DEBUG-}" != api ] || sed "s/RESET/$(($(date +%s) + ${STUB_RESET_IN:-1}))/" "$STUB_DIR/refusal" >&2
    echo "$STUB_LIMITED" >&2; exit 1
  fi
""",
            1)
        stub.write_text(text, encoding="utf-8", newline="\n")
        (self.bin / "refusal").write_text(debug(5000, "RESET", "403 Forbidden"), encoding="utf-8", newline="\n")

    def watch(self, *args, limited=(), times=1, **more):
        for read in limited:
            (self.bin / f"LIMITED.{read}").write_text(f"{times}\n", encoding="utf-8", newline="\n")
        return self.checks(
            *(args or ("--watch",)),
            GH_LIMIT_DIR=self.home.as_posix(),
            GH_LIMIT_SPREAD="0",
            STUB_LIMITED=LIMITED,
            **more)

    def test_a_wait_that_meets_the_limit_goes_on_after_the_reset(self):
        r = self.watch(
            limited=("repo", "head", "merge", "runs", "jobs", "status", "checks"),
            PR_CHECKS_FAILED_READS="1")
        # With one failed read allowed, a refusal counted as one would have ended it.
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual([("harness-drift", "success")], self.rows(r))
        self.assertEqual(7, r.stderr.count("limit until "))
        self.assertEqual(7, r.stderr.count("past the limit's reset, and goes on"))
        self.assertNotIn("network:", r.stderr)

    def test_what_the_limit_hid_is_not_called_green(self):
        r = self.watch(limited=("jobs",), jobs={1: [job("build", conclusion="failure")]})
        self.assertEqual((1, [("build", "failure")]), (r.returncode, self.rows(r)))
        r = self.watch(limited=("checks",), times=2)
        self.assertEqual((0, 2), (r.returncode, r.stderr.count("limit until ")))

    def test_a_reset_past_the_watchs_own_limit_ends_it_as_pending(self):
        r = self.watch(limited=("jobs",), STUB_RESET_IN="900", PR_CHECKS_WATCH_SECONDS="60")
        self.assertEqual((8, ""), (r.returncode, r.stdout))
        self.assertIn("GitHub's limit resets past the watch's own limit of 60 s", r.stderr)

    def test_one_reading_that_is_no_wait_ends_with_the_limits_code(self):
        (self.bin / "LIMITED.jobs").write_text("1\n", encoding="utf-8", newline="\n")
        r = self.checks(GH_LIMIT_DIR=self.home.as_posix(), STUB_LIMITED=LIMITED)
        self.assertEqual((gh_limit.CODE, ""), (r.returncode, r.stdout))
        self.assertIn("\nlimit until ", r.stderr)


class ARerunTheLimitRefuses(test_pr_checks_rerun.ARerunThatTurnsGreen):
    def test_it_is_asked_again_after_the_reset_and_is_no_red_of_the_changes(self):
        stub = self.bin / "gh"
        text = stub.read_text(encoding="utf-8").replace(
            '  "run rerun") echo "$*" >> "$STUB_CALLS"\n',
            """  "run rerun")
    echo "$*" >> "$STUB_CALLS"
    if [ -e "$STUB_DIR/refusal" ]; then
      sed "s/RESET/$(($(date +%s) + 1))/" "$STUB_DIR/refusal" >&2; rm "$STUB_DIR/refusal"; exit 1
    fi
""",
            1)
        stub.write_text(text, encoding="utf-8", newline="\n")
        (self.bin / "refusal").write_text(
            debug(5000, "RESET", "403 Forbidden") + f"{LIMITED}\n",
            encoding="utf-8",
            newline="\n")
        self.green_after_one()
        r = self.rerun(
            [test_pr_checks_rerun.DOWNLOAD],
            GH_LIMIT_DIR=(self.bin / "limit").as_posix(),
            GH_LIMIT_SPREAD="0")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(2, len(self.started()))
        self.assertIn("past the limit's reset, and goes on", r.stderr)
        self.assertNotIn("refused to rerun", r.stderr)


class PythonsCallersReadTheSame(Logged):
    def child(self, code, err, out=b""):
        return mock.patch.object(dispatch_board, "_run_bounded", return_value=(code, out, err.encode()))

    def test_every_call_of_gh_is_noted_and_no_other(self):
        with self.child(0, debug(7, self.reset)) as ran:
            self.assertEqual((0, b"", b""), dispatch_board.run_bounded(["C:/x/gh.exe", "api", "x"], ".", 5))
            self.assertEqual("api", ran.call_args.args[3]["GH_DEBUG"])
            self.assertEqual(1, len(self.lines()))
            dispatch_board.run_bounded(["C:/x/git.exe", "status"], ".", 5)
            self.assertIsNone(ran.call_args.args[3])
        self.assertEqual(1, len(self.lines()))

    def test_a_read_the_limit_refused_is_githubs_and_is_not_asked_again(self):
        spent = debug(5000, self.reset, "403 Forbidden") + LIMITED
        slept = []
        with self.child(1, spent) as ran, mock.patch.object(dispatch_board, "RETRY_SLEEP", slept.append), \
                mock.patch.object(sync_pr.time, "sleep", slept.append), \
                mock.patch.object(sync_pr, "path_which", lambda name: f"/bin/{name}"):
            code, out, err = dispatch_board._read_github(["/bin/gh", "api", "x"], ".")
            self.assertEqual(gh_limit.CODE, code)
            self.assertIsInstance(dispatch_board._failed(code, out, err, "x"), dispatch_board.GitHubDown)
            with self.assertRaisesRegex(sync_pr.Refusal, "limit until "):
                sync_pr.read(["gh", "api", "x"])
        self.assertEqual(([], 2), (slept, ran.call_count))

    def test_an_issues_decisions_are_read_through_it_too(self):
        spent = debug(5000, self.reset, "403 Forbidden") + LIMITED
        with mock.patch.object(issue_decisions, "path_which", lambda name: f"/bin/{name}"), \
                mock.patch.object(
                    issue_decisions.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 1, b"", spent.encode())) as ran:
            with self.assertRaisesRegex(issue_decisions.GhFailure, "limit until "):
                issue_decisions.gh("issue", "view", "7")
        self.assertEqual("api", ran.call_args.kwargs["env"]["GH_DEBUG"])
        self.assertEqual(1, len(self.lines()))

    def test_a_deps_night_calls_no_token_bad_and_waits_the_limit_out(self):
        self.assertIn("gh is not signed in", deps_run.preflight(lambda argv: argv[0] == "gh")[0])
        self.spend(100)
        self.assertIn("limit until ", deps_run.preflight(lambda argv: gh_limit.CODE if argv[0] == "gh" else 0)[0])
        tools = mock.MagicMock()
        tools.hold.side_effect = deps_run.Unread("limit until 18:43")
        state = {"deps": {"asked": [], "rerun": [], "seen": {}, "events": []}}
        for _ in range(2 * deps_run.UNREAD_PASSES):
            deps_run.one_pass(state, tools, mock.MagicMock(), False)
        self.assertEqual(deps_run.UNREAD_PASSES - 1, state["deps"]["unread"])

    def test_a_checks_wait_that_slept_out_the_limit_has_not_outlived_its_runs(self):
        oid, by = "a" * 40, self.now - 900
        ours = {"full_name": "o/r"}
        done = {
            "status": "completed",
            "updated_at": "2020-01-01T00:00:00Z",
            "head_repository": ours,
            "repository": ours}
        answers = {"pr": oid, "api": json.dumps({"total_count": 1, "workflow_runs": [done]})}
        with mock.patch.object(dispatch_run, "path_which", lambda name: name), \
                mock.patch.object(dispatch_run, "run_bounded", lambda argv, *_: (0, answers[argv[1]].encode(), b"")):
            self.assertTrue(dispatch_run._runs_over(".", 7, by))
            self.spend(100, self.now - 30)
            self.assertFalse(dispatch_run._runs_over(".", 7, by))

    def test_the_limits_wait_is_one_a_runbook_names(self):
        self.assertEqual(hang_watch.WAIT_HANG_AFTER, hang_watch.limit_for("py -3.14 .claude/scripts/gh_limit.py wait"))


class TheCommand(Logged):
    def test_it_takes_two_words_and_asks_github_nothing(self):
        for argv, code in ((["status"], 0), (["wait"], 0), ([], 2), (["wait", "x"], 2)):
            r = subprocess.run(
                [sys.executable, str(SCRIPTS / "gh_limit.py"), *argv],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env={**os.environ, "PATH": ""})
            self.assertEqual(code, r.returncode, r.stderr)


if __name__ == "__main__":
    unittest.main()
