import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from viewer import run_viewer as rv

SESSION = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
RUN = "20260101-010101"


def said(text, at="2026-01-01T01:02:03Z"):
    return {"type": "assistant", "timestamp": at, "message": {"content": [{"type": "text", "text": text}]}}


def called(name, **given):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": name,
                                                          "input": given}]}}


def returned(content, error=False):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": content,
                                                     "is_error": error}]}}


class Case(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        base = Path(held.name).resolve()
        self.root, self.repo, self.projects = base / "harness", base / "shop", base / "projects"
        self.put(self.root / ".harness" / "conduct.json", {"repos": ["shop", "absent"]})
        self.night = self.repo / "artifacts" / "dispatch" / RUN
        self.entry = {"status": "done", "issues": [7], "worktree": ".claude/worktrees/a", "session_id": SESSION,
                      "rows": ["| 1 | A1 | 7 | A title | bug | none | Opus | none |"], "pr": None,
                      "usage": {"input_tokens": 1, "output_tokens": 2}, "launched": "2026-01-01T01:01:01+00:00"}
        self.state()
        self.folder = self.projects / rv.project_slug(str(self.repo / ".claude/worktrees/a"))
        self.runs = rv.Runs(self.root, self.projects)
        self.ask = {"repo": "shop", "run": RUN, "group": "A1"}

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

    def group(self):
        return self.runs.overview(5)["nights"][0]["groups"][0]


class OverviewTests(Case):
    def test_a_finished_group_shows_its_result(self):
        self.put(self.night / "A1.json", {"pr": 12, "rounds": [{}, {}]})
        self.put(self.night / "A1.session.json", {"ended": "2026-01-01T02:00:00+00:00"})
        group = self.group()
        self.assertEqual(("A title", 12, 2, 3, "2026-01-01T02:00:00+00:00", False),
                         tuple(group[k] for k in ("title", "pr", "rounds", "tokens", "ended", "log")))

    def test_a_running_group_shows_what_its_transcript_says_so_far(self):
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)
        path = self.transcript(called("Agent", subagent_type="branch-reviewer"), {"type": "pr-link", "prNumber": 5})
        self.assertEqual((1, 5, True), tuple(self.group()[k] for k in ("rounds", "pr", "alive")))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(called("Agent", subagent_type="branch-reviewer")) + "\n" + json.dumps(said("Now")))
        self.assertEqual(2, self.group()["rounds"])

    def test_files_out_of_shape_do_not_stop_the_page(self):
        for name, text in (("A1.json", '{"rounds": 3, "pr"'), ("A1.session.json", "[]"), ("A1.pid", "x")):
            self.put(self.night / name, text)
        self.state(rows=5, usage=[], status="running", launched=4, worktree=None)
        self.assertEqual("A1", self.group()["title"])
        self.put(self.night / "A1.json", {"rounds": 3})
        self.assertEqual(3, self.group()["rounds"])
        self.put(self.night / "state.json", "{")
        self.assertEqual([], self.runs.overview(5)["nights"][0]["groups"])

    def test_an_old_run_is_listed_only_while_it_is_open(self):
        self.put(self.repo / "artifacts" / "dispatch" / "20260202-010101" / "state.json",
                 {"groups": {"B1": {"status": "done"}}})
        self.assertEqual(2, len(self.runs.overview(1)["nights"]))
        self.put(self.night / "report.md", "done")
        self.assertEqual(["20260202-010101"], [n["run"] for n in self.runs.overview(1)["nights"]])

    def test_a_conductor_run_shows_its_steps_and_questions(self):
        base = self.root / "artifacts" / "conduct"
        self.put(base / "open", f"{RUN}\n")
        self.put(base / RUN / "state.json", {"run": RUN, "sessions": [SESSION, "../x"]})
        self.put(base / RUN / "plan.json", [{"id": "S1", "repo": "shop", "kind": "run", "status": "running"}])
        self.put(base / RUN / "questions.json", {"Q1": {"text": "Which?", "repo": "shop", "issue": 7, "answer": None}})
        self.put(self.projects / rv.project_slug(str(self.root)) / f"{SESSION}.jsonl", json.dumps(said("Hi")) + "\n")
        run = self.runs.overview(5)["conducts"][0]
        self.assertEqual((True, True, "S1", "Which?"),
                         (run["open"], run["log"], run["steps"][0]["id"], run["questions"][0]["text"]))
        self.assertEqual("Hi", self.runs.log({"conduct": "1", "run": RUN})["entries"][0]["text"])


class LogTests(Case):
    def test_messages_commands_output_and_errors_are_told_apart(self):
        self.transcript(said("Working"), called("Bash", command="dotnet test\necho x", description="Run the tests"),
                        returned([{"type": "text", "text": "2 failed"}], error=True), returned("fine"),
                        {"type": "api-request", "params": {}}, {"type": "user", "message": {"content": "Do it"}})
        shown = self.runs.log(self.ask)["entries"]
        self.assertEqual(["say", "tool", "error", "result", "prompt"], [e["kind"] for e in shown])
        self.assertEqual(("Bash", "Run the tests", "dotnet test\necho x"),
                         tuple(shown[1][k] for k in ("tool", "title", "text")))
        self.assertEqual("2 failed", shown[2]["text"])

    def test_a_call_with_no_known_field_keeps_its_input(self):
        self.assertEqual(("", '{\n "n": 1\n}'), rv.headline("Odd", {"n": 1}))
        self.assertEqual(("", ""), rv.headline("Odd", {}))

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
        self.addCleanup(setattr, rv, "CHUNK", rv.CHUNK)
        rv.CHUNK = 60
        seen, query = 0, {**self.ask, "session": SESSION}
        while True:
            got = self.runs.log(query)
            seen += len(got["entries"])
            query["from"] = str(got["next"])
            if not got["more"]:
                break
        self.assertEqual(20, seen)

    def test_one_entry_is_cut_at_the_limit(self):
        self.transcript(returned("y" * (rv.CUT + 5)))
        self.assertLess(len(self.runs.log(self.ask)["entries"][0]["text"]), rv.CUT + 40)

    def test_a_subagent_has_a_log_of_its_own(self):
        path = self.transcript(said("parent"))
        agents = path.with_suffix("") / "subagents"
        self.put(agents / "agent-a1.jsonl", json.dumps(said("child")) + "\n")
        self.put(agents / "agent-a1.meta.json", {"description": "Review round 1"})
        self.assertEqual([{"id": "agent-a1", "title": "Review round 1"}], self.runs.log(self.ask)["agents"])
        self.assertEqual("child", self.runs.log({**self.ask, "agent": "agent-a1"})["entries"][0]["text"])

    def test_nothing_outside_the_listed_runs_is_read(self):
        self.transcript(said("one"))
        for query in ({"repo": "../shop"}, {"repo": "absent"}, {"run": "../x"}, {"group": "B9"},
                      {"agent": "../../secret"}, {"agent": "agent-none"}):
            with self.subTest(query), self.assertRaises(rv.NotFound):
                self.runs.log({**self.ask, **query})
        self.state(session_id="../../secret", worktree="elsewhere")
        with self.assertRaises(rv.NotFound):
            self.runs.log(self.ask)


class ServerTests(Case):
    def setUp(self):
        super().setUp()
        self.server = rv.serve(self.root, 0, self.projects)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def get(self, path, host=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers={"Host": host or f"127.0.0.1:{self.port}"})
        answer = connection.getresponse()
        return answer, answer.read().decode()

    def test_it_listens_on_this_machine_only(self):
        self.assertEqual("127.0.0.1", self.server.server_address[0])

    def test_a_page_served_under_another_name_is_refused(self):
        for path in ("/", "/api/runs"):
            self.assertEqual(403, self.get(path, host=f"evil.example:{self.port}")[0].status)

    def test_the_page_runs_its_own_script_and_no_other(self):
        answer, text = self.get("/")
        policy = answer.headers["Content-Security-Policy"]
        nonce = policy.split("script-src 'nonce-")[1].split("'")[0]
        self.assertEqual((200, None), (answer.status, answer.headers["Access-Control-Allow-Origin"]))
        self.assertIn(f'<script nonce="{nonce}">', text)
        self.assertNotIn("NONCE", text)
        self.assertNotIn("unsafe", policy)

    def test_the_api_answers_in_json(self):
        answer, text = self.get("/api/runs")
        self.assertEqual((200, "shop"), (answer.status, json.loads(text)["nights"][0]["repo"]))
        answer, text = self.get(f"/api/log?repo=shop&run={RUN}&group=A1")
        self.assertEqual((404, ["error"]), (answer.status, list(json.loads(text))))


class PageTests(unittest.TestCase):
    def test_log_text_never_becomes_markup(self):
        page = (rv.HERE / "page.html").read_text(encoding="utf-8")
        for way in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(way, page)

    def test_every_dispatch_status_the_runs_hold_has_a_word(self):
        from dispatch_run import ACTIVE, CLOSED, HANDED
        page = (rv.HERE / "page.html").read_text(encoding="utf-8")
        for status in {*ACTIVE, *CLOSED, *HANDED, "verified", "merged-claimed"}:
            self.assertRegex(page, rf'(\b{status}|"{status}"): \[', status)


if __name__ == "__main__":
    unittest.main()
