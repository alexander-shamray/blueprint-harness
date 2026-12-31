"""private-names.sh and private_names.py: nothing published in a public repository names a private target.

Each case copies the helpers into a scratch checkout whose configs it writes, and a refusing `gh` stub first on PATH
answers each repository's visibility from the case's table. The names are invented: this file is public too.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from review_helpers import (  # noqa: F401  setUpModule is the shared harness's
    BASH,
    SCRIPTS,
    copy_template,
    fixture_template,
    issue_helpers,
    setUpModule,
)

import private_names

HARNESS = "alexander-shamray/blueprint-harness"
PRIVATE_REPO = "acme/secret-shop"
PUBLIC_REPO = "acme/open-shop"
RUN = "20261101-220000"
PAYLOAD = SCRIPTS.parents[1]
HAND = "Filed by hand rather than by a sweep: no second auditor verified it at filing."


class PublicRepositoryTakesNoPrivateName(unittest.TestCase):
    def setUp(self):
        self.scripts = issue_helpers(self)
        self.root = self.scripts.parents[1]
        self.above = self.root.parent  # where the owner's list sits
        self.stub = self.root / "stub"
        self.stub.mkdir()
        self.visibility = {HARNESS: "PUBLIC", PRIVATE_REPO: "PRIVATE", PUBLIC_REPO: "PUBLIC"}
        self.checkout = PRIVATE_REPO
        self.config(PRIVATE_REPO)
        stub = self.stub
        (stub / "gh").write_text(
            textwrap.dedent(f"""\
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
            """),
            encoding="utf-8",
            newline="\n")
        (stub / "gh").chmod(0o755)

    def config(self, repo, words=(), path=".harness/config.json"):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        own = f', "own_words": [{", ".join(chr(34) + private_names.word_hash(w) + chr(34) for w in words)}]'
        target.write_text(f'{{"repo": "{repo}", "task_list": ".todo/x.md"{own if words else ""}}}', encoding="utf-8")

    def run_helper(self, helper, *args, text):
        (self.stub / "visibility").write_text(
            "".join(f"{r} {v}\n" for r, v in self.visibility.items()),
            encoding="utf-8",
            newline="\n")
        (self.stub / "checkout").write_text(self.checkout + "\n", encoding="utf-8", newline="\n")
        env = dict(os.environ, HARNESS_DISPATCHED="1")
        env["PATH"] = str(self.stub) + os.pathsep + env["PATH"]
        return subprocess.run(
            [BASH, str(self.scripts / helper), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            input=text,
            env=env)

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
                result = self.run_helper(
                    "gh-issue-harness.sh",
                    "bug",
                    "low",
                    "harness",
                    text=self.issue(f"found in {spelling} by CI"))
                self.refused(result, spelling.split("#")[0].split("'")[0].split()[0].removeprefix("targets/"))
                self.assertFalse([c for c in self.calls() if c.startswith("issue ")])

    def test_a_private_targets_name_in_the_title_is_refused_too(self):
        result = self.run_helper(
            "gh-issue-harness.sh",
            "bug",
            "low",
            "harness",
            text=f"Low findings left by {PRIVATE_REPO}#82: a title\n\nthe body\n\n{HAND}\n")
        self.refused(result, PRIVATE_REPO)

    def test_a_comment_on_the_owners_open_issue_is_refused_the_same_way(self):
        (self.stub / "list").write_text("41\talexander-shamray\ta title\n", encoding="utf-8")
        result = self.run_helper(
            "gh-issue-harness.sh",
            "bug",
            "low",
            "harness",
            text=self.issue("seen again in secret-shop"))
        self.refused(result, "secret-shop")
        self.assertFalse([c for c in self.calls() if c.startswith("issue comment")])

    def test_a_private_destination_accepts_the_same_text(self):
        # The checkout is the private target, and gh-issue-create.sh files in the checkout's own repository.
        result = self.run_helper(
            "gh-issue-hand.sh",
            "bug",
            "low",
            "code",
            text=self.issue("found in acme/secret-shop by CI"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.published())
        # The destination's visibility is the one read: a private one takes any text, so no target is looked up.
        self.assertEqual(
            [f"repo view {PRIVATE_REPO} --json visibility --jq .visibility"],
            [c for c in self.calls() if "visibility" in c])

    def test_a_public_destination_accepts_a_text_without_the_name(self):
        result = self.run_helper(
            "gh-issue-harness.sh",
            "bug",
            "low",
            "harness",
            text=self.issue("found in a private target by CI; shopkeeper and secret alone"))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.published())

    def owners_list(self, *repos, words=()):
        path = self.above / private_names.LIST
        path.parent.mkdir()
        path.write_text(
            json.dumps([{
                "repo": repo,
                "checks": ["build"],
                "config": {"repo": repo, "own_words": [private_names.word_hash(w) for w in words]}} for repo in repos]),
            encoding="utf-8")

    def test_a_public_checkout_refuses_a_private_target_the_owners_list_names(self):
        # The harness's own checkout: its config and `targets/` are public, and the list beside it names the private.
        self.checkout = HARNESS
        self.config(HARNESS)
        self.config(PUBLIC_REPO, path="targets/open-shop.config.json")
        (self.root / private_names.TARGETS).write_text("[]", encoding="utf-8")
        self.owners_list(PRIVATE_REPO, words=("Bluefin",))
        self.refused(
            self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("the bluefin flow")),
            "bluefin")
        self.refused(
            self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("in secret-shop")),
            "secret-shop")
        self.assertEqual(
            0,
            self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("in open-shop")).returncode)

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
            subprocess.run(
                ["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                check=True,
                capture_output=True)
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "x")
        git("worktree", "add", "-q", ".claude/worktrees/w")
        self.owners_list(PRIVATE_REPO)
        for root in (self.root, self.root / ".claude/worktrees/w"):
            with self.subTest(root=root.name):
                self.assertEqual((self.above / private_names.LIST).resolve(), private_names.listed(root).resolve())

    def test_a_checkout_that_is_not_there_is_unreadable_and_not_empty(self):
        # With MSYS_NO_PATHCONV set, Git Bash hands Python a root Windows does not have.
        for args in (["repos"], ["check", PRIVATE_REPO]):
            with self.subTest(args=args):
                self.assertEqual(3, private_names.main([args[0], str(self.above / "absent"), *args[1:]]))

    def test_a_word_the_private_config_lists_as_its_own_is_refused(self):
        self.config(PRIVATE_REPO, words=("Bluefin",))
        self.refused(
            self.run_helper("gh-issue-harness.sh", "bug", "low", "harness", text=self.issue("the bluefin flow fails")),
            "bluefin")
        # The digest, not the word, is what the config holds, so a copy made by mistake spells nothing.
        self.assertNotIn("bluefin", (self.root / ".harness/config.json").read_text(encoding="utf-8").lower())

    def test_a_target_whose_visibility_cannot_be_read_is_taken_as_private(self):
        self.checkout = HARNESS
        self.config(HARNESS)
        self.config("acme/unknown-shop", path="targets/unknown-shop.config.json")
        self.refused(
            self.run_helper("gh-issue-hand.sh", "bug", "low", "code", text=self.issue("in unknown-shop")),
            "unknown-shop")

    def test_a_destination_whose_visibility_cannot_be_read_takes_nothing(self):
        del self.visibility[HARNESS]
        result = self.run_helper("gh-issue-harness.sh", "bug", "low", "harness", text=self.issue("nothing private"))
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertFalse(self.published())

    def test_a_batch_item_naming_a_private_target_is_not_added(self):
        (self.stub / "list").write_text("41\talexander-shamray\tLow findings batch\n", encoding="utf-8")
        (self.stub / "current").write_text(f"intro\n\n- [ ] `a.py:1` #3 found, fix\n\n{HAND}\n", encoding="utf-8")
        result = self.run_helper(
            "gh-issue-batch.sh",
            "harness",
            "harness",
            text="`b.py:2` secret-shop#7 left it, found by review, the fix\n")
        self.refused(result, "secret-shop")
        result = self.run_helper(
            "gh-issue-batch.sh",
            "harness",
            "harness",
            text="`b.py:2` a private target's sync, #7, found by review, the fix\n")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.published())
        # The harness tracks no copy of a private target's config, so a path that spells one names it too.
        (self.stub / "published").unlink()
        result = self.run_helper(
            "gh-issue-batch.sh",
            "harness",
            "harness",
            text="`targets/secret-shop.config.json:3` #7 left it, found by review, the fix\n")
        self.refused(result, "secret-shop")


def git_in(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8").stdout.strip()


class EveryWriterRefusesTheName(unittest.TestCase):
    """Each other text a session publishes, over a public, a private and an unreadable destination."""

    @staticmethod
    def build(held):
        """The checkout and its remote, the same for every case, so made once for the class and copied."""
        root = held / "checkout"
        scripts = root / ".claude" / "scripts"
        scripts.mkdir(parents=True)
        for path in SCRIPTS.iterdir():
            if path.is_file() and not path.name.startswith("test_"):
                shutil.copy2(path, scripts)
        for gate in ("closure-gate", "commit-gate"):
            shutil.copytree(PAYLOAD / ".github" / gate, root / ".github" / gate)
        for rel, repo in ((".harness/config.json", PUBLIC_REPO), ("targets/secret-shop.config.json", PRIVATE_REPO)):
            (root / rel).parent.mkdir(exist_ok=True)
            (root / rel).write_text(json.dumps({"repo": repo}), encoding="utf-8")
        (root / ".gitignore").write_text(
            "artifacts/\n/.claude/\n/.github/\n/.harness/\n/targets/\n",
            encoding="utf-8")
        remote = (held / "remote.git").as_posix()
        for args in (
            ("init", "-q", "-b", "fix/x"),
            ("add", ".gitignore"),
            ("commit", "-q", "-m", "chore: base"),
            ("init", "-q", "--bare", remote),
            ("remote", "add", "origin", remote),
            ("push", "-q", "origin", "HEAD:refs/heads/main"),
            ("fetch", "-q", "origin")
        ):
            git_in(root, *args)
        run = root / "artifacts" / "dispatch" / RUN
        run.mkdir(parents=True)
        (run / "state.json").write_text("{}", encoding="utf-8")
        (root / "artifacts" / "pr").mkdir()
        (held / "bin").mkdir()

    def setUp(self):
        held = Path(copy_template(self, fixture_template(self.build, key="writers")))
        self.root, self.bin = held / "checkout", held / "bin"
        self.scripts = self.root / ".claude" / "scripts"
        self.at(PUBLIC_REPO)

    def at(self, repo, unread=False):
        """The checkout's repository; `unread` fails its visibility."""
        d = self.bin.as_posix()
        body = textwrap.dedent(f"""\
            #!/usr/bin/env bash
            case "$*" in
              *"--json visibility"*) case "$3" in {PUBLIC_REPO}) {'exit 1' if unread else 'echo PUBLIC'} ;; *) echo PRIVATE ;; esac ;;
              "repo view"*) echo {repo} ;;
              "pr view"*"--json body"*) echo old ;;
              "pr view"*) printf 'OPEN\\tfix/x\\tmain\\tfalse\\n' ;;
              "issue list"*) echo 55 ;;
              "issue view"*) echo '{{"body": "text"}}' ;;
              "issue "*|"pr create"*|"api "*) echo "$*" >> {d}/written; cat > /dev/null; echo https://x/1 ;;
              *) echo "unexpected: $*" >&2; exit 99 ;;
            esac
            """)
        (self.bin / "gh").write_text(body, encoding="utf-8", newline="\n")
        (self.bin / "gh").chmod(0o755)
        if os.name == "nt":  # issue_decisions.py starts gh itself, which finds only a PATHEXT name
            (self.bin / "gh.cmd").write_text(f'@"{BASH}" "%~dp0gh" %*\r\n', encoding="ascii")

    def git(self, *args):
        return git_in(self.root, *args)

    def commit(self, message):
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def put(self, rel, text):
        (self.root / "artifacts" / rel).write_text(text, encoding="utf-8")
        return "artifacts/" + rel

    def run_it(self, helper, *args):
        env = {k: v for k, v in os.environ.items() if k != "HARNESS_DISPATCH_ISSUES"}
        env |= {"PATH": str(self.bin) + os.pathsep + env["PATH"], "GH_READ_PAUSES": "", "HARNESS_DISPATCHED": "1"}
        start = [sys.executable] if helper.endswith(".py") else [BASH]
        return subprocess.run(
            [*start, str(self.scripts / helper), *args],
            cwd=self.root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8")

    def written(self):
        path = self.bin / "written"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def judged(self, refusal, call, publishes=True):
        """`call(text)`: a public repository refuses the name and takes the text without it; a private one takes both."""
        out = call("seen in secret-shop")
        self.assertEqual(refusal, out.returncode, out.stderr)
        self.assertIn('names "secret-shop"', out.stderr)
        self.assertEqual("", self.written())
        self.at(PUBLIC_REPO, unread=True)
        out = call("nothing named")
        self.assertEqual(3, out.returncode, out.stderr)
        self.assertEqual("", self.written())
        for repo, text in ((PUBLIC_REPO, "seen in a private target"), (PRIVATE_REPO, "seen in secret-shop")):
            self.at(repo)
            out = call(text)
            self.assertEqual(0, out.returncode, out.stderr + out.stdout)
        self.assertEqual(publishes, bool(self.written()))

    def test_a_pull_requests_title_and_body(self):
        def create(title, body):
            return self.run_it("gh-pr-create.sh", self.put("pr/t.txt", title), self.put("pr/b.md", body))
        self.judged(4, lambda text: create("fix: x", text + "\n"))
        (self.bin / "written").unlink()
        self.at(PUBLIC_REPO)
        self.judged(4, lambda text: create(f"fix: {text}", "body\n"))

    def test_a_replaced_description(self):
        self.judged(4, lambda text: self.run_it("gh-pr-body.sh", "7", self.put("pr/b.md", text + "\n")))

    def test_a_commit_message_below_the_newest(self):
        def form(text):
            self.git("reset", "-q", "--hard", "origin/main")
            self.commit(f"fix: one\n\n{text}")
            self.commit("fix: two")
            return self.run_it("commit-form.sh")
        self.judged(1, form, publishes=False)

    def test_a_reworded_commit(self):
        for name, value in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
            self.git("config", name, value)

        def reword(text):
            self.git("reset", "-q", "--hard", "origin/main")
            self.commit("docs: one\n\nPR: #7")
            self.git("push", "-q", "-f", "-u", "origin", "HEAD:refs/heads/fix/x")
            tip = self.git("rev-parse", "HEAD")
            out = self.run_it("git-reword-pr.sh", "7", tip, self.put("pr/m.txt", f"docs: one\n\n{text}\n\nPR: #7\n"))
            now = self.git("ls-remote", "origin", "refs/heads/fix/x").split()[0]
            self.assertEqual(out.returncode == 0, now != tip, out.stderr)
            return out
        self.judged(9, reword, publishes=False)

    def test_a_reruns_comment_is_left_out_and_the_rerun_stands(self):
        red = json.dumps([{
            "url": "u",
            "jobs": [{"name": "seen in secret-shop", "conclusion": "failure", "step": "s"}]}])
        env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ["PATH"], HERE=self.scripts.as_posix())
        for repo, posted in ((PUBLIC_REPO, False), (PRIVATE_REPO, True)):
            with self.subTest(repo=repo):
                self.at(repo)
                out = subprocess.run(
                    [
                        BASH,
                        "-euo",
                        "pipefail",
                        "-c",
                        '. "$HERE/gh-read-bound.sh"; . "$HERE/gh-checks-rerun.sh"; '
                        'rerun_track "$1" 7 0123456789 1 "$2"; echo went on',
                        "_",
                        repo,
                        red],
                    cwd=self.root,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8")
                self.assertEqual((0, "went on"), (out.returncode, out.stdout.strip()), out.stderr)
                self.assertEqual(posted, "issue comment 55" in self.written(), out.stderr)
                self.assertEqual(posted, "the rerun is not on the flaky tests tracker, #55" not in out.stderr)

    def test_a_recorded_decision_and_a_comment(self):
        run = f"dispatch/{RUN}"
        for name in ("comment", "close"):
            with self.subTest(name=name):
                self.at(PUBLIC_REPO)
                out = self.run_it(
                    "issue_decisions.py",
                    name,
                    "5",
                    "--run",
                    RUN,
                    "--comment-file",
                    self.put(f"{run}/c.txt", "seen in secret-shop"))
                self.assertEqual(2, out.returncode, out.stderr)
                self.assertEqual("", self.written())
        self.judged(
            2,
            lambda text: self.run_it(
                "issue_decisions.py",
                "comment",
                "5",
                "--run",
                RUN,
                "--comment-file",
                self.put(f"{run}/c.txt", text)))
        for part in ("question", "answer"):
            with self.subTest(part=part):
                (self.bin / "written").unlink()
                self.at(PUBLIC_REPO)
                files = {"question": "why?", "answer": "so"}
                self.judged(
                    2,
                    lambda text: self.run_it(
                        "issue_decisions.py",
                        "record",
                        "5",
                        "--run",
                        RUN,
                        *[word for name, own in files.items() for word in (
                            f"--{name}-file",
                            self.put(f"{run}/{name}.txt", text if name == part else own))]))


    def test_a_pull_requests_branch(self):
        def create(branch):
            self.git("branch", "-M", branch)
            return self.run_it("gh-pr-create.sh", self.put("pr/t.txt", "fix: x"), self.put("pr/b.md", "body\n"))
        self.judged(4, lambda text: create("fix/" + text.replace(" ", "/")))

    def test_a_branch_as_it_is_made(self):
        self.git("checkout", "-q", "-b", "main")
        (self.root / ".gitignore").write_text("*\n", encoding="utf-8")
        for at, make in enumerate((
            lambda name: self.run_it("git-branch-create.sh", name, "HEAD"),
            lambda name: self.run_it("git-worktree-fork.sh", f".claude/worktrees/w{len(name)}", name)
        )):
            with self.subTest(helper=at):
                self.at(PUBLIC_REPO)
                refused = make(f"fix/{at}/secret-shop")
                self.assertEqual(5, refused.returncode, refused.stderr)
                self.assertIn('names "secret-shop"', refused.stderr)
                self.assertEqual("", self.git("branch", "--list", "fix/*/*"))
                self.at(PUBLIC_REPO, unread=True)
                self.assertEqual(6, make(f"fix/{at}/secret-shop").returncode)
                # A name that holds none asks GitHub nothing.
                made = make(f"fix/{at}/plain")
                self.assertEqual(0, made.returncode, made.stderr)
                self.at(PRIVATE_REPO)
                made = make(f"fix/{at}/secret-shop")
                self.assertEqual(0, made.returncode, made.stderr)
                self.git("checkout", "-q", "main")
                self.git("branch", "-D", f"fix/{at}/plain") if not at else None
                self.git("branch", "-D", f"fix/{at}/secret-shop") if not at else None
                self.git("update-ref", "-d", f"refs/heads/fix/{at}/x")


class ACompoundIdentifier(unittest.TestCase):
    """A name is found inside an identifier made of several words, and never inside a longer word."""
    WORDS = frozenset(map(private_names.word_hash, ("Bluefin", "tuna_flow", "acme2")))

    def found(self, text):
        return private_names.named(text, PRIVATE_REPO, self.WORDS)

    def test_each_compound_and_plural_spelling_is_found(self):
        for text, hit in (
            ("the secret-shop_sync job", "secret-shop"),
            ("class SecretShopTests", "SecretShop"),
            ("newSecretShop()", "SecretShop"),
            ("$SECRET_SHOP_URL", "SECRET_SHOP"),
            ("secret_shop2", "secret_shop"),
            ("both secret-shops", "secret-shops"),
            ("bluefin_total", "bluefin"),
            ("MyBluefinCard", "Bluefin"),
            ("BLUEFIN_ID", "BLUEFIN"),
            ("three bluefins", "bluefins"),
            ("HTTPBluefin", "Bluefin"),
            ("bluefin7", "bluefin"),
            ("TunaFlowTests", None),
            ("my_tuna_flow_x", "tuna_flow"),
            ("useAcme2Now", "Acme2")
        ):
            with self.subTest(text=text):
                self.assertEqual(hit, self.found(text))

    def test_a_longer_word_or_name_that_only_holds_the_letters_is_not(self):
        for text in (
            "shopkeeper, secret and shop alone",
            "secret-shop-tools",
            "top-secret-shop",
            "top-SecretShop",
            "secretshopping",
            "bluefinery and abluefin",
            "a secret, shop",
            "secret/shop",
            "Secretshopx"
        ):
            with self.subTest(text=text):
                self.assertIsNone(self.found(text))


class OwnWordsAreDigests(unittest.TestCase):
    def test_a_word_is_hashed_casefolded_and_one_word_only(self):
        self.assertEqual(private_names.word_hash("bluefin"), private_names.word_hash("BlueFin"))
        self.assertEqual(0, private_names.main(["hash", "bluefin"]))
        self.assertEqual(2, private_names.main(["hash", "blue fin"]))

    def test_a_config_whose_words_are_not_digests_is_unreadable(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / ".harness").mkdir()
            (Path(root) / ".harness/config.json").write_text(
                '{"repo": "a/b", "own_words": ["bluefin"]}',
                encoding="utf-8")
            self.assertEqual(3, private_names.main(["repos", root]))


if __name__ == "__main__":
    unittest.main()
