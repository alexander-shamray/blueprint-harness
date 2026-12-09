"""Refuse a pull request description whose Class and Touch set rows are not the live one's.

Both rows are final once the pull request is open (`.claude/commands/pr.md`, *The class and the touch set*).
Run as `pr_body_rows.py <live> <new>`: exit 0 where the rows agree, 1 where they differ."""

import re
import sys
from pathlib import Path

# Any spelling GitHub could show as one of the rows, so a row respelled is a row changed and not a row gone unread.
ROW = re.compile(r"^[\s>|*_`-]*(?:class|touch\s+set)[\s*_`:]*\|", re.IGNORECASE)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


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
        elif ROW.match(line):
            found.append(line.rstrip())
    return found


def main(argv):
    live, new = (rows(Path(name).read_bytes().decode("utf-8")) for name in argv)
    if live == new:
        return 0
    print("the Class and Touch set rows are final once the pull request is open; the live description has:",
          file=sys.stderr)
    for line in live or ["neither row"]:
        print(f"  {line}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
