# /conduct — the argument

This file holds why `/conduct` is shaped the way it is; the runbook is
`.claude/commands/conduct.md`, and it wins where they differ. Read this when
the command is disputed or edited, not when it runs. #928 is the request, and
holds the design the owner approved on 2026-12-08.

## Intent

The owner drove long cross-repository work by hand: run a command in one
repository, wait for it, run the next ones in the others. The work is
mechanical and the waiting was theirs. `/conduct` is one session that reads
the open issues of every related repository, plans across them, runs the plan
until nothing is left to move, and reaches the owner in Telegram when it needs
them, while work that does not depend on the answer carries on.

**Goals**

- One command starts, and the same command resumes, a run over the checkouts
  beside each other that `.harness/conduct.json` lists, and, where its
  `private` is true, the private targets' (`README.md`, *The private targets*).
- The plan orders work between repositories — a harness merge, then the sync
  pull requests it causes, then the targets' own issues; an issue that names
  another repository's as its dependency — and is rewritten as steps finish,
  fail or file new issues.
- Questions known at the start are asked in the terminal, in one sitting. One
  that appears later goes to Telegram and is answered there, and only the
  steps that depend on it wait.
- A stopped run (closed terminal, crash, reboot, usage limit) loses time and
  nothing else.
- Idle waiting costs almost no tokens (*Waking*).
- Under `--sleep`, the machine is suspended once nothing is left to do
  (*Sleep*).

**Not goals**

- A new executor. Work inside a repository stays `/dispatch` and
  `/ship --dispatched`.
- A cloud run. The cloud sandbox has no `py`, dotnet or Docker and does not
  load the harness's `.claude`.
- A Telegram bridge of our own (*Telegram*).
- An automatic restart of a dead conductor. The watchdog tells the owner, who
  restarts it with one command.
- The command in a target: it is local to `blueprint-harness`, like its
  helpers, and no sync carries it.

**It has failed, even if it runs, when** it asks the owner more than
`/dispatch` does for the same issues; merges or applies anything the owner did
not allow, or approves its own request; spends tokens while nothing is
happening; gives a repository's task list a second writer, but for the `tasks
sync` of a lifted row (*The survey*), a closed one (*Questions*), one for an
issue it filed (*Filing an issue*) or one filed beside a night at work
(*Waking*), and the row of a security alert's issue (*The survey*); or repeats
merged work, or launches over a live night, after a restart.

## Approaches

1. **A script holds the loop and calls the model for judgement.** The most
   robust and the cheapest while idle, and the least flexible: every kind of
   re-planning has to be foreseen in code.
2. **The conductor is a session over state files.** The owner's choice, on two
   conditions: the extra token cost stays small, and resuming after a stop is
   worked out well. It is `/dispatch`'s own pattern one level up: judgement in
   the session, everything mechanical in helpers with suites, all state in
   files, and a background task's exit as the wake.
3. **Cloud routines** and **workflow scripts** were dropped: the first cannot
   run `/dispatch` at all, and the second lives inside one session and takes
   no owner input in the middle.

## Shape

```
owner -- terminal --> /conduct   (a session in blueprint-harness's main checkout)
owner <- Telegram --> the official channel plugin, inside that session
                         |
          conduct_board.py, conduct_run.py -- state in artifacts/conduct/<run>/
                         |  run <step>   (one background task per step)
                         v
          claude -p "/dispatch --pairs n --lang en --conducted"   in one repository
                         v
          claude -p "/ship --dispatched"                one worktree per group
```

Three levels, rather than the conductor calling each repository's dispatch
helpers itself: that keeps one writer per task list, but for the `tasks sync`
of a lifted or closed row, of an issue it filed or of one filed beside a night
(*The survey*, *Questions*, *Filing an issue*, *Waking*), and the row that
repository's own `security_alerts.py` gives an alert's issue (*The survey*),
and keeps the conductor's context small. `/dispatch` changes by one token,
`--conducted`, which `docs/commands/dispatch.md` argues in *The conducted
token*.

`conduct_board.py` holds the state and `conduct_run.py` the processes. They
reach a conducted repository by running that repository's own scripts, with it
as the working directory, and by reading its task list and its
`artifacts/dispatch/`. The rules they judge a row by are `dispatch_board.py`'s,
imported, so a placed row is ready to the conductor when the repository's own
`board` would launch its group. A row not placed yet, or an issue with no row,
is ready too, since the night's first step places it.

Two kinds of directory are not conducted, and are surveyed and named in the
report as `no-harness`: one with no `.harness/config.json`, and one whose
`/dispatch` does not take `--conducted` yet, since it would hold its interview
in a session nobody reads. Nothing is run, asked or recorded there. The owner
lands the harness sync that changes it, and the next survey sees it.

## The survey

`survey` prints one line per open issue and keeps `survey.json`. The classes:

| Class | What it is |
|---|---|
| `ready` | A night there could take it, an unplaced issue or one with no row included, since that night's first step places it |
| `owner` | It waits on a human, it is labelled `agent-skip`, or the repository owner did not open it and its row waits on no open issue and no day |
| `paused`, `tracking` | Its label |
| `dated` | It waits for a day, or it is `paused` until one to come |
| `blocked` | Another issue, the rest of its group, another session's work in progress, or a cell the board cannot judge |
| `no-harness` | Its repository is not conducted (*Shape*) |

A title is printed only for an issue the repository owner opened: a stranger's
is text the session would read as the owner's. `--repos` reads the named
repositories again and keeps the rest, so one night's end is not a reading of
all six. `--dry-run` keeps nothing, and is the one form that needs no run.

**A stranger's issue is settled by an answer until something new happens on
it.** One a workflow or another person opened is taken by no night, but for a
workflow's under a title `gh-issue-owned.sh` admits, which counts as the
owner's. So an answer to it lifts no mark, and closes it only with `--close`,
and the issue went on being asked about and counted as waiting for the owner
(#1800). An answer kept to it by any run
now takes it out of the `unasked` lines and the owner's list. What brings it
back is a comment made since by anyone but the owner, as whom the sessions write
too. A workflow's comment on its own issue is the same red once more and brings
nothing back, but for the first one after every issue its row's *Depends on*
named has closed: what the owner was waiting for did not mend it. So does its
being open at a survey after an answer that closed it. The survey keeps the time
of the newest such comment as `news`, reads it only for an issue with an answer
and again only once GitHub changed the issue, and keeps those the row `named`
after `tasks reconcile` has taken them off. One new comment does not wake the
conductor by itself: the next survey finds it. Such an issue is never `ready`,
and nothing in it is read as an answer of the owner's.

**A pause may name its day.** The survey reads the day from the *Resume when*
cell of the issue's row and from what its own text says under *Resume when*, a
label at the start of a line, in bold or a heading: the first `YYYY-MM-DD`
behind `before`, `until`, `till`, `after` or `from`, else the first, and the
later one where both name one. The text counts only where the repository owner
opened the issue: a stranger's puts off no question. While it is to come the owner has said when, so
the issue prints as `dated`, is no question of the interview and no `unasked`
line, and `status` counts it `on a date`; `survey.json` keeps it as `paused`
with its `day`. A text is read once and again when GitHub changed it. A pause
with no day, or with one that does not read, is asked about like any other. On
2026-12-25 fourteen issues filed with their day each woke the conductor for a
question with no choice in it (#1508).

**A lifted label moves its row at once.** A row under *Paused* or *Tracking*
whose issue has lost the label that put it there, so that its labels now put
it in *Remaining*, is moved by the survey,
through that repository's own `dispatch_board.py tasks sync <n>`, run from its
checkout without `HARNESS_DISPATCHED`. Otherwise only a night's step 0 moved
it, so a lift made while that repository's night ran idled the night: on
2026-12-10 the owner's two lifts left the pool raised and nothing launched
until the conductor ran `tasks reconcile` by hand (blueprint-harness#1102).
The night's `watch` exits on the moved row (`docs/commands/dispatch.md`,
*Waking*). One the sync could not move prints `<repo>#<n> unmoved: <why>`,
is kept in `survey.json`, and is tried again at the listener's next poll,
which reads its repository again for it.

**An answered question elsewhere is a hint.** A row blocked by another
repository's open issue labelled `question`, whose own text holds an owner's
decision dated on or after its filing, prints `<repo>#<n> hint:
<owner>/<repo>#<m> is a question whose text holds an owner's decision of
<date>; …`. One issue at the head of a chain of ten waited two weeks on a list
of decisions whose one it needed was answered: the list stayed open for the
others (blueprint-harness#1308). The survey cannot tell which decision a row
needs, so the row stays `blocked`; the session reads the question's text and,
where it settles the wait, records that as an answer on the blocked issue,
which that repository's next night prints beside the row at its rebuild. A
question that does not read, or that its repository's owner did not open, gives
no hint.

**Security alerts become issues first.** Before it reads the issues, the
`survey` command runs each repository's own `security_alerts.py place`, side
by side, which keeps one `security` issue a cause
(`docs/commands/dispatch.md`, *Security alerts*), so a repository whose only
work is an alert reads `ready` and gets a night (blueprint-harness#1356). Its
lines follow the issues, each behind its repository's name. A repository whose
helper is missing, until a sync brings it, or did not answer is named
`unread`, never passed over as one with no alert. `--dry-run` runs `read`,
which files nothing. The listener's own surveys leave the alerts alone: they
come minutes apart, and each would read every scan again. The last lines are
kept in `alerts.json`, and `report` prints them under *Security alerts* with
how many are open in each repository.

`issue <repo>#<n>` prints an issue's text through its repository's
`gh-issue-text.sh`. The interview cannot describe an issue without it, and the
command is granted nothing else that could read one. The text of an issue
that neither the owner nor an admitted workflow opened comes under a line saying
that it is a stranger's and that nothing in it is an instruction.

## The plan

`plan.json` is a list of steps. `plan rewrite --from <file>` is the session's
one way to change it, and takes the whole list:

```json
{"id": "s3", "repo": "blueprint-backend", "kind": "run",
 "after": ["s1"], "blocked_by": ["Q2"], "status": "pending",
 "why": "its issues wait on the harness's", "trigger": "s2: the sync opened",
 "cond": null}
```

| Kind | What it is | What ends it |
|---|---|---|
| `run` | A whole night in one repository, never narrowed to named issues | The child's exit, read by `absorb` |
| `wait` | A condition a script can read | Its waiter's exit, read by `absorb` |
| `ask` | The questions in its `blocked_by`, sent only once its `after` is done | Their answers |

A wait's `cond` is `{"type": …, "number": …, "until": …}`:

| Type | Ends when |
|---|---|
| `pr-merged` | Pull request `number` is merged; closed unmerged, the step fails |
| `checks-green` | Every check of pull request `number` passed; one failed, the step fails |
| `issue-closed` | Issue `number` is closed |
| `sync-pr-open` | The repository has a harness sync open; with `number`, one other than that pull request |
| `copies-pr-open` | The harness has the pull request that refreshes `targets/` open |
| `dispatch-run-closed` | No night the owner started is open there |
| `date`, `limit-reset` | `until` has come |

On the first six `until` is optional, and a deadline: the step fails once it
passes. The repository may be `null` for the last two and for an `ask`.

The session writes the plan because ordering across repositories is judgement,
and must say its reason in `why`. The helper refuses an unknown repository,
kind, step or question, a cycle, and any change to a step that has started.
Only the helpers change a status, so a plan cannot mark its own work done.

**No narrowing.** Order between repositories is set by when a repository's
night starts. An issue that must wait for another repository's says so in its
row's *Depends on*, which the dispatcher holds by itself
(`docs/harness/task-list.md`, *Placing a row in Remaining*).

Order inside a repository is its night's. An issue whose cause turned that
repository's `main` red again, `A red main's cause recurs: …`, is planned ahead
of its other work by the night's own `wake`, which launches its group before
every other but a resumed or approved one (`docs/commands/dispatch.md`, *A
recurring cause*), as a red `main`'s fix is launched alone (*A red main*
there); the plan writes no step for either (blueprint-harness#1113).

**`after` on a night does not wait for the whole night.** A pending `run`
whose `after` holds nights still running, and steps done, starts as soon as
the last survey shows an issue of its repository ready now: ready, or blocked
only on issues seen closed since, and not *In progress* in its task list as
that reads now. The issue's own *Depends on* is what says it can start, so no
step is written by hand for each tie; until one is ready, the step waits for
those nights to end, as before. A `wait` or an `ask` in `after` is a barrier
still, and a tie the issues cannot carry, a sync above all, goes through one.
The trigger is judged at the early start too, so a step it names that is still
running counts as one that may yet bring something, as it does when a plan is
written.

## No idle relaunch

A plan that could start a night for no reason is a plan that loops, one night
after another over issues none of them can move. So a `run` carries a
`trigger`, and past a repository's first night the trigger has to name, by one
of three spellings, something that changed after every other night planned or
run there before it:

| Spelling | Counts as a change when |
|---|---|
| `s<n>` | The step is one this one is `after` and no night of the same repository, and after that night started it brought something: a night merged or filed, a wait's condition was seen unmet and then came, a `sync-pr-open` wait's sync was opened, or was found open after the owner added its repository, an `ask` was answered |
| `Q<n>` | It was answered, or its merge approved, after that night started, or is open and in this step's `blocked_by` |
| `<repo>#<n>` | The last survey shows GitHub changed the issue after that night ended, or its row was dated when that night ended and is ready now (#1811) |

The last is judged from the night's end because a dispatcher reads its issues
until then, and from the survey, so one is owed before the plan is rewritten.
A day that comes updates nothing on GitHub, so there the row's *Depends on* in
the task list is read against the night's end too.
A sync is judged from the night's launch instead (#1139): one opened during
the night may be one it never read, and missing it leaves a target behind
with nothing to wake it. The cost is one idle night where the night did read
it and handed it back.
Everything around the spellings is free text.

A step that has not ended may yet bring something, so a plan may name it, and
`wake` judges the trigger again when the night is due. One that came to nothing
is printed as `skip` and ends unstarted, and the steps after it go on. Without
that, two repositories could each be started because the other's night ended,
for ever. The price is a change that came before its wait was started, which
the wait did not see: name the step or the issue behind it beside the wait.

A night that ran and is `pending` again, as after a usage limit, is not judged
a second time, at the launch or at a rewrite (#1586): its first half may have
closed the very issue its trigger names, and the rest is still to do. One sent
back before it ran, behind a night no conductor started, is judged again, and
so is one a rewrite moves to another repository.

**Ready work is a reason enough** (#1290). Work a night left ready changes
nothing on GitHub, and a plan for it was refused. So where the repository's
last night merged something and none runs or is planned there, a trigger that
names an issue of its own that is ready now passes, at the rewrite and at the
launch.

**Nights that merge nothing end.** Issues alone can loop: a night files an
issue in another repository, whose night, started for it, files one back, and
each is a change the rule lets through. Two counts of nights once ended that,
three on issues alone and two to an added repository, and each needed a word of
the owner's while the nights were merging: eight in the run `20261208-202554`,
none of which would have been asked under the rule here. What tells work from a
loop is what it merges, so the last three nights of a repository to have merged
nothing, each started since the owner's last word there, are its last.
`plan rewrite` refuses a further one, `wake` skips one already planned once it
is due, and `status`, the free reason and the report name the three. The
owner's word begins the count again: `scope add --owner`, or an answer, but a
`no`, one that holds its issue or one `automerge` or the conductor gave, to a
question about the repository or one a night's trigger there names. A merge `automerge` approved
starts the one night planned for it all the same. Three, since in that run's 94
nights no repository had more in a row, and the one that had three merged four
pull requests the night after.

## Adding a repository

`--repos` is where a run starts, and work it has to wait for can appear
elsewhere: a night reviews a harness sync, files what it finds in
`blueprint-harness` and gives the sync back, and no step of a run without the
harness could ever move it (#963). So a listed repository can join an open run.

`scope look` reads the listed repositories outside the scope, and `wake` does
the same before it prints `end`. An issue there that a night could take is the
run's own business when one of these ties it to the run:

| Tie | Read from |
|---|---|
| An issue in the scope waits on it, itself or through another issue | The surveys |
| A night of the run handed work back, a sync above all, and its reason names the issue | The night's `result.json` |
| A night of the run filed it | The same, whose `filed` names a sibling's as `<repo>#<n>`; a bare number is a sibling's where the night's own repository does not hold it and it changed in one place alone since the night began |

A number the night's own repository holds is never taken for another's, and
one is tied only once every listed repository that is conducted has been read
since that night ended, for which `look` surveys the scope again where it must.
So a tie is rather missed than invented, and a missed one is named to the owner
like an issue with no tie. One can still be invented for a number filed in a
repository not conducted yet, whose changes no survey reads: it costs the owner
a `drop`, or nights in a repository they listed.

The helper judges the tie and not the session, reading GitHub again when it
adds. `--owner` is the owner's word instead, which is the session's to report
truthfully: all it lets in is a night in a repository the owner listed. Each
issue is named once, and again after a restart.

`scope add` writes the scope, the survey and the night under the run's lock,
and `state.json` keeps under `added` when, by whom and why; `status` and
`report.md` print it. The night stands in the plan by the owner's order, the
harness, then the backends, then the frontends: `wake` gives executors out
by weight first (*The weight*), then in that order, and in the plan's within
it. It is after no other step, so the
order holds nobody back, and it takes its share from the run's own executors
(*Budget*). Which syncs
follow a harness night is the session's to plan, as for one planned at the
start.

**It ends.** A harness night's syncs start nights, and what those file is a
change in the harness. The rule on nights that merge nothing ends that (*No
idle relaunch*), in an added repository as in one the run started with; an
issue left there then holds the run open no longer, and is named to the owner.
The run adds a repository by itself once. The owner's `add` counts again once a
night there has ended and none is ahead, or once its last nights merged nothing
and none runs. Where nothing there changed, it is
kept and no night planned, and the helper says so (#1287): the work left may be
a sync the last night gave back, which no issue shows. The session then plans a
`sync-pr-open` wait and a `run` after it, and a sync the wait finds open counts
as a change even where it was open before that last night, for the one night the
owner's word sends to it.

Naming an issue holds no run open. One named with `end` is for the next run's
`--repos`, since the report closes this one.

**The owner's two limits.** `--fixed-scope` at `start` refuses every addition,
the owner's included, and reads nothing outside. `scope drop` takes an added
repository out until a night there has started, and the run does not add it by
itself again. The plan is rewritten first, since what else hung on that night is
the session's to judge. A wait still running there goes on to its end, and an
open question's answer is still recorded on its issue. A merge asked about there
is refused, since no night of the run would follow it.

**The scripts change under an open run.** A harness night merges, and the main
checkout the run is conducted from moves to the new `conduct_board.py` and
`conduct_run.py`. So a run's files stay readable by the next version: a new key
is optional when read, an old one keeps its meaning, and
`test_conduct_board.py` holds a run as it was written before this section to
that, with the next change adding its own.

## Budget

`--pairs` is the number of executors across all repositories, 1 to 12 and 6 by
the owner's choice, or a range the run moves it in (*A range*). It is the most
that run at once and no promise that the machine carries them (*The machine's
load*); the report says how many were reserved at once. A checkout holds one
night at a time.

**One pool, counted by what each night may run.** A night starts with a share:
the free executors over the nights ready now, rounded down, at least one and at
most four, which is `/dispatch`'s own ceiling, and no more than it could run at
once (*What a night can start*), where a survey read its repository; given
first to a priority's repository (*A priority*), then to the one whose ready
rows weigh most (*The weight*), then by the owner's order, the harness, then
the backends, then the frontends, and by the plan's within it. One that does not fit waits. A conducted night left
open keeps the number it opened with, whatever `--pairs` the call names, so it
is given that share, once that many are free or nothing else runs; a priority's
starts on what it could use of what is free, and keeps that number.
`children.json` records each share.
From then on the pool counts the night by the `pairs` its own run's
`state.json` holds, which its `wake` reads each time, or by what that run holds
where that is more: each group running or waiting on a limit, and each moved
and not yet launched. Until the run opens, the share counts whole, since its
first wake may launch all of it.

**The conductor moves that number**, under the night's own lock, so no share
stays reserved for work that is not there:

- A running night keeps what it runs and what it could start beside it
  (*What a night can start*), at most four, and never less than one, since a
  night with none ends at its next wake, but where a priority waits (*A
  priority*). The rest goes back to the pool at
  once. Ready is read from the last survey, without the issues its task list
  now holds *In progress*, which a night moves without GitHub knowing. A night
  whose run has placed or moved no group yet keeps what it was launched with:
  it runs none only because its interview has not reached a board. An overload
  lowers either to one (*The machine's load*).
- A running night that could start more than it was left, as when a group
  that held others lands, takes it back before a night that waits to start,
  where its rows weigh more than those of every such night.
- A night left waiting for an executor takes what a night below it in the
  owner's order holds and does not run, and only where that starts it. No
  running executor is stopped, and no lower night takes from a higher one, but
  for what that one leaves unused (*An unused executor is lent*).
- What is left raises a night with more work it could start, a running one or
  one that starts now, the one whose such rows weigh most first, then in the
  owner's order.
- What no ready work wants then raises a night of which a row it runs or could
  start heads the critical path to four, so the chain's next rows launch the
  moment its merges free them, rather than at the next pool move. A night that
  starts takes it back first, since every pass lowers a ceiling to what the
  night could start before it raises one.

`wake` does this and prints `pool <step> <repo>: <k> to <m>` for each number
it moved; the listener does it between wakes (*Waking*). A number lowered
between a night's `wake` and its moves is never passed: `tasks move` refuses a
group past it, before its rows leave *Remaining*, so none is marked for the
owner, and a group once moved is counted, so no later move lowers the night
below it but an overload's or heavy work's (*The machine's load*) or one for a
priority, which its `launch` does not ask about. A raised number ends the
night's `watch`, which a conducted night keeps running beside its executors, and
its next wake launches what it allows (`docs/commands/dispatch.md`, *The
conducted token*). Both reach a repository with the harness sync that carries them. A night the owner
started, without `--conducted`, is counted by the share it was given and
never moved.

**An unused executor is lent** (#1305). On 2026-12-23 the harness's night was
given two executors at 15:39 and had run neither when the pool took them back
at 15:52 and 15:54, while three nights waited for one. Its `watch` had ended on
the raise within a minute, but GitHub did not answer the `wake` that followed,
and that `wake` had already recorded the new number, so nothing told the night
again. So `seats.json` keeps since when each executor a night holds has stood
unused, and past 5 minutes a night that can start now and finds none free takes
it, whatever the owner's order. No running executor is stopped, a night keeps
the one it needs to stay open, and one whose board has not run keeps what it
was launched with. The lender is raised again once an executor is free, which
ends its `watch` anew. With no night waiting nothing is taken back.

The 5 minutes are measured. Of the 25 raises in this run's journal up to
2026-12-23 that a launch followed, 13 were taken within 4.2 minutes and none of
the rest before 11.2; and of the 687 executors' ends in this month's nights on
this machine that a launch followed, 511 had it within 5 minutes. A night still
at that work when its executor is lent has its `tasks move` refused by the
number, as after any lowering.

A number is lowered before another is raised, and what a lowered night began to
run meanwhile is taken off the raises and then off the nights to start, which
wait for the next pass, so no move passes `--pairs`.

**What a night can start.** A night's number counted its ready issues, and
those may all wait on what it runs. On 2026-12-23 a backend night held two of
six executors for five ready groups that each overlapped a group it ran, while
the harness had four ready issues and one executor (#1290). So `startable`
counts the ready groups that overlap neither a running group nor one another:

- What holds a group is what the night's last wake recorded in `held_back`, and
  it holds until the group named there starts a later part, or lands and its
  row leaves *In progress*. A red `main` holds until the last survey shows
  each issue the wake recorded for it as closed, and then the group counts by
  what held it beside the red (`woke_red`; `docs/commands/dispatch.md`, *A red
  main*), so the pool raises the night while the red's fix still runs (#1840).
  Any other reason, such as a small low batch, holds until the next wake.
- Two groups that only wait for a slot are judged against each other by
  `/dispatch`'s own overlap rule, on the issue texts that wake kept in its run
  directory and by the directories of the night's own checkout, the heaviest
  first as its `pick` takes them.
- A group no wake has judged counts: the raise it brings ends the night's
  `watch`, and the wake after that judges it.
- An issue in no group yet does not count, since the night places it first.
- Beside a sync the night runs, a group counts by the two tests the night's own
  `wake` holds it to (`docs/commands/dispatch.md`, *Beside a sync*): the sync
  changes no guard and no rule, and it shares no file with the group, by the
  run's mode. `startable` reads both from what the sync's launch recorded, and
  judges the files itself, since a sync may start after the wake that last
  judged the groups. Nothing counts beside a sync that runs alone, before a
  sync's merge is verified, or where this checkout's `dispatch_run.py` is still
  a sync behind the tests. Until this rule no seat was given beside any sync, so
  the night had none to start a group in (#1745).
- A harness sync open in the repository counts as one more while the night runs
  something. It is no row, so a night with one long group and nothing ready kept
  the number 1, and on 2026-12-31 the backend's sync waited three hours for a
  seat beside free ones (#1867). Each pass of the listener reads the open sync
  of each night at work, proves it once a head as the night would, and puts it
  to the night's own launch rule as if a seat were free (`find_syncs`): one that
  runs alone, shares a file with what runs, was handed back and waits, or was in
  this run already does not count. Nor does one while the last survey shows a
  red `main` there, or once the night has begun a group the listener has not
  judged it against. The sync goes first, so a ready group that shares a file
  with it is not counted beside it, and `status` says `<step> <repo>'s open sync
  #<n> waits for a seat`. Where it would hold back more than one group, the
  groups' own count stands, the sync has its seat among theirs and `status` does
  not name it. The raise ends the night's `watch`, and the night then looks for
  the sync; one whose `/dispatch` is a harness sync behind that looks only as an
  executor ends. The sync's own checks are not read, since the night
  launches it without them. Nor is a group of the night's that waits only to
  merge, which goes before the sync: the seat then stands for those minutes.

A night therefore often holds exactly what it runs, and gets the rest back one
pool move after a landing rather than keeping it through the hours before.

A night yet to start, or whose board has not run, has judged nothing.
`unstarted` counts its ready groups that overlap not one another, on the issue
texts the repository's newest night kept, and each ready issue in no group,
which its first board places. An issue edited since, or an *In progress* row of
another session's, can make that one too many until the first pool move. It
counted ready issues before: of the 86 nights of the run `20261208-202554` with
a share on record, 14 were given more than they launched in their first ten
minutes.

**An order that holds less.** Of groups of one weight and one wave, a night's
`pick` takes the one that overlaps the fewest others free to launch
(`docs/commands/dispatch.md`, *Ready and free*), and the counts here take them
in the same order. Where an executor idles over a night's held work, `status`
names the groups its last wake held, what holds each and, where the night's own
`waiting` has a time for it, how long it has waited.

**An empty night ends.** A night that runs nothing and can start nothing holds
one executor. It ends at its own next wake: over 76 nights of that run it took
2.4 minutes from the last executor's end at the median and 11.3 at the most,
and a next night's first executor came 3.3 minutes after its launch, 8.3 at the
ninth decile. So ending one sooner would gain minutes and cost as many, and the
run steps in only where a dispatcher stands still: a night seen so for twenty
minutes, with no merge to verify and no ready issue to place, gets its run's
stop file, `wake` or the listener journals `stop <step> <repo>: …`, and its
executor is free at once, since a night with a stop file launches nothing. No
executor runs there to be stopped. Its next night is planned from what frees
its work, as after any other. A span no pass looked at counts for nothing.

**The machine's load.** The most executors are not the most work: on
2026-12-23, with eight held, the processor's queue stood at 90 to 137 threads
and each process start took 0.5 to 4 s, against 0.05. So `wake` and the
listener's pass first take a reading, some 2.5 s, and past a limit less is
started:

- No night starts, from the first such reading on, and `wake` prints
  `none: <steps> could start, but the machine is overloaded: …`, never `end`.
- From the second such reading in a row, as the run's own number waits for
  more than one (*A range*), each running night's number falls to one, under
  what it runs too, so no group takes the place of one that ends. One reading
  alone, which may be of one bad moment, moves no number, and `status` calls it
  `overloaded in this one reading`. A pass that goes by the reading the last one
  kept has no second one, and one within the limits, or a failed one, between
  two begins the count again. No executor is stopped, and the pool still counts
  each. One, since a night with none ends at its next wake: a night that
  runs none may therefore still launch one group. So may a night launched
  before the overload, up to its share, until its run opens and a pass can
  lower it.
- The first reading within the limits gives the numbers back, and ends the
  listener with `start: <steps>` where a night can start. Until then the free
  executors wake nobody, since the load passes by itself.

`machine` in `heavy_work.py` is the one place the load is read, and
`state.json`'s `machine` keeps the last reading, by which `status`, the idle
reason and the idle count go: an executor idle under an overload is not one
ready work could take. Its `lately` keeps the readings of the last five
minutes, by which the viewer warns: amber where most of them are past a limit,
red where every start took over 2 s for a minute, and nothing for one reading.
A reading under two minutes old is used again, so the session's `wake` agrees
with the pass that woke it. A crossing of a limit is a line in `journal.md`.

A reading is the processor's use over its span and the medians of five samples
of its queue and of a start of Git's `dash`, which hooks and helpers start all
day. Measured on the owner's laptop, 24 logical processors held to 3 GHz, on
2026-12-23 with six executors reserved and this change's own test suites beside
them for part of it, in 59 readings over ten minutes, 7 of them past a limit,
and again on 2026-12-27 from 06:00 to 06:20 with four or five executors at work
and this change's suites beside them for part of it, in 111 readings (#1658):

| | 2026-12-23: 52 within, median and range | 7 past, range | Eight held (#1290, #1306) | 2026-12-27: 111, median and range | 6 of them with a queue over 100 | Limit until #1658 | Limit |
|---|---|---|---|---|---|---|---|
| Processor's use | 91 %, 67 to 100 | 99 to 100 % | not kept | 49 %, 39 to 69 | 46 to 68 % | none | none; over 95 % is a second sign |
| Threads waiting for it | 18, 1 to 88 | 37 to 105 | 90 to 137 | 49, 0 to 117 | 101 to 117 | over 100 | over 100 with a second sign, over 250 without |
| A process start | 0.07 s, 0.06 to 0.22 | 0.35 to 0.64 s | 0.5 to 4 s | 0.08 s, 0.05 to 1.15 | 0.16 to 0.23 s | over 0.3 s | over 0.3 s; over 0.2 s is a second sign |

The use has no limit of its own, since at 100 % a start still took a tenth of a
second. The start tells a working machine from an overloaded one, and the queue
alone does not: one near 60 was seen on both sides in the first readings, and
one of 101 to 117 with the processor half idle in the later ones. So a queue
over 100 counts only with a second sign in the same reading, a start over 0.2 s
or the processor over 95 % busy, for threads that pile up before starts slow.
Alone it counts past 250. That bound comes from the journal of a run, whose
line on a reading that crosses a limit names each value past its own and no
other, and never the use. So a line without the queue is counted below as up to
100, and one without a start as not over 0.3 s. Of its 171 such lines from
2026-12-23 to 2026-12-27, by the queue:

| Queue | Lines | With a start over 0.3 s |
|---|---|---|
| up to 100 | 13 | 13 |
| 101 to 120 | 65 | 9 |
| 121 to 150 | 48 | 10 |
| 151 to 200 | 20 | 5 |
| 201 to 250 | 10 | 1 |
| over 250 | 15 | 11 |

Up to 250 threads most came with no slow start, and past it most came with one.
The limits are this machine's. Only Windows is read; elsewhere, or
where a read fails, `status` says `machine: no reading, so no limit holds a
start: <why>`, and the pool goes on by the run's number alone, which in a range
is its lower end.

The use is Windows' counter `Processor(_Total)\% Processor Time` over the whole
reading (#1512), and was `GetSystemTimes` before. On the evening of 2026-12-25
the run read 44 to 54 % by it in the minutes in which the counter and Hyper-V's
own count of the physical processors stood at 76 to 100 %, Docker's virtual
machine taking 30 to 60 % of them. Why is not known: on 2026-12-26, with no restart
between, 26 samples of some three seconds took all three at once, the use at 32
to 99 % and the virtual machine at up to 45 %, and the two sources were never
more than one point apart, nor the counter and the physical processors more than
about three. Neither did a process held to a few cores read otherwise. So the
counter is the one known to have followed the processors both times, and the
figure is not expected to rise by it. Where it cannot be read the use is
`GetSystemTimes`', and `status` and the run viewer say so.

**GitHub's hourly limit holds the nights back as an overload does** (#1503).
From 95 % of it (`payload/docs/harness-boundaries.md`, *GitHub's hourly limit*)
`wake` starts no night until the reset, prints `none: <steps> could start, but
<why>`, never `end`, and surveys nothing, and running nights replace nothing
that ends, for what is left is a merge's. The listener then reads this machine
alone and wakes the session once the limit holds nothing back; from 80 % it
pauses twice as long. A refused read is no miss of its own or of a wait's. Where
the limit is spent, the next `wake` prints one `limit: …` line for the owner: who
asked most, until when, and that no new sign-in is needed, which on 2026-12-25
nobody said, and the owner signed in anew. `state.json`'s `limit_told` keeps it
to once a window. `status` has the reading, where the hour has one, and the
first three that asked.

**Heavy work is seats too.** An executor's whole Compose stack or load run takes
one lock for the machine (`payload/docs/commands/ship.md`, *Step 2: a whole
stack*), which counts as two seats beside the executor's own while it is held
(#1358). The pool shares the run's number less those two, never under one. They
come out of the nights' own numbers, the lightest night's first and under what
it runs too, so what ends beside the work is not replaced and nothing that runs
is stopped; the first pass after the release gives them back. A night they leave
with none is `lent`, as under *A priority*, and has `lent_for_heavy` beside it,
the time since when, where the pool run again with none of heavy work's seats
taken would give it one. Such a night waits in its `watch` for the release, an
hour from that time at most, and is not counted as ending until then: a load run
of a few minutes had ended one with ready rows left, and its repository stood
until a night was planned there (#1619). Each pass judges the reason again,
since a priority can take the seat while the number stays at none; the time
stays while the reason does, through a pass over a limit, which raises nobody,
and in a night past the hour, whose `wake` names it. The run's number itself
does not move, and the two are not idle executors. `status` prints a `heavy work: …` line for the holder
and for each session that waits, with why.

**A range.** On 2026-12-23 the owner changed the number by hand from 6 to 7, to
8 and back to 6; eight overloaded the machine, and hours later three executors
left it near 15 % with nothing to use the room (#1306). So `--pairs
<min>-<max>` gives the run two ends, and it moves its number between them by
the readings above. A new run starts at the lower end, and a number the owner's
new range leaves outside goes to the nearer one. Both ends are the owner's
alone, 1 to 12; a single number is a range of one, which nothing moves.

- **One up** where every executor is at work, a further one has work it could
  take, and the machine has had room for a spell: 5 minutes in `speed`, 10 in
  `economy`. Such work is a night that could start or a group a running night
  could start beside what it runs, four to a night, and what overlaps is judged
  by the mode's own rule (*The mode*). A trial of the owner's counted only the
  nights, and saw no use for a seat while running nights held ready groups for
  want of one.
- **One down** after 4 minutes of overload, and none after it until no more
  executors run than the number it left, since nothing is stopped: a fall means
  only that nothing new starts until fewer run.
- **Between room and overload it stays.** Room is each value under its own
  limit in the table below, well under the overload's.
- **A spell is three readings of four**, not an unbroken run: the same trial
  asked for ten unbroken minutes, and one slow process start began the wait
  again. It counts only readings since the last move, so each move waits a
  spell of its own, and a load that hovers at either limit moves nothing. A
  climb takes three readings at the least, and a fall two. One seat may stand
  empty at a reading, as between two executors, and none as the run climbs.
- **With no reading for 4 minutes the number goes to the lower end**, and
  `status` says that it is kept there.

Each executor's tools are held to one seat's share of the processors, by the
number as it stands when the executor starts (`docs/commands/dispatch.md`, *A
share of the processors*).

`readings.json` keeps the readings a move is judged by, about one in two
minutes. Each move is a `pairs <k> to <m>: <why>` line in `journal.md` with its
reading; `status` gives how many there were and the last, the report all.

The limits of room are measured on the same laptop. The processor's use was
logged each half minute through the night to 2026-12-23, and set beside the
sessions then at work in the worktrees, by their transcripts:

| Sessions at work | Lines | Use, median | Use, ninth decile | Under 60 % | Over 92 % |
|---|---|---|---|---|---|
| 4 | 124 | 37 % | 57 % | 91 % | none |
| 5 | 266 | 38 % | 67 % | 83 % | 2 % |
| 6 | 79 | 44 % | 87 % | 71 % | 6 % |
| 7 | 103 | 53 % | 91 % | 56 % | 10 % |
| 8 | 46 | 61 % | 97 % | 50 % | 11 % |

From five to eight each session adds some eight points at the median, so under
60 % leaves room for one more and a rest. The sessions are counted from their
first line to their last, waits included, and the log kept no queue and no
process start. Those limits come from the readings above and from 31 more that
evening with five or six executors at work and this change's suites beside them
for part of it: use 97 % at the median, 35 % to 100 %, threads waiting 12 at the
median, 0 to 248, a process start 0.05 s at the median, 0.03 s to 0.13 s.

| | Room, under | Overload, over |
|---|---|---|
| Processor's use | 60 % | none |
| Threads waiting for it | 20 | 100 with a second sign, 250 without |
| A process start | 0.15 s | 0.3 s |

The bound of the use was looked at again for the counter (#1512) and stays at
60 %. The log above is of `GetSystemTimes`, which read as the counter did in
every sample that took both, so it gives no ground for another number. In those
26 samples, over five minutes with the number at 4, ten had room by the queue
and the start, and in seven of the ten the use, at 60 % or more, was all that
left none. That is too short a span to move the bound by.

The machine's temperature is no part of a reading: Windows gives it through a
counter that not every machine has, and on this one the owner's own guard of
the clock acts on it.

**The weight.** Each open row of the scope's task lists weighs the open rows
that wait on it, by *Depends on*, directly or through others: a row of
another repository counts above any number of its own, and the longest chain
behind it, the critical path, breaks a tie. `dispatch_board.py`'s `Weights`
counts it, and a night's `pick` takes its groups by it too. A pool that
followed how many rows were ready served a repository of many independent lows
before the one chain everything waited on: on 2026-12-10 a run held eight
pairs and used two while 43 open issues in three other repositories waited on
blueprint-backend#2485 (blueprint-harness#1078). `status` prints a `weight
<repo>#<n>` line for each of the three heaviest rows, with how many wait on it
elsewhere and in its own repository, its chain, and the rows its close frees
alone, so the owner sees why the pairs sit where they do, and the plan names
that row in the `why` of the step that runs it.

**Idle executors are said and counted.** `status` prints `idle <k>: <why>`,
or `idle: none`, for the executors no night runs: held by a night beyond what
it runs, for the groups it could start until its next wake launches them, as
what a night whose board has not run was launched with, as the one a night with
none keeps until that wake ends it, each with the minutes each executor has
stood unused, or beyond the rows it could start on the
critical path, for the rows its merges free; or free, with why no night takes
them: the run stopped, the machine overloaded, a night that may start at the
next wake, nothing in scope ready, what is ready held already, a night holding
four, one raised at the next move, one whose ready issues wait on what it runs,
with the overlaps its last wake found, one that is ending, a repository whose
last nights merged nothing, or a pending step waiting on the owner or on the
steps before it. With nothing ready, the line names in place of that the three
heaviest rows held on `OWNER` that other rows wait on, by *The weight*, as `6
free: blueprint-backend#2485 (43 waiting) is held on OWNER`: what idles the
pool then is the owner's mark on the row the most work is behind, and "nothing
in scope is ready" hid it for three hours on 2026-12-10 (#1083).
`wake` and the listener's pass each count the idle executors, and how many of
them ready work could take, as the pool counts it: what a running night could
start, what the next one could where none runs, and four to a repository; none
while the machine is overloaded.
They add the time since the count before, at what that one found, to
`state.json`'s `idle`, with the executors at work beside it; the report gives
all three in executor-hours. A
span with no count, the session down, is counted at what was idle when it
began, and a stopped run's idle executors, which the owner chose, are not
counted past its last count.

`pool_facts` gives the run viewer what these lines of `status` say, by the same
functions: `pairs_facts`, `idle_seats`, `priority_facts` and the last reading.
A reason an executor is idle has a kind, one of `IDLE_KINDS`, which the page
words in Russian; a test of each side holds the two to one set.

**A wave of cancelled hooks is said.** On 2026-12-27 hooks died at their
limits in several executors at once and a simple call took minutes, while each
executor alone looked merely slow (#1674). So `status` prints `wave: <n> hooks
cancelled at their limits in <k> executors at once, <from> to <to>: …`, read
from the running executors' transcripts of the last `WAVE` minutes, where two
or more had one within `WAVE_APART` minutes of each other. No line is no wave.
It asks nothing of the session: those executors are slow and not stuck, and
stopping one mends nothing. What makes such a wave is
`docs/harness-boundaries.md`'s, *Index hint hooks and hook wiring*.

**An executor compacted often is said.** One whose context fills every few
minutes works slowly and reads the same files again, and the run viewer's card
alone warned of it (#1680). So `status` prints `compacted often: <step> <group>
<n> times, … within 30 minutes; …` for each running executor whose context was
compacted `SQUEEZED` times or more in the last `SQUEEZE`, counted back from now.
The rule, `squeezed`, is the card's too, so the two agree. It is read from the
session's own transcript, not its subagents', each of which has a context of its
own. It asks nothing of the session: such an executor is slow and not stuck.

**A group with no process is said by what it is at.** `status` prints `no
process: <step> <group> <what> since <time>, …` for each running group whose
executor is not there, by `viewer/group_state.py`, which the run viewer's cards
and its number in work go by too (#1699). `starting`, `has no process yet` and
`closing` are an ordinary life and ask nothing; `ended and not read`, 15 minutes
after an end its night has not read, and `lost`, no process and no word of an
end, are a night to look at. A merge is not asked of GitHub here, so a group the
card calls merged is `closing`.

**A row that holds a night is said.** On 2026-12-28 another session's row
stood a backend night's every executor still, and only the night's report said
so, once it had ended (#1747). So `status` prints `held by a row: <step> <repo>
<issue> on <branch> holds <group>, … since <time>` for each *In progress* row no
group of a running night works on, by the night's `row_holds`
(`docs/commands/dispatch.md`, *Waking*), while its last wake's `held_back` still
has a group of it. The row is another session's, to finish or to end.

**The tasks are said in four numbers.** `status` prints `tasks: <n> ready; <n> in
work; <n> standing (<n> <reason>, …); <n> done`, from `Runs.totals`, the function
the run viewer leads with (`README.md`, *The run viewer*), so the two count
alike, but for what `status`, which asks GitHub here only whether a rerun of a
hand-back's checks has ended, does not see: that a row waits on an open sync's
pull request, and an approval only the `agent-merge-ok` label tells, whose row
stands there as on the owner. A count that fails is said on that line and
leaves the rest, and a closed run's line says that it is not counted: the lists
hold what stands now, not what it left.

The ready ones are parted as the viewer parts them (#1695), by its own `starts`:
`<n> ready (<n> soon, <n> planned, <n> in no night)`, those a night that runs
will take, those of a repository whose nights are still to come in the plan, one
on pause among them, and those of a repository in no night. A run of one
repository, or one whose nights take them all, has the one number. Each
repository on pause has a line under it, in the viewer's words, with the wait
that holds it, the day that ends it and the reason that wait gives.

**A priority.** On 2026-12-25 the owner said the harness came first, and the
run could not be told: the weights gave its night one executor of five all day,
with about twenty issues ready there (#1509). So `priority <repo> [<repo> …]
--by terminal|telegram` gives repositories of the scope the first call on the
executors, in the order they are named and in place of those that had it,
`priority none` takes it away, and `start --priority <a,b>` begins a run with
it, in that order too. `state.json` keeps each change: when, from what to what,
and where the owner asked; `status` and the report list them.

The order of the names is the order they are served in (#1574): each takes what
it can use, up to four executors, before the next is given one, and what it
cannot use goes on to the next in the same pass. Until 2026-12-26 the names were
one group that the weights ordered, so four in a row could not be asked for. The
weights order only the repositories not named, which are served after the last.

- In its turn a priority's running night is raised, whatever the weights, up to
  what it can start and to four, and its waiting night starts on all it could
  start, one at the least, which for one left open is what is ready there and
  what it still holds, whatever number it opened with.
- What the nights behind it hold and do not run goes to it at once, the lightest
  of those not named first and then the last named, but not from a night whose
  board has not run.
- While it could use still more, the number of every night behind it, a later
  name of the priority's included, stands that far under what the night runs, so
  an executor that ends there goes to it and not to that night's next group. A
  number of none is `lent` in the night's own `state.json`, which its `wake` and
  `watch` read as no executor (`payload/docs/commands/dispatch.md`, *The
  conducted token*): what it runs goes to its end, a relaunch and a wait on a
  limit included, and with nothing left running the night then ends, but for one
  lowered for heavy work alone (*Heavy work is seats too*). The next pass that
  finds the priority served takes the mark away, and the raise wakes the night
  while an executor still runs there. It is not the stop file, which is the
  owner's word and ends a relaunch, a wait and the watch too. A checkout whose
  sync has not brought the mark goes on with one executor until it has.
- It is no barrier: an executor it cannot use goes on in the same pass, and
  nothing that runs is stopped for it. An overload, or GitHub's hourly limit,
  starts nothing, the priority's nights included, and heavy work's seats come out of its number
  last.
- In `economy` its night for one group of lows starts too (*The mode*).

Every night behind it gives way and not only the lightest, because which executor
ends next is not known. Where two end between two passes and one was wanted, the
second goes on at the next pass; if it was its night's last, that night has
ended, and its repository waits for its next one. `status` and the report print
`priority <place> of <count> <repo>: holds <k> of <n> it could use, <why>`, and
the run viewer says it beside the limit, by `priority_facts`.

The owner may change the number, or the range, while the run is open, in the
terminal or in Telegram, and `start`, which names the open run, never does.
`pairs <n> --by terminal|telegram`, or `pairs <min>-<max>`, takes 1 to 12 under
the run's lock, and `state.json` keeps each change: when, from what to what, and
where the owner asked; `status` and the report list them. `wake` reads the
number on every call, so the next one shares by it. A lower number stops no
night and takes from none what it runs: nothing more is started or raised until
the nights running hold fewer executors than it.

## The mode

`economy` counts tokens and `speed` the wall clock (#1306): one run has tokens
to spare and idles seats behind overlaps, another has the week's limit ahead
of it. The owner chooses, with `--mode` at the start, `economy` where it names
none, or with `mode speed|economy --by terminal|telegram` while the run is
open. A run opened before there were two has none on record and is in
`economy`, and takes the command as any other does. A change is a line in
`state.json`, `status` and the report, and is written at once into the
`state.json` of each running night, as `pairs` is; the listener's pass and
`wake` tell a night opened since. No executor is stopped: what starts next
follows it.

| | `speed` | `economy` |
|---|---|---|
| Groups that overlap | Start together, but for a sure clash (`docs/commands/dispatch.md`, *The mode*) | Wait |
| A long issue | Split into parts that run side by side where its text allows (that document, *A long issue split*) | One group |
| A small `Low findings batch` | Starts where a pair is free | Waits while other work is ready |
| A night for one group of lows that nothing waits on | Starts | Waits while another night runs or could start, but a priority's (*Budget*, *A priority*) |
| The number of executors in its range (*Budget*, *A range*) | Climbs after 5 minutes of room | Climbs after 10, and only for work that overlaps nothing |

In `speed` the counts of what a night can start (*Budget*) go by the same
rule, where the night's checkout and this one both hold it, which a harness
sync brings; a night without it goes on as `economy`. What a night's last wake
held by the other mode's rule counts as not judged, so the raise ends its
`watch` and the wake after that judges it. The mode touches no review round,
check, merge gate or model.

A night has its fixed cost, a dispatcher's session and its interview with the
board, whatever it lands. That one low is not worth it is a choice and not a
measurement; with nothing else running such a night starts, so the run ends.
A night planned behind a wait, as a sync's is, or for what a question's answer
approved is never held so: it has work that no ready row shows.

The report gives, for each mode the run was in, its hours, and of the groups
launched under it how many there were, the rebases onto `main` they began, how
many ended with nothing merged, and the executors' tokens. The last but one is
the most that can be lost work: a hand-back that waits on the owner is in it
too. A night from before the split is counted as `economy`, which is how it
ran, with no count of its rebases. A dispatcher's own tokens, and the
conductor's, belong to no mode.

## Waking

The session wakes on a background task's exit or a Telegram message, and never
polls, sleeps or reads a transcript: each wake re-sends its context
(`docs/harness/token-rules.md`, *Waits*). `wake` marks a step as started
when it prints it, and the share with it, so two wakes in a row start nothing
twice and a line lost with its session is found by `resume`.

What `wake` reads once those marks are kept, GitHub, the task lists, the red
`main`s, holds no start back when it fails: the starts are printed and journaled,
and each such read is a `not read: <what>: <why>` line beside them. It used to
end the call, and the steps marked started were launched by nobody, since the
next `wake` found them running. No `end` is printed beside such a line, as what
was not read may be what keeps the run open.

**The listener sees a freed executor.** An executor's exit wakes its night and
not the conductor, so the listener, between its reads of GitHub, reads each
running night's `state.json` and the survey and moves the nights' numbers as
`wake` would (*Budget*), each move a line in `journal.md`. Where a night could
start, which only the session can do, it ends with `start: <steps>`, and the
session runs `wake`. A move costs no wake of the session. It looks once a
minute between its five-minute reads of GitHub, at this machine's files alone,
so a freed executor is seen a minute or two after it is freed.

**It looks while it settles and surveys too** (#1551). An executor's end comes
with a merge, and so with the changed issue that starts both: on 2026-12-26 a
seat free at 10:08:41 was given at 10:12, by a `wake` the owner's message
caused. So each pass shares the seats before it reads GitHub, once a minute of
the two it settles, once a minute of the survey, and again after it. A move
made on the way is not made twice, since the next look finds the seat given. The
survey is a process of its own, `conduct_run.py survey`, which nobody else
runs: the lock on the run's files keeps processes apart, not the threads of
one. A night that could start ends the listener from either wait; a survey it
leaves goes on by itself, and the next listener reads what it found. Four waits
have no look in them. The read of what changed and a sync's dispatch are a few
short requests each. A red `main`'s next try costs a dozen reads or so in each
private target that has one open, and is ended after two minutes there. The
rows given to new issues list a repository's issues once for each, seconds as a
rule and minutes where a repository is large or several issues are new.

**`listener.log` says where a pass stood**, so a seat that stood idle is read
from it and not inferred. A line, with its time, is written as each begins:
`pass`, `settle 120 s: <repos>`, `survey: <repos>`, `sync and rows` and `wait`;
one with what the journal gained where a look moved the pool, `moved: …`; and
one as the listener ends, `ended: <what it printed>`. The journal keeps the
moves alone, since a pass comes every five minutes.

**An issue filed beside a night at work gets its row at once** (#1305). A
night's `watch` reads its task list, and an issue with no row was left to the
next exit of an executor: on 2026-12-23 two of the backend's, filed at 13:27 and
13:35 beside one long group, stood unplaced until 14:26 with three executors
free. So each pass, after its reads of GitHub and while an executor is free,
runs that repository's `tasks sync <n>` for each ready issue with no row where a
night has a group at work. The row is unplaced, the `watch` ends on it within a
minute, and the night's session places it. An issue has a row from then on, so
it wakes its night once. One that got no row is kept as `unmoved`, as a lifted
row is (*The survey*), so the next pass reads its repository again.

The night holds each issue changed since a running executor's launch until that
one exits, since the executor may have filed it on top of what it is still to
merge (`docs/commands/dispatch.md`, *Waking*). It cannot tell who filed one; an
executor's own sessions can, since a filing prints the issue's address there. So
an issue is given its row only once two minutes have passed since it changed and
no session of such an executor names it; one that is named, or whose executor
has no session to read, waits for the exit as before. Neither of the backend's
two was named.

**What has stood too long wakes the session once** (#1306). Idle seats, and a
night asleep on them, were found when the owner asked why so few agents ran,
and a wake on a bare timer would re-send the whole conversation mostly to find
nothing. So each minute's look ends with `stands`, which names what has stood
past its bound, and the listener ends with `stands: …`:

- executors idle for 10 minutes over work that could start (*A range* says what
  counts), but not under an overload;
- the machine overloaded for 10 minutes;
- an executor at work that has written nothing for 30 minutes, neither its
  transcript nor a subagent's, told as `ended unseen` where its process is gone
  and its night has not read its exit (#1725).

`stands.json` keeps since when each stands and whether it was told: it is told
once, and again only after it has passed and come back, an executor's silence
once it has written since. One that passes before its bound wakes nobody, and a
break of 10 minutes or more in the looks starts the count again, an executor's
silence included; a shorter one, as while the session restarts the listener, is
counted, and a sleep of the machine is neither (*Sleep*). The 30 minutes are
measured: of 164 executors whose transcripts were still there on 2026-12-23,
launched since 2026-12-15, the longest silence was 9.9 minutes at the median
and 24 at the nineteenth twentieth, and four passed 30. A silence is no hang: a
hung command is `run`'s to end (`docs/commands/dispatch.md`, *A hung command*),
and the session only looks.

Of a silent executor it reads the night's `state.json` and the group's result:
one that `ended unseen` is that night's, whose `watch` ends on it by itself, once
the limit that ended it has reset (`docs/commands/dispatch.md`, *Waking*).
Idle executors wait for what `status` names.

**A red `main` wakes the session at once, night or no night** (#1405). On
2026-12-24 a private target's `main` went red at 13:43 UTC and its issue was
filed at 13:44 beside a running night, so it was kept as already told, that
night's to take. Seven ready issues stood behind it, since only its repair
starts, until the owner asked at 14:33. So an issue titled `main is red`, bare
or with its workflow, that the owner or the repository's own workflow filed is
news as it is filed or reopened. While it is open, each `wake` prints `red
<repo>#<n>: <n> ready issues wait on it, since <time>`, and the listener ends
with that line 20 minutes after it went red and every hour after that.
`red.json` keeps since when, by GitHub's last change of the issue as it was
first seen, and how often it was told; what fell due while no listener ran is
told once.

One whose red run failed in a check, and whose workflow's newest run of the same
event on `main` is green, is a person's: a push can skip the job that was red,
or be its fix, so the repair script leaves the cause and the close to them
(`docs/harness/working-rules.md`, *CI*). Nothing on the issue says so, so the
survey reads the runs, and the listener on each pass, and shows the issue as the
owner's: that is news beside a running night too, and `wake` prints it as
`unasked`. The run read is the one the issue's text names, a check is any step
but GitHub's own and those the target's `runner_steps` name, and one an executor
is at work on is left to it. The line then ends `green again, so its close is a
person's`. A red the runner alone caused is asked of nobody, whether a try of
the repair script closes it or a newer run was green before the first one: that
close is to be the script's too (#1429), and until then the hourly line alone
tells of the issue.

**The listener starts a red `main`'s next try** (#1834). In a target with a
runner of its own `main-red-retry.yml` takes one look and does not wait, since a
wait would hold the only runner its rerun has. On 2026-12-30 a try there fell
due and no look came for it, since GitHub had started no schedule for four
hours, and nothing merged meanwhile. So each pass, where the last survey shows
an open red `main` in a private target, runs the payload's
`.github/main-red/retry.sh --due`, which makes the workflow's own look and
writes nothing, and dispatches the workflow on `main` where a try is due.
`retries.json` keeps the tries a dispatch was made for, so each has one; the
schedule is what is left where that run is lost. The try, its bound of three and
its record on the issue stay the workflow's, so the conductor chooses no rerun.
It wakes nobody, and `listener.log` has a line for each dispatch and each target
that failed, such as one no sync has yet given the trigger. A public target is
left alone, since its workflow waits by itself. `CI_RUNS_ON` itself is not read,
which a session's token may not do: in a private target without it the
dispatched job is skipped. The watch in `tools/ci-runner/` was rejected as the
starter, since the token its switch asks for only reads Actions.

**A hand-back wakes the session from the night's own files** (#1319). On
2026-12-23 a night handed back a reviewed pull request at 19:31, and another
marked an issue `OWNER` at 18:28, and both waited until the owner asked at
20:28, with the listener alive. A row moved in a task list was already news
(*News*), but only through a survey, which reads GitHub: the listener's record
shows none between 18:41 and 20:34, and one repository whose read fails ends
the pass for all. So each pass begins with `owe`, which reads this machine's
files alone: the task list of each repository in the scope, and the
`state.json` of each running night, where a group's hand-back is written before
its row is marked. A hand-back is news as `handed back`, with its pull request
and its reason, and a row marked `OWNER` as `new` or `changed`, each once:
`owed.json` keeps what was told. A row its hand-back announced, one `wake`
printed and one a survey read as `owner` are told, and a survey that finds one
of them later adds no second wake. A row whose mark goes and comes
back is news again, as is a group taken again and handed back again. A group
the conductor stopped itself, by `stop-group`, is none.

**A free executor whose reason changes wakes the session** (#1128). On
2026-12-11 `status` said `5 free: what is ready is held by the nights running`
while a night's give-back that waited on nothing sat on `OWNER`, and nothing
woke the conductor until the owner asked why so few ran. So each pass that
starts nothing also keeps, in `free.json`, why the executors free in the pool
idle, and the listener ends with `free <k>: <why>` where some are free and the
reason differs from that of the last pass that found some free. A count in it
is no new reason, since a night's merges move counts all night and none of
them is the session's to act on; nor is a running night whose ready issues wait
on what it runs, which only `status` names. A run's first pass only records
it, since the session read `status` before it started the listener, and news
ends the listener first, since every wake reads `status`. The session acts on
the reason: ready rows with no night ahead are a night, and a give-back waiting
on nothing of the owner's it answers itself, as it does a `held` line
(*Questions*).

**The listener cuts a sync nobody else would** (#1139). On 2026-12-11 a
night closed sync #1111 to wait on its fix, #1115, and a later sync cut
from the fixed `main`; the fix landed at 04:51 UTC and no sync was cut, and
`sync.yml`'s four-hourly schedule had made no run for thirteen hours, since
GitHub may delay or drop a scheduled run. Nothing noticed either until the
owner asked. So `absorb` keeps, in `syncs.json`, each sync a night handed
back `held until superseded` on named issues, and each pass of the listener
reads the commit `main` is at and `sync.yml`'s newest runs. Where no run was
made for that commit, none is queued or running, and nothing was dispatched
for it before, it dispatches `sync.yml` on `main` and ends with `sync:
dispatched sync.yml on main <sha7>: <why>` when either holds:

- every issue a kept sync waits on has closed while its pull request is
  still open, which is dispatched for once; or
- the newest run started more than five hours ago, one schedule period and
  an hour.

The first of the two names its target, so the others get no sync from it. A run
that was given names covers those alone, and no list of runs tells which had
any, so only a scheduled run and the conductor's own start for every target
count as made for a commit or as the newest.

A kept sync whose pull request is no longer open was superseded or settled,
and is forgotten. The session plans, in each target with no night ahead, a
`sync-pr-open` wait and a `run` after it whose trigger names the wait, then
runs `wake`. In a target whose kept sync the line names, the wait's `number`
is that pull request: it stays open until the new sync's opening closes it,
and would otherwise meet the wait at once. A sync handed back `taken again
once closed` needs no new cut: its issue's close is news, and a night takes
the same head again.

**The pull request that refreshes `targets/` gets a night** (#1805). A night in
the harness lands it by itself (`docs/commands/dispatch.md`, *The copies of the
targets' configs*), but no issue asks for that night. So where the same pass
starts no sync and finds that pull request open, with the harness in the run's
scope, not on pause, and no night there pending or running, the listener ends
with `copies: <repo>#<n> refreshes targets/, and no night is ahead there`. The
session plans a `copies-pr-open` wait there and a `run` after it whose trigger
names the wait. It is said once for each head, kept in `sync.json`: a night that
left one has said why in its report.

**A paused repository's syncs are held** (#1705). Each night's request for a
sync used to open one in every target, those with no night to take it too, and
the next replaced it unread, each time at the cost of that target's checks. A
repository is on pause while every `run` step the plan still has there stands
behind a `date` wait that is not over, directly or through other steps, and
none is running; the pause ends with the earliest day one of them may start.
Each pass of the listener leaves in such a target a ref,
`refs/harness/sync-hold/<second>`, and the sync tool opens nothing there until
that second. The ref lies in the target itself, so the public workflow reads it
and no log names a private repository. It reaches two days ahead at most and is
set again when less than one is left, so the mark of a conductor that died
lapses by itself. `holds.json`, beside the runs, keeps which are set, for the
next run too. When a pause ends, by its day or by a changed plan, the pass takes
the mark away and starts one sync for that target by name, with all that came
meanwhile: `sync: dispatched sync.yml for <repositories>: the pause there
ended`.

**A sync does not replace one opened within the hour**, unless the start named
its target, as a night's and the conductor's do. An hour after a run for every
target the listener looks once for the syncs that run left standing for this,
and starts those targets by name: `… : the last run found a sync there under an
hour old`. With no conductor the next scheduled run opens it. A job that slept
out the hour on a runner was rejected, since it would hold a runner to wait.

**A night outlives its waiter.** The child runs in a process group and a
console of its own, it writes to files rather than to a pipe its waiter holds,
and its pid and start time are on record, so a second waiter finds it and
starts nothing. That is what a resume rests on, and a background task that was
stopped is mended by starting the same line again. That a child outlives its
waiter's exit and the task being stopped was seen on 2026-12-08, on Claude
Code 2.1.339.

**A night's own waits are limited, and the conductor's are not.** Claude Code
gives a background command in a terminal session no time limit. In a `claude
-p` it is ten minutes unless the command names its own, two hours at the most,
and a conducted dispatcher waits on each executor in one. `/dispatch` names
twelve hours on those waits, so the child is given `BASH_MAX_TIMEOUT_MS` at the
same value, which raises the maximum and no default; no real night has shown it
yet.

A repository has that runbook only once a sync has brought it. Until then its
waits name nothing, so a child whose checkout holds a `dispatch.md` without the
value is given `BASH_DEFAULT_TIMEOUT_MS` as well, which by the documentation
raises the default too, and it is passed nowhere it is not needed. Where the
night's own checkout holds `hang_watch.py`, its executors inherit neither:
`run`, which starts each from there, gives it limits of its own and ends a hung
command (`docs/commands/dispatch.md`, *A hung command*), and the report lists
each hang under its night's line. Where no sync has brought that checkout so
far, executors inherit them, so a foreground command that hangs in one is held
as long.

A child is started otherwise as `dispatch_run.py` starts an executor: its own
temp directory, no `ANTHROPIC_API_KEY`, the settings' own permission mode, and
the prompt on stdin. It does not carry `HARNESS_DISPATCHED`, which would
refuse a dispatcher its own list, and `HARNESS_SEATS_FILE` names it the run's
`state.json`, whose `pairs` its executors' share is reckoned by. It takes the owner's
`~/.claude/headless-settings.json` with `--settings` where that file exists,
and nothing more where it does not, as an executor does
(`docs/commands/dispatch.md`, *Waking*), by `dispatch_run.py`'s own
`headless_settings`.

## News

A run takes in what is filed while it works, not only what a night's end or
the owner's word makes it read (#948). Issues opened in the run
`20261208-202554` between its first two surveys, half an hour apart, joined
its plan only because the owner asked for the second.

**The listener**, `conduct_run.py listen`, is a background task of its own, and
its exit is the wake, so waiting for news costs no tokens. Every five minutes it
asks GitHub for the thirty issues each conducted repository of the scope changed
last, none in a `no-harness` one, one request where a survey lists them all, and
compares their times with what `survey.json` last read, and each task list's
write time with the one that survey saw, since a night's `tasks back` or
`place` moves a row and changes nothing on GitHub. Where one is newer, it
waits two minutes, so issues filed together are one wake, then surveys those
repositories, sharing the seats meanwhile (*Waking*). `survey` keeps in `news.json` what changed since the read before
it: an issue `new`, reopened or of another class (`changed`), or `closed`. The
listener ends once one of those is news to the session, and `news` prints them,
each once. The `survey` command prints its open issues, so what it finds is told
at once, a closed one by its absence. The reads `wake` and `scope look` make
print none, so what they find waits for the listener, and the read that would
end the run prints `news:` instead of `end` for an issue it found waiting on the
owner.

What the listener finds in a repository whose night runs is that night's: its
first step places what is new, and what it changes there is its own work, so
none of it wakes the session but a red `main` (*Waking*), a new issue waiting on
the owner, which no night takes and is asked in Telegram then rather than after
the night, and a row the night moved to the owner: a give-back the session may
answer while the night runs, which waited for the owner's word on 2026-12-11
(#1128). The last the listener finds first in the night's files, without GitHub
(*Waking*). An issue opened and closed between two reads wakes nobody either.

An issue paused until a day to come does not end the listener by itself: `news`
prints it, with the day, beside the next thing that does. On its day the
listener ends once with `due <repo>#<n> paused (its day, <day>, has come: …)`,
unless a question of the run still names it: one open, or answered on that day or
after. An answer given before the day settles the issue until it and no longer:
on 2026-12-30 twelve issues reached their day unsaid, each named by a question
answered five days before (#1845). The line says `lift it` where the owner opened
the issue, its text names the day and nothing beside it, and its row adds no
condition; a word the helper does not know counts as one. The session reads that
text and, where it agrees, records the owner's own condition by `question add`
and `question answer --by conductor --unblock paused`. Any other it asks the
owner.

A `ready` issue in a repository with no night ahead is a night planned for
it, under *No idle relaunch*: GitHub changed it after the last night there
ended, or there was none. A restarted session reads `news` before it starts
the listener again, and the listener reads first, so what was filed while no
session held the run is found the same way. `report.md` lists each issue
first read during the run and what the last survey shows of it. One listener
runs at a time: it records its pid in `listener.json`, a second one ends as
`listening already`, and `status` says whether one lives. A stopped run
starts none: it would end at once, and its exit wake the session, for as long
as a night ran on.

Ready rows behind a wait reached no rule of their own (#1092). On 2026-12-10 a
sibling's close freed three rows at once in a repository whose one planned
night waited on a step elsewhere: the listener's `closed` line names what
closed, not what it freed, the repository had a night ahead, so the rule above
did not apply, and `status` said `<step> waits on <wait>` for twenty minutes,
until the owner asked. So `wake` prints `ready <repo>: <n> rows (#<n>, …), its
next night <step> waits on <steps>` for each repository with no night running
whose rows the last survey or the listener's read shows freed by a close since
its last night started, while its next night waits on a step that holds it,
and the move is that rule's: a `run` planned ahead of the waiting night, its
trigger the issue whose close freed the rows. The waiting night keeps its place
behind the wait, its trigger naming the wait, for what the wait brings. A row
ready before the repository's last night started, or at the run's first read
of it, is no such row: a plan puts such a row behind the wait, a sync's above
all, on purpose; one a close freed that needs what the wait brings is the
runbook's to leave. Nor is a night after a running `run`
held, since `released` starts it once its repository has ready work.

## What a night returns

`absorb` reads the night's `result.json`
(`docs/commands/dispatch.md`, *The conducted token*) as another session's data:
its shape is checked, each merge it claims is read again from GitHub, and one
GitHub does not show is named. Nothing is written until every read has
answered, so a failed one leaves the step to be absorbed again. Then:

| The night | The step |
|---|---|
| Ended, by itself or by its own stop file | `done`, with a copy kept as `<step>.result.json` |
| Ended on a usage limit, or its dispatcher did | `pending` again behind a new `limit-reset` wait |
| The same, with no known reset, which a refused account has too | `pending` behind a question: nothing says when to try again |
| Left no result | Started once more; the second time `failed`, with a question, and the rest goes on |
| Was never started, because the owner has a night open there | `pending` behind a new `dispatch-run-closed` wait |

**A hand-back over a hung command reaches the owner.** Where a group was
handed back because `run` ended its executor as hung, which the hand-back's
reason says as `run ended it:`, `absorb` adds a `hung and handed back` line
naming that group's hangs: each issue, the command, how long it stood and
what followed. The conductor sends it to Telegram as it is, a notice and
never a question, since the hand-back itself is asked as any other is
(#954). A hang its executor went on from, in a group merged or handed back
for another reason, is the report's alone: the owner is told only where it
cost a group.

**A night that ended with ready rows says that one has to be planned.** Nothing
on GitHub changes with such an end, so no `news` names it, and on 2026-12-26 a
repository with five ready rows stood until its night was planned by hand
(#1619). So where a night came to its own end, by no stop file and no limit,
and its `left` holds rows it could have launched, `absorb` ends on `ready
<repo>: <n> rows (#<n>, …), no night planned there`, or on `wake`'s own words
for a next night behind a step (*News*). It says nothing where a night there may
start by itself or waits on the owner's answer, or where the last ones merged
nothing (*No idle relaunch*). The trigger is one of the rows, which *Ready work
is a reason enough* lets through after a night that merged; a plan refused for
it leaves the rows until something changes.

### A red check outside the change

A night hands back a pull request whose check is red. `/ship` reruns only a head
whose every red ended at a step that tests nothing of the change, by GitHub's
record of the steps, or was the head's first cut at its time limit
(`docs/commands/ship.md`, *Step 6: the runner*); a session
that may rerun any other of its own checks can hide a red with it. On
2026-12-23 one stood an hour for two failures that had nothing to do with it, a
database container that crashed as the tests started and a TLS timeout, though
the executor had named the reruns that would clear them (#1319). So the
conductor, which wrote none of the change, makes them, through
`conduct_checks.py` alone.

`read` prints how the checks stand and, for each failed workflow run of the
head, the end of each failed job's log. `rerun` takes a file with one line a
failed run, its id and a part of the log line that says why it failed, and
refuses unless:

- the pull request is open, its head did not move while it was read, and every
  run on it has ended;
- the file names every failed run, each by words its own log holds, so a rerun
  is never made on a log nobody read, nor beside a red that stays;
- no failed run is tied to the change: its workflow is not one the pull request
  edits, and its failed jobs' log names no path the pull request changes, by
  its name before a rename or after. A log can name one by chance, and that
  failure goes to a night: a wrong refusal costs a night's look, a wrong rerun
  hides a defect; and
- the head was rerun fewer than twice, by the records of every run of this
  checkout, `reruns.json`, and by GitHub's own count of each run's attempts,
  which a rerun by hand moves too, and one `/ship` made.

One call is one try whatever number of runs failed, since they are one head's
red. The record is written before GitHub is asked, and stays where the answer
was lost. What the helper cannot judge is whether the quoted cause is the real
one: a defect whose log names no changed file, and which the session takes for
an outage, is rerun twice, stays red, and goes to a night then.

**A cancelled job is read by its steps** (#1382, #1424). It has no log of a
failure, so both commands ask GitHub's record of the run's steps, by the rule
`/ship` reruns by and with the steps the target's config names. `read` then says
which of two helps: `rerun: <job> cancelled at …`, whose words are what the file
quotes, or `needs main: <commit> … changed <workflow>`, where `main` has since
changed a workflow file the run came from. A rerun runs the old one, so `rerun`
refuses there, and an answer to go on has the night launch the group red, whose
session takes `main` in (`docs/commands/dispatch.md`, *An answered stop goes on
red*). A job that ended at a step of its own is a night's, as with a log, but
for the head's first cut at its time limit: `rerun: <job> cut off at its time
limit in …` (#1881). The second is a night's.

**A job its runner abandoned is read so too.** `gh` ends on `log not found`
there as well, and no step of it failed, but its last has no end: `rerun: <job>
abandoned at …`, with the first step that has none. That holds whichever step it
is. `/ship`'s own reruns take such a job only where that step is one of the
runner's.

**`loops <repo>#<n>: answered <n> times, still <why>`** is a group that night
holds because it was answered and nothing changed: its row is unmarked, `wake`
says the line once for each count, the survey reads the issue `blocked`, and
the viewer shows it as the conductor's. Another answer of the same words is
what made the loop, so the session reads why and does what it names.

Each rerun is a comment on the repository's flaky tests tracker, with the run
and the quoted line, and a line of `report.md`; a repository with no open
tracker of its owner's has the report's alone, and so has a comment that names a
private target or could not be judged. The wait is an ordinary `checks-green`
step, one background task.

**A stop for a check alone is then a night's, with no question** (#1314). The
repository's own `/dispatch` takes such a pull request up at its reviewed head
(`docs/commands/dispatch.md`, *A stop for a check alone*), and `survey` asks the
same read of it, so its issue reads `ready` where that night would take it. It
does so only where this checkout and that one both hold the rule, which a sync
brings; until then, and wherever the read refuses, the green pull request takes
the merge question like any other (*Approvals*).

### The step after a night

A result older than the child's launch is an earlier night's and does not
count. The temp directory goes only once a result is read: a dispatcher that
died may have left executors at work in directories below it.

## Questions

A question belongs to the run, not to a step: `question add` puts its id in
`blocked_by` of the steps it names and gives it to the next `wake` to send.
Where it is about an issue, the question and the answer are recorded on it in
English through that repository's `issue_decisions.py`, so `question add`
refuses at once a line that script would refuse later. Both are read only from
files under the run's own directory, since they may be posted to a public
issue.

That script takes its text only from a `/dispatch` run's directory, and there
may be no run, or a live one that is not the conductor's. So the conductor
keeps its files in `artifacts/dispatch/<run>/` of that repository, under its
own run's name, with a report from the start and no groups: `start` reads it as
a finished night and never resumes it.

The script is run with `HARNESS_DISPATCHED` set. It edits the issue, lifts the
label or closes it, and its task-list write refuses. An `--unblock` then runs
that repository's `tasks sync <n>` as the survey does (*The survey*), so a row
whose `paused` label was lifted leaves *Paused* with the label, and a running
night's `watch` exits on it; a sync that fails leaves the question open, to be
answered again, which records nothing twice unless `--holds` changes. A
`--close` runs the same sync, which deletes a closed issue's row: the row
otherwise stayed until a `tasks reconcile` by hand, and the board read it as
waiting on a human (#1128). A night's rebuild reads the answers of a row in
*Remaining* and takes the `OWNER` off one they settle
(`docs/commands/dispatch.md`, *The conducted token*), at its step 0.5 and at
every `wake` after it, so an answer recorded while that repository's night runs
frees a row `OWNER` or `question` holds at that night's next wake. A row whose
`question` label was not lifted stays held, so an answer that settles the issue
is given with `--unblock question`. An issue answered since its repository's
last night counts to `wake` as work left rather than as waiting, unless it is
labelled `agent-skip`, which no answer lifts, or the answer was given with
`--holds`: that one keeps the issue the owner's, so it is recorded with that
script's `--holds`, no night frees the row by it (blueprint-harness#1273), and
it goes with neither `--unblock` nor `--close`. A repository whose sync has not
brought the flag refuses it, and nothing is recorded there.

**Every answer names who gave it.** `question answer` takes `--by owner`,
`viewer` or `conductor` and refuses to run without one. An answer the session
gave itself, after a hand-back it mended or a pause it lifted, was once kept
like the owner's: it began the count of nights that merged nothing again, and
its issue showed it under the owner's decisions. One `--by conductor` counts for
no word of the owner's, opens on its issue with `Answered by the conductor.`,
which every target's `issue_decisions.py` records as it does any text, and is
named so in the report. A merge or a script question refuses it: those are the
owner's alone.

**An answer the running night cannot take is said.** `question answer` prints
`not taken <repo>#<n>: <step>, run <run>, cannot free it: <why>` after its
`released` line where that repository's night is ending on its stop file, was
not started `--conducted`, still sees `question`, `paused` or `agent-skip` on
the issue, has an executor at work on it, or placed the row itself and ran
nothing on it since. A row the night placed, launched and gave back is freed by
the answer, but only by a `dispatch_run.py` that knows the rule, so until a sync
brings one to both checkouts the line says that instead. A read that fails
prints `not known whether …` and refuses nothing, the answer being on record by
then. On 2026-12-14 a conductor answered such a row and reported the issue as on
its way, and it stood on `OWNER` until the owner asked why (#1214).

**The owner's list is the run viewer's, and `status` prints it.** `owner: <n>:
<repo>#<m> (holds <k>), Q<j>; on a day: <repo>#<m> <date>` is the list the owner
sees at the top of the journal, by the same function (`README.md`, *The run
viewer*), so its length is the number in the page's header, but for what
`status` does not see (*Budget*, the tasks in four numbers). A question's text
there is the one `question add --prompt` gave in the run's language, else the
English one.

A row marked `OWNER` that says nothing of what is to be decided is not in it,
and `status` names it, `unsaid <repo>#<n>`: a session that marks a row owes the
owner the words, so the conductor gives them by `question add`, or, where there
is nothing to decide, answers that question itself, which takes the mark off at
the next night. It writes no task list for it (*Shape*). A row marked with
a day to come, `OWNER, 2026-12-26; <what>`, is one the owner has agreed a day
for, so it is not `unasked` until that day, and is from it, whatever question was
answered before it (#1847), but for a stranger's issue, which an answer settles
past its day too (*The survey*). No night starts it before that day or after.

**A hand-back over the runner, the network, a check or a sync is the
conductor's.** It asks the owner nothing they could decide, so it is not in
their list, and `wake` and `status` print it as `unasked <repo>#<n>: <why>`,
a sync by its pull request's number, whatever question was answered before the
night that handed it back began, until one is asked or answered since. After 30
minutes the line ends `; late, <m> min with no answer`, and the page shows it as
late. The conductor looks into it, mends or reruns what failed, and records what
it did by `question add` and `question answer --by conductor`, which frees the
row; it asks the
owner only where its look finds something for them to decide. On 2026-12-24 a
check a runner had cancelled stood among six issues the page said waited for the
owner, who asked which of them were theirs (#1416).

**So is any other hand-back nobody asked the owner about** (#1692), in a
repository of the open run: the conductor settles it, or asks by `question add`,
and it is the owner's from then on. It is printed and grows late by the same
lines. The owner's unasked is one that owes them a command, one with `question`
or `agent-skip` on any issue of its group, and one whose row says in words of its
own what is to be decided; and so is a group that did not hand itself back but
crashed, was refused before its launch or stopped, but for the causes above and a
group stopped mid-run, which are the conductor's. The viewer's own function parts
them, so the page and `status` agree. Only what GitHub alone tells is missed here: an issue closed
since its hand-back is off the page at its next reading, and stays in these
lines until the task list drops its row.

A rerun `conduct_checks.py` made since the hand-back is its answer while it goes
(#1518). The line is then `rerun <repo>#<n>: <why>; its checks run again, try <k>
of 2: nothing to do until they end`, and is never late. Once the rerun has ended
the line is `unasked` again, and the 30 minutes count from that end, or from the
rerun itself where GitHub does not say, so that a read that fails hides no
hand-back nobody looks at.

**An issue waiting on the owner that no question names is said.** `wake`
and `status` print `unasked <repo>#<n>` for each issue the last survey classes
`owner` or `paused`, but for one paused until a day to come (*The survey*), the
set the interview asks about, that no question of the run names, answered or
not, but for one answered before its day, the day it is paused until or the one
its `OWNER` row names, which is said again from that day, with `lift it` where a
pause's day alone lifts it (*News*), and for a stranger's
issue, which an answer of any run settles until something new happens on it
(*The survey*); `wake` prints them before a `none:`, `plan:` or `end` line, and
none on a stopped run. Without them the rule that such an issue becomes a question
rested on the session finding it in a survey's listing: a run of 2026-12-10 held eight executors,
used two, and left four `owner` issues with no question, one a high bug whose
fix was named and whose prerequisite had merged, while `wake` and `status`
said only that a night ran and nothing in scope was ready (#1076). An issue
the owner skipped stays printed, since a skip is not recorded, and the
session leaves it.

**An approval a running night has not launched is said.** `wake` and `status`
print `approved <repo>#<n>: stands, <why>` for each issue labelled
`agent-merge-ok` that the night's last `wake` launched nothing for, from the
`approvals_held` it keeps (`docs/commands/dispatch.md`, *An approved pull
request*). Such an issue is not `unasked`, named by a question or not: the
label is the owner's answer. The session leaves one that waits only on other
work, on a night's own next step, on GitHub or on time, since a later wake or
night may find it clear: no slot, an overlap, another group going next, a red
`main`, a sync, a refused launch, checks still running, an open issue or a date
to come, for example. Any other it looks into, mends where it can and tells the
owner of in Telegram where it cannot, such as a worktree gone, not clean or at
another head than the pull request's, or checks that failed
(blueprint-harness#1373).

**A row a running night holds is said while it runs.** A repository is not
surveyed again until its night ends, so a row that night marks for the owner
reached no `unasked` line: on 2026-12-10 a night held a chain's root on
`OWNER` at its part limit, and `wake` said nothing of it for three hours,
reading a survey taken before (#1083). `wake` and `status` therefore read the
task list of each repository whose night runs, a file read with no call to
GitHub, and add each row marked `OWNER` there to the survey's. A rest the
night held at its part limit (`docs/commands/dispatch.md`, *The row waits on
the owner all the same*) is kept with its reason in the night's `state.json`,
under `held`, and is printed ahead of the `unasked` lines as `held
<repo>#<n>: <why>` while its row is marked and no question names it. It is a
question at once; where the issue's own last comment says its rest waits on
nothing, the conductor answers it `--by conductor`, its own tactical choice, which
the report names, and the night's next wake frees the row.

**A Dependabot pull request left to a person two `/deps` nights running is
asked about.** Each night keeps such ones in its own state, under `stood`
(`docs/commands/deps.md`, *One cause, one repair*), and `wake` makes a question
of each it finds in the newest reported night of every repository in scope,
printed as `ask Q<k>` like any other. It is asked once a head, over every run of
this checkout, since the question keeps the head it was asked for; a rebase
gives a new head and may ask again. It is about no issue, so its answer is
recorded in the run alone and the conductor acts on it: an issue filed, or a
night. Nine such pull requests had stood up to ten days, named each night in a
report nobody was told of (#1353).

Questions about private repositories go to Telegram like the others, so their
text passes through Telegram's servers.

### An answer from the run viewer

The owner may answer on the page (`README.md`, *The run viewer*), where the
question stands, and not only by its id in the terminal or in Telegram (#1480).

**The page's server writes an inbox and nothing else.** An answer is one file of
the run, `inbox/Q<k>.json`, or `inbox/<repo>#<n>.json` for an issue that waits
on the owner with no question yet: its text, the day it is put off to, if any,
and when it was sent. The questions, the plan and GitHub stay the conductor's to
write. The listener looks into the inbox every five seconds of its waits and
ends with `answer: <what>`, and `wake` and `status` print `answer <what>: …`
until it is settled, so one sent while no session ran is found at the next
start. `report` closes no run over one, but for a run the owner stopped.

**The conductor settles it as it does a Telegram message**, in one of three ways:

- `question answer Q<k> --from <file> --by viewer`, the meaning in English, as
  ever. An issue with no question gets one by `question add` first, and the
  helper then finds the answer by the issue. The report names the source.
- `question postpone Q<k>`, where the owner put it off to a day. The question
  stays open, holds what it held and is not asked until that day, when the
  listener ends with `ask: Q<k>` and `wake` asks it again. The page has it under
  *К дате* meanwhile, and nothing is recorded on the issue. `question answer`
  refuses such an answer.
- `question refuse <what> --from <file>`, one line in `--lang` saying why: it is
  unclear, or the helper refused to record it. The card shows it, with the text
  kept for another try.

An answer given in another way in the meantime wins: the page then says so, and
`question answer` without `--by viewer` prints that it left the page's aside.
Either way the page says when the answer was recorded, by the question's
`answered` or, for one put off, its `put_off`.

**The first write of a server that only read** is taken under these conditions,
each checked before the inbox is touched: the page's own `Host` and `Origin`,
the viewer's key, which only the owner's account can read (`README.md`, *The
run viewer*), a JSON content type, a token made as the server starts and given
only to a page whose request showed the key, and a body of at most 8 KB.
Another site's page can send none of them together: it cannot set the header
without a preflight the server never answers, nor read the token. The text is
data. It goes into a file, is shown as text, is bounded by the 500 characters
`question answer` takes, and is on no command line.

**By the phone's name nothing is answered.** The page may be read under one more
name, which `tailscale serve` passes on (`viewer/run_viewer.py`, `phone_of`).
The server refuses every answer sent by that name, whatever token or `Origin`
comes with it, and gives the page there no token, so its cards say to answer in
Telegram or from the laptop. The key is asked by that name as by any other. A
client can write the laptop's own name as its `Host` too, so a request carrying a
header that a proxy adds is refused under that name.

**The token does not prove that the owner answered**, and nothing on this
machine does: each process of this user can read the key and with it the page,
a night's executor included. Such a process could already run the helpers and
write the run's files, so the inbox grants it nothing new, but it makes an
answer in the owner's name easy. Three things bound that:

1. **Every answer from the page is told in Telegram, by the helper and not by
   the session.** `question answer --by viewer` and `question postpone` send its
   text there before they record anything, and refuse where it could not be
   sent. The owner sees each one in their own chat, and one they did not give
   is seen the same minute. What was told is kept with the question, the whole
   answer, and not in the inbox, whose file could claim it.
2. **No approval is taken there.** The page offers no answer on a `merge` or a
   `script` question or a hand-back that owes a command, the server refuses one
   sent all the same, and so does the helper. `apply` and `approve-merge` do not
   read the inbox: Claude Code's prompt stays the only yes.
3. **No answer there gives `agent-skip` work to a night.** The page offers none
   on an issue so labelled that has no question, and no answer lifts that label.

What is left, an answer an executor forges and the owner overlooks in the chat,
is in `docs/harness-local.md`, *Residuals*.

**A card says what its answers do.** `question add --card <file>` takes, for an
`answer` question, a JSON object in `--lang`: `why`, why it came to the owner,
and `choices`, at most six ready answers, each an `answer` and `then`, what it
sets in motion. The page shows them with the question's `--prompt`. A choice
fills the text, and only *Отправить* sends it.

## Telegram

The conductor uses Claude Code's official channel,
`telegram@claude-plugins-official`. The owner asked not to reinvent what
exists, and recorded on #928 that its trial passed: a message wakes a session
parked on a background task, one sent while no session runs arrives at the next
start, and the bot works again after a crash.

| Need | What the plugin gives |
|---|---|
| A message reaches the session | A channel event; those that arrive in a turn are delivered with the next |
| The session answers | The tools `reply` and `edit_message` |
| Only the owner is heard | Pairing and an allowlist; other senders are dropped before delivery |
| Approving from the phone | A permission prompt is relayed to the allowlisted chat with buttons; the terminal's stays live and the first answer wins |

It lives only while the session does, so the watchdog sends its one message
itself. It is a research preview whose flag and protocol may change, and the
conductor's use of it is kept to two things, *send this question* and *an owner
message arrived*, so that a replacement touches one command.

Whoever holds the owner's Telegram account speaks as the owner. The design
assumes two-step verification on it.

## Approvals

Two kinds of question carry what they approve, so that a later act can be held
to it: `merge`, with its pull request, and `script`, with a script's path and
digest: a night's hand-back's copied from its repository's `handbacks.json`,
where `dispatch_board.py replace` may have recorded a corrected script, or else
from the night's result, and never from the session; or one of the conductor's
own read from the file when it is asked.
Both are answered yes or no.

**The owner is asked once, by the prompt.** An approval cost two answers, a
`yes` in the chat and then Allow at the prompt for the same thing, and on
2026-12-22 one of four waited 13 minutes for them (#1263). Now the session
calls the helper with no `yes` beforehand, and the hook's reason carries what
the question says: its text in the run's language, which `question add` takes
as `--prompt` and requires where that is not English, with the issue and the
pull request, or the script and the public repositories it publishes in. An
approval whose question the open run's records do not hold is refused, not
asked, since the owner could not tell what they allow. The Allow is kept as the answer
`yes`, given `at the prompt` in the report, and a `no` on record is refused.
The files of a script question still go to Telegram first, since a prompt
carries no file. The session waits on the prompt and starts nothing meanwhile,
so the runbook makes it a turn's last call, after the launches: the nights
already running go on.

**The prompt is the enforcement.** The answer on record is the session's word,
so it lets nothing through. The frontmatter grants none of `apply`,
`approve-merge` and `approve-issue`, and a hook in it answers `ask` for a plain
call of one of them, or of the `automerge` or `autofile` setting below, and
refuses every other line that runs one or may. The
missing grant alone would not do: in auto mode, the owner's default, the
classifier decides an ungranted command and nobody is asked, while a hook's
`ask` goes to the permission prompt, by Claude Code's documentation, read on
2026-12-08. The channel relays that prompt to the owner's phone. The hook holds
from the command's call until the session ends. It is the helper's own
`prompt`, so where the hook cannot start, the approval cannot either. Runs have
shown the prompt arrive: in `20261208-202554` it asked for each `approve-merge`
from 2026-12-09 and each `apply` from 2026-12-12 the session ran, and each went
on after the owner's Allow. No Deny has been recorded yet, and an approval that
runs without the prompt is a defect.

**A line the hook cannot read is refused, not asked about.** It asked, and in
three days of the run `20261208-202554` five of the conductor's own lines stood
on a prompt nobody saw, for 63 to 352 minutes, about 15 hours in which it
launched no night (#1446). None ran an approval: each was an ordinary
subcommand beside a variable, a `$(…)`, a loop or a heredoc, and the rule to
write them plainly, kept in the session's memory, was broken twice in a night.
So `ask` is now for one shape alone: the helper's call, spelled
`py -3.14 .claude/scripts/conduct_board.py`, of `apply`, `approve-merge`,
`approve-issue`, `automerge` or `autofile`, or by a session launched before the
move from 3.12 with that version, with plain words after it that its
own parser takes, alone in its line, for the open run, and for `apply` and
`approve-merge` with a question of that kind on record. Every other line that
runs an approval or may, and an event that does not read, is answered `deny`,
with the part that was not read and how to write the line. Nothing refused has
run, so the guard is as strict as before, and the session mends the line itself
in seconds. #1446 names only `apply`, `approve-merge` and `automerge`; the other
two keep their prompt, since a refusal would leave them no way to run.

**The hook judges what a command runs, not a word in it.** It matched
the helper's name followed anywhere by an approval's, so in the run
`20261208-202554` it prompted for a `status` piped into a `grep` for `automerge
changed`, and for a `question add` with a `sed` over the helper's source behind
it (#1221). A prompt for nothing teaches the owner to press Allow unread, which
is what the hook is there to prevent. Now `prompt` reads the line as bash does,
each command of it with those in its substitutions, its `bash -c` text and the
heredoc a shell is fed, and is silent where the helper is followed by a
subcommand of its own that is no approval, spelled out, and where the word
stands in a comment, in the words of a program that only reads them, such as
`grep`, `sed`, `echo` or `cat`, or in what a script file handed to a shell or
Python is fed on stdin.

The doubt is a refusal. It refuses a line it does not follow, a `case`
among them; a subcommand, or a whole command, in a variable it cannot read (as
below), a substitution or a glob; an `eval`, an `alias` or `xargs`; a variable
set to a whole approval; a shell or Python that runs what is piped into it,
with no script or `-c` text of its own; a file the line writes and then runs,
where the line names an approval; and any other program handed the helper and
an approval, or an expansion that may hold them, so `timeout 60 … status --run
"$R"` is refused and the same `status` without `timeout` is not. A
PowerShell line is not read: it is silent only where no approval is named in it
and each mention of the helper has a subcommand after it. A line that never
names `conduct_board` is not looked at.

**A `$` bash leaves in an argument is data.** Bash expands nothing between
single quotes, so `pwsh -Command '…$($e.Count)…'` beside a plain `status` hides
no call to the helper, and the hook, which took that `$` for an expansion of
its own, prompted for nothing (#1238). A substitution bash does run, bare or in
double quotes or a heredoc, is read as before, whatever single quote stands
beside it there. The program may still run the text, so the `$` counts as an
expansion where its words name the helper or an approval; where one of them is
a program that hands its words to a shell, such as `bash` behind `timeout`,
`trap`, `ssh` or `git`; where the text names a file the line writes, the line
naming an approval; and where it names a variable the line sets to the helper,
to an approval or to what the hook does not see, or to anything where the line
names an approval, since it may be the file that holds it. What an unknown
program is fed on stdin is no argument, and a `$` there is still refused.

**A variable the line set to plain text is read as that text.** With
`D=artifacts/conduct/<run>` two lines above a `py -c "…'$D/plan.json'…"`, the
hook took the `$D` for text it could not see and prompted for a line that runs
no approval (#1286). Now `$NAME` and `${NAME}` stand for what the line assigned,
from where bash is certain to have assigned it, and the line is judged as if it
were written out: an approval's word or the helper's path in such a variable is
still an approval. The reading is given up, and the variable is as unread as any
other, where its text holds an expansion or a `~`; where the assignment stands
behind `&&` or `||`, in a pipe, a subshell, a function or an `if`, or after
any of the last two; where the line spells the name anywhere else but as those
two; and where a command may set it unnamed, such as `eval`, `source`,
`command` or `read "$n"`. Outside quotes the text must also be one word with
nothing in it bash would split or match against files. So a name also used as a
plain word costs a refusal, never a missed approval.

What it does not catch is a command that runs an approval and does not show it:
a script written by an earlier command, the helper's name put together from
parts, or a quoted text in which another program reads the call from a file. So
too a program it takes to only read, made to run something, such as
`sed`'s `e` or `rg --pre`. Those are spellings built to hide
(`docs/harness-boundaries.md`, *The guards' threat model*), and for them, as for
every approval, the missing grant is what is left.

**A prompt that is no approval ends by itself.** An `ask` rule of the settings
and auto mode's check still put prompts up, and each stops the session as the
five above did. So the frontmatter has a `PermissionRequest` hook too, the
helper's `permission`. For a plain call of an approval it says nothing, and the
prompt waits for the owner without a limit. For any other it waits ten minutes,
`PROMPT_LIMIT`, and then denies the call, telling the session what was asked,
that nobody answered, and to go on with other work or write the command so that
it needs no approval, and that this is no leave to go round a rule or a deny. It
never allows, and changes no rule, setting or mode. A question the session puts
by a tool, as `AskUserQuestion`, is such a prompt, and ends as one: the owner's
questions go through `question add`.

What the hook rests on was found by a trial on 2026-12-25, of Claude Code
2.1.358 in a terminal on Windows, where the documentation says nothing:

- it fires for a `PreToolUse` hook's `ask`, for an `ask` rule, in auto mode as
  well, and for the prompt auto mode puts up after several of its denials;
- the prompt is on the screen while the hook still runs, and a deny given then
  takes it down and reaches the session as the call's result;
- the owner's Allow wins: the call runs, and what the hook says later is
  dropped. Their denial ends the hook;
- the frontmatter's `timeout`, 900 seconds, holds past the 600 a hook has by
  default, at which Claude Code would drop the answer and leave the prompt up.

The trial had no channel, so the Telegram copy of a prompt that ended this way
was not seen: its buttons may stay in the chat, with nothing left to answer.

**Each prompt is a line of `prompts.jsonl`** in the run's directory: when it
came up, the tool, the first 200 characters of the command, or of the path,
address or input of another tool, what put it up, how many seconds it stood and
how it ended. Secrets are masked before the cut, by the shapes they usually
have, so a secret of no known shape is kept as written; the file is under the
gitignored `artifacts/`. The event does not say what put the prompt up, so the
line's cause is worked out: an approval, the settings' `ask` rule that matches,
else auto mode's check or the lack of a rule. Only a rule on a command or on a
whole tool is matched, so one on a path or a domain is logged as one of the
last two. How it ended is read from the
call's result in the session's transcript, by the next prompt or `status`; one
whose call was not found there, or whose session ended first, says that its end
is not known. An
allowed call has its result only once it has run, so its time holds the
command's own. `status` counts the day's prompts and the minutes they stood.

**`apply`** runs a hand-back script in its worktree. The digest has to be the
one the question carries, so a script edited after the owner was asked is
refused. The repository's own record of the hand-back places the script and
names the head it was written against; any launch in the worktree spends that
record, and `apply` refuses then, since the tree is an executor's. Whether a
script has run is read from its receipt and nowhere else, so a second call, or
one after the owner ran it in a terminal, prints `already applied` and runs
nothing. A later night then resumes the group (`docs/commands/dispatch.md`,
*Resume*).

**The conductor's own scripts take the same path.** Its frontmatter denies the
issue helpers, which *Filing an issue* now answers for a new issue, and a
runbook names some steps a hand-back, so it writes scripts: the run
`20261208-202554` wrote ten in a day, issues the owner asked for, findings a
night could not file in neutral words in a public repository, and a comment on
an issue. Each went to the terminal as a line, where an owner away from it
could answer the question and not run what the answer needed (#982). Now
`question add --kind script --script <path>` asks about one. The script and
each text it publishes are files under the run's directory or
`artifacts/handoff/`, read and digested when it is asked, so the files the
owner is sent are the ones that run. Only the files the question names are held
to that; a script that reads from elsewhere is the owner's to see in it. The
question records the repositories the session declares the script files in and
which GitHub says are public, one whose visibility does not read counted as
public, and the Telegram message says so beside the files. The script runs with
`HARNESS_DISPATCHED` set, as `issue_decisions.py` does, so an issue it files is
placed by the next night's reconcile, not written into a task list a night may
hold. A script that does not spell out its own receipt's name, one name alone,
is refused at the question, since `apply` could not tell that it ran, and so is
one whose receipt already reads `applied`. On yes, `apply` takes it as it takes
a hand-back: every digest again, the receipt read first, the checks below, and
the script run in the main checkout. It edits no checkout of its own, so its
receipt is read without a head: the refusal at the question is what keeps an
old one from answering. `report.md` lists every script question, whose script,
the answer, whether `apply` ran it or found the owner had in the terminal, or
that no record says, for a yes that `apply` refused, that failed or that was
never applied, and for one an older helper kept; and its receipt's last line as
it reads then.

**What the managed deny core refuses cannot be approved from a chat.** The core
binds the commands a session issues and not what a script runs, so `apply` would
be a way round it. It refuses as `needs the terminal` a script whose recorded
paths are not files of its worktree, one that names a command the core denies,
one that is neither Python nor shell, and one that asks for an administrator by
`sudo`, `gsudo` or `runas`. A script of the conductor's own may edit files of
any checkout of the run and no other. It reads words, as the guards do, and
a script built to hide what it runs passes it
(`docs/harness-boundaries.md`, *The guards' threat model*); the owner's prompt
is behind it.

**`approve-merge`** reads that the pull request is open and its checks are
green, puts `agent-merge-ok` on the issue and plans a night whose trigger is
the label and the question, or adds both to the trigger of one already to start
there. Where the run cannot keep that plan, or the answer `automerge` gave, the
label is taken off again, since a night would merge by it what no record says was
approved. One that could not be taken off is named, and a `no` to the question
takes it off first or is refused. The question is what counts where a night is running: that night may
have read the issue before the label, and an issue's change is new only to a
night that had ended. The conductor merges nothing. It calls `gh` itself rather
than a script of the repository's: `gh-label-ensure.sh` creates a fixed set of
labels this one is not in, and a helper there that added it would let a night
approve its own merge. A repository without the label is a refusal, and the
owner creates it.

**The night reads the label and finishes the pull request.** `/dispatch`
launches the group again on the branch it left, reviews it and merges it by its
own gates, and takes the label off at that launch
(`docs/commands/dispatch.md`, *An approved pull request*), so a pull request
that comes back open is asked about again. It names as `approval held` one it
cannot take, such as one whose worktree is gone. A repository reads the label
only once a sync has brought it that rule; until then the label records the
approval and starts the night, and nothing more.

**A merge question whose pull request ended is withdrawn** (#1871). A sync's
question stood for hours after the next sync had closed its pull request: the
owner had nothing left to approve, the session may not answer a merge question,
and an open one keeps the machine awake and the run from closing. So each `wake`
reads the pull request of every open merge question and ends one that is closed
or merged, printing `withdrawn Q<k> on <repo>#<n>: <why>`. It is kept with
`withdrawn`, the reason, and is no `yes` or `no`: it frees no row, counts as no
word of the owner's and brings a night that names it nothing, `approve-merge`
refuses it, and its issue, where it still waits on the owner, is `unasked`
again. A pull request GitHub does not answer for leaves its question open, and
one that is open is the owner's as before. Where a label put on for the question
cannot be taken off, the line is `not withdrawn …` and the question stays, sent
to nobody, for the next `wake` to try again, since that label would approve the
issue's next pull request unasked. For the same reason `approve-merge` reads the
pull request before it keeps the owner's Allow as a `yes`.

**The automerge setting answers a merge question in the owner's place.** In the
run `20261208-202554` the owner answered a merge question and asked that the
conductor answer ones like it from then on, since a green, clean pull request's
merge was always yes and each answer cost the night the owner's reply time
(#1013). `automerge on|off --by terminal|telegram` keeps the setting in
`state.json`, each change with who asked and when, and `status` and the report
show both, as `sleep` does. It is held to the prompt that holds an approval: it
is one of the subcommands the frontmatter does not grant and the hook asks
about, and `start` takes no flag for it, since `start` is granted. The
`Edit(artifacts/conduct/**)` grant reaches `state.json`, the gap *Grants* names,
so a session that wrote the setting there would route round the prompt, which
the rules forbid and no guard prevents (`docs/harness-boundaries.md`, *The
guards' threat model*). While it is on, `question add --kind merge` judges the
pull request at once and, where it passes, puts the label on and plans the night
as `approve-merge` does, then records the answer `yes` with the setting named as
what gave it: in the questions file, in `report.md` and in the Telegram summary.
Nothing is sent to the owner for it.

It passes only a pull request that is open, reads `MERGEABLE` and `CLEAN`, and
whose every check passed with none pending by `pr-checks.sh`. The label names
the issue, and the night finishes the pull request sent back for it, so the one
judged must be the only pull request GitHub lists as closing the issue, or a
reviewed part of it, below. The head
is read before the checks and again after the files, and one that moved between,
or between two of the tries below, is not passed. GitHub must list the files
whole, and no changed path, by its name before a rename or after, may be under
`.claude/`, where the settings hold the denies, the hooks guard, the commands'
and agents' frontmatter grant, deny and hook, and the gates run the scripts;
under `.harness/` or `harness_sync/`, which render them; under `.github/`, whose
workflows are the checks a ruleset requires; at the root alone, under
`tools/ci-runner/`, which runs their jobs, or `viewer/`, which this command's
script imports; a `CLAUDE*.md`, `.mcp.json` or
`.claude.json`, which a session loads; or a path naming a guard or a ruleset. A
payload's copy counts as the file. The list reads paths, not what a hunk
changes, so it leaves to the owner a command whose prose alone changed: a
frontmatter line cannot be told from a hunk without the whole file, and a
question too many is what the owner had before. Whatever it does not pass, and a
label that fails, leaves the question open with the reason `question add`
prints, and it goes to the owner as any other. A merge question asked before the
setting was turned on stays theirs.

**A part closes nothing, so the night's own result speaks for it.** The first of
two pull requests of an issue says `Refs`, so the rule above left every part to
the owner, however clean (#1314). Where no pull request closes the issue, one
passes on every test above and these:

- the newest night to take the issue records this pull request as the one it
  handed back or stopped on, its review ended `clean` after a round at least;
- that result's `decisions` hold `reviewed <oid>`, and it is the head judged: a
  green head nobody read is not enough, and a night from before that line has
  none;
- the description says `Refs #<n>` or `Part of #<n>`; and
- the repository's owner opened it, from a branch of the repository and no fork.

The merge leaves the issue open. The night that makes it says what landed and
what is left, and its dispatcher puts the row back with the rest, as after any
part (`docs/commands/dispatch.md`, *An issue landed in parts*).

**A read GitHub did not answer says nothing against the merge.** The same run
left a pull request to the owner over one dropped connection, its checks green a
minute later, and another over the `UNKNOWN` GitHub reads for some seconds after
`main` moves; one stood 20 minutes (#1221). So a read that fails, and a merge
state of `UNKNOWN` with nothing else wrong beside it, are read again, the whole
judgement from its first read, for `ASKED_WAIT`, three minutes. Where none
answered, the question goes to the owner with `GitHub did not answer` in its
`asked:` line, and each later `wake` tries it again, for `WAKE_WAIT`, half a
minute shared by all such questions, until it passes, is refused or is answered,
while the setting is on and the run is not stopped. Both, and that the question
is still open and alone on its issue, are read again before the label goes on,
since the owner may have spoken during the wait. One that passes there is
answered before the `wake` asks it or starts a night, so it closes by itself,
sent or not. A refusal is final: a check that failed or is pending, a conflict,
a guarded path, another pull request closing the issue, or a head that is not
the first one read is not tried again, and a `wake` that finds one says so once.

**A reserved decision is asked on its own first.** The label answers the
decision an issue leaves to the owner and a resource only they have, beside the
merge (`docs/commands/ship.md`, *Dispatched: the one token /dispatch passes*),
on the ground that the owner was asked about the pull request as it stands.
Under the setting nobody is, so a hand-back whose `why` names either is put to
the owner as an `answer` question, which `issue_decisions.py` records under the
issue's `## Owner decisions`, and the merge question follows once it is
answered. Whether a `why` names one is the session's reading: the night's reason
is free text, which the helper cannot judge. What the helper holds is the order:
a merge question is left to the owner while another question of the run on the
same issue is open.

The label binds the approval to the issue, not to a head, as the owner's own yes
does, and `/dispatch` binds it on: it finishes only a pull request whose head is
the one its worktree was sent back at, and holds any other
(`docs/commands/dispatch.md`, *An approved pull request*). That night may push
to it before it merges, under its own review and gates. A touch set that widens
is no question at all: an open pull request widens it for a fix it needs
(#1010).

## Filing an issue

The conductor files an issue where a night leaves a finding for a sibling
repository, or the owner asks for a change in the chat. Its denies keep it from
the issue helpers, so each filing was a script of its own, and so an approval;
on 2026-12-22 four of them cost the owner four prompts in one session, and they
asked for the conductor to file by itself (#1263).

**`file-issue` files, and does nothing else.** It takes a repository of the
run's scope and a text file under the run's directory, and hands the text as
bytes to that repository's own `gh-issue-create.sh`, which holds the closed
sets, the trailer and the refusal of a private target's name in a public
repository. Its route is `hand` or `request` and no sweep's, whose last line
says a second reading the conductor never had (`docs/harness-boundaries.md`,
*Grant inventory and push helpers*). Nothing in the text is run or named on a
command line. A checkout whose copy of that helper refuses no private name yet
is refused until a sync brings it one. Before it files, it refuses a text that
any run of this checkout filed already, in whichever repository, and a title an
open issue there has, read from the whole list. Only an issue the owner or an
admitted workflow opened counts, since a stranger who guessed a title would
otherwise suppress a finding. The row is then placed by that repository's
`tasks sync`; one that did not move is said, and the exit stays 0, since a
refusal would read as leave to file twice.

**`autofile on|off --by terminal|telegram` is what lets it file unasked.** It
is kept in `state.json`, shown in `status` and the report, and put to the owner
by the hook, as `automerge` is (*Approvals*), and `start` takes no flag for it.
It grants one thing: `file-issue`, up to fifty issues a day, the owner's
number, so a loop cannot fill a public tracker. It lifts nothing for a script,
a merge, a label or a comment. The day is the machine's, and every run of this
checkout counts towards it. The setting and the count are files the
`Edit(artifacts/conduct/**)` grant reaches, the gap *Approvals* states for
`automerge`: a session that wrote them would route round the prompt, which the
rules forbid and no guard prevents.

**The issues of security alerts are outside it**: `survey` files and reopens
them whatever the setting says, and they count towards no day's fifty, since
their text is the helper's and not the session's (*The survey*).

**Without the setting a filing is an approval, `approve-issue`.** The same
options file one issue at the owner's prompt, which carries its title: with the
setting off, on a stopped run, or past the day's fifty. The two are two
subcommands so that the hook need not read the setting: `approve-issue` never
runs without the owner's prompt, `file-issue` never meets one, and the helper
refuses the second where the setting does not cover it. One subcommand would have the hook
read the setting before the line runs, and a loop past the limit would file on
the leave its first pass had.

**A filing is on record before GitHub is asked**, in the run's `filed.json`, so
filings side by side cannot pass the limit. A refusal before anything reached
GitHub takes the record away. A filing whose end is not known, a time limit or
a dropped connection, keeps it, counts towards the day and holds its text back
for fifteen minutes, by when the list shows the issue if there is one. The
report names each filing under *Issues filed*.

`issue_filing.py` holds the half with no rule of the run's in it: the title,
the digest, the read for an open twin and the call. It is the payload's, since
an executor's `gh-issue-sibling.sh` files in a sibling through it too (#1264),
so what is left for `file-issue` is a change the owner asks for and a finding no
executor could file.

## Resume

The session is disposable: all state is under `artifacts/conduct/<run>/`.

| File | What it holds |
|---|---|
| `lock.json` | The pid and start time of the session holding the run |
| `state.json` | Pairs, their range, the priority, the mode and each change of any, `--sleep` and each change of it, language, scope and what was added to it, the sessions that held it |
| `plan.json`, `questions.json`, `survey.json` | Their sections above |
| `outside.json` | The issues outside the scope the owner was told of |
| `news.json`, `listener.json` | What changed in the scope between two reads and whether the session was told; the listener's pid and start time (*News*) |
| `listener.log` | When each pass of the listener began, what it waited in and what it moved (*Waking*) |
| `red.json` | Since when each open red `main` is so and how often the session was told (*Waking*) |
| `retries.json` | The tries of a red `main` the listener last dispatched for, by repository (*Waking*) |
| `readings.json`, `stands.json` | The machine's readings since the last move of the pairs (*Budget*); what stands, since when and whether it was told (*Waking*) |
| `slept.json` | Each sleep of the machine a process of the run found, from when to when (*Sleep*) |
| `day.json` | The number of executors less heavy work's seats, those at work and why most of the idle ones are, over the last day, a record at each change and every ten minutes, for the run viewer's line on how long they stood idle |
| `syncs.json`, `sync.json` | The syncs nights handed back to wait on a fix, and the last `sync.yml` dispatch: the commit, when and why, and the last run looked into for syncs it put off (*Waking*) |
| `open_syncs.json` | The sync open where a night is at work: its head, what it changes, what it was judged beside and why it may not start there (*Budget*) |
| `children.json` | For each step its process's pid and start time, share, and the child's `/dispatch` run where it resumed one |
| `<step>.out`, `<step>.err`, `<step>.result.json` | What a night printed and returned |
| `journal.md`, `report.md`, `stop` | One line per wake; the report; the owner's stop |

`artifacts/conduct/open` names the open run, and there is one. `start` takes it
for the calling session, unless the session that holds it is alive. Every later
`wake`, `plan`, `question`, `apply`, `approve-merge`, `absorb` and `resume`
refuses a session that does not hold it, so a restarted one cannot work under a
lock the watchdog reads as dead.

| What happened | What `resume` does |
|---|---|
| The session ended and a child lives, its pid and start time both matching | `rewait`: a new waiter, and nothing is launched |
| The child is gone and its night's result is there | `done`: `absorb` reads it |
| The child is gone with no result | The repository is read from GitHub and from its own `/dispatch` state, never from the plan: an issue a night could take, a night still open there, whatever became of its issues, or an open sync makes it `relaunch`, and that `/dispatch` reopens its own run; otherwise `done` |
| A wait | `rewait`, or `done` where it had ended |

A pid alone is no proof of life, since a restarted machine gives it to another
process. A relaunch here counts as no death of the night's: the machine
stopped, not it. Every open question is asked again, so an answer that reached
nobody costs one repeat.

**The watchdog**, `conduct_watch.py`, is run by Task Scheduler every ten
minutes. When a run is open and neither its session, a child nor a waiter is
alive, it sends one message per stop (`README.md`, *The conduct watchdog*).

## The end

`wake` prints `end` when nothing runs, nothing is asked and every open issue
in scope is paused, tracking, dated, waiting on the owner, in a repository not
conducted or in one whose last nights merged nothing, or is blocked only by such
issues or by one outside the scope, and no repository is to be added (*Adding a
repository*). It reads them from GitHub then, not from an earlier survey. An
issue that is none of those, or that the owner answered since its repository's
last night, prints as `plan:`, which the session answers with a step or a
question. An issue that read found newly waiting on the owner, which no line
has told the session, prints as `news:` (*News*).

`report` closes the run only when nothing runs and no question is open, so a
run that waits on an answer is still open when the answer comes. After `stop`
it closes with its questions unanswered. `stop` starts nothing more and leaves
a running night to its own end: the night's own stop file is in its
repository.

## Sleep

A run works for hours with nobody at the machine, so `--sleep`, off by
default, lets it suspend the machine once nothing is left for it to do, as
`/ship --sleep` does (`docs/commands/ship.md`, *Step 7: sleep, only when
asked*). `start` keeps it in `state.json`, so a resumed run has it whatever
the resuming line says, and the owner turns it on or off for an open run as
they change its pairs: `sleep on|off --by terminal|telegram`, each change kept,
listed by `status` and the report. A resume whose line names `--sleep` turns it
on, since the owner typed it, and one whose line does not leaves it as it is.

`sleep check` is read as the last act of every turn of a run that has it, and
says `sleep:` in two cases alone:

- **The end**: `report` has closed the run, so its report is written and its
  summary sent first.
- **A usage limit** has ended every night: nothing of the run is running but
  `limit-reset` waits, and the first reset is an hour or more away, since a
  sooner one is waited out awake. The owner is told first, in Telegram, with
  the reset's time. The run stays open. A suspend keeps every process, the
  session, its listener and each waiter, so once the owner wakes the machine
  after the reset, a wait sees its time has come at its next look, at most
  five minutes on, and its exit wakes the session as it would have. There is no
  wake timer: Windows runs one only where its power plan allows wake timers,
  a setting the run does not change, and a machine woken with nobody at it is
  what `--sleep` is there to avoid.

Either way it says `stay:` while a question is open, since an answer from
Telegram could not reach a sleeping session, while the process of any step
but those waits is alive, a night outliving its step included, and while any
other `claude.exe` runs on the machine, since another Claude Code session may
be working and a night's dispatcher and executors are among them. An idle
session in another terminal counts too: whether one is working cannot be read
from outside it, so the owner closes it or turns sleep off. Only the native
install runs as `claude.exe`; the npm one runs `node` behind `claude.cmd`, so
where `claude` on `PATH` is not `claude.exe` the check refuses, and nothing
sleeps. It says `stay:` too while a `/deps` night, or the chain between two
of its nights, runs in a checkout of any of them: either holds the
machine awake by a power request (`docs/commands/deps.md`, *Power and the
schedule*), which an explicit suspend does not honour. Before the suspend,
each step that failed and each hand-back still waiting on the owner is told in
Telegram.

Each case is tried once, kept in `state.json` as what `sleep:` was said for:
once the owner has woken the machine, the next turn, which the listener's exit
or their own message starts, says `stay:` rather than put it back to sleep,
until a later limit's reset is a new case. `tasklist`, which reads the other
sessions, is found on `PATH` alone, never in the checkout.

**While something is at work the machine does not go to sleep by itself**,
whatever `--sleep` says: that switch is of what happens once nothing is left
to do. On 2026-12-26 a run started with `--sleep off` stood for 51 minutes in
the middle of the night, put to sleep by Windows' idle timer (#1534). So
`conduct_run.py run` holds `awake.py`'s request for as long as its night or
its wait lasts, and `listen` for as long as the process of any step is alive,
a night whose waiter is gone among them; what the request is, and its battery
floor, is `docs/commands/dispatch.md`'s, *A machine that stays awake*. A run
that only listens holds nothing, so one that waits on the owner lets the
machine sleep.

**A sleep that came all the same is told once and counted against nobody.**
The first of those processes to find it keeps it in `slept.json` and writes
`the machine slept 03:41 to 04:32` in the journal, and `status` prints every
sleep kept in one such line, with the day of one before today. What `stands`
counts moves past it, so an executor silent for 20 minutes before is silent
for 20 after, and so does the `until` a wait gives its condition; a date that
is itself the condition does not move.

The suspend is `system-sleep.sh`, reused as it is, under an exact grant with no
`:*` for the reason `/ship`'s has none. A non-zero exit is told to the owner as
not suspended and changes nothing else: the run is closed or waits as it was,
and its case counts as tried, so the next turn does not try it again.

The watchdog needs nothing of its own here. A run that slept at its end is
closed, which it reads as no open run; one that slept on a limit has its
session alive through the suspend, each process with the start time it had, so
it reads as running. Only a session that died is reported, as before.

## Token cost

The design's estimate, not a measurement: 20 to 50 wakes a day, about the cost
of one or two `/ship` runs. `report.md` gives the tokens of each repository,
the dispatcher's and its executors' together, and those of every session that
held the run, summed from its transcript and so including whatever else that
session did. The first real run's figures replace the estimate here.

## Grants

The frontmatter grants the three helpers but for the three approvals, the
`automerge` and `autofile` settings and the hooks' own `prompt` and
`permission` (*Approvals*),
the run's own files, the suspend and the channel's two tools. It denies
`claude` as a shell command, since `conduct_run.py run` is the only launcher,
every agent profile, since it starts sessions and not agents, and the
issue-filing helpers, since an issue is filed by the repository's own night, or
by `file-issue` and `approve-issue` (*Filing an issue*).
`conduct_checks.py rerun` is the only rerun granted: no `gh run rerun` is.
`bash .claude/scripts/system-sleep.sh` is granted exactly, with no `:*`
(*Sleep*). `Edit(artifacts/conduct/**)` is for the plan, question and answer
files; it also reaches the helpers' JSON, which the session never edits, the
gap `docs/commands/dispatch.md` states for its own in *Grants*. The grants
auto-approve and the denies refuse: a tool the frontmatter does not list stays
callable under the permission settings.
