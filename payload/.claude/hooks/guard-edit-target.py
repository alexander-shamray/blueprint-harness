#!/usr/bin/env python3
"""Judge an edit target by the file it resolves to, not by the path it spells.

A link inside an allowed tree is a write no path deny sees, so a target not the file it spells is refused. An unentered
worktree is judged by the target's denies, and the home's keys and control files by name (*The edit-target guard*)."""

import functools
import importlib.util
import json
import os
import re
import sys
import traceback
import types
import unicodedata
import xml.etree.ElementTree as ElementTree

# The tools that write a file. `MultiEdit` is listed although this repository's
# harness does not surface it: the matcher in `.claude/settings.json` is a
# regular expression over the tool name, so a tool registered later arrives
# here judged rather than unjudged.
EDITING_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")

# Where each of those carries its target. `Edit` and `Write` use `file_path`;
# `NotebookEdit` uses `notebook_path`. Both are read, and a matched call
# carrying neither is refused rather than waved through — a write whose target
# this file cannot see is one it has established nothing about.
PATH_KEYS = ("file_path", "notebook_path")


def path_grammar():
    """`path_grammar.py` beside this file, which names a path on another machine; compiled, so no bytecode is left."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "path_grammar.py")
    module = types.ModuleType("path_grammar")
    module.__file__ = path
    with open(path, encoding="utf-8") as handle:
        exec(compile(handle.read(), path, "exec"), module.__dict__)
    return module


def _loaded_grammar():
    """The grammar, or `None` and why: a sibling broken mid-edit must reach main()'s refusal, not crash the import."""
    try:
        return path_grammar(), None
    except Exception:  # noqa: BLE001
        return None, traceback.format_exc()


GRAMMAR, GRAMMAR_FAILURE = _loaded_grammar()


GIT_GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "git_argv_guard.py")

# The shape of the names a build loads from above a checkout, which `GIT_GUARD`
# lists; read only when that list cannot be, so the guard fails closed.
BUILD_SHAPE = re.compile(
    r"(?i)^(?:directory\.(?:build|solution|packages)\..+|nuget\.config|global\.json)$")

# Windows' other alphabet, which a permission rule does not read: `\\?\`, `\\.\`
# and the NT prefix `\??\` skip a matcher's normalisation, and `\\server\share`
# reaches the local disk through `\\localhost\C$`. The family is refused, not
# resolved, since a hook cannot hand the matcher the plain spelling; the caller
# exempts a checkout on a share. Windows only: `//x` on POSIX is ordinary.
def alternate_alphabet(path):
    """Whether `path` is spelled in Windows' non-drive path grammar."""
    return GRAMMAR.other_grammar(path)


def case_insensitive(path):
    """Whether `path`'s filesystem resolves a differently-cased spelling to it.

    A component is case-flipped, deepest first, and both spellings are
    `stat`ed (`docs/harness-boundaries.md`, *Edit guard path resolution*).
    """
    normalised = os.path.normpath(path)
    parts = normalised.split(os.sep)
    for index in range(len(parts) - 1, -1, -1):
        flipped = parts[index].swapcase()
        if flipped == parts[index]:
            continue
        other = os.sep.join(parts[:index] + [flipped] + parts[index + 1:])
        try:
            here = os.stat(normalised)
            there = os.stat(other)
        except OSError:
            return False
        return (here.st_dev, here.st_ino) == (there.st_dev, there.st_ino)
    return os.name == "nt"


def form_insensitive(path):
    """Whether the filesystem resolves NFC and NFD spellings to one file.

    The twin of `case_insensitive`; why composing is not unconditional:
    `docs/harness-boundaries.md`, *Normalisation, residuals and the sweeps*.
    """
    normalised = os.path.normpath(path)
    parts = normalised.split(os.sep)
    for index in range(len(parts) - 1, -1, -1):
        part = parts[index]
        other = unicodedata.normalize(
            "NFD" if unicodedata.is_normalized("NFC", part) else "NFC", part)
        if other == part:
            continue
        candidate = os.sep.join(parts[:index] + [other] + parts[index + 1:])
        try:
            here = os.stat(normalised)
            there = os.stat(candidate)
        except OSError:
            return False
        return (here.st_dev, here.st_ino) == (there.st_dev, there.st_ino)
    return False


def traits_of(path):
    """What this path's filesystem treats as one name: (case, normalisation)."""
    return (case_insensitive(path), form_insensitive(path))


def key(path, traits):
    """One comparable spelling of `path`, under its filesystem's equivalences.

    Both halves are asked of the mount, not assumed:
    `docs/harness-boundaries.md`, *Normalisation, residuals and the sweeps*.
    """
    folded, composed = traits
    spelling = os.path.normcase(os.path.normpath(path))
    if composed:
        spelling = unicodedata.normalize("NFC", spelling)
    return spelling.lower() if folded else spelling


def same(left, right, traits):
    """Whether two absolute paths name the same place."""
    return key(left, traits) == key(right, traits)


def under(child, parent, traits):
    """Whether `child` is `parent` or sits beneath it, lexically."""
    child = key(child, traits)
    parent = key(parent, traits)
    if child == parent:
        return True
    if not parent.endswith(os.sep):
        parent += os.sep
    return child.startswith(parent)


def below(child, parent):
    """The part of `child` beneath `parent`, in `child`'s own spelling.

    Counted rather than compared, where `under` holds: `os.path.relpath`
    folds case on Windows alone, and elsewhere climbs out of a cased root.
    """
    parts = [part for part in os.path.normpath(child).split(os.sep) if part]
    depth = len([part for part in os.path.normpath(parent).split(os.sep) if part])
    return os.path.join(*parts[depth:]) if parts[depth:] else os.curdir


def checkout_root(path):
    """The nearest ancestor of `path` holding a `.git`, or `None`.

    A worktree's `.git` is a file, so any entry counts; why an anchor is a root:
    `docs/harness-boundaries.md`, *Edit guard path resolution*.
    """
    current = os.path.abspath(path)
    while True:
        if os.path.exists(os.path.join(current, ".git")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def verified_gitdir(root):
    """The admin directory `root`'s `.git` file names, once git's backlink agrees.

    `None` for a main checkout and for a `.git` file not pointed back at. A
    relative pointer is read against its own file's directory, as git does.
    """
    marker = os.path.join(root, ".git")
    if not os.path.isfile(marker):
        return None
    try:
        with open(marker, encoding="utf-8") as handle:
            text = handle.read().strip()
        if not text.startswith("gitdir:"):
            return None
        spelled = text.split(":", 1)[1].strip()
        pointer = os.path.join(root, spelled)
        if any(GRAMMAR.foreign(place, root, os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR"))
               for place in (spelled, pointer)):
            return None
        gitdir = os.path.realpath(pointer)
        with open(os.path.join(gitdir, "gitdir"), encoding="utf-8") as handle:
            named = handle.read().strip()
        backlink = os.path.join(gitdir, named)
    except (OSError, ValueError):
        return None
    if any(GRAMMAR.foreign(place, root, os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR"))
           for place in (named, backlink)):
        return None
    if os.path.normcase(os.path.realpath(backlink)) != os.path.normcase(
            os.path.realpath(marker)):
        return None
    return gitdir


def linked_worktree(path, checkouts):
    """`path`'s checkout root, when it is a worktree of an anchor's repository.

    Read from `.git`, since no hook on every write can run git. An anchor reached
    by a link is that anchor; another repository's protections are not judged.
    """
    root = checkout_root(path)
    if root is None:
        return None
    main = os.path.join(root, ".git")
    gitdir = os.path.realpath(main) if os.path.isdir(main) else verified_gitdir(root)
    if gitdir is None or any(same(os.path.realpath(root), real_root, traits)
                             for _, real_root, traits in checkouts):
        return None
    for spelled_root, real_root, traits in checkouts:
        for base in (spelled_root, real_root):
            common = common_git_dir(base)
            if under(gitdir, os.path.join(base, ".git"), traits) or (
                    common is not None and under(gitdir, common, traits)):
                return root
    return None


def common_git_dir(root):
    """The repository's `.git` directory behind checkout `root`, or `None`.

    A linked worktree names it in its admin directory's `commondir`, read only
    once git's backlink agrees, so a session in one still knows its siblings.
    """
    marker = os.path.join(root, ".git")
    if os.path.isdir(marker):
        return os.path.realpath(marker)
    gitdir = verified_gitdir(root)
    if gitdir is None:
        return None
    try:
        with open(os.path.join(gitdir, "commondir"), encoding="utf-8") as handle:
            spelled = handle.read().strip()
        pointer = os.path.join(gitdir, spelled)
        if any(GRAMMAR.foreign(place, gitdir, os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR"))
               for place in (spelled, pointer)):
            return None
        common = os.path.realpath(pointer)
    except (OSError, ValueError):
        return None
    return common if os.path.isdir(common) else None


def left_main_checkout(cwd, path):
    """The checkout holding `path`, when `cwd` stands in a linked worktree of it.

    `None` for a path in the worktree itself, and for one in any other checkout:
    a sibling's own `.git` holds it first, and it is judged as a sibling.
    """
    standing = checkout_root(cwd)
    gitdir = verified_gitdir(standing) if standing is not None else None
    owner = checkout_root(path)
    if gitdir is None or owner is None or under(path, standing, traits_of(standing)):
        return None
    marker = os.path.join(owner, ".git")
    if not os.path.isdir(marker) or not under(gitdir, os.path.realpath(marker), traits_of(owner)):
        return None
    return owner


@functools.lru_cache(maxsize=1)
def git_guard():
    """`git_argv_guard.py`, the git guard's body; it owns the denies and the home's names."""
    spec = importlib.util.spec_from_file_location("git_argv_guard", GIT_GUARD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def protected_in_worktree(path, root):
    """Which `Edit(...)` deny of this target holds `path` beneath `root`, or `None`.

    Asked of `git_argv_guard.py`, which owns reading them. A deny list that
    cannot be read names itself, so the write is refused rather than admitted.
    """
    try:
        relative = os.path.relpath(path, root)
    except ValueError:
        return None
    try:
        return git_guard().denied_path(relative)
    except (OSError, ValueError, TypeError, AttributeError):
        return "this target's deny list, which cannot be read"


def home_offence(spelled, lexical, resolved, cwd=None):
    """The reason to refuse a target the home protects, or `None`.

    Asked whatever checkout holds it; spelling and resolution are both judged.
    Only `~/.claude`'s first component is control. Unreadable names refuse.
    """
    home = os.path.abspath(os.path.expanduser("~"))
    traits = traits_of(home)

    def named(name):
        return name.lower() if traits[0] else name

    for path in (lexical, resolved):
        for root in (home, os.path.realpath(home)):
            if not under(path, root, traits) or same(path, root, traits):
                continue
            # Counted, as `under` folds: `relpath` climbs out of a home typed in another case on a folding POSIX mount.
            parts = below(path, root).replace("\\", "/").split("/")
            try:
                place = git_guard().home_place([named(part) for part in parts])
            except (OSError, ValueError, TypeError, AttributeError):
                return (
                    f"guard-edit-target: {spelled} is under the home directory, "
                    "and the names that guard it cannot be read from "
                    f"{GIT_GUARD} (docs/harness-boundaries.md)."
                )
            if place == "login":
                return (
                    f"guard-edit-target: {spelled} resolves to {resolved}, "
                    "a key, a shell profile, git's or npm's own configuration, what "
                    "Python starts with or picks, or what Windows runs at sign-in, below the home: what runs at "
                    "login, under every session, which "
                    "no checkout's rules own (docs/harness-boundaries.md)."
                )
            if place == "control":
                return (
                    f"guard-edit-target: {spelled} resolves to {resolved}, "
                    f"inside the harness's own control surface: `{parts[1] if len(parts) > 1 else parts[0]}` "
                    "applies to every project, and a change to it is the "
                    "owner's to run (docs/harness-boundaries.md)."
                )
    try:
        moved = next((label for path in (lexical, resolved)
                      if (label := git_guard().moved_config(path, cwd))), None)
    except (OSError, ValueError, TypeError, AttributeError):
        npm = [value for name, value in os.environ.items() if name.lower() == "npm_config_userconfig"]
        if not (os.environ.get("XDG_CONFIG_HOME") and any(
                os.path.normcase(path).replace("\\", "/").lower().endswith("/git/config")
                for path in (lexical, resolved))) and not any(
                    value and os.path.basename(path).lower() == os.path.basename(value).lower()
                    for value in npm for path in (lexical, resolved)):
            return None
        return (
            f"guard-edit-target: {spelled} may be git's or npm's configuration "
            "where `$XDG_CONFIG_HOME` or `$NPM_CONFIG_USERCONFIG` moves it, and "
            f"the names that guard it cannot be read from {GIT_GUARD} "
            "(docs/harness-boundaries.md)."
        )
    if moved:
        return (
            f"guard-edit-target: {spelled} resolves to {resolved}, git's or "
            f"npm's own configuration at `{moved}`: what runs at "
            "login, under every session, which no checkout's rules own "
            "(docs/harness-boundaries.md)."
        )
    try:
        named = next((label for path in (lexical, resolved)
                      if (label := git_guard().registry_target(path))), None)
    except (OSError, ValueError, TypeError, AttributeError):
        return (
            f"guard-edit-target: {spelled} may be a place Windows' registry "
            "names outside the home, and the names that guard it cannot be "
            f"read from {GIT_GUARD} (docs/harness-boundaries.md)."
        )
    if named:
        return (
            f"guard-edit-target: {spelled} resolves to {resolved}, in `{named}`, "
            "a PowerShell profile tree, a Startup folder or a Python install "
            "the registry names outside the home: what Python starts with or "
            "picks, or what Windows runs at sign-in, which no checkout's rules "
            "own (docs/harness-boundaries.md)."
        )
    return None


def anchors(event):
    """The checkouts this guard is standing in: spelling, resolution, traits.

    `CLAUDE_PROJECT_DIR`, the event's `cwd` and this file's checkout; why
    all must agree: `docs/harness-boundaries.md`, *Edit guard path resolution*.
    """
    here = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    cwd = event.get("cwd")
    roots = [
        os.environ.get("CLAUDE_PROJECT_DIR"),
        checkout_root(cwd) if isinstance(cwd, str) and cwd else None,
        here,
    ]
    found = []
    for path in roots:
        if not path or not isinstance(path, str):
            continue
        spelled = os.path.abspath(path)
        traits = traits_of(spelled)
        if any(same(spelled, seen, traits) for seen, _, _ in found):
            continue
        found.append((spelled, os.path.realpath(path), traits))
    return found


def offence(event):
    """The reason to refuse this call, or `None` to let it through."""
    tool = event.get("tool_name")
    if tool not in EDITING_TOOLS:
        return None

    # A `tool_input` that is not an object is refused like one carrying no
    # path: either way this file cannot see where the write lands. The loop
    # variable is `name`, not `key`, which is a function in this module.
    tool_input = event.get("tool_input")
    spellings = []
    if isinstance(tool_input, dict):
        for name in PATH_KEYS:
            value = tool_input.get(name)
            if isinstance(value, str) and value:
                spellings.append(value)
    if not spellings:
        return (
            f"guard-edit-target: {tool} carries no file path this guard can "
            "read, so nothing has been established about where it writes. "
            "Refusing rather than waving it through."
        )
    # Every key carried is judged, since the one read first need not be the
    # one the tool writes through.
    for spelled in spellings:
        reason = target_offence(event, spelled)
        if reason is not None:
            return reason
    return None


def target_offence(event, spelled):
    """The reason to refuse a write to `spelled`, or `None`."""
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        cwd = os.getcwd()

    checkouts = anchors(event)
    # The exemption is per anchor and per target: a `\\`-spelled checkout
    # licenses only a target it contains, because `\\?\UNC\server\share\repo\…`
    # is not lexically under `\\server\share\repo`, so the anchor loop would
    # skip it and the fall-through would admit it.
    if alternate_alphabet(spelled):
        joined = (spelled if os.path.isabs(spelled)
                  else os.path.join(cwd, spelled))
        placed = os.path.normpath(os.path.abspath(joined))
        if not any(alternate_alphabet(root)
                   and (under(placed, root, traits)
                        or under(placed, real, traits))
                   for root, real, traits in checkouts):
            return (
                f"guard-edit-target: {spelled} is spelled in Windows' other "
                "path grammar — an extended-length or device prefix, or a UNC "
                "share — and no checkout named that way contains it. A "
                "permission rule matches the string it is given, and measured "
                "here a denied directory accepted a write spelled both of "
                "those ways. Name the file the way the rules are written."
            )

    # `realpath` is taken of the original spelling and `normpath` of the joined one, because `normpath` collapses
    # `..` lexically, which is wrong after a link; where the two disagree the call is refused. A `..` traversing no
    # link is admitted: the harness normalises a path before matching it, so `docs/../.claude/scripts/x` meets the
    # `.claude/scripts/**` deny, and refusing every `..` here would buy nothing against the deny list.
    joined = spelled if os.path.isabs(spelled) else os.path.join(cwd, spelled)
    lexical = os.path.normpath(os.path.abspath(joined))
    resolved = os.path.realpath(joined)

    # A dispatched executor's `Write` reaches the main checkout's `artifacts/dispatch/`, the dispatcher's state, and no
    # rule refuses it. `git_argv_guard.py` owns the predicate; unreadable, a write naming that tree is refused.
    try:
        state = any(git_guard().dispatcher_state(place) for place in (lexical, resolved))
    except (OSError, ValueError, TypeError, AttributeError):
        state = "HARNESS_DISPATCHED" in os.environ and any(
            "/artifacts/dispatch" in os.path.normcase(place).replace("\\", "/").lower()
            for place in (lexical, resolved))
    if state:
        return (
            f"guard-edit-target: {spelled} is under a main checkout's "
            "`artifacts/dispatch/`, the dispatcher's own state, which decides "
            "what it launches; a dispatched session writes none of it. The "
            "result goes in this worktree's `artifacts/dispatch/` "
            "(docs/harness-boundaries.md, *Headless dispatched sessions*)."
        )

    # A build loads these names from every directory above a checkout, where none of its denies reach.
    # `git_argv_guard.py` owns the names; unreadable, a target named in their shape is refused anywhere.
    try:
        above = git_guard().build_ancestor(
            (lexical, resolved), [form for root, real, _ in checkouts for form in (root, real)])
    except (OSError, ValueError, TypeError, AttributeError):
        if any(BUILD_SHAPE.match(os.path.basename(place).split(":")[0].rstrip(". "))
               for place in (lexical, resolved)):
            return (
                f"guard-edit-target: {spelled} may be a file a build loads "
                "from above a checkout, and the names that guard it cannot be "
                f"read from {GIT_GUARD} (docs/harness-boundaries.md)."
            )
        above = None
    if above is not None:
        return (
            f"guard-edit-target: {spelled} resolves to {resolved}, a file "
            "the .NET SDK or NuGet loads from a directory above the "
            f"checkout {above} into its next build, and no deny reaches above "
            "a checkout's root. Hand it to the owner "
            "(docs/harness-boundaries.md, *The edit-target guard*)."
        )

    # pyenv, uv, asdf and mise read the nearest version file or mise config up from where a shim runs; unreadable,
    # the names, mise's own config names and a `.mise` or `.config/mise` tree, or its `rtx` form, refuse.
    try:
        selector = git_guard().version_selector((lexical, resolved))
    except (OSError, ValueError, TypeError, AttributeError):
        selector = any(os.path.basename(place).split(":")[0].rstrip(". ").lower() in (
            ".python-version", ".python-versions", ".tool-versions")
            or re.fullmatch(r"\.?(mise|rtx)(rc)?(\..+)?\.(toml|lock)",
                            os.path.basename(place).split(":")[0].rstrip(". ").lower())
            or re.search(r"[\\/](\.mise|\.rtx|\.config[\\/]+(mise|rtx))[. ]*(:[^\\/]*)?([\\/]|$)", place.lower())
            for place in (lexical, resolved))
    if selector:
        return (
            f"guard-edit-target: {spelled} is a version file or mise config "
            "such as `.python-version` or `mise.toml`, which picks the Python that pyenv, uv, asdf or "
            "mise start from its directory down, the guards' own among them, "
            "and no deny names it. Hand it to the owner "
            "(docs/harness-boundaries.md, *The edit-target guard*)."
        )

    # A rule anchored at the session's root misses a worktree it has not entered,
    # so the target's denies judge it, and it becomes an anchor so that a link
    # inside it is judged. The one the session stands in is the project.
    sibling = linked_worktree(lexical, checkouts)
    if sibling is not None and not any(
            same(sibling, root, traits) for root, _, traits in checkouts):
        machinery = protected_in_worktree(lexical, sibling)
        if machinery is not None:
            return (
                f"guard-edit-target: {spelled} is held by {machinery} in a "
                "worktree of this repository the session is not standing in, "
                "which a rule anchored at the session's root does not reach. "
                "Move into the worktree to edit it "
                "(docs/harness-boundaries.md)."
            )
        checkouts = checkouts + [
            (sibling, os.path.realpath(sibling), traits_of(sibling))]

    # EnterWorktree moves the permission root and leaves the project at main,
    # so main is an anchor here and no rule names its machinery any more.
    main_checkout = left_main_checkout(cwd, lexical)
    if main_checkout is not None:
        machinery = protected_in_worktree(lexical, main_checkout)
        if machinery is not None:
            return (
                f"guard-edit-target: {spelled} is held by {machinery} in the "
                "main checkout, which this session has left for a worktree of "
                "it, so none of its permission rules name the file. Change it "
                "from the main checkout, or hand it to the owner "
                "(docs/harness-boundaries.md)."
            )

    # Every anchor containing the target must agree, so an extra anchor cannot
    # excuse what another refuses — the property `anchors` rests its trust in
    # `CLAUDE_PROJECT_DIR` on. An anchor judges its links and leaves
    # `home_offence` to run: containing a target is not owning it.
    judged = False
    for spelled_root, real_root, traits in checkouts:
        if under(lexical, spelled_root, traits):
            base = spelled_root
        elif under(lexical, real_root, traits):
            base = real_root
        else:
            continue
        judged = True

        expected = os.path.normpath(
            os.path.join(real_root, below(lexical, base)))

        # The traits are the root's and a child can disagree, so where the two
        # agree only through an equivalence `samefile` asks the filesystem;
        # when either does not exist yet the folded verdict stands, the
        # residual (`docs/harness-boundaries.md`, *Normalisation, residuals
        # and the sweeps*).
        if (same(resolved, expected, traits)
                and os.path.normpath(resolved) != os.path.normpath(expected)):
            try:
                if not os.path.samefile(resolved, expected):
                    return (
                        f"guard-edit-target: {spelled} and the file it names "
                        f"differ only by a spelling this checkout's root folds "
                        f"— but {resolved} and {expected} are two files here. "
                        "A directory may be case- or normalisation-sensitive "
                        "where its root is not (#181, "
                        "docs/harness-boundaries.md)."
                    )
            except OSError:
                pass

        if not same(resolved, expected, traits):
            escaped = not under(resolved, real_root, traits)
            where = "outside the checkout" if escaped else "elsewhere in it"
            return (
                f"guard-edit-target: {spelled} resolves {where} — to "
                f"{resolved}. A permission rule matches the path as written, "
                "so an edit through a link lands where no deny has judged it. "
                "Write the file at its real path, or say why the link is "
                "there (#181, docs/harness-boundaries.md)."
            )

    # A spelling no anchor recognises, naming a file inside one, is refused, such
    # as an 8.3 alias of the whole prefix: if it resolves into a checkout that
    # did not recognise it, the matcher judged a string that is not this file.
    # A target outside every anchor is asked only for the checks above and what
    # `home_offence` names, which keeps memory and scratch writes working.
    if not judged:
        for _, real_root, traits in checkouts:
            if under(resolved, real_root, traits):
                return (
                    f"guard-edit-target: {spelled} is not a spelling any "
                    f"checkout here recognises, yet it resolves to {resolved}, "
                    "inside one. A permission rule matches the string it is "
                    "given, so a name the rules cannot place is a write "
                    "nothing has judged (#181, docs/harness-boundaries.md)."
                )

    # Reached when every anchor containing the target agreed.
    return home_offence(spelled, lexical, resolved, cwd) or manifest_offence(event, spelled, lexical, resolved)


# What a `package.json` holds that is dependency data; any other key, `scripts` first, runs or configures something.
PACKAGE_DEPENDENCY_KEYS = frozenset({
    "dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "peerDependenciesMeta",
    "overrides"})

# What a `Directory.Packages.props` holds that is dependency data, by local name; the rest is build logic.
PROPS_DEPENDENCY_ELEMENTS = frozenset({"PackageVersion", "GlobalPackageReference"})


class Unread(Exception):
    """The file a manifest call leaves cannot be worked out, so nothing about it is established."""


def manifest_offence(event, spelled, lexical, resolved):
    """The reason to refuse a write to a dependency manifest that reaches beyond its dependency data, or `None`.

    The checkout's `.harness/config.json` names its manifests; both sides are parsed, and every failure refuses.
    """
    try:
        name = next((found for place in (lexical, resolved) if (found := git_guard().manifest_name(place))), None)
    except (OSError, ValueError, TypeError, AttributeError):
        if not any(os.path.basename(place).split(":")[0].rstrip(". ").lower() in MANIFEST_SHAPE
                   for place in (lexical, resolved)):
            return None
        return (
            f"guard-edit-target: {spelled} may be a dependency manifest, and the list naming them, its checkout's "
            f"`.harness/config.json` read through {GIT_GUARD}, cannot be read (docs/harness-boundaries.md, "
            "*Dependency manifests*)."
        )
    if name is None:
        return None
    try:
        before, after = call_texts(resolved, event.get("tool_name"), event.get("tool_input"))
        change = MANIFEST_RULES[name](before, after)
    except (OSError, UnicodeDecodeError, KeyError, Unread) as exc:
        change = f"what it leaves cannot be worked out: {exc}"
    if change is None:
        return None
    return (
        f"guard-edit-target: {spelled} is the dependency manifest `{name}`, which an editing tool may change only in "
        f"its dependency data, and this call reaches beyond it: {change}. Hand that change to the owner "
        "(docs/harness-boundaries.md, *Dependency manifests*)."
    )


def call_texts(path, tool, tool_input):
    """The text at `path` now and once this call has run, line endings folded to `\\n`, which neither parser reads."""
    with open(path, encoding="utf-8", newline="") as handle:
        before = handle.read().replace("\r\n", "\n")
    if tool == "Write":
        content = tool_input.get("content")
        if not isinstance(content, str):
            raise Unread("the Write carries no text")
        return before, content.replace("\r\n", "\n")
    edits = [tool_input] if tool == "Edit" else tool_input.get("edits") if tool == "MultiEdit" else None
    if not isinstance(edits, list) or not edits:
        raise Unread(f"{tool} carries no edit this guard can apply")
    after = before
    for edit in edits:
        old, new = (edit.get(field) if isinstance(edit, dict) else None for field in ("old_string", "new_string"))
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise Unread("an edit carries no `old_string` and `new_string`")
        old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
        if old not in after:
            raise Unread("an `old_string` is not in the file")
        after = after.replace(old, new) if edit.get("replace_all") is True else after.replace(old, new, 1)
    return before, after


def package_change(before, after):
    """What a `package.json` change reaches beyond its dependency keys, or `None`."""
    try:
        sides = [json.loads(text.removeprefix("﻿")) for text in (before, after)]
    except ValueError as exc:
        return f"a side does not parse as JSON ({exc})"
    if not all(isinstance(side, dict) for side in sides):
        return "a side is not a JSON object"
    # Each value as JSON text, so `true` and `1`, which Python holds equal, differ as npm reads them.
    old, new = ({name: json.dumps(value, sort_keys=True) for name, value in side.items()
                 if name not in PACKAGE_DEPENDENCY_KEYS} for side in sides)
    changed = sorted(name for name in old.keys() | new.keys() if old.get(name) != new.get(name))
    return "it changes " + ", ".join(f"`{name}`" for name in changed) if changed else None


def props_change(before, after):
    """What a `Directory.Packages.props` change reaches beyond its package versions, or `None`."""
    if any(re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.IGNORECASE) for text in (before, after)):
        return "a side declares a DTD, whose entities this parser and the .NET build need not expand alike"
    try:
        old, new = (ElementTree.fromstring(text.removeprefix("﻿").encode("utf-8")) for text in (before, after))
    except ElementTree.ParseError as exc:
        return f"a side does not parse as XML ({exc})"
    for root in (old, new):
        without_dependencies(root)
    shapes = [ElementTree.canonicalize(ElementTree.tostring(root, encoding="unicode"), strip_text=True)
              for root in (old, new)]
    if shapes[0] == shapes[1]:
        return None
    counts = [{} for _ in (old, new)]
    for count, root in zip(counts, (old, new)):
        for element in root.iter():
            count[local_name(element.tag)] = count.get(local_name(element.tag), 0) + 1
    changed = sorted(tag for tag in counts[0].keys() | counts[1].keys() if counts[0].get(tag) != counts[1].get(tag))
    return ("it changes " + ", ".join(f"`<{tag}>`" for tag in changed) + " elements" if changed
            else "it changes an attribute, a property or text outside `PackageVersion` and `GlobalPackageReference`")


# Each kind `git_argv_guard.py`'s `MANIFEST_KINDS` names, by the rule that parses it; its keys are the names read
# when that list cannot be, so the guard fails closed.
MANIFEST_RULES = {"package.json": package_change, "directory.packages.props": props_change}
MANIFEST_SHAPE = frozenset(MANIFEST_RULES)


def local_name(tag):
    """An element's name without its namespace; a comment's or instruction's tag is not a string."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else str(tag)


def without_dependencies(root):
    """`root` with every package version element removed, and an `ItemGroup` left empty and bare by that."""
    for parent in list(root.iter()):
        for child in list(parent):
            if local_name(child.tag) in PROPS_DEPENDENCY_ELEMENTS:
                parent.remove(child)
    for parent in list(root.iter()):
        for child in list(parent):
            if (local_name(child.tag) == "ItemGroup" and not len(child) and not child.attrib
                    and not (child.text or "").strip()):
                parent.remove(child)


def deny(reason):
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    return 0


def main():
    # An event that is not UTF-8 holds a path nothing read, so it is refused, as guard-git-argv.py refuses one.
    try:
        text = sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError:
        return deny("guard-edit-target: this hook event is not UTF-8, so the path in it cannot be read; "
                    "refusing rather than admitting what nothing judged.")
    try:
        event = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        # The one deliberate fail-open, as in guard-git-argv.py: a hook that
        # cannot read its own input has established nothing, and refusing every
        # write on a malformed event would turn a defect here into a dead
        # session.
        print("guard-edit-target: unreadable hook event; not judging",
              file=sys.stderr)
        return 0

    # The same exception: JSON that is not an object names no tool and no
    # path, so it is as unreadable as text that is not JSON at all.
    if not isinstance(event, dict):
        print("guard-edit-target: hook event is not an object; not judging",
              file=sys.stderr)
        return 0

    # The launcher maps a crash to a non-blocking error and the write runs unjudged, so a crash refuses it instead,
    # as guard-helper-argv.py's does.
    try:
        if GRAMMAR is None:
            raise RuntimeError(f"path_grammar.py did not load:\n{GRAMMAR_FAILURE}")
        reason = offence(event)
    except Exception:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
        reason = "this write crashed the edit target guard, so nothing about it is established; refusing it."
    if reason is None:
        return 0
    return deny(reason)


if __name__ == "__main__":
    sys.exit(main())
