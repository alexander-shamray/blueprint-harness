"""The journal of 60 MB, worked in a browser as test_page_memory.py works the rest of the page."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from viewer import read_journal, test_page_memory as pages
from viewer.cases import returned, said
from viewer.test_compactions import SUMMARY, compacted, wrote
from viewer.test_page_touch import InParts

# `DAWN` is the place of an entry of the first day, and `ALL` how many rows the whole journal has.
CASES = r"""
const cases = {};
const name = row => row.lastChild.textContent, mine = () => entries().filter(row => !row.hidden).map(name);
const under = row => row.getBoundingClientRect().top - $("#log").getBoundingClientRect().top;
const edge = word => $$("#log .edge").find(b => b.textContent.startsWith(word));
// The journal of a task whose rows have come, and what the reader saw of it until then.
async function choose(task) {
  const tops = [], log = $("#log"), note = () => { const row = entries()[0]; if (row && tops.at(-1)?.row !== row) tops.push({ row, at: performance.now() }); if (log.scrollTop) tops.push({ row: `scrolled to ${log.scrollTop}` }); };
  const eye = new MutationObserver(note), from = performance.now();
  $(`[data-key$="/${task}"]`).click(); const first = log.textContent, left = entries().length; eye.observe(log, { childList: true });
  await until(() => entries().length > 150, "the rows"); await pause(3 * POLL); eye.disconnect();
  return { first, left, tops: tops.length, took: tops[0].at - from };
}
cases["the newest entries stand at once and nothing rolls"] = async () => {
  await open(); const took = [];
  for (const task of ["A1", "A2", "A3"]) { const seen = await choose(task); took.push(seen.took);
    same([seen.first.startsWith("читаю журнал…"), seen.left, seen.tops], [true, 0, 1], task); same([name(entries()[0]), top("#log")], ["last 198", 0], `${task}'s first row`); }
  // A loaded machine may hold any one of them back.
  same(Math.min(...took) < 500, true, `the first rows within 500 ms, not ${took}`);
};
cases["older entries come under what is read and move nothing"] = async () => {
  await open(); await run(); const log = $("#log"), had = entries().length; await until(() => /^раньше: ещё [\d\s]+ запис/.test(edge("раньше").textContent), "how many are older", 60000); await counted(ALL);
  await scroll(log, log.scrollHeight - 2.5 * log.clientHeight); const row = entries().find(row => under(row) > 0), was = under(row);
  await until(() => entries().length > had + 100, "older ones"); await pause(60); same([under(row), $("#follow").checked], [was, false], "the row read");
  const places = entries().map(row => row.dataset.place), rows = mine(); same([new Set(places).size, rows.filter(text => text === "PR #5").length], [places.length, 1], "each once");
  same(rows.filter(text => text.includes("This session")).map(text => text.slice(0, 12)), ["Память сжата"], "the summary under its compaction");
  const count = entries().length; edge("раньше").click(); await until(() => entries().length > count, "more by the line");
};
cases["an entry of the first day opens at its place, and the newest are a tick away"] = async () => {
  const { groups } = given.search; await open("/", null, { search: { ...given.search, groups: groups.map(group => ({ ...group, hits: [{ ...group.hits[1], place: DAWN }] })) } });
  await toSearch(); type($("#look"), "line"); (await until(() => $("#hits .hit"), "the hit")).click(); const row = await until(() => $(".entry.at"), "the entry"); await pause(60);
  const seen = under(row); same([name(row), seen >= 0 && seen < $("#log").clientHeight], ["daybreak", true], "the entry"); await until(() => edge("новее"), "the head");
  const count = entries().length; await scroll($("#log"), 0); await until(() => entries().length > count, "newer ones"); same($("#follow").checked, false, "not followed");
  $("#follow").click(); await until(() => name(entries()[0]) === "last 198" && top("#log") === 0, "the newest");
};
cases["the whole journal is sifted"] = async () => {
  await open(); await run(); type($("#search"), "daybreak"); await until(() => $("#count").textContent === `1 из ${ALL}`, "the one", 60000); same(mine(), ["daybreak"], "what is found");
  type($("#search"), "daybraek"); await until(() => $("#alike").textContent, "a similar one", 60000); same(mine(), ["daybreak"], "by a similar word");
  type($("#search"), ""); await until(() => entries().length > 150, "all of it"); same(name(entries()[0]), "last 198", "the newest again");
  type($("#kind"), "say prompt pr compact", "change"); await until(() => $("#count").textContent === `${ALL - 8000} из ${ALL}`, "the messages"); same(mine().filter(text => text.startsWith("Вывод")), [], "no output among them");
};
"""
PARTS = ("name => /^(the newest|older)/.test(name)", "name => !/^(the newest|older)/.test(name)")


def written(path):
    """A journal of 60 MB at `path`: the byte its second entry begins at, and the number of its rows."""
    link, bulk = {"type": "pr-link", "prNumber": 5}, json.dumps(returned("word " * 1500)) + "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        def write(*records):
            file.writelines(json.dumps(record) + "\n" for record in records)
        write(said("first"))
        dawn = file.tell()
        write(said("daybreak"), link)
        for n in range(8000):
            write(said(f"line {n}"))
            file.write(bulk)
        write(link, compacted())
        # The newest piece begins between a compaction and the summary that goes under it.
        write(wrote(SUMMARY, isCompactSummary=True), link, *(said(f"last {n}") for n in range(1, 199)))
    return dawn, 3 + 2 * 8000 + 1 + 198


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class LongJournalTests(InParts, unittest.TestCase):
    def test_a_journal_of_60_mb(self):
        with tempfile.TemporaryDirectory() as held:
            path = Path(held) / "s1.jsonl"
            dawn, rows = written(path)
            self.assertGreater(path.stat().st_size, 60_000_000)

            class Runs(pages.Runs):
                def log(self, query):
                    moved = query.get("session", "") not in ("", "s1")
                    return {
                        "session": "s1",
                        "agent": "",
                        "agents": [],
                        **read_journal.part(path, {} if moved else query)}
            self.hold(4, f'const DAWN = "{dawn}.0", ALL = {rows};{CASES}', PARTS, Runs=Runs)


if __name__ == "__main__":
    unittest.main()
