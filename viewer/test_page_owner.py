import re
import unittest

from viewer import task_graph
from viewer.cases import LIST_DRIVER, RunsCase
from viewer.whole_page import whole

MARKS_DRIVER = r"""
process.stdout.write(JSON.stringify(given.map(tasks => marksOf(tasks).map(e => [e.className, e.textContent, e.title ?? null, e.attrs?.["aria-label"] ?? null]))));
"""
YOURS_DRIVER = r"""
$("yours").focus = () => {};
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))], text = node => node.toString().replace(/<\/?(div|button|small|code|span|li|b)>/g, "");
const copied = [], { presses = [], ...answer } = given;
Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: async said => { copied.push(said); } } }, configurable: true });
fetch = async () => ({ ok: true, json: async () => answer });
(async () => {
  await runs();
  const box = $("yours"), shown = (node, test) => node.hidden ? [] : [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => shown(kid, test))];
  const look = () => ({ line: shown(box, node => node.tag === "h2")[0]?.textContent ?? null, asked: shown(box, node => node.className === "asked").flatMap(part => shown(part, node => node.className === "job")).map(text),
    rows: shown(box, node => ["job", "cause"].includes(node.className)).map(text), tally: shown(box, node => node.className === "tally").map(node => node.textContent), links: shown(box, node => node.href).map(a => a.href) });
  const states = [look()];
  // A press on a row or the line, or a new answer in place of the one before.
  for (const press of presses) {
    if (typeof press === "string") shown(box, node => node.tag === "button" && node.textContent.startsWith(press))[0].onclick(); else { answer.yours = press; await runs(); }
    states.push(look()); }
  for (const copy of all(box, node => node.dataset?.key?.startsWith("copy/"))) await copy.onclick();
  $("graph").hidden = false; $("list").scrollTop = 40; const was = showing(); if (!$("mine").hidden) $("mine").onclick();
  process.stdout.write(JSON.stringify({ button: $("mine").textContent, hidden: !!$("mine").hidden, gone: !!box.hidden, states, after: look(),
    copied, pressed: [was, showing(), $("list").scrollTop], runs: $("runs").textContent, net: broken[SERVER] ?? "" }));
})();
"""


class OwnerPageTests(RunsCase):
    def test_a_card_carries_the_highest_severity_of_its_tasks_and_names_each_ones_own(self):
        tasks = [
            {"id": "#7", "severity": "low", "kind": "enhancement"},
            {"id": "#8", "severity": "high", "kind": "security"},
            {"id": "#9", "severity": None, "kind": None}]
        page = whole()
        for table, known in (("GRADES", task_graph.SEVERITIES), ("SORTS", task_graph.KINDS)):
            names = re.findall(r'"?([\w-]+)"?: \[', re.search(rf"const {table} = \{{(.*?)\}};", page, re.S)[1])
            self.assertEqual([*known], names[:len(known)])
        one, several, unread, none, old = self.drive(MARKS_DRIVER, [tasks[:1], tasks, tasks[2:], [], None])
        self.assertEqual([["grade low", "low", *["важность low"] * 2], ["kind", "+", *["улучшение"] * 2]], one)
        each = "#7: важность low, улучшение\n#8: важность high, безопасность\n#9: метки не прочитаны"
        self.assertEqual([["grade high", "high", each, each], ["kind", "⛨", *["безопасность"] * 2]], several)
        self.assertEqual(["grade unread", "н/д", *["метки не прочитаны"] * 2], unread[0])
        self.assertEqual([[], []], [none, old])
        night = self.night("shop", True)
        night["groups"] = [{**night["groups"][0], "status": "running", "alive": True, "tasks": tasks}]
        self.assertIn("●high⛨shop task", self.drive(LIST_DRIVER, {"conducts": [], "nights": [night]})["open"])
        self.assertEqual(
            "high⛨shop <a https://example.test/4>#4</a>Title",
            self.yours(self.item("shop#4", tasks=tasks), presses=["Ждёт вас"])["states"][1]["rows"][1])

    def item(self, key, **fields):
        return {
            "id": key,
            "title": "Title",
            "what": f"decide {key}",
            "question": "",
            "since": None,
            "day": "",
            "holds": len(fields.get("held", [])),
            "held": [],
            "by_hand": False,
            "steps": 0,
            "tasks": [{"id": key, "severity": "high", "kind": ""}],
            "command": "",
            "url": f"https://example.test/{key.partition('#')[2]}",
            "pr": None,
            **fields}

    def listed(self, *now, dated=()):
        return {"now": now, "dated": dated, "conductor": [], "unsaid": []}

    def yours(self, *now, dated=(), conductor=(), presses=(), tasks=None):
        given = {
            "conducts": [{
                **self.conduct("x", True),
                "questions": [{"id": "Q7", "text": "asked of the owner", "answer": None}]}],
            "nights": [],
            "presses": presses,
            "tasks": tasks or {},
            "yours": {"now": now, "dated": dated, "conductor": conductor, "unsaid": []}}
        return self.drive(YOURS_DRIVER, given)

    def of(self, key, severity, **fields):
        return self.item(key, tasks=[{"id": key, "severity": severity, "kind": ""}], **fields)

    def test_what_waits_is_one_line_with_its_counts_until_it_is_opened(self):
        shown = self.yours(
            self.of("shop#4", "high", held=["shop#8", "shop#9"]),
            self.of("shop#5", "medium", by_hand=True, held=["shop#9"]),
            self.of("shed#6", "high", by_hand=True),
            dated=[self.of("shop#7", "low", day="2027-02-01")],
            presses=["Ждёт вас", "Ждёт вас"])
        self.assertEqual(("ждут вас 3", False, False), tuple(shown[key] for key in ("button", "hidden", "gone")))
        folded, opened, again = shown["states"]
        # What two of them hold is one task.
        self.assertEqual("Ждёт вас: 3 · high 2 · medium 1 · держат 2 задачи · новых 3", folded["line"])
        self.assertEqual(([], []), (folded["rows"], folded["links"]))
        self.assertEqual(("Ждёт вас: 3", ["high 2·medium 1·low 1"]), (opened["line"], opened["tally"]))
        self.assertEqual("Ждёт вас: 3 · high 2 · medium 1 · держат 2 задачи", again["line"])
        self.assertEqual([], again["rows"])

    def test_the_rows_stand_under_a_reason_said_once_what_asks_for_an_answer_first(self):
        by_hand = {"by_hand": True, "what": task_graph.OWNERS_LABELS[task_graph.OWNERS_LABEL]}
        # The gravest first in a reason, and of those as grave the one that holds another.
        shown = self.yours(
            self.of("shop#1", "critical", **by_hand),
            self.of("shop#2", "low", **by_hand),
            self.of("shop#3", "low", held=["shop#9"], **by_hand),
            self.of("shed#4", "low"),
            dated=[self.of("shop#5", "critical", day="2027-02-01")],
            presses=["Ждёт вас", "low"])
        rows = [re.sub(r"<[^>]*>", "", row) for row in shown["states"][1]["rows"]]
        self.assertEqual(
            [
                "Нужен ваш ответ: 1",
                "lowshed #4Title",
                "Сделать самому: 3",
                "criticalshop #1Title",
                "lowshop #3Title",
                "lowshop #2Title",
                "К дате: 1",
                "criticalshop #5Title01.02.2027"],
            rows)
        self.assertEqual([f"https://example.test/{n}" for n in (4, 1, 3, 2, 5)], shown["states"][1]["links"])
        # One severity alone has its own counts.
        self.assertEqual(
            ["Нужен ваш ответ: 1", "Сделать самому: 2"],
            [row for row in shown["states"][2]["rows"] if ": " in row])
        # Of one repository and one reason it says both still, since nothing round the list does.
        alone = self.yours(self.of("shop#1", "high", **by_hand), presses=["Ждёт вас"])["states"][1]["rows"]
        self.assertEqual(["Сделать самому: 1", "highshop <a https://example.test/1>#1</a>Title"], alone)

    def test_a_long_list_is_cut_from_its_end_and_not_by_severity(self):
        shown = self.yours(
            self.of("shop#40", "low"),
            *[self.of(f"shop#{n}", "high", by_hand=True) for n in range(1, 12)],
            presses=["Ждёт вас"])
        rows = shown["states"][1]["rows"]
        self.assertEqual(("Нужен ваш ответ: 1", "Сделать самому: 11", 12), (rows[0], rows[2], len(rows)))

    def test_a_question_asked_now_stands_beside_the_folded_line_until_it_is_answered(self):
        approval = self.item("Q7", question="Q7", title="", url=None, repo="shop", what="Одобрить слияние", tasks=[])
        asked = self.item("shop#4", question="Q2", what="Which one")
        answered = self.listed(self.item("shop#5"))
        shown = self.yours(approval, asked, self.item("shop#5"), presses=["Ждёт вас", "Ждёт вас", answered])
        folded, opened, again, after = shown["states"]
        # What is about no issue has no severity, is in no count of one and goes first.
        beside = ["shop Q7Одобрить слияние", "highshop <a https://example.test/4>#4</a>Which one"]
        self.assertEqual("Ждёт вас: 3 · high 2 · новых 3", folded["line"])
        self.assertEqual((beside, beside, []), (folded["asked"], folded["rows"], folded["tally"]))
        # Opened, they are in the list, and nowhere twice.
        self.assertEqual(([], ["Нужен ваш ответ: 3", *beside]), (opened["asked"], opened["rows"][:3]))
        self.assertEqual((beside, []), (again["asked"], after["asked"]))
        self.assertNotIn("asked of the owner", shown["runs"])

    def test_a_question_of_its_own_is_numbered_by_the_issue_it_is_about_and_not_by_the_gravest(self):
        tasks = [{"id": "shop#4", "severity": "low", "kind": ""}, {"id": "shop#5", "severity": "high", "kind": ""}]
        row, = self.yours(self.item("Q7", question="Q7", what="Which", tasks=tasks, url="https://example.test/4"))["states"][0]["asked"]
        self.assertEqual("highshop <a https://example.test/4>#4</a>Which", row)

    def test_a_severity_left_alone_in_the_open_list_hides_no_question_of_the_folded_one(self):
        asked = [
            self.of("shop#4", "high", question="Q1", what="One"),
            self.of("shop#5", "low", question="Q2", what="Two")]
        opened, alone, folded = self.yours(*asked, presses=["Ждёт вас", "low", "Ждёт вас"])["states"][1:]
        self.assertEqual((3, 2, 2), (len(opened["rows"]), len(alone["rows"]), len(folded["asked"])))

    def test_what_came_since_the_list_was_open_is_marked_and_what_comes_while_it_is_open_is_seen(self):
        four, five, six = (self.item(f"shop#{n}") for n in (4, 5, 6))
        again = {**four, "question": "Q9"}
        shown = self.yours(
            four,
            presses=[
                "Ждёт вас",
                self.listed(four, five),
                "Ждёт вас",
                self.listed(four, five, six),
                self.listed(again, five, six)])
        self.assertEqual(
            ["новых 1", None, None, None, "новых 1", "новых 2"],
            [(re.search(r"новых \d+", state["line"]) or [None])[0] for state in shown["states"]])

    def test_with_nothing_waiting_the_block_is_not_shown_and_a_day_to_come_alone_says_so(self):
        shown = self.yours()
        self.assertEqual((True, True, None), (shown["hidden"], shown["gone"], shown["states"][0]["line"]))
        dated = self.yours(dated=[self.item("shop#5", day="2027-02-01")], presses=["К дате"])
        self.assertEqual((True, False, "К дате: 1"), (dated["hidden"], dated["gone"], dated["states"][0]["line"]))
        self.assertEqual("К дате: 1", dated["states"][1]["rows"][0])
        self.assertEqual("ждёт вас 1", self.yours(self.item("shop#4"))["button"])

    def test_an_opened_row_says_what_is_asked_since_when_what_it_holds_and_the_command_owed(self):
        shown = self.yours(
            self.item(
                "shop#4",
                since="2026-01-20",
                held=["shed#1", "shop#9"],
                question="Q2",
                what="Which one",
                command="! bash /x/a_b.sh",
                pr={"number": 9, "url": "https://example.test/pull/9"}),
            self.item("shop#5", what="<i>decide", steps=2),
            tasks={"shop#9": {"title": "Nine", "url": "https://example.test/9"}},
            presses=["Ждёт вас", "Which one", "Title"])
        asked, plain = shown["after"]["rows"][1:]
        self.assertRegex(
            asked,
            r"^highshop <a https://example\.test/4>#4</a>Which one\d+ днTitleважность high · <a https://example\.test/pull/9>PR #9</a> · Q2 · с 20\.01\.2026 · "
            r"держит 2 задачи: shed#1, <a https://example\.test/9>shop#9</a>! bash /x/a_b\.sh")
        self.assertEqual(
            "highshop <a https://example.test/5>#5</a>Title<i>decideважность high · держит 2 шага запуска",
            plain)
        self.assertEqual(["! bash /x/a_b.sh"], shown["copied"])

    def test_the_headers_button_opens_the_list_from_the_graph(self):
        shown = self.yours(self.item("shop#4"))
        self.assertEqual([True, False, 0], shown["pressed"])
        self.assertEqual((0, 2), tuple(len(state["rows"]) for state in (shown["states"][0], shown["after"])))

    def test_what_the_conductor_has_let_stand_too_long_is_told_by_its_run_and_not_in_the_list(self):
        back = {"repo": "shop", "number": 8, "why": "runner: x", "minutes": 45, "late": True}
        shown = self.yours(conductor=[back, {**back, "number": 9, "minutes": 3, "late": False}])
        self.assertIn("Оркестратор долго не отвечает: shop#8 (45 мин)", shown["runs"])
        self.assertNotIn("shop#9", shown["runs"])
        self.assertTrue(shown["gone"])

    def test_a_server_not_yet_restarted_gives_no_number_of_what_waits(self):
        self.assertTrue(self.drive(YOURS_DRIVER, {"conducts": [], "nights": []})["hidden"])


if __name__ == "__main__":
    unittest.main()
