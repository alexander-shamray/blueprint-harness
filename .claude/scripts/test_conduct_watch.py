"""`conduct_watch.py`: one message per stop of a conduct run, silence otherwise, and the task its installer makes.

The sender and the process table are stand-ins but in `TheProcessTable`, which reads this process. No case registers
a scheduled task: the installer runs with `-DryRun`.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import conduct_watch as cw

RUN = "20261208-150000"
INSTALLER = Path(__file__).resolve().with_name("conduct-watch-install.ps1")
MESSAGE = (f"conduct {RUN} stopped. Resume: open Claude in blueprint-harness with the Telegram channel "
           "and run /conduct")


class InRoot(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory(prefix="conduct-watch-")
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)
        self.run_dir = self.root / "artifacts" / "conduct" / RUN
        self.table = {}
        self.sent = []
        patch = mock.patch.object(cw, "created", self.table.get)
        patch.start()
        self.addCleanup(patch.stop)

    def open_run(self, lock=(10, 1000.0), **children):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir.parent / "open").write_text(f"{RUN}\n", encoding="utf-8")
        if lock:
            self.put("lock.json", {"pid": lock[0], "started": lock[1]})
        self.put(
            "children.json",
            {step: {"pid": pid, "started": started, "repo": "blueprint-admin"}
             for step, (pid, started) in children.items()})

    def put(self, name, value):
        (self.run_dir / name).write_text(json.dumps(value), encoding="utf-8")

    def check(self, send=None, now=None):
        return cw.check(self.root, send or self.sent.append, time.time() + 3600 if now is None else now)


class TheWatch(InRoot):
    def test_watch_silent_without_open_run(self):
        self.assertEqual("no open run", self.check())
        self.run_dir.mkdir(parents=True)
        self.put("lock.json", {"pid": 10, "started": 1000.0})
        self.assertEqual("no open run", self.check())
        self.assertEqual([], self.sent)

    def test_watch_silent_while_lock_holder_or_child_lives(self):
        self.open_run(s1=(20, 2000.0), s2=(21, 2100.0))
        for pid, started in ((10, 1000.0), (20, 2000.0), (21, 2100.0)):
            with self.subTest(pid=pid):
                self.table.clear()
                self.table[pid] = started
                self.assertEqual(f"{RUN} is running", self.check())
        self.assertEqual([], self.sent)
        self.assertFalse((self.run_dir / "watch.json").exists())

    def test_watch_alerts_once_per_stop(self):
        self.open_run(s1=(20, 2000.0))
        self.assertEqual(f"{RUN} stopped, message sent", self.check())
        self.assertEqual(
            {"alerted_for": "1000.0"},
            json.loads((self.run_dir / "watch.json").read_text(encoding="utf-8")))
        self.assertEqual(f"{RUN} stopped, message sent before", self.check())
        self.assertEqual([MESSAGE], self.sent)
        self.open_run(lock=(30, 3000.0))
        self.table[30] = 3000.0
        self.check()
        self.assertEqual([MESSAGE], self.sent)
        self.table.clear()
        self.check()
        self.check()
        self.assertEqual([MESSAGE, MESSAGE], self.sent)

    def test_alive_needs_pid_and_start_time(self):
        self.table[10] = 1000.0
        self.assertTrue(cw.alive(10, 1000.0))
        self.assertTrue(cw.alive(10, 1002.0))
        self.assertFalse(cw.alive(10, 1002.5))
        self.assertFalse(cw.alive(10, 997.5))
        self.assertFalse(cw.alive(11, 1000.0))
        for started in (None, "1000.0"):
            self.assertFalse(cw.alive(10, started))

    def test_a_message_that_was_not_sent_is_tried_again(self):
        self.open_run()
        refuse = mock.Mock(side_effect=cw.NotSent("no network"))
        self.assertEqual(f"{RUN} stopped, message not sent: no network", self.check(send=refuse))
        self.assertFalse((self.run_dir / "watch.json").exists())
        self.check()
        self.assertEqual([MESSAGE], self.sent)

    def test_a_run_being_opened_is_given_a_minute_to_take_its_lock(self):
        self.open_run(lock=None)
        opened = (self.run_dir.parent / "open").stat().st_mtime
        self.assertEqual(f"{RUN} is being opened", self.check(now=opened + 30))
        self.assertEqual([], self.sent)
        self.check(now=opened + 90)
        self.check(now=opened + 690)
        self.assertEqual([MESSAGE], self.sent)

    def test_a_file_out_of_shape_hides_no_stop(self):
        for text in ("", "[]", "{", '{"s1": null}', '{"s1": {"pid": "20"}}'):
            with self.subTest(text=text):
                self.sent.clear()
                self.open_run()
                for name in ("lock.json", "children.json", "watch.json"):
                    (self.run_dir / name).write_text(text, encoding="utf-8")
                self.check()
                self.assertEqual([MESSAGE], self.sent)

    def test_an_open_file_that_names_no_run_is_refused(self):
        self.open_run()
        for name in ("", "..", "../x", "20261208-160000"):
            with self.subTest(name=name):
                (self.run_dir.parent / "open").write_text(name, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(2, cw.main(["--root", str(self.root)]))
                self.assertEqual(("", 1), (out.getvalue(), err.getvalue().count("\n")))


class TheMessage(InRoot):
    TOKEN = "123:abc-DEF_4"

    def setUp(self):
        super().setUp()
        self.channel = self.root / "telegram"
        self.channel.mkdir()
        for patch in (mock.patch.object(cw, "CHANNEL", self.channel), mock.patch.object(cw.time, "time", lambda: 9e9)):
            patch.start()
            self.addCleanup(patch.stop)

    def configure(self, env=f"TELEGRAM_BOT_TOKEN={TOKEN}\n", access='{"allowFrom": ["42", "43"]}'):
        (self.channel / ".env").write_text(env, encoding="utf-8")
        (self.channel / "access.json").write_text(access, encoding="utf-8")

    def main(self, urlopen):
        self.open_run()
        out = io.StringIO()
        with mock.patch.object(cw.urllib.request, "urlopen", urlopen), contextlib.redirect_stdout(out):
            self.assertEqual(0, cw.main(["--root", str(self.root)]))
        self.assertEqual(1, out.getvalue().count("\n"))
        self.assertNotIn(self.TOKEN, out.getvalue())
        return out.getvalue()

    def test_watch_exits_zero_when_token_missing(self):
        urlopen = mock.Mock()
        self.assertIn("message not sent", self.main(urlopen))
        for env, access in (
            ("OTHER=1\n", '{"allowFrom": ["42"]}'),
            ("TELEGRAM_BOT_TOKEN=\n", '{"allowFrom": ["42"]}'),
            ("TELEGRAM_BOT_TOKEN=12 3:a\n", '{"allowFrom": ["42"]}'),
            (f"TELEGRAM_BOT_TOKEN={self.TOKEN}\n", '{"allowFrom": []}'),
            (f"TELEGRAM_BOT_TOKEN={self.TOKEN}\n", "{")
        ):
            with self.subTest(env=env, access=access):
                self.configure(env, access)
                self.assertIn("message not sent", self.main(urlopen))
        urlopen.assert_not_called()
        self.assertFalse((self.run_dir / "watch.json").exists())

    def test_the_message_goes_to_the_first_allowed_chat_as_plain_text(self):
        self.configure()
        urlopen = mock.MagicMock()
        self.assertIn("message sent", self.main(urlopen))
        request = urlopen.call_args.args[0]
        self.assertEqual(f"https://api.telegram.org/bot{self.TOKEN}/sendMessage", request.full_url)
        self.assertEqual({"chat_id": "42", "text": MESSAGE}, json.loads(request.data))
        self.assertIsNotNone(urlopen.call_args.kwargs.get("timeout"))

    def test_a_refused_request_is_one_line_and_the_next_pass_sends(self):
        self.configure()
        for error in (
            cw.urllib.error.HTTPError(f"https://x/bot{self.TOKEN}/", 401, "Unauthorized", {}, None),
            cw.urllib.error.URLError("no route"),
            TimeoutError("timed out"),
            cw.http.client.BadStatusLine("x")
        ):
            with self.subTest(error=type(error).__name__):
                self.assertIn("message not sent", self.main(mock.Mock(side_effect=error)))
        self.assertIn("message sent", self.main(mock.MagicMock()))


@unittest.skipUnless(os.name == "nt", "the watchdog and its task are Windows'")
class TheProcessTable(unittest.TestCase):
    def test_this_process_is_alive_at_its_own_start_time_alone(self):
        started = cw.created(os.getpid())
        self.assertLess(abs(time.time() - started), 24 * 3600)
        self.assertTrue(cw.alive(os.getpid(), started))
        self.assertFalse(cw.alive(os.getpid(), started - 10))

    def test_a_finished_child_is_dead_while_its_handle_is_held(self):
        child = subprocess.Popen(["cmd", "/c", "exit"], stdin=subprocess.DEVNULL)
        started = cw.created(child.pid) or time.time()
        child.wait()
        self.assertFalse(cw.alive(child.pid, started))


@unittest.skipUnless(os.name == "nt", "the watchdog and its task are Windows'")
class TheInstaller(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory(prefix="conduct watch-")
        self.addCleanup(held.cleanup)
        self.root = Path(held.name).resolve()
        (self.root / ".claude" / "scripts").mkdir(parents=True)
        self.script = shutil.copy(INSTALLER, self.root / ".claude" / "scripts")

    def run_installer(self):
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.script), "-DryRun"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120)

    def test_the_task_runs_the_watchdog_on_the_main_checkout_every_ten_minutes(self):
        (self.root / ".git").mkdir()
        done = self.run_installer()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(
            [
                "task: BlueprintConductWatch",
                f'run: pyw.exe -3.14 "{self.root}\\.claude\\scripts\\conduct_watch.py" --root "{self.root}"',
                "every: PT10M"],
            done.stdout.splitlines())

    def test_a_worktree_is_refused_since_it_will_be_removed(self):
        (self.root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        done = self.run_installer()
        self.assertEqual(2, done.returncode, done.stdout)
        self.assertIn("main checkout", done.stderr)


if __name__ == "__main__":
    unittest.main()
