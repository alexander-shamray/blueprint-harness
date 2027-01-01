# Tech stack

What this repository is built with and why each part is worth a look, each line
with the file that shows it. Versions stay with the files that pin them. What
the harness does for a repository is [`FEATURES.md`](FEATURES.md);
[`README.md`](../README.md) owns the layout, the tests and the sync workflow.

There is no deployed service, database server or message broker: the product is
a set of scripts, hooks, prompts and workflows that other repositories run.

## Languages

- **Python, standard library only.** The sync tool, the guard hooks, the gates
  and the engines behind `/dispatch`, `/deps`, `/team` and `/conduct` import
  nothing installed, so a hook starts on any machine with a Python new enough
  and a target installs no package to run them. The outside programs some of
  them start are listed below ([`harness_sync/`](../harness_sync/),
  [`hooks/`](../payload/.claude/hooks/),
  [`scripts/`](../payload/.claude/scripts/)).
- **Bash.** Fixed-argument helpers over `git` and `gh`, the hook launchers and
  the red-`main` recorder, written for Git Bash, Linux and the old Bash macOS
  ships ([`sweep-slices.sh`](../payload/.claude/scripts/sweep-slices.sh),
  [`run-guard.sh`](../payload/.claude/hooks/run-guard.sh)).
- **PowerShell.** The Windows ends: the code-index wrapper, the setup doctor's
  starter and the watchdog's scheduled task
  ([`cbx.ps1`](../payload/.claude/skills/codebase-index/scripts/cbx.ps1),
  [`doctor.ps1`](../payload/.github/setup-gate/doctor.ps1),
  [`conduct-watch-install.ps1`](../.claude/scripts/conduct-watch-install.ps1)).
- **HTML, CSS and JavaScript** with no framework and no build step: the run
  viewer's one page, an ES module and a sheet for each thing it shows, its 3D
  task graph a perspective projection onto a canvas
  ([`page.html`](../viewer/page.html), [`graph.js`](../viewer/page/graph.js)).
- **Markdown as a program.** Commands, agent profiles and skills are Markdown
  an agent executes, so their tables, headings and grants are parsed and held
  by tests
  ([`test_command_runbooks.py`](../payload/.claude/scripts/test_command_runbooks.py),
  [`test_command_grants.py`](../payload/.claude/scripts/test_command_grants.py)).
- **YAML and JSON as data**: workflows, issue forms, rulesets, manifests and
  configs, and a settings base that names Claude Code's published JSON schema
  ([`finding.yml`](../payload/.github/ISSUE_TEMPLATE/finding.yml),
  [`settings.base.json`](../payload/.harness/settings.base.json)).

## Frameworks, libraries and tools

- **Claude Code**: hooks, slash commands, subagent profiles with restricted
  tool lists, skills, allow, ask and deny rules, and headless `claude -p`
  sessions ([`settings.base.json`](../payload/.harness/settings.base.json),
  [`dispatch_run.py`](../payload/.claude/scripts/dispatch_run.py)).
- **Git as more than storage**: a worktree per change, refs of the harness's own
  for rescue snapshots and sweep marks, trailers as metadata, and landing by
  rebase alone
  ([`git-worktree-fork.sh`](../payload/.claude/scripts/git-worktree-fork.sh),
  [`rescue-snapshot.py`](../payload/.claude/hooks/rescue-snapshot.py),
  [`sweep-mark.sh`](../payload/.claude/scripts/sweep-mark.sh),
  [`git-trailer-pr.sh`](../payload/.claude/scripts/git-trailer-pr.sh)).
- **GitHub CLI and `jq`**: what the commands' helpers read from and write to
  GitHub goes through `gh`, with `jq` filters over its JSON
  ([`pr-state.sh`](../payload/.claude/scripts/pr-state.sh)).
- **codebase-index**: a local hybrid code index, queried by a CLI and kept fresh
  by a hook
  ([`SKILL.md`](../payload/.claude/skills/codebase-index/SKILL.md)).
- **jscpd** measures duplication for the ratchet, pinned with everything it
  pulls in by a lock file
  ([`package-lock.json`](../payload/.github/duplication-gate/package-lock.json)).
- **actionlint and shellcheck** check the workflows and the shell in them, and a
  broken fixture proves the linter still fails
  ([`workflow-lint/`](../payload/.github/workflow-lint/README.md)).
- **MkDocs with the Material theme** builds the setup site from hash-locked
  packages ([`setup-gate/README.md`](../payload/.github/setup-gate/README.md),
  *The site*).
- **Coverage runners of other stacks**: `dotnet test` under `dotnet-coverage`,
  Angular's `ng test`, and coverage.py, read through one Cobertura parser
  ([`coverage.py`](../measure/coverage.py)).

## Protocols and formats

- **Claude Code's hook protocol**: JSON on standard input, a decision by exit
  status or JSON on standard output
  ([`guard-edit-target.py`](../payload/.claude/hooks/guard-edit-target.py)).
- **Claude Code's transcripts**, JSON Lines, read to count stops, replay
  commands through a guard, notice a hang and feed the run viewer
  ([`transcript-shapes.md`](../measure/transcript-shapes.md)).
- **GitHub's REST and GraphQL APIs**: rulesets, runners, variables and Actions
  caches over REST, a pull request's closing references over GraphQL
  ([`ruleset.py`](../harness_sync/ruleset.py),
  [`ci-runner.py`](../tools/ci-runner/ci-runner.py),
  [`cache-cleanup.yml`](../payload/.github/workflows/cache-cleanup.yml),
  [`gates.yml`](../payload/.github/workflows/gates.yml)).
- **Model Context Protocol**: a target may serve the code index to its sessions
  as an MCP server, and a hook refuses a call from another checkout than the
  one that server reads. This repository tracks no server configuration of its
  own ([`index-mcp-root.py`](../payload/.claude/hooks/index-mcp-root.py)).
- **Telegram**: `/conduct` talks to the owner through Claude Code's Telegram
  channel, and the watchdog calls the Bot API itself, since it speaks when no
  session is left ([`conduct.md`](commands/conduct.md), *Telegram*;
  [`conduct_watch.py`](../.claude/scripts/conduct_watch.py)).
- **HTTP on the loopback address** for the run viewer, with a key kept in a
  `SameSite=Strict` cookie, a Content Security Policy and a check of the host
  name asked for; its one write, the owner's answer, also takes the page's own
  origin and a token ([`run_viewer.py`](../viewer/run_viewer.py)).

## Data and messaging

- **State is files, written by helpers and not by hand.** The task list, a
  night's run, a conductor's and a `/team` board are Markdown and JSON, so a
  stopped session resumes from them and a person can read them
  ([`dispatch.md`](../payload/docs/commands/dispatch.md), *One writer of the
  task list*; [`team.md`](../payload/docs/commands/team.md), *Shared state is
  files*).
- **Files replaced whole and locked by the system**: a write lands by a rename,
  and a run's lock is the platform's own file lock, on Windows and POSIX alike
  ([`dispatch_board.py`](../payload/.claude/scripts/dispatch_board.py),
  [`dispatch_run.py`](../payload/.claude/scripts/dispatch_run.py)).
- **Content hashes**: drift is measured by a SHA-256 per managed file, and the
  manifest that holds them is itself compared with the payload at the commit it
  names ([`manifest.py`](../harness_sync/manifest.py);
  [`harness-drift/`](../payload/.github/harness-drift/README.md), *Trust
  model*).
- **SQLite**, the code index's own store, which the refresh hook copies into a
  new worktree and compacts
  ([`refresh-index.py`](../payload/.claude/hooks/refresh-index.py)).
- **A process's exit is the message.** A session waits on one background task
  and wakes when it ends, so waiting costs no tokens
  ([`token-rules.md`](../payload/docs/harness/token-rules.md), *Waits*).

## Infrastructure

- **GitHub Actions** on hosted Linux, Windows and macOS runners, with a reusable
  workflow called at merge time, scheduled and dispatched runs, and the sync's
  write token held by an environment that deploys from `main` alone
  ([`.github/workflows/`](../.github/workflows/); [`README.md`](../README.md),
  *Why an environment*).
- **Docker and Compose** run a self-hosted runner for each private target that
  asks for one. The images are pinned by digest, and a switch moves a
  repository's jobs onto the runner only once GitHub lists it online
  ([`tools/ci-runner/`](../tools/ci-runner/README.md)).
- **GitHub Pages** serves the setup site of a public repository
  ([`setup-site.yml`](../payload/.github/workflows/setup-site.yml)).
- **Rulesets as code**: `main`'s protection is a data file, applied by a command
  and compared with the live rules by a workflow
  ([`main.json`](../rulesets/main.json),
  [`ruleset.py`](../harness_sync/ruleset.py)).
- **Windows Task Scheduler** starts the watchdog and the nightly `/deps`; the
  second task is the owner's and no file here registers it
  ([`deps.md`](../payload/docs/commands/deps.md), *Power and the schedule*).
- **The operating system's process accounting** tells a hung command from a busy
  one: a job object on Windows, the process tree elsewhere
  ([`hang_watch.py`](../payload/.claude/scripts/hang_watch.py)).

## Observability

There is no metrics or tracing stack; the evidence is what the runs write.

- **Logs followed live**: the run viewer in a browser and `watch_session.py` in
  a terminal ([`README.md`](../README.md), *The run viewer*;
  [`watch_session.py`](../payload/.claude/scripts/watch_session.py)).
- **A written record of every run**: an executor's result file, a night's
  report and the conductor's journal
  ([`dispatch.md`](../payload/docs/commands/dispatch.md), *What an executor
  returns*; [`conduct.md`](commands/conduct.md), *Resume*).
- **Alerts that are issues**: a red `main`, a red sync, a ruleset that differs
  and a dead link each file one, and a recorder counts what recurs
  ([`README.md`](../README.md), *Layout so far*, *The sync workflow*).
- **Measurements kept with their limits**: stops per session, lines, coverage
  and how long each suite class takes
  ([`baseline-2026-11.md`](baseline-2026-11.md),
  [`harness_timings.py`](../payload/.claude/scripts/harness_timings.py)).

## Testing

Which suites there are and how each runs is [`README.md`](../README.md)'s,
*Tests*; these are the techniques.

- **`unittest` throughout**, for the sync tool, the measurements, the viewer,
  the runner's switch, the setup documents and the payload's hooks, helpers and
  gates ([`harness_sync/tests/`](../harness_sync/tests/)).
- **Tests in the shipped shape**: the payload's suites run in a tree the payload
  was applied to, so what is tested is what a target receives
  ([`ci.yml`](../.github/workflows/ci.yml), `payload-suites`).
- **A game day** fires real guards through the rendered settings and breaks a
  managed file, so a guard that stopped refusing is a finding
  ([`game_day.py`](../harness_sync/game_day.py)).
- **Parity and contract tests** hold copies and documents to their originals:
  the drift gate to the sync tool, the vendored renderer to its source, the
  destructive-operations table to the layers it names
  ([`test_drift_gate_parity.py`](../harness_sync/tests/test_drift_gate_parity.py),
  [`test_vendored_render.py`](../harness_sync/tests/test_vendored_render.py),
  [`test_destructive_classes.py`](../payload/.claude/scripts/test_destructive_classes.py)).
- **Workflows under test**: suites read the workflows' steps, and some run a
  step's own shell against stubs
  ([`test_gate_workflows.py`](../harness_sync/tests/test_gate_workflows.py),
  [`test_sync_issue_job.py`](../harness_sync/tests/test_sync_issue_job.py)).
- **Replay of recorded commands** through a guard shows what a rule would have
  refused in real sessions
  ([`replay_guard.py`](../measure/replay_guard.py)).
- **Sharded and selective runs**, with the splitter itself tested for losing a
  class
  ([`test_harness_shards.py`](../payload/.claude/scripts/test_harness_shards.py)).

## CI and gates

What each gate claims is [`FEATURES.md`](FEATURES.md)'s, *Gates*.

- **Judged from the base commit**: the commit, closure, comment, drift, locality
  and duplication gates are taken from the base, so a pull request's own code
  does not judge it there, and the workflow's header says what that leaves
  open. The setup and Python version gates run the head's copy
  ([`gates.yml`](../payload/.github/workflows/gates.yml)).
- **One Python version, held by a gate**: `.harness/python-version` names it, so
  moving it lists every place the gate reads that is still on the old one. The
  move to 3.14 passed both versions until each target's own files had followed
  ([`python_version_gate.py`](../payload/.github/python-version-gate/python_version_gate.py)).
- **One job, many verdicts**: the cheap gates share a job and each posts a
  commit status of its own, since a job is billed by the whole minute (same
  file).
- **Legs chosen by reach**: a pull request skips the costly Windows and macOS
  tests it cannot affect, and a guard runs the skipped ones once at merge time
  ([`legs.py`](../harness_sync/legs.py),
  [`guard.py`](../harness_sync/guard.py)).
- **Static analysis by CodeQL**, over the payload as well as this repository
  ([`codeql.yml`](../.github/workflows/codeql.yml)).
- **Supply chain**: actions pinned by commit SHA, the npm and Python packages
  the gates install locked by hash, the runner's base images by digest, and the
  gates' jobs holding only the permissions they name
  ([`harness-local.md`](harness-local.md), *Residuals*;
  [`tools/ci-runner/`](../tools/ci-runner/README.md);
  [`gates.yml`](../payload/.github/workflows/gates.yml)).

## Architecture and practices

- **One source, rendered copies, drift refused**: the harness is changed in
  `payload/` and nowhere else, this repository's own copy included
  ([`README.md`](../README.md), *The rendered root*).
- **Security outside the prompt**: what untrusted text can reach is bounded by
  tool lists, fixed grants and layers outside the session
  ([`harness-boundaries.md`](../payload/docs/harness-boundaries.md), *What
  bounds a session now*).
- **Fail closed**: a guard that cannot start blocks the call, a sweep without
  its mark reads everything, and an unread pull request is never green
  ([`run-guard.sh`](../payload/.claude/hooks/run-guard.sh),
  [`sweep-mark.sh`](../payload/.claude/scripts/sweep-mark.sh),
  [`deps.md`](../payload/docs/commands/deps.md), *A script, not a session*).
- **Recoverable rather than forbidden**: a destructive git command is allowed
  once what it would lose is saved
  ([`harness-boundaries.md`](../payload/docs/harness-boundaries.md), *The rescue
  hook*).
- **One owner per fact**: every rule and value has one file, and the rest cite
  it; a long command's runbook is apart from its argument
  ([`working-rules.md`](../payload/docs/harness/working-rules.md), *Review*;
  [`payload/docs/commands/`](../payload/docs/commands/)).
- **Decisions kept with what was rejected**
  ([`README.md`](../README.md), *Why a schedule, not every merge*;
  [`IMPORT.md`](../IMPORT.md)).
- **Judgement in the session, mechanics in scripts**: what is a table lookup is
  a helper with a suite, and the model is spent on the rest
  ([`dispatch.md`](../payload/docs/commands/dispatch.md), *Sessions, not
  subagents*; [`deps.md`](../payload/docs/commands/deps.md), *A script, not a
  session*).

## Agent orchestration

- **Headless sessions, not subagents, as executors**: an executor waits on CI
  and spawns its own reviewer, which a subagent cannot
  ([`dispatch.md`](../payload/docs/commands/dispatch.md), *Sessions, not
  subagents*).
- **Parallel work by declared paths**: two groups run together only where
  neither may touch what the other claims
  ([`dispatch.md`](../payload/docs/commands/dispatch.md), *Ready and free*).
- **Independent readings to convergence**: `/team`'s peers are never given the
  owner's conclusions, and the run ends on the round that changes nothing or at
  its ceiling ([`team.md`](../payload/docs/commands/team.md), *Peers, not
  subagents*, *Rounds and convergence*).
- **Three levels**: a conductor over the repositories, a dispatcher in each, an
  executor per group, each with state a later session can take up
  ([`conduct.md`](commands/conduct.md), *Shape*, *Resume*).

## Skills this work shows

Each is evidenced by the sections above and by [`FEATURES.md`](FEATURES.md).

- **AI-agent orchestration**: unattended runs from an issue to a merge, parallel
  executors, peer rounds and a conductor across repositories.
- **Security engineering**: least-privilege agent profiles, fixed-argument
  helpers, layered denies, recoverable destructive operations and a stated
  threat model.
- **Platform and developer-experience engineering**: one harness rendered into
  many repositories, with drift control, onboarding steps and generated setup
  documents.
- **CI design**: gates judged from the base commit, sharded suites on three
  systems, selective legs, a merge-time guard and the triage of a red `main`.
- **Test engineering**: game days, contract tests, and tests whose subject is
  what a gate looks at.
- **Cost engineering**: a budget for what every session loads, a model chosen by
  who catches its error, and reads through an index.
- **Cross-platform tooling** in Python and shell, its suites run on Windows,
  macOS and Linux; the watchdog and the sleep helper are Windows' alone.
