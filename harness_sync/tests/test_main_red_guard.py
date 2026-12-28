"""The merge-time `main-red-guard`: what it decides on real merge refs, and the workflows as they are written."""

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from harness_sync.__main__ import main
from harness_sync.guard import CAUSES, GuardError, decide, load_causes, outputs
from harness_sync.tests.test_main_red_job import CI, ROOT, _jobs

GUARD = ROOT / ".github" / "workflows" / "main-red-guard.yml"
IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
CAUSE = {
    "issue": 7,
    "paths": ["payload/.claude/scripts/dispatch_"],
    "os": "windows-latest",
    "run": "python -m unittest test_dispatch_sync"}


def _grants(job: str) -> dict[str, str]:
    block = re.search(r"^    permissions:\n((?:      [\w-]+: \w+\n)+)", job + "\n", re.MULTILINE)
    return dict(re.findall(r"^      ([\w-]+): (\w+)$", block.group(1), re.MULTILINE)) if block else {}


class MergeRef(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.write("README.md", "base\n")
        self.write("payload/.claude/scripts/dispatch_sync.py", "base\n")
        self.causes([CAUSE])
        self.commit("base")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **IDENTITY}).stdout.strip()

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def causes(self, causes: object) -> None:
        self.write(CAUSES, json.dumps({"causes": causes}))

    def commit(self, subject: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def merge(self, *changes, main_moves: bool = True) -> list[str]:
        """HEAD becomes the merge ref of a branch committing each change in turn; returns each commit.

        `main_moves` commits to `main` after the branch's last commit, so the branch holds no such commit.
        """
        self.git("switch", "-q", "-c", "work")
        heads = []
        for change in changes:
            change()
            heads.append(self.commit("work"))
        self.git("switch", "-q", "main")
        if main_moves:
            self.write("base-moved.md", "other\n")
            self.commit("base moved")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "work")
        return heads

    def test_a_pull_request_whose_own_run_skipped_the_legs_runs_them(self) -> None:
        self.merge(lambda: self.write("README.md", "docs\n"))
        self.assertEqual({"legs": True, "causes": []}, decide(self.root))

    def test_a_pull_request_whose_own_run_tested_every_leg_runs_none(self) -> None:
        self.merge(lambda: self.write("payload/.claude/hooks/guard.py", "new\n"))
        self.assertFalse(decide(self.root)["legs"])

    def test_a_cause_runs_where_the_pull_request_touches_its_paths(self) -> None:
        self.merge(lambda: self.write("payload/.claude/scripts/dispatch_sync.py", "changed\n"))
        self.assertEqual([CAUSE], decide(self.root)["causes"])

    def test_a_cause_whose_paths_are_untouched_is_left_out(self) -> None:
        self.merge(lambda: self.write("README.md", "docs\n"))
        self.assertEqual([], decide(self.root)["causes"])

    def test_since_runs_only_what_changed_after_it(self) -> None:
        first, _ = self.merge(
            lambda: self.write("payload/.claude/scripts/dispatch_sync.py", "changed\n"),
            lambda: self.write("README.md", "docs\n"),
            main_moves=False)
        self.assertEqual([], decide(self.root, first)["causes"])
        self.assertEqual([CAUSE], decide(self.root)["causes"])

    def test_a_cause_the_head_gained_after_since_runs_on_the_whole_pull_request(self) -> None:
        # The guard passed on `since` without the cause, so the commits before it never ran it.
        later = {**CAUSE, "issue": 8, "paths": ["payload/.claude/scripts/dispatch_sync"]}
        first, _ = self.merge(
            lambda: self.write("payload/.claude/scripts/dispatch_sync.py", "changed\n"),
            lambda: self.causes([CAUSE, later]),
            main_moves=False)
        self.assertEqual([CAUSE, later], decide(self.root, first)["causes"])

    def test_nothing_changed_since_the_guarded_head_runs_nothing(self) -> None:
        (head,) = self.merge(lambda: self.write("README.md", "docs\n"), main_moves=False)
        self.assertEqual({"legs": False, "causes": []}, decide(self.root, head))

    def test_a_base_that_moved_after_since_runs_the_whole_pull_request(self) -> None:
        # GitHub rebuilds the merge ref on a newer `main` without a new head, and no run read that tree.
        readme = {**CAUSE, "paths": ["README.md"]}
        self.causes([readme])
        self.commit("a cause the pull request touches")
        (head,) = self.merge(lambda: self.write("README.md", "docs\n"))
        self.assertEqual({"legs": True, "causes": [readme]}, decide(self.root, head))

    def test_a_since_this_clone_lacks_runs_the_whole_pull_request(self) -> None:
        # A rebase leaves the guarded head on no branch, so the narrowing it allowed would hide what the replay moved.
        self.merge(lambda: self.write("payload/.claude/scripts/dispatch_sync.py", "changed\n"))
        self.assertEqual([CAUSE], decide(self.root, "1" * 40)["causes"])

    def after_the_merge(self, rel: str, text: str) -> str:
        """`main`'s commit changing `rel` after the merge ref was built, which HEAD stays on."""
        self.git("switch", "-q", "-c", "newest", "HEAD^1")
        self.write(rel, text)
        newest = self.commit("main moved")
        self.git("switch", "-q", "main")
        return newest

    def test_a_merge_built_before_main_changed_the_rule_or_the_causes_asks_for_a_rebase(self) -> None:
        self.merge(lambda: self.write("README.md", "docs\n"))
        for n, rel in enumerate((CAUSES, "harness_sync/legs.py", "harness_sync/guard.py", ".github/workflows/ci.yml")):
            with self.subTest(rel=rel):
                newest = self.after_the_merge(rel, f"changed {n}\n")
                self.git("branch", "-q", "-D", "newest")
                with self.assertRaisesRegex(GuardError, "rebase the branch onto main"):
                    decide(self.root, newest=newest)

    def test_a_main_that_moved_elsewhere_after_the_merge_is_judged_as_before(self) -> None:
        self.merge(lambda: self.write("README.md", "docs\n"))
        newest = self.after_the_merge("docs/other.md", "other\n")
        self.assertEqual({"legs": True, "causes": []}, decide(self.root, newest=newest))

    def test_a_merge_built_on_a_later_main_than_the_dispatched_one_is_not_stale(self) -> None:
        # `main` can move between the dispatch and the checkout, and the merge then holds the newer rule.
        dispatched = self.git("rev-parse", "HEAD")
        self.causes([CAUSE, {**CAUSE, "issue": 8}])
        self.commit("a cause after the dispatch")
        self.merge(lambda: self.write("README.md", "docs\n"))
        self.assertTrue(decide(self.root, newest=dispatched)["legs"])

    def test_a_main_commit_this_clone_lacks_asks_for_a_rebase(self) -> None:
        self.merge(lambda: self.write("README.md", "docs\n"))
        with self.assertRaises(GuardError):
            decide(self.root, newest="1" * 40)

    def test_a_rule_main_changed_since_the_fork_runs_the_legs(self) -> None:
        # The pull request's own run may have skipped them by the older rule, on a merge built before the change.
        reached = "payload/.claude/hooks/guard.py"
        for rel in ("harness_sync/legs.py", ".github/workflows/ci.yml"):
            with self.subTest(rel=rel):
                self.git("switch", "-q", "-c", "work")
                self.write(reached, f"for {rel}\n")
                self.commit("work")
                self.git("switch", "-q", "main")
                self.write(rel, "changed\n")
                self.commit("the rule moved")
                self.git("merge", "-q", "--no-ff", "-m", "merge", "work")
                self.assertTrue(decide(self.root)["legs"])
                self.git("branch", "-q", "-D", "work")

    def test_a_head_that_is_not_a_merge_is_refused(self) -> None:
        self.write("README.md", "docs\n")
        self.commit("not a merge")
        with self.assertRaises(GuardError):
            decide(self.root)

    def test_an_entry_the_matrix_could_not_run_is_refused(self) -> None:
        for bad in (
            {**CAUSE, "os": "self-hosted"},
            {**CAUSE, "paths": []},
            {**CAUSE, "issue": "7"},
            {**CAUSE, "run": " "},
            {k: v for k, v in CAUSE.items() if k != "run"},
            {**CAUSE, "extra": 1}
        ):
            with self.subTest(bad=bad):
                self.causes([bad])
                with self.assertRaises(GuardError):
                    load_causes(self.root)

    def test_the_outputs_are_one_line_each(self) -> None:
        text = outputs({"legs": True, "causes": [CAUSE]})
        self.assertEqual(2, len(text.splitlines()))
        self.assertEqual([CAUSE], json.loads(text.splitlines()[1].removeprefix("causes=")))

    def test_the_command_prints_the_outputs_and_refuses_with_1(self) -> None:
        self.merge(lambda: self.write("README.md", "docs\n"))
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(0, main(["guard"]))
        self.assertEqual("legs=true\ncauses=[]\n", out.getvalue())
        newest = self.after_the_merge(CAUSES, "changed\n")
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(1, main(["guard", "--main", newest]))
        # `main-red-guard.sh` exits 5 on an error line of the log saying so, and 3 on any other red.
        self.assertRegex(err.getvalue(), r"\A::error::.*rebase the branch onto main")
        self.causes("not a list")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(1, main(["guard"]))


class TheWorkflows(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = _jobs(GUARD)
        self.ci = _jobs(CI)

    def test_the_committed_causes_load(self) -> None:
        load_causes(ROOT)

    def test_the_guard_calls_ci_on_the_merge_ref_when_the_legs_were_skipped(self) -> None:
        job = self.guard["ci"]
        self.assertIn("uses: ./.github/workflows/ci.yml", job)
        self.assertIn("ref: ${{ needs.decide.outputs.ref }}", job)
        self.assertIn("if: needs.decide.outputs.legs == 'true'", job)

    def test_the_decision_is_given_the_main_the_run_was_dispatched_on(self) -> None:
        self.assertIn('python -m harness_sync guard --since "$SINCE" --main "$GITHUB_SHA"', self.guard["decide"])

    def test_a_merge_ref_whose_guard_takes_no_main_asks_for_a_rebase(self) -> None:
        check = re.search(r"^ +grep -q .*\n.*exit 1; }$", self.guard["decide"], re.MULTILINE)
        bash = shutil.which("bash")
        self.assertIsNotNone(check)
        with tempfile.TemporaryDirectory() as tmp:
            cli = Path(tmp) / "harness_sync" / "__main__.py"
            cli.parent.mkdir()
            real = (ROOT / "harness_sync" / "__main__.py").read_text(encoding="utf-8")
            for text, code, said in (
                (real, 0, ""),
                (real.replace("--main", "--gone"), 1, "rebase the branch onto main")
            ):
                with self.subTest(code=code):
                    cli.write_text(text, encoding="utf-8")
                    done = subprocess.run([bash, "-c", check.group(0)], cwd=tmp, capture_output=True, text=True)
                    self.assertEqual(code, done.returncode, done.stderr)
                    self.assertIn(said, done.stdout)

    def test_ci_is_callable_and_every_checkout_takes_the_ref(self) -> None:
        # A checkout left on the event's ref would test `main`'s own commit under the guard, not the merge ref.
        text = CI.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^  workflow_call:\n    inputs:\n      ref:\n")
        # `main-red` runs on a push alone, and checks out the recorder rather than what is tested.
        testing = {name: job.count("uses: actions/checkout@") for name, job in self.ci.items() if name != "main-red"}
        self.assertLessEqual({"sync-tool-suites", "payload-suites"}, {name for name, count in testing.items() if count})
        for name, count in testing.items():
            with self.subTest(job=name):
                self.assertEqual(count, self.ci[name].count("ref: ${{ inputs.ref }}"))

    def test_a_guards_call_has_a_concurrency_group_of_its_own(self) -> None:
        # Dispatched on `main`, a call grouped by `github.ref` would queue behind `main`'s push run of that commit.
        text = CI.read_text(encoding="utf-8")
        group = text.split("\nconcurrency:\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("inputs.ref && format('guard-{0}', inputs.ref) || github.ref", group)
        self.assertIn("!inputs.ref && github.ref == 'refs/heads/main' && github.sha", group)

    def test_the_caller_grants_what_each_job_of_ci_asks(self) -> None:
        # A called job asking for more than its caller grants fails the guard's run before it starts.
        caller = _grants(self.guard["ci"])
        for name, job in self.ci.items():
            for scope, level in _grants(job).items():
                with self.subTest(job=name, scope=scope):
                    self.assertIn(caller.get(scope), (level, "write"))

    def test_no_job_of_the_guard_or_of_ci_can_save_a_cache(self) -> None:
        # A job's own `cache-mode` overrides the workflow's, and `ci.yml` is to name none at any level.
        self.assertRegex(GUARD.read_text(encoding="utf-8"), r"(?m)^cache-mode: read$")
        self.assertNotRegex(CI.read_text(encoding="utf-8"), r"(?m)^ *cache-mode:")
        for name, job in self.guard.items():
            with self.subTest(job=name):
                self.assertNotRegex(job, r"(?m)^ +cache-mode:")

    def test_no_unquoted_value_holds_a_comment_marker(self) -> None:
        # In a plain YAML scalar ` #` starts a comment, which cut the cause jobs' names to `cause`.
        lines = [line for line in GUARD.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]
        cut = [line for line in lines if re.match(r"^\s*[\w-]+: [^'\"|>].* #", line)
               and not re.search(r"# v\d", line)]
        self.assertEqual([], cut)

    def test_the_verdict_hears_every_other_job(self) -> None:
        needs = re.search(r"^    needs: \[(.+)\]$", self.guard["verdict"], re.MULTILINE)
        self.assertEqual(sorted(set(self.guard) - {"verdict"}), sorted(n.strip() for n in needs.group(1).split(",")))
        self.assertIn("if: always()", self.guard["verdict"])

    def test_the_inputs_reach_the_shell_through_the_environment(self) -> None:
        # Anyone who can dispatch writes the inputs, so no `${{ }}` is spliced into a script.
        scripts, lines = [], GUARD.read_text(encoding="utf-8").splitlines()
        for n, line in enumerate(lines):
            head = re.match(r"^(\s+)(?:- )?run: (.*)$", line)
            if not head:
                continue
            indent, body = len(head.group(1)), [head.group(2)]
            for after in lines[n + 1:]:
                if after.strip() and len(after) - len(after.lstrip()) <= indent:
                    break
                body.append(after)
            scripts.append("\n".join(body))
        self.assertGreater(len(scripts), 3)
        self.assertEqual([], [script for script in scripts if "${{" in script])

if __name__ == "__main__":
    unittest.main()
