#!/usr/bin/env python3
"""What a pull request says it closes must match what merging it will close.

The README beside this file owns the argument; the invocation is in gates.yml and `/pr`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

# GitHub's documented set, all nine spellings. Written out rather than
# generated, because a generated list is one more thing that can quietly
# produce eight.
_KEYWORD = r"(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)"

# Every keyword and the token after it, classified afterwards: a keyword whose
# reference this gate cannot parse is a finding, not a non-match. The token is
# a lookahead, so a keyword used as the token still matches: "fix closes it".
# Markup may sit around the colon, which needs no space; a bare keyword does.
_NOT_ALNUM_BEFORE = r"(?<![^\W_])"
_NOT_ALNUM_AFTER = r"(?![^\W_])"
_MARKUP = r"[*_`~]*"
KEYWORD_THEN_TOKEN = re.compile(
    rf"{_NOT_ALNUM_BEFORE}{_KEYWORD}{_NOT_ALNUM_AFTER}{_MARKUP}"
    rf"(?:\s*:{_MARKUP}\s*|\s+)(?=(?P<token>\S+))",
    re.IGNORECASE,
)

# GitHub ends a long subject's headline with this mark and starts the body
# with it, at about 70 characters.
CUT = "…"

# What a token has to look like to be an issue reference. The optional
# `owner/repo` prefix is captured so a cross-repository form can be refused by
# name rather than failing to match and vanishing.
REFERENCE = re.compile(
    r"^(?:(?:(?P<repo>[\w.-]+/[\w.-]+))?#|gh-)(?P<number>\d+)\b"
    r"|^https?://github\.com/(?P<url_repo>[\w.-]+/[\w.-]+)/issues/(?P<url_number>\d+)\b",
    re.IGNORECASE,
)

# Markup a reference may be wrapped in. A commit body arguing about a keyword
# writes it in backticks, and GitHub links it anyway.
WRAPPERS = "`\"'([{*_<"

# A token this matches is issue-shaped whatever markup wraps it, so an
# unresolved one struck through with `~~` is reported rather than read as
# prose and dropped from the commit set. `GH-n` is GitHub's own autolink form.
ISSUE_SHAPED = re.compile(r"#\d|(?<![^\W_])gh-\d", re.IGNORECASE)

# The house form's metadata row: `| Closes | <issue> (high), <issue> (high) |`.
# The cell ends at its line's end when the closing pipe is missing.
TABLE_ROW = re.compile(
    rf"^[ \t]*\|[ \t]*{_KEYWORD}[ \t]*\|(?P<cell>[^|\n]*)(?:\||$)",
    re.IGNORECASE | re.MULTILINE,
)

# A reference in the row's cell, with the repository it names when it names one: an `owner/repo` prefix or an issue
# URL names another repository's issue unless the repository is this one, never this repository's of that number. A
# short `repo#n`, a `#` after a word character, `-` or `.`, is another repository's too unless `repo` is this one's
# name: GitHub links nothing for it. In `_` emphasis the prefix never starts with `_`, and the number ends before a `_`.
CELL_REFERENCE = re.compile(
    r"(?:(?P<repo>(?!_)[\w.-]+(?:/[\w.-]+)?)?#|(?<![^\W_])gh-)(?P<number>\d+)(?![^\W_])"
    r"|https?://github\.com/(?P<url_repo>[\w.-]+/[\w.-]+)/issues/(?P<url_number>\d+)(?![^\W_])",
    re.IGNORECASE,
)

# Dependabot copies the upstream release notes into its description, inside
# `<details>`, and a note there can carry a closing keyword about the upstream
# repository. The README's *The Dependabot description* owns the argument.
DEPENDABOT = "app/dependabot"
DETAILS = re.compile(r"<details>(?:(?!<details>).)*?</details>", re.IGNORECASE | re.DOTALL)

REQUIRED_FIELDS = ("number", "url", "body", "commits", "closingIssuesReferences", "headRefOid")

# One page of `gh pr view`. The commit list is not preloaded, so a list this
# long may be a prefix and a prefix is indistinguishable from the whole thing
# from in here. `closingIssuesReferences` is preloaded through every page and
# is not held to this.
GH_PAGE_SIZE = 100

PULL_URL = re.compile(r"^https?://github\.com/(?P<repo>[\w.-]+/[\w.-]+)/pull/\d+", re.IGNORECASE)


def repository_of(pull_url: str) -> str | None:
    """`owner/name` from the pull request's own URL, so nothing has to be passed in."""
    match = PULL_URL.match(pull_url.strip())
    return match.group("repo") if match else None


ISSUE_URL = re.compile(r"^https?://github\.com/(?P<repo>[\w.-]+/[\w.-]+)/issues/\d+", re.IGNORECASE)

ISSUE_URL_ANYWHERE = re.compile(
    r"https?://github\.com/[\w.-]+/[\w.-]+/issues/\d+(?!\d)", re.IGNORECASE
)


def _issue_urls(text: str) -> set[str]:
    """Each whole issue URL in `text`, so `issues/3` is not found inside `issues/3227`."""
    return {m.group(0).lower() for m in ISSUE_URL_ANYWHERE.finditer(text)}


def linked_issues(
    entries: list[dict], repository: str, notes: str = "", outside: str = ""
) -> tuple[set[int], list[str]]:
    """This repository's closing numbers, and a description of each foreign entry.

    No `url` reads as local, an unreadable one as foreign; another repository's is foreign
    unless the Dependabot `notes` hold it and `outside` (the notes cut of `<details>`) does not.
    """
    numbers: set[int] = set()
    foreign: list[str] = []
    for entry in entries:
        url = entry.get("url")
        if url is None:
            numbers.add(entry["number"])
            continue
        match = ISSUE_URL.match(str(url).strip())
        if match and match.group("repo").lower() == repository.lower():
            numbers.add(entry["number"])
        elif (
            match
            and match.group(0).lower() in _issue_urls(notes)
            and match.group(0).lower() not in _issue_urls(outside)
        ):
            continue
        else:
            foreign.append(f"{match.group('repo')}#{entry['number']}" if match else str(url))
    return numbers, foreign


def commit_texts(commit: dict) -> list[str]:
    """Each reading of the commit's message the gate must judge.

    A headline cut at the limit is read as written and rejoined to its body.
    Both, because a pair that only looks cut reads as written to GitHub.
    """
    headline = commit.get("messageHeadline") or ""
    body = commit.get("messageBody") or ""
    texts = [f"{headline}\n{body}"]
    if headline.endswith(CUT) and body.startswith(CUT):
        texts.append(headline[:-1] + body[1:])
    return texts


def closing_references(text: str, repository: str) -> tuple[set[int], list[str]]:
    """Issue numbers a closing keyword in `text` names, and what could not be read.

    Returns `(numbers, unreadable)`. A keyword followed by prose, as in "closes
    the naive spelling", lands in neither; only a token shaped like a reference
    that resolves to no issue in this repository is reported unreadable."""
    numbers: set[int] = set()
    unreadable: list[str] = []

    for match in KEYWORD_THEN_TOKEN.finditer(text):
        phrase = f"{match.group(0)}{match.group('token')}".strip()
        token = match.group("token").lstrip(WRAPPERS)
        reference = REFERENCE.match(token)
        if reference is None:
            # Prose. `Closes the door` is English, not a link. The substring
            # test below is not a sanitiser: it runs only after REFERENCE has
            # refused the token, and a match widens a rejection rather than
            # granting anything. The trust decision is REFERENCE and the
            # repository comparison below, and both are exact.
            if (token.startswith("#")
                    or ISSUE_SHAPED.search(token)
                    or "github.com/" in token.lower()):
                unreadable.append(phrase)
            continue

        named = reference.group("repo") or reference.group("url_repo")
        number = reference.group("number") or reference.group("url_number")
        if named is not None and named.lower() != repository.lower():
            unreadable.append(phrase)
            continue
        numbers.add(int(number))

    return numbers, unreadable


def table_references(body: str, repository: str = "") -> tuple[set[int], list[str]]:
    """This repository's issue numbers the `| Closes |` row names, and each reference it makes to another's."""
    numbers: set[int] = set()
    foreign: list[str] = []
    local = {repository.lower(), repository.rpartition("/")[2].lower()}
    for row in TABLE_ROW.finditer(body):
        for reference in CELL_REFERENCE.finditer(row.group("cell")):
            named = reference.group("repo") or reference.group("url_repo")
            if named is not None and named.lower() not in local:
                foreign.append(reference.group(0))
                continue
            numbers.add(int(reference.group("number") or reference.group("url_number")))
    return numbers, foreign


def declared_in_table(body: str, repository: str = "") -> set[int]:
    """Issue numbers named by the body's `| Closes |` metadata row, in this repository."""
    return table_references(body, repository)[0]


def foreign_row_problems(foreign: list[str], repository: str) -> list[str]:
    return [
        f"the `| Closes |` row names `{reference}`, which is outside "
        f"{repository} — this gate compares only this repository's issues, "
        f"and its number may hide a local one, so take it out of the row"
        for reference in foreign
    ]


def unreadable_body_problems(unreadable: list[str], repository: str) -> list[str]:
    return [
        f"the description carries `{phrase}`, which is keyword-shaped and "
        f"names no issue in {repository} — this gate will not guess at it"
        for phrase in unreadable
    ]


def row_problems(declared: set[int], linked: set[int]) -> list[str]:
    """Where the `| Closes |` row and what the description closes name different issues."""
    return [
        f"the `| Closes |` row names #{number} and GitHub links nothing "
        f"for it. A table pipe between the keyword and the reference means "
        f"there is no keyword-reference pair to read: add a bare "
        f"`Closes #{number}` line below the table"
        for number in sorted(declared - linked)
    ] + [
        f"merging closes #{number} and the `| Closes |` row does not say "
        f"so, so the summary a reader trusts understates what happens"
        for number in sorted(linked - declared)
    ]


# What names an issue a pull request leaves open on purpose: `Refs #n` or `Part of #n`, one number each.
LEFT_OPEN = re.compile(
    rf"{_NOT_ALNUM_BEFORE}(?:refs|part\s+of){_MARKUP}(?:\s*:{_MARKUP}\s*|\s+)[`*_]*#(?P<number>\d+)(?!\d)",
    re.IGNORECASE,
)


def group_problems(group: set[int], linked: set[int], body: str) -> list[str]:
    """Each issue of a dispatched executor's group the description neither closes nor names as left open."""
    named = {int(match.group("number")) for match in LEFT_OPEN.finditer(body)}
    return [
        f"this dispatched pull request's group holds #{number}, and the description neither closes it, with a "
        f"`| Closes |` row naming it and a bare `Closes #{number}` line below the table, nor names it "
        f"`Refs #{number}` or `Part of #{number}` where it stays open: a merge that closes nothing leaves the "
        f"issue open behind a green check"
        for number in sorted(group - linked - named)
    ]


# A `main is red` issue as `main-red-open.sh` reads one: the bare title or `main is red: <workflow>`.
RED_MAIN = "main is red"

# The row a pull request closing one carries, `| Cause | <what turned main red> at <commit> |`: the README's *A red
# main's cause*. The commit is seven to forty hex digits after `at`, so a run id in a URL is not taken for one.
CAUSE_ROW = re.compile(r"^[ \t]*\|[ \t]*cause[ \t]*\|(?P<cell>[^|\n]*)(?:\||$)", re.IGNORECASE | re.MULTILINE)
COMMIT = re.compile(r"(?<![\w])at[ \t]+`?[0-9a-f]{7,40}(?![0-9a-z])", re.IGNORECASE)


def is_red_main(title: object) -> bool:
    return isinstance(title, str) and (title == RED_MAIN or title.startswith(RED_MAIN + ": "))


def cause_problems(entries: list[dict], linked: set[int], body: str) -> list[str]:
    """Each `main is red` issue the merge closes while no `| Cause |` row names a commit.

    Only an entry carrying its `title` can be told apart, which gates.yml adds and `gh pr view` does not."""
    red = sorted({entry["number"] for entry in entries
                  if entry["number"] in linked and is_red_main(entry.get("title"))})
    if any(COMMIT.search(row.group("cell")) for row in CAUSE_ROW.finditer(body)):
        return []
    return [
        f"merging closes #{number}, a `main is red` issue, and no `| Cause |` row in the table names a commit: add "
        f"`| Cause | <the test, gate, dependency, runner or flake that turned main red> at <the commit on main that "
        f"brought it, or the red run's head> |`, so a cause that recurs can be counted"
        for number in red
    ]


def check_body(body: str, repository: str, group: set[int] = frozenset()) -> list[str]:
    """What `check` would refuse in a description before GitHub has it, and each issue of a dispatched `group` it
    passes over. With no `closingIssuesReferences` yet, this file's reading of the closing lines stands in for it,
    and the commits are not read: `check` judges both once the pull request is open.
    """
    linked, unreadable = closing_references(body, repository)
    declared, foreign = table_references(body, repository)
    return (foreign_row_problems(foreign, repository) + unreadable_body_problems(unreadable, repository)
            + row_problems(declared, linked) + group_problems(group, linked, body))


def check(payload: dict) -> list[str]:
    problems: list[str] = []

    missing = [field for field in REQUIRED_FIELDS if field not in payload]
    if missing:
        return [
            "the gate was handed JSON with no "
            + ", ".join(f"`{field}`" for field in missing)
            + " — it judged nothing, and a gate that judged nothing must not report a pass"
        ]

    repository = repository_of(payload["url"] or "")
    if repository is None:
        return [f"`url` is not a pull request URL, so the repository is unknown: {payload['url']!r}"]

    commits = payload["commits"]
    if not commits:
        return [
            "this pull request reports no commits at all, which is not a state "
            "the gate can judge — the commit half of the comparison would be "
            "empty for the wrong reason"
        ]

    # A read taken before GitHub has indexed the newest push returns the
    # commit list without it, and a missing commit is a missing keyword. A
    # list not containing `headRefOid` is behind or truncated, so it is
    # refused rather than judged.
    oids = {(commit.get("oid") or "") for commit in commits}
    if payload["headRefOid"] not in oids:
        return [
            f"the commit list does not contain this pull request's head "
            f"({payload['headRefOid'][:8]}), so it is stale or truncated — a "
            f"closing keyword in a commit this gate cannot see is exactly the "
            f"fail-open it exists to refuse. Re-read `gh pr view` and try again"
        ]

    if len(commits) >= GH_PAGE_SIZE:
        return [
            f"this pull request reports {len(commits)} commits, at or above "
            f"the {GH_PAGE_SIZE} that `gh pr view --json commits` returns "
            f"in one page — so the list may be a prefix, and a closing keyword "
            f"past the cut is invisible to this gate for a reason that has "
            f"nothing to do with what the pull request says. That is the "
            f"fail-open shape this gate exists to close, so it refuses rather "
            f"than judging: fetch the commits through a paginated endpoint and "
            f"pass the complete list"
        ]

    # The release notes are the text this repository did not write. For the
    # Dependabot bot alone, a foreign entry whose URL sits only inside them is
    # excused.
    body = payload["body"] or ""
    author = payload.get("author") or {}
    notes = ""
    if author.get("is_bot") and author.get("login") == DEPENDABOT:
        whole = body
        # DETAILS matches an innermost block, so a nested one takes passes.
        stripped = DETAILS.sub("", body)
        while stripped != body:
            body, stripped = stripped, DETAILS.sub("", stripped)
        notes = whole
    # For the Dependabot bot, `body` is now what lies outside the blocks and
    # `notes` the whole description; for any other author `body` is the whole
    # description and `notes` is empty.
    linked, foreign = linked_issues(
        payload["closingIssuesReferences"], repository, notes, body
    )
    for reference in foreign:
        problems.append(
            f"GitHub links `{reference}` as closed by merging, which is outside "
            f"{repository} — this gate compares only this repository's issues, "
            f"so unlink it in the sidebar or its number may hide a local one"
        )
    declared, table_foreign = table_references(payload["body"] or "", repository)
    problems += foreign_row_problems(table_foreign, repository)

    from_commits: dict[int, list[str]] = {}
    for commit in commits:
        oid = (commit.get("oid") or "")[:8] or "(no oid)"
        readings = [closing_references(text, repository) for text in commit_texts(commit)]
        unreadable: list[str] = []
        for _, failed in readings:
            unreadable += [phrase for phrase in failed if phrase not in unreadable]
        agreed = set.intersection(*(found for found, _ in readings))
        for number in agreed:
            from_commits.setdefault(number, []).append(oid)
        for number in sorted(set.union(*(found for found, _ in readings)) - agreed - linked):
            problems.append(
                f"commit {oid} is cut at the limit and its two readings differ on "
                f"#{number}, which the description does not name: GitHub closes it "
                f"only if the raw message does, and it may be a fragment of a longer "
                f"number, so do not name it to settle this: reword the commit so "
                f"nothing straddles the cut"
            )
        for phrase in unreadable:
            problems.append(
                f"commit {oid} carries `{phrase}`, which is keyword-shaped and "
                f"names no issue in {repository} — this gate will not guess at it"
            )

    # The body is read only for the keyword-shaped tokens below. What the
    # description *closes* is `closingIssuesReferences`, which is GitHub's own
    # answer rather than this file's, and there is no reason to prefer a second
    # opinion to the authority. For the Dependabot bot `body` is cut of
    # its release notes above.
    _, body_unreadable = closing_references(body, repository)
    problems += unreadable_body_problems(body_unreadable, repository)

    for number in sorted(from_commits.keys() - linked):
        oids = ", ".join(sorted(from_commits[number]))
        problems.append(
            f"#{number} is closed by commit {oids} and the description does not "
            f"name it (`closingIssuesReferences` reports "
            f"{sorted(linked) or 'nothing'}). The merge will close it either "
            f"way, and a merged commit message cannot be edited, so name it in "
            f"the description or, where it should stay open, reword the commit "
            f"before the merge with .claude/scripts/git-reword-pr.sh"
        )

    return (problems + row_problems(declared, linked)
            + cause_problems(payload["closingIssuesReferences"], linked, payload["body"] or ""))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "payload",
        nargs="?",
        type=argparse.FileType("rb"),
        default=None,
        help="`gh pr view --json ...` output; stdin by default",
    )
    parser.add_argument(
        "--body",
        type=argparse.FileType("rb"),
        help="judge this description alone, before any pull request has it; with --repository",
    )
    parser.add_argument("--repository", help="the `owner/name` a --body is to be published in")
    parser.add_argument("--group", help="with --body: a dispatched executor's issue numbers, space-separated")
    args = parser.parse_args(argv[1:])
    if (args.body is None) != (args.repository is None) or (args.body and args.payload):
        parser.error("--body and --repository go together, and with no payload")
    if args.group is not None and (args.body is None or not re.fullmatch(r"\s*\d+(?:\s+\d+)*\s*", args.group)):
        parser.error("--group goes with --body, and holds issue numbers alone")

    if args.body is not None:
        try:
            body = args.body.read().decode("utf-8")
        except UnicodeDecodeError as error:
            print(f"closure-gate: the description is not UTF-8: {error}", file=sys.stderr)
            return 2
        group = {int(number) for number in (args.group or "").split()}
        problems = check_body(body, args.repository, group)
        for problem in problems:
            print(f"closure-gate: {problem}", file=sys.stderr)
        return 1 if problems else 0

    # Bytes, decoded here: argparse never passes a default through `type`, so
    # stdin would otherwise be read in the locale's encoding, which is not
    # `gh`'s UTF-8 on Windows.
    source = args.payload if args.payload is not None else sys.stdin.buffer
    try:
        payload = json.loads(source.read().decode("utf-8"))
    except UnicodeDecodeError as error:
        print(f"closure-gate: the input is not UTF-8: {error}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as error:
        print(f"closure-gate: the input is not JSON: {error}", file=sys.stderr)
        return 2

    problems = check(payload)
    if problems:
        print(
            f"closure-gate: {len(problems)} problem(s) with what PR "
            f"#{payload.get('number', '?')} says it closes:\n",
            file=sys.stderr,
        )
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    repository = repository_of(payload["url"]) or ""
    linked = sorted(linked_issues(payload["closingIssuesReferences"], repository)[0])
    closes = ", ".join(f"#{number}" for number in linked) if linked else "nothing"
    print(
        f"closure-gate: what this pull request says it closes matches what "
        f"merging it will close — {closes}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
