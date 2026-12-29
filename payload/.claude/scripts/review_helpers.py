"""The review loop's helper suites' harness; `docs/harness-boundaries.md` argues Claude Code's grants and refusals.

Negatives pair with positive controls; pattern cases run the scripts' own `grep -E` or `jq`, as `re` would be a second
specification, and call-site cases may use `re`. To run it, see the testing document `docs/harness-local.md` names.
"""

import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
NEWLINE = chr(10)  # spelled this way so patch scripts cannot mangle it
SETTINGS = SCRIPTS.parent / "settings.json"
COMMANDS = SCRIPTS.parent / "commands"
HOOKS = SCRIPTS.parent / "hooks"
BASH = shutil.which("bash")
GREP = shutil.which("grep")
GIT = shutil.which("git")
JQ = shutil.which("jq")

# The module a target keeps beside these suites, listed under `local`, to name its own commands to the payload's cases.
LOCAL_COMMANDS = "local_commands"


# How a stub `gh` opens. A process is what costs on Windows, where one stub call that ran `env` and one `cat` took twice
# an empty one, so bash is named by its path and `cat` is bash's own `read`: whole, but for text holding a NUL.
GH_STUB = r"""#!/bin/bash
cat() {
  local file text
  [ "${1-}" != -- ] || shift
  [ "$#" -gt 0 ] || { IFS= read -r -d '' text || :; printf '%s' "$text"; return; }
  for file; do
    [ -r "$file" ] || { command cat -- "$file"; return; }
    IFS= read -r -d '' text < "$file" || :
    printf '%s' "$text"
  done
}
"""


def hook_command(script, *arguments):
    """What settings.json holds to run `.claude/hooks/<script>`: a source into the shell Claude Code starts, so no
    second shell does. A `.` that finds no file ends `dash` with the 2 that blocks, which a guard keeps and every other
    hook looks for its file to avoid."""
    path = f'"${{CLAUDE_PROJECT_DIR}}/.claude/hooks/{script}"'
    looks = [] if script == "run-guard.sh" else [f"test -f {path}"]
    return " && ".join([*looks, *([" ".join(("set --", *arguments))] if arguments else []), f". {path}"])


def hook_arguments(command, script):
    """The arguments `command` hands `.claude/hooks/<script>`, or None where it is not `hook_command`'s line for it."""
    given = re.search(r"(?:^|&& )set -- ([^&]+) && ", command)
    arguments = given.group(1).split() if given else []
    return arguments if command == hook_command(script, *arguments) else None


def assert_launched_on_the_floor(case, command, guard):
    """`command` runs `guard` through `run-guard.sh`, alone or among the guards of one event, and the launcher and
    `run-guard.py` keep the 3.12 floor."""
    case.assertIn(guard, hook_arguments(command, "run-guard.sh") or (), command)
    launcher = code_lines((HOOKS / "run-guard.sh").read_text(encoding="utf-8"))
    prover = code_lines((HOOKS / "run-guard.py").read_text(encoding="utf-8"))
    case.assertTrue(any("sys.version_info < (3, 12)" in line for line in launcher), "no floor in the launcher's code")
    case.assertIn("FLOOR = (3, 12)", prover)


def assert_starts_no_program_the_shell_replaces(case, wrapper):
    """An index wrapper cuts its own directory and holds its output through `held-output.sh`, which reaches `mktemp`
    only off Git Bash or past a failure: Git Bash starts two processes for each program, on every call."""
    code = code_lines(wrapper.read_text(encoding="utf-8"))
    for program in ("dirname", "cat", "basename", "mktemp"):
        with case.subTest(program=program):
            case.assertEqual([], [line for line in code if re.search(rf"(?<![\w-]){program}(?![\w-])", line)])
    for needed in ('. "$here/held-output.sh"', "hold_output " + wrapper.stem, "  show_held"):
        with case.subTest(needed=needed):
            case.assertIn(needed, code)
    helper = code_lines((HOOKS / "held-output.sh").read_text(encoding="utf-8"))
    case.assertEqual(2, sum("$(mktemp)" in line for line in helper), helper)
    # Git Bash alone: Cygwin's `/tmp` is one directory for every user, and only `MSYSTEM` tells it from a Git Bash built
    # for Cygwin.
    case.assertEqual(1, sum(line.strip() == "msys)" for line in helper))
    told = [line for line in helper if "MSYSTEM" not in line]
    case.assertEqual([], [line for line in told if "cygwin" in line or "TMPDIR" in line])


class Declared(NamedTuple):
    chained: tuple  # its commands its Ship checks run before /ship pushes
    ceilings: dict  # its split commands' runbook ceilings, in bytes


def local_commands(name=LOCAL_COMMANDS):
    """The target's declaration module, or None where it keeps none; a module whose own import fails is raised."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name:
            raise
        return None


def declared(module):
    """What `module` declares, refusing a shape that would read as something other than what it says."""
    chained = getattr(module, "CHAINED_BEFORE_A_PUSH", ())
    ceilings = getattr(module, "CEILINGS", {})
    if not isinstance(chained, (tuple, list)) or not all(
            isinstance(name, str) and name.endswith(".md") for name in chained):
        raise TypeError(f"CHAINED_BEFORE_A_PUSH must be a tuple of command file names, not {chained!r}")
    if not isinstance(ceilings, dict) or not all(
            isinstance(name, str) and name.endswith(".md") and type(size) is int and size > 0
            for name, size in ceilings.items()):
        raise TypeError(f"CEILINGS must map command file names to positive byte counts, not {ceilings!r}")
    return Declared(tuple(chained), dict(ceilings))


LOCAL = declared(local_commands())


def setUpModule():
    # Not a skip: a skip on a missing tool reports a pass, the fail-open ADR-010
    # refuses. Absent any of these, this suite has established nothing and says
    # so.
    missing = [
        name for name, path in
        (("bash", BASH), ("grep", GREP), ("git", GIT), ("jq", JQ))
        if path is None
    ]
    if missing:
        raise RuntimeError(
            f"{', '.join(missing)} required and not on PATH: these tests exercise "
            "the same tools the scripts do, and asserting through Python "
            "equivalents instead would be testing a second specification"
        )


def limited(stub):
    """The stub `gh` at `stub`, its listing of pull requests refused by GitHub's hourly limit."""
    text = stub.read_text(encoding="utf-8").replace(
        "\n",
        """
[ "$1 $2" != "pr list" ] || { echo "gh: API rate limit exceeded for user ID 1. (HTTP 403)" >&2; exit 1; }
""",
        1)
    stub.write_text(text, encoding="utf-8", newline="\n")


def run_bash(script, subject="", **env_extra):
    """Run a bash fragment with the subject on stdin and everything else in env.

    Nothing is an argument: under MSYS an argv element is re-parsed, so a
    pattern containing `"` silently matches nothing; env and stdin are not.
    """
    env = dict(os.environ)
    env.update(env_extra)
    return subprocess.run(
        [BASH, "-c", script],
        input=subject,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def temp_root(case):
    """A directory bash and Python both open, gone after `case` whatever its fixture's build did.

    Python makes it: `mktemp -d` in a build gives an MSYS path Python on Windows cannot open, and a build that fails
    before it prints that path removes nothing. Its cleanup clears the read-only bit git sets on an object.
    """
    holder = tempfile.TemporaryDirectory()
    case.addCleanup(holder.cleanup)
    return Path(holder.name).as_posix()


ISSUE_HELPERS = (
    "gh-issue-harness.sh",
    "gh-issue-create.sh",
    "gh-issue-batch.sh",
    "gh-issue-hand.sh",
    "gh-label-ensure.sh",
    "gh-read-bound.sh",
    "pick-python.sh",
    "private-names.sh",
    "private_names.py")


def issue_helpers(case):
    """The issue helpers copied into a scratch checkout's `.claude/scripts`, whose path this returns.

    `private_names.py` reads the checkout it sits in and the owner's list beside that, so a helper run from this
    checkout would pass or fail by the machine. The checkout has a directory of its own, which holds no list.
    """
    scripts = Path(temp_root(case)) / "checkout" / ".claude" / "scripts"
    scripts.mkdir(parents=True)
    for name in ISSUE_HELPERS:
        shutil.copy2(SCRIPTS / name, scripts / name)
    return scripts


# Each module's fixture repositories, built once and copied per test: on Windows a `git init`, `add` and `commit`
# cost about 210 ms where copying their result costs 19. Cleared by a module cleanup, which the shard runner runs
# between two classes, so a template never outlives the class that last read it there.
_templates = {}

# Appended to every config a template holds, so that no copy starts a file-system monitor or an automatic collection.
QUIET_GIT = "[core]\n\tfsmonitor = false\n[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n"


def no_maintenance(base):
    """The three variables that make a git started with `base` in its environment run no `maintenance --auto`.

    Its detached run holds `objects/maintenance.lock` past a commit, and a config added after the build is too late.
    A count `base` holds is extended; a push into a local bare remote is not covered, and `copy_template` skips it.
    """
    count = int(base.get("GIT_CONFIG_COUNT") or 0)
    return {
        "GIT_CONFIG_COUNT": str(count + 1),
        f"GIT_CONFIG_KEY_{count}": "maintenance.auto",
        f"GIT_CONFIG_VALUE_{count}": "false"}



def unsigned(base):
    """The variables that make a git started with `base` in its environment sign no commit and no tag.

    A caller whose global config signs through a program the host lacks fails every commit a case makes. A count
    `base` holds is extended, as `no_maintenance` extends it.
    """
    count = int(base.get("GIT_CONFIG_COUNT") or 0)
    return {
        "GIT_CONFIG_COUNT": str(count + 2),
        f"GIT_CONFIG_KEY_{count}": "commit.gpgsign",
        f"GIT_CONFIG_VALUE_{count}": "false",
        f"GIT_CONFIG_KEY_{count + 1}": "tag.gpgsign",
        f"GIT_CONFIG_VALUE_{count + 1}": "false"}


def sign_nothing(case):
    """For the rest of `case`, every git it starts signs nothing, whatever the caller's config says."""
    case.enterContext(mock.patch.dict(os.environ, unsigned(os.environ)))

def repository_configs(root):
    """Every repository config under `root`: a checkout's `.git/config` and a bare repository's own."""
    return [config for config in Path(root).rglob("config")
            if config.is_file() and (config.parent.name == ".git" or (config.parent / "HEAD").is_file())]


def fixture_template(build, root_var="R", key=None, **env):
    """The directory `build` made once a module: a bash script run with `root_var` naming it and `env` beside, or a
    function handed it as a `Path`, with a `key` saying what it builds. `copy_template` re-points the paths its configs
    spell, so a build spells them with forward slashes; a build that fails raises, never handing over half a fixture.
    """
    if callable(build) and key is None:
        raise TypeError("a function's template takes a key, since the function alone does not say what it builds")
    key = ("function", key) if callable(build) else (build, root_var, tuple(sorted(env.items())))
    if key not in _templates:
        holder = tempfile.TemporaryDirectory(prefix="fixture-")
        unittest.addModuleCleanup(holder.cleanup)
        unittest.addModuleCleanup(_templates.clear)
        root = Path(holder.name).as_posix()
        if callable(build):
            saved = dict(os.environ)
            os.environ.update(no_maintenance(saved))
            try:
                build(Path(root))
            finally:
                os.environ.clear()
                os.environ.update(saved)
        else:
            built = run_bash("set -eu\n" + build, **{root_var: root, **env, **no_maintenance({**os.environ, **env})})
            if built.returncode != 0:
                raise RuntimeError(f"the fixture template did not build: {built.stderr}")
        for config in repository_configs(root):
            with config.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(QUIET_GIT)
        _templates[key] = root
    return _templates[key]


def _git_locks(template):
    """An `ignore` for `copytree` of `template`: the `*.lock` files a background git may still hold or remove
    mid-copy, inside a `.git` directory or a bare repository's `objects` below the template's root. A fixture's own
    `yarn.lock` is content and is copied."""
    def ignore(directory, names):
        here = Path(directory)
        below = here.relative_to(template).parts
        in_git = ".git" in below or any(
            part == "objects" and (here.parents[len(below) - 1 - n] / "HEAD").is_file()
            for n, part in enumerate(below))
        return [name for name in names if name.endswith(".lock")] if in_git else []
    return ignore


def copy_template(case, template, root=None):
    """A fresh copy of `template` at `root`, a `temp_root` of `case`'s by default, every git config re-pointed at it.

    A config is the one place git keeps an absolute path to another repository of the fixture, a remote's URL;
    a template holding a linked worktree, whose `.git` file and `gitdir` spell absolute paths too, is not one.
    """
    root = temp_root(case) if root is None else Path(root).as_posix()
    shutil.copytree(template, root, symlinks=True, dirs_exist_ok=True, ignore=_git_locks(template))
    for config in repository_configs(root):
        text = config.read_text(encoding="utf-8")
        if template in text:
            config.write_text(text.replace(template, root), encoding="utf-8", newline="\n")
    return root


def python_as_py(env, directory):
    """`env` with a `py` first on PATH that runs this interpreter and drops the launcher's version argument.

    pick-python.sh probes `py -3.14` first wherever a `py` is on PATH, so the shim makes that this interpreter,
    whatever else the runner has.
    """
    shim = Path(directory) / "py"
    shim.write_text('#!/usr/bin/env bash\nexec "' + Path(sys.executable).as_posix() + '" "${@:2}"\n', encoding="utf-8")
    shim.chmod(0o755)
    return dict(env, PATH=str(directory) + os.pathsep + env["PATH"])


# A stand-in interpreter for pick-python.sh's candidates. A probe, a `-c` naming `sys.version_info`, and a hook's run,
# one naming `runpy`, are run by this interpreter as written, with the stand-in's version put for `sys.version_info`,
# its modules taken as importable and the hook a stub, so each is judged by what it says rather than by its text. The
# stub, and any other call, is logged and prints `RAN <name>`; another call then leaves 0. A stand-in with no version
# fails every call, as a launcher with no such runtime or Windows' Store alias does.
_STAND_IN = '''import json, re, sys, types
conf = json.loads(%r)
args = sys.argv[1:]
selector = args[0] if conf["name"] == "py" and args else ""
if selector not in conf["versions"]:
    sys.exit(103)
lead, args = ([selector], args[1:]) if selector else ([], args)
version = tuple(conf["versions"][selector])


def ran(*_, **__):
    with open(conf["log"], "a", encoding="utf-8") as log:
        log.write(" ".join([conf["name"]] + lead + args) + "\\n")
    print("RAN " + " ".join([conf["name"]] + lead))


if "-c" in args and "runpy" in args[args.index("-c") + 1]:
    at = args.index("-c")
    code = args[at + 1].replace("sys.version_info", repr(version))
    sys.modules["runpy"] = types.SimpleNamespace(run_path=ran)
    sys.argv = ["-c"] + args[at + 2:]
    exec(compile(code, "<run>", "exec"), {"__name__": "__main__"})
if "-c" in args and "sys.version_info" in args[args.index("-c") + 1]:
    code = args[args.index("-c") + 1].replace("sys.version_info", repr(version))
    held = re.search(r"import sys, (\\w+)", code)
    if held:
        if held.group(1) not in conf["modules"]:
            sys.exit(1)
        code = code.replace(held.group(0), "import sys")
    exec(compile(code, "<probe>", "exec"))
    sys.exit(0)
ran()
'''


def interpreter_stand_in(name, versions, log, modules=()):
    """The Python source of one stand-in, for a caller that wraps it itself, as test_cbx.py does for PowerShell."""
    conf = {"name": name, "versions": versions, "modules": list(modules), "log": str(log)}
    return _STAND_IN % json.dumps(conf)


def path_off_the_home():
    """This process's PATH less every directory below the home, which the home guards refuse whole or in part.

    For a case whose admissions are about another rule, so a host whose PATH holds, say, npm's global bin below the
    home does not turn a sibling it admits into a refusal."""
    home = os.path.normcase(os.path.realpath(os.path.expanduser("~"))).rstrip(os.sep) + os.sep
    return os.pathsep.join(entry for entry in os.environ.get("PATH", "").split(os.pathsep)
                           if entry and not os.path.normcase(os.path.realpath(entry)).startswith(home))


def bash_path(directory):
    """`directory` in bash's own form, for a PATH entry set inside bash: a Windows drive's colon splits one."""
    resolved = Path(directory).resolve()
    if resolved.drive:
        return "/" + resolved.drive[0].lower() + resolved.as_posix()[2:]
    return resolved.as_posix()


def interpreter_stand_ins(directory, py=None, python3=None, python=None, modules=()):
    """Stand-ins for pick-python.sh's candidates in `directory`, which the caller puts first on PATH; returns the log
    each non-probe call is written to. `py` maps a launcher selector, `-3.14` or `-3`, to the version it reaches,
    and any selector it lacks fails as the launcher does with no such runtime; `python3` and `python` are versions.
    A name left None gets a stand-in that fails every call, so a real interpreter later on PATH is never reached."""
    directory = Path(directory)
    log = directory / "interpreters.log"
    for name, versions in (
        ("py", py),
        ("python3", {"": python3} if python3 else None),
        ("python", {"": python} if python else None)
    ):
        body = directory / f"{name}-stand-in.py"
        body.write_text(interpreter_stand_in(name, versions or {}, log, modules), encoding="utf-8")
        program = directory / name
        program.write_text(
            f"#!/bin/sh\nexec '{Path(sys.executable).as_posix()}' '{body.as_posix()}' \"$@\"\n",
            encoding="utf-8")
        program.chmod(0o755)
    return log


def code_lines(text):
    """The executable lines of a shell script — comments and blanks dropped.

    An assertion that a line exists, made against the whole file, passes on a
    comment that mentions it, so deleting the executable line would not fail it.
    """
    return [
        line for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


# What can introduce a command, beyond the `VAR=value` run: a shell keyword or
# a negation. Stripped in a loop, because they stack, as in
# `if ! GIT_DIR=x git push …`. An assignment's value may be quoted and hold a
# space, as in `FOO="a b" git push`.
COMMAND_LEAD = re.compile(
    r"""^(?:\w+=(?:"[^"]*"|'[^']*'|[^\s"'])*|then|else|elif|do|done|if|while|until|!|exec|time|eval|env|nohup"""
    r"|builtin)\s+")

# A wrapper that takes a command as its argument, with the options and the
# one numeric argument they may carry (`timeout -k 5 60`, `xargs -n 1`).
COMMAND_WRAPPER = re.compile(
    r"^(?:timeout(?:\s+-\S+\s+\d\S*|\s+-\S+)*\s+\d\S*"
    r"|(?:xargs|sudo|nice|stdbuf|setsid|command)(?:\s+-\S+(?:\s+\d\S*)?)*)\s+")

# A command can begin after any of these. `{` and `}` are not in the class,
# because they also spell `"${branch}"` and splitting there cuts a command off
# before its flags. A brace group's braces are space-delimited, so those are
# matched on their own.
COMMAND_SEPARATOR = re.compile(r"[\n;&|()`]+|(?<=\s)\{(?=\s)|(?<=\s)\}")

# git's own options sit between `git` and the subcommand, so `git -C . push`
# would not read as a push at all. Dropped, so the subcommand comes first.
GIT_GLOBAL_OPTIONS = re.compile(
    r"^git(?:\s+(?:-[Cc]\s+(?:\"[^\"]*\"|'[^']*'|\S+)"
    r"|--(?:git-dir|work-tree|namespace|exec-path)(?:=|\s+)\S+"
    r"|-{1,2}[A-Za-z][\w-]*))+\s+")


def git_commands(source):
    """The `git …` commands of a shell script that the leads and wrappers above introduce.

    The text is cut where a command can begin, whitespace is one space, and the
    assignments, keywords and wrappers in front of a command are stripped.
    """
    commands = []
    for piece in COMMAND_SEPARATOR.split(source.replace(chr(92) + chr(10), " ")):
        piece = re.sub(r"\s+", " ", piece).strip()
        while COMMAND_LEAD.match(piece) or COMMAND_WRAPPER.match(piece):
            piece = (COMMAND_LEAD if COMMAND_LEAD.match(piece) else COMMAND_WRAPPER).sub("", piece, count=1)
        piece = GIT_GLOBAL_OPTIONS.sub("git ", piece)
        if piece.startswith("git "):
            commands.append(piece)
    return commands
