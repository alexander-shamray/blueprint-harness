"""The skip on a target's off-Linux harness legs: real merge commits, and what the suite beside it spells.

The decision's subject is what the `.claude/scripts` suite reads, so the last class holds the reach to the paths the
suites spell off this root rather than to a list written here; a Linux run never skipped judges the whole tree.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from review_helpers import BASH, sign_nothing, GIT, temp_root

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent.parent
HELPER = SCRIPTS / "harness-legs.py"
# What the helper imports, which a fixture target needs beside it to run it as a workflow does.
SHIPPED_WITH = ("harness-legs.py", "sync_pr.py", "dispatch_board.py", "gh_limit.py", "issue_decisions.py")
IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
MANIFEST = '{"harness_commit": "0", "files": {"docs/harness/working-rules.md": "0", ".github/x-gate/gate.py": "0"}}\n'
CONFIG = '{"local": ["docs/commands/review-branch.md", ".github/x-gate/test_*_target.py"]}\n'
# A path spelt off the rendered root, or off `.claude/`, each `/ "part"` after it; `CLAUDE = SCRIPTS.parent` is the
# alias a target's suite names `.claude/` by. A module's own `__file__` reaches either, resolved or not: `parents[2]`
# is the root, and `parents[1]` or `parent.parent` is `.claude/`.
FILE = r'Path\((?:\w+\.)?__file__\)(?:\.resolve\(\))?'
SPELT = re.compile(rf'\b(?:(?P<root>SCRIPTS\.parent\.parent|SCRIPTS\.parents\[1\]|ROOT|REPO|CLAUDE\.parent'
                   rf'|COMMANDS\.parent\.parent|{FILE}\.parents\[2\])'
                   rf'|(?P<claude>SCRIPTS\.parent|CLAUDE|{FILE}\.(?:parents\[1\]|parent\.parent)))'
                   r'((?:\s*/\s*"[^"]+")+)')


def loaded():
    """The helper, whose filename is not an importable module name."""
    spec = importlib.util.spec_from_file_location("harness_legs", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LEGS = loaded()


class ATarget(unittest.TestCase):
    def setUp(self) -> None:
        sign_nothing(self)
        self.assertIsNotNone(GIT, "git is not on PATH, so no merge commit can be built")
        self.root = Path(temp_root(self))
        self.git("init", "-q", "-b", "main")
        self.write("README.md", "base\n")
        self.write(".claude/hooks/guard.py", "base\n")
        self.write(".harness/manifest.json", MANIFEST)
        self.write(".harness/config.json", CONFIG)
        self.commit("base")
        self.base = subprocess.run(
            [GIT, "rev-parse", "HEAD"],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8").stdout.strip()

    def git(self, *args: str) -> None:
        subprocess.run([GIT, *args], cwd=self.root, check=True, capture_output=True, env={**os.environ, **IDENTITY})

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, subject: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)


class PullRequestTests(ATarget):
    def merge_branch_holding(self, change) -> None:
        """HEAD becomes what GitHub's merge ref is: a merge whose first parent is the base."""
        self.git("switch", "-q", "-C", "work")
        change()
        self.commit("work")
        self.git("switch", "-q", "main")
        self.write("base-moved.md", "other\n")
        self.commit("base moved")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "work")

    def decides(self, event: str | None = "pull_request") -> bool:
        return LEGS.should_test(event, self.root)

    def test_a_product_pull_request_skips(self) -> None:
        self.merge_branch_holding(lambda: self.write("src/app.ts", "product\n"))
        self.assertEqual(LEGS.changed_paths(self.root), ["src/app.ts"])
        self.assertFalse(self.decides())

    def test_each_path_the_suite_reads_tests(self) -> None:
        # `.harness/settings.base.json`, not the config: writing over the config would test by the unread-config rule.
        for rel in (
            ".claude/hooks/guard.py",
            ".claude/scripts/test_x_target.py",
            ".harness/settings.base.json",
            "docs/harness-local.md",
            "docs/harness/working-rules.md",
            ".github/x-gate/gate.py",
            "docs/commands/review-branch.md",
            ".github/x-gate/test_y_target.py",
            ".github/workflows/ci.yml",
            ".github/workflows/reusable-legs.yml",
            ".gitignore",
            "src/scratch/.gitignore",
            "src/.gitattributes"
        ):
            with self.subTest(rel=rel):
                self.git("switch", "-q", "main")
                self.git("reset", "-q", "--hard", self.base)
                self.merge_branch_holding(lambda: self.write(rel, "changed\n"))
                self.assertTrue(self.decides())

    def test_the_reach_folds_case_as_a_checkout_may(self) -> None:
        read = LEGS.reach(self.root)
        for rel in (
            "Docs/Harness-Local.md",
            ".CLAUDE/x.py",
            "DOCS/HARNESS/WORKING-RULES.MD",
            "Docs/Commands/Review-Branch.md",
            ".github/Workflows/CI.yml",
            "src/.GitIgnore"
        ):
            with self.subTest(rel=rel):
                self.assertTrue(LEGS.reaches(rel, *read))

    def test_another_github_file_skips(self) -> None:
        self.merge_branch_holding(lambda: self.write(".github/dependabot.yml", "version: 2\n"))
        self.assertFalse(self.decides())

    def test_a_move_out_of_a_reached_tree_tests(self) -> None:
        self.merge_branch_holding(lambda: self.git("mv", ".claude/hooks/guard.py", "guard.py"))
        self.assertTrue(self.decides())

    def test_a_path_git_would_quote_still_reaches(self) -> None:
        self.merge_branch_holding(lambda: self.write(".claude/scripts/тест.py", "new\n"))
        self.assertEqual(LEGS.changed_paths(self.root), [".claude/scripts/тест.py"])
        self.assertTrue(self.decides())

    def test_a_name_that_is_not_utf8_is_read_not_raised(self) -> None:
        # Built from git's own trees, since no Windows file system holds such a name: HEAD becomes a merge whose
        # second parent adds `.claude/\xff.py`, and the work tree is never checked out.
        def out(*args: str, data: bytes = b"") -> bytes:
            return subprocess.run(
                [GIT, *args],
                cwd=self.root,
                input=data,
                check=True,
                capture_output=True,
                env={**os.environ, **IDENTITY}).stdout

        blob = out("hash-object", "-w", "--stdin", data=b"x\n").strip()
        claude = out("ls-tree", "-z", f"{self.base}:.claude")
        sub = out("mktree", "-z", data=claude + b"100644 blob " + blob + b"\t\xff.py\0").strip()
        top = [entry for entry in out("ls-tree", "-z", self.base).split(b"\0") if entry]
        top = [b"040000 tree " + sub + b"\t.claude" if entry.endswith(b"\t.claude") else entry for entry in top]
        tree = out("mktree", "-z", data=b"\0".join(top) + b"\0").strip().decode()
        work = out("commit-tree", tree, "-p", self.base, "-m", "work").strip().decode()
        merge = out("commit-tree", tree, "-p", self.base, "-p", work, "-m", "merge").strip().decode()
        self.git("update-ref", "HEAD", merge)
        paths = LEGS.changed_paths(self.root)
        self.assertEqual(1, len(paths or []), paths)
        self.assertTrue(paths[0].startswith(".claude/"))
        self.assertTrue(self.decides())

    def test_a_push_tests_whatever_it_touches(self) -> None:
        self.merge_branch_holding(lambda: self.write("src/app.ts", "product\n"))
        self.assertTrue(self.decides("push"))
        self.assertTrue(self.decides(None))

    def test_a_head_that_is_not_a_merge_tests(self) -> None:
        self.write("src/app.ts", "product\n")
        self.commit("not a merge")
        self.assertIsNone(LEGS.changed_paths(self.root))
        self.assertTrue(self.decides())

    def test_a_merge_with_an_empty_diff_tests(self) -> None:
        self.git("switch", "-q", "-c", "work")
        self.git("commit", "-q", "--allow-empty", "-m", "empty")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "work")
        self.assertEqual(LEGS.changed_paths(self.root), [])
        self.assertTrue(self.decides())

    def test_a_manifest_or_config_it_cannot_read_tests(self) -> None:
        self.merge_branch_holding(lambda: self.write("src/app.ts", "product\n"))
        for rel, text in (
            (".harness/manifest.json", "not json"),
            (".harness/manifest.json", '{"files": []}'),
            (".harness/config.json", '{"local": "docs/**"}'),
            (".harness/config.json", '{"local": [1]}'),
            (".harness/config.json", "[]")
        ):
            with self.subTest(rel=rel, text=text):
                original = (self.root / rel).read_text(encoding="utf-8")
                self.write(rel, text)
                self.assertTrue(self.decides())
                self.write(rel, original)
        (self.root / ".harness" / "manifest.json").unlink()
        self.assertTrue(self.decides())

    def test_the_helper_runs_as_a_target_workflow_runs_it(self) -> None:
        # From the target's own `.claude/scripts`, with only GitHub's environment: its imports resolve beside it.
        for name in SHIPPED_WITH:
            self.write(f".claude/scripts/{name}", (SCRIPTS / name).read_text(encoding="utf-8"))
        self.commit("the helper")
        self.merge_branch_holding(lambda: self.write("src/app.ts", "product\n"))
        helper = self.root / ".claude" / "scripts" / "harness-legs.py"
        for event, expected in (("pull_request", "test=false\n"), ("push", "test=true\n")):
            with self.subTest(event=event):
                env = {**os.environ, "GITHUB_EVENT_NAME": event}
                done = subprocess.run(
                    [sys.executable, str(helper)],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=env,
                    check=False)
                self.assertEqual((0, expected), (done.returncode, done.stdout), done.stderr)
        done = subprocess.run(
            [sys.executable, str(helper), "--event", "push"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False)
        self.assertEqual(2, done.returncode)
        self.assertEqual("", done.stdout)


class AProvedLegTests(ATarget):
    """A leg skips on `main`'s record of the same bytes, image and Python, and on nothing short of it. The steps that
    read and keep the record are the sample's own, run as a target's workflow runs them."""

    LEG = "windows-latest-slice-1-of-3"
    IMAGE = {"ImageOS": "win25", "ImageVersion": "20261220.1.0"}
    PUSH = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "7"}
    RUN = "https://github.com/o/r/actions/runs/7"

    def setUp(self) -> None:
        super().setUp()
        self.temp = Path(temp_root(self))
        self.summary, self.output = self.temp / "summary.md", self.temp / "output"

    def step(self, name: str, **env: str) -> int:
        done = subprocess.run(
            [BASH, "-e", "-c", _sample_script(name)],
            capture_output=True,
            check=False,
            env={
                **os.environ,
                "RUNNER_TEMP": self.temp.as_posix(),
                "GITHUB_OUTPUT": self.output.as_posix(),
                "GITHUB_STEP_SUMMARY": self.summary.as_posix(),
                **env})
        return done.returncode

    def record(self, key: str) -> None:
        self.assertEqual(0, self.step("Record that main passed this leg", KEY=key, **self.PUSH))

    def leg_tests(self, key: str, reached: str = "true", **env: str) -> bool:
        """Whether the leg tests after the step that reads the record: every later step tests unless told `false`."""
        self.output.unlink(missing_ok=True)
        self.step("Skip a leg main has proved", KEY=key, REACHED=reached, **env)
        return not self.output.exists() or self.output.read_text(encoding="utf-8") != "test=false\n"

    def key(self, leg: str = LEG, env: dict | None = None) -> str | None:
        return LEGS.target_key(leg, self.root, self.IMAGE if env is None else env)

    def test_one_changed_byte_of_what_a_leg_reads_runs_that_leg(self) -> None:
        self.write(".claude/hooks/guard.py", "bytes\n")
        self.commit("proved")
        self.record(self.key())
        self.assertFalse(self.leg_tests(self.key()))
        self.write(".claude/hooks/guard.py", "bytez\n")
        self.commit("one byte")
        self.assertTrue(self.leg_tests(self.key()))

    def test_every_path_the_reach_names_moves_the_key_and_a_product_path_does_not(self) -> None:
        before = self.key()
        for rel, moves in (
            (".claude/scripts/new.py", True),
            ("docs/harness-local.md", True),
            (".gitignore", True),
            (".github/workflows/ci.yml", True),
            ("docs/harness/working-rules.md", True),
            ("docs/commands/review-branch.md", True),
            ("src/app.ts", False),
            ("README.md", False)
        ):
            with self.subTest(rel=rel):
                self.write(rel, "changed\n")
                self.commit(rel)
                after = self.key()
                self.assertEqual(moves, before != after)
                before = after

    def test_a_mode_a_move_and_a_deletion_move_the_key(self) -> None:
        keys = [self.key()]
        for args in (
            ("update-index", "--chmod=+x", ".claude/hooks/guard.py"),
            ("mv", ".claude/hooks/guard.py", ".claude/hooks/other.py"),
            ("rm", "-q", "-f", ".claude/hooks/other.py")
        ):
            self.git(*args)
            self.git("commit", "-q", "-m", args[0])
            keys.append(self.key())
        self.assertEqual(4, len(set(keys)), keys)

    def test_the_leg_the_image_and_the_python_move_the_key(self) -> None:
        keys = {
            self.key(),
            self.key("windows-latest-slice-2-of-3"),
            self.key("windows-latest-slice-1-of-5"),
            self.key(env={**self.IMAGE, "ImageVersion": "20261227.1.0"}),
            self.key(env={**self.IMAGE, "ImageOS": "win22"})}
        with mock.patch.object(LEGS.platform, "python_version", return_value="3.12.99"):
            keys.add(self.key())
        self.assertEqual(6, len(keys))

    def test_anything_unknown_gives_no_key(self) -> None:
        for env in ({}, {"ImageOS": "win25"}, {**self.IMAGE, "ImageVersion": ""}):
            with self.subTest(env=env):
                self.assertIsNone(self.key(env=env))
        self.assertIsNone(LEGS.proof_key(self.LEG, self.root, lambda path: False, self.IMAGE))
        self.assertIsNone(LEGS.proof_key(self.LEG, self.root / "absent", lambda path: True, self.IMAGE))
        self.write(".harness/config.json", "not json")
        self.assertIsNone(self.key())

    def test_a_record_missing_or_holding_no_run_tests(self) -> None:
        key = self.key()
        self.assertTrue(self.leg_tests(key))
        self.record(key)
        proof = self.temp / "harness-proof" / key
        self.assertEqual(self.RUN + "\n", proof.read_text(encoding="utf-8"))
        for text in ("", "\n", "x", "https://github.com/o/r/actions/runs/", self.RUN + " x", self.RUN + "\n" + self.RUN):
            with self.subTest(text=text):
                proof.write_text(text, encoding="utf-8", newline="\n")
                self.assertTrue(self.leg_tests(key))
        proof.write_text(self.RUN, encoding="utf-8")
        self.assertTrue(self.leg_tests(""))
        self.assertTrue(self.leg_tests(key[:-1]))
        self.assertFalse(self.summary.exists())

    def test_the_summary_names_the_run_and_a_leg_that_cannot_say_so_tests(self) -> None:
        key = self.key()
        self.record(key)
        self.assertTrue(self.leg_tests(key, GITHUB_STEP_SUMMARY=(self.temp / "absent" / "summary.md").as_posix()))
        self.assertFalse(self.leg_tests(key))
        self.assertIn(self.RUN, self.summary.read_text(encoding="utf-8"))

    def test_a_leg_the_pull_request_does_not_reach_still_skips_with_no_proof(self) -> None:
        self.assertFalse(self.leg_tests("", reached="false"))
        self.assertTrue(self.leg_tests("", reached=""))

    def test_the_helper_prints_the_key_as_the_workflow_asks_for_it(self) -> None:
        for name in SHIPPED_WITH:
            self.write(f".claude/scripts/{name}", (SCRIPTS / name).read_text(encoding="utf-8"))
        self.commit("the helper")
        helper = str(self.root / ".claude" / "scripts" / "harness-legs.py")

        def run(*args: str, **change: str) -> tuple[int, str]:
            done = subprocess.run(
                [sys.executable, helper, *args],
                cwd=self.root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                env={**os.environ, **self.IMAGE, "GITHUB_EVENT_NAME": "push", **change})
            return done.returncode, done.stdout

        code, out = run(self.LEG)
        self.assertEqual(0, code)
        self.assertRegex(out, rf"\Atest=true\nkey=harness-leg-{self.LEG}-[0-9a-f]{{64}}\n\Z")
        self.assertEqual((0, "test=true\n"), run())
        self.assertEqual((0, "test=true\nkey=\n"), run(self.LEG, ImageVersion=""))
        self.assertEqual((0, "test=true\nkey=\n"), run(self.LEG, GITHUB_EVENT_NAME="pull_request"))
        for bad in (("a,b",), ("--leg",), ("",), (self.LEG, "x")):
            with self.subTest(bad=bad):
                self.assertEqual((2, ""), run(*bad))


def _samples() -> list[str]:
    text = (ROOT / "docs" / "harness-boundaries.md").read_text(encoding="utf-8")
    section = text.split("## The harness legs decision", 1)[1].split("\n## ", 1)[0]
    return [step for sample in re.findall(r"```yaml\n(.*?)```", section, re.DOTALL)
            for step in re.split(r"^- ", sample, flags=re.MULTILINE) if step.strip()]


def _sample_script(name: str) -> str:
    """The `run: |` block of the sample's step of that name, as the runner hands it to bash."""
    step, = [step for step in _samples() if step.startswith(f"name: {name}\n")]
    return "".join(line[4:] for line in step.split("  run: |\n", 1)[1].splitlines(True) if line.startswith("    "))


def _spelt(text: str) -> list[str]:
    """The root-relative paths a suite's source spells, `.claude/`-relative ones made root-relative."""
    found = []
    for _, claude, chain in SPELT.findall(text):
        rel = "/".join(re.findall(r'"([^"]+)"', chain))
        found.append(f".claude/{rel}" if claude else rel)
    return found


def _files(rel: str) -> list[str]:
    """`rel` if it is a file here, every file under it if it is a directory, and nothing if it is neither."""
    path = ROOT / rel
    if path.is_file():
        return [rel]
    return [p.relative_to(ROOT).as_posix() for p in sorted(path.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts] if path.is_dir() else []


class TheSampleStepRunsUnderBashTests(unittest.TestCase):
    """The sample a target copies runs on Windows and macOS legs alone, and with no `shell` a Windows step runs under
    pwsh, where the `"$GITHUB_OUTPUT"` redirect has an empty target and the step fails."""

    def test_every_step_writing_the_output_names_bash(self):
        steps = _samples()
        writing = [step for step in steps if "GITHUB_OUTPUT" in step]
        self.assertTrue(writing, "the sample no longer writes the step output, so this case reads nothing")
        for step in writing:
            with self.subTest(step=step.splitlines()[0]):
                self.assertRegex(step, r"(?m)^  shell: bash$")


class WhatTheDecisionLooksAtTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reach = LEGS.reach(ROOT)
        self.assertIsNotNone(self.reach, "this root's manifest or config does not read, so nothing here is judged")

    def test_every_suite_beside_it_is_reached(self) -> None:
        suites = sorted(p.relative_to(ROOT).as_posix() for p in SCRIPTS.glob("test_*.py"))
        self.assertGreater(len(suites), 40, "the helpers directory went empty, so this checks nothing")
        for rel in suites:
            with self.subTest(suite=rel):
                self.assertTrue(LEGS.reaches(rel, *self.reach))

    def test_every_file_a_suite_reads_off_the_root_is_reached(self) -> None:
        # The subject is what the suites spell, so a suite that starts reading a file the reach misses, in a spelling
        # `SPELT` knows, fails here rather than passing on a pull request whose legs skipped. A parents walk from another
        # path, a name held in a variable and a path run as a string are not seen. `review_helpers` is read for its suites.
        sources = [*SCRIPTS.glob("test_*.py"), SCRIPTS / "review_helpers.py"]
        spelt = {rel for source in sources for rel in _spelt(source.read_text(encoding="utf-8"))}
        self.assertLessEqual(
            {".claude/settings.json", ".harness/config.json", "docs/harness-boundaries.md"},
            spelt,
            "the pattern stopped finding what the suites read")
        files = sorted({rel for spelling in spelt for rel in _files(spelling)})
        self.assertIn("docs/harness-local.md", files)
        for rel in files:
            with self.subTest(rel=rel):
                self.assertTrue(LEGS.reaches(rel, *self.reach))

    def test_the_pattern_reads_each_base_a_suite_spells(self) -> None:
        # The positive control for the case above: each spelling of the root, and `.claude/` off SCRIPTS. Built from
        # parts, so `harness_sync/tests/test_legs.py`, which scans this file the same way, reads no path in it.
        spellings = [
            ("SCRIPTS.parent", "settings.json"),
            ("ROOT", "docs", "x.md"),
            ("self.ROOT", ".harness", "c.json"),
            ("SCRIPTS.parent.parent", ".github", "w.yml"),
            ("SCRIPTS.parents[1]", "a"),
            ("REPO", "b"),
            ("(Path(__file__).resolve().parents[2]", ".harness", "r.py"),
            ("Path(__file__).resolve().parent.parent", "skills"),
            ("Path(dr.__file__).parent.parent", "c"),
            ("Path(__file__).parents[1]", "hooks"),
            ("CLAUDE.parent", ".mcp.json"),
            ("CLAUDE", "skills")]
        text = "\n".join(" / ".join([base, *(f'"{part}"' for part in parts)]) for base, *parts in spellings)
        self.assertEqual(
            [
                ".claude/settings.json",
                "docs/x.md",
                ".harness/c.json",
                ".github/w.yml",
                "a",
                "b",
                ".harness/r.py",
                ".claude/skills",
                ".claude/c",
                ".claude/hooks",
                ".mcp.json",
                ".claude/skills"],
            _spelt(text))

    def test_a_product_path_is_not_reached(self) -> None:
        # The negative control: a reach that took everything would pass both cases above and skip nothing.
        for rel in ("src/app.ts", "package.json", ".github/dependabot.yml"):
            with self.subTest(rel=rel):
                self.assertFalse(LEGS.reaches(rel, *self.reach))


if __name__ == "__main__":
    unittest.main()
