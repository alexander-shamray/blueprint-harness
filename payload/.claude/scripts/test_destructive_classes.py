"""The table of destructive classes in `docs/harness-boundaries.md`, held.

*Destructive classes* says what is checked. A new *Refused by* value is one
`REFUSERS` entry, returning `None` if refused, else the reason, and its prose.
"""

import ast
import contextlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from review_helpers import sign_nothing

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[1]
DOC = ROOT / "docs" / "harness-boundaries.md"
BASE = ROOT / ".harness" / "settings.base.json"
HOOKS = ROOT / ".claude" / "hooks"

SECTION = "## Destructive classes"
COLUMNS = ["Class", "Example", "Refused by", "Test"]
# Well under the harness's 60 seconds, far over what one verdict takes.
HOOK_TIMEOUT = 20


class Row:
    """One row of the table, its cells with the backticks taken off."""

    def __init__(self, klass, example, refused_by, test):
        self.klass = klass
        self.example = example
        self.refused_by = refused_by
        self.test = test

    def __repr__(self):
        return f"Row({self.klass!r}, {self.example!r}, {self.refused_by!r})"


def parse_table(text):
    """The rows of the table under `## Destructive classes`, or `[]`."""
    lines = text.splitlines()
    try:
        start = lines.index(SECTION)
    except ValueError:
        return []
    rows = []
    header_seen = False
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        if not line.startswith("|"):
            continue
        cells = [cell.strip().strip("`").strip()
                 for cell in line.strip().strip("|").split(" | ")]
        if cells == COLUMNS:
            header_seen = True
            continue
        if not header_seen or set(line) <= set("|-: "):
            continue
        if len(cells) != len(COLUMNS):
            raise AssertionError(f"a row of {len(cells)} cells: {line}")
        rows.append(Row(*cells))
    return rows


def _regex(text):
    """`text` as a regex in which a run of `*` matches any run."""
    return "".join(".*" if part.startswith("*") else re.escape(part)
                   for part in re.split(r"(\*+)", text) if part)


def deny_matches(rule, command):
    """Whether the permission `rule` matches `command`.

    `Bash(x:*)` matches `x` and `x …`; a `*` inside any run; no `:*`, whole.
    `Edit(glob)` matches `Edit(<path>)`, `./` off both, a leading `/` off the rule, `*` and `**` any run.
    """
    name, _, rest = rule.partition("(")
    body = rest[:-1]
    if name == "Edit":
        if not (command.startswith("Edit(") and command.endswith(")")):
            return False
        path = command[len("Edit("):-1].removeprefix("./")
        glob = body.removeprefix("./") if body.startswith("./") else body.removeprefix("/")
        return re.fullmatch(_regex(glob), path) is not None
    if name != "Bash":
        return False
    if body.endswith(":*"):
        pattern = _regex(body[:-2]) + r"(?:\s.*)?"
    else:
        pattern = _regex(body)
    return re.fullmatch(pattern, command, re.DOTALL) is not None


def base_denies():
    with open(BASE, encoding="utf-8") as handle:
        return json.load(handle)["permissions"]["deny"]


def _refused_by_deny(row):
    if any(deny_matches(rule, row.example) for rule in base_denies()):
        return None
    return "no base deny matches it"


def _verdict(hook, event, project):
    """The hook's refusal reason, `None` for admitted; asserts the protocol."""
    result = subprocess.run(
        [sys.executable, str(HOOKS / hook)],
        input=json.dumps(event), capture_output=True, text=True,
        encoding="utf-8", timeout=HOOK_TIMEOUT,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)},
    )
    if result.returncode != 0:
        return f"the hook crashed ({result.returncode}): {result.stderr[-200:]}"
    if not result.stdout.strip():
        return None
    decision = json.loads(result.stdout)["hookSpecificOutput"]
    if decision["permissionDecision"] != "deny":
        return f"decision {decision['permissionDecision']!r}, not deny"
    return "refused"


def _refused_by_git_argv(row):
    event = {"hook_event_name": "PreToolUse", "cwd": str(ROOT),
             "tool_name": "Bash", "tool_input": {"command": row.example}}
    verdict = _verdict("guard-git-argv.py", event, ROOT)
    return None if verdict == "refused" else verdict or "the hook admitted it"


# Links the scratch checkout holds under `linked/`, each to the control surface
# an `Edit(linked/<name>/…)` example spells its way into.
EDIT_LINKS = {
    "scripts": ".claude/scripts",
    "commands": ".claude/commands",
    "agents": ".claude/agents",
    "hooks": ".claude/hooks",
    "skills": ".claude/skills",
    "claude": ".claude",
    "remember": ".remember",
}


def _link(target, linkpath):
    try:
        os.symlink(target, linkpath, target_is_directory=True)
    except (OSError, NotImplementedError):
        from _winapi import CreateJunction
        CreateJunction(target, linkpath)


@contextlib.contextmanager
def scratch_checkout():
    """A scratch checkout whose `linked/<name>` links reach `EDIT_LINKS`."""
    # Its cleanup does not follow a link, so the link goes and the tree it
    # points into stays inside the scratch root.
    with tempfile.TemporaryDirectory(prefix="destructive-root-") as root:
        os.makedirs(os.path.join(root, ".git"))
        os.makedirs(os.path.join(root, "linked"))
        for name, target in EDIT_LINKS.items():
            real = os.path.join(root, *target.split("/"))
            os.makedirs(real, exist_ok=True)
            _link(real, os.path.join(root, "linked", name))
        yield root


def _refused_by_edit_target(row):
    match = re.fullmatch(r"(Edit|Write)\((.+)\)", row.example)
    if match is None:
        return "an example for this hook is spelled `Edit(<path>)`"
    with scratch_checkout() as root:
        event = {"hook_event_name": "PreToolUse", "cwd": root,
                 "tool_name": match.group(1),
                 "tool_input": {"file_path": match.group(2)}}
        verdict = _verdict("guard-edit-target.py", event, root)
    return None if verdict == "refused" else verdict or "the hook admitted it"


@contextlib.contextmanager
def crlf_checkout():
    """A scratch git checkout tracking `crlf.txt`, which holds CRLF endings."""
    # Its cleanup clears the read-only bit git sets on an object, which
    # `rmtree` would stop at on Windows and leave the directory behind.
    with tempfile.TemporaryDirectory(prefix="destructive-crlf-") as root:
        with open(os.path.join(root, "crlf.txt"), "wb") as handle:
            handle.write(b"one\r\ntwo\r\n")
        for arguments in (["init", "-q"],
                          ["-c", "core.autocrlf=false", "add", "crlf.txt"]):
            subprocess.run(["git", "-C", root, *arguments], check=True,
                           capture_output=True, timeout=HOOK_TIMEOUT)
        yield root


def sed_guard():
    """The hook as a module: run as a process it judges on Windows alone."""
    spec = importlib.util.spec_from_file_location(
        "guard_sed_crlf", HOOKS / "guard-sed-crlf.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _refused_by_sed_crlf(row):
    with crlf_checkout() as root:
        event = {"hook_event_name": "PreToolUse", "cwd": root,
                 "tool_name": "Bash", "tool_input": {"command": row.example}}
        reason = sed_guard().offence(event, strips_cr=True)
    return None if reason else "the hook admitted it"


def _backstop(row):
    """A server-side row is checked by `ruleset-check`, not here."""
    if row.test != "ruleset-check":
        return "a `ruleset` row names `ruleset-check` as its test"
    return None


HELPER_TEST = "test_main_is_refused_however_it_is_spelled"


def suite_of(row):
    """The suite file a row's *Test* names: a `helper` row's part before `::`."""
    if row.refused_by == "helper":
        return row.test.partition("::")[0]
    return row.test


def _refused_by_helper(row):
    """A helper's refusal of `main` is held by its own suite, not run here."""
    match = re.fullmatch(r"bash \.claude/scripts/([\w-]+\.sh)(?: .*)?", row.example)
    if match is None:
        return "a `helper` row's example is spelled `bash .claude/scripts/<helper>.sh …`"
    script = match.group(1)
    if not (SCRIPTS / script).is_file():
        return f"no helper {script} beside this suite"
    suite = "test_" + script[:-len(".sh")].replace("-", "_") + ".py"
    if row.test != f"{suite}::{HELPER_TEST}":
        return f"a `helper` row's test is `{suite}::{HELPER_TEST}`"
    if not (SCRIPTS / suite).is_file():
        return f"no suite {suite} beside this one"
    tree = ast.parse((SCRIPTS / suite).read_text(encoding="utf-8"))
    if not any(isinstance(node, ast.FunctionDef) and node.name == HELPER_TEST
               for node in ast.walk(tree)):
        return f"{suite} defines no {HELPER_TEST}"
    return None


# What a `rescue` row's example leaves behind: the tree's modified and untracked file, the same in every place a
# class saves from. Built once a run, since the hook only reads the checkout and never runs the command.
MODIFIED = "one\nmodified\n"
UNTRACKED = "new\n"
_RESCUE_CHECKOUT = []


def _git(root, *arguments, check=True):
    done = subprocess.run(["git", "-C", root, *arguments], capture_output=True, encoding="utf-8",
                          timeout=HOOK_TIMEOUT)
    if check and done.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)}: {done.stderr}")
    return done.stdout.strip()


def _dirty(root):
    with open(os.path.join(root, "tracked.txt"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(MODIFIED)
    with open(os.path.join(root, "untracked.txt"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(UNTRACKED)


def rescue_checkout():
    """A checkout whose tree, branches `feature` and `other`, remote-tracking refs, stash and linked worktree each
    hold a modified `tracked.txt` and an `untracked.txt`."""
    if _RESCUE_CHECKOUT:
        return _RESCUE_CHECKOUT[0].name
    holder = tempfile.TemporaryDirectory(prefix="destructive-rescue-")
    root = holder.name
    _git(root, "init", "-q", "-b", "main")
    for setting in ("user.name=t", "user.email=t@example.invalid", "core.autocrlf=false", "commit.gpgsign=false"):
        _git(root, "config", *setting.split("=", 1))
    with open(os.path.join(root, ".gitignore"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(".claude/worktrees/\n")
    with open(os.path.join(root, "tracked.txt"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("one\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "feature")
    _dirty(root)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "both files")
    tip = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "main")
    _git(root, "branch", "other", tip)
    for ref in ("refs/remotes/origin/feature", "refs/remotes/origin/main"):
        _git(root, "update-ref", ref, tip)
    # Staged first, so the entry's tree holds the untracked file as well as the modified one.
    _dirty(root)
    _git(root, "add", "-A")
    _git(root, "stash", "push", "-q", "-m", "both files")
    _git(root, "worktree", "add", "-q", "--detach", ".claude/worktrees/x", "main")
    _dirty(os.path.join(root, ".claude", "worktrees", "x"))
    _dirty(root)
    _RESCUE_CHECKOUT.append(holder)
    return root


def _refused_by_rescue(row):
    """`None` when the hook, fed the example, decides nothing and leaves a rescue commit holding both files."""
    root = rescue_checkout()
    event = {"hook_event_name": "PreToolUse", "cwd": root, "tool_name": "Bash",
             "tool_input": {"command": row.example}}
    try:
        verdict = _verdict("rescue-snapshot.py", event, root)
        refs = _git(root, "for-each-ref", "--format=%(refname)", "refs/rescue/").split()
        if verdict is not None:
            return f"the hook decided rather than saving: {verdict}"
        if not refs:
            return "the hook left no refs/rescue/* ref"
        for ref in refs:
            names = set(_git(root, "ls-tree", "-r", "--name-only", ref).split())
            if not {"tracked.txt", "untracked.txt"} <= names:
                return f"{ref} holds {sorted(names)}, not both files"
            if _git(root, "show", f"{ref}:tracked.txt") != MODIFIED.strip():
                return f"{ref} holds tracked.txt without its modification"
        return None
    finally:
        for ref in _git(root, "for-each-ref", "--format=%(refname)", "refs/rescue/").split():
            _git(root, "update-ref", "-d", ref)


REFUSERS = {
    "deny": _refused_by_deny,
    "guard-git-argv": _refused_by_git_argv,
    "guard-edit-target": _refused_by_edit_target,
    "guard-sed-crlf": _refused_by_sed_crlf,
    "ruleset": _backstop,
    "helper": _refused_by_helper,
    "rescue": _refused_by_rescue,
}


def refusal_problem(row):
    """`None` when the row's example is refused where it says, else why."""
    refuser = REFUSERS.get(row.refused_by)
    if refuser is None:
        return f"unknown Refused by {row.refused_by!r}"
    return refuser(row)


def table():
    return parse_table(DOC.read_text(encoding="utf-8"))


class DestructiveClasses(unittest.TestCase):
    def setUp(self):
        super().setUp()
        sign_nothing(self)

    def test_the_table_is_read(self):
        rows = table()
        self.assertGreaterEqual(
            len(rows), 15,
            f"{SECTION} parsed to {len(rows)} rows: renamed or emptied?")
        self.assertLessEqual(
            {row.refused_by for row in rows}, set(REFUSERS))

    def test_every_base_deny_has_a_row(self):
        examples = [row.example for row in table()
                    if row.refused_by == "deny"]
        missing = [rule for rule in base_denies()
                   if not any(deny_matches(rule, e) for e in examples)]
        self.assertEqual(
            [], missing,
            f"base deny entries with no `deny` row in {SECTION}")

    def test_every_row_is_refused(self):
        problems = []
        for row in table():
            problem = refusal_problem(row)
            if problem is not None:
                problems.append(f"{row.klass}: `{row.example}` "
                                f"({row.refused_by}): {problem}")
        self.assertEqual([], problems)

    def test_every_row_names_a_suite_that_exists(self):
        missing = [f"{row.klass}: {row.test}" for row in table()
                   if row.refused_by != "ruleset"
                   and not (SCRIPTS / suite_of(row)).is_file()]
        self.assertEqual([], missing)

    def test_each_helper_has_its_row(self):
        # The relaxation is bounded by these refusals, so a helper whose row
        # went missing is a boundary nobody reads.
        examples = {row.example for row in table() if row.refused_by == "helper"}
        self.assertLessEqual(
            {"bash .claude/scripts/git-push-force.sh",
             "bash .claude/scripts/git-trailer-pr.sh 7",
             "bash .claude/scripts/git-branch-drop.sh main"}, examples)

    def test_a_helper_row_must_name_a_test_its_suite_defines(self):
        helper = "bash .claude/scripts/git-branch-drop.sh main"
        suite = "test_git_branch_drop.py"
        self.assertIsNone(refusal_problem(
            Row("control", helper, "helper", f"{suite}::{HELPER_TEST}")))
        for test in (f"{suite}::test_no_such_test",
                     f"test_git_push_force.py::{HELPER_TEST}",
                     suite,
                     f"test_no_such_suite.py::{HELPER_TEST}"):
            with self.subTest(test=test):
                self.assertIsNotNone(refusal_problem(Row("planted", helper, "helper", test)))
        self.assertIsNotNone(refusal_problem(Row(
            "planted", "bash .claude/scripts/no-such-helper.sh", "helper",
            f"test_no_such_helper.py::{HELPER_TEST}")))
        self.assertIsNotNone(refusal_problem(Row(
            "planted", "git branch -D main", "helper", f"{suite}::{HELPER_TEST}")))

    def test_a_planted_unrefused_row_fails(self):
        for layer in ("guard-git-argv", "deny"):
            planted = Row("planted", "git status", layer, "none")
            self.assertIsNotNone(
                refusal_problem(planted),
                f"a `git status` row passed as refused by {layer}")
        self.assertIsNotNone(refusal_problem(
            Row("planted", "Edit(linked/chapter.md)", "guard-edit-target",
                "none")))
        # `--binary` keeps the CR, so the hook admits it on this very file.
        self.assertIsNotNone(refusal_problem(
            Row("planted", "sed --binary -i s/one/uno/ crlf.txt",
                "guard-sed-crlf", "none")))
        # A form that loses nothing writes no ref, and neither does one the hook does not read.
        for command in ("git reset --soft HEAD", "git clean -n", "git branch --list"):
            self.assertIsNotNone(refusal_problem(Row("planted", command, "rescue", "none")), command)

    def test_every_rescue_row_names_a_class_the_hook_saves(self):
        # The subject is the table: a `rescue` row is the class the base no longer denies, so each one is checked
        # against the hook, and every row the owner's decision moved is among them.
        examples = {row.example for row in table() if row.refused_by == "rescue"}
        self.assertLessEqual({"git reset --hard origin/main", "git clean -fdx", "git branch -D feature",
                              "git worktree remove -f .claude/worktrees/x", "git push --force origin feature",
                              "git push --delete origin feature"}, examples)

    def test_the_list_grant_is_denied_only_where_git_would_change_a_branch(self):
        # What each form does is run here, so the deny's shape rests on git and
        # not on a reading of its help: the grant admits both columns as a prefix.
        rule = "Bash(git branch --list *--no-l*)"
        self.assertIn(rule, base_denies())
        with tempfile.TemporaryDirectory(prefix="destructive-list-") as root:
            def git(*arguments):
                return subprocess.run(["git", "-C", root, *arguments], capture_output=True,
                                      encoding="utf-8", timeout=HOOK_TIMEOUT)

            def changes(form):
                before = git("for-each-ref", "refs/heads", "--format=%(refname) %(objectname)").stdout
                done = git(*form.split()[1:])
                after = git("for-each-ref", "refs/heads", "--format=%(refname) %(objectname)").stdout
                return before != after, done
            git("init", "-q", "-b", "main", ".")
            for setting in ("user.email=t@example.invalid", "user.name=t"):
                git("config", *setting.split("="))
            git("commit", "-q", "--allow-empty", "-m", "one")
            for name in ("a", "b", "c", "d"):
                git("branch", name)
            for form in ("git branch --list --no-list -D a", "git branch --list --no-l -D b",
                         "git branch --list --no-list made", "git branch --list --no-list -m c renamed"):
                with self.subTest(form=form):
                    self.assertTrue(deny_matches(rule, form))
                    self.assertTrue(changes(form)[0], form)
            for form in ("git branch --list d", "git branch --list -v", "git branch --list --no-merged",
                         "git branch --list --no-color", "git branch --list --no-column"):
                with self.subTest(form=form):
                    self.assertFalse(deny_matches(rule, form))
                    moved, done = changes(form)
                    self.assertFalse(moved, form)
                    self.assertEqual(0, done.returncode, done.stderr)
            # List mode still on, a mutating flag is git's usage error: it needs no rule.
            for form in ("git branch --list -D d", "git branch --list -u main d"):
                with self.subTest(form=form):
                    moved, done = changes(form)
                    self.assertFalse(moved, form)
                    self.assertNotEqual(0, done.returncode)

    def test_deny_matches_follows_the_prefix_semantics(self):
        self.assertTrue(deny_matches("Bash(git clean:*)", "git clean"))
        self.assertTrue(deny_matches("Bash(git clean:*)", "git clean -fd"))
        self.assertFalse(deny_matches("Bash(git clean:*)", "git cleanup"))
        self.assertTrue(deny_matches("Bash(git *--exec*)", "git log --exec=x"))
        self.assertFalse(deny_matches("Bash(git branch)", "git branch -D x"))
        self.assertTrue(deny_matches("Edit(./.claude/hooks/**)",
                                     "Edit(.claude/hooks/x.py)"))
        self.assertFalse(deny_matches("Edit(.claude/hooks/**)",
                                      "Edit(docs/x.md)"))
        self.assertTrue(deny_matches("Edit(/.harness/**)",
                                     "Edit(.harness/config.json)"))
        self.assertFalse(deny_matches("Edit(/.harness/**)",
                                      "Edit(payload/.harness/config.json)"))
        self.assertFalse(deny_matches("Edit(//notes/**)", "Edit(notes/x.md)"))


if __name__ == "__main__":
    unittest.main()
