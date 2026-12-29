"""What a text for a public repository may not name. `repos <root>` prints the repository each config of <root> names,
and each private target of the owner's list beside the checkouts; `check <root> <repo>...` refuses stdin, exit 5, naming
one of those repositories or a word under its `own_words`; `hash <word>` prints that list's digest, so a config copied
by mistake spells no word. Exit 2: usage; 3: a config or the list unreadable. Why: docs/harness/working-rules.md,
*Issues and the task list*."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

WORD = re.compile(r"\w+")
# As WORD, and through the hyphens that join a repository's name.
JOINED = re.compile(r"[\w-]+")
PART = re.compile(r"[^\W\d_]+|\d+")
# How many parts of a compound identifier one name is looked for in.
PARTS = 8
DIGEST = re.compile(r"[0-9a-f]{64}")
# The private targets, which no file of the public harness names: `[{"repo": ..., "config": {...}}, ...]`, beside the
# main checkout. harness_sync/private.py owns its shape, and only the harness, which holds TARGETS, must find it.
LIST = Path(".private") / "harness-targets.json"
TARGETS = "targets.json"
ADVICE = 'nothing published in a public repository names one: write "a private target"'


def word_hash(word: str) -> str:
    return hashlib.sha256(word.casefold().encode("utf-8")).hexdigest()


def configs(root: Path) -> list[Path]:
    own = root / ".harness" / "config.json"
    return ([own] if own.is_file() else []) + sorted((root / "targets").glob("*.config.json"))


def listed(root: Path) -> Path | None:
    """The owner's list, or None in a repository other than the harness on a machine that holds none."""
    done = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False)
    main = Path(done.stdout.strip()).parent if done.returncode == 0 else root.resolve()
    path = main.parent / LIST
    return path if path.is_file() or (root / TARGETS).is_file() else None


def load(path: Path) -> tuple[str, set[str]]:
    return names(json.loads(path.read_text(encoding="utf-8")))


def names(raw: dict) -> tuple[str, set[str]]:
    repo, words = raw["repo"], raw.get("own_words", [])
    if not isinstance(repo, str) or not isinstance(words, list) or not all(
            isinstance(w, str) and DIGEST.fullmatch(w) for w in words):
        raise ValueError("'repo' must be a string and 'own_words' a list of sha256 hex digests")
    return repo, set(words)


def _parts(token: str) -> list[tuple[int, int]]:
    """Where each part of a compound identifier lies: parted at `_`, `-`, a change of case and one between a letter and
    a digit."""
    found = []
    for run in PART.finditer(token):
        start = run.start()
        for at in range(start + 1, run.end()):
            # `HTTPServer` parts before its last capital.
            if token[at].isupper() and (not token[at - 1].isupper() or token[at + 1:run.end()][:1].islower()):
                found.append((start, at))
                start = at
        found.append((start, run.end()))
    return found


def _spellings(token: str):
    """(start, end, forms) of each run of neighbouring parts, `forms` it as written and as one word, each with and
    without a plural's ending."""
    parts = _parts(token)
    for first, (start, _) in enumerate(parts):
        for _, end in parts[first:first + PARTS]:
            forms = {token[start:end], "".join(PART.findall(token[start:end]))}
            yield start, end, forms | {form[:-len(s)] for form in forms for s in ("s", "es", "S", "ES") if form.endswith(s)}


def named(text: str, repo: str, words: set[str]) -> str | None:
    """The first spelling of `repo` or of one of its words in `text`, or None; a hyphen joins a name, as in repos. Each is
    looked for inside a compound identifier too, in any case and in the plural, never inside a longer word."""
    for name in (repo, repo.rsplit("/", 1)[-1]):
        found = re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text, re.IGNORECASE)
        if found:
            return found.group(0)
    whole = next((w for w in WORD.findall(text) if word_hash(w) in words), None)
    if whole:
        return whole
    name = "".join(PART.findall(repo.rsplit("/", 1)[-1])).casefold()
    for token in dict.fromkeys(JOINED.findall(text)):
        for start, end, forms in _spellings(token):
            joins = token[start - 1:start] == "-" or token[end:end + 1] == "-"
            if name and not joins and name in {form.casefold() for form in forms}:
                return token[start:end]
            if words and any(word_hash(form) in words for form in forms):
                return token[start:end]
    return None


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "hash":
        if not WORD.fullmatch(argv[1]):
            print(f"not one word: {argv[1]!r}", file=sys.stderr)
            return 2
        print(word_hash(argv[1]))
        return 0
    if len(argv) < 2 or argv[0] not in ("repos", "check") or (argv[0] == "repos" and len(argv) != 2):
        print("usage: private_names.py repos <root> | check <root> <repo>... < text | hash <word>", file=sys.stderr)
        return 2
    root, loaded = Path(argv[1]), []
    if not root.is_dir():  # a path Git Bash did not convert finds no config, which would read as no private target
        print(f"cannot read {root}: no such directory", file=sys.stderr)
        return 3
    private_list = listed(root)
    for path in [*configs(root), *([private_list] if private_list else [])]:
        try:
            if path == private_list:
                loaded += [names(entry["config"]) for entry in json.loads(path.read_text(encoding="utf-8"))]
            else:
                loaded.append(load(path))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"cannot read {path}: {exc}", file=sys.stderr)
            return 3
    if argv[0] == "repos":
        print("\n".join(dict.fromkeys(repo for repo, _ in loaded)))
        return 0
    text = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    private = set(argv[2:])
    for repo, words in loaded:
        hit = named(text, repo, words) if repo in private else None
        if hit:
            print(f'refused: the text names "{hit}", which is a private target\'s; {ADVICE}', file=sys.stderr)
            return 5
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
