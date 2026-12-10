"""The paths of a review round's brief, checked before `/ship` step 5 spawns the reviewer, and its bar written.

`review_brief.py <diff> <bar> [<impact>] [<locality>]` prints each path as the brief names it; 1 names every fault to
mend. `review_brief.py bar <out>` writes origin/main's bar to a .md directly under artifacts/review/ and prints it. 2 is
a bad argument or an `origin/main` it could not read (docs/harness-boundaries.md)."""

import argparse
import os
import sys
from pathlib import Path

import sync_pr

BAR = "docs/harness/working-rules.md"
BESIDE = (".impact", ".locality")


def placed(raw):
    """The path `raw` names and why the reviewer could not read it there, or None."""
    path = Path(raw)
    path = path if path.is_absolute() else sync_pr.ROOT / path
    if path.resolve().parent != (sync_pr.ROOT / sync_pr.REVIEW_DIR).resolve():
        return path, f"not directly under this checkout's {sync_pr.REVIEW_DIR}/"
    if os.path.islink(path):
        return path, "a link"
    if not path.is_file():
        return path, "no such file"
    return path, None


def faults(diff, bar, beside):
    """The brief's paths in order, and one line for each fault in them."""
    link = sync_pr.linked_below(sync_pr.ROOT, sync_pr.REVIEW_DIR)
    if link is not None:
        return [], [f"{link}: a link, so what is under it is not this checkout's"]
    paths, found = [], []
    for index, (raw, suffixes) in enumerate([(diff, (".diff",)), (bar, (".md",)), *((each, BESIDE) for each in beside)]):
        path, fault = placed(raw)
        if fault is None and path.suffix not in suffixes:
            fault = f"not a {' or '.join(suffixes)} file"
        # An empty verdict is a check the reviewer skips; an empty diff or bar is a round that reads nothing.
        if fault is None and index < 2:
            text = sync_pr._text(path.read_bytes()).strip()
            if not text:
                fault = "empty"
            elif index == 1 and text != sync_pr.read(["git", "show", f"{sync_pr.MAIN}:{BAR}"]).strip():
                fault = f"not origin/main's {BAR}"
        paths.append(path)
        if fault is not None:
            found.append(f"{raw}: {fault}")
    return paths, found


def write_bar(raw):
    """Write origin/main's bar to `raw`, refused unless it is a .md directly under artifacts/review, and return it."""
    link = sync_pr.linked_below(sync_pr.ROOT, sync_pr.REVIEW_DIR)
    if link is not None:
        raise sync_pr.Refusal(f"{link}: a link, so what is under it is not this checkout's")
    path = Path(raw)
    path = path if path.is_absolute() else sync_pr.ROOT / path
    if path.suffix != ".md" or path.resolve().parent != (sync_pr.ROOT / sync_pr.REVIEW_DIR).resolve():
        raise sync_pr.Refusal(f"{raw}: not a .md file directly under this checkout's {sync_pr.REVIEW_DIR}/")
    if os.path.islink(path):
        raise sync_pr.Refusal(f"{raw}: a link")
    text = sync_pr.read(["git", "show", f"{sync_pr.MAIN}:{BAR}"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["bar"]:
        writer = argparse.ArgumentParser(prog="review_brief.py bar", description="Write origin/main's bar.")
        writer.add_argument("out")
        out = writer.parse_args(argv[1:]).out
        try:
            print(write_bar(out).resolve().as_posix())
        except (sync_pr.Refusal, OSError) as error:
            print(f"review_brief.py: {error}", file=sys.stderr)
            return 2
        return 0
    parser = argparse.ArgumentParser(prog="review_brief.py", description=__doc__.split("\n", 1)[0])
    parser.add_argument("diff")
    parser.add_argument("bar")
    parser.add_argument("beside", nargs="*", help="the round's .impact and .locality files, where it has them")
    args = parser.parse_args(argv)
    try:
        paths, found = faults(args.diff, args.bar, args.beside)
    except (sync_pr.Refusal, OSError) as error:
        print(f"review_brief.py: {error}", file=sys.stderr)
        return 2
    if found:
        print("\n".join(found), file=sys.stderr)
        return 1
    print("\n".join(path.resolve().as_posix() for path in paths))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
