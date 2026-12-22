"""The payload's `main-red-retry.yml` and the script it starts, run against a simulated GitHub and a simulated clock."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness_sync.tests.test_gate_workflows import (
    WORKFLOWS, find_bash, job_of, jobs_of, permissions_of, run_block, run_step, steps_of)

ROOT = Path(__file__).resolve().parents[2]
RETRY = WORKFLOWS / "main-red-retry.yml"
SCRIPT = ROOT / "payload" / ".github" / "main-red" / "retry.sh"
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
    return {"id": run["id"], "event": run.get("event", "push"), "head_branch": "main", "workflow_id": 9,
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
        answer({"body": state["body"], "state": "CLOSED" if state["closed"] or state["stale"] else "OPEN"})
    elif args[:2] == ["issue", "comment"]:
        state["comments"].append({"user": state["bot"], "created_at": stamp(now), "body": comment})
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
    elif args[0] == "api" and "/jobs" in args[1]:
        answer({"jobs": state["jobs"]})
    elif args[0] == "api" and "/comments" in args[1]:
        answer(state["comments"])
    elif args[0] == "api" and "/workflows/9/runs?branch=main&event=push" in args[1]:
        answer({"workflow_runs": [api_run(run) for run in state["runs"] if run.get("event", "push") == "push"]})
    elif args[0] == "api" and "/workflows/9/runs?branch=main&event=" in args[1]:
        event = args[1].split("&event=")[1].split("&")[0]
        assert "&status=completed&" in args[1], args[1]
        answer({"workflow_runs": [api_run(run) for run in state["runs"]
                                  if run.get("event") == event and run["ends"] <= now]})
    elif args[0] == "api":
        answer(next(api_run(run) for run in state["runs"] if args[1].endswith("/runs/%d" % run["id"])))
    else:
        sys.exit("unexpected gh %s" % args)
'''
# `gh --jq` is the real jq over the simulator's answer, so each filter is run as written.
GH = r'''#!/usr/bin/env bash
set -o pipefail
filter=''
args=("$@")
while [ $# -gt 0 ]; do [ "$1" != --jq ] || filter=$2; shift; done
if [ -n "$filter" ]; then "$PY" "$SIM" gh "${args[@]}" | jq -r "$filter" | tr -d '\r'
else "$PY" "$SIM" gh "${args[@]}"; fi
'''


def run(id_: int = 41, conclusion: str = "failure", attempt: int = 2, sha: str = "abc123", ends: int = RED_AT,
        **more) -> dict:
    return {"id": id_, "conclusion": conclusion, "attempt": attempt, "sha": sha, "ends": ends, **more}


def issue(number: int = 7, title: str = "main is red: Compose", login: str = "app/github-actions",
          bot: bool = True) -> dict:
    return {"number": number, "title": title, "author": {"login": login, "is_bot": bot}}


class Simulated(unittest.TestCase):
    """The outage never ends and the clock stands at the red attempt's end, unless a case says otherwise."""

    def start(self, *args: str, state: dict | None = None, **changes) -> dict:
        """The state `retry.sh` left, its exit in `exit` and its output in `out`; a state it left may be passed in."""
        bash = find_bash()
        self.assertIsNotNone(bash, "bash is what the step runs under")
        state = {"now": RED_AT, "outage_ends": 10 ** 12, "issues": [issue()], "body": FILED, "comments": [],
                 "runs": [run()], "closed": "", "stale": False, "fail": [], "bot": BOT,
                 "jobs": [{"name": "build", "conclusion": "success", "steps": []},
                          {"name": "smoke (published images)", "conclusion": "failure", "steps": [
                              {"name": "Checkout", "conclusion": "success"},
                              {"name": "Pull the images", "conclusion": "failure"}]}],
                 **(state or {}), **changes, "log": [], "reruns": []}
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "sim.py").write_text(SIMULATOR, encoding="utf-8")
            (home / "state.json").write_text(json.dumps(state), encoding="utf-8")
            stubs = {tool: f'#!/usr/bin/env bash\n"$PY" "$SIM" {tool} "$@"\n' for tool in ("date", "sleep")}
            stubs["gh"] = GH
            for name, text in stubs.items():
                (home / name).write_text(text, encoding="utf-8", newline="\n")
                (home / name).chmod(0o755)
            env = {**os.environ, "STUBS": home.as_posix(), "GH_REPO": "o/r",
                   "PY": Path(sys.executable).as_posix(), "SIM": (home / "sim.py").as_posix(),
                   "STATE": (home / "state.json").as_posix()}
            # The stubs go first inside bash: Git for Windows' launcher puts its own `date` and `sleep` ahead of PATH.
            launch = 'PATH="$(cd "$STUBS" && pwd):$PATH" exec bash "$0" "$@"'
            done = subprocess.run([bash, "-c", launch, SCRIPT.as_posix(), *args], capture_output=True, text=True,
                                  encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=600)
            left = json.loads((home / "state.json").read_text(encoding="utf-8"))
        return {**left, "exit": done.returncode, "out": done.stdout + done.stderr}

    def spent(self) -> dict:
        """The state three red tries leave, by one look when each is due and one after the last ended."""
        state = {"now": RED_AT}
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
        self.assertEqual(["Try 1 of 3:", "Try 2 of 3:", "Try 3 of 3:", "No try left:"],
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
        left = self.start(state=spent, now=spent["now"] + 600 * MINUTE,
                          runs=[run(50, sha="def456", ends=spent["now"]), run()])
        self.assert_nothing_done(left)

    def test_a_refused_rerun_counts_and_spaces_the_next(self) -> None:
        first = self.start(now=RED_AT + 15 * MINUTE, fail=["run rerun"])
        self.assertEqual(0, first["exit"], first["out"])
        self.assertIn("GitHub refused that rerun", self.written(first)[-1])
        self.assert_nothing_done(self.start(state=first, now=RED_AT + 44 * MINUTE, fail=[]))
        second = self.start(state=first, now=RED_AT + 45 * MINUTE, fail=[])
        self.assertIn("Try 2 of 3:", self.written(second)[-1])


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
        for part in ("outage", "`smoke (published images)` (failure): `Pull the images`", "abc123", "attempt 4",
                     "https://github.com/o/r/actions/runs/41"):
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


    def green_try(self, *others: dict, comments: tuple = ()) -> dict:
        """The state after a look that finds the one try green, beside the runs and comments given."""
        tried = self.start(now=RED_AT + 15 * MINUTE, outage_ends=RED_AT)
        written = [{"user": BOT, "created_at": "2026-12-15T00:00:00Z", "body": body} for body in comments]
        return self.start(state=tried, now=tried["now"] + 30 * MINUTE, runs=[*tried["runs"], *others],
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


class WhatItTries(Simulated):
    LATE = RED_AT + 600 * MINUTE

    def test_the_newest_push_run_is_the_one_rerun(self) -> None:
        left = self.start(now=self.LATE, runs=[run(50, sha="def456"), run()])
        self.assertEqual([50], [rerun[0] for rerun in left["reruns"]])
        self.assertIn("rerun at def456", self.written(left)[0])

    def test_an_unfinished_newest_run_is_waited_for(self) -> None:
        self.assert_nothing_done(self.start(now=self.LATE, runs=[run(50, ends=self.LATE + 60), run()]))

    def test_a_cancelled_or_timed_out_run_is_red_and_any_other_ending_is_left(self) -> None:
        for conclusion, reruns in (("cancelled", 1), ("timed_out", 1), ("startup_failure", 1), ("skipped", 0),
                                   ("action_required", 0)):
            with self.subTest(conclusion=conclusion):
                left = self.start(now=self.LATE, runs=[run(conclusion=conclusion)])
                self.assertEqual(reruns, len(left["reruns"]), left["out"])

    def test_only_the_workflows_own_red_main_issue_on_a_push_run_is_tried(self) -> None:
        for name, changes in {
            "another title": {"issues": [issue(title="main is redder")]},
            "a stranger's": {"issues": [issue(bot=False), issue(login="someone", bot=False)]},
            "no run named": {"body": "main is red"},
            "another repository's run": {"body": "https://github.com/o/other/actions/runs/41"},
            "a scheduled run": {"runs": [run(event="schedule")]},
            "closed since the listing": {"stale": True},
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.start(now=self.LATE, **changes))
        self.assertEqual(1, len(self.start(now=self.LATE, issues=[issue(title="main is red")])["reruns"]))

    def test_a_try_is_counted_from_the_bots_signed_comments_alone(self) -> None:
        body = ("Try 1 of 3: https://github.com/o/r/actions/runs/41\n\n"
                "Commented by .github/main-red/retry.sh.")
        stamp = "2026-12-15T00:00:00Z"
        others = [{"user": {"login": "someone", "type": "User"}, "created_at": stamp, "body": body},
                  {"user": BOT, "created_at": stamp, "body": "Try 1 of 3: unsigned"}]
        left = self.start(now=self.LATE, comments=others)
        self.assertIn("Try 1 of 3:", self.written(left)[-1])

    def test_a_failed_read_or_an_unwritten_try_reruns_nothing_and_is_red(self) -> None:
        for failing in ("issue list", "issue view", "api repos/o/r/actions/runs/41", "api repos/o/r/actions/workflows",
                        "api repos/o/r/issues/7/comments", "api repos/o/r/actions/runs/41/jobs", "issue comment"):
            with self.subTest(failing):
                left = self.start(now=self.LATE, fail=[failing])
                self.assertEqual(1, left["exit"], left["out"])
                self.assertEqual([], left["reruns"])
                self.assertIn("::error::", left["out"])

    def test_a_cut_issue_list_tries_nothing(self) -> None:
        left = self.start(now=self.LATE, issues=[issue(number) for number in range(1, 1001)])
        self.assert_nothing_done(left, code=1)

    def test_any_other_argument_is_refused(self) -> None:
        for args in (("7",), ("--wait", "7")):
            with self.subTest(args):
                left = self.start(*args)
                self.assertEqual(2, left["exit"])
                self.assertEqual([], left["log"])


class TheWorkflow(unittest.TestCase):
    JOB = job_of(TEXT, "retry")

    def test_it_hears_every_name_a_filer_runs_under_and_the_schedule(self) -> None:
        heard = re.search(r"(?m)^    workflows: \[(.+)\]\n    types: \[completed\]\n    branches: \[main\]$",
                          TEXT).group(1)
        names = [re.search(r"(?m)^name: (.+)$", (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
                 .group(1) for name in ("ci.yml", "main-red-rerun.yml")]
        # The other targets' filers, as each target's workflow is named: CI's own job, or a watcher beside it.
        for name in (*names, "ci", "main-red-rerun", "Main red", "main red"):
            self.assertIn(name, heard.split(", "))
        self.assertNotIn(re.search(r"(?m)^name: (.+)$", TEXT).group(1), heard.split(", "), "it would start itself")
        self.assertRegex(TEXT, r"(?m)^  schedule:\n    - cron: '")

    def test_the_grants_the_one_group_and_the_script_of_main(self) -> None:
        self.assertEqual(["retry"], jobs_of(TEXT))
        self.assertEqual("{}", (permissions_of(TEXT, 0) or "").strip())
        self.assertEqual([("actions", "write"), ("contents", "read"), ("issues", "write")],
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
        stub = 'gh() { [ "$1" = api ] || return 1; echo \'echo "ran:$*"\'; }\n'
        for wait, ran in (("--wait", "ran:--wait"), ("", "ran:")):
            with self.subTest(wait=wait), tempfile.TemporaryDirectory() as directory:
                env = {"GH_REPO": "o/r", "RUNNER_TEMP": Path(directory).as_posix(), "WAIT": wait}
                code, out, _ = run_step(stub + script, env)
                self.assertEqual((0, ran), (code, out.strip()))
        with tempfile.TemporaryDirectory() as directory:
            env = {"GH_REPO": "o/r", "RUNNER_TEMP": Path(directory).as_posix(), "WAIT": ""}
            self.assertNotEqual(0, run_step("gh() { return 1; }\n" + script, env)[0], "a script not read is red")

    def test_the_job_outlasts_the_scripts_own_deadline(self) -> None:
        deadline = int(re.search(r"(?m)^DEADLINE=(\d+)$", SCRIPT.read_text(encoding="utf-8")).group(1))
        bound = int(re.search(r"(?m)^    timeout-minutes: (\d+)$", self.JOB).group(1))
        self.assertGreater(bound * MINUTE, deadline + 10 * MINUTE)

    def starts(self, event: str, private: bool | None, runner: str = "", heard: str | None = None) -> bool:
        """Whether the job's own condition starts it; `private` is None where the event does not say."""
        condition = " ".join(re.search(r"(?m)^    if: >-\n((?:      .+\n)+)", self.JOB).group(1).split())
        for term, value in {"toJSON(github.event.repository.private)": json.dumps(private),
                            "github.event.workflow_run.conclusion": heard, "github.event_name": event,
                            "vars.CI_RUNS_ON": runner}.items():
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
            ("a skipped watcher", False, ("workflow_run", False, runner, "skipped")),
        ):
            with self.subTest(name):
                self.assertEqual(starts, self.starts(*case))

    def test_a_target_with_its_own_runner_never_holds_it(self) -> None:
        self.assertIn("WAIT: ${{ !vars.CI_RUNS_ON && '--wait' || '' }}", self.JOB)


if __name__ == "__main__":
    unittest.main()
