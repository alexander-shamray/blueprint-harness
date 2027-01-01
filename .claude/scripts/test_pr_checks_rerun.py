"""pr-checks.sh --rerun: a head red for the runner or the network alone is rerun, twice at most, and no other red is; a
cause that recurs becomes an issue. Over test_pr_checks.py's stub `gh`, which here answers for each rerun:
`RUNS.r<n>.json` and `JOBS.<id>.r<n>.json` are what GitHub shows once the n-th was asked for, steps included.
`NOTES.<job>.json` is a job's annotations, refused where there is none, and `ALL.<id>.json` a run's jobs of every attempt.
"""

import json
import os
import subprocess
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from review_helpers import BASH, GH_STUB, GIT, SCRIPTS, code_lines, setUpModule, temp_root  # noqa: F401
from test_pr_checks import SHA, STUB, StubbedChecks, job, page, run

OTHER = "d" * 40
RERUNS = GH_STUB + r"""n=$(cat "$STUB_DIR/reruns" 2> /dev/null || echo 0)
case "$1 $2" in
  "api repos/"*"/attempts/"*) echo "$*" >> "$STUB_CALLS"; cat "$STUB_DIR/ATTEMPT.${2##*/}"; exit ;;
  "api repos/"*"/pulls/7/files"*) echo "$*" >> "$STUB_CALLS"; cat "$STUB_DIR/FILES"; exit ;;
  "api repos/"*"/check-runs/"*"/annotations"*) id="${2#*/check-runs/}"; at="$STUB_DIR/NOTES.${id%%/*}.json"
    [ ! -e "$at" ] || { echo "$*" >> "$STUB_CALLS"; cat "$at"; exit; } ;;
  "api repos/"*"/actions/runs/"*"/jobs?filter=all"*) echo "$*" >> "$STUB_CALLS"; id="${2#*/actions/runs/}"
    cat "$STUB_DIR/ALL.${id%%/*}.json"; exit ;;
  "api repos/"*"/actions/runs/"*"/jobs"*) id="${2#*/actions/runs/}"; at="$STUB_DIR/JOBS.${id%%/*}.r$n.json"
    [ ! -e "$at" ] || { echo "$*" >> "$STUB_CALLS"; cat "$at"; exit; } ;;
  "api repos/"*"/actions/runs?"*)
    [ ! -e "$STUB_DIR/RUNS.r$n.json" ] || { echo "$*" >> "$STUB_CALLS"; cat "$STUB_DIR/RUNS.r$n.json"; exit; } ;;
  "run rerun") echo "$*" >> "$STUB_CALLS"
    case "${STUB_RERUN-}$*" in refused*) echo "HTTP 403: Resource not accessible" >&2; exit 1 ;;
      failed-refused*--failed*) echo "This workflow run cannot be retried" >&2; exit 1 ;; esac
    echo $((n + 1)) > "$STUB_DIR/reruns"; exit ;;
  "issue list") echo "$*" >> "$STUB_CALLS"
    case "$*" in
      *"--label flaky"*) printf '%s' "${STUB_TRACKER-55}" ;;
      *"--state closed"*) cat "$STUB_DIR/CLOSED.json" 2> /dev/null || echo '[]' ;;
      *) [ -z "${STUB_BUGS_EXIT-}" ] || exit "$STUB_BUGS_EXIT"
        cat "$STUB_DIR/BUGS.json" 2> /dev/null || echo '[]' ;;
    esac; exit ;;
  "issue create") printf '%s\n' "$*" >> "$STUB_CALLS"; cat > "$STUB_DIR/filed"
    echo "https://github.com/acme/widgets/issues/77"; exit "${STUB_CREATE_EXIT:-0}" ;;
  "label list") printf '%s\n' bug high code; exit ;;
  "repo view") case "$*" in *visibility*) echo PRIVATE; exit ;; esac ;;
  "api repos/"*"/issues/55/comments?since="*) echo "$*" >> "$STUB_CALLS"
    cat "$STUB_DIR/MET.json" 2> /dev/null || echo '[]'; exit ;;
  "issue comment") printf '%s\n' "$*" >> "$STUB_CALLS"; exit "${STUB_COMMENT_EXIT:-0}" ;;
  "pr view") case "$*" in *mergeable*) ;; *) if [ "$n" = 0 ] && [ -e "$STUB_DIR/moves" ]; then
    if [ -e "$STUB_DIR/asked" ]; then echo "$STUB_MOVED"; exit; fi; : > "$STUB_DIR/asked"; fi ;; esac ;;
esac
""" + STUB.removeprefix(GH_STUB)

NAMED = ["Install the tools", "Run actions/checkout@*", "Post the verdict"]


def step(name, conclusion="success"):
    return {"name": name, "conclusion": conclusion}


def ended(name="workflow-lint", conclusion="cancelled", steps=(), job_id=100):
    return {**job(name, conclusion=conclusion, job_id=job_id), "steps": list(steps)}


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def red_run(attempt=1, conclusion="failure", ago=3600, **more):
    """A run that ended `ago` seconds before now, so a pause measured from its end is over by default."""
    return {
        **run(conclusion=conclusion, **more),
        "run_attempt": attempt,
        "path": ".github/workflows/ci.yml",
        "html_url": "https://github.com/acme/widgets/actions/runs/1",
        "updated_at": stamp(time.time() - ago)}


# The night's first row: the tools' download stood until the job's limit cancelled it, and what follows never ran.
DOWNLOAD = ended(steps=[
    step("Set up job"),
    step("Install the tools", "cancelled"),
    step("Lint", "skipped"),
    step("Post the verdict", "skipped"),
    step("Complete job")])
RED_TEST = ended("unit", "failure", [step("Set up job"), step("Run the suite", "failure")], job_id=101)


def cut_off(*steps):
    """A job whose runner lost GitHub in the middle of the last of `steps`: red, that step still going and the next never begun."""
    *passed, at = steps
    return ended(
        "gates",
        "failure",
        [
            step("Set up job"),
            *map(step, passed),
            {**step(at, None), "status": "in_progress"},
            {**step("Post the verdict", None), "status": "pending"}])


GREEN = {**job("workflow-lint"), "steps": [step("Set up job"), step("Lint")]}


class Reruns(StubbedChecks):
    def setUp(self):
        super().setUp()
        (self.bin / "gh").write_text(RERUNS, encoding="utf-8", newline="\n")
        self.files("src/a.py")
        self.repo = Path(temp_root(self))
        self.git("init", "-q")
        (self.repo / ".harness").mkdir()
        self.config(runner_steps=NAMED)

    def git(self, *argv):
        subprocess.run(
            [GIT, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *argv],
            cwd=self.repo,
            check=True,
            capture_output=True)

    def config(self, **fields):
        """What `main` names; the tree's own copy names every step, which no case may find read."""
        path = self.repo / ".harness" / "config.json"
        path.write_text(json.dumps(fields), encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "x")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        path.write_text(json.dumps({"runner_steps": ["Run the suite", "Lint", "Unnamed"]}), encoding="utf-8")

    def files(self, *paths):
        (self.bin / "FILES").write_text("".join(f"{path}\n" for path in paths), encoding="utf-8", newline="\n")

    def tried(self, *ats):
        """Each later attempt's start, attempt 2 first."""
        for number, at in enumerate(ats, 2):
            (self.bin / f"ATTEMPT.{number}").write_text(f"{int(at)}\n", encoding="utf-8", newline="\n")

    def after(self, reruns, runs, jobs):
        self.put(f"RUNS.r{reruns}", page("workflow_runs", runs))
        for run_id, rows in jobs.items():
            self.put(f"JOBS.{run_id}.r{reruns}", page("jobs", rows))

    def rerun(self, jobs, runs=None, flag="--rerun", **more):
        jobs = jobs if isinstance(jobs, dict) else {1: jobs}
        return self.checks(
            flag,
            runs=runs or [red_run()],
            jobs=jobs,
            cwd=self.repo,
            **{
                "PR_CHECKS_RERUN_PAUSES": "0 0",
                "HARNESS_DISPATCHED": "1",
                "STUB_MOVED": OTHER,
                "PR_CHECKS_WATCH_SECONDS": "600",
                **more})

    def judged(self, shapes):
        """{name: the runner's step each job ended at, or None}, by the helper's own judge and in one call of it."""
        r = subprocess.run(
            [BASH, "-c", '. "$HELPER"; jq -c --argjson named "$(runner_steps)" "$RERUN_JUDGE"\'map(judged($named))\''],
            input=json.dumps(list(shapes.values())),
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.repo,
            env={**os.environ, "HELPER": (SCRIPTS / "gh-checks-rerun.sh").as_posix()})
        self.assertEqual(0, r.returncode, r.stderr)
        return dict(zip(shapes, (each["step"] for each in json.loads(r.stdout)), strict=True))

    def started(self):
        return [line for line in self.called().splitlines() if line.startswith("run rerun")]


class ARerunThatTurnsGreen(Reruns):
    def green_after_one(self):
        self.after(1, [red_run(2, "success")], {1: [GREEN]})


class TheRunnersRedIsRerun(ARerunThatTurnsGreen):
    def test_a_download_cancelled_at_the_limit_is_rerun_and_the_same_wait_goes_on_to_green(self):
        self.green_after_one()
        r = self.rerun([DOWNLOAD])
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(["run rerun 1 --repo acme/widgets --failed"], self.started())
        self.assertEqual([("workflow-lint", "success")], self.rows(r))

    def test_each_shape_of_a_runners_failure_is_one(self):
        shapes = {
            "set up": ended(conclusion="failure", steps=[step("Set up job", "failure")]),
            "an image pull": ended(steps=[step("Set up job"), step("Initialize containers", "cancelled")]),
            "a step named by its opening": ended(
                steps=[step("Run actions/checkout@34e1", "failure")],
                conclusion="failure"),
            "a verdict's post after the checks passed": ended(
                "gates",
                "failure",
                [step("Lint"), step("Post the verdict", "failure")]),
            "no runner took it": ended(steps=[]),
            "cut off in a named step": cut_off("Lint", "Install the tools"),
            "timed out": ended(conclusion="timed_out", steps=[step("Install the tools", "timed_out")]),
        }
        judged = self.judged(shapes)
        for name, at in judged.items():
            with self.subTest(name):
                self.assertIsNotNone(at)
        self.assertEqual("Install the tools", judged["cut off in a named step"])

    def test_a_job_over_the_runners_red_is_no_red_of_its_own_once_its_step_is_named(self):
        # The job that answers for a matrix fails with it, at a step that reads only the others' results.
        over = ended("all", "failure", [step("Every slice passed", "failure")], job_id=102)
        r = self.rerun([DOWNLOAD, over])
        self.assertEqual((1, []), (r.returncode, self.started()))
        self.config(runner_steps=[*NAMED, "Every slice passed"])
        self.green_after_one()
        r = self.rerun([DOWNLOAD, over])
        self.assertEqual(0, r.returncode, r.stderr)

    def test_a_red_status_the_stopped_run_posted_is_rerun_with_it_and_another_runs_is_not(self):
        # A gates job whose fetch failed posts that gate red on the head, and its rerun posts the gate again.
        self.green_after_one()
        red = {"context": "harness-drift", "state": "failure", "target_url": red_run()["html_url"]}
        r = self.rerun([DOWNLOAD], statuses=[red])
        self.assertEqual(["run rerun 1 --repo acme/widgets --failed"], self.started(), r.stderr)
        for url in ({"target_url": red["target_url"] + "2"}, {"target_url": None}, {"target_url": ""}):
            (self.bin / "reruns").unlink(missing_ok=True)
            self.calls.write_text("", encoding="utf-8")
            r = self.rerun([DOWNLOAD], statuses=[{**red, **url}])
            self.assertEqual((1, []), (r.returncode, self.started()), url)
            self.assertIn("harness-drift is failure, and no failed job is it", r.stderr)

    def test_a_red_status_beside_its_runs_own_red_step_stays_the_changes(self):
        red = {"context": "harness-drift", "state": "failure", "target_url": red_run()["html_url"]}
        r = self.rerun([DOWNLOAD, RED_TEST], statuses=[red])
        self.assertEqual((1, []), (r.returncode, self.started()), r.stderr)


class AForksRunAtTheSameHead(ARerunThatTurnsGreen):
    def test_a_forks_newer_run_neither_hides_the_runners_red_nor_is_rerun(self):
        fork = red_run(run_id=2, number=2, conclusion="action_required", head="mallory/widgets")
        self.after(1, [red_run(2, "success"), fork], {1: [GREEN]})
        r = self.rerun({1: [DOWNLOAD], 2: []}, runs=[red_run(), fork])
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(["run rerun 1 --repo acme/widgets --failed"], self.started())


class ARerunIsWrittenDownAndHeldToItsOwnRun(ARerunThatTurnsGreen):
    """What the tracker is told of a rerun, and what a rerun may not touch."""

    def test_it_is_written_on_the_flaky_tracker_and_one_that_fails_costs_nothing(self):
        self.green_after_one()
        r = self.rerun([DOWNLOAD], STUB_COMMENT_EXIT="1")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertIn("not on the flaky tests tracker, #55", r.stderr)
        for kept in (
            "issue comment 55 --repo acme/widgets --body Rerun 1 of 2 for pull request #7 at ccccccc",
            "- workflow-lint cancelled at `Install the tools`, https://github.com/acme/widgets/actions/runs/1"
        ):
            self.assertIn(kept, self.called())
        self.assertIn(
            '(.author.login | ascii_downcase) == ("acme" | ascii_downcase)',
            self.called(),
            "anyone may open an issue of that title")

    def test_a_run_github_reruns_only_whole_is_rerun_whole_where_it_was_cancelled(self):
        self.green_after_one()
        r = self.rerun([DOWNLOAD], runs=[red_run(conclusion="cancelled")], STUB_RERUN="failed-refused")
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual("run rerun 1 --repo acme/widgets", self.started()[-1])

    def test_a_rerun_github_refuses_ends_the_wait_red(self):
        r = self.rerun([DOWNLOAD], STUB_RERUN="refused")
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertIn("GitHub refused to rerun run 1", r.stderr)
        self.assertNotIn("issue comment", self.called())

    def test_a_read_only_the_rerun_makes_that_keeps_failing_ends_the_wait_and_a_wide_pull_request_does_not(self):
        # The checks are read whole on every pass, so their answer must not start this count over.
        (self.bin / "FILES").unlink()
        r = self.rerun([DOWNLOAD], PR_CHECKS_FAILED_READS="3")
        self.assertEqual((3, 3), (r.returncode, self.called().count("pulls/7/files")), r.stderr)
        self.files(*(f"src/{'a' * 60}/{number}.py" for number in range(700)))
        self.green_after_one()
        self.assertEqual(0, self.rerun([DOWNLOAD]).returncode)

    def test_a_plain_watch_and_a_single_read_rerun_nothing(self):
        for flag in (("--watch",), ()):
            r = self.checks(*flag, runs=[red_run()], jobs={1: [DOWNLOAD]}, cwd=self.repo)
            self.assertEqual((1, []), (r.returncode, self.started()))


class AnEditedWorkflowsRunStillGoing(Reruns):
    """A pull request edits one workflow, whose run has not ended as the runner fails another's."""

    EDITED = ".github/workflows/emulator.yml"

    def setUp(self):
        super().setUp()
        self.files(self.EDITED)

    def edited(self, conclusion):
        over = {**red_run(run_id=2, workflow=11, conclusion=conclusion), "path": self.EDITED}
        return over if conclusion else {**over, "status": "in_progress"}

    def both(self, conclusion, jobs, flag="--rerun"):
        """The edited one goes on through the watch's first pass, which lists the runs twice, and then ends so."""
        for listing in (1, 2):
            self.put(f"RUNS.{listing}", page("workflow_runs", [red_run(), self.edited(None)]))
        return self.rerun({1: [DOWNLOAD], 2: jobs}, runs=[red_run(), self.edited(conclusion)], flag=flag)

    def test_it_is_waited_for_and_the_runners_red_is_then_rerun(self):
        self.after(1, [red_run(2, "success"), self.edited("success")], {1: [GREEN], 2: [GREEN]})
        r = self.both("success", [GREEN])
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(["run rerun 1 --repo acme/widgets --failed"], self.started())
        self.assertGreater(self.passes(), 2, "the rerun waited for the edited workflow's run to end")

    def test_its_own_red_once_over_is_the_changes(self):
        r = self.both("failure", [DOWNLOAD])
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([], self.started())
        self.assertIn(
            f"the red is the change's to answer: the pull request changes its workflow, {self.EDITED}",
            r.stderr)
        self.assertGreater(self.passes(), 2, "no answer came before its run had ended")

    def test_a_single_reading_says_pending_and_blames_nobody(self):
        r = self.both("success", [GREEN], flag="--whose")
        self.assertEqual(8, r.returncode, r.stderr)
        self.assertNotIn("the change's to answer", r.stderr)


class WhoseARedIs(Reruns):
    CI, CALLED = ".github/workflows/ci.yml", ".github/workflows/lint.yml"

    def whose(self, jobs, **more):
        r = self.rerun(jobs, flag="--whose", **more)
        self.assertNotIn("run rerun", self.called())
        self.assertNotIn("issue comment", self.called())
        return r.returncode, r.stderr

    def test_the_runners_the_changes_and_a_green_head_are_told_apart_with_nothing_rerun(self):
        code, said = self.whose([DOWNLOAD])
        self.assertEqual(9, code, said)
        self.assertRegex(said, r"(?m)^runner: workflow-lint cancelled at `Install the tools`, https://\S+$")
        self.assertIn(f"workflow: {self.CI}\n", said)
        code, said = self.whose([DOWNLOAD, RED_TEST])
        self.assertEqual(1, code, said)
        self.assertIn("the red is the change's to answer: unit is failure at a step of its own", said)
        self.assertIn(f"workflow: {self.CI}\n", said, "main may have changed it, whoever broke the check")
        self.assertEqual(0, self.whose([GREEN], runs=[red_run(conclusion="success")])[0])

    def test_a_called_workflow_of_this_repository_is_named_and_anothers_is_not(self):
        called = [
            {"path": f"acme/widgets/{self.CALLED}@refs/heads/main"},
            {"path": "other/repo/.github/workflows/x.yml@v1"}]
        code, said = self.whose([DOWNLOAD], runs=[{**red_run(), "referenced_workflows": called}])
        self.assertEqual(9, code, said)
        self.assertEqual(
            [f"workflow: {self.CI}", f"workflow: {self.CALLED}"],
            [text for text in said.splitlines() if text.startswith("workflow: ")])


class ACauseThatRecurs(Reruns):
    TITLE = "A runner's failure recurs: Install the tools"

    def met(self, *prs, step="Install the tools", login="acme", ago=600):
        """The day's reruns on the tracker, one for each pull request of `prs`."""
        self.put(
            "MET",
            [{
                "user": {"login": login},
                "created_at": stamp(time.time() - ago),
                "body":
                f"Rerun 1 of 2 for pull request #{pr} at ccccccc, by `/ship`: x\n\n"
                f"- lint cancelled at `{step}`, https://github.com/acme/widgets/actions/runs/{pr}"} for pr in prs])

    def issue(self, login="acme", **fields):
        return {"title": self.TITLE, "author": {"login": login}, **fields}

    def test_a_strangers_issue_under_the_title_is_neither_the_cause_nor_its_close(self):
        self.met(7, 8, 9)
        self.put("BUGS", [self.issue("mallory", number=66)])
        self.put("CLOSED", [self.issue("mallory", closedAt=stamp(time.time() - 60))])
        self.assertEqual("77", self.asked().stdout.strip())
        self.assertEqual(1, len(self.filed()))

    def asked(self, **more):
        """`cause_issue` alone on the download's red, with no wait around it."""
        self.calls.write_text("", encoding="utf-8")
        red = [{"url": "u", "jobs": [{"name": "lint", "conclusion": "cancelled", "step": "Install the tools"}]}]
        r = subprocess.run(
            [
                BASH,
                "-o",
                "pipefail",
                "-c",
                '. "$HERE/gh-read-bound.sh"; . "$HERE/gh-checks-rerun.sh"; cause_issue acme/widgets "$1"',
                "_",
                json.dumps(red)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.repo,
            env={
                **os.environ,
                "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
                "GH_READ_PAUSES": "",
                "HERE": SCRIPTS.as_posix(),
                "STUB_DIR": self.bin.as_posix(),
                "HARNESS_DISPATCHED": "1",
                "STUB_CALLS": self.calls.as_posix(),
                **more})
        self.assertEqual(0, r.returncode, r.stderr)
        return r

    def one_rerun(self, **more):
        self.after(1, [red_run(2, "success")], {1: [GREEN]})
        r = self.rerun([DOWNLOAD], **more)
        self.assertEqual(0, r.returncode, r.stderr)
        return r

    def filed(self):
        return [line for line in self.called().splitlines() if line.startswith("issue create")]

    def test_three_reruns_in_a_day_file_one_issue_at_high_that_names_each(self):
        self.met(7, 8, 9)
        r = self.one_rerun()
        self.assertIn("filed #77: the runner failed at `Install the tools` 3 times in a day", r.stderr)
        self.assertEqual(1, len(self.filed()))
        for kept in (f"--title {self.TITLE} ", "--label bug", "--label high", "--label code"):
            self.assertIn(kept, self.filed()[0])
        body = (self.bin / "filed").read_text(encoding="utf-8")
        for pr in (7, 8, 9):
            self.assertIn(
                f"- lint cancelled at `Install the tools`, https://github.com/acme/widgets/actions/runs/{pr}, "
                f"for #{pr}",
                body)

    def test_fewer_another_step_a_strangers_or_those_before_a_close_file_nothing(self):
        for name, more in {
            "two": {"prs": (7, 8)},
            "another step": {"step": "Set up job"},
            "a stranger's": {"login": "x"},
            "a day ago": {"ago": 90000}
        }.items():
            with self.subTest(name):
                self.met(*more.pop("prs", (7, 8, 9)), **more)
                self.asked()
                self.assertEqual([], self.filed())
        self.met(7, 8, 9)
        self.put("CLOSED", [self.issue(closedAt=stamp(time.time() - 60))])
        self.asked()
        self.assertEqual([], self.filed(), "the closed issue answered these")

    def test_past_the_tries_the_line_names_the_causes_open_issue_and_files_no_second(self):
        now = time.time()
        self.tried(now - 4000, now - 2000)
        self.met(7, 8, 9)
        self.put("BUGS", [self.issue(number=70), self.issue(number=3, title=self.TITLE + " x")])
        r = self.rerun([DOWNLOAD], runs=[red_run(3)])
        self.assertEqual((9, []), (r.returncode, self.filed()), r.stderr)
        self.assertRegex(r.stderr, rf"(?m)^runner: .*, after 2 reruns of {SHA}; its cause is #70$")

    def test_a_count_or_a_filing_that_fails_costs_the_wait_nothing(self):
        self.met(7, 8, 9)
        self.assertIn("could not be read whole", self.asked(STUB_BUGS_EXIT="1").stderr)
        self.assertIn("no issue could be filed for it", self.asked(STUB_CREATE_EXIT="1").stderr)
        (self.bin / "MET.json").write_text("<html>", encoding="utf-8")
        self.assertIn("did not arrive whole", self.asked().stderr)

    def test_the_title_is_the_one_a_night_puts_first(self):
        import dispatch_board
        text = (SCRIPTS / "gh-checks-rerun.sh").read_text(encoding="utf-8")
        self.assertIn(f'RECURS_TITLE="{dispatch_board.RUNNER_RECURS}"\n', text)
        self.assertGreater(
            int(text.split("RECURS_TIMES=")[1].split()[0]),
            int(text.split("RERUN_TRIES=")[1].split()[0]),
            "one head's reruns alone make no issue")


class TheChangesRedIsNot(Reruns):
    def refused(self, jobs, **more):
        r = self.rerun(jobs, **more)
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertEqual([], self.started())
        self.assertIn("the red is the change's to answer: ", r.stderr)
        return r

    def test_a_red_test_beside_a_cancelled_download_stays_a_red(self):
        for jobs in ([DOWNLOAD, RED_TEST], [RED_TEST, DOWNLOAD]):
            r = self.refused(jobs)
            self.assertIn("unit is failure at a step of its own", r.stderr)
            self.assertIn(("unit", "failure"), self.rows(r))

    def test_a_red_test_in_another_run_or_in_one_still_going_stays_a_red(self):
        other = {**red_run(run_id=2, workflow=11), "id": 2}
        self.refused({1: [DOWNLOAD], 2: [RED_TEST]}, runs=[red_run(), other])
        going = {**other, "status": "in_progress", "conclusion": None}
        self.refused({1: [DOWNLOAD], 2: [RED_TEST]}, runs=[red_run(), going])

    def test_a_step_the_target_does_not_name_counts_as_the_changes(self):
        shapes = {
            "failed": [step("Set up job"), step("Unnamed", "failure")],
            "cancelled at the limit in a test": [step("Install the tools"), step("Run the suite", "cancelled")],
            "a red step after a fetch that failed": [step("Install the tools", "failure"), step("Lint", "failure")],
            "a service that crashed as a test started it": [
                step("Set up job"),
                step("Run the suite", "failure"),
                step("Post the verdict", "failure")],
            "red with every step passed": [step("Set up job"), step("Lint")],
        }
        shapes = {name: ended(conclusion="failure", steps=steps) for name, steps in shapes.items()}
        # The named step after it never began, so it is not the one the job ended at.
        shapes["cut off in a test"] = cut_off("Install the tools", "Run the suite")
        red = cut_off("Install the tools")
        shapes["a red step before the one cut off"] = {**red, "steps": [step("Lint", "failure"), *red["steps"]]}
        for name, at in self.judged(shapes).items():
            with self.subTest(name):
                self.assertIsNone(at)
        self.refused([shapes["a service that crashed as a test started it"]])

    def test_a_pull_request_that_changes_the_workflow_answers_for_its_red(self):
        self.files("docs/a.md", ".github/workflows/ci.yml")
        self.assertIn("changes its workflow, .github/workflows/ci.yml", self.refused([DOWNLOAD]).stderr)
        self.files(".github/workflows/lint.yml")
        called = {
            **red_run(),
            "referenced_workflows": [{"path": "acme/widgets/.github/workflows/lint.yml@refs/heads/x"}]}
        self.refused([DOWNLOAD], runs=[called])

    def test_a_red_status_and_a_run_that_never_started_are_its_own(self):
        self.put(
            "CHECKS",
            page(
                "check_runs",
                [{
                    "id": 9,
                    "name": "scan",
                    "status": "completed",
                    "conclusion": "failure",
                    "started_at": stamp(1),
                    "completed_at": stamp(2),
                    "app": {"slug": "scanner"}}]))
        self.assertIn("scan is failure, and no failed job is it", self.refused([DOWNLOAD]).stderr)
        (self.bin / "CHECKS.json").unlink()
        self.refused([], runs=[red_run(conclusion="startup_failure")])

    def test_with_no_step_named_on_main_only_github_s_own_are_the_runners(self):
        self.config(repo="acme/widgets")
        self.refused([DOWNLOAD])
        self.after(1, [red_run(2, "success")], {1: [GREEN]})
        self.assertEqual(0, self.rerun([ended(steps=[step("Set up job", "cancelled")])]).returncode)


class AJobCutOffAtItsTimeLimit(Reruns):
    """A slow machine is stopped at whatever step it has come to, so GitHub's annotation tells it and not the step."""

    LIMIT = "The job has exceeded the maximum execution time of 45m0s"
    STOPPED = "The operation was canceled."
    SECOND = "build is cut off at its time limit, the second cut on this head after "

    def cut(self, job_id=200, name="build", said=LIMIT, attempt=1, steps=()):
        """A job cancelled in its build, as blueprint-backend's 164635404481 was, and GitHub's two annotations of one."""
        if said:
            self.put(f"NOTES.{job_id}", [{"message": text} for text in (said, self.STOPPED)])
        steps = steps or [step("Set up job"), step("Build", "cancelled"), step("Run the suite", "skipped")]
        return {**ended(name, steps=steps, job_id=job_id), "run_attempt": attempt}

    def refused(self, why, jobs, **more):
        r = self.rerun(jobs, **more)
        self.assertEqual((1, []), (r.returncode, self.started()), r.stderr)
        self.assertIn(f"the red is the change's to answer: {why}", r.stderr)
        return r

    def test_the_first_is_rerun_and_written_down_as_a_cut_that_counts_toward_no_cause(self):
        self.after(1, [red_run(2, "success")], {1: [GREEN]})
        r = self.rerun([self.cut()])
        self.assertEqual(0, r.returncode, r.stderr)
        self.assertEqual(["run rerun 1 --repo acme/widgets --failed"], self.started())
        said = "- build cut off at its time limit in `Build`, https://github.com/acme/widgets/actions/runs/1"
        self.assertIn(said, self.called())
        self.assertNotIn("--label bug", self.called(), "a change that hangs would file a runner's cause")

    def test_one_a_person_or_a_newer_run_cancelled_is_the_changes(self):
        for said in (self.STOPPED, "Canceling since a higher priority waiting request for ci-7 exists"):
            with self.subTest(said):
                self.refused("build is cancelled at a step of its own\n", [self.cut(said=said)])
        self.refused(
            "stopped is cancelled at a step of its own\n",
            [self.cut(), self.cut(201, "stopped", self.STOPPED)])

    def test_a_token_that_may_not_read_the_annotation_leaves_it_the_changes_and_says_so(self):
        self.refused(
            "build is cancelled at a step of its own, and this token may not read whether its time limit did it",
            [self.cut(said=None)])

    def test_an_annotation_read_that_fails_is_no_verdict(self):
        jobs = [self.cut()]
        self.put("NOTES.200", "<html>")
        r = self.rerun(jobs, PR_CHECKS_FAILED_READS="2")
        self.assertEqual((3, []), (r.returncode, self.started()), r.stderr)
        self.assertIn("the annotations of job 200 did not arrive as the JSON expected", r.stderr)

    def test_a_step_that_failed_before_the_cut_is_the_changes_and_asks_nothing_more(self):
        steps = [step("Lint", "failure"), step("Build", "cancelled")]
        self.refused("build is cancelled at a step of its own\n", [self.cut(steps=steps)])
        self.assertNotIn("annotations", self.called())

    def test_a_change_that_hangs_is_handed_back_after_one_more_run(self):
        self.tried(time.time() - 2000)
        first, second = self.cut(), self.cut(300, attempt=2)
        self.after(1, [red_run(2)], {1: [second]})
        self.put("ALL.1", page("jobs", [first, second]))
        r = self.rerun([first])
        self.assertEqual((1, 1), (r.returncode, len(self.started())), r.stderr)
        self.assertIn(f"the red is the change's to answer: {self.SECOND}build\n", r.stderr)

    def test_a_cut_of_another_job_or_of_a_run_a_newer_replaced_is_before_it_too(self):
        now = self.cut(300, attempt=2)
        self.put("ALL.1", page("jobs", [self.cut(name="e2e"), now]))
        self.refused(f"{self.SECOND}e2e\n", [now], runs=[red_run(2)])
        now = self.cut(300)
        self.put("ALL.3", page("jobs", [self.cut(name="e2e")]))
        for attempt, conclusion in ((1, "cancelled"), (2, "success")):
            with self.subTest(conclusion):
                old = {**red_run(attempt, conclusion), "id": 3, "run_number": 0}
                self.refused(f"{self.SECOND}e2e\n", [now], runs=[red_run(), old])

    def test_what_else_stopped_an_earlier_attempt_leaves_the_cut_the_first_within_the_heads_tries(self):
        now = time.time()
        cut = self.cut(300, attempt=3)
        for earlier in (DOWNLOAD, RED_TEST, self.cut(said=self.STOPPED)):
            with self.subTest(earlier["name"]):
                self.put("ALL.1", page("jobs", [{**earlier, "run_attempt": 1}, cut]))
                self.tried(now - 4000, now - 2000)
                r = self.rerun([cut], runs=[red_run(3)])
                self.assertEqual((9, []), (r.returncode, self.started()), r.stderr)
                self.assertRegex(r.stderr, rf"(?m)^runner: build cut off at its time limit in `Build`, .* of {SHA}$")

    def test_two_cut_at_once_are_one_first_cut(self):
        self.after(1, [red_run(2, "success")], {1: [GREEN]})
        r = self.rerun([self.cut(), self.cut(201, "e2e")])
        self.assertEqual((0, 1), (r.returncode, len(self.started())), r.stderr)


class TwoAHeadWhoeverAsks(Reruns):
    def test_past_two_the_wait_ends_on_nine_and_a_line_that_says_the_runner(self):
        now = time.time()
        self.after(1, [red_run(2)], {1: [DOWNLOAD]})
        self.after(2, [red_run(3)], {1: [DOWNLOAD]})
        self.tried(now - 4000, now - 2000)
        r = self.rerun([DOWNLOAD])
        self.assertEqual(9, r.returncode, r.stderr)
        self.assertEqual(2, len(self.started()))
        self.assertEqual(
            f"runner: workflow-lint cancelled at `Install the tools`, "
            f"https://github.com/acme/widgets/actions/runs/1, after 2 reruns of {SHA}",
            next(line for line in r.stderr.splitlines() if line.startswith("runner:")))
        self.assertEqual([("workflow-lint", "cancelled")], self.rows(r))

    def test_a_try_another_caller_made_counts_and_runs_started_together_are_one(self):
        now = time.time()
        self.tried(now - 4000, now - 2000)
        r = self.rerun([DOWNLOAD], runs=[red_run(3)])
        self.assertEqual((9, []), (r.returncode, self.started()), r.stderr)
        # Two runs one try started, and an earlier run of the same workflow that a newer replaced.
        self.tried(now - 4000)
        self.after(1, [red_run(3, "success")], {1: [GREEN]})
        old = {**red_run(2), "id": 3, "run_number": 0}
        r = self.rerun([DOWNLOAD], runs=[red_run(2), old])
        self.assertEqual((0, 1), (r.returncode, len(self.started())), r.stderr)
        self.assertIn("try 2 of 2", r.stderr)

    def test_the_pause_is_counted_from_the_runs_end_and_no_try_starts_without_time_for_it(self):
        r = self.rerun(
            [DOWNLOAD],
            runs=[red_run(ago=0)],
            PR_CHECKS_RERUN_PAUSES="300 600",
            PR_CHECKS_WATCH_SECONDS="60")
        self.assertEqual((8, []), (r.returncode, self.started()), r.stderr)
        self.assertIn("no time is left to rerun it", r.stderr)
        self.after(1, [red_run(2, "success")], {1: [GREEN]})
        r = self.rerun([DOWNLOAD], PR_CHECKS_RERUN_PAUSES="300 600")
        self.assertEqual((0, 1), (r.returncode, len(self.started())), r.stderr)

    def test_a_head_that_moved_meanwhile_is_not_rerun(self):
        (self.bin / "moves").touch()
        r = self.rerun([DOWNLOAD])
        self.assertEqual((8, []), (r.returncode, self.started()), r.stderr)
        self.assertIn(f"moved from {SHA} to {OTHER}", r.stderr)

    def test_the_pauses_fit_under_the_end_of_a_wait_that_outlived_its_runs(self):
        import hang_watch
        code = "\n".join(code_lines((SCRIPTS / "gh-checks-rerun.sh").read_text(encoding="utf-8")))
        pauses = [int(n) for n in code.split("PR_CHECKS_RERUN_PAUSES:-")[1].split("}")[0].split()]
        self.assertLess(int(code.split("RERUN_APART=")[1].split()[0]), min(pauses))
        self.assertLessEqual(max(pauses) + 120, hang_watch.CHECKS_OVER)


if __name__ == "__main__":
    unittest.main()
