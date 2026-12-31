"""A compaction of an executor's context, and the other lines nobody wrote, in its journal and on its card."""

import itertools
import json
import os
import shutil
import unittest
from datetime import datetime, timedelta, timezone

from viewer import read_journal, search_index, test_page_memory as pages
from viewer.test_page_touch import InParts
from viewer.cases import RUN, SESSION, Case, ScriptCase, called, said
from viewer.whole_page import whole as whole_page
import conduct_board

SUMMARY = "This session is being continued from a previous conversation that ran out of context."
RELOAD = "(Reload of /ship: nothing was run. Below is the text loaded earlier in this conversation.)\n\nTake the tree"


def wrote(content, **fields):
    return {
        "type": "user",
        "timestamp": "2026-01-01T01:02:03Z",
        "message": {"role": "user", "content": content},
        **fields}


def compacted(at="2026-01-01T01:02:03Z", **about):
    return {
        "type": "system",
        "subtype": "compact_boundary",
        "content": "Conversation compacted",
        "isMeta": False,
        "timestamp": at,
        "compactMetadata": {"preTokens": 172_400, "postTokens": 31_800, "durationMs": 93_200, **about}}


def notice(summary, status="completed"):
    return wrote(
        f"<task-notification>\n<task-id>b1</task-id>\n<status>{status}</status>\n<summary>{summary}</summary>\n"
        "</task-notification>",
        origin={"kind": "task-notification"})


COMMAND = wrote("<command-message>ship</command-message>\n<command-name>/ship</command-name>\n<command-args>#7 the panel</command-args>")
BODY = wrote([{"type": "text", "text": "Take the tree from wherever it is"}], isMeta=True)
SQUEEZE = (
    compacted(),
    wrote(SUMMARY, isCompactSummary=True),
    called("Skill", skill="ship"),
    wrote(RELOAD, isMeta=True, sourceToolUseID="t1"))
JOURNAL = (
    COMMAND,
    BODY,
    said("first"),
    *SQUEEZE,
    said("second"),
    *SQUEEZE,
    notice('Background command "Run the suite" completed (exit code 0)'),
    *SQUEEZE,
    said("third"))
LINE = "Память сжата: 172 → 32 тыс. токенов, 1 мин 33 с"

FOLD_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
const box = $("log"), seen = {};
$("search").value = $("agent").value = ""; $("follow").checked = true; chosen = { key: "x", query: {} };
const rows = () => box.kids.filter(row => !row.hidden).toReversed().map(row => row.kids[1]);
const line = body => (body.tag === "details" ? body.kids[0] : body).textContent;
(async () => {
  for (const [kind, words] of given.asked) {
    $("kind").value = kind; $("search").value = words; quest = searchFor(words); cursor = 0;
    let first = true;
    for (const entries of given.parts) {
      fetch = async () => ({ ok: true, json: async () => ({ reset: first, next: 1, session: "s", agents: [], agent: "", entries }) });
      await log(); first = false;
    }
    seen[`${kind}/${words}`] = rows().map(line);
  }
  const folds = rows().filter(body => /^Память/.test(line(body)));
  process.stdout.write(JSON.stringify({ seen, folds: folds.map(body => body.kids.slice(1).map(kid => kid.textContent)), within: [...drawnAt].filter(([, row]) => /^Память/.test(line(row.kids[1]))).map(([place]) => place) }));
})();
"""


class EntryTests(unittest.TestCase):
    def one(self, record):
        [entry] = read_journal.entries(record)
        return entry

    def test_a_compaction_is_one_line_with_what_its_record_holds(self):
        for about, line in (
            ({}, LINE),
            ({"durationMs": 48_736}, "Память сжата: 172 → 32 тыс. токенов, 49 с"),
            ({"durationMs": None}, "Память сжата: 172 → 32 тыс. токенов"),
            ({"postTokens": None}, "Память сжата: 1 мин 33 с"),
            ({"preTokens": "x", "durationMs": 0}, "Память сжата")
        ):
            with self.subTest(about):
                entry = self.one(compacted(**about))
                self.assertEqual(("compact", line), (entry["kind"], entry["title"]))
        self.assertEqual("Память сжата", self.one({**compacted(), "compactMetadata": None})["title"])
        self.assertEqual([], read_journal.entries({"type": "system", "subtype": "stop_hook_summary"}))

    def test_what_claude_code_wrote_itself_is_no_task(self):
        for record, kind in (
            (wrote(SUMMARY, isCompactSummary=True), "fold"),
            (wrote(RELOAD, isMeta=True), "fold"),
            (BODY, "service"),
            (wrote([{"type": "text", "text": "Base directory for this skill: x"}], isMeta=True), "service"),
            (wrote("Another Claude session sent", isMeta=True, origin={"kind": "peer"}), "service"),
            (wrote("<local-command-stdout>x</local-command-stdout>"), "service"),
            (wrote([{"type": "text", "text": "[Request interrupted by user]"}]), "service")
        ):
            with self.subTest(record["message"]["content"]):
                self.assertEqual(kind, self.one(record)["kind"])

    def test_what_somebody_gave_is_a_task(self):
        for text, fields in (
            ("Do it", {}),
            ("да", {"origin": {"kind": "human"}}),
            ("Review the diff", {"isSidechain": True}),
            ('<channel source="plugin:telegram">да</channel>', {"isMeta": True, "origin": {"kind": "channel"}}),
            # Somebody's own words may quote what Claude Code writes.
            ("why (Reload of /ship and <command-name>/ship</command-name>?", {"origin": {"kind": "human"}})
        ):
            with self.subTest(text):
                self.assertEqual(
                    ("prompt", "", text),
                    tuple(self.one(wrote(text, **fields))[key] for key in ("kind", "title", "text")))

    def test_a_command_is_one_line_with_its_name(self):
        entry = self.one(COMMAND)
        self.assertEqual(
            ("prompt", "/ship", "#7 the panel", ""),
            tuple(entry[key] for key in ("kind", "tool", "title", "text")))
        bare = self.one(wrote("<command-name>/clear</command-name>\n  <command-message>clear</command-message>\n  <command-args></command-args>"))
        self.assertEqual(("prompt", "/clear", "", ""), tuple(bare[key] for key in ("kind", "tool", "title", "text")))
        long = self.one(wrote("<command-name>/x</command-name><command-args>one\ntwo</command-args>"))
        self.assertEqual(("one", "one\ntwo"), (long["title"], long["text"]))
        typed = self.one(wrote("<bash-input> git status</bash-input>"))
        self.assertEqual(
            ("prompt", "!", "git status", ""),
            tuple(typed[key] for key in ("kind", "tool", "title", "text")))
        for given, title in (
            ({"skill": "ship"}, "/ship"),
            ({"skill": "branch", "args": "#7 the panel\nmore"}, "/branch #7 the panel")
        ):
            self.assertEqual(
                ("Skill", title),
                tuple(self.one(called("Skill", **given))[key] for key in ("tool", "title")))

    def test_a_background_tasks_end_is_one_line_with_its_name_and_how_it_ended(self):
        for summary, status, line in (
            (
                'Background command "Run the suite" completed (exit code 0)',
                "completed",
                "«Run the suite» — закончена, код 0"),
            (
                'Background command "Run "a b" \n now" failed with exit code 2',
                "failed",
                '«Run "a b" now» — с ошибкой, код 2'),
            ('Agent "Review round 1" finished', "completed", "«Review round 1» — закончена"),
            ('Background command "x" was stopped', "killed", "«x» — остановлена"),
            ('Task "x" went', "odd", "«x» — odd"),
            ("Commit security review found: a", "", "Commit security review found: a")
        ):
            with self.subTest(summary):
                entry = self.one(notice(summary, status))
                self.assertEqual(
                    ("service", "Фоновая задача", line),
                    tuple(entry[key] for key in ("kind", "tool", "title")))
        self.assertEqual("", self.one(wrote("<task-notification>odd"))["title"])


@unittest.skipUnless(shutil.which("node"), "needs node")
class JournalTests(ScriptCase):
    def drawn(self, parts, *asked):
        at = itertools.count()
        return self.drive(
            FOLD_DRIVER,
            {
                "parts": [
                    [
                        {**entry, "place": f"{line}.{number}"} for record, line in zip(part, at)
                        for number, entry in enumerate(read_journal.entries(record))] for part in parts],
                "asked": asked or [["say prompt pr compact", ""], ["", ""]]})

    def test_the_messages_are_what_was_said_and_given_and_a_line_for_each_compaction(self):
        page = whole_page()
        self.assertEqual(2, page.count('<option value="say prompt pr compact">сообщения</option>'))
        whole = self.drawn([JOURNAL])
        self.assertEqual(
            ["/ship #7 the panel", "first", LINE, "second", LINE, LINE, "third"],
            whole["seen"]["say prompt pr compact/"])
        self.assertEqual([["Сводка", SUMMARY, "Служебное", RELOAD.replace("\n\n", "")]] * 3, whole["folds"])
        everything = whole["seen"]["/"]
        self.assertIn("Служебное Take the tree from wherever it is", everything)
        self.assertIn("Фоновая задача «Run the suite» — закончена, код 0", everything)
        self.assertEqual(
            [],
            [line for line in everything if "Задание" in line or "Reload" in line or "continued" in line])
        # What stands under a line comes in an answer of its own as well.
        self.assertEqual(whole, self.drawn([[record] for record in JOURNAL]))

    def test_a_word_of_the_summary_finds_the_compactions_line(self):
        for parts in ([JOURNAL], [[record] for record in JOURNAL]):
            shown = self.drawn(parts, ["say prompt pr compact", "continued"])
            self.assertEqual([LINE] * 3, shown["seen"]["say prompt pr compact/continued"])

    def test_a_command_given_nothing_is_its_name_alone(self):
        shown = self.drawn([[wrote("<command-name>/clear</command-name>"), wrote("<bash-input>ls</bash-input>")]])
        self.assertEqual(["/clear", "! ls"], [line.strip() for line in shown["seen"]["say prompt pr compact/"]])

    def test_a_reload_with_no_compaction_before_it_is_a_line_of_its_own(self):
        shown = self.drawn([[SQUEEZE[-1], said("on")]])
        self.assertEqual(
            {"say prompt pr compact/": ["on"], "/": [f"Служебное {RELOAD.splitlines()[0]}", "on"]},
            shown["seen"])
        # Nor does it go under the compaction of the journal that was open before.
        self.assertEqual([], shown["within"])


class SqueezedTests(Case):
    def setUp(self):
        super().setUp()
        self.put(self.night / "A1.pid", f"{os.getpid()}\n")
        self.state(status="running", session_id=None)

    def squeezed(self, *minutes_ago):
        at = datetime.now(timezone.utc)
        self.working()
        self.group()
        self.working(*(compacted((at - timedelta(minutes=ago)).isoformat()) for ago in minutes_ago))
        return self.group()["squeezed"]

    def test_the_third_compaction_within_half_an_hour_is_told_and_three_over_two_hours_are_not(self):
        for ago, count in (
            ((), 0),
            ((9, 5), 0),
            ((25, 9, 1), 3),
            ((29, 20, 15, 12, 9, 5, 1), 7),
            ((120, 60, 1), 0),
            ((90, 80, 70), 0),
            ((40, 20, 10, 1), 3)
        ):
            with self.subTest(ago):
                self.assertEqual(count, self.squeezed(*ago))

    def test_the_next_poll_adds_the_compactions_come_since(self):
        self.assertEqual(0, self.squeezed(9, 5))
        with open(self.folder / f"{SESSION}.jsonl", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(compacted(datetime.now(timezone.utc).isoformat())) + "\n" + json.dumps(compacted("no time")) + "\n")
        self.assertEqual(3, self.group()["squeezed"])
        self.assertNotIn("compactions", self.group())
        self.state(status="done")
        self.assertEqual(0, self.group()["squeezed"])


CARD_DRIVER = r"""
process.stdout.write(JSON.stringify(given.map(squeezed => {
  const text = node => typeof node === "string" ? node : (node.kids || []).map(text).join("");
  const night = { repo: "shop", run: "r", open: true }, group = { id: "A1", status: "running", title: "t", log: true, issues: [7], last: "now", squeezed };
  return text(groupTask(night, group)).match(/память.*минут/)?.[0] ?? null; })));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class CardTests(ScriptCase):
    def test_the_card_says_how_often(self):
        self.assertEqual(
            [None, "память сжимается часто: 3 раза за 30 минут", "память сжимается часто: 7 раз за 30 минут"],
            self.drive(CARD_DRIVER, [0, 3, 7]))
        self.assertEqual(timedelta(minutes=30), conduct_board.SQUEEZE)


PAGE_CASES = r"""
const cases = {};
cases["a hit in what stands under a compaction opens its line"] = async () => {
  const log = [{ kind: "say", title: "", text: "one" }, { kind: "compact", title: "Память сжата", text: "" }, { kind: "fold", tool: "Сводка", title: "", text: "the **red** panel" },
    { kind: "say", title: "", text: "two" }], { search } = given, [g] = search.groups;
  await open("/", null, { log, search: { ...search, groups: [{ ...g, hits: [{ ...g.hits[0], kind: "fold", place: "2.0", text: "Сводка the **red** panel" }] }] } });
  await toSearch(); type($("#look"), "red"); (await until(() => $("#hits .hit"), "the hit")).click();
  const at = await until(() => $(".entry.at"), "the entry"); same([at.querySelector("details").open, at.querySelector("strong").textContent, entries().length], [true, "red", 3], "its line, opened");
};
cases["the warning of a card is whole on a phone"] = async () => {
  frame.style.width = "360px"; const night = given.runs.nights[0], group = { ...night.groups[0], status: "running", squeezed: 12, last: "now" };
  await open("/", null, { runs: { ...given.runs, nights: [{ ...night, groups: [group] }] } });
  const said = await until(() => $$("#runs small.wait").find(e => /память/.test(e.textContent)), "the warning");
  said.style.letterSpacing = "3px"; same(said.scrollWidth <= said.clientWidth, true, "none of it is cut");
  same(win.getComputedStyle(said).color !== win.getComputedStyle($("#runs .task .dim")).color, true, "it stands out");
};
"""


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class PageTests(InParts, unittest.TestCase):
    def test_a_compaction_on_the_page(self):
        self.hold(2, PAGE_CASES, ("() => true",))


class HitTests(Case):
    def test_the_search_over_every_journal_knows_the_kinds(self):
        at = datetime.now(timezone.utc).isoformat()
        self.transcript(*({**record, "timestamp": at} for record in JOURNAL))
        index = search_index.Index(self.root / "search.db", read_journal.entries)
        index.refresh({self.folder / f"{SESSION}.jsonl":
                       search_index.Journal("shop", RUN, "A1", "t", session=SESSION)})
        for words, kinds, found in (
            ("сжата", ("compact",), 3),
            ("continued", ("fold",), 3),
            ("continued", ("say", "prompt", "pr", "compact"), 0),
            ("panel", ("prompt",), 1)
        ):
            with self.subTest(words, kinds=kinds):
                got = search_index.search(
                    self.root / "search.db",
                    search_index.Asked(words, kinds=kinds),
                    read_journal.entries)
                self.assertEqual(found, sum(len(group["hits"]) for group in got["groups"]))


if __name__ == "__main__":
    unittest.main()
