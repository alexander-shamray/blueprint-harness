"""The payload's `main-red-retry.yml` and the script it starts, run against a simulated GitHub and a simulated clock."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness_sync.tests.test_gate_workflows import (
    WORKFLOWS,
    find_bash,
    job_of,
    jobs_of,
    permissions_of,
    run_block,
    run_step,
    steps_of)

ROOT = Path(__file__).resolve().parents[2]
RETRY = WORKFLOWS / "main-red-retry.yml"
SCRIPT = ROOT / "payload" / ".github" / "main-red" / "retry.sh"
JUDGE = ROOT / "payload" / ".claude" / "scripts" / "gh-checks-rerun.sh"
TEXT = RETRY.read_text(encoding="utf-8")
MINUTE = 60
RED_AT = 1_800_000_000
BOT = {"login": "github-actions[bot]", "type": "Bot"}
FILED = ("The `Compose` workflow ended `failure` on a push to main, at abc123: "
         "https://github.com/o/r/actions/runs/41\n\nrevert first")

# Holds the state in one file: `sleep` moves its clock, `date` reads it, and a rerun ends ten minutes after it starts,
# green once the outage is over.
SIMULATOR = r'''
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path

path = Path(os.environ["STATE"])
state = json.loads(path.read_text(encoding="utf-8"))
tool, args = sys.argv[1], sys.argv[2:]
now = state["now"]


def stamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def save():
    path.write_text(json.dumps(state), encoding="utf-8")


def api_run(run):
    done = run["ends"] <= now
    return {"id": run["id"], "event": run.get("event", "push"), "head_branch": "main",
            "workflow_id": run.get("workflow", 9), "path": ".github/workflows/ci.yml",
            "status": "completed" if done else "in_progress", "conclusion": run["conclusion"] if done else None,
            "run_attempt": run["attempt"], "head_sha": run["sha"], "updated_at": stamp(min(run["ends"], now)),
            "html_url": "https://github.com/o/r/actions/runs/%d" % run["id"]}


def answer(value):
    sys.stdout.buffer.write(json.dumps(value).encode("utf-8"))


if tool == "date":
    print(now, end="")
elif tool == "sleep":
    state["now"] += int(args[0])
    save()
else:
    state["log"].append(args)
    save()
    if any(" ".join(args).startswith(failing) for failing in state["fail"]):
        sys.exit(1)
    comment = args[args.index("--body") + 1] if "--body" in args else None
    if args[:2] == ["issue", "list"]:
        answer([] if state["closed"] and not state["stale"] else state["issues"])
    elif args[:2] == ["issue", "view"]:
        answer({
            "body": state["body_of"].get(args[2], state["body"]),
            "state": "CLOSED" if state["closed"] or state["stale"] else "OPEN",
            "stateReason": state["reason"]})
    elif args[:2] == ["issue", "comment"]:
        state["comments"].append({"user": state["bot"], "created_at": stamp(now), "body": comment})
        save()
    elif args[:2] == ["issue", "edit"]:
        state["labels"].append(args[3:])
        save()
    elif args[:2] == ["issue", "close"]:
        state["closed"] = args[args.index("--comment") + 1]
        save()
    elif args[:2] == ["run", "rerun"]:
        run = next(run for run in state["runs"] if str(run["id"]) == args[2])
        state["reruns"].append([run["id"], now, args[3:]])
        run["attempt"] += 1
        run["ends"] = now + 600
        run["conclusion"] = "success" if now >= state["outage_ends"] else "failure"
        save()
    elif args[0] == "api" and "/contents/.harness/config.json?ref=main" in args[1]:
        answer({"content": state["config"]})
    elif args[0] == "api" and "/contents/.github/workflows/ci.yml?ref=" in args[1]:
        sys.stdout.buffer.write(state["workflow_at"][args[1].split("?ref=")[1]].encode("utf-8"))
    elif args[0] == "api" and "/jobs" in args[1]:
        run = args[1].split("/runs/")[1].split("/")[0]
        # GitHub lists the latest attempt's jobs unless every attempt's are asked for.
        earlier = state["earlier_jobs"].get(run, []) if "filter=all" in args[1] else []
        answer({"jobs": earlier + state["jobs_of"].get(run, state["jobs"])})
    elif args[0] == "api" and "/compare/" in args[1]:
        answer({"status": state["compare"]})
    elif args[0] == "api" and "/comments" in args[1]:
        answer(state["comments"])
    elif args[0] == "api" and "/workflows/9/runs?branch=main&" in args[1]:
        asked = dict(part.split("=") for part in args[1].split("?")[1].split("&"))
        answer({"workflow_runs": [api_run(run) for run in state["runs"]
                                  if asked.get("event") in (None, run.get("event", "push"))
                                  and asked.get("head_sha") in (None, run["sha"])
                                  and ("status" not in asked or run["ends"] <= now)
                                  and (asked.get("status") != "success" or run["conclusion"] == "success")]})
    elif args[0] == "api":
        answer(next(api_run(run) for run in state["runs"] if args[1].endswith("/runs/%d" % run["id"])))
    else:
        sys.exit("unexpected gh %s" % args)
'''
# `gh --jq` is the real jq over the simulator's answer, so each filter is run as written.
GH = r'''#!/usr/bin/env bash
set -o pipefail
filter=''
# The first call STALLED names is done and never answers.
if [ -n "${STALLED:-}" ] && [[ "$*" == "$STALLED"* ]] && [ ! -e "$STUBS/stalled" ]; then
  : > "$STUBS/stalled"
  "$PY" "$SIM" gh "$@" > /dev/null
  exec tail -f /dev/null
fi
args=("$@")
while [ $# -gt 0 ]; do [ "$1" != --jq ] || filter=$2; shift; done
if [ -n "$filter" ]; then "$PY" "$SIM" gh "${args[@]}" | jq -r "$filter" | tr -d '\r'
else "$PY" "$SIM" gh "${args[@]}"; fi
'''


def run(
    id_: int = 41,
    conclusion: str = "failure",
    attempt: int = 2,
    sha: str = "abc123",
    ends: int = RED_AT,
    **more
) -> dict:
    return {"id": id_, "conclusion": conclusion, "attempt": attempt, "sha": sha, "ends": ends, **more}


def issue(
    number: int = 7,
    title: str = "main is red: Compose",
    login: str = "app/github-actions",
    bot: bool = True
) -> dict:
    return {"number": number, "title": title, "author": {"login": login, "is_bot": bot}}


class Simulated(unittest.TestCase):
    """The outage never ends and the clock stands at the red attempt's end, unless a case says otherwise."""

    def start(self, *args: str, state: dict | None = None, stalled: str = "", **changes) -> dict:
        """The state `retry.sh` left, its exit in `exit` and its output in `out`; a state it left may be passed in. The
        first call that opens as `stalled` is done and never answers, under a bound a test can wait out."""
        bash = find_bash()
        self.assertIsNotNone(bash, "bash is what the step runs under")
        state = {
            "now": RED_AT,
            "outage_ends": 10 ** 12,
            "issues": [issue()],
            "body": FILED,
            "body_of": {},
            "comments": [],
            "runs": [run()],
            "closed": "",
            "reason": "",
            "stale": False,
            "fail": [],
            "bot": BOT,
            "labels": [],
            "jobs_of": {},
            "earlier_jobs": {},
            "compare": "ahead",
            "workflow_at": {},
            "config": base64.encodebytes(json.dumps({"runner_steps": ["Pull the *"]}).encode()).decode(),
            "jobs": [
                {"name": "build", "conclusion": "success", "steps": []},
                {
                    "name": "smoke (published images)",
                    "conclusion": "failure",
                    "steps": [
                        {"name": "Checkout", "conclusion": "success"},
                        {"name": "Pull the images", "conclusion": "failure"}]}],
            **(state or {}),
            **changes,
            "log": [],
            "reruns": []}
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "sim.py").write_text(SIMULATOR, encoding="utf-8")
            (home / "state.json").write_text(json.dumps(state), encoding="utf-8")
            stubs = {tool: f'#!/usr/bin/env bash\n"$PY" "$SIM" {tool} "$@"\n' for tool in ("date", "sleep")}
            stubs["gh"] = GH
            for name, text in stubs.items():
                (home / name).write_text(text, encoding="utf-8", newline="\n")
                (home / name).chmod(0o755)
            script = SCRIPT
            if stalled:
                script = home / "retry.sh"
                script.write_text(
                    SCRIPT.read_text(encoding="utf-8").replace("timeout -v 60 ", "timeout -v 10 "),
                    encoding="utf-8",
                    newline="\n")
            env = {
                **os.environ,
                "STUBS": home.as_posix(),
                "GH_REPO": "o/r",
                "STALLED": stalled,
                "PY": Path(sys.executable).as_posix(),
                "SIM": (home / "sim.py").as_posix(),
                "STATE": (home / "state.json").as_posix()}
            # The stubs go first inside bash: Git for Windows' launcher puts its own `date` and `sleep` ahead of PATH.
            launch = 'PATH="$(cd "$STUBS" && pwd):$PATH" exec bash "$0" "$@"'
            done = subprocess.run(
                [bash, "-c", launch, script.as_posix(), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                stdin=subprocess.DEVNULL,
                timeout=600)
            left = json.loads((home / "state.json").read_text(encoding="utf-8"))
        return {**left, "exit": done.returncode, "out": done.stdout + done.stderr}

    def spent(self, **first) -> dict:
        """The state three red tries leave, by one look when each is due and one after the last ended."""
        state = {"now": RED_AT, **first}
        for minutes in (15, 30, 60, 0):
            ended = state["runs"][0]["ends"] if "runs" in state else RED_AT
            state = self.start(state=state, now=ended + minutes * MINUTE)
        self.assertIn("No try left:", self.written(state)[-1])
        return state

    def written(self, state: dict) -> list[str]:
        return [comment["body"] for comment in state["comments"]]

    def assert_nothing_done(self, state: dict, code: int = 0) -> None:
        self.assertEqual(code, state["exit"], state["out"])
        self.assertEqual([], state["reruns"])
        self.assertEqual("", state["closed"])
        self.assertFalse([call for call in state["log"] if call[:2] == ["issue", "comment"]], state["out"])


class TheBackOffAndTheBound(Simulated):
    def test_a_red_that_stays_is_rerun_three_times_at_15_30_and_60_minutes_and_is_then_the_owners(self) -> None:
        left = self.start("--wait")
        self.assertEqual(0, left["exit"], left["out"])
        ended = RED_AT
        for (run_id, at, flags), minutes in zip(left["reruns"], (15, 30, 60), strict=True):
            self.assertEqual((41, ["--failed"]), (run_id, flags), "the failed jobs alone, on the run's own commit")
            self.assertGreaterEqual(at - ended, minutes * MINUTE)
            self.assertLess(at - ended, (minutes + 10) * MINUTE)
            ended = at + 10 * MINUTE
        written = self.written(left)
        self.assertEqual(
            ["Try 1 of 3:", "Try 2 of 3:", "Try 3 of 3:", "No try left:"],
            [re.match(r"[^:]+:", body).group() for body in written])
        self.assertIn("the close are the owner's", written[-1])
        self.assertEqual("", left["closed"], "a red is never closed")

        # However long the issue stays open, no later start finds a try the issue's own comments have spent.
        later = self.start("--wait", state=left, now=left["now"] + 30 * 24 * 60 * MINUTE)
        self.assert_nothing_done(later)

    def test_each_wait_holds_to_the_minute(self) -> None:
        state = None
        ended = RED_AT
        for number, minutes in enumerate((15, 30, 60), 1):
            with self.subTest(number=number):
                early = self.start(state=state, now=ended + minutes * MINUTE - 1)
                self.assert_nothing_done(early)
                state = self.start(state=state, now=ended + minutes * MINUTE)
                self.assertEqual(1, len(state["reruns"]), state["out"])
                self.assertIn(f"Try {number} of 3:", self.written(state)[-1])
                ended = state["runs"][0]["ends"]

    def test_the_bound_is_the_issues_so_a_newer_red_push_gets_no_tries_of_its_own(self) -> None:
        spent = self.spent()
        left = self.start(
            state=spent,
            now=spent["now"] + 600 * MINUTE,
            runs=[run(50, sha="def456", ends=spent["now"]), run()])
        self.assert_nothing_done(left)

    def test_a_refused_rerun_counts_and_spaces_the_next(self) -> None:
        first = self.start(now=RED_AT + 15 * MINUTE, fail=["run rerun"])
        self.assertEqual(0, first["exit"], first["out"])
        self.assertIn("GitHub refused that rerun", self.written(first)[-1])
        self.assert_nothing_done(self.start(state=first, now=RED_AT + 44 * MINUTE, fail=[]))
        second = self.start(state=first, now=RED_AT + 45 * MINUTE, fail=[])
        self.assertIn("Try 2 of 3:", self.written(second)[-1])


class WhatIsDue(Simulated):
    """`--due`, by which a caller learns that a look would start a try, with nothing written or rerun."""

    def due(self, state: dict) -> list[str]:
        left = self.start("--due", state=state)
        self.assertEqual(0, left["exit"], left["out"])
        self.assertEqual([], left["reruns"])
        for kept, empty in (("comments", []), ("labels", []), ("closed", "")):
            self.assertEqual(state.get(kept, empty), left[kept])
        self.assertFalse([call for call in left["log"] if call[:2] not in (["issue", "list"], ["issue", "view"])
                          and call[0] != "api"])
        return [line for line in left["out"].splitlines() if line.startswith("due: ")]

    def test_each_try_is_due_to_the_minute_and_has_a_name_of_its_own(self) -> None:
        state = {"now": RED_AT, "runs": [run()]}
        for number, minutes in enumerate((15, 30, 60), 1):
            attempt, at = state["runs"][0]["attempt"], state["runs"][0]["ends"] + minutes * MINUTE
            self.assertEqual([], self.due({**state, "now": at - 1}))
            self.assertEqual(
                [f"due: #7 try {number} of 3 after attempt {attempt} of run 41"],
                self.due({**state, "now": at}))
            state = self.start(state=state, now=at)
            self.assertEqual(number, state["runs"][0]["attempt"] - 2, state["out"])

    def test_a_spent_bound_a_closed_issue_and_a_green_run_have_none(self) -> None:
        late = RED_AT + 600 * MINUTE
        self.assertEqual([], self.due({**self.spent(), "now": late * 2}))
        self.assertEqual([], self.due({"now": late, "stale": True}))
        self.assertEqual([], self.due({"now": late, "runs": [run(conclusion="success")]}))

    def test_a_look_that_would_first_label_the_issue_writes_no_label(self) -> None:
        green = {"name": "smoke (published images)", "conclusion": "success", "steps": []}
        state = {
            "now": RED_AT + 15 * MINUTE,
            "runs": [run(event="schedule"), run(40, "success", event="push")],
            "jobs_of": {"40": [green]}}
        self.assertEqual(["due: #7 try 1 of 3 after attempt 2 of run 41"], self.due(state))
        self.assertTrue(self.start(state=state)["labels"], "the look itself labels it")

    def test_a_failed_read_is_red(self) -> None:
        self.assert_nothing_done(self.start("--due", now=RED_AT + 15 * MINUTE, fail=["issue view"]), code=1)


class AGreenTryCloses(Simulated):
    def test_an_outage_that_ends_is_closed_on_its_cause_with_every_try_written(self) -> None:
        left = self.start("--wait", outage_ends=RED_AT + 40 * MINUTE)
        self.assertEqual(0, left["exit"], left["out"])
        self.assertEqual(2, len(left["reruns"]))
        self.assertEqual(["Try 1 of 3:", "Try 2 of 3:"], [body[:11] for body in self.written(left)])
        self.assertIn("- `smoke (published images)` (failure): `Pull the images`", self.written(left)[0])
        self.assertNotIn("`build`", self.written(left)[0])
        cause = [line for line in left["closed"].splitlines() if line.startswith("Cause: ")]
        self.assertEqual(1, len(cause), left["closed"])
        for part in (
            "outage",
            "`smoke (published images)` (failure): `Pull the images`",
            "abc123",
            "attempt 4",
            "https://github.com/o/r/actions/runs/41"
        ):
            self.assertIn(part, cause[0])

    def test_a_green_that_no_try_made_closes_nothing(self) -> None:
        # A push can skip the red job, and a person's rerun is the person's to close.
        self.assert_nothing_done(self.start(runs=[run(conclusion="success")]))
        tried = self.start(now=RED_AT + 15 * MINUTE)
        pushed = [run(50, "success", 1, "def456", tried["now"] + 5 * MINUTE), *tried["runs"]]
        self.assert_nothing_done(self.start("--wait", state=tried, now=tried["now"] + 30 * MINUTE, runs=pushed))

    def test_a_try_still_running_beside_a_newer_green_push_is_waited_for(self) -> None:
        tried = self.start(now=RED_AT + 15 * MINUTE, outage_ends=RED_AT)
        pushed = [run(50, "success", 1, "def456", tried["now"]), *tried["runs"]]
        self.assert_nothing_done(self.start(state=tried, runs=pushed))
        self.assertIn("until attempt 3 passed", self.start("--wait", state=tried, runs=pushed)["closed"])

    def test_a_persons_green_rerun_after_a_try_closes_nothing(self) -> None:
        spent = self.spent()
        rerun = [run(conclusion="success", attempt=6, ends=spent["now"])]
        self.assert_nothing_done(self.start(state=spent, runs=rerun))
        # A refused try started no attempt, so the next one, which it would have been, is a person's.
        refused = self.start(now=RED_AT + 15 * MINUTE, fail=["run rerun"])
        rerun = [run(conclusion="success", attempt=3, ends=refused["now"])]
        self.assert_nothing_done(self.start(state=refused, fail=[], runs=rerun))

    def test_a_green_try_closes_beside_a_newer_green_push(self) -> None:
        tried = self.start(now=RED_AT + 15 * MINUTE, outage_ends=RED_AT)
        pushed = [run(50, "success", 1, "def456", tried["now"] + 5 * MINUTE), *tried["runs"]]
        left = self.start(state=tried, now=tried["now"] + 30 * MINUTE, runs=pushed)
        self.assertIn("red at abc123 until attempt 3 passed", left["closed"])

    def test_an_issue_the_retry_closed_and_a_person_reopened_is_not_closed_again(self) -> None:
        tried = self.start(now=RED_AT + 15 * MINUTE, outage_ends=RED_AT)
        closed = self.start(state=tried, now=tried["now"] + 30 * MINUTE)
        self.assertTrue(closed["closed"])
        said = {"user": BOT, "created_at": "2026-12-15T00:00:00Z", "body": closed["closed"]}
        again = {"now": tried["now"] + 60 * MINUTE, "comments": [*tried["comments"], said]}
        self.assert_nothing_done(self.start(state=tried, reason="REOPENED", **again))
        # The comment without a reopen is a close that failed behind it, so it is made again.
        self.assertTrue(self.start(state=tried, **again)["closed"])

    def green_try(self, *others: dict, comments: tuple = ()) -> dict:
        """The state after a look that finds the one try green, beside the runs and comments given."""
        tried = self.start(now=RED_AT + 15 * MINUTE, outage_ends=RED_AT)
        written = [{"user": BOT, "created_at": "2026-12-15T00:00:00Z", "body": body} for body in comments]
        return self.start(
            state=tried,
            now=tried["now"] + 30 * MINUTE,
            runs=[*tried["runs"], *others],
            comments=[*tried["comments"], *written])

    def test_a_red_again_of_a_run_no_push_started_leaves_the_close_to_the_owner(self) -> None:
        nightly = run(60, attempt=1, event="schedule")
        green = run(61, "success", 1, event="schedule", ends=RED_AT + MINUTE)
        again = "Red again at abc123 on attempt 1: https://github.com/o/r/actions/runs/60"
        left = self.green_try(green, nightly, comments=(again,))
        self.assertEqual("", left["closed"], left["out"])
        self.assertTrue(self.written(left)[-1].startswith("Left open: "), left["out"])
        self.assertIn("run 60, a `schedule` run", self.written(left)[-1])
        later = self.start(state=left)
        self.assertEqual(len(left["comments"]), len(later["comments"]), "said once")
        self.assertEqual("", later["closed"])

    def test_a_red_scheduled_or_dispatched_run_leaves_the_close_to_the_owner(self) -> None:
        for event in ("schedule", "workflow_dispatch"):
            with self.subTest(event=event):
                left = self.green_try(run(60, event=event))
                self.assertEqual("", left["closed"], left["out"])
                self.assertIn(f"the newest completed `{event}` run", self.written(left)[-1])

    def test_green_other_runs_and_a_push_runs_red_again_still_close(self) -> None:
        again = "Red again at abc123 on attempt 2: https://github.com/o/r/actions/runs/41"
        left = self.green_try(run(60, "success", event="schedule"), comments=(again,))
        self.assertIn("Cause: ", left["closed"], left["out"])


class AGreenTryOfALaterRun(Simulated):
    """The one try reran run 50, a newer push's or schedule's, and the issue's own run is 41."""
    PULLED = {"name": "Pull the images", "conclusion": "success"}
    GREEN = [{"name": "smoke (published images)", "conclusion": "success", "steps": [PULLED]}]
    DUE = RED_AT + 15 * MINUTE

    def after(self, *newer: dict, jobs: dict | None = None, event: str = "push", again: str = "50", **changes) -> dict:
        tried = self.start(
            now=self.DUE,
            outage_ends=RED_AT,
            runs=[run(50, sha="def456", event=event), run(event=event)],
            jobs=TheRunnersRed.PULL)
        self.assertEqual(50, tried["reruns"][0][0], tried["out"])
        said = {
            "user": BOT,
            "created_at": "2026-12-15T00:00:00Z",
            "body": f"Red again at def456 on attempt 2: https://github.com/o/r/actions/runs/{again}"}
        return self.start(
            state=tried,
            now=self.DUE + 30 * MINUTE,
            runs=[*newer, *tried["runs"]],
            comments=[*tried["comments"], said],
            jobs_of={"50": self.GREEN, **(jobs or {})},
            **changes)

    def assert_left(self, left: dict, *named: str) -> None:
        self.assertEqual("", left["closed"], left["out"])
        said = self.written(left)[-1]
        self.assertTrue(said.startswith("Left open: "), left["out"])
        for part in named:
            self.assertIn(part, said)
        later = self.start(state=left)
        self.assertEqual((0, len(left["comments"]), ""), (later["exit"], len(later["comments"]), later["closed"]))

    def test_it_closes_where_it_did_what_the_issues_own_run_left_undone(self) -> None:
        for event in ("push", "schedule"):
            with self.subTest(event):
                left = self.after(event=event)
                for part in ("runs/41 at abc123", f"newer {event} run", "red at def456 until attempt 3 passed"):
                    self.assertIn(part, left["closed"], left["out"])

    def test_it_leaves_an_issue_whose_own_red_job_it_did_not_run(self) -> None:
        skipped = [{**self.GREEN[0], "conclusion": "skipped", "steps": []}]
        self.assert_left(self.after(jobs={"50": skipped}), "runs/50", "of this issue, 41, so the close")

    def test_it_leaves_an_issue_whose_own_red_was_a_failed_test(self) -> None:
        self.assert_left(self.after(jobs={"41": TheRunnersRed.TEST}), " 41,")

    def test_a_later_red_again_needs_a_green_after_it(self) -> None:
        red = run(60, sha="fed789", ends=self.DUE)
        stray = run(70, "success", 1, "fff000", self.DUE)
        # The newest run answers for the later red where it did its job, and not where it skipped it.
        self.assertIn("runs/60 at fed789", self.after(stray, red, again="60", jobs={"70": self.GREEN})["closed"])
        skipped = [{**self.GREEN[0], "conclusion": "skipped", "steps": []}]
        self.assert_left(
            self.after(stray, red, again="60", jobs={"70": skipped}),
            "of this issue, 41, 60, so the close")

    def test_another_issue_that_waits_does_not_keep_this_one_from_being_left(self) -> None:
        going = run(80, sha="aaa111", ends=RED_AT + 600 * MINUTE, event="schedule")
        self.assert_left(
            self.after(
                going,
                jobs={"41": TheRunnersRed.TEST},
                issues=[issue(6), issue()],
                body_of={"6": FILED.replace("runs/41", "runs/80")}),
            "of this issue, 41, so the close")

    def test_a_run_still_going_between_is_waited_for(self) -> None:
        left = self.after(run(70, "success", 1, "fff000", self.DUE), run(60, sha="fed789", ends=RED_AT + 600 * MINUTE))
        self.assertEqual("", left["closed"], left["out"])
        self.assertFalse([body for body in self.written(left) if body.startswith("Left open: ")])


class TheRunnersRed:
    """A job red at a step the target names, and one red at a step of its own."""
    PULL = [{
        "name": "smoke (published images)",
        "conclusion": "failure",
        "steps": [{"name": "Pull the images", "conclusion": "failure"}]}]
    TEST = [{
        "name": "smoke (published images)",
        "conclusion": "failure",
        "steps": [{"name": "Run the suite", "conclusion": "failure"}]}]


class ANewerGreenPushRunCloses(Simulated):
    """The issue's push run, 41, is red at a pull the target names, and run 50 is a newer push's, green in every job."""
    PULL = {
        "name": "smoke (published images)",
        "conclusion": "cancelled",
        "steps": [
            {"name": "Pull the images", "conclusion": "cancelled"},
            {"name": "Run the suite", "conclusion": "skipped"}]}
    TEST = {
        "name": "unit",
        "conclusion": "failure",
        "steps": [{"name": "Set up job", "conclusion": "success"}, {"name": "Run the suite", "conclusion": "failure"}]}
    GREEN = [{
        "name": name,
        "conclusion": "success",
        "steps": [
            {"name": step, "conclusion": "success"} for step in ("Set up job", "Pull the images", "Run the suite")]}
        for name in ("smoke (published images)", "unit")]
    FILING = {"name": "main-red", "conclusion": "skipped", "steps": []}
    AGAIN = "Red again at bbb222 on attempt 2: https://github.com/o/r/actions/runs/45"

    def look(self, red=None, green=None, runs=(), jobs=None, comments=(), **more) -> dict:
        written = [{"user": BOT, "created_at": "2027-01-15T08:00:01Z", "body": body} for body in comments]
        return self.start(
            runs=[run(50, "success", 1, "def456"), *runs, run()],
            comments=written,
            jobs_of={"41": red or [self.PULL], "50": green or [*self.GREEN, self.FILING], **(jobs or {})},
            **more)

    def test_a_cancelled_fetch_followed_by_a_green_push_run_is_closed_with_its_cause(self) -> None:
        left = self.look()
        self.assertEqual((0, []), (left["exit"], left["reruns"]), left["out"])
        self.assertTrue(left["closed"].startswith("Cause: "), left["out"])
        for part in (
            "`smoke (published images)` (cancelled) at `Pull the images`",
            "abc123",
            "def456",
            "https://github.com/o/r/actions/runs/41",
            "https://github.com/o/r/actions/runs/50"
        ):
            self.assertIn(part, left["closed"].splitlines()[0])
        self.assertTrue(left["closed"].endswith("Commented by .github/main-red/retry.sh."))

    def test_a_failed_test_followed_by_a_green_run_is_a_persons(self) -> None:
        for name, more in {
            "alone": {"red": [self.TEST]},
            "beside a cancelled pull": {"red": [self.PULL, self.TEST]},
            "in an earlier attempt": {"earlier_jobs": {"41": [self.TEST]}},
            "in a red push run between": {"runs": [run(45, sha="bbb222")], "jobs": {"45": [self.TEST]}},
            "in a run the issue names, green since": {
                "runs": [run(45, "success", 3, "bbb222")],
                "comments": [self.AGAIN],
                "earlier_jobs": {"45": [self.TEST]},
                "jobs": {"45": self.GREEN}}
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.look(**more))

    def test_every_red_push_run_between_is_judged_and_named(self) -> None:
        left = self.look(runs=[run(45, sha="bbb222")], jobs={"45": [self.PULL]}, comments=[self.AGAIN])
        self.assertIn("runs/41", left["closed"], left["out"])
        self.assertIn("runs/45", left["closed"])

    def test_a_green_that_does_not_answer_for_the_red_closes_nothing(self) -> None:
        skipped = [{**self.GREEN[0], "conclusion": "skipped"}, self.GREEN[1]]
        for name, more in {
            "the red job skipped": {"green": skipped},
            "the red job gone": {"green": self.GREEN[1:]},
            "another job red": {"green": [*self.GREEN, {**self.TEST, "name": "lint"}]},
            "a commit without the red one's": {"compare": "diverged"},
            "an older commit": {"compare": "behind"},
            "a red nightly beside it": {"runs": [run(49, event="schedule")]},
            "another workflow's red on the issue": {
                "runs": [run(45, sha="bbb222", workflow=8)],
                "comments": [self.AGAIN],
                "jobs": {"45": [self.PULL]}},
            "one it closed so before and a person reopened": {
                "reason": "REOPENED",
                "comments": ["Cause: x\n\nCommented by .github/main-red/retry.sh."]},
            "one a green try closed before and a person reopened": {
                "reason": "REOPENED",
                "comments": ["The failed jobs passed on the same commit after 1 of 3 tries: x\n\n"
                             "Commented by .github/main-red/retry.sh."]}
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.look(**more))

    def publish(self, conclusion: str, **steps: str | None) -> dict:
        """A job that publishes an image where its filter says so, each step ended as given and the others in success."""
        names = {
            "setup": "Set up job",
            "scan": "Scan",
            "pull": "Pull the base",
            "push": "Push the image",
            "logs": "Keep the logs"}
        return {
            "name": "publish",
            "conclusion": conclusion,
            "steps": [
                {"name": name, "conclusion": steps.get(key, "success")} for key, name in names.items()]}

    def test_a_green_job_that_skipped_what_the_red_one_left_undone_closes_nothing(self) -> None:
        red = self.publish("failure", pull="failure", push="skipped")
        lost = self.publish("failure", pull=None, push=None, logs=None)
        no_setup = {**red, "steps": [{"name": "Set up job", "conclusion": "failure"}]}
        no_push = self.publish("success", push="skipped")
        renamed = self.publish("success")
        renamed["steps"][3] = {"name": "Push the images", "conclusion": "success"}
        for name, jobs in {
            "the step never reached": ([red], no_push),
            "the red step": ([red], self.publish("success", pull="skipped")),
            "a step of another name": ([red], renamed),
            "a step the lost runner left": ([lost], no_push),
            "a job red before its steps": ([no_setup], no_push),
            "a job no runner took": ([{**red, "steps": []}], no_push),
            "beside a red job done over": ([self.PULL, red], no_push)
        }.items():
            with self.subTest(name):
                left = self.look(red=jobs[0], green=[*self.GREEN, jobs[1], self.FILING])
                self.assert_nothing_done(left)
                self.assertIn("`publish` of run 41", left["out"])

    def test_a_green_job_that_did_what_the_red_one_left_undone_closes(self) -> None:
        red = self.publish("failure", scan="skipped", pull="failure", push="skipped")
        for name, jobs in {
            "every step": (red, self.publish("success")),
            "but one the red job skipped before": (red, self.publish("success", scan="skipped")),
            "but one the red job did after": (red, self.publish("success", logs="skipped")),
            "of a job no runner took": ({**red, "steps": []}, self.publish("success"))
        }.items():
            with self.subTest(name):
                left = self.look(red=[jobs[0]], green=[jobs[1], self.FILING])
                self.assertIn("Cause: ", left["closed"], left["out"])

    def test_an_earlier_attempts_red_job_is_held_to_its_own_steps(self) -> None:
        red = self.publish("failure", pull="failure", push="skipped")
        left = self.look(
            red=[self.PULL],
            earlier_jobs={"41": [red]},
            green=[*self.GREEN, self.publish("success", push="skipped")])
        self.assert_nothing_done(left)

    # The forms the targets' workflows write a job in: a need alone, in a flow list and in a block list, a folded name, a
    # matrix with a name and with none, a called workflow, and a condition that runs whatever its needs ended on.
    WORKFLOW = """\
name: CI
on:
  push:
env:
  needs: nothing
jobs:
  # The pull is here.
  smoke:
    name: smoke (published images)
    steps:
      - name: Pull the images
        run: |
          needs: unit
  unit:
    steps: []
  gate:
    needs: [smoke, "unit"]  # both
    if: ${{ needs.unit.result == 'success' }}
  publish:
    needs:
      - gate
    strategy: {matrix: {image: [a, b]}}
  sign:
    name: >-
      sign (${{ matrix.os }}${{
      matrix.slice && format(', slice {0}', matrix.slice) || '' }})
    needs: publish
    if: always() && needs.publish.result == 'success'
  preview:
    name: 'preview (${{ matrix.image }})'
    needs: gate
    if: github.ref != 'refs/heads/main'
  deploy:
    needs: gate
    uses: ./.github/workflows/deploy.yml
  lint:
    needs: unit
    if: needs.unit.outputs.lint != 'false'
  check:
    name: check / ${{ matrix.os }}
    needs: gate
  pack:
    needs: smoke
    if: ${{ !failure() && !cancelled() }}
  main-red:
    needs: [smoke, unit, gate]
    if: always() && github.run_attempt != '1'
"""

    def job(self, name: str, conclusion: str = "skipped") -> dict:
        return {"name": name, "conclusion": conclusion, "steps": []}

    def cut(
        self,
        red: tuple = (),
        green: tuple = (),
        before: tuple | None = (),
        older: tuple = (),
        unit: str = "success",
        **more
    ) -> dict:
        """The pull is red in run 41, `red` is skipped there, and the newer run 50 and the earlier green runs 30, none
        where None, and 29 list `green`, `before` and `older`, a name alone being skipped."""
        def rows(names: tuple) -> list[dict]:
            return [self.job(name) if isinstance(name, str) else self.job(*name) for name in names]

        return self.look(
            red=[self.PULL, self.job("unit", unit), *rows(red)],
            green=[*self.GREEN, *rows(green)],
            runs=[] if before is None else [run(n, "success", 1, "aaa111") for n in (30, 29)],
            jobs={"30": [*self.GREEN, *rows(before or ())], "29": [*self.GREEN, *rows(older)]},
            workflow_at={"abc123": self.WORKFLOW},
            **more)

    def test_a_job_the_red_run_cut_off_and_the_green_one_did_not_do_closes_nothing(self) -> None:
        did, long = "success", "publish (b, src/Services/Notifications/Notifications.Wor..."
        for name, held, case in (
            ("a job behind the red one", "gate", {"red": ("gate",), "green": ("gate",), "before": (("gate", did),)}),
            (
                "a matrix two jobs behind it, skipped whole",
                "publish",
                {
                    "red": ("gate", "publish"),
                    "green": (("gate", did), "publish"),
                    "before": (("gate", did), ("publish (a)", did), (long, did))}),
            (
                "one whose condition asks what its need ended on",
                "sign",
                {
                    "red": ("sign (${{ matrix.os }}${{ matrix.slice }})",),
                    "green": ("sign (${{ matrix.os }}${{ matrix.slice }})",),
                    "before": (("sign (linux, slice 1)", did),)}),
            (
                "one whose condition asks for no failure",
                "pack",
                {
                    "red": ("pack",),
                    "green": ("pack",),
                    "before": (("pack", did),)}),
            (
                "a called workflow",
                "deploy",
                {
                    "red": ("deploy",),
                    "green": ("deploy",),
                    "before": (("deploy / roll out", did),)}),
            (
                "a job of a called workflow",
                "deploy / roll out",
                {
                    "red": ("deploy",),
                    "green": (("deploy / plan", did), "deploy / roll out"),
                    "before": (("deploy / plan", did), ("deploy / roll out", did))}),
            (
                "a matrix of a called workflow, skipped whole",
                "deploy / roll out",
                {
                    "red": ("deploy",),
                    "green": (("deploy / plan", did), "deploy / roll out"),
                    "before": (("deploy / plan", did), "deploy / roll out"),
                    "older": (("deploy / roll out (a)", did),)}),
            (
                "a named matrix of a called workflow, skipped whole",
                "deploy / push (${{ matrix.os }})",
                {
                    "red": ("deploy",),
                    "green": (("deploy / plan", did), "deploy / push (${{ matrix.os }})"),
                    "before": (("deploy / plan", did), "deploy / push (${{ matrix.os }})"),
                    "older": (("deploy / push (linux)", did),)}),
            (
                "a matrix whose own name holds a slash",
                "check",
                {
                    "red": ("check / ${{ matrix.os }}",),
                    "green": ("check / ${{ matrix.os }}",),
                    "before": ("check / ${{ matrix.os }}",),
                    "older": (("check / linux", did),)}),
            ("a job the newer run has not", "gate", {"red": ("gate",), "before": (("gate", did),)}),
            ("a job no earlier green run lists", "gate", {"red": ("gate",), "green": ("gate",)}),
            ("a job with no earlier green run at all", "gate", {"red": ("gate",), "green": ("gate",), "before": None}),
            (
                "beside a job skipped on every push",
                "publish",
                {
                    "red": ("preview (${{ matrix.image }})", "publish"),
                    "green": ("preview (${{ matrix.image }})", "publish"),
                    "before": ("preview (${{ matrix.image }})", ("publish (a)", did))}),
        ):
            with self.subTest(name):
                left = self.cut(**case)
                self.assert_nothing_done(left)
                self.assertIn(f"run 41 cut off `{held}`, and run 50 did not do it", left["out"])

    def test_a_job_the_red_run_cut_off_and_the_green_one_did_closes(self) -> None:
        left = self.cut(
            red=("gate", "publish", "deploy"),
            before=None,
            green=(
                ("gate", "success"),
                ("publish (a)", "success"),
                ("publish (b)", "success"),
                ("deploy / roll out", "success")))
        self.assertIn("Cause: ", left["closed"], left["out"])

    def test_a_job_its_own_condition_skipped_holds_nothing(self) -> None:
        preview = "preview (${{ matrix.image }})"
        for name, case in {
            "on every push, behind the red job": {"red": (preview,), "green": (preview,), "before": (preview,)},
            "on every push, beside a job of the same called workflow": {
                "red": ("deploy",),
                "green": (("deploy / plan", "success"), "deploy / ${{ matrix.os }}"),
                "before": (("deploy / plan", "success"), "deploy / ${{ matrix.os }}")},
            "behind no red job, though an earlier push ran it": {
                "red": ("lint",),
                "green": ("lint",),
                "before": (("lint", "success"),)},
            "whatever its needs ended on, as a filing job is": {
                "red": ("main-red",),
                "green": ("main-red",),
                "before": (("main-red", "success"),)}}.items():
            with self.subTest(name):
                left = self.cut(**case)
                self.assertIn("Cause: ", left["closed"], left["out"])

    def test_each_red_push_run_is_held_to_the_jobs_it_cut_off_itself(self) -> None:
        lost = {**self.PULL, "name": "unit", "steps": []}
        runs = [run(45, sha="bbb222"), run(30, "success", 1, "aaa111")]
        lint = [self.job("lint")]
        left = self.look(
            red=[self.PULL, self.job("unit", "success"), *lint],
            green=[*self.GREEN, *lint],
            runs=runs,
            jobs={"45": [lost, *lint], "30": [*self.GREEN, self.job("lint", "success")]},
            workflow_at={"abc123": self.WORKFLOW, "bbb222": self.WORKFLOW})
        self.assert_nothing_done(left)
        self.assertIn("run 45 cut off `lint`", left["out"])

    def test_an_unread_workflow_file_or_earlier_run_closes_nothing_and_is_red(self) -> None:
        case = {"red": ("gate",), "green": ("gate",), "before": ("gate",)}
        for name, more in {
            "the file": {"fail": ["api repos/o/r/contents/.github/workflows"]},
            "the earlier run": {"fail": ["api repos/o/r/actions/runs/30/jobs"]},
            "the list of earlier runs": {
                "fail": ["api repos/o/r/actions/workflows/9/runs?branch=main&event=push&status=success"]}
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.cut(**case, **more), code=1)
        self.assertIn("Cause: ", self.cut(**case)["closed"])

    def test_a_scheduled_runs_issue_is_not_closed_by_another_run(self) -> None:
        nightly = [run(50, "success", 1, "def456", event="schedule"), run(event="schedule")]
        self.assert_nothing_done(self.start(runs=nightly, jobs_of={"41": [self.PULL], "50": self.GREEN}))

    def test_a_push_run_still_going_between_is_waited_for(self) -> None:
        self.assert_nothing_done(self.look(runs=[run(45, sha="bbb222", ends=RED_AT + 60)]))

    def test_the_tries_do_not_stand_in_the_way(self) -> None:
        spent = self.spent()
        left = self.start(
            state=spent,
            runs=[run(50, "success", 1, "def456", spent["now"]), *spent["runs"]],
            jobs_of={"50": [*self.GREEN, {**self.GREEN[0], "name": "build"}]})
        self.assertIn("Cause: ", left["closed"], left["out"])

    def test_a_failed_read_closes_nothing_and_is_red(self) -> None:
        for failing in (
            "api repos/o/r/compare",
            "api repos/o/r/actions/runs/50/jobs",
            "api repos/o/r/contents",
            "api repos/o/r/actions/runs/41/jobs"
        ):
            with self.subTest(failing):
                self.assert_nothing_done(self.look(fail=[failing]), code=1)


class ARunNoPushStarted(Simulated):
    """The issue's own run, 41, is scheduled or dispatched, and the default jobs are red at a step the target names."""
    TEST = [{
        "name": "unit",
        "conclusion": "failure",
        "steps": [{"name": "Set up job", "conclusion": "success"}, {"name": "Run the suite", "conclusion": "failure"}]}]
    PULL = [{
        "name": "smoke (published images)",
        "conclusion": "cancelled",
        "steps": [
            {"name": "Pull the images", "conclusion": "cancelled"},
            {"name": "Run the suite", "conclusion": "skipped"}]}]
    GREEN = [{"name": "smoke (published images)", "conclusion": "success", "steps": []}]
    DUE = RED_AT + 15 * MINUTE

    def test_the_runners_red_has_the_same_tries_and_no_more(self) -> None:
        for event in ("schedule", "workflow_dispatch"):
            with self.subTest(event):
                left = self.spent(runs=[run(event=event)], jobs=self.PULL)
                self.assertEqual(5, left["runs"][0]["attempt"], "three reruns past attempt 2")
                self.assertEqual(
                    ["Try 1 of 3:", "Try 2 of 3:", "Try 3 of 3:", "No try left:"],
                    [re.match(r"[^:]+:", body).group() for body in self.written(left)])
                self.assertEqual("", left["closed"])

    def test_a_green_try_closes_unless_a_push_run_is_red(self) -> None:
        nightly = run(event="schedule")
        tried = self.start(now=self.DUE, runs=[nightly], outage_ends=RED_AT)
        later = self.DUE + 30 * MINUTE
        left = self.start(state=tried, now=later)
        self.assertIn("Cause: an outage", left["closed"], left["out"])
        left = self.start(state=tried, now=later, runs=[*tried["runs"], run(50, sha="def456")])
        self.assertEqual("", left["closed"], left["out"])
        self.assertIn("the newest completed `push` run", self.written(left)[-1])

    def test_a_failed_test_is_never_retried_beside_a_runners_red_or_alone(self) -> None:
        for name, jobs in {"alone": self.TEST, "beside a cancelled pull": self.PULL + self.TEST, "no job": []}.items():
            with self.subTest(name):
                self.assert_nothing_done(self.start(now=self.DUE, runs=[run(event="schedule")], jobs=jobs))

    def test_a_test_red_after_a_try_is_said_and_retried_no_more(self) -> None:
        tried = self.start(now=self.DUE, runs=[run(event="schedule")], jobs=self.PULL)
        left = self.start(state=tried, now=self.DUE + 600 * MINUTE, jobs=self.TEST)
        self.assertEqual([], left["reruns"])
        self.assertTrue(self.written(left)[-1].startswith("Left open: "), left["out"])
        again = self.start(state=left, jobs=self.PULL)
        self.assertEqual((len(left["comments"]), []), (len(again["comments"]), again["reruns"]))

    def test_a_job_green_elsewhere_at_the_commit_is_said_once_and_keeps_a_fix_off(self) -> None:
        runs = [run(event="schedule"), run(50, "success")]
        jobs = {"41": self.PULL, "50": self.GREEN}
        left = self.start(runs=runs, jobs_of=jobs)
        self.assertEqual([], left["reruns"], "said at once, though no try is due")
        self.assertEqual([["--add-label", "agent-skip"]], left["labels"])
        self.assertIn("- `smoke (published images)`: https://github.com/o/r/actions/runs/50", self.written(left)[0])
        due = self.start(state=left, now=self.DUE)
        self.assertEqual((1, 2), (len(due["reruns"]), len(due["comments"])), "said once, and still retried")
        # A test red in its place is a fix's, so the label comes off again.
        test = self.start(state=due, now=self.DUE + 600 * MINUTE, jobs_of={"41": self.TEST, "50": self.GREEN})
        self.assertEqual(["--remove-label", "agent-skip"], test["labels"][-1])

    def test_a_job_red_or_missing_elsewhere_or_green_at_another_commit_says_nothing(self) -> None:
        nightly = run(event="schedule")
        for name, other, jobs in (
            ("red", run(50, "success"), self.PULL),
            ("missing", run(50, "success"), self.TEST),
            ("another commit", run(50, "success", sha="def456"), self.GREEN),
            ("a pull request's", run(50, "success", event="pull_request"), self.GREEN),
            ("red beside the green job", run(50), self.GREEN + self.TEST)
        ):
            with self.subTest(name):
                left = self.start(runs=[nightly, other], jobs_of={"41": self.PULL, "50": jobs})
                self.assertEqual(([], []), (left["labels"], left["comments"]), left["out"])

    def test_a_red_of_another_event_takes_the_label_off_for_good_whatever_the_retry_does(self) -> None:
        jobs = {"41": self.PULL, "50": self.GREEN, "51": self.TEST}
        said = self.start(runs=[run(event="schedule"), run(50, "success")], jobs_of=jobs)
        self.assertEqual([["--add-label", "agent-skip"]], said["labels"])
        spent = {
            "user": BOT,
            "created_at": "2027-01-15T08:00:01Z",
            "body": "No try left: x\n\nCommented by .github/main-red/retry.sh."}
        again = {
            "user": BOT,
            "created_at": "2027-01-15T08:00:02Z",
            "body": "Red again at def456 on attempt 2: https://github.com/o/r/actions/runs/51"}
        push = run(51, sha="def456")
        for name, more in {
            "by its run": {"runs": [push, *said["runs"]]},
            "by its comment": {
                "runs": [run(52, "success"), *said["runs"], push],
                "comments": [*said["comments"], again]},
            "past the tries": {"runs": [push, *said["runs"]], "comments": [*said["comments"], spent]},
            "beside a green try": {"runs": [push, run(event="schedule", conclusion="success"), said["runs"][1]]}
        }.items():
            with self.subTest(name):
                left = self.start(state=said, **more)
                self.assertEqual(["--remove-label", "agent-skip"], left["labels"][-1], left["out"])
                self.assertIn("A fix is wanted: ", self.written(left)[-1])
        later = self.start(state=left)
        self.assertEqual((2, len(left["comments"])), (len(later["labels"]), len(later["comments"])), "once")

    def test_a_test_red_after_the_last_try_takes_the_label_off_too(self) -> None:
        nightly = run(event="schedule")
        said = self.start(runs=[nightly, run(50, "success")], jobs_of={"41": self.PULL, "50": self.GREEN})
        bodies = [f"Try {n} of 3: https://github.com/o/r/actions/runs/41 after attempt {n} ended" for n in (1, 2, 3)]
        spent = [{
            "user": BOT,
            "created_at": "2027-01-15T08:00:01Z",
            "body": f"{body}\n\nCommented by .github/main-red/retry.sh."} for body in (*bodies, "No try left: x")]
        state = {**said, "comments": [*said["comments"], *spent]}
        still = self.start(state=state)
        self.assertEqual((1, len(state["comments"])), (len(still["labels"]), len(still["comments"])), still["out"])
        left = self.start(
            state=state,
            runs=[run(60, sha="def456", event="schedule"), *said["runs"]],
            jobs_of={**said["jobs_of"], "60": self.TEST})
        self.assertEqual(["--remove-label", "agent-skip"], left["labels"][-1], left["out"])
        self.assertTrue(self.written(left)[-1].startswith("Left open: "))
        self.assertEqual([], left["reruns"])

    def test_a_label_that_fails_is_red_and_costs_no_try(self) -> None:
        left = self.start(
            now=self.DUE,
            runs=[run(event="schedule"), run(50, "success")],
            fail=["issue edit"],
            jobs_of={"41": self.PULL, "50": self.GREEN})
        self.assertEqual((1, 1), (left["exit"], len(left["reruns"])), left["out"])

    def test_a_run_still_going_and_a_newer_commit_after_a_dispatch_hold_the_rerun(self) -> None:
        going = run(50, "success", sha="def456", ends=self.DUE + 60)
        for event in ("schedule", "workflow_dispatch"):
            self.assert_nothing_done(self.start(now=self.DUE, runs=[going, run(event=event)], jobs=self.PULL))
        over = run(50, "success", sha="def456")
        self.assert_nothing_done(self.start(now=self.DUE, runs=[over, run(event="workflow_dispatch")], jobs=self.PULL))
        self.assertEqual(1, len(self.start(now=self.DUE, runs=[over, run(event="schedule")], jobs=self.PULL)["reruns"]))

    def test_an_unread_list_of_steps_retries_nothing(self) -> None:
        left = self.start(now=self.DUE, runs=[run(event="schedule")], fail=["api repos/o/r/contents"])
        self.assertEqual((1, []), (left["exit"], left["reruns"]))

    def test_the_judge_is_the_pull_requests_own(self) -> None:
        for name in ("RUNNER_STEPS", "RERUN_JUDGE"):
            texts = [re.search(rf"(?ms)^{name}='.*?'$", path.read_text(encoding="utf-8")) for path in (SCRIPT, JUDGE)]
            self.assertTrue(all(texts), name)
            self.assertEqual(*(text.group() for text in texts))


class WhatItTries(Simulated):
    LATE = RED_AT + 600 * MINUTE

    def test_the_newest_push_run_is_the_one_rerun(self) -> None:
        left = self.start(now=self.LATE, runs=[run(50, sha="def456"), run()])
        self.assertEqual([50], [rerun[0] for rerun in left["reruns"]])
        self.assertIn("rerun at def456", self.written(left)[0])

    def test_an_unfinished_newest_run_is_waited_for(self) -> None:
        self.assert_nothing_done(self.start(now=self.LATE, runs=[run(50, ends=self.LATE + 60), run()]))

    def test_a_cancelled_or_timed_out_run_is_red_and_any_other_ending_is_left(self) -> None:
        for conclusion, reruns in (
            ("cancelled", 1),
            ("timed_out", 1),
            ("startup_failure", 1),
            ("skipped", 0),
            ("action_required", 0)
        ):
            with self.subTest(conclusion=conclusion):
                left = self.start(now=self.LATE, runs=[run(conclusion=conclusion)])
                self.assertEqual(reruns, len(left["reruns"]), left["out"])

    def test_only_the_workflows_own_red_main_issue_on_a_push_run_is_tried(self) -> None:
        for name, changes in {
            "another title": {"issues": [issue(title="main is redder")]},
            "a stranger's": {"issues": [issue(bot=False), issue(login="someone", bot=False)]},
            "no run named": {"body": "main is red"},
            "another repository's run": {"body": "https://github.com/o/other/actions/runs/41"},
            "a pull request's run": {"runs": [run(event="pull_request")]},
            "closed since the listing": {"stale": True},
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.start(now=self.LATE, **changes))
        self.assertEqual(1, len(self.start(now=self.LATE, issues=[issue(title="main is red")])["reruns"]))

    def test_a_try_is_counted_from_the_bots_signed_comments_alone(self) -> None:
        body = ("Try 1 of 3: https://github.com/o/r/actions/runs/41\n\n"
                "Commented by .github/main-red/retry.sh.")
        stamp = "2026-12-15T00:00:00Z"
        others = [
            {"user": {"login": "someone", "type": "User"}, "created_at": stamp, "body": body},
            {"user": BOT, "created_at": stamp, "body": "Try 1 of 3: unsigned"}]
        left = self.start(now=self.LATE, comments=others)
        self.assertIn("Try 1 of 3:", self.written(left)[-1])

    def test_a_failed_read_or_an_unwritten_try_reruns_nothing_and_is_red(self) -> None:
        for failing in (
            "issue list",
            "issue view",
            "api repos/o/r/actions/runs/41",
            "api repos/o/r/actions/workflows",
            "api repos/o/r/issues/7/comments",
            "api repos/o/r/actions/runs/41/jobs",
            "issue comment"
        ):
            with self.subTest(failing):
                left = self.start(now=self.LATE, fail=[failing])
                self.assertEqual(1, left["exit"], left["out"])
                self.assertEqual([], left["reruns"])
                self.assertIn("::error::", left["out"])

    def test_a_call_that_stalls_is_ended_and_the_wait_goes_on(self) -> None:
        # The list of issues and a read of one, whose look is a failed one, and a rerun, which is no refusal.
        for call in ("issue list", "api repos/o/r/issues/7/comments", "run rerun"):
            with self.subTest(call=call):
                left = self.start("--wait", stalled=call, outage_ends=RED_AT)
                self.assertIn("sending signal", left["out"], "the log names the stall")
                self.assertEqual(0, left["exit"], left["out"])
                self.assertEqual(1, len(left["reruns"]), left["out"])
                self.assertIn("Cause: ", left["closed"])
                self.assertNotIn("GitHub refused", " ".join(self.written(left)))

    def test_a_cut_issue_list_tries_nothing(self) -> None:
        left = self.start(now=self.LATE, issues=[issue(number) for number in range(1, 1001)])
        self.assert_nothing_done(left, code=1)

    def test_any_other_argument_is_refused(self) -> None:
        for args in (("7",), ("--wait", "7"), ("--due", "7"), ("--due", "--wait")):
            with self.subTest(args):
                left = self.start(*args)
                self.assertEqual(2, left["exit"])
                self.assertEqual([], left["log"])


class TheWorkflow(unittest.TestCase):
    JOB = job_of(TEXT, "retry")

    def test_it_hears_every_name_a_filer_runs_under_and_the_schedule(self) -> None:
        heard = re.search(
            r"(?m)^    workflows: \[(.+)\]\n    types: \[completed\]\n    branches: \[main\]$",
            TEXT).group(1)
        names = [re.search(r"(?m)^name: (.+)$", (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
                 .group(1) for name in ("ci.yml", "main-red-rerun.yml")]
        # The other targets' filers, as each target's workflow is named: CI's own job, or a watcher beside it.
        for name in (*names, "ci", "main-red-rerun", "Main red", "main red"):
            self.assertIn(name, heard.split(", "))
        self.assertNotIn(re.search(r"(?m)^name: (.+)$", TEXT).group(1), heard.split(", "), "it would start itself")
        self.assertRegex(TEXT, r"(?m)^  schedule:\n    - cron: '")
        # With no input, so whoever starts it chooses neither the run nor the try.
        self.assertRegex(TEXT, r"(?m)^  workflow_dispatch:\n\n")

    def test_the_grants_the_one_group_and_the_script_of_main(self) -> None:
        self.assertEqual(["retry"], jobs_of(TEXT))
        self.assertEqual("{}", (permissions_of(TEXT, 0) or "").strip())
        self.assertEqual(
            [("actions", "write"), ("contents", "read"), ("issues", "write")],
            re.findall(r"(?m)^\s+([a-z-]+): (\w+)$", permissions_of(self.JOB, 4)))
        self.assertIn("    concurrency:\n      group: main-red-retry\n      cancel-in-progress: false\n", self.JOB)
        steps = steps_of(TEXT, "retry")
        self.assertEqual(1, len(steps))
        # The event can come from a fork's branch named `main`, so nothing of it is read or run.
        self.assertNotIn("github.event", steps[0])
        self.assertIn("/contents/.github/main-red/retry.sh?ref=main", steps[0])
        # blueprint-backend refuses a managed workflow that pins an action its Dependabot config does not exclude.
        self.assertNotIn("uses:", steps[0])

    def test_the_step_runs_the_script_it_read_and_waits_only_where_told(self) -> None:
        script = run_block(steps_of(TEXT, "retry")[0])
        # `gh` answers with a script that prints its arguments, so what the step ran is what it read.
        # A program, since the step's `timeout` starts no shell function.
        def step(gh: str, wait: str) -> tuple[int, str, str]:
            with tempfile.TemporaryDirectory() as directory:
                (Path(directory) / "gh").write_text("#!/usr/bin/env bash\n" + gh, encoding="utf-8", newline="\n")
                (Path(directory) / "gh").chmod(0o755)
                env = {"GH_REPO": "o/r", "RUNNER_TEMP": Path(directory).as_posix(), "WAIT": wait}
                return run_step(script, env, stubs=directory)

        answers = '[ "$1" = api ] || exit 1\necho \'echo "ran:$*"\'\n'
        for wait, ran in (("--wait", "ran:--wait"), ("", "ran:")):
            with self.subTest(wait=wait):
                code, out, _ = step(answers, wait)
                self.assertEqual((0, ran), (code, out.strip()))
        self.assertNotEqual(0, step("exit 1\n", "")[0], "a script not read is red")

    def test_the_job_outlasts_the_scripts_own_deadline(self) -> None:
        deadline = int(re.search(r"(?m)^DEADLINE=(\d+)$", SCRIPT.read_text(encoding="utf-8")).group(1))
        bound = int(re.search(r"(?m)^    timeout-minutes: (\d+)$", self.JOB).group(1))
        self.assertGreater(bound * MINUTE, deadline + 10 * MINUTE)

    def starts(self, event: str, private: bool | None, runner: str = "", heard: str | None = None) -> bool:
        """Whether the job's own condition starts it; `private` is None where the event does not say."""
        condition = " ".join(re.search(r"(?m)^    if: >-\n((?:      .+\n)+)", self.JOB).group(1).split())
        for term, value in {
            "toJSON(github.event.repository.private)": json.dumps(private),
            "github.event.workflow_run.conclusion": heard,
            "github.event_name": event,
            "vars.CI_RUNS_ON": runner
        }.items():
            condition = condition.replace(term, repr(value))
        # A term not named above is left as it was written, which no name here answers.
        return bool(eval(condition.replace("&&", "and").replace("||", "or"), {"__builtins__": {}}))

    def test_a_schedule_starts_the_job_on_a_public_target_with_no_runner_of_its_own(self) -> None:
        # GitHub's schedule event says whether the repository is private, though its documentation does not: in run
        # 49371746716 of pablobernabeu/mixedcheck a job with this comparison ran and one asking for `null` was skipped.
        self.assertTrue(self.starts("schedule", private=False))

    def test_the_condition_starts_the_job_where_the_run_is_free_or_the_targets_own(self) -> None:
        runner = '["self-hosted","ci-runner"]'
        for name, starts, case in (
            ("a schedule in a private target", False, ("schedule", True)),
            ("a schedule in a private target with a runner", True, ("schedule", True, runner)),
            ("a schedule that does not say", False, ("schedule", None)),
            ("a red run in a public target", True, ("workflow_run", False, "", "failure")),
            ("a red run in a private target", False, ("workflow_run", True, "", "failure")),
            ("a red run in a private target with a runner", True, ("workflow_run", True, runner, "failure")),
            ("a dispatch in a private target with a runner", True, ("workflow_dispatch", True, runner)),
            ("a dispatch in a private target", False, ("workflow_dispatch", True)),
            ("a skipped watcher", False, ("workflow_run", False, runner, "skipped")),
        ):
            with self.subTest(name):
                self.assertEqual(starts, self.starts(*case))

    def test_a_target_with_its_own_runner_never_holds_it(self) -> None:
        self.assertIn("WAIT: ${{ !vars.CI_RUNS_ON && '--wait' || '' }}", self.JOB)


if __name__ == "__main__":
    unittest.main()
