"""Land the pull request that refreshes the copies under `targets/`, which a night starts as `sync_pr.py land-copies`.

It merges only what `harness_sync.copies.judge` proves, on green, by the gates `/ship` step 6 names. Its one line opens
`landed`, `none`, `waits` (exit 3: a later look may land it) or `owner` (exit 1: no night lands this head).
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(1, str(ROOT))

import sync_pr
from harness_sync.copies import judge
from harness_sync.pr import GhCli, SyncError

# Over the limits pr-checks.sh and main-red-guard.sh keep themselves, so each ends with its own reason.
GATE_TIMEOUT = 9000
OWNER, WAITS = 1, 3


class Waits(Exception):
    """What stands before the merge now and may not at the next look."""


class Owners(Exception):
    """What no later look changes on this head."""


def _said(out, err):
    lines = [line.strip() for line in (err or out).splitlines() if line.strip()]
    return "; ".join(lines[-3:])[:400] or "nothing said"


def _gate(script, *args):
    """(exit, what it said) of one of the helpers `/ship` step 6 reads."""
    code, out, err = sync_pr.run([sync_pr.GIT_BASH, f".claude/scripts/{script}", *args], ROOT, GATE_TIMEOUT)
    return code, _said(out, err)


def _on_main():
    """Hold the checkout to `main` as pushed: the proof is this checkout's code, and a branch's could pass anything."""
    if sync_pr.read(["git", "branch", "--show-current"]).strip() != "main":
        raise Waits("this checkout is not on main, whose copy alone may prove it")
    if sync_pr.read(["git", "status", "--porcelain", "--untracked-files=all"]).strip():
        raise Waits("this checkout is not clean")
    if sync_pr.read(["git", "log", "--format=%h", "refs/remotes/origin/main..HEAD"]).strip():
        raise Waits("main here is ahead of origin's")


def _checks(number, oid):
    """Raise unless every check of `oid` itself passed and each one main requires is among them."""
    argv = [sync_pr.GIT_BASH, ".claude/scripts/pr-checks.sh", number, "--rerun"]
    code, out, err = sync_pr.run(argv, ROOT, GATE_TIMEOUT)
    if code:
        raise (Owners if code == 1 else Waits)(f"#{number}'s checks did not pass: {_said(out, err)}")
    read = sync_pr.CHECKS_OF.search(err)
    if read is None or read[1] != oid:
        raise Waits(f"#{number}'s head moved while its checks ran")
    # A job not yet started is not listed, so a list with no failure in it may be short of a required one.
    if missing := sorted(sync_pr.required_contexts() - {line.split("\t")[0] for line in out.splitlines()}):
        raise Waits(f"#{number} has no {', '.join(missing)} on its head, which main requires")


def _green_main(number):
    code, said = _gate("main-red-open.sh")
    if code:
        raise Waits(f"#{number} waits for a green main: {said}")


def _gates(number, oid):
    """Raise unless every gate passes; True where the guard asks for a rebase first."""
    _checks(number, oid)
    _green_main(number)
    code, said = _gate("main-red-guard.sh", number, oid)
    if code not in (0, 5):
        raise Waits(f"#{number}'s merge-time guard did not pass: {said}")
    return code == 5


def land():
    """(exit, line)"""
    _on_main()
    own = json.loads((ROOT / ".harness/config.json").read_text(encoding="utf-8"))["repo"]
    gh, api = GhCli(ROOT, own), GhCli(ROOT)
    rebased = False
    while True:
        judged = judge(ROOT, own, gh, api)
        if judged is None:
            return 0, "none: no pull request refreshes targets/"
        number, oid = str(judged.number), judged.oid
        if judged.faults:
            raise Owners(f"#{number} at {oid} is not landed by a night: {'; '.join(judged.faults)}")
        if not _gates(number, oid):
            break
        if rebased:
            raise Waits(f"#{number} was rebased, and main moved again")
        # GitHub's own rebase keeps the commit's author, which `judge` reads, and touches no checkout here.
        gh.run(["pr", "update-branch", number, "--rebase"])
        rebased = True
    # The gates may have taken an hour, in which a target's config or the head can have moved.
    if judge(ROOT, own, gh, api) != judged:
        raise Waits(f"#{number} or a target's config moved while its checks ran")
    _green_main(number)
    refused = ""
    # gh-pr-merge.sh binds a merge to the branch checked out, and this checkout stays on main, so the same call is made
    # here: by rebase, bound to the proved head, and with no `--admin`.
    try:
        gh.run(["pr", "merge", number, "--rebase", "--match-head-commit", oid])
    except SyncError as error:
        refused = f": {error}"
    # Read whatever the merge answered: one whose answer the network dropped may have landed.
    became = sync_pr.read_json(["gh", "pr", "view", number, "--repo", own, "--json", "state,mergeCommit"])
    if became["state"] != "MERGED":
        raise Waits(f"#{number} did not merge{refused}")
    return 0, f"landed: #{number} as {became['mergeCommit']['oid']}"


def main():
    try:
        code, line = land()
    except Owners as why:
        code, line = OWNER, f"owner: {why}"
    except (Waits, SyncError, sync_pr.Refusal, OSError, ValueError, LookupError, TypeError, subprocess.SubprocessError) as why:
        code, line = WAITS, f"waits: {why}"
    print(" ".join(line.split()))
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
