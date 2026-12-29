"""Which side of a Windows machine a suite runs on: Windows, or the WSL distribution the machine names.

Usage: py -3.14 .claude/scripts/suite_side.py setup | status | sweep. `docs/harness-boundaries.md`, *The suites in a WSL
distribution*, says why. The distribution runs this one file by itself, so it imports nothing of the harness.
"""

import ast
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

# The release `setup` installs where a machine has none, named here alone.
RELEASE = "Ubuntu-26.04"
# What `setup` completes a distribution with: the programs the suites need, by the package that brings each, and the
# installer of the Python `.harness/python-version` names, which the release's own archive does not hold.
PACKAGES = {"git": "git", "jq": "jq", "grep": "grep", "bash": "bash"}
UV = "uv==0.14.0"
# The user `setup` makes in a distribution that has none but root.
USER = "suites"

# Another file to read the machine's setting from; a path that holds none turns the distribution off for one run.
ENV = "HARNESS_SUITE_SIDE"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
OID = re.compile(r"[0-9a-f]{40}")

# Seconds: a distribution that stands stopped takes some to start, and the first copy of a repository is the whole of it.
START_TIMEOUT, COPY_TIMEOUT, SHORT_TIMEOUT = 120, 900, 60

ROOT = Path(__file__).resolve().parents[2]
WINDOWS = os.name == "nt"
PINNED = ".harness/python-version"


class NoSide(RuntimeError):
    """The distribution cannot be used, so the suites run on Windows, as with none named."""


class Mismatch(RuntimeError):
    """The copy is not the worktree, so nothing that ran over it would say anything of the worktree."""


def say(text):
    print(f"suite_side.py: {text}", flush=True)


# The machine's setting, and the copies it has made

def settings_path():
    if os.environ.get(ENV):
        return Path(os.environ[ENV])
    base = os.environ.get("LOCALAPPDATA")
    return Path(base if base else Path.home() / ".cache") / "blueprint-harness" / "suite-side.json"


def setting():
    """The machine's `{"distribution": ..., "user": ...}`, or None where it names none; a file out of shape is refused."""
    path = settings_path()
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        # A device named to turn it off reads as empty, and a file there that holds nothing names none.
        if str(path).lower() == os.devnull.lower():
            return None
        raise NoSide(f"{path} cannot be read: {error}") from None
    names = [kept.get(key) for key in ("distribution", "user")] if isinstance(kept, dict) else [None]
    if not all(isinstance(name, str) and NAME.fullmatch(name) for name in names):
        raise NoSide(f"{path} names no distribution and user")
    return {"distribution": names[0], "user": names[1]}


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f"{path.name}.{os.getpid()}")
    fresh.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(fresh, path)


def key_of(path):
    """What names a worktree's copy, and a repository's store, in the distribution."""
    return hashlib.sha256(os.path.normcase(os.path.abspath(path)).encode("utf-8", "surrogatepass")).hexdigest()[:20]


def copies():
    """Where the machine keeps a record of each copy, a file each, beside its setting."""
    return settings_path().with_name("suite-copies")


# What tests Windows itself

# The names and modules a test spells where it asks which system it runs on, or calls one only Windows has.
SYSTEM = frozenset({("os", "name"), ("sys", "platform"), ("platform", "system")})
MODULES = frozenset({"msvcrt", "ctypes", "winreg", "_winapi", "WinDLL", "windll", "STARTUPINFO"})
WORDS = re.compile(r"(?i)\b(?:powershell|pwsh|cygpath|cygwin|msys\w*|taskkill|icacls|ntfs|win32|pathext|cmd\.exe)\b"
                   r"|\.(?:ps1|cmd)\b")


def _names_windows(node):
    for each in ast.walk(node):
        if isinstance(each, ast.Attribute):
            owner = each.value.id if isinstance(each.value, ast.Name) else None
            if (owner, each.attr) in SYSTEM or each.attr in MODULES:
                return True
        elif isinstance(each, ast.Name) and each.id in MODULES:
            return True
        elif isinstance(each, (ast.Import, ast.ImportFrom)):
            named = {getattr(each, "module", None), *(alias.name for alias in each.names)}
            if any(name and name.partition(".")[0] in MODULES for name in named):
                return True
        elif isinstance(each, ast.Constant) and isinstance(each.value, str) and WORDS.search(each.value):
            return True
    return False


def _reached(node):
    """The names `node` uses that its module or its class may define."""
    return {each.id if isinstance(each, ast.Name) else each.attr for each in ast.walk(node)
            if isinstance(each, ast.Name)
            or isinstance(each, ast.Attribute) and isinstance(each.value, ast.Name) and each.value.id in ("self", "cls")}


def _defined(body):
    """Each name a module's or a class's own statements define, those under an `if` or a `try` too, to its statements."""
    found = {}
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.setdefault(node.name, []).append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                for each in ast.walk(target):
                    if isinstance(each, ast.Name):
                        found.setdefault(each.id, []).append(node)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                found.setdefault(alias.asname or alias.name.partition(".")[0], []).append(node)
        elif isinstance(node, (ast.If, ast.Try, ast.With)):
            for part in ("body", "orelse", "finalbody"):
                for name, nodes in _defined(getattr(node, part, [])).items():
                    # The condition goes with what stands under it: `if os.name == "nt":` is what makes it Windows'.
                    found.setdefault(name, []).extend([*nodes, *([node.test] if isinstance(node, ast.If) else [])])
    return found


FIXTURES = ("setUp", "tearDown", "setUpClass", "tearDownClass", "asyncSetUp", "asyncTearDown")
MODULE_FIXTURES = ("setUpModule", "tearDownModule")


def of_windows(source):
    """A judge of `Class.test` in this source: whether the test, its class's or module's fixtures or anything they reach there
    asks which system it is on or names what only Windows has. Read from the source each time, so the newest is seen."""
    module = _defined(ast.parse(source).body)
    classes = {name: next(node for node in nodes if isinstance(node, ast.ClassDef)) for name, nodes in module.items()
               if any(isinstance(node, ast.ClassDef) for node in nodes)}

    def line_of(name, seen=()):
        """The class and those of its bases this module defines, nearest first."""
        if name not in classes or name in seen:
            return []
        bases = [base.id for base in classes[name].bases if isinstance(base, ast.Name)]
        return [name, *(each for base in bases for each in line_of(base, (*seen, name)))]

    members = {name: _defined(node.body) for name, node in classes.items()}

    def judge(cls, test):
        line = line_of(cls)

        def member(name):
            # Every class's own, since one that overrides its base's may call it.
            return [node for each in line for node in members[each].get(name, [])]

        # The condition a class or a test is skipped on is a decorator's, which a function's own node holds.
        todo = [each for name in line for each in classes[name].decorator_list]
        todo += [each for name in line for each in module[name] if not isinstance(each, ast.ClassDef)]
        for name in (test, *FIXTURES):
            todo += member(name)
        for name in MODULE_FIXTURES:
            todo += module.get(name, [])
        seen = set()
        while todo:
            node = todo.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            if _names_windows(node):
                return True
            for name in _reached(node) - set(line):
                todo += member(name) or module.get(name, [])
        return False

    return judge


def kept_here(ids, sources):
    """Those of `ids` that stay on Windows: a test `of_windows` names, and one whose source `sources`, `{module: text}`,
    does not hold, as a module that failed to import."""
    judges, kept = {}, set()
    for test_id in ids:
        module, _, rest = test_id.partition(".")
        cls, _, test = rest.partition(".")
        if module not in judges:
            judges[module] = of_windows(sources[module]) if module in sources else lambda *_: True
        if judges[module](cls, test):
            kept.add(test_id)
    return kept


# The worktree, as git reads it

def _git(root, *args, env=None, given=None, ok=(0,)):
    """What a git command answered, as bytes; one that fails is raised with its own last line."""
    try:
        done = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.longpaths=true", *args],
            cwd=root,
            env=env,
            input=b"" if given is None else given,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=COPY_TIMEOUT,
            check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"git {args[0]}: {error}") from None
    if done.returncode not in ok:
        said = done.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise RuntimeError(f"git {args[0]} exited {done.returncode}: {said[-1] if said else 'nothing said'}")
    return done.stdout


def _word(root, *args, **more):
    return _git(root, *args, **more).decode("utf-8", errors="replace").strip()


def public_address(url):
    """`url` with no login in it, or None for one that is not a plain https address: no secret crosses."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    return f"https://{parts.netloc.rpartition('@')[2]}{parts.path}"


def snapshot(root, objects):
    """What `root` holds: its commit, its branch, `origin/main`, its index and its files, edits and new files included,
    the last two as trees. Their objects go to the directory `objects`, so the repository itself gains nothing."""
    where = _word(root, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    index = Path(_word(root, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    copy = Path(objects) / "index"
    if index.is_file():
        # Its mtime too, by which git knows an entry to read again: an edit of the same size in the same tick.
        shutil.copy2(index, copy)
    env = {
        **os.environ,
        "GIT_INDEX_FILE": str(copy),
        "GIT_OBJECT_DIRECTORY": str(objects),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": where}
    held = {
        "head": _word(root, "rev-parse", "--verify", "HEAD^{commit}"),
        "branch": _word(root, "branch", "--show-current"),
        "main": _word(root, "rev-parse", "--quiet", "--verify", "refs/remotes/origin/main^{commit}", ok=(0, 1)),
        "address": public_address(_word(root, "config", "--get", "remote.origin.url", ok=(0, 1))),
        "index": _word(root, "write-tree", env=env)}
    _git(root, "add", "--all", env=env)
    return {**held, "files": _word(root, "write-tree", env=env)}, env


def packed(root, held, env, has):
    """The objects of `held` that the store, which holds the commits and trees `has`, does not."""
    wanted = [oid for oid in (held["head"], held["main"], held["index"], held["files"]) if oid]
    asked = "".join(f"{oid}\n" for oid in has).encode()
    # A tree of an earlier copy's edits is in the store and not here, so git could not leave it out.
    here = [line.split()[0] for line in _word(root, "cat-file", "--batch-check", env=env, given=asked).splitlines()
            if not line.endswith("missing")]
    listed = "".join(f"{line}\n" for line in [*wanted, *(f"^{oid}" for oid in here)]).encode()
    return _git(root, "pack-objects", "--stdout", "--revs", "--thin", "-q", env=env, given=listed)


# The distribution, from Windows

def _wsl_environment():
    """This process's environment for `wsl.exe`, without the list of the variables it would hand to Linux."""
    return {**{name: value for name, value in os.environ.items() if name.upper() != "WSLENV"}, "WSL_UTF8": "1"}


def in_distribution(named, argv, given=b"", timeout=SHORT_TIMEOUT):
    """What `argv` answered, started in the distribution with no shell between."""
    wsl = shutil.which("wsl")
    if not wsl:
        raise NoSide("this machine has no WSL")
    try:
        done = subprocess.run(
            [wsl, "-d", named["distribution"], "-u", named["user"], "--cd", "/", "--exec", *argv],
            input=given,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_wsl_environment(),
            timeout=timeout,
            check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise NoSide(f"{named['distribution']} did not answer: {error}") from None
    if done.returncode:
        said = (done.stderr or done.stdout).decode("utf-8", errors="replace").replace("\0", "").strip().splitlines()
        raise NoSide(f"{named['distribution']}: {said[-1] if said else f'exit {done.returncode}'}")
    return done.stdout.decode("utf-8", errors="replace")


# Puts this file where the distribution runs it from, and says what the copy is made from: the directory of the copies,
# and each commit and tree the repository's store holds. `bin` is the whole of what a suite finds beside the system's own
# programs, so nothing a person installed for themselves is on its PATH.
OPENING = """
set -e
[ "$(id -u)" != 0 ] || { echo "its user is root" >&2; exit 1; }
base="$HOME/.cache/blueprint-harness/suites"
mkdir -p "$base/bin"
cat > "$base/suite_side.py.$$"
mv "$base/suite_side.py.$$" "$base/suite_side.py"
PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
python=$(command -v "python$1") || { echo "it has no python$1" >&2; exit 1; }
shift
store="$1"
shift
for program; do
  command -v "$program" >/dev/null || { echo "it has no $program" >&2; exit 1; }
done
for name in python python3 "${python##*/}"; do ln -sfn "$python" "$base/bin/$name"; done
printf '%s\\n' "$base"
git --git-dir="$base/stores/$store" for-each-ref --format='%(objectname)' 2>/dev/null || :
"""


FORGET = """base="$HOME/.cache/blueprint-harness/suites"
exec "$base/bin/python3" "$base/suite_side.py" forget "$1" "$2"
"""


def pinned(root=ROOT):
    return (Path(root) / PINNED).read_text(encoding="utf-8").strip()


def opened(named, root, store):
    """(the directory of the copies, what the store holds), the distribution started where it stood stopped."""
    argv = ["sh", "-c", OPENING, "sh", pinned(root), store, *PACKAGES]
    said = in_distribution(named, argv, Path(__file__).read_bytes(), START_TIMEOUT).split()
    if not said or not said[0].startswith("/"):
        raise NoSide(f"{named['distribution']} did not say where its copies are")
    return said[0], [word for word in said[1:] if OID.fullmatch(word)]


# Prints each program it is given that the PATH it runs under lacks.
LACKS = 'for program; do command -v "$program" >/dev/null || echo "$program"; done'

# What starts a program there with no variable but those named after it, and the system's own programs.
CLEAN, SYSTEM_PATH = ("/usr/bin/env", "-i"), "/usr/local/bin:/usr/bin:/bin"


class Side:
    """The distribution with a proved copy of the worktree, which `run` runs tests over."""

    def __init__(self, named, base, key):
        self.name, self.named, self.base, self.key = named["distribution"], named, base, key

    def command(self, *argv):
        """`argv` in the copy with an environment of its own: no variable, home or login crosses."""
        area = f"{self.base}/copies/{self.key}"
        return [
            *CLEAN,
            f"--chdir={area}/tree",
            f"HOME={area}/home",
            f"TMPDIR=/tmp/harness-suites-{self.key}",
            f"PATH={self.base}/bin:{SYSTEM_PATH}",
            "LANG=C.UTF-8",
            *argv]

    def lacks(self, programs):
        """Those of `programs` a suite there would not find; every one where the distribution does not answer."""
        if not programs:
            return set()
        try:
            return set(in_distribution(self.named, self.command("sh", "-c", LACKS, "sh", *sorted(programs))).split())
        except NoSide as why:
            say(f"{why}, so what needs {', '.join(sorted(programs))} runs on Windows")
            return set(programs)

    def run(self, ids, count):
        """(the exit, what the run recorded) of `ids` over `count` workers, its output going where this process's goes.

        The runner there writes the record last, so a run that ended before it is a failure and never a pass."""
        order = json.dumps({"ids": ids, "workers": count}).encode() + b"\n"
        sys.stdout.flush()
        process = subprocess.Popen(
            [
                shutil.which("wsl"),
                "-d",
                self.name,
                "-u",
                self.named["user"],
                "--exec",
                *self.command("python3", ".claude/scripts/shard-harness-suite.py", "--given")],
            stdin=subprocess.PIPE,
            env=_wsl_environment())
        # The pipe stays open for as long as this process lives, which is how the run there knows to end with it.
        try:
            with contextlib.suppress(OSError):
                process.stdin.write(order)
                process.stdin.flush()
            code = process.wait()
        except BaseException:
            process.kill()
            raise
        finally:
            with contextlib.suppress(OSError):
                process.stdin.close()
        try:
            kept = json.loads(in_distribution(self.named, ["cat", f"{self.base}/copies/{self.key}/home/run.json"]))
        except (NoSide, ValueError) as error:
            say(f"the run in {self.name} exited {code} and left no record: {error}")
            return 2, {}
        if kept.get("exit") != code or kept.get("tests") != len(ids):
            say(f"the run in {self.name} exited {code}, which its record does not bear out")
            return 2, {}
        return code, kept


def side_for(root=ROOT):
    """The `Side` that holds a copy of `root`, or None, said, where the suites run on Windows. Raises `Mismatch`."""
    if not WINDOWS:
        return None
    try:
        named = setting()
        if named is None:
            if os.environ.get("GITHUB_ACTIONS") != "true":
                say("this machine names no WSL distribution, so the suites run on Windows; "
                    "`py -3.14 .claude/scripts/suite_side.py setup` prepares one, where they run several times faster")
            return None
        return copied(named, Path(root))
    except (NoSide, OSError) as why:
        say(f"the suites run on Windows: {why}; `py -3.14 .claude/scripts/suite_side.py setup` completes it")
        return None


def copied(named, root):
    """The copy of `root`, made and proved: its files are git's tree of the worktree's, read again once it is there."""
    began = time.monotonic()
    key = key_of(root)
    try:
        store = key_of(_word(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        base, has = opened(named, root, store)
        with tempfile.TemporaryDirectory(prefix="suite-side-") as objects:
            held, env = snapshot(root, objects)
            pack = packed(root, held, env, has)
    except RuntimeError as error:
        if isinstance(error, NoSide):
            raise
        raise NoSide(f"the worktree cannot be copied: {error}") from None
    _write(copies() / f"{key}.json", {**named, "path": os.path.abspath(root), "store": store})
    order = json.dumps({**held, "key": key, "store": store}).encode() + b"\n" + pack
    try:
        proved = in_distribution(
            named,
            [*CLEAN, f"HOME={base}", f"PATH={SYSTEM_PATH}", f"{base}/bin/python3", f"{base}/suite_side.py", "receive"],
            order,
            COPY_TIMEOUT).strip()
    except NoSide as error:
        raise Mismatch(f"the copy was not made: {error}") from None
    try:
        with tempfile.TemporaryDirectory(prefix="suite-side-") as objects:
            now, _ = snapshot(root, objects)
    except (RuntimeError, OSError) as error:
        raise Mismatch(f"the worktree cannot be read again once it was copied: {error}") from None
    if proved != held["files"] or now != held:
        raise Mismatch(f"the copy in {named['distribution']} holds {proved or 'nothing'} and the worktree {now['files']}"
                       + (", which changed as it was copied" if now != held else ""))
    say(f"{named['distribution']} holds this worktree, {len(pack) / 1e6:.1f} MB sent, in "
        f"{time.monotonic() - began:.1f} s")
    sweep(named["distribution"])
    return Side(named, base, key)


def sweep(distribution=None):
    """Remove each copy whose worktree is gone, those in `distribution` alone where one is named, and how many went."""
    gone = 0
    for record in sorted(copies().glob("*.json")) if copies().is_dir() else ():
        try:
            kept = json.loads(record.read_text(encoding="utf-8"))
            named = {key: kept[key] for key in ("distribution", "user")}
            if os.path.lexists(kept["path"]) or distribution not in (None, kept["distribution"]):
                continue
            in_distribution(named, ["sh", "-c", FORGET, "sh", record.stem, kept["store"]], timeout=START_TIMEOUT)
            record.unlink()
            gone += 1
        except (NoSide, OSError, ValueError, KeyError, TypeError) as error:
            say(f"the copy {record.stem} is left: {error}")
    return gone


# In the distribution

def _places(key, store):
    if not all(re.fullmatch(r"[0-9a-f]{20}", each) for each in (key, store)):
        raise SystemExit("suite_side.py: not a name of a copy and its store")
    base = Path(__file__).resolve().parent
    return base / "copies" / key, base / "stores" / store, Path(tempfile.gettempdir()) / f"harness-suites-{key}"


def _cleared(path):
    """`path` made anew, whatever a suite left in it, a directory nothing may write in included."""
    if path.exists():
        for folder, names, _ in os.walk(path):
            for name in names:
                each = os.path.join(folder, name)
                if not os.path.islink(each):
                    os.chmod(each, 0o700)
        shutil.rmtree(path)
    path.mkdir(parents=True, mode=0o700)


def receive():
    """Make the copy an order on stdin describes, its pack after its line, and print the tree its files are."""
    held = json.loads(sys.stdin.buffer.readline())
    pack = sys.stdin.buffer.read()
    area, store, temp = _places(held["key"], held["store"])
    _cleared(temp)
    _cleared(area / "home")
    env = {"PATH": os.environ["PATH"], "HOME": str(area / "home"), "LANG": "C.UTF-8"}
    if not (store / "HEAD").exists():
        _cleared(store)
        _git(store, "init", "--quiet", "--bare", env=env)
    _git(store, "index-pack", "--stdin", "--fix-thin", env=env, given=pack)
    # The refs keep what the copy borrows from the store, and say to the next run what it need not send.
    kept = {name: held[name] for name in ("head", "main", "index", "files") if held[name]}
    for name, oid in kept.items():
        _git(store, "update-ref", f"refs/copies/{held['key']}/{name}", oid, env=env)
    try:
        _laid_out(area / "tree", store, held, env)
    except (RuntimeError, OSError):
        # What a killed run left may be in any state, so once more from nothing.
        _cleared(area / "tree")
        _laid_out(area / "tree", store, held, env)
    print(_tree_of(area / "tree", held["files"], env))
    _git(store, "-c", "gc.autoDetach=false", "gc", "--auto", "--quiet", env=env)


def _laid_out(tree, store, held, env):
    """A repository at `tree` standing where the worktree stands, its files changed only where they differ.

    Its `.git` is made anew but for the index, so no branch, worktree or setting a suite left there is the next run's."""
    tree.mkdir(parents=True, exist_ok=True)
    index = tree.parent / "index"
    if (tree / ".git" / "index").is_file():
        os.replace(tree / ".git" / "index", index)
    if (tree / ".git").exists():
        shutil.rmtree(tree / ".git")
    _git(tree, "init", "--quiet", env=env)
    (tree / ".git" / "objects" / "info").mkdir(exist_ok=True)
    (tree / ".git" / "objects" / "info" / "alternates").write_text(
        f"{(store / 'objects').as_posix()}\n",
        encoding="utf-8",
        newline="\n")
    if index.is_file():
        os.replace(index, tree / ".git" / "index")
    if held["address"]:
        _git(tree, "remote", "add", "origin", held["address"], env=env)
    if held["main"]:
        _git(tree, "update-ref", "refs/remotes/origin/main", held["main"], env=env)
    if held["branch"]:
        _git(tree, "symbolic-ref", "HEAD", f"refs/heads/{held['branch']}", env=env)
        _git(tree, "update-ref", f"refs/heads/{held['branch']}", held["head"], env=env)
    else:
        _git(tree, "update-ref", "--no-deref", "HEAD", held["head"], env=env)
    _git(tree, "clean", "-ffdxq", env=env)
    _git(tree, "read-tree", "--reset", "-u", held["files"], env=env)
    _git(tree, "read-tree", held["index"], env=env)
    _git(tree, "update-index", "-q", "--refresh", env=env, ok=(0, 1))


def _tree_of(tree, files, env):
    """The tree the files at `tree` are, every one read: an index with no times beside it trusts none of them."""
    proof = tree.parent / "proof"
    proof.unlink(missing_ok=True)
    env = {**env, "GIT_INDEX_FILE": str(proof)}
    _git(tree, "read-tree", files, env=env)
    _git(tree, "add", "--all", env=env)
    return _word(tree, "write-tree", env=env)


def ends_with(descriptor):
    """End this run and every worker of it once `descriptor`, which its order came by, closes: the process on Windows
    that holds the machine's locks for it is gone, and `wsl.exe` outlives that process."""
    def watch():
        with contextlib.suppress(OSError):
            while os.read(descriptor, 4096):
                pass
        os.killpg(0, signal.SIGKILL)
    threading.Thread(target=watch, daemon=True).start()


def forget(key, store):
    """Remove a copy, and what holds its objects in the store."""
    area, store, temp = _places(key, store)
    for each in (area, temp):
        if each.exists():
            _cleared(each)
            each.rmdir()
    if (store / "HEAD").exists():
        env = {"PATH": os.environ["PATH"], "HOME": str(store), "LANG": "C.UTF-8"}
        for ref in _word(store, "for-each-ref", "--format=%(refname)", f"refs/copies/{key}", env=env).split():
            _git(store, "update-ref", "-d", ref, env=env)


# The setup, which a person starts

# Run as root: the packages that are missing, and a user where the distribution has none but root. It prints the user.
PREPARE = """
set -e
missing=
while [ "$1" != -- ]; do
  command -v "$1" >/dev/null || missing="$missing $2"
  shift 2
done
python3 -c 'import ensurepip' 2>/dev/null || missing="$missing python3-venv"
[ -s /etc/ssl/certs/ca-certificates.crt ] || missing="$missing ca-certificates"
if [ -n "$missing" ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o DPkg::Lock::Timeout=300 update >&2
  apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends $missing >&2
fi
user=$(getent passwd | awk -F: '$3 >= 1000 && $3 < 60000 { print $1; exit }')
if [ -z "$user" ]; then
  user="$2"
  useradd --create-home --shell /bin/bash "$user" >&2
fi
echo "$user"
"""

# Run as that user: the Python the harness pins, by an installer kept in a directory of its own.
PYTHON = """
set -e
PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
if ! "python$1" -c '' 2>/dev/null; then
  tool="$HOME/.local/share/blueprint-harness/uv"
  "$tool/bin/uv" --version >/dev/null 2>&1 || {
    rm -rf "$tool"
    python3 -m venv "$tool" >&2
    "$tool/bin/pip" install --quiet --disable-pip-version-check "$2" >&2
  }
  "$tool/bin/uv" python install "$1" >&2
fi
"python$1" --version
"""


def _wsl(*argv, shown=False, given=None, timeout=None):
    """(exit, output) of a `wsl.exe` call; one `shown` writes to this terminal as it goes."""
    try:
        done = subprocess.run(
            [shutil.which("wsl") or "wsl", *argv],
            input=given,
            stdin=subprocess.DEVNULL if given is None else None,
            stdout=None if shown else subprocess.PIPE,
            stderr=None if shown or given is not None else subprocess.STDOUT,
            env=_wsl_environment(),
            timeout=timeout,
            check=False)
    except subprocess.TimeoutExpired:
        raise NoSide(f"WSL did not answer in {timeout} s; run this again") from None
    return done.returncode, "" if shown else done.stdout.decode("utf-8", errors="replace").replace("\0", "")


def default_user(distribution):
    """The user the distribution starts as, or None where that is root."""
    code, said = _wsl("-d", distribution, "--exec", "id", "-un", timeout=START_TIMEOUT)
    name = said.strip()
    return name if code == 0 and NAME.fullmatch(name) and name != "root" else None


def setup():
    """Prepare the distribution and name it as the machine's: each step looks first, so a second run changes nothing
    and one after a run that was cut short finishes it."""
    if not WINDOWS:
        say("only a Windows machine has a side to choose, so there is nothing to set up")
        return 0
    if not shutil.which("wsl") or _wsl("--status", timeout=SHORT_TIMEOUT)[0]:
        say("WSL is not installed. It needs an administrator and a restart, so neither is done here: run "
            "`wsl --install --no-distribution` in an administrator's terminal, restart, and run this again")
        return 1
    try:
        kept = setting()
    except NoSide:
        kept = None
    distribution = kept["distribution"] if kept else RELEASE
    if distribution not in _wsl("--list", "--quiet", timeout=SHORT_TIMEOUT)[1].split():
        distribution = RELEASE
    if distribution not in _wsl("--list", "--quiet", timeout=SHORT_TIMEOUT)[1].split():
        say(f"installing {distribution}")
        if _wsl("--install", distribution, "--version", "2", "--no-launch", shown=True)[0]:
            say(f"{distribution} was not installed; run this again once what is said above is mended")
            return 1
    say(f"completing {distribution}")
    asked = [word for pair in PACKAGES.items() for word in pair]
    code, said = _wsl(
        "-d",
        distribution,
        "-u",
        "root",
        "--cd",
        "/",
        "--exec",
        "sh",
        "-s",
        "--",
        *asked,
        "--",
        USER,
        given=PREPARE.encode())
    if code or not said.split():
        say(f"{distribution} could not be completed; run this again once what is said above is mended")
        return 1
    named = {"distribution": distribution, "user": default_user(distribution) or said.split()[-1]}
    code, said = _wsl(
        "-d",
        distribution,
        "-u",
        named["user"],
        "--cd",
        "/",
        "--exec",
        "sh",
        "-s",
        "--",
        pinned(),
        UV,
        given=PYTHON.encode())
    if code:
        say(f"{distribution} has no Python {pinned()} yet; run this again once what is said above is mended")
        return 1
    try:
        opened(named, ROOT, "none")
    except NoSide as why:
        say(f"not ready: {why}")
        return 1
    if kept != named:
        _write(settings_path(), named)
    say(f"the suites run in {distribution} as {named['user']}, with {said.strip()}; {settings_path()} says so, and "
        f"removing that file puts them back on Windows")
    return 0


def status():
    """Say which side this machine's suites run on; 0 where that is a distribution that is ready."""
    try:
        named = setting() if WINDOWS else None
        if named is None:
            say("this machine names no distribution, so its suites run where they are started")
            return 1
        opened(named, ROOT, "none")
    except NoSide as why:
        say(f"the suites run on Windows: {why}")
        return 1
    say(f"the suites run in {named['distribution']}")
    return 0


def main(argv):
    commands = {"setup": setup, "status": status, "sweep": lambda: sweep() and 0, "receive": receive}
    if len(argv) == 4 and argv[1] == "forget":
        return forget(*argv[2:]) or 0
    if len(argv) != 2 or argv[1] not in commands:
        print("usage: suite_side.py setup | status | sweep", file=sys.stderr)
        return 2
    try:
        return commands[argv[1]]() or 0
    except NoSide as why:
        say(why)
        return 1


if __name__ == "__main__":
    with contextlib.suppress(AttributeError):
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main(sys.argv))
