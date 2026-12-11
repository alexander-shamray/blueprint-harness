"""What `.claude/hooks/index-query-hint.py` says, and to which prompts. It
fails open and is silent on most, so its exit status proves nothing; the
cases run it as `settings.json` does, a process over stdin, and read what it
printed."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from review_helpers import python_as_py

SCRIPTS = Path(__file__).resolve().parent
CLAUDE = SCRIPTS.parent
HINT = CLAUDE / "hooks" / "index-query-hint.py"
SEARCH_HINT = CLAUDE / "hooks" / "index-search-hint.py"
SETTINGS = CLAUDE / "settings.json"
SKILL = CLAUDE / "skills" / "codebase-index" / "SKILL.md"
EVENT = "UserPromptSubmit"
COMMAND = 'bash "${CLAUDE_PROJECT_DIR}/.claude/hooks/hint-bound.sh" UserPromptSubmit index-query-hint.py'

# One prompt per alternative of each pattern, and the subcommand it routes to.
CASES = {
    "what breaks if OrderPlaced changes?": "impact",
    "What depends on Money?": "impact",
    "what is the impact of renaming the outbox table": "impact",
    "who calls PlaceOrderHandler": "refs",
    "what calls the publisher?": "refs",
    "What uses IClock in Ordering?": "refs",
    "how does the saga work?": "explain",
    "How does Order.Place work": "explain",
    "how does the outbox relay keep working": "explain",
    "how does the inbox filter works": "explain",
    "find the class that parses money": "symbol",
    "find method names for refunds": "symbol",
    "find handlers for OrderPaid": "symbol",
    "find the classes under Catalog": "symbol",
    "where is the idempotency store?": "search",
    "Where are the migrations kept": "search",
    "where does Shipping publish ShipmentDispatched": "search",
}

# Each looks like a question above and is not one.
NOT_QUESTIONS = (
    "somewhere is a bug in the saga",
    "elsewhere is fine",
    "the impact offset is wrong",
    "nobody calls back",
    "how does it. Work on the saga next",
    "finder classes need a rename",
    "rewhere is not a word",
    "fix the build",
    "",
)


def run(payload: bytes):
    """The hook as a process whose text stdin is what a Windows pipe gets, so
    a case about decoding means the same on every host."""
    return subprocess.run(
        [sys.executable, str(HINT)], input=payload, capture_output=True,
        timeout=30, check=False, env=dict(os.environ, PYTHONIOENCODING="cp1252:surrogateescape"))


def ask(prompt: str):
    return run(json.dumps({"hook_event_name": EVENT, "prompt": prompt}).encode())


def context(done) -> str:
    """The `additionalContext` a run returned, or '' when it said nothing."""
    if not done.stdout.strip():
        return ""
    answer = json.loads(done.stdout)
    output = answer["hookSpecificOutput"]
    assert output["hookEventName"] == EVENT, answer
    return output["additionalContext"]


def emitted(text: str) -> str:
    """The `cbx` command inside the hint's backticks."""
    found = re.search(r"`(bash [^`]+)`", text)
    assert found, text
    return found.group(1)


def tool(text: str) -> str:
    """The MCP tool inside the hint's backticks."""
    found = re.search(r"`mcp__codebase-index__(\w+)`", text)
    assert found, text
    return found.group(1)


class TheWiring(unittest.TestCase):
    def test_it_runs_on_every_prompt_and_under_no_other_event(self):
        hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        running = [
            event for event, entries in hooks.items()
            for entry in entries
            for hook in entry.get("hooks", [])
            if hook.get("command") == COMMAND
        ]

        self.assertEqual([EVENT], running)

    def test_the_registered_command_cannot_erase_a_prompt(self):
        """Python exits 2 on a file it cannot open, a worktree emptied under a
        running session, and exit 2 here erases every prompt; through `runpy`
        the same failure exits 1. A project path holding a quote still runs."""
        argv = [shutil.which("bash"), str(CLAUDE / "hooks" / "hint-bound.sh"), EVENT, HINT.name]
        event = json.dumps({"hook_event_name": EVENT, "prompt": "where is X"}).encode()
        with tempfile.TemporaryDirectory() as scratch:
            quoted = Path(scratch) / "O'Brien"
            (quoted / ".claude" / "hooks").mkdir(parents=True)
            shutil.copyfile(HINT, quoted / ".claude" / "hooks" / HINT.name)
            for root, hinted in ((CLAUDE.parent, True), (quoted, True), (Path(scratch), False)):
                done = subprocess.run(
                    argv, input=event, capture_output=True, timeout=30, check=False,
                    env=python_as_py(dict(os.environ, CLAUDE_PROJECT_DIR=str(root)), scratch))
                with self.subTest(root=str(root)):
                    self.assertNotEqual(2, done.returncode, done.stderr)
                    # A hook that cannot run leaves hint-bound.sh's line, and a prompt is never erased.
                    if hinted:
                        self.assertTrue(context(done), done.stderr)
                        self.assertNotIn("did not run", context(done))
                    else:
                        self.assertIn("did not run", context(done))

    def test_its_entry_has_no_matcher(self):
        """A prompt event takes none; one written would be ignored or read
        as a filter nobody meant."""
        hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
        for entry in hooks[EVENT]:
            self.assertNotIn("matcher", entry)


class TheHint(unittest.TestCase):
    def test_each_kind_of_question_names_its_own_subcommand(self):
        for prompt, subcommand in CASES.items():
            with self.subTest(prompt=prompt):
                done = ask(prompt)
                self.assertEqual(0, done.returncode, done.stderr)
                command = emitted(context(done))
                self.assertEqual(subcommand, command.split()[2], command)

    def test_each_kind_of_question_names_the_mcp_tool_asking_it(self):
        expected = {"impact": "impact_of", "refs": "find_refs", "explain": "explain_code",
                    "symbol": "find_symbol", "search": "search_code"}
        for prompt, subcommand in CASES.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(expected[subcommand], tool(context(ask(prompt))))

    def test_it_names_the_same_tool_as_the_search_hint(self):
        """Two hooks, one question each way: a session told `find_refs` by one
        and something else by the other would load the wrong tool."""
        self.assertEqual(_module(SEARCH_HINT).TOOLS, _module().TOOLS)

    def test_every_route_is_reached_by_a_case(self):
        reached = {emitted(context(ask(prompt))) for prompt in CASES}

        self.assertEqual(set(_commands()), reached)

    def test_a_locate_question_asked_in_words_searches_full_text(self):
        """As SKILL.md measures it: on worded questions `fts` finds more than
        the default `hybrid`, which ranks symbol and path matches above
        the chunk whose words answer. An acronym names no symbol."""
        for prompt in ("where is the idempotency store?", "Where are the migrations kept",
                       "where is the PR body checked in CI", "where does an IPv6 client get its partition",
                       "where are the PRs a URL names listed", "where are the OSes and BIOSes listed",
                       "where is the _outbox_ relay"):
            with self.subTest(prompt=prompt):
                text = context(ask(prompt))
                self.assertIn("--mode fts", emitted(text))
                self.assertIn("mode `fts`", text)

    def test_a_locate_question_naming_a_symbol_keeps_the_hybrid_ranking(self):
        """Where `hybrid` found all seven symbol-named questions and `fts` five."""
        for prompt in ("where does Shipping publish ShipmentDispatched", "where is OutboxDispatcher implemented",
                       "where is search_payload called", "/ship where is PlaceOrderHandler?",
                       "where is IClock implemented", "where does HTTPClient retry",
                       "where is _commands called", "where is __init__ defined"):
            with self.subTest(prompt=prompt):
                text = context(ask(prompt))
                self.assertNotIn("--mode", emitted(text))
                self.assertNotIn("mode `fts`", text)

    def test_a_phrase_that_is_not_the_question_is_silent(self):
        for prompt in NOT_QUESTIONS:
            with self.subTest(prompt=prompt):
                done = ask(prompt)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(b"", done.stdout.strip())

    def test_ship_and_branch_are_read_for_the_task_they_carry(self):
        for prompt in ("/ship where is the outbox relay?",
                       "/branch how does checkout work"):
            with self.subTest(prompt=prompt):
                self.assertTrue(context(ask(prompt)))

    def test_every_other_slash_command_is_silent_whatever_follows_it(self):
        for prompt in ("/commit where is the outbox relay?",
                       "/shipping where is it", "/review-branch who calls X",
                       "  /pr how does it work"):
            with self.subTest(prompt=prompt):
                self.assertEqual(b"", ask(prompt).stdout.strip())

    def test_only_the_prompt_is_read_and_never_the_rest_of_the_payload(self):
        payload = {"hook_event_name": EVENT, "prompt": "fix the build",
                   "cwd": "C:/where is/who calls", "transcript_path": "where are"}

        self.assertEqual(b"", run(json.dumps(payload).encode()).stdout.strip())

    def test_a_prompt_spread_over_lines_still_reads(self):
        self.assertTrue(context(ask("where\nis the relay")))

    def test_a_long_prompt_is_read_as_far_as_the_cap(self):
        cap = _module().CAP
        self.assertTrue(context(ask("where is it " + "x" * (cap * 4))))
        self.assertEqual(b"", ask("x " * cap + "where is it").stdout.strip())

    def test_a_prompt_holding_non_ascii_text_is_routed(self):
        payload = json.dumps({"hook_event_name": EVENT,
                              "prompt": "where is the \u0141\u00f3d\u017a relay \u2014 the outbox?"},
                             ensure_ascii=False).encode("utf-8")

        self.assertTrue(context(run(payload)))

    def test_the_prompt_is_decoded_as_utf_8(self):
        """`\u00e9where` asks nothing, `\u00e9` being a word character; read in
        the ANSI code page Python gives a Windows pipe it becomes `\u00c3\u00a9`,
        whose `\u00a9` is not, and the hint fires on a prompt with no question."""
        payload = json.dumps({"hook_event_name": EVENT, "prompt": "\u00e9where is the relay"},
                             ensure_ascii=False).encode("utf-8")

        self.assertEqual(b"", run(payload).stdout.strip())

    def test_input_it_cannot_read_is_silent_and_never_blocks(self):
        for payload in (b"", b"<html>", b"\xff\xfe\x00", b'{"prompt": 7}',
                        b"[1, 2]", b'{"prompt": null}'):
            with self.subTest(payload=payload):
                done = run(payload)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(b"", done.stdout.strip())


class TheShipChainReadsTheIndex(unittest.TestCase):
    """`/ship` says it itself, because the hint cannot read an issue number as a
    question, and a full pass starts from the diff's blast radius. No index must
    stop nothing: a target may have none, and a merge does not wait on one."""

    CBX = "bash .claude/skills/codebase-index/scripts/cbx"

    def setUp(self):
        text = (CLAUDE / "commands" / "ship.md").read_text(encoding="utf-8")
        _, self.front, self.body = text.split("---\n", 2)

    def test_step_one_names_the_index_before_any_grep(self):
        step = self.body.index("1. **`/branch`**")
        search = self.body.find("`cbx search`", step)
        self.assertLess(-1, search)
        for line in ("`cbx refs`", "`cbx impact`"):
            self.assertIn(line, self.body[step:])
        self.assertLess(search, self.body.find("`Grep`", step))

    def test_a_full_pass_starts_from_the_blast_radius(self):
        review = self.body.index("5. **The local review.**")
        item = self.body.find("\n   1. **", review)
        base = self.body.find("git merge-base origin/main HEAD", review)
        impact = self.body.find(f"{self.CBX} diff-impact --base <that sha> --json", review)
        written = self.body.find("artifacts/review/<slug>-r<N>.impact", review)
        spawn = self.body.find("spawn `branch-reviewer`", review)
        self.assertTrue(-1 < item < base < impact < written < spawn, (item, base, impact, written, spawn))

    def test_each_line_the_chain_runs_is_granted(self):
        # A dispatched run's shell read is one command its grants name, and the skill's own grant holds only once loaded.
        grants = [grant.strip() for grant in re.search(r"^allowed-tools:(.*)$", self.front, re.M).group(1).split(",")]
        self.assertIn("Bash(git merge-base origin/main HEAD)", grants)
        for sub in ("search", "refs", "impact", "diff-impact"):
            with self.subTest(sub=sub):
                self.assertIn(f"Bash({self.CBX} {sub}:*)", grants)

    def test_only_the_reads_it_runs_are_granted(self):
        # `update` and `index` write the cache, and the skill approves them only while it is loaded.
        for sub in ("update", "index", "doctor"):
            with self.subTest(sub=sub):
                self.assertNotIn(f"cbx {sub}", self.front)

    def test_an_index_that_cannot_answer_is_not_a_stop(self):
        row = next(line for line in self.body.splitlines() if line.startswith("| A helper or a guarded git command"))
        self.assertIn("`cbx` reads", row)

    def test_the_reviewer_is_told_and_never_skips_it(self):
        profile = " ".join((CLAUDE / "agents" / "branch-reviewer.md").read_text(encoding="utf-8").split())
        self.assertIn("**The impact file**", profile)
        self.assertIn("names no absences", profile)
        # `skipped` naming anything but locality stops the chain, so a file that may be absent is never in it.
        self.assertIn("its absence is no check you skipped", profile)


class TheSkillAgrees(unittest.TestCase):
    """A hint naming a command the skill does not route, or does not approve,
    sends the session to a permission prompt instead of the index."""

    def setUp(self):
        self.skill = SKILL.read_text(encoding="utf-8")

    def test_every_command_it_emits_is_a_row_of_the_route_table(self):
        rows = set(re.findall(r"^\|[^|]+\| `([^`]+)` \|$", self.skill, re.M))
        for command in _commands():
            with self.subTest(command=command):
                self.assertIn(command, rows)

    def test_search_carries_the_limit_the_skill_sets(self):
        self.assertIn("**`search` takes `--limit 3`**", self.skill)
        search = [command for command in _commands() if " search " in command]
        self.assertEqual(2, len(search))
        for command in search:
            self.assertIn("--limit 3", command)

    def test_the_skill_routes_by_the_term_as_the_hint_does(self):
        self.assertIn("**The term picks the mode.**", self.skill)

    def test_no_command_double_quotes_the_term(self):
        """Inside double quotes bash still runs a `$(…)`, a backtick or a
        `$VAR` the term carries, so `cbx refs "$event"` asks about nothing
        and `cbx refs "$(x)"` runs `x`. Every `cbx` line in
        the skill's markdown is held, and a subcommand written bare in prose."""
        bare = re.compile(r"`(?:search|explain|symbol|refs|impact|path|describe|verify) +\"")
        lines = [line for path in sorted(SKILL.parent.rglob("*.md"))
                 for line in path.read_text(encoding="utf-8").splitlines()
                 if "scripts/cbx " in line or bare.search(line)]
        self.assertGreater(len(lines), 20, "found almost no cbx lines")
        for line in [*lines, *_commands()]:
            with self.subTest(line=line):
                self.assertNotIn('"', line)
        # The positive control: the term is still there, single-quoted.
        self.assertTrue(all("'X'" in command for command in _commands()))
        self.assertIn(QUOTE_RULE, self.skill)

    def test_every_subcommand_it_names_is_one_the_skill_approves(self):
        front = self.skill.split("---")[1]
        for command in _commands():
            prefix = " ".join(command.split()[:3])
            with self.subTest(command=command):
                self.assertIn(f"Bash({prefix}:*)", front)


# How a single quote goes inside a term, spelled in the skill: a quote, a
# backslash, two quotes.
QUOTE_RULE = "term as `" + "'" + chr(92) + "''" + "`"


def _module(path: Path = HINT):
    import importlib.util

    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _commands() -> list[str]:
    """Every command the hint can emit: each route's, and the locate search a
    term naming a symbol takes instead of the route's own."""
    module = _module()
    return [row[2] for row in module.ROUTES] + [module.NAMED_SEARCH]


if __name__ == "__main__":
    unittest.main()
