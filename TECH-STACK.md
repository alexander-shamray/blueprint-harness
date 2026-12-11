# Technical profile of blueprint-harness

The languages, tools, protocols and engineering practices this repository is
built with, each pointing at where it shows. What the harness does for the
repositories that use it is [`FEATURES.md`](FEATURES.md); `README.md` owns
the layout, the tests and the sync workflow.

## Languages

- **Python 3.12, standard library only.** The sync tool, the guard hooks,
  the `/dispatch`, `/team` and `/conduct` engines, the gates and the
  measurement tools import nothing outside the standard library; the
  external tools some of them start, such as jscpd, the code index and
  MkDocs, are listed below with their owners.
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
  standard library's HTTP server; where it listens is `README.md`'s, *The
  run viewer*.
  [`viewer/page.html`](viewer/page.html),
  [`viewer/run_viewer.py`](viewer/run_viewer.py).
- **YAML, JSON and Markdown as data.** Workflows and issue forms, the
  settings base, configs, manifests and rulesets, and runbooks whose
  tables and headings are parsed and held by tests.

## Frameworks, libraries and tools

- **Claude Code.** Hooks on the tool, prompt and session events the
  settings base's `hooks` wire; slash commands; subagent profiles with
  restricted tool lists; skills; permission allow, ask and deny rules;
  headless `claude -p` sessions with JSON output.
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
- **MkDocs Material.** The generated setup site; how it is built and its
  requirements pinned are the setup gate's README's, *The site*.
  [`setup-gate/`](payload/.github/setup-gate/README.md),
  [`mkdocs.yml`](mkdocs.yml).
- **Docker and Compose.** The self-hosted CI runner's image and service.
  [`tools/ci-runner/`](tools/ci-runner/README.md).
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

- **GitHub Actions.** Required checks on a cross-platform matrix, a
  reusable workflow called at merge time, scheduled and dispatched
  workflows, environment-scoped secrets and actions pinned by commit SHA.
  [`.github/workflows/`](.github/workflows/),
  [`payload/.github/workflows/`](payload/.github/workflows/).
- **Rulesets as code, a self-hosted runner and automated failure triage.**
  What each does is [`FEATURES.md`](FEATURES.md)'s, *Sync and drift control
  across repositories* and *CI automation*.

## Testing

Which suites there are, how each runs and what CI runs them over are
`README.md`'s, *Tests*; these are the techniques.

- **`unittest` throughout**, for the sync tool, the measurement tools, the
  viewer, the runner switch, the setup generator and each gate, helper and
  hook. [`harness_sync/tests/`](harness_sync/tests/),
  [`payload/.claude/scripts/`](payload/.claude/scripts/).
- **Tests in the shipped shape.** The payload's suites run in a tree the
  payload was applied to, so what is tested is what a target receives.
  [`ci.yml`](.github/workflows/ci.yml), `payload-suites`.
- **Game day.** Guards and the drift gate are broken for real in a
  scratch target, to check that they refuse; what it covers is
  [`README.md`](README.md)'s, *Tests*.
  [`harness_sync/game_day.py`](harness_sync/game_day.py).
- **Parity and contract tests.** Suites hold the drift gate to the sync
  tool, the vendored renderer to the original, the workflows to their
  stated behaviour, and the destructive-operation table to the layers it
  names. [`test_drift_gate_parity.py`](harness_sync/tests/test_drift_gate_parity.py),
  [`test_vendored_render.py`](harness_sync/tests/test_vendored_render.py),
  [`test_gate_workflows.py`](harness_sync/tests/test_gate_workflows.py),
  [`test_destructive_classes.py`](payload/.claude/scripts/test_destructive_classes.py).
- **Sharded and selective runs.** [`FEATURES.md`](FEATURES.md), *Token and
  cost management*.

## Architecture and engineering practices

- **Single source, rendered copies, drift control.** One payload rendered
  into every repository, with hashes and a gate that refuse a hand edit;
  [`FEATURES.md`](FEATURES.md), *Sync and drift control across
  repositories*.
- **Security by construction.** What untrusted input can reach is bounded by
  tool lists, fixed grants and layers outside the session rather than by
  prompts; [`FEATURES.md`](FEATURES.md), *Read-only agent profiles and the
  security model* and *Hooks and guards*.
- **One owner per fact.** Every rule and value has one owning file and
  every other mention cites it; runbooks are split from the documents that
  argue them. [`payload/docs/commands/`](payload/docs/commands/).
- **Gates judged from the base commit**, with the residuals stated;
  [`FEATURES.md`](FEATURES.md), *Quality gates*.
- **Fail closed.** A guard that cannot start blocks the call, a sweep
  without its mark reads in full, and a read that cannot complete fails.
  [`run-guard.sh`](payload/.claude/hooks/run-guard.sh),
  [`sweep-mark.sh`](payload/.claude/scripts/sweep-mark.sh).
- **Decisions recorded.** The reasons for a design, including rejected
  options, live beside it. `README.md`, *Why a schedule, not every merge*;
  [`IMPORT.md`](IMPORT.md).

## AI-agent orchestration

What `/ship`, `/dispatch`, `/conduct` and `/team` do is
[`FEATURES.md`](FEATURES.md)'s, *Slash commands and workflows*; these are
the techniques under them.

- **Headless sessions, not subagents, as executors.** An executor has to
  wait on CI and spawn its own reviewer, which a subagent cannot.
  [`payload/docs/commands/dispatch.md`](payload/docs/commands/dispatch.md),
  *Sessions, not subagents*.
- **State in files with one writer.** The task list, a night's run and a
  `/team` board are files a single helper writes, so a stopped session
  resumes from them.
  [`dispatch.md`](payload/docs/commands/dispatch.md), *One writer of the
  task list*; [`team.md`](payload/docs/commands/team.md), *Shared state is
  files*.
- **Independent readings to convergence.** Peers never see the owner's
  conclusions, and the run ends on the first round that changes nothing,
  or at a ceiling.
  [`team.md`](payload/docs/commands/team.md), *Peers, not subagents* and
  *Rounds and convergence*.
- **Cost control.** [`FEATURES.md`](FEATURES.md), *Token and cost
  management*.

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
