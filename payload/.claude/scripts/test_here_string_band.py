"""What Git Bash 5.2 gets wrong in a shell script: a here-string of about 64 KiB hangs (docs/harness/pitfalls.md).

Each rule is a walk, so a script added later with `cmd <<<"$list"`, a tool fed by a process substitution or a range
that follows the locale fails it. The list helpers also run on a stub `gh` printing 65,541 bytes, the size that hung."""

import json
import os
import re
import subprocess
import textwrap
import unittest
from pathlib import Path

from dispatch_board import run_bounded
from review_helpers import BASH, GIT, HOOKS, SCRIPTS, setUpModule, temp_root  # noqa: F401

# The scripts that held a here-string when the rule was set, so a walk that stops reaching them fails.
REWRITTEN = (
    "gh-issue-create.sh",
    "gh-issue-harness.sh",
    "gh-issue-list.sh",
    "gh-issue-owned.sh",
    "gh-label-ensure.sh",
    "gh-pr-merge.sh",
    "git-branch-drop.sh",
    "git-rebase-onto-main.sh",
    "git-trailer-pr.sh",
    "git-worktree-detach.sh",
    "git-worktree-fork.sh",
    "git-worktree-remove.sh",
    "main-red-open.sh",
    "pr-for-branch.sh",
    "pr-locality.sh",
    "sweep-slices.sh")
# A skill's bash, which no `.sh` glob under scripts or hooks reaches: `cbx` by its shebang, `gate.sh` by its name.
SKILL_SCRIPTS = ("cbx", "gate.sh")
# `<<<` outside a comment; `<<` and `<<-` are heredocs, which bash writes to a file once they pass a pipe's size.
HERE_STRING = re.compile(r"^(?!\s*#).*<<<")
# The byte count of the list `gh-issue-list.sh` read the night it hung.
HUNG_AT = 65_541
LIMIT = 60


def is_bash(path):
    if path.suffix == ".sh":
        return True
    with path.open("rb") as handle:
        first = handle.readline()
    return first.startswith(b"#!") and b"sh" in first.split(b"/")[-1]


def shell_scripts():
    skills = (path for path in SCRIPTS.parent.glob("skills/*/scripts/*") if path.is_file() and is_bash(path))
    return sorted([*(path for root in (SCRIPTS, HOOKS) for path in root.glob("*.sh")), *skills])


def here_strings(text):
    return [n for n, line in enumerate(text.splitlines(), 1) if HERE_STRING.match(line)]


def issue_list(size):
    """A JSON list of issues exactly `size` bytes long, as `gh issue list --json number,title,state,labels` prints."""
    empty = json.dumps([{"number": 1, "title": "", "state": "OPEN", "labels": []}], separators=(",", ":"))
    return empty.replace('"title":""', '"title":"' + "x" * (size - len(empty)) + '"')


class NoHereString(unittest.TestCase):
    def test_no_shell_script_feeds_a_here_string(self):
        offenders = {path.name: lines for path in shell_scripts()
                     if (lines := here_strings(path.read_text(encoding="utf-8")))}
        self.assertEqual({}, offenders, "feed it as docs/harness/pitfalls.md's two entries on Git Bash input say")

    def test_the_walk_reaches_every_rewritten_script(self):
        reached = {path.name for path in shell_scripts()}
        self.assertEqual(set(), set(REWRITTEN + SKILL_SCRIPTS) - reached)

    def test_the_pattern_catches_a_here_string_and_passes_a_heredoc(self):
        self.assertEqual([2, 3], here_strings('x=1\njq length <<<"$list"\ndone <<< "$rows"\n'))
        self.assertEqual([], here_strings("# cmd <<<\"$x\" hangs\ncat <<'EOF'\nbody\nEOF\ncat <<-EOF\nEOF\n"))


# Each `< <(` outside a comment is judged by the command segment in front of it, the text after the last `;`, `|`,
# `&`, `(`, `do` or `then`: the shell reads it when that segment is the builtin `read` (after any assignments) or
# the `done` of a loop.
PROCESS_SUBSTITUTION = re.compile(r"<\s*<\(")
SEGMENT_BREAK = re.compile(r"[;|&(]|\bdo\b|\bthen\b")
SHELL_READS = re.compile(r"^\s*(\w+=\S*\s+)*(read(\s|$)|done\s*$)")


def tools_fed_by_process_substitution(text):
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        for match in PROCESS_SUBSTITUTION.finditer(line):
            if not SHELL_READS.match(SEGMENT_BREAK.split(line[:match.start()])[-1]):
                found.append(n)
                break
    return found


class NoToolFedByProcessSubstitution(unittest.TestCase):
    """Git Bash reported such a tool as `Child exited` on a loaded Windows runner.

    Only the shell's own `read` may take the form. The cases beside each script prove what a dead tool does there; this
    walk is the one that proves a site was moved, and covers a script added later.
    """

    def test_no_shell_script_feeds_a_tool_by_process_substitution(self):
        offenders = {path.name: lines for path in shell_scripts()
                     if (lines := tools_fed_by_process_substitution(path.read_text(encoding="utf-8")))}
        self.assertEqual({}, offenders, "judge it in bash or pipe it, as docs/harness/pitfalls.md's entry says")

    def test_the_pattern_catches_a_tool_and_passes_the_shells_own_read(self):
        self.assertEqual(
            [1, 3, 4, 5, 6],
            tools_fed_by_process_substitution(
                'count=$(jq length < <(printf x) | tr -d y)\ndone < <(printf x)\n  grep -q a < <(printf x)\n'
                'read -r a < <(x); jq . < <(y)\nwhile read -r l; do grep -c . < <(printf "$l"); done\n'
                'read-config < <(printf x)\n'))
        self.assertEqual(
            [],
            tools_fed_by_process_substitution(
                'IFS=, read -r -a a < <(printf x)\n  done < <(printf "$m")\n# jq length < <(printf x)\n'))


# A letter or digit range in a bracket expression that `=~` matches with, outside a comment, on its own line or in a
# variable it names; and the assignment that makes it C's, for the rest of the script or `local` to the function that
# matches.
RANGE = r"\[[^]]*(?:[a-z]-[a-z]|[A-Z]-[A-Z]|[0-9]-[0-9])"
RANGE_MATCH = re.compile(rf"^(?!\s*#).*=~.*{RANGE}")
# Every name assigned ahead of a range on its line: a value's end is bash's to parse, and one name too many is harmless.
ASSIGNED = re.compile(rf"\b(\w+)=(?=.*{RANGE})")
NAMED_MATCH = re.compile(r"^(?!\s*#).*=~\s*\$\{?(\w+)")
C_LOCALE = re.compile(r"^LC_ALL=C\s*(?:#.*)?$")
C_LOCAL = re.compile(r"^\s+local\s(?:.*\s)?LC_ALL=C(?:\s|$)")
# The scripts that held one when the rule was set, so a walk that stops reaching them fails.
RANGED = (
    "commit-form.sh",
    "dependabot-own.sh",
    "gh-issue-create.sh",
    "gh-issue-harness.sh",
    "gh-issue-suppresses.sh",
    "gh-issue-text.sh",
    "gh-pr-body.sh",
    "gh-pr-dependabot-rerun.sh",
    "gh-pr-merge.sh",
    "git-branch-create.sh",
    "git-branch-drop.sh",
    "git-push-url.sh",
    "git-rebase-onto-main.sh",
    "git-rescue.sh",
    "git-revert-pr.sh",
    "git-reword-pr.sh",
    "git-stage-hunks.sh",
    "git-switch-existing.sh",
    "git-sync-head-drop.sh",
    "git-trailer-pr.sh",
    "git-worktree-detach.sh",
    "git-worktree-fork.sh",
    "git-worktree-remove.sh",
    "git-worktree-sync.sh",
    "pr-checks.sh",
    "pr-closure-input.sh",
    "pr-dependabot-list.sh",
    "pr-for-branch.sh",
    "pr-main-checks.sh",
    "pr-state.sh",
    "sweep-mark.sh")
UPPER = "A" * 40
SYNC_UPPER = "chore/harness-sync-AAAAAAA"
SUPERSCRIPT = "1\u00b2"


def ranges(text):
    """(line, whether the locale is C's there) for every range the script matches with."""
    found, script, function = [], False, False
    held = {name for line in text.splitlines() if not line.lstrip().startswith("#")
            for name in ASSIGNED.findall(line)}
    for n, line in enumerate(text.splitlines(), 1):
        script = script or bool(C_LOCALE.match(line))
        function = line != "}" and (function or bool(C_LOCAL.match(line)))
        named = NAMED_MATCH.match(line)
        if RANGE_MATCH.match(line) or (named and named[1] in held):
            found.append((n, script or function))
    return found


class NoRangeFollowsTheLocale(unittest.TestCase):
    """Under `en_US.UTF-8` Git Bash's `[a-f]` admits upper case, its `[A-Za-z]` an accent and its `[0-9]` a superscript.
    On a host without that locale the helper cases pass whatever the scripts say, and the walk is what holds."""

    def test_every_range_is_matched_in_the_c_locale(self):
        offenders = {path.name: lines for path in shell_scripts()
                     if (lines := [n for n, fixed in ranges(path.read_text(encoding="utf-8")) if not fixed])}
        self.assertEqual({}, offenders, "set LC_ALL=C first, as docs/harness/pitfalls.md's entry on ranges says")

    def test_the_walk_sees_the_range_in_every_script_that_held_one(self):
        seen = {path.name for path in shell_scripts() if ranges(path.read_text(encoding="utf-8"))}
        self.assertEqual(set(), set(RANGED) - seen)

    def test_the_pattern_tells_a_fixed_range_from_a_bare_one(self):
        match = '[[ "$1" =~ ^[0-9a-f]{40}$ ]]\n'
        self.assertEqual([(1, False)], ranges(match + "LC_ALL=C\n"))
        self.assertEqual([(2, False)], ranges("LC_ALL=C sort rows\n" + match))
        self.assertEqual([(2, True)], ranges("LC_ALL=C  # why\n" + match))
        self.assertEqual([(3, True), (5, False)], ranges("f() {\n  local a=1 LC_ALL=C\n  " + match + "}\n" + match))
        self.assertEqual([(1, False)], ranges('[[ "$1" =~ ^[1-9][0-9]*$ ]]\n# [[ "$1" =~ ^[a-f]$ ]]\n'))
        self.assertEqual([], ranges('[[ "$1" =~ ^[0123456789]+$ ]]\n'))

    def test_a_range_held_in_a_variable_is_seen_where_it_is_matched(self):
        held = "hex='^[0-9a-f]{40}$'\n" + '[[ "$1" =~ $hex ]]\n'
        self.assertEqual([(2, False)], ranges(held))
        self.assertEqual([(3, True)], ranges("LC_ALL=C\n" + held))
        for before in ("open='' ", "local a=1 ", "a=1; ", "a=1;"):
            self.assertEqual([(2, False)], ranges(before + held), before)
        self.assertEqual([(2, False)], ranges("hex='^'\"$prefix\"'[0-9a-f]{7}$'\n" + '[[ "$1" =~ $hex ]]\n'))
        self.assertEqual([(2, False)], ranges("digits='^[0-9]+$'\n" + '[[ "$1" =~ $digits ]]\n'))
        self.assertEqual([], ranges("digits='^[0123456789]+$'\n" + '[[ "$1" =~ $digits ]]\n'))

    def test_a_helper_refuses_the_argument_a_locale_would_admit(self):
        root = Path(temp_root(self))
        subprocess.run([GIT, "init", "-q", str(root)], check=True, capture_output=True)
        (root / "bin").mkdir()
        gh = root / "bin" / "gh"
        gh.write_text('#!/usr/bin/env bash\necho "gh was asked: $*" >&2\nexit 99\n', encoding="utf-8", newline="\n")
        gh.chmod(0o755)
        env = {**os.environ, "LC_ALL": "en_US.UTF-8", "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"}
        sha, name = "must be a full 40-character sha", "not a branch name this helper will take"
        issue, pr = "issue must be a positive number", "pr must be a number"
        for script, args, message in (
            ("gh-pr-merge.sh", ("7", UPPER), sha),
            ("gh-pr-merge-dependabot.sh", ("7", UPPER), sha),
            ("git-worktree-detach.sh", (UPPER,), sha),
            ("sweep-mark.sh", ("bug", UPPER), sha),
            ("git-sync-head-drop.sh", (SYNC_UPPER,), "not a sync head"),
            ("git-worktree-sync.sh", (".claude/worktrees/x", SYNC_UPPER), "not a sync branch"),
            ("git-branch-drop.sh", ("fix/n\u00e9",), name),
            ("pr-for-branch.sh", ("fix/n\u00e9",), name),
            ("gh-issue-suppresses.sh", (SUPERSCRIPT,), issue),
            ("gh-issue-text.sh", (SUPERSCRIPT,), issue),
            ("git-revert-pr.sh", (SUPERSCRIPT,), pr),
            ("git-trailer-pr.sh", (SUPERSCRIPT,), pr),
            ("gh-pr-body.sh", (SUPERSCRIPT, "x"), pr),
            ("commit-form.sh", (SUPERSCRIPT,), pr),
            ("git-reword-pr.sh", (SUPERSCRIPT, UPPER, "x"), pr),
            ("git-reword-pr.sh", ("7", UPPER, "x"), "hex characters"),
            ("git-stage-hunks.sh", ("a.txt", SUPERSCRIPT), "hunk numbers are"),
            ("pr-closure-input.sh", (SUPERSCRIPT,), pr),
            ("pr-locality.sh", (SUPERSCRIPT,), pr),
            ("pr-state.sh", (SUPERSCRIPT,), pr)
        ):
            with self.subTest(script=script):
                done = subprocess.run(
                    [BASH, str(SCRIPTS / script), *args],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8")
                self.assertEqual(2, done.returncode, done.stderr)
                self.assertIn(message, done.stderr)


class TheBand(unittest.TestCase):
    """The list helpers return on a list of the size that hung, under a bound that ends the whole tree."""

    def run_with_list(self, script, issues_json):
        stub = Path(temp_root(self))
        (stub / "issues.json").write_bytes(issues_json.encode("utf-8"))
        gh = stub / "gh"
        with open(gh, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(textwrap.dedent(f"""\
                #!/usr/bin/env bash
                if [ "$1" = repo ]; then echo ada; exit 0; fi
                if [ "$1 $2" = "issue list" ]; then cat {(stub / 'issues.json').as_posix()!r}; exit 0; fi
                echo "unexpected: $*" >&2; exit 99
                """))
        gh.chmod(0o755)
        env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}"}
        try:
            return run_bounded([BASH, str(SCRIPTS / script)], SCRIPTS, LIMIT, env=env)
        except subprocess.TimeoutExpired:
            self.fail(f"{script} did not return within {LIMIT} s on a {len(issues_json)}-byte list")

    def test_the_fixture_is_the_size_that_hung(self):
        self.assertEqual(HUNG_AT, len(issue_list(HUNG_AT).encode("utf-8")))

    def test_gh_issue_list_returns_on_the_size_that_hung(self):
        listed = issue_list(HUNG_AT)
        code, out, err = self.run_with_list("gh-issue-list.sh", listed)
        self.assertEqual(0, code, err.decode("utf-8", errors="replace"))
        self.assertEqual(json.loads(listed), json.loads(out))

    def test_gh_issue_owned_returns_on_the_size_that_hung(self):
        owned = json.dumps([{"number": 1, "author": {"login": "ada"}}], separators=(",", ":"))
        owned = owned.replace('"login":"ada"', '"login":"ada","name":"' + "x" * (HUNG_AT - len(owned) - 10) + '"')
        self.assertEqual(HUNG_AT, len(owned))
        code, out, err = self.run_with_list("gh-issue-owned.sh", owned)
        self.assertEqual(0, code, err.decode("utf-8", errors="replace"))
        self.assertEqual([1], json.loads(out))


if __name__ == "__main__":
    unittest.main()
