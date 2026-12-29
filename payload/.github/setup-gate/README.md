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
as its value. Builtins, reserved words, assignments, quoted text but for a
command substitution in it, comments,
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
  py -3.14 -m venv artifacts/site-venv
  artifacts/site-venv/Scripts/python -m pip install --require-hashes --no-deps -r .github/setup-gate/site-requirements.txt
  artifacts/site-venv/Scripts/python -m mkdocs serve
  ```

  On macOS and Linux the interpreter is `artifacts/site-venv/bin/python`.

`site-requirements.txt` pins MkDocs and the Material theme and hash-locks
every package they pull in. To move a pin, change it and compile the file
again with pip-tools, keeping its comment header, whose last line names the
Python it was compiled under, as `.github/python-version-gate/README.md` asks:

```bash
artifacts/site-venv/Scripts/python -m pip install pip-tools
artifacts/site-venv/Scripts/python -m piptools compile --generate-hashes --allow-unsafe --no-header --strip-extras --annotation-style line -o site-requirements.txt site-requirements.in
```

where `site-requirements.in` holds the two `name==version` lines.

## The link check

`setup_docs.py links` asks every external URL the manifest and the
documents name, download pages included, and passes one that answers 2xx
after its redirects; one that does not on two tries 30 seconds apart is
dead. Where the manifest's own repository is private, its own URLs are left
out, since they answer 404 to a probe that carries no token. The check exits 2,
with nothing probed, where it names such a URL and cannot read whether the
repository is private. With `--file` it files each dead one as an issue titled for its URL,
labelled `bug`, `low` and `documentation`, unless an open `documentation`
issue the owner or the workflow token opened already holds that title.
`setup-links.yml` runs it every Monday, on
the runner `CI_RUNS_ON` names where a private target sets it, and only where
the root holds `setup/manifest.json`.

## The tool check

`setup_docs.py check-tools` checks every tool a role needs on this machine,
or every role's with no `--role`, and prints one row per tool: found,
wanted, status and the line that fixes it. `--json` prints the same as one
object, `system`, `ok` and each role's `ok` and `tools`, for a script or CI.
It exits 0 when every role passes, 1 when a tool not marked optional is
missing, old or the wrong program, and 2 when the manifest cannot be read.

## The doctor

`doctor.py` sets a machine up from the same manifests. `doctor.sh`, on macOS
and Linux, and `doctor.ps1`, on Windows, start it, and install Python 3.14
first, once agreed to, where there is none. Run from a clone's root, it reads
that clone's manifest, for every role or the one `--role` names; from the
harness's clone, `--repo <name>` reads another repository's and `--all` every
one's, each in its clone beside this one, in the index's order. The private
targets come after them, read from `.private/harness-targets.json` beside the
clones where the machine has it, since the harness is public and no document
of its names one.

- **`check`** changes nothing. It prints one table, the item, what was
  found and wanted, its status and the line that fixes it, for the clone,
  each tool, and each secret's and variable's presence, never its value.
  `--json` prints the same. It exits 1 when anything not marked optional is
  missing.
- **`install`** lists what `check` finds missing and asks once, or not at all
  under `--yes`. On Linux every apt package goes in one `sudo` run, and on
  Windows every line marked `elevated` in one administrator's PowerShell. A
  line marked `settings`, which changes the system's own settings, is listed
  apart and always asked for, `--yes` or not. It then checks again, and opens
  the download page of each tool still missing, with its steps; under `--yes`
  it only prints them. An optional tool is installed under `--optional`.
- **`clone`** clones each repository not yet there with `gh`, then runs each
  one's `clone.steps`. It reads `--repo`, and every repository without it.
- **`secrets`** names each secret, what it may do and where to create it.
  For one that is missing it runs the sign-in the manifest names, once
  agreed, or reads the value with a masked prompt and keeps it where the
  manifest says; one the manifest gives no place for is only named.
- **`smoke`** runs each role's first steps, each stopped, with what it
  started, at its bound, and prints how each ended.

Each exits 0 when all is well, 1 when something is missing or failed, and 2
when it cannot run. The manifest keys the doctor reads beyond the
generator's, each optional; `clone.steps` and a secret's `create` and
`optional` are written into the documents too:

| Where | Key | Says |
|---|---|---|
| a tool | `elevated` | the systems where its install line needs an administrator |
| a tool | `settings` | the systems where that line changes the system's settings |
| `clone` | `steps` | the first-time steps: `text`, `commands` and, where one needs an optional tool, that `tool`'s key |
| a secret | `check` | `run`, a command that exits 0 where the secret is there, and `names`, a word its output must then hold |
| a secret | `env` | the variable that holds it, read for presence |
| a secret | `login` | the sign-in that obtains it, run in the terminal |
| a secret | `store` | `user-environment`, the user's own environment on Windows and the shell's profile elsewhere, under `env`; or a program's words, handed the value on its standard input |
| a secret | `create`, `optional` | the page to create it on; whether `check` passes without it |
| a step | `minutes` | its bound, 15 without it |
| a step | `smoke` | the commands `smoke` runs in place of `commands`, for a step that asks or never ends; an empty list leaves the step to a person |
| a step | `ready` | a URL that proves a step that never ends: once it answers 2xx, the step passes and is stopped |

## The doctor on each system

`setup-tools.yml` runs `doctor check --json` on a clean hosted Ubuntu,
Windows and macOS runner, started by the script a new machine starts it by,
on each push to `main` that changes the manifest or this directory,
so the check is proved on each system a tool names rather than only
written. It runs on no schedule, since the verdict moves with those paths
and each run takes three hosted runners. A clean runner may lack a tool, so
exit 1 is printed and not judged; the job is red only when the check exits 2
or prints no JSON.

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
- The doctor's installs and sign-ins are proved on no runner: its suite runs
  them on fakes, and starts and stops real processes for the bounds alone.
- The doctor judges a tool by its check, never by an installer's exit code,
  which for winget is not 0 where the package is already the newest.
- A variable kept in the shell's profile is there in plain text, readable by
  its owner alone, until the owner removes the line. CodeQL reports that
  write, `keep_in_profile()`, as clear-text storage in a target it scans, and
  rightly. It is the one exception to the rule on a CodeQL alert in
  `docs/harness/working-rules.md`, *Review*: the path is taken on
  purpose, so no code breaks it, and the owner alone may dismiss the alert.
- On Windows a process a step starts and lets go of, its parent gone, is out
  of reach when the step is stopped.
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
py -3.14 -m unittest discover -s .github/setup-gate
py -3.14 .github/setup-gate/setup_docs.py check
py -3.14 .github/setup-gate/setup_coverage.py
py -3.14 .github/setup-gate/setup_docs.py generate
py -3.14 .github/setup-gate/setup_docs.py check-tools --role developer
py -3.14 .github/setup-gate/setup_docs.py check-tools --json
py -3.14 .github/setup-gate/doctor.py check
py -3.14 .github/setup-gate/setup_docs.py links
```
