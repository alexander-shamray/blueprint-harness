"""Judge a description and this branch's paths by the target's locality gate, before the pull request is open.

`pr_locality_check.py <body-file>`, for gh-pr-create.sh. The gate, its map and policy come from `origin/main` as last
fetched; a base with no gate script judges nothing, as in CI. Exit 0 passes, 1 is a refusal, 2 nothing judged.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = "refs/remotes/origin/main"
GATE_DIR = ".github/locality-gate"
GATE, MAP, POLICY = "locality_gate.py", "classes.yml", "policy.yml"


class NotJudged(Exception):
    pass


def git(*args):
    result = subprocess.run(["git", *args], capture_output=True)
    if result.returncode != 0:
        raise NotJudged(f"git {args[0]} failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def changed_files():
    """The branch's paths since it forked, in the files endpoint's shape. A rename is a removal and an addition,
    which names the same two paths."""
    out = git("diff", "--name-status", "-z", "--no-renames", "--no-relative", f"{BASE}...HEAD")
    fields = out.decode("utf-8", "surrogateescape").split("\0")[:-1]
    return [{"filename": path, "status": "removed" if status == "D" else "modified"}
            for status, path in zip(fields[::2], fields[1::2], strict=True)]


def judge(body_file):
    body = Path(body_file).read_bytes().decode("utf-8", "replace")
    # `ls-tree` reads a path from the current directory, and a gate reads the ignore rules of the checkout it runs in.
    os.chdir(git("rev-parse", "--show-toplevel").decode("utf-8").rstrip("\r\n"))
    git("rev-parse", "--verify", "--quiet", f"{BASE}^{{commit}}")
    held = git("ls-tree", "-z", "--name-only", BASE, f"{GATE_DIR}/").decode("utf-8", "replace").split("\0")
    if f"{GATE_DIR}/{GATE}" not in held:
        return 0
    files = changed_files()
    with tempfile.TemporaryDirectory(prefix="locality-gate-") as holder:
        for name in (GATE, MAP, POLICY):
            if name == POLICY and f"{GATE_DIR}/{name}" not in held:
                continue
            text = git("show", f"{BASE}:{GATE_DIR}/{name}")
            if not text:
                raise NotJudged(f"{GATE_DIR}/{name} is empty at origin/main")
            # As CI refuses it: such a gate would judge without the policy it reads.
            if name == GATE and b"policy.yml" in text and f"{GATE_DIR}/{POLICY}" not in held:
                raise NotJudged("the locality gate at origin/main reads policy.yml, which origin/main does not carry")
            Path(holder, name).write_bytes(text)
        payload = json.dumps({"body": body, "files": files, "changedFiles": len(files)})
        run = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(Path(holder, GATE)), "--map", str(Path(holder, MAP))],
            input=payload.encode("ascii"),
            stderr=subprocess.PIPE)
    sys.stderr.buffer.write(run.stderr)
    sys.stderr.flush()
    if run.returncode == 0:
        return 0
    # A gate that died has refused nothing, and an uncaught exception exits 1 as a refusal does.
    if run.returncode not in (1, 2) or b"Traceback (most recent call last):" in run.stderr:
        raise NotJudged(f"the locality gate died with exit {run.returncode}")
    print("the pull request is not open yet, so its Class and Touch set rows can still be changed", file=sys.stderr)
    return 1


def main(argv):
    if len(argv) != 2:
        print("usage: pr_locality_check.py <body-file>", file=sys.stderr)
        return 2
    try:
        return judge(argv[1])
    except (NotJudged, OSError) as error:
        print(f"the locality gate judged nothing: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
