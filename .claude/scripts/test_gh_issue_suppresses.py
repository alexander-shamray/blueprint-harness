"""gh-issue-suppresses.sh and its readers: what de-duplicates a sweep's finding.

The shared harness and the reason it shells out rather than
re-implementing are `review_helpers.py`'s.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

import dispatch_board
from review_helpers import (
    SCRIPTS,
    COMMANDS,
    BASH,
    setUpModule,
    code_lines,
)


SUPPRESSES = SCRIPTS / "gh-issue-suppresses.sh"
ISSUE_TEXT = SCRIPTS / "gh-issue-text.sh"
ISSUE_LIST = SCRIPTS / "gh-issue-list.sh"


class BothSweepsAgreeOnWhatSuppresses(unittest.TestCase):
    """Both sweeps state the same de-duplication gate.

    It is prose an agent follows, so these cases pin only that `bug-sweep.md`
    and `security-sweep.md` still state it; their runbooks argue it.
    """

    SWEEPS = ("security-sweep.md", "bug-sweep.md")

    REQUIRED = (
        "opened by the repository owner",
        "is not tracking and blocks nothing",
        # The sentence that keeps a label out as a second sufficient condition.
        "deliberately NOT a second sufficient condition",
    )

    # Phrasings this gate has retired, each a literal because each is a string
    # rather than a rule: if one reappears, a condition that was deliberately
    # removed has come back. Every retired form needs its own entry — a
    # negative naming one and not the next passes while the editable-label
    # suppression path is still open.
    RETIRED = (
        "An open issue, a `wontfix`, or an accepted-risk record blocks a re-file",
        "neither the owner's nor labelled",
        "maintainer-applied label",
    )

    def sweep(self, name):
        """The runbook and its argument file, with their wrapping collapsed.

        The gate's wording lives in whichever of the two argues it, so a phrase
        is looked for in both and a retired one refused in both.
        """
        argument = COMMANDS.parent.parent / "docs" / "commands" / name
        text = (COMMANDS / name).read_text(encoding="utf-8") + "\n" + argument.read_text(encoding="utf-8")
        return " ".join(text.split())

    def test_both_sweeps_state_the_trust_condition(self):
        for name in self.SWEEPS:
            for phrase in self.REQUIRED:
                with self.subTest(sweep=name, phrase=phrase):
                    self.assertIn(phrase, self.sweep(name))

    def test_neither_sweep_carries_a_retired_rule(self):
        for name in self.SWEEPS:
            for retired in self.RETIRED:
                with self.subTest(sweep=name, retired=retired):
                    self.assertNotIn(retired, self.sweep(name))

    def test_an_untracked_match_files_rather_than_suppressing(self):
        # Reporting a candidate as suppressed-but-unclean leaves the finding
        # unfiled while the loop spins, so a stranger who cannot end the sweep
        # could still stop the issue from ever being written.
        for name in self.SWEEPS:
            with self.subTest(sweep=name):
                self.assertIn("files normally", self.sweep(name))

    def test_a_closed_issue_is_not_tracking_as_the_helper_answers(self):
        # The helper exits 1 for a closed issue, the owner's included; a runbook
        # that still let a closed issue block would have the parent decide in
        # prose what the helper exists to decide in code.
        for name in self.SWEEPS:
            with self.subTest(sweep=name):
                self.assertIn("a closed one, the owner's included", self.sweep(name))

    def test_a_verifier_record_that_is_not_a_verdict_is_retried_then_an_error(self):
        # A dropped record let a round end clean and mark its commit, and the
        # unverified candidate's file then left every incremental sweep.
        for name in self.SWEEPS:
            with self.subTest(sweep=name):
                text = self.sweep(name)
                self.assertIn("as dispatched, is not a verdict", text)
                self.assertIn("a second such record is a round error", text)
                self.assertIn("a verifier whose record was twice not a verdict", text)
                self.assertNotIn("dropped as malformed", text)
                self.assertNotIn("drop and count a malformed record", text)

    def test_the_clean_round_rule_agrees_with_the_gate(self):
        # A qualifier four paragraphs below the summary it qualifies leaves
        # the summary as the rule.
        for name in self.SWEEPS:
            with self.subTest(sweep=name):
                self.assertIn("tracked by the gate's test", self.sweep(name))


class SuppressionStub:
    """A `gh` answering the two reads gh-issue-suppresses.sh makes.

    Either answer can fail, because the helper must never call an issue
    "tracking" on a lookup it could not complete.
    """

    def __init__(self, owner, authors, owner_fails=False, issue_fails=False):
        self.dir = tempfile.mkdtemp(prefix="suppress-stub-")
        table = Path(self.dir) / "authors"
        table.write_text("".join(f"{k} {v}\n" for k, v in authors.items()), encoding="utf-8")
        gh = Path(self.dir) / "gh"
        gh.write_text(
            textwrap.dedent(
                f"""\
                #!/usr/bin/env bash
                if [ "${{1:-}}" = "repo" ]; then
                  {"exit 1" if owner_fails else f'echo {owner!r}; exit 0'}
                fi
                if [ "${{1:-}}" = "issue" ] && [ "${{2:-}}" = "view" ]; then
                  {"exit 1" if issue_fails else ""}
                  awk -v n="${{3:-}}" '$1 == n {{ print $2 "\t" ($3 == "" ? "OPEN" : $3 == "-" ? "" : $3) }}' {table.as_posix()!r}
                  exit 0
                fi
                echo "stub gh: unexpected call: $*" >&2
                exit 99
                """
            ),
            encoding="utf-8",
        )
        gh.chmod(0o755)

    def run(self, *args):
        env = dict(os.environ)
        env["PATH"] = self.dir + os.pathsep + env["PATH"]
        return subprocess.run(
            [BASH, str(SUPPRESSES), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class WhatSuppressesIsDecidedByCodeNow(unittest.TestCase):
    """`gh-issue-suppresses.sh` decides de-duplication, not a reader.

    A drift check over the two command files cannot establish that a sweep
    applied the rule, so this holds the helper, whose test is authorship alone.
    """

    def stub(self, **kw):
        stub = SuppressionStub(**kw)
        self.addCleanup(stub.cleanup)
        return stub

    def test_an_issue_the_owner_opened_is_tracking(self):
        result = self.stub(owner="ada", authors={"42": "ada"}).run("42")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("tracking", result.stdout)
        self.assertIn("ada", result.stdout)

    def test_an_issue_a_stranger_opened_is_not_tracking(self):
        # The exploitable half, decided by code rather than by a reader.
        result = self.stub(owner="ada", authors={"42": "mallory"}).run("42")
        self.assertEqual(1, result.returncode)
        self.assertIn("not tracking", result.stdout)

    def test_the_near_miss_login_is_printed_so_the_summary_can_name_it(self):
        # Why the sweeps can drop `author` from their listing and still report
        # `#NN by <login>`: the helper hands back the one field they need, on
        # the one path they need it, without their ever holding it.
        result = self.stub(owner="ada", authors={"42": "mallory"}).run("42")
        self.assertIn("mallory", result.stdout)

    def test_a_closed_issue_the_owner_opened_is_not_tracking(self):
        # Only an open issue suppresses: a closed one whose fix was reverted would otherwise hide the regression.
        for state in ("CLOSED", "closed"):
            with self.subTest(state=state):
                result = self.stub(owner="ada", authors={"42": f"ada {state}"}).run("42")
                self.assertEqual(1, result.returncode, result.stderr)
                self.assertIn(f"#42 is {state}", result.stdout)
                self.assertNotIn("tracking: #42 was opened", result.stdout)

    def test_an_issue_reporting_no_state_is_undetermined(self):
        # The stub reads `-` as a state gh left empty.
        result = self.stub(owner="ada", authors={"42": "ada -"}).run("42")
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertIn("reports no state", result.stderr)

    def test_an_unresolvable_owner_is_undetermined_and_not_tracking(self):
        # Fail direction. Suppressing is the dangerous answer, and 3 is not 1:
        # "somebody else opened it" and "I could not find out" are different
        # states, and the summary has to be able to say which.
        result = self.stub(owner="ada", authors={"42": "ada"}, owner_fails=True).run("42")
        self.assertEqual(3, result.returncode)

    def test_an_unreadable_issue_is_undetermined(self):
        result = self.stub(owner="ada", authors={"42": "ada"}, issue_fails=True).run("42")
        self.assertEqual(3, result.returncode)

    def test_an_issue_reporting_no_author_is_undetermined(self):
        # An empty field is not a mismatch and must not be read as one — nor as
        # a match. `// ""` makes a null author an empty string, and an empty
        # string compared against an empty owner would otherwise be equal.
        result = self.stub(owner="ada", authors={}).run("42")
        self.assertEqual(3, result.returncode)

    def test_it_takes_one_issue_number_and_nothing_else(self):
        stub = self.stub(owner="ada", authors={"42": "ada"})
        for args in ((), ("42", "extra"), ("0",), ("-1",), ("abc",), ("--repo evil/x",), ("42 43",), ("",)):
            with self.subTest(args=args):
                self.assertEqual(2, stub.run(*args).returncode)

    def test_the_owner_is_resolved_and_never_a_parameter(self):
        # `gh-label-ensure.sh`'s rule, and the reason this is a helper at all: a
        # login taken as an argument is a login a prompt-injected finding gets
        # to choose, and the one thing this file decides is whether to believe
        # an issue.
        text = SUPPRESSES.read_text(encoding="utf-8")
        self.assertIn("gh_once repo view --json owner", text)
        code = "\n".join(code_lines(text))
        self.assertNotIn("--repo", code)
        self.assertEqual(1, code.count('[ "$#" -eq 1 ]'))

    def test_the_issue_read_fixes_its_field_set(self):
        # A caller that could choose fields could ask for the body, which is
        # attacker-written text, and route it back through the helper whose
        # whole job is keeping a decision out of the model's hands.
        code = "\n".join(code_lines(SUPPRESSES.read_text(encoding="utf-8")))
        self.assertIn("gh_once issue view \"$issue\" --json author", code)
        self.assertNotIn("--json body", code)

    def test_the_gh_pattern_sees_every_spelling_of_the_grant(self):
        for grant in (
            "gh:*",
            "gh",
            "gh*",
            "gh issue:*",
            "gh api",
            "gh.exe:*",
            "GH:*",
            "GH_TOKEN=x gh:*",
            "env gh:*",
            "command gh issue:*",
            "/usr/bin/gh:*",
            "env GH_TOKEN=x gh"
        ):
            with self.subTest(grant=grant):
                self.assertIsNotNone(TheSweepsReachIssuesOnlyThroughTheHelpers.GH_GRANT.search(grant))
        self.assertIsNone(TheSweepsReachIssuesOnlyThroughTheHelpers.GH_GRANT.search("bash .claude/scripts/gh-issue-sweep.sh:*"))
        self.assertIsNone(TheSweepsReachIssuesOnlyThroughTheHelpers.GH_GRANT.search("ghost"))

    def test_the_grant_reader_reads_the_whole_allowed_tools_value(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.md"
            path.write_text(
                "---\nallowed-tools: Read,\n  Bash(env gh:*)\nallowed-tools: Bash(gh api:*)\n---\n",
                encoding="utf-8")
            self.assertEqual(["env gh:*", "gh api:*"], TheSweepsReachIssuesOnlyThroughTheHelpers.granted_bash(path))

    def test_the_listing_helper_fixes_its_field_set(self):
        code = "\n".join(code_lines(ISSUE_LIST.read_text(encoding="utf-8")))
        # `updatedAt` is what /dispatch reads a body again on; without it every copy would be kept.
        self.assertIn("--json number,title,state,labels,updatedAt,stateReason \\\n", code)
        self.assertNotIn("author", code)
        self.assertNotIn("body", code)
        # No free parameter at all: the sweeps need one listing, always the same
        # one, so the helper takes nothing rather than taking something narrow.
        self.assertIn('[ "$#" -eq 0 ]', code)

    def test_the_listing_helper_takes_no_arguments(self):
        for args in (("--json", "author"), ("--state", "open"), ("1",)):
            with self.subTest(args=args):
                result = subprocess.run(
                    [BASH, str(ISSUE_LIST), *args],
                    capture_output=True,
                    text=True,
                    encoding="utf-8"
                )
                self.assertEqual(2, result.returncode)

    def test_the_listing_names_a_close_reason_only_where_nothing_landed(self):
        stub_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, stub_dir, ignore_errors=True)
        reasons = {1: "", 2: "REOPENED", 3: "COMPLETED", 4: "NOT_PLANNED", 5: "DUPLICATE"}
        (stub_dir / "issues.json").write_text(
            json.dumps([{"number": number, "stateReason": reason}
                        for number, reason in reasons.items()]),
            encoding="utf-8")
        stub = stub_dir / "gh"
        # The helper's own --jq filter runs over the list, as `gh` runs it.
        stub.write_text(
            '#!/usr/bin/env bash\nwhile [ "$1" != --jq ]; do shift; done\n'
            'jq -c "$2" < "${BASH_SOURCE[0]%/*}/issues.json"\n',
            encoding="utf-8",
            newline="\n")
        stub.chmod(0o755)
        result = subprocess.run(
            [BASH, str(ISSUE_LIST)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=os.environ | {"PATH": f"{stub_dir}{os.pathsep}{os.environ['PATH']}"})
        self.assertEqual(0, result.returncode, result.stderr)
        kept = {row["number"]: row["stateReason"] for row in json.loads(result.stdout) if "stateReason" in row}
        self.assertEqual({4: "NOT_PLANNED", 5: "DUPLICATE"}, kept)

    def test_a_list_as_long_as_its_limit_is_refused_as_cut(self):
        # gh stops at --limit without a word, so a stub answering with as many
        # issues as were asked for is a cut list, and the helper refuses it.
        stub_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, stub_dir, ignore_errors=True)
        stub = stub_dir / "gh"
        stub.write_text(
            "#!/usr/bin/env bash\n"
            'while [ $# -gt 0 ]; do if [ "$1" = --limit ]; then n=$2; fi; shift; done\n'
            '[ "$FULL" = 1 ] || n=2\n'
            "printf '['\n"
            "for ((i = 1; i <= n; i++)); do [ $i -eq 1 ] || printf ','; "
            """printf '{"number":%d,"title":"t","state":"OPEN","labels":[]}' $i; done\n"""
            "printf ']\\n'\n",
            encoding="utf-8",
            newline="\n")
        stub.chmod(0o755)
        for full, code in (("1", 3), ("0", 0)):
            with self.subTest(full=full):
                env = dict(os.environ, FULL=full, PATH=str(stub_dir) + os.pathsep + os.environ["PATH"])
                result = subprocess.run(
                    [BASH, str(ISSUE_LIST)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env)
                self.assertEqual(code, result.returncode, result.stderr)
                if code:
                    self.assertIn("may be cut", result.stderr)
                    self.assertEqual("", result.stdout)
                else:
                    self.assertIn('"number":2', result.stdout)

    def test_a_count_that_does_not_finish_is_no_list(self):
        # Git Bash reported a tool fed by a process substitution as `Child exited`. A `jq` that dies as
        # that one did stands in: the count is a failure, never an empty one that passes the limit and prints the list.
        stub_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, stub_dir, ignore_errors=True)
        for name, body in (("gh", "printf '[]\\n'\n"), ("jq", "echo 'Child exited' >&2\nexit 148\n")):
            (stub_dir / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
            (stub_dir / name).chmod(0o755)
        env = dict(os.environ, PATH=str(stub_dir) + os.pathsep + os.environ["PATH"])
        result = subprocess.run([BASH, str(ISSUE_LIST)], capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Child exited", result.stderr, "the stand-in jq was not the one the helper ran")
        self.assertEqual("", result.stdout)

    def test_a_listing_github_does_not_answer_ends_as_the_bound(self):
        # A hang ends as 124 and the bound's line, which dispatch_board.py calls GitHub down, rather than at
        # the dispatcher's child limit, which it calls a refusal for the owner.
        stub_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, stub_dir, ignore_errors=True)
        (stub_dir / "gh").write_text("#!/usr/bin/env bash\nexec sleep 30\n", encoding="utf-8", newline="\n")
        (stub_dir / "gh").chmod(0o755)
        for program in ("timeout", "no-such-timeout"):
            with self.subTest(timeout=program):
                env = dict(
                    os.environ,
                    PATH=str(stub_dir) + os.pathsep + os.environ["PATH"],
                    GH_READ_BOUND_SECONDS="1",
                    GH_READ_PAUSES="",
                    GH_READ_TIMEOUT=program)
                start = time.monotonic()
                result = subprocess.run(
                    [BASH, str(ISSUE_LIST)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env)
                self.assertLess(time.monotonic() - start, 20)
                self.assertEqual(124, result.returncode, result.stderr)
                self.assertIn("gh issue list did not answer within 1 s", result.stderr)
                self.assertEqual("", result.stdout)

    def test_the_listings_bound_holds_a_full_list_and_stays_under_the_dispatchers_child_limit(self):
        # A page of a hundred issues read healthily took up to 1.3 s on 2026-12-12, so the shared 60 s would cut a list
        # shorter than `limit`; past the child limit the dispatcher cuts the helper, with no line that says GitHub hung.
        text = ISSUE_LIST.read_text(encoding="utf-8")
        bound = re.search(r'^GH_READ_BOUND_SECONDS="\$\{GH_READ_BOUND_SECONDS:-(\d+)\}"$', text, re.M)
        self.assertIsNotNone(bound, "gh-issue-list.sh takes the shared bound")
        self.assertLess(bound.end(), text.index("gh-read-bound.sh"), "the shared bound is set before this one")
        limit = int(re.search(r"^limit=(\d+)$", text, re.M)[1])
        self.assertGreater(int(bound[1]), limit / 100 * 1.3)
        self.assertLess(int(bound[1]) + 10, dispatch_board.CHILD_TIMEOUT)

    def test_the_text_helper_withholds_the_one_field_that_decides(self):
        # The field set is fixed, and `author` is the field it exists to
        # withhold — a caller that could choose fields could choose that one.
        code = "\n".join(code_lines(ISSUE_TEXT.read_text(encoding="utf-8")))
        self.assertIn("--json number,title,state,body", code)
        self.assertNotIn("author", code)
        self.assertNotIn("--repo", code)
        self.assertEqual(1, code.count('[ "$#" -eq 1 ]'))

    def test_the_text_helper_takes_one_issue_number_and_nothing_else(self):
        for args in ((), ("1", "2"), ("0",), ("-1",), ("abc",), ("--json author",), ("",)):
            with self.subTest(args=args):
                result = subprocess.run(
                    [BASH, str(ISSUE_TEXT), *args],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                self.assertEqual(2, result.returncode)

    def test_both_sweeps_actually_enumerate_the_issue_set(self):
        # The positive control, which would otherwise pass against a file that
        # had stopped listing issues at all. A sweep that names the helper
        # mid-sentence rather than on a line of its own is not read here.
        for name in TheSweepsReachIssuesOnlyThroughTheHelpers.SWEEPS:
            with self.subTest(command=name):
                text = (COMMANDS / name).read_text(encoding="utf-8")
                self.assertTrue(
                    any(l.startswith("bash .claude/scripts/gh-issue-list.sh")
                        for l in text.splitlines()),
                    "no issue-set enumeration found in this command",
                )


class TheSweepsReachIssuesOnlyThroughTheHelpers(unittest.TestCase):
    """Each sweep's grants reach the issue set through the fixed-field helpers and through nothing else.

    `SWEEPS` names the payload's sweeps; a target with a sweep of its own subclasses this and names that one.
    """

    SWEEPS = ("security-sweep.md", "bug-sweep.md")

    # A `gh` grant in any spelling, as `granted_bash` returns it: `gh:*`, `gh*`, `gh issue:*`, `gh`, `gh.exe`,
    # any case, and `gh` as a command word anywhere, behind an env assignment, `env`, `command` or a path. Searched.
    GH_GRANT = re.compile(r"(?:^|[\s/])gh(?:\.exe)?(?:[\s*:]|$)", re.IGNORECASE)

    @staticmethod
    def granted_bash(path):
        """The `Bash(...)` grants in one command's allowed-tools value: what it may run, not what its prose says."""
        frontmatter = path.read_text(encoding="utf-8").split("---")[1]
        # Every allowed-tools key, each with the indented or listed lines that continue its value.
        value = " ".join(re.findall(r"^allowed-tools:(.*(?:\n[ \t-].*)*)", frontmatter, re.MULTILINE))
        return re.findall(r"Bash\(([^)]*)\)", value)

    def test_both_sweeps_grant_the_helper(self):
        for name in self.SWEEPS:
            with self.subTest(command=name):
                text = (COMMANDS / name).read_text(encoding="utf-8")
                self.assertIn("Bash(bash .claude/scripts/gh-issue-suppresses.sh:*)", text)

    def test_no_sweep_grant_can_choose_an_issue_field(self):
        # Asserted on the grant rather than on the instruction line: a listing
        # line that omits `author` is a rule a reader follows, and cannot see a
        # grant one command over that makes the rule irrelevant. `gh issue
        # list` alone returns `author` and `body` for every issue at once.
        for name in self.SWEEPS:
            for forbidden in ("gh issue list", "gh issue view", "gh repo view", "gh api"):
                with self.subTest(command=name, grant=forbidden):
                    self.assertNotIn(
                        forbidden,
                        " ".join(self.granted_bash(COMMANDS / name)),
                        f"{forbidden} lets a caller choose fields the helpers withhold",
                    )

    def test_neither_sweep_grants_gh_in_any_spelling(self):
        # The four substrings above miss the bare prefix, `gh issue` and a wildcard, which reach the same fields.
        for name in self.SWEEPS:
            for grant in self.granted_bash(COMMANDS / name):
                with self.subTest(command=name, grant=grant):
                    self.assertIsNone(self.GH_GRANT.search(grant))

    def test_both_sweeps_reach_the_issue_set_only_through_the_helper(self):
        for name in self.SWEEPS:
            with self.subTest(command=name):
                grants = " ".join(self.granted_bash(COMMANDS / name))
                self.assertIn("bash .claude/scripts/gh-issue-list.sh", grants)

    def test_neither_sweep_can_read_an_issues_author_at_all(self):
        # Dropping `author` from the listing is half a control: an unrestricted
        # `Bash(gh issue view:*)` returns `author` to the same session, and a
        # helper fixing its field set does not bind a caller who holds the raw
        # grant. Matching needs the body, which is an argument for a second
        # fixed-field helper rather than for keeping the grant.
        for name in self.SWEEPS:
            with self.subTest(command=name):
                frontmatter = (COMMANDS / name).read_text(
                    encoding="utf-8"
                ).split("---")[1]
                self.assertNotIn("Bash(gh issue view:*)", frontmatter)
                self.assertIn("Bash(bash .claude/scripts/gh-issue-text.sh:*)", frontmatter)

    def test_neither_sweep_still_holds_the_grant_the_helper_replaced(self):
        # Moving a decision into a script is what lets a grant shrink rather
        # than grow: `gh repo view` was in both frontmatters for owner
        # resolution and nothing else, and the helper resolves it now.
        for name in self.SWEEPS:
            with self.subTest(command=name):
                frontmatter = (COMMANDS / name).read_text(
                    encoding="utf-8"
                ).split("---")[1]
                self.assertNotIn("Bash(gh repo view:*)", frontmatter)

    def test_no_sweep_spells_a_raw_issue_listing(self):
        # The instruction half, kept for what it is: a rule a reader follows.
        # It fails differently from the grant case above — this one catches a
        # command that goes back to spelling its own listing, that one catches
        # the grant which would let it choose fields.
        for name in self.SWEEPS:
            with self.subTest(command=name):
                text = (COMMANDS / name).read_text(encoding="utf-8")
                for line in text.splitlines():
                    self.assertFalse(
                        line.startswith("gh issue list"),
                        "the issue set is enumerated through gh-issue-list.sh",
                    )


if __name__ == "__main__":
    unittest.main()
