"""The --dispatched token changes only section 6.2's list and the consequences docs/commands/ship.md spells out.

Nobody is awake to read what an executor did with it, so each case reads the
command text the executor is given, and the file it writes is held to the
validator the dispatcher reads it with."""

import json
import re
import unittest
from pathlib import Path

import dispatch_board
import dispatch_run

ROOT = Path(__file__).resolve().parents[2]
SHIP = ROOT / ".claude" / "commands" / "ship.md"
BRANCH = ROOT / ".claude" / "commands" / "branch.md"
ARGUMENT = ROOT / "docs" / "commands" / "ship.md"

# The grants as they stood before the token: one that needed a new grant would
# be a wider change than section 6.2's, so these are literals, not a read. The create grant is the helper's since
# plan 5 Task 3 withdrew the raw `gh pr create`: a swap in place, not a grant the token added. So is the
# check-auditor's: step 2's audits ran as an ungranted, undenied `general-purpose` before it.
GRANTS_BEFORE = (
    "Read",
    "Grep",
    "Glob",
    "Write",
    "Skill",
    "Agent(branch-reviewer)",
    "Agent(check-auditor)",
    "EnterWorktree",
    "ExitWorktree",
    "Bash(git status:*)",
    "Bash(git diff:*)",
    "Bash(git branch --list:*)",
    "Bash(git branch --show-current)",
    "Bash(git branch -a)",
    "Bash(git log:*)",
    "Bash(git fetch origin:*)",
    "Bash(bash .claude/scripts/git-branch-create.sh:*)",
    "Bash(bash .claude/scripts/git-worktree-fork.sh:*)",
    "Bash(bash .claude/scripts/git-switch-existing.sh:*)",
    "Bash(bash .claude/scripts/git-rebase-onto-main.sh:*)",
    "Bash(git rev-parse:*)",
    "Bash(git worktree list:*)",
    "Bash(ls:*)",
    "Bash(git add:*)",
    "Bash(git commit:*)",
    "Bash(bash .claude/scripts/git-unstage.sh:*)",
    "Bash(git push -u origin:*)",
    "Bash(git push origin:*)",
    "Bash(wc:*)",
    "Bash(bash .claude/scripts/gh-pr-create.sh:*)",
    "Bash(bash .claude/scripts/pr-state.sh:*)",
    "Bash(bash .claude/scripts/pr-for-branch.sh:*)",
    "Bash(bash .claude/scripts/git-trailer-pr.sh:*)",
    "Bash(gh pr checks:*)",
    "Bash(bash .claude/scripts/gh-pr-merge.sh:*)",
    "Bash(git pull --ff-only)",
    "Bash(git merge-base --is-ancestor:*)",
    "Bash(bash .claude/scripts/git-worktree-remove.sh:*)",
    "Bash(git worktree prune:*)",
    "Bash(bash .claude/scripts/pr-locality.sh:*)",
    "Bash(bash .claude/scripts/gh-issue-hand.sh:*)",
    "Bash(bash .claude/scripts/system-sleep.sh)",
)
DROP_GRANTS = ("Bash(bash .claude/scripts/git-branch-drop.sh:*)",)
# Step 6's red-main read, and its merge-time guard (test_main_red_guard.py), which a dispatched run starts too.
MAIN_RED_GRANTS = ("Bash(bash .claude/scripts/main-red-open.sh)", "Bash(bash .claude/scripts/main-red-guard.sh:*)")
# Step 1's index reads (test_index_query_hint.py), which a dispatched run needs its own grants to name too.
INDEX_GRANTS = (
    "Bash(bash .claude/skills/codebase-index/scripts/cbx search:*)",
    "Bash(bash .claude/skills/codebase-index/scripts/cbx refs:*)",
    "Bash(bash .claude/skills/codebase-index/scripts/cbx impact:*)")
# The sync row's grants (test_ship_sync.py): a dispatched sync's reads and its one filing must be named by the
# run's own grants, since an ungranted command is the auto classifier's to refuse. The shard runner sits among them
# for its place in the frontmatter: it serves a target's *Ship checks*, not the sync.
SYNC_GRANTS = (
    "Bash(py -3.14 .claude/scripts/sync_pr.py:*)",
    "Bash(bash .claude/scripts/git-worktree-sync.sh:*)",
    "Bash(bash .claude/scripts/gh-issue-harness.sh:*)",
    "Bash(bash .claude/scripts/gh-issue-sibling.sh:*)",
    "Bash(bash .claude/scripts/gh-issue-batch.sh:*)",
    "Bash(py -3.14 .claude/scripts/shard-harness-suite.py)",
    "Bash(py -3.14 .claude/scripts/shard-harness-suite.py --selective)",
    "Bash(bash .claude/scripts/gh-issue-list.sh)",
    "Bash(bash .claude/scripts/gh-issue-suppresses.sh:*)")
BRANCH_GRANTS_BEFORE = (
    "Read",
    "Grep",
    "EnterWorktree",
    "Bash(git status:*)",
    "Bash(git diff:*)",
    "Bash(git branch --list:*)",
    "Bash(git branch --show-current)",
    "Bash(git branch -a)",
    "Bash(git log:*)",
    "Bash(git fetch origin:*)",
    "Bash(bash .claude/scripts/git-branch-create.sh:*)",
    "Bash(bash .claude/scripts/git-worktree-fork.sh:*)",
    "Bash(git rev-parse:*)",
    "Bash(git worktree list:*)",
    "Bash(ls:*)",
)

# The run-less task-list moves: /branch starts a row, /pr marks it, /ship ends it; each skips under the token.
TASK_GRANTS = tuple(f"Bash(py -3.14 .claude/scripts/dispatch_board.py tasks {action}:*)"
                    for action in ("start", "state", "done", "back"))
# A dispatched hand-back's resume.json is the helper's to write, so the receipt it names is derived, never typed:
# one of the two grants beyond section 6.2's list, which GRANTS_BEFORE's rule above otherwise holds.
HANDOFF_GRANTS = ("Bash(py -3.14 .claude/scripts/dispatch_board.py handoff:*)",)
# The other: under the token, step 5.2's widening of an open pull request's Touch set first asks what the night holds.
HELD_GRANTS = ("Bash(py -3.14 .claude/scripts/dispatch_board.py held:*)",)
# What one pull request takes of the `Low findings batch`.
PART_GRANTS = ("Bash(py -3.14 .claude/scripts/dispatch_board.py batch:*)",)
# Step 6's wait on the checks.
CHECKS_GRANTS = ("Bash(bash .claude/scripts/pr-checks.sh:*)",)
# Step 6's repair of a red commit or closure gate, which a dispatched run makes rather than hand the change back.
REPAIR_GRANTS = tuple(f"Bash(bash .claude/scripts/{name}.sh:*)"
                      for name in ("commit-form", "git-reword-pr", "gh-pr-body", "pr-closure-input"))
# Step 5's check of the paths a round's brief names, before the reviewer is spawned (test_review_brief.py).
BRIEF_GRANTS = ("Bash(py -3.14 .claude/scripts/review_brief.py:*)",)
# Step 2's one lock for the machine's heavy work (test_heavy_work.py).
HEAVY_GRANTS = ("Bash(py -3.14 .claude/scripts/heavy_work.py:*)",)
# The wait for GitHub's hourly limit (test_gh_limit.py).
LIMIT_GRANTS = ("Bash(py -3.14 .claude/scripts/gh_limit.py:*)",)

SKIP_WRITE = "Under --dispatched, skip this write"
WHY = "(why: docs/commands/ship.md, *Dispatched: the one token /dispatch passes*)"


def flat(text):
    # Backticks and line breaks are layout, not wording: a rewrap must not fail a case.
    return " ".join(text.replace("`", "").split())


def between(text, start, end):
    """The text from `start` up to the first `end` after it; a missing marker fails the case as a missing rule."""
    first = text.find(start)
    last = text.find(end, first + len(start)) if first >= 0 else -1
    if last < 0:
        raise AssertionError(f"{start!r} then {end!r} is not in the text")
    return text[first:last]


def ship():
    return SHIP.read_text(encoding="utf-8")


def ship_step_6():
    return between(ship(), "6. **Merge, then tear", "7. **Sleep, only when asked.**")


def ship_report():
    text = ship()
    return text[text.index("\n## Report"):]


def branch_step_5():
    return between(BRANCH.read_text(encoding="utf-8"), "5. **Create the workspace", "\n## Report")


def grants(path):
    front = path.read_text(encoding="utf-8").split("---")[1]
    line = next(ln for ln in front.splitlines() if ln.startswith("allowed-tools:"))
    return tuple(item.strip() for item in line.split(":", 1)[1].split(","))


def result_skeleton():
    """The JSON block the Report section shows, parsed: what an executor copies."""
    report = ship_report()
    block = between(report, "```json", "\n```")
    return json.loads(block[len("```json"):])


class TheDispatchedTokenChangesOnlyWhatTheSpecLists(unittest.TestCase):

    def test_it_is_a_standalone_token_like_sleep(self):
        text = flat(ship())
        self.assertIn("standalone token --dispatched <run-dir>", text)
        self.assertIn("standalone token --sleep", text, "the form the new token copies is gone")
        front = ship().split("---")[1]
        hint = next(ln for ln in front.splitlines() if ln.startswith("argument-hint:"))
        self.assertIn("[--sleep] [--dispatched <run-dir>]", hint)

    def test_step_1_hands_branch_the_token_with_its_value(self):
        step = flat(between(ship(), "1. **`/branch`**", "2. **Checks**"))
        self.assertIn("Under --dispatched, /branch is handed the token with its value", step)

    def test_both_task_list_writes_are_skipped(self):
        # The skip follows the write it names, so it cannot be read as about another line.
        for name, text, write in (
                ("ship.md step 6", flat(ship_step_6()), "end this change's *In progress* rows"),
                ("branch.md step 5", flat(branch_step_5()), "add the change to *In progress*")):
            with self.subTest(where=name):
                self.assertIn(SKIP_WRITE, text)
                self.assertLess(text.index(write), text.index(SKIP_WRITE))

    def test_the_task_list_is_written_nowhere_under_the_token(self):
        # `.harness/agent-rules.md`, *Working in a target*, and the owner's memory tell a session that files an issue
        # to update the list; this overrides both.
        rule = between(
            flat(between(ship(), "## It runs to the end", "## Resume, don't restart")),
            "Under the standalone token --dispatched <run-dir>",
            "(why:")
        self.assertIn("writes the task list nowhere, even when it files or closes an issue", rule)
        self.assertIn("what it files goes only in the result's filed", rule)

    def test_a_step_status_is_not_a_reply(self):
        # A headless session exits when its turn ends, so a step report sent as a reply is the last thing it does.
        rule = between(
            flat(between(ship(), "## It runs to the end", "## Resume, don't restart")),
            "Under the standalone token --dispatched <run-dir>",
            "(why:")
        self.assertIn("It keeps its turn until the result is written, the turn's one end", rule)
        # A table or verdict line before the result ended blueprint-admin's D4 after step 3.
        self.assertIn(
            "a step's status, the report /commit or /pr closes on included, is not a reply, so no status "
            "table and no apply line precedes the result",
            rule)
        self.assertIn("the next step follows in the same turn", rule)
        self.assertIn("each shell read is one command its grants name", rule)

    def test_step_6_neither_exits_nor_removes_the_worktree(self):
        step = ship_step_6()
        skip = between(flat(step), SKIP_WRITE, "(why:")
        self.assertIn("only lines 1 and 8 run", skip)
        self.assertIn("no ExitWorktree", skip)
        self.assertIn("no git-worktree-remove.sh", skip)
        # The numbers name lines of the nine-line block, so the block is read for them.
        numbered = {m.group(2): m.group(1) for m in re.finditer(r"^(.*)# (\d)\.(?: |$)", step, re.MULTILINE)}
        self.assertEqual(sorted(numbered), [str(n) for n in range(1, 10)])
        self.assertIn("ExitWorktree", numbered["2"])
        self.assertIn("git-worktree-remove.sh", numbered["7"])
        self.assertIn("pr-state.sh", numbered["1"], "line 1, the verification, is kept")
        self.assertIn("git worktree prune", numbered["8"], "line 8, the prune, is kept")
        self.assertIn(
            "git-branch-drop.sh",
            numbered["9"],
            "line 9, the drop, is the dispatcher's once the run skips it")

    def test_step_0_leaves_a_finished_worktree_to_the_dispatcher(self):
        # A relaunch onto a branch that merged meets step 0's teardown before step 6's skip.
        step = flat(between(ship(), "0. **Start from the main checkout", "1. **`/branch`**"))
        rule = between(step, "Under --dispatched, a finished branch", "(why:")
        self.assertIn("the *already merged* row's included", rule)
        for skipped in ("no ExitWorktree", "no teardown below", "no git-worktree-remove.sh"):
            with self.subTest(skipped=skipped):
                self.assertIn(skipped, rule)
        self.assertIn("verify MERGED from pr-for-branch.sh and pr-state.sh, write the result and end the run", rule)
        self.assertLess(step.index(rule), step.index("Then the teardown."), "the rule precedes what it skips")

    def test_every_ending_the_report_names_is_a_result_the_dispatcher_accepts(self):
        # Built from the endings table's own cells, so a rule the validator refuses fails here, not at night.
        skeleton = result_skeleton()
        table = between(ship_report(), "| Ending |", "\n\n")
        rows = [[cell.strip() for cell in ln.strip("|").split("|")] for ln in table.splitlines()[2:]]
        endings = {}
        for label, outcome_cell, end_cell, reason_cell in rows:
            outcome = re.match(r"`([a-z-]+)`", outcome_cell).group(1)
            merged = outcome == "merged"
            ends = [None] if end_cell.startswith("`null`") else ["clean"] + ([None] if "`null`" in end_cell else [])
            for review_end in ends:
                data = {
                    **skeleton,
                    "issues": [826, 827],
                    "outcome": outcome,
                    "pr": 1700 if merged else None,
                    "merge_oid": "a" * 40 if merged else None,
                    "rounds": [] if "rounds: []" in outcome_cell else [
                        {"kind": "full", "raised": 2, "fixed": 1, "refused": 1}],
                    "review_end": review_end,
                    "reason": None if reason_cell == "`null`" else reason_cell}
                with self.subTest(ending=label, review_end=review_end):
                    got = dispatch_run.validate_result(data, "G1", [826, 827])
                    self.assertIsInstance(got, dispatch_run.Result, getattr(got, "why", ""))
            endings[label] = outcome
        self.assertEqual(set(endings.values()), set(dispatch_run.OUTCOMES))
        self.assertEqual(endings["Step 0 found the PR merged, the predicate holding"], "merged")
        self.assertIn("closed unmerged", table)

    def test_filed_is_defined_as_the_spec_defines_it(self):
        self.assertIn("filed is every issue filed or commented on, by number", flat(ship_report()))

    def test_the_report_leaves_the_teardown_to_the_dispatcher(self):
        merge_line = flat(between(ship_report(), "- **The merge and the workspace**", "\n\n"))
        self.assertIn(
            'Under --dispatched, the pull, containment and removal are the dispatcher\'s: say '
            '"teardown left to /dispatch"',
            merge_line)

    def test_the_two_hand_back_cases_are_named(self):
        section = flat(between(ship(), "## It runs to the end", "## Resume, don't restart"))
        self.assertIn("two more things, beyond the sync section's own, hand the change back unmerged", section)
        for case in ("a resource only the owner has", "no ## Owner decisions entry settles it"):
            with self.subTest(case=case):
                self.assertIn(case, section)
        # The Edit-deny lift lets the session edit under .claude/, so only a refusal of such an edit hands back.
        self.assertIn(
            "An edit under .claude/ is neither: the session makes it, and only a refusal of it hands back",
            section)
        self.assertNotIn("needs an edit under .claude/", section)
        self.assertIn("Every other judgement is the recommended option, named in the result's decisions", section)
        # The clause `_prompt_for` writes is the one the executor is told answers both.
        self.assertIn(
            f"The launcher's {dispatch_run.APPROVED_CLAUSE} …) clause settles both for the PR it names",
            section)
        self.assertIn(flat(WHY), section)

    def test_the_result_names_every_field_of_the_spec(self):
        skeleton = result_skeleton()
        self.assertEqual(tuple(skeleton), dispatch_board.RESULT_KEYS)
        self.assertEqual(tuple(skeleton["outcome"].split(" | ")), dispatch_run.OUTCOMES)
        self.assertEqual(tuple(skeleton["review_end"].split(" | ")), dispatch_run.REVIEW_ENDS)
        self.assertEqual(tuple(skeleton["rounds"][0]), dispatch_run.ROUND_KEYS)
        self.assertEqual(tuple(skeleton["rounds"][0]["kind"].split(" | ")), dispatch_run.ROUND_KINDS)
        self.assertEqual(sorted(skeleton["workspace"]), ["removed", "worktree"])
        self.assertIs(skeleton["workspace"]["removed"], False, "under the token the session removes nothing")

    def test_the_result_path_and_group_come_from_the_argument(self):
        report = flat(ship_report())
        self.assertIn("Under --dispatched, end by writing <run-dir>/<group>.json", report)
        self.assertIn("the group read from the argument's leading #<group>-<n>[+<n>] tag", report)
        self.assertIn(flat(WHY), report)

    def test_the_prompt_the_dispatcher_builds_reads_back_as_that_path(self):
        # Read as ship.md tells the executor to read it, the prompt names the file absorb copies.
        rows = tuple(dispatch_board.Row("Remaining", 1, "G1", n, str(n), (), "") for n in (826, 827))
        group = dispatch_board.Group("G1", 1, rows, "Opus")
        text = dispatch_run.prompt(group, "narrow the grant", "20261101-220000")
        tag = re.match(r"/ship #([A-Z]\d+)-(\d+(?:\+\d+)*) ", text)
        run_dir = re.search(r" --dispatched (\S+)$", text)
        self.assertIsNotNone(tag, text)
        self.assertIsNotNone(run_dir, text)
        self.assertEqual(tag.group(1), "G1")
        self.assertEqual([int(n) for n in tag.group(2).split("+")], [826, 827])
        self.assertEqual(
            Path(run_dir.group(1)) / f"{tag.group(1)}.json",
            Path("artifacts", "dispatch", "20261101-220000", "G1.json"))

    def test_the_result_is_written_on_every_stop(self):
        report = flat(ship_report())
        self.assertIn("on a merge, a hand-back, each of the six stops and a run step 0 ended alike", report)
        # "Six" is a count of the stop table's rows, held here so the sentence stays true.
        table = between(ship(), "**Six things still stop the chain**", "\n\n- ")
        rows = [ln for ln in table.splitlines() if ln.startswith("| ") and not ln.startswith("| |")]
        self.assertEqual(len(rows), 6)

    def test_a_missing_case_is_written_not_a_stop(self):
        # The case lives under .claude/scripts/, which the Edit-deny lift lets the session edit.
        table = between(ship(), "**Six things still stop the chain**", "\n\n- ")
        self.assertNotIn("lacks its case", table)
        step = flat(between(ship(), "**One check holds whatever the class", "Run the checks **before"))
        self.assertIn("A refusal is the case still to write, not a stop.", step)
        self.assertIn("Add a case that fails without the fix", step)
        self.assertNotIn("A refusal stops the chain", step)
        argument = flat(ARGUMENT.read_text(encoding="utf-8"))
        self.assertIn("A refusal is the case still to write, not a stop.", argument)
        self.assertNotIn("denied editing", argument)

    def test_the_grants_did_not_change(self):
        self.assertEqual(
            grants(SHIP),
            GRANTS_BEFORE + SYNC_GRANTS + DROP_GRANTS + MAIN_RED_GRANTS + INDEX_GRANTS
            + TASK_GRANTS + HANDOFF_GRANTS + HELD_GRANTS + PART_GRANTS + CHECKS_GRANTS + REPAIR_GRANTS + BRIEF_GRANTS
            + HEAVY_GRANTS + LIMIT_GRANTS)
        self.assertEqual(grants(BRANCH), BRANCH_GRANTS_BEFORE + TASK_GRANTS[:1])
        self.assertIn("Write", GRANTS_BEFORE, "the result is written with a tool the command already holds")

    def test_a_red_gate_over_this_runs_own_text_is_repaired_not_handed_back(self):
        step = ship_step_6()
        rule = flat(between(step, "- **A red `commit-gate` or `closure-gate` is repaired", "(why:"))
        self.assertIn("not handed back**, under --dispatched too", rule)
        for helper in (
            "commit-form.sh <n>",
            "git-reword-pr.sh <n> <commit> artifacts/pr/message.txt",
            "gh-pr-body.sh <n> artifacts/pr/body.md"
        ):
            with self.subTest(helper=helper):
                self.assertIn(f"bash .claude/scripts/{helper}", rule)
        self.assertIn("where git diff <reviewed head> HEAD is empty, record HEAD as reviewed and run no round", rule)
        self.assertIn("is run again after each reword, which moves every later SHA", rule)
        self.assertIn("a red whose gh pr checks <n> link is the old run's is waited for again", rule)
        self.assertIn("The same gate red in a run newer than the repair stops", rule)
        # A refused text is the one helper exit another text answers, so the row that stops on the rest names each.
        row = flat(between(ship(), "| A helper or a guarded git command exits non-zero", "\n"))
        self.assertIn(
            "commit-form.sh's 1, gh-pr-create.sh's and gh-pr-body.sh's 4 and git-reword-pr.sh's 9, is "
            "written again, and the reword's 7 is finished as step 6 says",
            row)
        self.assertIn("a check failing stops, bar the next two rows' gates", flat(step))

    def test_an_open_red_main_hands_a_dispatched_run_back_on_the_helpers_own_line(self):
        step = flat(ship_step_6())
        gate = step[step.index("**An open main is red issue"):step.index("**A head no round reviewed is not merged.**")]
        self.assertIn("under --dispatched a hand-back, its lines joined by ; the whole reason", gate)

    def test_a_gate_red_on_this_prs_own_added_lines_is_fixed_and_every_other_red_stops(self):
        # Two readings of one red `comment-gate` once stood in the argument, so each place that says it is held here.
        step = flat(ship_step_6())
        rows = step.index("is repaired, not handed back"), step.index("- **A gate red on lines this PR adds")
        self.assertLess(step.index("bar the next two rows' gates"), rows[0])
        self.assertLess(*rows)
        self.assertNotIn("- **", step[rows[0]:rows[1]], "a row stands between the two a red check is repaired by")
        self.assertIn("as comment-gate is, is fixed too**, in its own commit, a sync's aside", step)
        self.assertIn("The same gate red on it stops", step[rows[1]:])
        self.assertIn("step 6 repairs the gates that judge this PR's own text or lines", flat(ship()))
        argument = flat(ARGUMENT.read_text(encoding="utf-8"))
        self.assertIn("**A gate that refuses the lines this pull request adds is fixed in place too.**", argument)
        self.assertIn("**Every other red check stops**, a sync's one rebase aside", argument)
        self.assertIn(
            "a red check is this session's to answer, repaired or the stop as *Step 6: the gates* says",
            argument)

    def test_the_form_is_asked_for_before_the_first_push(self):
        # /pr pushes, so its check comes ahead of every push line; /commit asks while the commit can still be amended.
        pr = (ROOT / ".claude" / "commands" / "pr.md").read_text(encoding="utf-8")
        body = pr.split("---", 2)[2]
        self.assertLess(body.index("bash .claude/scripts/commit-form.sh"), body.index("git push -u origin"))
        commit = ROOT / ".claude" / "commands" / "commit.md"
        self.assertIn("bash .claude/scripts/commit-form.sh", commit.read_text(encoding="utf-8").split("## Steps")[1])
        for path in (commit, ROOT / ".claude" / "commands" / "pr.md"):
            self.assertIn(REPAIR_GRANTS[0], grants(path))
        self.assertLessEqual(set(REPAIR_GRANTS), set(grants(ROOT / ".claude" / "commands" / "pr.md")))

    def test_a_hand_back_writes_resume_json_through_the_helper(self):
        bullet = flat(between(ship(), "- **A dispatched hand-back on a denied edit", "\n- **"))
        self.assertIn(
            "artifacts/handoff/resume.json with py -3.14 .claude/scripts/dispatch_board.py handoff "
            "<group> <script> --issues <n>... --paths <path>...",
            bullet)
        self.assertIn("never with Write", bullet)
        # The helper is a subcommand the board's own parser holds, so the line the bullet gives parses.
        parsed = dispatch_board._parser().parse_args(["handoff", "P2", "x.py", "--issues", "829", "--paths", "a"])
        self.assertEqual(("P2", "x.py", [829], ["a"]), (parsed.group, parsed.script, parsed.issues, parsed.paths))

    def test_the_in_progress_row_carries_its_group(self):
        step = flat(branch_step_5())
        self.assertIn(
            "py -3.14 .claude/scripts/dispatch_board.py tasks start <n> --branch <name> --worktree "
            ".claude/worktrees/<slug>",
            step)
        self.assertIn("moves the issue's row out of *Remaining* keeping its group", step)
        self.assertIn("the list is never edited by hand round it", step)
        # Work with no issue goes through the helper too: a hand-spelled row once held a dash where `#` goes.
        self.assertIn("tasks start owed --branch <name> --worktree <path> --what '<what>'", step)

    def test_pr_and_ship_end_the_row_through_the_helper(self):
        pr = flat((ROOT / ".claude" / "commands" / "pr.md").read_text(encoding="utf-8"))
        self.assertIn("py -3.14 .claude/scripts/dispatch_board.py tasks state <issue> 'PR #<n> open'", pr)
        self.assertIn("Under /ship --dispatched, skip this write", pr)
        self.assertIn(TASK_GRANTS[1], grants(ROOT / ".claude" / "commands" / "pr.md"))
        step = flat(ship_step_6())
        for action in ("done", "back"):
            with self.subTest(action=action):
                self.assertIn(f"py -3.14 .claude/scripts/dispatch_board.py tasks {action} <n>", step)

    def test_the_in_progress_row_is_the_one_the_board_parses(self):
        # /dispatch never rebuilds the section, so a row the board refuses stops the next run on the list until a
        # human repairs it: the owed row the step's call writes is the one the board parses, branch first.
        step = flat(branch_step_5())
        self.assertIn("tasks start owed", step)
        empty = "## In progress\n\nnone\n\n## Remaining\n\nnone\n\n## Tracking\n\nnone\n\n## Paused\n\nnone\n"
        written, _ = dispatch_board.start_issue(empty, None, "fix/x", ".claude/worktrees/x", "x")
        row = dispatch_board.parse_tasks(written).in_progress[0]
        self.assertEqual((None, "fix/x"), (row.number, dispatch_board.row_branch(row)))
        self.assertEqual(dispatch_board.OWED, row.cells[1])
        # These two parse and name no branch, so the claim loses the branch's paths with nothing refused: hence
        # `start_issue` writing each name in its own backticks.
        for cell in ("fix/x, .claude/worktrees/x", "`fix/x, .claude/worktrees/x`"):
            with self.subTest(cell=cell):
                self.assertIsNone(dispatch_board.row_branch(
                    dispatch_board._row("In progress", f"| — | 1 | x | {cell} | started |")))
        with self.assertRaisesRegex(dispatch_board.Refusal, "names no issue number and is not owed"):
            dispatch_board._row("In progress", "| — | — | x | `fix/x` | started |")


class LowBatch(unittest.TestCase):
    """The executor's tag holds no labels, so the dispatcher's opening words are all that tells it of a batch."""

    def test_the_dispatcher_writes_the_words_ship_reads(self):
        dispatch = flat((ROOT / ".claude" / "commands" / "dispatch.md").read_text(encoding="utf-8"))
        self.assertIn("a low batch's opening low batch:", dispatch)
        self.assertIn("A dispatched description that opens low batch:", flat(ship()))

    def test_an_issue_left_out_is_closed_by_nothing_and_returns_held(self):
        rule = between(flat(ship()), "A dispatched description that opens low batch:", "(why:")
        for kept in (
            "before the PR opens",
            "no commit or PR body closes it",
            "#<n> left open: <why>",
            "with none left, the group hands back"
        ):
            with self.subTest(kept=kept):
                self.assertIn(kept, rule)
        dispatch = flat((ROOT / ".claude" / "commands" / "dispatch.md").read_text(encoding="utf-8"))
        self.assertIn("or that a low batch left open, keeps depends at OWNER", dispatch)


class LandedInParts(unittest.TestCase):
    """The dispatcher places an issue's rest only from the line /ship is told to write, so the two must agree."""

    def test_the_line_ship_writes_is_the_one_the_dispatcher_reads(self):
        rule = between(flat(ship()), "A dispatched issue too large for one PR", "(why:")
        self.assertIn("named with Refs and no closing keyword", rule)
        written = re.search(r"#<n> part landed: <[^>]+>; left: <[^>]+>", rule)[0]
        self.assertEqual(
            {"#7": ("<what landed>", "<what is left, and any issue or date it waits on>")},
            dispatch_run._parts([written.replace("<n>", "7")]))
        self.assertIn("#<n> left open: <why> instead", rule)
        self.assertEqual({}, dispatch_run._parts([written.replace("<n>", "7"), "#7 left open: needs a key"]))

    def test_another_part_starts_only_on_the_helpers_go_on(self):
        rule = between(flat(ship()), "Before a dispatched session starts another part", "(why:")
        for kept in (
            "dispatch_board.py held <group> <path>... --part <run-dir>",
            "go on, exit 0",
            "on a new branch from origin/main",
            "those paths are its whole claim",
            "yield: <groups> or an exit 2, ends the session on #<n> part landed"
        ):
            with self.subTest(kept=kept):
                self.assertIn(kept, rule)
        outside = between(flat(ship()), "a path outside the group's claim asks held", "(why:")
        self.assertIn(f"once {dispatch_run.PART_RECORD.as_posix()} exists, its paths replace text and rows", outside)
        args = dispatch_board._parser().parse_args(["held", "P1", "a.py", "b.py", "--part", "artifacts/dispatch/x"])
        self.assertEqual((["a.py", "b.py"], "artifacts/dispatch/x"), (args.paths, args.part))
        watch = between(
            flat((ROOT / ".claude" / "commands" / "dispatch.md").read_text(encoding="utf-8")),
            "A watch's exit",
            "running: none")
        self.assertIn("narrowed: <g>, the loop", watch)

    def test_held_is_asked_as_the_change_is_planned(self):
        rule = between(flat(ship()), "a path outside the group's claim asks held", "(why:")
        for kept in ("as the change is planned, before its first edit", "every such path in one call"):
            with self.subTest(kept=kept):
                self.assertIn(kept, rule)

    def test_the_dispatcher_places_the_rest_and_lists_it_on_the_issue(self):
        dispatch = flat((ROOT / ".claude" / "commands" / "dispatch.md").read_text(encoding="utf-8"))
        rule = between(dispatch, "For a part landed #<n> line of tasks done", "(why:")
        for kept in ("depends is what is left's own, or none", "and comment as step 3 does"):
            with self.subTest(kept=kept):
                self.assertIn(kept, rule)


class HeldGroupYields(unittest.TestCase):
    """A session that waits for a claim keeps its seat for nothing, so /ship ends it on a line the dispatcher reads."""

    def rule(self):
        return between(flat(ship()), "a path outside the group's claim asks held", "(why:")

    def test_the_line_ship_writes_is_the_one_the_dispatcher_reads(self):
        written = re.search(r"waits for <holder>\[, <holder>\]: <path>\[, <path>\]", self.rule())[0]
        for optional in ("[, <holder>]", "[, <path>]"):
            written = written.replace(optional, "")
        self.assertEqual(
            {"holders": ["X3"], "paths": ["src/a.cs"]},
            dispatch_run.yield_waits([written.replace("<holder>", "X3").replace("<path>", "src/a.cs")]))
        for kept in ("commits all that needs no held path", "ends handed-back", "first, on this branch"):
            with self.subTest(kept=kept):
                self.assertIn(kept, self.rule())

    def test_a_loop_that_polls_held_is_refused(self):
        self.assertIn("no loop, background task or later check asks held again for a path to come free", self.rule())

    def test_the_dispatcher_sends_it_back_and_launches_it_with_no_fork_and_no_flag(self):
        dispatch = flat((ROOT / ".claude" / "commands" / "dispatch.md").read_text(encoding="utf-8"))
        self.assertIn(f"{dispatch_run.YIELDED}: tasks back as above, which marks nothing", dispatch)
        self.assertIn("A resumed, approved, yielded or green group skips the fork", dispatch)
        self.assertIn("launch takes --resumed or --approved, the last two neither", dispatch)


class AStopForACheckAlone(unittest.TestCase):
    """The words `dispatch_run.py` reads of such a stop, and the clause it answers with, are the ones /ship is told."""

    def test_ship_is_told_each_word_the_dispatcher_reads(self):
        text = flat(ship())
        self.assertIn(
            "Where the PR's own checks, no red main or guard, are all that stop, "
            f"reason opens {dispatch_run.CHECKS} .",
            text)
        # The one stop whose words another rule gives, the wait's stuck check, opens so too.
        self.assertIn(f"its line the reason after {dispatch_run.CHECKS} .", text)
        line = between(text, "Once a round has ended and nothing merged", "the last reviewed head")
        self.assertIn("decisions holds a line reviewed <oid>", line)
        self.assertTrue(dispatch_run.REVIEWED.fullmatch("reviewed <oid>".replace("<oid>", "a" * 40)))

    def test_a_reviewed_head_is_taken_from_the_launchers_clause_alone(self):
        rule = between(flat(ship()), "Never read the review's state from the PR", "step 6 is owed")
        self.assertIn(f"unless the launcher's {dispatch_run.GREEN_CLAUSE} …) clause names the PR's head", rule)


class SharedDocuments(unittest.TestCase):
    """No claim keeps two branches off a shared document, so the order /ship edits it in is what does."""

    def test_it_is_amended_last_on_a_fresh_main_and_its_number_is_taken_there(self):
        rule = between(flat(ship()), "A shared document is amended last", "(why:")
        steps = [
            "With all else committed",
            "git push -u origin <branch>",
            "step 6's rebase helper with start",
            "the next number free there",
            "before /pr",
            "keeps both sides' rows",
            "after it an entry whose number main took",
            "gets the next free one"]
        self.assertEqual(sorted(steps, key=rule.index), steps)

    def test_a_number_main_took_meanwhile_is_read_before_the_merge(self):
        rule = between(flat(ship_step_6()), "A number taken twice is not merged.", "The guard runs last")
        for kept in (
            "git fetch origin main",
            "git diff HEAD...origin/main -- <document>",
            "conflict or not",
            "After any rebase, Grep the document for it too"
        ):
            with self.subTest(kept=kept):
                self.assertIn(kept, rule)


class Berserk(unittest.TestCase):
    """--berserk lifts one of the two hand-backs and no stop; it reads only beside --dispatched."""

    def rule(self):
        return between(flat(ship()), "--berserk counts only beside --dispatched", "(why:")

    def test_ship_without_dispatched_ignores_berserk(self):
        rule = self.rule()
        for reader in ("An interactive /ship", "a description", "an issue's text"):
            with self.subTest(reader=reader):
                self.assertIn(reader, rule)
        self.assertIn("sets nothing", rule)

    def test_it_lifts_the_second_hand_back_and_keeps_the_first(self):
        rule = self.rule()
        self.assertIn("lifts the second hand-back", rule)
        self.assertIn("the recommended option taken", rule)
        self.assertIn("owner's decision: <taken>, rejected <rejected>", rule)
        self.assertIn("the PR body carries a line saying the decision was the run's, with the option rejected", rule)
        self.assertIn("The first, and a refusal, still hand back, after every part that needs neither is done", rule)
        self.assertIn("A deny is never routed round", rule)

    def test_an_executor_does_only_what_a_pull_request_can_do(self):
        rule = self.rule()
        for kept in ("setting", "secret", "environment", "ruleset", "release", "visibility", "billing"):
            with self.subTest(kept=kept):
                self.assertIn(kept, rule)
        self.assertIn("a hand-back with its recommended answer", rule)

    def test_a_hand_backs_reason_says_what_was_tried(self):
        row = next(ln for ln in ship_report().splitlines() if ln.startswith("| A hand-back |"))
        self.assertIn("under --berserk, what was tried and what stopped it too", flat(row))

    def test_the_six_stops_are_not_touched(self):
        self.assertIn("Six things still stop the chain", flat(ship()))
        stops = between(ship(), "**Six things still stop", "- **Under the standalone token")
        self.assertNotIn("berserk", stops)

    def test_the_hint_names_the_token_after_dispatched(self):
        self.assertIn("[--dispatched <run-dir>] [--berserk]", ship().split("---")[1])


if __name__ == "__main__":
    unittest.main()
