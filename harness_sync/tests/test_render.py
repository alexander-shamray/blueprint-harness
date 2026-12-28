"""Tests for the settings renderer (spec section 5.2, second bullet; section 6)."""

import json
import types
import unittest
from pathlib import Path

from harness_sync.render import RenderError, dump_settings, render_settings

BASE = Path(__file__).resolve().parents[2] / "payload" / ".harness" / "settings.base.json"


def base() -> dict:
    return {
        "$schema": "https://example.invalid/schema.json",
        "env": {"A": "1"},
        "permissions": {"allow": ["Bash(git status:*)"], "deny": ["Bash(git push --force:*)"]},
        "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "base"}]}],
            "SessionStart": [{"hooks": [{"type": "command", "command": "start"}]}],
        },
    }


def cfg(**settings: object) -> types.SimpleNamespace:
    return types.SimpleNamespace(settings=settings)


class RenderTests(unittest.TestCase):
    def test_empty_config_reproduces_base(self) -> None:
        self.assertEqual(render_settings(base(), cfg()), base())

    def test_key_order_is_schema_env_permissions_hooks(self) -> None:
        self.assertEqual(list(render_settings(base(), cfg())), ["$schema", "env", "permissions", "hooks"])

    def test_base_is_not_mutated(self) -> None:
        b = base()
        render_settings(b, cfg(allow=["X"], env={"B": "2"}, hooks={"PreToolUse": [{"matcher": "Y", "hooks": []}]}))
        self.assertEqual(b, base())

    def test_allow_appended_after_base(self) -> None:
        out = render_settings(base(), cfg(allow=["Bash(npm test:*)"]))
        self.assertEqual(out["permissions"]["allow"], ["Bash(git status:*)", "Bash(npm test:*)"])

    def test_duplicates_of_base_entries_dropped(self) -> None:
        out = render_settings(base(), cfg(allow=["Bash(git status:*)", "N", "N"], deny=["Bash(git push --force:*)"]))
        self.assertEqual(out["permissions"]["allow"], ["Bash(git status:*)", "N"])
        self.assertEqual(out["permissions"]["deny"], ["Bash(git push --force:*)"])

    def test_deny_appended_after_base(self) -> None:
        out = render_settings(base(), cfg(deny=["Edit(package.json)"]))
        self.assertEqual(out["permissions"]["deny"], ["Bash(git push --force:*)", "Edit(package.json)"])

    def test_a_retired_deny_a_config_still_carries_renders_as_nothing(self) -> None:
        # blueprint-frontend's config kept the raw merge and worktree-remove denies after the base dropped them, so
        # its rendered settings denied what the boundaries document admits and the synced suite refused it.
        b = {"permissions": {"deny": ["Edit(.git/**)"]}}
        out = render_settings(
            b,
            cfg(deny=["Edit(package.json)", "Bash(gh pr merge:*)", " Bash(git worktree remove:*)"]))
        self.assertEqual(["Edit(.git/**)", "Edit(package.json)"], out["permissions"]["deny"])

    def test_no_retired_deny_is_in_the_base(self) -> None:
        # A retired deny is one the base dropped; the base holding one again would have it denied and dropped at once.
        from harness_sync.render import RETIRED_DENIES
        deny = json.loads(BASE.read_text(encoding="utf-8"))["permissions"]["deny"]
        self.assertEqual(set(), RETIRED_DENIES & {entry.strip() for entry in deny})
        self.assertEqual(17, len(RETIRED_DENIES))

    def test_allow_entry_matching_base_deny_refused(self) -> None:
        with self.assertRaises(RenderError) as ctx:
            render_settings(base(), cfg(allow=["Bash(git push --force:*)"]))
        self.assertIn("Bash(git push --force:*)", str(ctx.exception))

    def test_env_added(self) -> None:
        self.assertEqual(render_settings(base(), cfg(env={"B": "2"}))["env"], {"A": "1", "B": "2"})

    def test_env_override_of_base_key_refused(self) -> None:
        with self.assertRaises(RenderError) as ctx:
            render_settings(base(), cfg(env={"A": "9"}))
        self.assertIn("A", str(ctx.exception))

    def test_write_rule_refused(self) -> None:
        for key in ("allow", "deny"):
            with self.subTest(key=key), self.assertRaises(RenderError) as ctx:
                render_settings(base(), cfg(**{key: ["Write(.claude/**)"]}))
            self.assertIn("Write(.claude/**)", str(ctx.exception))

    def test_env_override_is_case_insensitive(self) -> None:
        with self.assertRaises(RenderError) as ctx:
            render_settings(base(), cfg(env={"a": "9"}))
        self.assertIn("'a'", str(ctx.exception))

    def test_two_config_keys_differing_in_case_name_the_config_not_the_base(self) -> None:
        with self.assertRaises(RenderError) as ctx:
            render_settings(base(), cfg(env={"Foo": "1", "FOO": "2"}))
        self.assertEqual("config env 'FOO' is already set by the config as 'Foo'", str(ctx.exception))
        with self.assertRaises(RenderError) as ctx:
            render_settings(base(), cfg(env={"a": "9"}))
        self.assertEqual("config env 'a' is already set by the base as 'A'", str(ctx.exception))

    def test_render_validates_settings_shape(self) -> None:
        for bad, key in (
            ({"allow": "Bash(x)"}, "allow"),
            ({"ask": []}, "ask"),
            ({"env": {"A": 1}}, "env"),
            ({"hooks": {"Stop": [1]}}, "hooks"),
            ({"hooks": {"Stop": [{"hooks": [{}]}]}}, "hooks")
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(RenderError) as ctx:
                    render_settings(base(), cfg(**bad))
                self.assertIn(key, str(ctx.exception))

    def test_output_shape_follows_base(self) -> None:
        for b in (
            {"permissions": {"allow": ["x"]}},
            {"extra": 1, "env": {}, "permissions": {}, "hooks": {}},
            {"$schema": "s", "hooks": {}, "zzz": [1], "env": {"A": "1"}}
        ):
            with self.subTest(base=b):
                out = render_settings(b, cfg())
                self.assertEqual(out, b)
                self.assertEqual(list(out), list(b))

    def test_section_missing_from_base_added_only_with_content(self) -> None:
        out = render_settings({"$schema": "s"}, cfg(allow=["A"]))
        self.assertEqual(out, {"$schema": "s", "permissions": {"allow": ["A"]}})

    def test_write_rule_spellings_refused(self) -> None:
        for rule in (" Write(x)", "Write (x)", "Write	(x)"):
            with self.subTest(rule=rule), self.assertRaises(RenderError):
                render_settings(base(), cfg(deny=[rule]))

    def test_allow_a_base_deny_pattern_covers_refused(self) -> None:
        # A deny wins over every allow it matches, not only the one spelled as it is.
        denying = base()
        denying["permissions"]["deny"] += ["Edit(.claude/scripts/**)", "WebFetch"]
        for allow in (
            "Bash(git push --force origin:*)",
            "Bash(git push --force origin main)",
            "Edit(.claude/scripts/x.sh)",
            "Edit(./.claude/scripts/sub/**)",
            "WebFetch(domain:example.com)"
        ):
            with self.subTest(allow=allow), self.assertRaises(RenderError) as ctx:
                render_settings(denying, cfg(allow=[allow]))
            self.assertIn("denied by the base", str(ctx.exception))
        # The controls: near spellings no deny here matches.
        for allow in (
            "Bash(git push origin:*)",
            "Bash(git push --forcefully)",
            "Edit(.claude/scriptsx/a.sh)",
            "Edit(docs/**)",
            "Read(.claude/scripts/x.sh)"
        ):
            with self.subTest(allow=allow):
                self.assertIn(allow, render_settings(denying, cfg(allow=[allow]))["permissions"]["allow"])

    def test_a_path_rule_covers_by_where_it_reaches_not_by_its_spelling(self) -> None:
        # `docs/harness-boundaries.md` measures it: a leading `/` anchors at the root, a rule of two components is
        # anchored anyway, and one of one component reaches any depth, with or without `./`.
        denying = base()
        denying["permissions"]["deny"] += ["Edit(/.harness/**)", "Edit(.claude/scripts/**)", "Edit(NuGet.Config)"]
        for allow in (
            "Edit(.harness/config.json)",
            "Edit(./.harness/config.json)",
            "Edit(/.harness/x/**)",
            "Edit(/.claude/scripts/x.sh)",
            "Edit(src/NuGet.Config)",
            "Edit(NuGet.Config)",
            "Edit(/NuGet.Config)"
        ):
            with self.subTest(allow=allow), self.assertRaises(RenderError) as ctx:
                render_settings(denying, cfg(allow=[allow]))
            self.assertIn("denied by the base", str(ctx.exception))
        # An anchored deny leaves the same name deeper down, which a one-component allow still reaches, and `//`
        # starts an absolute path no project rule here covers.
        for allow in ("Edit(.harness/**)", "Edit(./.harness/**)", "Edit(//.harness/config.json)"):
            with self.subTest(allow=allow):
                self.assertIn(allow, render_settings(denying, cfg(allow=[allow]))["permissions"]["allow"])

    def test_allow_vs_deny_comparison_strips(self) -> None:
        with self.assertRaises(RenderError):
            render_settings(base(), cfg(allow=["  Bash(git push --force:*) "]))

    def test_write_rule_in_base_refused(self) -> None:
        b = base()
        b["permissions"]["deny"].append("Write(x)")
        with self.assertRaises(RenderError):
            render_settings(b, cfg())

    def test_hooks_config_entries_follow_base_entries(self) -> None:
        extra = {"matcher": "PowerShell", "hooks": [{"type": "command", "command": "cfg"}]}
        out = render_settings(base(), cfg(hooks={"PreToolUse": [extra], "Stop": [extra]}))
        self.assertEqual(out["hooks"]["PreToolUse"], base()["hooks"]["PreToolUse"] + [extra])
        self.assertEqual(out["hooks"]["SessionStart"], base()["hooks"]["SessionStart"])
        self.assertEqual(out["hooks"]["Stop"], [extra])
        self.assertEqual(list(out["hooks"]), ["PreToolUse", "SessionStart", "Stop"])

    def test_the_rendered_settings_ask_before_a_hand_back_script_runs_and_before_nothing_else(self) -> None:
        # An ask rule prompts under auto mode too, and a channel relays that prompt to the owner's phone, so a command
        # owed to the owner is run by the session and the prompt is the approval (`.harness/agent-rules.md`).
        from harness_sync.render import _covers
        ask = render_settings(json.loads(BASE.read_text(encoding="utf-8")), cfg())["permissions"]["ask"]

        def asked(command: str) -> bool:
            return any(_covers(rule, f"Bash({command})") for rule in ask)
        for command in (
            "bash artifacts/handoff/fix-settings.sh",
            "py -3.14 artifacts/handoff/file-issue.py",
            "bash .claude/worktrees/conductshare/artifacts/handoff/verdict-g1.sh",
            "py -3.14 .claude/worktrees/x/artifacts/handoff/apply-again.py"
        ):
            with self.subTest(command=command):
                self.assertTrue(asked(command))
        for command in (
            "bash artifacts/other.sh",
            "bash .claude/scripts/pr-state.sh 1",
            "py -3.14 artifacts/x.py",
            "python artifacts/handoff/x.py",
            "cat artifacts/handoff/x.sh",
            "py -3.14 .claude/scripts/dispatch_board.py handoff G1 artifacts/handoff/x.sh"
        ):
            with self.subTest(command=command):
                self.assertFalse(asked(command))

    def test_dump_matches_the_base_form(self) -> None:
        raw = BASE.read_bytes().decode("utf-8").replace("\r\n", "\n")
        self.assertEqual(dump_settings(json.loads(raw)), raw)


if __name__ == "__main__":
    unittest.main()
