"""Which `.claude/scripts` tests a change reaches, for `shard-harness-suite.py --selective`.

`docs/harness-boundaries.md`, *The suite's shard runner*, holds the argument: a changed path this cannot place selects
the whole suite, which the runner cuts to its bound, and CI runs the whole suite whatever a local run selected.
"""

import fnmatch
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[1]
BASE = "origin/main"
# Placed by the keys a change moves, since most suites read some one of them.
CONFIG = ".harness/config.json"

# The module a target keeps beside the suites under `local`, which only some targets have.
LOCAL_MODULE = "local_commands"

# A change to one of these selects the whole suite: every suite imports the first, a target's module pins classes for
# the runner, declares its commands to the suites and names its suites' listings, and the last two decide what runs.
WHOLE = frozenset({
    ".claude/scripts/review_helpers.py",
    f".claude/scripts/{LOCAL_MODULE}.py",
    ".claude/scripts/shard-harness-suite.py",
    ".claude/scripts/suite_select.py",
})

# The tests that read a tree by listing it rather than by naming its files, so no name in them selects them. Each
# pattern is a repository path, `*` within one segment and `**` across any; each selector a module or `module.Class`.
# `test_suite_select.py` fails on a module whose listing, in a spelling its pattern knows, no row names. These rows are
# the payload's; a suite only a target has is named in that target's module, below.
PAYLOAD_TREE_READERS = (
    ("*", ("test_git_argv_guard.TheListsTheGuardReads",)),
    (
        "**",
        (
            "test_harness_denies.TheBaseDeniesAnEditOfTheGitDirectoryAlone",
            "test_harness_denies.TheRepositoryTracksNoSymbolicLink",
            "test_harness_legs.WhatTheDecisionLooksAtTests",
            "test_sweep_slices.TheCheckout",
            "test_sweep_slices.TheCheckoutReadsEachFileOnce")),
    (
        ".claude/scripts/test_*.py",
        ("test_suite_select.TheTablesNameWhatTheSuitesHold", "test_suite_side.WhatTestsWindowsStaysThere")),
    ("**/test_*.py", ("test_ci_suites",)),
    (".github/workflows/*", ("test_ci_suites",)),
    ("**/.gitignore", ("test_root_ignore_covers_nested",)),
    ("**/*.py", ("test_python_hygiene", "test_ship_sync.TheSyncRow")),
    (
        ".claude/commands/*.md",
        (
            "test_command_grants",
            "test_command_runbooks.EachSplitCommandHasBothHalves",
            "test_gh_pr_create.TheCommandsOpenThroughTheHelper",
            "test_grants_name_existing_helpers",
            "test_harness_denies.TheBaseDeniesAnEditOfTheGitDirectoryAlone",
            "test_pr_helpers.NoCommandReadsAPullRequestFeedUnfiltered",
            "test_ship_landing_method.TheGrantAndTheInvocationAgree",
        )),
    (".claude/agents/*.md", ("test_command_grants",)),
    ("docs/commands/*.md", ("test_command_runbooks.EachSplitCommandHasBothHalves",)),
    (
        ".claude/scripts/*.sh",
        (
            "test_git_rebase_onto_main.TheArgumentGuardsEachHaveTheirOwnCase",
            "test_gh_limit.TheShellReadsTheSame",
            "test_here_string_band",
            "test_private_names.EveryWriterRefusesTheName",
            "test_step6_reads.EveryHelperOfStep6")),
    (
        ".claude/scripts/pr-*.sh",
        (
            "test_pr_helpers.NoCommandReadsAPullRequestFeedUnfiltered",
            "test_pr_helpers.AStalledGhReadEndsAtTheBound")),
    (".claude/hooks/*.sh", ("test_here_string_band",)),
    (".claude/hooks/*", ("test_run_guard",)),
    (".claude/scripts/**", ("test_pr_helpers.NoHelperNeedsBash4",)),
    (".claude/hooks/**", ("test_pr_helpers.NoHelperNeedsBash4",)),
    (".claude/skills/**", ("test_pr_helpers.NoHelperNeedsBash4",)),
    (".claude/**/*.sh", ("test_pick_python.NoOtherCopy",)),
    (".claude/**/*.ps1", ("test_pick_python.NoOtherCopy",)),
    (".claude/**/cbx", ("test_pick_python.NoOtherCopy",)),
    (
        ".claude/skills/codebase-index/**/*.md",
        ("test_cbx.CbxWrapper", "test_index_query_hint.TheSkillAgrees", "test_index_skill_examples")),
)


def local_tree_readers(name=LOCAL_MODULE):
    """The target's own rows, `TREE_READERS` in its module, in the payload's shape; none where it keeps neither.

    A managed row naming a suite only one target has fails in every other. A misshapen declaration is refused, and a
    module whose own import fails is raised, since a row that silently stopped applying reads like one that works.
    """
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name:
            raise
        return ()
    rows = getattr(module, "TREE_READERS", ())
    if not isinstance(rows, tuple) or not all(
            isinstance(row, tuple) and len(row) == 2 and isinstance(row[0], str) and row[0]
            and isinstance(row[1], tuple) and row[1]
            and all(isinstance(selector, str) and selector.startswith("test_") for selector in row[1])
            for row in rows):
        raise TypeError(f"TREE_READERS must be a tuple of (pattern, (selector, ...)) rows, not {rows!r}")
    return rows


TREE_READERS = PAYLOAD_TREE_READERS + local_tree_readers()

CODE_SUFFIXES = (".py", ".sh", ".ps1")


def matches(pattern, path):
    """Whether repository path `path` matches `pattern`, segment by segment, `**` spanning any number of them."""
    def walk(parts, pieces):
        if not parts:
            return not pieces
        head, rest = parts[0], parts[1:]
        if head == "**":
            return any(walk(rest, pieces[n:]) for n in range(len(pieces) + 1))
        return bool(pieces) and fnmatch.fnmatchcase(pieces[0], head) and walk(rest, pieces[1:])
    return walk(pattern.split("/"), path.split("/"))


def _git(root, *args, env=None):
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            check=False)
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def changed(root=ROOT, base=BASE):
    """What the checkout holds that `base` does not: its commits, its edits and its untracked files; None if unread."""
    fork = _git(root, "merge-base", base, "HEAD")
    if fork is None:
        return None
    tracked = _git(root, "diff", "--name-only", "--no-renames", "-z", fork.strip())
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    if tracked is None or untracked is None:
        return None
    return sorted({path for path in (tracked + untracked).split("\0") if path})


def standing(root=ROOT, base=BASE):
    """The `tree` the checkout's files make, edits and untracked files included, and its `fork` off `base`, or None.

    The checkout's own index is left alone. No commit names the objects written, so git's clean-up takes them in about
    two weeks, and until then a later run can be compared with this tree.
    """
    fork = _git(root, "merge-base", base, "HEAD")
    index = _git(root, "rev-parse", "--path-format=absolute", "--git-path", "index")
    if fork is None or index is None:
        return None
    with tempfile.TemporaryDirectory(prefix="suite-select-") as temp:
        copy = Path(temp) / "index"
        try:
            # Its mtime too, by which git knows an entry to read again: an edit of the same size in the same tick.
            shutil.copy2(index.rstrip("\n"), copy)
        except OSError:
            return None
        env = {**os.environ, "GIT_INDEX_FILE": str(copy)}
        if _git(root, "add", "--all", env=env) is None:
            return None
        tree = _git(root, "write-tree", env=env)
    return tree and {"tree": tree.strip(), "fork": fork.strip()}


def since(tree, now, root=ROOT):
    """The paths that differ between two trees `standing` named; None where git no longer holds the older."""
    found = _git(root, "diff-tree", "-r", "--name-only", "--no-renames", "-z", tree, now)
    return None if found is None else sorted(path for path in found.split("\0") if path)


# What an earlier run has to share with this one for its green to say anything here. The fork is among them, since a
# selection leaves out what the change against it did not reach.
SAME = ("repository", "branch", "fork", "host", "python")


def last_green(runs, now, modes):
    """The newest of `runs`, oldest first, that passed in one of `modes` and whose tree no later run failed on.

    A selection may leave out what a whole run failed on, so after that red its green counts only once a whole one has
    passed.
    """
    greens, broken = [], False
    for run in runs:
        tree, mode = run.get("tree"), str(run.get("mode")).partition(" ")[0]
        if not tree or any(run.get(key) != now[key] for key in SAME):
            continue
        if run.get("exit") != 0:
            greens = [green for green in greens if green["tree"] != tree]
            broken = broken or mode == "whole"
            continue
        broken = broken and mode != "whole"
        if mode in modes and not broken:
            greens.append(run)
    return greens[-1] if greens else None


def config_keys(root=ROOT, base=BASE, tree=None):
    """The top-level keys of `CONFIG` that differ from `tree`, or with none from the fork off `base`; None where either
    side is no object."""
    fork = _git(root, "merge-base", base, "HEAD") if tree is None else tree
    was = None if fork is None else _git(root, "show", f"{fork.strip()}:{CONFIG}")
    try:
        was, now = json.loads(was or ""), json.loads((Path(root) / CONFIG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(was, dict) or not isinstance(now, dict):
        return None
    return {key for key in was.keys() | now.keys() if key not in was or key not in now or was[key] != now[key]}


def _legs():
    """`harness-legs.py`, whose reach is what the suites may read; its name is not an importable module's."""
    spec = importlib.util.spec_from_file_location("harness_legs", SCRIPTS / "harness-legs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _names(text, path):
    """Whether `text` names `path`: its file name, or a Python module's own name as a word."""
    name = path.rsplit("/", 1)[-1]
    if name in text:
        return True
    return name.endswith(".py") and re.search(rf"\b{re.escape(name[:-3])}\b", text) is not None


def _names_key(text, key):
    """Whether `text` names a config key: quoted, as Python reads one, or after a dot, as jq does."""
    return re.search(rf"""["']{re.escape(key)}["']|\.{re.escape(key)}\b""", text) is not None


def _is_code(root, path):
    if path.endswith(CODE_SUFFIXES):
        return True
    try:
        with open(Path(root) / path, "rb") as handle:
            return handle.read(2) == b"#!"
    except OSError:
        return False


def sources(root, code):
    """Each of `code`'s paths to its text, leaving out one that cannot be read."""
    texts = {}
    for path in code:
        try:
            texts[path] = (Path(root) / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return texts


def callers(paths, texts):
    """`paths` and every code file in `texts` that names one: what runs them, one step out.

    One step, not the closure: helpers name each other in messages and comments as well as in calls, and the closure
    of a helper reached most of `.claude/` in four steps. A change that breaks a caller's caller is CI's to find.
    """
    return set(paths) | {path for path, text in texts.items() if any(_names(text, target) for target in paths)}


def _listers(path):
    return {selector for pattern, readers in TREE_READERS if matches(pattern, path) for selector in readers}


def _suite(path, modules):
    """The module `path` is, where it is one of these suites."""
    stem = path.rsplit("/", 1)[-1].removesuffix(".py")
    return stem if path == f".claude/scripts/{stem}.py" and stem.startswith("test_") and stem in modules else None


def outside_suites(root=ROOT):
    """Each suite of the target's own that stands outside `.claude/`, to its source, those `sync_pr.py` runs from the
    checkout and a new one git does not track yet; none where the config or the listing cannot be read."""
    read = _legs().reach(Path(root))
    listed = _git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "*test_*.py")
    if read is None or listed is None:
        return {}
    from sync_pr import folded
    return sources(
        root,
        [path for path in listed.split("\0")
         if fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], "test_*.py")
         and not path.lower().startswith((".claude/", "payload/")) and folded(read[1], path)])


def outside(paths, suites, root=ROOT):
    """`{path: the suites of `suites` that test it}`: those under its own top directory that are it, name it or name a
    code file there that does. A path none of them tests has no entry."""
    found = {}
    for path in paths or ():
        top, nested, _ = path.partition("/")
        beside = {suite: text for suite, text in suites.items() if nested and suite.startswith(f"{top}/")}
        if path in beside:
            found[path] = {path}
        elif beside:
            listed = _git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", top) or ""
            code = [each for each in listed.split("\0") if each and each not in beside and _is_code(root, each)]
            reached = callers([path], sources(root, code))
            if hits := {suite for suite, text in beside.items() if any(_names(text, target) for target in reached)}:
                found[path] = hits
    return found


def near(paths, modules, keys=None):
    """The selectors closest to the change, which a run past the bound keeps: a changed suite, the listers of a path,
    and the modules that name it, or for `CONFIG` a key of `keys`, with no step through the code between."""
    found = set()
    for path in paths:
        found |= _listers(path)
        if own := _suite(path, modules):
            found.add(own)
            continue
        naming = {module for module, text in modules.items() if _names(text, path)}
        if path == CONFIG and keys is not None:
            for key in keys:
                found |= {module for module, text in modules.items() if _names_key(text, key)} or naming
        else:
            found |= naming
    return found


def own(paths):
    """The names of the suites that are a changed path, or are named for one."""
    stems = {path.rsplit("/", 1)[-1].partition(".")[0].replace("-", "_") for path in paths}
    return stems | {f"test_{stem}" for stem in stems}


def select(paths, modules, root=ROOT, reach=None, code=None, keys=None, placed=()):
    """`(selectors, why)`: the modules and classes `paths` reach, or None and the reason the whole suite runs.

    `modules` maps each test module to its source; `placed` holds the paths suites elsewhere test. A path outside the
    reach is never unplaced; one inside it that nothing names or lists, or a key of `keys` nobody names, selects all.
    """
    if paths is None:
        return None, f"the change against {BASE} could not be read"
    if not paths:
        return None, f"nothing differs from {BASE}"
    whole = sorted(set(paths) & WHOLE)
    if whole:
        return None, f"{whole[0]} is read by every suite"
    if reach is None:
        legs = _legs()
        read = legs.reach(Path(root))
        if read is None:
            return None, "the reach could not be read from .harness/"
        reach = lambda path: legs.reaches(path, *read)  # noqa: E731
    if code is None:
        listed = _git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", ".claude")
        if listed is None:
            return None, "the harness's own files could not be listed"
        code = [path for path in listed.split("\0") if path and not path.rsplit("/", 1)[-1].startswith("test_")
                and _is_code(root, path)]
    texts = sources(root, code)

    selectors = set()
    for path in paths:
        listed = _listers(path)
        if suite := _suite(path, modules):
            # A suite may be another's helper, so the modules that import it are reached too.
            selectors |= listed | {suite} | {module for module, text in modules.items() if _names(text, path)}
            continue
        if path == CONFIG and keys is not None:
            for key in sorted(keys):
                readers = [each for each, text in texts.items() if _names_key(text, key)]
                by_key = {module for module, text in modules.items()
                          if _names_key(text, key) or any(_names(text, reader) for reader in readers)}
                if not by_key:
                    return None, f"no suite names the key {key!r} of {path}, or anything that reads it"
                selectors |= by_key
            selectors |= listed
            continue
        reached = callers([path], texts)
        named = {module for module, text in modules.items() if any(_names(text, target) for target in reached)}
        # A suite listing every path, or every root path, reads each one's name and not what it says, so its
        # selection places nothing.
        placing = {selector for pattern, readers in TREE_READERS
                   if pattern not in ("*", "**") and matches(pattern, path) for selector in readers}
        if not placing and not named and path not in placed and reach(path):
            return None, f"no suite names {path}, or anything that runs it"
        selectors |= listed | named
    return selectors, None


def chosen(test_id, selectors):
    """Whether `selectors` hold `test_id`: by its module, by its class, or as a module that failed to import."""
    module, _, rest = test_id.partition(".")
    cls = rest.rpartition(".")[0]
    return module in selectors or f"{module}.{cls}" in selectors or not module.startswith("test_")
