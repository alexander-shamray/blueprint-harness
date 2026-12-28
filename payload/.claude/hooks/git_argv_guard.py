#!/usr/bin/env python3
"""Judge git on the argv the shell will execute, not on the string a caller types: the body `guard-git-argv.py`
imports, so its bytecode is kept. PreToolUse on `Bash`: print nothing to allow, the deny JSON to refuse. The
reasons and the residuals: `docs/harness-boundaries.md`, *Git argv guard hook*.
"""

import fnmatch
import functools
import glob
import json
import os
import posixpath
import re
import shlex
import sys
import tempfile
import traceback
import types
from bisect import bisect_left, bisect_right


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

# Flags that execute rather than inspect. Matched on a prefix, so
# `--exec-path=<dir>` — a directory of binaries for git to run — is the same act
# as `--exec`. `--output` writes a file, and is judged by where, as a
# redirection is (`output_offence`).
FORBIDDEN_FLAGS = (
    "--upload-pack",
    "--receive-pack",
    "--exec",
    "--ext-diff",
    "--textconv",
    "--extcmd",
    "--open-files-in-pager")

# Options of their own that the abbreviation test would read as a forbidden
# flag cut short: `git diff --text` is not `--textconv`.
WHOLE_OPTIONS = {"--text"}

# Judged against a whole element, and only on a subcommand that takes a
# repository — a branch name, a path or a commit body may carry the sequence
# without using it as a transport.
FORBIDDEN_SUBSTRINGS = ("ext::",)

# `git -c <key>=<value>` sets a key for one invocation; a key in the inert set
# (`user.name`, `core.longpaths`) is admitted and every other refused
# (`running_config_option`; `docs/harness-boundaries.md`, *Git argv guard
# hook*).
CONFIG_OPTIONS = ("-c", "--config-env")

# Subcommands that exist to run something: the flag lists trail git, so these
# are refused whole. Everything else stays admitted, as an allow-list would not.
REFUSED_SUBCOMMANDS = {
    "filter-branch": "runs the shell commands its --*-filter options carry",
    "send-email": "runs the programs its --*-cmd and --smtp-server options name",
    "instaweb": "starts the web server its --httpd option names",
    "daemon": "starts a server that runs the services it is told to",
    "http-backend": "is a CGI program that runs git for whoever calls it",
    "web--browse": "starts the browser program it is given",
    "difftool": "runs the program `diff.tool` names, the `--ext-diff` act by another verb",
    "mergetool": "runs the program `merge.tool` names, the `--ext-diff` act by another verb",
    "send-pack": "updates a remote ref past every check a `git push` gets",
    "http-push": "updates a remote ref past every check a `git push` gets",
    "receive-pack": "takes a push into a repository past every check a `git push` gets",
}
REPOSITORY_SUBCOMMANDS = {
    "fetch",
    "clone",
    "pull",
    "push",
    "remote",
    "submodule",
    "ls-remote",
    "archive",
    "bundle",
}

# The short spelling of a flag that runs a command, by subcommand, because a
# letter means something else on another: `cherry-pick -x` records a trailer.
# `archive -o` and `format-patch -o` only write a named file, judged where by `output_offence`.
EXECUTING_SHORT_FLAGS = {
    "rebase": "xs",
    "pull": "s",
    "clone": "u",
    "ls-remote": "u",
    "grep": "O",
}

# A flag that runs something on one subcommand only: `commit --template` only
# reads a file. Matched whole or abbreviated, so `--strategy-option` is free.
EXECUTING_LONG_FLAGS = {
    "clone": ("--template",),
    "init": ("--template",),
    "pull": ("--strategy",),
    "rebase": ("--strategy",),
}

# Subcommands that run the operand they are handed, which no flag check sees.
EXECUTING_FORMS = {"bisect": "run", "submodule": "foreach", "submodule--helper": "foreach"}

# Letters after which the rest of a word is a value, so `-Xours` holds no `-s`.
GLUED_VALUE_LETTERS = {
    "rebase": "X",
    "pull": "Xo",
    "clone": "bcjo",
    "grep": "efABCm",
    "fetch": "jo",
}

# Git's own options, which sit before the subcommand, taken from git's synopsis.
# The list trails git's globals; it is load-bearing only for locating a
# subcommand, never for the push check, which does not ask where the subcommand
# is.
GLOBAL_VALUE_FLAGS = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--config-env",
    "--attr-source",
}

# Git's globals that take no value, so the word after one is the subcommand.
# Only the push search reads it, and a flag missing here is read as taking a
# value, which over-refuses rather than hiding a push.
GLOBAL_VALUELESS_FLAGS = frozenset({
    "-p",
    "--paginate",
    "-P",
    "--no-pager",
    "--bare",
    "--no-replace-objects",
    "--no-lazy-fetch",
    "--no-optional-locks",
    "--no-advice",
    "--literal-pathspecs",
    "--glob-pathspecs",
    "--noglob-pathspecs",
    "--icase-pathspecs",
    "--exec-path",
    "--html-path",
    "--man-path",
    "--info-path",
    "-v",
    "--version",
    "-h",
    "--help",
})

# Per subcommand, because arity is not a property of a flag name: `-m` is a
# message for `commit` and "show merge diffs" for `log`. Absent an entry, nothing
# is skipped — a false positive is cheap and a bypass is not.
VALUE_FLAGS_BY_SUBCOMMAND = {
    "commit": {
        "-m",
        "--message",
        "-F",
        "--file",
        "-C",
        "--reuse-message",
        "-c",
        "--reedit-message",
        "--author",
        "--date",
        "--squash",
        "--fixup",
        "--pathspec-from-file"},
    "tag": {"-m", "--message", "-F", "--file", "-u", "--local-user"},
    "merge": {"-m", "--message", "-F", "--file", "-S", "--strategy"},
    "stash": {"-m", "--message"},
    "notes": {"-m", "--message", "-F", "--file"},
    "revert": {"-m", "--mainline", "-S"},
    "cherry-pick": {"-m", "--mainline", "-S"},
    "branch": {"-u", "--set-upstream-to", "--contains", "--sort"},
    "grep": {"-e", "-f", "-A", "-B", "-C", "-m"},
}

SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "{", "}", "\n"}

# ---- what a target protects ------------------------------------------------

SETTINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.json")
EDIT_RULE = re.compile(r"^Edit\((?P<path>.*)\)$")


@functools.lru_cache(maxsize=1)
def edit_denies():
    """This target's `Edit(...)` deny paths, root-relative and folded.

    `.claude/settings.json` is the one list, so `.github` is protected only
    where a target denies it; `/x` is the root's, and `//x` and `~/x` no path.
    """
    with open(SETTINGS, encoding="utf-8") as handle:
        rules = json.load(handle).get("permissions", {}).get("deny", [])
    paths = [EDIT_RULE.match(rule) for rule in rules]
    folded = (match.group("path").lower() for match in paths if match)
    return tuple(dict.fromkeys(
        path[2:] if path.startswith("./") else path.removeprefix("/")
        for path in folded if not path.startswith(("//", "~"))))


def denied_path(relative, whole=False):
    """The deny that holds `relative`, a path from a checkout's root, or `None`.

    Anchored at the root and folded. With `whole`, a parent of a deny's prefix counts.
    `fnmatchcase` wants a `/` before `**/`, so such a rule is asked again without it.
    """
    parts = [part for part in re.split(r"[\\/]+", relative)
             if part not in ("", ".")]
    path = "/".join(parts).lower()
    if not path or path == ".." or path.startswith("../"):
        return None
    for rule in edit_denies():
        literal = re.split(r"[*?\[]", rule, maxsplit=1)[0].rstrip("/")
        if fnmatch.fnmatchcase(path, rule) or (
                rule.startswith("**/") and fnmatch.fnmatchcase(path, rule[3:])) or (
                rule.endswith("/**") and path == rule[:-3]) or (
                whole and literal.startswith(path + "/")):
            return f"`Edit({rule})`"
    return None


# ---- what the home directory holds -----------------------------------------

# Named rather than bounded by an allow-list, which would refuse sibling
# checkouts and the task list. `CLAUDE.md` and `AGENTS.md` stay out of the
# control set: they are the owner's rules, not a grant. Both guards read these.
HOME_TREES = frozenset({".ssh"})
# `.npmrc` is npm's user config, read on every npm call: its `script-shell` and
# `node-options` run a program under each granted `npm ci`, `npm test` and build.
HOME_FILES = frozenset({
    ".bash_login",
    ".bash_logout",
    ".bash_profile",
    ".bashrc",
    ".gitconfig",
    ".npmrc",
    ".profile",
    ".zlogin",
    ".zprofile",
    ".zshenv",
    ".zshrc",
})
# Deeper files that run as `.gitconfig` and `.npmrc` do: git reads its XDG config beside the home one,
# so a `core.fsmonitor` or `core.sshCommand` there runs at the next git call; and npm reads its global
# config from its prefix, which on Windows is `%APPDATA%\npm`, below the home and the session's to write.
# pyenv's global `version`, pyenv-win's and the `py` launcher's `py.ini` pick the install the guards start on.
HOME_NESTED_FILES = frozenset({
    (".config", "git", "config"),
    ("appdata", "roaming", "npm", "etc", "npmrc"),
    (".pyenv", "version"),
    (".pyenv", "pyenv-win", "version"),
    ("appdata", "local", "py.ini")})
# Python's startup runs each `.pth` and `usercustomize` in the user site, Windows', Linux's and macOS's, in each
# interpreter the guard launcher does not start, and a per-user Windows install's standard library in the guards.
HOME_PYTHON_TREES = (
    ("appdata", "roaming", "python"),
    (".local", "lib", "python*"),
    ("library", "python"),
    ("appdata", "local", "programs", "python"))
# What Windows runs at sign-in or in the next shell: PowerShell's profiles and the modules it autoloads, in Documents
# and in the Documents OneDrive redirects, whose folder it may name in the owner's language, and the Startup folder.
HOME_AUTORUN_TREES = (
    ("documents", "powershell"),
    ("documents", "windowspowershell"),
    ("onedrive*", "*", "powershell"),
    ("onedrive*", "*", "windowspowershell"),
    ("appdata", "roaming", "microsoft", "windows", "start menu", "programs", "startup"))
# The names the guard launcher runs from PATH, refused in a PATH directory that holds the session's working directory,
# which is not refused whole. The installs and directories themselves are asked of this interpreter and this PATH by
# `derived_python_trees`, since no list of pyenv's, conda's and uv's layouts is complete.
LAUNCHER_NAMES = ("py", "py.exe", "python", "python.exe", "python3", "python3.exe")
# npm reads its user config from this variable in place of `~/.npmrc`; `npm_userconfig` reads it in any case.
NPM_USERCONFIG_VARIABLES = ("NPM_CONFIG_USERCONFIG", "npm_config_userconfig")
# Beside `~/.claude` rather than in it: Claude Code's user state, whose MCP servers
# and project grants every later session starts under.
HOME_CONTROL_FILES = frozenset({".claude.json"})
CONTROL_DIRECTORIES = frozenset({
    "agents",
    "commands",
    "hooks",
    "plugins",
    "sandbox",
    "scripts",
    "skills",
})
CONTROL_FILES = frozenset({
    ".credentials.json",
    "settings.json",
    "settings.local.json",
})
# Below `~/.claude`, what later sessions load as the user's own. The edit
# guard admits an editing tool's write there, which the transcript shows, and
# no command denies it since 2026-12-06; a shell write is refused. `CLAUDE.md`
# is the owner's rules, so it is standing and not control.
STANDING_DIRECTORIES = frozenset({"output-styles", "projects"})
STANDING_FILES = frozenset({"claude.md"})


def home_place(parts):
    """What the path `parts` spells below the home is: `login`, `control` or `None`.

    `parts` are folded by the caller: the edit guard as the filesystem does, this one always. The Python and autorun
    trees fold always, so a case-sensitive mount's recased spelling of one, which nothing reads, is refused too.
    """
    if parts[0] in HOME_TREES or (len(parts) == 1 and parts[0] in HOME_FILES) or (
            tuple(parts) in HOME_NESTED_FILES) or startup_tree(parts):
        return "login"
    if len(parts) == 1 and parts[0] in HOME_CONTROL_FILES:
        return "control"
    if parts[0] == ".claude" and len(parts) > 1 and (
            parts[1] in CONTROL_DIRECTORIES
            or (len(parts) == 2 and parts[1] in CONTROL_FILES)):
        return "control"
    return None


def startup_tree(parts, whole=False):
    """Whether `parts` below the home is in a tree Python's or Windows' startup reads; `whole` counts one holding it."""
    folded = [part.lower() for part in parts]
    return any((whole or len(folded) >= len(tree)) and all(
        fnmatch.fnmatchcase(part, pattern) for part, pattern in zip(folded, tree))
        for tree in HOME_PYTHON_TREES + HOME_AUTORUN_TREES + derived_python_trees())


# Windows' registry names what no list here can: a Documents or Startup folder a redirect moved, whose PowerShell
# profiles and startup items run at sign-in, and the installs PEP 514 registers, among which the `py` launcher picks
# the guards' own wherever they sit. `winreg` reads them without starting a process.
SHELL_FOLDER_KEYS = (
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders")
DOCUMENTS_VALUES = ("Personal", "{F42EE2D3-909F-4907-8871-4C22FC0BF756}")
STARTUP_VALUES = ("Startup",)
PYTHON_REGISTRY_KEY = r"Software\Python"
AUTORUN_DOCUMENTS_NAMES = ("powershell", "windowspowershell")


def registry_places():
    """The Documents folders, the Startup folders and the Python installs this host's registry names; empty off Windows.

    An install is its `InstallPath` and the directory of its `ExecutablePath`, in the user's hive and both of the
    machine's views, as the `py` launcher reads them; a key or value that cannot be read names nothing.
    """
    try:
        import winreg
    except ImportError:
        return (), (), ()

    def values(root, key, names, view=0):
        found = []
        try:
            with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as handle:
                for name in names:
                    try:
                        value = winreg.QueryValueEx(handle, name)[0]
                    except OSError:
                        continue
                    if isinstance(value, str) and value.strip():
                        found.append(winreg.ExpandEnvironmentStrings(value.strip()))
        except OSError:
            pass
        return found

    def subkeys(root, key, view):
        found = []
        try:
            with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as handle:
                while True:
                    try:
                        found.append(winreg.EnumKey(handle, len(found)))
                    except OSError:
                        return found
        except OSError:
            return found

    user = winreg.HKEY_CURRENT_USER
    documents = tuple(path for key in SHELL_FOLDER_KEYS for path in values(user, key, DOCUMENTS_VALUES))
    startup = tuple(path for key in SHELL_FOLDER_KEYS for path in values(user, key, STARTUP_VALUES))
    installs = []
    for root, view in (
        (user, 0),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)
    ):
        for company in subkeys(root, PYTHON_REGISTRY_KEY, view):
            for tag in subkeys(root, "\\".join((PYTHON_REGISTRY_KEY, company)), view):
                key = "\\".join((PYTHON_REGISTRY_KEY, company, tag, "InstallPath"))
                installs.extend(values(root, key, ("",), view))
                installs.extend(os.path.dirname(path) for path in values(root, key, ("ExecutablePath",), view))
    return documents, startup, tuple(installs)


@functools.lru_cache(maxsize=None)
def derived_python_trees():
    """The trees below a home this guard's interpreter starts from: its prefixes, PATH's directories, pyenv's root.

    What PATH puts first is what the hook line and launcher run, so a PATH directory is whole, as are a `shims`' root
    and `$PYENV_ROOT`, whose `libexec` and `version` a shim reads; one relative or holding the working directory or
    the home keeps only the launcher's names. Folded and escaped as `startup_tree` and `home_target` read them."""
    homes = {root for home in (os.environ.get("HOME"), os.path.expanduser("~")) if home
             for root in (os.path.abspath(home), real_path(home))}
    places = [(prefix, ()) for prefix in {getattr(sys, name, None) for name in (
        "prefix",
        "exec_prefix",
        "base_prefix",
        "base_exec_prefix")} if prefix]
    cwd = EVENT_CWD or os.getcwd()
    # The working directory and the homes: a PATH directory holding one of them is never refused whole.
    kept = {os.path.normcase(form).lower() for form in (os.path.abspath(cwd), real_path(cwd), *homes)}

    def entry_place(entry):
        holds = any(beneath(held, os.path.normcase(form).lower())
                    for held in kept for form in (os.path.abspath(entry), real_path(entry)))
        return entry, LAUNCHER_NAMES if holds or not os.path.isabs(entry) else ()

    # An empty element is the working directory to `sh`, as `.` is.
    entries = [part or cwd for part in os.environ.get("PATH", "").split(os.pathsep)]
    roots = {os.path.dirname(form) for entry in entries for form in (os.path.abspath(entry), real_path(entry))
             if os.path.basename(form).lower() == "shims"}
    documents, startup, installs = registry_places()
    places.extend(entry_place(entry) for entry in [
        *entries,
        *roots,
        os.environ.get("PYENV_ROOT") or "",
        *startup,
        *installs] if entry)
    places.extend((folder, AUTORUN_DOCUMENTS_NAMES) for folder in documents if os.path.isabs(folder))
    trees = set()
    for place, names in places:
        for spelled in {os.path.abspath(place), real_path(place)}:
            for home in homes:
                folded, base = os.path.normcase(spelled).lower(), os.path.normcase(home).lower()
                if not beneath(folded, base):
                    continue
                depth = len([part for part in re.split(r"[\\/]+", os.path.normpath(home)) if part])
                parts = tuple(re.sub(r"([*?[])", r"[\1]", part.lower())
                              for part in re.split(r"[\\/]+", os.path.normpath(spelled)) if part)[depth:]
                trees.update(parts + (name,) for name in names)
                if parts and not names:
                    trees.add(parts)
    return tuple(sorted(trees))


@functools.lru_cache(maxsize=None)
def registry_trees():
    """The places `registry_places` names outside every home, folded and absolute; those below one are a home's.

    A Documents folder is its PowerShell trees and a Startup folder or an install is whole, as below a home; an
    install holding the working directory keeps only the launcher's names. A relative value names nothing."""
    homes = [os.path.normcase(root).lower() for home in (os.environ.get("HOME"), os.path.expanduser("~")) if home
             for root in (os.path.abspath(home), real_path(home))]
    cwd = EVENT_CWD or os.getcwd()
    held = {os.path.normcase(form).lower() for form in (os.path.abspath(cwd), real_path(cwd))}
    documents, startup, installs = registry_places()
    places = [(folder, AUTORUN_DOCUMENTS_NAMES) for folder in documents] + [(folder, ()) for folder in startup] + [
        (install, ()) for install in installs]
    trees = set()
    for place, names in places:
        if not os.path.isabs(place):
            continue
        for spelled in {os.path.normcase(form).lower() for form in (os.path.abspath(place), real_path(place))}:
            if any(beneath(spelled, home) for home in homes):
                continue
            kept = names or (LAUNCHER_NAMES if place in installs and any(
                beneath(form, spelled) for form in held) else ())
            trees.update(os.path.join(spelled, name) for name in kept)
            if not kept:
                trees.add(spelled)
    return tuple(sorted(trees))


def registry_target(path, whole=False):
    """The place outside the home the registry names that `path` reaches, or `None`.

    `whole` counts the directories holding one, short of the first that also holds the home and of the root, as
    `moved_file` counts them."""
    homes = [os.path.abspath(home) for home in (os.environ.get("HOME"), os.path.expanduser("~")) if home]
    for spelled in (os.path.abspath(path), real_path(path)):
        folded = os.path.normcase(os.path.normpath(spelled)).lower()
        for tree in registry_trees():
            if beneath(folded, tree) or (whole and beneath(tree, folded) and os.path.dirname(folded) != folded
                                         and not any(beneath(home, spelled) for home in homes)):
                return tree
    return None


def moved_file(value, tail, path, cwd=None, whole=False):
    """Whether `path` names `value` joined with `tail`, a file an environment variable moved.

    A relative value is from `cwd`. `whole` counts the directories holding it, short of the first
    that also holds the home and of the filesystem's root, as a move, a copy or a link puts them whole.
    """
    value = windows_spelling(value)
    if not (os.path.isabs(value) or value.startswith(("/", "\\"))):
        value = os.path.join(cwd or os.getcwd(), value)
    target = os.path.normpath(os.path.join(os.path.abspath(value), *tail))
    named = [target]
    if whole:
        homes = [os.path.abspath(home)
                 for home in (os.environ.get("HOME"), os.path.expanduser("~")) if home]
        place = os.path.dirname(target)
        while os.path.dirname(place) != place and not any(beneath(home, place) for home in homes):
            named.append(place)
            place = os.path.dirname(place)
    names = {os.path.normcase(form).lower()
             for place in named for form in (place, real_path(place))}
    return any(os.path.normcase(os.path.normpath(place)).lower() in names
               for place in (os.path.abspath(path), real_path(path)))


def xdg_git_config(path, cwd=None, whole=False):
    """`$XDG_CONFIG_HOME/git/config` when `path` names it, or `None`; git reads it for `~/.config`'s."""
    value = os.environ.get("XDG_CONFIG_HOME")
    if value and moved_file(value, ("git", "config"), path, cwd, whole):
        return "$XDG_CONFIG_HOME/git/config"
    return None


def npm_userconfig(path, cwd=None, whole=False):
    """`$NPM_CONFIG_USERCONFIG` when `path` names it, or `None`; npm reads it for `~/.npmrc`.

    npm takes the name in any case and expands a leading `~/` (or `~\\`) against the home, so both are read here;
    a bare `~` it resolves from the working directory, as a relative path.
    """
    for name, value in os.environ.items():
        if name.lower() != "npm_config_userconfig" or not value:
            continue
        if value.startswith(("~/", "~\\")):
            value = os.path.expanduser(value)
        if moved_file(value, (), path, cwd, whole):
            return f"${name}"
    return None


def moved_config(path, cwd=None, whole=False):
    """The variable naming the git or npm config `path` is where the environment moved it, or `None`."""
    return xdg_git_config(path, cwd, whole) or npm_userconfig(path, cwd, whole)


# ---- what a build loads from above a checkout --------------------------------

# The SDK's build imports the nearest `Directory.Build.*`, `Directory.Solution.*` and `Directory.Packages.props` above a
# project, the SDK the nearest `global.json`, and NuGet merges every `NuGet.Config` from the drive root down: one
# planted above a checkout loads at its next build, where none of its denies reach. Folded; both guards read it.
BUILD_ANCESTOR_FILES = frozenset({
    "directory.build.props",
    "directory.build.targets",
    "directory.build.rsp",
    "directory.solution.props",
    "directory.solution.targets",
    "directory.packages.props",
    "nuget.config",
    "global.json",
})


def folded_place(place):
    """`place` absolute, normalised and folded, as both build-name readers compare it."""
    return os.path.normcase(os.path.normpath(os.path.abspath(place))).lower()


def above_checkout(directories, roots):
    """The checkout of `roots` one of `directories` sits strictly above, or `None`; a root's own is its denies'."""
    checkouts = {folded_place(root): root for root in roots if root}
    for directory in {folded_place(place) for place in directories if place}:
        for root, spelled in checkouts.items():
            if root != directory and beneath(root, directory):
                return spelled
    return None


def build_named(last):
    """Whether folded last component `last` can name a build's file, as Windows opens it and bash expands it.

    A `:` stream and trailing dots and spaces are dropped; `[^` is bash's `[!`; a brace or a class is any name.
    """
    if any(mark in last for mark in ("{", "[:", "[=", "[.", "`")):
        return True
    return any(fnmatch.fnmatchcase(name, form.replace("[^", "[!")) for name in BUILD_ANCESTOR_FILES
               for form in (last, last.split(":")[0].rstrip(". ")))


def build_ancestor(places, roots, shell=False):
    """The checkout of `roots` whose build loads one of `places` from a directory above it, or `None`.

    `shell` reads a name as bash expands it; an editing tool's is literal, a stream and trailing dots dropped.
    """
    def named(last):
        return build_named(last) if shell else last.split(":")[0].rstrip(". ") in BUILD_ANCESTOR_FILES

    return above_checkout(
        [os.path.dirname(folded_place(place)) for place in places
         if place and named(os.path.basename(folded_place(place)))],
        roots)


# pyenv, uv, asdf and mise read the nearest of these from the working directory up, and it picks the install a shim
# starts, the guards' own among them: refused by name wherever it is written. Folded; both guards read it. mise's
# config is read the same way, its `[tools]` picking the Python and its `[env]` and hooks what that process runs with:
# the names are mise's, its `MISE_ENV` forms', its `miserc` and its lock's, and `.mise/` and `.config/mise/`, with
# their legacy `rtx` spellings, are refused whole.
VERSION_SELECTOR_FILES = frozenset({".python-version", ".python-versions", ".tool-versions"})
MISE_CONFIG_FILES = frozenset({
    "mise.toml",
    "mise.local.toml",
    ".mise.toml",
    ".mise.local.toml",
    "mise.lock",
    ".miserc.toml",
    "miserc.toml",
    ".rtx.toml",
    ".rtx.local.toml"})
MISE_CONFIG_SHAPE = re.compile(r"\.?(?:mise|rtx)(?:rc)?(?:\..+)?\.(?:toml|lock)")
MISE_TREE_CONFIG = re.compile(r"config(?:\..+)?\.toml")
GLOB_MARK = re.compile(r"[*?\[{`]")


def may_name(form, names, shell):
    """Whether folded name component `form` is one of `names`, or, read as bash expands it, may be one.

    A glob is asked only where the literal text before its first mark could begin one of `names`, so a bare `*`, which
    would refuse every write a directory glob makes, is not; a brace or a class after that text is any name.
    """
    if form in names:
        return True
    mark = GLOB_MARK.search(form) if shell else None
    if mark is None or not mark.start() or not any(name.startswith(form[:mark.start()]) for name in names):
        return False
    return any(sign in form for sign in ("{", "[:", "[=", "[.", "`")) or any(
        fnmatch.fnmatchcase(name, form.replace("[^", "[!")) for name in names)


# The names `MISE_CONFIG_SHAPE` and `MISE_TREE_CONFIG` match, `MISE_ENV`'s forms among them, spelled as globs, so that
# a glob can be asked whether it may expand to one: `mise.d*` and `mise.dev.t?ml` may be `mise.dev.toml`.
MISE_CONFIG_GLOBS = tuple(f"{dot}{name}{rc}.{middle}{end}" for dot in ("", ".") for name in ("mise", "rtx")
                          for rc in ("", "rc") for middle in ("", "?*.") for end in ("toml", "lock"))
MISE_TREE_GLOBS = ("config.toml", "config.?*.toml")
# A bracket expression, a POSIX class and a leading `]` inside it included, which matches one character.
GLOB_BRACKET = re.compile(r"\[[!^]?\]?(?:\[[:=.][^\]]*[:=.]\]|[^\]])*\]")


def glob_tokens(word):
    """Shell glob `word` as a tuple of literal characters, `?` for any one and `*` for any run.

    A bracket is one character, a command substitution any run to its closing backtick, and a sequence brace or a
    comma brace left whole any run to its last `}`; a brace with neither a comma nor a `..` is literal.
    """
    tokens, index = [], 0
    while index < len(word):
        bracket = GLOB_BRACKET.match(word, index) if word[index] == "[" else None
        end = {"`": word.find("`", index + 1), "{": word.rfind("}")}.get(word[index], -1)
        if bracket:
            tokens.append("?")
            index = bracket.end()
        elif end > index and (word[index] == "`" or "," in word[index:end] or ".." in word[index:end]):
            tokens.append("*")
            index = end + 1
        elif word[index] == "`":
            tokens.append("*")
            index = len(word)
        else:
            tokens.append(word[index])
            index += 1
    return tuple(tokens)


def globs_meet(left, right):
    """Whether glob token tuples `left` and `right` both match some one name, walked as a pair without recursion."""
    seen, todo = set(), [(0, 0)]
    while todo:
        state = todo.pop()
        if state in seen:
            continue
        seen.add(state)
        i, j = state
        if i == len(left) and j == len(right):
            return True
        one = left[i] if i < len(left) else None
        other = right[j] if j < len(right) else None
        if one == "*":
            todo.extend([(i + 1, j)] + ([(i, j + 1)] if other is not None else []))
        if other == "*":
            todo.extend([(i, j + 1)] + ([(i + 1, j)] if one is not None else []))
        if one not in (None, "*") and other not in (None, "*") and (one == other or "?" in (one, other)):
            todo.append((i + 1, j + 1))
    return False


def may_fit(form, shapes, shell):
    """Whether folded name component `form`, read as bash expands it, may be a name one of glob `shapes` matches.

    A glob led by `*` is not asked, or every directory glob would be refused; one led by `?` or a bracket is, but not
    of a dot-led name, which bash matches only with a `.`. `version_selector` has expanded each comma brace already.
    """
    if not shell or not GLOB_MARK.search(form) or form.startswith("*"):
        return False
    tokens, dotless = glob_tokens(form), form.startswith(("?", "["))
    return any(globs_meet(tokens, glob_tokens(shape)) for shape in shapes if not (dotless and shape.startswith(".")))


def version_selector(places, shell=False):
    """Whether one of `places` names a file that picks the Python a shim starts; `shell` reads a glob as bash does.

    A `:` stream and trailing dots and spaces are dropped, as Windows opens the name. A whole place's comma brace is
    expanded first, each word asked, and the place as written but not by `may_fit`; one left whole is refused.
    """
    pairs = []
    for place in places:
        words = brace_alternatives(place) if shell and place and "{" in place else [place]
        if shell and any(UNEXPANDED_BRACE.search(word) for word in words):
            return True
        pairs += [(place, True)] if len(words) < 2 else [(place, False)] + [(word, True) for word in words]

    for place, fits in pairs:
        fit = shell and fits
        parts = [part for part in re.split(r"[\\/]", folded_place(place)) if part] if place else []
        parts = parts or [""]
        forms = [{part, part.split(":")[0].rstrip(". ")} for part in parts]
        for form in forms[-1]:
            if form in VERSION_SELECTOR_FILES or MISE_CONFIG_SHAPE.fullmatch(form) or may_name(
                form,
                VERSION_SELECTOR_FILES | MISE_CONFIG_FILES,
                shell
            ) or may_fit(form, MISE_CONFIG_GLOBS, fit):
                return True
            if len(forms) > 1 and (MISE_TREE_CONFIG.fullmatch(form) or may_fit(form, MISE_TREE_GLOBS, fit)
                                   or may_name(form, {"config.toml", "config.local.toml"}, shell)) and any(
                        may_name(parent, {"mise", "rtx"}, shell) or may_fit(parent, ("mise", "rtx"), fit)
                        for parent in forms[-2]):
                return True
        for index, components in enumerate(forms):
            for form in components:
                # A parent's glob or sequence brace, `{l..n}ise`, is asked of mise's names as the last component's is.
                if may_name(form, {".mise", ".rtx"}, shell) or index and (
                        may_name(form, {"mise", "rtx"}, shell) or may_fit(form, ("mise", "rtx"), fit)) and any(
                        may_name(parent, {".config"}, shell) for parent in forms[index - 1]):
                    return True
    return False


def unknown_landing_offence(word, sources, cwd, command, writer, into=False):
    """The reason to refuse `sources` landing under names not known in a directory above a checkout, or `None`.

    Each is asked as `build_named` asks a name; an expansion, `.`, `..` or a word not read can be any name.
    """
    path = written_path(word, cwd, command)
    if path is None or elsewhere(path):
        return None
    # Into a directory each source lands under its own name, a dot-led glob or brace under any, which `version_selector`
    # reads as bash does; into a file, only the destination's own name lands, which `destination_offence` judges.
    directory = into or (target_literal(word) or "").endswith(("/", "\\")) or os.path.isdir(path)
    # A source glob is listed too, so a `*` that matches a staged `mise.toml` lands it under that name.
    for source in sources if directory else ():
        written = (target_literal(source) or "").rstrip("/\\")
        last = re.split(r"[\\/]", written)[-1]
        if last in ("", ".", ".."):
            continue
        places = expanded_places(written_path(source, cwd, command), None if scratch_landing(path) else command)
        if not isinstance(places, list):
            return unlisted_offence(source, writer, places is STAGED)
        # `expanded_places` expands a brace over the whole source, as bash does before it splits it; a brace it leaves
        # whole, past its cap or around a brace of its own, may land any name.
        if any(UNEXPANDED_BRACE.search(word) for word in brace_alternatives(written)) or version_selector(
            (os.path.join(path, last),),
            True
        ) or expanded_selector(
                [os.path.join(path, os.path.basename(os.path.normpath(place))) for place in places]):
            return (
                f"{writer} would put `{source}` in `{path}` under a name that may be a version file or mise config "
                "such as `.python-version`, which picks the Python that pyenv, uv, asdf or mise start from there down, "
                "the guards' own among them. Name each file, or hand it to the owner "
                "(docs/harness-boundaries.md, *The edit-target guard*)."
            )
    above = above_checkout((path, real_path(path)), known_checkouts(cwd))
    if above is None:
        return None
    for source in sources:
        last = re.split(r"[\\/]", (target_literal(source) or "").rstrip("/\\"))[-1].lower()
        if last in ("", ".", "..") or "$" in last or build_named(last):
            return (
                f"{writer} would put `{source}` in `{path}`, above the checkout `{above}`, under a name that may be "
                "one the .NET SDK or NuGet loads from there into its next build, and no deny reaches "
                "above a checkout's root. Name each file, or hand it to the owner "
                "(docs/harness-boundaries.md, *The edit-target guard*)."
            )
    return None


# A directory copied, moved or linked lands every name below it, so a version file or mise config inside one lands as
# surely as one named: the tree is read for them, to this many entries, past which it is refused unread.
SOURCE_TREE_ENTRIES = 20000
# What `tree_selector` gives once the count is spent with an entry still unread.
PAST_COUNT = object()
# What bash reads inside a brace with no comma at its own level as a range: two integers or two letters, then an
# optional integer step. ASCII alone, as bash reads an end: a Unicode digit makes no range to it.
RANGE = re.compile(r"([-+]?\d+|[A-Za-z])\.\.([-+]?\d+|[A-Za-z])(?:\.\.([-+]?\d+))?", re.ASCII)
BRACE_ALTERNATIVES = 64
# Any comma between a `{` and a later `}` that `brace_alternatives` left, so the place may be any name: a brace past
# its cap, and a literal `{x},{y}` that bash leaves as it is, refused too. A written name's range left whole is not
# one: it is read as a run and asked as `may_name` and `may_fit` ask a glob.
UNEXPANDED_BRACE = re.compile(r"\{.*,.*\}", re.DOTALL)
# A copied source's, where a range left whole, past the cap or of mixed or non-ASCII ends, names no directory either.
UNEXPANDED_SOURCE = re.compile(r"\{.*(?:,|\.\.).*\}", re.DOTALL)


def first_brace(word):
    """The first brace bash expands in `word`, as its start, its end and its comma parts or `RANGE` match, or `None`.

    A comma at its own level makes a comma brace, a whole text that is one a range, and anything else text. As bash's
    `brace_gobbler` reads it, its `}` closes it only after a comma, or a `..` not just before a `}`, at its level.
    """
    start = 0
    while (opening := word.find("{", start)) >= 0:
        depth, cuts, dots, closing = 0, [opening], False, None
        for position in range(opening, len(word)):
            if word[position] == "{":
                depth += 1
            elif word[position] == "}" and (depth > 1 or len(cuts) > 1 or dots):
                depth -= 1
                if not depth:
                    closing = position
                    break
            elif word[position] == "," and depth == 1:
                cuts.append(position)
            elif word.startswith("..", position) and depth == 1 and not word.startswith("}", position + 2):
                dots = True
        start = opening + 1
        if closing is None:
            continue
        if len(cuts) > 1:
            cuts.append(closing)
            return opening, closing + 1, [word[left + 1:right] for left, right in zip(cuts, cuts[1:])]
        match = RANGE.fullmatch(word, opening + 1, closing)
        if match is not None:
            return opening, closing + 1, match
    return None


def range_values(match, room):
    """The words bash's range `match` makes, or `None` for one of mixed ends or of more than `room` words.

    bash takes the step's size and walks towards the last end, a step of 0 is 1, and a leading zero on either
    integer end pads every word to the wider end's length.
    """
    first, last, step = match.groups()
    if first.isalpha() != last.isalpha():
        return None
    step = abs(int(step or 1)) or 1
    start, end = (ord(first), ord(last)) if first.isalpha() else (int(first), int(last))
    if abs(end - start) // step + 1 > room:
        return None
    width = max(len(first), len(last)) if any(re.match(r"-?0\d", bound) for bound in (first, last)) else 0
    values = range(start, end + (1 if end >= start else -1), step if end >= start else -step)
    return [chr(value) for value in values] if first.isalpha() else [f"{value:0{width}d}" for value in values]


def brace_alternatives(text):
    """`text` with each comma brace and range expanded as bash expands it, past `BRACE_ALTERNATIVES` words left whole.

    An outer brace is cut at its own commas first, as bash cuts it, so no inner brace copies it; a word already made is
    not made again, so the count is of the distinct words bash makes.
    """
    words, done = [text], []
    while words:
        word = words.pop(0)
        room = BRACE_ALTERNATIVES - len(done) - len(words)
        found = first_brace(word)
        parts = None if found is None else (
            found[2] if isinstance(found[2], list) else range_values(found[2], room))
        made = [new for new in dict.fromkeys(word[:found[0]] + part + word[found[1]:] for part in parts)
                if new not in words and new not in done] if parts else []
        if not parts or len(made) > room:
            done.append(word)
            continue
        words.extend(made)
    return done


# A glob asked for a version file or mise config is listed to this many names, past which it is refused unread.
EXPANDED_NAMES = 20000


def classes_as_any(word):
    """`word` with each bracket holding a POSIX class, `[[:alpha:][:digit:]]`, read as `?`, which matches more.

    `fnmatch` reads no class, so the bracket is scanned as bash scans it: a `!` or `^` and then a `]` lead it
    literally, each `[:`, `[=` or `[.` runs to its own close, and the first `]` after those ends it.
    """
    out, start = [], 0
    while start < len(word):
        end, classed = start + 1, False
        if word[start] == "[":
            end += word[end:end + 1] in ("!", "^")
            end += word[end:end + 1] == "]"
            while end < len(word) and word[end] != "]":
                close = word.find(word[end + 1] + "]", end + 2) if word[end:end + 2] in ("[:", "[=", "[.") else -1
                classed, end = (True, close + 2) if close != -1 else (classed, end + 1)
        if word[start] == "[" and end < len(word):
            out.append("?" if classed else word[start:end + 1])
            start = end + 1
        else:
            out.append(word[start])
            start += 1
    return "".join(out)


def expanded_places(path, command=None):
    """The places absolute shell-spelled `path` names, as bash expands it: each comma brace's words, each glob's matches.

    A glob is listed on disk, so a bare `*` is asked of each name it matches; an unmatched one adds no place, and a
    share is not listed. `None` past `EXPANDED_NAMES` names; `STAGED` where `line_staged(command)` holds.
    """
    if path is None or elsewhere(path):
        return []
    found = []
    for word in brace_alternatives(path):
        if not any(mark in word for mark in "*?["):
            found.append(word)
            continue
        if command is not None and line_staged(command):
            return STAGED
        for place in glob.iglob(classes_as_any(word).replace("[^", "[!")):
            if len(found) >= EXPANDED_NAMES:
                return None
            if not elsewhere(place):
                found.append(place)
    return found


def expanded_selector(places):
    """The first of `places` that `version_selector` refuses by its literal name, or `None`.

    Only a link is resolved, so a directory of `EXPANDED_NAMES` costs one listing rather than as many path walks.
    """
    return next(
        (place for place in places if version_selector((place,)) or (
            os.path.islink(place) and version_selector((real_path(place),)))),
        None)


def unlisted_offence(word, writer, staged=False):
    """The reason to refuse a glob `word` that matched past `EXPANDED_NAMES` names, none of which can then be asked.

    `staged`: a glob or a tree read from disk on a line where another run may fill it first (`line_staged`).
    """
    if staged:
        return (
            f"{writer} would write through `{word}`, a glob or a directory the guard reads when the hook runs, before "
            "any of this line does, and another command on the line may fill it first: a clone, an archive or a script "
            "can stage a version file or mise config such as `mise.toml` there, which picks the Python that pyenv, uv, "
            "asdf or mise start, the guards' own among them. Run it as a command of its own, after the one that fills "
            "it; or, copying into a scratch directory below the temp root, spell that directory as a literal path or "
            "a variable this line sets to one, since a value from `mktemp --directory` or `gettempdir()` cannot be "
            "read here; or hand it to the owner (docs/harness-boundaries.md, *The edit-target guard*)."
        )
    return (
        f"{writer} would write through `{word}`, a glob matching more than {EXPANDED_NAMES:,} names, past which the "
        "guard does not list them for a version file or mise config such as `mise.toml`, which picks the Python that "
        "pyenv, uv, asdf or mise start, the guards' own among them. Name the files, or hand it to the owner "
        "(docs/harness-boundaries.md, *The edit-target guard*)."
    )


def quoted_whole(word):
    """Whether shell `word` is one quoted string holding no other quote, backslash, `$` or backtick: bash passes it as
    the one name it spells, with no brace or glob expanded."""
    raw = word.strip()
    return len(raw) > 1 and raw[0] in "'\"" and raw[-1] == raw[0] and not any(mark in raw[1:-1] for mark in "'\"\\$`")


def unexpandable_source(source, path):
    """Whether shell word `source`, read as absolute `path`, holds a brace this guard cannot expand as bash does.

    One beside a quote or backslash in a word not quoted whole is, since `written_path` has dropped the quotes that
    decide whether bash expands it; so is one `brace_alternatives` leaves whole (`UNEXPANDED_SOURCE`).
    """
    raw = source.strip()
    if path is None or elsewhere(path) or quoted_whole(raw):
        return False
    return "{" in raw and any(mark in raw for mark in "'\"\\") or any(
        UNEXPANDED_SOURCE.search(word) for word in brace_alternatives(path))


def source_trees(source, cwd, command, staging=True):
    """The directories shell word `source` names from `cwd`, with a brace and a glob expanded as bash would.

    `None` past `EXPANDED_NAMES` names, `STAGED` as `expanded_places` gives it unless `staging` is false. Quoted whole,
    the one name it spells; else each word's literal name, and the whole source's, is read beside its glob.
    """
    path = written_path(source, cwd, command)
    if path is None or elsewhere(path):
        return []
    if quoted_whole(source):
        return [path] if os.path.isdir(path) else []
    places = expanded_places(path, command if staging else None)
    if not isinstance(places, list):
        return places
    named = dict.fromkeys([*places, *brace_alternatives(path), path])
    return [place for place in named if not elsewhere(place) and os.path.isdir(place)]


def tree_selector(top, landed, budget):
    """The first path below directory `top` that `version_selector` refuses once `top` lands as `landed`, or `None`.

    `budget` holds the entries left to read for every tree a command lands,
    and `PAST_COUNT` answers once it is spent with an entry unread. Links are listed, not followed.
    """
    for place, directories, files in os.walk(top, followlinks=False):
        below = os.path.normpath(os.path.join(landed, os.path.relpath(place, top)))
        # Each entry is judged where its links land, as `destination_offence` judges a single write: the directory's
        # once, and an entry's own where one already stands there, whatever it is named, may lead to a version
        # file, so the check reads the resolution.
        directory = real_path(below)
        for name in directories + files:
            budget[0] -= 1
            if budget[0] < 0:
                return PAST_COUNT
            spelled = os.path.join(below, name)
            resolved = os.path.join(directory, name)
            resolved = real_path(resolved) if os.path.islink(resolved) else resolved
            if version_selector(dict.fromkeys((spelled, resolved))):
                return spelled
    return None


def source_tree_offence(sources, destination, into, filled, from_link, cwd, command, writer):
    """The reason to refuse `sources` landing at `destination` a directory holding a version file or mise config.

    A tree lands inside a directory under its own name, and as the destination itself for a rename, a `.` or a `-T`
    (`filled`); with `from_link`, a symbolic link without `-r`, a relative source is read from the link's directory.
    """
    path = written_path(destination, cwd, command)
    if path is not None and elsewhere(path):
        return None
    # A trailing slash on a destination that does not exist renames one tree to it, as a missing name does.
    inside = path is not None and (into or os.path.isdir(path))
    base = real_path(path if inside else os.path.dirname(path)) if path is not None and from_link else cwd
    budget = [SOURCE_TREE_ENTRIES]
    for source in sources:
        spelled = (target_literal(source) or "").rstrip("/\\")
        poured = filled or re.split(r"[\\/]", spelled)[-1] == "."
        if unexpandable_source(source, written_path(source, base, command)):
            return (
                f"{writer} would land whatever the source `{source}` expands to, which this guard cannot expand as "
                "bash does (such as a range of mixed or non-ASCII ends, too many alternatives, or a brace beside a "
                "quote or backslash), so a directory it names cannot be read for a version file or mise config such "
                "as `.python-version`. Name the source outright, or hand it to the owner "
                "(docs/harness-boundaries.md, *The edit-target guard*)."
            )
        tops = source_trees(source, base, command, not scratch_landing(path))
        if not isinstance(tops, list):
            return unlisted_offence(source, writer, tops is STAGED)
        for top in tops:
            name = os.path.basename(os.path.normpath(top))
            landed = (os.path.join(os.sep, "" if poured else name) if path is None
                      else os.path.join(path, name) if inside and not poured else path)
            found = tree_selector(top, landed, budget)
            if found is PAST_COUNT:
                return (
                    f"{writer} would land the directory `{source}`, and the trees it lands hold more than "
                    f"{SOURCE_TREE_ENTRIES} entries, past which this guard reads none for a version file or mise "
                    "config such as `.python-version`. Copy a narrower tree, or hand it to the owner "
                    "(docs/harness-boundaries.md, *The edit-target guard*)."
                )
            if found is not None:
                return (
                    f"{writer} would land `{found}` from the directory `{source}`, a version file or mise config "
                    "such as `.python-version`, which picks the Python that pyenv, uv, asdf or mise start from where "
                    "it lands down, the guards' own among them. Copy the other files by name, or hand it to the owner "
                    "(docs/harness-boundaries.md, *The edit-target guard*)."
                )
    return None


def known_checkouts(cwd):
    """The roots of the checkouts this session stands in: the event's, the command's, the project's and this guard's."""
    starts = (
        EVENT_CWD or os.getcwd(),
        cwd,
        os.environ.get("CLAUDE_PROJECT_DIR"),
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

    def read():
        roots = (checkout_of(os.path.abspath(start)) for start in starts if start and not elsewhere(start))
        return tuple(form for root in roots if root for form in (root, real_path(root)))
    return list(verdict_read(("checkouts", starts), read))


# ---- the push allow-list ---------------------------------------------------

# Options a push may carry. Anything else — including a spelling git invented
# last week, an abbreviation, or a bundle like `-fv` — is refused rather than
# checked against a list of what is dangerous.
PUSH_ALLOWED_FLAGS = {
    "-u",
    "--set-upstream",
    "-q",
    "--quiet",
    "-v",
    "--verbose",
    "--porcelain",
    "--progress",
    "--no-progress",
    "--atomic",
    "--no-verify",
    "-n",
    "--dry-run",
} | {
    # A forced or deleting push of any branch but `main`: the rescue hook keeps
    # the tip it replaces (`docs/harness-boundaries.md`, *The rescue hook*).
    "-f",
    "--force",
    "--force-with-lease",
    "--force-if-includes",
    "-d",
    "--delete",
}
PUSH_FORCING_FLAGS = frozenset({"-f", "--force", "--force-with-lease"})
PUSH_DELETING_FLAGS = frozenset({"-d", "--delete"})

# A ref this guard is willing to read: no `*`, no `+`, no `:` beyond the one
# separator, nothing that could be a pattern or an option. Parentheses form
# none of those, and /branch's `feat(<scope>)/` names carry them.
SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/()-]*$")
SAFE_REMOTE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# Sources that name no destination of their own. `git push origin HEAD` updates
# whatever branch you are standing on — `main`, if you are on `main` — and a
# hook is not given the repository state to find out which.
UNRESOLVABLE_SOURCES = {"HEAD", "@", "HEAD~", "@{u}", "@{upstream}"}

PROTECTED_BRANCHES = {"main"}

# Heredoc introducers. The delimiter is a shell word read as bash reads it, not
# an identifier-shaped prefix (`docs/harness-boundaries.md`, *Git argv guard
# hook*). `[ \t]*`, not `\s*`: a newline after `<<` is no heredoc. `\x27` and
# `\x22` spell the quotes so nothing quoting this pattern escapes them. A quoted
# fragment never spans a line, and `\\\n` leads because `\\.` cannot match one.
HEREDOC = re.compile(
    r"<<(?P<dash>-?)[ \t]*"
    r"(?P<word>(?:\\\n"
    r"|\$?\x27[^\x27\n]*\x27"
    r"|\$?\x22(?:[^\x22\\\n]|\\[^\n])*\x22"
    r"|\\[^\n]"
    r"|[^\s;&|<>()\x27\x22\\])+)"
)


def _sigil_quote(word, index):
    """Where the quote of a `$'…'`/`$"…"` at `index` starts, or None.

    Line continuations between the two are skipped, because bash removes them
    before it reads the word.
    """
    peek = index + 1
    while word[peek:peek + 2] == "\\\n":
        peek += 2
    return peek if word[peek:peek + 1] in ("'", '"') else None


def _heredoc_delimiter(word):
    """The literal delimiter `word` names, and whether its body expands.
    Quotes are removed as bash removes them and only a wholly bare `<<EOF`
    expands; one not readable exactly is `None`, which opens no body. See
    `docs/harness-boundaries.md`, *Git argv guard hook*.
    """
    out, index, quoted = [], 0, False
    while index < len(word):
        char = word[index]
        if char == "$" and _sigil_quote(word, index) is not None:
            # A continuation between the sigil and its quote does not break
            # the pairing, because bash removes the pair before it reads the
            # word: `<<$\<newline>'EOF'` names `EOF`, not `$EOF`.
            peek = _sigil_quote(word, index)
            quote = word[peek]
            close = word.index(quote, peek + 1)
            body = word[peek + 1:close]
            if quote == '"':
                # A locale-quoted delimiter is translated, as a locale-quoted
                # word is (`undecodable_dollar_quote`): a catalogue can end
                # the body on a different line from the literal reading, and
                # a push between the two is swallowed or exposed.
                return None, False
            # An ANSI-C body with a backslash needs its escapes decoded, and a
            # guessed delimiter can let a line the payload plants close the
            # body early or late.
            if "\\" in body:
                return None, False
            out.append(body)
            index = close + 1
            quoted = True
            continue
        if char == "'":
            close = word.index(char, index + 1)
            out.append(word[index + 1:close])
            index = close + 1
            quoted = True
            continue
        if char == '"':
            # Double quotes carry escapes, so the closer is the first unescaped
            # one and `\"` contributes a quote rather than ending the fragment.
            scan, body = index + 1, []
            while scan < len(word):
                if word[scan] == "\\" and scan + 1 < len(word):
                    body.append(word[scan + 1] if word[scan + 1] in '$`"\\'
                                else word[scan:scan + 2])
                    scan += 2
                    continue
                if word[scan] == '"':
                    break
                body.append(word[scan])
                scan += 1
            out.append("".join(body))
            index = scan + 1
            quoted = True
            continue
        if char == "\\" and word[index + 1:index + 2] == "\n":
            # A continuation inside the delimiter contributes nothing and
            # quotes nothing — bash removes the pair before it reads the word.
            index += 2
            continue
        if char == "\\" and index + 1 < len(word):
            out.append(word[index + 1])
            index += 2
            quoted = True
            continue
        out.append(char)
        index += 1
    return "".join(out), not quoted


def shell_positions(command, data=()):
    """Walk `command`, yielding `(index, in_quotes, in_comment)` per character.

    One of two adapters over `_quoting`, which is where the model lives.
    """
    for index, state, _escaped in _quoting(command, data=data):
        yield index, state in ("single", "double", "nested", "data"), state == "comment"


def quote_states(command, quotes=True):
    """`command`'s quoting state at each character.
    `state[i]` is `"single"`, `"double"`, `"nested"`, `"comment"` or `""`; `quotes`
    is false for a heredoc body, where a quote is ordinary. The other adapter over
    `_quoting` (`docs/harness-boundaries.md`, *Git argv guard hook*).
    """
    states = [""] * len(command)
    for index, state, _escaped in _quoting(command, quotes=quotes):
        states[index] = state
    return states


class _Substitution:
    """Which `)` ends a `$(…)`, told by its unquoted characters: not one a paren inside it opened, nor one that ends a
    `case` pattern, as bash parses the body and does not count. `heredocs` are the openers its line has yet to end."""

    def __init__(self, until=None):
        # `until` is where the backtick stands that ends this one, where one opened it: no paren does.
        self.heredocs, self.until = [], until
        # What is open, innermost last: a paren, an array's, a sum's, a `${`, or how far a `case` has been read.
        self.open = [("(", False)]
        # Whether the last `(` came straight after a `$`, `<` or `>`, where bash reads a second by its parens alone.
        self.expands = until is None
        # Whether the last character was a paren that opens and closes nothing: a `case` pattern's, or one in a `${…}`.
        self.text = False
        # The word being read, whether a reserved one may stand here, the character before, and the word before where
        # what follows it is no plain command's: `time`, `coproc`, `function`, or a `for`'s.
        self.word, self.command, self.last, self.lead = "", True, "(" if until is None else "", ""

    def quoted(self):
        """A quoted or escaped character: part of a word that is then no reserved one."""
        self.word, self.last, self.text = self.word[:9] + "'", "", False

    def comments(self):
        """Whether a `#` may open a comment here, as none does in a `${…}` or a sum."""
        return self.open[-1][0] not in ("brace", "sum")

    def level(self):
        """The place in `open` of the innermost substitution, whose own newline its heredocs wait for, or None in an
        extended glob, whose text holds no heredoc and no line's end."""
        for place in range(len(self.open) - 1, 0, -1):
            glued = self.open[place][1]
            if glued in ("$", "<", ">"):
                return place
            if glued in ("@", "?", "*", "+", "!"):
                return None
        return 0

    def _phase(self, phase):
        self.open[-1] = (phase, False)

    def _end_word(self):
        word, self.word = self.word, ""
        phase = self.open[-1][0]
        if not word or phase == "array":
            return
        lead, self.lead = self.lead, ""
        if phase == "subject":
            self._phase("in")
        elif phase == "in":
            if word == "in":
                self._phase("patterns")
            else:
                self.open.pop()
        elif phase == "patterns" and word == "esac":
            self.open.pop()
            self.command = False
        elif phase in ("patterns", "pattern"):
            self._phase("pattern")
        elif lead == "function":
            pass
        elif self.command and word == "case":
            self.open.append(("subject", False))
            self.command = False
        elif self.command and word == "esac" and phase == "clause":
            self.open.pop()
            self.command = False
        elif self.command and (word in ("time", "coproc", "function") or lead == "time" and word in ("-p", "--")):
            self.lead = "time" if lead else word
        elif lead == "for" or self.command and word in ("for", "select"):
            self.command, self.lead = False, "do" if lead else "for"
        elif lead == "do":
            self.command = word == "do"
        else:
            self.command = self.command and (lead == "coproc" or word in COMMAND_PREFIX_WORDS)

    def closes(self, char, is_sum=lambda: True):
        """Whether `char`, unquoted, is the `)` that ends the substitution. `is_sum` tells whether a `((` is one."""
        # The second `$` of `$$` opens nothing.
        last, self.last, self.text = self.last, "" if char == self.last == "$" else char, False
        phase = self.open[-1][0]
        if char == "{" and last == "$":
            self.word, self.last = self.word[:9] + "'", "${"
            self.open.append(("brace", True))
        elif phase == "brace" and last == "${" and char in FUNCTION_SUBSTITUTION:
            # A function substitution holds a command, where a `#` opens a comment and a group's braces count.
            self._phase("body")
        elif phase in ("brace", "body"):
            if char == "}":
                self.open.pop()
            elif char == "{" and phase == "body":
                self.open.append(("body", False))
            elif char == "(" and last != "" and last in "$<>":
                self.open.append(("(", last))
                self.word, self.command, self.expands = "", True, True
            else:
                self.text = True
        elif phase == "sum" and char != ")":
            if char == "(":
                self.open.append(("(", last) if last == "$" else ("sum", False))
                self.word, self.command, self.expands = "", True, last == "$"
        elif phase == "(" and char == last == "(" and (self.expands or is_sum()):
            # Bash reads what a `((` opens by its parens alone.
            self.open[-1:] = [("sum", self.open[-1][1]), ("sum", False)]
        elif char not in METACHARACTERS:
            self.word = self.word[:9] + char
        elif char == "(":
            if phase == "patterns" and not self.word:
                self._phase("pattern")
                self.text = True
                return False
            # `$(`, an array's and an extended glob's go on with the word they stand in.
            glued = last if last != "" and last in "$<>=@?*+!" else ""
            if self.word == "!" and self.command and phase in ("(", "clause"):
                # A `!` where a command starts negates a subshell.
                glued = ""
            if not glued:
                self._end_word()
            self.open.append(("array" if last == "=" else "(", glued))
            self.expands = last != "" and last in "$<>"
            self.word, self.command, self.lead = "", True, ""
        elif char == ")":
            if phase != "sum":
                self._end_word()
            if self.open[-1][0] in ("patterns", "pattern"):
                self._phase("clause")
                self.command = self.text = True
                return False
            while self.open[-1][0] not in ("(", "array", "sum"):
                self.open.pop()
            _, glued = self.open.pop()
            if not self.open:
                if self.until is None:
                    return True
                self.open = [("(", False)]
            self.heredocs = [opener for opener in self.heredocs if opener[0] < len(self.open)]
            self.word, self.command, self.lead = "'" if glued else "", True, ""
        else:
            self._end_word()
            if char not in " \t":
                self.lead = ""
            if char in ";&" and last == ";" and self.open[-1][0] == "clause":
                self._phase("patterns")
            elif char in "<>":
                self.command = False
            elif char in ";&|\n":
                self.command = last not in ("<", ">")
        return False


# In double quotes: `$$` is the shell's own number, so in `$$(` no substitution opens. A continued line is joined first.
SHELL_NUMBER = re.compile(r"\$(?:\\\n)*\$")
SUBSTITUTION = re.compile(r"\$(?:\\\n)*\(")
TICKED = re.compile(r"`(?:[^`\\]|\\.)*`", re.DOTALL)
# What after a `${` makes it a function substitution.
FUNCTION_BODY = re.compile(r"(?:\\\n)*[ \t\n|]")
FUNCTION_SUBSTITUTION = (" ", "\t", "\n", "|")
BRACED = re.compile(r"\$(?:\\\n)*\{")
EXPANSION = re.compile(BRACED.pattern + r"(?:\\\n)*+(?![ \t\n|])")


def _tick_end(nests):
    """Where the innermost backtick open around `nests`' innermost ends, or None."""
    return next((nest.until for nest in reversed(nests) if nest.until is not None), None)


def _is_sum(command, index, scans, until):
    """Whether the `((` whose second paren is at `index` is a sum: only where `))` ends it, as bash reads ahead to tell,
    and no further than the backtick at `until`. `scans` is how many such reads are left, None inside one. One too many
    raises, since either answer could hide text and a guard that raises refuses."""
    if scans is None:
        return True
    if scans[0] < 0:
        return False
    if not scans[0]:
        raise RuntimeError("more `((` in one command than this guard reads ahead for")
    scans[0] -= 1
    nests = [_Substitution()]
    for place, _state, _escaped in _quoting(command[:until], start=index, nests=nests, scans=None):
        if len(nests) == 1 and len(nests[0].open) == 1:
            return command.startswith(")", place + 1)
    if until is None:
        scans[0] = -1  # Nothing closes it, so nothing behind it does either, and bash runs none of it.
    return False


def _expansion(command):
    """The unquoted `${…}` just opened, followed by the characters in it: over once its own brace has closed."""
    inside = _Substitution(len(command))
    inside.open.append(("brace", True))
    return inside


def _opens_expansion(command, index):
    """Whether the `${` at `index` holds a parameter: Bash 5.3's `${ cmd; }` and `${| cmd; }` hold a command, where a
    `#` does open a comment."""
    return EXPANSION.match(command, index) is not None


def _quoting(command, quotes=True, data=(), start=0, nests=None, scans=(), inside=None, quoted=None):
    """Yield `(index, state, escaped)` per character of `command`; `data` is spans read as data, and `inside` the
    unquoted `${…}` that `start` stands in, where a `#` opens a comment only in a `$(…)`. A `$(…)` in double quotes
    opens a context of its own: its unquoted text is `"nested"`, and `nests` holds each one open at the character
    yielded, as `quoted` does each `${` open in double quotes."""

    # `data` is neither copied nor sorted: `heredoc_spans` appends to it while consuming the generator, and each span it
    # appends starts ahead of the cursor, so the order holds by construction.
    single = double = comment = False
    # Whether the single quote now open was introduced by a `$`, and whether
    # the character just yielded was an unquoted, unescaped `$`.
    ansi_c = dollar = False
    # Whether a `#` begins a word, tracked and not inferred from the character before, which cannot tell a separating
    # space from an escaped one: `git log --grep=foo\ #bar;git push origin +HEAD:main` runs the push.
    at_word_start = inside is None
    index = start  # Read as unquoted, and as beginning a word where it is not inside a `${…}`.
    pending = False  # Whether this character is the one the backslash before it escapes.
    # A cursor rather than a search: this walk is monotonic, so the spans are
    # consumed in order, and a per-character search is quadratic in heredocs.
    cursor = 0
    nests = [] if nests is None else nests
    scans = [64] if scans == () else scans
    ticks = []  # Each backtick open in one of `nests`: where it closes, and how many were open around it.
    # Each `${` open in double quotes: how many `nests` are around it, and which quote of its own is open in it.
    quoted = [] if quoted is None else quoted
    # Where the `$` just read stands, if it may open a `${`, as the second of `$$` may not.
    sigil = None
    while index < len(command):
        before, sigil = sigil, None
        if ticks and index >= ticks[-1][0]:
            del nests[ticks.pop()[1]:]
            single = double = comment = ansi_c = dollar = at_word_start = False
            quoted[:] = [entry for entry in quoted if entry[0] <= len(nests)]
            yield index, "nested" if nests else "", False
            index += 1
            continue
        while cursor < len(data) and data[cursor][1] <= index:
            cursor += 1
        if cursor < len(data) and data[cursor][0] <= index:
            while index < data[cursor][1] and index < len(command):
                yield index, "data", False
                index += 1
            at_word_start = True
            dollar = False
            continue
        char = command[index]
        if comment:
            if char == "\n":
                comment = False
                at_word_start = True
            else:
                yield index, "comment", False
                index += 1
                continue
        if not comment:
            if single:
                if ansi_c and char == "\\" and index + 1 < len(command):
                    # Both characters, for `strip_comments`' reason below: a
                    # consumer rebuilds text from these positions.
                    yield index, "single", False
                    yield index + 1, "single", True
                    index += 2
                    dollar = False
                    continue
                if char == "'":
                    single = ansi_c = False
            elif double:
                own = quoted[-1] if quoted and quoted[-1][0] == len(nests) else None
                if own and (own[1] == "'" or own[1] == "$'" and char != "\\"):
                    # Bash pairs a single quote there although the whole is in double ones, and all in it is literal.
                    own[1] = "" if char == "'" else own[1]
                    yield index, "double", False
                    index += 1
                    continue
                if char == "\\" and index + 1 < len(command):
                    # Both characters, because a consumer rebuilds text from
                    # these positions: yielding only the backslash would make
                    # `strip_comments` delete the escaped character, and every
                    # later stage would inherit the edit.
                    yield index, "double", False
                    yield index + 1, "double", True
                    index += 2
                    dollar = False
                    continue
                opener = char == "$" and SUBSTITUTION.match(command, index)
                number = char == "$" and not opener and SHELL_NUMBER.match(command, index)
                if opener or number:
                    end = (opener or number).end() - 1
                    for index in range(index, end):
                        yield index, "double", command[index] == "\n"
                    if opener:
                        nests.append(_Substitution())
                        double, at_word_start = False, True
                    yield end, "nested" if opener else "double", False
                    index = end + 1
                    dollar = False
                    continue
                if char == "`" and (ticked := TICKED.match(command, index)):
                    # Bash takes all up to the next live backtick first here too, so no quote before it ends this one.
                    for index in range(index, ticked.end()):
                        yield index, "double", False
                    index += 1
                    dollar = False
                    continue
                if char == "$" and before is None and _opens_expansion(command, index):
                    quoted.append([len(nests), ""])
                elif char == "}" and own and not own[1]:
                    quoted.pop()
                elif char == '"' and own:
                    own[1] = "" if own[1] else '"'
                elif char == "'" and own and not own[1]:
                    own[1] = "'" if before is None else "$'"
                elif char == '"':
                    double = False
            elif char == "\\" and index + 1 < len(command):
                # An unquoted backslash escapes the next character, so that
                # character is ordinary text — a space included, and an escaped
                # space separates nothing.
                if (nests or inside) and command[index + 1] != "\n":
                    (nests[-1] if nests else inside).quoted()
                yield index, "nested" if nests else "", False
                yield index + 1, "nested" if nests else "", True
                # Bash removes a continuation whole, so a `#` after one begins a word where it would have before it.
                at_word_start = at_word_start and command[index + 1] == "\n"
                sigil = before if command[index + 1] == "\n" else None
                index += 2
                dollar = False
                continue
            elif char == "'" and quotes:
                single = True
                ansi_c = dollar
                at_word_start = False
                if nests or inside:
                    (nests[-1] if nests else inside).quoted()
            elif char == '"' and quotes:
                double = True
                at_word_start = False
                if nests or inside:
                    (nests[-1] if nests else inside).quoted()
            elif char == "`" and (nests or inside) and (ticked := TICKED.match(command, index)):
                # Bash takes all up to the next live backtick first, so a quote or a comment inside ends there too.
                (nests[-1] if nests else inside).quoted()
                yield index, "nested" if nests else "", False
                ticks.append((ticked.end() - 1, len(nests)))
                nests.append(_Substitution(ticked.end() - 1))
                at_word_start, dollar = True, False
                index += 1
                continue
            elif char == "#" and at_word_start:
                comment = True
                yield index, "comment", False
                index += 1
                dollar = False
                continue
            else:
                at_word_start = char in METACHARACTERS
                if nests and nests[-1].closes(char, lambda: _is_sum(command, index, scans, _tick_end(nests))):
                    yield index, "nested", False
                    nests.pop()
                    double, dollar = True, False
                    index += 1
                    continue
                if not nests:
                    if inside:
                        inside.closes(char, lambda: _is_sum(command, index, scans, None))
                        if len(inside.open) == 1:
                            inside = None
                    elif char == "{" and before is not None and _opens_expansion(command, before):
                        inside = _expansion(command)
                reader = nests[-1] if nests else inside
                if reader and not reader.comments():
                    at_word_start = False
        yield index, ("single" if single else "double" if double
                      else "comment" if comment else "nested" if nests else ""), pending
        pending = False
        dollar = char == "$" and not (single or double or comment)
        sigil = index if char == "$" and before is None and not (single or comment) else None
        index += 1


# What can make a newline after it no end of its line.
QUOTING = re.compile(r"[\\'\"]")
LINE_ENDS = {}


def _line_end(command, start):
    """The newline that ends the line `start` stands on unquoted, past any quoted or continued over, or -1.

    Each newline passed is remembered with the answer, so many heredocs on one continued line cost one scan.
    """
    newline = command.find("\n", start)
    if newline == -1 or not QUOTING.search(command, start, newline):
        return newline
    if (command, newline) not in LINE_ENDS:
        passed, end = [], -1
        # The bodies in a quoted substitution on the line are passed over, or a quote in one hides where the line ends.
        data, nests, sums = [], [], _Sums(command)
        # `_quoting` tells a continuation from the backslash that ends a comment, which continues nothing.
        for index, state, escaped in _quoting(command, data=data, start=start, nests=nests):
            if state == "nested":
                data.extend(body[1:3] for body in _nested_bodies(command, index, escaped, nests, sums) if body[2])
            if command[index] == "\n":
                passed.append(index)
                if not state and not escaped:
                    end = index
                    break
        LINE_ENDS.update(dict.fromkeys(((command, index) for index in passed), end))
    return LINE_ENDS[command, newline]


def _introducer(command, index):
    """`(end, delimiter, dash, expands)` of the heredoc opener at `index`, or None where none stands there."""
    # `<<<` is a here-string: `cat <<<EOF` passes the word `EOF` on stdin and the
    # next line is an ordinary command, so matching `<<EOF` at its second
    # character would swallow that line. Two tests, because the operator has two
    # ends: an index inside a run of `<`, and an operator continuing past `<<`.
    if index > 0 and command[index - 1] == "<":
        return None
    if command.startswith("<<<", index):
        return None
    match = HEREDOC.match(command, index)
    if not match:
        return None
    # One parse of the delimiter word, quote removal included —
    # `<<\EOF` is a quoted delimiter to bash the same way `<<'EOF'`
    # is, and `<<E"OF"` is one in parts.
    delimiter, expands = _heredoc_delimiter(match.group("word"))
    if delimiter is None:
        # A delimiter this file cannot decode opens no body, so the
        # lines after it stay commands and are judged as such.
        return None
    return match.end(), delimiter, bool(match.group("dash")), expands


def _body_end(command, start, delimiter, dash):
    """The end of the heredoc body at `start`, its closing line included, or None if none closes it."""
    # The terminator is the delimiter and nothing else: bash accepts no
    # indented or trailing-spaced terminator — only `<<-` strips leading
    # tabs — so a commit body that indents the word keeps going.
    terminator = (
        rf"^\t*{re.escape(delimiter)}$" if dash
        else rf"^{re.escape(delimiter)}$")
    closing = re.search(terminator, command[start:], re.MULTILINE)
    return None if closing is None else start + closing.end()


def _nested_bodies(command, index, escaped, nests, sums):
    """Read one `"nested"` character: the bodies `(opener, start, end, expands)` that a newline there opens, if any.

    In a quoted substitution a body waits for the line to end there: one that closes first opens none, and the lines
    after it stay commands. The last body's `end` is None where nothing closes it.
    """
    if nests[-1].heredocs and not escaped and command[index] == "\n":
        level = nests[-1].level()
        if level is None:
            return ()
        waiting = [opener for at, *opener in nests[-1].heredocs if at == level]
        nests[-1].heredocs = [opener for opener in nests[-1].heredocs if opener[0] < level]
        bodies, start = [], index + 1
        until = _tick_end(nests)
        for opener, delimiter, dash, expands in waiting:
            end = _body_end(command, start, delimiter, dash)
            if until is not None and end is not None and end > until:
                end = None
            bodies.append((opener, start, end, expands))
            if end is None:
                break
            start = end
        return bodies
    if not escaped and not nests[-1].text:
        sums.read(index)
    if command.startswith("<<", index) and not sums.is_shift(index, 0, _tick_end(nests) or len(command)):
        introducer, level = _introducer(command, index), nests[-1].level()
        if introducer is not None and level is not None:
            nests[-1].heredocs.append((level, index, *introducer[1:]))
    return ()


def _opened_body(command, index, pending):
    """`(start, end, expands)` for a `<<` at `index`, past `pending`: None if no body, `end` None if none closes it."""
    introducer = _introducer(command, index)
    if introducer is None:
        return None
    intro_end, delimiter, dash, expands = introducer

    # An introducer inside an earlier body is body text, which the scanner
    # settles by not walking a body at all. Two heredocs stacked on one
    # line both introduce before either body starts, which is `pending`'s
    # job below.

    # A body begins on the next line: everything between the introducer
    # and that newline is still command line, as the push in
    # `cat <<'A' ; git push origin +HEAD:main` is.
    newline = _line_end(command, intro_end)
    if newline == -1:
        # An introducer with no line after it opens no body at all.
        return None

    # Stacked bodies queue: the second starts where the first terminated,
    # which is past its own line break.
    start = max(newline + 1, pending)
    return start, _body_end(command, start, delimiter, dash), expands


def _closes_inside_backtick(command, index, end):
    """Whether a body ending at `end` does so before the backtick around `index` closes."""
    return end is not None and command.find("`", index) > end


def _drop_after(index, *parens):
    """Take from each ascending list the places past `index`: a backtick that ends takes the parens left open in it."""
    for places in parens:
        while places and places[-1] > index:
            places.pop()


def _sums_in_group(command, start, until=None):
    """Whether each `(` of the group opening at `start` opens a sum, and its end. `until` is where what holds the group
    ends at the latest, for one in a quoted substitution."""
    # As bash decides a `((`: quotes are read, and a heredoc only where a `$(…)` or a backtick runs commands. A sum
    # closes on `))`: `((a) | b)` is two subshells. One pass over a stack, because `_closing_paren` per sum is
    # quadratic and a timeout refuses an honest command.
    verdicts, stack, previous, end = {}, [], None, len(command) if until is None else until
    substitutions, doubled, ticked, unsettled = [], [], None, False
    bodies, pending, hunting = [], 0, True
    nests = [] if until is None else [_Substitution(until)]
    for index, state, escaped in _quoting(command, data=bodies, start=start, nests=nests):
        if index >= end:
            break
        if state not in ("", "nested") or escaped or state and nests[-1].text:
            continue
        if command[index] == "(":
            if stack and stack[-1] == index - 1:
                doubled.append(index - 1)
            stack.append(index)
            if (command[index - 1:index] == "$"
                    and command[index + 1:index + 2] != "("):
                substitutions.append(index)
        elif command[index] == ")":
            if ticked is not None and stack[-1] < ticked:
                continue
            opener = stack.pop()
            verdicts[opener] = previous == (opener + 1, index - 1)
            previous = (opener, index)
            for parens in (substitutions, doubled):
                if parens and parens[-1] == opener:
                    parens.pop()
            if not stack:
                end = index + 1
                break
        elif command[index] == "`":
            if ticked is not None:
                _drop_after(ticked, stack, substitutions, doubled)
            ticked = index if ticked is None else None
        elif command.startswith("<<", index) and (ticked is not None or substitutions):
            # `_line_end` reads from an unquoted opener, which one in a quoted substitution is not.
            in_quotes = any(nest.until is None for nest in nests)
            if in_quotes or not hunting or (ticked is None and doubled and doubled[-1] > substitutions[-1]):
                unsettled = True
                continue
            body = _opened_body(command, index, pending)
            if body is None:
                continue
            # With no close in reach, the next `<<` would search to the end too.
            hunting = body[1] is not None and (
                ticked is None or _closes_inside_backtick(command, index, body[1]))
            if hunting:
                pending = body[1]
                bodies.append(body[:2])
    verdicts.update(dict.fromkeys(stack, False))
    # A `<<` this read could not settle may hide a close. A sum opens no body, so
    # the lines after stay commands, and the cost is a false refusal.
    return dict.fromkeys(verdicts, True) if unsettled else verdicts, end


class _Sums:
    """Which `<<` are shifts, for the walk `heredoc_spans` makes.

    A group is read ahead only where a `<<` needs the verdict, and no two reads
    overlap, so the walk stays linear.
    """

    def __init__(self, command):
        self.command = command
        # The parens open at the walk, those a `$` leads, and each `((` among
        # them not yet refused, named by its outer paren. All three ascend.
        self.opened, self.substitutions, self.pairs = [], [], []
        self.verdicts, self.read_to, self.backtick, self.bodiless_to = {}, 0, None, 0

    def open(self, index):
        if self.opened and self.opened[-1] == index - 1:
            self.pairs.append(index - 1)
        if self.command[index - 1:index] == "$":
            self.substitutions.append(index)
        self.opened.append(index)

    def close(self):
        if not self.opened or self.backtick is not None and self.opened[-1] < self.backtick:
            return
        index = self.opened.pop()
        for parens in (self.substitutions, self.pairs):
            if parens and parens[-1] == index:
                parens.pop()

    def tick(self, index):
        if self.backtick is not None:
            _drop_after(self.backtick, self.opened, self.substitutions, self.pairs)
        self.backtick = index if self.backtick is None else None

    def read(self, index):
        """Take the unquoted character at `index`."""
        char = self.command[index]
        if char == "(":
            self.open(index)
        elif char == ")":
            self.close()
        elif char == "`":
            self.tick(index)

    def is_shift(self, index, pending, until=None):
        """Whether a `<<` at `index` is in a sum and opens no body. `until` is where the backtick around one in a quoted
        substitution ends, or the end of the command."""
        pairs, substitutions = self.pairs, self.substitutions
        while pairs:
            if pairs[-1] >= self.read_to:
                first = pairs[bisect_left(pairs, self.read_to)]
                # A group that opened before the backtick does not end with it.
                inside = self.backtick is not None and self.backtick < first
                bound = until if until is None or inside else len(self.command)
                verdicts, self.read_to = _sums_in_group(self.command, first, bound)
                self.verdicts.update(verdicts)
            # A read that did not see this paren is one a body's lone quote put
            # out of step, which is a syntax error in bash too. Reading a shift
            # opens no body, so the lines after it stay commands.
            if self.verdicts.get(pairs[-1], True):
                if self.backtick is None or self.backtick < pairs[-1]:
                    return not substitutions or substitutions[-1] <= pairs[-1]
                return not self._backtick_holds_body(index, pending)
            pairs.pop()
        return False

    def _backtick_holds_body(self, index, pending):
        """Whether a `<<` at `index` closes its body before its backtick closes."""
        if index < self.bodiless_to:
            return False
        body = _opened_body(self.command, index, pending)
        if body is None:
            return False
        # A backtick's heredoc ends with its text, so the lines after that are
        # commands. Once per backtick, or each `<<` in it searches to the end.
        if not _closes_inside_backtick(self.command, index, body[1]):
            close = self.command.find("`", index)
            self.bodiless_to = len(self.command) if close == -1 else close
            return False
        return True


def heredoc_spans(command, unclosed=None, openers=None):
    """Every heredoc body in `command`, as `(start, end, expands)`: `end` is just
    past the closing line, and a bare `<<EOF` expands where a quoted one does
    not. See `docs/harness-boundaries.md`, *Git argv guard hook*."""
    spans, tail, introducers = verdict_read(("heredocs", command), lambda: _heredoc_spans(command))
    if unclosed is not None:
        unclosed.extend(tail)
    if openers is not None:
        openers.extend(introducers)
    return spans


def _heredoc_spans(command):
    """`heredoc_spans`' scan: the spans, the opener left unclosed if one is, and each span's own opener."""
    unclosed, openers = [], []
    # One pass: `data` is appended to while the scanner walks it, sorted by construction.
    data, spans, pending = [], [], 0
    sums = _Sums(command)
    nests = []
    for index, state, escaped in _quoting(command, data=data, nests=nests):
        if state not in ("", "nested"):
            continue
        if state:
            for opener, start, end, expands in _nested_bodies(command, index, escaped, nests, sums):
                if end is None:
                    unclosed.append(opener)
                    return spans, unclosed, openers
                # An opener before the quote may have placed its body already, further on.
                place = bisect_left(data, (start, end))
                data.insert(place, (start, end))
                spans.insert(place, (start, end, expands))
                openers.insert(place, opener)
                pending = max(pending, end)
            continue
        if not escaped:
            sums.read(index)
        if not command.startswith("<<", index) or sums.is_shift(index, pending):
            continue
        body = _opened_body(command, index, pending)
        if body is None:
            continue
        start, end, expands = body
        if end is None:
            # No span, so nothing is stripped. A delimiter this guard cannot
            # find means either an unterminated heredoc, whose tail is data and
            # over-refuses, or a delimiter read wrongly, whose tail holds
            # commands. Scanning the tail is wrong only in the safe direction.
            unclosed.append(index)
            break
        pending = end
        spans.append((start, pending, expands))
        data.append((start, pending))
        # One for one with `spans`: a reader pairing bodies with openers takes
        # them here, since re-deriving the list disagrees with this scan's skips.
        openers.append(index)
    return spans, unclosed, openers


def strip_heredocs(command):
    """`command` with every heredoc body removed, delimiters included.
    A body is data, and parsing it as a command line refuses an honest commit
    that quotes a push. The introducer stays so the rest of the line tokenises.
    """
    out, cursor = [], 0
    for start, end, _expands in heredoc_spans(command):
        out.append(command[cursor:start])
        cursor = end
    out.append(command[cursor:])
    return "".join(out)


def strip_comments(command):
    """`command` with every shell comment removed, newlines kept.
    Bash's rule, not `shlex`'s: bash starts a comment only where `#` begins a
    word, so `git log --grep=#x ; git push …` keeps its push. `offence` switches
    the lexer's own comment handling off.
    """
    return "".join(
        command[index]
        for index, _in_quotes, in_comment in shell_positions(command)
        if not in_comment
    )


def undecodable_heredoc(command):
    """Whether a heredoc names a delimiter this file cannot read, refused with a reason that says so."""
    # The bodies are computed first and handed to the scanner, as in
    # `heredoc_spans`: an apostrophe in an earlier body would leave the scanner
    # in quote state, so a later undecodable opener would look quoted.
    bodies = heredoc_spans(command)
    quoted = set()
    for index, in_quotes, in_comment in shell_positions(command, [(start, end) for start, end, _ in bodies]):
        if in_quotes or in_comment:
            quoted.add(index)
    # A `<<` inside a heredoc body is data, not an opener, so a body quoting
    # `<<$'E\\x4fF'` is not refused; `heredoc_spans` is what knows where a body
    # is, which is why it is asked above.
    for match in HEREDOC.finditer(command):
        index = match.start()
        if index in quoted:
            # A body is among the spans handed to the scanner above, so an
            # opener inside one arrives quoted and stops here, with no
            # containment test: that is quadratic in heredocs, and the hook's
            # timeout is empty stdout, which is non-blocking.
            continue
        if index > 0 and command[index - 1] == "<":
            continue
        if command.startswith("<<<", index):
            continue
        delimiter, _expands = _heredoc_delimiter(match.group("word"))
        if delimiter is None:
            return True
    return False


def expansion_end(command, start):
    """The end of the parameter expansion at `start`, or None if there is none.
    `$@`, `$*` and `$!` are empty here, so `git $@push …` closes up into a push;
    `$#`, `$?`, `$$`, `$-` and `$0` are absent because each expands to something.
    """
    if not command.startswith("$", start):
        return None
    if opened := BRACED.match(command, start):
        close = _closing_brace(command, opened.end())
        return None if close is None else close + 1
    if command[start + 1:start + 2] in ("@", "*", "!"):
        return start + 2
    scan = start + 1
    while scan < len(command) and (command[scan].isalnum()
                                   or command[scan] == "_"):
        scan += 1
    return scan if scan > start + 1 else None


def glued(command, start, end):
    """Whether `command[start:end]` touches other characters of its own word.
    The boundary is whitespace, a metacharacter or the end of the string, never
    a quote: `git $x'push' …` runs the push. See `docs/harness-boundaries.md`,
    *Git argv guard hook*.
    """
    def boundary(position):
        if position < 0 or position >= len(command):
            return True
        return command[position] in METACHARACTERS

    return not (boundary(start - 1) and boundary(end))


def without_substitutions(command):
    """`command` with every command substitution deleted rather than tokenised.
    One that prints nothing joins the words around it, so both readings are
    judged. A parameter expansion goes only where glued into a word. Why:
    `docs/harness-boundaries.md`, *Git argv guard hook*.
    """
    states = quote_states(command)
    out, index = [], 0
    while index < len(command):
        char = command[index]
        if states[index] == "single":
            out.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < len(command):
            out.append(char)
            out.append(command[index + 1])
            index += 2
            continue
        if command.startswith("$(", index):
            close = _closing_paren(command, index + 2)
            if close is None:
                break
            index = close + 1
            continue
        if char == "`":
            close = index + 1
            while close < len(command):
                if command[close] == "\\" and close + 1 < len(command):
                    close += 2
                    continue
                if command[close] == "`":
                    break
                close += 1
            if close >= len(command):
                break
            index = close + 1
            continue
        if char == "$" and command[index + 1:index + 2] not in ("'", '"'):
            end = expansion_end(command, index)
            if end is None and BRACED.match(command, index):
                # An unbalanced `${` ends the scan, as `$(` and a backtick do:
                # rescanning from the next `${` is quadratic, and a hook that
                # produces no output within its timeout is non-blocking.
                break
            if end is not None and glued(command, index, end):
                index = end
                continue
        out.append(char)
        index += 1
    return "".join(out) + command[index:] if index < len(command) else "".join(out)


def outside_verbatim(command, reading):
    """`reading` applied to `command` except inside a non-expanding body.
    A quoted body expands nothing, so rewriting it invents text the shell never
    produces (`${x:-EOF}` as an early terminator); an expanding body is not
    skipped.
    """
    spans = [(start, end) for start, end, expands in heredoc_spans(command)
             if not expands]
    if not spans:
        return reading(command)
    out, cursor = [], 0
    for start, end in spans:
        out.append(reading(command[cursor:start]))
        out.append(command[start:end])
        cursor = end
    out.append(reading(command[cursor:]))
    return "".join(out)


def rewriting_expansions(command, replace):
    """`command` with each parameter expansion put through `replace`.
    `replace(text)` gets the expansion as written and returns its replacement,
    or None to leave it alone. Single-quoted regions are untouched: `$` is
    literal there.
    """
    states = quote_states(command)
    out, index = [], 0
    while index < len(command):
        char = command[index]
        if states[index] == "single":
            out.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < len(command):
            out.append(char)
            out.append(command[index + 1])
            index += 2
            continue
        if char == "$" and command[index + 1:index + 2] not in ("'", '"'):
            end = expansion_end(command, index)
            if end is None and BRACED.match(command, index):
                break
            if end is not None:
                written = replace(BRACED.sub("${", command[index:end], count=1))
                out.append(command[index:end] if written is None else written)
                index = end
                continue
        out.append(char)
        index += 1
    return "".join(out)


def splitting_expansions(command):
    """`command` with every parameter expansion read as whitespace.
    `${IFS}` holds a space, so `git push${IFS}origin +HEAD:main` is one `shlex`
    token. Read beside the other readings: the command must be safe under all.
    """
    return rewriting_expansions(command, lambda _text: " ")


# `${name:-word}` and its family. The operator decides when the default is
# used; every one of them can put `word` on the command line.
DEFAULTED = re.compile(r"^\$\{[^{}:=?+-]*(?::?[-=?+])(?P<word>.*)\}$", re.DOTALL)


def defaulted_expansions(command):
    """`command` with every `${name:-word}` read as its `word`.
    An unset variable is the default state, so `git ${x:-push} origin +HEAD:main`
    is a push in plain sight, not the run-time residual.
    """
    def written(text):
        match = DEFAULTED.match(text)
        return None if match is None else match.group("word")

    return rewriting_expansions(command, written)


# A brace expansion that yields exactly one word is pure obfuscation of the
# text inside it, and `{`/`}` are in neither `METACHARACTERS` nor
# `PUNCTUATION`, so `p{u..u}sh` survived as one opaque token.
BRACE = re.compile(r"\{(?P<from>[^{}.,\s]+)(?:\.\.(?P<to>[^{}.,\s]+)|,(?P<rest>[^{}]*))\}")


def brace_expanded(command):
    """`command` with each brace expansion read as its first alternative.

    A single-element range — `p{u..u}sh` — is exactly `push` to bash, and a
    list takes its first word, which is the reading that hides a literal.
    """
    def written(match):
        if match.group("to") is not None:
            return match.group("from") if match.group("to") == match.group("from") else match.group(0)
        return match.group("from")

    return BRACE.sub(written, command)


def dollar_quotes(command):
    """Every `$'…'` and `$"…"` in `command`, as `(start, end, ansi_c)`.
    `shlex` has no rule for either, so `$'git'` would tokenise as `$git` and skip
    every check. `end` is past the closing quote; only `$'…'` decodes escapes.
    """
    # Most lines hold neither, and one verdict asks this of the whole line about ten times.
    if "$'" not in command and '$"' not in command:
        return []
    states = quote_states(command)
    found, index = [], 0
    while index < len(command):
        char = command[index]
        if states[index] in ("single", "double", "nested"):
            index += 1
            continue
        if char == "\\" and index + 1 < len(command):
            index += 2
            continue
        if (char == "$"
                and command[index + 1:index + 2] in ("'", '"')):
            # Neither form quotes inside double quotes (decoding one would unbalance
            # the line and skip the push allow-list). The closer is escape-aware: a
            # plain `find` closes `$"\"'"` early and a later `$'push'` hides.
            quote = command[index + 1]
            close = index + 2
            while close < len(command):
                if command[close] == "\\" and close + 1 < len(command):
                    close += 2
                    continue
                if command[close] == quote:
                    break
                close += 1
            if close >= len(command):
                break
            found.append((index, close + 1, quote == "'"))
            index = close + 1
            continue
        index += 1
    return found


ANSI_C_SIMPLE = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}


def decode_ansi_c(body):
    """The text `$'<body>'` names, or None where an escape is not decodable.
    The list of escapes only sizes the honest traffic admitted: an unknown one
    returns None and is refused, so a gap costs a false positive, not a bypass.
    """
    out, index = [], 0
    while index < len(body):
        char = body[index]
        if char != "\\":
            out.append(char)
            index += 1
            continue
        if index + 1 >= len(body):
            return None
        escape = body[index + 1]
        if escape in ANSI_C_SIMPLE:
            out.append(ANSI_C_SIMPLE[escape])
            index += 2
            continue
        if escape in "01234567":
            # `\\0nnn` counts its three digits after the zero — bash reads
            # `$\'\\0165\'` as `u` — and the bare `\\nnn` form keeps its own
            # count.
            first = index + 2 if escape == "0" else index + 1
            digits = body[first:first + 3]
            while digits and not all(d in "01234567" for d in digits):
                digits = digits[:-1]
            out.append(chr(int(digits, 8) & 0xFF) if digits else "\0")
            index += (first - index) + len(digits)
            continue
        if escape in "xuU":
            width = {"x": 2, "u": 4, "U": 8}[escape]
            digits = body[index + 2:index + 2 + width]
            while digits and not all(d in "0123456789abcdefABCDEF" for d in digits):
                digits = digits[:-1]
            if not digits:
                return None
            # `chr` raises above 0x10FFFF, and a hook that raises fails open:
            # exit 1 with empty stdout is a non-blocking error to `PreToolUse`.
            point = int(digits, 16)
            if point > 0x10FFFF:
                return None
            out.append(chr(point))
            index += 2 + len(digits)
            continue
        if escape == "c":
            if index + 2 >= len(body):
                return None
            # `str.upper()` is not length-preserving in Unicode — `ß`
            # upper-cases to `SS` — and `ord` raises on what it returns, which
            # would fail the hook open.
            control = body[index + 2]
            folded = control.upper()
            if len(folded) != 1:
                return None
            out.append(chr(ord(folded) ^ 0x40))
            index += 3
            continue
        return None
    # A NUL truncates the word in bash: `$'a\\0b'` is the single byte `a`, so
    # `git p$'\\0'ush` is `git push`. Truncating models the shell exactly.
    text = "".join(out)
    return text.split("\0", 1)[0]


def single_quoted(text):
    """`text` as a single-quoted shell word, whatever it contains."""
    return "'" + text.replace("'", "'\"'\"'") + "'"


def unreadable_dollar_quote(command):
    """Why `command`'s `$'…'` or `$"…"` cannot be read, or None.
    A plain `$"safe"` carries no escape and is refused because its translation
    is a catalogue lookup this hook is not given; the reason says so.
    """
    for _start, _end, ansi_c in dollar_quotes(command):
        if not ansi_c:
            return (
                "a `$\"…\"` is a translated string, so what the word says is "
                "decided by a message catalogue this guard is not given; "
                "refusing rather than reading the source as if it were the "
                "result."
            )
    if undecodable_dollar_quote(command):
        return (
            "a `$'…'` carries an escape this guard does not decode, so it "
            "cannot tell what the word says; refusing rather than reading "
            "part of it."
        )
    return None


def undecodable_dollar_quote(command):
    """Whether a `$'…'` or `$"…"` in `command` carries an escape to decode.
    `$'…'` fails on an escape outside `decode_ansi_c`'s set; `$"…"` always fails,
    as bash translates it through a catalogue the checkout can supply
    (`docs/harness-boundaries.md`, *Output deny and shell-expansion residuals*).
    """
    for start, end, ansi_c in dollar_quotes(command):
        if not ansi_c:
            return True
        if decode_ansi_c(command[start + 2:end - 1]) is None:
            return True
    return False


def strip_dollar_quotes(command):
    """`command` with every `$'…'` and `$"…"` replaced by what it names.
    `shlex` has no rule for either (`dollar_quotes`). Escapes are decoded, not
    dropped; a body this file cannot read is refused before this runs.
    """
    out, cursor = [], 0
    for start, end, ansi_c in dollar_quotes(command):
        if not ansi_c:
            continue
        text = decode_ansi_c(command[start + 2:end - 1])
        if text is None:
            continue
        out.append(command[cursor:start])
        out.append(single_quoted(text))
        cursor = end
    out.append(command[cursor:])
    return "".join(out)


def join_continuations(command, quotes=True):
    """`command` with every line continuation removed, as bash removes them.
    It goes before anything tokenises, inside double quotes and not single, and
    in an expanding heredoc body (`quotes` false), where `$` before it and `(`
    after form a live `$(…)`. It is neither a separator nor an argument.
    """
    states = quote_states(command, quotes=quotes)
    out, index = [], 0
    while index < len(command):
        char = command[index]
        if states[index] == "single":
            out.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < len(command):
            if command[index + 1] == "\n":
                index += 2
                continue
            # Any other escape is passed through whole, so an escaped quote
            # never toggles the state below.
            out.append(char)
            out.append(command[index + 1])
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def carry_lines(command, data=(), end="\n"):
    """`command`, character for character, with each newline bash reads past turned into a space, and others into `end`.

    A line goes on after `|`, `|&`, `||`, `&&`, `(` and a `{` where a command stands, past blank lines, comments and
    the `data` spans, as `_quoting` takes them. The `{` of `echo {` is a word, and `>|` and `>&` take a target.
    """
    out = list(command)
    # Whether a newline here is read past, whether a command may start here, and the operator character just read.
    carries, starts, mark = False, True, ""
    for index, state, escaped in _quoting(command, data=data):
        char = command[index]
        if state == "nested" and end == "\n":
            # A quoted substitution's lines go on as any do; `separate_lines` leaves them to the reading of its body.
            state = ""
        if state in ("data", "comment"):
            if carries:
                out[index] = " "
            continue
        if not state and (char == "\\" and command[index + 1:index + 2] == "\n" or escaped and char == "\n"):
            if carries:
                out[index] = " "
            continue
        if state or escaped:
            carries, starts, mark = False, False, ""
        elif char == "\n":
            # `;` and a newline would make a `;;` between them, which ends a `case`'s clause.
            out[index] = " " if carries or mark == end else end
            starts, mark = True, out[index].strip()
        elif char in " \t":
            mark = ""
        elif char == "|":
            carries = starts = mark != ">"
            mark = char if carries else ""
        elif char == "&":
            carries, starts = mark in ("&", "|"), mark not in ("<", ">")
            mark = char if starts and not carries else ""
        elif char in "(;":
            carries, starts, mark = char == "(", True, char
        elif char in "<>":
            carries, starts, mark = False, False, char
        else:
            carries = starts = char == "{" and starts and command[index + 1:index + 2] in (" ", "\t", "\n")
            mark = ""
    return "".join(out)


def separate_lines(command):
    """`command` with every unquoted newline that ends a command turned into a `;`.
    `shlex` reads a newline as whitespace, so every line of a script would join
    the run before it and a push after an `echo` line would be exempt as data.
    A newline in quotes, or after a backslash, is not a separator, nor is one `carry_lines` reads past.
    """
    return carry_lines(command, end=";")


# Redirection operators, longest first so that `>>` is never read as a `>`
# with a stray `>` behind it. `<<` and `<<<` are absent from this tuple
# because they are matched before it, each by a branch of its own:
# `redirection_spans` argues both.
REDIRECTION_OPERATORS = ("&>>", "&>", ">>", ">&", ">|", "<>", "<&", ">", "<")


def word_end(command, position, ordinary):
    """The end of the shell word beginning at `position`.
    One parse shared by the redirection strip and `stdin_scripts`, as two
    disagree; a word never begins at `(`. See `docs/harness-boundaries.md`,
    *Git argv guard hook*.
    """
    def plain(offset):
        return offset < len(command) and ordinary[offset]

    first = position
    while position < len(command):
        char = command[position]
        if not ordinary[position]:
            position += 1
            continue
        if char == "`":
            # Escape-aware, because `\`` is how the legacy form nests, and in
            # agreement with `substitutions`: a plain `find` ends the word at
            # the inner delimiter of `` >/tmp/`echo \`echo x\`` ``.
            scan = position + 1
            while scan < len(command):
                if command[scan] == "\\" and scan + 1 < len(command):
                    scan += 2
                    continue
                if command[scan] == "`":
                    break
                scan += 1
            if scan >= len(command):
                return position
            position = scan + 1
            continue
        if command.startswith("${", position):
            # A parameter expansion is part of the word, metacharacters
            # and all: `>${PATH:+/tmp/x;y}` redirects to `/tmp/x;y`, and
            # returning at that `;` would leave a separator standing between
            # `git` and its subcommand.
            close = _closing_brace(command, position + 2)
            if close is None:
                return position
            position = close + 1
            continue
        if char == "(":
            if position == first:
                return position
            close = _closing_paren(command, position + 1)
            if close is None:
                return position
            position = close + 1
            continue
        if char in METACHARACTERS:
            return position
        position += 1
    return position


def redirection_spans(command, ordinary=None):
    """Every redirection in `command`, as `(start, end)` character offsets.
    `start` is the descriptor where written and the operator otherwise, `end` is
    past the target word; a heredoc introducer goes with its delimiter, and a
    here-string is matched first. `ordinary` is `ordinary_positions(command)`, read.
    """
    if ordinary is None:
        ordinary = ordinary_positions(command)

    def plain(position):
        return position < len(command) and ordinary[position]

    spans, index = [], 0
    while index < len(command):
        if not ordinary[index]:
            index += 1
            continue
        start = index
        digits = index
        while plain(digits) and command[digits].isdigit():
            digits += 1
        if digits == start and command[start] == "{":
            # The descriptor grammar is not only digits: bash takes `{name}`,
            # where name is an identifier, so in `git {fd}>&1 push origin
            # +HEAD:main` a left-behind `{fd}` would stand where the
            # subcommand goes.
            close = start + 1
            if plain(close) and (command[close].isalpha() or command[close] == "_"):
                while plain(close) and (command[close].isalnum()
                                        or command[close] == "_"):
                    close += 1
                if plain(close) and command[close] == "}":
                    digits = close + 1
        begins_word = start == 0 or (
            ordinary[start - 1] and command[start - 1] in METACHARACTERS)
        if digits > start and not begins_word:
            # A descriptor is a whole token glued to the operator, bash's own rule:
            # in `echo foo2>x` the word is `foo2`. Reading the digits would edit an
            # argument, which `shell_positions` exists to stop.
            index = digits
            continue
        if command[digits:digits + 3] == "<<<":
            # A here-string's word is data the shell feeds in, exactly like a
            # redirect target — and it is checked before `<<`, which is a
            # prefix of it.
            end = digits + 3
            while plain(end) and command[end] in " \t":
                end += 1
            end = word_end(command, end, ordinary)
            spans.append((start, end))
            index = end
            continue
        if command[digits:digits + 2] == "<<":
            # A heredoc introducer goes with its delimiter: `strip_heredocs`
            # leaves it behind, and `<<` is whole punctuation, so in
            # `git <<EOF push origin +HEAD:main` it would sever `git` from its
            # subcommand. `HEREDOC` is the one parse of that grammar.
            introducer = HEREDOC.match(command, digits)
            if introducer is not None:
                spans.append((start, introducer.end()))
                index = introducer.end()
                continue
            # An introducer this file cannot parse loses only its descriptor.
            if digits > start:
                spans.append((start, digits))
            index = digits + 2
            continue
        operator = None
        for candidate in REDIRECTION_OPERATORS:
            reach = range(digits, digits + len(candidate))
            if command[digits:digits + len(candidate)] == candidate and all(
                    plain(position) for position in reach):
                operator = candidate
                break
        if operator is None:
            index = digits + 1 if digits == start else digits
            continue
        end = digits + len(operator)
        while plain(end) and command[end] in " \t":
            end += 1
        # A process substitution can be the target: left to the run splitter,
        # `(tee /tmp/log)` in `git > >(tee /tmp/log) push origin +HEAD:main`
        # stands as a boundary between `git` and `push`. It is consumed as the
        # word it is, and `substitutions` judges the command inside it.
        if (command[end:end + 2] in (">(", "<(")
                and plain(end) and plain(end + 1)):
            close = _closing_paren(command, end + 2)
            if close is not None:
                spans.append((start, close + 1))
                index = close + 1
                continue
        end = word_end(command, end, ordinary)
        spans.append((start, end))
        index = end
    return spans


def strip_redirections(command):
    """`command` with every redirection removed, target word included.
    To `shlex` the `2` of `2>&1` is an ordinary word and counts as a refspec; removing the whole redirection leaves the
    argv bash passes, in one strip every path reads. A space keeps apart two separators around one: `;>f;` is no `;;`.
    """
    out, cursor, last = [], 0, ""
    for start, end in redirection_spans(command) + [(len(command), None)]:
        kept = command[cursor:start]
        if last in (";", "&") and kept[:1] in (";", "&"):
            out.append(" ")
        out.append(kept)
        cursor, last = end, kept[-1:] or last
    return "".join(out)


def expandable_regions(command):
    """Every part of `command` the shell would expand, as `(text, quotes)`.
    A quoted heredoc body expands nothing; an unquoted one expands and has no
    quotes to honour (`quotes`). The command line arrives with bodies and
    comments already gone.
    """
    line, regions, cursor = [], [], 0
    for start, end, expands in heredoc_spans(command):
        line.append(command[cursor:start])
        if expands:
            regions.append((command[start:end], False))
        cursor = end
    line.append(command[cursor:])
    return [(strip_comments("".join(line)), True)] + regions


def substitutions(command, quotes=True, sums=True):
    """Every `$(...)` and backtick body in `command`, innermost included.
    `shlex` returns each as one quoted token with no `git` to find, so they are
    judged in their own right. `quotes` is false for a heredoc body. With `sums`
    false a `$((...))` gives only what it runs, the substitutions it holds.
    """
    found = []
    index = 0
    # One model of bash's quoting, shared (`quote_states`). `$(` is live
    # inside double quotes, so only the single-quoted state stops it, and the
    # one branch below that needs the double-quoted state reads it from the
    # same list.
    states = quote_states(command, quotes=quotes)
    while index < len(command):
        char = command[index]
        if states[index] == "single":
            # An apostrophe inside double quotes opens nothing, so
            # `git log "don't $(git push origin +HEAD:main)"` still reaches
            # the `$(` below; `quote_states` settles which quotes are live.
            index += 1
            continue
        if char == "\\":
            # `\$(x)` is a literal `$(` to bash, on the command line and in an
            # unquoted heredoc body alike. Skipping the escaped character keeps
            # the guard off a substitution the shell will never perform.
            index += 2
            continue
        if command.startswith("$(", index):
            end = _closing_paren(command, index + 2)
            if end is None:
                break
            body = command[index + 2:end]
            # One holding a quote, a backslash or a newline is still read as a command, which can only refuse more.
            if (not sums and body.startswith("(") and not re.search(r"['\"\\\n]", body)
                    and _closing_paren(body, 1) == len(body) - 1):
                found.extend(substitutions(body, quotes=False, sums=False))
            else:
                found.append(body)
            index = end + 1
            continue
        if (quotes and states[index] != "double"
                and (command.startswith("<(", index)
                     or command.startswith(">(", index))):
            # A process substitution runs, even one the redirection strip consumes as
            # a target. A heredoc body performs none, so with `quotes` false a body
            # quoting `<(git push …)` as an example is prose.
            end = _closing_paren(command, index + 2)
            if end is None:
                break
            found.append(command[index + 2:end])
            index = end + 1
            continue
        if command.startswith("${", index) and command[index + 2:index + 3] in FUNCTION_SUBSTITUTION:
            # Bash 5.3's `${ cmd; }` and `${| cmd; }` run a command where every other
            # `${…}` runs nothing. Closed whether or not the host's bash supports it,
            # because an exemption resting on a version expires silently.
            end = _closing_brace(command, index + 2)
            if end is None:
                break
            found.append(command[index + 2:end].lstrip("| \t\n"))
            index = end + 1
            continue
        if char == "`":
            # Escape-aware, because a `\`` is a literal backtick to bash rather
            # than a terminator, and agreeing with the shell about where a
            # substitution ends is the property.
            end = index + 1
            while end < len(command):
                if command[end] == "\\" and end + 1 < len(command):
                    end += 2
                    continue
                if command[end] == "`":
                    break
                end += 1
            if end >= len(command):
                break
            # An escaped backtick is how the legacy form nests:
            # `git log "`echo \`git push origin +HEAD:main\``"` runs the push,
            # so the body is unescaped on the way down for the recursion to see
            # the nested command as a command.
            found.append(command[index + 1:end].replace("\\`", "`"))
            index = end + 1
            continue
        index += 1
    return found


def _closing_brace(command, start):
    """Index of the `}` closing the `${` before `start`, or None.
    Its own function, as what nests inside differs. Read over `command[start:]`:
    a body is re-parsed as a fresh line, so the outer quoting does not reach it
    (`docs/harness-boundaries.md`, *Git argv guard hook*).
    """
    if not FUNCTION_BODY.match(command, start):
        # The walk itself says where a parameter expansion ends: a brace in a `$(…)` it holds is no brace of its own.
        inside = _expansion(command)
        return next(
            (index for index, _state, _escaped in _quoting(command, start=start, inside=inside)
             if len(inside.open) == 1),
            None)
    states = quote_states(command[start:])
    depth, index = 1, start
    while index < len(command):
        char = command[index]
        if states[index - start] in ("single", "double", "nested", "comment"):
            # A `}` inside a quote or a comment closes nothing — a function
            # substitution's body is a command list too.
            index += 1
            continue
        if char == "\\" and index + 1 < len(command):
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if not depth:
                return index
        index += 1
    return None


def _closing_paren(command, start):
    """Index of the `)` closing a substitution opened before `start`, or None.
    `_quoting` reads the body as a context of its own, from `start` alone, as a body is re-parsed fresh
    (`docs/harness-boundaries.md`, *Git argv guard hook*).
    """
    nests, last = [_Substitution()], None
    for index, _state, _escaped in _quoting(command, start=start, nests=nests):
        if not nests:
            return last
        last = index
    return None if nests else last


# A shell invoked with `-c` runs its argument as a command line, and `eval` runs
# the concatenation of its own. Both hand the guard a command it must read as
# one rather than as data.
EVALUATORS = {"bash", "sh", "dash", "zsh", "ksh"}

# `-c`, and the bundles that carry it — `bash -xc <script>` and `bash -cx
# <script>` alike, because `c` need not come last. A long option is never the
# script introducer, so `--` forms are left alone.
SCRIPT_FLAG = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")


# Windows resolves `git.exe`, `GIT.EXE` and `C:/Git/bin/git.exe` to one
# program, and this repository is developed on Windows.
EXECUTABLE_SUFFIXES = (".exe", ".cmd", ".bat", ".com")


def program_name(token):
    """The program `token` names, normalised for comparison.
    `git.exe` and `bash.exe` run on Windows. Lower-cased because Windows paths
    are case-insensitive; elsewhere `GIT` names nothing and refusing costs nothing.
    """
    name = re.split(r"[\\/]", token)[-1].lower()
    for suffix in EXECUTABLE_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


# `NAME=value` before a command sets a variable for it and is not the command.
# Bash reads `NAME=value`, `NAME+=value`, `NAME[i]=value` and `NAME[i]+=value`
# all as assignment prefixes, so each must be skipped to find the command word
# of `X+=1 printf 'git p%ssh origin +HEAD:main' u | bash`.
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")

# A shell given a helper that reads stdin as a title and a body, in the spelling
# the grants use: nothing here is a quote, an expansion or a `..`, and a
# redirection before the helper is what `bash < a.sh <<EOF` runs the text with.
# `timeout` execs the shell it names as the run would.
ISSUE_HELPER_RUN = re.compile(
    r"\s*(?:timeout[ \t]+[0-9.]+[smhd]?[ \t]+)?(?:bash|sh)[ \t]+(?:\./)?\.claude/scripts/"
    r"gh-issue-(?:batch|create|hand|harness|mutation|sibling|sweep)\.sh(?=[\s<>]|$)")

# Reserved words the next word of a run is a command word after. `done`, `fi`
# and `}` end a construct and lead nothing.
COMMAND_PREFIX_WORDS = frozenset({"!", "{", "do", "elif", "else", "if", "then", "until", "while"})


# Those words before a command, as text. Stepped over for a heredoc on the helper's own run, never after a pipe, where
# `| { bash <helper>; bash; }` leaves the rest of the bytes to the second shell.
RESERVED_PREFIX = re.compile(r"\s*(?:(?:!|\{|do|elif|else|if|then|until|while)\s+)*")


def leading_command(run):
    """The command word of `run`, past any assignment or reserved word.

    `X=1 bash` is a run led by `bash`, and `if echo … | bash; then` by `echo`:
    one function, because the script and printer passes all owe that reading.
    """
    for token in run:
        if not ASSIGNMENT.match(token) and token not in COMMAND_PREFIX_WORDS:
            return token
    return ""


ISSUE_HELPER_PATH = re.compile(r"(?:\./)?\.claude/scripts/gh-issue-(?:batch|create|hand|harness|mutation|sibling|sweep)\.sh")
TIMEOUT_DURATION = re.compile(r"[0-9.]+[smhd]?")


def helper_run(run):
    """Whether the run `run`, as words, is a shell handed an issue helper as its script file, as `ISSUE_HELPER_RUN`
    spells one: no assignment, wrapper or option but a leading `timeout`."""
    words = run[2:] if len(run) > 2 and run[0] == "timeout" and TIMEOUT_DURATION.fullmatch(run[1]) else run
    return len(words) > 1 and words[0] in ("bash", "sh") and ISSUE_HELPER_PATH.fullmatch(words[1]) is not None


def runs_feeding_a_shell(tokens):
    """The runs of `tokens` whose output reaches a run that executes its stdin, in order; `tokens` may be `marked`.

    An issue helper's run reads it as data wherever its pipeline stands, after runs `runs_inert` admits, as it reads a
    heredoc it is handed there."""
    runs = piped_runs(token_parts(tokens))
    words = [[unmarked(word) for word in run.words] for run in runs]
    plain = [unmarked(token) for token in tokens]
    # The runs before are read only once a helper's is met, and each once, so a line without one pays nothing.
    text, defined, read, changing = " ".join(plain), None, 0, []

    def is_data(index):
        nonlocal defined, read
        if not helper_run(words[index]):
            return False
        defined = defines_function(plain) if defined is None else defined
        while read < index:
            if not runs_inert([words[read]], text):
                changing.append(read)
            read += 1
        # A stage before the pipe is a subshell, and changes nothing here.
        stages = list(feeding_stages(runs[index].fed))
        return not defined and all(any(start <= run < end for start, end in stages) for run in changing)

    # Live syntax alone: a quoted bracket is one again, and a single-quoted `$` or backtick stays marked.
    shells = shells_of(
        runs,
        words,
        is_data,
        lambda index: any(substitutes_a_shell(word.translate(QUOTED), False) for word in runs[index].words))
    return [words[index] for index in sorted(runs_before_the_pipe(runs, shells))]


def reads_stdin_as_script(words):
    """Whether a run made of `words` will execute what arrives on its stdin.

    A run carrying `-c` reads its script from the argv rather than from stdin,
    and `evaluated_scripts` judges that channel at any position already.
    """
    body = [word for word in words if not ASSIGNMENT.match(word)]
    # `if grep bash`, in a loop or after a pipe, is `grep`'s run.
    while body and body[0] in COMMAND_PREFIX_WORDS:
        del body[0]

    # A wrapper in front of a shell, `command bash` or `env bash`, still runs
    # the push, so the shell is looked for anywhere in the run, and the
    # exemption is an allow-list rather than a set of wrappers, which fails
    # open on the first one nobody listed.
    if not body or program_name(body[0]) in DATA_ONLY_COMMANDS:
        return False

    # A reader takes a shell's name as a pattern or a file; `git` is no reader
    # here, since `bisect run` executes its operand. A printer that formats,
    # piped into any other run that reads its stdin as a script, is refused.
    if program_name(body[0]) in READING_COMMANDS - {"git"} or body[0] in RUNS_NO_WORD:
        return False
    # `for s in bash sh` lists words; `for x do bash` runs one.
    if body[0] in ("for", "select") and body[2:3] == ["in"]:
        return False
    for position, word in enumerate(body):
        if program_name(word) not in EVALUATORS:
            continue
        # A `-c` before the shell is the wrapper's option: `ionice -c 2 bash`
        # runs bash on its stdin, `-c` there being the scheduling class. Only
        # what follows the shell token can be the shell's script flag.
        if not any(SCRIPT_FLAG.match(element) for element in body[position + 1:]):
            return True
    return False


# What a test, a `read` or a `case` holds is compared or named, never run.
RUNS_NO_WORD = frozenset({"[", "[[", "case", "read", "test"})
# Options of a shell that leave the next word its script file; `-s` and `-` read stdin.
FILE_KEEPING_OPTION = re.compile(r"[-+][elnuvx]*(?P<named>o?)")
# No script file: an option, a redirection's descriptor, a stream, or a word a substitution goes on.
NO_SCRIPT_FILE = re.compile(r"[-+].*|[0-9]+|/+(?:dev|proc)/.*|.*\$", re.DOTALL)


def handed_a_file(words):
    """Whether the first shell in `words` is handed a script file, so that its stdin is that script's data."""
    names = [program_name(word) in EVALUATORS and not ASSIGNMENT.match(word) for word in words]
    if True not in names:
        return False
    after = iter(words[names.index(True) + 1:])
    for word in after:
        option = FILE_KEEPING_OPTION.fullmatch(word) if len(word) > 1 else None
        if option and option["named"]:
            # `-o pipefail`: the option's name is no file.
            next(after, None)
        elif not option:
            return NO_SCRIPT_FILE.fullmatch(re.sub(r"[\\'\"]", "", word)) is None
    return False


def substitutes_a_shell(word, quotes=True):
    """Whether a substitution inside `word` holds a shell that executes the stdin it shares with the word's run.

    An unquoted one's brackets reach `piped_runs`; a quoted one is a single word there."""
    if "$(" not in word and "`" not in word:
        return False
    for body in substitutions(word, quotes=quotes):
        data = [(start, end) for start, end, _ in heredoc_spans(body)]
        ordinary = [False] * len(body)
        for index, in_quotes, in_comment in shell_positions(body, data):
            ordinary[index] = not in_quotes and not in_comment
        for run in piped_runs(text_parts(body, ordinary, data)):
            if (reads_stdin_as_script(run.words) and not handed_a_file(run.argv())
                    or any(substitutes_a_shell(inner) for inner in run.words)):
                return True
    return False


# The key of a shell that executes whatever reaches it, beside the compound commands `shells_of` files others under.
ANY = "any"


def shells_of(runs, words, is_data, substitutes):
    """The indexes of `runs` that execute their stdin, by whose text counts: `ANY`, or the innermost `if`, loop or
    `case` a shell handed a script file stands in, only the runs of which feed it.

    `printf '%s\\n' a b | while read f; do bash check.sh "$f"; done` is ordinary, and `check.sh` reads the pipe as
    data; `printf … | bash check.sh` alone stays refused."""
    shells = {}
    for index, run in enumerate(runs):
        if substitutes(index):
            key = ANY
        elif not reads_stdin_as_script(words[index]) or is_data(index):
            continue
        else:
            key = run.bracket.compound if handed_a_file(run.argv(words[index])) else ANY
        shells.setdefault(key, []).append(index)
    return shells


def _run_words(command, start, end, ordinary):
    """`command[start:end]` split into words on its unquoted metacharacters."""
    words, index = [], start
    while index < end:
        while index < end and command[index] in " 	":
            index += 1
        cursor = index
        while cursor < end and not (
                ordinary[cursor] and command[cursor] in METACHARACTERS):
            cursor += 1
        if cursor > index:
            words.append(command[index:cursor])
        index = cursor if cursor > index else index + 1
    return words


def _run_bounds(command, position, ordinary):
    """The half-open span of the command run containing `position`."""
    start = position
    while start > 0 and not _ends_run(command, start - 1, ordinary):
        start -= 1
    end = position
    while end < len(command) and not _ends_run(command, end, ordinary):
        end += 1
    return start, end


def _ends_run(command, index, ordinary):
    """Whether the character at `index` ends the command run it is in.

    A redirection's `&` does not: bash's lexer is greedy from the left, so it
    is half of `<&`, `>&` or `&>` unless `&` or `|` has claimed it as `&&`, `|&`.
    """
    if not (_unescaped(command, index, ordinary)
            and command[index] in RUN_SEPARATORS):
        return False
    if command[index] != "&":
        return True
    before = _neighbour(command, index, -1, ordinary)
    after = _neighbour(command, index, 1, ordinary)
    if before in ("<", ">"):
        return False
    return not (after == ">" and before not in ("&", "|"))


def _unescaped(command, index, ordinary):
    """Whether `command[index]` is shell syntax: ordinary, and not the
    character an odd run of unquoted backslashes in front of it escapes."""
    slashes = 0
    while (index - slashes > 0 and ordinary[index - slashes - 1]
           and command[index - slashes - 1] == "\\"):
        slashes += 1
    return ordinary[index] and slashes % 2 == 0


def _continues(command, newline):
    """Whether the newline at `newline` is escaped by an odd run of backslashes."""
    slashes = 0
    while newline - slashes > 0 and command[newline - slashes - 1] == "\\":
        slashes += 1
    return slashes % 2 == 1


def _neighbour(command, index, step, ordinary):
    """The syntax character beside `index` in direction `step` (-1 or 1), past
    any line continuations, or "" where that character is quoted or escaped."""
    cursor = index + step
    if step < 0:
        while (cursor > 0 and command[cursor] == "\n"
               and _continues(command, cursor)):
            cursor -= 2
        return (command[cursor]
                if cursor >= 0 and _unescaped(command, cursor, ordinary) else "")
    while (cursor + 1 < len(command) and command[cursor] == "\\"
           and command[cursor + 1] == "\n"):
        cursor += 2
    return command[cursor] if cursor < len(command) and ordinary[cursor] else ""


def text_parts(command, ordinary, data=()):
    """`command` as `piped_runs` reads it, each part at its own offset, with the spans of `data` left out.

    A redirection's operator is a part with no text: it is in the run and is no word of it."""
    def tick(at):
        return command[at] == "`" and _unescaped(command, at, ordinary)

    bodies, index = dict(data), 0
    while index < len(command):
        if bodies.get(index, index) > index:
            index = bodies[index]
        elif command[index] in " \t":
            index += 1
        elif command.startswith("\\\n", index) and ordinary[index]:
            index += 2
        elif _ends_run(command, index, ordinary):
            operator = PIPE_OPERATOR.match(command, index).group()
            if command[index] == "(" and _neighbour(command, index, -1, ordinary) in ("<", ">"):
                operator = "<("
            yield operator, True, index
            index += 1 if operator == "<(" else len(operator)
        elif tick(index):
            yield "`", True, index
            index += 1
        elif command[index] in METACHARACTERS and _unescaped(command, index, ordinary):
            yield None, False, index
            index += 1
        else:
            start = index
            while index < len(command) and index not in bodies and not tick(index) and not (
                    command[index] in METACHARACTERS and _unescaped(command, index, ordinary)):
                index += 1
            yield command[start:index].replace("\\\n", ""), False, start


class HandedOn:
    """Which runs of `command` hand their stdin to a shell that executes it, down a pipe or into a group or a compound.

    An issue helper's shell reads it as data after what `helper_prefix_inert` admits, as its own heredoc does. `whole`
    is `command` before `carry_lines`: with a body blanked and its opener left, a prefix's later lines would read as
    that body."""

    def __init__(self, command, ordinary, whole, data):
        self.command, self.whole = command, whole
        self.runs = piped_runs(text_parts(command, ordinary, data))
        self.places = [run.place for run in self.runs]
        self.shells = shells_of(
            self.runs,
            [run.words for run in self.runs],
            self._is_data,
            lambda index: any(map(substitutes_a_shell, self.runs[index].words)))
        self.fed = runs_before_the_pipe(self.runs, self.shells)

    def _is_data(self, index):
        run = self.runs[index]
        if not helper_run(run.words):
            return False
        stages = list(feeding_stages(run.fed))
        if not stages:
            return helper_prefix_inert(self.whole[:run.place])
        # The outermost pipe's stages are subshells; what the group ran before the helper is not. An opener there has
        # its body elsewhere, so a line after it would be read as that body.
        start, end = stages[-1]
        group = self.command[self.places[end]:run.place]
        return ("<<" not in group and helper_prefix_inert(group)
                and helper_prefix_inert(self.whole[:self.places[start]]))

    def to_a_shell(self, position):
        """Whether the run at `position`, or the group it is a redirection of, does."""
        index = bisect_right(self.places, position) - 1
        if index < 0:
            return False
        first = self.runs[index].group
        if first is None:
            return index in self.fed
        if index in self.fed:
            return True
        for key in (ANY, self.runs[index].bracket.compound):
            shells = self.shells.get(key, ())
            shell = bisect_left(shells, first)
            if shell < len(shells) and shells[shell] < index:
                return True
        return False


def _helper_reads_stdin_as_data(command, start, whole):
    """Whether the run at `start` is a shell handed an issue helper as its script file.

    A shell handed a file reads stdin as data. Only this literal shape, after what `helper_prefix_inert` admits: an
    assignment, a wrapper or another `cd` before it runs the text or moves the path."""
    return (ISSUE_HELPER_RUN.match(command, RESERVED_PREFIX.match(command, start).end()) is not None
            and helper_prefix_inert(whole[:start]))


# The builtins and reserved words that can change what `bash` or an issue helper's path resolves to in a later run: they
# set a variable, name a function, an alias or a program, move the shell, or run another command in it. Bash has no
# others, the suite placing each word of `compgen`, and a program is a child that can do none of it. `cd` is asked where
# it lands, `set` which options and `for` what it sets. A loop's variable is lower case, no proxy's and not in the
# environment: none bash reads, none the helper's programs inherit.
SHELL_STATE_COMMANDS = frozenset({
    ".",
    "alias",
    "bind",
    "builtin",
    "case",
    "command",
    "complete",
    "compgen",
    "compopt",
    "coproc",
    "declare",
    "enable",
    "esac",
    "eval",
    "exec",
    "export",
    "fc",
    "function",
    "getopts",
    "hash",
    "history",
    "jobs",
    "let",
    "local",
    "mapfile",
    "popd",
    "pushd",
    "read",
    "readarray",
    "readonly",
    "select",
    "shopt",
    "source",
    "time",
    "trap",
    "typeset",
    "unalias",
    "unset",
})
LOOP_VARIABLE = re.compile(r"[a-z_][a-z0-9_]*")
# `set`'s options for errors, unset names, traces and pipes; `-a` and `-k` hand a later program a variable.
SET_OPTIONS = re.compile(r"(?:[-+][eux]*(?:o (?:pipefail|errexit|nounset|xtrace))?(?: |$))+")
ABSOLUTE_WORD = re.compile(r"^(?:/|[A-Za-z]:[\\/])")
# A command word read as itself: no expansion, substitution or glob names another program in its place.
LITERAL_COMMAND = re.compile(r"[\w./:\\~+-]+|\[\[?|\}")


# What may follow a function's `()`, beside a `(`: a compound command's first word.
FUNCTION_BODY_WORDS = frozenset({"{", "[[", "case", "for", "if", "select", "until", "while"})


def defines_function(tokens):
    """Whether `tokens` hold a function's definition: one name, `()` and a compound command.

    A quoted `'()'` is the same token, and is an argument where more than a name precedes it or no body follows."""
    names = 0
    for index, token in enumerate(tokens):
        if not is_boundary(token):
            names += token not in COMMAND_PREFIX_WORDS
            continue
        if names == 1:
            end = index
            while end < len(tokens) and is_boundary(tokens[end]):
                end += 1
            joined = "".join(tokens[index:end]).replace(";", "")
            # `is_boundary` counts some of the words that open a body, `{` among them, as separators.
            opened = tokens[index + 1:end + 1]
            if joined.startswith("()") and ("(" in joined[2:] or FUNCTION_BODY_WORDS.intersection(opened)):
                return True
        names = 0
    return False


def runs_inert(runs, text):
    """Whether no run of `runs`, from the command `text`, changes what a later `bash <issue helper>` runs.

    A `cd` is admitted to one absolute directory holding `.git`, whose helper is the managed one."""
    for run in runs:
        lead = leading_command(run)
        if any(ASSIGNMENT.match(word) for word in (run[:run.index(lead)] if lead else run)):
            return False
        if not lead:
            continue
        operands = run[run.index(lead) + 1:]
        name = program_name(lead)
        if name in SHELL_STATE_COMMANDS or not LITERAL_COMMAND.fullmatch(lead):
            return False
        # `printf -v` and `wait -p` set the variable they name.
        if (name == "printf" and operands and operands[0].startswith("-v")
                or name == "wait" and any(word.startswith("-") and "p" in word for word in operands)):
            return False
        if name == "set" and not SET_OPTIONS.fullmatch(" ".join(operands)):
            return False
        if name == "for":
            variable = (operands or [""])[0]
            # `for x do <command>` holds that command in this run, unread.
            if operands[1:2] not in ([], ["in"]):
                return False
            if not LOOP_VARIABLE.fullmatch(variable) or variable in os.environ or variable.endswith("proxy"):
                return False
        if name == "cd":
            if len(operands) != 1 or not ABSOLUTE_WORD.match(operands[0]):
                return False
            place = written_path(operands[0], EVENT_CWD or os.getcwd(), text)
            if place is None or elsewhere(place) or not os.path.exists(os.path.join(place, ".git")):
                return False
    return True


def helper_prefix_inert(prefix):
    """Whether the text `prefix`, before an issue helper's run, leaves its stdin data, by `runs_inert`."""
    if not prefix.strip():
        return True
    try:
        lexer = shlex.shlex(
            strip_dollar_quotes(strip_redirections(performed_text(prefix))),
            posix=True,
            punctuation_chars=True)
        lexer.commenters = ""
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False
    return not defines_function(tokens) and runs_inert(command_runs(tokens), prefix)


def _consumes_as_script(command, position, ordinary, whole, handed):
    """Whether the script at `position` is executed by its own run or one `handed` says it reaches, `command` being
    `whole` as `carry_lines` reads it."""
    start, end = _run_bounds(command, position, ordinary)
    return ((reads_stdin_as_script(_run_words(command, start, end, ordinary))
             and not _helper_reads_stdin_as_data(command, start, whole))
            or handed.to_a_shell(position))


# The operators a run of punctuation holds, longest first; `<(` and `>(` open a process substitution.
PIPE_OPERATOR = re.compile(r"\|\||\|&|&&|;;&|;[;&]|[<>]\(|.", re.DOTALL)
# What may stand before a group's bracket: a reserved word, or `time` with its options.
BEFORE_A_GROUP = COMMAND_PREFIX_WORDS | {"time", "-p", "--"}
# What `shlex` would read as an operator or a bracket, quoted or not, and the private characters `marked` holds one in.
MARKS = {ord(char): 0x10FF00 + ord(char) for char in "();<>|&{}"}
# What it would take out of a quoted substitution's text, whose quotes are not the ones around it.
NESTED_MARKS = {**MARKS, **{ord(char): 0x10FF00 + ord(char) for char in "\\'\""}}
QUOTED = {mark: char for char, mark in NESTED_MARKS.items()}
# A `$` or a backtick bash takes literally, and a backtick outside quotes, which is a bracket.
LITERALS = {ord(char): 0x10FF00 + ord(char) for char in "$`"}
TICK = chr(0x10FF80)
UNMARKS = QUOTED | {mark: char for char, mark in LITERALS.items()} | {ord(TICK): "`"}


def marked(command):
    """`command` with each quoted or escaped bracket and operator in a private character, so that a token which is one
    is syntax: `shlex` gives `echo '}'` and a group's own `}` as the same token. `unmarked` undoes it, so a command
    that holds one of those characters already raises, as one `shlex` cannot split does."""
    if any(chr(mark) in command for mark in UNMARKS):
        raise ValueError("a private character stands for syntax here")
    out = list(command)
    nests, quoted = [], []
    for index, state, escaped in _quoting(command, nests=nests, quoted=quoted):
        # A quote a `"${…}"` holds as text ends no word, though `shlex`, which knows no `${`, would pair it.
        marks = NESTED_MARKS if nests or quoted and command[index] == '"' and not escaped else MARKS
        if (state or escaped) and ord(command[index]) in marks:
            out[index] = chr(marks[ord(command[index])])
        elif (state == "single" or escaped) and ord(command[index]) in LITERALS:
            out[index] = chr(LITERALS[ord(command[index])])
        elif command[index] == "`" and not state:
            out[index] = TICK
    return "".join(out)


def unmarked(token):
    """`token` as the command spells it."""
    return token.translate(UNMARKS)


def token_parts(tokens):
    """`tokens` as `piped_runs` reads them, an operator glued to its neighbour split from it."""
    for index, token in enumerate(tokens):
        if is_boundary(token) and token not in ("{", "}"):
            for operator in PIPE_OPERATOR.findall(token):
                yield operator, True, index
        elif TICK in token:
            for part in re.split(f"({TICK})", token):
                if part:
                    yield ("`", True, index) if part == TICK else (part, False, index)
        else:
            yield token, False, index


# The words that open a compound command, each with the one that closes it.
COMPOUNDS = {"if": "fi", "case": "esac", "for": "done", "select": "done", "until": "done", "while": "done"}


class _Run:
    """A command run: its words, how many stand before a redirection, where it starts, the bracket it is in, the
    stages that feed it and, where it is what follows a group's closing bracket, that group's first run."""

    __slots__ = ("words", "redirected", "place", "bracket", "fed", "group")

    def __init__(self, place, bracket, group):
        self.words, self.redirected, self.place, self.group = [], None, place, group
        self.bracket, self.fed = bracket, bracket.fed()

    def argv(self, words=None):
        """The run's words, or `words` in their place, up to its first redirection, whose target is none of them."""
        return (self.words if words is None else words)[:self.redirected]


class _Bracket:
    """An open bracket, `kind` being a compound command's closing word: the first run in it, the first of the pipeline
    and of the stage being read, what feeds it, the innermost compound command it is or is in and, for a
    substitution's, the run it is a word of."""

    __slots__ = ("kind", "first", "pipeline", "stage", "outer", "compound", "run", "pattern")

    def __init__(self, kind, first, around=None, run=None):
        self.kind, self.first, self.pipeline, self.stage, self.run = kind, first, first, first, run
        self.outer = around.fed() if around else None
        # Whether a `case` is at a pattern, where a `(` is the pattern's own.
        self.pattern = kind == "esac"
        self.compound = self if kind in COMPOUNDS.values() else around.compound if around else None

    def fed(self):
        """The runs before this stage's pipe, as `(first, past the last, what feeds the bracket)`."""
        return (self.pipeline, self.stage, self.outer) if self.pipeline < self.stage else self.outer


def piped_runs(parts):
    """The runs of `parts`, `(text, is an operator, place)` each, every one with what feeds it.

    A pipe is not an adjacency: a printer feeds a shell through any number of stages. A bracket's every run reads the
    pipe before it, up to its own closing one, and hands on what it writes; an `if`, a loop and a `case` are brackets
    too. After a substitution's the run around it goes on, as in `echo $(cat) x | bash`."""
    runs, open_brackets, run, group = [], [_Bracket("", 0)], None, None

    def close(*kinds):
        # A bracket whose closing one was not known for it closes with the one around it, a `case` with its own alone.
        depth = len(open_brackets) - 1
        while depth and open_brackets[depth].kind not in kinds:
            if open_brackets[depth].kind == "esac":
                return None
            depth -= 1
        if not depth:
            return None
        closed = open_brackets[depth]
        del open_brackets[depth:]
        return closed

    for text, operator, place in parts:
        bracket = open_brackets[-1]
        words = run.words if run else []
        leads = (all(word in BEFORE_A_GROUP for word in words)
                 or len(words) < 3 and words[0] in ("function", "coproc"))
        if not operator:
            if text == "{" and leads:
                open_brackets.append(_Bracket("{", len(runs), bracket))
                run = group = None
                continue
            # `case a in esac` has its closing word in the header, a run of the bracket around.
            ends = not words or text == "esac" and words[-1] == "in" and run.bracket is not bracket
            if text == "}" and not words or text in COMPOUNDS.values() and ends:
                closed = close("{" if text == "}" else text)
                if closed or text == "}":
                    run, group = None, closed.first if closed else None
                    continue
            if run is None:
                run, group = _Run(place, bracket, group), None
                runs.append(run)
            if text is None:
                if run.redirected is None:
                    run.redirected = len(run.words)
                continue
            run.words.append(text)
            if text == "case" and leads:
                open_brackets.append(_Bracket("esac", len(runs), bracket))
            elif text in COMPOUNDS and leads:
                # The word shares its run with the condition's first command.
                run.bracket = _Bracket(COMPOUNDS[text], len(runs) - 1, bracket)
                open_brackets.append(run.bracket)
            continue
        if text == "(" and bracket.pattern and not (words and words[-1].endswith("$")):
            continue
        # `[[ $s == sh || $s == bash ]]` is one run, its operators and brackets the test's own.
        tests = next((word for word in words if word not in COMMAND_PREFIX_WORDS), "") == "[[" and "]]" not in words
        if tests and text in ("||", "&&", "|", "(", ")") and not (text == "(" and words[-1].endswith("$")):
            continue
        around, run, group = run, None, None
        if text == "(" and leads:
            open_brackets.append(_Bracket("(", len(runs), bracket))
        elif text in ("(", "<(", ">("):
            # A `case`'s pattern, a function's `()` and a `for ((` are words of nothing after them.
            substituted = text != "(" or words[-1].endswith("$")
            open_brackets.append(_Bracket("$(", len(runs), bracket, around if substituted else None))
        elif text == "`":
            closed = close("`") if any(opened.kind == "`" for opened in open_brackets) else None
            if closed:
                run = closed.run
            else:
                open_brackets.append(_Bracket("`", len(runs), bracket, around))
        elif text == ")" and bracket.kind != "esac":
            closed = close("(", "$(")
            if closed and closed.kind == "(":
                group = closed.first
            elif closed:
                run = closed.run
        elif text in ("|", "|&"):
            bracket.stage = len(runs)
        else:
            if text == ")":
                # The runs before a pattern's `)` are the pattern, and name no command.
                for pattern in runs[bracket.pipeline:]:
                    if pattern.bracket is bracket:
                        pattern.words.clear()
                bracket.pattern = False
            elif text in (";;", ";&", ";;&") and bracket.kind == "esac":
                bracket.pattern = True
            bracket.pipeline = bracket.stage = len(runs)
    return runs


def feeding_stages(fed):
    """Each `(first, past the last)` span of runs in `fed`, the innermost pipe's first."""
    while fed is not None:
        first, past, fed = fed
        yield first, past


def runs_before_the_pipe(runs, shells):
    """The indexes of the runs that feed one of `shells`, `shells_of`'s, each bracket's feeders walked once a key."""
    ends, seen = {}, set()
    for key, indexes in shells.items():
        for shell in indexes:
            fed = runs[shell].fed
            while fed is not None and (key, id(fed)) not in seen:
                seen.add((key, id(fed)))
                first, past, fed = fed
                spans = ends.setdefault(first, {})
                spans[key] = max(past, spans.get(key, 0))
    feeders, reach = set(), {}
    for index, run in enumerate(runs):
        for key, past in ends.get(index, {}).items():
            reach[key] = max(past, reach.get(key, 0))
        if index < max(reach.get(ANY, 0), reach.get(run.bracket.compound, 0)):
            feeders.add(index)
    return feeders


def unmodelled_printer(feeders):
    """Whether a printer whose output this file cannot reproduce is among `feeders`, `runs_feeding_a_shell`'s.
    Its joined argv is not the bytes it writes, and the join is the safe-looking
    one (`printf 'git p%ssh …' u | bash`), so the case refuses; the plain forms
    reach `evaluated_scripts`. `docs/harness-boundaries.md`, *Git argv guard hook*."""
    for run in feeders:
        # A run can be assignments and nothing else, for which
        # `leading_command` answers `""`, which `list.index` would not
        # find: `X=1 | bash` would crash the hook, and a crash is empty
        # stdout, which `PreToolUse` treats as non-blocking.
        command_word = leading_command(run)
        if not command_word:
            continue
        name = program_name(command_word)
        arguments = run[run.index(command_word) + 1:]
        if name == "printf" and any("%" in element for element in arguments):
            return True
        if name == "echo" and any(element.startswith("-") and "e" in element
                                  for element in arguments):
            return True
    return False


def stdin_scripts(command):
    """Every script a shell in `command` is handed on its stdin.
    A here-string or heredoc puts the script in the command string, and only a
    run led by a shell counts, so `git commit -F - <<EOF` stays a filing."""
    # Bodies first: an apostrophe in one would leave this scan in quote state.
    openers = []
    spans = heredoc_spans(command, openers=openers)
    ordinary = [False] * len(command)
    # The same without a quoted substitution's text, which is one word to the runs around it.
    around = [False] * len(command)
    literal = [False] * len(command)
    escaped = None
    # A quoted substitution's text is shell text here: a body in it is taken off
    # the line, so the reading of its own command no longer holds the script.
    for index, state, _escaped in _quoting(command, data=[(start, end) for start, end, _ in spans]):
        ordinary[index], around[index] = state in ("", "nested"), not state
        if index == escaped:
            # An escaped metacharacter is part of the word: treated as a
            # boundary, the here-string of
            # `bash <<<git\\ push\\ origin\\ +HEAD:main` would yield `git\\`
            # alone while the redirection strip removes the whole thing.
            literal[index] = True
            escaped = None
            continue
        if ordinary[index] and command[index] == "\\":
            literal[index] = True
            escaped = index + 1

    def boundary(position):
        return (ordinary[position] and not literal[position]
                and command[position] in METACHARACTERS)

    # Bodies belong to introducers in order: in `bash <<A; cat <<B` the first
    # body is `bash`'s, though the last introducer before it is `<<B`.
    # `heredoc_spans` names each span's own opener, so a `<<` it did not read as
    # one, a shift or an undecodable delimiter, holds no place here.
    # The reader may stand on a line after the body: `cat <<'EOF' |`, the body, `bash`.
    bodies = [(start, end) for start, end, _ in spans]
    lines = carry_lines(command, bodies)
    readings = {}

    def consumed_at(opener):
        """Whether a shell runs what the `<<` at `opener` hands on, read as the text it stands in is."""
        shown = around if around[opener] else ordinary
        if id(shown) not in readings:
            readings[id(shown)] = HandedOn(lines, shown, command, bodies)
        return _consumes_as_script(lines, opener, shown, command, readings[id(shown)])

    for (start, end, _expands), opener in zip(spans, openers):
        if consumed_at(opener):
            yield command[start:end]

    index = 0
    while index < len(command):
        if not (ordinary[index] and command.startswith("<<<", index)):
            index += 1
            continue
        consumed = consumed_at(index)
        cursor = index + 3
        while cursor < len(command) and command[cursor] in " \t":
            cursor += 1
        word = word_end(command, cursor, [not literal[position] and value for position, value in enumerate(ordinary)])
        if consumed:
            # A here-string is quote-removed before the shell runs it and `shlex` has no
            # rule for a dollar quote, so it is normalised here; an undecodable one is
            # yielded whole and the recursive judge refuses it.
            text = command[cursor:word]
            if undecodable_dollar_quote(text):
                yield text
                index = max(word, index + 3)
                continue
            try:
                parts = shlex.split(strip_dollar_quotes(text), posix=True)
            except ValueError:
                parts = [text]
            if parts:
                yield " ".join(parts)
        index = max(word, index + 3)


def substitution_fed_shells(command):
    """Whether a process substitution supplies a shell in `command` its script.
    `bash < <(printf …)` runs the push while each pass judges half: the inner
    `printf` is data and the redirection strip removes `< <(…)`. Refused, not
    read, on `unmodelled_printer`'s argument; a run led by a printer is left alone.
    """
    ordinary = [False] * len(command)
    escaped = None
    bodies = [(start, end) for start, end, _ in heredoc_spans(command)]
    for index, in_quotes, in_comment in shell_positions(command, bodies):
        if index == escaped:
            escaped = None
            continue
        if command[index] == "\\" and not in_quotes and not in_comment:
            escaped = index + 1
            continue
        ordinary[index] = not in_quotes and not in_comment

    for index in range(len(command) - 1):
        if not (ordinary[index] and ordinary[index + 1]):
            continue
        if command[index:index + 2] not in ("<(", ">("):
            continue
        start, end = _run_bounds(command, index, ordinary)
        if reads_stdin_as_script(_run_words(command, start, end, ordinary)):
            return True
    return False


# The shells of another grammar, whose inline script is read for its git runs alone: refusing what bash would make of a
# `$_` or a `C:\\x` in the rest would be a false refusal (`docs/harness-boundaries.md`, *Git argv guard hook*).
FOREIGN_SHELLS = frozenset({"cmd", "powershell", "pwsh"})
# PowerShell's options that take no value; it reads any prefix of one.
POWERSHELL_SWITCHES = (
    "interactive",
    "login",
    "mta",
    "noexit",
    "nologo",
    "noninteractive",
    "noprofile",
    "noprofileloadtime",
    "sta",
)
FOREIGN_MOVES = {name: "cd" for name in ("cd", "chdir", "set-location", "sl")} | {
    "pushd": "pushd",
    "push-location": "pushd",
    "popd": "popd",
    "pop-location": "popd"}
# What may stand before a command in one of their runs: a variable it is assigned to, `@`, or `do`, `else` or `call`.
FOREIGN_PREFIX = re.compile(r"(?i)(?:\$(?:[\w:.]+|\{variable\})\s*=\s*|@|(?:do|else|call)\s+)+")
# The commands of theirs whose words run nothing, though one is `git`.
FOREIGN_READERS = re.compile(r"(?i)(?:rem|find|findstr|get|gcm|gci|gc|select|sls|test|where|write)(?:-|\Z)")
FOREIGN_NULL = re.compile(r"(?i)>\s*(?:\\?\$null|nul)(?![\w.])")


def foreign_script(name, argv):
    """The inline script `argv` hands `name`, one of `FOREIGN_SHELLS`, or an empty string where it hands none."""
    for position, word in enumerate(argv):
        if name == "cmd":
            # Git Bash rewrites a lone `/c` as a path, so `//c` is the spelling that works there.
            option = re.match(r"(?i)//?[ck]", word)
            if option:
                return " ".join([word[option.end():], *argv[position + 1:]])
            continue
        option = word[1:].lower() if word[0:1] in ("-", "/") else ""
        if option and "command".startswith(option) or option in ("commandwithargs", "cwa"):
            return " ".join(argv[position + 1:])
        if option and "file".startswith(option):
            return ""
        valued = position and argv[position - 1][0:1] in ("-", "/") and not any(
            switch.startswith(argv[position - 1][1:].lower()) for switch in POWERSHELL_SWITCHES)
        if not option and not valued:
            # Windows PowerShell takes a bare first word for the script, and `pwsh` for a file.
            return " ".join(argv[position:]) if name == "powershell" else ""
    return ""


# The curly quotes PowerShell reads as the plain ones, by code point.
CURLY_QUOTES = dict.fromkeys(range(0x2018, 0x201C), "'") | dict.fromkeys(range(0x201C, 0x201F), '"')


def comment_end(script, index):
    """Where the PowerShell comment opening at `index`, a `#` or a `<#`, ends."""
    if script[index] == "#":
        line = re.compile(r"[\r\n]").search(script, index)
        return line.start() if line else len(script)
    end = script.find("#>", index + 2)
    return len(script) if end < 0 else end + 2


def subexpression_end(script, index):
    """The `)` that closes the PowerShell `$(` whose body starts at `index`, or `None`: a backtick escapes there, and a
    backslash does not."""
    opened, opens_word = [")"], True
    while index < len(script):
        char, inner = script[index], opened[-1]
        if inner == ")" and opens_word and (char == "#" or script.startswith("<#", index)):
            index = comment_end(script, index)
            continue
        opens_word = inner == ")" and (char.isspace() or char in ";&|(){}")
        if char == "`" and inner != "'":
            index += 1
            # An escaped line end is white space.
            opens_word = inner == ")" and script[index:index + 1] in ("\r", "\n")
        elif inner != "'" and script.startswith("${", index):
            index = max(index, script.find("}", index))
        elif char == inner:
            opened.pop()
            if not opened:
                return index
        elif inner == ")" and char in "'\"(":
            opened.append(")" if char == "(" else char)
        elif inner == '"' and script.startswith("$(", index):
            opened.append(")")
            opens_word = True
            index += 1
        index += 1
    return None


def foreign_git(name, script):
    """`script`, in the grammar of `name`, cut to its runs of git and its directory changes and respelled for bash; an
    empty string where it runs no git."""
    cmd = name == "cmd"
    quotes, ends, escape = ('"', "&|()\n", "^") if cmd else ("'\"", ";&|(){}\r\n", "`")
    if not cmd:
        script = script.translate(CURLY_QUOTES)
    pieces, piece, quote, joined, index, nested, boundary = [], "", "", ";", 0, [], True
    while index < len(script):
        char, following = script[index], script[index + 1:index + 2]
        index += 1
        # Kept beside `piece`, whose last character may be a space that was escaped.
        opens_word, boundary = boundary and not quote, not quote and (char.isspace() or char in ends)
        if not cmd and opens_word and (char == "#" or char + following == "<#"):
            # A comment, whose apostrophe opens no quote.
            index, boundary = comment_end(script, index - 1), True
        elif not cmd and quote == '"' and char + following == "$(":
            # A string's subexpression runs whatever the string is for.
            end = subexpression_end(script, index + 1)
            if end is None:
                # An open quote, which the judge refuses: nothing here can say what runs.
                return "git '"
            nested.append(foreign_git(name, script[index + 1:end]))
            piece += "${subexpression}"
            index = end + 1
        elif not cmd and quote != "'" and char + following == "${" and "}" in script[index:]:
            # A variable, whose brace opens no block.
            piece += "${variable}"
            index, boundary = script.index("}", index) + 1, False
        elif not cmd and opens_word and char + following == "*>":
            # Every stream at once, which bash spells with no `*`.
            continue
        elif char == escape and following and not (quote and (cmd or quote == "'")):
            index += 2 if script.startswith("\r\n", index) else 1
            boundary = following in "\r\n"
            piece += " " if boundary else (
                "\\" + following if not quote or following in "\"$`" else following)
        elif char in quotes and quote in ("", char):
            quote = "" if quote else char
            piece += char
        elif char == "\\":
            piece += "/"
        elif cmd and (char in "$`" or char in "';" and not quote or char == "#" and opens_word):
            piece += "\\" + char
        elif char in ends and not quote and not (char == "&" and piece.endswith(">")):
            pieces.append((joined, piece))
            joined = "&&" if char == following == "&" else ";"
            index += following == char and char in "&|"
            piece = ""
        else:
            piece += char
    pieces.append((joined, piece))
    kept, runs_git, broken = "", False, False
    for joined, piece in pieces:
        piece = FOREIGN_NULL.sub(">/dev/null", FOREIGN_PREFIX.sub("", piece.strip(), count=1))
        lexer = shlex.shlex(piece, posix=True, punctuation_chars="")
        lexer.whitespace_split, lexer.commenters = True, ""
        words, starts = [], [0]
        try:
            for word in lexer:
                words.append(word)
                starts.append(lexer.instream.tell())
        except ValueError:
            # Kept whole where it names git, for the judge to refuse as the text bash cannot read either.
            words = piece.split()
            starts = [0] * len(words)
        lead = program_name(words[0]) if words else ""
        if lead in FOREIGN_MOVES:
            places = [word for word in words[1:] if word.lower() not in ("/d", "-path", "-literalpath")]
            piece = " ".join([FOREIGN_MOVES[lead], *map(shlex.quote, places[:1])])
        else:
            # Behind a wrapper too, as `start /wait git …` or `if exist x git …`.
            runners = FOREIGN_SHELLS | EVALUATORS | {"git"}
            run = next((at for at, word in enumerate(words) if program_name(word) in runners), None)
            if lead != "git" and (run is None or FOREIGN_READERS.match(lead) or runs_no_word(words)):
                broken = True
                continue
            # As spelled from there on: a word quoted again would hide its redirection or its variable.
            piece = piece[starts[run]:]
            runs_git = True
        kept += (f" {'&&' if joined == '&&' and not broken else ';'} " if kept else "") + piece
        broken = False
    return "; ".join(filter(None, [kept if runs_git else "", *nested]))


def evaluated_scripts(tokens, feeders=None):
    """Every token a shell evaluator in `tokens` will execute as a command, `feeders` being `runs_feeding_a_shell`'s.
    `shlex` returns a quoted script as one data token, so the inner pass would
    find no `git`. A run led by `echo` is text. A script on disk is the residual;
    `stdin_scripts` reads a here-string or heredoc one.
    """
    for run in command_runs(tokens):
        if runs_no_word(run):
            continue
        for index, token in enumerate(run):
            name = program_name(token)
            if name in EVALUATORS:
                argv = run[index + 1:]
                for position, element in enumerate(argv):
                    if SCRIPT_FLAG.match(element) and position + 1 < len(argv):
                        yield argv[position + 1]
                        break
            elif name == "eval":
                argv = run[index + 1:]
                if argv:
                    yield " ".join(argv)
            elif name in FOREIGN_SHELLS:
                script = foreign_git(name, foreign_script(name, run[index + 1:]))
                if script:
                    yield script

    # A shell with no script of its own reads one from the pipe, and the run
    # before it is where that text is written: `echo 'git push origin
    # +HEAD:main' | bash` runs the push. A printer's arguments are text under
    # `DATA_ONLY_COMMANDS` until a shell is on the other end of the pipe.
    for before in runs_feeding_a_shell(tokens) if feeders is None else feeders:
        command_word = leading_command(before)
        if program_name(command_word) not in DATA_ONLY_COMMANDS:
            continue
        # Sliced past the command word rather than past the first token:
        # with an assignment prefix the two differ, and `before[1:]` would
        # hand the judgement a string beginning `echo`, which the
        # data-only exemption waves through.
        spoken = before[before.index(command_word) + 1:]
        written = [element for element in spoken
                   if not element.startswith("-")]
        if written:
            yield " ".join(written)


# Commands whose arguments are text and never a command line. An allow-list, and
# the direction is load-bearing: a name missing costs an over-refusal, while
# listing the wrappers that execute their arguments fails open on the first one
# nobody thought of (`docs/harness-boundaries.md`, *Git argv guard hook*).
DATA_ONLY_COMMANDS = {"echo", "printf", ":", "true", "false"}

# A run led by one of these reads or lists the words after it, and cannot run
# them: `grep -n tee .claude/x` writes nothing, and `git rm` is `git_path_offence`'s.
READING_COMMANDS = frozenset({
    "cat",
    "diff",
    "file",
    "git",
    "grep",
    "head",
    "ls",
    "stat",
    "tail",
    "wc",
})


def runs_no_word(run):
    """Whether the run `run`, as words, is led by a printer or by a reader other than git, so no word of it runs."""
    return program_name(leading_command(run)) in (READING_COMMANDS | DATA_ONLY_COMMANDS) - {"git"}


# `shlex(punctuation_chars=True)` emits a maximal run of these as one token, so
# an operator can arrive glued to its neighbour and match no separator by name.
PUNCTUATION = set("();<>|&")

# What bash treats as a word separator when unquoted. Not the same set as
# PUNCTUATION, which is `shlex`'s: this one carries the whitespace, because
# the question it answers is where a word begins rather than where a token
# does.
METACHARACTERS = set("|&;()<> \t\n")

# What ends a command run. A subset of METACHARACTERS: a redirection
# operator and a space separate words within one run rather than ending
# it.
RUN_SEPARATORS = set(";&|()\n")


def is_boundary(token):
    """Whether `token` ends the command run it appears in.
    A token wholly of shell punctuation is a boundary whatever it is glued into:
    `);` in `git log -1; (echo ok);git push …`, and `<(` as well, since a
    process substitution runs before the command it is an argument to.
    """
    return token in SEPARATORS or (
        token != "" and all(char in PUNCTUATION for char in token))


def command_runs(tokens):
    """`tokens` split into the separate commands the shell would run."""
    current = []
    for token in tokens:
        if is_boundary(token):
            if current:
                yield current
            current = []
        else:
            current.append(token)
    if current:
        yield current


def git_segments(tokens):
    """Yield the argv slice of every `git` invocation in a compound command.
    A `git` token is an invocation only where a command can stand, so
    `echo git push …` is text. The test is the run's leading word, while the scan
    covers the whole run, as a wrapper puts the real command in the middle.
    """
    for run in command_runs(tokens):
        if runs_no_word(run):
            continue
        for index, token in enumerate(run):
            if program_name(token) != "git":
                continue
            yield run[index + 1:]


def after_global_options(segment):
    """`segment` from its subcommand onward, with git's global options dropped."""
    index = 0
    while index < len(segment) and segment[index].startswith("-"):
        index += 2 if segment[index] in GLOBAL_VALUE_FLAGS else 1
    return segment[index:]


def global_options(segment):
    """`segment`'s leading global options — everything before the subcommand.
    Position is the point: `-c` before the subcommand is configuration, and after
    `commit` it is "reuse this message", which refusing would break.
    """
    stripped = after_global_options(segment)
    if not stripped:
        return segment
    return segment[:len(segment) - len(stripped)]


def subcommand_of(segment):
    stripped = after_global_options(segment)
    return stripped[0] if stripped else ""


def push_position(segment):
    """The index of `push` in `segment` where it is the subcommand, or None.

    A non-flag after a flag is its value, without a list of value-taking
    globals, so `git --some-future-global X push` is still a push.
    """

    # Unless the flag is in `GLOBAL_VALUELESS_FLAGS` or carries its value after
    # `=`: then the non-flag is the subcommand, and `git --no-pager grep push`
    # is a `grep`.
    for index, element in enumerate(segment):
        if element.startswith("-"):
            continue
        if element == "push":
            return index
        previous = segment[index - 1] if index else ""
        if (not previous.startswith("-") or "=" in previous
                or previous in GLOBAL_VALUELESS_FLAGS):
            return None  # this is the subcommand, and it is not `push`
    return None


def push_offence(segment):
    """The reason to refuse a `git push`, or None — by allow-list.

    `push` is located rather than assumed to be first, so no global option,
    known or not, can hide it.
    """

    # `git log push` names a ref, not a push: `log` is the subcommand, and a
    # guard that fires on innocent traffic is one somebody turns off.
    start = push_position(segment)
    if start is None:
        return None
    rest = segment[start + 1:]

    for element in rest:
        if element.startswith("--force-with-lease="):
            continue
        if element.startswith("-") and element not in PUSH_ALLOWED_FLAGS:
            return (
                f"`git push {element}` is not one of the options this guard "
                "recognises. A push is admitted only when every part of it is "
                "known — one remote, one refspec naming a destination, and "
                "options from a fixed set. Refusing what is unrecognised is "
                "what stops the next spelling nobody listed."
            )

    positional = [a for a in rest if not a.startswith("-")]
    if len(positional) != 2:
        return (
            "a push must name a remote and exactly one refspec. "
            "`git push origin` and `git push origin HEAD` name no destination, "
            "so neither can be shown not to be a protected branch — a hook is "
            "given no repository state to resolve them against."
        )

    remote, refspec = positional
    if not SAFE_REMOTE.match(remote):
        return f"`{remote}` is not a plain remote name"

    forced = refspec.startswith("+") or bool(PUSH_FORCING_FLAGS.intersection(rest)) or any(
        element.startswith("--force-with-lease=") for element in rest)
    deleting = bool(PUSH_DELETING_FLAGS.intersection(rest))
    plus = refspec.startswith("+")
    refspec = refspec.removeprefix("+")
    if deleting:
        if ":" in refspec or refspec.startswith("+"):
            return "`git push --delete` takes the name of the branch it deletes, not a refspec"
        source, destination = "", refspec
    elif ":" in refspec:
        source, _, destination = refspec.partition(":")
        deleting = not source
    else:
        source, destination = refspec, refspec
    # Before the strip below, or `refs/heads/refs/tags/main`, a branch, reads as
    # the tag. These are the rules git tries ahead of `refs/heads/<name>`, of
    # which a git server itself refuses `refs/<name>` as a funny ref. A bare
    # `tags/main` names the same tag here and on origin; after a `:` it does not.
    shadows = ("refs/", "refs/tags/") + (() if ":" in refspec else ("tags/",))
    if any(destination == prefix + branch for prefix in shadows
           for branch in PROTECTED_BRANCHES):
        return (
            f"`{destination}` is what a short refspec source then reads on "
            "origin ahead of the branch of that name. Name it something else."
        )
    if (forced or deleting) and destination.startswith(("refs/", "tags/")) and not destination.startswith(
            "refs/heads/"):
        return (
            f"`{destination}` is not a branch, and a forced or deleting push is "
            "admitted onto a branch alone, whose last fetched tip the rescue "
            "hook keeps (docs/harness-boundaries.md, *The rescue hook*)"
        )
    # One prefix, not a loop: `refs/heads/heads/main` is a branch named
    # `heads/main`, and `heads/refs/heads/main` another, neither of them main.
    for prefix in ("refs/heads/", "heads/"):
        if destination.startswith(prefix):
            destination = destination[len(prefix):]
            break
    if source in UNRESOLVABLE_SOURCES and destination == source:
        return (
            f"`{source}` names no destination of its own; it updates whatever "
            "branch you are standing on, which a hook cannot resolve"
        )
    if not SAFE_REF.match(destination):
        return (
            f"`{destination}` is not a plain branch name. A wildcard or pattern "
            "destination can include a protected branch while equalling none — "
            "`refs/heads/*:refs/heads/*` is the case that made this an "
            "allow-list."
        )
    if destination in PROTECTED_BRANCHES:
        if deleting:
            return f"deleting `{destination}` on the remote is refused in every spelling of the push"
        if forced:
            spelled = "a `+` refspec is a force push, and " if plus else ""
            return f"{spelled}a force push to `{destination}` is refused in every spelling of the push"
        return (
            f"pushing to `{destination}` is a decision, not a step, in every "
            "spelling of the refspec"
        )
    return None


# The checks below refuse a trap rather than an attack: the command does what it
# says, and what it says loses work. Each message names the form that works, so
# the remedy arrives at the refusal (`docs/harness-boundaries.md`, *Git argv
# guard hook*).
LITERAL_CACHEINFO = (
    "`git update-index --cacheinfo` with a literal mode stages that mode "
    "whatever the file had, so a hard-coded one drops or adds an executable "
    "bit, and a Windows checkout never shows it in `git status`. Read the mode with "
    "`git ls-files -s <path>` and pass it through, then expect no `mode change` "
    "line in `git diff --summary origin/main...HEAD`."
)
REMOTE_RESET = (
    "`git reset --soft` to a remote-tracking ref names a ref every worktree "
    "shares and any fetch moves: a fetch between the fork and the reset puts "
    "the branch on the new base with the old tree, and the recommit reverts "
    "whatever landed meanwhile. Reset to the fork point by its SHA — "
    "`git merge-base HEAD origin/main`, read before any fetch — and check "
    "`git diff --stat origin/main...HEAD` before pushing."
)
STDIN_DATA_ROUTE = (
    " If the shell runs a script file and this text is that script's input, "
    "write the text to a file with `Write` and pass it as `< <path>`: this "
    "guard reads a shell's stdin as a script, quoted delimiter or not, since "
    "it cannot see what the script does with it. An issue helper is read as "
    "taking data anywhere on the line where nothing before it is an "
    "assignment, a function, a shell-state builtin such as `export` or "
    "`source`, or a `cd` but one onto a checkout's root, spelled "
    "`bash .claude/scripts/gh-issue-sweep.sh <args> <<'DELIM'` or "
    "`cat <<'DELIM' | bash .claude/scripts/gh-issue-sweep.sh <args>`, which "
    "is the route where `Write` is denied, as in a sweep; "
    "`docs/harness/pitfalls.md`, *Shell and encoding*, lists the shapes "
    "another check refuses there too."
)
CACHEINFO_MODE = re.compile(r"^[0-7]{6}(?:,|$)")
REMOTE_TRACKING = re.compile(r"^(?:refs/remotes/)?origin/")

# A subset by hand of the keys a written value runs a program from, `git -c`
# outliving the command. `core.editor`, `credential.helper` and the rest stay
# admitted, with a read and a removal, or `rerere.enabled` is refused with them.
RUNNING_CONFIG_KEY = re.compile(
    r"(?i)^(?:alias\..+|core\.pager|core\.hookspath|core\.sshcommand|diff\.external|.+\.cmd)$")
# The keys a global `-c` may set at any value: each runs no program and loads no other config. Everything else is
# refused, `include.path`, `core.editor`, `gpg.program` and `filter.*` among them, since a list of the keys that run
# something trails git's grammar as the push deny-list did.
INERT_OPTION_KEY = re.compile(
    r"(?i)^(?:user\.(?:name|email)|core\.(?:autocrlf|quotepath|longpaths|safecrlf|filemode|ignorecase|abbrev)"
    r"|color\..+|advice\..+|apply\.whitespace|diff\.(?:suppressblankempty|renames|noprefix)|push\.default"
    r"|rebase\.backend|init\.defaultbranch|merge\.conflictstyle|pull\.(?:rebase|ff)|gc\.auto"
    r"|i18n\.(?:commitencoding|logoutputencoding))$")
# Keys inert only at one literal value: an empty helper turns credentials off, an editor of `true` or `:` exits at once.
INERT_OPTION_SETTINGS = frozenset({
    ("credential.helper", ""),
    ("core.editor", "true"),
    ("core.editor", ":"),
    ("sequence.editor", "true"),
    ("sequence.editor", ":")})
# A remote's fetch refspec, which runs nothing but moves the refs `refspec_offence` holds a fetch's operands to.
FETCH_REFSPEC_KEY = re.compile(r"(?i)^remote\..+\.fetch$")
CONFIG_VALUE_OPTIONS = frozenset({"-f", "--file", "--blob", "--type", "--default", "--comment", "--value"})
CONFIG_WRITE_OPTIONS = frozenset({"--add", "--replace-all"})
CONFIG_OTHER_OPTIONS = frozenset({
    "--edit",
    "-e",
    "--get",
    "--get-all",
    "--get-color",
    "--get-colorbool",
    "--get-regexp",
    "--get-urlmatch",
    "--list",
    "-l",
    "--remove-section",
    "--rename-section",
    "--unset",
    "--unset-all"})
CONFIG_OTHER_ACTIONS = frozenset({"edit", "get", "list", "remove-section", "rename-section", "unset"})


def short_flag(element, subcommand, letters):
    """Which of `letters` the short option word `element` carries, or `None`."""
    if not element.startswith("-") or element.startswith("--"):
        return None
    stops = GLUED_VALUE_LETTERS.get(subcommand, "")
    for letter in element[1:]:
        if letter in letters:
            return letter
        if letter in stops:
            return None
    return None


def xargs_supplies_push(tokens):
    """Whether `xargs` hands a `git push` arguments this guard never sees.

    Only the push, whose destination cannot be read: `xargs` before anything
    else is ordinary, and a run led by a reader names it as data.
    """
    for run in command_runs(tokens):
        if program_name(leading_command(run)) in (
                READING_COMMANDS | DATA_ONLY_COMMANDS):
            continue
        names = [program_name(token) for token in run]
        if "xargs" not in names:
            continue
        for index in range(names.index("xargs") + 1, len(run)):
            if names[index] == "git" and subcommand_of(run[index + 1:]) == "push":
                return True
    return False


def fetch_offence(segment):
    """The reason to refuse a fetch or pull that can move a branch backwards.

    `-f`, and a fetch's `-u`, are what discard local commits; `refspec_offence`
    judges a `+` in a refspec, as it judges every destination.
    """
    stripped = after_global_options(segment)
    if not stripped or stripped[0] not in ("fetch", "pull"):
        return None
    kind = stripped[0]
    for element in stripped[1:]:
        name = element.split("=", 1)[0]
        if (short_flag(element, kind, "fu" if kind == "fetch" else "f")
                or (len(name) > 3 and "--force".startswith(name))
                or (kind == "fetch" and len(name) > 9
                    and "--update-head-ok".startswith(name))):
            return (
                f"`git {kind} {element}` can move a local branch to a commit "
                "that does not contain it, which discards local commits under "
                "a read's grant. Fetch without it; "
                f"`{MAIN_FAST_FORWARD}` fast-forwards."
            )
    return None


# The long options taking the next word as their value, each with the shortest
# prefix git reads as it on that subcommand: a fetch's `--negotiate-only` makes
# it `--negotiati`, a pull's `--ne`. One missed has its value read as an operand,
# which can hide the remote. `EXECUTING_LONG_FLAGS` refuses every word shorter
# than `--strategy` on a pull, hence its prefix here.
FETCH_VALUE_OPTIONS = {
    "fetch": {
        "--deepen": "--dee",
        "--depth": "--dep",
        "--filter": "--fi",
        "--jobs": "--j",
        "--negotiation-tip": "--negotiati",
        "--recurse-submodules-default": "--recurse-submodules-",
        "--server-option": "--ser",
        "--shallow-exclude": "--shallow-e",
        "--shallow-since": "--shallow-s",
        "--submodule-prefix": "--su",
    },
    "pull": {
        "--cleanup": "--cl",
        "--deepen": "--dee",
        "--depth": "--dep",
        "--negotiation-tip": "--ne",
        "--server-option": "--ser",
        "--shallow-exclude": "--shallow-e",
        "--shallow-since": "--shallow-s",
        "--strategy-option": "--strategy",
    },
}
FETCH_VALUE_LETTERS = {"fetch": frozenset("jo"), "pull": frozenset("Xos")}
# What may stand ahead of one in a cluster: each letter of that subcommand that
# takes no value. `-Sj` is `-S` with the key `j`, so a letter whose value is
# optional is not one, and `-ao` is `-a` then `-o`, so leaving one out hides a remote.
FETCH_CLUSTER_FLAGS = {"fetch": frozenset("46Pafkmnpqtuv"), "pull": frozenset("46afknpqtv")}

# `/ship`'s fast-forward of a `main` it is not standing on. The source is named
# in full because `main:main` takes origin's same-named tag first.
MAIN_FAST_FORWARD = "refs/heads/main:main"

# A branch of origin onto its own tracking ref, or a tag onto itself: only the
# value origin holds there, so it can poison nothing. The branch is named in full
# for the same reason. A dependabot rebase types that form with `$B` for both
# names.
ORIGIN_OWN_REF = re.compile(
    r"^\+?refs/(?:heads/(?P<branch>[^:]+):refs/remotes/origin/(?P=branch)"
    r"|tags/(?P<tag>[^:]+):refs/tags/(?P=tag))$")
# A pull request's head or merge from origin onto `refs/remotes/pr<n>` of its own number: a name no remote fetches into
# and no sweep or review reads.
PULL_REQUEST_REF = re.compile(r"^\+?(?:refs/)?pull/(?P<number>[0-9]+)/(?:head|merge):refs/remotes/pr(?P=number)$")


def takes_next_word(word, kind):
    """Whether this option word of a `kind`, a fetch or a pull, takes the next.

    A short letter does only at the end of its cluster, since in `-j4` the value
    is glued; a `=` is too, so `--depth=1` is no prefix of anything."""
    if word.startswith("--"):
        return any(word.startswith(shortest) and option.startswith(word)
                   for option, shortest in FETCH_VALUE_OPTIONS[kind].items())
    return (word.startswith("-") and word[-1] in FETCH_VALUE_LETTERS[kind]
            and set(word[1:-1]) <= FETCH_CLUSTER_FLAGS[kind])


def refspec_offence(segment):
    """The reason to refuse a fetch or a pull writing a ref of its own choosing.

    A destination, `--refmap` or `--stdin` writes what a sweep and `/ship`'s
    review bar trust, under a read's grant; only `MAIN_FAST_FORWARD` and
    `ORIGIN_OWN_REF` stay, from origin."""
    stripped = after_global_options(segment)
    if not stripped or stripped[0] not in ("fetch", "pull"):
        return None
    operands, position = [], 1
    while position < len(stripped):
        word = stripped[position]
        name = word.split("=", 1)[0]
        position += 1
        if takes_next_word(word, stripped[0]):
            position += 1
        elif not word.startswith("-"):
            operands.append(word)
        elif ((len(name) > 4 and "--refmap".startswith(name))
              or (stripped[0] == "fetch" and len(name) > 3
                  and "--stdin".startswith(name))):
            return (
                f"`git {stripped[0]} {word}` writes a ref no refspec operand "
                "names, under a read's grant. Fetch without it."
            )
    for refspec in operands[1:]:
        destination = refspec.partition(":")[2]
        # A reading of `$B` as empty or as whitespace leaves one ending in a
        # slash, which git refuses as invalid; the raw reading judges the rest.
        if destination and not destination.endswith("/") and not (
                operands[0] == "origin" and (
                    refspec == MAIN_FAST_FORWARD
                    or ORIGIN_OWN_REF.match(refspec)
                    or PULL_REQUEST_REF.match(refspec))):
            return (
                f"`{refspec}` writes a ref a plain fetch would not, which a "
                "sweep or a review may then trust. Fetch without a destination "
                f"and read FETCH_HEAD; `{MAIN_FAST_FORWARD}` from origin "
                "fast-forwards, and "
                "`refs/heads/<name>:refs/remotes/origin/<name>` tracks."
            )
    return None


def pull_offence(segment):
    """The reason to refuse an option that overrides `--ff-only`, or `None`."""
    stripped = after_global_options(segment)
    if not stripped or stripped[0] != "pull" or "--ff-only" not in stripped:
        return None
    for element in stripped[1:]:
        name = element.split("=", 1)[0]
        if (name in ("--no-ff", "--ff") or short_flag(element, "pull", "r")
                or (len(name) > 4 and "--rebase".startswith(name))):
            return (
                f"`{element}` beside `--ff-only` overrides it, and the pull "
                "that is granted is the one that cannot rewrite or merge. "
                "Drop the option."
            )
    return None


def config_offence(segment):
    """The refusal for a `git config` writing a key that runs a program, or None."""
    stripped = after_global_options(segment)
    if not stripped or stripped[0] != "config":
        return None
    operands, options, position = [], set(), 1
    while position < len(stripped):
        word = stripped[position]
        position += 1
        if not word.startswith("-"):
            operands.append(word)
            continue
        options.add(word.split("=", 1)[0])
        if word in CONFIG_VALUE_OPTIONS:
            position += 1
    if options & CONFIG_OTHER_OPTIONS or (operands and operands[0] in CONFIG_OTHER_ACTIONS):
        return None
    if operands[:1] == ["set"]:
        operands = operands[1:] + [""]
    if len(operands) < 2 and not options & CONFIG_WRITE_OPTIONS:
        return None
    if not operands or not RUNNING_CONFIG_KEY.match(operands[0]):
        return None
    return (
        f"`git config {operands[0]}` writes a key git runs a program from, the "
        "key a `git -c` is refused for, in a file that outlives this command. "
        "Hand it to the owner if it is wanted; other keys stay admitted."
    )


def running_config_option(options):
    """The key a global `-c` / `--config-env` in `options` sets outside the inert set, or None.

    Every spelling git reads: `-c k=v`, `-ck=v`, `--config-env k=V` and `--config-env=k=V`; only global options reach
    here, so `-c` after `commit` is its own flag, and `-C` is left alone. An allow-list: running keys outgrow a list."""
    for index, element in enumerate(options):
        from_environment = element == "--config-env" or element.startswith("--config-env=")
        if element in CONFIG_OPTIONS:
            value = options[index + 1] if index + 1 < len(options) else ""
        elif element.startswith("--config-env="):
            value = element.split("=", 1)[1]
        elif element.startswith("-c") and not element.startswith("--"):
            value = element[2:]
        else:
            continue
        key, _, setting = value.partition("=")
        if INERT_OPTION_KEY.match(key):
            continue
        # A value read from the environment is unseen, so only a key inert at any value passes that spelling.
        if not from_environment and (key.lower(), setting) in INERT_OPTION_SETTINGS:
            continue
        return key
    return None


def trap_offence(segment):
    """The refusal for a git command whose text shows it losing work, or None."""
    stripped = after_global_options(segment)
    if not stripped:
        return None
    subcommand, arguments = stripped[0], stripped[1:]
    # `--add` stages a path the index lacks, which has no mode to read back.
    if subcommand == "update-index" and "--add" not in arguments:
        for index, element in enumerate(arguments):
            value = None
            if element == "--cacheinfo" and index + 1 < len(arguments):
                value = arguments[index + 1]
            elif element.startswith("--cacheinfo="):
                value = element.split("=", 1)[1]
            if value is not None and CACHEINFO_MODE.match(value):
                return LITERAL_CACHEINFO
    if subcommand == "reset" and "--soft" in arguments and any(
            REMOTE_TRACKING.match(element) for element in arguments if not element.startswith("-")):
        return REMOTE_RESET
    return None


# ---- what a command writes -------------------------------------------------

# The directory the command runs in, from the hook event; `main` sets it.
EVENT_CWD = None

# What one verdict has read, off the disk or by a scan of the command, keyed by the reading; `offence`'s outermost
# call opens it and closes it. A command is judged once per write and directory, and each judgement resolved the same
# few paths some twenty times, at about a millisecond each on Windows, and scanned the same line or word up to nine
# times. What it returns is shared, so no caller changes it.
VERDICT_READS = None


def verdict_read(key, read):
    """`read()`, asked once per verdict under `key`; outside a verdict, every time."""
    if VERDICT_READS is None:
        return read()
    if key not in VERDICT_READS:
        VERDICT_READS[key] = read()
    return VERDICT_READS[key]


def real_path(path):
    """`os.path.realpath(path)`, read once per verdict."""
    return verdict_read(("realpath", path), lambda: os.path.realpath(path))


WRITING_REDIRECTION = re.compile(
    r"^(?:\d+|\{\w+\})?(?P<operator>&>>|&>|>>|>&|>\||<>|>)[ \t]*(?P<target>.*)$",
    re.DOTALL)

# Variables whose value this process shares with the session.
EXPANDABLE_VARIABLES = frozenset({
    "CLAUDE_PROJECT_DIR",
    "HOME",
    "TEMP",
    "TMP",
    "TMPDIR",
    "XDG_CONFIG_HOME",
    *NPM_USERCONFIG_VARIABLES,
})
VARIABLE_REFERENCE = re.compile(
    r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")

# A worktree's directory, by its place. A write under it is judged as that
# worktree's path whether a `.git` is left there or not, since it lands in that
# directory and not in the main checkout's files. Git is another matter: run in
# such a directory with no `.git` left, it resolves up to the main checkout.
WORKTREE_BELOW = re.compile(r"(?i)^\.claude[\\/]worktrees[\\/][^\\/]+[\\/](.*)$")

# Bash on Windows spells `C:\x` as `/c/x`, which `abspath` reads as `C:\c\x`.
DRIVE_SPELLING = re.compile(r"^/([A-Za-z])(?=/|$)")
# Its `/tmp` is a mount of its own, whose case it folds.
TMP_SPELLING = re.compile(r"(?i)^/tmp(?=/|$)")
# Any other `/name` is in Git's own install, not on the current drive as `abspath` reads it. The root itself and a glob
# or brace of its names stay judged as the drive's root, so `rm -rf /*` is refused.
GIT_BASH_ONLY = re.compile(r"^/[^/\\*?\[{]+(?=/|$)")


@functools.lru_cache(maxsize=None)
def git_bash_tmp():
    """The directory Git Bash mounts as `/tmp`: the user's temp directory as the registry names it.

    `tempfile.gettempdir()` alone would name an executor's private scratch, since `dispatch_run.py` moves `TEMP`; the
    mount is made once for the user and does not follow it. It answers only where the registry names none.
    """
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as handle:
            for name in ("TMP", "TEMP"):
                try:
                    value = winreg.QueryValueEx(handle, name)[0]
                except OSError:
                    continue
                if isinstance(value, str) and value.strip():
                    return winreg.ExpandEnvironmentStrings(value.strip())
    except (ImportError, OSError):
        pass
    return tempfile.gettempdir()


def windows_spelling(path):
    """`path` with Git Bash's `/c` or `/tmp` ahead of it spelled as Windows does; any other, and off Windows, as is."""
    if os.name != "nt":
        return path
    # Before a mount is read, as Git Bash does, a backslash separating too: `/usr/../*` is the root's. Two separators
    # open a share, which keeps its spelling.
    if re.match(r"/(?![/\\])", path):
        path = posixpath.normpath(path.replace("\\", "/"))
    if TMP_SPELLING.match(path):
        return git_bash_tmp() + path[len("/tmp"):]
    # `abspath("C:")` is that drive's working directory, not the drive.
    return DRIVE_SPELLING.sub(lambda match: match.group(1) + ":" + (os.sep if match.end() == len(path) else ""), path)


# What each verb writes: `destination` the last operand or a `-t` value, `every`
# each operand, `in-place` the files under `-i`, and `of` the `of=` operand.
# The list trails the programs that write, which the boundaries file states.
WRITING_VERBS = {
    "cp": "destination",
    "install": "destination",
    "ln": "destination",
    "mv": "every",
    "rm": "every",
    "rmdir": "every",
    "shred": "every",
    "tee": "every",
    "touch": "every",
    "truncate": "every",
    "unlink": "every",
    "perl": "in-place",
    "sed": "in-place",
    "dd": "of",
}
# Programs whose `install` is a subcommand, and not the coreutils verb.
PACKAGE_MANAGERS = frozenset({
    "apt",
    "apt-get",
    "brew",
    "bun",
    "bundle",
    "cargo",
    "choco",
    "composer",
    "conda",
    "dnf",
    "dotnet",
    "gem",
    "go",
    "npm",
    "pip",
    "pip3",
    "pipx",
    "playwright",
    "pnpm",
    "poetry",
    "scoop",
    "uv",
    "winget",
    "yarn",
})
# What may stand between one and its `install` beside options: `uv tool install`, `uv python install`.
MANAGER_NAMESPACES = frozenset({"global", "python", "tool"})
# The writers whose path git reads as a pathspec, so it expands a glob the shell was given quoted.
PATHSPEC_WRITERS = ("`git rm`", "`git checkout`", "`git restore`")
TARGET_OPTION_VERBS = frozenset({"cp", "install", "ln", "mv"})
# Verbs that remove, move, fill or link a directory whole, so its parent is a write:
# a link where a directory goes puts the files below its target where that directory's are read.
TREE_VERBS = frozenset({"cp", "install", "ln", "mv", "rm", "rmdir", "shred"})
# The sources of a `-T` copy or move, which fill the destination under names not known, as a `.` would.
FILLED = (".",)
# Verbs whose operand goes away, so a parent of the checkout goes with it.
REMOVING_VERBS = frozenset({"mv", "rm", "rmdir", "shred", "unlink"})

# Options that take a value, so their value is not read as an operand.
SHORT_VALUE_OPTIONS = {
    "cp": "S",
    "install": "gmoS",
    "ln": "S",
    "mv": "S",
    "sed": "l",
    "shred": "ns",
    "touch": "dr",
    "truncate": "rs",
}
LONG_VALUE_OPTIONS = {
    "cp": ("--suffix",),
    "install": ("--group", "--mode", "--owner", "--strip-program", "--suffix"),
    "ln": ("--suffix",),
    "mv": ("--suffix",),
    "sed": ("--expression", "--file", "--line-length"),
    "shred": ("--iterations", "--random-source", "--size"),
    "touch": ("--date", "--reference", "--time"),
    "truncate": ("--reference", "--size"),
}
FIND_EXECUTORS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
FIND_OUTPUT_FILES = frozenset({"-fls", "-fprint", "-fprint0", "-fprintf"})
FIND_VALUE_OPTIONS = frozenset({"-D"})
DIRECTORY_CHANGES = frozenset({"cd", "pushd", "popd"})
DIRECTORY_WRAPPERS = frozenset({"builtin", "command"})

# A glob is listed, and a copied tree read, when the hook runs, before any of the line does, so a run that writes
# a file can fill that directory first: a `git clone`, a `tar x` or a script, and a copy or a redirection too, since a
# `config.toml` that is no selector where it lands is one once a glob copies it under `mise/`. A run led by one of
# these writes nothing, and neither does a loop's head or end, unless it is redirected into a file. `shopt` is not
# one: `dotglob` makes a later `*` match a `.python-version` this guard's listing leaves out.
QUIET_COMMANDS = (READING_COMMANDS - {"git"}) | DATA_ONLY_COMMANDS | DIRECTORY_CHANGES | {
    "mkdir",
    "test",
    "[",
    "[[",
    "done",
    "esac",
    "fi",
    "}",
    "basename",
    "date",
    "dirname",
    "mktemp",
    "pwd",
    "set",
    "sleep",
    "wait"}
# Git's subcommands that write no file of the tree, when no option names one (`quiet_git`).
QUIET_GIT = frozenset({
    "blame",
    "describe",
    "diff",
    "log",
    "ls-files",
    "ls-tree",
    "merge-base",
    "rev-list",
    "rev-parse",
    "show",
    "show-ref",
    "status"})
# What may expand to an option the word does not show: an unquoted value splits wherever it stands in the word.
EXPANDING_OPTION = re.compile(r"[*?\[{]|-.*[*?\[{]|.*[$`]", re.DOTALL)
# `set`'s options that change no later run's program: not `-a`, which exports what the line then assigns.
SET_OPTION = re.compile(r"[-+][efux]*o?|pipefail|errexit|nounset|xtrace")
# A variable that names, or whose directory's configuration names, a program git or `set -x` runs.
PROGRAM_VARIABLE = re.compile(r"(?:GIT_\w*|PAGER|HOME|XDG_CONFIG_HOME|PS4)\+?=")
SORT_OPTION = re.compile(r"-[bdfghiMnRruVz]+|-t.?|-k[0-9.,bdfghiMnRrV]*")
QUIET_HEADS = frozenset({"for", "select", "case"})
# What `expanded_places` returns for a glob whose directory such a run may fill.
STAGED = "staged"
STAGING_COUNTS = {}
# The scripts `offence` is judging, the event's command first and the one being judged last.
ENCLOSING = []


def staging_counts(command, depth=0):
    """How many of `command`'s runs may write a file, as `(anywhere, by run)`: each run with the substitutions its
    words hold, and those no run holds, such as a heredoc body's, whose place on the line is not known."""
    if depth > MAX_NESTING:
        return 1, []
    if command not in STAGING_COUNTS:
        text = performed_text(command)

        def held(part, quotes=True):
            return substitution_stages(part, depth, quotes)

        items = [item for item in raw_runs(text) if not isinstance(item, str)]
        within = [sum(map(held, (*words, *written))) for words, written in items]
        runs = [run_stages(*item) + inner for item, inner in zip(items, within)]
        bodies = sum(held(join_continuations(body, quotes=False), False)
                     for body, quotes in expandable_regions(command) if not quotes)
        STAGING_COUNTS[command] = max(0, held(text) - sum(within)) + bodies, runs
    return STAGING_COUNTS[command]


def substitution_stages(text, depth, quotes=True):
    """How many runs of the substitutions `text` holds may write a file; `$((...))` is arithmetic, and runs only what
    it holds, where a backtick's or a `<(`'s `(...)` is a subshell."""
    bodies = substitutions(text, quotes=quotes, sums=False)
    if bodies and depth > MAX_NESTING:
        return 1
    count = 0
    for body in bodies:
        anywhere, runs = staging_counts(body, depth + 1)
        count += anywhere + sum(runs)
    return count


def staging_runs(command):
    """How many runs of `command` may write a file, its substitutions' included."""
    anywhere, runs = staging_counts(command)
    return anywhere + sum(runs)


def loops(command):
    """Whether a run of `command` holds a loop word, so a run in its body may read what its own last pass wrote."""
    return any(not isinstance(item, str) and LOOP_WORDS.intersection(target_literal(word) for word in item[0])
               for item in raw_runs(performed_text(command)))


def run_stages(words, written=()):
    """Whether the run `words`, redirected by `written`, may write a file."""
    # A word a substitution builds may name any program; one that is an assignment leads nothing.
    literals = [word if (literal := target_literal(word)) is None and ASSIGNMENT.match(word) else
                "$(" if literal is None else literal for word in words]
    command = leading_command(literals)
    lead = program_name(command)
    return bool(lead) and literals[0] not in QUIET_HEADS and lead not in QUIET_COMMANDS and not (
        lead == "git" and quiet_git(literals) or lead == "sort" and quiet_sort(literals)) or (
        lead == "set" and not all(map(SET_OPTION.fullmatch, literals[literals.index(command) + 1:]))) or any(
        PROGRAM_VARIABLE.match(word) for word in (literals[:literals.index(command)] if command else literals)) or any(
        (match := WRITING_REDIRECTION.match(text)) is not None and match.group("target").strip() not in (
            "",
            "-",
            "/dev/null") and not match.group("target").strip().isdigit() for text in written)


def quiet_git(literals):
    """Whether the run `literals`, led by git, is a `QUIET_GIT` one that names no file to write: no assignment or
    option before the subcommand but `-C` and `--no-pager`, no `--output` or its abbreviation, no word that may expand
    to one."""
    rest = literals[literals.index(leading_command(literals)) + 1:]
    if any(ASSIGNMENT.match(word) for word in literals[:len(literals) - len(rest)]):
        return False
    while rest[:1] in (["-C"], ["--no-pager"], ["-P"]):
        if rest[0] != "-C":
            rest = rest[1:]
            continue
        # An unquoted one may split into a subcommand, and the next word into its operand.
        if len(rest) < 2 or re.search(r"[$`*?\[{]", rest[1]):
            return False
        rest = rest[2:]
    return rest[:1] != [] and rest[0] in QUIET_GIT and not any(
        EXPANDING_OPTION.match(word) or word.startswith("--o") and word != "--oneline" for word in rest)


def quiet_sort(literals):
    """Whether the run `literals`, led by `sort`, has no option but those known to name no file and no program."""
    rest = literals[literals.index(leading_command(literals)) + 1:]
    return not any(EXPANDING_OPTION.match(word) or word.startswith("-") and not SORT_OPTION.fullmatch(word)
                   for word in rest)


# Whether the run `write_offence` is judging is one `run_stages` counts, and which of the line's runs it is; `None`
# outside it, read as one that is, with every other run before it.
JUDGED_STAGES = None
JUDGED_RUN = None
# Each word that ends a compound command, after which an operator applies to all of it, and what it closes.
COMPOUND_ENDS = {")": "(", "}": "{", "done": "do", "esac": "case", "fi": "if"}
COMPOUND_OPENINGS = frozenset({"(", "{", "if", "case", "for", "while", "do"})
COMPOUND_SPELLINGS = {word: word for word in ("{", "if", "case", "for", "while", "do", "}", "done", "esac", "fi")} | {
    "until": "while",
    "select": "for"}


def line_staged(command):
    """Whether another run on the line `command` belongs to may fill a directory before the judged one reads it.

    A later run counts only where `run_again_or_beside` holds, and the judged run's own writes only in a loop's body.
    Each script `ENCLOSING` holds around a nested one is asked too, and needs a second run beside the one holding it.
    """
    text = ENCLOSING[-1] if ENCLOSING else command
    anywhere, runs = staging_counts(text)
    looped, beside = (loops(text), True) if JUDGED_RUN is None else run_again_or_beside(text, JUDGED_RUN)
    if not looped and not beside:
        runs = runs[:JUDGED_RUN + 1]
    own = 0 if looped else 1 if JUDGED_STAGES is None else int(JUDGED_STAGES)
    return anywhere + sum(runs) > own or any(map(around_staged, ENCLOSING[:-1]))


def compound_words(words):
    """The reserved words that open, continue or close a compound command where run `words` begins, as spelled: a
    quoted one is a command's name. A loop's opener reads `while`, or `for` where its body may be a `{` group."""
    found = []
    for index, word in enumerate(words):
        if word in COMPOUND_SPELLINGS:
            found.append(COMPOUND_SPELLINGS[word])
            if found[-1] in ("for", "case"):
                break
        elif not (word.startswith("(") or word in COMMAND_PREFIX_WORDS | {"time"}
                  or word in ("-p", "--") and words[index - 1:index] == ["time"]
                  or word == "--" and words[max(index - 2, 0):index] == ["time", "-p"]):
            break
    return found


def close_compound(opened, word):
    """Take `word`, a closer, off the stack `opened`; whether it closed what `opened` ends in."""
    if not opened or opened[-1] != COMPOUND_ENDS[word]:
        return False
    opened.pop()
    if word == "}" and opened[-1:] == ["for"]:
        opened.pop()
    return True


def run_again_or_beside(command, judged):
    """`(looped, beside)` for run number `judged` of `command`: whether it may stand in a loop's body, and whether a run
    after it may start before it ends, in a pipeline or behind a `&`, or before a call of the function it stands in."""
    items = raw_runs(performed_text(command))
    place = [index for index, item in enumerate(items) if not isinstance(item, str)][judged]
    runs = [item[0] for item in items if not isinstance(item, str)]
    # What is open at the judged run; a closer that matches nothing is a `case` pattern or an argument.
    opened = []
    for item in items[:place + 1]:
        for word in [item] if isinstance(item, str) else compound_words(item[0]):
            if word in COMPOUND_ENDS:
                close_compound(opened, word)
            elif word == "do" and opened[-1:] in (["for"], ["while"]):
                opened[-1] = "do"
            elif word in COMPOUND_OPENINGS:
                opened.append(word)
    looped = not {"for", "while", "do"}.isdisjoint(opened)
    if any({"function", "coproc"}.intersection(map(target_literal, words))
           or any(re.search(r"\(\s*\)$", word) for word in words) for words in runs):
        return looped, True
    # An `esac` inside a run, as in `case x in esac`, ends a `case` this pairing would leave open.
    if any("esac" in item[0][1:] for item in items[place + 1:] if not isinstance(item, str)):
        return True, True
    # A pipe takes in the judged run while its own pipeline is open, a `&` while its list is, and either again once a
    # compound command opened before it ends; what opens and closes after it is one command of its list.
    pipeline = listed = True
    # `around` holds right after a `)` opened before the judged run: a run holding it, as `while (...)`, comes next.
    opened, around = [], False
    for item in items[place + 1:]:
        if not isinstance(item, str) or item in ("(", ")"):
            for word in [item] if isinstance(item, str) else compound_words(item[0]):
                if word == ")" and opened[-1:] == ["case"]:
                    continue
                if word in COMPOUND_ENDS:
                    if not close_compound(opened, word):
                        # It closes something other than what was read as open last, so the reading is out of step.
                        if opened:
                            return True, True
                        pipeline = listed = True
                        around = around or word == ")"
                        # Its opener was not seen.
                        looped = looped or word == "done"
                elif word == "do":
                    if opened[-1:] in (["for"], ["while"]):
                        opened[-1] = "do"
                    else:
                        looped = True
                elif around and word != "(":
                    looped = looped or word in ("for", "while")
                else:
                    opened.append(word)
            around = around and item == ")"
            continue
        around = False
        if opened:
            continue
        if item in ("|", "|&") and pipeline or item == "&" and listed:
            return looped, True
        if item in ("&&", "||"):
            pipeline = False
        elif item in (";", ";;", "\n", "&"):
            pipeline = listed = False
    # One never seen to close may have hidden the operator or the loop's end after it.
    return looped or bool(opened), bool(opened)


def around_staged(text):
    """Whether the line `text`, around a nested script, may fill a directory before that script reads it: one run
    beyond the one holding the script, or that one alone on a line that loops back to it."""
    return staging_runs(text) > (0 if loops(text) else 1)


def lands_trees(verb, words):
    """Whether `verb` with `words` may land a directory's contents: a move, a link, or `cp` with any option that
    could be `-r`, `-R`, `-a`, `--recursive` or `--archive`, wherever in the words it stands."""
    if verb in ("mv", "ln"):
        return True
    if verb != "cp":
        return False
    for literal in (target_literal(word) for word in words):
        if literal == "--":
            return False
        name = (literal or "-r").split("=")[0]
        if name.startswith("--") and len(name) > 2 and ("--recursive".startswith(name) or "--archive".startswith(name)):
            return True
        if name.startswith("-") and not name.startswith("--") and set(name[1:]) & set("rRa"):
            return True
    return False


def target_literal(word):
    """The text shell `word` spells, or `None` for a substitution or a parse failure."""
    return verdict_read(("literal", word), lambda: _target_literal(word))


def _target_literal(word):
    """`target_literal`'s body, uncached."""
    if word.startswith(("<(", ">(")) or substitutions(word):
        return None
    try:
        parsed = shlex.split(strip_dollar_quotes(word), posix=True)
    except ValueError:
        return None
    return parsed[0] if parsed else None


# A run that is one assignment or several, `S=/tmp/x`, as its raw word spells it: no `+=`, no index.
PLAIN_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
# Names bash sets, or reads back, of its own accord, so an assignment does not fix what they expand to.
SHELL_KEPT_VARIABLES = frozenset({
    "BASHPID",
    "COPROC",
    "DIRSTACK",
    "EPOCHREALTIME",
    "EPOCHSECONDS",
    "EUID",
    "FUNCNAME",
    "GROUPS",
    "HISTCMD",
    "LINENO",
    "MAPFILE",
    "OLDPWD",
    "OPTARG",
    "OPTIND",
    "PIPESTATUS",
    "PPID",
    "PWD",
    "RANDOM",
    "REPLY",
    "SECONDS",
    "SRANDOM",
    "UID",
    "_",
})
# Commands that may assign a name the line never spells: a sourced file, an evaluated string or trap, a loaded
# builtin, and a builtin handed the name as a word an expansion may compute.
NAME_ASSIGNERS = frozenset({
    ".",
    "source",
    "eval",
    "trap",
    "enable",
    "declare",
    "typeset",
    "local",
    "export",
    "readonly",
    "unset",
    "read",
    "readarray",
    "mapfile",
    "getopts",
    "let",
    "printf",
    "wait",
    "compgen",
})
# Words that run the command after them, with their options, in the shell itself.
SHELL_WRAPPERS = frozenset({"builtin", "command", "exec", "time"})
# Where bash evaluates arithmetic, which assigns a name an expansion computes: `((`, `$[`, `[[`'s operands, a
# subscript holding an expansion, and any `${` but a plain `${NAME}`, whose offsets are arithmetic. And `IFS`,
# which splits an unquoted value where the guard reads one word.
UNSEEN_ASSIGNMENT = re.compile(
    r"\(\(|\$\[|\[\[|\w\[[^\]]*\$|\$\{(?![A-Za-z_][A-Za-z0-9_]*\})|(?<![A-Za-z0-9_])IFS(?![A-Za-z0-9_])")
# A run led by one of these opens a body whose assignments are not the line's top level.
COMPOUND_OPENERS = frozenset({"if", "case", "for", "select", "while", "until", "function", "coproc", "{"})
# A run that may hold its assignment from the shell: a pipeline stage or a background job runs in a subshell.
SUBSHELL_OPERATORS = frozenset({"|", "|&", "&"})
LINE_VALUES = {}


def line_values(command):
    """The variables line `command` assigns a literal path itself, by name: each once, in a run of assignments alone
    ahead of any subshell or compound command, starting a list, in no pipeline or background job, before any use, and
    spelled nowhere else, so no `read`, `export` or `${S:=x}` changes it; its value holds no substitution, blank,
    glob, brace or leading `~`. A line that may assign a name unseen (`NAME_ASSIGNERS`, `UNSEEN_ASSIGNMENT`, a
    computed command, a function) expands none, and a name bash keeps itself never qualifies."""
    if command not in LINE_VALUES:
        LINE_VALUES[command] = _line_values(command)
    return LINE_VALUES[command]


def _line_values(command):
    """`line_values`' body, uncached."""
    spelled = VARIABLE_REFERENCE.sub("", command)
    text = performed_text(command)
    # A continuation may split a name or `((` so that no pattern over the raw text sees it.
    if UNSEEN_ASSIGNMENT.search(command) or re.search(r"\\\r?\n", command):
        return {}
    items = raw_runs(text)
    values, used, opened, before = {}, set(), False, None
    for position, item in enumerate(items):
        if isinstance(item, str):
            opened = opened or item in ("(", ")")
            before = item
            continue
        words, written = item
        # An unread value leaves its word an assignment, so `X=$(date)` assigns no name but the one it spells.
        literals = [target_literal(word) or (word if ASSIGNMENT.match(word) else "") for word in words]
        if may_assign_unseen(literals) or literals[:1] == ["function"] or any(word.endswith("()") for word in literals):
            return {}
        # Bash performs an assignment's own redirections before it assigns, so a name they spell is used first.
        used.update(match.group(1) or match.group(2) for text in written for match in VARIABLE_REFERENCE.finditer(text))
        after = items[position + 1] if position + 1 < len(items) else None
        assignments = [PLAIN_ASSIGNMENT.match(word) for word in words]
        if words and all(assignments) and not opened and before in (None, ";", "\n", "&") and (
                after not in SUBSHELL_OPERATORS):
            for match in assignments:
                name, raw = match.group(1), match.group(2)
                # A substitution reads as no literal, and a variable's `$` left in one makes `expanded_target` refuse.
                value = target_literal(raw) if raw else None
                if name in used or name in SHELL_KEPT_VARIABLES or not value or re.search(
                    r"[\s*?\[\]{}()]",
                    value
                ) or value.startswith("~") or ":~" in value or len(re.findall(
                    rf"(?<![A-Za-z0-9_]){name}(?![A-Za-z0-9_])",
                    spelled)) != 1:
                    continue
                values[name] = value
        used.update(match.group(1) or match.group(2) for text in words for match in VARIABLE_REFERENCE.finditer(text))
        opened = opened or bool(literals) and literals[0] in COMPOUND_OPENERS
    return values


def may_assign_unseen(literals):
    """Whether the run spelling `literals`, `""` for a word not read, may assign a name it does not spell: led by one
    of `NAME_ASSIGNERS`, by a word not read or by one an expansion, glob or brace computes, behind any assignment,
    reserved word and `SHELL_WRAPPERS` word."""
    words = list(literals)
    while words and (ASSIGNMENT.match(words[0]) or words[0] in COMMAND_PREFIX_WORDS or words[0] in SHELL_WRAPPERS):
        wrapper = words.pop(0) in SHELL_WRAPPERS
        while wrapper and words and words[0].startswith("-"):
            words.pop(0)
    if not words:
        return False
    lead = program_name(words[0]) if words[0] else ""
    # `[` alone is the test builtin, which no glob computes.
    return not lead or lead in NAME_ASSIGNERS or words[0] != "[" and any(mark in words[0] for mark in "$*?[{")


def expanded_target(literal, command, word=None):
    """`literal` with its known variables replaced, or `None` if one is unknown.

    Known means this process holds it and `command` does not set it, or `line_values` reads it from `command`, where
    the shell `word` spelling `literal` holds no single quote or backslash that may keep the `$` from expanding.
    """
    assigned = VARIABLE_REFERENCE.sub("", command)
    own = line_values(command) if word is not None and not any(mark in word for mark in "'\\") else {}
    failed = False

    def replace(match):
        nonlocal failed
        name = match.group(1) or match.group(2)
        if name in own:
            return own[name]
        value = os.environ.get(name)
        if (name not in EXPANDABLE_VARIABLES or not value or re.search(
            rf"(?<![A-Za-z0-9_]){name}(?![A-Za-z0-9_])",
            assigned)):
            failed = True
            return ""
        return value

    expanded = VARIABLE_REFERENCE.sub(replace, literal)
    return None if failed or "$" in expanded else expanded


def written_path(word, cwd, command):
    """The absolute path shell `word` names from `cwd`, or `None` if unreadable.

    `None` admits: refusing an unknown variable or a computed word is the false
    refusal the threat model files.
    """
    literal = target_literal(word)
    if not literal:
        return None
    raw = word.strip()
    if raw.startswith("~"):
        prefix = re.match(r"~[^/\\]*", raw).group(0)
        if prefix == "~":
            home = os.environ.get("HOME") or os.path.expanduser("~")
            literal = home + literal[1:]
        elif prefix == "~+" and cwd:
            literal = cwd + literal[2:]
        else:
            return None
    if "$" in literal:
        literal = expanded_target(literal, command, word)
        if literal is None:
            return None
    literal = windows_spelling(literal)
    if not (os.path.isabs(literal) or literal.startswith(("/", "\\"))):
        if cwd is None:
            return None
        literal = os.path.join(cwd, literal)
    if elsewhere(literal):
        # As spelled: `abspath` puts the cwd's drive before `\??\`, which Windows reads as the share all the same.
        return os.path.normpath(literal)
    if os.name == "nt" and GIT_BASH_ONLY.match(literal):
        return None
    if device_name(literal):
        # Windows makes a device of it, while Git Bash opens the file of that name where the shell stands.
        return os.path.normpath(literal)
    return os.path.normpath(os.path.abspath(literal))


def device_name(path):
    """Whether Windows reads the last name of `path`, as `nul`, as a device, though `path` spells none."""
    return not GRAMMAR.other_grammar(path) and GRAMMAR.other_grammar(os.path.abspath(path))


def elsewhere(path):
    """Whether `path` is on a share the session does not stand on, which no check here may open."""
    return GRAMMAR.foreign(path, EVENT_CWD, os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR"))


def checkout_of(path):
    """The root of the checkout holding `path`, or `None` outside one or on another machine."""
    if elsewhere(path):
        return None
    root = path
    while not os.path.exists(os.path.join(root, ".git")):
        parent = os.path.dirname(root)
        if parent == root:
            return None
        root = parent
    return root


def checkout_relative(path):
    """`path` from the root of the checkout holding it, or `None` outside one."""
    root = checkout_of(path)
    if root is None:
        return None
    relative = os.path.relpath(path, root)
    worktree = WORKTREE_BELOW.match(relative)
    return worktree.group(1) if worktree else relative


def in_linked_worktree(path):
    """Whether git run from `path` acts on a linked worktree: its `.git` file is there now.

    A directory under `.claude/worktrees/` with none acts on the main checkout,
    and one not yet on disk may be made bare by an earlier `mkdir` in the line."""
    root = checkout_of(path)
    return root is not None and os.path.isfile(os.path.join(root, ".git"))


def beneath(path, root):
    """Whether resolved `path` is `root` or sits under it."""
    path, root = os.path.normcase(path), os.path.normcase(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def scratch_checkout(path, roots=()):
    """Whether `path` is in a checkout under the temp root the session is not in.

    A mutation proof copies into one, and this target's denies are not about it. `roots` are temp roots beside this
    process's own.
    """
    if not any(beneath(path, real_path(root)) for root in (tempfile.gettempdir(), *roots)):
        return False
    session = checkout_of(os.path.abspath(EVENT_CWD or os.getcwd()))
    return session is None or not beneath(path, real_path(session))


def file_now(word, cwd, command):
    """Whether shell `word` names one regular file, no link, glob, brace or expansion but of a variable the line
    assigns itself (`line_values`), there when the hook runs: a tree only once a run on the line removes it and fills
    a directory in its place."""
    literal = target_literal(word)
    if not literal or any(mark in word for mark in "*?[{`") or "$" in word and (
            VARIABLE_REFERENCE.sub("", word).count("$") or not set(
                match.group(1) or match.group(2) for match in VARIABLE_REFERENCE.finditer(word)
            ) <= line_values(command).keys()):
        return False
    path = written_path(word, cwd, command)
    return path is not None and not elsewhere(path) and os.path.isfile(path) and not os.path.islink(path)


def scratch_landing(path):
    """Whether absolute `path`, resolved, is a `scratch_checkout` place, where a staged read is skipped.

    What another run on the line lands there is an accepted residual (docs/harness-boundaries.md, *The edit-target
    guard*). Git Bash's `/tmp` counts too, being above an executor's own temp directory.
    """
    return path is not None and not elsewhere(path) and scratch_checkout(
        real_path(path),
        (git_bash_tmp(),) if os.name == "nt" else ())


# `dispatch_run.py` sets it in each `/dispatch` executor's environment; set at all is the test, as the task list's.
DISPATCHED = "HARNESS_DISPATCHED"
# Below a main checkout, the dispatcher's own state: each run's `state.json` and `handbacks.json` decide what it
# launches. An executor's result goes under its own worktree's copy, which a `.git` file marks.
DISPATCH_STATE = ("artifacts", "dispatch")


def dispatcher_state(path, whole=False):
    """Whether a dispatched session's write to `path` reaches a main checkout's `artifacts/dispatch/`.

    A main checkout's `.git` is a directory, and it is no `scratch_checkout` the session stands outside nor a clone
    below its own linked worktree. Every such ancestor is asked, so a `.git` made below one hides nothing. `whole`
    counts a parent."""
    if DISPATCHED not in os.environ or elsewhere(path):
        return False
    stands = os.path.abspath(EVENT_CWD or os.getcwd())
    session, own = real_path(stands), real_path(checkout_of(stands)) if in_linked_worktree(stands) else None
    root = os.path.abspath(path)
    while True:
        if os.path.isdir(os.path.join(root, ".git")) and not (own and beneath(real_path(root), own)) and (
                beneath(session, real_path(root)) or not scratch_checkout(real_path(root))):
            parts = [part.lower() for part in re.split(r"[\\/]+", os.path.relpath(path, root))
                     if part not in ("", ".")]
            if parts[:2] == list(DISPATCH_STATE) or (whole and list(DISPATCH_STATE[:len(parts)]) == parts):
                return True
        parent = os.path.dirname(root)
        if parent == root:
            return False
        root = parent


def protected_target(path, whole=False):
    """The deny holding `path`, as spelled or where its links land, or `None`."""
    if scratch_checkout(real_path(path)):
        return None
    for place in (path, real_path(path)):
        relative = checkout_relative(place)
        named = denied_path(relative, whole) if relative is not None else None
        if named is not None:
            return named
    return None


def home_target(path, cwd, command, whole=False):
    """The name below the home that shell-written `path` reaches, or `None`.

    Judged as spelled and as resolved, whatever checkout holds it: containing is not owning. `whole`
    counts `~/.claude` itself. A project's memory file named whole is free: the editing tools write it as well.
    """
    if whole and os.path.basename(path) == "*":
        path = os.path.dirname(path)
    homes = [written_path("~", cwd, command), os.path.expanduser("~")]
    roots = {root for home in homes if home
             for root in (os.path.abspath(home), real_path(home))}
    for place in (path, real_path(path)):
        for root in roots:
            # Folded always, as the parts are: a home typed in another case is the home on a folding mount, which
            # `normcase` folds on Windows alone, so the parts are counted off the root rather than taken by `relpath`.
            folded, base = os.path.normcase(place).lower(), os.path.normcase(root).lower()
            if folded == base or not beneath(folded, base):
                continue
            depth = len([part for part in re.split(r"[\\/]+", os.path.normpath(root)) if part])
            parts = [part.lower() for part in re.split(r"[\\/]+", os.path.normpath(place)) if part][depth:]
            if parts[:2] == [".claude", "projects"] and (
                    len(parts) > 4 and parts[3] == "memory"
                    and not any(mark in part for part in parts for mark in "*?[{")):
                continue
            if home_place(parts) is not None or (parts[0] == ".claude" and (
                    (len(parts) > 1 and parts[1] in STANDING_DIRECTORIES)
                    or (len(parts) == 2 and parts[1] in STANDING_FILES)
                    or (whole and len(parts) == 1))) or (whole and (startup_tree(parts, whole) or any(
                        tuple(parts) == nested[:len(parts)] for nested in HOME_NESTED_FILES))):
                return "~/" + "/".join(parts)
    return moved_config(path, cwd, whole) or registry_target(path, whole)


def destination_offence(word, cwd, command, writer, whole=False, inside=None, landing=True):
    """The reason to refuse writing the file shell `word` names, or `None`.

    `inside` is the name a copy gives its source in the directory `word` names.
    `landing` is false for every removal, `rmdir`, `shred` and `find -delete` too.
    """
    path = written_path(word, cwd, command)
    if path is not None and inside is not None:
        path = os.path.join(path, inside)
    # As spelled too: `abspath` puts the cwd drive before `\??\`, which Windows then reads as the share.
    if path is not None and (elsewhere(path) or elsewhere(target_literal(word) or "")):
        return (
            f"{writer} would write `{path}`, a share or device path that no place "
            "this session stands on holds. The guard does not open it to judge it: "
            "a share would get your Windows credentials before you answer, and a "
            "device spelling of a local file passes the denies. Run it yourself if "
            "it is meant (docs/harness-boundaries.md, *Paths on another machine*)."
        )
    if path is not None and device_name(path):
        # A removal is the clean-up of such a file, which no rule protects.
        return None if not landing else (
            f"{writer} would write `{path}`: Git Bash makes a file of that name, which Windows then takes for a device "
            "and few programs can open or delete. To discard the output, write to `/dev/null`."
        )
    if path is not None and any(dispatcher_state(place, whole) for place in (path, real_path(path))):
        return (
            f"{writer} would write `{path}`, under a main checkout's `artifacts/dispatch/`: the dispatcher's own "
            "state, which decides what it launches, and a dispatched session writes none of it. The result goes "
            "in this worktree's `artifacts/dispatch/` (docs/harness-boundaries.md, *Headless dispatched sessions*)."
        )
    above = build_ancestor((path, real_path(path)), known_checkouts(cwd), True) if path is not None else None
    if above is not None:
        return (
            f"{writer} would write `{path}`, a file the .NET SDK or NuGet loads from a directory above "
            f"the checkout `{above}` into its next build, and no deny reaches above a checkout's root. Hand it to "
            "the owner (docs/harness-boundaries.md, *The edit-target guard*)."
        )
    # The glob is listed as well, since `> *.toml` writes the one `mise.toml` it matches; a removal lands nothing, so
    # what an earlier run staged under its glob is not asked of it, nor of a scratch place.
    staging = command if landing and not scratch_landing(path) else None
    if (path is not None and quoted_whole(word) and not writer.startswith(PATHSPEC_WRITERS)
            and not any(mark in (inside or "") for mark in "*?[{")):
        places = [path]
    else:
        places = expanded_places(path, staging) if path is not None else []
    if not isinstance(places, list):
        return unlisted_offence(path, writer, places is STAGED)
    if path is not None and (version_selector((path, real_path(path)), True) or expanded_selector(places)):
        return (
            f"{writer} would write `{path}`, a version file or mise config such as `.python-version` or `mise.toml`, "
            "which picks the Python that pyenv, uv, asdf or mise start from its directory down, the guards' own among "
            "them, and no deny names it. Hand it to the owner (docs/harness-boundaries.md, *The edit-target guard*)."
        )
    named = protected_target(path, whole) if path is not None else None
    if named is None:
        home = home_target(path, cwd, command, whole) if path is not None else None
        if home is None:
            return None
        return (
            f"{writer} would write `{path}`, which is `{home}`: a key, a shell "
            "profile, git's or npm's own configuration, what Python starts with or picks, what Windows runs at "
            "sign-in, or what `~/.claude` or `~/.claude.json` applies to later sessions. No rule judges a shell "
            "write there. Use an editing "
            "tool, where one does, or hand it to the owner "
            "(docs/harness-boundaries.md, *The edit-target guard*)."
        )
    return (
        f"{writer} would write `{path}`, which {named} protects, and a deny "
        "binds the editing tools alone, so this writes straight past it. Use "
        "an editing tool, where the rule judges the path, or hand it to the "
        "owner."
    )


def removal_offence(word, cwd, command, writer):
    """The reason to refuse removing the place shell `word` names, or `None`.

    The filesystem's root, the home directory and a strict parent of the checkout
    the command starts in or has moved to; `rm -rf .` is the checkout itself.
    """
    path = written_path(word, cwd, command)
    if path is None:
        return None
    # `rm -rf ../*` takes the checkout with the rest of what the star holds.
    if os.path.basename(path) == "*":
        path = os.path.dirname(path)
    place = None
    if os.path.dirname(path) == path:
        place = "the filesystem's root"
    elif os.path.normcase(path) == os.path.normcase(written_path("~", cwd, command) or ""):
        place = "the home directory"
    for start in (EVENT_CWD or os.getcwd(), cwd):
        root = checkout_of(os.path.abspath(start)) if start and not elsewhere(start) else None
        if place is None and root is not None and beneath(root, path) and (
                os.path.normcase(root) != os.path.normcase(path)):
            place = f"a parent of the checkout `{root}`"
    if place is None:
        return None
    return (
        f"{writer} would remove `{path}`, {place}, and this checkout or every "
        "session's home with it. Name what is below it."
    )


def ordinary_positions(command):
    """Whether each character of `command` is unquoted, unescaped shell text."""
    ordinary = [False] * len(command)
    escaped = None
    for index, in_quotes, in_comment in shell_positions(command):
        if index == escaped:
            escaped = None
            continue
        if command[index] == "\\" and not in_quotes and not in_comment:
            escaped = index + 1
            continue
        ordinary[index] = not in_quotes and not in_comment
    return ordinary


RUN_OPERATORS = ("&&", "||", "|&", ";;", "|", "&", ";", "\n")


def raw_runs(command):
    """`command`'s runs as `(words, redirections)`, quoting intact, with `(`, `)` and operators.

    `shlex` removes the quotes that decide whether `~` or `$` expands. Each
    `RUN_OPERATORS` entry decides whether a `cd` moves the next run's shell.
    """
    return verdict_read(("runs", command), lambda: _raw_runs(command))


def _raw_runs(command):
    """`raw_runs`' body, uncached: a nest of subshells keeps the whole line's runs and not each level's."""
    ordinary = ordinary_positions(command)
    spans = dict(redirection_spans(command, ordinary))
    runs, words, written, index = [], [], [], 0

    def finish():
        nonlocal words, written
        if words or written:
            runs.append((words, written))
        words, written = [], []

    while index < len(command):
        if spans.get(index, index) > index:
            written.append(command[index:spans[index]])
            index = spans[index]
            continue
        if ordinary[index] and command[index] in " \t":
            index += 1
            continue
        if ordinary[index] and command[index] == "(" and words:
            close = _closing_paren(command, index + 1)
            if close is None:
                break
            words.append(command[index:close + 1])
            runs.extend(["(", *_raw_runs(command[index + 1:close]), ")"])
            index = close + 1
            continue
        end = word_end(command, index, ordinary)
        if end == index:
            finish()
            # An opener with no closer stops the walk: bash cannot parse what
            # follows it, and rescanning from each one would be quadratic.
            if command[index] in "$`":
                break
            if command[index] in "()":
                runs.append(command[index])
            operator = next((op for op in RUN_OPERATORS if command.startswith(op, index)), None)
            if operator is not None:
                runs.append(operator)
                index += len(operator)
                continue
            index += 1
            continue
        words.append(command[index:end])
        index = end
    finish()
    return runs


def _glued_raw(raw, literal, cut):
    """The raw text of `literal[cut:]`, whose quoting still decides what expands."""
    return raw[cut:] if raw.startswith(literal[:cut]) else shlex.quote(literal[cut:])


def backup_word(word, suffix):
    """The shell word naming `word`'s `-i` backup: `*` in `suffix` is its name."""
    literal = target_literal(word)
    if literal is None or "*" not in suffix:
        return word + shlex.quote(suffix)
    named = suffix.replace("*", os.path.basename(literal))
    return shlex.quote(named if "/" in suffix
                       else os.path.join(os.path.dirname(literal), named))


def verb_destinations(verb, words):
    """The raw words `verb` writes, each with the sources a copy puts inside it and the source words that land.

    A hard link makes its source writable under another name, so its sources count; a symbolic link is judged where
    it lands; a `-i` backup is a write. The last item holds the sources even under `-T`, whose second is `FILLED`,
    and whether a symbolic link's source is read from the link's directory, as it is without `-r`."""
    literals = [target_literal(word) for word in words]
    model = WRITING_VERBS[verb]
    if model == "of":
        return [(_glued_raw(raw, literal, 3), None, False, ((), False))
                for raw, literal in zip(words, literals)
                if literal and literal.startswith("of=")]

    operands, targets, suffixes = [], [], []
    in_place = script_given = directory_mode = options_done = False
    symbolic = hard_link = no_target = no_dereference = relative = False
    short_values = SHORT_VALUE_OPTIONS.get(verb, "")
    long_values = LONG_VALUE_OPTIONS.get(verb, ())
    position = 0
    while position < len(words):
        raw, literal = words[position], literals[position]
        position += 1
        if literal is None or options_done or literal in ("-", "") or (
                not literal.startswith("-")):
            operands.append(raw)
            continue
        if literal == "--":
            options_done = True
            continue
        if literal.startswith("--"):
            name, equals, _ = literal.partition("=")

            def abbreviates(option):
                return len(name) > 2 and option.startswith(name)

            if verb in TARGET_OPTION_VERBS and abbreviates("--no-target-directory"):
                no_target = True
            elif verb in TARGET_OPTION_VERBS and abbreviates("--target-directory"):
                if equals:
                    targets.append(_glued_raw(raw, literal, len(name) + 1))
                elif position < len(words):
                    targets.append(words[position])
                    position += 1
            elif verb == "sed" and abbreviates("--in-place"):
                in_place = True
                if equals:
                    suffixes.append(literal[len(name) + 1:])
            elif verb == "ln" and abbreviates("--symbolic") and not abbreviates("--suffix"):
                symbolic = True
            elif verb == "ln" and abbreviates("--relative"):
                relative = True
            elif verb == "ln" and abbreviates("--no-dereference"):
                no_dereference = True
            elif verb == "cp" and abbreviates("--link"):
                hard_link = True
            elif verb == "install" and abbreviates("--directory"):
                directory_mode = True
            else:
                if verb == "sed" and (abbreviates("--expression") or abbreviates("--file")):
                    script_given = True
                if not equals and any(abbreviates(option) for option in long_values):
                    position += 1
            continue
        letters = literal[1:]
        for offset, letter in enumerate(letters):
            rest = letters[offset + 1:]
            if verb in ("sed", "perl") and letter == "i":
                in_place = True
                if rest:
                    suffixes.append(rest)
                break
            if verb == "ln" and letter == "s":
                symbolic = True
                continue
            if verb == "ln" and letter == "r":
                relative = True
                continue
            # BSD's `-h` is GNU's `-n`; GNU has no `-h`.
            if verb == "ln" and letter in "hn":
                no_dereference = True
                continue
            if verb == "cp" and letter == "l":
                hard_link = True
                continue
            if verb in TARGET_OPTION_VERBS and letter == "T":
                no_target = True
                continue
            if verb in TARGET_OPTION_VERBS and letter == "t":
                if rest:
                    targets.append(_glued_raw(raw, literal, offset + 2))
                elif position < len(words):
                    targets.append(words[position])
                    position += 1
                break
            if verb == "install" and letter == "d":
                directory_mode = True
                continue
            script_letter = (verb == "sed" and letter in "ef") or (
                verb == "perl" and letter in "eE")
            if script_letter:
                script_given = True
            if script_letter or letter in short_values:
                if not rest:
                    position += 1
                break
            if verb == "perl" and letter in "CDFIMdmx":
                break

    whole_list = model == "every" or directory_mode or hard_link or (
        verb == "ln" and not symbolic)
    if model != "in-place":
        if verb in TARGET_OPTION_VERBS and not directory_mode and (
                targets or len(operands) > 1):
            sources = operands if targets else operands[:-1]
            landed = [(
                word,
                FILLED if no_target else sources,
                bool(targets) or len(sources) > 1,
                (tuple(sources), symbolic and not relative))
                      for word in (targets or operands[-1:])]
            # `ln -n` replaces a link to a directory, which `landings` reads as the
            # directory and links inside, so the destination is judged itself as well.
            landed += [(word, None, False, ((), False)) for word in operands[-1:]
                       if no_dereference and not (no_target or targets)]
            return [(word, None, False, ((), False)) for word in sources] * whole_list + landed
        return [(word, None, False, ((), False)) for word in operands + targets] * whole_list
    if not in_place:
        return []
    files = operands if script_given else operands[1:]
    return [(word, None, False, ((), False)) for word in files + [
        backup_word(word, suffix) for suffix in suffixes for word in files]]


def landings(destination, sources, into, cwd, command):
    """The names a copy or move gives `sources` inside `destination`, or `[None]`.

    `None` is the destination itself: it is a file, or a source's name is not
    known, as for a glob or a brace. A source of `.` or `..` fills the directory whole.
    """
    literal = target_literal(destination) or ""
    path = written_path(destination, cwd, command)
    if not (into or literal.endswith(("/", "\\")) or (
            path and not elsewhere(path) and os.path.isdir(path))):
        return [None]
    names = []
    for source in sources:
        spelled = (target_literal(source) or "").rstrip("/\\")
        if "$" in spelled:
            spelled = (expanded_target(spelled, command, source) or spelled).rstrip("/\\")
        last = re.split(r"[\\/]", spelled)[-1]
        found = written_path(source, cwd, command)
        # A source in Git's own install is no place to judge, and lands under the name it spells all the same.
        named = os.name == "nt" and "$" not in spelled and GIT_BASH_ONLY.match(windows_spelling(spelled))
        if last in ("", ".", "..") or (found is None and not named) or any(
                mark in spelled for mark in "*?[{"):
            return [None]
        names.append(os.path.basename(found) if found else last)
    return names or [None]


def find_offence(words, cwd, command):
    """The reason to refuse `find`'s own words: `-delete` from a start, an output file.

    `-delete` is `rm -r` from each start, so `.`, no start and `-files0-from` are
    the checkout at most. What an `-exec` runs is that verb's own to answer for.
    """
    literals = [target_literal(word) for word in words]
    position, starts, files, deleting = 0, [], [], False
    while position < len(words) and (literals[position] or "") in ("-H", "-L", "-P", *FIND_VALUE_OPTIONS) or (
            position < len(words) and (literals[position] or "").startswith("-O")):
        position += 2 if literals[position] in FIND_VALUE_OPTIONS else 1
    while position < len(words) and not (
            literals[position] and literals[position][0] in "-(!),"):
        starts.append(words[position])
        position += 1
    while position < len(words):
        literal = literals[position]
        position += 1
        if literal == "-delete":
            deleting = True
        elif literal in FIND_OUTPUT_FILES and position < len(words):
            files.append(words[position])
            position += 1
        elif literal in FIND_EXECUTORS:
            while position < len(words) and literals[position] not in (";", "+"):
                position += 1
    for start in starts if deleting else ():
        refusal = (removal_offence(start, cwd, command, "`find -delete`")
                   or destination_offence(start, cwd, command, "`find -delete`", True, landing=False))
        if refusal is not None:
            return refusal
    for word in files:
        refusal = destination_offence(word, cwd, command, "`find`")
        if refusal is not None:
            return refusal
    return None


def verb_offence(verb, operands, cwd, command, writer):
    """The reason to refuse writing verb `verb` with `operands`, or `None`."""
    for word, sources, into, (carried, from_link) in verb_destinations(verb, operands):
        refusal = removal_offence(word, cwd, command, writer) if (
            (sources is None or sources is FILLED) and verb in REMOVING_VERBS) else None
        # A source that is nothing now may be a tree an earlier run on the line fills, and its read would see neither.
        if refusal is None and carried and lands_trees(verb, operands) and line_staged(command) and not (
                scratch_landing(written_path(word, cwd, command))
                or all(file_now(source, cwd, command) for source in carried)):
            refusal = unlisted_offence(carried[0], writer, True)
        if refusal is None and carried:
            refusal = source_tree_offence(carried, word, into, sources is FILLED, from_link, cwd, command, writer)
        if refusal is not None:
            return refusal
        names = [None] if sources is None or verb not in TREE_VERBS else (
            landings(word, sources, into, cwd, command))
        if names == [None] and sources and verb in TREE_VERBS:
            refusal = unknown_landing_offence(word, sources, cwd, command, writer, into)
            if refusal is not None:
                return refusal
        for name in names:
            refusal = destination_offence(
                word,
                cwd,
                command,
                writer,
                verb in TREE_VERBS,
                name,
                verb not in ("rm", "rmdir", "shred", "unlink"))
            if refusal is not None:
                return refusal
    return None


def manager_install(literals, index, past):
    """Whether the `install` at `index` is a package manager's subcommand; `past` ends the words an `env` took."""
    for position in range(index - 1, past - 1, -1):
        before, ahead = literals[position], literals[position - 1] if position else ""
        if program_name(before or "") in PACKAGE_MANAGERS:
            # After an option it may be that option's value, as in `uv run --with pip install a b`.
            return ahead == "-m" or not (ahead or "-").startswith("-")
        option = (before or "").startswith("-") and before != "--" and before not in FIND_EXECUTORS
        if not option and before not in MANAGER_NAMESPACES:
            return False
    return False


def writing_verb_offence(words, cwd, command):
    """The reason to refuse a writing verb in the run `words`, or `None`.

    Anywhere in the run, since a wrapper puts it mid-run (`sudo tee`, `env cp`,
    `find -exec cp`); a run led by a reader or a printer cannot run those words.
    """
    literals = [target_literal(word) for word in words]
    lead = [word or "" for word in literals]
    if runs_no_word(lead) or program_name(leading_command(lead)) == "git":
        return None
    finder, past = None, 0
    for index, literal in enumerate(literals):
        if literal is None or ASSIGNMENT.match(words[index]) or index < past:
            continue
        if finder is not None and (literal in FIND_EXECUTORS or literal in (";", "+")):
            # Each command `find -exec` runs starts from find's own directory, whatever an `env -C` before it moved.
            cwd = finder[0]
        verb = program_name(literal)
        if verb == "env":
            # `env -C DIR` runs what follows it from DIR; the words its options took are not commands.
            cwd, past = env_directory(words, literals, index, cwd, command)
        if verb == "find" and finder is None:
            finder = (cwd,)
        if verb == "find":
            refusal = find_offence(words[index + 1:], cwd, command)
            if refusal is not None:
                return refusal
        if verb not in WRITING_VERBS or verb == "install" and manager_install(literals, index, past):
            continue
        operands = words[index + 1:]
        if any(word in FIND_EXECUTORS for word in literals[:index]):
            for cut, word in enumerate(literals[index + 1:]):
                if word in (";", "+"):
                    operands = operands[:cut]
                    break
        refusal = verb_offence(verb, operands, cwd, command, f"`{verb}`")
        if refusal is not None:
            return refusal
    return None


# `env`'s options that take a value: `-u NAME`, `-C DIR`, `-S STRING` and `-a ARG`, and their long names, which
# getopt_long also takes as any prefix only one of its names has.
ENV_VALUED = {"u": "unset", "C": "chdir", "S": "split-string", "a": "argv0"}
ENV_LONG = (
    "argv0",
    "block-signal",
    "chdir",
    "debug",
    "default-signal",
    "help",
    "ignore-environment",
    "ignore-signal",
    "list-signal-handling",
    "null",
    "split-string",
    "unset",
    "version")


def env_directory(words, literals, index, cwd, command):
    """`(directory, position)` for the `env` at `index`: where it runs its command from, `cwd` moved by each
    `-C`/`--chdir` or `None` if unreadable, and the position of the first word past its options."""
    position = index + 1
    while position < len(literals):
        literal = literals[position]
        if literal is None:
            # An option spelled with an expansion may be a `-C` nobody can read.
            return (None if words[position].lstrip("\"'").startswith("-") else cwd), position
        if literal == "--" or not literal.startswith("-") or literal == "-":
            break
        position += 1
        if literal.startswith("--"):
            name, given, value = literal[2:].partition("=")
            names = [long for long in ENV_LONG if long.startswith(name)] if name else []
            long = names[0] if len(names) == 1 or name in ENV_LONG else None
            if long not in ENV_VALUED.values():
                continue
            if not given:
                value, position = (words[position] if position < len(words) else None), position + 1
            else:
                value = shlex.quote(value)
            if long == "chdir":
                cwd = None if value is None or cwd is None else written_path(value, cwd, command)
            elif long == "split-string":
                # The string is split and read as more options, a `-C` among them, so the directory is unknown.
                cwd = None
            continue
        for at, letter in enumerate(literal[1:], 1):
            if letter not in ENV_VALUED:
                continue
            rest = literal[at + 1:]
            if rest:
                value = shlex.quote(rest)
            else:
                value, position = (words[position] if position < len(words) else None), position + 1
            if letter == "C":
                cwd = None if value is None or cwd is None else written_path(value, cwd, command)
            elif letter == "S":
                cwd = None
            break
    return cwd, position


def _git_operands(words, literals, value_options):
    """`(options, before, after)` of a git verb's words: `after` follows a `--`."""
    options, before, after, position = [], [], None, 0
    while position < len(words):
        raw, literal = words[position], literals[position]
        position += 1
        # A word holding a substitution has no literal, and is an option all the same.
        spelled = literal if literal is not None else raw.strip("\"'")
        if after is not None:
            after.append(raw)
        elif literal == "--":
            after = []
        elif spelled.startswith("-") and spelled != "-":
            options.append(spelled)
            if literal in value_options:
                if position < len(words):
                    options.append(literals[position] or "$")
                position += 1
        else:
            before.append(raw)
    return options, before, after or []


def _has_short_letter(options, letter):
    """Whether a short cluster in `options` carries `letter`."""
    return any(re.fullmatch(rf"-[A-Za-z]*{letter}[A-Za-z]*", option) for option in options)


def _restore_source(options):
    """The `--source` of `git restore`'s `options`, spelled any way git takes it."""
    for index, option in enumerate(options):
        name, equals, value = option.partition("=")
        if name.startswith("--") and len(name) > 3 and "--source".startswith(name):
            return value if equals else (options[index + 1] if index + 1 < len(options) else "")
        cluster = re.fullmatch(r"-[A-Za-z]*s(.*)", option)
        if cluster and not option.startswith("--"):
            return cluster.group(1) or (options[index + 1] if index + 1 < len(options) else "")
    return None


def git_runs(words, cwd, command):
    """`(words, literals, directory)` for each git the run `words` holds: what follows its global options, and where it
    runs from `cwd`, `None` if unreadable.

    Anywhere in the run, as `git_segments` finds one, since a wrapper leads it: `timeout 60 git …`, `env -C DIR git …`.
    Where git leads, the rest are its own words."""
    literals = [target_literal(word) for word in words]
    lead = [word or "" for word in literals]
    if runs_no_word(lead):
        return
    alone, past = program_name(leading_command(lead)) == "git", 0
    for index, literal in enumerate(literals):
        if index < past or literal is None or ASSIGNMENT.match(words[index]):
            continue
        name = program_name(literal)
        if name == "env":
            cwd, past = env_directory(words, literals, index, cwd, command)
        if name != "git":
            continue
        here, position = cwd, index + 1
        while position < len(words) and (literals[position] or "").startswith("-"):
            if literals[position] == "-C" and position + 1 < len(words):
                here = written_path(words[position + 1], here, command)
            position += 2 if literals[position] in GLOBAL_VALUE_FLAGS else 1
        yield words[position:], literals[position:], here
        if alone:
            return


def output_offence(words, cwd, command):
    """The reason to refuse a git `--output` or `--output-directory` naming a denied path, or `None`.

    Judged as a `>` redirection is, by where it writes; git takes any unambiguous abbreviation, so a long option from
    `--ou` up that begins either name counts. An unreadable value is left to the same `None` a redirection's gets.
    """
    for run in git_runs(words, cwd, command):
        refusal = _output_offence(*run, command)
        if refusal is not None:
            return refusal
    return None


def _output_offence(words, literals, cwd, command):
    """`output_offence` for one git, as `git_runs` gives it."""
    if cwd is None:
        return None
    # `-o` is `--output` on `archive` and `--output-directory` on `format-patch`, and something else elsewhere.
    short = literals[:1] in (["archive"], ["format-patch"])
    for index, (word, literal) in enumerate(zip(words, literals)):
        option = literal if literal is not None else word
        if short and short_flag(option, literals[0], "o") == "o":
            rest = option[option.index("o") + 1:]
            option = "--output=" + rest if rest else "--output"
        name, joined, value = option.partition("=")
        if len(name) < 4 or not "--output-directory".startswith(name):
            continue
        if joined:
            target = shlex.quote(value) if literal is not None else value
        elif index + 1 < len(words):
            target = words[index + 1]
        else:
            continue
        refusal = destination_offence(target, cwd, command, f"`git {name}`")
        if refusal is not None:
            return refusal
    return None


def git_path_offence(words, cwd, command):
    """The reason to refuse a git verb writing a denied path, or `None`.

    `git rm`, `git mv` and a restore from another commit, from a literal `-C`. A
    restore from `HEAD` puts the file back, and a worktree's write is in its diff.
    """
    for run in git_runs(words, cwd, command):
        refusal = _git_path_offence(*run, command)
        if refusal is not None:
            return refusal
    return None


def _git_path_offence(words, literals, cwd, command):
    """`git_path_offence` for one git, as `git_runs` gives it."""
    if not words or cwd is None or (
            not elsewhere(cwd) and in_linked_worktree(os.path.abspath(cwd))):
        return None
    verb, words, literals = literals[0], words[1:], literals[1:]
    if verb in ("rm", "mv"):
        options, _, _ = _git_operands(words, literals, ())
        if set(options) & {"--cached", "--dry-run"} or _has_short_letter(options, "n"):
            return None
        return verb_offence(verb, words, cwd, command, f"`git {verb}`")
    if verb == "checkout":
        options, before, after = _git_operands(
            words,
            literals,
            {"-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"})
        if set(options) & {"-b", "-B", "--orphan"}:
            return None
        # A source nothing can read is judged by its paths, which can be read.
        source = (target_literal(before[0]) or "$") if before else None
        # As git disambiguates: with no `--`, a first word naming a path is one.
        first = written_path(before[0], cwd, command) if before and not after else None
        if first is not None and not elsewhere(first) and os.path.lexists(first):
            source = None
        paths = after or before[1:]
    elif verb == "restore":
        options, before, after = _git_operands(
            words,
            literals,
            {"-s", "--source", "--conflict", "--pathspec-from-file", "-U", "--unified"})
        source = _restore_source(options)
        # What follows a short `s` is its value: `-sStaging` is no `--staged`.
        letters = [option.split("s", 1)[0] for option in options]
        staged = "--staged" in options or _has_short_letter(letters, "S")
        worktree = "--worktree" in options or _has_short_letter(letters, "W")
        if staged and not worktree:
            return None
        paths = before + after
    else:
        return None
    if source is None or source in ("HEAD", "@"):
        return None
    for word in paths:
        refusal = destination_offence(word, cwd, command, f"`git {verb}` from `{source}`", True)
        if refusal is not None:
            return refusal
    return None


def directory_after(words, cwd, command):
    """Where the run `words` leaves the shell: `cwd`, or `None` if unreadable."""
    literals = [target_literal(word) for word in words]
    lead = leading_command([word or "" for word in literals])
    if not lead:
        return cwd
    start = literals.index(lead)
    if program_name(lead) in DIRECTORY_WRAPPERS and start + 1 < len(literals):
        start += 1
    verb = program_name(literals[start] or "")
    if verb not in DIRECTORY_CHANGES:
        return cwd
    options = literals[start + 1:]
    if verb == "pushd" and "-n" in options[:options.index("--") if "--" in options else None]:
        return cwd
    operands = [word for word, literal in zip(words[start + 1:], literals[start + 1:])
                if literal is None or not literal.startswith("-") or literal == "-"]
    if verb == "pushd" and any(literal and re.fullmatch(r"[+-]\d+", literal) for literal in options):
        return None
    if verb == "popd" or target_literal(operands[0] if operands else "~") == "-":
        return None
    return written_path(operands[0] if operands else "~", cwd, command)


LOOP_WORDS = frozenset({"do", "for", "select", "until", "while"})


def stances(command, starts):
    """`(run, directories)` for each run, then `(None, directories)` at the end.

    A failed, skipped or subshell `cd` moves nothing, so the directories before
    it stay possible but after `cd X &&`; `None` is one nothing can read.
    """
    walk = list(_stances(command, starts, frozenset()))
    if any(run and LOOP_WORDS.intersection(target_literal(word) for word in run[0]) for run, _ in walk):
        # A loop's next pass starts where its body's last left it, so every run is
        # also judged from every directory the first walk reached; a loop word
        # anywhere in a run counts, since a reserved word may lead it.
        reached = frozenset().union(*(seen for _, seen in walk))
        # More than the cap only has to saturate the second walk, so no more is carried.
        if len(reached) > MAX_STANDINGS:
            reached = frozenset(sorted(reached, key=lambda cwd: (cwd is None, cwd or ""))[:MAX_STANDINGS + 1])
        walk = list(_stances(command, starts, reached))
    yield from walk


def _stances(command, starts, also):
    """`stances` for one walk, each set joined with `also`."""
    here, past_or, past_and = set(starts), set(), set()
    stack, items, saturated = [], raw_runs(command), False

    def settle(after, success, failure):
        nonlocal here, past_or, past_and
        if after == "&&":
            past_or, here = past_or | failure, success
        elif after == "||":
            past_and, here = past_and | success, failure
        else:
            here = success | failure

    for position, item in enumerate(items):
        before = items[position - 1] if position else None
        after = items[position + 1] if position + 1 < len(items) else None
        everywhere = here | past_or | past_and | also
        # Past the cap nothing is grown, since every relative cd could double the
        # set; each run is judged from more than the cap, so a write is refused.
        saturated = saturated or len(everywhere) > MAX_STANDINGS
        if saturated:
            if not isinstance(item, str):
                yield item, frozenset(everywhere)
            continue
        if item == "(":
            stack.append(("(", here, past_or, past_and))
            past_or, past_and = set(), set()
            continue
        if item == ")":
            # A `case` pattern's `)` closes no subshell.
            if stack and stack[-1][0] == "(":
                _, here, past_or, past_and = stack.pop()
                settle(after, here, here)
            continue
        if item == "&&":
            here, past_and = here | past_and, set()
            continue
        if item == "||":
            here, past_or = here | past_or, set()
            continue
        if isinstance(item, str):
            here, past_or, past_and = here | past_or | past_and, set(), set()
            continue
        yield item, frozenset(here | also)
        words = item[0]
        literals = [target_literal(word) or "" for word in words]
        lead = leading_command(literals)
        if lead == "case":
            stack.append(("case",))
        elif lead == "esac" and stack and stack[-1][0] == "case":
            stack.pop()
        # A cd that is a whole pipeline stage, or backgrounded, moves a subshell.
        alone = (before in ("|", "|&") and literals and literals[0] not in COMMAND_PREFIX_WORDS
                 or after in ("|", "|&", "&"))
        if alone or not any(program_name(literal) in DIRECTORY_CHANGES for literal in literals):
            settle(after, here, here)
            continue
        moved = {directory_after(words, cwd, command) for cwd in here}
        if "!" in literals[:literals.index(lead) if lead in literals else None]:
            settle(after, here | moved, here | moved)
        else:
            settle(after, moved, here)
    yield None, frozenset(here | past_or | past_and | also)


def may_write(words, written):
    """Whether a run could write anything this guard judges by its directory.

    Wider than what the checks in `write_offence` read: a redirection, or a
    word anywhere naming git, `find` or a writing verb.
    """
    return bool(written) or any(
        program_name(target_literal(word) or "") in WRITING_VERBS
        or program_name(target_literal(word) or "") in ("git", "find") for word in words)


def write_offence(command, starts):
    """The reason to refuse a write in `command` run from `starts`, or `None`.

    A relative target is judged from every directory `stances` says the
    shell may stand in, and from one nothing can read only an absolute target.
    """
    global JUDGED_STAGES, JUDGED_RUN
    try:
        return _write_offence(command, starts)
    finally:
        JUDGED_STAGES = JUDGED_RUN = None


def _write_offence(command, starts):
    """`write_offence`'s body, which marks each run it judges in `JUDGED_STAGES` and `JUDGED_RUN`."""
    global JUDGED_STAGES, JUDGED_RUN
    # The whole budget is counted before any write is judged: each judgement reads the disk, so a count kept as the
    # judging went spent nearly the budget's whole time only to refuse.
    writes, extra = [], 0
    for number, (run, directories) in enumerate(stances(command, starts)):
        if run is None:
            break
        if not may_write(*run):
            continue
        extra += len(directories) - 1
        if len(directories) > MAX_STANDINGS or extra > MAX_EXTRA_JUDGEMENTS:
            return TOO_MANY_STANDINGS
        writes.append((number, run, directories))
    for number, (words, written), directories in writes:
        JUDGED_STAGES, JUDGED_RUN = run_stages(words, written), number
        for cwd in directories:
            for text in written:
                match = WRITING_REDIRECTION.match(text)
                if match is None:
                    continue
                target = match.group("target").strip()
                if not target or (match.group("operator") == ">&"
                                  and (target == "-" or target.isdigit())):
                    continue
                refusal = destination_offence(target, cwd, command, f"`{match.group('operator')}`")
                if refusal is not None:
                    return refusal
            refusal = (git_path_offence(words, cwd, command)
                       or output_offence(words, cwd, command)
                       or writing_verb_offence(words, cwd, command))
            if refusal is not None:
                return refusal
    return None


def standing_in(command, starts):
    """Every directory the shell may stand in while it runs `command` from `starts`.

    Sorted, so one set reached by two routes is one key in `offence`'s cache.
    """
    reached = set(starts)
    for run, directories in stances(command, starts):
        reached |= directories
        if run is None:
            continue
        # A script behind `env -C DIR` runs from DIR.
        words, past = run[0], 0
        literals = [target_literal(word) for word in words]
        for index, literal in enumerate(literals):
            if index >= past and literal is not None and program_name(literal) == "env":
                moved = [env_directory(words, literals, index, cwd, command) for cwd in directories]
                reached |= {directory for directory, _ in moved}
                past = max((position for _, position in moved), default=past)
    return tuple(sorted(reached, key=lambda cwd: (cwd is None, cwd or "")))


def performed_text(command):
    """What bash performs of `command`: no heredoc body, no comment, no continuation."""
    return verdict_read(
        ("performed", command),
        lambda: separate_lines(
            join_continuations(strip_comments(strip_heredocs(command)))))


# Substitutions and evaluators both recurse, and a crafted nest of either would
# otherwise reach Python's own limit — where the hook dies with a traceback
# rather than a verdict, which is the one direction a guard must not fail in.
MAX_NESTING = 24

# A write or a nested script is judged from each directory its command may stand
# in, and a string reached by several routes once per set of them; each multiplies
# the cost, so past these it is refused rather than timed out.
MAX_STANDINGS = 32
MAX_EXTRA_JUDGEMENTS = 1000
MAX_ROUTES = 8
ROUTES = object()
TOO_MANY_STANDINGS = (
    "this command changes directory more often than the guard will follow "
    "ahead of a write or a script it runs, and each is judged from every "
    "directory; refusing rather than reading part of it.")


def offence(command, depth=0, judged=None, reading=False, starts=None):
    """The reason to refuse `command`, or None to allow it.
    `judged` caches verdicts, not visits, and is what keeps the cost finite; a string reached inside its own evaluation
    is recorded as None first. `reading` says the text is one reading of an expansion, whose writes, a nested script's
    too, name no file bash opens. Why: `docs/harness-boundaries.md`, *Git argv guard hook*.
    """
    if GRAMMAR is None:
        raise RuntimeError(f"path_grammar.py did not load:\n{GRAMMAR_FAILURE}")
    if judged is None:
        global VERDICT_READS
        held, VERDICT_READS = VERDICT_READS, {} if VERDICT_READS is None else VERDICT_READS
        try:
            return offence(command, depth, {}, reading, starts)
        finally:
            VERDICT_READS = held
    if starts is None:
        starts = (EVENT_CWD or os.getcwd(),)
    # A nested script is judged alone, so whether a line around it may stage a directory is part of its verdict.
    key = (command, starts, reading, any(map(around_staged, ENCLOSING)))
    if key in judged:
        return judged[key]
    routes = judged.setdefault(ROUTES, {})
    routes[command, reading] = routes.get((command, reading), 0) + 1
    if routes[command, reading] > MAX_ROUTES:
        judged[key] = (
            "this command reaches one script from more sets of directories "
            "than the guard will judge it from; refusing rather than reading "
            "part of it.")
        return judged[key]
    judged[key] = None

    ENCLOSING.append(command)
    try:
        verdict = _offence(command, depth, judged, reading, starts)
    finally:
        ENCLOSING.pop()
    judged[key] = verdict
    return verdict


def _offence(command, depth, judged, reading, starts):
    """`offence`'s body, called only through its cache."""
    if depth > MAX_NESTING:
        return (
            "this command nests shells or substitutions more deeply than the "
            "guard will follow; refusing rather than reading part of it."
        )

    if undecodable_heredoc(command):
        return (
            "a heredoc names a delimiter this guard cannot decode, so it "
            "cannot tell where the body ends or which lines after it are "
            "commands; refusing rather than reading part of it."
        )

    # A nested script runs where an earlier `cd` left the shell. Which run holds
    # it is not tracked, so it is judged from every directory this command
    # stands in, `starts` among them: refusing is the direction to be wrong in.
    nested = []

    def nested_starts():
        if not nested:
            nested.append(standing_in(performed_text(command), starts))
        return nested[0]

    def too_many_standings():
        return TOO_MANY_STANDINGS if len(nested_starts()) > MAX_STANDINGS else None


    # An expansion has more than one reading and the command is safe only if safe
    # under all: empty, whitespace, its own default, a one-element brace range.
    # Each is what bash does in the shell these commands run in, so none is the
    # run-time residual; the dangerous text is in the source.
    for description, rewrite in (
        ("a command substitution taken as empty", without_substitutions),
        ("an expansion taken as whitespace", splitting_expansions),
        ("an expansion taken as its default", defaulted_expansions),
        ("a brace expansion taken as one word", brace_expanded),
    ):
        variant = outside_verbatim(command, rewrite)
        if variant != command:
            refusal = offence(variant, depth + 1, judged, reading=True, starts=starts)
            if refusal is not None:
                return f"with {description}: {refusal}"

    if substitution_fed_shells(command):
        return (
            "a shell is handed its script by a process substitution, so what "
            "it runs is that command's output rather than anything written "
            "here; refusing rather than judging the source instead of the "
            "result."
        )

    for script in stdin_scripts(command):
        # A substitution inside a script a shell will run can supply the
        # command itself — `bash <<<"$(printf git) push origin +HEAD:main"` —
        # and the text that decides is not in the source, so this refuses on
        # `unmodelled_printer`'s argument.
        if substitutions(script):
            return (
                "a script handed to a shell on stdin builds part of itself "
                "with a command substitution, so what that shell runs cannot "
                "be read; refusing rather than judging the source instead of "
                "the result." + STDIN_DATA_ROUTE
            )
        refusal = too_many_standings() or offence(script, depth + 1, judged, reading, nested_starts())
        if refusal is not None:
            return f"in a script handed to a shell on stdin: {refusal}" + STDIN_DATA_ROUTE

    for text, quotes in expandable_regions(command):
        # The continuation join happens before anything looks for a
        # substitution: bash removes `\<newline>` inside double quotes too, so
        # `git log "$\<newline>(git push origin +HEAD:main)"` has a live `$(`.
        # A heredoc body arrives with `quotes` false and is not a command line.
        text = join_continuations(text, quotes=quotes)
        for inner in substitutions(text, quotes=quotes, sums=False):
            refusal = too_many_standings() or offence(inner, depth + 1, judged, reading, nested_starts())
            if refusal is not None:
                return f"inside a command substitution: {refusal}"

    # Stripped once for both paths: a heredoc body and a comment are data on every
    # path. Redirections go outermost and continuations after comments, for the
    # reasons in `docs/harness-boundaries.md`, *Git argv guard hook*.
    performed = performed_text(command)
    resolved = strip_redirections(performed)

    # The check and the code that acts on it read the same string: on the raw
    # command, a heredoc body or comment mentioning `$'\n'` would be refused,
    # and `git $\<newline>'\x70ush' origin +HEAD:main`, whose sigil and quote a
    # continuation separates, would show nothing to refuse while
    # `strip_dollar_quotes`, after the join, finds the quote.
    unreadable = unreadable_dollar_quote(resolved)
    if unreadable is not None:
        return unreadable

    # `strip_dollar_quotes` turns `$'…'` and `$"…"` into the ordinary quoting
    # `shlex` resolves, on the string just checked.
    stripped = strip_dollar_quotes(resolved)
    try:
        lexer = shlex.shlex(marked(stripped), posix=True, punctuation_chars=True)
        # Comments are already gone, and `shlex` would take a second, wider view
        # of them: its `commenters` fires mid-word, where bash's fires only at
        # the start of one (`strip_comments`).
        lexer.commenters = ""
        lexer.whitespace_split = True
        syntax = list(lexer)
        tokens = [unmarked(token) for token in syntax]
    except ValueError:
        # Unparseable is refused below, whatever it is; the checks before that
        # only give the refusal a sharper reason.
        # Bash removes quotes and backslashes too, so `pu''sh` is still push here.
        flat = re.sub(r"[\\'\"]", "", stripped)
        for needle in FORBIDDEN_FLAGS + FORBIDDEN_SUBSTRINGS:
            if needle in flat:
                return (
                    f"`{needle}` appears in a command this guard could not "
                    "tokenise; refusing on the string with its quotes removed, "
                    "a cruder check than the parsed one."
                )
        # An unterminated heredoc leaves its body in the string, so a quote in
        # the body is what failed the parse, and the checks below would read the
        # body as commands; refused outright, as an undecodable delimiter is.
        unclosed = []
        heredoc_spans(command, unclosed)
        if unclosed:
            return (
                "a heredoc here has no closing delimiter and the command "
                "cannot be tokenised, so what bash runs cannot be read; "
                "refusing rather than judging its body as commands."
            )
        # Everything left is refused: a line is easy to make untokenisable on
        # purpose, bash runs the lines before the one that breaks, and a glob,
        # an expansion or another case can name git without its letters.
        return (
            "this command could not be tokenised, so what it runs cannot be "
            "read; refusing rather than admitting a command nothing checked. "
            "Balance its quotes, or move a body into a quoted heredoc."
        )

    feeders = runs_feeding_a_shell(syntax)
    if unmodelled_printer(feeders):
        return (
            "a printer whose output this guard cannot reproduce writes into a "
            "shell, so what that shell runs cannot be read; refusing rather "
            "than judging the arguments instead of the bytes."
        )

    for script in evaluated_scripts(tokens, feeders):
        refusal = too_many_standings() or offence(script, depth + 1, judged, reading, nested_starts())
        if refusal is not None:
            return f"inside a shell evaluator: {refusal}"

    if xargs_supplies_push(tokens):
        return (
            "`xargs` supplies this `git push` with arguments read from stdin, "
            "so its destination is not in the command and cannot be judged. "
            "Name the remote and the refspec."
        )

    for segment in git_segments(tokens):
        refusal = (push_offence(segment) or trap_offence(segment)
                   or fetch_offence(segment) or pull_offence(segment)
                   or refspec_offence(segment) or config_offence(segment))
        if refusal is not None:
            return refusal

        key = running_config_option(global_options(segment))
        if key is not None and FETCH_REFSPEC_KEY.match(key):
            return (
                f"`git -c {key}` sets a fetch refspec for this invocation, "
                "which moves the refs no refspec operand names past the check "
                "a fetch's own operands get; keys in the inert set stay "
                "admitted."
            )
        if key is not None:
            return (
                f"`git -c {key}` sets, for this invocation, a key outside the "
                "set this guard knows to run no program and load no config; "
                "`user.*`, `color.*`, `core.autocrlf`, `core.longpaths` and the "
                "like stay admitted."
            )

        subcommand = subcommand_of(segment)
        if subcommand in REFUSED_SUBCOMMANDS:
            return (
                f"`git {subcommand}` {REFUSED_SUBCOMMANDS[subcommand]}, and "
                "nothing here runs it, so it is refused whole."
            )
        operand = EXECUTING_FORMS.get(subcommand)
        if operand is not None and operand in after_global_options(segment)[1:]:
            return (
                f"`git {subcommand} {operand}` runs the command it is given, "
                "which no flag check can see, and nothing here runs it."
            )
        if subcommand == "subtree" and "push" in after_global_options(segment)[1:]:
            return (
                "`git subtree push` updates a remote ref past every check a "
                "`git push` gets, and nothing here runs it."
            )
        value_flags = VALUE_FLAGS_BY_SUBCOMMAND.get(subcommand, frozenset())
        skip = False
        for element in segment:
            if skip:
                skip = False
                continue
            if element in value_flags:
                skip = True
                continue
            # Git accepts any unambiguous abbreviation (`--upl=<cmd>` runs), so the test
            # runs both ways and an abbreviation of something harmless is refused too;
            # see `docs/harness-boundaries.md`, *Git argv guard hook*.
            name = element.split("=", 1)[0]
            abbreviation = (name.startswith("--") and len(name) > 2
                            and name not in WHOLE_OPTIONS)
            for flag in FORBIDDEN_FLAGS + EXECUTING_LONG_FLAGS.get(subcommand, ()):
                whole = (element.startswith(flag) if flag in FORBIDDEN_FLAGS
                         else name == flag)
                if whole or (abbreviation and flag.startswith(name)):
                    return (
                        f"`git ... {flag}` is refused: it writes or executes "
                        "rather than inspects, and the settings deny it matches "
                        "only the unquoted spelling. This hook compares the "
                        "resolved argv, and any unambiguous abbreviation of it."
                    )
            letter = short_flag(element, subcommand, EXECUTING_SHORT_FLAGS.get(subcommand, ""))
            if letter is not None:
                return (
                    f"`git {subcommand} -{letter}` is the short spelling of a "
                    "flag that runs a command, bundled or not, and the long "
                    "spelling is refused too."
                )
            if subcommand not in REPOSITORY_SUBCOMMANDS:
                continue
            for substring in FORBIDDEN_SUBSTRINGS:
                if substring in element:
                    return (
                        f"`{substring}` is a git transport that runs its "
                        "argument as a command, and no Bash permission rule can "
                        "express it."
                    )
    # A reading of an expansion hides a program; it names no file bash opens.
    if reading:
        return None
    return write_offence(performed, starts)


# A command past `LENGTH_BUDGET` is refused before any scan runs, at once and
# with a reason, for a timeout gives none: the scanners grow faster than linearly
# (`docs/harness-boundaries.md`, *Git argv guard hook*, on cost).
LENGTH_BUDGET = 100_000


def scan_budget(command):
    """The refusal for a command the scanners could not finish in time."""
    if len(command) <= LENGTH_BUDGET:
        return None
    return (
        f"this command's {len(command)} characters are more than this guard "
        "can judge inside its time limit, so it is refused unjudged. Shorten "
        "it or split it into separate commands."
    )


# PowerShell is a language `offence` does not parse, so a command through that
# tool is admitted only as one read-only cmdlet over plain words: no quote,
# escape, variable, call, pipe, separator or wildcard, and no launcher, whose
# arguments (an encoded command, say) can carry git in characters this allows.
# A backslash is a Windows path's separator; PowerShell's escape is the backtick.
POWERSHELL_PLAIN = re.compile(r"[A-Za-z0-9 _./:,=\\-]*")
POWERSHELL_GIT = re.compile(r"(?i)(?<![a-z0-9_])git(?![a-z0-9_])")
POWERSHELL_READS = frozenset((
    "get-childitem",
    "get-content",
    "get-item",
    "get-location",
    "resolve-path",
    "select-string",
    "test-path",
    "write-output",
))


def powershell_git(command):
    """The refusal for a PowerShell command that is not one read-only cmdlet over plain words, or None."""
    words = command.split()
    if (words and words[0].lower() in POWERSHELL_READS and POWERSHELL_PLAIN.fullmatch(command)
            and not POWERSHELL_GIT.search(command)):
        return None
    return (
        "a PowerShell command is admitted only as one read-only cmdlet over "
        "plain words: this guard reads Bash's grammar, not PowerShell's, so a "
        "launcher, quote, escape, variable, call or separator could run git "
        "unseen. Run git, and anything else, through the Bash tool."
    )


# A subagent's own files: its `tasks/<id>.output`, whose id is an `a` and sixteen hex digits where a shell's is not, and
# its transcript under a session's `subagents` directory. A script handed `$T/<id>.output` holds the first alone.
AGENT_FILE = re.compile(
    r"\ba[0-9a-f]{16}\.output\b"
    r"|(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\*|\$\w+|\$\{\w+\})[\"']*[\\/]+subagents\b")
# What waits: a `sleep` run by a shell or a script, a shell's `while` or `until` that reads no lines, a followed `tail`.
# Read as text, since the wait may stand in a script a heredoc writes. A `for` over the files alone is a read. A single
# `|` opens no `sleep` here: nobody pipes into one, and in a reader's pattern it is an alternation.
WAITING = re.compile(
    r"(?:^|(?<!\\)[;&]|(?<![\\\"'])[({]|\|\||\b(?:do|then|else)\b|\b(?:ba|da|k|z)?sh(?:\.exe)?[ \t]+-\w*c[ \t]+[\"'])"
    r"[ \t]*sleep[ \t]"
    r"|\bsleep\([ \t]*[\w.]"
    r"|\b(?:while|until)[ \t]+(?!(?:IFS=\S*[ \t]+)?read\b)[^\n]*?[;\n][ \t]*do\b"
    r"|\btail[ \t](?:[^|;&\n]*[ \t])?(?:-[a-z0-9]*[fF]|--follow)(?![\w-])"
    r"|(?i:\bget-content[ \t][^|;&\n]*-wait\b)",
    re.MULTILINE)


def agent_wait(command):
    """The refusal for a command that waits over a subagent's output file or transcript, or None."""
    if not AGENT_FILE.search(command) or not WAITING.search(command):
        return None
    return (
        "this command waits over a subagent's output file or transcript, which "
        "need not show that the agent has ended, and the agent's own notice "
        "cannot reach the session while the command stands. Take the wait out: "
        "an agent started with run_in_background false answers in the results of "
        "the message that started it, and one already in the background wakes the "
        "session by its notice, so do other work or end the turn. A plain read of "
        "the file is admitted (docs/harness/token-rules.md, Waits).")


GIT_WORD = re.compile(r"(?i)(?<![\w.])git(?:\.(?:exe|cmd|bat|com))?(?![\w.])")


def lost_worktree(cwd):
    """Whether `cwd` is under `.claude/worktrees/` with git no longer there.

    Git resolves up to the main checkout, whose `.git` is a directory; a live
    linked worktree has a `.git` file, so the walk stops there.
    """
    if not cwd:
        return False
    path = os.path.abspath(cwd)
    root = checkout_of(path)
    if root is None or not os.path.isdir(os.path.join(root, ".git")):
        return False
    return WORKTREE_BELOW.match(os.path.relpath(path, root) + os.sep) is not None


def main_checkout_reason(command):
    """The refusal for git run from a lost worktree, or `None`."""
    if not GIT_WORD.search(command) or not lost_worktree(EVENT_CWD):
        return None
    return (
        "this session's directory is under .claude/worktrees/ but git no longer "
        "registers a worktree there: its git-dir equals its common-dir, so git "
        "would act on the main checkout and a commit would land on main. Leave "
        "the directory with a command that runs no git (cd to the main checkout "
        "or to a live worktree, by a path in which `git` is not a word), then "
        "rerun this one.")


def refuse(reason):
    """Print the deny JSON for `reason`; the exit status stays 0 either way."""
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
    # The bytes, decoded as UTF-8: Python reads a Windows pipe in the ANSI code
    # page, which raises on bytes UTF-8 uses, and that raise reached the
    # fail-open below. An event that is not UTF-8 holds a command nothing read.
    try:
        text = sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError:
        return refuse(
            "this hook event is not UTF-8, so the command in it cannot be "
            "read; refusing rather than admitting what nothing judged.")
    try:
        event = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        # A hook that cannot read its own input has established nothing. Say so
        # and allow: refusing every Bash call on a malformed event would take
        # the session down for a defect in this file.
        print("guard-git-argv: unreadable hook event; not judging", file=sys.stderr)
        return 0
    if not isinstance(event, dict):
        print("guard-git-argv: hook event is not an object; not judging", file=sys.stderr)
        return 0

    tool = event.get("tool_name")
    if tool not in ("Bash", "PowerShell"):
        return 0

    global EVENT_CWD
    cwd = event.get("cwd")
    EVENT_CWD = cwd if isinstance(cwd, str) and cwd else None

    tool_input = event.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return 0

    try:
        if GRAMMAR is None:
            raise RuntimeError(f"path_grammar.py did not load:\n{GRAMMAR_FAILURE}")
        reason = main_checkout_reason(command) or (
            powershell_git(command) if tool == "PowerShell"
            else scan_budget(command) or offence(command)) or agent_wait(command)
    except Exception:  # noqa: BLE001 - the direction is the point
        # A crash is empty stdout, which `PreToolUse` reads as non-blocking, so it
        # refuses this command; an unreadable event above says nothing about any
        # command and is not refused (`docs/harness-boundaries.md`, *Output deny
        # and shell-expansion residuals*).
        traceback.print_exc(file=sys.stderr)
        reason = (
            "this command crashed the guard that judges it, so nothing about "
            "it has been established; refusing rather than admitting what "
            "could not be read. The traceback is on stderr."
        )
    if reason is None:
        return 0

    return refuse(reason)


if __name__ == "__main__":
    sys.exit(main())
