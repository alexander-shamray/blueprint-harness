# Harness-local: blueprint-harness

What the payload's commands name by role, filled in for this repository.
The four headings are fixed by `docs/harness-boundaries.md`, *Managed
files*; this file is the repository's own and no sync writes it.

## Documents

| Role | Path |
|---|---|
| Change contract | none |
| Style guide | none |
| Testing document | `README.md`, *Tests* |
| Product specification | none |
| Roadmap | none |
| Closed records | none |
| Measurements | none |

This repository's plans and specs live in `blueprint-backend`'s
`docs/superpowers/`, so it keeps no roadmap of its own, and the token
figures behind `docs/harness/token-rules.md` are backend's measurements,
but for those its *What the user's settings load* holds.

## Ship checks

None. CI runs every check the repository has: `sync-tool-suites` over
`harness_sync/`, the payload's issue forms and, by `actionlint` with
`shellcheck`, the payload's workflows, `sync-tool-viewer` over `viewer/`,
`payload-suites` and `payload-viewer` over the payload applied to a
worktree, and the gates the sync renders. `sync-tool` and
`payload-suites (ubuntu-latest)` run nothing of their own: each is green only
where every job it needs passed, and `harness_sync/tests/test_suite_jobs.py`
holds which job runs which suite.

A session still runs the suites its change reaches before each commit
(`docs/harness/working-rules.md`, *Tests and gates*), and between review rounds
those its fix reaches and no more: for `viewer/`, `harness_sync/` and the other
trees of this repository's own `py -3.12 .claude/scripts/shard-harness-suite.py
--selective`, or by hand the suites that name the changed file; for `payload/`,
which that run cannot place, the suites that name it, in the rendered clone
`README.md` *Tests* makes. The whole of either is CI's, on the head that merges.

A limit the payload's comment gate loosens is used by the payload's own text
only in a later sync than the one that delivers it, once every target holds it,
which `harness_sync/tests/test_held_limits.py` keeps.

The required checks, which `/ship` step 6's wait holds the list to: `sync-tool`,
`payload-suites (ubuntu-latest)`, `payload-suites (windows-latest)`,
`payload-suites (macos-latest)`, `harness-drift`, `closure-gate`, `commit-gate`
and `rulesets`. There is no change contract, so no `locality-gate`, and step 5
runs no locality read.

`.github/workflows/python-next.yml` runs `ci.yml` whole a second time on each
pull request, on Python 3.14, the version every repository moves to (#1498).
Its checks are named `next / …` and none is required, but `/ship` waits for
every check, so one that fails there is mended in the same pull request. It
runs on no push, and the move to 3.14 deletes it.

Step 6's merge-time guard is `.github/workflows/main-red-guard.yml`, which
is no required check. On the pull request's merge ref it calls `ci.yml`
whole where the pull request's own run skipped the windows and macos legs,
as `harness_sync/legs.py` decides, each such leg skipping where `main` has
passed it over the same bytes (`docs/harness-boundaries.md`, *The harness legs
decision*), and runs each recurring cause's check in
`.github/main-red-guard/causes.json` whose `paths` prefix a touched path;
`harness_sync/guard.py` decides both. Given the head the guard last passed on,
it runs what changed after it, but the whole pull request where that head
lacks a commit of `main` the merge ref holds, and every cause the pull request
touches where `causes.json` changed after it. It runs `ci.yml` whole too where
`main` changed `ci.yml` or `legs.py` since the branch forked, and asks for a
rebase where `main` changed either, `causes.json` or `guard.py` after the merge
ref was built, which GitHub does not rebuild when `main` moves. An entry is
`issue`, `paths`, `os` (`ubuntu-latest`, `macos-latest` or `windows-latest`)
and `run`, a bash line run from the merge ref's root with Python 3.12; its
issue adds it and removes it.

## Residuals

Beyond `docs/harness-boundaries.md`'s own, three:

- **The action pins move by an issue, not by Dependabot.** The workflows under
  `.github/workflows/` and `payload/.github/workflows/` name
  `actions/checkout`, `actions/setup-python`, `actions/upload-artifact` and
  `actions/cache` by commit SHA, `.github/workflows/codeql.yml` names `github/codeql-action`'s
  `init`, `analyze` and `upload-sarif` so too, and `payload/.github/workflows/setup-site.yml`
  names `actions/upload-pages-artifact` and `actions/deploy-pages`, each
  with its tag in a trailing comment (#715). `.github/workflows/action-pins.yml`
  compares each with its action's newest release every Monday, by `py -3.12 -m
  harness_sync action-pins`, and files the ones behind as one issue, which
  `/dispatch` may launch and which it rewrites while open; a target's night
  files the bump it met first (`docs/commands/deps.md`, *A bump of managed
  files is the harness's*). One pull request moves every copy of a pin but the
  rendered root workflows, which the next sync renders from the payload's
  (#724). A Dependabot entry could read `/payload/.github/workflows`, but its
  pull requests could not land: GitHub gives Dependabot's runs no repository
  secret, so the required `rulesets` check is red on each (#1354).
- **The jscpd pin moves by hand.**
  `payload/.github/duplication-gate/package-lock.json` names jscpd and
  everything it pulls in, and it is moved at each security sweep, or when an
  advisory names a package in it. A new jscpd may count differently, so each
  target's baseline is recorded again after the sync that carries it.
  `payload/.github/setup-gate/site-requirements.txt`, the setup site's MkDocs
  and Material pins with every package they pull in, hash-locked, moves the
  same way, compiled again as that directory's `README.md`, *The site*, says.
- **An answer from the run viewer does not prove the owner gave it.** Any
  process of this user, a night's executor included, can read the viewer's key
  and the page's token and send one, or write the inbox file itself. What
  bounds it is that the helper tells each such answer in Telegram before it
  records it, and that no approval of a script or a merge and no work labelled
  `agent-skip` is given there (`docs/commands/conduct.md`, *An answer from the
  run viewer*). An answer forged and then overlooked in the chat is accepted:
  such a process could already run the conductor's helpers under this user.

## Review examples

- A payload line that cites a document, command or section only one target
  has: `harness_sync/tests/test_payload_references.py` names the shapes it
  catches, and a reviewer reads for the ones it cannot, such as a document
  named by its title rather than its path.
- An edit to a rendered root copy rather than to `payload/`, which the drift
  gate refuses only once the pull request reaches CI.
- A suite that reads a tree it constructed instead of the payload or the
  rendered root, so it passes whatever the shipped files say.
