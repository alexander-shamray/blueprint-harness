"""`dependabot_own` is the one check that a pull request is wholly Dependabot's.

Every Dependabot helper sources it, so each refusal is pinned here once: by its exit and by its message, since an exit
alone stays red when the check is deleted and the function fails for another reason.
"""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from review_helpers import BASH, GH_STUB, SCRIPTS, setUpModule, temp_root  # noqa: F401

LIBRARY = SCRIPTS / "dependabot-own.sh"
WORKFLOW = SCRIPTS.parent.parent / ".github" / "workflows" / "gates.yml"
OID = "a" * 40
OTHER = "b" * 40
AUTHOR = "49699333+dependabot[bot]@users.noreply.github.com"
COMMITTER = "noreply@github.com"

# One stub for every Dependabot helper suite. A read prints the file its case wrote; a write appends its arguments, one
# a line under an `--` line, to the log, so a case reads what would have reached GitHub and whether anything did.
STUB = GH_STUB + """echo "$*" >> "$STUB_CALLS"
case "$1 $2" in
  "repo view") printf '%s' "${STUB_OWNER-acme/widgets}"; exit "${STUB_OWNER_EXIT:-0}" ;;
  "pr view")
    case "$*" in *statusCheckRollup*) cat "$STUB_ROLLUP" ;; *) cat "$STUB_VIEW" ;; esac
    exit "${STUB_VIEW_EXIT:-0}" ;;
  "api repos/alexander-shamray/blueprint-harness/contents/"*) cat "$STUB_PAYLOAD"; exit "${STUB_PAYLOAD_EXIT:-0}" ;;
  "api repos/"*/files*) cat "$STUB_FILES"; exit "${STUB_FILES_EXIT:-0}" ;;
  "api repos/"*"/actions/runs?"*) cat "$STUB_RUNS"; exit "${STUB_RUNS_EXIT:-0}" ;;
  "api repos/"*) cat "$STUB_COMMITS"; exit "${STUB_COMMITS_EXIT:-0}" ;;
  "run view") case " ${STUB_FAILED_JOBS-} " in *" $3 "*) echo true ;; *) echo false ;; esac
    exit "${STUB_JOBS_EXIT:-0}" ;;
  "pr merge"|"pr comment"|"pr close"|"run rerun")
    { echo --; printf '%s\\n' "$@"; } >> "$STUB_LOG"
    case " ${STUB_SPENT-} " in *" $3 "*)
      echo "run $3 cannot be rerun; ${STUB_SPENT_WHY-This workflow run cannot be retried}" >&2; exit 1 ;;
    esac
    exit "${STUB_WRITE_EXIT:-0}" ;;
esac
echo "unexpected gh call: $*" >&2; exit 9
"""


def view(login="app/dependabot", base="main", cross=False, oid=OID):
    return {
        "author": {"is_bot": True, "login": login},
        "baseRefName": base,
        "isCrossRepository": cross,
        "headRefOid": oid}


def commit(sha=OID, author=AUTHOR, committer=COMMITTER, verified=True):
    return {
        "sha": sha,
        "commit": {
            "author": {"email": author},
            "committer": {"email": committer},
            "verification": {"verified": verified}}}


class StubbedGh:
    """A `gh` first on PATH that prints what a case hands it; the Dependabot helper suites share it."""

    def stub_gh(self, script=STUB):
        self.bin = Path(temp_root(self))
        stub = self.bin / "gh"
        stub.write_text(script, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
        self.calls = self.bin / "calls"

    def stub_env(self, view_body, commits_body, rollup=None, runs=None, files=None, payload="", **more):
        # The answers travel in files: a quote in an environment value does not survive every Windows launch.
        if runs is None or isinstance(runs, list):
            runs = {"total_count": len(runs or []), "workflow_runs": runs or []}
        bodies = {
            "view": view_body,
            "commits": commits_body,
            "rollup": rollup,
            "runs": runs,
            "files": files,
            "payload": payload}
        for name, body in bodies.items():
            text = body if isinstance(body, str) else json.dumps(body)
            (self.bin / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        self.log = self.bin / "writes.log"
        return {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            **{f"STUB_{name.upper()}": (self.bin / f"{name}.json").as_posix() for name in bodies},
            "STUB_CALLS": self.calls.as_posix(),
            "STUB_LOG": self.log.as_posix(),
            **more}

    def writes(self):
        """Each write the stub was asked for, as its argument list; none when nothing reached it."""
        if not self.log.exists():
            return []
        chunks = self.log.read_text(encoding="utf-8").split("--\n")[1:]
        return [chunk.splitlines() for chunk in chunks]

    def run_helper(self, helper, *args, view_body=None, commits_body=None, **more):
        env = self.stub_env(
            view() if view_body is None else view_body,
            [commit()] if commits_body is None else commits_body,
            **more)
        return subprocess.run(
            [BASH, str(SCRIPTS / helper), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env)

    def assert_refused(self, result, message, code=3):
        self.assertEqual(code, result.returncode, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertEqual([], self.writes(), "the write was reached anyway")


class TheOwnershipCheck(StubbedGh, unittest.TestCase):

    def setUp(self):
        self.stub_gh()

    def own(self, view_body=None, commits_body=None, oid=OID, **more):
        env = self.stub_env(
            view() if view_body is None else view_body,
            [commit()] if commits_body is None else commits_body,
            **more)
        env.update(LIB=LIBRARY.as_posix(), OID=oid)
        return subprocess.run(
            [BASH, "-c", '. "$LIB"; dependabot_own acme/widgets 7 "$OID"'],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env)

    def assert_verdict(self, result, code, message):
        self.assertEqual(code, result.returncode, result.stderr)
        lines = result.stderr.splitlines()
        self.assertEqual(1, len(lines), result.stderr)
        self.assertIn(message, lines[0])

    def test_a_wholly_dependabot_pull_request_is_own(self):
        # The positive control, and the pin on the login `gh pr view --json author` gives for the app.
        result = self.own()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("", result.stderr)
        asked = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(asked), asked)
        self.assertIn("pr view 7 --repo acme/widgets", asked[0])
        self.assertIn("api repos/acme/widgets/pulls/7/commits", asked[1])

    def test_another_author_is_foreign(self):
        self.assert_verdict(self.own(view(login="someone")), 3, "foreign: the author is someone")

    def test_the_bot_s_other_spelling_is_not_the_one_this_read_gives(self):
        self.assert_verdict(self.own(view(login="dependabot[bot]")), 3, "foreign: the author is")

    def test_a_fork_head_is_foreign(self):
        self.assert_verdict(self.own(view(cross=True)), 3, "foreign: the head is in another repository")

    def test_a_base_other_than_main_is_foreign(self):
        self.assert_verdict(self.own(view(base="release")), 3, "foreign: the base is release")

    def test_a_head_other_than_the_one_given_is_foreign(self):
        result = self.own(view(oid=OTHER), [commit(sha=OTHER)])
        self.assert_verdict(result, 3, "foreign: the head is")
        self.assertIn(OTHER, result.stderr)
        self.assertIn(OID, result.stderr)

    def test_one_foreign_committer_among_many_is_foreign(self):
        commits = [commit(sha="c" * 40), commit(sha="d" * 40, committer="dev@example.com"), commit()]
        result = self.own(commits_body=commits)
        self.assert_verdict(result, 3, "foreign: commit " + "d" * 40)
        self.assertIn("dev@example.com", result.stderr)

    def test_a_foreign_author_under_the_committer_github_gives_is_foreign(self):
        self.assert_verdict(self.own(commits_body=[commit(author="dev@example.com")]), 3, "foreign: commit " + OID)

    def test_an_unverified_signature_is_foreign(self):
        commits = [commit(sha="c" * 40), commit(verified=False)]
        self.assert_verdict(self.own(commits_body=commits), 3, f"foreign: commit {OID} carries no verified signature")

    def test_a_signature_that_is_not_a_boolean_is_not_verified(self):
        self.assert_verdict(self.own(commits_body=[commit(verified="true")]), 3, "carries no verified signature")

    def test_no_commits_is_cannot_say(self):
        self.assert_verdict(self.own(commits_body=[]), 2, "cannot say: ")

    def test_a_read_that_is_not_json_is_cannot_say(self):
        self.assert_verdict(self.own(view_body="oops"), 2, "cannot say: ")
        self.assert_verdict(self.own(commits_body="oops"), 2, "cannot say: ")

    def test_json_of_another_shape_is_cannot_say(self):
        for body in (
            [],
            {"author": None, "baseRefName": "main", "isCrossRepository": False, "headRefOid": OID},
            {**view(), "isCrossRepository": "false"}
        ):
            with self.subTest(view=body):
                self.assert_verdict(self.own(view_body=body), 2, "cannot say: ")
        for body in ({"message": "Not Found"}, [{"sha": OID}], [OID]):
            with self.subTest(commits=body):
                self.assert_verdict(self.own(commits_body=body), 2, "cannot say: ")

    def test_a_failed_read_is_cannot_say(self):
        self.assert_verdict(self.own(STUB_VIEW_EXIT="1"), 2, "cannot say: ")
        self.assert_verdict(self.own(STUB_COMMITS_EXIT="1"), 2, "cannot say: ")

    def test_commits_that_end_at_another_head_are_cannot_say(self):
        # The view and the commits are two reads, so a push between them shows as a list ending elsewhere.
        self.assert_verdict(self.own(commits_body=[commit(), commit(sha=OTHER)]), 2, "cannot say: ")

    def test_commits_read_in_pages_are_one_list(self):
        # `gh api --paginate` prints one array per page.
        pages = json.dumps([commit(sha="c" * 40)]) + "\n" + json.dumps([commit()])
        self.assertEqual(0, self.own(commits_body=pages).returncode)
        pages = json.dumps([commit(sha="c" * 40, committer="dev@example.com")]) + "\n" + json.dumps([commit()])
        self.assert_verdict(self.own(commits_body=pages), 3, "foreign: commit " + "c" * 40)

    def test_the_function_returns_and_does_not_end_its_caller(self):
        env = self.stub_env(view(login="someone"), [commit()])
        env.update(LIB=LIBRARY.as_posix(), OID=OID)
        script = 'set -euo pipefail; . "$LIB"; rc=0; dependabot_own acme/widgets 7 "$OID" || rc=$?; echo "after $rc"'
        result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual("after 3", result.stdout.strip(), result.stderr)

    def test_the_library_writes_nothing_to_github(self):
        code = [line for line in LIBRARY.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]
        self.assertEqual([], [line for line in code if re.search(r"""(?<![\w-])(["']?)gh\1\s""", line)])
        self.assertEqual(3, sum(line.count("gh_read ") for line in code), "the repository, the view, the commits")

    def test_the_makers_are_the_workflow_steps(self):
        # The workflow decides which pull requests skip the commit gate and this library which ones merge unattended;
        # one identity list in two files, so the case is what keeps them one.
        step = re.search(r"^ +DEPENDABOT: (.+)$", WORKFLOW.read_text(encoding="utf-8"), re.MULTILINE)
        self.assertIsNotNone(step, "the workflow no longer names the identities on a DEPENDABOT line")
        printed = subprocess.run(
            [BASH, "-c", '. "$LIB"; printf "%s\\n" "$DEPENDABOT_MAKERS"'],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "LIB": LIBRARY.as_posix()})
        self.assertEqual(0, printed.returncode, printed.stderr)
        self.assertEqual([step.group(1).strip()], printed.stdout.splitlines())


class TheOwnershipRead(StubbedGh, unittest.TestCase):
    """dependabot-own-read.sh: the check as a command, for a caller that sorts before it writes."""

    HELPER = "dependabot-own-read.sh"

    def setUp(self):
        self.stub_gh()

    def test_a_wholly_dependabot_pull_request_exits_0_and_prints_nothing(self):
        result = self.run_helper(self.HELPER, "7", OID)
        self.assertEqual((0, "", ""), (result.returncode, result.stdout, result.stderr))
        self.assertIn("pr view 7 --repo acme/widgets", self.calls.read_text(encoding="utf-8"))

    def test_a_foreign_one_and_one_it_cannot_judge_both_exit_3_with_their_line(self):
        self.assert_refused(
            self.run_helper(self.HELPER, "7", OID, view_body=view(login="someone")),
            "foreign: the author is someone")
        self.assert_refused(
            self.run_helper(self.HELPER, "7", OID, commits_body=[]),
            "cannot say: the pull request holds no commit")

    def test_arguments_that_are_not_a_number_and_an_oid_exit_2_before_any_read(self):
        for args in ((), ("7",), ("7", "abc"), ("x", OID), ("7", OID, "extra")):
            with self.subTest(args=args):
                result = self.run_helper(self.HELPER, *args)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertFalse(self.calls.exists(), "a read was made for arguments it refuses")

    def test_it_holds_no_write(self):
        text = (SCRIPTS / self.HELPER).read_text(encoding="utf-8")
        code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        self.assertEqual([], [line for line in code if re.search(r"""(?<![\w-])(["']?)gh\1\s""", line)])


if __name__ == "__main__":
    unittest.main()
