"""gh-issue-batch.sh: a low finding a pull request leaves open goes on its repository's one `Low findings batch`.

A stub `gh` first on PATH, so a check that regressed cannot touch a real issue, answers the open list, the batch's body
and the repository, and records each call and its stdin. A stub `date` gives the script one day, whatever the clock.
"""

import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from datetime import date
from pathlib import Path

import dispatch_board
from review_helpers import (
    BASH,
    COMMANDS,
    issue_helpers,
    setUpModule,
)

HARNESS_REPO = "alexander-shamray/blueprint-harness"
HERE_REPO = "someone/target"
TITLE = "Low findings batch"
HAND_TRAILER = "Filed by hand rather than by a sweep: no second auditor verified it at filing."
ITEM = "`payload/a.sh:12` — left by #900, found by its review round 2: the loop reads one line too few. Fix: read to EOF."
DAY = date(2026, 11, 3)
ADDED = f"{ITEM} (added {DAY.isoformat()})"


class LowFindingsGoOnOneBatch(unittest.TestCase):
    def setUp(self):
        self.helper = issue_helpers(self) / "gh-issue-batch.sh"
        self.dir = tempfile.mkdtemp(prefix="batch-stub-")
        d = Path(self.dir)
        gh = d / "gh"
        gh.write_text(
            textwrap.dedent(
                f"""\
                #!/usr/bin/env bash
                printf '%s\\n' "$*" >> {(d / 'argv').as_posix()!r}
                case "$*" in
                  "repo view "*"--json visibility"*) echo PUBLIC; exit 0 ;;
                  "repo view"*) echo {HERE_REPO!r}; exit 0 ;;
                  "label list"*) printf 'bug\\nlow\\nharness\\ntest\\ncode\\ndocumentation\\n'; exit 0 ;;
                  "issue list"*)
                    [ ! -e {(d / 'listfail').as_posix()!r} ] || {{ echo "stub gh: list failed" >&2; exit 1; }}
                    cat {(d / 'list').as_posix()!r} 2>/dev/null
                    exit 0
                    ;;
                  "issue view "*"--json state,author,title"*) cat {(d / 'known').as_posix()!r}; exit 0 ;;
                  "issue view "*"--json comments"*) cat {(d / 'comments').as_posix()!r} 2>/dev/null; exit 0 ;;
                  "issue view"*) cat {(d / 'current').as_posix()!r}; exit 0 ;;
                  "issue edit"*)
                    cat > {(d / 'edited').as_posix()!r}
                    # What GitHub holds next: the edit, and an item another session added since the read, if a case has one.
                    cat {(d / 'edited').as_posix()!r} {(d / 'late').as_posix()!r} > {(d / 'current').as_posix()!r} 2>/dev/null
                    exit 0
                    ;;
                  "issue close"*) exit 0 ;;
                  "issue comment"*) cat > {(d / 'comment').as_posix()!r}; exit 0 ;;
                  "issue create"*)
                    cat > {(d / 'created').as_posix()!r}
                    echo "https://github.com/x/y/issues/77"
                    exit 0
                    ;;
                esac
                echo "stub gh: unexpected call: $*" >&2
                exit 99
                """
            ),
            encoding="utf-8",
        )
        gh.chmod(0o755)
        clock = d / "date"
        clock.write_text(
            f'#!/usr/bin/env bash\n[ "$*" = +%F ] || exec /bin/date "$@"\necho {DAY.isoformat()}\n',
            encoding="utf-8")
        clock.chmod(0o755)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_helper(self, *args, item=ITEM + "\n"):
        env = dict(os.environ)
        # A dispatched run places no task-list row, so the filing writes none here either.
        env["HARNESS_DISPATCHED"] = "1"
        # First inside the shell: Git for Windows' `bin\bash.exe` puts its own `date` ahead of the PATH it inherits.
        first = 'PATH="$(cd "$0" && pwd):$PATH"; exec bash "$@"'
        return subprocess.run(
            [BASH, "-c", first, self.dir, str(self.helper), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            input=item,
            env=env)

    def calls(self):
        f = Path(self.dir) / "argv"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def read(self, name):
        f = Path(self.dir) / name
        return f.read_text(encoding="utf-8") if f.exists() else None

    def open_issues(self, *rows, owner):
        """The open issues `issue list` answers with: `(number, title)`, or `(number, title, author)`."""
        lines = ("\t".join(str(f) for f in (row[0], row[2] if len(row) > 2 else owner, row[1])) + "\n"
                 for row in rows)
        Path(self.dir, "list").write_text("".join(lines), encoding="utf-8", newline="")

    def batch_body(self, *items):
        rows = "".join(f"- {item}\n" for item in items)
        Path(self.dir, "current").write_text(
            f"Low findings left open.\n\n{rows}\n{HAND_TRAILER}\n",
            encoding="utf-8",
            newline="")

    def test_with_no_batch_open_the_first_item_files_it(self):
        for where, repo, owner in (("harness", HARNESS_REPO, "alexander-shamray"), ("here", HERE_REPO, "someone")):
            with self.subTest(where=where):
                for name in ("argv", "created", "list"):
                    Path(self.dir, name).unlink(missing_ok=True)
                self.open_issues((5, "Low findings left by #4: a title"), (6, TITLE, "stranger"), owner=owner)
                result = self.run_helper(where, "harness")
                self.assertEqual(0, result.returncode, result.stderr)
                creates = [c for c in self.calls() if c.startswith("issue create ")]
                self.assertEqual(1, len(creates), self.calls())
                self.assertIn(f"--repo {repo}", creates[0])
                self.assertIn(f"--title {TITLE}", creates[0])
                for label in ("bug", "low", "harness"):
                    self.assertIn(f"--label {label}", creates[0])
                body = self.read("created")
                self.assertIn(f"- [ ] {ADDED}\n", body)
                self.assertEqual(HAND_TRAILER, body.rstrip().splitlines()[-1])
                self.assertEqual([], [c for c in self.calls() if c.startswith(("issue edit", "issue comment"))])

    def test_an_item_joins_the_owners_open_batch_before_its_trailer(self):
        self.open_issues((30, "something else"), (31, TITLE), owner="someone")
        self.batch_body("[x] `b.py:3` — left by #800, round 1. Fix: x.")
        result = self.run_helper("here", "code,test")
        self.assertEqual(0, result.returncode, result.stderr)
        edits = [c for c in self.calls() if c.startswith("issue edit ")]
        self.assertEqual(1, len(edits), self.calls())
        self.assertTrue(edits[0].startswith(f"issue edit 31 --repo {HERE_REPO}"), edits[0])
        self.assertIn("--add-label code --add-label test", edits[0])
        self.assertEqual([], [c for c in self.calls() if c.startswith("issue create ")])
        lines = self.read("edited").rstrip().splitlines()
        self.assertEqual(HAND_TRAILER, lines[-1])
        self.assertEqual(f"- [ ] {ADDED}", lines[-3])
        # The board reads the item back with the day it was added, which is what its three days count from.
        self.assertEqual([DAY], dispatch_board.batch_items(self.read("edited")))
        self.assertEqual("- [x] `b.py:3` — left by #800, round 1. Fix: x.", lines[-4])

    def test_the_oldest_of_two_open_batches_takes_the_item(self):
        self.open_issues((52, TITLE), (41, TITLE), owner="alexander-shamray")
        self.batch_body()
        self.assertEqual(0, self.run_helper("harness", "documentation").returncode)
        self.assertEqual(1, len([c for c in self.calls() if c.startswith(f"issue edit 41 --repo {HARNESS_REPO}")]))

    def test_a_duplicate_item_is_refused_by_file_and_line(self):
        for state in (" ", "x", "X"):
            with self.subTest(state=state):
                Path(self.dir, "argv").unlink(missing_ok=True)
                self.open_issues((31, TITLE), owner="someone")
                self.batch_body(f"[{state}] `payload/a.sh:12` — left by #850, another wording. Fix: y.")
                result = self.run_helper("here", "harness")
                self.assertEqual(4, result.returncode, result.stderr)
                self.assertIn("already holds an item for payload/a.sh:12", result.stderr)
                self.assertEqual([], [c for c in self.calls() if c.startswith(("issue edit", "issue create"))])

    def test_another_line_of_the_same_file_is_not_a_duplicate(self):
        self.open_issues((31, TITLE), owner="someone")
        self.batch_body(
            "[ ] `payload/a.sh:120` — left by #850. Fix: y.",
            "[ ] `payload/a.sh:1` — left by #851. Fix: y.")
        self.assertEqual(0, self.run_helper("here", "harness").returncode)
        self.assertEqual(1, len([c for c in self.calls() if c.startswith("issue edit ")]))

    def test_an_item_outside_its_shape_reaches_no_gh(self):
        for item, reason in (
            ("a.sh:12 — #9. Fix: x.\n", "does not open with its `file:line`"),
            ("`a.sh` — #9. Fix: x.\n", "does not open with its `file:line`"),
            ("`a.sh:12` — no pull request. Fix: x.\n", "names no pull request"),
            (f"{ITEM}\n{ITEM}\n", "more than one line"),
            ("", "does not open with its `file:line`")
        ):
            with self.subTest(item=item):
                result = self.run_helper("here", "harness", item=item)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertIn(reason, result.stderr)
                self.assertEqual([], self.calls())

    def test_the_runbooks_citation_of_a_private_targets_sync_is_an_item_the_helper_takes(self):
        # Worded with no number, the item was refused, so a finding from such a sync could not be filed as told.
        text = " ".join((COMMANDS / "ship.md").read_text(encoding="utf-8").split())
        cited = re.findall(r"a private target's sync[^);]*? from one", text)
        self.assertEqual(2, len(cited), cited)
        for form in cited:
            with self.subTest(form=form):
                form = form.removesuffix(" from one").removesuffix(" ``").replace("<n>", "150")
                self.open_issues((31, TITLE), owner="alexander-shamray")
                self.batch_body("[ ] `b.py:3` — left by #800. Fix: x.")
                result = self.run_helper(
                    "harness",
                    "harness",
                    item=f"`payload/a.sh:12` found by the review of {form}. Fix: x.\n")
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn(f"of {form}. Fix: x.", self.read("edited"))

    def test_a_repository_or_area_outside_the_set_is_refused(self):
        for args in (("there", "harness"), ("here", "security"), ("harness",), ("here", "code", "x")):
            with self.subTest(args=args):
                result = self.run_helper(*args)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual([], self.calls())

    def test_a_failed_search_touches_nothing(self):
        Path(self.dir, "listfail").write_text("", encoding="utf-8")
        result = self.run_helper("harness", "harness")
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertEqual([], [c for c in self.calls() if c.startswith(("issue edit", "issue create"))])

    def tick(self, *args, keys, known=f"OPEN\tsomeone\t{TITLE}"):
        Path(self.dir, "known").write_text(known + "\n", encoding="utf-8", newline="")
        return self.run_helper("tick", *args, item="".join(f"{key}\n" for key in keys))

    def writes(self):
        return [c for c in self.calls() if c.startswith(("issue edit", "issue close", "issue create"))]

    def test_the_last_tick_closes_the_batch_and_an_earlier_one_does_not(self):
        self.batch_body("[x] `b.py:3` — left by #800.", "[ ] `c.py:4` — left by #801.", "[ ] `d.py:5` — left by #802.")
        result = self.tick("31", keys=["`c.py:4`"])
        self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)
        self.assertEqual([f"issue edit 31 --repo {HERE_REPO} --body-file -"], self.writes())
        self.assertEqual(
            ["- [x] `b.py:3` — left by #800.", "- [x] `c.py:4` — left by #801.", "- [ ] `d.py:5` — left by #802."],
            [text for text in self.read("edited").splitlines() if text.startswith("- ")])
        result = self.tick("31", "77", keys=["d.py:5"])
        self.assertEqual(
            (0, "closed batch #31: every item is ticked\n"),
            (result.returncode, result.stdout),
            result.stderr)
        self.assertEqual(f"issue close 31 --repo {HERE_REPO} --reason completed", self.writes()[-1])
        lines = self.read("edited").rstrip().splitlines()
        self.assertIn("- [x] `d.py:5` — left by #802.; filed as #77", lines)
        self.assertEqual(HAND_TRAILER, lines[-1])

    def test_an_item_added_during_the_tick_keeps_the_batch_open(self):
        self.batch_body("[ ] `c.py:4` — left by #801.")
        Path(self.dir, "late").write_text("- [ ] `e.py:6` — left by #803.\n", encoding="utf-8", newline="")
        result = self.tick("31", keys=["c.py:4"])
        self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)
        self.assertNotIn("issue close", " ".join(self.writes()))

    def test_a_tick_of_crlf_text_keeps_its_line_ends(self):
        Path(self.dir, "current").write_text(
            "Left open.\r\n\r\n- [ ] `c.py:4` — x.\r\n- [ ] `d.py:5` — y.\r\n",
            encoding="utf-8",
            newline="")
        result = self.tick("31", "77", keys=["c.py:4", "d.py:5"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("closed batch #31", result.stdout)
        self.assertIn(b"- [x] `c.py:4` \xe2\x80\x94 x.; filed as #77\r\n", Path(self.dir, "edited").read_bytes())

    def comments(self, *lines, newline="\n"):
        Path(self.dir, "comments").write_text("".join(line + newline for line in lines), encoding="utf-8", newline="")

    def test_an_item_written_by_hand_is_ticked_by_its_file_and_line(self):
        for row, key in (
            ("- [ ] c.py:4 — left by #801.", "c.py:4"),
            ("* [ ] `c.py:4` — left by #801.", "c.py:4"),
            ("  + [ ] **c.py:4**: left by #801.", "c.py:4"),
            ("- [ ] In `dir/c.py:4` the loop stops early (#801).", "dir/c.py:4")
        ):
            with self.subTest(row=row):
                Path(self.dir, "current").write_text(
                    f"Left open.\n\n{row}\n\n{HAND_TRAILER}\n",
                    encoding="utf-8",
                    newline="")
                result = self.tick("31", keys=[key])
                self.assertEqual(
                    (0, "closed batch #31: every item is ticked\n"),
                    (result.returncode, result.stdout),
                    result.stderr)
                self.assertIn(row.replace("[ ]", "[x]") + "\n", self.read("edited"))

    def test_a_mention_does_not_tick_an_item_opening_with_its_own_file_and_line(self):
        self.batch_body("[ ] `c.py:4` — and d.py:5 too.", "[ ] In d.py:5 the loop stops early.")
        result = self.tick("31", keys=["d.py:5"])
        self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)
        self.assertIn("- [ ] `c.py:4` — and d.py:5 too.\n", self.read("edited"))
        self.assertIn("- [x] In d.py:5 the loop stops early.\n", self.read("edited"))

    def test_an_item_with_no_file_and_line_is_ticked_by_its_whole_line(self):
        self.batch_body("[ ] The README names no owner.", "[ ] The README names no owner. Nor a licence.")
        result = self.tick("31", keys=["- [ ] The README names no owner."])
        self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)
        self.assertIn("- [x] The README names no owner.\n", self.read("edited"))
        self.assertIn("- [ ] The README names no owner. Nor a licence.\n", self.read("edited"))

    def test_two_items_that_only_mention_one_file_and_line_are_not_guessed_between(self):
        self.batch_body("[ ] In d.py:5 the loop stops early.", "[ ] Beside d.py:5 the name is wrong.")
        result = self.tick("31", keys=["d.py:5"])
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertIn("more than one item mentions d.py:5", result.stderr)
        self.assertEqual([], self.writes())

    def test_an_item_added_as_a_comment_keeps_the_batch_open(self):
        for line in (
            "- [ ] e.py:6 — left by #803.",
            "`e.py:6` — left by #803.",
            "- `e.py:6` — left by #803.",
            "- [ ] The README names no owner."
        ):
            with self.subTest(line=line):
                self.batch_body("[ ] `c.py:4` — left by #801.")
                self.comments("#1208 landed it. Left: the fourth, `z.py:1`.", line, "- [x] `y.py:2` — done.")
                result = self.tick("31", keys=["c.py:4"])
                self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)
                self.assertNotIn("issue close", " ".join(self.writes()))
        # Only the owner's comments hold items: a stranger's is filtered out by the read itself.
        self.assertTrue([c for c in self.calls() if "--json comments" in c and '== "someone"' in c], self.calls())

    def test_a_tick_takes_a_comment_item_into_the_body_and_closes(self):
        self.batch_body("[ ] `c.py:4` — left by #801.")
        self.comments("- [ ] e.py:6 — left by #803.", "- [ ] The README names no owner.", newline="\r\n")
        result = self.tick("31", "77", keys=["c.py:4", "e.py:6", "- [ ] The README names no owner."])
        self.assertEqual(
            (0, "closed batch #31: every item is ticked\n"),
            (result.returncode, result.stdout),
            result.stderr)
        lines = self.read("edited").rstrip().splitlines()
        self.assertEqual(
            [
                "- [x] `c.py:4` — left by #801.; filed as #77",
                "- [x] e.py:6 — left by #803.; filed as #77",
                "- [x] The README names no owner.; filed as #77"],
            [text for text in lines if text.startswith("- ")])
        self.assertEqual(HAND_TRAILER, lines[-1])

    def test_a_comments_items_are_ranked_and_refused_with_the_bodys(self):
        self.batch_body("[ ] `c.py:4` — left by #801.")
        self.comments("- [ ] In d.py:5 the loop stops early.", "- [ ] Beside d.py:5 the name is wrong.")
        result = self.tick("31", keys=["d.py:5"])
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertIn("more than one item mentions d.py:5", result.stderr)
        self.assertEqual([], self.writes())
        # A comment's own item is taken before the body's mention of the same line.
        self.batch_body("[ ] In d.py:5 the README cites the wrong flag.")
        self.comments("- [ ] d.py:5 — off by one.")
        result = self.tick("31", keys=["d.py:5"])
        self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)
        self.assertIn("- [ ] In d.py:5 the README cites the wrong flag.\n", self.read("edited"))
        self.assertIn("- [x] d.py:5 — off by one.\n", self.read("edited"))

    def test_a_mention_in_the_body_does_not_hold_a_comments_item(self):
        self.batch_body("[x] In e.py:6 the README cites the wrong flag.", "[ ] `c.py:4` — left by #801.")
        self.comments("- [ ] e.py:6 — off by one.")
        result = self.tick("31", keys=["c.py:4"])
        self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)

    def test_an_item_spaced_wide_after_its_bullet_is_open_to_the_close_and_the_board(self):
        for row in ("-  [ ] `d.py:5` — spaced.", "-\t[ ] `d.py:5` — tabbed."):
            with self.subTest(row=row):
                Path(self.dir, "current").write_text(f"- [ ] `c.py:4` — x.\n{row}\n", encoding="utf-8", newline="")
                result = self.tick("31", keys=["c.py:4"])
                self.assertEqual((0, "batch #31 keeps 1 open\n"), (result.returncode, result.stdout), result.stderr)
                # dispatch_board.py's count of a batch's open items reads the same line.
                self.assertEqual([None], dispatch_board.batch_items(row))

    def test_an_item_written_by_hand_is_a_duplicate_too(self):
        for row in ("[ ] payload/a.sh:12 — by hand.", "[ ] In `payload/a.sh:12` the loop stops early."):
            with self.subTest(row=row):
                Path(self.dir, "argv").unlink(missing_ok=True)
                self.open_issues((31, TITLE), owner="someone")
                self.batch_body(row)
                result = self.run_helper("here", "harness")
                self.assertEqual(4, result.returncode, result.stderr)
                self.assertEqual([], [c for c in self.calls() if c.startswith("issue edit")])

    def test_a_tick_the_batch_does_not_hold_or_of_no_batch_writes_nothing(self):
        self.batch_body("[ ] `c.py:4` — left by #801.")
        for said, args, keys, known in (
                ("holds no item for c.py:40", ("31",), ["c.py:4", "c.py:40"], {}),
                ("not a file:line", ("31",), ["c.py"], {}),
                ("no file:line on stdin", ("31",), [], {}),
                ("usage:", ("31", "#77"), ["c.py:4"], {}),
                ("usage:", ("here",), ["c.py:4"], {}),
                ("is not the owner's open", ("31",), ["c.py:4"], {"known": f"CLOSED\tsomeone\t{TITLE}"}),
                ("is not the owner's open", ("31",), ["c.py:4"], {"known": f"OPEN\tstranger\t{TITLE}"}),
                ("is not the owner's open", ("31",), ["c.py:4"], {"known": "OPEN\tsomeone\tanother issue"})):
            with self.subTest(said=said, args=args, known=known):
                result = self.tick(*args, keys=keys, **known)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertIn(said, result.stderr)
                self.assertEqual([], self.writes())


if __name__ == "__main__":
    unittest.main()
