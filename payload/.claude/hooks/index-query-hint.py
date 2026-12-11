#!/usr/bin/env python3
"""Point a locate, explain, references, impact or named-symbol prompt at the
code index; any other prompt, and any slash command but `/ship` and `/branch`,
gets nothing. Exit 2 would erase the prompt, so it returns 0 whatever happens."""

from __future__ import annotations

import json
import re
import sys

# Enough for a question; a pasted log behind it is not one.
CAP = 4096

CBX = "bash .claude/skills/codebase-index/scripts/cbx"

# Checked in order, so a prompt carrying two questions is routed by the one
# that asks the most of the index. Each command is a row of SKILL.md's route
# table.
ROUTES = (
    ("change-impact", r"\b(?:what (?:breaks|depends)|impact of)\b",
     f"{CBX} impact 'X' --json"),
    ("references", r"\b(?:who calls|what (?:calls|uses))\b",
     f"{CBX} refs 'X' --json"),
    # A sentence end stops `how does … work`; a dot inside a name does not.
    ("how-it-works", r"\bhow does (?:[^.?!]|\.[^\s.?!])* work(?:s|ing)?\b",
     f"{CBX} explain 'X' --session <tag> --json"),
    ("named-symbol", r"\bfind (?:the )?(?:class|method|handler)(?:es|s)?\b",
     f"{CBX} symbol 'X' --json"),
    ("locate", r"\bwhere (?:is|are|does)\b",
     f"{CBX} search 'X' --mode fts --limit 3 --session <tag> --json"),
)

# The term picks the search mode, as SKILL.md measures it: words take `fts`,
# and a symbol keeps `hybrid`, which finds it where `fts` may not. A symbol is
# a `CamelCase`, `IClock`, `OAuth`, `snake_case` or `_private` word, read in
# the prompt's own case; an acronym such as `CI`, `PRs`, `OSes` or `IPv6` is
# none, and nor is a Markdown `_italic_` word.
NAMED_SEARCH = f"{CBX} search 'X' --limit 3 --session <tag> --json"
SYMBOL = re.compile(r"\b(?:[A-Za-z][a-z0-9]+[A-Z]\w*|[A-Z]{2,}(?!e?s\b)[a-z]{2,}\w*"
                    r"|[A-Za-z0-9]+_\w+|(?!_[A-Za-z0-9]+_\b)_+[A-Za-z]\w*)\b")

# The MCP tool asking each route's question; `index-search-hint.py` keeps the
# same map, and `test_index_query_hint.py` holds the two equal.
TOOLS = {
    "search": "search_code",
    "explain": "explain_code",
    "symbol": "find_symbol",
    "refs": "find_refs",
    "impact": "impact_of",
}

# The two commands whose arguments are a task rather than an option.
TASKS = re.compile(r"^/(?:ship|branch)(?=\s|$)")


def question(prompt: str) -> str:
    """The text matched: capped, lowered, spaced once, and a task's command
    stripped; any other slash command leaves nothing to match."""
    text = " ".join(prompt[:CAP].lower().split())
    if text.startswith("/"):
        if not TASKS.match(text):
            return ""
        text = TASKS.sub("", text, count=1)
    return text


def hint(prompt: str) -> str | None:
    text = question(prompt)
    for kind, pattern, command in ROUTES:
        if re.search(pattern, text):
            tool = "mcp__codebase-index__" + TOOLS[command.split()[2]]
            mode = ""
            if "--mode fts" in command:
                if SYMBOL.search(prompt[:CAP]):
                    command = NAMED_SEARCH
                else:
                    mode = (" Ask it in words with mode `fts`, which finds more "
                            "than the default `hybrid` on a worded question "
                            "(the skill's *The term picks the mode*); a term "
                            "naming a symbol keeps `hybrid`.")
            return (
                f"This reads as a {kind} question, so query the code index "
                f"before any Grep or Read of the tree: the MCP tool `{tool}`, "
                "deferred, so load it with ToolSearch first, or the "
                f"codebase-index skill and `{command}`.{mode} Pick one session tag for this "
                "conversation and pass it to every search and explain; start a "
                "new one after a clear or compaction, and never hand it to a "
                "subagent. Read only the recommended line ranges, and treat an "
                "empty refs or impact result as inconclusive.")
    return None


def main() -> int:
    # Bytes, decoded here: Python reads a Windows pipe in the ANSI code page,
    # which would garble a prompt holding anything outside it.
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        prompt = event.get("prompt") if isinstance(event, dict) else None
        found = hint(prompt) if isinstance(prompt, str) else None
        if found:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": found}}))
    except Exception:  # noqa: BLE001 - a hint that fails says nothing
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
