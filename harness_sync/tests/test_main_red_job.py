"""The harness's own `main-red` job, read as `ci.yml` writes it and fed to the helper that reads what it files."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
HELPER = ROOT / "payload" / ".claude" / "scripts" / "main-red-open.sh"
OWNED = ROOT / "payload" / ".claude" / "scripts" / "gh-issue-owned.sh"
# The author `gh` lists for an issue a workflow filed, and those no filer may take an issue from.
BOT = {"login": "app/github-actions", "is_bot": True}
STRANGERS = (
    {"login": "mallory", "is_bot": False},
    {"login": "app/github-actions", "is_bot": False},
    {"login": "app/other", "is_bot": True})


def strangers_issues(title: str) -> list[dict[str, object]]:
    """An open issue of that title by each author no reader counts."""
    return [{"number": 70 + n, "title": title, "author": author} for n, author in enumerate(STRANGERS)]


def _jobs(workflow: Path = CI) -> dict[str, str]:
    """Each job's text by id, with its comment lines left out and the steps an alias repeats written out."""
    text = workflow.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    parts = re.split(r"^  ([\w-]+):$", code, flags=re.MULTILINE)
    jobs = dict(zip(parts[1::2], parts[2::2]))
    steps = {name: "    steps:\n" + lines for text in jobs.values()
             for name, lines in re.findall(r"^    steps: &([\w-]+)\n((?:      .*\n|\n)*)", text + "\n", re.MULTILINE)}
    repeat = re.compile(r"^    steps: \*([\w-]+)$", re.MULTILINE)
    return {ident: repeat.sub(lambda alias: steps[alias[1]].rstrip("\n"), text) for ident, text in jobs.items()}


class TheJobHearsEveryOtherJob(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = _jobs()
        self.job = self.jobs["main-red"]

    def test_needs_names_every_other_job(self) -> None:
        # A job added to ci.yml and left out of this list could go red on `main` with nobody told.
        needs = re.search(r"^    needs:\n((?:      - .+\n)+)", self.job, re.MULTILINE)
        self.assertIsNotNone(needs, "main-red spells no needs, one a line")
        self.assertEqual(sorted(set(self.jobs) - {"main-red"}), sorted(re.findall(r"- (.+)", needs.group(1))))

    def test_a_cancelled_need_files_as_a_failed_one_does(self) -> None:
        # GitHub reports a job past its timeout, or that no runner picked up, as `cancelled`, and `failure()` is false
        # for that, so the condition must read the needs' results and start past one that did not succeed.
        condition = " ".join(re.search(r"^    if: >-\n((?:      .+\n)+)", self.job, re.MULTILINE).group(1).split())
        self.assertIn("always()", condition)
        self.assertIn("github.event_name == 'push'", condition)
        self.assertIn("contains(needs.*.result, 'failure')", condition)
        self.assertIn("contains(needs.*.result, 'cancelled')", condition)
        self.assertNotIn("failure()", condition)

    def test_every_job_in_every_workflow_is_bounded(self) -> None:
        # An unbounded job runs to GitHub's 360-minute default: a hung suite holds a required check that long, and
        # main-red, which waits on its needs, files nothing until it ends. Read from the directory, so a job or a
        # workflow added later is held too.
        workflows = sorted(p for p in (ROOT / ".github" / "workflows").iterdir() if p.suffix in {".yml", ".yaml"})
        self.assertIn(CI, workflows)
        for workflow in workflows:
            # `_jobs` splits on a bare `  <id>:` header; one spelled otherwise would fold into the job above and borrow
            # its bound, so every two-space key under `jobs:` must be a job it found.
            body = workflow.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
            keys = re.findall(r"(?m)^  ([^\s#][^:]*):", body)
            self.assertEqual(sorted(keys), sorted(_jobs(workflow)), workflow.name)
            for job, text in _jobs(workflow).items():
                with self.subTest(workflow=workflow.name, job=job):
                    # A job that calls a workflow takes no bound of its own; the called file's jobs carry theirs and
                    # are held here as this directory's.
                    called = re.search(r"(?m)^    uses: \./\.github/workflows/(\S+)$", text)
                    if called:
                        self.assertIn(ROOT / ".github" / "workflows" / called.group(1), workflows)
                        continue
                    self.assertRegex(text, r"(?m)^    timeout-minutes: [1-9]\d*$")

    def test_main_runs_cancel_nothing_so_cancelled_is_never_a_superseded_push(self) -> None:
        # What lets `cancelled` read as red: a run on `main` has a group of its own and no newer run replaces it.
        code = "\n".join(line for line in CI.read_text(encoding="utf-8").splitlines()
                         if not line.lstrip().startswith("#"))
        self.assertIn("github.ref == 'refs/heads/main' && github.sha", code)
        # A guard's call is the one run on `main` that cancels, and it is grouped by its merge ref, never a push.
        self.assertIn("cancel-in-progress: ${{ inputs.ref && true || github.ref != 'refs/heads/main' }}", code)


RERUN = ROOT / ".github" / "workflows" / "main-red-rerun.yml"


def _code(workflow: Path) -> str:
    """The workflow's text with its comment lines left out, so a comment cannot stand in for a key."""
    return "\n".join(line for line in workflow.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("#"))


def _condition(job: str) -> str:
    """A job's `if:`, folded to one line, whether written as a block or on the key's own line."""
    block = re.search(r"^    if: >-\n((?:      .+\n)+)", job, re.MULTILINE)
    return " ".join((block.group(1) if block else re.search(r"^    if: (.+)$", job, re.MULTILINE).group(1)).split())


def _grants(job: str) -> list[str]:
    return re.search(r"^    permissions:\n((?:      .+\n)+)", job, re.MULTILINE).group(1).split()


def _group(job: str) -> str | None:
    found = re.search(r"^    concurrency:\n      group: (.+)$", job, re.MULTILINE)
    return found.group(1) if found else None


def _script(job: str) -> str:
    """The job's one `run: |` block, dedented as the runner hands it to bash."""
    # `_jobs` drops the newline that ends a job, and with it the block's last line.
    found = re.search(r"^        run: \|\n((?:          .*\n|\s*\n)+)", job + "\n", re.MULTILINE)
    return "\n".join(line[10:] for line in found.group(1).splitlines()) + "\n"


class AFirstAttemptIsRerunBeforeAnythingIsFiled(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = _jobs(RERUN)

    def test_main_red_files_from_a_later_attempt_alone(self) -> None:
        # A first attempt that filed would stop every /ship on a flake the rerun is about to turn green.
        self.assertIn("github.run_attempt != '1'", _condition(_jobs()["main-red"]))

    def test_the_rerun_hears_the_first_attempt_of_a_red_push_run_of_ci_on_main(self) -> None:
        ci_name = re.search(r"^name: (.+)$", _code(CI), re.MULTILINE).group(1)
        trigger = re.search(r"^on:\n((?:  .*\n)+)", _code(RERUN) + "\n", re.MULTILINE)
        self.assertIsNotNone(trigger, "the workflow spells no `on:` block")
        # `workflow_run` matches by name, so a renamed ci.yml would leave this workflow hearing nothing.
        self.assertEqual(
            ["  workflow_run:", f"    workflows: [{ci_name}]", "    types: [completed]", "    branches: [main]"],
            trigger.group(1).splitlines())
        condition = _condition(self.jobs["rerun"])
        self.assertIn("github.event.workflow_run.event == 'push'", condition)
        self.assertIn("github.event.workflow_run.run_attempt == 1", condition)
        for conclusion in ("failure", "cancelled", "timed_out", "startup_failure"):
            self.assertIn(f'"{conclusion}"', condition)

    def test_each_job_holds_the_grants_it_needs_and_no_more(self) -> None:
        self.assertRegex(_code(RERUN), r"(?m)^permissions: \{\}$")
        self.assertEqual(["actions:", "write", "issues:", "write"], _grants(self.jobs["rerun"]))
        self.assertEqual(
            ["actions:", "read", "contents:", "read", "issues:", "write", "pull-requests:", "read"],
            _grants(self.jobs["file"]))
        self.assertEqual(_grants(_jobs()["main-red"]), _grants(self.jobs["file"]))

    def test_the_rerun_sits_in_no_group_a_newer_job_could_cancel_it_from(self) -> None:
        # GitHub cancels a group's pending job when a newer one queues; a cancelled rerun would leave a red first
        # attempt neither rerun nor filed.
        self.assertIsNone(_group(self.jobs["rerun"]))

    def test_a_rerun_not_started_is_filed_under_the_title_label_and_group_main_red_does(self) -> None:
        main_red, file = _jobs()["main-red"], self.jobs["file"]
        self.assertIn("needs: rerun", file)
        self.assertEqual(
            "always() && needs.rerun.result != 'skipped' && needs.rerun.outputs.started != 'true'",
            _condition(file))
        self.assertEqual(re.search(r"title='([^']+)'", main_red).group(1), re.search(r"title='([^']+)'", file).group(1))
        self.assertEqual(_group(main_red), _group(file))
        create = next(line for line in file.splitlines() if "gh issue create" in line)
        self.assertIn("--label bug", create, "the helper lists bug issues alone")


class Stubbed(unittest.TestCase):
    """A job's own script, run under a `gh` stub that answers what GitHub would."""

    def run_job(
        self,
        job: str,
        env: dict[str, str],
        rerun_exit: int = 0,
        tracker: list | None = None,
        bugs: list | None = None,
        workflow: Path = RERUN
    ) -> tuple[int, str, str, str]:
        bash = shutil.which("bash")
        self.assertIsNotNone(bash, "bash is what the step runs under")
        self.assertIsNotNone(shutil.which("jq"), "jq is what the step reads with")
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory) / "gh"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                'printf "gh %s\\n" "$*" >> "$STUB_LOG"\n'
                'case "$1 $2" in\n'
                '  "run view") while [ $# -gt 0 ]; do [ "$1" != --jq ] || { jq -r "$2" <<<"$STUB_JOBS"; exit; }; shift; done ;;\n'
                '  "run rerun") exit "$STUB_RERUN" ;;\n'
                '  "issue list") case "$*" in *flaky*) printf "%s" "$STUB_TRACKER" ;; *) printf "%s" "$STUB_BUGS" ;; esac ;;\n'
                '  "issue comment") cat >> "$STUB_LOG" ;;\n'
                '  "issue create") cat >> "$STUB_LOG"; echo https://github.com/o/r/issues/99 ;;\n'
                "esac\n",
                encoding="utf-8",
                newline="\n")
            stub.chmod(0o755)
            log, output = Path(directory) / "log", Path(directory) / "output"
            log.write_text("", encoding="utf-8")
            output.write_text("", encoding="utf-8")
            env = {
                **os.environ,
                "PATH": directory + os.pathsep + os.environ["PATH"],
                "STUB_LOG": log.as_posix(),
                "GITHUB_OUTPUT": output.as_posix(),
                "STUB_RERUN": str(rerun_exit),
                "STUB_TRACKER": json.dumps(tracker or []),
                "STUB_BUGS": json.dumps(bugs or []),
                "GH_REPO": "o/r",
                "RUN_ID": "41",
                "RUN_URL": "https://run/41",
                "HEAD_SHA": "abc123",
                "CONCLUSION": "failure",
                **env}
            done = subprocess.run(
                [bash, "-c", _script(_jobs(workflow)[job])],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                stdin=subprocess.DEVNULL)
            return (
                done.returncode,
                log.read_text(encoding="utf-8"),
                output.read_text(encoding="utf-8"),
                done.stdout + done.stderr)


class TheRerunStep(Stubbed):
    JOBS = json.dumps({"jobs": [
        {"name": "sync-tool", "conclusion": "success", "steps": [{"name": "Test", "conclusion": "success"}]},
        {
            "name": "payload-suites (macos-latest)",
            "conclusion": "failure",
            "steps": [
                {"name": "Checkout", "conclusion": "success"},
                {"name": "Run the suites", "conclusion": "failure"}]},
        {"name": "payload-suites (windows-latest)", "conclusion": "cancelled", "steps": []},
        {"name": "main-red", "conclusion": "skipped", "steps": []}]})

    def run_step(self, rerun_exit: int, tracker: list | None = None) -> tuple[int, str, str, str]:
        return self.run_job("rerun", {"STUB_JOBS": self.JOBS}, rerun_exit, tracker)

    def test_a_rerun_files_nothing_and_writes_each_failed_job_and_step_on_the_tracker(self) -> None:
        code, log, output, out = self.run_step(0, [{"number": 156, "title": "Flaky tests tracker", "author": BOT}])
        self.assertEqual(0, code, out)
        self.assertIn("gh run rerun 41 --failed", log)
        self.assertIn("started=true", output.splitlines())
        self.assertNotIn("issue create", log)
        self.assertIn("gh issue comment 156 --body-file -", log)
        self.assertIn("- `payload-suites (macos-latest)` (failure): `Run the suites`", log)
        self.assertIn("- `payload-suites (windows-latest)` (cancelled): no step failed", log)
        self.assertNotIn("`sync-tool`", log)
        self.assertNotIn("`main-red`", log)
        self.assertIn("https://run/41", log)

    def test_no_tracker_is_a_warning_and_the_rerun_still_stands(self) -> None:
        code, log, output, out = self.run_step(0)
        self.assertEqual(0, code, out)
        self.assertIn("gh run rerun 41 --failed", log)
        self.assertIn("started=true", output.splitlines())
        self.assertNotIn("issue comment", log)
        self.assertIn("::warning::", out)

    def test_a_refused_rerun_says_it_did_not_start_and_hands_file_the_failed_jobs(self) -> None:
        code, log, output, out = self.run_step(1, [{"number": 156, "title": "Flaky tests tracker", "author": BOT}])
        self.assertEqual(0, code, out)
        self.assertNotIn("started=true", output)
        self.assertIn("- `payload-suites (macos-latest)` (failure): `Run the suites`", output)
        self.assertNotIn("issue comment", log)
        self.assertNotIn("issue create", log)


class TheFileStep(Stubbed):
    def test_it_files_main_is_red_with_the_failed_jobs_the_rerun_read(self) -> None:
        code, log, output, out = self.run_job("file", {"FAILED": "- `payload-suites (macos-latest)` (failure): `Run`"})
        self.assertEqual(0, code, out)
        self.assertIn("gh issue create --title main is red: ci --label bug", log)
        self.assertIn("were not rerun: https://run/41", log)
        self.assertIn("- `payload-suites (macos-latest)` (failure): `Run`", log)
        self.assertIn("issue=99", output.splitlines(), "the record step reads the number the filing wrote")

    def test_it_comments_on_an_open_main_is_red_rather_than_filing_a_second(self) -> None:
        code, log, output, out = self.run_job(
            "file",
            {"FAILED": ""},
            bugs=[{"number": 7, "title": "main is red: ci", "author": BOT}])
        self.assertEqual(0, code, out)
        self.assertIn("gh issue comment 7 --body Red again at abc123", log)
        self.assertNotIn("issue create", log)
        self.assertNotIn("issue=", output, "a comment on an open issue is the same red main, not a new record")
        self.assertIn("commented=7", output.splitlines(), "the no-runner step reads the issue commented on")


class TheMainRedStep(Stubbed):
    def test_a_filing_writes_its_number_for_the_record_step(self) -> None:
        env = {"GITHUB_SHA": "abc123", "GITHUB_RUN_ATTEMPT": "2"}
        code, log, output, out = self.run_job("main-red", env, workflow=CI)
        self.assertEqual(0, code, out)
        self.assertIn("gh issue create --title main is red: ci --label bug", log)
        self.assertIn("issue=99", output.splitlines())

    def test_a_comment_on_an_open_issue_writes_no_number(self) -> None:
        env = {"GITHUB_SHA": "abc123", "GITHUB_RUN_ATTEMPT": "2"}
        code, log, output, out = self.run_job(
            "main-red",
            env,
            workflow=CI,
            bugs=[{"number": 7, "title": "main is red: ci", "author": BOT}])
        self.assertEqual(0, code, out)
        self.assertIn("gh issue comment 7 --body Red again at abc123", log)
        self.assertNotIn("issue=", output)
        self.assertIn("commented=7", output.splitlines())


class OnlyTheOwnersOrTheBotsIssueIsTheOpenOne(Stubbed):
    """A filer that took a stranger's issue for the open one would comment there, and no reader would see `main` red."""

    ENV = {"GITHUB_SHA": "abc123", "GITHUB_RUN_ATTEMPT": "2", "FAILED": ""}

    def test_a_strangers_main_is_red_takes_no_comment_and_one_is_filed(self) -> None:
        for job, workflow in (("main-red", CI), ("file", RERUN)):
            with self.subTest(job=job):
                code, log, output, out = self.run_job(
                    job,
                    self.ENV,
                    bugs=strangers_issues("main is red: ci"),
                    workflow=workflow)
                self.assertEqual(0, code, out)
                self.assertIn("gh issue create --title main is red: ci", log)
                self.assertNotIn("issue comment", log)
                self.assertIn("issue=99", output.splitlines())

    def test_the_owners_is_found_behind_a_strangers(self) -> None:
        owners = {"number": 7, "title": "main is red: ci", "author": {"login": "o", "is_bot": False}}
        for job, workflow in (("main-red", CI), ("file", RERUN)):
            with self.subTest(job=job):
                code, log, _, out = self.run_job(
                    job,
                    self.ENV,
                    bugs=[*strangers_issues("main is red: ci"), owners],
                    workflow=workflow)
                self.assertEqual(0, code, out)
                self.assertIn("gh issue comment 7 --body Red again at abc123", log)
                self.assertNotIn("issue create", log)

    def test_a_strangers_flaky_tracker_is_no_tracker(self) -> None:
        code, log, _, out = self.run_job(
            "rerun",
            {"STUB_JOBS": TheRerunStep.JOBS},
            tracker=strangers_issues("Flaky tests tracker"))
        self.assertEqual(0, code, out)
        self.assertNotIn("issue comment", log)
        self.assertIn("::warning::no open Flaky tests tracker issue", out)

    def test_every_listing_a_workflow_or_its_script_reads_carries_the_author(self) -> None:
        # Shell and Python alike, a call continued over lines included.
        # Read from the directories, so a filer added later is held too; a title is all a listing without it can match.
        read = [path for top in (ROOT / ".github" / "workflows", ROOT / "payload" / ".github")
                for path in sorted(top.rglob("*")) if path.suffix in {".yml", ".yaml", ".sh"}]
        listings = [(path.name, fields) for path in read
                    for fields in re.findall(r"gh issue list [^\n]*?--json ([\w,]+)", _code(path).replace("\\\n", " "))]
        scripts = [path for top in (ROOT / "payload" / ".github", ROOT / "harness_sync", ROOT / "tools")
                   for path in sorted(top.rglob("*.py")) if not path.name.startswith("test_")]
        listings += [(path.name, fields) for path in scripts
                     for fields in re.findall(r'"issue",\s*"list",.*?"--json",\s*"([\w,]+)"', _code(path), re.DOTALL)]
        self.assertLessEqual(
            {
                "ci.yml",
                "main-red-rerun.yml",
                "sync.yml",
                "rulesets.yml",
                "record.sh",
                "retry.sh",
                "setup_docs.py",
                "action_pins.py",
                "runner_watch.py"},
            {name for name, _ in listings})
        self.assertEqual([], [row for row in listings if "author" not in row[1].split(",")])


RECORDER = ROOT / "payload" / ".github" / "main-red" / "record.sh"
# What this repository's filing jobs name as its own code, which a target names in its own jobs or leaves unset.
OWN_CODE = {"CODE_JOBS": "sync-tool*", "CODE_TESTS": "viewer.*"}


class EachFilingJobRunsTheRecorder(unittest.TestCase):
    """What the jobs hand the recorder: a filing that skipped it would leave the tracker blind to that red main."""

    def test_both_filing_jobs_check_out_the_recorder_and_run_it_on_the_number_they_filed(self) -> None:
        for workflow, job in ((CI, "main-red"), (RERUN, "file")):
            with self.subTest(workflow=workflow.name):
                text = _jobs(workflow)[job]
                self.assertIn("id: file", text)
                self.assertIn(
                    "if: steps.file.outputs.issue != '' || steps.file.outputs.commented != ''",
                    text,
                    "the checkout serves both")
                self.assertEqual(1, text.count("        if: steps.file.outputs.issue != ''"), "the record")
                self.assertIn("if: steps.file.outputs.commented != ''", text)
                self.assertIn("ISSUE: ${{ steps.file.outputs.commented }}", text)
                self.assertIn('run: bash payload/.github/main-red/record.sh --beside "$ISSUE"', text)
                self.assertIn("sparse-checkout: payload/.github/main-red", text)
                self.assertIn("persist-credentials: false", text)
                self.assertIn("ISSUE: ${{ steps.file.outputs.issue }}", text)
                self.assertIn('run: bash payload/.github/main-red/record.sh "$ISSUE"', text)
                for name, glob in OWN_CODE.items():
                    self.assertRegex(text, rf"(?m)^          {name}: {re.escape(glob)}$")
                for name in ("GH_REPO", "RUN_ID", "RUN_URL", "HEAD_SHA", "WORKFLOW", "EVENT"):
                    self.assertRegex(text, rf"(?m)^          {name}: \S")
                self.assertTrue(RECORDER.is_file())


class TheRecorder(unittest.TestCase):
    """`record.sh` under a `gh` stub that answers what GitHub would."""

    JOBS = json.dumps({"jobs": [
        {"id": 1, "name": "sync-tool", "conclusion": "success"},
        {"id": 2, "name": "payload-suites (windows-latest)", "conclusion": "failure"},
        {"id": 3, "name": "payload-windows", "conclusion": "failure"},
        {"id": 4, "name": "payload-suites (macos-latest)", "conclusion": "cancelled"},
        {"id": 5, "name": "main-red", "conclusion": None}]})
    LOGS = {
        "2": "2026-12-10T21:00:00.1234567Z Ran 40 tests\n"
             "2026-12-10T21:00:01.0000000Z FAIL: test_x (test_dispatch_sync.Retake.test_x) has a `tick`\n"
             "2026-12-10T21:00:02.0000000Z ##[error]Process completed with exit code 1.\n",
        "3": "2026-12-10T21:00:00.0000000Z ##[error]Process completed with exit code 1.\n"
             "2026-12-10T21:00:01.0000000Z ##[error]payload-suites (windows-latest): failure\n",
    }

    PULLS = '[{"number": 1100, "merged_at": "2026", "head": {"sha": "def4567890"}}]'
    # The pull request's runs on its head, newest first: the rerun's verdict on the Windows suite is the one kept.
    HEAD_RUNS = {
        "77": [{"name": "payload-suites (windows-latest)", "conclusion": "success"}],
        "76": [
            {"name": "payload-suites (windows-latest)", "conclusion": "failure"},
            {"name": "payload-suites (macos-latest)", "conclusion": "skipped"}]}
    PASSED = {"77": [{"name": name, "conclusion": "success"} for name in
                     ("payload-suites (windows-latest)", "payload-windows", "payload-suites (macos-latest)")]}

    @staticmethod
    def compare(ahead: int, behind: int, before: int, listed: int | None = None) -> str:
        """`main` past the head: `before` commits dated before the newest run was created, the rest after it."""
        dates = ["2026-12-10T09:00:00Z"] * before + ["2026-12-10T11:00:00Z"] * ((listed or ahead) - before)
        return json.dumps({
            "ahead_by": ahead,
            "behind_by": behind,
            "commits": [{"commit": {"committer": {"date": date}}} for date in dates]})

    def record(
        self,
        tracker: list,
        *args: str,
        pulls: str = PULLS,
        runs: dict | str | None = None,
        compare: str | None = None,
        total: int | None = None,
        workflow: str = '{"workflow_id": 9}',
        comments: list | str = (),
        logs: dict[str, str] | None = None,
        env: dict[str, str] | None = None,
        foreign: tuple[str, ...] = ()
    ) -> tuple[int, str, str]:
        runs = self.HEAD_RUNS if runs is None else runs
        # Five commits past the head: its two copied, two landed after its run was created, one it saw.
        compare = self.compare(5, 2, 1) if compare is None else compare
        bash = shutil.which("bash")
        self.assertIsNotNone(bash, "bash is what the step runs under")
        self.assertIsNotNone(shutil.which("jq"), "jq is what the step reads with")
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory) / "gh"
            stub.write_text(
                "#!/usr/bin/env bash\n"
                'printf "gh %s\\n" "$*" >> "$STUB_LOG"\n'
                # gh's own jq writes bare newlines; a Windows jq writes CRLF, which `read` would keep.
                'jqarg() { while [ $# -gt 0 ]; do [ "$1" != --jq ] || { jq -r "$2" | tr -d "\\r"; return; }; shift;'
                ' done; cat; }\n'
                'case "$1 $2" in\n'
                '  "api --help") [ "${STUB_GH:-}" = old ] || echo "      --allow-escape-sequences   Allow them" ;;\n'
                # The open bugs a recurrence is looked for in, apart from the tracker list where a case sets them.
                '  "issue list") case "$*" in *"--label bug"*) [ "${STUB_BUGS:-}" != fail ] || exit 1;'
                ' printf "%s" "${STUB_BUGS:-$STUB_TRACKER}" ;; *) printf "%s" "$STUB_TRACKER" ;; esac ;;\n'
                '  "issue comment") cat >> "$STUB_LOG" ;;\n'
                '  "issue view") printf "%s\\n" "$STUB_BODY" ;;\n'
                '  "issue edit") cat >> "$STUB_LOG"; [ "${STUB_EDIT:-}" != fail ] ;;\n'
                '  "issue create") cat >> "$STUB_LOG"; [ "$STUB_CREATE" != fail ] || exit 1;'
                ' echo https://github.com/o/r/issues/1200 ;;\n'
                '  "api "*) case "$2" in\n'
                '    */pulls) [ "$STUB_PULLS" != fail ] || exit 1; printf "%s" "$STUB_PULLS" | jqarg "$@" ;;\n'
                '    */runs/41/jobs"?"filter=all*) [ "${STUB_ALL:-}" != fail ] || exit 1;'
                ' printf "%s" "${STUB_ALL:-$STUB_JOBS}" | jqarg "$@" ;;\n'
                '    */runs/41/jobs"?"*) [ "$STUB_JOBS" != fail ] || exit 1; printf "%s" "$STUB_JOBS" | jqarg "$@" ;;\n'
                '    */runs/*/jobs"?"*) id=${2%/jobs\\?*}; id=${id##*/}; f="$STUB_DIR/jobs$id";'
                ' [ -f "$f" ] || exit 1; jqarg "$@" < "$f" ;;\n'
                '    */runs/41) printf "%s" "$STUB_RUN" | jqarg "$@" ;;\n'
                '    */workflows/9/runs"?"*) [ "$STUB_RUNS" != fail ] || exit 1;'
                ' printf "%s" "$STUB_RUNS" | jqarg "$@" ;;\n'
                '    */comments"?"*) [ "$STUB_COMMENTS" != fail ] || exit 1;'
                ' printf "%s" "$STUB_COMMENTS" | jqarg "$@" ;;\n'
                '    */compare/*) [ "$STUB_COMPARE" != fail ] || exit 1; printf "%s" "$STUB_COMPARE" | jqarg "$@" ;;\n'
                '    */jobs/*/logs) id=${2%/logs}; id=${id##*/}; f="$STUB_DIR/log$id";'
                ' [ -f "$f" ] || exit 1; case "${STUB_GH:-new} $*" in'
                ' old*--allow-escape-sequences*) echo "unknown flag: --allow-escape-sequences" >&2; exit 1 ;;'
                ' old*|*--allow-escape-sequences*) ;;'
                " *) ! grep -q $'\\033' \"$f\" || { echo \"the response contains terminal escape sequences;"
                ' pass --allow-escape-sequences to output it anyway" >&2; exit 1; } ;; esac; cat "$f" ;;\n'
                '  esac ;;\n'
                "esac\n",
                encoding="utf-8",
                newline="\n")
            stub.chmod(0o755)
            for job, text in (self.LOGS if logs is None else logs).items():
                (Path(directory) / f"log{job}").write_text(text, encoding="utf-8", newline="\n")
            listed = "fail"
            if runs != "fail":
                # A run listed with no jobs file is one whose jobs cannot be read.
                for run, jobs in ((run, jobs) for run, jobs in runs.items() if jobs is not None):
                    (Path(directory) / f"jobs{run}").write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
                listed = json.dumps({
                    "total_count": len(runs) if total is None else total,
                    "workflow_runs": [
                        {
                            "id": int(run),
                            "created_at": "2026-12-10T10:00:00Z",
                            "head_repository": {"full_name": "someone/r" if run in foreign else "O/r"}}
                        for run in runs]})
            log = Path(directory) / "log"
            log.write_text("", encoding="utf-8")
            full = {
                **os.environ,
                "PATH": directory + os.pathsep + os.environ["PATH"],
                "STUB_LOG": log.as_posix(),
                "STUB_DIR": Path(directory).as_posix(),
                "STUB_TRACKER": json.dumps(tracker),
                "STUB_JOBS": self.JOBS,
                "STUB_PULLS": pulls,
                "STUB_RUNS": listed,
                "STUB_COMPARE": compare,
                "STUB_RUN": workflow,
                "STUB_CREATE": "",
                "STUB_BODY": "Revert the pull request first",
                "STUB_COMMENTS": comments if isinstance(comments, str) else json.dumps(list(comments)),
                "GH_REPO": "o/r",
                "RUN_ID": "41",
                "RUN_URL": "https://run/41",
                "HEAD_SHA": "abc123",
                "WORKFLOW": "ci",
                **(env or {})}
            done = subprocess.run(
                [bash, str(RECORDER), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=full,
                stdin=subprocess.DEVNULL)
            return done.returncode, log.read_text(encoding="utf-8"), done.stdout + done.stderr

    def test_it_comments_the_run_the_pull_request_and_each_failed_job_with_its_first_failure_line(self) -> None:
        code, log, out = self.record([{"number": 1150, "title": "Red main tracker", "author": BOT}], "1104")
        self.assertEqual(0, code, out)
        self.assertNotIn("issue create", log)
        self.assertIn("gh issue comment 1150 --body-file -", log)
        self.assertIn("#1104: the `ci` push run on `main` was red at abc123: https://run/41", log)
        self.assertIn("- Pull request: #1100", log)
        # The runner's verdict wins over the exit line, a backtick in it cannot end the span, the timestamp goes.
        self.assertIn(
            "- `payload-suites (windows-latest)` (failure): "
            "`FAIL: test_x (test_dispatch_sync.Retake.test_x) has a 'tick'`",
            log)
        self.assertIn("- `payload-windows` (failure): `##[error]payload-suites (windows-latest): failure`", log)
        self.assertIn("- `payload-suites (macos-latest)` (cancelled): its log could not be read", log)
        self.assertNotIn("`sync-tool`", log)
        self.assertNotIn("`main-red`", log, "a job still running has not failed")
        self.assertIn(
            "Cause: the line #1104 closes on, its pull request's `| Cause |` row or its closing comment's "
            "`Cause:`.\n",
            log)

    TRACKER = [{"number": 1150, "title": "Red main tracker", "author": BOT}]

    def test_a_red_run_of_another_event_is_recorded_and_filed_as_that_event(self) -> None:
        # A target's job may file on a scheduled or dispatched red run too, which is no push run.
        code, log, out = self.record(self.TRACKER, "1104", comments=[self.earlier(1090, 3)], env={"EVENT": "schedule"})
        self.assertEqual(0, code, out)
        self.assertIn("#1104: the `ci` schedule run on `main` was red at abc123: https://run/41", log)
        self.assertIn(f"The test `{self.KEY}` failed in a red schedule run on `main` again: on #1104", log)
        self.assertNotIn("push run", log)

    def test_it_says_how_each_failed_job_ended_on_the_pull_requests_own_head(self) -> None:
        code, log, out = self.record(self.TRACKER, "1104")
        self.assertEqual(0, code, out)
        # Of the 4 commits dated after the run was created, the head's own 2 copies are not ones it never saw.
        self.assertIn(
            "- Why its own checks passed:\n\n- #1100 at def4567, whose newest run never saw 2 commits of the "
            "`main` it landed on: its own: a failed job did not pass, or did not run, on its head\n",
            log)
        self.assertIn("  - `payload-suites (windows-latest)`: success on its head\n", log)
        self.assertIn("  - `payload-windows`: did not run on its head\n", log)
        self.assertIn("  - `payload-suites (macos-latest)`: skipped on its head\n", log)
        # Only the red run's own workflow: another's runs on the head ran none of its jobs.
        self.assertIn(
            "gh api repos/o/r/actions/workflows/9/runs?head_sha=def4567890&event=pull_request&per_page=100",
            log)
        self.assertIn("gh api repos/o/r/compare/def4567890...abc123", log)

    def test_every_failed_job_passed_on_the_head_tells_two_together_from_a_flake_by_what_main_its_run_saw(
            self) -> None:
        together = ("2 commits of the `main` it landed on: together: each failed job passed on its head, so the "
                    "fault came with the commits of `main` its run never saw, or is a flake\n")
        unexplained = ("0 commits of the `main` it landed on: unexplained: each failed job passed on its head, whose "
                       "run saw all of `main`: a selection inside the job, or a flake\n")
        unknown = ("an unread number of commits of the `main` it landed on: unknown: each failed job passed on its "
                   "head, and what of `main` its run never saw could not be read\n")
        # A head that lacked a commit its run saw anyway, merged in when the run was created, is not two together.
        cases = (
            (self.compare(5, 2, 1), together),
            (self.compare(3, 2, 1), unexplained),
            (self.compare(2, 2, 0), unexplained),
            ("fail", unknown),
            (self.compare(300, 2, 1, listed=250), unknown))
        for compare, line in cases:
            with self.subTest(compare=compare[:40]):
                code, log, out = self.record(self.TRACKER, "1104", runs=self.PASSED, compare=compare)
                self.assertEqual(0, code, out)
                self.assertIn(f"- #1100 at def4567, whose newest run never saw {line}", log)
                self.assertIn("  - `payload-windows`: success on its head\n", log)

    def test_a_forks_run_at_the_head_answers_for_no_job(self) -> None:
        # Listed first, as the newest: its passes would hide that the head's own run failed, and alone it is no run.
        (own, jobs), = self.PASSED.items()
        failed = [{**job, "conclusion": "failure"} for job in jobs]
        code, log, out = self.record(self.TRACKER, "1104", runs={"99": jobs, own: failed}, foreign=("99",))
        self.assertEqual(0, code, out)
        self.assertIn("  - `payload-windows`: failure on its head\n", log)
        code, log, out = self.record(self.TRACKER, "1104", runs={"99": jobs}, foreign=("99",))
        self.assertEqual(0, code, out)
        self.assertIn("  - `payload-windows`: did not run on its head\n", log)

    def test_an_unread_head_or_run_is_written_and_the_record_still_made(self) -> None:
        cases = (
            ({"runs": "fail"}, "- #1100: the runs on its head def4567 could not be read\n"),
            ({"total": 101}, "- #1100: the runs on its head def4567 could not be read\n"),
            ({"runs": {"77": None}}, "- #1100: the jobs of run 77 on its head def4567 could not be read\n"),
            ({"workflow": "{}"}, "- #1100: the red run's workflow could not be read\n"),
            ({"pulls": '[{"number": 1100, "merged_at": "2026"}]'}, "- #1100: its head could not be read\n"),
            ({"pulls": "[]"}, "- Why its own checks passed:\n\n- no merged pull request to ask about\n"),
            (
                {"pulls": "fail"},
                "- Why its own checks passed:\n\n- the pull requests could not be read, so none to ask about\n"),
            (
                {"env": {"STUB_JOBS": "fail"}},
                "- Why its own checks passed:\n\n- the run's jobs could not be "
                "read, so no failed job to ask about\n"))
        for kwargs, line in cases:
            with self.subTest(**{key: str(value)[:40] for key, value in kwargs.items()}):
                code, log, out = self.record(self.TRACKER, "1104", **kwargs)
                self.assertEqual(0, code, out)
                self.assertIn(line, log)
                self.assertIn("gh issue comment 1150 --body-file -", log)

    def test_no_open_tracker_files_one_labelled_tracking_and_records_on_it(self) -> None:
        code, log, out = self.record([{"number": 156, "title": "Flaky tests tracker", "author": BOT}], "1104")
        self.assertEqual(0, code, out)
        self.assertIn("gh issue create --title Red main tracker --label tracking --label agent-skip --body-file -", log)
        self.assertIn("gh issue comment 1200 --body-file -", log)

    def test_a_listing_at_its_limit_is_refused_rather_than_filing_a_second_tracker(self) -> None:
        rows = [{"number": n, "title": "t"} for n in range(1000)]
        code, log, out = self.record(rows, "1104")
        self.assertEqual(1, code, out)
        self.assertNotIn("issue create", log)
        self.assertNotIn("issue comment", log)

    def test_unread_pull_requests_and_a_direct_push_are_written_not_dropped(self) -> None:
        tracker = [{"number": 1150, "title": "Red main tracker", "author": BOT}]
        code, log, out = self.record(tracker, "1104", pulls="fail")
        self.assertEqual(0, code, out)
        self.assertIn("- Pull request: could not be read", log)
        code, log, out = self.record(tracker, "1104", pulls="[]")
        self.assertEqual(0, code, out)
        self.assertIn("- Pull request: none: the commit reached `main` by no merged pull request", log)

    KEY = "FAIL: test_x (test_dispatch_sync.Retake.test_x)"

    @staticmethod
    def earlier(
        issue: int,
        days: float,
        line: str = "FAIL: test_x (test_dispatch_sync.Retake.test_x) (case='a')",
        login: str = "github-actions[bot]",
        kind: str = "Bot",
        by: str = ".github/main-red"
    ) -> dict:
        """A record the recorder made `days` ago, whose failed job's first line is `line`."""
        stamp = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        body = (f"#{issue}: the `ci` push run on `main` was red at 0ld: https://run/1\n\n- Pull request: #1\n"
                f"- Failed jobs:\n\n- `payload-suites (ubuntu-latest)` (failure): `{line}`\n"
                f"- `payload-windows` (failure): `{line}`\n\nCommented by {by}/record.sh.\n")
        return {"user": {"login": login, "type": kind}, "created_at": stamp, "body": body}

    def test_a_test_failed_before_within_seven_days_or_twice_before_is_filed_as_a_bug_of_its_own(self) -> None:
        cases = (
            ([self.earlier(1090, 3)], "2 records in all, 2 within seven days, this one and #1090"),
            # A record made before the recorder moved into the payload counts as well.
            (
                [self.earlier(1080, 30, by="tools/main-red"), self.earlier(1090, 20)],
                "3 records in all, 1 within seven days, this one and #1080, #1090"))
        for comments, found in cases:
            with self.subTest(found=found):
                code, log, out = self.record(self.TRACKER, "1104", comments=comments)
                self.assertEqual(0, code, out)
                self.assertIn("gh api repos/o/r/issues/1150/comments?per_page=100 --paginate", log)
                self.assertIn(
                    f"gh issue create --title A red main's cause recurs: {self.KEY} --label bug "
                    "--label harness --label test --label medium --body-file -",
                    log)
                self.assertIn(f"The test `{self.KEY}` failed in a red push run on `main` again: on #1104", log)
                self.assertIn("medium\n", log)
                self.assertIn(f"- Recurs:\n\n- `{self.KEY}`: {found} on #1150: filed #1200\n", log)

    def test_a_recurring_test_of_this_repositorys_own_code_is_filed_under_code(self) -> None:
        # `sync-tool` runs this repository's own suites, some by a bare module as the payload's run; the job
        # decides. `payload-viewer` runs the viewer's against the payload, and they are this repository's code too.
        for job, line in (
            ("sync-tool", "FAIL: test_y (harness_sync.tests.test_render.Render.test_y)"),
            ("sync-tool", "FAIL: test_y (test_ci_runner.Runner.test_y)"),
            ("payload-viewer", "FAIL: test_y (viewer.tests.test_page.Page.test_y)")
        ):
            with self.subTest(line=line):
                jobs = json.dumps({"jobs": [{"id": 1, "name": job, "conclusion": "failure"}]})
                logs = {"1": f"2026-12-10T21:00:01.0000000Z {line}\n"}
                code, log, out = self.record(
                    self.TRACKER,
                    "1104",
                    comments=[self.earlier(1090, 3, line=line)],
                    logs=logs,
                    env={"STUB_JOBS": jobs, **OWN_CODE})
                self.assertEqual(0, code, out)
                self.assertIn(
                    f"gh issue create --title A red main's cause recurs: {line} --label bug --label code "
                    "--label test --label medium --body-file -",
                    log)
                # A target that names no code of its own files every recurring test under the harness.
                code, log, out = self.record(
                    self.TRACKER,
                    "1104",
                    comments=[self.earlier(1090, 3, line=line)],
                    logs=logs,
                    env={"STUB_JOBS": jobs})
                self.assertEqual(0, code, out)
                self.assertIn(f"recurs: {line} --label bug --label harness --label test", log)

    def test_a_dotnet_runners_failed_line_is_counted_by_its_tests_id(self) -> None:
        # Microsoft.Testing.Platform's line and VSTest's: the runner's line wins over the exit line, its indent goes,
        # and a theory's arguments are dropped from the key as a subtest's are. CODE_TESTS reads the same id.
        for line, key in (
            ("failed Blueprint.Api.Tests.Orders.Creates (12ms)", "failed Blueprint.Api.Tests.Orders.Creates"),
            (
                "  Failed Blueprint.Api.Tests.Orders+Nested.Creates(count: 2) [3 ms]",
                "Failed Blueprint.Api.Tests.Orders+Nested.Creates")
        ):
            with self.subTest(line=line):
                jobs = json.dumps({"jobs": [{"id": 1, "name": "backend", "conclusion": "failure"}]})
                logs = {"1": "2026-12-10T21:00:00.0000000Z Build succeeded.\n"
                             f"2026-12-10T21:00:01.0000000Z {line}\n"
                             "2026-12-10T21:00:02.0000000Z ##[error]Process completed with exit code 1.\n"}
                code, log, out = self.record(
                    self.TRACKER,
                    "1104",
                    comments=[self.earlier(1090, 3, line=line.strip())],
                    logs=logs,
                    env={"STUB_JOBS": jobs, "CODE_TESTS": "Blueprint.Api.*"})
                self.assertEqual(0, code, out)
                self.assertIn(f"- `backend` (failure): `{line.strip()}`\n", log)
                self.assertIn(
                    f"gh issue create --title A red main's cause recurs: {key} --label bug --label code "
                    "--label test --label medium --body-file -",
                    log)
                self.assertIn(f"- `{key}`: 2 records in all, 2 within seven days, this one and #1090", log)

    def test_a_log_holding_escape_sequences_is_read_by_either_gh_and_posted_without_them(self) -> None:
        # A newer gh refuses such a log without its flag, and an older one refuses the flag.
        jobs = json.dumps({"jobs": [{"id": 1, "name": "payload-suites", "conclusion": "failure"}]})
        logs = {"1": "2026-12-10T21:00:00.0000000Z \x1b[36;1mpy -m unittest\x1b[0m\n"
                     "2026-12-10T21:00:01.0000000Z \x1b]0;title\x07\x1bPdata\x1b\\\x1b[1;31mFAIL\x1b[0m\x1b(B: \x1b[1m"
                     "test_x (test_dispatch_sync.Retake.test_x)\x1b[0m\x1b[K\x08\x9d\x9b0m\n"
                     "2026-12-10T21:00:02.0000000Z ##[error]Process completed with exit code 1.\n"}
        for gh in ("new", "old"):
            with self.subTest(gh=gh):
                code, log, out = self.record(
                    self.TRACKER,
                    "1104",
                    comments=[self.earlier(1090, 3)],
                    logs=logs,
                    env={"STUB_JOBS": jobs, "STUB_GH": gh})
                self.assertEqual(0, code, out)
                self.assertIn(f"- `payload-suites` (failure): `{self.KEY}`\n", log)
                self.assertIn(f"- `{self.KEY}`: 2 records in all", log)
                self.assertNotRegex(log, r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

    def test_a_test_whose_line_is_past_the_cut_is_counted_and_its_id_shown_whole(self) -> None:
        name = "test_" + "x" * 120
        key = f"FAIL: {name} (test_dispatch_sync.Retake.{name})"
        self.assertGreater(len(key), 200)
        jobs = json.dumps({"jobs": [{"id": 1, "name": "payload-suites", "conclusion": "failure"}]})
        code, log, out = self.record(
            self.TRACKER,
            "1104",
            comments=[self.earlier(1090, 3, line=key)],
            logs={"1": f"2026-12-10T21:00:01.0000000Z {key} has more to say\n"},
            env={"STUB_JOBS": jobs})
        self.assertEqual(0, code, out)
        self.assertIn(f"- `payload-suites` (failure): `{key}`\n", log)
        self.assertIn(f"- `{key}`: 2 records in all, 2 within seven days, this one and #1090", log)

    def test_every_page_of_a_runs_jobs_is_read(self) -> None:
        _, log, _ = self.record(self.TRACKER, "1104")
        reads = [line for line in log.splitlines() if "/jobs?per_page=100" in line and line.startswith("gh api")]
        self.assertGreater(len(reads), 1)
        self.assertEqual([], [line for line in reads if "--paginate" not in line])

    def test_a_dotnet_summary_or_a_bare_method_name_is_no_tests_id(self) -> None:
        for line in (
            "Failed!  - Failed:     1, Passed:    10, Skipped:     0",
            "  failed: 1",
            "Build failed with 1 error",
            "  Failed Creates [3 ms]",
            "failed to build Blueprint.Api"
        ):
            with self.subTest(line=line):
                logs = {"2": f"2026-12-10T21:00:01.0000000Z {line}\n"}
                code, log, out = self.record(
                    self.TRACKER,
                    "1104",
                    comments=[self.earlier(1090, 3, line=line)],
                    logs=logs)
                self.assertEqual(0, code, out)
                self.assertNotIn("issue create", log)
                self.assertIn("- Recurs:\n\n- no failed test to count\n", log)

    def test_a_recurring_test_neither_glob_matches_is_filed_under_the_harness(self) -> None:
        jobs = json.dumps({"jobs": [{"id": 1, "name": "payload-suites (ubuntu-latest)", "conclusion": "failure"}]})
        logs = {"1": f"2026-12-10T21:00:01.0000000Z {self.KEY}\n"}
        code, log, out = self.record(
            self.TRACKER,
            "1104",
            comments=[self.earlier(1090, 3)],
            logs=logs,
            env={"STUB_JOBS": jobs, **OWN_CODE})
        self.assertEqual(0, code, out)
        self.assertIn(f"recurs: {self.KEY} --label bug --label harness --label test", log)

    def test_one_earlier_record_a_week_ago_others_comments_and_this_issue_are_no_recurrence(self) -> None:
        comments = [
            self.earlier(1090, 8),
            self.earlier(1091, 1, login="mallory", kind="User"),
            self.earlier(1092, 1, login="github-actions[bot]", kind="User"),
            self.earlier(1104, 1),
            self.earlier(1093, 1, line="FAIL: test_y (test_dispatch_sync.Retake.test_y)")]
        code, log, out = self.record(self.TRACKER, "1104", comments=comments)
        self.assertEqual(0, code, out)
        self.assertNotIn("issue create", log)
        self.assertIn(f"- Recurs:\n\n- `{self.KEY}`: 2 in all, 1 within seven days, which is no recurrence yet\n", log)

    def test_an_open_issue_for_the_test_is_commented_on_rather_than_filed_again(self) -> None:
        tracker = [*self.TRACKER, {"number": 1170, "title": f"A red main's cause recurs: {self.KEY}", "author": BOT}]
        code, log, out = self.record(tracker, "1104", comments=[self.earlier(1090, 3)])
        self.assertEqual(0, code, out)
        self.assertNotIn("issue create", log)
        self.assertIn("gh issue comment 1170 --body Recurred on #1104, at abc123: https://run/41 (", log)
        self.assertIn(": commented on #1170\n", log)

    def test_a_strangers_issue_for_the_test_takes_no_comment_and_one_is_filed(self) -> None:
        rows = [*strangers_issues(f"A red main's cause recurs: {self.KEY}"), *self.TRACKER]
        code, log, out = self.record(rows, "1104", comments=[self.earlier(1090, 3)])
        self.assertEqual(0, code, out)
        self.assertIn(f"gh issue create --title A red main's cause recurs: {self.KEY}", log)
        self.assertEqual(["1150"], re.findall(r"gh issue comment (\d+)", log))

    def test_a_strangers_tracker_is_passed_by_for_the_owners_or_a_new_one(self) -> None:
        strangers = strangers_issues("Red main tracker")
        owners = {"number": 1150, "title": "Red main tracker", "author": {"login": "o", "is_bot": False}}
        for rows, tracker, filed in (([*strangers, owners], "1150", False), (strangers, "1200", True)):
            with self.subTest(tracker=tracker):
                code, log, out = self.record(rows, "1104")
                self.assertEqual(0, code, out)
                self.assertEqual(filed, "gh issue create --title Red main tracker" in log)
                self.assertEqual([tracker], re.findall(r"gh issue comment (\d+)", log))

    def test_no_failed_test_or_unread_records_count_nothing_and_still_record(self) -> None:
        logs = {"2": "2026-12-10T21:00:00.0000000Z ##[error]Process completed with exit code 1.\n"}
        cases = (
            ({"comments": [self.earlier(1090, 3)], "logs": logs}, "- no failed test to count\n"),
            ({"comments": "fail"}, "- the earlier records could not be read, so nothing was counted\n"))
        for kwargs, line in cases:
            with self.subTest(line=line):
                code, log, out = self.record(self.TRACKER, "1104", **kwargs)
                self.assertEqual(0, code, out)
                self.assertNotIn("issue create", log)
                self.assertIn(f"- Recurs:\n\n{line}", log)
                self.assertIn("gh issue comment 1150 --body-file -", log)

    def test_a_recurrence_not_filed_is_recorded_and_then_turns_the_job_red(self) -> None:
        cut = json.dumps([{"number": n, "title": "t"} for n in range(1000)])
        cases = (
            ({"STUB_CREATE": "fail"}, "the issue was not filed"),
            ({"STUB_BUGS": "fail"}, "the open bugs could not be read whole"),
            ({"STUB_BUGS": cut}, "the open bugs could not be read whole"))
        for env, line in cases:
            with self.subTest(line=line, env=str(env)[:30]):
                code, log, out = self.record(self.TRACKER, "1104", comments=[self.earlier(1090, 3)], env=env)
                self.assertEqual(1, code, out)
                self.assertIn(f": {line}", log)
                self.assertIn("gh issue comment 1150 --body-file -", log)
                self.assertIn("::error::a recurring cause was neither found open nor filed", out)

    @staticmethod
    def cancelled(number: int, name: str, hours: int, **fields: object) -> dict:
        """A job no runner took, cancelled after `hours` in the queue."""
        return {
            "id": number,
            "name": name,
            "conclusion": "cancelled",
            "runner_id": None,
            "steps": [],
            "created_at": "2026-12-10T00:00:00Z",
            "completed_at": f"2026-12-{10 + hours // 24}T{hours % 24:02}:00:00Z",
            **fields}

    def untaken(self, *jobs: dict, **env: str) -> tuple[int, str, str]:
        return self.record(self.TRACKER, "1104", env={"STUB_JOBS": json.dumps({"jobs": list(jobs)}), **env})

    def test_a_run_no_runner_took_says_so_above_the_filing_and_asks_for_no_revert(self) -> None:
        code, log, out = self.untaken(self.cancelled(4, "build", 24), self.cancelled(6, "gates", 24))
        self.assertEqual(0, code, out)
        self.assertIn("- `build` (cancelled): no runner took it in 24 h 0 min, so no step ran\n", log)
        self.assertIn("- no runner took any failed job, so there is none to ask about\n", log)
        self.assertNotIn("/jobs/4/logs", log)
        edit = log.split("gh issue edit 1104 --body-file -\n", 1)[1]
        self.assertTrue(edit.startswith("**No runner took any red job of this run**"), edit)
        self.assertIn("there is no commit to revert", edit)
        self.assertIn("- `gates`: no runner took it in 24 h 0 min, so no step ran\n", edit)
        self.assertLess(edit.index("- `gates`"), edit.index("Revert the pull request first"), "the filing's text stays")

    def test_a_job_an_earlier_attempt_failed_still_judges_the_commit(self) -> None:
        failed = {
            "id": 1,
            "name": "build",
            "conclusion": "failure",
            "run_attempt": 1,
            "steps": [{"name": "Test", "conclusion": "failure"}]}
        queued = self.cancelled(4, "build", 24, run_attempt=2)
        cases = (
            (json.dumps({"jobs": [failed, queued]}), "- `build` (failure), attempt 1\n"),
            ("fail", "- the earlier attempts could not be read\n"))
        for everything, line in cases:
            with self.subTest(line=line):
                code, log, out = self.untaken(queued, STUB_ALL=everything)
                self.assertEqual(0, code, out)
                edit = log.split("gh issue edit 1104 --body-file -\n", 1)[1]
                self.assertIn(f"Judge the commit by the attempts before it:\n\n{line}", edit)
                self.assertNotIn("no commit to revert", edit)

    def test_a_job_that_failed_beside_them_still_judges_the_commit(self) -> None:
        code, log, out = self.untaken(
            self.cancelled(4, "build", 24),
            {"id": 2, "name": "payload-suites (windows-latest)", "conclusion": "failure"})
        self.assertEqual(0, code, out)
        edit = log.split("gh issue edit 1104 --body-file -\n", 1)[1]
        self.assertIn("**No runner took these red jobs**", edit)
        self.assertNotIn("no commit to revert", edit)
        self.assertIn("  - `payload-suites (windows-latest)`: success on its head\n", log)
        self.assertNotIn("  - `build`:", log)

    def test_a_job_cancelled_short_of_the_queues_limit_or_once_begun_is_no_missing_runner(self) -> None:
        # The second waited behind its concurrency group or a backlog until its run was cancelled.
        for fields in (
            {"completed_at": "2026-12-10T00:00:00Z"},
            {"completed_at": "2026-12-10T05:00:00Z"},
            {"runner_id": 7},
            {"steps": [{"name": "Test", "conclusion": "cancelled"}]}
        ):
            with self.subTest(fields=fields):
                code, log, out = self.untaken(self.cancelled(4, "build", 24, **fields))
                self.assertEqual(0, code, out)
                self.assertNotIn("issue edit", log)
                self.assertIn("- `build` (cancelled): its log could not be read\n", log)

    def test_a_filing_that_could_not_be_told_turns_the_job_red_once_recorded(self) -> None:
        for env in ({"STUB_EDIT": "fail"}, {"STUB_BODY": ""}):
            with self.subTest(env=env):
                code, log, out = self.untaken(self.cancelled(4, "build", 24), **env)
                self.assertEqual(1, code, out)
                self.assertIn("gh issue comment 1150 --body-file -", log)
                self.assertIn("::error::#1104 does not say that no runner took its jobs", out)

    def beside(self, *jobs: dict, **env: str) -> tuple[int, str, str]:
        given = {"STUB_JOBS": json.dumps({"jobs": list(jobs)}), **env}
        return self.record(self.TRACKER, "--beside", "1104", env=given)

    def test_beside_a_comment_it_says_which_jobs_no_runner_took_and_records_nothing(self) -> None:
        code, log, out = self.beside(self.cancelled(4, "build", 24))
        self.assertEqual(0, code, out)
        said = log.split("gh issue comment 1104 --body ", 1)[1]
        self.assertTrue(said.startswith("**No runner took any red job of this run**"), said)
        self.assertIn("- `build`: no runner took it in 24 h 0 min, so no step ran\n", said)
        self.assertIn("The run: https://run/41", said)
        self.assertNotIn("the text below", said)
        for other in ("issue list", "issue view", "issue edit", "issue create", "issue comment 1150", "/pulls"):
            self.assertNotIn(other, log)

    def test_beside_a_comment_a_run_every_job_of_which_a_runner_took_says_nothing(self) -> None:
        code, log, out = self.beside({"id": 2, "name": "build", "conclusion": "failure"})
        self.assertEqual(0, code, out)
        self.assertNotIn("issue comment", log)

    def test_beside_a_comment_unread_jobs_turn_the_job_red(self) -> None:
        code, log, out = self.record(self.TRACKER, "--beside", "1104", env={"STUB_JOBS": "fail"})
        self.assertEqual(1, code, out)
        self.assertNotIn("issue comment", log)
        self.assertIn("::error::", out)

    def test_an_argument_that_is_not_one_issue_number_is_refused_before_gh_runs(self) -> None:
        for args in ((), ("x",), ("1", "2"), ("--beside",), ("--beside", "x")):
            with self.subTest(args=args):
                code, log, out = self.record([], *args)
                self.assertEqual(2, code, out)
                self.assertEqual("", log)


class TheHelperReadsWhatTheJobFiles(unittest.TestCase):
    def test_the_title_and_the_label_are_ones_the_helper_stops_on(self) -> None:
        job = _jobs()["main-red"]
        title = re.search(r"title='([^']+)'", job).group(1)
        create = next(line for line in job.splitlines() if "gh issue create" in line)
        self.assertIn("--label bug", create, "the helper lists bug issues alone")
        self.assertIn('--title "$title"', create)
        bash = shutil.which("bash")
        self.assertIsNotNone(bash, "bash is what the helper runs under")
        with tempfile.TemporaryDirectory() as directory:
            stub = Path(directory) / "gh"
            # The helper confirms each listed number's own state, which `issue view` answers and the listing does not.
            # It counts only an issue the owner or the workflow's bot filed, and the job files as the bot.
            stub.write_text(
                '#!/usr/bin/env bash\n[ "$1" != repo ] || { echo own; exit 0; }\n'
                '[ "$2" != view ] || { echo OPEN; exit 0; }\nprintf "%s" "$STUB_ROWS"\n',
                encoding="utf-8",
                newline="\n")
            stub.chmod(0o755)
            env = {
                **os.environ,
                "PATH": directory + os.pathsep + os.environ["PATH"],
                "STUB_ROWS": json.dumps([{
                    "number": 7,
                    "title": title,
                    "url": "u",
                    "author": {"login": "app/github-actions", "is_bot": True}}])}
            result = subprocess.run([bash, str(HELPER)], capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertEqual("main is red: #7 u\n", result.stdout)

    def test_a_recurrence_the_recorder_files_is_one_dispatch_may_launch(self) -> None:
        # Filed by the workflow, it is launchable only under a title `gh-issue-owned.sh` admits, which its pattern
        # holds to the test id the recorder writes.
        # A .NET runner's id as well as unittest's.
        recorder = TheRecorder()
        dotnet = "  Failed Blueprint.Api.Tests.Orders+Nested.Creates(count: 2) [3 ms]"
        for kwargs in (
            {"comments": [TheRecorder.earlier(1090, 3)]},
            {
                "comments": [TheRecorder.earlier(1090, 3, line=dotnet.strip())],
                "logs": {"2": f"2026-12-10T21:00:01.0000000Z {dotnet}\n"}}
        ):
            with self.subTest(**{key: str(value)[:60] for key, value in kwargs.items()}):
                code, log, out = recorder.record(TheRecorder.TRACKER, "1104", **kwargs)
                self.assertEqual(0, code, out)
                title = re.search(r"gh issue create --title (A red main's cause recurs: .*) --label bug", log).group(1)
                bash = shutil.which("bash")
                self.assertIsNotNone(bash, "bash is what the helper runs under")
                with tempfile.TemporaryDirectory() as directory:
                    stub = Path(directory) / "gh"
                    stub.write_text(
                        '#!/usr/bin/env bash\n[ "$1" != repo ] || { echo own; exit 0; }\n'
                        'printf "%s" "$STUB_ROWS"\n',
                        encoding="utf-8",
                        newline="\n")
                    stub.chmod(0o755)
                    env = {
                        **os.environ,
                        "PATH": directory + os.pathsep + os.environ["PATH"],
                        "STUB_ROWS": json.dumps([{
                            "number": 8,
                            "title": title,
                            "author": {"login": "app/github-actions", "is_bot": True}}])}
                    result = subprocess.run(
                        [bash, str(OWNED)],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        env=env)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual([8], json.loads(result.stdout))


if __name__ == "__main__":
    unittest.main()
