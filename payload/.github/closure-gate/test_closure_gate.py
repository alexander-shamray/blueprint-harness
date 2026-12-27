#!/usr/bin/env python3
"""Negative cases for the closure gate: each test is a defect it must find, or
a non-defect it must not invent. The keyword parser gets the most cases, since
a keyword it misses passes silently while the merge closes an undeclared issue."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from closure_gate import check, check_body, closing_references, declared_in_table, repository_of

REPO = "alexander-shamray/blueprint-backend"


def payload(
    *,
    body: str = "",
    commit_messages: tuple[str, ...] = ("chore: something",),
    linked: tuple[int, ...] = (),
    number: int = 999,
    url: str | None = None,
    head_ref_oid: str | None = None,
    author: dict | None = None,
) -> dict:
    commits = [
        {
            "oid": oid(index),
            "messageHeadline": message.split("\n")[0],
            "messageBody": "\n".join(message.split("\n")[1:])}
        for index, message in enumerate(commit_messages)
    ]
    return {
        "number": number,
        "url": url if url is not None else f"https://github.com/{REPO}/pull/{number}",
        "body": body,
        "commits": commits,
        "closingIssuesReferences": [{"number": n} for n in linked],
        # The default is the newest commit, which is what a fresh read gives.
        # A test wanting a stale read says so by passing something else.
        "headRefOid": head_ref_oid if head_ref_oid is not None
        else (commits[-1]["oid"] if commits else oid(0)),
        "author": author if author is not None else {"is_bot": False, "login": "alexander-shamray"},
    }


def oid(index: int) -> str:
    return f"{index:08x}" + "0" * 32


class KeywordParser(unittest.TestCase):
    """All nine spellings, each one on its own.

    Asserted one by one, not in a loop over the list the parser is built
    from, so a list that quietly yields eight fails."""

    def assert_finds(self, text: str, expected: set[int]) -> None:
        numbers, unreadable = closing_references(text, REPO)
        self.assertEqual(numbers, expected, text)
        self.assertEqual(unreadable, [], text)

    def test_close(self):
        self.assert_finds("close #1", {1})

    def test_closes(self):
        self.assert_finds("closes #2", {2})

    def test_closed(self):
        self.assert_finds("closed #3", {3})

    def test_fix(self):
        self.assert_finds("fix #4", {4})

    def test_fixes(self):
        self.assert_finds("fixes #5", {5})

    def test_fixed(self):
        self.assert_finds("fixed #6", {6})

    def test_resolve(self):
        self.assert_finds("resolve #7", {7})

    def test_resolves(self):
        self.assert_finds("resolves #8", {8})

    def test_resolved(self):
        self.assert_finds("resolved #9", {9})

    def test_case_is_irrelevant(self):
        self.assert_finds("CLOSES #10 and Fixes #11", {10, 11})

    def test_a_colon_is_permitted(self):
        self.assert_finds("Closes: #12", {12})

    def test_trailing_punctuation_does_not_swallow_the_number(self):
        self.assert_finds("Closes #13.", {13})

    def test_backticks_do_not_hide_a_keyword(self):
        # GitHub's linker does not read markdown, so a keyword in backticks is
        # a live closure and the gate has to say so.
        self.assert_finds("the body says **`Closes #14`** and it means it", {14})

    def test_a_full_issue_url_counts(self):
        self.assert_finds(f"Closes https://github.com/{REPO}/issues/15", {15})

    def test_prose_after_a_keyword_is_not_a_reference(self):
        # A keyword followed by prose is English, and reading it as a closure
        # would fail pull requests that close nothing.
        self.assert_finds("It closes the naive spelling and nothing more.", set())

    def test_a_reference_in_unknown_markup_is_reported_not_dropped(self):
        """`~` is not in WRAPPERS, so the strip leaves a token nothing reads.

        It resolves to no issue and it is not prose, and GitHub may still honour
        it, so dropping it from the commit set would fail open.
        """
        numbers, unreadable = closing_references("Closes ~~#21~~", REPO)
        self.assertEqual(numbers, set())
        self.assertEqual(len(unreadable), 1, unreadable)

    def test_a_single_unknown_wrapper_is_reported_too(self):
        numbers, unreadable = closing_references("Fixes ~#21", REPO)
        self.assertEqual(numbers, set())
        self.assertEqual(len(unreadable), 1, unreadable)

    def test_a_hash_token_that_is_not_issue_shaped_is_still_reported(self):
        """The widening must not narrow the case that already worked."""
        numbers, unreadable = closing_references("Closes #topic", REPO)
        self.assertEqual(numbers, set())
        self.assertEqual(len(unreadable), 1, unreadable)

    def test_a_keyword_inside_a_longer_word_is_not_a_keyword(self):
        self.assert_finds("prefixes #16 and foreclosed #17", set())

    def test_a_bare_issue_number_with_no_keyword_is_not_a_closure(self):
        self.assert_finds("this is the defect #122 describes", set())

    def test_a_cross_repository_reference_is_refused_not_ignored(self):
        numbers, unreadable = closing_references("Closes other/repo#18", REPO)
        self.assertEqual(numbers, set())
        self.assertEqual(len(unreadable), 1)

    def test_a_cross_repository_url_is_refused_not_ignored(self):
        numbers, unreadable = closing_references("Closes https://github.com/other/repo/issues/19", REPO)
        self.assertEqual(numbers, set())
        self.assertEqual(len(unreadable), 1)

    def test_a_keyword_shaped_token_that_names_nothing_is_reported(self):
        numbers, unreadable = closing_references("Closes #-alpha", REPO)
        self.assertEqual(numbers, set())
        self.assertEqual(len(unreadable), 1)

    def test_the_repository_comparison_ignores_case(self):
        self.assert_finds(f"Closes {REPO.upper()}#20", {20})

    def test_gh_n_is_an_issue_reference(self):
        self.assert_finds("Closes GH-42", {42})
        self.assert_finds("closes gh-43.", {43})

    def test_a_struck_through_gh_n_is_reported_not_dropped(self):
        numbers, unreadable = closing_references("Closes ~~GH-42~~", REPO)
        self.assertEqual(numbers, set())
        self.assertEqual(len(unreadable), 1, unreadable)

    def test_gh_inside_a_word_is_prose(self):
        self.assert_finds("Closes high-5 and nothing else", set())

    def test_a_colon_needs_no_space_after_it(self):
        self.assert_finds("Closes:#44", {44})

    def test_markup_between_the_keyword_and_the_token_is_read(self):
        self.assert_finds("**Closes** #45", {45})
        self.assert_finds("**Closes**: #46", {46})
        self.assert_finds("**Closes:** #47", {47})

    def test_an_underscore_is_a_keyword_boundary(self):
        self.assert_finds("_Closes #48", {48})
        self.assert_finds("pre_closes #49", {49})
        self.assert_finds("_Closes_ #50", {50})

    def test_a_scope_in_parentheses_is_not_a_keyword_separator(self):
        self.assert_finds("fix(#51): the parser", set())

    def test_prose_beside_the_widened_forms_stays_prose(self):
        self.assert_finds("**Closes** the door and _fixes_ nothing", set())
        self.assert_finds("closes_over a variable", set())


class AdjacentKeywords(unittest.TestCase):
    def test_a_keyword_before_a_keyword_still_finds_the_reference(self):
        for text in ("This fix closes #812", "the fix resolves #812", "Resolved: fixes #812"):
            with self.subTest(text=text):
                numbers, unreadable = closing_references(text, REPO)
                self.assertEqual(numbers, {812})
                self.assertEqual(unreadable, [])

    def test_an_unreadable_phrase_is_reported_whole(self):
        _, unreadable = closing_references("fix closes elsewhere/repo#5", REPO)
        self.assertEqual(unreadable, ["closes elsewhere/repo#5"])


class CutHeadlines(unittest.TestCase):
    def pull(self, headline: str, body: str) -> dict:
        data = payload()
        data["commits"][0].update(messageHeadline=headline, messageBody=body)
        return data

    def test_a_keyword_cut_from_its_reference_is_read(self):
        data = self.pull("fix(ci): the gate reads the wrapped binding, closes…", "… #812\n\nWhy.")
        problems = check(data)
        self.assertTrue(any("#812" in problem for problem in problems), problems)

    def test_a_number_cut_in_two_is_ambiguous_not_closed(self):
        data = self.pull("fix(ci): the gate reads the wrapped binding, closes #8…", "…12")
        problems = check(data)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(all("differ" in problem for problem in problems), problems)
        self.assertFalse(any("is closed by commit" in problem for problem in problems), problems)

    def test_a_cut_reading_the_description_names_is_not_a_problem(self):
        data = self.pull("fix(ci): the gate reads the wrapped binding, closes…", "… #812")
        data["closingIssuesReferences"] = [{"number": 812}]
        data["body"] = "| Closes | #812 |\n\nCloses #812"
        self.assertEqual(check(data), [])

    def test_a_body_without_the_mark_is_not_rejoined(self):
        data = self.pull("fix: a closes…", "x #812")
        self.assertEqual(check(data), [])


class TableRow(unittest.TestCase):
    def test_a_gh_n_in_the_row_is_read(self):
        body = "| | |\n|---|---|\n| Closes | GH-88 (high), #81 |\n"
        self.assertEqual(declared_in_table(body), {88, 81})

    def test_the_house_metadata_row_is_read(self):
        body = "| | |\n|---|---|\n| Closes | #88 (high), #81 (high), #85 (high) |\n"
        self.assertEqual(declared_in_table(body), {88, 81, 85})

    def test_a_row_with_another_label_is_not_a_closure_claim(self):
        self.assertEqual(declared_in_table("| Reviewers | #88 |\n"), set())

    def test_a_bare_keyword_line_is_not_a_table_row(self):
        self.assertEqual(declared_in_table("Closes #88\n"), set())

    def test_a_row_without_a_trailing_pipe_reads_its_own_line_only(self):
        body = "| | |\n|---|---|\n| Closes | #88\n\nCloses #88\nCloses #99\n\n| a | b |\n"
        self.assertEqual(declared_in_table(body), {88})

    def test_a_row_without_a_trailing_pipe_at_the_end_of_the_body_is_read(self):
        self.assertEqual(declared_in_table("| | |\n|---|---|\n| Closes | #88, #81"), {88, 81})

    def test_a_crlf_row_without_a_trailing_pipe_reads_its_own_line_only(self):
        body = "| Closes | #88\r\n\r\nCloses #99\r\n| a | b |\r\n"
        self.assertEqual(declared_in_table(body), {88})

    def test_another_repositorys_issue_in_the_row_is_not_a_local_one(self):
        # A linked local issue beside a row naming another repository's issue of that number is no agreement.
        for cell in ("other/repo#5", "https://github.com/other/repo/issues/5", "#7, other/repo#5"):
            with self.subTest(cell=cell):
                problems = check(payload(body=f"| Closes | {cell} |\n\nCloses #5\nCloses #7\n", linked=(5, 7)))
                self.assertTrue(any("outside" in p and "other/repo" in p for p in problems), problems)
                self.assertTrue(any("#5" in p and "does not say so" in p for p in problems), problems)

    def test_a_short_repo_prefix_in_the_row_is_another_repositorys_reference(self):
        # GitHub links no short `repo#n`; read as this repository's number, it asks for a line closing the wrong issue.
        for cell in ("none: the second half of blueprint-harness#764's frontend step", "web.app#764", "x_y-z#764"):
            with self.subTest(cell=cell):
                problems = check(payload(body=f"| Closes | {cell} |\n"))
                self.assertTrue(any("outside" in p and "#764" in p for p in problems), problems)
                self.assertFalse(any("GitHub links nothing" in p for p in problems), problems)

    def test_this_repositorys_own_prefix_or_url_in_the_row_is_local(self):
        short = REPO.rpartition("/")[2]
        for cell in (
            f"{REPO}#5",
            f"https://github.com/{REPO}/issues/5",
            f"{REPO.upper()}#5",
            f"{short}#5",
            f"{short.upper()}#5"
        ):
            with self.subTest(cell=cell):
                self.assertEqual([], check(payload(body=f"| Closes | {cell} |\n\nCloses #5\n", linked=(5,))))

    def test_a_reference_in_underscore_emphasis_in_the_row_is_read(self):
        # Each names this repository's issue; a `\b` after the number, or a prefix taking the leading `_`, once read none.
        short = REPO.rpartition("/")[2]
        for cell in (
            "_#5_",
            "__#5__",
            "_GH-5_",
            "__gh-5__",
            f"_https://github.com/{REPO}/issues/5_",
            f"_{short}#5_",
            f"__{REPO}#5__",
        ):
            with self.subTest(cell=cell):
                self.assertEqual([], check(payload(body=f"| Closes | {cell} |\n\nCloses #5\n", linked=(5,))))

    def test_another_repositorys_reference_in_underscore_emphasis_is_still_foreign(self):
        for cell in ("_web.app#764_", "__other/repo#764__", "_https://github.com/other/repo/issues/764_"):
            with self.subTest(cell=cell):
                problems = check(payload(body=f"| Closes | {cell} |\n"))
                self.assertTrue(any("outside" in p and "764" in p for p in problems), problems)


class Repository(unittest.TestCase):
    def test_the_repository_comes_from_the_pull_request_url(self):
        self.assertEqual(repository_of(f"https://github.com/{REPO}/pull/117"), REPO)

    def test_an_issue_url_is_not_a_pull_request_url(self):
        self.assertIsNone(repository_of(f"https://github.com/{REPO}/issues/117"))


class Directions(unittest.TestCase):
    def test_over_closing_is_caught(self):
        """A commit keyword the description omits still closes on merge."""
        problems = check(payload(
            body="| Closes | #31, #32, #55 |\n\nCloses #31\nCloses #32\nCloses #55\n",
            commit_messages=(
                "fix: a\n\nCloses #30",
                "fix: b\n\nCloses #31",
                "fix: c\n\nCloses #32",
                "fix: d\n\nCloses #55",
                "fix: e\n\nCloses #56",
            ),
            linked=(31, 32, 55),
        ))
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any("#30" in problem for problem in problems), problems)
        self.assertTrue(any("#56" in problem for problem in problems), problems)

    def test_under_closing_is_caught(self):
        """Keywords in the table cell alone link nothing."""
        problems = check(payload(
            body="| | |\n|---|---|\n| Closes | #84, #70, #40 |\n",
            commit_messages=("docs: a", "docs: b"),
            linked=(),
        ))
        self.assertEqual(len(problems), 3, problems)
        for number in (84, 70, 40):
            self.assertTrue(any(f"#{number}" in problem for problem in problems), problems)

    def test_a_linked_issue_the_table_omits_is_caught(self):
        problems = check(payload(
            body="Closes #77\n",
            commit_messages=("docs: a",),
            linked=(77,),
        ))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("#77", problems[0])

    def test_a_row_without_a_trailing_pipe_cannot_hide_an_omission(self):
        """The cell stops at its line, so a later pipe cannot pad it."""
        problems = check(payload(
            body="| Closes | #88\n\nCloses #88\nCloses #99\n\n| a | b |\n",
            commit_messages=("docs: a",),
            linked=(88, 99),
        ))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("#99", problems[0])

    def test_a_foreign_closing_reference_does_not_cover_a_local_number(self):
        """A foreign entry linked by hand must not hide a local issue with its number."""
        data = payload(
            body="| Closes | #7 |\n\nCloses #7\n",
            commit_messages=("fix: a\n\nCloses #7",),
        )
        data["closingIssuesReferences"] = [
            {"number": 7, "url": "https://github.com/other/repo/issues/7"}]
        problems = check(data)
        self.assertTrue(any("other/repo#7" in problem for problem in problems), problems)
        self.assertTrue(any("#7 is closed by commit" in problem for problem in problems), problems)

    def test_a_local_entry_with_a_url_is_still_linked(self):
        data = payload(
            body="| Closes | #7 |\n\nCloses #7\n",
            commit_messages=("fix: a\n\nCloses #7",),
        )
        data["closingIssuesReferences"] = [
            {"number": 7, "url": f"https://github.com/{REPO}/issues/7"}]
        self.assertEqual(check(data), [])

    def test_the_house_form_done_right_passes(self):
        self.assertEqual(
            check(payload(
                body="| | |\n|---|---|\n| Closes | #88 (high) |\n\nCloses #88\n",
                commit_messages=("fix: a\n\nCloses #88",),
                linked=(88,),
            )),
            [])

    def test_a_description_closure_no_commit_repeats_passes(self):
        """NoCommitRepeatsIt: a closure made only in the description is allowed.

        A `linked - from_commits` check would make a commit keyword mandatory
        and fail this.
        """
        self.assertEqual(
            check(payload(
                body="| | |\n|---|---|\n| Closes | #77 |\n\nCloses #77\n",
                commit_messages=("fix: a", "docs: b"),
                linked=(77,),
            )),
            [])

    def test_a_pull_request_closing_nothing_passes(self):
        self.assertEqual(
            check(payload(
                body="Some prose that closes the naive spelling and nothing more.",
                commit_messages=("docs: a",),
                linked=(),
            )),
            [])


class BeforeItIsPublished(unittest.TestCase):
    """A description alone, judged as `check` judges it once GitHub links what its closing lines name."""

    BODIES = (
        ("| Closes | #5, #6 |\n\nCloses #5\nCloses #6\n", (5, 6), 0),
        ("No issue.\n", (), 0),
        ("| Closes | #5 |\n", (), 1),
        ("Closes #5\n", (5,), 1),
        ("| Closes | #6 |\n\nCloses #5\n", (5,), 2),
        ("| Closes | other/repo#5 |\n", (), 1),
        ("| Closes | #5 |\n\nCloses #5\nCloses other/repo#7\n", (5,), 1),
    )

    def test_it_finds_what_the_open_pull_request_would_be_refused_for(self):
        for body, linked, count in self.BODIES:
            with self.subTest(body=body):
                problems = check_body(body, REPO)
                self.assertEqual(count, len(problems), problems)
                self.assertEqual(sorted(check(payload(body=body, linked=linked))), sorted(problems))

    def run_gate(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(Path(__file__).with_name("closure_gate.py")), *args],
            input=b"",
            capture_output=True)

    def test_the_command_line_judges_the_file(self):
        with tempfile.TemporaryDirectory() as held:
            body = Path(held, "body.md")
            for data, code in (
                ("Closes #5 — “quoted”\n".encode("utf-8"), 1),
                ("| Closes | #5 |\n\nCloses #5\n".encode("utf-8"), 0),
                (b"\xff", 2)
            ):
                with self.subTest(data=data):
                    body.write_bytes(data)
                    result = self.run_gate("--body", str(body), "--repository", REPO)
                    self.assertEqual(code, result.returncode, result.stderr)
                    self.assertNotIn(b"Traceback", result.stderr)
            for args in (("--body", str(body)), ("--repository", REPO)):
                with self.subTest(args=args):
                    self.assertEqual(2, self.run_gate(*args).returncode)


class ADispatchedGroup(unittest.TestCase):
    """A dispatched executor's description must close each issue of its group or name it as left open.

    The night's body had no `| Closes |` row and named its issue only by its group tag: it closed nothing, agreed with
    itself, and merged green with the issue still open.
    """

    def test_a_description_that_closes_nothing_is_refused(self):
        for body in ("Fixes the gate for #F2-27.\n", "No issue.\n", "| Closes | #6 |\n\nCloses #6\n"):
            with self.subTest(body=body):
                problems = check_body(body, REPO, {5})
                self.assertEqual(1, len(problems), problems)
                self.assertIn("#5", problems[0])

    def test_each_issue_closed_or_named_as_left_open_passes(self):
        body = ("| Closes | #5 (low) |\n\nCloses #5\nRefs #6\nPart of: #7\n"
                "The rest of #8 waits on a later part, `Refs` **#8**.\n")
        self.assertEqual([], check_body(body, REPO, {5, 6, 7, 8}))

    def test_a_number_only_mentioned_is_not_named_as_left_open(self):
        for body in ("Left #5 alone.\n", "Prefs #5\n", "Refs #51\n", "Refs other/repo#5\n"):
            with self.subTest(body=body):
                self.assertEqual(1, len(check_body(body, REPO, {5})), body)

    def test_with_no_group_nothing_is_asked(self):
        self.assertEqual([], check_body("No issue.\n", REPO))

    def test_the_command_line_takes_the_group_only_beside_a_body(self):
        gate = str(Path(__file__).with_name("closure_gate.py"))
        with tempfile.TemporaryDirectory() as held:
            body = Path(held, "body.md")
            body.write_bytes(b"| Closes | #5 |\n\nCloses #5\n")
            for group, code in (("5", 0), ("5 6", 1), ("6", 1), ("", 2), ("5,6", 2), ("#5", 2)):
                with self.subTest(group=group):
                    result = subprocess.run(
                        [sys.executable, gate, "--body", str(body), "--repository", REPO, "--group", group],
                        input=b"",
                        capture_output=True)
                    self.assertEqual(code, result.returncode, result.stderr)
            self.assertEqual(
                2,
                subprocess.run([sys.executable, gate, "--group", "5"], input=b"{}", capture_output=True).returncode)


class FailsClosed(unittest.TestCase):
    """The gate must never report a pass over a subject it did not read."""

    def test_every_required_field_is_reported_when_absent(self):
        """One case per field, spelled out here.

        A loop over `REQUIRED_FIELDS` would pass whatever that list contains,
        including a list an edit shortened.
        """
        for field in ("number", "url", "body", "commits", "closingIssuesReferences", "headRefOid"):
            with self.subTest(field=field):
                broken = payload()
                del broken[field]
                problems = check(broken)
                self.assertEqual(len(problems), 1, (field, problems))
                self.assertIn(field, problems[0])

    def test_a_commit_list_missing_the_head_is_refused(self):
        """A read taken before GitHub has indexed the newest push.

        The list lacks the commit that may carry a keyword, which fails in the
        silent direction.
        """
        stale = payload(commit_messages=("fix: a\n\nCloses #7",), head_ref_oid=oid(9))
        problems = check(stale)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("stale or truncated", problems[0])

    def test_a_fresh_read_naming_the_newest_commit_is_judged(self):
        """The guard must not refuse the ordinary case it was written beside."""
        self.assertEqual(
            check(payload(
                body="| Closes | #7 |\n\nCloses #7\n",
                commit_messages=("fix: a", "fix: b\n\nCloses #7"),
                linked=(7,),
            )),
            [])

    def test_a_commit_list_at_the_page_size_is_refused(self):
        problems = check(payload(
            body="| | |\n|---|---|\n| Closes | #88 |\n\nCloses #88\n",
            commit_messages=tuple(f"fix: {i}\n\nCloses #88" for i in range(100)),
            linked=(88,),
        ))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("paginated endpoint", problems[0])

    def test_a_commit_list_below_the_page_size_is_judged(self):
        """The boundary is a boundary, not a permanent refusal."""
        self.assertEqual(
            check(payload(
                body="| | |\n|---|---|\n| Closes | #88 |\n\nCloses #88\n",
                commit_messages=tuple(f"fix: {i}\n\nCloses #88" for i in range(99)),
                linked=(88,),
            )),
            [])

    def test_a_linked_list_at_the_page_size_is_judged_not_refused(self):
        """The commit guard must not gain a twin here.

        `gh` preloads `closingIssuesReferences` through every page, so a list
        this long is complete.
        """
        numbers = tuple(range(1, 101))
        cell = " ".join(f"#{n}" for n in numbers)
        self.assertEqual(
            check(payload(
                body=f"| | |\n|---|---|\n| Closes | {cell} |\n",
                commit_messages=("fix: a",),
                linked=numbers,
            )),
            [])

    def test_a_missing_field_is_a_problem_not_a_pass(self):
        broken = payload()
        del broken["commits"]
        problems = check(broken)
        self.assertEqual(len(problems), 1)
        self.assertIn("commits", problems[0])

    def test_a_pull_request_with_no_commits_is_refused(self):
        empty = payload()
        empty["commits"] = []
        self.assertEqual(len(check(empty)), 1)

    def test_a_url_that_is_not_a_pull_request_is_refused(self):
        self.assertEqual(len(check(payload(url="https://example.com/"))), 1)

    def test_an_unreadable_keyword_in_a_commit_is_a_problem(self):
        problems = check(payload(
            commit_messages=("fix: a\n\nCloses elsewhere/repo#5",),
        ))
        self.assertTrue(any("elsewhere/repo#5" in problem for problem in problems), problems)


class DependabotDescription(unittest.TestCase):
    NOTES = (
        "Updated a from 1 to 2.\n\n<details>\n<summary>Release notes</summary>\n\n"
        "* Fix a range check - Fixes #​7565 #7566\n\n</details>\n"
    )
    DEPENDABOT = {"is_bot": True, "login": "app/dependabot"}

    def test_a_note_in_the_release_notes_is_not_read(self):
        self.assertEqual(check(payload(body=self.NOTES, author=self.DEPENDABOT)), [])

    def test_the_same_note_is_a_problem_for_any_other_author(self):
        problems = check(payload(body=self.NOTES))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("7565", problems[0])

    def test_a_human_cannot_borrow_the_login(self):
        human = {"is_bot": False, "login": "app/dependabot"}
        self.assertEqual(len(check(payload(body=self.NOTES, author=human))), 1)

    def test_a_keyword_outside_the_details_block_is_still_read(self):
        problems = check(payload(body=self.NOTES + "\nFixes elsewhere/repo#5\n", author=self.DEPENDABOT))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("elsewhere/repo#5", problems[0])

    def test_a_commit_keyword_is_read_whatever_the_author(self):
        problems = check(payload(
            body=self.NOTES,
            commit_messages=("chore: bump\n\nFixes elsewhere/repo#5",),
            author=self.DEPENDABOT,
        ))
        self.assertTrue(any("elsewhere/repo#5" in problem for problem in problems), problems)

    def test_a_link_github_makes_is_still_compared(self):
        problems = check(payload(body=self.NOTES, linked=(12,), author=self.DEPENDABOT))
        self.assertTrue(any("#12" in problem for problem in problems), problems)

    def test_a_block_nested_in_the_release_notes_is_skipped_whole(self):
        nested = (
            "<details>\n<summary>Release notes</summary>\n"
            "<details>\n<summary>Inner</summary>\nx\n</details>\n"
            "* Fixes #​7565\n</details>\n"
        )
        self.assertEqual(check(payload(body=nested, author=self.DEPENDABOT)), [])

    LINKED_NOTES = (
        "Updated a from 1 to 2.\n\n<details>\n<summary>Release notes</summary>\n\n"
        "* closes [#3227](https://github.com/stryker-mutator/stryker-net/issues/3227)\n\n"
        "</details>\n"
    )
    UPSTREAM = {"number": 3227, "url": "https://github.com/stryker-mutator/stryker-net/issues/3227"}

    def _linked(self, body, author):
        data = payload(body=body, author=author)
        data["closingIssuesReferences"] = [self.UPSTREAM]
        return check(data)

    def test_a_foreign_link_from_the_release_notes_is_excused(self):
        self.assertEqual(self._linked(self.LINKED_NOTES, self.DEPENDABOT), [])

    def test_the_same_foreign_link_is_refused_for_any_other_author(self):
        problems = self._linked(self.LINKED_NOTES, {"is_bot": False, "login": "someone"})
        self.assertTrue(any("stryker-mutator/stryker-net#3227" in p for p in problems), problems)

    def test_a_foreign_link_outside_the_details_block_is_still_refused(self):
        body = self.LINKED_NOTES + "\nsee https://github.com/stryker-mutator/stryker-net/issues/3227\n"
        problems = self._linked(body, self.DEPENDABOT)
        self.assertTrue(any("stryker-mutator/stryker-net#3227" in p for p in problems), problems)

    def test_a_foreign_link_the_notes_do_not_hold_is_still_refused(self):
        problems = self._linked(self.NOTES, self.DEPENDABOT)
        self.assertTrue(any("stryker-mutator/stryker-net#3227" in p for p in problems), problems)

    def test_a_longer_issue_number_in_the_notes_does_not_excuse_a_shorter_one(self):
        data = payload(body=self.LINKED_NOTES, author=self.DEPENDABOT)
        data["closingIssuesReferences"] = [
            {"number": 3, "url": "https://github.com/stryker-mutator/stryker-net/issues/3"}]
        problems = check(data)
        self.assertTrue(any("stryker-mutator/stryker-net#3" in p for p in problems), problems)

    def test_a_payload_without_author_is_read_whole(self):
        legacy = payload(body=self.NOTES)
        del legacy["author"]
        self.assertEqual(len(check(legacy)), 1)


class ARedMainsCause(unittest.TestCase):
    """A pull request closing a `main is red` issue names the cause and a commit in a `| Cause |` row."""

    TABLE = "| | |\n|---|---|\n| Closes | #7 (high) |\n"

    def judge(self, body: str, title: str | None = "main is red: ci") -> list[str]:
        data = payload(body=self.TABLE + body + "\nCloses #7\n", linked=(7,))
        if title is not None:
            data["closingIssuesReferences"][0]["title"] = title
        return check(data)

    def test_a_close_with_no_cause_row_is_refused(self):
        problems = self.judge("")
        self.assertEqual(1, len(problems), problems)
        self.assertIn("#7, a `main is red` issue, and no `| Cause |` row", problems[0])

    def test_the_bare_title_is_a_red_main_too(self):
        self.assertEqual(1, len(self.judge("", title="main is red")))

    def test_a_cause_row_naming_no_commit_is_refused(self):
        self.assertEqual(1, len(self.judge("| Cause | a flake |\n")))

    def test_a_cause_row_naming_a_commit_passes(self):
        self.assertEqual([], self.judge("| Cause | `test_dispatch_sync` reused a pid on Windows, at 1f98246eb |\n"))

    def test_a_cause_row_holding_a_whole_oid_in_backticks_passes(self):
        self.assertEqual([], self.judge(f"| Cause | the runner image, at `{oid(3)}` |\n"))

    def test_hex_inside_a_word_or_under_seven_digits_is_no_commit(self):
        self.assertEqual(1, len(self.judge("| Cause | build at 5681a028x, then at 5681a0 |\n")))

    def test_a_run_id_is_no_commit(self):
        # Seven decimal digits are hex too, and a flake's natural citation is its run.
        self.assertEqual(
            1,
            len(self.judge(
                "| Cause | a flake, https://github.com/o/r/actions/runs/12345678901 and run 12345678901 |\n")))

    def test_another_issue_asks_for_no_cause(self):
        self.assertEqual([], self.judge("", title="main is redder than it was"))
        self.assertEqual([], self.judge("", title="the main is red"))

    def test_an_entry_with_no_title_asks_for_none(self):
        # `gh pr view` carries none, so `pr-closure-input.sh` and an older workflow judge as before.
        self.assertEqual([], self.judge("", title=None))

    def test_a_red_main_only_named_left_open_asks_for_none(self):
        data = payload(body="Refs #7\n", linked=())
        data["closingIssuesReferences"] = []
        self.assertEqual([], check(data))


class TheInput(unittest.TestCase):
    """stdin is `gh`'s UTF-8 whatever the locale says, the local pipe included."""

    GATE = Path(__file__).with_name("closure_gate.py")

    def run_gate(self, data: bytes) -> subprocess.CompletedProcess:
        # cp1252 is what a Windows console hands Python, and it has no
        # character for 0x9D, the last byte of a right double quote.
        env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
        return subprocess.run([sys.executable, str(self.GATE)], input=data, capture_output=True, env=env)

    def test_utf8_on_stdin_is_read_as_utf8_whatever_the_locale(self):
        text = json.dumps(payload(body="a “quoted” body"), ensure_ascii=False)
        result = self.run_gate(text.encode("utf-8"))
        self.assertEqual(0, result.returncode, result.stderr.decode("utf-8", "replace"))

    def test_stdin_that_is_not_utf8_is_refused_with_a_verdict(self):
        result = self.run_gate(b'{"body": "\xff"}')
        self.assertEqual(2, result.returncode)
        self.assertIn(b"not UTF-8", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
