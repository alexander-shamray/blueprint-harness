# The setup gate

**The claim: a target's first-time setup documents under `docs/setup/` are
what `setup_docs.py` writes from the target's own `setup/manifest.json` and
the files that set a version where the manifest names one.** A pull request
that changes a pin file or the manifest without the regenerated documents is
red, so the documents follow the configuration with no hand step. Every
program the target's scripts start is one the manifest names.

## What it reads

- `setup/manifest.json`, the target's own: the tools each role needs, the
  file that pins each version, the check and install lines, the secrets, the
  first steps and the common failures.
- Each file a tool's version names, read for the pin or the minimum.
- `targets.json` where the root holds one, which only the harness does: it
  adds the cross-repository index, `docs/setup/README.md`.
- For `setup_coverage.py`, every file the clone tracks that starts a
  program: the shell scripts and hooks, by suffix or by a `sh` or `bash`
  interpreter line; the bash `run:` steps of the workflows and of any
  `action.yml`; each `package.json`'s scripts, less the programs its own
  packages install; and the Python scripts' `subprocess` calls and
  `shutil.which` lookups that open on a literal program name.

## The coverage scan

`setup_coverage.py` reads each of those for the programs it starts and fails
naming each one no tool of the manifest covers. A tool covers its own key,
the program its check runs and each program it lists under `provides`, such
as the utilities Git for Windows' Bash brings; the documents' install table
names those beside the tool. A word the scan misreads as a program goes under
the manifest's top-level `not_programs`, keyed by the word, with the reason
as its value. Builtins, reserved words, assignments, quoted text, comments,
heredoc bodies and the functions the scripts define start nothing.

## What it does not claim

- A target with no `setup/manifest.json` is not judged: the step does not
  run, and each target's manifest lands under an issue of its own.
- The generator is the head's, as the suites' are, so a pull request that
  changes it is judged by the copy it proposes; the gate holds the documents
  to the configuration, not to an earlier generator.
- No ruleset requires it: it fails the `gate-suites` job.
- The coverage scan reads a step in another shell than bash, PowerShell's
  included, and a Python call that builds its program name at run time, for
  nothing; a program started only so is the manifest's to name by hand.
- A harness sync carries the documents its generator writes: the sync
  tool's apply regenerates them, so a generator whose output changed does
  not leave the sync pull request red. A change to the manifest or to a pin
  file the target owns is still the target's own pull request's to
  regenerate.
- In blueprint-harness, which holds the payload, the step does not run: the
  rendered copy there is a sync behind the payload's, and the harness's own
  suite holds its documents to the payload's copy instead.

## How it runs

Its suites, then the check and the coverage scan, in the `gate-suites` job
of `gates.yml`. Locally,
from the clone's root:

```bash
py -3.12 -m unittest discover -s .github/setup-gate
py -3.12 .github/setup-gate/setup_docs.py check
py -3.12 .github/setup-gate/setup_coverage.py
py -3.12 .github/setup-gate/setup_docs.py generate
py -3.12 .github/setup-gate/setup_docs.py check-tools --role developer
```
