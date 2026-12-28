import shutil
import unittest

from viewer.cases import RUN, ScriptCase, sent

# A page's own drawing of the links: `text` leaves out what is hidden, `links` are the addresses in the order drawn.
LINKS_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))];
const text = node => typeof node === "string" ? node : node.hidden ? "" : (node.kids || []).map(text).join("");
const look = box => ({ text: text(box).replace(/\s+/g, " ").trim(), links: all(box, node => node.href).map(a => a.href), titles: all(box, node => node.href).map(a => a.title), names: all(box, node => node.href).map(text),
  guards: all(box, node => node.className === "guard").map(e => e.title), buttons: all(box, node => node.tag === "button").map(text), inside: all(box, node => node.tag === "button").flatMap(b => all(b, node => node.href)).length });
Object.assign(traced, given.links); const seen = {}, wrap = parts => { const box = el("div"); box.append(...parts); return box; };
for (const [name, ids] of Object.entries(given.pulls ?? {})) {
  const box = wrap(pullsOf(ids, name)), more = all(box, node => node.tag === "button")[0]; seen[name] = [look(box)];
  if (more) { more.onclick(); seen[name].push(look(box)); unfolded.clear(); } }
if (given.group) seen.group = look(groupTask(given.night, given.group));
if (given.ways) seen.ways = look(wrap(waysOf(given.ways, "k")));
if (given.item) seen.item = look(wrap(askedOf(given.item)));
if (given.rows) seen.rows = look(taskList("k", Object.keys(given.rows), given.rows));
if (given.graph) {
  globalThis.Option = class extends Node { constructor() { super("option"); } };
  take(given.graph); seen.cards = Object.fromEntries([...tasks.keys()].map(id => { pick(id); return [id, look($("card"))]; }));
  seen.finds = Object.fromEntries(given.finds.map(words => { const quest = searchFor(words); for (const _ of quest.over(targets)) ; return [words, quest.best().map(t => t.id)]; })); }
process.stdout.write(JSON.stringify(seen));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class LinksPageTests(ScriptCase):
    HOME = "https://github.com/own/shop"

    def link(self, number, *pulls, sync=False):
        return {
            "url": None if sync else f"{self.HOME}/issues/{number}",
            "pulls": [
                {
                    "number": n,
                    "url": f"{self.HOME}/pull/{n}",
                    "title": f"T{n}",
                    "state": state,
                    **dict.fromkeys(more, True)}
                for n, state, *more in pulls]}

    def test_the_newest_is_shown_and_the_rest_open_beside_it_in_order(self):
        seen = self.drive(
            LINKS_DRIVER,
            {
                "links": {
                    "shop#1": self.link(1),
                    "shop#2": self.link(2, (5, "open")),
                    "shop#3": self.link(3, (5, "closed"), (12, "merged"), (30, "red", "now"))},
                "pulls": {
                    "none": ["shop#1", "shop#9"],
                    "one": ["shop#2"],
                    "three": ["shop#3"],
                    "both": ["shop#2", "shop#3"]}})
        self.assertEqual([""], [each["text"] for each in seen["none"]])
        self.assertEqual(["PR #5"], [each["text"] for each in seen["one"]])
        self.assertEqual(
            [
                "PR #30 ● проверки не прошли, исправляет ◂ текущий ещё 2",
                "PR #5 ⊘ закрыт без слияния · PR #12 ✓ слит · PR #30 ● проверки не прошли, исправляет ◂ текущий ещё 2"],
            [each["text"] for each in seen["three"]])
        self.assertEqual([f"{self.HOME}/pull/{n}" for n in (5, 12, 30)], seen["three"][1]["links"])
        # A pull request of two tasks of one row is there once.
        self.assertEqual(3, len(seen["both"][1]["links"]))

    def test_a_state_is_told_where_it_is_acted_on_or_waited_for(self):
        given = {
            "open": ((5, "open"), "PR #5"),
            "checks": ((5, "checks", "now"), "PR #5 ⟳ проверки идут"),
            "green": ((5, "green"), "PR #5 ⏳ ждёт слияния"),
            "at work": ((5, "green", "now"), "PR #5"),
            "red": ((5, "red"), "PR #5 ✗ проверки не прошли"),
            "mending": ((5, "red", "now"), "PR #5 ● проверки не прошли, исправляет")}
        seen = self.drive(
            LINKS_DRIVER,
            {
                "links": {f"shop#{n}": self.link(n, pull) for n, (pull, _) in enumerate(given.values())},
                "pulls": {name: [f"shop#{n}"] for n, name in enumerate(given)}})
        self.assertEqual(
            {name: text for name, (_, text) in given.items()},
            {name: each[0]["text"] for name, each in seen.items()})
        self.assertEqual({"PR #5"}, {text for each in seen.values() for text in each[0]["names"]})

    clock = "2026-01-01T12:03:00Z"

    def test_a_guard_is_told_with_its_age_its_usual_length_and_its_run(self):
        run = f"{self.HOME}/actions/runs/77"
        for state, now, usual, said in (
            ("running", True, [40, 525], "⟳ последняя проверка перед слиянием, идёт 3 мин, обычно до 9 мин"),
            ("running", False, [None, 525], "⟳ последняя проверка перед слиянием, идёт 3 мин, обычно до 9 мин"),
            (
                "running",
                True,
                [170, 525],
                "⟳ последняя проверка перед слиянием, идёт 3 мин, обычно до 3 мин, с повтором проверок до 9 мин"),
            ("running", True, [170, None], "⟳ последняя проверка перед слиянием, идёт 3 мин, обычно до 3 мин"),
            ("running", True, [40, None], "⟳ последняя проверка перед слиянием, идёт 3 мин"),
            ("running", True, [None, None], "⟳ последняя проверка перед слиянием, идёт 3 мин"),
            ("failed", True, [40, 525], "● последняя проверка не прошла, агент ждёт, чтобы начать её снова"),
            ("failed", False, [40, 525], "✗ последняя проверка не прошла")
        ):
            with self.subTest(state=state, now=now, usual=usual):
                link = self.link(1, (5, "green", *["now"] * now))
                link["pulls"][0]["guard"] = {
                    "state": state,
                    "since": "2026-01-01T12:00:00Z",
                    "usual": usual,
                    "url": run}
                shown, = self.drive(LINKS_DRIVER, {"links": {"shop#1": link}, "pulls": {"one": ["shop#1"]}})["one"]
                self.assertEqual(f"PR #5 {said} · запуск", shown["text"])
                self.assertEqual([f"{self.HOME}/pull/5", run], shown["links"])
                self.assertIn("вместе со свежим main", shown["guards"][0])
                self.assertIn(said[2:], shown["guards"][0])

    def test_a_pull_request_is_shown_once_after_the_tasks_it_carries(self):
        links = {
            "shop#1": self.link(1, (5, "red")),
            "shop#2": self.link(2, (5, "red")),
            "shop#3": self.link(3, (4, "merged"), (6, "checks")),
            "shop#4": self.link(4)}
        red = "PR #5 ✗ проверки не прошли"
        for ids, text in (
            ((1, 2), f"#1 · #2 → {red}"),
            ((1, 3), f"#1 → {red} #3 → PR #6 ⟳ проверки идут ещё 1"),
            ((1, 4, 2), f"#1 · #2 → {red} #4"),
            ((4,), "#4"),
            ((9,), "")
        ):
            with self.subTest(ids):
                shown = self.drive(LINKS_DRIVER, {"links": links, "ways": [f"shop#{n}" for n in ids]})["ways"]
                self.assertEqual(text, shown["text"])

    def test_a_state_not_known_is_told_in_words(self):
        seen = self.drive(
            LINKS_DRIVER,
            {
                "links": {
                    "shop#1": self.link(1, (5, "")),
                    "shop#2": self.link(2, (6, "new kind"))},
                "pulls": {"old": ["shop#1"], "odd": ["shop#2"]}})
        self.assertEqual("PR #5 … неизвестен", seen["old"][0]["text"])
        self.assertEqual("PR #6 … неизвестен", seen["odd"][0]["text"])

    def test_a_title_with_markup_is_text(self):
        link = self.link(1, (5, "open"))
        link["pulls"][0]["title"] = "<img src=x onerror=alert(1)>"
        shown, = self.drive(LINKS_DRIVER, {"links": {"shop#1": link}, "pulls": {"one": ["shop#1"]}})["one"]
        self.assertIn("<img src=x onerror=alert(1)>", shown["titles"][0])
        self.assertEqual("PR #5", shown["text"])

    def test_a_group_has_its_links_beside_its_button_and_not_in_it(self):
        night = {"repo": "shop", "run": RUN, "open": True, "groups": []}
        group = {"id": "A1", "title": "Title", "status": "done", "log": True, "issues": [1, 2], "pr": 5}
        links = {"shop#1": self.link(1, (5, "merged")), "shop#2": self.link(2, (5, "merged"))}
        shown = self.drive(LINKS_DRIVER, {"links": links, "night": night, "group": group})["group"]
        self.assertTrue(shown["text"].endswith("#1 · #2 → PR #5 ✓ слит"), shown["text"])
        self.assertEqual(
            (0, [f"{self.HOME}/issues/1", f"{self.HOME}/issues/2", f"{self.HOME}/pull/5"]),
            (shown["inside"], shown["links"]))
        # A server that has no links, and a sync, which has no issue.
        self.assertIn(
            "#1 #2 · PR #5",
            self.drive(LINKS_DRIVER, {"links": {}, "night": night, "group": group})["group"]["text"])
        shown = self.drive(
            LINKS_DRIVER,
            {
                "links": {"shop#90": self.link(90, (90, "open"), sync=True)},
                "night": night,
                "group": {**group, "issues": [], "pr": 90, "sync": True}})["group"]
        self.assertEqual([f"{self.HOME}/pull/90"], shown["links"])

    def test_a_row_of_a_list_leads_to_its_issue_and_its_pull_requests(self):
        rows = {f"shop#{n}": {
            "title": f"title {n}",
            "severity": "high",
            "kind": "bug",
            "url": f"{self.HOME}/issues/{n}"} for n in (1, 2)}
        shown = self.drive(
            LINKS_DRIVER,
            {"links": {"shop#1": self.link(1, (5, "open")), "shop#2": self.link(2)}, "rows": rows})["rows"]
        self.assertEqual([f"{self.HOME}/issues/1", f"{self.HOME}/pull/5", f"{self.HOME}/issues/2"], shown["links"])

    def test_what_waits_for_the_owner_tells_which_pull_request_is_whose(self):
        links = {"shop#1": self.link(1, (5, "open")), "shop#2": self.link(2, (6, "merged"))}
        item = {
            "id": "shop#1",
            "title": "T",
            "question": "Which",
            "pr": None,
            "steps": 0,
            "holds": 0,
            "held": [],
            "since": None,
            "day": "",
            "command": "",
            "url": None,
            "what": "Which",
            "by_hand": False,
            "tasks": [{"id": key, "title": "T"} for key in links]}
        shown = self.drive(LINKS_DRIVER, {"links": links, "item": item})["item"]
        self.assertIn("#1 → PR #5 #2 → PR #6 ✓ слит", shown["text"])

    def test_the_graphs_card_shows_them_and_its_search_finds_a_task_by_their_numbers(self):
        graph = sent(
            {"shop#1": [], "shop#2": [], "shop#90": []},
            **{"shop#90": {"sync": True, "url": f"{self.HOME}/pull/90"}})
        links = {
            "shop#1": self.link(1, (1511, "merged"), (1520, "open")),
            "shop#2": self.link(2),
            "shop#90": self.link(90, (90, "open"), sync=True)}
        seen = self.drive(
            LINKS_DRIVER,
            {"links": {}, "graph": {**graph, "links": links}, "finds": ["PR 1511", "1511", "pr #1520", "PR 90", "1512"]})
        self.assertIn("PR #1520 ещё 1", seen["cards"]["shop#1"]["text"])
        self.assertNotIn("PR #", seen["cards"]["shop#2"]["text"])
        self.assertEqual([f"{self.HOME}/pull/90"], seen["cards"]["shop#90"]["links"])
        self.assertEqual(
            {"PR 1511": ["shop#1"], "1511": ["shop#1"], "pr #1520": ["shop#1"], "PR 90": ["shop#90"]},
            {words: ids for words, ids in seen["finds"].items() if words != "1512"})


if __name__ == "__main__":
    unittest.main()
