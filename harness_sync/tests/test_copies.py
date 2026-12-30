"""The refresh of the copies under `targets/`, over real git repositories with a bare origin and a fake `gh`."""

import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from harness_sync import private
from harness_sync.__main__ import main
from harness_sync.copies import BRANCH, Judged, Outcome, judge, refresh
from harness_sync.pr import IDENTITY, SyncError
from harness_sync.tests.test_main_red_job import _jobs
from harness_sync.tests.test_pr import SEED, _load, git

SYNC = Path(__file__).resolve().parents[2] / ".github/workflows/sync.yml"
NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
SHOP, DESK = "targets/shop.config.json", "targets/desk.config.json"


def config(repo: str, **more: object) -> dict:
    return {"repo": repo, "task_list": ".todo/x.md", **more}


class FakeGh:
    """This repository's pull requests and the targets' configs, as `gh` answers for both."""

    def __init__(self, origin: Path) -> None:
        self.origin, self.live, self.prs = origin, {}, []
        self.red: list[str] = []
        self.bucket = "fail"
        self.calls: list[list[str]] = []

    def run(self, args: list[str]) -> str:
        self.calls.append(args)
        if args[0] == "api":
            text = self.live[re.fullmatch(r"repos/(o/\w+)/contents/\.harness/config\.json\?ref=main", args[1]).group(1)]
            if text is None or text.startswith("HTTP"):
                raise SyncError(f"gh api failed: gh: ({text or 'HTTP 404'})")
            return text
        if args[:2] == ["pr", "list"]:
            return json.dumps(self.prs)
        if args[:2] == ["pr", "create"]:
            self.created = dict(zip(args[2::2], args[3::2]))
            self.prs.append({
                "number": 42,
                "baseRefName": "main",
                "isCrossRepository": False,
                "createdAt": "2026-12-26T11:00:00Z",
                "body": self.created["--body"]})
            return "https://github.com/o/harness/pull/42\n"
        if args[:2] == ["pr", "view"]:
            return json.dumps({"headRefOid": git(self.origin, "rev-parse", f"refs/heads/{BRANCH}").strip()})
        if args[:2] == ["run", "list"]:
            return '[{"databaseId": 1}]'
        if args[:2] == ["pr", "checks"]:
            return json.dumps([
                {"name": "rulesets", "bucket": "pass"},
                *({"name": n, "bucket": self.bucket} for n in self.red)])
        if args[:2] == ["pr", "close"]:
            self.prs = []
            return ""
        raise AssertionError(f"unexpected gh call {args}")

    def did(self, verb: str) -> int:
        return sum(call[:2] == ["pr", verb] for call in self.calls)


class CopiesCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.origin, self.here = root / "origin.git", root / "harness"
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(root, "init", "-q", "-b", "main", str(self.here))
        git(self.here, "config", "core.autocrlf", "false")
        git(self.here, "remote", "add", "origin", str(self.origin))
        self.gh = FakeGh(self.origin)
        self.put("targets.json", [{"repo": "o/shop"}, {"repo": "o/harness"}, {"repo": "o/desk"}])
        for name in ("shop", "desk"):
            self.put(f"targets/{name}.config.json", config(f"o/{name}"))
            self.gh.live[f"o/{name}"] = json.dumps(config(f"o/{name}"))
        self.land("chore: seed")
        clock = mock.patch("harness_sync.pr.time.sleep")
        clock.start()
        self.addCleanup(clock.stop)

    def put(self, rel: str, value: object) -> None:
        path = self.here / rel
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8", newline="\n")

    def land(self, subject: str) -> None:
        git(self.here, "add", "-A")
        git(self.here, *SEED, "commit", "-q", "-m", subject)
        git(self.here, "push", "-q", "origin", "HEAD")

    def move(self, name: str, **more: object) -> None:
        self.gh.live[f"o/{name}"] = json.dumps(config(f"o/{name}", **more), indent=2) + "\n"

    def refresh(self, names: list[str] | None = None, now: datetime = NOW) -> Outcome:
        out = refresh(self.here, "o/harness", self.gh, self.gh, names or [], now, "https://run")
        self.assertEqual("main", git(self.here, "branch", "--show-current").strip())
        self.assertEqual("", git(self.here, "status", "--porcelain"))
        return out

    def tip(self) -> str:
        return git(self.origin, "rev-parse", f"refs/heads/{BRANCH}").strip()

    def changed(self) -> list[str]:
        return git(self.origin, "diff", "--name-only", "main", BRANCH).split()

    def held(self, path: str) -> str:
        return git(self.origin, "show", f"{BRANCH}:{path}")

    def commit_by_hand(self, rel: str) -> str:
        git(self.here, "fetch", "-q", "origin")
        git(self.here, "checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}")
        self.put(rel, "a repair")
        self.land("fix: a repair")
        git(self.here, "checkout", "-q", "main")
        return self.tip()


class ACopyIsRefreshed(CopiesCase):
    def test_level_copies_open_nothing(self) -> None:
        out = self.refresh()
        self.assertEqual([], out.problems)
        self.assertEqual(0, self.gh.did("create"))

    def test_a_target_whose_config_moved(self) -> None:
        self.move("shop", local=["a.py"])
        out = self.refresh()
        self.assertEqual([], out.problems)
        self.assertEqual(["#42 brings the copies of o/shop level"], out.lines)
        self.assertEqual([SHOP], self.changed())
        self.assertEqual(self.gh.live["o/shop"], self.held(SHOP))

    def test_two_at_once_share_one_pull_request(self) -> None:
        self.move("shop", local=["a.py"])
        self.move("desk", local=["b.py"])
        self.assertIn("o/shop, o/desk", self.refresh().lines[0])
        self.assertEqual([DESK, SHOP], self.changed())
        self.assertEqual(1, self.gh.did("create"))

    def test_the_gates_take_its_commit_and_its_body(self) -> None:
        self.move("shop", local=["a.py"])
        self.refresh()
        with contextlib.chdir(self.origin):
            gate = _load("commit_gate_for_copies", "commit-gate/commit_gate.py")
            self.assertEqual([], gate.check(42, gate.collect("main", self.tip())))
        headline, _, rest = git(self.origin, "show", "-s", "--format=%B", self.tip()).partition("\n")
        closure = _load("closure_gate_for_copies", "closure-gate/closure_gate.py")
        self.assertEqual(
            [],
            closure.check({
                "number": 42,
                "url": "https://github.com/o/harness/pull/42",
                "body": self.gh.created["--body"],
                "commits": [{"oid": self.tip(), "messageHeadline": headline, "messageBody": rest.strip()}],
                "closingIssuesReferences": [],
                "headRefOid": self.tip()}))

    def test_own_words_are_left_out(self) -> None:
        self.move("shop", own_words=["ab" * 32])
        self.assertEqual(0, len(self.refresh().problems) + self.gh.did("create"), "own_words alone is no difference")
        self.move("shop", own_words=["ab" * 32], local=["a.py"])
        self.refresh()
        self.assertEqual(config("o/shop", local=["a.py"]), json.loads(self.held(SHOP)))


class ASecondRunWhileItIsOpen(CopiesCase):
    def setUp(self) -> None:
        super().setUp()
        self.move("shop", local=["a.py"])
        self.refresh()

    def test_one_that_holds_what_the_targets_have_is_left_and_named(self) -> None:
        before = self.tip()
        out = self.refresh()
        self.assertEqual(([], before, 1), (out.problems, self.tip(), self.gh.did("create")))
        self.assertIn("#42 holds the copies of o/shop", out.lines[0])

    def test_it_is_brought_up_to_date(self) -> None:
        for name, more in (("shop", ["c.py"]), ("desk", ["b.py"])):
            self.move(name, local=more)
            self.gh.red = ["sync-tool"]
            # The verdict is the old head's, so it does not count against the one just written.
            self.assertEqual([], self.refresh().problems)
            self.assertEqual(self.gh.live[f"o/{name}"], self.held(f"targets/{name}.config.json"))
        self.assertEqual([DESK, SHOP], self.changed())
        self.assertEqual("1", git(self.origin, "rev-list", "--count", f"main..{BRANCH}").strip())
        self.assertIn("PR: #42", git(self.origin, "show", "-s", "--format=%B", self.tip()))
        self.assertEqual(1, self.gh.did("create"))

    def test_it_is_red_once_its_checks_are_and_a_day_alone_is_a_warning(self) -> None:
        self.gh.red = ["sync-tool"]
        for self.gh.bucket in ("fail", "cancel"):
            with self.subTest(bucket=self.gh.bucket):
                self.assertRegex(self.refresh().problems[0], "#42.* is red: sync-tool")
        self.gh.red = []
        young, old = (self.refresh(now=NOW + timedelta(hours=hours)) for hours in (22, 24))
        self.assertEqual(([], [], []), (young.problems, young.warnings, old.problems))
        self.assertRegex(old.warnings[0], "#42.* over a day, and no target is behind")

    def test_a_copy_with_the_values_and_not_the_text_is_written_again(self) -> None:
        # `judge` compares the text, so one left here would never land.
        git(self.here, "fetch", "-q", "origin")
        git(self.here, "checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}")
        (self.here / SHOP).write_text(json.dumps(json.loads(self.gh.live["o/shop"])), encoding="utf-8")
        git(self.here, "add", "-A")
        git(self.here, *IDENTITY, "commit", "-q", "--amend", "--no-edit")
        git(self.here, "push", "-q", "-f", "origin", "HEAD")
        git(self.here, "checkout", "-q", "main")
        self.assertEqual([], self.refresh().problems)
        self.assertEqual(self.gh.live["o/shop"], self.held(SHOP))

    def test_somebodys_repair_on_it_is_never_overwritten(self) -> None:
        repair = self.commit_by_hand("harness_sync.json")
        self.assertEqual([], self.refresh().problems)
        self.move("shop", local=["d.py"])
        self.assertIn("by hand", self.refresh().problems[0])
        self.assertEqual(repair, self.tip())

    def test_it_is_written_again_where_main_took_the_copy_another_way(self) -> None:
        self.put(SHOP, config("o/shop", local=["other.py"]))
        self.land("chore: another copy")
        self.assertEqual([], self.refresh().problems)
        self.assertEqual(git(self.origin, "rev-parse", "main"), git(self.origin, "rev-parse", f"{BRANCH}^"))

    def test_it_is_closed_once_main_holds_every_copy(self) -> None:
        self.move("shop")
        self.assertIn("closed #42", self.refresh().lines[0])

    def test_one_with_somebodys_repair_is_not_closed_with_its_branch(self) -> None:
        repair = self.commit_by_hand("harness_sync.json")
        self.move("shop")
        self.assertIn("by hand", self.refresh().problems[0])
        self.assertEqual((0, repair), (self.gh.did("close"), self.tip()))

    def test_a_config_that_could_not_be_read_costs_it_no_copy(self) -> None:
        before = self.tip()
        self.move("desk", local=["b.py"])
        self.gh.live["o/shop"] = "HTTP 502"
        self.assertEqual(1, len(self.refresh().problems))
        self.assertEqual([DESK, SHOP], self.changed())
        self.move("desk")
        self.assertEqual(1, len(self.refresh().problems))
        self.assertEqual(0, self.gh.did("close"))
        self.assertNotEqual(before, self.tip())

    def test_an_unread_copy_main_took_another_way_is_mains(self) -> None:
        self.put(SHOP, config("o/shop", local=["other.py"]))
        self.land("chore: another copy")
        self.move("desk", local=["b.py"])
        self.gh.live["o/shop"] = "HTTP 502"
        self.refresh()
        self.assertEqual([DESK], self.changed())

    def test_a_forks_branch_of_the_name_is_not_it(self) -> None:
        self.gh.prs[0]["isCrossRepository"] = True
        self.refresh()
        self.assertEqual(2, self.gh.did("create"))


class WhatANightMayLand(CopiesCase):
    """`judge` over the pull request the workflow opened, and over one that fails each test alone."""

    def setUp(self) -> None:
        super().setUp()
        self.move("shop", local=["a.py"])
        self.refresh()

    def judge(self) -> Judged:
        return judge(self.here, "o/harness", self.gh, self.gh)

    def fault(self, text: str) -> None:
        judged = self.judge()
        self.assertEqual((42, self.tip(), 1), (judged.number, judged.oid, len(judged.faults)), judged.faults)
        self.assertIn(text, judged.faults[0])

    def forge(self, rel: str, text: str, *how: str) -> None:
        """A change to the branch under the workflow's own name, which anybody who can push may write: in its one commit,
        or as `how` commits it."""
        git(self.here, "fetch", "-q", "origin")
        git(self.here, "checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}")
        (self.here / rel).write_text(text, encoding="utf-8", newline="\n")
        git(self.here, "add", "-A")
        git(self.here, *IDENTITY, "commit", "-q", *(how or ("--amend", "--no-edit")))
        git(self.here, "push", "-q", "-f", "origin", "HEAD")
        git(self.here, "checkout", "-q", "main")

    def test_the_workflows_own_may_land(self) -> None:
        self.assertEqual(Judged(42, self.tip(), []), self.judge())

    def test_none_is_open(self) -> None:
        self.gh.prs = []
        self.assertIsNone(self.judge())
        self.refresh()
        for field, value in (("isCrossRepository", True), ("baseRefName", "dev")):
            with self.subTest(field=field), mock.patch.dict(self.gh.prs[0], {field: value}):
                self.assertIsNone(self.judge())

    def test_a_commit_the_workflow_did_not_write(self) -> None:
        self.commit_by_hand(DESK)
        self.move("desk")
        self.gh.live["o/desk"] = self.held(DESK)
        self.assertIn("it carries a commit the sync workflow did not write", self.judge().faults)

    def test_commits_that_end_in_the_right_tree_and_would_all_land(self) -> None:
        self.forge("README.md", "evil\n", "-m", "chore: add")
        git(self.here, "checkout", "-q", BRANCH)
        git(self.here, *IDENTITY, "revert", "--no-edit", "HEAD")
        git(self.here, "push", "-q", "origin", "HEAD")
        git(self.here, "checkout", "-q", "main")
        self.assertEqual([SHOP], self.changed())
        self.fault("not the one commit")

    def test_a_message_that_is_not_the_workflows(self) -> None:
        self.forge(SHOP, self.gh.live["o/shop"], "--amend", "-m", "chore: copies", "-m", "PR: #42")
        self.fault("not the one commit")

    def test_a_description_that_is_not_the_workflows(self) -> None:
        self.gh.prs[0]["body"] += "\nAnd a note.\n"
        self.fault("description")

    def test_a_path_that_is_no_copy_of_a_target(self) -> None:
        for rel in ("README.md", "targets/other.config.json", "targets/harness.config.json"):
            with self.subTest(rel=rel):
                self.forge(rel, "{}\n")
                self.assertIn(repr(rel), self.judge().faults[0])

    def test_a_copy_that_is_not_what_the_target_has(self) -> None:
        self.forge(SHOP, json.dumps(config("o/shop", local=["evil.py"])) + "\n")
        self.fault(f"{SHOP} is not what o/shop's main gives now")

    def test_a_copy_whose_line_endings_alone_differ(self) -> None:
        self.forge(SHOP, self.gh.live["o/shop"].replace("\n", "\r\n"))
        self.fault(f"{SHOP} is not what o/shop's main gives now")

    def test_a_target_that_moved_since(self) -> None:
        self.move("shop", local=["later.py"])
        self.fault(f"{SHOP} is not what o/shop's main gives now")

    def test_a_target_whose_config_is_gone_or_refused(self) -> None:
        self.gh.live["o/shop"] = None
        self.fault("is not what")
        self.gh.live["o/shop"] = "not json"
        self.fault("cannot be copied")

    def test_a_copy_that_is_no_plain_file(self) -> None:
        git(self.here, "fetch", "-q", "origin")
        git(self.here, "checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}")
        git(self.here, "update-index", "--chmod=+x", SHOP)
        git(self.here, *IDENTITY, "commit", "-q", "--amend", "--no-edit")
        git(self.here, "push", "-q", "-f", "origin", "HEAD")
        git(self.here, "checkout", "-q", "-f", "main")
        self.fault("is not what")

    def test_a_config_that_cannot_be_read_gives_no_verdict(self) -> None:
        self.gh.live["o/shop"] = "HTTP 502"
        self.assertRaises(SyncError, self.judge)


class ACopyThatCannotBeRefreshed(CopiesCase):
    def test_a_config_the_suites_refuse_is_red_and_the_others_are_copied(self) -> None:
        self.move("desk", local=["b.py"])
        for live in (
            '{"repo": "o/shop"}',
            "not json",
            "[]",
            json.dumps(config("o/desk")),
            json.dumps(config("o/shop", unknown=1))
        ):
            with self.subTest(live=live):
                self.gh.live["o/shop"] = live
                self.assertRegex(self.refresh().problems[0], f"o/shop's .* cannot be copied to {SHOP}")
                self.assertEqual([DESK], self.changed())

    def test_one_that_names_a_private_target_is_published_nowhere(self) -> None:
        for glob in ("Secret-Shop.py", "o/secret-shop"):
            self.move("shop", local=[glob])
            out = self.refresh(["secret-shop"])
            self.assertIn("names a private target", out.problems[0])
            self.assertNotIn("secret-shop", " ".join(out.problems + out.lines).lower())
        self.gh.live["o/shop"] = json.dumps(config("o/shop", local=["secret-shop"])).replace("secret", "\\u0073ecret")
        self.assertIn("names a private target", self.refresh(["secret-shop"]).problems[0])
        self.assertEqual("", git(self.origin, "branch", "--list", BRANCH))

    def test_a_target_not_onboarded_has_nothing_to_copy(self) -> None:
        self.gh.live["o/shop"] = None
        self.assertEqual([], self.refresh().problems)


class TheCommand(CopiesCase):
    def run_main(self, **environ: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch("harness_sync.__main__.GhCli", return_value=self.gh),
            mock.patch.dict(os.environ, environ),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err)
        ):
            code = main(["refresh-copies", "--harness", str(self.here), "--repo", "o/harness"])
        return code, out.getvalue(), err.getvalue()

    def test_exit_and_streams(self) -> None:
        self.move("shop", local=["a.py"])
        code, out, err = self.run_main(PRIVATE_TARGETS="[]")
        self.assertEqual((0, ""), (code, err))
        self.assertIn("#42", out)
        self.gh.live["o/shop"] = "not json"
        code, _, err = self.run_main(PRIVATE_TARGETS="[]")
        self.assertEqual(1, code)
        self.assertTrue(err.startswith("::error::o/shop's"), err)

    def test_an_unread_private_list_publishes_nothing(self) -> None:
        self.move("shop", local=["a.py"])
        code, _, err = self.run_main(PRIVATE_TARGETS="", GITHUB_ACTIONS="true")
        self.assertEqual((1, []), (code, self.gh.calls))
        self.assertIn(private.ENV, err)


class TheJob(unittest.TestCase):
    def test_it_runs_the_command_on_main_with_the_permissions_the_workflow_has(self) -> None:
        text = SYNC.read_text(encoding="utf-8")
        job = _jobs(SYNC)["copies"]
        self.assertIn("harness_sync refresh-copies --harness .", job)
        self.assertIn('tee -a "$GITHUB_STEP_SUMMARY"', job)
        self.assertRegex(job, r"(?m)^    if: github\.ref == 'refs/heads/main'$")
        self.assertRegex(job, r"(?m)^    environment: harness-sync$")
        self.assertNotIn("permissions:", job)
        self.assertRegex(text, r"(?m)^permissions:\n  contents: read\n\n")
        self.assertLess(job.index("private-mask"), job.index("refresh-copies"))

    def test_nothing_it_runs_merges(self) -> None:
        source = (SYNC.parents[2] / "harness_sync/copies.py").read_text(encoding="utf-8")
        self.assertNotIn('"merge"', source + _jobs(SYNC)["copies"])


if __name__ == "__main__":
    unittest.main()
