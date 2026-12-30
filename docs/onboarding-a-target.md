# Onboarding a target

How a repository becomes a sync target, in the order the steps must take,
and what a private one changes. `README.md`, *The sync workflow*, owns what a
sync does once a repository is one; `docs/harness-boundaries.md`, *Managed
files*, owns what is managed afterwards. This file owns only the order, and
who takes each step. Written for #892 by reading the code, and corrected by
its first run, which took two private targets through its steps on 2026-12-07
and 2026-12-08.

## The order

Nothing lands here before the repository exists. A `targets.json` entry for
a repository the token cannot check out fails that target's `sync` leg, which
files the red-sync issue, and a `checks` entry in `rulesets/main.json` for a
repository whose rules cannot be read makes `ruleset-check` exit 2, which
turns the required `rulesets` check red on every pull request here. The two
entries cannot land apart either:
`test_every_repository_has_a_checks_entry` in
`harness_sync/tests/test_ruleset.py` holds `targets.json` and the `checks` to
one set of repositories. A private target's entry is in the owner's list
instead, which this repository's files never name, and it counts from the
moment the owner stores it (*What a private target changes*).

| # | Step | Where | Who |
|---|---|---|---|
| 1 | Create the repository, with a `main` holding a first commit | GitHub | the owner |
| 2 | Add it to `HARNESS_SYNC_TOKEN`'s repositories, with the permissions `README.md`, *The sync workflow*, names, and to the token of the machine's `gh` login | the tokens' settings | the owner |
| 3 | Land the target's own files (*What the target holds first*) | the target | a session there |
| 4 | For a public target, open one pull request: `{"repo": "<owner>/<name>"}` in `targets.json`, the repository's `checks` in `rulesets/main.json` naming `harness-drift` alone, its name in `.harness/conduct.json` and in `PUBLIC` in `harness_sync/tests/test_private_target_names.py`, a copy of the target's config, without `own_words`, as `targets/<name>.config.json`, and `docs/setup/README.md` as `py -3.14 payload/.github/setup-gate/setup_docs.py generate` writes it, since the index lists each repository in `targets.json`. For a private one, add its entry to the owner's list, and open no pull request (*What a private target changes*) | here, or the owner's list | a session here, or the owner |
| 5 | `ruleset-apply <repo>` from that pull request's branch; its `rulesets` check then passes and it merges. For a private one, apply it before the owner stores the secret | an admin token, then here | the owner, then the session |
| 6 | Dispatch `sync.yml`; it opens the first sync pull request, which the owner reads and lands by hand | here, then the target | a session here, then the owner |
| 7 | Add the CI jobs (*The target's CI*), and write the *Ship checks* list of required checks | the target | a session there |
| 8 | Widen the `checks` to the target's whole list, in a second pull request or in the owner's list, and apply it as in step 5 | here, then an admin token | a session here, then the owner |

- **Step 2 can miss silently.** A widened token is not always the one the
  secret holds, and nothing reads a secret back: the first run's `sync` legs
  failed on `Not Found` at the target's checkout until the secret was
  replaced. So the owner runs `gh api repos/<owner>/<name>` with the token's
  value in `GH_TOKEN` and stores that same value again.
- **The `gh` login is a token too.** Where it is fine-grained, `/ship` in the
  target reaches nothing until the repository is among its own.
- **Step 3 lands before any ruleset exists**, so it may be the repository's
  first commits. From step 5 on, `main` takes pull requests only.
- **Step 5 comes before step 4's pull request can merge.** `rulesets.yml`
  judges a pull request by whether the branch's data is live, so the
  `rulesets` check is red until the ruleset the branch describes is applied.
  `ruleset-apply` writes the ruleset, which needs Administration read-write
  on the target, so it is the owner's. A login without it gets a 403. The
  session then writes the body this prints to a file, and the owner imports
  that as a new ruleset in the target's settings on GitHub:

  ```bash
  py -3.14 -c "import json, sys; from harness_sync.private import targets; from harness_sync.ruleset import *; print(json.dumps(desired(with_private(load(DATA_PATH), targets(), False), sys.argv[1])))" <owner>/<name>
  ```

  At step 8 the ruleset exists, and an import would add a second `main`,
  which `ruleset-apply` refuses: the owner adds the checks to the one there,
  each with the source its `integration_id` names in that body, GitHub Actions
  but for one another app posts, such as `CodeQL` (`README.md`, *Changes*); or
  imports the body and deletes the old ruleset. Either way `ruleset-check
  --effective <repo>` from the branch says whether the rules and checks in
  force match. It does not read the bypass list, which stays empty.
- **`harness-drift` alone, at first.** The floor refuses a ruleset that
  names no check, and a ruleset naming a check no run reports leaves every
  pull request waiting. `harness-drift` is the one the first sync pull
  request reports itself, since a `pull_request` run takes `gates.yml` from
  the head. Between step 5 and that merge no other pull request can land in
  the target.
- **Step 6's pull request is not `/ship sync`'s.** That route runs
  `sync_pr.py` from the target's `main` and reads the required checks from
  *Ship checks*; `main` holds neither the script nor the command until this
  pull request merges, and *Ship checks* names no required check before
  step 7. A sync opened before step 7 merges is landed the same way, and
  every one after it is `/ship sync #<n>`'s.
- **Step 6's pull request introduces the gates.** `gates.yml` arrives in it
  and its base carries no gate. The commit, drift and comment gates say so
  and judge by the head's copy; the locality gate has nothing to judge; and
  the closure gate refuses a head copy, so `closure-gate` is red on this
  one pull request, which step 4's ruleset does not require. Relaunch the
  target's sessions once it merges, as *The rendered root* says of this
  repository.
- **Step 7 cannot come earlier.** The job runs
  `.claude/scripts/harness-legs.py` and
  `.claude/scripts/shard-harness-suite.py`, which the first sync delivers.
- **Step 8 comes last** because a required check must be one the target's
  CI already reports. It takes the list from the target's *Ship checks*, and
  no gate compares the two.
- **The copy under `targets/`, or the `config` in the owner's list, is what the
  suites read.** `test_ruleset.py` requires `harness-drift` of every repository
  with a config there, and `test_target_configs.py` holds every config there to
  its rules, and refuses a target with none. From then on a `Sync` run
  opens a pull request here when a public target's copy differs from its own,
  and a private target's leg runs the suites over the config the target has, so
  the owner's list may fall behind it (`README.md`, *The sync workflow*).

## What the target holds first

All of it is the target's own: no sync writes or deletes any of these.

- **`.harness/config.json`**, the one input written by hand.
  `harness_sync/config.py` owns the schema: `repo` and `task_list` are
  required; `settings` holds `env`, `allow`, `deny` and `hooks`; `local` and
  `exclude` are lists of relative POSIX globs; `deps_hold` names the
  dependencies the `/deps` night leaves to the owner; `shared_documents`
  names, each by its whole path, the documents many changes amend by
  addition, an ADR index first, which no dispatched group claims;
  `battery_floor`, 30 unless it says otherwise, is the percent of the battery
  under which a night lets the machine sleep; `batch_part`, 15 unless it says
  otherwise, is the most open items of the `Low findings batch` one pull
  request takes;
  `own_words`, in a
  private target, holds the sha256 digest of each word, besides its
  repository's name, that no issue or comment in a public repository may
  name, each made by `py -3.14 .claude/scripts/private_names.py hash
  <word>`; whoever guesses a word confirms it by hashing the guess, so no
  tracked file here holds the list. The target's copy is the `config` of its
  entry in the owner's list, which may keep it.
  `task_list` is
  `.todo/<name>.md`. `local` names every file the target keeps for itself
  inside a managed directory, and `exclude` a managed path it does not take,
  as this repository and `blueprint-frontend` exclude
  `.github/output-gate/**`, a .NET gate.
- **`.harness/sweep-rows.tsv`**, the rows the two sweeps cut the checkout
  into. `sweep-slices.sh` exits 3 without it, so neither sweep starts and
  `test_sweep_slices.py` fails in step 7's job. It holds a row for each tree
  the target has, those the first sync brings included (`.claude/`,
  `.github/`, `.harness/` and `docs/`), one for the files at the root, and
  the `-` line after every directory's row.
- **`.gitignore`** carrying `.claude/worktrees/`, which
  `git-worktree-fork.sh` requires; `artifacts/`, where a review round's
  inputs and a hand-back script are written; and `__pycache__/` and
  `.claude/cache/`, what the guards and the code index leave in every
  checkout. Without those two a worktree holds untracked files once a guard
  has run in it, and `git-worktree-remove.sh` refuses it.
- **`CLAUDE.md`** with `@.harness/agent-rules.md` on a line of its own. The
  file it imports arrives with the first sync.
- **`docs/harness-local.md`** with the four headings
  `docs/harness-boundaries.md`, *Managed files*, fixes. Before step 7,
  *Ship checks* cannot yet name the required checks; it names them in the
  pull request that adds the job.
- **An allowance in its secret scan, where it has one**, for
  `.harness/manifest.json` and `.claude/scripts/test_git_argv_guard.py`,
  both of which the first sync brings. gitleaks' default rules report
  `generic-api-key` on them though neither holds a secret: on the manifest's
  sha256 of a file whose path contains `token`, and on the suite's line
  that sets its stand-in `winreg`'s key constants. For gitleaks, that is a
  `.gitleaks.toml` that extends the default rules and allows the two paths.
  It lands before the target's ruleset is applied (step 5): from there
  until the first sync pull request merges, no other pull request can.

## The target's CI

The jobs of step 7 are the target's own too.

- **The harness suite.** `blueprint-frontend`'s `harness` job in its `ci.yml`
  is the shape to copy: one leg per host, each running
  `shard-harness-suite.py`, the Linux one on every pull request and the
  Windows and macOS ones where `harness-legs.py` says the pull request
  reaches them (`docs/harness-boundaries.md`, *The suite's shard runner* and
  *The harness legs decision*, whose sample also skips a leg `main` has
  already proved).
- **Three gates of every target's that `gates.yml` does not run**: the
  workflow lint, the issue-form gate and the plan-size gate. Each one's
  `README.md` under `.github/` says the target's CI runs it. One job named
  `workflow-lint` can run all three. The issue-form gate's step lists the
  labels, so a private target's job grants itself `issues: read`.
- **The duplication gate's baseline.** `gates.yml` runs the gate, which
  judges nothing until the target has a
  `.github/duplication-gate/baseline.json`.
  `.github/duplication-gate/README.md` gives its form and the commands that
  record it.
- **The list-shape gate's config, once a tree is clean.** `gates.yml` runs
  the gate over the lines a pull request touches from the first day. After
  its `--fix` has gone over a tree, `.github/list-shape-gate/config.json`
  names that tree under `clean`, and the gate judges it whole; the target's
  generated files go under `except`. `.github/list-shape-gate/README.md`
  gives the form, and the target's style guide cites
  `docs/harness/list-shape.md` for the rule.
- **One Python version, in the target's own files too.** `gates.yml` runs the
  Python version gate over the whole tree from the first sync, so a workflow,
  script or document of the target's that names another version than
  `.harness/python-version` is red, and so is a pinned requirement set that
  does not say which Python it was locked for. While a move is under way the
  version being left passes too.
  `.github/python-version-gate/README.md` says what it reads.
- **The output gate, where the target does not exclude it.** It runs after
  the target's own build, as `.github/output-gate/README.md` says.
- **The labels come before the issue-form gate.** A new repository has only
  GitHub's default ones, and the gate fails until every choice on the form is
  a label. `bash .claude/scripts/gh-label-ensure.sh <name>` creates each
  missing one, and its usage line lists the names.
- **The plan-size gate fails on a missing `docs/superpowers/plans/`**, so
  until the target has a plan its step is conditional on
  `hashFiles('docs/superpowers/plans/**') != ''`.

## Starting from a sibling

A new target of a sibling's kind copies the shape of that sibling's own
files and none of their content.

- **The config.** Copy `repo`, `task_list` and the empty `settings`, and
  rewrite the rest. A sibling's `local` list names that sibling's own
  commands, scripts and suites; a new target lists a file there only once it
  has the file. A sibling's `allow` grants its check runner; a new target
  grants its own once *Ship checks* names one. `exclude` follows the stack:
  a target with no .NET build excludes `.github/output-gate/**`.
- **`docs/harness-local.md`.** Keep the four headings and the *Documents*
  roles; every path in a sibling's rows, every check in its *Ship checks*
  and every entry in its *Residuals* and *Review examples* is about that
  sibling's product. A row whose document the new target lacks reads
  `none`; with no change contract there is no `locality-gate` to require
  and `/ship` step 5 runs no locality read, as here.
- **A sibling's local scripts and suites** (`npm-checks.sh`,
  `dotnet-test.sh`, the `test_*_<name>.py` suites) are copied only by the
  target's own decision, each renamed and listed under `local`.
- **A registry that needs a token.** A target that installs packages from
  GitHub Packages needs a token to install, in CI and on the owner's
  machine, whatever the package's visibility. That is the target's own to
  settle, in its workflows and its check runner, and no payload file reads a
  registry. The token never goes in a tracked file: CI takes it from the
  workflow's own token or a secret, and a session from the user-level
  package config. A check a sibling runs against the public registry, such
  as `blueprint-frontend`'s lockfile check in its `ci.yml`, is not copied
  unchanged.

## The task list and the board

Nothing here is per target. `dispatch_board.py` reads the list's path from
the checkout's own `.harness/config.json`, and `/dispatch` and `/deps` run in
one repository at a time. The list does not exist until a session makes it:
`py -3.14 .claude/scripts/dispatch_board.py tasks init`, once, after the
first sync has delivered the script. A machine-level schedule that names
repositories, such as the owner's nightly `/deps` task, is outside every
repository and gains the new one by the owner's hand.

## What a private target changes

- **No tracked file here names it, and the owner's list does.** This
  repository is public. `README.md`, *The private targets*, owns the list, its
  two places and how the owner stores it; a target's entry holds its `repo`,
  its `checks`, each by its name alone, the `config` `targets/` would, and
  `runner`. So steps 4 and 8 are the owner's edits of
  `.private/harness-targets.json`, in this order: the file, `ruleset-apply
  <repo>`, which reads it, and then the secret, since the `rulesets` check of
  every pull request here reads the secret and is red until the ruleset it
  describes is live. A session writes the edit as a hand-back script. Every
  file, a suite included, says `a private target` or uses an invented name,
  and `harness_sync/tests/test_private_target_names.py` refuses the name.
- **The `rulesets` check reads it with a token of its own.** The workflow's
  own token reaches no other private repository, so `rulesets.yml`'s read
  carries `RULESETS_READ_TOKEN` (`README.md`, *Changes*). Before step 4 the
  owner adds the new repository to that token's repositories, as step 2 does
  for the sync token. A run with no `PRIVATE_TARGETS`, a Dependabot pull
  request's among them, is red before it reads anything; one that lacks
  `RULESETS_READ_TOKEN` alone reads with the workflow's token and is red on a
  private repository's entry.
- **Rulesets may not be offered at all.** GitHub offers rulesets on a
  private repository of a personal account only on a paid plan, which this
  account had when the first two were applied. Without one
  step 5 has nothing to apply, the `rulesets` check of every pull request
  here stays red once the secret holds the entry, and the repository cannot
  become a target as the suites stand; the owner checks the plan before
  step 1.
- **Actions minutes are billed.** A public repository's runs are free; a
  private one's are not, and a macOS or Windows minute costs several Linux
  ones. The three-host `harness` job is where that shows, so which hosts a
  private target runs is settled in step 7, Linux alone being the cheapest.
  Each job is billed too, so the three gates above can share one.
- **`/ship` waits on the checks through `pr-checks.sh`, as everywhere.** A
  fine-grained token cannot read check runs in a private repository, so the
  Actions jobs and the commit statuses answer alone there (#899), and a check
  another app posts is not seen. The first sync delivers the script.
- **The token.** `HARNESS_SYNC_TOKEN` is fine-grained, so it reaches a new
  repository only once the owner adds it (step 2). Nothing else about the
  sync differs: the target's checkout and every fetch and push to it already
  go through that token.
- **The gates.** `gates.yml` fetches this repository's payload over plain
  HTTPS with no token, which a private target's runner can do as well as a
  public one's. The closure gate reads the issues GitHub says a pull request
  closes, a list that comes back empty in a private repository without the
  `issues: read` that `gates.yml` grants its job (#908).
- **Issues filed here from the target are public.** `gh-issue-harness.sh`
  files a sync's payload findings in this repository. A session in a private
  target writes those bodies about the payload file alone, with nothing of
  its own product in them.
