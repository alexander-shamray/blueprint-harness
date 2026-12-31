"""The skip on `payload-suites`' windows and macos legs: real merge commits, and the workflow as it is written."""

import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from harness_sync.__main__ import main
from harness_sync.legs import REACH, changed_paths, reaches, should_test
from harness_sync.tests.test_main_red_job import _jobs

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
# Where a path a leg suite spells off the rendered tree comes from, when it is not the payload's file of the same name:
# the base renders `settings.json`, the workflow adds this root's own locals to its copy of backend's config,
# apply writes the manifest, and `harness-local.md` is this repository's own, which apply leaves in place.
RENDERED = {
    ".claude/settings.json": ("payload/.harness/settings.base.json",),
    ".harness/config.json": ("targets/blueprint-backend.config.json", ".harness/config.json"),
    ".harness/manifest.json": ("harness_sync/apply.py",),
    "docs/harness-local.md": ("docs/harness-local.md",)}
HELPERS = "payload/.claude/scripts"
# On a leg for its fixture, so what it reads is not why it runs there: `TheShippedTree` reads the whole tree off its
# `ROOT`, which `REACH` deliberately does not hold: Linux runs it on every pull request.
FIXTURE_SUITES = {"payload/.github/comment-gate/test_comment_gate.py"}
# A path spelt off the rendered root, or off `.claude/`, each `/ "part"` after it. A module's own `__file__` reaches
# either, resolved or not: `parents[2]` is the root, and `parents[1]` or `parent.parent` is `.claude/`.
FILE = r'Path\((?:\w+\.)?__file__\)(?:\.resolve\(\))?'
SPELT = re.compile(rf'\b(?:(?P<root>SCRIPTS\.parent\.parent|SCRIPTS\.parents\[1\]|ROOT|REPO|COMMANDS\.parent\.parent'
                   rf'|{FILE}\.parents\[2\])|(?P<claude>SCRIPTS\.parent|{FILE}\.(?:parents\[1\]|parent\.parent)))'
                   r'((?:\s*/\s*"[^"]+")+)')
IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _code_lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]


def _own_files() -> list[str]:
    """This root's own files where the suite reads a whole directory: no manifest lists them, and apply leaves them."""
    managed = json.loads((ROOT / ".harness" / "manifest.json").read_text(encoding="utf-8"))["files"]
    return [rel for directory in (".claude/commands", ".claude/scripts", "docs/commands")
            for path in sorted((ROOT / directory).iterdir()) if path.is_file()
            and (rel := path.relative_to(ROOT).as_posix()) not in managed]


def _leg_suites() -> list[str]:
    """Each suite a leg runs: the payload's whole helpers directory, each a step names by `-p`, and this root's own."""
    code = "\n".join(_code_lines(CI))
    named = re.findall(r'-s (\S+) -p "(test_\w+\.py)"', code)
    whole = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / HELPERS).glob("test_*.py"))
    own = [rel for rel in _own_files() if Path(rel).match("test_*.py")]
    return whole + [f"payload/{directory}/{suite}" for directory, suite in named] + own


def _spelt(text: str) -> list[str]:
    """The rendered-tree paths a suite's source spells, `.claude/`-relative ones made root-relative."""
    found = []
    for _, claude, chain in SPELT.findall(text):
        rel = "/".join(re.findall(r'"([^"]+)"', chain))
        found.append(f".claude/{rel}" if claude else rel)
    return found


class PullRequestTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.write("README.md", "base\n")
        self.write("payload/.claude/hooks/guard.py", "base\n")
        self.commit("base")

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, env={**os.environ, **IDENTITY})

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, subject: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)

    def merge_branch_holding(self, change) -> None:
        """HEAD becomes what GitHub's merge ref is: a merge whose first parent is the base."""
        self.git("switch", "-q", "-c", "work")
        change()
        self.commit("work")
        self.git("switch", "-q", "main")
        self.write("base-moved.md", "other\n")
        self.commit("base moved")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "work")

    def test_a_docs_pull_request_skips(self) -> None:
        self.merge_branch_holding(lambda: self.write("README.md", "docs\n"))
        self.assertEqual(changed_paths(self.root), ["README.md"])
        self.assertFalse(should_test("pull_request", self.root))

    def test_a_hook_pull_request_tests(self) -> None:
        self.merge_branch_holding(lambda: self.write("payload/.claude/hooks/guard.py", "changed\n"))
        self.assertTrue(should_test("pull_request", self.root))

    def test_a_move_out_of_a_reached_tree_tests(self) -> None:
        self.merge_branch_holding(lambda: self.git("mv", "payload/.claude/hooks/guard.py", "docs-guard.py"))
        self.assertTrue(should_test("pull_request", self.root))

    def test_a_path_git_would_quote_still_reaches(self) -> None:
        self.merge_branch_holding(lambda: self.write("payload/.claude/scripts/тест.py", "new\n"))
        self.assertEqual(changed_paths(self.root), ["payload/.claude/scripts/тест.py"])
        self.assertTrue(should_test("pull_request", self.root))

    def test_a_push_tests_whatever_it_touches(self) -> None:
        self.merge_branch_holding(lambda: self.write("README.md", "docs\n"))
        self.assertTrue(should_test("push", self.root))

    def test_a_head_that_is_not_a_merge_tests(self) -> None:
        self.write("README.md", "docs\n")
        self.commit("not a merge")
        self.assertIsNone(changed_paths(self.root))
        self.assertTrue(should_test("pull_request", self.root))

    def test_a_merge_with_an_empty_diff_tests(self) -> None:
        self.git("switch", "-q", "-c", "work")
        self.git("commit", "-q", "--allow-empty", "-m", "empty")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "work")
        self.assertEqual(changed_paths(self.root), [])
        self.assertTrue(should_test("pull_request", self.root))

    def test_one_changed_byte_of_what_a_leg_reads_moves_its_key(self) -> None:
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root)

        def key(event: str = "push", leg: str = "macos-latest") -> str:
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(0, main(["legs", "--event", event, "--leg", leg]))
            self.assertRegex(out.getvalue(), r"\Atest=(true|false)\nkey=(harness-leg-[a-z-]+-[0-9a-f]{64})?\n\Z")
            return out.getvalue().split("key=", 1)[1].strip()

        with mock.patch.dict(os.environ, {"ImageOS": "macos15", "ImageVersion": "1"}):
            proved = key()
            self.assertNotEqual("", proved)
            self.assertNotEqual(proved, key(leg="windows-latest"))
            self.assertEqual(proved, key("workflow_dispatch"))
            self.assertEqual("", key("pull_request"))
            self.write("README.md", "docs\n")
            self.commit("nothing a leg reads")
            self.assertEqual(proved, key())
            self.write("payload/.claude/hooks/guard.py", "bass\n")
            self.commit("one byte")
            self.assertNotEqual(proved, key())
            with mock.patch.dict(os.environ, {"ImageVersion": ""}):
                self.assertEqual("", key())


class TheProofStepsTests(unittest.TestCase):
    """The workflow around the proof: who asks for one, who records one, and that no failure of either skips a leg."""

    def setUp(self) -> None:
        code = "\n".join(_code_lines(CI)).split("\n  payload-suites:\n", 1)[1].split("\n  payload-", 1)[0]
        self.steps = re.split(r"(?m)^      - ", code)[1:]

    def named(self, name: str) -> tuple[int, str]:
        found = [(n, step) for n, step in enumerate(self.steps) if step.startswith(f"name: {name}\n")]
        self.assertEqual(1, len(found), name)
        return found[0]

    def test_the_proof_is_looked_for_by_its_exact_key_between_the_two_decisions(self) -> None:
        (reach_at, reach), (look_at, look), (leg_at, leg) = map(
            self.named,
            ("Decide whether this leg tests", "Look for main's proof of this leg", "Skip a leg main has proved"))
        self.assertEqual([reach_at, reach_at + 1, reach_at + 2], [reach_at, look_at, leg_at])
        self.assertIn(
            "LEG: ${{ matrix.os }}-slice-${{ matrix.slice }}-of-${{ matrix.slices }}\n",
            reach)
        self.assertIn("if: steps.reach.outputs.key != ''\n", look)
        # A prefix would restore another key's record, which only an exact key may stand for.
        self.assertNotIn("restore-keys", look)
        self.assertIn("id: leg\n", leg)

    def test_each_shell_step_is_the_sample_the_payload_tests(self) -> None:
        # `test_harness_legs.py` runs the sample's scripts, so a copy that drifts from it is run by no suite.
        text = (ROOT / "payload/docs/harness-boundaries.md").read_text(encoding="utf-8")
        for name in ("Skip a leg main has proved", "Record that main passed this leg"):
            with self.subTest(step=name):
                sample = text.split(f"- name: {name}\n", 1)[1].split("  run: |\n", 1)[1]
                script = re.match(r"(?:    .*\n)+", sample).group(0)
                ours = self.named(name)[1].split("        run: |\n", 1)[1]
                self.assertEqual(
                    [line[4:] for line in script.splitlines()],
                    [line[10:] for line in ours.splitlines() if line.strip()])

    def test_only_a_push_to_main_that_tested_records_and_as_the_last_step(self) -> None:
        (record_at, record), (keep_at, keep) = map(self.named, ("Record that main passed this leg", "Keep the record"))
        self.assertEqual([len(self.steps) - 2, len(self.steps) - 1], [record_at, keep_at])
        condition = " ".join(record.split("if: >-\n", 1)[1].split("continue-on-error", 1)[0].split())
        self.assertEqual(
            "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
            "steps.reach.outputs.key != '' && steps.leg.outputs.test != 'false'",
            condition)
        self.assertIn("if: steps.record.outcome == 'success'\n", keep)

    def test_a_failed_proof_step_never_fails_the_leg(self) -> None:
        for name in (
            "Look for main's proof of this leg",
            "Skip a leg main has proved",
            "Record that main passed this leg",
            "Keep the record"
        ):
            with self.subTest(step=name):
                self.assertIn("continue-on-error: true\n", self.named(name)[1])

    def test_the_record_is_kept_and_looked_for_at_one_path_and_key(self) -> None:
        # The cache's own version is a hash of the path as written, so another spelling restores nothing.
        taken = [re.search(r"        with:\n((?:          .+\n?)+)", self.named(name)[1]).group(1).split()
                 for name in ("Look for main's proof of this leg", "Keep the record")]
        self.assertEqual(taken[0], taken[1])


class WhatTheFilterLooksAtTests(unittest.TestCase):
    def test_every_entry_names_a_path_this_tree_has(self) -> None:
        self.assertEqual([entry for entry in REACH if not (ROOT / entry).exists()], [])

    def test_the_legs_run_the_whole_helpers_suite(self) -> None:
        # The legs once ran four named modules, and frontend's first whole run off Linux failed 142 cases. A step
        # that narrowed the run again with `-p` would pass every case below on the modules it kept.
        code = "\n".join(_code_lines(CI))
        self.assertEqual(1, code.count("python .claude/scripts/shard-harness-suite.py"), code)
        self.assertEqual([], re.findall(r"-s \.claude/scripts", code))
        step = code.split("- name: Test the review helpers", 1)[1].split("- name:", 1)[0]
        self.assertIn("if: matrix.os == 'ubuntu-latest' || steps.leg.outputs.test != 'false'", step)

    def test_every_suite_the_legs_run_is_reached(self) -> None:
        suites = _leg_suites()
        self.assertGreater(len(suites), 40, "the helpers directory went empty, so this checks nothing")
        self.assertLessEqual(FIXTURE_SUITES, set(suites))
        for rel in suites:
            with self.subTest(suite=rel):
                self.assertTrue((ROOT / rel).is_file())
                self.assertTrue(reaches([rel]))

    def test_every_file_the_payload_does_not_hold_is_reached(self) -> None:
        own = _own_files()
        self.assertLessEqual(
            {".claude/commands/conduct.md", ".claude/scripts/conduct_watch.py", "docs/commands/conduct.md"},
            set(own))
        self.assertEqual([], [rel for rel in own if not reaches([rel])])

    def test_every_file_a_leg_suite_reads_beside_it_is_reached(self) -> None:
        # The subject is what the suites spell, so a suite that starts reading a file `REACH` misses fails here
        # rather than passing on a pull request whose legs skipped. `review_helpers` is read for its suites.
        sources = [s for s in _leg_suites() if s not in FIXTURE_SUITES] + [f"{HELPERS}/review_helpers.py"]
        spelt = {rel for source in sources for rel in _spelt((ROOT / source).read_text(encoding="utf-8"))}
        self.assertLessEqual(
            {".claude/settings.json", ".harness/config.json", "docs/harness-boundaries.md"},
            spelt,
            "the pattern stopped finding what the suites read")
        for rel in sorted(spelt):
            # A file neither rendered nor the payload's is this root's own, which only its own suites spell.
            held = f"payload/{rel}" if (ROOT / "payload" / rel).exists() else rel
            for path in RENDERED.get(rel, (held,)):
                with self.subTest(rel=rel, path=path):
                    self.assertTrue((ROOT / path).exists(), path)
                    self.assertTrue(reaches([path]))

    def test_the_pattern_reads_each_base_a_suite_spells(self) -> None:
        # The positive control for the case above: each spelling of the rendered root, and `.claude/` off SCRIPTS.
        text = "\n".join([
            'SCRIPTS.parent / "settings.json"',
            'ROOT / "docs" / "x.md"',
            'self.ROOT / ".harness" / "c.json"',
            'SCRIPTS.parent.parent / ".github" / "w.yml"',
            'SCRIPTS.parents[1] / "a"',
            'REPO / "b"',
            '(Path(__file__).resolve().parents[2] / ".harness" / "r.py"',
            'Path(__file__).resolve().parent.parent / "skills"',
            'Path(dr.__file__).parent.parent / "c"',
            'Path(__file__).parents[1] / "hooks"'])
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
                ".claude/hooks"],
            _spelt(text))

    def test_every_leg_step_obeys_the_decision(self) -> None:
        conditions = [line.strip() for line in _code_lines(CI)
                      if re.search(r"matrix\.os (?:!= 'ubuntu-latest'|== '(?:windows|macos)-latest')", line)]
        gated = [line for line in conditions if "steps.leg.outputs.test != 'false'" in line]
        # The positive control: each gated leg-only step is a suite run, the Defender switch or the move of TEMP, so a
        # step the pattern stops reading, or a new kind of step, fails here rather than passing unread.
        self.assertEqual(len(gated), len(re.findall(r'-p "test_|Set-MpPreference|"TEMP=', "\n".join(_code_lines(CI)))))
        self.assertEqual(
            len(conditions),
            len(gated) + 2,
            "only the decision and the proof that may lift it are ungated")

    def test_every_leg_runs_the_suite_through_the_shard_runner(self) -> None:
        # The windows and macos legs once ran it serially, which made them the slowest job in the workflow.
        # The step's whole script is read, so a branch on the host that sent one leg elsewhere fails here.
        code = "\n".join(_code_lines(CI))
        step = code.split("- name: Test the review helpers", 1)[1].split("- name:", 1)[0]
        script = [line.strip() for line in step.split("run: |", 1)[1].splitlines() if line.strip()]
        self.assertEqual(
            ["bash --version | head -n 1", 'python .claude/scripts/shard-harness-suite.py --slice "$SLICE"'],
            script)
        self.assertIn("SLICE: ${{ matrix.slice }}/${{ matrix.slices }}\n", step)

    def test_the_decision_runs_with_the_parent_it_reads(self) -> None:
        code = "\n".join(_code_lines(CI))
        self.assertIn("id: reach", code)
        self.assertIn('python -m harness_sync legs --event "$GITHUB_EVENT_NAME" --leg "$LEG" >> "$GITHUB_OUTPUT"', code)
        self.assertIn("fetch-depth: 2", code.split("  payload-suites:", 1)[1])


# The jobs whose matrices list the legs: the second's is asked for once every leg of the first is.
LEGS = ("payload-suites", "payload-suites-last")


def _legs(*jobs: str) -> list[dict[str, str]]:
    """Each leg of `jobs`, or of both, as the matrix's `include` lists it, keys and values as written."""
    code = "\n".join(_code_lines(CI))
    blocks = [code.split(f"\n  {job}:\n", 1)[1].split("        include:\n", 1)[1].split("\n    runs-on:", 1)[0]
              for job in jobs or LEGS]
    legs = []
    for line in "\n".join(blocks).splitlines():
        entry = re.fullmatch(r"          (?:(- )|  )(\w+): (\S+)", line)
        if entry is None:
            continue
        if entry.group(1):
            legs.append({})
        legs[-1][entry.group(2)] = entry.group(3)
    return legs


def ran(leg: dict[str, str]) -> range:
    """The slices a leg runs, by its `slice`: one, or a span as `1-5`."""
    first, _, last = leg["slice"].partition("-")
    return range(int(first), int(last or first) + 1)


class TheSlicesTests(unittest.TestCase):
    """Each host runs the suite in slices, which are only the suite where they are each of one count, once."""

    HOSTS = ("macos-latest", "ubuntu-latest", "windows-latest")

    def test_the_legs_are_the_three_hosts_each_in_slices(self) -> None:
        self.assertEqual(set(self.HOSTS), {leg["os"] for leg in _legs()})
        self.assertEqual([], [leg for leg in _legs() if set(leg) != {"os", "slice", "slices"}])

    def test_a_systems_slices_are_one_to_their_count_each_once(self) -> None:
        # A slice dropped from the list, or two counts in it, passes every leg over tests no leg ran.
        for system in self.HOSTS:
            with self.subTest(system=system):
                sliced = [leg for leg in _legs() if leg["os"] == system]
                counts = {leg.get("slices") for leg in sliced}
                self.assertEqual(1, len(counts), counts)
                count = int(counts.pop())
                self.assertGreater(count, 1)
                self.assertEqual(list(range(1, count + 1)), sorted(n for leg in sliced for n in ran(leg)))

    def test_macos_has_two_long_legs_and_a_shorter_one_asked_for_last(self) -> None:
        # An account runs five macOS jobs at once and two runs ask for six, so one leg waits for another to end: a short
        # one, where both runs asked for their long ones first.
        long, last = (_legs(job) for job in LEGS)
        lengths = [len(ran(leg)) for leg in long if leg["os"] == "macos-latest"]
        self.assertEqual(2, len(lengths))
        self.assertEqual(lengths[0], lengths[1])
        self.assertEqual(["macos-latest"], [leg["os"] for leg in last])
        self.assertLessEqual(2 * len(ran(last[0])), lengths[0])

    def test_the_last_leg_waits_for_a_job_that_waits_for_none(self) -> None:
        jobs = _jobs()
        self.assertIn("\n    needs: before-last\n", jobs[LEGS[1]])
        self.assertNotIn("needs:", jobs[LEGS[0]])
        # The first in the file, so the first GitHub is asked for, and one that neither waits, tests nor checks out.
        self.assertEqual("before-last", next(iter(jobs)))
        self.assertNotRegex(jobs["before-last"], r"needs:|uses:|\bif:|python")

    def test_the_last_leg_is_run_as_the_others_are(self) -> None:
        # What differs is what it waits for and its matrix, so nothing a leg needs is given to one job alone.
        shapes = []
        for name in LEGS:
            job = _jobs()[name].replace("      fail-fast: false\n", "").replace("    needs: before-last\n", "")
            shapes.append(re.sub(r"        include:\n(?:          .+\n)+", "", job).strip())
        self.assertIn("Test the review helpers", shapes[0])
        self.assertEqual(shapes[0].replace("steps: &leg-steps", "steps:"), shapes[1])

    def test_no_leg_reports_a_required_context(self) -> None:
        # The ruleset matches a check by its name, so a slice under the whole's name would pass for all of them.
        job = "\n".join(_code_lines(CI)).split("\n  payload-suites:\n", 1)[1]
        self.assertEqual(
            "payload-suites (${{ matrix.os }}, slice ${{ matrix.slice }} of ${{ matrix.slices }})",
            re.search(r"^    name: (.+)$", job, re.MULTILINE).group(1))

    def test_a_sliced_systems_context_is_green_only_on_every_leg_green(self) -> None:
        code = "\n".join(_code_lines(CI))
        # Ubuntu's and macOS's, which need another job too, are run by `test_suite_jobs.py`.
        self.assertEqual({"macos-latest"}, {leg["os"] for leg in _legs(LEGS[1])})
        job = re.split(r"\n  (?=\S)", code.split("\n  payload-windows:\n", 1)[1], maxsplit=1)[0]
        self.assertIn("    name: payload-suites (windows-latest)\n", job)
        self.assertIn("    needs: payload-suites\n", job)
        # Skipped by its condition, a job passes a required check, so it runs on a cancelled run and reads it.
        self.assertIn("    if: always()\n", job)
        self.assertIn("RESULT: ${{ needs.payload-suites.result }}", job)
        self.assertIn('[ "$RESULT" = success ]', job)

    def test_the_comment_gate_fixture_runs_on_one_windows_slice(self) -> None:
        code = "\n".join(_code_lines(CI))
        step = code.split("- name: Test the comment gate's fixture", 1)[1].split("\n  payload-viewer:", 1)[0]
        self.assertIn("matrix.os == 'windows-latest' && matrix.slice == 1 &&", step)

    def test_each_leg_keeps_its_timings_under_a_name_of_its_own(self) -> None:
        # Two legs uploading one artefact name fail the second upload.
        step = "\n".join(_code_lines(CI)).split("- name: Keep the run's timings", 1)[1].split("- name:", 1)[0]
        self.assertIn(
            "name: harness-timings-${{ matrix.os }}-slice-${{ matrix.slice }}-of-${{ matrix.slices }}\n",
            step)


if __name__ == "__main__":
    unittest.main()
