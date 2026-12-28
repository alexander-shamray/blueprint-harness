import contextlib
import http.client
import hashlib
import io
import itertools
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from viewer import (
    read_answers,
    read_graph,
    read_journal,
    read_nights,
    read_pulls,
    read_resources,
    run_viewer as rv,
    search_index,
    shared,
    task_graph)
from viewer.whole_page import IMPORT, part, whole
import conduct_board
import gh_limit
import sync_pr
from dispatch_run import project_slug
from harness_sync import weekly_limit
import dispatch_board  # viewer puts its directory on the path
import dispatch_run
from dispatch_board import HEADERS, NUMBER_AT, SECTIONS, WAVE, Row

SESSION = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
RUN = "20260101-010101"


def said(text, at="2026-01-01T01:02:03Z"):
    return {"type": "assistant", "timestamp": at, "message": {"content": [{"type": "text", "text": text}]}}


def called(name, **given):
    return {
        "type": "assistant",
        "message": {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": given}]}}


def returned(content, error=False):
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": content, "is_error": error}]}}


def brief(counts):
    """A heading's numbers, without what is empty and says nothing, the ids of what is in work and done, the agents and
    the repositories GitHub was not asked of."""
    return counts and {key: value for key, value in counts.items()
                       if value not in (None, [], {}) and key not in ("busy", "past", "agents", "crews", "untold")
                       and (value or key not in ("done_today", "others", "tracking"))}


@contextlib.contextmanager
def fixed_day():
    day = date.today()
    with contextlib.ExitStack() as held:
        for each in (read_answers, read_graph, read_nights, read_pulls):
            held.enter_context(mock.patch.object(each, "date", mock.Mock(wraps=date, today=lambda: day)))
        yield day


def noon(day):
    return datetime.combine(day, datetime.min.time().replace(hour=12)).astimezone(timezone.utc).isoformat()


class Case(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        base = Path(held.name).resolve()
        self.root, self.repo, self.projects = base / "harness", base / "shop", base / "projects"
        self.put(self.root / ".harness" / "conduct.json", {"repos": ["shop", "absent"]})
        usage = mock.patch.object(weekly_limit, "FILE", str(base / "usage.json"))
        usage.start()
        self.addCleanup(usage.stop)
        self.enterContext(mock.patch.dict(os.environ, {"GH_LIMIT_DIR": str(base / "gh-limit")}))
        self.night = self.repo / "artifacts" / "dispatch" / RUN
        self.entry = {
            "status": "done",
            "issues": [7],
            "worktree": ".claude/worktrees/a",
            "session_id": SESSION,
            "rows": ["| 1 | A1 | 7 | A title | bug | none | Opus | none |"],
            "pr": None,
            "usage": {"input_tokens": 1, "output_tokens": 2},
            "launched": "2026-01-01T01:01:01+00:00"}
        self.state()
        self.folder = self.projects / project_slug(str(self.repo / ".claude/worktrees/a"))
        # What GitHub would answer for each repository, by its slug: (what is open, why it could not be read).
        self.pulls = {}
        reader = types.SimpleNamespace(of=lambda root, path, slug: self.pulls.get(slug, ({}, "")))
        self.runs = rv.Runs(self.root, self.projects, reader)
        self.ask = {"repo": "shop", "run": RUN, "group": "A1"}

    def one_day(self):
        """Today, which the viewer takes for today until the test ends, so a midnight between the two reads changes nothing."""
        return self.enterContext(fixed_day())

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

    def state(self, **fields):
        self.entry.update(fields)
        self.put(self.night / "state.json", {"run": RUN, "groups": {"A1": self.entry}})

    def transcript(self, *records, session=SESSION):
        path = self.folder / f"{session}.jsonl"
        self.put(path, "".join(json.dumps(r) + "\n" for r in records))
        return path

    def working(self, *records, session=SESSION, started=timedelta(0)):
        """A transcript begun `started` after the executor's pid file, as its first entry and the file itself say."""
        at = datetime.now(timezone.utc) + started
        path = self.transcript({"type": "mode", "timestamp": at.isoformat()}, *records, session=session)
        return path, at.timestamp()

    def group(self):
        return self.runs.overview(5)["nights"][0]["groups"][0]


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
        self.assertEqual((1, 5, True), tuple(self.group()[k] for k in ("rounds", "pr", "alive")))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(called("Agent", subagent_type="branch-reviewer")) + "\n" + json.dumps(said("Now")))
        self.assertEqual(2, self.group()["rounds"])

    def test_a_command_is_told_by_what_it_does_and_only_then_by_its_text(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)
        path, _ = self.working()
        for given, last in (
            ({"command": "py -3.12 x.py", "description": "Run the suite"}, ("Run the suite", "")),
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
            self.assertEqual(("running", True, "alive"), tuple(group[k] for k in ("status", "alive", "last")))
            # The page was reading the dead session, and an agent of it.
            got = self.runs.log({**self.ask, "session": SESSION, "agent": "agent-gone", "from": "9"})
            self.assertEqual(
                (OTHER, "", True, "alive"),
                (got["session"], got["agent"], got["reset"], got["entries"][0]["text"]))

    def test_a_group_whose_ended_executors_pid_another_program_holds_is_not_running(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.put(self.night / "A1.session.json", {"started": "then"})
        self.state(status="window")
        self.assertEqual(("window", False), tuple(self.group()[k] for k in ("status", "alive")))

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
                    self.assertFalse(self.group()["alive"])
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


class ListCase(Case):
    def setUp(self):
        super().setUp()
        self.put(self.repo / ".harness" / "config.json", {"task_list": ".todo/shop.md"})
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")

    def tasks(self, repo="shop", **numbers):
        """A list whose sections, named as `Tasks` names them, hold these issues."""
        text = ""
        for section in SECTIONS:
            rows = [HEADERS[section], ["---"] * len(HEADERS[section])]
            for number in numbers.get(section.lower().replace(" ", "_"), ()):
                row = ["—"] * len(HEADERS[section])
                row[NUMBER_AT[section]] = str(number)
                if section in ("Remaining", "Tracking"):
                    row[WAVE] = "1"
                rows.append(row)
            text += f"## {section}\n\n" + "".join(f"| {' | '.join(row)} |\n" for row in rows) + "\n"
        self.put(self.root.parent / ".todo" / f"{repo}.md", text)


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


class LogTests(Case):
    def test_messages_commands_output_and_errors_are_told_apart(self):
        self.transcript(
            said("Working"),
            called("Bash", command="dotnet test\necho x", description="Run the tests"),
            returned([{"type": "text", "text": "2 failed"}], error=True),
            returned("fine"),
            {"type": "api-request", "params": {}},
            {"type": "user", "message": {"content": "Do it"}})
        shown = self.runs.log(self.ask)["entries"]
        self.assertEqual(["say", "tool", "error", "result", "prompt"], [e["kind"] for e in shown])
        self.assertEqual(
            ("Bash", "Run the tests", "dotnet test\necho x"),
            tuple(shown[1][k] for k in ("tool", "title", "text")))
        self.assertEqual("2 failed", shown[2]["text"])

    def test_a_call_with_no_known_field_keeps_its_input(self):
        self.assertEqual(("", '{\n "n": 1\n}'), read_journal.headline("Odd", {"n": 1}))
        self.assertEqual(("", ""), read_journal.headline("Odd", {}))

    def test_the_next_read_starts_after_the_last_whole_line(self):
        path = self.transcript(said("one"))
        first = self.runs.log(self.ask)
        line = json.dumps(said("две"), ensure_ascii=False).encode()
        with open(path, "ab") as handle:
            handle.write(line[:-9])
        half = self.runs.log({**self.ask, "from": str(first["next"]), "session": SESSION})
        self.assertEqual(([], first["next"], False), (half["entries"], half["next"], half["reset"]))
        with open(path, "ab") as handle:
            handle.write(line[-9:] + b"\nnot json\n")
        rest = self.runs.log({**self.ask, "from": str(half["next"]), "session": SESSION})
        self.assertEqual(["две"], [e["text"] for e in rest["entries"]])

    def test_a_relaunch_or_a_shorter_file_is_read_from_the_start(self):
        self.transcript(said("one"))
        for query in ({"from": "5", "session": OTHER}, {"from": "99999", "session": SESSION}, {"from": "x"}):
            got = self.runs.log({**self.ask, **query})
            self.assertEqual((True, 1), (got["reset"], len(got["entries"])), query)

    def test_a_long_log_is_read_in_parts(self):
        self.transcript(*[said("x" * 50) for _ in range(20)])
        self.addCleanup(setattr, read_journal, "CHUNK", read_journal.CHUNK)
        read_journal.CHUNK = 60
        seen, query = 0, {**self.ask, "session": SESSION}
        while True:
            got = self.runs.log(query)
            seen += len(got["entries"])
            query["from"] = str(got["next"])
            if not got["more"]:
                break
        self.assertEqual(20, seen)

    def test_one_entry_is_cut_at_the_limit(self):
        self.transcript(returned("y" * (shared.CUT + 5)))
        self.assertLess(len(self.runs.log(self.ask)["entries"][0]["text"]), shared.CUT + 40)

    def test_a_subagent_has_a_log_of_its_own(self):
        path = self.transcript(said("parent"))
        agents = path.with_suffix("") / "subagents"
        self.put(agents / "agent-a1.jsonl", json.dumps(said("child")) + "\n")
        self.put(agents / "agent-a1.meta.json", {"description": "Review round 1"})
        self.assertEqual([{"id": "agent-a1", "title": "Review round 1"}], self.runs.log(self.ask)["agents"])
        self.assertEqual("child", self.runs.log({**self.ask, "agent": "agent-a1"})["entries"][0]["text"])

    def test_nothing_outside_the_listed_runs_is_read(self):
        self.transcript(said("one"))
        for query in (
            {"repo": "../shop"},
            {"repo": "absent"},
            {"run": "../x"},
            {"group": "B9"},
            {"agent": "../../secret"},
            {"agent": "agent-none"}
        ):
            with self.subTest(query), self.assertRaises(shared.NotFound):
                self.runs.log({**self.ask, **query})
        self.state(session_id="../../secret", worktree="elsewhere")
        with self.assertRaises(shared.NotFound):
            self.runs.log(self.ask)


class GraphTests(Case):
    def setUp(self):
        super().setUp()
        self.put(self.root / ".harness" / "conduct.json", {"repos": ["shop", "shed"]})
        self.put(self.night / "state.json", {"run": RUN, "groups": {}})
        self.tasks()
        self.tasks(repo="shed")

    @staticmethod
    def row(number, depends="none", labels="bug, medium", group="A1", title="T"):
        return "Remaining", f"| 1 | {group} | {number} | {title} | {labels} | {depends} | Opus | none |"

    def tasks(self, *rows, repo="shop"):
        """The repository's task list with these (section, line) rows; returns the list's path."""
        lines = ["# Task list", ""]
        for name in SECTIONS:
            held = [line for section, line in rows if section == name]
            head = [f"| {' | '.join(HEADERS[name])} |", "|" + "---|" * len(HEADERS[name])] if held else ["none"]
            lines += [f"## {name}", "", *head, *held, ""]
        path = self.root.parent / f"{repo}.md"
        self.put(path, "\n".join(lines))
        self.put(self.root.parent / repo / ".harness" / "config.json", {"repo": f"own/{repo}", "task_list": path.name})
        return path

    def held(self, *keys, run=RUN, gid="A1", **fields):
        """A night of `run` that held the issues `keys` in one group."""
        rows = [self.row(key.strip("#"), labels="bug, high")[1] for key in keys]
        entry = {**self.entry, "keys": list(keys), "rows": rows, **fields}
        self.put(self.night.parent / run / "state.json", {"run": run, "groups": {gid: entry}})

    def survey(self, *issues, repo="shop", **fields):
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        found = [{"number": n, "class": kind, "title": f"S{n}", "why": why} for n, kind, why in issues]
        self.put(
            base / RUN / "survey.json",
            {repo: {"read": "2026-01-02T00:00:00+00:00", "updated": {}, "issues": found, **fields}})

    def nodes(self):
        return {node["id"]: node for node in self.runs.graph()["nodes"]}

    def states(self):
        return {key: node["state"] for key, node in self.nodes().items()}

    def test_each_state_has_its_source(self):
        self.tasks(
            ("In progress", "| A9 | 1 | T | b | s |"),
            self.row(2, group="B1"),
            self.row(3, "after #2", group="B2"),
            self.row(4, "OWNER", group="B3"),
            self.row(5, labels="bug, question", group="B4"),
            ("Paused", "| 6 | T | bug, low | cold | warm |"),
            self.row(7, title="main is red: ci", group="B5"),
            self.row(8, "OWNER", group="B6"),
            ("Tracking", self.row(9)[1]),
            self.row(10, "2099-01-01", group="B7"),
            self.row(11, "someday", group="B8"),
            self.row("owed (not filed)", group="B9"))
        self.held("#8", status="returned", closed_from="handed-back", reason="Run the script")
        nodes = self.nodes()
        owed = next(key for key in nodes if "owed" in key)
        self.assertEqual(
            {
                "shop#1": "work",
                "shop#2": "waits",
                "shop#3": "waits",
                "shop#4": "waits",
                "shop#5": "owner",
                "shop#6": "paused",
                "shop#7": "error",
                "shop#8": "error",
                "shop#9": "tracking",
                "shop#10": "waits",
                "shop#11": "waits",
                owed: "waits"},
            {k: n["state"] for k, n in nodes.items()})
        self.assertEqual(
            (
                "ждёт #2",
                f"{task_graph.AT_CONDUCTOR}: {task_graph.UNSAID}",
                "отложена до условия",
                "ночь записала: Run the script",
                "ждёт до 01.01.2099"),
            (
                nodes["shop#3"]["why"],
                nodes["shop#4"]["why"],
                nodes["shop#6"]["why"],
                nodes["shop#8"]["reason"],
                nodes["shop#10"]["why"]))
        self.assertEqual(
            ("low", "medium", "B2", "https://github.com/own/shop/issues/3", None),
            (
                nodes["shop#6"]["severity"],
                nodes["shop#3"]["severity"],
                nodes["shop#3"]["group"],
                nodes["shop#3"]["url"],
                nodes[owed]["url"]))
        counts = self.runs.graph()["repos"][0]["counts"]
        self.assertEqual({"work": 1, "waits": 6, "owner": 1, "paused": 1, "error": 2, "tracking": 1}, counts)
        # A red main lets only its fix start.
        self.assertEqual(
            ("main", "main красный, и запускается только его починка"),
            (nodes["shop#2"]["part"], nodes["shop#2"]["why"]))
        self.assertEqual(("warm", "cold"), (nodes["shop#6"]["resume"], nodes["shop#6"]["cause"]))

    @unittest.skipUnless(hasattr(dispatch_board, "depends_reason"), "the rendered dispatch_board.py has no reason yet")
    def test_a_red_main_is_told_with_the_ready_tasks_it_holds_until_its_issue_is_closed(self):
        self.tasks(
            self.row(1, title="main is red: ci", group="B1"),
            self.row(2, group="B2"),
            self.row(3, group="B3"),
            self.row(4, "OWNER", group="B4"),
            self.row(5, title="main is redder", group="B5"))
        self.tasks(self.row(1), repo="shed")
        told = [{"id": "shop#1", "title": "main is red: ci", "url": "https://github.com/own/shop/issues/1", "ready": 3}]
        self.assertEqual(told, self.runs.overview(5)["red"])
        # A night that holds them for the red alone holds as many; one another task holds is not ready.
        self.put(
            self.night / "state.json",
            {
                "run": RUN,
                "groups": {},
                "held_back": {
                    "B2": "main is red, and only its fix launches",
                    "B3": "main is red, and only its fix launches"}})
        self.assertEqual(told, self.runs.overview(5)["red"])
        # The survey read it and holds it no more, so it is closed, whatever row the list still has.
        self.survey((2, "ready", ""), updated={"1": "2026-01-01T00:00:00Z", "2": "2026-01-01T00:00:00Z"})
        self.assertEqual([], self.runs.overview(5)["red"])
        self.assertEqual({"ready"}, {self.states()[f"shop#{n}"] for n in (2, 3, 5)})

    def test_a_red_main_is_not_told_with_nothing_open(self):
        self.tasks(self.row(1, title="main is red"))
        self.put(self.night / "report.md", "x")
        self.assertEqual([], self.runs.overview(5)["red"])

    def test_the_card_gives_the_reason_as_written(self):
        for why, cell, said in (
            ("waits on a human", "OWNER; by hand", "ждёт вас: by hand"),
            ("labelled agent-skip", "none; by hand", "ждёт вас: by hand"),
            ("waits until 2026-12-26", "2026-12-26; one release", "ждёт до 26.12: one release"),
            ("waits until 2027-01-02", "2027-01-02", "ждёт до 02.01.2027"),
            ("depends on open #7", "#7; same files", "ждёт #7: same files"),
            ("depends on text the helper cannot judge", "one release", "ждёт: one release")
        ):
            with self.subTest(cell=cell):
                self.assertEqual(said, task_graph.waits_for(why, cell, date(2026, 12, 1)))

    def test_every_reason_the_rule_gives_is_in_russian(self):
        self.tasks(
            self.row(1, "after #1, own/shed#9", group="B1"),
            self.row(2, "own/far#3", group="B2"),
            self.row(3, "someday", group="B3"),
            self.row(4, "2026-13-45", group="B4"),
            self.row(5, "#4", group="B5"),
            self.row(6, "#77", group="B6"),
            self.row(7, labels="bug, paused", group="B7"),
            ("Remaining", "| 1 | B8 | 8 | T | bug | none | Abacus | none |"),
            self.row(9, group="B7"),
            self.row(10, group="B9"),
            self.row("owed (not filed)", group="B9"),
            self.row(80, group="C1"))
        self.survey((10, "ready", ""), updated={str(n): "" for n in range(1, 60)})
        for key, node in self.nodes().items():
            # A paused row that is still under Remaining says all it has to in its state.
            if node["state"] not in ("ready", "paused"):
                self.assertRegex(node["why"], "[а-я]", key)
                self.assertNotRegex(node["why"], "depends|grouped|labelled|model", key)

    def test_a_group_waits_for_its_whole_as_a_night_does(self):
        self.tasks(self.row(1), self.row(2, "OWNER; which form"))
        self.assertEqual({"shop#1": "waits", "shop#2": "owner"}, self.states())

    def test_a_live_group_is_in_work_and_leads_to_its_log(self):
        self.tasks(self.row(7))
        self.held("#7", status="running", session_id=None)
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.assertIsNone(self.nodes()["shop#7"]["log"])
        self.working(said("on it"))
        node = self.nodes()["shop#7"]
        self.assertEqual(("work", self.ask), (node["state"], node["log"]))
        self.assertEqual("on it", self.runs.log(node["log"])["entries"][-1]["text"])

    def test_only_the_last_end_makes_an_error(self):
        later = "20260102-010101"
        self.tasks(self.row(7, "OWNER; which form"))
        for first, last, state in (
            ("handed-back", "done", "owner"),
            ("done", "stopped", "error"),
            ("done", "window", "owner"),
            ("done", "crash-hand-back", "error")
        ):
            self.held("#7", status="closed", closed_from=first)
            self.held("#7", run=later, status="returned", closed_from=last, reason="no key")
            with self.subTest((first, last)):
                self.assertEqual(state, self.states()["shop#7"])

    def test_a_failed_row_in_progress_is_an_error_until_it_is_begun_again(self):
        self.tasks(("In progress", "| A1 | 7 | T | b | s |"))
        for status, state in (("handed-back", "error"), ("returned", "work")):
            self.held("#7", status=status, closed_from="handed-back" if status == "returned" else None)
            with self.subTest(status):
                self.assertEqual((state, "high"), tuple(self.nodes()["shop#7"][k] for k in ("state", "severity")))

    def test_a_row_given_back_after_a_part_landed_takes_the_state_of_its_row(self):
        why = "merge not verified: none of the merges it names is from feat/a"
        self.held(
            "#7",
            status="returned",
            closed_from="stopped",
            reason=why,
            decisions=["#7 part landed: the form; left: the list"])
        part = "Последняя ночь: часть сделана: the form; осталось: the list"
        said = "слияние не подтверждено: ни одно из названных не из ветки feat/a"
        for depends, state, reason, last in (
            ("none", "ready", "", f"{part}; остановилась: {said}"),
            ("after #8", "waits", "", f"{part}; остановилась: {said}"),
            ("OWNER", "error", said, part)
        ):
            self.tasks(self.row(7, depends), self.row(8, group="B1"))
            with self.subTest(depends):
                node = self.nodes()["shop#7"]
                self.assertEqual((state, reason, last), tuple(node[k] for k in ("state", "reason", "last")))

    def waiting(self, why="overlaps A1", status="running", **fields):
        """An open night whose A1 holds one task while B1, the group of another, waits for `why`."""
        groups = {
            "A1": {"keys": ["#1"], "status": status, "launch_paths": ["src/a.py", "src/b.py", "src/far.py"]},
            **fields}
        self.put(self.night / "state.json", {"run": RUN, "groups": groups, "held_back": {"B1": why} if why else {}})
        self.put(self.night / "bodies" / "2.txt", "T\n\nChange `src/a.py`, `src/b.py` and `src/own.py`.")

    def test_a_group_that_holds_a_tasks_files_is_named_on_it_until_it_ends(self):
        self.tasks(("In progress", "| A1 | 1 | T | b | s |"), self.row(2, group="B1"), self.row(3, group="B1"))
        self.waiting()
        nodes = self.nodes()
        self.assertEqual(
            [("waits", "держит A1: 2 общих файла или больше", ["shop#1"])] * 2,
            [tuple(nodes[key][k] for k in ("state", "why", "held")) for key in ("shop#2", "shop#3")])
        # It is no dependency, so it is in no chain and moves nobody to another level.
        self.assertEqual(([], {}, {}, 0), tuple(nodes["shop#2"][k] for k in ("waits", "ahead", "behind", "level")))
        self.waiting(status="verified")
        self.assertEqual(("ready", "", []), tuple(self.nodes()["shop#2"][k] for k in ("state", "why", "held")))
        self.waiting()
        self.put(self.night / "report.md", "")
        self.assertEqual("ready", self.states()["shop#2"])

    def test_another_sessions_row_holds_a_task_too(self):
        self.tasks(
            ("In progress", "| C1 | 1 | T | b | s |"),
            ("In progress", "| — | 4 | T | b | s |"),
            self.row(2, group="B1"))
        for why, said, held in (
            ("overlaps C1", "держит C1", ["shop#1"]),
            ("overlaps C1, an In progress row", "держат C1, задача без группы", ["shop#1", "shop#4"])
        ):
            self.waiting(why)
            with self.subTest(why):
                self.assertEqual((said, held), tuple(self.nodes()["shop#2"][k] for k in ("why", "held")))

    def test_a_group_held_for_a_conflict_alone_names_no_file(self):
        self.tasks(("In progress", "| A1 | 1 | T | b | s |"), self.row(2, group="B1"))
        self.waiting(A1={"keys": ["#1"], "status": "running", "launch_paths": ["lib/z.py"]})
        self.assertEqual(("держит A1", ["shop#1"]), tuple(self.nodes()["shop#2"][k] for k in ("why", "held")))

    def test_a_group_that_yielded_is_held_over_the_files_it_named(self):
        self.tasks(("In progress", "| A1 | 1 | T | b | s |"), self.row(2, group="B1"))
        waits = {"holders": ["A1"], "paths": [f"docs/{n}.md" for n in range(5)]}
        self.waiting("", B1={"keys": ["#2"], "status": "returned", "closed_from": "yielded", "waits": waits})
        node = self.nodes()["shop#2"]
        self.assertEqual(
            ("waits", "держит A1: 7 общих файлов или больше", ["shop#1"]),
            tuple(node[k] for k in ("state", "why", "held")))

    def test_a_group_no_other_holds_says_why_it_has_not_started(self):
        self.tasks(self.row(2, group="B1"))
        for why, state, said in (
            ("no slot left", "ready", "ждёт свободного исполнителя"),
            ("D1 goes next, it yielded its seat", "waits", "раньше неё пойдёт D1, уступившая своё место"),
            ("D1 goes next, it is ready to merge", "waits", "раньше неё пойдёт D1: её PR готов к слиянию"),
            (
                "ready to merge: waits on the red main, #70, until it closes",
                "waits",
                "готов к слиянию, ждёт зелёного main"),
            (
                "ready to merge: waits on the runner for PR #9 and its cause, #70, until 22:10 at least",
                "waits",
                "готов к слиянию, ждёт раннера для PR #9"),
            (
                "loops: answered 2 times, still PR #9 is red",
                "waits",
                "у оркестратора: ответ был, а причина та же: PR #9 is red"),
            ("main is red, and only its fix launches", "waits", "main красный, и запускается только его починка")
        ):
            self.waiting(why)
            with self.subTest(why):
                self.assertEqual((state, said, []), tuple(self.nodes()["shop#2"][k] for k in ("state", "why", "held")))
                # An answer that changed nothing is the conductor's to mend, and is counted as theirs.
                self.assertEqual(why.startswith("loops: "), self.nodes()["shop#2"]["part"] == "conductor")

    def test_the_reasons_the_dispatcher_words_are_in_russian(self):
        def end(**fields):
            return types.SimpleNamespace(**{"verdict": None, "last_line": None, "denials": [], "exit_code": 1, **fields})
        crash, handed, bad = "crash-hand-back", "handed-back", types.SimpleNamespace(why="no json")
        for reason in (
            dispatch_run._reason(crash, end(), None),
            dispatch_run._reason(crash, end(), bad),
            dispatch_run._reason(crash, end(verdict=["ls"]), None),
            dispatch_run._reason(handed, end(denials=["Bash"]), None),
            dispatch_run._reason(handed, end(last_line="bye"), None),
            "closed unmerged",
            f"{dispatch_run.UNVERIFIED}#5 is not a pull request from fix/a",
            f"{dispatch_run.UNVERIFIED}other",
            dispatch_run.UNREVIEWED,
            "run refused before launch: no",
            "stopped mid-run: by hand"
        ):
            with self.subTest(reason):
                said = task_graph.ended(reason)
                self.assertRegex(said, "^[а-яA-Z]")
                self.assertNotRegex(said, "записала: |crash|refused|merge|wrote|stopped")
        self.assertEqual("ночь записала: Run it", task_graph.ended("Run it"))
        self.assertEqual("", task_graph.ended(""))

    def test_a_task_no_night_has_held_is_new(self):
        self.tasks(
            self.row(1, group="B1"),
            self.row(2, "after #1", group="B2"),
            self.row(7),
            ("In progress", "| — | 3 | T | b | s |"),
            ("Tracking", self.row(4)[1]),
            ("Paused", "| 5 | T | bug, low | cold | warm |"))
        self.held("#7")
        self.survey((8, "ready", ""), (9, "owner", "labelled question"))
        nodes = self.nodes()
        self.assertEqual(
            {
                "shop#1": True,
                "shop#2": True,
                "shop#7": False,
                "shop#3": False,
                "shop#4": False,
                "shop#5": False,
                "shop#8": True,
                "shop#9": True},
            {key: node["new"] for key, node in nodes.items()})
        self.assertEqual(
            ("waits", "unplaced", True, "S8"),
            tuple(nodes["shop#8"][k] for k in ("state", "part", "outside", "title")))
        self.assertEqual(("owner", "метка question"), tuple(nodes["shop#9"][k] for k in ("state", "why")))
        shop = self.runs.graph()["repos"][0]
        self.assertEqual((4, "2026-01-02T00:00:00+00:00"), (shop["new"], shop["read"]))

    def test_an_issue_that_ended_after_the_survey_is_not_shown(self):
        self.held("#8", status="done")
        # Neither is one read from a row the list has lost since: only a row gives an issue such a class.
        self.survey((8, "ready", ""), (9, "blocked", "in progress"))
        for ended, there in (("2026-01-02T01:00:00+00:00", False), ("2026-01-01T01:00:00+00:00", True)):
            self.put(self.night / "A1.session.json", {"ended": ended})
            with self.subTest(ended):
                self.assertEqual(there, "shop#8" in self.nodes())
                self.assertNotIn("shop#9", self.nodes())

    def test_no_survey_shows_the_lists_alone(self):
        self.tasks(self.row(1))
        self.assertEqual([None, None], [repo["read"] for repo in self.runs.graph()["repos"]])
        self.survey((8, "ready", ""))
        # A closed run's survey is no survey.
        self.put(self.root / "artifacts" / "conduct" / "open", "")
        self.assertEqual(["shop#1"], list(self.nodes()))
        self.put(self.root / "artifacts" / "conduct" / "open", RUN)
        self.put(self.root / "artifacts" / "conduct" / RUN / "survey.json", {"shop": {"issues": 5}, "shed": 7})
        self.assertEqual(["shop#1"], list(self.nodes()))

    def test_a_label_only_the_survey_has_seen_holds_the_row(self):
        path = self.tasks(self.row(1), self.row(2, group="B1"))
        for listed, state in ((os.stat(path).st_mtime_ns, "owner"), (1, "ready")):
            self.survey((1, "owner", "labelled question"), (2, "owner", task_graph.NOT_OWNERS), listed=listed)
            with self.subTest(listed):
                # Who opened an issue does not change with the list.
                self.assertEqual({"shop#1": state, "shop#2": "owner"}, self.states())

    def test_a_task_with_two_prerequisites_is_one_node_under_both(self):
        self.tasks(self.row(1), self.row(2, "after #1"), self.row(3, "after #1, after #2"))
        nodes = self.nodes()
        self.assertEqual(
            (3, ["shop#1", "shop#2"], [0, 1, 2]),
            (len(nodes), nodes["shop#3"]["waits"], [node["level"] for node in nodes.values()]))

    def test_a_dependent_reached_by_two_paths_takes_the_nearer_level(self):
        self.tasks(self.row(1), self.row(2, "#1"), self.row(3, "#2"), self.row(4, "#3, #1"), self.row(5, "#4"))
        nodes = self.nodes()
        self.assertEqual({"shop#2": 1, "shop#4": 1, "shop#3": 2, "shop#5": 2}, nodes["shop#1"]["behind"])
        self.assertEqual({"shop#4": 1, "shop#1": 2, "shop#3": 2, "shop#2": 3}, nodes["shop#5"]["ahead"])

    def test_a_tie_to_another_repository_joins_the_islands(self):
        self.tasks(
            self.row(1, "after own/shed#5"),
            self.row(2, "own/shed#4", group="B1"),
            self.row(3, "own/far#5", group="B2"))
        self.tasks(self.row(5), repo="shed")
        nodes = self.nodes()
        self.assertEqual((["shed#5"], "waits", 1), tuple(nodes["shop#1"][k] for k in ("waits", "state", "level")))
        self.assertEqual({"shop#1": 1}, nodes["shed#5"]["behind"])
        # Its list is read and does not hold it, so it is closed; of a repository with no list here nothing is known.
        self.assertEqual(
            ("ready", "waits", "не видно, закрыта ли own/far#5"),
            (nodes["shop#2"]["state"], nodes["shop#3"]["state"], nodes["shop#3"]["why"]))

    def test_a_cycle_is_marked_and_ends(self):
        self.tasks(
            self.row(1),
            self.row(2, "#1, #4"),
            self.row(3, "#2"),
            self.row(4, "#3"),
            self.row(5, "#4"),
            self.row(6, "#6"))
        nodes = self.nodes()
        self.assertEqual({2, 3, 4, 6}, {node["number"] for node in nodes.values() if node["cycle"]})
        self.assertEqual({"shop#3": 1, "shop#4": 2, "shop#5": 3}, nodes["shop#2"]["behind"])
        self.assertGreater(nodes["shop#5"]["level"], nodes["shop#4"]["level"])

    def waited(self, *ids):
        """(the tasks that wait for these directly, how many wait at any step), as one card counts them."""
        nodes = self.nodes()
        found = task_graph.waited(ids, nodes)
        if len(ids) == 1:
            self.assertEqual(found, nodes[ids[0]]["waited"])
        return [each["id"] for each in found["near"]], found["all"]

    def test_what_waits_is_counted_along_a_chain(self):
        self.tasks(self.row(1), self.row(2, "#1"), self.row(3, "#2"), self.row(4, "#3"))
        self.assertEqual(
            [(["shop#2"], 3), (["shop#3"], 2), (["shop#4"], 1), ([], 0)],
            [self.waited(f"shop#{n}") for n in range(1, 5)])

    def test_a_task_two_ways_lead_to_is_counted_once(self):
        self.tasks(self.row(1), self.row(2, "#1"), self.row(3, "#1"), self.row(4, "#2, #3"), self.row(5, "#4, #1"))
        self.assertEqual((["shop#2", "shop#3", "shop#5"], 4), self.waited("shop#1"))

    def test_rows_not_filed_yet_are_counted_after_those_with_a_number(self):
        self.tasks(self.row(1), self.row("owed (not filed)", "#1", group="B9"), self.row(2, "#1"))
        near, count = self.waited("shop#1")
        self.assertEqual(("shop#2", 2, 2), (near[0], len(near), count))

    def test_a_circle_ends_the_count(self):
        self.tasks(self.row(1, "#3"), self.row(2, "#1"), self.row(3, "#2"), self.row(4, "#4"))
        self.assertEqual([(["shop#2"], 2), ([], 0)], [self.waited("shop#1"), self.waited("shop#4")])

    def test_what_waits_in_another_repository_is_counted(self):
        self.tasks(self.row(1, "after own/shed#5"), self.row(2, "#1"))
        self.tasks(self.row(5), self.row(6, "#5"), repo="shed")
        self.assertEqual((["shed#6", "shop#1"], 3), self.waited("shed#5"))
        self.assertEqual(
            [{"id": "shop#2", "title": "T", "url": "https://github.com/own/shop/issues/2"}],
            self.nodes()["shop#1"]["waited"]["near"])

    def test_a_closed_task_neither_waits_nor_is_waited_for(self):
        # 2 waited for 1 and 3 for 2: 2 is closed, so its row is gone.
        self.tasks(self.row(1), self.row(3, "#2"), self.row(4, "#1"))
        self.assertEqual([(["shop#4"], 1), ([], 0)], [self.waited("shop#1"), self.waited("shop#3")])
        self.assertEqual({"near": [], "all": 0}, task_graph.waited(["shop#2"], self.nodes()))

    def test_a_group_is_counted_as_one_and_without_its_own_tasks(self):
        self.tasks(
            self.row(1),
            self.row(2, "#1"),
            self.row(3, "#2"),
            self.row(4, "#3, #1", group="B1"),
            self.row(5, "#4", group="B2"),
            self.row(6, "#5", group="B3"))
        self.assertEqual((["shop#4"], 3), self.waited("shop#1", "shop#2", "shop#3"))
        self.held("#1", "#2", "#3", issues=[1, 2, 3])
        group = self.runs.overview(5)["nights"][0]["groups"][0]
        self.assertEqual((["shop#4"], 3), ([each["id"] for each in group["waited"]["near"]], group["waited"]["all"]))
        self.assertEqual(["T", "T", "T"], [each["title"] for each in group["tasks"]])

    def test_a_sync_and_a_task_held_over_files_wait_for_nothing_that_is_counted(self):
        nodes = {key: {
            "id": key,
            "repo": "shop",
            "number": int(key[5:]),
            "title": "T",
            "url": None,
            "behind": behind,
            **more}
                 for key, behind, more in (
                     ("shop#1", {"shop#2": 1, "shop#90": 1}, {}),
                     ("shop#2", {}, {}),
                     ("shop#90", {}, {"sync": True}))}
        self.assertEqual(
            (["shop#2"], 1),
            (lambda w: ([each["id"] for each in w["near"]], w["all"]))(task_graph.waited(["shop#1"], nodes)))
        self.tasks(("In progress", "| A1 | 1 | T | b | s |"), self.row(2, group="B1"))
        self.waiting("overlaps A1")
        self.assertEqual((["shop#1"], ([], 0)), (self.nodes()["shop#2"]["held"], self.waited("shop#1")))

    def test_an_unreadable_list_leaves_the_others(self):
        self.tasks(self.row(1))
        for text in ("", "# not a list"):
            self.put(self.tasks(repo="shed"), text)
            self.survey((9, "ready", ""), repo="shed")
            graph = self.runs.graph()
            with self.subTest(text):
                self.assertEqual(
                    [("shop", None), ("shed", "список задач не читается")],
                    [(repo["name"], repo["error"]) for repo in graph["repos"]])
                self.assertEqual(["shop#1"], [node["id"] for node in graph["nodes"]])
        self.tasks(repo="shed")
        self.survey()
        self.assertEqual((None, {}), tuple(self.runs.graph()["repos"][1][k] for k in ("error", "counts")))

    def told(self, repo="shop", why="", **pulls):
        """What GitHub tells of the pull requests: each is named `p<number>` and given its state, then what it closes."""
        found = {int(name[1:]): {"title": f"T{name[1:]}", "state": state, "issues": closes} for name, (state, *closes) in pulls.items()}
        self.pulls[f"own/{repo}"] = {"sync": None, "bumps": [], "pulls": found, "at": "2026-01-02T00:00:00+00:00"}, why

    def links(self):
        """{task: (its issue's address, [(number, state, whether it is worked on now)])} as the graph is sent."""
        return {key: (link["url"], [(p["number"], p["state"], "now" in p) for p in link["pulls"]])
                for key, link in self.runs.graph()["links"].items()}

    def test_a_task_has_its_issue_and_all_its_pull_requests_in_the_order_they_were_opened(self):
        self.tasks(*(self.row(n) for n in (1, 2, 3)))
        self.told(p30=("red", 3), p5=("closed", 3), p12=("merged", 3, 2))
        home = "https://github.com/own/shop"
        self.assertEqual(
            {
                "shop#1": (f"{home}/issues/1", []),
                "shop#2": (f"{home}/issues/2", [(12, "merged", False)]),
                "shop#3": (f"{home}/issues/3", [(5, "closed", False), (12, "merged", False), (30, "red", False)])},
            self.links())
        self.assertEqual(
            [f"{home}/pull/{n}" for n in (5, 12, 30)],
            [p["url"] for p in self.runs.graph()["links"]["shop#3"]["pulls"]])

    def test_the_groups_of_all_nights_tell_theirs_with_no_answer_from_github(self):
        self.tasks(self.row(1), self.row(2))
        self.held("#1", "#2", run="20250101-010101", status="done", pr=4)
        self.held("#1", run="20250102-010101", status="returned", pr=6, decisions=["merged #5 from fix/a", 7])
        self.held("#1", run="20250103-010101", status="returned", pr=None)
        self.put(self.night.parent / "20250103-010101" / "A1.json", {"pr": 8})
        for why in ("HTTP 502", ""):
            self.pulls["own/shop"] = {}, why
            with self.subTest(why):
                self.assertEqual(
                    [(4, "merged", False), (5, "merged", False), (6, "", False), (8, "", False)],
                    self.links()["shop#1"][1])
                self.assertEqual([(4, "merged", False)], self.links()["shop#2"][1])
        # One that a night has merged and GitHub does not know so is as GitHub says.
        self.told(p4=("closed",))
        self.assertEqual((4, "closed", False), self.links()["shop#1"][1][0])

    def test_the_pull_request_a_live_executor_works_on_is_marked(self):
        self.held("#1", status="running", session_id=None, pr=None)
        self.tasks(("In progress", "| A1 | 1 | T | b | s |"))
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.working({"type": "pr-link", "prNumber": 9})
        self.told(p5=("merged", 1))
        self.assertEqual([(5, "merged", False), (9, "", True)], self.links()["shop#1"][1])
        # Once it is merged the next part has none yet.
        self.told(p5=("merged", 1), p9=("merged", 1))
        self.assertEqual([(5, "merged", False), (9, "merged", False)], self.links()["shop#1"][1])

    def test_a_sync_is_its_pull_request_alone(self):
        self.synced()
        self.assertEqual({"shop#90": (None, [(90, "", False)])}, self.links())
        # Its group is among the finished ones once the graph has it no more.
        self.synced(status="done")
        link = self.runs.overview(5)["links"]["shop#90"]
        self.assertEqual((None, [90]), (link["url"], [pull["number"] for pull in link["pulls"]]))

    def test_an_address_is_made_of_a_known_repository_and_a_number_alone(self):
        self.tasks(self.row(1), self.row("owed (not filed)", group="B9"))
        self.told(p5=("open", 1))
        # What GitHub or a log says is not a part of any address, whatever it holds.
        self.pulls["own/shop"][0]["pulls"][5].update(title="javascript:alert(1)", url="https://example.test")
        self.assertEqual(["shop#1"], list(self.runs.graph()["links"]))
        self.assertEqual("https://github.com/own/shop/pull/5", self.runs.graph()["links"]["shop#1"]["pulls"][0]["url"])
        self.assertEqual({}, self.runs._links(["yard#1", "shop#0", "shop#1x", "shop#", "shop#-1", "shop"]))
        self.put(self.root.parent / "shop" / ".harness" / "config.json", {"repo": "", "task_list": "shop.md"})
        self.assertEqual({}, self.links())

    def test_the_runs_answer_has_the_links_of_its_tasks_and_of_the_nights_groups(self):
        self.tasks(self.row(1))
        self.held("#7", status="done", pr=4)
        self.told(p5=("open", 1))
        links = self.runs.overview(5)["links"]
        self.assertEqual([4], [p["number"] for p in links["shop#7"]["pulls"]])

    def synced(self, number=90, repo="shop", bumps=(), **entry):
        """An open sync of the repository, and with `entry` the night that held it."""
        self.pulls[f"own/{repo}"] = {"sync": {"number": number, "commit": "abc1234", "behind": 3}, "bumps": list(bumps)}, ""
        if entry:
            held = {**self.entry, "kind": "sync", "keys": [], "issues": [], "rows": None, "pr": number, **entry}
            self.put(
                self.root.parent / repo / "artifacts" / "dispatch" / RUN / "state.json",
                {"run": RUN, "groups": {f"sync-{number}": held}})

    def test_an_open_sync_with_a_running_group_is_one_node_in_work(self):
        self.synced(status="running", session_id=None)
        self.put(self.night / "sync-90.pid", f"{os.getpid()}\n")
        self.working(said("on it"))
        node, = self.nodes().values()
        self.assertEqual(
            ("shop#90", "work", True, "https://github.com/own/shop/pull/90", {**self.ask, "group": "sync-90"}),
            tuple(node[k] for k in ("id", "state", "sync", "url", "log")))
        self.assertEqual(
            "Приносит коммит harness abc1234; репозиторий отстаёт на 3 коммита в payload, считая от последнего git fetch",
            node["note"])
        # It is no task, so it is counted apart from them.
        repo = self.runs.graph()["repos"][0]
        self.assertEqual(
            ({}, {}, 0, 1),
            (repo["counts"], repo["summary"]["parts"], repo["summary"]["running"], repo["syncs"]))

    def test_the_journal_counts_each_state_as_the_graph_does_and_its_parts_add_up(self):
        self.tasks(
            ("In progress", "| A9 | 1 | T | b | s |"),
            self.row(2, group="B1"),
            self.row(3, "after #2", group="B2"),
            self.row(4, "OWNER; which form", group="B3"),
            self.row(5, "OWNER", group="B4"),
            self.row(6, "OWNER", group="B5"),
            self.row(7, "2099-01-01", group="B6"),
            self.row(8, labels="bug, paused", group="B7"),
            self.row(9, "after #2", group="B8"),
            ("Paused", "| 10 | T | bug | cold | warm |"),
            ("Tracking", self.row(11)[1]))
        self.held("#6", status="returned", closed_from="handed-back", reason="Run the script")
        self.asked((5, "yes", 1))
        # An open issue that is in no list, as the graph has it.
        self.survey((12, "ready", ""))
        self.synced()
        shown, graph = self.runs.overview(5), self.runs.graph()
        counts, told = shown["nights"][0]["counts"], graph["repos"][0]["counts"]
        self.assertEqual(
            {
                "tasks": ["shop#3", "shop#9"],
                "paused": ["shop#8", "shop#10"],
                "date": ["shop#7"],
                "unplaced": ["shop#12"],
                "owner": ["shop#4", "shop#6"],
                "answered": ["shop#5"]},
            counts["parts"])
        # The most first, and together all that stands.
        size = {part: len(ids) for part, ids in counts["parts"].items()}
        self.assertEqual(sorted(size.values(), reverse=True), [*size.values()])
        self.assertEqual(
            (9, 9, ["shop#2"], 1),
            (counts["standing"], sum(size.values()), counts["able"], counts["syncs"]))
        self.assertEqual(
            {
                "work": counts["running"],
                "ready": counts["ready"],
                "owner": size["owner"] - 1,
                "error": 1,
                "waits": size["tasks"] + size["date"] + size["answered"] + size["unplaced"],
                "paused": size["paused"],
                "tracking": counts["tracking"]},
            told)
        self.assertEqual(
            {"shop#1", *counts["able"], *(key for ids in counts["parts"].values() for key in ids)},
            shown["tasks"].keys())
        self.assertEqual(
            ("отложена до условия", "warm"),
            tuple(shown["tasks"]["shop#10"][k] for k in ("why", "resume")))
        self.assertEqual(
            {
                "title": "T",
                "why": "ждёт #2",
                "url": "https://github.com/own/shop/issues/3",
                "severity": "medium",
                "kind": "bug"},
            shown["tasks"]["shop#3"])
        self.assertIn("ночь записала: Run the script", shown["tasks"]["shop#6"]["why"])

    def test_the_numbers_add_up_to_the_open_and_the_closed_issues(self):
        self.tasks(
            ("In progress", "| A9 | 1 | T | b | s |"),
            ("In progress", "| A1 | 2 | T | b | s |"),
            self.row(3, group="B1"),
            self.row(4, "after #3", group="B2"),
            self.row(5, "OWNER", group="B3"),
            ("Paused", "| 6 | T | bug | cold | warm |"),
            ("Tracking", self.row(7)[1]))
        # The night merged 2 and has not closed it yet, and 20 and 21 before; 3 is open again after its merge.
        self.put(
            self.night / "state.json",
            {
                "run": RUN,
                "groups": {
                    "A1": {"status": "verified", "keys": ["#2"]},
                    "A2": {"status": "done", "keys": ["#3", "#20", "#21"]}}})
        self.survey((8, "ready", ""), (9, "tracking", ""))
        counts = self.runs.graph()["repos"][0]["summary"]
        still_open, closed = {1, 3, 4, 5, 6, 7, 8, 9}, {2, 20, 21}
        self.assertEqual(len(still_open), sum(counts[key] for key in ("ready", "running", "standing", "tracking")))
        self.assertEqual((len(closed), sum(map(len, counts["parts"].values()))), (counts["done"], counts["standing"]))
        self.assertEqual([1, 1, 4, 3, 2], [counts[key] for key in ("ready", "running", "standing", "done", "tracking")])

    def test_ready_is_what_a_night_with_a_seat_free_could_start(self):
        for why, group, part in (
            ("no slot left", {}, None),
            ("overlaps A1", {}, "files"),
            (task_graph.UNKNOWN_HOLD, {}, "files"),
            (task_graph.RED_HOLD, {}, "main"),
            ("ready to merge: waits on the red main, #70, until it closes", {}, "main"),
            ("D1 goes next, it yielded its seat", {}, "tasks"),
            ("overlaps A1", {"status": "done"}, None)
        ):
            self.tasks(("In progress", "| A1 | 1 | T | b | s |"), self.row(2, group="B1"))
            self.waiting(why, **group)
            counts = self.runs.graph()["repos"][0]["summary"]
            with self.subTest((why, group)):
                self.assertEqual(
                    (["shop#2"], {}) if part is None else ([], {part: ["shop#2"]}),
                    (counts["able"], counts["parts"]))

    def test_a_ready_row_whose_text_names_no_path_stands_with_no_night_open_too(self):
        self.tasks(self.row(2, group="B1"), self.row(3, group="B2"), self.row(4, group="B3"))
        self.put(self.night / "report.md", "")
        self.put(self.night / "bodies" / "2.txt", "T\n\nMake it better.")
        self.put(self.night / "bodies" / "3.txt", "T\n\nChange `src/a.py`.")
        for _ in range(2):
            counts, why = self.runs.graph()["repos"][0]["summary"], self.nodes()["shop#2"]["why"]
            # What no night has read yet is not known to name none.
            self.assertEqual((["shop#3", "shop#4"], {"files": ["shop#2"]}), (counts["able"], counts["parts"]))
            self.assertIn("неизвестно, какие файлы", why)
        self.put(self.night / "bodies" / "2.txt", "T\n\nChange `src/b.py`.")
        self.assertEqual(3, self.runs.graph()["repos"][0]["summary"]["ready"])

    def test_a_night_under_a_red_main_hides_no_row_whose_text_names_no_path(self):
        self.tasks(self.row(1, title="main is red: ci", group="B1"), self.row(2, group="B2"), self.row(3, group="B3"))
        self.put(self.night / "bodies" / "2.txt", "T\n\nMake it better.")
        self.put(
            self.night / "state.json",
            {"run": RUN, "groups": {}, "held_back": dict.fromkeys(("B2", "B3"), task_graph.RED_HOLD)})
        parts = self.runs.graph()["repos"][0]["summary"]["parts"]
        self.assertEqual((["shop#2"], ["shop#3"]), (parts["files"], parts["main"]))

    def test_one_walk_of_a_repository_serves_every_group_and_none_where_nothing_changed(self):
        self.tasks(self.row(2, group="B1"), self.row(3, group="B2"), self.row(4, group="B3"))
        for n in (2, 3, 4):
            self.put(self.night / "bodies" / f"{n}.txt", f"T\n\nChange `src/{n}`.")
        with mock.patch.object(conduct_board, "paths_of", wraps=conduct_board.paths_of) as walked:
            self.runs.graph()
            self.assertEqual(1, walked.call_count)
            self.runs.graph()
            self.assertEqual(1, walked.call_count)

    def test_a_row_no_session_has_placed_stands(self):
        self.tasks(self.row(2, dispatch_board.UNPLACED, group="U2"), self.row(3, group="B2"))
        counts = self.runs.graph()["repos"][0]["summary"]
        self.assertEqual((["shop#3"], {"unplaced": ["shop#2"]}), (counts["able"], counts["parts"]))
        self.assertEqual(task_graph.NOT_PLACED, self.nodes()["shop#2"]["why"])

    def test_the_four_places_show_the_same_numbers_for_one_repository(self):
        self.tasks(
            ("In progress", "| A1 | 1 | T | b | s |"),
            self.row(2, group="B1"),
            self.row(3, "after #2", group="B2"),
            self.row(4, "OWNER; which form", group="B3"),
            ("Paused", "| 6 | T | bug | cold | warm |"),
            ("Tracking", self.row(7)[1]))
        self.survey((2, "ready", ""), (3, "blocked", ""), (4, "owner", ""), (6, "paused", ""), (7, "tracking", ""))
        base, night = self.root / "artifacts" / "conduct" / RUN, self.night.parent / "20260101-020202"
        self.put(base / "state.json", {"repos": ["shop"]})
        # The run's first night has ended, and the second runs: the card is of the whole run, as the island is.
        self.put(self.night / "state.json", {"run": RUN, "groups": {"A1": {"status": "done", "keys": ["#20", "#21"]}}})
        self.put(self.night / "report.md", "")
        self.put(
            night / "state.json",
            {"groups": {"A1": {"status": "running", "keys": ["#1"]}, "A2": {"status": "done", "keys": ["#22"]}}})
        self.put(night / "A1.pid", f"{os.getpid()}\n")
        self.put(night / "A2.session.json", {"ended": noon(self.one_day())})
        shown, island = self.runs.overview(5), self.runs.graph()["repos"][0]["summary"]
        self.assertEqual(
            {
                "ready": 1,
                "running": 1,
                "standing": 3,
                "done": 3,
                "done_today": 1,
                "tracking": 1,
                "able": ["shop#2"],
                "others": None,
                "agents": 1,
                "crews": [],
                "busy": ["shop#1"],
                "past": ["shop#20", "shop#21", "shop#22"],
                "parts": {"tasks": ["shop#3"], "owner": ["shop#4"], "paused": ["shop#6"]}},
            island)
        run, card = shown["conducts"][0]["counts"], next(n["counts"] for n in shown["nights"] if n["open"])
        self.assertEqual([island, island], [{key: counts[key] for key in island} for counts in (run, card)])
        self.assertEqual(island, {key: self.runs.totals(RUN)[key] for key in island})
        # Closed with the running one landed and nothing taken, the run left standing what stood and what could start.
        self.put(night / "A1.session.json", {})
        self.put(
            night / "state.json",
            {"groups": {"A1": {"status": "done", "keys": ["#1"]}, "A2": {"status": "done", "keys": ["#22"]}}})
        self.put(night / "report.md", "")
        self.put(self.root / "artifacts" / "conduct" / "open", "")
        self.assertEqual(
            {"done": island["done"] + island["running"], "standing": island["standing"] + island["ready"]},
            self.runs.overview(5)["conducts"][0]["counts"])

    def test_a_severity_is_of_the_labels_and_an_issue_without_one_is_told_from_one_nobody_has_read(self):
        self.tasks(
            ("In progress", "| A9 | 1 | T | b | s |"),
            self.row(2, labels="harness, low, Critical, test-gap"),
            self.row(3, labels="documentation, bug"),
            self.row(4, labels="low"),
            ("Paused", "| 6 | T | security, high | cold | warm |"))
        self.survey((9, "ready", ""))

        def seen():
            return {key: (node["severity"], node["kind"]) for key, node in self.nodes().items()}
        listed = {
            "shop#1": (None, None),
            "shop#2": ("critical", "test-gap"),
            "shop#3": ("", "bug"),
            "shop#4": ("low", ""),
            "shop#6": ("high", "security"),
            "shop#9": (None, None)}
        self.assertEqual(listed, seen())
        # What GitHub says now is newer than the list, and says it of what the list has no labels of.
        self.pulls["own/shop"] = {"labels": {1: ["medium", "enhancement"], 4: ["high", "documentation"], 9: []}}, ""
        self.assertEqual(
            {**listed, "shop#1": ("medium", "enhancement"), "shop#4": ("high", "documentation"), "shop#9": ("", "")},
            seen())

    def test_a_card_and_an_item_of_the_owners_give_the_severity_of_each_task(self):
        self.tasks(
            self.row(7, "OWNER; which form", labels="bug, low"),
            self.row(8, "OWNER; which form", labels="security, high"))
        rows = [self.row(7, labels="bug, low")[1], self.row(8, labels="bug")[1]]
        self.held("#7", "#8", issues=[7, 8, 9], rows=rows, status="handed-back", reason="Decide")
        shown = self.runs.overview(5)
        # The list has the second's newer labels, and nothing has those of the third.
        self.assertEqual(
            [("#7", "low", "bug"), ("#8", "high", "security"), ("#9", None, None)],
            [tuple(task[key] for key in ("id", "severity", "kind")) for task in shown["nights"][0]["groups"][0]["tasks"]])
        told = {task["id"]: task["severity"] for item in shown["yours"]["now"] for task in item["tasks"]}
        self.assertEqual({"shop#7": "low", "shop#8": "high"}, told)
        # What GitHub says is told where the list cannot be read, too.
        self.pulls["own/shop"] = {"labels": {9: ["critical", "bug"]}}, ""
        (self.root.parent / "shop.md").write_text("| half", encoding="utf-8")
        self.assertEqual(
            ["low", "", "critical"],
            [task["severity"] for task in self.runs.overview(5)["nights"][0]["groups"][0]["tasks"]])
        self.held("#7", issues=[], kind="sync", rows=[])
        self.assertEqual([], self.runs.overview(5)["nights"][0]["groups"][0]["tasks"])

    def test_what_is_in_work_and_done_is_told_by_its_nights_rows(self):
        self.tasks(("In progress", "| A9 | 1 | Listed | b | s |"))
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        rows = {n: self.row(n, labels="bug, high", title=f"T{n}")[1] for n in (2, 9, 10)}
        self.put(
            self.night / "state.json",
            {"groups": {
                "A1": {"status": "running", "keys": ["#2"], "rows": [rows[2]]},
                "B1": {"status": "done", "keys": ["#10", "#9", "#11"], "rows": [rows[9], rows[10], "| odd"]}}})
        shown = self.runs.overview(5)
        counts, tasks = shown["nights"][0]["counts"], shown["tasks"]
        self.assertEqual((["shop#1", "shop#2"], ["shop#9", "shop#10", "shop#11"]), (counts["busy"], counts["past"]))
        self.assertEqual((counts["running"], counts["done"]), (len(counts["busy"]), len(counts["past"])))
        self.assertEqual("Listed", tasks["shop#1"]["title"])
        for number in (2, 9, 10):
            self.assertEqual(
                {
                    "title": f"T{number}",
                    "severity": "high",
                    "kind": "bug",
                    "why": "",
                    "url": f"https://github.com/own/shop/issues/{number}"},
                tasks[f"shop#{number}"])
        self.assertNotIn("shop#11", tasks)
        # What GitHub says now is newer than the night's row, of a task in no list too.
        self.pulls["own/shop"] = {"labels": {2: ["low", "security"]}}, ""
        shown = self.runs.overview(5)
        self.assertEqual(("low", "security"), tuple(shown["tasks"]["shop#2"][key] for key in ("severity", "kind")))
        self.state(status="running", keys=["#2"], issues=[2], rows=[rows[2]])
        self.assertEqual(
            [{"id": "#2", "title": "T2", "severity": "low", "kind": "security"}],
            self.runs.overview(5)["nights"][0]["groups"][0]["tasks"])

    def test_a_paused_task_says_in_short_what_it_waits_for(self):
        for cell, said in (
            ("Not before 2027-01-21 (owner, 2026-11-03); then a deployed store exists", "отложена до 21.01.2027"),
            ("#77 closes; the owner asked not to be asked before 2026-12-26", "отложена до 26.12"),
            ("2027-02-01", "отложена до 01.02.2027"),
            ("the paused label is removed", "отложена вами, срока нет"),
            ("The owner removes the `paused` label", "отложена вами, срока нет"),
            ("", "отложена вами, срока нет"),
            ("another row lands and the owner removes the paused label", "отложена до условия"),
            ("A domain exists", "ждёт домена, которого ещё нет"),
            ("a build reaches a device", "ждёт устройства, которого ещё нет"),
            ("a deployed realm exists", "ждёт развёрнутой среды, которой ещё нет"),
            ("A provider sandbox exists", "ждёт того, чего ещё нет"),
            ("Decided 2026-11-03 to wait", "отложена до условия"),
            ("decided on 2026-11-03 to wait until a domain exists", "ждёт домена, которого ещё нет"),
            ("Decided on 2026-11-03: not before 2027-02-01", "отложена до 01.02.2027")
        ):
            with self.subTest(cell):
                self.assertEqual(said, task_graph.paused_for(cell, date(2026, 12, 1)))

    def test_an_issue_its_merge_left_open_with_no_row_yet_is_not_done(self):
        self.held("#12", "#13", status="done")
        for kind, *told in (
            ("ready", {"unplaced": ["shop#12"]}, 0),
            ("paused", {"paused": ["shop#12"]}, 0),
            ("tracking", {}, 1)
        ):
            self.survey((12, kind, ""))
            counts = self.runs.overview(5)["nights"][0]["counts"]
            with self.subTest(kind):
                self.assertEqual([1, *told], [counts[key] for key in ("done", "parts", "tracking")])

    def test_a_task_its_group_or_the_night_holds_waits_for_tasks(self):
        self.tasks(self.row(1), self.row(2, "2099-01-01"), self.row(3, group="B1"))
        with mock.patch.object(self.runs, "_holds", return_value={"#3": task_graph.Hold("держит A9")}):
            nodes = self.nodes()
        self.assertEqual(["tasks", "date", "tasks"], [nodes[f"shop#{n}"]["part"] for n in (1, 2, 3)])

    def test_a_sync_takes_its_state_from_the_night_that_held_it(self):
        for entry, state, why in (
            ({}, "ready", "ждёт свободного исполнителя"),
            ({"status": "relaunch"}, "work", ""),
            ({"status": "merged-claimed"}, "work", ""),
            (
                {"status": "closed", "closed_from": "handed-back", "reason": "a dirty tree"},
                "waits",
                "ответ нужен оркестратору: ночь записала: a dirty tree"),
            (
                {"status": "closed", "closed_from": "stopped", "reason": "checks: web"},
                "waits",
                "ответ нужен оркестратору: не прошли проверки: web"),
            ({"status": "crashed-before-launch", "reason": "no"}, "error", "")
        ):
            self.synced(**entry)
            with self.subTest(entry):
                node, = self.nodes().values()
                self.assertEqual((state, why), (node["state"], node["why"]))
        # A night that closed over a running sync runs it no more.
        self.synced(status="running")
        self.assertEqual("work", self.states()["shop#90"])
        self.put(self.night / "report.md", "x")
        for status in ("running", "merged-claimed"):
            self.synced(status=status)
            self.assertEqual("ready", self.states()["shop#90"])

    def test_a_sync_handed_back_over_an_issue_has_its_line_until_the_issue_is_closed(self):
        self.tasks(self.row(9), repo="shed")
        held = {"until": "superseded", "issues": ["own/shed#9"]}
        self.synced(status="closed", closed_from="handed-back", reason="a defect", held=held)
        node = self.nodes()["shop#90"]
        self.assertEqual(
            ("waits", ["shed#9"], "ждёт shed#9", 1),
            tuple(node[k] for k in ("state", "waits", "why", "level")))
        self.tasks(self.row(10), repo="shed")
        node = self.nodes()["shop#90"]
        self.assertEqual(("waits", []), (node["state"], node["waits"]))
        self.assertIn("ждёт следующей синхронизации", node["why"])
        # One of its own repository only holds the same head, and an older record names it in its reason alone.
        self.tasks(self.row(4), self.row(12))
        for over in ({"held": {"until": "closed", "issues": ["#4"]}}, {"reason": "waits for shop#4"}):
            self.tasks(self.row(4), self.row(12))
            self.synced(status="closed", **{"closed_from": "handed-back", "reason": "", **over})
            self.assertEqual(("waits", ["shop#4"]), tuple(self.nodes()["shop#90"][k] for k in ("state", "waits")))
            self.tasks(self.row(12))
            self.assertEqual("ready", self.states()["shop#90"])
        # A hold that names no issue asks nothing of the owner either: a defect with no number, or a network that failed.
        for until, state in (("superseded", "waits"), ("closed", "ready")):
            self.synced(
                status="closed",
                closed_from="handed-back",
                reason="see shop#12",
                held={"until": until, "issues": []})
            self.assertEqual((state, []), tuple(self.nodes()["shop#90"][k] for k in ("state", "waits")))
            self.assertEqual("unmerged", self.group()["status"])
        # An issue only the owner can move is theirs by itself, and what to do with the sync is the conductor's.
        self.tasks(self.row(4, "OWNER"))
        self.synced(status="closed", closed_from="handed-back", held={"until": "closed", "issues": ["#4"]})
        self.assertEqual("conductor", self.nodes()["shop#90"]["part"])

    def test_a_task_that_waits_for_a_sync_has_a_line_from_it(self):
        self.synced()
        self.tasks(
            self.row(1, "#90"),
            self.row(2, "after the harness sync", group="B1"),
            self.row(3, group="B2"),
            *(self.row(n, cell, group=f"C{n}") for n, cell in enumerate(
                (
                    "someday, see sync_pr.py and sync.yml",
                    "OWNER; a sync broke it",
                    "after sync-launch is split",
                    "after the sync of own/shed"),
                10)))
        self.tasks(self.row(5, "own/shop#90"), repo="shed")
        waits = {key: node["waits"] for key, node in self.nodes().items()}
        self.assertEqual(
            {
                "shop#1": ["shop#90"],
                "shop#2": ["shop#90"],
                "shop#3": [],
                "shop#90": [],
                "shed#5": ["shop#90"],
                **{f"shop#{n}": [] for n in range(10, 14)}},
            waits)
        self.assertEqual("waits", self.states()["shed#5"])

    def test_a_sync_is_drawn_where_the_task_list_cannot_be_read(self):
        self.put(self.tasks(), "# not a list")
        self.tasks(self.row(5, "own/shop#90"), repo="shed")
        self.synced(status="closed", closed_from="stopped", reason="checks: web")
        graph = self.runs.graph()
        self.assertEqual("список задач не читается", graph["repos"][0]["error"])
        self.assertEqual(
            {"shop#90": "waits", "shed#5": "waits"},
            {node["id"]: node["state"] for node in graph["nodes"]})

    def test_a_sync_that_landed_is_gone(self):
        self.synced(status="closed", closed_from="verified")
        self.assertEqual({}, self.nodes())
        self.pulls["own/shop"] = {"sync": None, "bumps": []}, ""
        self.assertEqual({}, self.nodes())

    def test_dependabots_pull_requests_are_counted_and_one_under_repair_is_in_work(self):
        self.tasks(("In progress", "| D1 | 7 | T | b | s |"))
        self.pulls["own/shop"] = {
            "sync": None,
            "bumps": [{"number": 30, "title": "bump a"}, {"number": 31, "title": "bump b"}]}, ""
        self.held("#7", gid="D1", status="running", session_id=None)
        state = json.loads((self.night / "state.json").read_text(encoding="utf-8"))
        self.put(
            self.night / "state.json",
            {**state, "kind": "deps", "deps": {"repairs": {"bump a": {"issue": 7, "prs": [30]}}}})
        self.put(self.night / "D1.pid", f"{os.getpid()}\n")
        graph = self.runs.graph()
        self.assertEqual([("shop#7", "work")], [(node["id"], node["state"]) for node in graph["nodes"]])
        self.assertEqual(
            [
                {
                    "number": 30,
                    "title": "bump a",
                    "url": "https://github.com/own/shop/pull/30",
                    "issue": 7,
                    "work": True},
                {
                    "number": 31,
                    "title": "bump b",
                    "url": "https://github.com/own/shop/pull/31",
                    "issue": None,
                    "work": False}],
            graph["repos"][0]["bumps"])

    def test_a_repository_whose_pull_requests_cannot_be_read_says_so_and_keeps_what_it_had(self):
        self.synced()
        self.pulls["own/shop"] = self.pulls["own/shop"][0], "gh pr list failed: HTTP 502"
        graph = self.runs.graph()
        self.assertEqual(
            [("shop", "gh pr list failed: HTTP 502"), ("shed", "")],
            [(r["name"], r["unread"]) for r in graph["repos"]])
        self.assertEqual(["shop#90"], [node["id"] for node in graph["nodes"]])

    def test_every_source_of_the_page_is_listed_with_its_age_and_what_is_wrong(self):
        ago = lambda minutes: (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        listed = lambda: {each["name"]: each for each in self.runs.overview(5)["sources"]}
        # With no conductor run open the survey is not owed, and its absence is a note.
        self.synced()
        self.synced(repo="shed")
        self.pulls["own/shop"][0]["at"], self.pulls["own/shed"][0]["at"] = ago(1), ago(40)
        shown = listed()
        self.assertEqual(
            ["", "", "давно не читалось"],
            [shown[name]["wrong"] for name in ("shop: список задач", "shop: GitHub", "shed: GitHub")])
        self.assertEqual(
            ["", True],
            [shown["shop: обзор оркестратора"]["wrong"], "не показаны" in shown["shop: обзор оркестратора"]["note"]])
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        self.put(base / RUN / "state.json", {"run": RUN, "repos": ["shop", "absent"]})
        self.put(
            base / RUN / "minutes.json",
            {"at": ago(20), "left": None, "why": "HTTP 403", "runners": {"own/shop": {"why": "no answer"}}})
        self.put(self.tasks(repo="shed"), "# not a list")
        self.pulls["own/shop"] = self.pulls["own/shop"][0], "HTTP 502"
        self.assertEqual("", listed()["shop: GitHub"]["wrong"])
        self.pulls["own/shop"][0]["at"] = ago(16)
        shown = listed()
        self.assertEqual(
            {
                "shop: GitHub": "HTTP 502",
                "shop: обзор оркестратора": "ещё не прочитано",
                "shed: список задач": "не читается",
                "shed: GitHub": "давно не читалось",
                "absent": "репозитория нет в списке",
                "Минуты GitHub": "HTTP 403",
                "Раннер shop": "no answer"},
            {name: each["wrong"] for name, each in shown.items() if each["wrong"] and name.split(":")[0] in (
                "shop",
                "shed",
                "absent",
                "Минуты GitHub",
                "Раннер shop")})
        self.assertIsNotNone(shown["shop: GitHub"]["at"])
        self.assertTrue(shown["Агенты"]["wrong"])
        self.assertTrue([name for name, each in shown.items() if name.startswith("Claude: ") and each["wrong"]])
        self.assertEqual(
            [("shop", False), ("shed", True)],
            [(repo["name"], repo["outside"]) for repo in self.runs.graph()["repos"]])
        for minutes, wrong in ((30, ""), (70, "давно не читалось")):
            self.survey((9, "ready", ""), read=ago(minutes))
            self.assertEqual(wrong, listed()["shop: обзор оркестратора"]["wrong"])

    def asked(self, *questions, repo="shop"):
        """The open conductor run's questions, each (issue, answer or None, the hour it was answered) and more fields."""
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        self.put(
            base / RUN / "questions.json",
            {f"Q{at}": {
                "kind": "answer",
                "text": f"May #{number} go on?",
                "repo": repo,
                "issue": number,
                "answer": answer,
                "answered": answer and f"2026-01-02T{hour:02}:00:00+00:00",
                **(more[0] if more else {})}
                for at, (number, answer, hour, *more) in enumerate(questions, 1)})

    def card(self, key="shop#4"):
        node = self.nodes()[key]
        return node["state"], node["why"]

    def test_an_answered_task_waits_for_the_next_night_and_not_for_the_owner(self):
        self.tasks(
            self.row(4, "OWNER; which form"),
            self.row(5, "OWNER; which form", group="B1"),
            self.row(6, "OWNER", group="B2"))
        self.asked((4, "yes, go on", 1), (6, None, 0))
        self.assertEqual(("waits", "ответ получен (Q1), возьмёт следующая ночь"), self.card())
        self.assertEqual({"waits": 1, "owner": 2}, self.runs.graph()["repos"][0]["counts"])
        # A question about the same number elsewhere is no answer here.
        self.asked((4, "yes, go on", 1), repo="shed")
        self.assertEqual("owner", self.states()["shop#4"])

    def test_a_task_asked_about_again_after_its_answer_waits_for_the_owner(self):
        self.tasks(self.row(4, "OWNER"))
        self.pulls["own/shop"] = {"sync": None, "bumps": [], "approved": [4]}, ""
        self.asked((4, "yes", 1), (4, None, 0))
        self.assertEqual(("owner", "ждёт вас: Q2: May #4 go on?"), self.card())

    def test_an_approved_pull_request_is_not_the_owners(self):
        self.tasks(self.row(4, "OWNER"))
        self.pulls["own/shop"] = {"sync": None, "bumps": [], "approved": [4]}, ""
        self.assertEqual(("waits", "слияние одобрено, возьмёт следующая ночь"), self.card())
        self.pulls.clear()
        for answer, why in (
            ("yes", "ответ получен (Q1), возьмёт следующая ночь"),
            ("no", "ответ нужен оркестратору: вы ответили «нет» (Q1), и дальше решает он")
        ):
            self.asked((4, answer, 1, {"kind": "merge", "pr": 9}))
            with self.subTest(answer):
                self.assertEqual(("waits", why), self.card())

    def test_an_approval_is_of_the_whole_group(self):
        self.tasks(self.row(4, "OWNER"), self.row(5, "OWNER; which form"), self.row(6, "OWNER; which form", group="B1"))
        self.pulls["own/shop"] = {"sync": None, "bumps": [], "approved": [4]}, ""
        self.assertEqual({"shop#4": "waits", "shop#5": "waits", "shop#6": "owner"}, self.states())
        self.pulls.clear()
        for kind, state in (("merge", "waits"), ("answer", "owner")):
            self.asked((4, "yes", 1, {"kind": kind}))
            with self.subTest(kind):
                self.assertEqual(state, self.states()["shop#5"])
        self.asked((4, "yes", 1, {"kind": "merge"}), (5, None, 0))
        self.assertEqual("owner", self.states()["shop#5"])

    def test_an_answer_that_holds_its_task_says_what_for(self):
        self.tasks(self.row(4, "OWNER"))
        self.asked((4, "yes", 1), (4, "not before the image is out", 2, {"holds": True}))
        self.assertEqual(("waits", "ответ получен (Q2), задача отложена: not before the image is out"), self.card())

    def test_an_answer_a_night_has_worked_from_is_spent(self):
        self.tasks(self.row(4, "OWNER"))
        self.asked((4, "yes", 5))
        line = "- 2026-01-02: Q: May #4 go on? A: yes"
        for launched, decided, state in (
            ("2026-01-02T04:00:00+00:00", [], "waits"),
            ("2026-01-02T06:00:00+00:00", [], "error"),
            ("2026-01-02T04:00:00+00:00", [line], "error"),
            (None, [], "waits")
        ):
            self.held(
                "#4",
                status="returned",
                closed_from="handed-back",
                reason="no key",
                launched=launched,
                decided={"4": decided})
            with self.subTest((launched, decided)):
                self.assertEqual(state, self.states()["shop#4"])

    def test_the_same_words_said_to_an_earlier_question_do_not_spend_an_answer(self):
        self.tasks(self.row(4, "OWNER"))
        self.asked((4, "yes", 1), (4, "yes", 5, {"text": "And the rest?"}))
        for line, state in (("Q: May #4 go on? A: yes", "waits"), ("Q: And the rest? A: yes", "error")):
            self.held(
                "#4",
                status="returned",
                closed_from="handed-back",
                reason="no key",
                launched="2026-01-02T04:00:00+00:00",
                decided={"4": [f"- 2026-01-02: {line}"]})
            with self.subTest(line):
                self.assertEqual(state, self.states()["shop#4"])

    def test_what_else_holds_an_answered_task_still_does(self):
        self.tasks(
            self.row(4, "OWNER; #5"),
            self.row(5, group="B1"),
            self.row(6, "OWNER", group="B2"),
            self.row(7, "OWNER; which form", group="B2"),
            self.row(8, "OWNER", group="B3"),
            self.row(9, group="B3"),
            self.row(10, "OWNER", labels="bug, question", group="B4"),
            self.row(11, "OWNER", group="B5"))
        self.asked(*((number, "yes", 1) for number in (4, 6, 8, 10, 11)))
        self.survey((11, "owner", "labelled agent-skip"))
        nodes = self.nodes()
        self.assertEqual(
            ("waits", "ждёт #5; ответ получен (Q1)", ["shop#5"]),
            tuple(nodes["shop#4"][k] for k in ("state", "why", "waits")))
        self.assertEqual(("waits", "в одной группе с #7, а та не готова; ответ получен (Q2)"), self.card("shop#6"))
        # Until a night takes the mark off, the ready one of its group waits with it.
        self.assertEqual(("waits", "в одной группе с #8, а та не готова"), self.card("shop#9"))
        self.assertEqual(["waits", "owner", "owner"], [nodes[f"shop#{n}"]["state"] for n in (8, 10, 11)])

    def test_an_answered_task_paused_since_is_not_the_next_nights(self):
        path = self.tasks(self.row(4, "OWNER"))
        self.asked((4, "yes", 1))
        self.survey((4, "paused", ""), listed=os.stat(path).st_mtime_ns)
        self.assertEqual("paused", self.states()["shop#4"])

    def test_a_task_that_waits_for_the_owner_says_what_for(self):
        self.tasks(self.row(4, "OWNER"))
        merged = {"status": "done", "decisions": ["#4 left open: the operator is not chosen"]}
        self.held("#4", **merged)
        self.assertEqual(("owner", "ждёт вас: ночь записала: the operator is not chosen"), self.card())
        self.held("#4", status="done", decisions=[])
        self.assertEqual("ответ нужен оркестратору: A1 влита, но не сказала, какая часть сделана", self.card()[1])
        self.held("#4", **merged)
        self.asked((4, None, 0))
        self.assertEqual("ждёт вас: Q1: May #4 go on?", self.card()[1])
        self.survey((9, "owner", "labelled question"))
        self.asked((9, None, 0))
        self.assertEqual(("owner", "метка question: Q1: May #9 go on?"), self.card("shop#9"))
        if hasattr(dispatch_board, "depends_reason"):
            self.tasks(self.row(4, "OWNER; by hand"))
            self.asked((4, None, 0))
            self.assertEqual("ждёт вас: by hand", self.card()[1])
        # A failure is in the card's own line, so what is asked is not lost behind it.
        self.tasks(self.row(4, "OWNER"))
        self.asked((4, None, 0))
        self.held("#4", status="returned", closed_from="stopped", reason="checks: web")
        node = self.nodes()["shop#4"]
        self.assertEqual(
            ("error", "ждёт вас: Q1: May #4 go on?", "не прошли проверки: web"),
            tuple(node[k] for k in ("state", "why", "reason")))

    def yours(self):
        return self.runs.graph()["yours"]

    def test_who_waits_goes_by_what_is_said_and_not_by_the_mark(self):
        # Six such rows stood in one list on 2026-12-24, and the owner asked which were theirs: a day agreed, a choice with no day, and a check a runner cancelled.
        day = (date.today() + timedelta(days=2)).isoformat()
        self.tasks(
            self.row(1, f"OWNER, {day}; rewrite the history", group="B1"),
            self.row(2, "OWNER; choose the operator", group="B2"),
            self.row(3, "#2", group="B3"),
            self.row(4, "OWNER", group="A1"),
            self.row(5, "OWNER", group="B5"))
        self.held("#4", status="returned", closed_from="handed-back", reason="checks: the runner cancelled web")
        nodes, found = self.nodes(), self.yours()
        self.assertEqual(
            {"shop#1": "date", "shop#2": "owner", "shop#3": "tasks", "shop#4": "conductor", "shop#5": "conductor"},
            {key: node["part"] for key, node in nodes.items()})
        item, = found["now"]
        self.assertEqual(
            ("shop#2", "choose the operator", 1, "https://github.com/own/shop/issues/2"),
            tuple(item[key] for key in ("id", "what", "holds", "url")))
        self.assertEqual(
            [("shop#1", "rewrite the history", day)],
            [(i["id"], i["what"], i["day"]) for i in found["dated"]])
        self.assertEqual(
            [("shop", 4, "checks: the runner cancelled web")],
            [(b["repo"], b["number"], b["why"]) for b in found["conductor"]])
        # A mark that says nothing is a fault of the list, and nobody's decision.
        self.assertEqual(["shop#5"], found["unsaid"])
        self.assertIn("не прошли проверки: the runner cancelled web", nodes["shop#4"]["why"])

    def test_a_day_agreed_is_the_owners_once_it_comes(self):
        today = self.one_day()
        for days, place in ((1, "dated"), (0, "now"), (-3, "now")):
            day = (today + timedelta(days=days)).isoformat()
            self.tasks(self.row(1, f"OWNER, {day}; rewrite the history"))
            found = self.yours()
            with self.subTest(days):
                self.assertEqual({"now": 0, "dated": 0, place: 1}, {key: len(found[key]) for key in ("now", "dated")})
                self.assertEqual("" if days <= 0 else day, found[place][0]["day"])
                self.assertEqual(day if days <= 0 else None, found[place][0]["since"])
                # No night takes it, before its day or after.
                self.assertEqual(0, self.runs.graph()["repos"][0]["summary"]["ready"])

    def test_an_issue_known_by_a_question_a_label_and_a_stopped_group_is_one_item(self):
        self.tasks(self.row(4, "OWNER; by hand", labels="bug, question"))
        self.held("#4", status="returned", closed_from="stopped", reason="no key")
        self.survey((4, "owner", "labelled question"))
        self.asked((4, None, 0))
        item, = self.yours()["now"]
        self.assertEqual(("shop#4", "May #4 go on?", "Q1"), tuple(item[key] for key in ("id", "what", "question")))
        self.assertEqual({"owner": ["shop#4"]}, self.runs.graph()["repos"][0]["summary"]["parts"])

    def test_an_answered_question_is_no_item(self):
        for section in (self.row(4, "OWNER"), ("In progress", "| A1 | 4 | T | b | s |")):
            self.tasks(section)
            self.held("#4", status="handed-back", reason="no key", launched="2026-01-02T00:00:00+00:00")
            self.asked((4, None, 0))
            with self.subTest(section[0]):
                self.assertEqual(1, len(self.yours()["now"]))
                self.asked((4, "yes", 1))
                self.assertEqual([], self.yours()["now"])
                self.assertEqual("answered", self.nodes()["shop#4"]["part"])

    def test_words_beside_no_mark_are_not_what_the_owner_is_to_decide(self):
        self.tasks(self.row(4, "none; shares the parser", labels="bug, question"))
        self.assertEqual([task_graph.OWNERS_LABELS["question"]], [item["what"] for item in self.yours()["now"]])

    def test_what_no_answer_gives_to_a_night_is_told_from_what_an_answer_does(self):
        self.tasks(
            self.row(1, "OWNER", labels="bug, agent-skip", group="B1"),
            self.row(2, "OWNER; rewrite it", labels="bug, agent-skip", group="B2"),
            self.row(3, "OWNER; choose it", group="B3"),
            self.row(4, "OWNER", labels="bug, question", group="B4"),
            self.row(5, "#1", group="B5"))
        found = {item["id"]: item for item in self.yours()["now"]}
        self.assertEqual(
            {"shop#1": True, "shop#2": True, "shop#3": False, "shop#4": False},
            {key: item["by_hand"] for key, item in found.items()})
        self.assertEqual(
            {"shop#1": ["shop#5"], "shop#2": [], "shop#3": [], "shop#4": []},
            {key: item["held"] for key, item in found.items()})
        # Nor does one free what a night handed back, or what asks a question too.
        for labels, handed in (("bug, agent-skip", True), ("bug, question, agent-skip", False), ("bug", True)):
            self.tasks(self.row(4, "OWNER", labels=labels))
            self.held(*["#4"] if handed else [], status="returned", closed_from="handed-back", reason="no key")
            with self.subTest(labels):
                self.assertEqual(["agent-skip" in labels], [item["by_hand"] for item in self.yours()["now"]])
        # Asked about, it waits for the answer.
        self.tasks(self.row(1, "OWNER", labels="bug, agent-skip"))
        self.asked((1, None, 0))
        self.assertFalse(next(item for item in self.yours()["now"] if item["id"] == "shop#1")["by_hand"])

    def test_an_answer_does_not_take_a_labelled_hand_back_off_the_list(self):
        self.held("#4", status="returned", closed_from="handed-back", reason="checks: web")
        self.asked((4, "yes", 1))
        for labels, part in (("bug", "answered"), ("bug, question", "owner"), ("bug, agent-skip", "owner")):
            self.tasks(self.row(4, "OWNER", labels=labels))
            with self.subTest(labels):
                self.assertEqual((part, part == "owner"), (self.nodes()["shop#4"]["part"], bool(self.yours()["now"])))

    def test_a_group_handed_back_for_one_reason_is_one_item(self):
        self.tasks(
            self.row(4, "OWNER"),
            self.row(5, "OWNER"),
            self.row(6, "#5", group="B1"),
            self.row(7, "OWNER; own", group="B2"),
            self.row(8, "OWNER; own", group="B2"),
            self.row(9, "OWNER; own", group="B3"))
        self.held("#4", "#5", status="returned", closed_from="handed-back", reason="no key", pr=12)
        found = {item["id"]: item for item in self.yours()["now"]}
        # What waits on the other of the group is held by the decision too, and so is the other.
        self.assertEqual({"shop#4": 2, "shop#7": 1, "shop#9": 0}, {key: item["holds"] for key, item in found.items()})
        self.assertEqual(
            ("Ночь вернула её вам: no key", 12),
            (found["shop#4"]["what"], found["shop#4"]["pr"]["number"]))
        self.assertEqual(("waits", "ждёт того же решения, что и #4"), self.card("shop#5"))
        self.assertEqual(3, len(self.runs.graph()["repos"][0]["summary"]["parts"]["owner"]))
        # The one a question names stands for the group.
        self.asked((5, None, 0))
        self.assertIn("shop#5", [item["id"] for item in self.yours()["now"]])
        self.assertEqual("ждёт того же решения, что и #5", self.card("shop#4")[1])
        self.asked((8, None, 0))
        self.assertEqual(["shop#8"], [item["id"] for item in self.yours()["now"] if item["id"] in ("shop#7", "shop#8")])

    def test_what_holds_most_is_first_and_then_the_oldest(self):
        self.tasks(
            self.row(1, "OWNER; a", group="B1"),
            self.row(2, "OWNER, 2026-01-05; b", group="B2"),
            self.row(3, "OWNER, 2026-01-04; c", group="B3"),
            self.row(4, "OWNER; d", group="B4"),
            self.row(5, "#4", group="B5"))
        self.assertEqual(["shop#4", "shop#3", "shop#2", "shop#1"], [item["id"] for item in self.yours()["now"]])
        # When a row turned the owner's is in the news of the open run.
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        turned = {"issue": "shop#1", "kind": "changed"}
        self.put(
            base / RUN / "news.json",
            [
                {**turned, "class": "owner", "at": "2026-01-01T00:00:00+00:00"},
                {**turned, "class": "ready", "at": "x"},
                {**turned, "class": "owner", "at": "2026-01-03T00:00:00+00:00"}])
        found = self.yours()["now"]
        self.assertEqual(
            (["shop#4", "shop#1", "shop#3", "shop#2"], "2026-01-03T00:00:00+00:00"),
            ([item["id"] for item in found], found[1]["since"]))

    def test_a_question_about_no_listed_issue_is_an_item_of_its_own(self):
        self.tasks(self.row(4, "OWNER"), ("Paused", "| 6 | T | bug | cold | warm |"))
        self.put(self.root / "artifacts" / "handoff" / "a.py", "pass")
        script = {
            "kind": "script",
            "script": "artifacts/handoff/a.py",
            "sha256": hashlib.sha256(b"pass").hexdigest(),
            "prompt": "Запустить?",
            "issue": None,
            "repo": None}
        merge = {"kind": "merge", "pr": 12, "prompt": "Готово"}
        stood = {
            "stood": "shed#30@abc",
            "issue": None,
            "repo": None,
            "text": "Dependabot's pull request shed#30 was left to a person two "
            "/deps nights running: Bump x: red. What should be done with it?"}
        self.asked(
            (4, None, 0, merge),
            (0, None, 0, script),
            (0, None, 0, stood),
            (4, None, 0),
            (6, None, 0),
            (77, None, 0))
        self.put(
            self.root / "artifacts" / "conduct" / RUN / "plan.json",
            [{"id": "s1", "status": "pending", "blocked_by": ["Q2"]}])
        found = {item["question"]: item for item in self.yours()["now"]}
        self.assertEqual(
            {"Q1": "Q1", "Q2": "Q2", "Q3": "Q3", "Q4": "shop#4", "Q5": "shop#6", "Q6": "Q6"},
            {qid: item["id"] for qid, item in found.items()})
        self.assertEqual(
            ("Одобрить слияние PR #12: Готово", "https://github.com/own/shop/pull/12"),
            (found["Q1"]["what"], found["Q1"]["pr"]["url"]))
        self.assertEqual(
            (
                "Разрешить запуск скрипта: Запустить?",
                f"! py -3.12 {(self.root / 'artifacts/handoff/a.py').as_posix()}",
                1),
            tuple(found["Q2"][key] for key in ("what", "command", "steps")))
        self.assertEqual(
            ("Решить, что делать с PR shed#30 от Dependabot: Bump x: red", 30),
            (found["Q3"]["what"], found["Q3"]["pr"]["number"]))
        self.assertEqual("https://github.com/own/shop/issues/77", found["Q6"]["url"])
        self.assertEqual(("shop", "", "shed"), tuple(found[qid]["repo"] for qid in ("Q1", "Q2", "Q3")))
        # A paused task asked about stands on the owner, whatever its section.
        self.assertEqual(
            {"shop#4": "owner", "shop#6": "owner"},
            {key: node["part"] for key, node in self.nodes().items()})

    def test_a_task_asked_about_is_the_owners_though_a_night_could_start_it(self):
        self.tasks(self.row(4), self.row(5, "#4", group="B1"))
        self.asked((4, None, 0), (5, None, 0))
        self.assertEqual(
            {"shop#4": ("owner", "ждёт вас: Q1: May #4 go on?"), "shop#5": ("owner", "ждёт вас: Q2: May #5 go on?")},
            {key: self.card(key) for key in self.nodes()})
        graph = self.runs.graph()
        self.assertEqual(
            (0, 2, 2),
            (
                graph["repos"][0]["summary"]["ready"],
                len(graph["repos"][0]["summary"]["parts"]["owner"]),
                len(graph["yours"]["now"])))

    def test_a_hand_back_gives_the_command_it_owes(self):
        self.tasks(self.row(4, "OWNER"))
        oid, tree = "a" * 40, ".claude/worktrees/a"
        self.held("#4", status="returned", closed_from="handed-back", reason="cut", issues=[4])
        self.put(
            self.night / "A1.json",
            {"reason": f"refused; run `! bash .claude/scripts/gh-pr-merge.sh 12 {oid}` and carry on"})
        self.assertEqual(f"! bash .claude/scripts/gh-pr-merge.sh 12 {oid}", self.yours()["now"][0]["command"])
        script, records = self.repo / tree / "artifacts" / "handoff" / "fix.sh", self.repo / "artifacts" / "dispatch" / "handbacks.json"
        self.put(script, "true")
        record = {"issues": [4], "script": "artifacts/handoff/fix.sh", "sha256": hashlib.sha256(b"true").hexdigest()}
        self.put(records, {tree: record})
        self.assertEqual(
            f"! bash {(self.repo / tree).as_posix()}/artifacts/handoff/fix.sh",
            self.yours()["now"][0]["command"])
        # Neither a script that is not the one handed back nor a command of the executor's own words is there to be copied.
        for other in (
            {"sha256": "0" * 64},
            {"script": "../../fix.sh"},
            {"script": "artifacts/handoff/../fix.sh"},
            {"script": "artifacts/handoff/gone.sh"}
        ):
            self.put(
                self.night / "A1.json",
                {"reason": "run ! bash /tmp/x.sh, ! bash .claude/scripts/../x.sh or ! py -3.12 x.py"})
            self.put(records, {tree: {**record, **other}})
            with self.subTest(other):
                self.assertEqual("", self.yours()["now"][0]["command"])
        # Nor is one offered cut short of an argument that is no number.
        helper = "! bash .claude/scripts/x.sh"
        for reason, owed in (
            (f"{helper} fix/a start", ""),
            (f"{helper} 12 --flag 'text'", ""),
            (f"`{helper} 12 a`", ""),
            (f"{helper} 12", f"{helper} 12"),
            (f"run {helper} 12. Then go on", f"{helper} 12")
        ):
            self.put(self.night / "A1.json", {"reason": reason})
            with self.subTest(reason):
                self.assertEqual(owed, self.yours()["now"][0]["command"])
        self.put(self.night / "A1.json", {"reason": "nothing to run!"})
        self.put(self.repo / "artifacts" / "dispatch" / "handbacks.json", {})
        self.assertEqual("", self.yours()["now"][0]["command"])

    def test_a_hand_back_over_the_runner_the_network_a_check_or_a_sync_is_the_conductors_and_late_after_half_an_hour(self):
        self.tasks(self.row(4, "OWNER"))
        ago = lambda minutes: (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()  # noqa: E731
        for reason, minutes, late in (
            ("runner: a cancelled job", 45, True),
            ("network: no answer", 10, False),
            ("checks: web", 31, True),
            ("CI is not green on #9 at abc", 2, False),
            ("main-red-guard is red on abc", 2, False),
            ("it yielded its seat 3 times in a row and is held again: runner: x", 1, False),
            ("stopped mid-run: by hand", 1, False)
        ):
            self.held("#4", status="returned", closed_from="handed-back", reason=reason)
            self.put(self.night / "A1.session.json", {"ended": ago(minutes)})
            with self.subTest(reason):
                found = self.yours()
                self.assertEqual(
                    ([], [(minutes, late)]),
                    (found["now"], [(b["minutes"], b["late"]) for b in found["conductor"]]))
                self.assertEqual((late, "conductor"), tuple(self.nodes()["shop#4"][key] for key in ("late", "part")))
        # Written in the row what for, it is the owner's, and what the cell said before the night is no reason for this.
        self.tasks(self.row(4, "OWNER; pay for the runner"))
        self.assertEqual(["pay for the runner"], [item["what"] for item in self.yours()["now"]])
        launched = self.row(4, "none; pay for the runner")[1]
        self.held("#4", status="returned", closed_from="handed-back", reason="runner: x", rows=[launched])
        self.assertEqual([], self.yours()["now"])
        self.tasks()
        self.synced(status="closed", closed_from="handed-back", reason="a dirty tree")
        self.assertEqual(([], [90]), (self.yours()["now"], [each["number"] for each in self.yours()["conductor"]]))
        self.asked((90, None, 0))
        self.assertEqual((["shop#90"], []), ([item["id"] for item in self.yours()["now"]], self.yours()["conductor"]))
        self.asked((90, "take it again", 1))
        self.assertEqual(([], []), (self.yours()["now"], self.yours()["conductor"]))

    def test_a_red_main_is_the_owners_only_where_they_are_asked(self):
        for cell, part in (
            ("none", "stopped"),
            ("none; it blocks a release", "stopped"),
            ("OWNER; pay for the runner", "owner"),
            ("OWNER", "conductor")
        ):
            self.tasks(self.row(7, cell, title="main is red: ci"))
            with self.subTest(cell):
                self.assertEqual((part, part == "owner"), (self.nodes()["shop#7"]["part"], bool(self.yours()["now"])))
        # Green again with its cause unknown, it is a person's to close, with a row and with none.
        for rows in ((self.row(7, title="main is red: ci"),), ()):
            self.tasks(*rows)
            self.survey((
                7,
                "owner",
                "main is green again by https://x/runs/2, and a check had failed: a person states it"))
            with self.subTest(rows=len(rows)):
                self.assertEqual(
                    [("shop#7", "main снова зелёный; назовите причину и закройте")],
                    [(item["id"], item["what"]) for item in self.yours()["now"]])
                self.assertEqual("owner", self.nodes()["shop#7"]["part"])

    def test_the_journal_and_the_graph_give_one_list(self):
        self.tasks(self.row(4, "OWNER; a"), self.row(5, "OWNER; b", group="B1"))
        self.asked((77, None, 0))
        self.assertEqual(self.runs.graph()["yours"], self.runs.overview(5)["yours"])
        self.assertEqual(3, len(self.yours()["now"]))
        # With no run open at all the header has its number too.
        self.put(self.night / "report.md", "")
        self.put(self.root / "artifacts" / "conduct" / "open", "")
        self.assertEqual(["shop#4", "shop#5"], [item["id"] for item in self.runs.overview(5)["yours"]["now"]])

    def test_a_night_that_changes_is_read_again(self):
        self.tasks(self.row(7, "OWNER; which form"))
        self.assertEqual("owner", self.states()["shop#7"])
        self.held("#7", status="stopped")
        self.assertEqual("error", self.states()["shop#7"])


class PullsTests(unittest.TestCase):
    FOOTER = "Text\n\nOpened by the blueprint-harness sync workflow, in run https://example.test/1."

    TODAY = {"day": "2026-01-01", "since": None, "filed": [], "gone": [4]}

    def setUp(self):
        self.moved = read_pulls.moved
        held = mock.patch.object(read_pulls, "moved", return_value=self.TODAY)
        held.start()
        self.addCleanup(held.stop)
        self.enterContext(mock.patch.dict(
            os.environ,
            {"GH_LIMIT_DIR": self.enterContext(tempfile.TemporaryDirectory())}))

    def test_what_came_and_went_is_counted_from_the_local_midnight(self):
        today = self.enterContext(fixed_day())
        at = datetime.combine(today, datetime.min.time()).astimezone(timezone.utc)
        before, after = ((at + timedelta(seconds=n)).strftime("%Y-%m-%dT%H:%M:%SZ") for n in (-1, 0))
        rows = [[*row, f"T{row[0]}", ["bug"]] for row in (
            [1, after, None],
            [2, after, after],
            [3, before, after],
            [4, before, None],
            [5, before, before])]
        with mock.patch.object(sync_pr, "read", return_value="".join(json.dumps(row) + "\n" for row in rows)) as read:
            self.assertEqual(
                {
                    "day": today.isoformat(),
                    "since": None,
                    "gone": [2, 3],
                    "filed": [
                       {"number": n, "at": after, "title": f"T{n}", "labels": ["bug"], "closed": n == 2} for n in (1, 2)]},
                self.moved("own/shop"))
            self.assertIn(f"since={after}", " ".join(read.call_args.args[0]))
            read.return_value = ""
            self.assertEqual(([], []), tuple(self.moved("own/shop")[key] for key in ("filed", "gone")))
            for text in (
                "no JSON",
                "[5]",
                '[5, null, null, "T", []]',
                f'[5, "{after}", null, "T", null]',
                f'[null, "{after}", null, "T", []]',
                "7"
            ):
                read.return_value = text
                with self.subTest(text), self.assertRaises(sync_pr.Refusal):
                    self.moved("own/shop")

    def test_what_came_since_the_run_began_is_the_days_before_and_today(self):
        at = datetime.combine(self.enterContext(fixed_day()), datetime.min.time()).astimezone(timezone.utc)
        said = lambda hours: (at + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = "".join(json.dumps([n, said(hour), None, "T", []]) + "\n" for n, hour in ((1, 0), (2, 5)))
        # A run of an earlier day has GitHub count up to midnight; one of today needs no more than what is read already.
        for hours, answers, since in ((-30, [rows, "266\n"], 268), (2, [rows], 1), (0, [rows], 2)):
            with self.subTest(hours), mock.patch.object(sync_pr, "read", side_effect=answers) as read:
                self.assertEqual(since, self.moved("own/shop", at + timedelta(hours=hours))["since"])
                if len(answers) > 1:
                    last = (at - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    self.assertIn(f"q=repo:own/shop is:issue created:{said(-30)}..{last}", read.call_args.args[0])
        with mock.patch.object(sync_pr, "read", side_effect=[rows, "none"]), self.assertRaises(sync_pr.Refusal):
            self.moved("own/shop", at - timedelta(days=2))

    def test_the_run_began_when_its_state_says_and_with_none_open_never(self):
        with tempfile.TemporaryDirectory() as held:
            root, state = Path(held), Path(held) / "artifacts" / "conduct" / RUN / "state.json"
            self.assertIsNone(read_pulls.begun(root))
            state.parent.mkdir(parents=True)
            (state.parent.parent / "open").write_text(RUN, encoding="utf-8")
            for text, at in (
                ("{}", None),
                ('{"started": 5}', None),
                ('{"started": "2026-01-01T05:00:00+05:00"}', datetime(2026, 1, 1, tzinfo=timezone.utc))
            ):
                state.write_text(text, encoding="utf-8")
                with self.subTest(text):
                    self.assertEqual(at, read_pulls.begun(root))

    def rows(self, *rows, issues=()):
        with mock.patch.object(sync_pr, "read_json", side_effect=[list(rows), issues]), mock.patch.object(
            read_pulls,
            "behind",
            return_value=4
        ), \
                mock.patch.object(read_pulls, "linked_pulls", return_value={}):
            return read_pulls.open_pulls(Path("harness"), Path("shop"), "own/shop")

    def pull(self, number, head="chore/harness-sync-abc1234", **fields):
        return {
            "number": number,
            "title": f"T{number}",
            "headRefName": head,
            "isCrossRepository": False,
            "body": self.FOOTER,
            "author": {"login": "app/github-actions"},
            **fields}

    def test_only_the_newest_sync_is_drawn(self):
        found = self.rows(
            self.pull(5),
            self.pull(9, "chore/harness-sync-def5678"),
            self.pull(7),
            self.pull(11, "fix/a"),
            self.pull(12, isCrossRepository=True),
            self.pull(13, body="no footer"))
        self.assertEqual(
            {
                "sync": {"number": 9, "commit": "def5678", "behind": 4},
                "bumps": [],
                "approved": [],
                "labels": {},
                "today": self.TODAY,
                "pulls": {}},
            found)

    def test_dependabots_are_told_by_their_author(self):
        found = self.rows(
            self.pull(5, "dependabot/a", author={"login": "app/dependabot"}),
            self.pull(6, "dependabot/b"))
        self.assertEqual(
            {
                "sync": None,
                "bumps": [{"number": 5, "title": "T5"}],
                "approved": [],
                "labels": {},
                "today": self.TODAY,
                "pulls": {}},
            found)

    def test_an_approved_pull_request_is_told_by_its_issues_label(self):
        issues = [{"number": 4, "labels": [{"name": "agent-merge-ok"}, {"name": "high"}]}, {"number": 5, "labels": []}]
        found = self.rows(issues=issues)
        self.assertEqual(([4], {4: ["agent-merge-ok", "high"], 5: []}), (found["approved"], found["labels"]))
        # One reading gives both, and one that may be cut gives neither.
        for issues in (
            [{"title": "no number"}],
            [{"number": 4}],
            5,
            [{"number": n, "labels": []} for n in range(1, 1001)]
        ):
            with self.subTest(str(issues)[:30]), self.assertRaises(sync_pr.Refusal):
                self.rows(issues=issues)

    def test_an_answer_out_of_shape_or_cut_is_refused(self):
        for rows in ([{"title": "no number"}], [self.pull(n) for n in range(1, 201)]):
            with self.subTest(len(rows)), self.assertRaises(sync_pr.Refusal):
                self.rows(*rows)

    @staticmethod
    def page(*changed, red=(), after=None):
        """An answer to `read_pulls.LINKED`: each changed one as (number, state, when, what it closes)."""
        return {"data": {"repository": {
            "open": {"nodes": [{
                "number": number,
                "commits": {"nodes": [{"commit": {"statusCheckRollup": state and {"state": state}}}]}}
                               for number, state in red]},
            "changed": {
                "pageInfo": {"hasNextPage": after is not None, "endCursor": after},
                "nodes": [
                    {
                        "number": number,
                        "title": f"T{number}",
                        "state": state,
                        "updatedAt": at,
                        "closingIssuesReferences": {"nodes": [
                           {"number": issue, "repository": {"nameWithOwner": home}} for home, issue in closes]}}
                    for number, state, at, closes in changed]}}}}

    def linked(self, known, *pages):
        with mock.patch.object(sync_pr, "read_json", side_effect=list(pages)) as read:
            found = read_pulls.linked_pulls("own/shop", known)
        self.assertEqual(len(pages), read.call_count)
        return found, [call.args[0] for call in read.call_args_list]

    def test_each_pull_request_has_its_state_and_the_issues_of_its_own_repository_it_closes(self):
        found, _ = self.linked(
            {},
            self.page(
                (5, "OPEN", "5", [("Own/Shop", 1), ("own/shed", 2)]),
                (4, "OPEN", "4", []),
                (6, "OPEN", "4", []),
                (7, "OPEN", "4", []),
                (8, "OPEN", "4", []),
                (3, "MERGED", "3", [("own/shop", 1), ("own/shop", 2)]),
                (2, "CLOSED", "2", []),
                red=((5, "FAILURE"), (4, "PENDING"), (6, "ERROR"), (7, None), (8, "SUCCESS"))))
        self.assertEqual(
            {
                5: ("red", [1]),
                4: ("checks", []),
                6: ("red", []),
                7: ("open", []),
                8: ("green", []),
                3: ("merged", [1, 2]),
                2: ("closed", [])},
            {number: (each["state"], each["issues"]) for number, each in found.items()})

    def test_all_pages_are_read_once_and_then_only_what_has_changed(self):
        known = {}
        _, (first, second) = self.linked(
            known,
            self.page((3, "OPEN", "2026-03", []), after="next"),
            self.page((3, "CLOSED", "2026-03", []), (1, "MERGED", "2026-01", [])))
        self.assertEqual((False, True), ("after=next" in first, "after=next" in second))
        # Pages moved while they were read, and the first telling of a pull request is the newer one.
        self.assertEqual({3: "open", 1: "merged"}, {number: each["state"] for number, each in known.items()})
        found, _ = self.linked(
            known,
            self.page((3, "MERGED", "2026-04", []), (1, "MERGED", "2026-01", []), after="older"))
        self.assertEqual({3: "merged", 1: "merged"}, {number: each["state"] for number, each in found.items()})

    def test_a_walk_that_broke_is_refused_and_leaves_what_was_known(self):
        known = {1: {"title": "T1", "state": "merged", "updated": "2026-01", "issues": []}}
        was = json.dumps(known)
        cut = self.page((9, "OPEN", "2026-09", []), after="next")
        for pages in (
            [{"data": {"repository": None}}],
            [{"errors": []}],
            [[]],
            [cut, {"data": None}],
            [cut, sync_pr.Refusal("HTTP 502")]
        ):
            with self.subTest(str(pages[-1])), self.assertRaises(sync_pr.Refusal):
                self.linked(known, *pages)
            self.assertEqual(was, json.dumps(known))

    def test_what_is_known_of_one_repository_is_kept_from_one_reading_to_the_next_apart_from_anothers(self):
        seen = []
        linked = mock.patch.object(
            read_pulls,
            "linked_pulls",
            side_effect=lambda slug, known: seen.append((slug, known)) or {})
        with mock.patch.object(sync_pr, "read_json", return_value=[]), linked:
            read = read_pulls.Pulls().read
            for name in ("shop", "shop", "shed"):
                read(Path("harness"), Path(name), f"own/{name}")
        self.assertIs(seen[0][1], seen[1][1])
        self.assertIsNot(seen[0][1], seen[2][1])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_how_far_a_repository_is_behind_counts_the_payloads_commits(self):
        with tempfile.TemporaryDirectory() as held:
            root = Path(held) / "both"
            git = lambda *args: subprocess.run(  # noqa: E731
                [
                    "git",
                    "-C",
                    str(root),
                    "-c",
                    "user.name=t",
                    "-c",
                    "user.email=t@example.test",
                    "-c",
                    "commit.gpgsign=false",
                    *args],
                check=True,
                capture_output=True,
                encoding="utf-8").stdout.strip()
            for folder in ("payload", ".harness"):
                (root / folder).mkdir(parents=True)
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "first")
            first = git("rev-parse", "HEAD")
            for name in ("payload/a", "payload/b", "other"):
                (root / name).write_text(name, encoding="utf-8")
                git("add", name)
                git("commit", "-q", "-m", name)
            self.assertIsNone(read_pulls.behind(root, root))
            (root / ".harness" / "manifest.json").write_text(
                json.dumps({"harness_commit": first, "files": {}}),
                encoding="utf-8")
            git("add", ".")
            git("commit", "-q", "-m", "manifest")
            git("update-ref", sync_pr.MAIN, "HEAD")
            self.assertEqual(2, read_pulls.behind(root, root))

    def test_a_reading_goes_on_behind_the_page_and_a_failed_one_keeps_the_last(self):
        answers, clock = [{"sync": None, "bumps": [1]}, sync_pr.Refusal("no network"), {"sync": None, "bumps": []}], [0.0]
        gate, asked = threading.Event(), []

        def read(*where):
            asked.append(where)
            gate.wait(10)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        pulls = read_pulls.Pulls(read)

        def settled():
            for thread in threading.enumerate():
                if thread.name.endswith("(_ask)"):
                    thread.join(10)
            found, why = pulls.of("harness", "shop", "own/shop")
            self.assertLess(abs(time.time() - datetime.fromisoformat(found["at"]).timestamp()), 60)
            return {key: value for key, value in found.items() if key != "at"}, why
        with mock.patch.object(time, "monotonic", lambda: clock[0]):
            # Asked again before GitHub has answered, it starts no second reading.
            self.assertEqual([({}, "")] * 2, [pulls.of("harness", "shop", "own/shop") for _ in range(2)])
            gate.set()
            first = {"sync": None, "bumps": [1]}
            self.assertEqual((first, ""), settled())
            self.assertEqual(1, len(asked))
            for expected in ((first, "no network"), ({"sync": None, "bumps": []}, "")):
                clock[0] += read_pulls.PULLS_EVERY
                pulls.of("harness", "shop", "own/shop")
                self.assertEqual(expected, settled())
        self.assertEqual([("harness", "shop", "own/shop")] * 3, asked)


class ServerCase(Case):
    def setUp(self):
        super().setUp()
        self.server = rv.serve(self.root, 0, self.projects)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port, self.key = self.server.server_address[1], self.server.key
        self.cookie = f"viewer-{self.port}={self.key}"

    def get(self, path, host=None, **headers):
        """What is answered to a browser that has the key, but for the `headers` given, None being none."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        sent = {
            "Host": host or f"127.0.0.1:{self.port}",
            "Cookie": self.cookie,
            **{name.replace("_", "-"): value for name, value in headers.items()}}
        connection.request("GET", path, headers={name: value for name, value in sent.items() if value is not None})
        answer = connection.getresponse()
        return answer, answer.read().decode()


class ServerTests(ServerCase):
    def test_a_port_already_taken_is_refused(self):
        with self.assertRaises(OSError):
            rv.serve(self.root, self.port, self.projects)

    def test_it_listens_on_this_machine_only(self):
        self.assertEqual("127.0.0.1", self.server.server_address[0])

    def test_a_page_served_under_another_name_is_refused(self):
        for path in ("/", "/api/runs", "/api/graph", "/api/search?q=a"):
            self.assertEqual(403, self.get(path, host=f"evil.example:{self.port}")[0].status)

    def test_the_page_runs_its_own_script_and_no_other(self):
        answer, text = self.get("/")
        policy = answer.headers["Content-Security-Policy"]
        nonce = policy.split("script-src 'nonce-")[1].split("'")[0]
        self.assertEqual((200, None), (answer.status, answer.headers["Access-Control-Allow-Origin"]))
        opened = re.findall(r"<(?:script|style|link rel=.stylesheet.)[^>]*>", text)
        self.assertEqual([], [tag for tag in opened if f' nonce="{nonce}"' not in tag])
        self.assertNotIn("NONCE", text)
        self.assertNotIn("unsafe", policy)

    def test_the_page_is_given_in_the_parts_it_names_and_no_other_file(self):
        named = re.findall(r'(?:href|src)="(/page/[^"]*)"', self.get("/")[1])
        self.assertEqual(list(rv.PARTS), named)
        self.assertEqual({file.name for file, _ in rv.PARTS.values()}, {each.name for each in (rv.HERE / "page").iterdir()})
        for path, (file, kind) in rv.PARTS.items():
            with self.subTest(path):
                answer, text = self.get(path)
                self.assertEqual((200, file.read_text(encoding="utf-8")), (answer.status, text))
                self.assertEqual(
                    (f"{kind}; charset=utf-8", "no-store", "nosniff"),
                    tuple(answer.headers[name] for name in ("Content-Type", "Cache-Control", "X-Content-Type-Options")))
                self.assertTrue(answer.headers["Content-Security-Policy"].startswith("default-src 'none'; "))
                self.assertLessEqual({f"/page/{name}.js" for name in IMPORT.findall(text)}, set(rv.PARTS))

    def test_the_files_of_several_pages_opened_at_once_wait_and_are_not_refused(self):
        with rv.Server(("127.0.0.1", 0), None) as server, contextlib.ExitStack() as asked:
            for _ in range(60):
                asked.enter_context(socket.create_connection(server.server_address, timeout=5))

    def test_no_part_joins_another_by_a_line_the_suites_cannot_read(self):
        for path, (file, kind) in rv.PARTS.items():
            if kind == "text/javascript":
                left = re.findall(r"^[ \t]*(?:import|export)\b.*", IMPORT.sub("", part(file.name)), re.M)
                with self.subTest(path):
                    self.assertLessEqual(len(left), 1)
                    self.assertTrue(all(line.startswith("export {") for line in left))

    def test_the_api_answers_in_json(self):
        answer, text = self.get("/api/runs")
        self.assertEqual((200, "shop"), (answer.status, json.loads(text)["nights"][0]["repo"]))
        answer, text = self.get("/api/graph")
        self.assertEqual((200, ["shop"]), (answer.status, [repo["name"] for repo in json.loads(text)["repos"]]))
        for query in ("", "?q=%22%27&since=x&kind=say+pr&repo=none"):
            answer, text = self.get(f"/api/search{query}")
            self.assertEqual(
                (200, [], None),
                (answer.status, *(json.loads(text)[name] for name in ("groups", "state"))))
        answer, text = self.get(f"/api/log?repo=shop&run={RUN}&group=A1")
        self.assertEqual((404, ["error"]), (answer.status, list(json.loads(text))))


class KeyTests(ServerCase):
    ROUTES = ("/", "/api/runs", "/api/graph", "/api/search?q=a", f"/api/log?repo=shop&run={RUN}&group=A1", "/none", *rv.PARTS)

    def setUp(self):
        super().setUp()
        # Whatever a request without the key set going would be seen here.
        self.worked = []
        for name in ("overview", "graph", "search", "log", "answer"):
            work = mock.patch.object(
                rv.Runs,
                name,
                lambda runs, *given, name=name, **how: self.worked.append(name) or {})
            work.start()
            self.addCleanup(work.stop)

    def refused(self, path, **headers):
        answer, text = self.get(path, **headers)
        self.assertEqual((403, None, []), (answer.status, answer.headers["Set-Cookie"], self.worked), path)
        self.assertNotIn(self.key, text)
        self.assertNotIn("const TOKEN", text)
        return text

    def test_no_route_answers_without_the_key(self):
        for path in self.ROUTES:
            for cookie in (
                None,
                "",
                f"viewer-{self.port}=",
                f"viewer-{self.port}={'x' * 43}",
                f"viewer-1={self.key}",
                f"other={self.key}",
                self.key,
                'a="b; {}[]=; =;'
            ):
                with self.subTest(path, cookie=cookie):
                    self.assertIn("--link", self.refused(path, Cookie=cookie))

    def test_every_route_answers_with_the_key_among_other_cookies(self):
        for path in self.ROUTES:
            for cookie in (self.cookie, f'a="b{{; viewer-{self.port}=old; {self.cookie}; c'):
                with self.subTest(path, cookie=cookie):
                    self.assertEqual(404 if path == "/none" else 200, self.get(path, Cookie=cookie)[0].status)
        self.assertEqual(["overview", "graph", "search", "log"], list(dict.fromkeys(self.worked)))

    def test_the_link_gives_the_key_to_the_browser_and_leads_to_the_page(self):
        path = rv.link(self.port, self.key).partition(str(self.port))[2]
        # A link opened from another site gives the cookie as well.
        answer, text = self.get(path, Cookie=None, Sec_Fetch_Site="cross-site")
        kept, *about = answer.headers["Set-Cookie"].split("; ")
        self.assertEqual((200, self.cookie), (answer.status, kept))
        self.assertEqual({"Path=/", f"Max-Age={rv.KEY_KEPT}", "HttpOnly", "SameSite=Strict"}, set(about))
        self.assertIn('content="0;url=/"', text)
        for secret in (self.key, "const TOKEN"):
            self.assertNotIn(secret, text)
        answer, text = self.get("/", Cookie=kept)
        self.assertRegex(text, r'const TOKEN = "[\w-]{43}";')
        self.assertTrue(answer.headers["Set-Cookie"].startswith(self.cookie))

    def test_a_wrong_key_in_the_link_and_a_right_one_elsewhere_open_nothing(self):
        for path in (
            "/?key=",
            "/?key=" + "x" * 43,
            "/?key=%D1%8F",
            f"/?key={self.key}x",
            f"/api/runs?key={self.key}",
            f"/none?key={self.key}"
        ):
            self.refused(path, Cookie=None)
        self.refused(f"/?key={self.key}", host=f"evil.example:{self.port}")

    def test_the_api_does_no_work_for_another_site(self):
        for path in self.ROUTES[1:5]:
            for site in ("cross-site", "same-site", "none", ""):
                with self.subTest(path, site=site):
                    self.refused(path, Sec_Fetch_Site=site)
            self.assertEqual(200, self.get(path, Sec_Fetch_Site="same-origin")[0].status)
            self.worked.clear()

    def test_the_key_outlives_the_server_and_one_that_is_no_key_is_made_again(self):
        path = self.root / "artifacts" / "viewer" / "key"
        self.assertEqual(self.key, path.read_text(encoding="utf-8"))
        self.assertEqual(self.key, rv.key_of(self.root))
        for spoiled in ("", self.key[:-1], "я" * 43, self.key + "\n"):
            path.write_bytes(spoiled.encode())
            made = rv.key_of(self.root)
            self.assertRegex(made, r"\A[\w-]{43}\Z")
            self.assertEqual((made, False), (path.read_text(encoding="utf-8"), made in (self.key, spoiled)))
        self.assertEqual(["key"], [each.name for each in path.parent.iterdir()])

    def test_the_link_is_printed_without_a_server(self):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            rv.main(["--root", str(self.root), "--port", "5999", "--link"])
        self.assertEqual(f"http://127.0.0.1:5999/?key={self.key}\n", said.getvalue())

    def test_no_server_starts_whose_key_cannot_be_kept(self):
        for more in ([], ["--link"]):
            with self.subTest(more), mock.patch.object(search_index, "own", side_effect=OSError("on purpose")), \
                    contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
                rv.main(["--root", str(self.root), "--port", "0", *more])
            self.assertIn("on purpose", said.getvalue())


class AnswerTests(ServerCase):
    """An answer the page sends, over a run with two questions, a merge to approve and an issue nobody asked about."""

    def setUp(self):
        super().setUp()
        self.run = self.root / "artifacts" / "conduct" / RUN
        self.asked = {
            "Q1": {
                "kind": "answer",
                "text": "Which one?",
                "repo": None,
                "issue": None,
                "answered": None,
                "added": "2026-01-01T00:00:00+00:00",
                "card": {"why": "it asks", "choices": [{"answer": "one", "then": "a night takes it"}]}},
            "Q2": {"kind": "merge", "text": "Merge?", "repo": "shop", "issue": 4, "pr": 5, "answered": None},
            "Q3": {
                "kind": "answer",
                "text": "And?",
                "repo": "shop",
                "issue": 3,
                "answered": "2026-01-02T00:00:00+00:00",
                "answer": "yes"}}
        self.put(self.run.parent / "open", RUN)
        self.put(self.run / "state.json", {"run": RUN, "repos": ["shop"]})
        self.put(self.run / "questions.json", self.asked)
        self.put(self.repo / ".harness" / "config.json", {"repo": "o/shop", "task_list": ".todo/shop.md"})
        rows = [
            "| 1 | A8 | 8 | Asks | bug | OWNER; which of the two | Opus | none |",
            "| 1 | A9 | 9 | By hand | bug, agent-skip | none | Opus | none |"]
        columns = HEADERS["Remaining"]
        parts = [f"## {name}\n\n" + ("\n".join(["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns), *rows])
                                    if name == "Remaining" else "none") + "\n" for name in SECTIONS]
        self.put(self.repo.parent / ".todo" / "shop.md", "\n".join([*dispatch_board.PREAMBLE, *parts]))
        self.token = re.search(r'const TOKEN = "([\w-]+)";', self.get("/")[1])[1]

    def post(self, to="Q1", text="Первый", until="", run=RUN, body=None, path="/api/answer", **headers):
        body = json.dumps({"run": run, "to": to, "text": text, "until": until}).encode() if body is None else body
        origin = f"http://127.0.0.1:{self.port}"
        sent = {
            "Origin": origin,
            "Content-Type": "application/json",
            "X-Viewer-Token": self.token,
            "Cookie": self.cookie,
            **{name.replace("_", "-"): value for name, value in headers.items()}}
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", path, body, {name: value for name, value in sent.items() if value is not None})
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())

    def inbox(self):
        return sorted(path.name for path in (self.run / "inbox").glob("*"))

    def replies(self):
        with mock.patch.object(conduct_board.conduct_watch, "alive", lambda pid, started: pid == 10):
            yours = json.loads(self.get("/api/runs")[1])["yours"]
        return {item["reply"]["to"]: item for item in (*yours["now"], *yours["dated"])}, yours["desk"]

    def refused(self, status, said, **sent):
        code, answer = self.post(**sent)
        self.assertEqual((status, []), (code, self.inbox()))
        self.assertIn(said, answer["error"])

    def test_an_answer_is_put_in_the_inbox_once_as_text(self):
        text = "Первый\nи <b>второй</b>; $(rm)"
        self.assertEqual((200, {"to": "Q1", "state": "sent"}), self.post(text=text))
        kept = json.loads((self.run / "inbox" / "Q1.json").read_text(encoding="utf-8"))
        self.assertEqual(("Первый и <b>второй</b>; $(rm)", ""), (kept["text"], kept["until"]))
        self.assertEqual(self.asked, json.loads((self.run / "questions.json").read_text(encoding="utf-8")))
        code, again = self.post(text="Второй")
        self.assertEqual((409, "ответ на это уже отправлен и ждёт оркестратора"), (code, again["error"]))
        self.assertEqual(kept, json.loads((self.run / "inbox" / "Q1.json").read_text(encoding="utf-8")))
        self.assertEqual("sent", self.replies()[0]["Q1"]["reply"]["state"])

    def test_two_answers_at_once_are_one(self):
        with ThreadPoolExecutor(4) as pool:
            codes = list(pool.map(lambda n: self.post(text=f"answer {n}")[0], range(4)))
        self.assertEqual([200, 409, 409, 409], sorted(codes))

    def test_a_request_that_is_not_the_pages_own_writes_nothing(self):
        for name, status, headers in (
            ("a foreign origin", 403, {"Origin": "http://evil.example"}),
            ("no origin", 403, {"Origin": None}),
            ("the origin null", 403, {"Origin": "null"}),
            ("another port", 403, {"Origin": "http://127.0.0.1:1"}),
            ("a rebound host", 403, {"Host": f"evil.example:{self.port}", "Origin": f"http://evil.example:{self.port}"}),
            ("no key", 403, {"Cookie": None}),
            ("another key", 403, {"Cookie": f"viewer-{self.port}={'x' * 43}"}),
            ("no token", 403, {"X_Viewer_Token": None}),
            ("another token", 403, {"X_Viewer_Token": "x" * 43}),
            ("a form", 415, {"Content_Type": "application/x-www-form-urlencoded"}),
            ("plain text", 415, {"Content_Type": "text/plain"})
        ):
            with self.subTest(name):
                self.assertEqual((status, []), (self.post(**headers)[0], self.inbox()))
        self.assertEqual((404, []), (self.post(path="/api/runs")[0], self.inbox()))
        self.assertEqual((403, []), (self.post(path="/api/runs", Cookie=None)[0], self.inbox()))

    def test_an_answer_too_long_empty_or_out_of_shape_writes_nothing(self):
        self.refused(400, "длиннее 500", text="я" * 501)
        self.refused(413, "слишком длинный", text="я" * 200_000)
        self.refused(400, "пуст", text=" \n ")
        for body in (b"{", b"[]", b'{"to": "Q1"}', b"\xff"):
            self.refused(400, "не той формы", body=body)
        for until in ("2020-01-01", date.today().isoformat(), "tomorrow", "20990101"):
            self.refused(400, "не наступил", until=until)
        self.assertEqual(200, self.post(text="я" * 500)[0])

    def test_no_approval_and_no_work_of_the_owners_own_is_answered(self):
        self.refused(409, "одобрение даётся только в запросе Claude Code", to="Q2", text="yes")
        self.refused(409, "на это здесь не отвечают", to="shop#9")
        found = self.replies()[0]
        self.assertEqual(
            ["", "approve", "", "hand"],
            [found[to]["reply"]["closed"] for to in ("Q1", "Q2", "shop#8", "shop#9")])

    def test_what_was_answered_or_waits_no_more_is_refused_with_words(self):
        self.refused(409, "уже ответили", to="Q3")
        self.refused(409, "больше не ждёт", to="Q9")
        for to in ("../../x", "shop#77", "", "Q1.json"):
            self.refused(409, "больше не ждёт", to=to)
        self.refused(409, "уже закрыт", run="20250101-010101")
        (self.run.parent / "open").unlink()
        self.refused(409, "уже закрыт")
        self.assertEqual(
            ("run", None),
            (json.loads(self.get("/api/runs")[1])["yours"]["now"][0]["reply"]["closed"], self.replies()[1]))

    def test_an_issue_with_no_question_is_answered_by_its_number(self):
        self.assertEqual(200, self.post(to="shop#8")[0])
        self.assertEqual(["shop#8.json"], self.inbox())
        # Asked meanwhile, the question has the answer already sent, and takes no second one.
        self.put(self.run / "questions.json", {**self.asked, "Q4": {**self.asked["Q1"], "repo": "shop", "issue": 8}})
        found = self.replies()[0]["Q4"]["reply"]
        self.assertEqual(("sent", "Первый", "shop#8"), (found["state"], found["text"], found["issue"]))
        self.assertEqual(409, self.post(to="Q4")[0])

    def test_the_card_says_why_it_is_asked_and_whether_a_conductor_is_there(self):
        found, desk = self.replies()
        self.assertEqual(self.asked["Q1"]["card"], found["Q1"]["reply"]["card"])
        self.assertEqual((RUN, 500, False, {"Q3": "elsewhere", "shop#3": "elsewhere"}), tuple(desk.values()))
        self.put(self.run / "lock.json", {"pid": 10, "started": 1.0})
        self.assertTrue(self.replies()[1]["conductor"])

    def test_a_refused_answer_is_sent_again_and_a_recorded_one_is_told(self):
        self.post()
        path = self.run / "inbox" / "Q1.json"
        self.put(path, {**json.loads(path.read_text(encoding="utf-8")), "refused": "неясно"})
        found = self.replies()[0]["Q1"]["reply"]
        self.assertEqual(("refused", "неясно", "Первый"), (found["state"], found["refused"], found["text"]))
        self.assertEqual(200, self.post(text="Второй")[0])
        self.assertEqual("sent", self.replies()[0]["Q1"]["reply"]["state"])
        self.put(
            self.run / "questions.json",
            {
                **self.asked,
                "Q1": {**self.asked["Q1"], "answered": conduct_board.stamp(), "answer": "x", "by": "viewer"}})
        found, desk = self.replies()
        self.assertEqual((False, "viewer"), ("Q1" in found, desk["given"]["Q1"]))

    def test_a_question_put_off_stands_among_the_days_to_come(self):
        ahead = (date.today() + timedelta(days=3)).isoformat()
        self.put(self.run / "questions.json", {**self.asked, "Q1": {**self.asked["Q1"], "until": ahead}})
        yours = json.loads(self.get("/api/runs")[1])["yours"]
        self.assertEqual(
            ([ahead], False),
            ([item["day"] for item in yours["dated"]], "Q1" in [item["question"] for item in yours["now"]]))
        self.assertEqual(200, self.post()[0])

    def test_a_question_put_off_here_and_answered_elsewhere_is_given_as_elsewhere(self):
        self.post(text="", until=(date.today() + timedelta(days=3)).isoformat())
        # Later than the answer sent, which a stamp of the same millisecond is not.
        recorded = (conduct_board.now() + timedelta(seconds=1)).isoformat(timespec="milliseconds")
        off = {**self.asked["Q1"], "until": "2099-01-01", "put_off": [{"at": recorded}]}
        self.put(self.run / "questions.json", {**self.asked, "Q1": off})
        self.assertEqual("viewer", self.replies()[1]["given"]["Q1"])
        self.put(
            self.run / "questions.json",
            {**self.asked, "Q1": {**off, "answered": conduct_board.stamp(), "answer": "x"}})
        self.assertEqual("elsewhere", self.replies()[1]["given"]["Q1"])


def scripts(page):
    return "".join(re.findall(r'<script nonce="NONCE">(.*?)</script>', page, re.S))


def rules(page):
    """The page's style sheet as [selector, declarations], a rule inside an at-rule like any other, without comments and the
    strings it writes on the page."""
    sheet = re.search(r"<style[^>]*>(.*?)</style>", page, re.S)[1]
    sheet = re.sub(
        r"/\*.*?\*/",
        "",
        re.sub(r'(=?)"[^"]*"', lambda each: each[0] if each[1] else '""', sheet),
        flags=re.S)
    return [[
        selector.strip(),
        [[part.strip() for part in each.split(":", 1)] for each in body.split(";") if each.strip()]]
            for selector, body in re.findall(r"([^{};]*)\{([^{}]*)\}", sheet)]


SKINS = ("graphite", "midnight", "paper", "contrast")
SKIN = re.compile(r'\[data-skin="(\w+)"\]')
# Where a token may be declared: a skin's block, and the density's.
OWNERS = (
    ":root",
    ":root, [data-skin]",
    ':root[data-density="tight"]',
    *(f'[data-skin="{skin}"]' for skin in SKINS[1:]))


def tokens(page, skin="graphite"):
    """What each token is under `skin`, in the density a new page has."""
    worn = (":root", ":root, [data-skin]", f'[data-skin="{skin}"]')
    return {name: value for selector, body in rules(page) if selector in worn for name, value in body if name.startswith("--")}


def colours(page, skin="graphite"):
    """The tokens of `skin` that are a colour, or another token that is one: [light, dark] by the name."""
    held, found = tokens(page, skin), {}
    for name, value in held.items():
        while alias := re.fullmatch(r"var\((--[\w-]+)\)", value):
            value = held[alias[1]]
        if both := re.fullmatch(r"light-dark\((#\w+), (#\w+)\)", value):
            found[name[2:]] = list(both.groups())
    return found


# The words a declaration that can hold a colour has besides; any other may be the name of one.
PLAIN = {
    "none",
    "solid",
    "dashed",
    "inset",
    "transparent",
    "currentColor",
    "inherit",
    "collapse",
    "repeating-linear-gradient",
    "underline",
    "line-through"}


def own_looks(page):
    """Each declaration outside the blocks of tokens with a colour, a radius or a duration of its own, or a token nothing declares."""
    held, found = tokens(page), []
    for selector, body in rules(page):
        for name, value in body:
            bare = re.sub(r"var\(--[\w-]+\)", "", value)
            words = re.findall(r"(?<![\w.-])[A-Za-z][\w-]*", bare)
            wrong = [each for each in re.findall(r"var\((--[\w-]+)", value) if each not in held and each != "--side"]
            if selector not in OWNERS:
                wrong += re.findall(
                    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|(?:ok)?(?:lab|lch)|color|color-mix|light-dark)\(",
                    bare)
                wrong += re.findall(r"(?<![\w-])[\d.]+m?s\b", bare)
                if name.startswith("--"):
                    wrong.append(name)
                if re.search(r"color|background|border|outline|shadow|fill|stroke|decoration", name) and name != "color-scheme" and not re.search(
                    "radius|stroke-line",
                    name
                ):
                    wrong += set(words) - PLAIN
                if "radius" in name:
                    wrong += [each for each in value.split() if each != "0" and not re.fullmatch(
                        r"var\(--round(-\w+)?\)",
                        each)]
            if wrong:
                found.append((selector, name, value))
    return found


def times(rows, parts):
    return [sum(a * b for a, b in zip(row, parts)) for row in rows]


def light(ink):
    ink = ink[1:] if len(ink) == 7 else "".join(2 * each for each in ink[1:])
    parts = [int(ink[n:n + 2], 16) / 255 for n in (0, 2, 4)]
    return [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]


def contrast(one, other):
    low, high = sorted(times([[0.2126, 0.7152, 0.0722]], light(ink))[0] for ink in (one, other))
    return (high + 0.05) / (low + 0.05)


class PageTests(unittest.TestCase):
    def test_no_rule_holds_a_colour_a_radius_or_a_duration_of_its_own(self):
        page = whole()
        self.assertGreater(len(rules(page)), 200)
        self.assertEqual([], own_looks(page))
        # Each of these is seen, in a rule by itself and inside an at-rule.
        for bad in (
            "color: #fff",
            "background: rgb(1 2 3)",
            "border: 1px solid red",
            "border-left-color: tomato",
            "color: light-dark(#fff, #000)",
            "box-shadow: 0 1px 2px black",
            "background: color-mix(in srgb, var(--line) 45%, transparent)",
            "border-radius: 4px",
            "border-radius: var(--round) 3px 0 0",
            "border-top-left-radius: 50%",
            "transition: opacity 150ms",
            "animation: turn .2s",
            "color: var(--nothing)",
            "--mine: 4px",
            "text-decoration: underline wavy red"
        ):
            for rule in (f"#a {{ {bad}; }}", f"@media (max-width: 9px) {{ b {{ margin: 0; }} #a {{ {bad} }} }}"):
                with self.subTest(rule):
                    self.assertEqual(
                        ["#a"],
                        [selector for selector, *_ in own_looks(page.replace("</style>", f"{rule}</style>"))])
        for good in (
            "border-radius: 0 var(--round-l)",
            "color: inherit",
            "transition: opacity var(--quick)",
            "border: 0"
        ):
            self.assertEqual([], own_looks(page.replace("</style>", f"#a {{ {good} }}</style>")), good)

    def test_the_graph_draws_in_the_tokens_alone(self):
        page = whole()
        script = scripts(page)

        def drawn(text):
            """What each assignment begins with, one that another goes on into left out for that other."""
            return re.findall(
                r"\b(?:fillStyle|strokeStyle|shadowColor)\s*=\s*+(?!g\.(?:fill|stroke)Style\s*=)(?=(.{4}))",
                text)

        self.assertGreater(len(drawn(script)), 15)
        self.assertEqual({"ink("}, set(drawn(script)))
        self.assertEqual(['"tom'], drawn('g.strokeStyle = g.fillStyle = "tomato";'))
        self.assertEqual([], re.findall(r"""["'`](?:#(?:[0-9a-fA-F]{3,4}){1,2}|rgba?\(.*?|hsla?\(.*?)["'`]""", script))
        read = re.search(r"function ink\(name\).*?\[(\"bg\".*?)\]", script, re.S)[1]
        self.assertLessEqual(set(json.loads(f"[{read}]")), set(colours(page)))

    def test_text_edges_and_signs_stand_out_on_every_surface_in_every_skin_and_both_themes(self):
        page = whole()
        surfaces, states = ("bg", "card", "over", "pick", "panel", "tile"), (
            "run",
            "ok",
            "bad",
            "wait",
            "own",
            "rest",
            "track")
        # A state is text on each of them: a chip under the pointer and the row of the chosen task are of the ground of what is picked.
        least = {
            4.5: [(ink, ground) for ink in ("text", "dim", "low", "medium", "high", "critical", *states) for ground in surfaces]
            + [("text", "hit")] + [("accent", ground) for ground in ("bg", "card", "over", "panel", "tile")],
            3: [(ink, ground) for ink in ("edge", "focus", "accent") for ground in surfaces]}
        for skin in SKINS:
            inks = colours(page, skin)
            for theme in (0, 1):
                for bound, pairs in least.items():
                    # Контраст is the skin for a reader who needs more of a text.
                    bound = 7 if skin == "contrast" and bound == 4.5 else bound
                    for ink, ground in pairs:
                        with self.subTest(skin=skin, ink=ink, ground=ground, theme=("light", "dark")[theme]):
                            self.assertGreaterEqual(contrast(inks[ink][theme], inks[ground][theme]), bound)
                # What is written on the accent, or on its state's colour in an open chip, is of the page's ground.
                for ink in ("accent", "run", "ok", "bad", "wait", "own"):
                    with self.subTest(skin=skin, on=ink, theme=("light", "dark")[theme]):
                        self.assertGreaterEqual(
                            contrast(inks["bg"][theme], inks[ink][theme]),
                            7 if skin == "contrast" else 4.5)

    def test_a_card_is_a_step_from_its_panel_and_the_panel_from_the_page(self):
        page = whole()
        for skin, theme in itertools.product(SKINS, (0, 1)):
            inks = colours(page, skin)
            with self.subTest(skin=skin, theme=("light", "dark")[theme]):
                self.assertGreaterEqual(contrast(inks["tile"][theme], inks["panel"][theme]), 1.15)
                # Контраст has an edge there, and black has nothing under it.
                if (skin, theme) != ("contrast", 1):
                    self.assertGreaterEqual(contrast(inks["panel"][theme], inks["bg"][theme]), 1.05)
                # In the light the card is the lightest, and in the dark each is lighter than the one under it.
                shades = [times([[0.2126, 0.7152, 0.0722]], light(inks[name][theme]))[0] for name in (
                    "panel",
                    "bg",
                    "tile")]
                self.assertGreater(shades[2], shades[0])
                self.assertGreaterEqual(shades[2], shades[1])
                self.assertEqual(bool(theme) and skin != "contrast", shades[0] > shades[1])

    def test_a_skin_is_a_block_of_tokens_and_nothing_else(self):
        page = whole()
        named = [(selector, body) for selector, body in rules(page) if SKIN.search(selector)]
        self.assertEqual([f'[data-skin="{skin}"]' for skin in SKINS[1:]], [selector for selector, _ in named])
        first = tokens(page)
        for selector, body in named:
            with self.subTest(selector):
                self.assertEqual([], [name for name, _ in body if name not in first])
                # The spaces are the density's, and the sizes and the times are the page's.
                self.assertEqual([], [name for name, _ in body if re.match(r"--(s\d|step|type|quick|slow)", name)])
        # The head, the menu and the sheet name the same ones, and the menu shows each beside its name.
        self.assertEqual(SKINS, tuple(json.loads(re.search(r'skin: (\[.*?\])', page)[1])))
        menu = re.search(r'<div id="theme".*?</header>', page, re.S)[0]
        self.assertEqual([*SKINS], re.findall(r'name="skin" value="(\w+)"', menu))
        self.assertEqual([*SKINS], re.findall(r'class="swatch" data-skin="(\w+)"', menu))

    def test_the_density_changes_the_step_of_the_spaces_alone(self):
        page = whole()
        self.assertEqual(
            [[':root[data-density="tight"]', [["--step", "3px"]]]],
            [each for each in rules(page) if "density" in each[0]])
        self.assertEqual("4px", tokens(page)["--step"])
        self.assertEqual(
            {"--s1", "--s2", "--s3", "--s4"},
            {name for name, value in tokens(page).items() if "--step" in value})

    def test_nothing_moves_for_a_reader_who_asked_for_no_movement(self):
        page = whole()
        sheet = re.sub(r"/\*.*?\*/", "", re.search(r"<style[^>]*>(.*?)</style>", page, re.S)[1], flags=re.S)
        moving = r"(?<![\w-])(?:animation|transition)[\w-]*\s*:|scroll-behavior"
        begin = sheet.index("@media (prefers-reduced-motion: no-preference) {")
        end, depth = sheet.index("{", begin) + 1, 1
        while depth:
            depth += {"{": 1, "}": -1}.get(sheet[end], 0)
            end += 1
        self.assertEqual([], re.findall(moving, sheet[:begin] + sheet[end:]))
        self.assertGreaterEqual(len(re.findall(moving, sheet[begin:end])), 2)
        # The script moves nothing by itself, and both times are short.
        self.assertNotRegex(scripts(page), r'\.animate\(|behavior: ?"smooth"')
        self.assertEqual(["150ms", "200ms"], [tokens(page)[name] for name in ("--quick", "--slow")])

    def test_every_sign_of_a_state_has_an_icon_drawn_in_the_page(self):
        page = whole()
        drawn = set(re.findall(r'"(.)": "M', re.search(r"const ICONS = \{(.*?)\};", page, re.S)[1]))
        # A table has a sign first, whatever it is a table of.
        signs = set(re.findall(r': \["([^"\w\s])", "', page))
        self.assertGreater(len(signs), 12)
        # A task nobody has given a severity has a dash for it, which is text.
        self.assertEqual({"—"}, signs - drawn)

    def test_log_text_never_becomes_markup(self):
        page = whole()
        for way in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(way, page)

    def test_every_dispatch_status_the_runs_hold_has_a_word(self):
        from dispatch_run import ACTIVE, CLOSED, HANDED
        page = whole()
        for status in {*ACTIVE, *CLOSED, *HANDED, "verified", "merged-claimed"}:
            self.assertRegex(page, rf'(\b{status}|"{status}"): \[', status)

    def test_every_state_of_a_task_has_a_mark_and_a_word_of_its_own(self):
        page = whole()
        table = re.search(r"const TASKS = \{(.*?)\};", page, re.S)[1]
        found = re.findall(r'(\w+): \["(.)", "(\w+)", "([^"]+)", "([^"]+)", "[^"]+"\]', table)
        waits = {*task_graph.WAITING.values(), "tasks"}
        self.assertEqual(
            {*task_graph.STATES.values(), "work", "error"} - {"waits"} | waits,
            {each[0] for each in found})
        for at in (1, 3, 4):
            self.assertEqual(len(found), len({each[at] for each in found}))
        # The page has these names here and nowhere else.
        rest = page.replace(table, "").lower()
        self.assertEqual(
            [],
            [name for each in found for name in each[3:] if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", rest)])
        # The server's YOURS and AT_CONDUCTOR are among these names, in the same words.
        self.assertLessEqual({task_graph.YOURS, task_graph.AT_CONDUCTOR}, {each[3] for each in found})
        self.assertRegex("она готова.", r"(?<!\w)готова(?!\w)")
        # What waits is told apart by its sign. It has the colour of the paused, and amber where somebody has to end the wait.
        hand, inks = {"conductor", "main"}, {each[0]: each[2] for each in found}
        self.assertEqual({"wait"}, {inks[state] for state in hand})
        self.assertEqual({"rest"}, {inks[state] for state in waits - hand | {"paused"}})
        others = [ink for state, ink in inks.items() if state not in waits | {"paused"}]
        self.assertEqual(len(others), len({*others} - {"wait", "rest"}))

    def test_the_colours_of_the_states_read_as_text_and_are_told_apart_by_a_colour_blind_reader(self):
        page = whole()
        table = re.search(r"const TASKS = \{(.*?)\};", page, re.S)[1]
        states = dict(re.findall(r'(\w+): \[".", "(\w+)"', table))

        # Machado's matrices for full protanopia and deuteranopia, and the distance in OKLab.
        sights = {
            "full": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "protan": [
                [0.152286, 1.052583, -0.204868],
                [0.114503, 0.786281, 0.099216],
                [-0.003882, -0.048116, 1.051998]],
            "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]]}

        def lab(ink, sight):
            seen = [min(1, max(0, part)) for part in times(sights[sight], light(ink))]
            cones = [part ** (1 / 3) for part in times(
                [
                    [0.4122214708, 0.5363325363, 0.0514459429],
                    [0.2119034982, 0.6806995451, 0.1073969566],
                    [0.0883024619, 0.2817188376, 0.6299787005]],
                seen)]
            return times(
                [
                    [0.2104542553, 0.793617785, -0.0040720468],
                    [1.9779984951, -2.428592205, 0.4505937099],
                    [0.0259040371, 0.7827717662, -0.808675766]],
                cones)
        self.assertEqual(13, len(states))
        for skin, theme in itertools.product(SKINS, (0, 1)):
            inks = colours(page, skin)
            for state, ink in states.items():
                for ground in ("bg", "card"):
                    self.assertGreaterEqual(
                        contrast(inks[ink][theme], inks[ground][theme]),
                        4.5,
                        (state, ground, skin, theme))
            # A chip is of the card's ground with an edge of its own, and pressed it is dim with the page's ground for ink.
            for ground in ("bg", "card"):
                self.assertGreaterEqual(contrast(inks["edge"][theme], inks[ground][theme]), 3, (ground, skin, theme))
                self.assertGreaterEqual(contrast(inks["dim"][theme], inks[ground][theme]), 4.5, (ground, skin, theme))
            # What recedes is hollow besides, so it is not among those only a colour would part, and the two in amber have one colour.
            loud = [state for state, ink in states.items() if ink not in ("rest", "track") and state != "main"]
            self.assertEqual(["work", "owner", "error", "conductor", "ready"], sorted(loud, key=[*states].index))
            for sight in sights:
                for n, one in enumerate(loud):
                    for other in loud[:n]:
                        far = 100 * sum((a - b) ** 2 for a, b in zip(*(lab(inks[states[each]][theme], sight) for each in (
                            one,
                            other)))) ** 0.5
                        self.assertGreaterEqual(far, 15 if sight == "full" else 8, (one, other, sight, skin, theme))
            # A severity reads as text, filled or not, and has the colour of no state.
            for grade in task_graph.SEVERITIES:
                self.assertNotIn(grade, states.values())
                for ground in ("bg", "card"):
                    self.assertGreaterEqual(
                        contrast(inks[grade][theme], inks[ground][theme]),
                        4.5,
                        (grade, ground, skin, theme))
                for state, ink in states.items():
                    far = 100 * sum((a - b) ** 2 for a, b in zip(
                        lab(inks[grade][theme], "full"),
                        lab(inks[ink][theme], "full"))) ** 0.5
                    self.assertGreaterEqual(far, 6, (grade, state, skin, theme))


# The least of a document the page's script needs: it writes an element as its tag, its link and what it holds.
DOCUMENT = r"""
class Node {
  constructor(tag) { this.tag = tag; this.kids = []; this.dataset = {}; this.style = {}; }
  append(...kids) { this.kids.push(...kids); }
  prepend(...kids) { this.kids.unshift(...kids); }
  replaceChildren(...kids) { this.kids = kids; }
  querySelectorAll() { return this.kids; }
  checkVisibility() { return !this.hidden; }
  get childNodes() { return this.kids.map(kid => typeof kid === "string" ? { nodeType: 3, data: kid } : kid); }
  get firstChild() { return this.kids[0] ??= new Node("span"); }
  get lastChild() { return this.kids.at(-1); }
  get selectedOptions() { return []; }
  get tagName() { return this.tag.toUpperCase(); }
  setAttribute(name, value) { (this.attrs ??= {})[name] = value; }
  addEventListener(name, act, capture) { if (capture) this[`on${name}`] = act; }
  set textContent(text) { this.kids = [text]; }
  get textContent() { return this.kids.map(k => k.textContent ?? k).join(""); }
  toString() { return `<${this.tag}${this.href ? ` ${this.href}` : ""}>${this.kids.join("")}</${this.tag}>`; }
}
const given = JSON.parse(require("fs").readFileSync(0, "utf8"));
const held = {}, setTimeout = () => {}, kept = { side: given.side, ...given.flat && { flat: "1" } };
let innerWidth = 1000, innerHeight = 900;
let fetch = () => { throw new Error("no server"); };
const localStorage = { getItem: key => kept[key] ?? null, setItem: (key, value) => { kept[key] = String(value); },
  removeItem: key => { delete kept[key]; } };
const style = { setProperty: (name, value) => { style[name] = value; }, removeProperty: name => { delete style[name]; } };
// An icon reads as the character it is drawn for.
class Sign extends Node { toString() { return this.textContent; } }
class Path2D {}
globalThis.getComputedStyle = node => ({ color: node.style?.color, getPropertyValue: () => "" });
const document = { documentElement: { dataset: {} }, createElement: tag => new Node(tag), createElementNS: (_, tag) => new Sign(tag), getElementById: id => held[id] ??= new Node(id),
  createDocumentFragment: () => new Node("part"), querySelectorAll: () => [], querySelector: tag => document.getElementById(tag),
  body: { style }, hasFocus: () => true };
const location = { hash: "", pathname: "/" }, history = { replaceState: () => {}, pushState: () => {} }, addEventListener = () => {};
const matchMedia = () => ({ addEventListener }), clearTimeout = () => {}, requestAnimationFrame = () => {};
document.getElementById("graph").hidden = document.getElementById("lookup").hidden = true;
// The list is as wide as it was last set, within the bounds its window gives it.
Object.defineProperty(document.getElementById("list"), "offsetWidth",
  { get: () => Math.min(Math.max(parseFloat(style["--side"] ?? 560), 240), 680) });
"""
DRIVER = r"""
process.stdout.write(JSON.stringify(given.map(e => {
  const row = entryRow({ title: "", ...e });
  return { body: row.kids[1].toString(), search: drawnRows.get(row).text };
})));
"""
LIST_DRIVER = r"""
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => process.stdout.write(JSON.stringify({ open: $("runs").textContent, past: $("past").textContent,
  count: $("pastcount").textContent, hidden: !!$("archive").hidden, net: broken[SERVER] ?? "" })));
"""
ONCE_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))];
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => {
  const lines = $("runs").kids.filter(kid => kid.tag === "p"), fold = all($("runs"), node => node.tag === "details" && node.kids[0].dataset.key.startsWith("steps/"))[0];
  process.stdout.write(JSON.stringify({ net: broken[SERVER] ?? "", open: $("runs").textContent.replace(fold?.textContent ?? "", ""), folded: fold?.textContent ?? "",
    cards: all($("runs"), node => node.className === "repo").map(box => box.kids[0].textContent), since: all($("runs"), node => node.className === "repo").map(box => box.kids[0].kids[0].kids.at(-1).title), lines: lines.map(p => p.textContent),
    queue: lines.map(p => [p.textContent, p.kids.filter(kid => kid.tag).map(kid => kid.title)]), titles: all($("runs"), node => node.tag === "b" && node.title).map(b => b.title) }));
});
"""
SIGN_DRIVER = r"""
(async () => {
  const seen = [];
  for (const all of given) {
    fetch = async () => { if (!all) throw new Error("silent"); return { ok: true, json: async () => all }; }; await runs();
    if (!unfolded.has("sources")) $("data").onclick();
    seen.push([!!$("data").hidden, $("data").textContent, $("data").className, $("sources").kids.map(li => [li.kids[0].className, li.textContent])]);
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""
LEFT_DRIVER = r"""
(async () => {
  const seen = [], note = () => seen.push([place(), $("data").textContent, $("sources").kids.map(li => li.textContent)]); let fail = null;
  $("list").scrollTop = 0; unfolded.add("sources");
  fetch = path => path === "/api/graph" ? new Promise((_, no) => { fail = () => no(new Error("silent")); }) : Promise.resolve({ ok: true, json: async () => given });
  await runs(); note(); const pause = () => new Promise(done => setImmediate(done));
  turnTo("graph"); fail(); await pause(); note(); turnTo("log"); note();
  // An answer that was on its way as the graph was left says nothing of it either.
  turnTo("graph"); turnTo("log"); fail(); await pause(); note();
  process.stdout.write(JSON.stringify(seen));
})();
"""
STAND_DRIVER = r"""
globalThis.Option = class extends Node { constructor(text) { super("option"); this.kids = [text]; } };
$("kind").value = $("search").value = "";
fetch = async path => ({ ok: true, json: async () => path.startsWith("/api/runs") ? given
  : { reset: true, next: 1, session: "s", agents: [], agent: "", entries: [{ kind: "say", title: "", text: "line" }] } });
(async () => {
  await runs(); await new Promise(done => setImmediate(done));
  process.stdout.write(JSON.stringify({ key: standing?.key ?? null, whose: $("agent").kids[0]?.textContent ?? null, chosen, log: $("log").textContent }));
})();
"""
RED_DRIVER = r"""
(async () => {
  const seen = [];
  for (const all of given) {
    fetch = async () => ({ ok: true, json: async () => all }); await runs();
    seen.push([$("red").hidden, $("red").kids.map(line => line.textContent), $("red").kids.map(line => line.kids.find(kid => kid.href)?.href ?? null)]);
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""
PARTS_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))], cls = name => node => node.className?.split(" ").includes(name);
fetch = async () => ({ ok: true, json: async () => given });
(async () => {
  const seen = {}, own = node => all(node, cls("chip")).map(b => [b.textContent, b.className, b.kids[0].className]);
  const under = () => all($("runs"), cls("reasons"))[0], look = () => all(under(), cls("parts")).map(ul => ul.hidden ? null : ul.toString());
  const head = name => all($("runs"), cls("num")).find(n => n.dataset.key?.endsWith(`/${name}`)), folds = () => all($("runs"), node => node.dataset?.key?.startsWith("sum/")).map(b => b.attrs["aria-expanded"]);
  const press = text => all($("runs"), cls("chip")).find(b => b.textContent.includes(text)).onclick();
  await runs();
  const [run] = all($("runs"), cls("total"));
  Object.assign(seen, { closed: [own(run).length, folds()], order: run.kids.map(kid => kid.className || kid.tag) });
  if (head("ready")) { head("ready").onclick(); seen.able = all($("runs"), cls("parts"))[0].toString(); head("ready").onclick(); }
  if (head("done").onclick) { head("done").onclick(); seen.finished = all($("runs"), cls("parts")).filter(box => !box.hidden).map(box => box.textContent); head("done").onclick(); }
  head("standing").onclick();
  Object.assign(seen, { opened: folds(), inside: under().kids.map(kid => kid.className), chips: own(run), numbers: all(run, cls("num")).map(n => [n.tag, n.className, n.textContent]),
    pieces: all(run, cls("shares")).flatMap(bar => bar.kids.map(p => [p.title, p.style.flexGrow])), aside: all(run, cls("aside")).map(line => line.textContent),
    abouts: all(run, cls("num")).map(n => n.title), lacks: all(run, cls("lack")).map(line => line.textContent), first: look() });
  press("Ждут задач"); seen.pressed = look(); drawn = ""; await runs(); seen.again = look(); press("Ждут задач"); seen.shut = look();
  if (own($("runs")).some(([text]) => text.includes("На паузе"))) { press("На паузе"); seen.paused = look().at(-1); press("На паузе"); }
  seen.table = { ...Object.fromEntries(Object.keys(TASKS).map(state => [state, state])), ...PARTS };
  process.stdout.write(JSON.stringify(seen));
})();
"""
JOBS_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))], text = node => node.textContent;
const seen = given.lists.map(({ ids, presses = [] }) => { const box = taskList("k", ids, given.tasks), [tally, ...rest] = box.kids, rows = rest.find(kid => kid.tag === "ul"), more = rest.at(-1);
  const look = () => ({ tally: text(tally), pressed: tally.kids.filter(b => b.attrs?.["aria-pressed"] === "true").map(text), more: more.hidden ? null : text(more),
    rows: rows.kids.map(li => li.className === "cause" ? text(li) : [text(li.kids[0]), text(li.kids[1]), text(li.kids[2]), text(li.kids[3]), ...li.kids.slice(4).filter(kid => !kid.hidden).map(text)]) });
  const states = [look()];
  for (const press of presses) { all(box, node => node.tag === "button" && (text(node) === press || text(node).startsWith(`${press} `)))[0].onclick(); states.push(look()); }
  // Drawn again, as each answer draws it, it is as it was left.
  const kept = JSON.stringify(taskList("k", ids, given.tasks).kids.map(String)) === JSON.stringify(box.kids.map(String));
  unfolded.clear(); return { states, kept, shared: rest.find(kid => kid.tag === "div")?.textContent ?? null, html: rows.toString(), links: all(rows, node => node.href).map(a => [text(a), a.href]) }; });
process.stdout.write(JSON.stringify(seen));
"""
MARKS_DRIVER = r"""
process.stdout.write(JSON.stringify(given.map(tasks => marksOf(tasks).map(e => [e.className, e.textContent, e.title ?? null, e.attrs?.["aria-label"] ?? null]))));
"""
YOURS_DRIVER = r"""
$("yours").focus = () => {};
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))], text = node => node.toString().replace(/<\/?(div|button|small|code|span|li|b)>/g, "");
const copied = [], { presses = [], ...answer } = given;
Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: async said => { copied.push(said); } } }, configurable: true });
fetch = async () => ({ ok: true, json: async () => answer });
(async () => {
  await runs();
  const box = $("yours"), shown = (node, test) => node.hidden ? [] : [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => shown(kid, test))];
  const look = () => ({ line: shown(box, node => node.tag === "h2")[0]?.textContent ?? null, asked: shown(box, node => node.className === "asked").flatMap(part => shown(part, node => node.className === "job")).map(text),
    rows: shown(box, node => ["job", "cause"].includes(node.className)).map(text), tally: shown(box, node => node.className === "tally").map(node => node.textContent), links: shown(box, node => node.href).map(a => a.href) });
  const states = [look()];
  // A press on a row or the line, or a new answer in place of the one before.
  for (const press of presses) {
    if (typeof press === "string") shown(box, node => node.tag === "button" && node.textContent.startsWith(press))[0].onclick(); else { answer.yours = press; await runs(); }
    states.push(look()); }
  for (const copy of all(box, node => node.dataset?.key?.startsWith("copy/"))) await copy.onclick();
  $("graph").hidden = false; $("list").scrollTop = 40; const was = showing(); if (!$("mine").hidden) $("mine").onclick();
  process.stdout.write(JSON.stringify({ button: $("mine").textContent, hidden: !!$("mine").hidden, gone: !!box.hidden, states, after: look(),
    copied, pressed: [was, showing(), $("list").scrollTop], runs: $("runs").textContent, net: broken[SERVER] ?? "" }));
})();
"""
HEADS_DRIVER = r"""
const all = (node, name) => [...node.className?.split(" ").includes(name) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, name))];
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => process.stdout.write(JSON.stringify({ net: broken[SERVER] ?? "",
  heads: ["total", "repo"].flatMap(name => all($("runs"), name)).map(box => [all(box, "num").map(n => n.textContent), all(box, "aside").map(row => row.textContent)]),
  past: $("past").kids.map(box => box.kids.find(kid => ["h2", "div"].includes(kid.tag)).textContent) })));
"""
RESOURCES_DRIVER = r"""
const seen = [], every = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => every(kid, test))];
const names = () => every($("rows"), node => node.dataset?.key?.startsWith("card/"));
(async () => {
  for (const all of given) {
    fetch = async () => ({ ok: true, json: async () => all });
    await runs();
    const shut = $("rows").kids.map(card => card.kids[4]?.kids.length ?? 0);
    for (const name of names()) name.onclick();
    seen.push({ strip: $("strip").textContent, hints: $("strip").kids.map(brief => brief.title ?? "").filter(Boolean), journal: $("runs").textContent, shut, pool: $("pool").hidden ? null : $("pool").textContent, cards: Object.fromEntries($("rows").kids.map(card => {
      const [cap, figure, bar, line, rest] = card.kids, [title, age] = cap.kids, sign = title.kids[1];
      return [card.dataset.row, { name: title.kids[0].textContent, sign: sign ? [sign.className, sign.textContent] : null, age: age.textContent, old: card.className.includes("old"),
        figure: figure.textContent, bar: bar.kids.length ? [bar.className, bar.kids[0].style.width] : null, line: line.textContent, level: line.className, hint: figure.title ?? "",
        rest: (rest?.kids ?? []).map(li => li.textContent), marks: (rest?.kids ?? []).map(li => li.kids[0].className ?? ""), titles: [line, ...rest?.kids ?? []].map(e => e.kids[0]?.title ?? "") }];
    })) });
    for (const name of names()) name.onclick();
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""
FOLD_DRIVER = r"""
const find = (node, tag) => node.tag === tag ? node : (node.kids || []).map(kid => find(kid, tag)).find(Boolean);
fetch = async () => ({ ok: true, json: async () => given });
(async () => {
  const seen = [], draw = async () => { drawn = ""; await runs(); return find($("runs"), "details"); };
  let fold = await draw();
  const order = $("runs").textContent, folded = fold.textContent;
  for (const open of [true, false]) { seen.push(!!fold.open); fold.open = open; fold.ontoggle(); fold = await draw(); }
  process.stdout.write(JSON.stringify({ order, folded, open: [...seen, !!fold.open] }));
})();
"""
SETTLE_DRIVER = r"""
const seen = [], button = { dataset: { key: "x" }, setAttribute: (_, value) => { current = value; }, closest: () => hidden };
let hidden = null, listing = [button], current = "";
document.querySelectorAll = () => listing;
globalThis.Option = class extends Node { constructor() { super("option"); } };
$("kind").value = $("search").value = "";
const entries = [{ kind: "say", title: "", text: "line" }];
fetch = async path => ({ ok: true, json: async () => path.startsWith("/api/runs") ? given
  : { reset: true, next: 1, session: "s", agents: [], agent: "", entries } });
const pause = () => new Promise(done => setImmediate(done));
const note = () => seen.push([chosen?.key ?? null, $("log").textContent, $("agent").kids.length]);
const open = async () => { hidden = null; listing = [button]; choose({ key: "x", query: {} }); await pause(); note(); };
(async () => {
  const poll = async there => { listing = there ? [button] : []; await runs(); note(); };
  await open();
  for (const there of [true, false, true, false, false]) await poll(there);
  await open(); seen.push(current); hidden = {};
  for (const open of [true, false]) { $("list").ontoggle({ target: { open } }); note(); }
  seen.push(current);
  // An answer that was on its way when its task went is not shown.
  hidden = null; choose({ key: "x", query: {} }); listing = []; $("list").ontoggle({ target: {} }); await pause(); note();
  process.stdout.write(JSON.stringify(seen));
})();
"""
WIDTH_DRIVER = r"""
const seen = [style["--side"] ?? null], note = () => { write(); seen.push([style["--side"] ?? null, JSON.parse(kept.viewer).side || null, kept.side ?? null]); };
let captured = false;
split.setPointerCapture = () => { captured = true; };
split.hasPointerCapture = () => captured;
split.onpointermove({ clientX: 500 }); note();
split.onpointerdown({ button: 0, pointerId: 1 });
split.onpointermove({ clientX: 500 }); note();
split.onpointermove({ clientX: 5000 }); note();
split.onkeydown({ key: "ArrowLeft", preventDefault() {} }); note();
split.ondblclick(); note();
process.stdout.write(JSON.stringify(seen));
"""
QUIET_DRIVER = r"""
const leaf = node => node.tag === "span" && node.kids.every(kid => typeof kid === "string" || kid.tag === "svg");
const marks = node => leaf(node) && /ответ/.test(node.textContent) ? [[node.className, node.textContent]]
  : (node.kids || []).flatMap(marks);
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => process.stdout.write(JSON.stringify(marks($("runs")))));
"""
LOG_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
const box = $("log"), seen = [];
Object.defineProperty(box, "scrollHeight", { get: () => 100 * box.kids.length });
$("kind").value = $("search").value = ""; chosen = { key: "x", query: {} };
(async () => {
  for (const { texts, follow, top, reset } of given) {
    $("follow").checked = follow ?? $("follow").checked; box.scrollTop = top;
    fetch = async () => ({ ok: true, json: async () => ({ reset, next: 1, session: "s", agents: [], agent: "",
      entries: texts.map(text => ({ kind: "say", title: "", text })) }) });
    await log();
    seen.push([box.kids.map(row => row.kids[1].textContent), box.scrollTop]);
  }
  process.stdout.write(JSON.stringify(seen));
})();
"""

GROW_DRIVER = r"""
take(given[0]); size = [1000, 600]; home(); const [x, , z] = isle("shed");
Object.assign(cam, { x: x + 5, z: z + 3, yaw: 1, dist: 321, still: false, put: true }); take(given[1]);
const [nx, , nz] = isle("shed");
process.stdout.write(JSON.stringify([nx !== x || nz !== z, Math.round(cam.x - nx), Math.round(cam.z - nz), cam.yaw, cam.dist]));
"""
BLINK_DRIVER = r"""
const seen = [];
for (const all of given) { take(all); if (!seen.length) picked = chain = "shop#2"; seen.push([picked, chain, rooms.get("shop")?.at.get("shop#2") ?? null]); }
process.stdout.write(JSON.stringify(seen));
"""
PLACE_DRIVER = r"""
const seen = [];
for (const all of given) { take(all); seen.push(Object.fromEntries([...rooms.get("shop").at].map(([id, o]) => [id, [o.band, o.row, o.u]]))); }
process.stdout.write(JSON.stringify(seen));
"""
CAMERA_DRIVER = r"""
take(given); size = [1000, 600]; home();
const near = (a, b) => Math.hypot(a.x - b.x, a.y - b.y) < 0.01, all = [...tasks.keys()].map(id => flat(point(id)));
const inside = all.every(p => p.x > 0 && p.x < 1000 && p.y > 0 && p.y < 600);
// What stands on the plane the camera turns about stays under the pointer as the wheel brings it nearer.
const under = [cam.x, cam.y, cam.z]; shift(cam, 90, 40);
const before = flat(under); zoom(0.5, before.x, before.y); const zoomed = near(before, flat(under));
const from = { ...cam }; space.setPointerCapture = () => {}; space.getBoundingClientRect = () => ({ left: 0, top: 0 });
const act = (dx, more = {}) => { space.onpointerdown({ button: 0, clientX: 0, clientY: 0, pointerId: 1, ...more });
  space.onpointermove({ clientX: dx, clientY: 0 }); held.space.seen = space.className; space.onpointerup({ clientX: dx, clientY: 0 }); };
shown = [{ t: tasks.get("shop#1"), x: 0, y: 0, r: 9 }];
act(0); const clicked = picked; act(80); const moved = cam.yaw === from.yaw && cam.x !== from.x && !held.space.seen, still = picked;
const turned = [{ shiftKey: true }, { button: 2 }].every(more => { const { x, yaw } = cam; act(80, more); return cam.yaw !== yaw && cam.x === x && held.space.seen === "turns"; });
const camera = { ...cam }; take(given); const same = JSON.stringify(camera) === JSON.stringify(cam) && picked === still;
shown = []; act(0); const { yaw, pitch } = cam; space.ondblclick({ clientX: 0, clientY: 0 });
const whole = stands().seen === 1 && cam.yaw === yaw && cam.pitch === pitch;
level = true; const x = cam.x; act(80); const slid = cam.x !== x; act(80, { shiftKey: true }); const lies = slid && cam.yaw === yaw && !held.space.seen;
process.stdout.write(JSON.stringify({ inside, zoomed, clicked, turned, kept: still, moved, same, cleared: picked, whole, lies }));
"""
# A canvas that writes down what is drawn in what colour, with letters somewhat wider than the page's own. An icon is written
# as the sign it is of, before the words it leads, and its wide edge is not written.
CANVAS = r"""
const inked = [], pen = { font: "", fillStyle: "", strokeStyle: "", measureText: text => ({ width: text.length * 0.58 * parseFloat(/[\d.]+(?=px)/.exec(pen.font)[0]) }),
  fillText: text => { if (inkLed) inked.at(-1)[0] += ` ${text}`; else inked.push([String(text), pen.fillStyle]); inkLed = false; },
  fill: () => { inked.push([null, pen.fillStyle]); inkLed = false; },
  stroke: path => { if (!path || pen.lineWidth > 3) return; inked.push([Object.keys(ICONS).find(sign => ICONS[sign] === path.d), pen.strokeStyle]); inkLed = pen.lineWidth < 2; } };
let inkLed = false; Path2D = class { constructor(d) { this.d = d; } };
const canvas = new Proxy(pen, { get: (held, name) => held[name] ?? (() => {}), set: (held, name, value) => { held[name] = value; return true; } });
globalThis.devicePixelRatio = 1;
globalThis.Option = class extends Node { constructor() { super("option"); } };
$("tip").style = {}; space.getContext = () => canvas; space.getBoundingClientRect = () => ({ left: 0, top: 0 });
const look = (wide, high) => { $("scene").clientWidth = wide; $("scene").clientHeight = high; inked.length = 0; draw(); };
"""
STAY_DRIVER = CANVAS + r"""
take(given.steps[0]); look(1580, 880);
if (given.act.startsWith("turned")) turn3(0.9, -0.3);
if (given.act.endsWith("shoved")) shift(cam, 60 * cam.dist / lens(), 0), placed();
if (["in", "out"].includes(given.act)) space.onwheel({ preventDefault() {}, deltaY: given.act === "in" ? -100 : 100, clientX: 790, clientY: 440 });
const { yaw, pitch } = cam, seen = [], note = () => seen.push([Math.round(stands().seen * 1e6) / 1e6, cam.yaw === yaw && cam.pitch === pitch]);
note();
for (const all of given.steps.slice(1)) { take(all); look(1580, 880); note(); }
for (const [wide, high] of [[700, 900], [2400, 700]]) { innerWidth = wide; look(wide, high); note(); }
process.stdout.write(JSON.stringify(seen));
"""
NEAR_DRIVER = CANVAS + r"""
take(given[0]); look(1000, 600); const [x, , z] = isle("shed"), seen = [];
Object.assign(cam, { x: x + 5, z: z + 3, yaw: 1, dist: 321, still: false, put: true });
const note = () => { const [x, , z] = isle("shed"); seen.push([Math.round(cam.x - x), Math.round(cam.z - z)]); };
take(given[1]); look(1000, 600); note(); innerWidth = 1400; look(1400, 700); note();
process.stdout.write(JSON.stringify(seen));
"""
BACK_DRIVER = CANVAS + r"""
take(given[0]); look(1580, 880); const fits = cam.dist;
zoom(2); shift(cam, 900 * cam.dist / lens(), 0); take(given[1]); look(1580, 880);
const back = [stands().seen === 1, Math.abs(cam.dist / fits - 2) < 0.01]; zoom(fits / cam.dist);
process.stdout.write(JSON.stringify([...back, neared(), lens() / cam.dist > 1.5 * cam.first]));
"""
HOW_DRIVER = r"""
process.stdout.write(JSON.stringify([$("how").textContent]));
"""
VIEW_DRIVER = CANVAS + r"""
take(given.graph);
process.stdout.write(JSON.stringify(given.sizes.map(([wide, high]) => {
  cam = null; look(wide, high);
  const pairs = []; level && shown.forEach(p => p.t.waits.forEach(id => { const from = tasks.get(id).repo;
    if (from !== p.t.repo) pairs.push([from, p.t.repo]); }));
  if (given.turn) { turn3(...given.turn); zoom(given.near ?? 0.8); look(wide, high); }
  return { labels: labels.map(l => [l.id ?? null, l.name ?? null, ...l.box]), marks: shown.map(p => [p.t.id, p.t.repo, p.t.state, p.x, p.y, p.r]),
    islands: [...plan.isles.keys()].map(name => [name, outline(corners(name)).map(p => [p.x, p.y])]),
    clicked: shown.every(p => hit({ clientX: p.x, clientY: p.y }) === p.t.id),
    routes: pairs.map(([a, b], lane) => [a, b, route(a, b, lane).map(flat).map(p => [p.x, p.y])]) };
})));
"""
COLOUR_DRIVER = CANVAS + r"""
take(given); off.clear(); sieve(); look(1580, 880); const near = inked.map(([text]) => text).filter(text => /^(задач|[▸●⊘☑◎]) \d/.test(text)), first = [...inked];
zoom(2.2); look(1580, 880); const far = [...inked];
const find = (node, cls) => [...node.className === cls ? [node.textContent.trim()] : [], ...(node.kids || []).flatMap(kid => kid.kids ? find(kid, cls) : [])];
process.stdout.write(JSON.stringify([near, Object.entries(TASKS).map(([state, [sign, cls, word, , means]], n) => { pick([...tasks.values()].find(t => t.state === state).id);
  const b = $("states").kids[n];
  return { state, sign, word, colour: `var(--${cls})`, chip: [b.textContent, b.kids[0].className === cls, b.attrs["aria-description"].startsWith(means)],
    named: [titled(TASKS[state])[3], [...tasks.values()].filter(t => t.state === state).length], card: find($("card"), cls), counts: far.filter(([text]) => text && text.startsWith(`${sign} `) && !text.includes("#")).map(([, colour]) => colour),
    marks: first.flatMap(([text], i) => text === sign ? [first[i - 1][1] === "var(--bg)" ? first[i][1] : first[i - 1][1]] : []) }; })]));
"""
FILTER_DRIVER = CANVAS + r"""
take(given); look(1580, 880);
const seen = {}, note = name => { seen[name] = [[...off].sort(), [...gone].sort(), only, chain, picked]; }, dial = (row, text) => $(row).kids.find(kid => kid.textContent.includes(text));
const click = (row, text, more = {}) => dial(row, text).onclick(more), told = () => [$("reset").hidden, $("hid").textContent];
note("first"); seen.untouched = told(); click("states", "Ждут задач", { ctrlKey: true }); note("alone"); seen.sifted = told(); click("states", "Ждут задач", { shiftKey: true }); note("again");
seen.pressed = $("states").kids.map(kid => kid.attrs["aria-pressed"]); click("states", "Готовы"); seen.let = dial("states", "Готовы").attrs["aria-pressed"];
click("islands", "shed"); note("one"); click("islands", "shop"); note("bare");
$("reset").onclick(); note("reset"); seen.returned = told();
pick("shop#1"); note("chosen"); click("states", "Готовы"); note("hidden"); look(1580, 880); seen.faint = strength(undefined) < 1 && labels.some(l => l.id);
pick("shop#1"); note("sought"); chain = "shop#1"; sieve(); pick("shed#1"); note("beyond");
process.stdout.write(JSON.stringify(seen));
"""
SEATS_DRIVER = CANVAS + r"""
const seen = {}, note = name => { const all = outline([...plan.isles.keys()].flatMap(corners)); seen[name] = [JSON.stringify([...rooms.get("shop").at]), cam.still && all.every(p => p.y >= 0 && p.y <= size[1])]; };
take(given[0]); look(1580, 880); take(given[1]); look(1580, 880); note("refreshed");
look(1580, 500); note("lower"); $("flat").onclick(); look(1580, 500); note("flat"); $("flat").onclick();
innerHeight = 600; look(1580, 500); note("resized");
process.stdout.write(JSON.stringify(seen));
"""
LATE_DRIVER = CANVAS + r"""
const seen = []; for (const all of given) { take(all); look(1580, 880); seen.push([badges.length, inked.map(([text]) => text).filter(text => /^(⇡|⚠)/.test(text ?? "")), [...rooms.get("shop").at]]); }
process.stdout.write(JSON.stringify(seen));
"""
EDGE_DRIVER = CANVAS + r"""
const edges = [], stamps = pen.stroke; let closed = false;
Object.assign(pen, { beginPath: () => { closed = false; }, closePath: () => { closed = true; }, stroke: path => { if (path) stamps(path); else if (closed) edges.push(pen.strokeStyle); } });
process.stdout.write(JSON.stringify(given.map(all => { take(all); edges.length = 0; look(1580, 880);
  const by = Object.fromEntries([...plan.isles.keys()].filter(name => outline(corners(name))).map((name, at) => [name, edges[at]]));
  return { edges: [by.shop, by.shed], marks: inked.filter(([text]) => text?.startsWith("⚠")), name: inked.find(([text]) => text === "shop")[1] }; })));
"""
KEPT_DRIVER = CANVAS + r"""
// A wheel turned before the tasks have come does not spoil the first view of them.
take({ repos: [], nodes: [] }); look(1580, 880); space.onwheel({ preventDefault() {}, deltaY: 100, clientX: 5, clientY: 5 });
take(given); look(1580, 880); if (!cam.still) throw new Error("the first view is not fitted"); const first = [level, cam.pitch > 0, $("how").hidden];
$("flat").onclick(); $("help").onclick(); look(1580, 880);
const yaw = cam.yaw; turn3(1, 0);
process.stdout.write(JSON.stringify([first, [level, cam.pitch, cam.yaw === yaw], (write(), kept.viewer), kept.flat, $("foot").textContent, [...plan.isles.keys()]]));
"""
HOLD_DRIVER = CANVAS + r"""
const seen = {}; let dash = [], start = null, curves = [];
const closest = (x, y) => [...shown].sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y))[0].t.id;
Object.assign(pen, { setLineDash: next => { dash = next; }, moveTo: (x, y) => { start = [x, y]; },
  quadraticCurveTo: (mx, my, x, y) => { curves.push([closest(...start), closest(x, y), dash.length > 0, pen.strokeStyle]); } });
for (const [name, all] of Object.entries(given)) {
  take(all); curves = []; pick(null); look(1580, 880); const lines = curves;
  curves = []; pick("shop#1"); look(1580, 880); const lit = curves; const bands = Object.fromEntries([...rooms.get("shop").at].map(([id, o]) => [id, o.band]));
  seen[name] = { lines, lit, bands, cards: Object.fromEntries([...tasks.keys()].map(id => { pick(id); return [id, $("card").textContent]; })) };
}
const find = node => node.tag === "button" && node.textContent.startsWith("#1 ") ? node : (node.kids || []).map(find).find(Boolean);
take(given.held); pick("shop#2"); find($("card")).onclick(); seen.chose = picked; seen.signs = $("how").textContent;
process.stdout.write(JSON.stringify(seen));
"""
SYNC_DRIVER = CANVAS + r"""
let squares = 0; pen.rect = () => { squares++; };
const seen = {}, at = (x, y) => { space.setPointerCapture = () => {}; space.onpointerdown({ button: 0, clientX: x, clientY: y, pointerId: 1 }); space.onpointerup({ clientX: x, clientY: y }); };
const dial = text => $("states").kids.find(kid => kid.textContent.includes(text)), names = () => [...tasks.values()].filter(listedNow).map(t => t.id);
take(given); look(1580, 880);
seen.squares = squares; seen.text = inked.map(([text]) => text).filter(Boolean); seen.signs = $("how").textContent; seen.bare = $("foot").textContent;
const box = badges[0].box; at((box[0] + box[2]) / 2, (box[1] + box[3]) / 2); seen.list = $("card").textContent; seen.links = $("card").toString();
pick("shop#90"); seen.card = $("card").textContent;
const press = dial("Синхронизации"); seen.first = [press.textContent, press.attrs["aria-pressed"], press.attrs["aria-description"], names()];
press.onclick({}); seen.hidden = [names(), picked];
pick("shop#90"); seen.sought = names(); synced = false; $("reset").onclick(); seen.reset = names();
process.stdout.write(JSON.stringify(seen));
"""
CARD_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
take(given); const text = id => { pick(id); return $("card").textContent; };
const cards = Object.fromEntries([...tasks.keys()].map(id => [id, text(id)]));
// A card asked for a task the filters hid, which let it through.
$("reset").onclick();
const ids = () => [...tasks.values()].filter(listedNow).map(t => t.id), all = ids();
off.delete("tracking"); const tracking = ids(); off.add("tracking");
only = true; const fresh = ids(); only = false; chain = "shop#2"; const chained = ids(); chain = null;
gone.add("shed"); const shop = ids(); gone.clear();
process.stdout.write(JSON.stringify({ cards, all, tracking, fresh, chained, shop }));
"""


SEARCH_DRIVER = r"""
process.stdout.write(JSON.stringify(given.map(([query, ...rounds]) => {
  const quest = searchFor(query), known = lexicon();
  return rounds.map(texts => {
    for (const _ of quest.over(texts.map(text => findable(text, known, { shown: text })))) ;
    const all = [...quest.found().keys()].map(thing => thing.shown);
    return { all, best: quest.best().map(thing => thing.shown), said: quest.said(),
      marks: all.map(text => quest.marks(text).map(([from, to]) => text.slice(from, to))) };
  });
})));
"""


# A runner without Node would pass over the page's script unseen, so only a machine outside CI may skip this.
@unittest.skipUnless(shutil.which("node") or os.environ.get("CI"), "needs Node")
class ScriptCase(unittest.TestCase):
    # Where a test sets it, the ISO time the page's clock stands at, so a midnight before Node starts changes nothing.
    clock = None

    def drive(self, driver, given):
        page = whole()
        script = scripts(page)
        if self.clock:
            script = ("globalThis.Date = class extends Date { constructor(...at) { super(...at.length ? at : [%s]); } };\n"
                      % json.dumps(self.clock)) + script
        with tempfile.TemporaryDirectory() as held:
            path = Path(held) / "page.js"
            path.write_text(DOCUMENT + script + driver, encoding="utf-8")
            done = subprocess.run(
                [shutil.which("node") or "node", str(path)],
                input=json.dumps(given),
                capture_output=True,
                encoding="utf-8",
                timeout=60)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)


class LayoutTests(ScriptCase):
    def night(self, repo, is_open):
        return {
            "repo": repo,
            "run": RUN,
            "open": is_open,
            "groups": [{"id": "A1", "title": f"{repo} task", "status": "done"}]}

    def conduct(self, step, is_open):
        return {"run": RUN, "open": is_open, "questions": [], "steps": [{"id": step, "status": "done"}]}

    def test_a_finished_run_is_in_the_archive_and_an_open_one_is_not(self):
        shown = self.drive(
            LIST_DRIVER,
            {
                "conducts": [self.conduct("new", True), self.conduct("old", False)],
                "nights": [self.night("shop", True), self.night("shed", False)]})
        self.assertEqual(("", "2", False), (shown["net"], shown["count"], shown["hidden"]))
        for here, there, names in (("open", "past", ("new", "shop task")), ("past", "open", ("old", "shed task"))):
            for name in names:
                self.assertIn(name, shown[here])
                self.assertNotIn(name, shown[there])

    def resources(self, *given, limits=()):
        """What the panel shows for each of `given`, the fields of an open run."""
        run = {"run": RUN, "open": True, "questions": [], "steps": []}
        return self.drive(
            RESOURCES_DRIVER,
            [{"nights": [], "limits": list(limits), "conducts": [{**run, **each}]}
             for each in given])

    @staticmethod
    def ago(minutes):
        return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()

    def pool(self, **fields):
        read = {"at": self.ago(1), "use": 40, "queue": 3, "start": 0.06}
        return {
            "working": 4,
            "limit": 5,
            "range": [4, 8],
            "free": 0,
            "kept": False,
            "mode": "speed",
            "at": self.ago(0),
            "moves": [],
            "idle": [],
            "idled": None,
            "machine": {
                **read,
                "marks": dict.fromkeys(("use", "queue", "start"), "ok"),
                "room": {"use": 60, "queue": 20, "start": 0.15},
                "limits": {"use": None, "queue": 100, "start": 0.3}},
            **fields}

    def week(self, left=30, level="ok", **fields):
        return {
            "level": level,
            "left": left,
            "text": "as status says",
            "name": "неделя",
            "detail": "хватит до сброса, сброс 28.12 02:00",
            "at": self.ago(1),
            **fields}

    MINUTES = {
        "at": "2026-12-24T10:00:00+00:00",
        "left": 0,
        "included": 3000,
        "reserve": 200,
        "bound": 10,
        "ends": None,
        "advice": "stop",
        "why": None}

    def test_the_week_says_what_is_used_until_when_it_lasts_and_a_nearer_limit_before_it(self):
        five = {"level": "ok", "left": 62.5, "name": "5 часов", "detail": "сброс 13:00", "at": self.ago(1)}
        none = {"conducts": [], "nights": []}
        # The last two are servers started before the page was changed: one sends no name, one no limits.
        quiet, near, unread, old, no = self.drive(
            RESOURCES_DRIVER,
            [{**none, **each} for each in (
                {"limits": [self.week(29.5), five]},
                {"limits": [self.week(), {**five, "left": 5, "level": "bad"}]},
                {"limits": [self.week(None, "dim", detail="нет данных: файла нет")]},
                {"limits": [{"level": "ok", "left": 0, "text": "✓ неделя: осталось 0 %"}]},
                {})])
        card = quiet["cards"]["limit"]
        self.assertEqual(
            (
                "Неделя Claude",
                None,
                "использовано 70,5 %",
                ["fill dim", "70.5%"],
                "хватит до сброса, сброс 28.12 02:00",
                ["5 часов: использовано 37,5 %, сброс 13:00"]),
            tuple(card[key] for key in ("name", "sign", "figure", "bar", "line", "rest")))
        self.assertEqual("Неделя Claude использовано 70,5 %", quiet["strip"])
        card = near["cards"]["limit"]
        # The worse window has the card whole, so no sign stands beside a figure that is well.
        self.assertEqual(
            (
                ["sign bad", "✗"],
                "5 часов Claude",
                "использовано 95 %",
                ["fill bad", "95%"],
                "сброс 13:00",
                ["неделя: использовано 70 %, хватит до сброса, сброс 28.12 02:00"]),
            tuple(card[key] for key in ("sign", "name", "figure", "bar", "line", "rest")))
        self.assertEqual("✗5 часов Claude использовано 95 %", near["strip"])
        card = unread["cards"]["limit"]
        self.assertEqual(
            ("нет данных", None, None, "файла нет"),
            tuple(card[key] for key in ("figure", "bar", "sign", "line")))
        self.assertEqual(["fill dim", "100%"], old["cards"]["limit"]["bar"])
        self.assertEqual({}, no["cards"])

    def test_the_cards_stand_in_the_order_of_what_limits_the_work_and_folded_they_say_the_same(self):
        given = {
            "pool": self.pool(),
            "minutes": {
                **self.MINUTES,
                "at": self.ago(1),
                "runners": [
                    {"name": "till", "running": 1, "queued": 4, "wait": 4.2, "busy": 60}]}}
        [shown] = self.resources(given, limits=[self.week()])
        self.assertEqual(["agents", "machine", "limit", "checks"], list(shown["cards"]))
        self.assertEqual(
            "Агенты 4 из 5 работают · Ноутбук загружен на 40 % · Неделя Claude использовано 70 % · Проверки GitHub ждут до 4 мин",
            shown["strip"])
        self.assertEqual("4 из 5 агентов", shown["pool"])
        # Each is one line until its name is pressed, says nothing twice, and has no sign while all is well.
        self.assertEqual([0, 0, 0, 0], shown["shut"])
        for card in shown["cards"].values():
            said = [card["name"], card["figure"], card["line"], *card["rest"]]
            self.assertEqual((None, False, ""), (card["sign"], card["old"], card["age"]))
            self.assertEqual(sorted(set(said)), sorted(said))
            for text in said:
                self.assertNotRegex(text, r"\d ?\+ ?\d|undefined|\[object|NaN")

    def test_every_bar_fills_towards_its_limit(self):
        def widths(working, use, left, wait):
            marks = dict.fromkeys(("use", "queue", "start"), "ok")
            given = {
                "pool": self.pool(working=working, machine={**self.pool()["machine"], "use": use, "marks": marks}),
                "minutes": {
                    **self.MINUTES,
                    "runners": [{"name": "till", "running": 1, "queued": 1, "wait": wait, "busy": 1}]}}
            [shown] = self.resources(given, limits=[self.week(left)])
            return [float(card["bar"][1].rstrip("%")) for card in shown["cards"].values()]
        self.assertEqual(
            [[20, 10, 5, 10], [60, 55, 50, 50], [100, 100, 100, 100]],
            [widths(1, 10, 95, 1), widths(3, 55, 50, 5), widths(5, 100, 0, 10)])
        # With no runner the minutes are what is used up.
        for left, width in ((3000, "0%"), (750, "75%"), (0, "100%")):
            [shown] = self.resources({"minutes": {**self.MINUTES, "left": left, "runners": []}})
            self.assertEqual(
                (f"использовано {3000 - left} из 3000 минут", width),
                (shown["cards"]["checks"]["figure"], shown["cards"]["checks"]["bar"][1]))

    def test_an_old_reading_says_its_age_in_the_cards_first_line_and_fades_its_figure(self):
        machine = {**self.pool()["machine"], "at": self.ago(17)}
        fresh, old = self.resources(
            {"pool": self.pool()},
            {"pool": self.pool(machine=machine), "minutes": {**self.MINUTES, "at": self.ago(21), "runners": []}},
            limits=[self.week(at=self.ago(200))])
        self.assertEqual(
            {
                "agents": ("", False),
                "machine": ("данные 17 минут назад", True),
                "limit": ("данные 3 ч 20 мин назад", True),
                "checks": ("данные 21 минуту назад", True)},
            {key: (card["age"], card["old"]) for key, card in old["cards"].items()})
        self.assertEqual(("", False), tuple(fresh["cards"]["machine"][key] for key in ("age", "old")))
        # Folded, it is told from a fresh one too.
        self.assertIn("Ноутбук загружен на 40 %, данные 17 минут назад · ", old["strip"])
        self.assertIn("Ноутбук загружен на 40 % · ", fresh["strip"])

    def test_each_window_of_the_claude_limit_says_its_own_age(self):
        def said(week, five):
            [shown] = self.resources(
                {},
                limits=[
                    week,
                    {"level": "ok", "left": 62.5, "name": "5 часов", "detail": "сброс 13:00", "at": self.ago(five)}])
            return shown["cards"]["limit"]["age"], shown["cards"]["limit"]["rest"]
        line = "5 часов: использовано 37,5 %, сброс 13:00"
        self.assertEqual(("", [f"{line}, данные 40 минут назад"]), said(self.week(), 40))
        self.assertEqual(("данные 40 минут назад", [line]), said(self.week(at=self.ago(40)), 40))
        self.assertEqual(("", [f"{line}, данные 40 минут назад"]), said(self.week(None, "dim", at=None), 40))

    def test_the_agents_say_why_one_stands_idle_and_open_the_range_the_mode_and_the_day(self):
        idle = [{
            "seats": 1,
            "night": None,
            "stood": [7],
            "why": [{"kind": "overload", "repo": None, "names": [], "count": None, "text": "x"}]}]
        full, stands, fixed, over = (each["cards"]["agents"] for each in self.resources(
            {"pool": self.pool(idled={"minutes": 190, "why": "overload"})},
            {"pool": self.pool(idle=idle, idled={"minutes": 0, "why": None})},
            {"pool": self.pool(range=[5, 5], mode="economy", idled={"minutes": 40, "why": None})},
            {"pool": self.pool(working=6, limit=5, free=-1)}))
        self.assertEqual(
            (
                "4 из 5 работают",
                ["fill dim", "80%"],
                "за сутки простаивали 3 ч 10 мин, дольше всего ждали: ноутбук перегружен"),
            tuple(full[key] for key in ("figure", "bar", "line")))
        self.assertEqual("предел меняется сам, от 4 до 8, быстрый режим", full["rest"][0])
        self.assertEqual("1 без дела: ноутбук перегружен, новые ночи не запускаются, уже 7 мин", stands["line"])
        self.assertNotIn("за сутки", "".join([stands["line"], *stands["rest"]]))
        self.assertEqual(
            ("за сутки простаивали 40 мин", "предел постоянный, экономный режим"),
            (fixed["line"], fixed["rest"][0]))
        # Lowered under what ran: the bar is full, and the words say what becomes of the one over it.
        self.assertEqual(
            ("6 из 5 работают", ["fill dim", "100%"], None, "1 сверх предела доработает и закончится"),
            tuple(over[key] for key in ("figure", "bar", "sign", "line")))

    def test_a_repository_with_priority_says_what_it_holds_beside_the_limit_and_why_no_more(self):
        kinds = (*conduct_board.PRIORITY_KINDS, "a kind of tomorrow")
        first = [{
            "repo": "shop",
            "place": at,
            "of": len(kinds),
            "holds": 1,
            "could": 4,
            "why": {"kind": kind, "text": f"as status says {kind}"}}
                 for at, kind in enumerate(kinds, 1)]
        said, none = (each["cards"]["agents"] for each in self.resources(
            {"pool": self.pool(priority=first)},
            {"pool": self.pool()}))
        lines = [each for each in [said["line"], *said["rest"]] if "приоритет" in each]
        self.assertEqual(len(kinds), len(lines))
        self.assertTrue(
            all(line.startswith(f"приоритет {at} из {len(kinds)} у shop: держит 1 из 4 возможных, ") for at, line in enumerate(
                lines,
                1)),
            lines)
        # A kind the page has no words for is said as `status` says it.
        self.assertEqual(
            [f"приоритет {len(kinds)} из {len(kinds)} у shop: держит 1 из 4 возможных, as status says a kind of tomorrow"],
            [line for line in lines if "as status" in line])
        self.assertIn("as status says busy", said["titles"])
        # A run without one, or a server started before there was any.
        self.assertNotIn("приоритет", "".join([none["line"], *none["rest"]]))

    def test_the_moves_of_the_limit_are_told_newest_first_with_their_time_and_reason(self):
        first, last = self.ago(3 * 24 * 60), self.ago(0)
        self.clock = last
        clock = datetime.fromisoformat(last).astimezone().strftime("%H:%M")
        by_owner = {"at": first, "from": 5, "to": "4-8", "by": "the owner in Telegram", "kind": "telegram"}
        by_run = {"at": last, "from": 6, "to": 5, "by": "the run: the machine is overloaded: 127", "kind": "overload"}
        both, none = (each["cards"]["agents"] for each in self.resources(*({"pool": self.pool(moves=moves)} for moves in (
            [by_owner, by_run],
            []))))
        self.assertEqual(f"предел 6 → 5 в {clock}: ноутбук перегружен", both["rest"][0])
        self.assertRegex(both["rest"][1], r"^предел 5 → 4–8 в \d\d\.\d\d\.\d+, \d\d:\d\d: по вашему слову в Telegram$")
        self.assertIn(by_run["by"], both["titles"])
        # The page changes nothing itself, so it says who does.
        self.assertIn("conduct_board.py pairs", both["rest"][-1])
        self.assertEqual("предел не менялся", none["rest"][0])

    def test_every_reason_the_board_gives_an_idle_executor_or_a_move_has_words(self):
        board = conduct_board
        page = whole()
        words = re.search(r"const SEATS = \{(.*?)\};\n", page, re.S)[1]
        self.assertEqual(set(board.IDLE_KINDS), set(re.findall(r"(\w+): (?:w|\(\)) =>", words)))
        moved = re.search(r"const MOVED = \{(.*?)\};", page, re.S)[1]
        self.assertEqual({*board.MOVED_FOR.values(), *board.ASKED_IN}, set(re.findall(r'(\w+): "', moved)))
        idled = re.search(r"const IDLED = \{(.*?)\};", page, re.S)[1]
        self.assertEqual(set(board.IDLE_KINDS), set(re.findall(r'(\w+): "', idled)))
        idle = [{
            "seats": 1,
            "night": None,
            "stood": [],
            "why": [
                {"kind": kind, "repo": "shop", "names": ["s2"], "count": 2, "text": f"as status says {kind}"}]}
            for kind in (*board.IDLE_KINDS, "a kind of tomorrow")]
        idle[0]["stood"] = [3, 7]
        [shown] = self.resources({"pool": self.pool(idle=idle)})
        card = shown["cards"]["agents"]
        lines = [each for each in zip([card["line"], *card["rest"]], card["titles"]) if "без дела" in each[0]]
        self.assertEqual(len(idle), len(lines))
        self.assertTrue(lines[0][0].endswith(", уже 7 мин"), lines[0])
        self.assertEqual("1 без дела: as status says a kind of tomorrow", lines[-1][0])
        for text, title in lines:
            self.assertNotIn("undefined", text)
            self.assertTrue(title.startswith("as status says"), title)

    def test_the_machine_says_one_sentence_for_its_three_values_and_opens_each_with_its_bounds(self):
        read = self.pool()["machine"]
        near = {**read, "use": 85, "marks": {"use": "wait", "queue": "ok", "start": "ok"}}
        over = {
            **near,
            "start": 2.5,
            "marks": {"use": "wait", "queue": "ok", "start": "bad"},
            "trouble": {"level": "bad", "by": "start", "value": 2.5}}
        unbounded = {key: value for key, value in read.items() if key != "room"}
        cards = [each["cards"]["machine"] for each in self.resources(
            *({"pool": self.pool(machine=machine)} for machine in (
                read,
                near,
                over,
                unbounded,
                {"at": self.ago(45), "why": "no counter"},
                None)))]
        self.assertEqual(
            [
                (None, "fill dim", "есть место ещё одному агенту"),
                (None, "fill dim", "загружен работой, все места заняты"),
                (
                    ["sign bad", "✗"],
                    "fill bad",
                    "работа стоит, программы запускаются по 2,5 с уже минуту; новых агентов не добавляю")],
            [(card["sign"], card["bar"][0], card["line"]) for card in cards[:3]])
        self.assertEqual(
            ["загружен на 40 %", "загружен на 85 %", "тормозит: программы запускаются за 2,5 с"],
            [card["figure"] for card in cards[:3]])
        self.assertEqual(
            (
                [
                    "процессор занят на 85\u00a0%, место есть до 60\u00a0%",
                    "ждут процессора: 3, место есть до 20, предел 100",
                    "процесс стартует за 2,50\u00a0с, место есть до 0,15\u00a0с, предел 0,30\u00a0с"],
                ["", "", "bad"]),
            (cards[2]["rest"], cards[2]["marks"]))
        # A server started before the page was changed sends the limits alone.
        self.assertEqual("ждут процессора: 3, предел 100", cards[3]["rest"][1])
        self.assertEqual(
            [
                ("нет данных", None, "замера нет: no counter", "данные 45 минут назад"),
                ("нет данных", None, "замера ещё не было", "")],
            [(card["figure"], card["bar"], card["line"], card["age"]) for card in cards[4:]])

    def test_a_use_the_counter_did_not_give_says_so_in_its_line_alone(self):
        [shown] = self.resources({"pool": self.pool(machine={
            **self.pool()["machine"],
            "fallback": "PDH error 0xc0000bb8"})})
        self.assertEqual(
            [
                "процессор занят на 40\u00a0%, возможно, без виртуальной машины Docker, место есть до 60\u00a0%",
                "ждут процессора: 3, место есть до 20, предел 100"],
            shown["cards"]["machine"]["rest"][:2])

    def test_the_laptop_tells_the_value_that_is_in_trouble_and_what_follows_from_it(self):
        calm, more = self.pool()["machine"], "новых агентов не добавляю"
        full = "загружен работой, все места заняты"
        once = "последний замер выше предела, новые ночи пока не начинаю"
        # The values of the last reading, the trouble of the last minutes, the figure, the bar and the line.
        cases = (
            ({}, None, "загружен на 40 %", "40%", "есть место ещё одному агенту"),
            ({"use": 85}, None, "загружен на 85 %", "85%", full),
            ({"queue": 42}, None, "загружен на 40 %", "40%", full),
            ({"use": 100, "queue": 137}, None, "загружен на 100 %", "100%", once),
            (
                {"queue": 112},
                ("wait", "queue", 112),
                "112 потоков ждут процессора",
                "100%",
                f"процессора подолгу ждут, в очереди 112 потоков; {more}"),
            # The last reading is under the limit, and most of the five minutes' were over it.
            (
                {"queue": 90, "start": 0.24},
                ("wait", "start", 0.24),
                "программы запускаются за 0,24 с",
                "80%",
                "программы запускаются медленно, 0,24 с; последний замер уже в пределах"),
            (
                {"queue": 112, "start": 2.5},
                ("bad", "start", 2.5),
                "тормозит: программы запускаются за 2,5 с",
                "100%",
                f"работа стоит, программы запускаются по 2,5 с уже минуту; {more}"))
        for values, trouble, figure, width, line in cases:
            with self.subTest(values=values):
                read = {**calm, **values, "trouble": trouble and dict(zip(("level", "by", "value"), trouble))}
                read["marks"] = {
                    key: "bad" if read[key] > (calm["limits"][key] or 1000) else "ok" if read[key] < calm["room"][key] else "wait"
                    for key in calm["room"]}
                [shown] = self.resources({"pool": self.pool(machine=read)})
                card, level = shown["cards"]["machine"], trouble[0] if trouble else "dim"
                self.assertEqual(
                    (figure, [f"fill {level}", width], line),
                    tuple(card[key] for key in ("figure", "bar", "line")))
                self.assertEqual(
                    {"dim": None, "wait": ["sign wait", "⚠"], "bad": ["sign bad", "✗"]}[level],
                    card["sign"])
                self.assertEqual((line, [line]), (card["hint"], shown["hints"]))
                name = "Ноутбук:" if level == "wait" else "Ноутбук"
                self.assertTrue(shown["strip"].endswith(f"{name} {figure}"), shown["strip"])
                # Opened, the value in trouble alone has a colour, and it is the card's.
                over = trouble and read["marks"][trouble[1]] == "bad"
                self.assertEqual([level] if over else [], [mark for mark in card["marks"] if mark])

    def test_the_checks_tell_the_longest_wait_a_line_a_runner_and_one_of_the_minutes(self):
        till, shed, yard = (
            {"name": "till", "running": 1, "queued": 4, "wait": 4.2, "busy": 60},
            {"name": "shed", "running": 0, "queued": 0, "wait": 0, "busy": 0},
            {"name": "yard", "why": "403"})
        read = {**self.MINUTES, "runners": [shed, till, yard]}
        calm, late, unknown, empty, some, low, unread, resting = (each["cards"]["checks"] for each in self.resources(*({"minutes": {
            **read,
            **each}} for each in (
                {},
                {"runners": [shed, {**till, "wait": 14.2}], "advice": "overflow"},
                {"runners": [{**till, "wait": None}]},
                {"runners": [shed]},
                {"left": 900, "advice": "local", "ends": "2026-12-30"},
                {"left": 150},
                {
                    "left": None,
                    "why": "GitHub answered 403",
                    "runners": []},
                {"runners": [shed, {**till, "wait": 14.2, "paused": True}]}))))
        self.assertEqual(
            ("ждут до 4 мин", ["fill dim", "42%"], None, "минуты закончились, новые 1 января"),
            tuple(calm[key] for key in ("figure", "bar", "sign", "line")))
        self.assertEqual(
            [
                "shed: проверок нет",
                "till: идёт 1, ждут 4, до 4 мин",
                "yard: очередь не прочитана: 403",
                "проверки только на своём раннере"],
            calm["rest"])
        self.assertEqual(
            ("ждут до 14 мин", ["fill wait", "100%"], ["sign wait", "⚠"], "till: идёт 1, ждут 4, до 14 мин"),
            tuple(late[key] for key in ("figure", "bar", "sign", "line")))
        self.assertEqual(
            [
                "минуты закончились, новые 1 января",
                "shed: проверок нет",
                "очередь длинная, часть проверок можно отдать GitHub"],
            late["rest"])
        self.assertEqual(
            [("ждут 4 проверки", None), ("очереди нет", ["fill dim", "0%"])],
            [(card["figure"], card["bar"]) for card in (unknown, empty)])
        self.assertEqual("использовано 2100 из 3000 минут, хватит до 30 декабря, новые 1 января", some["line"])
        self.assertIn("осталось меньше запаса в 200", low["line"])
        # One on pause is named and asks for nothing, however long its queue waits.
        self.assertEqual(("очереди нет", None), (resting["figure"], resting["sign"]))
        self.assertIn("till: идёт 1, ждут 4, до 14 мин, на паузе", resting["rest"])
        self.assertEqual(
            ("нет данных", None, "минуты неизвестны: GitHub answered 403"),
            tuple(unread[key] for key in ("figure", "bar", "line")))

    def test_a_closed_run_or_one_that_cannot_be_counted_shows_none_of_the_others(self):
        closed = {"open": False, "pool": None, "minutes": None}
        shut, faulty = self.resources(closed, {"pool": {"why": "Refusal: broken", "machine": self.pool()["machine"]}})
        self.assertEqual({}, shut["cards"])
        self.assertEqual(
            {
                "agents": ("нет данных", "не прочитано: Refusal: broken"),
                "machine": ("загружен на 40 %", "есть место ещё одному агенту")},
            {key: (card["figure"], card["line"]) for key, card in faulty["cards"].items()})
        self.assertEqual([None, None], [shut["pool"], faulty["pool"]])

    def test_the_page_draws_no_chart_of_the_day(self):
        page = whole()
        for name in ("dayChart", "CHART_W", "keyline", "<progress", '"progress"'):
            self.assertNotIn(name, page)

    def test_a_red_main_stands_over_both_views_with_its_count_and_goes_with_it(self):
        none = {"conducts": [], "nights": []}
        red = {"id": "shop#4", "title": "main is red: <b>", "url": "https://github.com/own/shop/issues/4", "ready": 7}
        # The last is a server started before the page was changed.
        shown = self.drive(
            RED_DRIVER,
            [
                {**none, "red": [red, {**red, "id": "shed#1", "url": None}]},
                {**none, "red": []},
                {**none, "red": [red]},
                none])
        self.assertEqual(
            [
                [
                    False,
                    [
                        "✗ main красный: shop#4 main is red: <b> — держит готовых задач: 7",
                        "✗ main красный: shed#1 main is red: <b> — держит готовых задач: 7"],
                    ["https://github.com/own/shop/issues/4", None]],
                [True, [], []],
                [False, mock.ANY, mock.ANY],
                [True, [], []]],
            shown)
        page = whole()
        # The header is over the journal and the graph alike, and this is the first thing under its bar.
        header = re.search(r"<header>.*?</header>", page, re.S)[0]
        self.assertIn('<div id="rest"><div id="red" role="alert" hidden></div>', header)

    def test_a_list_with_nothing_open_says_so_above_the_archive(self):
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [self.night("shed", False)]})
        self.assertEqual(("Открытых запусков нет.", False), (shown["open"], shown["hidden"]))

    def test_an_empty_archive_is_shown(self):
        # It holds the only way to ask for older runs, and open ones can fill the first answer.
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [self.night("shop", True)]})
        self.assertEqual(("0", False), (shown["count"], shown["hidden"]))

    def test_the_archive_is_closed_until_it_is_opened(self):
        self.assertIn('<details id="archive">', whole())

    def test_an_open_night_shows_what_runs_first_and_folds_what_is_finished(self):
        statuses = {
            "T0": "running",
            "T1": "done",
            "T2": "handed-back",
            "T3": "verified",
            "T4": "running",
            "T5": "closed",
            "T6": "merged-claimed"}
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [{"id": key, "title": key, "status": status, "alive": key != "T0"} for key, status in statuses.items()]}
        shown = self.drive(FOLD_DRIVER, {"conducts": [], "nights": [night]})
        # T0's process is gone, so it does not run.
        self.assertEqual(["T4", "T6", "T0", "T2", "T5", "T1", "T3"], re.findall(r"T\d", shown["order"]))
        self.assertEqual(["T1", "T3"], re.findall(r"T\d", shown["folded"]))
        self.assertTrue(shown["folded"].startswith("Готово: 2"), shown["folded"])
        # The list is drawn again every few seconds, and the fold stays as the reader left it.
        self.assertEqual([False, True, False], shown["open"])

    def test_an_open_conductor_run_orders_its_steps_and_folds_them(self):
        wait = {"kind": "wait", "cond": {"type": "issue-closed", "number": 7}}
        steps = [
            {"id": "T1", "status": "done"},
            {"id": "T2", "status": "pending"},
            {"id": "T3", "status": "running", **wait},
            {"id": "T4", "status": "failed"},
            {"id": "T5", "status": "done", **wait},
            {"id": "T6", "status": "pending", **wait},
            {"id": "T7", "status": "running", "kind": "run"}]
        run = {**self.conduct("x", True), "steps": steps}
        shown = self.drive(FOLD_DRIVER, {"conducts": [run], "nights": []})
        self.assertEqual(["T7", "T4", "T3", "T2", "T6", "T1", "T5"], re.findall(r"T\d", shown["folded"]))
        self.assertTrue(shown["folded"].startswith("Шаги запуска"), shown["folded"])
        self.assertEqual([False, True, False], shown["open"])
        past = self.drive(LIST_DRIVER, {"conducts": [{**run, "open": False}], "nights": []})["past"]
        self.assertEqual([s["id"] for s in steps], re.findall(r"T\d", past))

    def test_a_superseded_failed_step_is_last_under_its_own_mark(self):
        steps = [
            {"id": "T1", "kind": "run", "status": "failed", "superseded": True},
            {"id": "T2", "kind": "run", "status": "failed", "superseded": False},
            {"id": "T3", "kind": "run", "status": "done"}]
        run = {**self.conduct("x", True), "steps": steps}
        shown = self.drive(FOLD_DRIVER, {"conducts": [run], "nights": []})
        self.assertEqual(["T2", "T1", "T3"], re.findall(r"T\d", shown["folded"]))
        self.assertIn("✗ T1", shown["folded"])

    def test_a_replaced_sync_is_folded_with_the_finished(self):
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [
                {"id": "T1", "title": "T1", "status": "superseded"},
                {"id": "T2", "title": "T2", "status": "stopped"},
                {"id": "T3", "title": "T3", "status": "done"}]}
        shown = self.drive(FOLD_DRIVER, {"conducts": [], "nights": [night]})
        self.assertEqual(["T1", "T3"], re.findall(r"T\d", shown["folded"]))
        self.assertIn("↷T1заменена следующей синхронизацией", shown["folded"])

    def test_a_wait_for_a_claim_is_told_from_a_silence_and_asks_nothing_of_the_owner(self):
        silent = datetime.now(timezone.utc).timestamp() - 49 * 60
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [
                {"id": "B7", "title": "B7", "status": "yielded", "waits": "X3: 5 файлов", "activity": None},
                {"id": "X3", "title": "X3", "status": "running", "alive": True, "activity": silent}]}
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [night]})
        self.assertIn("⏳B7ждёт X3: 5 файлов", shown["open"])
        self.assertEqual(1, shown["open"].count("⚠"))
        self.assertIn("X3⚠ ответ 49 мин назад", shown["open"])

    def test_a_sync_that_waits_for_a_fix_asks_nothing_of_the_owner(self):
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [
                {"id": "sync-1", "title": "S1", "status": "unmerged", "waits": "blueprint-harness#958"},
                {"id": "sync-2", "title": "S2", "status": "conductor", "waits": None}]}
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [night]})
        self.assertIn("⏳S1не слито, ждёт исправления blueprint-harness#958◆S2ответ нужен оркестратору", shown["open"])

    def test_a_heading_leads_with_what_can_start_then_what_runs_stands_and_is_done(self):
        steps = [{"id": f"s{i}", "status": "running", "kind": "run", "repo": repo} for i, repo in enumerate((
            "shop",
            "shut"))]
        run = {
            **self.conduct("x", True),
            "steps": steps,
            "counts": {"ready": 1, "running": 2, "standing": 61, "done": 30, "done_today": 4, "tracking": 10}}
        nights = [
            {
                **self.night("shop", True),
                "counts": {"ready": 12, "running": 0, "standing": 21, "done": 17, "done_today": 0}},
            {**self.night("shut", True), "counts": {"ready": None, "running": 2, "standing": None, "done": 4}}]
        shown = self.drive(HEADS_DRIVER, {"conducts": [run], "nights": nights})
        # What cannot be read keeps its place in the row, so that the numbers beside it stay under their own.
        self.assertEqual(
            [
                [["1 ▸ готова", "2 ● в работе", "61 ⊘ стоит", "30 ☑ выполнено сегодня 4"], ["отслеживаются 10"]],
                [["12 ▸ готовы", "0 ● в работе", "21 ⊘ стоит", "17 ☑ выполнено"], []],
                [["", "2 ● в работе", "", "4 ☑ выполнено"], []]],
            shown["heads"])

    def test_what_others_closed_and_the_agents_are_told_only_where_there_is_something_to_tell(self):
        for counts, running, done in (
            ({}, "", ""),
            ({"agents": 4, "others": 0, "done_today": 0}, "", ""),
            ({"agents": 1}, " 1 агент", ""),
            ({"agents": 0}, " 0 агентов", ""),
            ({"others": 0, "done_today": 42}, "", " сегодня 42"),
            ({"others": 1, "done_today": 0}, "", " сегодня 0 (+1 сторонняя)"),
            ({"others": 12, "done_today": 3}, "", " сегодня 3 (+12 сторонних)"),
            ({"others": None, "done_today": 3, "untold": ["shop"]}, "", " сегодня 3"),
            ({"others": None, "done_today": 0, "untold": ["shop"]}, "", ""),
            ({"others": 0, "done_today": 0, "filed": []}, "", " сегодня 0 заведено 0"),
            ({"others": 2, "done_today": 9, "filed": ["shop#1"]}, "", " сегодня 9 (+2 сторонних) заведено 1"),
            (
                {"others": None, "done_today": 3, "filed": None, "untold": ["shop"]},
                "",
                " сегодня 3 заведено н/д, ещё читается"),
            (
                {"others": 2, "done_today": 3, "filed": ["shop#1"], "untold": ["shed"]},
                "",
                " сегодня 3 (+2 сторонних) заведено 1, ещё читается"),
            # The day turned while GitHub did not answer: the line says of when the numbers are, for these repositories or for all.
            *((
                {
                    "others": None,
                    "done_today": 3,
                    "filed": None,
                    "untold": ["shop"],
                    "stale": {"at": "2026-01-01T00:00:00+00:00", "repos": repos}},
                "",
                f" сегодня 3 заведено н/д{more}")
              for repos, more in ((["shop"], ""), (None, ""), (["shed"], ", ещё читается"))),
            # A repository whose list is not read has a line of its own, and may be on no disk.
            (
                {"others": None, "done_today": 3, "filed": None, "untold": ["shop"], "unread": ["shop"]},
                "",
                " сегодня 3 заведено н/д")
        ):
            nights = [{
                **self.night("shop", True),
                "counts": {"ready": 1, "running": 4, "standing": 0, "done": 553, **counts}}]
            with self.subTest(counts):
                self.assertEqual(
                    [f"4 ● в работе{running}", f"553 ☑ выполнено{done}"],
                    self.drive(HEADS_DRIVER, {"conducts": [], "nights": nights})["heads"][0][0][1::2])

    def test_a_closed_run_is_one_line_of_what_it_did_and_how_it_ended(self):
        steps = [
            {"id": "s1", "status": "done"},
            {"id": "s2", "status": "failed"},
            {"id": "s3", "status": "failed", "superseded": True}]
        groups = [{"id": f"A{n}", "title": "t", "status": status} for n, status in
                  enumerate(("done", "handed-back", "handed-back", "stopped", "superseded", "closed"))]
        nights = [
            {**self.night("shed", False), "counts": {"done": 5, "standing": 11}, "groups": groups},
            {**self.night("shop", False), "counts": {"done": 1}},
            {**self.night("barn", False), "groups": []}]
        shown = self.drive(
            HEADS_DRIVER,
            {
                "conducts": [
                    {**self.conduct("x", False), "steps": steps, "counts": {"done": 8, "standing": 3}},
                    self.conduct("y", False)],
                "nights": nights})
        self.assertEqual(
            (
                [
                    "Общий запуск 3 стоят · 8 выполнено · не вышло 1",
                    "Общий запуск все шаги сделаны",
                    "shed 11 стоят · 5 выполнено · передано на решение 2, остановлено 1, закрыто 1",
                    "shop 1 выполнено · всё сделано",
                    "barn "],
                []),
            (shown["past"], shown["heads"]))

    def test_what_stands_is_told_by_reasons_and_each_opens_its_tasks(self):
        parts = {
            "tasks": ["shop#3", "shop#4"],
            "later": ["shop#9"],
            "date": ["shop#8"],
            "answered": ["shop#5"],
            "stopped": ["shop#6"],
            "paused": ["shop#7"],
            "owner": []}
        counts = {
            "ready": 1,
            "running": 1,
            "standing": 7,
            "done": 5,
            "able": ["shed#1"],
            "busy": ["shop#2"],
            "past": ["shop#1"],
            "parts": parts,
            "tracking": 1,
            "syncs": 2,
            "syncing": 1,
            "unread": ["barn"],
            "stale": {"at": datetime.now().replace(hour=0, minute=7).astimezone().isoformat(), "repos": ["shed"]},
            "filed": ["shop#8", "shop#9"],
            "filed_paused": 1,
            "filed_since": 40,
            "untold": ["barn"],
            "done_today": 2,
            "others": 8,
            "agents": 2,
            "crews": [{"repo": "shop", "group": "A1", "tasks": ["shop#2", "shop#9"]}]}
        tasks = {
            "shop#3": {"title": "Third", "why": "ждёт #2", "url": "https://example.test/3"},
            "shop#4": {"title": "<b>Fourth", "why": "", "url": None},
            "shed#1": {"title": "First", "why": "", "url": None},
            "shop#7": {
                "title": "Seventh",
                "why": "отложена до 01.02.2027",
                "resume": "Not before 2027-02-01",
                "url": None}}
        given = {"conducts": [{**self.conduct("x", True), "counts": counts}], "nights": [], "tasks": tasks}
        shown = self.drive(PARTS_DRIVER, given)
        # Folded until it is asked for, and then in the server's order. A part of nothing is not told, and one the page has no
        # word for is, or the parts would not add up.
        self.assertEqual([[0, ["false"] * 4], ["false", "false", "true", "false"]], [shown["closed"], shown["opened"]])
        self.assertEqual(
            [
                ["⛓ Ждут задач 2", "chip", "rest"],
                ["… later 1", "chip", "dim"],
                ["◷ Ждут даты 1", "chip", "rest"],
                ["✓ Ответ получен 1", "chip", "rest"],
                ["✗ Остановлены 1", "chip bad", "bad"],
                ["‖ На паузе 1", "chip", "rest"]],
            shown["chips"])
        self.assertEqual(
            [
                ["Ждут задач: 2", 2],
                ["later: 1", 1],
                ["Ждут даты: 1", 1],
                ["Ответ получен: 1", 1],
                ["Остановлены: 1", 1],
                ["На паузе: 1", 1]],
            shown["pieces"])
        self.assertEqual(
            [
                ["button", "num lead", "1 ▸ готова"],
                ["button", "num", "1 ● в работе 2 агента"],
                ["button", "num", "7 ⊘ стоят"],
                ["button", "num quiet", "5 ☑ выполнено сегодня 2 (+8 сторонних) заведено 2"]],
            shown["numbers"])
        self.assertEqual(
            [
                "Задачи, которые свободный агент может начать сейчас",
                "Задачи, которые ведут агенты или которые в списке задач уже взяты\nАгентов: 2, из них с синхронизацией: 1\n"
                "shop, группа A1, один агент: shop#2, shop#9",
                "Остальные открытые задачи: каждая чего-то ждёт",
                "Задачи, которые выполнил запуск: 5, из них сегодня: 2\nСторонние: 8. Закрыты на GitHub сегодня, но не запуском: "
                "вручную, как повтор или другой сессией\nЗаведены на GitHub сегодня, вместе с уже закрытыми: 2, из них на паузе: 1\n"
                "Заведены с начала общего запуска: 40\nСторонние и заведённые сегодня не прочитаны: barn"],
            shown["abouts"])
        # The second part of what is done, and the only one where nothing is.
        self.assertRegex(shown["finished"][0], "#1.*Заведены сегодня: 2.*#8.*#9")
        # What the day made of the work is told only where every repository was read.
        for filed, said in (
            (["shop#8"], "стало меньше на 9"),
            ([f"shop#{n}" for n in range(12)], "стало больше на 2"),
            (["shop#8"] * 10, "заведено столько же, сколько закончено")
        ):
            told = {**counts, "filed": filed, "untold": None}
            with self.subTest(said):
                self.assertIn(
                    said,
                    self.drive(PARTS_DRIVER, {**given, "conducts": [{**given["conducts"][0], "counts": told}]})["abouts"][3])
        self.assertRegex(shown["able"], "#1.*First")
        self.assertEqual(["отслеживаются 1 · синхронизаций идёт 1 · открытых синхронизаций 2"], shown["aside"])
        self.assertEqual(
            ["GitHub не отвечает с 00:07, числа на это время: shed", "Без задач barn: список не читается"],
            shown["lacks"])
        for told, says in (
            ({"stale": None, "unread": None}, []),
            (
                {"stale": {**counts["stale"], "held": True}, "unread": None},
                ["GitHub не спрашивают из-за лимита с 00:07, числа на это время: shed"]),
            (
                {"stale": {**counts["stale"], "repos": None}, "unread": ["barn", "shed"]},
                ["GitHub не отвечает с 00:07, числа на это время", "Без задач barn, shed: списки не читаются"])
        ):
            with self.subTest(told):
                self.assertEqual(
                    says,
                    self.drive(
                        PARTS_DRIVER,
                        {**given, "conducts": [{**given["conducts"][0], "counts": {**counts, **told}}]})["lacks"])
        # The lists stand under the whole row of chips, and the steps are not beside the tasks.
        self.assertEqual(["head", "parts", "parts", "reasons", "parts", "task"], shown["order"][:6])
        self.assertEqual(["shares", "chips", *["parts"] * 6], shown["inside"])
        self.assertRegex(shown["pressed"][0], "#4.*<b>Fourth.*ждёт #2.*<a https://example.test/3>#3</a>.*Third")
        self.assertEqual([None] * 5, shown["pressed"][1:])
        self.assertEqual([[None] * 6, shown["pressed"], [None] * 6], [shown[key] for key in ("first", "again", "shut")])
        self.assertRegex(shown["paused"], "отложена до 01.02.2027.*#7.*Seventh")
        # What asks for a hand is alone coloured whole.
        counts["parts"] = {"tasks": ["shop#3"], "owner": ["shop#7"], "stopped": ["shop#6"]}
        chips = self.drive(PARTS_DRIVER, given)["chips"]
        self.assertEqual(
            [
                ["⛓ Ждут задач 1", "chip", "rest"],
                ["? Ждут вас 1", "chip own", "own"],
                ["✗ Остановлены 1", "chip bad", "bad"]],
            chips)
        # Each part has the row of the graph's table for the state its tasks have there.
        state = {task_graph.part(state): state for state in ("owner", "error", "paused")}
        for part, own in {**state, **{part: part for part in (*task_graph.WAITING.values(), task_graph.part("waits"))}}.items():
            self.assertEqual(own, shown["table"][part])

    def jobs(self, *lists, **tasks):
        """What `taskList` shows of each {"ids", "presses"}, for tasks given as t3={...}, by the number."""
        return self.drive(
            JOBS_DRIVER,
            {
                "lists": lists,
                "tasks": {
                   f"shop#{key[1:]}": {
                       "title": f"T{key[1:]}",
                       "url": f"https://example.test/{key[1:]}",
                       "kind": "bug",
                       **about} for key, about in tasks.items()}})

    def test_a_list_goes_by_severity_and_then_as_given_and_counts_each(self):
        [shown] = self.jobs(
            {"ids": ["shop#1", "shop#2", "shop#3", "shop#4", "shop#5", "shop#6"], "presses": ["medium", "low", "low"]},
            t1={"severity": "low"},
            t2={"severity": "medium"},
            t3={"severity": ""},
            t4={"severity": "critical", "kind": "security"},
            t5={"severity": "medium", "kind": ""},
            t6={"severity": None})
        first, medium, low, again = shown["states"]
        self.assertEqual("critical 1·medium 2·low 1·без метки важности 1·метки не прочитаны 1", first["tally"])
        self.assertEqual(
            [
                ["critical", "⛨", "#4", "T4"],
                ["medium", "✱", "#2", "T2"],
                ["medium", "", "#5", "T5"],
                ["low", "✱", "#1", "T1"],
                ["—", "✱", "#3", "T3"],
                ["н/д", "✱", "#6", "T6"]],
            first["rows"])
        # One severity alone, then another in its place, and all of them back.
        self.assertEqual((["medium 2"], ["#2", "#5"]), (medium["pressed"], [row[2] for row in medium["rows"]]))
        self.assertEqual((["low 1"], ["#1"]), (low["pressed"], [row[2] for row in low["rows"]]))
        self.assertEqual(first, again)
        # The number alone is a link.
        self.assertEqual([[f"#{n}", f"https://example.test/{n}"] for n in (4, 2, 5, 1, 3, 6)], shown["links"])

    def test_a_reason_all_share_is_said_once_and_others_head_their_rows(self):
        same, apart = self.jobs(
            {"ids": ["shop#1", "shop#2"]},
            {"ids": ["shop#1", "shop#3", "shop#4", "shop#5"]},
            t1={"severity": "low", "why": "ждёт #9"},
            t2={"severity": "high", "why": "ждёт #9"},
            t3={"severity": "medium", "why": "ждёт #8"},
            t4={"severity": "high", "why": "ждёт #9"},
            t5={"severity": "low"})
        self.assertEqual(("ждёт #9", ["#2", "#1"]), (same["shared"], [row[2] for row in same["states"][0]["rows"]]))
        self.assertIsNone(apart["shared"])
        # One with no reason does not stand under another's.
        self.assertEqual(
            ["#5", "ждёт #9", "#4", "#1", "ждёт #8", "#3"],
            [row if isinstance(row, str) else row[2] for row in apart["states"][0]["rows"]])

    def test_a_row_names_its_repository_only_in_a_list_over_several(self):
        tasks = {key: {"title": key, "severity": "high"} for key in (
            "shop#1",
            "shop#2",
            "shed#1",
            "shop owed (not filed)")}
        one, two, owed = self.drive(
            JOBS_DRIVER,
            {
                "tasks": tasks,
                "lists": [
                    {"ids": ["shop#1", "shop#2"]},
                    {"ids": ["shop#1", "shed#1"]},
                    {"ids": ["shop owed (not filed)"]}]})
        self.assertEqual(
            [["#1", "#2"], ["shop #1", "shed #1"], ["без номера"]],
            [[row[2] for row in shown["states"][0]["rows"]] for shown in (one, two, owed)])

    def test_a_long_list_shows_ten_rows_and_the_rest_when_asked_and_stays_so(self):
        [shown, short] = self.jobs(
            {"ids": [f"shop#{n}" for n in range(1, 23)], "presses": ["ещё", "T3"]},
            {"ids": [f"shop#{n}" for n in range(1, 11)]},
            **{f"t{n}": {"severity": "high", "resume": "Not before May"} for n in range(1, 23)})
        first, whole, opened = shown["states"]
        self.assertEqual(
            [(10, "ещё 12"), (22, "только первые 10")],
            [(len(state["rows"]), state["more"]) for state in (first, whole)])
        self.assertEqual(
            ["high", "✱", "#3", "T3", "важность high, ошибка · Вернуть в работу, когда: Not before May"],
            opened["rows"][2])
        self.assertTrue(shown["kept"])
        self.assertEqual((10, None), (len(short["states"][0]["rows"]), short["states"][0]["more"]))

    def test_a_card_carries_the_highest_severity_of_its_tasks_and_names_each_ones_own(self):
        tasks = [
            {"id": "#7", "severity": "low", "kind": "enhancement"},
            {"id": "#8", "severity": "high", "kind": "security"},
            {"id": "#9", "severity": None, "kind": None}]
        page = whole()
        for table, known in (("GRADES", task_graph.SEVERITIES), ("SORTS", task_graph.KINDS)):
            names = re.findall(r'"?([\w-]+)"?: \[', re.search(rf"const {table} = \{{(.*?)\}};", page, re.S)[1])
            self.assertEqual([*known], names[:len(known)])
        one, several, unread, none, old = self.drive(MARKS_DRIVER, [tasks[:1], tasks, tasks[2:], [], None])
        self.assertEqual([["grade low", "low", *["важность low"] * 2], ["kind", "+", *["улучшение"] * 2]], one)
        each = "#7: важность low, улучшение\n#8: важность high, безопасность\n#9: метки не прочитаны"
        self.assertEqual([["grade high", "high", each, each], ["kind", "⛨", *["безопасность"] * 2]], several)
        self.assertEqual(["grade unread", "н/д", *["метки не прочитаны"] * 2], unread[0])
        self.assertEqual([[], []], [none, old])
        night = self.night("shop", True)
        night["groups"] = [{**night["groups"][0], "status": "running", "alive": True, "tasks": tasks}]
        self.assertIn("●high⛨shop task", self.drive(LIST_DRIVER, {"conducts": [], "nights": [night]})["open"])
        self.assertEqual(
            "high⛨shop <a https://example.test/4>#4</a>Title",
            self.yours(self.item("shop#4", tasks=tasks), presses=["Ждёт вас"])["states"][1]["rows"][1])

    def test_nothing_left_shows_no_bar_and_no_chips(self):
        given = {
            "conducts": [{
                **self.conduct("x", True),
                "counts": {"ready": 0, "running": 0, "standing": 0, "done": 5, "able": [], "parts": {}}}],
            "nights": []}
        self.assertEqual(
            [[["0 ▸ готовы", "0 ● в работе", "0 ⊘ стоят", "5 ☑ выполнено"], []]],
            self.drive(HEADS_DRIVER, given)["heads"])

    def test_a_night_is_told_once_by_its_card_with_its_step_and_since_when(self):
        steps = [
            {"id": "s1", "repo": "shop", "kind": "run", "status": "done"},
            {"id": "s2", "repo": "shop", "kind": "run", "status": "running", "launched": "2026-01-01T01:00:00+00:00"},
            {"id": "s3", "repo": "shed", "kind": "run", "status": "running", "launched": "2026-01-01T01:00:00+00:00"},
            {
                "id": "s4",
                "repo": "barn",
                "kind": "run",
                "status": "running",
                "night": "20251201-010101",
                "launched": "2026-01-01T01:00:00+00:00"},
            {"id": "s5", "repo": "yard", "kind": "run", "status": "running", "launched": "2026-01-01T01:00:00+00:00"}]
        self.clock = datetime.now(timezone.utc).isoformat()
        begun = {"started": self.clock}
        nights = [
            {**self.night("shop", True), **begun},
            {**self.night("mine", True), **begun},
            # A night a step went on with began before it; the last one of `shed` ended before its step; `yard`'s has just ended.
            {**self.night("barn", True), "run": "20251201-010101", "started": "2025-12-01T01:01:01+00:00"},
            {**self.night("shed", False), "started": "2025-12-31T01:00:00+00:00"},
            {**self.night("yard", False), **begun}]
        shown = self.drive(ONCE_DRIVER, {"conducts": [{**self.conduct("x", True), "steps": steps}], "nights": nights})
        self.assertEqual("", shown["net"])
        cards = {head.split()[0]: head for head in shown["cards"]}
        self.assertEqual(["shop", "mine", "barn", "shed"], [head.split()[0] for head in shown["cards"]])
        for repo, step in (("shop", "s2"), ("barn", "s4"), ("shed", "s3")):
            self.assertRegex(cards[repo], rf"^{repo} {step} · с \d")
        # The day is told of a night of another day alone.
        self.assertRegex(cards["mine"], r"^mine с \d\d:\d\d$")
        self.assertRegex(cards["barn"], r"^barn s4 · с \d\d\.12, \d\d:\d\d$")
        self.assertRegex(shown["since"][2], r"^Ночь начата \d\d\.12\.2025, \d\d:\d\d$")
        # One whose state does not say when it began has no time and no tooltip.
        for started in ({"started": None}, {}):
            night = {**self.night("shop", True), **started}
            told = self.drive(ONCE_DRIVER, {"conducts": [{**self.conduct("x", True), **started}], "nights": [night]})
            self.assertEqual((["shop "], [""]), (told["cards"], told["since"]))
        # Beside the cards no line tells of a running night, and nothing counts the conductor's plan.
        self.assertEqual([], [line for line in shown["lines"] if "ноч" in line])
        self.assertNotRegex(shown["open"], r"Шаги: |выполнено \d")
        self.assertEqual(["s2", "s3", "s4", "s5", "s1"], re.findall(r"s\d", shown["folded"]))
        self.assertTrue(shown["folded"].startswith("Шаги запуска●"), shown["folded"])

    def test_the_queue_and_the_waits_are_a_line_each_with_what_holds_them_in_the_tooltip(self):
        steps = [
            {"id": "s1", "repo": "shop", "kind": "run", "status": "running"},
            {"id": "s2", "repo": "shop", "kind": "run", "status": "pending", "after": [], "blocked_by": []},
            {
                "id": "s3",
                "repo": "shed",
                "kind": "run",
                "status": "pending",
                "after": ["s5", "s8"],
                "blocked_by": ["Q1", "Q2"]},
            {"id": "s4", "repo": "shed", "kind": "run", "status": "pending", "after": ["s1"]},
            {
                "id": "s5",
                "repo": "shed",
                "kind": "wait",
                "status": "running",
                "cond": {"type": "date", "until": "2026-12-15"}},
            {
                "id": "s6",
                "repo": "barn",
                "kind": "wait",
                "status": "pending",
                "after": ["s4"],
                "cond": {"type": "date", "until": "2026-12-16"}},
            {
                "id": "s7",
                "repo": "barn",
                "kind": "wait",
                "status": "running",
                "cond": {"type": "pr-merged", "number": 7, "until": "2026-12-17"}},
            {
                "id": "s8",
                "repo": "barn",
                "kind": "wait",
                "status": "done",
                "cond": {"type": "issue-closed", "number": 8}},
            {"id": "s9", "repo": "barn", "kind": "run", "status": "pending"}]
        run = {
            **self.conduct("x", True),
            "steps": steps,
            "questions": [{"id": "Q1", "text": "?", "answer": None}, {"id": "Q2", "text": "?", "answer": "yes"}]}
        shown = self.drive(ONCE_DRIVER, {"conducts": [run], "nights": [self.night("shop", True)]})
        self.assertEqual(
            [
                [
                    "в очереди: shop, shed, barn",
                    [
                        "s2 ждёт конца ночи shop (s1)",
                        "s3 ждёт 15.12.2026, 00:00 (s5), ответа на Q1\ns4 ждёт конца ночи shop (s1)",
                        "s9 ждёт своей очереди"]],
                [
                    "ждут даты: shed 15.12.2026, 00:00, barn 16.12.2026, 00:00",
                    ["s5 ждёт 15.12.2026, 00:00", "s6 ждёт конца ночи shed (s4), затем 16.12.2026, 00:00"]],
                ["ждут: слияния PR barn#7", ["s7 ждёт слияния PR barn#7, не дольше 17.12.2026, 00:00"]]],
            shown["queue"])
        # They stand under the cards.
        self.assertLess(shown["open"].index("shop task"), shown["open"].index("в очереди"))
        shown = self.drive(ONCE_DRIVER, {"conducts": [self.conduct("x", True)], "nights": []})
        self.assertEqual([], shown["queue"])

    SOURCES = [
        {"name": "shop: список задач", "at": None, "wrong": "", "note": ""},
        {"name": "shop: GitHub", "at": "2026-01-01T01:00:00+00:00", "wrong": "HTTP 502", "note": ""},
        {"name": "shed: обзор оркестратора", "at": None, "wrong": "", "note": "вне открытого запуска"}]

    def test_one_sign_of_the_data_lists_each_source_with_its_age_and_what_is_wrong(self):
        fresh = {"conducts": [], "nights": [], "sources": [self.SOURCES[0], self.SOURCES[2]]}
        good, bad, dead, old = self.drive(
            SIGN_DRIVER,
            [fresh, {**fresh, "sources": self.SOURCES}, None, {"conducts": [], "nights": []}])
        self.assertEqual([False, "данные свежие", "dim"], good[:3])
        self.assertEqual(
            ["✓ shop: список задач: читается при каждом ответе", "✓ shed: обзор оркестратора: вне открытого запуска"],
            [text for _, text in good[3]])
        self.assertEqual([False, "прочитано не всё: 1", "wait"], bad[:3])
        # What is wrong comes first, in amber and never in red.
        self.assertEqual(["wait", "ok", "ok"], [colour for colour, _ in bad[3]])
        self.assertRegex(bad[3][0][1], r"^⚠ shop: GitHub: HTTP 502, прочитано \d+ ч \d+ мин назад$")
        # A server that has gone silent is one more of what is not read, and what it said last is not called fresh.
        self.assertEqual([False, "прочитано не всё: 2", "wait"], dead[:3])
        self.assertIn("⚠ Сервер страницы: не отвечает", [text for _, text in dead[3]])
        # One started before the page was changed names no source.
        self.assertTrue(old[0])

    def test_a_graph_that_was_not_read_is_in_the_sign_only_while_it_is_shown(self):
        shown = self.drive(LEFT_DRIVER, {"conducts": [], "nights": [], "sources": [self.SOURCES[0]]})
        fresh = ["log", "данные свежие", ["✓ shop: список задач: читается при каждом ответе"]]
        self.assertEqual(
            [fresh, ["graph", "прочитано не всё: 1", ["⚠ Граф задач: не отвечает", *fresh[2]]], fresh, fresh],
            shown)

    def test_with_nothing_chosen_the_conductors_journal_stands_open(self):
        def night(repo, run, is_open, *groups, conducted=True):
            return {
                "repo": repo,
                "run": run,
                "open": is_open,
                "conducted": conducted,
                "groups": [
                    {
                        "id": gid,
                        "title": gid,
                        "status": "done",
                        "log": log,
                        "launched": f"2026-01-01T{hour:02}:00:00+00:00"} for gid, hour, log in groups]}
        ran = lambda run, is_open, log: {**self.conduct("s", is_open), "run": run, "log": log}
        led = night("shop", "20260103-010101", False, ("A1", 5, True), ("A2", 7, True), ("A3", 9, False))
        lone = night("shed", "20260104-010101", False, ("B1", 1, True), conducted=False)
        late = night("shed", "20260104-010101", True, ("B1", 1, True), conducted=False)
        for name, conducts, nights, key, whose in (
                (
                    "the open run",
                    [ran("20260102-010101", True, True)],
                    [led, late],
                    "conduct/20260102-010101",
                    "оркестратор"),
                (
                    "a night of the owner's",
                    [ran("20260102-010101", False, True)],
                    [led, late],
                    "shed/20260104-010101/B1",
                    "последняя задача: B1"),
                (
                    "a night still open after its conductor's run",
                    [ran("20260102-010101", False, True)],
                    [{**led, "open": True}],
                    "shop/20260103-010101/A2",
                    "последняя задача: A2"),
                (
                    "the newest closed run",
                    [ran("20260102-010101", False, True)],
                    [led],
                    "conduct/20260102-010101",
                    "оркестратор"),
                (
                    "its last task, with no conductor's",
                    [ran("20260102-010101", False, False), ran("20260101-010101", False, True)],
                    [led],
                    "shop/20260103-010101/A2",
                    "последняя задача: A2"),
                ("a closed night", [], [lone, led], "shed/20260104-010101/B1", "последняя задача: B1"),
                ("nothing", [ran("20260102-010101", True, False)], [], None, None)):
            with self.subTest(name):
                shown = self.drive(STAND_DRIVER, {"conducts": conducts, "nights": nights})
                self.assertEqual([key, whose, None], [shown["key"], shown["whose"], shown["chosen"]])
                self.assertEqual("line" if key else "Журналов ещё нет.", shown["log"])

    def test_a_long_title_is_whole_in_its_tooltip(self):
        self.assertEqual(
            ["shop task"],
            self.drive(ONCE_DRIVER, {"conducts": [], "nights": [self.night("shop", True)]})["titles"])

    def item(self, key, **fields):
        return {
            "id": key,
            "title": "Title",
            "what": f"decide {key}",
            "question": "",
            "since": None,
            "day": "",
            "holds": len(fields.get("held", [])),
            "held": [],
            "by_hand": False,
            "steps": 0,
            "tasks": [{"id": key, "severity": "high", "kind": ""}],
            "command": "",
            "url": f"https://example.test/{key.partition('#')[2]}",
            "pr": None,
            **fields}

    def listed(self, *now, dated=()):
        return {"now": now, "dated": dated, "conductor": [], "unsaid": []}

    def yours(self, *now, dated=(), conductor=(), presses=(), tasks=None):
        given = {
            "conducts": [{
                **self.conduct("x", True),
                "questions": [{"id": "Q7", "text": "asked of the owner", "answer": None}]}],
            "nights": [],
            "presses": presses,
            "tasks": tasks or {},
            "yours": {"now": now, "dated": dated, "conductor": conductor, "unsaid": []}}
        return self.drive(YOURS_DRIVER, given)

    def of(self, key, severity, **fields):
        return self.item(key, tasks=[{"id": key, "severity": severity, "kind": ""}], **fields)

    def test_what_waits_is_one_line_with_its_counts_until_it_is_opened(self):
        shown = self.yours(
            self.of("shop#4", "high", held=["shop#8", "shop#9"]),
            self.of("shop#5", "medium", by_hand=True, held=["shop#9"]),
            self.of("shed#6", "high", by_hand=True),
            dated=[self.of("shop#7", "low", day="2027-02-01")],
            presses=["Ждёт вас", "Ждёт вас"])
        self.assertEqual(("ждут вас 3", False, False), tuple(shown[key] for key in ("button", "hidden", "gone")))
        folded, opened, again = shown["states"]
        # What two of them hold is one task.
        self.assertEqual("Ждёт вас: 3 · high 2 · medium 1 · держат 2 задачи · новых 3", folded["line"])
        self.assertEqual(([], []), (folded["rows"], folded["links"]))
        self.assertEqual(("Ждёт вас: 3", ["high 2·medium 1·low 1"]), (opened["line"], opened["tally"]))
        self.assertEqual("Ждёт вас: 3 · high 2 · medium 1 · держат 2 задачи", again["line"])
        self.assertEqual([], again["rows"])

    def test_the_rows_stand_under_a_reason_said_once_what_asks_for_an_answer_first(self):
        by_hand = {"by_hand": True, "what": task_graph.OWNERS_LABELS[task_graph.OWNERS_LABEL]}
        # The gravest first in a reason, and of those as grave the one that holds another.
        shown = self.yours(
            self.of("shop#1", "critical", **by_hand),
            self.of("shop#2", "low", **by_hand),
            self.of("shop#3", "low", held=["shop#9"], **by_hand),
            self.of("shed#4", "low"),
            dated=[self.of("shop#5", "critical", day="2027-02-01")],
            presses=["Ждёт вас", "low"])
        rows = [re.sub(r"<[^>]*>", "", row) for row in shown["states"][1]["rows"]]
        self.assertEqual(
            [
                "Нужен ваш ответ: 1",
                "lowshed #4Title",
                "Сделать самому: 3",
                "criticalshop #1Title",
                "lowshop #3Title",
                "lowshop #2Title",
                "К дате: 1",
                "criticalshop #5Title01.02.2027"],
            rows)
        self.assertEqual([f"https://example.test/{n}" for n in (4, 1, 3, 2, 5)], shown["states"][1]["links"])
        # One severity alone has its own counts.
        self.assertEqual(
            ["Нужен ваш ответ: 1", "Сделать самому: 2"],
            [row for row in shown["states"][2]["rows"] if ": " in row])
        # Of one repository and one reason it says both still, since nothing round the list does.
        alone = self.yours(self.of("shop#1", "high", **by_hand), presses=["Ждёт вас"])["states"][1]["rows"]
        self.assertEqual(["Сделать самому: 1", "highshop <a https://example.test/1>#1</a>Title"], alone)

    def test_a_long_list_is_cut_from_its_end_and_not_by_severity(self):
        shown = self.yours(
            self.of("shop#40", "low"),
            *[self.of(f"shop#{n}", "high", by_hand=True) for n in range(1, 12)],
            presses=["Ждёт вас"])
        rows = shown["states"][1]["rows"]
        self.assertEqual(("Нужен ваш ответ: 1", "Сделать самому: 11", 12), (rows[0], rows[2], len(rows)))

    def test_a_question_asked_now_stands_beside_the_folded_line_until_it_is_answered(self):
        approval = self.item("Q7", question="Q7", title="", url=None, repo="shop", what="Одобрить слияние", tasks=[])
        asked = self.item("shop#4", question="Q2", what="Which one")
        answered = self.listed(self.item("shop#5"))
        shown = self.yours(approval, asked, self.item("shop#5"), presses=["Ждёт вас", "Ждёт вас", answered])
        folded, opened, again, after = shown["states"]
        # What is about no issue has no severity, is in no count of one and goes first.
        beside = ["shop Q7Одобрить слияние", "highshop <a https://example.test/4>#4</a>Which one"]
        self.assertEqual("Ждёт вас: 3 · high 2 · новых 3", folded["line"])
        self.assertEqual((beside, beside, []), (folded["asked"], folded["rows"], folded["tally"]))
        # Opened, they are in the list, and nowhere twice.
        self.assertEqual(([], ["Нужен ваш ответ: 3", *beside]), (opened["asked"], opened["rows"][:3]))
        self.assertEqual((beside, []), (again["asked"], after["asked"]))
        self.assertNotIn("asked of the owner", shown["runs"])

    def test_a_question_of_its_own_is_numbered_by_the_issue_it_is_about_and_not_by_the_gravest(self):
        tasks = [{"id": "shop#4", "severity": "low", "kind": ""}, {"id": "shop#5", "severity": "high", "kind": ""}]
        row, = self.yours(self.item("Q7", question="Q7", what="Which", tasks=tasks, url="https://example.test/4"))["states"][0]["asked"]
        self.assertEqual("highshop <a https://example.test/4>#4</a>Which", row)

    def test_a_severity_left_alone_in_the_open_list_hides_no_question_of_the_folded_one(self):
        asked = [
            self.of("shop#4", "high", question="Q1", what="One"),
            self.of("shop#5", "low", question="Q2", what="Two")]
        opened, alone, folded = self.yours(*asked, presses=["Ждёт вас", "low", "Ждёт вас"])["states"][1:]
        self.assertEqual((3, 2, 2), (len(opened["rows"]), len(alone["rows"]), len(folded["asked"])))

    def test_what_came_since_the_list_was_open_is_marked_and_what_comes_while_it_is_open_is_seen(self):
        four, five, six = (self.item(f"shop#{n}") for n in (4, 5, 6))
        again = {**four, "question": "Q9"}
        shown = self.yours(
            four,
            presses=[
                "Ждёт вас",
                self.listed(four, five),
                "Ждёт вас",
                self.listed(four, five, six),
                self.listed(again, five, six)])
        self.assertEqual(
            ["новых 1", None, None, None, "новых 1", "новых 2"],
            [(re.search(r"новых \d+", state["line"]) or [None])[0] for state in shown["states"]])

    def test_with_nothing_waiting_the_block_is_not_shown_and_a_day_to_come_alone_says_so(self):
        shown = self.yours()
        self.assertEqual((True, True, None), (shown["hidden"], shown["gone"], shown["states"][0]["line"]))
        dated = self.yours(dated=[self.item("shop#5", day="2027-02-01")], presses=["К дате"])
        self.assertEqual((True, False, "К дате: 1"), (dated["hidden"], dated["gone"], dated["states"][0]["line"]))
        self.assertEqual("К дате: 1", dated["states"][1]["rows"][0])
        self.assertEqual("ждёт вас 1", self.yours(self.item("shop#4"))["button"])

    def test_an_opened_row_says_what_is_asked_since_when_what_it_holds_and_the_command_owed(self):
        shown = self.yours(
            self.item(
                "shop#4",
                since="2026-01-20",
                held=["shed#1", "shop#9"],
                question="Q2",
                what="Which one",
                command="! bash /x/a_b.sh",
                pr={"number": 9, "url": "https://example.test/pull/9"}),
            self.item("shop#5", what="<i>decide", steps=2),
            tasks={"shop#9": {"title": "Nine", "url": "https://example.test/9"}},
            presses=["Ждёт вас", "Which one", "Title"])
        asked, plain = shown["after"]["rows"][1:]
        self.assertRegex(
            asked,
            r"^highshop <a https://example\.test/4>#4</a>Which one\d+ днTitleважность high · <a https://example\.test/pull/9>PR #9</a> · Q2 · с 20\.01\.2026 · "
            r"держит 2 задачи: shed#1, <a https://example\.test/9>shop#9</a>! bash /x/a_b\.sh")
        self.assertEqual(
            "highshop <a https://example.test/5>#5</a>Title<i>decideважность high · держит 2 шага запуска",
            plain)
        self.assertEqual(["! bash /x/a_b.sh"], shown["copied"])

    def test_the_headers_button_opens_the_list_from_the_graph(self):
        shown = self.yours(self.item("shop#4"))
        self.assertEqual([True, False, 0], shown["pressed"])
        self.assertEqual((0, 2), tuple(len(state["rows"]) for state in (shown["states"][0], shown["after"])))

    def test_what_the_conductor_has_let_stand_too_long_is_told_by_its_run_and_not_in_the_list(self):
        back = {"repo": "shop", "number": 8, "why": "runner: x", "minutes": 45, "late": True}
        shown = self.yours(conductor=[back, {**back, "number": 9, "minutes": 3, "late": False}])
        self.assertIn("Оркестратор долго не отвечает: shop#8 (45 мин)", shown["runs"])
        self.assertNotIn("shop#9", shown["runs"])
        self.assertTrue(shown["gone"])

    def test_a_server_not_yet_restarted_gives_no_number_of_what_waits(self):
        self.assertTrue(self.drive(YOURS_DRIVER, {"conducts": [], "nights": []})["hidden"])

    def test_a_task_says_how_long_it_has_been_quiet_and_marks_one_that_may_hang(self):
        ago = lambda minutes: time.time() - minutes * 60
        groups = [{"id": f"A{i}", "title": f"A{i}", "status": "running", "alive": True, "activity": ago(minutes)}
                  for i, minutes in enumerate((2, 14.7, 45))] + [{"id": "A9", "title": "A9", "status": "done"}]
        runs = [{**self.conduct("x", True), "activity": ago(150)}]
        shown = self.drive(QUIET_DRIVER, {"conducts": runs, "nights": [{**self.night("shop", True), "groups": groups}]})
        # The conductor waits on its steps and on the owner in silence, so its age is never marked; what reads as 15
        # minutes is marked as 15 minutes.
        self.assertEqual(
            [
                ["dim", "ответ 2 ч 30 мин назад"],
                ["dim", "ответ 2 мин назад"],
                ["wait", "⚠ ответ 15 мин назад"],
                ["wait", "⚠ ответ 45 мин назад"]],
            shown)

    def test_a_night_from_a_server_not_yet_restarted_is_shown(self):
        # The page is read from disk at each load, and the server that answers it may be an older one.
        shown = self.drive(LIST_DRIVER, {"conducts": [self.conduct("x", True)], "nights": [self.night("shop", True)]})
        self.assertEqual("", shown["net"])
        self.assertIn("shop task", shown["open"])

    def test_a_log_goes_with_its_task(self):
        held, gone = ["x", "line", 1], [None, "Журналов ещё нет.", 0]
        shown = self.drive(SETTLE_DRIVER, {"conducts": [], "nights": []})
        # One answer without the task may be a file the server met half-written; the second in a row is not.
        self.assertEqual([held, held, held, held, held, gone], shown[:6])
        self.assertEqual([held, "true", held, gone, "false", gone], shown[6:])

    def test_a_wait_says_what_it_waits_for(self):
        from conduct_board import CONDITIONS
        steps = [{
            "id": f"s{i}",
            "repo": "shop",
            "kind": "wait",
            "status": "running",
            "cond": {"type": kind, "number": 7, "until": "2026-12-15"}} for i, kind in enumerate(CONDITIONS)]
        steps += [
            {
                "id": "later",
                "repo": "shop",
                "kind": "wait",
                "status": "pending",
                "cond": {"type": "issue-closed", "number": 8}},
            {"id": "odd", "repo": "shop", "kind": "wait", "status": "running", "cond": {"type": "new"}}]
        text = self.drive(ONCE_DRIVER, {"conducts": [{**self.conduct("x", True), "steps": steps}], "nights": []})["folded"]
        for i, kind in enumerate(CONDITIONS):
            self.assertRegex(text, rf"⏳ s{i} ждёт \S", kind)
        self.assertIn("ждёт закрытия shop#7 (не дольше 15.12.2026, 00:00)", text)
        self.assertIn("○ later ожидание закрытия shop#8 — в очереди", text)
        self.assertIn("odd shop ожидание — идёт", text)

    def test_the_width_of_the_list_is_set_by_hand_and_kept(self):
        first, idle, dragged, far, key, reset = self.drive(WIDTH_DRIVER, {"side": "400"})
        self.assertEqual(("400px", ["400px", 400, None]), (first, idle))
        self.assertEqual(["500px", 500, None], dragged)
        # What is kept is the width the window allowed, not where the pointer went.
        self.assertEqual(680, far[1])
        self.assertEqual(["660px", 660, None], key)
        self.assertEqual([None, None, None], reset)

    def test_a_kept_width_that_is_no_number_is_passed_over(self):
        for side in (None, "wide"):
            self.assertIsNone(self.drive(WIDTH_DRIVER, {"side": side})[0])

    def test_the_newest_entry_is_on_top_and_a_reader_below_keeps_the_place(self):
        shown = self.drive(
            LOG_DRIVER,
            [
                {"texts": ["a", "b"], "follow": True, "top": 0, "reset": True},
                {"texts": ["c", "d"], "follow": True, "top": 5},
                {"texts": ["e"], "follow": False, "top": 150}])
        self.assertEqual([[["b", "a"], 0], [["d", "c", "b", "a"], 0], [["e", "d", "c", "b", "a"], 250]], shown)

    def test_a_log_that_starts_over_opens_at_its_newest_entry(self):
        # A long log comes in several answers, and only the first of them starts it over.
        first = {"texts": ["a", "b"], "follow": False, "top": 150, "reset": True}
        shown = self.drive(LOG_DRIVER, [first, {"texts": ["c"], "top": 0}])
        self.assertEqual([[["b", "a"], 0], [["c", "b", "a"], 0]], shown)


class SentTests(unittest.TestCase):
    def test_threads_that_send_at_once_leave_the_graph_as_it_was(self):
        own, waits = task_graph._nodes, {f"shop#{n}": [] for n in range(1, 5)}
        self.addCleanup(setattr, task_graph, "_nodes", own)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda _: sent(waits), range(400)))
        self.assertIs(own, task_graph._nodes)


# `sent` patches a function of the module, and two patches undone out of turn leave one of them in place for good.
SENDING = threading.Lock()


def sent(waits, names=("shop", "shed"), **more):
    """What the server sends for these tasks, {id: what it waits on}, with `more` fields by id."""
    repos = [task_graph.Repo(name, f"own/{name}", None) for name in names]
    with SENDING, mock.patch.object(
        task_graph,
        "_nodes",
        side_effect=lambda repo, *_: [
                {
                    "id": key,
                    "repo": repo.name,
                    "number": int(key.split("#")[1]),
                    "title": f"title {key}",
                    "state": "ready",
                    "why": "",
                    "reason": "",
                    "new": False,
                    "url": None,
                    "log": None,
                    "severity": None,
                    "group": None,
                    "waits": held,
                    **{"part": task_graph.part(more.get(key, {}).get("state", "ready"))},
                    **more.get(key, {})} for key, held in waits.items() if key.split("#")[0] == repo.name]
    ):
        for repo in repos:
            repo.tasks = task_graph.Tasks()
        return json.loads(json.dumps(task_graph.build(repos, None)))


# A hundred tasks in seven repositories: how many of each state every one holds, in the order they are numbered.
CROWD = {
    "alpha": "work:1 ready:3 waits:2 owner:1 paused:4 tracking:3",
    "bravo-backend": "work:2 ready:6 owner:2 paused:14 tracking:2",
    "charlie-frontend": "error:1 waits:2 conductor:1 paused:11",
    "delta": "work:1 waits:2 paused:1 tracking:1",
    "echo-warehouse-backend": "work:2 error:1 ready:4 owner:2 waits:8 date:2 files:1 main:1 unplaced:1 answered:1 paused:3",
    "foxtrot": "ready:1 waits:9 paused:2",
    "golf": "ready:1 paused:1"}
# A waiting task of these repositories waits on one a little before it, and these wait across repositories.
CHAINS = ("alpha", "echo-warehouse-backend", "foxtrot")
ACROSS = {
    "foxtrot#103": "echo-warehouse-backend#110",
    "foxtrot#107": "echo-warehouse-backend#113",
    "alpha#106": "bravo-backend#104",
    "charlie-frontend#102": "alpha#103",
    "delta#103": "echo-warehouse-backend#108",
    "echo-warehouse-backend#120": "golf#101"}
TITLE = "Keep the reservation of a parcel while its delivery slot is being moved to another courier"


def crowd():
    waits, more = {}, {}
    for name, held in CROWD.items():
        states = [state for each in held.split() for state in [each.split(":")[0]] * int(each.split(":")[1])]
        for n, state in enumerate(states, 101):
            key = f"{name}#{n}"
            waits[key] = [f"{name}#{n - 1 - n % 3}"] if name in CHAINS and state == "waits" else []
            waits[key] += [ACROSS[key]] if key in ACROSS else []
            more[key] = {
                **({"state": "waits", "part": state} if state in task_graph.WAITING.values() else {"state": state}),
                "title": f"{TITLE[n % 7 * 5:]} {n}",
                "new": state in ("ready", "waits", "owner") and n % 3 > 0}
    return sent(waits, tuple(CROWD), **more)


class GraphPageTests(ScriptCase):
    graph = staticmethod(sent)

    def test_a_task_stays_where_it_stands_while_it_can(self):
        first = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shop#3": ["shop#2"], "shop#4": []})
        # One is paused, so its wait is gone from the list; one closed; one is new; and one now waits on a lower task.
        second = self.graph(
            {"shop#2": [], "shop#3": ["shop#2"], "shop#4": ["shop#3"], "shop#5": []},
            **{"shop#2": {"state": "paused"}})
        before, after, again = self.drive(PLACE_DRIVER, [first, second, second])
        self.assertEqual([0, 1, 2, -2], [before[f"shop#{n}"][0] for n in (1, 2, 3, 4)])
        self.assertEqual(
            [before["shop#2"], before["shop#3"], 3],
            [after["shop#2"], after["shop#3"], after["shop#4"][0]])
        self.assertEqual(["shop#2", "shop#3", "shop#4", "shop#5"], sorted(after))
        self.assertEqual(after, again)
        for places in (before, after):
            self.assertEqual(len(places), len({tuple(place) for place in places.values()}))

    def test_the_first_view_of_a_hundred_tasks_has_nothing_over_anything(self):
        graph = crowd()
        self.assertEqual((100, 7), (len(graph["nodes"]), len(graph["repos"])))
        # What a 1920x1080 and a 3840x2160 window leave the scene beside the card, the filters and the legend.
        sizes = [[1580, 855], [3500, 2010]]
        for flat in (False, True):
            for size, view in zip(sizes, self.drive(VIEW_DRIVER, {"graph": graph, "sizes": sizes, "flat": flat})):
                with self.subTest(flat=flat, size=size):
                    self.clear(view, size)

    def test_a_turned_view_leaves_out_a_label_that_would_lie_on_something(self):
        for view in self.drive(VIEW_DRIVER, {"graph": crowd(), "sizes": [[1580, 855]], "turn": [0.7, -0.35]}):
            named = [(task, box) for task, _, *box in view["labels"] if task]
            marks = [(None, [x - r, y - r, x + r, y + r]) for *_, x, y, r in view["marks"]]
            self.assertGreater(len(named), 5)
            self.assertEqual(
                [],
                [(a, b) for n, (a, one) in enumerate(named) for b, other in marks + named[:n]
                 if not self.apart(one, other)])

    def test_every_task_is_named_once_the_view_is_near(self):
        view, = self.drive(VIEW_DRIVER, {"graph": crowd(), "sizes": [[1580, 855]], "turn": [0, 0], "near": 0.3})
        self.assertEqual({key for key, *_ in view["marks"]}, {task for task, *_ in view["labels"] if task})

    def test_a_tie_between_far_shelves_goes_round_the_islands_between(self):
        view, = self.drive(VIEW_DRIVER, {"graph": crowd(), "sizes": [[560, 2400]], "flat": True})
        self.assertGreater(len({round(min(y for _, y in shape)) for _, shape in view["islands"]}), 3)
        self.led_round(view)

    @staticmethod
    def apart(a, b):
        return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]

    def led_round(self, view):
        shapes = dict(view["islands"])
        for start, end, way in view["routes"]:
            for (ax, ay), (bx, by) in zip(way, way[1:]):
                for step in range(1, 20):
                    at = ax + (bx - ax) * step / 20, ay + (by - ay) * step / 20
                    self.assertEqual(
                        [],
                        [name for name, shape in shapes.items() if self.within(shape, *at, -1)],
                        (start, end))

    def clear(self, view, size):
        named = [(task or name, box) for task, name, *box in view["labels"]]
        marks = [(key, [x - r, y - r, x + r, y + r]) for key, _, _, x, y, r in view["marks"]]
        things = named + [(f"mark {key}", box) for key, box in marks]
        self.assertEqual(
            [],
            [(a, b) for n, (a, one) in enumerate(things) for b, other in things[:n] if not self.apart(one, other)])
        self.assertTrue(view["clicked"])
        loud = {key for key, _, state, *_ in view["marks"] if state in ("work", "error", "owner", "ready")}
        self.assertEqual(loud | set(CROWD), {key for key, _ in named})
        self.assertEqual(
            sum(state != "tracking" for states in CROWD.values() for each in states.split()
                for state in [each.split(":")[0]] * int(each.split(":")[1])),
            len(marks))
        shapes = dict(view["islands"])
        for name, shape in shapes.items():
            held = [box for key, box in things if key.removeprefix("mark ").split("#")[0] == name]
            for left, top, right, bottom in held:
                for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
                    self.assertTrue(self.within(shape, x, y), (name, x, y))
            # The strip at the right is the camera's buttons'.
            self.assertTrue(all(0 <= x <= size[0] - 40 and 0 <= y <= size[1] for x, y in shape), name)
            for other in shapes.keys() - {name}:
                self.assertTrue(self.parted(shape, shapes[other]), (name, other))
        spread = [max(at[n] for shape in shapes.values() for at in shape) - min(at[n] for shape in shapes.values() for at in shape) for n in (
            0,
            1)]
        self.assertGreater(max(spread[0] / size[0], spread[1] / size[1]), 0.95)
        self.led_round(view)

    @staticmethod
    def sides(shape):
        return list(zip(shape, [*shape[1:], shape[0]]))

    def within(self, shape, x, y, slack=0.5):
        """Whether the point is inside the convex outline, or out of it by no more than `slack`."""
        def out(a, b):
            long = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 or 1
            return ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / long
        found = [out(a, b) for a, b in self.sides(shape)]
        return min(found) >= -slack or max(found) <= slack

    def parted(self, one, other):
        """Whether some side of either convex outline has the other wholly beyond it."""
        for shape, far in ((one, other), (other, one)):
            for (ax, ay), (bx, by) in self.sides(shape):
                def side(at):
                    return (bx - ax) * (at[1] - ay) - (by - ay) * (at[0] - ax)
                own = max((side(at) for at in shape), key=abs)
                if own and all(side(at) * own < 0 for at in far):
                    return True
        return False

    def test_neither_a_scene_of_another_height_nor_the_flat_view_moves_a_task(self):
        full, less = (self.graph({f"shop#{n}": [] for n in range(first, 9)}) for first in (1, 2))
        seen = self.drive(SEATS_DRIVER, [full, less])
        self.assertEqual([seen["refreshed"]] * 2, [seen["lower"], seen["flat"]])
        # A task has closed, so a new window lays the rest out where they would not stand yet.
        self.assertNotEqual(seen["refreshed"][0], seen["resized"][0])
        self.assertEqual([True] * 4, [fitted for _, fitted in seen.values()])

    def test_a_state_has_one_colour_and_one_sign_everywhere(self):
        near, states = self.drive(COLOUR_DRIVER, crowd())
        # Where the tasks can be read an island says how many it has, and nothing by state.
        self.assertEqual(
            sorted(f"задач {sum(int(each.split(':')[1]) for each in held.split())}" for held in CROWD.values()),
            sorted(near))
        for shown in states:
            with self.subTest(shown["state"]):
                told, colour = f"{shown['sign']} {shown['word']}", shown["colour"]
                name, count = shown["named"]
                self.assertEqual([f"{shown['sign']} {name} {count}", True, True], shown["chip"])
                self.assertIn(told, shown["card"])
                self.assertEqual({colour}, set(shown["marks"]))
                # A far island says what can start, what is in work and what is tracked by the signs of the marks.
                self.assertEqual(
                    {colour} if shown["state"] in ("ready", "work", "tracking") else set(),
                    set(shown["counts"]))

    def test_the_filters_are_set_one_by_one_alone_and_back(self):
        graph = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []}, **{"shop#2": {"state": "waits"}})
        seen = self.drive(FILTER_DRIVER, graph)
        waits = {*task_graph.WAITING.values(), "tasks"}
        states = sorted({*task_graph.STATES.values(), "work", "error"} - {"waits"} | waits)
        opened = [["tracking"], [], False, None, None]
        rest = [state for state in states if state != "tasks"]
        self.assertEqual(
            [opened, [rest, *opened[1:]], [[], *opened[1:]]],
            [seen[name] for name in ("first", "alone", "again")])
        self.assertEqual([*["true"] * 14, "false"], seen["pressed"])
        self.assertEqual("false", seen["let"])
        # The way back is there only while there is something to go back from, and says how much is hidden.
        self.assertEqual(
            [[True, ""], [False, "скрыто 2 из 3"], [True, ""]],
            [seen[name] for name in ("untouched", "sifted", "returned")])
        self.assertEqual([["shed"], ["shed", "shop"], opened], [seen["one"][1], seen["bare"][1], seen["reset"]])

    def test_a_filter_that_hides_the_chosen_task_lets_it_go(self):
        graph = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []}, **{"shed#1": {"state": "owner"}})
        seen = self.drive(FILTER_DRIVER, graph)
        self.assertEqual(["shop#1", None, True], [seen["chosen"][4], seen["hidden"][4], seen["faint"]])
        # One the search or a card names is shown, whatever hides it.
        self.assertEqual(
            [[["tracking"], [], False, None, "shop#1"], [["tracking"], [], False, None, "shed#1"]],
            [seen["sought"], seen["beyond"]])

    def test_the_flat_view_and_the_open_help_are_kept_and_an_empty_island_is_a_line(self):
        graph = self.graph({"shop#1": []})
        first, flat, kept, old, bare, islands = self.drive(KEPT_DRIVER, graph)
        kept = json.loads(kept)
        self.assertEqual([[False, True, True], [True, 0, True], True, True], [first, flat, kept["flat"], kept["help"]])
        # The key of its own this had before there was one record goes into it.
        self.assertIsNone(old)
        self.assertEqual(["shed: открытых задач нет", ["shop"]], [bare, islands])
        graph["repos"][1]["unread"] = "HTTP 502"
        self.assertEqual("shed: открытых задач нетshed: ⚠ PR не прочитаны", self.drive(KEPT_DRIVER, graph)[4])
        self.assertTrue(self.drive(KEPT_DRIVER, {**graph, "flat": True})[0][0])

    def test_the_camera_turns_moves_and_zooms_to_the_pointer(self):
        shown = self.drive(CAMERA_DRIVER, self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []}))
        self.assertEqual(
            {
                "inside": True,
                "zoomed": True,
                "clicked": "shop#1",
                "turned": True,
                "kept": "shop#1",
                "moved": True,
                "same": True,
                "cleared": None,
                "whole": True,
                "lies": True},
            shown)

    def test_a_moved_view_keeps_the_graph_in_the_window_as_the_backlog_and_the_window_change(self):
        # Islands grow, shrink, come and go, so the shelves are packed anew at each step.
        steps = [self.graph(
            {f"{name}#{n}": [] for k, name in enumerate(("shop", "shed", "yard", "barn"))
             for n in range(1, 2 + (step * (7 + 4 * k) + 5 * k) % 23) if (step + k) % 5},
            ("shop", "shed", "yard", "barn"))
                 for step in range(21)]
        for flat in (False, True):
            for act in ("out", "in", "shoved") if flat else ("turned", "out", "in", "shoved", "turned and shoved"):
                with self.subTest(flat=flat, act=act):
                    seen = self.drive(STAY_DRIVER, {"steps": steps, "act": act, "flat": flat})
                    self.assertEqual((23, True), (len(seen), all(kept for _, kept in seen)))
                    self.assertGreaterEqual(min(part for part, _ in seen[1:]), 1 if act in ("turned", "out") else 0.75)

    def test_a_view_brought_near_stays_over_its_island_in_a_window_of_another_size(self):
        few, many = (self.graph({"shed#1": [], **{f"shop#{n}": [] for n in range(1, last)}}) for last in (3, 90))
        self.assertEqual([[5, 3], [5, 3]], self.drive(NEAR_DRIVER, [few, many]))

    def test_a_view_brought_back_from_afar_is_not_near_once_it_fills_the_window(self):
        few, more = (self.graph({"shed#1": [], **{f"shop#{n}": [] for n in range(1, last)}}) for last in (30, 34))
        self.assertEqual([True, True, False, False], self.drive(BACK_DRIVER, [few, more]))

    def test_what_a_drag_does_stays_in_sight_while_a_task_is_chosen(self):
        page = whole()
        self.assertLess(page.index('<div id="scene">'), page.index('<div id="how"'))
        self.assertLess(page.index('<div id="how"'), page.index('<aside id="card"'))
        self.assertEqual(["двигает", "вращает"], re.findall("двигает|вращает", self.drive(HOW_DRIVER, {})[0]))
        self.assertEqual(["двигает"], re.findall("двигает|вращает", self.drive(HOW_DRIVER, {"flat": True})[0]))

    def test_an_island_that_outgrows_its_room_leaves_the_camera_over_the_same_one(self):
        few, many = (self.graph({"shed#1": [], **{f"shop#{n}": [] for n in range(1, last)}}) for last in (3, 90))
        self.assertEqual([True, 5, 3, 1, 321], self.drive(GROW_DRIVER, [few, many]))

    def test_one_unread_list_loses_neither_the_choice_nor_the_places(self):
        full = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []})
        gone, blind = self.graph({"shed#1": []}), self.graph({"shed#1": []})
        blind["repos"][0]["error"] = "список задач не читается"
        first, unread, again, closed = self.drive(BLINK_DRIVER, [full, blind, full, gone])
        self.assertEqual("shop#2", first[0])
        self.assertEqual([first, first], [unread, again])
        self.assertEqual([None, None, None], closed)
        # A sync that comes while the list is unread has no place among those kept, and is given one.
        late = self.graph({"shop#2": [], "shed#1": []}, **{"shop#2": {"sync": True}})
        late["repos"][0]["error"] = "список задач не читается"
        self.assertIsNotNone(self.drive(BLINK_DRIVER, [self.graph({"shop#1": []}), late])[1][2])

    def test_the_card_names_both_ends_of_a_tie(self):
        graph = self.graph(
            {"shop#1": [], "shop#2": ["shop#1"], "shed#1": ["shop#2"], "shop#3": [], "shop#4": ["shop#4"]},
            **{
                "shop#3": {"state": "tracking"},
                "shed#1": {"new": True, "state": "waits", "why": "ждёт own/shop#2"},
                "shop#2": {"state": "error", "reason": "CI is red"}})
        shown = self.drive(CARD_DRIVER, graph)
        cards = shown["cards"]
        self.assertIn("Держитshed#1 title shed#1", cards["shop#2"])
        self.assertIn("Ждётshop#2 title shop#2", cards["shed#1"])
        self.assertIn("Новая", cards["shed#1"])
        self.assertIn("✗ остановленаCI is red", cards["shop#2"])
        self.assertIn("Зависят от неё: 2 — уровень 1: 1, уровень 2: 1", cards["shop#1"])
        self.assertIn("ждёт саму себя", cards["shop#4"])
        everything = {"shop#1", "shop#2", "shop#4", "shed#1"}
        self.assertEqual(
            [everything, everything | {"shop#3"}, {"shed#1"}, everything - {"shop#4"}, everything - {"shed#1"}],
            [set(shown[k]) for k in ("all", "tracking", "fresh", "chained", "shop")])


    def test_a_task_held_by_a_group_has_a_line_of_its_own_until_the_group_ends(self):
        ties = {"shop#1": [], "shop#2": [], "shop#3": ["shop#1"]}
        held = {"state": "waits", "why": "держит L17: 4 общих файла или больше", "held": ["shop#1"]}
        # The second holder is one the list has lost since `wake` judged it.
        more = {"shop#1": {"state": "work"}, "shop#3": {"state": "waits"}}
        seen = self.drive(
            HOLD_DRIVER,
            {
                "held": self.graph(ties, **more, **{"shop#2": {**held, "held": ["shop#1", "shop#9"]}}),
                "ended": self.graph(ties, **more, **{"shop#2": {"held": []}}),
                "old": self.graph(ties, **more)})
        chain, hold = ["shop#1", "shop#3", False], ["shop#1", "shop#2", True]
        self.assertEqual([[*chain, "var(--dim)"], [*hold, "var(--dim)"]], seen["held"]["lines"])
        self.assertEqual([[*chain, "var(--text)"], [*hold, "var(--text)"]], seen["held"]["lit"])
        for name in ("ended", "old"):
            self.assertEqual([[*chain, "var(--dim)"]], seen[name]["lines"], name)
            self.assertNotRegex("".join(seen[name]["cards"].values()), "групп[аы]", name)
        # It is no dependency: the held task stays among those tied to none, and counts in no chain.
        self.assertEqual({"shop#1": 0, "shop#3": 1}, {k: v for k, v in seen["held"]["bands"].items() if k != "shop#2"})
        self.assertLess(seen["held"]["bands"]["shop#2"], 0)
        cards = seen["held"]["cards"]
        self.assertIn("держит L17: 4 общих файла или больше", cards["shop#2"])
        self.assertIn("Её держит группа задач#1 title shop#1", cards["shop#2"])
        self.assertIn("Ждут, пока закончит её группа#2 title shop#2", cards["shop#1"])
        self.assertIn("Зависят от неё: 1 ", cards["shop#1"])
        self.assertEqual("shop#1", seen["chose"])
        self.assertIn("не раньше, чем эта группа закончит", seen["signs"])

    def test_a_sync_is_square_and_dependabots_pull_requests_are_a_number_with_a_list(self):
        graph = self.graph(
            {"shop#7": [], "shop#90": ["shop#7"], "shed#1": []},
            **{"shop#90": {
                "sync": True,
                "state": "waits",
                "note": "Приносит коммит harness abc1234",
                "url": "https://github.com/own/shop/pull/90"}})
        graph["repos"][0].update(bumps=[{
            "number": n,
            "title": f"bump {n}",
            "url": f"https://github.com/own/shop/pull/{n}",
            "issue": issue,
            "work": issue == 7} for n, issue in ((30, 7), (31, None))])
        graph["repos"][1]["unread"] = "HTTP 502"
        seen = self.drive(SYNC_DRIVER, graph)
        self.assertIn("■ 1", seen["text"])
        # The other marks are round.
        self.assertEqual(1, seen["squares"])
        self.assertIn("⇡ 2", seen["text"])
        self.assertIn("⚠ PR не прочитаны", seen["text"])
        # Why is for the sign of the data to say.
        self.assertNotIn("HTTP 502", seen["bare"])
        self.assertIn("⇡ — число над островом", seen["signs"])
        self.assertIn("#30 bump 30 ● в работе задача #7#31 bump 31", seen["list"])
        self.assertIn("<a https://github.com/own/shop/pull/31>", seen["links"])
        self.assertIn("Приносит коммит harness abc1234", seen["card"])
        self.assertIn("Pull request на GitHub", seen["card"])
        every = ["shop#7", "shop#90", "shed#1"]
        self.assertEqual(["■ Синхронизации 1", "true", every], [*seen["first"][:2], seen["first"][3]])
        self.assertIn("приносит новый harness", seen["first"][2])
        self.assertEqual([["shop#7", "shed#1"], None], seen["hidden"])
        self.assertEqual([every, every], [seen["sought"], seen["reset"]])

    def test_what_github_answers_after_the_first_view_has_room_over_its_island(self):
        first, late = (self.graph(
            {f"shop#{n}": [] for n in range(1, 6)},
            **{f"shop#{n}": {"state": state} for n, state in enumerate(("work", "error", "owner", "waits", "ready"), 1)})
                       for _ in range(2))
        late["repos"][0].update(
            unread="HTTP 502",
            bumps=[{"number": 30, "title": "bump", "url": "u", "issue": None, "work": False}])
        before, after = self.drive(LATE_DRIVER, [first, late])
        self.assertEqual([[0, []], [1, ["⇡ 1", "⚠ PR не прочитаны"]]], [before[:2], after[:2]])
        self.assertEqual(before[2], after[2])
        # They stand beside a task list that cannot be read, on the narrowest island too.
        told = ["⚠ список не прочитан", *after[1]]
        for few in (first, self.graph({"shop#1": []})):
            blind = {
                **late,
                "nodes": [],
                "repos": [{**late["repos"][0], "error": "список задач не читается"}, late["repos"][1]]}
            seated, unread = self.drive(LATE_DRIVER, [few, blind])
            self.assertEqual([1, told, seated[2]], unread)

    def test_an_island_is_red_for_its_main_or_a_failed_sync_and_for_nothing_unread(self):
        graph = lambda **state: self.graph(
            {"shop#1": [], "shop#90": [], "shed#1": []},
            **{"shop#90": {"sync": True, "state": "ready", **state}})
        plain, failed, red, unread, outside = (graph() for _ in range(5))
        failed = graph(state="error")
        red["repos"][0]["red"] = [{"id": "shop#1", "title": "main is red", "url": None, "ready": 1}]
        unread["repos"][0].update(error="список задач не читается", unread="HTTP 502", outside=False)
        outside["repos"][0].update(error="список задач не читается", unread="HTTP 502", outside=True)
        line, bad, dim, wait = (f"var(--{name})" for name in ("line", "bad", "dim", "wait"))
        shown = self.drive(EDGE_DRIVER, [plain, failed, red, unread, outside])
        self.assertEqual(
            [[line, line], [bad, line], [bad, line], [line, line], [line, line]],
            [each["edges"] for each in shown])
        # An unread source is an amber mark at its island, and one outside the run is dim with its island's name.
        self.assertEqual(
            [
                [],
                [],
                [],
                [["⚠ список не прочитан", wait], ["⚠ PR не прочитаны", wait]],
                [["⚠ список не прочитан", dim], ["⚠ PR не прочитаны", dim]]],
            [each["marks"] for each in shown])
        self.assertEqual(["var(--text)"] * 4 + [dim], [each["name"] for each in shown])

    def test_how_the_last_night_ended_is_a_line_of_the_card_and_not_its_state(self):
        told = "Последняя ночь: часть сделана: сервер; осталось: страница"
        cards = self.drive(CARD_DRIVER, self.graph({"shop#1": [], "shop#2": []}, **{"shop#1": {"last": told}}))["cards"]
        self.assertIn("▸ готова", cards["shop#1"])
        self.assertIn(told, cards["shop#1"])
        self.assertNotIn("Последняя ночь", cards["shop#2"])


class MarkdownTests(ScriptCase):
    def rows(self, *entries):
        return self.drive(DRIVER, entries)

    def shows(self, cases):
        rows = self.rows(*({"kind": "say", "text": text} for text in cases))
        for (text, body), row in zip(cases.items(), rows, strict=True):
            with self.subTest(text):
                self.assertEqual(f"<div>{body}</div>", row["body"])

    def test_blocks(self):
        self.shows({
            "## Use F#": "<h4>Use F#</h4>",
            "# closed ##\ntext": "<h3>closed</h3><p>text</p>",
            "a\n---\nb": "<p>a</p><hr></hr><p>b</p>",
            "> q\n> - i": "<blockquote><p>q</p><ul><li><p>i</p></li></ul></blockquote>",
            "- a\n  - b\n\n  c\n- d":
                "<ul><li><p>a</p><ul><li><p>b</p></li></ul><p>c</p></li><li><p>d</p></li></ul>",
            "1. x\n\n\n2. y\n\n": "<ol><li><p>x</p></li><li><p>y</p></li></ol>",
            "- x\n  ```\n  a\n\n\n  b\n  ```\n\n\nafter": "<ul><li><p>x</p><pre>a\n\n\nb</pre></li></ul><p>after</p>",
            "```py\n# **x**\n```\nafter": "<pre># **x**</pre><p>after</p>",
            "```\ncut off": "<pre>cut off</pre>",
            "| a | b |\n|---|:-:|\n| `x\\|y` | z |\nafter":
                "<table><tr><th>a</th><th>b</th></tr><tr><td><code>x|y</code></td><td>z</td></tr></table><p>after</p>",
        })

    def test_inline(self):
        self.shows({
            "snake_case_name 2*3*4": "<p>snake_case_name 2*3*4</p>",
            "**b `c**` d** *e* ~~f~~": "<p><strong>b <code>c**</code> d</strong> <em>e</em> <del>f</del></p>",
            r"\*a\* \**b** *c\* C:\d\*.py": r"<p>\*a\* \**b** *c\* C:\d\*.py</p>",
            "***both***": "<p><strong><em>both</em></strong></p>",
            "``b`c`` `` `d` `` ` `": "<p><code>b`c</code> <code>`d`</code> <code> </code></p>",
            "see https://a.b/c.": "<p>see <a https://a.b/c>https://a.b/c</a>.</p>",
            "(https://a.b/c_(d)).": "<p>(<a https://a.b/c_(d)>https://a.b/c_(d)</a>).</p>",
            "[x](https://a.b/c_(d))": "<p><a https://a.b/c_(d)>x</a></p>",
            "[`x` y](https://a.b)": "<p><a https://a.b><code>x</code> y</a></p>",
            "[https://a.b](https://c.d)": "<p><a https://c.d>https://a.b</a></p>",
        })

    def test_a_link_goes_to_the_web_only(self):
        for text in ("[a](javascript:x)", "[a](data:text/html,x)", "[a](file:///c:/x)"):
            self.shows({text: f"<p>{text}</p>"})

    def test_a_long_line_is_shown_at_once(self):
        # A pattern that tries every way to divide a run of spaces would still be at it when `rows` gives up.
        third = " " * (shared.CUT // 3)
        self.assertEqual(1, len(self.rows({"kind": "say", "text": f"|\n{third}-{third}x|"})))

    def test_any_nesting_is_shown(self):
        # An entry that throws takes every other entry of its answer with it.
        deep = (
            ">" * shared.CUT,
            "- + " * (shared.CUT // 4) + "x",
            "- " * (shared.CUT // 2) + "x",
            "a" + "*" * shared.CUT + "b",
            "**a " * (shared.CUT // 8) + "a** " * (shared.CUT // 8))
        self.assertEqual(len(deep), len(self.rows(*({"kind": "say", "text": text} for text in deep))))

    def test_the_search_finds_what_is_written_and_what_is_shown(self):
        for kind in ("say", "prompt"):
            found = self.rows({"kind": kind, "text": "First\n**Two** words"})[0]["search"]
            self.assertIn("**two** words", found)
            self.assertIn("first\ntwo words", found)

    def test_a_tools_output_stays_as_it_was(self):
        for kind in ("result", "error", "tool"):
            self.assertIn(
                "<pre># a\n**b**</pre>",
                self.rows({"kind": kind, "tool": "Bash", "text": "# a\n**b**"})[0]["body"])


ALIKE = "точных совпадений нет, показаны похожие"


class SearchTests(ScriptCase):
    """README.md, *What a search finds*, rule by rule."""

    def search(self, *asked):
        """What each query finds after each round of texts it is given."""
        return self.drive(SEARCH_DRIVER, asked)

    def finds(self, *cases):
        """Each case is a query, the texts it finds and those it does not."""
        for (query, found, passed), [got] in zip(cases, self.search(*([q, [*f, *p]] for q, f, p in cases)), strict=True):
            with self.subTest(query):
                self.assertEqual(found, got["all"])

    def test_each_word_is_looked_for_by_itself_and_a_quoted_piece_whole(self):
        self.finds(
            ("panel the", ["the red panel", "panels: the"], ["the red", "a panel"]),
            ('"red panel"', ["the red panel"], ["panel red", "red  panel", "the red penal"]),
            ('"red pa', ["the red panel"], ["pa red"]),
            ('the"red panel"', ["red panel, the"], ["red panel"]),
            ('""', ["anything"], []),
            ("  ", ["anything"], []),
            ("елка ЁЖ", ["Ёлка и еж"], ["ёлка"]),
            ("ёлка", ["елка"], ["палка"]))

    def test_a_word_is_read_in_the_other_layout_both_ways(self):
        self.finds(
            ("ьфшт", ["the main branch"], ["the branch"]),
            ("c,jhrf", ["Сборка упала"], ["тесты"]),
            (",f[f", ["баха"], ["бах"]),
            ("ЬФШТ", ["main"], []),
            ("{jl", ["Ход задач"], ["од"]),
            ("`krf", ["ёлка", "елка"], ["лка"]),
            ('"ьфшт"', ["ьфшт"], ["main"]),
            ("ьфшт c,jhrf", ["сборка main"], ["main", "сборка"]))

    def test_the_other_reading_is_said_only_where_it_alone_found(self):
        cases = [
            ("ьфшт", ["main"], "искали также: main"),
            ("ьфшт", ["main", "ьфшт"], ""),
            ("ьфшт", ["branch"], ""),
            ("main", ["main"], ""),
            ("ьфшт c,jhrf", ["main сборка"], "искали также: main, сборка"),
            ("cjhrf", ["сборка"], f"{ALIKE} · искали также: сорка")]
        for (query, texts, said), [got] in zip(cases, self.search(*([q, t] for q, t, _ in cases)), strict=True):
            with self.subTest(query, texts=texts):
                self.assertEqual(said, got["said"])

    def test_a_similar_one_is_shown_only_where_nothing_is_exact(self):
        exact, other, similar, none = self.search(
            ["search", ["search", "saerch"]],
            ["c,jhrf", ["сборка", "сбрка", "cbjhrx"]],
            ["search", ["saerch", "a serch", "church"]],
            ["search", ["church"]])
        self.assertEqual((["search"], ""), (exact[0]["all"], exact[0]["said"]))
        self.assertEqual(["сборка"], other[0]["all"])
        self.assertEqual((["saerch", "a serch"], ALIKE), (similar[0]["all"], similar[0]["said"]))
        self.assertEqual(([], ""), (none[0]["all"], none[0]["said"]))
        # One that is exact and comes later puts the similar away, and similar ones after it stay out.
        [rounds] = self.search(["search", ["saerch"], ["serch"], ["search"], ["saerch"]])
        self.assertEqual([["saerch"], ["saerch", "serch"], ["search"], ["search"]], [each["all"] for each in rounds])
        self.assertEqual([ALIKE, ALIKE, "", ""], [each["said"] for each in rounds])

    def test_beside_a_similar_word_any_other_may_be_similar_but_one_that_never_is(self):
        self.finds(
            ("panel serach", ["panel search", "pnael search"], ["panel church"]),
            ("main serach", ["main search"], ["mian search", "main church"]),
            ('serach "red panel"', ["search red panel"], ["search red penal"]))

    def test_a_short_word_or_one_with_a_digit_or_a_sign_is_never_similar(self):
        self.finds(
            ("mian", [], ["main"]),
            ("mainn", ["main"], ["mein"]),
            ("#199", [], ["#198"]),
            ("#14099", [], ["#14098"]),
            *((f"sear{sign}ch", [], ["search", f"saer{sign}ch"]) for sign in "1#/\\_."),
            ("abcdeff", [], ["abcde1f", "4abcdef"]),
            ("фисвуаа", [], ["abcde1f"]),
            ("ьфштюзн", ["main.py"], ["main.pu"]),
            # A dot in the other reading alone leaves the word's own as it is.
            ("клчюи", ["ключи"], ["rkxb."]),
            ("main.py", [], ["ьфштюзх"]))

    def test_how_many_edits_a_word_is_forgiven_goes_by_its_length(self):
        self.finds(
            ("vewer", ["viewer"], ["vet"]),
            ("xiexer", [], ["viewer"]),
            ("sandwihc", ["sandwich"], []),
            ("sadnwihc", [], ["sandwich"]),
            ("sadnwihce", ["sandwiches"], []),
            ("xadnwihce", [], ["sandwiches"]),
            # A letter too many, one too few, another one, and two neighbours swapped.
            ("seaarch", ["search"], []),
            ("serch", ["search"], []),
            ("seerch", ["search"], []),
            ("esarch", ["search"], []),
            ("heasrc", [], ["search"]))

    def test_the_beginning_of_a_word_is_enough_and_its_end_is_not(self):
        self.finds(
            ("conudct", ["the conductor"], []),
            ("dutcor", [], ["the conductor"]),
            ("layotu", ["wrong-layout"], []),
            ("worng", ["wrong-layout"], []),
            ("wrong-layotu", ["wrong-layout"], []),
            ("viewr", ["run_viewer.py", "viewer/page"], ["review"]))

    def test_what_was_found_is_marked_the_similar_too(self):
        cases = [
            ("panel ьфшт", ["Panel of Main, panels"], [["Panel", "Main", "panel"]]),
            ("ёлка", ["Елка, ёлки"], [["Елка"]]),
            ('"d p" red', ["red panel"], [["red p"]]),
            ("serach red", ["Red Search-field searching"], [["Red", "Search", "searching"]]),
            # A letter that is two once it is small moves no mark.
            ("panel", ["İİ panel"], [["panel"]])]
        for (query, texts, marks), [got] in zip(cases, self.search(*([q, t] for q, t, _ in cases)), strict=True):
            with self.subTest(query):
                self.assertEqual(marks, got["marks"])

    def test_the_best_come_first(self):
        numbers, whole, similar = self.search(
            ["#14", ["shop#1409 a", "shop#140 b", "shop#14 c"]],
            ["main", ["remains", "a main one"]],
            ["sandwihce", ["sandwihxx", "sandwiches"]])
        self.assertEqual(["shop#14 c", "shop#1409 a", "shop#140 b"], numbers[0]["best"])
        self.assertEqual(["a main one", "remains"], whole[0]["best"])
        self.assertEqual(["sandwiches", "sandwihxx"], similar[0]["best"])
        # One edit fewer is worth more than any number of whole words.
        [turn] = self.search(["sandwihce shop main item", ["sandwihxx shop main item", "sandwiches shops mains items"]])
        self.assertEqual(["sandwiches shops mains items", "sandwihxx shop main item"], turn[0]["best"])


# A page's own drawing of the links: `text` leaves out what is hidden, `links` are the addresses in the order drawn.
LINKS_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))];
const text = node => typeof node === "string" ? node : node.hidden ? "" : (node.kids || []).map(text).join("");
const look = box => ({ text: text(box).replace(/\s+/g, " ").trim(), links: all(box, node => node.href).map(a => a.href), titles: all(box, node => node.href).map(a => a.title), names: all(box, node => node.href).map(text),
  buttons: all(box, node => node.tag === "button").map(text), inside: all(box, node => node.tag === "button").flatMap(b => all(b, node => node.href)).length });
Object.assign(traced, given.links); const seen = {}, wrap = parts => { const box = el("div"); box.append(...parts); return box; };
for (const [name, ids] of Object.entries(given.pulls ?? {})) {
  const box = wrap(pullsOf(ids, name)), more = all(box, node => node.tag === "button")[0]; seen[name] = [look(box)];
  if (more) { more.onclick(); seen[name].push(look(box)); unfolded.clear(); } }
if (given.group) seen.group = look(groupTask(given.night, given.group));
if (given.ways) seen.ways = look(wrap(waysOf(given.ways, "k")));
if (given.item) seen.item = look(wrap(askedOf(given.item)));
if (given.rows) seen.rows = look(taskList("k", Object.keys(given.rows), given.rows));
if (given.graph) {
  globalThis.Option = class extends Node { constructor() { super("option"); } };
  take(given.graph); seen.cards = Object.fromEntries([...tasks.keys()].map(id => { pick(id); return [id, look($("card"))]; }));
  seen.finds = Object.fromEntries(given.finds.map(words => { const quest = searchFor(words); for (const _ of quest.over(targets)) ; return [words, quest.best().map(t => t.id)]; })); }
process.stdout.write(JSON.stringify(seen));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class LinksPageTests(ScriptCase):
    HOME = "https://github.com/own/shop"

    def link(self, number, *pulls, sync=False):
        return {
            "url": None if sync else f"{self.HOME}/issues/{number}",
            "pulls": [
                {
                    "number": n,
                    "url": f"{self.HOME}/pull/{n}",
                    "title": f"T{n}",
                    "state": state,
                    **dict.fromkeys(more, True)}
                for n, state, *more in pulls]}

    def test_the_newest_is_shown_and_the_rest_open_beside_it_in_order(self):
        seen = self.drive(
            LINKS_DRIVER,
            {
                "links": {
                    "shop#1": self.link(1),
                    "shop#2": self.link(2, (5, "open")),
                    "shop#3": self.link(3, (5, "closed"), (12, "merged"), (30, "red", "now"))},
                "pulls": {
                    "none": ["shop#1", "shop#9"],
                    "one": ["shop#2"],
                    "three": ["shop#3"],
                    "both": ["shop#2", "shop#3"]}})
        self.assertEqual([""], [each["text"] for each in seen["none"]])
        self.assertEqual(["PR #5"], [each["text"] for each in seen["one"]])
        self.assertEqual(
            [
                "PR #30 ● проверки не прошли, исправляет ◂ текущий ещё 2",
                "PR #5 ⊘ закрыт без слияния · PR #12 ✓ слит · PR #30 ● проверки не прошли, исправляет ◂ текущий ещё 2"],
            [each["text"] for each in seen["three"]])
        self.assertEqual([f"{self.HOME}/pull/{n}" for n in (5, 12, 30)], seen["three"][1]["links"])
        # A pull request of two tasks of one row is there once.
        self.assertEqual(3, len(seen["both"][1]["links"]))

    def test_a_state_is_told_where_it_is_acted_on_or_waited_for(self):
        given = {
            "open": ((5, "open"), "PR #5"),
            "checks": ((5, "checks", "now"), "PR #5 ⟳ проверки идут"),
            "green": ((5, "green"), "PR #5 ⏳ ждёт слияния"),
            "at work": ((5, "green", "now"), "PR #5"),
            "red": ((5, "red"), "PR #5 ✗ проверки не прошли"),
            "mending": ((5, "red", "now"), "PR #5 ● проверки не прошли, исправляет")}
        seen = self.drive(
            LINKS_DRIVER,
            {
                "links": {f"shop#{n}": self.link(n, pull) for n, (pull, _) in enumerate(given.values())},
                "pulls": {name: [f"shop#{n}"] for n, name in enumerate(given)}})
        self.assertEqual(
            {name: text for name, (_, text) in given.items()},
            {name: each[0]["text"] for name, each in seen.items()})
        self.assertEqual({"PR #5"}, {text for each in seen.values() for text in each[0]["names"]})

    def test_a_pull_request_is_shown_once_after_the_tasks_it_carries(self):
        links = {
            "shop#1": self.link(1, (5, "red")),
            "shop#2": self.link(2, (5, "red")),
            "shop#3": self.link(3, (4, "merged"), (6, "checks")),
            "shop#4": self.link(4)}
        red = "PR #5 ✗ проверки не прошли"
        for ids, text in (
            ((1, 2), f"#1 · #2 → {red}"),
            ((1, 3), f"#1 → {red} #3 → PR #6 ⟳ проверки идут ещё 1"),
            ((1, 4, 2), f"#1 · #2 → {red} #4"),
            ((4,), "#4"),
            ((9,), "")
        ):
            with self.subTest(ids):
                shown = self.drive(LINKS_DRIVER, {"links": links, "ways": [f"shop#{n}" for n in ids]})["ways"]
                self.assertEqual(text, shown["text"])

    def test_a_state_not_known_is_told_in_words(self):
        seen = self.drive(
            LINKS_DRIVER,
            {
                "links": {
                    "shop#1": self.link(1, (5, "")),
                    "shop#2": self.link(2, (6, "new kind"))},
                "pulls": {"old": ["shop#1"], "odd": ["shop#2"]}})
        self.assertEqual("PR #5 … неизвестен", seen["old"][0]["text"])
        self.assertEqual("PR #6 … неизвестен", seen["odd"][0]["text"])

    def test_a_title_with_markup_is_text(self):
        link = self.link(1, (5, "open"))
        link["pulls"][0]["title"] = "<img src=x onerror=alert(1)>"
        shown, = self.drive(LINKS_DRIVER, {"links": {"shop#1": link}, "pulls": {"one": ["shop#1"]}})["one"]
        self.assertIn("<img src=x onerror=alert(1)>", shown["titles"][0])
        self.assertEqual("PR #5", shown["text"])

    def test_a_group_has_its_links_beside_its_button_and_not_in_it(self):
        night = {"repo": "shop", "run": RUN, "open": True, "groups": []}
        group = {"id": "A1", "title": "Title", "status": "done", "log": True, "issues": [1, 2], "pr": 5}
        links = {"shop#1": self.link(1, (5, "merged")), "shop#2": self.link(2, (5, "merged"))}
        shown = self.drive(LINKS_DRIVER, {"links": links, "night": night, "group": group})["group"]
        self.assertTrue(shown["text"].endswith("#1 · #2 → PR #5 ✓ слит"), shown["text"])
        self.assertEqual(
            (0, [f"{self.HOME}/issues/1", f"{self.HOME}/issues/2", f"{self.HOME}/pull/5"]),
            (shown["inside"], shown["links"]))
        # A server that has no links, and a sync, which has no issue.
        self.assertIn(
            "#1 #2 · PR #5",
            self.drive(LINKS_DRIVER, {"links": {}, "night": night, "group": group})["group"]["text"])
        shown = self.drive(
            LINKS_DRIVER,
            {
                "links": {"shop#90": self.link(90, (90, "open"), sync=True)},
                "night": night,
                "group": {**group, "issues": [], "pr": 90, "sync": True}})["group"]
        self.assertEqual([f"{self.HOME}/pull/90"], shown["links"])

    def test_a_row_of_a_list_leads_to_its_issue_and_its_pull_requests(self):
        rows = {f"shop#{n}": {
            "title": f"title {n}",
            "severity": "high",
            "kind": "bug",
            "url": f"{self.HOME}/issues/{n}"} for n in (1, 2)}
        shown = self.drive(
            LINKS_DRIVER,
            {"links": {"shop#1": self.link(1, (5, "open")), "shop#2": self.link(2)}, "rows": rows})["rows"]
        self.assertEqual([f"{self.HOME}/issues/1", f"{self.HOME}/pull/5", f"{self.HOME}/issues/2"], shown["links"])

    def test_what_waits_for_the_owner_tells_which_pull_request_is_whose(self):
        links = {"shop#1": self.link(1, (5, "open")), "shop#2": self.link(2, (6, "merged"))}
        item = {
            "id": "shop#1",
            "title": "T",
            "question": "Which",
            "pr": None,
            "steps": 0,
            "holds": 0,
            "held": [],
            "since": None,
            "day": "",
            "command": "",
            "url": None,
            "what": "Which",
            "by_hand": False,
            "tasks": [{"id": key, "title": "T"} for key in links]}
        shown = self.drive(LINKS_DRIVER, {"links": links, "item": item})["item"]
        self.assertIn("#1 → PR #5 #2 → PR #6 ✓ слит", shown["text"])

    def test_the_graphs_card_shows_them_and_its_search_finds_a_task_by_their_numbers(self):
        graph = sent(
            {"shop#1": [], "shop#2": [], "shop#90": []},
            **{"shop#90": {"sync": True, "url": f"{self.HOME}/pull/90"}})
        links = {
            "shop#1": self.link(1, (1511, "merged"), (1520, "open")),
            "shop#2": self.link(2),
            "shop#90": self.link(90, (90, "open"), sync=True)}
        seen = self.drive(
            LINKS_DRIVER,
            {"links": {}, "graph": {**graph, "links": links}, "finds": ["PR 1511", "1511", "pr #1520", "PR 90", "1512"]})
        self.assertIn("PR #1520 ещё 1", seen["cards"]["shop#1"]["text"])
        self.assertNotIn("PR #", seen["cards"]["shop#2"]["text"])
        self.assertEqual([f"{self.HOME}/pull/90"], seen["cards"]["shop#90"]["links"])
        self.assertEqual(
            {"PR 1511": ["shop#1"], "1511": ["shop#1"], "pr #1520": ["shop#1"], "PR 90": ["shop#90"]},
            {words: ids for words, ids in seen["finds"].items() if words != "1512"})


if __name__ == "__main__":
    unittest.main()
