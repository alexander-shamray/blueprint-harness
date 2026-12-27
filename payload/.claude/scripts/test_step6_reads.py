"""The tries /ship step 6's reads get when the network drops them, held for every helper that step runs.

One dropped read left a reviewed, green pull request unmerged. Behind a stubbed `gh` that fails
as `gh` does over such a connection and then answers; the write is held to one try until its result has been read.
"""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

import dispatch_board as db
from review_helpers import BASH, COMMANDS, SCRIPTS, code_lines, setUpModule, temp_root  # noqa: F401

SHARED = "gh-read-bound.sh"
OID = "a" * 40
DROPPED = "net/http: TLS handshake timeout"

# Every helper step 6 of ship.md runs, by how the network reaches it. A helper added there fails until it is named here.
READS = {
    "pr-state.sh",
    "pr-checks.sh",
    "main-red-open.sh",
    "main-red-guard.sh",
    "gh-pr-merge.sh",
    "gh-pr-body.sh",
    "pr-for-branch.sh",
    "commit-form.sh",
    "git-rebase-onto-main.sh",
    "git-push-force.sh",
    "git-reword-pr.sh",
    "git-branch-drop.sh"}
# `dispatch_board.py tasks` reads through its own `_read_github`; the others read the checkout alone.
READS_NOTHING = {"git-switch-existing.sh", "git-worktree-remove.sh"}
READS_ITS_OWN_WAY = {"dispatch_board.py"}

# Each call is counted by its kind; the first `STUB_DROPS` of each kind fail as a dropped connection does.
STUB = r"""#!/usr/bin/env bash
kind="$1 $2"; case "$*" in *mergeable*) kind="$kind merge" ;; *"--json state,headRefOid"*) kind="$kind became" ;; esac
file="$STUB_DIR/$(printf '%s' "$kind" | tr -c 'a-z' _)"
seen=$(cat "$file" 2> /dev/null || echo 0); echo $((seen + 1)) > "$file"; echo "$*" >> "$STUB_DIR/calls"
if [ "$seen" -lt "${STUB_DROPS:-0}" ] && [ "$kind" != "pr merge" ] && [ "$kind" != "workflow run" ]; then
  printf 'half an answer'; echo "Post \"https://api.github.com/graphql\": net/http: TLS handshake timeout" >&2; exit 1
fi
case "$kind" in
  "repo view") case "$*" in *owner*) echo own ;; *) echo acme/widgets ;; esac ;;
  "issue list") printf '%s\n' "${STUB_ISSUES:-[]}" ;;
  "issue view") echo OPEN ;;
  "pr list") echo '[]' ;;
  "pr view merge") echo '{"state":"OPEN","mergeable":"MERGEABLE"}' ;;
  "pr view became") echo "$STUB_BECAME $STUB_OID" ;;
  "pr view") case "$*" in *headRefName*) printf 'feat/x\t%s\tfalse\tmain\n' "$STUB_OID" ;; *) echo "$STUB_OID" ;; esac ;;
  "pr merge") read -r answer < "$STUB_DIR/merges"; tail -n +2 "$STUB_DIR/merges" > "$STUB_DIR/rest"
    mv "$STUB_DIR/rest" "$STUB_DIR/merges"
    case "$answer" in ok) ;; drop) echo "net/http: TLS handshake timeout" >&2; exit 1 ;;
      *) echo "GraphQL: Base branch was modified" >&2; exit 1 ;; esac ;;
  "api repos/"*"/runs"*"/jobs"*) echo '{"total_count":1,"jobs":[{"id":1,"name":"ci","status":"completed","conclusion":"'"${STUB_CI:-success}"'"}]}' ;;
  "api repos/"*"/actions/runs?"*) echo '{"total_count":1,"workflow_runs":[{"id":1,"workflow_id":1,"event":"pull_request","run_number":1,"status":"completed","conclusion":"success","name":"CI","head_repository":{"full_name":"acme/widgets"}}]}' ;;
  "api repos/"*"/status"*) echo '{"statuses":[]}' ;;
  "api repos/"*"/check-runs"*) echo '{"total_count":0,"check_runs":[]}' ;;
  *) echo "unexpected: $*" >&2; exit 9 ;;
esac
"""


class Stubbed(unittest.TestCase):
    def setUp(self):
        self.dir = Path(temp_root(self))
        (self.dir / "gh").write_text(STUB, encoding="utf-8", newline="\n")
        (self.dir / "gh").chmod(0o755)
        self.cwd = None

    def bash(self, *argv, **env):
        for old in self.dir.iterdir():
            if old.is_file() and old.name not in ("gh", "git", "merges"):
                old.unlink()
        return subprocess.run(
            [BASH, *argv],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.cwd,
            env={
                **os.environ,
                "PATH": str(self.dir) + os.pathsep + os.environ["PATH"],
                "STUB_DIR": self.dir.as_posix(),
                "STUB_OID": OID,
                "STUB_BECAME": "OPEN",
                "GH_READ_PAUSES": "0 0",
                **env})

    def helper(self, name, *args, **env):
        return self.bash((SCRIPTS / name).as_posix(), *args, **env)

    def calls(self, opening=""):
        path = self.dir / "calls"
        return [c for c in path.read_text(encoding="utf-8").splitlines() if c.startswith(opening)] if path.exists() else []


class TheSharedTries(Stubbed):
    """`gh_read`, `git_read` and `gh_write` alone, over a command that says what a case hands it."""

    def tried(self, call, said, answers_at=99, pauses="0 0"):
        for name in ("gh", "git"):
            (self.dir / name).write_text(
                '#!/usr/bin/env bash\nn=$(cat "$STUB_DIR/n" 2> /dev/null || echo 0); echo $((n + 1)) > "$STUB_DIR/n"\n'
                '[ "$n" -lt "$AT" ] || { echo whole; exit 0; }\nprintf half; echo "$SAID" >&2; exit 1\n',
                encoding="utf-8",
                newline="\n")
            (self.dir / name).chmod(0o755)
        run = self.bash(
            "-c",
            f'. "$SHARED"; {call}; rc=$?; echo "dropped=$NETWORK_DROPPED"; exit $rc',
            SAID=said,
            AT=str(answers_at),
            SHARED=(SCRIPTS / SHARED).as_posix(),
            GH_READ_PAUSES=pauses)
        count = int((self.dir / "n").read_text(encoding="utf-8"))
        for name in ("n", "git"):
            (self.dir / name).unlink()
        return run, count

    def test_a_dropped_read_is_made_again_and_only_the_last_answer_printed(self):
        for call, said in (
            ("gh_read pr view", DROPPED),
            ("gh_read pr view", "HTTP 502: Bad Gateway"),
            ("gh_read pr view", "error connecting to api.github.com"),
            ("gh_read pr view", 'Get "https://api.github.com/x": unexpected EOF'),
            ("git_read fetch origin", "fatal: unable to access 'u': Could not resolve host: github.com"),
            (
                "git_read ls-remote origin",
                "fatal: unable to access 'u': The requested URL returned error: "
                "503")
        ):
            with self.subTest(said=said):
                run, count = self.tried(call, said, answers_at=2)
                self.assertEqual((0, "whole\ndropped=0\n", 3), (run.returncode, run.stdout, count), run.stderr)
                self.assertNotIn("network:", run.stderr)

    def test_a_read_dropped_every_time_ends_after_its_pauses_and_says_the_network(self):
        run, count = self.tried("gh_read pr view", DROPPED)
        self.assertEqual((1, 3), (run.returncode, count))
        self.assertEqual("network: gh pr view got no answer", run.stderr.splitlines()[-1])
        run, count = self.tried("GH_READ_DROPS=$STUB_DIR/drops; gh_read pr view", DROPPED, pauses="")
        self.assertEqual((1, 1), (run.returncode, count))
        self.assertNotIn("network:", run.stderr, "a caller that goes on after a drop says itself what it exits on")
        self.assertEqual("gh pr view\n", (self.dir / "drops").read_text(encoding="utf-8"))

    def test_an_answer_is_never_asked_for_again(self):
        for said in (
            "HTTP 404: Not Found",
            "Resource not accessible by personal access token",
            "HTTP 401: Bad credentials",
            "GraphQL: Could not resolve to a PullRequest with the number of 5000.",
            ""
        ):
            with self.subTest(said=said):
                run, count = self.tried("gh_read pr view", said)
                self.assertEqual((1, 1), (run.returncode, count))
                self.assertNotIn("network", run.stderr)

    def test_a_write_is_made_once_and_says_whether_its_answer_was_lost(self):
        for said, dropped in ((DROPPED, 1), ("HTTP 422: Validation Failed", 0)):
            with self.subTest(said=said):
                run, count = self.tried("gh_write api x", said)
                self.assertEqual((1, 1), (run.returncode, count))
                self.assertIn(f"dropped={dropped}", run.stdout)

    def test_the_dispatcher_calls_the_same_words_dropped(self):
        run = self.bash("-c", '. "$SHARED"; printf %s "$DROPPED"', SHARED=(SCRIPTS / SHARED).as_posix())
        self.assertEqual(run.stdout, db.GITHUB_DROPPED.pattern)

    def test_the_tries_reach_over_minutes_by_default(self):
        text = (SCRIPTS / SHARED).read_text(encoding="utf-8")
        pauses = re.search(r'^GH_READ_PAUSES="\$\{GH_READ_PAUSES-([\d ]+)\}"$', text, re.M)
        self.assertTrue(120 <= sum(map(int, pauses[1].split())) <= 600, pauses[1])


class EveryHelperOfStep6(Stubbed):
    def test_each_helper_the_step_runs_is_named_here(self):
        text = (COMMANDS / "ship.md").read_text(encoding="utf-8")
        step = text[text.index("6. **Merge, then tear the workspace down.**"):text.index("7. **Sleep, only when asked.**")]
        found = set(re.findall(r"(?<![\w-])([\w-]+\.(?:sh|py))\b", step))
        self.assertEqual(
            READS | READS_NOTHING | READS_ITS_OWN_WAY,
            found,
            "name it in READS once its reads go through gh-read-bound.sh")

    def reached(self, name):
        """The code lines of a helper and of each script it sources or runs."""
        lines, todo = {}, [name]
        while todo:
            here = todo.pop()
            if here in lines or here == SHARED or not (SCRIPTS / here).is_file():
                continue
            lines[here] = code_lines((SCRIPTS / here).read_text(encoding="utf-8"))
            todo += re.findall(r"([\w-]+\.sh)\b", "\n".join(line for line in lines[here] if "BASH_SOURCE" in line))
        return lines

    def test_each_reads_through_the_shared_tries_alone(self):
        raw = re.compile(r"(?:^\s*|[($|;&{!]\s*|\b(?:bounded \S+|then|do)\s+)(?:gh|git (?:-C \S+ )?(?:fetch|ls-remote))\s")
        for line in (
            "x=$(gh pr view 1)",
            "gh api x",
            "bounded 60 gh api x",
            "x=$(git ls-remote origin)",
            "  git fetch origin"
        ):
            self.assertRegex(line, raw)
        for line in ("x=$(gh_read pr view)", "git_read fetch origin", "echo 'see gh pr view'", "gh_write pr merge"):
            self.assertNotRegex(line, raw)
        # The control on the walk: a raw read in a sourced file is the helper's own.
        self.assertLessEqual({"git-pr-rewrite.sh", "published-text.sh"}, set(self.reached("gh-pr-body.sh")))
        for name in sorted(READS | READS_NOTHING):
            reached = self.reached(name)
            code = [line for lines in reached.values() for line in lines]
            with self.subTest(helper=name):
                self.assertEqual([], [line for line in code if raw.search(line)])
                reads = any(re.search(r"\b(?:gh|git)_read ", line) for line in code)
                self.assertEqual(name in READS, reads)

    def test_no_write_goes_through_the_tries(self):
        write = re.compile(r"_read (?:\S+ )?(?:workflow run|run rerun|pr (?:merge|edit|create|comment|close)|"
                           r"issue (?:create|edit|close|comment)|push)|_read .*(?:--method|-X )")
        self.assertRegex('gh_read workflow run "$x"', write)
        for path in sorted(SCRIPTS.glob("*.sh")):
            with self.subTest(helper=path.name):
                self.assertEqual(
                    [],
                    [line for line in code_lines(path.read_text(encoding="utf-8")) if write.search(line)])

    def test_a_read_that_drops_and_then_answers_passes_each_gate(self):
        for name, args, said in (
            ("pr-state.sh", ("7",), '"mergeable":"MERGEABLE"'),
            ("pr-checks.sh", ("7",), "ci\tsuccess"),
            ("pr-checks.sh", ("7", "--watch"), "ci\tsuccess"),
            ("main-red-open.sh", (), ""),
            ("pr-for-branch.sh", ("feat/x",), "[]")
        ):
            with self.subTest(helper=name, args=args):
                # A watch asks for `mergeable mergeStateStatus` through gh's own --jq, which the stub does not run.
                stub = STUB.replace('echo \'{"state":"OPEN","mergeable":"MERGEABLE"}\'', "echo 'MERGEABLE CLEAN'") \
                    if "--watch" in args else STUB
                (self.dir / "gh").write_text(stub, encoding="utf-8", newline="\n")
                run = self.helper(
                    name,
                    *args,
                    STUB_DROPS="1",
                    PR_CHECKS_INTERVAL_SECONDS="0",
                    PR_CHECKS_FAILED_READS="9")
                self.assertEqual(0, run.returncode, run.stderr)
                self.assertIn(said, run.stdout)
                self.assertNotIn("half an answer", run.stdout)
                self.assertNotIn("network:", run.stderr)

    def test_a_red_answer_stops_at_once(self):
        issues = json.dumps([{"number": 5, "title": "main is red", "url": "u", "author": {"login": "own"}}])
        run = self.helper("main-red-open.sh", STUB_ISSUES=issues)
        self.assertEqual((3, 1), (run.returncode, len(self.calls("issue list"))), run.stderr)
        run = self.helper("pr-checks.sh", "7", STUB_CI="failure")
        self.assertEqual((1, 1), (run.returncode, len([c for c in self.calls("api") if "/jobs" in c])), run.stderr)

    def test_reads_that_stay_dropped_end_each_gate_on_the_network(self):
        for name, args, code in (
            ("pr-state.sh", ("7",), 1),
            ("pr-checks.sh", ("7",), 2),
            ("main-red-open.sh", (), 2),
            ("pr-checks.sh", ("7", "--watch"), 2)
        ):
            with self.subTest(helper=name, args=args):
                run = self.helper(name, *args, STUB_DROPS="99", PR_CHECKS_INTERVAL_SECONDS="0")
                self.assertEqual(code, run.returncode, run.stderr)
                self.assertRegex(run.stderr, r"(?m)^network: ")


    def test_a_watch_a_refusal_ended_names_no_network(self):
        # The repository's read drops once and answers, then every read of the head is refused.
        stub = STUB.replace('  "pr view") case', '  "pr view") echo "HTTP 403: Forbidden" >&2; exit 1; case')
        (self.dir / "gh").write_text(stub, encoding="utf-8", newline="\n")
        run = self.helper("pr-checks.sh", "7", "--watch", STUB_DROPS="1", PR_CHECKS_INTERVAL_SECONDS="0")
        self.assertEqual(3, run.returncode, run.stderr)
        self.assertNotRegex(run.stderr, r"(?m)^network: ")


class TheMerge(Stubbed):
    def setUp(self):
        super().setUp()
        self.cwd = self.dir / "repo"
        subprocess.run(["git", "init", "-q", "-b", "feat/x", str(self.cwd)], check=True)

    def merge(self, *answers, **env):
        (self.dir / "merges").write_text("".join(f"{a}\n" for a in answers), encoding="utf-8", newline="\n")
        return self.helper("gh-pr-merge.sh", "7", OID, **env)

    def merges(self):
        return len(self.calls("pr merge"))

    def test_the_reads_before_the_write_are_made_again(self):
        run = self.merge("ok", STUB_DROPS="2")
        self.assertEqual((0, 1), (run.returncode, self.merges()), run.stderr)

    def test_a_merge_whose_answer_was_lost_is_read_before_a_second_try(self):
        run = self.merge("drop", STUB_BECAME="MERGED")
        self.assertEqual((0, 1), (run.returncode, self.merges()), run.stderr)
        self.assertIn(f"pull request #7 merged at {OID}", run.stdout)
        run = self.merge("drop", "ok")
        self.assertEqual((0, 2), (run.returncode, self.merges()), run.stderr)
        order = [c.split(" --")[0] for c in self.calls("pr ")]
        self.assertEqual(["pr merge", "pr view 7", "pr merge"], order[-3:])

    def test_a_result_that_cannot_be_read_or_is_another_head_makes_no_second_merge(self):
        run = self.merge("drop", "ok", STUB_BECAME="CLOSED")
        self.assertEqual((3, 1), (run.returncode, self.merges()))
        self.assertNotIn("network:", run.stderr)

    def test_a_refusal_is_not_tried_again(self):
        run = self.merge("refused", "ok")
        self.assertEqual((1, 1), (run.returncode, self.merges()))
        run = self.merge("drop", "refused", "ok")
        self.assertEqual((1, 2), (run.returncode, self.merges()))
        self.assertNotIn("network:", run.stderr)

    def test_a_merge_dropped_every_time_ends_on_the_network(self):
        run = self.merge("drop", "drop", "drop", "ok")
        self.assertEqual((1, 3), (run.returncode, self.merges()))
        self.assertRegex(run.stderr, r"(?m)^network: 3 merges of pull request #7")


class ShipWaitsOnTheNetwork(unittest.TestCase):
    def test_the_step_says_what_a_network_line_means(self):
        text = " ".join((COMMANDS / "ship.md").read_text(encoding="utf-8").split())
        step = text[text.index("6. **Merge, then tear"):text.index("7. **Sleep, only when asked.**")]
        for part in (
            "`network:` line",
            "no stop** until `MERGED` is read",
            "up to an hour",
            "`reason` opening `network: `",
            "run `git-push-force.sh` or `publish` again"
        ):
            with self.subTest(part=part):
                self.assertIn(part, step)
        stop = text[text.index("| A helper or a guarded git command exits non-zero"):text.index("| This branch's PR was closed")]
        self.assertIn("step 6's `network:` exits", stop)


if __name__ == "__main__":
    unittest.main()
