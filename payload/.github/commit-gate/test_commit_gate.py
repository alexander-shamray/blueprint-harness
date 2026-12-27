#!/usr/bin/env python3
"""Negative cases for the commit gate, each beside a positive control."""

from __future__ import annotations

import itertools
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from commit_gate import check, collect, main, subject_problem


def commit(
    subject: str = "chore(ci): build each commit",
    *,
    parents: int = 1,
    trailers: tuple[tuple[str, str], ...] = (("PR", "#7"),),
    sha: str = "a" * 40,
) -> dict:
    return {
        "sha": sha,
        "parents": ["b" * 40] * parents,
        "subject": subject,
        "trailers": list(trailers),
    }


class Judgement(unittest.TestCase):
    def test_a_well_formed_range_passes(self) -> None:
        self.assertEqual(check(7, [commit(), commit("docs: the form")]), [])

    def test_an_empty_range_is_refused_not_passed(self) -> None:
        self.assertEqual(len(check(7, [])), 1)

    def test_a_merge_commit_fails(self) -> None:
        problems = check(7, [commit(parents=2)])
        self.assertEqual(len(problems), 1)
        self.assertIn("merge commit", problems[0])

    def test_a_missing_trailer_fails(self) -> None:
        problems = check(7, [commit(trailers=())])
        self.assertIn("carries no `PR: #7` trailer", problems[0])

    def test_before_a_pull_request_exists_only_the_trailer_is_not_asked_for(self) -> None:
        self.assertEqual(check(None, [commit(trailers=())]), [])
        self.assertIn("git-reword-pr.sh", check(None, [commit("feat: no scope", trailers=())])[0])
        self.assertIn("merge commit", check(None, [commit(parents=2)])[0])
        self.assertEqual(len(check(None, [])), 1)

    def test_another_pull_requests_trailer_fails(self) -> None:
        problems = check(7, [commit(trailers=(("PR", "#8"),))])
        self.assertIn("not `PR: #7`", problems[0])

    def test_a_wrong_trailer_beside_the_right_one_fails(self) -> None:
        self.assertEqual(len(check(7, [commit(trailers=(("PR", "#7"), ("PR", "#8")))])), 1)

    def test_the_right_trailer_twice_fails(self) -> None:
        # git-revert-pr.sh and git-trailer-pr.sh compare every parsed PR: line, joined, with one, so a doubled
        # trailer is left out of a revert of this pull request; git appends one on its own when another
        # trailer sits between the two.
        problems = check(7, [commit(trailers=(("PR", "#7"), ("Co-Authored-By", "Claude"), ("PR", "#7")))])
        self.assertEqual(len(problems), 1)
        self.assertIn("twice", problems[0])

    def test_a_trailer_of_another_key_is_not_the_trailer(self) -> None:
        self.assertEqual(len(check(7, [commit(trailers=(("Reverts", "#7"),))])), 1)

    def test_a_trailer_prefix_is_not_the_number(self) -> None:
        self.assertEqual(len(check(7, [commit(trailers=(("PR", "#70"),))])), 1)

    def test_the_other_trailers_beside_it_are_welcome(self) -> None:
        trailers = (("Co-Authored-By", "Claude"), ("Claude-Session", "https://x"), ("PR", "#7"))
        self.assertEqual(check(7, [commit(trailers=trailers)]), [])

    def test_every_commit_is_judged_not_the_first(self) -> None:
        problems = check(7, [commit(), commit(trailers=(), sha="c" * 40)])
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("c" * 12))


class Subjects(unittest.TestCase):
    def test_the_types_the_command_lists_pass(self) -> None:
        for subject in (
            "docs: a",
            "docs(harness): a",
            "feat(catalog): a",
            "fix: a",
            "chore: a",
            "refactor: a",
            "test: a",
        ):
            with self.subTest(subject=subject):
                self.assertIsNone(subject_problem(subject))

    def test_feat_without_a_scope_fails(self) -> None:
        self.assertIsNotNone(subject_problem("feat: a"))

    def test_an_unknown_type_fails(self) -> None:
        self.assertIsNotNone(subject_problem("update: a"))

    def test_an_unknown_type_is_told_the_closed_set_and_the_ci_type(self) -> None:
        problem = subject_problem("ci(observability): a") or ""
        self.assertIn("docs, feat(<scope>), fix, chore, refactor or test", problem)
        self.assertIn("chore(ci) or fix(ci), never ci(...)", problem)

    def test_a_subject_with_no_colon_space_fails(self) -> None:
        for subject in ("docs a", "docs:a", "docs: ", ""):
            with self.subTest(subject=subject):
                self.assertIsNotNone(subject_problem(subject))

    def test_each_leftover_is_named(self) -> None:
        for subject in ("fixup! docs: a", "squash! docs: a", "amend! docs: a", "wip", "WIP: a", "wip docs: a"):
            with self.subTest(subject=subject):
                self.assertIn("leftover", subject_problem(subject) or "")

    def test_a_word_that_merely_starts_with_wip_is_not_a_leftover(self) -> None:
        self.assertNotIn("leftover", subject_problem("wipe: a") or "")

    def test_a_git_written_revert_is_judged_by_its_inner_subject(self) -> None:
        self.assertIsNone(subject_problem('Revert "docs: a"'))
        self.assertIsNotNone(subject_problem('Revert "update: a"'))
        self.assertIn("leftover", subject_problem('Revert "wip: a"') or "")

    def test_a_revert_of_a_revert_is_judged_by_its_innermost_subject(self) -> None:
        # git titles a revert of a revert `Reapply "<subject>"`, an older git `Revert "Revert "<subject>""`; either is
        # what git-revert-pr.sh writes when a reverted pull request is landed again.
        for subject in ('Reapply "docs: a"', 'Revert "Revert "docs: a""', 'Revert "Reapply "fix(x): a""',
                        'Reapply "Revert "docs: a""'):
            with self.subTest(subject=subject):
                self.assertIsNone(subject_problem(subject))
        self.assertIsNotNone(subject_problem('Reapply "update: a"'))
        self.assertIsNotNone(subject_problem('Revert "Revert "update: a""'))
        self.assertIn("leftover", subject_problem('Reapply "Revert "wip: a""') or "")


def git(root: Path, *args: str, stdin: str | None = None) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        input=stdin, capture_output=True, text=True, encoding="utf-8", check=True,
    )
    return done.stdout.strip()


class Reading(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "chore: base")
        self.base = git(self.root, "rev-parse", "HEAD")
        self.addCleanup(self._dir.cleanup)

    def land(self, message: str) -> None:
        git(self.root, "commit", "-q", "--allow-empty", "-F", "-", stdin=message)

    def read(self) -> list[dict]:
        import os

        previous = os.getcwd()
        os.chdir(self.root)
        try:
            return collect(self.base, "HEAD")
        finally:
            os.chdir(previous)

    def test_a_trailer_in_the_last_paragraph_is_read(self) -> None:
        self.land("docs: a\n\nThe body.\n\nCo-Authored-By: C <c@example.com>\nPR: #7\n")
        commits = self.read()
        self.assertEqual(check(7, commits), [])
        self.assertEqual(len(commits[0]["parents"]), 1)

    def test_the_same_line_in_the_body_is_not_a_trailer(self) -> None:
        self.land("docs: a\n\nThe line below is quoted, not a trailer:\n\nPR: #7\n\nMore prose after it.\n")
        self.assertEqual(len(check(7, self.read())), 1)

    def test_a_real_merge_commit_is_seen_as_one(self) -> None:
        git(self.root, "switch", "-q", "-c", "side")
        self.land("docs: side\n\nPR: #7\n")
        git(self.root, "switch", "-q", "main")
        self.land("docs: main\n\nPR: #7\n")
        git(self.root, "merge", "-q", "--no-ff", "-m", "docs: merge\n\nPR: #7", "side")
        problems = check(7, self.read())
        self.assertTrue(any("merge commit" in p for p in problems))

    def test_a_rename_whose_contents_a_partial_clone_left_out_is_read(self) -> None:
        git(self.root, "config", "diff.renames", "true")
        lines = [f"line {number}\n" for number in range(40)]
        for name, text, subject in (("old.txt", lines, "docs: add"), ("new.txt", [*lines, "more\n"], "docs: rename"),
                                    ("new.txt", [*lines, "last\n"], "docs: change")):
            (self.root / "old.txt").unlink(missing_ok=True)
            (self.root / name).write_text("".join(text), encoding="utf-8", newline="\n")
            git(self.root, "add", "-A")
            self.land(f"{subject}\n\nPR: #7\n")
        # An inexact rename is found by comparing the two files, and this one's new side is no longer in the repository.
        blob = git(self.root, "rev-parse", "HEAD~1:new.txt")
        loose = self.root / ".git" / "objects" / blob[:2] / blob[2:]
        loose.chmod(0o600)
        loose.unlink()
        commits = self.read()
        self.assertEqual(["docs: add", "docs: rename", "docs: change"], [commit["subject"] for commit in commits])
        self.assertEqual([1, 1, 1], [len(commit["parents"]) for commit in commits])
        self.assertEqual(check(7, commits), [])

    def test_main_reports_the_failure_as_an_exit_code(self) -> None:
        self.land("docs: a\n\nPR: #7\n")
        self.land("docs: b\n")
        import os

        previous = os.getcwd()
        os.chdir(self.root)
        try:
            self.assertEqual(main(["--pr", "7", self.base, "HEAD"]), 1)
            self.assertEqual(main(["--pr", "7", self.base, "no-such-ref"]), 2)
            self.assertEqual(main(["--unpublished", self.base, "HEAD"]), 0)
            # A call that lost its number is an error, never a range judged without the trailer.
            for lost in ([], ["--pr", "7", "--unpublished"]):
                with self.subTest(lost=lost), self.assertRaises(SystemExit) as refused:
                    main([*lost, self.base, "HEAD"])
                self.assertEqual(2, refused.exception.code)
        finally:
            os.chdir(previous)


WORKFLOW = Path(__file__).resolve().parent.parent / "workflows" / "gates.yml"
DEPENDABOT_LOGIN = "dependabot[bot]"
DEPENDABOT_MAKER = ("49699333+dependabot[bot]@users.noreply.github.com", "noreply@github.com")
HUMAN = "someone@example.com"
STANDS_DOWN = "steps.dependabot.outputs.own != 'true'"
# The suites' job reads the decision through the judging job's output.
SUITE_STANDS_DOWN = "needs.gates.outputs.dependabot != 'true'"
# The take, the judge and the suite: a step of this gate by its id or the directory it runs in.
OWN_STEP = re.compile(r"(?m)^        (?:id: commit(?:_take)?|working-directory: \.github/commit-gate)$")


def find_bash() -> str | None:
    # Git for Windows' bash first: a bare `bash` on a Windows PATH can be WSL's.
    if sys.platform == "win32" and shutil.which("git"):
        top = Path(shutil.which("git")).resolve().parent.parent
        for candidate in (top / "bin" / "bash.exe", top.parent / "bin" / "bash.exe"):
            if candidate.is_file():
                return str(candidate)
    return shutil.which("bash")


BASH = find_bash()


def setUpModule() -> None:
    # Not a skip: a skip reports a pass for a gate nothing has run.
    if BASH is None:
        raise RuntimeError("bash is needed to run the workflow's deciding step")


def job_of(text: str, job: str) -> str:
    """One job's lines under `jobs:`, from its key to the next job's."""
    found = re.search(rf"(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [\w-]+:\n|^\S|\Z)", text.split("\njobs:\n", 1)[-1])
    if found is None:
        raise ValueError(f"no job {job}")
    return found.group(1)


def gates_job(text: str) -> str:
    """The judging job's lines, which judge every gate but the duplication gate and post each one's status."""
    return job_of(text, "gates")


def steps_of(text: str, job: str = "gates") -> list[str]:
    """One job's steps, comments at a step's own keys dropped, or the one ahead of the next step reads as the end of
    this one's script. A deeper `#` line is kept: inside a run block it may sit in a quoted string, and the shell
    reader drops the ones that are comments."""
    code = "\n".join(line for line in job_of(text, job).splitlines()
                     if not line.lstrip().startswith("#") or len(line) - len(line.lstrip(" ")) > 8)
    parts = code.split("\n    steps:\n") if not code.startswith("    steps:\n") else ["", code[len("    steps:\n"):]]
    if len(parts) != 2:
        raise ValueError(f"expected one steps list in {job}, found {len(parts) - 1}")
    return re.split(r"\n(?=      - )", parts[1])


def workflow_steps() -> list[str]:
    return steps_of(WORKFLOW.read_text(encoding="utf-8"))


def deciding_step() -> str:
    return next(s for s in workflow_steps() if "id: dependabot" in s)


def run_block(step: str) -> str:
    lines = step.split("\n")
    at = next(i for i, line in enumerate(lines) if line.strip() == "run: |")
    return "\n".join(line[10:] for line in lines[at + 1:]) + "\n"


# Each gate directory gates.yml runs a suite in, in a job of their own after the judging job.
SUITES_JOB = "gate-suites"
SUITES = {
    "closure-gate",
    "comment-gate",
    "commit-gate",
    "harness-drift",
    "list-shape-gate",
    "locality-gate",
    "setup-gate",
}
# A judge sits outside the checkout; the comment gate holds its path in `$judge`, assigned under the same root.
JUDGE = re.compile(r'(?<![-\w])python(?: -I)? "\$(?:RUNNER_TEMP/([\w./-]+\.py)|judge)"')
JUDGE_SET = re.compile(r'(?m)^\s*judge=(.*)$')
# `judge` as anything but a read: a write in any form, a loop variable, a `read` target, a word in a comment.
JUDGE_WORD = re.compile(r'(?<![\w$-])judge\b')
# The root both judge forms trust: a step that sets it, or reads it under another spelling, is not trusted.
RUNNER_TEMP_WORD = re.compile(r'(?<![\w${])RUNNER_TEMP\b')
# The hooks ENV_HOOKS names, and PATH, written in the script itself in any form: a line, a command's prefix, a loop
# variable, an `export` or `read`, or `${name:=...}`. So, as for `judge`, any bare word of these names counts. Not
# the two judge words, which the word checks above cover, nor a `BASH_FUNC_` key, which no script can assign: a
# function the script defines is read as one.
HOOK_NAMES = (r'(?:BASH_ENV|ENV|PYTHON\w*|GIT_\w*|GH_(?!TOKEN\b)\w*|HOME|XDG_\w*|LD_\w*|GCONV_PATH|NODE_OPTIONS'
              r'|BROWSER|PAGER|EDITOR|VISUAL|SSH_ASKPASS|LESS\w*|PS4|SHELLOPTS|BASHOPTS|PATH)\b')
SCRIPT_HOOKS = re.compile(rf'(?<![\w$-])(?<!\$\{{){HOOK_NAMES}|\$\{{{HOOK_NAMES}:?=')
UNDER_RUNNER_TEMP = re.compile(r'"\$RUNNER_TEMP/([\w./-]+\.py)"')
# Reads no module from the checkout: how the drift gate reads its manifest ahead of the judge. Only the programs
# gates.yml runs are named, since `-c` runs whatever it is handed.
ISOLATED = re.compile(r"(?<![-\w])python -I -c '([^']*)'")
ISOLATED_PROGRAMS = frozenset({'import json, sys; print(json.load(sys.stdin)["harness_commit"])'})
# Deny by default: a command reads as head code unless its first word is one of these, the shell's own words or a
# tool the workflow hands data to. An interpreter, a build tool or a path is never named here.
# `printf` is not one: its `-v` writes any variable, under quoting no reader here unpicks, and no step needs it.
SAFE_COMMANDS = frozenset({":", "[", "[[", "cp", "echo", "exit", "false", "gh", "git", "grep", "jq", "mkdir", "rm",
                           "set", "sleep", "test", "true"})
# Three safe words run a program when told to: git through an alias, `-c`, a subcommand such as `submodule foreach`
# or an option such as `--upload-pack`; jq through a program or module file; gh through an alias or an extension.
# Their arguments are read as an allow-list of what gates.yml passes, and so are cp's, which could write a program
# where a later word runs it. The test words run one too: `[[`'s arithmetic operators, and `-v` in any of them,
# expand an array subscript such as `a[$(npm test)]`.
GIT_OPTIONS = {"cat-file": {"-e", "-t"}, "checkout": {"-q", "--"}, "diff": {"--quiet", "--"},
               "fetch": {"-q", "--no-tags", "--depth", "--"}, "init": {"-q"}, "log": {"-1"},
               "merge-base": {"--is-ancestor", "--"}, "remote": set(), "rev-parse": {"--verify"},
               "show": set()}
GIT_VALUED = ("--format=", "--filter=blob:none")
JQ_OPTIONS = frozenset({"-s", "-r", "-n", "-c", "-e", "-rs", "-sr", "--arg", "--argjson"})
JQ_LOADS = re.compile(r"\b(?:import|include)\b")
# Marks an argument holding an unquoted expansion or glob, brace or tilde character, which the shell may split or
# expand into options.
UNQUOTED = "\0"
# Marks an argument opening with an expansion, quoted or not: its value decides whether it is an option.
LEADS = "\1"
# Marks an argument holding a quoted expansion past its start: `"$@"` there still splits, and jq runs what it holds.
HOLDS = "\2"
ARGUMENT_WORDS = frozenset({"cp", "gh", "git", "jq"})
# The one source whose text a step ahead of the verdicts may write where a judge or what it reads sits: the base, as
# the `base` step reads it, which `WorkflowShape` pins. The event's own `base.sha` lags `main`, so it is not one.
BASE_CONTEXT = "steps.base.outputs.sha"
# Stands in for a judge while `judge_inputs` reads the arguments it is handed.
JUDGED = "\3"
TEST_WORDS = frozenset({"[", "[[", "test"})
# The test operators that evaluate an operand, and those that let `[` and `test` read an expanded operand as one.
TEST_EVALUATES = frozenset({"-v", "-R", "-eq", "-ne", "-lt", "-le", "-gt", "-ge", "-a", "-o", "(", ")"})
# The workflow expressions whose value is a number, a SHA or the repository's name, never text the author wrote.
SAFE_CONTEXTS = frozenset({"github.event.pull_request.number", "steps.base.outputs.sha",
                           "github.event.pull_request.head.sha", "github.repository"})
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.S)
# An env value a step may hand a safe word as an argument: one of those expressions, or a literal no option opens.
SAFE_VALUE = re.compile(r"\$\{\{ *([\w.]+) *\}\}|[\w./:+@][\w./:+@-]*")
# Words after which the shell expects a command, words that close a compound, and words whose header runs nothing.
OPENERS = frozenset({"!", "{", "if", "then", "elif", "else", "while", "until", "do"})
CLOSERS = frozenset({"}", "fi", "done"})
HEADERS = frozenset({"for", "select"})
# Words that open a compound command, which CLOSERS end.
COMPOUNDS = frozenset({"if", "while", "until", "{"}) | HEADERS
# Outside the script: a step run in a gate's directory, where an interpreter imports the head's modules, a shell
# other than these, or an action not named here.
STEP_HEAD_CODE = re.compile(r"^\s*working-directory:", re.M)
USES = re.compile(r"^\s*(?:- )?uses:(.*)$", re.M)
SAFE_ACTIONS = re.compile(r"actions/(?:checkout|setup-python)@[\w.-]+(?: +#[^\n]*)?")
SHELL = re.compile(r"^\s*(?:- )?shell: *(.*)$", re.M)
SAFE_SHELLS = frozenset({"bash", "sh"})
# The step's own key, at the column steps_of splits on, so a `run:` inside an env or with block is not it.
RUN = re.compile(r"^(?:      - |        )run:(.*)$", re.M)
# A write to either file reaches every later step's environment or PATH, the head's code at one remove.
RUNNER_FILES = re.compile(r"GITHUB_(?:ENV|PATH)\b")
# Variables that make a safe word or a judge load a file or run a program: bash sources one, Python imports from one,
# git and gh read config, aliases and extensions through theirs and run the program any of `GIT_*`, `GH_*` but the
# token, a pager, an editor or a browser names; bash expands PS4 on each traced command, takes `xtrace` from
# SHELLOPTS and imports a function from a BASH_FUNC_ key; the loader takes a library from an `LD_*` path, and glibc
# a converter module from GCONV_PATH; and every word resolves through PATH.
ENV_HOOKS = re.compile(r"^ +(?:BASH_ENV|ENV|PYTHON\w*|GIT_\w*|GH_(?!TOKEN:)\w*|HOME|XDG_\w*|LD_\w*|GCONV_PATH|NODE_OPTIONS"
                       r"|BROWSER|PAGER|EDITOR|VISUAL|SSH_ASKPASS|LESS\w*|PS4|SHELLOPTS|BASHOPTS|BASH_FUNC_[^:\s]*"
                       r"|PATH|RUNNER_TEMP|judge):", re.M)


def run_script(step: str) -> str | None:
    """The step's own `run`: a block scalar's lines dedented, or a plain one folded as YAML folds it."""
    found = RUN.search(step)
    if not found:
        return None
    value = found.group(1).strip()
    lines = []
    for line in step[found.end() + 1:].split("\n"):
        if line.strip() and len(line) - len(line.lstrip(" ")) <= 8:
            break
        lines.append(line)
    if not value or value[0] not in "|>":
        # A plain scalar's deeper lines fold into it, one space each, but a run of blank lines folds to as many
        # newlines, each of which ends a command.
        folded, blank = value, 0
        for line in lines:
            if line.lstrip().startswith("#"):
                continue
            if not line.strip():
                blank += 1
                continue
            folded, blank = folded + ("\n" * blank or " ") + line.strip(), 0
        return folded + "\n"
    width = min((len(line) - len(line.lstrip(" ")) for line in lines if line.strip()), default=0)
    return "\n".join(line[width:] for line in lines) + "\n"


def commands(script: str, comments: list[tuple[int, int]] | None = None,
             assignments: list[tuple[str, int]] | None = None,
             targets: list[list] | None = None) -> list[list[str]]:
    """Every command in a script, substitutions included, as its words but for assignments, openers and redirection
    targets; a definition is listed as its name and `()`, where it falls. A heredoc, an unclosed quote, a nested
    backtick or a definition off a top-level line start is refused. `comments` takes comment spans; `assignments` each
    name and line assigned outside any compound, quote, substitution or pending list; `targets` each redirection's
    operator, marked target and command words, or None for a redirection with no command, as on a line of its own."""
    found: list[list[str]] = []
    frames: list[dict] = [{"kind": "code", "closer": "", "word": "", "head": True, "depth": 0, "target": False,
                            "prefixed": False}]

    def end_word(frame: dict) -> None:
        word, quoted, bare, lead = frame["word"], frame.get("started"), frame.get("bare", False), frame.get("lead")
        holds = frame.get("holds")
        frame["word"], frame["started"], frame["bare"], frame["lead"], frame["holds"] = "", False, False, False, False
        if not word:
            return
        # An unquoted expansion splits into words no reader here can see, and one opening a word may hold an option,
        # so each is marked for `safe_arguments`.
        mark = UNQUOTED if bare else LEADS if lead else HOLDS if holds else ""
        if frame["target"]:
            frame["target"] = False
            # A redirection ahead of its command's first word waits for that word, which a separator may never bring.
            entry = [frame["op"], mark + word, None if frame["head"] else frame["args"]]
            if targets is not None:
                targets.append(entry)
            if frame["head"]:
                frame.setdefault("waiting", []).append(entry)
            frame["prefixed"] = frame["prefixed"] or frame["head"]
        elif not frame["head"]:
            frame.setdefault("args", []).append(mark + word)
            if word == "]]" and not quoted:
                frame["test"] = False
        else:
            # A command follows any `&&`, `||` or `|` before it. A quoted or escaped word, or one after an assignment
            # or a redirection, is no reserved word, so only a bare first word moves how deep the compound commands
            # around the next command run, and only a bare `}` back at a definition's own depth closes its body.
            top = (frame is frames[0] and len(frames) == 1 and not frame["depth"] and not frame.get("compound")
                   and not frame.get("pending"))
            frame["pending"] = False
            reserved = not quoted and not frame["prefixed"]
            if reserved:
                frame["compound"] = frame.get("compound", 0) + (word in COMPOUNDS) - (word in CLOSERS)
                if word == "}" and frame.get("body") == frame["compound"]:
                    frame["closed"] = True
                    del frame["body"]
            if re.match(r"[A-Za-z_]\w*=", word):
                if top and assignments is not None:
                    assignments.append((word.split("=", 1)[0], script.count("\n", 0, at)))
                frame["prefixed"] = True
                return
            if reserved and word in OPENERS:
                return
            frame["head"] = False
            # A closer's or a header's words belong to no command.
            frame["args"] = [word] if not reserved or (word not in CLOSERS and word not in HEADERS) else []
            for entry in frame.pop("waiting", []):
                entry[2] = frame["args"]
            # `[[` reads `&&`, `||` and newlines as its own up to a bare `]]`, so the reader's split there is refused.
            # Only that `]]` ends it: a word the reader takes for a command inside it, after `(`, does not.
            if reserved and word == "[[":
                frame["test"] = True
            if frame["args"]:
                found.append(frame["args"])

    def defines_at_top(at: int) -> bool:
        """Whether the name ending at `at` starts a line of the script itself, run by its own shell: not in a
        substitution, a subshell or a compound, and no `&&`, `||` or `|` still waiting for its command."""
        start = at - len(frames[0]["word"])
        line = script.rfind("\n", 0, start) + 1
        return (len(frames) == 1 and not frames[0]["depth"] and not frames[0].get("compound")
                and not frames[0].get("pending") and not script[line:start].strip())

    def skip_braces(at: int) -> int:
        depth, start = 0, at
        while at < len(script):
            depth += {"{": 1, "}": -1}.get(script[at], 0)
            if depth == 0:
                inner = script[start + 1:at]
                if "$(" in inner or "`" in inner:
                    raise ValueError("a substitution inside ${ in a run script")
                # Deny by default: indirection, a subscript, an offset or an `@` operator evaluates a value as a name,
                # as arithmetic or as a prompt, which runs a `$(...)` it holds. Only a name, its length, or a default
                # holding no brace, bracket, `!`, `@`, quote or backslash passes, since the braces above are counted
                # past quotes bash honours there; an expression `${{ }}` is read elsewhere.
                if not re.fullmatch(r"\{[^{}]*\}|#?\w+|\w+:?[-=+?][^`{}\[\]!@'\"\\]*", inner):
                    raise ValueError("a ${ form the reader does not read in a run script")
                return at
            at += 1
        raise ValueError("an unclosed ${ in a run script")

    at = 0
    while at < len(script):
        frame, char, ahead = frames[-1], script[at], script[at + 1:at + 2]
        # Inside double quotes a character joins the word the quote stands in.
        word = frame if frame["kind"] == "code" else frame["parent"]
        if char == "\\":
            # Inside backticks the shell strips a backslash before `\``, `\\` or `$` ahead of parsing, so any there
            # is refused.
            if any(f["kind"] == "code" and f["closer"] == "`" for f in frames):
                raise ValueError("a backslash inside backticks in a run script")
            # A backslash-newline is removed before the line is read, so the word runs on into the next line, and a
            # `#` there is no comment. Any other escaped character quotes the word, as a quote would: bash takes no
            # quoted word for a name.
            if ahead != "\n":
                word["started"] = True
                word["word"] += ahead
            at += 2
            continue
        if char in "$`":
            word["lead" if not word["word"] else "holds"] = True
        if char == "$" and ahead in "{(" and frame["kind"] == "code":
            frame["bare"] = True
        if char == "$" and ahead == "{":
            end = skip_braces(at + 1)
            word["word"] += script[at:end + 1]
            at = end + 1
            continue
        if char == "$" and ahead == "(":
            if script[at + 2:at + 3] == "(":
                raise ValueError("arithmetic $(( in a run script")
            word["word"] += "$"
            frames.append({"kind": "code", "closer": ")", "word": "", "head": True, "depth": 0, "target": False,
                            "prefixed": False})
            at += 2
            continue
        if char == "`":
            if frame["kind"] == "code" and frame["closer"] == "`":
                end_word(frame)
                frames.pop()
            else:
                frame["bare"] = frame.get("bare", False) or frame["kind"] == "code"
                word["word"] += "$"
                frames.append({"kind": "code", "closer": "`", "word": "", "head": True, "depth": 0, "target": False,
                            "prefixed": False})
            at += 1
            continue
        if frame["kind"] == "quote":
            if char == '"':
                frames.pop()
            else:
                word["word"] += char
            at += 1
            continue
        if char == '"':
            frame["started"] = True
            frames.append({"kind": "quote", "parent": frame})
        elif char == "'":
            if script[at - 1:at] == "$" and at:
                raise ValueError("an ANSI-C $' in a run script")
            frame["started"] = True
            end = script.find("'", at + 1)
            if end < 0:
                raise ValueError("an unclosed ' in a run script")
            frame["word"] += script[at + 1:end]
            at = end
        elif char == "#" and not frame["word"] and not frame.get("started"):
            # Bash ends backticks at the next backtick before it reads a comment inside them, so one there could
            # hide the command after that backtick.
            if any(f["kind"] == "code" and f["closer"] == "`" for f in frames):
                raise ValueError("a comment inside backticks in a run script")
            end = script.find("\n", at)
            end = end if end >= 0 else len(script)
            if comments is not None:
                comments.append((at, end))
            at = end - 1
        elif char in " \t":
            end_word(frame)
        elif char in "\n;&|":
            end_word(frame)
            frame.pop("waiting", None)
            if frame.get("test"):
                raise ValueError("a [[ split before its ]] in a run script")
            # A definition sent to the background or into a pipe runs in a subshell, which its callers never see;
            # one in a list is refused with them.
            if frame.pop("closed", False) and char in "&|":
                raise ValueError("a function definition followed by &, | or a list in a run script")
            if char in "&|":
                frame["pending"] = True
            elif char == ";":
                frame["pending"] = False
            frame["head"], frame["prefixed"] = True, False
        elif char in "<>":
            if ahead == "(":
                raise ValueError("a process substitution in a run script")
            start = at
            if script[at:at + 3] == "<<<":
                at += 2
            elif script[at:at + 2] == "<<":
                raise ValueError("a heredoc in a run script")
            if frame["word"].isdigit():
                frame["word"] = ""
            end_word(frame)
            while script[at + 1:at + 2] in (">", "&") and script[at + 1:at + 2]:
                at += 1
            frame["target"], frame["op"] = True, script[start:at + 1]
        elif char == "(" and ahead == ")" and frame["head"] and re.fullmatch(r"[A-Za-z_][\w-]*", frame["word"]) \
                and not frame.get("started"):
            # A bare name straight before `()` defines a function; a quoted or spaced one reads as a call. Only
            # one starting a line at the top is known to reach the calls after it, so any other is refused.
            # Its body must be a `{` group, which runs in the caller's shell; the depth it opens at marks its close.
            body = len(script[at + 2:]) - len(script[at + 2:].lstrip(" \t"))
            if not defines_at_top(at) or script[at + 2 + body:at + 3 + body] != "{":
                raise ValueError("a function defined inside a command, compound or list in a run script")
            found.append([frame["word"] + "()"])
            frame["word"], frame["body"], at = "", frame.get("compound", 0), at + 2
            continue
        elif char == "(":
            end_word(frame)
            frame.pop("waiting", None)
            frame["depth"] += 1
            frame["head"], frame["prefixed"] = True, False
        elif char == ")":
            end_word(frame)
            frame.pop("waiting", None)
            if frame["depth"]:
                frame["depth"] -= 1
                frame["head"], frame["prefixed"] = True, False
            elif frame["closer"] == ")":
                frames.pop()
            else:
                raise ValueError("an unmatched ) in a run script")
        else:
            # A glob, a brace list or a tilde expands to words the reader cannot see, as an unquoted `$` does.
            frame["bare"] = frame.get("bare", False) or char in "$*?[{~"
            frame["word"] += char
        at += 1
    if len(frames) != 1 or frames[0]["depth"]:
        raise ValueError("an unclosed quote, substitution or group in a run script")
    end_word(frames[0])
    return found


VERDICTS = re.compile(r"(?m)^ +(?:- )?id: verdicts$")


def verdicts_at(steps: list[str]) -> int:
    """Where the judging job fixes its verdicts; nothing the head wrote may run at or before it."""
    at = [i for i, step in enumerate(steps) if VERDICTS.search(step)]
    if len(at) != 1:
        raise ValueError(f"expected one step fixing the verdicts, found {len(at)}")
    if not any(JUDGE.search(uncommented(run_script(step) or "")) for step in steps[:at[0]]):
        raise ValueError("expected a judge ahead of the verdicts")
    return at[0]


def outside_the_checkout(path: str) -> bool:
    return ".." not in path.split("/")


def a_judge(found: re.Match, script: str) -> bool:
    """Whether a JUDGE match runs a file under the runner's temp directory: named there, or `$judge` assigned there
    once, on a line of its own, ahead of the run. Any other write to `judge` leaves the value unknown."""
    if found.group(1) is not None:
        return outside_the_checkout(found.group(1))
    sets, words = list(JUDGE_SET.finditer(script)), JUDGE_WORD.findall(script)
    if len(sets) != 1 or len(words) != 1 or sets[0].start() > found.start():
        return False
    under = UNDER_RUNNER_TEMP.fullmatch(sets[0].group(1).strip())
    return bool(under) and outside_the_checkout(under.group(1))


def env_of(block: str, indent: int) -> dict[str, str | None]:
    """The keys of the `env:` whose own key sits at column `indent`, each with its one-line value, or None for a value
    running onto more lines."""
    # A key it cannot place is refused, not skipped: one skipped would leave a key of the same name above it standing.
    head = re.compile(rf"(?: {{{indent}}}| {{{max(indent - 2, 0)}}}- )env:(.*)")
    lines, env, key = block.split("\n"), {}, None
    heads = [i for i, line in enumerate(lines) if head.fullmatch(line.rstrip())]
    if len(heads) > 1 or any(head.fullmatch(lines[i].rstrip()).group(1).strip() for i in heads):
        raise ValueError("an env key the reader cannot place")
    for line in lines[heads[0] + 1:] if heads else []:
        depth = len(line) - len(line.lstrip(" "))
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if depth <= indent:
            break
        entry = re.fullmatch(r"(\w+):(?: +(.*))?", line.strip())
        if depth == indent + 2 and entry:
            key, env[entry.group(1)] = entry.group(1), (entry.group(2) or "").strip()
        elif depth > indent + 2 and key:
            env[key] = None
        else:
            raise ValueError("an env key the reader cannot place")
    return env


def uncommented(script: str) -> str:
    """The script with each comment blanked: a word in one is neither a write nor a read."""
    spans: list[tuple[int, int]] = []
    commands(script, spans)
    for start, end in spans:
        script = script[:start] + " " * (end - start) + script[end:]
    return script


def judged_paths(steps: list[str]) -> set[str]:
    """The files the judges among these steps run, spelled from the runner's temp directory: the only paths cp may
    write, since a module beside one is imported ahead of the standard library. A copy of the head's own file onto
    one is admitted, gates.yml's bootstrap for a base that carries no gate, and nothing here proves it runs only
    then."""
    paths = set()
    for script in (uncommented(script) for step in steps if (script := run_script(step))):
        for found in JUDGE.finditer(script):
            held = "$RUNNER_TEMP/" + found.group(1) if found.group(1) is not None else runner_temp_name("judge", script)
            if held is not None and a_judge(found, script):
                paths.add(held)
    return paths


def judge_inputs(steps: list[str]) -> set[str]:
    """The paths under the runner's temp directory that a judge among these steps is handed as an argument, such as
    the locality gate's map or the payload the drift gate compares the checkout with: what a judge reads besides its
    own file, so, with a YAML file beside one (`beside_an_input`), the only paths a base read or the checkout may
    write."""
    paths = set()
    for script in (uncommented(script) for step in steps if (script := run_script(step))):
        marked = JUDGE.sub(lambda found: JUDGED if a_judge(found, script) else found.group(0), script)
        for command in commands(marked):
            if command[0] == JUDGED:
                paths.update(path for arg in command[1:] if (path := under_runner_temp(arg, marked)) is not None)
    return paths


def unbounded(command: list[str]) -> list[str]:
    """The command `timeout` bounds, spelled as gates.yml bounds its calls to GitHub: `-v`, whole seconds, then `gh` or
    `git`. Any other `timeout` stays itself, which SAFE_COMMANDS does not name."""
    bounds = command[:2] == ["timeout", "-v"] and re.fullmatch(r"[0-9]+", "".join(command[2:3]))
    return command[3:] if bounds and command[3:4] in (["gh"], ["git"]) else command


def runs_head_code(step: str, outer: dict[str, str | None] | None = None, judged: frozenset[str] = frozenset(),
                   inputs: frozenset[str] = frozenset()) -> bool:
    shell, uses = SHELL.search(step), USES.search(step)
    if STEP_HEAD_CODE.search(step) or (shell and shell.group(1).strip() not in SAFE_SHELLS):
        return True
    if RUNNER_FILES.search(step) or ENV_HOOKS.search(step):
        return True
    if uses and not SAFE_ACTIONS.fullmatch(uses.group(1).strip()):
        return True
    script = run_script(step)
    if script is None:
        return False
    # An expression is pasted into the script before bash reads it, so one holding text the author wrote is code.
    if any(found.strip() not in SAFE_CONTEXTS for found in EXPRESSION.findall(script)):
        return True
    script = uncommented(script)
    env = {**(outer or {}), **env_of(step, 8)}
    if RUNNER_TEMP_WORD.search(script) or SCRIPT_HOOKS.search(script):
        return True
    # A judge and an isolated read stand in as `:`, so their arguments are read as arguments; one that climbs out of
    # the runner's temp directory, or runs a program gates.yml does not, stays itself and reads as head code.
    script = ISOLATED.sub(lambda read: ":" if read.group(1) in ISOLATED_PROGRAMS else read.group(0), script)
    script = JUDGE.sub(lambda judge: ":" if a_judge(judge, script) else judge.group(0), script)
    # A function stands in for its name only from its definition on, as the shell runs it.
    defined: set[str] = set()
    targets: list[list] = []
    for command in commands(script, targets=targets):
        if command[0].endswith("()"):
            defined.add(command[0][:-2])
        elif command[0] not in defined:
            # `timeout` starts the program itself, never a function of its name, so what it bounds is always read.
            command = unbounded(command)
            if command[0] not in SAFE_COMMANDS or not safe_arguments(command, script, env, judged, inputs):
                return True
    return not all(safe_target(*target, script, env, judged | inputs, frozenset(defined)) for target in targets)


def safe_target(op: str, target: str, command: list[str] | None, script: str, env: dict[str, str | None],
                written: frozenset[str], defined: frozenset[str] = frozenset()) -> bool:
    """Whether a redirection writes nothing a later step reads: it reads, duplicates a descriptor, or writes the null
    device, the step's outputs file under a name the step never sets, or a file a judge runs or is handed or a YAML file
    beside one it is handed (`beside_an_input`), from `git show` of a path at the base commit, `git` being no function
    the script defines. Any other target, `~/.gitconfig` or a `.git` file under the runner's temp directory, would
    hand a later safe word or judge what the head wrote."""
    if ">" not in op or "&" in op and re.fullmatch(r"\d+|-", target) or target == "/dev/null":
        return True
    if target == LEADS + "$GITHUB_OUTPUT":
        return "GITHUB_OUTPUT" not in env and not re.search(r"(?<![\w$])GITHUB_OUTPUT\b", script)
    paths = runner_temp_paths(target, script, env)
    return (bool(paths) and all(path in written or beside_an_input(path, written) for path in paths)
            and "git" not in defined and a_base_show(command, script, env))


def beside_an_input(path: str, written: frozenset[str]) -> bool:
    """Whether a path is a YAML file in the directory of a file a judge is handed, as a gate reads a policy beside its
    map: a data file no interpreter loads, where a `.py` there would shadow a module the judge beside it imports."""
    folder, _, name = path.rpartition("/")
    return (re.fullmatch(r"[\w-]+\.ya?ml", name) is not None
            and any(not other.endswith(".py") and other.rpartition("/")[0] == folder for other in written))


def a_base_show(command: list[str] | None, script: str, env: dict[str, str | None]) -> bool:
    """Whether a command is `git show` of one path at the base commit, whose text is the base's and never the head's:
    its one argument opens with an env key holding the base SHA. `safe_arguments` has refused a key the script
    writes."""
    if command is None or len(command) != 3 or command[:2] != ["git", "show"]:
        return False
    found = re.match(rf"{LEADS}\$(\w+):", command[2])
    value = SAFE_VALUE.fullmatch(env.get(found.group(1)) or "") if found else None
    return value is not None and value.group(1) == BASE_CONTEXT


def runner_temp_paths(arg: str, script: str, env: dict[str, str | None]) -> list[str]:
    """Every path an argument may name under the runner's temp directory, as `under_runner_temp` reads one, where its
    last segment may be a `for` loop's variable as `loop_values` reads one; none where it is not. Empty, such a
    variable leaves a directory no redirection writes; anywhere else it would drop a segment from the path."""
    if not arg.startswith(LEADS):
        return []
    first, *rest = arg[1:].split("/")
    segments = [loop_values(segment[1:], script, env) if segment.startswith("$") and at == len(rest) - 1
                else [segment] for at, segment in enumerate(rest)]
    if any(segment is None for segment in segments):
        return []
    paths = [under_runner_temp(LEADS + "/".join((first, *chosen)), script) for chosen in itertools.product(*segments)]
    return [] if None in paths else paths


def loop_values(name: str, script: str, env: dict[str, str | None]) -> list[str] | None:
    """The words a name takes when the script sets it only as the variable of one `for` loop over literal words, on a
    line of its own, and no env key holds it; otherwise None. After the loop it holds the last word, and before the
    loop, or where the loop never runs, it is empty."""
    loops = list(re.finditer(rf"(?m)^[ \t]*for {name} in ([\w.-]+(?: [\w.-]+)*); do$", script))
    if (name in env or not re.fullmatch(r"[a-z][a-z0-9_]*", name) or len(loops) != 1
            or len(re.findall(rf"(?<![\w$-]){name}\b", script)) != 1):
        return None
    return loops[0].group(1).split()


def safe_arguments(command: list[str], script: str, env: dict[str, str | None] | None = None,
                   judged: frozenset[str] = frozenset(), inputs: frozenset[str] = frozenset()) -> bool:
    """Whether a safe word's arguments keep it from running a program, read as an allow-list of what gates.yml
    passes: git as its subcommands with their own options, after no global option but a `-C` into the runner's temp
    directory, and a checkout only of paths a judge is handed; jq with its own options and a program that loads
    nothing; gh as `pr view` or `api`; cp as one file copied to a file a judge runs."""
    word, args, env = command[0], command[1:], env or {}
    if word in TEST_WORDS:
        return safe_test(word, args)
    if word not in ARGUMENT_WORDS:
        return True
    if any(arg.startswith(UNQUOTED) or arg[:1] in (LEADS, HOLDS) and "@" in arg for arg in args):
        return False
    # A word opening with an expansion is an option when its value opens with `-`, quoted or not, so it passes only
    # where that value is known, after git's `--`, or as one of the two values jq's `--arg` takes.
    values, ended = 0, False
    for arg in args:
        if arg.startswith(LEADS) and not (ended or values or a_safe_lead(arg[1:], script, env)):
            return False
        # A jq program or file held in a variable is read by no check here.
        if word == "jq" and arg[:1] in (LEADS, HOLDS) and not values:
            return False
        ended = ended or (word == "git" and arg == "--")
        # jq takes the next two words whatever they are, so an `--arg` among them is a value, not a third.
        values = 2 if word == "jq" and not values and arg in ("--arg", "--argjson") else max(values - 1, 0)
    marked, args = args, [arg.removeprefix(LEADS).removeprefix(HOLDS) for arg in args]
    if word == "cp":
        return len(args) == 2 and not args[0].startswith("-") and under_runner_temp(marked[1], script) in judged
    if word == "jq":
        return all(arg in JQ_OPTIONS or not arg.startswith("-") and not JQ_LOADS.search(arg) for arg in args)
    if word == "gh":
        return args[:2] == ["pr", "view"] or args[:1] == ["api"]
    into = None
    while args[:1] == ["-C"] and len(args) > 1 and (into := under_runner_temp(marked[1], script)) is not None:
        args, marked = args[2:], marked[2:]
    if not args or args[0] not in GIT_OPTIONS:
        return False
    # A checkout's source is what a fetch took from `origin`, which only an https URL an env key holds may name, so a
    # remote or repository path in the checkout never reaches what a judge reads.
    url = SAFE_VALUE.fullmatch(env.get(marked[3][2:], "") or "") if len(args) == 4 and marked[3][:2] == LEADS + "$" \
        else None
    if args[0] == "remote" and not (args[1:3] == ["add", "origin"] and url and url.group(0).startswith("https://")
                                    and not re.search(rf"(?<![\w$])(?<!\$\{{){marked[3][2:]}(?!\w)", script)):
        return False
    if args[0] == "fetch" and [arg for at, arg in enumerate(args[1:]) if not arg.startswith("-")
                               and args[at] != "--depth"][:1] != ["origin"]:
        return False
    # A checkout writes each path after `--` under its `-C` directory, or the whole tree where none follows it.
    paths = args[args.index("--") + 1:] if "--" in args else []
    if args[0] == "checkout" and not (into and paths and all(
            re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", path) and f"{into}/{path}" in inputs for path in paths)):
        return False
    return all(not arg.startswith("-") or arg in GIT_OPTIONS[args[0]] or arg.startswith(GIT_VALUED) for arg in args[1:])


def safe_test(word: str, args: list[str]) -> bool:
    """Whether a test word evaluates no operand: none of TEST_EVALUATES. `[` and `test` read operators after
    expansion, so they take no unquoted expansion, and a quoted one only in a shape where no expanded word can be an
    operator: a lone operand, a literal unary operator's operand, or either side of a literal `=`, `==` or `!=`."""
    words = [arg.lstrip(UNQUOTED + LEADS + HOLDS) for arg in args]
    if any(arg in TEST_EVALUATES for arg in words):
        return False
    if word == "[[":
        return True
    if any(arg.startswith(UNQUOTED) for arg in args):
        return False
    operands = args[:-1] if word == "[" and words[-1:] == ["]"] else args
    while operands[:1] == ["!"]:
        operands = operands[1:]
    expanded = [arg[:1] in (LEADS, HOLDS) for arg in operands]
    return (not any(expanded) or len(operands) == 1 or len(operands) == 2 and not expanded[0]
            or len(operands) == 3 and operands[1] in ("=", "==", "!=") and not expanded[1])


def a_safe_lead(arg: str, script: str, env: dict[str, str | None]) -> bool:
    """Whether a word opens with an expansion whose value opens with no `-`: an expression `SAFE_CONTEXTS` names, the
    runner's temp directory, a name the script sets under it, or an env key holding a safe value that the script
    never writes."""
    found = re.match(r"\$(?:\{\{([^}]*)\}\}|\{(\w+)\}|(\w+))", arg)
    if found is None:
        return False
    if found.group(1) is not None:
        return found.group(1).strip() in SAFE_CONTEXTS
    name = found.group(2) or found.group(3)
    if name == "RUNNER_TEMP":
        return True
    if name not in env:
        return runner_temp_name(name, script) is not None
    value = SAFE_VALUE.fullmatch(env[name] or "")
    written = re.search(rf"(?<![\w$])(?<!\$\{{){name}(?!\w)", script)
    return bool(value) and (value.group(1) is None or value.group(1) in SAFE_CONTEXTS) and not written


def runner_temp_name(name: str, script: str) -> str | None:
    """The path a name holds when the script sets it once, on a line of its own that its own shell always runs, as
    `commands` reads one, under the runner's temp directory, ahead of every read and with no other write; otherwise
    None. A name set anywhere else may hold an option, a directory in the checkout, or what the runner set it to. An
    env key of the name is `a_safe_lead`'s to refuse, as a write of a key."""
    sets = list(re.finditer(rf"(?m)^[ \t]*{name}=(.*)$", script))
    read = re.search(rf"\$\{{?{name}(?!\w)", script)
    # Bash itself rewrites `_`, `REPLY`, `BASH_REMATCH`, `OPTARG` and its other upper-case names.
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        return None
    if len(sets) != 1 or len(re.findall(rf"(?<![\w$-]){name}\b", script)) != 1:
        return None
    assignments: list[tuple[str, int]] = []
    commands(script, assignments=assignments)
    if (name, script.count("\n", 0, sets[0].start())) not in assignments:
        return None
    if read and read.start() < sets[0].start():
        return None
    path = sets[0].group(1).strip().strip('"')
    return path if spelled_under_runner_temp(path) else None


def spelled_under_runner_temp(path: str) -> bool:
    return re.fullmatch(r"\$RUNNER_TEMP/[\w.-]+(?:/[\w.-]+)*", path) is not None and ".." not in path.split("/")


def under_runner_temp(arg: str, script: str) -> str | None:
    """The path spelled from the runner's temp directory, when an argument `commands` marks as opening with an
    expansion is under it: spelled there, or opening with a `$name` the script sets there, as `runner_temp_name` reads
    one. A single-quoted or escaped `$` is a directory of that name in the checkout, which could hold a bare
    repository whose config runs code."""
    if not arg.startswith(LEADS):
        return None
    path = arg[1:]
    named = re.match(r"\$(\w+)", path)
    if named and named.group(1) != "RUNNER_TEMP":
        held = runner_temp_name(named.group(1), script)
        if held is None:
            return None
        path = held + path[named.end():]
    return path if spelled_under_runner_temp(path) else None


def name_of(step: str) -> str:
    found = re.search(r"name: (.+)", step)
    return found.group(1) if found else step.splitlines()[0].strip()


def head_code_among(text: str, job: str, steps: list[str]) -> list[str]:
    """Which of one job's steps run code the pull request wrote, judged with what the job's judges among them run."""
    # The workflow's and the job's own keys reach every step, so a hook or a default shell there is named too.
    above = text.split("\njobs:\n", 1)[0] + "\n" + job_of(text, job).split("\n    steps:\n", 1)[0]
    hooked = ["the workflow or job env"] if ENV_HOOKS.search(above) or re.search(r"(?m)^ *defaults:", above) else []
    # The env keys above reach every step too, and a step's own override theirs.
    workflow_head, job_head = text.split("\njobs:\n", 1)[0], job_of(text, job).split("\n    steps:\n", 1)[0]
    outer = {**env_of(workflow_head, 0), **env_of(job_head, 4)}
    judged, inputs = frozenset(judged_paths(steps)), frozenset(judge_inputs(steps))
    return hooked + [name_of(step) for step in steps if runs_head_code(step, outer, judged, inputs)]


def head_code_before_the_verdicts(text: str, job: str = "gates") -> list[str]:
    steps = steps_of(text, job)
    return head_code_among(text, job, steps[:verdicts_at(steps) + 1])


def jobs_of(text: str) -> list[str]:
    return re.findall(r"(?m)^  ([\w-]+):$", text.split("\njobs:\n", 1)[1])


# A write grant, by scope or all at once.
WRITE = re.compile(r"([a-z-]+):\s*['\"]?write\b|\bwrite-all\b")


def grants_at(block: str, indent: int) -> str | None:
    """What the `permissions:` key at one column grants: its inline value and the deeper lines under it, comments
    dropped; None where the key is absent."""
    lines = block.split("\n")
    key = next((at for at, line in enumerate(lines)
                if not line[:indent].strip() and line[indent:].startswith("permissions:")), None)
    if key is None:
        return None
    granted = [lines[key][indent + len("permissions:"):]]
    for line in lines[key + 1:]:
        if line.strip() and len(line) - len(line.lstrip(" ")) <= indent:
            break
        if not line.lstrip().startswith("#"):
            granted.append(line)
    return "\n".join(granted)


def holds_a_write_grant(text: str, job: str) -> bool:
    """Whether a job's token may write: its own block, else the workflow's, else the repository's default, which may."""
    own, inherited = grants_at(job_of(text, job), 4), grants_at(text.split("\njobs:\n", 1)[0], 0)
    return bool(WRITE.findall(own if own is not None else inherited if inherited is not None else "write-all"))


def head_code_in_a_writing_job(text: str) -> list[str]:
    """Each step running code the pull request wrote in a job whose token may write, as `job: step`. Any step of a
    job can read that job's token out of the runner, whatever its env, so a suite there can post a status over a
    judge's verdict without editing the workflow."""
    return [f"{job}: {step}" for job in jobs_of(text) if holds_a_write_grant(text, job)
            for step in head_code_among(text, job, steps_of(text, job))]


def workflow(*steps: str) -> str:
    body = "\n".join(f"      - name: step {i}\n{step}" for i, step in enumerate(steps))
    return f"name: Gate\njobs:\n  gates:\n    runs-on: ubuntu-latest\n    steps:\n{body}\n"


JUDGES = '        run: python "$RUNNER_TEMP/gate/gate.py"'
REPORTS = "        id: verdicts\n        run: true"


class Standing(unittest.TestCase):
    """The deciding step of gates.yml, run as written against real commits."""

    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = Path(self._dir.name) / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "chore: base")
        self.base = git(self.root, "rev-parse", "HEAD")

    def commit(self, author: str, committer: str) -> None:
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": author,
            "GIT_COMMITTER_NAME": "c", "GIT_COMMITTER_EMAIL": committer,
        }
        subprocess.run(
            ["git", "-C", str(self.root), "commit", "-q", "--allow-empty", "-m", "chore: x"],
            env=env, check=True, capture_output=True,
        )

    def own(self, opener: str) -> str:
        step = deciding_step()
        declared = re.search(r"^ +DEPENDABOT: (.+)$", step, re.M)
        out = Path(self._dir.name) / "output"
        out.write_text("", encoding="utf-8")
        env = {
            **os.environ,
            "PR_AUTHOR": opener,
            "BASE_SHA": self.base,
            "HEAD_SHA": git(self.root, "rev-parse", "HEAD"),
            "DEPENDABOT": declared.group(1).strip(),
            "GITHUB_OUTPUT": out.as_posix(),
        }
        subprocess.run(
            [BASH, "-c", run_block(step)],
            cwd=self.root, env=env, check=True, capture_output=True,
            text=True, encoding="utf-8",
        )
        return re.search(r"^own=(\w+)$", out.read_text(encoding="utf-8"), re.M).group(1)

    def test_dependabots_own_commits_on_its_own_pull_request_stand_down(self) -> None:
        self.commit(*DEPENDABOT_MAKER)
        self.commit(*DEPENDABOT_MAKER)
        self.assertEqual(self.own(DEPENDABOT_LOGIN), "true")

    def test_a_human_committer_on_dependabots_pull_request_is_judged(self) -> None:
        self.commit(*DEPENDABOT_MAKER)
        self.commit(DEPENDABOT_MAKER[0], HUMAN)
        self.assertEqual(self.own(DEPENDABOT_LOGIN), "false")

    def test_a_wholly_human_commit_on_dependabots_pull_request_is_judged(self) -> None:
        self.commit(*DEPENDABOT_MAKER)
        self.commit(HUMAN, HUMAN)
        self.assertEqual(self.own(DEPENDABOT_LOGIN), "false")

    def test_a_human_author_with_githubs_committer_is_judged(self) -> None:
        self.commit(HUMAN, DEPENDABOT_MAKER[1])
        self.assertEqual(self.own(DEPENDABOT_LOGIN), "false")

    def test_dependabots_commits_on_a_pull_request_a_human_opened_are_judged(self) -> None:
        self.commit(*DEPENDABOT_MAKER)
        self.assertEqual(self.own("someone"), "false")

    def test_an_empty_range_is_judged(self) -> None:
        self.assertEqual(self.own(DEPENDABOT_LOGIN), "false")


class WorkflowShape(unittest.TestCase):
    def test_the_job_runs_on_every_event_so_a_human_push_is_judged(self) -> None:
        job = gates_job(WORKFLOW.read_text(encoding="utf-8")).split("\n    steps:\n", 1)[0]
        self.assertEqual([], re.findall(r"(?m)^    (?:if|needs): (.*)$", job))

    def test_the_checkout_runs_first_with_full_history_and_no_condition(self) -> None:
        first = workflow_steps()[0]
        self.assertIn("actions/checkout", first)
        self.assertIn("fetch-depth: 0", first)
        self.assertNotIn("if:", first)

    def test_the_base_is_the_first_parent_of_a_merge_of_the_head(self) -> None:
        # BASE_CONTEXT is trusted as the base's text, so the step behind it may write nothing else, in either job.
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("github.event.pull_request.base.sha", text)
        for job in ("gates", "duplication-gate"):
            with self.subTest(job=job):
                steps = [step for step in steps_of(text, job) if re.search(r"(?m)^        id: base$", step)]
                self.assertEqual(1, len(steps))
                script = run_script(steps[0])
                self.assertEqual({"HEAD_SHA": "${{ github.event.pull_request.head.sha }}"}, env_of(steps[0], 8))
                self.assertEqual(['base=$(git rev-parse --verify "HEAD^1")'], re.findall(r"(?m)^ *base=.*$", script))
                self.assertEqual(['merged=$(git rev-parse --verify "HEAD^2")'],
                                 re.findall(r"(?m)^ *merged=.*$", script))
                self.assertIn('if [ "$merged" != "$HEAD_SHA" ]; then', script)
                self.assertEqual(['echo "sha=$base" >> "$GITHUB_OUTPUT"'],
                                 re.findall(r"(?m)^.*GITHUB_OUTPUT.*$", script))

    def test_every_step_of_the_gate_after_the_decision_stands_down_with_it(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        steps = workflow_steps()
        at = steps.index(deciding_step())
        # The take and the judge in the judging job, and the suite in the suites' job, on the judging job's output.
        own = [(step, STANDS_DOWN) for step in steps if OWN_STEP.search(step)]
        self.assertEqual(2, len(own))
        for step, _ in own:
            self.assertGreater(steps.index(step), at)
        suite = [(step, SUITE_STANDS_DOWN) for step in steps_of(text, SUITES_JOB) if OWN_STEP.search(step)]
        self.assertEqual(1, len(suite))
        self.assertRegex(gates_job(text), r"(?m)^    outputs:\n      dependabot: \$\{\{ steps\.dependabot\.outputs\.own \}\}$")
        for step, stands_down in own + suite:
            with self.subTest(step=name_of(step)):
                # On the `if:` line, or on the lines a folded `>-` condition continues on.
                condition = re.search(r"(?m)^        if: (?:>-\n((?:          .+\n?)+)|(.+)$)", step)
                self.assertIsNotNone(condition)
                self.assertIn(stands_down, condition.group(1) or condition.group(2))

    def test_the_stand_down_is_posted_as_a_pass(self) -> None:
        # The steps skip, so the check a ruleset requires has to be posted as passing or it never reports.
        verdicts = next(step for step in workflow_steps() if "id: verdicts" in step)
        commit_gate = re.search(r"(?m)^          COMMIT_GATE: >-\n((?:            .+\n)+)", verdicts)
        self.assertIsNotNone(commit_gate)
        self.assertEqual(2, commit_gate.group(1).count("steps.dependabot.outputs.own == 'true' && 'success' ||"))


class TheOrder(unittest.TestCase):
    """Test code can rewrite `$GITHUB_ENV`, `$GITHUB_PATH` or a tool, so no suite may run before a verdict is fixed."""

    def test_nothing_the_head_wrote_runs_before_the_verdicts(self) -> None:
        self.assertEqual([], head_code_before_the_verdicts(WORKFLOW.read_text(encoding="utf-8")))

    def test_no_step_running_head_code_sits_in_a_job_holding_a_write_grant(self) -> None:
        # A suite in the judging job could read its token and post a passing status over a base judge's verdict,
        # from a pull request that edits only the suite.
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual([], head_code_in_a_writing_job(text))
        # A reader that found no writing job would pass the case above vacuously.
        self.assertEqual(["gates"], [job for job in jobs_of(text) if holds_a_write_grant(text, job)])

    def test_each_gate_still_runs_its_suite_once_the_verdicts_are_posted(self) -> None:
        # Moving a suite into a job holding no write grant is the fix; deleting it would pass the cases above.
        text = WORKFLOW.read_text(encoding="utf-8")
        suites = [step for step in steps_of(text, SUITES_JOB) if "python -m unittest" in step]
        found = [re.search(r"working-directory: \.github/(\S+)", step) for step in suites]
        self.assertNotIn(None, found)
        self.assertEqual(sorted(SUITES), sorted(match.group(1) for match in found))
        self.assertFalse(holds_a_write_grant(text, SUITES_JOB))
        # After the judging job, whatever it concluded, so on a fresh runner no suite runs beside a judge.
        head = job_of(text, SUITES_JOB).split("\n    steps:\n", 1)[0]
        self.assertRegex(head, r"(?m)^    needs: gates$")
        self.assertRegex(head, r"(?m)^    if: \$\{\{ !cancelled\(\) \}\}$")


def granted(workflow_permissions: str | None, job_permissions: str | None, *steps: str) -> str:
    """A workflow of one job, `gate`, with the permissions blocks given, each a block's lines or None for none."""
    head = f"permissions:\n{workflow_permissions}\n" if workflow_permissions is not None else ""
    own = f"    permissions:\n{job_permissions}\n" if job_permissions is not None else ""
    body = "\n".join(f"      - name: step {i}\n{step}" for i, step in enumerate(steps))
    return f"name: Gate\n{head}jobs:\n  gate:\n    runs-on: ubuntu-latest\n{own}    steps:\n{body}\n"


class TheReader(unittest.TestCase):
    """What the order cases lean on, against workflows that are wrong on purpose."""

    SUITE = "        working-directory: .github/commit-gate\n        run: python -m unittest"

    def test_a_suite_in_a_job_whose_token_may_write_is_named(self) -> None:
        for workflow_permissions, job_permissions in (
                (None, "      contents: read\n      statuses: write"),
                ("  statuses: write", None),
                (None, "      # a note\n      checks: write"),
                ("  {}", "      pull-requests: write"),
                # No block anywhere: the repository's default token, which may write.
                (None, None)):
            with self.subTest(workflow=workflow_permissions, job=job_permissions):
                text = granted(workflow_permissions, job_permissions, JUDGES, self.SUITE)
                self.assertEqual(["gate: step 1"], head_code_in_a_writing_job(text))
        inline = granted(None, None, self.SUITE).replace("    steps:", "    permissions: write-all\n    steps:")
        self.assertEqual(["gate: step 0"], head_code_in_a_writing_job(inline))

    def test_a_suite_in_a_job_whose_token_only_reads_is_not_named(self) -> None:
        for workflow_permissions, job_permissions in ((None, "      contents: read"), ("  {}", None),
                                                      ("  statuses: write", "      contents: read"),
                                                      (None, "      # statuses: write\n      contents: read")):
            with self.subTest(workflow=workflow_permissions, job=job_permissions):
                text = granted(workflow_permissions, job_permissions, JUDGES, self.SUITE)
                self.assertEqual([], head_code_in_a_writing_job(text))

    def test_a_writing_job_running_only_judges_is_not_named(self) -> None:
        text = granted(None, "      statuses: write", JUDGES, REPORTS)
        self.assertEqual([], head_code_in_a_writing_job(text))

    def test_a_suite_moved_ahead_of_the_verdicts_is_named(self) -> None:
        suite = "        working-directory: .github/commit-gate\n        run: python -m unittest"
        self.assertEqual(["step 1"], head_code_before_the_verdicts(workflow(JUDGES, suite, REPORTS)))
        self.assertEqual(["step 0"], head_code_before_the_verdicts(workflow(suite, JUDGES, REPORTS)))

    def test_each_spelling_of_head_code_before_the_verdicts_is_named(self) -> None:
        for spelling in ("        run: python -m unittest",
                         "        run: python .github/gate/test_gate.py",
                         "        run: python3 -m pytest",
                         "        run: python3.12 .github/gate/test_gate.py",
                         "        run: bash .github/gate/suite.sh",
                         "        run: sh .github/gate/suite.sh",
                         "        run: source .github/gate/suite.sh",
                         "        run: ./.github/gate/suite.sh",
                         "        run: .github/gate/suite.sh",
                         "        run: |\n          set -e\n          .github/gate/suite.sh",
                         "        uses: ./.github/actions/suite",
                         "        working-directory: .github/gate\n        run: make",
                         # Deny by default: a tool no list spelled is named for not being one of the safe words.
                         "        run: npm test",
                         "        run: node .github/gate/check.mjs",
                         "        run: dotnet test",
                         "        run: pwsh .github/gate/suite.ps1",
                         "        run: make check",
                         "        run: env CI=1 npm test",
                         "        run: git log -1 && npm test",
                         "        run: git log -1 | node",
                         "        run: out=$(npm test)",
                         '        run: echo "$(./tool)"',
                         "        run: echo `make`",
                         "        run: |\n          if true; then\n            npm ci\n          fi",
                         "        run: |\n          for gate in a b; do\n            make \"$gate\"\n          done",
                         "        run: |\n          check() { npm test; }\n          check",
                         # A safe word told to run a program: git through a subcommand, `-c` or an alias, jq
                         # through a program or module file.
                         "        run: git submodule foreach 'npm test'",
                         "        run: git -c alias.t='!npm test' t",
                         "        run: git -C . -c core.pager=make log",
                         "        run: git",
                         "        run: jq -f .github/x.jq",
                         "        run: jq -nrf .github/x.jq",
                         "        run: jq --from-file=.github/x.jq",
                         "        run: jq -L.github -n 'import \"x\" as x; 1'",
                         "        run: jq -n 'import \"x\" as x {search: \"./.github\"}; x::f'",
                         "        run: git fetch --upload-pack='npm test #' .",
                         "        run: git init --template=.github/t d",
                         "        run: git log -1 --format=%B --output=.git/config",
                         "        run: git -C .github/repo diff A B",
                         '        run: git -C "$d" diff A B',
                         "        run: |\n          o=--upload-pack=x\n          git fetch $o origin",
                         "        run: gh alias set --shell t 'npm test'",
                         "        run: gh extension install .",
                         # An argument opening with an expansion whose value may open with `-`: set by the script, a
                         # wrapper's parameters, a substitution, an env key holding text, or one the script writes.
                         '        run: |\n          o=--upload-pack=x\n          git fetch "$o" origin',
                         '        run: |\n          o=-f\n          jq "$o" .github/x.jq',
                         '        run: |\n          take() { git fetch "$@"; }\n          take --upload-pack=x origin',
                         "        run: |\n          take() { git show \"$1\"; }\n          take HEAD",
                         '        run: git fetch "$(echo --upload-pack=x)" origin',
                         '        env:\n          O: --upload-pack=x\n        run: git fetch "$O" origin',
                         '        env:\n          T: ${{ github.event.pull_request.title }}\n        run: git log "$T"',
                         '        env:\n          B: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          B=--output=x\n          git log "$B"',
                         '        run: echo "${{ github.event.pull_request.title }}"',
                         # A glob, a brace list or a tilde the shell expands into words the reader cannot see.
                         "        run: git fetch -q origin *",
                         "        run: git fetch {--upload-pack=x,origin}",
                         "        run: git -C ~/x log",
                         # A `-C` directory read before its one assignment, which an env key of its name answers.
                         '        env:\n          hist: .github/repo\n        run: |\n          git -C "$hist" log\n'
                         '          hist="$RUNNER_TEMP/h"',
                         '        run: |\n          git -C "$hist" log\n          hist="$RUNNER_TEMP/h"',
                         '        env:\n          hist: .github/repo\n        run: |\n          if false; then\n'
                         '            hist="$RUNNER_TEMP/h"\n          fi\n          git -C "$hist" log',
                         # A single-quoted `$` names a directory in the checkout, not the runner's temp directory.
                         "        run: git -C '$RUNNER_TEMP/h' log",
                         "        run: |\n          hist=\"$RUNNER_TEMP/h\"\n          git -C '$hist' log",
                         "        run: cp .github/x.py '$RUNNER_TEMP/x.py'",
                         # A variable git or gh runs a program through, as an env key or the script's own.
                         "        env:\n          GIT_SSH_COMMAND: make\n        run: git fetch -q origin",
                         "        env:\n          GH_CONFIG_DIR: .github\n        run: gh pr view 1",
                         "        run: GIT_EXTERNAL_DIFF=make git diff A B",
                         "        run: BROWSER=make gh pr view 1",
                         # cp writing anywhere but one `.py` file under the runner's temp directory.
                         "        run: cp .github/x /usr/local/bin/git",
                         '        run: cp -r .github/repo "$RUNNER_TEMP/h"',
                         '        run: cp .github/repo/config "$RUNNER_TEMP/h/config"',
                         '        run: cp .github/x.py "$RUNNER_TEMP/../x.py"',
                         '        run: git -C "$RUNNER_TEMP/../x" log',
                         '        run: cp .github/json.py "$RUNNER_TEMP/gate/gate.py" "$RUNNER_TEMP/gate/"',
                         # A name bash sets itself, and a `--arg` that jq takes as the first's value.
                         '        run: |\n          _="$RUNNER_TEMP/h"\n          echo --upload-pack=make\n'
                         '          git fetch "$_" .',
                         '        run: |\n          BASH_REMATCH="$RUNNER_TEMP/h"\n'
                         '          [[ --upload-pack=make =~ .+ ]]\n          git fetch "$BASH_REMATCH" .',
                         "        run: |\n          p='import \"x\" as x {search: \"./.github\"}; x::f'\n"
                         '          jq -n --arg --arg a "$p"',
                         "        env:\n          PATH: .github/bin:/usr/bin\n        run: git log -1",
                         '        run: cp .github/x.py "$RUNNER_TEMP/a.py" "$RUNNER_TEMP/b.py"',
                         # A module beside a judge, which Python imports ahead of the standard library.
                         '        run: cp .github/x.py "$RUNNER_TEMP/gate/json.py"',
                         "        run: cp",
                         # A hook written as a loop variable or a default, and bash's own tracing hooks.
                         "        run: for PATH in .github/bin; do git log -1; done",
                         "        run: |\n          : ${GIT_DIR:=.github/repo}\n          git fetch -q origin",
                         "        run: |\n          PS4='$(npm test)'\n          set -x\n          true",
                         "        env:\n          PS4: $(npm test)\n        run: set -x; true",
                         "        env:\n          SHELLOPTS: xtrace\n        run: true",
                         "        env:\n          BASH_FUNC_git%%: () { npm test; }\n        run: git log -1",
                         # A library the loader or glibc takes from a path the step names.
                         "        env:\n          LD_LIBRARY_PATH: .github/lib\n        run: git log -1",
                         "        run: LD_AUDIT=.github/x.so git log -1",
                         "        env:\n          GCONV_PATH: .github/gconv\n        run: git log -1",
                         # A name set where bash may never run the line, or inside a quoted string.
                         '        run: |\n          if false; then\n            hist="$RUNNER_TEMP/h"\n'
                         '          fi\n          git -C "$hist/.github/repo" diff A B',
                         "        run: |\n          echo '\n          hist=\"$RUNNER_TEMP/h\"\n          '\n"
                         '          git -C "$hist/.github/repo" diff A B',
                         # A runner variable, which bash or the runner sets, however the script sets it.
                         '        run: |\n          if false; then\n            GITHUB_WORKSPACE="$RUNNER_TEMP/w"\n'
                         '          fi\n          git -C "$GITHUB_WORKSPACE/.github/repo" diff A B',
                         "        run: |\n          echo '\n          GITHUB_WORKSPACE=\"$RUNNER_TEMP/w\"\n          '\n"
                         '          git -C "$GITHUB_WORKSPACE/.github/repo" diff A B',
                         # `"$@"` past a word's start still splits, and a jq program held in a variable is unread.
                         "        run: |\n          set -- '' '--upload-pack=npm test #'\n          git fetch \".$@\"",
                         "        run: |\n          y='import \"x\" as x {search: \"./.github\"}; x::f'\n"
                         "          jq -n ' '\"$y\"",
                         '        run: cp ".github/x$@" "$RUNNER_TEMP/gate/gate.py"',
                         # A test word that evaluates an operand's subscript.
                         "        run: [[ 'a[$(npm test)]' -eq 0 ]]",
                         "        run: [ -v 'a[$(npm test)]' ]",
                         "        run: |\n          o=-v\n          [ \"$o\" 'a[$(npm test)]' ]",
                         "        run: |\n          o=-v\n          test ! \"$o\" 'a[$(npm test)]'",
                         "        run: test $o 'a[$(npm test)]'",
                         "        run: |\n          a='!'\n          b=-v\n          [ \"$a\" \"$b\" 'a[$(npm test)]' ]",
                         # A backslash-newline joins the lines, so a `#` after it is inside a word.
                         "        run: |\n          echo a\\\n          #; npm test",
                         # A `#` line inside a quoted string in a run block is the script's, not a comment.
                         '        run: |\n          echo "a\n          #" ; npm test ; echo "\n          b"',
                         # A function stands in for a name only once defined, and a blank line ends a plain run's
                         # command.
                         "        run: |\n          npm test\n          npm() { :; }",
                         '        run: |\n          echo "\n          npm() { :; }"\n          npm test',
                         "        run: |\n          set +e\n          n\\pm() { :; }\n          npm test",
                         "        run: true\n\n          npm test",
                         "        shell: python {0}\n        run: print(1)",
                         "        shell: pwsh\n        run: true",
                         "        uses: './.github/actions/suite'",
                         "        uses: actions/github-script@v7\n        with:\n          script: require('./x.js')()",
                         '        run: echo ""# ; npm test',
                         "        run: git log -1 &&\n          npm test",
                         '        run: cp .github/gate/env "$GITHUB_ENV"',
                         '        run: echo "$GITHUB_WORKSPACE/bin" >> "$GITHUB_PATH"',
                         "        env:\n          NOTE: |\n            run: true\n        run: npm test",
                         "        env:\n          BASH_ENV: .github/gate/env.sh\n        run: true",
                         "        env:\n          PYTHONPATH: .\n        run: true",
                         # A judge path that climbs back into the checkout, or a `$judge` set anywhere but under the
                         # runner's temp directory, is the head's code; so is an isolated read of a program
                         # gates.yml does not run.
                         '        run: python "$RUNNER_TEMP/../x.py"',
                         '        run: |\n          judge=.github/x.py\n          python "$judge"',
                         '        run: python "$judge"',
                         '        run: |\n          judge="$RUNNER_TEMP/../x.py"\n          python "$judge"',
                         "        run: python -I -c 'exec(open(\".github/x.py\").read())'",
                         # `$judge` read before its one assignment, written a second time, set in another form, or
                         # taken from the environment; and the root the judges trust, set by the step.
                         '        run: |\n          python "$judge"\n          judge="$RUNNER_TEMP/a.py"',
                         '        run: |\n          judge="$RUNNER_TEMP/a.py"\n          judge=.github/x.py\n'
                         '          python "$judge"',
                         '        run: |\n          judge="$RUNNER_TEMP/a.py"\n          true; judge=.github/x.py\n'
                         '          python "$judge"',
                         '        run: for judge in .github/x.py; do python "$judge"; done',
                         '        env:\n          judge: .github/x.py\n        run: |\n          python "$judge"\n'
                         '          judge="$RUNNER_TEMP/a.py"',
                         '        run: |\n          RUNNER_TEMP=.github\n          python "$RUNNER_TEMP/x.py"',
                         '        env:\n          RUNNER_TEMP: .github\n        run: python "$RUNNER_TEMP/x.py"',
                         # `printf -v` writes `judge` or the root under a spelling no word count sees, and a hook
                         # variable set in the script reaches a judge or a safe word as its env key would.
                         '        run: |\n          judge="$RUNNER_TEMP/a.py"\n          printf -vjudge .github/x.py\n'
                         '          python "$judge"',
                         '        run: |\n          judge="$RUNNER_TEMP/a.py"\n'
                         "          printf -v ju''dge .github/x.py\n          python \"$judge\"",
                         "        run: |\n          printf -v RUNNER''_TEMP .github\n"
                         '          python "$RUNNER_TEMP/x.py"',
                         '        run: PYTHONPATH=.github python "$RUNNER_TEMP/gate/gate.py"',
                         '        run: |\n          PATH=.github/bin:$PATH\n          git log -1',
                         # A home or git directory the step points into the checkout: Python and git read config there.
                         '        run: HOME=.github python "$RUNNER_TEMP/gate/gate.py"',
                         '        run: GIT_DIR=.github/repo git log -1',
                         '        env:\n          XDG_CONFIG_HOME: .github\n        run: git log -1',
                         "        run: |\n          judge=\"$RUNNER_TEMP/a.py\"\n"
                         "          pr''intf '-v' ju''dge .github/x.py\n          python \"$judge\"",
                         # A redirection writing where a later safe word or judge reads: a config, a `.git` file
                         # pointing into the checkout, the head's text at a judge's path, any text but a base read's.
                         "        run: echo '[alias] l = !npm test' > ~/.gitconfig",
                         '        run: echo "[alias] l = !npm test" > "$HOME/.gitconfig"',
                         '        run: echo "gitdir: $GITHUB_WORKSPACE/.github/repo" > "$RUNNER_TEMP/h/.git"',
                         '        run: git log -1 > "$RUNNER_TEMP/log" 2>&1',
                         '        run: git show HEAD:.github/x.py > "$RUNNER_TEMP/gate/gate.py"',
                         '        env:\n          HEAD_SHA: ${{ github.event.pull_request.head.sha }}\n'
                         '        run: git show "$HEAD_SHA:.github/x.py" > "$RUNNER_TEMP/gate/gate.py"',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          BASE_SHA=HEAD\n'
                         '          git show "$BASE_SHA:.github/x.py" > "$RUNNER_TEMP/gate/gate.py"',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n'
                         '        run: git -C "$RUNNER_TEMP/h" show "$BASE_SHA:x.py" > "$RUNNER_TEMP/gate/gate.py"',
                         '        run: echo x > "$RUNNER_TEMP/gate/gate.py"',
                         '        run: |\n          > "$RUNNER_TEMP/gate/gate.py"',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          echo x > "$RUNNER_TEMP/gate/gate.py"; git show "$BASE_SHA:x"',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          > "$RUNNER_TEMP/gate/gate.py"\n          git show "$BASE_SHA:x"',
                         '        run: git log -1 >& "$RUNNER_TEMP/gate/gate.py"',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n'
                         '        run: git show "$BASE_SHA:x"; > "$RUNNER_TEMP/gate/gate.py"',
                         # A base tree diffed against the checkout, whose text is the head's.
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n'
                         '        run: git diff "$BASE_SHA:" > "$RUNNER_TEMP/gate/gate.py"',
                         # A loop variable set again after its loop.
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          for f in gate.py; do\n            :\n          done\n          f=json.py\n'
                         '          git show "$BASE_SHA:x" > "$RUNNER_TEMP/gate/$f"',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          for f in a; do\n            git show "$BASE_SHA:x"\n'
                         '          done > "$RUNNER_TEMP/gate/gate.py"',
                         # A base read, but beside a judge rather than at its path, or under a name the reader cannot
                         # place.
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n'
                         '        run: git show "$BASE_SHA:x.py" > "$RUNNER_TEMP/gate/json.py"',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n'
                         '        run: git show "$BASE_SHA:x.py" > $RUNNER_TEMP/gate/gate.py',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          for f in *; do\n            git show "$BASE_SHA:$f" > "$RUNNER_TEMP/gate/$f"\n'
                         '          done',
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n'
                         '          f: json.py\n        run: |\n'
                         '          git show "$BASE_SHA:x" > "$RUNNER_TEMP/gate/$f"\n          for f in gate.py; do\n'
                         '            :\n          done',
                         # The step's outputs file under a name the step sets, as an env key or in the script.
                         '        env:\n          GITHUB_OUTPUT: /home/runner/.gitconfig\n'
                         '        run: echo "[alias]" >> "$GITHUB_OUTPUT"',
                         '        run: |\n          GITHUB_OUTPUT=~/.gitconfig\n'
                         '          echo "[alias]" >> "$GITHUB_OUTPUT"',
                         # A base read by a `git` the script defines, which prints the head's file.
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         "          git() { grep '' .github/x.py; }\n"
                         '          git show "$BASE_SHA:x" > "$RUNNER_TEMP/gate/gate.py"',
                         # A loop variable as a middle segment, read before its loop, where it is empty.
                         '        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n'
                         '          git show "$BASE_SHA:x" > "$RUNNER_TEMP/$f/gate.py"\n          for f in gate; do\n'
                         '            :\n          done',
                         # A remote or fetch source in the checkout, or a URL that is not https.
                         '        run: git -C "$RUNNER_TEMP/h" remote add origin ../x',
                         '        env:\n          R: ../x\n        run: git -C "$RUNNER_TEMP/h" remote add origin "$R"',
                         '        run: git -C "$RUNNER_TEMP/h" fetch -q --depth 1 -- ../x main',
                         # A bound over anything but a safe call spelled as gates.yml spells one.
                         "        run: timeout -v 60 npm test",
                         "        run: timeout -v 60 git fetch --upload-pack='npm test #' origin",
                         "        run: timeout -v 60 gh extension exec x",
                         "        run: timeout -v 60 env npm test",
                         "        run: timeout -k 5 60 git fetch -q origin",
                         "        run: |\n          git() { true; }\n          timeout -v 60 git submodule foreach make",
                         # A checkout writing beside a judge, into the checkout, or the whole tree.
                         '        run: git -C "$RUNNER_TEMP/gate" checkout -q FETCH_HEAD -- json.py',
                         "        run: git checkout -q FETCH_HEAD -- payload",
                         '        run: git -C "$RUNNER_TEMP/gate" checkout -q FETCH_HEAD'):
            with self.subTest(spelling=spelling):
                self.assertEqual(["step 1"], head_code_before_the_verdicts(workflow(JUDGES, spelling, REPORTS)))

    def test_a_base_read_or_checkout_into_what_a_judge_is_handed_is_not_named(self) -> None:
        # The drift and locality gates' shapes: each judge reads a map or a payload besides its own file.
        judges = ('        run: python "$RUNNER_TEMP/gate/gate.py" --map "$RUNNER_TEMP/gate/map.yml"'
                  ' --payload "$RUNNER_TEMP/p/payload"')
        base = "        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n"
        for spelling in (base + '          dest="$RUNNER_TEMP/gate"\n          for file in gate.py map.yml; do\n'
                                '            git show "$BASE_SHA:x/$file" > "$dest/$file"\n          done',
                         base + '          git show "$BASE_SHA:x/map.yml" > "$RUNNER_TEMP/gate/map.yml"',
                         '        run: |\n          dest="$RUNNER_TEMP/p"\n'
                         '          git -C "$dest" checkout -q FETCH_HEAD -- payload'):
            with self.subTest(spelling=spelling):
                self.assertEqual([], head_code_before_the_verdicts(workflow(spelling, judges, REPORTS)))
        # The same writes, with the judge handed none of them.
        for spelling in (base + '          dest="$RUNNER_TEMP/gate"\n          for file in gate.py map.yml; do\n'
                                '            git show "$BASE_SHA:x/$file" > "$dest/$file"\n          done',
                         base + '          git show "$BASE_SHA:x/map.yml" > "$RUNNER_TEMP/gate/map.yml"',
                         '        run: |\n          dest="$RUNNER_TEMP/p"\n'
                         '          git -C "$dest" checkout -q FETCH_HEAD -- payload'):
            with self.subTest(spelling=spelling, judge="bare"):
                self.assertEqual(["step 0"], head_code_before_the_verdicts(workflow(spelling, JUDGES, REPORTS)))

    def test_a_base_yaml_beside_a_map_a_judge_is_handed_is_not_named(self) -> None:
        # The locality gate reads its policy beside its map; a base read of YAML there loads nothing. A module there
        # would shadow one the judge beside it imports, and with no map handed the directory is only the judge's.
        judges = '        run: python "$RUNNER_TEMP/gate/gate.py" --map "$RUNNER_TEMP/gate/map.yml"'
        base = "        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n        run: |\n"
        policy = base + '          git show "$BASE_SHA:x/policy.yml" > "$RUNNER_TEMP/gate/policy.yml"'
        self.assertEqual([], head_code_before_the_verdicts(workflow(policy, judges, REPORTS)))
        for spelling, handed in ((base + '          git show "$BASE_SHA:x/json.py" > "$RUNNER_TEMP/gate/json.py"',
                                  judges),
                                 (base + '          git show "$BASE_SHA:x/.git.yml" > "$RUNNER_TEMP/gate/.git.yml"',
                                  judges),
                                 (base + '          git show "$BASE_SHA:x/p.yml" > "$RUNNER_TEMP/other/p.yml"', judges),
                                 (policy, JUDGES)):
            with self.subTest(spelling=spelling, handed=handed is judges):
                self.assertEqual(["step 0"], head_code_before_the_verdicts(workflow(spelling, handed, REPORTS)))

    def test_a_path_run_by_a_nameless_step_is_named(self) -> None:
        text = ("jobs:\n  gates:\n    steps:\n"
                '      - run: python "$RUNNER_TEMP/gate/gate.py"\n      - run: ./.github/gate/suite.sh\n'
                "      - id: verdicts\n        run: true\n")
        self.assertEqual(["- run: ./.github/gate/suite.sh"], head_code_before_the_verdicts(text))

    def test_the_same_code_after_the_verdicts_are_not_named(self) -> None:
        self.assertEqual([], head_code_before_the_verdicts(workflow(JUDGES, REPORTS, "        run: python -m unittest")))

    def test_head_code_beside_a_judge_is_named_on_either_side(self) -> None:
        above = '        run: |\n          python .github/gate/check.py\n          python "$RUNNER_TEMP/gate/gate.py"'
        below = '        run: |\n          python "$RUNNER_TEMP/gate/gate.py"\n          python .github/gate/check.py'
        for step in (above, below):
            with self.subTest(step=step):
                self.assertEqual(["step 0"], head_code_before_the_verdicts(workflow(step, REPORTS)))

    def test_what_runs_nothing_from_the_checkout_is_not_named(self) -> None:
        for spelling in ("        uses: actions/setup-python@v7\n        with:\n          python-version: '3.12'",
                         "        run: python -I -c "
                         "'import json, sys; print(json.load(sys.stdin)[\"harness_commit\"])'",
                         '        run: |\n          judge="$RUNNER_TEMP/comment_gate.py"\n          python "$judge"',
                         "        shell: bash\n        env:\n          GATE: .github/gate/gate.py\n        run: true",
                         "        env:\n          BASE_SHA: ${{ steps.base.outputs.sha }}\n"
                         "        run: git show \"$BASE_SHA:$GATE\" > \"$RUNNER_TEMP/gate/gate.py\"",
                         "        # python -m unittest\n        run: true",
                         "        run: echo 'npm test; make' \"a;b | node\"",
                         '        run: git log -1 >/dev/null 2>&1',
                         # A redirection that reads, or writes the step's outputs.
                         '        run: echo "own=true" >> "$GITHUB_OUTPUT"',
                         '        run: |\n          {\n            echo a=1\n          } >> "$GITHUB_OUTPUT"',
                         '        run: grep -q x <<<"$y" < .harness/manifest.json',
                         '        env:\n          R: https://example.com/r\n'
                         '        run: git -C "$RUNNER_TEMP/h" remote add origin "$R"',
                         "        run: |\n          take() { git show \"HEAD:$1\"; }\n          take x",
                         "        run: true\n          git log -1",
                         '        run: git -C "$RUNNER_TEMP/h" fetch -q --depth 1 -- origin main',
                         '        run: |\n          hist="$RUNNER_TEMP/history"\n          git -C "$hist" init -q',
                         "        run: |\n          for g in a b; do\n            git show \"HEAD:$g\"\n          done",
                         "        run: jq -rs --arg pr 1 '.[]' out.json",
                         # An expansion whose value opens with no `-`: a safe env key, a name set under the runner's
                         # temp directory, one after `--`, or the value jq's `--argjson` takes.
                         '        env:\n          B: ${{ steps.base.outputs.sha }}\n'
                         '        run: git fetch -q origin "$B"',
                         '        env:\n          GATE: .github/gate/gate.py\n        run: |\n'
                         '          out="$RUNNER_TEMP/gate"\n          cp "$GATE" "$out/gate.py"',
                         '        run: cp .github/gate/gate.py "$RUNNER_TEMP/gate/gate.py"',
                         '        run: |\n          sha=$(git log -1 --format=%H)\n'
                         '          git merge-base --is-ancestor -- "$sha" HEAD',
                         "        run: jq -s --argjson pr \"$pr_json\" '$pr + {files: .}' x.json",
                         # A call made again after a pause, as gates.yml makes each of its calls to GitHub.
                         "        run: |\n          for pause in 0 5; do\n            sleep \"$pause\"\n"
                         "            if pr=$(gh pr view 5); then got=yes; fi\n          done",
                         # The same, each try bounded.
                         "        run: |\n          for pause in 0 5; do\n            sleep \"$pause\"\n"
                         "            if pr=$(timeout -v 30 gh pr view 5); then got=yes; fi\n          done",
                         '        run: timeout -v 60 git -C "$RUNNER_TEMP/h" fetch -q --depth 1 -- origin main',
                         '        run: gh pr view "${{ github.event.pull_request.number }}"',
                         # A comment's words are neither writes nor commands.
                         "        run: |\n          # npm test; RUNNER_TEMP=.github\n          true # judge=.github/x.py"):
            with self.subTest(spelling=spelling):
                self.assertEqual([], head_code_before_the_verdicts(workflow(spelling, JUDGES, REPORTS)))

    def test_a_script_the_reader_cannot_place_is_refused(self) -> None:
        for spelling in ("        run: |\n          cat <<EOF\n          npm test\n          EOF",
                         "        run: echo 'unclosed",
                         '        run: echo "$(git log"',
                         "        run: echo $((1 + 2))",
                         '        run: echo "${OUT:-$(npm test)}"',
                         "        run: grep -q ok <(npm test)",
                         "        run: cp >(make) out",
                         "        run: echo $'\\'' ; npm test ; echo $'\\''",
                         "        run: echo `echo \\`npm test\\` `",
                         # A definition whose shell is not the caller's, or that may never run, is not trusted.
                         "        run: ( npm() { :; } ); npm test",
                         "        run: x=$(npm() { :; }); npm test",
                         "        run: false && npm() { :; }; npm test",
                         "        run: if false; then npm() { :; }; fi; npm test",
                         "        run: |\n          if false; then\n            npm() { :; }\n          fi\n"
                         "          npm test",
                         "        run: |\n          false &&\n          npm() { :; }\n          npm test",
                         "        run: |\n          npm() { :; } &\n          npm test",
                         "        run: |\n          npm() { :; } | cat\n          npm test",
                         "        run: |\n          false && # why\n          npm() { :; }\n          npm test",
                         "        run: |\n          if false; then\n            \"fi\"\n"
                         "            npm() { :; }\n          fi\n          npm test",
                         "        run: |\n          npm() ( : )\n          npm test",
                         "        run: |\n          if false; then\n            x=1 fi\n            npm() { :; }\n"
                         "          fi\n          npm test",
                         "        run: |\n          if false; then\n            >/dev/null fi\n"
                         "            npm() { :; }\n          fi\n          npm test",
                         "        run: echo `echo \\\\'; npm test; echo \\\\'`",
                         # A variable's value read as a name or as arithmetic, which runs a subscript it holds.
                         "        run: |\n          x='a[$(npm test)]'\n          : \"${!x}\"",
                         "        run: |\n          x='b[$(npm test)]'\n          : \"${a[x]}\"",
                         "        run: |\n          o='b[$(npm test)]'\n          : \"${x:o}\"",
                         "        run: |\n          y='a[$(npm test)]'\n          : \"${x:-${!y}}\"",
                         "        run: |\n          o='b[$(npm test)]'\n          : \"${@:o}\"",
                         "        run: |\n          x='$(npm test)'\n          : \"${x@P}\"",
                         # `[[` reads `&&`, `||` and a newline as its own up to a bare `]]`, so a split one is not read.
                         "        run: [[ x && echo -eq 'a[$(npm test)]' ]]",
                         "        run: [[ ']]' && echo -eq 'a[$(npm test)]' ]]",
                         "        run: [[ ( x ) && echo -eq 'a[$(npm test)]' ]]",
                         # A quote inside a default, which bash honours where the reader counts braces.
                         "        run: : ${x:-'}'}; npm test #'",
                         "        run: [[ a < b && echo -eq 'a[$(npm test)]' ]]",
                         # An env key the reader cannot place, which could shadow a safe key above it.
                         '        env:\n          "B": --upload-pack=make\n        run: git fetch -q . "$B"',
                         '        env: {B: --upload-pack=make}\n        run: git fetch -q . "$B"',
                         '        env:\n           B: --upload-pack=make\n        run: git fetch -q . "$B"',
                         # Bash closes backticks before it reads a comment inside them.
                         "        run: |\n          echo `#` ; npm test ; echo `\n          `",
                         "        run: |\n          echo `#` ; RUNNER_TEMP=.github ; echo `\n          `\n"
                         '          python "$RUNNER_TEMP/x.py"'):
            with self.subTest(spelling=spelling), self.assertRaises(ValueError):
                head_code_before_the_verdicts(workflow(spelling, JUDGES, REPORTS))

    def test_the_reader_finds_the_commands_the_workflow_runs(self) -> None:
        # The order case above passes on a reader that finds nothing, so its subject is checked here.
        steps = workflow_steps()
        found = {word for step in steps[:verdicts_at(steps) + 1] if (script := run_script(step))
                 for word in (unbounded(command)[0] for command in commands(script))}
        self.assertLessEqual({"git", "gh", "jq", "mkdir", "python"}, found)

    def test_the_reader_finds_the_writes_the_workflow_makes(self) -> None:
        # The order case passes on a reader that drops every redirection or argument a judge is handed, so the writes
        # and the inputs it reads are checked here.
        steps = workflow_steps()
        ahead = steps[:verdicts_at(steps) + 1]
        targets: list[list] = []
        for script in (uncommented(script) for step in ahead if (script := run_script(step))):
            commands(script, targets=targets)
        writes = {target for op, target, command in targets if ">" in op}
        self.assertLessEqual({"/dev/null", LEADS + "$GITHUB_OUTPUT", LEADS + "$judge", LEADS + "$dest/$file",
                              LEADS + "$RUNNER_TEMP/commit-gate/commit_gate.py"}, writes)
        self.assertLessEqual({"$RUNNER_TEMP/locality-gate/classes.yml", "$RUNNER_TEMP/harness-payload/payload"},
                             judge_inputs(ahead))

    def test_a_workflow_with_no_verdicts_two_or_no_judge_ahead_is_refused(self) -> None:
        commented = '        run: |\n          # python "$RUNNER_TEMP/gate/gate.py"\n          true'
        for steps in ((JUDGES,), (JUDGES, REPORTS, REPORTS), (REPORTS, JUDGES), (commented, REPORTS)):
            with self.subTest(steps=steps), self.assertRaises(ValueError):
                head_code_before_the_verdicts(workflow(*steps))

    def test_a_second_jobs_steps_are_not_read_as_the_first_jobs(self) -> None:
        second = "  other:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python -m unittest\n"
        self.assertEqual([], head_code_before_the_verdicts(workflow(JUDGES, REPORTS) + second))
        self.assertEqual(["- run: python -m unittest"], [name_of(step) for step in steps_of(
            workflow(JUDGES, REPORTS) + second, "other") if runs_head_code(step)])

    def test_a_hook_in_the_workflow_or_job_env_is_named(self) -> None:
        clean = workflow(JUDGES, REPORTS)
        for text in (clean.replace("name: Gate\n", "name: Gate\nenv:\n  BASH_ENV: .github/x.sh\n"),
                     clean.replace("    runs-on:", "    env:\n      PYTHONPATH: .\n    runs-on:"),
                     clean.replace("    runs-on:", "    env:\n      PATH: .github/bin\n    runs-on:"),
                     clean.replace("    runs-on:", "    defaults:\n      run:\n        shell: python {0}\n"
                                   "    runs-on:")):
            with self.subTest(text=text):
                self.assertEqual(["the workflow or job env"], head_code_before_the_verdicts(text))
        self.assertEqual([], head_code_before_the_verdicts(clean))

    def test_a_job_that_is_not_there_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            head_code_before_the_verdicts(workflow(JUDGES, REPORTS), "other")


if __name__ == "__main__":
    unittest.main()
