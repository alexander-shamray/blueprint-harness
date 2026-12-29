"""Which action pins this repository keeps are behind the newest release, and the one issue that says so.

Dependabot does not do this here: its runs get no repository secret, so the required `rulesets` check is red on every
pull request it would open (docs/harness-local.md, *Residuals*).
"""

import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

USES = re.compile(r"^\s*(?:-\s+)?uses:\s*([^\s#]+)(?:\s+#\s*(\S+))?")
PINNED = re.compile(r"([\w.-]+/[\w.-]+)((?:/[\w.-]+)*)@([0-9a-f]{40})")
# A release is a tag of three numbers: a moving `v7`, a prerelease and `codeql-bundle-v2.27.7` are none.
RELEASE = re.compile(r"([0-9a-f]{40})\trefs/tags/(v(\d+)\.(\d+)\.(\d+))(\^\{\})?")
# `gh-issue-owned.sh` admits this title, so /dispatch may launch the issue: no text from outside this repository goes
# in it or the body but a tag `RELEASE` matched and a commit.
TITLE = "Action pins are behind their newest release"
AUTHOR = "app/github-actions"
LIMIT = 1000
TRIES = 3
# How old a published release is before it is offered: a bad one is most often found, and withdrawn, in its first days.
AGE = timedelta(days=7)


class PinError(Exception):
    """A read or a write that did not succeed."""


def scanned(root: Path) -> list[Path]:
    """Every workflow and action file whose pins move here: the payload's, and this repository's own. A root workflow
    the payload also ships is rendered from it, so the sync moves that one."""
    payload = root / "payload"
    found = [path for base in (payload / ".github", root / ".github") for path in sorted(base.rglob("*"))
             if path.suffix in (".yml", ".yaml")]
    return [path for path in found if path.is_relative_to(payload) or not (payload / path.relative_to(root)).exists()]


def pins(root: Path) -> list[tuple[str, str, str, str]]:
    """Each step's action from another repository: `path:line`, its repository, its commit and the tag beside it, the
    commit empty for one named by anything else."""
    found = []
    for path in scanned(root):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            uses = USES.match(line)
            if not uses:
                continue
            action = uses[1].strip("'\"")
            if action.startswith(("./", "docker://")):
                continue
            where, pinned = f"{path.relative_to(root).as_posix()}:{number}", PINNED.fullmatch(action)
            repo = pinned[1] if pinned else "/".join(action.split("@")[0].split("/")[:2])
            found.append((where, repo, pinned[3] if pinned else "", uses[2] or ""))
    return found


def ls_remote(repo: str) -> str:
    try:
        done = subprocess.run(
            ["git", "ls-remote", "--tags", f"https://github.com/{repo}", "v*.*.*"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        raise PinError(f"{repo}: its tags took over 60 s") from None
    if done.returncode:
        raise PinError(f"{repo}: its tags could not be read")
    return done.stdout


def published(repo: str) -> dict[str, datetime]:
    """When each of the repository's last hundred releases was published, by its tag; no draft and no prerelease."""
    try:
        listed = run_gh([
            "api",
            f"repos/{repo}/releases?per_page=100",
            "--jq",
            '.[] | select((.draft or .prerelease) | not) | "\\(.published_at) \\(.tag_name)"'])
    except subprocess.TimeoutExpired:
        raise PinError(f"{repo}: its releases took over 60 s") from None
    return {tag: datetime.fromisoformat(at) for at, tag in (line.split(" ", 1) for line in listed.splitlines())}


def newest(listing: str, dates: dict[str, datetime], now: datetime) -> tuple[str, str, dict[str, str]] | None:
    """The highest version a tag listing holds that was published as a release `AGE` or longer ago, as its tag and
    commit, and the commit of each higher tag, held back; an annotated tag's commit is its `^{}` line."""
    commits, versions = {}, {}
    for line in listing.splitlines():
        found = RELEASE.fullmatch(line)
        if found:
            commit, tag, *version, peeled = found.groups()
            versions[tag] = tuple(map(int, version))
            if peeled or tag not in commits:
                commits[tag] = commit
    aged = [tag for tag in versions if tag in dates and now - dates[tag] >= AGE]
    if not aged:
        return None
    tag = max(aged, key=versions.__getitem__)
    return tag, commits[tag], {one: commits[one] for one in versions if versions[one] > versions[tag]}


def released(repo: str, tags, dates, now, sleep) -> tuple[str, str, dict[str, str]] | None:
    for attempt in range(1, TRIES + 1):
        try:
            return newest(tags(repo), dates(repo), now)
        except PinError:
            if attempt < TRIES:
                sleep(attempt * 5)
    return None


def behind(root: Path, tags=ls_remote, dates=published, now=None, sleep=time.sleep) -> list[str]:
    """A line a pin that is not its action's newest release of `AGE` or older, and one an action whose releases could
    not be read. A pin already on a tag held back is left alone, never moved down."""
    now = now or datetime.now(timezone.utc)
    found = pins(root)
    if not found:
        raise PinError("no pinned action was found, so nothing was compared")
    lines, repos = [], sorted({repo for _, repo, _, _ in found})
    # Read together: each is a wait on GitHub, and none depends on another.
    with ThreadPoolExecutor(max_workers=4) as pool:
        releases = list(pool.map(lambda repo: released(repo, tags, dates, now, sleep), repos))
    for repo, release in zip(repos, releases):
        if release is None:
            lines.append(f"`{repo}`: no release {AGE.days} days old or older could be read")
            continue
        tag, commit, held = release
        known = {**held, tag: commit}
        for where, one, pinned, named in found:
            if one != repo or pinned and pinned == known.get(named):
                continue
            # A tag moved after its release keeps the release's date, so the commit now under it is nobody's to take.
            if pinned and named in known:
                line = f"at {named}, whose tag is now `{known[named]}`: the pin is wrong or the tag was moved"
            else:
                line = f"at {named or 'no tag'}, newest {tag} (`{commit}`)"
            lines.append(f"`{where}`: `{repo}` {line}")
    return lines


def body(lines: list[str], run_url: str) -> str:
    rows = "\n".join(f"- {line}" for line in lines)
    return f"""Pins that are not their action's newest release published {AGE.days} days ago or longer, or whose releases \
could not be read:

{rows}

Severity: medium.

Move every copy of a pin together, the commit and the tag beside it, and leave the rendered root to the next sync \
(docs/harness-local.md, *Residuals*). Read the release notes between the two versions first. Leave a pin whose line says \
its tag was moved: the owner decides that one.

Filed by `.github/workflows/action-pins.yml`, which rewrites this list each week while the issue is open: {run_url}
"""


def run_gh(args: list[str], text: str | None = None) -> str:
    done = subprocess.run(
        ["gh", *args],
        input=text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False)
    if done.returncode:
        raise PinError(f"gh {' '.join(args[:2])} exited {done.returncode}: {done.stderr.strip()}")
    return done.stdout


def file(lines: list[str], run_url: str, gh=run_gh, title: str = TITLE, wording=body) -> str:
    """File the one issue of `title`, or rewrite the open one's list; what was done. Another author's issue silences
    nothing."""
    listed = json.loads(gh([
        "issue",
        "list",
        "--state",
        "open",
        "--label",
        "harness",
        "--limit",
        str(LIMIT),
        "--json",
        "number,title,author"]))
    if len(listed) >= LIMIT:
        raise PinError("the issue list reached its limit and may be cut")
    number = next(
        (issue["number"] for issue in listed
         if issue["title"] == title and issue["author"]["login"] == AUTHOR),
        None)
    if number:
        gh(["issue", "edit", str(number), "--body-file", "-"], wording(lines, run_url))
        return f"rewrote #{number}"
    return "filed " + gh(
        [
            "issue",
            "create",
            "--title",
            title,
            "--label",
            "bug",
            "--label",
            "medium",
            "--label",
            "harness",
            "--body-file",
            "-"],
        wording(lines, run_url)).strip()


def run(root: Path, run_url: str | None) -> int:
    """Print what is behind; with a run's URL, file it. 0 when nothing is behind or it was filed, 1 otherwise."""
    try:
        lines = behind(root)
        print("\n".join(lines) or f"no action pin is behind a release {AGE.days} days old or older")
        if lines and run_url:
            print(file(lines, run_url))
            return 0
    except (PinError, subprocess.TimeoutExpired) as error:
        print(f"::error::{error}")
        return 1
    return 1 if lines else 0
