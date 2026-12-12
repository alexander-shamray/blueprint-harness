"""What a text for a public repository may not name. `repos <root>` prints the repository each config under <root>
names; `check <root> <repo>...` refuses stdin, exit 5, naming one of those repositories or a word under its `own_words`;
`hash <word>` prints that list's digest, so a config copied by mistake spells no word; the harness's copies under
`targets/` leave the list out. Exit 2: usage; 3: a config unreadable. Why: docs/harness/working-rules.md, *Issues and
the task list*."""

import hashlib
import json
import re
import sys
from pathlib import Path

WORD = re.compile(r"\w+")
DIGEST = re.compile(r"[0-9a-f]{64}")
ADVICE = 'an issue, comment or batch item in a public repository names none: write "a private target"'


def word_hash(word: str) -> str:
    return hashlib.sha256(word.casefold().encode("utf-8")).hexdigest()


def configs(root: Path) -> list[Path]:
    own = root / ".harness" / "config.json"
    return ([own] if own.is_file() else []) + sorted((root / "targets").glob("*.config.json"))


def load(path: Path) -> tuple[str, set[str]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    repo, words = raw["repo"], raw.get("own_words", [])
    if not isinstance(repo, str) or not isinstance(words, list) or not all(
            isinstance(w, str) and DIGEST.fullmatch(w) for w in words):
        raise ValueError("'repo' must be a string and 'own_words' a list of sha256 hex digests")
    return repo, set(words)


def named(text: str, repo: str, words: set[str]) -> str | None:
    """The first spelling of `repo` or of one of its words in `text`, or None; a hyphen joins a name, as in repos.
    The harness's own path to the config's copy, `targets/<name>.config.json`, is a `file:line`, not a naming."""
    for name in (repo, repo.rsplit("/", 1)[-1]):
        for found in re.finditer(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text, re.IGNORECASE):
            start, end = found.span()
            path = text[max(0, start - 8):start].lower() == "targets/" and text[end:end + 12] == ".config.json"
            if not path:
                return found.group(0)
    return next((w for w in WORD.findall(text) if word_hash(w) in words), None)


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
    loaded = []
    for path in configs(Path(argv[1])):
        try:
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
