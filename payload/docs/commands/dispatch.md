# /dispatch — the argument

This file holds why `/dispatch` is shaped the way it is; the runbook is
`.claude/commands/dispatch.md`, and it wins where they differ. Read this
when the command is disputed or edited, not when it runs. The design is
`docs/superpowers/specs/2026-11-01-dispatch-design.md`, cited below as the
spec; its values are its own and are not restated here.

## Sessions, not subagents

An executor has to take a PR to a merge: wait on CI, run the solution's
tests and spawn its own `branch-reviewer`. A subagent can do none of that,
for the three reasons the spec's §3 gives, so each executor is a headless
session, `claude -p`, running `/ship` unchanged but for the one token
`docs/commands/ship.md`'s *Dispatched: the one token /dispatch passes*
argues, and `--berserk` beside it on a flagged run.

The dispatcher itself is a session too, the one the owner started or, on a
conducted night, a conductor did (*The conducted token*), because two of its
jobs are judgement — the interview, which a conductor holds for it, and
placing a filed issue in a wave and a group by `docs/harness/task-list.md`'s
rules — and a script holds neither. What is
mechanical is a helper with its suite: `dispatch_board.py` for the task
list, `dispatch_run.py` behind the same command line for the run, and
`issue_decisions.py` for the issue bodies. Each prints a few lines, so a
night of wakes fits one context (spec §3).

## The dispatcher stays on main

Executors fork from `origin/main` and land onto it; the dispatcher's own
checkout is where it pulls each merge and checks that `main` holds it. A
checkout off `main`, dirty or ahead of `origin/main` would make that check
answer about the wrong tree, so step 0 refuses one before anything is asked,
as `/ship` step 0 refuses the last (spec §3). `git rev-parse
--path-format=absolute --git-dir --git-common-dir` printing one directory
twice is what tells the main
checkout from a linked worktree, the comparison `git-worktree-fork.sh` makes
from the checkout root, where the plain form is exact: the fork and the
removal helpers run only from there.

The executor never tears its own worktree down, because a session cannot
delete its working directory on Windows; the dispatcher removes it once the
merge is verified, and a removal the helper refuses is named in the report
(spec §6.2). It then drops the merged branch through `git-branch-drop.sh`,
which `/ship` under `--dispatched` leaves to it: the branch is checked out in
the worktree until the removal, so only the dispatcher can. A refusal is
reported and keeps the branch.

## One writer of the task list

From step 0 to the report the dispatcher is the list's only writer (spec
§4), but for a `/deps` night's repair already running when the run opened,
whose `tasks done` or `back` the night still writes
(`docs/commands/deps.md`, *Beside /dispatch*), for the unplaced row a
filing helper adds for an issue another session files, which the run places
(*Waking*), for the row a conductor's `tasks sync` moves to, or adds in,
*Remaining* once a `paused`, `tracking` or `question` label is lifted, which
the run launches (*Waking*), for the unplaced row it adds for a ready issue
filed beside the run, which the run places (*Waking*), and for the row it
deletes once the owner's answer to a conductor closed the issue. A night beside
the run
files each new red cause as a `Dependabot red: <cause>` issue and places no
row, so the run's own placing of rowless issues picks it up. Its row
depends on `none`: the night gave the cause to this run because it can be
tried without the owner, and the cautious `OWNER` would leave it to nobody.
A `Dependabot held: <entry>: <causes>` issue takes `none` too, though its text
gives the landing to the owner: what the run does first is prepare the pull
request that question is about (`docs/commands/deps.md`, *A held dependency is
a person's*).
That every write goes
through `dispatch_board.py tasks`, or a conducted night's `wake`, whose
release is `tasks lift`'s, never `Edit`, is this design's own
rule, taken when the plan was reviewed: the list lives outside the
checkout, so a file grant on it would be the one write this command holds
that no helper checks. Each `tasks` action re-reads the file at the moment
it writes, so another session's edit since the last read is kept, not
overwritten.

**What GitHub decides is a helper's; only the grouping is judgement.** Step
0 once rebuilt the whole list by the rules in a note at its top, deleting,
moving and adding rows by hand as well as re-cutting groups, and day
sessions wrote rows the same way: on 2026-11-11 a hand-written sync row with
a dash in its `#` cell stopped `board` on a target's list (#395). So `tasks
reconcile` now applies every rule GitHub's state decides outside *In
progress* — a closed issue's row deleted, a row moved by its labels, an open
issue with no row added unplaced — and `docs/harness/task-list.md` holds the
rules the note held. What is left, waves and groups, is written as a file:
the session writes the
whole regrouped list under the run, and `tasks rewrite` replaces the live list
with it only when the run was opened by `start`, the live list is still byte
for byte the copy `board --run` read, the text above the sections is
unchanged, the result parses into groups, *In progress* is exactly as it was,
and every issue's row is still in its section. A rebuild made from a stale
read is refused rather than merged, and is made again from a fresh `board`;
one that adds, drops or moves an issue's row is refused as `reconcile`'s
work. The interview's answers change the list by the same route, in the same
step, after `issue_decisions.py` has moved the row an `unblock` or a `close`
changed (spec §5).

**An exit 2 promises no more than that the helper refused.** The runbook says
only that, because a refusal can follow a write and no one sentence about
"nothing written" holds for every helper. `board --run` writes `tasks.read.md`
as soon as it has read the list, and the `bodies/` cache beside it, since the
list a board refuses is the one a rebuild must repair; `run` removes the
earlier session's files it would replace before its launch checks, then leaves
`<group>.refused.json`, which `result` reads; `wake` saves its usage reading to
`state.json` before it parses the list; and a `tasks` write refused after the
list changed leaves the list changed. What a refusal left is read from the
files, never assumed from the exit.

**In progress is never rebuilt.** At step 0 the run has moved nothing, so a
guard keyed to this run's groups would hold no row, and a rebuild could drop
or edit another session's, which the spec's §4 leaves alone. So the whole
section has to come through unchanged, whatever the run's state says: this
run's own rows change only through `move`, `done` and `back`, and a stale
row of another session's is named to the owner rather than deleted. The
cleanup of closed and merged rows, `tasks reconcile`'s, is therefore
*Remaining*, *Tracking* and *Paused* only, and `tasks sync`, which
`issue_decisions.py` runs after an interview's close, leaves an *In
progress* row too: the issue it closed may be one a day session is working.

**A list `board` refuses is still rebuilt from.** `board --run` keeps its
copy as soon as it has read the list, before it cuts a group, so a group
spanning two waves or two models, which it refuses, is re-cut by the same
rebuild rather than by a hand edit. That re-cut is written before `tasks
reconcile` runs, not after: each change `reconcile` makes is checked against
`board`'s parser, so on a list whose groups span it refuses at the first one,
and a later rewrite cannot bring its changes back, since `rewrite` refuses to
add, drop or move an issue's row (#399). A list that does not parse at all, a
malformed header or an *In progress* row naming two issues, still needs a
human: `tasks rewrite` parses the live list too, and *In progress* is never
rebuilt.

`--run` takes the run's name, as every other subcommand does, and is
resolved under `artifacts/dispatch/` to a run `start` opened; `board --run`
and every `tasks` action refuse any other, so neither creates a directory of
its own. A mistyped or path-shaped name is refused before anything is read
or written, so the copy and the issue bodies never land outside the run.
`done` and `back` touch only the rows this run's `move` recorded, never
another session's row that happens to carry the same group, and `done` only
once `verify` has passed.

`tasks place` adds a filed issue's row, its missing cells set to the
cautious value, `OWNER` among them, and records the issue in the run's
state for the report's *Filed overnight*. What the interview files or
closes reaches no `tasks place --run`, since the filing helper places a
filed issue's row and `issue_decisions.py` syncs a closed one's, so `filed`
records it in the same list: a close comment is a comment on an issue,
which the spec's *Filed overnight* counts.

`--dry-run` is the builder's flag the spec's §3 allows: it runs step 0's
checks and `board`, says what the rebuild would change and what would
launch, and writes nothing to the list or GitHub, so the owner can see a
night before starting one. It does not read a red `main`, so what it names is
what a green one would launch (*A red main*).

## Security alerts

An alert GitHub raises on `main` by a later push, a weekly scan or a new
query starts nothing by itself: `/ship` waits for its own pull request's scan
alone, and two `high` alerts stood on a target's `main` for two days until the
owner opened the Security page (blueprint-harness#1356). So step 0 runs
`security_alerts.py place` before it reads the issues, and what it files is
in the same night's list. The harness's conductor runs it at its `survey` too,
in each repository's own checkout; the two hold one lock, and an issue filed
minutes ago that GitHub does not list yet is remembered in
`artifacts/security/told.json`.

**One cause is one issue.** For code scanning a cause is one rule of one
scanner, for Dependabot one package of one ecosystem, since one bump ends all
its alerts. The issue is a `security` one at the highest severity among its
alerts, a rule with no security severity counting `error` as `medium` and the
rest as `low`, and it names each alert by its address and its place.

Each alert is judged by the first of these that fits it:

| What stands | What the read does |
|---|---|
| An open `security` issue of the owner's names it | Nothing |
| The last issue that named it closed as not planned or as a duplicate | Says `left`: dismissing an alert is the owner's |
| That issue closed as done, and no scan has judged the alert since | Says `waits`: the merge that closed it is still to be scanned |
| That issue closed as done, and a scan since shows the alert open | It came back |
| No issue names it | It is new |

What came back or is new goes, in one comment, on the cause's open issue: one
that names another of its alerts, holds the cause's line, or names the scanner
in its title and quotes the rule. With none open, an alert that came back
reopens its issue, which takes the new ones too, and new ones alone file one.

A scan since is one of `main`'s head, or one an hour after the close, since a
scan of an older commit can end after the merge; Dependabot gives no such
time, so an hour alone stands for it. Only the owner's texts count, because
anyone may write an alert's address in a public issue and so hide it.

**An alert's text is data.** `gh-security-alerts.sh` drops the message, the
description and the advisory's number, which leads to how the flaw is used, so
none reaches a session or an issue. A rule, a package
and a path are repeated only where they have a name's shape, with no space,
and are a digest otherwise. What is written goes to a helper on stdin; of an
alert, only a rule or package so checked reaches a command line, in the title
`gh-issue-create.sh` hands to `gh`. The issue says nothing of how a finding
could be used, and asks the same of the pull request until the fix lands.

**A false finding is stopped at its cause**, in the code or by a filter with
its reason and a gate in its place, as the issue says. No helper dismisses an
alert: that is the owner's, asked once for the whole cause.

**What cannot be read is never clean.** A scan the token may not read, or
that did not answer, prints `unread`, and exits 3; a public repository with no
code scanning, and one with Dependabot's alerts turned off, print `no scan` on
every read. Two lines are said once a checkout, since only the owner can
change either: a private repository with no code scanning, a paid setting
there, and secret scanning, which the nights' token may not read. That line
names the permission and asks for nothing. Where secret scanning does read,
its count alone is said, and no issue is filed: a public one would point at a
secret nobody has revoked.

The first line counts what is open in each scan. `report` prints it, and
every line but a `tracked` one, under **Left in the backlog**, or says that
the night read no alerts.

## Low batches

A low that shares no file with another used to be a group of one, so it took
a session, a review and a CI run to itself. Backend's run 20261207-075336 cut
four that way in one wave on one model, and the harness's 20261205-190005 cut
two lows on `deps_run.py` apart, which then could not even run at once
(blueprint-harness#885). So `docs/harness/task-list.md` lets lows share a
group on severity alone, and `board` names the ones a rebuild still cut
apart, before anything launches. It names them and joins none: size and what
a change contract admits are readings of the issue, which no helper makes.

**One stuck issue does not hold the others.** The result has one `outcome`
for the group, so a hand-back over one low would return up to five finished
ones. The executor therefore leaves that issue out and merges the rest, and
nothing in the result's shape changes: `issues` is still the whole tag,
`verify` reads the merge and not what it closed, and `tasks done` ends every
row of the group. The issue left out is then open with no row, which is what
step 2 places after every exit. `tasks place` marks an issue a merged group of
the run held as `tasks back` marks a returned one, `OWNER` and, on a flagged
run, `sent back under --berserk` (*The berserk token*), whatever the caller's
cell says, or a later `wake` would launch it into the same obstacle; only an
issue a part of landed is placed as its cells say (*An issue landed in parts*).
It does not record it as filed, so *Needs a human* names it as left open by that
merge, and `decisions` carries the reason to its *Merged* line.

The dispatcher marks the batch by opening its task `low batch:`, because the
executor's tag holds numbers and no labels. An ordinary group is not marked
and hands back whole: its issues share files or one argument, so half of it
is seldom a change worth landing, and its worktree is what a resume needs.

What the rule does not cover is a stop. A red check `/ship` step 6 does not
repair, or a refused push, ends the batch as it ends any group, finished
issues included, and a batch claims every file its rows name, so fewer groups
are free beside it. Both grow with its size, which is why it has a ceiling.

## The low findings batch

A pull request's leftover lows are items of one issue per repository, `Low
findings batch`, which `gh-issue-batch.sh` fills (`docs/commands/ship.md`,
*Step 5: the local review*). It is not the *low batch* above, a group of
several low issues, though both exist for one reason: an executor, its
worktree, review, CI and merge are too much for a few lines. Placed like any
low, the issue would have launched at the first free pair with its first item
in it, and saved nothing (blueprint-harness#1150).

So `board` and `wake` hold a group of that issue alone until it has five open
items, or one added three days ago, or no other group in *Remaining* is ready;
the last because an executor with nothing else to do costs the night nothing.
Five and three are the owner's choice, not a measurement. Another small batch
is no other work, or two would hold each other. The items and their days are
read from the issue's text, where the helper ends each item `(added
<yyyy-mm-dd>)`; an open item with no day, written by hand or before the helper
dated them, counts as old, so no batch waits unseen. A batch whose text cannot
be read is held as a small one is. A resumed or approved group is never held,
its work being done.

Ready means ready, not free: a ready group that waits for a pair or for another
group's paths is the work a batch must not go ahead of. A batch held this way
is launched by a later wake of the same night, or left in the backlog with the
reason, which `board`, the report and `held_back` all name.

The batch takes a group of its own. `board` leaves it out of the `low batch`
line, and a group that holds any other issue is not held, since that issue is
ready work. Its executor ticks and closes it (`docs/commands/ship.md`,
*Draining the low findings batch*). An item another pull request added
meanwhile leaves it open, a part landed, and the rest is held as any small
batch is.

**A larger batch lands in parts of at most 15 items**, `BATCH_PART`, or the
`batch_part` of `.harness/config.json`, each a pull request and a session of
its own (`docs/commands/ship.md`, *Draining the low findings batch*). The group
claims the files of its next part and not the whole batch's: blueprint-backend's
batch named nearly the whole tree, so it held back every other group while it
ran (blueprint-harness#1767). `part_text` cuts the issue's text to what
`dispatch_board.py batch` will print, by the same function, wherever a claim is
read from it, and what a running group launched on it keeps
(*Ready and free*). The files its conflicts cell names claim nothing
while the part names one, since that cell was written of the whole batch or of
an earlier part; its *Task* cell still claims, as a yield's `needs` is written
there, so a rest's names no file. A path outside the part asks `held`, as any
does.

The task list counts the open items at the end of the row's *Task* cell. `tasks
reconcile`, `sync` and a run-less `place` write the count from the issue, so
between them the cell may be behind; `board` and `wake` read the issue.

## An issue landed in parts

An issue can be too large for one pull request, so its executor merges a first
part and leaves it open. Its rest met no obstacle and is often possible only
now that the part is on `main`, but it was marked `OWNER` as an issue a low
batch left out is. Backend's run 20261208-202554 stopped three issues that way,
with those waiting on them, and none needed a decision (blueprint-harness#955).

**The executor says which of the two it is**, in the result's `decisions`:
`#<n> part landed: <what landed>; left: <what is left>`, or `#<n> left open:
<why>`. A rest that needs a human is the second, whatever landed. It is a line
there and not a key of the result for the reason a sync's hold is one
(`docs/commands/ship.md`, *A sync pull request is reviewed once, for this
target*): a dispatcher that does not know a key relaunches the result.

`tasks done` prints the first as a `part landed #<n>` line, and the dispatcher
places the row by what is left and what that depends on. `result` does not print
it, since a night resumed after that read never runs it again for the group. A
session that ends between `tasks done` and `tasks place` still loses the line,
and the resumed one places the row from the issue alone. `tasks place` then
keeps the cells it is given, so a later `wake` of the same night takes the row
once it is ready and its files are free. The merged group claims no file while
the rest runs, though both hold the issue. The dispatcher also comments what is
left on the issue, since the next executor starts from the issue and `/ship`
holds no grant to comment there.

**The description names every issue of the group either way.** `verify` reads
the merge and not what it closed, so a body that closed nothing merged green
and left its issue open with its row ended (blueprint-harness#1003). The
helpers that publish a description now refuse one that neither closes each
issue of the group nor names it `Refs #<n>` or `Part of #<n>`, a low batch's
issue left out included (`.github/closure-gate/README.md`, *A dispatched
executor's group*).

**The row waits on the owner all the same** in four cases, the cautious side of
each:

- the last group of the run to merge with the issue names no part of it in its
  result, or names it as left open too, and the issue holds no answer the run
  had not read by that merge;
- the result of that last merge was lost, or kept no such line, and the merge
  read from GitHub (*Waking*), so nothing says what landed, with no such answer
  either;
- the cell the dispatcher gave is missing or holds `OWNER`, until a decision the
  merged group did not have is recorded (*The conducted token*);
- a part left no less to do than there was before it, or `PARTS_A_NIGHT` merges
  of the run, six, have left the issue open. Where the issue is a checklist, a
  part that ticked an item left less, and a part of a `Low findings batch` that
  ticked none did not. Otherwise the words of each `left:` are counted against
  the part before: `/ship` ticks no checklist but a batch.

The first two ask once. A later part with a record says what is left, and an
answer says that the rest goes on, so neither leaves the earlier merge anything
to ask: backend's run 20261227-160903 asked about one merge again after both
(blueprint-harness#1727). `tasks place` reads the issue for that answer, and one
it cannot read leaves the row waiting. A record the reader cannot match is
stopped where it is written (*A turn ended with no result*).

The last is what keeps an issue from going round for ever, with the rule that a
part which merges nothing is a hand-back and goes `tasks back`. It judges
progress before a count: a fixed three held a chain's root for the owner on
2026-12-10 when its fourth part, which waited on nothing, was all that stood
before 43 open issues (blueprint-harness#1083). A checklist's part is judged by
its ticks because its rest is told in more words the closer it is read: a batch
whose open items fell from 98 to 71 to 53 was held twice (blueprint-harness#1731).
The ticks are counted from the group's move to the placement of the rest, so an
item filed meanwhile takes nothing from the part; where either count is missing,
the words judge it. A rest that stops shrinking is
going round; six merges is a ceiling past which an issue's scope is worth a
look however each part read. Both are choices and not measurements. It counts
one run, so a later night starts again. `tasks place` prints the first two and
the last as `#<n> waits on the owner: <why>`, and on a conducted night keeps
the why in `state.json`'s `held`, by issue, where the conductor's `wake` reads
it while the night runs: the row's `OWNER` reaches the conductor otherwise only
with the survey after the night ends.

The *Merged* line of each part carries what landed and what is left, uncut where
another decision is cut at 200 characters, up to 600 for each. An issue at the
limit is under *Needs a human* with that reason, which its entry in
`result.json`'s `questions` opens with.

## A long issue split

*An issue landed in parts* lands them one after another, in one group. In
`speed` (*The mode*) the wall clock is what counts, so a long issue is split
before it launches into parts that run side by side, where its text allows
(blueprint-harness#1306). In `economy` it stays one group: each part costs a
session, a review and a CI run of its own.

**Each part is an issue of its own**, filed by `tasks split`, with a row and a
group, and says which issue it is part of. The list, a hand-back, a yield, an
approval and a merge's check all know work by its issue's number, so several
groups on one number would each be taken for another. The parts' pull requests
close their own issues and name the split one with `Refs`; its row waits for
them all in *Depends on*, so what waited on it still does, and its weight is
theirs.

**It closes with the last part.** Once a run merged every part and GitHub shows
each closed, `wake` prints `parts landed #<n>` and launches nothing for it, and
the dispatcher closes it as completed. A part that itself left a rest is still
open, so the issue is too. Where a part was closed any other way, by hand or as
not planned, nothing says the work was done: the row is ready and an executor
looks at what is left.

**`wake` names the issue and the dispatcher splits it.** Where the parts lie is
a reading of the text, which no helper makes. A `long <g>:` line names a group
about to launch that is one issue of four paths or more and 400 words or more, a
fifth of the 322 issues this repository's nights had read by 2026-12-24; both
are choices. A group whose work is on a branch already, a `Low findings batch`,
a part, and an issue split before are never named. A group whose text gives no
such parts launches whole in the same wake, so it is asked about once. One whose
split was refused with nothing filed is named again by the next `wake`, and
launches whole there.

**`tasks split` holds the parts to the text.** It refuses, with nothing filed, a
part whose path the issue does not name, a path of the issue no part holds, and
two parts `clashes` calls a sure clash, which would run one after the other. An
issue that names no path cannot be split. It also refuses in `economy`, on a row
that is not ready without `--berserk`, on one that shares its group and on a
part's text that records an owner's decision, which would free a row no owner
answered for. What is filed is kept in `state.json`'s `splits` as it is filed,
so a split GitHub cut short goes on where it stopped, in a later night and in
either mode too: the part whose filing got no answer is looked for by its title
first. Until the parts have their rows, `wake` prints `split cut short: #<n>`
and holds the issue, which launched whole would do the work of the parts filed.
A `launch:` line printed before the split was tried does not get round that:
`tasks move` refuses the group with the same words, and it stays in *Remaining*.
An issue held so is not ready, so the same `wake` can end on `end: drained`: the
dispatcher runs the split again and wakes again first, or the night would end
with parts still to launch. It tries once an exit, since a split GitHub keeps
refusing would otherwise turn the two into a loop. A first split refused may
have filed a part, and `launch` does not read `splits`, so the dispatcher wakes
again there too, and launches the issue whole only where that `wake` names it.

A group whose conflicts cell named the issue for more than a file is named in
each part's cell, so it keeps off them as it did.

Nothing running is stopped, and a turn back to `economy` leaves the parts as
they are, held apart by that mode's rule. Each part takes the review, the checks
and the merge gates of any group, and the split issue's model.

## When a session goes on to another part

A session that has merged a part may start the next one itself, which saves
the reading a new session repeats. It then keeps its files, so the ready
groups behind it wait for every part: on 2026-12-22 one group of a backend
night held seven that way, its third part still in CI 3 h 43 min after the
launch, beside an idle pair (blueprint-harness#1269).

A `Low findings batch` is the exception: each part takes a fresh session
(`docs/commands/ship.md`, *Draining the low findings batch*).

**So it asks first**, with the part merged and nothing uncommitted:
`dispatch_board.py held <group> <path>... --part <run-dir>`, the paths being
those the next part touches. It is a form of `held` because it asks the same
question about the same claims, and so needs no grant of its own. It answers:

- `yield: <groups>`, exit 1, where a ready group overlaps those paths and no
  other claim, a running group's or an *In progress* row's: this session is all
  that keeps it waiting. The session writes `part landed` and ends.
- `<group> holds <path>`, exit 1, where another group took a path meanwhile.
  The session ends the same way, since the claim it gave up is not its to take
  back.
- `go on`, exit 0, where neither holds. It also covers a group that waited only
  for the merged part's files: the narrower claim frees that one by itself.
- a refusal, exit 2, where the part is not merged, something is uncommitted, or
  a read failed. The session ends as on a yield, which costs a new session and
  never two pull requests that collide.

The helper reads the run in the main checkout and writes nothing there, since
only the dispatcher writes a run.

**The claim narrows as it goes on.** The answer leaves `artifacts/pr/part.json`
in the executor's worktree: the paths, the merged head and the digest of the
merged pull request's body. From then on the group claims those paths, what the
worktree has changed or holds uncommitted since that head, and the Touch set
once `/pr` writes another body. What its issues' texts, its rows' tasks and the
merged part named, it holds no more; a group or an issue its conflicts cell
names is still kept apart. `wake`, `board` and `held` all read the record,
which finds the group after it leaves the branch its launch recorded. A record
out of shape narrows nothing. A `watch` beside a free pair ends on
`narrowed: <group>`, so what the merged part let go launches then and not at
the next exit.

**The next `wake` orders the rest by the rule it has**, *Ready and free*'s: what
unblocks the most goes first. On equal weight, the rest and the groups it
overlaps go by how long each has waited, whatever their waves, from the first
wake that left it ready and unlaunched (`waiting` in `state.json`). A rest just
placed has waited least, so it is not first for being half done.

**A rest passed over twice goes next**, before the heaviest, so it is not behind
for ever either. It is passed over when a wake launches another group while the
rest was ready and free to launch alone; one a running group holds only waits,
and is not counted (`passed_over`, by issue). Once it is due, a group that
overlaps it does not launch round it while a group of the run still holds its
files. Behind another session's row it reserves nothing, since no wake can say
when that ends. The two is a choice and not a measurement.

**What a yield costs is a new session.** Over 192 executor sessions of the 40
latest runs of four repositories, read on 2026-12-23, the median one took 8.3
minutes and 14 turns to its first edit: 112 thousand tokens of new input, 1.3
million read from cache and 14 thousand written. That is paid once for each
yielded part, against the hour or more a part takes with a ready group behind
it.

## When a held group yields

An executor that needs a path another group holds used to wait for it. On
2026-12-23 a backend group with its code finished looped on `held` once a minute
for up to 115 minutes, kept its seat for all of it, and read as a hung executor
(blueprint-harness#1292).

**So it ends its session.** It commits what needs no held path on its branch and
writes `handed-back` with a `waits for <holder>: <path>, …` line in `decisions`,
a line and not an outcome of its own for the reason a part is one: a dispatcher
from before this rule reads a plain hand-back. `result` prints `yielded`, a
status that holds no seat, so the `wake` that follows its exit gives the seat to
other work. The line is taken only from a group whose worktree is on its
recorded branch and that nobody stopped; any other stays a hand-back. So does a
session that left the owner a script, and one launched on an approved pull
request, whose one yes was for that launch (*An approved pull request*). Each
path has to read as a path, since the next session's prompt carries it.

**Its row goes back ready, with nothing asked of anyone.** `tasks back` adds
`; needs <paths>` to the *Task* cell of the group's first row, which claims them
in *Remaining* and again in *In progress*, where another executor's `held` reads
them before the group has touched one. The holder is not in the row: a group a
row names keeps the two apart for as long as it runs, and the claim may clear
sooner, on its next part. It is in `state.json`, as `waits`.

**The next `wake` that finds the claim clear launches it first**, on the same
branch and worktree, printing `yielded <g>: goes on in <worktree> on <branch>`.
Until then it claims, beside its texts, the paths it waits for and what its
branch has changed, and keeps what overlaps it from launching round it, as a
rest that is due does (*When a session goes on to another part*): it is behind
this run's groups alone, so it holds nothing open past them. It keeps no *In
progress* row, so `held` never names it and two groups cannot wait on each
other. `launch` reads the yield from the runs' `state.json` itself and refuses
another worktree, since a fresh fork would leave the work behind. The prompt
says what was waited for and has the session rebase first, onto the commits it
waited for. The last launch of the issues is what counts, so any launch spends
the yield, a later night takes one up as the same night does, and a worktree
somebody removed leaves a group that launches as a new one. One whose group was
cut otherwise prints `yield held <worktree>: <why>`.

**Three in a row are the most.** A fourth is a hand-back: a claim that never
clears for it, or a line naming a holder that holds nothing, would otherwise go
round all night. The number is a choice and not a measurement.

What a yield costs is a new session's reading, which the section above measures.
A `/deps` night sends a repair that yields back the same way and leaves it to
the next `/dispatch` (`docs/commands/deps.md`, *One cause, one
repair*).

## A session the network ended

`/ship` step 6 waits up to an hour while GitHub's reads go unanswered, and past
it hands back with a `reason` opening `network:` (`docs/commands/ship.md`, *Step
6: the network*). As a plain hand-back it asked the owner about a pull request
that nothing was wrong with, and no night took it up until they answered
(blueprint-harness#1307). So `result` reads it as a yield that waits on the
network and on no group: `yielded`, `waits on the network`, its row back ready
with nothing added to its *Task* cell, and the next `wake` that can read GitHub
launches it on its own branch. Every condition and bound of a yield holds, the
three in a row included, and an approved launch's hand-back stays the owner's,
its one yes being spent. A sync holds no row, so its hand-back is recorded as
waiting on no issue: the next look takes it again, within the two retakes a
night allows.

## A session the runner ended

`/ship` step 6 reruns a check that failed for the runner or the network, twice a
head, and past that hands back with a `reason` opening `runner:`
(`docs/commands/ship.md`, *Step 6: the runner*). `result` reads that as a yield
too, `waits on the runner for PR #<n>`: nothing is asked of the owner and the
row goes back ready (blueprint-harness#1382).

**It does not go on at the next `wake`, as the network's does.** Its head has no
rerun left, so a launch at once would read the same red and spend one of its
three yields. `wake` and `board` hold it as `not ready: waits on the runner …`
for half an hour, and then until one of two things is so: `origin/main` holds a
commit its branch lacks, so that the rebase its prompt asks for gives it a new
head with reruns of its own, or `pr-checks.sh` no longer reads its checks as
red, since somebody reran them. In a repository where nothing else merges it
therefore waits for the next merge or for that rerun. Held so, it claims
nothing, since nobody can say how long a runner stays broken, but for the half
hour of one that is ready to merge (*Ready to merge*).

**Where the cause has an issue of its own, it waits on that issue.** `/ship`'s
line names one it filed or found for a step that failed three times in a day,
and `wake` holds the group as `waits on the runner for PR #<n> and its cause,
#<m>` until that issue closes, however `main` moves, since a new head would meet
the same cause. Checks no longer red free it, and the group that holds the
issue itself does not wait for it. A line that names none waits as above.

Every other condition and bound of a yield holds, the three in a row included,
after which it is a hand-back: a runner that failed three launches of one group
is somebody's to look at. A sync's is recorded as the network's is, waiting on
no issue.

## A session a red main held

A group whose review had ended and whose checks were green met an open `main is
red` issue at `/ship` step 6, stopped, and waited for an answer nobody owed it
(blueprint-harness#1405). So under `--dispatched` that is a hand-back whose
`reason` is `main-red-open.sh`'s own lines, `main is red: #<n> <url>`, and
`result` reads it as a yield, `waits on the red main, #<n>`: nothing is asked of
the owner and the row goes back ready (blueprint-harness#1429).

**It waits on each issue the lines name, however long that takes.** `wake` and
`board` hold it as `not ready: waits on the red main, #<n>, until it closes`,
and the first `wake` past the last close launches it on its own branch, by which
time a later red is that `wake`'s own read to hold it on (*A red main*). A
night's `watch` ends on the close, a pair free or not (*A red main*), and a
night that ended first leaves it to the next. Held so, it claims nothing,
unless it is ready to merge, and then never against the fix of the red (*Ready
to merge*).

**The answer to a red never waits for it.** A result naming an issue of its own
group is a plain hand-back: two fixes that each met the other's issue would wait
on one another for good.

Every other condition and bound of a yield holds. An approved launch's hand-back
stays the owner's, its one yes being spent, and a fourth yield in a row is a
hand-back, whatever each was for. A sync's is recorded as waiting on those
issues, so it is taken again once they close.

## Ready to merge

A group whose review had ended, and which waited only for `main`, was held again
once `main` was green, since by then another group had its files
(blueprint-harness#1712). Its merge takes minutes and no edit, while the other's
work takes hours, so it no longer waits for anybody's files.

**A group is ready to merge** when the last launch of its issues left a pull
request whose review ended, and its worktree is still at the head that round
read. `result` keeps that head as the group's `reviewed`, from `review_end`,
`rounds` and the `reviewed <oid>` line, or from a green launch, which runs no
round. Its session then ended over the red `main`, the runner or the network, or
its checks have turned green (*A stop for a check alone*), or the owner approved
that head. One that yielded over files has edits to make, one whose review did
not end has a round to run, and neither is ready: both wait as any yield does.

**It is launched first at the `wake` after its wait ends, whatever files another
group holds.** A rebase that meets another group's merge is its own session's to
resolve, and any new head has its recheck there. It still takes a free pair.

**Nothing new starts on its files while it waits**: `wake` holds such a group as
`<g> goes next, it is ready to merge`. That holds for a red `main` until its
issue closes, and for the runner only for the timed half hour, or a runner that
stays broken would stop the night. The fix of a red `main` is never held so. Nor
does a group keep files where they are not known, or where its row waits on
something else too, or where with nothing running the night would end over them.

**`wake` and `board` say it**, as `ready to merge: waits on the red main, #<n>,
until it closes`, and the viewer shows the same.

**It goes before a sync.** `sync-ready` and `sync-launch` refuse with `<g> is
ready to merge and goes before a sync` while the next `wake` could launch it,
since a sync first would hold a finished merge for its own review and checks.
Launched before the sync, such a group merges before it too (*Beside a sync*).
They read GitHub for it only where a record says a review ended, and pass over a
group whose launch this run refused, which would hold the sync all night. No
pair is kept free for the sync while that merge runs, so other groups may
overtake it, as *Sync pull requests* already accepts.

## An answered stop goes on red

A lint job was cancelled at its limit while it downloaded its tools, and the
pull request stood ten hours: each answer to go on lifted the mark, `launch`
refused a red head, and the mark came back. A rerun would have run the old
workflow, and only the group's own session takes `main` in
(blueprint-harness#1424). So where a stop for a check alone (below) has a
decision newer than it, and the check is red still, `wake`, `board` and
`launch` ask `pr-checks.sh <n> --whose`, which reruns nothing, and the group
goes on where one of three holds:

- **`main` changed a workflow since**: a commit the head lacks changes a
  workflow file a red run came from, called ones of the repository included,
  whoever broke the check;
- **the runner failed it**: every red job ended at a step of the runner's or
  was the head's first cut at its time limit, by
  the rule `/ship`'s own reruns take (`docs/commands/ship.md`, *Step 6: the
  runner*), and `main` holds a commit the head lacks, or the rebase would leave
  the same head with the same red. A hand-back opening `runner:` past its
  yields is such a stop too;
- **the answer says to repair it**: the newest answer, and not its question,
  holds the word `repair` in a sentence with no negation in it. A check the
  change itself broke goes on by nothing else, and an answer that does not say
  it plainly launches nothing.

`wake` prints `red <g>: PR #<p> …` with which it was. The launcher's
`(answered: …)` clause sends the session to step 6's rebase helper first, which
takes `main` in, then to a review of what changed and on by `/ship`. It lifts no
gate, so a path only the owner approves is no bar here as it is to a green one:
the session reviews what it lands, as any launch does. A decision marked
`(holds)`, a head that moved and a worktree that is not clean refuse it as they
do a green one.

A stop kept before its record held the decisions its issues had then cannot say
which answer is newer. There, and nowhere else, a decision dated on or after the
day the stopped session was launched counts as new, and one of an earlier day
does not; the count a loop is told with goes by the same rule. Such a stop
otherwise saw no answer at all and never went on (blueprint-harness#1450).

**An answer that changes nothing is told as a loop, and nobody is asked
again.** An answered group none of the three sends on is held as `not ready:
loops: answered <n> times, still <why>`, its row unmarked, until a newer answer
or a change on `main` sends it on. In a conducted night `tasks back` does the
same with any group that comes back for the reason it came back for before,
with an answer recorded between: the same words but for a commit, a run's
number or a time, or a check's stop at the head it stopped at then. An answer
newer than that return frees it, unless it is marked `(holds)`, and a return
whose newest answer holds is marked for the owner. A hand-back with a script for
the owner is marked as ever. `wake` keeps each in the state's `loops`, which the
conductor's `wake` tells once (`/conduct`). A night with no conductor marks a
return as ever, since nobody would hear of the loop.

## A stop for a check alone

`/ship` step 6 stops on a red check, or one it could not read, and that stop
marked the row `OWNER` like any other. On 2026-12-23 a pull request with a
clean review stood on one check that could not reach Maven Central. The check
passed on a rerun, and the owner was then asked twice to approve a merge
nothing was wrong with (blueprint-harness#1314). So a stop the checks alone
made says so, and the next `wake` that finds them green goes on with it.

**Two lines of the result say it.** `reason` opens `checks: `, and `decisions`
holds `reviewed <oid>`, the head the last round read: lines and no new keys,
for the reason a part is one. `result` keeps both as the group's `checks_stop`,
only where the review ended `clean` after at least one round. A session that
merged a part and was stopped on the next works on another branch than it was
launched on, so `result` also records the branch of the pull request the stop
names as the group's, or `green` and `red` would look for it on the first
part's (blueprint-harness#1898). It takes that branch only where GitHub shows
the pull request is from it and its body names every issue of the group, as
`verify` asks (*A group merged in two pull requests*); a read that fails keeps
the launch's branch, and the stop waits on the owner. A review at its ceiling,
a red `main`, the merge-time guard and a stop by `stop-group` leave none. The
row is still marked, since a check that stays red does wait on somebody.

**`wake` and `board` print `green <g>: …`** where all of this holds, and `board`
otherwise says `green held <worktree>: <why>`:

- the stop is the last launch of exactly the group's issues, in any run;
- its worktree is on its branch, clean, and at the reviewed head;
- the pull request changes no path only the owner approves: the harness, CI,
  what a session loads, a guard or a ruleset, the list a conductor's `automerge`
  setting goes by;
- the issue's newest `## Owner decisions` entry is not marked `(holds)`;
- the pull request is open at that head, and `pr-checks.sh` exits 0 on it;
- the group is ready once the mark `tasks back` made is lifted. A row edited
  since keeps the edit, and a mark it had before the launch stands.

`launch` takes no flag for it. It reads all of this again, refuses a group in
that worktree that is neither green nor sent on red (*An answered stop goes on
red*), and refuses another worktree while it is either, since a fresh fork
would leave the work behind.

**The session goes on at the merge gates.** The launcher's `(checks green: …)`
clause names the pull request and the reviewed head, so `/ship` runs no round
on a head it has read, and every gate of step 6 holds, the review of any later
head among them. The launcher refuses a task text that carries the clause. A
merge with no round counts as reviewed only where GitHub shows that pull
request merged at that head.

**One such launch a stop.** A green group stopped again from it waits on the
owner: a required check missing from the list, which `pr-checks.sh` cannot see,
would otherwise launch a session at every wake. Nor does an approved launch
leave a `checks_stop`, the owner's one yes being for that launch.

## A group merged in two pull requests

A task cell may ask for a follow-up pull request once the first is green, and
`/ship` allows one, but `verify` read the result's one `pr` against the one
branch the group recorded. Backend's group K2 merged its first pull request
from that branch and its follow-up from a new one, both green, and ended
`stopped` with `merge not verified`; the issue meant for its own next pull
request then waited on the owner (blueprint-harness#1089).

So the result names each pull request the group merged, as a
`merged #<n> from <branch>` line of `decisions`, a line and not a key for the
reason a part is one; `pr` and `merge_oid` stay the last merge's. `verify`
reads every one as it read the one: merged into `main`, from that branch, with
`pr`'s merge at `merge_oid`. `pr` takes the branch its line names, or the
recorded one where none does. A branch the group did not record is taken only
where the pull request's body names every issue of the group as a bare `#<n>`,
as `Closes #<n>` and `Refs #<n>` do, which the helpers that publish a dispatched
description already ask of it (*An issue landed in parts*). The closure gate
reads more spellings than that; `verify` knows no repository name to read them
by. A body that leaves one out is another change, and the group stops as an
unmerged one does. A merge named from two branches, or from a name that is not
a branch, stops it too, and so do lines that name no merge from the recorded
branch: a follow-up adds to the group's own merge and never stands for it.
`verify` cannot tell whether the new branch was forked during the run: the
body is the claim it can check.

An issue the group leaves open for its next pull request is a part of it, so
the result says `#<n> part landed`, and its rest is placed as any part's is
(*An issue landed in parts*).

## The interview

Every issue waiting on a human is asked about before the night, because
nobody answers at night and an executor that would have asked hands back
instead (spec §5, §7). The list of who is asked is the spec's §5, less its
row that edits `.claude/` (*Ready and free*), and a stranger's row, which
this file adds below; `OWNER` in *Depends on* is how step 0 records it
once, so the helper's ready test never has to judge a wait written in
prose. The test reads `OWNER` in *Depends on* alone: the *Task* cell is
often the issue's title, which may name the word, and reading it there held
a ready row as a question nobody had asked (blueprint-harness#1098). Words may
follow `OWNER` after a `;`, and are kept for the reader and never judged. An
issue labelled `agent-skip` waits on a human whatever its cell says, and an
answer recorded on it frees nothing: the label says that no agent takes it.

One question per message, each answerable in a line, so an answer is never
spread across several decisions. Each is recorded the moment it is given,
so a cut-short interview loses nothing: the question and the answer go to
files under the run first, and `issue_decisions.py record` appends them to
the issue's `## Owner decisions`, in English whatever `--lang` is, and
refuses any other shape. The files keep the owner's words out of a shell
line. `record` and `close` take the run's name, as every other helper does,
resolve it under their own checkout's `artifacts/dispatch/` to a run `start`
opened, and read only files under that run, because what they read is
posted to a public issue. What they post is the text they checked, handed
to `gh` on stdin: a path `gh` reopened could name another file by then.
*skip* records nothing; *stop* starts the night with what was
answered. `<run>/interview.md` names each issue as it is finished, so a
resumed run asks nothing twice.

The issue's text is read through `gh-issue-text.sh` and quoted as data,
because an issue body is text anyone can write and the dispatcher acts on
the answers. A decision that surfaces during the night goes in the report,
never into a second interview (spec §5).

A stranger's issue gets a row, so it is seen, and that row never launches:
`docs/harness-boundaries.md`, *Headless dispatched sessions*, argues the gate.
It is the interview's because only the owner can take the work on, and no
answer lifts it, since an answer attaches to an issue whose author can rewrite
it afterwards. So the owner files the work as their own, in their own words,
and closes the original; on a `--berserk` run, which asks nothing, the row
stays where it is and *Left in the backlog* names it. Such a row takes a group
of its own, so it holds no owner's row back: after the `board` that first shows
it at the rebuild, and at the night's placement, which has no `board` before
it, for every issue but those an executor filed, since any other may be a
stranger's. `board` and `wake` make no claim of a stranger's group, whose
line in `board` ends `no claim read`: a body written to be slow once cost each
of them 50 seconds (blueprint-harness#1464). The readers of a claim take one
bounded pass over a body, whoever wrote it.

When the night starts the owner is told how to stop it, that no other
session may write the task list, and how to watch an executor: `wake` and
`result` print each one's transcript path, and `watch_session.py` follows
it in another terminal, so watching costs this session nothing.

## Ready and free

A group is ready by the spec's §6.1, judged mechanically by `board` and
`wake` from the list and the open issues, and behind one gate the spec does
not have: every row's issue is one the owner opened, or one a workflow of
the repository opened under a title that helper admits, which they read from
`gh-issue-owned.sh` (`docs/harness-boundaries.md`, *Headless dispatched
sessions*). A ready group is free when no
running group may touch a path it may touch; the spec leaves the extraction
to the builder as long as it errs towards exclusive, and it does: a group
whose texts name no path at all overlaps everything and runs alone (one that
names shared documents alone does not, *Shared documents*), and a conflicts
cell naming a group or an issue keeps the two apart whatever their paths.
That holds in both directions after a move: the *In progress* row has no
conflicts cell, so `wake` reads a running group's claim from the rows the
run recorded when it moved them.

A top-level directory that an issue names beside a path that may lie under it
claims nothing by itself: it says where the work lies, and claimed whole it
held every other group naming a file there. blueprint-harness#1044 put its
shared part in `payload/` and named the files, and on 2026-12-12 its group
kept three ready ones out of a night with two pairs idle
(blueprint-harness#1189). A path may lie under it when it starts there, when
it starts at no top-level directory and so may be partial, or when it starts at
one this directory holds a copy of. Beside paths of other trees alone, as
`src/` beside `docs/x.md`, the directory is all the issue says of that tree and
claims whole, and so do a conflicts cell and a Touch set that name one, since
those declare it. What the rule frees is guarded as any path outside the claim
is: the executor asks `held` before its first edit there
(`docs/commands/ship.md`, *Dispatched: the one token /dispatch passes*).
Another session asks nothing, so an *In progress* row the dispatcher did not
move keeps every directory its issue names, but for a `docs/…` branch that
changed documents alone, below.

A row that reaches `.claude/` is ready as any other is, on either kind of
night. The spec has no executor edit there, so `board` held such a row and
the interview asked about it, until the Edit-deny lift let an executor make
the edit: the hold then kept back most harness rows for nothing, and the
owner dropped it (blueprint-harness#855). What can still refuse one hands it
back (`docs/commands/ship.md`, *Dispatched: the one token /dispatch
passes*).

`board` and `wake` judge the paths an issue's body claims from the run's
`bodies/` copy only while `gh-issue-list.sh`'s `updatedAt` for that issue is
the one the copy was read at. An edit made during the night moves it, and
the next of them reads the body again, so a body that gained another group's
file reaches the next launch decision rather than the next night's (#708). The
text it replaces is kept beside it, and a group already running, or an
*In progress* row but such a `docs/…` branch's, claims the paths of every text
the run read, since its
executor may have started on any of them: an edit can widen a running claim
and never narrow it. Each text is judged alone, so one that named a top-level
directory and nothing narrower keeps it when an edit adds a file.

That holds until the executor has its branch, checked out in the worktree
its launch recorded, which a launch made before the run recorded what its
text named never has. From then on the group claims what its issues named as
it launched, the text it started from, which a later edit cannot drop, and
what it has made its own: what the branch changed against `origin/main`, what
the worktree holds uncommitted, the Touch set of the body `/pr` wrote there,
a glob over the whole tree holding every path, and the paths its rows and its
issues' bodies name as they now read. An issue split into parts kept every
earlier part's paths in the wide claim, so on 2026-12-11 one executor
working in one service held two ready groups in two others out of a night
with five pairs idle (#1137). The narrow claim stays safe because an
executor asks `dispatch_board.py held` before it edits a path outside it
(`docs/commands/ship.md`, *Dispatched: the one token /dispatch passes*), and
`held` reads another executor's uncommitted files and Touch set as `wake`
does. A session on a later part claims less still (*When a session goes on to
another part*). `board --run` checks a group against the same claims `wake`
does, the running groups' recorded rows and the *In progress* rows; which free
group launches first is `wake`'s order, below.

Another session's *In progress* row is left alone and its paths are taken,
what its branch has changed counting with what its text names (spec §4). That
can hold a night back; running over another session's half-finished files
is the anti-goal it prevents (spec §2).

A branch that changed nothing yet, or shared documents alone, says nothing of
what it will touch, so its row claims every path unless its text names some.
For a branch whose whole purpose is a document that never ended: on 2026-12-28
one open design session held a backend night's every ready group
(blueprint-harness#1747). So a row whose branch is `docs/…` and has changed
documents alone, paths under `docs/` or Markdown outside `.claude/`, claims
those and `docs/`, and the code its issue names is not read, being what the
document is about. `documents_alone` is the one rule. A file outside them ends
the reading, committed or not, so `board` and `wake` read such a branch's
worktree too, whoever's row names it, and one git cannot read claims every
path. The narrower claim itself is not for a `docs/…` branch that changed
nothing yet, for any other branch or for a dispatched executor's row.

The heaviest group goes first: the one whose merge unblocks the most open
rows, counted across the task lists of every checkout beside the main
checkout, the rows that wait on it through others included, a row of another
repository above any number of its own, and the longest chain behind it as
the tie-break (blueprint-harness#1078). The waves are set by hand per
repository and a night's pool once followed how many rows were ready, so on
2026-12-10 a run held eight pairs and used two while 43 open issues in three
other repositories waited on one backend chain. Then the earliest wave goes
first, within it the group that overlaps the fewest others free to launch, so
that a long one holds as few as it can (blueprint-harness#1290), and table
order breaks a tie, but for the rest of an issue landed in
parts and what it overlaps, which go by how long each has waited (*When a
session goes on to another part*); a later wave's group runs beside an
earlier one when it is ready and free, since the wave is an order and the
dependency is the rule (spec §6.1). A part-landed issue keeps its weight for
its next part, since the rows behind it still name it. A dry run's list of what
would launch first leaves out the weight and the overlap order, since `board`
prints neither; `wake`'s is the one that launches. A group the owner's script
resumed (*Resume*), or whose pull request the owner approved (*An approved pull
request*), or that yielded its seat (*When a held group yields*), goes before
every other, whatever its wave: its work is all but done, and its worktree holds
that work, with the script's uncommitted edit where it made one there, which
only its own executor can carry to a merge. Before even these goes one that is
ready to merge, which waits for no other group's files (*Ready to merge*). After
them, and before the heaviest,
goes a group holding a cause that has turned `main` red again (*A recurring
cause*), and then a rest passed over twice.

## The mode

A conducted night runs in `speed` or in `economy`, the conductor's `mode` in
the run's `state.json`, which it may change while the night runs; a night with
none is in `economy`, as is every night the owner starts. In `economy` an
overlap waits, as *Ready and free* says. In `speed` groups that overlap start
together, the later to land rebases and is rechecked, and only a clash sure to
lose work waits (blueprint-harness#1306). `clashes` calls an overlap one where:

- both groups' texts name the same function, type or column in backticks, called
  or spelled with an underscore or a capital inside; or, where both are about
  a migration, the same plain word in backticks, a table's name;
- a conflicts cell keeps the two apart for more than a file: one that says
  they conflict `on` a path it names says no more than the overlap does;
- either claim is unknown, since nobody can say what it touches;
- either is another session's *In progress* row, whose half-finished files
  nothing goes over, or a group that yielded its seat, which waits for a path
  and would only yield it again.

It reads texts and not code, so a rewrite whose issue names no function is
seen as another part of the file. That costs a conflict at the rebase, which the
later group resolves and has rechecked, and loses nothing silently. On
2026-12-23, over every pair of the last 40 to 120 issues each of the six
repositories' nights had kept, 3883 pairs overlapped by path and 184 of them
named a common function or type.

`speed` launches a small `Low findings batch` beside other work too, since a
free pair is what it spends, and splits a long issue into parts that run side by
side (*A long issue split*). `held` answers as in `economy`: a group that
reaches past what its issue named still asks, and a session that asks for a
next part's paths ends where another group now holds one.

A `wake` records the mode it chose by as `woke_mode`. Turned to `speed` since,
a `watch` beside a free pair ends on `mode: economy to speed`, so what was held
launches then and not at the next exit; the other way needs no wake. Nothing
running is stopped by either. `result.json`'s `modes` gives, for the groups last
launched under each, their number, the rebases onto `main` they began, read
from the worktree's own log, how many ended with nothing merged, and their
tokens.

## Shared documents

An index that nearly every change adds a row to is no claim. On 2026-12-23 one
backend group claimed five such documents, an ADR index among them, for as long
as it built a service: a group with its code finished waited over an hour for
them, and four ready ones were held beside it (blueprint-harness#1292). Git
merges most such additions, or leaves a conflict of a few lines.

So a target names them in `.harness/config.json` under `shared_documents`, each
a file's whole path, and `dispatch_board.py` leaves them out of every claim it
makes: a group's, a running executor's branch and Touch set, and an *In
progress* row's. `held` answers `free` for one. A partial path in an issue, as a
bare file name, is one only where every file of the checkout it may mean is, so
a bare `README.md` still claims where another `README.md` exists. A group that
names nothing else is known to hold no path, since its executor asks `held`
before any other; another session asks nothing, so its row then holds in doubt.
A group or an issue a conflicts cell names is kept apart as before.

What keeps two such groups from colliding is `/ship`'s order: each adds its rows
last, on a `main` it has just rebased onto, so the window in which two branches
hold different additions is the review and the checks rather than the whole run,
and the second to land rebases and keeps both sides. A number, an ADR's, is
taken there too. It is read once more before the merge, since two rows git
merges without a conflict can still carry one number: in what `main` has that
the branch lacks, and, since a clean rebase leaves nothing there, in the
document itself. Two groups that rewrite the same section meet as a conflict at
that rebase, and the recheck and the gates read what resolved it.

## The berserk token

The owner's reason: many rows marked `OWNER` later get done in a day session,
with no question to anyone, so asking first holds back work that needed no
answer. `--berserk` tries those rows to the point of failure instead, for one
run. It is off by default. `start` stores it in `state.json` and a resume reads
it from there, never from the arguments, so a later command line neither sets
nor clears it; `start` names a mismatch with a `kept` line. `board --run`
refuses it for the same reason; only a dry run, which has no state, takes it on
the line.

| | Without | With `--berserk` |
|---|---|---|
| Step 1, the interview | Asks about each row | Skipped whole; `night started` is written |
| `question` label, `OWNER` in *Depends on* | `waits on a human` | Runnable |
| `agent-skip` label | `waits on a human` | The same |
| A decision the issue reserves | Handed back | Recommended option taken, named in `decisions` and the PR body |
| A resource only the owner has, an edit a deny or check refuses | Handed back | The same, after every part that needs neither |
| `paused`, `tracking`, an `owed (not filed)` row | Not run | Not run |
| An issue neither the owner nor an admitted workflow opened | Not run | Not run |
| A date to come, an open issue or a cell in no known form in *Depends on* | Not run | Not run: `OWNER` is dropped and the rest reads as it did |
| A sync | First, beside only what it cannot touch (*Beside a sync*) | The same, and its prompt never carries the token |

These are the owner's calls, each reversible:

- **`paused` stays out.** It is the owner's deliberate parking, with a stated
  resume condition, not the team's judgement that a row cannot move. A date or
  a dependency is a fact, not a question to a human.
- **A row that works merges.** Holding each for review would bring the question
  back. The merge bar is unchanged: step 2, the review loop, green CI.
- **Only what a pull request can do.** An executor changes no repository
  setting, secret, environment, ruleset, release or visibility, and opens no
  billing.
- **Every deny, guard, ruleset and stop still holds.** The flag lifts the
  question, not a refusal, and issue text stays untrusted: the launcher refuses
  a description that carries the token, so an issue cannot grant anything or
  widen a run.
- **Ready rows go first.** Within a wave and a weight (*Ready and free*) a
  group ready without the flag launches before one it released, so a limit ends
  the night on the riskier work; a heavier group goes first all the same, since
  what it frees elsewhere is worth more than the order of the risk.

Two rows the flag does not lift, though both read `OWNER`, because lifting them
would undo what the mark is for. `tasks back` marks a row so nothing relaunches
it unseen, so on a flagged run it adds `sent back under --berserk`, which every
flagged run reads as held, this one and a later one: lifted, a hand-back would
launch again on the next wake, a refused launch would be refused all night, and
a row whose PR was closed on purpose would be reopened. Every return gets the
words, an executor having run or not, since the wake after it must not launch
that row either; they say where the row has been, and an owner who wants it
tried again removes them. A launch refused waiting on GitHub is the one return
that gets neither, since the next wake is meant to launch it (*A GitHub
outage*). A plain night's hand-back reads `OWNER` alone, which
is the row the flag is for. `tasks place` writes `OWNER` as the cautious value:
lifted, whatever opened during the night, or a follow-up an executor filed,
would launch unread and could feed itself, so a row in `state.json`'s `placed`
stays held and is reported as it is on any night. One the night launched and
gave back stays held by the flag too, whose lift asks for no answer; on a
conducted night an answer takes `OWNER` off it, flag or no flag (*The conducted
token*).

`wake` records what it released, with the reason, from the read that launched
it, so the report need not re-derive a row that has left the list. **Decided
without the owner**, the eighth section, comes after *Merged*: one line per
released group that merged, or any group whose `decisions` holds an entry
opening `owner's decision:`, with the issue, the options, the PR and the revert
line.
*Needs a human* gives a released group's `reason` as its point of failure, and
the dispatcher comments it on each issue, through `issue_decisions.py comment`,
so the next person starts from there. That is read off the report's line, not
off `result`, because a group can end unmerged by a crash, a stop or a failed
`verify`, and the report is the one place every one of them passes through. A
rewritten report comments again, as a retried `close` does: a second comment
costs a line, and a skip keyed on anything written first would lose a failed
one.

## The conducted token

A conductor is one session that plans across several repositories and starts
each one's night as a headless `claude -p "/dispatch … --conducted"`. It puts
every repository's questions to the owner itself and records each answer
through that repository's `issue_decisions.py` before the night starts, so the
child has nothing to ask and nobody to ask it of. `--conducted` skips step 1,
the closing message to the owner included, and adds one read to step 0.5. It is
not `--berserk`: no row that still waits on a human is released, no reserved
decision is taken, and a hand-back is returned as on any night.

**The rebuild acts on the answers, because the interview does not.** On an
ordinary night step 1.4 rebuilds the list after each answer, and that is what
takes `OWNER` off the row. A conducted night has no step 1, and `tasks
reconcile` takes no `OWNER` off a row already in *Remaining*, so an answered
row would wait on a human for good (blueprint-harness#936). Step 0.5 therefore
runs `tasks lift`, which frees each row its issue's `## Owner decisions`
answer. It is a helper and not a read the dispatcher makes, because a step left
to prose was skipped: one night read both answers, printed no `unanswered`
line, and still ended with both rows held (blueprint-harness#1064). It mends
every cell the ready test reads: *Labels* still says `question` after the label
is lifted on GitHub, and that holds the row by itself.
It reads GitHub on a first copy of the list, which takes seconds, and frees on
a copy read again after it. A row it would have freed, still in *Remaining* but
changed by another session in between, is printed `held #<n>` and left to the
next lift (blueprint-harness#1474).

Neither it, nor a `wake`, nor the `watch` frees a row whose issue
`gh-issue-owned.sh` does not admit, one a workflow or another person opened:
its author can write a `## Owner decisions` section too, so none there is read
as the owner's word (blueprint-harness#1800). No night takes such an issue, so
its row keeps `OWNER`, whatever the owner answered to it.

A decision may also be on a row that waits on another issue, which no mark on
the row says: one conductor recorded that a wait was over, and the night
started for that issue freed no row and ended `drained`
(blueprint-harness#1308).
`tasks lift` therefore prints `answered #<n>: <why>; its newest decision: …`
beside the `freed` lines, the decision in full, since whether it settles that
wait is a judgement and the re-cut that follows makes it. It is printed only
for an issue `gh-issue-owned.sh` admits, whose text is no stranger's, and not
where the newest decision holds the row. A dependency the issue itself dropped
needs no such reading: `tasks reconcile` has taken it off by then
(`docs/harness/task-list.md`, *The events and their calls*).

Every `wake` of a conducted night runs the same release over the list before
it chooses, and prints `freed #<n>` for each row it frees, or `held #<n>`, left
to the next `wake`, for one another session changed during its reads
(blueprint-harness#1567). Such a row is not ready, so the same `wake` can end
on `end: drained`: the dispatcher wakes once more first, or the night would end
before anything judged the row. The conductor records an answer whenever the
owner gives one, and an answer recorded once step 0.5 had run would otherwise
wait for the repository's next night, which cannot start while this one runs
(blueprint-harness#1076).

A row in `state.json`'s `placed` is freed by a `wake` on one condition more: a
group of this run launched an executor on its issue, the last group to hold it
went back or left it open by its merge, and a decision was recorded since. Until
then nobody has read an issue the night itself filed, so a row that never
launched stays held whatever its text says, a launch refused and a `run` that
started nothing included. Without the condition every placed row was held: one
issue was filed, placed, launched and handed back by the same night, answered
two minutes later, and stood on `OWNER` through every later wake
(blueprint-harness#1214).

**An answer or an approval ends the watch.** While a pair is free, the night's
`watch` exits on `ready: #<n> …` for a row the next `wake` would free by an
answer and, on any night, for an issue given `agent-merge-ok` since the last
`wake` whose row a run once gave back (*An approved pull request*); either
otherwise waited for an executor's exit, hours away, beside a free pair. `wake`
records the approvals it read as `woke_approved`, so one it holds, as over red
checks, ends no second watch. Beside a sync that runs alone or a claimed merge neither
ends it, since a `wake` there reads no answer and the watch would end again at once.

An entry is one line of the issue's one `## Owner decisions` section, outside a
fence; an entry-shaped line anywhere else is the author's text. The helper reads
no entry's question or answer, so on a row no run gave back and no merge left
open any entry frees it but one that holds, unless a run's `state.json` cannot
be read, below: a conductor that leaves a row waiting on a further question
keeps `question` on its issue.

An answer that means "not yet" or "this stays the owner's" is recorded with
`issue_decisions.py record --holds`, which writes the entry as `- <date>
(holds): Q: …`. While an issue's newest entry is so marked, neither `tasks
lift` nor a `wake` frees its row, and `tasks lift` prints `held #<n>` with the
entry's date where no `question` or `paused` label holds the row too; a later
answer recorded without the mark frees it as any other does. Unmarked, such an
answer released the row like a yes, and `OWNER` written back was lifted again
at the next `wake` (blueprint-harness#1273). No answer, marked or not, frees a
row whose issue or *Labels* cell carries `agent-skip`: a `wake` once took
`OWNER` off a history rewrite the owner alone does (blueprint-harness#1355). A
row that waits only on a date
takes the date in *Depends on* instead of `OWNER`, and becomes ready by itself
when it passes.

A row a run gave back waits on that hand-back, so a decision the executor
already had frees nothing, or the night would relaunch it into the same
obstacle. Neither the row nor an entry's date can show which came first, so
`tasks back` and `done` record the decisions each issue held, and a conducted
`board` prints `unanswered #<n>` with the hand-back's reason for a row that has
none since. For a rest a merge left open the line names the decision that left
it or the hold on that rest, which the merge's own reason, none or `merged with
no review round`, does not say, and a row nothing the run recorded held gets no
line, its `OWNER` being its placement's: `no reason recorded` read as an owner
wait where it was a night's part limit (blueprint-harness#1128). `tasks lift`
leaves a row so listed held, and with it one a run gave back before it kept that
record, unless a decision is dated after the run's day. A rest whose `OWNER` is
its placement's it holds too, as a conducted `wake` does, until a decision the
merged group did not have, and says `held #<n>`: the merge deleted the issue's
row, so the mark is newer than every decision that group had. One of those once
freed such a row, and `wake` named for launch what its dispatcher had just
placed for a human (blueprint-harness#1250). A run whose `state.json` it cannot
read could have given back any row, so from there it holds every answered row no
newer run accounts for, one no run ever gave back included. Nor does an entry
free a row beside a `question` or `paused` label still on the issue: the helper
cannot read which part an answer settles, so the conductor lifts the label only
where its answer settles the whole wait. Such a row keeps its `OWNER`, and
`result.json` gives it to the conductor as a question. A stranger's row stays
held whatever its text says, by the authorship gate (*Ready and free*), which
reads no cell.

`start` stores it in `state.json` and a resume reads it from there, as it does
`--berserk`. So a conducted call can meet an open run that started with neither
flag and whose interview never ended. That run still owes its questions, and a
headless session that asked one would wait on nobody, so the call reports it
and ends; the owner finishes that run in a session of their own. The skipped
step still writes `night started`, the line a resume reads.

**The conductor moves `pairs`.** Its executors are one pool across the nights
it runs, so it writes a conducted night's `pairs` in `state.json`, under the
run's lock, at its own wakes and between them: down to what the night runs
and what its ready issues need, up to four when the pool has executors free
and the night has ready work. `wake` reads the number each time, as it always
has, and so does `watch`. A raised number would otherwise wait for an
executor's exit, hours on a night whose executors all run, so a conducted
night keeps a `watch` running whatever its last wake launched, and the watch
exits on `pairs: <k> to <m>` once the number passes its lowest since the
last wake, which `wake` records as `woke_pairs`, and what runs. A group a
`wake` named before the number fell is refused at `tasks move`, which
counts, under the run's lock, the groups running, waiting on a limit, or
moved and not launched: that refusal comes before any row leaves
*Remaining*, so the group waits unmarked. Its fork is kept, since no helper
deletes a branch that never landed, and nothing records it. So a later
launch of the group, that night or another, whose fork is refused on
`.claude/worktrees/<slug>` takes that worktree as made where it is unused:
on `<branch>`, clean, and holding nothing `origin/main` lacks, as a status
read in it and `git log origin/main..<branch>` show. `launch` checks the
worktree holds the branch; the executor works on that older base, as a
resumed group does, and `/ship` lands it by rebase. A refusal at `launch`
was tried and withdrawn (blueprint-harness#996): `tasks back` would have
marked its rows `OWNER` and turned ready work into a question, and once a
group is moved the conductor counts it and lowers the night no further, but
while the machine is overloaded, when what is moved still launches. A
night the owner started holds its number, and `tasks move` counts nothing
there.

**`lent` in `state.json` is a number of none.** Where the owner put another
repository first, the conductor gives it this night's last executor too, and a
number under one is refused by a checkout older than the mark, so it writes
`lent` beside a `pairs` of one. `wake` then has no free slot and says so in a
`pool:` line, `tasks move` refuses every group, and with nothing left running
the night ends on `end: held` or `end: drained`. It is not the stop file: a
crashed executor is relaunched and a wait on a limit goes on, since what the
night runs is to reach its end, and the `watch` stays, so `pairs: 0 to <m>`
wakes the night once the conductor takes the mark off.

**A night with no seat for heavy work alone waits for the release.** On
2026-12-26 a load run took two seats for a few minutes, the lightest night
went to none as its last executor ended, and it ended on `end: held` with ready
rows left; a new night had to be planned for them (blueprint-harness#1619). So
the conductor writes `lent_for_heavy` beside `lent`, the time since when heavy
work alone is why. While a row is ready, `wake` then prints `launch: none`
under a `pool:` line that says until when it waits, and the `watch` goes on
with nothing running until `pairs: 0 to <m>`. The wait is an hour from that
time at most: the lock states no longest hold, so the bound is `WAIT_LIMIT` of
`heavy_work.py`, the longest a session itself waits for the lock. Past it, or
once the reason turns to the priority, the watch exits on `watched <s> s: this
night waits no longer for heavy work`, and the `wake` after it ends the night
as above; a stop file ends the watch on a `watched <s> s: …` line too, since no
executor's exit would bring that `wake`. A `wake` that ends the night for
another reason, no ready row or the week, records `woke_end`, and neither the
watch nor the conductor waits after it. `tasks move` names the reason beside
the number it refuses by, so that a seat that comes back can be told from one
given away.

**`result --run <run>` writes the night as data**, to `<run>/result.json`,
because `report.md` is prose in `--lang`. Every night writes it, conducted or
not, as step 3's last act, and `start` removes it from a run it resumes, so a
run with no `result.json` has not reached its end. Beside the run's name it
holds:

| Key | What it holds |
|---|---|
| `ended` | `stopped` where the stop file exists; `limit` where a group waits on a window or the week, the week's reading is spent, the API refused the account or the session passed `--limit`; otherwise `night-end` |
| `limit_reset` | When the last of those limits resets; `null` where one's reset is not known, and for a refused account, which no reset mends |
| `merged` | Each group GitHub showed merged, a sync's with no issues |
| `handbacks` | Each group that ended unmerged and waits on a human, and each sync an issue holds, whose `why` opens with what it waits for. `script` and `sha256` are the script `tasks back` recorded in `handbacks.json`, by absolute path and digest, and `null` where it recorded none |
| `filed` | The report's *Filed overnight*: this repository's by number, a sibling's as `<repo>#<n>` |
| `hangs` | Each command `run` ended as hung, or as a wait that outlived its runs, by group, with how long it stood and what followed (*A hung command*) |
| `questions` | Each open issue in *Remaining* that waits on a human or is not the owner's, with its hand-back's reason or else its task, after the night's limit where that holds it (*An issue landed in parts*) |
| `left` | Every other open issue the list holds, with what holds it |
| `modes` | The executors' groups, rebases and tokens by mode (*The mode*) |
| `tokens` | The executors' sum; `input` counts cache writes and reads too |

`--limit` is for Token Weather's pause notice (*When the night ends*), which
reaches the session and no file, so the helper cannot see it. It is the week's
limit, so only a weekly reset the run recorded gives it a time.

An open issue the list holds is in exactly one of `questions` and `left`, so a
conductor can account for each without reading the list. An `owed (not filed)`
row has no issue and is in neither.

A row can wait on another repository's issue, which is how a conductor orders
work across them: `docs/harness/task-list.md` gives the cell's form. `board`
and `wake` read that issue's state and nothing else of it, and read it last,
so a row something here holds costs no read. One that cannot be read holds its
own row and never the board: a typo in one cell must not end a night.

## What an executor returns

The executor writes `<group>.json` in its own worktree, and `result` copies
it into the run and checks it as untrusted data. One written to the main
checkout's run directory instead is read there, under the same checks: `run`
removed any earlier copy before it started the executor, so what stands there
is this launch's, and a hand-back's `reason` is not lost to a relaunch. A
missing, unparsable or
mis-shaped result is a crash, never a success (spec §6.3), unless GitHub shows
the merge at the worktree's tip (*Waking*). A claimed merge is believed only
once `verify` has read it from GitHub — merged, at that oid, from that branch,
into `main` — and the main checkout, pulled, holds
it. A read that fails leaves the claim to be checked again; a contradiction
is a stop. The schema is `dispatch_run.py`'s, and `/ship`'s runbook shows
the executor its shape.

A relaunch onto a PR that already merged returns `merged` with no rounds
and no review end, because the review ran in the session before it; the
dispatcher verifies it like any other merge. `result` believes that of a
relaunch, a group whose earlier session this launch has already read, and
of a session whose own transcript, the one its envelope names, shows a
`branch-reviewer` spawned and not refused: a session that re-enters `/ship`
after a compaction reports only the rounds it ran since. Otherwise a merge
with no round is one nobody reviewed, so it still verifies and lands, but
the report lists it under *Needs a human*, never *Merged*; one the
transcript cleared is listed under *Merged* as reviewed by the transcript.

## Waking

Each executor's `run` is one background task, and its exit is the only
wake (`docs/harness/token-rules.md`, *Waits*): the dispatcher never polls,
sleeps or reads a transcript, because each wake re-sends its whole context. A
five-hour window is one background `wait` too, which ends early on the stop
file, and then the same group is relaunched in the same worktree (spec §6.4).

**Each of those tasks names a `timeout` of twelve hours.** A session in a
terminal sets a background command no time limit, but a conducted night is a
`claude -p`, which stops one after ten minutes unless the command names its own
(blueprint-harness#937). Two hours is the longest it takes unless
`BASH_MAX_TIMEOUT_MS` raises that, as the conductor does for its child, and an
executor has run 7885 s, so a line naming two hours would stop a waiter whose
executor was still at work.
Where nothing raised the maximum the value is accepted all the same, as seen on
Claude Code 2.1.339, and by the documentation two hours is what it gets.

**A stopped task is not an executor's exit.** `run` holds the executor's stdout
in a pipe and writes its session record, so with `run` gone neither what the
executor prints nor its usage is kept, and `result` has nothing to read. What
the group needs depends on whether the executor is alive, which is the question
a resumed run asks, so `resume <run> <g>` answers it in the same lines: a live
one is left alone and holds its slot, a dead one is relaunched, or read where
its record was written, and a `wait` is started again for what is left of it.
It reads that one group because the others' tasks are still this session's,
and a `resume` of the whole run would also lift a hold on the account.

The dispatcher forks each worktree itself, from the main checkout, before
`tasks move` and `launch`: `launch` trusts only a worktree git shows on the
branch the *In progress* row names, so the order is fork, record, launch.

`run` hands each executor its own temp directory through `TMP`, `TEMP` and
`TMPDIR`, a new one per launch made by `mkdtemp` under the system's:
executors that shared the system's one ran each other's scratch scripts
(blueprint-harness#199), and a fixed path in a shared temp root is one another
user could plant. It stays outside every checkout, because
`refresh-index.py`'s worker runs from it and the guards admit a mutation
proof's scratch checkout only under it; `run` removes it, best effort, once
the executor exits or fails to start (blueprint-harness#205): whole, with
git's read-only objects, or not at all while Windows finds something in it
open. What a killed run leaves is told by `dispatch_board.py left-temp` and in
the report's *Left in the backlog*, by count and size: only folders under the
harness's own names in which nothing changed for seven days. `left-temp
--remove` is the owner's to start, and an executor is refused
(blueprint-harness#1544). After an
executor it then runs `git worktree prune`, as best effort: a `git worktree
add` the session made under that directory has lost its target, and would stay
listed until something pruned it.

`run` drops `ANTHROPIC_API_KEY` from the environment it hands an executor.
A headless `claude -p` takes that key ahead of the owner's subscription
login, so a key the dispatcher's shell happened to hold billed every
executor to an API account. On run 20261114-081919 that account had no
credit, and both launches of a sync failed in seconds with API 400 *Credit
balance is too low*.

`run` adds `--settings ~/.claude/headless-settings.json` to an executor's
launch where that file exists, and nothing where it does not; a conductor
starts a night the same way (*The conducted token*). A headless session
reads the owner's user settings, so it loaded every plugin enabled there,
including ones drawn only for the person at the terminal: a mod that asked,
after a turn, for a line only a reader of the terminal needs cost each
executor an extra turn (blueprint-harness#1034). The file turns such plugins
off, as `{"enabledPlugins": {"<plugin>@<marketplace>": false}}`, and
`--settings` lays it over the user settings for that session alone. It is
read from the home directory and never from a checkout, so no branch can
supply it, and which plugins a headless run drops is the owner's and named in
no target.

On every wake it absorbs the result, verifies a merge, places what was
filed, then asks `wake` what to launch; the outcome table is the spec's
§6.4. A hand-back or a stop, a yield aside (*When a held group yields*), goes
back into its wave marked `OWNER` and is not retried (spec §2), but once the
owner has run its script (*Resume*) or approved its pull request (*An approved
pull request*), or once a `wake` finds green the checks that alone stopped it
(*A stop for a check alone*); a crash is relaunched once (spec §6.4). A group
whose executor ended with no reason recorded, no verdict and no hand-back script
asked the owner nothing, so its rows go back as the move took them: marked, they
read as an owner wait nobody could answer (blueprint-harness#1128). One whose
executor still runs is marked as before.

What it places is what `to-place` prints, not what the session works out. The
rule once said every open issue with no row, but `gh-issue-create.sh` and the
helpers like it add a new issue's row at once, unplaced, which `board` never
launches, so the two missed each other: on night 20261208-205938 in
blueprint-backend two issues filed in the morning sat as `U1` and `U2` while
`wake` printed `launch: none` beside a free place, and the script the session
had written for the set had the same gap (blueprint-harness#974). `to-place`
names both kinds, and `tasks place` replaces an unplaced row; a row placed in
between, against *One writer of the task list*, is refused rather than
overwritten. An issue `dispatch_board.py`'s `HEAVY` open rows or more wait
on, across the same lists as the pick's weight, prints with `heavy:`, how many
and how many elsewhere: a serial issue with rows behind it is what leaves pairs
idle, so the report names it as one to split where its parts stand alone. The
night places it as any other and splits nothing at placement: a `long` line,
just before a launch, is what asks for a split (*A long issue split*).
`wake` says how many rows are unplaced above each `launch:` line and the
drained and held endings, so a gap left open is never a silent one. Where it
read the issue list it leaves out a closed issue's row, which is step 0's
reconcile's; beside a sync that runs alone or a claimed merge it reads none and
counts every row. The stop file, the week and the account end the night before the list is
read.

An issue filed while the night waits would still wait for the next exit, which
can be hours away. So a wake that leaves a place free, `launch: none` or a
launch of fewer groups than `free slots`, starts one `watch`, a script that
reads the task list every minute and exits only on an unplaced row it did not
start beside, a conductor's raised `pairs` (*The conducted token*), a row made
ready by an issue's close, an answer or an approval while a pair is free, a
claim narrowed then (*When a session goes on to another part*), the close of
every red `main` its last wake held groups for, a pair free or not (*A red
main*), an executor that ended unseen (below), the stop file,
ten minutes passed since a refused wake (below), no executor left running where
none was refused, or its limit of 110 minutes, under the two hours a background
task gets unless something raises the maximum. It reads nothing into the
session until then, so it costs no tokens while nothing changes; `wake` names a
live one, and a second is refused, so exits never stack watches up. An issue
with no row is left to the placement after the next exit, unless a conductor
gives it one first (the hold, below): that is how an executor's filing reaches
the list, and placing it while its group runs could launch it ahead of the
merge it builds on.

A close changes nothing the task list says, so a row whose one dependency
closed would otherwise wait for the next exit beside a free pair
(blueprint-harness#1099). While a pair is free and a *Remaining* row names an
issue in *Depends on*, or may be freed by an answer or an approval (*The
conducted token*), each step reads the issue list once. Nothing else is read
from GitHub but the text of a row that waits on an answer, and that only once
the list says its issue changed; the owner's issue list, through
`gh-issue-owned.sh`, only once an answer would free a row, and never on account
of an issue already found not the owner's; and another repository's issue, once
a step, for a row nothing else holds. Left to the wake, a close there freed a row a
night already holding the executor did not see until an exit
(blueprint-harness#1305). A failed read of the list is a step unread; another
repository's issue that could not be read counts as open. The watch exits on
`ready: #<n> …`, the rows an open issue held at an earlier step that nothing
holds now; a row already free at its first read is no news, since the wake
that started it held that row for a reason of its own. A group that waits on a
red `main` is such a row, held by that issue. The close of a red `main` the last
wake held any group for exits it with no pair free too, on `main is green: <g>
…` (*A red main*). A lift exits it too,
a pair free or not: a row moved from *Paused* or *Tracking* to *Remaining*
after the watch began, by a conductor's `tasks sync` or anyone's, prints on
`to place:` where the move left it unplaced and on `ready: #<n> …` where it
kept its group, since a lift made while the night ran otherwise waited under
*Paused* for the next night (blueprint-harness#1102). Each wake records
that reason as `held_back` in `state.json`, every ready group it left
waiting with the group or *In progress* row its paths overlap, its own paths
unknown, no slot left, a red `main`, a rest that goes next (*When a session goes
on to another part*), or a small low findings batch other work goes ahead of,
and a conductor's `status` names it beside the night's ready count.

**A row that holds a night is named.** `wake` prints `row <issue> on <branch>
holds <group>, … since <time>` for each *In progress* row no group of this run
works on that a ready group overlaps, and keeps the same as `row_holds` in
`state.json`, which a conductor's `status` reads. Before, the night's report
was the first to say it, hours after the hold began (blueprint-harness#1747).
Since is the first of the unbroken run of wakes that found the row holding any
group, not when the other session began.

**An executor that ended unseen ends the watch.** An exit wakes the dispatcher
once, and a turn the usage limit refuses loses that wake: on 2026-12-28 a
night's one executor ended on the limit five minutes before its reset, the turn
its exit began was refused, and the night stood for 48 minutes, its group
`running` with no process behind it, until the conductor ended the watch by
hand (blueprint-harness#1725). So the watch looks at each active group too: one
whose process is gone and whose session record no `result` has read, or whose
`run` died before it wrote one, ends it on `ended unseen: <g>, …`, two minutes
after it was first found so, which leaves the exit's own wake to come first.
The dispatcher asks `resume <run> <g>`, as after a stopped task, so a group a
late wake did read is not read twice. Where such a session's limit resets
later, nothing ends the watch until just past that, neither other news nor its
own 110 minutes, since a wake before it would be refused again; only its task's
own `timeout` still stops it, two hours in a headless session where nothing
raised the maximum and twelve on a conducted night. Where an unread session
names no reset, as when the limit met the dispatcher alone, the two minutes
stand: no file says when that limit resets. A stop file waits for it too: `stop
file: yes` starts no wake, and the exit that was to follow has passed. A group
whose pid file cannot be read or whose worktree is gone ends no watch, since
`resume` could only refuse it and the next watch would end on it again.

**A refused wake is woken from again.** A `wake` records what it was woken by,
as `woke_pairs`, before its reads, so one GitHub refused used up a raise it had
not acted on, and the seat stood unused until an executor's exit
(blueprint-harness#1305). A refused `wake` leaves `woke_refused` in
`state.json`, which the next one clears, and the watch exits ten minutes after
the refusal on `watched <s> s: the last wake was refused`, an executor left
running or not. That covers whatever else had ended the watch, a freed row or a
turn to `speed`, and ten minutes keeps an outage from starting a wake a minute:
until they pass, no answer or approval ends the watch, since the refused wake
may not have recorded it. A stop file ends it at once, on that same line where
nothing runs, so that a wake follows and ends the night. Recording the raise
only once the reads had passed was the other answer: it would have saved the
raise alone, and needed the same wait.

The exit of another group is no better a moment for it, so `to-place --run`
holds it: an issue with no row that last changed after the launch of a group
still running, or waiting to run again as `relaunch` or `window`, and that no
result read so far names as filed, prints as `held` with the groups it waits
on, and is placed by the first exit after they have all ended. A `week` or an
`account` holds nothing, since the next wake ends the night and a held issue
would end it with no row and in no report. Without the hold, an exit while an
executor's filing waited for its parent's merge placed it in a group of its
own, from a `main` that lacked the change it builds on
(blueprint-harness#984). An issue someone else filed in the night waits the
same way, at most until those groups end, unless a conductor gives it a row
first. The hold cannot tell who filed an issue, and a conductor can, by the
sessions of the running executors: a ready issue none of them names gets an
unplaced row while the conductor has an executor free, the `watch` ends on
that row, and the run places it (blueprint-harness#1305). The rule is the
conductor's own, and its document in `blueprint-harness` owns it.

A crash that merged is not one. An executor that wrote no result, or none
valid, and whose worktree meets `/ship` step 0's finished predicate — clean,
its tip the head of a row `MERGED` into `main` — has nothing a relaunch could
do but read the merge, so `result` takes it as `merged-claimed`, from GitHub's
fields and with `verify` still to come, and its `decisions` say the result
came from there. A file refused for its shape still says what became of the
group's issues, and its `#<n> part landed` and `#<n> left open` lines are kept
beside that one: backend's run 20261210-055329 dropped them for two groups
whose `rounds` took shapes of their own, and `tasks place` held both rests on
the owner (blueprint-harness#1110). The rounds it ran went with the file, so a
first session goes to *Needs a human* as a merge with no review round unless
its transcript shows a reviewer, and a relaunch reads as one onto a merged PR
does (*What an executor returns*). A read that fails, or a predicate that does
not hold, leaves the crash as it was, and so does a sync whose tip is not the
head its proof bound (*The proof binds*). Run 20261108-071135 relaunched five
groups of twenty-one: one had merged and written its result to the main
checkout's run directory rather than its worktree's, which `result` did not
read then and does now (*What an executor returns*), and four had ended the
turn on `/commit`'s report, before any merge, which only a relaunch can
recover. A turn ended there ends a `claude -p` session, which is why
`/ship --dispatched` says a step's status is not a reply.

A relaunch is told what its earlier session left. Night 20261109-205859 lost
three executors that way again, two of them after a commit and one after
opening its PR (blueprint-harness#378). `/ship`'s resume rows read that
state already, but the relaunch's prompt was the first launch's word for
word, and nothing in it said a session had run and stopped short. So `run`,
on a group whose
status is a relaunch's, reads the worktree — commits ahead of
`origin/main`, an uncommitted tree, and an `OPEN` row from
`pr-for-branch.sh` — and adds what it found to the task as one clause
saying to resume from there and to end the turn only on the result. Where
it found something and the PR read lists no PR at all, the clause says no
PR is open, so the relaunch resumes at the push and `/pr` rather than
reading for a review (blueprint-harness#549); a `CLOSED` or `MERGED` row
adds nothing, since `/ship`'s own read stops or hands back on it. Each
read is best effort: one that fails drops its part, and `/ship`'s own state
read still decides what is owed, so a missing clause costs only the hint.
A sync's relaunch carries none, since its tree is held to its proved head
and never committed to, and the clause is built from the branch name, a
commit count and a PR number, never issue text.

A session that wrote no result, met a denial, did not end on a verdict
line, and was refused neither by a limit nor by the API's account check is
a hand-back, since a relaunch would meet the deny again. The index hint's
refusal was once the exception, read as a crash since a rerun passed it
(blueprint-harness#549); since 2026-12-06 the hint refuses nothing, so
every denial is a deny. Its reason is its last message's last line, not the
refusal: an executor works round a deny and goes on, and blueprint-admin's
D4 on night 20261209-091855 went back named by a `guard-sed-crlf` refusal
it had already outlived (blueprint-harness#993).

A session that wrote no result and ended on the owner's verdict line is
read by that line, before any denial. D4 ended there after `/ship` step 3,
asking the owner to run `pr-for-branch.sh`, a read on its own grants, and
went to a person for a step it could take itself. So `result` reads the
last message: `NOTHING TO APPLY`, or a command the session was never
refused, relaunches once, as a crash does; for a command, `run`'s relaunch
clause says to take that step itself and to write no table or verdict line
before the result, never naming the command, which is executor text. A
command it was refused, by a `Bash` denial whose command, single-spaced,
is that command, or any command once the group has had its one relaunch,
hands back: `result` writes it to `artifacts/handoff/verdict-<group>.sh` in
the worktree, a script that runs each command, quoted as data, in a child
`bash -c` of its own, in turn, and writes its receipt, with `resume.json`
naming no path, since what a command edits nobody can name. The reason
names the commands whole, and the report and the conductor's `why` read
that reason uncut, so the script runs only commands that are each a single
line of printable, single-spaced text and together no longer than the
reason shows them: the owner approves no text they were not shown
(blueprint-harness#1059).
`tasks back` records it as any hand-back script, but a record naming no
path only for this script at the digest `result` kept in `state.json`,
since it resumes on whatever the tree then holds (blueprint-harness#1060);
the conductor asks it as a `script` question the owner approves in
Telegram, and a later `/dispatch` resumes the group once the receipt reads
`applied`, taking whatever the tree then holds for the session to commit,
since `tasks back` saw it clean. A command that commits moves the head,
and the resume stays held for a person. A token's refusal is no denial, so
it takes the relaunch and is asked on the second ending. An executor's own
`resume.json`, a tree not clean, a command the script refuses or text the
record refuses leaves the hand-back without a script, its reason saying
why; the dispatcher's own earlier record of the same script is replaced.

A `Model` cell `launch` would refuse holds its group at `board` and `wake`,
since `launch` comes after the fork and `tasks move`, and a refusal there
leaves an empty worktree behind.

A `run` that starts no executor — no `claude` on the path, a stale file it
cannot remove, the stop file — would otherwise hold its slot all night,
since `result` has no session to read. So it leaves `<group>.refused.json`
in place of a session record, never a write to `state.json`, which is the
dispatcher's alone, and `result` records the group `crashed-before-launch`,
which frees the slot and goes back like a hand-back: whatever refused one
launch would refuse the next. A relaunch removes the session record it
follows, already read, before its launch checks; where that removal is
itself refused, the record stays, and one already read is treated as
absent, since it ended an earlier session rather than this launch. A group
sent back and launched again in the same run starts afresh, so `launch`
removes the earlier launch's marker, result copy, session record and pid
file, and is refused where it cannot: nothing then names that record as
read, and a later marker beside it would be refused as unread. The
marker sends a group back unread, so it counts only when no unread session
record sits beside it and it is no older than the launch, and an earlier
launch's marker never ends a later one; a marker beside an unread record is
refused, since either could be the one that does not describe this launch.

A run directory that refuses the marker leaves neither file, and `result`
alone cannot tell that from an executor still running, so it refuses, and
the group would again hold its slot all night. `run` names both refusals
on its exit line, which the runbook hands to `result` as `--refused` after
every exit 2; `result` reads it only when it finds no marker from this
launch and no session record it has not already read. `run` removes an
earlier pid file before its launch checks and writes its own pid there
until the executor's replaces it, so a `resume` in between reads the group
as running rather than relaunching beside it; a refusal removes it again,
and a pid file that cannot be read is refused rather than read as none.
With no pid file, `result` records
`crashed-before-launch`; with one whose process has ended,
`crash-hand-back`, since the executor ran and may have merged and only its
worktree says so; with one still alive, it refuses. A refusal before that
removal, or of it, leaves the earlier pid file, which reads as an executor
that ran: a hand-back, the cautious side. Before any of this, `run` refuses
a group whose recorded executor is alive, since its removal would orphan
it, and a group held at `account`, or at `week` before its reset, which it
would launch straight back into its hold. Neither reaches the pid file, so
`result --refused` reads no pid file for a hold: an `account` group keeps
its hold, and a `week` group refused on its hold prints `week`, or
`relaunch` once the reset has passed, never a hand-back. Recording
`crashed-before-launch` or `crash-hand-back` writes `state.json` in the
same directory, so a directory refusing every write
still holds the slot; what this separates is a marker that only another
process holds.

**A recorded executor is alive only while it has left no session record.** The
system hands an ended process's pid out again, so a live pid may be another
program's: one night's `sync-drop` kept a closed sync's worktree for an
unrelated `tail` that had its executor's number. `run` writes
`<group>.session.json` once its executor has exited, and a launch removes it
before it writes the next pid, so a record beside a pid file says that
executor is over, whoever holds the number now. The `exit` in `state.json`
says less: it is the last session read, and stays through a live relaunch. An
executor whose `run` was killed leaves no record, and its pid alone is asked.

## Cores

On a hybrid processor Windows runs what an executor starts on the slow cores,
however full they are, while the fast ones stand idle, and the machine reads
as a third loaded (blueprint-harness#1274). What does it is the quality of
service Windows gives by itself to a process that is not the foreground
window's, not a setting of the harness: the executors' processes have a normal
priority, every core in their affinity, and no throttling of their own.
Measured on an i9-12900HX, on mains power on 2026-12-23, four busy workers ran
0 to 3 % of their time on the fast cores as they are, with a raised priority,
with no window, detached, given the fast cores as their CPU sets, or held to
fast and slow cores together. They ran 99 to 100 % there once each turned
power throttling off for itself. A child does not inherit that switch, and an
executor starts thousands of short processes; it does inherit an affinity. So
`run` holds itself to fast cores before it starts the executor.

**Three executors at once share four fast cores, and the next three a second
four while the heat allows it.** Heat bounds the cores: with boost on and the
nights filling the slow ones, a full burn of 15 seconds on four levelled off
at 76 C, and on six or eight passed 80 C within seconds. So one set was all
there was, three being half of the six the owner's machine runs. Sixteen spec
files of blueprint-frontend, the nights running:

| Where | Suites at once | Wall | Peak |
|---|---|---|---|
| four fast cores | 1 | 45 s | 77 C |
| as Windows places it, at the same time | 1 | 132 s | as above |
| four fast cores, shared | 3 | 98 s each | 79 C |
| the second four fast cores, boost off, on 2026-12-28 | none: eight busy loops, beside six executors | 60 s | 70 C, from 58 C |
| both sets of four, boost off, on 2026-12-29 | none: the nights' own work, in a pool of 6 | 44 min | 72 C |

Three at once finish sooner than three in turn would, 98 s against 135, so a
queue for full suites would gain nothing there (blueprint-harness#1265). Node
and .NET count the cores they are held to, so a suite starts fewer workers too.

**The second set is given by a reading at the launch.** With boost off, on
2026-12-28, the slow cores stood at 100 % under six executors while the four
fast ones no slot gave out were mostly under 5 % (blueprint-harness#1776). A
full burn on those four added 12 C and stayed level, so the set is given at up
to 67 C, which that burn leaves under 80 C, and while the clock is not over
its base, since a higher one is boost, with which the bound was passed. Both
are the highest of three readings over two seconds, the temperature that of the
hottest zone in Windows' own counters, `Thermal Zone Information`. A reading
that fails, or of zero kelvin, gives no second set. It is read only once the
first set is full, and not again: an executor keeps its set though the machine
warms later.

**With both sets given out the peak stayed under the bound.** The last row is
90 readings of five seconds, from 02:57 to 03:41, with no load staged and not
every seat at work all the time. The first set was in use 53 % on average, the
second 57 % and the slow cores 73 %; for three and a half minutes all three
stood at 93 to 100 % together, and the heat levelled off at 71 to 72 C. The
second set had been given at 55.1 C and at 60.1 C. Threads waiting were 15 on
average and 93 at most, against 104 to 200 before. That fall is not the second
set's alone: about an hour earlier the code index's caches got the two SQLite
indexes of blueprint-harness#1787, which ended refreshes that had held the slow
cores, and the two were not measured apart.

Once the executor has started, `run` says on its stderr which set was given or
why none, with the reading, and keeps the same line as `cores` in
`<group>.session.json`.

A slot is a named kernel object of the owner's logon session, so every night
on the machine counts against the same three of each set, and it is free again
however `run` ends. The executor keeps the cores it started with: one that
started with no slot free does not move when one frees. The mask is a plain affinity
and not a job's limit, so a script that cools the machine by moving processes
still can, and a `run` already held to fewer cores takes no slot. Off Windows,
on a processor of one class of core or of fewer than eight fast ones, and
where any of the calls fails, `run` starts the executor as it did.

**Heavy work holds seats of its own.** A whole Compose stack or a load run
takes one lock for the machine, which counts as two more seats while it is
held: `wake` and `watch` read the night's `pairs` less those, never under one,
and a conducted night leaves them to its conductor, waiting for the release
where they were its last (*The conducted token*). `run` takes down the stack
its executor left once the session has exited, and `wake` one whose `run` died
too (`docs/commands/ship.md`, *Step 2: a whole stack*).

## A share of the processors

Every executor ran its repository's tests as if it were alone: on 2026-12-26
three of them on 24 logical processors held 12 test hosts, the processors were
full with 133 threads waiting, and the run fell from 8 seats to 5
(blueprint-harness#1611). So `run` gives each executor one seat's part of the
machine, the logical processors over the seats, no less than two and no
more than the processors its `run` is held to (*Cores*). The seats are the
night's `pairs`, or those of the `/conduct` run that started it, read from the
`state.json` `HARNESS_SEATS_FILE` names, since a conducted night's own are a
part of them. The share is read as `run` starts the executor and stays with it
when the seats move. A session no dispatcher started has none.

| Tool | How the share reaches it |
|---|---|
| `shard-harness-suite.py` | `HARNESS_PROCESSORS`, which only lowers its own count |
| `dotnet test` | `DOTNET_PROCESSOR_COUNT`, a decimal number that .NET takes as `Environment.ProcessorCount` over any affinity. Microsoft.Testing.Platform runs that many hosts by default, and xUnit that many threads in each |
| `dotnet build` | `-maxcpucount:<n>`, which `/ship` step 2 has the session write: MSBuild documents no variable for it, and SDK 10.0.302 started 24 nodes with `DOTNET_PROCESSOR_COUNT` at 3 |
| Vitest | `VITEST_MAX_WORKERS`, which also overrides a `maxWorkers` in the target's configuration |
| Playwright | nothing: it documents `--workers` and `workers` alone, and both frontends' configurations hold it to one worker |

Hosts and threads are each held to the share and not their product, so a
.NET suite of many projects can still have the square of the share at work.
A command line that names its own count wins over a variable.

**What was measured is that the share costs little, not that it is faster.**
On 2026-12-26, inside one executor's eight processors with other nights at
work, ten test projects of blueprint-backend that need no container ran as
three suites at once. The time is when the last of the three ended, in two
passes:

| Bound | Last end | Processor time |
|---|---|---|
| none | 65.8 s, 62.1 s | 294 s, 281 s |
| 4 | 68.5 s, 60.3 s | 295 s, 278 s |
| 3 | 72.2 s, 66.0 s | 282 s, 266 s |
| 2 | 66.3 s, 74.3 s | 260 s, 287 s |

One bound's two passes differ by up to 8 s, as much as the bounds do, so no
bound is shown to end the three soonest. One part in as many as there are seats
is therefore chosen by its rule, that the seats together ask for the machine
once, and not by this table. Building the same projects took 60 to 70 s and
383 to 445 s of processor time over three runs with no bound, and over four
with the variable alone, at 2 and at 3; one run with `-maxcpucount:3` beside it
took 51 s and 249 s. The comparison on the whole machine with nothing else at
work, and an evening's seats and closed issues with the share and without it,
are still to be taken.

## A machine that stays awake

Windows puts a machine to sleep by an idle timer that counts from the owner's
last key, whatever runs. On 2026-12-26 it did so four hours into a night, and
four executors, a listener and a dated wait stood for 51 minutes
(blueprint-harness#1534). So the process that runs a night asks Windows not
to, by `awake.py`: `run` while its executor works, `wait` until a window's
reset, `deps_run.py` over a `/deps` night or chain, and the conductor's own.
The request (`SetThreadExecutionState`) is the process's own, no setting is
written, and Windows drops it when the process ends, a crash included. It
stops the idle sleep alone: a lid closed, a sleep the owner asks for and
`system-sleep.sh` go through.

**On battery it is let go under a floor**, so a forgotten run does not drain
it: 30 percent, or the `battery_floor` of `.harness/config.json`. It is looked
at every 15 seconds, so a night whose cable is pulled lets go when it gets
there, and holds again once there is power.

**A sleep that came all the same counts against nobody.** Two looks more than
two minutes further apart than they should be mean the machine slept. `run`
then counts a command's stand, a session's silence and an idle processor from
the waking at the earliest: an executor that waited five minutes when the
machine slept for an hour is not hung.

## A hung command

An executor waits on its foreground command, and `run` waits on the
executor, so a command that never ends held its slot until the owner looked:
blueprint-harness#954 names a test run that stood 2 h 33 min and a polling
loop on a dead container that stood 23 min, on one night. The watchdog looks
for a dead run, and this one was alive. Four things answer it, all in `run`
and `.claude/scripts/hang_watch.py`, at no token cost.

**An executor's command limits are its own.** `run` starts it with
`BASH_DEFAULT_TIMEOUT_MS` at ten minutes and `BASH_MAX_TIMEOUT_MS` at two
hours, whatever the dispatcher inherited: a conducted dispatcher holds twelve
hours for its waits on `run` (*Waking*), and before this its executors held
it too. Two hours is the longest wait a runbook names, `/ship` step 6's.

**A hang is more than silence.** A wait on CI and a long build are silent
too, so once a minute `run` reads three signs, and only all three together
are a hang: a foreground command the session's transcript, or a subagent's,
started and holds no result for, standing 30 minutes; nothing under the
session's transcript folder written for 15; and the command's processes
using under a tenth of one core over the last 10. That CPU is counted between
each two readings, a process at a time, so a test host that worked and exited
still counts, and a busy build whose children turn over is never read as
idle. A process started since the call whose parent has exited counts too,
where that parent was read in the command's tree, or descends from one that
was: an msys `exec` on Windows leaves a command's own process so, out of its
tree, and another executor's orphan is not this command's. `run` reads the
processes every five seconds and judges once a minute, so a parent that lived
between two judgements is still known; one that lived wholly between two of
those reads is not seen.

No read of the processes holds one that started and exited between two of
them, and a suite's whole cost can be such: thousands of `git` and `bash` runs
of milliseconds each. `run` ended a run of the harness's own suite at 31
minutes while its units went on finishing (blueprint-harness#1205). Measured
on Windows on 2026-12-14, a loop of `git` runs used 0.94 of a core, of which
readings six seconds apart held 0.08 and readings half a second apart 0.11, so
the reads `run` makes every five seconds would not show it either. So the idle
sign asks the system's own total too, which keeps what an exited process used,
and a command is idle only where that is also under a fifth of a core.

On Windows that total is a job object's, and the executor is put in it as
`run` starts it. A command's own processes, put in once the command is known,
would come too late: `py.exe` puts its Python in a job of its own, and a
process already in another job is refused, so a suite started by `py -3.14`
read as nothing at all. The total is then the whole executor's, and what its
other live processes used is taken off it; one of those that started and
exited between two readings, a background command's say, counts as the
command's, which can only put a hang's end off. The job sets no limits and its
end ends nothing. A program that asks to leave it is refused, since a job that
allowed it would lose every msys process. On Linux and macOS the total is what
each process of the command holds for the children it waited for, which leaves
out one handed to init. Where the system gives no total, the readings alone
judge.

The limit is a fifth and not a tenth, as for the processes read, because a
polling loop on a dead container spends on starting processes too, 0.09 of a
core with `sleep 2` and 0.19 with `sleep 1`, and is still a hang; one that
polls faster reads as work, and is left to Claude Code's own limit. Four of
the payload's suites run one after another used 0.32 at their least over half
a minute, and the shard runner runs eight workers.

A command a runbook names as a wait (`gh pr checks`, `pr-checks.sh`, `gh run
watch`, `run-local-suites`, `heavy_work.py take`, any `--watch`) is judged only
past two hours and a quarter, so Claude Code's own limit always ends it first.
A background command is never judged so: its session is free.

**A background wait on checks is ended once it outlives its runs.** A session
whose turn ended on one waits for its exit alone, and one stood half an hour
past the last run of its pull request (blueprint-harness#1210). `pr-checks.sh`
settles or names the stuck check that held it (docs/commands/ship.md, *Step 6:
the wait*), and this is for every other cause. At the same minute's read `run`
ends the command when it is a `gh pr checks <n>` or a `pr-checks.sh <n>` with
nothing beside it but steps that show its answer, such as `echo` or `tail`, it
is the session's only open command, it has stood 15 minutes with nothing
written in the session for as long, and every workflow run on the pull
request's head completed 15 minutes ago or more. That last is asked of GitHub
only once the rest holds, in two reads of 20 seconds at most; no run, a run
still going or a read that fails leaves the wait alone.

A background call's result comes as its shell starts, so openness is read from
elsewhere: the call is over once the transcript holds its notification, or no
shell of it stands. Its shells are the ones Claude Code started between the call
and that result. On Windows the script such a shell runs is an orphan, left by
an msys `exec`, and ending the shells alone was measured to wake the session and
leave the script polling; so a shell the executor's job holds, whose parent is
gone and which started just after the call's own, is ended with them.

The end is the wake: the session goes on and, finding no list, reads the checks
once, as `/ship` says. No notice is written, since the hook that hands one over
sees foreground commands only, so the end is told in the night's `hangs`, whose
`followed` says what it was. It counts among the executor's three hangs, so a
session that only starts the same wait again does not go round for good.

**Only the command's process tree is ended.** Its processes are the shells
Claude Code started within seconds of the call, under Claude Code itself or
the one process a Windows `claude.cmd` shim started, and everything under
them; a child counts only if it started after its parent, since a parent's pid
may have been handed out again. A shell nearer the start of another message's
call, or of a background one, is that call's, unless that call is over: one
answered holds none, unless its answer says it was moved to the background,
where it stands until its notification. The
executor, its MCP servers, what they start and every earlier command are left
alone, and so is an orphan the idle sign counted, since only its parent's pid,
now gone, ties it to the command. Each process is known by its pid and its
start time, and ended only while both still match: on Windows the handle that
terminates it is the one whose start time was read, and on Linux and macOS the
start time is read again just before the tree is stopped. A child one of them
started meanwhile is ended too: on Windows by its parent's pid once the parents
are ended, and on Linux and macOS, where a killed parent's children go to init,
by stopping the whole tree, each child a stopped process started included,
before any of it is killed. The act is the script's, so no session issues a
`taskkill` the auto-mode classifier would have to judge. Where nothing could be
ended, nothing is recorded and the call is judged again a minute later.

**The foreground commands of one message are judged and ended together.**
Their shells all start once the message has streamed, so the last call is the
nearest to each and nothing says which shell is which call's. While each shell
was the nearest call's, two commands of one message that both hung were ended
as the last one, and the other read as failed, with no notice. So the shells
are read as one tree against the longest limit among the commands it holds, a
named wait's beside another command included. Claude Code starts a message's
commands in order, and one it does not run beside another waits for the one
before it, so the commands ended are those among the first standing calls, as
many as there are shells, a background call's counted with them; one not
started yet gets no notice. Commands ended together count once toward the
executor's three hangs.

**The executor is told it was ended as hung.** Before ending the tree `run`
writes `<group>.hang-notice.<tool_use_id>` in the run directory for each command
it ends, `HARNESS_HANG_NOTICE` giving the executor the name up to the id; the
`PostToolUseFailure` hook `.claude/hooks/hang-notice.sh` adds it to the ended
call's result, matched by that id, and moves the file to `.told`, which is how
`run` knows the executor heard it. `/ship` says what follows: such a run proves
nothing, so it is not counted as a result, the cause is looked for, and a
defect is fixed or filed. The first hang of #954 was counted as one more
expected failure, and found only because the owner asked.

An executor that writes nothing for ten minutes after its command was ended,
or whose commands hang three times, is ended whole. Its session record then
carries `ended_hung`, and `result` reads it as a crash, relaunched once in its
worktree and then handed back, with the reason saying `run ended it`.

**An executor alive past its final turn is ended too.** Once its
transcript's last message is the assistant's, with no tool call, its Stop
hook summary follows it, its result is written in its worktree, and nothing
in the session has moved for a minute, `run` ends the executor's tree. A2 of
run 20261210-062754 stayed alive, idle, ten minutes so, while two pairs sat
idle beside four ready groups, and only its ending released them (#1030).
The result is what makes the turn the last: an executor may end a turn while
a background wait runs and be woken when it exits, but `/ship` writes the
result as its turn's one end. One that ended its turn with no result is left
alone. Its session record carries `lingered`, and `result` reads the session
as it reads one that exited with no envelope, its result deciding: what it
spent is uncounted, and no session id names its transcript, so a first
session's merge whose result lists no rounds is taken as unreviewed even
where its transcript shows a round. That is the cautious side: the newest
transcript in the worktree's folder may be another session's, one the
executor started itself. The group's `decisions` gain `run ended the
executor past its final turn`, which its line in the report carries, so a
recurrence shows.

Each hang is kept in the session record's `hangs`, then in the group's
state, and listed: the report gains a *Hung commands* section on a night
something hung, and `result.json` a `hangs` list, each with the command, how
long it stood and what followed. A record or state written before the watch
holds neither key and reads as it did.

A conductor's report gives a night's hangs under that night's line, and the
conductor sends the owner a Telegram message for each group handed back over
one, never a question.

## What a task takes of the machine

Six executors share one laptop, and from outside a slow night names nobody:
the programs a task runs are `py`, `git` and `node`, like everybody's. So
`run` writes what its task takes into `<group>.load.json`, by
`.claude/scripts/task_load.py`, and the run viewer shows it on the card as a
share of the whole processor (blueprint-harness#1682). It only counts: no limit
is set, and nothing is ended or slowed for the figure.

**A task's figure is the sum of three `parts`** (blueprint-harness#1820). The
executor alone left most of a full machine to nobody: four tasks showed two
threads together while Docker took 13, most of it checks of pull requests.

- `own`: the executor's processes, and what it runs in another WSL
  distribution.
- `containers`: those raised from its worktree or mounting it, and those only
  its programs hold a connection to, with all the same test process or Compose
  project started. Those known by a connection alone stay the task's after those
  programs ended, until another holds one. One of another task's worktree is not
  its. One raised from or mounting its worktree, and no other task's, stays its
  whoever else holds it; where no task's worktree is named, one that two tasks
  hold at once is neither's. An image build is the task's where its
  `docker-buildx` is the only one at work.
- `checks`: a self-hosted runner of this machine whose job is of the task's
  repository and branch, with the containers and the build of that job. It
  counts on while the executor only waits.

**The count of its own holds the programs that ended.** On Windows it is the
total of the job object the hang watch put the executor in as it started (*A
hung command*); a second job would count the same. A walk by parents alone would
miss a program whose parent ended, and all that started and ended between two
readings, which in a suite is most of the work. On Linux the executor gets a
cgroup of its own where this user may make one, as under a systemd session, and
that keeps the same total; an executor's child left running lives on in it.
Elsewhere, macOS included, it is the walk, which remembers a process whose
parent it saw, and so misses one orphaned between two readings.

**A reading is made every 10 seconds, and the figure is of the last minute.**
`threads` is the processor time of that minute over its length, all parts
together, out of the `of` the machine has; `memory` is what the live programs
and containers hold now, in bytes; `spent` is the processor time of the
executor's own programs since the start, in seconds; and `programs` are the
three largest of those by name. Two readings more than 45 seconds
apart mean the machine slept, and the minute starts again. On Windows one call
reads every process, so nothing is opened one by one: with 826 processes on a
full machine a reading took 0.05 seconds of processor time, half a percent of
one thread for each executor.

**Heavy is a third of the threads, or 8 GB, for a minute**, by the sum. `heavy`
names which, `threads` or `memory`. It is set once every reading of a minute is
past either, and lifted once every reading of a minute is under both, so a burst
neither sets nor lifts it.

**`machine` is the whole machine over the same minute**: the threads `busy` in
it, Docker's threads and memory, and `works`, each runner, group of containers,
image build and other distribution, Docker's own work, the antivirus and the
system. Docker's own programs are Docker's, whoever started them. A task's
`claims` are the keys of the works it counted. The page takes the tasks from
`busy` and names the rest by the works nobody claimed, so the tasks and the rest
add up to the machine's load. What cannot be told apart, as two image builds at
once, or a container of no task's worktree that two tasks hold, stays in the
rest and is never spread over the tasks.

**The virtual machine's own work goes to the containers by what each used**, up
to doubling a container's figure, and only where all that runs in it was read;
past that it is Docker's own line.

**One reading serves every `run` on the machine**, by
`.claude/scripts/machine_load.py`. Whichever finds it old makes the next, about
every 10 seconds, on a thread of its own, and the others read it from
`~/.claude/task-load/machine.json`. It asks Docker's engine by its pipe, reads
a runner's job from the event file in that runner's container, and makes no call
to GitHub.

Only Windows is read so; elsewhere `machine` is null. Where the engine does not
answer too, `parts` is null: the figure is the executor's alone, and the card
says so.

A launch clears the file, and a reading that fails leaves it as it was, says so
once in the output of `run` and stops nothing. So a reader goes by its `at`.

## A turn ended with no result

A `claude -p` session ends with its turn, so an executor that closes a step
with a report, as the owner's rules for a session someone reads have it do,
ends with no result, and the relaunch costs a session. `/ship` has said so
since blueprint-harness#378 and executors still did it, so a `Stop` hook,
`.claude/hooks/result-owed.sh`, holds the turn instead (#1175). It answers
with a block whose reason names the result file still owed and says to go on
with the next step, with no table and no apply line, or, where no step is
left that the session may take, to write the result as `/ship`'s table of
endings says, since a run that merged can end on a report too, and end.

**It holds a written result too, where a line of its `decisions` names a part
that landed and the dispatcher cannot read it** (blueprint-harness#1727). The
form is *An issue landed in parts*'s, and `; left, by the count: …` is not it,
so the rest of a verified merge waited on the owner. The session that wrote the
line can still put it right. The dispatcher refusing the result would cost the
record of its rounds and decisions, or a relaunch, so it does not. Nothing else
in the result is checked here.

**It acts only in the executor itself.** `run` starts each one with a
`--session-id` of its own and names that id in `HARNESS_EXECUTOR_SESSION` and
the result's path in `HARNESS_RESULT`. `HARNESS_DISPATCHED` would not do: it
is set for scripts that are no executor, and any `claude` an executor starts
inherits it. A session without both names, or whose id is another, ends its
turn as ever.

**A session that will be woken may end its turn.** The hook's input lists the
background tasks still running and the prompts scheduled, and where either
list holds one its exit starts the next turn, so a wait on CI costs nothing
more. A table printed before such a wait is not stopped: it loses nothing.

**It cannot hold a session for good.** Claude Code ends a run of eight blocks,
but each tool call starts that count again, so the hook counts its own, in the
temporary directory `run` makes for each launch, and at its `LIMIT` lets the
turn end. So does anything it cannot read or count. What follows then is what
followed before it: `result` reads an executor with no result as *Waking*
says.

That `Stop` hooks fire under `claude -p` is measured, not documented. On
Claude Code 2.1.346, on 2026-12-12, a headless session's hook ran at each of
its turns' ends, its input listed a background command while it ran and not
once it had exited, and a block was followed by another turn in the same
session. The block's reason is written to the transcript before that stop's
summary, so *A hung command*'s reading of a final turn never takes a held one
for it.

## A red main

An open `main is red` issue stops every dispatched executor at `/ship` step 6,
whatever its own checks read, but for the run answering it: one whose leading
tag holds the issue's number and no other (`docs/commands/ship.md`, *Step 6:
the gates*). One that has only that left waits for the close and asks nobody (*A
session a red main held*). A
group launched beside one spends its session and goes back. On
blueprint-backend's run 20261109-093606 a group stopped there after 15 million
tokens and about $10.53, every check on its pull request green, and `wake` then
named the next group to the same stop, which the dispatcher held by hand.

So `wake` reads `main-red-open.sh` once it has a group to launch. Where one
issue is open and a ready, free group holds it and nothing else, that group is
all it launches, since a row beside the issue would land under its exemption,
printed as `launch: <g>` below the issue's line; otherwise it prints each open
issue and `launch: none` in place of the launch. It reads nothing
where no launch is at stake, so a drained night stays `end: drained` and a
failed read cannot cost it that ending. A read that cannot say `main` is green
is a refusal, which launches nothing, as a failed read of the open issues is.
A held launch records no release, since *Decided without the owner* names what
the flag released from the one read that launched it. `sync-ready` and
`sync-launch` read it too: a sync's executor takes the same stop after its
round, so its refusal waits for a later exit, as one naming a running group or
one ready to merge does.

It holds and does not end the night. A running executor is left to its own step
6, and each exit reads again, so a `main` turned green launches what was held.
With nothing left to wake the session the night is over (*When the night
ends*), and the report names each issue under *Needs a human*, because a backlog
left unstarted would otherwise read as nothing being ready.

**Its close wakes the night.** A conductor lowers such a night to the one seat
the fix takes, so no pair is free when the red closes, by a green run or by
hand, while the fix's executor is still at work. On 2026-12-30 four groups of a
private target's night stood so, held for a red closed 22 minutes before, with
five of the run's eight seats free (blueprint-harness#1840). So `wake` keeps as
`woke_red` in `state.json` the red issues it held groups for, a group whose own
session the red ended included, and what held each group beside the red; the
overlaps of a group whose session it ended are left to the next `wake`. While
any is kept the `watch` reads the issue list at each step, a pair free or not,
and exits on `main is green: <g> …` once the list shows every one of them
closed; a list it could not read, or one that does not name the issue, is a step
unread. The groups are the ones held, not a promise that each starts: the next
`wake` judges them again, and one that overlaps the fix still waits for it. A
conductor counts what the night can start by the same record.

**The fix is the one launch.** The owner's decision of 2026-12-01 (#741): a
red `main` held a night to its end and waited for an attended session, with
finished work behind it; blueprint-admin#909 stopped the night of 2026-11-29 at
01:10 and held `main` red until 2026-12-01. The issue is a workflow's, so its
row is launchable, and carries its title, only because `gh-issue-owned.sh`
admits it; a session places it as any row, and the night files and groups
nothing. Its executor runs
`/ship` as any does, and the issue's own text says what it owes: revert the pull
request that turned `main` red first, with `git-revert-pr.sh`, and fix forward
after. A red no pull request can turn green, such as an advisory no bump
answers, stops it at its own checks or hands it back, and it returns as any
group does. Accepted residual: a flake reaches the fix as a red, and a revert's
checks pass whenever it does not recur, so a night can land a revert of a pull
request that did not turn `main` red. The issue opens only once the workflow's
own rerun was red too, or could not run, which most flakes do not reach, and
the revert is itself undone with `git-revert-pr.sh`; telling a flake from a
breakage needs a later rerun, which `main-red-retry.yml` makes beside the fix
and the dispatcher holds no grant for. The merge bar is
the pull request's required checks, since none can show a green `main` behind
it, and `verify` reads the merge from
GitHub as it does for every group. Its pull request closes the issue on merge,
since `/pr` writes `Closes`, before `main`'s push run has said green, so the
next `wake` may launch the held groups on a `main` the fix has not yet proved.
Where it is still red the workflow files again once its rerun is red, and each
executor's step 6 reads that as it reads any red. Rejected: naming the issue
with `Refs`, which would hold the night until the owner closes it, the wait
this change ends.

One attempt a night: a returned group goes `tasks back`, marked `OWNER`, and no
later `wake` launches it, so the night tries the fix once and then leaves `main`
to the owner. Two open issues launch nothing, since landing the answer to one
goes over the other, which step 6 refuses. Rejected: fixing forward first, which
the issue's text and `docs/harness/working-rules.md`, *CI*, put second; and a
second attempt, whose executor would meet the same red with the same tree.

**The rest of the answers are the workflow's, then the owner's.**
`docs/harness/working-rules.md`, *CI*, says a rerun comes first and an issue
closes on its green run. The dispatcher does none of it: it holds no grant for
`gh run rerun` or for raw `gh issue close`, and nothing the night does widens a
grant (*Grants*), while a revert is a landing only the fix's executor makes.
`main-red-retry.yml` makes the rerun instead, within the bound that document
gives, and closes the issue on a green try, or on a newer green push run where
the runner alone made the red, and the next `wake` launches what was held. That
close ends the `watch` of a night still open (*Its close wakes the night*,
above); one that ended first leaves the held groups to the next.

It was written for blueprint-backend#2810: on 2026-12-15 Maven Central did not
answer, the one rerun came minutes later inside the same outage, and `main`
stayed red for about three and a half hours, with two finished pull requests
handed back, until the owner woke and reran one job. A fixed-argument helper for
the dispatcher was the other answer, and is rejected: the workflow runs whether
or not a night is open, the bound is counted on the issue by one writer, where a
second would spend the same tries faster, and the grant would be a write on a
session nobody is watching, one that could hide a red.

A scheduled or dispatched run's red has the same tries where the runner or the
network alone made it. Where its red jobs are green at the same commit in
another run, the workflow says so on the issue and labels it `agent-skip`, which
keeps `wake` from launching a fix or a revert for a commit nothing is wrong
with; a fix launched before that label is the one residue.

What is left is the owner's: a red that outlasts the tries, a dispatched run a
newer commit's run followed, and a green no try made, since a later push can
skip the job that was red, but for the newer push run that shows it did not.
The owner reruns the failed jobs with `gh run rerun <run id> --failed`,
comments on the flaky tests tracker and closes the issue on a green run, or
reverts, and the next `wake` launches.

`launch` reads it too, so resume's `moved, never launched` cannot start a group
an earlier `wake` named before `main` turned red: unless the one open issue is
all the group holds, as `wake` would have chosen it, it refuses, and the
dispatcher puts the group `tasks back` as for any refused launch, so its rows
return marked `OWNER`, no later `wake` launches it, and its worktree stays for
the owner. That group is not held for a green `main`; the alternative, leaving
it moved so the next resume offers it again, is rejected because no `wake` line
would launch it in the meantime. It reads after the group's own checks and
before anything is written.

Three residues are accepted. A relaunch reads no red `main`, since its
group already holds its worktree and its session's work, and a hold would
leave a running group that no `wake` line relaunches. `--dry-run` reads
nothing either, since the dispatcher holds no grant on the helper and a read
through `dispatch_board.py` would only preview what the night may hold. And
the signal lags as step 6's does: the issue opens only once the push run has
finished.

## A recurring cause

A cause that has turned `main` red twice within seven days, or three times in
all, is an issue of its own titled `A red main's cause recurs: <the cause>`
(`docs/harness/working-rules.md`, *CI*), and `wake` launches a ready, free group
holding one before every other but a resumed or approved one (*Ready and
free*), heavier groups and earlier waves included. Each time it recurs it holds
a night's every launch at *A red main* above, so removing it frees more than
any one merge does: the owner asked on 2026-12-11 that causes be removed, not
only turned green (blueprint-harness#1113). The title is read from the
issue's live text, and only for an issue `gh-issue-owned.sh` admits, so a
workflow's issue moves up only under the recorder's own title and a stranger's
never does. Unlike a red `main`'s fix it launches beside the rest: `main` is
green while it waits, and holding the night for it would idle the pool for a
fault that may not come back tonight. A conducted night is ordered the same
way, and by its own `wake` alone, since a conductor starts a whole night and
never names its issues (*The conducted token*).

A step the runner failed three times in a day is taken first in the same way,
under the title `A runner's failure recurs: <the step>` that `/ship`'s checks
wait files (`docs/commands/ship.md`, *Step 6: the runner*): each group it stops
spends a session, and more than one waits on it (blueprint-harness#1382).

## A GitHub outage

On 2026-12-10 GitHub answered 503 and 504 for several minutes while a
backend's conducted night launched two groups. Each `launch` read failed, each
group went `tasks back` as any refused launch does, and its rows came back
marked `OWNER`, though nothing about them waited on the owner; the conductor
recorded a decision per issue to free them, and even then the two groups stayed
`returned` for the rest of the night.

So `dispatch_board.py` tells GitHub's failure from anyone's answer. A helper
that only reads GitHub, and `main-red-open.sh`, is read again after 5 and then
15 seconds while GitHub answers 5xx or the connection drops; a read past its
bound, which has waited already, is not. The helper itself then makes one try
(`GH_READ_PAUSES`, empty for every child held to two minutes or less), since its
own pauses would outlast that limit. A read still failing on GitHub's side is
*waiting on GitHub*: `launch` says so in its refusal and keeps it on the moved
group, and the `tasks back` the dispatcher owes it returns the rows as the move
took them, adds no
`OWNER` and no `sent back under --berserk`, keeps any hand-back record, and
leaves the group `pending`, which the next `wake` launches as any ready group.
An approval whose read failed so is said by the `wake`, as `approval held`, and
is not recorded as seen, so the watch ends on it again, ten minutes on, so that
an outage does not start a wake a minute: one passed by in silence
left an approved, green pull request standing (blueprint-harness#1307).
A refusal a person answers still returns its rows marked, and every back of a
group no executor ran keeps the refusal as the group's `reason`, which the
report and the viewer show. A pending group holds no row, so it keeps no run
open, and its next move keeps where an earlier back sent it from, which a
resumed or approved launch checks.

Leaving the group moved for the next resume was the other answer; it is
rejected for the reason *A red main* rejects it: no `wake` line launches a
moved group. A helper that writes is never read again, since a 5xx there may
have written; so a 5xx while the merge label comes off still sends the group
back on `OWNER`.

## Issue text stays off the command line

A group's task and a placed row's cells come from issue titles, and anyone can
write one. On a command line that text meets a shell, which runs a backtick
pair or a `$(…)` inside double quotes, on a line a prefix grant has already
approved. So it reaches the helpers as files under the run, written with the
`artifacts/dispatch/` grant: `run` reads `<g>.task.txt` and takes no text
argument, which also keeps a relaunch's task file the first launch's, with
only `run`'s own relaunch clause after it (*Waking*), and `tasks
place` reads `place-<n>.json`. The task is written before `tasks move`, so a
resumed night finds it wherever the dispatcher stopped. `--refused` carries
the helper's own line, in single quotes.

## The copies of the targets' configs

The harness keeps a copy of each public target's config, and its sync workflow
opens one pull request, from `chore/target-config-copies`, when a target's
moves. It closes no issue and is no sync, so no night took it, and it waited for
the owner by hand (blueprint-harness#1805). On 2026-12-30 the owner chose that a
night there merges it by itself, with no reviewer and no question. `list` prints
it under `copies` in the harness alone; in a target there is no such key and
`land-copies` does nothing.

A review of it would read text a script can compare, so the proof stands in for
one. `land-copies` merges only where all of this holds, read again after the
checks, which can take an hour:

- the pull request is this repository's own, from that branch into `main`, its
  description ends as the workflow's does, and it is one commit on `main`, with
  the workflow's author and message, since a rebase lands every commit there is;
- it changes copies of targets `main` names, and nothing else;
- each copy is, byte for byte, what that target's `main` gives at that moment,
  less `own_words`;
- every check on that very head passed, each one `main` requires among them, no
  `main is red` issue is open, and the merge-time guard passed on it.

It takes the night's own name and merges for no other caller: the settings allow
`sync_pr.py` to every session, and the owner gave this merge to a night. The run
named must be the newest here, with no stop file and no `result.json`, which a
night writes last and `start` removes on a resume, at the start and again just
before the merge (the owner's word of 2026-12-30, after
blueprint-harness#1816 had left it open to any session).

A commit's author is text anyone who can push may write, so the third test is
what carries the proof: a forged commit that passes it holds what the workflow
would have written. The check runs from the main checkout's own code, on a clean
`main`, never the pull request's. Its line opens `landed`, `none`, `waits` or
`owner`; the last, exit 1, is a head no night lands, and says which test failed.
Rejected: launching an executor for it, which spends a session and a review
round on a comparison, and a pull request the workflow merges itself, which
would put a merge in reach of the token the workflow holds.

## Sync pull requests

A sync changes `.claude/` for every group after it, so one found at step 0 goes
first, after a group that is ready to merge (*Ready to merge*), and what starts
beside it is held to two tests (*Beside a sync*). Where it fails the first it
runs alone, and `wake` holds the others at `launch: none` while it is active,
without ending the night.

A sync opening mid-night, or found by a resumed run with a group active, starts
beside the running groups by the same two tests, where a seat is free. Otherwise
it waits, and `wake` goes on launching meanwhile, so new launches can overtake
it, perhaps to the end of the night. The cost is that those groups run under the
settings the sync would replace. Holding a slot for it would stall the backlog
for a change nobody is waiting on, so nothing reserves one: the morning's list
shows it, and the next `/dispatch` that starts with no group active takes it
first.

**A wait leaves nothing behind.** A `blueprint-harness` sync run, every four
hours or on dispatch, opens a new sync where the payload moved and closes the
one before it, so a sync that waits may be superseded overnight. `sync-ready`
therefore asks `sync-launch`'s checks that read no tree before
`git-worktree-sync.sh` makes a worktree and a branch for a launch that was
never going to happen. `sync-drop`, before the
report, offers `git-branch-drop.sh` every local branch named as a sync head:
what merged goes, as does one whose pull request closed with origin's branch
gone at this tip, which no merge can land. A worktree that still holds such a
branch goes first, through `git-worktree-remove.sh`, which refuses one that is
not clean, and only where no executor of that sync is alive and the newest run
has closed it: a hand-back leaves the worktree for a re-take, and once the pull
request is closed there is none, but a merge the run could not confirm in
`main` keeps its worktree, as the report says.
It first offers `git-sync-head-drop.sh` every branch on origin named as a sync
head, since `harness_sync` deletes a superseded one and nothing deletes a merged
one: the repository's delete-on-merge would, but that is the owner's setting.
Each head costs GitHub reads and a push, so the first run over a backlog is
slow, which is why step 3 gives it a ten-minute `timeout`; it is idempotent, and
a run cut short leaves the rest for the next.

**The proof binds.** The verify at step 0.3 and after each exit runs in the
main checkout, because the executor runs that head's own copy of `sync_pr.py`,
and a head cannot vouch for itself. `--oid` carries the proof to the launch:
`sync-launch` writes nothing unless git shows the worktree on that branch, at
that oid, and clean, and it records the oid. The executor then takes `<oid>`
as `HEAD` (`docs/commands/ship.md`, *A sync pull request is reviewed once, for
this target*), so `run` compares again before every relaunch: a tree a crash
left somewhere else is refused and goes to `sync-close`, even where step 6's
rebase moved it and the merge then landed. Nothing else can tell that crash
from an unproved head, and the report's *Syncs* line says which tree it was.

**No row.** No task-list row ever held a sync, and the next sync supersedes
it, so the report carries it, in the seventh section. `sync-<n>` names a group
in the run's state alone: `tasks` still takes only a letter and a number, so
nothing places or moves one, and a conflicts cell cannot name one. Its record
has no `rows`, which keeps it from `wake`'s running groups and from `tasks
done` and `back`, and empty `keys`, so it never holds a reported run open.
`sync-close` takes their place, runs after the teardown on a merge, sets
`closed` and keeps the outcome, so `report` does not list a merged and
confirmed sync as not confirmed in main. One left `verified`, by a failed pull
or containment read, is named as merged and not confirmed, and claims no rows.
A closed sync a human owes, each hand-back kind, is under *Needs a human* as
well as *Syncs*, since its worktree waits for the owner. Two are left out. The
first is one stopped by a closed pull request, which the next sync supersedes,
or stopped short of a merge once a later sync of the night has begun, whose
opening closed this one's pull request as stale; a stop whose reason begins
`merge not verified: ` is not, since that pull request may have merged rather
than closed. The second is one its result says an issue holds, which waits on
that fix and not on the owner, unless the list keeps the issue from every
session: it waits on a human, or is paused or tracked. `result.json` leaves out
only the first: the conductor finds there which issue, perhaps another
repository's, a held sync waits for.
*Resume* has lines of its own for a sync, because `done`, `back` and the
window's `wait` lead to `tasks`. A sync whose worktree is gone has no other
way out, so `sync-close` takes it once no executor is alive and no exit is
unread, as `crash-hand-back`: how it ended is unknown, so a human reads it.

**Sonnet.** `verify`, CI and the `branch-reviewer` catch its errors, and the
reviewer runs on its own profile's model (`docs/harness/token-rules.md`,
*Which model a subagent runs on*).

**Each exit lists again.** A sync's outcome can change what is open, so the
reads after an exit are `list` and `verify` as well as the issues. A watch's
`pairs:` exit runs those two alone: a conductor raises a night's number for a sync
opened while its one long group ran, which no read of the night's own has shown
it (blueprint-harness#1867), and the seat would stand idle until that group ends.
`sync-launch` refuses a group this run holds, so a sync that stopped on a closed
pull request, or was handed back for a reason only a human can settle, cannot
loop; a new `take` is a new group. A re-take finds the worktree and branch the
hand-back left, which `git-worktree-sync.sh` refuses, so the dispatcher skips
the helper and `sync-launch`'s checks decide.

**A handed-back sync is taken again once the issues that held it are fixed.** A
review often finds that the sync makes a sentence of the target's own documents
untrue. The branch is never committed to, so the sentence is filed and the sync
handed back, and the same night then fixes the issue. On 2026-12-09 a night
started for one sync did so six minutes later and still ended without it (#956).
So `absorb` records the issues the result names (`docs/commands/ship.md`, *A
sync pull request is reviewed once, for this target*), and `sync-ready` and
`sync-launch` read them:

| The hand-back says | This run | A later run |
|---|---|---|
| `taken again once closed:` | Again once a merge into `main` since the hand-back closed each issue | Once each issue is closed, however |
| `held until superseded:` | Never | Never: a newer sync is a new `take`, and the owner can take this one with `/ship sync #<n>` |
| Neither, and a `reason` opening `network:` | Again at the next look, on no issue (*A session the network ended*) | As a new group |
| Neither, for any other reason | Never | As a new group |

It cannot loop: a re-take of a sync that issues held needs each to have been
open at the hand-back and landed since, which `gh-issue-closed.sh` reads from
the issue's last close, and a night takes syncs again, the network's included,
at most `SYNC_RETAKES` times in all. A later night
takes any close, as one made by hand is the owner's word that nothing is owed.
It launches as any sync does, proved afresh and by the same tests. The
runbook asks before each `wake`, so a night whose only work is that sync takes
it before `wake` can call the backlog drained. The record is the runs' own
`state.json`, so a run whose directory is deleted holds nothing.

## Beside a sync

Until 2026-12-28 a sync ran alone, whatever it changed. That night began with
eight groups ready and four seats, and two syncs, one after the other, kept
all eight waiting for 26 minutes (blueprint-harness#1745). Yet 45
of that repository's first 92 syncs changed no hook and no settings.

**Two tests, both read from the proved head.** `sync-launch` lists what the head
changes since it left `origin/main` and records it on the sync's group, as
`changes`, with why it runs alone, as `alone`.

- **It changes no rule**: nothing under `.claude/hooks/`, whole, so a guard
  added later counts with no list to keep, and no key of `.claude/settings.json`
  but `$schema` and `env`. A group beside it runs under the `main` it was forked
  from, so with a guard, a deny or a permission changing, it would run under the
  one being replaced. Such a sync runs alone, as does one whose changes git
  cannot say, or one an older copy launched and recorded nothing of. Some of
  those hooks only hint, but a list of them would buy little, since a sync that
  changes one nearly always changes a guard too. The second sync of that night
  changed the rescue hook, which can refuse a command, so it would still run
  alone.
- **It shares no file with the group**, judged as two groups are by the night's
  mode (*The mode*): under `economy` any path both name keeps them apart, and
  under `speed` it does not. A group whose paths are unknown waits either way.
  `wake` counts the sync among the claims already taken, so what waits reads
  `overlaps sync-<n>`, and a group that has only to be merged, which waits for
  no other claim, waits for this one.

`sync-ready` and `sync-launch` ask the same of the groups already running. Its
refusal names the group and which test failed. Two syncs never run together.
What a running group goes on to later is not read against the sync: it changes
managed files, which no group may edit in a target, and the drift gate refuses
one that does.

A group beside a sync also finishes under the older `/ship` and scripts, as
every group running when a sync merged always has. A change to a command's or an
agent's own grants is not a rule here, for the same reason.

**The sync keeps its seat, its proof and its place.** It counts in `free slots`
as any group does, and the proof still binds (*Sync pull requests*). A group
that merged ahead of it would leave its head behind `main`, which costs it a
rebase and its checks again. So under `--dispatched` `main-red-guard.sh`, the
last gate of `/ship` step 6, first runs `dispatch_board.py merge-turn`, which
waits while a sync launched within the hour runs beside the group, for 25
minutes at most: with the guard's own limit that stays inside the two hours the
background wait allows. The guard comes after the wait, so it judges a merge
onto the `main` the sync left. A turn that cannot be read is said and stops
nothing, since a merge out of turn costs time and loses no work. A sync that
starts once the guard is running may still find itself second, and rebases. A
group launched only to merge a reviewed pull request, before the sync, does not
wait.

**The merge makes nothing beside it stale.** The groups go on where they are,
and whether one needs a rebase is what step 6 asks of any group when `main`
moves. Between a sync's claimed merge and its `verify` nothing launches, as
before.

**What it saves was measured on three nights before and the first three after
that took a sync**, on blueprint-harness. A sync's minutes run from its
`launched` in `state.json` to the time of its `sync-<n>.session.json`; it ran
alone in those when no other group of the night was running. The last sync of
the third night is the one that brought the change in.

| Night | Syncs | Minutes they ran | Of them alone |
|---|---|---|---|
| Before: `20261225-065229` | 9 | 274 | 274 |
| `20261227-160857` | 2 | 30 | 30 |
| `20261228-094606` | 3 | 35 | 35 |
| After: `20261228-182228` | 4 | 53 | 18 |
| `20261229-183237` | 1 | 11 | 11 |
| `20261229-225228` | 1 | 11 | 8 |

So a sync ran alone for all of its time before and for half of it after. Over
all ten nights with a sync up to 2026-12-30 it was 108 minutes of 165, in 13
syncs. Seven of the 13 had nothing beside them: two changed a guard, and on the
nights of the other five no second seat was given while the sync ran. The
minutes alone for one sync, 24 before and 8 over those ten nights, overstate the
change, since a sync itself also became shorter, from 24 minutes to 13.

**Seats that stood empty are fewer than the minutes alone**, since a conductor
moves a seat to another repository. The night of `20261228-094606` began with
four, and its conductor took three back within four minutes, so at most 12
minutes of one seat were lost there, though its groups waited on. The first two
nights kept only the pairs they ended with, so theirs are not counted. Each of
the ten nights after held one seat, the sync's own, when its sync started, or
two with a group in the other. Six times a seat was given while a sync ran, and
a group took it within three minutes: 8 minutes of one seat in all, 4 of them on
the first three nights.

## When the night ends

The spec's §8 ends the night: the week's limit, nothing ready and nothing
running, or the owner's stop file, `<run>/STOP`, which `wake` reads on
every wake. Each ends it the same way: launch nothing more, let running
executors reach their own end, then write the report. A relaunch is a
launch too, so `run` and `wait` read the stop file as well: a crashed or
rate-limited group the owner stopped goes back to its wave rather than
starting again. A crashed one's `run` refuses and `result` sends it back;
a rate-limited one's `wait` prints `stop file: yes` and leaves it `window`,
so the runbook sends it back with `tasks back`, or the report would list it
as interrupted.

One group can be ended without the night. A relaunch takes the group's
saved launch again, so `run` first reads each of its issues as a launch
does: one no longer open, or labelled `paused` or `tracking`, or
`question` without `--berserk`, refuses it, and `result` sends the group
back with that reason. On 2026-12-10 the owner paused a frontend target's
flake issue mid-night and its executor was stopped; the dispatcher read the
death as `no result; exit 1` and relaunched onto the paused issue within
minutes, restarting the reproduction the owner had stopped (#1086). A stop
the conductor or the owner makes is told from a crash by a mark:
`dispatch_board.py stop-group <run> <g> --reason <why>` writes
`<run>/<g>.stopped`, before the executor is ended, so `result` reads an
end with no result as `stopped`, after a deny or a `window` rate limit as
after a crash, counts no crash and sends the group back, where a `week` or
`account` end, the whole night's, keeps its own status; a window's `wait`
ends on the mark, and any `run` it meets, a window's or a resume's,
refuses. An issue closed since the launch holds no relaunch where the
group's branch has a merged PR and none open, so the relaunch reads its
own merge. A first launch reads
nothing here, since `wake` read the list moments before; a launch of the
group later in the run clears the mark with its other files.

An account the API refuses outright ends the night as well, as
`end: account`: an `api_error` of 400 or 401, no credit or no valid key,
before a second turn. Nothing in the group was at fault and every launch
would meet the same refusal, so `result` counts no crash and the group keeps
its slot rather than going back marked `OWNER`; run 20261114-081919 read it
as a crash and spent a relaunch on it (#500). It holds every later night of
the run until a resumed run, the owner's word that the account is fixed,
lifts it: before it prints `relaunch`, `resume` sets the group `running`
where the refused session was its first and `relaunch` otherwise, so no
`wake` can read the hold while the relaunch starts, and since the refused
session did nothing, the relaunch is what that launch was. A sync holds no
row, so unless another group's rows keep its run open, the run closes at the
report and the next night's step 0 takes the sync again as a new group. The
report lists it under *Interrupted* with the API's notice and which of the
two comes next.

A night where `wake` names nothing to launch and no background task of
this session is left to wake it is §8's nothing running, read from this
session: what still holds a slot is an earlier dispatcher's executor, whose
exit wakes no task here, so nothing left can change before the report. That
group is reported as interrupted.

`end: held` is §8's nothing running too, with one difference the report must
not hide: a group is ready, and only an *In progress* row holds it, another
session's or one this run could not close. Nothing this dispatcher waits on
will free that row, so it cannot wake past it, and `wake` says `held`
rather than `drained` so that a blocked backlog is never reported as an
empty one. A `lent` night, one with no slot, ends so with no such row: where
`wake` printed a `pool:` line saying nothing launches, the report says the
night's last executor was lent, in that line's words, and names a row only
where a `row …` line does.

No script can read the weekly figure, so `usage` says `not read` and the
limit is ignored, by the owner's decision in the spec's §8. Token Weather's
pause notice can still reach an interactive dispatcher; when it does it is
that limit, read the one way available, and ends the night as §8's weekly
stop does. Whether it reaches a headless one, as a conducted night's is, is
untested.

An executor's row under *Usage* sums `modelUsage`, which holds the whole
session, one entry per model and its subagents included. The envelope's
`usage` holds the last model turn alone, 71399 tokens of a session that spent
1662280, and it looks just as plausible, so it is read only for an envelope
with no model counts and the row says which of the two it came from. The row
carries `total_cost_usd`, and a session on more than one model has a line per
model, since a Sonnet executor's reviewer runs on Opus. A session whose
record was read but left no envelope, none of the three, spent an amount
nothing records, so the row ends with how many sessions it did not count, and
a group whose every such session left none still gets a row saying so: a
relaunched group's figure would otherwise read as its whole cost. A session
with no record at all (`absorb`'s `_unrecorded`, a `run` that exited refused)
is not counted: `result` prints `transcript: not found` for it, and the
report lists the group under *Needs a human* as a crash hand-back or a
pre-launch refusal, adding nothing to the row.

The report is `report`'s English facts written up in `--lang`, in seven
sections, the spec's §10's and *Syncs*, one more on a `--berserk` run (*The
berserk token*) and one more on a night something hung (*A hung command*),
with what only the session saw added:
a refused removal, a refused drop, a failed pull, a failed `record`, the
superseded rows `list` names and a failed verify. It ends with the apply line
every message here ends with.

## Resume

All the run's state is under `artifacts/dispatch/<run>/`, so a dispatcher
that ended — the week, a crash, a closed terminal — loses only time (spec
§9). `start` names an open run rather than opening a second, `interview.md`
says how far the interview got, and `resume` says what each unfinished
group needs next. It adopts only groups this run recorded and refuses one
whose executor is still alive, so it never relaunches over a live session
or a worktree it never forked.

**A report does not close a run that still holds rows.** Step 3 writes
`report.md` on every night, the interrupted ones included, but a run's *In
progress* rows change only through its own `done` and `back`, and a fresh
run would read them as another session's claim. So `start`, given the
task list, reopens a reported run while *In progress* still lists the keys
it recorded for a group it has neither done nor sent back — an interrupted
one, a merge not confirmed in main, a hand-back not yet sent back — and the
report's *Interrupted* ends with the resume line exactly then. The list is
the test, not the run's own statuses: a group whose rows the owner removed
by hand, which `done` and `back` would refuse, holds nothing and closes the
run, and an active group whose worktree is gone holds the run only while
its rows are listed, the report naming it under *Needs a human* so the
owner can clear them. A list `start` cannot read keeps the run open and
says why, since closing on a guess could leave rows to no run. The resumed
night writes `report.md` again, over the first.

**A group handed back on a denied edit resumes once the owner has run its
script**, so the script is the owner's only step (blueprint-harness#602).
The executor leaves `artifacts/handoff/resume.json` in its worktree beside
the script, written by `dispatch_board.py handoff`, which derives the
receipt's name from the script's (`docs/commands/ship.md`, *Dispatched: the
one token /dispatch passes*), but nothing the executor writes lifts a
hold by itself: an executor can write a record, a receipt reading
`applied` and an edit of its own, so trusting them would let a session
release its own hand-back and relaunch itself every wake. The record that
counts is the dispatcher's. `tasks back`, the list's one writer, run after
the executor exited, reads `resume.json` and keeps it in
`artifacts/dispatch/handbacks.json` in the main checkout, printing
`resume recorded <g>: …`, only when the worktree, branch and issues are
the ones this run's `state.json` gave the group and the tree is clean at
the recorded head; it keeps the script's digest and each row's *Depends
on* before and after its marks. Otherwise it prints `resume not recorded
<g>: <why>`, and the group waits on the owner as any hand-back does; a
back drops the worktree's earlier record first, so a refusal leaves none.
A script may edit only files outside the worktree, such as one beside every
checkout, or ones git ignores in it, and then no edit `git status` names can
show it ran after the executor exited. Its receipt is the only sign, so
`handoff` and `tasks back` both refuse such a hand-back while that receipt already reads `applied`: the
executor, or an earlier hand-back, left it.

`board` and every `wake` then lift a recorded group's hold only when all
of these hold, and otherwise `board` prints `resume held <worktree>:
<why>`:

- the receipt's last line is `applied`, and its `head` line is the
  record's (`docs/harness/working-rules.md`, *Hand-back scripts*);
- the record's own run still holds the group as sent back from that
  worktree on that branch, so a record written beside the run's
  `state.json` has to forge both;
- the script is the one recorded, by digest;
- the worktree is on the recorded branch at that head, and `git status`
  names exactly the script's paths, outside `artifacts/handoff/`: the
  tree was clean when the executor exited, so these edits came after it.
  A path outside the worktree, or one git ignores there, is not one
  `git status` can name, so it is left out, and a script with no other path
  asks for a clean tree
  (blueprint-harness#854). A record that names no path at all is the
  script `result` writes for a command (*Waking*), whose edits nobody
  could name, and it takes whatever the tree then holds;
- one group in *Remaining* holds exactly the recorded issues.

The lift puts *Depends on* back as it read before the marks, on either
kind of night, while the row still reads as `tasks back` wrote it; once
someone has edited it, their cell stands, less only the `sent back under
--berserk` words, so any `OWNER` the edit left is a question still open
and an answer that removed one is kept. It changes nothing else: a date, an open
issue, a label and the owner's authorship gate hold as they did, and so does
an `OWNER` the row carried before it launched, which a flagged
night lifted and a plain night asks about again: `board`
prints the `resumed` line only for a group that is ready, and `resume held
<worktree>: <g> is not ready: <why>` for one that is not, so the interview
asks about one a restored question holds. The owner's script answers the
question the hand-back asked and no other.

**A recorded script that failed is replaced, not worked round**
(blueprint-harness#1012). Its receipt can never read `applied` once another
route has made its edit, and no approval of a corrected script moved the
group. So a corrected script, written beside it in the worktree's
`artifacts/handoff/`, is recorded against the same hand-back from the main
checkout with `dispatch_board.py replace <worktree> <script> [--paths
<path>...]`, which prints `resume replaced <g>: <script> for <old> in
<worktree>`. It keeps the record's run, head and rows, and takes the new
script's digest, receipt and paths, the old ones unless `--paths` names
others; its `applied` receipt then lifts the hold as the original's would,
by every check above. It refuses unless the recorded receipt's last line
is `failed`, the tree is still clean at the recorded head, since a failed
script edits nothing, and the new script passes `handoff`'s checks of its
text; its run is the owner's answer, asked as the first one's was.

The record outlives a move of its group in the same run, since `tasks
move` keeps where a back sent the group from, so a script the owner runs
mid-night resumes at the next wake. A resumed group handed back again is
recorded against the cell the lift left on each row, an answer given since
the first back included, which its launch carried, not the marked rows it
was moved with.

`launch --resumed` reuses the worktree rather than forking one from
`main`, which would stand beside the applied edit, and checks the record
again in code whatever `wake` printed, as it re-reads a red `main`. Any
launch of the worktree removes the record, and a resumed one tells the
executor in its prompt that the edits are the owner's to commit, or that a
script editing only outside the worktree, or files git ignores there, left
none: an
executor that ends again before committing leaves the tree as the script
left it, which a kept record would resume on every wake. Nothing loops:
a review finding that lands in a denied path again is a fresh hand-back
with a fresh record, sent back as any other.

A record whose worktree is gone, its pull request merged outside the night,
say, can be neither resumed nor spent by a launch, so `board --run` drops
it and prints `resume dropped <worktree>: …` once. A board without `--run`
is a dry run's and writes nothing, so it prints `resume held` for it.

## An approved pull request

An executor that stops or hands back can leave its pull request open and
green. Its row reads `OWNER`, and the owner's answer may be no more than "merge
it". The label `agent-merge-ok` on the issue is that answer. A conductor (*The
conducted token*) puts it there on the owner's yes, or under the run setting
the owner turns on for a clean, green pull request, and the owner can by hand.
No rule read it before (blueprint-harness#940), so the approved pull request
stayed open.

**The group is launched again on the branch it left**, not merged by the
dispatcher: the executor runs `/ship`'s open-PR row, so the head that lands has
been reviewed and passed step 6 as any other has. The label lifts the hold and
the two questions an executor hands back on (`docs/commands/ship.md`,
*Dispatched: the one token /dispatch passes*), and no gate.

**The label names an issue and no pull request**, so the dispatcher's own
record says which one is meant: `board` and `wake` take the worktree and branch
that a run's `state.json` says a group of exactly these issues was sent back
from. One label is enough for a group of several, since the pull request is
one. They print `approved <g>: …` only when all of these hold, and otherwise
`board` prints `approval held …` with the reason:

- exactly one pull request into `main` is open from those branches;
- the worktree is still on its branch, clean, and at that pull request's head:
  the owner approved what GitHub shows, not work left unpushed beside it;
- `pr-checks.sh` exits 0 on it;
- the group is ready once `OWNER` and `sent back under --berserk` are taken
  out of *Depends on*. A date, an open issue, other text, a `question`,
  `paused` or `tracking` label and the authorship gate hold as they did.

A worktree the owner has removed therefore holds the approval, and `git
worktree add` on that branch at the same path releases it. A helper that opened
one on any branch of origin was rejected: the night keeps every worktree it
hands back, so the case is the owner's own doing.

**One label is one launch.** `launch --approved` reads the label, the pull
request, its worktree and its checks again in code, with the authorship gate and
a red `main` as every launch does; readiness is `board`'s and `wake`'s. It then
takes the label off, so a group handed back a second time waits on the owner
instead of launching on every wake, and a conductor sees an issue without the
label and may ask again. A group the owner's script resumes first loses the
label at that launch too, or it would approve what that executor pushes next.
The issue's timeline keeps who added it and when.

**A launch refused before the label is taken off leaves it**, and that run does
not name the group again; a later night does. One refusal is the exception:
where the launch was refused only because the owner approves what the pull
request changes, and the label went on after that refusal, by the issue's
timeline, the same run names the group again, once. Its state keeps when it was
refused as `needs_approval` and that it had its second try as
`approval_retried`. A label that was there before the refusal, and any second
refusal, wait for a later night. Until then the refusal that asked for the
approval outlived it: on 2026-12-24 an approved, green pull request stood while
its night launched two other groups (blueprint-harness#1373). A timeline that
does not read holds the approval. A launch refused waiting on
GitHub is named again by the same run's next wake (*A GitHub outage*). Every
check comes before that, and three failures after it refuse the launch with a
label already gone:

- `gh` takes the label off one issue at a time, so a failure on a labelled
  issue after a group's first leaves the label on the one that failed and on
  those after it, any one of which is enough for a later night;
- a hand-back store that cannot be written refuses a resumed launch with no
  label left and the script's record still there;
- a `state.json` that cannot be written refuses any launch with both spent, and
  the owner is asked again.

**An approved pull request goes before new work**, whatever either weighs: it
needs a short session and frees what waits on it. It is launched as a resumed
group is, first among those that can start, and still only beside what its
claim does not meet, unless the head approved is one a review read (*Ready to
merge*).

**One that stands is said.** `wake` prints `approval held #<n>: <why>` for each
labelled issue it launches nothing for: the misses above, no free slot, what it
overlaps, a red `main`, or a sync that runs alone, beside which it reads no
label and repeats what the wake before it left. `state.json` keeps them as `approvals_held`, from
which the conductor's `wake` and `status` print
`approved <repo>#<n>: stands, <why>`. An approval given since the last `wake`
is in neither until the next.

Putting a label back was rejected: it is a second write that can fail as the
first did, and no helper here adds the label, or a night could approve its own.

**What is accepted.** But for the second try above, nothing reads when the label
was added, and nothing by whom, so one put on an issue before its pull request
existed counts for it once. Only an
account with triage access can add it, which is the owner and the owner's own
sessions, and no helper a night or its executors run does. An executor that
labelled its own issue would buy one more launch, through the same review and
checks; that is a session setting out to defeat the rule, which
`docs/harness-boundaries.md`, *The guards' threat model*, leaves to the layers
outside the repository.

## Grants

The command grants no agent type and denies every profile under
`.claude/agents/`, because it spawns sessions, not agents (spec §11);
`test_command_grants.py` reads the profiles on every run, so one added
tomorrow fails until it is denied here too. Its denies of the built-in
`general-purpose`, `Explore`, `Plan`, `claude` and `fork` went on 2026-12-06,
with every command's but the sweeps'
(`docs/harness-boundaries.md`, *Agent-type and push entries*). Leaving one out
would refuse nothing: a grant only auto-approves, a tool the frontmatter
does not list stays callable under the permission settings, and only a deny
refuses (`docs/harness-boundaries.md`, *Grant semantics*). `claude` is denied
as a shell command: the only launcher is `dispatch_board.py run`, which
passes the settings' own permission mode and never a skip flag (spec §6.2).
The issue writes are `issue_decisions.py`'s, which writes into a body only the
decision entry's shape, takes off `question` or `paused`, comments, and closes
as not planned or, under `--done`, as completed; `gh-issue-hand.sh`'s; `tasks
split`'s, which files the parts of a long issue (`docs/harness-boundaries.md`,
*Grant inventory and push helpers*); `security_alerts.py`'s, which files,
reopens and comments in its own words alone (*Security alerts*); and
`launch`'s, which takes one fixed label
off (*An approved pull request*); the raw `gh issue edit`, `close`
and `create` denies that held the dispatcher to them went on 2026-12-06 with
every command's but the sweeps'.

The git grants that write are the fork, sync worktree, removal and
branch-drop helpers and `git pull --ff-only`. `sync_pr.py` is granted for
`list`, `verify` and `land-copies`, which merges the one pull request *The copies
of the targets' configs* names and no other. `git log:*` reaches
`--output=`, a file write, which the guard hook refuses into a denied
tree, in every spelling but one the shell computes at run time, and admits
elsewhere, as `docs/harness-boundaries.md`'s *Git argv guard hook* states;
the dispatcher's reads never pass it.
`Edit(artifacts/dispatch/**)` is for the question, answer, rebuild, task,
placement and report files; it also reaches the helper-owned `state.json`,
`result.json` and `tasks.read.md`, which the session never edits, a gap
outside the guards' threat model (`docs/harness-boundaries.md`, *The guards'
threat model*).
`pr-state.sh` is not granted: `verify` reads it inside the helper. Nothing
the night does widens a grant: a refusal nobody is awake to see is what the
guards are for (spec §2).
