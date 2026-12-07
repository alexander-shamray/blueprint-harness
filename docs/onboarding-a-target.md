# Onboarding a target

How a repository becomes a sync target, in the order the steps must take,
and what a private one changes. `README.md`, *The sync workflow*, owns what a
sync does once a repository is one; `docs/harness-boundaries.md`, *Managed
files*, owns what is managed afterwards. This file owns only the order, and
who takes each step. Written for #892, on 2026-12-07, by reading the code:
no repository has been onboarded by it yet, and every target so far is
public, so *What a private target changes* is read from the code and not
measured.

## The order

Nothing lands here before the repository exists. A `targets.json` entry for
a repository the token cannot check out fails that target's `sync` leg, which
files the red-sync issue, and a `checks` entry in `rulesets/main.json` for a
repository whose rules cannot be read makes `ruleset-check` exit 2, which
turns the required `rulesets` check red on every pull request here. The two
entries cannot land apart either:
`test_every_repository_has_a_checks_entry` in
`harness_sync/tests/test_ruleset.py` holds `targets.json` and the `checks` to
one set of repositories, which the test names.

| # | Step | Where | Who |
|---|---|---|---|
| 1 | Create the repository, with a `main` holding a first commit | GitHub | the owner |
| 2 | Add it to `HARNESS_SYNC_TOKEN`'s repositories, with the permissions `README.md`, *The sync workflow*, names | the token's settings | the owner |
| 3 | Land the target's own files (*What the target holds first*) | the target | a session there |
| 4 | Open one pull request: `{"repo": "<owner>/<name>"}` in `targets.json`, the repository's `checks` in `rulesets/main.json` naming `harness-drift` alone, the repository in `test_ruleset.py`'s set, and a copy of the target's config as `targets/<name>.config.json` | here | a session here |
| 5 | `ruleset-apply <repo>` from that pull request's branch; its `rulesets` check then passes and it merges | an admin token, then here | the owner, then the session |
| 6 | Dispatch `sync.yml`; it opens the first sync pull request, which the owner reads and lands by hand | here, then the target | a session here, then the owner |
| 7 | Add the CI job that runs the harness suite, and write the *Ship checks* list of required checks | the target | a session there |
| 8 | Open a second pull request widening the `checks` to the target's whole list, and apply it as in step 5 | here, then an admin token | a session here, then the owner |

- **Step 3 lands before any ruleset exists**, so it may be the repository's
  first commits. From step 5 on, `main` takes pull requests only.
- **Step 5 comes before step 4's pull request can merge.** `rulesets.yml`
  judges a pull request by whether the branch's data is live, so the
  `rulesets` check is red until the ruleset the branch describes is applied.
  `ruleset-apply` reads the ruleset whole, which needs admin, so it is the
  owner's.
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
  CI already reports.
- **The copy under `targets/` is what the suites read.**
  `test_ruleset.py` requires `harness-drift` of every repository with a
  config there, and `test_target_configs.py` holds every config there to
  its rules; a target with none is outside both.

## What the target holds first

All of it is the target's own: no sync writes or deletes any of these.

- **`.harness/config.json`**, the one input written by hand.
  `harness_sync/config.py` owns the schema: `repo` and `task_list` are
  required; `settings` holds `env`, `allow`, `deny` and `hooks`; `local` and
  `exclude` are lists of relative POSIX globs; `deps_hold` names the
  dependencies the `/deps` night leaves to the owner. `task_list` is
  `.todo/<name>.md`. `local` names every file the target keeps for itself
  inside a managed directory, and `exclude` a managed path it does not take,
  as this repository and `blueprint-frontend` exclude
  `.github/output-gate/**`, a .NET gate.
- **`.gitignore`** carrying `.claude/worktrees/`, which
  `git-worktree-fork.sh` requires, and `artifacts/`, where a review round's
  inputs and a hand-back script are written.
- **`CLAUDE.md`** with `@.harness/agent-rules.md` on a line of its own. The
  file it imports arrives with the first sync.
- **`docs/harness-local.md`** with the four headings
  `docs/harness-boundaries.md`, *Managed files*, fixes. Before step 7,
  *Ship checks* cannot yet name the required checks; it names them in the
  pull request that adds the job.

The CI job of step 7 is the target's own too. `blueprint-frontend`'s
`harness` job in its `ci.yml` is the shape to copy: one leg per host, each
running `shard-harness-suite.py`, the Linux one on every pull request and
the Windows and macOS ones where `harness-legs.py` says the pull request
reaches them (`docs/harness-boundaries.md`, *The suite's
shard runner* and *The harness legs decision*).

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
`py -3.12 .claude/scripts/dispatch_board.py tasks init`, once, after the
first sync has delivered the script. A machine-level schedule that names
repositories, such as the owner's nightly `/deps` task, is outside every
repository and gains the new one by the owner's hand.

## What a private target changes

- **The repository's name is published.** This repository is public, and
  `targets.json`, `rulesets/main.json` and each `Sync` run's job names carry
  every target's name.
- **The `rulesets` check cannot read it.** `rulesets.yml` runs
  `ruleset-check --effective` over every repository in `rulesets/main.json`
  with the workflow's own token, which reaches no other private repository.
  So step 4 needs a change here first: a way for that read to carry a token,
  or to leave a private repository to a run that has one. A token for a
  `pull_request` run would be a repository secret, which a branch's workflow
  edit can read (`README.md`, *Why an environment*); the scheduled and
  `main` runs can take one from an environment. Which, and what scope the
  token has, is the owner's to decide, and is the one code change #892 owes.
- **Rulesets may not be offered at all.** GitHub offers rulesets on a
  private repository of a personal account only on a paid plan. Without one
  step 5 has nothing to apply, step 4's `rulesets` check stays red, and the
  repository cannot become a target as the suites stand; the owner checks
  the plan before step 1.
- **Actions minutes are billed.** A public repository's runs are free; a
  private one's are not, and a macOS or Windows minute costs several Linux
  ones. The three-host `harness` job is where that shows, so which hosts a
  private target runs is settled in step 7.
- **The token.** `HARNESS_SYNC_TOKEN` is fine-grained, so it reaches a new
  repository only once the owner adds it (step 2). Nothing else about the
  sync differs: the target's checkout and every fetch and push to it already
  go through that token.
- **The gates.** `gates.yml` fetches this repository's payload over plain
  HTTPS with no token, which a private target's runner can do as well as a
  public one's.
- **Issues filed here from the target are public.** `gh-issue-harness.sh`
  files a sync's payload findings in this repository. A session in a private
  target writes those bodies about the payload file alone, with nothing of
  its own product in them.
