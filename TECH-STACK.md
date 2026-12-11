# Technical profile of blueprint-harness

The languages, tools, protocols and engineering practices this repository is
built with, each pointing at where it shows. What the harness does for the
repositories that use it is [`FEATURES.md`](FEATURES.md); `README.md` owns
the layout, the tests and the sync workflow.

## Languages

- **Python 3.12, standard library only.** The sync tool, the guard hooks,
  the `/dispatch`, `/team` and `/conduct` engines, the gates and the
  measurement tools import nothing outside the standard library, so a
  target needs no package install to run them.
  [`harness_sync/`](harness_sync/), [`payload/.claude/hooks/`](payload/.claude/hooks/),
  [`payload/.claude/scripts/`](payload/.claude/scripts/).
- **Bash.** Fixed-argument helpers that wrap `git` and `gh`, the hook
  launchers, and the red-`main` recorder, written to run alike under Git
  Bash, macOS and Linux.
  [`payload/.claude/scripts/`](payload/.claude/scripts/),
  [`run-guard.sh`](payload/.claude/hooks/run-guard.sh),
  [`record.sh`](payload/.github/main-red/record.sh).
- **PowerShell.** The Windows wrapper of the code-index CLI and the
  installer of the conduct watchdog's scheduled task.
  [`cbx.ps1`](payload/.claude/skills/codebase-index/scripts/cbx.ps1),
  [`conduct-watch-install.ps1`](.claude/scripts/conduct-watch-install.ps1).
- **HTML and JavaScript.** The run viewer's single page, served by the
  standard library's HTTP server on loopback.
  [`viewer/page.html`](viewer/page.html),
  [`viewer/run_viewer.py`](viewer/run_viewer.py).
- **YAML, JSON and Markdown as data.** Workflows and issue forms, the
  settings base, configs, manifests and rulesets, and runbooks whose
  tables and headings are parsed and held by tests.

## Frameworks, libraries and tools

- **Claude Code.** Hooks on `PreToolUse`, `PostToolUse`,
  `PostToolUseFailure`, `SessionStart` and `UserPromptSubmit`; slash
  commands; subagent profiles with restricted tool lists; skills; permission
  allow, ask and deny rules; headless `claude -p` sessions with JSON output.
  [`payload/.harness/settings.base.json`](payload/.harness/settings.base.json),
  [`payload/.claude/`](payload/.claude/),
  [`dispatch_run.py`](payload/.claude/scripts/dispatch_run.py).
- **Git.** Worktrees for isolated branches, custom ref namespaces for
  rescue snapshots and sweep marks, trailers as metadata, rebase-only
  landing. [`git-worktree-fork.sh`](payload/.claude/scripts/git-worktree-fork.sh),
  [`rescue-snapshot.py`](payload/.claude/hooks/rescue-snapshot.py),
  [`sweep-mark.sh`](payload/.claude/scripts/sweep-mark.sh).
- **GitHub CLI and `jq`.** Every GitHub read and write the agents make goes
  through `gh` in a fixed helper, with `jq` filters over its JSON.
  [`payload/.claude/scripts/`](payload/.claude/scripts/).
- **jscpd.** Duplication measurement behind the duplication ratchet, pinned
  by a lockfile. [`duplication-gate/`](payload/.github/duplication-gate/README.md).
- **actionlint and shellcheck.** Static checks of workflows and their
  `run:` blocks. [`workflow-lint/`](payload/.github/workflow-lint/README.md).
- **MkDocs Material.** The generated setup site, built strict, with
  hash-locked requirements.
  [`setup-gate/`](payload/.github/setup-gate/README.md),
  [`mkdocs.yml`](mkdocs.yml).
- **Docker and Compose.** The self-hosted CI runner image, pinned by
  digest. [`tools/ci-runner/`](tools/ci-runner/README.md).
- **The code index.** A local hybrid code index queried through a CLI and
  an MCP server, refreshed by hooks.
  [`codebase-index`](payload/.claude/skills/codebase-index/SKILL.md).
- **Cross-stack test runners driven by the measurement tools.** `dotnet
  test` under `dotnet-coverage`, Angular's `ng test`, and coverage.py.
  [`measure/coverage.py`](measure/coverage.py).

## Protocols and formats

- **Claude Code hook protocol.** JSON on stdin, decisions by exit status
  and stdout, wired through a settings file validated against its published
  JSON schema. [`payload/.claude/hooks/`](payload/.claude/hooks/),
  [`settings.base.json`](payload/.harness/settings.base.json).
- **Claude Code transcripts (JSONL).** Read to count stops, replay commands
  through the guards, follow executors live and feed the run viewer.
  [`measure/transcript-shapes.md`](measure/transcript-shapes.md),
  [`watch_session.py`](payload/.claude/scripts/watch_session.py).
- **Model Context Protocol.** The code index served to sessions as an MCP
  server, with a hook that checks each call's root.
  [`index-mcp-root.py`](payload/.claude/hooks/index-mcp-root.py).
- **GitHub REST and GraphQL APIs.** Pull requests, checks, issues,
  rulesets, deployment environments, Actions caches and runners; GraphQL
  for a pull request's closing references.
  [`gates.yml`](payload/.github/workflows/gates.yml),
  [`harness_sync/ruleset.py`](harness_sync/ruleset.py),
  [`tools/ci-runner/ci-runner.py`](tools/ci-runner/ci-runner.py).
- **Telegram Bot API.** The conduct watchdog's notices to the owner.
  [`conduct_watch.py`](.claude/scripts/conduct_watch.py).
- **SHA-256 manifests.** Content hashes per managed file, the basis of
  drift detection. [`harness_sync/manifest.py`](harness_sync/manifest.py).

## CI/CD

- **GitHub Actions.** Required checks on a cross-platform matrix (Ubuntu,
  macOS, Windows in slices), reusable workflow calls at merge time,
  scheduled and dispatched syncs, environment-scoped secrets, actions
  pinned by commit SHA.
  [`.github/workflows/`](.github/workflows/),
  [`payload/.github/workflows/`](payload/.github/workflows/).
- **Rulesets as code.** Branch protection declared in data and compared
  with the live rulesets on every pull request and daily.
  [`rulesets/main.json`](rulesets/main.json),
  [`rulesets.yml`](.github/workflows/rulesets.yml).
- **Self-hosted runner.** A containerised runner for private repositories
  with a switch that moves their CI on and off it.
  [`tools/ci-runner/`](tools/ci-runner/README.md).
- **Automated failure triage.** Rerun-once on `main`, issue filing for a
  red `main`, a red sync or a drifted ruleset, and counting of recurring
  causes. [`main-red-rerun.yml`](.github/workflows/main-red-rerun.yml),
  [`record.sh`](payload/.github/main-red/record.sh).

## Testing

- **`unittest` throughout.** The sync tool, the measurement tools, the
  viewer, the runner switch, the setup generator, each gate and each helper
  and hook have suites. `README.md`, *Tests*;
  [`harness_sync/tests/`](harness_sync/tests/),
  [`payload/.claude/scripts/`](payload/.claude/scripts/).
- **Tests in the shipped shape.** CI applies the payload to a worktree of
  the commit, with a real target's config, and runs the suites there, so
  what is tested is what a target receives.
  [`ci.yml`](.github/workflows/ci.yml), `payload-suites`.
- **Game day.** Applies the payload to a scratch target and causes, for
  real, each condition a guard or gate claims to catch, reporting any that
  slips through or any wired guard with no scenario.
  [`harness_sync/game_day.py`](harness_sync/game_day.py).
- **Parity and contract tests.** Suites hold the drift gate to the sync
  tool, the vendored renderer to the original, the workflows to their
  stated behaviour, and the destructive-operation table to the layers it
  names. [`test_drift_gate_parity.py`](harness_sync/tests/test_drift_gate_parity.py),
  [`test_vendored_render.py`](harness_sync/tests/test_vendored_render.py),
  [`test_gate_workflows.py`](harness_sync/tests/test_gate_workflows.py),
  [`test_destructive_classes.py`](payload/.claude/scripts/test_destructive_classes.py).
- **Sharded and selective runs.** Parallel class shards, change-based
  selection, and recorded timings.
  [`shard-harness-suite.py`](payload/.claude/scripts/shard-harness-suite.py),
  [`suite_select.py`](payload/.claude/scripts/suite_select.py).

## Architecture and engineering practices

- **Single source, rendered copies, drift control.** One payload rendered
  into every repository, with hashes and a gate that refuse a hand edit;
  the repository is its own target. `README.md`, *The rendered root*;
  [`harness-drift/`](payload/.github/harness-drift/README.md).
- **Security by construction.** Agents that read untrusted trees run under
  read-only tool lists; grants buy one fixed operation each; denies,
  token scope and server rulesets are layered, and destructive git
  operations are snapshotted first.
  [`payload/.claude/agents/`](payload/.claude/agents/),
  [`harness-boundaries.md`](payload/docs/harness-boundaries.md).
- **One owner per fact.** Every rule and value has one owning file and
  every other mention cites it; runbooks are split from the documents that
  argue them. [`payload/docs/commands/`](payload/docs/commands/).
- **Gates judged from the base commit.** Each judge is the base commit's
  copy, so head code cannot steer a verdict by accident; the workflow's
  header states the residuals it accepts, a pull request editing the
  workflow itself and a bootstrap judge that is head code.
  [`gates.yml`](payload/.github/workflows/gates.yml).
- **Fail closed.** A guard that cannot start blocks the call, a sweep
  without its mark reads in full, and a read that cannot complete fails.
  [`run-guard.sh`](payload/.claude/hooks/run-guard.sh),
  [`sweep-mark.sh`](payload/.claude/scripts/sweep-mark.sh).
- **Decisions recorded.** The reasons for a design, including rejected
  options, live beside it. `README.md`, *Why a schedule, not every merge*;
  [`IMPORT.md`](IMPORT.md).

## AI-agent orchestration

- **Issue to merged pull request, unattended.** `/ship` chains branch,
  commit, pull request, review rounds, CI wait and merge.
  [`ship.md`](payload/.claude/commands/ship.md).
- **Parallel headless executors.** `/dispatch` runs `/ship` sessions on
  non-overlapping groups, with hang detection and a resumable state file.
  [`dispatch_run.py`](payload/.claude/scripts/dispatch_run.py),
  [`hang_watch.py`](payload/.claude/scripts/hang_watch.py).
- **A conductor across repositories.** `/conduct` plans across
  repositories and reaches the owner through Telegram.
  [`docs/commands/conduct.md`](docs/commands/conduct.md).
- **Peer rounds to convergence.** `/team` runs independent read-only peers
  over a shared board until a round changes nothing.
  [`team_board.py`](payload/.claude/scripts/team_board.py).
- **Cost control.** Model choice by who catches an error, briefed
  subagents, a budget on always-loaded context, and index-first reads.
  [`token-rules.md`](payload/docs/harness/token-rules.md),
  [`test_always_loaded.py`](harness_sync/tests/test_always_loaded.py).

## Skills demonstrated

- **AI-agent orchestration**: unattended issue-to-merge pipelines,
  parallel headless executors, peer rounds and a cross-repository
  conductor.
- **Security engineering**: least-privilege agent profiles, fixed-argument
  helpers, layered denies, recoverable destructive operations and a stated
  threat model.
- **Developer-experience and platform engineering**: one harness rendered
  into many repositories, with drift control and documented runbooks.
- **CI design**: base-commit gates, cross-platform sharded suites,
  selective legs, merge-time guards and automatic red-`main` triage.
- **Test engineering**: game days that break every guard for real, and
  tests whose subject is what a gate looks at.
- **Cost engineering**: measured context budgets, model selection and
  indexed reads.
- **Python and shell tooling** that runs the same on Windows, macOS and
  Linux.
