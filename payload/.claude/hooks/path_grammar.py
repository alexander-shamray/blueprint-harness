r"""Windows' other path grammar, which a hook must not open on a proposed call's behalf, Git Bash's spelling of a
Windows path, and the git a hook may run.

A hook runs before the permission prompt, so opening `//host/share` offers that host the user's NTLM response
whatever the user answers: `docs/harness-boundaries.md`, *Paths on another machine*.
"""

import functools
import ntpath
import os
import posixpath
import re
import tempfile
from pathlib import Path

# A name rather than `os.name` read in place, so a suite on POSIX can judge the Windows grammar by setting it.
WINDOWS = os.name == "nt"


# Bash on Windows spells `C:\x` as `/c/x`, which `abspath` reads as `C:\c\x`.
DRIVE_SPELLING = re.compile(r"^/([A-Za-z])(?=/|$)")
# Its `/tmp` is a mount of its own, whose case it folds.
TMP_SPELLING = re.compile(r"(?i)^/tmp(?=/|$)")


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


def other_grammar(path):
    r"""Whether `path` is in Windows' non-drive grammar: a UNC share, `\\?\`, `\\.\`, or the NT namespace's `\??\`.

    Matched by two leading separators, either way round, rather than a list of prefixes, which would miss one; Win32
    passes `\??\` through as it is. Windows alone, because `//x` on POSIX is an ordinary local path."""
    text = os.fspath(path).replace("/", "\\")
    return WINDOWS and (text[:2] == "\\\\" or text[:4] == "\\??\\")


def foreign(path, *own):
    r"""Whether `path` is in the other grammar and on none of the shares the home and `own` stand on.

    A share the home, the cwd or the project stands on is the user's own, a worktree's main checkout there included;
    a model can name any other. Compared by drive as Windows spells it, so `\\?\UNC\host\…` is foreign.
    """
    if not other_grammar(path):
        return False
    drive = ntpath.normcase(ntpath.splitdrive(ntpath.normpath(os.fspath(path)))[0])
    for root in (os.path.expanduser("~"), os.environ.get("HOME"), *own):
        if root and other_grammar(root) and drive and drive == ntpath.normcase(
                ntpath.splitdrive(ntpath.normpath(os.fspath(root)))[0]):
            return False
    return True


def pointer_elsewhere(marker, elsewhere):
    """Whether the `.git` file `marker` names a git directory that `elsewhere` refuses, or cannot be read."""
    try:
        with open(marker, encoding="utf-8") as handle:
            text = handle.read().strip()
    except (OSError, ValueError):
        return True
    pointer = text[len("gitdir:"):].strip()
    # As spelled too: a join puts the cwd drive before `\??\`, and git reads it unjoined.
    return text.startswith("gitdir:") and (
        elsewhere(pointer) or elsewhere(os.path.join(os.path.dirname(marker), pointer)))


def pointed_elsewhere(directory, elsewhere):
    """Whether a `.git` file at or above `directory` names its git directory on a share `elsewhere` refuses, which git
    would open. Every one is read, since git walks on past a `.git` directory that is no repository."""
    current = directory
    while True:
        marker = os.path.join(current, ".git")
        if os.path.isfile(marker) and pointer_elsewhere(marker, elsewhere):
            return True
        parent = os.path.dirname(current)
        if parent == current:
            return False
        current = parent


def resolved(path):
    return os.path.normcase(os.path.realpath(path))


def inside(path, tree):
    return path == tree or path.startswith(os.path.join(tree, ""))


def git_on_path(*places):
    """git found on PATH alone, as a full path, or None.

    Absolute PATH entries, nothing at or below one of `places`, and on Windows only `.exe` or `.com`:
    `docs/harness-boundaries.md`, *The sed line-ending guard*."""
    fenced = [resolved(tree) for tree in places if tree]
    names = ("git.exe", "git.com") if os.name == "nt" else ("git",)
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        directory = entry.strip('"')
        # `Path`, not `os.path.isabs`: before Python 3.13 that calls `\tools`, which has no drive, absolute on Windows.
        if not Path(directory).is_absolute() or any(inside(resolved(directory), tree) for tree in fenced):
            continue
        for name in names:
            path = os.path.join(directory, name)
            if not (os.path.isfile(path) and os.access(path, os.X_OK)):
                continue
            if not any(inside(resolved(path), tree) for tree in fenced):
                return path
    return None
