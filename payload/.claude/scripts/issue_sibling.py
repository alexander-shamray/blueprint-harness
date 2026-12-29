"""File one defect once, in the sibling repository whose code it is; gh-issue-sibling.sh is its entry point.

Exit 2: refused; 3: a read failed; 5: the text names a private target; 75: GitHub's hourly limit refused a call; each
with nothing published. 1: GitHub's answer is not known, so look there first. Why: docs/harness-boundaries.md, *Grant inventory and push helpers*."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import issue_filing
import private_names
from dispatch_board import CHILD_TIMEOUT, Refusal, _number, _read, git_bash, main_checkout, one_line, run_bounded

ROOT = Path(__file__).resolve().parents[2]
USAGE = ("usage: gh-issue-sibling.sh <repository> <security|bug|test-gap|enhancement> <critical|high|medium|low> "
         "<harness|code|documentation|harness,test|code,test> <file> <symbol> "
         "< title, blank line, body ending in the trailer")
# The one list of siblings, in the main checkout of the harness, which no branch under work edits.
LISTED = Path("blueprint-harness") / ".harness" / "conduct.json"
SLUG = re.compile(r"[A-Za-z0-9][\w-]*/[A-Za-z0-9][\w.-]*", re.ASCII)
FILE = re.compile(r"[\w.@+-]+(?:/[\w.@+-]+)*", re.ASCII)
SYMBOL_CAP = 200
# gh-issue-create.sh's closed sets and the last lines of its two routes, held here as well: a comment never reaches it.
SETS = {
    "kind": ("security", "bug", "test-gap", "enhancement"),
    "severity": ("critical", "high", "medium", "low"),
    "area": ("harness", "code", "documentation", "harness,test", "code,test")}
TRAILERS = {
    "hand": "Filed by hand rather than by a sweep: no second auditor verified it at filing.",
    "request": "Filed by hand as a requested change, not a finding: nothing was verified at filing."}
LIMIT = 1000
# Each holds many defects by design, so a comment there would bury this one.
COLLECTIONS = ("low findings batch", "low findings left by ", "flaky tests tracker", "red main tracker")


class Stop(Exception):
    """An end with a reason, under the exit code that says what reached GitHub."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


def _bash(script, *args, stdin=b"", unanswered=3):
    """(code, stdout, stderr) of `script` under Git's bash, where the tests' `gh` is found as well as the real one."""
    try:
        code, out, err = run_bounded(
            [git_bash(), "-c", script, "issue_sibling", *args],
            ROOT,
            CHILD_TIMEOUT,
            stdin=stdin)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Stop(unanswered, f"{args[0]} {args[1]} did not answer: {type(error).__name__}") from None
    return code, out.decode("utf-8", errors="replace"), one_line(err.decode("utf-8", errors="replace"))


def _gh(*args, **options):
    return _bash('exec gh "$@"', *args, **options)


def _config_slug(checkout):
    config = checkout / ".harness" / "config.json"
    try:
        slug = json.loads(_read(config))["repo"]
    except (OSError, ValueError, LookupError, TypeError) as error:
        raise Stop(3, f"{config} names no repository: {error}") from None
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        raise Stop(3, f"{config} names no repository")
    return slug


def _private(parent):
    """The names in the owner's list of private targets, or none on a machine without one."""
    path = parent / private_names.LIST
    try:
        return {entry["repo"].rsplit("/", 1)[-1] for entry in json.loads(_read(path))}
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        raise Stop(3, f"could not read {path}: {type(error).__name__}") from None


def _is(slug, visibility):
    code, out, err = _gh("repo", "view", slug, "--json", "visibility", "--jq", ".visibility")
    if code:
        raise Stop(3, f"could not read {slug}'s visibility: {err}")
    return out.strip() == visibility


def sibling(name):
    """(checkout, slug) of the listed repository `name`, which a private target is only for another private one."""
    try:
        parent = main_checkout(ROOT).parent
        listed = json.loads(_read(parent / LISTED))["repos"]
    except (OSError, ValueError, LookupError, TypeError, Refusal) as error:
        raise Stop(3, f"could not read the siblings from {LISTED.as_posix()}: {error}") from None
    if not isinstance(listed, list) or name not in {*listed, *_private(parent)}:
        raise Stop(2, f"{one_line(name, 80)} is not a repository {LISTED.as_posix()} lists")
    slug, own = _config_slug(parent / name), _config_slug(ROOT)
    if slug.casefold() == own.casefold():
        raise Stop(2, f"{name} is this checkout's own repository: gh-issue-hand.sh files here")
    if slug.rsplit("/", 1)[-1].casefold() != name.casefold():
        raise Stop(2, f"the checkout {name} is of {slug}, not of a repository of that name")
    if not _is(slug, "PUBLIC") and not _is(own, "PRIVATE"):
        raise Stop(2, "a private target is not in reach from a public repository")
    return parent / name, slug


def names_file(text, path):
    """Whether `text` names the file `path`, whole or by the end of its path, as issues do: `payload/x/a.py` is named
    by `x/a.py` and by `a.py`, and not by `y/a.py`."""
    parts = path.split("/")
    for found in re.finditer(rf"(?<![\w.@+-]){re.escape(parts[-1])}(?![\w@+-]|\.\w)", text):
        start = found.start()
        while start and (text[start - 1] in "/.@+-_" or text[start - 1].isalnum()):
            start -= 1
        given = [part for part in text[start:found.end()].split("/") if part not in ("", ".")]
        shared = min(len(given), len(parts))
        if given[-shared:] == parts[-shared:]:
            return True
    return False


def names_symbol(text, symbol):
    return re.search(rf"(?<!\w){re.escape(symbol)}(?!\w)", text) is not None


def _flat(text):
    return " ".join(text.split())


def tracked(slug, text, path, symbol):
    """The oldest open issue of `slug` that tracks this defect, as GitHub gives it, or None. Only the owner's counts:
    a stranger's, under a title or a symbol they guessed, would swallow the finding."""
    code, out, err = _gh(
        "issue",
        "list",
        "--repo",
        slug,
        "--state",
        "open",
        "--limit",
        str(LIMIT),
        "--json",
        "number,author,title,body,labels,url")
    try:
        issues = json.loads(out) if not code else None
        if issues is None or len(issues) >= LIMIT:
            raise Stop(3, f"could not search {slug}'s open issues: {err or f'{LIMIT} or more are open'}")
        owner, title, found = slug.split("/")[0].casefold(), _flat(issue_filing.title(text)).casefold(), []
        for issue in issues:
            author, theirs = (issue["author"] or {}).get("login") or "", _flat(issue["title"])
            if author.casefold() != owner or theirs.casefold().startswith(COLLECTIONS) \
                    or any(label["name"].casefold() == "tracking" for label in issue["labels"]):
                continue
            whole = _flat(f"{issue['title']} {issue['body']}")
            if theirs.casefold() == title or names_file(whole, path) and names_symbol(whole, symbol):
                found.append(issue)
        return min(found, key=lambda issue: issue["number"], default=None)
    except (ValueError, LookupError, TypeError, AttributeError):
        raise Stop(3, f"could not read {slug}'s open issues") from None


def _refuse_private_names(slug, text):
    # One further try of a dropped read, since the shell's own pauses outlast CHILD_TIMEOUT.
    code, _, err = _bash(
        ': "${GH_READ_PAUSES=10}"; . "$1/private-names.sh" && refuse_private_names "$2" "$(cat)"',
        (ROOT / ".claude" / "scripts").as_posix(),
        slug,
        stdin=text.encode("utf-8"))
    if code:
        raise Stop(5 if code == 5 else 3, err)


def _checked(text, route):
    """`text` in the shape gh-issue-create.sh holds a filing to."""
    lines = [line.rstrip("\r") for line in text.split("\n")]
    if len(lines) < 3 or not lines[0].strip() or lines[0].startswith("#") or lines[1]:
        raise Stop(2, "stdin is not a title, a blank line and a body")
    if next(line for line in reversed(lines) if line.strip()) != TRAILERS[route]:
        raise Stop(2, f"the body does not end with the {route} route's trailer line")


def file_there(name, kind, severity, area, path, symbol, text):
    """The two lines that say what became of the defect; `kind`, `severity` and `area` are gh-issue-create.sh's."""
    for word, value in (("kind", kind), ("severity", severity), ("area", area)):
        if value not in SETS[word]:
            raise Stop(2, f"{word} is not one of {' '.join(SETS[word])}: {one_line(value, 80)}")
    symbol, route = _flat(symbol), "request" if kind == "enhancement" else "hand"
    if not FILE.fullmatch(path) or {".", ".."} & set(path.split("/")):
        raise Stop(2, f"not a path from the sibling's root: {one_line(path, 80)}")
    if not symbol or len(symbol) > SYMBOL_CAP:
        raise Stop(2, f"the symbol is empty or over {SYMBOL_CAP} characters")
    _checked(text, route)
    # What the next search finds the issue by, so a text that leaves either out would be filed again.
    if not names_file(_flat(text), path) or not names_symbol(_flat(text), symbol):
        raise Stop(2, f"the text does not name both {path} and {symbol}")
    checkout, slug = sibling(name)
    _refuse_private_names(slug, text)
    issue = tracked(slug, text, path, symbol)
    if issue is None:
        try:
            number, url = issue_filing.create(checkout, slug, text, kind, severity, area, route)
        except issue_filing.NotFiled as why:
            raise Stop(why.code, str(why)) from None
        except Refusal as why:
            raise Stop(1, str(why)) from None
        done = "filed"
    else:
        number, url, done = issue["number"], issue["url"], "already filed as"
        if not _number(number):
            raise Stop(3, f"could not read {slug}'s open issues")
        whole = f"{issue['title']}\n\n{issue['body']}"
        if issue_filing.digest(whole) != issue_filing.digest(text):
            code, _, err = _gh(
                "issue",
                "comment",
                str(number),
                "--repo",
                slug,
                "--body-file",
                "-",
                stdin=text.encode("utf-8"),
                unanswered=1)
            if code:
                raise Stop(1, f"the comment on {name}#{number} did not end well, so look there first: {err}")
            done = "commented on"
    return [
        f"{done} {name}#{number} {url}",
        f'in the result\'s filed: "{name}#{number}"; an issue here for what is left here says: '
        f"Depends on {slug}#{number}"]


def main(argv):
    # The entry point's, which kept the arguments from conversion; the helpers run from here choose their own.
    os.environ.pop("MSYS2_ARG_CONV_EXCL", None)
    if len(argv) != 6:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        text = sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError:
        print("refused: stdin is not UTF-8", file=sys.stderr)
        return 2
    try:
        lines = file_there(*argv, text)
    except Stop as why:
        print(f"refused: {why}" if why.code == 2 else str(why), file=sys.stderr)
        return why.code
    except Refusal as why:
        print(str(why), file=sys.stderr)
        return 3
    sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
