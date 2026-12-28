# The list-shape gate

**The claim: no list a pull request touches in C#, TypeScript or Python, and
no list in a file the target says is clean, runs over several lines without
giving each element its own, or past `WIDTH_LIMIT` columns on one line.** The
closers that follow a list on its line count in that width where the line is
touched and where the fixer writes it, and not in a file judged whole, where
the comment gate names the line once it is touched. In a column each element
stands at least one step past the line the list opens on, and in C# the
closer of a collection or an initialiser has its own line; deeper
indentation, one by tabs and every other bracket's place are the fixer's to
write and not judged.
[`docs/harness/list-shape.md`](../../docs/harness/list-shape.md) owns the
rule and what it leaves alone; this gate and its fixer are its mechanical
half.

## What it reads

- **The lines the pull request adds**, from `git diff -U0 -M` between the
  merge base and the head, its options fixed as the comment gate fixes them.
  A list is touched when an added line holds its opener, its closer, a comma
  or the start of an element; then the whole list is judged. An edit deep
  inside a lambda does not touch the call the lambda is handed to.
- **The files the config says are clean**, whole.
- **Each file as the head commit holds it**: `.cs`, `.ts`, `.mts`, `.cts` and
  `.py`, read as tokens, so that a comma in a string, a comment or an
  interpolation parts nothing and a `<` that compares opens nothing. A file
  that is not UTF-8, or whose strings, comments or brackets do not close,
  refuses the run with exit 2 rather than passing it.

Not read: a file `.harness/manifest.json` names, which is judged where it is
changed, in the harness, so no sync turns a target red; EF Core's
`Migrations/`, `*.Designer.cs` and `*.g.cs`; and what the config excepts. Of
the branches of a C# `#if`, the first alone is read.

## The config

`.github/list-shape-gate/config.json` is the target's own, and no sync writes
it. Without one the gate judges touched lines alone.

```json
{
  "clean": ["src/**", "tests/**"],
  "except": ["src/Contracts/Generated/**"]
}
```

`clean` names the files whose every list is in shape already, so a target
adds a tree there in the pull request that fixes it. `except` names generated
files the gate leaves alone. A glob is read from the root: `*` stays inside a
directory and `**` crosses them. A `clean` glob that matches no file refuses
the run, since a tree that moved would stop being judged in silence; so does
an unknown key.

## The fixer

`--fix` rewrites what the gate names, in the working tree:

```bash
py -3.14 .github/list-shape-gate/list_shape_gate.py --base origin/main --fix
py -3.14 .github/list-shape-gate/list_shape_gate.py --tree src --fix
```

The first fixes the lists this branch touches, uncommitted lines included;
the second every list of the tracked files under a path. A list that fits one
line is joined, and any other is split; one in a column already stays one, and
only its indentation and its closer are put right.

It changes blanks and line ends alone: the tokens of each file, comments
included, are compared before and after, and in Python its blocks too, and
where one differs nothing is written. Line ends and a byte order mark stay as
they were. A second run changes nothing.

Left to a hand, and named with exit 1: several names in one declaration,
since taking it apart changes its tokens, in C# where it does not fit one
line and in TypeScript wherever it runs over several; and a list indented by
tabs. A comment that ended a line of several elements is named so too, once,
by the run that splits them: it now stands beside the last of them alone, and
which it is about only a reader knows. In TypeScript run Prettier after it.

## How it runs

The `gates` job in [`gates.yml`](../workflows/gates.yml) posts its verdict on
the head as the `list-shape-gate` commit status. The gate that judges is read
out of the base commit, so a pull request cannot loosen the rule it is judged
by; a base with no file of the gate's, the config aside, is judged by the head
copy under a warning, the bootstrap. The config is the head's, so the pull
request that declares a tree clean is judged by it. The suite runs in a job
holding no write grant, once every verdict is posted.

Locally, over a branch as it is committed:

```bash
py -3.14 .github/list-shape-gate/list_shape_gate.py --base origin/main
```
