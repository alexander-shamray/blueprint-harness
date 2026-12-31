"""A sync pull request: `list`, `verify`, `review-diff`, `local-suites`, `run-local-suites` and `required-checks`.

A branch name proves nothing, so `verify` repeats CI's drift gate checks, rendered settings included, before a sync is
reviewed or launched. What it reads is data, and a read it cannot complete fails (docs/harness-boundaries.md).
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import types
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import dispatch_board
import gh_limit
import issue_decisions
from dispatch_board import path_which, run_bounded
from issue_decisions import FOOTER, FOOTER_LINE

# harness_sync/pr.py writes these and the footer; harness_sync/tests/test_sync_pr_constants.py holds them equal.
HARNESS_REPO = "alexander-shamray/blueprint-harness"
SYNC_HEAD = re.compile(r"chore/harness-sync-[0-9a-f]{7}")

# harness_sync/copies.py opens a pull request from this branch, in the one repository whose checkout holds this script
# beside the others; no sync carries it.
COPIES_HEAD = re.compile(r"chore/target-config-copies")
COPIES_LANDER = "copies_land.py"

OID = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-f]{64}")
MANIFEST = ".harness/manifest.json"
CONFIG = ".harness/config.json"
SETTINGS = ".claude/settings.json"
RENDER = ".harness/render.py"
BASE_SETTINGS = ".harness/settings.base.json"
# harness_sync apply regenerates a target's setup documents with the generator it writes: the setup gate's step on
# the head judges their content, from inputs this proof holds to the payload or to the target's unchanged base.
SETUP_GENERATOR = ".github/setup-gate/setup_docs.py"
SETUP_MANIFEST = "setup/manifest.json"
SETUP_DOCUMENT = re.compile(r"docs/setup/[^/]+\.md|mkdocs\.yml")
MAIN = "refs/remotes/origin/main"
REVIEW_DIR ="artifacts/review"
ROOT = Path(__file__).resolve().parents[2]
GH_TIMEOUT = 60
GIT_TIMEOUT = 120
LIST_LIMIT = "200"
RULES_LIMIT = 100
CHECKS_TIMEOUT = 600
RETRY_WAITS = (2, 8)  # seconds before the second and the third try of a network read
CHECKS_OF = re.compile(r"the checks of ([0-9a-f]{40})")
GIT_BASH = "git-bash"  # an argv's first word `run` resolves to Git's bash, never the first bash on PATH
CITATIONS = 50
# The events whose run tests the head it is listed under. The merge-time guard's is dispatched on `main`, so it is
# listed under a commit of `main` while it tests a pull request.
CI_EVENTS = ("pull_request", "push")
CI_POLL, CI_WAIT = 20, 1800  # seconds between two reads of a job still running, and until its suites run here instead
PARALLEL = 4
LOAD_AGE = 15  # seconds a reading of the machine's load stands for, since taking one takes some two
TEXT_CAP = 300
# Payload suites whose subject is every command or grant in the checkout, the target's own included: they run from
# the checkout, since CI is not the only place to meet a local command they refuse. test_pr_helpers.py and
# test_ship_landing_method.py each hold one command-walking case among cases that test a helper, and the first
# runs for minutes: they stay in CI, and a local command they would refuse is met there.
COMMAND_WALKERS = tuple(f".claude/scripts/{name}" for name in
                        ("test_command_grants.py", "test_command_runbooks.py", "test_grants_name_existing_helpers.py"))


class Refusal(Exception):
    """A read that did not complete, or an argument refused; the message is the one line printed."""


def run(argv, cwd=None, timeout=GH_TIMEOUT):
    """The one runner every gh, git and bash call goes through; a suite swaps it. Returns (code, stdout, stderr).

    `GIT_BASH` is Git's bash, never the first on PATH: on Windows that can be WSL's, which runs no helper here."""
    try:
        exe = dispatch_board.git_bash() if argv[0] == GIT_BASH else path_which(argv[0])
    except dispatch_board.Refusal as error:
        raise Refusal(str(error)) from None
    if not exe:
        raise Refusal(f"no {argv[0]} on PATH")
    try:
        code, out, err = run_bounded([exe, *argv[1:]], cwd or ROOT, timeout)
    except subprocess.TimeoutExpired:
        raise Refusal(f"{argv[0]} {' '.join(argv[1:3])} took over {timeout} s") from None
    except OSError as error:
        raise Refusal(f"could not start {argv[0]}: {error}") from None
    return code, _text(out), _text(err)


def _text(data):
    """Bytes as text mode reads them: UTF-8, with line endings folded to `\\n`, which the readers here expect."""
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def _line(text, cap=200):
    return " ".join(text.split())[:cap]


def _name(path):
    """A path read from the head, safe to print: its author chose the text, and git allows a newline in a name."""
    return path[:200] if path.isprintable() else _line(repr(path), 80)


def read(argv, timeout=GH_TIMEOUT):
    """The stdout of a command that exited 0. A `gh` call and a `git fetch` cross the network, so each is tried once
    more after each of `RETRY_WAITS`: one dropped connection is not a failed proof."""
    waits = RETRY_WAITS if argv[0] == "gh" or argv[:2] == ["git", "fetch"] else ()
    for wait in (*waits, None):
        try:
            code, out, err = run(argv, timeout=timeout)
            if code == gh_limit.CODE:
                # Asked again within the hour it is refused again.
                wait = None
            if code:
                raise Refusal(f"{argv[0]} {' '.join(argv[1:3])} failed: {_line(err or out)}")
            return out
        except Refusal:
            if wait is None:
                raise
            time.sleep(wait)


def read_json(argv):
    try:
        return json.loads(read(argv))
    except ValueError:
        raise Refusal(f"{argv[0]} {' '.join(argv[1:3])} returned no JSON") from None


def _glob_regex(glob):
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out))


def glob_match(glob, path):
    """Copy of harness_sync.apply's matcher; the payload cannot import it, and a harness test holds them equal."""
    return _glob_regex(glob).fullmatch(path) is not None


def is_sync_body(body):
    """The body's last line is the footer pr_body writes, with or without a run link; a CRLF body counts.

    Below it `issue_decisions.py record` may have put one section, read past where it holds decision entries alone."""
    text = body.replace("\r\n", "\n").rstrip()
    above, heading, section = text.rpartition(f"\n{issue_decisions.HEADING}\n")
    if heading and all(not line or issue_decisions.ENTRY_RE.fullmatch(line) for line in section.split("\n")):
        text = above.rstrip()
    return FOOTER_LINE.fullmatch(text.rpartition("\n")[2]) is not None


def sync_rows():
    """Open same-repository pull requests into main from a sync branch with the sync footer, oldest first."""
    return _synced(_open_pulls())


def _synced(raw):
    return [row for row in _rows(raw, SYNC_HEAD) if is_sync_body(row.pop("body"))]


def _open_pulls():
    raw = read_json([
        "gh",
        "pr",
        "list",
        "--state",
        "open",
        "--base",
        "main",
        "--limit",
        LIST_LIMIT,
        "--json",
        "number,headRefName,headRefOid,baseRefName,isCrossRepository,body"])
    if not isinstance(raw, list):
        raise Refusal("gh pr list returned no list")
    if len(raw) >= int(LIST_LIMIT):
        # A list cut at its limit drops the oldest, and a sync dropped from it would be refused as no sync at all.
        raise Refusal(f"gh pr list returned {len(raw)} open pull requests, its --limit {LIST_LIMIT}, so it may be cut")
    return raw


def _rows(raw, heads):
    """The same-repository pull requests into main from a branch `heads` matches, oldest first, each with its body."""
    rows = []
    for pr in raw:
        if not isinstance(pr, dict):
            continue
        number, head, oid, body = (pr.get(k) for k in ("number", "headRefName", "headRefOid", "body"))
        if (isinstance(number, int) and not isinstance(number, bool) and isinstance(head, str)
                and isinstance(oid, str) and isinstance(body, str) and pr.get("isCrossRepository") is False
                and pr.get("baseRefName") == "main" and heads.fullmatch(head) and OID.fullmatch(oid)):
            rows.append({"number": number, "head": head, "oid": oid, "body": body})
    return sorted(rows, key=lambda r: r["number"])


def _plain_path(path):
    """A manifest path is data: a relative POSIX path of plain segments, never one git or a URL could read as more."""
    if not isinstance(path, str) or not path or path.startswith(("/", "-")) or path.endswith("/"):
        return False
    if "\\" in path or ":" in path or any(ord(c) < 32 or ord(c) == 127 for c in path):
        return False
    return not any(seg in ("", ".", "..") or seg.lower() == ".git" for seg in path.split("/"))


def parse_manifest(text, where):
    try:
        raw = json.loads(text)
    except ValueError:
        raise Refusal(f"{where}: {MANIFEST} is not JSON") from None
    if not isinstance(raw, dict) or set(raw) != {"harness_commit", "files"}:
        raise Refusal(f"{where}: {MANIFEST} must be an object with exactly harness_commit and files")
    commit, files = raw["harness_commit"], raw["files"]
    if not isinstance(commit, str) or not OID.fullmatch(commit):
        raise Refusal(f"{where}: harness_commit must be 40 lowercase hex characters")
    if not isinstance(files, dict):
        raise Refusal(f"{where}: {MANIFEST} files must be an object")
    for path, digest in files.items():
        if not _plain_path(path) or path == CONFIG:
            raise Refusal(f"{where}: manifest path {_line(repr(path), 80)} is not a plain relative path to a managed file")
        if not isinstance(digest, str) or not HASH.fullmatch(digest):
            raise Refusal(f"{where}: manifest path {path} has no 64-hex hash")
    return commit, set(files)


def manifest_at(rev, where):
    return parse_manifest(read(["git", "show", f"{rev}:{MANIFEST}"]), where)


def fetch_head(number, pin=None):
    """The listed row's head, fetched and confirmed to be the listed oid; every later read is by that oid.

    With `pin`, the listing and the fetch must each be that oid: a session that checked a head out proves that one.
    """
    row = next((r for r in sync_rows() if r["number"] == number), None)
    if row is None:
        raise Refusal(f"#{number} is not a sync pull request: an open, same-repository pull request into main, "
                      f"from a {SYNC_HEAD.pattern} branch, whose body ends with the sync footer")
    if pin is not None and row["oid"] != pin:
        raise Refusal(f"#{number}: the listed head {row['oid']} is not the pinned oid {pin}; it moved")
    # This call's own ref, never FETCH_HEAD or one keyed by the number alone: another call in this checkout, on this
    # pull request or another, would rewrite it between the fetch and the read, or hold its lock.
    ref = f"refs/sync-pr/{number}-{os.getpid()}"
    try:
        read(
            ["git", "fetch", "-q", "--no-tags", "--no-write-fetch-head", "origin", f"+refs/heads/{row['head']}:{ref}"],
            GIT_TIMEOUT)
        fetched = read(["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"]).strip()
    finally:
        run(["git", "update-ref", "-d", ref])  # best effort: a ref left behind only keeps its commits from gc
    if pin is not None and fetched != pin:
        raise Refusal(f"#{number}: the fetched head {fetched} is not the pinned oid {pin}; it moved")
    if fetched != row["oid"]:
        raise Refusal(f"#{number}: the fetched head {fetched} is not the listed oid {row['oid']}; it moved")
    read(
        [
            "git",
            "fetch",
            "-q",
            "--no-tags",
            "--no-write-fetch-head",
            "origin",
            "+refs/heads/main:refs/remotes/origin/main"],
        GIT_TIMEOUT)
    return row["oid"]


def base_of(oid):
    """The commit the pull request was cut from, and the manifest it held there: (None, set()) before a first sync."""
    base = read(["git", "merge-base", MAIN, oid]).strip()  # the full name: a branch or tag origin/main shadows it
    if not OID.fullmatch(base):
        raise Refusal("git merge-base returned no commit")
    if not read(["git", "ls-tree", "--full-tree", "-z", base, "--", MANIFEST]):
        return base, None, set()
    commit, paths = manifest_at(base, "origin/main")
    return base, commit, paths


def changed_paths(base, oid):
    """{path: status} the head changes against its base, by name and without renames."""
    tokens = read(["git", "diff", "--name-status", "-z", "--no-renames", base, oid]).split("\0")
    return {tokens[i + 1]: tokens[i] for i in range(0, len(tokens) - 1, 2)}


def head_blobs(oid):
    found = {}
    for entry in read(["git", "ls-tree", "--full-tree", "-r", "-z", oid], GIT_TIMEOUT).split("\0"):
        meta, _, path = entry.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob" and OID.fullmatch(parts[2]):
            found[path] = parts[2]  # the blob id alone: apply writes no mode, so 100755 arrives as 100644
    return found


def payload_blobs(commit):
    tree = read_json(["gh", "api", f"repos/{HARNESS_REPO}/git/trees/{commit}?recursive=1"])
    if not isinstance(tree, dict) or not isinstance(tree.get("tree"), list):
        raise Refusal("the payload tree has no entries")
    if tree.get("truncated") is not False:
        raise Refusal(f"the payload tree at {commit} is truncated (or does not say it is not), so it cannot be compared")
    found = {}
    for entry in tree["tree"]:
        path = entry.get("path") if isinstance(entry, dict) else None
        sha = entry.get("sha") if isinstance(entry, dict) else None
        if (isinstance(path, str) and path.startswith("payload/") and entry.get("type") == "blob"
                and isinstance(sha, str) and OID.fullmatch(sha)):
            found[path[len("payload/"):]] = sha
    return found


def on_harness_main(commit):
    compare = read_json(["gh", "api", f"repos/{HARNESS_REPO}/compare/main...{commit}"])
    status = compare.get("status") if isinstance(compare, dict) else None
    if status not in ("behind", "identical"):
        raise Refusal(f"harness_commit {commit} is not on the harness's main (compare says {status!r})")


def main_commit():
    """The harness commit main's manifest names, or None before a first sync."""
    if not read(["git", "ls-tree", "--full-tree", "-z", MAIN, "--", MANIFEST]):
        return None
    return manifest_at(MAIN, "origin/main")[0]


def config_globs(ref):
    """(local, exclude) of the config at `ref`, which the head is proved not to change."""
    try:
        raw = json.loads(read(["git", "show", f"{ref}:{CONFIG}"]))
    except ValueError:
        raise Refusal(f"cannot read the base's {CONFIG}: it is not JSON") from None
    if not isinstance(raw, dict):
        raise Refusal(f"cannot read the base's {CONFIG}: it is not an object")
    found = []
    for key in ("local", "exclude"):
        globs = raw.get(key, [])
        if not isinstance(globs, list) or not all(isinstance(g, str) for g in globs):
            raise Refusal(f"cannot read the base's {CONFIG}: {key!r} is not a list of globs")
        found.append(globs)
    return found[0], found[1]


def folded(globs, path):
    """apply folds case in its protection of a local path, since any filesystem may."""
    return any(glob_match(g.lower(), path.lower()) for g in globs)


def unlisted(payload, paths, local, exclude):
    """Failures for each payload file apply would have delivered that the manifest does not list: drift_gate's rule."""
    if payload is None or local is None:
        return []  # an unread tree or config is already a failure
    return [f"{_name(rel)} is a payload file but the manifest does not list it" for rel in sorted(payload)
            if rel not in (SETTINGS, MANIFEST, CONFIG) and rel not in paths
            # A local glob folded, as apply's write path matches it; an exclude glob exactly, as apply's walk does.
            and not folded(local, rel) and not any(glob_match(g, rel) for g in exclude)]


def settings_problem(oid, paths, payload, in_head):
    """Why the head's settings.json is not what the proved renderer renders, or None: drift_gate's check, on blobs.

    The head is anyone's branch, so its renderer runs only once it is the payload's at a commit on the harness's main
    and only from the bytes at the oid. `payload` is None while that is unproved.
    """
    if payload is None:
        return f"{SETTINGS} not checked: the payload is not proved"
    for path in (RENDER, BASE_SETTINGS):
        if path not in paths or path not in payload or in_head.get(path) != payload[path]:
            return f"{SETTINGS} not checked: {path} is not the manifest's and the payload's"
    if SETTINGS not in in_head:
        return f"{SETTINGS} is missing from the head"
    module = types.ModuleType("_harness_render")
    try:
        exec(compile(read(["git", "show", f"{oid}:{RENDER}"]), RENDER, "exec"), module.__dict__)
        settings = json.loads(read(["git", "show", f"{oid}:{BASE_SETTINGS}"]))
        # Main's config, not the base's: the drift gate renders with the config of the tree it checks.
        cfg = types.SimpleNamespace(settings=json.loads(read(["git", "show", f"{MAIN}:{CONFIG}"])).get("settings", {}))
        want = module.dump_settings(module.render_settings(settings, cfg))
        have = read(["git", "show", f"{oid}:{SETTINGS}"])
    except Exception as error:  # a renderer that fails, or a read that does, is a finding and never a pass
        return f"cannot render {SETTINGS}: {_line(repr(error))}"
    if have.replace("\r\n", "\n") != want.replace("\r\n", "\n"):
        return f"{SETTINGS} is not what {RENDER} renders from {BASE_SETTINGS} and main's {CONFIG}"
    return None


def prove(number, pin=None):
    """(failures, head): one line per failure; none means the checks below hold, not that the sync is whole.

    The manifest's hashes are the drift gate's alone. `head` holds the oid judged.
    """
    try:
        oid = fetch_head(number, pin)
        commit, paths = manifest_at(oid, f"#{number}")
    except Refusal as error:
        return [str(error)], None
    head = {"oid": oid, "commit": commit, "paths": paths}
    failures = []
    on_main = False
    try:
        on_harness_main(commit)
        on_main = True
    except Refusal as error:
        failures.append(f"cannot prove harness_commit is on the harness's main: {error}")
    payload, in_head = None, {}  # None while unread, which is itself a failure
    try:
        payload, in_head = payload_blobs(commit), head_blobs(oid)
        for path in sorted(paths - {SETTINGS}):
            if path not in payload:
                failures.append(f"{path}: not in the payload at {commit}")
            elif path not in in_head:
                failures.append(f"{path}: in the manifest but not on the head")
            elif in_head[path] != payload[path]:
                failures.append(f"{path} differs from the payload at {commit} (head {in_head[path]}, "
                                f"payload {payload[path]})")
    except Refusal as error:
        payload = None
        failures.append(f"cannot compare the managed files with the payload tree: {error}")
    try:
        base, old_commit, old = base_of(oid)
        changed = changed_paths(base, oid)
        # The drift gate judges against main's tip, which may be past the commit the head was cut from.
        tip = main_commit()
    except Refusal as error:
        failures.append(f"cannot read what the head changes: {error}")
        return failures, head
    head.update(base=base, old_commit=old_commit, old=old)
    problem = settings_problem(oid, paths, payload if on_main else None, in_head)
    if problem:
        failures.append(problem)
    try:
        local, exclude = config_globs(MAIN)
    except Refusal as error:
        local = exclude = None
        failures.append(str(error))
    failures += unlisted(payload, paths, local, exclude)
    if local is not None:
        failures += [f"{_name(path)} is excluded or local to this target but the manifest lists it"
                     for path in sorted(paths) if folded((*local, *exclude), path)]
    if tip is not None:
        try:
            compare = read_json(["gh", "api", f"repos/{HARNESS_REPO}/compare/{tip}...{commit}"])
            status = compare.get("status") if isinstance(compare, dict) else None
            if status not in ("ahead", "identical"):
                failures.append(f"harness_commit {commit} is older than the base's {tip} "
                                f"(compare says {status!r}); a sync only moves forward")
        except Refusal as error:
            failures.append(f"cannot prove the sync moves forward from {tip}: {error}")
    for path, status in sorted(changed.items()):
        if path == CONFIG:
            failures.append(f"{CONFIG} is edited; the sync never touches the target's own config")
        elif local is not None and folded(local, path):
            failures.append(f"{_name(path)} is local to this target; a sync neither writes nor deletes it")
        elif path in paths or path == MANIFEST:
            continue
        elif (SETUP_DOCUMENT.fullmatch(path) and status != "D" and SETUP_GENERATOR in paths
              and SETUP_MANIFEST in in_head and SETUP_MANIFEST not in changed):
            continue
        elif path in old:
            if status != "D":
                failures.append(f"{_name(path)} left the manifest but was changed, not deleted")
        else:
            failures.append(f"{_name(path)} is changed but is outside the manifest")
    # The diff omits an unchanged file, so a dropped one the head kept is read from the head's tree: apply deletes
    # every path that leaves the manifest unless a local glob keeps it, an excluded one included.
    if local is not None:
        failures += [f"{_name(path)} left the manifest but is still on the head; apply deletes it"
                     for path in sorted(old - paths - {MANIFEST})
                     if path in in_head and path not in changed and not folded(local, path)]
    return failures, head


def verify(number, pin=None):
    """(failures, harness commit) of `prove`."""
    failures, head = prove(number, pin)
    return failures, head["commit"] if head else None


def _citations(ref, path, managed):
    """`file:line: text` for each line of a tracked file outside the managed set that names `path`, as `ref` holds it.

    `ref` is main's tip, not the head: a sync never changes a local file, and the head is not rebased, so its copy
    can still hold a line the target's own fix has since removed.
    """
    code, out, err = run(["git", "grep", "--no-color", "-z", "-n", "-I", "-F", "-e", path, ref], timeout=GIT_TIMEOUT)
    if code not in (0, 1):
        raise Refusal(f"git grep failed: {_line(err)}")
    found = []
    for record in out.split("\n"):
        parts = record.split("\0", 2)
        if len(parts) != 3 or not parts[1].isdigit():
            continue
        name = parts[0][len(ref) + 1:] if parts[0].startswith(f"{ref}:") else parts[0]
        if name not in managed and name != MANIFEST:
            found.append(f"{_name(name)}:{parts[1]}: {_line(parts[2], TEXT_CAP)}")
    return found


def review_text(number, head):
    """The review input for the head `prove` judged; `head` is what it returned, never a second fetch."""
    oid, commit, paths = head["oid"], head["commit"], head["paths"]
    base, old_commit, old = head["base"], head["old_commit"], head["old"]
    managed = paths | old | {MANIFEST}
    every = changed_paths(base, oid)
    changed = {p: s for p, s in every.items() if p in managed}
    setup = sorted(p for p, s in every.items() if p not in managed and SETUP_DOCUMENT.fullmatch(p) and s != "D")
    written = sorted(p for p, s in changed.items() if s != "D")
    deleted = sorted(p for p, s in changed.items() if s == "D")
    lines = [f"# Sync pull request #{number}, head {oid}", "", "## Harness commits", ""]
    if old_commit is None:
        lines.append(f"From: none (a first sync)\nTo:   {commit}")
    else:
        compare = read_json(["gh", "api", f"repos/{HARNESS_REPO}/compare/{old_commit}...{commit}"])
        commits = compare.get("commits") if isinstance(compare, dict) else None
        if not isinstance(commits, list):
            raise Refusal("the harness compare returned no commits")
        lines += [f"From: {old_commit}", f"To:   {commit}", "", "Subjects between them:"]
        for entry in (e for e in commits if isinstance(e, dict)):
            body = entry.get("commit")
            message = body.get("message") if isinstance(body, dict) else None
            subject = message.split("\n", 1)[0] if isinstance(message, str) else "(no subject)"
            sha = entry.get("sha")
            lines.append(f"- {sha[:7] if isinstance(sha, str) and OID.fullmatch(sha) else '(no sha)'} "
                         f"{_line(subject, TEXT_CAP)}")
        total = compare.get("total_commits")
        if isinstance(total, int) and total > len(commits):
            lines.append(f"... and {total - len(commits)} more commits not listed (compare returns at most 250)")
    lines += ["", f"## Managed paths written ({len(written)}), by name only", ""] + [f"- {p}" for p in written]
    if setup:
        lines += ["", f"## Setup documents regenerated ({len(setup)}), by name only; the setup gate judges them", ""]
        lines += [f"- {p}" for p in setup]
    # A path new to the manifest that the base's tree already held, with other content.
    replaced = [p for p in written if p not in old and p != MANIFEST and changed[p] != "A"]
    if replaced:
        lines += ["", f"## Replaced ({len(replaced)}), the target's own until now", ""] + [f"- {p}" for p in replaced]
    lines += ["", f"## Managed paths deleted ({len(deleted)})", ""]
    for path in deleted:
        lines.append(f"- {path}")
        cites = _citations(MAIN, path, managed) if path != MANIFEST else []
        lines += [f"    {c}" for c in cites[:CITATIONS]]
        if len(cites) > CITATIONS:
            lines.append(f"    ... and {len(cites) - CITATIONS} more lines name it")
    lines += ["", f"## Diff of {SETTINGS}", ""]
    lines.append(read(["git", "diff", "--no-color", "--no-ext-diff", base, oid, "--", SETTINGS]).rstrip("\n")
                 or "(unchanged)")
    return "\n".join(lines) + "\n"


def review_target(raw):
    """The file review-diff may write: a .diff directly under artifacts/review, in this checkout."""
    path = Path(raw)
    path = path if path.is_absolute() else ROOT / path
    link = linked_below(ROOT, REVIEW_DIR)
    if link is not None:
        raise Refusal(f"review-diff writes under {REVIEW_DIR}/ only where no part of it is a link, and {link} is one")
    allowed = (ROOT / REVIEW_DIR).resolve()
    if path.suffix != ".diff" or path.resolve().parent != allowed:
        raise Refusal(f"review-diff writes only a .diff file directly under {REVIEW_DIR}/, not {raw}")
    return path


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


def _config():
    try:
        config = json.loads((ROOT / CONFIG).read_text(encoding="utf-8"))
        if isinstance(config, dict):
            return config
    except (OSError, ValueError):
        pass
    raise Refusal(f"cannot read {CONFIG}")


def _is_globs(value):
    return isinstance(value, list) and all(isinstance(g, str) for g in value)


def _matches(globs, path):
    return any(glob_match(g.lower(), path.lower()) for g in globs)


def local_suites():
    """Suites to run from the checkout: tracked test_*.py files `local` matches, minus payload/, and the
    payload suites that walk the target's local commands (COMMAND_WALKERS), where the checkout tracks them."""
    globs = _config().get("local", [])
    if not _is_globs(globs):
        raise Refusal(f"cannot read the `local` globs of {CONFIG}")
    found = set()
    for path in read(["git", "ls-files", "-z"]).split("\0"):
        name = path.rsplit("/", 1)[-1]
        # The harness's own payload suites need a rendered root; CI runs them there, and a harness sync takes this.
        if (re.fullmatch(r"test_[^/]*\.py", name) and not path.lower().startswith("payload/")
                and _matches(globs, path)):
            found.add(path)
        elif path in COMMAND_WALKERS:
            found.add(path)
    return sorted(found)


def suite_rules():
    """The config's `local_suites`: ({CI job: the globs of the suites it runs}, the globs of those that run alone)."""
    rules = _config().get("local_suites", {})
    jobs, alone = (rules.get("ci", {}), rules.get("alone", [])) if isinstance(rules, dict) else (None, None)
    if not isinstance(jobs, dict) or not all(map(_is_globs, (*jobs.values(), alone))):
        raise Refusal(f"cannot read the `local_suites` of {CONFIG}")
    return jobs, alone


def _listed(path, key):
    """The whole list GitHub holds at `path`; one short of its own count is refused, since a run may be missing."""
    answer = read_json(["gh", "api", f"repos/{{owner}}/{{repo}}/{path}per_page=100"])
    rows = answer.get(key) if isinstance(answer, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows) or answer.get(
            "total_count") != len(rows):
        raise Refusal(f"the {key} at {path} did not arrive whole")
    return rows


def _own(flow):
    """Whether a workflow run's head is in this repository, and not in a fork whose pull request is at the commit."""
    head, base = ((flow.get(key) or {}).get("full_name") for key in ("head_repository", "repository"))
    return bool(head) and head == base


def ci_jobs(pin, names):
    """{job: (`passed`, `failed`, `running` or `unread`, its run's address)}, of each workflow's newest run at `pin`.

    By the commit alone, never the branch or the time, and by this repository's own runs, never a fork's. Anything
    but a settled pass or failure is `unread`, a job two workflows share included, since nothing says then which of
    the two runs the suites."""
    newest, found, going = {}, {name: [] for name in names}, None
    for flow in _listed(f"actions/runs?head_sha={pin}&", "workflow_runs"):
        if flow.get("head_sha") == pin and flow.get("event") in CI_EVENTS and _own(flow):
            kept = newest.setdefault(flow["workflow_id"], flow)
            newest[flow["workflow_id"]] = max(kept, flow, key=lambda each: each["run_number"])
    for flow in newest.values():
        ended, address = flow.get("status") == "completed", _line(str(flow.get("html_url")))
        going = going or (None if ended else address)
        for job in _listed(f"actions/runs/{flow['id']}/jobs?", "jobs"):
            if job.get("name") in found and job.get("head_sha") == pin:
                settled = job.get("status") == "completed"
                state = {"success": "passed", "failure": "failed", "timed_out": "failed"}.get(
                    job.get("conclusion"),
                    "unread") if settled else "unread" if ended else "running"
                found[job["name"]].append((state, address))
    # A job that waits on another is listed only once it starts, so one missing from a run still going may yet come.
    return {name: jobs[0] if len(jobs) == 1 else ("running", going) if going and not jobs else ("unread", None)
            for name, jobs in found.items()}


def judged_by_ci(claims, pin):
    """`ci_jobs` for the jobs that claim a suite; none is judged where the read failed, and it says so."""
    if not claims:
        return {}
    try:
        return ci_jobs(pin, claims)
    except (Refusal, LookupError, TypeError) as error:
        print(f"the CI jobs of {pin} were not read, so their suites run here: {_line(str(error))}", flush=True)
        return dict.fromkeys(claims, ("unread", None))


def _overload():
    import heavy_work  # here, since no other command of this script reads the machine
    return heavy_work.overload(heavy_work.machine())


def _run_suite(path):
    """(exit, output, seconds) of one suite, as its own discover from the root."""
    directory, _, name = path.rpartition("/")
    began = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", directory or ".", "-p", name],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        check=False)
    return done.returncode, done.stdout, time.monotonic() - began


def run_suites(paths, alone):
    """The suites that failed, of `paths` run `PARALLEL` at once, one on an overloaded machine, and `alone`'s last, each
    by itself. Each prints whole as it ends, under its path."""
    single = {path for path in paths if _matches(alone, path)}
    queue = sorted(paths, key=lambda path: (path in single, path))
    running, failed, load, read_at = {}, [], None, None

    def room():
        nonlocal load, read_at
        if len(running) >= PARALLEL or single & {queue[0], *running.values()}:
            return False
        if read_at is None or time.monotonic() - read_at >= LOAD_AGE:
            was, load, read_at = load, _overload(), time.monotonic()
            if load and not was:
                print(f"{load}: one suite at a time", flush=True)
        return not load

    with ThreadPoolExecutor(PARALLEL) as pool:
        while queue or running:
            while queue and (not running or room()):
                path = queue.pop(0)
                running[pool.submit(_run_suite, path)] = path
            # A queue is looked at again though nothing ended, since the load may have fallen.
            for done in wait(running, LOAD_AGE if queue else None, FIRST_COMPLETED).done:
                path = running.pop(done)
                code, output, took = done.result()
                print(f"== {path}: {'failed' if code else 'ok'} in {took:.1f} s\n{output}", flush=True)
                if code:
                    failed.append(path)
    return failed


def unlike(pin):
    """How the checkout differs from the clean tree of `pin`, or None."""
    here = read(["git", "rev-parse", "HEAD"]).strip()
    if here != pin:
        return f"HEAD is {here}, not {pin}"
    # Every untracked file is named, whatever status.showUntrackedFiles says: an untracked module beside a suite is
    # one `unittest discover` can import.
    dirty = read(["git", "status", "--short", "--untracked-files=all"]).strip()
    return "the tree is not clean" if dirty else None


def run_local_suites(number, pin):
    """The exit of `local_suites` on a proved sync in a clean tree: what a CI job the config names passed at exactly
    `pin` is skipped, and the rest runs here.

    No argument names what runs, and the settings allow this script to every session, so the proof comes first and is
    this function's own (docs/harness-boundaries.md)."""
    failures, _ = verify(number, pin)
    if failures:
        print("\n".join(failures))
        print("not a proved sync, so no suite ran")
        return 1
    if differs := unlike(pin):
        print(f"{differs}, so no suite ran")
        return 1
    began, suites, (jobs, alone) = time.monotonic(), local_suites(), suite_rules()
    claims = {job: claimed for job, globs in jobs.items() if (claimed := [p for p in suites if _matches(globs, p)])}
    judged = judged_by_ci(claims, pin)

    def states(path):
        return {judged[job][0] for job, claimed in claims.items() if path in claimed}

    ours = [path for path in suites if not states(path) & {"passed", "failed", "running"}]
    failed = run_suites(ours, alone)
    # What CI still runs is waited for only now, so the wait costs what is left of it.
    until = time.monotonic() + CI_WAIT
    while going := sorted(job for job, (state, _) in judged.items() if state == "running"):
        if time.monotonic() >= until:
            break
        print(f"waiting for {', '.join(f'{job}, {judged[job][1]}' for job in going)}", flush=True)
        time.sleep(CI_POLL * gh_limit.pace())
        judged = judged_by_ci(claims, pin)
    late = [path for path in suites if path not in ours and not states(path) & {"passed", "failed"}]
    # The wait may have been long, and the proof is of the tree as it was before it.
    if late and (differs := unlike(pin)):
        print(f"{differs}, so these did not run: {', '.join(late)}")
        return 1
    failed += run_suites(late, alone)
    skipped = 0
    for job, claimed in claims.items():
        state, address = judged[job]
        for path in claimed:
            if state == "passed" and path not in (*ours, *late):
                skipped += 1
                print(f"skipped: {path}: {job} passed at {pin}, {address}")
        if state == "failed":
            failed.append(f"{job} at {pin}, {address}, which runs {', '.join(claimed)}")
    for path in failed:
        print(f"failed: {path}")
    print(f"{len(ours) + len(late)} suites run here and {skipped} skipped as passed in CI, in "
          f"{time.monotonic() - began:.0f} s")
    return 1 if failed else 0


def required_contexts():
    """The status checks main's active rulesets require, by context, from the rules GitHub applies to main."""
    rules = read_json(["gh", "api", f"repos/{{owner}}/{{repo}}/rules/branches/main?per_page={RULES_LIMIT}"])
    if not isinstance(rules, list):
        raise Refusal("the rules of main did not arrive as a list")
    if len(rules) >= RULES_LIMIT:
        raise Refusal(f"main has {RULES_LIMIT} rules or more, so the listing may be cut")
    found = set()
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("type") != "required_status_checks":
            continue
        checks = (rule.get("parameters") or {}).get("required_status_checks")
        if not isinstance(checks, list):
            raise Refusal("a required_status_checks rule of main names no checks")
        for check in checks:
            context = check.get("context") if isinstance(check, dict) else None
            if not isinstance(context, str) or not context:
                raise Refusal("a required check of main has no context")
            found.add(context)
    return found


def reported_checks(number, pin):
    """(names, pending): the checks pr-checks.sh reads on the pull request's head, which must be `pin`, and those of
    them still pending beside a failed one.

    Its read is the Actions jobs and the commit statuses, which a fine-grained token can read where check runs are
    refused, and other apps' check runs where they are not. A head whose checks are still pending is refused: a check not yet started is not yet listed."""
    code, out, err = run([GIT_BASH, ".claude/scripts/pr-checks.sh", str(number)], timeout=CHECKS_TIMEOUT)
    read_head = CHECKS_OF.search(err)
    if code not in (0, 1, 8) or read_head is None:
        raise Refusal(f"pr-checks.sh {number} exited {code}: {_line(err or out)}")
    if read_head[1] != pin:
        raise Refusal(f"#{number}: the checks read are of {read_head[1]}, not the pinned oid {pin}; it moved")
    if code == 8:
        raise Refusal(f"#{number}: the checks of {pin} are pending or none has reported yet; read again once they "
                      "settle")
    rows = [line.split("\t") for line in out.splitlines() if line.strip()]
    return {row[0] for row in rows}, sorted({row[0] for row in rows if row[1:2] == ["pending"]})


def required_checks(number, pin):
    """(missing, report): each check main requires that the head never reported, and the line printed.

    A pull request runs its head's workflow files, so a sync cut before a job became required never reports it and
    GitHub refuses the merge by policy, while every check the head ran is green. `behind_main` says whether a rebase
    onto main is what would bring the job in."""
    oid = fetch_head(number, pin)
    required = required_contexts()
    reported, pending = reported_checks(number, oid)
    missing = sorted(required - reported)
    code, _, err = run(["git", "merge-base", "--is-ancestor", MAIN, oid])
    if code not in (0, 1):
        raise Refusal(f"git merge-base --is-ancestor failed: {_line(err)}")
    # A failed check ends the read as failed whatever still runs, and what one of those starts is not listed yet. A
    # head behind main is answered all the same, since the rebase is owed whichever it is.
    if missing and pending and code == 0:
        raise Refusal(f"#{number}: {', '.join(missing)} not reported on {oid} while {', '.join(pending)} still pending; "
                      "read again once they settle")
    report = {"head": oid, "required": sorted(required), "missing": missing, "behind_main": code == 1}
    return missing, json.dumps(report)


def copies_lander():
    return ROOT / ".claude" / "scripts" / COPIES_LANDER


def land_copies(night):
    """The exit of the harness's own lander, which proves the pull request `list` names under `copies` and merges it."""
    if not copies_lander().is_file():
        print("no copies are kept here")
        return 0
    return subprocess.run([sys.executable, str(copies_lander()), night], cwd=ROOT, check=False).returncode


def _number(text):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a pull request number")
    return int(text)


def _oid(text):
    if not re.fullmatch(r"[0-9a-f]{40}", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a 40-hex commit id")
    return text


def _parser():
    parser = argparse.ArgumentParser(prog="sync_pr.py", description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    check = sub.add_parser("verify")
    check.add_argument("number", type=_number)
    check.add_argument("--head", type=_oid)
    review = sub.add_parser("review-diff")
    review.add_argument("number", type=_number)
    review.add_argument("out")
    review.add_argument("--head", type=_oid)
    sub.add_parser("local-suites")
    sub.add_parser("land-copies").add_argument("run")
    suites = sub.add_parser("run-local-suites")
    suites.add_argument("number", type=_number)
    suites.add_argument("--head", type=_oid, required=True)
    required = sub.add_parser("required-checks")
    required.add_argument("number", type=_number)
    required.add_argument("--head", type=_oid, required=True)
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)  # a bad argument exits 2 with nothing read
    try:
        if args.command == "list":
            raw = _open_pulls()
            rows = _synced(raw)
            listed = {"take": rows[-1] if rows else None, "rest": rows[:-1]}
            if copies_lander().is_file():
                # Whatever its description says: the lander judges that, and a night can then report one it refuses.
                copies = [{k: row[k] for k in ("number", "head", "oid")} for row in _rows(raw, COPIES_HEAD)]
                listed["copies"] = copies[0] if copies else None
            print(json.dumps(listed))
        elif args.command == "verify":
            failures, commit = verify(args.number, args.head)
            if failures:
                print("\n".join(failures))
                return 1
            print(f"verified {args.number} {commit}")
        elif args.command == "review-diff":
            target = review_target(args.out)
            failures, head = prove(args.number, args.head)
            if failures:
                print("\n".join(failures))
                return 1
            try:
                text = review_text(args.number, head)
            except Refusal as error:
                print(error, file=sys.stderr)
                return 1
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            print(args.out)
        elif args.command == "run-local-suites":
            return run_local_suites(args.number, args.head)
        elif args.command == "land-copies":
            return land_copies(args.run)
        elif args.command == "required-checks":
            missing, report = required_checks(args.number, args.head)
            print(report)
            return 1 if missing else 0
        else:
            if suites := local_suites():
                print("\n".join(suites))
    except Refusal as error:
        print(f"sync_pr.py: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    # A tracked path is UTF-8 and a suite's decoded output can hold U+FFFD; a piped stdout on Windows would raise on them.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
