# /deps — the argument

This file holds why `/deps` is shaped the way it is; the runbook is
`.claude/commands/deps.md`, and it wins where they differ. Read this when
the command is disputed or edited, not when it runs.

The owner used to merge every Dependabot pull request by hand: 20 open
across two repositories on one day, after 15 merged in the three days
before. That made the owner a queue step for a decision the checks had
already made, and left a red one waiting until the owner had time for it.
The night brings each one to an end without them: merged when green,
asked for a rebase when stale, rerun when red, repaired by an executor
when it stays red, and named in a report with its reason when none of
those is enough.

## A script, not a session

The orchestrator is `deps_run.py night`, not a model session. Every step
it takes is a table lookup on GitHub's state, so a model adds nothing to a
green pull request but tokens, and a headless session that must stay alive
for hours on background waits is the fragile part of `/dispatch` that a
scheduler should not depend on. `/deps` the command is a thin runbook over
the same script, for a night started by hand and for `--dry-run`, which
prints `#<n> <state> -> <action>  <title>` for each pull request and
writes nothing, to GitHub or to disk.

The script sorts in one function with no I/O, `classify_pr`, so the whole
table is pinned by cases that build a row and compare a word. Everything
it knows about GitHub arrives through `Tools`, one fixed-field helper a
read and a write. A read of the list, of `main`'s checks or of the `main
is red` issues that exits non-zero or prints another shape ends the pass:
an unread pull request is never green. The ownership read is per pull
request, so one it cannot judge waits and the pass goes on. One unread
pass is
read again five minutes later; three in a row end the night, since a `gh`
that stays down would otherwise hold the machine and the chain until the
cutoff.

The night is a run under `artifacts/dispatch/<run>/` whose state says
`"kind": "deps"`. Every action is an event in that state, saved as it is
made, so a killed night leaves what it did; a pass that finds what the
last one found records it once. `report.md` puts each pull request the
night listed under one of *Merged*, *Repaired*, *Handed over*, *Still waiting*
and *Needs a human*; one that left the list without the night merging it,
closed by Dependabot or landed by hand, is named in a line above them, being
neither. The report is what ends the run: a night that finds an earlier run
with no report resumes it, with the heads it had already asked about. The
state names the process that holds the run and is saved on every pass, and a
night that finds that process alive and the state saved within the last half
hour refuses, exit 1, and resumes nothing. The age is asked for because a
process number alone can be another program's after a reboot, and would hold
the run against every later night. Two writers of one state lose each other's
events, and the second would ask again for every rebase the first had asked
for.

## Green is settled green

A pull request merges only when every check is settled, none failed, at
least one succeeded, and GitHub reports it `CLEAN`: mergeable and not
behind a required update. `skipped` and `neutral` are settled and not
failed; `cancelled`, `timed_out`, `action_required`, `startup_failure`,
`stale` and `error` are failed; anything else waits.

A cancelled run counts for nothing where a later run of its workflow, or
one not cancelled, stands on the same head. Opening a pull request starts
*Gates* several times at once and GitHub cancels all but one, not always
the oldest, so a head GitHub calls `CLEAN` read as red
(blueprint-harness#1353). The list and the merge helper leave such a run's
checks out before the night sorts, and keep its failed and unfinished ones:
a run that failed cancels its own other jobs too, and dropping those would
read it as green. A rollup names a run's workflow and not its event, so
there a cancelled check goes only where the other run has one of its name, or
the ones its matrix or its called workflow became. `/ship`'s wait keeps the
newest run instead, cancelled or not, since it does not also ask GitHub for
`CLEAN`.

A finished job GitHub leaves unfinished is settled by its conclusion, as
`/ship`'s wait settles it (`docs/commands/ship.md`, *Step 6: the wait*). A
rollup with no success in it is not green, because
`gh-pr-merge-dependabot.sh` refuses one, and a night that called it green
would be refused on every pass.

The merge helper is handed the oid the list gave and refuses a head that
has moved, so what merges is what was sorted. Merges are serial, with a
fresh list after each one tried: a merge can move every other pull request
to stale, and a refused one says the list is already old. A refusal is
reported with the helper's own line and not retried within the pass.
A merge, rebase or rerun that failed with no refusal, GitHub down or its
answer lost, waits for the next pass, and is reported at the third failure
on one head; GitHub's hourly limit, which is waited out, counts as none.
Straight after a merge GitHub recomputes every other pull request's
mergeability and reports it `UNKNOWN` for some seconds, so the fresh list
would hold nothing green and each green bump would wait a whole pass.
While a head is green but for that `UNKNOWN` and none is green yet, the
night lists again every ten seconds, for up to a minute, and then leaves
what is still unsettled to the next pass; a head whose checks still run
is not waited for.

Before any write the night asks `dependabot-own-read.sh` whether the pull
request is wholly Dependabot's at that head. A foreign one, a fork's head
or a commit by anyone else, is reported and never written to; one the read
cannot judge waits for the next pass. The write helpers ask the same
question again themselves, so the night's read is what sorts and theirs is
what guards.

An open `main is red` issue stops every merge of the pass. `/ship` treats
that issue as a red check for the same reason: a pull request's own checks
never rerun when `main` turns red, and a merge onto a red `main` buries
the cause under another change.

Whether `main` is red, and its checks, are read again after each merge the
night tries, before the next pull request is judged (blueprint-harness#1585).
A check `main` showed before the merge and does not after it is unsettled
there, not green, since the new commit's run has not listed it yet: a head
red on it waits for the next pass instead of going to a repair. One `main`
showed at neither reading, as a gate that runs on pull requests alone, is the
bump's own failure as before.

A green major-version bump merges like any other. The owner asked for no
human step, and the checks are the bar the owner's own merges used. A
target that knows a question its checks cannot answer names the
dependency in its hold instead (*A held dependency is a person's*).

Settled green also stands where a review round would: the night runs none,
under the exception to the review rule that
`docs/harness/working-rules.md`, *Review*, makes for a pull request wholly
Dependabot's. A round reads what a session wrote against what the repository
says it should do; a pull request wholly Dependabot's holds no line a
session wrote, only a version moved in the files its ecosystem pins it in,
and the one question a round could ask of that, whether the new version still
builds and passes, is the question its checks answer. The exception goes no
wider than that ownership: a pull request with a commit by anyone else is
never written to or merged by the night, and the repair branch a night
opens for a red one lands through `/ship`'s usual review (*One cause, one
repair*). Settled green does not stand in for a dependency the target
holds, where the question is one no check asks: there the owner's own
reading stands where the round would, and the owner lands it by hand
(*A held dependency is a person's*). Those are the two landings that
exception names, and it covers both.

A head that shows no check at all waits, since its runs may not have
started; GitHub calls it `CLEAN`, or `BLOCKED` where a check is
required. After three passes of that it is reported under *Needs a
human* and stops counting as waiting: a repository whose Dependabot
branches start no check would otherwise hold the night, and the machine,
to the cutoff.

## A bump of managed files is the harness's

A file named in `.harness/manifest.json` is rendered from blueprint-harness's
`payload/`, and the drift gate refuses any other edit of it. So a bump that
changes managed files alone can never turn green here: a rerun changes
nothing, a repair would be refused the same way, and closing it by hand only
makes room for the next version's (blueprint-harness#1354). It is made in the
payload and reaches this repository with a sync.

The night therefore reads each head's files once, `pr-dependabot-files.sh`,
and where all of them are in the manifest it hands the bump over once it is
three days old (*A version waits three days*), before any other rule, the
hold included.

A target not yet synced is raised a bump the payload may already hold, and an
issue for it has nothing to do (blueprint-harness#1895). So
`pr-dependabot-files.sh <n> carried` first compares the change with
`payload/` on the harness's default branch. Where every changed file's added
lines are there and its removed lines are not, nothing is filed or closed:
the report keeps the pull request under *Still waiting* for the sync. A
comparison that could not be read counts as not carried.

Otherwise `gh-issue-harness.sh` files `Dependabot
managed: <cause>` in blueprint-harness, or comments on the open issue of that
title, so targets that raise one bump share an issue; one whose text names a
private target is filed again without the name. Then
`gh-pr-dependabot-hand.sh` closes the pull request with a comment naming the
issue. Dependabot does not raise a version it was closed on again, only a newer
one. A filing that fails closes nothing, and a close that fails is tried once a
head and reported under *Needs a human*.

A bump that changes a file of this repository's own as well is sorted as any
other. Red on the drift gate, it is repaired: the executor makes the bump in
the repository's own files, and what Dependabot's rebase leaves is managed
files alone, handed over on the next pass. Files that could not be read leave
the pull request waiting. A manifest that cannot be read is an unread pass, as
a hold is.

## A held dependency is a person's

Settled green stands for a review only where the one question is whether
the new version builds and passes. Some bumps carry another: a major that
may change the package's licence, which a gate reading only the
repository's own licence register never sees, or a version a person must
verify before the code may use it, which the target's own gate keeps red
until someone does. No check answers either, a read-only round with no
network could not, and a repair would answer it wrongly: its only fix is
to add the version to the list a person was meant to vet.

So a target names those dependencies under `deps_hold` in its
`.harness/config.json`, a list of names, each one word. `deps_run.py`
reads the list at the start of every pass and matches each name, case
folded and as a glob, against each word of a pull request's title, before
any check is read: `MassTransit*` holds `MassTransit` and
`MassTransit.RabbitMQ` alike. Nothing is written to a held pull request: no
merge, no rerun, no rebase, green or red; one of managed files alone is never
held (*A bump of managed files is the harness's*).
A config the night cannot read,
or a hold that is not a list of one-word names, is an unread pass, since
a night that merged past a hold it could not read would land the bump the
hold exists for; `harness_sync` and the drift gate refuse the same shapes.
The owner lands a held pull request by hand, with no review round: the
reading no check makes is the one their landing stands for.

**The night prepares it, and asks once.** A held pull request used to be a
row under *Needs a human* each night, which nobody was told of. The bumps one
entry of the hold matches belong together, so they are one issue, `Dependabot
held: <entry>: <causes>`, taken up as a red cause's is (*One cause, one
repair*), by an executor or by the open `/dispatch` run (*Beside /dispatch*).
Its executor makes them in one pull request on a branch of its own, gets the
checks green and hands it back unmerged. The issue says the landing is the
owner's decision and rests on what only the owner has, so `/ship` hands it
back whatever the run was started with, and merges it only on an entry under
`## Owner decisions`. That hand-back is no failure: the row goes back marked
`OWNER`, which is what puts the question in the next interview or on the
conductor's list, and the issue gets the executor's words.

An entry with an open issue is one question already, so nothing more is filed
under it, a newer version included, and its pull requests stand under *Still
waiting*, but for one only a closed issue of the entry names. A closed issue
answers for the bumps it named: a pull request for one of them that is still
open is reported under *Needs a human*, even while another issue of the entry
is open. With none open, any bump no closed issue names, a later version or
another dependency the entry matches, goes to a new one. A preparation that
failed before it asked anything is reported too. Only an issue the
repository's owner opened counts. Nothing is prepared on a red `main`, whose
checks would not turn green.

The hold matches the title alone, and the list helper's fields reach no
body. A grouped bump's title names its group, not its members, and its
branch names no member either, so a held dependency is kept
out of every group in `dependabot.yml`, its own entry or an
`exclude-patterns` line, or else the group is held by its name. A match
on a word over-holds rather than under-holds: a version that happens to
spell a held name holds the pull request, which a person then lands.

## Never a push to its branch

A stale pull request, conflicting or behind where the ruleset wants it
current, is brought up to date by the comment `@dependabot rebase`, posted
once per head each night by `gh-pr-dependabot-rebase.sh`, whose body no
caller can change. A push would do it sooner and cost more: a commit by
anyone else ends the commit gate's stand-down, and then every commit in
the range owes the trailer and the form, Dependabot's included
(`docs/harness/working-rules.md`, *Pull requests*).

A night that resumes an earlier run keeps the heads it asked about; a
new night asks once more about a head still stale, since a rebase
Dependabot did not do one night it may do the next. A head asked about
waits for its rebase, and after six passes on which it is still the
listed head it is reported under *Needs a human* and stops counting as
waiting: a pull request Dependabot cannot rebase, such as one whose
`dependabot.yml` entry was deleted, would otherwise hold the night, and
the machine, to the cutoff.

A red head is rerun once, by `gh-pr-dependabot-rerun.sh`, before anything
else is concluded from it: a flaky check or a runner fault should cost a
rerun, not an issue and an executor. The helper tries every failed run, and
names at the end the ones it could not rerun; it used to end at the first,
often a cancelled duplicate, and the run that had failed was never reached
(blueprint-harness#1353). A cancelled run with no other of its workflow and
event beside it is rerun whole, as is a duplicate that holds a failed job,
whose check stays red. While any run of the head is unfinished the helper
reruns nothing, exit 5, and the night waits without counting a rerun: the
failed job may be in that run, and a head counted as rerun with its flake
never rerun went straight to a repair (blueprint-harness#1364). That wait
has no pass limit, as a pending head's has none: a run that never ends
holds either to the cutoff, and a limit would have to guess how long a
target's CI takes. Where no run of the head can be rerun, by
GitHub's own answer or because its red is another app's check, the head
counts as rerun, exit 4, and the next pass finds it red and repairs it: a
report there would stop it for good. A rerun that failed another way, a token
without the right or a dropped connection, counts as none and is tried again
as any failed write is (*Green is settled green*).

A failed check is read before the merge state, so a head that is both red
and conflicting is rerun first; a rebase gives a new head and new runs, and
nothing is learnt by asking for one before the rerun.

## A version waits three days

A release published by someone who took a package over is mostly found and
pulled within days, so a bump is neither merged, repaired, prepared for the
owner nor handed to the harness until its pull request is three days old: a
repair and a preparation run it on this machine. The version it names is at
least that old: Dependabot opens a new pull request for a newer one. A
rebase may bring a lock file newer versions of what that package itself
depends on, and their age is not read, a residual: a clock begun again at
each head would never let a bump land behind a `main` that moves daily.
GitHub gives that moment with the list, and no registry has to be asked for
each ecosystem. The night does not stay awake for a young bump that is
green, red, held or managed, which stands under *Still waiting* for a later
one; one whose checks, rebase or rerun are still going holds it as an older
one does. A security fix is not told from any other bump, so one that cannot
wait is the owner's to merge, and the report says so. Rebases and reruns are
not held back: neither lands the version nor runs it here.

## One cause, one repair

A head still red after its rerun is the bump's own failure only where
`main` is green: when the same checks fail on `main`'s head, or a `main
is red` issue is open, the pull request is reported under *Needs a human*
and nothing is repaired. One of its failed checks still running on
`main`, as after a merge, waits for the next pass, since it may yet fail
there. Otherwise it is red, one failed check or more passing on `main` or
never run there, as a gate that runs on a pull request alone never is. Red
pull requests that bump one dependency to one version are one cause:
`cause_of` reduces a title to that, without its commit prefix or its
directory, so eight directories of one digest bump are one repair and
not eight. A group's title names no dependency and no version, only its
count of updates, so its cause also takes the digest ending its branch,
which Dependabot changes with the group's update set: a later red
set of the same size is a new cause, not one repaired already.

The repair is an issue a cause and a `/ship --dispatched` executor an
issue. The issue is filed through `gh-issue-hand.sh` under the title
`Dependabot red: <cause>`, naming each pull request, its head and its
failed checks; the title is the marker, because the issue helpers list
titles and never bodies. It is what gives `/ship` its tag, its trailer
and its closing keyword, with no change to `/ship`.

**New causes that fail the same checks in the same directories of one
ecosystem are one issue**, `bundles` in `deps_run.py`. Three images pinned
in one Dockerfile, each red on the check that wants a second file's pin
moved with it, are one edit to the same two files, and as three issues
they would be three pull requests that conflict. The rollup says which
checks failed and never why, so the directory stands in for the reason:
two bumps of one manifest that break one check differently share an issue
too, and their separate repairs would have met in that manifest anyway.
The title names every cause, `;` between them, so each is still found by
its own name on a later night, and a title's length bounds how many one
issue takes. Only causes found red in one pass are joined: one found later
is an issue of its own, since an issue already filed may be under repair.

Before filing, the
night asks the ownership question of each pull request, and one that is
not wholly Dependabot's is reported and left out of the cause.

The executor is launched exactly as `/dispatch` launches a group of one
row, through the same commands: the row placed in a group of its own in
the earliest wave, as `Opus` and waiting on nobody; `git-worktree-fork.sh`;
`tasks move`; `launch`; and `dispatch_board.py run` as a child of the
night. A refusal at `launch` sends the group back, and a refusal anywhere
is reported with its line. The executor works on a branch of its own,
`fix/deps-<cause>-<issue>`, and lands through `/ship`'s usual review and
merge; it never pushes to the Dependabot branch. What reaches the issue,
the task list's row and the executor's prompt from a title or a check's
name is letters, digits and a few marks only: a title carries a package's
name, a package is anyone's to publish, and an executor reads all three.

On the executor's exit the night runs `result` and acts on the first
word of the decision it prints, as `/dispatch` step 2 does:

| Decision | The night |
|---|---|
| `merged-claimed` | `verify`; then `git pull --ff-only`, the containment read, `tasks done`, the worktree's removal and the branch's drop |
| `handed-back`, `stopped`, `crash-hand-back`, `crashed-before-launch` | `tasks back`, and once the row is back a comment on the issue giving the reason; the worktree stays |
| `yielded` | `tasks back`, which leaves the row ready, and no comment: nothing failed. The next `/dispatch` run goes on with it on its branch (`docs/commands/dispatch.md`, *When a held group yields*), since this night reads no other group's claims |
| `relaunch` | `run` again |
| `window` | `wait`, then `run` |
| `week`, `account` | Nothing: the row stays *In progress* and the night ends |

A merge `verify` could not read from GitHub is asked about again, and
once more before the report. A merge that `main` cannot be shown to hold
finishes nothing, and no other repair starts that night. The Dependabot
pull request is not closed by the night: once the repair is on `main`
the next pass asks Dependabot to rebase it, and Dependabot closes its own
when the rebase finds the bump already there. That needs no close helper.
It asks once a pull request: one red again on the head that rebase gave
is reported as repaired once and still red, since asking again would
cycle a rebase and a rerun to the cutoff, and one whose head the rebase
never moves is reported after six passes, as a stale head is.

**A cause is repaired once.** The key is the cause, not the head, since
the night's own rebase requests give a pull request a new head most
nights. A failed repair leaves its issue open, and a later night that
finds an open issue under the title reports the cause and starts nothing:
a migration an executor could not do is the owner's, not a nightly spend.
The one open issue a night does launch is one given to a `/dispatch` run
that never took it up (*Beside /dispatch*).
An issue closed as completed with a pull request of the cause still red is
a repair that landed, whoever made it: the night asks Dependabot once for
the rebase that closes the pull request, and one asked already, on this
night or an earlier one, is reported as repaired once and still red. One
closed as not planned or as a duplicate is the owner's no, with nothing
landed to rebase onto, and is reported as that. A newer version is a new
cause.
Only an issue the repository's owner opened counts as either: a title is
anyone's to type, so a stranger's issue under it stops no repair, stands for
none and hides none of the owner's, and the night files its own.

At most `--pairs` executors run at once. None starts after the cutoff or
the stop file, and one already running is left to finish, the report
waiting for its exit, for two hours at most: an executor that hangs must
not hold the machine awake for good, and the next night reads what it
left. A window's wait still pending at the night's end is ended, and its
repair resumes the next night. That night removes the stop file it finds in
the run it resumes: the file ended the night it was written for, and left
there it would refuse the relaunch. A stopped night that died before its
report is the same night when run again, so its stop file holds: it writes
the report, and the next night resumes the repair.

**What stands two nights is told.** *Needs a human* is a heading in a file
nobody opens. So each night, before its report, keeps under `stood` in its
state each pull request it leaves there that the last night to list anything
left there for the same reason. The harness's conductor, which orders
the repositories' nights, makes a question of each, once a head, at its next
wake. The chain's last line names them all, whether or not a conductor's run
is open, since the chain cannot tell.

The report puts a landed cause under *Repaired*, a failed one under
*Needs a human* with its reason, and one a usage limit cut short or a
`/dispatch` run was given under *Still waiting*; *Usage* gives the week's
figure, where a source for it is set, and each executor's tokens.

## Beside /dispatch

A night's run lives where `/dispatch`'s do, because the commands and
guards a repair reuses resolve that directory. So `dispatch_run.py`'s
`open_run` skips a run of kind `deps`: `/dispatch` never resumes a night
as a run of its own, and `start` beside one opens a new run.

**While a `/dispatch` run is open in the checkout, a red cause is given to
that run.** The night still merges, asks and reruns. For a red cause it
makes the checks it makes before any filing, files the issue, and stops
there: it places no row, forks no worktree, launches nothing and resumes
no earlier repair. The dispatcher places every open issue with no row
after each executor's exit, so the cause reaches the run through a step it
already takes, and the night writes no row. The night once filed nothing
here either, on the thought that a run is over by morning; under a
conductor one is open night after night, and a red pull request then
waited for days with nobody to repair it (blueprint-harness#971).

The report names the run and the issue under *Still waiting*, and the
night does not stay up for it: the run may take hours to reach the issue,
and the chain's next checkout would wait behind it. Where the night cannot
tell whether a run is open, it files and repairs nothing, since it could
not say whose the cause is. It asks again at each cause, and once more
after the filing, since a run can open after the night began. A night
that began beside a run launches nothing once that run has ended, because
it never read what earlier nights left running.

**One of them repairs it, never both.** The night's own record says the
issue was given, and the task list says whether anyone has it since:

| An open issue given away | The next night |
|---|---|
| A run is open, and nothing has taken it up | Gives it to that run |
| No run is open; no row, an unplaced one, or a ready one alone in its group | Launches it, moving the row that is there |
| No run is open; its row waits on something or shares its group | Leaves it to the next run |
| *In progress* | Leaves it to whoever has it |
| Waits on the owner, by its row or its label | Reports it under *Needs a human* |
| Any run moved it once, or a night began its repair | Reports it as already attempted |

A launch moves the row to *In progress* before an executor starts, and
`tasks move` refuses a group that is no longer in *Remaining*, so a run
that opens at that moment finds the row taken. An issue no night recorded
as given counts as attempted, as it did before: a lost record costs a
report line, not a second repair.

The dispatcher is the task list's only writer among what the run and the
night start, bar one: a repair already running when the run opened is still
read and ended, as its row is the night's, so its `tasks done` or `back`
writes the list beside the dispatcher. Each `tasks` action re-reads the
file as it writes, so neither undoes the other's earlier writes; only two
actions in the same moment can race.

A merge that moves `main` under dispatch's executors is what the owner's
hand merges did, and an executor whose branch the merge leaves conflicting
rebases at `/ship` step 6.

The night's state and the board's are one file: the board's commands
write the run's groups and the night writes its own notes, so each save
of the night reads the file afresh and replaces only its notes.

**A night ends what an earlier one left.** A repair a usage limit cut short, or
one whose night died, leaves its group open in that night's run, reported or
not. The next night asks `dispatch_board.py resume` of each such run before its
first pass and acts on each line as `/dispatch` does on its own: a result not
yet read is read; a claimed merge is verified and finished; a group to send
back is sent back, with its comment unless it yielded; a window is waited for
and a relaunch run. An executor still running is left alone, holds one of the
night's slots, and is read when it ends. A group moved and never launched is
sent back, not forked again. A week not yet reset ends the night as it ended
the last. A group held on the account the API refused is not asked about at
all: `resume` lifts that hold as the owner's word that the account is fixed,
which a scheduled night is not, so the night names the run, starts no repair,
and leaves the lift to the owner's own `resume`. A line the night cannot act
on, a worktree that is gone among them, is reported with the `tasks back` that
ends its row.

A repair the night could not resume, beside an open `/dispatch`, on a refused
account or because `resume` did not answer, is reported under *Still waiting*
and is not waited for: nothing this night does will move it, so waiting would
hold the machine, and the chain's next checkout, to the cutoff. A later
night that finds the account still refused lists the pull request under
*Needs a human* instead, since only the owner lifts that hold. One
exception: where `resume` did not answer a night run again, a merge its own
notes already hold as claimed is still verified.

## Power and the schedule

Nothing in a repository schedules the night; a Windows Task Scheduler task
does, set to wake the machine and to run while the owner is logged on, so
`gh`'s and `claude`'s stored credentials are there. Its action is
`deps_run.py chain <checkout>...`, one night a checkout, in order and past
a failure, the small repositories first. One at a time keeps the account
at `--pairs` executors, with no coordination between repositories; the
chain takes `--pairs` and hands it to each night.

The chain, and a night run alone, hold a system-required power request
from the preflight to the last pass. The owner's machine suspends 120 seconds
after a timer wake unless something asks otherwise, so without the request
the night would be cut two minutes in. When the request is released, a
machine nobody touched suspends again by that same timeout. On battery it is
let go under a floor (`docs/commands/dispatch.md`, *A machine that stays
awake*). From before
its first night to after its last, the chain keeps its pid and the moment
it wrote them in each checkout's `artifacts/dispatch/chain.json`: a night
records its own only after its preflight, or as it first waits there, so
a reader between two nights would otherwise find nothing holding the
machine. The night
never calls `system-sleep.sh`: it cannot tell an owner who sat down at
05:50 from an empty room as well as Windows can.

The night ends when a pass writes nothing and leaves nothing waiting or
running, at the cutoff, 06:00 local unless `--cutoff` says otherwise,
when `artifacts/dispatch/<run>/STOP` exists, or when an executor meets
the week's or the account's limit. A cutoff earlier than the start
means that time tomorrow. The cutoff and the stop file are read before
every write, so a merge is never started after either.

The chain works that moment out once, before its first night, and hands
it to each one as `--until`. A night given only a time of day and started
after it, as the second of a chain is when the first ran to the cutoff,
would read it as tomorrow's and merge through the owner's day; given the
moment, it reads nothing, writes its report and ends.

Before its first pass the night checks that `gh` is signed in and `claude`
starts. A failure is the whole report and exit 3, not a silent exit: a
scheduled task has no terminal to fail in. GitHub's hourly limit is no such
failure: the check it refuses is made again after the wait between two
passes until the limit resets, as a pass it refuses is, and only a limit that
outlasts the cutoff or the stop file is the report.

## The background task limit

The scheduler's night has no limit but its cutoff. One started by `/deps` is
a background task, and Claude Code may stop that at its `timeout`. The
runbook names twelve hours, and a headless session whose maximum nothing
raised gives two by the documentation (`docs/commands/dispatch.md`,
*Waking*). A night can need more than either: one started at 17:00 has
thirteen hours to a 06:00 cutoff, and then up to two more for an executor
still running.

**A stopped night is run again, not bounded to the limit.** The session
cannot tell which limit it has, and a night cut to two hours would leave
unmerged what a rebase or a check was about to make green. Running it again
costs one turn and loses nothing saved: the stopped run has no report, so
the next night resumes it, with the heads it asked about and the repairs it
started.

It is run again with `--until`, not `--cutoff`. Stopped just before 06:00
and run again just after, a night given the time of day would read it as
tomorrow's and merge through the owner's day, as a chain's second night
would. So the night prints `night <run> --until <moment>` before its
preflight, where a stopped task's output still holds it, and the session copies
the flag. Past that moment the night reads no pull request, ends what
repairs it can and writes the report step 3 reads.

Where the stop ended the task and not the script under it, the second night
refuses as still running, exit 1. That line is the reply: the first night
goes on and writes `report.md` in the run the line names.

## Grants

The command grants one shell line, `py -3.14
.claude/scripts/deps_run.py night`, and no `gh` at all: every read and
write of GitHub is a helper the script runs, each with a fixed field set
and a suite of its own, so nothing in a pull request's title or body
reaches a command line a grant auto-approves. It grants no `Edit`; the run
directory is the script's.

The grant stops at `night`, and `night` takes no checkout: its helpers
are the working directory's own. `chain` runs the `deps_run.py` of each
directory it is given, so a grant that reached it would auto-approve
another tree's code; it is the scheduler's line, and a session that wants
it asks.

The script runs the repair's commands itself, as children: the board's,
the worktree helpers, `issue_decisions.py comment` and `git pull`. None
is a line the session types, so the command grants none of them.

It denies every profile under `.claude/agents/`, because a night spawns
none, and `claude` as a shell command, because the only launcher of an
executor is the script's. The night never pushes to a Dependabot branch and
has no branch of its own; its `git push` deny went on 2026-12-06 with every
command's but the sweeps' (`docs/harness-boundaries.md`, *Sweep push denies
and chained commands*).
