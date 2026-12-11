"""gh-issue-batch.sh: a low finding a pull request leaves open goes on its repository's one `Low findings batch`.

A stub `gh` sits first on PATH for every case, so a check that regressed cannot touch a real issue; it answers the
open list, the batch's body and the repository, and records each call and what it was handed on stdin.
"""

import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from review_helpers import (
    SCRIPTS,
    BASH,
    setUpModule,
)

HARNESS_REPO = "alexander-shamray/blueprint-harness"
HERE_REPO = "someone/target"
TITLE = "Low findings batch"
HAND_TRAILER = "Filed by hand rather than by a sweep: no second auditor verified it at filing."
ITEM = "`payload/a.sh:12` — left by #900, found by its review round 2: the loop reads one line too few. Fix: read to EOF."


class LowFindingsGoOnOneBatch(unittest.TestCase):
    HELPER = SCRIPTS / "gh-issue-batch.sh"

    def setUp(self):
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
                  "issue view"*) cat {(d / 'current').as_posix()!r}; exit 0 ;;
                  "issue edit"*) cat > {(d / 'edited').as_posix()!r}; exit 0 ;;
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

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_helper(self, *args, item=ITEM + "\n"):
        env = dict(os.environ)
        env["PATH"] = self.dir + os.pathsep + env["PATH"]
        # A dispatched run places no task-list row, so the filing writes none here either.
        env["HARNESS_DISPATCHED"] = "1"
        return subprocess.run([BASH, str(self.HELPER), *args], capture_output=True, text=True,
                              encoding="utf-8", input=item, env=env)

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
        Path(self.dir, "current").write_text(f"Low findings left open.\n\n{rows}\n{HAND_TRAILER}\n",
                                             encoding="utf-8", newline="")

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
                self.assertIn(f"- [ ] {ITEM}\n", body)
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
        self.assertEqual(f"- [ ] {ITEM}", lines[-3])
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
        self.batch_body("[ ] `payload/a.sh:120` — left by #850. Fix: y.", "[ ] `payload/a.sh:1` — left by #851. Fix: y.")
        self.assertEqual(0, self.run_helper("here", "harness").returncode)
        self.assertEqual(1, len([c for c in self.calls() if c.startswith("issue edit ")]))

    def test_an_item_outside_its_shape_reaches_no_gh(self):
        for item, reason in (("a.sh:12 — #9. Fix: x.\n", "does not open with its `file:line`"),
                             ("`a.sh` — #9. Fix: x.\n", "does not open with its `file:line`"),
                             ("`a.sh:12` — no pull request. Fix: x.\n", "names no pull request"),
                             (f"{ITEM}\n{ITEM}\n", "more than one line"),
                             ("", "does not open with its `file:line`")):
            with self.subTest(item=item):
                result = self.run_helper("here", "harness", item=item)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertIn(reason, result.stderr)
                self.assertEqual([], self.calls())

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


if __name__ == "__main__":
    unittest.main()
