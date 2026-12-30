# Working rules

How a change is made in a repository on this harness: its size, commits,
pull requests, review, CI, tests and gates, issues and the task list, and
managed files. `.harness/agent-rules.md` owns the rules every session loads;
this file owns these, read before the act each section names. A fact only
one target has — its change classes, its locality gate, its style guide —
is that target's, named in `docs/harness-local.md` *Documents*, and is
cited from here, never restated.

## The smallest change

`.harness/agent-rules.md`, *Working in a target*, owns the rule; this is its
reason and its limits.

- **New code beside code that already does the job is a second copy to
  fix.** A session that did not look for the first writes the second, and
  every later fix has to find both. So the search comes before the first
  edit.
- **Smallest is measured among changes that fully work.** A case left out,
  a missing test or a finding's site left unfixed is an incomplete change,
  not a small one.
- **The target's structure rules and the review bar stand.** Where a style
  guide asks for one type per file, or names the layer a type belongs in,
  the new file is part of the smallest change.

## Commits

- **Commit messages are semantic and present-tense** — `docs:`,
  `feat(<scope>):`, `fix:`, `chore:`, `refactor:`, `test:` — and the body
  argues the change. The subject names what changed in words a reviewer
  would search for — a file, a symbol, a behaviour — and leaves the
  aphorism to the body. The commit gate refuses a type outside that set;
  `commit-form.sh` asks it before a push, and `git-reword-pr.sh` rewords a
  commit an open pull request already carries.
- **A `Closes #n` in a commit body fires on merge whatever the description
  says**, so the description is reconciled to the commits, and a commit whose
  closure is itself wrong is reworded before the merge, after which nothing
  can be.
- **Every commit carries `PR: #<n>`, and every intermediate commit
  builds.** A pull request lands by rebase, so the trailer is the only
  record of which pull request a commit on `main` came from; `/pr` adds it
  once the number exists, `/commit` writes it after, and the commit gate
  refuses a range without it. Reverting a pull request is
  `git-revert-pr.sh <n>`.
- **A round's touch set is the finding's own sites.** A `fix` commit
  closing a review finding names the finding in its subject and carries
  that finding's fix — the owner site and the sites the triage accepted
  with it — and nothing else; any other edit is a second commit, with its
  own finding.
- **Agents sharing one worktree commit by pathspec**: `git add <paths>`,
  then `git commit -- <paths>`, since they share one index and a plain
  commit takes what another agent staged. None resets, stashes or checks
  out a file it did not change, or amends once `HEAD` has moved past its
  commit.
- **`.github/comment-gate/` judges the lines a pull request adds, and a
  block it touches counts whole**, so a one-line edit to a long comment
  block makes the pull request own all of it. It reads committed state:
  run it after the commit, and amend the unpushed commit if it finds a
  block over its limit.
- **A list is on one line or has one line for each element**, in C#,
  TypeScript and Python: `docs/harness/list-shape.md` owns the rule and
  `.github/list-shape-gate/` judges each list a pull request touches, whole.
  Its `--fix` rewrites them, so run that before the commit rather than
  laying a list out again by hand.

## Pull requests

- **A branch is updated for a conflict, never because another pull request
  merged.** `main` lands by rebase alone and a branch need not be up to
  date with it to merge, so rebase an open pull request only when GitHub
  reports it conflicting or refuses its rebase landing, when the target's
  merge-time guard asks for it (`main-red-guard.sh`'s exit 5), when `main` took
  the number of an entry this branch adds to a shared document
  (`docs/commands/dispatch.md`, *Shared documents*), once the
  revert or fix for a check that belongs to `main` has landed (*CI*), or when
  its group is launched again after the runner failed its head past the
  reruns (`docs/commands/dispatch.md`, *A session the runner ended*) or on
  an answer to its red check (there, *An answered stop goes on red*), and
  only a branch this session owns. A sync pull request has one case more: one
  whose checks failed while its head is behind `main` takes one rebase a
  run (`docs/commands/ship.md`, *A sync pull request is reviewed once, for
  this target*). `git-rebase-onto-main.sh <branch> start` is the
  update: it fetches `origin/main`, replays the branch onto it and
  publishes under a lease. Set `git config rerere.enabled true` once per
  clone. `/ship` step 6 merges after its own wait on the checks.
- **A pull request that is ready merges in the turn that establishes it
  is ready**, a Dependabot one aside, landed as the bullets below say:
  every check settled green, the review ended, no blocking deny left
  open, and, for
  the one of a set serving one issue that carries the set's closing
  keyword, every other pull request of the set landed, so the issue closes
  only once the whole set has. Handing a ready pull request back with
  merge instructions makes the owner a queue step for a decision already
  made.
- **A Dependabot pull request is the one exception to the trailer and to
  the class row.** It declares no class and no touch set and carries no
  `PR:` trailer, so the gates that read them skip it, and a skipped step
  passes a required check. The night merges it, bar one the target
  holds or one that changes managed files alone. The commit gate stands
  down only where every commit's author and committer are Dependabot's; it
  judges by the identities a commit records, not by who pushed it. Once it
  judges, every commit in the range must carry the trailer and the form,
  Dependabot's included, so the commits are rewritten or the branch
  replaced. With no trailer, `git-revert-pr.sh` cannot find its commit, so
  one is reverted with `git revert` on a branch of its own.
- **Landing a Dependabot pull request is the night's, never a
  session's.** `/deps` runs `deps_run.py night`, which merges a pull
  request only on settled green and only through
  `gh-pr-merge-dependabot.sh`, the one route that checks every commit is
  Dependabot's (`docs/commands/deps.md`, *Green is settled green*). A
  session still lands none: `gh-pr-merge.sh` binds to the checked-out
  branch. The owner's own `gh pr merge <n> --rebase --match-head-commit
  <oid>` stays as the route by hand. Where GitHub reports the branch
  conflicting, the update is a rebase request (`@dependabot rebase`), not
  a push to its branch, which can wait tens of minutes for its run, so the
  night asks once per head and reads again on a later pass, and a session
  asks, does other work and reads the head again, rather than polling.
  One that changes managed files alone the night closes, naming the
  blueprint-harness issue that makes the bump (*A bump of managed files is
  the harness's* there).
  Any other whose dependency the target holds the night never writes to: it
  files one `Dependabot held:` issue an entry of the hold, whose executor
  makes the bumps in one pull request and hands it back unmerged. The owner
  answers there, or lands Dependabot's own by that route, once they have
  read what no check reads (`docs/commands/deps.md`, *A held dependency is
  a person's*).
- **The class and the touch set** a pull request declares are the change
  contract's that `docs/harness-local.md` *Documents* names; a target
  with none declares none.

## Review

- **Every pull request runs the review loop before it merges**, bar two
  kinds. One is wholly Dependabot's, every commit its own, which the night
  lands on its settled checks (`docs/commands/deps.md`, *Green is settled
  green*), or the owner by hand where the target holds it (*A held
  dependency is a person's* there). The other is `blueprint-harness`'s
  refresh of its copies of the targets' configs, which `sync_pr.py
  land-copies` merges for a night on a proof that stands in for the review
  (`docs/commands/dispatch.md`, *The copies of the targets' configs*). A
  zero-review merge of any other pull request is never allowed, and an
  inline self-review does not replace a round (`.harness/agent-rules.md`,
  *Subagents, review rounds and plans*).
- **Green gates say nothing about prose.** The gates read paths, diffs and
  code; none reads a sentence for meaning, so a specification change can
  be green everywhere and contradict its peers. The review is what reads
  it.
- **One owner per fact.** Every other mention cites the owner by symbol or
  file, never by value. `CLAUDE.md` is inside the rule too, and no gate reads
  what it says, so a rule stated there and argued in a config file moves in
  both. A restatement a change leaves untouched stays under *What counts as a
  finding*.
- **A round's prompt states the bar** from round 1, as *What counts as a
  finding* words it: a statement untrue of the system — the code
  contradicts it, or it says "all" where only some hold — is a finding;
  one incomplete but true is not. A reviewer not told so reports
  every omission, and each fix adds text to review.
- **A rule paragraph a fix rewrites is re-read whole** against the pull
  request's own commits before committing, not only the clause flagged:
  a rewrite that keeps a clause the last fix qualified is the next round's
  finding.
- **A criteria or method file the reviewer must apply is written out in
  full** under `artifacts/review/`, never as a pointer to the file: its
  profile holds no shell and paths under `.claude/` may be refused it, so
  it cannot be relied on to reach the original; a round that tolerated a
  pointer was luck.
- **A reply is not a resolution.** Resolve a review thread in the same act
  as the reply, and leave an `Ask` open on purpose.
- **A CodeQL alert is a defect in the pull request that raised it, and it
  is fixed there**: break the reported path at its source rather than
  policing the sink, or argue in the commit body why the path cannot be
  taken. The one exception is the alert `.github/setup-gate/README.md`,
  *What it does not claim*, names: its path is taken on purpose.

## What counts as a finding

**Two statements that cannot both be true**, or one untrue of the system;
never style taste. Prefer, beside the kinds this target's own surface
produces (`docs/harness-local.md` *Review examples*):

1. **Incomplete reconciliation**: a rule or fix this change states that
   the corpus still violates in the same change set.
2. **A file outside the declared touch set**, resolved by a narrower
   diff, or, for a fix the pull request needs in a file its class admits,
   by a Touch set row widened with the file's `(added: why)` reason; never
   by a different class, which is final once the pull request is open
   (`.claude/commands/pr.md`, *The class and the touch set*). Where the
   target has no contract, or its locality check prints nothing or cannot
   run, say so and skip; never infer a class.

Never raise a statement that is incomplete but true, the style guide's
tabulated house styles, a stale restatement this branch left untouched
where the owner site is already correct, or a request that a true comment
keeping the guide's *Comments* rules be reworded, completed or expanded.

## CI

- **A check state is read after the current head's run settles.** `gh pr
  checks <n>` answers for the instant it ran, so a summary built on a
  pending listing claims a state nobody has seen. Wait with
  `pr-checks.sh <n> --watch`, which also settles a check GitHub left
  unfinished, as one background task (`.harness/agent-rules.md`,
  *Subagents, review rounds and plans*) and report what it settled to,
  naming the failing check. `/ship`'s own wait, `--rerun` in place of
  `--watch`, also reruns what the runner or the network failed, twice a
  head (`docs/commands/ship.md`, *Step 6: the runner*).
- **A red check is fixed at once**, in its own commit, before anything
  else resumes — waiting on a review included. Fix the gate to match the
  failure only when the gate is what is wrong, and say which direction was
  taken. A red found while waiting on something else is found early, not
  at the merge. `/ship` step 6, which merges, fixes only a gate that judges
  the pull request's own text or added lines, and stops on any other red, a
  sync's one rebase aside, for a session to fix (`docs/commands/ship.md`,
  *Step 6: the gates*).
  A check the pull request touched none of is `main`'s, below.
- **A red `main` is reverted first and fixed forward second.** The next
  pull request to land reverts the one that turned `main` red, by
  `git-revert-pr.sh <n>`; the fix forward is a pull request of its own
  after it. A red run that a rerun turns green is a flake: it is a comment
  on the flaky tests tracker, but for a green `main-red-retry.yml` closes on
  (below), which is recorded on the issue it closes; an issue filed for the
  red `main` closes on that green run. That open issue, titled `main is red` or
  `main is red: <workflow>` and labelled `bug`, is the signal: `/ship` step 6
  reads it with `main-red-open.sh` and stops as on a red check, or, dispatched,
  hands the group back to wait for the close, but for a run
  started as `/ship #<n>` to answer it. While it is open `/dispatch`'s `wake`
  names only a group whose one issue it is, the fix a night may launch, and its
  sync launches refuse (`docs/commands/dispatch.md`, *A red main*).
  An issue that opens by saying there is no commit to revert, since no runner
  took any red job, is answered otherwise: the runner is brought back and the
  failed jobs are rerun. The recorder writes that line,
  `.github/main-red/record.sh`, where the target's main-red job runs it; run
  with `--beside`, it says so in a comment, for a red run an issue already
  open only takes a comment on.
- **A red `main` is tried again by a workflow, never by a night.** While the
  issue of a red push run is open, `main-red-retry.yml` reruns the failed jobs
  of that workflow's newest push run, on the same commit, 15, 30 and 60 minutes
  after the attempt before ended, writes each try on the issue before it starts,
  and closes the issue with its `Cause:` line on a try that is green. Where the
  target's main-red job hears later attempts and closes the issue inside the
  run, that close comes first and its words are the ones recorded. The issue of
  a `schedule` or `workflow_dispatch` run has the same tries, of that event's
  newest run, only where the steps GitHub records show that the runner or the
  network alone made it red (`docs/commands/ship.md`, *Step 6: the runner*): a
  test that failed there is never retried. It waits while another run of the
  workflow goes, and leaves a dispatched run that a newer commit's run followed.
  Where each red job is green at the same commit in another run, the retry says
  so on the issue and labels it `agent-skip`, so no night launches a fix or a
  revert for it, until a run of another event is red. The retry leaves a green
  try's close to the owner while a run of another event of that workflow is red,
  or a `Red again` comment on the issue names one. An issue the retry closed
  before and a person reopened is theirs to close, after a green try too. A
  green try of a run other than the issue's own, or beside a red of a later
  one, closes only where that green, or the event's newest, answers for the
  other reds as a newer green push run must, below; else the retry comments
  `Left open:`. It closes a push
  run's issue on a newer green push run too, with no try, where GitHub's record
  shows all of this: in every attempt of each push run red since, the runner or
  the network alone made each job red, by the same rule; the newer commit
  contains theirs;
  and no job of the newer run is red and each job that was red is green there,
  not skipped, with every step it left red or did not reach in success there: a
  job passes too with its publish skipped by a path filter. A step past the
  red one that is skipped on every run counts as not reached, so it leaves the
  close to a person. So does a job the red run skipped because one it needs, by
  the workflow file at that commit, was red, unless it is in success in the
  newer run or the green push runs show it skipped on every push. A test that
  failed in any of them is never closed so, nor is an issue the retry closed or
  left before. Three tries an issue are all
  there are, so a red that stays is not hidden: the rerun and the close are then
  the owner's, as they are for any other green no try made. A session reruns no
  run of `main` on a night, since a second caller would spend the same tries
  faster and a grant to rerun is one to hide a red with. The issue is answered
  meanwhile as above, its fix launched without waiting for a try. A green try is
  recorded on the issue it closes, not on the flaky tests tracker. A private
  target has the tries only where `CI_RUNS_ON` names a runner of its own. There
  each start takes one look and does not wait, so a try comes with a run of
  `main` that ends once it is due, with the schedule, which GitHub can start
  hours late, or when the harness's conductor, while one runs, dispatches the
  workflow because `retry.sh --due` says a try is due.
  The dispatch takes no input, so it adds no try and chooses no run.
- **A red `main` closes on its cause, and a cause that recurs is removed.**
  Each `main is red` filing is a record on the open `Red main tracker`
  issue, where the target's main-red job keeps one. Whoever closes it states
  the cause in one line: the test, gate, dependency, runner or flake that
  turned `main` red, at the commit on `main` that brought it, or the red
  run's head where none did. A pull request closing it carries that line
  as its `| Cause |` row, which `closure-gate` refuses it without
  (`.github/closure-gate/README.md`, *A red main's cause*); a close by hand
  carries it as a `Cause:` line in its closing comment, and the retry's close
  names the job and step that were red, having no cause to count: a cause it
  closed on is counted by whoever next states one. Each record names
  its issue, whose closing pull request or comment keeps the cause, so
  whoever states one reads the causes of the tracker's earlier records,
  and a cause found twice within seven days, or three times in all, is a
  `bug` issue of its own, `medium` at least, titled `A red main's cause
  recurs: <the cause>`, whose work is to remove it, as a recurring flake is,
  and which a night launches ahead of its other work
  (`docs/commands/dispatch.md`, *A recurring cause*). A record's `Recurs`
  section names each failed test its recorder counted, and the `A red
  main's cause recurs` issue it filed or commented on for it: whoever
  states a cause files nothing more for a test listed there so, and counts
  and files every other cause.
- **What turned `main` red before is run at merge time.** Where a target
  keeps a `main-red-guard` workflow, `/ship` step 6 starts it once on the
  reviewed head, and it runs on the merge ref at least what `main`'s push
  runs and the pull request's own run skipped, and the check of each
  recurring cause whose paths the pull request touches. A recurring
  cause's issue adds its check there where it has one (a test, a gate, a
  grep) and retires it once the cause is gone (`docs/commands/ship.md`,
  *Step 6: the guard*).
- **A check red on a pull request that touched none of it belongs to
  `main`**, whether or not `main` ran red: a fix can land before `main` runs
  again, and `closure-gate`, `comment-gate`, `commit-gate`,
  `duplication-gate`, `harness-drift` and `list-shape-gate` run on
  `pull_request` alone, so `main` never runs them.
  *None of it* means a fault outside what the pull request changed, so a
  gate's refusal of its own commits, body or added lines is its own to fix.
  A rerun comes first, and one that turns green is a flake, as above. Failing
  that, it waits for the revert or the fix, each a pull request of its own,
  and is not changed to make it pass. A rerun would then still read the old
  merge, since a `pull_request` run is pinned to the merge it started on, so
  it is updated through `git-rebase-onto-main.sh`, an update no conflict asked
  for.
- **Auto-merge waits on `main`'s required checks and nothing else**: not on
  the review, not on an open issue for a red `main`, and not on a branch
  being up to date. So a pull request is set to auto-merge only once its
  review has ended and no such issue is open. When one opens, whoever answers
  it, by a revert or by a comment on the flaky tests tracker, also has
  auto-merge turned off on every pull request that has it, since it would
  otherwise land through the issue. Nothing automates that, as nothing
  automates the revert, so whoever answers it runs
  `gh pr merge <n> --disable-auto` on each. `/ship` does not set it
  (`/ship` step 6).

## Tests and gates

- **A guard's test asserts the distinguishing evidence** — the refusal's
  message, or the protected state unchanged — never the exit code alone:
  exit codes are a small vocabulary and guards are layered, so a deleted
  check with a green exit-code test is the shape that lets a defect land.
  A structural assertion reads code lines, never the raw file.
- **A new guard's test is proven by mutation**: delete the guard in a
  scratch copy and re-run; a test that stays green establishes nothing.
  For a text or regex guard, mutate with two or three paraphrases a person
  would plausibly write, not the original sentence put back, and check
  the guard passes on the correct tree first. A fixture asserts its own
  premise.
- **A verification's input is derived from the real artefact** — walk the
  checkout, ask git — never written down from what is expected, and the
  code under test runs against a tree nobody in the session constructed.
  Name the items rather than count them.
- **Run the touched suites before each commit**: the suites whose text
  names a path the change touches. The full suite is CI's, and a green CI
  run is the full-suite evidence; say so rather than claim a local run.
  Between review rounds a fix runs only what it reaches, and no round waits
  for the checks (`docs/commands/ship.md`, *Between rounds*).
  A change to line endings or subprocess handling carries a
  Windows-shaped case in its own suite.
- **A test that puts an executable on `PATH` writes both forms**: a
  `<name>.cmd` and a `#!/bin/sh` `<name>` made executable, or CI's Linux
  runner finds the real one.
- **A polling loop in a command has a limit and looks at what it waits
  for.** It counts its passes or runs under a `timeout`, and each pass
  checks that the thing waited on is still alive, leaving with an error
  when it is not: `until docker exec … await_startup; do sleep 2; done` on
  a container that had died after three seconds stood 23 minutes
  (blueprint-harness#954). A dispatched executor's hung command is ended
  by `run` (`docs/commands/dispatch.md`, *A hung command*), but that is
  the net, not the limit.
- **A fix to a script under `.claude/` lands with the case in its suite
  that failed before it**, and a script with no suite gets one before its
  second fix: a fix no case pins is one the next pull request makes again.

## Issues and the task list

- **The issue vocabulary**: kind is `security`, `bug`, `test-gap`,
  `enhancement` or `documentation`; area is the tree a finding is in, one
  to a finding — `harness` for anything under `.claude/`, its prose
  included, `documentation` for prose and samples elsewhere, `code` for the
  rest — with `test` beside `harness` or `code` for a test suite.
  `gh-issue-hand.sh` and `gh-issue-sweep.sh` take the area as their third
  argument and `gh-issue-mutation.sh` as its second; a label
  outside its set, `tracking`, `paused` or `flaky`, is added by
  `gh issue edit` after filing. A severity in the body and the label both
  say it. `documentation` is an issue's kind only on one that carries no
  other.
- **A low finding is fixed in place when its fix stays inside the pull
  request's touch set**, whatever its size, and otherwise is a checklist
  item on the repository's one open `Low findings batch`, labelled `bug`
  and `low`: its `file:line`, the pull request that left it, how it was
  found and the fix, put there by `gh-issue-batch.sh`, which files the
  batch when none is open and refuses a second item for one file and line.
  The work that drains it ticks each item, one it cannot fix with the number
  of the issue it filed for it, and the last tick closes the batch
  (`docs/commands/ship.md`, *Draining the low findings batch*).
  Batch issues titled `Low findings left by #<n>: …` already open are
  drained as they are, not merged into the batch; a `nit` is not filed
  (`docs/commands/ship.md`, *Step 5: the local review*).
- **Tests that stop at one limit under load are one issue.** Tests that fail
  only on a loaded machine, each at the same limit, such as the test
  runner's default timeout, are taken to share one cause, the load: the
  first one to recur opens one issue for the repository, which names the
  limit, and each later test at that limit is a line on it, not an issue. A
  test with a cause of its own keeps its own issue: one that races a
  deadline it sets itself, one that fails well inside the limit, or one
  whose lost time was measured and is its own work. No test is skipped,
  retried or loosened in what it asserts to answer either. The issue a red
  `main`'s recorder files for a test it counted is by test, whatever the
  limit, and stands (*CI*, above).
- **Nothing published in a public repository names a private target**: no
  issue, comment, batch item, recorded decision, pull request title or
  description, branch name or commit message holds its repository or a word
  its `.harness/config.json` lists under `own_words`, inside a compound
  identifier or in the plural either; write `a private target` in its place.
  GitHub keeps every earlier text, so a later edit hides nothing.
  `gh-issue-create.sh`, `gh-issue-harness.sh`, `gh-issue-sibling.sh` and
  `gh-issue-batch.sh` refuse such a text with exit 5 before anything is
  published, `gh-pr-create.sh` and `gh-pr-body.sh` with
  4, `commit-form.sh` with 1, `git-reword-pr.sh` with 9 and
  `issue_decisions.py` with 2, taking the
  private targets, by each repository's visibility, from this checkout's
  config and from the owner's list, `.private/harness-targets.json` beside
  the main checkout. The harness names
  no private target in its own files, so its checkout publishes nothing where
  that list is missing; a target's knows itself alone there. So a text goes
  through them, never a raw `gh issue create`, `gh issue comment` or `gh pr
  create`, and a commit is judged by `commit-form.sh` before its push.
- **A defect is filed once, in the repository whose code it is.** For a
  sibling's, `gh-issue-sibling.sh <repo> <kind> <severity> <area> <file>
  '<symbol>'` files it there, `<repo>` being one the harness lists as a
  sibling and `<file>` a path from its root, or comments on the owner's open
  issue there that names both. A private target is in reach of another
  private one alone. No second issue is filed at home unless work is left
  there; that one's body says `Depends on <owner>/<repo>#<n>`, and it is not
  the owner's to answer. A `low` of the harness's is an item on its batch
  instead (`gh-issue-batch.sh harness`), and one of any other sibling's is an
  issue there, since no helper reaches that sibling's batch
  (`docs/commands/ship.md`, *A sibling's defect is filed in the sibling*).
- **An issue's comments are read before it is judged unblocked**: the
  owner records live measurements that block an issue as comments.
- **A comment or review feed is read whole, never cut with `head` or
  `tail`.** One body runs to kilobytes, so a cut lands inside the first
  and ends mid-prose, which reads as complete: a pull request at a clean
  second round was once reported as owing its first. A REST read also
  stops at 30 items, and under `--paginate` a `--jq` filter runs once per
  page, so `.[-1]` there is not the newest nor `length` the count: write
  the whole feed, `gh api --paginate`, to a file, and take the newest or
  the count from that file.
- **The task list** is where `.harness/agent-rules.md`, *Working in a
  target*, puts it, and `docs/harness/task-list.md` owns its shape, where
  each row sits and the call each event takes. **No session edits it by
  hand**: every write is one `dispatch_board.py tasks` call, made in the
  same act as the event — work starts, a pull request opens, merges or
  closes, an issue is filed, closed, reopened, paused or unpaused, labelled
  or unlabelled `tracking`, work is abandoned. A filing helper places the
  row it files and `issue_decisions.py` moves the row it closes or
  unblocks, so their callers add nothing; an *In progress* row is left to
  the `tasks done` or `back` of the session holding it
  (`docs/harness/task-list.md`, *Where a row sits*). A sync pull request
  has no row.
  When in doubt, `tasks reconcile` re-derives the list from GitHub.
  `/dispatch` is the list's one writer from its step 0 to its report, and
  sends a hand-back or a stop back to its wave marked `OWNER`
  (`docs/commands/dispatch.md`, *One writer of the task list* and
  *Waking*); its executors write nothing, and a `/deps` night beside it
  writes only the `tasks done` or `back` of a repair already running when
  the run opened (`docs/commands/deps.md`, *Beside /dispatch*).

  Work that ends with its issue still open (a claim abandoned, a pull
  request closed unmerged, or one merged without closing its issue) stays
  *In progress* while a branch remains, which holds its paths and which
  `/dispatch` names to the owner, and otherwise goes back to its wave
  through `tasks back`. An issue a dispatched merge left open is the
  exception: its row ends through `tasks done --run`, and it returns through
  `tasks place --run` (`docs/commands/dispatch.md`, *Low batches*). A linked
  worktree on an issue's branch means another session is working it, unless
  its pull request merged or `/dispatch` sent it back: its row is
  *In progress*. A tag such as `#G1-826` names group `G1` and issue 826,
  `#B1-929+930` two issues worked as one change; read the group's rows and
  each issue, never grep for the tag.

## Hand-back scripts

Which work is handed to the owner as a script, and which is the session's to
decide and record, is `.harness/agent-rules.md`'s, *Deciding and handing over*.
A script's receipt has one shape everywhere, so a helper can read it rather than
a person:

- **`<script>.receipt`, beside the script**, rewritten on every run.
- **A `head <oid>` line**: `git rev-parse HEAD` in the checkout the script
  edits, read when it runs, so a receipt left over from another tip
  cannot answer for this one. A dispatched hand-back's is always the HEAD
  of the worktree holding the script, whatever the script edits: the
  resume compares it with the head the hand-back left there.
- **A last line of exactly `applied`, `failed` or `dry-run`**, and
  anything else above it: the files written, each anchor that missed.
  Two night-time scripts wrote `APPLIED to <path>` and per-file `written`
  lines, and no helper could tell either from a failure.
- **An edit tests whether it is already made before it tests an anchor**,
  so a rerun after any route to the same end writes `applied`: a script
  that checked its anchor first wrote `failed` once a corrected script had
  made its edit, and the group stayed held (blueprint-harness#1012). A
  script that writes a pull request's body hands it to `gh-pr-body.sh`,
  whose check of the Touch set's grammar a `gh api` write skips.
  `dispatch_board.py handoff` and `replace` refuse a script whose first
  test of an anchor, a line naming one beside `if`, `elif`, `while`,
  `assert`, `grep`, `unless` or `[[`, comments aside, comes before any line
  naming `already` beside one of those words or in the block such a line
  opens, by indentation or a shell's `then` and `fi`, the main guard's
  aside, so a docstring or a `print` outside such a block, naming none
  of them, counts for nothing; and one that edits a pull request's
  description, by `gh pr edit --body` or a `pulls/` write of `body=` in
  one call, its lines continued by `\` or a trailing comma or bracket and
  its argument list ended by the `]` closing it, a subscript's aside where
  at most one more is nested in it, as `argv[ix[0]]`, without naming
  `gh-pr-body.sh`. The script `result` writes for the owner's own commands
  is not read so.

**With a channel connected, the session runs its own script**
(`.harness/agent-rules.md`, *Deciding and handing over*). It writes it under
`artifacts/handoff/` and runs `bash artifacts/handoff/<script>` or `py -3.14
artifacts/handoff/<script>`. The base settings' `ask` rules cover those two
spellings, `py` with the version a move is leaving too, and the same under
`.claude/worktrees/<slug>/` from the main checkout, and nothing wider, so Claude Code prompts for each, under auto mode
too, where the classifier would otherwise decide it unasked; the Telegram
channel relays that prompt to the owner with Allow and Deny
(`claude/channel/permission`), where a `!` line could not be pasted. Allow is
the owner's approval, Deny the owner's no, and the receipt is read as for any
script. A session with no channel, a script that runs a command the managed
deny core denies or edits outside the checkout, which no prompt may approve,
and a run a guard or the classifier refuses keep the `!` line, the message
saying which. A headless session never runs one: its prompt has nobody to
answer it.

A `/ship --dispatched` executor writes its script under
`artifacts/handoff/` in its own worktree, since the dispatcher removes the
executor's temp directory when it exits, and describes the hand-back
beside it in `artifacts/handoff/resume.json`, written by
`dispatch_board.py handoff`, which names the receipt from the script; the
dispatcher's `tasks back` records it, and once the owner has run the
script a later `/dispatch` resumes the group in that worktree
(`docs/commands/dispatch.md`, *Resume*).

## Managed files

- **A managed file is changed in `blueprint-harness`**
  (`.harness/agent-rules.md`, *Working in a target*). A rule only one
  target needs goes in its `.harness/config.json`, whose pull request
  carries the re-rendered `.claude/settings.json` and manifest.
- **A payload edit can trip a target-local test the harness never runs**,
  such as a ceiling a target holds on a command's bytes: measure a grown
  file against it before the harness pull request.
- **A sync pull request is merged from its own branch**:
  `gh-pr-merge.sh` binds to the branch checked out, so `/ship sync #<n>`
  merges from a worktree on it (`/ship`, *A sync pull request is reviewed
  once, for this target*) and removes it afterwards.
  The target merges by rebase, so a merged tip is checked against the
  pull request's `headRefOid`, never with `merge-base --is-ancestor`.
