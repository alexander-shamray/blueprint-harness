"""Bring the copies under `targets/` level with the public targets' configs, by one pull request here."""

import hashlib
import json
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from harness_sync.apply import CONFIG
from harness_sync.config import ConfigError, load_config
from harness_sync.pr import (
    FOOTER,
    IDENTITY,
    LIST_LIMIT,
    GhRunner,
    SyncError,
    _add_trailer,
    _close,
    _ensure_trailer,
    _git,
    _push,
    _remote_tip,
    _settle)
from harness_sync.private import REPO

BRANCH = "chore/target-config-copies"
SUBJECT = "chore(harness): targets/ follows the targets' own configs"
# How long the pull request may wait to land before a run that finds it open warns of it.
PATIENCE = timedelta(days=1)
BOT_EMAIL = IDENTITY[3].partition("=")[2]


@dataclass
class Outcome:
    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Judged:
    """The open pull request as `judge` read it, and why no night may land it: nothing where one may."""
    number: int
    oid: str
    faults: list[str]


def copy_path(repo: str) -> str:
    return f"targets/{repo.split('/')[1]}.config.json"


def _parsed(text: str | None) -> object:
    """The JSON a text holds; None, which no config is, for one that is missing or not JSON."""
    try:
        return None if text is None else json.loads(text)
    except ValueError:
        return None


def _live(api: GhRunner, repo: str) -> str | None:
    """The config on the target's main, or None where it has none and so is not onboarded."""
    try:
        return api.run([
            "api",
            f"repos/{repo}/contents/{CONFIG}?ref=main",
            "-H",
            "Accept: application/vnd.github.raw+json"])
    except SyncError as exc:
        if "(HTTP 404)" in str(exc):
            return None
        raise


def _copy_of(repo: str, live: str, private_names: list[str]) -> str:
    """The text a copy holds. The private names come first: a later refusal quotes the config, and the log is public."""
    raw = _parsed(live)
    if not isinstance(raw, dict):
        raise ConfigError("it is not a JSON object")
    text = live.rstrip("\n") + "\n"
    if "own_words" in raw:
        del raw["own_words"]
        text = json.dumps(raw, indent=2, ensure_ascii=False) + "\n"
    # Both spellings: JSON may escape a letter that the parsed value holds plain.
    read = (text + json.dumps(raw, ensure_ascii=False)).casefold()
    if any(name.casefold() in read for name in private_names):
        raise ConfigError("it names a private target, and this repository is public")
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "config.json"
        path.write_text(text, encoding="utf-8", newline="\n")
        if load_config(path).repo != repo:
            raise ConfigError("its 'repo' names another repository")
    return text


def _at(harness: Path, rev: str, path: str) -> object:
    try:
        return _parsed(_git(harness, "show", f"{rev}:{path}"))
    except SyncError:
        return None


def _is(harness: Path, rev: str, path: str, text: str) -> bool:
    """Whether `rev` holds a plain file of exactly this text there, by its blob's id: `_git` reads CRLF as LF."""
    data = text.encode("utf-8")
    blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    return _git(harness, "ls-tree", rev, "--", path) == f"100644 blob {blob}\t{path}\n"


def _changed(harness: Path, older: str, newer: str) -> set[str]:
    return set(filter(None, _git(harness, "diff", "--name-only", "--no-renames", "-z", older, newer).split("\0")))


def _message(wanted: dict[str, str]) -> str:
    listing = "\n".join(f"- {path}" for path in sorted(wanted))
    return (f"{SUBJECT}\n\nEach copy below is its target's .harness/config.json as the target's main\n"
            f"has it, less own_words. The suites judge the config a target really has,\n"
            f"so a stale copy is brought level by the sync workflow (README, *The sync\nworkflow*).\n\n{listing}\n")


def _body(run_url: str | None) -> str:
    return ("Each copy under `targets/` this changes is its target's `.harness/config.json` as the target's `main` has "
            "it, without `own_words`. The sync workflow found them stale and wrote them; the suites here judge them as "
            "they judge a copy made by hand (`README.md`, *The sync workflow*).\n\n"
            "| | |\n|---|---|\n| Touch set | `targets/*.config.json` |\n| Closes | — |\n\n"
            "A later run brings this pull request up to date while it is open. A night in this repository lands it once "
            "its checks are green, after it has compared each copy with its target's `main` again.\n\n"
            f"{FOOTER}{f', in run {run_url}' if run_url else ''}.\n")


def _open_pr(gh: GhRunner, base: str) -> dict | None:
    rows = json.loads(gh.run([
        "pr",
        "list",
        "--state",
        "open",
        "--head",
        BRANCH,
        "--limit",
        LIST_LIMIT,
        "--json",
        "number,baseRefName,isCrossRepository,createdAt,body"]))
    if len(rows) >= int(LIST_LIMIT):
        raise SyncError(f"gh pr list returned {len(rows)} pull requests, its --limit, so it may be cut")
    # A fork can name a branch anything.
    return next((row for row in rows if not row["isCrossRepository"] and row["baseRefName"] == base), None)


def _commit(harness: Path, wanted: dict[str, str], trailer: list[str]) -> str:
    """One commit on main's tip, holding the copies and nothing else."""
    _git(harness, "checkout", "-q", "-B", BRANCH)
    for path, text in wanted.items():
        (harness / path).parent.mkdir(exist_ok=True)
        (harness / path).write_text(text, encoding="utf-8", newline="\n")
    _git(harness, "add", "--", *wanted)
    _git(harness, *IDENTITY, "commit", "-q", *trailer, "-F", "-", stdin=_message(wanted))
    return _git(harness, "rev-parse", "HEAD").strip()


def _create(harness: Path, base: str, wanted: dict[str, str], gh: GhRunner, run_url: str | None) -> int:
    # With no pull request open, a branch of this name is a landed one's or a dead run's, and GitHub keeps
    # what a closed pull request held.
    expected = _remote_tip(harness, BRANCH)
    tip = _commit(harness, wanted, [])
    _push(harness, BRANCH, expected)
    url = gh.run(["pr", "create", "--base", base, "--head", BRANCH, "--title", SUBJECT, "--body", _body(run_url)])
    number = url.strip().rpartition("/pull/")[2]
    if not number.isdigit():
        raise SyncError(f"gh pr create printed no pull request URL: {url.strip()!r}")
    tip = _add_trailer(harness, BRANCH, int(number), tip)
    _git(harness, "checkout", "-q", base)
    _settle(harness, gh, BRANCH, int(number), tip, base)
    return int(number)


def _branch(harness: Path, number: int, main: str = "HEAD") -> tuple[str, str, set[str], bool]:
    """The open pull request's tip, where it left main, what it changes, and whether this module alone wrote it."""
    tip = _remote_tip(harness, BRANCH)
    if tip is None:
        raise SyncError(f"#{number} is open for {BRANCH} but origin has no such branch")
    _git(harness, "fetch", "-q", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    fork = _git(harness, "merge-base", main, tip).strip()
    changed = _changed(harness, fork, tip)
    authors = set(_git(harness, "log", "--format=%ae", f"{fork}..{tip}").split())
    # Somebody may repair it by a commit of their own, as a suite that pins what the config held; that is never lost.
    return tip, fork, changed, all(path.startswith("targets/") for path in changed) and authors <= {BOT_EMAIL}


def _update(harness: Path, base: str, wanted: dict[str, str], unread: set[str], gh: GhRunner, number: int) -> bool:
    """Whether the pull request held what the targets have; one that did not is written again, on main's tip."""
    tip, fork, changed, ours = _branch(harness, number)
    copies = {path for path in changed if path.startswith("targets/")}
    moved = _changed(harness, fork, "HEAD") & copies
    holds = (copies - unread == set(wanted)
             # As `judge` compares it, so that a copy a night would refuse is written again here.
             and all(_is(harness, tip, path, text) for path, text in wanted.items())
             and not moved)
    if holds and not ours:
        return True
    if holds:
        tip = _ensure_trailer(harness, BRANCH, number)
    elif ours:
        # A target that did not answer keeps the copy the pull request already had of it, unless main has a newer one.
        wanted = wanted | {path: _git(harness, "show", f"{tip}:{path}") for path in copies & unread - moved}
        lease, tip = tip, _commit(harness, wanted, ["--trailer", f"PR: #{number}"])
        _push(harness, BRANCH, lease)
    else:
        raise SyncError(f"#{number} no longer holds what the targets have, and carries work this run did not write: "
                        "bring its copies up to date by hand")
    _git(harness, "checkout", "-q", base)
    _settle(harness, gh, BRANCH, number, tip, base)
    return holds


def _waiting(gh: GhRunner, pr: dict, now: datetime, held: bool, out: Outcome) -> None:
    """Say what holds an open pull request: a red check as a problem, and its age alone as a warning, since no target is
    behind for it. One this run wrote again has no verdict yet on its new head."""
    number = pr["number"]
    checks = json.loads(gh.run(["pr", "checks", str(number), "--json", "name,bucket"])) if held else []
    if red := sorted({check["name"] for check in checks if check["bucket"] in ("fail", "cancel")}):
        out.problems.append(f"#{number}, which refreshes the copies under targets/, is red: {', '.join(red)}")
    if now - datetime.fromisoformat(pr["createdAt"]) > PATIENCE:
        out.warnings.append(f"#{number}, which refreshes the copies under targets/, has been open for over a day, and no "
                            "target is behind the payload for it: a night in this repository lands it, or its report "
                            "says why not")


def judge(harness: Path, own: str, gh: GhRunner, api: GhRunner) -> Judged | None:
    """The open pull request against what a night may land unread: the workflow's own head, changing copies under
    `targets/` alone, each what its target's `main` gives now. None where none is open; a read that fails raises."""
    pr = _open_pr(gh, "main")
    if pr is None:
        return None
    main, number, faults = "refs/remotes/origin/main", pr["number"], []
    _git(harness, "fetch", "-q", "origin", f"+refs/heads/main:{main}")
    tip, fork, changed, ours = _branch(harness, number, main)
    if not pr["body"].rstrip().rpartition("\n")[2].startswith(FOOTER):
        faults.append("its description does not end as the sync workflow's does")
    named = [entry["repo"] for entry in json.loads(_git(harness, "show", f"{main}:targets.json"))]
    repos = {copy_path(repo): repo for repo in named if repo != own}
    if stray := sorted(changed - repos.keys()):
        faults.append(f"it changes {', '.join(map(repr, stray))}, no copy of a target's config")
    elif not ours:
        faults.append("it carries a commit the sync workflow did not write")
    if not changed:
        faults.append("it changes nothing")
    # A rebase lands every commit with its message, so the comparison below, of the tree they end in, proves one alone.
    told = f"{_message(dict.fromkeys(changed, ''))}\nPR: #{number}"
    if _git(harness, "log", "--format=%P%n%B", f"{fork}..{tip}").strip() != f"{fork}\n{told}":
        faults.append("it is not the one commit the sync workflow writes, in its words")
    for path in sorted(changed & repos.keys()):
        live = _live(api, repos[path])
        try:
            # The private names are left out: the workflow held the text to them before it published it.
            want = None if live is None else _copy_of(repos[path], live, [])
        except ConfigError as exc:
            faults.append(f"{repos[path]}'s {CONFIG} cannot be copied to {path}: {exc}")
            continue
        if want is None or not _is(harness, tip, path, want):
            faults.append(f"{path} is not what {repos[path]}'s main gives now; the next sync run writes it again")
    return Judged(number, tip, faults)


def refresh(
    harness: Path,
    own: str,
    gh: GhRunner,
    api: GhRunner,
    private_names: list[str],
    now: datetime,
    run_url: str | None = None
) -> Outcome:
    """`gh` acts on this repository, `own`; `api` reads each target's config. `harness` is a clean checkout of main."""
    out = Outcome()
    if _git(harness, "status", "--porcelain", "--untracked-files=all"):
        raise SyncError("the checkout is not clean, so what is stale could not be told")
    base = _git(harness, "branch", "--show-current").strip()
    if not base:
        raise SyncError("the checkout is on a detached HEAD; check out main")
    wanted: dict[str, str] = {}
    unread: set[str] = set()
    stale: list[str] = []
    for repo in (entry["repo"] for entry in json.loads((harness / "targets.json").read_text(encoding="utf-8"))):
        if repo == own:
            continue
        if not REPO.fullmatch(repo):
            raise SyncError("targets.json holds an entry that is not owner/name")
        path = copy_path(repo)
        try:
            live = _live(api, repo)
            if live is None:
                out.lines.append(f"{repo} has no {CONFIG} yet")
                continue
            raw = _parsed(live)
            less = {key: value for key, value in raw.items() if key != "own_words"} if isinstance(raw, dict) else raw
            if less is not None and less == _at(harness, "HEAD", path):
                continue
            wanted[path] = _copy_of(repo, live, private_names)
            stale.append(repo)
        except ConfigError as exc:
            out.problems.append(f"{repo}'s {CONFIG} cannot be copied to {path}: {exc}")
        except SyncError as exc:
            unread.add(path)
            out.problems.append(f"{repo}'s {CONFIG} could not be read: {exc}")
    try:
        pr = _open_pr(gh, base)
        if wanted and pr is None:
            number = _create(harness, base, wanted, gh, run_url)
            out.lines.append(f"#{number} brings the copies of {', '.join(stale)} level")
        elif wanted:
            held = _update(harness, base, wanted, unread, gh, pr["number"])
            out.lines.append(f"#{pr['number']} holds the copies of {', '.join(stale)} as the targets have them")
            _waiting(gh, pr, now, held, out)
        elif pr is not None and not out.problems:
            if not _branch(harness, pr["number"])[3]:
                raise SyncError(f"#{pr['number']} has no copy left to refresh, but carries work this run did not write: "
                                "land it or close it by hand")
            _close(
                gh,
                [pr["number"]],
                "Every copy under `targets/` on main is what its target has; nothing is left here.")
            out.lines.append(f"closed #{pr['number']}: every copy is what its target has")
        elif not out.problems:
            out.lines.append("every copy under targets/ is what its target has")
    except SyncError as exc:
        out.problems.append(f"the copies under targets/ could not be refreshed: {exc}")
    finally:
        _git(harness, "checkout", "-q", "-f", base)
    return out
