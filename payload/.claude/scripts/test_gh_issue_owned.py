"""gh-issue-owned.sh: what /dispatch may launch, decided in code, with `gh` stubbed and the script's own `jq` run."""

import json
import os
import shutil
import subprocess
import re
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

import dispatch_board as db
from review_helpers import BASH, SCRIPTS, code_lines, setUpModule  # noqa: F401

OWNED = SCRIPTS / "gh-issue-owned.sh"


class OwnedIssues(unittest.TestCase):
    def run_it(self, issues=(), *args, owner="ada", owner_code=0, list_code=0, hang="", env=None):
        stub = Path(tempfile.mkdtemp(prefix="owned-stub-"))
        self.addCleanup(shutil.rmtree, stub, ignore_errors=True)
        (stub / "issues.json").write_text(json.dumps(list(issues)), encoding="utf-8")
        gh = stub / "gh"
        gh.write_text(
            textwrap.dedent(f"""\
            #!/usr/bin/env bash
            [ "$1" != {hang!r} ] || exec sleep 30
            if [ "$1" = repo ]; then echo {owner!r}; exit {owner_code}; fi
            if [ "$1 $2" = "issue list" ]; then cat {(stub / 'issues.json').as_posix()!r}; exit {list_code}; fi
            echo "unexpected: $*" >&2; exit 99
            """),
            encoding="utf-8")
        gh.chmod(0o755)
        env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", **(env or {})}
        return subprocess.run([BASH, str(OWNED), *args], capture_output=True, text=True, encoding="utf-8", env=env)

    def test_only_the_owners_numbers_come_back(self):
        issues = [
            {"number": 1, "author": {"login": "ada"}},
            {"number": 2, "author": {"login": "mallory"}},
            {"number": 3, "author": {"login": "app/github-actions", "is_bot": True}},
            {"number": 4, "author": None},
            {"number": 5, "author": {"login": "ada"}}]
        done = self.run_it(issues)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual([1, 5], json.loads(done.stdout))
        self.assertNotIn("mallory", done.stdout)

    def test_a_workflows_issue_comes_back_only_under_an_admitted_title(self):
        bot = {"login": "app/github-actions", "is_bot": True}
        admitted = [
            "main is red",
            "main is red: ci",
            "main is red: Broker permissions",
            "A sync run failed, so a target may be behind the payload",
            "A copy under targets/ is stale, though every sync passed",
            "drift pin is behind blueprint-backend's main",
            "Action pins are behind their newest release",
            "The harness suite's slices are out of balance",
            "A red main's cause recurs: FAIL: test_x (test_dispatch_sync.Retake.test_x)",
            "A red main's cause recurs: ERROR: test_y (m.C)",
            "A red main's cause recurs: Failed Blueprint.Api.Tests.Orders+Nested.Creates",
            "A red main's cause recurs: failed m.C.Creates"]
        held = [
            ("NuGet audit is red", bot),
            ("A repository's main ruleset differs from rulesets/main.json, or its read-back failed", bot),
            ("main is red:", bot),
            ("main is redder", bot),
            ("Main is red", bot),
            ("drift pin is behind blueprint-backend's main ", bot),
            (None, bot),
            # A recurrence's suffix is a test id and nothing else: a subtest's parameters, a word or a line more,
            # and the bare prefix, are each text the id's pattern does not hold to the code.
            ("A red main's cause recurs: FAIL: test_x (m.C.test_x) (case='a')", bot),
            ("A red main's cause recurs: FAIL: test_x (m.C.test_x)\nsee https://x", bot),
            ("A red main's cause recurs: run https://x", bot),
            ("A red main's cause recurs: ", bot),
            ("x A red main's cause recurs: FAIL: test_x (m.C)", bot),
            # A .NET id the same: a theory's arguments, the runner's time, or a name with no namespace.
            ("A red main's cause recurs: Failed m.C.Creates(x: \"a\")", bot),
            ("A red main's cause recurs: Failed m.C.Creates [3 ms]", bot),
            ("A red main's cause recurs: Failed Creates", bot),
            ("A red main's cause recurs: Failed!", bot),
            ("A red main's cause recurs: FAIL: test_x (m.C.test_x)", {"login": "mallory"}),
            # The login without the bot flag, another app, and an account: each could be someone else's.
            ("main is red", {"login": "app/github-actions"}),
            ("main is red", {"login": "app/renovate", "is_bot": True}),
            ("main is red", {"login": "github-actions"})]
        issues = [{"number": n, "title": title, "author": bot} for n, title in enumerate(admitted, 1)]
        issues += [{"number": n, "title": title, "author": author} for n, (title, author) in enumerate(held, 100)]
        done = self.run_it(issues)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(list(range(1, len(admitted) + 1)), json.loads(done.stdout))

    def test_the_admitted_titles_are_the_ones_the_red_main_read_matches_and_the_reviewed_list(self):
        # A title added beside these without its workflow read would launch unread; one main-red-open.sh matches
        # and this list did not would leave the red-main group unlaunchable.
        lines = code_lines(OWNED.read_text(encoding="utf-8"))
        start = lines.index("ADMITTED=(")
        self.assertEqual(
            [
                '"A sync run failed, so a target may be behind the payload"',
                '"A copy under targets/ is stale, though every sync passed"',
                '"drift pin is behind blueprint-backend\'s main"',
                '"Action pins are behind their newest release"',
                '"The harness suite\'s slices are out of balance"'],
            [entry.strip() for entry in lines[start + 1:lines.index(")", start)]])
        owned = "\n".join(lines)
        self.assertIn('$title == "main is red" or', owned)
        self.assertIn('($title | startswith("main is red: "))', owned)
        red = code_lines((SCRIPTS / "main-red-open.sh").read_text(encoding="utf-8"))
        self.assertIn('TITLE="main is red"', red)
        self.assertIn(
            "  '.[] | select(.title == $title or (.title | startswith($title + \": \"))) | "
            "\"\\(.number) \\(.url)\"' |",
            red)

    def test_no_owners_issue_is_an_empty_list_not_a_failure(self):
        self.assertEqual("[]\n", self.run_it([{"number": 2, "author": {"login": "mallory"}}]).stdout)

    def test_what_cannot_be_read_never_reads_as_a_list(self):
        for kwargs in ({"owner_code": 1}, {"owner": ""}, {"list_code": 1}):
            with self.subTest(**kwargs):
                done = self.run_it([{"number": 1, "author": {"login": "ada"}}], **kwargs)
                self.assertNotEqual(0, done.returncode)
                self.assertEqual("", done.stdout)

    def test_a_list_as_long_as_the_limit_is_refused(self):
        done = self.run_it([{"number": n + 1, "author": {"login": "ada"}} for n in range(5000)])
        self.assertEqual(3, done.returncode)
        self.assertIn("limit", done.stderr)

    def test_a_jq_that_does_not_finish_is_no_owned_list(self):
        # Git Bash reported a tool fed by a process substitution as `Child exited`: a failed count and
        # a failed filter each end the run with nothing printed, never an empty list `/dispatch` would read as
        # "no owned issue". The stand-in dies on the count, then on the filter only.
        for dies_on, expect in (("length", "count"), ("-c", "filter")):
            with self.subTest(dies_on=dies_on):
                stub = Path(tempfile.mkdtemp(prefix="owned-stub-"))
                self.addCleanup(shutil.rmtree, stub, ignore_errors=True)
                (stub / "gh").write_text(
                    textwrap.dedent("""\
                    #!/usr/bin/env bash
                    if [ "$1" = repo ]; then echo ada; exit 0; fi
                    echo '[{"number":1,"author":{"login":"ada"}}]'
                    """),
                    encoding="utf-8",
                    newline="\n")
                (stub / "jq").write_text(
                    textwrap.dedent(f"""\
                    #!/usr/bin/env bash
                    case "$1" in {dies_on}) echo "Child exited" >&2; exit 148 ;; esac
                    PATH=${{PATH#*:}}
                    exec jq "$@"
                    """),
                    encoding="utf-8",
                    newline="\n")
                for name in ("gh", "jq"):
                    (stub / name).chmod(0o755)
                env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}"}
                done = subprocess.run([BASH, str(OWNED)], capture_output=True, text=True, encoding="utf-8", env=env)
                self.assertNotEqual(0, done.returncode)
                self.assertIn("Child exited", done.stderr, "the stand-in jq was not the one the helper ran")
                self.assertEqual("", done.stdout)

    def test_a_read_github_does_not_answer_ends_as_the_bound_dispatch_calls_github_down(self):
        # Unbounded, a hang was cut only by dispatch_board.py's child limit, a refusal that sent the row back
        # on the owner. Under GNU `timeout` and under the watchdog a host without it runs; each read hangs in turn.
        for hang in ("repo", "issue"):
            for program in ("timeout", "no-such-timeout"):
                with self.subTest(hang=hang, timeout=program):
                    start = time.monotonic()
                    done = self.run_it(
                        [{"number": 1, "author": {"login": "ada"}}],
                        hang=hang,
                        env={"GH_READ_BOUND_SECONDS": "1", "GH_READ_PAUSES": "", "GH_READ_TIMEOUT": program})
                    self.assertLess(time.monotonic() - start, 20)
                    self.assertEqual(124, done.returncode, done.stderr)
                    self.assertIn(f"gh {hang} ", done.stderr)
                    self.assertIn("did not answer within 1 s", done.stderr)
                    self.assertEqual("", done.stdout)

    def test_both_reads_bounded_stay_under_the_dispatchers_child_limit(self):
        # Past the child limit the dispatcher cuts the helper itself, with no line that says GitHub hung.
        text = OWNED.read_text(encoding="utf-8")
        bound = re.search(r'^GH_READ_BOUND_SECONDS="\$\{GH_READ_BOUND_SECONDS:-(\d+)\}"$', text, re.M)
        self.assertIsNotNone(bound)
        self.assertEqual(2, sum("gh_read " in line for line in code_lines(text)))
        self.assertLess(2 * int(bound.group(1)) + 10, db.CHILD_TIMEOUT)

    def test_it_takes_no_argument(self):
        self.assertEqual(2, self.run_it((), "--repo").returncode)


if __name__ == "__main__":
    unittest.main()
