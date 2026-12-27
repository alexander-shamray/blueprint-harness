"""settings.json's deny list: the one editing boundary the harness still states, the git directory.

A command's own `disallowed-tools` boundary is a target's, in that target's
suite. The shared harness and why it shells out are `review_helpers.py`'s.
"""

import json
import subprocess
import unittest

import re

from review_helpers import (
    COMMANDS,
    SCRIPTS,
    SETTINGS,
    GIT,
    setUpModule,
)
from test_command_grants import bash_deny_matches


class TheBaseDeniesAnEditOfTheGitDirectoryAlone(unittest.TestCase):
    """Every other tracked file reaches `main` only through a pull request with required checks, and a revert undoes it.

    The managed deny core, the token and `main`'s ruleset bound what lands on `main`, not what a rewritten
    script runs (`docs/harness-boundaries.md`, *What bounds a session now*).
    """

    BASE = SCRIPTS.parent.parent / ".harness" / "settings.base.json"

    def deny(self):
        return json.loads(SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]

    def test_the_base_denies_no_edit_but_the_git_directory(self):
        # The subject is the base's list, so an `Edit` deny restored there is seen whatever path it names.
        base = json.loads(self.BASE.read_text(encoding="utf-8"))["permissions"]["deny"]
        self.assertEqual(
            {"Edit(.git/**)", "Edit(./.git/**)", "Edit(.git)", "Edit(./.git)"},
            {rule for rule in base if rule.startswith("Edit(")})

    def test_no_one_component_directory_deny_of_the_base_reaches_a_tracked_tree_below_the_root(self):
        # The subject is the tree, so a new rule of this shape meets whatever a checkout holds. A `**/` rule says it
        # means any depth, so it is left out, and the base is read and not the settings, since a target's own may too.
        base = json.loads((SCRIPTS.parent.parent / ".harness" / "settings.base.json").read_text(encoding="utf-8"))
        rules = [rule[len("Edit("):-len("/**)")].removeprefix("./") for rule in base["permissions"]["deny"]
                 if rule.startswith("Edit(") and rule.endswith("/**)")]
        names = {rule for rule in rules if rule and "/" not in rule and "*" not in rule}
        self.assertTrue(names, "no one-component directory rule was found to judge")
        tracked = subprocess.run(
            [GIT, "ls-files"],
            cwd=SCRIPTS.parent.parent,
            capture_output=True,
            encoding="utf-8",
            check=True).stdout.splitlines()
        self.assertTrue(tracked, "the tracked listing went empty")
        for path in tracked:
            with self.subTest(path=path):
                self.assertFalse(names & set(path.split("/")[1:-1]))

    MACHINERY = (".git/**", ".git")

    def test_every_editing_command_is_held_off_the_git_directory_by_the_settings(self):
        # Edit and Write have no path scope, so a command granted either reaches the object store and the refs
        # unless the settings deny them; the deny is global because the grant is per command.
        deny = self.deny()
        editing = [path.name for path in sorted(COMMANDS.glob("*.md"))
                   if re.search(
                       r"(^|,\s*)(Edit|Write)(\s*,|\s*$)",
                       " ".join(re.findall(
                           r"^allowed-tools:\s*(.+)$",
                           path.read_text(encoding="utf-8").split("\n---", 1)[0],
                           re.MULTILINE)))]
        self.assertGreaterEqual(len(editing), 3, "found almost no editing commands")
        for name in editing:
            for path in self.MACHINERY:
                for prefix in ("", "./"):
                    with self.subTest(command=name, path=path, prefix=prefix):
                        self.assertIn(f"Edit({prefix}{path})", deny)

    def test_the_rules_are_edit_and_never_write(self):
        # `Edit(path)` covers every file-editing tool, Write included. A
        # `Write(path)` rule matches nothing and makes Claude Code refuse to
        # start.
        for rule in self.deny():
            with self.subTest(rule=rule):
                self.assertFalse(rule.startswith("Write("))

    def test_the_worktree_root_is_not_denied(self):
        # The other side: a control that over-reaches breaks the flow it is
        # meant to protect, so nothing may deny the worktree root.
        for rule in self.deny():
            with self.subTest(rule=rule):
                self.assertNotIn(".claude/worktrees", rule)
                self.assertNotEqual("Edit(.claude/**)", rule)
                self.assertNotEqual("Edit(./.claude/**)", rule)

    # The raw forms `--admin` and `-f` come through, and the helpers `/ship` lands and tears down with.
    RAW = {
        "git worktree remove -f .claude/worktrees/x": "bash .claude/scripts/git-worktree-remove.sh "
                                                       ".claude/worktrees/x feature/x",
        "gh pr merge 7 --rebase --admin": "bash .claude/scripts/gh-pr-merge.sh 7 " + "0" * 40}

    def test_neither_raw_form_nor_its_helper_is_denied(self):
        # The rescue hook saves a removed worktree first, and the ruleset refuses a merge past its checks, so the
        # base denies neither raw form any more (`docs/harness-boundaries.md`, *The rescue hook*); the helpers
        # stay reachable as before.
        deny = self.deny()
        for raw, helper in self.RAW.items():
            for command in (raw, raw.split(" -", 1)[0]):
                with self.subTest(admitted=command):
                    self.assertFalse(any(bash_deny_matches(rule, command) for rule in deny))
            with self.subTest(reachable=helper):
                self.assertFalse(any(bash_deny_matches(rule, helper) for rule in deny))

    def test_the_deny_list_is_actually_read(self):
        # The positive control. Every assertion above would pass against a file
        # whose deny list this method could not find at all, if the lookup
        # silently yielded an empty list.
        self.assertGreater(len(self.deny()), 10)
        self.assertIn("Bash(git *--upload-pack*)", self.deny())


class TheRepositoryTracksNoSymbolicLink(unittest.TestCase):
    """What every path deny assumes of the tree it is written against."""

    def test_the_repository_tracks_no_symbolic_link(self):
        # A tracked symbolic link inside an allowed tree is a spelling no path deny sees while its target can be
        # anywhere. This goes red when one is committed, and `.claude/hooks/guard-edit-target.py` refuses one
        # written through at edit time.
        out = subprocess.run(
            [GIT, "ls-files", "-s"],
            cwd=str(SCRIPTS.parent.parent),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if out.returncode != 0:
            raise AssertionError(f"git ls-files failed: {out.stderr}")
        entries = out.stdout.splitlines()
        # The positive control: the parse is over a real listing, so an empty
        # result would be a broken command rather than a clean tree.
        self.assertGreater(len(entries), 100, "git ls-files -s returned almost nothing")
        links = [e for e in entries if e.startswith("120000 ")]
        self.assertEqual([], links, f"tracked symbolic links: {links}")


if __name__ == "__main__":
    unittest.main()
