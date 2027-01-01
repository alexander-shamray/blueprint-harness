"""`conduct_board.py`: a run's approvals, merges, filings, own scripts, report, sleep, news and prompts.

Apart from test_conduct_board.py, whose workspace it uses, so that a runner that splits by file can run both at once.
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import conduct_board as cb
import conduct_watch
import dispatch_run as dr
import issue_filing
from review_helpers import COMMANDS, SCRIPTS
from test_command_grants import bash_deny_matches, frontmatter_list, profiles
from test_conduct_board import (
    ADMIN,
    BACKEND,
    FRONTEND,
    HARNESS,
    HEAD,
    HELPER,
    NIGHT,
    SCRIPT,
    WORKTREE,
    Clock,
    Workspace,
    step,
    wait)

# The real reader, which TheSleep's cases replace with the process table they set.
CLAUDE_SESSIONS = cb.claude_sessions
# The setting's judgement of a pull request, which TheAutomerge's cases count: a wake reads the state beside it.
NOT_AUTOMERGED = cb._not_automerged


def ignoring(tree, pattern):
    """Make `tree` a repository whose git ignores `pattern`."""
    tree.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--quiet", str(tree)], check=True, capture_output=True)
    (tree / ".gitignore").write_text(pattern + "\n", encoding="utf-8")


class TheApprovals(Workspace):
    """What the owner's recorded yes lets the helper do, and what it still refuses."""

    def setUp(self):
        super().setUp()
        self.start()
        self.tree = self.parent / BACKEND / WORKTREE
        patch = mock.patch.object(cb, "git", lambda _tree, *_args: HEAD + "\n")
        patch.start()
        self.addCleanup(patch.stop)
        managed = self.put(
            self.parent / "managed-settings.json",
            json.dumps({"permissions": {"deny": [
                "Edit(.git/**)",
                "Bash(gh secret:*)",
                "Bash(git push * +main*)",
                "Bash(schtasks:*)"]}}))
        patch = mock.patch.object(cb, "MANAGED", managed)
        patch.start()
        self.addCleanup(patch.stop)

    def handed_back(self, text=SCRIPT % (HEAD, "applied"), answered="yes", name="edit.py", paths=("edited.txt",)):
        script = self.put(self.tree / "artifacts" / "handoff" / name, text)
        self.record = {
            "run": "20261208-120000",
            "group": "A8",
            "issues": [8],
            "branch": "fix/it",
            "head": HEAD,
            "script": f"artifacts/handoff/{name}",
            "receipt": f"artifacts/handoff/{name}.receipt",
            "paths": list(paths),
            "sha256": dr._sha256(script),
            "rows": {"#8": {"marked": "OWNER", "before": "none"}}}
        dr._save_handbacks(self.parent / BACKEND, {WORKTREE: self.record})
        self.planned(step("s1"))
        cb.save(
            self.run_dir,
            "s1.result.json",
            {"handbacks": [
                {"issues": [8], "script": script.as_posix(), "sha256": self.record["sha256"]}]})
        self.assertEqual((0, "Q1"), self.ask("Apply?", "--issue", f"{BACKEND}#8", kind="script"))
        if answered:
            self.assertEqual(0, self.answer("Q1", answered)[0])
        return script

    def apply(self, qid="Q1"):
        return self.main("apply", qid, "--run", self.run_name)

    def edits(self):
        path = self.tree / "edited.txt"
        return path.read_text(encoding="utf-8").split() if path.exists() else []

    def refuses_to_apply(self, said):
        code, line = self.apply()
        self.assertEqual(2, code, line)
        self.assertIn(said, line)
        self.assertEqual([], self.edits())

    def test_apply_refuses_changed_script(self):
        script = self.handed_back()
        script.write_text(script.read_text(encoding="utf-8") + "# one more line\n", encoding="utf-8")
        self.refuses_to_apply("is not the script Q1 was asked about")

    def test_apply_refuses_what_the_owner_answered_no(self):
        self.handed_back(answered="no")
        self.refuses_to_apply("Q1 was not answered yes")

    def test_the_owners_allow_at_the_prompt_is_the_answer_to_an_open_question(self):
        self.handed_back(answered=None)
        self.assertEqual((0, "applied"), self.apply())
        asked = cb.load(self.run_dir, "questions.json")["Q1"]
        self.assertEqual(("yes", "prompt"), (asked["answer"], asked["by"]))
        self.assertEqual([], cb._open({"Q1": asked}))

    def test_apply_runs_once(self):
        self.handed_back()
        self.assertEqual((0, "applied"), self.apply())
        self.assertEqual(["once"], self.edits())
        self.assertEqual((0, "already applied"), self.apply())
        self.assertEqual(["once"], self.edits())

    def test_a_shell_script_runs_in_its_worktree(self):
        self.handed_back(
            f"echo once >> edited.txt\nprintf 'head {HEAD}\\napplied\\n' > "
            "artifacts/handoff/edit.sh.receipt\n",
            name="edit.sh")
        self.assertEqual((0, "applied"), self.apply())
        self.assertEqual(["once"], self.edits())

    def test_apply_drops_the_api_key(self):
        self.handed_back()
        seen = []

        def run(_argv, cwd, _timeout, _env=None):
            seen.append((Path(cwd), "ANTHROPIC_API_KEY" in os.environ))
            return 0, b"", b""
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}), mock.patch.object(cb, "run_bounded", run):
            self.refuses_to_apply("left no receipt")
        self.assertEqual([(self.tree, False)], seen)

    def test_a_script_that_did_not_apply_is_refused_and_may_be_run_again(self):
        self.handed_back(SCRIPT % (HEAD, "failed"))
        for _ in range(2):
            code, said = self.apply()
            self.assertEqual(2, code)
            self.assertIn("'failed'", said)
        self.assertEqual(["once", "once"], self.edits())

    def test_a_receipt_of_another_head_is_not_this_scripts(self):
        self.handed_back(SCRIPT % ("b" * 40, "applied"))
        self.put(self.tree / self.record["receipt"], f"head {'b' * 40}\napplied\n")
        self.assertEqual(2, self.apply()[0])
        self.assertEqual(["once"], self.edits())

    def test_a_replaced_hand_back_is_asked_and_run_as_the_repository_records_it(self):
        # `replace` moved the record to a corrected script; the night's result still names the one that failed.
        failed = self.put(self.tree / "artifacts" / "handoff" / "edit.py", SCRIPT % (HEAD, "failed"))
        fixed = self.put(
            self.tree / "artifacts" / "handoff" / "fix.py",
            SCRIPT.replace("edit.py.receipt", "fix.py.receipt") % (HEAD, "applied"))
        dr._save_handbacks(
            self.parent / BACKEND,
            {WORKTREE: {
                "run": "20261208-120000",
                "group": "A8",
                "issues": [8],
                "branch": "fix/it",
                "head": HEAD,
                "script": "artifacts/handoff/fix.py",
                "receipt": "artifacts/handoff/fix.py.receipt",
                "paths": ["edited.txt"],
                "sha256": dr._sha256(fixed),
                "rows": {"#8": {"marked": "OWNER", "before": "none"}}}})
        self.planned(step("s1"))
        cb.save(
            self.run_dir,
            "s1.result.json",
            {"handbacks": [
                {"issues": [8], "script": failed.as_posix(), "sha256": dr._sha256(failed)}]})
        self.assertEqual((0, "Q1"), self.ask("Apply?", "--issue", f"{BACKEND}#8", kind="script"))
        self.assertTrue(Path(cb.load(self.run_dir, "questions.json")["Q1"]["script"]).samefile(fixed))
        self.assertEqual(0, self.answer("Q1", "yes")[0])
        self.assertEqual((0, "applied"), self.apply())
        self.assertEqual(["once"], self.edits())

    def test_apply_refuses_a_hand_back_the_repository_no_longer_holds(self):
        self.handed_back()
        dr._save_handbacks(self.parent / BACKEND, {})
        self.refuses_to_apply("records no such hand-back")
        dr._save_handbacks(self.parent / BACKEND, {WORKTREE: {**self.record, "head": "c" * 40}})
        self.refuses_to_apply("not the hand-back's")

    def test_what_the_deny_core_refuses_needs_the_terminal(self):
        for name, text, paths in (
            ("out.py", SCRIPT, ("edited.txt", "../../../elsewhere.txt")),
            ("git.py", SCRIPT, (".git/config",)),
            ("bat.cmd", "echo", ("edited.txt",)),
            ("a.py", SCRIPT + 'run(["gh", "secret", "set"])\n', ("edited.txt",)),
            ("b.sh", "git  push origin +main\n", ("edited.txt",)),
            ("c.sh", "schtasks.exe /create\n", ("edited.txt",))
        ):
            with self.subTest(name=name):
                asked = {"kind": "script", "answer": "yes", "repo": BACKEND}
                script = self.put(self.tree / "artifacts" / "handoff" / name, text)
                record = {
                    "run": "20261208-120000",
                    "group": "A8",
                    "issues": [8],
                    "branch": "fix/it",
                    "head": HEAD,
                    "script": f"artifacts/handoff/{name}",
                    "receipt": f"artifacts/handoff/{name}.receipt",
                    "paths": list(paths),
                    "sha256": dr._sha256(script),
                    "rows": {}}
                dr._save_handbacks(self.parent / BACKEND, {WORKTREE: record})
                cb.save(
                    self.run_dir,
                    "questions.json",
                    {"Q1": {**asked, "script": script.as_posix(), "sha256": record["sha256"]}})
                self.refuses_to_apply("needs the terminal")
                # The owner ran it there, and the yes after that is only read back.
                self.put(self.tree / record["receipt"], f"head {HEAD}\napplied\n")
                self.assertEqual((0, "already applied"), self.apply())

    def test_a_file_git_ignores_in_the_worktree_is_one_of_its_files(self):
        ignoring(self.tree, "artifacts/")
        self.handed_back(paths=("artifacts/notes.txt", (self.tree / "artifacts" / "more.txt").as_posix()))
        self.assertEqual((0, "applied"), self.apply())
        self.assertEqual(["once"], self.edits())

    def test_a_script_that_asks_for_an_administrator_needs_the_terminal(self):
        for word in ("sudo", "Start-Process pwsh -Verb RunAs", "gsudo"):
            with self.subTest(word=word):
                self.handed_back(SCRIPT % (HEAD, "applied") + f"# {word}\n", answered=None)
                self.answer("Q1", "yes")
                self.refuses_to_apply("needs the terminal: it asks for an administrator")
                cb.save(self.run_dir, "questions.json", {})

    def test_a_machine_with_no_deny_core_refuses_nothing_by_it_and_one_unread_refuses_all(self):
        self.handed_back(SCRIPT % (HEAD, "applied") + "# gh secret\n")
        cb.MANAGED.write_text("{", encoding="utf-8")
        self.refuses_to_apply("could not read")
        cb.MANAGED.unlink()
        self.assertEqual((0, "applied"), self.apply())

    def test_each_approval_takes_its_own_kind(self):
        self.ask("Which one?")
        self.answer("Q1", "yes")
        self.assertIn("is not a script question", self.apply()[1])
        self.assertIn("is not a merge question", self.approve("Q1")[1])
        self.assertIn("is no question", self.apply("Q9")[1])

    def approve(self, qid="Q1", checks=0, state="OPEN"):
        self.calls = []

        def child(argv, cwd):
            self.calls.append(argv[1:])
            self.assertEqual(self.parent / BACKEND, Path(cwd))
            if argv[1].endswith("pr-checks.sh"):
                return checks, "tests\tfailure\n", ""
            return 0, "", ""
        with mock.patch.object(cb, "_child", child), mock.patch.object(cb, "path_which", lambda _name: "gh"), \
                mock.patch.object(cb, "helper", lambda *_: json.dumps({"state": state})):
            return self.main("approve-merge", qid, "--run", self.run_name)

    def merge_asked(self, answered="yes"):
        self.planned(step("s1"))
        self.wake()
        self.ended("s1")
        self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")
        if answered:
            self.answer("Q1", answered)

    def labelled(self):
        return [call for call in self.calls if call[0] == "issue"]

    def test_approve_merge_refuses_red_checks(self):
        self.merge_asked()
        for code in (1, 8, 3):
            with self.subTest(code=code):
                self.assertIn("are not green", self.approve(checks=code)[1])
                self.assertEqual([], self.labelled())
        self.assertIn("is MERGED, not open", self.approve(state="MERGED")[1])
        self.assertEqual([], self.labelled())
        self.assertEqual(["s1"], list(self.steps()))

    def wake_reading(self, state):
        """A wake to which GitHub gives the pull request's `state`, or raises it."""
        def read(*_):
            if isinstance(state, Exception):
                raise state
            return json.dumps({"state": state})
        with mock.patch.object(cb, "helper", read):
            return self.wake()

    def test_a_merge_question_whose_pull_request_ended_is_withdrawn_and_cannot_be_approved(self):
        for state, why in (("CLOSED", "PR #5 was closed without a merge"), ("MERGED", "PR #5 is merged already")):
            with self.subTest(state=state):
                self.setUp()
                self.merge_asked(answered=None)
                self.assertEqual(["ask Q1"], self.wake_reading("OPEN"))
                self.assertIn(f"withdrawn Q1 on {BACKEND}#7: {why}", self.wake_reading(state))
                asked = cb.load(self.run_dir, "questions.json")["Q1"]
                self.assertEqual(("withdrawn", why, None), (asked["answer"], asked["withdrawn"], asked.get("by")))
                refused = f"Q1 was withdrawn: {why}"
                self.assertIn(refused, self.approve()[1])
                self.assertEqual([], self.calls)
                for by in ("owner", "conductor"):
                    self.assertIn(refused, self.answer("Q1", "yes", "--by", by)[1])
                self.assertIn("open questions: none", self.main("status", "--run", self.run_name)[1].splitlines())
                self.assertNotIn("Q1", " ".join(self.wake_reading(state)))
                report = Path(self.main("report", "--run", self.run_name)[1]).read_text(encoding="utf-8")
                self.assertIn(f"- Q1 on {BACKEND}#7: Merge? Withdrawn: {why}.", report.splitlines())
                self.assertFalse((self.root / "artifacts" / "conduct" / "open").exists())

    def test_an_allow_for_a_pull_request_that_ended_keeps_no_yes(self):
        self.merge_asked(answered=None)
        for state in ("CLOSED", "MERGED"):
            self.assertIn(f"PR #5 is {state}, not open", self.approve(state=state)[1])
            self.assertIsNone(cb.load(self.run_dir, "questions.json")["Q1"]["answer"])
        self.assertEqual([], self.calls)

    def test_a_merge_question_github_does_not_answer_for_stays_the_owners(self):
        self.merge_asked(answered=None)
        for state in ("OPEN", "", cb.Refusal("pr-state.sh 5 exited 1: error connecting to api.github.com")):
            with self.subTest(state=state):
                self.assertNotIn("withdrawn", " ".join(self.wake_reading(state)))
                self.assertIsNone(cb.load(self.run_dir, "questions.json")["Q1"]["answered"])
        self.assertIn("only the owner answers one", self.answer("Q1", "yes", "--by", "conductor")[1])

    def test_a_withdrawn_question_is_no_word_of_the_owners(self):
        self.merge_asked(answered=None)
        self.wake_reading("CLOSED")
        questions = cb.load(self.run_dir, "questions.json")
        steps, entries = cb.plan(self.run_dir), cb.load(self.run_dir, "children.json")
        self.assertEqual(set(), cb.unread_answers(self.run_dir, steps))
        self.assertIsNone(cb.owners_word(self.run_dir, BACKEND, steps, questions))
        self.assertEqual(set(), cb.still_asked(questions, {}))
        known = cb.facts(self.run_dir, steps, entries, questions)
        self.assertFalse(cb._newer("Q1", step("s2"), steps[0], known))

    def test_a_label_that_cannot_be_taken_off_keeps_its_merge_question_open(self):
        self.merge_asked(answered=None)
        questions = cb.load(self.run_dir, "questions.json")
        questions["Q1"]["labelled"] = True
        cb.save(self.run_dir, "questions.json", questions)
        for code, said in ((1, "not withdrawn Q1"), (0, "withdrawn Q1")):
            with self.subTest(code=code), mock.patch.object(cb, "path_which", lambda _: "gh"), \
                    mock.patch.object(cb, "_child", lambda argv, cwd: (code, "", "HTTP 403" if code else "")):
                lines = self.wake_reading("CLOSED")
                self.assertTrue(lines[0].startswith(said), lines)
                self.assertNotIn("ask Q1", lines)
                self.assertEqual(not code, "end" in lines)
                self.assertEqual(not code, bool(cb.load(self.run_dir, "questions.json")["Q1"]["answered"]))

    def test_approve_merge_takes_an_open_question_and_refuses_a_no(self):
        self.merge_asked(answered="no")
        self.assertIn("Q1 was not answered yes", self.approve()[1])
        self.assertEqual([], self.calls)
        self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")
        self.assertEqual((0, f"label agent-merge-ok on {BACKEND}#7, s2 runs it"), self.approve("Q2"))
        self.assertEqual("prompt", cb.load(self.run_dir, "questions.json")["Q2"]["by"])
        report = Path(self.main("report", "--run", self.run_name)[1]).read_text(encoding="utf-8")
        self.assertIn(f"- Q2 on {BACKEND}#7: Merge? Answer: yes, at the prompt", report.splitlines())

    def decided(self, line, tool="Bash"):
        """The hook's decision and its reason, or (None, "") where it is silent."""
        said = cb.prompt(json.dumps({"tool_name": tool, "tool_input": {"command": line}}))
        said = json.loads(said)["hookSpecificOutput"] if said else {}
        return said.get("permissionDecision"), said.get("permissionDecisionReason", "")

    def test_a_plain_approval_the_records_hold_is_asked_with_its_question_in_the_runs_language(self):
        self.merge_asked(answered=None)
        run = f"--run {self.run_name}"
        for tool in ("Bash", "PowerShell"):
            kind, said = self.decided(f"{HELPER} approve-merge Q1 {run}", tool)
            self.assertEqual("ask", kind)
            self.assertTrue(said.endswith(f" | Q1: Сделать? ({BACKEND}#7, PR #5)"), said)
        for line, told in (
            (f"{HELPER} automerge on --by terminal {run}", "automerge on"),
            (f"{HELPER} autofile --by=telegram off {run}\n", "autofile off")
        ):
            with self.subTest(line=line):
                kind, said = self.decided(line)
                self.assertEqual(("ask", told), (kind, said.rpartition(" | ")[2]))

    def test_a_session_from_before_the_move_is_still_asked_and_a_third_version_is_refused(self):
        self.merge_asked(answered=None)
        line = f"approve-merge Q1 --run {self.run_name}"
        for version, kind in ((cb.LEFT, "ask"), ("3.13", "deny")):
            with self.subTest(version=version):
                self.assertEqual(kind, self.decided(f"py -{version} .claude/scripts/conduct_board.py {line}")[0])

    def test_an_approval_the_records_do_not_hold_is_refused_and_says_why(self):
        self.merge_asked(answered=None)
        self.ask("Which one?")
        run = f"--run {self.run_name}"
        for line, why in (
            (f"approve-merge Q9 {run}", "Q9 is no merge question of the open run"),
            (f"approve-merge Q2 {run}", "Q2 is no merge question of the open run"),
            (f"apply Q1 {run}", "Q1 is no script question of the open run"),
            ("approve-merge Q1 --run 20200101-000000", "the open run is " + self.run_name),
            ("approve-merge Q1", "the following arguments are required: --run"),
            (f"automerge on {run}", "required: --by"),
            (
                f"approve-issue {BACKEND} --from gone.md --kind bug --severity low --area code --route hand {run}",
                "gone.md")
        ):
            with self.subTest(line=line):
                kind, said = self.decided(f"{HELPER} {line}")
                self.assertEqual("deny", kind)
                self.assertIn(why, said)
        (self.run_dir / "questions.json").write_text("{", encoding="utf-8")
        self.assertEqual("deny", self.decided(f"{HELPER} approve-merge Q1 {run}")[0])
        (self.root / "artifacts" / "conduct" / "open").unlink()
        self.assertIn("no run is open", self.decided(f"{HELPER} approve-merge Q1 {run}")[1])

    def test_a_line_that_stood_on_a_prompt_is_refused_with_its_unread_part_and_the_plain_one_passes(self):
        run = f"--run {self.run_name}"
        for line, part in (
            (f"{HELPER} $c {run}", "the helper's subcommand, `$c`"),
            (f'timeout 60 {HELPER} status --run "$(cat run.txt)"', "`$(cat run.txt)`"),
            (f"for n in 1 2; do timeout 60 {HELPER} question add --issue b#$n {run}; done", "`$n`"),
            (f"py -3.14 - <<E\nprint('$D')\nE\n{HELPER} status {run}", "`$D` in what Python is fed"),
            (f'py -3.14 -c "print($(cat x))"; {HELPER} status {run}', "`$(cat x)` in the text Python runs"),
            (f"{HELPER} status 'unclosed", "a quote with no end")
        ):
            with self.subTest(line=line):
                kind, said = self.decided(line)
                self.assertEqual("deny", kind)
                self.assertIn(f"Not read: {part}", said)
                # What the words ask for, spelled as they spell it.
                asked = re.search(r"`(py -3\.14 \S+) <subcommand> … --run <run>`, with no variable", said)
                self.assertEqual((None, ""), self.decided(f"{asked[1]} status {run}"))

    def test_a_hidden_approval_is_refused_though_the_records_hold_it(self):
        self.merge_asked(answered=None)
        call = f"{HELPER} approve-merge Q1 --run {self.run_name}"
        self.assertEqual("ask", self.decided(call)[0])
        for line in (
            f"c='{call}'; $c",
            f"q=Q1; {call.replace('Q1', '$q')}",
            f"echo $({call})",
            f"bash <<'E'\n{call}\nE",
            f"echo '{call}' > x.sh; bash x.sh",
            f"{call} | tail -1",
            f"{call} && echo done",
            f"{call} 2>&1",
            f"{call} # Q1",
            f"{call}\n{call}",
            f"cd x && {call}",
            call.replace("Q1", "'Q1'")
        ):
            with self.subTest(line=line):
                self.assertEqual("deny", self.decided(line)[0])

    def test_a_refusal_names_no_secret(self):
        said = self.decided(f"{HELPER} $(curl -H 'Authorization: Bearer abcdef123456') --run r")[1]
        self.assertIn("Bearer ***", said)
        self.assertNotIn("abcdef123456", said)

    def test_a_refusal_is_as_quick_for_a_line_built_of_what_the_mask_looks_for(self):
        # Claude Code runs the line where the hook outlasts its time. Processor time, since a busy host stretches the clock.
        for text in (
            "token" * 40000,
            "token-" * 40000,
            "token " * 40000,
            "a=" * 40000,
            " " * 40000,
            "x" * 40000,
            "://" * 40000,
            "://a:" * 40000,
            "-----BEGIN " * 20000,
            "bearer " * 40000
        ):
            with self.subTest(text=text[:12]):
                began = time.process_time()
                self.assertEqual("deny", self.decided(f"{HELPER} $(: {text}) --run r")[0])
                self.assertLess(time.process_time() - began, 5)

    def test_an_approval_with_no_text_for_its_prompt_is_not_asked(self):
        code, said = self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge", told=None)
        self.assertEqual(2, code)
        self.assertIn("takes --prompt", said)
        state = cb.load(self.run_dir, "state.json")
        cb.save(self.run_dir, "state.json", {**state, "lang": "en"})
        self.assertEqual((0, "Q1"), self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge", told=None))
        self.assertEqual("Merge?", cb.load(self.run_dir, "questions.json")["Q1"]["prompt"])

    def test_approve_merge_adds_label_and_plans_a_run(self):
        self.merge_asked()
        self.assertEqual((0, f"label agent-merge-ok on {BACKEND}#7, s2 runs it"), self.approve())
        self.assertEqual(
            [["issue", "edit", "7", "--repo", f"o/{BACKEND}", "--add-label", "agent-merge-ok"]],
            self.labelled())
        planned = self.steps()["s2"]
        self.assertEqual(
            ("run", BACKEND, "pending", f"label agent-merge-ok on {BACKEND}#7, Q1"),
            tuple(planned[key] for key in ("kind", "repo", "status", "trigger")))
        # A second call plans nothing more, and the plan stands when the session rewrites it.
        self.assertEqual(f"label agent-merge-ok on {BACKEND}#7, s2 runs it", self.approve()[1])
        self.assertEqual([], self.calls)
        self.planned(*self.steps().values())
        self.assertEqual([f"launch s2 {BACKEND} --pairs 4"], self.wake())

    def test_approve_merge_leaves_a_night_already_planned_to_take_it(self):
        self.merge_asked()
        # A night planned on a wait whose condition had come before anyone waited, which brings nothing.
        self.planned(
            *self.steps().values(),
            wait("s2", cond="date", until="2020-01-01"),
            step("s3", after=["s2"], trigger="s2 came"))
        self.wake()
        self.ended("s2")
        self.assertEqual((0, f"label agent-merge-ok on {BACKEND}#7, s3 runs it"), self.approve())
        self.assertEqual(["s1", "s2", "s3"], list(self.steps()))
        self.assertEqual([f"launch s3 {BACKEND} --pairs 4"], self.wake())

    def test_a_merge_approved_while_a_night_runs_starts_the_next_one(self):
        # The answer came before that night started and the label after, so the night may not have read it.
        self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")
        self.answer("Q1", "yes")
        self.planned(step("s1"))
        self.wake()
        self.assertEqual((0, f"label agent-merge-ok on {BACKEND}#7, s2 runs it"), self.approve())
        self.planned(*self.steps().values())
        self.ended("s1")
        self.assertEqual([f"launch s2 {BACKEND} --pairs 4"], self.wake())


class TheAutomerge(Workspace):
    """The owner's run setting under which the helper answers a merge question itself, for a clean, green pull request
    that changes nothing only the owner approves."""

    def setUp(self):
        super().setUp()
        self.start()
        self.calls, self.read = [], {
            "state": "OPEN",
            "mergeable": "MERGEABLE",
            "mergeStateStatus": "CLEAN",
            "headRefOid": HEAD}
        self.checks, self.checked, self.label = 0, HEAD, 0
        self.files = [("src/app.ts", ""), ("docs/b.md", "docs/a.md")]
        self.closes = [f"https://github.com/o/{BACKEND}/pull/5"]
        self.text = {"author": {"login": "O"}, "body": "Refs #7", "headRefOid": HEAD, "isCrossRepository": False}
        # What the next reads of the state and of the checks answer, before `read` and `checks` do.
        self.reads, self.checks_first, self.clock, self.silent, self.tries = [], [], Clock(), "", 0
        for patch in (
            mock.patch.object(cb, "_child", self.child),
            mock.patch.object(cb, "path_which", lambda _: "gh"),
            mock.patch.object(cb, "helper", self.state),
            mock.patch.object(cb, "_not_automerged", self.judged),
            mock.patch.object(cb, "time", self.clock)
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def judged(self, *args):
        self.tries += 1
        return NOT_AUTOMERGED(*args)

    def state(self, *_):
        read = self.reads.pop(0) if self.reads else self.read
        if isinstance(read, Exception):
            raise read
        return json.dumps({**self.read, **read})

    def child(self, argv, cwd):
        self.calls.append(argv[1:])
        self.assertEqual(self.parent / BACKEND, Path(cwd))
        if self.silent and self.silent in " ".join(argv):
            return 3 if "pr-checks" in self.silent else 1, "", "error connecting to api.github.com"
        if argv[1].endswith("pr-checks.sh"):
            code = self.checks_first.pop(0) if self.checks_first else self.checks
            return code, "tests\tsuccess\n", f"the checks of {self.checked}\n"
        if argv[1:3] == ["api", "--paginate"]:
            self.assertEqual(f"repos/o/{BACKEND}/pulls/5/files", argv[3])
            return 0, "".join(f"{path}\t{before}\n" for path, before in self.files), ""
        if argv[1:3] == ["pr", "view"] and "body" in argv[-1]:
            return 0, json.dumps(self.text), ""
        if argv[1:3] == ["pr", "view"]:
            return 0, json.dumps({"changedFiles": getattr(self, "count", len(self.files)), "headRefOid": HEAD}), ""
        if argv[1:3] == ["issue", "view"]:
            self.assertEqual(["7", "--repo", f"o/{BACKEND}"], argv[3:6])
            return 0, json.dumps({"closedByPullRequestsReferences": [{"url": url} for url in self.closes]}), ""
        return self.label, "", "HTTP 403" if self.label else ""

    def automerge(self, switch="on", by="telegram"):
        return self.main("automerge", switch, "--by", by, "--run", self.run_name)

    def merge_asked(self):
        self.planned(step("s1"))
        self.wake()
        self.ended("s1")
        return self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")

    def labelled(self):
        return [call for call in self.calls if call[:2] == ["issue", "edit"]]

    def failing(self, name):
        """The disk refusing every write of the run's file `name` once a label is on."""
        kept = cb.save

        def save(directory, file, value):
            if file == name and self.labelled():
                raise OSError("disk full")
            return kept(directory, file, value)
        return mock.patch.object(cb, "save", save)

    def test_a_label_whose_bookkeeping_failed_is_taken_off_and_the_owner_is_asked(self):
        self.automerge()
        self.planned(step("s1"))
        self.wake()
        self.ended("s1")
        with self.failing("plan.json"):
            said = self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")[1]
        again = mock.patch.object(cb, "answer", side_effect=cb.Refusal("disk full"))
        for step_failed in ("the plan", "the answer"):
            with self.subTest(step_failed=step_failed):
                if step_failed == "the answer":
                    self.calls.clear()
                    with again:
                        said = cb.automerge(self.run_dir, "Q1")
                self.assertIn("automerge leaves it to the owner, disk full; the label was taken off", said)
                self.assertEqual(["--add-label", "--remove-label"], [call[-2] for call in self.labelled()])
                asked = cb.load(self.run_dir, "questions.json")["Q1"]
                self.assertIsNone(asked["answer"])
                self.assertFalse({"labelled", "night", "approved"} & {key for key, value in asked.items() if value})

    def test_a_no_takes_off_a_label_that_could_not_be_taken_off_before(self):
        self.automerge()
        self.planned(step("s1"))
        self.wake()
        self.ended("s1")
        kept = self.child

        def child(argv, *rest, **options):
            if "--remove-label" in argv:
                self.calls.append(argv[1:])
                return self.stuck, "", "HTTP 502"
            return kept(argv, *rest, **options)
        self.stuck = 1
        with mock.patch.object(cb, "_child", child):
            with self.failing("plan.json"):
                said = self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")[1]
            self.assertIn(f"may stand on {BACKEND}#7", said)
            self.assertIn("Q1 stays open until it is off", self.answer("Q1", "no")[1])
            self.stuck = 0
            self.assertEqual(0, self.answer("Q1", "no")[0])
        self.assertEqual("--remove-label", self.labelled()[-1][-2])
        self.assertEqual("no", cb.load(self.run_dir, "questions.json")["Q1"]["answer"])

    def test_a_label_whose_call_failed_is_taken_off_unless_the_repository_has_none(self):
        self.automerge()
        self.planned(step("s1"))
        self.wake()
        self.ended("s1")
        kept = self.child
        ends = (
            ((0, "", ""), "the label was taken off", False),
            ((1, "", "failed to update: 'agent-merge-ok' not found"), "the label was taken off", False),
            ((1, "", "HTTP 502"), f"may stand on {BACKEND}#7", True))
        for number, (taken, left, stands) in enumerate(ends, 1):
            def child(argv, *rest, **options):
                if argv[1:3] != ["issue", "edit"]:
                    return kept(argv, *rest, **options)
                self.calls.append(argv[1:])
                return taken if "--remove-label" in argv else (1, "", "HTTP 502")
            with self.subTest(taken=taken), mock.patch.object(cb, "_child", child):
                self.calls.clear()
                said = self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")[1] if number == 1 else (
                    cb.automerge(self.run_dir, "Q1"))
                self.assertIn(left, said)
                self.assertEqual(["--add-label", "--remove-label"], [call[-2] for call in self.labelled()])
                self.assertEqual(stands, "labelled" in cb.load(self.run_dir, "questions.json")["Q1"])

    def test_the_night_an_automerged_answer_plans_starts_where_the_last_merged_nothing(self):
        self.automerge()
        with mock.patch.object(cb, "BARREN", 1):
            self.issue(BACKEND, 7)
            self.assertIn("answered yes by automerge", self.merge_asked()[1])
            # Behind a wait, it is the wait that holds it, and no word of the owner's.
            planned = cb.plan(self.run_dir)
            held = [*planned[:1], wait("s9", ADMIN, status="running"), {**planned[1], "after": ["s9"]}]
            cb.save(self.run_dir, "plan.json", held)
            cb.survey(self.run_dir)
            self.assertIn(f"s2 {BACKEND} waits on s9", self.main("status", "--run", self.run_name)[1])
            cb.save(self.run_dir, "plan.json", planned)
            self.assertTrue(self.wake()[0].startswith(f"launch s2 {BACKEND} "))
            # The answer pays for that one night, and for none after it.
            self.ended("s2")
            self.issue(BACKEND, 7, updated="2099-01-01T00:00:00Z")
            cb.survey(self.run_dir)
            self.assertIn(
                "a further one needs the owner's word",
                self.plan(*self.steps().values(), step("s3", trigger=f"Q1, {BACKEND}#7"))[1])

    def test_the_owner_turns_it_on_or_off_and_the_run_keeps_each_change(self):
        self.assertIn("automerge off", self.main("status", "--run", self.run_name)[1].splitlines()[0])
        self.assertEqual((0, "automerge on"), self.automerge())
        self.assertEqual((0, "automerge on"), self.automerge(by="terminal"))
        self.assertEqual((0, "automerge off"), self.automerge("off", "terminal"))
        changed = cb.load(self.run_dir, "state.json")["automerge_changed"]
        self.assertEqual(
            [("on", "the owner in Telegram"), ("off", "the owner in the terminal")],
            [(each["to"], each["by"]) for each in changed])
        lines = self.main("status", "--run", self.run_name)[1].splitlines()
        self.assertIn("automerge off", lines[0])
        self.assertIn(f"automerge changed: {'; '.join(cb.switched(self.run_dir, 'automerge'))}", lines)
        self.table[20] = 2000.0
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "20"}):
            self.assertIn("does not hold the run", self.automerge()[1])
        report = Path(self.main("report", "--run", self.run_name)[1]).read_text(encoding="utf-8").splitlines()
        self.assertIn("- automerge off at the end", report)
        self.assertEqual(2, sum(line.startswith("- automerge turned") for line in report))

    def test_off_a_merge_question_is_the_owners(self):
        self.assertEqual((0, "Q1"), self.merge_asked())
        self.assertEqual([], self.calls)
        self.assertEqual(["ask Q1"], self.wake())

    def test_on_it_answers_a_clean_green_pull_request_and_labels_its_issue(self):
        self.automerge()
        self.assertEqual(
            (0, f"Q1 answered yes by automerge: label agent-merge-ok on {BACKEND}#7, s2 runs it"),
            self.merge_asked())
        self.assertEqual(
            [["issue", "edit", "7", "--repo", f"o/{BACKEND}", "--add-label", "agent-merge-ok"]],
            self.labelled())
        asked = cb.load(self.run_dir, "questions.json")["Q1"]
        self.assertEqual(("yes", "automerge", "s2"), (asked["answer"], asked["by"], asked["night"]))
        self.assertEqual(f"label agent-merge-ok on {BACKEND}#7, Q1", self.steps()["s2"]["trigger"])
        # Nothing is put to the owner, and the night the label is for starts.
        self.planned(*self.steps().values())
        self.assertEqual([f"launch s2 {BACKEND} --pairs 4"], self.wake())
        self.ended("s2")
        report = Path(self.main("report", "--run", self.run_name)[1]).read_text(encoding="utf-8")
        self.assertIn(f"- Q1 on {BACKEND}#7: Merge? Answer: yes, by the run's automerge setting", report.splitlines())

    def refused(self, why, tried=0, **read):
        self.read.update(read)
        code, said = self.merge_asked()
        self.assertEqual(0, code, said)
        self.assertTrue(said.startswith("Q1, asked: automerge leaves it to the owner, "), said)
        self.assertIn(why, said)
        self.assertEqual(tried, len(self.labelled()))
        self.assertEqual([], [each for each in self.steps() if each != "s1"])
        self.assertIsNone(cb.load(self.run_dir, "questions.json")["Q1"]["answered"])
        self.assertEqual(["ask Q1"], self.wake())

    def test_a_red_check_is_the_owners(self):
        self.automerge()
        self.checks = 1
        self.refused("checks are not all green, pr-checks.sh exited 1")

    def test_a_pending_check_is_the_owners(self):
        self.automerge()
        self.checks = 8
        self.refused("pr-checks.sh exited 8")

    def test_checks_read_on_another_head_are_the_owners(self):
        self.automerge()
        self.checked = "b" * 40
        self.refused("read on another head")

    def test_a_pull_request_that_does_not_merge_clean_is_the_owners(self):
        self.automerge()
        self.refused("reads MERGEABLE, BLOCKED, not MERGEABLE, CLEAN", mergeStateStatus="BLOCKED")

    def test_an_unknown_mergeability_is_the_owners(self):
        self.automerge()
        self.refused(
            "GitHub did not answer: PR #5 reads UNKNOWN, UNKNOWN",
            mergeable="UNKNOWN",
            mergeStateStatus="UNKNOWN")

    def answered(self, said):
        self.assertEqual((0, f"Q1 answered yes by automerge: label agent-merge-ok on {BACKEND}#7, s2 runs it"), said)
        self.assertEqual(1, len(self.labelled()))

    def test_a_read_that_fails_and_then_answers_is_answered(self):
        self.automerge()
        self.reads = [cb.Refusal("pr-state.sh 5 exited 1: error connecting to api.github.com")]
        self.checks_first = [3]
        self.answered(self.merge_asked())
        self.assertEqual(3, self.tries)
        self.assertEqual(2, len(self.clock.slept))

    def test_an_unknown_merge_state_that_turns_clean_is_answered(self):
        self.automerge()
        self.reads = [{"mergeable": "UNKNOWN", "mergeStateStatus": "UNKNOWN"}, {"mergeStateStatus": "UNKNOWN"}]
        self.answered(self.merge_asked())
        self.assertEqual(3, self.tries)

    def test_a_read_that_never_answers_is_the_owners_after_a_bounded_time(self):
        for silent in ("pr-checks.sh", "api --paginate", "pr view", "issue view"):
            with self.subTest(silent=silent):
                self.setUp()
                self.automerge()
                self.silent = silent
                self.refused("to the owner, GitHub did not answer: ")
                # The wait of the question, and then the shorter one of the wake `refused` makes.
                self.assertLessEqual(self.clock.at, cb.ASKED_WAIT + cb.WAKE_WAIT)
                self.assertGreater(len(self.clock.slept), 2)

    def test_a_refusal_is_not_tried_again_now_or_at_a_wake(self):
        for field, value in (
            ("checks", 1),
            ("checks", 8),
            ("read", {"mergeable": "CONFLICTING", "mergeStateStatus": "UNKNOWN"}),
            ("files", [("CLAUDE.md", "")]),
            ("closes", [])
        ):
            with self.subTest(field=field, value=value):
                self.setUp()
                self.automerge()
                setattr(self, field, {**self.read, **value} if field == "read" else value)
                self.assertNotIn("did not answer", self.merge_asked()[1])
                self.assertEqual(["ask Q1"], self.wake())
                self.assertEqual((1, []), (self.tries, self.clock.slept))

    def test_a_head_that_moves_between_two_tries_is_the_owners(self):
        self.automerge()
        self.checks_first = [3]
        self.reads = [{"headRefOid": HEAD}]
        # Every read of the second try agrees on the new head, so only the first try's tells that it moved.
        self.checked = "c" * 40
        self.refused(f"PR #5 moved from {HEAD} while it was read", headRefOid="c" * 40)
        self.assertEqual(2, self.tries)

    def test_what_changes_during_the_wait_leaves_the_merge_to_the_owner(self):
        for why, change in (
            ("the setting is off", lambda: self.automerge("off")),
            ("the run is stopped", lambda: self.main("stop", "--run", self.run_name)),
            ("Q2 on the issue is still open", lambda: self.ask("Which?", "--issue", f"{BACKEND}#7")),
            ("it is answered already", lambda: self.answer("Q1", "no"))
        ):
            with self.subTest(why=why):
                self.setUp()
                self.automerge()
                self.checks_first = [3]
                with mock.patch.object(self.clock, "sleep", lambda _: change()):
                    self.assertEqual((0, f"Q1, asked: automerge leaves it to the owner, {why}"), self.merge_asked())
                self.assertEqual((2, []), (self.tries, self.labelled()))

    def unanswered(self):
        self.automerge()
        self.silent = "pr-checks.sh"
        self.assertIn("GitHub did not answer", self.merge_asked()[1])

    def test_a_merge_github_did_not_answer_for_is_answered_at_the_next_wake(self):
        self.unanswered()
        self.silent = ""
        self.assertEqual(
            [
                f"Q1 answered yes by automerge: label agent-merge-ok on {BACKEND}#7, s2 runs it",
                f"launch s2 {BACKEND} --pairs 4"],
            self.wake())
        asked = cb.load(self.run_dir, "questions.json")["Q1"]
        self.assertEqual(("yes", "automerge", None), (asked["answer"], asked["by"], asked["asked"]))

    def test_one_the_owner_was_asked_about_closes_by_itself_at_a_later_wake(self):
        self.unanswered()
        self.assertEqual(["ask Q1"], self.wake())
        self.silent = ""
        self.assertIn("Q1 answered yes by automerge", self.wake()[0])
        self.assertEqual(1, len(self.labelled()))

    def test_a_wake_that_finds_a_refusal_says_it_once_and_tries_no_more(self):
        for field, value, why in (
            ("checks", 1, "checks are not all green"),
            ("read", {"headRefOid": "c" * 40}, f"moved from {HEAD}")
        ):
            with self.subTest(field=field):
                self.setUp()
                self.unanswered()
                self.silent = ""
                setattr(self, field, {**self.read, **value} if field == "read" else value)
                said = self.wake()
                self.assertIn(f"Q1, asked: automerge leaves it to the owner, PR #5", said[0])
                self.assertIn(why, said[0])
                self.assertEqual("ask Q1", said[1])
                tries = self.tries
                self.assertNotIn("Q1, asked", " ".join(self.wake()))
                self.assertEqual((tries, []), (self.tries, self.labelled()))

    def test_a_wake_tries_none_the_owner_answered_nor_while_off_or_stopped(self):
        for how in ("answered", "off", "stopped"):
            with self.subTest(how=how):
                self.setUp()
                self.unanswered()
                self.silent, tries = "", self.tries
                if how == "answered":
                    self.answer("Q1", "no")
                elif how == "off":
                    self.automerge("off")
                else:
                    self.main("stop", "--run", self.run_name)
                self.assertNotIn("by automerge", " ".join(self.wake()))
                self.assertEqual((tries, []), (self.tries, self.labelled()))

    def test_a_question_opened_on_the_issue_since_holds_the_merge_at_the_wake(self):
        self.unanswered()
        self.silent = ""
        self.ask("Which option?", "--issue", f"{BACKEND}#7")
        self.assertEqual("Q1, asked: automerge leaves it to the owner, Q2 on the issue is still open", self.wake()[0])
        self.assertEqual([], self.labelled())

    def test_a_closed_pull_request_is_not_merged_and_its_question_is_withdrawn_at_the_wake(self):
        self.automerge()
        self.read["state"] = "CLOSED"
        self.assertIn("is CLOSED, not open", self.merge_asked()[1])
        self.assertIn(f"withdrawn Q1 on {BACKEND}#7: PR #5 was closed without a merge", self.wake())
        self.assertEqual([], self.labelled())

    def test_a_pull_request_that_moved_while_it_was_read_is_the_owners(self):
        self.automerge()
        # The checks and the state read one head, and the files another.
        self.checked = "c" * 40
        self.refused("moved from", headRefOid="c" * 40)

    def test_files_past_the_list_are_the_owners(self):
        self.automerge()
        self.count = 101
        self.refused("lists 2 of its 101 files")

    def test_a_pull_request_that_is_not_the_one_closing_the_issue_is_the_owners(self):
        for closes in (
            [f"https://github.com/o/{FRONTEND}/pull/5"],
            [f"https://github.com/o/{BACKEND}/pull/5", f"https://github.com/o/{BACKEND}/pull/6"]
        ):
            with self.subTest(closes=closes):
                self.setUp()
                self.automerge()
                self.closes = closes
                self.refused("pull request(s), not by PR #5 alone")

    def part(self, run="20261209-200000", **fields):
        """A pull request that closes nothing, and the night of its repository that sent it back."""
        self.closes = []
        entry = {
            "status": "returned",
            "closed_from": "stopped",
            "issues": [7],
            "keys": ["#7"],
            "pr": 5,
            "launched": "2026-12-09T20:05:00+00:00",
            "review_end": "clean",
            "rounds": [{"kind": "full", "raised": 0, "fixed": 0, "refused": 0}],
            "decisions": ["kept the name", f"reviewed {HEAD}"],
            **fields}
        path = self.parent / BACKEND / "artifacts" / "dispatch" / run / "state.json"
        self.put(path, json.dumps({"run": run, "groups": {"A7": entry}}))
        return path

    def test_a_reviewed_part_no_pull_request_closes_the_issue_of_is_answered(self):
        for body in ("Refs #7", "First of two.\n\nrefs: #6, #7.", "Refs #6 and #7", "Part of #7"):
            for fields in ({}, {"status": "handed-back", "closed_from": None}):
                with self.subTest(body=body, **fields):
                    self.setUp()
                    self.automerge()
                    self.part(**fields)
                    self.text["body"] = body
                    self.answered(self.merge_asked())

    def test_a_part_short_of_any_one_condition_is_the_owners(self):
        other = "b" * 40
        unnamed = "the last night's result for the issue does not name it"
        cases = (
            ("the night names another", {"pr": 6}, {}, unnamed),
            ("it names none", {"pr": None}, {}, unnamed),
            ("the night is at it still", {"status": "running", "closed_from": None}, {}, unnamed),
            ("another issue's night", {"issues": [8], "keys": ["#8"]}, {}, unnamed),
            ("at its ceiling", {"review_end": "ceiling"}, {}, "its review did not end clean"),
            ("a review of no round", {"rounds": []}, {}, "its review did not end clean"),
            ("moved since the review", {"decisions": [f"reviewed {other}"]}, {}, f"having reviewed {HEAD}"),
            ("no head recorded", {"decisions": ["kept the name"]}, {}, f"having reviewed {HEAD}"),
            ("a fork", {}, {"isCrossRepository": True}, "not the repository owner's"),
            ("a stranger", {}, {"author": {"login": "stranger"}}, "not the repository owner's"),
            ("moved as it was read", {}, {"headRefOid": other}, f"it moved from {HEAD}"),
            (
                "a body with no word of it",
                {},
                {"body": "See #7, Refs #70, Part of o/other#7"},
                "says neither Refs #7 nor Part of #7"),
            ("no body", {}, {"body": None}, "says neither Refs #7 nor Part of #7"))
        for name, night, text, why in cases:
            with self.subTest(name):
                self.setUp()
                self.automerge()
                self.part(**night)
                self.text.update(text)
                self.refused(why)

    def test_a_part_on_a_guarded_path_is_the_owners(self):
        self.automerge()
        self.part()
        self.files = [(".github/workflows/ci.yml", "")]
        self.refused("changes .github/workflows/ci.yml, which only the owner approves")

    def test_only_the_newest_night_of_the_issue_speaks_for_a_part(self):
        self.automerge()
        self.part()
        # A run older than the answer is not read, so one that is broken holds nothing back.
        self.put(self.parent / BACKEND / "artifacts" / "dispatch" / "20261201-200000" / "state.json", "{")
        self.assertEqual(5, cb._last_night(cb.reached(self.run_dir, BACKEND), 7)["pr"])
        self.part("20261210-200000", decisions=[])
        self.refused("no round is recorded")

    def test_a_parts_text_github_does_not_give_is_tried_again(self):
        self.automerge()
        self.part()
        self.silent = "isCrossRepository"
        self.refused("to the owner, GitHub did not answer: PR #5's text did not read")

    def test_another_question_open_on_the_issue_holds_the_merge_for_the_owner(self):
        self.automerge()
        self.ask("Which option?", "--issue", f"{BACKEND}#7")
        code, said = self.ask("Merge?", "--issue", f"{BACKEND}#7", "--pr", 5, kind="merge")
        self.assertEqual(
            (0, "Q2, asked: automerge leaves it to the owner, Q1 on the issue is still open"),
            (code, said))
        self.assertEqual([], self.calls)

    def test_a_label_that_did_not_land_leaves_the_question_open(self):
        self.automerge()
        self.label = 1
        self.refused("was not added, gh exited 1: HTTP 403", tried=2)

    def test_a_deny_a_guard_settings_or_a_ruleset_is_the_owners(self):
        for path in (
            ".claude/settings.json",
            ".claude/settings.local.json",
            "payload/.claude/settings.json",
            ".harness/settings.base.json",
            ".claude/commands/ship.md",
            "payload/.claude/agents/a.md",
            ".claude/hooks/guard-git-argv.py",
            "src/AuthGuard.ts",
            ".github/workflows/ci.yml",
            "rulesets/main.json",
            "harness_sync/render.py",
            "tools/ci-runner/ci-runner.py",
            "viewer/task_graph.py",
            ".claude/scripts/conduct_board.py",
            ".claude/scripts/pr-checks.sh",
            "CLAUDE.md",
            "CLAUDE.local.md",
            ".mcp.json",
            ".claude.json"
        ):
            for files in ([(path, "")], [("src/moved.json", path)]):
                with self.subTest(path=path, renamed=bool(files[0][1])):
                    self.setUp()
                    self.automerge()
                    self.files = [("src/app.ts", ""), *files]
                    self.refused(f"changes {path}, which only the owner approves")


OWN = """from pathlib import Path
with open("edited.txt", "a", encoding="utf-8") as out:
    out.write("once\\n")
Path(__file__).with_name("own.py.receipt").write_text("%s\\n", encoding="utf-8")
"""


TRAILER = "Filed by hand rather than by a sweep: no second auditor verified it at filing."


class TheAutofile(Workspace):
    """The owner's run setting under which the helper files an issue unasked, and the approval that files one without."""

    def setUp(self):
        super().setUp()
        self.start()
        self.created, self.result = [], None
        # The board counts filings by the day, so a midnight inside a test would part a filing from its count.
        now = cb.now()
        self.enterContext(mock.patch.object(cb, "now", lambda: now))
        for patch in (
            mock.patch.object(issue_filing, "create", self.create),
            mock.patch.object(issue_filing, "helper", self.listed),
            mock.patch.object(issue_filing, "owned_issues", self.owners)
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def listed(self, root, script):
        self.assertEqual("gh-issue-list.sh", script)
        return json.dumps([{"number": n, "title": i.title, "state": "OPEN" if i.open else "CLOSED"}
                           for n, i in self.issues.get(root.name, {}).items()])

    def create(self, root, slug, text, *labels):
        self.assertEqual(f"o/{root.name}", slug)
        if self.result:
            raise self.result
        self.created.append((root.name, text, labels))
        number = 100 + len(self.created)
        return number, f"https://github.com/{slug}/issues/{number}"

    def autofile(self, switch="on"):
        self.assertEqual(
            (0, f"autofile {switch}"),
            self.main("autofile", switch, "--by", "telegram", "--run", self.run_name))

    def file(self, title="A finding", repo=BACKEND, command="file-issue", source=None):
        source = source or self.put(self.run_dir / "issue.md", f"{title}\n\nWhat was found.\n\n{TRAILER}\n")
        return self.main(
            command,
            repo,
            "--from",
            source,
            "--kind",
            "bug",
            "--severity",
            "medium",
            "--area",
            "code",
            "--route",
            "hand",
            "--run",
            self.run_name)

    def test_on_an_issue_is_filed_with_its_row_and_shown(self):
        self.autofile()
        url = f"https://github.com/o/{BACKEND}/issues/101"
        self.assertEqual((0, f"filed {BACKEND}#101 {url}"), self.file())
        (repo, text, labels), = self.created
        self.assertEqual((BACKEND, ("bug", "medium", "code", "hand")), (repo, labels))
        self.assertTrue(text.startswith("A finding\n\nWhat was found."))
        self.assertEqual([(BACKEND, 101)], self.synced)
        self.assertIn("autofile on (1 of 50 today)", self.main("status", "--run", self.run_name)[1].splitlines()[0])
        report = Path(self.main("report", "--run", self.run_name)[1]).read_text(encoding="utf-8")
        self.assertRegex(
            report,
            rf"## Issues filed\n\n- {BACKEND}#101 {url}: A finding, by the run's autofile setting, ")
        self.assertIn("- autofile on at the end", report)
        self.assertRegex(report, r"- autofile turned on at \S+ by the owner in Telegram")

    def test_off_it_files_nothing_and_the_approval_files(self):
        code, said = self.file()
        self.assertEqual(2, code)
        self.assertIn("the autofile setting is off; `approve-issue`", said)
        self.assertEqual(0, self.file(command="approve-issue")[0])
        self.assertEqual("prompt", cb.load(self.run_dir, cb.FILED, list)[0]["by"])
        self.autofile()
        self.autofile("off")
        self.assertIn("setting is off", self.file("Another")[1])
        self.assertEqual(1, len(self.created))

    def test_a_stopped_run_files_nothing_by_the_setting(self):
        self.autofile()
        self.main("stop", "--run", self.run_name)
        self.assertIn("the run is stopped", self.file()[1])
        self.assertEqual([], self.created)

    def test_only_a_repository_of_the_runs_scope_is_filed_in(self):
        self.autofile()
        state = cb.load(self.run_dir, "state.json")
        cb.save(self.run_dir, "state.json", {**state, "repos": [BACKEND, "example-frontend"]})
        for repo, said in (
            (ADMIN, "is not in this run's scope"),
            ("elsewhere", "is not in this run's scope"),
            ("example-frontend", "nothing is run, asked or recorded")
        ):
            for command in ("file-issue", "approve-issue"):
                with self.subTest(repo=repo, command=command):
                    self.assertIn(said, self.file(repo=repo, command=command)[1])
        self.assertEqual([], self.created)

    def test_no_sweeps_route_is_claimed(self):
        for command in ("file-issue", "approve-issue"):
            for route in ("sweep", "mutation"):
                with self.subTest(command=command, route=route), contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit):
                    cb._parser().parse_args([
                        command,
                        BACKEND,
                        "--from",
                        "x",
                        "--kind",
                        "bug",
                        "--severity",
                        "low",
                        "--area",
                        "code",
                        "--run",
                        "r",
                        "--route",
                        route])

    def test_a_text_from_outside_the_run_is_never_filed(self):
        self.autofile()
        secret = self.put(self.parent / "channels" / ".env", "TOKEN=1\n")
        self.assertIn("is not under the run's directory", self.file(source=secret)[1])
        self.assertEqual([], self.created)

    def test_one_text_is_filed_once_whatever_the_repository_the_run_or_the_line_ends(self):
        self.autofile()
        self.file()
        crlf = self.put(self.run_dir / "again.md", f"A finding\r\n\r\nWhat was found.\r\n\r\n{TRAILER}\r\n")
        for repo, source in ((BACKEND, None), (ADMIN, None), (ADMIN, crlf)):
            for command in ("file-issue", "approve-issue"):
                with self.subTest(repo=repo, source=source, command=command):
                    self.assertIn(
                        f"filed already, as {BACKEND}#101",
                        self.file(repo=repo, source=source, command=command)[1])
        # An earlier run's filing counts too.
        shutil.move(self.run_dir / cb.FILED, self.put(self.root / "artifacts/conduct/20200101-000000/x", "").parent)
        self.assertIn("filed already", self.file()[1])
        self.assertEqual(1, len(self.created))

    def test_an_open_issue_of_the_owners_with_the_title_is_not_filed_again(self):
        self.autofile()
        self.issue(BACKEND, 7, title="a  Finding")
        self.assertIn(f"{BACKEND}#7 is open under this title", self.file()[1])
        self.assertEqual([], self.created)
        # A closed one is no twin, and a stranger's would let them suppress a finding.
        self.issue(BACKEND, 7, title="A finding", is_open=False)
        self.issue(BACKEND, 8, title="A finding", owned=False)
        self.owned[BACKEND] = {7}
        self.assertEqual(0, self.file()[0])

    def test_the_setting_files_fifty_a_day_and_the_next_is_the_owners(self):
        self.autofile()
        today = cb.now().isoformat()
        kept = [{
            "at": today,
            "by": "autofile",
            "repo": BACKEND,
            "sha256": str(n),
            "number": n,
            "url": "u",
            "title": "t"}
                for n in range(1, cb.FILINGS_A_DAY)]
        # The owner's own and another day's do not count, and an earlier run's of today does.
        yesterday = (cb.now() - timedelta(days=1)).isoformat()
        other = [{**kept[0], "sha256": "x", "by": "prompt"}, {**kept[0], "sha256": "y", "at": yesterday}]
        earlier = self.root / "artifacts" / "conduct" / "20200101-000000"
        earlier.mkdir()
        cb.save(earlier, cb.FILED, [*kept, *other])
        self.assertEqual(0, self.file("The fiftieth")[0])
        self.assertIn("filed 50 issues today", self.file("One more")[1])
        self.assertEqual(1, len(self.created))
        self.assertEqual(0, self.file("One more", command="approve-issue")[0])

    def test_a_refused_text_is_free_to_be_written_again_and_counts_for_nothing(self):
        self.autofile()
        self.result = issue_filing.NotFiled('gh-issue-create.sh exited 5: refused: the text names "acme"')
        self.assertIn("exited 5", self.file()[1])
        self.assertEqual(([], 0), (cb.load(self.run_dir, cb.FILED, list), cb.filed_today()))
        self.result = None
        self.assertEqual(0, self.file()[0])

    def test_a_filing_with_no_known_end_is_held_counted_and_said(self):
        self.autofile()
        self.result = cb.Refusal("gh-issue-create.sh did not end")
        self.assertIn("did not end", self.file()[1])
        self.result = None
        self.assertIn("has no known end", self.file(command="approve-issue")[1])
        self.assertEqual(1, cb.filed_today())
        self.assertIn(
            f"- {BACKEND}, whether it was filed is not known: A finding",
            cb.filing_line(cb.load(self.run_dir, cb.FILED, list)[0]))
        (record,) = cb.load(self.run_dir, cb.FILED, list)
        late = (cb.now() - timedelta(seconds=cb.FILING_WAIT + 1)).isoformat()
        cb.save(self.run_dir, cb.FILED, [{**record, "at": late}])
        self.assertEqual(0, self.file()[0])
        self.assertEqual([101], [each["number"] for each in cb.load(self.run_dir, cb.FILED, list)])

    def test_a_row_that_was_not_placed_is_said_and_the_filing_stands(self):
        self.autofile()
        with mock.patch.object(cb, "sync_row", side_effect=cb.Refusal("tasks sync 101 exited 2: no such issue")):
            code, said = self.file()
        self.assertEqual(0, code)
        self.assertIn("its row is not placed", said.splitlines()[1])
        self.assertIn("filed already", self.file()[1])

    def test_the_approvals_prompt_names_the_title(self):
        source = self.put(self.run_dir / "issue.md", f"A finding\n\nText.\n\n{TRAILER}\n").relative_to(self.root)
        line = (f"{HELPER} approve-issue {BACKEND} --from {source.as_posix()} --kind bug --severity low --area code "
                f"--route hand --run {self.run_name}")
        said = json.loads(cb.prompt(json.dumps({"tool_name": "Bash", "tool_input": {"command": line}})))
        self.assertTrue(said["hookSpecificOutput"]["permissionDecisionReason"].endswith("issue.md: A finding"))
        self.assertEqual(
            "",
            cb.prompt(json.dumps({
                "tool_name": "Bash",
                "tool_input": {
                    "command": line.replace("approve-issue", "file-issue")}})))


class TheFiling(unittest.TestCase):
    """issue_filing.create over the real gh-issue-create.sh, in a public checkout whose `gh` is a stand-in."""

    def setUp(self):
        held = tempfile.TemporaryDirectory(prefix="filing-")
        self.addCleanup(held.cleanup)
        parent = Path(held.name).resolve()
        self.root, self.log = parent / "shop", parent / "gh.log"
        scripts = self.root / ".claude" / "scripts"
        scripts.mkdir(parents=True)
        for name in (
            "gh-issue-create.sh",
            "gh-label-ensure.sh",
            "gh-read-bound.sh",
            "pick-python.sh",
            "private-names.sh",
            "private_names.py"
        ):
            shutil.copy(SCRIPTS / name, scripts)
        (self.root / ".harness").mkdir()
        (self.root / ".harness" / "config.json").write_text('{"repo": "o/shop"}', encoding="utf-8")
        (parent / ".private").mkdir()
        (parent / ".private" / "harness-targets.json").write_text(
            '[{"repo": "o/vault", "config": {"repo": "o/vault"}}]',
            encoding="utf-8")
        binaries = parent / "bin"
        binaries.mkdir()
        gh = binaries / "gh"
        gh.write_text(
            f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> '{self.log.as_posix()}'
case "$*" in
  *"repo view o/vault"*) echo PRIVATE ;;
  *"--json visibility"*) echo PUBLIC ;;
  *"repo view"*) echo o/shop ;;
  *"label list"*) printf '%s\\n' bug medium code ;;
  *"issue create"*) cat >/dev/null; echo "${{GH_SAYS-https://github.com/o/shop/issues/12}}"; exit "${{GH_EXIT-0}}" ;;
  *) echo "unexpected: $*" >&2; exit 99 ;;
esac
""",
            encoding="utf-8",
            newline="\n")
        gh.chmod(0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{binaries}{os.pathsep}{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)

    def create(self, body="What was found.", labels=("bug", "medium", "code", "hand")):
        return issue_filing.create(self.root, "o/shop", f"A finding\n\n{body}\n\n{TRAILER}\n", *labels)

    def filed(self):
        return "issue create" in (self.log.read_text(encoding="utf-8") if self.log.exists() else "")

    def test_the_repositorys_own_helper_files_it(self):
        self.assertEqual((12, "https://github.com/o/shop/issues/12"), self.create())
        self.assertIn(
            "--repo o/shop --title A finding --label bug --label medium --label code",
            self.log.read_text(encoding="utf-8"))

    def test_a_private_name_and_a_word_outside_the_closed_sets_file_nothing(self):
        for said, options in (
            ('exited 5: refused: the text names "vault"', {"body": "Seen in vault."}),
            ("exited 2: not a kind", {"labels": ("chore", "medium", "code", "hand")}),
            ("exited 2: the body does not end with the trailer", {"labels": ("bug", "medium", "code", "sweep")})
        ):
            with self.subTest(said=said), self.assertRaisesRegex(issue_filing.NotFiled, said):
                self.create(**options)
        self.assertFalse(self.filed())

    def test_a_helper_that_refuses_no_private_name_is_not_run(self):
        (self.root / ".claude" / "scripts" / "gh-issue-create.sh").write_text("exit 0\n", encoding="utf-8")
        with self.assertRaisesRegex(issue_filing.NotFiled, "until a harness sync lands"):
            self.create()

    def test_an_end_that_names_no_issue_there_is_not_known(self):
        for env in ({"GH_EXIT": "1"}, {"GH_SAYS": ""}, {"GH_SAYS": "https://github.com/o/else/issues/12"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                with self.assertRaisesRegex(cb.Refusal, "whether it was filed is not known") as raised:
                    self.create()
                self.assertNotIsInstance(raised.exception, issue_filing.NotFiled)


class TheConductorsOwnScripts(Workspace):
    """A script the conductor wrote, put to the owner with what it publishes, and run in the main checkout on a yes."""

    apply, refuses_to_apply = TheApprovals.apply, TheApprovals.refuses_to_apply

    def setUp(self):
        super().setUp()
        self.start()
        managed = self.put(
            self.parent / "managed-settings.json",
            json.dumps({"permissions": {"deny": [
                "Bash(gh secret:*)"]}}))
        self.gh = []

        def child(argv, cwd):
            self.gh.append(argv[1:])
            return 0, json.dumps({"isPrivate": argv[3] == f"o/{BACKEND}"}), ""
        for patch in (
            mock.patch.object(cb, "_child", child),
            mock.patch.object(cb, "path_which", lambda _name: "gh"),
            mock.patch.object(cb, "MANAGED", managed)
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def written(self, text=OWN % "applied", name="own.py", where=None):
        script = self.put((where or self.run_dir) / name, text)
        self.text = self.put(self.run_dir / "issue-body.md", "What a night found.\n")
        return script.relative_to(self.root).as_posix()

    def own(self, script, *options, answered="yes"):
        said = self.ask("File the finding?", "--script", script, *options, kind="script")
        if answered and said[0] == 0:
            self.assertEqual(0, self.answer(said[1], answered)[0])
        return said

    def edits(self):
        path = self.root / "edited.txt"
        return path.read_text(encoding="utf-8").split() if path.exists() else []

    def scripts_in_report(self):
        code, path = self.main("report", "--run", self.run_name)
        self.assertEqual(0, code, path)
        text = Path(path).read_text(encoding="utf-8")
        return text.split("## Scripts\n\n", 1)[1].split("\n\n", 1)[0].splitlines()

    def test_the_question_carries_the_digests_and_says_where_it_publishes_in_public(self):
        script = self.written()
        texts = self.text.relative_to(self.root).as_posix()
        self.assertEqual(
            (0, "Q1"),
            self.own(script, "--texts", texts, "--publishes", f"{HARNESS},{BACKEND}", answered=None))
        asked = cb.load(self.run_dir, "questions.json")["Q1"]
        self.assertEqual(
            (script, dr._sha256(self.root / script), {texts: dr._sha256(self.text)}),
            (asked["script"], asked["sha256"], asked["texts"]))
        self.assertEqual(
            ([HARNESS, BACKEND], [HARNESS], [], None),
            (asked["publishes"], asked["public"], asked["paths"], asked["issue"]))
        # A visibility that does not read is taken as public.
        with mock.patch.object(cb, "_child", lambda *_: (1, "", "denied")):
            self.assertEqual([BACKEND], cb.own_script(self.run_dir, script, [texts], [BACKEND])["public"])

        def hung(*_):
            raise cb.Refusal("gh took over 60 s")
        with mock.patch.object(cb, "_child", hung):
            self.assertEqual([BACKEND], cb.own_script(self.run_dir, script, [texts], [BACKEND])["public"])

    def test_yes_runs_it_once_in_the_main_checkout_and_the_report_says_so(self):
        self.own(self.written())
        self.assertEqual((0, "applied"), self.apply())
        self.assertEqual(["once"], self.edits())
        self.assertEqual((0, "already applied"), self.apply())
        self.assertEqual(["once"], self.edits())
        line, = self.scripts_in_report()
        self.assertRegex(
            line,
            rf"^- Q1, the conductor's own artifacts/conduct/{self.run_name}/own.py: answered yes, "
            r"run by apply \S+; receipt: applied$")

    def test_no_runs_nothing(self):
        self.own(self.written(), answered="no")
        self.refuses_to_apply("Q1 was not answered yes")
        self.assertEqual(
            ["- Q1, the conductor's own artifacts/conduct/" f"{self.run_name}/own.py: answered no; "
             "receipt: none"],
            self.scripts_in_report())

    def test_a_script_or_a_text_changed_after_the_question_is_refused(self):
        script = self.written()
        self.own(script, "--texts", self.text.relative_to(self.root).as_posix())
        self.put(self.text, "Something else.\n")
        self.refuses_to_apply("issue-body.md is not the one Q1 was asked about")
        self.put(self.text, "What a night found.\n")
        self.put(self.root / script, OWN % "applied" + "# more\n")
        self.refuses_to_apply("own.py is not the one Q1 was asked about")

    def test_a_script_the_owner_ran_in_the_terminal_is_read_and_not_run(self):
        script = self.written()
        self.own(script)
        self.put(self.root / f"{script}.receipt", "applied\n")
        self.assertEqual((0, "already applied"), self.apply())
        self.assertEqual([], self.edits())
        self.assertIn("answered yes, run in the terminal, read by apply", self.scripts_in_report()[0])

    def test_a_script_that_did_not_apply_is_refused_and_may_be_run_again(self):
        self.own(self.written(OWN % "failed"))
        for _ in range(2):
            code, said = self.apply()
            self.assertEqual(2, code)
            self.assertIn("left a receipt ending 'failed'", said)
        self.assertEqual(["once", "once"], self.edits())

    def test_a_module_beside_the_script_the_owner_was_not_shown_is_never_imported(self):
        script = self.written("import planted\n" + OWN % "applied")
        self.put(self.run_dir / "planted.py", "")
        self.own(script)
        self.refuses_to_apply("left no receipt")

    def test_it_runs_as_an_executor_so_an_issue_it_files_writes_no_task_list(self):
        marked = "import os\nassert os.environ.get('HARNESS_DISPATCHED') == '1'\n" + OWN % "applied"
        self.own(self.written(marked))
        with mock.patch.dict(os.environ):
            os.environ.pop("HARNESS_DISPATCHED", None)
            self.assertEqual((0, "applied"), self.apply())

    def test_a_script_under_the_handoff_directory_is_asked_about_too(self):
        script = self.written(where=self.root / "artifacts" / "handoff")
        self.assertEqual((0, "Q1"), self.own(script))
        self.assertEqual((0, "applied"), self.apply())

    def test_what_no_owner_could_be_shown_or_trust_is_never_asked(self):
        script = self.written()
        texts = self.text.relative_to(self.root).as_posix()
        outside = self.put(self.root / "own.py", OWN % "applied").relative_to(self.root).as_posix()
        silent = self.written("print('no receipt')\n", name="silent.py")
        other = self.written(OWN % "applied" + "# writes other.py.receipt\n", name="other.py")
        for options, said in (
            ((outside,), "is not a file under"),
            ((f"artifacts/conduct/{self.run_name}/../../../own.py",), "is not a file under"),
            ((script, "--texts", "own.py"), "own.py is not a file under"),
            ((silent,), "does not spell out its receipt's name, silent.py.receipt"),
            ((other,), "does not spell out its receipt's name, other.py.receipt"),
            ((script, "--publishes", HARNESS), "takes --texts"),
            ((script, "--texts", texts, "--publishes", "nowhere"), "nowhere is not in"),
            ((script, "--issue", f"{BACKEND}#8"), "asked with no --issue")
        ):
            with self.subTest(options=options):
                code, line = self.own(*options, answered=None)
                self.assertEqual(2, code, line)
                self.assertIn(said, line)
        self.assertIn("go with --script", self.ask("Which?", "--texts", texts)[1])
        self.assertIn("takes --issue, or --script", self.ask("Which?", kind="script")[1])
        self.assertEqual({}, cb.load(self.run_dir, "questions.json"))
        self.assertEqual((0, "Q1"), self.own(script, answered=None))
        self.assertIn("Q1 already asks about", self.own(script, answered=None)[1])
        # A script that has run already is not asked about.
        self.put(self.root / f"{script}.receipt", "applied\n")
        self.answer("Q1", "no")
        self.assertIn("already reads applied", self.own(script, answered=None)[1])

    def test_what_a_chat_cannot_approve_needs_the_terminal(self):
        for name, extra, paths in (
            ("out.py", "", f"edited.txt,{self.parent / 'elsewhere.txt'}"),
            ("git.py", "", ".git/config"),
            ("nested.py", "", ".claude/worktrees/x/.git/config"),
            ("sib.py", "", (self.parent / BACKEND / ".git" / "config").as_posix()),
            ("deny.py", "# gh secret set\n", ""),
            ("admin.py", "# sudo\n", "")
        ):
            with self.subTest(name=name):
                cb.save(self.run_dir, "questions.json", {})
                text = (OWN % "applied").replace("own.py.receipt", f"{name}.receipt") + extra
                self.own(self.written(text, name=name), *(("--paths", paths) if paths else ()))
                self.refuses_to_apply("needs the terminal")
        # A file of another checkout of the run is the conductor's to edit.
        cb.save(self.run_dir, "questions.json", {})
        self.own(self.written(), "--paths", (self.parent / BACKEND / "notes.md").as_posix())
        self.assertEqual((0, "applied"), self.apply())

    def test_a_file_git_ignores_in_a_checkout_of_the_run_is_the_conductors_to_edit(self):
        sibling = self.parent / BACKEND
        ignoring(sibling, "settings.local.json")
        self.own(self.written(), "--paths", (sibling / ".claude" / "settings.local.json").as_posix())
        self.assertEqual((0, "applied"), self.apply())
        self.assertEqual(["once"], self.edits())

    def test_a_hand_back_question_an_older_helper_kept_is_still_reported(self):
        cb.save(
            self.run_dir,
            "questions.json",
            {"Q1": {
                "kind": "script",
                "text": "Apply?",
                "repo": BACKEND,
                "issue": 8,
                "script": "gone/edit.py",
                "sha256": "0",
                "added": "t",
                "asked": None,
                "answer": "yes",
                "answered": "t"}})
        self.assertEqual(
            [f"- Q1, {BACKEND}#8's hand-back gone/edit.py: answered yes, who ran it not recorded; receipt: "
             "none"],
            self.scripts_in_report())


class TheReport(Workspace):
    def setUp(self):
        super().setUp()
        self.start()
        self.planned(step("s1"))
        self.wake()

    def report(self):
        code, path = self.main("report", "--run", self.run_name)
        self.assertEqual(0, code, path)
        return Path(path).read_text(encoding="utf-8")

    def test_the_report_adds_up_the_nights_and_the_conductors_own_sessions(self):
        # The listener's lines are in the journal beside those of the wakes.
        cb._journal(self.run_dir, ["pool s1 4 -> 5"])
        cb.save(self.run_dir, "s1.result.json", NIGHT)
        self.ended("s1", tokens=[7, 3, 0.25])
        counts = {"input_tokens": 1, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 1}
        turns = [{"id": "m1", "usage": counts}, {"id": "m1", "usage": {**counts, "output_tokens": 9}}, {"content": "x"}]
        self.put(
            self.parent / "projects" / dr.project_slug(str(self.root)) / "session-1.jsonl",
            "\n".join(json.dumps({"message": turn}) for turn in turns) + "\nnot json\n")
        text = self.report()
        for line in (
            "- s1 done, trigger first run: night 20261208-120000 ended night-end, merged PR #50, 0 handed "
            "back, 1 filed",
            "- tokens: 107 in, cache included, 23 out, $1.75",
            "- 1 wakes, at most 4 of 6 executors at once",
            "- tokens of the sessions that held the run: 6 in, cache included, 9 out"
        ):
            self.assertIn(line, text.splitlines())

    def test_the_report_lists_each_command_a_night_ended_as_hung(self):
        hang = {
            "group": "G1",
            "command": "dotnet test",
            "seconds": 9180,
            "followed": "the executor was told and went on"}
        cb.save(self.run_dir, "s1.result.json", {**NIGHT, "hangs": [hang, "garbled"]})
        self.ended("s1")
        lines = self.report().splitlines()
        at = lines.index("- s1 done, trigger first run: night 20261208-120000 ended night-end, merged PR #50, 0 handed "
                         "back, 1 filed")
        self.assertEqual(
            '  - hung in G1: "dotnet test" stood 153 min; the executor was told and went on',
            lines[at + 1])

    def test_the_report_closes_the_run_only_when_nothing_runs_and_nothing_is_asked(self):
        opened = self.root / "artifacts" / "conduct" / "open"
        self.report()
        self.assertTrue(opened.exists(), "a step still runs")
        self.ended("s1")
        self.ask()
        self.assertIn("Which one? Not answered.", self.report())
        self.assertTrue(opened.exists(), "a question is still open")
        self.answer("Q1")
        self.report()
        self.assertFalse(opened.exists())
        self.assertEqual("no open run", conduct_watch.check(self.root, self.fail, 9e9))
        self.assertIn("is not open", self.main("wake", "--run", self.run_name)[1])

    def test_a_stopped_run_closes_with_its_questions_open(self):
        self.ended("s1")
        self.ask()
        self.main("stop", "--run", self.run_name)
        self.report()
        self.assertFalse((self.root / "artifacts" / "conduct" / "open").exists())


class TheSleep(Workspace):
    """--sleep is the run's, and the session suspends the machine only on a `sleep:` line from `sleep check`."""

    def setUp(self):
        super().setUp()
        self.others = []
        patch = mock.patch.object(cb, "claude_sessions", lambda me: [pid for pid in self.others if pid != me])
        patch.start()
        self.addCleanup(patch.stop)

    def sleep(self, *argv):
        return self.main("sleep", *argv, "--run", self.run_name)

    def check(self):
        code, line = self.sleep("check")
        self.assertEqual(0, code, line)
        return line

    def test_the_token_is_kept_for_a_resume_and_the_owner_turns_it_on_or_off(self):
        self.start(6, "--sleep")
        self.assertTrue(cb.load(self.run_dir, "state.json")["sleep"])
        self.assertEqual((3, self.run_name), self.main("start"))
        self.assertTrue(cb.load(self.run_dir, "state.json")["sleep"])
        self.assertIn("--sleep on", self.main("status", "--run", self.run_name)[1].splitlines()[0])
        self.assertEqual((2, "refused: sleep off needs --by terminal or --by telegram"), self.sleep("off"))
        self.assertEqual((0, "sleep off"), self.sleep("off", "--by", "telegram"))
        self.assertEqual((0, "sleep off"), self.sleep("off", "--by", "terminal"))
        self.assertEqual("stay: --sleep is off", self.check())
        self.assertEqual((0, "sleep on"), self.sleep("on", "--by", "terminal"))
        changed = cb.load(self.run_dir, "state.json")["sleep_changed"]
        self.assertEqual(
            [("off", "the owner in Telegram"), ("on", "the owner in the terminal")],
            [(each["to"], each["by"]) for each in changed])
        lines = [f"{each['to']} at {each['at']} by {each['by']}" for each in changed]
        self.assertIn(f"sleep changed: {'; '.join(lines)}", self.main("status", "--run", self.run_name)[1].splitlines())
        self.table[20] = 2000.0
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "20"}):
            self.assertIn("does not hold the run", self.sleep("off", "--by", "terminal")[1])
        report = Path(self.main("report", "--run", self.run_name)[1]).read_text(encoding="utf-8").splitlines()
        self.assertIn("- --sleep on at the end", report)
        self.assertEqual(
            [f"- --sleep turned {each['to']} at {each['at']} by {each['by']}" for each in changed],
            [line for line in report if line.startswith("- --sleep turned")])

    def test_without_the_token_nothing_suspends_the_machine_until_a_resume_names_it(self):
        self.start()
        self.assertFalse(cb.load(self.run_dir, "state.json")["sleep"])
        self.assertEqual("stay: --sleep is off", self.check())
        self.assertEqual((3, self.run_name), self.main("start", "--sleep"))
        state = cb.load(self.run_dir, "state.json")
        self.assertEqual(
            (True, ["the owner in the terminal"]),
            (state["sleep"], [change["by"] for change in state["sleep_changed"]]))
        self.main("report", "--run", self.run_name)
        self.assertEqual("sleep: the run is closed", self.check())

    def test_a_closed_run_sleeps_but_never_over_a_question_a_live_step_or_another_session(self):
        self.start(6, "--sleep")
        self.planned(step("s1"))
        self.wake()
        self.assertEqual("stay: the run is open, and s1 runs but a usage limit's wait", self.check())
        self.ended("s1")
        self.ask()
        self.main("report", "--run", self.run_name)
        self.assertEqual("stay: Q1 open, whose answer could not arrive", self.check())
        self.answer("Q1")
        self.main("report", "--run", self.run_name)
        self.assertEqual("no open run", conduct_watch.check(self.root, self.fail, 9e9))
        self.others = [10, 42]
        self.assertEqual("stay: another Claude Code session runs, pid 42", self.check())
        self.others = [10]
        # A /deps night holds the machine by a power request, which the suspend does not honour.
        night = self.put(
            self.parent / BACKEND / "artifacts" / "dispatch" / "20261209-030000" / "state.json",
            json.dumps({"kind": "deps", "deps": {"pid": os.getpid()}}))
        self.assertEqual(f"stay: a /deps night runs, {BACKEND} 20261209-030000", self.check())
        # One that died unreported, its pid another process's since, is no night.
        os.utime(night, (0, 0))
        self.assertEqual([], cb.deps_nights())
        night.write_text(json.dumps({"kind": "deps", "deps": {"pid": 0x7FFFFFFF}}), encoding="utf-8")
        # Between two nights of a chain no night has a pid yet, and the chain's own mark holds the machine.
        self.table[40] = 4000.0
        mark = self.put(self.parent / ADMIN / cb.DEPS_CHAIN, json.dumps({"pid": 40, "at": 4001.0}))
        self.assertEqual(f"stay: a /deps night runs, {ADMIN} chain", self.check())
        # A chain that died with its mark left, its pid another process's since, holds nothing.
        self.table[40] = 4005.0
        self.assertEqual([], cb.deps_nights())
        mark.unlink()
        # A night whose process outlived its step's end still runs executors.
        self.table[30] = 3000.0
        entries = cb.load(self.run_dir, "children.json")
        entries["s1"].update(pid=30, started=3000.0)
        cb.save(self.run_dir, "children.json", entries)
        self.assertEqual("stay: s1 alive", self.check())
        del self.table[30]
        self.assertEqual("sleep: the run is closed", self.check())
        # The owner woke the machine, and the listener's exit or their message is the next turn.
        self.assertEqual("stay: sleep was tried once already as the run is closed", self.check())

    def test_an_open_run_sleeps_only_while_nothing_runs_but_a_limit_an_hour_or_more_away(self):
        self.start(6, "--sleep")
        later = (cb.now() + timedelta(hours=5)).isoformat(timespec="seconds")
        self.planned(wait("s1", cond="limit-reset", until=later), wait("s2", ADMIN, cond="limit-reset", until=later))
        self.assertEqual(["wait s1 limit-reset", "wait s2 limit-reset"], self.wake()[:2])
        # Each waiter lives on through the suspend, so the watchdog reads the run as running.
        self.table[30] = 3000.0
        entries = cb.load(self.run_dir, "children.json")
        entries["s1"].update(pid=30, started=3000.0)
        cb.save(self.run_dir, "children.json", entries)
        reset = cb.moment(later).isoformat(timespec="minutes")
        self.assertEqual(f"sleep: every night waits on a usage limit, the first reset at {reset}", self.check())
        self.assertEqual(f"{self.run_name} is running", conduct_watch.check(self.root, self.fail, 9e9))
        self.assertEqual(
            f"stay: sleep was tried once already as every night waits on a usage limit, the first reset "
            f"at {reset}",
            self.check())
        steps = self.steps()
        soon = (cb.now() + timedelta(minutes=30)).isoformat(timespec="seconds")
        steps["s2"]["cond"]["until"] = soon
        cb.save(self.run_dir, "plan.json", list(steps.values()))
        self.assertEqual(
            f"stay: a usage limit resets at {cb.moment(soon).isoformat(timespec='minutes')}, within "
            "the hour",
            self.check())
        steps["s2"]["cond"] = {"type": "pr-merged", "number": 5, "until": None}
        cb.save(self.run_dir, "plan.json", list(steps.values()))
        self.assertEqual("stay: the run is open, and s2 runs but a usage limit's wait", self.check())

    def test_claude_sessions_are_read_from_the_process_table_without_the_asking_one(self):
        table = '"claude.exe","10","Console","1","300,000 K"\r\n"Claude.exe","42","Console","1","9 K"\r\n'
        tasklist, claude = "C:/Windows/System32/tasklist.exe", "C:/Users/o/.local/bin/claude.exe"
        # The npm install runs node behind claude.cmd, so its sessions have no image of their own to count.
        for found in ({}, {"claude": "C:/Users/o/AppData/Roaming/npm/claude.cmd"}, {"claude": claude}):
            with self.subTest(found=found), mock.patch.object(cb, "path_which", found.get):
                with self.assertRaisesRegex(dr.Refusal, "no other session can be ruled out"):
                    CLAUDE_SESSIONS(10)
        with mock.patch.object(cb, "path_which", {"claude": claude, "tasklist": tasklist}.get):
            with mock.patch.object(cb, "_child", return_value=(0, table, "")) as child:
                self.assertEqual([42], CLAUDE_SESSIONS(10))
            # Resolved on PATH alone, so a tasklist.exe planted in the checkout never answers for the process table.
            self.assertEqual(tasklist, child.call_args.args[0][0])
            info = "INFO: No tasks are running which match the specified criteria.\r\n"
            with mock.patch.object(cb, "_child", return_value=(0, info, "")):
                self.assertEqual([], CLAUDE_SESSIONS(10))
            with mock.patch.object(cb, "_child", return_value=(1, "", "ERROR: bad filter")):
                with self.assertRaisesRegex(dr.Refusal, "tasklist exited 1: ERROR: bad filter"):
                    CLAUDE_SESSIONS(10)


class TheNews(Workspace):
    def setUp(self):
        super().setUp()
        self.start()
        for number in (1, 2, 3):
            self.issue(BACKEND, number)
        self.issue(ADMIN, 1)
        cb.survey(self.run_dir)

    def news(self):
        code, said = self.main("news", "--run", self.run_name)
        self.assertEqual(0, code, said)
        return said.splitlines()

    def test_what_changed_between_two_reads_is_told_once(self):
        self.issue(BACKEND, 4, title="New one")
        self.issue(BACKEND, 2, "question")
        self.issue(BACKEND, 3, is_open=False)
        self.issue(ADMIN, 1, is_open=False, updated="2026-12-02T00:00:00Z")
        self.issue(ADMIN, 1, updated="2026-12-03T00:00:00Z")
        cb.survey(self.run_dir, told=False)
        self.assertEqual(
            [
                f"changed {BACKEND}#2 owner (was ready) Title",
                f"new {BACKEND}#4 ready New one",
                f"closed {BACKEND}#3 closed (was ready) Title"],
            self.news())
        self.assertEqual(["none"], self.news())
        # What the session's own survey prints is told by its lines.
        self.issue(BACKEND, 5)
        cb.survey(self.run_dir)
        self.assertEqual(["none"], self.news())

    def test_a_running_nights_repository_wakes_nobody_but_for_an_issue_newly_waiting_on_the_owner(self):
        self.planned(step("s1"))
        self.wake()
        for number, labels in ((4, ()), (5, ("question",)), (6, ("paused",))):
            self.issue(BACKEND, number, *labels)
        self.issue(BACKEND, 1, is_open=False)
        self.issue(BACKEND, 2, "question")
        self.issue(BACKEND, 3, "paused")
        cb.survey(self.run_dir, told=False)
        # A row the night moved to the owner is a give-back the session may answer while the night runs;
        # one it paused, closed or filed ready is the night's own.
        self.assertEqual(
            [
                f"changed {BACKEND}#2 owner (was ready; s1 runs there) Title",
                f"new {BACKEND}#5 owner (s1 runs there) Title",
                f"new {BACKEND}#6 paused (s1 runs there) Title"],
            self.news())

    def test_an_issue_opened_and_closed_between_two_reads_wakes_nobody_and_is_reported(self):
        self.issue(BACKEND, 4, is_open=False)
        self.issue(BACKEND, 5)
        cb.survey(self.run_dir, told=False)
        self.assertEqual([f"new {BACKEND}#5 ready Title"], self.news())
        code, path = self.main("report", "--run", self.run_name)
        text = Path(path).read_text(encoding="utf-8")
        self.assertIn("## Appeared during the run", text)
        self.assertRegex(text, rf"- {BACKEND}#4, first read \S+: closed\n")
        self.assertRegex(text, rf"- {BACKEND}#5, first read \S+: open, ready\n")

    def test_a_red_main_filed_or_reopened_beside_a_running_night_is_news_and_another_title_is_not(self):
        self.planned(step("s1"))
        self.wake()
        self.issue(BACKEND, 4, title="main is red: ci")
        self.issue(BACKEND, 5, title="main is redder")
        self.issue(BACKEND, 6, title="main is red: ci", owned=False)
        cb.survey(self.run_dir, told=False)
        told = [f"new {BACKEND}#4 ready (s1 runs there) main is red: ci"]
        # The stranger's is asked about as any of theirs is, with no word of its title.
        self.assertEqual(told, [line for line in self.news() if "#6" not in line])
        self.assertEqual({f"{BACKEND}#4"}, set(cb.load(self.run_dir, "red.json")))
        self.issue(BACKEND, 4, title="main is red: ci", is_open=False, updated="2026-12-02T00:00:00Z")
        cb.survey(self.run_dir, told=False)
        self.assertEqual((["none"], {}), (self.news(), cb.load(self.run_dir, "red.json")))
        self.issue(BACKEND, 4, title="main is red: ci", updated="2026-12-03T00:00:00Z")
        cb.survey(self.run_dir, told=False)
        self.assertEqual([f"changed {BACKEND}#4 ready (was closed; s1 runs there) main is red: ci"], self.news())
        self.assertEqual("2026-12-03T00:00:00Z", cb.load(self.run_dir, "red.json")[f"{BACKEND}#4"]["since"])

    def test_wake_says_how_many_ready_issues_a_red_main_holds_until_it_is_closed(self):
        self.issue(BACKEND, 3, "question")
        self.issue(BACKEND, 4, title="main is red", updated="2026-12-02T10:00:00Z")
        cb.survey(self.run_dir, told=False)
        since = cb.moment("2026-12-02T10:00:00Z").isoformat(timespec="minutes")
        line = f"red {BACKEND}#4: 2 ready issues wait on it, since {since}"
        self.assertEqual([[line], [line]], [[said for said in self.wake() if said.startswith("red ")] for _ in "ab"])
        self.issue(BACKEND, 4, title="main is red", is_open=False)
        cb.survey(self.run_dir, told=False)
        self.assertFalse([said for said in self.wake() if said.startswith("red ")])

    def test_a_red_main_still_open_is_told_again_at_twenty_minutes_and_then_hourly(self):
        filed = cb.now()
        self.issue(BACKEND, 4, title="main is red: ci", updated=filed.isoformat())
        cb.survey(self.run_dir, told=False)

        def told(minutes):
            with mock.patch.object(cb, "now", lambda: filed + timedelta(minutes=minutes)):
                return bool(cb.red_due(self.run_dir))
        self.assertEqual(
            [19, False, 20, True, 21, False, 79, False, 80, True, 139, False, 140, True],
            [each for at in (19, 20, 21, 79, 80, 139, 140) for each in (at, told(at))])
        # What a stopped listener missed is told once.
        self.assertEqual([True, False], [told(500), told(501)])
        self.put(self.run_dir / "stop", "x")
        self.assertFalse(told(900))

    def test_a_red_main_no_line_named_is_told_at_the_next_look(self):
        # The first read of a repository is news of nothing, so a `main` red before it would be told only on the hour.
        self.issue(BACKEND, 4, title="main is red: ci")
        (self.run_dir / "survey.json").unlink()
        cb.survey(self.run_dir, told=False)
        self.assertEqual(["none"], self.news())
        self.assertIn(f"red {BACKEND}#4: 3 ready issues", cb.red_due(self.run_dir))
        self.assertIsNone(cb.red_due(self.run_dir))

    def test_what_wake_printed_of_a_red_main_does_not_end_the_listener_after_it(self):
        self.issue(BACKEND, 4, title="main is red: ci")
        (self.run_dir / "survey.json").unlink()
        cb.survey(self.run_dir, told=False)
        self.assertTrue([said for said in self.wake() if said.startswith("red ")])
        self.assertIsNone(cb.red_due(self.run_dir))

    RED_RUN = {"workflow_id": 5, "event": "push", "run_number": 10}

    def github(
        self,
        step="Test",
        conclusion="failure",
        ended=None,
        newest="success",
        number=11,
        body=None,
        more=(),
        later=()
    ):
        """GitHub's answers of a red run 77, whose one job of the first page ended at `step`, and of the newest run beside
        it."""
        api = f"repos/o/{BACKEND}"
        body = f"Red: https://github.com/o/{BACKEND}/actions/runs/77" if body is None else body
        answers = {
            f"{api}/issues/4": {"body": body},
            f"{api}/actions/runs/77": self.RED_RUN,
            f"{api}/actions/workflows/5/runs?branch=main&event=push&status=completed&per_page=1":
                {"workflow_runs": [{"conclusion": newest, "run_number": number, "html_url": "https://run/11"}]},
            f"{api}/actions/runs/77/jobs?filter=all&per_page=100&page=1":
                {
                    "total_count": 3 + len(later),
                    "jobs": [
                        {
                            "conclusion": ended or conclusion,
                            "steps": [
                                {"name": "Set up job", "conclusion": "success"},
                                {"name": step, "conclusion": conclusion},
                                *more]},
                        {"conclusion": "cancelled", "steps": None},
                        {"conclusion": "success", "steps": [{"name": "Test", "conclusion": "failure"}]}]},
            f"{api}/actions/runs/77/jobs?filter=all&per_page=100&page=2":
                {"total_count": 3 + len(later), "jobs": list(later)}}
        return mock.patch.object(cb, "_github", answers.__getitem__)

    def test_a_check_that_failed_and_a_newer_green_run_ask_the_owner_at_once(self):
        self.planned(step("s1"))
        self.wake()
        self.issue(BACKEND, 4, title="main is red: ci")
        cb.survey(self.run_dir, told=False)
        self.news()
        with self.github():
            cb.survey(self.run_dir, told=False)
        self.assertEqual([f"changed {BACKEND}#4 owner (was ready; s1 runs there) main is red: ci"], self.news())
        said = self.wake()
        self.assertIn(f"unasked {BACKEND}#4", said)
        self.assertTrue(next(line for line in said if line.startswith("red ")).endswith(
            "; green again, so its close is a person's"))
        why = next(i["why"] for i in cb.load(self.run_dir, "survey.json")[BACKEND]["issues"] if i["number"] == 4)
        self.assertIn("https://run/11", why)
        # A read GitHub does not answer leaves it asked, and is no news now or at the next that is answered.
        with mock.patch.object(cb, "_github", side_effect=cb.actions_minutes.Unread("no network")):
            cb.survey(self.run_dir, told=False)
        self.assertEqual("owner", cb.by_key(cb.load(self.run_dir, "survey.json"))[f"{BACKEND}#4"]["class"])
        with self.github():
            cb.survey(self.run_dir, told=False)
        self.assertEqual(["none"], self.news())
        # Red again, it is work again.
        with self.github(newest="failure"):
            cb.survey(self.run_dir, told=False)
        self.assertEqual("ready", cb.by_key(cb.load(self.run_dir, "survey.json"))[f"{BACKEND}#4"]["class"])

    def test_only_a_check_that_failed_and_is_green_since_is_a_persons(self):
        repo = cb.repositories([BACKEND])[0]
        config = json.loads((repo.path / ".harness" / "config.json").read_text(encoding="utf-8"))
        self.put(
            repo.path / ".harness" / "config.json",
            json.dumps({**config, "runner_steps": ["Restore*", "Pull", "*"]}))
        for given, green in (
            ({}, True),
            ({"conclusion": "timed_out"}, True),
            ({"step": "Pull it"}, True),
            ({"step": "Restore packages"}, False),
            ({"step": "Pull"}, False),
            ({"step": "Set up job"}, False),
            ({"conclusion": "cancelled"}, True),
            # A job cancelled in a fetch is the runner's, unless a check of it failed as well.
            ({"step": "Pull", "conclusion": "cancelled"}, False),
            ({"step": "Pull", "more": [{"name": "Test", "conclusion": "cancelled"}]}, False),
            ({"step": "Pull", "more": [{"name": "Test", "conclusion": "failure"}]}, True),
            # A lost runner leaves the step it was at with no conclusion.
            ({"step": "Pull", "conclusion": None, "ended": "failure"}, False),
            ({"step": "Test", "conclusion": None, "ended": "failure"}, True),
            # The jobs of a second page count too.
            (
                {
                    "step": "Pull",
                    "later": [{"conclusion": "failure", "steps": [{"name": "Test", "conclusion": "failure"}]}]},
                True),
            ({"newest": "failure"}, False),
            ({"number": 10}, False),
            ({"body": "no run"}, False),
            ({"body": "https://github.com/o/other/actions/runs/77"}, False)
        ):
            with self.subTest(given), self.github(**given):
                self.assertEqual("https://run/11" if green else "", cb.green_since(repo, 4))
        with mock.patch.object(cb, "_github", side_effect=cb.actions_minutes.Unread("no network")):
            self.assertIsNone(cb.green_since(repo, 4))

    def test_a_red_main_under_repair_or_the_owners_already_is_not_asked_about(self):
        for kind, why, asked in (
            ("ready", "", True),
            ("blocked", "grouped with #2", True),
            ("owner", "", False),
            ("blocked", cb.IN_PROGRESS, False),
            ("paused", "", False)
        ):
            with self.subTest(kind, why=why):
                self.assertEqual(asked, cb.red_unsettled({"title": "main is red", "class": kind, "why": why}))
        self.assertFalse(cb.red_unsettled({"title": "main is red:", "class": "ready", "why": ""}))

    def test_a_read_begun_before_the_one_kept_neither_replaces_it_nor_is_news(self):
        self.issue(BACKEND, 4)
        older = cb.read_each(cb.repositories([BACKEND]), cb.read_repo)
        cb.survey(self.run_dir, [BACKEND])
        with mock.patch.object(cb, "read_each", lambda *_: older):
            cb.survey(self.run_dir, [BACKEND], told=False)
        self.assertEqual(["none"], self.news())
        self.assertGreater(cb.load(self.run_dir, "survey.json")[BACKEND]["read"], older[BACKEND]["read"])

    def test_status_says_whether_a_listener_lives(self):
        self.assertIn("listening: no", self.main("status", "--run", self.run_name)[1].splitlines())
        self.table[77] = 7.0
        cb.save(self.run_dir, "listener.json", {"pid": 77, "started": 7.0, "since": "2026-12-09T10:00:00.000+05:00"})
        self.assertIn(
            "listening: since 2026-12-09T10:00:00.000+05:00",
            self.main("status", "--run", self.run_name)[1].splitlines())
        # A listener on a stopped run would end at once and wake the session, for as long as a night runs on.
        self.table.pop(77)
        self.main("stop", "--run", self.run_name)
        self.assertIn(
            "listening: none, the run is stopped",
            self.main("status", "--run", self.run_name)[1].splitlines())


class ThePrompts(Workspace):
    """What the PermissionRequest hook does beside a prompt that is on the screen, and the log it keeps."""

    def setUp(self):
        super().setUp()
        self.start()
        self.clock = Clock()
        patch = mock.patch.object(cb, "time", self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.transcript = self.put(self.parent / "session.jsonl", "")
        self.calls = 0

    def said(self, kind, content, **fields):
        with self.transcript.open("a", encoding="utf-8") as held:
            held.write(json.dumps({"type": kind, "timestamp": cb.stamp(), "message": {"content": [content]}, **fields}) + "\n")

    def prompted(self, command, tool="Bash", mode="default", during=None, **given):
        """The hook's decision for one prompt. `during` runs at the hook's first wait, as the owner answering does."""
        self.calls += 1
        given = given or {"command": command, "description": "Do it"}
        self.said("assistant", {"type": "tool_use", "id": f"toolu_{self.calls}", "name": tool, "input": given})
        event = {
            "hook_event_name": "PermissionRequest",
            "tool_name": tool,
            "tool_input": given,
            "permission_mode": mode,
            "transcript_path": str(self.transcript)}
        sleep = self.clock.sleep

        def wait(seconds):
            nonlocal during
            sleep(seconds)
            if during:
                during, act = None, during
                act()
        with mock.patch.object(self.clock, "sleep", wait):
            said = cb.permission(json.dumps(event))
        return json.loads(said)["hookSpecificOutput"]["decision"] if said else None

    def ended(self, content, is_error=True, **fields):
        self.said(
            "user",
            {"type": "tool_result", "tool_use_id": f"toolu_{self.calls}", "content": content, "is_error": is_error},
            **fields)

    def kept(self):
        cb.settle_prompts(self.run_dir)
        return [json.loads(line) for line in (self.run_dir / cb.PROMPTS).read_text(encoding="utf-8").splitlines()]

    def test_a_prompt_that_is_no_approval_ends_by_itself_after_its_limit(self):
        decision = self.prompted("curl https://example.com")
        self.assertEqual("deny", decision["behavior"])
        self.assertEqual(cb.PROMPT_LIMIT, sum(self.clock.slept))
        for part in (
            "within 10 minutes",
            "Bash `curl https://example.com`",
            "Go on with other work",
            "a form that needs no approval",
            "no leave to reach the same end another way"
        ):
            self.assertIn(part, decision["message"])
        self.ended(decision["message"], toolDenialKind="permission-rule")
        (record,) = self.kept()
        self.assertEqual("denied, nobody answered", record["how"])
        self.assertIsNotNone(record["ended"])

    def test_an_approval_never_ends_by_itself(self):
        for line in (
            f"{HELPER} approve-merge Q1 --run r",
            f"{HELPER} apply Q1 --run r",
            f"{HELPER} automerge on --by telegram --run r"
        ):
            with self.subTest(line=line):
                self.assertIsNone(self.prompted(line))
        self.assertEqual([], self.clock.slept)
        self.assertEqual(["an approval"] * 3, [each["cause"] for each in self.kept()])
        # Nor where nothing can be kept of it.
        (self.root / "artifacts" / "conduct" / "open").unlink()
        self.assertIsNone(self.prompted(f"{HELPER} approve-merge Q1 --run r"))

    def test_the_owners_answer_is_kept_and_ends_the_wait(self):
        self.assertIsNone(self.prompted("a", during=lambda: self.ended("done", is_error=False)))
        self.assertIsNone(self.prompted(
            "b",
            during=lambda: self.ended("The user doesn't want to proceed", toolDenialKind="user-rejected")))
        self.assertEqual([cb.PROMPT_POLL] * 2, self.clock.slept)
        self.assertEqual(["allowed", "denied by the owner"], [each["how"] for each in self.kept()])

    def test_the_hook_never_allows(self):
        for command in ("ls", f"{HELPER} status --run r", "", "x" * 5000):
            self.assertIn((self.prompted(command) or {}).get("behavior"), ("deny", None))
        for event in ("{", "[]", "null", '{"tool_input": 3}', "{}"):
            with self.subTest(event=event):
                self.assertEqual("deny", json.loads(cb.permission(event))["hookSpecificOutput"]["decision"]["behavior"])

    def test_a_prompt_ends_though_its_record_cannot_be_kept(self):
        (self.run_dir / cb.PROMPTS).write_text("{", encoding="utf-8")
        self.assertEqual("deny", self.prompted("curl x")["behavior"])
        self.transcript.unlink()
        (self.run_dir / cb.PROMPTS).unlink()
        now = cb.now()
        self.enterContext(mock.patch.object(cb, "now", lambda: now))
        event = {"tool_name": "Bash", "tool_input": {"command": "curl x"}, "transcript_path": str(self.transcript)}
        self.assertIn('"deny"', cb.permission(json.dumps(event)))
        # The owner may have answered it, so neither an end nor a time is claimed.
        (record,) = self.kept()
        self.assertEqual(("not known: its call was not found", None), (record["how"], record["stood"]))
        self.assertEqual("prompts today 1 (stood 0 min)", cb.prompts_line(self.run_dir))

    def test_a_line_says_what_put_the_prompt_up(self):
        self.put(
            self.root / ".claude" / "settings.json",
            json.dumps({"permissions": {"ask": ["Bash(bash artifacts/handoff/*)", "Bash(gh release:*)", "WebFetch"]}}))
        for command, tool, mode, cause in (
                ("bash artifacts/handoff/x.sh", "Bash", "auto", "the ask rule Bash(bash artifacts/handoff/*)"),
                ("gh release list", "Bash", "default", "the ask rule Bash(gh release:*)"),
                ("curl x", "Bash", "auto", "auto mode's check"),
                ("curl x", "Bash", "default", "no rule allows it, in the mode default")):
            with self.subTest(command=command, mode=mode):
                self.prompted(command, tool, mode)
                self.assertEqual(cause, self.kept()[-1]["cause"])
        self.prompted(None, "AskUserQuestion", "auto", questions=[])
        self.assertEqual("a question of the session's own", self.kept()[-1]["cause"])
        self.prompted(None, "WebFetch", "auto", url="https://example.com")
        self.assertEqual(
            ("the ask rule WebFetch", "https://example.com"),
            tuple(self.kept()[-1][key] for key in ("cause", "command")))

    def test_a_line_holds_the_first_200_characters_with_secrets_masked(self):
        for command, secret in (
            ("curl -H 'Authorization: Bearer abc.def-123' x", "abc.def-123"),
            ("GH_TOKEN=s3cr3tvalue gh api x", "s3cr3tvalue"),
            ("x --password 's3cr3t value' y", "s3cr3t value"),
            ("curl https://me:s3cr3tvalue@example.com", "s3cr3tvalue"),
            ("echo ghp_abcdefghij0123456789", "ghp_abc"),
            ('curl -d \'{"api_key": "s3cr3tvalue"}\' x', "s3cr3tvalue"),
            ("echo 123456789:AAabcdefghijklmnopqrstuvwxyz0123456", "AAabcdef"),
            # One the cut would leave half of.
            ("y" * 180 + " TOKEN=s3cr3tvalue", "s3cr")
        ):
            with self.subTest(command=command):
                decision = self.prompted(command)
                self.assertNotIn(secret, decision["message"])
                self.assertNotIn(secret, (self.run_dir / cb.PROMPTS).read_text(encoding="utf-8"))
                self.assertIn("***", self.kept()[-1]["command"])
        self.prompted("z" * 5000)
        self.assertEqual(200, len(self.kept()[-1]["command"]))

    def test_status_counts_the_days_prompts_and_the_minutes_they_stood(self):
        def line():
            return re.search(r"prompts today \d+ \(.*?\)", self.main("status", "--run", self.run_name)[1])[0]
        self.assertEqual("prompts today 0 (stood 0 min)", line())
        self.ended(self.prompted("a")["message"], toolDenialKind="permission-rule")
        self.prompted(f"{HELPER} apply Q1 --run r")
        early, approval = self.kept()
        ago = lambda minutes: (cb.now() - timedelta(minutes=minutes)).isoformat()  # noqa: E731
        with mock.patch.object(cb, "now", lambda now=cb.now().replace(hour=12): now):
            # The approval still stands, so it counts to now; a prompt of another day does not.
            cb._save_prompts(
                self.run_dir,
                [{**early, "at": ago(2000)}, {**early, "at": ago(60), "stood": 600}, {**approval, "at": ago(20)}])
            self.assertEqual("prompts today 2 (stood 30 min, 1 ended unanswered)", line())
            # A session that went away with its prompt up no longer waits.
            self.table.clear()
            self.assertEqual("prompts today 2 (stood 10 min, 1 ended unanswered)", line())


class TheCommand(unittest.TestCase):
    """/conduct starts sessions only through its helper, and writes to no issue but through it."""

    def frontmatter(self, key):
        return frontmatter_list((COMMANDS / "conduct.md").read_text(encoding="utf-8"), key)

    def test_the_grants_are_the_helpers_the_runs_files_and_the_channel(self):
        board = [name for name in cb._parser()._subparsers._group_actions[0].choices if name not in (
            *cb.APPROVALS,
            *cb.HOOKS)]
        self.assertEqual(
            {
                "Read",
                "Grep",
                "Glob",
                "Edit(artifacts/conduct/**)",
                "Edit(./artifacts/conduct/**)",
                *(f"Bash(py -3.14 .claude/scripts/conduct_board.py {name}:*)" for name in board),
                "Bash(py -3.14 .claude/scripts/conduct_run.py:*)",
                "Bash(py -3.14 .claude/scripts/conduct_checks.py read:*)",
                "Bash(py -3.14 .claude/scripts/conduct_checks.py rerun:*)",
                "Bash(bash .claude/scripts/system-sleep.sh)",
                "mcp__plugin_telegram_telegram__reply",
                "mcp__plugin_telegram_telegram__edit_message"},
            set(self.frontmatter("allowed-tools")))

    def test_an_approval_is_put_to_the_owner_by_claude_code_itself(self):
        front = (COMMANDS / "conduct.md").read_text(encoding="utf-8").split("\n---\n", 1)[0]
        self.assertTrue(
            front.endswith("""
hooks:
  PreToolUse:
    - matcher: "Bash|PowerShell"
      hooks:
        - type: command
          command: py -3.14 "${CLAUDE_PROJECT_DIR}/.claude/scripts/conduct_board.py" prompt
  PermissionRequest:
    - hooks:
        - type: command
          command: py -3.14 "${CLAUDE_PROJECT_DIR}/.claude/scripts/conduct_board.py" permission
          timeout: 900"""),
            front[-600:])
        # Claude Code ends a hook at its `timeout`, 600 s where none is given, and drops its answer.
        self.assertGreater(900, cb.PROMPT_LIMIT + 60)

        def decided(line, event=None):
            event = event or json.dumps({
                "tool_name": "Bash",
                "tool_input": {"command": line, "description": "Apply it"}})
            done = subprocess.run(
                [sys.executable, str(SCRIPTS / "conduct_board.py"), "prompt"],
                input=event.encode(),
                capture_output=True,
                timeout=60)
            self.assertEqual((0, b""), (done.returncode, done.stderr))
            return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] if done.stdout.strip() else None
        script = "py -3.14 .claude/scripts/conduct_board.py"
        for name in cb.APPROVALS:
            for line in (
                f"{script} {name} Q1 --run r",
                f"cd x && {script}  {name} Q1",
                f'py -3.14 "{script[9:]}" {name}',
                f"{script} \\\n  {name} Q1",
                f"{script}\t{name} Q1",
                f's={script[9:]}; py -3.14 "$s" {name} Q1'
            ):
                with self.subTest(line=line):
                    self.assertEqual("deny", decided(line))
        for line in (
            f"{script} wake --run r",
            f"{script} question add --kind script --run r",
            "git status",
            f"{script} status --run r | grep -vE 'x|automerge changed|y'"
        ):
            with self.subTest(line=line):
                self.assertIsNone(decided(line))
        for event in ("{", "[]", '{"tool_input": {}}'):
            with self.subTest(event=event):
                self.assertEqual("deny", decided("", event))

    def decided(self, line, tool="Bash"):
        said = cb.prompt(json.dumps({"tool_name": tool, "tool_input": {"command": line}}))
        return json.loads(said)["hookSpecificOutput"]["permissionDecision"] if said else None

    def test_the_hook_refuses_an_approval_that_is_no_plain_call_of_the_open_run(self):
        path = ".claude/scripts/conduct_board.py"
        script = f"py -3.14 {path}"
        for name in cb.APPROVALS:
            half = len(name) // 2
            for line in (
                    f"{script} {name} Q1 --run r",
                    f"{script} status --run r && {script} {name} Q1 --run r",
                    f"{script} status --run r; {script} {name} Q1 --run r | tail -1",
                    f"{script} status --run r | grep automerge\n{script} {name} Q1",
                    f"cd /c/dev/x && {script} {name} Q1",
                    f"PYTHONUTF8=1 {script} {name} Q1",
                    f"R=r; {script} {name} Q1 --run $R",
                    f"bash -c '{script} {name} Q1'",
                    f'bash -lc "{script} {name} Q1"',
                    f"bash <<'E'\n{script} {name} Q1\nE",
                    f"bash <<< '{script} {name} Q1'",
                    f"py -3.14 -X utf8 -I {path} {name} Q1",
                    f"{script} --run=r {name} Q1",
                    f'py -3.14 "{path}" {name} Q1',
                    f"py -3.14 C:/dev/x/{path} {name} Q1",
                    f'py -3.14 "C:\\dev\\x\\conduct_board.py" {name} Q1',
                    f'py -3.14 "$CLAUDE_PROJECT_DIR/{path}" {name} Q1',
                    f"{path} {name} Q1",
                    f"cd .claude/scripts && py -3.14 -m conduct_board {name} Q1",
                    f'{script} "{name}" Q1',
                    f"{script} '{name}' Q1",
                    f'{script} {name[:half]}""{name[half:]} Q1',
                    f"{script} '{name[:half]}'{name[half:]} Q1",
                    f"{script} \\{name} Q1",
                    f"if true; then {script} {name} Q1; fi",
                    f"for q in Q1 Q2; do {script} {name} $q; done",
                    f"({script} {name} Q1)",
                    f'echo "$({script} {name} Q1)"',
                    f"echo `{script} {name} Q1`",
                    f"cat <<E\n$({script} {name} Q1)\nE",
                    f"cat <({script} {name} Q1)",
                    f"f() {{ {script} {name} Q1; }}; f"):
                with self.subTest(line=line):
                    self.assertEqual("deny", self.decided(line))

    def test_the_hook_refuses_where_it_cannot_tell_what_runs(self):
        path = ".claude/scripts/conduct_board.py"
        script = f"py -3.14 {path}"
        for line in (
            # What bash reads otherwise than this reader, or not at all.
            f"{script} status 'unclosed",
            f'{script} status "$(',
            f"cat <<E\n{script} status",
            f"{script} status )",
            f"case x in x) {script} status;; esac",
            # The subcommand, the script or the whole command in an expansion.
            f"c=apply; {script} $c Q1",
            f'{script} "$1" Q1',
            f"{script} $(cat c.txt) Q1",
            f"{script} `cat c.txt`",
            f"{script} ${{c:-status}}",
            f"{script} $'apply' Q1",
            f"{script} {{apply,Q1}}",
            f"{script} appl?",
            f's={path}; py -3.14 "$s" apply Q1',
            f'c="{script} apply"; $c Q1',
            f'f() {{ {script} "$@"; }}; f apply Q1',
            f"set -- {script} apply Q1; \"$@\"",
            # A command built for another reader.
            f"eval '{script} apply Q1'",
            f'x="{script} apply"; eval "$x"',
            f'bash -c "$x"; {script} status',
            f"echo '{script} apply Q1' | bash",
            f"echo '{script} apply Q1' | ssh host",
            f"printf %s '{script} apply' | sh -s",
            f"bash -c '{script} $0' apply",
            f"alias a='{script}'; a apply Q1",
            f"cat > x.sh <<'E'\n{script} apply Q1\nE\nbash x.sh",
            f"echo '{script} apply' > x.sh; . ./x.sh",
            f"echo '{script} apply' | tee x.sh; chmod +x x.sh; ./x.sh",
            f"echo '{script} apply' > x.sh; timeout 60 bash x.sh",
            f"echo '{script} apply' > x.sh; cp x.sh y.sh; bash y.sh",
            # A launcher named by its path, and a shell fed its script by name.
            f"/usr/bin/env bash <<'E'\n{script} apply Q1\nE",
            f"echo '{script} apply Q1' | /usr/bin/env bash",
            f"/usr/bin/env bash -c '{script} $c Q1'",
            f"/usr/bin/timeout 60 {script} $c",
            f"echo '{script} apply' > x.sh; /usr/bin/timeout 60 bash x.sh",
            f"source /dev/stdin <<'E'\n{script} apply Q1\nE",
            f"echo '{script} apply Q1' | bash /dev/stdin",
            f"PAGER='{script} apply Q1' git log",
            f"export PAGER='{script} apply Q1'; git log",
            # The script run through another program.
            f"timeout 60 {script} apply Q1",
            f"env A=1 {script} automerge on",
            f"nohup {script} approve-merge Q1 &",
            f"echo apply Q1 | xargs {script}",
            f"find . -maxdepth 0 -exec {script} apply Q1 \\;",
            f"pwsh -c '{script} apply Q1'",
            f"pwsh -c '{script} $c Q1'",
            f"cmd /c {script} apply Q1",
            f"trap '{script} apply Q1' EXIT",
            f"py -3.14 -m pdb {path} apply Q1",
            "py -3.14 -c 'import conduct_board; conduct_board.approve_merge(d, q)'",
            "py -3.14 - <<'E'\nimport conduct_board\nconduct_board.apply(d, 'Q1')\nE",
            f"cat x.py | py -3.14 -; {script} status",
            # A subcommand the helper does not have, so one this reader does not know.
            f"{script} Apply Q1",
            script,
            # The autofile setting hidden, beside a filing the hook lets pass.
            f"{script} file-issue b --from x.md --run r; s=autofile; {script} $s on --by terminal --run r",
            f"{script} file-issue b --from x.md --run r && bash -c '{script} auto\"\"file on --run r'",
            f"echo '{script} autofile on --by terminal' > x.sh; {script} file-issue b --run r; bash x.sh",
            f"for c in autofile file-issue; do {script} $c on --run r; done"
        ):
            with self.subTest(line=line):
                self.assertEqual("deny", self.decided(line))

    def test_the_hook_is_silent_where_the_word_is_another_commands(self):
        path = ".claude/scripts/conduct_board.py"
        script = f"py -3.14 {path}"
        for line in (
            f"{script} status --run 20261208-202554 | grep -vE '^listening|automerge changed|^repo'",
            f"{script} question add --run r --from artifacts/conduct/r/ask.txt --kind merge --issue b#7 --pr 5; "
            f"sed -n '/def .*automerge/,/^def /p' {path}",
            f"{script} file-issue {BACKEND} --from artifacts/conduct/r/issue.md --kind bug --severity low "
            "--area code --route hand --run r",
            f"{script} status --run r | grep autofile",
            f"grep -n automerge {path}",
            f"git grep -n 'apply' -- {path}",
            f"cat {path} | grep -c apply",
            f"{script} status --run r # then apply Q1",
            f"{script} status --run r && echo 'apply Q1 next'",
            f"{script} status --run r 2>&1 | tee artifacts/apply.txt",
            f"{script} wake --run \"$R\" > out.txt",
            f"{script} question answer Q1 --run r --from artifacts/apply/answer.txt",
            f"cat > ask.txt <<'E'\nOn yes, conduct_board.py apply Q1 runs it; it's public.\nE\n"
            f"{script} question add --run r --from ask.txt --kind script",
            f"printf '%s' 'conduct_board.py apply' > ask.txt && {script} question add --from ask.txt --run r",
            f"for r in a b; do {script} survey --repos $r --run r; done",
            f"bash -c '{script} status --run r'",
            f'n=$(({script.count("p")} + 1)); {script} status --run r',
            f"{script} --help",
            f"py -3.14 .claude/scripts/conduct_run.py run s1 --run $R; {script} status --run $R",
            f"bash .claude/scripts/gh-issue-hand.sh bug low harness <<'E'\nconduct_board.py apply fails\nE",
            f"/usr/bin/grep -n automerge {path}",
            f"{script} status --run r | awk '{{print $1}}' | sort -u",
            "py -3.14 -m unittest test_conduct_approvals.TheAutomerge"
        ):
            with self.subTest(line=line):
                self.assertIsNone(self.decided(line))

    def test_the_hook_reads_a_single_quoted_argument_as_data(self):
        path = ".claude/scripts/conduct_board.py"
        status = f"py -3.14 {path} status --run r"
        for line in (
            # The program is no shell, and nothing on the line gives the text a call to run.
            f"pwsh -Command '$e=$null; \"errors: $($e.Count)\"'; {status}",
            f"pwsh -NoProfile -Command 'Get-Date `\n $(Get-Date)'; {status}",
            f"{status}; pwsh -c '$(Get-Date)'",
            f"n=$(pwsh -c '$e.Count'); {status}",
            f"R=r; pwsh -c '$R'; {status}",
            f"cmd /c 'echo %TIME%'; {status}",
            f"for r in a b; do pwsh -c '$r'; done; {status}",
            f"node -e 'console.log(`${{1}}`)'; {status}",
            f"pwsh -c \\$e; {status}",
            f"pwsh -c '$e' | grep -c x; {status} | grep 'automerge changed'"
        ):
            with self.subTest(line=line):
                self.assertIsNone(self.decided(line))

    def test_the_hook_refuses_where_a_quoted_argument_may_run_the_helper(self):
        path = ".claude/scripts/conduct_board.py"
        status = f"py -3.14 {path} status --run r"
        for line in (
            # Bash expands it, whatever quote stands beside it.
            f'pwsh -c "$(cat c.txt)"; {status}',
            f"pwsh -c $(cat c.txt); {status}",
            f"pwsh -c $c; {status}",
            f"pwsh -c \"it's $(cat c.txt) it's\"; {status}",
            f"pwsh -c 'a'\"$c\"'b'; {status}",
            f"pwsh -c \\'$c\\'; {status}",
            f"pwsh -c - <<E\n'$(cat c.txt)'\nE\n{status}",
            f"cat <<E\n'$(py -3.14 {path} apply Q1)'\nE",
            f"echo \"'$(py -3.14 {path} apply Q1)'\"",
            f"cat <<E\nit's\nE\npwsh -c \"$c\"; {status}; echo 'x'",
            # The text is a program's to run, and it names the helper or an approval.
            f"pwsh -c 'py -3.14 {path} $a Q1'",
            f"pwsh -c 'py -3.14 {path} apply $q'",
            f"pwsh -c 'py -3.14 $env:S apply Q1'; {status}",
            f"node -e 'run(`{path} ${{a}}`)'",
            f"perl -e 'system(\"py -3.14 {path} $a\")'",
            # A shell runs it, under a launcher or behind a program that hands its text to one.
            f"bash -c '$(cat c.txt)'; {status}",
            f"timeout 60 bash -c '$(cat c.txt)'; {status}",
            f"/usr/bin/env sh -c '$(cat c.txt)'; {status}",
            f"trap '$(cat c.txt)' EXIT; {status}",
            f"command eval '$(cat c.txt)'; {status}",
            f"ssh host '$(cat c.txt)'; {status}",
            f"fish -c '$(cat c.txt)'; {status}",
            f"sudo -s '$(cat c.txt)'; {status}",
            f"git submodule foreach '$(cat c.txt)'; {status}",
            f"awk '{{system($0)}}' c.txt; {status}",
            f"find . -exec sh -c '$(cat c.txt)' \\;; {status}",
            # It is fed rather than an argument.
            f"pwsh -c - <<'E'\n$(Get-Content c.txt)\nE\n{status}",
            # It reads a variable the line sets to the helper, an approval or what the hook cannot see.
            f"export S={path} A=apply; pwsh -c 'py -3.14 $env:S $env:A Q1'",
            f"export S={path} A=apply; bash -c \"pwsh -c 'py -3.14 \\$env:S \\$env:A Q1'\"",
            f"f() {{ pwsh -c '& $env:c'; }}; export C=$(cat c.txt); f; {status}",
            f"c=$(cat c.txt) pwsh -c '& $env:c'; {status}",
            f"read -r c < c.txt; export c; pwsh -c '& $env:c'; {status}",
            f": \"${{S:={path}}}\" ${{A=apply}}; export S A; pwsh -c 'py $env:S $env:A Q1'",
            f": ${{C:=$(cat c.txt)}}; export C; pwsh -c '& $env:C'; {status}",
            f"r=C; : ${{!r:=$(cat c.txt)}}; export C; pwsh -c '& $env:C'; {status}",
            f"read -r; export REPLY; pwsh -c '& $env:REPLY'; {status}",
            f"for c in $(cat c.txt); do export c; pwsh -c '& $env:c'; done; {status}",
            f"printf -v c %s {path}; export c; pwsh -c 'py $env:c $args' Q1",
            f"cmd /c '%c%'; c=$(cat c.txt); {status}",
            # It runs a file the line wrote.
            f"echo 'py -3.14 {path} apply Q1' > x.ps1; pwsh -c '& ./x.ps1 $q'",
            f"echo 'py -3.14 {path} apply Q1' > x.ps1; F=./x.ps1 pwsh -c '& $env:F'",
            f"export F=x.ps1; echo 'py -3.14 {path} apply Q1' > \"$F\"; pwsh -c '& $env:F'",
            f"echo 'py -3.14 {path} apply Q1' > x.ps1; bash -c \"F=./x.ps1 pwsh -c '& \\$env:F'\""
        ):
            with self.subTest(line=line):
                self.assertEqual("deny", self.decided(line))

    def test_the_hook_reads_a_variable_the_line_set_to_plain_text(self):
        script = "py -3.14 .claude/scripts/conduct_board.py"
        status = f"{script} status --run r"
        read = "py -3.14 -c \"import json; print(json.load(open('$D/plan.json')))\""
        for line in (
            f"D=artifacts/conduct/r\n{status}\n{read}",
            f"D=artifacts/conduct/r; {status}; {read.replace('$D', '${D}')}",
            f"D='artifacts/con duct/r' && {status} && {read}",
            f"{status} | tail -1\nD=x E=$(date)\n{read}",
            f"D=x; ({read}); {status}",
            f"D=x; for q in a b; do {read}; done; {status}",
            f"D=x; pwsh -c - <<E\n$D\nE\n{status}",
            f"D=x; echo \"`py -3.14 -c \"$D\"`\"; {status}",
            f"D=x; timeout 60 {script} status --run $D",
            f"D=x; bash $D/y.sh; {status}",
            f"s=.claude/scripts/conduct_board.py; py -3.14 $s status --run r",
            f"c=status; {script} $c --run r"
        ):
            with self.subTest(line=line):
                self.assertIsNone(self.decided(line))

    def test_the_hook_refuses_where_a_variable_holds_an_approval_or_may_have_changed(self):
        path = ".claude/scripts/conduct_board.py"
        script = f"py -3.14 {path}"
        status = f"{script} status --run r"
        read = "py -3.14 -c \"print('$D')\""
        for name in cb.APPROVALS:
            for line in (
                f"c={name}; {script} $c Q1",
                f"c={name}\n{script} \"${{c}}\" Q1",
                f"s={path}; py -3.14 $s {name} Q1",
                f"a={name[:3]}; b={name[3:]}; {script} $a$b Q1",
                f"c={name}; timeout 60 {script} $c Q1",
                f"c='{name} Q1'; bash -c \"{script} $c\"",
                f"a={name[:3]}; b={name[3:]}; F=x.sh; echo \"{script} $a$b Q1\" > $F; bash $F"
            ):
                with self.subTest(line=line):
                    self.assertEqual("deny", self.decided(line))
        for line in (
            # Set twice, or from what bash works out.
            f"D=x; D=y; {status}; {read}",
            f"D=x; D+=y; {status}; {read}",
            f"D=$(cat d.txt); {status}; {read}",
            f"D=`cat d.txt`; {status}; {read}",
            f"D=$HOME; {status}; {read}",
            f"D=~/x; {status}; {read}",
            f"D=(x y); {status}; {read}",
            f"D=; {status}; {read}",
            # Never set, set for one command, or set after its use.
            f"{status}; {read}",
            f"D=x {status}; {read}",
            f"{status}; {read}; D=x",
            f"'D=x'; {status}; {read}",
            f"pwsh -c - <<E; D=x\n$D\nE\n{status}",
            # Set where bash may not come, or in a shell of its own.
            f"cd x && D=x; {status}; {read}",
            f"cd x ||\nD=x\n{status}; {read}",
            f"(D=x); {status}; {read}",
            f"if cd x; then D=x; fi; {status}; {read}",
            f"f() {{ D=x; }}; {status}; {read}",
            f"function f {{\nD=x\n}}; {status}; {read}",
            f"D=x | cat; {status}; {read}",
            f"echo x | D=x; {status}; {read}",
            f"D=x & {status}; {read}",
            f"D=x && cd y & {status}; {read}",
            f"{{ cd y; D=x; }} | cat; {status}; {read}",
            # Changed by another command, one it does not name among them.
            f"D=x; read -r D < d.txt; {status}; {read}",
            f"D=x; for D in $(cat d.txt); do {read}; done; {status}",
            f"D=x; printf -v D %s \"$(cat d.txt)\"; {status}; {read}",
            f"D=x; printf -vD y; {status}; {read}",
            f"D=x; read -raD < d.txt; {status}; {read}",
            f"D=x; unset D; {status}; {read}",
            f"D=x; eval \"$(cat d.txt)\"; {status}; {read}",
            f"D=x; . d.sh; {status}; {read}",
            f"D=x; source d.sh; {status}; {read}",
            f"D=x; if . d.sh; then {read}; fi; {status}",
            f"c=status; time -p . d.sh; {script} $c Q1",
            f"D=x; export $(cat d.env); {status}; {read}",
            f"D=x; read -r \"$n\" < d.txt; {status}; {read}",
            f"D=x; printf -v \"$n\" y; {status}; {read}",
            f"D=x; $c; {status}; {read}",
            f"D=x; (( $n = 5 )); {status}; {read}",
            f"D=x; n=$((D=5)); {status}; {read}",
            f"D=x; : ${{D:=y}}; {status}; {read}",
            f"D=x; declare -n n=D; n=y; {status}; {read}",
            f"PWD=x; cd y; {status}; {read.replace('$D', '$PWD')}",
            # Changed under a name put together from variables the line shows.
            f"foo=status; a=fo; read -r ${{a}}o < c.txt; {script} $foo Q1",
            f"foo=x; a=fo; export ${{a}}o=y; {status}; pwsh -c $foo",
            f"foo=x; a=fo; declare \"${{a}}o=y\"; {status}; pwsh -c $foo",
            f"foo=x; a=fo; printf -v ${{a}}o y; {status}; pwsh -c $foo",
            # No assignment, since an expansion makes the word look like one.
            f"a=fo; ${{a}}o=status; {script} $foo Q1 # foo=",
            f"a=fo; ${{a}}o=x; {status}; pwsh -c $foo # foo=1",
            # Braces round a variable make several words of one.
            f"s={path}; py -3.14 {{$s,apply}} Q1",
            f"s={path}; py -3.14 {{${{s}},apply}} Q1",
            f"py -3.14 {{'{path}',apply}} Q1",
            f"py -3.14 {{\"{path}\",apply}} Q1",
            # More than one word, or none that can be told, once bash splits it.
            f"D='x y'; pwsh -c $D; {status}",
            f"D='*'; pwsh -c $D; {status}",
            f"IFS=x; D=axb; pwsh -c $D; {status}"
        ):
            with self.subTest(line=line):
                self.assertEqual("deny", self.decided(line))

    def test_the_hook_reads_powershell_by_its_words_alone(self):
        script = "py -3.14 .claude/scripts/conduct_board.py"
        self.assertIsNone(self.decided(f"{script} status --run r", "PowerShell"))
        self.assertIsNone(self.decided("Get-ChildItem", "PowerShell"))
        for line in (
            f"{script} apply Q1",
            f"$c = 'apply'; {script} $c",
            f'{script} "approve-merge" Q1',
            f"{script} status; {script} $c Q1",
            f"{script} status | Select-String automerge"
        ):
            with self.subTest(line=line):
                self.assertEqual("deny", self.decided(line, "PowerShell"))

    def test_the_denies_refuse_a_session_an_agent_profile_and_an_issue_filed_by_hand(self):
        denied = self.frontmatter("disallowed-tools")
        self.assertEqual([], sorted(name for name in profiles() if f"Agent({name})" not in denied))
        for command in (
            "claude -p",
            *(f"bash .claude/scripts/gh-issue-{name}.sh bug low code"
              for name in ("create", "sweep", "mutation", "hand"))
        ):
            with self.subTest(command=command):
                self.assertTrue(any(bash_deny_matches(rule, command) for rule in denied))
        for helper in ("conduct_board.py wake", "conduct_run.py run s1"):
            with self.subTest(helper=helper):
                self.assertFalse(any(bash_deny_matches(rule, f"py -3.14 .claude/scripts/{helper}") for rule in denied))


if __name__ == "__main__":
    unittest.main()
