"""Run each target's unit tests with line coverage, now, in its checkout, and give the share of its own lines they run.

What runs where, and which lines count: README.md, *Measuring coverage*.
"""

import argparse
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ElementTree

from measure import lines

DOTNET_FILTER = "FullyQualifiedName!~ArchitectureTests&Category!=Integration"
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
PYTHON_SUITES = (
    ("harness_sync/tests", "."),
    ("measure", "."),
    ("viewer", "."),
    ("tools/ci-runner", "tools/ci-runner"),
    ("setup", "setup"))
RESULTS = (
    re.compile(r"^\s*failed: (?P<failed>\d+)\s+succeeded: (?P<passed>\d+)", re.M),
    re.compile(r"Tests\s+(?:(?P<failed>\d+) failed \| )?(?P<passed>\d+) passed"),
    re.compile(r"^Ran (?P<ran>\d+) tests?[^\n]*\n+(?:OK|FAILED)(?: \((?P<counts>[^)]*)\))?", re.M),
)
VSTEST = re.compile(r"(?:Passed|Failed)!\s+-\s+Failed:\s+(?P<failed>\d+),\s+Passed:\s+(?P<passed>\d+)")


def cobertura(text, base):
    """Each source file's lines in a Cobertura report, by absolute path, and whether a test ran each."""
    root = ElementTree.fromstring(text)
    sources = [pathlib.Path(s.text.strip()) for s in root.iter("source") if s.text and s.text.strip()] or [base]
    found = {}
    for cls in root.iter("class"):
        name = pathlib.PurePath(cls.get("filename", ""))
        if not name.is_absolute():
            name = next((s / name for s in sources if (s / name).exists()), sources[0] / name)
        path = name
        hits = found.setdefault(os.path.normcase(os.path.abspath(path)), {})
        for line in cls.findall("lines/line"):
            number = int(line.get("number"))
            hits[number] = hits.get(number, False) or line.get("hits", "0") != "0"
    return found


def own(repo, paths):
    """The repository paths among `paths` that are its own code: tracked, and neither tests, generated nor harness."""
    tracked = {os.path.normcase(t): t for t in lines.git(repo, "ls-files", "-z").decode("utf-8").split("\0") if t}
    harness = lines.managed(repo, "HEAD")
    keep = {}
    for path in paths:
        try:
            rel = pathlib.Path(path).relative_to(os.path.normcase(os.path.abspath(repo))).as_posix()
        except ValueError:
            continue
        rel = tracked.get(os.path.normcase(rel))
        if not rel or rel in harness or lines.TEST.search(rel) or lines.GENERATED_PATH.search(rel):
            continue
        head = "\n".join((pathlib.Path(repo) / rel).read_text("utf-8", errors="replace").splitlines()[:10])
        if not lines.GENERATED_MARK.search(head):
            keep[path] = rel
    return keep


def results(log):
    """How many tests passed and failed, as the runner's summary says, or None where it gives none. VSTest prints
    one summary per test project, so its are summed; the others print one for the run."""
    projects = list(VSTEST.finditer(log))
    if projects:
        return sum(int(m["passed"]) for m in projects), sum(int(m["failed"]) for m in projects)
    for pattern in RESULTS:
        found = list(pattern.finditer(log))
        if found:
            match = found[-1].groupdict()
            if "ran" in match:
                counts = {k: int(n) for k, n in re.findall(r"([a-z]+(?: [a-z]+)*)=(\d+)", match["counts"] or "")}
                failed = counts.get("failures", 0) + counts.get("errors", 0)
                return int(match["ran"]) - failed - counts.get("skipped", 0) - counts.get("expected failures", 0), \
                    failed
            return int(match["passed"]), int(match["failed"] or 0)
    return None


def plan(repo, out):
    """The test runs that measure `repo`: (stack, command, folder it runs in, report it writes), and why any is not."""
    steps, notes = [], []
    solutions = sorted(repo.glob("*.slnx")) or sorted(repo.glob("*.sln"))
    if solutions:
        if not shutil.which("dotnet-coverage"):
            notes.append(".NET skipped: no dotnet-coverage (dotnet tool install -g dotnet-coverage)")
        for sln in solutions if shutil.which("dotnet-coverage") else ():
            mtp = '"Microsoft.Testing.Platform"' in (repo / "global.json").read_text("utf-8") \
                if (repo / "global.json").exists() else False
            test = (f'dotnet test --solution {sln.name} --filter "{DOTNET_FILTER}" --ignore-exit-code 8' if mtp
                    else f'dotnet test {sln.name} --filter "{DOTNET_FILTER}"')
            report = out / f"{sln.stem}.cobertura.xml"
            steps.append((
                ".NET",
                ["dotnet-coverage", "collect", "-f", "cobertura", "-o", str(report), test],
                repo,
                report))
    for package in sorted([repo / "package.json", *repo.glob("src/*/package.json")]):
        if not package.exists():
            continue
        test = json.loads(package.read_text("utf-8")).get("scripts", {}).get("test", "")
        if not test.startswith("ng test"):
            continue
        app = package.parent
        if not (app / "node_modules").is_dir():
            notes.append(f"{app.relative_to(repo).as_posix() or '.'} skipped: no node_modules (npm ci)")
            continue
        steps.append((
            "Angular",
            [
                shutil.which("npx") or "npx",
                "ng",
                "test",
                "--watch=false",
                "--coverage",
                "--coverage-reporters=cobertura"],
            app,
            app / "coverage"))
    if (repo / "harness_sync").is_dir():
        if importlib.util.find_spec("coverage") is None:
            notes.append("Python skipped: no coverage.py (py -3.12 -m pip install coverage)")
        else:
            data = out / ".coverage"
            include = ",".join(f"{start.removesuffix('/tests')}/*" for start, _ in PYTHON_SUITES)
            for start, top in PYTHON_SUITES:
                steps.append((
                    "Python",
                    [
                        sys.executable,
                        "-m",
                        "coverage",
                        "run",
                        "-p",
                        f"--data-file={data}",
                        f"--include={include}",
                        "-m",
                        "unittest",
                        "discover",
                        "-s",
                        start,
                        "-t",
                        top],
                    repo,
                    None))
            steps.append(("Python", [sys.executable, "-m", "coverage", "combine", f"--data-file={data}"], repo, None))
            steps.append((
                "Python",
                [
                    sys.executable,
                    "-m",
                    "coverage",
                    "xml",
                    f"--data-file={data}",
                    "-o",
                    str(out / "python.cobertura.xml")],
                repo,
                out / "python.cobertura.xml"))
    return steps, notes


def empty(name, note):
    return {
        "repo": name,
        "head": None,
        "branch": None,
        "stacks": [],
        "covered": 0,
        "valid": 0,
        "passed": 0,
        "failed": 0,
        "minutes": 0.0,
        "notes": [note]}


def attempt(name, repo, out):
    """`measure`, with what stops one repository's run a note on its row rather than the end of every row."""
    try:
        return measure(name, repo, out)
    except (RuntimeError, OSError, ValueError, ElementTree.ParseError) as error:
        return empty(name, f"stopped: {error}")


def measure(name, repo, out):
    """Run every step `plan` names for one repository and score its own lines."""
    repo = pathlib.Path(repo).resolve()
    out = out / name
    out.mkdir(parents=True, exist_ok=True)
    if not (repo / ".git").exists():
        return empty(name, f"no checkout at {repo}")
    branch = lines.git(repo, "branch", "--show-current").decode().strip() or "detached"
    row = {
        "repo": name,
        "head": lines.git(repo, "rev-parse", "HEAD").decode().strip(),
        "branch": branch,
        "stacks": [],
        "covered": 0,
        "valid": 0,
        "passed": 0,
        "failed": 0,
        "minutes": 0.0,
        "notes": []}
    steps, row["notes"] = plan(repo, out)
    found, start = {}, time.monotonic()
    for number, (stack, command, folder, report) in enumerate(steps):
        log = out / f"step{number}.log"
        began = time.time()
        with log.open("wb") as sink:
            code = subprocess.run(command, cwd=folder, stdout=sink, stderr=subprocess.STDOUT).returncode
        text = COLOUR.sub("", log.read_text("utf-8", errors="replace"))
        counts = results(text)
        if counts is None and (stack != "Python" or "discover" in command):
            row["notes"].append(f"{stack} gave no test summary (exit {code}): {log}")
        if counts:
            row["passed"] += counts[0]
            row["failed"] += counts[1]
        if stack not in row["stacks"]:
            row["stacks"].append(stack)
        if report is None:
            continue
        if report.is_dir():
            written = [p for p in report.rglob("cobertura-coverage.xml") if p.stat().st_mtime >= began]
            report = max(written, key=lambda p: p.stat().st_mtime, default=out / "no-fresh-report.xml")
        if not report.exists():
            row["notes"].append(f"{stack} wrote no report (exit {code}): {log}")
            continue
        for path, hits in cobertura(report.read_text("utf-8"), folder).items():
            merged = found.setdefault(path, {})
            for line, hit in hits.items():
                merged[line] = merged.get(line, False) or hit
    for path in own(repo, found):
        row["valid"] += len(found[path])
        row["covered"] += sum(found[path].values())
    row["minutes"] = round((time.monotonic() - start) / 60, 1)
    if branch != "main":
        row["notes"].append(f"ran on {branch}, not main")
    return row


def report(rows, out):
    head = ("repo", "stacks", "covered", "lines", "share", "passed", "failed", "minutes")
    table = [(
        r["repo"],
        "+".join(r["stacks"]) or "-",
        f"{r['covered']:,}",
        f"{r['valid']:,}",
        f"{100 * r['covered'] / r['valid']:.1f}%" if r["valid"] else "-",
        f"{r['passed']:,}",
        f"{r['failed']:,}",
        f"{r['minutes']:.1f}") for r in rows]
    covered, valid = sum(r["covered"] for r in rows), sum(r["valid"] for r in rows)
    table.append((
        "total",
        "",
        f"{covered:,}",
        f"{valid:,}",
        f"{100 * covered / valid:.1f}%" if valid else "-",
        f"{sum(r['passed'] for r in rows):,}",
        f"{sum(r['failed'] for r in rows):,}",
        f"{sum(r['minutes'] for r in rows):.1f}"))
    widths = [max(len(cell) for cell in column) for column in zip(head, *table)]
    text = ["  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(line, widths)))
            for line in (head, tuple("-" * w for w in widths), *table)]
    for r in rows:
        text.extend(f"  {r['repo']}: {note}" for note in r["notes"])
    text.append(f"\nLogs and reports: {out}")
    return "\n".join(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--json", action="store_true", help="print the rows as JSON instead of a table")
    parser.add_argument("repos", nargs="*", type=pathlib.Path, help="checkouts to measure in place of every target")
    args = parser.parse_args(argv)
    repos = [(path.resolve().name, path) for path in args.repos] or lines.targets(lines.ROOT)
    out = pathlib.Path(tempfile.mkdtemp(prefix="coverage-"))
    rows = [attempt(name, path, out) for name, path in repos]
    print(json.dumps(rows, indent=2) if args.json else report(rows, out))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
