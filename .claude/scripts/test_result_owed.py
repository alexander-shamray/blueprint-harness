"""The result-owed.sh hook: a dispatched executor's turn is kept going while its result is owed and nothing wakes it.

The events are the ones `claude -p` 2.1.346 handed a Stop hook, its fields that nothing here reads left out.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import dispatch_run as dr
from review_helpers import SETTINGS, hook_command, setUpModule  # noqa: F401 - unittest calls setUpModule

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "result-owed.sh"
LIMIT = int(re.search(r"^LIMIT=(\d+)$", HOOK.read_text(encoding="utf-8"), re.MULTILINE).group(1))
SESSION = "6decdf73-a94c-4e08-a3d7-5bfb5bc17b20"
OWED = "artifacts/dispatch/20261212-083955/sync-1174.json"
SHELL_TASK = {
    "id": "bzkwitgjt",
    "type": "shell",
    "status": "running",
    "description": "Wait on CI",
    "command": "gh pr checks 1 --watch"}
CRON = {"id": "c1", "schedule": "*/5 * * * *", "recurring": False, "prompt": "go on"}


def stop(**fields):
    return {
        "session_id": SESSION,
        "cwd": "D:\\work",
        "hook_event_name": "Stop",
        "stop_hook_active": False,
        "last_assistant_message": "Pushed.\n\n⚠️ ACTION REQUIRED — run: nothing yet",
        "background_tasks": [],
        "session_crons": [],
        **fields}


class WiringTests(unittest.TestCase):
    def test_the_hook_is_wired_for_the_end_of_a_turn_and_nothing_else(self):
        hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        wired = [(event, entry.get("matcher"), hook["command"]) for event, entries in hooks.items()
                 for entry in entries for hook in entry["hooks"] if HOOK.name in hook["command"]]
        self.assertEqual([("Stop", None, hook_command(HOOK.name))], wired)


@unittest.skipUnless(shutil.which("sh"), "no sh to run the hook under")
class ResultOwed(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        self.result = self.tmp / "work tree" / OWED
        self.env = {
            **os.environ,
            "TMPDIR": str(self.scratch),
            dr.RESULT_ENV: self.result.as_posix(),
            dr.SESSION_ENV: SESSION}

    def fire(self, event=None, compact=True):
        text = event if isinstance(event, str) else json.dumps(
            stop() if event is None else event,
            ensure_ascii=False,
            separators=(",", ":") if compact else None,
            indent=None if compact else 1)
        done = subprocess.run(
            ["sh", str(HOOK)],
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={name: value for name, value in self.env.items() if value is not None},
            timeout=60)
        self.assertEqual((0, ""), (done.returncode, done.stderr))
        return json.loads(done.stdout) if done.stdout else None

    def test_a_turn_ended_with_no_result_and_nothing_running_is_held(self):
        for compact in (True, False):
            with self.subTest(compact=compact):
                said = self.fire(compact=compact)
                self.assertEqual({"decision", "reason"}, set(said))
                self.assertEqual("block", said["decision"])
                self.assertIn(f"{OWED} is not written", said["reason"])
                self.assertIn("Go on with the next step", said["reason"])
                self.assertIn("no status table and no apply line", said["reason"])
                # A run that merged and then ended on a report owes `merged`, with no reason for a human.
                self.assertIn(
                    "the table of endings in /ship says for how this run ended, a merge included",
                    said["reason"])
                self.assertNotIn("human", said["reason"])

    def test_a_written_result_lets_the_turn_end(self):
        self.result.parent.mkdir(parents=True)
        self.result.write_text("{}", encoding="utf-8")
        self.assertIsNone(self.fire())

    def written(self, *decisions, **fields):
        """What the hook says of a turn ended on a result holding `decisions`, in both layouts `Write` gives one."""
        self.result.parent.mkdir(parents=True, exist_ok=True)
        data = {"group": "M12", "title": "docs: say #5 part landed", "decisions": list(decisions), **fields}
        said = []
        for indent in (None, 2):
            self.result.write_text(json.dumps(data, ensure_ascii=False, indent=indent), encoding="utf-8")
            said.append(self.fire())
        self.assertEqual(said[0], said[1])
        return said[0]

    def test_a_part_whose_line_the_dispatcher_cannot_read_is_held_to_its_form(self):
        # M12 of backend's run 20261227-160903 wrote the first, and its issue was put to the owner twice.
        for line in (
            "#3150 part landed: the Python under tools/ takes the list shape; left, by the gate's --tree count: src/",
            "#7 part landed: the reader",
            "#7 part landed: ; left: the writer",
            "#7 part landed: the reader; left: ",
            "#7 part landed, the reader; left: the writer",
            'as "asked", #7 part landed: the reader; left: the writer'
        ):
            with self.subTest(line=line):
                self.assertEqual({}, dr._parts([line]))
                said = self.written("kept [the] name", line, "more")
                self.assertEqual("block", said["decision"])
                self.assertIn("#<n> part landed: <what landed>; left: <what is left>", said["reason"])
                self.assertIn(OWED, said["reason"])

    def test_a_part_the_dispatcher_reads_lets_the_turn_end(self):
        for line in (
            "#7 part landed: the reader; left: the writer",
            "#7 part landed: the reader;\n left:\tthe writer, after #9",
            'as said \\ "#7": nothing',
            '#7 part landed: "a" [b] C:\\new; left: "c"',
            "#7 part landed: a; left, by count: b; left: c"
        ):
            with self.subTest(line=line):
                self.assertEqual("part landed" in line, bool(dr._parts([line])))
                self.assertIsNone(self.written("kept [the] name", line, filed=[], reason="#8 part landed"))
        self.assertIsNone(self.written())

    def test_a_part_out_of_form_holds_no_session_for_good(self):
        self.written("#7 part landed: the reader")
        for _ in range(LIMIT - 2):
            self.assertIsNotNone(self.fire())
        self.assertIsNone(self.fire())

    def test_a_session_that_will_be_woken_may_end_its_turn(self):
        self.assertIsNone(self.fire(stop(background_tasks=[SHELL_TASK])))
        self.assertIsNone(self.fire(stop(session_crons=[CRON])))

    def test_a_message_quoting_the_fields_is_not_read_as_them(self):
        # The final message is the executor's own text; a quote in it reaches the hook escaped.
        quoted = json.dumps(stop(), separators=(",", ":"))
        self.assertIsNone(self.fire(stop(last_assistant_message=quoted, background_tasks=[SHELL_TASK])))
        self.assertIsNone(self.fire(stop(last_assistant_message=quoted, session_id="another")))
        self.assertIsNotNone(self.fire(stop(last_assistant_message=json.dumps({"background_tasks": [SHELL_TASK]}))))

    def test_a_session_that_is_no_executor_ends_its_turn(self):
        for name in (dr.RESULT_ENV, dr.SESSION_ENV):
            with self.subTest(unset=name), mock.patch.dict(self.env, {name: None, dr.DISPATCHED: "1"}):
                self.assertIsNone(self.fire())

    def test_a_claude_the_executor_started_ends_its_turn(self):
        self.assertIsNone(self.fire(stop(session_id="0" * 8)))

    def test_the_limit_is_reached_and_the_turn_ends(self):
        # A tool call between two holds starts Claude Code's own count of them again, so only this one ends them.
        for held in range(LIMIT):
            self.assertIsNotNone(self.fire(), f"hold {held + 1}")
        self.assertIsNone(self.fire())
        self.assertIsNone(self.fire(), "the limit is the session's, not one run of holds'")

    def test_an_input_that_cannot_be_read_lets_the_turn_end(self):
        without = {name: {k: v for k, v in stop().items() if k != name}
                   for name in ("session_id", "background_tasks", "session_crons")}
        for name, event in {"empty": "", "not json": "Stop", **without}.items():
            with self.subTest(event=name):
                self.assertIsNone(self.fire(event))

    def test_a_count_that_cannot_be_kept_holds_nothing(self):
        for where in (None, "", str(self.tmp / "gone")):
            with self.subTest(tmpdir=where), mock.patch.dict(self.env, {"TMPDIR": where}):
                self.assertIsNone(self.fire())
        (self.scratch / "result-owed.count").mkdir()
        self.assertIsNone(self.fire())

    def test_a_result_path_that_would_need_escaping_holds_nothing(self):
        for name in ('S1".json', "S1\\x.json"):
            with self.subTest(name=name), mock.patch.dict(
                self.env,
                {dr.RESULT_ENV: f"{self.result.parent.as_posix()}/{name}"}
            ):
                self.assertIsNone(self.fire())


if __name__ == "__main__":
    unittest.main()
