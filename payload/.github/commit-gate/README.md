# The commit gate

**The claim: every commit a pull request carries names that pull request,
and keeps `/commit`'s form.** Pull requests land by rebase, so the commits
reach `main` exactly as pushed and no merge commit records which pull
request they belong to. The `PR: #<n>` trailer is that record.

## What it refuses

A commit in `base..head` that:

- is a merge commit;
- has a subject outside `/commit`'s form, or one starting `fixup!`,
  `squash!`, `amend!` or `wip` — a subject git wrote for a revert,
  `Revert "<subject>"`, or for a revert of one, `Reapply "<subject>"` or
  `Revert "Revert "<subject>""`, is judged by the innermost subject;
- carries no `PR: #<this pull request>` trailer, carries one naming
  another pull request, or carries it more than once —
  `git-revert-pr.sh` compares every parsed `PR:` line, joined, with the
  one line `PR: #<n>`, so it would leave a doubled one out of a revert, and
  git appends a second on its own
  when another trailer sits between the two.

A range of no commits is refused rather than passed.

## Before the push

`--unpublished` in place of `--pr <n>` judges a branch that has no pull
request yet, so everything above but the trailer. `commit-form.sh` runs it for
`/commit` and `/pr`, ahead of the first push, and `git-reword-pr.sh` hands the
gate the message a pushed commit is to take before it rewrites anything. One
of the two options is required, so a call that lost its number is an error
rather than a range judged without the trailer.

## Why the trailer is read by git

`git interpret-trailers --parse` is the reader, so a `PR: #12` line quoted in
the middle of a body is not a trailer. A substring match would accept it,
and `git-revert-pr.sh` would then act on a commit that does not name the
pull request.

## What it reads

`check` takes parsed commits and is pure; `collect` is the only part that
runs git. The suite tests the judgement from dictionaries and the reading
against a throwaway repository. The testing document `docs/harness-local.md`
*Documents* names has the live invocation.

## How it runs

The `gates` job in [`gates.yml`](../workflows/gates.yml), which posts this
gate's verdict on the head as the `commit-gate` commit status, the
`commit-gate` check, on every event of a pull request into `main` with no path
filter; a stand-down concludes as a pass. Dependabot's
commits carry no trailer, so the gate stands down only where Dependabot
opened the pull request and every commit's author and committer are
Dependabot's. The
opener alone is not enough, and the gate judges by the identities a commit
records, not by who pushed it: a local amend or rebase
keeps Dependabot as author but records the pusher as committer. Once the gate
judges, it walks the whole range, so every commit must carry the trailer and
the form, Dependabot's included, and the commits are rewritten or the branch
replaced. **The gate that judges is read out of the base commit**, while the
suite runs the branch's copy, so a pull
request cannot supply its own judge. The suite runs only after the gate has
judged, in a job holding no write grant, as in
[`closure-gate`](../closure-gate/README.md), so head test code cannot alter
the run ahead of it or post a status. The pull request that introduces the gate
has no base copy and is judged by its own, with a notice; a base without the
gate and a head without it fails. The workflow file itself is the branch's copy,
as in [`closure-gate`](../closure-gate/README.md): the required check holds
against accident only, and the owner's review bounds an edit made on purpose
(`docs/harness-boundaries.md`, *Managed files*).

The other half, where a target's own CI workflow has it, is a job that
builds every commit before the head, which the build of the head already
covers.
