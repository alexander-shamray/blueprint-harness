"""How the run viewer shows a group that gave its seat up for what is no other group's: the runner, a red `main`, GitHub."""

import unittest

from viewer import cases, test_read_graph

AT = "2026-01-01T00:00:00+00:00"


def waits(**runner):
    return {"holders": [], "paths": [], "runner": {"pr": 9, "at": AT, **runner}}


class JournalTests(cases.Case):
    def test_a_group_that_waits_on_the_runner_says_so_with_its_pull_request_and_the_cause(self):
        for held, said in (
            (waits(), "раннера для PR #9"),
            (waits(issue=70), "раннера для PR #9, причина — #70"),
            # A record not whole in shape is not read as one.
            (waits(pr="9"), None),
            ({"runner": {"pr": 9, "at": AT}}, None),
            (None, None)
        ):
            for status, ended in (("yielded", None), ("returned", "yielded")):
                self.state(status=status, closed_from=ended, reason="runner: PR #9 is red", waits=held)
                with self.subTest((held, status)):
                    self.assertEqual(("yielded", said), tuple(self.group()[key] for key in ("status", "waits")))

    def test_a_group_that_waits_on_a_red_main_or_on_github_says_so(self):
        for held, said in (
            ({"holders": [], "paths": [], "red": [70]}, "зелёного main"),
            ({"holders": [], "paths": [], "network": True}, "связи с GitHub"),
            # A record not whole in shape is not read as one.
            ({"holders": [], "paths": [], "red": []}, None),
            ({"holders": [], "paths": [], "red": "70"}, None),
            ({"holders": [], "paths": [], "network": "yes"}, None)
        ):
            for status, ended in (("yielded", None), ("returned", "yielded")):
                self.state(status=status, closed_from=ended, waits=held)
                with self.subTest((held, status)):
                    self.assertEqual(("yielded", said), tuple(self.group()[key] for key in ("status", "waits")))

    def test_only_a_reviewed_pull_request_that_waits_for_no_files_is_ready_to_merge(self):
        read, red = {"pr": 9, "head": "a" * 40}, {"holders": [], "paths": [], "red": [70]}
        for held, reviewed, landing in (
            (red, read, True),
            (waits(), read, True),
            ({"holders": [], "paths": [], "network": True}, read, True),
            (red, None, False),
            (red, {"pr": None, "head": "a" * 40}, False),
            (red, "9", False),
            ({"holders": ["X3"], "paths": ["a"]}, read, False),
            (None, read, False)
        ):
            self.state(status="yielded", waits=held, reviewed=reviewed)
            with self.subTest((held, reviewed)):
                self.assertIs(landing, self.group()["landing"])
        # One launched again waits for nothing.
        self.state(status="returned", waits=red, reviewed=read)
        self.assertIs(False, self.group()["landing"])


class JournalPageTests(cases.ScriptCase):
    def test_the_page_says_that_a_reviewed_pull_request_is_ready_to_merge(self):
        group = {"id": "B7", "title": "B7", "status": "yielded", "waits": "зелёного main", "activity": None}
        for landing, said in ((True, "⏳B7готов к слиянию, ждёт зелёного main"), (False, "⏳B7ждёт зелёного main")):
            night = {"repo": "shop", "run": cases.RUN, "open": True, "groups": [{**group, "landing": landing}]}
            with self.subTest(landing):
                self.assertIn(said, self.drive(cases.LIST_DRIVER, {"conducts": [], "nights": [night]})["open"])

    def test_the_page_shows_it_as_a_wait_and_not_as_a_failure(self):
        night = {
            "repo": "shop",
            "run": cases.RUN,
            "open": True,
            "groups": [
                {"id": "B7", "title": "B7", "status": "yielded", "waits": "раннера для PR #9", "activity": None}]}
        shown = self.drive(cases.LIST_DRIVER, {"conducts": [], "nights": [night]})["open"]
        self.assertIn("⏳B7ждёт раннера для PR #9", shown)
        self.assertNotIn("✗", shown)


class GraphTests(cases.Case):
    row, tasks, nodes = staticmethod(test_read_graph.GraphTests.row), test_read_graph.GraphTests.tasks, test_read_graph.GraphTests.nodes

    def shown(self, *fields, back=None, **entry):
        """These fields of the second task, whose group B1 the open night holds with the record `entry`."""
        self.put(
            self.night / "state.json",
            {"run": cases.RUN, "groups": {"B1": {"keys": ["#2"], **entry}}, "held_back": {"B1": back} if back else {}})
        return tuple(self.nodes()["shop#2"][key] for key in fields)

    def setUp(self):
        super().setUp()
        self.tasks(self.row(2, group="B1"))
        self.sent = {
            "status": "returned",
            "launched": AT,
            "closed_from": "yielded",
            "issues": [2],
            "branch": "feat/a",
            "worktree": ".claude/worktrees/a",
            "reason": "runner: PR #9 is red",
            "waits": waits(issue=70)}

    def test_its_task_waits_for_the_runner_and_is_neither_ready_nor_an_error(self):
        said = "ждёт раннера для PR #9, причина — #70"
        self.assertEqual(
            ("waits", said, "tasks", "", []),
            self.shown("state", "why", "part", "reason", "held", **self.sent))
        # A move to another group keeps the wait until a launch spends it.
        moved = {"status": "pending", "sent_back": self.sent}
        self.assertEqual(("waits", said), self.shown("state", "why", **moved))
        self.assertEqual("ready", *self.shown("state", **moved, launched=AT))

    def test_a_task_that_waits_on_nobodys_files_says_whether_it_has_only_to_be_merged(self):
        read, none = {"pr": 9, "head": "a" * 40}, {"holders": [], "paths": []}
        red = {**none, "red": [70]}
        for held, reviewed, state, why in (
            (red, read, "waits", "готов к слиянию, ждёт зелёного main"),
            (red, None, "waits", "ждёт зелёного main"),
            ({**none, "network": True}, read, "waits", "готов к слиянию, ждёт связи с GitHub"),
            ({"holders": ["B2"], "paths": ["a.py"]}, read, "ready", "")
        ):
            with self.subTest((held, reviewed)):
                self.assertEqual(
                    (state, why),
                    self.shown("state", "why", **{**self.sent, "waits": held, "reviewed": reviewed}))

    def test_the_wait_outlives_its_night_until_a_later_one_launches_the_group(self):
        self.shown(**self.sent)
        (self.night / "report.md").write_text("over", encoding="utf-8")
        later = self.night.with_name("20260102-010101") / "state.json"
        # The next night has the group under an id of its own, or not at all.
        for groups, state in (
            ({}, "waits"),
            ({"C1": {"keys": ["#2"], "status": "pending"}}, "waits"),
            ({"C1": {"keys": ["#2"], "status": "returned", "launched": "2026-01-02T00:00:00+00:00"}}, "ready")
        ):
            self.put(later, {"run": later.parent.name, "groups": groups, "held_back": {}})
            with self.subTest(groups):
                self.assertEqual(state, self.nodes()["shop#2"]["state"])

    def test_the_last_of_two_launches_in_one_night_decides(self):
        # The group of the first launch is still recorded, and the one that waits was moved and has no launch of its own.
        self.put(
            self.night / "state.json",
            {
                "run": cases.RUN,
                "held_back": {},
                "groups": {
                    "A1": {"keys": ["#2"], "status": "returned", "launched": "2025-12-31T00:00:00+00:00"},
                    "B1": {"keys": ["#2"], "status": "pending", "sent_back": self.sent}}})
        self.assertEqual("waits", self.nodes()["shop#2"]["state"])

    def test_it_is_ready_once_the_night_says_the_wait_is_over(self):
        self.assertEqual(
            ("ready", "ждёт свободного исполнителя"),
            self.shown("state", "why", back="no slot left", **self.sent))

    def test_a_record_not_whole_in_shape_holds_nothing(self):
        self.assertEqual(("ready", ""), self.shown("state", "why", **{**self.sent, "waits": waits(pr="9")}))


if __name__ == "__main__":
    unittest.main()
