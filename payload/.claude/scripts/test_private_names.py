"""private-names.sh and private_names.py: a public repository takes no issue, comment or batch item naming a private target.

Each case copies the helpers into a scratch checkout whose configs it writes, and a refusing `gh` stub first on PATH
answers each repository's visibility from the case's table. The names are invented: this file is public too.
"""

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from review_helpers import BASH, SCRIPTS, setUpModule  # noqa: F401  setUpModule is the shared harness's

import private_names

HARNESS = "alexander-shamray/blueprint-harness"
PRIVATE_REPO = "acme/secret-shop"
PUBLIC_REPO = "acme/open-shop"
HELPERS = ("gh-issue-harness.sh", "gh-issue-create.sh", "gh-issue-batch.sh", "gh-issue-hand.sh",
           "gh-label-ensure.sh", "gh-read-bound.sh", "pick-python.sh", "private-names.sh", "private_names.py")
HAND = "Filed by hand rather than by a sweep: no second auditor verified it at filing."


class PublicRepositoryTakesNoPrivateName(unittest.TestCase):
    def setUp(self):
        # A directory of its own around the checkout, since the owner's list sits beside it.
        self.above = Path(tempfile.mkdtemp(prefix="private-names-"))
        self.addCleanup(shutil.rmtree, self.above, True)
        self.root = self.above / "checkout"
        scripts = self.root / ".claude" / "scripts"
        scripts.mkdir(parents=True)
        for name in HELPERS:
            shutil.copy2(SCRIPTS / name, scripts / name)
        self.scripts = scripts
        self.stub = self.root / "stub"
        self.stub.mkdir()
        self.visibility = {HARNESS: "PUBLIC", PRIVATE_REPO: "PRIVATE", PUBLIC_REPO: "PUBLIC"}
        self.checkout = PRIVATE_REPO
        self.config(PRIVATE_REPO)
        stub = self.stub
        (stub / "gh").write_text(textwrap.dedent(f"""\
            #!/usr/bin/env bash
            printf '%s\\n' "$*" >> {(stub / 'argv').as_posix()!r}
            case "$*" in
              "repo view "*"--json visibility"*)
                [ -n "${{3##--*}}" ] && repo="$3" || repo=$(cat {(stub / 'checkout').as_posix()!r})
                line=$(grep "^$repo " {(stub / 'visibility').as_posix()!r}) || {{ echo "stub gh: no $repo" >&2; exit 1; }}
                echo "${{line#* }}"; exit 0 ;;
              "repo view"*) cat {(stub / 'checkout').as_posix()!r}; exit 0 ;;
              "label list"*) printf '%s\\n' bug low medium high harness code documentation test; exit 0 ;;
              "issue list"*) cat {(stub / 'list').as_posix()!r} 2>/dev/null; exit 0 ;;
              "issue view"*) cat {(stub / 'current').as_posix()!r}; exit 0 ;;
              "issue comment"*|"issue create"*|"issue edit"*)
                cat > {(stub / 'published').as_posix()!r}; echo "https://github.com/x/y/issues/9"; exit 0 ;;
            esac
            echo "stub gh: unexpected call: $*" >&2
            exit 99
            """), encoding="utf-8", newline="\n")
        (stub / "gh").chmod(0o755)

    def config(self, repo, words=(), path=".harness/config.json"):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        own = f', "own_words": [{", ".join(chr(34) + private_names.word_hash(w) + chr(34) for w in words)}]'
        target.write_text(f'{{"repo": "{repo}", "task_list": ".todo/x.md"{own if words else ""}}}', encoding="utf-8")

    def run_helper(self, helper, *args, text):
        (self.stub / "visibility").write_text("".join(f"{r} {v}\n" for r, v in self.visibility.items()),
                                              encoding="utf-8", newline="\n")
        (self.stub / "checkout").write_text(self.checkout + "\n", encoding="utf-8", newline="\n")
        env = dict(os.environ, HARNESS_DISPATCHED="1")
        env["PATH"] = str(self.stub) + os.pathsep + env["PATH"]
        return subprocess.run([BASH, str(self.scripts / helper), *args], capture_output=True, text=True,
                              encoding="utf-8", input=text, env=env)

    def published(self):
        return (self.stub / "published").exists()

    def calls(self):
        f = self.stub / "argv"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def issue(self, body):
        return f"a title\n\n{body}\n\n{HAND}\n"

    def refused(self, result, word):
        self.assertEqual(5, result.returncode, result.stderr)
        self.assertIn(f'names "{word}"', result.stderr)
        self.assertIn('write "a private target"', result.stderr)
        self.assertFalse(self.published(), self.calls())

    def test_a_public_destination_refuses_a_private_targets_name_and_publishes_nothing(self):
        for spelling in ("acme/secret-shop", "secret-shop#82", "Secret-Shop's sync", "targets/secret-shop sync"):
            with self.subTest(spelling=spelling):
                result = self.run_helper("gh-issue-harness.sh", "bug", "low", "harness",
                                         text=self.issue(f"found in {spelling} by CI"))
                self.refused(result, spelling.split("#")[0].split("'")[0].split()[0].removeprefix("targets/"))
                self.assertFalse([c for c in self.calls() if c.startswith("issue ")])

    def test_a_private_targets_name_in_the_title_is_refused_too(self):
        result = self.run_helper("gh-issue-harness.sh", "bug", "low", "harness",
                                 text=f"Low findings left by {PRIVATE_REPO}#82: a title\n\nthe body\n\n{HAND}\n")
        self.refused(result, PRIVATE_REPO)

    def test_a_comment_on_the_owners_open_issue_is_refused_the_same_way(self):
        (self.stub / "list").write_text("41\talexander-shamray\ta title\n", encoding="utf-8")
        result = self.run_helper("gh-issue-harness.sh", "bug", "low", "harness",
                                 text=self.issue("seen again in secret-shop"))
        self.refused(result, "secret-shop")
        self.assertFalse([c for c in self.calls() if c.startswith("issue comment")])

    def test_a_private_destination_accepts_the_same_text(self):
        # The checkout is the private target, and gh-issue-create.sh files in the checkout's own repository.
        result = self.run_helper("gh-issue-hand.sh", "bug", "low", "code",
                                 text=self.issue("found in acme/secret-shop by CI"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.published())
        # The destination's visibility is the one read: a private one takes any text, so no target is looked up.
        self.assertEqual([f"repo view {PRIVATE_REPO} --json visibility --jq .visibility"],
                         [c for c in self.calls() if "visibility" in c])

    def test_a_public_destination_accepts_a_text_without_the_name(self):
        result = self.run_helper("gh-issue-harness.sh", "bug", "low", "harness",
                                 text=self.issue("found in a private target by CI; shopkeeper and secret alone"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.published())

    def owners_list(self, *repos, words=()):
        path = self.above / private_names.LIST
        path.parent.mkdir()
        path.write_text(json.dumps([{"repo": repo, "checks": ["build"], "config": {
            "repo": repo, "own_words": [private_names.word_hash(w) for w in words]}} for repo in repos]),
            encoding="utf-8")

    def test_a_public_checkout_refuses_a_private_target_the_owners_list_names(self):
        # The harness's own checkout: its config and `targets/` are public, and the list beside it names the private.
        self.checkout = HARNESS
        self.config(HARNESS)
        self.config(PUBLIC_REPO, path="targets/open-shop.config.json")
        (self.root / private_names.TARGETS).write_text("[]", encoding="utf-8")
        self.owners_list(PRIVATE_REPO, words=("Bluefin",))
        self.refused(self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("the bluefin flow")),
                     "bluefin")
        self.refused(self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("in secret-shop")),
                     "secret-shop")
        self.assertEqual(0, self.run_helper("gh-issue-hand.sh", "bug", "low", "code",
                                            text=self.issue("in open-shop")).returncode)

    def test_the_harness_publishes_nothing_where_the_owners_list_is_missing(self):
        # Its tracked files name no private target, so with no list a name would pass unseen. Another repository's
        # checkout, which holds no targets.json, knows itself from its config and needs no list.
        self.checkout = HARNESS
        self.config(HARNESS)
        (self.root / private_names.TARGETS).write_text("[]", encoding="utf-8")
        result = self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("in secret-shop"))
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertIn("harness-targets.json", result.stderr)
        self.assertFalse(self.published())

    def test_the_list_is_found_beside_the_main_checkout_from_a_worktree(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                           check=True, capture_output=True)
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "x")
        git("worktree", "add", "-q", ".claude/worktrees/w")
        self.owners_list(PRIVATE_REPO)
        for root in (self.root, self.root / ".claude/worktrees/w"):
            with self.subTest(root=root.name):
                self.assertEqual((self.above / private_names.LIST).resolve(), private_names.listed(root).resolve())

    def test_a_word_the_private_config_lists_as_its_own_is_refused(self):
        self.config(PRIVATE_REPO, words=("Bluefin",))
        self.refused(self.run_helper("gh-issue-harness.sh", "bug", "low", "harness",
                                     text=self.issue("the bluefin flow fails")), "bluefin")
        # The digest, not the word, is what the config holds, so a copy made by mistake spells nothing.
        self.assertNotIn("bluefin", (self.root / ".harness/config.json").read_text(encoding="utf-8").lower())

    def test_a_target_whose_visibility_cannot_be_read_is_taken_as_private(self):
        self.checkout = HARNESS
        self.config(HARNESS)
        self.config("acme/unknown-shop", path="targets/unknown-shop.config.json")
        self.refused(self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("in unknown-shop")),
                     "unknown-shop")

    def test_a_destination_whose_visibility_cannot_be_read_takes_nothing(self):
        del self.visibility[HARNESS]
        result = self.run_helper("gh-issue-harness.sh", "bug", "low", "harness", text=self.issue("nothing private"))
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertFalse(self.published())

    def test_a_batch_item_naming_a_private_target_is_not_added(self):
        (self.stub / "list").write_text("41\talexander-shamray\tLow findings batch\n", encoding="utf-8")
        (self.stub / "current").write_text(f"intro\n\n- [ ] `a.py:1` #3 found, fix\n\n{HAND}\n", encoding="utf-8")
        result = self.run_helper("gh-issue-batch.sh", "harness", "harness",
                                 text="`b.py:2` secret-shop#7 left it, found by review, the fix\n")
        self.refused(result, "secret-shop")
        result = self.run_helper("gh-issue-batch.sh", "harness", "harness",
                                 text="`b.py:2` a private target's sync, #7, found by review, the fix\n")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.published())
        # The harness tracks no copy of a private target's config, so a path that spells one names it too.
        (self.stub / "published").unlink()
        result = self.run_helper("gh-issue-batch.sh", "harness", "harness",
                                 text="`targets/secret-shop.config.json:3` #7 left it, found by review, the fix\n")
        self.refused(result, "secret-shop")


class OwnWordsAreDigests(unittest.TestCase):
    def test_a_word_is_hashed_casefolded_and_one_word_only(self):
        self.assertEqual(private_names.word_hash("bluefin"), private_names.word_hash("BlueFin"))
        self.assertEqual(0, private_names.main(["hash", "bluefin"]))
        self.assertEqual(2, private_names.main(["hash", "blue fin"]))

    def test_a_config_whose_words_are_not_digests_is_unreadable(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / ".harness").mkdir()
            (Path(root) / ".harness/config.json").write_text('{"repo": "a/b", "own_words": ["bluefin"]}',
                                                              encoding="utf-8")
            self.assertEqual(3, private_names.main(["repos", root]))


if __name__ == "__main__":
    unittest.main()
