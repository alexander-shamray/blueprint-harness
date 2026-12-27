"""Refuse a pull request description whose Class and Touch set rows are not the live one's, but for a widening.

Once the pull request is open the Class row is final and the Touch set row only widens: every earlier token kept as it
was, and each one added after them with its `(added: why)` reason (`.claude/commands/pr.md`, *The class and the
touch set*). Run as `pr_body_rows.py <live> <new>`: exit 0 where the rows agree or the new one widens, 1 otherwise."""

import re
import sys
from pathlib import Path

# What may sit before a row's first cell, then that cell, to the first pipe no backslash escapes.
LABEL = re.compile(r"^\s*(?:(?:>|[-+*]|\d{1,9}[.)])\s*)*\|?((?:[^|\\]|\\.)*)\|")
# An autolink such as `<Class:>` keeps what it shows, its one group; every other markup shows nothing.
MARKUP = re.compile(r"<!--.*?-->|<([A-Za-z][^\s<>]*[:@][^\s<>]*)>|<[^>]*>|\]\([^)]*\)|\]\[[^\]]*\]")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# The one spelling a widening may start from and keep, pr-locality.sh's `touch_at`: a look-alike only ever equals.
TOUCH_ROW = re.compile(r"^\| *Touch set *\|")
CLOSING = re.compile(r"\s*\|\s*$")
# What a widening appends to the row's one cell: each token in backticks with its reason, in the grammar pr-locality.sh
# reads, no backtick, parenthesis or pipe inside it.
ADDED = re.compile(r"(?:\s*,\s*`[^`|]+`\s+\(added:[^`()|]*[^`()|\s][^`()|]*\))+")


def is_row(line):
    """Whether the line could show as either row, marked up or in look-alike letters, as pr-locality.sh reads one.

    A row respelled is then a row changed, and one added in another spelling is seen."""
    found = LABEL.match(line)
    if not found:
        return False
    for label in (found[1], MARKUP.sub(r"\1", found[1])):
        letters = re.sub(r"[^a-z0-9]", "", label.lower()).translate(str.maketrans("i10", "llo"))
        if letters in ("class", "touchset"):
            return True
    return False


def rows(body):
    """The rows outside a fenced block, where one is an example, so a row moved into a fence reads as dropped."""
    found, fence = [], ""
    for line in re.split(r"\r\n|\r|\n", body):
        run = FENCE.match(line)
        if fence:
            if run and run[1].startswith(fence) and not run[2].strip(" \t"):
                fence = ""
        elif run and not (run[1][0] == "`" and "`" in run[2]):
            fence = run[1]
        elif is_row(line):
            found.append(line.rstrip())
    return found


def widens(live, new):
    """Whether `new` is the Touch set row `live` with tokens added after its last, each with its reason.

    Only appended, so every earlier token stays as it was: a token dropped, reordered or respelled is a row narrowed
    or changed, and neither is a widening."""
    closing = CLOSING.search(live)
    if not (TOUCH_ROW.match(live) and TOUCH_ROW.match(new) and closing and new.startswith(live[:closing.start()])):
        return False
    rest = new[closing.start():]
    end = CLOSING.search(rest)
    return end is not None and ADDED.fullmatch(rest[:end.start()]) is not None


def main(argv):
    live, new = (rows(Path(name).read_bytes().decode("utf-8")) for name in argv)
    if len(live) == len(new) and all(old == now or widens(old, now) for old, now in zip(live, new)):
        return 0
    print(
        "once the pull request is open the Class row is final and the Touch set row only widens, every earlier token "
        "kept and each added one after them with its (added: why) reason; the live description has:",
        file=sys.stderr)
    for line in live or ["neither row"]:
        print(f"  {line}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
