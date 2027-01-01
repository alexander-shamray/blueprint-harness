import json
import os
import time
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from viewer import read_bumps, read_nights, read_pulls, read_resources, run_viewer as rv, test_read_graph
from viewer.cases import OTHER, RUN, SESSION, Case, ListCase, brief, called, noon, said
import conduct_board
import deps_run
import gh_limit
from dispatch_board import Row
from dispatch_run import project_slug


class StartsTests(unittest.TestCase):
    """Where the ready tasks of a repository stand, by the plan of the run."""

    def setUp(self):
        self.end = date.today() + timedelta(days=9)

    def wait(self, sid, why="", **fields):
        cond = {"type": "date", "until": self.end.isoformat()}
        return {
            "id": sid,
            "repo": None,
            "kind": "wait",
            "status": "running",
            "after": [],
            "why": why,
            "cond": cond,
            **fields}

    @staticmethod
    def night(sid, repo, *after, **fields):
        return {"id": sid, "repo": repo, "kind": "run", "status": "pending", "after": list(after), **fields}

    def placed(self, *steps, working=(), asked=()):
        found = read_nights.starts(list(steps), ["shop"], set(working), set(asked))["shop"]
        return found["place"], found["say"]

    def test_a_repository_stands_where_its_next_night_does(self):
        wait, day = self.wait("s1"), f"{self.end:%d.%m}"
        for name, given, said_so in (
            ("a night runs", self.placed(self.night("s2", "shop", status="running")), ("soon", "")),
            (
                "an executor of a night the plan has not",
                self.placed(wait, self.night("s2", "shop", "s1"), working=["shop"]),
                ("soon", "")),
            ("its turn", self.placed(self.night("s2", "shop")), ("planned", "в плане: s2, когда освободится место")),
            (
                "after another's night",
                self.placed(self.night("s3", "shed", status="running"), self.night("s2", "shop", "s3")),
                ("planned", "в плане: после s3")),
            (
                "one of two nights waits for a day",
                self.placed(wait, self.night("s2", "shop", "s1"), self.night("s4", "shop")),
                ("planned", "в плане: s4, когда освободится место")),
            (
                "one waits for another's night, and a later one for nothing",
                self.placed(
                    self.night("s3", "shed", status="running"),
                    self.night("s2", "shop", "s3"),
                    self.night("s4", "shop")),
                ("planned", "в плане: s4, когда освободится место")),
            (
                "after an answer",
                self.placed(self.night("s2", "shop", blocked_by=["Q1", "Q2"]), asked=["Q1"]),
                ("planned", "в плане: после ответа на Q1")),
            (
                "every night waits for a day",
                self.placed(wait, self.night("s2", "shop", "s1")),
                ("held", f"на паузе до {day}")),
            ("no night", self.placed(self.night("s2", "shed")), ("none", "без плана")),
            ("its nights are over", self.placed(self.night("s2", "shop", status="done")), ("none", "без плана"))):
            with self.subTest(name):
                self.assertEqual(said_so, given)

    def test_a_pause_is_named_by_the_day_it_was_decided_on(self):
        day = date.today() - timedelta(days=1)
        why = f"until {self.end.isoformat()}, by the owner's word of {day.isoformat()}"
        found = read_nights.starts([self.wait("s1", why), self.night("s2", "shop", "s1")], ["shop"], set())["shop"]
        self.assertEqual(
            (f"на паузе по решению от {day:%d.%m}", f"s1, до {self.end:%d.%m}: {why}"),
            (found["say"], found["why"]))

    def test_a_night_stands_behind_the_days_still_to_come_and_a_plan_that_cannot_be_read_places_nothing(self):
        past = self.wait("s1", cond={"type": "date", "until": date.today().isoformat()})
        ahead, merged = self.wait("s3"), self.wait("s4", cond={"type": "pr-merged", "number": 7})
        steps = [
            past,
            ahead,
            merged,
            self.night("s5", "shop", "s1", "s4"),
            self.night("s6", "shop", "s3"),
            self.night("s7", "shed", "s6")]
        self.assertEqual({"s5": [], "s6": ["s3"], "s7": ["s3"]}, read_nights.waits_for_days(steps))
        self.assertEqual({}, read_nights.waits_for_days([self.night("s2", "shop", "s2")]))
        self.assertEqual("planned", self.placed(self.night("s2", "shop", "gone"))[0])


class OverviewTests(Case):
    def test_a_finished_group_shows_its_result(self):
        self.put(self.night / "A1.json", {"pr": 12, "rounds": [{}, {}]})
        self.put(self.night / "A1.session.json", {"ended": "2026-01-01T02:00:00+00:00"})
        group = self.group()
        self.assertEqual(
            ("A title", 12, 2, 3, "2026-01-01T02:00:00+00:00", False),
            tuple(group[k] for k in ("title", "pr", "rounds", "tokens", "ended", "log")))

    def test_a_running_group_shows_what_its_transcript_says_so_far(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)
        path, _ = self.working(called("Agent", subagent_type="branch-reviewer"), {"type": "pr-link", "prNumber": 5})
        self.assertEqual((1, 5, None), tuple(self.group()[k] for k in ("rounds", "pr", "at")))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(called("Agent", subagent_type="branch-reviewer")) + "\n" + json.dumps(said("Now")))
        self.assertEqual(2, self.group()["rounds"])

    def test_a_command_is_told_by_what_it_does_and_only_then_by_its_text(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)
        path, _ = self.working()
        for given, last in (
            ({"command": "py -3.14 x.py", "description": "Run the suite"}, ("Run the suite", "")),
            ({"command": "sed -i s/a/b/ x\nls"}, ("выполняет команду", "sed -i s/a/b/ x\nls")),
            ({"command": "ls", "description": " "}, ("выполняет команду", "ls")),
            ({"file_path": "a.py", "description": "not a command"}, ("a.py", ""))
        ):
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(called("Bash", **given)) + "\n")
            self.assertEqual(last, tuple(self.group()[k] for k in ("last", "command")))

    def test_a_skill_and_the_agents_started_are_told_in_words(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)
        path, _ = self.working()

        def agent(message, kind="branch-reviewer"):
            record = called("Agent", subagent_type=kind, description="Review the diff")
            return {**record, "message": {**record["message"], "id": message}}
        for record, last in (
            (called("Skill", skill="pr", args="--draft"), "открывает pull request"),
            (called("Skill", skill="commit"), "записывает изменения"),
            (called("Skill", skill="superpowers:writing-plans"), "команда /superpowers:writing-plans"),
            (agent("m1"), "ждёт проверяющих: 1"),
            (agent("m1"), "ждёт проверяющих: 2"),
            (agent("m2"), "ждёт проверяющих: 1"),
            (agent("m3", "Explore"), "ждёт агентов: 1"),
            (agent("m3"), "ждёт агентов: 2"),
            (agent("m4"), "ждёт проверяющих: 1"),
            (said("Now"), "Now")
        ):
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
            self.assertEqual(last, self.group()["last"])

    def test_a_groups_title_is_without_the_paths_its_work_needs(self):
        rows = [f"| {n} | A1 | {n} | Mend {n}; needs `a/b.yml`, `c/d.py` | bug | none | Opus | none |" for n in (7, 8)]
        self.state(rows=rows)
        self.assertEqual("Mend 7; Mend 8", self.group()["title"])

    def test_a_relaunched_group_shows_its_new_session(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        began = {self.working(said("dead"))[0]: 0.0}
        path, at = self.working(said("alive"), session=OTHER)
        began[path] = at
        later, at = self.working(said("the owner's"), session=SESSION.replace("1", "2"), started=timedelta(minutes=1))
        began[later] = at
        self.state(status="relaunch", session_id=SESSION)
        with mock.patch.object(read_nights, "_created", began.get):
            group = self.group()
            self.assertEqual(("running", None, "alive"), tuple(group[k] for k in ("status", "at", "last")))
            # The page was reading the dead session, and an agent of it.
            got = self.runs.log({**self.ask, "session": SESSION, "agent": "agent-gone", "from": "9"})
            self.assertEqual(
                (OTHER, "", True, "alive"),
                (got["session"], got["agent"], got["reset"], got["entries"][0]["text"]))

    def test_a_group_whose_ended_executors_pid_another_program_holds_is_not_running(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.put(self.night / "A1.session.json", {"started": "then"})
        self.state(status="window")
        self.assertEqual("window", self.group()["status"])
        self.assertIsNotNone(self.group()["at"])

    def test_a_closed_group_shows_how_it_ended(self):
        for status, closed_from, shown in (
            ("returned", "handed-back", "handed-back"),
            ("closed", "crash-hand-back", "crash-hand-back"),
            ("returned", "window", "returned"),
            ("closed", "window", "closed"),
            ("returned", None, "returned"),
            ("done", "verified", "done")
        ):
            self.state(status=status, closed_from=closed_from)
            self.assertEqual(shown, self.group()["status"])

    def test_a_group_that_gave_its_seat_up_says_whom_it_waits_for_and_over_how_many_files(self):
        for paths, waits in (
            (["a"], "X3: 1 файл"),
            (["a", "b"], "X3: 2 файла"),
            (list("abcde"), "X3: 5 файлов"),
            (["a"] * 12, "X3: 12 файлов"),
            (["a"] * 21, "X3: 21 файл"),
            ([], None),
            (None, None)
        ):
            for status, ended in (("yielded", None), ("returned", "yielded")):
                self.state(status=status, closed_from=ended, waits={"holders": ["X3"], "paths": paths})
                group = self.group()
                self.assertEqual(("yielded", waits, None), tuple(group[k] for k in ("status", "waits", "activity")))

    def test_a_sync_handed_back_says_which_issue_it_waits_for(self):
        for reason, waits in (
            (
                "PR #36 is left open: run 2 raised a finding (owner/blueprint-harness#958). Fix #958",
                "blueprint-harness#958"),
            ("Sync #36 is not merged. Fix #2216 and merge it, then take sync #36 again", "#2216"),
            ("owner/shop#36 is left open; fix owner/blueprint-harness#36", "blueprint-harness#36"),
            ("The fix is the open draft PR #655 (closes #643)", "#643"),
            ("Take #36 again", None),
            ("main moved after this sync was cut (PR #593); a new one supersedes #36", None),
            ("the session was refused Bash and wrote no result", None),
            (None, None)
        ):
            self.state(kind="sync", status="closed", closed_from="handed-back", pr=36, reason=reason)
            with self.subTest(reason):
                self.assertEqual(
                    ("unmerged" if waits else "conductor", waits),
                    tuple(self.group()[k] for k in ("status", "waits")))
        # The record keeps a long reason cut, and the executor's own file keeps it whole.
        self.put(self.night / "A1.json", {"reason": "Fix #7"})
        self.assertEqual("#7", self.group()["waits"])

    def test_a_sync_waits_for_the_issues_the_dispatcher_recorded(self):
        for issues, waits in (
            (["#847", "owner/blueprint-harness#958"], "#847, blueprint-harness#958"),
            ([], "связи с GitHub"),
            ("#847", "#7")
        ):
            self.state(
                kind="sync",
                status="closed",
                closed_from="handed-back",
                pr=36,
                reason="Fix #7",
                held={"until": "closed", "issues": issues})
            with self.subTest(issues):
                self.assertEqual(("unmerged", waits), tuple(self.group()[k] for k in ("status", "waits")))

    def test_a_sync_held_by_an_issue_only_the_owner_can_move_is_the_conductors(self):
        def row(number, depends="none", labels="bug", task="T"):
            cells = ("1", "A1", str(number), task, labels, depends, "Opus", "none")
            return Row("Remaining", 1, "A1", number, f"#{number}", cells, "")
        listed = types.SimpleNamespace(
            paused=[row(3)],
            tracking=[row(4)],
            in_progress=[],
            remaining=[
                row(1),
                row(2, depends="OWNER"),
                row(5, labels="bug, question"),
                row(7, labels="paused"),
                row(8, depends="#1, 2099-01-01")])
        self.put(self.repo / ".harness" / "config.json", {"repo": "own/shop"})
        with mock.patch.object(rv.Runs, "_tasks", return_value=listed):
            for issue, status in (
                ("#1", "unmerged"),
                ("#2", "conductor"),
                ("#3", "conductor"),
                ("#4", "conductor"),
                ("#5", "conductor"),
                ("#7", "conductor"),
                ("#8", "unmerged"),
                ("own/shop#2", "conductor"),
                ("own/other#2", "unmerged")
            ):
                self.state(
                    kind="sync",
                    status="closed",
                    closed_from="handed-back",
                    pr=36,
                    reason="r",
                    held={"until": "closed", "issues": [issue]})
                with self.subTest(issue):
                    self.assertEqual(status, self.group()["status"])

    def test_no_other_group_waits_for_a_fix(self):
        for kind, ended in (
            (None, "handed-back"),
            ("sync", "crash-hand-back"),
            ("sync", "stopped"),
            ("sync", "verified")
        ):
            self.state(kind=kind, status="closed", closed_from=ended, reason="Fix #7")
            with self.subTest((kind, ended)):
                self.assertEqual((ended, None), tuple(self.group()[k] for k in ("status", "waits")))

    def test_a_sync_a_later_one_replaced_asks_nothing(self):
        held = {
            "kind": "sync",
            "status": "closed",
            "closed_from": "handed-back",
            "reason": "Fix #7",
            "held": {"until": "closed", "issues": ["#7"]}}
        closed = {"kind": "sync", "status": "closed", "closed_from": "stopped", "reason": "closed unmerged"}
        red, theirs = {**closed, "reason": "CI is red"}, {**held, "reason": "refused Bash", "held": None}
        merged = {**closed, "reason": "merge not verified: #3 merged as abc, not in main"}
        # The newest sync still waits for its fix or its checks; one that merged was closed by nothing, one handed back
        # is the conductor's to settle, and another group's stop is the owner's.
        for groups, shown in (
                (
                    {
                        "sync-1": closed,
                        "sync-2": held,
                        "B1": {**closed, "kind": None, "status": "returned"},
                        "sync-3": red,
                        "sync-5": theirs,
                        "sync-6": merged,
                        "sync-4": held},
                    {
                        "sync-1": "superseded",
                        "sync-2": "superseded",
                        "B1": "stopped",
                        "sync-3": "superseded",
                        "sync-5": "conductor",
                        "sync-6": "stopped",
                        "sync-4": "unmerged"}),
                ({"sync-1": held, "sync-2": red}, {"sync-1": "superseded", "sync-2": "stopped"})):
            self.put(self.night / "state.json", {"run": RUN, "groups": groups})
            with self.subTest(list(groups)):
                self.assertEqual(shown, {g["id"]: g["status"] for g in self.runs.overview(5)["nights"][0]["groups"]})

    def test_a_sync_whose_pull_request_a_newer_one_closed_names_it(self):
        held = {
            "kind": "sync",
            "status": "closed",
            "closed_from": "handed-back",
            "reason": "Fix #7",
            "held": {"until": "closed", "issues": ["#7"]},
            "pr": 56}
        stopped = {"kind": "sync", "status": "closed", "closed_from": "stopped", "reason": "closed unmerged", "pr": 56}
        later = {"kind": "sync", "status": "done", "pr": 61}
        # No night need have taken the newer one, which GitHub's list of open pull requests names.
        for told, syncs, groups, shown in (
            ({56: "closed", 59: "open"}, {56, 59, 61}, {"S1": held}, ("superseded", 59)),
            ({56: "closed", 59: "open"}, {56, 59}, {"S1": stopped}, ("superseded", 59)),
            ({56: "closed"}, {40, 56}, {"S1": held}, ("unmerged", None)),
            ({56: "closed"}, {40, 56}, {"S1": stopped}, ("superseded", None)),
            ({56: "open", 59: "open"}, {56, 59}, {"S1": held}, ("unmerged", None)),
            ({}, {56, 59}, {"S1": held}, ("unmerged", None)),
            ({}, set(), {"S1": held, "S2": later}, ("superseded", 61))
        ):
            self.put(self.night / "state.json", {"run": RUN, "groups": groups})
            self.runs.linked = {"shop": (
                "own/shop",
                {},
                {pr: {"state": state} for pr, state in told.items()},
                {},
                syncs)}
            with self.subTest((told, syncs, [*groups])):
                _, _, _, found = self.runs._night(self.night.parents[2], RUN)
                self.assertEqual(shown, (found[0][1]["status"], found[0][1].get("replaced")))

    def test_a_sync_refused_before_its_launch_is_replaced_once_a_later_one_has_begun(self):
        refused = {
            "kind": "sync",
            "status": "closed",
            "closed_from": "crashed-before-launch",
            "reason": "run refused before launch"}
        unclosed = {"kind": "sync", "status": "crashed-before-launch"}
        other = {**refused, "kind": None, "status": "returned"}
        later = {"kind": "sync", "status": "done"}
        for groups, shown in (
                (
                    {"sync-1": refused, "sync-2": unclosed, "B1": other, "sync-3": later},
                    {"sync-1": "superseded", "sync-2": "superseded", "B1": "crashed-before-launch", "sync-3": "done"}),
                (
                    {"sync-1": later, "sync-2": refused, "B1": later | {"kind": None}},
                    {"sync-1": "done", "sync-2": "crashed-before-launch", "B1": "done"})):
            self.put(self.night / "state.json", {"run": RUN, "groups": groups})
            with self.subTest(list(groups)):
                got = self.runs.overview(5)["nights"][0]["groups"]
                self.assertEqual(shown, {g["id"]: g["status"] for g in got})
                self.assertEqual({gid: gid.startswith("sync") for gid in groups}, {g["id"]: g["sync"] for g in got})

    def told_at(self):
        group = self.group()
        return group["status"], group["at"] and group["at"]["state"]

    def ago(self, minutes):
        return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()

    def test_a_group_whose_process_is_not_there_is_told_by_what_it_is_at(self):
        self.state(status="running", session_id=None, launched=self.ago(1))
        self.assertEqual(("running", "starting"), self.told_at())
        self.state(launched=self.ago(4))
        self.assertEqual(("running", "absent"), self.told_at())
        self.state(launched=self.ago(60))
        self.assertEqual(("running", "lost"), self.told_at())
        self.put(self.night / "A1.session.json", {"started": self.ago(60), "ended": self.ago(2)})
        self.assertEqual(("running", "closing"), self.told_at())
        self.put(self.night / "A1.session.json", {"started": self.ago(60), "ended": self.ago(20)})
        self.assertEqual(("running", "unread"), self.told_at())
        self.state(status="done")
        self.assertEqual(("done", None), self.told_at())

    def test_a_merged_group_nobody_has_closed_is_told_as_merged(self):
        self.put(self.repo / ".harness" / "config.json", {"repo": "own/shop"})
        self.pulls["own/shop"] = {"pulls": {87: {"title": "T", "state": "merged", "issues": []}}}, ""
        self.put(self.night / "A1.session.json", {"started": self.ago(60), "ended": self.ago(2)})
        self.state(status="running", session_id=None, launched=self.ago(60))
        self.put(self.night / "A1.json", {"pr": 88})
        self.assertEqual(("running", "closing"), self.told_at())
        self.put(self.night / "A1.json", {"pr": 87})
        self.assertEqual(("running", "merged"), self.told_at())

    def test_a_group_is_counted_in_work_from_its_launch_to_its_closing_and_not_once_it_is_lost(self):
        def working():
            return sorted(self.runs._work(self.repo, [RUN])[0].running)
        self.state(status="running", session_id=None, keys=["#7"], launched=self.ago(1))
        self.assertEqual(["#7"], working())
        self.state(launched=self.ago(60))
        self.assertEqual([], working())
        self.put(self.night / "A1.session.json", {"started": self.ago(60), "ended": self.ago(2)})
        self.assertEqual(["#7"], working())
        self.state(status="done")
        self.assertEqual([], working())

    def test_an_executor_that_died_keeps_its_log(self):
        self.put(self.night / "A1.pid", "0")
        self.transcript(said("the launch before"))
        path, at = self.working(said("last words"), session=OTHER)
        with mock.patch.object(read_nights, "_created", {path: at}.get):
            for status, session in (
                ("running", None),
                ("relaunch", SESSION),
                ("crash-hand-back", None),
                ("crash-hand-back", SESSION)
            ):
                self.state(status=status, session_id=session, absorbed="then")
                with self.subTest(status):
                    self.assertEqual(
                        "closing" if status == "running" else None,
                        (self.group()["at"] or {}).get("state"))
                    self.assertEqual("last words", self.runs.log(self.ask)["entries"][0]["text"])
            self.put(self.night / "A1.session.json", {"started": "then"})
            self.state(status="relaunch", session_id=SESSION)
            self.assertEqual("the launch before", self.runs.log(self.ask)["entries"][0]["text"])

    def test_an_ended_session_with_no_id_is_found_by_its_recorded_transcript(self):
        path = self.transcript(said("one"))
        self.transcript(said("the owner's"), session=OTHER)
        self.state(status="handed-back", session_id=None, transcript=str(path))
        self.assertEqual("one", self.runs.log(self.ask)["entries"][0]["text"])

    def test_an_odd_transcript_line_does_not_stop_the_page(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running")
        path, _ = self.working({"message": "text"}, {"message": [1]}, 7)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("[" * 200_000 + "\n" + json.dumps(said("after")) + "\n")
        self.assertEqual("after", self.group()["last"])

    def test_an_unchanged_file_is_opened_once(self):
        self.put(self.night / "A1.json", {"pr": 1})
        self.group()
        with mock.patch.object(Path, "read_text", side_effect=AssertionError("opened again")):
            self.assertEqual(1, self.group()["pr"])
        self.put(self.night / "A1.json", {"pr": 123})
        self.assertEqual(123, self.group()["pr"])

    def test_files_out_of_shape_do_not_stop_the_page(self):
        for name, text in (("A1.json", '{"rounds": 3, "pr"'), ("A1.session.json", "[]"), ("A1.pid", "x")):
            self.put(self.night / name, text)
        self.state(rows=5, usage=[], status="running", launched=4, worktree=None, issues=5)
        self.assertEqual(("A1", []), tuple(self.group()[k] for k in ("title", "issues")))
        self.put(self.night / "A1.json", {"rounds": 3})
        self.assertEqual(3, self.group()["rounds"])
        self.put(self.night / "state.json", "{")
        self.assertEqual([], self.runs.overview(5)["nights"][0]["groups"])

    def test_an_old_run_is_listed_only_while_it_is_open(self):
        self.put(
            self.repo / "artifacts" / "dispatch" / "20260202-010101" / "state.json",
            {"groups": {"B1": {"status": "done"}}})
        self.assertEqual(2, len(self.runs.overview(1)["nights"]))
        self.put(self.night / "report.md", "done")
        self.assertEqual(["20260202-010101"], [n["run"] for n in self.runs.overview(1)["nights"]])

    def test_a_run_directory_with_no_groups_takes_no_place(self):
        self.put(self.night / "report.md", "done")
        self.put(self.repo / "artifacts" / "dispatch" / "20260202-010101" / "report.md", "")
        self.assertEqual([RUN], [n["run"] for n in self.runs.overview(1)["nights"]])

    def test_a_conductor_run_shows_its_steps_and_questions(self):
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", f"{RUN}\n")
        self.put(base / RUN / "state.json", {"run": RUN, "sessions": [SESSION, "../x"]})
        cond = {"type": "issue-closed", "number": 7}
        self.put(
            base / RUN / "plan.json",
            [{"id": "S1", "repo": "shop", "kind": "wait", "status": "running", "cond": cond}])
        self.put(base / RUN / "questions.json", {"Q1": {"text": "Which?", "repo": "shop", "issue": 7, "answer": None}})
        self.put(self.projects / project_slug(str(self.root)) / f"{SESSION}.jsonl", json.dumps(said("Hi")) + "\n")
        run = self.runs.overview(5)["conducts"][0]
        self.assertEqual(
            (True, True, "S1", cond, "Which?"),
            (run["open"], run["log"], run["steps"][0]["id"], run["steps"][0]["cond"], run["questions"][0]["text"]))
        self.assertEqual("Hi", self.runs.log({"conduct": "1", "run": RUN})["entries"][0]["text"])

    def test_a_step_says_which_night_it_is_and_what_it_waits_for(self):
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        self.put(
            base / RUN / "plan.json",
            [
                {"id": "S1", "repo": "shop", "kind": "run", "status": "running", "after": [], "blocked_by": []},
                {"id": "S2", "repo": "shop", "kind": "run", "status": "pending", "after": ["S1"], "blocked_by": ["Q1"]}])
        self.put(
            base / RUN / "children.json",
            {"S1": {"repo": "shop", "run": RUN, "launched": "2026-01-01T01:01:01+00:00"}})
        steps = self.runs.overview(5)["conducts"][0]["steps"]
        self.assertEqual(
            [(RUN, "2026-01-01T01:01:01+00:00", [], []), (None, None, ["S1"], ["Q1"])],
            [tuple(step[key] for key in ("night", "launched", "after", "blocked_by")) for step in steps])

    def test_an_open_conductor_run_shows_the_minutes_last_read_and_each_targets_runner(self):
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        self.put(base / RUN / "state.json", {"run": RUN})
        shown = lambda: self.runs.overview(5)["conducts"][0]["minutes"]  # noqa: E731
        self.assertIsNone(shown())
        read = {
            "at": "2026-01-01T01:02:03+00:00",
            "left": 862,
            "included": 2000,
            "reserve": 200,
            "bound": 10,
            "ends": None,
            "advice": "overflow",
            "repos": {"o/secret-shop": {"minutes": 1138}},
            "runners": {
                "o/secret-shop": {"queued": 3, "running": 1, "wait": 14.2, "busy": 80, "waited": 2},
                "o/secret-till": {"why": "403"}}}
        self.put(base / RUN / "minutes.json", read)
        self.assertEqual(
            {
                "at": read["at"],
                "left": 862,
                "included": 2000,
                "reserve": 200,
                "bound": 10,
                "ends": None,
                "advice": "overflow",
                "why": None,
                "runners": [
                    {
                        "name": "secret-shop",
                        "paused": False,
                        "running": 1,
                        "queued": 3,
                        "wait": 14.2,
                        "busy": 80},
                    {"name": "secret-till", "paused": False, "why": "403"}]},
            shown())
        # The plan pauses both: what runs still stands there, and a queue or an unread runner does not.
        self.put(
            base / RUN / "plan.json",
            [
                {
                    "id": "s1",
                    "repo": None,
                    "kind": "wait",
                    "status": "running",
                    "after": [],
                    "cond": {"type": "date", "until": "2099-01-01"}},
                *({"id": sid, "repo": repo, "kind": "run", "status": "pending", "after": ["s1"]}
                  for sid, repo in (("s2", "secret-shop"), ("s3", "secret-till")))])
        self.assertEqual([("secret-shop", True)], [(each["name"], each["paused"]) for each in shown()["runners"]])
        self.put(
            base / RUN / "minutes.json",
            {**read, "runners": {"o/secret-shop": {"queued": 3, "running": 0, "wait": 14.2, "busy": 80}}})
        self.assertEqual([], shown()["runners"])
        (base / RUN / "plan.json").unlink()
        # Unread is said as unread: neither none left nor an empty queue.
        self.put(
            base / RUN / "minutes.json",
            {"at": read["at"], "left": None, "advice": "local", "why": "GitHub answered 403"})
        self.assertEqual((None, "GitHub answered 403", []), tuple(shown()[key] for key in ("left", "why", "runners")))
        self.put(base / RUN / "minutes.json", {"runners": 5})
        self.assertEqual([], shown()["runners"])
        self.put(base / "open", "")
        self.assertIsNone(shown())

    def pooled(self, **state):
        """A made-up open run of `shop` alone, its one night running one executor of the two it holds."""
        self.run = self.root / "artifacts" / "conduct" / RUN
        self.put(self.run.parent / "open", RUN)
        now = datetime.now().astimezone().isoformat()
        self.put(
            self.run / "state.json",
            {
                "run": RUN,
                "pairs": 2,
                "range": [1, 4],
                "repos": ["shop"],
                "mode": "speed",
                "lang": "ru",
                "started": now,
                "machine": {"at": now, "use": 85, "queue": 12, "start": 0.31},
                **state})
        self.put(
            self.run / "plan.json",
            [{
                "id": "s1",
                "repo": "shop",
                "kind": "run",
                "status": "running",
                "after": [],
                "blocked_by": [],
                "trigger": "first run",
                "cond": None}])
        self.put(self.run / "children.json", {"s1": {"repo": "shop", "run": RUN, "launched": now}})
        self.put(self.repo / ".harness" / "config.json", {"repo": "o/shop", "task_list": ".todo/shop.md"})
        self.put(self.repo / ".claude" / "commands" / "dispatch.md", "--conducted")
        self.put(
            self.night / "state.json",
            {"run": RUN, "conducted": True, "pairs": 2, "groups": {"A1": {**self.entry, "status": "running"}}})
        self.runs.pooled = {}
        heavy = mock.patch.object(conduct_board.heavy_work, "HOME", self.root / "heavy-work")
        heavy.start()
        self.addCleanup(heavy.stop)

    def test_an_open_run_shows_the_executors_as_status_counts_them_and_a_closed_one_does_not(self):
        self.pooled()
        board, own = conduct_board, conduct_board.ROOT
        files = lambda: {path: path.read_bytes() for path in self.root.parent.rglob("*") if path.is_file()  # noqa: E731
                         and "viewer" not in path.parts}
        before = files()
        pool = self.runs.overview(5)["conducts"][0]["pool"]
        self.assertEqual((1, 2, [1, 4], "speed"), tuple(pool[key] for key in ("working", "limit", "range", "mode")))
        self.assertEqual({"use": "wait", "queue": "ok", "start": "bad"}, pool["machine"]["marks"])
        # It writes nothing, and leaves the board's checkout as it was.
        self.assertEqual((before, own), (files(), board.ROOT))
        with mock.patch.object(board, "ROOT", self.root):
            lines = board.status_lines(self.run)
        self.assertEqual(f"pairs {pool['limit']} of 1-4, free {pool['free']}", lines[1])
        self.assertEqual([part["why"][0]["text"] for part in pool["idle"]], [lines[2].partition("held by ")[2]])
        self.put(self.run.parent / "open", "")
        self.assertIsNone(self.runs.overview(5)["conducts"][0]["pool"])

    def test_a_reading_past_a_limit_is_told_from_the_second_in_a_row(self):
        self.pooled(machine=None)
        well, slow, queued = {"use": 44, "queue": 12, "start": 0.06}, {"use": 44, "queue": 12, "start": 1.62}, {
            "use": 44,
            "queue": 112,
            "start": 0.25}
        for minute, (read, again) in enumerate((
            (slow, False),
            (well, False),
            (queued, False),
            (slow, True),
            (queued, True),
            ({"why": "no counter"}, False),
            (slow, False),
            (well, False))):
            with self.subTest(minute=minute):
                read = {"at": f"2026-01-01T12:{minute:02}:00+00:00", **read}
                # A second pass by the same reading is no second reading.
                for _ in range(2):
                    conduct_board.keep_reading(self.run, read)
                    self.runs.pooled = {}
                    machine = self.runs.overview(5)["conducts"][0]["pool"]["machine"]
                    self.assertEqual(again, machine.get("again", False))
                    read = json.loads((self.run / "state.json").read_text(encoding="utf-8"))["machine"]

    def test_a_run_whose_executors_cannot_be_counted_says_so_in_its_own_row_alone(self):
        self.pooled()
        self.put(self.run / "children.json", "{")
        shown = self.runs.overview(5)["conducts"][0]
        self.assertEqual(["why", "machine"], list(shown["pool"]))
        self.assertEqual((85, "bad"), (shown["pool"]["machine"]["use"], shown["pool"]["machine"]["marks"]["start"]))
        self.assertIn("children.json", shown["pool"]["why"])
        self.assertEqual("s1", shown["steps"][0]["id"])
        for state, why in (
            ("{", "state.json не читается"),
            ({"machine": {"use": 85}}, "запись в state.json не того вида")
        ):
            self.put(self.run / "state.json", state)
            self.runs.pooled = {}
            self.assertEqual({"why": why}, self.runs.overview(5)["conducts"][0]["pool"]["machine"])

    def test_the_executors_are_counted_once_in_a_while_and_not_at_each_question(self):
        self.pooled()
        with mock.patch.object(conduct_board, "pool_facts", return_value={}) as asked:
            for _ in range(3):
                self.runs.overview(5)
            self.assertEqual(1, asked.call_count)
            with mock.patch.object(read_resources, "POOL_KEPT", 0):
                self.runs.overview(5)
            self.assertEqual(2, asked.call_count)

    def test_a_failed_night_is_superseded_by_a_later_launched_one_done_in_its_repository(self):
        base = self.root / "artifacts" / "conduct" / RUN
        # The plan lists a later night before an earlier one, so its order says nothing of which came after.
        plan = [
            ("done-later", "shop", "run", "done", "2026-01-03T00:00:00+02:00"),
            ("passed", "shop", "run", "failed", "2026-01-02T00:00:00+02:00"),
            ("last", "shop", "run", "failed", "2026-01-04T00:00:00+02:00"),
            ("elsewhere", "other", "run", "failed", "2026-01-02T00:00:00+02:00"),
            ("never", "shop", "run", "failed", None),
            ("wait", "shop", "wait", "failed", "2026-01-01T00:00:00+02:00"),
            ("awaited", "shop", "run", "failed", "2026-01-02T00:00:00+02:00"),
            ("stuck", "shop", "run", "pending", None),
            ("running", "other", "run", "running", "2026-01-03T00:00:00+02:00"),
            ("done-earlier", "shop", "run", "done", "2026-01-01T00:00:00+02:00")]
        # A step the plan still waits on holds it up, whatever ran since.
        after = {"stuck": ["awaited"], "done-later": ["passed"]}
        self.put(
            base / "plan.json",
            [{"id": sid, "repo": repo, "kind": kind, "status": status, "after": after.get(sid, [])}
             for sid, repo, kind, status, _ in plan])
        self.put(base / "children.json", {sid: {"launched": at} for sid, *_, at in plan if at})
        steps = self.runs.overview(5)["conducts"][0]["steps"]
        self.assertEqual(["passed"], [s["id"] for s in steps if s["superseded"]])

    def test_a_failed_wait_is_superseded_by_a_night_done_and_launched_after_it_ended(self):
        base = self.root / "artifacts" / "conduct" / RUN
        night = lambda sid, repo, at: ({"id": sid, "repo": repo, "kind": "run", "status": "done"}, {"launched": at})
        wait = lambda sid, repo, at: (
            {"id": sid, "repo": repo, "kind": "wait", "status": "failed"},
            {"ended": at} if at else {})
        steps = [
            night("night", "shop", "2026-01-03T00:00:00+02:00"),
            night("early", "other", "2026-01-01T00:00:00+02:00"),
            night("untimed", "bare", None),
            wait("passed", "shop", "2026-01-02T00:00:00+02:00"),
            wait("later-than-the-night", "other", "2026-01-02T00:00:00+02:00"),
            wait("awaited", "shop", "2026-01-02T00:00:00+02:00"),
            wait("no-end", "shop", None),
            wait("night-has-no-time", "bare", "2026-01-02T00:00:00+02:00"),
            wait("date", None, "2026-01-02T00:00:00+02:00"),
            ({"id": "stuck", "repo": "shop", "kind": "run", "status": "pending", "after": ["awaited"]}, {})]
        self.put(base / "plan.json", [step for step, _ in steps])
        self.put(base / "children.json", {step["id"]: child for step, child in steps})
        shown = self.runs.overview(5)["conducts"][0]["steps"]
        self.assertEqual(["passed"], [s["id"] for s in shown if s["superseded"]])

    def test_an_open_conductor_run_says_when_its_session_last_wrote(self):
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        self.put(base / RUN / "state.json", {"run": RUN, "sessions": [SESSION]})
        log = self.projects / project_slug(str(self.root)) / f"{SESSION}.jsonl"
        self.put(log, json.dumps(said("Hi")) + "\n")
        os.utime(log, (0, 1_000_000))
        self.assertEqual(1_000_000, self.runs.overview(5)["conducts"][0]["activity"])
        # A subagent writes to a folder of its own, and its session is not quiet while it does.
        agent = log.with_suffix("") / "subagents" / "agent-a.jsonl"
        self.put(agent, json.dumps(said("Reviewing")) + "\n")
        os.utime(agent, (0, 1_000_600))
        self.assertEqual(1_000_600, self.runs.overview(5)["conducts"][0]["activity"])
        # A closed run hangs on nothing.
        self.put(base / "open", "")
        self.assertIsNone(self.runs.overview(5)["conducts"][0]["activity"])


class CountTests(ListCase):
    def counts(self, **groups):
        """What the night says of `<group>=(status, *issues)`; A1's process is the one alive."""
        self.put(
            self.night / "state.json",
            {"groups": {
                gid: {"status": status, "keys": [f"#{n}" for n in issues]} for gid, (status, *issues) in groups.items()}})
        return brief(self.runs.overview(5)["nights"][0]["counts"])

    def test_issues_are_counted_and_not_groups(self):
        self.tasks(in_progress=[1, 2, 6], remaining=[8, 9, 10], tracking=[11], paused=[12])
        # The one handed back is in no hands, and stands.
        self.assertEqual(
            {
                "ready": 0,
                "done": 3,
                "running": 2,
                "standing": 5,
                "tracking": 1,
                "parts": {"tasks": ["shop#8", "shop#9", "shop#10"], "stopped": ["shop#6"], "paused": ["shop#12"]}},
            self.counts(A1=("running", 1, 2), B1=("done", 3, 4), B2=("verified", 5), B3=("handed-back", 6)))

    def test_a_sync_is_in_no_number(self):
        self.tasks()
        self.put(self.night / "sync-3.pid", f"{os.getpid()}\n")
        self.assertEqual(
            {"ready": 0, "running": 0, "standing": 0, "done": 0},
            self.counts(**{"sync-2": ("done",), "sync-3": ("running",)}))

    def test_running_syncs_are_counted_beside_the_issues(self):
        self.tasks(in_progress=[1])
        issues, sync = {"status": "running", "keys": ["#1"]}, {"status": "running", "kind": "sync", "keys": []}
        for gid in ("sync-2", "sync-3"):
            self.put(self.night / f"{gid}.pid", f"{os.getpid()}\n")
        # The row is in work in another session's hands where no executor of the night has it.
        for groups, running, syncing in (
            ({"sync-2": sync, "sync-3": sync}, 1, 2),
            ({"A1": issues, "sync-2": sync}, 1, 1),
            ({"A1": issues, "sync-9": sync, "sync-8": sync | {"status": "done"}}, 1, None)
        ):
            self.put(self.night / "state.json", {"groups": groups})
            with self.subTest(list(groups)):
                got = self.runs.overview(5)["nights"][0]["counts"]
                self.assertEqual((running, syncing), (got["running"], got["syncing"]))

    def test_an_issue_listed_again_is_not_done(self):
        for section in ("in_progress", "remaining", "tracking", "paused"):
            self.tasks(**{section: [3]})
            with self.subTest(section):
                self.assertEqual(1, self.counts(B1=("done", 3, 4))["done"])

    def test_a_merged_group_is_done_while_its_rows_wait_to_be_closed(self):
        self.tasks(in_progress=[3])
        self.assertEqual(1, self.counts(B1=("verified", 3))["done"])

    def test_an_issue_whose_next_part_runs_is_counted_once(self):
        self.tasks(in_progress=[3])
        for config in ({"task_list": ".todo/shop.md"}, {}):
            self.put(self.repo / ".harness" / "config.json", config)
            got = self.counts(A1=("running", 3), B1=("done", 3))
            self.assertEqual((0, 1), (got["done"], got["running"]), config)

    def test_a_list_that_cannot_be_read_is_named_and_leaves_its_numbers_out(self):
        unread = {"done": 1, "running": 0, "unread": ["shop"]}
        self.assertEqual(unread, self.counts(B1=("done", 3)))
        self.put(self.root.parent / ".todo" / "shop.md", "## Remaining\n\n| half")
        self.assertEqual(unread, self.counts(B1=("done", 3)))
        self.tasks(remaining=[8])
        self.assertEqual(1, self.counts(B1=("done", 3))["standing"])
        for config in ("{", {}, {"task_list": 5}, {"task_list": ""}):
            self.put(self.repo / ".harness" / "config.json", config)
            with self.subTest(config):
                self.assertEqual(unread, self.counts(B1=("done", 3)))

    def test_a_finished_night_says_what_it_finished_and_what_it_left_standing(self):
        # The list is today's, so it says nothing of this night.
        self.tasks(remaining=[4, 8])
        self.put(self.night / "report.md", "done")
        for result, done, left in (
            ({"questions": [{"issue": 3}], "left": [{"issue": 6}, {"issue": 8}]}, 1, 4),
            ({}, 3, 1),
            ("{", 3, 1),
            ({"questions": 5, "left": [7, {"issue": []}]}, 3, 1)
        ):
            self.put(self.night / "result.json", result)
            with self.subTest(result):
                self.assertEqual(
                    {"done": done, "standing": left},
                    self.counts(B1=("done", 3, 4), B2=("handed-back", 5), B3=("done", 6)))

    def test_keys_out_of_shape_are_passed_over(self):
        for keys in (5, None, [[], 7]):
            self.state(keys=keys)
            self.assertEqual(0, self.runs.overview(5)["nights"][0]["counts"]["done"])


class PrivateTargetTests(ListCase):
    def test_the_private_targets_come_from_the_owners_list_beside_the_checkouts(self):
        self.put(self.root / ".harness" / "conduct.json", {"private": True, "repos": ["shop"]})
        (self.root.parent / "secret-shop").mkdir()
        self.assertEqual(["shop"], list(self.runs.repos()))
        self.put(
            self.root.parent / ".private" / "harness-targets.json",
            [{"repo": "o/secret-shop", "checks": ["build"], "config": {"repo": "o/secret-shop"}}])
        self.assertEqual(["shop", "secret-shop"], list(self.runs.repos()))


class TotalTests(ListCase):
    """A conductor run over two repositories, `shop` and `shed`, each with a task list of its own."""

    def setUp(self):
        super().setUp()
        self.shed, self.barn = self.root.parent / "shed", self.root.parent / "barn"
        self.put(self.root / ".harness" / "conduct.json", {"repos": ["shop", "shed", "barn"]})
        self.put(self.shed / ".harness" / "config.json", {"task_list": ".todo/shed.md"})
        self.conductor = self.root / "artifacts" / "conduct"
        self.put(self.conductor / "open", RUN)
        self.put(self.conductor / RUN / "state.json", {"repos": ["shop", "shed"]})
        self.tasks()
        self.tasks("shed")

    def began(self, run, *groups, repo=None, conducted=True, ended=False):
        """A night of `(status, *issues)` groups; the first one's process is alive."""
        night = (repo or self.repo) / "artifacts" / "dispatch" / run
        self.put(night / "A0.pid", f"{os.getpid()}\n")
        self.put(
            night / "state.json",
            {
                "conducted": conducted,
                "groups": {
                   f"A{i}": {"status": status, "keys": [f"#{n}" for n in issues]} for i, (status, *issues) in enumerate(groups)}})
        if ended:
            self.put(night / "report.md", "done")
        return night

    def total(self, at=0, limit=5):
        counts = self.runs.overview(limit)["conducts"][at]["counts"]
        return brief(counts)

    def test_every_repository_of_the_run_is_counted(self):
        self.tasks(in_progress=[1], remaining=[8, 9], paused=[12])
        self.tasks("shed", remaining=[8], paused=[13, 14])
        self.began("20260101-020202", ("running", 1), ("done", 3, 4))
        # The same number in another repository is another issue.
        self.began("20260101-020202", ("done", 3), repo=self.shed, ended=True)
        self.assertEqual(
            {
                "ready": 0,
                "done": 3,
                "running": 1,
                "standing": 6,
                "parts": {"tasks": ["shop#8", "shop#9", "shed#8"], "paused": ["shop#12", "shed#13", "shed#14"]}},
            self.total())

    def test_the_total_of_what_runs_is_the_sum_of_the_headings(self):
        sync = {"status": "running", "kind": "sync"}
        for repo, groups in (
            (self.repo, {"A0": {"status": "running", "keys": ["#1", "#2"]}, "sync-1": sync}),
            (self.shed, {"sync-2": sync, "sync-3": sync})
        ):
            night = repo / "artifacts" / "dispatch" / "20260101-020202"
            self.put(night / "state.json", {"groups": groups})
            for gid in groups:
                self.put(night / f"{gid}.pid", f"{os.getpid()}\n")
        shown = self.runs.overview(5)
        heads = [n["counts"] for n in shown["nights"] if n["run"] == "20260101-020202"]
        total = shown["conducts"][0]["counts"]
        for key, expected in (("running", 2), ("syncing", 3)):
            self.assertEqual((expected, expected), (total[key], sum(c[key] or 0 for c in heads)), key)

    def test_a_repository_with_no_night_yet_has_its_list_counted(self):
        self.tasks("shed", remaining=[8, 9])
        self.assertEqual(
            {"ready": 0, "done": 0, "running": 0, "standing": 2, "parts": {"tasks": ["shed#8", "shed#9"]}},
            self.total())

    def test_an_issue_of_two_nights_is_counted_once(self):
        self.began("20260101-020202", ("done", 3, 4), ended=True)
        for status, listed, done, running in (
            ("done", {}, 2, 0),
            ("running", {"in_progress": [3]}, 1, 1),
            ("handed-back", {"remaining": [3]}, 1, 0)
        ):
            self.tasks(**listed)
            self.began("20260101-030303", (status, 3))
            with self.subTest(status):
                got = self.total()
                self.assertEqual((done, running), (got["done"], got["running"]))

    def test_an_issue_a_night_left_open_is_not_done(self):
        night = self.began("20260101-020202", ("done", 3, 4), ended=True)
        self.put(night / "result.json", {"left": [{"issue": 3}]})
        self.assertEqual(1, self.total()["done"])

    def test_a_finished_run_goes_by_what_its_last_night_left_open(self):
        self.put(self.conductor / "open", "")
        held, ended = {"left": [{"issue": 3}]}, {}
        for first, status, second, done, left in ((ended, "handed-back", held, 0, 1), (held, "done", ended, 1, 0)):
            self.put(self.began("20260101-020202", ("done", 3), ended=True) / "result.json", first)
            self.put(self.began("20260101-030303", (status, 3), ended=True) / "result.json", second)
            with self.subTest(status):
                self.assertEqual({"done": done, "standing": left}, self.total())

    def test_a_merged_group_its_night_ended_without_closing_is_done(self):
        self.tasks(in_progress=[3])
        self.began("20260101-020202", ("handed-back", 4), ("verified", 3), ended=True)
        self.assertEqual(1, self.total()["done"])

    def test_only_the_nights_begun_during_the_run_are_counted(self):
        self.began("20251231-010101", ("done", 3), ended=True)
        self.began("20251231-020202", ("running", 4), conducted=False)
        self.began("20260101-020202", ("done", 5))
        self.put(self.conductor / "20260101-030303" / "state.json", {"repos": ["shop"]})
        self.began("20260101-040404", ("done", 6))
        # The newer run is not open, so it says what it finished and left; the open one counts to this minute.
        self.assertEqual(({"done": 1, "standing": 0}, 2), (self.total(), self.total(at=1)["done"]))

    def test_a_finished_run_counts_no_night_begun_after_it_closed(self):
        self.began("20260101-020202", ("done", 3), ended=True)
        later = self.began("20260101-030303", ("done", 4), conducted=False, ended=True)
        self.put(self.conductor / "open", "")
        self.put(self.conductor / RUN / "report.md", "done")
        os.utime(self.conductor / RUN / "report.md", (0, datetime(2026, 1, 1, 2, 30).timestamp()))
        self.assertEqual({"done": 1, "standing": 0}, self.total())
        self.put(later / "state.json", {"conducted": False, "groups": {"A0": {"status": "done", "keys": ["#4"]}}})
        self.put(self.conductor / RUN / "report.md", "done")
        self.assertEqual({"done": 2, "standing": 0}, self.total())

    def test_a_night_the_owner_started_is_counted_with_its_list(self):
        self.put(self.barn / ".harness" / "config.json", {"task_list": ".todo/barn.md"})
        self.tasks("barn", remaining=[8, 9])
        self.began("20260101-020202", ("running", 1), ("done", 3), conducted=False)
        self.assertEqual({"ready": 0, "done": 1, "running": 1, "standing": 0}, self.total())
        self.began("20260101-020202", ("running", 1), ("done", 3), repo=self.barn, conducted=False)
        self.assertEqual(
            {"ready": 0, "done": 2, "running": 2, "standing": 2, "parts": {"tasks": ["barn#8", "barn#9"]}},
            self.total())

    def test_a_run_directory_that_is_no_dispatch_night_is_passed_over(self):
        self.tasks("barn", remaining=[8])
        for kind, groups in (("conduct", {}), ("deps", {"R1": {"status": "done", "keys": ["#3"]}})):
            self.put(
                self.barn / "artifacts" / "dispatch" / "20260101-020202" / "state.json",
                {"kind": kind, "groups": groups})
            with self.subTest(kind):
                self.assertEqual({"ready": 0, "done": 0, "running": 0, "standing": 0}, self.total())

    def test_an_older_night_the_run_went_on_with_is_counted(self):
        for repo in (self.repo, self.shed):
            self.began("20251231-010101", ("running", 1), ("done", 3), repo=repo)
        self.put(
            self.conductor / RUN / "children.json",
            {"s1": {"repo": "shop", "run": "20251231-010101"}, "s2": 5, "s3": {"repo": "shop", "run": []}})
        self.assertEqual({"ready": 0, "done": 1, "running": 1, "standing": 0}, self.total())

    def test_every_night_is_counted_however_few_are_listed(self):
        for hour in range(2, 6):
            self.began(f"20260101-0{hour}0000", ("done", hour), ended=True)
        self.assertEqual(4, self.total(limit=1)["done"])

    def test_a_finished_run_says_what_it_finished_and_what_it_left_standing(self):
        self.began("20260101-020202", ("done", 3), ended=True)
        self.began("20260202-020202", ("done", 4, 5))
        self.put(self.conductor / "open", "20260202-010101")
        self.put(self.conductor / "20260202-010101" / "state.json", {"repos": ["shop"]})
        self.assertEqual({"ready": 0, "done": 2, "running": 0, "standing": 0}, self.total())
        self.assertEqual({"done": 1, "standing": 0}, self.total(at=1))
        # The survey it ended on has all that was open then, one merged since the reading and a tracked one aside.
        issues = [{"number": n, "class": kind} for n, kind in (
            (3, "ready"),
            (6, "owner"),
            (7, "paused"),
            (8, "tracking"))]
        self.put(
            self.conductor / RUN / "survey.json",
            {"shop": {"issues": issues}, "shed": {"issues": [{"number": 3, "class": "dated"}]}})
        self.assertEqual({"done": 1, "standing": 3}, self.total(at=1))

    def test_a_list_that_cannot_be_read_is_named_beside_the_sum_of_the_others(self):
        self.tasks(remaining=[8])
        self.began("20260101-020202", ("done", 3))
        self.assertEqual(1, self.total()["standing"])
        self.put(self.conductor / RUN / "state.json", {"repos": ["shop", "shed", "absent"]})
        rest = {"ready": 0, "done": 1, "running": 0, "standing": 1, "parts": {"tasks": ["shop#8"]}}
        self.assertEqual({**rest, "unread": ["absent"]}, self.total())
        self.put(self.conductor / RUN / "state.json", {"repos": ["shop", "shed"]})
        self.put(self.root.parent / ".todo" / "shed.md", "## Remaining\n\n| half")
        self.assertEqual({**rest, "unread": ["shed"]}, self.total())
        self.put(self.root.parent / ".todo" / "shop.md", "## Remaining\n\n| half")
        self.assertEqual({"done": 1, "running": 0, "unread": ["shed", "shop"]}, self.total())

    def day(self, *names):
        """What the heading of the run says of today, and those of the open nights of `names`."""
        shown = self.runs.overview(5)
        heads = [
            shown["conducts"][0]["counts"],
            *(next(n["counts"] for n in shown["nights"] if n["repo"] == name) for name in names)]
        return [(
            None if head["filed"] is None else len(head["filed"]),
            *(head[key] for key in ("done", "done_today", "others", "untold")))
                for head in heads]

    def github(self):
        for name in ("shop", "shed"):
            self.put(
                self.root.parent / name / ".harness" / "config.json",
                {"repo": f"own/{name}", "task_list": f".todo/{name}.md"})

    def test_what_came_and_what_others_closed_today_is_told_with_the_repositories_it_is_not_known_of(self):
        day = self.one_day()
        today, before = day.isoformat(), (day - timedelta(days=1)).isoformat()
        self.github()
        self.assertEqual([(None, 0, 0, None, ["shed", "shop"])], self.day())
        self.pulls["own/shop"] = {"today": {"day": today, "since": None, "filed": self.filed(1, 2, 3), "gone": [1]}}, ""
        for day, told in ((today, (5, 0, 0, 5, None)), (before, (3, 0, 0, 1, ["shed"]))):
            self.pulls["own/shed"] = {"today": {
                "day": day,
                "since": None,
                "filed": self.filed(5, 6),
                "gone": [1, 2, 3, 4]}}, ""
            with self.subTest(day):
                self.assertEqual([told], self.day())
        # One the run names that is not on the disk is read by nobody.
        self.put(self.conductor / RUN / "state.json", {"repos": ["shop", "absent"]})
        self.assertEqual([(3, 0, 0, 1, ["absent"])], self.day())

    @staticmethod
    def filed(*numbers, closed=(), paused=()):
        return [{
            "number": n,
            "at": "2026-01-01T00:00:00Z",
            "title": f"Filed {n}",
            "labels": ["high", "bug", *["Paused"] * (n in paused)],
            "closed": n in closed} for n in numbers]

    def test_what_was_filed_today_adds_up_over_the_cards_and_is_told_by_its_tasks(self):
        self.github()
        today = self.one_day().isoformat()
        for repo, number in ((self.repo, 3), (self.shed, 4), (self.barn, 5)):
            self.began("20260101-020202", ("done", number), repo=repo)
        self.pulls["own/shop"] = {"today": {
            "day": today,
            "since": 40,
            "filed": self.filed(7, 8, 9, closed=(7, 9), paused=(8, 9)),
            "gone": [7, 9]}}, ""
        self.pulls["own/shed"] = {"today": {"day": today, "since": 2, "filed": [], "gone": []}}, ""
        shown = self.runs.overview(5)
        run, cards = shown["conducts"][0]["counts"], {night["repo"]: night["counts"] for night in shown["nights"]}
        # One with nothing filed is told from one nobody has read.
        self.assertEqual(
            {"shop": ["shop#7", "shop#8", "shop#9"], "shed": [], "barn": None},
            {name: card["filed"] for name, card in cards.items()})
        self.assertEqual([each for name in ("shop", "shed") for each in cards[name]["filed"]], run["filed"])
        self.assertEqual((42, 1, ["barn"]), (run["filed_since"], run["filed_paused"], run["untold"]))
        self.assertEqual(
            [(40, 1), (2, None), (None, None)],
            [(cards[name]["filed_since"], cards[name]["filed_paused"]) for name in ("shop", "shed", "barn")])
        self.assertEqual(
            {
                "title": "Filed 7",
                "severity": "high",
                "kind": "bug",
                "why": "закрыта",
                "url": "https://github.com/own/shop/issues/7"},
            shown["tasks"]["shop#7"])
        self.assertEqual("на паузе", shown["tasks"]["shop#8"]["why"])

    def test_what_others_closed_is_counted_by_the_issues_numbers(self):
        self.github()
        today = self.one_day()
        night = self.began(
            "20260101-020202",
            ("running", 1),
            ("done", 3, 4),
            ("done", 5),
            ("merged-claimed", 6),
            ("handed-back", 7),
            ("verified", 8))
        for group in ("A1", "A5"):
            self.put(night / f"{group}.session.json", {"ended": noon(today)})
        self.pulls["own/shed"] = {"today": {"day": today.isoformat(), "since": None, "filed": [], "gone": []}}, ""
        # The third group ended before today, the fourth's merge is claimed, and the first's issue closes as its executor ends.
        for gone, others in (
            ([], 0),
            ([3], 0),
            ([3, 4, 5, 6, 8], 0),
            ([1], 0),
            ([7], 1),
            ([3, 20, 21], 2),
            ([20, 21, 22, 23, 24], 5)
        ):
            self.pulls["own/shop"] = {"today": {"day": today.isoformat(), "since": None, "filed": [], "gone": gone}}, ""
            with self.subTest(gone):
                self.assertEqual([(0, 4, 3, others, None)] * 2, self.day("shop"))
        # An executor that has ended keeps its group's status until the dispatcher reads its result.
        self.pulls["own/shop"] = {"today": {
            "day": today.isoformat(),
            "since": None,
            "filed": [],
            "gone": [1, 20, 21, 22, 23, 24]}}, ""
        self.put(night / "A0.session.json", {"ended": noon(today)})
        self.assertEqual([(0, 4, 3, 5, None)] * 2, self.day("shop"))
        # The same number of another repository is another issue.
        self.pulls["own/shed"] = {"today": {"day": today.isoformat(), "since": None, "filed": [], "gone": [3]}}, ""
        self.assertEqual([(0, 4, 3, 6, None), (0, 4, 3, 5, None)], self.day("shop"))
        # One the night left open and somebody closed later is not the night's.
        self.put(night / "result.json", {"left": [{"issue": 3}, {"issue": 6}]})
        self.put(night / "report.md", "")
        self.pulls["own/shop"] = {"today": {"day": today.isoformat(), "since": None, "filed": [], "gone": [3, 4, 6]}}, ""
        self.assertEqual([(0, 3, 2, 3, None)], self.day())

    def test_the_agents_in_work_are_told_with_the_groups_of_several_tasks(self):
        self.tasks(in_progress=[1, 2, 3, 4])
        night = self.began("20260101-020202", ("running", 2, 1), ("running", 3), ("running", 4), ("done", 9, 8))
        self.put(
            self.shed / "artifacts" / "dispatch" / "20260101-020202" / "state.json",
            {"groups": {"sync-1": {"status": "running", "kind": "sync", "keys": []}}})
        for pid in (
            night / "A1.pid",
            night / "A2.pid",
            self.shed / "artifacts" / "dispatch" / "20260101-020202" / "sync-1.pid"
        ):
            self.put(pid, f"{os.getpid()}\n")
        shown = self.runs.overview(5)
        crews = [{"repo": "shop", "group": "A0", "tasks": ["shop#1", "shop#2"]}]
        heads = {n["repo"]: n["counts"] for n in shown["nights"]}
        self.assertEqual(
            [(4, 4, crews), (4, 3, crews), (0, 1, [])],
            [tuple(counts[key] for key in ("running", "agents", "crews"))
            for counts in (shown["conducts"][0]["counts"], heads["shop"], heads["shed"])])

    def test_a_reading_of_github_that_fails_says_nothing_until_the_last_good_one_is_old(self):
        self.github()
        today = self.one_day().isoformat()
        for repo, number in ((self.repo, 3), (self.shed, 4)):
            self.began("20260101-020202", ("done", number), repo=repo)

        def read(name, minutes, why=""):
            at = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
            self.pulls[f"own/{name}"] = {
                "today": {"day": today, "since": None, "filed": self.filed(7, 8), "gone": [20]},
                "at": at}, why
            return at

        def heads():
            shown = self.runs.overview(5)
            wrong = [each["name"] for each in shown["sources"] if each["name"].endswith(": GitHub") and each["wrong"]]
            return shown["conducts"][0]["counts"], {night["repo"]: night["counts"] for night in shown["nights"]}, wrong
        read("shop", 1)
        read("shed", 1)
        good = heads()
        read("shop", 14, "HTTP 502")
        self.assertEqual(good, heads())
        self.assertEqual((None, []), (good[0]["stale"], good[2]))
        # Old, it keeps its numbers and says of when they are.
        at = read("shop", 16, "HTTP 502")
        run, cards, wrong = heads()
        self.assertEqual(
            [{"at": at, "repos": ["shop"], "held": False}, {"at": at, "repos": None, "held": False}, None],
            [run["stale"], cards["shop"]["stale"], cards["shed"]["stale"]])
        self.assertEqual(({**good[0], "stale": run["stale"]}, ["shop: GitHub"]), (run, wrong))
        # With none of them answering no name is told, and the numbers are of the oldest reading.
        oldest = read("shed", 30, "HTTP 502")
        self.assertEqual({"at": oldest, "repos": None, "held": False}, heads()[0]["stale"])
        # The viewer asks nothing near the end of the hourly limit, which is no silence of GitHub's either.
        with mock.patch.object(
            gh_limit,
            "worst",
            lambda: types.SimpleNamespace(share=100, reset=time.time() + 60, at=time.time())
        ):
            spent = read_pulls.unasked()
            self.assertFalse(heads()[0]["stale"]["held"])
        # What the last try met counts, and not the limit as it is by now.
        read("shop", 30, spent)
        self.assertFalse(heads()[0]["stale"]["held"])
        read("shed", 30, spent)
        self.assertTrue(heads()[0]["stale"]["held"])
        # A page nobody had open asks anew, and that nobody asked is no silence of GitHub's.
        read("shop", 40)
        read("shed", 1)
        self.assertIsNone(heads()[0]["stale"])
        # One that never answered is still being read.
        self.pulls["own/shop"] = {}, "HTTP 502"
        run, cards, _ = heads()
        self.assertEqual((None, ["shop"], None), (run["stale"], run["untold"], cards["shop"]["filed"]))

    def test_an_open_sync_and_pull_requests_that_cannot_be_read_are_told_apart_from_the_tasks(self):
        self.tasks(remaining=[8])
        self.put(self.repo / ".harness" / "config.json", {"repo": "own/shop", "task_list": ".todo/shop.md"})
        at = "2026-01-01T00:00:00+00:00"
        self.pulls["own/shop"] = {"sync": {"number": 90, "commit": "abc1234"}, "at": at}, "HTTP 502"
        self.assertEqual(
            {
                "ready": 0,
                "done": 0,
                "running": 0,
                "standing": 1,
                "parts": {"tasks": ["shop#8"]},
                "syncs": 1,
                "stale": {"at": at, "repos": ["shop"], "held": False}},
            self.total())

    def test_a_run_that_names_no_repository_has_no_total(self):
        for repos in (None, 5, [], [7, []]):
            self.put(self.conductor / RUN / "state.json", {"repos": repos})
            with self.subTest(repos):
                self.assertIsNone(self.total())



class HandedBackTests(Case):
    """A group of two issues a night handed back, by what GitHub, the list and the open run's questions say of them now."""
    row, tasks = staticmethod(test_read_graph.GraphTests.row), test_read_graph.GraphTests.tasks

    def setUp(self):
        super().setUp()
        self.conductor = self.root / "artifacts" / "conduct"
        self.put(self.conductor / "open", RUN)
        self.put(self.conductor / RUN / "state.json", {"repos": ["shop"]})
        self.tasks(self.row(4, "OWNER"), self.row(5, "OWNER"))
        self.state(
            status="returned",
            closed_from="handed-back",
            reason="close it, please",
            keys=["#4", "#5"],
            issues=[4, 5],
            rows=[self.row(number)[1] for number in (4, 5)])
        self.put(self.night / "A1.session.json", {"ended": "2026-01-01T02:00:00+00:00"})

    def github(self, *still, at="2026-01-01T03:00:00+00:00", **pulls):
        self.pulls["own/shop"] = {"labels": {number: [] for number in still}, "at": at, "pulls": pulls.get("made", {})}, ""

    def asked(self, *questions, holds=()):
        """Questions about issues, each (issue, whether it is answered); an answer about one of `holds` puts it off."""
        numbered = enumerate(questions, 1)
        self.put(
            self.conductor / RUN / "questions.json",
            {f"Q{at}": {
                "kind": "answer",
                "text": "Close it?",
                "repo": "shop",
                "issue": number,
                "answer": "yes" if answered else None,
                "answered": "2026-01-01T02:30:00+00:00" if answered else None,
                "holds": number in holds} for at, (number, answered) in numbered})

    def told(self):
        group = self.group()
        return group["status"], group.get("answers"), [task["id"] for task in group["tasks"] if task.get("closed")]

    def waiting(self):
        yours = self.runs.graph()["yours"]
        return [each["id"] for each in yours["now"]], [each["number"] for each in yours["conductor"]]

    def test_one_whose_issues_are_closed_waits_for_nobody(self):
        self.asked((4, True))
        self.github()
        self.assertEqual((("unchanged", ["Q1"], []), ([], [])), (self.told(), self.waiting()))
        self.assertEqual("", self.group()["reason"])
        # Its rows stay in the list until a night reads it, and are counted nowhere meanwhile.
        self.assertEqual(0, self.runs.graph()["repos"][0]["summary"]["standing"])
        self.asked()
        self.assertEqual(("unchanged", [], []), self.told())

    def test_one_closed_by_a_merge_is_not_said_to_be_without_a_change(self):
        for state, status in (("merged", "shut"), ("closed", "unchanged")):
            self.github(made={9: {"title": "", "state": state, "issues": [4]}})
            with self.subTest(state):
                self.assertEqual(status, self.told()[0])

    def test_a_reading_older_than_the_hand_back_and_none_at_all_close_nothing(self):
        self.github(at="2026-01-01T01:30:00+00:00")
        self.assertEqual("conductor", self.told()[0])
        self.pulls.clear()
        self.assertEqual("conductor", self.told()[0])

    def test_one_closed_in_part_is_judged_by_the_rest_and_says_which_is_closed(self):
        self.github(5)
        self.assertEqual((("conductor", None, ["#4"]), ([], [5])), (self.told(), self.waiting()))
        self.asked((5, False))
        self.assertEqual((("handed-back", None, ["#4"]), (["shop#5"], [])), (self.told(), self.waiting()))
        self.asked((5, True))
        self.assertEqual((("decided", ["Q1"], ["#4"]), ([], [])), (self.told(), self.waiting()))

    def test_one_answered_and_open_waits_for_the_next_night(self):
        self.github(4, 5)
        self.asked((4, True), (5, True))
        self.assertEqual((("decided", ["Q1", "Q2"], []), ([], [])), (self.told(), self.waiting()))

    def test_a_red_main_that_is_closed_holds_no_task_for_the_night_that_recorded_it(self):
        self.tasks(self.row(4, "OWNER", title="main is red: ci"), self.row(5, "OWNER"), self.row(6, group="B1"))
        path = self.night / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        self.put(path, {**state, "held_back": {"B1": "main is red, and only its fix launches"}})
        for still, part in (((4, 5, 6), "main"), ((5, 6), "ready")):
            self.github(*still)
            with self.subTest(part):
                self.assertEqual(part, next(node["part"] for node in self.runs.graph()["nodes"] if node["number"] == 6))

    def test_the_paths_a_closed_issue_names_are_no_longer_its_groups(self):
        self.tasks(self.row(4, "OWNER"), self.row(5))
        self.put(self.night / "bodies" / "4.txt", "T\n\nChange `src/a.py`.")
        self.put(self.night / "bodies" / "5.txt", "T\n\nMake it better.")
        self.github(5)
        self.assertEqual("files", next(node["part"] for node in self.runs.graph()["nodes"] if node["number"] == 5))

    def test_one_answered_and_still_held_is_not_said_to_wait_for_a_night(self):
        self.github(4, 5, 8)
        for holds in ((4, 5), (5,)):
            self.asked((4, True), (5, True), holds=holds)
            with self.subTest(holds):
                self.assertEqual(("held", ["Q1", "Q2"], []), self.told())
        # In groups of their own the one is taken without the other.
        self.tasks(self.row(4, "OWNER"), self.row(5, "OWNER", group="B1"))
        self.assertEqual(("decided", ["Q1", "Q2"], []), self.told())
        self.asked((4, True), (5, True))
        self.tasks(self.row(4, "OWNER; #8"), self.row(5, "OWNER; #8"), self.row(8, group="B1"))
        self.assertEqual(("tasks", ["Q1", "Q2"], []), self.told())

    def test_one_asked_of_the_owner_is_theirs_with_what_it_asked(self):
        self.github(4, 5)
        self.asked((4, False))
        self.assertEqual((("handed-back", None, []), (["shop#4"], [])), (self.told(), self.waiting()))
        self.assertEqual("close it, please", self.group()["reason"])

    def test_one_not_asked_about_yet_is_the_conductors_and_with_no_run_open_the_owners(self):
        self.github(4, 5)
        self.assertEqual((("conductor", None, []), ([], [4])), (self.told(), self.waiting()))
        self.put(self.conductor / "open", "")
        self.assertEqual((("handed-back", None, []), (["shop#4"], [])), (self.told(), self.waiting()))

    def test_one_put_off_or_taken_again_says_so(self):
        self.github(4, 5)
        for rows, status in (
            ([("Paused", f"| {number} | T | bug | cold | warm |") for number in (4, 5)], "paused"),
            ([self.row(number, "2099-01-01") for number in (4, 5)], "date"),
            ([("In progress", f"| A7 | {number} | T | b | s |") for number in (4, 5)], "retaken"),
            ([self.row(4), self.row(5, "2099-01-01", group="B1")], "decided"),
            ([], "handed-back")
        ):
            self.tasks(*rows)
            with self.subTest(status):
                self.assertEqual(status, self.told()[0])


class DepsNightTests(ListCase):
    """A /deps night beside the /dispatch night of its repository, and alone."""
    LATER = "20260101-020202"

    def setUp(self):
        super().setUp()
        self.put(self.repo / ".harness" / "config.json", {"repo": "own/shop", "task_list": ".todo/shop.md"})
        self.tasks(remaining=[7, 8])
        self.deps = self.night.parent / self.LATER

    def event(self, pr, state, action, outcome, oid="a"):
        return {
            "pr": pr,
            "title": f"chore(deps-dev): bump p{pr}",
            "oid": oid,
            "state": state,
            "action": action,
            "outcome": outcome}

    def noted(self, groups=None, **notes):
        self.put(
            self.deps / "state.json",
            {"run": self.LATER, "kind": "deps", "groups": groups or {}, "deps": {"events": [], "seen": {}, **notes}})

    def nights(self):
        return {night["run"]: night for night in self.runs.overview(5)["nights"]}

    def states(self):
        return {pull["number"]: pull["state"] for pull in self.nights()[self.LATER]["deps"]}

    def test_it_has_no_numbers_and_the_night_beside_it_has_the_repositorys(self):
        self.noted()
        nights = self.nights()
        self.assertEqual((None, [], True), tuple(nights[self.LATER][key] for key in ("counts", "deps", "open")))
        self.assertIsNone(nights[RUN]["deps"])
        self.assertEqual(2, nights[RUN]["counts"]["standing"])

    def test_each_pull_request_stands_as_the_nights_notes_say(self):
        told = {
            1: ("green", "merge", "merged"),
            2: ("stale", "rebase", "asked Dependabot to rebase"),
            3: ("stale", "wait", "waiting for the rebase Dependabot was asked for"),
            4: ("pending", "wait", "its checks or its mergeability are not settled"),
            5: ("red-first", "rerun", "reran the failed jobs", "again"),
            6: ("pending", "wait", "its checks or its mergeability are not settled", "again"),
            7: ("red", "wait", "repair started: #40"),
            8: ("held", "wait", "preparation started: #41"),
            9: ("red", "leave", "given to /dispatch run r: #42"),
            10: ("managed", "hand", "handed to blueprint-harness#9"),
            11: ("young", "later", "its version may be new"),
            12: ("red", "report", "repair failed (#43): no"),
            13: ("red", "rebase", "repaired: asked Dependabot to rebase onto the fix of #44"),
            14: ("red", "rebase", "repaired: asked Dependabot to rebase onto the fix of #44"),
            15: ("pending", "wait", "its checks or its mergeability are not settled"),
            16: ("red", "wait", "waiting for a free executor"),
            18: ("held", "leave", "prepared, and #45 asks the owner"),
            19: ("held", "leave", "held by deps_hold: #46 holds its preparation and its question to the owner"),
            20: ("red-first", "rerun", "no run of this head can be rerun: none", "never"),
            21: ("pending", "wait", "red, and one of its failed checks is not settled on main", "never"),
            22: ("pending", "wait", "red, and one of its failed checks is not settled on main", "again"),
            23: ("held", "leave", "held by deps_hold: prepared once main is green: shop#1")}
        records = [
            ("running", 40, [7], {}),
            ("running", 41, [8], {"held": "p8"}),
            ("given", 42, [9], {"to": "r"}),
            ("failed", 43, [12], {}),
            ("repaired", 44, [13, 14], {}),
            ("asked", 45, [18], {"held": "p18"})]
        self.noted(
            events=[
                {**self.event(None, "unread", "report", "GitHub did not answer"), "title": ""},
                self.event(1, "pending", "wait", "its checks or its mergeability are not settled"),
                *(self.event(pr, *event) for pr, event in told.items())],
            seen={"17": "chore(deps): bump p17"},
            rerun=["again", "never"],
            listed=[pr for pr in (*told, 17) if pr not in (1, 10, 14, 15)],
            repairs={f"c{issue}": {"state": state, "issue": issue, "prs": prs, **more} for state, issue, prs, more in records})
        self.assertEqual(
            {
                1: "merged",
                2: "rebase",
                3: "rebase",
                4: "checks",
                5: "rerun",
                6: "rerun",
                7: "repair",
                8: "prepare",
                9: "given",
                10: "handed",
                11: "young",
                12: "person",
                13: "rebase",
                14: "repaired",
                15: "closed",
                16: "waits",
                17: "new",
                18: "person",
                19: "person",
                20: "waits",
                21: "waits",
                22: "rerun",
                23: "waits"},
            self.states())
        pulls = self.nights()[self.LATER]["deps"]
        seventh = pulls[6]
        self.assertEqual([45, 46], [pulls[at]["issue"]["number"] for at in (17, 18)])
        self.assertEqual(
            {
                "number": 7,
                "title": "bump p7",
                "url": "https://github.com/own/shop/pull/7",
                "state": "repair",
                "why": "repair started: #40",
                "issue": {"number": 40, "url": "https://github.com/own/shop/issues/40"}},
            seventh)

    def test_the_words_it_reads_are_those_the_night_writes(self):
        source = Path(deps_run.__file__).read_text(encoding="utf-8")
        for said in (
            "#{issue} asks the owner",
            "#{number} holds its preparation and its question to the owner",
            f'"{read_bumps.NOT_RERUN}"',
            '"red, and one of its failed checks'
        ):
            with self.subTest(said):
                self.assertIn(said, source)
        for said in ("#4 asks the owner", "#4 holds its preparation and its question to the owner"):
            self.assertEqual("4", read_bumps.ASKED.search(said)[1])

    def test_before_its_first_list_nothing_is_said_to_be_closed(self):
        self.noted(seen={"5": "bump p5"})
        self.assertEqual({5: "new"}, self.states())

    def test_a_finished_one_leaves_no_card_unless_it_repaired(self):
        merged = [self.event(1, "green", "merge", "merged")]
        self.noted(events=merged, listed=[])
        self.put(self.deps / "report.md", "done")
        self.assertEqual([RUN], list(self.nights()))
        self.noted({"D1": {"status": "done", "issues": [7], "keys": ["#7"]}}, events=merged, listed=[])
        night = self.nights()[self.LATER]
        self.assertEqual(
            (False, [], {"done": 1, "standing": 0}),
            tuple(night[key] for key in ("open", "deps", "counts")))

    def test_a_reported_one_stays_open_while_its_repair_runs(self):
        self.noted({"D1": {"status": "running", "issues": [7], "launched": "2026-01-01T02:02:02+00:00"}})
        self.put(self.deps / "report.md", "done")
        self.assertFalse(self.nights()[self.LATER]["open"])
        self.put(self.deps / "D1.pid", f"{os.getpid()}\n")
        night = self.nights()[self.LATER]
        self.assertEqual((True, None, "running"), (night["open"], night["counts"], night["groups"][0]["status"]))

    def test_it_makes_no_red_main_hold_what_no_night_would_start(self):
        red = [{"name": "shop", "start": None, "red": [{"id": "shop#1"}]}]
        for deps, head in ((None, red[0]["red"]), ([], [])):
            with self.subTest(deps=deps):
                nights = [{"repo": "shop", "open": True, "deps": deps}]
                self.assertEqual((head, {}), self.runs._reds(red, nights))


if __name__ == "__main__":
    unittest.main()
