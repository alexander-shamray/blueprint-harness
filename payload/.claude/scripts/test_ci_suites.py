"""Each suite `.harness/config.json` says a CI job runs is one a `run:` line of that job runs, whatever else is green.

`sync_pr.py run-local-suites` skips such a suite once the job passed at the head, so a suite taken out of the job and
left in the config would be tested nowhere. What a line is not read as running counts as not run.
"""

import json
import re
import shlex
import subprocess
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

import sync_pr

ROOT = Path(__file__).resolve().parents[2]
SHARDS = "python .claude/scripts/shard-harness-suite.py"
SLICED = SHARDS + ' ${SLICE:+--slice "$SLICE"}'


def jobs_of(workflow):
    """Each job's text by id, its comment lines left out; none where the workflow moves every script elsewhere."""
    code = "\n".join(line for line in workflow.replace("\r\n", "\n").splitlines() if not line.lstrip().startswith("#"))
    if re.search(r"^defaults:\n  run:\n(?:    .*\n)*?    working-directory:", code, re.M):
        return {}
    parts = re.split(r"^  ([\w-]+):[ ]*$", code.partition("\njobs:\n")[2], flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def named(job, name):
    """The leg `name` is of `job`, a pair of its id and text: `` for the whole job, or None where it is not its."""
    ident, text = job
    leg = re.fullmatch(re.escape(ident) + r" \(([\w.-]+)\)", name)
    if leg:
        return leg[1] if re.search(rf"^ +(?:- os: |os: \[.*\b){re.escape(leg[1])}\b", text, re.M) else None
    return "" if name == ident and not re.search(r"^    (?:name|strategy):", text, re.M) else None


def value(step, key):
    """A key's value in a step, a folded or literal block joined line by line, or None."""
    found = re.search(rf"^(?:      - |        ){key}: *(.*)\n((?: {{9,}}.*\n|\n)*)", step, re.M)
    if not found:
        return None
    if not re.fullmatch(r"[|>][+-]?", found[1]):
        return found[1].strip()
    lines = [line for line in found[2].split("\n") if line.strip()]
    indent = min(len(line) - len(line.lstrip()) for line in lines)
    return "\n".join(line[indent:].rstrip() for line in lines)


def always(condition, leg, steps=()):
    """Whether a step under this `if:` runs in every green job of the leg, on a head a pull request or a push tests."""
    text = " ".join((condition or "").split())
    text = re.sub(r"^\$\{\{ (.*) \}\}$", r"\1", text)

    def holds(term):
        other = re.fullmatch(r"matrix\.os (==|!=) '([\w.-]+)'", term)
        if other and leg:
            return (other[2] == leg) == (other[1] == "==")
        earlier = re.fullmatch(r"steps\.([\w-]+)\.outcome == 'success'", term)
        if earlier:
            # A step its own condition skipped, or one that failed and was forgiven, leaves the job as green.
            return any(value(step, "id") == earlier[1] and always(value(step, "if"), leg)
                       and not value(step, "continue-on-error") for step in steps)
        return (term in ("", "!cancelled()", "!inputs.ref")
                or term == "runner.os == 'Linux'" and leg.startswith("ubuntu"))
    return any(all(holds(term) for term in either.split(" && ")) for either in text.split(" || "))


def discovered(line, directory, whole):
    """(directory, pattern) one line of a script runs from the root, or None. `whole`: this leg is given no slice."""
    if line == SHARDS or line == SLICED and whole:
        return (".claude/scripts", "test_*.py") if directory == "." else None
    if not re.fullmatch(r"python3? -m unittest(?: discover [\w./*'\"\[\]! -]+)?", line):
        return None
    start, pattern, rest = ".", "test*.py", shlex.split(line)[4:]
    while rest:
        flag = rest.pop(0)
        if flag == "-v":
            continue
        if flag not in ("-s", "-t", "-p") or not rest:
            return None
        given = rest.pop(0)
        start, pattern = (given if flag == "-s" else start), (given if flag == "-p" else pattern)
    return "/".join(part for part in f"{directory}/{start}".split("/") if part != ".") or ".", pattern


def runs(job, leg):
    """What the job's scripts discover, by the lines at their own indent of the steps nothing can skip or forgive."""
    moved = r"^    defaults:\n      run:\n(?:        .*\n)*?        working-directory:"
    if re.search(r"^    continue-on-error:", job, re.M) or re.search(moved, job, re.M):
        return []
    whole = not re.search(rf"^ +- os: {re.escape(leg)}\n +slice:", job, re.M) if leg else False
    found, steps = [], re.split(r"^(?=      - )", job + "\n", flags=re.M)[1:]
    for step in steps:
        script, directory = value(step, "run"), value(step, "working-directory") or "."
        forgiven = value(step, "continue-on-error")
        if script and "${{" not in directory and not forgiven and always(value(step, "if"), leg, steps):
            # Past one of these a line runs elsewhere, may not run, or fails unseen.
            sure = re.split(r"^(?:cd|pushd|exit|exec|set \+)", script, maxsplit=1, flags=re.M)[0]
            found += [each for line in sure.split("\n") if (each := discovered(line, directory, whole))]
    return found


def unheld(claims, workflows, files):
    """What of `claims`, {job: globs}, the workflows' texts do not bear out, a line each."""
    problems = []
    for name, globs in claims.items():
        legs = [(text, leg) for workflow in workflows for job in jobs_of(workflow).items()
                for text, leg in [(job[1], named(job, name))] if leg is not None]
        if len(legs) != 1:
            problems.append(f"{name}: {len(legs)} jobs have the name, not one")
            continue
        found = runs(*legs[0])
        for glob in globs:
            suites = [path for path in files
                      if sync_pr.glob_match(glob, path) and fnmatchcase(path.rpartition("/")[2], "test_*.py")]
            if not suites:
                problems.append(f"{name}: {glob} matches no suite")
            for directory, _, file in (path.rpartition("/") for path in suites):
                if not any(at == (directory or ".") and fnmatchcase(file, pattern) for at, pattern in found):
                    problems.append(f"{name}: no line of it runs {directory}/{file}")
    return problems


def tracked(root):
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return listed.decode("utf-8").split("\0")


def of_checkout(root, claims):
    """`unheld` for a checkout's own workflows and tracked files."""
    flows = sorted(p for p in (root / ".github" / "workflows").iterdir() if p.suffix in (".yml", ".yaml"))
    return unheld(claims, [p.read_text(encoding="utf-8") for p in flows], tracked(root))


class TheConfigIsHeldToTheWorkflows(unittest.TestCase):
    # The harness renders this suite under a target's config beside workflows of its own, and holds its own config in
    # harness_sync/tests/test_ci_suites.py.
    def test_each_suite_a_job_is_said_to_run_is_run_by_it(self):
        if any(name.startswith("payload/") for name in tracked(ROOT)):
            self.skipTest("the harness's own config is held by harness_sync/tests")
        config = json.loads((ROOT / ".harness" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual([], of_checkout(ROOT, config.get("local_suites", {}).get("ci", {})))


class WhatALineRuns(unittest.TestCase):
    FLOW = """on: push

jobs:
  plain:
    runs-on: ubuntu-latest
    steps:
      - run: python -m unittest discover -s tools -t .
      - name: In a directory
        working-directory: .github/a-gate
        run: python -m unittest
      - if: github.event_name == 'push'
        run: python -m unittest discover -s sometimes
      - run: python -m unittest discover -s forgiven || true
      - continue-on-error: true
        run: python -m unittest discover -s ignored
      - run: |
          if false; then
            python -m unittest discover -s inside
          fi
          python -m unittest discover -s last -p "test_o*.py"
      - run: python -m unittest discover -s halves -p 'test_*[!ab].py'
      - id: setup
        uses: actions/setup-python@v7
      - if: ${{ !cancelled() && steps.setup.outcome == 'success' }}
        run: python -m unittest discover -s after
      - id: maybe
        if: hashFiles('x') != ''
        run: echo x
      - if: steps.maybe.outcome == 'success'
        run: python -m unittest discover -s perhaps
      - id: lenient
        continue-on-error: true
        run: echo x
      - if: steps.lenient.outcome == 'success'
        run: python -m unittest discover -s lucky
  legs:
    name: legs (${{ matrix.os }})
    strategy:
      matrix:
        include:
          - os: ubuntu-latest
          - os: windows-latest
            slice: 1
    steps:
      - name: The suite
        if: >-
          runner.os == 'Linux' && !inputs.ref ||
          runner.os != 'Linux' && steps.reach.outputs.test != 'false'
        run: |
          bash --version
          python .claude/scripts/shard-harness-suite.py ${SLICE:+--slice "$SLICE"}
      - if: matrix.os != 'windows-latest' || matrix.slice == 1
        run: python -m unittest discover -s own -p 'test*.py'
"""

    def judged(self, job, path, flows=None):
        return unheld({job: [path]}, flows or [self.FLOW], [path])

    def test_a_suite_an_unconditional_line_runs_is_held(self):
        for job, path in (
            ("plain", "tools/test_a.py"),
            ("plain", ".github/a-gate/test_a.py"),
            ("plain", "last/test_one.py"),
            ("plain", "halves/test_c.py"),
            ("plain", "after/test_a.py"),
            ("legs (ubuntu-latest)", ".claude/scripts/test_a.py"),
            ("legs (ubuntu-latest)", "own/test_a.py")
        ):
            with self.subTest(path):
                self.assertEqual([], self.judged(job, path))

    def test_a_suite_no_line_is_sure_to_run_is_not(self):
        for job, path in (
            ("plain", "elsewhere/test_a.py"),
            ("plain", "tools/sub/test_a.py"),
            ("plain", "sometimes/test_a.py"),
            ("plain", "forgiven/test_a.py"),
            ("plain", "ignored/test_a.py"),
            ("plain", "inside/test_a.py"),
            ("plain", "last/test_two.py"),
            ("plain", "halves/test_a.py"),
            ("plain", "perhaps/test_a.py"),
            ("plain", "lucky/test_a.py"),
            ("legs (windows-latest)", ".claude/scripts/test_a.py"),
            ("legs (windows-latest)", "own/test_a.py")
        ):
            with self.subTest(path, job=job):
                self.assertEqual([f"{job}: no line of it runs {path}"], self.judged(job, path))

    def test_a_job_that_is_absent_or_twice_there_vouches_for_nothing(self):
        path = "tools/test_a.py"
        for job in ("gone", "legs", "legs (macos-latest)"):
            with self.subTest(job):
                self.assertEqual([f"{job}: 0 jobs have the name, not one"], self.judged(job, path))
        self.assertEqual(["plain: 2 jobs have the name, not one"], self.judged("plain", path, [self.FLOW] * 2))

    def test_a_script_is_read_up_to_a_line_that_moves_ends_or_forgives_it(self):
        for line in ("cd sub", "exit 0", "set +e", "set +o errexit"):
            with self.subTest(line):
                flow = ("jobs:\n  one:\n    steps:\n      - run: |\n          python -m unittest discover -s before\n"
                        f"          {line}\n          python -m unittest discover -s past\n")
                self.assertEqual([], self.judged("one", "before/test_a.py", ["on: push\n" + flow]))
                self.assertEqual(1, len(self.judged("one", "past/test_a.py", ["on: push\n" + flow])))

    def test_a_directory_set_for_every_script_vouches_for_nothing(self):
        path, job = "tools/test_a.py", "    steps:\n      - run: python -m unittest discover -s tools\n"
        moved = "defaults:\n  run:\n    shell: bash\n    working-directory: sub\n"
        nested = "".join(f"    {line}\n" for line in moved.splitlines())
        self.assertEqual([], self.judged("one", path, [f"on: push\n\njobs:\n  one:\n{job}"]))
        self.assertEqual(1, len(self.judged("one", path, [f"on: push\n{moved}\njobs:\n  one:\n{job}"])))
        self.assertEqual(1, len(self.judged("one", path, [f"on: push\n\njobs:\n  one:\n{nested}{job}"])))

    def test_a_glob_that_matches_no_suite_is_a_claim_left_behind(self):
        self.assertEqual(["plain: old/** matches no suite"], unheld({"plain": ["old/**"]}, [self.FLOW], ["tools/a.py"]))


if __name__ == "__main__":
    unittest.main()
