import time
import unittest
from datetime import datetime, timezone

from viewer.cases import LIST_DRIVER, ONCE_DRIVER, RUN, RunsCase

QUIET_DRIVER = r"""
const leaf = node => node.tag === "span" && node.kids.every(kid => typeof kid === "string" || kid.tag === "svg");
const marks = node => leaf(node) && /ответ/.test(node.textContent) ? [[node.className, node.textContent]]
  : (node.kids || []).flatMap(marks);
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => process.stdout.write(JSON.stringify(marks($("runs")))));
"""

SIZES_DRIVER = r"""
{ const all = (node, test) => [...test(node) ? [node] : [], ...(node.kids || []).flatMap(kid => all(kid, test))];
const idle = node => node.className === "idle", card = node => node.className === "task", key = node => node.dataset.key.split("/").at(-1);
fetch = async () => ({ ok: true, json: async () => given });
runs().then(() => {
  const both = { kids: [$("runs"), $("past")] }, lines = all(both, idle), under = lines.flatMap(line => all(line, card));
  process.stdout.write(JSON.stringify({ cards: all(both, card).filter(each => !under.includes(each)).map(key), lines: lines.map(line => line.kids[0].kids.slice(0, -1).map(kid => kid.textContent).filter(Boolean)) }));
}); }
"""


class TasksPageTests(RunsCase):
    def test_a_wait_for_a_claim_is_told_from_a_silence_and_asks_nothing_of_the_owner(self):
        silent = datetime.now(timezone.utc).timestamp() - 49 * 60
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [
                {"id": "B7", "title": "B7", "status": "yielded", "waits": "X3: 5 файлов", "activity": None},
                {"id": "X3", "title": "X3", "status": "running", "activity": silent}]}
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [night]})
        self.assertIn("⏳B7ждёт X3: 5 файлов", shown["open"])
        self.assertEqual(1, shown["open"].count("⚠"))
        self.assertIn("X3⚠ ответ 49 мин назад", shown["open"])

    def test_a_group_is_red_only_where_its_process_or_its_end_is_lost(self):
        now = datetime.now(timezone.utc).timestamp()
        for state, minutes, said in (
            ("starting", 1, "●A1запускается"),
            ("absent", 3, "⏳A1процесса ещё нет"),
            ("closing", 2, "●A1завершает: проверяет слияние"),
            ("merged", 2, "●A1слит, закрывается"),
            ("unread", 15, "✗A1ночь не забрала результат, 15 мин"),
            ("lost", 9, "✗A1процесс не найден")
        ):
            group = {
                "id": "A1",
                "title": "A1",
                "status": "running",
                "at": {"state": state, "since": now - 60 * minutes}}
            with self.subTest(state):
                night = {"repo": "shop", "run": RUN, "open": True, "groups": [group]}
                shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [night]})["open"]
                self.assertIn(said, shown)
                self.assertEqual(state in ("unread", "lost"), "✗" in shown)

    def test_a_sync_that_waits_for_a_fix_asks_nothing_of_the_owner(self):
        night = {
            "repo": "shop",
            "run": RUN,
            "open": True,
            "groups": [
                {"id": "sync-1", "title": "S1", "status": "unmerged", "waits": "blueprint-harness#958"},
                {"id": "sync-2", "title": "S2", "status": "conductor", "waits": None}]}
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [night]})
        for line in ("⏳S1ждёт исправления blueprint-harness#958", "◆S2решает оркестратор"):
            self.assertIn(line, shown["open"])

    def test_what_nobody_works_on_is_a_line_and_the_order_is_work_the_owner_the_rest(self):
        def group(gid, status, launched, **more):
            return {"id": gid, "title": gid, "status": status, "launched": f"2026-01-01T0{launched}:00:00Z", **more}
        at = {"state": "absent", "since": 0}
        groups = [
            group("A1", "stopped", 9, reason="CI is red"),
            group("A2", "handed-back", 1, reason="which key"),
            group("A3", "running", 2),
            group("A4", "superseded", 8, replaced=3159, sync=True, reason="Sync #3156 is not merged"),
            group("A5", "yielded", 7, waits="X3: 5 файлов"),
            group("A6", "running", 3, at=at),
            group("A7", "account", 4),
            group("A8", "running", 5, at={**at, "state": "lost"}),
            group("A9", "done", 6)]
        for is_open in (True, False):
            with self.subTest(is_open):
                night = {**self.night("shop", is_open), "groups": groups}
                shown = self.drive(SIZES_DRIVER, {"conducts": [], "nights": [night]})
                self.assertEqual(["A6", "A3", "A7", "A2"], shown["cards"])
                lines = [
                    ["✗", "A1", "остановлено · CI is red"],
                    ["↷", "A4", "заменён PR #3159"],
                    ["⏳", "A5", "ждёт X3: 5 файлов"],
                    ["✓", "A9", "готово"],
                    ["✗", "A8", "процесс не найден"]]
                # An open night has what is finished, a replaced sync with it, in a fold after the rest.
                self.assertEqual([lines[n] for n in ((0, 2, 4, 1, 3) if is_open else range(5))], shown["lines"])

    def test_a_group_handed_back_is_told_by_what_became_of_it(self):
        two = [{"id": "#4", "title": "Four", "closed": True}, {"id": "#5", "title": "Five"}]
        groups = [
            {"id": "A1", "title": "A1", "status": "unchanged", "answers": ["Q371"]},
            {"id": "A2", "title": "A2", "status": "decided", "answers": ["Q3"]},
            {"id": "A3", "title": "A3", "status": "conductor", "reason": "which key"},
            {"id": "A4", "title": "A4", "status": "handed-back", "issues": [4, 5], "tasks": two, "reason": "which key"},
            {"id": "A5", "title": "A5", "status": "shut"}]
        shown = self.drive(LIST_DRIVER, {"conducts": [], "nights": [{**self.night("shop", True), "groups": groups}]})["open"]
        for said in (
            "✓A2решено, ждёт следующей ночи (Q3)",
            "◆A3решает оркестраторwhich key",
            "#4 Four ✓ закрыта",
            "передано на решениеwhich key"
        ):
            self.assertIn(said, shown)
        self.assertNotIn("Five ✓", shown)
        self.assertEqual(1, shown.count("?"))
        live, folded = shown.split("Готово: 2")
        self.assertNotIn("A1", live)
        self.assertIn("✓A1закрыта без изменений в коде (Q371)✓A5закрыта", folded)

    def test_a_long_title_is_whole_in_its_tooltip(self):
        self.assertEqual(
            ["shop task"],
            self.drive(ONCE_DRIVER, {"conducts": [], "nights": [self.night("shop", True)]})["titles"])

    def test_a_task_says_how_long_it_has_been_quiet_and_marks_one_that_may_hang(self):
        ago = lambda minutes: time.time() - minutes * 60
        groups = [{"id": f"A{i}", "title": f"A{i}", "status": "running", "activity": ago(minutes)}
                  for i, minutes in enumerate((2, 14.7, 45))] + [{"id": "A9", "title": "A9", "status": "done"}]
        runs = [{**self.conduct("x", True), "activity": ago(150)}]
        shown = self.drive(QUIET_DRIVER, {"conducts": runs, "nights": [{**self.night("shop", True), "groups": groups}]})
        # The conductor waits on its steps and on the owner in silence, so its age is never marked; what reads as 15
        # minutes is marked as 15 minutes.
        self.assertEqual(
            [
                ["dim", "ответ 2 ч 30 мин назад"],
                ["dim", "ответ 2 мин назад"],
                ["wait", "⚠ ответ 15 мин назад"],
                ["wait", "⚠ ответ 45 мин назад"]],
            shown)


if __name__ == "__main__":
    unittest.main()
