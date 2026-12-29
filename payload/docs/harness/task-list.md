# The task list

The shape of the task list and the rules that place its rows. One helper,
`dispatch_board.py tasks`, owns both: it is the only code that writes the
list, and it refuses, before writing, a list `board` would refuse. No
session edits the list by hand (`.harness/agent-rules.md`, *Working in a
target*), and the list carries no note of its own rules: this file is that
note. Where the list lives is `.harness/agent-rules.md`'s; when each event
happens is `docs/harness/working-rules.md`'s, *Issues and the task list*.

## The shape

`tasks init` writes an empty list, or takes the text above an existing
list's first section off and puts its one-line preamble there. Below the
preamble come exactly four sections, in this order, each a table or the
bare word `none`:

| Section | Columns |
|---|---|
| *In progress* | `Group`, `#`, `What`, `Branch or PR`, `State` |
| *Remaining* | `Wave`, `Group`, `#`, `Task`, `Labels`, `Depends on`, `Model`, `Parallel with / conflicts` |
| *Tracking* | *Remaining*'s |
| *Paused* | `#`, `Task`, `Labels`, `Why paused`, `Resume when` |

- **The `#` cell** is an issue number, or `owed (not filed)` for work with
  no issue. Anything else, a dash included, is refused: a row that names
  no issue and is not owed has nothing GitHub can settle.
- **A row lives in one table only**, and the list holds no history: no
  note of what merged or closed, which git and the closed issues keep.
- **`Group`** is a letter and a number (`A1`). In *In progress* it is the
  group the row carried in *Remaining*, kept so a conflicts cell naming it
  still sees it, or `—` for work no group held. In *Tracking* it may be
  `—`; in *Remaining* every row has one.

## Where a row sits

The issue's live state decides the section, and the helper reads it from
GitHub rather than from the caller:

| State | Section |
|---|---|
| Open, labelled `paused` | *Paused*, unless a session has it *In progress* |
| Open, labelled `tracking` and not `paused` | *Tracking* |
| Open, neither | *Remaining* |
| Taken up by a session, its own branch or worktree named | *In progress*, until the work ends |
| Implemented by an open pull request | *In progress*: a row for each open, unpaused issue it closes, or one owed row when it closes none |
| Closed | No row, once *In progress* has ended its own |

An *In progress* row is the working session's, or a `/dispatch` run's: no
label and no close moves it, since another session's row is never the
helper's to drop, and it ends only through `tasks done`, or `tasks back` for
work that ends with its issue open, which `/ship` step 6 runs. An issue a
dispatched merge left open is the exception: `tasks done --run` ends its row
with its group's, and `tasks place --run` gives it a new one
(`docs/commands/dispatch.md`, *Low batches* and *An issue landed in parts*).
`tasks reconcile` names a
stale *In progress* row with the call that ends it, a run's with that run's
own call, such as `tasks done --run`, read from its `state.json`.

## Placing a row in Remaining

- **Waves** order the table top to bottom in the order rows can be
  implemented, and a row never sits above one it depends on; within a
  wave, and in *Paused*, undated rows come first, then dated ones nearest
  first. Rows of one
  wave can run at once unless *Parallel with / conflicts* says they share
  files.
- **Groups** are rows worth one session and, where code or docs change,
  one pull request: they touch the same files or owner, or need the same
  background, so reading it once serves all. Rows of a group sit adjacent
  and stay at about three issues or one family. A group never spans a
  wave, a dependency or a model; a row that shares nothing with its
  neighbours is a group of one, unless a low batch takes it. A re-cut never
  reuses a letter and number an *In progress* row still carries: every
  `tasks` write refuses a row that newly takes such a letter and number, and
  lets through one keeping the group it already had (`unheld` in
  `dispatch_board.py`). Nor does a
  run reuse the letter and number of a group it finished, whose record is
  the morning report's, or give one it sent back an issue that group did
  not hold: its `tasks place` and `tasks move` refuse both (`reused` in
  `dispatch_run.py`).
- **A low batch** is a group of rows whose issues are all labelled `low`,
  in one wave and on one model, with nothing holding them: they share it
  even when they share no file, so one pull request, one review and one CI
  run close several. Rows that share a file go together first and the rest
  fill the batch, to about six issues, a starting point and not a
  measurement. Five kinds of row stay out:
  - one that `OWNER`, a date, another issue or an *In progress* row's files
    hold, or whose issue the owner did not open, since one held row holds
    its whole group;
  - a `medium` or above;
  - a low too large to share a session, such as a sweep's list of a dozen
    items;
  - the `Low findings batch` issue, below;
  - where `docs/harness-local.md` *Documents* names a change contract, one
    that contract does not let a pull request hold with the others, by its
    class or by a bound inside the class, such as one service's slice.

  `board` prints a `low batch` line for ready, free lows cut one to a group
  in one wave and on one model; whether they belong together is still the
  session's judgement. An issue the batch cannot finish is left out of its
  pull request and gets a row of its own again, marked `OWNER`
  (`docs/commands/dispatch.md`, *Low batches*).
- **The `Low findings batch` issue** takes a group of its own. `board` and
  `wake` hold that group until the issue has five open items or one added
  three days ago, or nothing else in *Remaining* is ready, and its *Task*
  cell ends on its open items, `(3 open items)`, as the last `tasks
  reconcile`, `sync` or run-less `place` counted them. A pull request takes at
  most 15 of them, or the target's `batch_part`, and the row claims that part's
  files, read from the issue: neither its *Task* nor its *Parallel with /
  conflicts* cell names one (`docs/commands/dispatch.md`, *The low findings
  batch*).
- **A split issue** (`docs/commands/dispatch.md`, *A long issue split*) keeps
  its row, whose *Depends on* names its parts. `tasks split --run` gives each
  part, an issue of its own, a row in a new group of the same wave and model,
  above it.
- **`Depends on`** is `none`, issue references (`#n`, `after n`, `waits
  on n`), another repository's issue as `<owner>/<repo>#n`, ISO dates,
  or `OWNER` for an owner's decision, and after a `;` a reason in words,
  which is kept and never judged: `OWNER; the owner rewrites it by hand`.
  A part after a `;` that opens on an issue, a date or `OWNER`, or on a wait
  word and a bare number that is no length of time, `until 1440`, is another
  wait and no reason, and a reason may not hold the word `OWNER`, which marks
  the row wherever it stands. A wait on something no issue list holds, a
  release or a supplier, is a date to look again on with its reason,
  `2026-01-31; the supplier's release`, never words with no end: on that day
  step 0.5 of the night, or the session that owns the list, looks and sets the
  next date or takes it out. An issue labelled `question` carries `OWNER`, in
  any case GitHub spells the label. The helper rewrites a row's *Labels* cell
  only when the row changes section or `tasks sync` is given a cell of it, and
  a conducted night's rebuild and each of its wakes do for a row an answer
  frees, so the board also reads each issue's live labels: a `question`,
  `paused` or `tracking` added on GitHub to a row that stays where it is holds
  the row as one in the cell does (`_blocker` in `dispatch_board.py`).
  **`agent-skip`**, in the cell or live, makes the row the owner's whatever
  *Depends on* says: no date, answer or `--berserk` frees it. The `tasks`
  writes refuse a cell of words alone, or with a date or an issue inside a
  sentence, and say how to write it (blueprint-harness#1355); one written
  before that holds its row, since the board cannot judge it, and so does a
  number no issue in the list holds, such as a typo or a pull request's.
  Another repository's issue holds the row until `gh-issue-state.sh` reads it
  closed, so one that cannot be read holds it too, and one written without its
  owner, `<repo>#n`, is refused.
- **`Model`** is the session's: `Opus` where an error is a silent miss (a
  test that cannot fail, harness guards, locking, erasure, cross-cutting
  CI), `Sonnet` where a gate, a test or a mutation proof catches it.
- **Unplaced.** A row the helper adds with no wave and group the caller
  chose goes to the last wave under a fresh `U<k>` group with *Depends on*
  `unplaced: no session has chosen its wave and group`, before any
  dependency the caller gave or the row had, which the board holds until a
  regrouping replaces it: a running `/dispatch` night's `tasks place` after
  an exit, or the next step 0. Grouping is a judgement, so the helper never
  makes it, and of the rules above it refuses only a group spanning a wave
  or a model. `to-place` prints that dependency, and a `tasks place` given
  none keeps it. The order is the regrouping's to keep:
  the helper puts a row it adds after its group or wave, and a *Paused* row
  last.

A row the helper adds takes the issue's title as its task only when the
repository owner opened the issue, or a workflow of the repository opened it
under a title `gh-issue-owned.sh` admits (`docs/harness-boundaries.md`,
*Headless dispatched sessions*); any other reads `Issue #<n>, not opened
by the repository owner`, since the dispatcher reads the list and a
stranger's title is text it would read as the owner's.

*Paused* rows take *Why paused* and *Resume when* from the caller, or say
the label and its removal. A row leaving *Paused* returns unplaced: its old
wave and group were not kept.

## The events and their calls

Every event in `docs/harness/working-rules.md`'s list is one call. Each
takes no path and no run: the list is the one `.harness/config.json`
names. A write that would leave a list `board` refuses is refused whole;
each reads the file again before replacing it, and starts over when
another session changed it in between, but for a regrouping, which is
refused then.

| Event | Call |
|---|---|
| Work starts on an issue | `tasks start <n> --branch <b> --worktree <w>` (`--what` when the issue has no row) |
| Work starts with no issue | `tasks start owed --branch <b> --worktree <w> --what <text>` |
| A pull request opens | `tasks state <n> 'PR #<p> open'`, or `state owed … --branch <b>` |
| A pull request merges | `tasks done <n>`, or `done owed --branch <b>` |
| Work ends with its issue open | `tasks back <n>`; a row `tasks start` saved no line for goes where its labels put it, unplaced, or placed by `--wave`, `--group` and the other cells; a saved row whose group a re-cut moved takes that group's wave and model |
| An issue is filed | The filing helper calls `tasks place <n>`; a session placing it itself adds `--wave`, `--group` and the other cells |
| An issue is closed, reopened, paused or unpaused, or its `tracking` label changes | `tasks sync <n>`; `issue_decisions.py` runs it after `close` and `unblock` |
| Any doubt about the whole list | `tasks reconcile` |
| One row's cell is wrong | `tasks sync <n>` with that cell, such as `--depends none` |
| A regrouping | `tasks rewrite --from <file> --read <copy>` |

- **`tasks sync <n>` with a cell given** writes it on a row already in its
  section and prints what each changed cell was: `--task`, `--wave`,
  `--group`, `--depends`, `--model` and `--conflicts` in *Remaining* and
  *Tracking*, `--task`, `--why` and `--resume` in *Paused*. A cell the
  section has no column for is refused, and so is a `--depends` in none of
  the forms above; *Labels* becomes GitHub's, only a `--group` ends an
  unplaced row's wait, a `--depends` alone standing beside its mark, and a
  `question` keeps its `OWNER`. With no cell it moves a row by its labels
  and counts a low findings batch's items.
- **`tasks reconcile`** reads every issue through `gh-issue-list.sh` and
  each owed row's branch through `pr-for-branch.sh`, and applies every
  rule above at once outside *In progress*: rows of closed issues deleted,
  rows moved by label, a low findings batch's items counted, and open issues
  with no row added unplaced. It names
  each change, and each row it leaves for a person: one naming no issue
  here, as a deleted issue's does, which outside *In progress* stops a night
  until `tasks sync <n>` deletes it, and there ends through `tasks done` or
  its run's own call; an *In progress* row whose issue closed or whose owed
  work merged, with the `done` that ends it; and an open issue whose pull request merged
  without closing it. Of the rows a `/dispatch` or `/deps` run moved it
  names only one whose issue closed and whose executor is not running:
  `done --run` for a merge the run verified, `verify` before it for one
  only claimed, `back --run` for a group handed back, and otherwise the
  run, whose `resume` names what it needs (`row_end` in `dispatch_run.py`).
- **`tasks reconcile` compares each *Depends on*** in *Remaining* and
  *Tracking* with the section of that name, a heading `Depends on`, in the
  row's issue, and reads the issue's earlier texts from its edit history
  through `gh-issue-depends.sh` (#1308). A reference the section named once
  and no longer does was copied from it, so it is dropped from the cell. One
  it never named is a session's, a conflict say, and stays; so does one the
  cell gives words of its own, `#7 (same files)`, which is how a session
  keeps a reference the issue has dropped. Each that stays is named while it
  is open, and so is an open one the section names and the row does not: the
  rebuild settles those. An issue that never had the section, or that
  `gh-issue-owned.sh` does not name, is not compared.
- **`tasks reconcile` names each *Depends on* a session has to settle**: one
  in none of the forms above, `… is written the old way`, and one with a
  reason whose date has come, `…'s date to look again on, …, has come`, which
  no longer holds the row. It changes neither. A night's step 0.5 settles both
  at its re-cut. An old cell is written in the form the line names, its words
  kept after the `;`, or the `tasks rewrite` is refused. For a date, the session
  looks whether what the reason waits for is there, by the issue and what it may
  read, and takes the date out, leaving `none` where nothing else is waited for;
  where it is not there or cannot be told, it sets the next date with the
  reason.
- **`tasks rewrite`** takes a whole list a session wrote and replaces the
  live one with it, refused unless *In progress* is unchanged and every
  issue's row is still in its section, and unless every *Depends on* in
  *Remaining* and *Tracking* is in one of the forms above, an old one
  included: a rewrite re-cuts waves, groups and
  cells, and adds, drops or rewords only owed rows. The session copies the
  list with `cp`, makes the new one from that copy and gives the copy as
  `--read`: a list that is no longer byte for byte the copy is refused, since
  the write would undo what another session changed in between (#1579), and
  the regrouping is made again from a new copy. `/dispatch`'s own
  `rewrite --run` holds the same line, its copy the one `board --run` kept.
- **A sync pull request gets no row.** It has no issue, `/dispatch` reads it
  from `sync_pr.py list`, and it lives for minutes; `/ship sync #<n>` writes
  nothing to the list.
- **A `/dispatch` executor writes no list.** The dispatcher sets
  `HARNESS_DISPATCHED` in each executor's environment, every `tasks` write,
  run-less or `--run`, refuses under it (#604), and a filing helper files
  and places nothing; the dispatcher places what the result's `filed`
  names, through `tasks place --run`, but for a `<repo>#<n>`, which is a
  sibling's.
- **A filing that cannot place its row still files.** The helper says so on
  stderr with the call that repairs it and exits 0, since a non-zero exit
  would read as a failed filing and file it twice.
  `gh-issue-harness.sh` and `gh-issue-sibling.sh` file in another
  repository, so they place nothing: that one's next `tasks reconcile` adds
  the row.
