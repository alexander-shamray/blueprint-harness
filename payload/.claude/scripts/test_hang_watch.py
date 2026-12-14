"""hang_watch.py and the hang-notice.sh hook: a dispatched executor's hung command noticed and ended alone."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import hang_watch as hw

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "hang-notice.sh"
NOW = 1_800_000_000.0
EXECUTOR, MCP, SHELL, TESTS, OTHER = 100, 101, 200, 201, 300


def stamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def call(key, command, at, tool="Bash", background=False):
    given = {"command": command, **({"run_in_background": True} if background else {})}
    return {"type": "assistant", "timestamp": stamp(at),
            "message": {"content": [{"type": "tool_use", "id": key, "name": tool, "input": given}]}}


def answer(key, at):
    return {"type": "user", "timestamp": stamp(at),
            "message": {"content": [{"type": "tool_result", "tool_use_id": key, "content": "ok"}]}}


class Table:
    """A process table the test moves forward: each read is the current one, and `ended` what end_tree stopped."""

    def __init__(self, procs):
        self.procs = {proc.pid: proc for proc in procs}
        self.ended = []
        # What the system counts that no read shows: the CPU of processes that started and exited between two reads.
        self.exited = 0.0

    def __call__(self):
        return dict(self.procs)

    def end(self, tree, read=None):
        ended = [proc for proc in tree.values() if self.procs.get(proc.pid) == proc]
        for proc in ended:
            del self.procs[proc.pid]
        self.ended += ended
        return ended

    def spent(self, procs, tree):
        return None if self.exited is None else (self.exited + sum(proc.cpu for proc in procs.values()), dict(procs))

    def spend(self, pid, cpu):
        proc = self.procs[pid]
        self.procs[pid] = hw.Proc(proc.pid, proc.ppid, proc.started, proc.cpu + cpu, proc.name)


def session(started):
    """The executor and an MCP server it started at launch, as every executor has."""
    return [hw.Proc(EXECUTOR, 1, started, 50.0), hw.Proc(MCP, EXECUTOR, started + 2, 5.0)]


class WatchCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.transcript = self.tmp / "session.jsonl"
        self.notice = self.tmp / "G1.hang-notice"

    def write(self, *records, wrote):
        self.transcript.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        os.utime(self.transcript, (wrote, wrote))

    def watch(self, table, done=None):
        watch = hw.Watch(EXECUTOR, lambda: str(self.transcript), self.notice, read=table, done=done,
                         account=lambda executor: table)
        patch = mock.patch.object(hw, "end_tree", table.end)
        patch.start()
        self.addCleanup(patch.stop)
        return watch

    def steps(self, watch, table, start, count, spend=None):
        for minute in range(count):
            if spend:
                spend(table, minute)
            watch.step(start + minute * 60)


class HungCommandTests(WatchCase):
    def test_a_test_run_that_can_never_end_is_ended_and_its_executor_told(self):
        # A backend night's test run stood two and a half hours blocked for good: nothing written, no CPU.
        began = NOW - 3 * 3600
        called = NOW - 40 * 60
        self.write(call("toolu_tests", "dotnet test", called), wrote=called + 1)
        table = Table(session(began) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.1, "bash"),
                                        hw.Proc(TESTS, SHELL, called + 2, 30.0)])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 11)
        self.assertEqual({SHELL, TESTS}, {proc.pid for proc in table.ended})
        self.assertIn(EXECUTOR, table.procs)
        self.assertIn(MCP, table.procs)
        key, text = self.notice.read_text(encoding="ascii").splitlines()
        self.assertEqual("toolu_tests", key)
        self.assertIn("hung", text)
        self.assertEqual("dotnet test", watch.report()[0]["command"])
        self.assertEqual("the executor was not told", watch.report()[0]["followed"])

    def test_a_polling_loop_on_a_dead_container_is_ended(self):
        # `until docker exec ... await_startup; do sleep 2; done`: the loop's shell spends a little CPU on each pass
        # and every `docker exec` it starts exits within the minute, so only the shell stands at each read.
        called = NOW - 35 * 60
        self.write(call("toolu_loop", "until docker exec db await_startup; do sleep 2; done", called),
                   wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 3.0, "bash")])
        watch = self.watch(table)

        def spend(table, minute):
            if SHELL not in table.procs:
                return
            table.spend(SHELL, 1.5)
            table.procs.pop(400 + minute - 1, None)
            table.procs[400 + minute] = hw.Proc(400 + minute, SHELL, NOW + minute * 60, 0.05)
            # Measured on Windows, the whole loop, its shell included, costs 0.19 of a core with `sleep 1`.
            table.exited += 0.16 * 60

        self.steps(watch, table, NOW, 12, spend)
        self.assertIn(SHELL, {proc.pid for proc in table.ended})
        self.assertNotIn(MCP, {proc.pid for proc in table.ended})

    def test_a_silent_wait_on_ci_is_never_ended(self):
        # Silent, idle and old, but a wait /ship step 6 names: Claude Code's own two hours end it first.
        called = NOW - 100 * 60
        self.write(call("toolu_ci", "gh pr checks 12 --watch --fail-fast --interval 60", called), wrote=called)
        table = Table(session(NOW - 3600 * 3) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.2, "bash"),
                                                hw.Proc(TESTS, SHELL, called + 2, 0.4)])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 15)
        self.assertEqual([], table.ended)
        self.assertEqual([], watch.hangs)
        self.assertFalse(self.notice.exists())

    def test_a_background_command_is_never_judged(self):
        called = NOW - 100 * 60
        self.write(call("toolu_bg", "sleep 9999", called, background=True), wrote=called)
        table = Table(session(NOW - 3600 * 3) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash")])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 15)
        self.assertEqual([], table.ended)

    def test_a_long_build_using_cpu_is_never_ended(self):
        called = NOW - 60 * 60
        self.write(call("toolu_build", "dotnet build", called), wrote=called)
        table = Table(session(NOW - 3600 * 3) + [hw.Proc(SHELL, EXECUTOR, called + 1, 600.0, "bash")])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 15, lambda table, minute: table.spend(SHELL, 45.0))
        self.assertEqual([], table.ended)

    def test_a_busy_run_whose_children_turn_over_is_not_idle(self):
        # Each project's test host works for a few minutes and exits: summed over the tree, the CPU then falls.
        called = NOW - 60 * 60
        self.write(call("toolu_turn", "dotnet build && dotnet test", called), wrote=called)
        table = Table(session(NOW - 3600 * 3) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.1, "bash"),
                                                hw.Proc(500, SHELL, called + 2, 900.0, "dotnet")])
        watch = self.watch(table)

        def spend(table, minute):
            if minute % 3 == 0:
                table.procs.pop(500 + minute - 3, None)
                table.procs[500 + minute] = hw.Proc(500 + minute, SHELL, NOW + minute * 60, 0.0, "testhost")
            table.spend(max(pid for pid in table.procs if pid >= 500), 40.0)

        self.steps(watch, table, NOW, 15, spend)
        self.assertEqual([], table.ended)

    def short_children(self, table):
        called = NOW - 60 * 60
        self.write(call("toolu_short", "py -3.12 .claude/scripts/shard-harness-suite.py", called), wrote=called)
        table.procs[SHELL] = hw.Proc(SHELL, EXECUTOR, called + 1, 0.1, "bash")
        return self.watch(table)

    def test_a_command_whose_whole_load_is_children_shorter_than_a_judgement_is_never_idle(self):
        # A suite of thousands of `git` and `bash` runs, ended at 31 minutes while it worked: no read held its load.
        table = Table(session(NOW - 3600 * 3))
        watch = self.short_children(table)

        def spend(table, minute):
            table.exited += 45.0

        self.steps(watch, table, NOW, 40, spend)
        self.assertEqual([], table.ended)
        self.assertEqual([], watch.hangs)

    def test_a_command_whose_short_children_stopped_is_ended(self):
        # It worked for ten minutes and then blocked: what they used holds it only while it is within IDLE_SPAN.
        table = Table(session(NOW - 3600 * 3))
        watch = self.short_children(table)

        def spend(table, minute):
            table.exited += 45.0 if minute < 10 else 0.0

        self.steps(watch, table, NOW, 13, spend)
        self.assertEqual([], table.ended)
        self.steps(watch, table, NOW + 13 * 60, 7)
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_where_the_system_gives_no_total_the_reads_alone_judge(self):
        table = Table(session(NOW - 3600 * 3))
        table.exited = None
        self.steps(self.short_children(table), table, NOW, 11)
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_what_the_executors_other_processes_use_is_not_the_commands(self):
        # The total is the whole executor's: its own CPU and a live server's say nothing of the command.
        table = Table(session(NOW - 3600 * 3))
        watch = self.short_children(table)

        def spend(table, minute):
            table.spend(EXECUTOR, 30.0)
            table.spend(MCP, 30.0)

        self.steps(watch, table, NOW, 11, spend)
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_a_watch_whose_account_cannot_be_made_still_judges(self):
        called = NOW - 60 * 60
        self.write(call("toolu_bare", "pytest", called), wrote=called)
        table = Table([*session(NOW - 3600 * 3), hw.Proc(SHELL, EXECUTOR, called + 1, 0.1, "bash")])
        self.watch(table)
        watch = hw.Watch(EXECUTOR, lambda: str(self.transcript), self.notice, read=table,
                         account=mock.Mock(side_effect=OSError))
        self.steps(watch, table, NOW, 11)
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_a_busy_process_whose_parent_exited_keeps_the_command_from_idle(self):
        # An msys `exec` leaves the command's own process under a parent that has exited: out of the tree, but busy.
        called = NOW - 60 * 60
        self.write(call("toolu_exec", "dotnet test", called), wrote=called)
        table = Table(session(NOW - 3600 * 3) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.1, "bash"),
                                                hw.Proc(599, SHELL, called + 2, 0.0, "bash"),
                                                hw.Proc(600, 599, called + 2, 100.0, "dotnet")])
        watch = self.watch(table)

        def spend(table, minute):
            if minute == 1:
                del table.procs[599]
            table.spend(600, 45.0)

        self.steps(watch, table, NOW, 15, spend)
        self.assertEqual([], table.ended)

    def test_an_orphan_whose_parent_lived_between_two_judgements_keeps_the_command_from_idle(self):
        # The parent `exec` left is read at one of the steps between judgements and never at a judgement.
        called = NOW - 60 * 60
        self.write(call("toolu_brief", "dotnet test", called), wrote=called)
        table = Table(session(NOW - 3600 * 3) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.1, "bash")])
        watch = self.watch(table)
        for tick in range(int(15 * 60 / hw.TRACK)):
            at = NOW + tick * hw.TRACK
            if tick == 3:
                table.procs[599] = hw.Proc(599, SHELL, at - 1, 0.0, "bash")
                table.procs[600] = hw.Proc(600, 599, at - 1, 0.0, "dotnet")
            if tick == 4:
                del table.procs[599]
            if 600 in table.procs:
                table.spend(600, hw.TRACK * 0.75)
            watch.step(at)
        self.assertEqual([], table.ended)

    def test_the_run_reads_processes_between_judgements(self):
        # A parent that lives between two judgements is read only if `run` asks more often than it judges.
        import dispatch_run
        self.assertLess(dispatch_run.HANG_STEP, hw.JUDGE)
        self.assertLessEqual(dispatch_run.HANG_STEP, hw.TRACK)

    def test_the_transcript_is_read_once_a_judgement(self):
        called = NOW - 40 * 60
        self.write(call("toolu_r", "pytest", called), wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash")])
        found = []
        watch = hw.Watch(EXECUTOR, lambda: found.append(1) or str(self.transcript), self.notice, read=table,
                         account=lambda executor: table)
        for tick in range(int(2 * hw.JUDGE / hw.TRACK)):
            watch.step(NOW + tick * hw.TRACK)
        self.assertEqual(2, len(found))

    def test_an_orphan_of_another_branch_of_the_executor_does_not_hold_a_hung_command(self):
        # Its parent was the MCP server's child: read under the executor, but never under this command.
        called = NOW - 40 * 60
        self.write(call("toolu_m", "pytest", called), wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash"),
                                            hw.Proc(800, MCP, called + 50, 0.0, "node"),
                                            hw.Proc(801, 800, called + 50, 100.0, "node")])
        watch = self.watch(table)

        def spend(table, minute):
            table.procs.pop(800, None)
            table.spend(801, 45.0)

        watch.step(NOW - 30)
        self.steps(watch, table, NOW, 11, spend)
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_another_executors_busy_orphan_does_not_hold_a_hung_command(self):
        # Its parent was never read in this command's tree, so nothing ties its CPU to this command.
        called = NOW - 40 * 60
        self.write(call("toolu_o", "pytest", called), wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash"),
                                            hw.Proc(700, 998, called + 60, 100.0, "dotnet")])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 11, lambda table, minute: table.spend(700, 45.0))
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_a_command_nothing_could_be_ended_in_is_judged_again(self):
        called = NOW - 40 * 60
        self.write(call("toolu_n", "pytest", called), wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash")])
        watch = self.watch(table)
        with mock.patch.object(hw, "end_tree", lambda tree, read=None: []):
            self.steps(watch, table, NOW, 12 + hw.SILENT_AFTER // 60)
        self.assertEqual([], watch.hangs)
        self.assertIsNone(watch.ended)
        self.assertFalse(self.notice.exists())
        watch.step(NOW + 30 * 60)
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_a_parallel_calls_shell_is_that_calls(self):
        # Two calls in one message start two shells seconds apart; the other one's is not this command's.
        called = NOW - 40 * 60
        self.write(call("toolu_p1", "pytest", called), call("toolu_p2", "sleep 5", called + 4, background=True),
                   wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash"),
                                            hw.Proc(SHELL + 1, EXECUTOR, called + 5, 0.0, "bash")])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 11)
        self.assertEqual({SHELL}, {proc.pid for proc in table.ended})

    def test_a_session_still_writing_is_not_hung(self):
        called = NOW - 60 * 60
        self.write(call("toolu_q", "pytest", called), wrote=NOW - 60)
        table = Table(session(NOW - 3600 * 3) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash")])
        watch = self.watch(table)
        for minute in range(15):
            os.utime(self.transcript, (NOW + minute * 60, NOW + minute * 60))
            watch.step(NOW + minute * 60)
        self.assertEqual([], table.ended)

    def test_an_answered_command_is_not_pending(self):
        called = NOW - 60 * 60
        self.write(call("toolu_a", "pytest", called), answer("toolu_a", called + 5), wrote=called + 5)
        self.assertEqual([], hw.pending_commands(self.transcript))

    def test_the_executor_told_is_recorded_as_told(self):
        called = NOW - 40 * 60
        self.write(call("toolu_t", "pytest", called), wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash")])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 11)
        self.assertEqual(1, len(watch.hangs))
        os.replace(self.notice, f"{self.notice}{hw.TOLD}")
        os.utime(self.transcript, (NOW + 20 * 60, NOW + 20 * 60))
        watch.step(NOW + 20 * 60)
        self.assertEqual("the executor was told and went on", watch.report()[0]["followed"])
        self.assertIsNone(watch.ended)

    def test_an_executor_silent_after_its_command_was_ended_is_ended(self):
        called = NOW - 40 * 60
        self.write(call("toolu_s", "pytest", called), wrote=called)
        table = Table(session(NOW - 3600) + [hw.Proc(SHELL, EXECUTOR, called + 1, 0.0, "bash")])
        watch = self.watch(table)
        self.steps(watch, table, NOW, 11 + hw.SILENT_AFTER // 60 + 1)
        self.assertIn(EXECUTOR, {proc.pid for proc in table.ended})
        self.assertIn("wrote nothing", watch.ended)

    def test_an_executor_whose_commands_hang_again_and_again_is_ended(self):
        # Each time it is told and goes on within the minute, and its next command hangs too.
        table = Table(session(NOW - 5 * 3600))
        watch = self.watch(table)
        current = NOW
        records = []
        for count in range(hw.EXECUTOR_HANGS):
            records.append(call(f"toolu_{count}", f"pytest -k case{count}", current))
            self.write(*records, wrote=current)
            table.procs[SHELL + count] = hw.Proc(SHELL + count, EXECUTOR, current + 1, 0.0, "bash")
            watch.step(current)
            self.steps(watch, table, current + 30 * 60, 11)
            current += 42 * 60
            records.append(answer(f"toolu_{count}", current))
        self.assertEqual(hw.EXECUTOR_HANGS, len(watch.hangs))
        self.assertIn(EXECUTOR, {proc.pid for proc in table.ended})
        self.assertIn("hung 3 times", watch.ended)


def final_turn(at):
    """How run 20261210-062754's A2 ended its turn: a thinking block, the final message, an attachment, the summary."""
    return [{"type": "assistant", "timestamp": stamp(at - 8),
             "message": {"role": "assistant", "stop_reason": "end_turn", "content": [{"type": "thinking"}]}},
            {"type": "assistant", "timestamp": stamp(at - 4),
             "message": {"role": "assistant", "stop_reason": "end_turn",
                         "content": [{"type": "text", "text": "Done"}]}},
            {"type": "attachment", "timestamp": stamp(at - 1)},
            {"type": "system", "subtype": "stop_hook_summary", "timestamp": stamp(at), "hookCount": 1,
             "preventedContinuation": False}]


def woken(at):
    """A background command's notification, which starts a turn after the summary."""
    return {"type": "user", "timestamp": stamp(at), "origin": {"kind": "task-notification"},
            "message": {"role": "user", "content": "<task-notification> <tool-use-id>toolu_ci</tool-use-id>"}}


class LingerTests(WatchCase):
    """A2 of run 20261210-062754 stayed alive ten idle minutes past its final turn, holding its pair."""

    def test_an_executor_alive_past_its_final_turn_and_its_result_is_ended_and_recorded(self):
        ended = NOW - hw.LINGER_GRACE - 1
        self.write(*final_turn(ended), wrote=ended)
        table = Table(session(NOW - 3600))
        watch = self.watch(table, done=lambda: True)
        watch.step(NOW)
        self.assertEqual({EXECUTOR, MCP}, {proc.pid for proc in table.ended})
        self.assertIn("after its final turn", watch.lingered)
        self.assertIsNone(watch.ended, "a linger is no crash")
        self.assertEqual([], watch.hangs)

    def test_an_executor_inside_the_grace_is_left_alone(self):
        ended = NOW - hw.LINGER_GRACE + 10
        self.write(*final_turn(ended), wrote=ended)
        table = Table(session(NOW - 3600))
        watch = self.watch(table, done=lambda: True)
        watch.step(NOW)
        self.assertEqual([], table.ended)
        self.assertIsNone(watch.lingered)

    def test_a_turn_that_ended_on_a_background_wait_with_no_result_is_left_alone(self):
        # A dispatched executor may end a turn while its CI wait runs in the background, and is woken when it exits.
        ended = NOW - 20 * 60
        self.write(call("toolu_ci", "gh pr checks 1 --watch", ended - 30, background=True),
                   answer("toolu_ci", ended - 29), *final_turn(ended), wrote=ended)
        table = Table(session(NOW - 3600))
        watch = self.watch(table, done=lambda: False)
        watch.step(NOW)
        self.assertEqual([], table.ended)
        self.assertIsNone(watch.lingered)

    def test_a_watch_given_no_result_check_never_ends_a_linger(self):
        ended = NOW - 20 * 60
        self.write(*final_turn(ended), wrote=ended)
        table = Table(session(NOW - 3600))
        watch = self.watch(table)
        watch.step(NOW)
        self.assertEqual([], table.ended)

    def test_a_session_woken_after_its_summary_has_not_ended_its_turn(self):
        ended = NOW - 20 * 60
        self.write(*final_turn(ended), woken(ended + 5), wrote=ended + 5)
        self.assertFalse(hw.turn_ended(self.transcript))
        table = Table(session(NOW - 3600))
        watch = self.watch(table, done=lambda: True)
        watch.step(NOW)
        self.assertEqual([], table.ended)

    def test_a_summary_after_a_tool_call_is_no_final_turn(self):
        self.write(call("toolu_x", "ls", NOW - 9), {"type": "system", "subtype": "stop_hook_summary",
                                                     "timestamp": stamp(NOW - 8)}, wrote=NOW - 8)
        self.assertFalse(hw.turn_ended(self.transcript))

    def test_a_final_message_with_no_summary_yet_is_no_ended_turn(self):
        self.write(*final_turn(NOW)[:2], wrote=NOW)
        self.assertFalse(hw.turn_ended(self.transcript))

    def test_the_turn_a2_ended_reads_as_ended(self):
        self.write(*final_turn(NOW), wrote=NOW)
        self.assertTrue(hw.turn_ended(self.transcript))

    def test_an_unreadable_transcript_is_no_ended_turn(self):
        self.assertFalse(hw.turn_ended(self.tmp / "missing.jsonl"))
        self.transcript.write_text('not json\n["a list"]\n{"type": "system", "subtype": "stop_hook_summary"}\n',
                                   encoding="utf-8")
        self.assertFalse(hw.turn_ended(self.transcript))


class TreeTests(unittest.TestCase):
    def test_a_reused_parent_pid_adopts_no_child(self):
        # A process whose recorded parent pid now names a later process is not that process's child.
        procs = {1: hw.Proc(1, 0, 100.0, 0), 2: hw.Proc(2, 1, 50.0, 0), 3: hw.Proc(3, 1, 150.0, 0)}
        self.assertEqual({1, 3}, set(hw.descendants(procs, 1)))

    def test_the_command_tree_leaves_out_the_executor_and_its_servers(self):
        called = 1000.0
        procs = {p.pid: p for p in [hw.Proc(EXECUTOR, 1, 10.0, 0), hw.Proc(MCP, EXECUTOR, 12.0, 0),
                                    hw.Proc(SHELL, EXECUTOR, called + 1, 0, "bash.exe"),
                                    hw.Proc(TESTS, SHELL, called + 3, 0),
                                    hw.Proc(OTHER, MCP, called + 2, 0, "sh")]}
        tree = hw.command_tree(procs, EXECUTOR, hw.Pending("t", "Bash", "x", called))
        self.assertEqual({SHELL, TESTS}, set(tree))

    def test_behind_the_windows_shim_the_commands_are_claudes_children(self):
        # `claude.cmd` runs cmd.exe, which starts node: the shells are node's, and the shim is passed through.
        called, node = 1000.0, 102
        procs = {p.pid: p for p in [hw.Proc(EXECUTOR, 1, 10.0, 0, "cmd.exe"),
                                    hw.Proc(node, EXECUTOR, 10.5, 0, "node.exe"),
                                    hw.Proc(MCP, node, 12.0, 0, "python.exe"),
                                    hw.Proc(SHELL, node, called + 1, 0, "C:\\Program Files\\Git\\usr\\bin\\bash.exe")]}
        self.assertEqual({SHELL}, set(hw.command_tree(procs, EXECUTOR, hw.Pending("t", "Bash", "x", called))))

    def test_the_clock_reads_ps_formats(self):
        self.assertEqual(65.0, hw._clock("01:05"))
        self.assertEqual(3 * 86400 + 3600 + 61, hw._clock("3-01:01:01"))
        self.assertAlmostEqual(1.5, hw._clock("0:01.50"))


class Signals:
    """A Linux or macOS process table `os.kill` acts on: a stopped process starts nothing, and a killed one's children
    go to init."""

    STOP, KILL = 19, 9

    def __init__(self, procs):
        self.procs = {proc.pid: proc for proc in procs}
        self.stopped, self.killed = set(), []

    def read(self):
        return dict(self.procs)

    def kill(self, pid, number):
        if pid not in self.procs:
            raise ProcessLookupError(pid)
        if number == self.STOP:
            self.stopped.add(pid)
        elif number == self.KILL:
            del self.procs[pid]
            self.killed.append(pid)
            for child in list(self.procs.values()):
                if child.ppid == pid:
                    self.procs[child.pid] = replace(child, ppid=1)


class PosixEndTests(unittest.TestCase):
    def end(self, table, tree):
        with mock.patch.object(hw.os, "name", "posix"), mock.patch.object(hw.os, "kill", table.kill), \
                mock.patch.object(hw.signal, "SIGSTOP", Signals.STOP, create=True), \
                mock.patch.object(hw.signal, "SIGKILL", Signals.KILL, create=True):
            return hw.end_tree(tree, table.read)

    def test_a_child_started_after_the_snapshot_is_ended_too(self):
        # The test run started its host after the tree was read: killed first, its parent would hand it to init.
        shell, tests, host = hw.Proc(SHELL, EXECUTOR, 10.0, 0), hw.Proc(TESTS, SHELL, 11.0, 0), hw.Proc(500, TESTS, 20.0, 0)
        table = Signals([hw.Proc(EXECUTOR, 1, 1.0, 0), shell, tests, host])
        ended = self.end(table, {SHELL: shell, TESTS: tests})
        self.assertEqual({SHELL, TESTS, 500}, {proc.pid for proc in ended})
        self.assertEqual({SHELL, TESTS, 500}, table.stopped)
        self.assertEqual({EXECUTOR}, set(table.procs))

    def test_the_sweep_takes_no_process_it_did_not_stop_the_parent_of(self):
        # One started before its recorded parent holds a reused pid, and one under init is nobody's here.
        shell = hw.Proc(SHELL, EXECUTOR, 10.0, 0)
        older, stranger = hw.Proc(501, SHELL, 2.0, 0), hw.Proc(502, 1, 20.0, 0)
        table = Signals([hw.Proc(EXECUTOR, 1, 1.0, 0), shell, older, stranger])
        self.assertEqual([shell], self.end(table, {SHELL: shell}))
        self.assertEqual({EXECUTOR, 501, 502}, set(table.procs))

    def test_a_pid_now_another_process_is_neither_stopped_nor_ended(self):
        shell = hw.Proc(SHELL, EXECUTOR, 10.0, 0)
        table = Signals([hw.Proc(EXECUTOR, 1, 1.0, 0), replace(shell, started=500.0)])
        self.assertEqual([], self.end(table, {SHELL: shell}))
        self.assertEqual(set(), table.stopped)


class RealProcessTests(unittest.TestCase):
    """The platform's own process table and termination, on processes this test starts."""

    def spawn(self):
        # A parent that starts a child and both sleep, as a shell runs a command.
        code = ("import subprocess, sys, time; "
                "subprocess.Popen([sys.executable, '-P', '-c', 'import time; time.sleep(120)']); time.sleep(120)")
        child = subprocess.Popen([sys.executable, "-P", "-c", code])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        deadline = time.time() + 30
        while time.time() < deadline:
            tree = hw.descendants(hw.processes(), child.pid)
            if len(tree) >= 2:
                return child, tree
            time.sleep(0.2)
        self.fail("the child's own child never appeared")

    def test_a_tree_is_ended_whole(self):
        child, tree = self.spawn()
        ended = hw.end_tree(tree)
        self.assertEqual(set(tree), {proc.pid for proc in ended})
        child.wait(timeout=30)
        deadline = time.time() + 10
        while time.time() < deadline and set(tree) & set(hw.processes()):
            time.sleep(0.2)
        live = hw.processes()
        self.assertFalse([pid for pid, proc in tree.items()
                          if pid in live and abs(live[pid].started - proc.started) <= hw.START_TOLERANCE])

    def test_a_pid_that_now_belongs_to_another_process_is_not_ended(self):
        # Recorded with another start time, the pid is another process's by now, and it is left running.
        child, tree = self.spawn()
        moved = {pid: hw.Proc(pid, proc.ppid, proc.started - 3600, proc.cpu, proc.name) for pid, proc in tree.items()}
        self.assertEqual([], hw.end_tree(moved))
        self.assertIsNone(child.poll())


@unittest.skipUnless(shutil.which("sh"), "no sh to run a command under")
class RealCommandTests(unittest.TestCase):
    """A shell under a process standing for the executor, judged by the platform's own table and accounting."""

    # Waits for a line, as Claude Code waits on the model, then runs its arguments as a command and says it is done.
    EXECUTOR = "import subprocess, sys; input(); subprocess.run(sys.argv[1:]); print('done', flush=True); input()"
    BURN = "import sys, time\nwhile time.process_time() < float(sys.argv[1]): pass"
    # The launcher puts its Python in a job of its own, as each `py -3.12` a runbook spells does.
    PYTHON = ["py", "-3.12"] if os.name == "nt" and shutil.which("py") else [sys.executable]

    def executor(self, script, *args):
        child = subprocess.Popen([sys.executable, "-P", "-c", self.EXECUTOR, shutil.which("sh"), "-c", script, "sh",
                                  *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(child.wait)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.stdin.close)
        self.addCleanup(lambda: hw.end_tree(hw.descendants(hw.processes(), child.pid)))
        return child

    def go(self, child):
        child.stdin.write(b"go\n")
        child.stdin.flush()

    def judged(self, script, *args):
        """The hangs the watch records over a shortened span while `script` runs under sh, and its samples' times
        and totals."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        transcript = tmp / "session.jsonl"
        child = self.executor(script, *args)
        watch = hw.Watch(child.pid, lambda: str(transcript), tmp / "notice")
        transcript.write_text(json.dumps(call("toolu_real", "x", time.time())) + "\n", encoding="utf-8")
        self.go(child)
        # TOTAL_SHARE is lowered for a runner whose other suites leave the command little of a core.
        with mock.patch.multiple(hw, JUDGE=2.0, IDLE_SPAN=6.0, HANG_AFTER=0, QUIET=0, TOTAL_SHARE=0.05):
            deadline = time.time() + 60
            while time.time() < deadline and not watch.hangs and len(watch.samples.get("toolu_real", ())) < 5:
                watch.step(time.time())
                time.sleep(0.5)
        self.assertIn("toolu_real", watch.samples, "the command's shell was never found, so nothing was judged")
        return watch.hangs, [(round(at), total and total[0]) for at, _, total in watch.samples["toolu_real"]]

    def test_a_command_whose_children_each_work_a_moment_is_not_hung(self):
        loop = ("import subprocess, sys, time\nend = time.time() + 90\n"
                "while time.time() < end: subprocess.run([sys.executable, '-P', '-c', sys.argv[1], '0.15'])")
        hangs, totals = self.judged('"$@"; :', *self.PYTHON, "-c", loop, self.BURN)
        self.assertEqual([], hangs, totals)

    def test_a_command_that_waits_for_what_never_comes_is_hung(self):
        # The shell itself waits: a `sleep` it started would be an msys orphan on Windows, which nothing here ends.
        hangs, totals = self.judged("read never")
        self.assertEqual(1, len(hangs), totals)

    def test_what_an_exited_child_used_stays_in_the_total(self):
        child = self.executor('"$@"; :', *self.PYTHON, "-c", self.BURN, "1")
        account = hw.Account(child.pid)

        def total():
            procs = hw.processes()
            return account.spent(procs, hw.descendants(procs, child.pid))[0]

        before = total()
        self.go(child)
        self.assertEqual(b"done", child.stdout.readline().strip())
        self.assertGreater(total() - before, 0.9)

    @unittest.skipUnless(os.name == "nt", "only Windows accounts by a job object")
    def test_a_job_with_no_executor_in_it_gives_no_total(self):
        self.assertIsNone(hw.Job(0).spent({}, {}))


class WiringTests(unittest.TestCase):
    def test_the_hook_is_wired_for_failed_commands_and_nothing_else(self):
        settings = Path(__file__).resolve().parents[2] / ".harness" / "settings.base.json"
        hooks = json.loads(settings.read_text(encoding="utf-8"))["hooks"]
        wired = [(event, entry.get("matcher"), hook["command"]) for event, entries in hooks.items()
                 for entry in entries for hook in entry["hooks"] if "hang-notice.sh" in hook["command"]]
        self.assertEqual([("PostToolUseFailure", "Bash|PowerShell",
                           'sh "${CLAUDE_PROJECT_DIR}/.claude/hooks/hang-notice.sh"')], wired)


@unittest.skipUnless(shutil.which("sh"), "no sh to run the hook under")
class HookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.notice = self.tmp / "G1.hang-notice"

    def fire(self, event, notice=True):
        env = {**os.environ, hw.NOTICE_ENV: str(self.notice)} if notice else {
            k: v for k, v in os.environ.items() if k != hw.NOTICE_ENV}
        done = subprocess.run(["sh", str(HOOK)], input=json.dumps(event), capture_output=True, text=True,
                              encoding="utf-8", env=env,
                              timeout=60)
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout

    def failure(self, key):
        return {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "tool_use_id": key,
                "error": "Exit code 1"}

    def test_the_ended_commands_result_carries_the_notice_once(self):
        hw.write_notice(self.notice, hw.Pending("toolu_x1", "Bash", "dotnet test", 0), 2400)
        out = json.loads(self.fire(self.failure("toolu_x1")))
        context = out["hookSpecificOutput"]["additionalContext"]
        self.assertEqual("PostToolUseFailure", out["hookSpecificOutput"]["hookEventName"])
        self.assertEqual(hw.notice_text(hw.Pending("toolu_x1", "Bash", "dotnet test", 0), 2400), context)
        self.assertFalse(self.notice.exists())
        self.assertTrue(hw._told(self.notice, "toolu_x1"))
        self.assertEqual("", self.fire(self.failure("toolu_x1")))

    def test_another_commands_failure_leaves_the_notice_waiting(self):
        hw.write_notice(self.notice, hw.Pending("toolu_x1", "Bash", "dotnet test", 0), 2400)
        self.assertEqual("", self.fire(self.failure("toolu_other")))
        self.assertTrue(self.notice.exists())

    def test_a_session_with_no_notice_file_named_hears_nothing(self):
        hw.write_notice(self.notice, hw.Pending("toolu_x1", "Bash", "dotnet test", 0), 2400)
        self.assertEqual("", self.fire(self.failure("toolu_x1"), notice=False))
        self.assertTrue(self.notice.exists())


if __name__ == "__main__":
    unittest.main()
