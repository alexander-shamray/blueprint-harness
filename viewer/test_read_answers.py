import http.client
import json
import re
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from viewer import read_pulls, run_viewer as rv, test_read_graph
from viewer.cases import RUN, ServerCase
import conduct_board
import dispatch_board
from dispatch_board import HEADERS, SECTIONS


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
        at = self.asked["Q3"]["answered"]
        self.assertEqual(
            (RUN, 500, False, {"Q3": "elsewhere", "shop#3": "elsewhere"}, {"Q3": at, "shop#3": at}),
            tuple(desk.values()))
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
        at = conduct_board.stamp()
        self.put(
            self.run / "questions.json",
            {**self.asked, "Q1": {**self.asked["Q1"], "answered": at, "answer": "x", "by": "viewer"}})
        found, desk = self.replies()
        self.assertEqual((False, "viewer", at), ("Q1" in found, desk["given"]["Q1"], desk["recorded"]["Q1"]))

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
        found, desk = self.replies()
        self.assertEqual(
            ("viewer", recorded, recorded),
            (desk["given"]["Q1"], desk["recorded"]["Q1"], found["Q1"]["reply"]["recorded"]))
        self.put(
            self.run / "questions.json",
            {**self.asked, "Q1": {**off, "answered": conduct_board.stamp(), "answer": "x"}})
        self.assertEqual("elsewhere", self.replies()[1]["given"]["Q1"])



class UndecidedTests(ServerCase):
    """An issue a night handed back, in the repository of an open run that has asked nothing about it."""
    row, tasks = staticmethod(test_read_graph.GraphTests.row), test_read_graph.GraphTests.tasks

    def setUp(self):
        super().setUp()
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", RUN)
        self.put(base / RUN / "state.json", {"repos": ["shop"]})
        self.tasks(self.row(4, "OWNER"), self.row(5, "OWNER; which of the two", group="B1"))
        self.runs = rv.Runs(self.root, self.projects, read_pulls.Unasked)

    def handed(self, reason, labels="bug", mate=None):
        """The first issue handed back, with the second in its group where `mate` gives that one's labels."""
        rows = {4: labels, **({5: mate} if mate else {})}
        self.state(
            status="returned",
            closed_from="handed-back",
            reason=reason,
            keys=[f"#{number}" for number in rows],
            issues=[*rows],
            rows=[self.row(number, labels=said)[1] for number, said in rows.items()])
        ended = (datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat()
        self.put(self.night / "A1.session.json", {"ended": ended})

    def test_it_is_the_conductors_in_the_list_the_graph_and_the_numbers_alike(self):
        self.handed("which key to take")
        graph = self.runs.graph()
        self.assertEqual(["shop#5"], [each["id"] for each in graph["yours"]["now"]])
        self.assertEqual(
            [{"repo": "shop", "number": 4, "why": "which key to take", "minutes": 45, "late": True}],
            graph["yours"]["conductor"])
        node = next(each for each in graph["nodes"] if each["number"] == 4)
        self.assertEqual(
            ("waits", "conductor", "ответ нужен оркестратору: ночь записала: which key to take", "", True),
            tuple(node[key] for key in ("state", "part", "why", "reason", "late")))
        shop = graph["repos"][0]
        self.assertEqual({"waits": 1, "owner": 1}, shop["counts"])
        self.assertEqual({"owner": ["shop#5"], "conductor": ["shop#4"]}, shop["summary"]["parts"])

    def test_a_command_owed_and_a_question_by_label_are_the_owners_unasked(self):
        for reason, labels in (("run `! bash .claude/scripts/x.sh 12`", "bug"), ("which key", "bug, question")):
            self.handed(reason, labels)
            with self.subTest(reason):
                graph = self.runs.graph()["yours"]
                self.assertEqual(
                    ({"shop#4", "shop#5"}, []),
                    ({each["id"] for each in graph["now"]}, graph["conductor"]))

    def test_a_label_of_another_issue_of_the_group_keeps_it_the_owners(self):
        self.tasks(self.row(4, "OWNER"), self.row(5, "OWNER"))
        for mate, theirs in (("bug", False), ("bug, question", True), ("bug, agent-skip", True)):
            self.handed("which key", mate=mate)
            with self.subTest(mate):
                yours = self.runs.graph()["yours"]
                self.assertEqual(
                    (["shop#4"], []) if theirs else ([], [4]),
                    ([each["id"] for each in yours["now"]], [each["number"] for each in yours["conductor"]]))


if __name__ == "__main__":
    unittest.main()
