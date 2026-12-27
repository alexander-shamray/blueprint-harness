"""What `.claude/hooks/index-mcp-root.py` refuses before a code-index MCP call.
It fails open and lets most calls through, so its exit status proves nothing;
the cases run it as `settings.json` does, a process over stdin, and read what
it printed."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from review_helpers import hook_arguments, hook_command
from test_link_skips import skip_only_without_links

SCRIPTS = Path(__file__).resolve().parent
CLAUDE = SCRIPTS.parent
HOOK = CLAUDE / "hooks" / "index-mcp-root.py"
SETTINGS = CLAUDE / "settings.json"
CBX = CLAUDE / "skills" / "codebase-index" / "scripts" / "cbx"
SKILL = CLAUDE / "skills" / "codebase-index" / "SKILL.md"
GATE = CLAUDE / "skills" / "codebase-index" / "scripts" / "gate-index.py"
EVENT = "PreToolUse"
MATCHER = "mcp__codebase-index__.*"
WRAPPER = CLAUDE / "hooks" / "index-hook.sh"
COMMAND = hook_command("index-hook.sh", "PreToolUse", "index-mcp-root.py")


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(event: dict, project: Path | str | None, where: Path | None = None):
    environment = dict(os.environ, PYTHONIOENCODING="cp1252:surrogateescape")
    environment.pop("CLAUDE_PROJECT_DIR", None)
    if project is not None:
        environment["CLAUDE_PROJECT_DIR"] = str(project)
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(event).encode(),
        capture_output=True,
        timeout=30,
        check=False,
        env=environment,
        cwd=where)


def reason(done) -> str:
    """Why a run refused the call, or '' when it let it through."""
    assert done.returncode == 0, done.stderr
    if not done.stdout.strip():
        return ""
    output = json.loads(done.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == EVENT, output
    assert output["permissionDecision"] == "deny", output
    return output["permissionDecisionReason"]


def commands(text: str) -> list[str]:
    return re.findall(r"`(bash \.claude/skills/codebase-index/scripts/cbx [^`]*)`", text)


class Checkouts(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.main = Path(scratch.name) / "main"
        (self.main / ".git").mkdir(parents=True)
        self.tree = self.main / ".claude" / "worktrees" / "wt"
        (self.tree / "src").mkdir(parents=True)
        (self.tree / ".git").write_text("gitdir: ../../../.git/worktrees/wt\n", encoding="utf-8")

    def ask(self, tool, given=None, cwd=None, project="main"):
        event = {
            "hook_event_name": EVENT,
            "tool_name": "mcp__codebase-index__" + tool,
            "tool_input": {} if given is None else given,
            "cwd": str(cwd or self.tree / "src")}
        return reason(run(event, self.main if project == "main" else project))


class TheWiring(unittest.TestCase):
    def test_it_runs_before_the_index_tools_and_under_no_other_event(self):
        hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        running = [
            (event, entry.get("matcher")) for event, entries in hooks.items()
            for entry in entries
            for hook in entry.get("hooks", [])
            if hook.get("command") == COMMAND
        ]

        self.assertEqual([(EVENT, MATCHER)], running)

    def test_the_registered_command_survives_a_missing_file(self):
        """A file Python cannot open exits 2, which under this event would
        refuse every index call; the launcher leaves 0 and a line saying the
        check did not run."""
        argv = [shutil.which("bash"), str(WRAPPER), *hook_arguments(COMMAND, WRAPPER.name)]
        with tempfile.TemporaryDirectory() as scratch:
            done = subprocess.run(
                argv,
                input=b"{}",
                capture_output=True,
                timeout=30,
                check=False,
                env=dict(os.environ, CLAUDE_PROJECT_DIR=scratch))
            self.assertEqual(0, done.returncode, done.stderr)
            output = json.loads(done.stdout)["hookSpecificOutput"]
            self.assertEqual(EVENT, output["hookEventName"])
            self.assertNotIn("permissionDecision", output)
            self.assertIn("index-mcp-root.py did not run", output["additionalContext"])

    def test_the_matcher_reaches_every_tool_it_knows(self):
        hook = load("index_mcp_root", HOOK)

        for tool in hook.COMMANDS:
            with self.subTest(tool=tool):
                self.assertTrue(re.fullmatch(MATCHER, hook.MCP + tool))


class WhenItRefuses(Checkouts):
    def test_a_session_moved_into_a_worktree_is_sent_to_the_cli(self):
        text = self.ask("find_refs", {"symbol": "RefusedAsync"})

        self.assertIn(f"reads {self.main}", text)
        self.assertIn(f"not {self.tree}", text)
        self.assertIn("codebase-index skill", text)
        self.assertEqual(["bash .claude/skills/codebase-index/scripts/cbx refs RefusedAsync --json"], commands(text))

    def test_a_session_started_in_the_worktree_is_let_through(self):
        self.assertEqual("", self.ask("find_refs", {"symbol": "X"}, project=self.tree))

    def test_a_session_in_the_checkout_it_started_in_is_let_through(self):
        self.assertEqual("", self.ask("search_code", {"query": "x"}, cwd=self.main / ".claude"))

    def test_the_health_check_is_let_through_to_show_the_root(self):
        self.assertEqual("", self.ask("healthcheck"))

    def test_another_server_is_not_judged(self):
        event = {"tool_name": "mcp__other__find_refs", "tool_input": {}, "cwd": str(self.tree)}
        self.assertEqual("", reason(run(event, self.main)))

    def test_a_session_with_no_project_directory_is_let_through(self):
        self.assertEqual("", self.ask("find_refs", {"symbol": "X"}, project=None))

    def test_an_empty_project_directory_is_not_the_hooks_own(self):
        event = {"tool_name": "mcp__codebase-index__find_refs", "tool_input": {"symbol": "X"}, "cwd": str(self.tree)}
        self.assertEqual("", reason(run(event, "", where=self.main)))

    def test_a_directory_in_no_checkout_is_let_through(self):
        outside = self.main.parent / "loose"
        outside.mkdir()
        self.assertEqual("", self.ask("find_refs", {"symbol": "X"}, cwd=outside))


class WhenTheIndexIsNotOpenable(Checkouts):
    """The `cbx` route's gate refuses an index `index_openable` would not
    open; the MCP route asks the same question of the same function, per
    call, so a journal a checkout plants after the server started is caught
    too (`docs/harness-boundaries.md`, *Index refresh and worktree seeding*)."""

    SENTENCE = ("a link on its path, a rollback journal beside it, or a header that is not WAL mode. "
                "Remove what the branch tracked under .claude/cache/codebase-index/ and run it again.")

    def plant(self, root: Path, name: str, content: bytes = b"") -> Path:
        cache = root / ".claude" / "cache" / "codebase-index"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / name).write_bytes(content)
        return cache / name

    def test_a_journal_beside_the_served_index_refuses_every_tool(self):
        self.plant(self.main, "index.sqlite-journal")
        for tool in ("healthcheck", "find_refs", "search_code", "index_stats"):
            with self.subTest(tool=tool):
                text = self.ask(tool, {}, cwd=self.main)

                self.assertIn(f"refusing to open the index under {self.main}", text)
                self.assertIn(self.SENTENCE, text)

    def test_a_journal_in_the_working_checkout_refuses_the_call(self):
        self.plant(self.tree, "index.sqlite-journal")

        text = self.ask("find_refs", {"symbol": "X"})

        self.assertIn(f"index-mcp-root: refusing to open the index under {self.tree}", text)
        self.assertNotIn("where it now works", text)

    def test_a_header_not_in_wal_mode_refuses_the_call(self):
        self.plant(self.main, "index.sqlite", b"SQLite format 3\x00" + b"\x10\x00\x01\x01" + bytes(80))

        self.assertIn(self.SENTENCE, self.ask("healthcheck", {}, cwd=self.main))

    def test_a_wal_header_is_let_through(self):
        self.plant(self.main, "index.sqlite", b"SQLite format 3\x00" + b"\x10\x00\x02\x02" + bytes(80))

        self.assertEqual("", self.ask("healthcheck", {}, cwd=self.main))

    def test_a_link_at_the_index_refuses_the_call(self):
        target = self.plant(self.main.parent, "elsewhere.sqlite")
        cache = self.main / ".claude" / "cache" / "codebase-index"
        cache.mkdir(parents=True)
        try:
            os.symlink(target, cache / "index.sqlite")
        except (OSError, NotImplementedError) as refused:
            skip_only_without_links(refused, "symbolic link")

        self.assertIn(self.SENTENCE, self.ask("find_symbol", {"name": "X"}, cwd=self.main))

    def test_the_refusal_says_what_the_cli_gate_says(self):
        """Run the gate over the same planted journal, so the two routes'
        sentence cannot drift apart."""
        loose = self.main.parent / "loose"
        self.plant(loose, "index.sqlite-journal")
        done = subprocess.run(
            [sys.executable, str(GATE)],
            capture_output=True,
            timeout=30,
            check=False,
            cwd=loose,
            encoding="utf-8",
            errors="replace")

        self.assertEqual(3, done.returncode, done.stderr)
        self.assertIn(self.SENTENCE, done.stderr)


class WhatItNames(Checkouts):
    CASES = (
        ("search_code", {"query": "outbox relay", "session": "r1"}, "cbx search 'outbox relay' --session r1 --json"),
        ("search_code", {"query": "relay", "limit": 3}, "cbx search relay --limit 3 --json"),
        (
            "search_code",
            {
                "query": "relay",
                "limit": 3,
                "offset": 6,
                "token_budget": 900,
                "mode": "fts",
                "raw": True,
                "session": "r1"},
            "cbx search relay --limit 3 --offset 6 --token-budget 900 --mode fts --raw --session r1 --json"),
        ("search_code", {"query": "relay", "raw": False}, "cbx search relay --json"),
        ("explain_code", {"query": "saga"}, "cbx explain saga --json"),
        (
            "explain_code",
            {"query": "saga", "token_budget": 3000, "raw": True},
            "cbx explain saga --token-budget 3000 --raw --json"),
        ("find_symbol", {"name": "Order"}, "cbx symbol Order --json"),
        ("find_refs", {"symbol": "Order", "kind": "callers"}, "cbx refs Order --kind callers --json"),
        ("impact_of", {"target": "Order"}, "cbx impact Order --json"),
        ("impact_of_diff", {}, "cbx diff-impact --json"),
        ("path_between", {"source": "A", "target": "B"}, "cbx path A B --json"),
        ("describe_symbol", {"symbol": "Order"}, "cbx describe Order --json"),
        # A term that starts with a dash would be read as an option before a `--`.
        ("search_code", {"query": "--force", "limit": 3}, "cbx search --limit 3 --json -- --force"),
        ("path_between", {"source": "A", "target": "-b"}, "cbx path --json -- A -b"),
        ("verify_evidence", {"session": "r1"}, "cbx verify --session r1 --json"),
        ("architecture_overview", {}, "cbx architecture --json"),
        ("index_stats", {}, "cbx stats --json"),
    )

    def test_each_tool_is_asked_again_as_its_command(self):
        for tool, given, expected in self.CASES:
            with self.subTest(tool=tool):
                named = commands(self.ask(tool, given))
                self.assertEqual(["bash .claude/skills/codebase-index/scripts/" + expected], named)

    def test_an_argument_it_cannot_carry_is_left_to_the_agent(self):
        for value in ("A\nB", "A`B"):
            with self.subTest(value=value):
                text = self.ask("find_refs", {"symbol": value})

                self.assertEqual(["bash .claude/skills/codebase-index/scripts/cbx refs"], commands(text))
                self.assertIn("with the call's arguments", text)

    def test_a_call_holding_an_argument_the_line_drops_gets_the_bare_form(self):
        """A line without the option would ask another question and be named
        as the same one."""
        for tool, given, sub in (
                ("impact_of", {"target": "Order", "direction": "down", "depth": 3}, "impact"),
                ("search_code", {"query": "relay", "mode": "semantic"}, "search"),
                ("search_code", {"query": "relay", "limit": "5"}, "search"),
                ("search_code", {"query": "relay", "limit": True}, "search"),
                ("search_code", {"query": "relay", "offset": -1}, "search"),
                ("search_code", {"query": "relay", "raw": "yes"}, "search"),
                ("explain_code", {"query": "saga", "offset": 10}, "explain"),
                ("impact_of_diff", {"base": "origin/main"}, "diff-impact"),
                ("verify_evidence", {"refs": ["src/a.cs:1-4"]}, "verify"),
                ("find_refs", {"symbol": "Order", "kind": "writers"}, "refs"),
                ("find_symbol", {"name": "Order", "kind": "class"}, "symbol"),
                ("explain_code", {"query": "saga", "session": "a\nb"}, "explain")):
            with self.subTest(tool=tool):
                text = self.ask(tool, given)

                self.assertEqual([f"bash .claude/skills/codebase-index/scripts/cbx {sub}"], commands(text))
                self.assertIn("with the call's arguments", text)

    def test_every_subcommand_is_one_the_wrapper_admits(self):
        admitted = re.search(r'^ALLOWED="([^"]*)"', CBX.read_text(encoding="utf-8"), re.M).group(1).split()
        for sub, _, _ in load("index_mcp_root", HOOK).COMMANDS.values():
            with self.subTest(sub=sub):
                self.assertIn(sub, admitted)

    def test_every_tool_it_maps_is_a_subcommand_the_skill_approves(self):
        """The wrapper admitting a subcommand is not the grant: the skill's
        `allowed-tools` is, so a dropped one sends the command it names to a
        permission prompt instead of the index."""
        front = SKILL.read_text(encoding="utf-8").split("---")[1]
        for tool, (sub, _positional, _tagged) in load("index_mcp_root", HOOK).COMMANDS.items():
            with self.subTest(tool=tool):
                self.assertIn(f"Bash(bash .claude/skills/codebase-index/scripts/cbx {sub}:*)", front)

    def test_the_query_hint_maps_its_routes_the_same_way(self):
        hint = load("index_query_hint", CLAUDE / "hooks" / "index-query-hint.py")
        mine = load("index_mcp_root", HOOK).COMMANDS
        for sub, tool in hint.TOOLS.items():
            with self.subTest(tool=tool):
                self.assertEqual(sub, mine[tool][0])


class WhatItCannotRead(unittest.TestCase):
    def test_input_it_cannot_read_goes_through(self):
        with tempfile.TemporaryDirectory() as scratch:
            for payload in (
                b"",
                b"<html>",
                b"\xff\xfe\x00",
                b"[1, 2]",
                b'{"tool_name": "mcp__codebase-index__find_refs", "tool_input": "X", "cwd": 3}'
            ):
                with self.subTest(payload=payload):
                    done = subprocess.run(
                        [sys.executable, str(HOOK)],
                        input=payload,
                        capture_output=True,
                        timeout=30,
                        check=False,
                        env=dict(os.environ, CLAUDE_PROJECT_DIR=scratch))
                    self.assertEqual(0, done.returncode, done.stderr)
                    self.assertEqual(b"", done.stdout.strip())


if __name__ == "__main__":
    unittest.main()
