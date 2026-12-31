"""Every suite of this repository runs in exactly the jobs of `ci.yml` meant for it, and a last job reports its parts.

A suite's jobs are read off the steps' own conditions and scripts, so a split that drops a line, or a new directory of
suites no job was given, is red here.
"""

import json
import os
import re
import shutil
import subprocess
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

from harness_sync.tests.test_ci_suites import loaded
from harness_sync.tests.test_legs import LEGS, _legs, ran as slices_of
from harness_sync.tests.test_main_red_job import _jobs

ROOT = Path(__file__).resolve().parents[2]
judge = loaded()
# Where `payload-suites` and `payload-viewer` apply the payload: what runs there runs against the payload.
RENDERED = "${{ runner.temp }}/rendered"
HELPERS = [f"payload-suites ({system})" for system in ("macos-latest", "ubuntu-latest", "windows-latest")]
GATES = "payload-suites (ubuntu-latest), slice 1"
# The jobs each directory's suites run in; the helpers' run in every slice of a host together, the gates' in one.
MEANT = {
    "harness_sync/tests": ["sync-tool"],
    "measure": ["sync-tool"],
    "setup": ["sync-tool"],
    "tools/ci-runner": ["sync-tool"],
    "rendered/.claude/scripts": HELPERS,
    "rendered/.github/*": [GATES],
    "rendered/.github/comment-gate": [GATES, "payload-suites (windows-latest), slice 1"]}
SHARDS = 'python .claude/scripts/shard-harness-suite.py --slice "$SLICE"'
GATE_LOOP = '(cd "$dir" && python -m unittest) || failed=1'
# A second run of some of `harness_sync/tests` in the job that runs them all.
AGAIN = 'python -m unittest "${suites[@]}" > "$said" 2>&1 || status=$?'


def holds(condition: str | None, leg: dict[str, str]) -> bool:
    """Whether a step runs on a leg that tests: `matrix` is the leg's, and `steps.leg` said to test."""
    text = (condition or "true").replace("steps.leg.outputs.test != 'false'", "true")
    text = re.sub(r"matrix\.(\w+)", lambda key: f"'{leg[key[1]]}'", text)
    text = re.sub(r"== (\d+)", r"== '\1'", text)

    def term(one: str) -> bool:
        if one == "true":
            return True
        compared = re.fullmatch(r"'([^']*)' (==|!=) '([^']*)'", one)
        if compared is None:
            raise AssertionError(f"a condition over a suite this reads no answer from: {condition}")
        return (compared[1] == compared[3]) == (compared[2] == "==")
    return any(all(term(one) for one in either.split(" && ")) for either in text.split(" || "))


def ran_by(jobs: dict[str, str]) -> dict[tuple[str, str], list[str]]:
    """{(directory, file pattern): the jobs that run it, one twice where it runs it twice}, a rendered directory under
    `rendered/`.

    A host's slices of the helpers count once together, as `test_legs.py` holds them to be the whole, each once."""
    found: dict[tuple[str, str], list[str]] = {}
    for name, job in jobs.items():
        for leg in _legs(name) if name in LEGS else [{}]:
            for step in re.split(r"^(?=      - )", job + "\n", flags=re.M)[1:]:
                lines = [line for line in (judge.value(step, "run") or "").split("\n")
                         if "unittest" in line or "shard-harness-suite" in line]
                if not lines or not holds(judge.value(step, "if"), leg):
                    continue
                if judge.value(step, "continue-on-error"):
                    raise AssertionError(f"{name} forgives a step that runs suites")
                at = (judge.value(step, "working-directory") or ".").replace(RENDERED, "rendered")
                where = f"payload-suites ({leg['os']})" if leg else name
                for line in map(str.strip, lines):
                    if line == AGAIN:
                        continue
                    if line == SHARDS:
                        if 1 in slices_of(leg):
                            found.setdefault((f"{at}/.claude/scripts", "test_*.py"), []).append(where)
                        continue
                    read = (f"{at}/.github/*", "test*.py") if line == GATE_LOOP else judge.discovered(line, at, False)
                    if read is None:
                        raise AssertionError(f"{name} runs suites by a line this does not read: {line}")
                    found.setdefault(read, []).append(f"{where}, slice {leg['slice']}" if leg else where)
    return found


def wanted(ran: dict[tuple[str, str], list[str]], path: str) -> tuple[list[str], list[str]]:
    """(the jobs that run a suite, the jobs meant to), by the tree it is tested in."""
    # The payload's, and this root's own helpers, are tested in the rendered tree; the viewer's are in both.
    rel = re.sub(r"^payload/", "rendered/", path)
    directory, _, file = re.sub(r"^\.claude/", "rendered/.claude/", rel).rpartition("/")
    every_gate = "rendered/.github/*"
    at = {directory, f"rendered/{directory}"}
    if re.fullmatch(r"rendered/\.github/[^/]+", directory):
        at.add(every_gate)
    jobs = [job for (where, pattern), names in ran.items() if where in at and fnmatchcase(file, pattern)
            for job in names]
    if directory == "viewer":
        return sorted(jobs), ["payload-viewer", "sync-tool"]
    return sorted(jobs), sorted(MEANT.get(directory, MEANT[every_gate] if every_gate in at else []))


class EverySuiteRunsWhereItIsMeantTo(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = _jobs()
        managed = json.loads((ROOT / ".harness/manifest.json").read_text(encoding="utf-8"))["files"]
        # A rendered root suite is its payload source a sync ago, which is the one that runs.
        self.suites = [path for path in judge.tracked(ROOT)
                       if re.search(r"(?:^|/)test_[^/]*\.py$", path) and path not in managed]

    def test_each_suite_runs_in_exactly_the_jobs_meant(self) -> None:
        ran = ran_by(self.jobs)
        self.assertLessEqual(
            {"harness_sync/tests", "viewer", "payload/.claude/scripts", ".claude/scripts"},
            {path.rpartition("/")[0] for path in self.suites})
        for path in self.suites:
            with self.subTest(suite=path):
                jobs, meant = wanted(ran, path)
                self.assertTrue(meant, "no job is meant to run its suites")
                self.assertEqual(meant, jobs)

    def test_no_job_runs_a_directory_that_holds_no_suite(self) -> None:
        held = {re.sub(r"^payload/|^(?=\.claude/)", "rendered/", path).rpartition("/")[0] for path in self.suites}
        for directory, _ in ran_by(self.jobs):
            with self.subTest(directory=directory):
                self.assertTrue(directory == "rendered/.github/*" or directory in held
                                or directory.removeprefix("rendered/") in held)

    def test_a_suite_taken_out_of_a_job_or_run_twice_is_seen(self) -> None:
        # The positive control: each edit is one a split could make.
        line = "      - run: python -m unittest discover -s measure -t .\n"
        self.assertIn(line, self.jobs["sync-tool"])
        for job, before, after, path in (
            ("sync-tool", line, "", "measure/test_x.py"),
            ("sync-tool", "discover -s viewer", "discover -s measure", "viewer/test_y.py"),
            ("sync-tool", "discover -s viewer", "discover -s measure", "measure/test_y.py"),
            ("sync-tool", "[!ghsy]", "[!hsy]", "viewer/test_page_g.py"),
            ("sync-tool", "test_page_*s.py", "test_page_*z.py", "viewer/test_page_s.py"),
            ("sync-tool", "[gy]", "[y]", "viewer/test_page_g.py"),
            ("sync-tool", "[!hty]", "[!ht]", "harness_sync/tests/test_y.py"),
            ("sync-tool", "test_*y.py", "test_*z.py", "harness_sync/tests/test_y.py"),
            ("payload-suites", " && matrix.slice == 1\n", "\n", "payload/.github/commit-gate/test_x.py"),
            (
                "payload-suites",
                "if: matrix.os == 'ubuntu-latest' ||",
                "if: matrix.os == 'macos-latest' &&",
                "payload/.claude/scripts/test_x.py")
        ):
            with self.subTest(job=job, path=path):
                self.assertIn(before, self.jobs[job])
                jobs, meant = wanted(ran_by({**self.jobs, job: self.jobs[job].replace(before, after)}), path)
                self.assertNotEqual(meant, jobs)

    def test_a_line_or_a_condition_it_cannot_read_or_a_forgiven_step_is_an_error(self) -> None:
        for before, after in (
            (
                "          python -m unittest discover -s viewer",
                "          timeout 60 python -m unittest discover -s viewer"),
            ("        run: |\n", "        if: github.actor == 'x'\n        run: |\n"),
            ("        run: |\n", "        continue-on-error: true\n        run: |\n")
        ):
            job = self.jobs["sync-tool"]
            self.assertIn(before, job)
            with self.subTest(after=after), self.assertRaises(AssertionError):
                ran_by({"sync-tool": job.replace(before, after)})

    def test_a_viewer_suite_that_holds_the_page_to_a_time_runs_beside_nothing(self) -> None:
        timed = [path.name for path in sorted((ROOT / "viewer").glob("test_page_*.py"))
                 if re.search(r"within \d+ ms", path.read_text(encoding="utf-8"))]
        self.assertEqual(["test_page_long.py", "test_page_memory.py"], timed)
        for job in ("sync-tool", "payload-viewer"):
            for step in re.split(r"^(?=      - )", self.jobs[job] + "\n", flags=re.M)[1:]:
                lines = (judge.value(step, "run") or "").split("\n")
                read = [judge.discovered(line, ".", False) for line in lines]
                viewer = [one[1] for one in read if one and one[0].endswith("viewer")]
                if any(fnmatchcase(name, pattern) for pattern in viewer for name in timed):
                    with self.subTest(job=job):
                        self.assertEqual(1, len(lines))

    def test_the_viewer_meets_the_payload_as_the_helpers_do(self) -> None:
        name = "      - name: Apply the payload to a worktree of this commit\n"
        applied = [self.jobs[job].split(name, 1)[1].split("      - ", 1)[0].strip()
                   for job in ("payload-suites", "payload-viewer")]
        self.assertIn("python -m harness_sync apply --payload payload", applied[0])
        self.assertEqual({applied[0]}, set(applied))


class ALastJobPassesForItsParts(unittest.TestCase):
    """The required context no job that tests reports: the ruleset hears a part only through it. `sync-tool` tests and
    reports itself."""

    PARTS = {
        "payload-macos": ["payload-suites", "payload-suites-last"],
        "payload-ubuntu": ["payload-suites", "payload-viewer"]}

    def setUp(self) -> None:
        self.jobs = _jobs()

    def test_each_needs_every_part_and_runs_whatever_became_of_them(self) -> None:
        for name, parts in self.PARTS.items():
            with self.subTest(job=name):
                self.assertIn(f"    needs: [{', '.join(parts)}]\n", self.jobs[name])
                self.assertIn("    if: always()\n", self.jobs[name])
                self.assertIn("NEEDS: ${{ toJSON(needs) }}\n", self.jobs[name])
                self.assertIn(f"    name: payload-suites ({name.split('-')[1]}-latest)\n", self.jobs[name])
        # Under its id, and never skipped, which passes a required check: it waits for no job and has no condition.
        self.assertNotRegex(self.jobs["sync-tool"], r"(?m)^    (?:name|if|needs):")

    def test_every_job_that_runs_a_suite_is_a_part(self) -> None:
        testing = {name for name, job in self.jobs.items() if SHARDS in job or ran_by({name: job})}
        self.assertEqual(testing, {"sync-tool", *(part for parts in self.PARTS.values() for part in parts)})

    def test_a_part_that_did_not_succeed_is_no_pass(self) -> None:
        for name, parts in self.PARTS.items():
            script = judge.value(re.split(r"^(?=      - )", self.jobs[name] + "\n", flags=re.M)[1], "run")
            for result in ("success", "failure", "cancelled", "skipped"):
                with self.subTest(job=name, result=result):
                    needs = {part: {"result": "success", "outputs": {}} for part in parts}
                    needs[parts[-1]]["result"] = result
                    self.assertEqual(result == "success", self.passes(script, needs))
            self.assertFalse(self.passes(script, {}))

    def passes(self, script: str, needs: dict) -> bool:
        done = subprocess.run(
            [shutil.which("bash"), "-e", "-c", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "NEEDS": json.dumps(needs)})
        self.assertIn(done.returncode, (0, 1), done.stderr)
        for part in needs:
            self.assertIn(f"{part}: {needs[part]['result']}", done.stdout)
        return done.returncode == 0


if __name__ == "__main__":
    unittest.main()
