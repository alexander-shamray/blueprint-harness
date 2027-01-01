import re
import unittest
from datetime import datetime, timezone

from viewer import task_graph
from viewer.cases import LIST_DRIVER, ONCE_DRIVER, RUN, RunsCase
from viewer.whole_page import whole

PARTS_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))], cls = name => node => node.className?.split(" ").includes(name);
fetch = async () => ({ ok: true, json: async () => given });
(async () => {
  const seen = {}, own = node => all(node, cls("chip")).map(b => [b.textContent, b.className, b.kids[0].className]);
  const under = () => all($("runs"), cls("reasons"))[0], look = () => all(under(), cls("parts")).map(ul => ul.hidden ? null : ul.toString());
  const head = name => all($("runs"), cls("num")).find(n => n.dataset.key?.endsWith(`/${name}`)), folds = () => all($("runs"), node => node.dataset?.key?.startsWith("sum/")).map(b => b.attrs["aria-expanded"]);
  const press = text => all($("runs"), cls("chip")).find(b => b.textContent.includes(text)).onclick();
  await runs();
  const [run] = all($("runs"), cls("total"));
  Object.assign(seen, { closed: [own(run).length, folds()], order: run.kids.map(kid => kid.className || kid.tag) });
  if (head("ready")) { head("ready").onclick(); seen.able = all($("runs"), cls("parts"))[0].toString(); head("ready").onclick(); }
  if (head("done").onclick) { head("done").onclick(); seen.finished = all($("runs"), cls("parts")).filter(box => !box.hidden).map(box => box.textContent); head("done").onclick(); }
  head("standing").onclick();
  Object.assign(seen, { opened: folds(), inside: under().kids.map(kid => kid.className), chips: own(run), numbers: all(run, cls("num")).map(n => [n.tag, n.className, n.textContent]),
    pieces: all(run, cls("shares")).flatMap(bar => bar.kids.map(p => [p.title, p.style.flexGrow])), aside: all(run, cls("aside")).map(line => line.textContent),
    abouts: all(run, cls("num")).map(n => n.title), lacks: all(run, cls("lack")).map(line => line.textContent), first: look() });
  press("Ждут задач"); seen.pressed = look(); drawn = ""; await runs(); seen.again = look(); press("Ждут задач"); seen.shut = look();
  if (own($("runs")).some(([text]) => text.includes("На паузе"))) { press("На паузе"); seen.paused = look().at(-1); press("На паузе"); }
  seen.table = { ...Object.fromEntries(Object.keys(TASKS).map(state => [state, state])), ...PARTS };
  process.stdout.write(JSON.stringify(seen));
})();
"""
STARTS_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))], cls = name => node => node.className?.split(" ").includes(name);
fetch = async () => ({ ok: true, json: async () => given });
(async () => {
  const seen = {}, head = () => all($("runs"), cls("num")).find(n => n.dataset.key?.endsWith("/ready")), press = text => all($("runs"), node => node.tag === "button" && node.textContent.startsWith(text))[0].onclick();
  const box = () => all($("runs"), cls("parts"))[0], look = () => ({ pressed: all(box(), node => node.attrs?.["aria-pressed"] === "true").map(b => b.textContent)[0],
    parts: all(box(), cls("part")).map(b => [b.textContent, b.attrs["aria-expanded"]]),
    rows: all(box(), node => ["cause", "job"].includes(node.className?.split(" ")[0])).map(li => cls("cause")(li) ? li.textContent : [li.kids[2].textContent, cls("faint")(li)]) });
  await runs(); seen.head = [head().textContent, head().title];
  head().onclick(); seen.near = look(); press("все доступные"); seen.all = look();
  press("в плане"); drawn = ""; await runs(); seen.again = look(); press("в работе ближайшее"); seen.back = look();
  process.stdout.write(JSON.stringify(seen));
})();
"""
JOBS_DRIVER = r"""
const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))], text = node => node.textContent;
const seen = given.lists.map(({ ids, presses = [] }) => { const box = taskList("k", ids, given.tasks), [tally, ...rest] = box.kids, rows = rest.find(kid => kid.tag === "ul"), more = rest.at(-1);
  const look = () => ({ tally: text(tally), pressed: tally.kids.filter(b => b.attrs?.["aria-pressed"] === "true").map(text), more: more.hidden ? null : text(more),
    rows: rows.kids.map(li => li.className === "cause" ? text(li) : [text(li.kids[0]), text(li.kids[1]), text(li.kids[2]), text(li.kids[3]), ...li.kids.slice(4).filter(kid => !kid.hidden).map(text)]) });
  const states = [look()];
  for (const press of presses) { all(box, node => node.tag === "button" && (text(node) === press || text(node).startsWith(`${press} `)))[0].onclick(); states.push(look()); }
  // Drawn again, as each answer draws it, it is as it was left.
  const kept = JSON.stringify(taskList("k", ids, given.tasks).kids.map(String)) === JSON.stringify(box.kids.map(String));
  unfolded.clear(); return { states, kept, shared: rest.find(kid => kid.tag === "div")?.textContent ?? null, html: rows.toString(), links: all(rows, node => node.href).map(a => [text(a), a.href]) }; });
process.stdout.write(JSON.stringify(seen));
"""
HEADS_DRIVER = r"""
const all = (node, name) => [...node.className?.split(" ").includes(name) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, name))];
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => process.stdout.write(JSON.stringify({ net: broken[SERVER] ?? "",
  heads: ["total", "repo"].flatMap(name => all($("runs"), name)).map(box => [all(box, "num").map(n => n.textContent), all(box, "aside").map(row => row.textContent)]),
  past: $("past").kids.map(box => box.kids.find(kid => ["h2", "div"].includes(kid.tag)).textContent) })));
"""
FOLD_DRIVER = r"""
const find = (node, tag) => node.tag === tag && node.className !== "idle" ? node : (node.kids || []).map(kid => find(kid, tag)).find(Boolean);
fetch = async () => ({ ok: true, json: async () => given });
(async () => {
  const seen = [], draw = async () => { drawn = ""; await runs(); return find($("runs"), "details"); };
  let fold = await draw();
  const order = $("runs").textContent, folded = fold.textContent;
  for (const open of [true, false]) { seen.push(!!fold.open); fold.open = open; fold.ontoggle(); fold = await draw(); }
  process.stdout.write(JSON.stringify({ order, folded, open: [...seen, !!fold.open] }));
})();
"""


class ListsPageTests(RunsCase):
    def test_a_finished_run_is_in_the_archive_and_an_open_one_is_not(self):
        shown = self.drive(
            LIST_DRIVER,
            {
                "conducts": [self.conduct("new", True), self.conduct("old", False)],
                "nights": [self.night("shop", True), self.night("shed", False)]})
        self.assertEqual(("", "2", False), (shown["net"], shown["count"], shown["hidden"]))
        for here, there, names in (("open", "past", ("new", "shop task")), ("past", "open", ("old", "shed task"))):
            for name in names:
                self.assertIn(name, shown[here])
                self.assertNotIn(name, shown[there])

    def test_a_list_with_nothing_open_says_so_above_the_archive(self):
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [self.night("shed", False)]})
        self.assertEqual(("Открытых запусков нет.", False), (shown["open"], shown["hidden"]))

    def test_an_empty_archive_is_shown(self):
        # It holds the only way to ask for older runs, and open ones can fill the first answer.
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [self.night("shop", True)]})
        self.assertEqual(("0", False), (shown["count"], shown["hidden"]))

    def test_the_archive_is_closed_until_it_is_opened(self):
        self.assertIn('<details id="archive">', whole())

    def test_an_open_night_shows_what_runs_first_and_folds_what_is_finished(self):
        statuses = {
            "T0": "running",
            "T1": "done",
            "T2": "handed-back",
            "T3": "verified",
            "T4": "running",
            "T5": "closed",
            "T6": "merged-claimed"}
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [{
                "id": key,
                "title": key,
                "status": status,
                "at": {"state": "lost", "since": None} if key == "T0" else None} for key, status in statuses.items()]}
        shown = self.drive(FOLD_DRIVER, {"conducts": [], "nights": [night]})
        # T0's process is gone, so it does not run. One that nobody works on is told by its line and by the card under it.
        named = lambda text: list(dict.fromkeys(re.findall(r"T\d", text)))
        self.assertEqual(["T4", "T6", "T2", "T0", "T5", "T1", "T3"], named(shown["order"]))
        self.assertEqual(["T1", "T3"], named(shown["folded"]))
        self.assertTrue(shown["folded"].startswith("Готово: 2"), shown["folded"])
        # The list is drawn again every few seconds, and the fold stays as the reader left it.
        self.assertEqual([False, True, False], shown["open"])

    def test_an_open_conductor_run_orders_its_steps_and_folds_them(self):
        wait = {"kind": "wait", "cond": {"type": "issue-closed", "number": 7}}
        steps = [
            {"id": "T1", "status": "done"},
            {"id": "T2", "status": "pending"},
            {"id": "T3", "status": "running", **wait},
            {"id": "T4", "status": "failed"},
            {"id": "T5", "status": "done", **wait},
            {"id": "T6", "status": "pending", **wait},
            {"id": "T7", "status": "running", "kind": "run"}]
        run = {**self.conduct("x", True), "steps": steps}
        shown = self.drive(FOLD_DRIVER, {"conducts": [run], "nights": []})
        self.assertEqual(["T7", "T4", "T3", "T2", "T6", "T1", "T5"], re.findall(r"T\d", shown["folded"]))
        self.assertTrue(shown["folded"].startswith("Шаги запуска"), shown["folded"])
        self.assertEqual([False, True, False], shown["open"])
        past = self.drive(LIST_DRIVER, {"conducts": [{**run, "open": False}], "nights": []})["past"]
        self.assertEqual([s["id"] for s in steps], re.findall(r"T\d", past))

    def test_a_superseded_failed_step_is_last_under_its_own_mark(self):
        steps = [
            {"id": "T1", "kind": "run", "status": "failed", "superseded": True},
            {"id": "T2", "kind": "run", "status": "failed", "superseded": False},
            {"id": "T3", "kind": "run", "status": "done"}]
        run = {**self.conduct("x", True), "steps": steps}
        shown = self.drive(FOLD_DRIVER, {"conducts": [run], "nights": []})
        self.assertEqual(["T2", "T1", "T3"], re.findall(r"T\d", shown["folded"]))
        self.assertIn("✗ T1", shown["folded"])

    def test_a_replaced_sync_is_folded_with_the_finished(self):
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [
                {"id": "T1", "title": "T1", "status": "superseded"},
                {"id": "T2", "title": "T2", "status": "stopped"},
                {"id": "T3", "title": "T3", "status": "done"}]}
        shown = self.drive(FOLD_DRIVER, {"conducts": [], "nights": [night]})
        self.assertEqual(["T1", "T3"], list(dict.fromkeys(re.findall(r"T\d", shown["folded"]))))
        self.assertIn("↷T1заменена следующей синхронизацией", shown["folded"])

    def test_a_heading_leads_with_what_can_start_then_what_runs_stands_and_is_done(self):
        steps = [{"id": f"s{i}", "status": "running", "kind": "run", "repo": repo} for i, repo in enumerate((
            "shop",
            "shut"))]
        run = {
            **self.conduct("x", True),
            "steps": steps,
            "counts": {"ready": 1, "running": 2, "standing": 61, "done": 30, "done_today": 4, "tracking": 10}}
        nights = [
            {
                **self.night("shop", True),
                "counts": {"ready": 12, "running": 0, "standing": 21, "done": 17, "done_today": 0}},
            {**self.night("shut", True), "counts": {"ready": None, "running": 2, "standing": None, "done": 4}}]
        shown = self.drive(HEADS_DRIVER, {"conducts": [run], "nights": nights})
        # What cannot be read keeps its place in the row, so that the numbers beside it stay under their own.
        self.assertEqual(
            [
                [["1 ▸ готова", "2 ● в работе", "61 ⊘ стоит", "30 ☑ выполнено сегодня 4"], ["отслеживаются 10"]],
                [["12 ▸ готовы", "0 ● в работе", "21 ⊘ стоит", "17 ☑ выполнено"], []],
                [["", "2 ● в работе", "", "4 ☑ выполнено"], []]],
            shown["heads"])

    def test_what_others_closed_and_the_agents_are_told_only_where_there_is_something_to_tell(self):
        for counts, running, done in (
            ({}, "", ""),
            ({"agents": 4, "others": 0, "done_today": 0}, "", ""),
            ({"agents": 1}, " 1 агент", ""),
            ({"agents": 0}, " 0 агентов", ""),
            ({"others": 0, "done_today": 42}, "", " сегодня 42"),
            ({"others": 1, "done_today": 0}, "", " сегодня 0 (+1 сторонняя)"),
            ({"others": 12, "done_today": 3}, "", " сегодня 3 (+12 сторонних)"),
            ({"others": None, "done_today": 3, "untold": ["shop"]}, "", " сегодня 3"),
            ({"others": None, "done_today": 0, "untold": ["shop"]}, "", ""),
            ({"others": 0, "done_today": 0, "filed": []}, "", " сегодня 0 заведено 0"),
            ({"others": 2, "done_today": 9, "filed": ["shop#1"]}, "", " сегодня 9 (+2 сторонних) заведено 1"),
            (
                {"others": None, "done_today": 3, "filed": None, "untold": ["shop"]},
                "",
                " сегодня 3 заведено н/д, ещё читается"),
            (
                {"others": 2, "done_today": 3, "filed": ["shop#1"], "untold": ["shed"]},
                "",
                " сегодня 3 (+2 сторонних) заведено 1, ещё читается"),
            # The day turned while GitHub did not answer: the line says of when the numbers are, for these repositories or for all.
            *((
                {
                    "others": None,
                    "done_today": 3,
                    "filed": None,
                    "untold": ["shop"],
                    "stale": {"at": "2026-01-01T00:00:00+00:00", "repos": repos}},
                "",
                f" сегодня 3 заведено н/д{more}")
              for repos, more in ((["shop"], ""), (None, ""), (["shed"], ", ещё читается"))),
            # A repository whose list is not read has a line of its own, and may be on no disk.
            (
                {"others": None, "done_today": 3, "filed": None, "untold": ["shop"], "unread": ["shop"]},
                "",
                " сегодня 3 заведено н/д")
        ):
            nights = [{
                **self.night("shop", True),
                "counts": {"ready": 1, "running": 4, "standing": 0, "done": 553, **counts}}]
            with self.subTest(counts):
                self.assertEqual(
                    [f"4 ● в работе{running}", f"553 ☑ выполнено{done}"],
                    self.drive(HEADS_DRIVER, {"conducts": [], "nights": nights})["heads"][0][0][1::2])

    def test_a_closed_run_is_one_line_of_what_it_did_and_how_it_ended(self):
        steps = [
            {"id": "s1", "status": "done"},
            {"id": "s2", "status": "failed"},
            {"id": "s3", "status": "failed", "superseded": True}]
        groups = [{"id": f"A{n}", "title": "t", "status": status} for n, status in
                  enumerate(("done", "handed-back", "handed-back", "stopped", "superseded", "closed"))]
        nights = [
            {**self.night("shed", False), "counts": {"done": 5, "standing": 11}, "groups": groups},
            {**self.night("shop", False), "counts": {"done": 1}},
            {**self.night("barn", False), "groups": []}]
        shown = self.drive(
            HEADS_DRIVER,
            {
                "conducts": [
                    {**self.conduct("x", False), "steps": steps, "counts": {"done": 8, "standing": 3}},
                    self.conduct("y", False)],
                "nights": nights})
        self.assertEqual(
            (
                [
                    "Общий запуск 3 стоят · 8 выполнено · не вышло 1",
                    "Общий запуск все шаги сделаны",
                    "shed 11 стоят · 5 выполнено · передано на решение 2, остановлено 1, закрыто 1",
                    "shop 1 выполнено · всё сделано",
                    "barn "],
                []),
            (shown["past"], shown["heads"]))

    def test_what_stands_is_told_by_reasons_and_each_opens_its_tasks(self):
        parts = {
            "tasks": ["shop#3", "shop#4"],
            "later": ["shop#9"],
            "date": ["shop#8"],
            "answered": ["shop#5"],
            "stopped": ["shop#6"],
            "paused": ["shop#7"],
            "owner": []}
        counts = {
            "ready": 1,
            "running": 1,
            "standing": 7,
            "done": 5,
            "able": ["shed#1"],
            "busy": ["shop#2"],
            "past": ["shop#1"],
            "parts": parts,
            "tracking": 1,
            "syncs": 2,
            "syncing": 1,
            "unread": ["barn"],
            "stale": {"at": datetime.now().replace(hour=0, minute=7).astimezone().isoformat(), "repos": ["shed"]},
            "filed": ["shop#8", "shop#9"],
            "filed_paused": 1,
            "filed_since": 40,
            "untold": ["barn"],
            "done_today": 2,
            "others": 8,
            "agents": 2,
            "crews": [{"repo": "shop", "group": "A1", "tasks": ["shop#2", "shop#9"]}]}
        tasks = {
            "shop#3": {"title": "Third", "why": "ждёт #2", "url": "https://example.test/3"},
            "shop#4": {"title": "<b>Fourth", "why": "", "url": None},
            "shed#1": {"title": "First", "why": "", "url": None},
            "shop#7": {
                "title": "Seventh",
                "why": "отложена до 01.02.2027",
                "resume": "Not before 2027-02-01",
                "url": None}}
        given = {"conducts": [{**self.conduct("x", True), "counts": counts}], "nights": [], "tasks": tasks}
        shown = self.drive(PARTS_DRIVER, given)
        # Folded until it is asked for, and then in the server's order. A part of nothing is not told, and one the page has no
        # word for is, or the parts would not add up.
        self.assertEqual([[0, ["false"] * 4], ["false", "false", "true", "false"]], [shown["closed"], shown["opened"]])
        self.assertEqual(
            [
                ["⛓ Ждут задач 2", "chip", "rest"],
                ["… later 1", "chip", "dim"],
                ["◷ Ждут даты 1", "chip", "rest"],
                ["✓ Ответ получен 1", "chip", "rest"],
                ["✗ Остановлены 1", "chip bad", "bad"],
                ["‖ На паузе 1", "chip", "rest"]],
            shown["chips"])
        self.assertEqual(
            [
                ["Ждут задач: 2", 2],
                ["later: 1", 1],
                ["Ждут даты: 1", 1],
                ["Ответ получен: 1", 1],
                ["Остановлены: 1", 1],
                ["На паузе: 1", 1]],
            shown["pieces"])
        self.assertEqual(
            [
                ["button", "num lead", "1 ▸ готова"],
                ["button", "num", "1 ● в работе 2 агента"],
                ["button", "num", "7 ⊘ стоят"],
                ["button", "num quiet", "5 ☑ выполнено сегодня 2 (+8 сторонних) заведено 2"]],
            shown["numbers"])
        self.assertEqual(
            [
                "Задачи, которые свободный агент может начать сейчас",
                "Задачи, которые ведут агенты или которые в списке задач уже взяты\nАгентов: 2, из них с синхронизацией: 1\n"
                "shop, группа A1, один агент: shop#2, shop#9",
                "Остальные открытые задачи: каждая чего-то ждёт",
                "Задачи, которые выполнил запуск: 5, из них сегодня: 2\nСторонние: 8. Закрыты на GitHub сегодня, но не запуском: "
                "вручную, как повтор или другой сессией\nЗаведены на GitHub сегодня, вместе с уже закрытыми: 2, из них на паузе: 1\n"
                "Заведены с начала общего запуска: 40\nСторонние и заведённые сегодня не прочитаны: barn"],
            shown["abouts"])
        # The second part of what is done, and the only one where nothing is.
        self.assertRegex(shown["finished"][0], "#1.*Заведены сегодня: 2.*#8.*#9")
        # What the day made of the work is told only where every repository was read.
        for filed, said in (
            (["shop#8"], "стало меньше на 9"),
            ([f"shop#{n}" for n in range(12)], "стало больше на 2"),
            (["shop#8"] * 10, "заведено столько же, сколько закончено")
        ):
            told = {**counts, "filed": filed, "untold": None}
            with self.subTest(said):
                self.assertIn(
                    said,
                    self.drive(PARTS_DRIVER, {**given, "conducts": [{**given["conducts"][0], "counts": told}]})["abouts"][3])
        self.assertRegex(shown["able"], "#1.*First")
        self.assertEqual(["отслеживаются 1 · синхронизаций идёт 1 · открытых синхронизаций 2"], shown["aside"])
        self.assertEqual(
            ["GitHub не отвечает с 00:07, числа на это время: shed", "Без задач barn: список не читается"],
            shown["lacks"])
        for told, says in (
            ({"stale": None, "unread": None}, []),
            (
                {"stale": {**counts["stale"], "held": True}, "unread": None},
                ["GitHub не спрашивают из-за лимита с 00:07, числа на это время: shed"]),
            (
                {"stale": {**counts["stale"], "repos": None}, "unread": ["barn", "shed"]},
                ["GitHub не отвечает с 00:07, числа на это время", "Без задач barn, shed: списки не читаются"])
        ):
            with self.subTest(told):
                self.assertEqual(
                    says,
                    self.drive(
                        PARTS_DRIVER,
                        {**given, "conducts": [{**given["conducts"][0], "counts": {**counts, **told}}]})["lacks"])
        # The lists stand under the whole row of chips, and the steps are not beside the tasks.
        self.assertEqual(["head", "parts", "parts", "reasons", "parts", "task"], shown["order"][:6])
        self.assertEqual(["shares", "chips", *["parts"] * 6], shown["inside"])
        self.assertRegex(shown["pressed"][0], "#4.*<b>Fourth.*ждёт #2.*<a https://example.test/3>#3</a>.*Third")
        self.assertEqual([None] * 5, shown["pressed"][1:])
        self.assertEqual([[None] * 6, shown["pressed"], [None] * 6], [shown[key] for key in ("first", "again", "shut")])
        self.assertRegex(shown["paused"], "отложена до 01.02.2027.*#7.*Seventh")
        # What asks for a hand is alone coloured whole.
        counts["parts"] = {"tasks": ["shop#3"], "owner": ["shop#7"], "stopped": ["shop#6"]}
        chips = self.drive(PARTS_DRIVER, given)["chips"]
        self.assertEqual(
            [
                ["⛓ Ждут задач 1", "chip", "rest"],
                ["? Ждут вас 1", "chip own", "own"],
                ["✗ Остановлены 1", "chip bad", "bad"]],
            chips)
        # Each part has the row of the graph's table for the state its tasks have there.
        state = {task_graph.part(state): state for state in ("owner", "error", "paused")}
        for part, own in {**state, **{part: part for part in (*task_graph.WAITING.values(), task_graph.part("waits"))}}.items():
            self.assertEqual(own, shown["table"][part])

    def jobs(self, *lists, **tasks):
        """What `taskList` shows of each {"ids", "presses"}, for tasks given as t3={...}, by the number."""
        return self.drive(
            JOBS_DRIVER,
            {
                "lists": lists,
                "tasks": {
                   f"shop#{key[1:]}": {
                       "title": f"T{key[1:]}",
                       "url": f"https://example.test/{key[1:]}",
                       "kind": "bug",
                       **about} for key, about in tasks.items()}})

    def test_a_list_goes_by_severity_and_then_as_given_and_counts_each(self):
        [shown] = self.jobs(
            {"ids": ["shop#1", "shop#2", "shop#3", "shop#4", "shop#5", "shop#6"], "presses": ["medium", "low", "low"]},
            t1={"severity": "low"},
            t2={"severity": "medium"},
            t3={"severity": ""},
            t4={"severity": "critical", "kind": "security"},
            t5={"severity": "medium", "kind": ""},
            t6={"severity": None})
        first, medium, low, again = shown["states"]
        self.assertEqual("critical 1·medium 2·low 1·без метки важности 1·метки не прочитаны 1", first["tally"])
        self.assertEqual(
            [
                ["critical", "⛨", "#4", "T4"],
                ["medium", "✱", "#2", "T2"],
                ["medium", "", "#5", "T5"],
                ["low", "✱", "#1", "T1"],
                ["—", "✱", "#3", "T3"],
                ["н/д", "✱", "#6", "T6"]],
            first["rows"])
        # One severity alone, then another in its place, and all of them back.
        self.assertEqual((["medium 2"], ["#2", "#5"]), (medium["pressed"], [row[2] for row in medium["rows"]]))
        self.assertEqual((["low 1"], ["#1"]), (low["pressed"], [row[2] for row in low["rows"]]))
        self.assertEqual(first, again)
        # The number alone is a link.
        self.assertEqual([[f"#{n}", f"https://example.test/{n}"] for n in (4, 2, 5, 1, 3, 6)], shown["links"])

    def test_a_reason_all_share_is_said_once_and_others_head_their_rows(self):
        same, apart = self.jobs(
            {"ids": ["shop#1", "shop#2"]},
            {"ids": ["shop#1", "shop#3", "shop#4", "shop#5"]},
            t1={"severity": "low", "why": "ждёт #9"},
            t2={"severity": "high", "why": "ждёт #9"},
            t3={"severity": "medium", "why": "ждёт #8"},
            t4={"severity": "high", "why": "ждёт #9"},
            t5={"severity": "low"})
        self.assertEqual(("ждёт #9", ["#2", "#1"]), (same["shared"], [row[2] for row in same["states"][0]["rows"]]))
        self.assertIsNone(apart["shared"])
        # One with no reason does not stand under another's.
        self.assertEqual(
            ["#5", "ждёт #9", "#4", "#1", "ждёт #8", "#3"],
            [row if isinstance(row, str) else row[2] for row in apart["states"][0]["rows"]])

    def test_a_row_names_its_repository_only_in_a_list_over_several(self):
        tasks = {key: {"title": key, "severity": "high"} for key in (
            "shop#1",
            "shop#2",
            "shed#1",
            "shop owed (not filed)")}
        one, two, owed = self.drive(
            JOBS_DRIVER,
            {
                "tasks": tasks,
                "lists": [
                    {"ids": ["shop#1", "shop#2"]},
                    {"ids": ["shop#1", "shed#1"]},
                    {"ids": ["shop owed (not filed)"]}]})
        self.assertEqual(
            [["#1", "#2"], ["shop #1", "shed #1"], ["без номера"]],
            [[row[2] for row in shown["states"][0]["rows"]] for shown in (one, two, owed)])

    def test_a_long_list_shows_ten_rows_and_the_rest_when_asked_and_stays_so(self):
        [shown, short] = self.jobs(
            {"ids": [f"shop#{n}" for n in range(1, 23)], "presses": ["ещё", "T3"]},
            {"ids": [f"shop#{n}" for n in range(1, 11)]},
            **{f"t{n}": {"severity": "high", "resume": "Not before May"} for n in range(1, 23)})
        first, whole, opened = shown["states"]
        self.assertEqual(
            [(10, "ещё 12"), (22, "только первые 10")],
            [(len(state["rows"]), state["more"]) for state in (first, whole)])
        self.assertEqual(
            ["high", "✱", "#3", "T3", "важность high, ошибка · Вернуть в работу, когда: Not before May"],
            opened["rows"][2])
        self.assertTrue(shown["kept"])
        self.assertEqual((10, None), (len(short["states"][0]["rows"]), short["states"][0]["more"]))

    def test_nothing_left_shows_no_bar_and_no_chips(self):
        given = {
            "conducts": [{
                **self.conduct("x", True),
                "counts": {"ready": 0, "running": 0, "standing": 0, "done": 5, "able": [], "parts": {}}}],
            "nights": []}
        self.assertEqual(
            [[["0 ▸ готовы", "0 ● в работе", "0 ⊘ стоят", "5 ☑ выполнено"], []]],
            self.drive(HEADS_DRIVER, given)["heads"])

    def test_a_night_is_told_once_by_its_card_with_its_step_and_since_when(self):
        steps = [
            {"id": "s1", "repo": "shop", "kind": "run", "status": "done"},
            {"id": "s2", "repo": "shop", "kind": "run", "status": "running", "launched": "2026-01-01T01:00:00+00:00"},
            {"id": "s3", "repo": "shed", "kind": "run", "status": "running", "launched": "2026-01-01T01:00:00+00:00"},
            {
                "id": "s4",
                "repo": "barn",
                "kind": "run",
                "status": "running",
                "night": "20251201-010101",
                "launched": "2026-01-01T01:00:00+00:00"},
            {"id": "s5", "repo": "yard", "kind": "run", "status": "running", "launched": "2026-01-01T01:00:00+00:00"}]
        self.clock = datetime.now(timezone.utc).isoformat()
        begun = {"started": self.clock}
        nights = [
            {**self.night("shop", True), **begun},
            {**self.night("mine", True), **begun},
            # A night a step went on with began before it; the last one of `shed` ended before its step; `yard`'s has just ended.
            {**self.night("barn", True), "run": "20251201-010101", "started": "2025-12-01T01:01:01+00:00"},
            {**self.night("shed", False), "started": "2025-12-31T01:00:00+00:00"},
            {**self.night("yard", False), **begun}]
        shown = self.drive(ONCE_DRIVER, {"conducts": [{**self.conduct("x", True), "steps": steps}], "nights": nights})
        self.assertEqual("", shown["net"])
        cards = {head.split()[0]: head for head in shown["cards"]}
        self.assertEqual(["shop", "mine", "barn", "shed"], [head.split()[0] for head in shown["cards"]])
        for repo, step in (("shop", "s2"), ("barn", "s4"), ("shed", "s3")):
            self.assertRegex(cards[repo], rf"^{repo} {step} · с \d")
        # The day is told of a night of another day alone.
        self.assertRegex(cards["mine"], r"^mine с \d\d:\d\d$")
        self.assertRegex(cards["barn"], r"^barn s4 · с \d\d\.12, \d\d:\d\d$")
        self.assertRegex(shown["since"][2], r"^Ночь начата \d\d\.12\.2025, \d\d:\d\d$")
        # One whose state does not say when it began has no time and no tooltip.
        for started in ({"started": None}, {}):
            night = {**self.night("shop", True), **started}
            told = self.drive(ONCE_DRIVER, {"conducts": [{**self.conduct("x", True), **started}], "nights": [night]})
            self.assertEqual((["shop "], [""]), (told["cards"], told["since"]))
        # Beside the cards no line tells of a running night, and nothing counts the conductor's plan.
        self.assertEqual([], [line for line in shown["lines"] if "ноч" in line])
        self.assertNotRegex(shown["open"], r"Шаги: |выполнено \d")
        self.assertEqual(["s2", "s3", "s4", "s5", "s1"], re.findall(r"s\d", shown["folded"]))
        self.assertTrue(shown["folded"].startswith("Шаги запуска●"), shown["folded"])

    def test_a_deps_night_stands_under_its_repositorys_one_card_and_has_no_step_and_no_numbers(self):
        self.clock = datetime.now(timezone.utc).isoformat()
        home = "https://github.com/own/shop"
        pulls = [
            {"number": 30, "title": "bump a", "state": "merged"},
            {"number": 31, "title": "bump b", "state": "rebase"},
            {"number": 32, "title": "bump c", "state": "repair", "issue": {"number": 7, "url": f"{home}/issues/7"}},
            {"number": 33, "title": "bump d", "state": "one this page does not know"}]
        deps = {
            **self.night("shop", True),
            "run": "20260101-020202",
            "started": self.clock,
            "counts": None,
            "deps": [{"issue": None, "why": "said", "url": f"{home}/pull/{pull['number']}", **pull} for pull in pulls],
            "groups": []}
        repair = {"id": "D1", "title": "Repair the bump", "status": "running", "issues": [7]}
        counts = {"ready": 1, "running": 1, "standing": 0, "done": 5}
        steps = [{"id": "s1", "repo": repo, "kind": "run", "status": "running"} for repo in ("shop", "shed")]
        lines = (r"Обновления зависимостей · с \d\d:\d\d⏳ PR #31 bump b · ждёт rebase от Dependabot"
                 r"● PR #32 bump c · чинит агент, #7⏳ PR #33 bump d · ждётГотово: 1✓ PR #30 bump a · слит")

        def shown(steps, *nights):
            given = {"conducts": [{**self.conduct("x", True), "steps": steps}] if steps else [], "nights": nights}
            return self.drive(ONCE_DRIVER, given)
        beside = shown(
            steps[:1],
            {**deps, "groups": [repair]},
            {**self.night("shop", True), "started": self.clock, "counts": counts})
        self.assertEqual("", beside["net"])
        self.assertEqual(1, len(beside["cards"]))
        self.assertRegex(beside["cards"][0], r"^shop s1 · с \d\d:\d\d1 ▸ готова")
        self.assertRegex(beside["open"], lines)
        self.assertIn("Repair the bump", beside["titles"])
        # The night a step has just launched, which wrote nothing yet, is its repository's card too.
        starting = shown(steps, deps)
        self.assertEqual(["shop s1", "shed s1"], starting["cards"])
        self.assertRegex(starting["open"], f"ночь начинается, задач ещё нет{lines}")
        alone = shown([], deps)
        self.assertEqual(["shop "], alone["cards"])
        self.assertRegex(alone["open"], f"^shop {lines}$")
        self.assertNotIn("задач ещё нет", alone["open"])

    def test_a_deps_night_in_the_archive_is_named_as_what_it_was(self):
        past = {**self.night("shed", False), "deps": [], "counts": {"done": 1, "standing": 0}}
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [past]})
        self.assertIn("обновления зависимостей, ", shown["past"])

    def test_the_queue_and_the_waits_are_a_line_each_with_what_holds_them_in_the_tooltip(self):
        steps = [
            {"id": "s1", "repo": "shop", "kind": "run", "status": "running"},
            {"id": "s2", "repo": "shop", "kind": "run", "status": "pending", "after": [], "blocked_by": []},
            {
                "id": "s3",
                "repo": "shed",
                "kind": "run",
                "status": "pending",
                "after": ["s5", "s8"],
                "blocked_by": ["Q1", "Q2"]},
            {"id": "s4", "repo": "shed", "kind": "run", "status": "pending", "after": ["s1"]},
            {
                "id": "s5",
                "repo": "shed",
                "kind": "wait",
                "status": "running",
                "cond": {"type": "date", "until": "2026-12-15"}},
            {
                "id": "s6",
                "repo": "barn",
                "kind": "wait",
                "status": "pending",
                "after": ["s4"],
                "cond": {"type": "date", "until": "2026-12-16"}},
            {
                "id": "s7",
                "repo": "barn",
                "kind": "wait",
                "status": "running",
                "cond": {"type": "pr-merged", "number": 7, "until": "2026-12-17"}},
            {
                "id": "s8",
                "repo": "barn",
                "kind": "wait",
                "status": "done",
                "cond": {"type": "issue-closed", "number": 8}},
            {"id": "s9", "repo": "barn", "kind": "run", "status": "pending"}]
        run = {
            **self.conduct("x", True),
            "steps": steps,
            "questions": [{"id": "Q1", "text": "?", "answer": None}, {"id": "Q2", "text": "?", "answer": "yes"}]}
        shown = self.drive(ONCE_DRIVER, {"conducts": [run], "nights": [self.night("shop", True)]})
        self.assertEqual(
            [
                [
                    "в очереди: shop, shed, barn",
                    [
                        "s2 ждёт конца ночи shop (s1)",
                        "s3 ждёт 15.12.2026, 00:00 (s5), ответа на Q1\ns4 ждёт конца ночи shop (s1)",
                        "s9 ждёт своей очереди"]],
                [
                    "ждут даты: shed 15.12.2026, 00:00, barn 16.12.2026, 00:00",
                    ["s5 ждёт 15.12.2026, 00:00", "s6 ждёт конца ночи shed (s4), затем 16.12.2026, 00:00"]],
                ["ждут: слияния PR barn#7", ["s7 ждёт слияния PR barn#7, не дольше 17.12.2026, 00:00"]]],
            shown["queue"])
        # They stand under the cards.
        self.assertLess(shown["open"].index("shop task"), shown["open"].index("в очереди"))
        shown = self.drive(ONCE_DRIVER, {"conducts": [self.conduct("x", True)], "nights": []})
        self.assertEqual([], shown["queue"])

    def starting(self, able, places, **parts):
        """An open run with these ready tasks, whose repositories stand in these places."""
        about = lambda severity, **more: {
            "title": "T",
            "severity": severity,
            "kind": "bug",
            "why": "",
            "url": None,
            **more}  # noqa: E731
        return {
            "conducts": [{
                **self.conduct("x", True),
                "counts": {"ready": len(able), "running": 0, "standing": 0, "done": 0, "able": able, "parts": parts}}],
            "nights": [],
            "places": places,
            "tasks": {
                "shop#1": about("low"),
                "shop#2": about("high"),
                "shop#3": about("critical", why="ждёт #9", held=["shop#9"]),
                "shed#4": about("medium"),
                "barn#5": about("critical"),
                "yard#6": about("high")}}

    def test_what_is_ready_is_parted_by_when_it_starts_under_a_switch_that_is_kept(self):
        places = {
            "shop": {"place": "soon", "say": "", "why": "", "red": []},
            "shed": {"place": "planned", "say": "в плане: после s2, до 10.01", "why": "", "red": []},
            "barn": {"place": "held", "say": "на паузе по решению от 27.12", "why": "s1", "red": ["7"]},
            "yard": {"place": "none", "say": "без плана", "why": "", "red": []}}
        able = ["shop#1", "shop#2", "shed#4", "barn#5", "yard#6"]
        seen = self.drive(STARTS_DRIVER, self.starting(able, places, files=["shop#3"]))
        self.assertIn("2", seen["head"][0])
        self.assertIn("скоро", seen["head"][0])
        self.assertIn("5 доступно", seen["head"][0])
        self.assertIn("в плане: 2, без плана: 1", seen["head"][1])
        soon = [
            "ждут свободного места",
            ["shop #2", False],
            ["shop #1", False],
            "пока #9 освободит файлы",
            ["shop #3", False]]
        near = {"pressed": "в работе ближайшее", "parts": [["скоро начнутся: 2, ждут файлов: 1", "true"]], "rows": soon}
        self.assertEqual(near, seen["near"])
        # The one on pause is the gravest, and stands dim after what can start before it, with its pause said once.
        planned = [
            "shed: после s2, до 10.01",
            ["shed #4", False],
            "barn: на паузе по решению от 27.12, main красный, #7",
            ["barn #5", True]]
        heads = [near["parts"][0], ["в плане: 2", "true"], ["без плана: 1", "true"]]
        self.assertEqual(
            {"pressed": "все доступные", "parts": heads, "rows": [*soon, *planned, ["yard #6", False]]},
            seen["all"])
        # Each part folds by itself, and that and the switch outlive the next answer.
        self.assertEqual(
            {
                "pressed": "все доступные",
                "parts": [heads[0], ["в плане: 2", "false"], heads[2]],
                "rows": [*soon, ["yard #6", False]]},
            seen["again"])
        self.assertEqual(near, seen["back"])

    def test_one_number_says_what_is_ready_where_a_night_that_runs_takes_it_all(self):
        soon = {"place": "soon", "say": "", "why": "", "red": []}
        for name, able, places in (
            ("every one is soon", ["shop#1", "shed#4"], {"shop": soon, "shed": soon}),
            ("one repository", ["shop#1", "shop#2"], {"shop": {**soon, "place": "planned", "say": "в плане: s2"}}),
            ("a server not yet restarted", ["shop#1", "shed#4"], None)):
            with self.subTest(name):
                shown = self.drive(LIST_DRIVER, self.starting(able, places))
                self.assertEqual("", shown["net"])
                for word in ("скоро", "доступно", "в плане"):
                    self.assertNotIn(word, shown["open"])

    def test_a_night_behind_a_pause_is_in_no_queue_and_its_repository_is_named_with_the_pause(self):
        date = {"type": "date", "until": "2099-01-10"}
        steps = [
            {"id": "s1", "repo": None, "kind": "wait", "status": "running", "cond": date},
            {"id": "s2", "repo": "barn", "kind": "run", "status": "pending", "after": ["s1"], "behind": ["s1"]},
            {"id": "s3", "repo": "shop", "kind": "run", "status": "pending", "after": [], "behind": []},
            {"id": "s4", "repo": "shed", "kind": "wait", "status": "running", "cond": date}]
        place = lambda name, why="", red=(): {"place": name, "say": "", "why": why, "red": list(red)}  # noqa: E731
        run = {**self.conduct("x", True), "steps": steps}
        given = {
            "conducts": [run],
            "nights": [],
            "places": {
                "shop": place("planned"),
                "barn": place("held", "s1, до 10.01: by the owner's word", ["7"]),
                "yard": place("none", red=["8"]),
                "shed": place("none")}}
        self.assertEqual(
            [
                ["в очереди: shop", ["s3 ждёт своей очереди"]],
                ["на паузе по вашему слову: barn: main красный, #7", ["s1, до 10.01: by the owner's word"]],
                ["ночей нет: yard: main красный, #8", ["Его починку не ведёт и не ждёт ни одна ночь"]],
                # The day that is the pause's alone is told by it, and any other stays.
                ["ждут даты: shed 10.01.2099, 00:00", ["s4 ждёт 10.01.2099, 00:00"]]],
            self.drive(ONCE_DRIVER, given)["queue"])

    def test_a_night_from_a_server_not_yet_restarted_is_shown(self):
        # The page is read from disk at each load, and the server that answers it may be an older one.
        shown = self.drive(LIST_DRIVER, {"conducts": [self.conduct("x", True)], "nights": [self.night("shop", True)]})
        self.assertEqual("", shown["net"])
        self.assertIn("shop task", shown["open"])

    def test_a_wait_says_what_it_waits_for(self):
        from conduct_board import CONDITIONS
        steps = [{
            "id": f"s{i}",
            "repo": "shop",
            "kind": "wait",
            "status": "running",
            "cond": {"type": kind, "number": 7, "until": "2026-12-15"}} for i, kind in enumerate(CONDITIONS)]
        steps += [
            {
                "id": "later",
                "repo": "shop",
                "kind": "wait",
                "status": "pending",
                "cond": {"type": "issue-closed", "number": 8}},
            {"id": "odd", "repo": "shop", "kind": "wait", "status": "running", "cond": {"type": "new"}}]
        text = self.drive(ONCE_DRIVER, {"conducts": [{**self.conduct("x", True), "steps": steps}], "nights": []})["folded"]
        for i, kind in enumerate(CONDITIONS):
            self.assertRegex(text, rf"⏳ s{i} ждёт \S", kind)
        self.assertIn("ждёт закрытия shop#7 (не дольше 15.12.2026, 00:00)", text)
        self.assertIn("○ later ожидание закрытия shop#8 — в очереди", text)
        self.assertIn("odd shop ожидание — идёт", text)


if __name__ == "__main__":
    unittest.main()
