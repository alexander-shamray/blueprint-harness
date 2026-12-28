"""The index over every journal, on made-up ones."""

import builtins
import json
import os
import random
import sqlite3
import subprocess
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest import mock

from viewer import read_journal, run_viewer as rv, search_index as si
from viewer.cases import OTHER, RUN, SEARCH_DRIVER, SESSION, Case, ScriptCase, called, returned
from viewer.cases import said as said_at
from dispatch_run import project_slug

NOW = datetime.now(timezone.utc)


def ago(**how):
    return (NOW - timedelta(**how)).isoformat()


def said(text, at=None):
    return said_at(text, at or ago(minutes=5))


class IndexCase(Case):
    def setUp(self):
        super().setUp()
        self.path = self.root / "artifacts" / "viewer" / "search.db"
        self.index = si.Index(self.path, read_journal.entries)

    def journal(self, name, *records, **about):
        """A session's file by itself, as the runs would name it."""
        path = self.projects / "made-up" / f"{name}.jsonl"
        self.put(path, "".join(json.dumps(record) + "\n" for record in records))
        return {path: si.Journal(**{"repo": "shop", "run": RUN, "group": name, "title": name, "session": name, **about})}

    def look(self, text, **how):
        return si.search(self.path, si.Asked(text, **how), read_journal.entries)

    def found(self, text, **how):
        return [hit["text"] for group in self.look(text, **how)["groups"] for hit in group["hits"]]

    def rows(self, asked):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(asked).fetchall()


class OwnTests(IndexCase):
    """Who may read what the viewer keeps."""

    def readers(self, path):
        """The accounts a file or a folder lets in, or its mode."""
        if os.name != "nt":
            return oct(path.stat().st_mode & 0o777)
        # The first line begins with the path, and each is one account's but the last, a count.
        said = subprocess.run([r"C:\Windows\System32\icacls.exe", str(path)], capture_output=True, check=True).stdout
        return [line.replace(os.fsencode(str(path)), b"").strip().partition(b":(")[0].lower()
                for line in said.splitlines() if b":(" in line]

    def alone(self, *paths):
        me = subprocess.run([r"C:\Windows\System32\whoami.exe"], capture_output=True, check=True).stdout.strip().lower() \
            if os.name == "nt" else None
        for path in paths:
            with self.subTest(path.name):
                self.assertEqual([me] if me else "0o700" if path.is_dir() else "0o600", self.readers(path))

    def test_the_index_and_what_lies_beside_it_are_the_owners_alone(self):
        folder = self.path.parent
        self.put(folder / "usage-history.json", "{}")
        self.put(self.path, "an index of before")
        if os.name == "nt":
            subprocess.run(
                [r"C:\Windows\System32\icacls.exe", str(self.root), "/grant", "*S-1-5-11:(OI)(CI)M"],
                capture_output=True,
                check=True)
        else:
            folder.chmod(0o755)
            self.path.chmod(0o644)
        self.assertGreater(len(self.readers(self.path)), 1)
        seen = []

        def look():
            if not seen:
                seen.extend(folder.iterdir())
                self.alone(folder, *seen)
        self.index.refresh(self.journal("a", said("the red panel")), look)
        self.assertLessEqual(
            {"search.db", "search.db-wal", "search.db-shm", "usage-history.json"},
            {path.name for path in seen})
        self.assertEqual(1, len(self.found("panel")))
        rv.key_of(self.root)
        self.alone(folder, *folder.iterdir())

    def test_a_key_that_others_could_have_written_is_made_again(self):
        path = self.path.parent / "key"
        self.put(path, "k" * 43)
        path.parent.chmod(0o755)
        # The pass over the journals may be the first to come there.
        self.index.refresh({})
        self.assertFalse(path.exists())
        made = rv.key_of(self.root)
        self.assertNotEqual("k" * 43, made)
        self.assertEqual(made, rv.key_of(self.root))

    @unittest.skipUnless(os.name == "nt", "an access list")
    def test_rights_of_a_files_own_go_and_those_of_the_folders_own_are_refused(self):
        folder = self.path.parent
        self.put(self.path, "")

        def let_in(path):
            subprocess.run(
                [r"C:\Windows\System32\icacls.exe", str(path), "/grant", "*S-1-5-11:R"],
                capture_output=True,
                check=True)
        let_in(self.path)
        ran = subprocess.run
        with mock.patch.object(
            si.subprocess,
            "run",
            lambda line, **how: subprocess.CompletedProcess(line, 5, b"")
            if "/reset" in line else ran(line, **how)
        ):
            for _ in range(2):
                with self.assertRaisesRegex(OSError, "ended with 5"):
                    si.own(folder)
        si.own(folder)
        self.alone(folder, self.path)
        let_in(folder)
        with self.assertRaisesRegex(OSError, "lets in others"):
            si.own(folder)

    def test_an_index_whose_folder_cannot_be_kept_is_not_written(self):
        with mock.patch.object(si, "own", side_effect=OSError("on purpose")), self.assertRaises(OSError):
            self.index.refresh(self.journal("a", said("the red panel")))
        self.assertFalse(self.path.exists())


class PassTests(IndexCase):
    def test_a_line_added_is_found_after_the_next_pass_which_reads_the_new_bytes_alone(self):
        journals = self.journal("a", said("the red panel", ago(hours=2)))
        [path] = journals
        self.index.refresh(journals)
        self.assertEqual([], self.found("lantern"))
        before = path.stat().st_size
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(said("a blue lantern", ago(hours=1))) + "\n" + "{half a line")
        read = []

        def spied(*args):
            handle = builtins.open(*args)
            inner = handle.read
            wrapped = mock.MagicMock(wraps=handle)
            wrapped.__enter__.return_value = wrapped
            wrapped.__exit__.side_effect = lambda *_: handle.close()
            wrapped.read.side_effect = lambda size: read.append((handle.tell(), got := inner(size))) or got
            return wrapped
        with mock.patch.object(si, "open", spied, create=True):
            self.index.refresh(journals)
        self.assertEqual([(before, path.read_bytes()[before:])], read)
        self.assertEqual(["  a blue lantern"], self.found("lantern"))
        self.assertEqual(["  the red panel"], self.found("panel"))

    def test_a_journal_that_did_not_grow_is_not_opened(self):
        journals = self.journal("a", said("one"))
        self.index.refresh(journals)
        with mock.patch.object(si, "open", side_effect=AssertionError, create=True):
            self.index.refresh(journals)

    def test_a_deleted_journal_is_not_found_even_before_the_next_pass(self):
        journals = self.journal("a", said("the red panel"))
        [path] = journals
        self.index.refresh(journals)
        path.unlink()
        self.assertEqual([], self.found("panel"))
        self.index.refresh(journals)
        self.assertEqual(([], []), (self.found("panel"), self.rows("SELECT * FROM files")))

    def test_a_shorter_file_is_another_one_and_is_read_from_its_start(self):
        journals = self.journal("a", said("the red panel"), said("the blue lantern"))
        self.index.refresh(journals)
        self.journal("a", said("a green door"))
        self.index.refresh(journals)
        self.assertEqual(([], [], ["  a green door"]), tuple(map(self.found, ("panel", "lantern", "door"))))

    def test_a_task_named_anew_is_shown_so_and_one_as_it_was_is_not_written(self):
        journals = self.journal("a", said("the red panel"))
        self.index.refresh(journals)
        [about] = journals.values()
        about.title = "another name"
        self.index.refresh(journals)
        self.assertEqual(["another name"], [group["title"] for group in self.look("panel")["groups"]])
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TRIGGER told BEFORE UPDATE OF title ON files BEGIN SELECT RAISE(FAIL, 'written'); END")
        self.index.refresh(journals)

    def test_a_journal_no_run_names_goes_at_the_second_pass_that_finds_it_so(self):
        journals = self.journal("a", said("the red panel"))
        self.index.refresh(journals)
        self.index.refresh({})
        self.assertEqual(1, len(self.found("panel")))
        # Named again between, it starts over.
        for given, count in ((journals, 1), ({}, 1), ({}, 0)):
            self.index.refresh(given)
            self.assertEqual(count, len(self.found("panel")))

    def test_what_is_older_than_the_days_kept_is_let_go_of_and_never_taken(self):
        journals = self.journal("a", said("an old panel", ago(days=40)), said("a new panel", ago(days=2)))
        gone = self.journal("b", said("a new panel of a file not written since", ago(days=1)))
        old = time.time() - 31 * 86400
        for path in gone:
            os.utime(path, (old, old))
        self.index.refresh({**journals, **gone})
        self.assertEqual(["  a new panel"], self.found("panel"))
        with mock.patch.object(si, "KEPT_DAYS", 1):
            self.index.refresh(journals)
        self.assertEqual(([], []), (self.found("panel"), self.rows("SELECT * FROM days")))

    def test_past_its_bound_the_oldest_days_go_and_what_they_held_is_not_read_again(self):
        letters = random.Random(1)

        def day(n):
            return [said(f"day{n} " + "".join(letters.choices("abcdefghijklmnopqrstuvwxyz ", k=15000)), ago(days=n))
                    for _ in range(8)]
        self.index.bound = 1_200_000
        journals = self.journal("a", *day(5), *day(4), *day(3), *day(2), *day(1))
        with mock.patch.object(si, "CHUNK", 130_000):
            self.index.refresh(journals)
        with closing(si.connect(self.path)) as db:
            pages, free, size = (db.execute(f"PRAGMA {name}").fetchone()[0]
                                 for name in ("page_count", "freelist_count", "page_size"))
        self.assertLessEqual((pages - free) * size, 1_200_000)
        self.assertEqual(([], True), (self.found("day5"), bool(self.found("day1"))))
        self.assertGreater(self.look("")["state"]["floor"], (NOW - timedelta(days=5)).timestamp() * 1000)

    def test_a_file_that_is_no_index_or_another_versions_is_made_again(self):
        journals = self.journal("a", said("the red panel"))
        self.path.parent.mkdir(parents=True)
        for spoil in (lambda: self.path.write_bytes(b"no database at all" * 500), lambda: self.other_version()):
            spoil()
            self.assertIsNone(self.look("panel")["state"])
            self.index.refresh(journals)
            self.assertEqual(1, len(self.found("panel")))

    def other_version(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version = 99")

    def test_a_locked_index_is_not_made_again(self):
        journals = self.journal("a", said("the red panel"))
        self.index.refresh(journals)
        with mock.patch.object(self.index, "_pass", side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaises(sqlite3.OperationalError):
                self.index.refresh(journals)
        self.assertEqual(1, len(self.found("panel")))

    def test_it_says_how_far_it_has_come(self):
        self.assertIsNone(self.look("")["state"])
        journals = {**self.journal("a", said("one " * 100)), **self.journal("b", said("two " * 100))}
        total, seen = sum(path.stat().st_size for path in journals), []
        with mock.patch.object(si, "CHUNK", 200):
            self.index.refresh(journals, lambda: seen.append(self.look("")["state"]))
        self.assertEqual([None, 0], [seen[0]["until"], seen[0]["left"]])
        self.assertTrue(0 < seen[1]["left"] < total, seen)
        state = self.look("")["state"]
        self.assertEqual(0, state["left"])
        self.assertLess(abs(state["until"] / 1000 - time.time()), 60)

    def test_odd_records_do_not_stop_it(self):
        journals = self.journal(
            "a",
            said("half \ud800 a pair"),
            {"type": "assistant", "timestamp": 7, "message": {"content": [{"type": "text", "text": "no time"}]}},
            7,
            [],
            said("a \0 zero", "never"),
            said("later", "2999-01-01T00:00:00Z"))
        self.index.refresh(journals)
        self.assertEqual([1, 1, 1, 1], [len(self.found(word)) for word in ("half", "time", "zero", "later")])
        self.assertLessEqual(max(row[0] for row in self.rows("SELECT at FROM entries")), time.time() * 1000 + 6e4)


class WhatIsIndexedTests(IndexCase):
    """What the page can show, and no other session of the machine."""

    def test_the_groups_the_conductors_and_their_subagents(self):
        main = self.transcript(said("the red panel"))
        agent = main.with_suffix("") / "subagents" / "agent-a1.jsonl"
        self.put(agent, json.dumps(said("the panel of an agent")) + "\n")
        self.put(agent.with_suffix(".meta.json"), {"description": "Review round 1"})
        self.put(self.root / "artifacts" / "conduct" / RUN / "state.json", {"sessions": [OTHER]})
        own = self.projects / project_slug(str(self.root))
        self.put(own / f"{OTHER}.jsonl", json.dumps(said("the conductor's panel")) + "\n")
        # Sessions of the same directories that no run names.
        for folder in (self.folder, own, self.projects / "elsewhere"):
            self.put(folder / f"{SESSION.replace('1', '7')}.jsonl", json.dumps(said("the owner's panel")) + "\n")
        self.index.refresh(self.runs.journals())
        groups = {(g["repo"], g["run"], g["group"], g["title"]): sorted((h["agent"], h["about"], h["session"]) for h in g["hits"])
                  for g in self.look("panel")["groups"]}
        self.assertEqual(
            {
                ("shop", RUN, "A1", "A title"): [("", "", SESSION), ("agent-a1", "Review round 1", SESSION)],
                ("conduct", RUN, "", "Оркестратор"): [("", "", OTHER)]},
            groups)
        self.assertEqual([], self.found("owner's"))
        self.assertEqual(3, len(self.rows("SELECT * FROM files")))

    def test_a_run_not_written_for_longer_than_the_days_kept_is_passed_over(self):
        self.transcript(said("the red panel"))
        self.assertEqual(1, len(self.runs.journals()))
        old = time.time() - 31 * 86400
        os.utime(self.night / "state.json", (old, old))
        self.assertEqual({}, self.runs.journals())

    def test_every_run_it_leads_to_is_in_the_pages_whole_list(self):
        old = time.time() - 31 * 86400
        for n in range(4):
            for base in (self.repo / "artifacts" / "dispatch", self.root / "artifacts" / "conduct"):
                directory = base / f"2025120{n + 1}-010101"
                self.put(directory / "state.json", {"groups": {"A1": self.entry}, "sessions": [SESSION]})
                self.put(directory / "report.md", "done")
                if not n:
                    os.utime(directory / "state.json", (old, old))
        self.put(self.projects / project_slug(str(self.root)) / f"{SESSION}.jsonl", "")

        def listed(*asked):
            got = self.runs.overview(*asked)
            return [len(got["nights"]), len(got["conducts"])]
        self.assertEqual([[1, 1], [4, 3]], [listed(1), listed(1, True)])

    def test_an_entry_is_told_by_its_place_in_the_log_the_page_reads(self):
        pull = {"type": "pr-link", "prNumber": 5, "timestamp": ago(hours=1)}
        path = self.transcript(
            said("one"),
            pull,
            called("Bash", command="ls lantern"),
            pull,
            returned("a lantern", error=True))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("not json\n" + json.dumps(said("the last lantern")) + "\n")
        self.index.refresh(self.runs.journals())
        read = self.runs.log(self.ask)["entries"]
        shown = {entry["place"]: entry for entry in read}
        hits = [hit for group in self.look("lantern")["groups"] for hit in group["hits"]]
        self.assertEqual(
            [("say", "the last lantern"), ("error", "a lantern"), ("tool", "ls lantern")],
            [(shown[hit["place"]]["kind"], shown[hit["place"]]["text"] or shown[hit["place"]]["title"]) for hit in hits])
        # The page shows a pull request named twice in a row once.
        self.assertEqual(
            [read[1]["place"]],
            [hit["place"] for group in self.look('"PR #5"')["groups"] for hit in group["hits"]])


class SearchTests(IndexCase):
    def given(self, *texts):
        self.index.refresh(self.journal("a", *[said(text, ago(minutes=n)) for n, text in enumerate(texts)]))

    def test_a_query_is_text_whatever_signs_it_holds(self):
        texts = [
            'say "red" OR blue',
            "NEAR(red blue)",
            "text: red*",
            "x'); DROP TABLE entries; --",
            "a AND NOT b",
            "^red - {blue}",
            "100% a_b"]
        self.given(*texts)
        for query, wanted in (
            ('"NEAR("', 1),
            ("text:", 1),
            ("red*", 1),
            ("DROP TABLE entries;", 1),
            ("');", 1),
            ("AND NOT", 1),
            ("^red", 1),
            ("{blue}", 1),
            ("OR", 1),
            ('" OR "', 1),
            ("a_b", 1),
            ("%", 1),
            ("*", 1),
            ("entries; --", 1),
            ("red\" OR \"zebra", 0),
            ("\0", 0),
            ("'", 1),
            ("((((", 0),
            ("\\", 0),
            ("red\ud800", 0)
        ):
            with self.subTest(query):
                self.assertEqual(wanted, len(self.found(query)))
        self.assertEqual(len(texts), self.rows("SELECT count(*) FROM entries")[0][0])
        self.look("a" * 5000)
        self.look("ab " * 2000)

    def test_a_word_of_one_or_two_letters_is_found_at_the_end_too_and_where_it_is_in_nearly_all(self):
        self.given("ends in up", "a cup of tea", "nothing")
        self.assertEqual(["  ends in up", "  a cup of tea"], self.found("up"))
        self.assertEqual(["  a cup of tea"], self.found("ea"))
        with mock.patch.object(si, "SHORT", 1):
            self.assertEqual(["  ends in up", "  a cup of tea"], self.found("up"))
            self.assertEqual(["  a cup of tea"], self.found("p tea"))

    def test_the_newest_come_first_by_their_task_and_what_is_left_out_is_said(self):
        many = [said(f"panel {n}", ago(minutes=60 - n)) for n in range(9)]
        self.index.refresh({
            **self.journal("a", *many),
            **self.journal("b", said("panel b", ago(minutes=1)), said("panel c", ago(days=3)))})
        got = self.look("panel")
        self.assertEqual(
            [("b", ["  panel b", "  panel c"], False), ("a", [f"  panel {n}" for n in (8, 7, 6, 5, 4)], True)],
            [(g["group"], [h["text"] for h in g["hits"]], g["more"]) for g in got["groups"]])
        self.assertFalse(got["full"])
        with mock.patch.object(si, "SHOWN", 3):
            self.assertTrue(self.look("panel")["full"])

    def test_an_entry_that_would_not_be_shown_is_no_more_of_what_was_found(self):
        reeds = [said(f"reed {n}", ago(minutes=n)) for n in range(1, 7)]
        self.index.refresh({**self.journal("a", *reeds), **self.journal("b", returned("sedge"), said("sedge"))})
        with mock.patch.object(si, "SHOWN", 5):
            got = self.look("reed")
        self.assertEqual((False, True), (got["full"], got["groups"][0]["more"]))
        for kinds, full in ((("say",), False), ((), True)):
            with self.subTest(kinds), mock.patch.object(si, "SHOWN", 1):
                self.assertEqual(full, self.look("sedge", kinds=kinds)["full"])

    def test_the_filters_narrow_what_is_searched_the_similar_with_it(self):
        self.index.refresh({
            **self.journal("a", said("red panel", ago(days=3)), returned("panel", error=True)),
            **self.journal("b", said("red pnael", ago(hours=1)), repo="shed", run="20260102-010101")})
        self.assertEqual(2, len(self.found("panel")))
        self.assertEqual(["  red pnael"], self.found("panel", repo="shed"))
        self.assertEqual(["  red pnael"], self.found("panel", run="20260102-010101"))
        self.assertEqual(["  red panel"], self.found("panel", kinds=("say",)))
        self.assertEqual(["  red pnael"], self.found("panel", kinds=("say",), since=int((time.time() - 86400) * 1000)))
        self.assertEqual(
            [{"repo": "shed", "run": "20260102-010101"}, {"repo": "shop", "run": RUN}],
            self.look("")["runs"])

    def test_a_search_out_of_time_says_so_and_calls_nothing_similar(self):
        self.given("the red panel")
        with mock.patch.object(si, "BUDGET", -1):
            got = self.look("panel")
        self.assertEqual((True, False, []), tuple(got[k] for k in ("cut", "similar", "groups")))

    def test_the_time_is_kept_where_no_entry_is_met(self):
        self.given("the red panel")
        clock, late = time.monotonic, []
        # The time runs out in the walk over the words, in a statement, and on a day that holds nothing.
        with mock.patch.object(si.time, "monotonic", lambda: clock() + 60 * len(late)):
            with mock.patch.object(si, "similar", lambda *given: late.append(1) or given[-1]()):
                self.assertEqual((True, []), tuple(self.look("pnael")[k] for k in ("cut", "groups")))
            endless = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT count(*) FROM n"
            for spend in (lambda db, *_: late.append(1) or db.execute(endless).fetchone(), lambda *_: late.append(1)):
                with mock.patch.object(si, "asked_of", spend), mock.patch.object(
                    si,
                    "terms_of",
                    lambda _: [[si.Form("panel")]]
                ):
                    self.index.refresh(self.journal("b", said("another day", ago(days=2))))
                    self.assertTrue(self.look("panel")["cut"])

    def test_what_is_shown_of_a_long_entry_holds_every_word(self):
        self.given("x " * 500 + "red\npanel" + " y" * 500 + " lantern " + "z " * 500)
        [text] = self.found("panel lantern")
        self.assertTrue("red panel" in text and "lantern" in text and len(text) < 700, text)
        [text] = self.found("lantren")
        self.assertIn("lantern", text)

    def test_many_entries_of_one_time_are_all_kept_in_their_order(self):
        self.index.refresh(self.journal("a", *[said(f"panel {n}", ago(hours=1)) for n in range(300)]))
        with mock.patch.object(si, "EACH", 1000), mock.patch.object(si, "SHOWN", 1000):
            self.assertEqual([f"  panel {n}" for n in reversed(range(300))], self.found("panel"))


class RulesTests(ScriptCase, IndexCase):
    """The server finds what the page's own search would: README.md, *What a search finds*."""

    def setUp(self):
        IndexCase.setUp(self)

    def test_it_finds_what_the_page_finds(self):
        draw = random.Random(7)
        words = [
            "panel",
            "search",
            "viewer",
            "sandwich",
            "conductor",
            "wrong-layout",
            "main",
            "сборка",
            "ёлка",
            "задача",
            "журнал",
            "run_viewer.py",
            "#1410",
            "abcde1f",
            "shop#14",
            "pre-commit",
            "up",
            "consideration",
            "main.py"]

        def spoilt(word):
            for _ in range(draw.choice((0, 1, 1, 2, 3))):
                at, letter = draw.randrange(len(word)), draw.choice("aeisnроа")
                word = draw.choice((
                    word[:at] + word[at + 1:],
                    word[:at] + letter + word[at:],
                    word[:at] + letter + word[at + 1:],
                    word[:at] + word[at:at + 2][::-1] + word[at + 2:])) or "a"
            return word

        def typed(word):
            how = draw.random()
            return f'"{word}"' if how < 0.1 else word.translate(si.TO_LATIN if word[0] > "z" else si.TO_RUSSIAN) if how < 0.3 else word
        cases = [[
            " ".join(typed(spoilt(draw.choice(words))) for _ in range(draw.choice((1, 1, 2)))),
            [" ".join(spoilt(draw.choice(words)) + draw.choice(("", "s", ",")) for _ in range(draw.choice((1, 2, 4)))) for _ in range(6)]]
                 for _ in range(400)]
        # The entry's text is its tool, its title and what it says, so two spaces come before it.
        journals = {}
        for n, (_, texts) in enumerate(cases):
            journals.update(self.journal(
                f"c{n}",
                *[said(text, ago(minutes=m)) for m, text in enumerate(texts)],
                run=f"r{n}"))
        self.index.refresh(journals)
        each = mock.patch.object(si, "EACH", 10)
        each.start()
        self.addCleanup(each.stop)
        page, alike = self.drive(SEARCH_DRIVER, cases), 0
        for n, ((query, texts), [want]) in enumerate(zip(cases, page, strict=True)):
            got = self.look(query, run=f"r{n}")
            with self.subTest(query, texts=texts):
                self.assertEqual(
                    sorted(want["all"]),
                    sorted(hit["text"].strip() for g in got["groups"] for hit in g["hits"]))
                self.assertEqual("похожие" in want["said"], got["similar"])
            alike += got["similar"]
        self.assertGreater(alike, 20)


class FillTests(IndexCase):
    def test_a_pass_waits_while_the_machine_is_overloaded_and_reads_it_once_a_minute(self):
        self.transcript(said("the red panel"))
        order = []

        def refresh(_, wait):
            for _ in range(3):
                wait()
                order.append("step")
            raise KeyboardInterrupt
        over = iter(["overloaded", None])
        with mock.patch.object(
            si.Index,
            "refresh",
            side_effect=lambda journals, wait: refresh(journals, wait)
        ), \
                mock.patch.object(read_journal, "machine", dict), mock.patch.object(
                    read_journal,
                    "overload",
                    lambda _: order.append("read") or next(over)), \
                mock.patch.object(time, "sleep", lambda _: order.append("sleep")), mock.patch.object(
                    time,
                    "monotonic",
                    self.clock(order)):
            with self.assertRaises(KeyboardInterrupt):
                self.runs.fill()
        self.assertEqual(["read", "sleep", "read", "step", "step", "step"], order)

    @staticmethod
    def clock(order):
        return lambda: 1000 + read_journal.CALM_EVERY * order.count("sleep")

    def test_the_process_that_fills_it_ends_with_the_viewer_and_is_begun_again_where_it_ended(self):
        # At the lowest priority a busy machine gives the process no turn for a minute and more, whatever the code does.
        if os.name == "nt":
            self.enterContext(mock.patch.object(
                subprocess,
                "IDLE_PRIORITY_CLASS",
                subprocess.NORMAL_PRIORITY_CLASS))
        filler = rv.Filler(self.root)
        filler()
        first = filler.child
        self.addCleanup(lambda: (filler.child.kill(), filler.child.wait(), filler.child.stdin.close()))
        filler()
        self.assertIs(first, filler.child)
        end = time.monotonic() + 60
        while (self.look("")["state"] or {}).get("until") is None and time.monotonic() < end:
            time.sleep(0.05)
        self.assertIsNotNone(self.look("")["state"])
        first.stdin.close()
        self.assertEqual(0, first.wait(30))
        filler()
        self.assertIsNot(first, filler.child)


if __name__ == "__main__":
    unittest.main()
