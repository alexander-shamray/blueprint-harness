# The setup gate

**The claim: a target's first-time setup documents under `docs/setup/` are
what `setup_docs.py` writes from the target's own `setup/manifest.json` and
the files that set a version where the manifest names one.** A pull request
that changes a pin file or the manifest without the regenerated documents is
red, so the documents follow the configuration with no hand step. Every
program the target's scripts start is one the manifest names, and the site the
documents make builds with no warning.

## What it reads

- `setup/manifest.json`, the target's own: the tools each role needs, the
  file that pins each version, the check and install lines, the secrets, the
  first steps and the common failures.
- Each file a tool's version names, read for the pin or the minimum.
- `targets.json` where the root holds one, which only the harness does: it
  makes the home page, `docs/setup/README.md`, the cross-repository index.
  Elsewhere the home page names the target's roles and links the harness's
  published index.
- For `setup_coverage.py`, every file the clone tracks that starts a
  program, but the files `.harness/manifest.json` names, which the harness's
  sync writes and the harness's own scan covers from its payload: the shell
  scripts and hooks, by suffix or by a `sh` or `bash` interpreter line; the
  bash `run:` steps of the workflows and of any `action.yml`; each
  `package.json`'s scripts, less the programs its own packages install; and
  the Python scripts' `subprocess` calls and `shutil.which` lookups that open
  on a literal program name.

## The coverage scan

`setup_coverage.py` reads each of those for the programs it starts and fails
naming each one no tool of the manifest covers. A tool covers its own key,
the program its check runs and each program it lists under `provides`, such
as the utilities Git for Windows' Bash brings; the documents' install table
names those beside the tool. A word the scan misreads as a program goes under
the manifest's top-level `not_programs`, keyed by the word, with the reason
as its value. Builtins, reserved words, assignments, quoted text, comments,
heredoc bodies and the functions the scripts define start nothing.

## The site

`generate` also writes `mkdocs.yml`, an MkDocs Material site over
`docs/setup/`: the home page first, then each role, so the footer's previous
and next follow the setup order, and search over them all. Its validation
raises a dead link, a missing anchor and a page left out of the navigation
to warnings, so `mkdocs build --strict` fails on each.

- **A pull request** builds it in the `gate-suites` job of `gates.yml`,
  wherever the root holds `mkdocs.yml`.
- **A push to `main`** builds it again in `setup-site.yml` and publishes it
  with GitHub Pages, at `https://<owner>.github.io/<repository>/`, where the
  repository is public. A private repository's site is never published, only
  built and served locally. Pages, with GitHub Actions as its source, is the
  owner's switch in the repository's settings.
- **Locally**, with the packages installed into a virtual environment under
  `artifacts/`:

  ```bash
  py -3.12 -m venv artifacts/site-venv
  artifacts/site-venv/Scripts/python -m pip install --require-hashes --no-deps -r .github/setup-gate/site-requirements.txt
  artifacts/site-venv/Scripts/python -m mkdocs serve
  ```

  On macOS and Linux the interpreter is `artifacts/site-venv/bin/python`.

`site-requirements.txt` pins MkDocs and the Material theme and hash-locks
every package they pull in. To move a pin, change it and compile the file
again with pip-tools, keeping its comment header:

```bash
artifacts/site-venv/Scripts/python -m pip install pip-tools
artifacts/site-venv/Scripts/python -m piptools compile --generate-hashes --allow-unsafe --no-header --strip-extras --annotation-style line -o site-requirements.txt site-requirements.in
```

where `site-requirements.in` holds the two `name==version` lines.

## The link check

`setup_docs.py links` asks every external URL the manifest and the
documents name, download pages included, and passes one that answers 2xx
after its redirects; one that does not on two tries 30 seconds apart is
dead. With `--file` it files each dead one as an issue titled for its URL,
labelled `bug`, `low` and `documentation`, unless an open `documentation`
issue already holds that title. `setup-links.yml` runs it every Monday, on
the runner `CI_RUNS_ON` names where a private target sets it, and only where
the root holds `setup/manifest.json`.

## The tool check on each system

`setup_docs.py check-tools` checks every tool a role needs on this machine,
or every role's with no `--role`, and prints one row per tool: found,
wanted, status and the line that fixes it. `--json` prints the same as one
object, `system`, `ok` and each role's `ok` and `tools`, for a script or CI.
It exits 0 when every role passes, 1 when a tool not marked optional is
missing, old or the wrong program, and 2 when the manifest cannot be read.

`setup-tools.yml` runs it on a clean hosted Ubuntu, Windows and macOS
runner, on each push to `main` that changes the manifest or this directory,
so the check is proved on each system a tool names rather than only
written. It runs on no schedule: a scheduled run's event names no
repository, so the job could not tell a private one. A clean runner may
lack a tool, so exit 1 is printed and not judged; the job is red only when
the check exits 2 or prints no JSON.

## What it does not claim

- A target with no `setup/manifest.json` is not judged: the step does not
  run, and each target's manifest lands under an issue of its own.
- The generator is the head's, as the suites' are, so a pull request that
  changes it is judged by the copy it proposes; the gate holds the documents
  to the configuration, not to an earlier generator.
- No ruleset requires it: it fails the `gate-suites` job.
- The coverage scan reads nothing of a step in another shell than bash,
  whether the step or its job's or workflow's `defaults` names it, nor of a
  Python call that builds its program name at run time; a program started
  only so is the manifest's to name by hand.
- A tool marked `"optional": true` is checked and its fix printed, but its
  absence leaves the role's check passing; the documents mark it optional.
- A repository whose own `mkdocs.yml` serves anything but `docs/setup/` is
  refused rather than overwritten, by the gate's check and by a sync's apply
  alike, until it is renamed.
- Material for MkDocs announces its end of life for May 2027, with Zensical,
  which reads the same `mkdocs.yml`, as its successor; the pin holds until a
  pull request moves it.
- A harness sync carries the documents its generator writes: the sync
  tool's apply regenerates them, so a generator whose output changed does
  not leave the sync pull request red. A change to the manifest or to a pin
  file the target owns is still the target's own pull request's to
  regenerate.
- A private repository runs no job of `setup-tools.yml`: a hosted Windows
  or macOS minute is billed there, and its own runner is Linux alone.
- In blueprint-harness, which holds the payload, the step does not run: the
  rendered copy there is a sync behind the payload's, and the harness's own
  suite holds its documents to the payload's copy instead.

## How it runs

Its suites, then the check, the coverage scan and the site's strict build,
in the `gate-suites` job of `gates.yml`. Locally,
from the clone's root:

```bash
py -3.12 -m unittest discover -s .github/setup-gate
py -3.12 .github/setup-gate/setup_docs.py check
py -3.12 .github/setup-gate/setup_coverage.py
py -3.12 .github/setup-gate/setup_docs.py generate
py -3.12 .github/setup-gate/setup_docs.py check-tools --role developer
py -3.12 .github/setup-gate/setup_docs.py check-tools --json
py -3.12 .github/setup-gate/setup_docs.py links
```
