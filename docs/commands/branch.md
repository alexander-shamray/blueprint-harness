# /branch — the argument

This file holds why `/branch` is shaped the way it is; the runbook is
`.claude/commands/branch.md`, and it wins where they differ. Read this when the
command is disputed or edited, not when it runs.

## A branch is a workspace, not a HEAD

`main` is not a working branch. If work has already started on it, this command
is how it gets moved off — and uncommitted changes follow a `checkout -b`, so
nothing is lost and nothing needs stashing. That carry is also one of the two
cases that keep the branch in this checkout; otherwise the branch gets a
worktree of its own.

**A new branch gets its own worktree by default, and the session moves into it**
— the exceptions are named in step 1 and step 5, and both branch in place. One
checkout switching between branches is one directory whose contents mean
something different depending on state nobody can see from the files — and this
repo's chain leans on the working tree hard enough for that to matter: `/ship`'s
merge gate reads a dirty tree as work still owed, and `/commit`'s unscoped form
sweeps untracked files. Each of those is a rule about *the* tree, and each of
them gets safer when a PR owns one.

`.claude/worktrees/<slug>` is the shape. **That directory is the load-bearing
half**, not the naming: it is the one place `EnterWorktree` moves the session
into without asking. Any other path — a sibling included — raises a
*permission-root relocation* confirmation that no allow rule and no "don't ask
again" suppresses, so `/ship` would stop on a question that is not a
judgement. The permission root it moves to is owned by
`docs/harness-boundaries.md`, *Settings self-lock and permission root*.

**It is inside the checkout, so it must be ignored**, and `.gitignore` carries
`.claude/worktrees/`. Unignored, every worktree would show as untracked in each
`git status` the chain reads and put `/ship`'s clean-tree gate in its blast
radius. `git-worktree-fork.sh` refuses a path git does not ignore, so a lost
line fails the fork rather than the merge gate.

**Anything that resolves upward from the worktree reaches the main checkout.**
Claude Code reads every ancestor's `CLAUDE.md`, so a session in a worktree also
reads `main`'s copy, and a branch that edits `CLAUDE.md` has two versions in
context: the worktree's is the one the branch changes. A build tool's own
root files and the root-marked `.editorconfig` resolve in the worktree first
and stop there. **Skills resolve the other way:** a
session in the main checkout also discovers each live worktree's
`.claude/skills/`, so a branch that edits a skill offers that session both
copies, the branch's under the worktree's path.

**The sweeps take the opposite path deliberately, and the difference is the
worktree's job.** `/security-sweep` and `/bug-sweep` each fork a *detached*
worktree under `mktemp -d` and remove it at the end; it carries no branch and
nothing returns to it, and they refuse a sibling *by name* — partly because a
root-level or container layout has no writable parent to put one in, which is a
layout they have to keep working under rather than one they require. This one
holds a branch that a PR, a review and a person all come back to, so it
wants a stable named directory in the checkout rather than a temp path.
None is another's precedent — do not reconcile them by making one match.

**A writable `.claude/worktrees/` is the precondition for the worktree, not
for this command.** The root-level and container layouts the sweeps warn about
have no writable `..`, and that no longer matters here, because the fork writes
inside the checkout. A checkout whose `.claude/` is itself read-only still
cannot fork. `/branch` succeeds there anyway: it branches in place and says
so, exactly as it does on a dirty `main`. Naming the case is what keeps it
from surfacing as a raw `git` error mid-`/ship`; step 5 has the handling.

The slug is the branch's kebab summary cut to the first word or two that name
the change — it is a directory name, not a branch name, so the `<type>/` prefix
and any parenthesised scope are dropped rather than spelled.
`feat(template)/masstransit-registration` gives `masstransit` above
because one word is already unambiguous; take the second where it is not.
`masstransit-registration` is fine, and `feat(template)` is not a path.

**A worktree carries committed files and nothing else.** Anything untracked
that a build needs would have to be copied across — today nothing is, and a
fresh worktree restores, builds and tests as it stands. Say so if that ever
stops being true rather than copying quietly. Two untracked things do cross,
and neither is a build input: the code index and the main checkout's MCP
server approval, both owned by `docs/harness-boundaries.md`, *Index refresh
and worktree seeding*.

`.claude/` is tracked, so it comes with it: the commands, the helper scripts
the commands invoke by name, and `settings.json` with its allow and deny
rules all arrive in the new directory, and the relative paths in every
`Bash(bash .claude/scripts/…)` grant mean the same thing there as here.
`.remember/` is ignored and does not, which is correct — it is session state,
not content.

## Step 0

**A linked worktree the session is already in is this change's workspace, so
step 5 forks nothing** — a second worktree from inside the first is how a chain
ends up with two directories and one branch's work split across them. Report its
path and its branch.

**The two directories are compared in one form.** From a subdirectory of the
main checkout, plain `git rev-parse --git-dir --git-common-dir` prints the
first absolute and the second relative (`C:/repo/.git` beside `../.git`), so
the main checkout would read as a linked worktree and step 5 would branch in
place instead of forking. `--path-format=absolute` makes both absolute
wherever the session stands. The worktree helpers compare the plain pair
only after refusing to run anywhere but the checkout root, where both print
as `.git`.

**What this step switches off is the `git worktree add`, and nothing else.**
Carry on into step 1 and let it read the branch and the tree as usual: a
linked worktree says where the session is, never that the branch under it is
the one this change wants. Entering `/branch` from a previous PR's worktree
is the case that matters, and stopping here would silently adopt that
branch — where step 1's **already on a branch** case stops and asks, which
is exactly the guard wanted.

The branch may also still have to be *created*: a linked worktree sitting on
`main`, or a detached one, needs one exactly as the main checkout would, and
simply needs it here rather than in a new directory. Step 5's table says
which half each case skips.

## Step 1

Branching in place on a dirty `main` is not a shortcut, and it is worth knowing
why that exception exists: a worktree is a fresh checkout of committed state, so
uncommitted work does not follow it. Moving the work across would take a stash
or a patch, and both are refused here — stashing hides work the user can see
right now, and a patch is lossy about untracked files and line endings in a
repository that forces `*.cs text eol=crlf` and leaves everything else to the
platform. The honest answer is to keep the work where it is and name the cost.

A clean `main` is the normal state at the start of a PR, so this is the
edge and not the rule. **An in-place branch forgoes the worktree for good
— this one and step 5's alike — and re-entering `/branch` will not get one
back:** step 1 stops on an existing branch, step 4 refuses a name already
taken, and step 5 cuts from `origin/main`, which would not carry the
commits anyway. The two paths differ in their reason and not in this
consequence, which is why it is stated once, here. Attaching a worktree
afterwards is three commands the user runs, not a mode this command has,
and the middle one is the reason it cannot be automated from here — a
branch cannot be checked out in two worktrees at once, so the main
checkout has to let go of it first; the runbook carries the commands.

A detached checkout — a sweep's worktree, or one parked on a tag or a commit —
has no branch to continue and no `main` to move off; leaving the case unnamed
would drop it through every other branch of step 1.

## Step 2

The stat names files; the branch has to name the *change*, and only
the diff says what it is.

**A mixed tree takes the type of the change that carries the argument, not
the one with the most files.** `chore/repo-guidance-and-explicit-types`
touched `CLAUDE.md`, `.editorconfig` and nine documents, and is `chore/`
because the guidance change was the point and the document edits followed
from it.

Two genuinely unrelated changes cannot both be in the name. Say so, name the
dominant one, and flag that the other may want its own branch — `/commit`
will split them into separate commits either way, but the branch can only
describe one of them.

A clean tree and no argument leaves nothing to derive from. Stop and ask
what the branch is for rather than inventing a name.

## Step 3

The type is the one the commit will carry, so the branch and its commits
agree. A roadmap PR's name derives from its title so the branch, the
commit and the plan all read the same.

**`git-` stays out of the summary** because Claude Code's isolation check
refused `git push -u origin fix/git-helpers-from-admin` inside a worktree
session as naming git more than once, so the name that holds it is the one
thing about that push no retry changes (`docs/harness/pitfalls.md`, *Git and
worktrees*).

## Step 4

**The directory check runs only on the path that uses the directory** —
step 1's clean-`main` case in the main checkout, the one row of step 5's
table that reaches `git worktree add`. The other three branch in place and
never touch the worktree path, so a stranger sitting at
`.claude/worktrees/<slug>` must not stop them: refusing to carry dirty work
off `main` because an unrelated directory shares a two-word slug is a
blocked command with no defect behind it.

**On that one path the directory takes a second check, because
`git worktree list` cannot see most of what could be in the way** — it
reports registered worktrees and nothing else, so an ordinary file or
directory at `.claude/worktrees/<slug>` passes it silently and only fails
inside step 5's `git worktree add`. Hence the `ls -d` on the path itself.

It is tempting to read a registered worktree as "then that is the
workspace", and that is wrong: step 0 answers for the directory the session
is **inside**, and this is a different directory. The slug is one or two
words, so a previous branch can easily own it, and adopting it would either
take an unrelated branch as this change's or hand step 5 an occupied path.
Two directories with a claim to the same slug is a question, not a
collision to resolve by guessing.

**Stopping here is what keeps step 5's fallthrough honest.** That
fallthrough reads a failed `git worktree add` as an unwritable directory and
branches in place; an occupied path fails the same command for a completely
different reason, and would be silently absorbed as though the layout were
at fault. One is a case to handle, the other is a question for the user, and
the only thing that tells them apart is having looked first.

## Step 5

**A skipped fork is never a skipped branch.** Every row of the runbook's
step 5 table except the last ends with a branch that exists; only the first
ends with a new directory. Reading step 0 as "step 5 is off" would leave a
session in a linked worktree on `main` with nowhere for the change to go,
which is a state this command must not produce.

**Every clean-`main` row cuts from `origin/main`, not from local `main`.**
Step 1 fetched for the reason spelled out under the fork below — local
`main` is whatever it was when it was last pulled — and that reason does not
weaken because the branch is being made in place. The two rows that carry
no worktree are still starting a PR from a base, and a stale one costs the
same there as anywhere. `--no-track` travels with `origin/main` in
`git-branch-create.sh`: it is a remote-tracking ref, so without the flag the
upstream lands on `origin/main` and `/pr` never sets the right one.

The dirty and detached rows are the exception and stay on `HEAD`, because
the whole point of those paths is to carry the state that is already in the
tree. A base is not what they are short of.

**`git-worktree-fork.sh` is the whole command, and it takes two arguments
because everything else about it is fixed.** Its git commands that write, but
for removing what they leave when the second fails, are
`git branch <branch> <oid>`, the oid being `origin/main` read once, and
`git worktree add <path> <branch>`, after which
it starts the new worktree's index refresh — a `Bash(git worktree add:*)`
grant would also buy `-B`, which does not create a branch but **resets**
an existing one, the operation of `git branch --force` and `-M` without
the rescue hook's snapshot of the tip they move. It refuses
a branch that already exists, which is what makes the missing `-B` harmless
rather than merely unavailable.

**The oid is load-bearing, not tidiness, and twice over.** Cut from the name
`origin/main`, git would set the new branch's upstream to it — "branch
'<name>' set up to track 'origin/main'". `/pr` then reads `git status -sb`,
finds an upstream, classifies the branch as *tracking, ahead*, and pushes
without `-u`, leaving the PR branch pointed at `origin/main` for every later
status and resume read. An oid names no branch to track, so there is no
upstream whatever `branch.autoSetupMerge` says, no `--no-track` is needed, `/pr`
takes its **no upstream** row, and `git push -u origin <branch>` sets the right
one. And a second read of the name would see another session's fetch: the
branch would then sit past the oid a failed add's cleanup compares, so it would
be kept, and `/branch` would stop on a branch nothing the session holds can
remove.

`origin/main` is the base rather than `HEAD`, for the reason step 1 fetched:
local `main` here is whatever it was when it was last pulled, and a review
diffed against a stale base reads changes the branch never made. Cutting the
worktree from what the remote-tracking ref holds is where that is cheapest to
get right.

Then switch the session into it with **`EnterWorktree`**, passing the new
directory as `path` — the worktree exists and `git worktree list` reports
it, which is what that form of the tool requires. When both steps succeed,
everything after this command — `/commit`, `/pr`, the review,
the test run — runs there. The two paragraphs below are what happens when
either does not.

**If `.claude/worktrees/` is not writable, `git worktree add` fails and the
answer is the in-place branch, not a temp path.** A checkout whose `.claude/`
is read-only has nowhere to put the worktree, and
a workspace somewhere unrelated to the checkout would be worse than none: it
is a directory the user has to be told about and return to, where the
in-place branch is where they already are. So report the failure and say the
worktree could not be created.

**Read the failure before falling back, because only one kind of failure
means this.** The layout case has a recognisable shape — git prints
`fatal: could not create leading directories of '<path>/.git': Permission
denied`, a refusal to create the path at all. A ref lock it could not take,
corrupt repository metadata, a full filesystem, a path the platform will not
accept: each of those also fails `git worktree add`, and none of them says
anything about the directory being unwritable. Falling back on all of them
alike would quietly downgrade the PR to the shared checkout and **report a
layout exception that did not happen** — a wrong reason recorded as a
handled case, which is worse than the raw error this handling exists to
replace.

So: fall back only when the message establishes that the path could not be
created for permission reasons. Anything else stops the command and is
reported verbatim, unnamed rather than misnamed.

**The helper removes the branch a failed fork made, so the fallback can
create it.** The branch exists *before* the directory or any checkout, and
git's cleanup of a failed add leaves it:
against an unwritable directory it prints `fatal: could not create leading
directories`, and the branch stays. Left there, it fails a retry with *branch
already exists*, `git-branch-create.sh` refuses it on purpose, and
`git-branch-drop.sh` refuses it as never landed, so nothing the session holds
could remove it. The helper deletes it by compare-and-swap against the start
point, so a branch that holds a commit stays, and only when no worktree holds
it.

**The helper makes the branch apart from the add so that it knows the branch
is its own.** Two sessions can fork one name at once, both past the check that
it is free. With `git worktree add -b`, the loser's one exit status cannot say
whether its branch step failed, and the winner's branch sits at the start point
with no worktree yet, which is exactly what the removal takes: the loser would
delete it. A separate `git branch` fails first, so the loser stops there with
git's own line and removes nothing, and the winner's add goes on. A branch still
standing after a failed fork is therefore not this fork's to adopt, which is
why the runbook's table stops there.

Every git write goes through a helper because a prefix grant buys more than
its operation; the flags each raw grant would license — `git switch`,
`git worktree add -B`, `git checkout -b … -f` — are owned by
`docs/harness-boundaries.md`, *Prefix grants and wildcard denies*.
`git-worktree-fork.sh` and `git-branch-create.sh` fix their commands the same
way — every flag decided in the file, both arguments shape-checked, and a
name that already exists refused rather than reset.
`git worktree list` stays a raw grant because it reads and nothing else.

The post-failure table's first row spells the base out for the reason
the clean-`main` rows give:
this path starts from a clean `main`, so it takes the fetched
`origin/main` rather than whatever local `main` happens to be. The run then
continues on the branch, in place, exactly as the
dirty-`main` path does. Both no-worktree states then look the
same to everything downstream, and there is only one of them to describe —
**including step 1's consequence, which is this path's too**: the branch
forgoes the worktree for good, and the manual attachment stated there is the
only route to one afterwards.

**The task list's row is written as the workspace is made, from wherever
the session stands.** The list once sat at the main checkout's root, where a
session moved into `.claude/worktrees/` is refused it by Claude Code's
isolation; left to "when a PR opens", the update fell to a session that
could not make it, and a branch holding commits with no PR was missing from
*In progress*. `.harness/agent-rules.md`, *Working in a target*, now puts the
file outside every checkout, where the isolation refuses no session, so the row
goes in at step 5 whichever row ran, a linked worktree found at step 0 included,
and nothing is carried as owed. The row carries the issue's group from
*Remaining*, or `—` where no group held it, so that a conflicts cell naming the
group still sees the work while it runs, and under `/ship`'s `--dispatched` the
write is skipped, because `/dispatch` is the list's one writer for the night and
moved the row itself when it forked the worktree (`docs/commands/ship.md`,
*Dispatched: the one token /dispatch passes*).

**The row is written by `dispatch_board.py tasks start`, not by hand,
because a hand edit leaves a list the board refuses.** When the step listed
only what the row holds, sessions wrote a six-column header and a dash in the
`#` cell; when it spelled the cells, they still left the *Remaining* row behind
beside the new one, put two issues in one row, wrote a *Remaining* row with no
group and a wave as a word: five such defects in three targets' lists on
2026-11-10 alone (#384). The board refuses each, `/dispatch` stops on that list
at its step 0, and *In progress* is never rebuilt, so a human had to repair it.
The helper is the run-less twin of the dispatcher's `move`, keyed by issue
number since a day session has no run: it takes the issue's row out of
*Remaining* in the same write that adds it to *In progress*, one row per issue;
it parses the list it would leave with the parser `board` uses and writes
nothing that fails, naming the defect; it writes nothing on a second `start`
from the same branch and refuses one from another; and it compares the file
with what it read before replacing it, starting again from the fresh copy when
another session wrote in between, since three or four sessions write one list
at once. That narrows the window a concurrent edit is lost in to the instant
between the compare and the replace rather than closing it: a lock would close
it only for writers that take it, and `/dispatch`'s run actions and any hand
edit take none. It keeps the *Remaining* line it took beside the list, under
`<list>.started/`, so that `tasks back` puts the whole row back with its
labels, depends, model and conflicts, which the five *In progress* cells do
not hold. With no saved line, a row started with `--what` or written by hand,
`back` places the row as `tasks place` files one, from the live issue and
keeping its text: in the section its labels choose, and in *Remaining*
unplaced, under a fresh `U` group that `board` holds until a session regroups
it, or in the wave and group its `--wave` and `--group` name, since no cell
says which wave it left; a closed issue's it refuses, for `tasks done` to end
(#774). A row a `/dispatch` run
moved is that run's to end, so the day actions refuse it. `/pr` changes only
the *State* cell with `tasks state`, and `/ship` step 6 ends the rows with
`tasks done` or `tasks back` (`docs/commands/ship.md`, *Step 6: the
teardown*). Work with no issue has no number to key by, so `tasks start owed`
keys its `owed (not filed)` row by its branch, and `state` and `done` find it
by the same `--branch`. It was once written by hand from cells the step
spelled, and a session that had no issue to start, a sync pull request's,
wrote a dash in the `#` cell, a row the board refused (#395): the helper
writes the branch and the worktree each in its own backticks, the shape
`row_branch` reads, and `back` refuses it, since owed work has no wave to go
back to. `docs/harness/task-list.md` owns the shape and the events.

**If the session cannot enter a worktree that was created, stop and report
the path** — this is the other half and it fails the other way. Do
not carry on issuing `git -C` commands against a directory the session is
not in: the chain behind this command reads `git status`, writes
`suggestions.md` and shells a helper that resolves paths from the working
directory, and half of it in one tree and half in another is the failure
this whole section exists to prevent. Leave the worktree standing — it costs
nothing and it holds the branch.

## Report

The workspace gets its own line whether or not one was created, and a branch
made in place says so in the same breath as why. A reader who cannot tell which
directory the next command will run in has to go and look, and the whole point
of moving the session is that nobody should have to.

**Nothing here removes a worktree.** The branch has a PR to open and two review
loops to survive, so the directory outlives this command by design; whether it
is kept or removed afterwards is the user's call, made with `git worktree
remove` once the PR has landed.

**A derived name is a guess, so show your work.** State that no description was
passed, give the one-line reading of the diff the name came from, and say the
name can still change until `/pr` pushes, since nothing refers to it yet.
The change is a second branch at the same commit, not a `git branch -m`:
`bash .claude/scripts/git-branch-create.sh <better-name> HEAD`; the first
name stays in `git branch`, to be named in the report rather than deleted.
