"""Every program the repository's scripts start is one `setup/manifest.json` names: .github/setup-gate/README.md.

It reads the shell scripts, the workflows' bash `run:` steps, each `package.json`'s scripts and the Python scripts'
subprocess calls, and exits 1 naming each program no tool covers by its key, its check's program or its `provides`;
a word misread as a program goes under the manifest's `not_programs`, with the reason."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import setup_docs

# Bash's builtins and reserved words: they run no program.
SHELL_WORDS = frozenset("""
    ! [[ ]] { } case do done elif else esac fi for function if in select then time until while
    . : [ alias bg bind break builtin caller cd command compgen complete compopt continue declare dirs disown echo
    enable eval exec exit export false fc fg getopts hash help history jobs kill let local logout mapfile popd
    printf pushd pwd read readarray readonly return set shift shopt source suspend test times trap true type
    typeset ulimit umask unalias unset wait
""".split())
# Words after which the next word is still a command: reserved words and builtins, and programs that start the
# one they name, which are programs themselves.
PREFIXES = frozenset({
    "!",
    "if",
    "then",
    "else",
    "elif",
    "do",
    "while",
    "until",
    "time",
    "exec",
    "command",
    "builtin",
    "{"})
# Each program that starts the one it names, with its options that take the next word as their value, GNU's and BSD's.
RUNNERS = {
    "nohup": frozenset(),
    "sudo": frozenset("""
        -C -D -g -h -p -R -r -T -t -U -u --chdir --chroot --close-from --command-timeout --group --host --other-user
        --prompt --role --type --user""".split()),
    "xargs": frozenset("""
        -a -d -E -I -J -L -n -P -R -S -s --arg-file --delimiter --max-args --max-chars --max-procs
        --process-slot-var""".split()),
    "env": frozenset("-a -C -P -S -u --argv0 --chdir --split-string --unset".split()),
    "timeout": frozenset("-k -s --kill-after --signal".split())}
# What a program's name looks like; a path, a variable or a quoted word is no name the manifest could hold.
NAME = re.compile(r"[a-z][a-z0-9_.+-]*")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\[[^]]*\])?\+?=")
FUNCTION = re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\s*\)", re.MULTILINE)
KEYWORD_FUNCTION = re.compile(r"^\s*function\s+([A-Za-z_][\w-]*)", re.MULTILINE)
# A subprocess call whose argument list opens on a literal program name.
PYTHON_CALL = re.compile(r"(?:subprocess\.(?:run|Popen|call|check_call|check_output)|shutil\.which)\(\s*\[?\s*"
                         r"[rbf]?[\"']([^\"'\s/\\]+)[\"']")
RUN = re.compile(r"^(\s*)(?:-\s+)?run:\s*(.*)$")
SHELL_KEY = re.compile(r"^\s*(?:-\s+)?shell:\s*['\"]?([\w-]+)")
STEP = re.compile(r"^(\s*)-\s")
HARNESS_MANIFEST = ".harness/manifest.json"
# Directories whose files are not the repository's own scripts.
SKIPPED = frozenset({".git", "node_modules", "artifacts", "__pycache__", ".venv", "venv", "bin", "obj", "dist"})


def _skip_balanced(text: str, i: int, opening: str, closing: str) -> int:
    """The index just past the `closing` that balances the `opening` before `i`."""
    depth = 1
    while i < len(text) and depth:
        if text[i] == "\\":
            i += 2
            continue
        depth += {opening: 1, closing: -1}.get(text[i], 0)
        i += 1
    return i


def _substitutions(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The command substitutions among `items`, whole, without the words around them."""
    out, depth = [], 0
    for item in items:
        depth += item == ("s", "$(")
        if depth:
            out.append(item)
        depth -= item == ("s", "$)")
    return out


def tokens(text: str) -> list[tuple[str, str]]:
    """The script as words (`w`), separators (`s`) and redirections (`r`): what is quoted is a word that names no
    program; a command or process substitution, quoted or not, is its own commands between `$(` and `$)`, ahead of
    the word it stands in; heredoc bodies, comments and arithmetic are dropped."""
    return _scan(text, 0)[0]


def _scan(text: str, i: int, nested: bool = False, commands: bool = True) -> tuple[list[tuple[str, str]], int]:
    """The tokens from `i` and the index past them: to the end, or, `nested`, to the `)` that closes what opened just
    before `i`. Without `commands`, as in an array, no word opens a `case`."""
    out: list[tuple[str, str]] = []
    word: list[str] = []
    heredocs: list[str] = []
    # What is open here: a `(`, or a `case`, whose patterns end in a `)` that closes nothing.
    opened: list[str] = []

    def end_word() -> None:
        if not word:
            return
        value = "".join(word)
        if commands and (not out or out[-1][0] == "s" or out[-1][1] in PREFIXES):
            if value == "case":
                opened.append("case")
            elif value == "esac" and opened[-1:] == ["case"]:
                opened.pop()
        out.append(("w", value))
        word.clear()

    def substitution(start: int) -> int:
        inner, end = _scan(text, start, nested=True)
        out.extend([("s", "$("), *inner, ("s", "$)")])
        return end

    def backticks(start: int) -> int:
        end = text.find("`", start)
        end = len(text) if end < 0 else end
        out.extend([("s", "$("), *tokens(text[start:end]), ("s", "$)")])
        return end + 1

    while i < len(text):
        c = text[i]
        if c == "\\":
            if text[i + 1:i + 2] == "\n":
                end_word()
            else:
                word.append(text[i + 1:i + 2])
            i += 2
        elif c in " \t\r":
            end_word()
            i += 1
        elif c == "\n":
            end_word()
            out.append(("s", "\n"))
            i += 1
            for tag in heredocs:
                while i < len(text):
                    end = text.find("\n", i)
                    line = text[i:] if end < 0 else text[i:end]
                    i = len(text) if end < 0 else end + 1
                    if line.strip() == tag:
                        break
            heredocs.clear()
        elif c == "#" and not word:
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif c == "'":
            end = text.find("'", i + 1)
            word.append("'")
            i = len(text) if end < 0 else end + 1
        elif c == '"':
            word.append('"')
            i += 1
            while i < len(text) and text[i] != '"':
                if text[i] == "\\":
                    i += 2
                elif text.startswith("$((", i):
                    i = _skip_balanced(text, i + 3, "(", ")")
                elif text.startswith("$(", i):
                    i = substitution(i + 2)
                elif text[i] == "`":
                    i = backticks(i + 1)
                elif text.startswith("${", i):
                    i = _skip_balanced(text, i + 2, "{", "}")
                else:
                    i += 1
            i += 1
        elif text.startswith("$((", i):
            word.append("$")
            i = _skip_balanced(text, i + 3, "(", ")")
            i = i + 1 if text[i:i + 1] == ")" else i
        elif text.startswith("$(", i):
            i = substitution(i + 2)
            word.append("$")
        elif text.startswith("${", i):
            word.append("$")
            i = _skip_balanced(text, i + 2, "{", "}")
        elif c == "`":
            i = backticks(i + 1)
            word.append("$")
        elif c == "(" and word and word[-1] == "=":
            # An array assignment: its elements are words, and only a substitution among them starts anything.
            inner, i = _scan(text, i + 1, nested=True, commands=False)
            out.extend(_substitutions(inner))
            word.append("()")
        elif c == "(" and text.startswith("((", i) and not word:
            i = _skip_balanced(text, i + 2, "(", ")")
            i = i + 1 if text[i:i + 1] == ")" else i
        elif text.startswith("<<", i) and not text.startswith("<<<", i):
            end_word()
            match = re.match(r"<<-?\s*(['\"]?)([\w.-]+)\1", text[i:])
            if match:
                heredocs.append(match.group(2))
                i += match.end()
            else:
                out.append(("r", "<<"))
                i += 2
        elif c in "<>" and text[i + 1:i + 2] == "(":
            end_word()
            i = substitution(i + 2)
            word.append("$")
        elif c in "<>" or (c == "&" and text[i + 1:i + 2] == ">"):
            if "".join(word).isdigit():
                # The descriptor of `2>`, no word of the command.
                word.clear()
            end_word()
            j = i + 1
            while j < len(text) and text[j] in "<>&|":
                j += 1
            out.append(("r", text[i:j]))
            i = j
        elif c in ";&|()":
            end_word()
            if c == "(":
                opened.append("(")
            elif c == ")":
                if opened[-1:] == ["("]:
                    opened.pop()
                elif nested and not opened:
                    return out, i + 1
            j = i + 1
            if c in ";&|":
                while j < len(text) and text[j] in ";&|" and j - i < 3:
                    j += 1
            out.append(("s", text[i:j]))
            i = j
        else:
            word.append(c)
            i += 1
    end_word()
    return out, i


@dataclass
class _Place:
    """Where the reader stands in one script, or in one substitution of it."""

    at_command: bool = True
    skip_word: bool = False
    until: str = ""
    in_case: int = 0
    case_patterns: bool = False
    # After a word that starts another: its options that take a value, and how many words of its own come first.
    options: frozenset[str] | None = None
    operands: int = 0


def _takes_next(option: str, valued: frozenset[str]) -> bool:
    """Whether an option's value is the next word: not where it is joined on, as in `-n1` or `--signal=KILL`."""
    if option.startswith("--"):
        return option in valued
    first = next((k for k, letter in enumerate(option[1:], 1) if f"-{letter}" in valued), 0)
    return first > 0 and first == len(option) - 1


def shell_commands(text: str) -> tuple[set[str], set[str]]:
    """The programs a shell script starts, and the functions it defines."""
    found: set[str] = set()
    functions = set(FUNCTION.findall(text)) | set(KEYWORD_FUNCTION.findall(text))
    at, outer = _Place(), []
    items = tokens(text)
    for n, (kind, value) in enumerate(items):
        # A substitution is commands wherever it stands, a `for` list or a `[[ ]]` included, and moves nothing there.
        if (kind, value) == ("s", "$("):
            outer.append(at)
            at = _Place()
            continue
        if (kind, value) == ("s", "$)"):
            at = outer.pop()
            continue
        if at.until:
            if kind == "w" and value == at.until:
                at.until, at.at_command = "", at.until == "do"
                if value == "in":
                    at.in_case, at.case_patterns = at.in_case + 1, True
            continue
        if kind == "r":
            at.skip_word = True
            continue
        if kind == "s":
            at.skip_word, at.options, at.operands = False, None, 0
            if at.case_patterns and value == ")":
                at.case_patterns, at.at_command = False, True
            elif at.in_case and value in (";;", ";&", ";;&"):
                at.case_patterns = True
            elif not at.case_patterns:
                at.at_command = True
            continue
        if at.skip_word:
            at.skip_word = False
            continue
        if at.case_patterns:
            if value == "esac":
                at.in_case, at.case_patterns, at.at_command = at.in_case - 1, False, False
            continue
        if not at.at_command or ASSIGNMENT.match(value):
            continue
        if at.options is not None and value.startswith("-"):
            at.skip_word = _takes_next(value, at.options)
            continue
        if at.operands:
            at.operands -= 1
            continue
        at.options = None
        if value in ("for", "select"):
            at.until = "do"
        elif value == "case":
            at.until = "in"
        elif value == "[[":
            at.until = "]]"
        elif value == "function":
            at.skip_word = True
        elif value == "esac":
            at.in_case -= 1
        elif value in PREFIXES:
            at.options = frozenset()
        elif items[n + 1:n + 2] == [("s", "(")] and items[n + 2:n + 3] == [("s", ")")]:
            functions.add(value)
            at.at_command = False
        else:
            if NAME.fullmatch(value) and value not in SHELL_WORDS:
                found.add(value)
            at.options = RUNNERS.get(value)
            at.at_command = at.options is not None
            # `timeout` names its duration before the program.
            at.operands = int(value == "timeout")
    return found, functions


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _parent(lines: list[str], n: int) -> str:
    """The key the line `n` sits under: the nearest line above it at a smaller indent."""
    for other in reversed(lines[:n]):
        if other.strip() and not other.lstrip().startswith("#") and _indent(other) < _indent(lines[n]):
            return other.strip()
    return ""


def _blank(line: str) -> bool:
    """A line that ends no mapping: empty, or only a comment."""
    return not line.strip() or line.lstrip().startswith("#")


def _default_shells(lines: list[str]) -> list[str]:
    """The shell `defaults: run: shell:` sets for each line, the workflow's or the job's, the innermost winning."""
    scopes = []
    for n, line in enumerate(lines):
        if line.strip() != "defaults:":
            continue
        indent, end = _indent(line), n + 1
        while end < len(lines) and (_blank(lines[end]) or _indent(lines[end]) > indent):
            end += 1
        found = [SHELL_KEY.match(other).group(1) for other in lines[n + 1:end] if SHELL_KEY.match(other)]
        if not found:
            continue
        # The whole mapping `defaults` sits in, before the key as after it: from its parent's line to its end.
        first = next((k for k in range(n - 1, -1, -1) if not _blank(lines[k]) and _indent(lines[k]) < indent), -1) + 1
        scope = end
        while scope < len(lines) and (_blank(lines[scope]) or _indent(lines[scope]) >= indent):
            scope += 1
        scopes.append((indent, first, scope, found[0]))
    shells = [""] * len(lines)
    # Outermost first, so a job's own default is written over the workflow's, wherever each is spelt.
    for _, first, scope, shell in sorted(scopes):
        shells[first:scope] = [shell] * (scope - first)
    return shells


def workflow_scripts(text: str) -> list[str]:
    """The bash `run:` steps of a workflow or an action, a step the workflow's or job's `defaults` put in bash
    included; a step in another shell is not read."""
    lines = text.splitlines()
    defaults = _default_shells(lines)
    scripts = []
    for n, line in enumerate(lines):
        match = RUN.match(line)
        if not match or _parent(lines, n) == "defaults:":
            continue
        indent, value = len(match.group(1)), match.group(2).strip()
        start = n
        while start > 0 and not (STEP.match(lines[start]) and len(STEP.match(lines[start]).group(1)) <= indent):
            start -= 1
        step_indent = len(STEP.match(lines[start]).group(1)) if STEP.match(lines[start]) else -1
        end = n + 1
        while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > step_indent):
            end += 1
        shells = [SHELL_KEY.match(other).group(1) for other in lines[start:end] if SHELL_KEY.match(other)]
        shells.append(defaults[n])
        if shells[0] not in ("", "bash", "sh"):
            continue
        if value[:1] in "|>":
            body = []
            for other in lines[n + 1:]:
                if other.strip() and len(other) - len(other.lstrip()) <= indent:
                    break
                body.append(other)
            scripts.append("\n".join(body))
        elif value[:1] in "'\"":
            scripts.append(value[1:-1])
        else:
            scripts.append(value)
    return scripts


def package_scripts(text: str) -> tuple[list[str], set[str]]:
    """A `package.json`'s scripts, and the packages it installs, whose programs `npm ci` puts on its scripts' PATH."""
    package = json.loads(text)
    installed = {name.split("/")[-1] for key in ("dependencies", "devDependencies", "optionalDependencies")
                 for name in package.get(key, {})}
    return list(package.get("scripts", {}).values()), installed


def files(root: Path) -> list[str]:
    """The repository's files: git's tracked list, or every file outside the skipped directories in a tree that is
    no clone."""
    try:
        done = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is not None and done.returncode == 0:
        return sorted(rel for rel in done.stdout.decode("utf-8").split("\0") if rel)
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*")
                  if path.is_file() and not SKIPPED & set(path.relative_to(root).parts[:-1]))


def kind(root: Path, rel: str) -> str:
    """How a file is read: `shell`, `workflow`, `package`, `python`, or `` for a file that starts no program."""
    name = rel.rsplit("/", 1)[-1]
    if name.endswith((".sh", ".bash")):
        return "shell"
    if name.endswith(".py"):
        return "python"
    if name == "package.json":
        return "package"
    if name.endswith((".yml", ".yaml")) and ("/.github/workflows/" in f"/{rel}" or name in (
        "action.yml",
        "action.yaml")):
        return "workflow"
    if "." not in name:
        try:
            with (root / rel).open("rb") as handle:
                first = handle.readline(200)
        except OSError:
            return ""
        if re.match(rb"#!.*\b(?:ba)?sh\b", first):
            return "shell"
    return ""


def managed(root: Path) -> set[str]:
    """The files the harness's sync writes, which `.harness/manifest.json` names: the harness's own scan covers them
    from its payload, and a sync pull request, never committed to, could not add a program they newly start to this
    target's manifest."""
    try:
        listed = json.loads((root / HARNESS_MANIFEST).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return set()
    return set(listed) if isinstance(listed, dict) else set()


def programs(root: Path) -> dict[str, list[str]]:
    """Each program the repository's own scripts start, with the files that start it, and nothing a script of the
    repository defines as a function."""
    found: dict[str, list[str]] = {}
    synced = managed(root)
    functions: set[str] = set()

    def add(names: set[str], rel: str) -> None:
        for name in names:
            found.setdefault(name, [])
            if rel not in found[name]:
                found[name].append(rel)

    for rel in files(root):
        how = "" if rel in synced else kind(root, rel)
        if not how:
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if how == "python":
            add(set(PYTHON_CALL.findall(text)), rel)
            continue
        scripts, installed = [text], set()
        if how == "workflow":
            scripts = workflow_scripts(text)
        elif how == "package":
            try:
                scripts, installed = package_scripts(text)
            except (ValueError, AttributeError):
                continue
        for script in scripts:
            names, defined = shell_commands(script)
            functions |= defined
            add(names - installed, rel)
    return {name: rels for name, rels in sorted(found.items()) if name not in functions}


def covered(manifest: dict) -> set[str]:
    """The programs the manifest documents: each tool's key, the program its check runs and what it provides, and
    each word it names as no program."""
    names = set(manifest.get("not_programs", {}))
    for key, tool in manifest["tools"].items():
        names |= {key, *tool.get("provides", ()), *(argv[0] for argv in tool["check"].values())}
    return names


def missing(root: Path) -> dict[str, list[str]]:
    known = covered(setup_docs.load(root))
    return {name: rels for name, rels in programs(root).items() if name not in known}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("."),
        help="the clone's root, the current directory by default")
    args = parser.parse_args(argv)
    try:
        gaps = missing(args.root)
    except setup_docs.SetupError as exc:
        print(f"setup_coverage: {exc}", file=sys.stderr)
        return 2
    for name, rels in gaps.items():
        print(f"setup_coverage: `{name}` runs in {', '.join(rels[:3])}{' and more' if len(rels) > 3 else ''}, and "
              f"no tool of {setup_docs.MANIFEST} names it: add it, or list it under a tool's `provides`")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
