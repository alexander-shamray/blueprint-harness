"""`conduct_run.py`: a step's night or wait, what it left, and what a restart does with it.

No case starts a session, sleeps or reads GitHub: the spawn, the sleep, the process table and the reads are stand-ins.
The run's files and the repositories' own /dispatch state are real.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import conduct_board as cb
import awake
import conduct_run as cr
import conduct_watch
import dispatch_board as db
import dispatch_run as dr
import gh_limit
import test_conduct_board
from test_awake import HOLD, RELEASE, FakeKernel32
from test_conduct_board import (
    ADMIN,
    BACKEND,
    DECISIONS,
    FRONTEND,
    HARNESS,
    NIGHT,
    Workspace,
    old_run,
    step,
    task_row,
    wait)

CHILD = 70
# The pull request that refreshes targets/, as `sync_pr.py list` prints it, and its reader, which the cases stand in for.
COPIES = {"number": 80, "head": "chore/target-config-copies", "oid": "d" * 40}
COPIES_OPEN, COPIES_OPENED = cr._copies_open, cr._copies_opened
FIND_SYNCS = cr.find_syncs
# The process table itself, which the cases below put a stand-in over.
CREATED = conduct_watch.created
RESET = "2099-01-01T05:00:00+00:00"


class Surveying:
    """The survey's process: it does its work once the listener has waited `takes` seconds for it."""

    def __init__(self, argv, takes=0, meanwhile=lambda waited: None):
        self.argv, self.takes, self.meanwhile, self.returncode, self.waited = argv, takes, meanwhile, None, 0

    def communicate(self, timeout):
        if self.waited < self.takes:
            self.waited += timeout
            self.meanwhile(self.waited)
            raise subprocess.TimeoutExpired(self.argv, timeout)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.returncode = cr.main(self.argv)
        return None, err.getvalue().encode()


class Runs(Workspace):
    def setUp(self):
        super().setUp()
        self.table[os.getpid()] = 500.0
        self.spawned, self.slept, self.pulls, self.syncs, self.opened, self.copies = [], [], {}, set(), {}, []
        # One sleep between two passes; a case of the glances between them sets the real one.
        for name in ("GLANCE", "HEED"):
            glance = mock.patch.object(cr, name, cr.POLL)
            glance.start()
            self.addCleanup(glance.stop)
        # What the child does while its waiter sleeps: by default it ends.
        self.meanwhile = lambda: self.table.pop(CHILD, None)
        for name, value in (
            ("SPAWN", self.spawn),
            ("SLEEP", self.sleep),
            ("path_which", lambda name: f"/bin/{name}"),
            ("_pull", lambda repo, number: self.pulls.get((repo.name, number), "OPEN")),
            ("_sync_open", lambda repo, other=None: repo.name in self.syncs),
            ("_sync_opened", lambda repo: self.opened.get(repo.name)),
            ("_copies_open", lambda repo: next(iter(self.copies), None)),
            ("_copies_opened", lambda repo: None),
            ("find_syncs", lambda directory: None),
            ("foreign_state", lambda _path, slug, number: self.foreign(slug, number))
        ):
            patch = mock.patch.object(cr, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        temp = mock.patch.object(dr, "TEMP_ROOT", str(self.parent))
        temp.start()
        self.addCleanup(temp.stop)
        # The owner's own headless settings file is no case's: one names it where it means to.
        settings = mock.patch.object(dr, "HEADLESS_SETTINGS", self.parent / "home" / "headless-settings.json")
        settings.start()
        self.addCleanup(settings.stop)

    def spawn(self, argv, stdin, stdout, stderr, **options):
        if argv[2:3] == ["survey"]:
            return Surveying(argv[2:])
        record = {"argv": argv, **options, "streams": (stdin, Path(stdout.name).name)}
        child = mock.MagicMock(pid=CHILD)
        child.stdin.__enter__.return_value.write = lambda text: record.update(prompt=text.decode())
        self.table[CHILD] = 7000.0
        self.spawned.append(record)
        return child

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.assertLess(len(self.slept), 1000, "the waiter never left")
        self.meanwhile()

    def helper(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cr.main([*argv, "--run", self.run_name])
        if code == 2:
            self.assertEqual(1, err.getvalue().count("\n"), err.getvalue())
        return code, (err if code == 2 else out).getvalue().strip()

    def run_step(self, sid="s1"):
        self.assertEqual((0, f"ended {sid}"), self.helper("run", sid))

    def stopped_waiter(self, sid="s1"):
        self.meanwhile = mock.Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            self.helper("run", sid)

    def absorb(self, sid="s1"):
        code, said = self.helper("absorb", sid)
        self.assertEqual(0, code, said)
        self.assertLessEqual(said.count("\n"), 6)
        return said.splitlines()

    def launched(self, *steps, pairs=6):
        self.start(pairs)
        self.planned(*(steps or [step("s1")]))
        return self.wake()

    def entry(self, sid="s1"):
        return cb.load(self.run_dir, "children.json")[sid]

    def night(self, repo=BACKEND, name=None, conducted=True, report=True, **result):
        """The /dispatch run a child leaves in its repository; `result` fields go over a whole night's."""
        name = name or dr.now().strftime("%Y%m%d-%H%M%S")
        directory = self.parent / repo / "artifacts" / "dispatch" / name
        self.put(
            directory / "state.json",
            json.dumps({"run": name, "conducted": conducted, "groups": {}, "started": dr.now().isoformat()}))
        if report:
            self.put(directory / "report.md", "x\n")
        if result:
            self.put(directory / "result.json", json.dumps({**NIGHT, "run": name, **result}))
            # Windows stamps a file by a clock that can lag Python's, which would put this result before its launch.
            at = dr.now().timestamp()
            os.utime(directory / "result.json", (at, at))
        return name

    def ends_with(self, **result):
        def meanwhile():
            self.night(**result)
            self.table.pop(CHILD, None)
        self.meanwhile = meanwhile

    def envelope(self, sid="s1", **fields):
        self.put(
            self.run_dir / f"{sid}.out",
            json.dumps({"type": "result", "is_error": False, "result": "done", **fields}))


class AChangedScope(Runs):
    def test_a_wait_in_a_repository_taken_out_goes_on_and_what_was_turned_down_is_not_named_again(self):
        self.start(6, "--repos", BACKEND)
        self.issue(HARNESS, 5)
        self.issue(ADMIN, 6)
        self.main("scope", "add", HARNESS, "--owner", "--run", self.run_name)
        self.planned(wait("s2", HARNESS, "issue-closed", 5))
        self.wake()
        self.assertEqual(
            (0, f"{HARNESS} is out of the run"),
            self.main("scope", "drop", HARNESS, "--run", self.run_name))
        named = (0, f"name {ADMIN}, 1 a night could take: #6 Title")
        self.assertEqual(named, self.main("scope", "look", "--run", self.run_name))
        self.assertEqual((0, "rewait s2"), self.helper("resume"))
        self.assertEqual(named, self.main("scope", "look", "--run", self.run_name))
        self.issue(HARNESS, 5, is_open=False)
        self.run_step("s2")
        self.assertEqual(["s2 done: issue-closed"], self.absorb("s2"))

    def test_a_run_opened_before_the_scope_could_grow_goes_on(self):
        old_run(self)
        self.issue(BACKEND, 2490, is_open=False)
        self.assertEqual(3, self.main("start")[0])
        self.assertEqual((0, "rewait s2"), self.helper("resume"))
        self.run_step("s2")
        self.assertEqual(["s2 done: issue-closed"], self.absorb("s2"))
        self.assertEqual(["ask Q1"], self.wake())
        with mock.patch.object(cb, "decide"):
            self.assertEqual((0, "released s3"), self.answer("Q1"))
        self.assertEqual([f"launch s3 {FRONTEND} --pairs 1"], self.wake())
        self.ends_with(repo=FRONTEND, merged=[], filed=[])
        self.run_step("s3")
        self.assertIn("s3 done", self.absorb("s3")[0])


class ANight(Runs):
    def test_a_night_takes_the_owners_headless_settings_file_only_where_it_exists(self):
        settings = self.parent / "home" / "headless-settings.json"
        settings.parent.mkdir()
        settings.write_text('{"enabledPlugins": {}}', encoding="utf-8")
        self.launched()
        self.run_step()
        self.assertEqual(
            ["/bin/claude", "-p", "--output-format", "json", "--settings", str(settings)],
            self.spawned[0]["argv"])

    def test_run_drops_api_key_and_sets_cwd(self):
        self.launched()
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "HARNESS_DISPATCHED": "1"}):
            self.run_step()
        child = self.spawned[0]
        self.assertEqual(self.parent / BACKEND, child["cwd"])
        self.assertEqual(["/bin/claude", "-p", "--output-format", "json"], child["argv"])
        self.assertEqual("/dispatch --pairs 4 --lang en --conducted", child["prompt"])
        self.assertEqual(set(), {"ANTHROPIC_API_KEY", "HARNESS_DISPATCHED"} & set(child["env"]))
        self.assertEqual({child["env"]["TEMP"]}, {child["env"][name] for name in ("TMP", "TEMP", "TMPDIR")})
        self.assertTrue(Path(child["env"]["TEMP"]).is_dir())
        # A file, since the child goes on after its waiter and a pipe would not.
        self.assertEqual((subprocess.PIPE, "s1.out"), child["streams"])
        self.assertEqual(
            {"pid": CHILD, "started": 7000.0, "repo": BACKEND, "pairs": 4},
            {key: self.entry()[key] for key in ("pid", "started", "repo", "pairs")})

    def test_a_nights_background_limit_is_the_maximum_alone_once_its_runbook_names_one(self):
        # Ten minutes is a `claude -p` session's own default for a background command, two hours its longest.
        limit = str(cr.BACKGROUND_MS)
        self.assertGreater(int(limit), 2 * 60 * 60 * 1000)
        runbook = self.parent / BACKEND / ".claude" / "commands" / "dispatch.md"
        names = ("BASH_DEFAULT_TIMEOUT_MS", "BASH_MAX_TIMEOUT_MS")
        with mock.patch.dict(os.environ):
            for name in names:
                os.environ.pop(name, None)
            for text, expected in (
                (None, [limit, limit]),
                ("names no timeout\n", [limit, limit]),
                (f"names `timeout` {limit}\n", [None, limit])
            ):
                with self.subTest(runbook=text and text[:20]):
                    if text is not None:
                        self.put(runbook, text)
                    env = cr.environment(self.parent, self.parent, self.parent / BACKEND)
                    self.assertEqual(expected, [env.get(name) for name in names])

    def test_a_night_is_told_where_the_runs_seats_are_kept(self):
        # The night's own `pairs` are its part of them, so by those alone each of six executors took a whole machine.
        self.launched()
        self.run_step()
        state = json.loads(Path(self.spawned[0]["env"]["HARNESS_SEATS_FILE"]).read_text(encoding="utf-8"))
        self.assertIn(BACKEND, state["repos"], "the run's own state, and no night's")
        self.assertIsInstance(state["pairs"], int)

    def test_a_waiter_that_was_stopped_leaves_its_night_to_the_next(self):
        self.launched()
        self.stopped_waiter()
        self.assertIn("still running", self.helper("absorb", "s1")[1])
        self.meanwhile = lambda: self.table.pop(CHILD, None)
        self.run_step()
        self.assertEqual(1, len(self.spawned))
        self.assertIn("has ended; absorb it", self.helper("run", "s1")[1])

    def test_a_step_wake_did_not_start_is_refused(self):
        self.start()
        self.planned(step("s1"))
        self.assertIn("s1 is pending", self.helper("run", "s1")[1])
        self.assertIn("no step", self.helper("absorb", "s9")[1])
        self.assertEqual([], self.spawned)

    def test_open_dispatch_run_in_target_becomes_wait(self):
        self.launched()
        theirs = self.night(conducted=False, report=False, name="20261201-100000")
        self.run_step()
        self.assertEqual([], self.spawned)
        self.assertEqual(
            [f"s1 pending: {BACKEND} has night {theirs} open, which no conductor started; s2 waits on it"],
            self.absorb())
        steps = self.steps()
        self.assertEqual(("pending", ["s2"]), (steps["s1"]["status"], steps["s1"]["after"]))
        self.assertEqual("dispatch-run-closed", steps["s2"]["cond"]["type"])
        self.assertEqual(["wait s2 dispatch-run-closed"], self.wake())
        self.meanwhile = lambda: self.put(
            self.parent / BACKEND / "artifacts" / "dispatch" / theirs / "report.md",
            "x\n")
        self.run_step("s2")
        self.assertEqual(["s2 done: dispatch-run-closed"], self.absorb("s2"))
        self.assertEqual([f"launch s1 {BACKEND} --pairs 4"], self.wake())
        # The plan a helper changed is one the session can still rewrite.
        self.planned(*self.steps().values())

    def test_a_conducted_night_left_open_is_gone_on_with(self):
        self.launched()
        left = self.night(report=False, name="20261201-100000")
        self.ends_with(name=left, ended="night-end")
        self.run_step()
        self.assertEqual(1, len(self.spawned))
        self.assertIn(f"night {left} ended night-end", self.absorb()[0])


class WhatANightLeft(Runs):
    def test_a_night_that_ended_with_no_waiter_has_an_end_to_judge_from(self):
        self.launched()
        self.stopped_waiter()
        self.night(ended="night-end")
        del self.table[CHILD]
        self.assertEqual((0, "done s1"), self.helper("resume"))
        self.assertIn("s1 done", self.absorb()[0])
        self.issue(BACKEND, 4, updated="2099-01-01T00:00:00Z")
        self.main("survey", "--run", self.run_name)
        self.planned(self.steps()["s1"], step("s2", trigger=f"{BACKEND}#4 was filed"))

    def test_absorb_reads_result_json_and_marks_done(self):
        self.launched()
        self.pulls[(BACKEND, 50)] = "MERGED"
        self.ends_with(
            handbacks=[{"group": "A2", "issues": [8], "script": "/w/x.py", "sha256": "ab", "why": "denied"}],
            questions=[{"issue": 9, "text": "x"}])
        self.run_step()
        self.envelope(usage={"input_tokens": 5, "output_tokens": 2}, total_cost_usd=0.5)
        scratch, = map(Path, self.entry()["scratches"])
        # git's objects are read-only, and Windows removes no such file as it is.
        (scratch / "object").write_bytes(b"x")
        (scratch / "object").chmod(0o444)
        lines = self.absorb()
        self.assertRegex(
            lines[0],
            rf"^s1 done: {BACKEND}, night \S+ ended night-end, merged PR #50, 1 handed back, 1 filed$")
        self.assertEqual(["handed back: #8 with a script denied", "filed: #60", "waits on a human: #9"], lines[1:])
        self.assertEqual("done", self.steps()["s1"]["status"])
        self.assertEqual([5, 2, 0.5], self.entry()["tokens"])
        self.assertFalse(scratch.exists())
        self.assertEqual((0, "Q1"), self.ask("Apply?", "--issue", f"{BACKEND}#8", kind="script"))

    def test_a_night_launched_twice_leaves_neither_temp_directory(self):
        self.launched()
        self.run_step()
        self.assertIn("relaunch", self.absorb()[0])
        first, = map(Path, self.entry()["scratches"])
        # Its dispatcher died, and its executors may be at work in it.
        self.assertTrue(first.is_dir())
        self.ends_with(ended="night-end")
        self.run_step()
        both = [Path(scratch) for scratch in self.entry()["scratches"]]
        self.assertEqual((2, first), (len(both), both[0]))
        self.assertIn("s1 done", self.absorb()[0])
        self.assertEqual([False, False], [scratch.exists() for scratch in both])
        self.assertNotIn("scratches", self.entry())

    def test_a_temp_directory_in_use_at_a_nights_end_goes_at_a_later_absorb(self):
        self.launched(step("s1"), step("s2", FRONTEND))
        self.ends_with(ended="night-end")
        self.run_step()
        with mock.patch.object(cr, "_remove_temp", return_value=False):
            self.assertIn("s1 done", self.absorb()[0])
        scratch, = map(Path, self.entry()["scratches"])
        self.assertTrue(scratch.is_dir())
        self.ends_with(repo=FRONTEND, ended="night-end")
        self.run_step("s2")
        self.absorb("s2")
        self.assertFalse(scratch.exists())
        self.assertNotIn("scratches", self.entry())

    def test_a_folder_renamed_but_not_removed_and_one_launched_meanwhile_stay_recorded(self):
        self.launched()
        self.ends_with(ended="night-end")
        self.run_step()
        scratch, = map(Path, self.entry()["scratches"])

        def renamed_only(path):
            Path(path).rename(f"{path}.removing")
            cr._note(self.run_dir, "s1", scratches=[str(scratch), "launched-meanwhile"])

        with mock.patch.object(cr, "_remove_temp", renamed_only):
            self.absorb()
        self.assertEqual([str(scratch), "launched-meanwhile"], self.entry()["scratches"])

    def test_a_night_that_could_not_start_leaves_no_temp_directory(self):
        self.launched()
        with mock.patch.object(cr, "SPAWN", side_effect=OSError("no such program")):
            self.run_step()
        self.assertEqual([], [path.name for path in self.parent.glob("dispatch-*")])

    def test_a_group_handed_back_over_a_hung_command_is_named_for_telegram(self):
        self.launched()
        self.pulls[(BACKEND, 50)] = "MERGED"
        ended = "the executor was ended: its commands hung 3 times"
        # Spelt as dispatch_run.py writes it, which its own suite pins, so a rewording of ENDED_HUNG fails here.
        hung = "a second crash: run ended it: its commands hung 3 times"
        self.ends_with(
            handbacks=[
                {"group": "A2", "issues": [8], "script": None, "sha256": None, "why": hung},
                {"group": "A1", "issues": [7], "script": None, "sha256": None, "why": "denied"},
                {"group": ["A3"], "issues": [6], "script": None, "sha256": None, "why": hung}],
            hangs=[
                {"group": "A2", "command": "dotnet test", "seconds": 9180, "followed": ended},
                {"group": "A1", "command": "sleep 900", "seconds": 1800, "followed": "went on"},
                {"group": ["A3"], "command": "x"},
                "garbled"])
        self.run_step()
        lines = self.absorb()
        self.assertEqual(f'hung and handed back: #8 hung in A2: "dotnet test" stood 153 min; {ended}', lines[2])
        # A1 hung, went on and was handed back over a deny: the hang is the report's alone, not the owner's message.
        self.assertNotIn("sleep 900", "\n".join(lines))

    def test_a_merge_github_does_not_show_is_named(self):
        self.launched()
        self.ends_with(ended="night-end")
        self.run_step()
        self.assertEqual("not merged on GitHub: PR #50", self.absorb()[-1])

    def left_ready(self, *steps, **result):
        """What `absorb` says of `s1`, which ended with two rows ready, beside one that waits."""
        self.launched(step("s1"), *steps)
        self.pulls[(BACKEND, 50)] = "MERGED"
        self.ends_with(**{
            "ended": "night-end",
            "left": [
                {"issue": 4, "why": cr.LEFT_READY},
                {"issue": 5, "why": cr.LEFT_READY},
                {"issue": 6, "why": "waits until 2099-01-01"}],
            **result})
        self.run_step()
        return self.absorb()

    def test_a_night_that_ended_with_ready_rows_says_a_night_has_to_be_planned(self):
        # Its last seat went to a load run, and its repository stood until the owner's order was read by hand.
        self.assertEqual(f"ready {BACKEND}: 2 rows (#4, #5), no night planned there", self.left_ready()[-1])

    def test_ready_rows_beside_a_night_behind_a_wait_name_the_wait(self):
        lines = self.left_ready(wait("s2", after=["s1"]), step("s3", after=["s2"], trigger="the sync s2 waits on"))
        self.assertEqual(f"ready {BACKEND}: 2 rows (#4, #5), its next night s3 waits on s2", lines[-1])

    def test_ready_rows_that_no_night_is_to_be_planned_for_are_not_said(self):
        for name, result in (
            ("a limit", {"ended": "limit", "limit_reset": RESET}),
            ("a stop file", {"ended": "stopped"}),
            ("none ready", {"left": [{"issue": 6, "why": "paused: x"}]})
        ):
            with self.subTest(name):
                self.assertNotIn("ready ", "\n".join(self.left_ready(**result)))
                self.doCleanups()
                self.setUp()
        with self.subTest("nights that merged nothing"), mock.patch.object(cb, "_spent", return_value={BACKEND: ["s1"]}):
            self.assertNotIn("ready ", "\n".join(self.left_ready()))

    def test_a_refused_read_leaves_the_step_to_be_absorbed_again(self):
        self.launched()
        self.ends_with(ended="night-end")
        self.run_step()
        self.envelope(usage={"input_tokens": 5, "output_tokens": 2})
        with mock.patch.object(cr, "_pull", side_effect=cr.Refusal("no network")):
            self.assertEqual(2, self.helper("absorb", "s1")[0])
        self.assertEqual("running", self.steps()["s1"]["status"])
        self.absorb()
        self.assertEqual([5, 2, 0.0], self.entry()["tokens"])

    def test_a_result_out_of_shape_is_refused_rather_than_read(self):
        self.launched()
        for bad in (
            {"merged": [{"pr": "50"}]},
            {"ended": "well"},
            {"tokens": {}},
            {"filed": None},
            {"filed": ["60"]},
            {"filed": ["o/shop#60"]},
            {"handbacks": [{"issues": [1]}]},
            {"limit_reset": "soon"}
        ):
            with self.subTest(bad=bad):
                cb.save(
                    self.run_dir,
                    "children.json",
                    {"s1": {"repo": BACKEND, "launched": "2020-01-01T00:00:00+00:00", "run": self.night(**bad)}})
                self.assertIn("not a night's result", self.helper("absorb", "s1")[1])

    def test_absorb_shows_an_issue_filed_in_a_sibling_with_its_repository(self):
        self.launched()
        self.ends_with(filed=[60, f"{FRONTEND}#7"])
        self.run_step()
        self.envelope()
        self.assertIn(f"filed: #60, {FRONTEND}#7", self.absorb())

    def test_absorb_limit_plans_limit_reset_wait(self):
        self.launched()
        self.ends_with(ended="limit", limit_reset=RESET, merged=[])
        self.run_step()
        self.assertIn(f"s1 pending: a limit, s2 waits until {RESET}", self.absorb()[0])
        steps = self.steps()
        self.assertEqual(("pending", ["s2"]), (steps["s1"]["status"], steps["s1"]["after"]))
        self.assertEqual({"type": "limit-reset", "number": None, "until": RESET}, steps["s2"]["cond"])
        self.assertEqual(["wait s2 limit-reset"], self.wake())

    def second_night_on_ready_work(self):
        """`s1` merged and ended, and `s2` launched there for an issue it left ready."""
        self.issue(BACKEND, 5)
        self.tasks(BACKEND, task_row(5))
        self.launched()
        self.pulls[(BACKEND, 50)] = "MERGED"
        self.ends_with(ended="night-end")
        self.run_step()
        self.absorb()
        self.assertEqual(0, self.main("survey", "--run", self.run_name)[0])
        self.planned(self.steps()["s1"], step("s2", after=["s1"], trigger=f"{BACKEND}#5 is ready"))
        self.assertEqual([f"launch s2 {BACKEND} --pairs 1"], self.wake())

    def test_a_night_a_limit_stopped_halfway_goes_on_though_its_trigger_is_closed(self):
        self.second_night_on_ready_work()
        self.ends_with(ended="limit", limit_reset=RESET, merged=[])
        self.run_step("s2")
        self.assertIn("s2 pending: a limit, s3 waits", self.absorb("s2")[0])
        # The first half landed the issue the night was started for, and left another.
        self.issue(BACKEND, 5, is_open=False)
        self.issue(BACKEND, 6)
        self.tasks(BACKEND, task_row(6))
        self.assertEqual(0, self.main("survey", "--run", self.run_name)[0])
        # Nor does its trigger refuse a plan that keeps it.
        self.planned(*self.steps().values())
        self.assertEqual(["wait s3 limit-reset"], self.wake())
        self.ended("s3")
        self.assertEqual([f"launch s2 {BACKEND} --pairs 1"], self.wake())

    def test_a_night_that_never_ran_is_judged_again(self):
        self.second_night_on_ready_work()
        self.night(conducted=False, report=False, name="20991201-100000")
        self.run_step("s2")
        self.assertIn("which no conductor started; s3 waits", self.absorb("s2")[0])
        self.issue(BACKEND, 5, is_open=False)
        self.assertEqual(0, self.main("survey", "--run", self.run_name)[0])
        self.assertEqual(["wait s3 dispatch-run-closed"], self.wake())
        self.ended("s3")
        self.assertIn(f"skip s2 {BACKEND}: nothing its trigger names changed", self.wake())

    def test_a_stopped_night_moved_to_another_repository_is_judged_there(self):
        self.launched(step("s1"), step("s2", ADMIN))
        self.pulls[(ADMIN, 50)] = "MERGED"
        self.ends_with(ended="limit", limit_reset=RESET, merged=[])
        self.run_step()
        self.absorb()
        steps = self.steps()
        moved = {**steps["s1"], "repo": ADMIN, "trigger": "more of it"}
        self.assertIn("s1's trigger names nothing that changed", self.plan(moved, steps["s2"], steps["s3"])[1])
        # Launched there for a change and sent back before it ran, it has still run only in the first.
        self.ended("s2")
        self.ended("s3")
        entries = cb.load(self.run_dir, "children.json")
        cb._started(dict(moved), entries)
        cb.save(self.run_dir, "children.json", entries)
        steps = self.steps()
        self.assertIn("s1's trigger names nothing that changed", self.plan(moved, steps["s2"], steps["s3"])[1])

    def test_a_new_night_under_a_dropped_ones_id_is_judged(self):
        self.second_night_on_ready_work()
        self.ends_with(ended="limit", limit_reset=RESET, merged=[])
        self.run_step("s2")
        self.absorb("s2")
        scratches = self.entry("s2").get("scratches")
        self.planned(self.steps()["s1"])
        self.assertEqual(scratches, self.entry("s2").get("scratches"))
        self.assertIn(
            "s2's trigger names nothing that changed",
            self.plan(self.steps()["s1"], step("s2", trigger="more of it"))[1])

    def test_a_dispatcher_the_limit_ended_waits_too(self):
        self.launched()
        self.run_step()
        self.envelope(is_error=True, api_error_status=429, resetsAt=4070926800)
        self.assertIn("s1 pending: a limit, s2 waits until 2099-01-01", self.absorb()[0])
        self.assertNotIn("deaths", self.entry())

    def test_a_limit_with_no_known_reset_is_the_owners(self):
        self.launched()
        self.ends_with(ended="limit", merged=[])
        self.run_step()
        self.assertIn("a limit with no known reset, Q1", self.absorb()[0])
        self.assertEqual(["Q1"], self.steps()["s1"]["blocked_by"])
        self.assertEqual(["ask Q1"], self.wake())

    def test_absorb_second_death_marks_failed_and_adds_question(self):
        self.launched(step("s1"), step("s2", ADMIN))
        self.run_step()
        self.envelope(result="main is not clean. A: stop")
        self.assertEqual(["s1 relaunch: no result, main is not clean. A: stop"], self.absorb())
        self.assertEqual("running", self.steps()["s1"]["status"])
        self.run_step()
        self.assertEqual(2, len(self.spawned))
        self.envelope(result="main is not clean. A: stop")
        self.assertEqual("s1 failed: no result twice, Q1", self.absorb()[0])
        self.assertEqual(("failed", "running"), tuple(self.steps()[sid]["status"] for sid in ("s1", "s2")))
        question = cb.load(self.run_dir, "questions.json")["Q1"]
        self.assertIn(f"{BACKEND}'s night ended twice with no result", question["text"])
        self.assertEqual(["ask Q1"], self.wake())

    def test_an_earlier_nights_result_is_not_this_ones(self):
        self.launched()
        left = self.night(report=False, name="20261201-100000", ended="limit", limit_reset=RESET)
        os.utime(self.parent / BACKEND / "artifacts" / "dispatch" / left / "result.json", (1000, 1000))
        self.run_step()
        self.assertIn("s1 relaunch: no result", self.absorb()[0])

    def test_a_night_that_could_not_start_is_a_death_and_after_a_stop_is_not(self):
        self.launched(step("s1"), step("s2", ADMIN))
        with mock.patch.object(cr, "path_which", lambda _name: None):
            self.run_step()
        self.assertEqual(["s1 relaunch: no result, it did not start: no claude on PATH"], self.absorb())
        self.main("stop", "--run", self.run_name)
        self.run_step("s2")
        self.assertEqual(["s2 pending: the run is stopped"], self.absorb("s2"))
        self.assertEqual([], self.spawned)


class AWait(Runs):
    def test_wait_types_end_on_their_condition(self):
        codes = iter((8, 0))
        theirs = self.parent / BACKEND / "artifacts" / "dispatch" / "20261201-100000"

        def closed():
            self.issue(BACKEND, 5, is_open=False)
        cases = {
            "pr-merged": ({"number": 5}, lambda: self.pulls.update({(BACKEND, 5): "MERGED"})),
            "sync-pr-open": ({}, lambda: self.syncs.add(BACKEND)),
            "copies-pr-open": ({}, lambda: self.copies.append(COPIES)),
            "issue-closed": ({"number": 5}, closed),
            "checks-green": ({"number": 5}, lambda: None),
            "dispatch-run-closed": ({}, lambda: self.put(theirs / "report.md", "x\n")),
            "date": ({"until": "2099-01-02"}, None),
            "limit-reset": ({"until": RESET}, None)}
        self.assertEqual(set(cb.CONDITIONS), set(cases))
        self.start()
        self.issue(BACKEND, 5)
        self.night(conducted=False, report=False, name=theirs.name)
        self.planned(*(wait(f"s{i}", cond=kind, **fields) for i, (kind, (fields, _)) in enumerate(cases.items(), 1)))
        self.assertEqual([f"wait s{i} {kind}" for i, kind in enumerate(cases, 1)], self.wake())
        for i, (kind, (_, change)) in enumerate(cases.items(), 1):
            with self.subTest(kind=kind):
                self.slept.clear()
                clock = [dr.now()]
                self.meanwhile = change or (lambda: clock.append(cb.moment("2099-01-03")))
                with mock.patch.object(cr, "_child", lambda argv, cwd: (next(codes), "", "")), \
                        mock.patch.object(cr, "now", lambda: clock[-1]), \
                        mock.patch.object(cr, "git_bash", lambda: "/bin/bash"):
                    self.run_step(f"s{i}")
                self.assertEqual(1, len(self.slept), "it ended before its condition came")
                self.assertIn("unmet", self.entry(f"s{i}"))
                self.assertEqual([f"s{i} done: {kind}"], self.absorb(f"s{i}"))

    def test_a_condition_that_held_all_along_is_recorded_as_no_change(self):
        self.launched(wait("s1"))
        self.syncs.add(BACKEND)
        self.opened[BACKEND] = "2026-12-10T19:34:00Z"
        self.run_step()
        self.assertEqual(["s1 done: sync-pr-open"], self.absorb())
        self.assertNotIn("unmet", self.entry())
        # When it opened, which tells a sync opened after a night launched, one that night may not have seen
        # (conduct_board._brought).
        self.assertEqual("2026-12-10T19:34:00Z", self.entry()["opened"])

    def test_a_sync_whose_date_does_not_read_still_ends_the_wait_with_no_change_recorded(self):
        self.launched(wait("s1"))
        self.syncs.add(BACKEND)
        with mock.patch.object(cr, "_sync_opened", side_effect=cr.Refusal("no network")):
            self.run_step()
        self.assertEqual(["s1 done: sync-pr-open"], self.absorb())
        self.assertEqual([], self.slept)
        self.assertFalse({"unmet", "opened"} & set(self.entry()))

    def test_the_sync_a_wait_saw_open_is_dated_by_its_pull_request(self):
        repo = cb.repositories([BACKEND])[0]
        listed = (
            0,
            json.dumps({"take": {"number": 71, "head": "chore/harness-sync-1234567", "oid": "a" * 40}, "rest": []}),
            "")
        viewed = (0, json.dumps({"createdAt": "2026-12-10T19:34:00Z"}), "")
        with mock.patch.object(cr, "_child", side_effect=[listed, viewed]) as child:
            self.assertEqual("2026-12-10T19:34:00Z", SYNC_OPENED(repo))
        self.assertEqual(
            ["pr", "view", "71", "--repo", f"o/{BACKEND}", "--json", "createdAt"],
            child.call_args.args[0][1:])
        with mock.patch.object(cr, "_child", return_value=(0, json.dumps({"take": None, "rest": []}), "")):
            self.assertIsNone(SYNC_OPENED(repo))
        with mock.patch.object(cr, "_child", side_effect=[listed, (0, "{}", "")]):
            self.assertRaises(cr.Refusal, SYNC_OPENED, repo)

    def test_the_copies_pull_request_is_dated_by_its_head_and_none_is_read_from_an_older_checkout(self):
        repo = cb.repositories([HARNESS])[0]
        for listed, found in (({"copies": COPIES}, COPIES), ({"copies": None}, None), ({}, None)):
            answer = (0, json.dumps({"take": None, "rest": [], **listed}), "")
            with self.subTest(listed=listed), mock.patch.object(cr, "_child", return_value=answer):
                self.assertEqual(found, COPIES_OPEN(repo))
        self.assertIsNone(COPIES_OPENED(repo))
        self.copies.append(COPIES)
        with mock.patch.object(cr, "_gh", return_value="2026-12-29T10:00:00Z\n") as gh:
            self.assertEqual("2026-12-29T10:00:00Z", COPIES_OPENED(repo))
        self.assertIn(f"repos/{repo.slug}/commits/{COPIES['oid']}", gh.call_args.args)
        with mock.patch.object(cr, "_gh", return_value="\n"):
            self.assertRaises(cr.Refusal, COPIES_OPENED, repo)

    def test_a_wait_with_a_number_waits_for_a_sync_other_than_that_one(self):
        # The sync a night held for a later one stays open until that later one opens, and is no sync to wait for.
        repo = cb.repositories([BACKEND])[0]
        listed = (
            0,
            json.dumps({"take": {"number": 71, "head": "chore/harness-sync-1234567", "oid": "a" * 40}, "rest": []}),
            "")
        with mock.patch.object(cr, "_child", return_value=listed):
            self.assertEqual([True, True, False], [SYNC_OPEN(repo), SYNC_OPEN(repo, 70), SYNC_OPEN(repo, 71)])
        with mock.patch.object(cr, "_sync_open", SYNC_OPEN), mock.patch.object(cr, "_sync_take", return_value=None):
            self.assertIsNone(cr.condition(repo, {"type": "sync-pr-open", "number": 71, "until": None}))

    def test_a_condition_that_can_no_longer_come_fails_the_step(self):
        self.launched(wait("s1", cond="pr-merged", number=5), wait("s2", cond="sync-pr-open", until="2020-01-01"))
        self.pulls[(BACKEND, 5)] = "CLOSED"
        self.run_step()
        self.assertEqual(["s1 failed: pr-merged PR #5 was closed unmerged"], self.absorb())
        self.run_step("s2")
        self.assertEqual(["s2 failed: sync-pr-open had not come by 2020-01-01"], self.absorb("s2"))

    def test_a_read_that_fails_is_tried_again_and_an_hour_of_them_ends_the_wait(self):
        self.launched(wait("s1", cond="pr-merged", number=5), wait("s2", cond="pr-merged", number=6))
        reads = mock.Mock(side_effect=[cr.Refusal("no network"), "MERGED"])
        with mock.patch.object(cr, "_pull", reads):
            self.run_step()
        self.assertEqual(["s1 done: pr-merged"], self.absorb())
        with mock.patch.object(cr, "_pull", side_effect=cr.Refusal("no network")):
            self.run_step("s2")
        self.assertEqual(["s2 failed: pr-merged could not be read: no network"], self.absorb("s2"))

    def test_the_watchdog_sees_a_waiter_and_a_stop_ends_it(self):
        self.launched(wait("s1"))
        self.meanwhile = lambda: (
            self.assertEqual(os.getpid(), self.entry()["pid"]),
            self.main("stop", "--run", self.run_name))
        self.run_step()
        self.assertEqual(["s1 pending: the run is stopped"], self.absorb())


class AListener(Runs):
    def setUp(self):
        super().setUp()
        self.probes = []
        for name, value in (("_probe", self.probe), ("sync_due", lambda directory: None)):
            patch = mock.patch.object(cr, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.start(6, "--repos", f"{BACKEND},{ADMIN}")
        self.issue(BACKEND, 1)
        self.issue(ADMIN, 1)
        cb.survey(self.run_dir)

    def probe(self, repo):
        """What GitHub's newest changes would show: here, every issue the workspace holds."""
        self.probes.append(repo.name)
        return {str(number): at for number, at in self.updated.get(repo.name, {}).items()}

    def listen(self):
        return self.helper("listen")

    def test_a_change_is_read_after_a_pause_and_ends_the_listener_once(self):
        def filed():
            if len(self.slept) == 1:
                self.issue(BACKEND, 2, updated="2026-12-02T00:00:00Z")
            if len(self.slept) == 2:
                # Filed while the listener waits for more: the same wake.
                self.issue(BACKEND, 3, updated="2026-12-02T00:01:00Z")
        self.meanwhile = filed
        self.assertEqual((0, "news"), self.listen())
        self.assertEqual([cr.POLL, cr.SETTLE], self.slept)
        self.assertEqual({BACKEND, ADMIN}, set(self.probes))
        self.assertEqual(
            (0, f"new {BACKEND}#2 ready Title\nnew {BACKEND}#3 ready Title"),
            self.main("news", "--run", self.run_name))
        self.assertEqual(os.getpid(), cb.load(self.run_dir, "listener.json")["pid"])

    def test_an_answer_from_the_run_viewer_ends_the_listener_within_seconds_and_until_it_is_settled(self):
        self.ask("Which one?")

        def answered():
            if len(self.slept) == 3:
                cb.save(self.run_dir / cb.INBOX, "Q1.json", {"text": "Первый", "until": "", "at": cb.stamp()})
        (self.run_dir / cb.INBOX).mkdir()
        self.meanwhile = answered
        with mock.patch.object(cr, "HEED", 5), mock.patch.object(cr, "GLANCE", 60):
            self.assertEqual((0, "answer: Q1"), self.listen())
        self.assertEqual([5, 5, 5], self.slept)
        self.assertEqual((0, "answer: Q1"), self.listen())
        with mock.patch.object(conduct_watch, "send_telegram"):
            self.assertEqual((0, "released none"), self.answer("Q1", "The first.", "--by", "viewer"))
        self.slept.clear()
        self.meanwhile = lambda: self.main("stop", "--run", self.run_name)
        self.assertEqual((0, "ended listen: the run is stopped or closed"), self.listen())

    def test_a_question_whose_day_has_come_ends_the_listener_and_is_asked_again(self):
        self.ask("Which one?")
        self.assertIn("ask Q1", self.wake())
        questions = cb.load(self.run_dir, "questions.json")
        questions["Q1"].update(asked=None, until=cb.now().date().isoformat())
        cb.save(self.run_dir, "questions.json", questions)
        self.assertEqual((0, "ask: Q1"), self.listen())
        self.assertIn("ask Q1", self.wake())
        self.assertEqual([], cb.due_again(self.run_dir))

    def test_a_pause_lifted_on_github_by_anyone_moves_its_row_at_the_listeners_read(self):
        # The owner's own lift, with no answer to the conductor: the row left under Paused idled the night.
        self.issue(BACKEND, 2, "paused")
        self.tasks(BACKEND, paused=["| 2 | Fix it | bug, paused | The owner paused it | Asked |"])
        cb.survey(self.run_dir)

        def lifted():
            if len(self.slept) == 1:
                self.issue(BACKEND, 2, updated="2026-12-02T00:00:00Z")
        self.meanwhile = lifted
        self.assertEqual((0, "news"), self.listen())
        self.assertEqual([(BACKEND, 2)], self.synced)
        listed = db.parse_tasks((self.parent / ".todo" / f"{BACKEND}.md").read_text(encoding="utf-8"))
        self.assertEqual(([2], []), ([r.number for r in listed.remaining], [r.number for r in listed.paused]))

    def test_a_lifted_row_that_did_not_move_is_read_again_at_the_next_poll(self):
        self.tasks(BACKEND, paused=["| 1 | Fix it | bug | The owner paused it | Asked |"])
        with mock.patch.object(cb, "sync_row", side_effect=cb.Refusal("gh failed")):
            cb.survey(self.run_dir, told=False)
        self.assertEqual([BACKEND], cr._stale(self.run_dir))
        cb.survey(self.run_dir, [BACKEND], told=False)
        self.assertEqual(([], [(BACKEND, 1)]), (cr._stale(self.run_dir), self.synced))

    def test_a_list_written_after_the_read_is_not_folded_into_the_surveys_own_moves(self):
        self.issue(BACKEND, 2)
        self.tasks(BACKEND, paused=["| 2 | Fix it | bug | The owner paused it | Asked |"])
        repo = cb.repositories([BACKEND])[0]
        for read_at, kept in ((cb.listed_at(repo), "moved"), (cb.listed_at(repo) - 1, "older")):
            with self.subTest(read=kept):
                self.tasks(BACKEND, paused=["| 2 | Fix it | bug | The owner paused it | Asked |"])
                read_at = cb.listed_at(repo) if kept == "moved" else read_at
                read = {BACKEND: {"lifted": [2], "listed": read_at}}
                cb._move_lifted([repo], read)
                after = cb.listed_at(repo)
                self.assertEqual(after if kept == "moved" else read_at, read[BACKEND]["listed"])
                self.assertEqual(kept == "older", cr._rewritten(repo, read[BACKEND]))

    def test_news_kept_from_before_a_restart_ends_it_at_once(self):
        self.issue(ADMIN, 2)
        cb.survey(self.run_dir, told=False)
        self.assertEqual((0, "news"), self.listen())
        self.assertEqual(([], []), (self.slept, self.probes))

    def test_what_a_running_night_changes_is_left_to_it_and_a_stop_ends_the_listener(self):
        self.planned(step("s1"))
        self.wake()

        def night():
            if len(self.slept) == 2:
                self.issue(BACKEND, 1, "paused", updated="2026-12-02T00:00:00Z")
            if len(self.slept) == 4:
                self.main("stop", "--run", self.run_name)
        self.meanwhile = night
        # The free reason is another wake's, below.
        with mock.patch.object(cr, "free_change", return_value=None):
            self.assertEqual((0, "ended listen: the run is stopped or closed"), self.listen())
        self.assertEqual([cr.POLL, cr.POLL, cr.SETTLE, cr.POLL], self.slept)
        self.assertEqual((0, "none"), self.main("news", "--run", self.run_name))

    def test_a_red_main_filed_beside_a_running_night_ends_the_listener_and_another_title_does_not(self):
        self.running_night()
        for title, polls in (("main is redder", 4), ("main is red: ci", None)):
            with self.subTest(title), mock.patch.object(cr, "free_change", return_value=None):
                self.slept.clear()
                number = 4 if polls else 5

                def filed():
                    if len(self.slept) == 1:
                        self.issue(BACKEND, number, title=title, updated="2026-12-02T00:00:00Z")
                    if self.slept.count(cr.POLL) == polls:
                        self.put(self.run_dir / "stop", "x")
                self.meanwhile = filed
                self.assertEqual((0, "ended listen: the run is stopped or closed" if polls else "news"), self.listen())
                (self.run_dir / "stop").unlink(missing_ok=True)
        self.assertEqual(
            (0, f"new {BACKEND}#5 ready (s1 runs there) main is red: ci"),
            self.main("news", "--run", self.run_name))

    def test_a_red_main_still_open_ends_the_listener_when_it_is_to_be_told_again(self):
        self.running_night()
        self.issue(BACKEND, 5, title="main is red: ci", updated=cb.stamp())
        cb.survey(self.run_dir)
        late = cb.now() + timedelta(minutes=20)

        def passed():
            if len(self.slept) == 2:
                clock = mock.patch.object(cb, "now", lambda: late)
                clock.start()
                self.addCleanup(clock.stop)
        self.meanwhile = passed
        with mock.patch.object(cr, "free_change", return_value=None):
            code, said = self.listen()
        self.assertEqual((0, [cr.POLL] * 2), (code, self.slept))
        self.assertRegex(said, rf"^red {BACKEND}#5: 1 ready issues wait on it, since \S+$")

    def test_a_run_green_after_a_red_main_is_seen_though_it_changes_no_issue(self):
        self.running_night()
        self.issue(BACKEND, 5, title="main is red: ci")
        cb.survey(self.run_dir)
        green = {1: None, 5: "https://run/11"}
        with mock.patch.object(cr, "free_change", return_value=None), \
                mock.patch.object(cr, "green_since", lambda repo, number: green[number]), \
                mock.patch.object(cb, "green_since", lambda repo, number: green[number]):
            self.assertEqual([BACKEND], cr._stale(self.run_dir))
            self.assertEqual((0, "news"), self.listen())
            # Asked once, it is the owner's, and is read for a green run no more.
            self.assertEqual([], cr._stale(self.run_dir))
        self.assertEqual(
            (0, f"changed {BACKEND}#5 owner (was ready; s1 runs there) main is red: ci"),
            self.main("news", "--run", self.run_name))

    def test_a_row_a_running_night_moves_to_the_owner_wakes_the_session_with_github_unchanged(self):
        # A night's `tasks back` or `place` writes only its task list, which GitHub's times never show.
        self.tasks(BACKEND, task_row(1))
        cb.survey(self.run_dir)
        self.planned(step("s1"))
        self.wake()

        def given_back():
            if len(self.slept) == 1:
                self.tasks(BACKEND, task_row(1, "OWNER"))
        self.meanwhile = given_back
        with mock.patch.object(cr, "free_change", return_value=None):
            self.assertEqual((0, "news"), self.listen())
            self.assertEqual([cr.POLL], self.slept)
            self.assertEqual(
                (0, f"changed {BACKEND}#1 owner (was ready; s1 runs there) Title"),
                self.main("news", "--run", self.run_name))
            # The survey the rewritten list brings next finds what was told, and wakes nobody with it.
            self.quiet(4)
            # Freed and marked again, it is another row to answer.
            self.tasks(BACKEND, task_row(1))
            cb.owe(self.run_dir)
            self.tasks(BACKEND, task_row(1, "OWNER"))
            self.assertEqual((0, "news"), self.listen())

    def quiet(self, polls):
        """The listener passes that many times and ends on the stop alone, with no news."""
        self.slept.clear()

        def stop():
            if self.slept.count(cr.POLL) == polls:
                self.put(self.run_dir / "stop", "x")
        self.meanwhile = stop
        self.assertEqual((0, "ended listen: the run is stopped or closed"), self.listen())
        self.assertEqual((0, "none"), self.main("news", "--run", self.run_name))
        (self.run_dir / "stop").unlink()
        self.meanwhile = lambda: None

    def night_with(self, **groups):
        """The running night's own state, with its groups as given."""
        directory = self.parent / BACKEND / "artifacts" / "dispatch" / self.name
        state = json.loads((directory / "state.json").read_text(encoding="utf-8"))
        self.put(directory / "state.json", json.dumps({**state, "groups": groups}))

    def running_night(self):
        self.tasks(BACKEND, task_row(1))
        cb.survey(self.run_dir)
        self.planned(step("s1"))
        self.wake()
        self.name = self.night(report=False)

    def test_a_hand_back_in_a_running_nights_files_ends_the_listener_in_one_pass_and_not_twice(self):
        self.running_night()
        group = {
            "issues": [1],
            "pr": 7,
            "status": "handed-back",
            "absorbed": "2026-12-23T19:31:00+05:00",
            "launched": "2026-12-23T18:00:00+05:00",
            "reason": "CI is not green: tests"}

        def handed():
            if len(self.slept) == 1:
                self.night_with(G1=group)
        self.meanwhile = handed
        # With GitHub answering nothing: the read that hid a hand-back for an hour.
        with mock.patch.object(cr, "free_change", return_value=None), \
                mock.patch.object(cr, "_probe", side_effect=cr.Refusal("no network")):
            self.assertEqual((0, "news"), self.listen())
        self.assertEqual([cr.POLL], self.slept)
        told = f"handed back {BACKEND}#1 owner (s1 runs there) G1, PR #7: CI is not green: tests"
        self.assertEqual((0, told), self.main("news", "--run", self.run_name))
        with mock.patch.object(cr, "free_change", return_value=None):
            self.quiet(2)
            # The night closes the group and marks its row a moment later: the same hand-back.
            self.night_with(G1={**group, "status": "returned", "closed_from": "handed-back"})
            self.tasks(BACKEND, task_row(1, "OWNER"))
            self.quiet(4)
            # Taken again and handed back again, it is another.
            self.night_with(G1={**group, "absorbed": "2026-12-23T21:00:00+05:00"})
            self.assertEqual((0, "news"), self.listen())

    def test_what_a_night_merged_runs_or_was_told_to_stop_is_no_hand_back(self):
        self.running_night()
        self.night_with(
            G1={"issues": [1], "status": "running"},
            G2={"issues": [2], "status": "verified", "pr": 3},
            G3={"issues": [3], "status": "done", "closed_from": "verified"},
            G4={"issues": [4], "status": "stopped", "reason": "stopped mid-run: its issue was paused"})
        with mock.patch.object(cr, "free_change", return_value=None):
            self.quiet(2)

    def test_a_row_filed_since_the_survey_and_marked_is_told_while_github_cannot_be_read(self):
        self.tasks(ADMIN, task_row(1), task_row(8, "OWNER"))
        with mock.patch.object(cr, "_probe", side_effect=cr.Refusal("no network")):
            self.assertEqual((0, "news"), self.listen())
        self.assertEqual([], self.slept)
        self.assertEqual((0, f"new {ADMIN}#8 owner Fix it"), self.main("news", "--run", self.run_name))
        self.issue(ADMIN, 8, updated="2026-12-02T00:00:00Z")
        with mock.patch.object(cr, "free_change", return_value=None):
            self.quiet(3)

    def test_a_row_wake_named_is_not_told_again(self):
        self.running_night()
        self.tasks(BACKEND, task_row(1, "OWNER"))
        self.assertIn(f"unasked {BACKEND}#1", self.wake())
        with mock.patch.object(cr, "free_change", return_value=None):
            self.quiet(3)

    def test_a_run_opened_before_the_told_rows_were_kept_tells_none_of_its_survey_again(self):
        self.tasks(BACKEND, task_row(1, "OWNER"))
        cb.survey(self.run_dir)
        (self.run_dir / "owed.json").unlink()
        cb.survey(self.run_dir, [ADMIN])
        with mock.patch.object(cr, "free_change", return_value=None):
            self.quiet(2)

    def test_a_night_relaunched_into_its_run_tells_no_hand_back_again(self):
        self.running_night()
        self.night_with(G1={"issues": [1], "status": "handed-back", "absorbed": "x", "reason": "CI is not green"})
        self.assertEqual((0, "news"), self.listen())
        self.main("news", "--run", self.run_name)
        self.ended("s1", "pending")
        cb.owe(self.run_dir)
        # `wake` starts it with a record that names no run, which its launch then notes.
        steps, entries = cb.plan(self.run_dir), cb.load(self.run_dir, "children.json")
        cb._started(steps[0], entries)
        cb.save(self.run_dir, "plan.json", steps)
        cb.save(self.run_dir, "children.json", entries)
        self.assertIsNone(cb.night_run(cb.repositories([BACKEND])[0], self.entry()))
        cb.owe(self.run_dir)
        cr._note(self.run_dir, "s1", run=self.name)
        cb.owe(self.run_dir)
        self.assertEqual({BACKEND: "s1"}, cb.running_nights(cb.plan(self.run_dir)))
        # It stopped before it marked the row, and marks it now.
        self.tasks(BACKEND, task_row(1, "OWNER"))
        cb.owe(self.run_dir)
        self.assertEqual([], cb.untold(self.run_dir))

    def test_a_hand_back_of_an_ended_night_hides_no_mark_a_later_one_makes(self):
        self.running_night()
        self.night_with(G1={"issues": [1], "status": "handed-back", "absorbed": "x", "reason": "CI is not green"})
        self.assertEqual((0, "news"), self.listen())
        self.main("news", "--run", self.run_name)
        self.ended("s1")
        cb.owe(self.run_dir)
        self.tasks(BACKEND, task_row(1, "OWNER"))
        cb.owe(self.run_dir)
        self.assertEqual([f"{BACKEND}#1"], [record["issue"] for record in cb.untold(self.run_dir)])

    def test_an_issue_the_owners_by_its_label_is_not_told_again_once_its_row_is_marked(self):
        self.issue(BACKEND, 3, "question")
        cb.survey(self.run_dir)
        cb.owe(self.run_dir)
        self.tasks(BACKEND, task_row(3, "OWNER"))
        cb.owe(self.run_dir)
        self.assertEqual([], cb.untold(self.run_dir))
        # Its mark seen, one that goes and comes back is news, whatever the survey still shows.
        self.tasks(BACKEND, task_row(3))
        cb.owe(self.run_dir)
        self.tasks(BACKEND, task_row(3, "OWNER"))
        cb.owe(self.run_dir)
        self.assertEqual([f"{BACKEND}#3"], [record["issue"] for record in cb.untold(self.run_dir)])

    def test_an_issue_paused_until_a_day_to_come_is_told_with_the_next_news_and_wakes_nobody(self):
        self.bodies[BACKEND, 7] = "**Resume when.** Not before 2099-12-30."
        self.bodies[BACKEND, 8] = "**Resume when.** Not before 2099-13-30."
        self.issue(BACKEND, 7, "paused")
        cb.survey(self.run_dir, told=False)
        self.assertEqual(
            ([f"{BACKEND}#7"], []),
            tuple([each["issue"] for each in found(self.run_dir)] for found in (cb.untold, cb.waking)))
        self.meanwhile = lambda: len(self.slept) == 2 and self.issue(BACKEND, 8, "paused")
        self.assertEqual((0, "news"), self.listen())
        self.assertGreater(len(self.slept), 1)
        self.assertEqual(
            (0, f"new {BACKEND}#7 paused (until 2099-12-30: nothing to ask before) Title\nnew {BACKEND}#8 paused Title"),
            self.main("news", "--run", self.run_name))

    def test_an_issue_whose_day_comes_during_the_run_wakes_the_session_once(self):
        today = date.today()
        tomorrow = today + timedelta(days=1)
        self.enterContext(mock.patch.object(cb, "date", mock.Mock(wraps=date, today=lambda: today)))
        for number, day in ((6, tomorrow), (7, tomorrow), (8, today)):
            self.bodies[BACKEND, number] = f"**Resume when.** Not before {day}."
            self.issue(BACKEND, number, "paused")
        self.issue(BACKEND, 9, "paused")
        self.tasks(BACKEND, task_row(1), paused=[f"| 9 | Fix it | paused | cold | {tomorrow} |"])
        cb.survey(self.run_dir)
        self.ask("Which one?", "--issue", f"{BACKEND}#6")
        cb.owe(self.run_dir)
        self.assertEqual([], cb.untold(self.run_dir))
        with mock.patch.object(cb, "date", mock.Mock(wraps=date, today=lambda: tomorrow)):
            self.assertEqual((0, "news"), self.listen())
            self.assertEqual(
                (
                    0,
                    f"due {BACKEND}#7 paused (its day, {tomorrow}, has come: its text waits for nothing else: lift it) "
                    "Title\n"
                    f"due {BACKEND}#9 paused (its day, {tomorrow}, has come: ask) Title"),
                self.main("news", "--run", self.run_name))
            cb.owe(self.run_dir)
            self.assertEqual([], cb.untold(self.run_dir))

    def test_an_issue_answered_before_its_day_wakes_the_session_on_it_and_again_on_a_later_one(self):
        today = date.today()
        first, second = (today + timedelta(days=n) for n in (1, 3))

        def on(day):
            return mock.patch.object(cb, "date", mock.Mock(wraps=date, today=lambda: day))

        def due(day, what):
            return 0, f"due {BACKEND}#7 paused (its day, {day}, has come: {what}) Title"
        self.bodies[BACKEND, 7] = f"**Resume when.** Not before {first}."
        self.issue(BACKEND, 7, "paused")
        cb.survey(self.run_dir)
        self.put(self.parent / BACKEND / ".claude" / "scripts" / "issue_decisions.py", DECISIONS)
        self.ask("Does it wait for its day?", "--issue", f"{BACKEND}#7")
        self.assertEqual(0, self.answer("Q1")[0])
        cb.owe(self.run_dir)
        self.assertEqual([], cb.untold(self.run_dir))
        with on(first):
            self.assertEqual((0, "news"), self.listen())
            self.assertEqual(
                due(first, "its text waits for nothing else: lift it"),
                self.main("news", "--run", self.run_name))
            cb.owe(self.run_dir)
            self.assertEqual([], cb.untold(self.run_dir))
            self.bodies[BACKEND, 7] = f"**Resume when.** Not before {second}, and it is warm."
            self.issue(BACKEND, 7, "paused", updated="2099-01-01T00:00:00Z")
            cb.survey(self.run_dir)
            cb.owe(self.run_dir)
            self.assertEqual([], cb.waking(self.run_dir))
        with on(second):
            self.assertEqual((0, "news"), self.listen())
            self.assertIn(due(second, "ask")[1], self.main("news", "--run", self.run_name)[1])

    def test_a_closed_issues_row_left_marked_is_no_news(self):
        self.issue(BACKEND, 4, is_open=False)
        cb.survey(self.run_dir)
        self.tasks(BACKEND, task_row(4, "OWNER"))
        cb.owe(self.run_dir)
        self.assertEqual([], cb.untold(self.run_dir))

    def test_a_task_list_or_a_state_that_does_not_read_hides_no_other(self):
        self.running_night()
        self.put(self.parent / ".todo" / f"{BACKEND}.md", "not a list")
        self.put(self.parent / BACKEND / "artifacts" / "dispatch" / self.name / "state.json", "{")
        self.tasks(ADMIN, task_row(1, "OWNER"))
        self.assertEqual((0, "news"), self.listen())
        self.assertEqual((0, f"changed {ADMIN}#1 owner (was ready) Title"), self.main("news", "--run", self.run_name))

    def test_a_free_executor_whose_reason_changes_wakes_the_session_once(self):
        self.planned(step("s1"))
        self.wake()
        held = "what is ready is held by the nights running"
        reasons = iter(["a has 3 ready and no step planned", "a has 2 ready and no step planned", held])
        with mock.patch.object(cb, "_free_why", side_effect=lambda *_: next(reasons)):
            # The first pass records what `status` already showed the session, and a count that moves is no news.
            self.assertEqual((0, f"free 5: {held}"), self.listen())
            self.assertEqual([cr.POLL, cr.POLL], self.slept)
        # Once told, the same reason wakes nobody again. A full pool keeps it, so executors freed again under it wake
        # nobody either, and freed under another they do.
        with mock.patch.object(cb, "_free_why", return_value=held):
            self.assertIsNone(cb.free_change(self.run_dir))
            with mock.patch.object(cb, "idle_counts", return_value=(0, 0, {}, {})):
                self.assertIsNone(cb.free_change(self.run_dir))
            self.assertIsNone(cb.free_change(self.run_dir))
        with mock.patch.object(cb, "idle_counts", return_value=(0, 0, {}, {})):
            self.assertIsNone(cb.free_change(self.run_dir))
        with mock.patch.object(cb, "_free_why", return_value="b has 1 ready and no step planned"):
            self.assertEqual("free 5: b has 1 ready and no step planned", cb.free_change(self.run_dir))

    def test_it_looks_at_this_machines_files_each_minute_between_two_reads_of_github(self):
        said, looks = "stands: an executor has written nothing, for 30 min", []

        def stands(directory):
            looks.append(len(self.probes))
            return said if len(looks) == 8 else None
        with mock.patch.object(cr, "GLANCE", 60), mock.patch.object(cr, "stands", stands), \
                mock.patch.object(cr, "free_change", return_value=None):
            self.assertEqual((0, said), self.listen())
        self.assertEqual([60] * 7, self.slept)
        # Two passes read GitHub, of two repositories each, and the eight looks add none.
        self.assertEqual([2] * 5 + [4] * 3, looks)

    def test_a_hand_back_and_a_night_that_could_start_are_seen_at_the_next_glance(self):
        self.planned(step("s1"), step("s2", ADMIN, after=["s1"], trigger="s1: the backend goes first"))
        with mock.patch.object(cr, "GLANCE", 60), mock.patch.object(cr, "free_change", return_value=None), \
                mock.patch.object(cr, "rebalance", side_effect=[[], [], cr.Refusal("a lock is held"), ["s2"]]):
            self.assertEqual((0, "start: s2"), self.listen())
        self.assertEqual([60, 60], self.slept)
        self.slept.clear()
        self.meanwhile = lambda: self.tasks(ADMIN, task_row(1, "OWNER"))
        with mock.patch.object(cr, "GLANCE", 60), mock.patch.object(cr, "free_change", return_value=None), \
                mock.patch.object(cr, "rebalance", return_value=[]):
            self.assertEqual((0, "news"), self.listen())
        self.assertEqual([60], self.slept)

    def test_a_night_that_could_start_ends_the_listener_for_the_session_to_start_it(self):
        self.planned(step("s1"), step("s2", ADMIN, after=["s1"], trigger="s1: the backend goes first"))
        self.assertEqual([f"launch s1 {BACKEND} --pairs 1"], self.wake())
        self.assertEqual((0, "start: s2"), self.listen())
        self.assertEqual([], self.slept)
        # Each night is given its repository's one ready issue.
        self.assertEqual([f"launch s2 {ADMIN} --pairs 1"], self.wake())

    def test_a_night_that_could_start_is_seen_while_github_cannot_be_read(self):
        self.planned(step("s1"), step("s2", ADMIN, after=["s1"], trigger="s1: the backend goes first"))
        self.wake()
        with mock.patch.object(cr, "_probe", side_effect=cr.Refusal("no network")):
            self.assertEqual((0, "start: s2"), self.listen())

    def test_a_night_that_could_start_on_the_last_miss_still_wakes_the_session_to_start_it(self):
        # Each pass shares the seats before its reads and after them.
        passes = mock.Mock(side_effect=[[]] * (2 * cr.MISSES - 1) + [["s2"]])
        with mock.patch.object(cr, "_probe", side_effect=cr.Refusal("no network")), \
                mock.patch.object(cr, "rebalance", passes):
            self.assertEqual((0, "start: s2"), self.listen())

    def test_a_rebalance_that_fails_is_a_miss_and_not_the_listeners_end(self):
        with mock.patch.object(cr, "rebalance", side_effect=cr.Refusal("a night's lock is held")):
            self.assertEqual((0, "ended listen: could not read: a night's lock is held"), self.listen())
        self.assertEqual([cr.POLL] * (cr.MISSES - 1), self.slept)

    def test_each_pass_gives_what_the_survey_found_unplaced_a_row_before_it_moves_the_pool(self):
        passes = []
        with mock.patch.object(cr, "place_new", side_effect=lambda directory: passes.append("rows")), \
                mock.patch.object(
                    cr,
                    "rebalance",
                    side_effect=lambda directory: passes.append("pool") or (
                        ["s2"] if "rows" in passes else [])):
            self.assertEqual((0, "start: s2"), self.listen())
        self.assertEqual(["pool", "rows", "pool"], passes)
        with mock.patch.object(cr, "place_new", side_effect=cr.Refusal("tasks sync 5 exited 2")):
            self.assertEqual((0, "ended listen: could not read: tasks sync 5 exited 2"), self.listen())

    def test_a_sync_it_dispatched_ends_the_listener_for_the_session_to_plan_its_waits(self):
        said = f"sync: dispatched sync.yml on main aaaaaaa: main moved and {cr.SYNC_WORKFLOW} has no run"
        with mock.patch.object(cr, "sync_due", return_value=said):
            self.assertEqual((0, said), self.listen())
        self.assertEqual([], self.slept)
        with mock.patch.object(cr, "sync_due", side_effect=cr.Refusal("no network")):
            self.assertEqual((0, "ended listen: could not read: no network"), self.listen())

    def test_one_listener_at_a_time(self):
        self.table[77] = 7.0
        cb.save(self.run_dir, "listener.json", {"pid": 77, "started": 7.0, "since": "x"})
        self.assertEqual((0, "listening already"), self.listen())
        self.table.pop(77)
        self.meanwhile = lambda: self.main("stop", "--run", self.run_name)
        self.assertEqual((0, "ended listen: the run is stopped or closed"), self.listen())

    def test_an_hour_of_reads_that_fail_ends_the_listener(self):
        with mock.patch.object(cr, "_probe", side_effect=cr.Refusal("no network")):
            self.assertEqual((0, "ended listen: could not read: no network"), self.listen())
        self.assertEqual([cr.POLL] * (cr.MISSES - 1), self.slept)

    def test_the_probe_is_one_list_of_the_newest_changes(self):
        repo = cb.repositories([BACKEND])[0]
        done = (0, json.dumps([{"number": 4, "updatedAt": "2026-12-02T00:00:00Z"}]), "")
        with mock.patch.object(cr, "_child", return_value=done) as child:
            self.assertEqual({"4": "2026-12-02T00:00:00Z"}, PROBE(repo))
        argv = child.call_args.args[0]
        self.assertEqual(
            [
                "issue",
                "list",
                "--repo",
                f"o/{BACKEND}",
                "--state",
                "all",
                "--limit",
                str(cr.PROBE),
                "--search",
                "sort:updated-desc",
                "--json",
                "number,updatedAt"],
            argv[1:])
        with mock.patch.object(cr, "_child", return_value=(0, "{", "")):
            self.assertRaises(cr.Refusal, PROBE, repo)


class SeatsWhileTheListenerReads(Runs):
    """An executor that ends while the listener settles or surveys: two nights at work, the admin's with a ready row
    that waits for a seat, and a change on GitHub the first pass meets."""

    # Through its module: a class named here would have its own cases run here a second time.
    at_work, ceiling, rows = (getattr(test_conduct_board.WhatANightCanStart, name)
                              for name in ("night", "ceiling", "rows"))
    probe, listen = AListener.probe, AListener.listen

    def setUp(self):
        super().setUp()
        self.probes, self.children, self.takes, self.looked = [], [], 0, lambda waited: None
        for name, value in (
            ("_probe", self.probe),
            ("sync_due", lambda directory: None),
            ("GLANCE", 60),
            ("HEED", 5),
            ("free_change", lambda directory: None)
        ):
            self.enterContext(mock.patch.object(cr, name, value))
        self.start(3, "--repos", f"{BACKEND},{ADMIN}")
        self.planned(step("s1"), step("s2", ADMIN))
        for repo in (BACKEND, ADMIN):
            self.issue(repo, 1)
        self.main("survey", "--run", self.run_name)
        self.wake()
        for repo in (BACKEND, ADMIN):
            self.issue(repo, 1, is_open=False)
        self.rows(ADMIN, {"A2": 2})
        self.backend = self.at_work("s1", BACKEND, 2, running=("X1", "X2"))
        self.admin = self.at_work("s2", ADMIN, 1, running=("G1",))
        self.assertEqual([], cb.rebalance(self.run_dir))
        self.assertEqual((2, 1), self.ceilings())
        self.issue(ADMIN, 2, updated="2026-12-02T00:00:00Z")

    def ceilings(self):
        return self.ceiling(self.backend), self.ceiling(self.admin)

    def spawn(self, argv, *args, **options):
        child = super().spawn(argv, *args, **options)
        child.takes, child.meanwhile = self.takes, self.looked
        self.children.append(child)
        return child

    def ends(self):
        self.at_work("s1", BACKEND, 2, running=("X1",), landed=("X2",))

    def lines(self, name):
        return [line.split(" ", 1)[1] for line in (self.run_dir / name).read_text(encoding="utf-8").splitlines()]

    def moves(self):
        return [line for line in (self.run_dir / "journal.md").read_text(encoding="utf-8").splitlines()
                if f"pool s2 {ADMIN}: 1 to 2" in line]

    def test_a_seat_freed_during_the_settle_is_given_within_a_minute_and_once(self):
        given = []

        def meanwhile():
            at = sum(self.slept)
            if at == 30:
                self.ends()
            if self.ceilings() == (1, 2) and not given:
                given.append(at)
            if at > cr.SETTLE + cr.POLL:
                self.put(self.run_dir / "stop", "x")
        self.meanwhile = meanwhile
        self.assertEqual((0, "ended listen: the run is stopped or closed"), self.listen())
        # The look at the minute gives it, and the first sleep after it sees so.
        self.assertEqual([65], given)
        self.assertEqual(1, len(self.moves()))
        told = self.lines("listener.log")
        self.assertEqual(["pass", f"settle {cr.SETTLE} s: {ADMIN}"], told[:2])
        self.assertRegex(told[2], rf"\Amoved: .*pool s1 {BACKEND}: 2 to 1; pool s2 {ADMIN}: 1 to 2\Z")
        self.assertEqual([f"survey: {ADMIN}", "sync and rows", "wait", "pass"], told[3:7])
        self.assertEqual("ended: ended listen: the run is stopped or closed", told[-1])

    def test_a_seat_freed_during_a_slow_survey_is_given_at_the_next_look_and_once(self):
        self.takes, given = 180, []

        def looked(waited):
            if waited == 30:
                self.ends()
            if self.ceilings() == (1, 2) and not given:
                given.append(waited)
        self.looked = looked
        self.meanwhile = lambda: self.children and self.slept[-1:] and self.put(self.run_dir / "stop", "x")
        self.assertEqual((0, "ended listen: the run is stopped or closed"), self.listen())
        self.assertEqual([65], given)
        self.assertEqual(1, len(self.moves()))
        self.assertEqual(["2026-12-02T00:00:00Z"], [cb.load(self.run_dir, "survey.json")[ADMIN]["updated"]["2"]])

    def test_a_night_that_could_start_ends_the_listener_from_the_settle_and_from_the_survey(self):
        for passes, slept, children in (([[], ["s3"]], 60, 0), ([[], [], [], cr.Refusal("a lock"), ["s3"]], 120, 1)):
            with self.subTest(children=children), mock.patch.object(cr, "rebalance", side_effect=passes):
                self.slept.clear()
                self.takes = 300
                self.assertEqual((0, "start: s3"), self.listen())
                self.assertEqual((slept, children), (sum(self.slept), len(self.children)))
        # The survey was not waited for, and goes on.
        self.assertIsNone(self.children[0].returncode)

    def test_an_answer_from_the_run_viewer_ends_the_settle(self):
        with mock.patch.object(cr, "_heard", side_effect=[None, None, "answer: Q1"]):
            self.assertEqual((0, "answer: Q1"), self.listen())
        self.assertEqual([5, 5], self.slept)

    def test_an_answer_from_the_run_viewer_ends_the_wait_for_a_survey(self):
        self.takes = 300
        with mock.patch.object(cr, "_settle", return_value=None), \
                mock.patch.object(cr, "_heard", side_effect=[None, None, "answer: Q1"]):
            self.assertEqual((0, "answer: Q1"), self.listen())
        self.assertEqual(10, self.children[0].waited)

    def test_a_survey_that_fails_is_a_miss_with_its_own_words(self):
        # The real process, which finds no such run in the checkout this suite is in.
        with mock.patch.object(cr, "SPAWN", subprocess.Popen), mock.patch.object(cr, "GLANCE", 50):
            self.assertRaisesRegex(
                cr.Refusal,
                r"\Athe survey exited 2: refused: .*the run was never started",
                cr._survey,
                self.run_dir,
                [ADMIN])

    def test_a_log_that_cannot_be_written_ends_nothing(self):
        (self.run_dir / "listener.log").mkdir()
        self.meanwhile = lambda: self.put(self.run_dir / "stop", "x")
        self.assertEqual((0, "ended listen: the run is stopped or closed"), self.listen())


# The probe itself, which AListener puts a stand-in over.
PROBE = cr._probe
# The real date of a sync, which Runs puts a stand-in over.
SYNC_OPENED, SYNC_OPEN = cr._sync_opened, cr._sync_open
TIP, OLD = "a" * 40, "b" * 40


def ago(hours):
    return (dr.now() - timedelta(hours=hours)).isoformat()


class AnOpenSync(Runs):
    """What the listener finds of a harness sync open where a night's one executor is at work."""

    at_work, ceiling, texts, rows = (getattr(test_conduct_board.WhatANightCanStart, name)
                                     for name in ("night", "ceiling", "texts", "rows"))
    ROW = "| X1 | 1 | Fix it | `fix/it` | started |"

    def setUp(self):
        super().setUp()
        self.start(4, "--repos", f"{BACKEND},{ADMIN}")
        self.planned(step("s1"))
        self.wake()
        self.issue(BACKEND, 1)
        self.tasks(BACKEND, in_progress=[self.ROW])
        self.main("survey", "--run", self.run_name)
        self.take = {"number": 9, "head": "chore/harness-sync-1234567", "oid": "a" * 40}
        self.changes, self.proofs = (["docs/a.md"], None), []
        for where, name, value in (
            (cr, "_sync_take", lambda repo: self.take),
            (cr, "_proved", lambda repo, take: self.proofs.append(take["oid"])),
            (dr, "sync_changes", lambda root, oid: self.changes)
        ):
            self.enterContext(mock.patch.object(where, name, value))
        self.working()

    def working(self, text="Fix `src/a.py`", **groups):
        entry = {"status": "running", "keys": ["#1"], "rows": [self.RECORD]}
        self.path = self.at_work("s1", BACKEND, 1, groups={"X1": entry, **groups})
        self.texts(self.path, i1=text)

    RECORD = "| 1 | P1 | 1 | Fix it | bug, medium, code | none | Opus | none |"

    def found(self):
        FIND_SYNCS(self.run_dir)
        return cb.load(self.run_dir, "open_syncs.json").get(BACKEND, {})

    def test_a_night_with_one_live_group_and_no_ready_row_is_given_a_second_seat(self):
        found = self.found()
        read = tuple(found[key] for key in ("number", "beside", "paths", "why"))
        self.assertEqual((9, ["X1"], ["docs/a.md"], None), read)
        self.assertEqual([], cb.rebalance(self.run_dir))
        self.assertEqual(2, self.ceiling(self.path))
        # The proof is made once for a head, and again for the next.
        self.found()
        self.take = {**self.take, "oid": "b" * 40}
        self.found()
        self.assertEqual(["a" * 40, "b" * 40], self.proofs)
        self.take = None
        self.assertEqual({}, self.found())

    def test_what_the_nights_own_launch_would_refuse_raises_nothing(self):
        def held(why):
            self.assertIn(why, self.found()["why"])
            self.assertEqual([], cb.rebalance(self.run_dir))
            self.assertEqual(1, self.ceiling(self.path))
        self.changes = ["docs/a.md"], "it changes a guard"
        held("it changes a guard")
        self.changes = ["docs/a.md"], None
        self.working("Fix `docs/a.md`")
        held("their files overlap")
        (self.path.parent / "bodies" / "1.txt").unlink()
        held("the text of #1 is not in the night's run")
        self.working(**{"sync-9": {"kind": "sync", "status": "done"}})
        held("already in this run")
        # One an earlier night handed back until a newer sync comes.
        self.working()
        earlier = self.path.parent.parent / "20261208-100000"
        hold = {"until": "superseded", "issues": ["o/harness#5"], "at": cb.stamp()}
        self.put(
            earlier / "state.json",
            json.dumps({"groups": {"sync-9": {"kind": "sync", "status": "handed-back", "held": hold}}}))
        self.put(earlier / "sync-9.pid", "70")
        self.put(earlier / "sync-9.session.json", "{}")
        held("waits for a newer sync")

    def test_a_sync_that_does_not_read_or_prove_counts_for_nothing_and_is_logged(self):
        with mock.patch.object(cr, "_proved", side_effect=cr.Refusal("sync_pr.py verify 9 exited 1: moved")):
            self.assertEqual({}, self.found())
        self.assertIn("verify 9 exited 1: moved", (self.run_dir / "listener.log").read_text(encoding="utf-8"))
        with mock.patch.object(cr, "_sync_take", side_effect=cr.Refusal("no network")):
            self.assertEqual({}, self.found())

    def test_only_a_night_that_could_hold_one_more_is_read(self):
        with mock.patch.object(cr, "_sync_take", side_effect=AssertionError("read")):
            self.path = self.at_work("s1", BACKEND, 1)
            self.assertEqual({}, self.found())
            self.at_work("s1", BACKEND, 4, running=("X1", "X2", "X3", "X4"))
            self.assertEqual({}, self.found())

    def test_each_pass_of_the_listener_looks_and_gives_the_seat(self):
        self.meanwhile = lambda: self.main("stop", "--run", self.run_name)
        with mock.patch.object(cr, "_probe", lambda repo: {}), \
                mock.patch.object(cr, "sync_due", lambda directory: None), \
                mock.patch.object(cr, "find_syncs", FIND_SYNCS):
            self.helper("listen")
        self.assertEqual(2, self.ceiling(self.path))


class TheMachineIsKeptAwake(Runs):
    listen = AListener.listen

    def test_the_conductor_starts_before_a_sync_has_rendered_what_only_the_payload_has(self):
        real, root = Path(cr.__file__).resolve().parents[2], self.parent / "bare"
        bare, payload = root / ".claude" / "scripts", root / "payload" / ".claude" / "scripts"
        # What conduct_run.py loads is loaded here already.
        for module in [module for module in sys.modules.values() if getattr(module, "__file__", None)]:
            path = Path(module.__file__).resolve()
            if module in (awake, gh_limit):
                self.put(payload / path.name, path.read_text(encoding="utf-8"))
            elif path.parent in (real / ".claude" / "scripts", real / "harness_sync"):
                self.put(root / path.relative_to(real), path.read_text(encoding="utf-8"))
        said = subprocess.run(
            [sys.executable, str(bare / "conduct_run.py"), "--help"],
            capture_output=True,
            text=True,
            timeout=60)
        self.assertEqual(0, said.returncode, said.stderr)

    def setUp(self):
        super().setUp()
        self.kernel32, self.at = FakeKernel32(), time.time()
        real = awake.Awake
        for where, name, value in (
            (awake, "CLOCK", lambda: self.at),
            (cr, "sync_due", lambda directory: None),
            (cr, "_probe", lambda repo: {}),
            (awake, "Awake", lambda **given: real(self.kernel32, **given))
        ):
            self.enterContext(mock.patch.object(where, name, value))

    def slept_for(self, minutes):
        """The machine sleeps for `minutes`; the words the journal has for it."""
        start, self.at = self.at, self.at + minutes * 60
        return "the machine slept {:%H:%M} to {:%H:%M}".format(*map(cr.datetime.fromtimestamp, (start, self.at)))

    def told(self):
        journal = self.run_dir / "journal.md"
        return [line.split(" ", 2)[2] for line in journal.read_text(encoding="utf-8").splitlines() if " slept " in line]

    def test_a_night_and_a_wait_hold_it_whatever_sleep_says_and_let_go_at_their_end(self):
        self.start(6, "--sleep")
        self.planned(step("s1"), wait("s2", cond="pr-merged", number=5))
        self.wake()
        for sid, ends in (("s1", self.meanwhile), ("s2", lambda: self.pulls.update({(BACKEND, 5): "MERGED"}))):
            with self.subTest(sid=sid):
                self.kernel32.asked.clear()

                def meanwhile():
                    self.assertEqual([HOLD], self.kernel32.asked)
                    ends()
                self.meanwhile = meanwhile
                self.run_step(sid)
                self.assertEqual([HOLD, RELEASE], self.kernel32.asked)

    def test_a_waiter_that_crashes_lets_go_and_one_on_a_low_battery_holds_nothing(self):
        self.launched()
        self.stopped_waiter()
        self.assertEqual([HOLD, RELEASE], self.kernel32.asked)
        self.kernel32.asked.clear()
        self.kernel32.line, self.kernel32.percent = 0, 5
        self.stopped_waiter()
        self.assertEqual([], self.kernel32.asked)

    def test_the_listener_holds_it_only_while_a_step_is_at_work(self):
        self.launched()
        cr._note(self.run_dir, "s1", **cr._process(os.getpid()))
        self.assertTrue(cr._busy(self.run_dir))
        self.meanwhile = lambda: self.main("stop", "--run", self.run_name)
        self.listen()
        self.assertEqual([HOLD, RELEASE], self.kernel32.asked)
        self.table.pop(os.getpid())
        self.assertFalse(cr._busy(self.run_dir))

    def test_a_sleep_is_told_once_by_the_waiter_and_the_listener_together(self):
        self.launched(wait("s1", cond="pr-merged", number=5))
        said, start = [], self.at

        def slept():
            if not said:
                said.append(self.slept_for(51))
            else:
                self.pulls[(BACKEND, 5)] = "MERGED"
        self.meanwhile = slept
        self.run_step()
        self.assertEqual(said, self.told())
        # The listener's own last look was seconds before the waiter's, and its next one seconds after.
        self.assertEqual(3090, cr._told_slept(self.run_dir, [(start - 10, self.at + 20)]))
        self.assertEqual(said, self.told())
        cr._told_slept(self.run_dir, [(self.at + 60, self.at + 660)])
        self.assertEqual(2, len(self.told()))
        self.assertEqual(2, len(cb.load(self.run_dir, "slept.json", list)))

    def test_what_stands_is_not_counted_over_a_sleep_and_keeps_what_it_stood_before(self):
        self.start()
        at = cb.moment("2026-12-26T03:41:00+05:00")
        ago = lambda minutes: (at - timedelta(minutes=minutes)).isoformat()  # noqa: E731
        woken = (at + timedelta(minutes=53)).isoformat(timespec="milliseconds")
        cb.save(
            self.run_dir,
            "stands.json",
            {
                "s1 A1": {"since": ago(25), "looked": ago(20), "seen": ago(1), "told": False},
                "load": {"since": None, "looked": woken, "seen": woken, "told": False}})
        cr._told_slept(self.run_dir, [(at.timestamp(), at.timestamp() + 51 * 60)])
        stands = cb.load(self.run_dir, "stands.json")
        # Twenty minutes looked at before the sleep are twenty after it.
        self.assertEqual(
            [timedelta(minutes=31), timedelta(minutes=50)],
            [cb.moment(stands["s1 A1"][key]) - at for key in ("looked", "seen")])
        self.assertEqual({"since": None, "looked": woken, "seen": woken, "told": False}, stands["load"])

    def test_an_executor_watched_for_hours_is_silent_only_for_what_it_was_awake(self):
        self.start()
        clock = [cb.moment("2026-12-26T03:41:00+05:00")]
        wrote = (clock[0] - timedelta(minutes=5)).isoformat(timespec="milliseconds")
        cb.save(
            self.run_dir,
            "stands.json",
            {"s1 A1": {
                "since": wrote,
                "looked": (clock[0] - timedelta(hours=2)).isoformat(),
                "seen": clock[0].isoformat(),
                "told": False}})
        cr._told_slept(self.run_dir, [(clock[0].timestamp(), clock[0].timestamp() + 51 * 60)])
        found = {"s1 A1": (wrote, cb.SILENT, "s1 A1 has written nothing")}
        with mock.patch.object(cb, "_standing", return_value=found), mock.patch.object(cb, "now", lambda: clock[0]):
            told = []
            # The first look as the machine wakes, and then one a minute, as the listener makes them.
            for minutes in (51, *[1] * 25):
                clock[0] += timedelta(minutes=minutes)
                told.append(cb.stands(self.run_dir))
        self.assertEqual([None] * 25 + ["stands: s1 A1 has written nothing, for 30 min"], told)

    def test_the_listener_tells_a_sleep_before_it_judges_what_stands(self):
        self.start()
        said, seen = [], []
        self.meanwhile = lambda: said.append(self.slept_for(51))

        def stands(directory):
            if said:
                seen.append(self.told())
                return "stands: something"
        with mock.patch.object(cr, "stands", stands), mock.patch.object(cr, "GLANCE", 60), \
                mock.patch.object(cr, "HEED", 60), mock.patch.object(cr, "free_change", return_value=None):
            self.assertEqual((0, "stands: something"), self.listen())
        self.assertEqual([said[:1]], seen)

    def test_a_waits_limit_moves_by_what_the_machine_slept(self):
        clock = [dr.now()]
        until = (clock[0] + timedelta(minutes=30)).isoformat()
        self.launched(wait("s1", cond="pr-merged", number=5, until=until))

        def meanwhile():
            if len(self.slept) == 1:
                self.slept_for(51)
                clock[0] += timedelta(minutes=51)
            else:
                clock[0] += timedelta(minutes=10)
        self.meanwhile = meanwhile
        with mock.patch.object(cr, "now", lambda: clock[0]):
            self.run_step()
        # Thirty minutes awake, in tens, after the sleep.
        self.assertEqual(4, len(self.slept))
        self.assertEqual([f"s1 failed: pr-merged had not come by {until}"], self.absorb())

    def test_a_sleep_that_cannot_be_kept_ends_no_wait(self):
        self.launched()
        with mock.patch.object(cr, "_tell_slept", side_effect=cr.Refusal("a lock is held")):
            self.assertEqual(600, cr._told_slept(self.run_dir, [(0, 600)]))


class TheSyncWorkflow(Runs):
    """sync.yml dispatched where a sync waits on a fix that closed, or its schedule is overdue, once."""

    def setUp(self):
        super().setUp()
        self.tip, self.runs, self.sent, self.named, self.refs, self.prs = TIP, [], [], [], {}, {}
        self.put(self.root / "targets.json", json.dumps([{"repo": f"o/{name}"} for name in (HARNESS, BACKEND, ADMIN)]))
        self.put(
            self.parent / ".private" / "harness-targets.json",
            json.dumps([{"repo": f"o/{FRONTEND}", "checks": ["build"], "config": {"repo": f"o/{FRONTEND}"}}]))
        patch = mock.patch.object(cr, "_gh", self.gh)
        patch.start()
        self.addCleanup(patch.stop)

    def gh(self, repo, *argv):
        refs = self.refs.setdefault(repo.name, [])
        if argv[1:] == (f"repos/{repo.slug}/commits/main", "--jq", ".sha"):
            return self.tip + "\n"
        if argv[:2] == ("api", f"repos/{repo.slug}/git/matching-refs/harness/sync-hold/"):
            return "".join(f"{ref}\n" for ref in refs)
        if argv[:2] == ("api", f"repos/{repo.slug}/git/refs"):
            refs.append(argv[3].removeprefix("ref="))
            return ""
        if argv[:3] == ("api", "-X", "DELETE"):
            refs.remove(argv[3].removeprefix(f"repos/{repo.slug}/git/"))
            return ""
        if argv[:2] == ("pr", "list"):
            return json.dumps(self.prs.get(repo.name, []))
        if argv[:2] == ("run", "list"):
            listed = isinstance(self.runs, list)
            return json.dumps([{"event": "schedule", **run} for run in self.runs] if listed else self.runs)
        self.assertEqual(("workflow", "run", "sync.yml", "--repo", f"o/{HARNESS}", "--ref", "main"), argv[:7])
        self.sent.append(self.tip)
        self.named.append(argv[7:])
        return ""

    def due(self):
        return cr.sync_due(self.run_dir)

    def held_night(self):
        """A night in the backend that hands back two syncs: one until a later sync from the fixed main, one until its
        fix closes and a night takes the same head again."""
        self.launched()

        def meanwhile():
            name = self.night(ended="night-end")
            path = self.parent / BACKEND / "artifacts" / "dispatch" / name / "state.json"
            state = json.loads(path.read_text(encoding="utf-8"))
            held = {"kind": "sync", "status": "closed", "closed_from": "handed-back"}
            state["groups"] = {
                "sync-71": {**held, "pr": 71, "held": {"until": "superseded", "issues": ["#7"]}},
                "sync-72": {**held, "pr": 72, "held": {"until": "closed", "issues": ["#8"]}}}
            self.put(path, json.dumps(state))
            self.table.pop(CHILD, None)
        self.meanwhile = meanwhile
        self.run_step()
        self.absorb()

    def test_a_sync_held_for_a_fix_is_cut_again_once_when_the_fix_closes(self):
        self.held_night()
        self.assertEqual(
            {f"{BACKEND}#71": {
                "repo": BACKEND,
                "pr": 71,
                "issues": [f"o/{BACKEND}#7"],
                "night": cb.load(self.run_dir, "s1.result.json")["run"],
                "dispatched": None}},
            cb.load(self.run_dir, "syncs.json"))
        self.runs = [{"status": "completed", "createdAt": ago(1), "headSha": OLD}]
        self.issue(BACKEND, 7)
        self.assertIsNone(self.due())
        self.issue(BACKEND, 7, is_open=False)
        self.assertEqual(
            f"sync: dispatched sync.yml on main aaaaaaa: {BACKEND}#71 waited on o/{BACKEND}#7, closed",
            self.due())
        self.assertIsNone(self.due())
        # Main moves on while the stale sync is still open: the schedule's run takes it, not another dispatch.
        self.tip = "c" * 40
        self.assertIsNone(self.due())
        self.assertEqual([TIP], self.sent)
        # The new sync's opening closed the stale one, which is forgotten.
        self.pulls[(BACKEND, 71)] = "CLOSED"
        self.assertIsNone(self.due())
        self.assertEqual({}, cb.load(self.run_dir, "syncs.json"))

    def test_an_overdue_schedule_dispatches_once(self):
        self.start()
        self.runs = [{"status": "completed", "createdAt": ago(4), "headSha": OLD}]
        self.assertIsNone(self.due())
        self.runs = [
            {"status": "completed", "createdAt": ago(6), "headSha": OLD},
            {"status": "completed", "createdAt": ago(10), "headSha": OLD}]
        said = self.due()
        self.assertRegex(said, r"^sync: dispatched sync\.yml on main aaaaaaa: main moved and no run started since ")
        # GitHub may list the dispatched run only later: what was sent for the tip is not sent again.
        self.assertIsNone(self.due())
        self.assertEqual([TIP], self.sent)
        self.assertEqual(TIP, cb.load(self.run_dir, "sync.json")["tip"])

    def test_the_copies_pull_request_asks_for_a_night_once_a_head_where_none_is_ahead(self):
        said = f"copies: {HARNESS}#80 refreshes targets/, and no night is ahead there"
        self.runs = [{"status": "completed", "createdAt": ago(1), "headSha": TIP}]
        self.start()
        self.assertIsNone(self.due())
        self.copies = [COPIES]
        self.planned(step("s1", HARNESS))
        self.assertIsNone(self.due(), "the night ahead lands it")
        self.wake()
        self.assertIsNone(self.due(), "the night running lands it")
        with mock.patch.object(cr, "plan", lambda _directory: [step("s1", HARNESS, status="done")]):
            self.assertEqual(said, self.due())
            self.assertIsNone(self.due(), "said once for a head")
            self.copies = [{**COPIES, "oid": "e" * 40}]
            self.assertEqual(said, self.due())

    def test_a_harness_outside_the_scope_or_on_pause_is_asked_for_no_night(self):
        self.copies, harness = [COPIES], cb.repositories([HARNESS])[0]
        self.start(6, "--repos", f"{BACKEND},{ADMIN}")
        self.assertIsNone(cr.copies_due(self.run_dir, harness))
        with mock.patch.object(cr, "scope", lambda _directory: [HARNESS]):
            with mock.patch.object(cr, "paused", lambda _steps: {HARNESS: None}):
                self.assertIsNone(cr.copies_due(self.run_dir, harness))
            self.assertIsNotNone(cr.copies_due(self.run_dir, harness))

    def test_a_run_waiting_running_or_made_for_mains_tip_dispatches_none(self):
        self.held_night()
        self.issue(BACKEND, 7, is_open=False)
        for runs in (
            [{"status": "queued", "createdAt": ago(9), "headSha": OLD}],
            [{"status": "in_progress", "createdAt": ago(9), "headSha": OLD}],
            [{"status": "completed", "createdAt": ago(9), "headSha": TIP}]
        ):
            with self.subTest(runs=runs):
                self.runs = runs
                self.assertIsNone(self.due())
        self.assertEqual([], self.sent)

    def test_a_kept_sync_that_does_not_read_holds_back_no_overdue_dispatch(self):
        self.held_night()
        self.runs = [{"status": "completed", "createdAt": ago(9), "headSha": OLD}]
        with mock.patch.object(cr, "_pull", side_effect=cr.Refusal("no network")):
            self.assertRegex(self.due(), r"^sync: dispatched sync\.yml on main aaaaaaa: main moved and no run started")
        # Kept, and judged again at a later pass.
        self.assertEqual([f"{BACKEND}#71"], list(cb.load(self.run_dir, "syncs.json")))

    def paused_until(self, days, *repos):
        until = (cb.now() + timedelta(days=days)).isoformat()
        self.planned(
            wait("s1", None, "date", until=until, status="pending"),
            *(step(f"s{at}", repo, after=["s1"]) for at, repo in enumerate(repos, 2)))
        self.wake()

    def kept(self):
        return cb.load(cb.conduct_dir(), "holds.json")

    def test_a_pause_marks_its_targets_and_its_end_starts_one_sync_for_them_by_name(self):
        self.start()
        self.runs = [{"status": "completed", "createdAt": ago(1), "headSha": TIP}]
        self.paused_until(10, BACKEND, FRONTEND)
        self.assertIsNone(self.due())
        [mark] = self.refs[BACKEND]
        self.assertRegex(mark, r"\Arefs/harness/sync-hold/\d+\Z")
        self.assertEqual([], self.refs[HARNESS])
        self.assertIsNone(self.due())
        self.assertEqual([mark], self.refs[BACKEND])
        self.assertEqual([], self.sent)
        self.planned({**cb.plan(self.run_dir)[0]}, step("s2", BACKEND), step("s3", FRONTEND))
        # A mark GitHub does not take away starts nothing yet, and its target is tried again.
        with mock.patch.object(cr, "_set_hold", side_effect=cr.Refusal("HTTP 502")):
            self.assertIsNone(self.due())
        self.assertEqual(
            f"sync: dispatched sync.yml for {BACKEND}, {FRONTEND}: the pause there ended",
            self.due())
        # The run is public: a private target is its place in the list.
        self.assertEqual([("-f", f"targets=o/{BACKEND}, private target 1")], self.named)
        self.assertEqual(([], [], {}), (self.refs[BACKEND], self.refs[FRONTEND], self.kept()))
        self.assertIsNone(self.due())

    def test_a_mark_ends_with_the_pause_or_within_two_days_and_is_set_again_in_time(self):
        self.start()
        self.paused_until(10, BACKEND)
        self.runs = [{"status": "completed", "createdAt": ago(1), "headSha": TIP}]
        self.due()
        [first] = self.refs[BACKEND]
        self.assertLessEqual(int(first.rpartition("/")[2]), (cb.now() + cr.HOLD_FOR).timestamp())
        cb.save(cb.conduct_dir(), "holds.json", {BACKEND: (cb.now() + timedelta(hours=23)).isoformat()})
        with mock.patch.object(cr, "HOLD_FOR", timedelta(days=3)):
            self.due()
        [again] = self.refs[BACKEND]
        self.assertGreater(again, first)

    def test_a_pause_that_starts_no_run_there_beside_it_and_one_that_is_over_are_none(self):
        until = lambda days: (cb.now() + timedelta(days=days)).isoformat()  # noqa: E731
        late, past = wait("s1", None, "date", until=until(3), status="running"), wait(
            "s2",
            None,
            "date",
            until=until(-1))
        nights = [step("s3", after=["s1"]), step("s4", FRONTEND, after=["s2"]), step("s5", ADMIN)]
        self.assertEqual([BACKEND], list(cb.paused([late, past, *nights])))
        self.assertEqual({}, cb.paused([late, past, *nights, step("s6", status="running")]))
        self.assertEqual({}, cb.paused([{**late, "status": "done"}, *nights[:1]]))

    def test_a_sync_put_off_for_the_hour_is_started_once_the_hour_is_over(self):
        self.start(6, "--repos", f"{BACKEND},{ADMIN}")
        self.runs = [{"status": "completed", "createdAt": ago(0.5), "headSha": TIP}]
        opened = lambda hours, sha: [{"headRefName": f"chore/harness-sync-{sha[:7]}", "createdAt": ago(hours)}]  # noqa: E731
        self.prs = {BACKEND: opened(1, OLD), ADMIN: opened(5, OLD)}
        self.assertIsNone(self.due())
        self.runs = [{"status": "completed", "createdAt": ago(1.2), "headSha": TIP}]
        self.prs = {BACKEND: opened(1.5, OLD), ADMIN: opened(5, OLD)}
        self.assertIn(f"for {BACKEND}: the last run found a sync there under an hour old", self.due())
        self.assertEqual([("-f", f"targets=o/{BACKEND}")], self.named)
        self.assertIsNone(self.due())

    def test_a_start_for_named_targets_does_not_stand_for_the_overdue_schedule(self):
        self.start()
        self.runs = [
            {"status": "completed", "createdAt": ago(1), "headSha": TIP, "event": "workflow_dispatch"},
            {"status": "completed", "createdAt": ago(6), "headSha": OLD}]
        self.assertIn("main moved and no run started since", self.due())
        self.assertEqual([()], self.named)

    def test_a_named_start_at_the_commit_of_this_runs_own_is_not_taken_for_it(self):
        self.start(6, "--repos", BACKEND)
        cb.save(self.run_dir, "sync.json", {"tip": TIP, "at": ago(2)})
        dispatched = lambda hours: {  # noqa: E731
            "status": "completed",
            "createdAt": ago(hours),
            "headSha": TIP,
            "event": "workflow_dispatch"}
        # The named one is newer, and by its hour the sync this run's own start met was over an hour old.
        self.runs = [dispatched(1.1), dispatched(2)]
        self.prs = {BACKEND: [{"headRefName": f"chore/harness-sync-{OLD[:7]}", "createdAt": ago(2.5)}]}
        self.assertIn("the last run found a sync there under an hour old", self.due())
        self.assertEqual([("-f", f"targets=o/{BACKEND}")], self.named)

    def test_a_target_of_neither_list_is_not_named(self):
        with self.assertRaisesRegex(cb.Refusal, "is no target of the sync"):
            cb.sync_name(cb.Repo("example-backend", self.parent, "o/example-backend"))

    def test_a_read_that_fails_dispatches_nothing(self):
        self.start()
        self.runs = [{"status": "completed", "createdAt": ago(9), "headSha": OLD}]
        for tip, runs in (("main", self.runs), (TIP, {"runs": []}), (TIP, [{"status": "completed"}])):
            with self.subTest(tip=tip, runs=runs):
                self.tip, self.runs = tip, runs
                self.assertRaises(cr.Refusal, self.due)
        self.assertEqual([], self.sent)


# A session that takes the prompt, opens a night in the directory it was started in and leaves its result there.
SESSION = """import datetime, json, os, pathlib, sys
prompt = sys.stdin.read()
now = datetime.datetime.now().astimezone()
night = pathlib.Path("artifacts/dispatch") / now.strftime("%Y%m%d-%H%M%S")
night.mkdir(parents=True)
(night / "state.json").write_text(json.dumps({"conducted": "--conducted" in prompt, "started": now.isoformat()}))
(night / "result.json").write_text(json.dumps({**json.loads(os.environ["NIGHT"]), "run": night.name}))
print(json.dumps({"is_error": False, "result": prompt}))
"""


class ARedMainsNextTry(Runs):
    """main-red-retry.yml started for a try that is due in a private target, once."""

    TRY = "#7 try 1 of 3 after attempt 2 of run 41"

    def setUp(self):
        super().setUp()
        self.private, self.asked, self.sent, self.refused = {BACKEND: "true", ADMIN: "true"}, [], [], None
        self.answer_due = (0, f"due: {self.TRY}\n", "")
        for name, value in (("_gh", self.gh), ("_child", self.child), ("git_bash", lambda: "/bin/bash")):
            patch = mock.patch.object(cr, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.start(6, "--repos", f"{BACKEND},{ADMIN}")

    def red(self, **more):
        self.issue(BACKEND, 7, title="main is red: ci", **more)
        cb.survey(self.run_dir)

    def gh(self, repo, *argv):
        if argv == ("api", f"repos/{repo.slug}", "--jq", ".private"):
            return self.private[repo.name] + "\n"
        self.assertEqual(("workflow", "run", "main-red-retry.yml", "--repo", repo.slug, "--ref", "main"), argv)
        if self.refused:
            raise cr.Refusal(self.refused)
        self.sent.append(repo.name)
        return ""

    def child(self, argv, cwd):
        self.asked.append(argv[-2:])
        return self.answer_due

    def passed(self):
        cr.retry_reds(self.run_dir)
        return self.sent

    def log(self):
        return (self.run_dir / "listener.log").read_text(encoding="utf-8")

    def test_a_due_try_starts_the_workflow_once_and_the_next_one_again(self):
        self.red()
        self.assertEqual([BACKEND], self.passed())
        self.assertEqual([[f"o/{BACKEND}", cr.RETRY_SCRIPT.as_posix()]], self.asked)
        self.assertIn(f"retry {BACKEND}: dispatched main-red-retry.yml: {self.TRY}", self.log())
        self.assertEqual([BACKEND], self.passed(), "the same try is not started again")
        self.answer_due = (0, "#7: try 2 of 3 is not due yet\n", "")
        self.assertEqual([BACKEND], self.passed())
        self.answer_due = (0, "due: #7 try 2 of 3 after attempt 3 of run 41\n", "")
        self.assertEqual([BACKEND, BACKEND], self.passed())

    def test_nothing_due_starts_nothing(self):
        self.red()
        for said in ("#7: try 1 of 3 is not due yet", "#7: no try left", "#7: closed since it was listed"):
            with self.subTest(said):
                self.answer_due = (0, said + "\n", "")
                self.assertEqual([], self.passed())

    def test_only_an_open_red_main_in_a_private_target_is_asked_about(self):
        self.issue(BACKEND, 8)
        self.red(is_open=False)
        self.assertEqual([], self.passed())
        self.private[BACKEND] = "false"
        self.red()
        self.assertEqual([], self.passed())
        self.assertEqual([], self.asked)

    def test_a_target_that_fails_is_logged_and_holds_back_no_other(self):
        self.issue(ADMIN, 9, title="main is red")
        self.red()
        self.refused = "no workflow_dispatch trigger"
        self.assertEqual([], self.passed())
        self.assertIn(f"retry {ADMIN}: no workflow_dispatch trigger", self.log())
        self.refused = None
        self.assertEqual({BACKEND, ADMIN}, set(self.passed()), "neither was kept as started")
        self.answer_due = (1, "", "::error::#7 could not be read")
        self.assertEqual(2, len(self.passed()))
        self.assertIn(f"retry {BACKEND}: retry.sh --due in o/{BACKEND} exited 1", self.log())

    def looks(self, limited):
        """What one pass of the listener asked `retry_reds` for."""
        looks = []
        self.meanwhile = lambda: self.main("stop", "--run", self.run_name)
        with mock.patch.object(cr, "_stale", lambda directory: []), \
                mock.patch.object(cr, "sync_due", lambda directory: None), \
                mock.patch.object(gh_limit, "held", lambda: limited), \
                mock.patch.object(cr, "retry_reds", looks.append):
            self.assertEqual((0, "ended listen: the run is stopped or closed"), self.helper("listen"))
        return looks

    def test_a_pass_of_the_listener_looks_once_and_goes_on(self):
        self.assertEqual([self.run_dir], self.looks(limited=None))

    def test_a_pass_under_githubs_limit_does_not_look(self):
        self.assertEqual([], self.looks(limited="90 % used"))

    def test_the_line_runs_the_script_with_the_repository_and_due(self):
        with mock.patch.object(cr, "RETRY_SCRIPT", self.parent / "retry.sh"), \
                mock.patch.object(cr, "_child", db._child), mock.patch.object(cr, "git_bash", db.git_bash):
            self.put(self.parent / "retry.sh", 'echo "due: $GH_REPO $*"\n')
            self.assertEqual([f"o/{BACKEND} --due"], cr._tries_due(cb.repositories([BACKEND])[0]))


@unittest.skipUnless(os.name == "nt", "the conductor's processes are Windows'")
class ARealChild(Runs):
    def test_a_started_session_is_watched_to_its_end_and_its_night_read(self):
        session = self.put(self.parent / "session.py", SESSION)
        claude = self.put(self.parent / "claude.cmd", f'@"{sys.executable}" "{session}"\n')
        self.launched()
        with mock.patch.object(cr, "SPAWN", subprocess.Popen), mock.patch.object(cr, "SLEEP", time.sleep), \
                mock.patch.object(cr, "LOOK", 0.1), mock.patch.object(cr, "path_which", lambda _name: str(claude)), \
                mock.patch.object(conduct_watch, "created", CREATED), \
                mock.patch.dict(os.environ, {"NIGHT": json.dumps({**NIGHT, "merged": []})}):
            self.run_step()
            self.assertIsInstance(self.entry()["started"], float)
        self.assertIn(f"s1 done: {BACKEND}, night", self.absorb()[0])


class AfterAStop(Runs):
    def resume(self):
        code, said = self.helper("resume")
        self.assertEqual(0, code, said)
        return said.splitlines()

    def left(self, sid, repo, pid, started=7000.0, **fields):
        """A step whose waiter is gone, with its child's pid on record."""
        entries = cb.load(self.run_dir, "children.json")
        entries[sid].update(repo=repo, pid=pid, started=started, launched="2026-12-01T00:00:00+00:00", **fields)
        cb.save(self.run_dir, "children.json", entries)

    def test_resume_rewaits_live_child(self):
        self.launched()
        self.left("s1", BACKEND, 71)
        self.table[71] = 7000.0
        self.assertEqual(["rewait s1"], self.resume())
        self.meanwhile = lambda: self.table.pop(71)
        self.run_step()
        self.assertEqual([], self.spawned)

    def test_alive_needs_pid_and_start_time(self):
        self.launched()
        self.left("s1", BACKEND, 71)
        # The machine restarted and gave the child's pid to something else.
        self.table[71] = 9000.0
        self.issue(BACKEND, 1)
        self.tasks(BACKEND, task_row(1))
        self.assertEqual(["relaunch s1"], self.resume())

    def test_a_dead_night_absorbed_again_after_a_restart_adds_its_tokens_once(self):
        self.launched()
        self.run_step()
        self.envelope(usage={"input_tokens": 5, "output_tokens": 2}, total_cost_usd=0.5)
        self.assertIn("s1 relaunch: no result", self.absorb()[0])
        self.assertEqual(["done s1"], self.resume())
        self.assertIn("s1 done: no result", self.absorb()[0])
        self.assertEqual([5, 2, 0.5], self.entry()["tokens"])

    def test_a_night_launched_again_adds_what_its_second_child_spent(self):
        self.launched()
        for spent in (5, 10):
            self.run_step()
            self.envelope(usage={"input_tokens": 5, "output_tokens": 2})
            self.absorb()
            self.assertEqual(spent, self.entry()["tokens"][0])

    def test_resume_relaunches_only_what_github_says_is_unfinished(self):
        self.launched(step("s1"), step("s2", ADMIN), step("s3", FRONTEND), pairs=12)
        for sid, repo in (("s1", BACKEND), ("s2", ADMIN), ("s3", FRONTEND)):
            self.left(sid, repo, 70 + int(sid[1]))
            self.issue(repo, 1, is_open=repo != ADMIN)
            self.tasks(repo, task_row(1))
        self.night(FRONTEND, ended="night-end", merged=[])
        self.assertEqual(["relaunch s1", "done s2", "done s3"], self.resume())
        self.assertEqual(
            [f"s2 done: no result, and GitHub shows nothing left for a night in {ADMIN}"],
            self.absorb("s2"))
        self.assertIn("s3 done", self.absorb("s3")[0])
        self.run_step("s1")
        self.assertEqual([self.parent / BACKEND], [child["cwd"] for child in self.spawned])
        self.assertNotIn("deaths", self.entry("s1"))

    def test_a_night_cut_short_at_its_last_issue_or_its_sync_is_unfinished(self):
        self.launched(step("s1"), step("s2", ADMIN))
        self.left("s1", BACKEND, 71)
        self.left("s2", ADMIN, 72)
        self.issue(BACKEND, 1)
        self.tasks(BACKEND, in_progress=["| A1 | 1 | Fix it | `fix/it` | started |"])
        self.night(report=False)
        self.syncs.add(ADMIN)
        self.assertEqual(["relaunch s1", "relaunch s2"], self.resume())

    def test_a_night_cut_short_after_its_last_merge_is_unfinished(self):
        self.launched()
        self.left("s1", BACKEND, 71)
        self.issue(BACKEND, 1, is_open=False)
        self.tasks(BACKEND, in_progress=["| A1 | 1 | Fix it | `fix/it` | started |"])
        self.night(report=False)
        self.assertEqual(["relaunch s1"], self.resume())

    def test_a_step_wake_started_and_no_waiter_ran_is_launched(self):
        self.launched(step("s1"), wait("s2", cond="date", until="2020-01-01"))
        self.issue(BACKEND, 1)
        self.assertEqual(["relaunch s1", "rewait s2"], self.resume())
        self.run_step()
        self.assertEqual(1, len(self.spawned))

    def test_every_open_question_is_asked_again(self):
        self.start()
        self.ask("One?")
        self.ask("Two?")
        self.assertEqual(["ask Q1", "ask Q2"], self.wake())
        self.answer("Q1")
        self.assertEqual(["none: waits on the owner for Q2"], self.wake())
        self.assertEqual(["nothing was running"], self.resume())
        self.assertEqual(["ask Q2"], self.wake())


class Limited(Runs):
    """The conductor under GitHub's hourly limit, over a scratch log written as `gh_limit.note` writes it."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"GH_LIMIT_DIR": str(self.parent / "gh-limit")}))
        self.reset = int(time.time()) + 1500

    def spend(self, share, who="pr-checks.sh", count=3):
        gh_limit.note(who, count, "core", 50 * share, 5000, self.reset)

    def refill(self):
        for path in (self.parent / "gh-limit").glob("*.log"):
            path.unlink()


class NothingNewStartsOnASpentLimit(Limited):
    def test_no_night_starts_until_the_reset_and_the_owner_is_told_once(self):
        self.start()
        self.planned(step("s1"))
        self.spend(100)
        self.spend(100, "viewer", 9)
        told, held = self.wake()
        self.assertEqual(
            "limit: tell the owner, once: GitHub's hourly API limit is spent until "
            f"{gh_limit.clock(self.reset)}, asked most by viewer 9, pr-checks.sh 3; the run goes on by itself "
            "then, and no new sign-in is needed",
            told)
        self.assertEqual(f"none: s1 could start, but {gh_limit.word(self.reset)}", held)
        self.assertEqual([held], self.wake())
        # It passes by itself, so it wakes nobody.
        self.assertEqual([], cb.rebalance(self.run_dir))
        self.assertIsNone(cb.free_change(self.run_dir))
        self.refill()
        self.assertEqual([f"launch s1 {BACKEND} --pairs 4"], self.wake())

    def test_a_limit_nearly_spent_holds_a_night_and_tells_nobody(self):
        self.start()
        self.planned(step("s1"))
        self.spend(94)
        self.assertEqual(["s1"], cb.rebalance(self.run_dir))
        self.spend(95)
        self.assertEqual([f"none: s1 could start, but {gh_limit.held()}"], self.wake())
        self.assertRegex(gh_limit.held(), "is 95 % used until")

    def test_with_nothing_running_it_waits_and_neither_surveys_nor_ends(self):
        self.start()
        self.spend(96)
        with mock.patch.object(cb, "survey", side_effect=AssertionError("asked GitHub")), \
                mock.patch.object(cb, "minutes", side_effect=AssertionError("asked GitHub")):
            self.assertEqual([f"none: {gh_limit.held()}"], self.wake())

    def test_a_merge_is_still_read_until_the_limit_is_spent(self):
        self.start()
        with mock.patch.object(cb, "automerge_again", return_value=["Q1 answered"]) as merges:
            self.spend(99)
            self.assertIn("Q1 answered", self.wake())
            self.spend(100)
            self.assertNotIn("Q1 answered", self.wake())
        self.assertEqual(1, merges.call_count)

    def test_status_names_the_first_three_that_asked(self):
        self.start()
        for who, count in (("a", 1), ("b", 4), ("c", 3), ("d", 2)):
            self.spend(20, who, count)
        self.assertIn(
            f"github limit: core 1000 of 5000 (20 %) until {gh_limit.clock(self.reset)}; asked most in the "
            "last hour: b 4, c 3, d 2",
            self.main("status", "--run", self.run_name)[1].splitlines())

    def test_a_window_that_ends_while_the_owner_is_told_leaves_a_time_and_no_null(self):
        self.start()
        with mock.patch.object(gh_limit, "met", side_effect=[self.reset, None, None]):
            self.assertRegex(cb.note_limit(self.run_dir, None)[0], r"\Alimit: tell the owner, once: ")
        self.assertEqual(self.reset, cb.load(self.run_dir, "state.json")["limit_told"])
        self.assertIsNone(cb.limit_due(self.run_dir))

    def test_an_executor_idle_under_it_says_so(self):
        self.start()
        self.spend(97)
        why = cb.idle_seats(self.run_dir, [], {}, {})[0]["why"]
        self.assertEqual([(cb.LIMITED, gh_limit.held())], [(each["kind"], each["text"]) for each in why])


class AWaitUnderTheLimit(Limited):
    def test_a_condition_on_github_is_not_read_and_its_refusals_are_no_misses(self):
        self.start()
        self.planned(wait("s1", cond="pr-merged", number=7))
        self.wake()
        read = []

        def condition(repo, cond):
            read.append(len(self.slept))
            if len(read) == 1:
                self.spend(100)
                raise cb.Refusal(gh_limit.word(self.reset))
            return "met"
        # Past the misses that would have ended it.
        self.meanwhile = lambda: self.refill() if len(self.slept) == 2 * cr.MISSES else None
        with mock.patch.object(cr, "condition", condition):
            self.assertEqual((0, "ended s1"), self.helper("run", "s1"))
        self.assertEqual([0, 2 * cr.MISSES], read)
        self.assertEqual({2 * cr.POLL}, set(self.slept[:-1]))
        entry = cb.load(self.run_dir, "children.json")["s1"]
        self.assertEqual("met", entry["outcome"])
        # No pass read it as still to come, so its end is no change that starts a night.
        self.assertNotIn("unmet", entry)


class TheListenerUnderTheLimit(Limited):
    probe, listen = AListener.probe, AListener.listen

    def setUp(self):
        super().setUp()
        self.probes = []
        for name, value in (("_probe", self.probe), ("sync_due", lambda directory: None)):
            self.enterContext(mock.patch.object(cr, name, value))
        self.start(6, "--repos", BACKEND)
        self.issue(BACKEND, 1)
        cb.survey(self.run_dir)
        cb.news(self.run_dir)

    def test_it_wakes_the_session_once_to_tell_and_once_to_go_on_and_asks_nothing_between(self):
        self.spend(100)
        self.assertRegex(self.listen()[1], r"\Alimit: tell the owner, once: ")
        self.wake()
        self.meanwhile = lambda: self.refill() if len(self.slept) == 3 else None
        self.assertEqual((0, "start: GitHub's hourly limit holds nothing back any more"), self.listen())
        self.assertEqual([], self.probes)
        self.wake()
        self.assertFalse(cb.load(self.run_dir, "state.json")["limit_held"])

    def test_past_the_first_threshold_it_reads_half_as_often(self):
        self.spend(80)
        self.meanwhile = lambda: self.issue(BACKEND, 2, updated="2026-12-02T00:00:00Z") if len(self.slept) == 2 else None
        self.assertEqual((0, "news"), self.listen())
        # Two pauses of POLL make one of its waits, and the third sleep is the settling.
        self.assertEqual([cr.POLL, cr.POLL, cr.SETTLE], self.slept)
        self.assertEqual(2, len(self.probes))


if __name__ == "__main__":
    unittest.main()
