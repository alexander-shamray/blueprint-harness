"""A check `conduct_checks.py` runs again counts as the conductor's answer to the hand-back while it goes.

GitHub is a stand-in: what it says of each workflow run, by its id.
"""

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from viewer import cases, read_pulls, run_viewer as rv, test_read_graph
import sync_pr


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


class RerunTests(cases.Case):
    """A group of two issues handed back 50 minutes ago over a red check."""
    row, tasks = staticmethod(test_read_graph.GraphTests.row), test_read_graph.GraphTests.tasks

    def setUp(self):
        super().setUp()
        self.put(self.root / ".harness" / "conduct.json", {"repos": ["shop"]})
        self.tasks(self.row(4, "OWNER"), self.row(5, "OWNER"))
        rows = [self.row(number)[1] for number in (4, 5)]
        self.state(
            status="returned",
            closed_from="handed-back",
            reason="checks: web",
            keys=["#4", "#5"],
            issues=[4, 5],
            rows=rows,
            pr=9)
        self.put(self.night / "A1.session.json", {"ended": ago(50)})
        self.conductor = self.root / "artifacts" / "conduct"
        self.put(self.conductor / "open", cases.RUN)
        self.github, self.asked = {}, []
        patch = mock.patch.object(sync_pr, "run", self.gh)
        patch.start()
        self.addCleanup(patch.stop)
        self.runs = rv.Runs(self.root, self.projects, read_pulls.Unasked, reruns=read_pulls.AtOnce)

    def gh(self, argv, cwd=None, timeout=None):
        self.asked.append(argv[-1])
        told = self.github.get(int(argv[-1].rpartition("/")[2]))
        return (0, json.dumps(told), "") if told else (1, "", "HTTP 502")

    def reran(self, *records):
        self.put(
            self.conductor / cases.RUN / "reruns.json",
            [
                {
                    "at": ago(40),
                    "repo": "shop",
                    "pr": 9,
                    "head": "a" * 40,
                    "try": 1,
                    "runs": [{"id": 100, "name": "ci", "cause": "x", "attempt": 2}],
                    **record} for record in records])

    def told(self):
        """[(minutes, late, rerun)] of the hand-backs, which each node says alike."""
        graph = self.runs.graph()
        nodes = {node["number"]: node for node in graph["nodes"]}
        found = graph["yours"]["conductor"]
        self.assertEqual([4, 5], [each["number"] for each in found])
        for each in found:
            self.assertEqual(
                (each["late"], each.get("rerun")),
                tuple(nodes[each["number"]].get(key) for key in ("late", "rerun")))
        one, other = ((each["minutes"], each["late"], each.get("rerun")) for each in found)
        self.assertEqual(one, other)
        return one

    def test_one_nobody_touched_is_late_and_github_is_not_asked(self):
        self.assertEqual((50, True, None), self.told())
        # Nor is a rerun of another pull request, of another repository, from before the hand-back, or that never began.
        self.reran({"pr": 8}, {"repo": "shed"}, {"at": ago(60)}, {"runs": []})
        self.assertEqual((50, True, None), self.told())
        self.assertEqual([], self.asked)

    def test_one_whose_rerun_goes_is_answered(self):
        self.reran({})
        # GitHub calls the run ended until its new attempt begins.
        for read in (
            {"status": "in_progress", "run_attempt": 2},
            {"status": "completed", "run_attempt": 1, "updated_at": ago(45)}
        ):
            self.github[100] = read
            with self.subTest(read):
                self.assertEqual((False, {"try": 1, "of": 2}), self.told()[1:])
        self.asked.clear()
        self.told()
        self.assertEqual(["repos/own/shop/actions/runs/100"], self.asked, "one pull request is asked about once")
        self.assertEqual({"try": 1, "of": 2}, self.runs.overview(5)["tasks"]["shop#4"]["rerun"])

    def test_the_clock_starts_anew_at_the_end_of_the_last_run(self):
        both = [{"id": number, "attempt": 2} for number in (100, 200)]
        self.reran({"runs": both})
        for ends, late in (((20, 5), False), ((36, 33), True)):
            self.github = {number: {
                "status": "completed",
                "run_attempt": 2,
                "conclusion": "failure",
                "updated_at": ago(end)}
                           for number, end in zip((100, 200), ends)}
            with self.subTest(ends):
                self.assertEqual((ends[1], late, None), self.told())
        self.github[200] = {"status": "queued", "run_attempt": 2}
        self.assertEqual({"try": 1, "of": 2}, self.told()[2])

    def test_the_newest_try_is_the_one_told(self):
        self.reran({"at": ago(10), "try": 2, "runs": [{"id": 200, "attempt": 3}]}, {})
        self.github = {
            100: {"status": "completed", "run_attempt": 2, "updated_at": ago(35)},
            200: {"status": "queued", "run_attempt": 3}}
        self.assertEqual({"try": 2, "of": 2}, self.told()[2])

    def test_where_github_does_not_say_the_wait_is_counted_from_the_rerun(self):
        for minutes, late in ((40, True), (10, False)):
            self.reran({"at": ago(minutes)})
            with self.subTest(minutes):
                self.assertEqual((minutes, late, None), self.told())

    def test_a_syncs_pull_request_is_told_alike(self):
        self.tasks()
        self.put(
            self.night / "state.json",
            {
                "run": cases.RUN,
                "groups": {"sync-9": {
                    **self.entry,
                    "kind": "sync",
                    "keys": [],
                    "issues": [],
                    "rows": None,
                    "reason": "a dirty tree"}}})
        self.put(self.night / "sync-9.session.json", {"ended": ago(50)})
        self.reran({})
        self.github[100] = {"status": "in_progress", "run_attempt": 2}
        each, = self.runs.graph()["yours"]["conductor"]
        self.assertEqual((9, False, {"try": 1, "of": 2}), tuple(each[key] for key in ("number", "late", "rerun")))


class RerunPageTests(cases.ScriptCase):
    def test_a_rerun_is_said_in_the_colour_of_work_and_a_late_one_in_that_of_an_alarm(self):
        back = {"repo": "shop", "number": 8, "why": "checks: web", "minutes": 45, "late": True}
        given = {
            "conducts": [{"run": cases.RUN, "open": True, "questions": [], "steps": []}],
            "nights": [],
            "tasks": {},
            "yours": {
                "now": [],
                "dated": [],
                "unsaid": [],
                "conductor": [back, {**back, "number": 9, "late": False, "rerun": {"try": 1, "of": 2}}]}}
        shown = self.drive(PAGE_DRIVER, given)
        self.assertEqual(
            (
                "",
                [
                    ["bad", "⚠ Оркестратор долго не отвечает: shop#8 (45 мин)"],
                    ["run", "shop#9: проверка идёт повторно, попытка 1 из 2"]]),
            (shown["net"], shown["said"]))
        self.assertEqual([["run", "проверка идёт повторно, попытка 1 из 2"], ["bad", True], []], shown["rows"])


PAGE_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))];
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => {
  const row = t => lateFor(t).filter(part => part.className);
  const [going, late, none] = [{ rerun: { try: 1, of: 2 }, late: false }, { late: true, since: "2026-01-01T00:00:00Z" }, {}].map(row);
  process.stdout.write(JSON.stringify({ net: broken[SERVER] ?? "",
    said: all($("runs"), node => node.tag === "p" && ["bad", "run"].includes(node.className)).map(node => [node.className, node.textContent]),
    rows: [[going[0].className, going[0].textContent], [late[0].className, late[0].textContent.startsWith("⚠ без ответа")], none] }));
});
"""


if __name__ == "__main__":
    unittest.main()
