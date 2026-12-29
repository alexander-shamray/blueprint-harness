"""The payload's gate workflow: one job judging every gate but the duplication gate on every event and posting each
verdict on the head as a commit status named after the gate's check, with `statuses: write` its one write grant, and
the head's gate suites and the duplication gate in jobs of their own holding none. That nothing the pull request wrote
runs before every verdict is fixed, or in a job holding a write grant, is the commit gate's suite's case, which every
target runs."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / "payload" / ".github" / "workflows"


def workflow_files(directory: Path = WORKFLOWS) -> list[Path]:
    """Every workflow GitHub runs from a directory: it reads `.yaml` as it reads `.yml`."""
    return sorted(p for p in directory.iterdir() if p.is_file() and p.suffix in (".yml", ".yaml"))
GATES_YML = WORKFLOWS / "gates.yml"
# The check name each gate posts, its directory under .github/; each public target's checks in rulesets/main.json say
# which it requires, locality-gate only where there is a change contract, whose own the gate directory is.
CHECKS = {"closure-gate", "comment-gate", "commit-gate", "harness-drift", "list-shape-gate", "locality-gate"}
# Each check's key among the verdicts step's outputs, and the variable holding its line where the verdicts are fixed
# and where they are posted.
KEY_OF = {
    "closure-gate": "closure",
    "commit-gate": "commit",
    "harness-drift": "drift",
    "comment-gate": "comment",
    "list-shape-gate": "list_shape",
    "locality-gate": "locality",
}
LINE_OF = {
    "closure-gate": "CLOSURE_GATE",
    "commit-gate": "COMMIT_GATE",
    "harness-drift": "HARNESS_DRIFT",
    "comment-gate": "COMMENT_GATE",
    "list-shape-gate": "LIST_SHAPE_GATE",
    "locality-gate": "LOCALITY_GATE",
}
# What `pull_request` with no `types` starts on, GitHub's default.
DEFAULT_TYPES = ("opened", "synchronize", "reopened")


def pull_request_types(text: str) -> tuple[str, ...]:
    """The pull-request events a workflow starts on, or none; a spelling this reader cannot parse is refused."""
    # A comment at column 0 would end the block early, and the key may be quoted, as yamllint's truthy rule asks.
    code = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    found = re.search(r"(?ms)^([\"']?)on\1:(.*?)(?=^\S)", code + "\nend")
    if found is None:
        if "pull_request" in code:
            raise ValueError("a workflow naming pull_request with no `on:` block this reader finds")
        return ()
    triggers = found.group(2)
    if "pull_request" not in triggers:
        return ()
    if "pull_request_target" in triggers:
        raise ValueError("pull_request_target is not read here")
    types = re.search(r"(?m)^  pull_request:\n    types: \[([^\]]+)\]$", triggers)
    if types:
        return tuple(t.strip() for t in types.group(1).split(","))
    if "types" in triggers:
        raise ValueError("a pull_request types list this reader cannot parse")
    return DEFAULT_TYPES


def job_of(text: str, job: str) -> str:
    """One job's lines under `jobs:`, from its key to the next job's."""
    found = re.search(rf"(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [\w-]+:\n|^\S|\Z)", text.split("\njobs:\n", 1)[-1])
    if found is None:
        raise ValueError(f"no job {job}")
    return found.group(1)


def jobs_of(text: str) -> list[str]:
    return re.findall(r"(?m)^  ([\w-]+):$", text.split("\njobs:\n", 1)[1])


def steps_of(text: str, job: str = "gates") -> list[str]:
    """One job's steps, comments dropped."""
    code = "\n".join(line for line in job_of(text, job).splitlines() if not line.lstrip().startswith("#"))
    parts = code.split("\n    steps:\n") if not code.startswith("    steps:\n") else ["", code[len("    steps:\n"):]]
    if len(parts) != 2:
        raise ValueError(f"expected one steps list in {job}, found {len(parts) - 1}")
    return re.split(r"\n(?=      - )", parts[1])


def name_of(step: str) -> str:
    found = re.search(r"name: (.+)", step)
    return found.group(1) if found else step.splitlines()[0].strip()


def run_block(step: str) -> str:
    lines = step.split("\n")
    at = next(i for i, line in enumerate(lines) if line.strip() == "run: |")
    return "\n".join(line[10:] for line in lines[at + 1:]) + "\n"


def step_of(step_id: str, job: str = "gates") -> str:
    steps = steps_of(GATES_YML.read_text(encoding="utf-8"), job)
    return next(step for step in steps if re.search(rf"(?m)^        id: {step_id}$", step))


def step_script(step_id: str, job: str = "gates") -> str:
    return run_block(step_of(step_id, job))


def posted(text: str) -> dict[str, str]:
    """The checks the publish step posts: each gate's check name and the variable holding its line."""
    publish = next(step for step in steps_of(text) if re.search(r"(?m)^        id: publish$", step))
    return dict(re.findall(r"(?m)^gate=([a-z-]+) line=\$\{([A-Z_]+)-\} post$", run_block(publish)))


def pending(text: str) -> set[str]:
    """The checks the pending step marks."""
    step = next(step for step in steps_of(text) if re.search(r"(?m)^        id: pending$", step))
    found = re.search(r"(?m)^          GATES: (.+)$", step)
    return set(found.group(1).split()) if found else set()


def runs_on(expression: str, variables: dict[str, str]) -> object:
    """Where a `runs-on` sends its job, for the one form the workflows write: `fromJSON(vars.<name> || '<json>')`, with
    one variable or more, the first one set winning."""
    found = re.fullmatch(r"\$\{\{ fromJSON\(((?:vars\.\w+ \|\| )+)'([^']*)'\) \}\}", expression)
    if found is None:
        raise ValueError(f"a runs-on this reader cannot evaluate: {expression}")
    # An unset variable reads as the empty string, which `||` passes over, as GitHub's expressions do.
    named = re.findall(r"vars\.(\w+)", found.group(1))
    return json.loads(next((variables[name] for name in named if variables.get(name)), found.group(2)))


def overflowing(text: str) -> list[str]:
    """The jobs `CI_OVERFLOW_ON` moves, off a runner of the owner's and off `ubuntu-latest` alike."""
    own, over = {"CI_RUNS_ON": '["self-hosted","ci-runner"]'}, {"CI_OVERFLOW_ON": '"overflow"'}
    moved = []
    for job in jobs_of(text):
        line, = re.findall(r"(?m)^    runs-on: (.+)$", job_of(text, job))
        with_own, without = runs_on(line, {**own, **over}), runs_on(line, over)
        if (with_own, without) == ("overflow", "overflow"):
            moved.append(job)
        elif (with_own, without) != (runs_on(line, own), runs_on(line, {})):
            raise ValueError(f"{job} overflows only where CI_RUNS_ON is set, or only where it is not")
    return moved


def find_bash() -> str | None:
    # Git for Windows' bash first: a bare `bash` on a Windows PATH can be WSL's, which reads none of these paths.
    if sys.platform == "win32" and shutil.which("git"):
        top = Path(shutil.which("git")).resolve().parent.parent
        for candidate in (top / "bin" / "bash.exe", top.parent / "bin" / "bash.exe"):
            if candidate.is_file():
                return str(candidate)
    return shutil.which("bash")


def run_step(
    script: str,
    env: dict[str, str],
    cwd: Path | None = None,
    stubs: str | None = None
) -> tuple[int, str, str]:
    """A step's script under bash: its exit, its output and what it wrote to $GITHUB_OUTPUT. The programs in `stubs`
    stand in for the machine's."""
    if stubs is not None:
        # Set inside the script: Git for Windows' bash puts its own `/usr/bin`, a `sleep` and a `git` in it, ahead of
        # the PATH it is started with.
        script = 'PATH="$(cd "$STUBS" && pwd):$PATH"\n' + script
        env = {**env, "STUBS": Path(stubs).as_posix()}
    bash = find_bash()
    if bash is None:
        raise RuntimeError("bash is what the steps run under")  # not a skip: a skip passes unrun
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "output"
        output.write_text("", encoding="utf-8")
        env = {**os.environ, "GITHUB_OUTPUT": output.as_posix(), **env}
        done = subprocess.run([bash, "-c", script], capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd)
        return done.returncode, done.stdout + done.stderr, output.read_text(encoding="utf-8")


class TheJobs(unittest.TestCase):
    def test_the_workflow_list_takes_both_suffixes_github_runs(self) -> None:
        # The subject is the list both checks below walk: a `.yaml` workflow it missed would escape both.
        with tempfile.TemporaryDirectory() as directory:
            for name in ("a.yml", "b.yaml", "c.txt", "d.yml.orig"):
                (Path(directory) / name).write_text("", encoding="utf-8")
            (Path(directory) / "e.yml").mkdir()
            self.assertEqual(["a.yml", "b.yaml"], [p.name for p in workflow_files(Path(directory))])
        self.assertIn("gates.yml", [p.name for p in workflow_files()])

    def test_each_pull_request_event_starts_the_judging_the_suites_and_the_duplication_jobs(self) -> None:
        # GitHub bills each job rounded up to a whole minute, and the account's concurrency cap is the queue: a gate a
        # job each, or a job a check, was a billed minute, a runner slot and a queue wait each. The suites' job is the
        # one more, since any step of the judging job can read its token.
        started: dict[str, list[str]] = {}
        for path in workflow_files():
            text = path.read_text(encoding="utf-8")
            for event in pull_request_types(text):
                started.setdefault(event, []).extend(f"{path.name}:{job}" for job in jobs_of(text))
        # A closed pull request starts the cache cleanup alone, whose push job its `if` skips (test_cache_cleanup.py).
        self.assertEqual(
            ["cache-cleanup.yml:closed-pull-request", "cache-cleanup.yml:superseded"],
            started.pop("closed", None))
        self.assertEqual({"opened", "synchronize", "reopened", "edited", "labeled", "unlabeled"}, set(started))
        for event, jobs in started.items():
            with self.subTest(event=event):
                # The suites and the duplication gate's npm package are head code, so neither shares a job with the
                # grant that posts a verdict.
                self.assertEqual(["gates.yml:gates", "gates.yml:gate-suites", "gates.yml:duplication-gate"], jobs)

    def test_the_gates_judge_pull_requests_into_main_alone(self) -> None:
        # The judges are the base's and a status is the head's, so a branch nobody reviewed would judge for `main`.
        trigger = GATES_YML.read_text(encoding="utf-8").partition("\non:\n")[2].partition("\n\n")[0]
        self.assertRegex(trigger, r"\A  pull_request:\n    types: .*\n    branches: \[main\]\Z")

    def test_the_reader_takes_every_spelling_of_the_trigger(self) -> None:
        listed = "on:\n  pull_request:\n    types: [opened, edited]\njobs:\n"
        self.assertEqual(("opened", "edited"), pull_request_types(listed))
        for bare in (
            "on: [push, pull_request]\njobs:\n",
            "on: pull_request\njobs:\n",
            "on:\n  pull_request:\n    branches: [main]\njobs:\n",
            "on:\n  pull_request:\njobs:\n",
            '"on":\n  pull_request:\njobs:\n',
            "on:\n# a note\n  pull_request:\njobs:\n"
        ):
            with self.subTest(bare=bare):
                self.assertEqual(DEFAULT_TYPES, pull_request_types(bare))
        for unread in (
            "on:\n  pull_request:\n    types:\n      - opened\njobs:\n",
            "on:\n  pull_request_target:\njobs:\n",
            "true:\n  pull_request:\njobs:\n"
        ):
            with self.subTest(unread=unread), self.assertRaises(ValueError):
                pull_request_types(unread)
        self.assertEqual((), pull_request_types("on:\n  push:\njobs:\n"))

    def test_every_target_runs_the_python_version_gate_over_its_tree_and_the_harness_does_not(self) -> None:
        # No target would hold its files to `.harness/python-version` without the step, and the harness's rendered
        # root is a sync behind the payload, so there test_python_version.py judges.
        gate = ".github/python-version-gate/python_version_gate.py"
        steps = steps_of(GATES_YML.read_text(encoding="utf-8"), "gate-suites")
        step, = [step for step in steps if f"run: python {gate}" in step]
        condition = re.search(r"(?ms)^        if: >-\n(.*?)(?=^        \S)", step)
        self.assertIsNotNone(condition)
        self.assertEqual(
            "${{ !cancelled() && steps.setup.outcome == 'success' && hashFiles('payload/" + gate + "') == '' }}",
            " ".join(condition.group(1).split()))
        self.assertTrue((ROOT / "payload" / gate).is_file())

    def test_one_gate_failing_does_not_skip_the_next(self) -> None:
        # A step's default condition is success(), so one red gate would leave every later verdict unposted.
        steps = steps_of(GATES_YML.read_text(encoding="utf-8"))
        setup = next(i for i, step in enumerate(steps) if "id: setup" in step)
        for step in steps[setup + 1:]:
            with self.subTest(step=name_of(step)):
                self.assertRegex(step, r"(?m)^        if: (?:>-\n          )?\$\{\{ !cancelled\(\) ")

    def test_a_newer_event_cancels_the_run_it_supersedes_and_a_rerun_cancels_none(self) -> None:
        # Without a group a push leaves the run on the push before it going. A rerun shares no group with the newest
        # head's run, so rerunning a stale head cannot cancel it and leave its gates pending.
        text = GATES_YML.read_text(encoding="utf-8")
        block = re.search(r"(?ms)^concurrency:\n(.*?)(?=^\S)", text)
        self.assertIsNotNone(block)
        self.assertRegex(block.group(1), r"(?m)^  cancel-in-progress: true$")
        group = re.search(r"(?ms)^  group: >-\n(.*?)(?=^  \S)", block.group(1))
        self.assertIsNotNone(group)
        self.assertIn("github.ref", group.group(1))
        self.assertIn("github.run_attempt != '1' && format('-{0}', github.run_id) || ''", group.group(1))
        self.assertNotIn("concurrency:", job_of(text, "gates"))
        # A hung judge would otherwise hold every gate pending for the six-hour default.
        self.assertRegex(job_of(text, "gates"), r"(?m)^    timeout-minutes: \d+$")

    def test_the_checkout_leaves_no_token_for_head_code(self) -> None:
        checkouts = [step for step in steps_of(GATES_YML.read_text(encoding="utf-8")) if "actions/checkout" in step]
        self.assertEqual(1, len(checkouts))
        self.assertIn("persist-credentials: false", checkouts[0])

    def test_every_job_runs_on_ubuntu_latest_unless_the_repository_variable_names_a_runner(self) -> None:
        # A public target never sets `CI_RUNS_ON`, so each of its jobs reads as `runs-on: ubuntu-latest` did.
        text = GATES_YML.read_text(encoding="utf-8")
        self.assertEqual(["gates", "gate-suites", "duplication-gate"], jobs_of(text))
        for job in jobs_of(text):
            with self.subTest(job=job):
                lines = re.findall(r"(?m)^    runs-on: (.+)$", job_of(text, job))
                self.assertEqual(1, len(lines))
                self.assertEqual("ubuntu-latest", runs_on(lines[0], {}))
                self.assertEqual(
                    ["self-hosted", "ci-runner"],
                    runs_on(lines[0], {"CI_RUNS_ON": '["self-hosted","ci-runner"]'}))

    def test_only_the_named_jobs_overflow(self) -> None:
        # The suites' and the duplication gate's jobs install packages the owner's runner keeps in its caches.
        self.assertEqual(["gates"], overflowing(GATES_YML.read_text(encoding="utf-8")))

    def test_no_other_workflow_reads_the_overflow_variable(self) -> None:
        # The main-red retry can hold its runner for hours, which a private target would pay for on GitHub's.
        reading = [p.name for p in workflow_files() if "vars.CI_OVERFLOW_ON" in p.read_text(encoding="utf-8")]
        self.assertEqual(["cache-cleanup.yml", "gates.yml"], reading)

    def test_the_overflow_reader_tells_a_job_that_moves_from_one_that_stays(self) -> None:
        def job(names: str) -> str:
            return f"\njobs:\n  one:\n    runs-on: ${{{{ fromJSON({names} || '\"ubuntu-latest\"') }}}}\n"
        self.assertEqual(["one"], overflowing(job("vars.CI_OVERFLOW_ON || vars.CI_RUNS_ON")))
        self.assertEqual([], overflowing(job("vars.CI_RUNS_ON")))
        with self.assertRaises(ValueError):
            overflowing(job("vars.CI_RUNS_ON || vars.CI_OVERFLOW_ON"))

    def test_the_runner_reader_refuses_what_it_cannot_evaluate(self) -> None:
        # The last is a default GitHub's `fromJSON` fails on too: a bare label is not JSON.
        for expression in (
            "ubuntu-latest",
            "${{ vars.CI_RUNS_ON }}",
            "${{ fromJSON(vars.CI_RUNS_ON || 'ubuntu-latest') }}"
        ):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                runs_on(expression, {})


class TheChecks(unittest.TestCase):
    """Each gate's verdict is a commit status on the head named after its check, the name a ruleset requires."""

    def test_each_gate_is_posted_under_its_checks_name(self) -> None:
        # A check run a step POSTs is filed in whichever suite GitHub picks, and dropped when that suite's workflow
        # runs again on the head; a commit status is the head's, and the newest under a name is the one read.
        text = GATES_YML.read_text(encoding="utf-8")
        self.assertEqual(LINE_OF, posted(text))
        self.assertEqual(CHECKS, pending(text))
        self.assertNotIn("check-runs", text)
        for step in ("pending", "publish"):
            with self.subTest(step=step):
                self.assertIn('"repos/$REPO/statuses/$HEAD_SHA"', step_script(step))
                self.assertIn('context="$gate"', step_script(step))
                self.assertIn("HEAD_SHA: ${{ github.event.pull_request.head.sha }}", step_of(step))

    def test_every_gate_is_pending_before_anything_is_judged(self) -> None:
        # An earlier run's verdict on the same head, posted before the description changed, would otherwise stand
        # while this run judges it again, and a run that died before posting would leave it standing.
        # Next after the checkout, which runs nothing of the head, and on whatever the checkout concluded.
        steps = steps_of(GATES_YML.read_text(encoding="utf-8"))
        self.assertIn("actions/checkout", steps[1])
        self.assertRegex(steps[2], r"(?m)^        id: pending$")
        self.assertRegex(steps[2], r"(?m)^        if: \$\{\{ !cancelled\(\) \}\}$")

    def test_an_edited_run_posts_every_gate(self) -> None:
        # The job carries no condition an event can turn off, and no step reads the event's action or another job's
        # decision. The one gate that may judge nothing is the locality gate, on a base that carries none, read from
        # the base commit.
        text = GATES_YML.read_text(encoding="utf-8")
        self.assertIn("edited", pull_request_types(text))
        gates = job_of(text, "gates")
        self.assertEqual([], re.findall(r"(?m)^    (?:if|needs): (.*)$", gates.split("\n    steps:\n", 1)[0]))
        self.assertNotIn("github.event.action", text)
        self.assertNotIn("needs.", gates)
        conditions = re.findall(r"steps\.decide\.outputs\.(\w+)", gates)
        self.assertEqual({"locality"}, set(conditions))
        self.assertEqual(CHECKS, set(posted(text)))

    def test_each_line_the_publish_step_posts_is_one_the_verdicts_step_fixes(self) -> None:
        read = dict(re.findall(
            r"(?m)^          ([A-Z_]+): \$\{\{ steps\.verdicts\.outputs\.(\w+) \}\}$",
            step_of("publish")))
        self.assertEqual({LINE_OF[check]: KEY_OF[check] for check in CHECKS}, read)
        written = set(re.findall(r'(?m)^ +echo "(\w+)=\$', step_of("verdicts")))
        self.assertEqual(set(KEY_OF.values()), written)


WRITE = re.compile(r"([a-z-]+):\s*['\"]?write\b|\bwrite-all\b")


def permissions_of(lines: str, indent: int) -> str | None:
    """The `permissions:` block at one indentation, inline value and nested lines, comments dropped; None for none."""
    pad = " " * indent
    found = re.search(rf"(?m)^{pad}permissions:(.*)\n((?:{pad}  .*\n|\s*\n)*)", lines + "\n")
    if found is None:
        return None
    return "\n".join(line for line in (found.group(1) + "\n" + found.group(2)).splitlines()
                     if not line.lstrip().startswith("#"))


class TheGrants(unittest.TestCase):
    """The one write grant a pull request's code reaches is `statuses: write`, and only the steps that post or read hold
    it; the cache cleanup's `actions: write` runs nothing a pull request wrote (test_cache_cleanup.py)."""

    # The steps handed the token: the two that post a status and the two base judges that read the pull request.
    TOKEN_STEPS = ["pending", "closure", "locality", "publish"]

    def test_no_shipped_workflow_holds_another_write_grant(self) -> None:
        jobs = 0
        writes = []
        for path in workflow_files():
            text = path.read_text(encoding="utf-8")
            # With no block at either level a job holds the repository's default token, which may write.
            inherited = permissions_of(text, 0)
            for job in jobs_of(text):
                own = permissions_of(job_of(text, job), 4)
                jobs += 1
                writes += [f"{path.name}:{job}:{grant}" for grant in WRITE.findall(
                    own if own is not None else inherited if inherited is not None else "write-all")]
        # The setup site's deploy job publishes to Pages from `main`: it checks nothing out and runs only the Pages
        # action, on the artifact its build job made from what was merged. The link check files a dead link, on a
        # schedule from `main` alone, which no pull request starts (test_setup_docs.py, payload side). The red main's
        # retry runs `main`'s own script whatever run it heard, and hands it none of the event (test_main_red_retry.py).
        self.assertEqual(
            [
                "cache-cleanup.yml:closed-pull-request:actions",
                "cache-cleanup.yml:superseded:actions",
                "gates.yml:gates:statuses",
                "main-red-retry.yml:retry:actions",
                "main-red-retry.yml:retry:issues",
                "setup-links.yml:links:issues",
                "setup-site.yml:deploy:pages",
                "setup-site.yml:deploy:id-token"],
            writes)
        # A reader that found no job would pass the case above vacuously.
        self.assertEqual(10, jobs)

    def test_the_workflow_grants_nothing_a_job_could_inherit(self) -> None:
        self.assertEqual("{}", (permissions_of(GATES_YML.read_text(encoding="utf-8"), 0) or "").strip())

    def test_the_judging_job_reads_and_posts_statuses(self) -> None:
        text = GATES_YML.read_text(encoding="utf-8")
        self.assertEqual(
            [("contents", "read"), ("statuses", "write"), ("pull-requests", "read"), ("issues", "read")],
            re.findall(r"(?m)^\s+([a-z-]+): (\w+)$", permissions_of(job_of(text, "gates"), 4) or ""))

    def test_the_token_reaches_no_step_after_the_verdicts_are_posted(self) -> None:
        # The publish step is the judging job's last, and the head suites run in a job of their own, holding no write
        # grant and handed no token.
        text = GATES_YML.read_text(encoding="utf-8")
        steps = steps_of(text)
        ids = [(re.search(r"(?m)^        id: (\w+)$", step) or [None, name_of(step)])[1] for step in steps]
        holding = [ids[i] for i, step in enumerate(steps) if "github.token" in step]
        self.assertEqual(self.TOKEN_STEPS, holding)
        # Next after the verdicts: the order reader stops there, so a step between them would run unread, before
        # the token is handed out.
        self.assertEqual(ids.index("verdicts") + 1, ids.index("publish"))
        self.assertEqual("publish", ids[-1])
        suites = steps_of(text, "gate-suites")
        self.assertTrue(any("python -m unittest" in step for step in suites))
        self.assertEqual(
            [("contents", "read")],
            re.findall(r"(?m)^\s+([a-z-]+): (\w+)$", permissions_of(job_of(text, "gate-suites"), 4) or ""))
        for step in suites:
            with self.subTest(step=name_of(step)):
                self.assertNotIn("github.token", step)
                self.assertNotIn("secrets.", step)

    def test_the_job_that_reads_the_closing_references_may_read_issues(self) -> None:
        # Without the grant a private repository's token is handed an empty list and no error.
        text = GATES_YML.read_text(encoding="utf-8")
        readers = [job for job in jobs_of(text)
                   if any("closingIssuesReferences" in step for step in steps_of(text, job))]
        self.assertEqual(["gates"], readers)
        for job in readers:
            self.assertRegex(permissions_of(job_of(text, job), 4) or "", r"(?m)^\s+issues: read$")

    def test_the_reader_finds_a_grant(self) -> None:
        inherited = "permissions:\n  checks: write\njobs:\n  gate:\n    steps:\n      - uses: actions/checkout@v7\n"
        self.assertEqual(["checks"], WRITE.findall(permissions_of(inherited, 0) or ""))
        own = "    permissions:\n      # checks: write\n      contents: read\n    steps:\n"
        self.assertEqual([], WRITE.findall(permissions_of(own, 4) or ""))
        self.assertEqual(["checks"], WRITE.findall(permissions_of("    permissions: { checks: write }\n", 4) or ""))


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True)
    return done.stdout.strip()


class TheWholeCheckout(unittest.TestCase):
    """The step ahead of each checkout, run as written: a kept partial clone goes, and any other checkout stays."""

    GATE = ROOT / "payload" / ".github" / "comment-gate" / "comment_gate.py"

    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)
        self.origin = self.root / "origin"
        self.origin.mkdir()
        git(self.origin, "init", "-q", "-b", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("uploadpack.allowFilter", "true")):
            git(self.origin, "config", key, value)
        # The pull request and its base each change one file, so the merge holds a third version of it.
        lines = [f"line = {n}\n" for n in range(9)]
        self.commit([*lines])
        git(self.origin, "checkout", "-q", "-b", "topic")
        self.commit(["head = 0\n", *lines[1:]])
        git(self.origin, "checkout", "-q", "main")
        self.commit([*lines[:-1], "base = 8\n"])
        git(self.origin, "merge", "-q", "--no-edit", "topic")

    def commit(self, lines: list[str]) -> None:
        (self.origin / "both.py").write_text("".join(lines), encoding="utf-8", newline="\n")
        git(self.origin, "add", "both.py")
        git(self.origin, "commit", "-q", "-m", "a change")

    def kept(self, *options: str) -> Path:
        kept = self.root / "kept"
        git(self.root, "clone", "-q", *options, self.origin.as_uri(), str(kept))
        return kept

    def judge(self, checkout: Path) -> subprocess.CompletedProcess:
        # Out of reach, as GitHub is with no token, so a blob the checkout lacks is refused.
        git(checkout, "remote", "set-url", "origin", "./gone")
        return subprocess.run(
            [sys.executable, str(self.GATE), "--base", "HEAD^1", "--head", "HEAD^2"],
            cwd=checkout,
            capture_output=True,
            text=True,
            encoding="utf-8")

    def test_the_comment_gate_judges_where_a_kept_partial_checkout_lacked_a_blob(self) -> None:
        kept = self.kept("--filter=blob:none")
        refused = self.judge(kept)
        self.assertEqual(2, refused.returncode, "the premise")
        self.assertIn("promisor remote", refused.stdout)
        rc, out, _ = run_step(step_script("whole"), {}, cwd=kept)
        self.assertEqual(0, rc, out)
        self.assertIn("::notice::", out)
        self.assertFalse((kept / ".git").exists())
        # What the action does with a directory holding no `.git`.
        shutil.rmtree(kept)
        judged = self.judge(self.kept())
        self.assertEqual(0, judged.returncode, judged.stdout + judged.stderr)

    def test_a_whole_checkout_and_an_empty_directory_are_left_as_they_are(self) -> None:
        whole, empty = self.kept(), self.root / "empty"
        empty.mkdir()
        for name, cwd in (("whole", whole), ("empty", empty)):
            with self.subTest(name):
                rc, out, _ = run_step(step_script("whole"), {}, cwd=cwd)
                self.assertEqual((0, ""), (rc, out))
        self.assertTrue((whole / ".git").is_dir())

    def test_the_step_comes_first_in_every_job_that_checks_out(self) -> None:
        text = GATES_YML.read_text(encoding="utf-8")
        for job in jobs_of(text):
            with self.subTest(job=job):
                steps = steps_of(text, job)
                self.assertIn("actions/checkout@", steps[1])
                self.assertEqual(step_script("whole"), step_script("whole", job))
                self.assertRegex(steps[0], r"(?m)^        id: whole$")
                self.assertNotRegex(steps[0], r"(?m)^        if:")


class TheBase(unittest.TestCase):
    """The step naming the commit the judges come from, run as written against a real merge."""

    JOBS = ("gates", "duplication-gate")

    def base(self, job: str, merge: bool = True, stale: bool = False) -> tuple[int, str, str, dict[str, str]]:
        """The step's exit, output and `$GITHUB_OUTPUT`, and the commits: `forked`, where the branch left `main`,
        `main`, a commit on, and `head`. The checkout holds their merge, or the head alone; `stale` puts one more
        commit on the head after the merge."""
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)

            def commit(message: str) -> str:
                git(repo, "commit", "-q", "--allow-empty", "-m", message)
                return git(repo, "rev-parse", "HEAD")

            git(repo, "init", "-q", "-b", "main")
            git(repo, "config", "user.name", "t")
            git(repo, "config", "user.email", "t@example.com")
            at = {"forked": commit("fork")}
            at["main"] = commit("main moves")
            git(repo, "checkout", "-q", "-b", "topic", at["forked"])
            at["head"] = commit("the change")
            if merge:
                git(repo, "checkout", "-q", "--detach", "main")
                git(repo, "merge", "-q", "--no-ff", "-m", "merge", "topic")
            if stale:
                held = git(repo, "rev-parse", "HEAD")
                git(repo, "checkout", "-q", "topic")
                at["head"] = commit("a later push")
                git(repo, "checkout", "-q", "--detach", held)
            rc, out, output = run_step(step_script("base", job), {"HEAD_SHA": at["head"]}, cwd=repo)
        return rc, out, output, at

    def test_the_base_is_the_main_the_checkout_merged_and_not_the_fork_point(self) -> None:
        # The event's `base.sha` is as old as the last push, so its gate can read a config newer than itself.
        for job in self.JOBS:
            with self.subTest(job=job):
                rc, out, output, at = self.base(job)
                self.assertEqual(0, rc, out)
                self.assertNotEqual(at["forked"], at["main"])
                self.assertEqual(f"sha={at['main']}\n", output)

    def test_a_merge_of_another_head_names_no_base(self) -> None:
        for job in self.JOBS:
            with self.subTest(job=job):
                rc, out, output, at = self.base(job, stale=True)
                self.assertEqual(1, rc, out)
                self.assertIn(f"not the pull request's head {at['head']}", out)
                self.assertEqual("", output)

    def test_a_checkout_that_is_no_merge_names_no_base(self) -> None:
        for job in self.JOBS:
            with self.subTest(job=job):
                rc, out, output, _ = self.base(job, merge=False)
                self.assertNotEqual(0, rc, out)
                self.assertEqual("", output)

    def test_nothing_is_taken_from_a_base_that_was_not_named(self) -> None:
        # `git show ":<path>"`, what an empty SHA leaves, prints the index's copy: the head's own judge. Each step
        # that reads the base runs on the step's success, or on that of a step that does.
        text = GATES_YML.read_text(encoding="utf-8")
        self.assertNotIn("pull_request.base.sha", text)
        held = {"base"}
        for step in steps_of(text):
            found = re.search(r"(?m)^        id: (\w+)$", step)
            condition = re.search(r"(?m)^        if: ((?:.+)(?:\n          .+)*)", step)
            after = set(re.findall(r"steps\.(\w+)\.outcome == 'success'", condition.group(1))) if condition else set()
            if after & held and found:
                held.add(found.group(1))
            # `decide` reads no copy: with no SHA it warns and has the locality gate run, whose take is then skipped.
            if "steps.base.outputs.sha" in step and found.group(1) != "decide":
                with self.subTest(step=name_of(step)):
                    self.assertTrue(after & held, condition and condition.group(1))
        judges = {"closure_take", "dependabot", "commit", "drift_commit", "comment", "list_shape", "locality_take"}
        self.assertLessEqual(judges, held)
        for step in steps_of(text, "duplication-gate"):
            # No condition is success(), so a base not named ends the job's judging.
            if "steps.base.outputs.sha" in step:
                self.assertNotRegex(step, r"(?m)^        if:")

    def test_the_decision_with_no_base_runs_the_locality_gate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            git(repo, "init", "-q", "-b", "main")
            rc, out, output = run_step(step_script("decide"), {"BASE_SHA": "", "GATE": "x"}, cwd=repo)
        self.assertEqual((0, "locality=true\n"), (rc, output), out)


class TheDecision(unittest.TestCase):
    """The one decision the judging job takes, run as written against a real base commit."""

    def decide(self, files: dict[str, str] | None, base: str | None = None) -> tuple[dict[str, str], str]:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            git(repo, "init", "-q", "-b", "main")
            for name, content in (files or {}).items():
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text(content, encoding="utf-8")
            git(repo, "add", "-A")
            git(
                repo,
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.com",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "base")
            sha = base or git(repo, "rev-parse", "HEAD")
            rc, out, output = run_step(
                step_script("decide"),
                {"BASE_SHA": sha, "GATE": ".github/locality-gate/locality_gate.py"},
                cwd=repo)
        self.assertEqual(0, rc, out)
        return dict(line.split("=", 1) for line in output.splitlines()), out

    def test_a_base_carrying_the_gate_runs_it(self) -> None:
        decided, _ = self.decide({".github/locality-gate/locality_gate.py": "print()\n"})
        self.assertEqual({"locality": "true"}, decided)

    def test_a_base_with_no_locality_gate_judges_nothing(self) -> None:
        # A target with no change contract, this repository among them, has no class map to judge by; one that keeps
        # only the class map, as blueprint-frontend does for its local `pr-locality.sh`, has no gate script either.
        for files in (
            None,
            {".github/locality-gate/classes.yml": "classes: {}\n"},
            {".github/locality-gate/locality_gate.py/inner.py": "print()\n"}
        ):
            with self.subTest(files=files):
                decided, out = self.decide(files)
                self.assertEqual({"locality": "false"}, decided)
                self.assertIn("nothing to judge", out)

    def test_a_base_missing_from_the_checkout_runs_the_gate(self) -> None:
        # Skipped on an unreadable base is a silent pass; run, the gate fails where the base carries no script.
        decided, out = self.decide(None, base="b" * 40)
        self.assertEqual({"locality": "true"}, decided)
        self.assertIn("::warning::", out)

    def test_a_base_missing_from_the_checkout_fails_the_gates_that_bootstrap(self) -> None:
        # Their probe for the base's gate also fails on a missing base, which they would read as the bootstrap and
        # judge with the head's own copy under a notice; the drift gate already fails here.
        for step, gate in (
            ("commit_take", ".github/commit-gate/commit_gate.py"),
            ("comment", ".github/comment-gate/comment_gate.py"),
            ("list_shape", ".github/list-shape-gate/list_shape_gate.py"),
        ):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as directory:
                repo = Path(directory)
                git(repo, "init", "-q", "-b", "main")
                (repo / gate).parent.mkdir(parents=True)
                (repo / gate).write_text("print()\n", encoding="utf-8")
                rc, out, _ = run_step(
                    step_script(step),
                    {"BASE_SHA": "b" * 40, "HEAD_SHA": "c" * 40, "GATE": gate, "RUNNER_TEMP": directory},
                    cwd=repo)
                self.assertNotEqual(0, rc, out)
                self.assertIn("is not in the checkout", out)
                self.assertNotIn("introduces it", out)
                self.assertNotIn("bootstrap", out)

    def list_shape_over(self, held: str) -> tuple[int, str]:
        """The list-shape step's exit and output over a base holding that one file of the gate's directory."""
        gate = ".github/list-shape-gate/list_shape_gate.py"
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            git(repo, "init", "-q", "-b", "main")
            (repo / gate).parent.mkdir(parents=True)
            (repo / gate).with_name(held).write_text("{}\n", encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base")
            sha = git(repo, "rev-parse", "HEAD")
            (repo / gate).write_text("print('judged')\n", encoding="utf-8")
            rc, out, _ = run_step(
                step_script("list_shape"),
                {"BASE_SHA": sha, "HEAD_SHA": sha, "GATE": gate, "RUNNER_TEMP": directory},
                cwd=repo)
        return rc, out

    def test_a_base_holding_the_list_shape_config_alone_is_the_bootstrap(self) -> None:
        # A target may say its tree is clean before the sync that brings the gate, which would then be red on itself.
        rc, out = self.list_shape_over("config.json")
        self.assertEqual(0, rc, out)
        self.assertIn("(bootstrap)", out)
        self.assertIn("judged", out)

    def test_a_base_holding_part_of_the_list_shape_gate_is_refused(self) -> None:
        for held in ("README.md", "test_list_shape_gate.py"):
            with self.subTest(held=held):
                rc, out = self.list_shape_over(held)
                self.assertEqual(1, rc, out)
                self.assertIn("but no .github/list-shape-gate/list_shape_gate.py", out)

    def test_the_locality_gate_judges_only_on_the_decision(self) -> None:
        self.assertIn("steps.decide.outputs.locality == 'true'", step_of("locality_take"))
        self.assertIn("${{ steps.decide.outputs.locality }}", step_of("verdicts"))


class TheLocalityTake(unittest.TestCase):
    """The step copying the locality gate, its map and its policy out of the base commit, run as written."""

    GATE = ".github/locality-gate/"

    def take(self, files: dict[str, str]) -> tuple[int, str, dict[str, str]]:
        """The step's exit and output, and what it left in the gate's directory under RUNNER_TEMP."""
        with tempfile.TemporaryDirectory() as directory:
            repo, temp = Path(directory) / "repo", Path(directory) / "temp"
            repo.mkdir()
            temp.mkdir()
            git(repo, "init", "-q", "-b", "main")
            for name, content in files.items():
                (repo / self.GATE / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / self.GATE / name).write_text(content, encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base")
            rc, out, _ = run_step(
                step_script("locality_take"),
                {
                    "BASE_SHA": git(repo, "rev-parse", "HEAD"),
                    "GATE_DIR": self.GATE.rstrip("/"),
                    "RUNNER_TEMP": temp.as_posix()},
                cwd=repo)
            taken = {p.name: p.read_text(encoding="utf-8") for p in (temp / "locality-gate").glob("*")}
        return rc, out, taken

    def test_a_base_carrying_a_policy_hands_it_to_the_gate(self) -> None:
        rc, out, taken = self.take({
            "locality_gate.py": "# reads policy.yml\n",
            "classes.yml": "A:\n",
            "policy.yml": "admit_ade: false\n"})
        self.assertEqual(0, rc, out)
        self.assertEqual("admit_ade: false\n", taken.get("policy.yml"))

    def test_a_base_without_a_policy_passes_while_its_gate_reads_none(self) -> None:
        # Each target adds the file in its own pull request after the sync, so the base of that pull request has none.
        rc, out, taken = self.take({"locality_gate.py": "print()\n", "classes.yml": "A:\n"})
        self.assertEqual(0, rc, out)
        self.assertEqual({"locality_gate.py", "classes.yml"}, set(taken))

    def test_a_base_whose_gate_reads_a_policy_it_lacks_is_refused(self) -> None:
        # Run from RUNNER_TEMP, a gate reading policy.yml beside it would find nothing there and judge without it.
        rc, out, _ = self.take({"locality_gate.py": "POLICY = 'policy.yml'\n", "classes.yml": "A:\n"})
        self.assertEqual(1, rc, out)
        self.assertIn("reads policy.yml, which its base does not carry", out)


class TheDuplicationTake(unittest.TestCase):
    """The step copying the duplication gate and its jscpd pin out of the base commit, run as written."""

    GATE = ".github/duplication-gate/"
    FILES = ("duplication_gate.py", "package.json", "package-lock.json")

    def take(self, base: dict[str, str], head: dict[str, str]) -> tuple[int, str, dict[str, str]]:
        with tempfile.TemporaryDirectory() as directory:
            repo, temp = Path(directory) / "repo", Path(directory) / "temp"
            (repo / self.GATE).mkdir(parents=True)
            temp.mkdir()
            git(repo, "init", "-q", "-b", "main")
            for name, content in base.items():
                (repo / self.GATE / name).write_text(content, encoding="utf-8")
            git(repo, "add", "-A")
            git(
                repo,
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.com",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "base")
            for name, content in head.items():
                (repo / self.GATE / name).write_text(content, encoding="utf-8")
            rc, out, _ = run_step(
                step_script("duplication_take", "duplication-gate"),
                {
                    "BASE_SHA": git(repo, "rev-parse", "HEAD"),
                    "GATE_DIR": self.GATE.rstrip("/"),
                    "RUNNER_TEMP": temp.as_posix()},
                cwd=repo)
            taken = {p.name: p.read_text(encoding="utf-8") for p in (temp / "duplication-gate").glob("*")}
        return rc, out, taken

    def test_the_bases_gate_and_pin_judge_together(self) -> None:
        rc, out, taken = self.take({name: "base" for name in self.FILES}, {name: "head" for name in self.FILES})
        self.assertEqual(0, rc, out)
        self.assertEqual({name: "base" for name in self.FILES}, taken)

    def test_the_pull_request_introducing_the_gate_is_judged_by_its_own(self) -> None:
        rc, out, taken = self.take({}, {name: "head" for name in self.FILES})
        self.assertEqual(0, rc, out)
        self.assertEqual({name: "head" for name in self.FILES}, taken)
        self.assertIn("introduces it", out)

    def test_a_base_with_a_gate_and_no_pin_is_refused(self) -> None:
        rc, _, _ = self.take({"duplication_gate.py": "base"}, {name: "head" for name in self.FILES})
        self.assertNotEqual(0, rc)


class TheDuplicationJob(unittest.TestCase):
    def setUp(self) -> None:
        self.job = job_of(GATES_YML.read_text(encoding="utf-8"), "duplication-gate")

    def test_the_payload_ships_no_baseline(self) -> None:
        # The file is each target's own, so a payload copy would overwrite the target's at its next sync.
        self.assertFalse((ROOT / "payload" / ".github" / "duplication-gate" / "baseline.json").exists())

    def test_jscpd_is_installed_from_the_lock_file_with_no_install_script(self) -> None:
        self.assertIn("npm ci --ignore-scripts", self.job)
        self.assertNotRegex(self.job, r"\bnpx\b|npm (?:i|install)\b")

    def test_the_job_holds_one_read_grant_and_hands_out_no_token(self) -> None:
        # Any step of a job can read that job's token out of the runner, so jscpd, an npm package, shares no job with
        # the grant that posts the verdicts.
        self.assertEqual(
            [("contents", "read")],
            re.findall(r"(?m)^\s+([a-z-]+): (\w+)$", permissions_of(self.job, 4) or ""))
        self.assertIn("persist-credentials: false", self.job)
        self.assertNotIn("github.token", self.job)

    def test_the_gate_judges_with_no_module_of_the_checkouts(self) -> None:
        # Run without `-I`, a `json.py` the pull request adds at its root would be imported in place of the library's.
        runs = re.findall(r'python(.*?) "\$(?:gate|RUNNER_TEMP/duplication-gate)/duplication_gate\.py"', self.job)
        self.assertEqual([" -I", " -I"], runs)


class TheVerdicts(unittest.TestCase):
    """The step fixing each gate's line as its outputs, run as written."""

    def test_each_gates_line_is_written_as_it_was_handed(self) -> None:
        env = {name: f"true {name.lower()}" for name in LINE_OF.values()}
        rc, out, output = run_step(step_script("verdicts"), env)
        self.assertEqual(0, rc, out)
        fixed = {
            "closure": "true closure_gate",
            "commit": "true commit_gate",
            "drift": "true harness_drift",
            "comment": "true comment_gate",
            "list_shape": "true list_shape_gate",
            "locality": "true locality_gate",
        }
        self.assertEqual(fixed, dict(line.split("=", 1) for line in output.splitlines()))

    def test_every_gate_but_the_locality_gate_always_judges(self) -> None:
        verdicts = step_of("verdicts")
        for env in ("CLOSURE_GATE", "COMMIT_GATE", "HARNESS_DRIFT", "COMMENT_GATE", "LIST_SHAPE_GATE"):
            with self.subTest(gate=env):
                self.assertRegex(verdicts, rf"(?m)^          {env}: (?:>-\n            )?true ")

    def test_dependabots_own_pull_request_fixes_the_locality_gate_as_a_pass(self) -> None:
        # The env turns the skipped steps of a stand-down into successes, as the commit gate's.
        block = re.search(r"(?m)^          LOCALITY_GATE: >-\n((?:            .+\n)+)", step_of("verdicts"))
        self.assertIsNotNone(block)
        for step in ("locality_take", "locality"):
            with self.subTest(step=step):
                self.assertIn(f"own == 'true' && 'success' || steps.{step}.outcome", block.group(1))


# A `gh` that records each call and exits as STUB_EXIT says.
GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_CALLS"
exit "${STUB_EXIT:-0}"
"""
# The pause between a call's tries, which no case waits out.
SLEEP_STUB = "#!/usr/bin/env bash\n"
POST = re.compile(r"^api --method POST repos/o/r/statuses/(\w+) -f state=(\w+) -f context=([\w-]+) "
                  r"-f target_url=\S+ -f description=(.*)$")


def post_statuses(step_id: str, env: dict[str, str]) -> tuple[int, str, dict[str, tuple[str, str]]]:
    """A posting step's script, run as written beside a stub `gh`: its exit, its output, and each context posted with
    its state and description."""
    with tempfile.TemporaryDirectory() as directory:
        for name, text in (("gh", GH_STUB), ("sleep", SLEEP_STUB)):
            (Path(directory) / name).write_text(text, encoding="utf-8", newline="\n")
            (Path(directory) / name).chmod(0o755)
        calls = Path(directory) / "calls"
        calls.write_text("", encoding="utf-8")
        rc, out, _ = run_step(
            step_script(step_id),
            {
                "STUB_CALLS": calls.as_posix(),
                "REPO": "o/r",
                "HEAD_REPO": "o/r",
                "HEAD_SHA": "c" * 40,
                "RUN_URL": "https://example.invalid/run",
                **env},
            stubs=directory)
        lines = calls.read_text(encoding="utf-8").splitlines()
    statuses = {}
    for line in lines:
        found = POST.match(line)
        if found is None or found.group(1) != "c" * 40:
            raise AssertionError(f"an unexpected gh call: {line}")
        statuses[found.group(3)] = (found.group(2), found.group(4))
    return rc, out, statuses


CLOSURE_GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_CALLS"
case "$1 $2" in
  "pr view") cat "$STUB_PR" ;;
  "api graphql") [ -z "$STUB_FAIL" ] || exit 1; cat "$STUB_READ" ;;
  *) exit 9 ;;
esac
"""
# The gate itself is stood in for: what it is handed is the subject.
PYTHON_STUB = """#!/usr/bin/env bash
cat > "$STUB_JUDGED"
"""


class TheClosureInput(unittest.TestCase):
    """The closure step, run as written beside a stub `gh` and gate: each of this repository's closing issues is handed
    its title, which `closingIssuesReferences` lacks and a `main is red` issue's cause hangs on (the gate's README, *A
    red main's cause*); a gate handed no title asks for no cause, so the step is what keeps the rule alive."""

    LOCAL, SHOUTED, FOREIGN = (
        "https://github.com/O/R/issues/7",
        "https://github.com/o/r/issues/9",
        "https://github.com/o/other/issues/8")

    def judge(
        self,
        entries: list[dict],
        nodes: list[dict],
        more: bool = False,
        fail: bool = False
    ) -> tuple[int, str, list[str], dict | None]:
        read = {"data": {"resource": {"closingIssuesReferences": {"pageInfo": {"hasNextPage": more}, "nodes": nodes}}}}
        with tempfile.TemporaryDirectory() as directory:
            here = Path(directory)
            for name, text in (("gh", CLOSURE_GH_STUB), ("python", PYTHON_STUB), ("sleep", SLEEP_STUB)):
                (here / name).write_text(text, encoding="utf-8", newline="\n")
                (here / name).chmod(0o755)
            (here / "pr.json").write_text(
                json.dumps({"number": 5, "closingIssuesReferences": entries}),
                encoding="utf-8")
            (here / "read.json").write_text(json.dumps(read), encoding="utf-8")
            (here / "calls").write_text("", encoding="utf-8")
            rc, out, _ = run_step(
                step_script("closure"),
                {
                    "STUB_CALLS": (here / "calls").as_posix(),
                    "STUB_PR": (here / "pr.json").as_posix(),
                    "STUB_READ": (here / "read.json").as_posix(),
                    "STUB_JUDGED": (here / "judged").as_posix(),
                    "STUB_FAIL": "1" if fail else "",
                    "RUNNER_TEMP": directory,
                    "PR": "5",
                    "REPO": "O/R"},
                stubs=directory)
            calls = (here / "calls").read_text(encoding="utf-8").splitlines()
            judged = here / "judged"
            handed = json.loads(judged.read_text(encoding="utf-8")) if judged.is_file() and judged.stat().st_size \
                else None
        return rc, out, calls, handed

    def test_each_local_closing_issue_is_handed_its_title_and_a_foreign_one_is_not(self) -> None:
        entries = [
            {"number": 7, "url": self.LOCAL},
            {"number": 8, "url": self.FOREIGN},
            {"number": 9, "url": self.SHOUTED},
            {"number": 10}]
        nodes = [{"url": url, "title": f"title of {url}"} for url in (self.LOCAL, self.FOREIGN, self.SHOUTED)]
        rc, out, calls, handed = self.judge(entries, nodes)
        self.assertEqual(0, rc, out)
        self.assertEqual(
            [
                {**entries[0], "title": f"title of {self.LOCAL}"},
                entries[1],
                {**entries[2], "title": f"title of {self.SHOUTED}"},
                entries[3]],
            handed["closingIssuesReferences"])
        self.assertIn("url=https://github.com/O/R/pull/5", calls[1])

    def test_a_read_with_a_second_page_fails_the_step(self) -> None:
        rc, _, _, handed = self.judge([{"number": 7, "url": self.LOCAL}], [], more=True)
        self.assertNotEqual(0, rc)
        self.assertIsNone(handed)

    def test_a_read_that_fails_fails_the_step(self) -> None:
        rc, _, _, handed = self.judge([{"number": 7, "url": self.LOCAL}], [], fail=True)
        self.assertNotEqual(0, rc)
        self.assertIsNone(handed)


class ThePending(unittest.TestCase):
    """The step marking every gate pending, run as written."""

    def test_every_gate_is_marked_pending(self) -> None:
        rc, out, statuses = post_statuses("pending", {"GATES": " ".join(sorted(CHECKS))})
        self.assertEqual(0, rc, out)
        self.assertEqual(CHECKS, set(statuses))
        self.assertEqual({"pending"}, {state for state, _ in statuses.values()})

    def test_nothing_is_posted_on_a_forks_head(self) -> None:
        rc, out, statuses = post_statuses("pending", {"GATES": " ".join(sorted(CHECKS)), "HEAD_REPO": "someone/r"})
        self.assertEqual(0, rc, out)
        self.assertEqual({}, statuses)


class ThePublish(unittest.TestCase):
    """The step posting each gate's verdict, run as written, for the status it gives each gate's check."""

    def publish(self, lines: dict[str, str], **env: str) -> tuple[int, str, dict[str, tuple[str, str]]]:
        every = {line: "true success" for line in LINE_OF.values()}
        return post_statuses("publish", {**every, **lines, **env})

    def test_a_gate_whose_every_step_passed_passes(self) -> None:
        for line in ("true success", "true success success success"):
            with self.subTest(line=line):
                rc, out, statuses = self.publish({"HARNESS_DRIFT": line})
                self.assertEqual(0, rc, out)
                self.assertEqual(CHECKS, set(statuses))
                self.assertEqual("success", statuses["harness-drift"][0])
                self.assertIn("harness-drift: success", out)

    def test_any_step_that_did_not_pass_fails_the_gate(self) -> None:
        for line in ("true success failure skipped", "true skipped", "true cancelled success"):
            with self.subTest(line=line):
                rc, out, statuses = self.publish({"HARNESS_DRIFT": line})
                self.assertEqual(0, rc, out)
                self.assertEqual("failure", statuses["harness-drift"][0])
                self.assertIn("::error::harness-drift:", out)
                # One red gate leaves the others' verdicts as they were.
                self.assertEqual("success", statuses["closure-gate"][0])

    def test_a_gate_with_no_verdict_fails(self) -> None:
        # A line with no decision, or a decision with no outcome, is no verdict, and a gate with none is no pass.
        for line in ("", " ", "true", "maybe success"):
            with self.subTest(line=line):
                rc, out, statuses = self.publish({"CLOSURE_GATE": line})
                self.assertEqual(0, rc, out)
                self.assertEqual("error", statuses["closure-gate"][0])
        rc, out, statuses = post_statuses("publish", {})
        self.assertEqual(0, rc, out)
        self.assertEqual({"error"}, {state for state, _ in statuses.values()})
        self.assertEqual(CHECKS, set(statuses))

    def test_a_gate_the_base_does_not_carry_passes_with_nothing_judged(self) -> None:
        rc, out, statuses = self.publish({"LOCALITY_GATE": "false"})
        self.assertEqual(0, rc, out)
        self.assertEqual("success", statuses["locality-gate"][0])
        self.assertIn("nothing to judge", statuses["locality-gate"][1])

    def test_a_forks_pull_request_posts_nothing_and_fails(self) -> None:
        # Its read-only token could post nothing anyway; the barrier is kept by name, and every gate stays missing.
        rc, out, statuses = self.publish({}, HEAD_REPO="someone/r")
        self.assertEqual(1, rc, out)
        self.assertIn("a fork", out)
        self.assertEqual({}, statuses)

    def test_a_verdict_that_was_not_posted_fails_the_step(self) -> None:
        # Its gate stays pending, which holds the merge; the step says so rather than passing.
        rc, out, _ = self.publish({}, STUB_EXIT="1")
        self.assertEqual(1, rc, out)
        self.assertIn("stays pending", out)


# A call to GitHub in a step's script, and the one shape each is made in: up to four tries, then the branch that fails.
CALL = re.compile(r"""(?<![\w./$"-])(?:gh\b|git (?:-C \S+ )?(?:fetch|clone|pull|ls-remote)\b)""")
TRIED_AGAIN = re.compile(
    r'^( *)got=no\n\1for pause in 0 5 10 20; do\n\1  if \[ "\$got" = no \]; then\n\1    sleep "\$pause"\n'
    r'\1    if (.*?); then got=yes; fi\n\1  fi\n\1done\n\1if \[ "\$got" = no \]; then\n',
    re.M | re.S)
# Every call the workflow makes: its step, how it opens there, and what tells it apart among the calls the step makes.
CALLS = [
    ("pending", "timeout -v 30 gh api --method POST ", "context=commit-gate"),
    ("closure", "pr=$(timeout -v 30 gh pr view ", "gh pr view"),
    ("closure", "read=$(timeout -v 30 gh api graphql ", "gh api graphql"),
    ("drift_fetch", 'timeout -v 60 git -C "$hist" fetch ', "--filter=blob:none"),
    ("drift_fetch", 'timeout -v 60 git -C "$dest" fetch ', "--depth 1"),
    ("locality", "pr_json=$(timeout -v 30 gh pr view ", "gh pr view"),
    ("locality", 'files=$(timeout -v 30 gh api "repos/$REPO/pulls/$PR/files" ', "pulls/5/files"),
    ("publish", "timeout -v 30 gh api --method POST ", "context=commit-gate")]


def calls_of(script: str) -> tuple[list[str], int]:
    """The calls to GitHub a script makes in the retry's shape, one to a loop, and how many it makes outside it."""
    tried = [found.group(2) for found in TRIED_AGAIN.finditer(script)]
    alone = [call for call in tried if len(CALL.findall(call)) == 1 and "python" not in call]
    return alone, len(CALL.findall(script)) - len(alone)


# `gh` and `git` alike: each call recorded, the one STUB_MATCH names failing its first STUB_FAILS times after a part of
# an answer, as a paginated read cut short leaves one.
LOSSY_STUB = """#!/usr/bin/env bash
line="${0##*/} $*"
line=${line//$'\\n'/ }
printf '%s\\n' "$line" >> "$STUB_DIR/calls"
if [[ "$line" == *"$STUB_MATCH"* ]]; then
  echo x >> "$STUB_DIR/tries"
  if [ "$(wc -l < "$STUB_DIR/tries")" -le "$STUB_FAILS" ]; then echo '{"filename":"cut"}'; exit 1; fi
fi
case "$line" in
  "gh pr view"*) echo '{"number":5,"closingIssuesReferences":[]}' ;;
  "gh api graphql"*)
    echo '{"data":{"resource":{"closingIssuesReferences":{"pageInfo":{"hasNextPage":false},"nodes":[]}}}}' ;;
  "gh api repos/o/r/pulls/"*) echo '{"filename":"a"}' ;;
esac
"""
RECORDING_SLEEP_STUB = """#!/usr/bin/env bash
echo "$1" >> "$STUB_DIR/pauses"
"""
# The drift step's manifest read, or a judge, whose input is kept and whose verdict STUB_VERDICT gives.
JUDGE_STUB = """#!/usr/bin/env bash
if [ "$1" = -I ]; then printf '%040d\\n' 0; exit 0; fi
cat >> "$STUB_DIR/judged"
echo x >> "$STUB_DIR/judgements"
exit "$STUB_VERDICT"
"""


class EveryCallIsTriedAgain(unittest.TestCase):
    """One lost connection must not turn a required gate red or leave it pending, so each call to GitHub is made up to
    four times; a call that never succeeds still fails its step, and a judge's verdict is never asked for twice."""

    def run_lossy(self, step: str, match: str, fails: int, verdict: int = 0) -> tuple[int, str, dict[str, list[str]]]:
        """A step run as written with one call failing: its exit, its output, and the lines each stub recorded."""
        with tempfile.TemporaryDirectory() as directory:
            here = Path(directory)
            for name, text in (
                ("gh", LOSSY_STUB),
                ("git", LOSSY_STUB),
                ("sleep", RECORDING_SLEEP_STUB),
                ("python", JUDGE_STUB)
            ):
                (here / name).write_text(text, encoding="utf-8", newline="\n")
                (here / name).chmod(0o755)
            (here / ".harness").mkdir()
            (here / ".harness" / "manifest.json").write_text("{}", encoding="utf-8")
            rc, out, _ = run_step(
                step_script(step),
                {
                    "STUB_DIR": here.as_posix(),
                    "STUB_MATCH": match,
                    "STUB_FAILS": str(fails),
                    "STUB_VERDICT": str(verdict),
                    "RUNNER_TEMP": here.as_posix(),
                    "PR": "5",
                    "REPO": "o/r",
                    "HEAD_REPO": "o/r",
                    "HEAD_SHA": "c" * 40,
                    "BASE_SHA": "b" * 40,
                    "RUN_URL": "https://example.invalid/run",
                    "HARNESS_REPO": "https://example.invalid/harness",
                    "GATES": " ".join(sorted(CHECKS)),
                    **{line: "true success" for line in LINE_OF.values()}},
                cwd=here,
                stubs=directory)
            recorded = {name: (here / name).read_text(encoding="utf-8").splitlines() if (here / name).is_file() else []
                        for name in ("calls", "tries", "pauses", "judged", "judgements")}
        return rc, out, recorded

    def test_each_call_the_workflow_makes_is_named_here_and_tried_again(self) -> None:
        text = GATES_YML.read_text(encoding="utf-8")
        found = []
        for job in jobs_of(text):
            for step in steps_of(text, job):
                if "        run: |\n" not in step:
                    # A one-line script has no room for the loop, so a call in one is refused where it stands.
                    self.assertNotRegex("\n".join(re.findall(r"(?m)^ +(?:- )?run: (.*)$", step)), CALL)
                    continue
                calls, bare = calls_of(run_block(step))
                with self.subTest(step=name_of(step)):
                    self.assertEqual(0, bare, "a call to GitHub outside the retry loop")
                found += [(re.search(r"(?m)^        id: (\w+)$", step)[1], call) for call in calls]
        self.assertEqual([step for step, _, _ in CALLS], [step for step, _ in found])
        for (step, opening, _), (_, call) in zip(CALLS, found):
            with self.subTest(step=step, call=opening):
                self.assertTrue(call.startswith(opening), call)

    def test_the_scan_sees_a_call_outside_the_loop(self) -> None:
        # The positive control: a scan that matched nothing would pass a bare call.
        loop = ('got=no\nfor pause in 0 5 10 20; do\n  if [ "$got" = no ]; then\n    sleep "$pause"\n'
                '    if %s; then got=yes; fi\n  fi\ndone\nif [ "$got" = no ]; then\n  exit 1\nfi\n')
        self.assertEqual((["x=$(gh api a)"], 0), calls_of(loop % "x=$(gh api a)"))
        for bare in (
            "x=$(gh api a)\n",
            "gh pr view 5 | jq .\n",
            "if ! gh api a; then exit 1; fi\n",
            'git -C "$dest" fetch -q -- origin main\n',
            "git fetch -q origin main\n",
            # A loop whose last failure nothing reads would pass a read that never succeeded.
            (loop % "x=$(gh api a)").split("if [ \"$got\" = no ]; then\n  exit")[0]
        ):
            with self.subTest(bare=bare):
                self.assertEqual(([], 1), calls_of(bare))
        # A judge in the loop would be asked again after its red, and two calls in one share their tries.
        self.assertEqual(([], 1), calls_of(loop % "gh api a | python judge.py"))
        self.assertEqual(([], 2), calls_of(loop % "x=$(gh api a) && y=$(gh api b)"))

    def test_a_call_that_fails_three_times_passes_on_its_fourth(self) -> None:
        for step, opening, match in CALLS:
            with self.subTest(step=step, call=opening):
                rc, out, recorded = self.run_lossy(step, match, fails=3)
                self.assertEqual(0, rc, out)
                self.assertEqual(4, len(recorded["tries"]))
                self.assertEqual(["5", "10", "20"], [pause for pause in recorded["pauses"] if pause != "0"])
                if step in ("closure", "locality"):
                    # What a failed try printed never reaches the judge.
                    handed = json.loads("\n".join(recorded["judged"]))
                    self.assertEqual(5, handed["number"])
                    self.assertEqual([{"filename": "a"}] if step == "locality" else None, handed.get("files"))

    def test_a_call_that_never_succeeds_fails_its_step_and_judges_nothing(self) -> None:
        for step, opening, match in CALLS:
            with self.subTest(step=step, call=opening):
                rc, out, recorded = self.run_lossy(step, match, fails=99)
                self.assertEqual(1, rc, out)
                self.assertIn("::error::", out)
                self.assertEqual(4, len(recorded["tries"]))
                self.assertEqual([], recorded["judgements"])
                if step == "publish":
                    # The verdicts after the lost one are still posted.
                    self.assertTrue(any("context=locality-gate" in call for call in recorded["calls"]))

    def test_a_gate_that_judged_red_is_not_tried_again(self) -> None:
        for step in ("closure", "locality"):
            with self.subTest(step=step):
                rc, out, recorded = self.run_lossy(step, "no such call", fails=0, verdict=1)
                self.assertEqual(1, rc, out)
                self.assertEqual(1, len(recorded["judgements"]))
                self.assertEqual({"0"}, set(recorded["pauses"]))


class TheDriftFetch(unittest.TestCase):
    """The drift gate's two steps ahead of its judge, run as written over a harness repository on disk: the fetch is red
    for a fetch that failed alone, since a target may name it under `runner_steps`, and the manifest's commit is refused
    by the step after it."""

    @classmethod
    def setUpClass(cls) -> None:
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.harness = Path(directory.name) / "harness"
        cls.harness.mkdir()
        cls.git(cls.harness, "init", "-q", "-b", "main")
        for allowed in ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant"):
            cls.git(cls.harness, "config", allowed, "true")
        cls.old, cls.new = (cls.commit(cls.harness, "payload/a.txt", text) for text in ("old", "new"))
        cls.git(cls.harness, "checkout", "-q", "-b", "fork")
        cls.fork = cls.commit(cls.harness, "payload/a.txt", "doctored")
        cls.git(cls.harness, "checkout", "-q", "main")

    @staticmethod
    def git(cwd: Path, *argv: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *argv],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8").stdout.strip()

    @classmethod
    def commit(cls, repo: Path, name: str, text: str) -> str:
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8", newline="\n")
        cls.git(repo, "add", ".")
        cls.git(repo, "commit", "-qm", "x")
        return cls.git(repo, "rev-parse", "HEAD")

    def outcomes(self, head: str, base: str, reached: bool = True) -> tuple[list[int], str, str | None]:
        """Each step's exit, up to the first that failed, what they said, and the payload left for the judge."""
        with tempfile.TemporaryDirectory() as directory:
            here = Path(directory)
            target, temp = here / "target", here / "temp"
            for made in (target, temp, here / "stubs"):
                made.mkdir()
            for name, text in (
                ("sleep", SLEEP_STUB),
                ("python", f'#!/usr/bin/env bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n')
            ):
                (here / "stubs" / name).write_text(text, encoding="utf-8", newline="\n")
                (here / "stubs" / name).chmod(0o755)
            self.git(target, "init", "-q")
            base_sha = self.commit(target, ".harness/manifest.json", base)
            (target / ".harness" / "manifest.json").write_text(head, encoding="utf-8")
            env = {
                "RUNNER_TEMP": temp.as_posix(),
                "BASE_SHA": base_sha,
                "HARNESS_REPO": (self.harness if reached else here / "none").as_uri()}
            codes, said = [], ""
            for step in ("drift_fetch", "drift_commit"):
                rc, out, _ = run_step(step_script(step), env, cwd=target, stubs=str(here / "stubs"))
                codes.append(rc)
                said += out
                if rc:
                    break
            payload = temp / "harness-payload" / "payload" / "a.txt"
            return codes, said, payload.read_text(encoding="utf-8") if payload.is_file() else None

    @staticmethod
    def manifest(commit: str) -> str:
        return json.dumps({"harness_commit": commit})

    def test_a_commit_on_main_leaves_its_own_payload_for_the_judge(self) -> None:
        # The older commit is not main's tip, so a step that took the tip would leave another payload.
        for commit, text in ((self.old, "old"), (self.new, "new")):
            with self.subTest(payload=text):
                self.assertEqual(([0, 0], text), self.outcomes(self.manifest(commit), self.manifest(self.old))[::2])

    def test_a_refused_manifest_is_red_at_the_check_and_never_at_the_fetch(self) -> None:
        old = self.manifest(self.old)
        for name, (head, base, reason) in {
                "no JSON": ("{", old, ""),
                "no commit": ("{}", old, ""),
                "not a commit": (self.manifest("main"), old, "is not 40 lowercase hex"),
                "a commit nobody has": (self.manifest("e" * 40), old, "is not on the harness repository's main"),
                "a fork's commit": (self.manifest(self.fork), old, "is not on the harness repository's main"),
                "older than the base's": (old, self.manifest(self.new), "a sync only moves forward"),
                "a base with no commit": (old, self.manifest("x"), "in the base manifest is not 40")}.items():
            with self.subTest(name):
                codes, said, payload = self.outcomes(head, base)
                self.assertEqual(2, len(codes), said)
                self.assertEqual(0, codes[0], said)
                self.assertNotEqual(0, codes[1], said)
                self.assertIn(reason, said)
                self.assertIsNone(payload)

    def test_a_fetch_that_fails_is_red_at_the_fetch_and_leaves_no_payload(self) -> None:
        codes, said, payload = self.outcomes(self.manifest(self.new), self.manifest(self.old), reached=False)
        self.assertEqual(([1], None), (codes, payload), said)
        self.assertIn("main was not fetched", said)

    def test_each_ancestry_read_has_a_bound(self) -> None:
        # Git asks the remote itself for a commit a blobless clone lacks, so one nobody has could hang the step.
        for step, reads in (("drift_fetch", 1), ("drift_commit", 2)):
            with self.subTest(step=step):
                script = step_script(step)
                self.assertEqual(reads, script.count(" merge-base "))
                self.assertEqual(reads, script.count('timeout -v 60 git -C "$hist" merge-base '))

    def test_each_step_runs_only_on_the_last_ones_success_and_the_verdict_reads_all_four(self) -> None:
        steps = ("drift_take", "drift_fetch", "drift_commit", "drift")
        for before, step in zip(steps, steps[1:]):
            with self.subTest(step=step):
                self.assertIn(
                    f"        if: ${{{{ !cancelled() && steps.{before}.outcome == 'success' }}}}\n",
                    step_of(step))
        line = re.search(r"(?m)^          HARNESS_DRIFT: >-\n((?:            .+\n)+)", step_of("verdicts")).group(1)
        self.assertEqual(
            "true " + " ".join(f"${{{{ steps.{step}.outcome }}}}" for step in steps),
            " ".join(line.split()))


# A `gh … list` bounded by `--limit N`, and the check that a page of N rows, which may be a cut prefix, is seen.
BOUNDED_LISTING = re.compile(r"\bgh (?:cache|issue|label|pr|run) list\b.*--limit (\d+)")


def uncut(text):
    """Each bounded listing in a workflow's text with no `-lt N` check of its own limit within the next three lines."""
    lines = text.splitlines()
    missing = []
    for number, line in enumerate(lines):
        found = BOUNDED_LISTING.search(line)
        if found and not any(f"-lt {found.group(1)}" in later for later in lines[number:number + 4]):
            missing.append(line.strip())
    return missing


class EveryBoundedListingRefusesAFullPage(unittest.TestCase):
    """A listing as long as its limit may be cut, so each workflow listing checks for it."""

    def workflows(self):
        return sorted([*(ROOT / ".github" / "workflows").glob("*.yml"), *WORKFLOWS.glob("*.yml")])

    def test_every_workflow_listing_checks_for_a_cut(self):
        listings = 0
        for path in self.workflows():
            text = path.read_text(encoding="utf-8")
            listings += len(BOUNDED_LISTING.findall(text))
            with self.subTest(workflow=path.relative_to(ROOT).as_posix()):
                self.assertEqual([], uncut(text))
        self.assertGreater(listings, 3, "the scan stopped finding the workflows' listings")

    def test_the_scan_sees_an_unchecked_listing(self):
        # The positive control: a scan that matched nothing would pass every workflow.
        self.assertEqual(
            ["x=$(gh issue list --label flaky --limit 100 --json number)"],
            uncut("x=$(gh issue list --label flaky --limit 100 --json number)\nnext\n"))
        self.assertEqual(
            [],
            uncut('l=$(gh label list --limit 1000 --json name)\n[ "$(jq length <<<"$l")" -lt 1000 ]\n'))
        self.assertEqual(
            ["gh label list --limit 1000 --json name |"],
            uncut('gh label list --limit 1000 --json name |\n  [ "$n" -lt 100 ]\n'))
        self.assertEqual(
            ["c=$(gh cache list --ref refs/heads/main --limit 1000 --json id)"],
            uncut("c=$(gh cache list --ref refs/heads/main --limit 1000 --json id)\nnext\n"))


if __name__ == "__main__":
    unittest.main()
