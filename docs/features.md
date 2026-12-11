# Features

What the harness gives a repository, in one page. Each line names a
capability and the file that owns it; the owner is the authority, and this
page restates no limit, count or version it holds. The payload reaches each
target `targets.json` lists through a sync pull request, as far as that
target's `.harness/config.json` allows ([`README.md`](../README.md), *The
sync workflow*, *The rendered root*).

## Commands

- **`/ship`** takes a working tree to a merged pull request: a worktree from a
  clean `main`, commits, the pull request, local review rounds by a read-only
  reviewer agent, the CI wait, the merge and the teardown, without stopping to
  ask ([`ship.md`](../payload/.claude/commands/ship.md)).
- **`/branch`**, **`/commit`** and **`/pr`** are its three parts: a correctly
  named branch, semantic commits whose bodies argue the change, and a pull
  request body in the house form
  ([`commands/`](../payload/.claude/commands/)).
- **`/bug-sweep`** and **`/security-sweep`** audit in rounds with read-only
  agents and file one issue per confirmed finding.
- **`/deps`** lands Dependabot pull requests, **`/style-pass`** applies one
  code-style form across the corpus, and **`/team`** runs read-only peers on
  one goal over a shared board.
- **`/dispatch`** drains a backlog overnight with headless `/ship` executors
  on work that does not collide, and writes a morning report.
- **`/conduct`**, this repository's own and not rendered into a target,
  orders work across several repositories, runs each one's `/dispatch` and
  reaches the owner in Telegram, with a watchdog beside it
  ([`README.md`](../README.md), *The conductor*, *The conduct watchdog*,
  *The rendered root*).

## Gates

Each gate's `README.md` under `payload/.github/` opens with its claim, and
[`gates.yml`](../payload/.github/workflows/gates.yml) runs the commit,
closure, comment, drift, locality, duplication and setup gates:

- **commit-gate**: every commit keeps `/commit`'s form and names its pull
  request.
- **closure-gate**: what a pull request says it closes is what its merge will
  close.
- **comment-gate**: comments and prose in added lines stay inside the style
  limits the gate names.
- **duplication-gate**: duplicated lines per slice may not rise above the
  recorded baseline.
- **harness-drift**: every managed file matches its manifest entry, so a hand
  edit is caught.
- **workflow-lint**, **issue-form-gate**, **plan-size-gate**,
  **setup-gate** and **output-gate**: workflows, issue forms, plan files,
  setup documents and build output, each held to its own claim.
- **main-red**: the payload ships `record.sh`, the recorder a target's red
  `main` filing is to run; which targets call it yet, and the merge-time
  guard, are [`README.md`](../README.md)'s, *Layout so far*.

## Hooks and guards

- Git commands are judged on the argv the shell will run, and edits on the
  file a path resolves to ([`hooks/`](../payload/.claude/hooks/)).
- A destructive git command first saves what it would lose, and
  `git-rescue.sh` restores it.
- The code-index hooks keep a local index fresh and point a session at it,
  so it reads ranges rather than whole files.
- A game day breaks each guard and gate for real in a throwaway target to
  prove it refuses (`harness_sync/game_day.py`).

## Sync

- `harness_sync/` renders `payload/` into each target as an ordinary pull
  request, and this repository is its own target
  ([`README.md`](../README.md), *The rendered root*).
- Each target's settings are rendered from one base, its own choices kept in
  `.harness/config.json`; [`onboarding-a-target.md`](onboarding-a-target.md)
  adds a target.
- The `main` rulesets are kept as data and compared with the live ones
  (`rulesets/`).

## Watching and measuring

- A local page follows conductor and dispatch runs by their logs
  ([`README.md`](../README.md), *The run viewer*).
- `measure/` counts stops in transcripts, lines per target now and in the
  past, and each target's line coverage (*Counting lines*, *Measuring
  coverage*).

## CI and setup

- The payload's suites run in CI before a sync delivers them, on the hosts
  and legs [`README.md`](../README.md) names (*Tests*, *Changes*).
- A self-hosted runner with an on/off switch serves the private targets
  ([`tools/ci-runner/README.md`](../tools/ci-runner/README.md)).
- First-time setup documents and their site are generated from
  `setup/manifest.json` ([`setup/`](setup/)).
