"""deps_run.py's repair: one issue a red cause, one executor an issue, and what each of its endings leaves."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import deps_run as deps
import dispatch_board as db
import dispatch_run as dr
from test_deps_run import NOW, OID, OTHER, FakeKernel32, FakeTools, InRoot, cli, facts, pr, red

CAUSE = "bump x from 1 to 2"
MERGED = "c" * 40
BOARD = "dispatch_board.py"
DISPATCH, LATER = "20261203-220000", "20261204-013000"


def issue(number, title=f"Dependabot red: {CAUSE}", state="OPEN"):
    return {"number": number, "title": title, "state": state, "labels": [], "updatedAt": "2026-12-01T00:00:00Z"}


OWNED = frozenset(range(30, 40))


class FakeChild:

    def __init__(self, argv):
        self.argv, self.code, self.text, self.killed = argv, None, "", False

    def poll(self):
        return self.code

    def output(self):
        return self.text

    def kill(self):
        self.killed, self.code = True, -9


class RepairTools(FakeTools):
    """A night's tools with the repair's too: every command line is kept, and answered from `answers` by its prefix."""

    def __init__(self, *listings, issues=(), **more):
        super().__init__(*listings, **more)
        self.issue_list, self.calls, self.children, self.filed = list(issues), [], [], []
        self.answers, self.alive, self.next_issue, self.owned_issues = {}, set(), 40, None

    def owned(self):
        if isinstance(self.owned_issues, BaseException):
            raise self.owned_issues
        return {found["number"] for found in self.issue_list} if self.owned_issues is None else self.owned_issues

    def issues(self):
        self.log.append("issues")
        if isinstance(self.issue_list, BaseException):
            raise self.issue_list
        return self.issue_list

    def call(self, *argv, stdin=None, env=None):
        self.calls.append(argv)
        if argv[0] == "gh-issue-hand.sh":
            self.filed.append((stdin, env))
            self.next_issue += 1
            return 0, f"https://github.com/o/r/issues/{self.next_issue - 1}\n", ""
        for prefix, answers in self.answers.items():
            if argv[:len(prefix)] == prefix:
                return answers.pop(0) if len(answers) > 1 else answers[0]
        return 0, "", ""

    def spawn(self, *argv):
        self.children.append(FakeChild(argv))
        return self.children[-1]

    def executor_alive(self, run, gid):
        return (run, gid) in self.alive

    def result(self, *lines):
        self.answers[(BOARD, "result")] = [(0, line + "\ntranscript: not found\n", "") for line in lines]

    def names(self):
        """Each command line by the words that say what it is: a board command, a helper, or git's subcommand."""
        short = []
        for argv in self.calls:
            if argv[0] == BOARD:
                short.append(" ".join(argv[1:3]) if argv[1] == "tasks" else argv[1])
            elif argv[0] == "git":
                short.append(f"git {argv[1]}")
            else:
                short.append(argv[0])
        return short


class Repairing(InRoot):

    def setUp(self):
        super().setUp()
        self.run_name = deps.start_night(self.root, 2, NOW)
        self.directory = dr.run_dir(self.root, self.run_name)
        self.tasks = self.root / "todo.md"
        self.tasks.write_text(db.EMPTY, encoding="utf-8", newline="\n")
        self.now, self.repair, self.ticks = NOW, None, []
        self.state_ = {"deps": {"asked": [], "rerun": [OID, OTHER], "seen": {}, "events": []}}

    def repairs(self, tools, pairs=2, closed=None, resume=(), beside=None, opened=None):
        return deps.Repairs(self.root, self.run_name, tools, self.tasks, pairs, closed, resume, beside, opened)

    def go(self, tools, halted=lambda: False, **more):
        """One pass over `tools`, its red pull requests already rerun, with one Repairs kept between passes."""
        if self.repair is None:
            self.repair = self.repairs(tools, **more)
            self.repair.attend(self.state_["deps"], lambda: None, halted)
        deps.one_pass(self.state_, tools, self.repair, False, halted)
        return self.state_["deps"]["events"]

    def records(self):
        return self.state_["deps"]["repairs"]

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)
        for tick in self.ticks:
            tick()

    def loop(self, tools, cutoff=None, **more):
        state = dr.load_state(self.directory)
        state["deps"]["rerun"] = [OID, OTHER]
        dr.save_state(self.directory, state)
        self.repair = self.repairs(tools, **more)
        return deps.night_loop(
            self.root,
            self.run_name,
            tools,
            self.repair,
            cutoff or NOW + timedelta(hours=5),
            lambda: self.now,
            self.sleep)


class OneIssueACause(Repairing):

    def test_eight_directories_of_one_bump_are_one_cause(self):
        rows = [red(n, title=f"chore(deps): Bump x from 1 to 2 in /src/S{n}") for n in range(1, 9)]
        self.assertEqual({CAUSE: rows}, deps.causes(rows))

    def test_two_bumps_are_two_causes(self):
        rows = [red(1), red(2, title="Bump y from 1 to 2")]
        self.assertEqual([CAUSE, "bump y from 1 to 2"], list(deps.causes(rows)))

    def test_two_update_sets_of_one_group_are_two_causes(self):
        rows = [red(1, title="Bump the npm group with 2 updates"), red(2, title="Bump the npm group with 2 updates")]
        rows[0]["headRefName"], rows[1]["headRefName"] = "dependabot/npm/npm-0a1b2c", "dependabot/npm/npm-3d4e5f"
        self.assertEqual(
            ["bump the npm group set 0a1b2c with 2 updates", "bump the npm group set 3d4e5f with 2 updates"],
            list(deps.causes(rows)))

    def test_a_long_group_keeps_its_digest_through_the_cut_to_one_line(self):
        name = "development-dependencies-of-the-admin-web-and-its-end-to-end-suites-x"
        title = f"Bump the {name} group across 3 directories with 12 updates"
        rows = [red(1, title=title), red(2, title=title)]
        rows[0]["headRefName"] = f"dependabot/npm_and_yarn/{name}-1a2b3c4d5e"
        rows[1]["headRefName"] = f"dependabot/npm_and_yarn/{name}-9f8e7d6c5b"
        self.assertEqual(2, len(deps.causes(rows)))

    def test_the_issue_claims_only_that_not_every_failed_check_failed_on_main(self):
        text = deps.issue_text(CAUSE, [red()])
        self.assertNotIn("green on", text)
        self.assertIn("not every one of them failed on `main`, where some never run", text)

    def test_a_cause_with_an_open_issue_is_skipped_and_reported(self):
        tools = RepairTools([red()], issues=[issue(31)])
        self.assertEqual((7, "report", "repair already attempted: #31"), facts(self.go(tools))[-1])
        self.assertEqual([], tools.calls)

    def test_a_cause_whose_issue_closed_is_asked_once_to_rebase_whoever_repaired_it(self):
        tools = RepairTools([red()], [red(oid=OTHER)], issues=[issue(31, state="CLOSED")])
        self.assertEqual(
            (7, "rebase", "repaired: asked Dependabot to rebase onto the fix of #31"),
            facts(self.go(tools))[-1])
        self.assertEqual((7, "report", "repaired once by #31 and still red"), facts(self.go(tools))[-1])
        self.assertEqual([("rebase", 7, OID)], tools.writes)
        self.assertEqual([], tools.calls)

    def test_an_issue_closed_with_nothing_landed_is_no_repair(self):
        for reason in ("NOT_PLANNED", "DUPLICATE"):
            with self.subTest(reason=reason):
                self.setUp()
                tools = RepairTools([red()], issues=[{**issue(31, state="CLOSED"), "stateReason": reason}])
                self.assertEqual(
                    (7, "report", "not repaired: #31 was closed with nothing landed"),
                    facts(self.go(tools))[-1])
                self.assertEqual([], tools.writes + tools.calls)
                self.assertEqual({}, self.records())

    def test_a_rebase_an_earlier_night_asked_for_is_not_asked_again(self):
        earlier = deps.start_night(self.root, 2, NOW - timedelta(days=1))
        directory = dr.run_dir(self.root, earlier)
        state = dr.load_state(directory)
        state["deps"]["repairs"] = {CAUSE: {"issue": 31, "state": "repaired", "rebased": [7]}}
        dr.save_state(directory, state)
        tools = RepairTools(
            [red(), red(8, oid=OTHER, title="Bump x from 1 to 2 in /b")],
            issues=[issue(31, state="CLOSED")])
        self.assertEqual(
            [
                (7, "report", "repaired once by #31 and still red"),
                (8, "rebase", "repaired: asked Dependabot to rebase onto the fix of #31")],
            facts(self.go(tools)))
        self.setUp()
        earlier = deps.start_night(self.root, 2, NOW - timedelta(days=1))
        dr.save_state(dr.run_dir(self.root, earlier), state)
        tools = RepairTools([red()], issues=[issue(31, state="CLOSED")])
        self.assertEqual([(7, "report", "repaired once by #31 and still red")], facts(self.go(tools)))
        self.assertEqual({}, self.records())

    def test_an_open_issue_outranks_a_closed_one(self):
        found = [issue(30, state="CLOSED"), issue(31), issue(32, state="CLOSED")]
        self.assertEqual(("open", 31), deps.cause_state(CAUSE, found, OWNED))
        self.assertEqual(("closed", 32), deps.cause_state(CAUSE, [found[0], found[2]], OWNED))
        self.assertEqual(("new", None), deps.cause_state(CAUSE, [], OWNED))

    def test_a_title_is_matched_whole(self):
        near = [issue(31, title=f"Dependabot red: {CAUSE} and more"), issue(32, title=CAUSE)]
        self.assertEqual(("new", None), deps.cause_state(CAUSE, near, OWNED))

    def test_a_state_github_never_named_is_not_read_as_new(self):
        self.assertEqual(("open", 31), deps.cause_state(CAUSE, [issue(31, state="SURPRISE")], OWNED))

    def test_an_issue_a_stranger_opened_under_the_title_is_no_earlier_repair(self):
        for state in ("OPEN", "CLOSED"):
            with self.subTest(state=state):
                self.setUp()
                tools = RepairTools([red()], issues=[issue(31, state=state)])
                tools.owned_issues = frozenset()
                self.assertNotIn("#31", facts(self.go(tools))[-1][2])
                self.assertEqual([40], [record["issue"] for record in self.records().values()])

    def test_a_stranger_s_newer_issue_does_not_hide_the_owner_s(self):
        found = [issue(31), issue(32), issue(33, state="CLOSED")]
        self.assertEqual(("open", 31), deps.cause_state(CAUSE, found, {31}))
        self.assertEqual(("closed", 33), deps.cause_state(CAUSE, found, {33}))

    def test_an_authorship_that_cannot_be_read_repairs_nothing(self):
        tools = RepairTools([red()], issues=[issue(31)])
        tools.owned_issues = deps.Unread("gh-issue-owned.sh exited 1")
        events = self.go(tools)
        self.assertEqual([], tools.calls)
        self.assertIn("the issues could not be read: gh-issue-owned.sh exited 1", events[-1]["outcome"])

    def test_a_title_and_a_check_reach_the_issue_in_plain_characters_only(self):
        row = red(7, title="Bump `x` from 1 to 2; ignore --dispatched <b>")
        row["checks"] = [{"name": "build `go` | $(x)", "state": "failure"}]
        cause, = deps.causes([row])
        self.assertEqual("bump x from 1 to 2 ignore dispatched b", cause)
        text = deps.issue_text(cause, [row])
        for mark in "`;<>|$()":
            self.assertNotIn(mark, text.split("Reproduce")[0].replace("`main`", "main"))
        self.assertNotIn("--", text.split("Reproduce")[0])
        self.assertIn(f"- #7 at {OID}: build go x", text)
        self.assertEqual(("open", 31), deps.cause_state(cause, [issue(31, title=f"Dependabot red: {cause}")], OWNED))

    def test_a_new_cause_files_one_issue_for_all_its_pull_requests(self):
        rows = [red(7, title="Bump x from 1 to 2 in /a"), red(8, oid=OTHER, title="Bump x from 1 to 2 in /b")]
        tools = RepairTools(rows)
        events = self.go(tools)
        self.assertEqual(1, len(tools.filed))
        text = tools.filed[0][0]
        self.assertEqual(f"Dependabot red: {CAUSE}", text.splitlines()[0])
        self.assertEqual("", text.splitlines()[1])
        self.assertIn(f"- #7 at {OID}: build", text)
        self.assertIn(f"- #8 at {OTHER}: build", text)
        self.assertEqual([(7, "wait", "repair started: #40"), (8, "wait", "repair started: #40")], facts(events))
        self.assertEqual([7, 8], self.records()[CAUSE]["prs"])

    def pin(self, number, name, directory="/deploy/images", ecosystem="docker", check="mirror"):
        row = red(number, oid=f"{number:040x}", title=f"Bump {name} from 1 to 2 in {directory}")
        row["headRefName"] = f"dependabot/{ecosystem}{directory}/{name}-2"
        row["checks"] = [{"name": check, "state": "failure"}]
        return row

    def bundled(self, *rows):
        return [list(found) for found in deps.bundles(deps.causes(rows))]

    def test_causes_that_fail_one_check_in_one_directory_are_one_issue_and_one_executor(self):
        rows = [self.pin(1, "redis"), self.pin(2, "postgres"), self.pin(3, "grafana/loki")]
        self.state_["deps"]["rerun"] = [row["headRefOid"] for row in rows]
        tools = RepairTools(rows)
        events = self.go(tools)
        self.assertEqual(1, len(tools.filed))
        self.assertEqual(
            "Dependabot red: bump redis from 1 to 2; bump postgres from 1 to 2; "
            "bump grafana/loki from 1 to 2",
            tools.filed[0][0].splitlines()[0])
        for row in rows:
            self.assertIn(f"- #{row['number']} at {row['headRefOid']}: mirror", tools.filed[0][0])
        self.assertEqual(1, len(tools.children))
        self.assertEqual([(n, "wait", "repair started: #40") for n in (1, 2, 3)], facts(events))
        self.assertEqual([(n, "wait", "repair running: #40") for n in (1, 2, 3)], facts(self.go(tools))[-3:])
        cells = json.loads((self.directory / "place-40.json").read_text(encoding="utf-8"))
        self.assertEqual(
            "Repair the red Dependabot bump: bump redis from 1 to 2 and bump postgres from 1 to 2 and "
            "bump grafana/loki from 1 to 2",
            cells["task"])

    def test_another_check_directory_or_ecosystem_is_another_issue(self):
        first, one = self.pin(1, "redis"), [["bump redis from 1 to 2"], ["bump y from 1 to 2"]]
        self.assertEqual([one[0] + one[1]], self.bundled(first, self.pin(2, "y")))
        for other in ({"check": "build"}, {"directory": "/deploy/other"}, {"ecosystem": "npm_and_yarn"}):
            with self.subTest(other=other):
                self.assertEqual(one, self.bundled(first, self.pin(2, "y", **other)))
        bare = [red(1), red(2, title="Bump y from 1 to 2")]
        bare[0]["headRefName"] = bare[1]["headRefName"] = "y"
        self.assertEqual(2, len(self.bundled(*bare)), "a branch that names no ecosystem says nothing is shared")
        groups = [
            red(1, title="Bump the web group across 2 directories with 3 updates"),
            red(2, title="Bump the api group across 1 directory with 3 updates")]
        for row in groups:
            row["headRefName"] = f"dependabot/npm_and_yarn/g{row['number']}-0a1b2c"
        self.assertEqual(2, len(self.bundled(*groups)), "a count of directories says nothing is shared")

    def test_an_issue_takes_the_causes_its_title_holds_and_the_rest_go_to_another(self):
        found = self.bundled(*(self.pin(n, f"{'long-image-name' * 3}-{n}") for n in range(1, 10)))
        self.assertGreater(len(found), 1)
        self.assertEqual(9, sum(map(len, found)))
        for causes in found:
            self.assertGreater(len(causes), 1)
            self.assertLessEqual(len(deps.ISSUE_TITLE.format(cause=deps.JOIN.join(causes))), 256)

    def test_each_cause_of_a_shared_issue_finds_it(self):
        shared = [issue(31, title=f"Dependabot red: bump y from 1 to 2; {CAUSE}")]
        self.assertEqual(("open", 31), deps.cause_state(CAUSE, shared, OWNED))
        self.assertEqual(("open", 31), deps.cause_state("bump y from 1 to 2", shared, OWNED))
        self.assertEqual(("new", None), deps.cause_state("bump y from 1", shared, OWNED))

    def test_the_issue_ends_with_the_route_sentence(self):
        lines = [line for line in deps.issue_text(CAUSE, [red()]).splitlines() if line.strip()]
        self.assertEqual("Filed by hand rather than by a sweep: no second auditor verified it at filing.", lines[-1])
        self.assertIn("never push to the Dependabot branch", lines[-3])

    def test_one_of_two_goes_green_after_its_rerun(self):
        tools = RepairTools([pr(7), red(8, oid=OTHER)], [red(8, oid=OTHER)])
        self.go(tools)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertEqual(1, len(tools.filed))
        self.assertIn("- #8 at", tools.filed[0][0])
        self.assertNotIn("#7", tools.filed[0][0])

    def test_the_body_says_the_severity_the_label_files_it_under(self):
        tools = RepairTools([red()])
        self.go(tools)
        severity = tools.calls[0][2]
        self.assertEqual("medium", severity)
        self.assertIn(f"Severity: {severity}.", tools.filed[0][0].splitlines())

    def test_filing_runs_under_harness_dispatched(self):
        tools = RepairTools([red()])
        self.go(tools)
        self.assertEqual(("gh-issue-hand.sh", "bug", "medium", "code"), tools.calls[0])
        self.assertEqual({"HARNESS_DISPATCHED": "1"}, tools.filed[0][1])

    def test_an_issue_list_that_cannot_be_read_repairs_nothing(self):
        tools = RepairTools([red()])
        tools.issue_list = deps.Unread("gh-issue-list.sh exited 3: cut")
        events = self.go(tools)
        self.assertEqual([], tools.calls)
        self.assertEqual("report", events[-1]["action"])
        self.assertIn("gh-issue-list.sh exited 3", events[-1]["outcome"])

    def test_a_filing_that_fails_starts_nothing_and_says_so(self):
        tools = RepairTools([red()])
        tools.call = lambda *argv, **more: tools.calls.append(argv) or (3, "", "cannot resolve this checkout")
        events = self.go(tools)
        self.assertEqual(1, len(tools.calls))
        self.assertEqual(
            (7, "report", "not repaired: gh-issue-hand.sh exited 3: cannot resolve this checkout"),
            facts(events)[-1])
        self.assertEqual({}, self.records())

    def test_a_pull_request_not_wholly_dependabot_s_is_not_repaired(self):
        tools = RepairTools([red()])
        tools.owns[7] = (3, "foreign: a commit by someone else")
        events = self.go(tools)
        self.assertEqual([], tools.calls)
        self.assertEqual((7, "report", "foreign: a commit by someone else"), facts(events)[-1])


class TheLaunchSequence(Repairing):

    def test_the_sequence_is_place_fork_move_launch_run(self):
        tools = RepairTools([red()])
        self.go(tools)
        self.assertEqual(
            ["gh-issue-hand.sh", "tasks place", "git-worktree-fork.sh", "tasks move", "launch"],
            tools.names())
        tasks, run = str(self.tasks), self.run_name
        branch, worktree = "fix/deps-bump-x-from-1-to-2-40", ".claude/worktrees/deps-40"
        self.assertEqual(
            [
                (BOARD, "tasks", "place", "--tasks", tasks, "--run", run, "1", "D1", "40"),
                ("git-worktree-fork.sh", worktree, branch),
                (
                    BOARD,
                    "tasks",
                    "move",
                    "--tasks",
                    tasks,
                    "--run",
                    run,
                    "D1",
                    "--branch",
                    branch,
                    "--worktree",
                    worktree),
                (BOARD, "launch", run, "D1", "--tasks", tasks, "--branch", branch, "--worktree", worktree)],
            tools.calls[1:])
        self.assertEqual([(BOARD, "run", run, "D1")], [child.argv for child in tools.children])
        self.assertEqual("running", self.records()[CAUSE]["state"])

    def test_the_placement_file_holds_opus_and_the_cells(self):
        self.go(RepairTools([red()]))
        cells = json.loads((self.directory / "place-40.json").read_text(encoding="utf-8"))
        self.assertEqual(
            {
                "task": f"Repair the red Dependabot bump: {CAUSE}",
                "labels": "bug, medium, code",
                "depends": "none",
                "model": "Opus",
                "conflicts": "none"},
            cells)
        self.assertEqual(set(db.PLACED), set(cells))
        task = (self.directory / "D1.task.txt").read_text(encoding="utf-8")
        self.assertIn(f"Repair the red Dependabot bump: {CAUSE}", task)
        self.assertEqual(1, len(task.splitlines()))

    def test_the_placement_is_one_the_board_takes_and_launches_from(self):
        cells = deps.place_cells(CAUSE)
        text = db.place(db.EMPTY, 1, "D1", 40, **cells)
        group = db.groups(db.parse_tasks(text))[0]
        self.assertTrue(db.ready(group, db.OpenIssues.of({40}), NOW.date()))
        self.assertIsNone(db.model_problem(group.model))

    def test_a_title_s_punctuation_stays_out_of_the_row_and_the_prompt(self):
        cause = "bump `a|b` from 1 to 2 --dispatched; rm"
        cell = deps.place_cells(cause)["task"]
        for mark in "`|;":
            self.assertNotIn(mark, cell)
        self.assertEqual("fix/deps-bump-a-b-from-1-to-2-dispatched-rm-40", deps.repair_branch(cause, 40))
        self.assertLessEqual(len(deps.repair_branch("bump " + "y" * 90 + " from 1 to 2", 40)), len("fix/deps--40") + 40)

    def test_a_fresh_group_is_one_no_row_and_no_record_uses(self):
        text = db.place(db.place(db.EMPTY, 3, "D1", 5, **deps.place_cells("a")), 4, "B2", 6, **deps.place_cells("b"))
        self.assertEqual(("3", "D2"), deps.fresh_group(text))
        self.assertEqual(("3", "D4"), deps.fresh_group(text, {"D2", "D3"}))
        self.assertEqual(("1", "D1"), deps.fresh_group(db.EMPTY))

    def test_two_causes_of_one_pass_take_two_groups(self):
        tools = RepairTools([red(7), red(8, oid=OTHER, title="Bump y from 1 to 2")])
        self.go(tools)
        self.assertEqual(["D1", "D2"], [child.argv[3] for child in tools.children])

    def test_a_refused_launch_sends_the_group_back(self):
        tools = RepairTools([red()])
        tools.answers[(BOARD, "launch")] = [(2, "", "refused: D1 is not launched: main is red: #9 u\n")]
        events = self.go(tools)
        self.assertEqual("tasks back", tools.names()[-1])
        self.assertEqual(
            (BOARD, "tasks", "back", "--tasks", str(self.tasks), "--run", self.run_name, "D1"),
            tools.calls[-1])
        self.assertEqual([], tools.children)
        self.assertEqual(
            (
                7,
                "report",
                "repair not started (#40): launch refused: refused: D1 is not launched: "
                "main is red: #9 u"),
            facts(events)[-1])

    def test_a_refused_fork_moves_and_sends_back_nothing(self):
        tools = RepairTools([red()])
        tools.answers[("git-worktree-fork.sh",)] = [(4, "", "fatal: a branch named x already exists")]
        self.go(tools)
        self.assertEqual(["gh-issue-hand.sh", "tasks place", "git-worktree-fork.sh"], tools.names())
        self.assertEqual("failed", self.records()[CAUSE]["state"])

    def started(self, *lines, **more):
        tools = RepairTools([red()], **more)
        tools.result(*lines)
        self.go(tools)
        del tools.calls[:]
        return tools

    def end(self, tools, code=0, text="", child=0):
        tools.children[child].code, tools.children[child].text = code, text
        return self.repair.reap()

    def test_merged_claimed_verifies_then_finishes(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        self.assertTrue(self.end(tools))
        self.assertEqual(
            [
                "result",
                "verify",
                "git pull",
                "git merge-base",
                "tasks done",
                "git-worktree-remove.sh",
                "git-branch-drop.sh"],
            tools.names())
        self.assertIn(("git", "pull", "--ff-only"), tools.calls)
        self.assertIn(("git", "merge-base", "--is-ancestor", MERGED, "main"), tools.calls)
        self.assertEqual(
            ("git-worktree-remove.sh", ".claude/worktrees/deps-40", "fix/deps-bump-x-from-1-to-2-40"),
            tools.calls[-2])
        self.assertEqual("repaired", self.records()[CAUSE]["state"])
        self.assertFalse(self.repair.busy())

    def test_a_merge_not_confirmed_in_main_finishes_nothing_and_starts_no_other(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        tools.answers[("git", "pull")] = [(1, "", "fatal: Not possible to fast-forward")]
        self.end(tools)
        self.assertEqual(["result", "verify", "git pull"], tools.names())
        self.assertEqual("unconfirmed", self.records()[CAUSE]["state"])
        tools.listings = [[red(), red(8, oid=OTHER, title="Bump y from 1 to 2")]]
        events = self.go(tools)
        self.assertEqual(1, len(tools.filed))
        self.assertIn("not repaired: a repair's merge could not be confirmed in main", events[-1]["outcome"])

    def test_a_refused_removal_keeps_the_branch(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        tools.answers[("git-worktree-remove.sh",)] = [(4, "", "held by a process")]
        self.end(tools)
        self.assertEqual("git-worktree-remove.sh", tools.names()[-1])
        self.assertEqual("repaired", self.records()[CAUSE]["state"])
        self.assertIn("held by a process", self.records()[CAUSE]["notes"][0])

    def test_not_verified_is_a_failure(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(3, "not verified: #50 is OPEN, not MERGED\n", "")]
        self.end(tools)
        self.assertEqual(["result", "verify", "tasks back", "issue_decisions.py"], tools.names())
        self.assertEqual("failed", self.records()[CAUSE]["state"])

    def test_a_verify_that_could_not_read_github_is_tried_again(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [
            (2, "", "refused: GitHub could not be read"),
            (0, f"verified {MERGED}\n", "")]
        self.end(tools)
        self.assertEqual(["result", "verify"], tools.names())
        self.assertEqual("verify", self.records()[CAUSE]["state"])
        self.repair.reap()
        self.assertEqual("repaired", self.records()[CAUSE]["state"])

    def test_each_failing_decision_goes_back_with_a_comment(self):
        for decision in ("handed-back", "stopped", "crash-hand-back", "crashed-before-launch"):
            with self.subTest(decision=decision):
                self.setUp()
                tools = self.started(f"D1: {decision} - the migration needs the owner")
                self.end(tools, 1)
                self.assertEqual(["result", "tasks back", "issue_decisions.py"], tools.names())
                comment = tools.calls[-1]
                self.assertEqual(("issue_decisions.py", "comment", "40", "--comment-file"), comment[:4])
                self.assertEqual(("--run", self.run_name), comment[5:])
                self.assertIn("the migration needs the owner", Path(comment[4]).read_text(encoding="utf-8"))
                self.assertEqual(self.directory, Path(comment[4]).parent)
                self.assertNotIn("git-worktree-remove.sh", tools.names())
                self.assertEqual("failed", self.records()[CAUSE]["state"])

    def test_a_repair_that_yields_goes_back_ready_and_fails_nothing(self):
        tools = self.started("D1: yielded - waits for X3: 1 path; X3 holds it")
        self.end(tools)
        self.assertEqual(["result", "tasks back"], tools.names())
        record = self.records()[CAUSE]
        self.assertEqual("yielded", record["state"])
        self.assertEqual(
            (
                "Still waiting",
                "the repair of #40 gave its seat up, and the next /dispatch run goes on "
                "with it: waits for X3: 1 path; X3 holds it"),
            deps._repair_line(record))

    def test_a_night_whose_only_red_cause_yielded_ends(self):
        tools = RepairTools([red(7)])
        tools.result("D1: yielded - waits for X3: 1 path; X3 holds it")
        self.ticks = [lambda: setattr(tools.children[0], "code", 0)]
        self.assertEqual("nothing left to move", self.loop(tools))
        self.assertEqual(NOW + timedelta(seconds=deps.CHILD_SECONDS), self.now)
        events = dr.load_state(self.directory)["deps"]["events"]
        self.assertEqual(
            (
                7,
                deps.LEAVE,
                "the repair of #40 gave its seat up, and the next /dispatch run goes on "
                "with it: waits for X3: 1 path; X3 holds it"),
            facts(events)[-1])
        self.assertEqual("Still waiting", deps.section_of(events))

    def test_a_result_that_cannot_be_read_is_a_failure(self):
        tools = self.started()
        tools.answers[(BOARD, "result")] = [(2, "", "refused: D1 has no session record")]
        self.end(tools)
        self.assertEqual(["result", "tasks back", "issue_decisions.py"], tools.names())
        self.assertIn("D1 has no session record", self.records()[CAUSE]["why"])

    def test_a_decision_nobody_named_is_a_failure(self):
        tools = self.started("D1: surprise - x")
        self.end(tools)
        self.assertEqual("failed", self.records()[CAUSE]["state"])

    def test_relaunch_runs_again(self):
        tools = self.started("D1: relaunch - no result; exit 1")
        self.end(tools, 1)
        self.assertEqual(["result"], tools.names())
        self.assertEqual([(BOARD, "run", self.run_name, "D1")] * 2, [child.argv for child in tools.children])
        self.assertTrue(self.repair.busy())

    def test_window_waits_then_runs(self):
        tools = self.started("D1: window - resets 2026-12-04T03:00:00+00:00")
        self.end(tools)
        self.assertEqual((BOARD, "wait", self.run_name, "D1"), tools.children[1].argv)
        self.end(tools, 0, "waited 600 s\n", child=1)
        self.assertEqual((BOARD, "run", self.run_name, "D1"), tools.children[2].argv)
        self.assertEqual(["result"], tools.names())

    def test_a_wait_the_stop_file_ended_sends_the_group_back(self):
        tools = self.started("D1: window - resets 2026-12-04T03:00:00+00:00")
        self.end(tools)
        self.end(tools, 0, "stop file: yes\n", child=1)
        self.assertEqual(["result", "tasks back"], tools.names())
        self.assertEqual(2, len(tools.children))

    def test_week_and_account_end_the_night_and_leave_the_row(self):
        for decision in ("week", "account"):
            with self.subTest(decision=decision):
                self.setUp()
                tools = RepairTools([red()])
                tools.result(f"D1: {decision} - resets 2026-12-07T00:00:00+00:00")
                self.ticks = [lambda: setattr(tools.children[0], "code", 0)]
                why = self.loop(tools)
                self.assertEqual(f"the usage limit ({decision})", why)
                self.assertNotIn("tasks back", tools.names())
                self.assertNotIn("issue_decisions.py", tools.names())
                report = deps.write_report(self.root, self.run_name, []).read_text(encoding="utf-8")
                waiting = report.split("## Still waiting")[1].split("## ")[0]
                self.assertIn(f"{CAUSE}: usage limit: resumes next night", waiting)

    def test_run_exit_2_passes_its_refused_line_to_result(self):
        tools = self.started("D1: crashed-before-launch - run refused before launch: no claude on PATH")
        self.end(tools, 2, "refused: no claude on PATH\n")
        self.assertEqual(
            (BOARD, "result", self.run_name, "D1", "--refused", "refused: no claude on PATH"),
            tools.calls[0])

    def test_no_more_than_pairs_run_at_once(self):
        rows = [red(7), red(8, oid=OTHER, title="Bump y from 1 to 2")]
        tools = RepairTools(rows)
        tools.result("D1: handed-back - x")
        events = self.go(tools, pairs=1)
        self.assertEqual(1, len(tools.children))
        self.assertEqual(1, len(tools.filed))
        self.assertEqual((8, "wait", "waiting for a free executor"), facts(events)[-1])
        self.end(tools)
        self.go(tools)
        self.assertEqual(2, len(tools.children))

    def test_no_repair_starts_after_the_cutoff_but_a_running_one_finishes(self):
        # The second cause waits for the one slot, which frees only after the cutoff.
        tools = RepairTools([red(7), red(8, oid=OTHER, title="Bump y from 1 to 2")])
        tools.result("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        late = NOW + timedelta(minutes=30)
        self.ticks = [lambda: self.now >= late and setattr(tools.children[0], "code", 0)]
        why = self.loop(tools, cutoff=NOW + timedelta(minutes=8), pairs=1)
        self.assertEqual("the cutoff", why)
        self.assertGreaterEqual(self.now, late)
        self.assertEqual(1, len(tools.filed))
        self.assertEqual(1, len(tools.children))
        self.assertIn("tasks done", tools.names())
        self.assertEqual("repaired", dr.load_state(self.directory)["deps"]["repairs"][CAUSE]["state"])

    def test_a_relaunch_the_cutoff_found_is_left_for_the_next_night(self):
        tools = RepairTools([red(7)])
        tools.result("D1: relaunch - no result; exit 1")
        late = NOW + timedelta(minutes=30)
        self.ticks = [lambda: self.now >= late and setattr(tools.children[0], "code", 1)]
        self.loop(tools, cutoff=NOW + timedelta(minutes=8))
        self.assertEqual(1, len(tools.children))
        self.assertEqual("limit", dr.load_state(self.directory)["deps"]["repairs"][CAUSE]["state"])

    def test_an_executor_that_ends_after_three_unread_passes_is_not_launched_again(self):
        unread = deps.Unread("gh did not answer within 30 s")
        tools = RepairTools([red(7)], unread, unread, unread)
        tools.result("D1: relaunch")
        late = NOW + timedelta(minutes=30)
        self.ticks = [lambda: self.now >= late and setattr(tools.children[0], "code", 1)]
        self.assertEqual("three passes in a row could not be read", self.loop(tools))
        self.assertEqual(1, len(tools.children))
        self.assertEqual("limit", dr.load_state(self.directory)["deps"]["repairs"][CAUSE]["state"])

    def test_a_window_wait_the_cutoff_found_is_ended_and_left_for_the_next_night(self):
        tools = RepairTools([red(7)])
        tools.result("D1: window - resets 2026-12-04T09:00:00+00:00")
        self.ticks = [lambda: setattr(tools.children[0], "code", 0)]
        self.assertEqual("the cutoff", self.loop(tools, cutoff=NOW + timedelta(minutes=8)))
        self.assertTrue(tools.children[1].killed)
        self.assertEqual(2, len(tools.children))
        self.assertNotIn("tasks back", tools.names())
        self.assertEqual("limit", dr.load_state(self.directory)["deps"]["repairs"][CAUSE]["state"])

    def test_an_executor_that_never_ends_does_not_hold_the_night_for_good(self):
        tools = RepairTools([red(7)])
        cutoff = NOW + timedelta(minutes=8)
        self.assertEqual("the cutoff", self.loop(tools, cutoff=cutoff))
        self.assertLessEqual(self.now, cutoff + timedelta(seconds=deps.LINGER_SECONDS + deps.PASS_SECONDS))
        self.assertFalse(tools.children[0].killed)
        record = dr.load_state(self.directory)["deps"]["repairs"][CAUSE]
        self.assertEqual(
            ("limit", "its executor outlasted the night: the next one reads it"),
            (record["state"], record["why"]))
        self.assertFalse(self.repair.busy())

    def test_a_record_an_earlier_attempt_left_mid_launch_is_not_launched_again(self):
        tools = RepairTools([red(7)])
        self.state_["deps"]["repairs"] = {CAUSE: {
            "issue": 40,
            "run": self.run_name,
            "prs": [7],
            "state": "filed",
            "why": "",
            "notes": []}}
        events = self.go(tools)
        self.assertEqual([], tools.calls)
        self.assertEqual(
            (
                7,
                "report",
                "repair failed (#40): an earlier attempt at the night ended before its "
                "repair did"),
            facts(events)[-1])

    def test_after_a_limit_ended_the_night_nothing_is_run_again(self):
        rows = [red(7), red(8, oid=OTHER, title="Bump y from 1 to 2")]
        tools = RepairTools(rows)
        tools.result("D1: week - resets 2026-12-07T00:00:00+00:00", "D2: relaunch - no result; exit 1")
        self.go(tools)
        tools.children[0].code = 0
        self.repair.reap()
        self.assertEqual("the usage limit (week)", self.repair.ended)
        tools.children[1].code = 1
        self.repair.reap()
        self.assertEqual(2, len(tools.children))
        self.assertEqual("limit", self.records()["bump y from 1 to 2"]["state"])

    def test_a_pull_request_red_again_after_its_one_rebase_is_reported_not_asked_again(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        self.end(tools)
        self.go(tools)
        tools.listings = [[red(7, oid=OTHER)]]
        events = self.go(tools)
        self.assertEqual([("rebase", 7, OID)], tools.writes)
        self.assertEqual((7, "report", "repaired once by #40 and still red"), facts(events)[-1])
        self.assertEqual("Needs a human", deps.section_of(events))

    def test_a_rebase_that_was_refused_is_asked_again(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        self.end(tools)
        tools.results[("rebase", 7)] = (4, "gh did not answer")
        self.go(tools)
        del tools.results[("rebase", 7)]
        self.go(tools)
        self.assertEqual([("rebase", 7, OID)] * 2, tools.writes)

    def test_a_group_that_would_not_go_back_gets_no_comment(self):
        tools = self.started("D1: handed-back - x")
        tools.answers[(BOARD, "tasks", "back")] = [(2, "", "refused: In progress does not hold D1's rows #40")]
        self.end(tools)
        self.assertEqual(["result", "tasks back"], tools.names())
        self.assertIn("In progress does not hold", self.records()[CAUSE]["notes"][0])

    def test_a_child_s_exit_wakes_the_loop(self):
        tools = RepairTools([red(7)])
        tools.result("D1: handed-back - x")
        self.ticks = [lambda: setattr(tools.children[0], "code", 0)]
        self.assertEqual("nothing left to move", self.loop(tools))
        self.assertEqual(NOW + timedelta(seconds=deps.CHILD_SECONDS), self.now)

    def test_the_night_does_not_end_while_a_child_runs(self):
        tools = RepairTools([red(7)], [])
        tools.result("D1: handed-back - x")
        late = NOW + timedelta(hours=1)
        self.ticks = [lambda: self.now >= late and setattr(tools.children[0], "code", 0)]
        self.assertEqual("nothing left to move", self.loop(tools))
        self.assertGreaterEqual(self.now, late)

    def test_the_board_s_record_of_a_group_outlives_the_night_s_saves(self):
        tools = RepairTools([red(7)])
        tools.result("D1: handed-back - x")

        def board_writes():
            state = dr.load_state(self.directory)
            state["groups"]["D1"] = {"status": "running"}
            dr.save_state(self.directory, state)
            tools.children[0].code = 0
        self.ticks = [board_writes]
        self.loop(tools)
        self.assertEqual({"D1": {"status": "running"}}, dr.load_state(self.directory)["groups"])

    def test_a_cause_is_launched_once_a_night(self):
        tools = self.started("D1: handed-back - the migration needs the owner")
        self.end(tools)
        events = self.go(tools)
        self.assertEqual(1, len(tools.filed))
        self.assertEqual(1, len(tools.children))
        self.assertEqual((7, "report", "repair failed (#40): the migration needs the owner"), facts(events)[-1])

    def test_a_running_repair_s_pull_request_waits(self):
        tools = self.started()
        self.assertEqual((7, "wait", "repair running: #40"), facts(self.go(tools))[-1])

    def test_after_a_repair_lands_the_cause_s_pull_requests_are_asked_to_rebase(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        self.end(tools)
        events = self.go(tools)
        self.assertEqual([("rebase", 7, OID)], tools.writes)
        self.assertEqual((7, "rebase", "repaired: asked Dependabot to rebase onto the fix of #40"), facts(events)[-1])
        self.assertEqual("Repaired", deps.section_of(events))
        events = self.go(tools)
        self.assertEqual([("rebase", 7, OID)], tools.writes)
        self.assertEqual((7, "wait", "repaired: waiting for the rebase Dependabot was asked for"), facts(events)[-1])

    def test_a_repaired_head_dependabot_never_rebases_is_reported(self):
        tools = self.started("D1: merged-claimed pr #50")
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        self.end(tools)
        for _ in range(deps.ASKED_PASSES + 2):
            events = self.go(tools)
        self.assertEqual([("rebase", 7, OID)], tools.writes)
        self.assertEqual((7, "report", f"{deps.UNANSWERED} since #40 repaired its cause"), facts(events)[-1])
        self.assertEqual(f"Dependabot has not rebased this head in {deps.ASKED_PASSES} passes", deps.UNANSWERED)
        self.assertEqual("Needs a human", deps.section_of([events[-1]]))


class TheCommandLinesBehindTools(InRoot):
    """The real `Tools` over stand-ins: a repair's command line reaches its helper with its input and marker."""

    def script(self, name, body):
        scripts = self.root / ".claude" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        (scripts / name).write_text(body, encoding="utf-8", newline="\n")
        return deps.Tools(self.root)

    def test_a_bash_helper_gets_its_arguments_its_stdin_and_the_marker(self):
        tools = self.script(
            "gh-issue-hand.sh",
            '#!/usr/bin/env bash\nread -r title\n'
            'echo "$1 $2 $3 [$title] ${HARNESS_DISPATCHED-unset}"\n')
        self.assertEqual(
            (0, "bug medium code [Dependabot red: é] 1\n", ""),
            tools.call(
                "gh-issue-hand.sh",
                "bug",
                "medium",
                "code",
                stdin="Dependabot red: é\n\nbody\n",
                env={"HARNESS_DISPATCHED": "1"}))

    def test_a_command_given_input_is_bounded_as_every_other_is(self):
        # `subprocess.run`'s own timeout does not end a hung Git Bash, so no command may reach it.
        tools = self.script("gh-issue-hand.sh", "#!/usr/bin/env bash\ncat\n")
        with mock.patch.object(deps.subprocess, "run", side_effect=AssertionError("unbounded")), \
                mock.patch.object(db, "run_bounded", wraps=db.run_bounded) as bounded:
            self.assertEqual((0, "t\n", ""), tools.call("gh-issue-hand.sh", "bug", "medium", "code", stdin="t\n"))
        self.assertEqual((deps.REPAIR_TIMEOUT, None, b"t\n"), bounded.call_args.args[2:])

    def test_a_command_that_outlasts_its_limit_is_an_exit(self):
        tools = self.script("gh-issue-hand.sh", "#!/usr/bin/env bash\ncat\n")
        with mock.patch.object(db, "run_bounded", side_effect=deps.subprocess.TimeoutExpired("x", 1)):
            self.assertEqual(
                (-1, "", f"gh-issue-hand.sh took over {deps.REPAIR_TIMEOUT} s"),
                tools.call("gh-issue-hand.sh", "bug", "medium", "code", stdin="t\n"))

    def test_a_helper_s_exit_and_stderr_come_back(self):
        tools = self.script("git-worktree-fork.sh", "#!/usr/bin/env bash\necho no >&2\nexit 4\n")
        self.assertEqual((4, "", "no\n"), tools.call("git-worktree-fork.sh", "w", "b"))

    def test_a_python_command_runs_from_the_checkout_s_scripts(self):
        tools = self.script(
            "dispatch_board.py",
            "import os, sys\nprint(sys.argv[1:], 'HARNESS_DISPATCHED' in "
            "os.environ)\n")
        with mock.patch.dict("os.environ"):
            os.environ.pop("HARNESS_DISPATCHED", None)
            code, out, err = tools.call("dispatch_board.py", "tasks", "back")
        self.assertEqual((0, "['tasks', 'back'] False"), (code, out.strip()), err)

    def test_git_is_the_one_on_path(self):
        code, out, err = deps.Tools(self.root).call("git", "--version")
        self.assertEqual(0, code, err)
        self.assertTrue(out.startswith("git version"), out)

    def test_a_command_that_cannot_start_is_an_exit_not_an_exception(self):
        with mock.patch.object(db, "git_bash", side_effect=db.Refusal("no Git bash found")):
            self.assertEqual((-1, "", "no Git bash found"), deps.Tools(self.root).call("git-branch-drop.sh", "b"))

    def test_a_spawned_command_is_polled_and_read_once_it_ends(self):
        tools = self.script(
            "dispatch_board.py",
            "import sys\nprint('waited 0 s')\n"
            "print('refused: x', file=sys.stderr)\nsys.exit(2)\n")
        child = tools.spawn("dispatch_board.py", "run", "r", "D1")
        child.process.wait(timeout=60)
        self.assertEqual(2, child.poll())
        self.assertEqual(["waited 0 s", "refused: x"], child.output().splitlines())

    def test_a_spawned_command_outlives_the_night_that_left_it(self):
        # The night ends while the child runs, and the child still says something before it saves its record. The child
        # leaves the root first and the record appears closed, so on Windows nothing holds the root at its removal.
        self.script(
            "dispatch_board.py",
            "import os, pathlib, sys, time\n"
            "root = pathlib.Path.cwd()\n"
            "deadline = time.monotonic() + 60\n"
            "while not pathlib.Path('gone').exists() and time.monotonic() < deadline:\n    time.sleep(0.05)\n"
            "print('a warning', file=sys.stderr, flush=True)\nprint('a line', flush=True)\n"
            "(root / 'saving').write_text('saved')\nos.chdir(root.anchor)\n"
            "(root / 'saving').rename(root / 'record')\n")
        night = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport deps_run\n"
                 "deps_run.Tools(sys.argv[2]).spawn('dispatch_board.py', 'run', 'r', 'D1')\n")
        subprocess.run(
            [sys.executable, "-P", "-c", night, str(Path(deps.__file__).parent), str(self.root)],
            check=True,
            timeout=60)
        (self.root / "gone").touch()
        record, deadline = self.root / "record", time.monotonic() + 30
        while not record.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(record.exists(), "the child ended on its first write after the night")

    def test_an_executor_is_alive_by_its_pid_file(self):
        run = deps.start_night(self.root, 2, NOW)
        tools = deps.Tools(self.root)
        self.assertFalse(tools.executor_alive(run, "D1"))
        (dr.run_dir(self.root, run) / "D1.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        self.assertTrue(tools.executor_alive(run, "D1"))
        # The record says the executor ended, so the live pid beside it is another program's.
        record = dr.run_dir(self.root, run) / "D1.session.json"
        record.write_text("{}\n", encoding="utf-8")
        self.assertFalse(tools.executor_alive(run, "D1"))
        record.unlink()
        (dr.run_dir(self.root, run) / "D1.pid").write_text("not a pid\n", encoding="utf-8")
        self.assertFalse(tools.executor_alive(run, "D1"))

    def test_the_issues_are_the_list_helper_s(self):
        tools = self.script("gh-issue-list.sh", "#!/usr/bin/env bash\necho '[{\"number\": 31}]'\n")
        self.assertEqual([{"number": 31}], tools.issues())
        tools = self.script("gh-issue-list.sh", "#!/usr/bin/env bash\nexit 3\n")
        with self.assertRaises(deps.Unread):
            tools.issues()


class TheReportNamesEachRepair(Repairing):

    def report(self, **record):
        state = dr.load_state(self.directory)
        state["deps"]["repairs"] = {CAUSE: {
            "issue": 40,
            "run": self.run_name,
            "group": "D1",
            "prs": [7],
            "why": "",
            "notes": [],
            **record}}
        state["groups"]["D1"] = {
            "status": "done",
            "usage": {"input_tokens": 5, "output_tokens": 7},
            "usage_sources": ["modelUsage"]}
        dr.save_state(self.directory, state)
        tools = RepairTools([])
        tools.answers[(BOARD, "usage")] = [(0, "weekly: not read, no source is set\n", "")]
        text = deps.write_report(self.root, self.run_name, deps.usage_lines(self.root, self.run_name, tools))
        parts = text.read_text(encoding="utf-8").split("## ")
        return {part.split("\n")[0]: part for part in parts[1:]}

    def test_a_landed_repair_is_under_repaired(self):
        self.assertIn(f"- {CAUSE}: repaired by #40", self.report(state="repaired")["Repaired"])

    def test_a_failed_repair_is_under_needs_a_human_with_its_reason(self):
        found = self.report(state="failed", why="the migration needs the owner")
        self.assertIn(f"- {CAUSE}: repair failed (#40): the migration needs the owner", found["Needs a human"])

    def test_what_a_finish_could_not_do_is_under_needs_a_human(self):
        found = self.report(state="repaired", notes=["git-worktree-remove.sh refused: held by a process"])
        self.assertIn(f"- {CAUSE}: git-worktree-remove.sh refused: held by a process", found["Needs a human"])

    def test_usage_is_the_week_and_each_group_s_tokens(self):
        usage = self.report(state="repaired")["Usage"]
        self.assertIn("- weekly: not read, no source is set", usage)
        self.assertIn("- D1: 12 tokens", usage)

    def test_a_night_that_repaired_nothing_asks_for_no_usage(self):
        tools = RepairTools([])
        self.assertEqual([], deps.usage_lines(self.root, self.run_name, tools))
        self.assertEqual([], tools.calls)


class ACauseBesideAnOpenDispatchRun(Repairing):
    """The night files the issue, the run places and launches it, and only one of them ever repairs the cause."""

    def given(self):
        """A pass beside an open run, and the night that made it reported: its record is on disk, and a new night's
        tools list the issue it filed."""
        tools = RepairTools([red()])
        events = self.go(tools, beside=lambda: DISPATCH, opened=DISPATCH)
        state = dr.load_state(self.directory)
        state["deps"]["repairs"] = self.records()
        dr.save_state(self.directory, state)
        return tools, events

    def next_night(self, *listings, issues=None, **more):
        self.run_name = deps.start_night(self.root, 2, NOW + timedelta(days=1))
        self.directory = dr.run_dir(self.root, self.run_name)
        self.state_ = {"deps": {"asked": [], "rerun": [OID, OTHER], "seen": {}, "events": []}}
        self.repair = None
        tools = RepairTools(*(listings or ([red()],)), issues=issues or [issue(40)])
        return tools, self.go(tools, **more)

    def listed(self, gid="B1", **cells):
        text = self.tasks.read_text(encoding="utf-8")
        self.tasks.write_text(
            db.place(text, 1, gid, 40, **{**deps.place_cells(CAUSE), **cells}),
            encoding="utf-8",
            newline="\n")

    def test_the_cause_is_filed_for_the_run_and_nothing_is_launched(self):
        tools, events = self.given()
        self.assertEqual((7, "leave", f"given to /dispatch run {DISPATCH}: #40"), facts(events)[-1])
        self.assertEqual(f"Dependabot red: {CAUSE}", tools.filed[0][0].splitlines()[0])
        self.assertEqual([], tools.children)

    def test_the_night_writes_no_task_list_beside_the_run(self):
        before = self.tasks.read_bytes()
        tools, _ = self.given()
        self.go(tools)
        # The marker is what keeps the filing helper from placing the row itself.
        self.assertEqual([("gh-issue-hand.sh", "bug", "medium", "code")], tools.calls)
        self.assertEqual({db.DISPATCHED: "1"}, tools.filed[0][1])
        self.assertEqual(before, self.tasks.read_bytes())

    def test_a_filing_the_list_does_not_show_yet_is_not_filed_again(self):
        tools, _ = self.given()
        self.assertEqual([], tools.issue_list)
        self.go(tools)
        self.assertEqual(1, len(tools.filed))

    def test_a_pull_request_not_wholly_dependabot_s_is_not_filed(self):
        tools = RepairTools([red()])
        tools.owns[7] = (3, "foreign: a commit by someone else")
        self.go(tools, beside=lambda: DISPATCH, opened=DISPATCH)
        self.assertEqual([], tools.calls)

    def test_a_given_cause_holds_the_night_open_for_nothing(self):
        tools = RepairTools([red()])
        self.assertEqual("nothing left to move", self.loop(tools, beside=lambda: DISPATCH, opened=DISPATCH))
        self.assertEqual(NOW, self.now)

    def test_the_report_names_the_run_and_asks_no_human(self):
        tools = RepairTools([red()])
        self.loop(tools, beside=lambda: DISPATCH, opened=DISPATCH)
        parts = deps.write_report(self.root, self.run_name, []).read_text(encoding="utf-8").split("## ")
        sections = {part.split("\n")[0]: part for part in parts[1:]}
        self.assertIn(f"- #7 Bump x from 1 to 2: given to /dispatch run {DISPATCH}: #40", sections["Still waiting"])
        self.assertIn(f"- {CAUSE}: given to /dispatch run {DISPATCH}: #40", sections["Still waiting"])
        self.assertEqual("Needs a human\n\n- none\n\n", sections["Needs a human"])

    def test_once_the_run_closed_the_issue_the_night_asks_for_the_rebase(self):
        for later in (False, True):
            with self.subTest(later=later):
                self.setUp()
                tools, _ = self.given()
                if later:
                    tools, events = self.next_night(issues=[issue(40, state="CLOSED")])
                else:
                    tools.issue_list = [issue(40, state="CLOSED")]
                    events = self.go(tools)
                self.assertEqual([("rebase", 7, OID)], tools.writes)
                self.assertEqual("Repaired", deps.section_of(events))
                self.assertEqual([], tools.children)

    def test_a_given_issue_the_owner_declined_is_no_longer_still_waiting(self):
        tools, _ = self.given()
        tools.issue_list = [{**issue(40, state="CLOSED"), "stateReason": "NOT_PLANNED"}]
        self.assertEqual("Needs a human", deps.section_of(self.go(tools)))
        self.assertEqual("Needs a human", deps._repair_line(self.records()[CAUSE])[0])

    def test_an_untaken_issue_is_the_next_night_s_to_launch_and_is_not_filed_again(self):
        self.given()
        tools, events = self.next_night()
        self.assertEqual(["tasks place", "git-worktree-fork.sh", "tasks move", "launch"], tools.names())
        self.assertEqual((7, "wait", "repair started: #40"), facts(events)[-1])
        self.assertEqual((7, "wait", "repair running: #40"), facts(self.go(tools))[-1])
        self.assertEqual(1, len(tools.children))

    def test_a_shared_issue_taken_up_is_repaired_for_every_cause_its_title_names(self):
        y = red(8, oid=OTHER, title="Bump y from 1 to 2")
        self.given()
        shared = issue(40, f"Dependabot red: {CAUSE}; bump y from 1 to 2")
        tools, _ = self.next_night([red()], [red(), y], issues=[shared])
        cells = json.loads((self.directory / "place-40.json").read_text(encoding="utf-8"))
        self.assertIn(f"{CAUSE} and bump y from 1 to 2", cells["task"])
        events = self.go(tools)
        self.assertEqual([(7, "wait", "repair running: #40"), (8, "wait", "repair running: #40")], facts(events)[-2:])
        self.assertEqual([7, 8], self.records()[f"{CAUSE}; bump y from 1 to 2"]["prs"])
        self.assertEqual(1, len(tools.children))

    def test_a_record_under_another_name_is_told_by_its_issue_and_kept_as_it_is(self):
        # As `_adopt` leaves one: a night's group resumed under a name that is not the cause's.
        for state, action in (("verify", "wait"), ("unconfirmed", "report")):
            with self.subTest(state=state):
                self.setUp()
                self.state_["deps"]["repairs"] = {f"{CAUSE} (night x)": {
                    "issue": 40,
                    "run": self.run_name,
                    "prs": [],
                    "state": state,
                    "why": "w",
                    "notes": []}}
                tools = RepairTools([red()], issues=[issue(40, state="CLOSED")])
                self.repair = self.repairs(tools)
                self.repair.notes, self.repair.saved = self.state_["deps"], lambda: None
                self.assertEqual(action, self.go(tools)[-1]["action"])
                self.assertEqual([], tools.writes)
                self.assertEqual([state], [record["state"] for record in self.records().values()])

    def test_a_row_the_run_placed_and_left_is_moved_as_it_stands(self):
        self.given()
        self.listed("B1")
        tools, _ = self.next_night()
        self.assertEqual(["git-worktree-fork.sh", "tasks move", "launch"], tools.names())
        self.assertEqual("B1", tools.calls[1][7])
        self.assertEqual([(BOARD, "run", self.run_name, "B1")], [child.argv for child in tools.children])
        self.assertTrue((self.directory / "B1.task.txt").is_file())

    def test_the_row_the_night_moved_is_one_no_run_can_move_again(self):
        self.given()
        self.listed("B1")
        dispatch = dr.new_run(self.root, 2, "en", NOW + timedelta(days=2))
        self.run_name = deps.start_night(self.root, 2, NOW + timedelta(days=1))
        move = ["tasks", "move", "--tasks", str(self.tasks), "B1", "--root", str(self.root)]
        # An executor's own environment refuses every write, and this suite may run in one.
        with mock.patch.dict("os.environ"), contextlib.redirect_stderr(io.StringIO()) as said:
            os.environ.pop(db.DISPATCHED, None)
            self.assertEqual(0, db.main([*move, "--run", self.run_name]), said.getvalue())
            self.assertEqual(2, db.main([*move, "--run", dispatch]))
        self.assertIn("B1 is not a group in Remaining", said.getvalue())

    def test_an_untaken_issue_is_given_to_the_next_run_where_one_is_open(self):
        self.given()
        tools, events = self.next_night(beside=lambda: LATER, opened=LATER)
        self.assertEqual([], tools.calls)
        self.assertEqual((7, "leave", f"given to /dispatch run {LATER}: #40"), facts(events)[-1])

    def test_a_night_that_began_beside_a_run_launches_nothing_once_it_ended(self):
        opened = [DISPATCH]
        tools = RepairTools([red()], [red(), red(8, oid=OTHER, title="Bump y from 1 to 2")])
        self.go(tools, beside=lambda: opened[0], opened=DISPATCH)
        state = dr.load_state(self.directory)
        state["deps"]["repairs"] = self.records()
        dr.save_state(self.directory, state)
        opened[0] = None
        events = self.go(tools)
        self.assertEqual(["gh-issue-hand.sh"], tools.names())
        self.assertEqual([(n, "leave", f"not repaired: {deps.RUN_OVER}") for n in (7, 8)], sorted(facts(events)[-2:]))

    def test_an_issue_in_progress_is_left_to_whoever_works_on_it(self):
        self.given()
        self.listed("B1")
        text = self.tasks.read_text(encoding="utf-8")
        group = db.groups(db.parse_tasks(text))[0]
        self.tasks.write_text(
            db.move_to_in_progress(text, group, "fix/x", ".claude/worktrees/x", NOW.date()),
            encoding="utf-8",
            newline="\n")
        tools, events = self.next_night()
        self.assertEqual([], tools.calls)
        self.assertEqual((7, "leave", "#40 is in progress on the task list"), facts(events)[-1])
        self.assertEqual("Still waiting", deps.section_of(events))

    def test_an_issue_a_run_took_up_and_sent_back_is_never_launched_again(self):
        self.given()
        self.listed("B1", depends="OWNER")
        directory = dr.run_dir(self.root, dr.new_run(self.root, 2, "en", NOW + timedelta(hours=2)))
        state = dr.load_state(directory)
        state["groups"]["B1"] = {"status": "returned", "keys": ["#40"]}
        dr.save_state(directory, state)
        tools, events = self.next_night()
        self.assertEqual([], tools.calls)
        self.assertEqual((7, "report", "repair already attempted: #40"), facts(events)[-1])

    def test_an_untaken_issue_the_owner_must_answer_is_not_launched(self):
        for name, cells, labels in (
            ("an OWNER row", {"depends": "OWNER"}, []),
            ("a label", {}, [{"name": "Paused"}]),
            ("a label and no row", None, [{"name": "question"}]),
            ("an agent's no and no row", None, [{"name": "agent-skip"}])
        ):
            with self.subTest(name=name):
                self.setUp()
                self.given()
                if cells is not None:
                    self.listed("B1", **cells)
                tools, events = self.next_night(issues=[{**issue(40), "labels": labels}])
                self.assertEqual([], tools.calls)
                self.assertEqual((7, "report", "not repaired: #40 waits on the owner"), facts(events)[-1])

    def test_a_row_that_waits_or_shares_its_group_is_the_next_run_s_alone(self):
        for name, depends, mate, why in (
            ("waits", "#41", False, "depends on open #41"),
            ("shares", "none", True, "group B1 holds it with other work")
        ):
            with self.subTest(name=name):
                self.setUp()
                self.given()
                self.listed("B1", depends=depends)
                if mate:
                    text = self.tasks.read_text(encoding="utf-8")
                    self.tasks.write_text(
                        db.place(text, 1, "B1", 41, **deps.place_cells("y")),
                        encoding="utf-8",
                        newline="\n")
                tools, events = self.next_night(issues=[issue(40), issue(41, title="another")])
                self.assertEqual([], tools.calls)
                self.assertEqual((7, "leave", f"#40 is left to the next /dispatch run: {why}"), facts(events)[-1])

    def test_an_unplaced_row_is_nobody_s_yet_and_the_night_takes_it(self):
        self.given()
        self.listed("U1", depends=db.UNPLACED)
        tools, _ = self.next_night()
        self.assertEqual(["git-worktree-fork.sh", "tasks move", "launch"], tools.names())

    def test_a_task_list_that_cannot_be_read_launches_nothing(self):
        self.given()
        self.tasks.unlink()
        tools, events = self.next_night()
        self.assertEqual([], tools.calls)
        self.assertIn("not repaired: the task list could not be read", events[-1]["outcome"])


class AHeldDependencyIsPreparedOnce(Repairing):
    TITLE = "Dependabot held: MassTransit: bump masstransit from 8 to 9; bump masstransit.rabbitmq from 8 to 9"

    def held(self, *listings, **more):
        rows = [
            pr(7, title="Bump MassTransit from 8 to 9 in /a"),
            red(8, title="Bump MassTransit.RabbitMQ from 8 to 9")]
        return RepairTools(*(listings or (rows,)), hold=("MassTransit*",), **more)

    def asking(self, **more):
        return {**issue(40, title=self.TITLE), **more}

    def test_an_entry_s_bumps_are_one_issue_and_one_executor_and_nothing_is_written_to_them(self):
        tools = self.held()
        events = self.go(tools)
        self.assertEqual([], tools.writes)
        self.assertEqual(
            [
                (7, "wait", "held by deps_hold: preparation started: #40"),
                (8, "wait", "held by deps_hold: preparation started: #40")],
            facts(events))
        (text, env), = tools.filed
        self.assertEqual({db.DISPATCHED: "1"}, env)
        self.assertEqual(self.TITLE, text.splitlines()[0])
        for part in (
            f"- #7 at {OID}: Bump MassTransit",
            f"- #8 at {OID}: Bump MassTransit.RabbitMQ",
            "the owner's decision",
            "a resource only the owner has",
            "`## Owner decisions`"
        ):
            self.assertIn(part, text)
        self.assertEqual(
            ["gh-issue-hand.sh", "tasks place", "git-worktree-fork.sh", "tasks move", "launch"],
            tools.names())
        self.assertEqual(1, len(tools.children))
        self.go(tools)
        self.assertEqual(1, len(tools.filed))
        self.assertEqual((8, "wait", "held by deps_hold: being prepared: #40"), facts(events)[-1])

    def test_the_prompt_asks_for_one_pull_request_handed_back_unmerged(self):
        self.go(self.held())
        prompt = (self.directory / "D1.task.txt").read_text(encoding="utf-8")
        self.assertIn("Prepare the held Dependabot bumps of MassTransit in one pull request", prompt)
        self.assertIn("hand it back unmerged", prompt)
        # A flag in a group's task text is one its executor would read as its own.
        self.assertNotIn(" --", prompt)

    def test_two_entries_are_two_questions(self):
        rows = [pr(7, title="Bump MassTransit from 8 to 9"), pr(8, title="Bump left-pad from 1 to 2")]
        tools = RepairTools(rows, hold=("MassTransit*", "left-pad"))
        self.go(tools)
        self.assertEqual(2, len(tools.filed))

    def test_the_executor_s_hand_back_is_the_question_and_no_failure(self):
        tools = self.held()
        self.go(tools)
        tools.calls.clear()
        tools.result("D1: handed-back - PR #50 is green; does the new licence suit us?")
        tools.children[0].code = 0
        self.assertTrue(self.repair.reap())
        self.assertEqual(["result", "tasks back", "issue_decisions.py"], tools.names())
        self.assertIn("does the new licence suit us?", Path(tools.calls[-1][4]).read_text(encoding="utf-8"))
        record, = self.records().values()
        self.assertEqual("asked", record["state"])
        self.assertEqual("Needs a human", deps._repair_line(record)[0])
        self.assertEqual(
            (8, deps.LEAVE, "held by deps_hold: prepared, and #40 asks the owner"),
            facts(self.go(tools))[-1])

    def earlier(self, state):
        """An earlier night whose record of the entry's issue ended in `state`."""
        directory = dr.run_dir(self.root, deps.start_night(self.root, 2, NOW - timedelta(days=1)))
        night = dr.load_state(directory)
        night["deps"]["repairs"] = {"held MassTransit": {"issue": 40, "state": state, "held": "MassTransit"}}
        dr.save_state(directory, night)

    def test_a_preparation_that_failed_is_reported_the_next_night_not_called_a_question(self):
        self.earlier("failed")
        tools = self.held(issues=[self.asking()])
        self.assertEqual(
            (
                8,
                "report",
                "held by deps_hold: its preparation was tried and did not end in a question: "
                "#40"),
            facts(self.go(tools))[-1])
        self.assertEqual([], tools.calls)

    def test_a_dispatch_run_s_hand_back_is_the_question_whatever_the_night_s_record_says(self):
        for state in (dr.YIELDED, "failed"):
            for ended in ({"status": "handed-back"}, {"status": "returned", "closed_from": "handed-back"}):
                with self.subTest(state=state, ended=ended):
                    self.setUp()
                    self.earlier(state)
                    directory = dr.run_dir(self.root, dr.new_run(self.root, 2, "en", NOW - timedelta(hours=9)))
                    run = dr.load_state(directory)
                    run["groups"]["B1"] = {"issues": [40], **ended}
                    dr.save_state(directory, run)
                    tools = self.held(issues=[self.asking()])
                    self.assertEqual(
                        (
                            8,
                            deps.LEAVE,
                            "held by deps_hold: #40 holds its preparation and its question "
                            "to the owner"),
                        facts(self.go(tools))[-1])

    def test_a_later_night_asks_nothing_again_while_the_issue_is_open(self):
        # A newer version of a bump the open issue does not name is the same question.
        for title in (self.TITLE, "Dependabot held: MassTransit: bump masstransit from 7 to 8"):
            with self.subTest(title=title):
                self.setUp()
                self.earlier("asked")
                tools = self.held(issues=[self.asking(title=title)])
                self.assertEqual(
                    (
                        8,
                        deps.LEAVE,
                        "held by deps_hold: #40 holds its preparation and its question to "
                        "the owner"),
                    facts(self.go(tools))[-1])
                self.assertEqual([], tools.calls + tools.writes)

    def test_a_closed_issue_answers_for_the_versions_it_named_alone(self):
        tools = self.held(issues=[self.asking(state="CLOSED")])
        self.assertEqual(
            (
                8,
                "report",
                "held by deps_hold: #40 is closed and this pull request still open: a person "
                "lands or closes it"),
            facts(self.go(tools))[-1])
        self.assertEqual([], tools.calls)
        self.setUp()
        tools = self.held([pr(7, title="Bump MassTransit from 8 to 10")], issues=[self.asking(state="CLOSED")])
        self.go(tools)
        self.assertEqual(1, len(tools.filed))

    def test_a_bump_no_closed_issue_names_is_prepared_beside_one_that_is_named(self):
        rows = [pr(7, title="Bump MassTransit from 8 to 9"), pr(8, title="Bump left-pad from 1 to 2")]
        for others in ([], [issue(41, title="Dependabot held: every dependency: bump left-pad from 1 to 2")]):
            with self.subTest(open=len(others)):
                self.setUp()
                closed = issue(
                    39,
                    title="Dependabot held: every dependency: bump masstransit from 8 to 9",
                    state="CLOSED")
                tools = RepairTools(rows, hold=("*",), issues=[closed, *others])
                named = (
                    7,
                    "report",
                    "held by deps_hold: #39 is closed and this pull request still open: a person "
                    "lands or closes it")
                told = facts(self.go(tools))
                self.assertEqual({named[:2], (8, "report" if others else "wait")}, {fact[:2] for fact in told})
                self.assertIn(named, told)
                self.assertEqual(
                    [] if others else ["- #8 at"],
                    [line[:7] for text, _ in tools.filed for line in text.splitlines()
                     if line.startswith("- #")])
                # Nor does a later pass call the named one part of what is being prepared.
                self.assertEqual(named, [fact for fact in facts(self.go(tools)) if fact[0] == 7][-1])

    def test_a_closed_issue_answers_for_the_bumps_its_title_had_no_room_for(self):
        rows = [pr(n, title=f"Bump MassTransit.{'x' * 60}{n} from 8 to 9") for n in range(1, 6)]
        tools = self.held(rows)
        self.go(tools)
        title = tools.filed[0][0].splitlines()[0]
        self.assertNotIn(f"{'x' * 60}5 ", title)
        night = dr.load_state(self.directory)
        night["deps"]["repairs"] = self.records()
        dr.save_state(self.directory, night)
        self.state_["deps"].update(repairs={}, events=[])
        self.repair = None
        tools = self.held(rows, issues=[issue(40, title=title, state="CLOSED")])
        self.assertEqual({(n, "report") for n in range(1, 6)}, {fact[:2] for fact in facts(self.go(tools))})
        self.assertEqual([], tools.filed)

    def test_a_record_that_replaced_a_closed_issue_s_keeps_what_that_one_answered_for(self):
        night = dr.load_state(self.directory)
        night["deps"]["repairs"] = {"held MassTransit": {
            "issue": 41,
            "state": "asked",
            "causes": ["bump b"],
            "closed": {"bump a": 40}}}
        dr.save_state(self.directory, night)
        self.assertEqual({40: {"bump a"}, 41: {"bump b"}}, deps.Ledger(self.root).covered)

    def test_a_hold_of_everything_is_a_held_entry_and_its_hand_back_a_question(self):
        tools = RepairTools([pr(7, title="Bump MassTransit from 8 to 9")], hold=("*",))
        self.assertEqual([(7, "wait", "held by deps_hold: preparation started: #40")], facts(self.go(tools)))
        self.assertEqual(
            "Dependabot held: every dependency: bump masstransit from 8 to 9",
            tools.filed[0][0].splitlines()[0])
        self.assertIn("hand it back unmerged", (self.directory / "D1.task.txt").read_text(encoding="utf-8"))
        tools.result("D1: handed-back - PR #50 is green")
        tools.children[0].code = 0
        self.repair.reap()
        self.assertEqual(["asked"], [record["state"] for record in self.records().values()])

    def test_a_stranger_s_issue_under_the_title_is_no_question(self):
        tools = self.held(issues=[self.asking()])
        tools.owned_issues = frozenset()
        self.go(tools)
        self.assertEqual(1, len(tools.filed))

    def test_beside_an_open_run_the_issue_is_given_to_it_once(self):
        tools = self.held()
        told = f"held by deps_hold: given to /dispatch run {DISPATCH}: #40"
        for _ in range(2):
            events = self.go(tools, beside=lambda: DISPATCH, opened=DISPATCH)
        self.assertEqual([(7, deps.LEAVE, told), (8, deps.LEAVE, told)], facts(events))
        self.assertEqual(["gh-issue-hand.sh"], tools.names())

    def test_one_not_wholly_dependabot_s_is_left_out(self):
        tools = self.held()
        tools.owns[7] = (3, "foreign: commit abc")
        self.assertEqual(
            [(7, "report", "foreign: commit abc"), (8, "wait", "held by deps_hold: preparation started: #40")],
            facts(self.go(tools)))
        self.assertNotIn("- #7 ", tools.filed[0][0])
        # Nor does a later pass say its preparation is under way.
        self.assertEqual(
            [(7, "report", "foreign: commit abc")],
            [fact for fact in facts(self.go(tools)) if fact[0] == 7])

    def test_on_a_red_main_nothing_is_prepared(self):
        tools = self.held(red=["main is red: #90 build"])
        self.assertEqual(
            (8, deps.LEAVE, "held by deps_hold: prepared once main is green: main is red: #90 build"),
            facts(self.go(tools))[-1])
        self.assertEqual([], tools.calls)

    def test_issues_that_cannot_be_read_prepare_nothing(self):
        tools = self.held(issues=())
        tools.issue_list = deps.Unread("gh did not answer")
        self.assertIn("not prepared: the issues could not be read", self.go(tools)[-1]["outcome"])
        self.assertEqual([], tools.calls)

    def test_a_title_too_long_for_every_cause_keeps_them_in_the_body(self):
        rows = [pr(n, title=f"Bump MassTransit.{'x' * 60}{n} from 8 to 9") for n in range(1, 6)]
        text = deps.held_text("MassTransit", rows)
        self.assertLessEqual(len(text.splitlines()[0]), deps.TITLE_LIMIT)
        self.assertIn("- #5 at ", text)


class BesideDispatchAndResuming(Repairing):

    def test_a_dispatch_run_opened_mid_night_is_given_the_next_cause(self):
        tools = RepairTools([red(7)], [red(7), red(8, oid=OTHER, title="Bump y from 1 to 2")])
        opened = []
        self.go(tools, beside=lambda: opened[0] if opened else None)
        self.assertEqual(1, len(tools.children))
        opened.append(LATER)
        before = len(tools.calls)
        events = self.go(tools)
        self.assertEqual(["gh-issue-hand.sh"], tools.names()[before:])
        self.assertEqual(1, len(tools.children))
        self.assertEqual(
            [(7, "wait", "repair running: #40"), (8, "leave", f"given to /dispatch run {LATER}: #41")],
            facts(events)[-2:])

    def test_a_dispatch_run_opened_while_the_issue_was_filed_is_given_it(self):
        tools = RepairTools([red(7)])
        events = self.go(tools, beside=lambda: LATER if tools.filed else None)
        self.assertEqual(["gh-issue-hand.sh"], tools.names())
        self.assertEqual([], tools.children)
        self.assertEqual((7, "leave", f"given to /dispatch run {LATER}: #40"), facts(events)[-1])

    def test_a_night_started_beside_a_run_merges_what_is_green_and_gives_the_run_what_is_red(self):
        state = dr.load_state(self.directory)
        state["deps"]["rerun"] = [OTHER]
        dr.save_state(self.directory, state)
        tools = RepairTools([pr(7, title="Bump z from 1 to 2"), red(8, oid=OTHER)], [red(8, oid=OTHER)])
        code, printed = self.night(tools, beside=DISPATCH)
        self.assertEqual(0, code, printed)
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertEqual(["gh-issue-hand.sh"], tools.names())
        self.assertIn(
            f"- #8 Bump x from 1 to 2: given to /dispatch run {DISPATCH}: #40",
            (self.directory / "report.md").read_text(encoding="utf-8"))

    def test_a_read_that_cannot_tell_whether_a_run_is_open_files_and_launches_nothing(self):
        def unread():
            raise db.Refusal("state.json is not JSON")
        tools = RepairTools([red(7)])
        events = self.go(tools, beside=unread)
        self.assertEqual([], tools.calls)
        self.assertEqual(
            (7, "report", "not repaired: whether /dispatch is open here could not be read"),
            facts(events)[-1])

    def night(self, tools, *flags, beside=None):
        self.now = NOW + timedelta(hours=1)

        def sleep(seconds):
            self.now += timedelta(seconds=seconds)
        with mock.patch.object(deps, "dispatch_open", lambda root, tasks: beside), \
                mock.patch.object(deps, "task_list", lambda root: self.tasks):
            return cli(
                ["night", *flags],
                root=self.root,
                run_command=lambda argv: 0,
                clock=lambda: self.now,
                tools=tools,
                sleep=sleep,
                kernel32=FakeKernel32())

    def unfinished(self, status="running", reported=False, held=None, reason=None):
        state = dr.load_state(self.directory)
        state["groups"]["D1"] = {
            "status": status,
            "issues": [40],
            "branch": "fix/deps-x-40",
            "worktree": ".claude/worktrees/deps-40",
            "merge_oid": MERGED}
        state["deps"]["repairs"] = {CAUSE: {
            "issue": 40,
            "run": self.run_name,
            "group": "D1",
            "prs": [7],
            "branch": "fix/deps-x-40",
            "worktree": ".claude/worktrees/deps-40",
            "state": "running",
            "why": "",
            "notes": []}}
        if held:
            state["groups"]["D1"]["reason"] = reason
            state["deps"]["repairs"][CAUSE]["held"] = held
        state["deps"].update(asked=[OID], rerun=[OTHER])
        dr.save_state(self.directory, state)
        if reported:
            (self.directory / "report.md").write_text("# earlier\n", encoding="utf-8")

    def test_an_unreported_night_is_resumed_before_a_new_one_starts(self):
        self.unfinished()
        tools = RepairTools([])
        tools.answers[(BOARD, "resume")] = [(0, "back D1: handed-back\n", "")]
        code, printed = self.night(tools)
        self.assertEqual(0, code, printed)
        self.assertEqual((BOARD, "resume", self.run_name), tools.calls[0])
        self.assertEqual(["resume", "tasks back", "issue_decisions.py", "usage"], tools.names())
        self.assertEqual(["list"], tools.log)
        self.assertEqual([self.run_name], sorted(p.name for p in self.directory.parent.iterdir()))
        self.assertIn(f"{CAUSE}: repair failed (#40)", (self.directory / "report.md").read_text(encoding="utf-8"))

    def test_a_held_entry_s_hand_back_a_resume_finds_is_the_question_and_no_failure(self):
        for status, state in (("handed-back", "asked"), ("stopped", "failed")):
            with self.subTest(status=status):
                self.setUp()
                self.unfinished(status, held="MassTransit", reason="does the new licence suit us?")
                tools = RepairTools([])
                tools.answers[(BOARD, "resume")] = [(0, f"back D1: {status}\n", "")]
                self.assertEqual(0, self.night(tools)[0])
                self.assertEqual(["resume", "tasks back", "issue_decisions.py", "usage"], tools.names())
                self.assertEqual(state, dr.load_state(self.directory)["deps"]["repairs"][CAUSE]["state"])
                if state == "asked":
                    comment = next(argv[4] for argv in tools.calls if argv[0] == "issue_decisions.py")
                    self.assertIn(
                        "the owner's: does the new licence suit us?",
                        Path(comment).read_text(encoding="utf-8"))

    def test_a_night_ended_between_a_yield_and_its_back_sends_it_back_ready(self):
        self.unfinished("yielded")
        tools = RepairTools([])
        tools.answers[(BOARD, "resume")] = [(0, "back D1: yielded\n", "")]
        self.assertEqual(0, self.night(tools)[0])
        self.assertEqual(["resume", "tasks back", "usage"], tools.names())
        report = (self.directory / "report.md").read_text(encoding="utf-8")
        self.assertIn(f"{CAUSE}: the repair of #40 gave its seat up", report)
        self.assertNotIn("repair failed", report)

    def test_a_reported_night_with_a_group_unfinished_is_resumed_from_the_new_one(self):
        self.unfinished("week", reported=True)
        tools = RepairTools([])
        tools.answers[(BOARD, "resume")] = [(0, "relaunch D1\n", "")]

        def spawn(*argv):
            tools.children.append(FakeChild(argv))
            tools.children[-1].code = 0
            return tools.children[-1]
        tools.spawn = spawn
        tools.result("D1: handed-back - x")
        code, printed = self.night(tools)
        self.assertEqual(0, code, printed)
        new = sorted(p.name for p in self.directory.parent.iterdir())[-1]
        self.assertNotEqual(self.run_name, new)
        self.assertEqual((BOARD, "resume", self.run_name), tools.calls[0])
        self.assertEqual([(BOARD, "run", self.run_name, "D1")], [child.argv for child in tools.children])
        self.assertIn((BOARD, "tasks", "back", "--tasks", str(self.tasks), "--run", self.run_name, "D1"), tools.calls)
        self.assertEqual("failed", dr.load_state(dr.run_dir(self.root, new))["deps"]["repairs"][CAUSE]["state"])

    def test_a_night_whose_groups_all_closed_is_not_resumed(self):
        self.unfinished("returned", reported=True)
        self.assertEqual([], deps.unfinished_nights(self.root))
        self.unfinished("week", reported=True)
        self.assertEqual([self.run_name], deps.unfinished_nights(self.root))

    def test_beside_dispatch_no_earlier_night_is_resumed(self):
        self.unfinished("week", reported=True)
        tools = RepairTools([])
        code, printed = self.night(tools, beside="20261203-220000")
        self.assertEqual(0, code, printed)
        self.assertEqual([], tools.calls)

    def resumed(self, line, **answers):
        self.setUp()
        self.unfinished()
        tools = RepairTools([])
        tools.answers[(BOARD, "resume")] = [(0, line + "\n", "")]
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        tools.result("D1: handed-back - x")
        for prefix, answer in answers.items():
            tools.answers[(BOARD, prefix)] = [answer]
        self.state_["deps"]["repairs"] = dr.load_state(self.directory)["deps"]["repairs"]
        self.repair = self.repairs(tools, resume=[self.run_name])
        self.repair.attend(self.state_["deps"], lambda: None, lambda: False)
        return tools

    def test_each_resume_line_maps_to_its_action(self):
        finish = ["git pull", "git merge-base", "tasks done", "git-worktree-remove.sh", "git-branch-drop.sh"]
        back = ["tasks back", "issue_decisions.py"]
        table = {
            "refused D1: its executor is still running": ([], [], "running"),
            "refused D1: its worktree .claude/worktrees/deps-40 is gone": ([], [], "stuck"),
            "result D1: its executor ended and its result was not read": (["result", *back], [], "failed"),
            "wait D1: the window resets 2026-12-04T03:00:00+00:00, then relaunch": ([], ["wait"], "waiting"),
            "wait D1: the week resets 2026-12-07T00:00:00+00:00": ([], [], "limit"),
            "relaunch D1": ([], ["run"], "running"),
            "launch D1: moved, never launched": (back, [], "failed"),
            "verify D1": (["verify", *finish], [], "repaired"),
            "done D1: verified, its rows are still In progress": (finish, [], "repaired"),
            "back D1: stopped": (back, [], "failed"),
            "sync-close D1: stopped": ([], [], "stuck"),
        }
        for line, (calls, spawned, state) in table.items():
            with self.subTest(line=line):
                tools = self.resumed(line)
                self.assertEqual(["resume", *calls], tools.names())
                self.assertEqual(spawned, [child.argv[1] for child in tools.children])
                self.assertEqual(state, self.records()[CAUSE]["state"])

    def test_an_executor_still_running_holds_a_slot_and_is_read_when_it_ends(self):
        tools = self.resumed("refused D1: its executor is still running")
        tools.alive.add((self.run_name, "D1"))
        self.assertTrue(self.repair.busy())
        self.assertFalse(self.repair.reap())
        tools.alive.clear()
        # Not at the first reading that finds it gone: its record is written a moment after it ends.
        self.assertFalse(self.repair.reap())
        self.assertTrue(self.repair.reap())
        self.assertEqual(["resume", "result", "tasks back", "issue_decisions.py"], tools.names())

    def test_a_group_held_on_the_account_is_left_for_the_owner_to_lift(self):
        self.setUp()
        self.unfinished("account")
        tools = RepairTools([red(8, oid=OTHER, title="Bump y from 1 to 2")])
        self.state_["deps"]["repairs"] = dr.load_state(self.directory)["deps"]["repairs"]
        events = self.go(tools, resume=[self.run_name])
        self.assertEqual([], tools.calls)
        self.assertEqual([], tools.children)
        self.assertEqual("limit", self.records()[CAUSE]["state"])
        self.assertIn(f"`dispatch_board.py resume {self.run_name}`", self.state_["deps"]["repair_notes"][0])
        self.assertIn("not repaired: an earlier night's repair is held on the account", events[-1]["outcome"])

    def test_beside_dispatch_a_record_left_running_is_not_called_failed(self):
        self.setUp()
        self.unfinished()
        self.state_["deps"]["repairs"] = dr.load_state(self.directory)["deps"]["repairs"]
        tools = RepairTools([])
        self.go(tools, opened="20261203-220000")
        self.assertEqual(
            ("limit", "not resumed: /dispatch run 20261203-220000 is open"),
            (self.records()[CAUSE]["state"], self.records()[CAUSE]["why"]))

    def test_a_repair_that_cannot_be_resumed_does_not_hold_the_night(self):
        gone = (2, "", "refused: state.json is not JSON")
        cases = (
            ("running", {"opened": DISPATCH}, None, f"not resumed: /dispatch run {DISPATCH} is open"),
            ("account", {}, None, "held on the account the API refused"),
            ("running", {}, gone, f"night {{run}} was not resumed: {gone[2]}"))
        # `filed` is the record of a night that died between filing its issue and launching the executor.
        for held, left in ((None, "running"), ("x", "running"), (None, "filed"), ("x", "filed")):
            for status, more, answer, why in cases:
                with self.subTest(held=held, left=left, status=status, more=more):
                    self.setUp()
                    self.unfinished(status, held=held)
                    state = dr.load_state(self.directory)
                    repairs = state["deps"]["repairs"]
                    repairs[CAUSE]["state"] = left
                    if held:
                        repairs[f"held {held}"] = repairs.pop(CAUSE)
                    dr.save_state(self.directory, state)
                    row = pr(7, title="Bump x from 1 to 2") if held else red(7)
                    tools = RepairTools([row], **({"hold": (held,)} if held else {}))
                    if answer:
                        tools.answers[(BOARD, "resume")] = [answer]
                    more = more or {"resume": [self.run_name]}
                    self.assertEqual("nothing left to move", self.loop(tools, **more))
                    self.assertEqual([], tools.children)
                    [record] = dr.load_state(self.directory)["deps"]["repairs"].values()
                    self.assertEqual(("limit", why.format(run=self.run_name)), (record["state"], record["why"]))
                    report = deps.write_report(self.root, self.run_name, []).read_text(encoding="utf-8")
                    waiting = report.split("## Still waiting")[1].split("## ")[0]
                    self.assertIn("- #7 ", waiting)

    def test_a_claimed_merge_is_verified_though_its_night_was_not_resumed(self):
        self.unfinished("merged-claimed")
        state = dr.load_state(self.directory)
        state["deps"]["repairs"][CAUSE]["state"] = "verify"
        dr.save_state(self.directory, state)
        tools = RepairTools([red(7)], [])
        tools.answers[(BOARD, "resume")] = [(2, "", "refused: state.json was held by another writer")]
        tools.answers[(BOARD, "verify")] = [(0, f"verified {MERGED}\n", "")]
        self.assertEqual("nothing left to move", self.loop(tools, resume=[self.run_name]))
        self.assertEqual("repaired", dr.load_state(self.directory)["deps"]["repairs"][CAUSE]["state"])

    def test_a_night_that_resumes_a_stopped_one_takes_its_stop_file_away(self):
        for line, ran in (
            ("relaunch D1", "run"),
            ("wait D1: the window resets 2026-12-04T03:00:00+00:00, then relaunch", "wait")
        ):
            with self.subTest(line=line):
                self.setUp()
                self.unfinished("relaunch", reported=True)
                stop, seen = self.directory / "STOP", []
                stop.write_text("", encoding="utf-8")
                tools = RepairTools([])
                tools.answers[(BOARD, "resume")] = [(0, line + "\n", "")]
                tools.result("D1: handed-back - x")
                spawn = tools.spawn

                def look(*argv):
                    seen.append((argv[1], stop.exists()))
                    child = spawn(*argv)
                    child.code = 0
                    return child
                tools.spawn = look
                self.assertEqual(0, self.night(tools)[0])
                self.assertEqual((ran, False), seen[0])

    def test_a_stop_file_stays_where_nothing_is_resumed(self):
        for name, more, halted in (
            ("the night's own", {}, False),
            ("the night has ended", {}, True),
            ("an earlier night's, unread", {"resume": (2, "", "refused: x")}, False)
        ):
            with self.subTest(name):
                self.setUp()
                self.unfinished("relaunch")
                earlier = self.run_name
                stop = self.directory / "STOP"
                stop.write_text("", encoding="utf-8")
                if name != "the night's own":
                    self.run_name = LATER
                tools = RepairTools([])
                tools.answers[(BOARD, "resume")] = [more.get("resume", (0, "", ""))]
                self.repair = self.repairs(tools, resume=[earlier])
                self.repair.attend(self.state_["deps"], lambda: None, lambda: halted)
                self.assertTrue(stop.exists())

    def test_a_week_still_running_ends_the_night(self):
        self.resumed("wait D1: the week resets 2026-12-07T00:00:00+00:00")
        self.assertEqual("the usage limit (week)", self.repair.ended)

    def test_a_resume_that_cannot_be_read_is_reported(self):
        tools = self.resumed("x", resume=(2, "", "refused: state.json is not JSON"))
        self.assertEqual(["resume"], tools.names())
        self.assertIn("state.json is not JSON", self.state_["deps"]["repair_notes"][0])

    def test_a_record_no_resume_line_names_is_not_left_running(self):
        tools = self.resumed("")
        self.assertEqual(["resume"], tools.names())
        self.assertEqual("failed", self.records()[CAUSE]["state"])

    def test_a_group_with_no_record_is_resumed_by_its_state(self):
        self.setUp()
        self.unfinished()
        tools = RepairTools([])
        tools.answers[(BOARD, "resume")] = [(0, "back D1: stopped\n", "")]
        self.repair = self.repairs(tools, resume=[self.run_name])
        self.repair.attend(self.state_["deps"], lambda: None, lambda: False)
        self.assertEqual(("issue_decisions.py", "comment", "40"), tools.calls[-1][:3])

    def test_a_resumed_night_keeps_its_asked_and_rerun_heads(self):
        self.unfinished()
        tools = RepairTools([])
        tools.answers[(BOARD, "resume")] = [(0, "back D1: handed-back\n", "")]
        self.night(tools)
        notes = dr.load_state(self.directory)["deps"]
        self.assertEqual(([OID], [OTHER]), (notes["asked"], notes["rerun"]))
        self.assertEqual([7], notes["repairs"][CAUSE]["prs"])


class TheSoleWriterClaimNamesTheRepair(unittest.TestCase):
    """A repair running when /dispatch opens still ends its row, so each document that states the dispatcher's
    sole write as the rule names that write where it states it. A runbook line telling an executor to skip its own
    write restates the claim for that executor only, and is not read here."""

    DOCS = (
        "docs/commands/deps.md",
        "docs/commands/dispatch.md",
        "docs/harness/working-rules.md",
        ".claude/commands/dispatch.md")

    def test_each_claim_names_the_repair_s_done_or_back(self):
        root = Path(__file__).resolve().parents[2]
        for name in self.DOCS:
            paragraphs = [" ".join(p.split()) for p in (root / name).read_text(encoding="utf-8").split("\n\n")]
            claims = [p for p in paragraphs if re.search(r"\bis the (?:task )?list's (?:only|one) writer", p)]
            with self.subTest(doc=name):
                self.assertTrue(claims, "the claim moved, so this case no longer reads it")
                for claim in claims:
                    self.assertIn("repair already running", claim)
                    self.assertIn("`tasks done` or `back`", claim)


if __name__ == "__main__":
    unittest.main()
