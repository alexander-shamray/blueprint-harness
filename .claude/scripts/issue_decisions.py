"""The owner's answers to /dispatch's interview, written into an issue and acted on.

`record` appends a dated answer under `## Owner decisions`, `--holds` one that frees no row, `unblock` drops `question`
or `paused`, `close` comments and closes, `--done` as completed, `comment` only comments; a retried `close` comments
twice. Exit 2: refused, as a text naming a private target is; 3: `gh` failed; 4: `tasks sync` left a row."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import gh_limit

# The checkout this file is in, never a caller's path: a run is resolved under it as dispatch_run's run_dir does.
ROOT = Path(__file__).resolve().parents[2]
RUN_NAME = re.compile(r"\d{8}-\d{6}")
HEADING = "## Owner decisions"
# The last line harness_sync/pr.py writes in a sync pull request's body, which sync_pr.py knows one by;
# harness_sync/tests/test_sync_pr_constants.py holds the two equal.
FOOTER = "Opened by the blueprint-harness sync workflow"
FOOTER_LINE = re.compile(re.escape(FOOTER) + r"(?:, in run https://\S+)?\.")
PART_LIMIT = 500
# A close comment says why no work is needed: a few answers' worth, never a pasted file.
COMMENT_LIMIT = 4 * PART_LIMIT
LABELS = ("question", "paused")
# The mark stands before "Q: ", where no question's or answer's text can reach it.
HOLDS = " (holds)"
ENTRY_RE = re.compile(
    r"- \d{4}-\d{2}-\d{2}(?P<holds> \(holds\))?: Q: (?P<question>[^\r\n#][^\r\n]{0,%d})"
    r" A: (?P<answer>[^\r\n#][^\r\n]{0,%d})"
    % (PART_LIMIT - 1, PART_LIMIT - 1)
)
ANY_HEADING = re.compile(r"#{1,6}\s")
# A CommonMark fence opener or closer: a `# line` between two is code, not the heading that ends the section.
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


class Refusal(Exception):
    pass


# Each child's bound, a copy of dispatch_board.py's CHILD_TIMEOUT held to it by a test: a stalled call otherwise
# blocks until the Bash tool kills the helper, and the message saying which step landed is never printed. It ends
# the direct child only; a Windows gh.cmd or shim's own child can still hold the pipes (pitfalls.md).
CHILD_TIMEOUT = 120


class GhFailure(Exception):
    pass


def part(name, text):
    text = text.strip()
    if not text:
        raise Refusal(f"the {name} is empty")
    if "\n" in text or "\r" in text:
        raise Refusal(f"the {name} is more than one line")
    if text.startswith("#"):
        raise Refusal(f"the {name} opens with #, which would read as a heading")
    if len(text) > PART_LIMIT:
        raise Refusal(f"the {name} is over {PART_LIMIT} characters")
    # Read as the entry holds it, between "Q: " and " A: ", so a question opening or closing on the marker counts.
    if name == "question" and " A: " in f" {text} ":
        raise Refusal("the question holds 'A: ', which a later split would read as the answer")
    return text


def entry(day, question, answer, holds=False):
    line = f"- {day.isoformat()}{HOLDS if holds else ''}: Q: {part('question', question)} A: {part('answer', answer)}"
    if not ENTRY_RE.fullmatch(line):
        raise Refusal("the entry does not have the shape - <date>[ (holds)]: Q: <question> A: <answer>")
    return line


def fenced(lines):
    """The indexes of the lines a CommonMark fence holds, closer included, and where one left open starts, or None."""
    inside, fence, opened = set(), "", None
    for i, text in enumerate(lines):
        mark = FENCE.match(text)
        if fence:
            inside.add(i)
            # A closer is the opener's character, at least as long, with nothing but spaces after it.
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) \
                    and not text[mark.end():].strip():
                fence = ""
        # A backtick run whose info string holds a backtick is inline code, not an opener.
        elif mark and not (mark.group(1)[0] == "`" and "`" in text[mark.end():]):
            inside.add(i)
            fence, opened = mark.group(1), i
    return inside, opened if fence else None


def entries(body):
    """The decision entries the one `## Owner decisions` section holds outside a fence: an entry-shaped line anywhere
    else is the author's text, and a body holding the heading twice holds none, as `append_decision` refuses it."""
    lines = [text.rstrip("\r") for text in body.split("\n")]
    code = fenced(lines)[0]
    at = [i for i, text in enumerate(lines) if text == HEADING and i not in code]
    if len(at) != 1:
        return []
    end = next((i for i in range(at[0] + 1, len(lines)) if i not in code and ANY_HEADING.match(lines[i])), len(lines))
    return [lines[i].strip() for i in range(at[0] + 1, end) if i not in code and ENTRY_RE.fullmatch(lines[i].strip())]


def holds(line):
    """Whether an entry `entries` gave is marked as one that keeps its row the owner's."""
    return ENTRY_RE.fullmatch(line)["holds"] is not None


def append_decision(body, line):
    # The body is the issue author's text: only heading and fence lines are read, to place the entry.
    crlf = "\r\n" in body
    eol = "\r" if crlf else ""
    lines = body.split("\n")
    code, unclosed = fenced(lines)
    at = [i for i, text in enumerate(lines) if text.rstrip("\r") == HEADING and i not in code]
    if len(at) > 1:
        raise Refusal(f"the issue body holds {HEADING!r} {len(at)} times")
    if not body.strip():
        # Nothing to separate the section from, so it opens the body rather than following blank lines.
        return f"{HEADING}\n\n{line}\n"
    # An entry written after an unclosed fence's opener would be code, and no decision would be read from it.
    inside = Refusal("the issue body ends inside a fence, so an entry written there would be code")
    if not at:
        if unclosed is not None:
            raise inside
        return body.rstrip("\r\n") + f"{eol}\n{eol}\n{HEADING}{eol}\n{eol}\n{line}{eol}\n"
    start = at[0]
    end = next((i for i in range(start + 1, len(lines)) if i not in code and ANY_HEADING.match(lines[i])), len(lines))
    last = start
    for i in range(start + 1, end):
        # A sync's footer below the section is not its text: an entry written after it would end the body instead.
        if lines[i].strip() and not FOOTER_LINE.fullmatch(lines[i].strip()):
            last = i
    if unclosed is not None and last >= unclosed:
        raise inside
    if last == start:
        lines[start + 1:start + 1] = [eol, line + eol]
    else:
        lines.insert(last + 1, line + eol)
    return "\n".join(lines)


def unblock_label(label):
    if label not in LABELS:
        raise Refusal(f"label {label!r} is not one of {', '.join(LABELS)}")
    return label


def issue_number(text):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
        raise Refusal(f"issue {text!r} is not a number")
    return text


def run_directory(run):
    """artifacts/dispatch/<run> under ROOT, refused unless the name is a run's and `start` opened it."""
    if not isinstance(run, str) or not RUN_NAME.fullmatch(run):
        raise Refusal(f"run name {run!r} is not a yyyymmdd-hhmmss timestamp")
    directory = ROOT / "artifacts" / "dispatch" / run
    link = linked_below(ROOT, Path("artifacts") / "dispatch" / run)
    if link is not None:
        raise Refusal(f"the run's directory is read only where no part of it is a link, and {link} is one")
    if not (directory / "state.json").is_file():
        raise Refusal(f"{directory / 'state.json'} is missing; the run was never started")
    return directory


def linked_below(root, relative):
    """The first directory of `relative` under `root`, itself included, that is a symlink or a junction, or None.

    Resolving both sides of a containment check follows such a link, so a linked artifacts/ would move the boundary
    the check holds; this is asked of each part before the check is trusted."""
    path = Path(root)
    for part in Path(relative).parts:
        path = path / part
        if os.path.islink(path) or getattr(os.path, "isjunction", lambda _: False)(path):
            return path
    return None


def run_file(path, directory, option, limit):
    """A file under the run's directory, read once and at most `limit` characters, as UTF-8 text."""
    real, base = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(directory))
    try:
        inside = real != base and os.path.commonpath([real, base]) == base
    except ValueError:
        # Windows' commonpath refuses two drives, which are never one inside the other.
        inside = False
    if not inside:
        raise Refusal(f"{option} {path} is not under the run's directory {directory}")
    try:
        size = os.path.getsize(real)
    except OSError as error:
        raise Refusal(f"cannot read {path}: {error}")
    # Bytes first, so an oversized file is refused before it is read; a character is at most four bytes.
    if size > 4 * limit:
        raise Refusal(f"{option} {path} is over {limit} characters")
    try:
        text = Path(real).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(f"cannot read {path} as UTF-8: {error}")
    if len(text) > limit:
        raise Refusal(f"{option} {path} is over {limit} characters")
    return text


def comment_text(path, directory):
    """The close comment, refused unless it is a file the run wrote under its own directory and of an answer's size."""
    text = run_file(path, directory, "--comment-file", COMMENT_LIMIT)
    if not text.strip():
        raise Refusal("the comment is empty")
    if len(text) > COMMENT_LIMIT:
        raise Refusal(f"the comment is over {COMMENT_LIMIT} characters")
    return text


def path_which(name):
    """The first executable `name` on PATH, never one in the current directory, or None.

    shutil.which looks in the current directory first on Windows, where a merged change could plant gh.cmd. Copied
    from dispatch_board, which this helper loads only to judge a text's names."""
    here = os.path.normcase(os.path.realpath(os.getcwd()))
    if os.name == "nt":
        exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if e]
        names = [name] if os.path.splitext(name)[1].upper() in (e.upper() for e in exts) else [name + e for e in exts]
    else:
        names = [name]
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        # A relative entry resolves against the working directory, which the checkout controls.
        if not os.path.isabs(directory) or os.path.normcase(os.path.realpath(directory)) == here:
            continue
        for candidate in names:
            path = os.path.join(directory, candidate)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                real = os.path.normcase(os.path.realpath(path))
                if real != here and not real.startswith(os.path.join(here, "")):
                    return path
    return None


def gh(*args, stdin=None):
    exe = path_which("gh")
    if exe is None:
        raise GhFailure("gh is not on PATH")
    try:
        done = subprocess.run(
            [exe, *args],
            input=stdin,
            capture_output=True,
            timeout=CHILD_TIMEOUT,
            env={**os.environ, "GH_DEBUG": "api"})
    except OSError as error:
        raise GhFailure(f"gh {' '.join(args[:2])} could not start: {error}")
    except subprocess.TimeoutExpired:
        raise GhFailure(f"gh {' '.join(args[:2])} did not answer within {CHILD_TIMEOUT} s") from None
    code, out, err = gh_limit.answered(done.returncode, done.stdout, done.stderr)
    if code != 0:
        raise GhFailure(f"gh {' '.join(args[:2])} exited {code}: {err.decode('utf-8', errors='replace').strip()}")
    return out.decode("utf-8", errors="replace")


def repository():
    name = gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
        raise GhFailure(f"gh repo view answered {name!r}")
    return name


def refuse_private_names(repo, text):
    """Refuse `text` where it names a private target and `repo` is not private, as a sibling's filing is refused."""
    # Loaded here alone: issue_sibling loads the dispatcher, which this module otherwise starts only as a child.
    import dispatch_board
    import issue_sibling
    try:
        issue_sibling._refuse_private_names(repo, text)
    except issue_sibling.Stop as stop:
        if stop.code == 5:
            raise Refusal(str(stop).removeprefix("refused: ")) from None
        raise GhFailure(f"the text was not judged for a private target's name: {stop}") from None
    except dispatch_board.Refusal as error:
        raise GhFailure(f"the text was not judged for a private target's name: {error}") from None


def sync_row(number):
    """Move or delete the issue's task-list row by its new state, through the helper that owns the list; the reason
    it did not, or None. A child, so the list keeps its one writer."""
    script = Path(__file__).with_name("dispatch_board.py")
    try:
        done = subprocess.run(
            [sys.executable, str(script), "tasks", "sync", number],
            cwd=ROOT,
            capture_output=True,
            timeout=CHILD_TIMEOUT)
    except OSError as error:
        return f"could not start: {error}"
    except subprocess.TimeoutExpired:
        return f"did not finish within {CHILD_TIMEOUT} s"
    if done.returncode == 0:
        return None
    return done.stderr.decode("utf-8", errors="replace").strip() or f"exited {done.returncode}"


class RowNotSynced(Exception):
    pass


def _synced(number):
    why = sync_row(number)
    if why is not None:
        raise RowNotSynced(f"#{number} changed on GitHub but its task-list row did not ({why}); run "
                           f"py -3.14 .claude/scripts/dispatch_board.py tasks sync {number}")


def record(number, question, answer, day, holds=False):
    line = entry(day, question, answer, holds)
    repo = repository()
    refuse_private_names(repo, line)
    view = gh("issue", "view", number, "--repo", repo, "--json", "body")
    try:
        body = json.loads(view)["body"]
    except (ValueError, KeyError, TypeError) as error:
        raise GhFailure(f"gh issue view answered no body: {error}")
    new_body = append_decision(body or "", line)
    gh("issue", "edit", number, "--repo", repo, "--body-file", "-", stdin=new_body.encode("utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="issue_decisions.py")
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("number")
    rec.add_argument("--question-file", required=True)
    rec.add_argument("--answer-file", required=True)
    rec.add_argument("--date")
    rec.add_argument("--holds", action="store_true", help="the answer keeps the row the owner's, so it frees nothing")
    rec.add_argument("--run", required=True)
    unb = sub.add_parser("unblock")
    unb.add_argument("number")
    unb.add_argument("label")
    for name in ("close", "comment"):
        clo = sub.add_parser(name)
        clo.add_argument("number")
        clo.add_argument("--comment-file", required=True)
        clo.add_argument("--run", required=True)
        if name == "close":
            clo.add_argument("--done", action="store_true", help="its work landed, so it closes as completed")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        if stop.code:
            # argparse has printed its usage; the prefix is what the runbook reads exit 2 by.
            print("refused: the command line does not match the usage above", file=sys.stderr)
        return 2 if stop.code else 0
    try:
        number = issue_number(args.number)
        if args.command == "record":
            try:
                day = date.fromisoformat(args.date) if args.date else date.today()
            except ValueError:
                raise Refusal(f"--date {args.date!r} is not an ISO date")
            directory = run_directory(args.run)
            # Both reach a public issue, so each is held to the run, as the close comment is.
            question = run_file(args.question_file, directory, "--question-file", COMMENT_LIMIT)
            answer = run_file(args.answer_file, directory, "--answer-file", COMMENT_LIMIT)
            record(number, question, answer, day, args.holds)
        elif args.command == "unblock":
            label = unblock_label(args.label)
            gh("issue", "edit", number, "--repo", repository(), "--remove-label", label)
            _synced(number)
        else:
            # The text checked here is the text posted: gh reopening the path could read a file swapped since.
            text = comment_text(args.comment_file, run_directory(args.run))
            repo = repository()
            refuse_private_names(repo, text)
            try:
                gh("issue", "comment", number, "--repo", repo, "--body-file", "-", stdin=text.encode("utf-8"))
            except GhFailure as failure:
                raise GhFailure(f"comment step failed, the issue is still open: {failure}")
            if args.command == "close":
                try:
                    gh(
                        "issue",
                        "close",
                        number,
                        "--repo",
                        repo,
                        "--reason",
                        "completed" if args.done else "not planned")
                except GhFailure as failure:
                    raise GhFailure(f"close step failed after the comment was posted; a retry posts a second: {failure}")
                _synced(number)
    except Refusal as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    except GhFailure as failure:
        print(f"gh failed: {failure}", file=sys.stderr)
        return 3
    except RowNotSynced as stale:
        print(f"row not synced: {stale}", file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
