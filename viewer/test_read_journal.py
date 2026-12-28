import json
import unittest

from viewer import read_journal, shared
from viewer.cases import OTHER, SESSION, Case, called, returned, said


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


if __name__ == "__main__":
    unittest.main()
