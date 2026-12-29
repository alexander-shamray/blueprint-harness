"""File one issue in the repository of a checkout, through that checkout's own gh-issue-create.sh.

issue_sibling.py calls it for an executor, and the harness's conductor for itself. It holds no rule about who may file,
how many or where: each caller brings its own. Why: docs/harness-boundaries.md, *Grant inventory and push helpers*.
"""

import hashlib
import json
import os
import re
import subprocess

import gh_limit
from dispatch_board import (
    CHILD_TIMEOUT,
    DISPATCHED,
    Refusal,
    _read,
    git_bash,
    helper,
    issues_from,
    one_line,
    owned_issues,
    run_bounded)

CREATE = "gh-issue-create.sh"
# The exits CREATE gives before it calls GitHub's create: its arguments or the text refused, a failed read, and a
# private target named; and the hourly limit's own, which it gives in place of any of them, or of the create's where
# GitHub refused that call, so nothing is filed then either.
NOTHING_FILED = (2, 3, 5, gh_limit.CODE)
FILED = re.compile(r"https://github\.com/(?P<slug>[\w.-]+/[\w.-]+)/issues/(?P<number>[1-9][0-9]*)", re.ASCII)


class NotFiled(Refusal):
    """The issue was refused before anything reached GitHub. Any other Refusal of `create` leaves that unknown.
    `code` is the exit CREATE gives for it: 2 for its arguments or the text, 3 for a failed read, 5 for a private name,
    gh_limit.CODE for a call GitHub's hourly limit refused."""

    def __init__(self, why, code=2):
        super().__init__(why)
        self.code = code


def title(text):
    """The first line of `text`, which CREATE files as the issue's title."""
    return text.split("\n", 1)[0].strip()


def digest(text):
    """What tells one text from another, its line ends and outer blanks aside."""
    return hashlib.sha256("\n".join(text.split("\r\n")).strip().encode("utf-8")).hexdigest()


def open_titled(root, text):
    """The number of the open issue of the repository at `root` with this text's title, or None. Only an issue the
    owner or an admitted workflow opened counts: a stranger's, under a title they guessed, would suppress the filing."""
    try:
        listed = issues_from(json.loads(helper(root, "gh-issue-list.sh")))
    except ValueError:
        raise Refusal("gh-issue-list.sh did not print JSON") from None
    wanted = one_line(title(text), 1000).casefold()
    same = [n for n, issue in listed.items() if issue.open and one_line(issue.title, 1000).casefold() == wanted]
    owned = owned_issues(root) if same else ()
    return min((number for number in same if number in owned), default=None)


def create(root, slug, text, kind, severity, area, route):
    """(number, url) of the issue filed in `slug`, the repository of the checkout at `root`. The text is bytes on
    stdin, so nothing in it is run, and CREATE holds the closed sets, the trailer and the refusal of a private name."""
    try:
        if "refuse_private_names" not in _read(root / ".claude" / "scripts" / CREATE):
            raise NotFiled(f"{slug}'s {CREATE} refuses no private name until a harness sync lands")
    except OSError as error:
        raise NotFiled(f"{slug}'s {CREATE} does not read: {error}", 3) from None
    argv = [git_bash(), f".claude/scripts/{CREATE}", kind, severity, area, route]
    try:
        # Marked as an executor's, so CREATE writes no task-list row: that is the caller's.
        code, out, err = run_bounded(
            argv,
            root,
            5 * CHILD_TIMEOUT,
            {**os.environ, DISPATCHED: "1"},
            text.encode("utf-8"))
    except OSError as error:
        raise NotFiled(f"{CREATE} did not start: {error}", 3) from None
    except subprocess.TimeoutExpired:
        raise Refusal(f"{CREATE} did not end, so whether {slug} has the issue is not known") from None
    said = one_line(err.decode("utf-8", errors="replace"), 300)
    if code in NOTHING_FILED:
        raise NotFiled(f"{CREATE} exited {code}: {said}", code)
    found = FILED.search(out.decode("utf-8", errors="replace"))
    if code or not found or found["slug"].casefold() != slug.casefold():
        raise Refusal(f"{CREATE} exited {code} and named no issue of {slug}, so whether it was filed is not known: "
                      f"{said}")
    return int(found["number"]), found[0]
