"""Delete what no job has read for 30 days from a runner's caches, then the least recently read until under the bound.

`job-completed.sh` runs it in the runner, after a job and so beside none, and it does its work once a day.
"""

import base64
import json
import os
import shutil
import sys
import time
from pathlib import Path

DAY = 86400
KEEP = 30 * DAY
# Over one runner's caches together.
BOUND = 20 * 10**9
# In the container's layer, so a recreated runner looks at once.
STAMP = Path("/opt/ci-runner/pruned")
ASIDE = ".pruned"
DOTNET = "/opt/dotnet"
NPM_INDEX, NPM_CONTENT = "_cacache/index-v5/*/*/*", "_cacache/content-v2"
# What compose.yml mounts, and in each the paths that go whole or stay whole: half a NuGet package still counts as
# installed. What none of them matches stays, and counts towards the bound.
CACHES = {
    "/root/.nuget/packages": ("*/*",),
    "/root/.npm": (f"{NPM_CONTENT}/*/*/*/*", NPM_INDEX, "_cacache/tmp/*", "_logs/*", "_npx/*"),
    "/root/.gradle": (
        "wrapper/dists/*/*",
        "caches/modules-2/files-2.1/*/*/*",
        "caches/[0-9]*",
        "caches/jars-*/*",
        "caches/build-cache-*/*",
        "caches/transforms-*/*",
        "jdks/*",
        "daemon/*"),
    "/root/.cache/docker-compose": ("git/*", "oci/*", ".part.*"),
    DOTNET: ("sdk/*",),
}
# What an SDK installs beside itself under its runtime's version, which `NETStandard.Library.Ref` is not.
COMPANIONS = ("shared/*/*", "host/fxr/*", "packs/Microsoft.*/*", "templates/*")


def measure(path: Path) -> tuple[int, float]:
    """The size of a file or a tree, and when any file in it was last read."""
    if path.is_symlink() or not path.is_dir():
        files = [str(path)]
    else:
        files = [os.path.join(top, name) for top, _, names in os.walk(path) for name in names]
    size, read = 0, 0.0
    for file in files:
        try:
            stat = os.lstat(file)
        except OSError:
            continue
        size, read = size + stat.st_size, max(read, stat.st_atime)
    return size, read or path.lstat().st_mtime


def unseen(path: Path) -> str:
    """A file's text, read without touching the access time this prune goes by."""
    with open(
        path,
        encoding="utf-8",
        opener=lambda name, flags: os.open(name, flags | getattr(os, "O_NOATIME", 0))
    ) as file:
        return file.read()


def runtimes(dotnet: Path) -> set[str] | None:
    """The runtime versions the installed SDKs run on, or None where one does not say."""
    versions = set()
    for sdk in dotnet.glob("sdk/*"):
        try:
            config = json.loads(unseen(sdk / "dotnet.runtimeconfig.json"))
            versions.add(config["runtimeOptions"]["framework"]["version"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return versions


def dangling(root: Path) -> list[Path]:
    """npm's index entries that name content no longer there: an install fails on one, where without it npm downloads."""
    found = []
    for path in root.glob(NPM_INDEX):
        try:
            for line in filter(None, unseen(path).split("\n")):
                # `<checksum>\t<json>`, whose integrity is null where the entry was removed.
                for integrity in (json.loads(line.partition("\t")[2]).get("integrity") or "").split():
                    kind, _, digest = integrity.partition("-")
                    name = base64.b64decode(digest).hex()
                    if not (root / NPM_CONTENT / kind / name[:2] / name[2:4] / name[4:]).exists():
                        raise ValueError
        except OSError:
            continue
        except (ValueError, AttributeError):
            found.append(path)
    return found


def units(root: Path, patterns: tuple[str, ...], dotnet: bool) -> list[Path]:
    found = [path for pattern in patterns for path in root.glob(pattern)]
    # `setup-dotnet` looks for the SDK alone, so a runtime gone from beside one that stays would not come back.
    if dotnet and (used := runtimes(root)) is not None:
        found += [path for pattern in COMPANIONS for path in root.glob(pattern) if path.name not in used]
    return found


def prune(caches: dict[str, tuple[str, ...]], now: float, bound: int = BOUND, dotnet: str = DOTNET) -> tuple[int, int]:
    """Delete, the least recently read first, and return how many paths went and how many bytes are left."""
    roots = {Path(root): patterns for root, patterns in caches.items() if os.path.isdir(root)}
    total, found, gone = 0, [], 0
    for root, patterns in roots.items():
        # What a prune that was cut off had already set aside.
        shutil.rmtree(root / ASIDE, ignore_errors=True)
        total += measure(root)[0]
        for path in units(root, patterns, root == Path(dotnet)):
            size, read = measure(path)
            found.append((read, size, root, path))
    for read, size, root, path in sorted(found):
        if now - read <= KEEP and total <= bound:
            break
        try:
            # Renamed first, so a prune cut off half-way leaves no path half there.
            (root / ASIDE).mkdir(exist_ok=True)
            path.rename(root / ASIDE / str(gone))
        except OSError as error:
            print(f"ci-runner: {path} stays: {error}")
            continue
        total, gone = total - size, gone + 1
    for root in roots:
        for path in dangling(root):
            path.unlink(missing_ok=True)
    # Last, and slow: a prune cut off here has left every cache fit to use.
    for root in roots:
        shutil.rmtree(root / ASIDE, ignore_errors=True)
    return gone, total


def main(caches: dict[str, tuple[str, ...]] = CACHES, stamp: Path = STAMP, clock=time.time) -> int:
    now = clock()
    if stamp.exists() and now - stamp.stat().st_mtime < DAY:
        return 0
    # Before the work, so a prune that fails is not tried again by every job of the day.
    stamp.touch()
    gone, left = prune(caches, now)
    print(f"ci-runner: caches: {gone} deleted, {left / 10**9:.1f} GB left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
