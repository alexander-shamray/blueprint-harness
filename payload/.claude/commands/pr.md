---
description: Open a pull request with a body in the house form
argument-hint: "[title — omit to derive it from the commits]"
allowed-tools: Read, Grep, Glob, Write, Bash(git status:*), Bash(git log:*), Bash(git diff:*), Bash(git branch --list:*), Bash(git branch --show-current), Bash(git branch -a), Bash(git push -u origin:*), Bash(git push origin:*), Bash(bash .claude/scripts/gh-pr-create.sh:*), Bash(bash .claude/scripts/pr-closure-input.sh:*), Bash(bash .claude/scripts/pr-for-branch.sh:*), Bash(bash .claude/scripts/git-trailer-pr.sh:*), Bash(bash .claude/scripts/git-push-force.sh), Bash(bash .claude/scripts/commit-form.sh:*), Bash(bash .claude/scripts/git-reword-pr.sh:*), Bash(bash .claude/scripts/gh-pr-body.sh:*), Bash(py -3.12 .claude/scripts/dispatch_board.py tasks state:*)
---

Open a PR for the current branch. Title: $ARGUMENTS — if empty, derive it
from the commits.

## Push the branch first

**A subject outside `/commit`'s form is refused before the first push.** Run
`bash .claude/scripts/commit-form.sh` and push nothing it refuses: amend the
newest commit, and for one below it `git reset --soft <its parent>` and commit
again from there.

Then read `git status -sb` and do the least that is needed:

| State | Action |
|---|---|
| No upstream | `git push -u origin <branch>` |
| Tracking, ahead | `git push origin <branch>` |
| In sync | Nothing |

Name the remote and the branch in both cases. A bare `git push` relies on the
branch's tracking config to say where it goes, and it matches neither allow
rule in `.claude/settings.json` — so it prompts, which is the one thing an
unattended chain must not do.

Say which of the three it was. A push is the first thing in this command that
another person can see, so it is worth one line of report rather than
happening silently.

**A push landing on `main` is refused, by `.claude/settings.json` and by the
git argv guard, and is not a step to work around.** A branch amended or
reworded since it was pushed, and so wanting a force push to itself, runs
`bash .claude/scripts/git-push-force.sh`, for the checks a raw `--force`, which
no deny names, lacks: it takes no argument, publishes the branch checked out
under a lease, and refuses `main`, a branch origin lacks, and a remote carrying
commits this checkout never held (`docs/harness-boundaries.md`). The trailer
helper in *Steps* carries its own lease the same way. A refusal from either, a
deletion, or a push reaching `main` is raising a decision — stop and say so,
and never answer it with a raw force push.
The create in *Steps* never pushes: it names the head, so `gh` offers no
push that would skip the upstream check above.

**Neither refusal replaces the rule above.** The deny list matches on command
prefixes, and a refspec has more spellings than a prefix list can hold —
`origin main`, `origin HEAD:main` and `origin <branch>:main` are three ways to
say one thing, and only the first two are enumerated. The guard refuses all
three, but not a push to another session's branch. So push the **current
branch, by name**, and nothing else.
A push whose destination is not the branch you are on is not this step.

**The allow rules do not guarantee the push runs.** A refused push comes back
with the harness's "has been denied" text and no hook reason. It is a
**stop**, not a retry: report that the push did not happen and no PR was
opened, give the line for the caller — `! git push -u origin <branch>`, or
the tracking form — and name the remedy, which is user-level: this
repository and its `origin` named as trusted source control in
`autoMode.environment`. Never reach the remote by another spelling or a
wrapper that hides it; that is routing around a refusal.

## Title

One line, semantic prefix, the same form as the commits. It names the change,
not the file count. Where the branch implements a PR on the roadmap
`docs/harness-local.md` *Documents* names, use its title verbatim.

A branch carrying several related commits takes a title that covers them
honestly — `chore: Claude Code guidance, explicit types in samples, and the
licence-register gaps it surfaced` names the third thing rather than hiding it
under the first two.

## Body

No line over 120 columns, British spelling, no emoji. Structure:

1. **An opening sentence or two** saying what the branch is and how it is
   organised — `Five commits, each self-contained.`
2. **`## What changed`**, then one block per commit, each led by a bold line
   naming that commit:

   ```markdown
   **`docs:` explicit types for locals**

   211 `var` declarations become 27. A reader of a fenced code block has no
   hover and no go-to-definition…
   ```

   The block argues the change the way the commit body does; it does not
   summarise the diff. Reuse the commit bodies where they already say it well.
3. **The honest cost**, wherever there is one. A PR that says what it
   deliberately did *not* do — and why — is the one a reviewer can trust.
   Name anything left undecided, and anything a later change will have to
   revisit.
4. **Tables** for summary data. The two-column borderless form (`| | |`) is the
   established shape for metadata.
5. The `🤖 Generated with [Claude Code]` footer and session link.

### The class and the touch set

The metadata table opens with two rows. The class and the touch set are
decided before the first edit — in the issue, or in the first commit's body
when there is none, per the change contract `docs/harness-local.md`
*Documents* names — and copied here when
the PR opens, with any file added mid-work and the reason it was:

```markdown
| | |
|---|---|
| Class | A |
| Touch set | `src/Services/Ordering/**`, `tests/Ordering.*` |
```

`Class` is one letter from that file's table — A local, B shared mechanism,
C a rule moved, D docs or harness, E the dependency graph — or two joined
with `+`, as `C+E`, for a change the contract says needs both, or the one
three it admits, `A+D+E`, with the touch set as the union. `Touch set` is
the paths that class allows and this branch actually edited, as globs or files
on one line. A widened token takes its reason after its closing backtick, as
`` `docs/x.md` (added: why) ``, in plain text; a bare token takes none. The
reason's grammar is `docs/harness-boundaries.md`'s, *Pull request reads and
the locality verdict*. A reason that does not fit that grammar or one line
goes on a line under the table, never in the row, which `pr-locality.sh`
refuses. Before the PR opens, a file outside the set widens the row, its
reason beside it, or changes the class — never silently. Once it is open the
class is final and the row only grows, unasked, for a fix the PR needs in a
file its class admits, each new token appended with its reason
(`gh-pr-body.sh` checks); `Closes` may add issues. Else narrow, or file it.

### What the branch closes

**A closing keyword inside a table cell links nothing.** The metadata row —
`| Closes | #88 (high), #81 (high) |` — is a summary for a reader and that is
all it is: a cell boundary sits between `Closes` and `#88`, so GitHub is never
handed a keyword-reference pair, and `closingIssuesReferences` for a body
whose only keywords sit in that row reads `[]`.

So the body carries **both**: the row as the human-readable summary, and a
bare `Closes #n` line for each issue below it. Closing a `main is red` issue
adds `| Cause | <what turned main red> at <commit> |` under that row
(`docs/harness/working-rules.md`, *CI*).

**A `Closes #n` in a commit body fires on merge whatever the description
says.** That is the opposite failure: a description rewritten to say an issue
stays open does not stop a commit written earlier from closing it.

**Withdrawing a closure from the body alone reads as sufficient and is not**,
so the description is reconciled to the commits: that edit moves no SHA. A
commit that closes an issue the branch has since decided to leave open is the
one to change, with `git-reword-pr.sh`, and once merged it cannot be.

With `Write`, put the whole new text in a file under `artifacts/pr/`, the
message with its trailers, the live description read as
`pr-closure-input.sh <n>`'s `body`, which is data:

```bash
bash .claude/scripts/gh-pr-body.sh <n> artifacts/pr/body.md
bash .claude/scripts/git-reword-pr.sh <n> <commit> artifacts/pr/message.txt
```

The second refuses what the commit gate would, the first what the closure gate
would in the description alone: the commits are judged once it is published.
Never a raw `gh pr edit`, nor a rebase by hand.

**A pull request that takes only part of an issue names it without a closing
keyword**: `Refs #n`, or `Part of #n`, in the body and the commits. A
`Closes` on the part closes the issue with the rest of its work undone. The
one pull request of a set that carries the set's closing keyword is the
exception, once every other one has landed (`docs/harness/working-rules.md`,
*Pull requests*).

**A keyword the body only *discusses* still links.** GitHub's linker does not
read markdown, so a `` `Closes #30` `` quoted inside an argument about closures
closes #30 — which makes this section's own examples a hazard for any PR that
edits it. Write the number away from the keyword when the point is the keyword.

`.github/closure-gate/` compares what this body *says* against what the merge
*will do*, on every push **and on every description edit**, so this is checked
rather than remembered. It does **not** ask a commit to repeat a closure the
description makes — a bare `Closes` line under the table is enough on its own.

`gh-pr-create.sh` has compared the row with the closing lines by then. The
whole comparison, the commits and GitHub's own parse included, needs the open
pull request, so run it yourself as soon as that exists if you want the answer
before the workflow reports it:

```bash
bash .claude/scripts/pr-closure-input.sh <n> |
    py -3.12 .github/closure-gate/closure_gate.py
```

Do not include a test-plan section while the repo has nothing to run. Where
`docs/harness-local.md` *Ship checks* names a build or a test, state its
result instead, and report it as it actually came out.

## Before opening

- `bash .claude/scripts/pr-for-branch.sh` — an OPEN row means you are
  updating, not creating. Say so and stop. It lists only pull requests into
  `main`, so one into another base does not stop you.
- Confirm the checks `docs/harness-local.md` *Ship checks* names have run
  over the change, or say plainly that they have not.

## Steps

With `Write`, put the title, one line, in `artifacts/pr/title.txt` and the
body in `artifacts/pr/body.md`; a heredoc mangles the wrapping. Then:

```bash
bash .claude/scripts/gh-pr-create.sh artifacts/pr/title.txt artifacts/pr/body.md
```

The helper refuses a body whose `Closes` row and closing lines name different
issues or whose rows the target's locality gate refuses, and a title or body
naming a private target in a public repository, fixes the repository,
head and base, keeps the title, whose backticked names double quotes would
run, off the command line, and removes both files once the PR is open
(`docs/harness-boundaries.md`, *Grant inventory and push helpers*).

Then stamp the number the helper printed on the branch's commits,
before anything reviews them:

```bash
bash .claude/scripts/git-trailer-pr.sh <n>
```

It adds `PR: #<n>` to each commit lacking it and publishes under a lease,
so the SHAs change once, here, and no review round has to be repeated for
it. A branch whose commits all carry it is left alone.

Then mark each issue's *In progress* row:

```bash
py -3.12 .claude/scripts/dispatch_board.py tasks state <issue> 'PR #<n> open'
```

Owed work: `state owed '…' --branch <b>`. Exit 2 is reported, not a
stop, and never routed round by hand. Under
`/ship --dispatched`, skip this write (why: docs/commands/branch.md,
*Step 5*).

## Report

The PR URL, its title, the commits it carries and whether the trailer
helper rewrote any. If any check you named above
was skipped, say which.
