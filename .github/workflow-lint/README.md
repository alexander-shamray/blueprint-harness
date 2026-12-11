# The workflow lint

**The claim: every workflow under `.github/workflows/` is well formed to
GitHub, not only to a parser.** The gates read the workflows as text for
coverage and order; none checks GitHub expression syntax, a reference to a
step output that does not exist, an action's input names or the shell in a
`run:` block. A step that runs only on a push to `main`, such as an image
signing step, cannot run before the first such push, so a typo there would
otherwise show only on the first real run.

## What it reads

- Every workflow under `.github/workflows/`, by `actionlint`, in the
  `workflow-lint` job of the target's CI workflow. `actionlint` runs the
  `shellcheck` it finds on `PATH` over each `run:` block, and with none it
  lints no shell and still passes. GitHub's `ubuntu-latest` carries one, and
  so does the self-hosted runner's image, `blueprint-harness`'s
  `tools/ci-runner/Dockerfile`.
- The binary is pinned to a version and checked against the digest its
  release publishes, so a re-uploaded asset fails the download rather than
  running.

## The case

`broken-reference.yml` reads `steps.absent.outputs.digest`, a step no job
has. The job lints it first and requires the lint to fail with
`property "absent" is not defined`, so a lint that stopped reading, or one
that failed for another reason, goes red. It sits outside `.github/workflows/`
so GitHub never runs it and the lint of the real workflows never meets it.

## What it does not claim

- It cannot know a repository variable, secret or environment exists, or that
  a third-party action's version does what its name says.
- It does not run on every pull request everywhere: the target's CI workflow
  decides when the job runs. A target that filters nothing lints every pull
  request. One that filters it still runs the job for a change reaching a
  workflow, a local action, this directory or `actionlint`'s config
  (`.github/actionlint.yaml` or `.yml`), and on any change its deciding step
  cannot read, and a skipped job still reports the check a ruleset requires.
  A `.shellcheckrc` is not among them: `actionlint` runs `shellcheck` with
  `--norc`, so the lint reads none.

## Moving the pin

Take the version's `actionlint_<v>_checksums.txt` from its release, copy the
`linux_amd64` line's digest into `ACTIONLINT_SHA256`, and move
`ACTIONLINT_VERSION` with it.
