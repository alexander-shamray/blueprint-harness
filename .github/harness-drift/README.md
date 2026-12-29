# The harness drift gate

**The claim: every file the harness manages in this repository is exactly
what the harness put there.** A sync records a SHA-256 per managed file in
`.harness/manifest.json`. The gate recomputes them on every pull request into
`main`, so a hand edit to a managed file, or a stray file beside the managed ones, is
caught where it is made and not at the next sync.

## What it refuses

- a manifest path that is missing from the tree;
- a manifest path whose content hash differs (line endings are folded, so a
  Windows checkout passes);
- a file under a managed directory that the manifest does not list and the
  `local` globs in `.harness/config.json` do not cover. The managed
  directories are `.claude/agents`, `.claude/commands`, `.claude/hooks`,
  `.claude/scripts`, `.claude/skills`, `docs/commands`, `docs/harness`
  and `.github/harness-drift`. Untracked `__pycache__/` and `*.pyc` are
  skipped; tracked bytecode is refused, `local` or not, since Python may load
  it. When
  the root is the top of a git checkout and a git on `PATH`, outside the
  working directory and the root, can list it, the candidates are what git
  would commit there (`git ls-files --cached --others --exclude-standard`),
  so a file the checkout ignores, such as an installer's `.skill_version`,
  is never judged: it cannot reach a pull request. A nested repository or
  submodule is judged by its files, or as itself when it holds none.
  Otherwise the gate walks the file system, where an ignored file is judged,
  bytecode is skipped, and the next refusal is not made;
- in a git checkout, any tracked path that another machine may open as a
  managed one, wherever it lies and whatever `local` says: one that is a
  managed path or lies under one once case folds, while its spelling differs
  (`.Claude/hooks/x.py`), a file or link so spelling a directory above one,
  one with a component shaped as a Windows short name (`CLAUDE~1`), and
  `.claude/settings.local.json` in any case, which Claude Code loads;
- a `.claude/settings.json` that is not what `.harness/render.py` renders
  from `.harness/settings.base.json` plus the `settings` in
  `.harness/config.json`. The renderer runs only if its bytes match the
  manifest and, with a payload, the payload; otherwise the gate reports that
  and does not execute it;
- a `local` or `exclude` glob that matches a file the gate needs delivered:
  `.harness/settings.base.json`, `.harness/render.py`, this directory's
  files, `.github/workflows/gates.yml`, or a path a hook command in
  the settings base names (`.claude/hooks/guard-git-argv.py`, for one).
  Without them a target stays green and is never checked again, or runs a
  guard hook that fails unseen; apply refuses the same globs. The list is
  `GATE_FILES` in `drift_gate.py`, and the harness repository tests that
  it names every file the payload ships here;
- a `.harness/config.json` that apply would refuse: an unknown key, a
  `repo` or `task_list` that is missing or not a string, a `local` or
  `exclude` that is not a list of strings, a glob with a backslash or a
  leading slash, a
  `deps_hold` that is not a list of one-word names, the ones the `/deps`
  night matches against a pull request's title, or an `own_words` that is
  not a list of sha256 digests, or a `shared_documents` that is not a list
  of relative POSIX file paths, a glob refused, the documents
  `dispatch_board.py` leaves out of every claim, or a `runner_steps` that is
  not a list of step names, each whole or its opening and one last `*`, the
  steps `pr-checks.sh --rerun` counts as the runner's, or a `local_suites`
  that is not an object of `ci`, each CI job's name with the globs of the
  suites it runs, which `sync_pr.py run-local-suites` skips once that job
  passed at the sync's head, and `alone`, the globs of the suites it runs each
  by itself; a job with no glob and any other key are refused; or a
  `battery_floor` that is not a whole percent, below which `awake.py` lets a
  night's machine sleep on battery, or a `batch_part` that is not a whole
  number of 1 or more, the most items of the `Low findings batch` one pull
  request takes. Its
  `settings` are refused by the renderer, as apply's are;
- a manifest, config, base or renderer that cannot be read, a renderer that
  refuses the config, a manifest path that is not a canonical relative POSIX
  path, and any fixed path or managed directory that is a link. Each is a
  line of output, never a traceback, and the gate never reads a tree file
  outside the root; in a checkout, the git it runs also reads that
  checkout's repository and git's own configuration.

With `--payload`, it also refuses:

- a payload file excluded by the config that exists in the tree, in whatever
  case;
- a payload file, not excluded by the config, that the manifest does not list
  with the payload's hash. The exception is a `local` path whose file in the
  tree is absent or identical to the payload's, as apply allows;
- a `local` path whose file differs from the payload's, in whatever case the
  tree spells it, which apply would have refused;
- a manifest entry other than `.claude/settings.json` that is not a payload
  file with an equal hash.

Without `--payload` it requires the manifest to list the base, the renderer
and the settings.

## Trust model

The manifest and the config sit in the tree a pull request controls, so a
pull request can edit a managed file and its manifest line together, or
delete the line. Three things guard against that, each a different part:

- **The base commit's copy of `drift_gate.py`** judges, so a pull request
  cannot weaken the gate that judges it. It does not cover the manifest or
  the config.
- **The payload fetch** covers the manifest and the config. The workflow reads
  `harness_commit` from the head manifest and fetches that commit's
  `payload/` from the harness repository, only if the commit is on that
  repository's `main` (GitHub serves fork-network commits by SHA, so a SHA
  alone proves nothing) and is the base manifest's commit or a descendant of
  it, so a pull request cannot roll a target back to a weaker real release.
  `--payload` makes the gate compare the manifest with it. A failed fetch
  fails the check. A pull request cannot change that repository. The fetch
  and those refusals are two steps: *Fetch the harness payload* is red only
  for a download that failed, so a target may name it under `runner_steps`,
  and *The manifest names a commit of the harness's main* holds every
  refusal, so its red is the change's and no target names it there.
- **The repository ruleset and review** are the backstop for what is left.
  `pull_request` runs the head's copy of `gates.yml`, so a pull
  request can edit the workflow itself, and the ruleset requiring this check
  holds against accident only: the owner's review of workflow changes bounds
  an edit made on purpose (`docs/harness-boundaries.md`, *Managed files*).

Exclude means "not delivered", never "replaced". A payload path the config
excludes that still exists in the tree is refused here and by apply, because
a target keeping its own copy of a managed file, a guard hook for example,
would fork the harness. `local` allows only an absent or identical copy, so a
target that needs different behaviour adds a new local path, never a
replacement.

## How to run it

```bash
py -3.14 .github/harness-drift/drift_gate.py [--root <dir>] [--payload <dir>]
```

It prints one line per problem and exits 1, or prints `harness-drift: clean`
and exits 0. `--root` defaults to the current directory. `--payload` is the
harness repository's `payload/` at the commit in the manifest. The gate is
stdlib only and imports nothing from the harness repository, which a target
does not have. Its hash and glob matcher are copies of the sync tool's; the
harness repository tests that they agree.

## How it runs

The `gates` job in [`gates.yml`](../workflows/gates.yml), which posts this
gate's verdict on the head as the `harness-drift` commit status, the
`harness-drift` check, on every event of a pull request into `main` with no
path filter. It takes the gate from the base commit; when the base carries none, which is the
first sync into a target, the head's copy judges and the run says so. The base
commit is the first parent of the merge commit the run checks out, the `main`
the judged tree was merged with, once its second parent is shown to be the
pull request's head. It is not the event's `pull_request.base.sha`, which
GitHub does not refresh when `main` moves. The job then fetches the payload,
runs the gate and posts the verdict; only once that job has ended does the
`gate-suites` job, which holds no write grant, run this directory's suite, so
head test code can neither tamper with the run before the gate has judged nor
post a status. A failed fetch fails the check; a failed suite fails the
`gate-suites` job.

The suite includes `test_gate_reads_the_shipped_manifest`, which checks the
tree it sits in. It needs a rendered tree and is never run from the harness
repository's raw `payload/`.

## When it is red

Do not edit the managed file in this repository, or the next sync reverts it.

- To change the file for every repository, change it in the harness
  repository and sync.
- To keep it different here, declare its path `local` in
  `.harness/config.json`. A new local file under a managed directory needs
  the same line.
- A settings difference is fixed in `.harness/config.json`'s `settings`, and
  the same pull request re-renders `.claude/settings.json` whole (*Changing
  this repository's config*).

## Changing this repository's config

A pull request that changes `.harness/config.json`, whether its `settings`,
`local` or `exclude`, changes what a sync renders. So it carries the
re-rendered `.claude/settings.json` and `.harness/manifest.json` with it.
They are rendered at the commit the manifest already names, never a newer
one. The gate fetches that commit's payload and judges the tree against it,
and moving to a newer commit is a sync's job. A session makes the edit
itself: `.harness/` has been editable since 2026-12-06
(`docs/harness-boundaries.md`, *Edit denies and agent self-protection*).
From a harness checkout:

```bash
commit="$(py -3.14 -I -c 'import json, sys; print(json.load(sys.stdin)["harness_commit"])' < <target>/.harness/manifest.json | tr -d '\r')"
git worktree add --detach ../harness-at "$commit"
cd ../harness-at
py -3.14 -m harness_sync apply --payload payload --target <target> --commit "$commit"
```

Run the tool from that worktree, not from a newer checkout, so the renderer
that writes the settings is the one the manifest records. Then commit what
apply changed beside the config.

## Changing a gate rule

The base commit's gate judges every pull request, the sync that changes the
gate included. So a sync that loosens a rule is judged by the old rule, and
is red if anything in it relies on the looser one. Change a rule in two
steps:

1. Ship the new rule on its own: a harness change to `drift_gate.py` that
   every target already passes under the old and the new rule, synced and
   merged into each target.
2. Only then ship what relies on it. That pull request's base carries the
   new gate, which judges it. So does the base of a pull request opened before
   step 1 merged, from its first run on a merge with that `main`; a rerun keeps
   the merge its run started on, and so the old gate.

A rule that tightens is in force from the pull request after the sync that
carries it, so check that every target passes it before step 1, with
`py -3.14 -m harness_sync check --target <dir> --payload <payload>` from a
harness checkout that holds the new gate.

The command line flags follow the same rule, because the base gate judges
the head workflow that calls it. A new flag is added in one sync and used in
a later one, and a flag a workflow still passes is never renamed or removed:
either makes the sync that carries it red.
