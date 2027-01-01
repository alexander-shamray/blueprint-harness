# The Python version gate

**The claim: `.harness/python-version` names the one Python version, and no
file of the repository names another.** Moving the version is an edit of that
file and of every line the gate then refuses, so a workflow, a command or a
permission rule left on the old one cannot pass unseen.

## What it reads

Every text file git tracks or would add, for a version named in one of these:

- **A workflow's `python-version`**, a composite action's included. One the
  gate cannot read as a version, such as an expression, is refused, and so is
  a `setup-python` step that names none on a line of its own, a flow mapping
  included. `python-version-file` is accepted where it names
  `.harness/python-version`.
- **The launcher or the interpreter with its version**, `py -3.14` or
  `python3.14`, as a command, as the strings of an argument list, or as a
  package or image name. Commands, scripts, permission rules and documents
  are all read for it.
- **A pinned requirement set.** Its pins and hashes are resolved for one
  Python, so a comment line of it says which, as `# Locked for Python 3.14.`;
  a set with no such line is refused.

While `.harness/python-version-before` is there, the version it names is
passed as well (*Moving the version*).

A tree in which it finds no version at all fails, so a gate that read nothing
never reports a clean run.

## Moving the version

`.harness/python-version` and the managed files reach a target by a sync, and
the target's own workflows, scripts and documents still name the old version
on that day. A gate that refused them would keep every sync out, and one held
to the old version refuses the target's files moved first. So the sync that
brings the new version brings `.harness/python-version-before`, one line with
the old one, and while it is there the gate passes both and says how many
places still name the old. `--strict` refuses those too, a line each, which is
the list to work from. The managed settings keep their `ask` rules for a
hand-back script under the old version for as long as the file is there, so a
target is done when the list holds those rules alone. Once every target is, the
file and the rules are deleted in the payload, the next sync takes both from
each target, and one version is passed again. `blueprint-harness` is held to
the new one from the start, but for those rules.

## What it does not claim

- History is not read: decision records, changelogs and what lies under
  `docs/superpowers/` or an `archive/` directory say what was true when they
  were written. So do a dated baseline, `baseline-<year>-<month>.md`, with its
  commands as they ran, and reviews recorded in a `reviews.json`, which quote
  the files of their day.
- A suite's own literals, in a `test_*.py`, are not read: some name another
  version on purpose.
- Prose is not judged: "Python 3.12 or newer" is the floor the hooks accept,
  a decision of its own, and `py -3` names no version.
- It does not run the code under the version named; the suites do.

## How it runs

Its suite, then the gate, in the `gate-suites` job of
[`gates.yml`](../workflows/gates.yml). Both are the head's copies, and the
job's own result is the verdict: it posts no commit status. In
`blueprint-harness` the workflow skips the gate, since the rendered root is a
sync behind the payload there, and that repository's own suite runs the
payload's copy instead. Locally:

```bash
py -3.14 -m unittest discover -s .github/python-version-gate
py -3.14 .github/python-version-gate/python_version_gate.py
```
