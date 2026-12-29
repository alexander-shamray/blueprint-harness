"""The cards of `Ждёт вас` that take an answer, worked in a browser as test_page_memory.py works the rest of the page."""

import json
import os
import unittest
from unittest import mock

from viewer import read_answers, test_page_memory as pages
from viewer.cases import RUN

ITEM = {
    "title": "",
    "question": "Q1",
    "since": None,
    "day": "",
    "holds": 0,
    "steps": 0,
    "command": "",
    "url": None,
    "pr": None,
    "held": [],
    "by_hand": False,
    "tasks": [],
    "id": "Q1",
    "repo": "",
    "what": "Which of the two"}
REPLY = {
    "to": "Q1",
    "issue": "None#None",
    "closed": "",
    "state": "",
    "text": "",
    "until": "",
    "refused": "",
    "recorded": "",
    "card": {
        "why": "a night asks",
        "choices": [{"answer": "The first", "then": "a night takes it"}, {"answer": "The second", "then": ""}]}}
DESK = {"run": RUN, "limit": 500, "conductor": True, "given": {}, "recorded": {}}


class Runs(pages.Runs):
    """The made-up answers, whose list says `sent` of what was sent, as the inbox does."""

    def overview(self, limit, recent=False):
        found = super().overview(limit, recent)
        found["yours"]["desk"]["sent"] = self.given.get("sent", [])
        return found

    def answer(self, given):
        if given["text"] == "refuse me":
            raise read_answers.NotTaken(409, "on purpose")
        self.given.setdefault("sent", []).append(given)
        for item in self.given["runs"]["yours"]["now"]:
            if item["reply"]["to"] == given["to"]:
                item["reply"].update(state="sent", text=given["text"], until=given["until"])
        return {}


def handler(runs, port, script, done, made=pages.handler):
    class Handler(made(runs, port, script, done)):
        def do_POST(self):
            if self.path != "/api/answer":
                return super().do_POST()
            # The page's own server takes it, token and origin and all.
            return super(Handler.__mro__[1], self).do_POST()

    return Handler


CASES = r"""
const cases = {};
const listed = (items, desk = {}, dated = []) => ({ runs: { ...given.runs, yours: { now: items, dated, conductor: [], unsaid: [], desk: { ...DESK, ...desk } } } });
const item = (reply = {}, more = {}) => ({ ...ITEM, ...more, reply: { ...REPLY, ...reply } });
const text = () => $(".reply textarea"), says = () => $(".reply [role=status]").textContent, sender = () => button(".reply .act", "Отправить") ?? $$(".reply .act button")[0];
const opened = async (...lists) => { await open("/", null, listed(...lists)); if (!$("#yours .name")) $("#yours h2 button").click(); $("#yours .name").click(); await until(text, "the card"); };
const kept = async () => (await (await win.fetch("/api/runs")).json()).yours.desk.sent;
cases["what is typed stays through new answers and a reload, with the place in it"] = async () => {
  await opened([item()]); text().focus(); type(text(), "half of it"); text().setSelectionRange(2, 4); const node = text();
  await post("/given", { ...given, ...listed([item(), item({ to: "Q2" }, { id: "Q2", question: "Q2", what: "Another" })]) });
  await until(() => $$("#yours .job").length === 2, "a new list");
  same([text() === node, doc.activeElement === node, node.value, node.selectionStart, node.selectionEnd], [true, true, "half of it", 2, 4], "the text");
  same($(".reply .act small").textContent, "10 из 500", "the count"); await pause(400); await reload(); await until(text, "the card"); same(text().value, "half of it", "after a reload");
};
cases["a choice fills the text and only the button sends, once"] = async () => {
  await opened([item()]); same([sender().disabled, $(".reply").textContent.includes("a night asks"), $$(".choice").map(row => row.textContent)], [true, true, ["The firsta night takes it", "The second"]], "the card");
  $(".choice button").click(); same([text().value, sender().disabled, await kept()], ["The first", false, []], "chosen");
  sender().click(); await until(() => says().startsWith("отправлено"), "sent"); same([text().disabled, sender().disabled], [true, true], "sent once");
  same(await kept(), [{ run: RUN, to: "Q1", text: "The first", until: "" }], "what was sent"); await pause(3 * POLL); same(says(), "отправлено: оркестратор запишет ответ", "still");
};
cases["the keyboard alone sends, and a day alone is enough"] = async () => {
  await opened([item()], { conductor: false }); type($(".reply input"), "2099-01-02"); text().focus();
  text().dispatchEvent(new win.KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, bubbles: true, cancelable: true })); await until(() => says().startsWith("отправлено"), "sent");
  same([says(), (await kept())[0].until], ["отправлено: оркестратор сейчас не работает, и ответ его дождётся", "2099-01-02"], "a day");
};
cases["a refusal keeps the text for another try"] = async () => {
  await opened([item()]); type(text(), "refuse me"); sender().click(); await until(() => says().startsWith("не отправлено"), "why");
  same([says(), text().value, text().disabled], ["не отправлено: on purpose", "refuse me", false], "by the server");
  await opened([item({ state: "refused", refused: "unclear", text: "what I said" })]); same([says(), text().value, sender().disabled], ["не принято: unclear", "what I said", false], "by the conductor");
};
cases["one taken says so, and one answered elsewhere says so and gives the text back"] = async () => {
  for (const [how, want] of [["viewer", "Which of the two: принято"], ["elsewhere", "Which of the two: уже есть ответ, данный не здесь. Ваш текст: mine"]]) {
    await opened([item()]); type(text(), "mine"); if (how === "viewer") { sender().click(); await until(() => says().startsWith("отправлено"), "sent"); }
    await post("/given", { ...given, ...listed([], { given: { Q1: how } }) }); await until(() => $(".given"), "the word");
    same([$(".given span").textContent, $("#yours").hidden, $("#mine").hidden], [want, false, true], how); await pause(400); await reload(); await until(() => $(".given"), "after a reload");
    $(".given button").click(); await until(() => $("#yours").hidden, "put away"); await pause(3 * POLL); same($$(".given").length, 0, "for good"); }
  await opened([item()]); await post("/given", { ...given, ...listed([], { given: { Q1: "elsewhere" } }) }); await until(() => $(".given"), "an open card with no text");
};
cases["an answer the conductor recorded is told with its time"] = async () => {
  const at = "2026-01-02T19:41:00", time = "02.01.2026, 19:41";
  for (const [reply, want] of [[{ state: "recorded" }, `принято, записано ${time}`], [{ state: "recorded", until: "2099-01-02" }, `принято: отложено до 02.01.2099, записано ${time}`],
    [{ state: "elsewhere" }, `уже есть ответ, данный не здесь, записано ${time}`]]) { await opened([item({ ...reply, recorded: at })]); same(says(), want, "on a card that stays"); }
  for (const [how, want] of [["viewer", `Which of the two: принято, записано ${time}`], ["elsewhere", `Which of the two: уже есть ответ, данный не здесь, записано ${time}. Ваш текст: mine`]]) {
    await opened([item()]); type(text(), "mine"); await post("/given", { ...given, ...listed([], { given: { Q1: how }, recorded: { Q1: at } }) }); await until(() => $(".given"), "the word");
    same($(".given span").textContent, want, how); $(".given button").click(); await until(() => $("#yours").hidden, "put away"); }
};
cases["what was typed about an issue goes on in the question it got"] = async () => {
  const issue = { id: "shop#3", question: "", title: "Third", what: "say which" };
  await opened([item({ to: "shop#3", issue: "shop#3", card: {} }, issue)]); type(text(), "mine");
  await post("/given", { ...given, ...listed([item({ to: "Q5", issue: "shop#3" }, { ...issue, question: "Q5" })]) }); await until(() => $$(".choice").length, "the question");
  same([text().value, $$(".given").length], ["mine", 0], "the text");
};
cases["an approval takes no answer and says where it is given"] = async () => {
  await open("/", null, listed([item({ closed: "approve" })])); $("#yours .name").click(); await pause(60);
  same([$$(".reply").length, $("#yours .more").textContent.includes("Здесь не одобряют")], [0, true], "the card");
};
cases["the card keeps to the list's width"] = async () => {
  for (const side of [320, 620]) { await open("/", { side }, listed([item()])); $("#yours .name").click(); await until(text, "the card"); same($("#list").scrollWidth <= $("#list").clientWidth, true, `at ${side}`); }
};
"""


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class AnswerPageTests(unittest.TestCase):
    def test_the_cards_that_take_an_answer(self):
        told = "".join(f"const {name} = {json.dumps(value)};" for name, value in (
            ("ITEM", ITEM),
            ("REPLY", REPLY),
            ("DESK", DESK)))
        with mock.patch.multiple(pages, Runs=Runs, handler=handler, CONTROLS=told, CASES=CASES):
            found = pages.browse("name => true")
        for name, wrong in found.items():
            with self.subTest(name):
                self.assertEqual("", wrong)
        self.assertEqual(9, len(found))


if __name__ == "__main__":
    unittest.main()
