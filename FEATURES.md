# What blueprint-harness provides

`blueprint-harness` is a shared Claude Code harness: the hooks, guard
scripts, slash commands, read-only agent profiles, CI gates and working
rules that let AI coding agents take work from an issue to a merged pull
request in several repositories, safely and without a human in the middle.
It is kept here once, in `payload/`, and rendered into every repository
`targets.json` lists by an ordinary sync pull request, this repository
included, so its own sessions run under the harness they develop. This file
catalogues what it does for the repositories and developers using it;
[`TECH-STACK.md`](TECH-STACK.md) is the technical profile behind it.
`README.md` owns the layout, the tests and the sync workflow, and every item
below links to the file that owns its detail.

## Sync and drift control across repositories

- **Sync tool.** A Python 3.12, standard-library-only command line that
  applies the payload to a target, renders its settings and records a
  manifest, so one change here reaches every target the same way.
  [`harness_sync/`](harness_sync/), entry point
  [`harness_sync/__main__.py`](harness_sync/__main__.py).
- **Manifest of managed files.** Each sync leaves the harness commit and a
  SHA-256 per managed file in the target's `.harness/manifest.json`, which
  is what makes drift detectable at all.
  [`harness_sync/manifest.py`](harness_sync/manifest.py).
- **Per-target configuration and rendered settings.** A target's one
  hand-written input, `.harness/config.json`, adds its own allows, denies,
  hooks and local files on top of a shared base; a renderer, kept
  byte-identical in every target, writes `.claude/settings.json` from both.
  [`harness_sync/config.py`](harness_sync/config.py),
  [`payload/.harness/settings.base.json`](payload/.harness/settings.base.json),
  [`payload/.harness/render.py`](payload/.harness/render.py).
- **Scheduled sync pull requests.** A workflow opens one sync pull request
  per target from `main`'s tip on a schedule or on dispatch, closes the ones
  it supersedes, refuses an older payload, and files an issue when a leg
  fails; the README argues why a schedule replaced sync-on-merge.
  [`.github/workflows/sync.yml`](.github/workflows/sync.yml),
  [`harness_sync/pr.py`](harness_sync/pr.py), `README.md`, *The sync
  workflow*.
- **Drift gate.** Recomputes every managed file's hash on each pull request,
  so a hand edit to a synced file, or a stray file beside them, is refused
  where it is made rather than overwritten at the next sync.
  [`payload/.github/harness-drift/`](payload/.github/harness-drift/README.md).
- **Self-hosting with a rendered root.** This repository is its own target:
  the managed files at its root are rendered from `payload/` and reach
  `main` only through a sync, which keeps the source and the running copy
  apart; what `.harness/config.json` lists as `local` stays its own.
  `README.md`, *The rendered root*.
- **Target config mirrors.** A copy of each other target's config lives
  here so the suites judge the configs targets really have, and a sync leg
  turns red when a copy goes stale. [`targets/`](targets/).
- **Branch rulesets as data.** `main`'s protection for every repository is
  declared in one file with a floor no repository may fall below; a command
  compares the live rulesets with it and applies it, and a workflow checks
  them on every pull request and daily.
  [`rulesets/main.json`](rulesets/main.json),
  [`harness_sync/ruleset.py`](harness_sync/ruleset.py),
  [`.github/workflows/rulesets.yml`](.github/workflows/rulesets.yml).
- **Onboarding runbook.** The ordered steps that make a repository, public
  or private, a sync target, corrected by real onboardings.
  [`docs/onboarding-a-target.md`](docs/onboarding-a-target.md).
- **Import record.** Which file came from the original backend harness, what
  stayed there, and why for each, so the extraction is auditable.
  [`IMPORT.md`](IMPORT.md).

## Slash commands and workflows

Each long command has a runbook under `.claude/commands/` and its argument,
the reasons it is shaped as it is, under `docs/commands/`.

- **`/ship`.** Takes a change from a clean `main` to a merged pull request
  unattended: forks a worktree, branches, commits, pushes, opens the pull
  request, runs review rounds until one finds nothing open, waits on CI,
  checks that `main` is not red, merges and tears the workspace down.
  [`payload/.claude/commands/ship.md`](payload/.claude/commands/ship.md),
  [`payload/docs/commands/ship.md`](payload/docs/commands/ship.md).
- **`/branch`, `/commit`, `/pr`.** The steps `/ship` composes: a correctly
  named branch in its own worktree, the tree split into semantic commits
  whose bodies argue the change, and a pull request body in the house form
  with its class and touch set.
  [`payload/.claude/commands/`](payload/.claude/commands/).
- **`/dispatch`.** Drains a repository's backlog overnight: refreshes the
  task list, interviews the owner on blocked issues one question at a time,
  then runs headless `/ship` executors in parallel on groups whose paths do
  not overlap, watches for hung commands, and writes a morning report.
  [`payload/.claude/commands/dispatch.md`](payload/.claude/commands/dispatch.md),
  [`payload/docs/commands/dispatch.md`](payload/docs/commands/dispatch.md),
  [`dispatch_run.py`](payload/.claude/scripts/dispatch_run.py).
- **`/conduct`.** One session above the repositories: surveys the open
  issues of every repository it lists, plans the order across them, runs
  each one's `/dispatch` headless, and reaches the owner through Telegram
  for questions and approvals. Local to this repository.
  [`.claude/commands/conduct.md`](.claude/commands/conduct.md),
  [`docs/commands/conduct.md`](docs/commands/conduct.md).
- **`/team`.** Runs several read-only peers on one goal in rounds over a
  shared board on disk, until a round adds and moves nothing, so readings
  of the same evidence can disagree and be revisited instead of one agent
  confirming the parent's view.
  [`payload/docs/commands/team.md`](payload/docs/commands/team.md),
  [`team_board.py`](payload/.claude/scripts/team_board.py).
- **`/security-sweep` and `/bug-sweep`.** Loop a defensive security audit or
  a defect audit in a throwaway worktree, fanning read-only auditors out
  over slices of the tree, verifying each finding and filing one issue per
  confirmed one, until a round surfaces nothing new; a ref records the
  commit a clean sweep read so the next reads only what changed.
  [`payload/docs/commands/security-sweep.md`](payload/docs/commands/security-sweep.md),
  [`payload/docs/commands/bug-sweep.md`](payload/docs/commands/bug-sweep.md),
  [`sweep-slices.sh`](payload/.claude/scripts/sweep-slices.sh).
- **`/deps`.** Lands Dependabot's pull requests by script rather than by
  session: merges the green, asks for a rebase of the stale, reruns the red
  once, hands a persistent failure to an executor, and reports the rest.
  [`payload/docs/commands/deps.md`](payload/docs/commands/deps.md),
  [`deps_run.py`](payload/.claude/scripts/deps_run.py).
- **`/style-pass`.** Applies one code-style form across the corpus, then
  records it in the style guide and `.editorconfig` so it stays settled.
  [`payload/.claude/commands/style-pass.md`](payload/.claude/commands/style-pass.md).
- **Run viewer.** A local, loopback-only page that follows `/conduct` and
  `/dispatch` runs by their logs: each task's state, time, tokens and pull
  request, and its transcript as it is written.
  [`viewer/run_viewer.py`](viewer/run_viewer.py), `README.md`, *The run
  viewer*.
- **Conduct watchdog.** A scheduled check that messages the owner once when
  a `/conduct` run has stopped with nothing alive, at no token cost.
  [`conduct_watch.py`](.claude/scripts/conduct_watch.py).

## Read-only agent profiles and the security model

- **Agent profiles that cannot write.** The reviewer, the security and bug
  auditors, the check auditor and the `/team` peer are each limited by
  their tool list to reading; the tree they read is untrusted input, so the
  profile, not a prompt, is what stops a prompt-injected file from acting.
  [`payload/.claude/agents/`](payload/.claude/agents/).
- **Review rounds by a separate reviewer.** Every pull request is reviewed
  in rounds by one `branch-reviewer`, handed the diff and the review bar
  but never the author's conclusions, so no session reviews its own work.
  [`branch-reviewer.md`](payload/.claude/agents/branch-reviewer.md),
  [`review_brief.py`](payload/.claude/scripts/review_brief.py),
  [`payload/docs/harness/working-rules.md`](payload/docs/harness/working-rules.md),
  *Review*.
- **Layered boundaries.** A managed deny core no session can lift, a token
  without administration rights and `main`'s server-side ruleset bound what
  a session can do; the document states each layer and the residuals the
  owner accepted. [`payload/docs/harness-boundaries.md`](payload/docs/harness-boundaries.md),
  *What bounds a session now*.
- **Destructive-operation table held by a test.** One table names every
  destructive class, the layer that refuses it and the suite that proves
  it; a deny added without a row fails the build.
  [`harness-boundaries.md`](payload/docs/harness-boundaries.md),
  *Destructive classes*,
  [`test_destructive_classes.py`](payload/.claude/scripts/test_destructive_classes.py).
- **Fixed-argument helpers instead of prefix grants.** Pushes, merges,
  worktree forks, issue filing and pull request reads go through small
  scripts with no free parameter, so a permission grant buys exactly one
  operation; issue text from an injectable tree is passed on stdin, never on
  the command line. [`payload/.claude/scripts/`](payload/.claude/scripts/),
  e.g. [`gh-issue-create.sh`](payload/.claude/scripts/gh-issue-create.sh),
  [`git-worktree-fork.sh`](payload/.claude/scripts/git-worktree-fork.sh).
- **Secrets kept out of reach of branches.** The sync token lives in a
  deployment environment restricted to `main` and is not persisted after
  checkout, so a branch that edits a workflow cannot use or print it.
  `README.md`, *Why an environment*.

## Hooks and guards

- **Guard launcher.** Runs an event's guards in one Python 3.12+ interpreter
  found on any host and blocks the tool call on every way it can fail, so a
  missing interpreter never means an unguarded call.
  [`run-guard.sh`](payload/.claude/hooks/run-guard.sh),
  [`run-guard.py`](payload/.claude/hooks/run-guard.py).
- **Git argv guard.** Judges git on the argument vector the shell will
  execute, through quoting, `-C`, environment prefixes, `cd` chains and
  wrappers, to stop an agent's accidental force push or destructive
  command. [`guard-git-argv.py`](payload/.claude/hooks/guard-git-argv.py),
  [`git_argv_guard.py`](payload/.claude/hooks/git_argv_guard.py).
- **Edit-target guard.** Judges an edit by the file it resolves to rather
  than the path it spells, so a link or an unentered worktree cannot carry a
  write past a path deny.
  [`guard-edit-target.py`](payload/.claude/hooks/guard-edit-target.py).
- **Rescue hook.** Before a destructive git command runs, saves what it
  would lose as a `refs/rescue/*` ref; a companion script lists and restores
  snapshots into a fresh worktree.
  [`rescue-snapshot.py`](payload/.claude/hooks/rescue-snapshot.py),
  [`git-rescue.sh`](payload/.claude/scripts/git-rescue.sh).
- **Line-ending guard.** Refuses a `sed -i` that would silently rewrite a
  CRLF file with LF endings under Git Bash.
  [`guard-sed-crlf.py`](payload/.claude/hooks/guard-sed-crlf.py).
- **Remote-path guard.** Keeps a hook from opening a Windows UNC path on a
  proposed call's behalf, which would leak the user's NTLM response.
  [`path_grammar.py`](payload/.claude/hooks/path_grammar.py).
- **Hang notice.** Tells a dispatched executor that a command was ended as
  hung, so it is not misread as a failure.
  [`hang-notice.sh`](payload/.claude/hooks/hang-notice.sh),
  [`hang_watch.py`](payload/.claude/scripts/hang_watch.py).
- **Threat model stated.** The guards are written against honest mistakes,
  not a session set on defeating them, and the document says which
  spellings are out of scope. [`harness-boundaries.md`](payload/docs/harness-boundaries.md),
  *The guards' threat model*.

## Quality gates

The closure, commit, drift, comment and locality gates run from one
workflow, each judge taken from the base commit so head code cannot steer
it by accident; the workflow's header states what that leaves, a pull
request editing the workflow itself and a bootstrap judge on a base with no
copy. The duplication gate runs in a job of its own there;
every other gate runs where its own README says, in a target's CI or a
workflow of its own. Each has its own suite.
[`payload/.github/workflows/gates.yml`](payload/.github/workflows/gates.yml).

- **Closure gate.** Checks that what a pull request says it closes, in its
  body table, GitHub's parse and its commit messages, is what merging it
  will close. [`closure-gate/`](payload/.github/closure-gate/README.md).
- **Commit gate.** Every commit carries its pull request's `PR:` trailer and
  the house subject form, since rebase merges leave no merge commit to
  record it. [`commit-gate/`](payload/.github/commit-gate/README.md).
- **Comment gate.** Refuses comments that cite issues or history, overlong
  comment blocks, more comment than code, and code or prose lines past the
  style guide's widths. [`comment-gate/`](payload/.github/comment-gate/README.md).
- **Locality gate.** In a target with a change-locality contract, checks
  every changed path against the class and touch set the pull request
  declares; a local helper gives the same verdict before the push.
  [`gates.yml`](payload/.github/workflows/gates.yml),
  [`pr-locality.sh`](payload/.claude/scripts/pr-locality.sh).
- **Duplication gate.** A ratchet over jscpd: no slice may hold more
  duplicated lines than its recorded baseline.
  [`duplication-gate/`](payload/.github/duplication-gate/README.md).
- **Issue-form gate.** Issue forms offer exactly the kinds, areas and
  severities their owners define, each a real label.
  [`issue-form-gate/`](payload/.github/issue-form-gate/README.md).
- **Plan-size gate.** Holds agent plan files to the size the planning rule
  sets. [`plan-size-gate/`](payload/.github/plan-size-gate/README.md).
- **Output gate.** For .NET targets, no build output under source trees.
  [`output-gate/`](payload/.github/output-gate/README.md).
- **Workflow lint.** Runs `actionlint` with `shellcheck` so expression
  syntax and step references are checked before a workflow first runs.
  [`workflow-lint/`](payload/.github/workflow-lint/README.md).
- **Setup gate and site.** Generates each target's first-time setup
  documents and an MkDocs site from a manifest of tools and pins, fails a
  pull request whose documents are stale, checks that every program a
  script starts is named, and checks the documents' links weekly.
  [`setup-gate/`](payload/.github/setup-gate/README.md),
  [`setup/manifest.json`](setup/manifest.json).
- **Payload reference check.** Refuses a payload line that cites a document
  or command only one target has.
  [`test_payload_references.py`](harness_sync/tests/test_payload_references.py).

## Token and cost management

- **Token rules with their reasons.** How to brief a subagent, which model
  a subagent runs on by who would catch its error, how reviewers are
  handed a diff, and why a wait must wake once.
  [`payload/docs/harness/token-rules.md`](payload/docs/harness/token-rules.md).
- **Always-loaded budget.** A test holds the bytes every session loads from
  the shared rules to a budget.
  [`test_always_loaded.py`](harness_sync/tests/test_always_loaded.py),
  [`payload/.harness/agent-rules.md`](payload/.harness/agent-rules.md).
- **Code index hooks and skill.** A local hybrid index is refreshed on
  session start and after edits, and hooks point a session's first symbol
  search or locate-style prompt at it, so agents read `file:line` ranges
  instead of whole files.
  [`codebase-index`](payload/.claude/skills/codebase-index/SKILL.md),
  [`refresh-index.py`](payload/.claude/hooks/refresh-index.py),
  [`index-search-hint.py`](payload/.claude/hooks/index-search-hint.py).
- **Selective and sharded suites.** The harness suite runs as parallel class
  shards, or only the classes a branch reaches, with each run's timings
  recorded and reported.
  [`shard-harness-suite.py`](payload/.claude/scripts/shard-harness-suite.py),
  [`suite_select.py`](payload/.claude/scripts/suite_select.py),
  [`harness_timings.py`](payload/.claude/scripts/harness_timings.py).
- **Measurement tools.** A counter of the stops in session transcripts, a
  replay of recorded commands through the guards, and line and coverage
  counts across every target.
  [`measure/`](measure/),
  [`docs/baseline-2026-11.md`](docs/baseline-2026-11.md), `README.md`,
  *Counting lines* and *Measuring coverage*.

## Task list and board

- **One writer of the task list.** Each repository's task list lives
  outside every checkout and is written only by one helper, which refuses a
  list in any shape it would not read back.
  [`dispatch_board.py`](payload/.claude/scripts/dispatch_board.py),
  [`payload/docs/harness/task-list.md`](payload/docs/harness/task-list.md).
- **Owner decisions recorded in the issue.** The answers from `/dispatch`'s
  interview are written into the issue and acted on, unblocking or closing
  it. [`issue_decisions.py`](payload/.claude/scripts/issue_decisions.py).
- **Working rules shared by every target.** One managed document imported
  by each target's `CLAUDE.md`, with its detail for commits, pull requests,
  review, CI, issues and hand-back scripts.
  [`payload/.harness/agent-rules.md`](payload/.harness/agent-rules.md),
  [`payload/docs/harness/working-rules.md`](payload/docs/harness/working-rules.md),
  [`payload/docs/harness/pitfalls.md`](payload/docs/harness/pitfalls.md).

## CI automation

- **Cross-platform matrix.** The payload's suites run on Ubuntu, macOS and
  Windows, Windows in slices, with a leg selector that skips the costly legs
  for a pull request that reaches nothing they test.
  [`.github/workflows/ci.yml`](.github/workflows/ci.yml),
  [`harness_sync/legs.py`](harness_sync/legs.py).
- **Merge-time guard.** On the merge ref, reruns the skipped legs and the
  checks of known recurring causes that a pull request touches.
  [`.github/workflows/main-red-guard.yml`](.github/workflows/main-red-guard.yml),
  [`harness_sync/guard.py`](harness_sync/guard.py).
- **Red-`main` handling.** A failed push run on `main` is rerun once; a
  second failure files `main is red`, which stops every `/ship` landing but
  the run started to answer that issue, and a recorder counts recurring
  failed tests and files a bug when one recurs.
  [`.github/workflows/main-red-rerun.yml`](.github/workflows/main-red-rerun.yml),
  [`payload/.github/main-red/record.sh`](payload/.github/main-red/record.sh),
  [`main-red-open.sh`](payload/.claude/scripts/main-red-open.sh).
- **Pinned actions and cache hygiene.** Actions are pinned by commit SHA,
  and a workflow deletes the caches of closed pull requests and superseded
  ones on `main`.
  [`payload/.github/workflows/cache-cleanup.yml`](payload/.github/workflows/cache-cleanup.yml),
  [`docs/harness-local.md`](docs/harness-local.md), *Residuals*.
- **Self-hosted runner for private targets.** A containerised runner on
  the owner's machine and a switch that moves a private target's CI onto
  it, and back, only once GitHub lists it online.
  [`tools/ci-runner/`](tools/ci-runner/README.md).
