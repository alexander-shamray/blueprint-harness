"""The payload's cache cleanup: on a closed pull request one job deletes that pull request's merge-ref caches, and on a
push to `main` another deletes each cache there a newer version of itself replaced. Each holds `actions: write` and
nothing else, and neither checks anything out, so the grant reaches no code a pull request wrote. The steps run here as
written, under bash with `gh` stubbed and the real `jq`."""

import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness_sync.tests.test_gate_workflows import (
    WORKFLOWS,
    job_of,
    jobs_of,
    overflowing,
    permissions_of,
    pull_request_types,
    run_block,
    run_step,
    runs_on,
    steps_of)

CLEANUP = WORKFLOWS / "cache-cleanup.yml"
NOW = datetime.now(timezone.utc).replace(microsecond=0)
TEXT = CLEANUP.read_text(encoding="utf-8")
# Records each call, answers `cache list` with $CACHES and fails the delete of $FAIL_ID.
GH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$GH_LOG"
if [ "$1 $2" = "cache list" ]; then printf '%s' "$CACHES"; fi
if [ "$1 $2" = "cache delete" ] && [ "${3%$'\\r'}" = "${FAIL_ID:-}" ]; then exit 1; fi
"""


def stubbed(script: str, env: dict[str, str]) -> tuple[int, str, list[str]]:
    """A step's script with `gh` stubbed: its exit, its output and each `gh` call, by argument line."""
    if shutil.which("jq") is None:
        raise RuntimeError("the step runs jq")  # not a skip: a skip passes unrun
    with tempfile.TemporaryDirectory() as directory:
        stub = Path(directory) / "gh"
        stub.write_text(GH_STUB, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
        log = Path(directory) / "gh.log"
        log.write_text("", encoding="utf-8")
        code, output, _ = run_step(
            script,
            {**env, "GH_LOG": log.as_posix(), "PATH": directory + os.pathsep + os.environ.get("PATH", "")})
        # jq on Windows ends each line it prints with a carriage return; the runner's does not.
        calls = [line.replace("\r", "") for line in log.read_text(encoding="utf-8").splitlines()]
        return code, output, calls


def ago(hours: float, fraction: str = "") -> str:
    """A time `hours` before the run, as the cache API prints one: the step compares against its own clock."""
    stamp = (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")
    return f"{stamp}.{fraction}Z" if fraction else f"{stamp}Z"


def cache(id_: int, key: str, created: str, accessed: str, version: str = "v1") -> dict[str, object]:
    return {"id": id_, "key": key, "version": version, "createdAt": created, "lastAccessedAt": accessed}


class TheTriggersAndGrants(unittest.TestCase):
    def test_a_closed_pull_request_and_a_push_to_main_start_it(self) -> None:
        self.assertEqual(("closed",), pull_request_types(TEXT))
        self.assertRegex(TEXT, r"(?m)^  push:\n    branches: \[main\]$")
        self.assertEqual(["closed-pull-request", "superseded"], jobs_of(TEXT))
        self.assertIn("github.event_name == 'pull_request'", job_of(TEXT, "closed-pull-request"))
        self.assertIn("github.event_name == 'push'", job_of(TEXT, "superseded"))

    def test_each_job_holds_actions_write_and_nothing_else(self) -> None:
        self.assertEqual("{}", (permissions_of(TEXT, 0) or "").strip())
        for job in jobs_of(TEXT):
            with self.subTest(job=job):
                self.assertEqual(
                    [("actions", "write")],
                    re.findall(r"(?m)^\s+([a-z-]+): (\w+)$", permissions_of(job_of(TEXT, job), 4) or ""))

    def test_no_job_checks_out_or_runs_an_action(self) -> None:
        # With no checkout and no action, what runs is `gh` and `jq` on the cache API's answer: no pull request's code.
        for job in jobs_of(TEXT):
            for step in steps_of(TEXT, job):
                with self.subTest(job=job, step=step.splitlines()[0]):
                    self.assertNotIn("uses:", step)
                    self.assertNotIn("actions/checkout", step)

    def test_no_value_is_spelled_into_a_script(self) -> None:
        # Each value reaches the script through its env, so no event field can be read as shell.
        for job in jobs_of(TEXT):
            for step in steps_of(TEXT, job):
                with self.subTest(job=job):
                    self.assertNotIn("${{", run_block(step))

    def test_a_fork_or_dependabot_event_is_not_attempted(self) -> None:
        # Both are handed a read-only token, so the delete could only fail.
        condition = job_of(TEXT, "closed-pull-request")
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", condition)
        self.assertIn("github.actor != 'dependabot[bot]'", condition)

    def test_every_job_runs_on_ubuntu_latest_unless_the_repository_variable_names_a_runner(self) -> None:
        for job in jobs_of(TEXT):
            with self.subTest(job=job):
                lines = re.findall(r"(?m)^    runs-on: (.+)$", job_of(TEXT, job))
                self.assertEqual(1, len(lines))
                self.assertEqual("ubuntu-latest", runs_on(lines[0], {}))
                self.assertEqual(
                    ["self-hosted", "ci-runner"],
                    runs_on(lines[0], {"CI_RUNS_ON": '["self-hosted","ci-runner"]'}))
                self.assertRegex(job_of(TEXT, job), r"(?m)^    timeout-minutes: \d+$")

    def test_both_jobs_overflow(self) -> None:
        self.assertEqual(["closed-pull-request", "superseded"], overflowing(TEXT))


class TheClosedPullRequest(unittest.TestCase):
    def test_it_deletes_every_cache_of_the_merge_ref_and_passes_on_none(self) -> None:
        step = steps_of(TEXT, "closed-pull-request")[0]
        self.assertRegex(step, r"(?m)^          REF: refs/pull/\$\{\{ github\.event\.pull_request\.number \}\}/merge$")
        code, output, calls = stubbed(run_block(step), {"REF": "refs/pull/42/merge"})
        self.assertEqual(0, code, output)
        self.assertEqual(["cache delete --all --ref refs/pull/42/merge --succeed-on-no-caches"], calls)


class TheSuperseded(unittest.TestCase):
    STEP = run_block(steps_of(TEXT, "superseded")[0])

    def deleted(self, caches: list[dict[str, object]]) -> list[int]:
        code, output, calls = stubbed(self.STEP, {"REF": "refs/heads/main", "CACHES": json.dumps(caches)})
        self.assertEqual(0, code, output)
        listing = calls[0]
        self.assertTrue(listing.startswith("cache list --ref refs/heads/main --sort created_at --order desc"), listing)
        return sorted(int(call.split()[-1]) for call in calls[1:])

    def test_an_older_hash_or_version_the_newest_replaced_is_deleted(self) -> None:
        npm = "node-cache-Linux-x64-npm-"
        self.assertEqual(
            [1, 2, 4],
            self.deleted([
                cache(1, npm + "abc75788efc0fd0e", ago(200), ago(199)),
                cache(2, npm + "3c4d1699f164bf85", ago(150), ago(100)),
                cache(3, npm + "9548460595ae0b1a", ago(90), ago(80)),
                cache(4, "Linux-playwright-1.65.1", ago(300), ago(100), "pw"),
                cache(5, "Linux-playwright-1.66.0", ago(90), ago(75), "pw"),
            ]))

    def test_two_keys_of_one_series_both_still_restored_are_kept(self) -> None:
        # Two lockfiles' npm caches over one path: the older was restored after the newer was saved.
        self.assertEqual(
            [],
            self.deleted([
                cache(1, "npm-aaaaaaaa1", ago(100), ago(1)),
                cache(2, "npm-bbbbbbbb2", ago(50), ago(0.5)),
            ]))

    def test_a_sibling_restored_within_three_days_is_kept_and_one_rarer_is_not(self) -> None:
        # A path-filtered workflow restores its sibling rarely; read by save order alone, it was deleted at
        # each push after the other sibling's save, and so missed its cache on every run.
        self.assertEqual(
            [3],
            self.deleted([
                cache(1, "npm-aaaaaaaa1", ago(200), ago(48)),
                cache(2, "npm-bbbbbbbb2", ago(24), ago(1)),
                cache(3, "pip-cccccccc3", ago(200), ago(96)),
                cache(4, "pip-dddddddd4", ago(24), ago(1)),
            ]))

    def test_a_newest_no_run_has_restored_yet_deletes_nothing(self) -> None:
        # Saved by the run that last restored the older one, it is not yet known to replace it.
        self.assertEqual(
            [],
            self.deleted([
                cache(1, "npm-aaaaaaaa1", ago(200), ago(100)),
                cache(2, "npm-bbbbbbbb2", ago(99, "5"), ago(99, "5")),
            ]))

    def test_a_layer_another_version_or_another_key_is_not_of_the_series(self) -> None:
        old, new = (ago(200), ago(190)), (ago(150), ago(100))
        self.assertEqual(
            [],
            self.deleted([
                cache(1, "buildkit-blob-1-sha256:aaaaaaaa", *old),
                cache(2, "buildkit-blob-1-sha256:bbbbbbbb", *new),
                cache(3, "npm-aaaaaaaa1", *old, "home"),
                cache(4, "npm-bbbbbbbb2", *new, "project"),
                cache(5, "node-cache-macOS-arm64-npm-aaaaaaaa", *old),
                cache(6, "node-cache-Linux-x64-npm-bbbbbbbb", *new),
                cache(7, "gradle-wrapper", *new),
                cache(8, "npmaaaaaaaa1", *old),
                cache(9, "npmbbbbbbbb2", *new),
            ]))

    def test_times_compare_by_value_whatever_their_fractional_digits(self) -> None:
        # As raw strings `39.7912Z` sorts after `39.79123Z`, and the older cache would read as restored later.
        self.assertEqual(
            [1],
            self.deleted([
                cache(1, "npm-aaaaaaaa1", ago(200), ago(120, "7912")),
                cache(2, "npm-bbbbbbbb2", ago(120, "79123"), ago(100)),
            ]))

    def test_no_cache_listed_deletes_nothing(self) -> None:
        self.assertEqual([], self.deleted([]))

    def test_a_failed_delete_fails_the_step_after_every_other_is_tried(self) -> None:
        caches = [
            cache(1, "npm-aaaaaaaa1", ago(200), ago(190)),
            cache(2, "npm-bbbbbbbb2", ago(150), ago(140)),
            cache(3, "npm-cccccccc3", ago(120), ago(100))]
        code, _, calls = stubbed(self.STEP, {"REF": "refs/heads/main", "CACHES": json.dumps(caches), "FAIL_ID": "1"})
        self.assertNotEqual(0, code)
        self.assertEqual(["cache delete 1", "cache delete 2"], sorted(calls[1:]))

    def test_a_listing_jq_cannot_read_fails_the_step(self) -> None:
        # A step that deleted nothing because its program never ran would pass as a clean branch.
        code, _, calls = stubbed(self.STEP, {"REF": "refs/heads/main", "CACHES": "not json"})
        self.assertNotEqual(0, code)
        self.assertEqual(1, len(calls))

    def test_the_program_fails_the_step_rather_than_deleting_nothing(self) -> None:
        # The series program is taken whole before the loop, so a program jq refuses stops the step.
        broken = self.STEP.replace("group_by([series, .version])", "group_by([series, .version]")
        self.assertNotEqual(broken, self.STEP)
        code, _, _ = stubbed(broken, {"REF": "refs/heads/main", "CACHES": "[]"})
        self.assertNotEqual(0, code)


if __name__ == "__main__":
    unittest.main()
