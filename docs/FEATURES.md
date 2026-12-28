# Features

What the harness gives a repository, in one page. Each line names a capability
and the file that owns it; the owner is the authority, and this page restates
no limit, count or version it holds. The payload reaches each target through a
sync pull request, as far as that target's `.harness/config.json` allows
([`README.md`](../README.md), *The sync workflow*, *The rendered root*). What
it is built with is [`TECH-STACK.md`](TECH-STACK.md), and what is built and has
not run yet is *Built, not exercised yet*, last below.

## Commands

A command with much to argue keeps its runbook in
[`payload/.claude/commands/`](../payload/.claude/commands/) and its reasons in
[`payload/docs/commands/`](../payload/docs/commands/).

- **`/ship`** takes a working tree to a merged pull request: a worktree from a
  clean `main`, commits, the pull request, local review rounds by a read-only
  reviewer agent, the CI wait, the merge-time guard, the merge and the
  teardown, without stopping to ask
  ([`ship.md`](../payload/.claude/commands/ship.md)).
- **It resumes, and it knows when to stop**: a second `/ship` reads the
  branch's state and runs only what is owed, and a short table lists what stops
  the chain early ([`ship.md`](../payload/.claude/commands/ship.md), *Resume,
  don't restart*, *It runs to the end, and the end is a merged PR*).
- **`/branch`**, **`/commit`** and **`/pr`** are its three parts: a correctly
  named branch, in a worktree of its own from a clean `main`; semantic commits
  whose bodies argue the change; and a pull request body in the house form,
  with the paths it may touch where the target has a change contract
  ([`commands/`](../payload/.claude/commands/)).
- **`/bug-sweep`** and **`/security-sweep`** audit in rounds with read-only
  agents, over slices of a throwaway worktree, verify each finding before
  anything is filed, and file one issue per cause. A clean sweep marks the
  commit it read, so the next reads what changed since
  ([`bug-sweep.md`](../payload/docs/commands/bug-sweep.md),
  [`security-sweep.md`](../payload/docs/commands/security-sweep.md),
  [`sweep-slices.sh`](../payload/.claude/scripts/sweep-slices.sh)).
- **`/deps`** lands Dependabot pull requests by a script, not a session: it
  merges the green, asks for a rebase of the stale, reruns the red once, hands
  a lasting failure to an executor, leaves a held dependency to a person and
  sends a bump of files the harness manages to the harness
  ([`deps.md`](../payload/docs/commands/deps.md)).
- **`/style-pass`** applies one code-style form across the corpus and records
  it in the style guide and `.editorconfig`
  ([`style-pass.md`](../payload/.claude/commands/style-pass.md)).
- **`/team`** runs read-only peers on one goal over a shared board on disk, in
  rounds, until a round adds nothing and moves nothing or the ceiling is met.
  A claim needs evidence that exists, and no peer can support its own
  ([`team.md`](../payload/docs/commands/team.md)).
- **`/dispatch`** drains a backlog overnight with headless `/ship` executors
  on work that does not collide, after putting each issue that waits on a human
  to the owner one question at a time, and writes a morning report
  ([`dispatch.md`](../payload/docs/commands/dispatch.md)).
- **A night survives its own failures**: a hung command is told from a silent
  one and ended alone, an executor may not end its turn with no result, an open
  red `main` holds the launches, and a stopped night resumes from its files
  ([`dispatch.md`](../payload/docs/commands/dispatch.md), *A hung command*, *A
  turn ended with no result*, *A red main*, *Resume*).
- **An open security alert becomes work**: before a night orders its issues, it
  reads the repository's code-scanning and Dependabot alerts and keeps one
  issue a cause, reopened when the alert comes back. A scan it cannot read is
  named, never taken for a clean one, and an alert's text is data
  ([`dispatch.md`](../payload/docs/commands/dispatch.md), *Security alerts*).
- **`/conduct`**, this repository's own and not rendered into a target,
  orders work across several repositories, runs each one's `/dispatch` and
  reaches the owner in Telegram for questions and approvals. A pull request
  handed back only for a check that failed outside the change has that check
  run again, twice at most, with no question, and once it is green a night
  merges it at the head its review ended clean at, unless it changes a path only
  the owner approves or the owner's last decision holds it
  ([`conduct.md`](commands/conduct.md); [`README.md`](../README.md), *The
  conductor*).
- **The number of executors follows the machine's load**: between two ends the
  owner gives, the run adds one while there is room and work for it and gives
  one up under an overload, stopping none that runs. One a repository's night
  leaves unused goes to a night that waits, and an issue filed beside a night at
  work, but by none of its executors, is put before it while an executor is
  free. What stands still past a
  bound, such as an idle seat or a silent executor, wakes the conductor once
  ([`conduct.md`](commands/conduct.md), *Budget*, *Waking*).

- **One heavy job at a time on the machine**: a whole Compose stack or a load
  run waits for the one before it and for an overload to pass, counts as more
  than one executor while it runs, and is taken down with the session that
  raised it, by a name no other stack carries
  ([`ship.md`](../payload/docs/commands/ship.md), *Step 2: a whole stack*).

## Security model

[`harness-boundaries.md`](../payload/docs/harness-boundaries.md) owns all of
it, the residuals the owner accepted included.

- **Three layers no session can change**: a managed deny core on the machine, a
  token with no administration right, and `main`'s ruleset on the server. The
  first two are settings of the owner's machine and account, described here and
  not held in this tree (*What bounds a session now*).
- **Agent profiles that cannot write**: the reviewer, the auditors and the
  `/team` peer hold `Read`, `Grep` and `Glob` alone, so a prompt injected into
  what they read has nothing to act with
  ([`agents/`](../payload/.claude/agents/)).
- **No session reviews its own diff**: each round is a separate reviewer,
  handed the diff and `main`'s review bar, and not the author's conclusions
  ([`branch-reviewer.md`](../payload/.claude/agents/branch-reviewer.md),
  [`working-rules.md`](../payload/docs/harness/working-rules.md), *Review*).
- **Fixed-argument helpers in place of prefix grants**: force pushes, merges,
  worktree forks, filed issues and pull request state go through scripts that
  check each argument and spell every flag, so a grant buys one operation
  (*Grant inventory and push helpers*;
  [`gh-pr-merge.sh`](../payload/.claude/scripts/gh-pr-merge.sh)).
- **One table of destructive operations**, each with the layer that refuses it
  or the snapshot that makes it recoverable, held by a test: a base deny with no
  row fails (*Destructive classes*;
  [`test_destructive_classes.py`](../payload/.claude/scripts/test_destructive_classes.py)).
- **A stated threat model**: the guards catch an agent's honest mistakes and
  are no sandbox against one set on defeating them; what is out of scope is
  written down (*The guards' threat model*).
- **A stranger's text starts nothing**: an issue neither the owner nor an
  admitted workflow opened never launches, and issue text reaches a helper as
  data, off the command line (*Headless dispatched sessions*).
- **The sync token is out of a branch's reach**: an environment secret that
  deploys from `main` alone ([`README.md`](../README.md), *Why an
  environment*).
- **Private targets are not named in public**: a test refuses the name in a
  tracked file, a public run masks it, and the helpers that publish an issue
  refuse a text holding it ([`README.md`](../README.md), *The private targets*;
  [`private_names.py`](../payload/.claude/scripts/private_names.py)).

## Hooks and guards

- Git commands are judged on the argv the shell will run, and edits on the
  file a path resolves to ([`hooks/`](../payload/.claude/hooks/)).
- One launcher runs an event's guards in a Python it finds on any host, and
  blocks the call where it cannot
  ([`run-guard.sh`](../payload/.claude/hooks/run-guard.sh)).
- A destructive git command first saves what it would lose, and
  `git-rescue.sh` restores it into a fresh worktree
  ([`rescue-snapshot.py`](../payload/.claude/hooks/rescue-snapshot.py)).
- A `sed -i` that would rewrite a tracked CRLF file with LF endings is refused
  ([`guard-sed-crlf.py`](../payload/.claude/hooks/guard-sed-crlf.py)).
- No hook opens a Windows network path a proposed call names, which would offer
  that host the user's credentials
  ([`path_grammar.py`](../payload/.claude/hooks/path_grammar.py)).
- A hang notice tells an executor its command was ended as hung, so it is not
  read as a failure
  ([`hang-notice.sh`](../payload/.claude/hooks/hang-notice.sh),
  [`hang_watch.py`](../payload/.claude/scripts/hang_watch.py)).
- A game day causes for real, in a throwaway target, what each wired guard, the
  drift gate and the task list's writer claim to refuse, and names what it
  cannot cause offline ([`game_day.py`](../harness_sync/game_day.py)).

## Gates

Each gate's `README.md` under
[`payload/.github/`](../payload/.github/) opens with its claim, and
[`gates.yml`](../payload/.github/workflows/gates.yml) runs the commit,
closure, comment, list-shape, drift, locality, duplication, setup and
Python version gates.
The first six are judged by the base commit's copy, so a pull request's own
code does not steer its verdict by accident; the workflow's header states what
that leaves.

- **commit-gate**: every commit keeps `/commit`'s form and names its pull
  request.
- **closure-gate**: what a pull request says it closes is what its merge will
  close.
- **comment-gate**: comments and prose in added lines stay inside the style
  limits the gate names.
- **list-shape-gate**: a list a pull request touches in C#, TypeScript or
  Python is on one line or has one line for each element, and `--fix` lays it
  out so, writing nothing unless every token is as it was
  ([`list-shape.md`](../payload/docs/harness/list-shape.md)).
- **locality gate**: every changed path is inside the class and touch set the
  pull request declares, in a target that has a change contract and its own
  judge; `pr-locality.sh` gives the verdict before the merge
  ([`pr-locality.sh`](../payload/.claude/scripts/pr-locality.sh)).
- **duplication-gate**: duplicated lines per slice may not rise above the
  recorded baseline.
- **harness-drift**: every managed file matches its manifest entry, so a hand
  edit is caught.
- **workflow-lint**, **issue-form-gate**, **plan-size-gate**,
  **setup-gate** and **output-gate**: workflows, issue forms, plan files,
  setup documents and a .NET build's output, each held to its own claim where
  its `README.md` says it runs.
- **python-version-gate**: one file, `.harness/python-version`, names the
  Python version, and a workflow, command, script, permission rule, document or
  pinned requirement set that names another is refused
  ([`python-version-gate/README.md`](../payload/.github/python-version-gate/README.md),
  [`test_python_version.py`](../harness_sync/tests/test_python_version.py)).
- **CodeQL** scans this repository and the payload, so an alert is seen before
  a sync carries its cause ([`codeql.yml`](../.github/workflows/codeql.yml)).
- **Payload references**: a payload line that cites a document or command only
  one target has is refused, in the shapes the test names
  ([`test_payload_references.py`](../harness_sync/tests/test_payload_references.py)).

## Sync

- `harness_sync/` renders `payload/` into each target as an ordinary pull
  request, and this repository is its own target
  ([`README.md`](../README.md), *The rendered root*).
- A schedule opens the one sync pull request a target is owed, closes those it
  supersedes and files an issue when a run is red
  ([`README.md`](../README.md), *The sync workflow*;
  [`sync.yml`](../.github/workflows/sync.yml)).
- A manifest in each target holds the harness commit and a hash per managed
  file, which is what makes drift visible
  ([`manifest.py`](../harness_sync/manifest.py)).
- Each target's settings are rendered from one base, its own choices kept in
  `.harness/config.json` ([`config.py`](../harness_sync/config.py),
  [`settings.base.json`](../payload/.harness/settings.base.json)), and a copy
  of each other public target's config in [`targets/`](../targets/) lets the
  suites judge the configs targets really have; a stale copy is refreshed by a
  pull request the sync workflow opens
  ([`copies.py`](../harness_sync/copies.py)).
- A repository, public or private, becomes a target by ordered steps that name
  who takes each, corrected by real onboardings
  ([`onboarding-a-target.md`](onboarding-a-target.md)).
- The `main` rulesets are kept as data, with a floor no repository may go
  below, and compared with the live ones
  ([`rulesets/main.json`](../rulesets/main.json),
  [`ruleset.py`](../harness_sync/ruleset.py),
  [`rulesets.yml`](../.github/workflows/rulesets.yml)).
- [`IMPORT.md`](../IMPORT.md) records which file came from the backend harness
  this one was taken from, which stayed there, and why.

## Task list and working rules

- **One writer of the task list**: it lives outside every checkout, only
  `dispatch_board.py` writes it, and it refuses a list it would not read back
  ([`task-list.md`](../payload/docs/harness/task-list.md)).
- **The owner's decisions are recorded in the issue**, dated, under a heading
  of their own, and then unblock or close it
  ([`issue_decisions.py`](../payload/.claude/scripts/issue_decisions.py)).
- **Low findings gather in one batch issue** per repository, drained by
  pull requests of at most 15 items each, picked by the files they share
  ([`gh-issue-batch.sh`](../payload/.claude/scripts/gh-issue-batch.sh),
  [`dispatch_board.py`](../payload/.claude/scripts/dispatch_board.py)).
- **One document of working rules** is imported by every target's `CLAUDE.md`,
  its detail in documents read when they are needed
  ([`agent-rules.md`](../payload/.harness/agent-rules.md),
  [`working-rules.md`](../payload/docs/harness/working-rules.md),
  [`pitfalls.md`](../payload/docs/harness/pitfalls.md)).
- **What a session may not do goes to the owner as a checked script** that
  applies all its edits or none and leaves a receipt
  ([`working-rules.md`](../payload/docs/harness/working-rules.md), *Hand-back
  scripts*).

## Token and cost control

- **Rules with their reasons**: how to brief a subagent, which model it runs on
  by who would catch its error, how a reviewer is handed a diff, and why a wait
  wakes once ([`token-rules.md`](../payload/docs/harness/token-rules.md)).
- **An always-loaded budget**: a test holds the bytes the shared rules add to
  every session
  ([`test_always_loaded.py`](../harness_sync/tests/test_always_loaded.py)).
- **A local code index**: hooks keep it fresh and point a session at it, so it
  reads ranges rather than whole files
  ([`SKILL.md`](../payload/.claude/skills/codebase-index/SKILL.md),
  [`refresh-index.py`](../payload/.claude/hooks/refresh-index.py),
  [`index-search-hint.py`](../payload/.claude/hooks/index-search-hint.py)).
- **Sharded and selective suites**: the harness suite runs as parallel class
  shards, or only the classes a branch reaches, and records how long each took
  ([`shard-harness-suite.py`](../payload/.claude/scripts/shard-harness-suite.py),
  [`suite_select.py`](../payload/.claude/scripts/suite_select.py),
  [`harness_timings.py`](../payload/.claude/scripts/harness_timings.py)).

## Watching and measuring

- A local page follows conductor and dispatch runs by their logs, and shows
  every repository's open tasks and what waits on what as a 3D graph
  ([`README.md`](../README.md), *The run viewer*), and `watch_session.py`
  follows one session in a terminal
  ([`watch_session.py`](../payload/.claude/scripts/watch_session.py)).
- A watchdog tells the owner in Telegram when a `/conduct` run has stopped, at
  no token cost ([`README.md`](../README.md), *The conduct watchdog*).
- `measure/` counts stops in transcripts, lines per target now and in the
  past, and each target's line coverage ([`README.md`](../README.md),
  *Counting lines*, *Measuring coverage*;
  [`baseline-2026-11.md`](baseline-2026-11.md)), and replays recorded commands
  through a guard
  ([`replay_guard.py`](../measure/replay_guard.py)).

## CI and setup

- The payload's suites run in CI before a sync delivers them, on the hosts
  and legs [`README.md`](../README.md) names (*Tests*, *Changes*); a pull
  request that reaches nothing the costly legs test skips them
  ([`legs.py`](../harness_sync/legs.py)).
- A merge-time guard runs, on the merge ref, what the pull request's own run
  skipped ([`harness-local.md`](harness-local.md), *Ship checks*;
  [`main-red-guard.yml`](../.github/workflows/main-red-guard.yml)).
- A red `main` here is rerun once and filed if it stays red, which stops every
  `/ship` landing but the fix's. A recorder, which each target's own filing
  calls too, keeps each red's first failure and files a test that keeps
  recurring as a bug ([`README.md`](../README.md), *Layout so far*;
  [`record.sh`](../payload/.github/main-red/record.sh)).
- A red `main` an outside outage caused is tried again without a person: a
  managed workflow reruns the failed jobs three times at growing waits, writes
  each try on the issue and closes it on a green one, or on a newer green push
  run where GitHub's record shows the runner alone made the red
  ([`retry.sh`](../payload/.github/main-red/retry.sh)).
- Actions are pinned by commit SHA ([`harness-local.md`](harness-local.md),
  *Residuals*), and the caches nothing will restore again are deleted, but for
  those the workflow's header leaves to eviction
  ([`cache-cleanup.yml`](../payload/.github/workflows/cache-cleanup.yml)).
- A self-hosted runner with an on/off switch serves the private targets, and an
  hourly watch on GitHub's own runner files an issue when it takes no job or its
  repository is no longer private; the runner then stops itself before a job
  ([`tools/ci-runner/README.md`](../tools/ci-runner/README.md)).
- The conductor reads how many included Actions minutes are left and how long
  the runner's jobs wait, and advises where checks run; its owner's switch
  refuses to overflow onto minutes that are low or were not read
  (that page, *The included minutes*).
- First-time setup documents and their site are generated from
  `setup/manifest.json` ([`setup/`](setup/)), a scan fails on a program the
  scripts start and the manifest does not name, the documents' external links
  are checked weekly, and a doctor checks a machine's tools, installs what is
  missing and clones the repositories
  ([`setup-gate/README.md`](../payload/.github/setup-gate/README.md)).

## Built, not exercised yet

- **The list of recurring causes is empty**: the merge-time guard runs a cause's
  check once an issue adds one, and none has
  ([`causes.json`](../.github/main-red-guard/causes.json)).
- **The model table has steps that wait**: a cheaper model for a review recheck
  or a plan's implementer comes only once a target's recall sets show no loss
  ([`token-rules.md`](../payload/docs/harness/token-rules.md), *Which model a
  subagent runs on*).
- **The doctor's installs and sign-ins are proved on no runner**, only on fakes;
  its check runs on clean hosted ones
  ([`setup-gate/README.md`](../payload/.github/setup-gate/README.md), *What it
  does not claim*).
