"""Every citation in the payload resolves in any target (plan 2 Task 4).

What resolves is `resolves()`'s: the payload, `TARGET_HELD`, a config's task list and `docs/superpowers/`. A site
`IMPORT.md` *Stack mentions left verbatim* lists keeps its text for the reason its entry gives; that section is read.
"""

import json
import re
import tempfile
import unittest
from pathlib import Path

from harness_sync.apply import glob_match

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = ROOT / "payload"
IMPORT = ROOT / "IMPORT.md"
TEXT_SUFFIXES = {".md", ".py", ".sh", ".ps1", ".yml", ".yaml", ".json", ".txt"}
TARGET_HELD = {
    "CLAUDE.md",
    "docs/harness-local.md",
    ".harness/config.json",
    ".harness/manifest.json",
    ".claude/settings.json",
    ".claude/settings.local.json",
    # The class map `pr-locality.sh` reads: a target with a change contract holds it as its own, and the helper
    # exits 3 where there is none.
    ".github/locality-gate/classes.yml",
    # The policy beside it: a target whose gate holds facts beyond its map keeps them there, and with none every class
    # stands and no path is the owner's.
    ".github/locality-gate/policy.yml",
    # The duplication gate's slices and counts: the gate judges nothing in a target that has none.
    ".github/duplication-gate/baseline.json",
    # The list-shape gate's clean and excepted globs: with none, a target is judged on the lines it touches.
    ".github/list-shape-gate/config.json",
    # The rows `sweep-slices.sh` cuts a sweep into: every target holds its own, and the helper exits 3 without it.
    ".harness/sweep-rows.tsv",
    # `actionlint`'s config: it reads one where a target holds it, and lints with its defaults where none does.
    ".github/actionlint.yaml",
}
# Paths an argument invents to show a case — a link anchor, a spelling the edit guard refuses — not files it cites.
EXAMPLES = {
    "docs/tree/helper.sh",
    ".claude/scripts/helper.sh",
    "docs/Sub/x.md",
    "docs/sub/",
    "docs/x.md",
    ".claude/sandbox/",
    "docs/../.claude/sandbox/probe-tmp.txt",
    "docs/../docs/probe-tmp.txt",
}
# A path a file's code names so that it acts on the file where a target has one: a `case` arm that skips backend's
# closed records matches nothing in a target without them.
CODE_NAMES = {
    ".claude/scripts/sweep-slices.sh": {"docs/pr-decision-log.md", "docs/lessons.md"},
    # The locality gate's suite, run only where the head carries the gate: a target's own, beside its contract.
    ".github/workflows/gates.yml": {".github/locality-gate/locality_gate.py"},
    # The documents the setup gate writes from a target's own manifest: a target without one has none.
    ".github/setup-gate/setup_docs.py": {"docs/setup/"},
    ".github/setup-gate/README.md": {"docs/setup/", "docs/setup/README.md"},
    ".github/workflows/setup-site.yml": {"docs/setup/"},
    ".github/workflows/setup-links.yml": {"docs/setup/"},
    # The documents a sync's apply regenerates, admitted beside the managed paths where a target has them.
    ".claude/scripts/sync_pr.py": {"docs/setup/"},
}
# A path a target creates as it runs, never one it holds in its tree.
RUNTIME = (".claude/worktrees/", ".claude/projects/", ".claude/cache/")
# A repository path: one of the trees the payload is laid out in, naming a file by its extension or a directory by
# its trailing slash, or the target's CLAUDE.md. A bare `docs/split-the-runbook` is a branch name, not a path.
_PATH = re.compile(
    r"(?<![\w./<>-])((?:\.claude|\.github|\.harness|docs)/[\w./*<>-]*(?:\.[A-Za-z]+|/)|CLAUDE\.md)(?![\w/{-])")
# A shell variable a path is written under, which `_PATH`'s look-behind would otherwise read as part of a longer path.
_VARIABLE_PREFIX = re.compile(r"\$\{?\w+\}?/(?=(?:\.claude|\.github|\.harness|docs)/)")
# A cited path, written bare, in a code span or as a link's text, then its section in italics.
_LINKED = r"`?(?:\]\([^)\s]*\))?(?:'s)?,? \*"
_SECTION = re.compile(r"`?((?:\.claude|\.github|\.harness|docs)/[\w./-]+\.md|CLAUDE\.md)" + _LINKED + r"([^*]+)\*")
_CLAUDE_SECTION = re.compile(r"`?CLAUDE\.md" + _LINKED + r"[^*]+\*")
# The same citation with the section first, as in "the *X* section of `CLAUDE.md`". Backend's own file, named as
# history ("of backend's `CLAUDE.md`", or "of that" once backend's is the subject), is not the target's.
_CLAUDE_SECTION_FIRST = re.compile(r"\*[^*]+\* section of (?!(?:backend's|that) )`?CLAUDE\.md")
_HEADING = re.compile(r"^#{1,6} (.+?)\s*#*\s*$", re.MULTILINE)
_STACK_TOKEN = re.compile(r"`([^`\s]+)`")
# A stack's name: a payload line carrying one is listed in `IMPORT.md`, whether it is backend's alone or true anywhere.
_STACK_NAME = re.compile(r"dotnet|Platform\.slnx|Roslyn|MSBuild")
# A change contract's section cited by number: backend's sections, which no other target's contract shares.
_CONTRACT_SECTION = re.compile(r"(?:contract's|the contract) (?:§|section )\d|§\d+'s (?:bullet|kinds|areas)")
# The headings `docs/harness-boundaries.md` *Managed files* fixes for `docs/harness-local.md`, one bullet each.
_LOCAL_HEADING = re.compile(r"^- \*([^*]+)\*:", re.MULTILINE)
# A Markdown link's target, inline or a reference definition, which resolves against the linking file's directory.
_LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)\s]*)?\)|^\s*\[[^\]]+\]:\s*<?([^>\s#]+)")


def _script_without_suffix(path: Path) -> bool:
    """A file named with no suffix whose first line is an interpreter line, as `cbx` is."""
    if path.suffix:
        return False
    with path.open("rb") as handle:
        return handle.read(2) == b"#!"


def payload_files(payload: Path = PAYLOAD) -> list[Path]:
    """The payload's text files, a suffixless script included, but its suites: a path in a test is a fixture."""
    return sorted(p for p in payload.rglob("*")
                  if p.is_file() and (p.suffix in TEXT_SUFFIXES or _script_without_suffix(p))
                  and "__pycache__" not in p.parts and not p.name.startswith("test_"))


def _task_lists() -> set[str]:
    configs = sorted((ROOT / "targets").glob("*.config.json")) + [ROOT / ".harness" / "config.json"]
    return {json.loads(c.read_text(encoding="utf-8")).get("task_list", "") for c in configs} - {""}


def stack_sites(text: str) -> tuple[set[str], set[tuple[str, str]]]:
    """The directories and the (file, anchor) sites `IMPORT.md` *Stack mentions left verbatim* lists.

    A site is written `path#anchor`: the anchor is a space-free run of the listed line's own text, so an edit
    elsewhere in the file does not move it, where a line number would.
    """
    section = text.split("## Stack mentions left verbatim", 1)[1].split("\n## ", 1)[0]
    dirs: set[str] = set()
    sites: set[tuple[str, str]] = set()
    last_dir = ""
    for token in _STACK_TOKEN.findall(section):
        path, _, anchor = token.partition("#")
        if "/" not in path and last_dir:
            path = last_dir + path
        if path.endswith("/"):
            # A tree under one the payload is laid out in exempts its files; a bare `tools/` or `.claude/` is a name.
            if path.startswith(("docs/", ".claude/", ".github/", ".harness/")) and path.count("/") > 1:
                dirs.add(path)
            last_dir = path
            continue
        if "/" in path:
            last_dir = path.rsplit("/", 1)[0] + "/"
        if anchor:
            sites.add((path, anchor))
    return dirs, sites


def at_site(sites: set[tuple[str, str]], rel: str, line: str) -> bool:
    """Whether the line is one a listed site exempts: in that file and carrying that anchor."""
    return any(path == rel and anchor in line for path, anchor in sites)


def stale_sites(payload: Path, import_text: str) -> list[str]:
    """The listed sites no line of the payload file carries any more: the list is what reads as wrong, not the file."""
    found = []
    for path, anchor in sorted(stack_sites(import_text)[1]):
        target = payload / path
        if not target.is_file() or anchor not in target.read_text(encoding="utf-8"):
            found.append(f"{path}#{anchor}")
    return found


def ambiguous_sites(payload: Path, import_text: str) -> list[str]:
    """The listed sites whose anchor more than one line of their file carries: each such line is exempt, listed or
    not, so an anchor has to name its one line."""
    found = []
    for path, anchor in sorted(stack_sites(import_text)[1]):
        target = payload / path
        if target.is_file():
            count = sum(anchor in line for line in target.read_text(encoding="utf-8").splitlines())
            if count > 1:
                found.append(f"{path}#{anchor}: {count} lines")
    return found


def suffixless_names(payload: Path) -> set[str]:
    """The payload's files under `.claude/` and `.github/` named without a suffix, such as `cbx`."""
    return {p.name for tree in (".claude", ".github") if (payload / tree).is_dir()
            for p in (payload / tree).rglob("*") if p.is_file() and "." not in p.name}


def _suffixless_path(names: set[str]) -> re.Pattern[str] | None:
    """A path in `.claude/` or `.github/` ending in one of `names`, which `_PATH` cannot see without a suffix."""
    if not names:
        return None
    return re.compile(r"(?<![\w./<>-])((?:\.claude|\.github)/(?:[\w.<>*-]+/)*(?:"
                      + "|".join(sorted(map(re.escape, names))) + r"))(?![\w/{-]|\.\w)")


def _normalise(cited: str) -> str | None:
    """The cited path as a payload-relative glob, or None for a path that is not a repository file."""
    cited = cited.rstrip(".,;:)")
    if cited.startswith(RUNTIME) or "$" in cited:
        return None
    return re.sub(r"<[^<>]*>|\{[^{}]*\}", "*", cited)


def resolves(cited: str, payload: Path, held: set[str], rel: str = "") -> bool:
    glob = _normalise(cited)
    if glob is None or glob in held or glob in EXAMPLES or glob in CODE_NAMES.get(rel, ()):
        return True
    if glob.startswith("docs/superpowers/"):
        return True
    if "*" not in glob:
        return (payload / glob).exists()
    if glob.endswith("/"):
        glob += "**"
    return any(glob_match(glob, p.relative_to(payload).as_posix()) for p in payload.rglob("*"))


def unresolved(payload: Path, held: set[str], import_text: str) -> list[str]:
    """The paths and links no target holds. A listed stack directory is exempt from stack names, not from this: the
    target it is delivered to still has to hold what its files cite."""
    sites = stack_sites(import_text)[1]
    suffixless = _suffixless_path(suffixless_names(payload))
    found = []
    for path in payload_files(payload):
        rel = path.relative_to(payload).as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if at_site(sites, rel, line):
                continue
            # A path behind a variable, `$D/docs/x.md` or `${CLAUDE_PROJECT_DIR}/.claude/x.py`, is read as bare.
            bare = _VARIABLE_PREFIX.sub("", line)
            for match in (*_PATH.finditer(bare), *(suffixless.finditer(bare) if suffixless else ())):
                if not resolves(match.group(1), payload, held, rel):
                    found.append(f"{rel}:{number}: {match.group(1)}")
            if path.suffix != ".md":
                continue
            for match in _LINK.finditer(line):
                link = match.group(1) or match.group(2)
                if "://" in link or link.startswith("mailto:"):
                    continue
                target = (path.parent / link).resolve()
                inside = target.is_relative_to(payload.resolve())
                cited = target.relative_to(payload.resolve()).as_posix() if inside else link
                if not inside or not resolves(cited, payload, held):
                    found.append(f"{rel}:{number}: ({link})")
    return found


_COMMENT_LEAD = re.compile(r"^[ 	]*#+[ 	]?", re.MULTILINE)


def _collapsed(path: Path) -> str:
    """The file's text on one line, a script's comment markers dropped so a citation wrapped across them reads whole."""
    text = path.read_text(encoding="utf-8")
    if path.suffix != ".md":
        text = _COMMENT_LEAD.sub("", text)
    return " ".join(text.split())


def harness_local_headings(payload: Path) -> set[str]:
    """The four headings every target's `docs/harness-local.md` has, as the payload's contract fixes them."""
    text = (payload / "docs" / "harness-boundaries.md").read_text(encoding="utf-8")
    section = text.split("\n## Managed files", 1)[1].split("\n## ", 1)[0]
    return set(_LOCAL_HEADING.findall(section))


def missing_sections(payload: Path) -> list[str]:
    found = []
    for path in payload_files(payload):
        for cited, heading in _SECTION.findall(_collapsed(path)):
            target = payload / cited
            if cited == "docs/harness-local.md":
                headings = harness_local_headings(payload)
            elif not target.is_file():
                continue
            else:
                headings = {" ".join(h.split()) for h in _HEADING.findall(target.read_text(encoding="utf-8"))}
            if heading not in headings:
                found.append(f"{path.relative_to(payload).as_posix()}: {cited}, *{heading}*")
    return found


def _local_globs() -> list[str]:
    return [glob for config in sorted((ROOT / "targets").glob("*.config.json"))
            for glob in json.loads(config.read_text(encoding="utf-8")).get("local", [])]


def local_commands() -> set[str]:
    names = set()
    for glob in _local_globs():
        match = re.fullmatch(r"\.claude/commands/([\w-]+)\.md", glob)
        if match:
            names.add(match.group(1))
    return names


# Local files whose name and shape the payload defines, so a payload file naming one names its own contract.
PAYLOAD_DEFINED = {"local_commands.py"}


# What a script's name ends in, outside .claude/scripts/: a skill keeps its own, and a page beside it is no script.
SCRIPT_SUFFIXES = (".py", ".sh", ".ps1", ".mjs", ".cjs", ".js")


def local_scripts() -> set[str]:
    """The file names of the scripts a target keeps local, its suites aside: a payload file naming one names nothing.

    Every file under .claude/scripts/, and code anywhere else under .claude/, as frontend's
    .claude/skills/codebase-index/scripts/mcp-launch.mjs; a SKILL.md or a command page is not one."""
    names = set()
    for glob in _local_globs():
        name = glob.rsplit("/", 1)[-1]
        if "*" in glob or name.startswith("test_") or name in PAYLOAD_DEFINED:
            continue
        if glob.startswith(".claude/scripts/") or (glob.startswith(".claude/") and name.endswith(SCRIPT_SUFFIXES)):
            names.add(name)
    return names


def local_scripts_named(payload: Path, names: set[str], import_text: str) -> list[str]:
    _, sites = stack_sites(import_text)
    if not names:
        return []
    pattern = re.compile(r"(?<![\w.-])(" + "|".join(sorted(map(re.escape, names))) + r")(?![\w-])")
    found = []
    for path in payload_files(payload):
        rel = path.relative_to(payload).as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not at_site(sites, rel, line):
                found += [f"{rel}:{number}: {m.group(1)}" for m in pattern.finditer(line)]
    return found


def stack_names(payload: Path, import_text: str) -> list[str]:
    dirs, sites = stack_sites(import_text)
    found = []
    for path in payload_files(payload):
        rel = path.relative_to(payload).as_posix()
        if any(rel.startswith(d) for d in dirs):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not at_site(sites, rel, line):
                found += [f"{rel}:{number}: {m.group(0)}" for m in _STACK_NAME.finditer(line)]
    return found


def contract_sections_cited(payload: Path) -> list[str]:
    return [f"{p.relative_to(payload).as_posix()}: {m.group(0)}"
            for p in payload_files(payload) for m in _CONTRACT_SECTION.finditer(_collapsed(p))]


def local_commands_named(payload: Path, names: set[str]) -> list[str]:
    if not names:
        return []
    pattern = re.compile(r"(?<![\w/.-])/(" + "|".join(sorted(map(re.escape, names))) + r")(?![\w-])")
    return [f"{p.relative_to(payload).as_posix()}: /{m.group(1)}"
            for p in payload_files(payload) for m in pattern.finditer(p.read_text(encoding="utf-8"))]


def claude_sections_cited(payload: Path) -> list[str]:
    return [f"{p.relative_to(payload).as_posix()}: {m.group(0)}"
            for p in payload_files(payload)
            for m in (*_CLAUDE_SECTION.finditer(_collapsed(p)), *_CLAUDE_SECTION_FIRST.finditer(_collapsed(p)))]


class PayloadReferences(unittest.TestCase):
    def held(self) -> set[str]:
        return TARGET_HELD | _task_lists()

    def test_payload_cites_only_what_a_target_has(self) -> None:
        self.assertEqual(unresolved(PAYLOAD, self.held(), IMPORT.read_text(encoding="utf-8")), [])

    def test_cited_section_exists(self) -> None:
        self.assertEqual(missing_sections(PAYLOAD), [])

    def test_local_command_not_named(self) -> None:
        names = local_commands()
        self.assertIn("review-branch", names, "the local-command list stopped reading the target configs")
        self.assertEqual(local_commands_named(PAYLOAD, names), [])

    def test_claude_md_section_not_cited(self) -> None:
        self.assertEqual(claude_sections_cited(PAYLOAD), [])

    def test_local_script_not_named(self) -> None:
        names = local_scripts()
        self.assertIn("mutation-run.sh", names, "the local-script list stopped reading the target configs")
        self.assertIn("mcp-launch.mjs", names, "the local-script list reads only .claude/scripts/")
        self.assertNotIn("SKILL.md", names, "a skill's page is not a script")
        self.assertEqual(local_scripts_named(PAYLOAD, names, IMPORT.read_text(encoding="utf-8")), [])

    def test_the_declaration_module_a_target_lists_is_not_a_local_script(self) -> None:
        # Backend lists it under local, as README says a target does, and the payload's suites name it.
        self.assertIn(".claude/scripts/local_commands.py", _local_globs())
        self.assertNotIn("local_commands.py", local_scripts())

    def test_listed_stack_site_still_exists(self) -> None:
        self.assertEqual(stale_sites(PAYLOAD, IMPORT.read_text(encoding="utf-8")), [])

    def test_listed_stack_site_names_one_line(self) -> None:
        self.assertEqual(ambiguous_sites(PAYLOAD, IMPORT.read_text(encoding="utf-8")), [])

    def test_stack_name_only_at_a_listed_site(self) -> None:
        self.assertEqual(stack_names(PAYLOAD, IMPORT.read_text(encoding="utf-8")), [])

    def test_contract_section_number_not_cited(self) -> None:
        self.assertEqual(contract_sections_cited(PAYLOAD), [])

    def test_harness_local_headings_are_the_contracts_four(self) -> None:
        self.assertEqual(harness_local_headings(PAYLOAD), {"Documents", "Ship checks", "Residuals", "Review examples"})
        own = (ROOT / "docs" / "harness-local.md").read_text(encoding="utf-8").splitlines()
        held = {line.removeprefix("## ") for line in own if line.startswith("## ")}
        self.assertEqual(held, harness_local_headings(PAYLOAD), "this repository's own copy has other headings")


class PlantedCitations(unittest.TestCase):
    """Each check reports a citation planted in a scratch payload, and passes the shape beside it that resolves."""

    NO_STACK = "## Stack mentions left verbatim\n\n- none\n"

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.payload = Path(scratch.name)

    def plant(self, rel: str, text: str) -> None:
        path = self.payload / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_unresolved_path_and_link_are_reported(self) -> None:
        self.plant("docs/harness/real.md", "# Real\n")
        self.plant(
            ".github/gate/README.md",
            "\n".join([
                "Read `docs/harness/real.md` and `docs/harness-local.md`.",
                "Read `docs/gone.md`.",
                "See [the rule](../../docs/harness/real.md) and [a lost one](../../docs/lost.md).",
                "[ref]: ../../docs/also-lost.md",
                "An invented `docs/x.md` shows a case.",
            ]))
        self.assertEqual(
            unresolved(self.payload, TARGET_HELD, self.NO_STACK),
            [
                ".github/gate/README.md:2: docs/gone.md",
                ".github/gate/README.md:3: (../../docs/lost.md)",
                ".github/gate/README.md:4: (../../docs/also-lost.md)",
            ])

    def test_code_name_is_allowed_only_in_its_own_file(self) -> None:
        self.plant(".claude/scripts/sweep-slices.sh", "case $f in docs/lessons.md) ;; esac\n")
        self.plant(".claude/scripts/other.sh", "case $f in docs/lessons.md) ;; esac\n")
        self.assertEqual(
            unresolved(self.payload, TARGET_HELD, self.NO_STACK),
            [".claude/scripts/other.sh:1: docs/lessons.md"])

    def test_missing_section_is_reported_even_wrapped_in_a_comment(self) -> None:
        self.plant("docs/harness/real.md", "# Real\n\n## Present heading\n")
        self.plant(
            ".claude/hooks/guard.py",
            "\n".join([
                "# (`docs/harness/real.md`, *Present",
                "# heading*) and (`docs/harness/real.md`, *Absent",
                "# heading*)",
            ]))
        self.assertEqual(
            missing_sections(self.payload),
            [".claude/hooks/guard.py: docs/harness/real.md, *Absent heading*"])

    def test_harness_local_section_is_checked_against_the_contract(self) -> None:
        self.plant(
            "docs/harness-boundaries.md",
            "# Boundaries\n\n## Managed files\n\n- *Documents*: rows.\n- *Ship checks*: checks.\n")
        self.plant(
            ".claude/commands/ship.md",
            "The checks `docs/harness-local.md` *Ship checks* names, not `docs/harness-local.md` *Ship check*.\n")
        self.assertEqual(
            missing_sections(self.payload),
            [".claude/commands/ship.md: docs/harness-local.md, *Ship check*"])

    def test_stack_site_skips_its_line_and_no_other(self) -> None:
        self.plant(".claude/commands/pr.md", "Cite `docs/gone.md`.\nsecond Cite `docs/gone.md`.\n")
        self.plant("tools/x.md", "Cite `docs/gone.md`.\n")
        stack = "## Stack mentions left verbatim\n\n- `.claude/commands/pr.md#second` and `tools/`, backend's.\n"
        self.assertEqual(
            unresolved(self.payload, TARGET_HELD, stack),
            [".claude/commands/pr.md:1: docs/gone.md", "tools/x.md:1: docs/gone.md"])

    def test_stack_directory_still_has_its_citations_resolved(self) -> None:
        self.plant(
            ".github/output-gate/README.md",
            "MSBuild reads [the rule](../../docs/backend-only.md) and `docs/testing.md`.\n")
        stack = "## Stack mentions left verbatim\n\n- `.github/output-gate/`\n"
        self.assertEqual(stack_names(self.payload, stack), [])
        self.assertEqual(
            unresolved(self.payload, TARGET_HELD, stack),
            [
                ".github/output-gate/README.md:1: docs/testing.md",
                ".github/output-gate/README.md:1: (../../docs/backend-only.md)",
            ])

    def test_a_stack_site_anchor_on_two_lines_is_reported(self) -> None:
        # An anchor exempts every line carrying it, so one carried twice exempts a line nobody listed.
        stack = "## Stack mentions left verbatim\n\n- `.claude/commands/pr.md#.yaml`\n"
        self.plant(".claude/commands/pr.md", "MSBuild reads `.yaml`.\nA `.yaml` cites `docs/gone.md`.\n")
        self.assertEqual(ambiguous_sites(self.payload, stack), [".claude/commands/pr.md#.yaml: 2 lines"])

    def test_a_citation_behind_a_variable_is_resolved(self) -> None:
        # `$D/docs/x.md` and `${CLAUDE_PROJECT_DIR}/.claude/x.py` name the target's own files as much as bare ones.
        self.plant(
            ".claude/commands/pr.md",
            'Run `${CLAUDE_PROJECT_DIR}/.claude/hooks/gone.py` and read "$root/docs/gone.md".\n')
        self.assertEqual(
            unresolved(self.payload, TARGET_HELD, "## Stack mentions left verbatim\n"),
            [".claude/commands/pr.md:1: .claude/hooks/gone.py", ".claude/commands/pr.md:1: docs/gone.md"])

    def test_a_suffixless_script_is_read(self) -> None:
        # `cbx` is a bash script with no suffix; a citation in it is a citation.
        self.plant(".claude/skills/x/scripts/tool", "#!/usr/bin/env bash\n# See docs/gone.md.\n")
        self.plant(".claude/skills/x/scripts/DATA", "docs/gone.md is data with no interpreter line\n")
        self.assertEqual(
            unresolved(self.payload, TARGET_HELD, "## Stack mentions left verbatim\n"),
            [".claude/skills/x/scripts/tool:2: docs/gone.md"])

    def test_stack_site_survives_an_edit_above_it(self) -> None:
        stack = "## Stack mentions left verbatim\n\n- `.claude/commands/pr.md#second`\n"
        self.plant(".claude/commands/pr.md", "Cite `docs/gone.md`.\nsecond Cite `docs/gone.md`.\n")
        self.assertEqual(unresolved(self.payload, TARGET_HELD, stack), [".claude/commands/pr.md:1: docs/gone.md"])
        self.plant(
            ".claude/commands/pr.md",
            "A new line.\nAnd another.\nCite `docs/gone.md`.\nsecond Cite `docs/gone.md`.\n")
        self.assertEqual(unresolved(self.payload, TARGET_HELD, stack), [".claude/commands/pr.md:3: docs/gone.md"])

    def test_stale_site_is_reported(self) -> None:
        self.plant(".claude/commands/pr.md", "Nothing here names the anchor.\n")
        stack = "## Stack mentions left verbatim\n\n- `.claude/commands/pr.md#MSBuild`, `.claude/commands/gone.md#x`\n"
        self.assertEqual(
            stale_sites(self.payload, stack),
            [".claude/commands/gone.md#x", ".claude/commands/pr.md#MSBuild"])

    def test_local_script_is_reported_off_a_stack_site(self) -> None:
        self.plant(".claude/scripts/drop.sh", "# reports mutation-run.sh wrote\n# and dotnet-test.sh\n")
        stack = "## Stack mentions left verbatim\n\n- `.claude/scripts/drop.sh#dotnet-test.sh`\n"
        self.assertEqual(
            local_scripts_named(self.payload, {"mutation-run.sh", "dotnet-test.sh"}, stack),
            [".claude/scripts/drop.sh:1: mutation-run.sh"])

    def test_stack_name_is_reported_off_a_stack_site(self) -> None:
        self.plant(".claude/commands/pr.md", "State the dotnet test result.\nGlob Platform.slnx.\n")
        self.plant(".github/output-gate/README.md", "MSBuild and Roslyn.\n")
        stack = "## Stack mentions left verbatim\n\n- `.claude/commands/pr.md#slnx`\n- `.github/output-gate/`\n"
        self.assertEqual(stack_names(self.payload, stack), [".claude/commands/pr.md:1: dotnet"])

    def test_contract_section_number_is_reported(self) -> None:
        self.plant(
            ".claude/commands/pr.md",
            "as the contract's\n\u00a76 asks, and \u00a76's bullet; the spec's \u00a73 is not.\n")
        self.assertEqual(
            contract_sections_cited(self.payload),
            [".claude/commands/pr.md: contract's \u00a76", ".claude/commands/pr.md: \u00a76's bullet"])

    def test_local_command_is_reported_but_not_its_path(self) -> None:
        self.plant(".claude/commands/ship.md", "Run `/validate-blueprint` per docs/commands/validate-blueprint.md.\n")
        self.assertEqual(
            local_commands_named(self.payload, {"validate-blueprint"}),
            [".claude/commands/ship.md: /validate-blueprint"])

    def test_claude_md_section_is_reported_bare_or_linked(self) -> None:
        self.plant(
            ".github/gate/README.md",
            "\n".join([
                "`CLAUDE.md`'s *Style* and [`CLAUDE.md`](../../CLAUDE.md)'s *Plans* rule;",
                "`CLAUDE.md` carries the pointer.",
            ]))
        self.assertEqual(
            claude_sections_cited(self.payload),
            [
                ".github/gate/README.md: `CLAUDE.md`'s *Style*",
                ".github/gate/README.md: `CLAUDE.md`](../../CLAUDE.md)'s *Plans*",
            ])

    def test_claude_md_section_named_first_is_reported_unless_backends(self) -> None:
        self.plant(
            ".github/gate/README.md",
            "\n".join([
                "The *Style* section of `CLAUDE.md` holds it; the *Old* section of backend's `CLAUDE.md` did.",
                "The *Plans* section of that `CLAUDE.md` was backend's.",
            ]))
        self.assertEqual(
            claude_sections_cited(self.payload),
            [
                ".github/gate/README.md: *Style* section of `CLAUDE.md",
            ])

    def test_suffixless_file_is_reported_in_the_wrong_directory(self) -> None:
        self.plant(".claude/skills/index/scripts/cbx", "#!/bin/sh\n")
        self.plant(
            ".github/gate/README.md",
            "\n".join([
                "Run `.claude/skills/index/scripts/cbx` first.",
                "Run `.claude/scripts/cbx` first.",
                "Read `.claude/scripts/cbx.sh`.",
            ]))
        self.assertEqual(
            unresolved(self.payload, set(), self.NO_STACK),
            [
                ".github/gate/README.md:2: .claude/scripts/cbx",
                ".github/gate/README.md:3: .claude/scripts/cbx.sh",
            ])


if __name__ == "__main__":
    unittest.main()
