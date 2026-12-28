import json
import time
import unittest
from unittest import mock

from viewer import read_journal, shared
from viewer.cases import OTHER, SESSION, Case, called, returned, said
from viewer.test_compactions import compacted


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


def texts(got):
    return [entry["text"] or entry["title"] for entry in got["entries"]]


class PieceTests(Case):
    """A journal longer than one answer, whose pieces are of five entries."""

    def setUp(self):
        super().setUp()
        for name, value in (("PIECE", 5), ("BEFORE", 2)):
            self.enterContext(mock.patch.object(read_journal, name, value))
        self.enterContext(mock.patch.object(read_journal.earlier, "__defaults__", (None, 5)))

    def log(self, **query):
        return self.runs.log({**self.ask, "session": SESSION, **{name: str(value) for name, value in query.items()}})

    def counted(self, **query):
        """An answer with its numbers, which the first reading of a journal gives once it is over."""
        for _ in range(500):
            got = self.log(count=1, **query)
            if got["numbers"]:
                return got
            time.sleep(0.01)
        self.fail("never counted")

    def test_the_newest_come_first_and_the_older_before_what_is_held(self):
        self.transcript(*[said(f"n{n}") for n in range(12)])
        got = self.log()
        self.assertEqual([f"n{n}" for n in range(7, 12)], texts(got))
        self.assertEqual((True, True, False), (got["reset"], got["older"], got["more"]))
        seen = texts(got)
        while got["older"]:
            got = self.log(before=got["first"])
            self.assertFalse(got["reset"])
            seen = texts(got) + seen
        self.assertEqual([f"n{n}" for n in range(12)], seen)

    def test_a_piece_ends_at_its_bytes_and_a_longer_line_comes_whole(self):
        path = self.transcript(said("a"), said("b" * 900), said("c"), said("d"))
        with open(path, "ab") as handle:
            handle.write(b'{"type": "assis')
        with mock.patch.object(read_journal, "CHUNK", 400):
            got, seen = self.log(), []
            while True:
                seen = [text[0] for text in texts(got)] + seen
                if not got["older"]:
                    break
                got = self.log(before=got["first"])
        self.assertEqual(["a", "b", "c", "d"], seen)

    def test_an_entry_keeps_its_place_whatever_piece_it_comes_in(self):
        self.transcript(*[
            {"type": "assistant", "message": {"content": [{"type": "text", "text": f"{n}{part}"} for part in "ab"]}}
            for n in range(6)])
        got = self.log()
        places = {}
        while True:
            for entry in got["entries"]:
                self.assertEqual(entry["text"], places.setdefault(entry["place"], entry["text"]))
            if not got["older"]:
                break
            got = self.log(before=got["first"])
        self.assertEqual(12, len(places))

    def test_a_place_far_back_is_opened_with_what_is_about_it(self):
        self.transcript(*[said(f"n{n}") for n in range(40)])
        got = self.log()
        while "n10" not in texts(got):
            got = self.log(before=got["first"])
        place = next(entry["place"] for entry in got["entries"] if entry["text"] == "n10")
        with mock.patch.object(read_journal, "CHUNK", 600):
            got = self.log(at=place)
            seen = texts(got)
            self.assertEqual(
                (["n8", "n9", "n10"], True, True, True),
                (seen[:3], got["reset"], got["older"], got["more"]))
            while got["more"]:
                got = self.log(**{"from": got["next"]})
                seen += texts(got)
        self.assertEqual([f"n{n}" for n in range(8, 40)], seen)

    def test_the_numbers_are_of_the_whole_journal(self):
        link = {"type": "pr-link", "prNumber": 5}
        self.transcript(link, *[said(f"n{n}") for n in range(10)], link)
        got = self.log()
        self.assertIsNone(got["numbers"])
        got = self.counted(**{"from": got["next"], "first": got["first"]})
        self.assertEqual({"all": 11, "found": 11, "before": 7, "after": 0}, got["numbers"])

    def test_a_long_journal_is_sifted_here(self):
        path = self.transcript(
            *[said(f"{'needle' if n % 3 == 0 else 'hay'} n{n}") for n in range(30)],
            called("Bash", command="needle"))
        got = self.log(q="needle")
        self.assertEqual([f"needle n{n}" for n in (18, 21, 24, 27)] + ["needle"], texts(got))
        self.assertEqual({"all": 31, "found": 11, "before": 6, "after": 0}, got["numbers"])
        got = self.log(q="needle", before=got["first"])
        self.assertEqual([f"needle n{n}" for n in (3, 6, 9, 12, 15)], texts(got))
        got = self.log(q="needle", before=got["first"])
        self.assertEqual((["needle n0"], False), (texts(got), got["older"]))
        self.assertEqual(["needle"], texts(self.log(q="needle", kind="tool result")))
        got = self.log(q="needel")
        self.assertEqual((11, True), (got["numbers"]["found"], got["similar"]))
        with open(path, "a", encoding="utf-8") as handle:
            handle.writelines(json.dumps(said(text)) + "\n" for text in ("hay", "needle new"))
        newer = self.log(q="needle", **{"from": got["next"]})
        self.assertEqual((["needle new"], 12, 33), (texts(newer), newer["numbers"]["found"], newer["numbers"]["all"]))

    def test_what_a_short_journal_is_sifted_by_is_left_to_the_page(self):
        self.transcript(said("one"), said("two"))
        got = self.log(q="one")
        self.assertEqual((["one", "two"], False), (texts(got), got["sifted"]))

    def test_what_comes_under_a_compaction_is_found_by_its_words(self):
        fold = {"type": "user", "isCompactSummary": True, "message": {"content": "the harbour"}}
        path = self.transcript(*[said(f"n{n}") for n in range(8)], compacted(), *[said(f"m{n}") for n in range(8)])
        got = self.log(q="harbour")
        self.assertEqual([], got["entries"])
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(fold) + "\n")
        got = self.log(q="harbour", **{"from": got["next"]})
        self.assertEqual(
            (["compact", "fold"], 17),
            ([entry["kind"] for entry in got["entries"]], got["numbers"]["all"]))

    def test_a_sifted_piece_begins_with_a_line(self):
        self.transcript(*[
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": f"needle {n}{part}"} for part in "ab"]}}
            for n in range(8)])
        got = self.log(q="needle")
        seen = texts(got)
        while got["older"]:
            got = self.log(q="needle", before=got["first"])
            seen = texts(got) + seen
        self.assertEqual([f"needle {n}{part}" for n in range(8) for part in "ab"], seen)

    def test_an_exact_word_puts_the_similar_ones_away(self):
        path = self.transcript(*[said(f"needle {n}") for n in range(9)])
        got = self.log(q="needel")
        self.assertEqual((9, True), (got["numbers"]["found"], got["similar"]))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(said("needel")) + "\n")
        got = self.log(q="needel", **{"from": got["next"]})
        self.assertEqual((["needel"], 1, False), (texts(got), got["numbers"]["found"], got["similar"]))

    def test_a_text_is_found_as_it_is_written_and_as_it_is_shown(self):
        self.transcript(
            said("the **red** `panel` of [the *house*](https://a.b/c) 2*3"),
            *[said(f"n{n}") for n in range(8)])
        for words in ('"the red panel of"', '"the **red**"', '"of the house"', '"the house 2*3"', '"a.b/c"'):
            self.assertEqual(1, self.log(q=words)["numbers"]["found"], words)
        self.assertEqual(0, self.log(q='"23"')["numbers"]["found"])

    def test_a_shorter_file_is_counted_anew(self):
        self.transcript(*[said(f"needle{n}") for n in range(20)])
        self.assertEqual(20, self.log(q="needle")["numbers"]["all"])
        self.transcript(*[said(f"needle{n}") for n in range(9)])
        self.assertEqual(9, self.log(q="needle")["numbers"]["all"])


if __name__ == "__main__":
    unittest.main()
