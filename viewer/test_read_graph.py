import hashlib
import json
import os
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from viewer import task_graph
from viewer.cases import RUN, Case, noon, said
import conduct_board
import dispatch_board
import dispatch_run
from dispatch_board import HEADERS, SECTIONS


class GraphTests(Case):
    def setUp(self):
        super().setUp()
        self.put(self.root / ".harness" / "conduct.json", {"repos": ["shop", "shed"]})
        self.put(self.night / "state.json", {"run": RUN, "groups": {}})
        self.tasks()
        self.tasks(repo="shed")

    def test_the_tasks_of_a_step_come_in_one_order_after_every_restart(self):
        found = task_graph.levels("shop#1", {"shop#1": [f"shed#{n}" for n in range(30, 10, -1)]})
        self.assertEqual([f"shed#{n}" for n in range(11, 31)], list(found))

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

    def test_a_group_that_starts_or_closes_is_in_work_and_says_what_it_is_at(self):
        def ago(minutes):
            return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()

        def seen():
            node = self.nodes()["shop#7"]
            return node["state"], node["at"] and node["at"]["state"]
        # Its row is still among those that wait, as it is until the dispatcher has moved it.
        self.tasks(self.row(7))
        self.held("#7", status="running", session_id=None, launched=ago(1))
        self.assertEqual(("work", "starting"), seen())
        self.held("#7", status="running", session_id=None, launched=ago(60))
        self.assertEqual(("ready", None), seen())
        self.tasks(("In progress", "| A1 | 7 | T | b | s |"))
        self.assertEqual(("work", "lost"), seen())
        self.put(self.night / "A1.session.json", {"started": ago(60), "ended": ago(2)})
        self.assertEqual(("work", "closing"), seen())
        self.held("#7", status="done")
        self.assertIsNone(seen()[1])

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

    def test_the_files_a_task_shares_are_judged_by_its_own_repositorys_checkout(self):
        self.put(self.root.parent / "shop" / "gadgets" / "parts" / "a.py", "")
        self.tasks(("In progress", "| A1 | 1 | T | b | s |"), self.row(2, group="B1"))
        self.waiting(A1={"keys": ["#1"], "status": "running", "launch_paths": ["gadgets/parts/a.py"]})
        self.put(self.night / "bodies" / "2.txt", "T\n\nChange `gadgets/parts`.")
        self.assertEqual("держит A1: 1 общий файл или больше", self.nodes()["shop#2"]["why"])

    def test_a_time_the_machine_cannot_place_is_not_known(self):
        early = mock.Mock(tzinfo=None, astimezone=mock.Mock(side_effect=OSError(22, "Invalid argument")))
        with mock.patch.object(task_graph, "datetime", mock.Mock(fromisoformat=mock.Mock(return_value=early))):
            self.assertIsNone(task_graph._time("1970-01-01"))

    def test_a_task_paused_until_a_day_to_come_stands_with_those_that_wait_for_a_date(self):
        self.tasks(
            ("Paused", "| 5 | T | bug | cold | after 2099-01-01 |"),
            ("Paused", "| 6 | T | bug | cold | after 2000-01-01 |"),
            ("Paused", "| 7 | T | bug | cold | warm |"))
        self.survey(
            *((n, "paused", "") for n in (5, 6, 7, 8)),
            issues=[{"number": n, "class": "paused", "title": "T", "why": "", "day": day}
                    for n, day in ((5, "2099-01-01"), (6, "2000-01-01"), (7, ""), (8, "2099-01-01"))])
        found = self.runs.graph()["repos"][0]["summary"]["parts"]
        self.assertEqual({"date": ["shop#5", "shop#8"], "paused": ["shop#6", "shop#7"]}, found)
        self.assertEqual("paused", self.states()["shop#5"])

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

    def strange(self, *issues, read="2026-01-02T00:00:00+00:00", **questions):
        """A survey of `issues` a stranger opened, as (number, class, why, when something new happened there), and the
        open run's `questions`."""
        base = self.root / "artifacts" / "conduct"
        self.survey(*(issue[:3] for issue in issues), read=read)
        found = json.loads((base / RUN / "survey.json").read_text(encoding="utf-8"))
        for issue, (*_, news) in zip(found["shop"]["issues"], issues):
            issue.update(stranger=True, named=[], news=news, title=task_graph.NOT_OWNERS)
        self.put(base / RUN / "survey.json", found)
        self.put(base / RUN / "questions.json", questions)

    @staticmethod
    def kept(number, at="2026-01-03T00:00:00+00:00", **fields):
        asked = {"kind": "answer", "text": "Take it?", "repo": "shop", "issue": number}
        return {**asked, "answered": at, "answer": "No", **fields}

    def test_a_strangers_issue_waits_for_the_owner_only_until_it_is_answered_or_something_new_happens(self):
        # The first has a row and the second, filed since, none.
        self.tasks(self.row(1, "OWNER", title="main went red"))
        strange, old, new = task_graph.NOT_OWNERS, "2026-01-01T00:00:00Z", "2026-01-04T00:00:00Z"
        told = f"ответ получен ({{}}); {task_graph.NOT_TAKEN}"

        def shown():
            graph = self.runs.graph()
            nodes = {node["number"]: node for node in graph["nodes"]}
            said = [(nodes[n]["state"], nodes[n]["part"], nodes[n]["why"]) for n in (1, 2)]
            return [item["id"] for item in graph["yours"]["now"]], said
        for news in ("", old):
            with self.subTest(news):
                self.strange((1, "owner", strange, news), (2, "owner", strange, news))
                self.assertEqual(["shop#1", "shop#2"], sorted(shown()[0]))
                self.strange(
                    (1, "owner", strange, news),
                    (2, "owner", strange, news),
                    Q5=self.kept(1),
                    Q6=self.kept(2))
                self.assertEqual(
                    ([], [("waits", "answered", told.format(q)) for q in ("Q5", "Q6")]),
                    shown())
        self.strange((1, "owner", strange, new), (2, "owner", strange, new), Q5=self.kept(1), Q6=self.kept(2))
        now = self.runs.graph()["yours"]["now"]
        self.assertEqual(
            [(n, task_graph.TAKE_IT, new) for n in ("shop#1", "shop#2")],
            sorted((item["id"], item["what"], item["since"]) for item in now))
        # Asked again, it is the question that waits.
        self.strange((1, "owner", strange, new), Q5=self.kept(1), Q7={**self.kept(1), "answered": None})
        self.assertEqual(["Q7"], [item["question"] for item in self.runs.graph()["yours"]["now"]])

    def test_an_answer_of_an_earlier_run_settles_a_strangers_issue_and_is_told_by_its_day(self):
        self.tasks(self.row(1))
        self.strange((1, "owner", task_graph.NOT_OWNERS, ""))
        self.put(
            self.root / "artifacts" / "conduct" / "20250101-000000" / "questions.json",
            {"Q1": self.kept(2, "2025-01-05T12:00:00+00:00"), "Q2": self.kept(1, "2025-01-05T12:00:00+00:00")})
        self.assertEqual(
            ("answered", f"ответ получен (05.01.2025); {task_graph.NOT_TAKEN}"),
            tuple(self.nodes()["shop#1"][key] for key in ("part", "why")))
        # One that closed it says nothing of it once it is open again.
        self.put(
            self.root / "artifacts" / "conduct" / "20250101-000000" / "questions.json",
            {"Q2": self.kept(1, "2025-01-05T12:00:00+00:00", closed=True)})
        self.assertEqual("owner", self.nodes()["shop#1"]["state"])

    def test_a_strangers_row_that_waits_on_an_issue_or_a_day_says_so_and_is_never_ready(self):
        strange = task_graph.NOT_OWNERS
        self.tasks(
            self.row(1),
            self.row(2, "after #1", group="B1"),
            self.row(3, "2099-01-01", group="B2"),
            self.row(4, "OWNER; after #1", group="B3"),
            self.row(5, group="B4"))
        self.strange(
            (2, "blocked", "depends on open #1", ""),
            (3, "dated", "waits until 2099-01-01", ""),
            (4, "owner", strange, ""),
            # Its row waited at the survey and waits no more.
            (5, "blocked", "depends on open #9", ""),
            Q4=self.kept(4))
        nodes = self.nodes()
        self.assertEqual(
            [
                ("waits", "tasks", "ждёт #1"),
                ("waits", "date", "ждёт до 01.01.2099"),
                ("waits", "tasks", "ждёт #1; ответ получен (Q4)"),
                ("owner", "owner", "заведена не вами")],
            [tuple(nodes[f"shop#{n}"][key] for key in ("state", "part", "why")) for n in (2, 3, 4, 5)])
        self.assertEqual(["shop#5"], [item["id"] for item in self.runs.graph()["yours"]["now"]])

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

    def test_a_guard_is_led_to_by_its_number_until_it_was_read_long_ago(self):
        self.tasks(self.row(1))
        self.told(p5=("green", 1), p6=("green", 1))
        pull = self.pulls["own/shop"][0]["pulls"][5]
        guard = {"state": "running", "since": "2026-01-01T00:00:00Z", "usual": [40, None]}
        for minutes, told in ((1, {**guard, "url": "https://github.com/own/shop/actions/runs/77"}), (16, None)):
            read = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
            pull["guard"] = {**guard, "run": 77, "url": "https://example.test", "read": read}
            with self.subTest(minutes):
                pulls = self.runs.graph()["links"]["shop#1"]["pulls"]
                self.assertEqual([told, None], [pull.get("guard") for pull in pulls])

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
        # The run does not hold `shed`, so the list it may never have had is no source of it.
        self.assertNotIn("shed: список задач", shown)
        self.assertIsNotNone(shown["shop: GitHub"]["at"])
        self.assertTrue(shown["Агенты"]["wrong"])
        self.assertTrue([name for name, each in shown.items() if name.startswith("Claude: ") and each["wrong"]])
        self.assertEqual(
            [("shop", False), ("shed", True)],
            [(repo["name"], repo["outside"]) for repo in self.runs.graph()["repos"]])
        for minutes, wrong in ((30, ""), (70, "давно не читалось")):
            self.survey((9, "ready", ""), read=ago(minutes))
            self.assertEqual(wrong, listed()["shop: обзор оркестратора"]["wrong"])
        # The conductor reads the minutes and the runners as it wakes, so they are old after two hours only.
        for minutes, wrong in ((110, ""), (130, "давно не читалось")):
            self.put(
                base / RUN / "minutes.json",
                {"at": ago(minutes), "left": 5, "runners": {"own/shop": {"queued": 0, "running": 1}}})
            shown = listed()
            self.assertEqual([wrong] * 2, [shown[name]["wrong"] for name in ("Минуты GitHub", "Раннер shop")])
        # No night needs the survey of a repository on pause fresh, so its age is told and is no fault.
        self.put(self.night / "report.md", "x")
        self.planned(self.wait("s1"), self.run_of("s2", "shop", "s1"))
        read = datetime.now().astimezone() - timedelta(days=3)
        self.survey((9, "ready", ""), read=read.isoformat())
        self.assertEqual(
            (None, "", f"на паузе, прочитано {read:%d.%m %H:%M}"),
            tuple(listed()["shop: обзор оркестратора"][key] for key in ("at", "wrong", "note")))

    @staticmethod
    def wait(sid, days=9, why=""):
        """A step that waits for the day `days` from today."""
        until = (date.today() + timedelta(days=days)).isoformat()
        return {
            "id": sid,
            "repo": None,
            "kind": "wait",
            "status": "running",
            "after": [],
            "why": why,
            "cond": {"type": "date", "until": until}}

    @staticmethod
    def run_of(sid, repo, *after, status="pending"):
        return {"id": sid, "repo": repo, "kind": "run", "status": status, "after": list(after), "blocked_by": []}

    def planned(self, *steps, repos=("shop", "shed")):
        """An open conductor run of `repos` with this plan."""
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        self.put(base / RUN / "state.json", {"run": RUN, "repos": list(repos)})
        self.put(base / RUN / "plan.json", list(steps))

    def test_a_red_main_heads_the_page_only_where_it_holds_what_would_start(self):
        red = lambda: self.tasks(  # noqa: E731
            self.row(1, title="main is red: ci", group="B1"),
            self.row(2, group="B2"))
        red()
        # A night with no report is open, and takes what is ready though no executor works in it now and no plan holds it.
        self.planned(self.run_of("s3", "shed"))
        seen = self.runs.overview(5)
        self.assertEqual((["shop#1"], "soon"), ([each["id"] for each in seen["red"]], seen["places"]["shop"]["place"]))
        self.put(self.night / "report.md", "x")
        night, behind = self.run_of("s2", "shop"), self.run_of("s2", "shop", "s1")
        for name, steps, place, head in (
            ("a night runs", [{**night, "status": "running"}], "soon", True),
            ("the next in the plan", [night], "planned", True),
            ("on pause", [self.wait("s1"), behind], "held", False),
            ("the pause has just ended", [self.wait("s1", days=0), behind], "planned", True),
            ("in no night", [self.run_of("s3", "shed")], "none", False)):
            with self.subTest(name):
                self.planned(*steps)
                seen = self.runs.overview(5)
                self.assertEqual(["shop#1"] if head else [], [each["id"] for each in seen["red"]])
                self.assertEqual(
                    (place, [] if head else ["1"]),
                    tuple(seen["places"]["shop"][key] for key in ("place", "red")))
        # The count beside it is of its own repository alone, and the graph's islands say the same of the places.
        self.planned(self.wait("s1"), behind, self.run_of("s3", "shed", status="running"))
        self.tasks(self.row(4, title="main is red: ci", group="B1"), self.row(5, group="B2"), repo="shed")
        self.assertEqual([("shed#4", 1)], [(each["id"], each["ready"]) for each in self.runs.overview(5)["red"]])
        self.assertEqual(
            {"shop": "held", "shed": "soon"},
            {repo["name"]: repo["start"]["place"] for repo in self.runs.graph()["repos"]})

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

    def test_a_withdrawn_merge_question_is_neither_open_nor_an_answer(self):
        self.tasks(self.row(4, "OWNER; which form"))
        withdrawn = {"kind": "merge", "pr": 9, "withdrawn": "PR #9 was closed without a merge"}
        self.asked((4, "withdrawn", 1, withdrawn))
        item, = self.yours()["now"]
        self.assertEqual("", item["question"])
        self.assertNotIn("Q1", self.card()[1])
        self.asked((4, "yes", 1), (4, "withdrawn", 2, withdrawn))
        self.assertEqual(("waits", "ответ получен (Q1), возьмёт следующая ночь"), self.card())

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
                f"! py -3.14 {(self.root / 'artifacts/handoff/a.py').as_posix()}",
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
                {"reason": "run ! bash /tmp/x.sh, ! bash .claude/scripts/../x.sh or ! py -3.14 x.py"})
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


if __name__ == "__main__":
    unittest.main()
