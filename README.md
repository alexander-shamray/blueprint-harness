# blueprint-harness

The shared Claude Code harness for the three Blueprint repositories
(`blueprint-backend`, `blueprint-frontend`, `blueprint-admin`), those built on
them and `guidance-assistant`, which uses their packages: the hooks, scripts,
commands and workflows they have in common live here once, and a sync tool
renders them into each target through an ordinary pull request.

[`docs/FEATURES.md`](docs/FEATURES.md) lists what the harness gives a
repository, and [`docs/TECH-STACK.md`](docs/TECH-STACK.md) what it is built
with and why, each line with its owner.

## Layout so far

- `targets.json` — the public repositories a sync reaches; it reaches the
  private ones too (*The private targets*).
- `harness_sync/` — the sync tool, Python 3.14 standard library only; its
  tests are in `harness_sync/tests/`.
- `docs/` — this repository's own documents beside the rendered ones (*The
  rendered root*): `FEATURES.md` and `TECH-STACK.md`, the two pages for a
  first-time reader, `harness-local.md`, `onboarding-a-target.md`,
  `commands/conduct.md` and the generated `setup/`.
- `measure/` — the stop counter (`stops.py`) and its tests; `docs/` holds the
  November baseline it produced. Beside it the line counter, `lines.py`
  (*Counting lines*), the coverage run, `coverage.py` (*Measuring
  coverage*), and `runs.py`, which counts what merged tasks' sessions waited
  for and which suites they ran (*Counting runs and waits*).
- `viewer/` — the local page that follows runs by their logs, and its tests
  (*The run viewer*), a file for each thing it shows (*The viewer's parts*).
- `tools/ci-runner/` — the self-hosted runner on the owner's machine for the
  private targets, its switch, the watch that reports it offline and their
  tests; its `README.md` owns them.
- `setup/` — `manifest.json`, the tools each role here needs, with the file
  that sets a version where one does, and the suite that holds this
  repository's first-time setup documents and the cross-repository index under
  `docs/setup/` to what the payload's generator,
  `payload/.github/setup-gate/setup_docs.py`, writes from it, so a manifest or
  pin change without them is red in `sync-tool`. The generator is every
  target's, rendered with its gate (that directory's `README.md`); it also
  checks a machine's tools for a role, and its `links` command checks that
  every external URL in the manifest and the documents answers 2xx, which
  `setup-links.yml` runs weekly in every target with a manifest, filing one
  issue per dead link. Beside it, the doctor (that README, *The doctor*) checks
  and installs a machine's tools, clones every target, takes the secrets a role
  needs and runs each first step; `setup-tools.yml` runs its check on a clean
  Ubuntu, Windows and macOS runner of each public target. The generator writes
  `mkdocs.yml` too, the MkDocs Material site over the documents, which
  `setup-site.yml` publishes at
  <https://alexander-shamray.github.io/blueprint-harness/>. The same suite runs
  the gate's coverage scan, `setup_coverage.py`, over this repository: every
  program its scripts, hooks and workflow steps start is one the manifest
  names.
- `payload/` — the managed files, laid out as a target repository is
  (`payload/.claude/…`, `payload/docs/commands/…`, `payload/docs/harness/…`,
  `payload/.github/…`),
  plus `payload/.harness/settings.base.json`, which every target's
  `.claude/settings.json` is rendered from, and `payload/.harness/render.py`,
  a copy of `harness_sync/render.py` kept identical by a test, and
  `payload/.harness/agent-rules.md`, the working rules each target's
  `CLAUDE.md` is to import (every target's does, this repository's root
  `CLAUDE.md` included), whose always-loaded bytes
  `harness_sync/tests/test_always_loaded.py` holds to a budget. Not live here:
  the root is rendered from it (see *The rendered root*).
- `targets/` — a copy of each other public target's `.harness/config.json`,
  which `harness_sync/tests/test_ruleset.py` and `test_target_configs.py` read
  as the targets' configs, and which *The sync workflow* keeps level with the
  original but for `own_words`, which a copy leaves out.
- `.harness/config.json` — this repository's own sync config.
- `IMPORT.md` — the backend commit the payload was taken from, and which file
  went to the payload and which stayed in backend, with the reason for each.
- `.github/workflows/ci.yml` — `sync-tool`, this repository's own
  suites and checks and the viewer's, those that hold the page to a time alone;
  and `payload-suites`, which applies the payload to a
  worktree of the commit and runs the payload's suites there, with
  `payload-viewer`, which runs the viewer's in such a tree. What is required on
  `main` is `sync-tool` and the last jobs that report over the others
  (*Changes*). Every host
  runs the whole `.claude/scripts` suite, Ubuntu across two
  `--slice` legs, macOS across two long ones and a short one, and Windows across eight; the gates run on
  Linux, and Windows adds the comment gate's suite for its fixture. A pull
  request that reaches nothing the windows and macos legs test skips their
  test steps and still reports the check, and so does a push or a guard whose
  leg `main` has passed over the same bytes; `harness_sync/legs.py` owns what
  reaches them. On a push to `main` whose first attempt does not pass,
  `.github/workflows/main-red-rerun.yml` reruns the failed jobs once and
  comments the failed jobs and steps on the open *Flaky tests tracker*; a run
  cannot rerun itself while its own jobs run, so that is a workflow of its own.
  Only a later attempt that is red too has the `main-red` job file
  `main is red: ci`, the issue `/ship` step 6 stops on, and a rerun that
  does not start files it from the rerun workflow instead. While that issue is
  open the managed `.github/workflows/main-red-retry.yml` runs
  `.github/main-red/retry.sh`, which reruns the failed jobs again on a bounded
  back-off and closes the issue on a green try, or, where the runner alone
  made a push run red, on a newer push run of the same workflow that is green;
  it runs the rendered copy on `main`, so a change to the payload's, that
  second way included, is live here once a sync renders it
  (`docs/harness/working-rules.md`, *CI*; its cases are in
  `harness_sync/tests/test_main_red_retry.py` and `test_main_red_retry_push.py`).
  Each filer, the sync and
  ruleset ones below too, takes for the one already open only an issue the
  owner or the workflow token opened, as `main-red-open.sh` does. Each filing, and
  not a comment on one already open, is then a comment on the open
  *Red main tracker*, labelled `tracking`, which the payload's recorder
  `payload/.github/main-red/record.sh` files when none is open (both
  workflows run the payload's copy rather than the rendered one, so a
  change to it is live here before a sync renders it; each target's own
  filing job runs the rendered `.github/main-red/record.sh`, and each has a
  merge-time `main-red-guard` workflow of its own; the recorder's cases are in
  `harness_sync/tests/test_main_red_job.py`): the run, the head commit, the
  pull request it was merged from, and each failed job with the first
  failure line of its log, so a cause that recurs can be counted (#1113).
  Where no runner took a failed job, it writes that at the top of the filed
  issue as well, so nobody looks for a commit to revert (#1259).
  It also says why that pull request's own checks passed: how each failed
  job ended in its runs on the head it merged at, and how many commits of
  `main` the newest of those runs never saw, which counts a fault two pull
  requests made only together apart from one a pull request carried alone.
  A failed test is counted
  there by its id, from unittest's `FAIL:` or `ERROR:` line or a .NET
  runner's `failed` or `Failed` line, against the
  workflow's own earlier records: on two within seven days, or three in
  all, this one included, the recorder files a `bug` labelled `medium`,
  `A red main's cause recurs: <id>`, whose work is to remove the cause, or
  comments on the one open, and says which on the record; one neither
  found nor filed turns the job red once the record is made. Only each
  failed job's first failure line is counted, and a gate, dependency or
  runner cause has no id to count by, so whoever states a cause files
  nothing more for a test the record's `Recurs` section lists with its
  issue filed or commented on, and counts and files every other cause, as
  `docs/harness/working-rules.md`, *CI*, says.
  A red push run of `rulesets.yml`, or a red `sync.yml` run, files none, on
  purpose: that issue stops every landing and opens by asking for a revert,
  which does not answer a ruleset changed by hand or a failure on a target's
  side. A live
  ruleset that differs turns every pull request's required `rulesets` check red
  anyway, and its scheduled run files an issue of its own; a red sync leaves a
  target behind until a rerun or the next scheduled run, or a copy under
  `targets/` stale, neither of which stopping landings would bring nearer, and
  it too files one of its own (*The sync workflow*). A defect in `harness_sync`
  that turns either red is seen in that run and is reverted as any other. A
  `ci.yml` GitHub cannot start reports no required check, so its pull request
  cannot land.
- `.github/workflows/codeql.yml` — CodeQL's default suite over this
  repository's Python and workflows, the payload's included (*Changes*).
- `.github/workflows/sync.yml` — the sync pull request `main`'s payload opens
  in each target, every four hours or on dispatch (*The sync workflow*).
- `.github/workflows/action-pins.yml` — the weekly comparison of each action
  pin here and under `payload/` with its newest release, filing one issue for
  those behind (`docs/harness-local.md`, *Residuals*).
- `.github/workflows/suite-seconds.yml` — the weekly look at how evenly the
  suite's slices share it, filing one issue when the seconds they are cut by
  need renewing or a system another slice (`docs/harness-boundaries.md`, *The
  suite's shard runner*).
- `.github/workflows/runner-watch.yml` — the hourly look for a private
  target's runner that takes no job, or whose repository is no longer private
  (`tools/ci-runner/README.md`, *When it
  goes offline*).

## The rendered root

This repository is a sync target of its own (spec 5.1, *Self-hosting*), and
its sessions run under the harness it develops.

- **Rendered from `payload/`**: `.claude/**` but the files named below,
  `docs/commands/**` but `conduct.md`,
  `docs/harness/**`, `docs/harness-boundaries.md`, the managed files under
  `.github/` (the gate directories but `output-gate`, a .NET gate
  `.harness/config.json` excludes here, `ISSUE_TEMPLATE/`, `main-red/`,
  the recorder a target's `main is red` filing runs and the script
  `main-red-retry.yml` starts, that workflow, `gates.yml`,
  the one workflow running the closure, comment, commit and drift gates, and
  the locality gate of a target whose base carries
  `.github/locality-gate/locality_gate.py`, and, in a job of its own, the
  duplication gate, and `cache-cleanup.yml`, which deletes the Actions
  caches of a pull request closed in the repository itself by anyone but
  Dependabot, and each one on `main` that the workflow's own rule takes for
  replaced by a newer version, `setup-site.yml`, which publishes the
  setup site from `main` where the repository is public, `setup-links.yml`,
  the weekly check of the setup documents' links, and `setup-tools.yml`, the
  setup doctor's check on each hosted system),
  `.harness/render.py`,
  `.harness/settings.base.json`, `.harness/agent-rules.md` and
  `.harness/manifest.json`.
  `.harness/config.json` is the one input written by hand.
- **Its own**: `payload/**`, `harness_sync/**`, `measure/**`, `viewer/**`,
  `targets/`, the rest of `docs/`, `CLAUDE.md`, `IMPORT.md`, `README.md`,
  `.github/workflows/ci.yml`, `.github/workflows/codeql.yml`,
  `.github/workflows/main-red-rerun.yml`, `.github/workflows/rulesets.yml`,
  `.github/workflows/runner-watch.yml`, `.github/workflows/action-pins.yml`,
  `.github/workflows/suite-seconds.yml`,
  `.github/workflows/sync.yml`, `.github/workflows/main-red-guard.yml` with
  `.github/main-red-guard/causes.json`, `setup/`, `tools/`, `rulesets/`,
  `targets.json`, `.github/duplication-gate/baseline.json`, `.gitattributes`
  and `.gitignore`, `.harness/conduct.json`, `.harness/sweep-rows.tsv`,
  `mkdocs.yml`, and what `.harness/config.json` lists as `local` under
  `.claude/` and `docs/commands/`: the `/conduct` command and its argument,
  its helpers `conduct_board.py`, `conduct_run.py` and `conduct_checks.py`, the
  watchdog
  `conduct_watch.py` with `conduct-watch-install.ps1`, their suites, and
  `local_commands.py`.
- **Change a harness file under `payload/`**, never at the root. The root copy
  reaches `main` only through a sync pull request (`py -3.14 -m harness_sync
  apply --payload payload --target . --commit <main sha>`), never as a direct
  edit, and the drift gate refuses a root file that differs from the payload
  at the commit the manifest names.
- **Relaunch the session** after a sync merges: hooks, denies and commands are
  read at launch, so a running session keeps the harness it started with.

## The conductor

`/conduct` is one session, in the main checkout, that reads the open issues of
every repository `.harness/conduct.json` lists and of the private targets,
orders the work between them, and runs each one's `/dispatch` headless in that
order until nothing is left to move. It asks the owner in the terminal at the
start and in Telegram afterwards, so the session is started with the channel:

```bash
claude --channels plugin:telegram@claude-plugins-official
```

Then `/conduct`, or `/conduct --dry-run` for the survey and the plan alone.
The same two lines resume a run whose session ended.
`docs/commands/conduct.md` owns the design.

## The conduct watchdog

A dead `/conduct` session reports nothing. So
`.claude/scripts/conduct_watch.py` sends the owner one Telegram message per
stop of an open run, when neither the session nor any child it started is
alive, with the bot token the Telegram channel plugin stores. It starts
nothing and costs no tokens. The owner registers its scheduled task, every ten
minutes while they are signed in, from the main checkout:

```bash
powershell -NoProfile -ExecutionPolicy Bypass -File .claude/scripts/conduct-watch-install.ps1
```

## The run viewer

A local page, in Russian, that shows the `/conduct` and `/dispatch` runs of the
repositories `.harness/conduct.json` lists and of the private targets: each
task's state, time, tokens and pull request, and the log of the chosen one as
its session writes it, newest entry first, its subagents' logs included. An
open night shows its running tasks first and folds its finished ones; finished
runs are in an archive section, closed until it is opened. On the full card of
one task, below, the title is cut at two lines, and is whole in its tooltip and
in the open task. A group's card says how many tasks it holds instead, and gives
each a line of its own with its number, its whole title and how many wait for
it. The last line of a full card says in words what the session does now:
`/branch`,
`/commit`, `/pr`, `/ship` and `code-review` by what they are for (`/pr` is
*открывает pull request*), any other skill as *команда /<name>*, the agents it
waits for by their number (*ждёт проверяющих: 2*), and a shell command by the
description its call has. One with no description is *выполняет команду*, its
text in the tooltip. A line above it warns of an executor whose context was
compacted three times or more in the last 30 minutes, *память сжимается часто: 7
раз за 30 минут*, since it works slowly and reads the same files again;
`conduct_board.py status` names it by the same rule.

A running group whose process is not there is no failure by itself: both its
launch and its closing last minutes. `viewer/group_state.py` alone says what such
a group is at, and the cards, the graph, the number in work and the line `no
process:` of `conduct_board.py status` go by it:

| Shown | When |
|---|---|
| *запускается* | it was launched less than 2 minutes ago |
| *процесса ещё нет*, grey | the same for 2 to 5 minutes, or its last end is read and it waits to be launched again |
| *завершает: проверяет слияние* | its executor ended, or its process went less than 5 minutes ago, and the night has not read how |
| *слит, закрывается* | the same with its pull request merged on GitHub |
| *ночь не забрала результат, 15 мин*, red | nobody has read its end for 15 minutes |
| *процесс не найден*, red | no process and no word of an end, 5 minutes after the last sign of life |

A group in one of the first four is in work and counted so; one in the last two is
not, but its task stays in work while its row is *In progress*, and its card in the
graph says what is wrong.

A group a night handed back is not left as it ended. Its card says what its
issues, their rows and the run's questions say now:

| Shown | When |
|---|---|
| *передано на решение* | the owner is to decide about one of its issues |
| *решает оркестратор* | the conductor is to, and the owner about none |
| *решено, ждёт следующей ночи* | it is decided, and the next night can take an issue of it; the answer's id stands beside |
| *отложена вашим ответом* | the answer itself puts it off, one given about another issue of its group included |
| *ждёт зелёного main*, *ждёт задач*, *ждёт даты*, *на паузе*, *отслеживается* | it is decided, and each issue left is held so; of several reasons, what ends soonest. *Ждёт даты* is also a decision the owner has agreed to take on a day to come |
| *снова взята в работу* | an issue of it is in work again, and none waits for a decision |
| *закрыта без изменений в коде* | every issue of it is closed, with no merged pull request |
| *закрыта* | the same with one merged, or one whose state is not known |

The last two go with what is finished. Where only some of its issues are closed,
those are marked *закрыта* and the rest decide. An issue counts as closed by a
reading of GitHub made after the hand-back alone, and where what became of an
issue is not known the card stays as the night ended it.

A task has a full card only while somebody is at it or it needs the owner:

| Shown as | Which |
|---|---|
| a full card | one in work, one whose *процесса ещё нет*, and one that waits for the owner's answer or for the account to sign in again |
| one pale line, its sign, title and what it is at | any other; a press opens its card in the line's place, and one whose journal is open is open too |

Those in work come first, then those that wait for the owner, then the rest, and
of each the newest is above. The line of a sync a newer one replaced names that
one, *заменён PR #90*.

On a card and on the graph's, *ждут: 2 (7)* counts the open tasks that wait for
it: two directly and seven at any step, the brackets left out where the numbers
are the same. A task that several ways lead to is counted once, and one of the
group itself or a sync never. The tooltip names those that wait directly.

The page, a night's panel and a card on it are three grounds, each a step from
the next in both themes, so a card is told from its panel without its frame.
The dark theme of the skin Контраст alone has the panel as black as the page,
with an edge between them. The rows of *Ждёт вас* are such cards too. The
chosen card is the most marked, the one under the pointer has a firmer frame
alone, and a keyboard's focus on a task's card draws one frame round all of it.

A running night is told once, by its repository's card, with the id of the
conductor's step that launched it and since when; one that has written nothing
yet has a card that says so. A night of `/deps` is no such night: it has neither
numbers nor a step's id, and stands under its repository's one card as
*Обновления зависимостей*, or alone under the repository's name where no other
night is open there. It has a line for each pull request of Dependabot's it knows
of, by the night's own notes, whose words are in the tooltip: one that is merged,
handed to the harness or closed is folded, and the others say what they wait for,
*ждёт rebase от Dependabot*, *проверки идут*, *проверки не прошли, запущены
снова*, *чинит агент* with the issue of the repair, or, in amber, *нужен человек*.
A repair's executor has the card of any task. Once the night has reported, only
one that made repairs is kept in the archive, and it stays open while one still
runs. Under the cards stand a line for the nights in the
queue, one for the repositories on pause, *на паузе по вашему слову*, one,
*ночей нет*, for a red `main` in a repository the plan has no night for, one for
the waits for a date and one for the other waits, each with what
holds it in its tooltip. A wait that does nothing but hold a repository on pause
is told by that repository alone. The conductor's own steps are in one fold, *Шаги
запуска*, and the heading of an open run does not count them. The failed ones come after those that run,
and the finished last, with them a failed night or wait, once a night of the
same repository is done that was launched after the failed night was, or after
the failed wait ended, and no pending step is still after it; a step with no
such time, or a wait with no repository, stays among the failed.

With no task chosen the right half shows the journal of the open run's
conductor, and its search, its kinds and its agents act on that. With no such
run it is the last task of the newest open night, and with nothing open the
newest finished run's conductor, or that run's last task where it had none. A
newer one takes its place, but not while the reader has scrolled down in it.

A compaction is one dim line of the journal, *Память сжата: 172 → 32 тыс.
токенов, 1 мин 33 с*, with its summary and the skill loaded again after it folded
under it. Of the kinds of entry, *сообщения* is what the session said, what it was
given and the compactions. What Claude Code writes itself is no task and stands
under *всё* alone, a background task's end as one line with its name and how it
ended.

**What waits for the owner is one list**, *Ждёт вас*, at the top of the journal.
Its length stands at the right of the header, over every view, as a link that
opens it; `conduct_board.py status` prints the same list on its `owner:` line.
Beside it the header says how many agents of the limit work, a link to their
card. An item is one thing to decide, once, however many places know of it: an
open question or approval of the open conductor run, an issue with the
`question` or `agent-skip` label, one the owner did not open and has not
answered since the last thing that happened on it, a row marked
`OWNER` that says what for, a red `main` that is green again with its cause
untold, or a group a night handed back, whose issues are one item. While an open
run holds its repository, such a group is the conductor's until the owner is
asked about it. It is the owner's unasked where it owes them a command, where any
of its issues is labelled `question` or `agent-skip`, or where its row says in
words of its own what they are to decide. One that ended in any other way, a crash,
a refused launch or a stop, is the owner's unasked too, but for the causes below
that are the conductor's.

**An item is answered where it stands.** Opened, it says why it is asked and
what each ready answer sets in motion, where the conductor gave these, and has
a field for an answer of up to 500 characters, a day to put it off to and
*Отправить*, which Ctrl+Enter presses too. What is typed stays through every
refresh and a reload until it is taken. The page then says `отправлено`, and
whether a conductor is there to take it; `принято` once the conductor has
recorded it, and when that was; or why it was refused, with the text kept.
Where another answer came first it says that and when, and gives the text back.
A question put off stands under *К дате* until its day, and its issue goes on
being counted as waiting for the owner. With no conductor run open, on an issue outside its repositories
and on `agent-skip` work nobody asked about, the page takes no answer. It
approves nothing: a merge or a script is approved at Claude Code's own prompt
alone. How an answer travels, and what it does not prove, is
`docs/commands/conduct.md`, *An answer from the run viewer*.

The list is folded to one line until it is opened, and stays as it was left: how
many wait, how many of each severity, how many tasks they hold, one that several
hold counted once, and how many are new since it was last open. What an open
question of the run asks stands right under the line meanwhile, in the list's
own colour, until it is answered. With nothing in it the list is not shown, and
with only days to come it is one line of those.

Opened, it is rows as every list of tasks below, but in an order of its own and
with the repository on a row wherever it has one: under *Нужен ваш ответ* what
an answer frees, under *Сделать самому* what is labelled `agent-skip` and no
night takes whatever is said, and under *К дате* what waits for a day, each with
its count. Within one the gravest is first, and of those as grave one that holds
others; a question about no issue has no severity and goes before them. A row
ends with how long it has waited, where that is known, or with its day. It is
called by its task's title, and a question by what it asks. A click gives it
whole, with what is to be decided, the pull request, the tasks it holds, each a
link, and, where a command is owed, that command with a button that copies it. A
command is there only as a helper of the repository's own with its numbers, or
as a script that is still, by its digest, the one handed back or asked about.

The mark `OWNER` alone puts no issue there, since it says who holds a row and
not what for: that is said by the words of its *Depends on* cell, a question or
the reason of its hand-back. A row whose cell names a day to come beside the
mark, `OWNER, 2026-12-26; …`, stands under *К дате* and is not counted until
that day, and then is among the rest. What waits for the conductor is in
neither, whatever its row says: a hand-back over the runner, the network, a
check or a sync, a group stopped mid-run, a rest a night held at its part limit,
a merge or a script the owner refused, a group handed back for any other reason
that the owner was not asked about yet, as above, and a mark that says nothing,
which `status` names as `unsaid`. It stands as *Ответ нужен оркестратору*, and a
hand-back that has had no answer for 30 minutes is shown there as late, and in
the run's own part of the journal. One whose checks the conductor has had run
again is shown as that instead, with the number of the try, while they run: that
is its answer. The 30 minutes then count from the rerun's end, or from the rerun
itself where GitHub does not say. A sync handed back has the state on the graph
alone, being no issue.

An open run leads with four numbers of issues, in the order of what can be acted
on: ready, in work, standing and done, the first the heaviest and the last faint. *Ready* is what a
night could start this minute with a seat free: its row is placed, nothing it
depends on is open, no text a night has read leaves its paths unknown, no
running group holds them, and its repository's `main` is not red. A row of unknown
paths stands even where nothing runs: a night starts one, but alone, and holds
everything else for it. *In work* is every row in
progress, another session's included, but for a merged group's, which is done
before its rows are closed, and one the graph calls an error, which stands by
what it waits for: the owner, the conductor, the next night once answered, or as
stopped. *Standing* is all the rest that is open. *Done* is
the issues of the merged groups, less those a night's `result.json` names as
still open or the list holds again, with those whose executor ended since the
local midnight beside it. The tracked issues and the syncs are in none of the
four and stand in one small line under the name.

Where an open run holds several repositories and its nights will not take every
ready task, the first number is of those that start *скоро*, by a night that
runs, with the number of all the ready ones under it, *21 доступно*. It opens
three parts: *скоро начнутся*, which holds the tasks that wait for a running
group's files too, counted apart; *в плане*, of the repositories whose night is
still to come, each row with what that night comes after; and *без плана*, of
those in no night. A switch over them leaves the first part alone, *в работе
ближайшее*, or shows the three, *все доступные*, and the browser keeps the
choice. A repository on pause is among the planned, its rows dim whatever their
severity and under one reason, *на паузе по решению от 27.12*, or *на паузе до*
its day where the plan names no day of a decision. The conductor's `status` counts
by the same rule (`docs/commands/conduct.md`).

Each number is a button that opens the issues it counts, and *standing* opens a bar
of shares and a button for each reason, the most first: another task or anything
else but a date, a date, the owner, an answer the conductor owes, an answer the
next night takes, files a running group holds or no text names, a red `main`, a
night to place the row, paused, and stopped. The owner's are the issues of the
list above, but for one asked about while it is in work or tracked. Each opens
its issues under the whole row. One paused until a day to come is among those
that wait for a date, as `status` counts it. A
paused one says in short until which day it is put off, what outside the
repository it waits for, or that the owner put it off with no term, and has its
*Resume when* cell whole in its opened row. The signs and colours are those of the graph
below, and what waits on the owner or has stopped is alone coloured whole.

Every such list has one form: a row for each issue, with its severity as a badge
of a word and a colour that no state has, a sign for its kind, its number, its
title on one line, what it is at or waits for and since when, where that is
known, and its pull requests. Where the rows are 480 pixels wide or less, the
signs and the number are one line, the title up to three under them, and those
details a line below. The number and the pull requests alone
are links, as *A task's links* below has them. The title is whole in a tooltip, under
the pointer or the keyboard's focus, and a click opens the row. The gravest are
first, and within one severity the order is the task list's, or the number's for
what the list no longer holds. The head counts each
severity, and a press on one leaves it alone. The repository's name is on a row
only in a list over several, a reason all rows share stands once in the head.
Where reasons differ the rows stand under them, the reason of the gravest row first,
and by severity within each; rows with none come before. Ten rows are shown, and the rest by a button. An
issue with no severity label has a dash, and one whose labels were not read says
so. The labels are GitHub's as last read, and where that reading lacks the issue, the
task list's or those of the row a night took.
The card of a task a night holds and a row of *Ждёт вас* carry the same badge,
the highest of several issues, each one's own in its tooltip.

**A task's links** are its issue and every pull request made for it, in these
lists, under the card of a task a night holds, over its journal, in *Ждёт вас* and on
the graph's card. A pull request is a link of its number alone, and after it a sign
and a word in its state's colour: *проверки идут*, *проверки не прошли*, *ждёт
слияния*, *слит* or *закрыт без слияния*. Failed checks an executor is mending are
*проверки не прошли, исправляет* and dim, since red is for what nobody works on.
An open one with no checks, or with passed ones and an executor still at work on it,
is its number alone, but for a last check, below. Tasks of one group with the same pull request share it, as `#81 ·
#82 → PR #85`, and a task with another has a part of its own. The newest is shown and
`ещё 2` opens the older ones, in the order they were opened; only where a task has
several is the one an executor works on now marked *текущий*, and a task with none
shows nothing. Which are a task's is told by the groups' records of every run and by
GitHub, for those that close its issue, so one of two issues stands under both; a
harness sync has its own alone. The first reading takes every pull request of a
repository, a later one those changed since. Where GitHub does not answer, what was
last read stays; the line of the page's sources says how old that reading is.

**The last check before the merge** is the merge-time guard: the checks once more
over the pull request with the fresh `main`, in a run of its own that the pull
request's page does not show. While it goes, the card says *последняя проверка перед
слиянием, идёт 3 мин, обычно до 9 мин* with a link to the run, and a row of a list
*последняя проверка* alone. Its tooltip says what a guard is, and a tap brings that
out over the opened journal. The usual length is what nine of ten of the
repository's newest ten passed guards kept within, those under two minutes, which
had nothing to repeat, apart from the rest; a kind with fewer than three is left
out. One that failed is *последняя проверка не прошла*, and with an executor still
at work it is dim and says that the executor waits to start it again. One that
passed is not shown. A guard is known by the pull request's number and head and read
with the pull requests, by one request more and only while one of them has all its
checks green, so a short one may come and go unseen; one read over 15 minutes ago is
not shown.

![The links of made-up tasks on their cards and over a journal](docs/images/viewer-pulls-list-light.png)

The whole run and a repository's card show the same numbers, from one function
on the server, which `conduct_board.py status` prints its `tasks:` line from
too; the narrow places keep the signs and drop the words. A repository's are
counted over the open conductor run: every night begun while it was open, the
owner's included, but not one a run of `/deps` opens, and an older one a step of
it went on with and has not been launched again since, an issue of two nights
once. With no such run they are counted over the repository's own open nights.
The conductor's are the sum over every repository it holds or such a night ran
in, one with no open night included. For these `status` asks GitHub only whether
a rerun of a hand-back's checks has ended, so it does not see that a row waits on
the pull request of an open sync, nor an approval only a label tells, nor that a
handed-back issue was closed since.

Where the task list cannot be read, only what runs and what is done has a
number, and a line under the numbers says so: *Без задач blueprint-backend:
список не читается*. A failed reading from GitHub is silent at first, and the
numbers stand as last read. Once the last good one is over 15 minutes old, a
plain line under them says *GitHub не отвечает с 16:52, числа на это время*, with
the oldest such time and, where not all of them are concerned, the repositories.
Where the viewer itself has stopped asking, near the end of GitHub's hourly
limit, the line says *GitHub не спрашивают из-за лимита* instead. A repository
never read has no such line. Pressed, either line opens the list of what the page
is read from, where the reason is. The run and every repository's card have
one head: the name, with the step and the time the night began, its date too where
that is another day's, and the four numbers in one size on one line, in columns as
wide in every head, so that they stand under one another. Each has one line under
it, its sign, word and arrow. In a list of 820 pixels, which a window of about
1920 gives before the split is moved, the head is two lines; in a narrower one the
numbers stand under the name, and at the narrowest the day's in a line under them.
No number wraps, nor does its line; a long name does only where the list is
narrow. A finished run has one line:
how many issues it left standing, how many it finished, and how it ended, by
the states of what it did not finish. What a conductor run left is what the
survey it ended on calls open, and what a night left is what its `result.json`
and its unmerged groups name.

What the day did stands beside what was finished, in the same button: *553
выполнено, сегодня 42 (+8 сторонних), заведено 14*. The first number of the day is
the nights' own, and the one in brackets is of the issues closed on GitHub since
the local midnight that those nights did not finish: closed by hand, as a duplicate
or by another session. It is counted by the issues' own numbers and not as a
difference of two totals, so a task finished today whose issue is open, or was
closed on another day, changes nothing in it. With none the brackets are left out.
*Заведено* is the issues filed on GitHub since that midnight, whoever filed them,
those closed again included, so that a card says whether its repository's work
grows or shrinks; the run's is the sum of its repositories'. Where a repository's
issues have not been read today its card says *н/д*, and the run's number counts
the other repositories alone. Either is followed by *ещё читается*, unless a line
under the numbers already speaks for the repository, by name or for all of them,
and the tooltip names it. The tooltip also says how many were filed since the open
conductor run began, how many of today's are paused, and by how many the day made
the work more or less. The button opens what was finished, and under it what was
filed today. An agent takes a whole group, so where the agents are not as many as
the tasks in work both are told, *4 · 3 агента*; one on a harness sync counts too.
The tooltip of each number says what it counts, and that of what is in work which
groups hold several tasks.

![The head of a made-up run and of its repositories](docs/images/journal-counts-light.png)

A task's log closes when the task leaves the list or is folded away. A harness
sync handed back over an issue is shown as waiting for that issue's fix, unless
the task list keeps the issue from every session: it waits on the owner, or is
paused or tracked, and then the sync waits for the conductor. A sync stopped by
its closed pull request has been replaced, and so, once a later sync of the
night has begun, has one shown waiting for a fix, refused before its launch or
stopped short of a merge, since opening the later one closed its pull request
as stale. The same holds with no later sync in the night where GitHub, as last
read, has its pull request closed and a newer sync is known. It waits on nobody
and is folded with the finished, though the
night's report still lists the one refused before its launch as needing a
human. One whose claimed merge could not be confirmed, which may have landed,
and one handed back naming no issue, which the conductor settles, stay. A
running task and an open run's conductor say how long their session, its
subagents included, has written nothing. An executor quiet for 15 minutes is
marked as one that may hang, as dispatch's hang watch counts silence; a long
build is as silent, and only that watch, which sees the commands, judges a hang.
One that waits for CI or a merge says its age and is never marked. The
conductor waits on its steps and on the owner in silence, so its time is never
marked. A task that gave its seat up until another group lets its files go says
whom it waits for and over how many files, and runs nothing to mark. One that
waits on the runner says so with its pull request, and the issue that is the
cause where one is named. The list's
edge is dragged to set its width.

**One sign in the header says how the data stands**, over every view: *данные
свежие*, or *прочитано не всё* with a number. Pressed, it lists what the page is
read from, with the age of each and what is wrong with it: every repository's
task list, its reading from GitHub and its place in the conductor's survey, the
limits, the minutes, the runners, the executors, the machine, and the page's own
server where it is silent. While a run is open, the unread list of a repository
it does not hold is left out. A reading is old after 15 minutes, the survey,
which the conductor makes as its nights go on, after an hour, but never in a
repository on pause, and the minutes and the runners after two hours. What is not read
is amber there and turns nothing red. A failed reading from GitHub turns amber
there only once the last good one is old, or at once where none ever worked. A
task list, a reading from GitHub and a resource have a mark at their own place
too.

While a run is open, a repository whose `main` is red is named first of all, at
the top of the page over either view, with its issue and the number of tasks
held for it, since only its repair starts there. That is where a night is open or
still to come in the plan, or, in a repository the run does not hold, where one
is open, one of `/deps` aside: a red `main` on pause or in no night holds
nothing that would start, and is told under the cards and beside its ready
tasks, and in no night by its island's outline too. One of them may share files
with a running group too: a night under a red `main` records the red alone. The
line goes, and the tasks are free of it, once the issue is closed: the
conductor's survey says when, and without one the task list, at the night's next
reconcile.

Between the header and either view stands one panel, *Ресурсы*: a card for each
resource, in the order of what limits the work, the agents, the laptop, the
Claude week and the checks on GitHub. A card is its name, one figure in words, a
bar and one line under it, and its name opens the rest. Every bar is how much of
a limit is used up, so a fuller one is always nearer to it, and has the colour
of the line under it. All over the page amber, red and their signs `⚠` and `✗`
are for what is wrong or asks somebody to act, and work that goes as it is meant
to has none, a machine with every place taken included:
`viewer/test_page_warnings.py` lists each place that sets one. A reading over 15 minutes old fades its figure and says
its age beside the name. Folded, the panel is one line of each card's name and
figure, with its age; the laptop's temperatures and loads stand there without
its name.

![The header and the panel of a made-up run](docs/images/resources-light.png)

*Агенты* says how many of the limit work and, where one stands idle, what it
waits for: a line for each reason a night holds idle executors, and one for
those free in the pool. Where the readings cover the last day, a line says for
how long at least one stood idle in it and what that was for the longest. The
name opens the range the limit moves in, the mode, the day's moves of the limit
with their time and reason, and how the owner changes it.

*Ноутбук*'s figure is the temperature of the processor, *ЦП*, and of the first
NVIDIA card, *ГП*, each beside its load: `ЦП 70° · 82 % · ГП 51° · 34 %`. A
temperature has one bound past which it is hot, 88 °C for the processor and
78 °C for the graphics card, by whole degrees: from it the number is amber,
never red, with its sign and the word *горячо*. The processor's number is the
hottest zone Windows reports, or on Linux the hottest of the processor's zones,
of all where none is named as one; it is not its hottest core, and the card
says so. A temperature, or the card's load, memory, power or clock, that cannot be
read is told in the opened card as *не прочитано* with why, and its row is left
out; with no temperature and no load read, the figure is
*нет данных*. `viewer/temperatures.py` reads the two temperatures and the
card's load in the server's own process, each 5 s with a page open and each
30 s otherwise, and starts no other.

The line under the bar says, in grey, whether there is room for one more
executor, or that the last reading alone is over a limit, which holds back a new
night. The load warns by the last five minutes and not by one reading: amber
where in most of their readings too many threads wait for the processor or a
program takes too long to start, or where there has been no reading for 15
minutes, and red where every start for a minute has taken over 2 s. The line
then opens with the value past its limit, *тормозит* included, and says that no
executors are added, or that the last reading is within the limits again, which
adds them; the folded line has that value after the temperatures. With no
reading for 15 minutes, the line says for how long there has been none. The limit of the
waiting threads is higher in a reading that shows no other sign of overload.

The bar is the processor's load, or the value past its limit, while the load's
reading is fresh. Without one the bar is a temperature against its bound, hot or
not; in an open run it is empty once the readings have stopped or failed for 15
minutes. Where the load warns and a temperature is hot as well, the bar, the colour and the line stay
the load's, and the heat's words are in the opened card. Where only the heat is
past its bound, they are the heat's: the bar is that temperature against its
bound, of the part nearer to or further past its own where both are hot, and the
line reads like `ЦП горячо: 91 °C, предел 88 °C`. The tooltip of the figure, in
the folded line too, says what is said of the load while its reading is fresh,
what was not read and what the processor's number is.

Opened, the card has a row with a bar for each temperature, against its bound,
for each load, and for the graphics card's memory, power and clock, against the
most of each. Under the rows a chart draws both temperatures over the last ten
minutes, from 40 to 100 °C, broken where a reading is missing, with the least
and the most of each in words, or, under a pointer or a finger, the time and
the readings there. Then each value of the load has its bounds. Made-up
readings: [both well](docs/images/viewer-temperatures-light.png) and
[both hot](docs/images/viewer-temperatures-dark.png).

A running task's card has a bar of its share of the whole processor over the
last minute, with the percentage and its memory, dim while it is under a tenth
and the task is not heavy, and the word *тяжёлая* once it is. The share is of
its own processes, the containers it started and its pull request's checks on
this laptop's runners, and its tooltip gives each part in percent and threads,
then the largest programs. A card read without the last two shows threads and
says *только агент*. *Ноутбук* ends its line with the heaviest of the heavy
tasks, and the opened card first says what no task holds, with a line for each
thing it is, so that the tasks and the rest add up to the laptop's load.
`docs/commands/dispatch.md`, *What a task takes of the machine*, owns these
figures.

*Неделя Claude* says how much of the week's limit is used, whether what is left
lasts until the window resets or when it runs out, at the last day's pace, or at
the week's mean where the readings of that day span less than six hours, and
when it resets. A night that meets a limit waits for its reset and goes on by
itself, so the colour is by the hours lost before that reset and not by the
percent used: grey with none, grey with a pause sign `‖` up to six hours, and
amber with a longer pause. Below 70 % used the card has neither sign nor amber
whatever the pace, and says when the window resets, with the forecast only once
the readings since the reset span a day. Red is for an open run that does not go
on by itself: the account refused, a reset whose time is unknown, or one that
passed over 15 minutes ago with its night still waiting. A mark on the bar is
where an even use over the window would stand by now. The five hours' window goes
by the same rule, and GitHub's hour by the same colours at any percent. The five
hours' window is a line under its name, and takes the card, name and all, while
its state is the worse of the two; each says its own age. The page asks
no service for it: the owner's status line writes the readings to the file that `usage_file` in
`.harness/conduct.json` names, by default `~/.claude/usage-latest.json`. An idle
session writes an old reading there again under the present time, and use only
grows within a window, so the card goes by the lowest percent left seen of its
window, not the last one written, and its age counts from when that percent was
last seen. A limit reset early is a percent that rises by five points or more in
one session, or stands as far above the lowest in a session whose reading has
changed since that was seen: the card goes by the new percent, takes a lower one
only from a session whose own reading has changed since, and counts the pace from
the reset, giving no forecast for the first hour. A window whose reset has passed since then is shown as having no
data, as is a reading that is missing or damaged.

*Проверки GitHub* is the longest wait for a private target's runner against the
bound past which it is long, amber with that runner's line once it is over. A
line for each runner says how many jobs it runs, how many wait and for how long,
its tooltip how busy it was in the last hour, and one line tells the included
Actions minutes: how many are used and when the next ones come. Minutes that are
spent while the runners do the work are the plan, so they are never marked. With
no runner read, the bar is the minutes used. A repository the plan has on pause
has its line only while something runs there, dim and ending in *на паузе*, and
neither the figure nor the bar counts it.

The cards of the agents and of the checks are there only while a conductor run
is open. The laptop's stands with none open too, with no load of the processor:
its bar is then a temperature against its bound, and its line, while neither is
hot, the least and the most of each over the ten minutes. The executors and the
processor's load are counted by the function `conduct_board.py status` prints
from, asked again every 15 seconds; what it cannot count is said in that card
alone. The graphics card's load comes with its temperature, above.

Both views open as the reader left them, after a reload and after a switch
between them: the filters, the searches, the chosen task and run, the camera,
the lists opened and the scroll of the list and of the log. The browser keeps
this in one record under the key `viewer`, written once a change has settled and
read only as a page opens, so another tab moves nothing in this one but the
theme, the skin and the density; a record of another version is dropped, and storage that is off or full
loses the memory alone. The view, the task and the run stand in the address as well, so *back*
returns to them and a link opens them, whatever the record says; a filter that
would hide a linked task lets it through. A task, run or agent that is gone by
then is let go of alone, and the header says so. A log that is followed opens at
its newest entry, and so does one whose session has begun anew. What an entry of
the log had unfolded is not kept.

The button at the right end of the header opens the theme's menu: *как в
системе*, *светлая* or *тёмная*; one of four skins, *Графит*, *Полночь*,
*Бумага* or *Контраст*, each shown by a swatch and each with both themes; and
the density, *просторно* or *плотно*. The three choices are fields of the same
record, put on before the page is first painted, and every open tab takes them
at once.
Every colour, radius and duration is a token in the `:root` of the page's style
sheet, as are the main steps of type and of space, and the graph draws from the
same tokens. A skin is one block of those tokens and nothing else, and the
density changes the step of space alone. A test fails on a rule with a colour,
a radius or a duration of its own, and another computes from the tokens that
text has a contrast of 4.5:1 and an edge or a sign 3:1 in every skin and both
themes; in *Контраст* text has 7:1. The sign of a state is a line icon drawn in
the page itself. In the lists, the chips and the card its word is beside it; in
the graph a mark, and a heading seen from afar, has the sign alone. The header
stays at the top as the page scrolls, on a phone its first row alone, with the
views and the menu; grey blocks stand where the runs, the log and the graph
will be until those are read, and what opens or changes moves for 150 to 200
ms, but not where the system asks for reduced motion.

![The journal, the graph and an open task of a made-up run in the skin Графит, wide and at 700 px](docs/images/viewer-skin-graphite-light.png)

*Граф* in the header's switch opens the second view: every open task of the same
repositories as a 3D graph, one island per repository, whose outline holds all
its tasks. A task stands on a terrace under what its *Depends on* cell names,
and one that waits on itself through others is marked as an error of the list.
The first view fits every island into the window, with no island, mark or label
over another. A drag moves the scene, the wheel zooms to the pointer, a drag
with the right button or Shift turns it. When the tasks or the window change, a
view that was moved keeps its turn, and its distance while the graph fits, and
gets the graph back where it has gone out of the window; one brought near stays
over its island.

The camera's buttons are icons in the lower right corner of the scene, each with
its name in a tooltip, and a fitted graph leaves their column clear; in a low
scene they go on in more columns, which may stand over the graph. *Весь граф*,
or a double click on empty ground, brings all of it into the window without
losing the turn. *Исходный вид* lays the tasks out anew and returns to the first
view. *Плоский вид* shows the same layout straight on, and is *Объёмный вид*
while it does. *Ближе* and *Дальше* zoom, and `?` opens a note on how to move
the graph and what its lines mean.

![The first view of a made-up graph of 100 tasks in seven repositories](docs/images/task-graph-after.png)

The colour of a mark is its state and nothing else. A state's sign, colour, name
and meaning are in one table, `TASKS` in `viewer/page/words.js`, which the marks,
the filters, the islands, the card and the journal all read. An island says
beside its name how many open tasks it has, and only where its marks are too
small to hold their signs, how many are ready, in work, standing and tracked in
place of that. What waits is hollow and grey, but amber and filled where
somebody has to end the wait, and has seven signs: for an answer the
conductor owes, for one the next night takes, for a date, for files, for a green
`main`, for a night to place it, and for a task or anything else. In the first
view the tasks in work, failed, ready or waiting on the owner are named, as far
as a small window has room; the rest are by the pointer, by a click, and once
the view is near. Paused and tracked ones are hollow too, and small. The ties between
two repositories are one faint line led between the islands, until the pointer
or a click is on a task at an end of one. A dotted line leads from each task of
a group to a task that group holds, over files both need, a conflict the list
names, or files of the group that are not known: it is no dependency, so it is
in no chain and moves no terrace, and it goes once the group ends. A click on a
task lights everything that depends on it, paler and numbered by the steps
between them, and its card says what it waits on, with the reason its *Depends
on* cell gives as it is written, what it holds, which group's tasks hold it, how
its last night ended where the state does not say it, and where its issue and,
while it runs, its log are.

The filters are two rows of chips, each with its count: the states, the syncs
and the new tasks in one, the repositories in the other. A pressed chip lets its
tasks through, but for *Только новые*, which pressed leaves the new alone. A
click with Ctrl, Alt, Shift or Cmd on a state or a repository leaves it alone of
all the states or repositories, and the same click again brings the others back.
What a chip means is a tooltip, under the pointer or the keyboard's focus. A
finger's tap brings one out only on what does nothing else when tapped, and it
goes at the first scroll, at another view or after five seconds. The
card's *Только её цепочка* leaves one task's chain. The page says how many tasks
the filters hide, and beside that *Сбросить*, there only while the filters are
not as the page first opens with them, returns to those. A filter lays what it
leaves out anew, and lets go of a chosen task it hides. At a refresh a task
keeps its place while it still stands under what it waits on and has room for
its label. A repository with nothing to draw is named in a line under the scene.
A state is judged from the task list by the rule a night launches by, the rest
of its group included:

| State | From |
|---|---|
| in work | an *In progress* row, or a group a live night runs, one that starts or closes included |
| error | the newest night that held it ended in a failure or a hand-back that is the owner's to settle, and its row is marked `OWNER` with no answer, below, or is still *In progress* and not begun again, or it has no row; or a red `main` issue |
| ready | nothing holds it or its group, its row is placed, no text a night has read leaves its paths unknown and `main` is not red; the card says so where it waits only for a free executor |
| waits | the conductor's answer, a day agreed with the owner or the decision another issue of its group waits for, all as the list *Ждёт вас* judges them; an answer the next night is to take, below; an open issue, a date, or anything else *Depends on* or its group holds it by, or what the open night's last `wake` held its group back for: the card names the group that holds it and the least number of files they share, as its launch and a yield recorded them, until that group ends; the runner, as the group's last launch of any night recorded it, until a `wake` judges that wait over or a launch spends it; a red `main` whose fix it is not; paths its issue's text does not name, by the texts the newest night read; or a night to give it a wave and a group |
| waits on the owner | `OWNER` with no such answer and with what is to be decided said, the `question` or `agent-skip` label, or an issue the owner did not open whose row waits on no open issue and no day, until it is answered, below |
| paused, tracked | its section of the list; tracked tasks are hidden until asked for |

A row keeps its `OWNER` until a night takes it off, so one the owner has
answered is not shown as theirs: its question in the open conductor run is
answered, with none open beside it and no night begun on the issue since, or its
issue carries `agent-merge-ok`; an approved pull request settles its whole
group. Its card says `ответ получен` with the question's id, or `слияние
одобрено` where only the label tells, and that the next night takes it, or what
else still holds it, or, for an answer given with `--holds`, that answer. A row
the running night can free loses its `OWNER` at that night's next `wake`. No
answer frees an issue labelled `question` or `agent-skip`.

An issue the owner did not open, a workflow's or another person's, is taken by
no night, but for a workflow's under a title `gh-issue-owned.sh` admits, which
reads as the owner's. So an answer to it frees nothing and is never spent by
one. Kept by any conductor run, not the open one alone, it takes the issue off the owner's list,
whatever its labels, and the card says `ответ получен` and that no night takes
it, until something new happens there (`docs/commands/conduct.md`, *The survey*).
A row of such an issue that waits on an open issue or a day says that instead.

A task that does wait
on the owner says what for: the reason its cell gives, else the open question,
else why the newest night left it to them.

The newest open harness sync of a repository, the harness's own included, stands
on its island too, square where the tasks are round, with a chip of its own among
the filters. It is no task, so the island's count of tasks leaves it out
and it has a number of its own there, `■`. It has no row, so its state comes
from the newest night that took it: in work; ready, where it waits for an
executor; waiting, with a line from
each open issue its hand-back names, for a newer sync, where only that brings
the fix, or for the conductor; waiting on the owner, once a question asks about
it; or an error, where it was refused before its launch. A line leads from it to each task
whose *Depends on* names its number or says it waits for the sync, as `after the
harness sync` does. Its card says which harness commit it brings and how many
commits of `payload/` the repository is behind, as of the last fetch of the two
checkouts, and leads to the pull request and to the log, after its night as
well. An older sync is not drawn, and one that landed goes at the next reading.
Dependabot's open pull requests are a number over the island, `⇡`, and a click
lists them, each with the task a night repairs or holds it under and whether an
executor is on it.

A task no night has held in a group wears a dot until it is in work; a paused
or tracked one never does. An open issue that is in no list comes from the
survey the open conductor run keeps, whose age the header's sign gives; with no
such survey these are not shown, as the sign says too. Between two surveys an
issue closed on GitHub, or a label changed there other than `agent-merge-ok`,
moves no task but one a night handed back, below, since the page asks GitHub only
for the pull requests, the labels of the open issues, for that one, the severity,
the kind and whose a hand-back is, and, for the day's two numbers alone, the
issues changed since the local midnight: every two minutes for each repository,
by `gh` and in the background, while the page is open. Where that fails, what the
last reading gave stays, and a mark on the island says so once that reading is
over 15 minutes old, or at once where there has been none. A list that cannot
be read is marked under the scene, or on its island where the page has drawn it
before. In a repository outside the open run the marks are dim, and with no
list its island's name is too. An island is outlined in red for a red `main`,
but not in a repository on pause, or a harness sync that failed, and for nothing
else.

An issue a night handed back that is closed since leaves the graph, the numbers
and the owner's list at the next reading of GitHub, though its row stays in the
task list until a night reads that. What the open night held for a red `main`
is free with it, where that issue was the one that said so.

From the main checkout:

```bash
py -3.14 viewer/run_viewer.py
```

Then open the link it prints. **The link holds a key, and nothing is answered
without it**: a browser is given a cookie for it, so it needs the link once and
from then on `http://127.0.0.1:5310` alone, after a restart too. `--link` prints
the link again and starts nothing, with `--port` where the server has another.
The key is made at the first start and kept in `artifacts/viewer/key`; with that
file deleted and the server started again, every browser needs the new link. A
browser gives a cookie to every port of `127.0.0.1`, so open a server you do not
trust under `localhost` or in another profile.

It reads the run directories, the task lists, the conductor's own state, the
sessions' transcripts, the pull requests, that label, the issues changed
today and the usage reading, and keeps its own files under `artifacts/viewer/`,
which it makes the owner's account alone able to read: the key,
`usage-history.json` and `search.db`, the index of the search over every
journal, below. The second keeps the week's reading at most once an hour, for
two weeks, for the pace above, and beside those the newest reading of each
window, the five hours' included, with what each session wrote last, rewritten
when it changes. `conduct_board.py status` prints the same limits and writes
that newest reading too; the hourly ones are the viewer's alone. The one thing
it writes elsewhere is an answer of the owner's, a file in the open conductor
run's `inbox/`; a stop goes through Telegram or the terminal. A log can hold a
secret a command printed, so the server listens on this machine alone, asks
every request for the key, refuses one made under another host name than its own
and the phone's, below, and, under `/api/`, one a browser says another site made,
before any work, and sends no header that lets another site read it. It takes an
answer only from its own page: by the key, its `Origin`, a JSON type and a token
made at its start, so a page left open over a restart is to be reloaded first.

### On a phone

The page can be read on a phone, and installed there as an app, through
`tailscale serve`, which passes on what a device of your own tailnet asks. The
server goes on listening on this machine alone. By the phone's name it is **read
only**: an answer is refused, and the page says to answer in Telegram or from the
laptop.

1. Write the laptop's name in the tailnet, which `tailscale status` shows, into
   `artifacts/viewer/host` in the main checkout. That is one exact name in lower
   case, such as `laptop.example.ts.net`, with `:<port>` after it only where the
   port is not 443. A pattern stops the start with a sentence. The file is
   ignored by git, and the real name belongs in no file of this repository.
2. Start the viewer. It prints the phone's link under its own, and so does
   `--link`.
3. Let the tailnet in, which lasts over a restart until it is taken away:

   ```bash
   tailscale serve --bg 5310
   ```

   This takes port 443. Where another program holds it, the link gives that
   program's answer, on Windows often a bare `404`, and nothing says why. In
   PowerShell, `Get-NetTCPConnection -LocalPort 443 -State Listen` shows who
   listens there; `OwningProcess` 4 is Windows' own HTTP server, which serves
   other programs. Then choose another port, 8444 here: write it after the name
   in `artifacts/viewer/host`, as in `laptop.example.ts.net:8444`, start the
   viewer again, and run this instead:

   ```bash
   tailscale serve --bg --https=8444 5310
   ```

   Never `tailscale funnel`, which opens the page to the whole internet, and
   never `--tcp`, which hides from the server that a request was passed on.
4. Open the phone's link there once: it holds the key, and the browser keeps a
   cookie for it, for HTTPS alone.
5. Install it. Android: Chrome's menu, *Add to home screen*, then *Install*.
   iOS: Safari's *Share*, *Add to Home Screen*.

To take the access away, run `tailscale serve --bg 5310 off`, with
`--https=8444` before `5310` where that port was chosen, or `tailscale serve
reset` for everything the laptop serves, delete `artifacts/viewer/host` and start
the viewer again. To shut out a lost phone, delete `artifacts/viewer/key` as well:
every browser then needs the new link.

On a window under 600 px wide, or under 560 px high and at most 950 px wide, as a
phone on its side is, only the page scrolls, and in the graph the graph. The list,
the journal and the search are a screen each: a tap on a task opens its journal from
the newest line, and the phone's own Back, or *Назад* at the top, returns to the
same place in the list. The signs of the header stand at the top of each, and
the resources over the list alone. The journal's selects, its search and *следить за
новым* are one line that says what is chosen, and a tap on it unfolds them. Where a
night's row is narrow, its title has a line of its own.

A foldable that is opened has the list and the journal side by side. Where its
column is narrow, a title has a line of its own there too, and a run's four numbers
stand two by two. Up to 950 px the graph's filters are one line, *Фильтры*, which a
tap unfolds, and the resources leave the graph its room.

At the foot of the list stands the page's version. A tap on it adds the size of the
window, of the screen and its density, which is what the page is to be fitted to on
a phone it does not suit.

An open page takes a new version of itself: `/api/runs` names the version the
server's files are of, and a page of another loads anew at a quiet moment. That is
when nothing has been touched for five seconds, a minute where a field has the
focus, and no menu is open, no text is selected or typed, no entry the reader unfolded
is in sight and no answer waits to be sent. An entry is out of sight where its journal
is not on the screen or the journal's filters hide it, and one unfolded there is folded
again. The task, the screen and the place in it are otherwise the same afterwards. A
tab takes each version once, and one that can keep nothing takes none. A page opened
before this was in it has to be loaded anew by hand, once.

An open app that loses the laptop says there is no connection and since when what
it shows stands, and reads again by itself. It keeps nothing for later, so one
opened while the laptop sleeps shows the browser's own page instead. A page out of
sight asks nothing.

Not tried on a real phone. If the app installed on iOS asks for the key, open the
link inside it: whether it shares Safari's cookie is not confirmed.

### What a search finds

The journal's search, the graph's and the one over every journal go by the same
rules, which these are.

1. **Words.** What is typed is split at spaces, and each word is looked for by
   itself, anywhere in the text and in any order; all of them have to be there.
   A text in double quotes is one exact piece, and so is one whose closing quote
   is not typed yet. Case makes no difference, nor does `ё` for `е`.
2. **Layout.** A word in letters of one alphabet is also looked for as the same
   keys give it in the other layout, English QWERTY or Russian ЙЦУКЕН, with the
   punctuation keys that are letters in Russian: `ьфшт` finds `main`. A quoted
   piece is not. Where only the other reading of a word found something, the
   page says so: `искали также: main`.
3. **The exact first.** Typos are forgiven only where the exact search, in both
   layouts, found nothing in all it was over. The page then says `точных
   совпадений нет, показаны похожие`. That is judged for all the
   words together: once no text holds each of them exactly, any of them may be
   similar, and one a text does hold to the letter has no edit there.
4. **Never similar**: a word of up to 4 letters, one with a digit, `#`, `/`,
   `\`, `_` or `.` in it, and a quoted piece. One whose other reading alone has such a
   sign is held to the letter in that reading and not in its own.
   Nor is anything similar to a word of the text that has a digit in it. So
   `#199` never finds `#198`, nor a hash another hash.
5. **How much is forgiven**: one edit in a word of 5 to 8 letters, two in a
   longer one. An edit is a letter too many, one too few, another one, or two
   neighbours swapped. The word is compared with the beginning of each word of
   the text, so it is found while it is still being typed; words there are runs
   of letters, and each part of a hyphened one begins a word too.
6. **The marks.** What was found is marked in the text shown: the piece itself,
   or the whole of a similar word.

A long journal opens at its last 200 entries, and older ones come as the reader
nears the end of what is held or presses the line there. While the page holds a
part, the server counts the entries and finds the ones asked for in the whole
file (`Shelf` of `viewer/read_journal.py`), and not by the index below, which is
behind it.

The journal looks in the entries of the chosen kind, as they were written and as
they are shown, and keeps their order by time; an entry that comes later is
judged by the same rules, and one that is exact puts the similar ones away. The
graph looks in the number and the title of every task and in the numbers of its
pull requests, as `PR 12` or `12`, one a filter hides included,
and lists under its field the 50 best: the fewest edits first, then
those that hold the most of the words whole. The arrows move in that list, Enter
or a click takes a task and Escape shuts it. A search starts 150 ms after the
last key, gives way to the page every 10 ms of work and is ended by a newer key;
over 5000 entries it answers within 100 ms.

### A search over every journal

The field in the header, or its key `/`, opens the third view: a search over the
journals of every task and run, with filters by repository, run, kind of entry
and time,
the last 7 days at first. It goes by the rules above, over the entries as they
were written and not as Markdown shows them. What was found stands by its task,
the newest first, five entries of one task and 200 in all at most, each with its
time and the text about the words. A click opens that journal at that entry,
marked, with the journal's own search and kind put back to all.

The server finds them by an index, `artifacts/viewer/search.db`, in SQLite's
FTS5 with its trigram tokenizer (`viewer/search_index.py`). FTS5 only narrows
the entries, and each is then judged by the rules on its own text, which the
index keeps packed. A similar word is looked for among the words the index has
met and not by its trigrams, since a swap in a word of five letters leaves it
none of them. A search is given two seconds, and one that needs more says that
it was cut short.

- **What it holds** is what the page can open, by the function that opens a
  journal: the sessions of the runs' groups, the conductor's and their
  subagents', and no other session of the machine.
- **It is filled** by a process the viewer starts, at the lowest priority, which
  ends with it. Every 30 seconds it reads what was added to each file, the
  newest file first, and never what it has read before. With something to read
  it reads the machine once a minute, and waits while that is overloaded by the
  limits of `heavy_work.py`.
- **What leaves it**: a deleted journal is not found from that moment, and its
  words go with the days they were written on; a journal not written for 30 days
  and a day older than that go at the next pass. It is held under 1 GB by
  letting its oldest day go, and the page then says from when on it holds the
  entries. A file that does not read as an index is made again.
- **How fresh it is** the page says: until when, or how much is left to read.

## Counting runs and waits

```bash
py -3.14 -m measure.runs --project 'C--dev-ashamray-blueprint-harness--claude-worktrees-*' --since 2026-12-25
py -3.14 -m measure.runs --project <directory or glob> --since <day> --last 10   # the ten newest that merged
```

It reads the sessions under `~/.claude/projects` that merged a pull request and
prints how often they ran one test class, whole modules, a directory's suites
or the shard runner, how long that took, how many waits on the checks they made
and how many of those were on a head replaced later, and the time from the pull
request's opening to its merge. A run ended with its session has no time and is
counted without one.

The shard runner's whole runs are an upper bound: any command that holds a
Python call of the runner and no `--selective`, its `--help` included, counts
as one. The suites a sync runs inside `sync_pr.py run-local-suites` are not
counted.

### Before and after the fewer waits and runs

#1758 had a review round wait for no checks and rerun only the suites its fix
reaches (#1746), and it reached this root by the sync that merged on
2026-12-28 at 09:27 UTC. The ten sessions before are those in its description;
the ten after are the newest on 2026-12-31, by `--project
'C--dev-ashamray-blueprint-harness*' --since 2026-12-29 --until 2026-12-30
--last 10`.

| | Ten before | Ten after |
|---|---|---|
| Waits on checks, and those on a replaced head | 23, 14 | 11, 1 |
| Waits a session, median and p90 | 2 and 4 | 1 and 1 |
| Suite runs a session, median and p90 | 14 and 19 | 4.5 and 8 |
| Opening to merge, median and p90 | 20.5 and 65.0 min | 10.9 and 24.5 min |

The ten after are small: three are syncs, whose suites are not counted, and the
median pull request changed 70 lines against about 580. So every session that
merged is set out by the lines its pull request changed, syncs left out: 131
that started from 2026-12-25 until #1758 was measured, and 37 after its sync.

| Lines changed | Sessions | Suite runs, median | Hours in them, mean | Waits, mean | Opening to merge, median |
|---|---|---|---|---|---|
| Under 150 | 48, then 16 | 4, then 3.5 | 0.14, then 0.14 | 1.7, then 1.2 | 14.1, then 10.4 min |
| 150 to 599 | 59, then 10 | 10, then 10 | 0.40, then 0.30 | 2.5, then 1.9 | 24.7, then 15.8 min |
| 600 and more | 24, then 11 | 15.5, then 16 | 0.59, then 0.35 | 3.0, then 1.7 | 37.7, then 25.9 min |

- **The waits fell** at every size, and those on a head replaced later from
  166 of 304 to 20 of 57.
- **The suite runs did not become fewer** for a change of the same size. The
  fall between the two tens is the size of their pull requests.
- **The time to merge fell** at every size, but not by this change alone: CI's
  long steps ran side by side from the same day (#1748), and suites could run
  in WSL (#1761), which shortens the hours too.

## Counting lines

```bash
py -3.14 -m measure.lines                  # every target, now and 30 days ago
py -3.14 -m measure.lines --days 7 --json
py -3.14 -m measure.lines --from-head <checkout> <checkout>   # any others
```

Checkouts named on the line replace the targets. `--from-head` counts back
from each ref's newest commit rather than from now, so a checkout last
fetched months ago still shows a month of work. Each repository's note gives
the commits between the two counts, merges aside, and their authors.

It counts each target, the private ones where the owner's list is there (*The
private targets*), in the checkout of that name beside this repository's main
checkout, a worktree's run included, and reports a target with no checkout
there. It reads the committed tree of `origin/main`, or `--ref`, and of the
newest first-parent commit before the cutoff, from git's objects, so a
checkout's branch and edits change nothing. It does not fetch: the counts are
as of each checkout's last fetch.

What a line counts as:

- **docs**: a line that is not blank, in Markdown, reStructuredText,
  AsciiDoc, Mermaid or plain text;
- **config**: a line that is not blank, in a data or build format: JSON,
  YAML, XML, MSBuild, TOML, and .NET's XML formats (`.vbproj`, `.edmx`,
  `.wsdl`, `.xsd`, `.xaml` and the like);
- **comments**: a comment line of a source file in its language's syntax,
  and a Python docstring, as scc counts them;
- **tests**: a line of a test file, by its path (`tests/`, `e2e/`, a
  `*Tests/` or `*.Test/` project, `*.spec.ts`, `test_*.py`, `*Tests.cs`,
  `*Tests.vb`, a Gherkin `.feature`), that is neither blank nor a comment;
- **code**: the same in any other source file;
- **harness**: the lines the columns above would give a file the commit's
  `.harness/manifest.json` names, and the manifest itself, all kinds
  together and in no other column: the shared harness each target holds a
  rendered copy of, so the other columns are the target's own. In this
  repository that leaves `payload/`, the harness's source, in the other
  columns. The total row shows `-` there, since the copies are one payload.
  A manifest in another shape is reported for its target alone;
- **generated**: the same for a file a tool wrote, outside the harness: one
  whose first ten lines say `<auto-generated`, `generated by a tool` or
  `@generated`, as EF Core's migration designers and snapshots and every
  Visual Studio designer do, or one named `*.Designer.*`, `*.g.*`,
  `*.generated.*`, `*ModelSnapshot.cs` or, as an EF Core migration's
  unmarked body is, `Migrations/<14 digits>_<name>.cs`, or under
  `Service References/` or `Connected Services/`.

Lock files, binary files and files over 1 MiB count as nothing, and so does a
text format none of these names. A block comment is seen only where a line
opens with it. The counts land within about 1% of scc's code and comment
counts for C#, TypeScript, Python and shell on the Blueprint checkouts, and
for Visual Basic and ASP.NET pages on another .NET checkout. A target
with no commit that old reads `new`, and the total counts all its lines as
growth.

## Measuring coverage

```bash
py -3.14 -m measure.coverage               # every target, now
py -3.14 -m measure.coverage --json <checkout> <checkout>   # any others
```

It runs each repository's unit tests with line coverage, in the checkout as
it stands, and gives the share of the repository's own lines they run, with
the tests passed and failed and the minutes taken. A checkout not on `main`
is named, since its branch and edits are what ran. There is no earlier figure
to compare with: coverage comes from a run, not from git's objects. The logs
and reports stay in the temporary folder the table names.

What runs:

- **.NET**: each `*.slnx`, or else each `*.sln`, at the root, as
  `dotnet test` under `dotnet-coverage collect`, filtered to
  `FullyQualifiedName!~ArchitectureTests&Category!=Integration`; with
  `--solution` and exit code 8, a project holding none of the tests, ignored
  where `global.json` names Microsoft.Testing.Platform. A test a project does
  not mark `Integration` runs, Testcontainers ones included, so Docker must
  be up;
- **Angular**: each `package.json` at the root or in `src/*/` whose `test`
  script is `ng test`, as `ng test --watch=false --coverage` with a Cobertura
  reporter, where its `node_modules` is installed, and named where it is not;
- **Python**: in this repository, each suite *Tests* lists, under coverage.py,
  over the folders those suites test. The payload's suites need the rendered
  clone *Tests* describes, so `payload/` is not run.

A stack whose tool is missing, `dotnet-coverage` or coverage.py, is named
with its install line and skipped. A step that writes no fresh report is
named and scores nothing; one that prints no test summary is named and its
report still counts. An error in one repository's run is a note on its row.
A line counts where a run's report names its file, the repository tracks
it, and *Counting lines* takes it for code: tests,
generated files and the harness copy are left out, and so is what a build
wrote under `obj/` or a package's own sources. A file no test loads is in no
report, so it is outside the share rather than counted as uncovered: an
assembly no test project references, a module no suite imports, and every
language none of these runners measures.

## Tests

```bash
py -3.14 -m unittest discover -s harness_sync/tests -t .
py -3.14 -m unittest discover -s measure -t .
py -3.14 -m unittest discover -s viewer -t .
py -3.14 -m unittest discover -s tools/ci-runner -t tools/ci-runner
py -3.14 -m unittest discover -s setup -t setup
```

The viewer's suites go with its parts: `test_page_<part>.py` holds what
`viewer/page/<part>.js` shows, and `test_read_<part>.py` what
`viewer/read_<part>.py` reads. After a change to a part run its own suite first,
as `py -3.14 -m unittest viewer.test_page_tasks`, and the whole before the push.
A part with no suite of its name is held by others: `read_resources.py` by
`test_page_resources.py`, `test_api_limit.py` and `test_read_nights.py`,
`lookup.js` by `test_page_memory.py` and `test_page_screens.py`, and `words.js`,
`record.js` and `start.js`, which every page draws with, by the whole.

`test_page_memory.py` runs the page in a headless Chrome or Edge,
four at once and in about two minutes, after the one case that holds the search to
a time, which works alone, and is skipped where a machine outside
CI has none. It names every control of the page as kept, in `KEPT` and
`FILTERS`, or as not kept, in `PASSED`, and fails for one that none of them
names. `test_page_long.py` works a journal of 60 MB in a browser the same way,
and `test_page_answers.py` the cards that take an answer in one more
browser, against the server's own handler. `test_page_phone.py` works the page at
a phone's and a foldable's sizes in three more, by made-up touches, and
`test_page_screens.py` a phone's screens, their one scroll and the way back in
two. `test_page_fit.py` measures every screen at eight sizes of a tall phone and of
a foldable, closed and opened, upright and on their sides, and at the same sizes
with the system's type a third larger, which it takes for a window as much
narrower: no column or title of a few letters, no word broken inside, one scroll,
nothing past the edge, and 44 px for a finger. `test_page_renew.py` holds when an
open page takes a new version. `test_page_touch.py` holds in two more which tap
brings a tooltip out,
`test_temperatures.py` the laptop's temperatures, as read and as shown, and
`test_page_load.py` what a task takes of the machine.

`viewer/draw_pictures.py` draws the pictures of the viewer this file links, and
some of them in other themes and skins too, over a made-up run in the same
browser, each at the size, theme and skin its `PICTURES` names. The other pictures of the page
under `docs/images/` show it as it was, and nothing draws them anew. After a
change to how the page looks, draw these again and look at each before
committing it:

```bash
py -3.14 -m viewer.draw_pictures                  # every one of PICTURES
py -3.14 -m viewer.draw_pictures resources-light  # one, by its name
```

A picture this file links is a line of `PICTURES`, which
`test_draw_pictures.py` holds, with its size. The run's repositories, tasks and
addresses are invented, in the script and, for the graph of 100 tasks, in
`test_page_graph.py`: nothing of a real run goes into them.

`harness_sync/tests/test_main_red_retry.py` and `test_main_red_retry_push.py`
beside it take some twenty minutes on Windows between them and are not hung:
each call their simulated GitHub answers starts several processes in Git Bash,
which Linux does in a fraction of the time. In three parts at once, the second
file and the first's classes in two halves, each class as `py -3.14 -m unittest
harness_sync.tests.test_main_red_retry.<class>`, they end in about seven.

### The viewer's parts

`viewer/page.html` is the frame of the page and `viewer/run_viewer.py` its key,
its addresses and its answers. What is shown is in a part of its own, and a
change to one touches that part's files and its suite:

| Shown | Script and style, `viewer/page/` | Read by, `viewer/` |
|---|---|---|
| The lists of runs and their counts | `lists.js`, `lists.css` | `read_nights.py` |
| A task's card | `tasks.js`, `tasks.css` | `read_nights.py`, `read_pulls.py` |
| What waits for the owner | `owner.js`, `owner.css` | `read_answers.py` |
| The journal of a task | `journal.js`, `journal.css` | `read_journal.py` |
| The search over every journal | `lookup.js`, `lookup.css` | `search_index.py` |
| The graph of tasks | `graph.js`, `graph.css` | `read_graph.py`, `task_graph.py` |
| The laptop's resources and the limits | `resources.js`, `resources.css` | `read_resources.py`, `temperatures.py` |
| The head, the pages' switch and the settings | `frame.js`, `frame.css` | |

`words.js` holds the words and helpers every part uses, `record.js` what the
browser keeps, `search.js` the engine of both searches, `renew.js` the page's
version and its renewal, and `start.js` the start, which runs last. `look.css`
holds the skins and `screens.css` the rules of a narrow window, a phone and a finger.
`shared.py` is what the readings share.

The scripts are ES modules, with no package and no build. The server gives
those `PARTS` in `run_viewer.py` lists, each at its own address under the same
key, and puts the sheets of `STYLES` into the page in that order, which is the
cascade's. A new part is a file, a line in its list and, for a script, its
`<script>` in `page.html`. A variable is assigned only in the part that
declares it: the others read it, or call that part's setter.

After a change to `setup/manifest.json`, to a file it reads a pin from or to
`targets.json`, whose repositories the index lists, run
`py -3.14 payload/.github/setup-gate/setup_docs.py generate` and commit the
documents and the `mkdocs.yml` it writes: the payload's copy, since the
rendered root's is a sync behind it. A script that starts a program the
manifest does not name fails the `setup` suite until the manifest names it.

Use `py -3.14`, not `python`: CI pins the version
`payload/.harness/python-version` names, and a local default may be newer.
`harness_sync/tests/test_python_version.py` runs the payload's Python version
gate over this repository, so a file that names another version is red. It
leaves out the rendered files, which are a sync behind, and two records of the
past, `IMPORT.md` and `docs/baseline-2026-11.md`.

The game day, `py -3.14 -m harness_sync.game_day`, applies the payload to a
scratch target and causes, for real, each condition a guard or gate claims to
catch: every guard fired through the hook command the rendered settings wire,
a managed file edited under the drift gate, and a task list edited by hand
into a shape `board` refuses, under `dispatch_board.py`. It prints
`FINDING:` wherever one is let through or refused for another reason, and
for a guard the settings wire with no scenario; what it cannot cause offline
it names, with the suite that holds it.
`harness_sync/tests/test_game_day.py` runs it in the `sync-tool` job.

To run the drift gate against a target, from this repository:

```bash
py -3.14 -m harness_sync check --target <dir>
```

To run the comment gate over a branch, which it reads as committed:

```bash
py -3.14 .github/comment-gate/comment_gate.py --base origin/main --head HEAD
```

To run the list-shape gate over it, and to fix the lists it names in the
working tree:

```bash
py -3.14 payload/.github/list-shape-gate/list_shape_gate.py --base origin/main
py -3.14 payload/.github/list-shape-gate/list_shape_gate.py --base origin/main --fix
```

`.github/list-shape-gate/config.json` says every file of this repository's own
is clean, so both judge each one whole, and so does the `sync-tool` job
with `--tree .`: a pull request that leaves one ragged list anywhere is red.

The payload's suites run in a tree that starts with this repository's own
rendered root and has backend's config applied over it, this root's own
files under `.claude/` and `docs/commands/` added to its `local`; the
`payload-suites` job in `.github/workflows/ci.yml` is the reference, gate
suites included, and applies the payload to a worktree of the commit. Its
first steps, locally (Git Bash; `bash`, `grep`, `git` and `jq` on PATH), take
a scratch clone instead, because a clone needs no `git worktree remove`,
whose `-f` discards work, to clear it away. The clone
goes under the temp root, which the git argv guard exempts as scratch,
so a copy into it is never judged against a checkout's denies.

```bash
rendered="$(mktemp -d)"
(
  set -e
  git clone --quiet . "$rendered"
  mkdir -p "$rendered/.harness"
  jq -s '.[0].local += [.[1].local[] | select(startswith(".claude/") or startswith("docs/commands/"))] | .[0]' \
    targets/blueprint-backend.config.json .harness/config.json > "$rendered/.harness/config.json"
  py -3.14 -m harness_sync apply --payload payload --target "$rendered" --commit "$(git rev-parse HEAD)"
  cd "$rendered" && py -3.14 -m unittest discover -s .claude/scripts
); status=$?
rm -rf "$rendered"
[ "$status" -eq 0 ]
```

The steps run under `set -e` in a subshell, so a failed clone or apply ends
the recipe red rather than running the suites over a half-made tree, an
interactive shell survives it, and the clone is removed either way.

The job's legs run that suite through
`.claude/scripts/shard-harness-suite.py` instead, which a local run can too;
its `--selective` runs only the classes the branch reaches. Ubuntu runs it as
two legs, macOS as three and Windows as eight, `--slice <i>/<n>` of it, a macOS
leg a span of them, `<i>-<j>/<n>`, two long and one short, since an account runs
five macOS jobs at once and two pull requests' runs ask for six. The short one
is a job of its own, `payload-suites-last`, which waits for `before-last`, a job
of a few seconds, so that both runs ask for it after their long legs and the leg
left waiting is always a short one behind another. The
first Ubuntu leg runs the gate suites too. No leg reports a required check: the
`payload-macos` and `payload-windows` jobs report `payload-suites
(macos-latest)` and `payload-suites (windows-latest)` over the legs, and
`payload-ubuntu` reports `payload-suites (ubuntu-latest)` over the legs and
the `payload-viewer` job. The legs of `payload-suites` are one result to all three, so a
red one of any host turns each of them red, while the short macOS leg turns
only `payload-macos` red. Each leg uploads the times its run recorded as the
`harness-timings-<os>-slice-<i>-of-<n>` artefact, which
`harness_timings.py report` reads and `py -3.14 -m harness_sync suite-seconds
--write` renews `suite-seconds.json`, the seconds the slices are cut by, from
(`docs/harness-boundaries.md`, *The suite's shard runner*).

The `payload-viewer` job runs the viewer suite in such a tree too, as the line
under *Tests* runs it here and the `sync-tool` job in CI: the viewer imports
`dispatch_board` and `dispatch_run` from the root beside it, a sync behind the
payload, so only the rendered tree shows a payload change that breaks it, and
only this one what breaks the viewer the owner runs.

Two things the jobs do not cover or cannot promise:

- **A case that reads one target's own tree is that target's.** The payload's
  suites hold what any target runs; a case that reads a file only backend has
  (its solution, its class map, a backend-local command) is in a
  backend-local sibling, `test_<module>_backend.py`, listed under `local` in
  `targets/blueprint-backend.config.json`, so `payload-suites` never renders
  it. A payload suite that read such a file would be red here, or pass
  vacuously; build the fixture in the case instead (`IMPORT.md`, *Decided
  after review*). Where a payload case has to know a target's own commands —
  the ones its *Ship checks* chain before a push, and its split commands'
  runbook ceilings — the target names them in `CHAINED_BEFORE_A_PUSH` and
  `CEILINGS` in `.claude/scripts/local_commands.py`, also under `local`, and
  the payload's cases read them through `review_helpers.py`'s `LOCAL`; a
  target with none keeps no such file. Every `test_*.py` under a payload gate
  directory runs from its first pull request, as the *Test the gates* step
  reads the rendered tree.
- **A macOS leg of `payload-suites` can sit in the runner queue.** Its
  `timeout-minutes` bounds the run, not the wait for a runner, so a leg that
  GitHub cancels from the queue with no step run (seen on #11 and #15) is a
  runner shortage, not a failure of the change. Rerun the run's failed
  jobs (`gh run rerun <run id> --failed`); `payload-suites (macos-latest)`, which
  reports over it, is required, so the pull request waits for it. On a push to
  `main` the rerun workflow does this once by itself.

## The sync workflow

`.github/workflows/sync.yml` runs every four hours, at 17 minutes past, and on
dispatch from `main`; dispatch it by hand for an urgent sync, such as a fix to
a red target. A dispatch may name its targets, by commas, in the `targets`
input, and with none it covers all. For each repository in `targets.json`, this one included, and
each private target, it checks the target out and runs `python -m harness_sync
open-pr`. That applies the payload at `main`'s tip as the run starts, so a
queued or rerun old run cannot sync an older payload. It opens one pull
request, `chore/harness-sync-<short sha>`, in the house form with a `PR: #<n>`
trailer on its commit. Any older sync pull request still open there, but for
one a night is landing, is closed with a comment naming the new one, and its
branch deleted. A rerun for the same
commit finds its own pull request and opens no second one, unless the target's
`main` has moved so that the payload renders other files there: then that pull
request is closed and a new one opened. A commit older than
the target's manifest, or than a sync already open, is refused.

The trailer takes the pull request's number, so the stamped commit is a second
push seconds after the opening, and GitHub can lose it: the pull request stays
at its first commit, or moves and starts no run (#1196). So a run ends by
reading that the pull request's head is the stamped commit and that a
`pull_request` run started there, for a sync it opened, found or left open
alike. Where either is missing for a minute it pushes the same commit, made
again, up to twice, and then fails, with the sync open and the older ones
closed.

A target holding `setup/manifest.json` gets its setup documents with the
generator that writes them: apply runs the rendered
`.github/setup-gate/setup_docs.py` after the managed files land and commits
each document under `docs/setup/`, and the site's `mkdocs.yml`, it rewrites.
A sync is never committed to, so without them a generator whose output
changed would leave the setup gate red on it (#1134). A manifest naming
another copy as its generator, as this repository's names the payload's,
keeps its documents, and so does a target whose config makes them local; a
manifest the generator refuses refuses the apply. `sync_pr.py verify` admits
those documents beside the managed paths, and the setup gate's step on the
head judges their content.

A run opens nothing where it has nothing new. A target the payload leaves
current gets no pull request, and any open sync there, but for one a night is
landing, is closed as stale. An
open sync for an older commit on `main` whose manifest maps every managed file
to the hash this run renders, and which holds the same setup documents, already
carries this run's change, so it stays
open and nothing else opens. The rendered tree is the test, not the payload's
commit, so a change to the target's own `.harness/config.json` still opens a
sync. A payload change merged after the open sync's commit is synced by the
next scheduled run, normally no more than four hours on: GitHub may delay or
drop a scheduled run under load, and a leg that fails before its sync is open
syncs nothing until it is rerun. A target on hold, and one whose sync is under
an hour old, wait longer (*A start covers the targets it names*, below).

**A sync a night is landing is left alone (#1612).** `/dispatch` proves and
reviews one head, and a run that closed that pull request for a newer commit
threw the work away. So `dispatch_board.py sync-launch` marks the pull request
with a comment holding the head it proved, and `sync-close`, which ends the
group on a merge, a hand-back or a crash, takes it away. A merge whose pull or
containment read failed runs no `sync-close`: its mark goes with the merged
pull request, and the next sync waits for the schedule. A run that finds a mark
in a target opens, closes and pushes nothing there, says so, and is green; for
a private target it prints `held` alone, whatever the reason.

- **What counts.** The mark's oid is the pull request's head, it is under two
  hours old, and an owner, member or collaborator wrote it: anyone may comment
  on a public repository. Any other mark is a dead session's or a stranger's,
  and the sync supersedes as before. While its session runs or
  waits for the usage window, `dispatch_board.py` makes the mark afresh every
  hour, and within about half a minute once the night's own rebase has moved
  the head. One whose dispatcher died ages out, and so does one held on the
  week's limit or the account.
- **A mark that cannot be read** counts as one: the run supersedes nothing and
  names the read that failed, but for a private target.
- **The next sync.** `sync-close` starts this workflow where the harness's
  `main` is no longer the commit the ended sync carried, with the login the
  night runs under. Where that login may not, it says so and the schedule
  carries the newer commit. The run covers that target alone, named as below;
  one whose name cannot be read starts it for every target and says so.
- **A sync that must come first** needs no way over the mark: the older one's
  hand-back, `held until superseded` included, ends in `sync-close`, and the
  run that starts then supersedes it.
- **Why a comment.** The sync's token has no Commit statuses permission, and a
  label holds neither a head nor a time. Pull requests read-write, which both
  sides hold already, covers a pull request's comments.

**A start covers the targets it names (#1705).** Every start once opened a sync
in every target, so a night that wanted one for its own repository made one for
each repository on pause too, and their checks ran for nobody.

- **The names.** The `targets` input takes `owner/name` for a public target and
  `private target <n>`, its place in the list, for a private one. A private
  name typed there is refused and printed nowhere: the workflow reads the input
  from the event's file, since a step's `env:` prints in the log. A name no
  list holds fails the run before any leg starts.
- **A held target gets nothing**, by the schedule or by a start without names.
  `/conduct` holds one while its plan pauses that repository, with a ref in the
  target, `refs/harness/sync-hold/<second>`, which lapses at that second, and
  starts one sync there by name as the pause ends (`docs/commands/conduct.md`,
  *Waking*). A secret here cannot be read back, and a variable here would hold a
  private name in public.
- **A sync under an hour old is not replaced.** The next start after the hour
  opens the newest alone, and `/conduct` makes that start where it runs.
- **A start that names its target passes both**, since somebody is there to
  take the sync, but never a mark of a night that is landing one.

**Why a schedule, not every merge.** Spec 5.3 first had the trigger as the
builder's call, automatic on merge. On 2026-11-09 that opened 29 syncs in
blueprint-backend and closed 27 of them unmerged, each after a full CI run in
its target, and two `/dispatch` executors were paid for syncs superseded
before they merged (#380). The owner approved changing the trigger on
2026-11-10, and the spec is left as written; this section is the record. Of
the three options #380 weighs, the schedule was taken:

- **Taken: a schedule plus dispatch.** At most six scheduled syncs a day per
  target, plus any dispatched; a payload change normally reaches a sync within
  four hours, and an urgent sync is one dispatch away.
- **Rejected: a debounce on push.** A run started by a merge always sees that
  merge as the newest payload commit, so it can only defer, never open, unless
  it holds a runner through the quiet period. The scheduled run that picks up
  what it defers is then the trigger, with more parts around it.
- **Rejected: a draft per merge that the takers wait out.** It still opens a
  pull request, and starts the target's checks, on every merge, which is the
  cost #380 is about; and it moves the waiting into `/dispatch` and `/ship`,
  in every target.

It needs `HARNESS_SYNC_TOKEN`: a fine-grained token with Contents, Pull
requests and Workflows read-write, and Actions read-only, on every target, this
repository included. Workflows, because the payload ships `.github/workflows/`
files and GitHub refuses a push that changes one without it. Actions, because a
private target's runs are not listed without it, and its leg then fails once
the sync is open. The workflow's own `GITHUB_TOKEN`
cannot stand in, because a pull request it opens starts none of the target's
required checks. Until the secret is set, each target is skipped with a notice
and the run stays green.

The token is a secret of the `harness-sync` environment, never of the
repository. The first `sync.yml` run on `main` creates a missing environment
with no branch rule, so the owner creates it first, restricted to `main`, and
only then stores the secret:

```bash
gh api -X PUT repos/alexander-shamray/blueprint-harness/environments/harness-sync \
  --input - <<< '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}'
gh api -X POST repos/alexander-shamray/blueprint-harness/environments/harness-sync/deployment-branch-policies \
  -f name=main -f type=branch
gh secret set HARNESS_SYNC_TOKEN --env harness-sync --repo alexander-shamray/blueprint-harness
```

**Why an environment.** A `pull_request` run from a branch of this
repository gets the repository's secrets and runs that branch's workflow
files. So a branch that edits `ci.yml` or `sync.yml` could use a repository
secret, or print it. An environment secret reaches only a job that names the
environment. `harness-sync` deploys from `main` alone, so only workflow code
already on `main` gets the token. Three jobs name it: `sync`, `copies`, which
opens the pull request for the copies under `targets/`, and the `watch` job of
`runner-watch.yml`, which only reads each private target's jobs and visibility
with it.

Inside the `sync` job the token is not kept after the checkout that uses it.
The harness's checkout sets `persist-credentials: false`, and the target comes by
a step that runs `git fetch` itself, so `target/.git/config` holds no credential
while `setup-python` and later steps run. That step and the one that runs open-pr
hand git the authorisation header through `GIT_CONFIG_*` variables in their own
environment, the second for the target's `ls-remote`, fetch and pushes, and mask
the header's base64 form.

**A red run is an issue.** A target whose leg failed stays behind the payload,
its copy stays stale, or, for a private one whose sync is open, its own config
fails a suite here, and the run is the only other record of it. So the `sync-issue` job opens one issue
under a title of its own, or comments on the one already open, with the
workflow's own token and no environment, since it writes only this repository's
issues. A run where `copies` alone did not pass files under a second title, which
says that every sync passed; beside a sync that failed or was cancelled it files
under the first, since that one may have left a target behind. Neither title
matches `main-red-open.sh`'s rule, so neither stops a
landing. Every step of `targets` and `sync` has a timeout and each job's add up
to less than its limit, since a step past its own fails. A hang outside a step,
in the runner's set-up or post-run work, can still reach the job's limit, and
the job then reads as cancelled. So does a waiting job: a concurrency group
keeps one, so a newer run cancels a waiting one and syncs `main`'s tip itself.
The `sync-red` job tells them apart. A failed job is red with no read. Else it
reads the run's jobs: a cancelled job that ran steps is red, and one that ran
none is red unless its check run's annotations say a higher priority waiting
request cancelled it, which is how run 42575459566 recorded a superseded job.
A leg GitHub cancels from the runner queue ran none either, and files as long
as its check run lacks that message; no such leg's annotations have been read
yet. The match is on GitHub's wording, so a reworded message would make a
superseded leg file falsely: then read that check run's annotations and widen
the match in `sync-red`. Only a `sync-red` that read red files. It tries each
read three times; one still unread fails `sync-red`, which makes the run red
and files nothing, since no answer could be for a run with nothing red. It
holds no concurrency group, so a run it read as having nothing red cannot take
a red run's waiting place in `sync-issue`'s, and a run somebody cancels whole
files nothing, because the job's `!cancelled()` is false only there.

No real `Sync` run has had a job past its limit yet. Scratch run 42575459566
had one, but echoed in place of filing, and the real `sync-issue` has filed and
commented only for legs that failed (#560, from run 43607820850 on), so its
filing for a leg past its limit rests on the stub in `test_sync_issue_job.py`.
The first red `Sync` run from a job past its limit shows whether an issue was
filed.

**A stale copy under `targets/` is refreshed by the run.** A target's config
changes in a pull request there, which touches nothing here. So the `copies`
job, one for every public target, compares each one's `.harness/config.json`
on `main`, less `own_words`, with its copy, as JSON, and
`harness_sync/copies.py` opens one pull request here, from
`chore/target-config-copies`, holding every stale copy as the target has it.
A later run leaves it alone while it holds what the targets have, writes it
again on `main`'s tip when they move, and closes it once `main` holds every
copy. While it is open, a commit somebody else put on its branch is neither
written over nor deleted. The suites judge it as they judge a copy made by hand (#894), and refuse one holding
`own_words`: anyone who guesses a word confirms it by its digest.

While that pull request is open the job is green and names it in the run's
summary. Red is left for what a person has to see: a config that cannot be read
or copied, one that names a private target, which is published nowhere, and a
pull request that is red. One open for over a day is a warning on a green run:
no target is behind for it.

**A night here merges it, with no reviewer and no question to the owner**, who
chose that on 2026-12-30 (#1805). `sync_pr.py land-copies <run>`, which refuses a
name that is not the open night's, runs
`.claude/scripts/copies_land.py`, which lands it only as the workflow's own work,
changing copies alone, each what its target's `main` gives at that moment, on
green (`payload/docs/commands/dispatch.md`, *The copies of the targets' configs*).
One that fails a test stays the owner's, and the night's report says which.
`/conduct` plans a night for it where none is ahead. The workflow itself merges
nothing.

The job commits `targets/<name>.config.json` paths alone. It uses
`HARNESS_SYNC_TOKEN`, which already opens this repository's own sync, because a
pull request opened with `GITHUB_TOKEN` starts none of the suites that judge
it; no permission was added. That token can write workflow files, for the
syncs, so what keeps the job from one is its code, not the token.

- **Rejected: no copy, the suites reading each config at a named commit.** A
  commit named in a file goes stale as a copy does and needs the same pull
  request to move it; one read as the run starts turns a pull request here red
  for a merge in a target. Either way every run of the suites, a clone's
  included, would need the network, which the copy was made to avoid (#1499).
- **Rejected: each leg refreshing its own copy.** Two targets that moved at
  once would race for the one pull request.

A private target's copy is the `config` of its entry in the owner's list, which
no workflow may write, so a change in the target leaves it behind. So its leg
ends, once its sync is open, by running the suites that read the configs over
the one the target has. A copy that is behind, `own_words` aside, is a notice on
a green leg and asks nothing of the owner (#1819). A config a suite refuses is
red, naming only its place in the list and the failed tests.

- **Rejected: a red leg until the owner stores the list again.** Every ordinary
  change in the target needed the owner's hand, and until then each run read as
  a target behind the payload.

A target is **current** when applying the payload writes and deletes no
managed path: only the manifest's commit would move, so no pull request is
opened, the target keeps the commit its manifest names, and any sync pull
request still open there is closed as stale. A target with no
`.harness/config.json` is not onboarded yet and is skipped the same way;
`docs/onboarding-a-target.md` owns the steps that make a repository one.

A target's own `.gitignore` must ignore `.claude/worktrees/`: `/branch` and
`/dispatch` fork worktrees there, and `git-worktree-fork.sh` refuses a path
git would see as untracked. This repository carries the line; a sibling adds
it before its first sync.

## The private targets

This repository is public, so no tracked file names a private target, and
neither does a public run: not its logs, its job names, nor the issues it
files. #1181 kept the names where a tool reads them; #1188 moved those out too.
The names stay in the git history and in the runs made before it.

They are one JSON list, kept by the owner in two places and read by
`harness_sync/private.py`:

```json
[{"repo": "<owner>/<name>", "checks": ["harness-drift"],
  "config": {"repo": "<owner>/<name>", "task_list": ".todo/<name>.md"},
  "runner": true}]
```

`checks` is the repository's required checks, each by its name alone and bound
to GitHub Actions (*Changes*); `config` is the whole of its
`.harness/config.json` when the entry was last written, as `targets/` holds a
public one's, and may be behind it; and `runner` says
whether `tools/ci-runner/` runs one for it.

- **`.private/harness-targets.json` beside the main checkout**, outside every
  repository, is what the tools on the owner's machine read: `/conduct`, where
  `private` in `.harness/conduct.json` says so, the run viewer, the runner's
  switch, the line counter, the setup doctor, `ruleset-check` and
  `ruleset-apply`, and the helpers that publish an issue. `/conduct`, the
  switch, the ruleset commands and this checkout's issue helpers refuse to run
  without it; the viewer, the counter and the doctor go on with the public ones.
- **`PRIVATE_TARGETS`, a secret of this repository**, is what Actions reads:
  the sync, `rulesets.yml` and `sync-tool`. It is the repository's,
  not an environment's, for the reason `RULESETS_READ_TOKEN` is (*Changes*): a
  branch that edits a workflow can read it, and it holds names, checks and
  configs, never a credential. It is one line: GitHub masks each line of a
  secret by itself, so a lone brace would be struck out of every log.

The owner stores the secret after each change to the file, from Git Bash in the
main checkout:

```bash
jq -c . ../.private/harness-targets.json |
  gh secret set PRIVATE_TARGETS --repo alexander-shamray/blueprint-harness
```

A change to a target's own config needs no such edit: its sync leg judges the
config the target has (*The sync workflow*). `sync-tool` cannot, since a
branch's run gets no token that reads the target, so it judges the stored one. The
`config` is written again only where that one, being behind, is what turns those
suites red though the target's own passes them.

The merge-time guard runs on `main`, where the secret reaches whatever it
tests, so it refuses a pull request from a fork before any of its code runs. A
run without the secret is red, a fork's or Dependabot's included, since a
check that passed over the private targets would say nothing of it. A public
run calls each one `private target <n>`, its place in the list. The sync's
matrix holds that place alone, because GitHub empties a job output that holds
a masked value, and the leg reads the name from the secret and masks it before
any later step can print it. `ruleset-check` there prints how many differences
a private target has and not which, so they are read by running it locally.

`harness_sync/tests/test_private_target_names.py` refuses a private target's
name in any tracked file, or in a file's path, reading the names from the same
list; on a clone without one it skips. CI runs the suites over the public targets
alone, and this one, with the others that read the private list, in a step of its
own over that list. It passes over a
rendered root file, whose payload source it reads instead, so a name there
goes with the next sync.

## Changes

`main` takes changes only through pull requests: deletion, force pushes and
direct pushes are refused, and nobody bypasses it. Eight checks must pass:
`sync-tool` and `payload-suites` on its three hosts (`ubuntu-latest`,
`windows-latest`, `macos-latest`) from `ci.yml`, each of the three a last job
that runs no suite and is green only where every job it needs passed:
`payload-ubuntu` over the
slices and `payload-viewer`, `payload-windows` over the slices, and `payload-macos` over
the slices and `payload-suites-last`; and
`commit-gate`, `closure-gate` and `harness-drift` from the workflows the root
renders, and `rulesets` from `rulesets.yml`.

`comment-gate`, `list-shape-gate` and `duplication-gate` run on every pull
request too and are not among them; backend does not require `comment-gate`
either.

`codeql.yml` is not among them either: a pull request touching no Python,
workflow or action file does not start it, and a required check that never
reports holds a pull request forever. `/ship` step 6 waits for every check a
pull request has, so an alert a payload change adds is seen before it merges,
not on the sync of a target that scans (#1200). The `CodeQL` check beside its
two `Analyze` jobs is the one that turns red on a new alert, at GitHub's
default threshold. The weekly run and the push to `main` keep the baseline a
pull request is compared with; a red one of those files no issue.

An alert is fixed in the pull request that raised it
(`docs/harness/working-rules.md`, *Review*). One accepted by design is
dismissed by the owner, here and again in each target that scans, because a
dismissal belongs to one repository's alerts and does not travel with a sync.
Here it can take two: the payload's file and the rendered root's copy of it
are two files, and the second raises its alert on this repository's own sync.

`rulesets/main.json` owns the eight required checks, each other public
target's, and the floor every repository's `main` ruleset meets: the rules, no
bypass and no approval required. `py -3.14 -m harness_sync ruleset-check
[--effective] [<repo>...]` reads each live ruleset and exits 1 with a line per
difference, and `ruleset-apply <repo>` applies the data to one repository and
then runs the check; a private target's checks come from the owner's list (*The
private targets*). A check in the data is its name, bound to GitHub Actions, or
`{"context": "<name>", "source": "<app>"}` where another app posts it, as code
scanning's `github-advanced-security` does `CodeQL`; `SOURCES` in
`harness_sync/ruleset.py` lists the apps. `--effective` reads the rules in force
on `main`, which any token can read of a public repository, and compares rules
and checks only; without it the ruleset is read whole, bypass actors included,
which needs admin. Both exit 2 when they refuse: a repository outside the data,
data below the floor, or two rulesets with a name in the data.

`rulesets.yml` runs `ruleset-check --effective` on every pull request, on
pushes to `main` and daily. Its read carries `RULESETS_READ_TOKEN` where the
run has it, and the workflow's own token where it has not, which reads the
public repositories alone. The secret is a fine-grained token with Metadata
read-only on the private targets and nothing else, and it is a secret of the
repository, not of an environment: the check is required on pull requests, and
`harness-sync`'s secret reaches only a job on `main`. So a branch that edits a
workflow can read it, which *Why an environment* refuses for the sync token; it
is accepted here because what the token reads is a private repository's name
and rules, never its contents. The token was created on 2026-12-07 with a
year's life, so it expires on 2027-12-07. An expired one fails the read rather
than falling back, which turns `rulesets` red on every pull request here:
before that date the owner creates a new one with the same access and stores it
under the same name. A branch that changes `rulesets/main.json` is red until
the change is live, so its order is: the `/ship` loop ends with no open
finding, `ruleset-apply <repo>` runs from the branch, the `rulesets` job is
rerun, and the pull request merges. Between the apply and the merge the live
ruleset holds the new list and `main` the old one, so another pull request
pushed in that window reads red in the required `rulesets` job though nothing
is wrong with it, and a new push after the merge clears it. The floor refusal
is what stops an unmerged branch from taking `main` below the floor: data
without a floor rule or with no required check is refused before anything is
applied. A dropped or renamed required check is caught only by the review loop
that precedes the apply. A scheduled run that is red, a difference such as a
ruleset changed by hand or a failed read-back, files a `harness`, `high` issue
whose body says which, or comments on the open one. A read-back that hangs
counts as failed: each step of the `rulesets` job has a limit, together under
the job's, so a hung step fails, and a hang outside a step that reaches the
job's limit, which reads as cancelled, files too; a scheduled run somebody
cancels whole files nothing.
