"""Open the one sync pull request a harness commit owes a target, and close the older ones (spec 5.3)."""

import json
import re
import subprocess
import textwrap
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from harness_sync.apply import CONFIG, MANIFEST, ApplyResult, apply
from harness_sync.manifest import Manifest

HARNESS = "alexander-shamray/blueprint-harness"
PREFIX = "chore/harness-sync-"
# Exactly the branch name this module makes. A same-repository head that merely starts with the prefix may be a
# person's branch, so it is never closed, and its suffix is never read as a revision.
SYNC_HEAD = re.compile(r"chore/harness-sync-[0-9a-f]{7}")
# Where the harness checkout keeps main: origin's view first (sync.yml's checkout has both), then a local branch.
MAIN_REFS = ("refs/remotes/origin/main", "refs/heads/main")
# The sync is written by CI, not by a person or a session (spec 5.3); the commit gate demands no identity, so the
# Actions bot's own is used, and only for the sync's commits (`git -c`), never as the checkout's config.
IDENTITY = (
    "-c",
    "user.name=github-actions[bot]",
    "-c",
    "user.email=41898+github-actions[bot]@users.noreply.github.com",
)
# No session writes a sync, so it carries no session link: it names the workflow, and the run when one is given.
FOOTER = "Opened by the blueprint-harness sync workflow"
# One page of `gh pr list` is far more open pull requests than a target holds; the closure gate's page size is 100.
LIST_LIMIT = "200"
# How long GitHub gets to move the pull request to a push and start its runs, normally under ten seconds, and how many
# pushes in all may ask it to: three minutes at most, inside sync.yml's limit for the step.
SETTLE_READS, SETTLE_WAIT, SETTLE_PUSHES = 6, 10, 3

# A night marks the sync it is landing with a comment opening on this line, which holds the head it proved; its
# dispatch_run.py writes it and takes it away. One past LANDING_ENDS was left by a session that died.
LANDING = re.compile(r"<!-- harness-landing ([0-9a-f]{40}) -->")
LANDING_ENDS = timedelta(hours=2)
# Anyone may comment on a public repository, and a stranger's comment must not stop its syncs.
LANDERS = ("OWNER", "MEMBER", "COLLABORATOR")

# Set in a target by /conduct while its plan pauses that repository's nights: a ref, so that a private target's mark is in
# the target alone, ending in the second it lapses at, so that a dead conductor's holds nothing for long.
HOLD = "refs/harness/sync-hold/"
# How long a sync stands before another replaces it, where no night asked for the newer one.
SETTLED = timedelta(hours=1)


class SyncError(Exception):
    """The target checkout, git or gh is not in a state the sync can work from."""


class GhRunner(Protocol):
    def run(self, args: list[str]) -> str: ...


@dataclass(frozen=True)
class SyncOutcome:
    state: str  # "current", "held" or "opened"
    pr: int | None
    superseded: list[int] = field(default_factory=list)
    reason: str = ""


class GhCli:
    """`gh` in the target checkout, so the repository is inferred from its origin unless one is named."""

    def __init__(self, cwd: Path, repo: str | None = None) -> None:
        self.cwd, self.repo = Path(cwd), repo

    def run(self, args: list[str]) -> str:
        argv = ["gh", *args, *(["--repo", self.repo] if self.repo else [])]
        done = subprocess.run(argv, cwd=self.cwd, capture_output=True, encoding="utf-8", check=False)
        if done.returncode != 0:
            raise SyncError(f"gh {' '.join(args[:2])} failed: {done.stderr.strip()}")
        return done.stdout


def _git(cwd: Path, *args: str, stdin: str | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        verb = next((a for a in args if not a.startswith("-") and "=" not in a), "")
        raise SyncError(f"git {verb} failed: {done.stderr.strip()}")
    return done.stdout


def _remote_tip(target: Path, branch: str) -> str | None:
    out = _git(target, "ls-remote", "origin", f"refs/heads/{branch}").split()
    return out[0] if out else None


def _push(target: Path, branch: str, expected: str | None) -> None:
    """Publish HEAD to the sync branch only, leased on what origin held: an empty lease means it must not exist."""
    lease = f"--force-with-lease=refs/heads/{branch}:{expected or ''}"
    _git(target, "push", "-q", lease, "origin", f"HEAD:refs/heads/{branch}")


def _has_trailer(target: Path, message: str, wanted: str) -> bool:
    # git reads the trailer block, as the commit gate does, so a `PR:` line quoted in the body does not count.
    return wanted in _git(target, "interpret-trailers", "--parse", stdin=message).splitlines()


def _add_trailer(target: Path, branch: str, number: int, expected: str) -> str:
    """git-trailer-pr.sh's shape: `PR: #<n>` appended to the trailer block, published under a lease."""
    _git(target, *IDENTITY, "commit", "-q", "--amend", "--no-edit", "--trailer", f"PR: #{number}")
    _push(target, branch, expected)
    return _git(target, "rev-parse", "HEAD").strip()


def _ignored(target: Path) -> set[str]:
    return set(filter(None, _git(target, "ls-files", "-z", "-o", "-i", "--exclude-standard").split("\0")))


def _restore(target: Path, ignored: set[str]) -> None:
    """The tree was clean before apply but for `ignored`, so everything else not in HEAD is apply's to take back."""
    _git(target, "reset", "-q", "--hard", "HEAD")
    for rel in _ignored(target) - ignored:
        (target / rel).unlink()
    _git(target, "clean", "-q", "-fd")


def _stage(target: Path, result: ApplyResult) -> None:
    """Exactly what apply changed, a path the target ignores included."""
    _git(target, "add", "-f", "--", *result.written, MANIFEST)
    if result.deleted:
        _git(target, "rm", "-q", "--cached", "--ignore-unmatch", "--", *result.deleted)


def _carries(target: Path, branch: str, result: ApplyResult) -> bool:
    """Whether the sync branch just fetched holds what is staged, at every path apply judged or the sync commit changed.

    Of the manifest only the file map counts, since it also names the commit: a file a config has since kept local moves
    in that map alone.
    """
    ref = f"refs/remotes/origin/{branch}"
    shown = subprocess.run(
        ["git", "show", f"{ref}:{MANIFEST}"],
        cwd=target,
        capture_output=True,
        encoding="utf-8",
        check=False)
    wanted = _manifest_files((target / MANIFEST).read_text(encoding="utf-8"))
    if shown.returncode != 0 or _manifest_files(shown.stdout) != wanted:
        return False
    names = ("--no-renames", "--name-only", "-z")
    judged = {*result.written, *result.deleted, *result.unchanged}
    judged.update(_git(target, "diff", *names, f"{ref}^", ref).split("\0"))
    return not (judged - {"", MANIFEST}) & set(_git(target, "diff", "--cached", *names, ref).split("\0"))


def _fetch(target: Path, branch: str) -> None:
    _git(target, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")


def _manifest_files_at_head(target: Path) -> dict | None:
    """The `files` map of the manifest HEAD holds, or None where HEAD holds none or one out of shape."""
    try:
        raw = json.loads(_git(target, "show", f"HEAD:{MANIFEST}"))
    except (SyncError, ValueError):
        return None
    files = raw.get("files") if isinstance(raw, dict) else None
    return files if isinstance(files, dict) else None


def _short(sha: str) -> str:
    return sha[:7]


def commit_message(harness_commit: str, written: list[str], deleted: list[str], unchanged: int) -> str:
    subject = f"chore(harness): sync to blueprint-harness {_short(harness_commit)}"
    body = textwrap.fill(
        f"Takes the payload at blueprint-harness {harness_commit}: {len(written)} path(s) written, "
        f"{len(deleted)} deleted, {unchanged} unchanged, and `.harness/manifest.json` records the commit and "
        "every managed file's hash. Written by the harness repository's sync workflow (spec 5.3); the managed "
        "files were reviewed there.",
        width=80,
        break_long_words=False,
        break_on_hyphens=False,
    )
    return f"{subject}\n\n{body}\n"


def pr_body(
    harness_commit: str,
    written: list[str],
    deleted: list[str],
    run_url: str | None = None,
    replaced: list[str] | tuple[str, ...] = (),
) -> str:
    link = f"https://github.com/{HARNESS}/commit/{harness_commit}"
    opening = textwrap.fill(
        f"A sync from the harness repository: this pull request rewrites the managed paths to the payload "
        f"released at blueprint-harness [`{_short(harness_commit)}`]({link}), re-renders `.claude/settings.json` "
        "where it changed, regenerates the setup documents under `docs/setup/` and their site's `mkdocs.yml` where "
        "the target has a setup "
        "manifest and they changed, and records the commit and every managed file's hash in "
        "`.harness/manifest.json` (shared-harness spec 5.3). The sync workflow wrote it; the managed files were reviewed in the harness "
        "repository, so the review here is of what is specific to this target: "
        "`sync_pr.py review-diff` writes what a round should be given, leaving out managed content but for the "
        "settings diff. A sync is taken by `/dispatch`, or by `/ship sync #<n>`.",
        width=80,
        break_long_words=False,
        break_on_hyphens=False,
    )
    touch = ", ".join(f"`{rel}`" for rel in sorted({*written, *deleted, MANIFEST}))

    def listing(paths: list[str] | tuple[str, ...]) -> str:
        return "\n".join(f"- `{rel}`" for rel in paths) if paths else "None."

    taken = f"**Replaced ({len(replaced)}), the target's own until now**\n\n{listing(replaced)}\n\n" if replaced else ""
    return (
        f"{opening}\n\n"
        "| | |\n|---|---|\n| Class | D |\n"
        f"| Touch set | {touch} |\n"
        "| Closes | — |\n\n"
        "## What changed\n\n"
        f"**Written ({len(written)})**\n\n{listing(written)}\n\n"
        f"{taken}"
        f"**Deleted ({len(deleted)})**\n\n{listing(deleted)}\n\n"
        f"{FOOTER}{f', in run {run_url}' if run_url else ''}.\n"
    )


def _on_hold(target: Path) -> bool:
    """Whether the conductor holds this target's syncs now."""
    ends = [line.rpartition("/")[2] for line in _git(target, "ls-remote", "origin", f"{HOLD}*").splitlines()]
    return any(end.isdecimal() and int(end) > time.time() for end in ends)


def _young(gh: GhRunner, numbers: list[int]) -> int | None:
    """One of `numbers` opened less than `SETTLED` ago."""
    for number in numbers:
        opened = json.loads(gh.run(["pr", "view", str(number), "--json", "createdAt"]))["createdAt"]
        if datetime.now(timezone.utc) - datetime.fromisoformat(opened) < SETTLED:
            return number
    return None


def _open_sync_prs(gh: GhRunner) -> list[tuple[int, str]]:
    raw = json.loads(gh.run([
        "pr",
        "list",
        "--state",
        "open",
        "--limit",
        LIST_LIMIT,
        "--json",
        "number,headRefName,isCrossRepository"]))
    if len(raw) >= int(LIST_LIMIT):
        # A list cut at its limit drops the oldest, so a stale sync there would be neither superseded nor seen.
        raise SyncError(
            f"gh pr list returned {len(raw)} open pull requests, its --limit {LIST_LIMIT}, so it may be cut")
    # A fork can name a branch anything, so only this repository's own branches are sync pull requests, and only
    # those named exactly as this module names them.
    return sorted(
        (pr["number"], pr["headRefName"])
        for pr in raw
        if not pr["isCrossRepository"] and SYNC_HEAD.fullmatch(pr["headRefName"])
    )


def _landing(gh: GhRunner, number: int) -> str:
    """Why `number` is left to the night landing it, or nothing. A mark that cannot be read counts as one."""
    try:
        seen = json.loads(gh.run(["pr", "view", str(number), "--json", "headRefOid,comments"]))
        now = datetime.now(timezone.utc)
        for comment in seen["comments"]:
            mark = LANDING.match(comment["body"])
            if (mark and mark[1] == seen["headRefOid"] and comment["authorAssociation"] in LANDERS
                    and now - datetime.fromisoformat(comment["createdAt"]) < LANDING_ENDS):
                return f"a night is landing #{number}, so it stays open and nothing newer is opened beside it"
    except (SyncError, ValueError, KeyError, TypeError) as exc:
        return (f"whether a night is landing #{number} cannot be read, so nothing is superseded or opened "
                f"({type(exc).__name__}: {exc})")
    return ""


def _close(gh: GhRunner, numbers: list[int], note: str) -> list[int]:
    # Asked again: a night may have taken one since `open_sync_pr` looked. The branch goes with the pull request: a
    # closed sync is never reopened, a newer one replaces it.
    closed = [number for number in sorted(numbers) if not _landing(gh, number)]
    for number in closed:
        gh.run(["pr", "close", str(number), "--comment", note, "--delete-branch"])
    return closed


def _supersede(gh: GhRunner, others: list[int], number: int, harness_commit: str) -> list[int]:
    note = (f"Superseded by #{number}, the sync to blueprint-harness {harness_commit} "
            f"(https://github.com/{HARNESS}/commit/{harness_commit}).")
    return _close(gh, others, note)


def _resolve(harness: Path, rev: str) -> str | None:
    # `--end-of-options`: a revision is never read as an option, whatever it starts with.
    done = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}"],
        cwd=harness,
        capture_output=True,
        encoding="utf-8",
        check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def _is_ancestor(harness: Path, older: str, newer: str) -> bool:
    done = subprocess.run(
        ["git", "merge-base", "--is-ancestor", older, newer],
        cwd=harness,
        capture_output=True,
        encoding="utf-8",
        check=False)
    if done.returncode not in (0, 1):
        raise SyncError(f"cannot compare {older} with {newer} in the harness checkout: {done.stderr.strip()}")
    return done.returncode == 0


def _base_commit(target: Path) -> str | None:
    """The commit the base branch's manifest names, read from HEAD so a link in the tree is never followed."""
    done = subprocess.run(
        ["git", "show", f"HEAD:{MANIFEST}"],
        cwd=target,
        capture_output=True,
        encoding="utf-8",
        check=False)
    if done.returncode != 0:
        return None
    try:
        commit = json.loads(done.stdout).get("harness_commit")
    except (ValueError, AttributeError):
        return None  # apply refuses a malformed manifest itself, with the reason
    return commit if isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit) else None


def _check_forward(harness: Path, target: Path, harness_commit: str) -> None:
    """A sync only moves forward: the drift gate's ancestry test, applied before anything opens rather than after."""
    if _resolve(harness, harness_commit) != harness_commit:
        raise SyncError(f"harness commit {harness_commit} is not in the harness checkout at {harness}")
    base = _base_commit(target)
    if base is not None and not _is_ancestor(harness, base, harness_commit):
        raise SyncError(
            f"the target's manifest names blueprint-harness {base}, which is not an ancestor of {harness_commit}; "
            "a sync only moves forward, so this run is older than the sync the target already holds"
        )


def _main(harness: Path) -> str:
    for ref in MAIN_REFS:
        if (sha := _resolve(harness, ref)) is not None:
            return sha
    raise SyncError(f"the harness checkout at {harness} has no main ({' or '.join(MAIN_REFS)}) to order syncs by")


def _check_no_newer(harness: Path, harness_commit: str, open_prs: list[tuple[int, str]]) -> None:
    """A run carrying an older commit than an open sync must not close that sync in its own favour."""
    main = _main(harness) if open_prs else ""
    for number, head in open_prs:
        theirs = _resolve(harness, head[len(PREFIX):])
        # Newer means released: a descendant on main. A suffix naming nothing here, or a commit off main (a short
        # sha that happens to match a feature branch's commit, a branch or tag of that name), is stale.
        if (theirs and theirs != harness_commit and _is_ancestor(harness, harness_commit, theirs)
                and _is_ancestor(harness, theirs, main)):
            raise SyncError(
                f"#{number} already syncs blueprint-harness {theirs}, which is newer than {harness_commit}; "
                "this run is older and opens nothing"
            )


def _manifest_files(text: str) -> dict | None:
    try:
        files = json.loads(text).get("files")
    except (ValueError, AttributeError):
        return None
    return files if isinstance(files, dict) else None


def _holding(
    harness: Path,
    target: Path,
    harness_commit: str,
    open_prs: list[tuple[int, str]],
    branch: str,
    result: ApplyResult
) -> tuple[int, str, str] | None:
    """The newest open sync for a released commit behind this one that holds every file as this apply wrote it, the
    setup documents, which no manifest maps, included.

    The rendered tree is the test, not the payload's commit, so a change to the target's own config still opens one.
    """
    main = _main(harness) if open_prs else ""
    held: tuple[int, str, str] | None = None
    for number, head in open_prs:
        theirs = _resolve(harness, head[len(PREFIX):]) if head != branch else None
        if not (theirs and _is_ancestor(harness, theirs, harness_commit) and _is_ancestor(harness, theirs, main)):
            continue
        if _remote_tip(target, head) is None:
            continue
        _fetch(target, head)
        if not _carries(target, head, result):
            continue
        if held is None or _is_ancestor(harness, held[1], theirs):
            held = (number, theirs, head)
    return held


def _unsettled(gh: GhRunner, number: int, tip: str) -> str:
    """What keeps the pull request from being taken at `tip`, or nothing."""
    head = json.loads(gh.run(["pr", "view", str(number), "--json", "headRefOid"]))["headRefOid"]
    if head != tip:
        return f"its head is still {head}"
    try:
        runs = json.loads(gh.run([
            "run",
            "list",
            "--commit",
            tip,
            "--event",
            "pull_request",
            "--limit",
            "1",
            "--json",
            "databaseId"]))
    except SyncError as exc:
        raise SyncError(f"#{number} is open at {tip}, but whether its checks run there cannot be read; a private "
                        f"target's token needs Actions read (README, The sync workflow): {exc}") from exc
    return "" if runs else "no pull_request run started there"


def _settle(target: Path, gh: GhRunner, branch: str, number: int, tip: str, base: str) -> None:
    """Hold the pull request to the stamped commit and its runs, pushing that commit again where GitHub has neither.

    A push seconds after the opening can be lost: the head stays at the first commit, or moves and starts no run.
    The same commit made again is a new push, and by then the opening is over.
    """
    for push in range(SETTLE_PUSHES):
        if push:
            _git(target, "checkout", "-q", "-B", branch, tip)
            _git(target, *IDENTITY, "commit", "-q", "--amend", "--no-edit")
            _push(target, branch, tip)
            tip = _git(target, "rev-parse", "HEAD").strip()
            _git(target, "checkout", "-q", base)
        for _ in range(SETTLE_READS):
            if not (problem := _unsettled(gh, number, tip)):
                return
            time.sleep(SETTLE_WAIT)
    raise SyncError(f"#{number} was pushed {SETTLE_PUSHES} times, last at {tip}, and {problem}; close it and run the "
                    "sync again")


def _ensure_trailer(target: Path, branch: str, number: int) -> str:
    """A rerun after a failure between `gh pr create` and the trailer push finishes that push; returns the tip."""
    remote = _remote_tip(target, branch)
    if remote is None:
        raise SyncError(f"#{number} is open for {branch} but origin has no such branch")
    _fetch(target, branch)
    if _has_trailer(target, _git(target, "log", "-1", "--format=%B", remote), f"PR: #{number}"):
        return remote
    _git(target, "checkout", "-q", "-B", branch, remote)
    return _add_trailer(target, branch, number, remote)


def open_sync_pr(
    target_checkout: Path,
    harness_commit: str,
    gh: GhRunner,
    *,
    payload: Path | None = None,
    harness: Path | None = None,
    run_url: str | None = None,
    asked: bool = False,
) -> SyncOutcome:
    """`harness` is the checkout whose history judges forward and older; by default the one holding `payload`. `asked`
    is a start that named this target: neither a hold nor a sync opened within the hour stops that one."""
    target = Path(target_checkout)
    payload = Path(payload) if payload is not None else Path(__file__).resolve().parent.parent / "payload"
    harness = Path(harness) if harness is not None else payload.parent
    if not re.fullmatch(r"[0-9a-f]{40}", harness_commit):
        raise SyncError(f"harness commit must be 40 hex characters, got {harness_commit!r}")
    if not (target / CONFIG).is_file():
        # Onboarding is the target's own change (its config); until then a sync has nothing to render from.
        return SyncOutcome("current", None, [], f"not onboarded (no {CONFIG}); nothing to sync")
    if not asked and _on_hold(target):
        return SyncOutcome("held", None, [], "its nights are paused, so it gets no sync until the pause ends")
    if _git(target, "status", "--porcelain", "--untracked-files=all"):
        raise SyncError("the target checkout is not clean, so what apply changed could not be told apart")
    base = _git(target, "branch", "--show-current").strip()
    if not base:
        raise SyncError("the target checkout is on a detached HEAD; check out the branch the sync is for")
    _check_forward(harness, target, harness_commit)

    # 1-2. Apply, then decide: a manifest whose only change is the commit it names is nothing to review, but a
    # first manifest is the drift gate's whole input and is.
    had_manifest = (target / MANIFEST).is_file()
    ignored = _ignored(target)
    try:
        # The base's file list, read from HEAD rather than the tree: apply has not vetted the manifest's path yet.
        old_files = _manifest_files_at_head(target) if had_manifest else None
        result = apply(payload, target, harness_commit)
        new = Manifest.read(target / MANIFEST)
        open_prs = _open_sync_prs(gh)
        _check_no_newer(harness, harness_commit, open_prs)
        landing = next(((number, why) for number, _ in open_prs if (why := _landing(gh, number))), None)
    except BaseException:
        # Nothing is committed before the branch exists, so a failure up to here hands the checkout back as found.
        _restore(target, ignored)
        raise
    if landing:
        # Not even a rerun's own pull request is touched: a push would move the head the night proved.
        _restore(target, ignored)
        return SyncOutcome("held", landing[0], [], landing[1])
    # A file that moves into or out of the manifest unwritten and undeleted, as one a config now keeps local, still
    # changes what the drift gate reads.
    current = (had_manifest and not result.written and not result.deleted
               and new is not None and old_files == new.files)
    branch = f"{PREFIX}{_short(harness_commit)}"

    if current:
        _restore(target, ignored)
        # Every open sync is stale now: merging one would move the target off a payload it already matches.
        note = (f"blueprint-harness {_short(harness_commit)} leaves this target current; this sync is stale "
                f"(https://github.com/{HARNESS}/commit/{harness_commit}).")
        stale = _close(gh, [number for number, _ in open_prs], note)
        # Read after apply has vetted the manifest's path, and after the restore has put the base's copy back.
        old = Manifest.read(target / MANIFEST)
        at = _short(old.harness_commit) if old else "none"
        return SyncOutcome("current", None, stale, f"current at its manifest's commit {at}; nothing to sync")

    others = [number for number, head in open_prs if head != branch]
    mine = [number for number, head in open_prs if head == branch]
    try:
        _stage(target, result)
        if mine and _remote_tip(target, branch) is not None:
            _fetch(target, branch)
            stale = not _carries(target, branch, result)
        else:
            stale = False
        replaced = (
            f"Main has moved since this sync to blueprint-harness {harness_commit} was opened, and the same "
            "payload now renders other files there; a new one replaces it.")
        if stale and not _close(gh, mine, replaced):
            _restore(target, ignored)
            return SyncOutcome("held", mine[0], [], f"a night is landing #{mine[0]}, so it stays open")
    except BaseException:
        _restore(target, ignored)
        raise
    if mine and not stale:
        # A rerun for the same commit: the pull request exists, so finish its trailer, supersede and settle it.
        _restore(target, ignored)
        tip = _ensure_trailer(target, branch, mine[0])
        _git(target, "checkout", "-q", base)
        superseded = _supersede(gh, others, mine[0], harness_commit)
        _settle(target, gh, branch, mine[0], tip, base)
        return SyncOutcome("opened", mine[0], superseded)

    try:
        held = None if stale else _holding(harness, target, harness_commit, open_prs, branch, result)
    except BaseException:
        _restore(target, ignored)
        raise
    if held is not None:
        number, theirs, head = held
        _restore(target, ignored)
        # A run that died past create left the held sync without its trailer, and no later run renames it.
        tip = _ensure_trailer(target, head, number)
        _git(target, "checkout", "-q", base)
        older = _supersede(gh, [n for n in others if n != number], number, theirs)
        _settle(target, gh, head, number, tip, base)
        return SyncOutcome(
            "held",
            number,
            older,
            f"#{number} already carries this payload at {_short(theirs)}; nothing to open")

    try:
        young = None if asked or stale else _young(gh, others)
    except BaseException:
        _restore(target, ignored)
        raise
    if young is not None:
        _restore(target, ignored)
        return SyncOutcome(
            "held",
            young,
            [],
            f"#{young} was opened within the hour, so a newer sync waits for a start after it")

    # 3-5. Branch from the checkout's HEAD, commit what is staged, publish.
    _git(target, "checkout", "-q", "-B", branch)
    message = commit_message(harness_commit, result.written, result.deleted, len(result.unchanged))
    _git(target, *IDENTITY, "commit", "-q", "-F", "-", stdin=message)
    _push(target, branch, _remote_tip(target, branch))  # a branch left by a run that died before create is ours

    # 6-7. Open the pull request, then name it in the commit: the number exists only once the pull request does.
    subject = message.split("\n", 1)[0]
    url = gh.run([
        "pr",
        "create",
        "--base",
        base,
        "--head",
        branch,
        "--title",
        subject,
        "--body",
        pr_body(harness_commit, result.written, result.deleted, run_url, result.replaced)])
    found = re.search(r"/pull/(\d+)\s*$", url.strip())
    if found is None:
        raise SyncError(f"gh pr create printed no pull request URL: {url.strip()!r}")
    number = int(found.group(1))
    tip = _add_trailer(target, branch, number, _git(target, "rev-parse", "HEAD").strip())
    _git(target, "checkout", "-q", base)

    # 8. Only now is there a newer pull request for the older ones to point at.
    superseded = _supersede(gh, others, number, harness_commit)
    _settle(target, gh, branch, number, tip, base)
    return SyncOutcome("opened", number, sorted([*superseded, *mine]))
