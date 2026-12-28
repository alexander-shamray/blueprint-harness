#!/usr/bin/env python3
"""Save what a destructive git command is about to lose, then let it run: PreToolUse on `Bash`.

It writes `refs/rescue/<stamp>-<class>`, names it on stderr and exits 0 with no decision, refusing only when that
ref cannot be written; argv is read as `git_argv_guard.py` reads it (docs/harness-boundaries.md, *The rescue hook*)."""

import datetime
import importlib.util
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

BODY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "git_argv_guard.py")
PREFIX = "refs/rescue/"
KEEP = 200
# The whole run's budget for git, inside the 50 seconds `run-guard.py` gives the guards together: past it the command
# is refused with this hook's own reason, and the snapshot is not cut short.
BUDGET = 45
MAX_DEPTH = 8
# What a snapshot takes of ignored files, about a quarter of `BUDGET` on a Windows laptop; past either, a refusal.
IGNORED_FILES, IGNORED_BYTES = 5000, 64 * 1024 * 1024
# The code index the harness builds again by itself, larger than the bound in a big repository.
REBUILT = ".claude/cache/codebase-index/"
# What bash leaves alone in a word: quoted text and an escaped character.
QUOTED = re.compile(r"""'[^']*'|"(?:[^"\\]|\\.)*"|\\.""", re.S)
# A command none of whose words could name a class leaves before the argv reader loads, so `git status` costs two
# searches. Loose on purpose: a false hit costs the reader, never a snapshot.
GIT_WORD = re.compile(r"(?i)(?<![\w.-])git(?![\w-])")
VERB_WORD = re.compile(r"(?<![\w-])(?:reset|clean|checkout|switch|restore|rm|mv|merge|stash|worktree|branch|push)"
                       r"(?![\w-])")
# The snapshot is this hook's commit, not the session's, and a host with no identity configured still writes it.
IDENTITY = {
    "GIT_AUTHOR_NAME": "rescue-snapshot",
    "GIT_AUTHOR_EMAIL": "rescue-snapshot@localhost",
    "GIT_COMMITTER_NAME": "rescue-snapshot",
    "GIT_COMMITTER_EMAIL": "rescue-snapshot@localhost",
}
REMOTE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
BRANCH_VALUED = frozenset({
    "-u",
    "--set-upstream-to",
    "--contains",
    "--no-contains",
    "--merged",
    "--no-merged",
    "--points-at",
    "--sort",
    "--format"})
PUSH_VALUED = frozenset({"--repo", "-o", "--push-option", "--receive-pack", "--exec"})
RESTORE_VALUED = frozenset({"-s", "--source", "--conflict", "--pathspec-from-file", "-U", "--unified"})
CHECKOUT_VALUED = frozenset({"-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"})
STASH_VALUED = frozenset({"-m", "--message", "--pathspec-from-file"})
SWITCH_VALUED = frozenset({"-c", "-C", "--create", "--force-create", "--orphan", "--conflict"})
# What no branch name holds: a glob, braces the shell expands, or the `:` of pathspec magic.
PATHSPEC = re.compile(r"[*?\[]|(?<!@)\{|^:")
# What the shell or git makes another name of in a branch operand: a blank, a glob, braces, or `@{-1}`.
RENAMED = re.compile(r"[\s*?\[{]")
# A word that may leave the checked-out branch before the line deletes it, a helper's name among them.
LEAVES = re.compile(r"\b(?:switch|checkout|worktree)\b")
# What may run one drop more than once: a loop, `xargs`, or a function called twice.
REPEATS = re.compile(r"\b(?:for|while|until|xargs|function)\b|\(\s*\)")


class SnapshotError(Exception):
    """A class was recognised and its snapshot could not be written."""


DEADLINE = [None]
# The git `main` found, as a full path: Windows looks for a bare name where the session stands first.
GIT = [None]


def guard_body():
    """`git_argv_guard.py` beside this file, loaded as `guard-git-argv.py` loads it."""
    sys.pycache_prefix = None
    sys.dont_write_bytecode = False
    spec = importlib.util.spec_from_file_location("git_argv_guard", BODY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def short_letter(options, letters):
    """Whether a short option in `options`, alone or in a cluster, is one of `letters`."""
    return any(option.startswith("-") and not option.startswith("--")
               and any(letter in option[1:] for letter in letters) for option in options)


def split_arguments(words, literals, valued=frozenset()):
    """`(options, operands, after)`: `literals`' options, then `(raw, literal)` operands before and after `--`."""
    options, operands, after = [], [], []
    position, past = 0, False
    while position < len(literals):
        word, literal = words[position], literals[position]
        position += 1
        if past:
            after.append((word, literal))
        elif literal == "--":
            past = True
        elif literal is not None and literal.startswith("-") and literal != "-":
            options.append(literal)
            if literal in valued:
                position += 1
        else:
            operands.append((word, literal))
    return options, operands, after


def global_reach(guard, words, literals, cwd, command):
    """`(cwd, extra, position)`: where git runs, the repository options it was given, and where its subcommand is."""
    extra, position = [], 0
    while position < len(literals) and cwd is not None:
        literal = literals[position]
        if literal is None or not literal.startswith("-"):
            break
        name, given, value = literal.partition("=")
        if literal == "-C":
            cwd = guard.written_path(words[position + 1], cwd, command) if position + 1 < len(words) else None
            position += 2
            continue
        if name in ("--git-dir", "--work-tree"):
            raw = shlex.quote(value) if given else (words[position + 1] if position + 1 < len(words) else None)
            place = guard.written_path(raw, cwd, command) if raw is not None else None
            if place is None:
                cwd = None
            else:
                extra.append(f"{name}={place}")
            position += 1 if given else 2
            continue
        position += 2 if literal in guard.GLOBAL_VALUE_FLAGS else 1
    return cwd, tuple(extra), position


def push_jobs(options, operands):
    """The remote-tracking tips a forced or deleting push replaces, as `(kind, class, what)`."""
    force = long_option(options, "--force") or short_letter(options, "f") or any(
        option.startswith("--force-with-lease") for option in options)
    delete = long_option(options, "--delete") or short_letter(options, "d")
    names = [literal for _, literal in operands]
    if not names or names[0] is None or not REMOTE_NAME.match(names[0]):
        return [("revision", "push-force", "@{push}")] if force and not names else []
    remote, specs = names[0], names[1:]
    if not specs:
        return [("revision", "push-delete" if delete else "push-force", "@{push}")] if force or delete else []
    jobs = []
    for spec in specs:
        if spec is None:
            continue
        plus = spec.startswith("+")
        body = spec[1:] if plus else spec
        source, colon, destination = body.partition(":")
        if not colon:
            destination = source
        deleting = delete or (colon and not source)
        if not (force or plus or deleting) or "*" in destination or not destination:
            continue
        klass = "push-delete" if deleting else "push-force"
        if destination in ("HEAD", "@"):
            jobs.append(("current", klass, remote))
            continue
        for prefix in ("refs/heads/", "heads/"):
            if destination.startswith(prefix):
                destination = destination[len(prefix):]
                break
        jobs.append(("revision", klass, f"refs/remotes/{remote}/{destination}"))
    return jobs


def long_option(options, *names):
    """Whether one of `options` is one of the long `names`, or a prefix of it, which git takes too: `--discard`."""
    return any(option.startswith("--") and name.startswith(option.partition("=")[0])
               for option in options for name in names)


def before_value(options, letters):
    """`options` with each short cluster cut at the first of `letters`, whose value the rest of it is: `-bfix`."""
    return [option if option.startswith("--") else re.split(f"[{letters}]", option, maxsplit=1)[0]
            for option in options]


def names_path(guard, word, literal, roots, command):
    """Whether git may read a checkout's operand as a path: one there from a root, a pathspec, or one unread here."""
    if literal is None or "$" in literal or PATHSPEC.search(literal):
        return True
    places = [guard.written_path(word, root, command) for root in roots]
    # A path on another machine is never opened before the prompt, not even to stat it.
    return any(place is not None and not guard.elsewhere(place) and os.path.lexists(place) for place in places)


def spelled(guard, operand, command):
    """What the `(raw, literal)` `operand` names, by the variables `command` itself assigns, or `None` if unread."""
    word, literal = operand
    return guard.expanded_target(literal, command, word) if literal is not None and "$" in literal else literal


def clean_reach(guard, words, literals, command):
    """`(dry, reach)` of a `git clean`: `reach` the options and pathspecs that list what it deletes, `()` without `x`.

    What the line does not spell widens the listing: an unread pathspec to every path, an unread pattern to all."""
    letters, patterns, operands, dry = "", [], [], False
    position = 0
    while position < len(literals):
        word, literal = words[position], literals[position]
        position += 1
        if literal == "--":
            operands.extend(zip(words[position:], literals[position:]))
            break
        if literal is None or not literal.startswith("-") or literal == "-":
            operands.append((word, literal))
            continue
        name, given, value = literal.partition("=")
        if not literal.startswith("--"):
            cluster, given, value = literal[1:].partition("e")
            letters += cluster
            if not given:
                continue
            given = value
        elif len(name) > 2 and "--exclude".startswith(name):
            pass
        else:
            dry = dry or len(name) > 2 and "--dry-run".startswith(name)
            letters += "f" if len(name) > 2 and "--force".startswith(name) else ""
            continue
        if given:
            patterns.append((word, value))
        elif position < len(literals):
            patterns.append((words[position], literals[position]))
            position += 1
    if dry or "n" in letters:
        return True, ()
    if not set(letters) & set("xX"):
        return False, ()
    spared = []
    for word, literal in patterns:
        # The first match of an unquoted glob is the pattern and the others are paths; on Windows, Git Bash hands git
        # a leading `/` as a path below its own install, which spares nothing.
        pattern = None if re.search(r"[*?[{]|^~", QUOTED.sub("", word)) else spelled(guard, (word, literal), command)
        spared.append(None if guard.GRAMMAR.WINDOWS and (pattern or "").startswith("/") else pattern)
    paths = [spelled(guard, operand, command) for operand in operands]
    every = None in spared
    options = "-n" + "d" * ("d" in letters) + "f" * letters.count("f") + ("x" if every or "x" in letters else "X")
    # The shell rewrites braces and a leading `~` before git reads them, and git opens a share a pathspec names, also
    # behind magic such as `:(top)`, where the guard's own test does not look.
    unread = every or any(path is None or "{" in path or path.startswith("~") or guard.elsewhere(path)
                          or re.search(r"[\\/]{2}|\?\?", path) for path in paths)
    return False, (
        (options, *(() if every else (f"--exclude={pattern}" for pattern in spared))),
        () if unread else tuple(paths))


def subcommand_jobs(guard, words, literals, cwd, extra, command):
    """What the git invocation `words`, after `git`, would lose, as `(kind, class, what)`."""
    sub, words, literals = literals[0], words[1:], literals[1:]
    if sub == "reset":
        options, _, _ = split_arguments(words, literals)
        if long_option(options, "--hard"):
            return [("tree", "reset-hard", cwd)]
        return [("tree", "reset-merge", cwd)] if long_option(options, "--merge") else []
    if sub == "clean":
        dry, reach = clean_reach(guard, words, literals, command)
        if dry:
            return []
        return [("clean", "clean", reach)] if reach else [("tree", "clean", cwd)]
    if sub == "checkout":
        options, operands, after = split_arguments(words, literals, CHECKOUT_VALUED)
        # `-2` and `-3` are the short `--ours` and `--theirs`.
        loses = (long_option(options, "--force", "--ours", "--theirs", "--pathspec-from-file")
                 or short_letter(before_value(options, "bB"), "f23"))
        roots = [cwd, *(option.partition("=")[2] for option in extra if option.startswith("--work-tree="))]
        named = after or loses or any(names_path(guard, word, literal, roots, command) for word, literal in operands)
        return [("tree", "checkout", cwd)] if named else []
    if sub == "switch":
        options, _, _ = split_arguments(words, literals, SWITCH_VALUED)
        loses = (long_option(options, "--force", "--discard-changes")
                 or short_letter(before_value(options, "cC"), "f"))
        return [("tree", "switch", cwd)] if loses else []
    if sub == "rm":
        # Unforced, git refuses to remove what differs from `HEAD`; `--cached` leaves the file where it is.
        options, _, _ = split_arguments(words, literals)
        forced = long_option(options, "--force") or short_letter(options, "f")
        spared = long_option(options, "--cached", "--dry-run") or short_letter(options, "n")
        return [("tree", "rm", cwd)] if forced and not spared else []
    if sub == "mv":
        # Unforced, git refuses a destination that exists.
        options, _, _ = split_arguments(words, literals)
        forced = long_option(options, "--force") or short_letter(options, "f")
        spared = long_option(options, "--dry-run") or short_letter(options, "n")
        return [("tree", "mv", cwd)] if forced and not spared else []
    if sub == "merge":
        # While a merge is in progress it is `git reset --merge`.
        options, _, _ = split_arguments(words, literals)
        return [("tree", "reset-merge", cwd)] if long_option(options, "--abort") else []
    if sub == "restore":
        options, _, _ = split_arguments(words, literals, RESTORE_VALUED)
        letters = before_value(options, "s")
        staged = long_option(options, "--staged") or short_letter(letters, "S")
        worktree = long_option(options, "--worktree") or short_letter(letters, "W")
        return [] if staged and not worktree else [("tree", "restore", cwd)]
    if sub == "stash":
        options, operands, _ = split_arguments(words, literals)
        action = operands[0][1] if operands else None
        # An option first is a push, whatever follows it. `jobs_of_line` says which of these a line needs.
        if not literals or (literals[0] or "").startswith("-") or action in ("push", "save"):
            options, _, _ = split_arguments(words, literals, STASH_VALUED)
            if long_option(options, "--all") or short_letter(before_value(options, "m"), "a"):
                return [("clean", "stash-push", (("-ndx",), (":/",)))]
            return [("tree", "stash-push", cwd)]
        if action in ("pop", "branch"):
            return [("stash", "stash-pop", cwd)]
        if action == "store":
            return [("stash", "stash-store", cwd)]
        if action == "clear":
            return [("stash", "stash-clear", cwd)]
        if action == "drop":
            entries = [spelled(guard, operand, command) for operand in operands[1:]] or ["stash@{0}"]
            if None in entries:
                return [("stash", "stash-drop", cwd)]
            entry = entries[0]
            return [("revision", "stash-drop", f"stash@{{{entry}}}" if entry.isdigit() else entry)]
        return []
    if sub == "worktree":
        _, operands, after = split_arguments(words, literals)
        if not operands or operands[0][1] != "remove":
            return []
        named = operands[1:] + after
        places = [guard.written_path(word, cwd, command) for word, _ in named]
        if None in places:
            return [("worktree", "worktree-remove", (None, None))]
        return [("worktree", "worktree-remove", (place, spelled(guard, operand, command)))
                for place, operand in zip(places, named)]
    if sub == "branch":
        options, operands, after = split_arguments(words, literals, BRANCH_VALUED)
        if long_option(options, "--delete") or short_letter(options, "dD"):
            klass = "branch-delete"
        elif long_option(options, "--move") or short_letter(options, "mM"):
            klass = "branch-move"
        elif long_option(options, "--copy") or short_letter(options, "cC"):
            # Only a forced copy overwrites its target; `-c` alone refuses one that exists.
            if not (long_option(options, "--force") or short_letter(options, "Cf")):
                return []
            klass = "branch-copy"
        elif long_option(options, "--force") or short_letter(options, "f"):
            klass = "branch-force"
        else:
            return []
        names = [spelled(guard, operand, command) for operand in operands + after]
        # A forced branch's second operand is its start point, which stays where it is; a copy's source stays too,
        # and its last operand is the target it overwrites.
        if klass == "branch-force":
            names = names[:1]
        elif klass == "branch-copy":
            names = names[-1:]
        # `-r` beside a delete names remote-tracking tips.
        remote = klass == "branch-delete" and (long_option(options, "--remotes") or short_letter(options, "r"))
        prefix = "refs/remotes/" if remote else "refs/heads/"
        if any(name is None or RENAMED.search(name) for name in names):
            return [("branches", klass, prefix)]
        return [("revision", klass, f"{prefix}{name}") for name in names if name]
    if sub == "push":
        options, operands, after = split_arguments(words, literals, PUSH_VALUED)
        return push_jobs(options, operands + after)
    return []


def tokens_of(guard, performed):
    """`performed` as the guard tokenises it, or `[]` where it cannot be."""
    try:
        lexer = shlex.shlex(
            guard.marked(guard.strip_dollar_quotes(guard.strip_redirections(performed))),
            posix=True,
            punctuation_chars=True)
        lexer.commenters = ""
        lexer.whitespace_split = True
        return [guard.unmarked(token) for token in lexer]
    except ValueError:
        return []


def lead_of(guard, words):
    """The command word `words` runs, or a false value where the run only assigns."""
    # An unread word stands as written, so `X=$(date)` is still an assignment and the command is behind it.
    literals = [guard.target_literal(word) for word in words]
    return guard.leading_command([word if literal is None else literal for word, literal in zip(words, literals)])


def inner_scripts(guard, command, performed, starts):
    """`(script, directories)` for every text in `command` the shell runs as a command of its own: a substitution's, a
    shell's `-c` script or what a pipe, a heredoc or a here-string hands one."""
    values = "".join(f"{name}={shlex.quote(value)}\n" for name, value in guard.line_values(command).items())
    tokens = tokens_of(guard, performed)
    anywhere, held, around = set(guard.standing_in(performed, starts)), {}, set()
    for run, directories in guard.stances(performed, starts):
        # A function's body runs where it is called, which is not where it is written.
        if run is None or guard.defines_function(tokens):
            break
        own = [script for text in (*run[0], *run[1])
               for script in guard.substitutions(guard.join_continuations(text))]
        for script in own:
            held.setdefault(script, set()).update(directories)
        lead = lead_of(guard, run[0])
        # A `cd` or an assignment runs no script but in a substitution, whose heredoc is off this line and may be any
        # run's, so without one where it stands is not where a script does.
        if own or lead and guard.program_name(lead) not in guard.DIRECTORY_CHANGES:
            around.update(guard.standing_in(values + " ".join(run[0]), directories))
    found = []
    for script in (*guard.evaluated_scripts(tokens), *guard.stdin_scripts(command)):
        # The line fills in its variables only where the script is not quoted from it, so it is read both ways.
        found += [(text, around or anywhere) for text in dict.fromkeys((script, values + script))]
    for text, quotes in guard.expandable_regions(command):
        for script in guard.substitutions(guard.join_continuations(text, quotes=quotes), quotes=quotes):
            # A heredoc's body is expanded where the command it is given to stands, which this line does not show.
            found.append((values + script, held.get(script, anywhere) if quotes else anywhere))
    for script, directories in found:
        yield script, tuple(sorted(directories, key=lambda cwd: (cwd is None, cwd or "")))


def read_jobs(guard, command, starts):
    """Each `(kind, class, what, cwd, extra)` the git commands in `command`, run from `starts`, would lose."""
    moves = []
    return jobs_of_line(git_jobs(guard, command, starts, moves), moves, command)


def jobs_of_line(jobs, moves, command):
    """`jobs` as the whole line needs them, `moves` being the class of each run that changes the stash list.

    The list is read before the line runs. So what a push stashes for a drop or a clear is still in the working tree,
    saved first; an index names another entry once the list has moved, so every entry is saved; and a popped entry,
    which may be the one the line pushed, is lost where the line then discards the tree it went to."""
    dropped = "stash-drop" in moves
    moved = len(moves) > 1 or REPEATS.search(command)
    discards = any(job[0] in ("tree", "clean", "worktree") and job[1] != "stash-push" for job in jobs)
    first, rest = [], []
    for kind, klass, what, cwd, extra in jobs:
        if klass == "stash-push":
            if dropped or "stash-clear" in moves or "stash-pop" in moves and discards:
                first.append((kind, klass, what, cwd, extra))
        elif klass == "stash-pop" and discards or klass == "stash-drop" and moved:
            rest.append(("stash", "stash-drop", cwd, cwd, extra))
        elif klass not in ("stash-pop", "stash-store"):
            rest.append((kind, klass, what, cwd, extra))
    return list(dict.fromkeys(first + rest))


def git_jobs(guard, command, starts, moves, depth=0):
    """What each git run in `command` would lose by itself, as `read_jobs` gives it, its stash class put on `moves`."""
    jobs = []
    performed = guard.performed_text(command)
    # A function's body runs where it is called, so a line defining one is read from everywhere it stands.
    anywhere = guard.standing_in(performed, starts) if guard.defines_function(tokens_of(guard, performed)) else ()
    for run, directories in guard.stances(performed, starts):
        if run is None:
            break
        words = run[0]
        literals = [guard.target_literal(word) for word in words]
        lead = lead_of(guard, words)
        if not lead or guard.program_name(lead) in guard.DATA_ONLY_COMMANDS:
            continue
        for index, literal in enumerate(literals):
            if literal is None or guard.program_name(literal) != "git":
                continue
            stashing = set()
            for cwd in anywhere or directories:
                for at in range(index):
                    if cwd is not None and literals[at] is not None and guard.program_name(literals[at]) == "env":
                        cwd = guard.env_directory(words, literals, at, cwd, performed)[0]
                here, extra, position = global_reach(guard, words[index + 1:], literals[index + 1:], cwd, performed)
                rest_words, rest = words[index + 1 + position:], literals[index + 1 + position:]
                if here is None or not rest or rest[0] is None:
                    continue
                # `xargs` hands git operands the line does not spell, so what is behind it has one unread.
                if rest[0] in ("checkout", "stash", "branch", "worktree", "clean") and any(
                        before is not None and guard.program_name(before) == "xargs" for before in literals[:index]):
                    # `-I` may put a branch first, where a forced one's target is, and a copy's target is last.
                    if rest[0] == "branch":
                        rest_words, rest = [rest_words[0], "", *rest_words[1:]], [rest[0], None, *rest[1:]]
                    rest_words, rest = [*rest_words, ""], [*rest, None]
                for kind, klass, what in subcommand_jobs(guard, rest_words, rest, here, extra, performed):
                    # A path on another machine is never opened before the prompt, not even to stat it.
                    paths = [here, *(option.partition("=")[2] for option in extra)]
                    if kind == "tree":
                        paths.append(what)
                    elif kind == "worktree" and what[0] is not None:
                        paths.append(what[0])
                    if not any(guard.elsewhere(path) for path in paths):
                        jobs.append((kind, klass, what, here, extra))
                        stashing.update({klass} if klass.startswith("stash-") else ())
            # Once for the run, however many directories it may stand in.
            moves.extend(stashing)
    if depth < MAX_DEPTH:
        for script, directories in inner_scripts(guard, command, performed, starts):
            jobs.extend(git_jobs(guard, script, directories, moves, depth + 1))
    return jobs


def git(place, extra, *arguments, env=None, stdin=None, check=True):
    """`git -C <place> <extra> <arguments>`'s stdout stripped, or `None` where it fails and `check` is off."""
    # Bytes in: a text pipe on Windows writes each newline as CRLF, which `update-ref --stdin` reads into the oid.
    # No fsmonitor: a configured one is a program `git add` would start before the permission prompt.
    left = DEADLINE[0] - time.monotonic() if DEADLINE[0] is not None else BUDGET
    if left <= 0:
        raise SnapshotError(f"the snapshot ran past its {BUDGET} seconds")
    if GIT[0] is None:
        raise SnapshotError("no git is on PATH outside the directories the session stands in")
    done = subprocess.run(
        [GIT[0], "-c", "core.fsmonitor=false", "-C", place, *extra, *arguments],
        capture_output=True,
        timeout=left,
        input=stdin.encode("utf-8", "surrogateescape") if stdin is not None else None,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})})
    if done.returncode != 0:
        if check:
            reason = done.stderr.decode("utf-8", "replace").strip()[-400:]
            raise SnapshotError(f"`git {' '.join(arguments)}` in {place} failed: {reason}")
        return None
    # A name that is not UTF-8 goes back to git, by `--stdin`, as the bytes it came in.
    return done.stdout.decode("utf-8", "surrogateescape").strip("\r\n")


def index_marks(top, extra, env=None):
    """`(skipped, assumed, nested)`: the index's paths present on disk that are marked `skip-worktree`, those marked
    `assume-unchanged`, and those that are a nested repository, whose files no tree of this one holds."""
    skipped, assumed, nested = [], [], []
    for entry in (git(top, extra, "ls-files", "-s", "-v", "-z", env=env, check=False) or "").split("\0"):
        fields, _, path = entry.partition("\t")
        tag, _, rest = fields.partition(" ")
        if rest.startswith("160000 "):
            if os.path.lexists(os.path.join(top, path, ".git")):
                nested.append(path)
        # A sparse checkout marks what it leaves off the disk, and unmarked that would be saved as deleted.
        elif tag and (tag.islower() or tag == "S") and os.path.lexists(os.path.join(top, path)):
            if tag in "Ss":
                skipped.append(path)
            if tag.islower():
                assumed.append(path)
    return skipped, assumed, nested


def unheld_head(top, extra, head):
    """Whether `HEAD` is detached at `head` and no branch, remote-tracking ref, tag or stash holds it."""
    # A rescue ref is not counted: it ages out, and the worktree `git-rescue.sh restore` made may outlive it.
    return (git(top, extra, "symbolic-ref", "-q", "HEAD", check=False) is None
            and not git(
                top,
                extra,
                "for-each-ref",
                "--count=1",
                "--contains",
                head,
                "--format=%(refname)",
                "refs/heads",
                "refs/remotes",
                "refs/tags",
                "refs/stash"))


def clean_lists(place, extra, reach):
    """What `git clean` with `reach` would delete, from `place`, a directory ending in `/`."""
    options, paths = reach
    said = None
    # A path git cannot read as this process spells it, such as Git Bash's `/c/`, widens the listing to every path.
    for behind in ([("--", *paths)] if paths else []) + [()]:
        said = git(
            place,
            extra,
            "-c",
            "core.quotePath=true",
            "clean",
            *options,
            *behind,
            env={"LC_ALL": "C", "LANGUAGE": ""},
            check=not behind)
        if said is not None:
            break
    found = []
    for line in said.splitlines():
        lead, _, path = line.partition("Would remove ")
        if lead or not path:
            continue
        if path.startswith('"'):
            # git quotes as C does, each byte past ASCII in octal.
            raw = path[1:-1].encode("ascii").decode("unicode_escape").encode("latin-1")
            path = raw.decode("utf-8", "surrogateescape")
        found.append(path)
    return found


def add_ignored(place, extra, reach, env):
    """Add to the index in `env` what `git add -A` passed by and the command deletes: all, or what `reach` lists."""
    top = git(place, extra, "rev-parse", "--show-toplevel")
    # From the root, since a pathspec such as `../build` or `:/` reaches above the directory git runs in.
    left = [path for path in git(top, extra, "ls-files", "-o", "-z", env=env).split("\0") if path]
    if not left:
        return
    if reach is not None:
        prefix = git(place, extra, "rev-parse", "--show-prefix")
        whole, folders = set(), ()
        for path in clean_lists(place, extra, reach):
            full = posixpath.normpath(prefix + path)
            whole.add(full)
            if path.endswith("/"):
                folders += ("" if full == "." else f"{full}/",)
        left = [path for path in left if path in whole or path.startswith(folders)]
    left = [path for path in left if not path.startswith(REBUILT)]
    weights, total = {}, 0
    for path in left:
        try:
            size = os.lstat(os.path.join(top, path)).st_size if len(left) <= IGNORED_FILES else 1
        except OSError:
            size = 0
        head, folder, _ = path.partition("/")
        weights[head + folder] = weights.get(head + folder, 0) + size
        total += size
    if len(left) > IGNORED_FILES or total > IGNORED_BYTES:
        largest = max(weights, key=weights.get)
        raise SnapshotError(f"the ignored files it deletes in {top}, most in `{largest}`, are past "
                            f"the {IGNORED_FILES} files or {IGNORED_BYTES // 1024 ** 2} MB a snapshot takes; "
                            "delete by name first what can be made again, or spare it from a `git clean` with `-e`")
    if left:
        git(
            top,
            extra,
            "--literal-pathspecs",
            "add",
            "-f",
            "--sparse",
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
            env=env,
            stdin="".join(f"{path}\0" for path in left))


def tree_commits(place, extra, klass, command, reach=None):
    """The `(oid, what)` of each commit that holds what `place` has at stake, or `(None, what)` for a line to print.

    The working tree is one commit and the index another where it differs from both that and `HEAD`; a worktree about
    to go, with neither, still leaves a detached `HEAD` no ref holds. An ignored file is in the first where the command
    deletes it: any of a worktree about to go, and of a `git clean` with `reach` what that lists."""
    if not os.path.isdir(place) or git(place, extra, "rev-parse", "--show-toplevel", check=False) is None:
        return []
    git_dir = git(place, extra, "rev-parse", "--absolute-git-dir")
    top = git(place, extra, "rev-parse", "--show-toplevel")
    head = git(place, extra, "rev-parse", "--verify", "-q", "HEAD^{commit}", check=False)
    staged = None
    with tempfile.TemporaryDirectory(prefix="rescue-index-") as scratch:
        index = os.path.join(scratch, "index")
        real = os.path.join(git_dir, "index")
        env = {"GIT_INDEX_FILE": index}
        # The real index's stat data spares hashing every unchanged file; one git cannot read is dropped for an
        # empty one. It keeps its time, by which git tells an edit made in the tick of the last `git add`.
        if os.path.isfile(real):
            taken = os.stat(real)
            shutil.copyfile(real, index)
            os.utime(index, ns=(taken.st_atime_ns, taken.st_mtime_ns))
            # An index in conflict has no tree.
            staged = git(top, extra, "write-tree", env=env, check=False)
            skipped, assumed, _ = index_marks(top, extra, env)
            for flag, paths in (("--no-skip-worktree", skipped), ("--no-assume-unchanged", assumed)):
                if paths:
                    git(
                        top,
                        extra,
                        "update-index",
                        flag,
                        "-z",
                        "--stdin",
                        env=env,
                        stdin="".join(f"{path}\0" for path in paths))
        # `--sparse`, or git refuses a file outside the sparse checkout.
        if git(top, extra, "add", "-A", "--sparse", env=env, check=False) is None:
            if os.path.exists(index):
                os.remove(index)
            git(top, extra, "add", "-A", "--sparse", env=env)
        if reach is not None or klass == "worktree-remove":
            add_ignored(place, extra, reach, env)
        tree = git(top, extra, "write-tree", env=env)
        nested = index_marks(top, extra, env)[2]
    base = (git(top, extra, "rev-parse", f"{head}^{{tree}}") if head is not None
            else git(top, extra, "hash-object", "-t", "tree", "--stdin", stdin=""))
    parents = ("-p", head) if head is not None else ()
    without = f"the files of the nested repositories in {top} are in no copy: {', '.join(nested)}" if nested else ""
    kept = []
    for saved, what in ((tree, f"the working tree of {top}"), (staged, f"the index of {top}")):
        if saved in (None, base) or (saved == tree and kept):
            continue
        message = f"rescue: {klass}, {what}\n\nbefore: {command[:2000]}\n" + (f"\n{without}\n" if without else "")
        # On stdin, since a command line is bounded and a repository may nest many.
        kept.append((git(top, extra, "commit-tree", saved, *parents, "-F", "-", env=IDENTITY, stdin=message), what))
    if not kept and klass == "worktree-remove" and head is not None and unheld_head(top, extra, head):
        kept.append((head, f"the detached `HEAD` of {top}"))
    return [*kept, (None, without)] if without else kept


def common_dir(guard, place, extra):
    """The repository `place` belongs to, as its common git directory folded for comparison, or `None`.

    Also `None` where a `.git` file names a share, which git would open: every other git call here comes after it."""
    given = [option.partition("=")[2] for option in extra if option.startswith("--git-dir=")]
    if guard.GRAMMAR.pointed_elsewhere(place, guard.elsewhere) or any(
            os.path.isfile(path) and guard.GRAMMAR.pointer_elsewhere(path, guard.elsewhere) for path in given):
        return None
    common = git(place, extra, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    return os.path.normcase(os.path.realpath(common)) if common else None


def folded(path):
    """`path` as two spellings of one directory compare equal."""
    return os.path.normcase(os.path.realpath(path))


def linked_worktrees(guard, project):
    """The directory of each linked worktree of the repository whose common git directory is `project`."""
    # Read from the registrations, since `git worktree list` stats every path, and one may be on another machine.
    registrations, found = os.path.join(project, "worktrees"), []
    for name in sorted(os.listdir(registrations)) if os.path.isdir(registrations) else []:
        try:
            with open(os.path.join(registrations, name, "gitdir"), encoding="utf-8") as handle:
                written = handle.read().strip()
        except (OSError, UnicodeDecodeError):
            continue
        # `worktree.useRelativePaths` writes the path relative to the registration.
        path = os.path.dirname(os.path.normpath(os.path.join(registrations, name, written)))
        if not guard.elsewhere(path) and os.path.isdir(path):
            found.append(path)
    return found


def ends_with(path, name):
    """Whether `name` is the last path components of `path`, by which git takes a worktree too."""
    path, name = (text.replace("\\", "/").casefold() for text in (path, name))
    return bool(name) and (path == name or path.endswith(f"/{name}"))


def worktree_targets(guard, what, place, extra, command, klass, project, saved):
    """The targets of a `git worktree remove` of `what`: that worktree, or each not `at_rest` if it is none.

    `what` is the path the line names and the name as written, each `None` where unread. git reads the name as one
    worktree's last path components before it reads a path, so both are saved; a glob or braces reach here as spelled.
    `saved` holds the worktrees earlier jobs of this run saved, since a `cd` on the line gives one job a directory."""
    if project is None:
        return []
    linked = linked_worktrees(guard, project)
    path, name = what
    ending = [each for each in linked if name is not None and ends_with(each, name)]
    named = [each for each in linked
             if path is not None and folded(each) == folded(path) or len(ending) == 1 and each in ending]
    if not named and (not os.path.isdir(place) or common_dir(guard, place, extra) != project):
        return []
    try:
        return worktree_snapshots(guard, named or linked, bool(named), command, klass, project, saved)
    except (SnapshotError, OSError, subprocess.SubprocessError) as failure:
        if named:
            raise
        raise SnapshotError(f"{failure}. The line names no linked worktree by its path or its last components, so "
                            "each one that is not clean, or is detached or holds an ignored or marked file or a "
                            "nested repository, had to be saved; name the one to remove by its path, "
                            "and it alone is") from failure


def at_rest(path):
    """Whether the worktree at `path` is on a branch and clean, with no file ignored or marked and none nested."""
    # Two calls pass it by, where a snapshot takes a dozen; no lock, so its index stays as it is.
    status = git(
        path,
        (),
        "status",
        "--porcelain=v2",
        "--branch",
        "--untracked-files=normal",
        "--ignored",
        env={"GIT_OPTIONAL_LOCKS": "0"}).splitlines()
    return (all(line.startswith("# ") for line in status) and "# branch.head (detached)" not in status
            and not any(index_marks(path, ())))


def worktree_snapshots(guard, paths, named, command, klass, project, saved):
    """The targets of the worktrees at `paths`; unless they are `named`, one `at_rest` is passed by."""
    kept = []
    for path in paths:
        if path in saved or common_dir(guard, path, ()) != project:
            continue
        if not named and at_rest(path):
            continue
        saved.add(path)
        kept.extend((path, (), oid, label) for oid, label in tree_commits(path, (), klass, command))
    return kept


def tree_key(guard, kind, what, place, extra, klass, project):
    """What one saved tree is known by, however a job spells it, or `None` where the job saves none."""
    if not os.path.isdir(place) or project is None or common_dir(guard, place, extra) != project:
        return None
    said = git(
        place,
        extra,
        "rev-parse",
        "--path-format=absolute",
        "--git-dir",
        "--show-toplevel",
        "--show-prefix",
        check=False)
    if said is None:
        return None
    # The prefix is an empty line at the top, which `git` strips; only a clean's listing depends on it.
    git_dir, top, *prefix = said.split("\n")
    held = os.stat(top)
    return folded(git_dir), held.st_dev, held.st_ino, klass, (what, *prefix) if kind == "clean" else None


def targets(guard, kind, what, place, extra, command, klass, project):
    """The `(place, extra, oid, what)` each job leaves to keep, in the project's own repository alone; no oid, a line.

    Another repository's config and attributes can name programs `git add` runs, and this runs before the prompt."""
    where = what if kind == "tree" else place
    if not os.path.isdir(where) or project is None or common_dir(guard, where, extra) != project:
        return []
    if kind == "tree":
        return [(what, extra, oid, label) for oid, label in tree_commits(what, extra, klass, command)]
    if kind == "clean":
        return [(place, extra, oid, label) for oid, label in tree_commits(place, extra, klass, command, what)]
    if git(place, extra, "rev-parse", "--git-dir", check=False) is None:
        return []
    if kind == "stash":
        listed = git(place, extra, "stash", "list", "--format=%H", check=False) or ""
        return [(place, extra, oid, f"stash entry {oid[:12]}") for oid in listed.split()]
    if kind == "branches":
        # git refuses to delete the branch checked out here, so it is saved only where the line may leave it first.
        listed = git(place, extra, "for-each-ref", "--format=%(objectname) %(refname) %(HEAD)", what)
        rows = [line.split() for line in listed.splitlines()]
        return [(place, extra, row[0], row[1]) for row in rows if len(row) == 2 or LEAVES.search(command)]
    if kind == "current":
        branch = git(place, extra, "symbolic-ref", "--short", "-q", "HEAD", check=False)
        if not branch:
            raise SnapshotError("a push of `HEAD` from a detached checkout names no branch whose tip could be saved")
        what = f"refs/remotes/{what}/{branch}"
    oid = git(place, extra, "rev-parse", "--verify", "-q", f"{what}^{{commit}}", check=False)
    # A push replaces the server's tip, which only a fetched remote-tracking ref holds here: none, nothing saved.
    if not oid and klass.startswith("push-"):
        raise SnapshotError(f"there is no `{what}` to save the tip this push replaces; fetch it first, or push "
                            "a branch the remote does not hold yet without forcing it")
    return [(place, extra, oid, what)] if oid else []


def prune(place, extra):
    """Keep every rescue ref of the newest `KEEP` runs in the repository at `place` and delete the rest."""
    # By run, which its stamp names: one that saves every branch would push all earlier work out if refs counted.
    runs = {}
    for name in (git(place, extra, "for-each-ref", "--format=%(refname)", PREFIX) or "").split():
        runs.setdefault(name[len(PREFIX):].partition("-")[0], []).append(name)
    old = [name for run in sorted(runs)[:-KEEP] for name in runs[run]]
    if old:
        git(place, extra, "update-ref", "--stdin", stdin="".join(f"delete {name}\n" for name in old))


def save(guard, jobs, command, project):
    """Write a rescue ref for each job's work at stake; the lines naming them."""
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    lines, used, repositories, saved, trees = [], set(), {}, set(), set()
    several = sum(job[0] in ("tree", "clean") for job in jobs) > 1
    for kind, klass, what, place, extra in jobs:
        # One tree spelled two ways, or reached from two directories, is saved once.
        if several and kind in ("tree", "clean"):
            key = tree_key(guard, kind, what, place, extra, klass, project)
            if key is None or key in trees:
                continue
            trees.add(key)
        if kind == "worktree":
            kept = worktree_targets(guard, what, place, extra, command, klass, project, saved)
        else:
            kept = targets(guard, kind, what, place, extra, command, klass, project)
        if not kept:
            continue
        # A job's targets share one repository, so one git call writes them all, however many branches there are.
        where, options = kept[0][:2]
        common = git(where, options, "rev-parse", "--path-format=absolute", "--git-common-dir")
        created = []
        for _, _, oid, label in kept:
            if oid is None:
                lines.append(f"rescue-snapshot: {label}")
                continue
            name, count = f"{PREFIX}{stamp}-{klass}", 1
            while (common, name) in used:
                count += 1
                name = f"{PREFIX}{stamp}-{klass}-{count}"
            used.add((common, name))
            created.append(f"create {name} {oid}\n")
            lines.append(f"rescue-snapshot: {label} is saved as {name}; "
                         f"`bash .claude/scripts/git-rescue.sh restore {name}` checks it out in a new worktree")
        if not created:
            continue
        git(where, options, "update-ref", "--stdin", stdin="".join(created))
        repositories.setdefault(common, (where, options))
    for where, options in repositories.values():
        prune(where, options)
    return lines


def refuse(reason):
    json.dump(
        {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason}},
        sys.stdout)
    return 0


def main():
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 0
    if not isinstance(event, dict) or event.get("tool_name") != "Bash":
        return 0
    tool_input = event.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not GIT_WORD.search(command) or not VERB_WORD.search(command):
        return 0
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else os.getcwd()
    # A command this hook cannot read is not its business: the guards' threat model is the honest mistake.
    try:
        guard = guard_body()
        guard.EVENT_CWD = cwd
        jobs = read_jobs(guard, command, (cwd,))
    except Exception:  # noqa: BLE001 - reading is best effort; only the snapshot fails closed
        traceback.print_exc(file=sys.stderr)
        return 0
    if not jobs:
        return 0
    DEADLINE[0] = time.monotonic() + BUDGET
    try:
        own = os.environ.get("CLAUDE_PROJECT_DIR")
        GIT[0] = guard.GRAMMAR.git_on_path(os.getcwd(), cwd, own)
        project = common_dir(guard, own or cwd, ())
        lines = save(guard, jobs, command, project)
    except (SnapshotError, OSError, subprocess.SubprocessError) as failure:
        return refuse(f"this command would lose work the rescue hook could not save first, so it is refused: "
                      f"{failure}. Commit or copy the work, or free the repository, then run it again "
                      f"(docs/harness-boundaries.md, *The rescue hook*).")
    for line in lines:
        print(line, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
