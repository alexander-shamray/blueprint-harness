"""deps_run.py's repair: one issue a red cause, one executor an issue, and what each of its endings leaves."""

import json
import os
import re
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


def issue(number, title=f"Dependabot red: {CAUSE}", state="OPEN"):
    return {"number": number, "title": title, "state": state, "labels": [], "updatedAt": "2026-12-01T00:00:00Z"}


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

    def repairs(self, tools, pairs=2, closed=None, resume=()):
        return deps.Repairs(self.root, self.run_name, tools, self.tasks, pairs, closed, resume)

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
        return deps.night_loop(self.root, self.run_name, tools, self.repair, cutoff or NOW + timedelta(hours=5),
                               lambda: self.now, self.sleep)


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
        self.assertEqual(["bump the npm group set 0a1b2c with 2 updates",
                          "bump the npm group set 3d4e5f with 2 updates"], list(deps.causes(rows)))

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

    def test_a_cause_with_a_closed_issue_is_reported_not_repaired(self):
        tools = RepairTools([red()], issues=[issue(31, state="CLOSED")])
        self.assertEqual((7, "report", "repaired once by #31 and still red"), facts(self.go(tools))[-1])
        self.assertEqual([], tools.calls)

    def test_an_open_issue_outranks_a_closed_one(self):
        found = [issue(30, state="CLOSED"), issue(31), issue(32, state="CLOSED")]
        self.assertEqual(("open", 31), deps.cause_state(CAUSE, found))
        self.assertEqual(("closed", 32), deps.cause_state(CAUSE, [found[0], found[2]]))
        self.assertEqual(("new", None), deps.cause_state(CAUSE, []))

    def test_a_title_is_matched_whole(self):
        near = [issue(31, title=f"Dependabot red: {CAUSE} and more"), issue(32, title=CAUSE)]
        self.assertEqual(("new", None), deps.cause_state(CAUSE, near))

    def test_a_state_github_never_named_is_not_read_as_new(self):
        self.assertEqual(("open", 31), deps.cause_state(CAUSE, [issue(31, state="SURPRISE")]))

    def test_an_issue_a_stranger_opened_under_the_title_is_no_earlier_repair(self):
        for state in ("OPEN", "CLOSED"):
            with self.subTest(state=state):
                self.setUp()
                tools = RepairTools([red()], issues=[issue(31, state=state)])
                tools.owned_issues = frozenset()
                self.assertEqual((7, "report", "not repaired: #31 carries the cause's title and is not the owner's"),
                                 facts(self.go(tools))[-1])
                self.assertEqual([], tools.calls)

    def test_an_authorship_that_cannot_be_read_repairs_nothing(self):
        tools = RepairTools([red()], issues=[issue(31)])
        tools.owned_issues = deps.Unread("gh-issue-owned.sh exited 1")
        events = self.go(tools)
        self.assertEqual([], tools.calls)
        self.assertIn("whether #31 is the owner's could not be read", events[-1]["outcome"])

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
        self.assertEqual(("open", 31), deps.cause_state(cause, [issue(31, title=f"Dependabot red: {cause}")]))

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
        self.assertEqual((7, "report", "not repaired: gh-issue-hand.sh exited 3: cannot resolve this checkout"),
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
        self.assertEqual(["gh-issue-hand.sh", "tasks place", "git-worktree-fork.sh", "tasks move", "launch"],
                         tools.names())
        tasks, run = str(self.tasks), self.run_name
        branch, worktree = "fix/deps-bump-x-from-1-to-2-40", ".claude/worktrees/deps-40"
        self.assertEqual([(BOARD, "tasks", "place", "--tasks", tasks, "--run", run, "1", "D1", "40"),
                          ("git-worktree-fork.sh", worktree, branch),
                          (BOARD, "tasks", "move", "--tasks", tasks, "--run", run, "D1", "--branch", branch,
                           "--worktree", worktree),
                          (BOARD, "launch", run, "D1", "--tasks", tasks, "--branch", branch, "--worktree", worktree)],
                         tools.calls[1:])
        self.assertEqual([(BOARD, "run", run, "D1")], [child.argv for child in tools.children])
        self.assertEqual("running", self.records()[CAUSE]["state"])

    def test_the_placement_file_holds_opus_and_the_cells(self):
        self.go(RepairTools([red()]))
        cells = json.loads((self.directory / "place-40.json").read_text(encoding="utf-8"))
        self.assertEqual({"task": f"Repair the red Dependabot bump: {CAUSE}", "labels": "bug, medium, code",
                          "depends": "none", "model": "Opus", "conflicts": "none"}, cells)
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
        self.assertEqual((BOARD, "tasks", "back", "--tasks", str(self.tasks), "--run", self.run_name, "D1"),
                         tools.calls[-1])
        self.assertEqual([], tools.children)
        self.assertEqual((7, "report", "repair not started (#40): launch refused: refused: D1 is not launched: "
                          "main is red: #9 u"), facts(events)[-1])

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
        self.assertEqual(["result", "verify", "git pull", "git merge-base", "tasks done", "git-worktree-remove.sh",
                          "git-branch-drop.sh"], tools.names())
        self.assertIn(("git", "pull", "--ff-only"), tools.calls)
        self.assertIn(("git", "merge-base", "--is-ancestor", MERGED, "main"), tools.calls)
        self.assertEqual(("git-worktree-remove.sh", ".claude/worktrees/deps-40", "fix/deps-bump-x-from-1-to-2-40"),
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
        tools.answers[(BOARD, "verify")] = [(2, "", "refused: GitHub could not be read"),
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
        self.assertEqual((BOARD, "result", self.run_name, "D1", "--refused", "refused: no claude on PATH"),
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
        self.assertEqual(("limit", "its executor outlasted the night: the next one reads it"),
                         (record["state"], record["why"]))
        self.assertFalse(self.repair.busy())

    def test_a_record_an_earlier_attempt_left_mid_launch_is_not_launched_again(self):
        tools = RepairTools([red(7)])
        self.state_["deps"]["repairs"] = {CAUSE: {"issue": 40, "run": self.run_name, "prs": [7], "state": "filed",
                                                  "why": "", "notes": []}}
        events = self.go(tools)
        self.assertEqual([], tools.calls)
        self.assertEqual((7, "report", "repair failed (#40): an earlier attempt at the night ended before its "
                          "repair did"), facts(events)[-1])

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
        tools = self.script("gh-issue-hand.sh", '#!/usr/bin/env bash\nread -r title\n'
                            'echo "$1 $2 $3 [$title] ${HARNESS_DISPATCHED-unset}"\n')
        self.assertEqual((0, "bug medium code [Dependabot red: é] 1\n", ""),
                         tools.call("gh-issue-hand.sh", "bug", "medium", "code", stdin="Dependabot red: é\n\nbody\n",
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
            self.assertEqual((-1, "", f"gh-issue-hand.sh took over {deps.REPAIR_TIMEOUT} s"),
                             tools.call("gh-issue-hand.sh", "bug", "medium", "code", stdin="t\n"))

    def test_a_helper_s_exit_and_stderr_come_back(self):
        tools = self.script("git-worktree-fork.sh", "#!/usr/bin/env bash\necho no >&2\nexit 4\n")
        self.assertEqual((4, "", "no\n"), tools.call("git-worktree-fork.sh", "w", "b"))

    def test_a_python_command_runs_from_the_checkout_s_scripts(self):
        tools = self.script("dispatch_board.py", "import os, sys\nprint(sys.argv[1:], 'HARNESS_DISPATCHED' in "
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
        tools = self.script("dispatch_board.py", "import sys\nprint('waited 0 s')\n"
                            "print('refused: x', file=sys.stderr)\nsys.exit(2)\n")
        child = tools.spawn("dispatch_board.py", "run", "r", "D1")
        child.process.wait(timeout=60)
        self.assertEqual(2, child.poll())
        self.assertEqual(["waited 0 s", "refused: x"], child.output().splitlines())

    def test_an_executor_is_alive_by_its_pid_file(self):
        run = deps.start_night(self.root, 2, NOW)
        tools = deps.Tools(self.root)
        self.assertFalse(tools.executor_alive(run, "D1"))
        (dr.run_dir(self.root, run) / "D1.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        self.assertTrue(tools.executor_alive(run, "D1"))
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
        state["deps"]["repairs"] = {CAUSE: {"issue": 40, "run": self.run_name, "group": "D1", "prs": [7],
                                            "why": "", "notes": [], **record}}
        state["groups"]["D1"] = {"status": "done", "usage": {"input_tokens": 5, "output_tokens": 7},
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


class BesideDispatchAndResuming(Repairing):

    def test_beside_an_open_dispatch_run_nothing_is_repaired(self):
        tools = RepairTools([pr(7, title="Bump z from 1 to 2"), red(8, oid=OTHER)], [red(8, oid=OTHER)])
        events = self.go(tools, closed="/dispatch run 20261203-220000 is open")
        self.assertEqual([("merge", 7, OID)], tools.writes)
        self.assertEqual((8, "report", "not repaired: /dispatch run 20261203-220000 is open"), facts(events)[-1])
        self.assertEqual("Needs a human", deps.section_of([events[-1]]))
        self.assertEqual([], tools.calls)
        self.assertNotIn("issues", tools.log)

    def test_a_dispatch_run_opened_mid_night_stops_the_next_launch(self):
        tools = RepairTools([red(7)], [red(7), red(8, oid=OTHER, title="Bump y from 1 to 2")])
        opened = []
        self.repair = deps.Repairs(self.root, self.run_name, tools, self.tasks, 2,
                                   beside=lambda: opened and "/dispatch run 20261204-013000 is open" or None)
        self.repair.attend(self.state_["deps"], lambda: None, lambda: False)
        self.go(tools)
        self.assertEqual(1, len(tools.filed))
        opened.append(1)
        events = self.go(tools)
        self.assertEqual(1, len(tools.filed))
        self.assertEqual(1, len(tools.children))
        self.assertEqual((8, "report", "not repaired: /dispatch run 20261204-013000 is open"), facts(events)[-1])
        self.assertEqual((7, "wait", "repair running: #40"), facts(events)[-2])

    def test_a_night_asks_about_dispatch_again_before_each_launch(self):
        asked = []

        def dispatch_open(root, tasks):
            asked.append(1)
            return "20261204-013000" if len(asked) > 1 else None
        self.now = NOW + timedelta(hours=1)
        tools = RepairTools([red(7)])
        state = dr.load_state(self.directory)
        state["deps"]["rerun"] = [OID]
        dr.save_state(self.directory, state)
        with mock.patch.object(deps, "dispatch_open", dispatch_open),                 mock.patch.object(deps, "task_list", lambda root: self.tasks):
            code, printed = cli(["night", "--until", (self.now + timedelta(minutes=4)).isoformat()],
                                root=self.root, run_command=lambda argv: 0, clock=lambda: self.now, tools=tools,
                                sleep=self.sleep, kernel32=FakeKernel32())
        self.assertEqual(0, code, printed)
        self.assertEqual([], tools.calls)
        self.assertIn("not repaired: /dispatch run 20261204-013000 is open",
                      (self.directory / "report.md").read_text(encoding="utf-8"))

    def night(self, tools, *flags, beside=None):
        self.now = NOW + timedelta(hours=1)

        def sleep(seconds):
            self.now += timedelta(seconds=seconds)
        with mock.patch.object(deps, "dispatch_open", lambda root, tasks: beside), \
                mock.patch.object(deps, "task_list", lambda root: self.tasks):
            return cli(["night", *flags], root=self.root, run_command=lambda argv: 0, clock=lambda: self.now,
                       tools=tools, sleep=sleep, kernel32=FakeKernel32())

    def unfinished(self, status="running", reported=False):
        state = dr.load_state(self.directory)
        state["groups"]["D1"] = {"status": status, "issues": [40], "branch": "fix/deps-x-40",
                                 "worktree": ".claude/worktrees/deps-40", "merge_oid": MERGED}
        state["deps"]["repairs"] = {CAUSE: {"issue": 40, "run": self.run_name, "group": "D1", "prs": [7],
                                            "branch": "fix/deps-x-40", "worktree": ".claude/worktrees/deps-40",
                                            "state": "running", "why": "", "notes": []}}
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
        self.assertIn((BOARD, "tasks", "back", "--tasks", str(self.tasks), "--run", self.run_name, "D1"),
                      tools.calls)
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
        self.go(tools, closed="/dispatch run 20261203-220000 is open")
        self.assertEqual(("limit", "not resumed: /dispatch run 20261203-220000 is open"),
                         (self.records()[CAUSE]["state"], self.records()[CAUSE]["why"]))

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

    DOCS = ("docs/commands/deps.md", "docs/commands/dispatch.md", "docs/harness/working-rules.md",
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
