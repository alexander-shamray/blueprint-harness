"""Count the lines of code, tests, comments, docs and config in each target, now and some days ago.

Reads each target's committed `origin/main` through git, never the working tree. What counts as what, and how
close it comes to scc: README.md, *Counting lines*.
"""

import argparse
import datetime
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
KINDS = ("code", "tests", "comments", "docs", "config")
# The shared harness each target holds a rendered copy of: the files its manifest names, counted apart, every kind
# together, so that a target's own lines are its own.
MANIFEST = ".harness/manifest.json"
COLUMNS = (*KINDS, "harness")
# A file bigger than this is generated or vendored, not written.
MAX_BYTES = 1 << 20

DOCS = {".md", ".mdx", ".markdown", ".rst", ".adoc", ".txt", ".mmd"}
CONFIG = {".json", ".jsonc", ".json5", ".yml", ".yaml", ".xml", ".toml", ".ini", ".cfg", ".csproj", ".fsproj",
          ".vbproj", ".sqlproj", ".props", ".targets", ".sln", ".slnx", ".slnlaunch", ".config", ".resx", ".plist",
          ".gradle", ".properties", ".editorconfig", ".gitattributes", ".gitignore", ".dockerignore", ".npmrc", ".env",
          ".xaml", ".xsd", ".xsl", ".xslt", ".wsdl", ".disco", ".svcinfo", ".svcmap", ".datasource", ".edmx",
          ".diagram", ".dgml", ".cd", ".settings", ".myapp", ".ruleset", ".stylecop", ".customdictionary",
          ".refactorlog", ".vstemplate", ".nuspec", ".manifest", ".runsettings", ".pubxml"}
LOCKS = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "packages.lock.json", "poetry.lock", "Cargo.lock",
         "Gemfile.lock", "composer.lock", "Podfile.lock", "gradle.lockfile", "uv.lock"}

# A language's comment syntax: the tokens opening a line comment, and its block comments' (open, close) pairs.
C_LIKE = (("//",), (("/*", "*/"),))
HASH = (("#",), ())
SYNTAX = {
    **dict.fromkeys((".cs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".java", ".kt", ".kts", ".swift", ".go",
                     ".rs", ".c", ".h", ".cpp", ".hpp", ".cc", ".m", ".dart", ".scss", ".less", ".proto", ".php",
                     ".groovy", ".scala", ".tt", ".t4"), C_LIKE),
    ".css": ((), (("/*", "*/"),)),
    **dict.fromkeys((".vb", ".vbs", ".bas", ".cls"), (("'", "REM ", "Rem ", "rem "), ())),
    **dict.fromkeys((".fs", ".fsi", ".fsx"), (("//",), (("(*", "*)"),))),
    **dict.fromkeys((".aspx", ".ascx", ".master", ".asax", ".ashx", ".asmx", ".svc"),
                    ((), (("<%--", "--%>"), ("<!--", "-->")))),
    ".feature": (("#",), ()),
    ".py": (("#",), (('"""', '"""'), ("'''", "'''"))),
    **dict.fromkeys((".sh", ".bash", ".zsh", ".rb", ".r", ".tf", ".mk", ".pl"), HASH),
    ".ps1": (("#",), (("<#", "#>"),)),
    ".psm1": (("#",), (("<#", "#>"),)),
    ".sql": (("--",), (("/*", "*/"),)),
    ".lua": (("--",), (("--[[", "]]"),)),
    **dict.fromkeys((".html", ".htm", ".svg", ".vue", ".svelte"), ((), (("<!--", "-->"),))),
    **dict.fromkeys((".cshtml", ".razor"), (("//",), (("@*", "*@"), ("<!--", "-->"), ("/*", "*/")))),
    ".bat": (("REM ", "rem ", "::"), ()),
    ".cmd": (("REM ", "rem ", "::"), ()),
}
NAMED = {"Dockerfile": HASH, "Makefile": HASH, "Containerfile": HASH}

TEST = re.compile(
    r"(^|/)(tests?|androidTest|e2e|__tests__)/"
    r"|(?-i:Tests?)/"
    r"|\.(spec|test)\.[jt]sx?$"
    r"|(^|/)test_[^/]+\.py$"
    r"|\.feature$"
    r"|(?-i:Tests?)\.(cs|vb|fs|kt|swift)$",
    re.IGNORECASE,
)
# The prefix a Python docstring may carry, as `r"""`: an f-string or bytes literal is never one.
PREFIX = re.compile(r"^[rRuU](?=['\"])")


def syntax(path, first):
    """The comment syntax a file is source in, or None. A file with no suffix is source when it opens with `#!`."""
    name = path.rsplit("/", 1)[-1]
    suffix = pathlib.PurePosixPath(name).suffix.lower()
    if name in NAMED:
        return NAMED[name]
    if suffix in SYNTAX:
        return SYNTAX[suffix]
    if not suffix and first.startswith("#!"):
        return HASH
    return None


def kind(path):
    """Whether a file is docs or config by its name alone, or None."""
    name = path.rsplit("/", 1)[-1]
    suffix = pathlib.PurePosixPath(name).suffix.lower() or (name.lower() if name.startswith(".") else "")
    if suffix in DOCS:
        return "docs"
    if suffix in CONFIG:
        return "config"
    return None


def count(path, text):
    """One file's lines by kind."""
    totals = dict.fromkeys(KINDS, 0)
    lines = text.splitlines()
    plain = kind(path)
    if plain:
        totals[plain] = sum(1 for line in lines if line.strip())
        return totals
    found = syntax(path, lines[0] if lines else "")
    if found is None:
        return totals
    starts, blocks = found
    body = "tests" if TEST.search(path) else "code"
    # A block that closes with what opens it is a string, Python's triple quotes: a comment where a line opens with
    # it, and where code opens one, code down to its close, so that close is never read as a docstring's opening.
    strings = [o for o, c in blocks if o == c]
    closing, string = None, None
    for line in lines:
        line = line.strip()
        if string:
            totals[body] += bool(line)
            if string in line:
                string = None
        elif closing:
            totals["comments"] += bool(line)
            if closing in line:
                closing = None
        elif not line:
            continue
        else:
            bare = PREFIX.sub("", line, count=1) if strings else line
            block = next(((o, c) for o, c in blocks if bare.startswith(o)), None)
            if block:
                totals["comments"] += 1
                if block[1] not in bare[len(block[0]):]:
                    closing = block[1]
            elif line.startswith(starts):
                totals["comments"] += 1
            else:
                totals[body] += 1
                string = next((s for s in strings if line.count(s) % 2), None)
    return totals


def git(repo, *args, data=None):
    run = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True)
    if run.returncode:
        raise RuntimeError(f"git {' '.join(args)} in {repo}: {run.stderr.decode(errors='replace').strip()}")
    return run.stdout


def revision(repo, ref, before=None):
    """The commit `ref` names, or with `before` the newest on its first-parent line committed by then; None if none."""
    args = ["rev-list", "-1", "--first-parent", *([f"--before={before.isoformat()}"] if before else []), ref]
    sha = git(repo, *args).decode().strip()
    return sha or None


def managed(repo, sha):
    """The paths the harness manifest in commit `sha` names, and the manifest the sync writes beside them; none where
    it has none. A manifest a pull request left in another shape is reported, as the sync reports it."""
    run = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:{MANIFEST}"], capture_output=True)
    if run.returncode:
        return set()
    try:
        files = json.loads(run.stdout).get("files")
    except (ValueError, AttributeError):
        files = None
    if not isinstance(files, dict):
        raise RuntimeError(f"{MANIFEST} in {sha[:8]} holds no files object")
    return {*files, MANIFEST}


def measure(repo, sha):
    """The lines by kind in the tree of commit `sha`, the harness's managed files apart."""
    harness = managed(repo, sha)
    listing = git(repo, "ls-tree", "-r", "-z", "--long", sha).split(b"\0")
    blobs = []
    for entry in filter(None, listing):
        meta, path = entry.split(b"\t", 1)
        mode, kind_, blob, size = meta.split()
        path = path.decode("utf-8", errors="replace")
        if kind_ != b"blob" or mode == b"120000" or int(size) > MAX_BYTES or path.rsplit("/", 1)[-1] in LOCKS:
            continue
        blobs.append((path, blob.decode()))
    totals = dict.fromkeys(COLUMNS, 0)
    out = git(repo, "cat-file", "--batch", data="".join(f"{b}\n" for _, b in blobs).encode())
    at = 0
    for path, _ in blobs:
        header_end = out.index(b"\n", at)
        size = int(out[at:header_end].split()[2])
        content = out[header_end + 1:header_end + 1 + size]
        at = header_end + 1 + size + 1
        if b"\0" in content:
            continue
        found = count(path, content.decode("utf-8", errors="replace"))
        if path in harness:
            totals["harness"] += sum(found.values())
            continue
        for key, value in found.items():
            totals[key] += value
    return totals


def targets(root):
    """Each target's name and where its checkout is: beside this repository's main checkout, also from a worktree."""
    common = pathlib.Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())
    names = [entry["repo"].split("/", 1)[1] for entry in json.loads((root / "targets.json").read_text("utf-8"))]
    return [(name, common.parent.parent / name) for name in names]


def survey(repos, ref, days, now=None, from_head=False):
    """Each repository's counts now and `days` before now, or with `from_head` before its ref's newest commit, as a
    checkout last fetched months ago still has a month of work to show; and the commits and authors between."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    rows = []
    for name, repo in repos:
        row = {"repo": name, "since": None, "now": None, "then": None, "commits": 0, "authors": 0, "error": None}
        try:
            if not (repo / ".git").exists():
                raise RuntimeError(f"no checkout at {repo}")
            head = revision(repo, ref)
            if head is None:
                raise RuntimeError(f"no commit on {ref}")
            end = (datetime.datetime.fromtimestamp(int(git(repo, "show", "-s", "--format=%ct", head)),
                                                   datetime.timezone.utc) if from_head else now)
            since = end - datetime.timedelta(days=days)
            row["since"] = since.date().isoformat()
            for key, sha in (("now", head), ("then", revision(repo, ref, since))):
                if sha:
                    date = git(repo, "show", "-s", "--format=%cs", sha).decode().strip()
                    row[key] = {"commit": sha[:8], "date": date, "lines": measure(repo, sha)}
            span = f"{row['then']['commit']}..{head}" if row["then"] else head
            emails = git(repo, "log", "--no-merges", "--format=%aE", span).decode(errors="replace").split()
            row["commits"], row["authors"] = len(emails), len(set(map(str.lower, emails)))
        except RuntimeError as error:
            row["error"] = str(error)
        rows.append(row)
    # Counted back from each head, the cutoff is each row's own.
    since = None if from_head else (now - datetime.timedelta(days=days)).date().isoformat()
    return {"ref": ref, "days": days, "from_head": from_head, "since": since, "repos": rows}


def number(value):
    return f"{value:,}"


def delta(now, then):
    return "new" if then is None else f"{now - then:+,}"


def report(result):
    window = "each head" if result["from_head"] else f"now ({result['since']})"
    out = [f"Lines on {result['ref']}: the head against {result['days']} days before {window}", ""]
    head = ["repo", *(part for k in COLUMNS for part in (k, "Δ"))]
    rows, sums = [], {k: [0, 0] for k in COLUMNS}
    notes = []
    for row in result["repos"]:
        if row["error"] or not row["now"]:
            notes.append(f"  {row['repo']}: {row['error'] or 'no commit on ' + result['ref']}")
            continue
        now, then = row["now"]["lines"], row["then"]["lines"] if row["then"] else None
        cells = [row["repo"]]
        for k in COLUMNS:
            cells += [number(now[k]), delta(now[k], then[k] if then else None)]
            sums[k][0] += now[k]
            sums[k][1] += then[k] if then else 0
        rows.append(cells)
        notes.append(f"  {row['repo']}: {row['now']['commit']} ({row['now']['date']})"
                     + (f" against {row['then']['commit']} ({row['then']['date']})" if row["then"]
                        else f", no commit before {row['since']}")
                     + f"; {row['commits']} commits by {row['authors']} authors between, merges aside")
    # Every target's harness is a copy of one payload, so a sum of them is no one's lines.
    rows.append(["total", *(part for k in COLUMNS for part in
                            (("-", "-") if k == "harness" else (number(sums[k][0]), delta(*sums[k]))))])
    widths = [max(len(r[i]) for r in [head, *rows]) for i in range(len(head))]
    line = lambda cells: "  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(cells, widths)))
    out += [line(head), "  ".join("-" * w for w in widths), *map(line, rows), "", *notes]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ref", default="origin/main", help="the revision counted in each target (origin/main)")
    parser.add_argument("--days", type=int, default=30, help="how far back the earlier count is taken (30)")
    parser.add_argument("--json", action="store_true", help="print the counts as JSON instead of a table")
    parser.add_argument("--from-head", action="store_true",
                        help="count back from each ref's newest commit, not from now: for a checkout fetched long ago")
    parser.add_argument("repos", nargs="*", type=pathlib.Path,
                        help="checkouts to count in place of the targets targets.json lists")
    args = parser.parse_args(argv)
    repos = [(path.resolve().name, path) for path in args.repos] or targets(ROOT)
    result = survey(repos, args.ref, args.days, from_head=args.from_head)
    print(json.dumps(result, indent=2) if args.json else report(result))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
