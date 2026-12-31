"""`main-red/retry.sh` where a newer push run is green: which reds on the issue it answers for.

Apart from `test_main_red_retry.py`, whose simulator it runs on, so that CI runs the two at once.
"""

import unittest

from harness_sync.tests.test_main_red_retry import BOT, RED_AT, Simulated, issue, run


class ANewerGreenPushRunCloses(Simulated):
    """The issue's push run, 41, is red at a pull the target names, and run 50 is a newer push's, green in every job."""
    PULL = {
        "name": "smoke (published images)",
        "conclusion": "cancelled",
        "steps": [
            {"name": "Pull the images", "conclusion": "cancelled"},
            {"name": "Run the suite", "conclusion": "skipped"}]}
    TEST = {
        "name": "unit",
        "conclusion": "failure",
        "steps": [{"name": "Set up job", "conclusion": "success"}, {"name": "Run the suite", "conclusion": "failure"}]}
    GREEN = [{
        "name": name,
        "conclusion": "success",
        "steps": [
            {"name": step, "conclusion": "success"} for step in ("Set up job", "Pull the images", "Run the suite")]}
        for name in ("smoke (published images)", "unit")]
    FILING = {"name": "main-red", "conclusion": "skipped", "steps": []}
    AGAIN = "Red again at bbb222 on attempt 2: https://github.com/o/r/actions/runs/45"

    def look(self, red=None, green=None, runs=(), jobs=None, comments=(), **more) -> dict:
        written = [{"user": BOT, "created_at": "2027-01-15T08:00:01Z", "body": body} for body in comments]
        return self.start(
            runs=[run(50, "success", 1, "def456"), *runs, run()],
            comments=written,
            jobs_of={"41": red or [self.PULL], "50": green or [*self.GREEN, self.FILING], **(jobs or {})},
            **more)

    def test_a_cancelled_fetch_followed_by_a_green_push_run_is_closed_with_its_cause(self) -> None:
        left = self.look()
        self.assertEqual((0, []), (left["exit"], left["reruns"]), left["out"])
        self.assertTrue(left["closed"].startswith("Cause: "), left["out"])
        for part in (
            "`smoke (published images)` (cancelled) at `Pull the images`",
            "abc123",
            "def456",
            "https://github.com/o/r/actions/runs/41",
            "https://github.com/o/r/actions/runs/50"
        ):
            self.assertIn(part, left["closed"].splitlines()[0])
        self.assertTrue(left["closed"].endswith("Commented by .github/main-red/retry.sh."))

    def test_a_failed_test_followed_by_a_green_run_is_a_persons(self) -> None:
        for name, more in {
            "alone": {"red": [self.TEST]},
            "beside a cancelled pull": {"red": [self.PULL, self.TEST]},
            "in an earlier attempt": {"earlier_jobs": {"41": [self.TEST]}},
            "in a red push run between": {"runs": [run(45, sha="bbb222")], "jobs": {"45": [self.TEST]}},
            "in a run the issue names, green since": {
                "runs": [run(45, "success", 3, "bbb222")],
                "comments": [self.AGAIN],
                "earlier_jobs": {"45": [self.TEST]},
                "jobs": {"45": self.GREEN}}
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.look(**more))

    def test_every_red_push_run_between_is_judged_and_named(self) -> None:
        left = self.look(runs=[run(45, sha="bbb222")], jobs={"45": [self.PULL]}, comments=[self.AGAIN])
        self.assertIn("runs/41", left["closed"], left["out"])
        self.assertIn("runs/45", left["closed"])

    def test_a_green_that_does_not_answer_for_the_red_closes_nothing(self) -> None:
        skipped = [{**self.GREEN[0], "conclusion": "skipped"}, self.GREEN[1]]
        for name, more in {
            "the red job skipped": {"green": skipped},
            "the red job gone": {"green": self.GREEN[1:]},
            "another job red": {"green": [*self.GREEN, {**self.TEST, "name": "lint"}]},
            "a commit without the red one's": {"compare": "diverged"},
            "an older commit": {"compare": "behind"},
            "a red nightly beside it": {"runs": [run(49, event="schedule")]},
            "another workflow's red on the issue": {
                "runs": [run(45, sha="bbb222", workflow=8)],
                "comments": [self.AGAIN],
                "jobs": {"45": [self.PULL]}},
            "one it closed so before and a person reopened": {
                "reason": "REOPENED",
                "comments": ["Cause: x\n\nCommented by .github/main-red/retry.sh."]},
            "one a green try closed before and a person reopened": {
                "reason": "REOPENED",
                "comments": ["The failed jobs passed on the same commit after 1 of 3 tries: x\n\n"
                             "Commented by .github/main-red/retry.sh."]}
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.look(**more))

    def publish(self, conclusion: str, **steps: str | None) -> dict:
        """A job that publishes an image where its filter says so, each step ended as given and the others in success."""
        names = {
            "setup": "Set up job",
            "scan": "Scan",
            "pull": "Pull the base",
            "push": "Push the image",
            "logs": "Keep the logs"}
        return {
            "name": "publish",
            "conclusion": conclusion,
            "steps": [
                {"name": name, "conclusion": steps.get(key, "success")} for key, name in names.items()]}

    def test_a_green_job_that_skipped_what_the_red_one_left_undone_closes_nothing(self) -> None:
        red = self.publish("failure", pull="failure", push="skipped")
        lost = self.publish("failure", pull=None, push=None, logs=None)
        no_setup = {**red, "steps": [{"name": "Set up job", "conclusion": "failure"}]}
        no_push = self.publish("success", push="skipped")
        renamed = self.publish("success")
        renamed["steps"][3] = {"name": "Push the images", "conclusion": "success"}
        for name, jobs in {
            "the step never reached": ([red], no_push),
            "the red step": ([red], self.publish("success", pull="skipped")),
            "a step of another name": ([red], renamed),
            "a step the lost runner left": ([lost], no_push),
            "a job red before its steps": ([no_setup], no_push),
            "a job no runner took": ([{**red, "steps": []}], no_push),
            "beside a red job done over": ([self.PULL, red], no_push)
        }.items():
            with self.subTest(name):
                left = self.look(red=jobs[0], green=[*self.GREEN, jobs[1], self.FILING])
                self.assert_nothing_done(left)
                self.assertIn("`publish` of run 41", left["out"])

    def test_a_green_job_that_did_what_the_red_one_left_undone_closes(self) -> None:
        red = self.publish("failure", scan="skipped", pull="failure", push="skipped")
        for name, jobs in {
            "every step": (red, self.publish("success")),
            "but one the red job skipped before": (red, self.publish("success", scan="skipped")),
            "but one the red job did after": (red, self.publish("success", logs="skipped")),
            "of a job no runner took": ({**red, "steps": []}, self.publish("success"))
        }.items():
            with self.subTest(name):
                left = self.look(red=[jobs[0]], green=[jobs[1], self.FILING])
                self.assertIn("Cause: ", left["closed"], left["out"])

    def test_an_earlier_attempts_red_job_is_held_to_its_own_steps(self) -> None:
        red = self.publish("failure", pull="failure", push="skipped")
        left = self.look(
            red=[self.PULL],
            earlier_jobs={"41": [red]},
            green=[*self.GREEN, self.publish("success", push="skipped")])
        self.assert_nothing_done(left)

    # The forms the targets' workflows write a job in: a need alone, in a flow list and in a block list, a folded name, a
    # matrix with a name and with none, a called workflow, and a condition that runs whatever its needs ended on.
    WORKFLOW = """\
name: CI
on:
  push:
env:
  needs: nothing
jobs:
  # The pull is here.
  smoke:
    name: smoke (published images)
    steps:
      - name: Pull the images
        run: |
          needs: unit
  unit:
    steps: []
  gate:
    needs: [smoke, "unit"]  # both
    if: ${{ needs.unit.result == 'success' }}
  publish:
    needs:
      - gate
    strategy: {matrix: {image: [a, b]}}
  sign:
    name: >-
      sign (${{ matrix.os }}${{
      matrix.slice && format(', slice {0}', matrix.slice) || '' }})
    needs: publish
    if: always() && needs.publish.result == 'success'
  preview:
    name: 'preview (${{ matrix.image }})'
    needs: gate
    if: github.ref != 'refs/heads/main'
  deploy:
    needs: gate
    uses: ./.github/workflows/deploy.yml
  lint:
    needs: unit
    if: needs.unit.outputs.lint != 'false'
  check:
    name: check / ${{ matrix.os }}
    needs: gate
  pack:
    needs: smoke
    if: ${{ !failure() && !cancelled() }}
  main-red:
    needs: [smoke, unit, gate]
    if: always() && github.run_attempt != '1'
"""

    def job(self, name: str, conclusion: str = "skipped") -> dict:
        return {"name": name, "conclusion": conclusion, "steps": []}

    def cut(
        self,
        red: tuple = (),
        green: tuple = (),
        before: tuple | None = (),
        older: tuple = (),
        unit: str = "success",
        **more
    ) -> dict:
        """The pull is red in run 41, `red` is skipped there, and the newer run 50 and the earlier green runs 30, none
        where None, and 29 list `green`, `before` and `older`, a name alone being skipped."""
        def rows(names: tuple) -> list[dict]:
            return [self.job(name) if isinstance(name, str) else self.job(*name) for name in names]

        return self.look(
            red=[self.PULL, self.job("unit", unit), *rows(red)],
            green=[*self.GREEN, *rows(green)],
            runs=[] if before is None else [run(n, "success", 1, "aaa111") for n in (30, 29)],
            jobs={"30": [*self.GREEN, *rows(before or ())], "29": [*self.GREEN, *rows(older)]},
            workflow_at={"abc123": self.WORKFLOW},
            **more)

    def test_a_job_the_red_run_cut_off_and_the_green_one_did_not_do_closes_nothing(self) -> None:
        did, long = "success", "publish (b, src/Services/Notifications/Notifications.Wor..."
        for name, held, case in (
            ("a job behind the red one", "gate", {"red": ("gate",), "green": ("gate",), "before": (("gate", did),)}),
            (
                "a matrix two jobs behind it, skipped whole",
                "publish",
                {
                    "red": ("gate", "publish"),
                    "green": (("gate", did), "publish"),
                    "before": (("gate", did), ("publish (a)", did), (long, did))}),
            (
                "one whose condition asks what its need ended on",
                "sign",
                {
                    "red": ("sign (${{ matrix.os }}${{ matrix.slice }})",),
                    "green": ("sign (${{ matrix.os }}${{ matrix.slice }})",),
                    "before": (("sign (linux, slice 1)", did),)}),
            (
                "one whose condition asks for no failure",
                "pack",
                {
                    "red": ("pack",),
                    "green": ("pack",),
                    "before": (("pack", did),)}),
            (
                "a called workflow",
                "deploy",
                {
                    "red": ("deploy",),
                    "green": ("deploy",),
                    "before": (("deploy / roll out", did),)}),
            (
                "a job of a called workflow",
                "deploy / roll out",
                {
                    "red": ("deploy",),
                    "green": (("deploy / plan", did), "deploy / roll out"),
                    "before": (("deploy / plan", did), ("deploy / roll out", did))}),
            (
                "a matrix of a called workflow, skipped whole",
                "deploy / roll out",
                {
                    "red": ("deploy",),
                    "green": (("deploy / plan", did), "deploy / roll out"),
                    "before": (("deploy / plan", did), "deploy / roll out"),
                    "older": (("deploy / roll out (a)", did),)}),
            (
                "a named matrix of a called workflow, skipped whole",
                "deploy / push (${{ matrix.os }})",
                {
                    "red": ("deploy",),
                    "green": (("deploy / plan", did), "deploy / push (${{ matrix.os }})"),
                    "before": (("deploy / plan", did), "deploy / push (${{ matrix.os }})"),
                    "older": (("deploy / push (linux)", did),)}),
            (
                "a matrix whose own name holds a slash",
                "check",
                {
                    "red": ("check / ${{ matrix.os }}",),
                    "green": ("check / ${{ matrix.os }}",),
                    "before": ("check / ${{ matrix.os }}",),
                    "older": (("check / linux", did),)}),
            ("a job the newer run has not", "gate", {"red": ("gate",), "before": (("gate", did),)}),
            ("a job no earlier green run lists", "gate", {"red": ("gate",), "green": ("gate",)}),
            ("a job with no earlier green run at all", "gate", {"red": ("gate",), "green": ("gate",), "before": None}),
            (
                "beside a job skipped on every push",
                "publish",
                {
                    "red": ("preview (${{ matrix.image }})", "publish"),
                    "green": ("preview (${{ matrix.image }})", "publish"),
                    "before": ("preview (${{ matrix.image }})", ("publish (a)", did))}),
        ):
            with self.subTest(name):
                left = self.cut(**case)
                self.assert_nothing_done(left)
                self.assertIn(f"run 41 cut off `{held}`, and run 50 did not do it", left["out"])

    def test_a_job_the_red_run_cut_off_and_the_green_one_did_closes(self) -> None:
        left = self.cut(
            red=("gate", "publish", "deploy"),
            before=None,
            green=(
                ("gate", "success"),
                ("publish (a)", "success"),
                ("publish (b)", "success"),
                ("deploy / roll out", "success")))
        self.assertIn("Cause: ", left["closed"], left["out"])

    def test_a_job_its_own_condition_skipped_holds_nothing(self) -> None:
        preview = "preview (${{ matrix.image }})"
        for name, case in {
            "on every push, behind the red job": {"red": (preview,), "green": (preview,), "before": (preview,)},
            "on every push, beside a job of the same called workflow": {
                "red": ("deploy",),
                "green": (("deploy / plan", "success"), "deploy / ${{ matrix.os }}"),
                "before": (("deploy / plan", "success"), "deploy / ${{ matrix.os }}")},
            "behind no red job, though an earlier push ran it": {
                "red": ("lint",),
                "green": ("lint",),
                "before": (("lint", "success"),)},
            "whatever its needs ended on, as a filing job is": {
                "red": ("main-red",),
                "green": ("main-red",),
                "before": (("main-red", "success"),)}}.items():
            with self.subTest(name):
                left = self.cut(**case)
                self.assertIn("Cause: ", left["closed"], left["out"])

    def test_each_red_push_run_is_held_to_the_jobs_it_cut_off_itself(self) -> None:
        lost = {**self.PULL, "name": "unit", "steps": []}
        runs = [run(45, sha="bbb222"), run(30, "success", 1, "aaa111")]
        lint = [self.job("lint")]
        left = self.look(
            red=[self.PULL, self.job("unit", "success"), *lint],
            green=[*self.GREEN, *lint],
            runs=runs,
            jobs={"45": [lost, *lint], "30": [*self.GREEN, self.job("lint", "success")]},
            workflow_at={"abc123": self.WORKFLOW, "bbb222": self.WORKFLOW})
        self.assert_nothing_done(left)
        self.assertIn("run 45 cut off `lint`", left["out"])

    def test_an_unread_workflow_file_or_earlier_run_closes_nothing_and_is_red(self) -> None:
        case = {"red": ("gate",), "green": ("gate",), "before": ("gate",)}
        for name, more in {
            "the file": {"fail": ["api repos/o/r/contents/.github/workflows"]},
            "the earlier run": {"fail": ["api repos/o/r/actions/runs/30/jobs"]},
            "the list of earlier runs": {
                "fail": ["api repos/o/r/actions/workflows/9/runs?branch=main&event=push&status=success"]}
        }.items():
            with self.subTest(name):
                self.assert_nothing_done(self.cut(**case, **more), code=1)
        self.assertIn("Cause: ", self.cut(**case)["closed"])

    def test_a_scheduled_runs_issue_is_not_closed_by_another_run(self) -> None:
        nightly = [run(50, "success", 1, "def456", event="schedule"), run(event="schedule")]
        self.assert_nothing_done(self.start(runs=nightly, jobs_of={"41": [self.PULL], "50": self.GREEN}))

    def test_a_push_run_still_going_between_is_waited_for(self) -> None:
        self.assert_nothing_done(self.look(runs=[run(45, sha="bbb222", ends=RED_AT + 60)]))

    def test_the_tries_do_not_stand_in_the_way(self) -> None:
        spent = self.spent()
        left = self.start(
            state=spent,
            runs=[run(50, "success", 1, "def456", spent["now"]), *spent["runs"]],
            jobs_of={"50": [*self.GREEN, {**self.GREEN[0], "name": "build"}]})
        self.assertIn("Cause: ", left["closed"], left["out"])

    def test_a_failed_read_closes_nothing_and_is_red(self) -> None:
        for failing in (
            "api repos/o/r/compare",
            "api repos/o/r/actions/runs/50/jobs",
            "api repos/o/r/contents",
            "api repos/o/r/actions/runs/41/jobs"
        ):
            with self.subTest(failing):
                self.assert_nothing_done(self.look(fail=[failing]), code=1)


if __name__ == "__main__":
    unittest.main()
