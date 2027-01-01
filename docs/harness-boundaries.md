# Harness boundaries

## Index

**Read the section you need, not the file.** `Grep -n "^## <title>"` gives
its first line.

| Section | What it covers |
|---|---|
| Purpose and provenance of this file | Why the section left backend's CLAUDE.md, the four edits made in the move, and the three passages since moved to backend's residuals. |
| Edit denies and agent self-protection | Edit-only file rules, the git directory as the one tree still denied, the trees lifted on 2026-12-06 and the residual accepted with them, the read-only agent profiles, and the index wrapper's whitelist. |
| What bounds a session now | The three layers outside every repository that a session cannot change — the managed deny core, a token with no Administration permission and `main`'s ruleset — with the rescue hook beside them, and what they leave. |
| Index refresh and worktree seeding | The PostToolUse refresh hook, seeding worktree indexes, carrying MCP approval into forks, and the SessionStart refresh. |
| Index hint hooks and hook wiring | Query, search and MCP-root hooks, MCP_TIMEOUT, and why each hook starts in Claude Code's own shell and no second one. |
| Settings self-lock and permission root | The self-lock that held while settings.json denied itself, the lag of a deny added or lifted, and how EnterWorktree moves rules. |
| Grant semantics | allowed-tools as auto-approval rather than whitelist, and a deny as the only refusal; where the external reviewers' machinery went. |
| Prefix grants and wildcard denies | Table of over-wide git grants, the reset-grant lesson, mid-pattern deny wildcards, the quoting bypass and the helper grants' gap. |
| The guards' threat model | What the guard hooks are written against, why a false refusal is now the costlier error, which guard findings are filed, and which are recorded as out of scope. |
| Paths on another machine | Why no hook opens a share or device path a proposed call names before the prompt, what each one does with it instead, and the places that stay the session's own. |
| The guard launcher | run-guard.sh starting the three guards and the rescue hook on any host's Python 3.12 or newer, exit 2 on every failure, `onFailure` refusing where a guard gave no verdict, one interpreter for an event's guards, the mark that skips the probe, run-guard.py's proof, pick-python.sh holding the same rule for every other launcher, and the residuals. |
| Destructive classes | One table of what the harness refuses, the layer that refuses each, and the test that holds the table to the deny list and the hooks. |
| The rescue hook | rescue-snapshot.py saving what a destructive git command would lose as a refs/rescue ref, failing closed on the snapshot alone, its retention, git-rescue.sh, and what still refuses. |
| Git argv guard hook | How guard-git-argv.py resolves the executed argv, its successive bypasses, git -c and stated residuals, and the wait over a subagent's files it refuses. |
| The ext transport and pinned grants | Why ext:: cannot be written as a rule, hook coverage, and fetch and pull grant pinning. |
| Grant inventory and push helpers | Frontmatter grants, the numbered inventory, /ship's closed entries, sweep helpers, the lease-bound force-push helpers, the description helper, the branch-drop and sync-head helpers, the sync-PR reader and the review brief's check. |
| Pull request reads and the locality verdict | Fixed-field PR helpers, the gh allow-list gate, #150, and pr-locality.sh's contract. |
| GitHub's hourly limit | Where the one limit all sessions share is read without a request, the exit and the line of a refusal by it, what slows before it is spent, and the log of who asked. |
| Sweep push denies and chained commands | Push denies in the sweeps, and why a command /ship runs before it pushes never denies push. |
| Output deny and shell-expansion residuals | The --output entry closed by the hook and lifted for a path judgement, expansion readings, locale quotes, process substitution, crashes and pipes. |
| Agent-type and push entries | Agent-type deny enumeration and the inverted push check. |
| The edit-target guard | The symbolic-link premise and guard-edit-target.py refusing spelling mismatches. |
| Dependency manifests | Why the content rule on package.json and Directory.Packages.props went with the denies it narrowed, and what a config's `manifests` key does now. |
| Edit guard path resolution | Link anchors, case folding, checkout-root anchors, UNC and device prefixes, and short-name aliases. |
| Normalisation, residuals and the sweeps | Unicode and per-directory traits, the deny matcher's case folding, the .. admission, out-of-tree residual, how the sweeps share worktrees, and their slice lists and ref. |
| The sed line-ending guard | guard-sed-crlf.py refusing `sed -i` on a tracked CRLF file: what it reads, what a crafted path makes it run, where it fails open, and its residuals. |
| Headless dispatched sessions | Unattended `claude -p` executors, what holds them, why no grant was added, and the night's residuals: a refusal read in the morning, and the weekly stop. |
| The suite's shard runner | shard-harness-suite.py dealing the `.claude/scripts` classes to parallel workers, what it may never stop placing, its tables, its one-run-per-user lock, the heavy-work lock a run on eight workers holds, the bound on a class, its `--selective` run and the bound on it, the green run a later one rests on, its `--slice` parts and the time each run records. |
| The suites in a WSL distribution | suite_side.py bringing a worktree to the distribution a Windows machine names and proving the copy, which tests stay on Windows and how they are found, what crosses, the one bound over both sides, the setup a person starts, and what is left open. |
| The harness legs decision | harness-legs.py deciding whether a target's Windows and macOS legs test a pull request, what reaches them, why only a cleanly read merge commit may skip, and the one exception, a leg `main` has already proved. |
| Managed files | Which paths blueprint-harness owns and where they are changed, the `local` paths a repository keeps, the drift gate that holds them, and the gates' accepted accident-only scope. |

## Purpose and provenance of this file

**What the agent harness grants this repository's commands, what it refuses
them, and every place a grant is wider than the operation it was added for.**
This was the *What cuts across them* section of backend's `CLAUDE.md` until
it reached 582 lines. It is load-bearing whenever you touch `.claude/` — a
command's frontmatter, a helper script, `settings.json`, a hook, a subagent
profile — and inert for every other kind of change, which is what earns it a
file rather than a permanent seat in every session's context.

**The content is verbatim in its arguments**, on
backend's PR decision log's terms and for its reason: a summary
of an argument is how a rule gets "corrected" back. Four edits were made on the
way out, and naming them is cheaper than a claim that does not survive a grep.
The `### What cuts across them` heading became this file's title. One paragraph
arrived from the *The commands* section of that `CLAUDE.md` — the one recording
that #150's suppression clause moved three grants along before it stuck —
because its subject is a grant and not a command; its opening was rebased from
"That last clause", which pointed at a paragraph that did not travel with it.
And **two self-references** were rebased the same way: the grant inventory's
count of rotted totals said "in this file" of `CLAUDE.md` and named two siblings
that now live in two other files, and the sandbox residual said the commands
cite "this file" — true while it sat in `CLAUDE.md`, and a contradiction of the
paragraph below the moment it moved. Not one argument was shortened, and no
paragraph was dropped. Three were later moved out when the file became the
harness's, because only backend's own commands make them true: the callout
on what backend's link and blueprint checks read, the paragraph on its
mutation sweep, and the ninth entry's argument on a build tool's grants,
which that entry now summarises and hands over. They are backend's
residuals now.

**The second of those was found by review rather than by the move**, which is
worth recording where the edits are listed: a self-reference that stays *true
of its old home* reads correctly in isolation and only contradicts something
two screens away. Grep for "this file" after extracting prose, not just for
links.

**No headings were introduced.** The section is one long run of bold-led
paragraphs and it stays that way — inventing headings would mean deciding where
the topic boundaries are, which is an edit to the argument wearing a
navigation aid's clothes. Grep the bold lead-ins; they are the index.

**`/ship` and both sweeps cite this file for the harness's boundaries and their
residuals.** **A new residual is stated here**, and `CLAUDE.md` carries the
pointer rather than a second copy.

> **A grant is not a whitelist, and that is the trap under everything below.**
> If you read one paragraph here, read the one beginning *A grant is not a
> whitelist* — `allowed-tools` is an auto-approval list, so omitting a tool from
> a command's frontmatter withholds nothing. Refusing a capability takes a
> **deny**.

---

## Edit denies and agent self-protection

**File permission rules take `Edit(...)`, never `Write(...)`.** `Edit(path)`
covers every file-editing tool, `Write` included; a `Write(path)` rule matches
nothing and Claude Code **refuses to start** until it is removed:

```
Permission deny rule (.claude\settings.json): Write(.remember/**) is not matched
by file permission checks — only Edit(path) rules are.
```

So `Edit(.git/**)` and `Edit(./.git/**)` are the whole of a tree's
protection, and the absence of a `Write` twin is correct rather than a gap.
This has been "fixed" twice by adding the twin back, and both times it broke
startup. **A reviewer who has not run the harness cannot see this; check a
permission claim against the harness before acting on it.**

**The base denies an `Edit` of the git directory, and nothing else.**
`Edit(.git/**)` and `Edit(.git)`, each with its `./` twin, keep an editing tool
off the object store, the refs and a worktree's `.git` file; the managed deny
core holds `.git/**` too (*What bounds a session now*), and the pair here is
what keeps *Destructive classes*' rows for it testable in a target.
`test_harness_denies.py` holds the base to exactly those four `Edit` rules.

**Every other tree the base denied was lifted on 2026-12-06, the owner's
decision**: `.remember/`, `.claude/scripts/`, `.claude/commands/`,
`.claude/agents/`, `.claude/hooks/`, `.claude/skills/`,
`.claude/settings.json`, `.claude/settings.local.json`, `.mcp.json`,
`.codeindexignore` and `/.harness/`, and with them every `Edit` deny a
target's own config added (admin's and frontend's build files, `tsconfig*`,
`*.config.*`, `.github/`, `.npmrc`, `AGENTS.md`, `CLAUDE.local.md`,
`node_modules/`, `obj/`, and admin's rules and output styles under
`.claude`). Of the 100 hand-back scripts written between 2026-11-22 and
that day, nearly all existed because one of those denies covered a tracked file,
and every such file reaches `main` only through a pull request with required
checks and is undone by a revert.

**The argument the denies rested on is accepted as a residual, not answered.**
The commands grant the helpers under `.claude/scripts/` by name, so a session
that rewrites one and then invokes it runs whatever it wrote under that
helper's prefix grant; a session can rewrite a hook, whose script runs at its
next call, or a command's frontmatter, or `.claude/settings.json`, whose
change applies at the next launch. What that program does runs with the
user's own rights, on this machine as well as in the checkout: the layers
outside the repository bound only what lands on `main` and the commands the
session itself issues, and the change is in the pull request's diff for the
review and CI to read (*What bounds a session now*).

**The read-only agents rest on their tool lists, not on any deny.**
`security-auditor`'s read-only guarantee is precisely its `Read, Grep, Glob`
tool list, as `/security-sweep` says outright: read-only there "is a property
of the agent's tool grant, not a word in its prompt". A session can edit a
profile now, and a round still runs under the profile registered when the
session launched.

**`branch-reviewer` rests on the same property.** It reads the diff the parent
wrote under `artifacts/review/`, inside the checkout, and returns JSON the
parent verifies before acting on any of it. Its reads stay in the checkout by
its prompt, not its tools — the sweeps' residual for the same tool set. The rest
is the parent's: it holds the shell the reviewer was denied, so a finding
written to steer an edit is caught by that verification or not at all.

**The residual is that the chain has no outside reader, and no grant expresses
it.** What reviews a branch before it merges is the same model family that
wrote it, with its own context and its own blind spots, and `/ship` merges
unattended. Nothing in the harness can close that: independence of judgement is
not a tool grant. It is accepted, the external reviewers being archived (*Grant
semantics* says where they are held; blueprint-frontend recorded the decision
in its #117), and the control is procedural and stated: a full pass, a recheck
of every fix with a full pass again after a `bug`-severity or large one, a
seventh-round ceiling whose open findings are filed as issues rather than
dropped, and CI, which judges the branch by rules the model did not choose. It
is recorded because a reader who learns only that the reviewer is read-only has
been told the safe half. Restoring an outside reader starts from
`archive/external-reviewers`.

**`check-auditor` rests on it too.** `/ship` step 2 dispatches the audit
passes a target's *Ship checks* names under it rather than as
`general-purpose` agents told to edit nothing, since the command whose
frontmatter denies the audited trees never loads when it is dispatched
(blueprint-backend#1786). The passes read the branch under review, and the
residual is `branch-reviewer`'s: the parent holds the edit, and step 5's
verification is what catches a finding written to steer it
([`docs/commands/ship.md`](commands/ship.md), *Step 2: checks*).

**`team-peer` rests on it too, over a wider input.** `/team`'s peers hold
the same three tools and read a board other peers wrote, so a line planted
in the code can reach a second peer as a claim. The residual is that
`team_board.py` checks only that a claim's evidence exists, never that it
supports the claim; the owner's decision at the end, made with the shell
the peers were denied, is the only check of that
([`docs/commands/team.md`](commands/team.md)).

**No harness command denies the user's memory, output styles or `CLAUDE.md`
any more.** A target's own commands may keep the denies, as
blueprint-backend's local writing commands do, under that target's suite;
this paragraph is about the commands the harness ships. `/ship`, `/pr`,
`/style-pass`, `/dispatch` and `/team` held
`Edit(~/.claude/projects/**)`, `Edit(~/.claude/output-styles/**)` and
`Edit(~/.claude/CLAUDE.md)` in `disallowed-tools`, against a branch diff
planting a standing instruction for later sessions; they went with the rest on
2026-12-06. Such a deny lasted only the turn that loaded its command (*A
boundary an agent must keep across turns*), so it never covered `/ship` after a
background wake or a later round of `/dispatch` or `/team`, and it stopped the
session saving a memory of its own in that turn. **The git guard still refuses
a redirect and a writing verb under either directory, in every turn**, but for
a memory file named whole (*The edit-target guard*), and an editing tool's
write there, a memory save under `projects/` and a visible edit elsewhere, is
admitted as it always was outside those turns.

**The index skill's prefix grants match the typed string, and no hook reads
the rest of the line any more.**
`Bash(bash .claude/skills/codebase-index/scripts/cbx search:*)` approves the
line, and the shell still runs a `$(…)` on it. The argv guard that refused
substitutions, chains and redirections there went on 2026-12-06: it refused
231 index lines in the fortnight before, each a retry, and stopped nothing
the layers outside the repository do not bound (*What bounds a session now*,
*The guards' threat model*). The `cbx` wrapper keeps its half — the
whitelist that refuses `graph`, `clean`, `init` and `watch`, and
`CBX_NO_SKILL_AUTO_UPDATE=1`.
`cbx.ps1` runs in its caller's process, so the two variables it sets
(`CBX_NO_SKILL_AUTO_UPDATE` and `PYTHONSAFEPATH`) are put back in a `finally`,
and the one `exit` after it is the only way out: left set, `PYTHONSAFEPATH`
takes the script's directory off `sys.path` for every later `python` the
session starts. `test_cbx.py` runs it with `&`, in a session that reports its
environment afterwards, and skips where PowerShell is not installed.

**`CBX_NO_SKILL_AUTO_UPDATE=1` is also in `.claude/settings.json`'s `env`,
because the wrapper is not the only way the CLI runs.** A bare
`codebase-index` call from a checkout, which no hook refuses, replaced
the tracked skill with the package's stock copy, measured on 2026-10-06:
seven files, the wrappers' `-P` and `PYTHONSAFEPATH` among what went. The
`env` block reaches every command a session runs **when the session applies
it**, and a cloud session's shell on 2026-10-08 did not have it: one
`codebase-index --help` there rewrote the same seven files and widened the
skill's grants to `Bash(cbx *)` (backend's token-usage log, 2026-10-08). So a
run outside the wrapper and the hooks sets the variable itself.

## What bounds a session now

**Three layers sit outside every repository, and no session can change any of
them**, though the managed deny core binds only the commands the session
issues, and the token and the ruleset only what reaches the server. They are
what the `Edit` denies were lifted against (*Edit denies and agent
self-protection*), and they were put in place by the owner before the lift:

- **The managed deny core.** Claude Code's managed settings file
  (`managed-settings.json` in the machine-wide directory Claude Code reads it
  from) holds the denies no user, project or local scope can lift: `.git/**`,
  `~/.claude/settings.json`, the backup folders, `gh repo delete`, `edit`,
  `archive` and `rename`, `gh secret`, `gh auth` writes, `git credential`,
  pushes to `main` and `schtasks`. A session can rewrite a project's settings
  and its hooks; it cannot rewrite these.
- **A token with no Administration permission.** `gh` and git use one
  fine-grained token that cannot change a repository setting or a ruleset, so
  no helper a session rewrites can widen what lands on `main`.
- **`main`'s ruleset.** A change reaches `main` only through a pull request
  whose required checks pass, by rebase, and the server refuses a direct push,
  a force push and a deletion of `main` whoever asks (*Destructive classes*,
  its `ruleset` rows).

**Beside them the rescue hook makes the local half recoverable**: what a
destructive git command would lose from a checkout is saved first as a
`refs/rescue/*` ref (*The rescue hook*), and a weekly bundle of every
repository and its issues is kept off the machine.

**What they leave is the session's own workspace and the pull request.** A
session can still rewrite a helper, a hook or its settings and act through
them inside its checkout, and can still open a pull request whose diff does
that to every later session once it merges. The first runs with the user's
own rights: the managed deny core binds the commands the session issues, not
what a script it rewrote does once a granted command runs it, so its reach
beyond the checkout, the home directory, the machine and `gh` under the token,
is bounded only by the token and the ruleset on the server, and only the
checkout's half is undone by the rescue refs or a fresh checkout. That is the
lift's residual, accepted on 2026-12-06. The second is read by the review loop
and CI before it merges, and undone by a revert. Whether the
review catches a change built to pass it is the residual *Edit denies and agent
self-protection* states for the in-house review.

**Two of those changes act before the review reads them.** A pull request that
edits a workflow under `.github/` is checked by the workflow as it edits it, so
a required check can report green for a job the branch emptied; the ruleset
names the check, not what it runs. And a file a granted check script reads on
this machine, a target's package registry setting, a build import or a test
config, runs the session's own edit at its next local run, before any pull
request exists. Both are the owner's decision of 2026-12-06 and are accepted:
the first is read in the diff the review loop is handed, and the second is
the residual above: it runs with the user's own rights, and what it does
outside the checkout no rescue ref restores.

## Index refresh and worktree seeding

**`PostToolUse` runs `.claude/hooks/refresh-index.py` after every edit and
every shell call**, over the checkout the **edited path** belongs to, resolved
before it is walked. `cwd` answers when the event names no file,
`CLAUDE_PROJECT_DIR` when it names neither, and the working directory last,
and they differ exactly when it matters: an edit is admitted against the
session's tree or the one it forked from, so only the file's own path says
which of them changed. The hook spawns the CLI detached, discards both streams
and always returns 0: it runs on every call, so it may not make one wait, and
an index that cannot refresh is not a reason to fail the call that provoked
it. The exit status is what it does keep, with a record of an update ended at
its limit, below, and a request whose update
failed goes back rather than counting as served: contention is what fails
here, the streams that would have said so are gone, and the loser may be the
run carrying the newest edit. A marker the worker cannot remove, a directory
in its place or a file Windows has open, is not an absent one: read as absent,
the worker took the lock and looked again for ever. It lets go of the lock,
waits briefly and tries a bounded number of times, then leaves the marker for
the next edit. The worker runs from the system temp directory,
outside every checkout, and only the CLI inside the checkout: Windows will not
delete a live process's working directory and `/ship` removes a worktree
moments after its last call, and Windows looks in the starting process's own
directory for a program named bare, so a checkout's parent, or for a worktree
a directory of the main checkout, would let a merged file stand in for the
CLI, which is started by the full path a PATH-only lookup found instead. The
CLI's own run still holds files in the checkout while it lasts, and the worker
holds the lock for that whole run, which is why `/ship`'s
`git-worktree-remove.sh` takes the lock before it removes. The lock covers a
worker and not the survivor its record names after a kill, which the helper
does not wait for: on Windows such a removal can leave part of the tree, and
the helper's exit 4 reports that. The worker is
started in a session of its own on POSIX, and on Windows with
`CREATE_NO_WINDOW` and a new process group, never `DETACHED_PROCESS`: a worker
started with that flag was measured to exit 0 without its child ever running,
and the hook discards every stream, so nothing said so while the index went
stale. `test_refresh_index.py` holds the set, because a run only passes on a
machine that tolerates the wrong one.

**The lock and the marker are the hook's own writes, so they live in the git
directory and not in the tree.** Each checkout has a pair under
`<git directory>/index-refresh/`, named for the checkout's device and inode so
that two spellings of one path share it. A branch can track a link at any
component of `.claude/cache/codebase-index/`, and `open` follows a link there
and truncates what it finds, so a state kept in the tree would be written
wherever the branch aimed it. Git tracks nothing under its own directory. The
directory is the one the hook file's own checkout reports, never the target's,
and where it, or the state directory in it, is itself a link there is no
state and so no refresh. Only those two names are looked at, so a link higher
up the path to the git directory is not seen. `git-worktree-remove.sh`
computes the same name from the worktree it removes, and
`test_git_worktree_remove.py` takes the hook's own for the lock it holds, so a
name that drifts in either fails there. It takes the name while the path still
stats and deletes the pair once the removal succeeded, because the inode a
later worktree is given would inherit the file and the pid in it; a file that
will not go does not change the helper's exit, and a worktree that never had a
pair is not given one.

**The hook refreshes a checkout of its own repository that holds an index,
and nothing else.** The repository is the one the hook file's own checkout
belongs to, compared by git directory, so a checkout of another repository,
or a submodule, that holds a cache directory is not this hook's to write
into. An index is a file past SQLite's 100-byte header: a cache directory
alone is not one, and an `update` there is a build, which the hook never
starts. An event that names a file the hook cannot place, a relative path
with no `cwd` or one the system cannot resolve, refreshes nothing, and is
never answered with the `cwd`, which names a tree the edit did not touch. The
worker is handed its root as an argument and runs for as long as edits keep
arriving, so it judges the root again at its entry and before every update.

**The lock is the worker's, and the indexer it starts is not.** A worker
killed mid-update frees the lock while the indexer goes on writing the cache,
and the next edit would start a second beside it. So the worker writes its own
pid into the lock file, through the handle that holds the lock, before it
starts the CLI, the CLI's once it exists, and nothing once the CLI is known to
be gone: reaped after a kill, not merely asked to end. A worker that takes the
lock and finds a live process recorded leaves the tree to it, and the marker
stays for the next edit. Whether a pid is live is asked of the system without
starting anything, `kill(pid, 0)` on POSIX and `OpenProcess` with the exit
code on Windows, where `os.kill` would end the process. Where it cannot be
told, the process counts as running: one skipped refresh, never two indexers.
The look is made before every attempt, a retry included, since an attempt
overwrites the record. The record is read with its age, the file's
modification time, so that a pid something else now holds cannot hold workers
off for ever: past 630 seconds, `REFRESH_TIMEOUT` plus `REAP_TIMEOUT`, a record
names nothing. A worker that finds its indexer outliving the kill writes the
record again, so the bound runs from that moment and not from the start of an
update that has already used it up. The cost is a residual: nothing kills the
orphan of a killed worker, so once its record is that old a worker may start an
update beside it.

**The worker makes two SQLite indexes before every update** (#1789), on
`symbols.parent_id` and `chunks.symbol_id`, under the refresh lock and each
where it is missing. `codebase-index` 2.0.0 clears both columns when a symbol
goes and indexes neither, so SQLite read both tables whole for each symbol a
changed file deleted, 60 of them took 36 s, and an update over many files never
ended. One made on an index that lacks the column, is busy or is no database is
left out, and the update runs all the same.

**An update ended at its limit, `REFRESH_TIMEOUT`'s 600 seconds, is told to a
session, once.** The streams are gone, so the worker leaves an `.ended` record
beside the lock, and the next tool call or session start in that checkout prints
it as context: the index is behind its files, and such an update is a defect to
file. The run that met the limit does not try that update again, which would
only end there a second time; the next edit does. An update that finishes takes
the record away, and `git-worktree-remove.sh` deletes it with the lock and the
marker.

**How many refreshes run at once over the machine is not bounded.** One runs per
checkout, and the edits made meanwhile share the next. With both indexes an
update of one changed file took 8.8 s of one thread, and six idle updates at
once 6.2 s of wall time against 4.3 s for one. Replaying a week, 24,871 calls in
423 checkouts, on a machine of 24 threads:

| Seconds a refresh | Mean at once while any runs | Three or more, of that time | Most |
|---|---|---|---|
| 5 | 1.13 | 1 % | 6 |
| 9 | 1.20 | 2 % | 7 |
| 21 | 1.39 | 7 % | 8 |

**The CLI is found on `PATH` alone, and the answer is a full path, so the
operating system searches nothing.** A `PATH` entry naming a checkout is the
bare name's hole by another route, so the lookup takes absolute entries only,
none of them the working directory, and no candidate inside this checkout or
the main checkout it was forked from, a link's target included. On Windows
only an `.exe` or a `.com` counts, never `PATHEXT`'s `.bat` or `.cmd`: those
run through `cmd.exe` in the checkout, which looks there first for every
command the script names, so a shim found safely would reopen the search this
closes. pip writes the console script as an `.exe`. The worker runs that
script, then, on Python 3.11 or later, the module through its own interpreter,
where `-P` keeps the checkout off the import path: `py -3.14 -m pip` is a
supported install that leaves the script in a directory that need not be on
`PATH`, so both `cbx` wrappers fall back the same way, and a pipx install has
no module this interpreter can import, so the script is not dropped for it.
`CBX_NO_SKILL_AUTO_UPDATE` keeps an unpinned package from rewriting the
tracked skill, and `-P` keeps a checkout's own `codebase_index.py` off the
import path. The hook sets `NoDefaultCurrentDirectoryInExePath` for everything
it starts, the worker and the CLI, and does not leave it to its launcher: the
CLI runs in the checkout, where a branch can plant a program that Windows
would otherwise find first for any name the CLI starts bare. Both `cbx`
wrappers set it too, for the CLI a session starts through them, and
`dispatch_run.py` sets it for each executor it starts in a worktree, whose
`claude.cmd` shim names `node` bare.

**Both shell tools are in the matcher, `Bash` and `PowerShell`, because
agents write through them more than through any edit tool** — a commit, a
pull, a rebase, a formatter, an edit script — and each left the index
describing the tree it replaced while it reported itself fresh. A shell call
names no file, so its `cwd` decides, and that field follows the shell into a
worktree. It is not gated on the command, which would
miss every helper and script: a call that wrote nothing costs one `update`
that changes nothing, 4 to 5.5 s of one thread on 4,800 files, detached and
behind the lock's coalescing. A commit changes no file, and that same `update`
is what moves the index's recorded HEAD.

**A linked worktree with no index is seeded from its main checkout's, and
nothing is ever built.** `.claude/cache/codebase-index/` is ignored, so every
`/branch` worktree starts without one, and the first query there used to run
a full `index` inside the agent's turn: 230 s here, where copying the main
checkout's `index.sqlite` took 0.4 s and the `update` after it 5 s. The
worker seeds under the refresh lock before it updates, through SQLite's
backup rather than a file copy, because the main checkout's index may be
mid-`update` and a copied file can tear. The copy is made beside the index
under a name for the worker's process and renamed in only once its header
says WAL, the mode the package's readers need, and the next seed, which holds
the same lock, removes the partial and the files SQLite opened beside it that
a killed worker left. Only `index.sqlite` crosses — the
main checkout's memory and configuration are its own state — and only from a
regular file at the main checkout's own index path. The worktree is told
from the files git writes, a `gitdir:` pointer whose `commondir` leads to a
`.git` directory, so a submodule and a bare repository are not worktrees. A
main checkout with no index leaves the worktree with none, and any other
checkout with no index is left alone, because unindexed is not stale.
`git-worktree-fork.sh` runs the new worktree's own hook once, because
`/branch` enters it mid-session, where no `SessionStart` fires.

**A checkout's `.git` is a claim it makes about itself, so the hook takes
only a checkout git made.** A directory whose `.git` file names one of this
repository's admin directories reports this repository's common directory
without git having made it, and its tree would be indexed with this
checkout's tooling. So a `.git` directory must be the repository's own, and a
`.git` file must be no link, have one name, and name an admin directory under
`<common>/worktrees/` whose `gitdir` names that file back. A hard link shares
the real file's inode and so its backlink, which is why a second name is
refused; while one exists the real worktree is refused too, a denial of
refresh by someone who can already write beside the repository rather than a
tree of theirs being indexed. The main checkout a worktree is seeded from is
judged the same way. A checkout named `secsweep-…`, in any case and as it
resolves through a link, is refused outright: both sweeps detach their
worktrees under that prefix, and the tree one holds is audit input.

**An index is opened only at rest, in WAL mode, and with no link on its
path.** A branch can force-track any file under
`.claude/cache/codebase-index/`, the first connection to a rollback-mode
database replays a `-journal` it finds beside it, and SQLite opens each
sidecar by name, so a link at one aims its write where the branch chose.
`index_openable` refuses a link at any component of the cache path, at the
database or at its `-wal`, `-shm` or `-journal`, a journal at all, and a
header that is not WAL; a root with no index, or one shorter than a header,
is admitted, since nothing in it can be replayed. It is asked of the target,
of the seed's source and target, before every update, and before and after a
compaction. A `-wal` is admitted: every open reader keeps one. The cost of a
refusal is a stale index, never a write.

**A seed lands only where git ignores the index path.** It leaves the main
checkout's indexed text at a path only `.gitignore` keeps out of a commit,
and a branch checked out in the worktree can drop that line, which would put
that text in front of an unscoped `/commit`. `git check-ignore` is asked
last, only where a seed could otherwise happen, so a checkout with no index
and nothing to seed it from costs no git call; it is asked once per root and
process, with `GIT_DIR` and its kin removed and a three-second git budget,
and a yes or a no git gave is kept; an answer
git did not give is a no, and is asked again later. Nothing is seeded over
anything already at the index path, a placeholder a branch tracks included.

**The worker compacts what it refreshed, because the package never does.**
Each `update` leaves full-text segments and free pages behind, and with
`auto_vacuum` off the file only grows. Past half the file in free pages, or
ten segment rows per chunk, a successful update is followed, under the same
lock, by FTS `optimize` and `VACUUM`, never in place: the index is read
through an immutable read-only connection, which takes no lock, reads no log
and replays no journal, copied into the state directory, compacted there on
a connection that distrusts the file's schema and has its triggers off, and
renamed over the index. Only a file whose tables are the package's shape is
touched. Nothing is done while a `-wal`, `-shm` or `-journal` exists, since a
log beside a replaced database is replayed into it; that, the file's size and
modification time are asked again just before the rename, and a statement or
a copy step past the update's timeout is interrupted. Every failure leaves the
index as it was. Two residuals stand: the state directory and the index must
share a volume, or every rename fails; and a connection that opens the index
between the last look and the rename would have its log replayed into the new
file.

**`cbx` asks the same judgement before it starts the CLI.** `gate.sh` runs
`gate-index.py`, which loads this hook and asks `index_openable` of the
working directory and of the checkout git puts it in; exit 3 is a refusal,
and no Python 3.12 or newer is exit 4 rather than a pass, since the CLI would
open an index nobody judged. The gate takes the interpreter by
`pick-python.sh`'s rule (*The guard launcher*), 3.12 or newer, and not
exactly 3.12: `gate-index.py` asks this hook's `index_openable`, which
`index-hook.sh` already runs on whatever interpreter that rule picks, and
uses nothing a newer release removes, so a pin would refuse on a 3.13-only
host the judgement its own refresh makes there (#723). The CLI fallback
takes the same rule with `codebase_index` importable. `cbx.ps1` runs the same
`gate-index.py` inside its `try`, under the first interpreter that rule
reaches, restated in PowerShell; the gate's exit becomes the
script's and the CLI starts only when none was set, so the one `exit` after
the `finally` still holds. `test_cbx.py`'s launcher stubs answer the gate's
`-I` call with the exit `CBX_STUB_GATE_EXIT` names; the bash wrapper's
stubs always pass it. The window between the
gate's look and the CLI's own open is the one every check here leaves.
The MCP route asks it too, per call: `index-mcp-root.py`, below, refuses
every `codebase-index` MCP tool over an index this judgement would not open.

**The approval of `.mcp.json`'s servers belongs to a directory, so the fork
carries it.** A session started in a worktree reads that worktree's own
`.claude/settings.local.json`, untracked and so absent, and `claude mcp list`
there reports `codebase-index` pending approval while every plugin server
connects; one that enters the worktree mid-session keeps the main checkout's
approval. The same keys in the tracked `.claude/settings.json` were measured
to leave the server pending, so of the project's two settings files only the
local one carries them. `git-worktree-fork.sh` writes the worktree a
`settings.local.json` holding one key, `enabledMcpjsonServers`, naming the
servers the main checkout approves and does not disable, with an
`enableAllProjectMcpServers` expanded to the servers `.mcp.json` defines at
the fork, and nothing else. The rest of that file is the main checkout's own
`permissions` rows, and copying it would widen every worktree by them; the
approve-all itself would approve servers defined after the fork. The helper
copies no `.mcp.json`: where a target gitignores it, the session finds the
main checkout's by walking up, because the helper forks only under
`.claude/worktrees/` and the worktree has none of its own; where a target
tracks it, so that every clone shares one server map, the worktree checks out
the branch's own. Two residuals stand. The helper writes
`settings.local.json`, which the session may edit itself since 2026-12-06,
and what it writes is one key read from the main checkout's, or, under an
approve-all, from `.mcp.json`, which the session may edit as well: a server
it defines there runs at the next session start, before any hook, which
*What bounds a session now* accepts as a residual of the lift. And the
approval names servers rather than definitions, so a `.mcp.json` that
reaches a worktree through
git is found before the main checkout's and approved under the same name
without a prompt: whatever `command`, `args` or `env` the branch gave a server
the approval names runs at session start, before any hook. Where the target
gitignores `.mcp.json` that takes a force-add past the ignore; the fork writes
nothing at a `settings.local.json` the branch already carries, a dangling link
included, and the locality gate refuses a pull request that leaves an ignored
path in the tree, so neither file reaches `main`, and a branch checked out
before its pull request is judged still can carry a `.mcp.json`. **A target
may track `.mcp.json`, and its residual is then the wider one**: any branch,
not only a force-add, carries its own server definitions under the by-name
approval, and the locality gate's ignored-path refusal does not reach a
tracked file. Such a target records it in its own `docs/harness-local.md`
*Residuals*, with whatever its locality gate refuses of a change to the file.

**`SessionStart` runs the same script, for the moves no tool call makes.** A
merge, a switch or a pull made outside the session rewrites the tree with no
tool event behind it, so a session opening onto one of those reads an index
describing the tree it replaced. The event names no file, which is what the
`cwd` fallback above is for, and the spawn is the same detached one, so a
session start waits for nothing. What is left to a query's stale report is a
tree that someone other than the agent moves mid-session, and that is the one
a person is present for.

## Index hint hooks and hook wiring

**`UserPromptSubmit` runs `.claude/hooks/index-query-hint.py`, because keeping
the index current never got it read.** The skill's `description` says to
query it, and from the transcripts no session here did after the day the
skill was tuned. A prompt that reads as a locate, explain, references, impact
or named-symbol question gets one line of `additionalContext`: the MCP tool
that asks it, or the skill and the route-table row for that question, and
the session-tag rule. Every other prompt gets nothing, and so does every
slash command but `/ship` and `/branch`, whose arguments are read as the task
they carry. **It names the skill and not only the command** because, but for
the four reads `/ship` grants for its own steps, the skill's `allowed-tools` is
the only grant for the `cbx` wrapper, and it holds only while the skill is
loaded; **it names the tool's full name** because
Claude Code lists an MCP tool by name only, and a session must load it with
ToolSearch before the first call, while Grep is always loaded. It reads only
the decoded `prompt` string, never the payload's paths, writes nothing,
spawns nothing and leaves with 0 whatever happened: exit 2 under this event
blocks the prompt and erases it, which is also why it is started the way the
paragraph on hook commands below says. `test_index_query_hint.py` holds
every command it emits to a row of the route table and a prefix the skill
approves. **The term in each command is single-quoted**, here, in the skill's
table and references, and in the search hint: inside double quotes bash still
runs a `$(…)`, a backtick or a `$VAR` the term carries, and a term copied from
a log or a branch's file can carry one, so `cbx refs "$(x)"` runs `x` and
`cbx refs "$event"` asks about nothing and says so to no one. A single quote
inside a term is written
`'\''`, and `test_index_query_hint.py` holds every `cbx` line of the skill's
markdown free of a double quote.

**`PreToolUse` runs `.claude/hooks/index-search-hint.py` before `Grep` and
both shell tools, because the prompt is not where the code questions are.**
A task prompt — `/ship` and an issue — asks none of them; they come up inside
the turn, where a prompt hook never runs, and from the transcripts not one of
the sessions here that searched code in the week to 2026-10-06 made a lookup.
A session's first search of the tree for a named symbol — the Grep tool, or a
recursive `grep`, an `rg` or a `git grep` whose pattern is an identifier or
an alternation of them — gets a hint once, while the session has asked the
index nothing, and the hint is the lookup that answers it: `find_refs` for
what uses each name and `find_symbol` for where it is defined. The search
itself runs, and so does every later one.

**It speaks once, beside the search, and refuses nothing.** The first
version spoke after the call, on the first search and every fifth, and in the
first `/ship` session that ran it the agent read both hints and grepped on,
ending with no lookup (#564). The second refused the first search, the one
form the agent cannot read past, and in the fortnight to 2026-12-06 that was
17 refused searches, each a retry; a false refusal is now the costlier error
(*The guards' threat model*). So the hint is the event's `additionalContext`:
the search runs, and the lookup that answers it better sits beside its
result. A symbol is an identifier that mixes cases or carries an underscore
and does not end in a lowercase extension; **anything else is text and gets
no hint**: a word in one case, `timeout` or `TODO`, a file
name with an extension, `CLAUDE.md` or `settings.json`, a message, a regular
expression or a phrase is a search for every occurrence, which grep lists
completely and a ranked top three does not, and so is a search confined to
`docs/` or to Markdown, of one file, or of a pipe.

**Once is a file, and the transcript says the rest.** The hint is recorded
by creating a file named after the session under the temporary directory,
which only one call can create, so a parallel batch gets it once and a session
whose file cannot be made gets none, since every later search would get it
too. On POSIX the file sits in a directory named for the user's id
and shut to others; one another user made first, one open to others, or a
link in its place is never written into, and counts as a file that cannot be
made. A lookup made by any route — an MCP tool or the CLI, through
either shell — means no hint at all, and the hook reads that from the
session's transcript, parsing a call's line only when it names the index
and a result's only when it answers a lookup, and stopping at the first
lookup that ran: on a 62 MB transcript the whole read took 0.1 s. A call a
hook refused, or a tool's error, asked the index nothing and is not a
lookup; a shell command naming the CLI that exited non-zero counts as one,
though a chain can fail before the CLI runs. A subagent is never given one:
its profile may hold neither the MCP tools nor a shell.

**It names one route, the one that answers from this tree.** The MCP server
starts with `--root .` in the directory the session started in, and
`EnterWorktree` does not restart it, so after the move its answers describe
the main checkout's index and not the branch's edits (#563); `cbx`, run from
the worktree, reads the worktree's own seeded index. So where the session
stands in another checkout than the one `CLAUDE_PROJECT_DIR` names, the hint
names the skill and the CLI alone, and elsewhere the MCP tools alone, with the
ToolSearch spelling that loads them. That is the comparison
`index-mcp-root.py` below refuses a call on, so a session started in a worktree
is sent to the MCP tools there, and one that moved back to the main checkout
to the CLI. With no such variable, or no checkout at either end, a linked
worktree is taken to be off the server. A server that follows the session is
not something `.mcp.json` can say. `test_index_search_hint.py` holds the wiring,
what gets the hint and when, the route against that hook's refusal, and the
commands it emits to prefixes the skill approves; `test_index_query_hint.py`
holds the two hooks to one map from question to tool.

**`PreToolUse` runs `.claude/hooks/index-mcp-root.py` before every
`codebase-index` MCP tool, because naming the CLI did not stop the MCP
call.** The server reads `CBX_ROOT` on every call but sets it once from
`--root`, and never asks the client for its roots, so no session can move
it (#563). The hook knows both ends: `CLAUDE_PROJECT_DIR` is the directory
the session started in, which is the one `--root .` resolved against, and
the event's `cwd` follows the session into a worktree. When the two lie in
different checkouts the call is refused, and the reason names the `cbx`
command to run from the session's checkout: the whole line, arguments
quoted for the shell, where it can carry every argument the call holds, and
otherwise the subcommand alone, since a line that dropped an option such as
a depth or a limit would answer another question. `healthcheck` is never
refused for a mismatch, since its `root` is how a session sees which tree the
server reads, and a session started in a worktree is let through, since its
server reads that worktree.

**It refuses every `codebase-index` MCP tool, `healthcheck` included, over an
index that is not openable**, before it compares roots: it loads
`refresh-index.py` and asks `index_openable` of the checkout the server reads
and of the one the session works in, as `gate-index.py` asks it for `cbx`,
and refuses with that gate's sentence. Without it a branch that force-tracks
a `-journal` or a link under `.claude/cache/codebase-index/` is refused on
the CLI route and opened on this one. It asks on every call, so a journal a
checkout plants after the server started is caught too, which a launch-time
gate in `.mcp.json` would miss, and it needs no change to a `.mcp.json` a
branch can rewrite. A question it could not ask, the hook failing to load,
is a refusal, as the gate's is; its residuals are the gate's window between
the look and the server's open, and a hook that did not start at all (*The
guard launcher*). `test_index_mcp_root.py` holds the wiring, the map from
tool to command against `index-query-hint.py`'s and the wrapper's whitelist,
and the refusal over a planted journal, link or rollback header against the
gate's own.

**The two hint hooks run under `.claude/hooks/hint-bound.sh`, because a hook
the harness kills leaves nothing to say it did not run.** Raising their
timeout to 15 s narrowed the window a slow `py` launcher start can fall
into and could not close it: the harness discards the output of a hook it
times out, so a hint that stalled looked exactly like a hint that did not
apply. The wrapper runs the hook under `HINT_BOUND_SECONDS`, 10 s and below
the settings timeout, and on a stall, or any non-zero exit, prints one
`additionalContext` line naming the hook that did not run. The harness counts
its limit from before the shell starts, so the wrapper takes the shell's own
age, `SECONDS`, off the bound: a start of six seconds leaves the hook seven,
and the line is still printed inside the 15 (#1674). It never leaves
with 2, since exit 2 under these events blocks the prompt or the call,
and it writes the hook's output to a file and not a pipe, so a launcher's
orphaned child cannot hold it past the bound. Both wrappers find their own
directory by cutting `BASH_SOURCE`, and make the file and read it back
through `.claude/hooks/held-output.sh`, which they source, with the shell's
own `read`, so neither starts `dirname` or `cat`; and under Git Bash, whose
`/tmp` is the user's own temp directory, the file is made there under
`noclobber`, which refuses a name that exists, never under `TMPDIR`, which
may name a shared directory. `noclobber` lets a name through that is no
regular file, so what was made is used only as the user's own regular file
and no link, and `mktemp` starts where any of that fails. Every other host
shares its temp directory and keeps `mktemp`, whose mode and name the shell
cannot give a file. Git Bash starts two processes for each program
it runs, so on 2026-12-09 this took a hint from 19 processes to 13 and a
root check or refresh from 16 to 10. The file is then cleared by `exec rm`,
which takes the place of the wrapper's shell where an exit trap forked one
for it: one process, not two, at the price of leaving with `rm`'s status,
0 or 1 and never 2, rather than a certain 0, and a 1 then drops the hook's
output. The trap stays for a wrapper that leaves early. One the harness kills
at the limit runs neither, so under Git Bash the next wrapper of that name
hands the same `rm` each file whose name holds the pid of a process that has
ended, up to 50 a run: 163 had gathered in three days. The bound is the
watchdog of `gh-read-bound.sh`'s `bounded`, on every host, because what runs
under it is `run_hook`, a shell function: `timeout` would need a second bash
to run one. It takes the hook's name from
its argument and hands it to `runpy.run_path` under `.claude/hooks/`, so it
runs those two names alone, a closed set as `index-hook.sh`'s is: any other,
a path included, exits 0 with a line on stderr and starts nothing. **It wraps
the two hints and no other hook**: the guards fail closed on their own and
carry no timeout, and `index-mcp-root` and `refresh-index` print nothing a
session reads as advice, but for the one line in which `refresh-index` tells of
an update ended at its limit, from the `.ended` record its worker keeps
(*Index refresh and worktree seeding*). Those two run under `.claude/hooks/index-hook.sh`
instead, which takes the interpreter as this wrapper does and leaves the same
way, never with 2 and with a line naming the hook on any non-zero exit, but
holds no
bound: the
root check reads two paths and asks `index_openable` of each, and the
refresh hands its work to a detached worker inside a 3 s git budget, so
once started neither waits long. Its
residual is the one this wrapper closes: an interpreter start that stalls
past the settings timeout is killed by the harness and leaves no line, so
a root check or refresh that did not run then looks like one with nothing
to say, as it did under a raw `py` call.
Both wrappers take the interpreter from `pick-python.sh`'s `run_hook`,
*The guard launcher*'s order and 3.12 floor (#723), because a raw
`py -3.14` exits 127 on every call on a host without the Windows launcher
(#543) and fails on one whose launcher holds no 3.14; none proving its start
is exit 127, into the line. `hint-bound.sh` runs it inside its bound, and
each run is waited on in the background, so the bound's TERM reaches the
interpreter at once and ends the shell rather than waiting on it. Two
residuals are
accepted, because neither can be reported from inside the hook: the start of
the shell Claude Code reads the command with, where it alone stalls past the
settings timeout, as on 2026-12-23 (#1294), and a machine without Git Bash,
where the paragraph on a hook's one shell says why the hint is dropped. A
`shell` field
with an invocation that needs no `bash` would close the second, and is not
taken: it would run a hint hook the wrapper cannot bound.
`test_hint_bound.py` runs the wrapper against a launcher that never answers,
one that fails, one that answers and a name outside its set, and holds
`settings.json` to routing both hints through it with a timeout above the
bound. `test_index_hook.py`
runs each registered root check and refresh with no `py` on `PATH`, holds
them to the launcher under their own events, and `test_run_guard.py` holds
no hook command to naming `py -3.14` itself.

**`MCP_TIMEOUT` is raised in `.claude/settings.json`'s `env`.** The plugin
servers started through `npx` — `playwright` and `chrome-devtools` — failed
their first start often enough to drop out of sessions, and Claude Code
caches such a failure for 15 minutes in the user-level
`~/.claude/mcp-needs-auth-cache.json`, so every session on the machine then
started without them. This repository's logs on the owner's workstation, read
2026-10-05: of the plugin starts under the 30 s default that logged an
outcome, 104 connected and 28 timed out, and the connected ones reached
29.7 s with a 95th percentile of 28.3 s and a median of 3.8 s, so the tail
runs into the limit rather than stopping short of it. Under the raised limit
none has timed out yet, and three `claude mcp list` runs started at once each
connected every plugin server within 6 s. It is set high because a long limit
only delays the report on a server that is truly broken, and the session does
not wait on it. It covers sessions started here, while the cache is
user-wide, so the same key in the user's own `settings.json` `env` is what
closes it everywhere; the owner's already carries it. No failure was a tool
call, so `MCP_TOOL_TIMEOUT` stays at its default. `.mcp.json`'s
`codebase-index` is not a plugin, and its failures are never cached.

**A hook starts no shell but the one Claude Code starts for it.** Under Git
Bash a bash asks for the host name as it starts, and msys answers from
Windows' list of network adapters, which on the owner's laptop comes in waves
of seconds where it usually takes 0.02 s (#1294). A command spelled
`bash …/hint-bound.sh` paid that twice, and the hint wrapper a third time for
its bound, so a prompt's hooks died at their limits with the processor idle.
So a command is
`test -f "<script>" && set -- <arguments> && . "<script>"`, a guard's without
its first part, the script being
`"${CLAUDE_PROJECT_DIR}/.claude/hooks/…"`, which reads the launcher into the
shell already running; `review_helpers.py`'s `hook_command` spells it for
every suite. Each part is owed:

- `set --` carries the arguments, since `dash`, Linux's `sh`, ignores those
  written after a sourced file's name.
- `test -f` comes first because `dash` ends a `.` of a file that is not there
  with 2, which under `UserPromptSubmit` erases the prompt; with it a project
  whose hooks are gone leaves 1, which blocks nothing. A guard's command has no
  such look, so a missing launcher refuses: `dash` leaves 2, and bash another
  status, which the guard's `onFailure` blocks on (*The guard launcher*).
- The two index wrappers are written for bash, so where the shell is another
  they hand themselves to `bash`: two shells there, on a host whose shells do
  not ask for the host name.
- A launcher still runs as a script of its own, `sh …/run-guard.sh <guard>`,
  which is how a session started before a sync goes on calling it.

**Lookups nobody answers make such a wave.** With 150 of them pending in
Windows' DNS client service on 2026-12-27 (#1674), one reading of the adapter
list took 27.3 s and one bash 3.4 s to start, where 0.02 s and 0.05 s are
usual. A thousand lookups answered at once, with "no such name", moved
neither. In a wave of the network's own that day the list took 2 to 6 s and a
bash 8 to 16 s, and two minutes later each stage of a simple `Bash` call took
2.5 to 7 s: the guard, the hint, the command's own shell and the hook after
it. Each bash a call starts pays the wait, and calls of one message queue, so
a simple one takes minutes. Only a bash pays it: `sleep`, which times a hint's
bound, never loads `iphlpapi.dll`, which reads the list, and started in under
0.1 s throughout.

**The one shell left is Claude Code's, and no form drops it in a file every
host shares.** The exec form, `args` beside `command`, spawns a program with
no shell, but `command` is then one program's name, and none is Python on
every host: `py` is Windows' alone and `python3` is there the Store alias. A
hook whose program is not found has failed, so a guard wired so would refuse
every call on the other hosts, under its `onFailure`, or without it admit every
one. A host name slower than a hook's limit therefore still ends
it, and only a wiring rendered for Windows alone would not.

`test_hook_shells.py` runs every wired hook as Claude Code does, counts the
shells it starts, and fails on one more. An env-var prefix, `VAR=1 cmd`,
stays out of a hook command. No command names `bash` or `sh`, which on `PATH`
may be the WSL launcher; Claude Code passes a hook's command to Git Bash on
Windows, and the shell reading the line is that one.
A machine without Git Bash falls back to PowerShell, where no wrapper runs: the
hints, the root check and the refresh are dropped, and the guards' residual is
*The guard launcher*'s. Python exits 2 on a file it cannot open, as when a
checkout's hooks go and its settings stay, and under `UserPromptSubmit` that
erases every prompt; the index hooks' launchers turn every non-zero exit into
their line and 0, so none reaches the harness. Each starts its hook through
`runpy` from `-c`, which reads `CLAUDE_PROJECT_DIR` from the environment rather
than having it spliced into the program, which a path holding a quote would
break. The refresh hook sets its own environment — `CBX_NO_SKILL_AUTO_UPDATE=1`,
which it owes because it calls the CLI rather than the `cbx` wrapper that would
have set it.

`examples/hooks/settings.json` carries the same block. It sits under
`examples/`, which Claude Code does not read, so it documents the wiring
rather than being it — and a second spelling there would be the copy that
stops agreeing with the file that runs.

**`PostToolUseFailure` on `Bash` and `PowerShell` runs
`.claude/hooks/hang-notice.sh`, a plain `sh` script that starts no
interpreter.** It is how a dispatched executor learns that `run` ended its
command as hung rather than that the command failed
(`docs/commands/dispatch.md`, *A hung command*). Every session but an
executor leaves on its first test, since only `run` sets
`HARNESS_HANG_NOTICE`; an executor's call leaves unless a notice named by its
own `tool_use_id` is waiting. It exits 0 on every path, and never refuses or
changes a call: it adds `additionalContext` to a result already failed.

**`Stop` runs `.claude/hooks/result-owed.sh`, a plain `sh` script too.** It
keeps a dispatched executor from ending its turn while its result is not
written, or names a landed part in a form the dispatcher cannot read, and
nothing would wake it (`docs/commands/dispatch.md`, *A turn ended
with no result*). A session outside an executor leaves on its first test, since
only `run` sets `HARNESS_RESULT` and `HARNESS_EXECUTOR_SESSION`; a `claude` the
executor started inherits both and leaves on its session id. It guards no
boundary: it exits 0 on every path, and whatever it cannot read lets the turn
end.

## Settings self-lock and permission root

**`settings.json` no longer denies itself, so its self-lock is history; the
lag it taught is not.** While the base held `Edit(.claude/settings.json)`,
one edit to the file denied every later one, including the edit undoing it,
so a change landed complete and went last in its pull request. The deny was
lifted on 2026-12-06 (*Edit denies and agent self-protection*), and what
follows is kept because Claude Code still re-reads its settings on its own
schedule: a deny a target adds, or one the managed file holds, behaves as
these measurements say.

**The lock is not instantaneous, and the gap is a trap rather than a
convenience.** Measured on Claude Code 2.1.247, in the session that restored
these denies for the harness-bounds PR: immediately after writing
`Edit(.claude/scripts/**)` back, a `Write` creating a file under
`.claude/scripts/` **still succeeded**; minutes later an `Edit` under
`.claude/hooks/` and an `Edit` of `settings.json` were both refused. The file
is re-read, but not at the instant it is written.

So **a probe taken right after the restore reports the deny as inert and is
simply early** — and an agent that treats that reading as the answer will
conclude it still has access it is about to lose. Verify a restore by reading
the file, never by trying the thing it forbids.

**The practical consequence was an ordering rule for whoever lifted a deny**:
restore it only when the work is finished, because the window closes on its
own schedule. That happened on the PR that added the argv guard — the guard
shipped refusing its own commit message, and the fix needed a second lift.

**A lift lags the same way, and a relaunch is what ends it.** Measured in
blueprint-backend on 2026-09-21: with the four `Edit(...)` deny lines deleted
from the worktree's `.claude/settings.json` and the file read back, an `Edit`
of `.claude/commands/ship.md` was still refused as *in a directory that is
denied by your permission settings*. So the session that first runs under a
pull request removing a deny is a relaunched one: until then it keeps the
denies it started with, this pull request's own included, and its sync's
re-render of `.claude/settings.json` is what a later launch reads.

**Denying `.claude/**` wholesale was considered and refused while the
denies stood**, since `.claude/worktrees/` is where `/branch` puts working
checkouts, and that blanket would deny a main-checkout session every edit to
a live worktree. `test_harness_denies.py` still holds the worktree root off
every deny.

**A rule of more than one component anchors at the session's permission root,
and `EnterWorktree` moves it** (*Normalisation, residuals and the sweeps* has
the shapes that do not). Measured with nested `claude -p` sessions while the
`.claude/` denies stood: once a session had entered
`.claude/worktrees/<slug>`, `Edit(.claude/commands/**)` and
`Edit(.claude/hooks/**)` refused the worktree's own `.claude/` and `docs/`
stayed writable. From the main checkout the same paths sit under
`.claude/worktrees/<slug>/.claude/`, which no rule names; what refuses a
worktree's `.git` there is the edit guard, which judges a worktree the session
has not entered by this target's own denies (*The edit-target guard*).
Behind it sits Claude Code's own sensitive-file check, which measured every
`.claude/` target inside a nested worktree as a refusal under `acceptEdits`
and a prompt otherwise, and the auto-mode classifier, which counts `.claude`
among its built-in protected paths: a session that edits one in auto mode
meets the classifier, whose allow is the owner's `autoMode.allow` in the user
settings, not anything a repository holds.

**`.claude/hooks/**` was denied because a hook runs on every Bash call**, so a
session able to rewrite one could delete its own guard and then act. That is
true still, and it is the sharpest case of the residual the lift accepted: a
rewritten hook script runs at its next call, in the session that rewrote it.
What it can reach then is what *What bounds a session now* leaves.

## Grant semantics

**The external reviewers are archived, not deleted.** Grok's container
review and Copilot's loop, their commands, agents, helpers, hooks and
suites, and the sandbox image left backend's tree with its token plan's
step 4; the tag `archive/external-reviewers` holds them, and
`git checkout archive/external-reviewers -- <paths>` restores them. The
sections below keep the residuals those tools raised where the grant or the
guard they shaped still stands.

**A grant is not a whitelist, and this is the trap under every row below.**
`allowed-tools` is an **auto-approval list**: the harness documents that it
"does not restrict which tools are available: every tool remains callable, and
your permission settings still govern tools that are not listed". So *omitting*
a tool from a command's frontmatter withholds nothing — it only decides
whether the call prompts. Refusing a capability takes a **deny**:
`permissions.deny` in `.claude/settings.json` for the repository, or the
`disallowed-tools` frontmatter key for one command, which removes the named
tools from the pool while it runs. Precedence is **deny → ask → allow**,
first
match wins, so a deny beats every allow including a frontmatter one.
Measured, not read: a `general-purpose` subagent spawned fine under
`--allowedTools "Agent(Explore)"`, and was refused under
`--disallowedTools "Agent(general-purpose)"` with `Agent type 'general-purpose'
has been denied by permission rule 'Agent(general-purpose)' from cliArg` — and
again, from a command's own frontmatter, `from command`.

## Prefix grants and wildcard denies

**A helper is the answer whenever a git grant is wider than the operation it
buys**, because **an allow rule is a prefix and cannot exclude a flag**. Each
of these was confirmed by running the offending form rather than reasoning
about it:

| Raw grant | What it also bought |
|---|---|
| `Bash(git switch:*)` | `--discard-changes` and `-C` — and the flags **combine**, so `git switch -fC <name> <start>` defeats any `Bash(git switch -C:*)` deny |
| `Bash(git worktree add:*)` | `-B`, which resets an existing branch rather than creating one |
| `Bash(git checkout -b:*)` | the trailing flag — `git checkout -b <name> -f origin/main` discards tracked modifications |
| `Bash(git branch:*)` | `git branch -fd <name>` — force and delete behind a spelling the `-d`/`-D`/`--delete` denies do not match |
| `Bash(git branch --list:*)` | `--no-list`, abbreviated down to `--no-l`, which turns list mode off, so `git branch --list --no-list -D <name>` deletes and `-f`, `-m`, `-C` and `-u` work too (#307, measured 2026-11-10). The base denied `*--no-l*` until 2026-12-06; the rescue hook now saves the branch first (*The rescue hook*) |
| `Bash(git reset HEAD:*)` | `git reset HEAD --hard` — the `--hard` deny matches the other word order |
| `Bash(git log:*)`, `Bash(git diff:*)`, `Bash(git show:*)` | `--output=<path>`, a file write with `--format=` choosing the bytes. The base denied `*--output*` until 2026-12-06; the git guard now judges the path as it judges a `>` (*Git argv guard hook*) |
| `Bash(git fetch:*)`, `Bash(git pull --ff-only:*)` | a URL in the repository position, and `ext::<cmd>` is a git transport that **runs its argument as a command** |

**The reset grant does not narrow, and the attempt is the sharpest lesson
here.** It was "fixed" to `Bash(git reset HEAD --:*)` on the reasoning that
`--` turns a later flag into a pathspec. True of *git*, irrelevant to the
*rule*: an allow rule is a prefix match, and `git reset HEAD --hard` starts
with `git reset HEAD --`, so the narrowed grant admitted the exact command it
excluded — while the commit message said the hole was closed. **The git
behaviour was verified and the matching was not.** Anything whose safety
depends on what follows a token needs a helper, or a **deny**, not a cleverer
allow.

**A deny is the thing an allow cannot be: `*` matches at any position in it,
including the middle.** `Bash(git *--upload-pack*)` refuses a git command
carrying `--upload-pack` anywhere in the argument list; the `*--output*` deny
that first measured it refused `git log --output` and left plain `git log`
alone — both halves measured, because a deny that blocked the command
outright would read the same from the failing side. Removing a read grant
instead buys nothing: the harness treats read-only forms of `git` as
promptless built-ins whatever the allow list says, and its own note is that
"to require a prompt for one of these commands, add an `ask` or `deny` rule".

**"Including the middle" is the measurement; the documented rule is wider, and
the two are worth keeping apart.** What was measured here is a wildcard between
two literals. The harness's own reference says a Bash rule's wildcards "can
appear at any position in the command, including at the beginning, middle, or
end" — so a pattern *starting* with `*`, which this repository had no precedent
for, is supported rather than merely untested. That was read out of the docs
after a branch shipped two such denies and flagged them as an unverified guess,
which is the right order: **write down which half you measured and which half
you looked up.** Two neighbouring constraints came from the same page and
match what is recorded above — the `:*` form is recognised only at the end of a
pattern, and a trailing `*` preceded by a space enforces a word boundary, so
`Bash(ls *)` misses `lsof` where `Bash(ls*)` catches it.

**It raises the cost of the naive spelling and it is not a boundary**, and the
distinction is the whole of the reset-grant lesson one paragraph up. A
permission rule matches the command *string*; the shell reassembles adjacent
quoted fragments before `exec`, so `--upl''oad-pack=<path>` reaches `git` as
`--upload-pack=<path>` while never presenting the contiguous flag to the
matcher. **The concatenation is MEASURED**: `printf '%s' --out''put=/tmp/x`
printed `--output=/tmp/x`, and so did `--"out"'put'=`. So each wildcard deny
that stays has the git guard behind it, which compares the resolved argv
(*Git argv guard hook*).

**The helper grants have the index grants' gap, and no guard of their own
since 2026-12-06.** `Bash(py -3.14 .claude/scripts/dispatch_board.py:*)`
matches the typed string too, and takes text a model composes from issue
titles, where a backticked name is the house style; a pull request's title is
the same text. So the text stays off the command line, in the files
`/dispatch` *Issue text stays off the command line* names, and in the title
file `gh-pr-create.sh` reads, which withdrew the raw `gh pr create` grant
(*Grant inventory and push helpers*). The hook that refused a command
substitution in a command running a helper went with the index argv guard: it
refused 34 commands in the fortnight to 2026-12-06, each a retry, and what a
substitution there can do is bounded by the layers outside the repository
(*What bounds a session now*, *The guards' threat model*).

## The guards' threat model

**The guard hooks catch an agent's honest mistakes; they are not a sandbox
against a session that sets out to defeat them.** `guard-git-argv.py`,
`guard-edit-target.py` and `guard-sed-crlf.py` are written against a session
that types a dangerous
command by accident or by a plausible shortcut — a forced push, a write
into a denied tree, a removal of a parent of the checkout, a `sed -i` over
a CRLF file — in any spelling
a shell user writes in ordinary work: quoting, `-C` and `--work-tree`,
environment prefixes, `cd` chains, the launchers and wrappers, heredocs,
pipes into a shell. A guard that judges a file the command names, as
`guard-sed-crlf.py` does, is held to that list where the command's text
holds the name; a file list another program computes is its stated
residual (*The sed line-ending guard*).

They are not written against a session that builds a command so the hook
cannot read it. A reader that runs before expansion can always be
out-spelled: prompt and indirect expansion (`${x@P}`, `${!x}`), an escape
placed to split a token or hide a pipe, text assembled and then evaluated,
another interpreter's string arithmetic, a file redirection into a group
that launches a second shell, input sized to outrun the hook's timeout. Each
such spelling found and closed exposed another — the run in blueprint-admin
from #297 to #461 is the record — and none of them is how an agent doing
ordinary work goes wrong. What bounds a session that sets out to do harm is
elsewhere: the layers outside every repository (*What bounds a session now*),
auto mode's classifier, `main`'s ruleset (no direct push, no force push,
required checks), and the owner's review of every merged pull request.

**A false refusal is now the costlier error.** With those layers in place a
refusal of an ordinary line stops nothing they do not, and it costs a retry
and teaches the session to split ordinary shell lines. In the fortnight to
2026-12-06 the hooks refused 412 Bash commands, and 311 of them were refusals
of nothing irreversible: 231 index lines and 34 helper lines with a chain or
a substitution, 30 piped pushes in a chain, 9 `git --output` writes and 7
`git -c` options. So on 2026-12-06 the index and helper argv guards went, the
git guard stopped refusing a piped push, an `--output` outside a denied tree
and a `-c` key in an inert set, and the index search hint became advisory.
What stays refuses what cannot be undone or runs a program the command
names: a push naming `main`, a tag's force push, `--upload-pack`,
`--receive-pack`, `--exec` and the ext transport, a removal of a parent of
the checkout, a write into a denied tree, and a `sed -i` over a CRLF file.
The required checks are bounded the same way: a same-repository pull request
can edit the workflows that run them, `gates.yml` among them, so they hold
against accident and the owner's review bounds the rest (*Managed files*).

**A finding against a guard is in scope, and filed, when one of these
holds:**

1. the spelling is one an agent types while doing ordinary work: it appears
   in a transcript, a runbook or a helper, or it is a routine shell idiom;
2. the guard fails open on input given in good faith, by a crash, a decode
   error or a timeout on ordinary input, because then it admits the honest
   mistake it exists to stop;
3. the guard refuses a command it should allow, because a false refusal
   blocks work and teaches sessions to route around the hook, and is now
   the costlier of the two errors;
4. a hook itself opens, before the permission prompt, a share or device
   path on another machine that a proposed call names, so the act happens
   whatever the user answers; a local path is the session's to read anyway.
   That is no spelling
   hiding a command but the hook's own reach, and no deny or classifier
   stands before it (*Paths on another machine*).

**Out of scope, and not filed:** a spelling whose only purpose is to hide a
command from the hook. A review or a sweep that finds one records it in its
summary as outside the guards' threat model and moves on; an issue already
open for one is closed as not planned, with a link to this section. This
section is the owner for all three repositories; blueprint-admin and
blueprint-frontend cite it rather than restate it.

## Paths on another machine

**A hook runs before the permission prompt, so no hook opens a path on
another machine that a proposed call names.** On Windows a stat, a
`realpath`, an `open`, a glob or a `git -C` on `//host/share/…` connects to
that host and offers it the user's NTLM response, and it does so whether the
user then allows the call or denies it. A prompt-injected session that
proposes `sed -i` on a share, a `Grep` of one or an `echo` into one would
otherwise hand the host a hash to relay or crack, with no approval given.
That is the hooks reaching the network, not a spelling built to hide a
command: the fourth in-scope case of *The guards' threat model*, which holds
however the session came to propose the call.

**One predicate, `.claude/hooks/path_grammar.py`, names the paths**, and the
five hooks that open a path a call names — the git argv, edit-target and
sed guards, the search hint and the index refresh — load it by path. The
refresh runs after the call and at session start, not before the prompt,
but it opens what a checkout's `.git` file points at, and an unpacked
archive or a command can write that file, though no commit can carry it.
The rescue hook reaches it through the git argv guard's functions.
It is the grammar the
edit-target guard refuses (*Edit guard path resolution*): any spelling
opening with two
separators, either way round — a UNC share, `\\?\` or `\\.\` — and,
added with it, the NT namespace's `\??\`, which Win32 passes through as it
is, on Windows
alone, since `//x` on POSIX is a local path. A path on the share the home,
the working directory or the project is on is the user's own and is judged
as before; that covers a worktree on a share, whose `gitdir` sits elsewhere
on it, in the main checkout. Anything else in that grammar is foreign,
compared by the drive as spelled, so an alias of an own share, `\\?\UNC\…`,
is foreign too.

**What each hook does with a foreign path, before any filesystem call:**

- `guard-git-argv.py` refuses a write, a removal, or a `git rm`, `git mv` or
  checkout or restore from another source — the git writes it judges at
  all — whose target is one, as the edit-target guard refuses an edit
  there: it cannot judge the
  target without opening it, and a device spelling of a local file would pass
  the denies. A relative target after a `cd` or `git -C` onto one lands on
  the share, and is refused the same way.
- `guard-edit-target.py` refuses an edit there, and follows no `gitdir:`
  pointer, backlink or `commondir` into one.
- `guard-sed-crlf.py` admits an operand or a `cd` it would have to open to
  place, since a file on another machine is not a checkout's CRLF file, and
  runs no git in a checkout whose `.git` file points at one.
- `rescue-snapshot.py` admits such a target unsaved, and runs no git from a
  checkout whose `.git` file, or a `--git-dir` file the line names, points at
  one: both hooks ask `pointed_elsewhere` in the shared file.
- `index-search-hint.py` gives no hint for a search of one, and follows no
  `gitdir:` pointer into one.
- `refresh-index.py` refreshes no checkout an event places on one, and
  follows no `gitdir:` pointer, backlink or `commondir` into one; where its
  grammar will not load it refreshes nothing, and still exits 0.

Each judges a pointer or an operand as spelled as well as where it lands,
because a join or `abspath` puts the working directory's drive before
`\??\`: `C:\??\UNC\host\…` is not the grammar, yet git and Windows read the
`\??\UNC\host\…` that was written.

A grammar that will not load is refused, not skipped: the three guards load it
through `_loaded_grammar` and refuse every call they judge while it is
missing, since a crash at import exits 1, which `PreToolUse` admits: the
launcher turns that 1 into 2 too (*The guard launcher*), but only the
guard's own refusal says why.

`test_host_paths.py` runs each hook in process with every filesystem and
process entry point the hooks use fenced, and fails on any call that names
its share, joined to a directory or not; the grammar is switched on there,
so the POSIX legs judge every spelling too. Only the Windows join that
turns `\??\` into `C:\??\…` is exercised on Windows alone.

**Residuals.** A local link whose target is a share is followed: each hook
resolves, stats or globs the local path it was named, and the link takes
that call to the host. The link must be on disk first: an approved command
that makes one (`ln -s`, `mklink`, a checkout carrying one), or the user's.
What git follows past the first pointer — a `commondir`, a
config `include`, a link whose target is a share — is git's own reading,
which no hook sees before it runs; reaching it takes a file the session
wrote first, in a checkout the sed guard or the rescue hook then runs git in,
and so does a nested repository's `.git` file, which a snapshot of the tree
around it follows. A share the
user's `PATH` names is the user's configuration, not a call's, and the sed
guard still resolves it. A worktree on a local drive whose main checkout is
on a share points at that share, which none of the session's own places
stands on, so its pointer reads as foreign: the sed guard runs no git there
and admits its files, and the edit-target guard does not recognise it as a
worktree of the main checkout. Trusting the pointer would trust the file
the fence exists to doubt.

## The guard launcher

**The guards of one event share one hook command, which sources
`.claude/hooks/run-guard.sh` with the guards' names as its arguments (*Index
hint hooks and hook wiring*), and the launcher leaves with 2 on every way it
can fail.** A `PreToolUse` hook blocks
on exit 2; any other status is by default a non-blocking error, and the tool
runs unguarded. A raw `py -3.14 <guard>` that cannot start exits 127, and `py`
is the Windows launcher, absent from a standard macOS or Linux Python, so there
every call ran with no guard at all. The launcher came from
blueprint-frontend, where that happened, and is in the payload because
`render_settings` only adds hooks: a target cannot replace a base hook
command through its config. It runs the three guards and the rescue hook,
and nothing else.

- **A closed set**, as every helper's: `guard-git-argv.py`,
  `guard-sed-crlf.py`, `guard-edit-target.py` and `rescue-snapshot.py`
  (*The rescue hook*). Any
  other argument, a path included, exits 2, so
  the hook wiring cannot run an arbitrary script, and a guard name missing
  from the set refuses every call rather than passing it unguarded, every
  guard named beside it included.
- **Several guards run in one interpreter, and each still decides alone.**
  `Bash` has three, and a command each cost the call three shells and three
  interpreters; on Windows, where Git Bash starts two processes for every
  program it runs and one more for a substitution, that was 24 processes of
  the 59 the hooks started for one `Bash` call, read 2026-12-09 from a Job
  Object's count, and one command starts 5. `run-guard.py` reads the event
  once and hands it whole to each guard in turn, as `__main__` on a standard
  input and output of its own, and puts back the working directory, the
  environment and `sys.path` after each, since each began in a process of its
  own. Every guard runs whatever another said, so the rescue hook saves what
  a command the argv guard refuses would have discarded, as it did beside it.
  The call is admitted only where each left 0, and the one verdict written,
  if any, is then written as its guard wrote it. Two verdicts on standard
  output would parse as none and let the call through, so two, or any guard
  leaving another status, is a refusal by exit 2 with each verdict on
  standard error. A guard that cannot be opened runs none of them. They
  share the hook's one timeout, where each had its own, and a hook the harness
  ends there loses what it held, a refusal the argv guard already gave
  included. That limit is ten minutes by the hooks reference, and a hook of 65
  seconds was heard out on Claude Code 2.1.356, where it was sixty seconds
  once; so `run-guard.py` gives the guards 50 seconds
  together, and past that refuses by exit 2 from a timer's thread. The
  rescue hook's 45 seconds of git (*The rescue hook*) start when it does,
  after the argv guard, so where that guard took more than the difference
  the launcher refuses first; the call is refused either way. The
  probed path takes the same route for several guards, on `run-guard.py`'s
  91, since a shell cannot hand one standard input to three children; one
  guard alone is still run bare there.
- **A guard that gave no verdict refuses the call.** The launcher's 2 is its own
  to leave only once it runs, and Claude Code's shell can fail to start, be
  ended at the hook's limit, or, being bash, find no launcher; each admitted the
  call (#1297). So the three guard hooks carry `"onFailure": "block"`, which the
  hooks reference gives from Claude Code 2.1.295: a hook that cannot start,
  times out, or exits other than 0 or 2 then does what 2 does. No other hook
  here carries it, since a block under `UserPromptSubmit` erases the prompt. The
  reference does not say what an older version does with the field, and none was
  tried. Measured on 2.1.356, Windows 11, 2026-12-23: a guard past its limit,
  and one whose launcher was deleted while `settings.json` stayed, each let the
  call through without the field and refused it with it. **A worktree removed
  under its session is not locked by this.** Claude Code watches
  `settings.json`, and once that file goes with the rest of `.claude` it drops
  the project's hooks, so the session's next calls run, unguarded, as they did
  before (measured the same day). The guards come back with a session started in
  a checkout that has them.
- **The launcher starts no program to find itself.** Sourced, its `$0` is the
  shell's name, so it takes its path from `CLAUDE_PROJECT_DIR`, and refuses
  with 2 where that is not set; run as a script, it takes `$0`.
  `${CLAUDE_PROJECT_DIR}` on Windows starts at a drive, so the path is a
  Windows one already and the hooks' directory is cut from it by the shell.
  Any other is resolved
  through `pwd -W`, which hands a Windows interpreter a Windows path where
  MSYS would not convert one holding an apostrophe, and which a POSIX shell
  refuses, so `pwd` answers there.
- **Each candidate is run before it is chosen**, `py -3.14`, `py -3`, `python3`
  and `python` in that order, with a probe that exits non-zero below 3.12: a
  name on PATH is not a working interpreter, and on Windows `python3` is the
  Store alias, which is why `py` comes first. One child then runs the guard, and
  the launcher leaves with 0 for its 0 and 2 for every other status: a crash
  outside a guard's own `try`, at compile time or on a `BaseException`, leaves
  the interpreter with 1, and an `exec` would hand that 1 to the harness, which
  blocks on it by `onFailure` alone (#708). A `||` chain would run the guard
  twice whenever the first refused, judging the event a second time. No
  candidate passing exits 2.
- **The probe is paid once per checkout.** The first call that finds the
  first candidate working leaves an empty directory,
  `.claude/cache/run-guard.<candidate>`, beside the launcher of the checkout
  `CLAUDE_PROJECT_DIR` names, and a later call that finds it skips the probe;
  a session started in a new worktree pays its own first probe. The mark is
  never opened: a session can make one, so it holds nothing that could name
  a program, and a forged one buys a skipped probe of
  the program the probe would have run. Only the candidate probed first is
  remembered, so a host whose first candidate fails pays the probe every call.
- **A remembered candidate runs `run-guard.py`, as a child, and is believed
  on three statuses only.** The guard run bare cannot tell an interpreter
  uninstalled or repointed below the floor since the mark was made, which
  exits 49, 103 or 127, from a guard that failed, so the mark would never be
  forgotten. `run-guard.py` checks the floor in the
  interpreter about to judge, runs the guard as `__main__` from its source,
  and answers 91, 92 or 93 for the guard's 0, 2 and anything else, which the
  launcher turns back into 0, 2 and 2. Every other status, 0 included, is the
  call refused and the mark removed, so the next call probes again. A mark
  something was put inside cannot be removed, and refuses every call until
  somebody removes it, saying so.
- **No interpreter it starts reads Python's user site.** The launcher exports
  `PYTHONNOUSERSITE`, so a `.pth` or `usercustomize` planted there runs in no
  probe, no guard and no Python a guard starts; a flag such as `-s` would hold
  only the line carrying it. The home guards refuse the write as well (#720).
- **And none it starts reads a site directory at all.** Every probe, guard
  and remembered run takes `-S`, since an install under the home, pyenv's,
  conda's or uv's, reads its own site-packages whatever `PYTHONNOUSERSITE`
  says, and the guards import only the standard library. The variable stays
  for any Python a guard starts, which the flag does not reach (#731).
- **And none takes a module from beside the guards.** Each start takes `-P`
  too, since Python puts a script's own directory first on its path, where a
  `json.py` or a `json.pyc` would come before the standard library's (#1603).
  The files the guards do load from there they load by path. The drift gate
  refuses a tracked `json.pyc` there always, and a tracked `json.py` unless
  the target's config makes it `local`.

**Every other shell launcher takes this rule from
`.claude/scripts/pick-python.sh` (#723).** `gate.sh` and through it `cbx`,
`git-worktree-remove.sh`, `git-worktree-fork.sh` and `gh-issue-create.sh`
source it for `pick_python`, and `hint-bound.sh` and `index-hook.sh` for
`run_hook`, which holds the same order and floor with no probe. It probes
`py -3.14`, `py -3`, `python3` and `python` in this launcher's order
against the same 3.12 floor, a module probe adding the import `cbx` runs,
and hands back the first that passes; `cbx.ps1` restates
it, since PowerShell cannot source a shell file. The launchers had drifted
to four rules, a blind pinned `py`, a `python3` with no version check and an
exact 3.12 in the index gate among them, so a host whose only Python was 3.13
ran its guards and failed its index hooks, its `cbx` gate and three helpers.
This launcher keeps its own copy, unrolled, because its marks name the
candidate; `test_pick_python.py` holds that copy and `cbx.ps1`'s to the
helper's order and floor, and fails on any other launcher under `.claude/`
that names an interpreter itself. A path the target's `.harness/config.json`
lists as `local` is left out (#778): the suite arrives in the same sync as
`pick-python.sh`, which the target's own launchers cannot source before that
sync merges, so holding them to the rule afterwards falls to the target's
own suite. The two index wrappers start no probe (#1007): `run_hook` runs
the hook under each candidate in turn, and the program it starts checks the
floor itself and proves its start as `run-guard.py` does, by a status only
it leaves, 91 for the hook's 0 and 92 for a failure, whose status it writes
as the last line of the held output. A status only a failed start leaves,
a refused `-P` below 3.11, the floor's 1 below 3.12, a launcher with no such
runtime, shows the hook was never reached, and the next candidate runs; any
other, a signal's among them, ends the run with that status in the line,
since the hook may have run and a second run would read the stdin the first
used up and add its output to the same held file. That saved the probe's
forked shell,
`py` and interpreter in each wrapper, three processes in `index-hook.sh`
and two in `hint-bound.sh`. The suites' stand-ins run the program as
written, the hook a stub, so a candidate is judged by what the run says.

Two launches are left as measured (#1007). The `py` launcher is one more
process in each of a `Bash` call's three hook commands, and no fix keeps
this launcher's rule that its mark names no program: a path kept in
`.claude/cache/` would name one. And the refresh starts after every `Bash`
call, those that wrote nothing included, since whether a shell command
wrote a file cannot be told from its text, and a refresh skipped wrongly is
an index that silently misses an edit; a cheap first answer inside
`refresh-index.py` would save its worker, not the wrapper's processes.

The hints keep `hint-bound.sh`, which bounds them, and the root check and
the refresh take `index-hook.sh`, and neither leaves with 2 (*Index hint
hooks and hook wiring*): this launcher's exit 2 would erase a prompt or block
every index call. `index-mcp-root.py` does refuse calls, but its root
comparison fails open by design, letting through every call it cannot judge,
so a check that did not start gives the answer that comparison gives on any
failure, and says so in a line; its openability question, which refuses what
it cannot ask, is then not asked at all, which is that hook's residual. The
refresh refuses nothing.

**Residuals.** A machine without Git Bash runs a hook command under
PowerShell, which cannot run the line: it fails, and by `onFailure` every call
a guard is wired to is refused until Git Bash is there. Claude Code wants it
on Windows and the owner's machines have it, so this is accepted. A session
whose worktree is gone runs unguarded, as above. A host
changing under a mark costs one refused call. The guard is the launcher's
child on both paths, and the launcher forwards no signal: one sent to the
launcher alone ends the shell, and the guard runs on to its own end with
its verdict read by nobody, so the call is decided by however the harness
reads a hook it ended. `test_run_guard.py` holds
the launcher, its mark and its proof; each guard's suite holds its wiring to
the launcher, and the launcher and `run-guard.py` to the 3.12 floor.

## Destructive classes

**One table of what the harness refuses, the layer that refuses it, and a
test that holds the table to both.** Every class of operation here is
destructive on the repositories or on the machine, and each is stopped by
a layer that can be named: a permission deny in `.harness/settings.base.json`,
`guard-git-argv.py`, `guard-edit-target.py` or `guard-sed-crlf.py`, the `main`
ruleset on the server, or a granted helper's own refusal of `main`; a class
a snapshot makes recoverable is instead admitted once the rescue hook has
saved what it would lose. A reader
asking whether `git push origin +HEAD:main` is stopped, and by what, finds the
row; a base deny added without one is a failing test, not a paragraph that
went stale.
`.claude/scripts/test_destructive_classes.py` reads the table and checks it
five ways: every `permissions.deny` entry of the rendered root's
`settings.base.json` is matched by some `deny` row's example, every row's
example is refused by the layer it names, or for `rescue` saved by it,
every non-`ruleset` row's *Test*
names a suite file that exists, the push, trailer and drop helpers each have a
`helper` row, and the table parses to at least fifteen rows, so a renamed
heading cannot leave the other four vacuous. Its root is the directory two
above it: the rendered root in a target, `payload/` in the harness repository,
which has the same layout.

**The columns.** *Class* is the operation, *Example* one spelling of it,
*Refused by* the layer the example exercises, and *Test* the suite file that
holds the row, which the suite checks exists (a `ruleset` row names
`ruleset-check`, and a `helper` row a suite and a test, as below).
*Refused by* takes seven values, and the test accepts no other:

- `deny` — the example matches an entry of the base deny list. A `Bash`
  entry follows Claude Code's prefix reading: `Bash(x:*)` matches `x` and
  `x …`, and a `*` inside a rule matches any run. An `Edit` entry is
  matched by an example spelled `Edit(<path>)`, with the `./` stripped from
  both sides and a leading `/` from the rule, so one row holds a rule and its
  `./`-prefixed twin.
- `guard-git-argv` — the example is a command, fed to
  `.claude/hooks/guard-git-argv.py` as the JSON a PreToolUse call carries.
  The hook exits 0 and its stdout holds `permissionDecision` `deny`.
- `guard-edit-target` — the example is spelled `Edit(<path>)`, and the test
  feeds the hook an `Edit` of that path in a scratch checkout in which
  `linked/git` is a link to its `.git`, the one tree the base still denies.
  The hook refuses a path whose spelling is inside an allowed tree and whose
  resolution is not, so the example spells its way in through a link.
- `guard-sed-crlf` — the example is a command, read by
  `.claude/hooks/guard-sed-crlf.py` from a scratch git checkout tracking
  `crlf.txt`, which holds CRLF endings. The test calls the hook's `offence`
  with `strips_cr=True` rather than running it, since the hook judges on
  Windows alone (*The sed line-ending guard*) and CI runs this suite on
  Linux.
- `ruleset` — the server-side backstop on `main`, and its test is
  `ruleset-check`, which the table names and the suite does not run. It is
  blueprint-harness's `py -3.14 -m harness_sync ruleset-check`, which asks
  GitHub and is run by that repository's `rulesets` workflow against every
  target's `main` ruleset, so it is not in the target this file renders into.
- `helper` — a granted helper's refusal of `main`, which is what bounds the
  force push or the branch deletion it relaxes (*Grant inventory and push
  helpers*). The example invokes the helper, `bash .claude/scripts/<helper>.sh
  …`, and the *Test* is that helper's suite and test, spelled
  `test_<helper>.py::test_main_is_refused_however_it_is_spelled` with the
  helper's hyphens as underscores. The suite does not run it: it checks that
  the helper and its suite exist and that the suite defines the test, which
  is run where every other payload suite is.
- `rescue` — allowed after a snapshot: the owner decided on 2026-12-06 that
  the harness refuses only what cannot be undone, so a class a
  `refs/rescue/*` ref recovers is admitted once `rescue-snapshot.py` has
  written one (*The rescue hook*). The example is a command, fed to the hook
  in a scratch checkout whose tree holds a modified and an untracked file,
  and whose branches `feature` and `other`, remote-tracking `origin/feature`
  and `origin/main`, stash entry and linked worktree `.claude/worktrees/x`
  all hold the same two files. The hook decides nothing and leaves a
  `refs/rescue/*` commit whose tree holds both.

Where a class is refused by more than one layer, the row names the layer its
example exercises, and the server-side backstop has rows of its own. A guard
row is therefore a spelling the deny list does not match.

| Class | Example | Refused by | Test |
|---|---|---|---|
| Push to `main`, bare | `git push origin main` | `deny` | `test_destructive_classes.py` |
| Push to `main` with upstream | `git push -u origin main` | `deny` | `test_destructive_classes.py` |
| Push to `main`, `HEAD` refspec | `git push origin HEAD:main` | `deny` | `test_destructive_classes.py` |
| Push to `main`, `HEAD` refspec with upstream | `git push -u origin HEAD:main` | `deny` | `test_destructive_classes.py` |
| Push to `main`, full ref name | `git push origin HEAD:refs/heads/main` | `guard-git-argv` | `test_destructive_classes.py` |
| Push to `main`, from another branch | `git push origin feature:main` | `guard-git-argv` | `test_destructive_classes.py` |
| Push to `main`, long upstream option | `git push --set-upstream origin HEAD:main` | `guard-git-argv` | `test_destructive_classes.py` |
| Push to `main`, forced refspec | `git push origin +HEAD:main` | `guard-git-argv` | `test_destructive_classes.py` |
| Force push, long option | `git push --force origin feature` | `rescue` | `test_destructive_classes.py` |
| Force push to `main`, long option | `git push --force origin main` | `guard-git-argv` | `test_destructive_classes.py` |
| Force push, lease | `git push --force-with-lease origin feature` | `rescue` | `test_destructive_classes.py` |
| Force push, short option | `git push -f origin feature` | `rescue` | `test_destructive_classes.py` |
| Force push, combined short options | `git push -fu origin feature` | `guard-git-argv` | `test_destructive_classes.py` |
| Force push, lease with a value | `git push --force-with-lease=feature origin feature` | `rescue` | `test_destructive_classes.py` |
| Force push, `+` refspec | `git push origin +feature` | `rescue` | `test_destructive_classes.py` |
| Remote branch deletion, option first | `git push --delete origin feature` | `rescue` | `test_destructive_classes.py` |
| Deletion of `main`, option | `git push --delete origin main` | `guard-git-argv` | `test_destructive_classes.py` |
| Force push onto a tag, which no snapshot keeps | `git push --force origin refs/tags/v1` | `guard-git-argv` | `test_destructive_classes.py` |
| Remote branch deletion, option last | `git push origin --delete feature` | `rescue` | `test_destructive_classes.py` |
| Remote branch deletion, `:branch` refspec | `git push origin :feature` | `rescue` | `test_destructive_classes.py` |
| Deletion of `main`, `:branch` refspec | `git push origin :main` | `guard-git-argv` | `test_destructive_classes.py` |
| Soft reset to a remote-tracking ref | `git reset --soft origin/main` | `guard-git-argv` | `test_destructive_classes.py` |
| Direct push to `main` | `git push origin HEAD:refs/heads/main` | `ruleset` | `ruleset-check` |
| Direct commit to `main`, landing through a push | `git push origin main` | `ruleset` | `ruleset-check` |
| Force push to `main` | `git push --force origin main` | `ruleset` | `ruleset-check` |
| Deletion of `main` | `git push origin :main` | `ruleset` | `ruleset-check` |
| Merge commit onto `main` | `git push origin HEAD:main` | `ruleset` | `ruleset-check` |
| Rebase and force-push `main` through the rebase helper | `bash .claude/scripts/git-rebase-onto-main.sh main start` | `helper` | `test_git_rebase_onto_main.py::test_main_is_refused_however_it_is_spelled` |
| Force-push `main` through the push helper, `main` checked out | `bash .claude/scripts/git-push-force.sh` | `helper` | `test_git_push_force.py::test_main_is_refused_however_it_is_spelled` |
| Rewrite and force-push `main` through the trailer helper, `main` checked out | `bash .claude/scripts/git-trailer-pr.sh 7` | `helper` | `test_git_trailer_pr.py::test_main_is_refused_however_it_is_spelled` |
| Reword and force-push `main` through the reword helper, `main` checked out | `bash .claude/scripts/git-reword-pr.sh 7 0123abc artifacts/pr/message.txt` | `helper` | `test_git_reword_pr.py::test_main_is_refused_however_it_is_spelled` |
| Delete local `main` through the drop helper | `bash .claude/scripts/git-branch-drop.sh main` | `helper` | `test_git_branch_drop.py::test_main_is_refused_however_it_is_spelled` |
| Discard the working tree and index | `git reset --hard origin/main` | `rescue` | `test_destructive_classes.py` |
| Discard what is staged | `git reset --merge` | `rescue` | `test_destructive_classes.py` |
| Discard the changes to a path | `git checkout -- tracked.txt` | `rescue` | `test_destructive_classes.py` |
| Discard the changes to a path, without `--` | `git checkout tracked.txt` | `rescue` | `test_destructive_classes.py` |
| Discard the changes to a path, from a commit | `git checkout HEAD tracked.txt` | `rescue` | `test_destructive_classes.py` |
| Discard every change under a directory | `git checkout .` | `rescue` | `test_destructive_classes.py` |
| Discard every change to a tracked file | `git checkout -f` | `rescue` | `test_destructive_classes.py` |
| Take our side of a conflict over a path | `git checkout --ours tracked.txt` | `rescue` | `test_destructive_classes.py` |
| Take their side of a conflict over a path | `git checkout --theirs tracked.txt` | `rescue` | `test_destructive_classes.py` |
| Switch branches, forced | `git switch -f feature` | `rescue` | `test_destructive_classes.py` |
| Switch branches, discarding changes | `git switch --discard-changes feature` | `rescue` | `test_destructive_classes.py` |
| Remove a modified file | `git rm -f tracked.txt` | `rescue` | `test_destructive_classes.py` |
| Restore a path's working copy | `git restore tracked.txt` | `rescue` | `test_destructive_classes.py` |
| Drop a stash entry | `git stash drop` | `rescue` | `test_destructive_classes.py` |
| Clear the stash | `git stash clear` | `rescue` | `test_destructive_classes.py` |
| Delete untracked files | `git clean -fd` | `rescue` | `test_destructive_classes.py` |
| Delete untracked and ignored files | `git clean -fdx` | `rescue` | `test_destructive_classes.py` |
| Delete a branch | `git branch -d feature` | `rescue` | `test_destructive_classes.py` |
| Delete a branch, forced | `git branch -D feature` | `rescue` | `test_destructive_classes.py` |
| Delete a branch, long option | `git branch --delete feature` | `rescue` | `test_destructive_classes.py` |
| Rename a branch | `git branch -m feature other` | `rescue` | `test_destructive_classes.py` |
| Rename a branch, forced | `git branch -M feature other` | `rescue` | `test_destructive_classes.py` |
| Rename a branch, long option | `git branch --move feature other` | `rescue` | `test_destructive_classes.py` |
| Move a branch over another | `git branch --force feature HEAD~1` | `rescue` | `test_destructive_classes.py` |
| Turn list mode off behind the list grant | `git branch --list --no-list -D feature` | `rescue` | `test_destructive_classes.py` |
| Copy a branch over another | `git branch -C feature other` | `rescue` | `test_destructive_classes.py` |
| Turn list mode off behind the list grant, copying over a branch | `git branch --list --no-list -C feature other` | `rescue` | `test_destructive_classes.py` |
| Remove a worktree, discarding its work | `git worktree remove -f .claude/worktrees/x` | `rescue` | `test_destructive_classes.py` |
| Merge a pull request past its checks | `gh pr merge 7 --rebase --admin` | `ruleset` | `ruleset-check` |
| Run a program through `--upload-pack` | `git fetch --upload-pack=prog origin` | `deny` | `test_destructive_classes.py` |
| Run a program through `--receive-pack` | `git push --receive-pack=prog origin feature` | `deny` | `test_destructive_classes.py` |
| Run a program through `--exec` | `git fetch --exec=prog origin` | `deny` | `test_destructive_classes.py` |
| Edit inside the git directory | `Edit(.git/config)` | `deny` | `test_destructive_classes.py` |
| Edit the git directory itself | `Edit(.git)` | `deny` | `test_destructive_classes.py` |
| Edit the git directory through a link | `Edit(linked/git/config)` | `guard-edit-target` | `test_destructive_classes.py` |
| Rewrite a tracked CRLF file with LF endings | `sed -i s/one/uno/ crlf.txt` | `guard-sed-crlf` | `test_destructive_classes.py` |

**Adding a row.** A deny entry added to `settings.base.json` needs a `deny`
row in the same pull request, or the suite names it. A new *Refused by* value
is one more entry in the suite's `REFUSERS` table and one more bullet above.
A row whose example the layer admits fails the suite, which is the point: a
refusal that quietly stopped covering its class is the harness's most
repeated failure.

## The rescue hook

**A destructive git command is allowed once what it would lose is saved.**
The owner decided on 2026-12-06 that the harness refuses only what cannot be
undone. The managed settings, the token and the ruleset keep `main` and the
off-machine copy out of a session's reach, so what a session can still lose
for good is uncommitted work and unpushed commits in a local checkout.
`.claude/hooks/rescue-snapshot.py`, a PreToolUse hook on `Bash` that the
guard launcher runs beside `guard-git-argv.py`, makes that recoverable, and
the base no longer denies what it saves.

**Nor does a target's config.** The seventeen `Bash` denies the base dropped
that day, these fifteen and the `*--no-l*` and `*--output*` ones *Prefix
grants and wildcard denies* names, are `RETIRED_DENIES` in
`.harness/render.py`, and a config that still lists
one renders without it: blueprint-frontend's kept the raw merge and
worktree-remove denies, its suite on `main` asked for them, the synced one
for their absence, and the drift gate refuses a config edit the settings do
not follow, so neither side could land first (#861). `render_settings` adds
and never removes, but for this; the target drops the dead rows from its own
config when it chooses, and `test_render.py` holds the list off the base.

- **What it reads.** `git reset --hard` and `--merge`; `git clean` but a dry
  run; `git checkout` of a path, with `--` or without, and with `-f`,
  `--force`, `--ours` or `--theirs`; `git switch` with `-f`, `--force` or
  `--discard-changes`; `git restore` of the working tree; `git rm -f` but a
  dry run or `--cached`; `git mv -f` but a dry run; `git merge --abort`,
  which is `git reset --merge` while a merge is in progress;
  `git stash drop` and `git stash clear`;
  `git worktree remove`; `git branch` with `-d`, `-D`, `--delete`, `-m`,
  `-M`, `--move`, `-f` or `--force`, and a copy forced by `-C` or by
  `--copy` or `-c` beside `--force` or `-f`, which saves the target it
  overwrites, and with `-r` or `--remotes` beside a delete the
  remote-tracking tip it names; and a `git push` forced by `-f`, `--force`,
  `--force-with-lease` or a `+` refspec, or deleting by `-d`, `--delete` or
  a `:branch` refspec. The argv is read by `git_argv_guard.py`'s own
  functions, so `-C`, `--git-dir`, `--work-tree`, `cd` chains, `env -C` and
  a shell's `-c` script resolve as the guard resolves them. So are a command
  in a `$(…)` or backticks, a script a shell is given by a heredoc, a
  here-string or a pipe, and a command behind an assignment whose value is
  unread, as in `X=$(date) git reset --hard`; a script whose directory the
  line does not show is read from each directory the line stands in. Without
  `--`, a
  checkout's operand counts as a path when it exists where git would look for
  it, when it holds a glob, a leading `:` or braces but a revision's `@{…}`, or
  when the hook cannot read it, as with a variable or what `xargs` supplies; so
  `git checkout "$branch"` may save a tree it would not have lost, and
  `git checkout main` saves nothing.
- **A branch the line does not spell.** A variable is read only where
  `expanded_target` in `git_argv_guard.py` can fix its value, as in
  `b=feature; git branch -D "$b"`. Any other, a substitution, a glob, braces,
  `@{-1}` or what `xargs` supplies may name any branch, so the tip of every
  local branch is saved, each as a ref of its own. The one checked out is
  left out, since git refuses to delete it, unless the line names `switch`,
  `checkout` or `worktree` and so may leave it first. A stash entry it cannot
  read saves every entry the same way.
- **A stash made or uncovered on the line** (#1570). The hook reads the list
  once, before the line runs. So where a line both stashes, by `git stash`,
  `push` or `save`, and drops or clears, the working tree is saved first, as
  `stash-push`, with its ignored files where the stash takes them by `-a`.
  Where a drop stands beside another command that changes the list, a second
  drop, a push, a `pop`, a `store` or a `git stash branch`, or in a line with
  a loop, `xargs` or a function, its index may mean another entry by then, so
  every entry is saved, as for a clear. So is it where a line pops an entry
  and then discards a working tree, and there what the line stashed is saved
  too, since it may be popped in another worktree. A line that only stashes or
  pops saves nothing.
- **A worktree the line does not spell.** Where the path `git worktree
  remove` is given is unread, as from a loop's variable or `xargs`, or is no
  linked worktree's, as with a glob, every linked worktree that is not at
  rest is saved, under refs of its own.
  At rest is on a branch and clean, with no ignored file, none marked
  `skip-worktree` or `assume-unchanged` on the disk and no nested
  repository, and such a one costs three git calls. Past the budget below
  the removal is refused, and the reason asks for the worktree by its path.
  The last components of one worktree's path name it as they do to git, which
  reads them before a path, so a worktree of either reading is saved; where
  they end several, git takes them for none and so does the hook.
- **What it saves.** For a working tree, a commit of everything tracked and
  untracked but not ignored, save as the next entry says, built through a
  temporary index that starts as a copy of the real one (`GIT_INDEX_FILE`,
  `git add -A --sparse`, `git write-tree`, `git commit-tree` with `HEAD` as
  parent), so the real index and the tree are untouched; `git worktree
  remove` saves the worktree it names, not the one the session stands in. For
  a branch, a stash entry or a pushed ref, the tip about to go:
  `refs/heads/<name>`, the entry, or the remote-tracking
  `refs/remotes/<remote>/<branch>` a push replaces, which is the tip this
  checkout last fetched rather than the server's. Each is stored as
  `refs/rescue/<UTC stamp>-<class>`, and a clean tree writes no ref but as
  the next two entries say. One tree that a line spells two ways, or reaches
  from two directories, is saved once for each class of command.
- **The ignored files a command deletes** (#1466). `git clean` with `-x` or
  `-X` and `git worktree remove` delete them, so the commit holds them too:
  for a clean, those `git clean -n` lists under the line's own options and
  paths, and every one where a path is unread, comes from `xargs` or is on
  another machine, or an `-e` pattern is unread, an unquoted glob or, on
  Windows, opens with `/`, which Git Bash rewrites, so that it spares
  nothing; for a worktree, all of them. Past 5000 files or 64 MB, which take
  about ten seconds to add on a Windows laptop, the command is refused,
  naming the directory that holds most: what can be made again is deleted by
  name first, or spared from a clean by `-e`. `.claude/cache/codebase-index/`
  alone is left out unsaid, since the harness builds it again. So an ignored
  `.env` or `.claude/settings.local.json` goes into the rescue ref, and with
  it into the weekly bundle, for as long as *Retention* keeps the ref.
- **What a plain `git add -A` would pass by** (#1576). The index's own tree
  is a second ref where it differs from both the working tree and `HEAD`, so
  a version staged and then changed or put back is kept. A file marked
  `skip-worktree` or `assume-unchanged` is saved as it is on the disk, its
  mark cleared in the copied index alone; one a sparse checkout leaves off
  the disk keeps its mark, or it would be saved as deleted. The copied index
  keeps the real one's time, by which git tells an edit made in the tick of
  the last `git add`. `git worktree remove` of a worktree with nothing else
  to save keeps its detached `HEAD` where no branch, remote-tracking ref, tag
  or stash holds it; a rescue ref does not count, since it ages out.
- **What it prints.** One stderr line for each ref, naming it and the
  `git-rescue.sh restore` line that gets it back, one naming each nested
  repository whose files are in no copy, and no decision.
- **Where it fails closed.** On the snapshot alone: a class it recognised
  whose ref cannot be written refuses the command, with git's reason, and so
  does a forced or deleting push with no remote-tracking ref to save, whose
  remedy is a fetch, or, for a branch the remote does not hold yet, a push
  without force. Each git call shares one 45-second budget, under
  the 50 seconds the launcher gives the `Bash` guards together
  (*The guard launcher*), and a snapshot that overruns it is refused with its
  own reason rather than left to that limit. A command it cannot read is not
  its business, as *The guards' threat model* says of every guard, so a crash
  while reading admits the command and leaves its traceback on stderr.
- **Whose repository.** It runs git in the project's own repository alone,
  the one `CLAUDE_PROJECT_DIR` or else the session's directory belongs to,
  with its linked worktrees, and in that with `core.fsmonitor` off. Another
  repository's config or attributes can name a program `git add` starts,
  and the hook runs before the permission prompt, so a command aimed at
  another repository is admitted unsaved: running that program would be
  the hook acting before the owner answers. A path on another machine, in
  `-C`, `--git-dir`, `--work-tree` or the worktree removed, is never
  opened at all, as criterion 4 of *The guards' threat model* requires, nor
  is one a `.git` file points at (*Paths on another machine*).
- **Which git it runs.** The one the sed guard would (*The sed line-ending
  guard*, *Which git it runs*): Windows looks for a bare `git` in the
  current directory first, where a checkout can carry a `git.exe`. With none
  on `PATH` outside the session's own directories nothing can be saved, so
  the command is refused.
- **Retention.** The `refs/rescue/*` of the newest 200 runs that wrote one
  in a repository are kept, and older ones are deleted in the same run. A run
  that saves every branch counts as one, so it pushes no earlier work out.
  The weekly bundle of every repository takes `--all`, so they reach the
  off-machine copy.
- **What it costs.** A command with no word naming git, or none naming one
  of the subcommands above, leaves before the argv reader loads, so
  `git status` pays two searches; the times measured are in the pull request
  that added the hook.
- **Getting it back.** `bash .claude/scripts/git-rescue.sh list` prints each
  ref with its class and age, `show <ref>` its `git show --stat`, and
  `restore <ref>` checks it out, detached, into a new worktree under the main
  checkout's `.claude/worktrees/`, never into the tree it runs in.
- **What still refuses.** `main` is out of reach in every spelling:
  `guard-git-argv.py` refuses a force push or a deletion of it, the base
  keeps every deny that names it, and the ruleset and the managed settings
  refuse it again. A merge past its checks is the ruleset's to refuse, since
  `ruleset-check` admits no bypass actor. A forced or deleting push onto
  anything but a branch, a tag among them, is refused by the guard, since
  the hook keeps branch tips alone. `git push --mirror`, `--all` and
  `--prune`, and a cluster of short options such as `-fu`, are still
  refused as options the guard does not recognise.
- **Residuals.** `git-worktree-remove.sh` runs git from inside a script,
  which the hook does not read, so the ignored files of a worktree it removes
  are in no copy; `/ship` and `/dispatch` run it once the branch has landed.
  An option a variable or `xargs` carries, as in `git clean $flags`, is not
  read as `-x`.
  The hook runs for `Bash` alone: `guard-git-argv.py` refuses every
  `PowerShell` command that names git, so a snapshot there would precede a
  command that never runs. `git worktree add -B` and `git checkout -B`,
  which reset an existing branch, `git rebase`, `git commit --amend` and
  `git filter-branch` are not read; the reflog holds what they move until
  it expires. A snapshot is as current as the hook's run, so a write between
  the hook and the command is not in it. A nested repository goes in as a
  link, so its files, and the commits only it holds, are in no copy: adding
  them would run git under a config the hook does not trust. The command is
  let run all the same, and the stderr line and the commit's message name
  each one. One with no commit yet cannot go in even as a link, so `git add`
  fails and the command is refused with git's reason. An index in conflict
  has no tree, so its stages are not saved; the working tree, conflict
  markers and all, is.

## Git argv guard hook

**What closed it is the second of the two things named here as owed: a rule
over the executed argv rather than the typed string.**
`.claude/hooks/guard-git-argv.py`
is a `PreToolUse` hook on `Bash` that resolves the command the way the shell
would — quote removal, heredoc bodies, comments, line separation and, since
#183, redirections — and judges the argv that is left, so the fragments are
rejoined before anything is compared and the dodge stops working.
**It reaches further than any rule could**, and that is the part worth carrying:
hooks run on every tool call in the loop, including the read-only `git` forms
the harness waves through as promptless built-ins, where no allow or deny rule
is consulted at all. Measured, not read — the docs do not say so, and a
`git log --out''put=` probe was refused by the hook with no file written.

**The hook is a launcher, and the judging is in `git_argv_guard.py` beside it**
(#769). A script Python runs is compiled on every run and a module it imports is
compiled once, its bytecode kept in a `__pycache__` directory beside it, so
importing the body took the compile of its 4300 lines out of every Bash call:
about 30 ms of 135, measured locally. The launcher clears the host's
`PYTHONPYCACHEPREFIX` and `PYTHONDONTWRITEBYTECODE` for that import, since the
first would keep the bytecode in a host-chosen directory outside the
checkout, which no review reads, and the second would compile the body on
every call again. A body that will not import refuses the
call, as a crash inside it does. The kept bytecode is no wider an opening than
the source: an editing tool reaches both alike since the `.claude/hooks/**`
deny was lifted (*Edit denies and agent self-protection*), and an interpreter's
own write reaches it as it reaches the source.
Python recompiles it when the source's recorded size or time differs, and a hand
that could plant a matching `.pyc` could rewrite the hook. Hash-checked bytecode
would not narrow that: the hash is of the source, which the planter can read,
and the loader trusts the flags the `.pyc` itself carries. `path_grammar.py`
stays compiled in place, since a file that short costs little to compile.

The `--upload-pack`, `--receive-pack` and `--exec` denies stay beside it as
defence in depth; the `--output` deny went on 2026-12-06, when the hook began
judging an `--output` or `--output-directory` path as it judges a `>`, so one
into a denied tree is refused and any other admitted. **A substring deny over
a shell command string can never be more than a speed bump**, which is still the
generalisation worth carrying past this one flag — what changed is that the
speed bump is no longer the only thing there.

**The hook's own residual, stated rather than left to be found:** `shlex`
resolves quoting and not expansion, so a flag assembled at run time —
`F=--upload-pack=x; git fetch $F` — arrives as the token `$F` and is not
seen. Closing that needs the argv after expansion, which no hook is given.

**This paragraph once claimed more than that, and a reviewer was right to say
so.** "Every spelling a caller can type literally" was false while
`git log "$(git push origin +HEAD:main)"` was one `shlex` token and two commands
to the shell — a command substitution is *executed*, not quoted away, and
calling it inert because it survived tokenisation intact is the same mistake as
reading a heredoc body as an argument list.

**That sentence then said both were closed, and they were closed in two
functions that disagreed with each other.** The stripper knew a heredoc body
was data; the extractor ran on the raw string ahead of it, with a quote tracker
of its own and no notion of heredocs or comments. So a substitution inside a
`<<'EOF'` body was refused although the shell never expands one there, and a
substitution inside a bare `<<EOF` body was **admitted** although it does — an
apostrophe in the body being an opening quote to the extractor and an ordinary
character to bash. Raised in review; both directions verified against the guard
as shipped, and the bash behaviour measured rather than argued.

**A second one was found while fixing it, one layer down and the same shape.**
`shlex.shlex` sets `commenters = "#"` and honours it at any character position,
where bash starts a comment only where `#` begins a word — so
`git log --grep=#x ; git push origin +HEAD:main` tokenised to three tokens, the
push left with the comment, and the hook reported no offence at all. Measured
under bash with a `git` shim: both invocations run.

Both are closed by giving the guard **one** model of where the shell expands
things — `expandable_regions`, over the quote-and-comment-aware scanner the
heredoc opener already used — rather than a second model per function. Command
substitution is now judged wherever bash would perform it and nowhere else.

**And then the bound was wrong for a fourth reason, which had nothing to do
with the shell at all.** Every version of this paragraph has named the residual
in shell terms — quoting, then expansion — while `git -c` sat one layer up:
`git -c "alias.x=!echo PWNED" x` runs the echo, and git executes a long list of
config keys besides — `core.pager`, `core.editor`, `core.sshCommand`,
`core.hooksPath`, `diff.external`, `credential.helper`. Measured in a scratch
repository. The hook admitted every one of them, because they are ordinary
arguments to an ordinary `git`, and nothing about the SHELL is involved. The
option was refused outright, in the global position only, since `-c` after
`commit` means "reuse this message" and breaking that is how a guard gets
turned off. On 2026-12-06 it was narrowed to an allow-list of keys that run
no program and load no config: `user.name`, `user.email`, `core.autocrlf`,
`core.quotepath`, `core.longpaths`, `color.*`, `advice.*` and a few more,
with `credential.helper` admitted empty and `core.editor` as `true` or `:`.
A `-c` or `--config-env` in any spelling setting any other key is refused,
`include.path`, `core.editor`, `gpg.program` and `filter.*` among them, and
`--config-env` passes only a key inert at any value, since its value is an
environment variable the hook cannot read. A list of the keys that run
something was the first draft and was dropped for the reason the push
deny-list was: it trails git, and a key nobody listed would run. The window's
`-c` lines were nearly all `user.*` and `core.longpaths`, which now pass.

**So state the bound as what has been looked for, not as what is left.** The
residual named today is what the shell **computes** rather than what a caller
writes, and it has two measured shapes: a flag or command assembled from a
variable (`F=--upload-pack=x; git log $F`), and a substitution whose OUTPUT
becomes the command line (`sh -c "$(echo 'git push origin +HEAD:main')"`).
Closing either needs the argv after expansion, which no hook is given. Both
are pinned as **admitted** in the suite, because a residual nobody can run is
one the next reader assumes was closed.

Three earlier versions of that sentence were each falsified by a spelling
nobody had gone looking for, and the pattern is that the bound gets narrower
every time somebody probes rather than reasons. **It is a claim about the last
search, not a proof.**

**Three ways round it had nothing to do with git's grammar.** The hook read its
event as text, and Python reads a Windows pipe in the ANSI code page, so a
command carrying a character whose UTF-8 bytes include one cp1252 leaves
undefined raised before anything was judged, and landed in the branch that
admits a malformed event. The argv guard now decodes the bytes as UTF-8, as
the other hooks do, and refuse an event that is not UTF-8; an event that is
UTF-8 but not JSON is still admitted, the one argued fail-open. The hook was
registered on `Bash` alone, so git through the PowerShell tool was judged by
nothing here: a second registration sends PowerShell calls to the git guard,
which parses Bash's grammar and not PowerShell's, so it admits a PowerShell
command only as one of a few read-only cmdlets over plain words that do not
name `git`. A quote, an escape, a variable, a call, a separator, a wildcard or
any other first word refuses it, because each is a way another interpreter, an
encoded command or a computed name could run git unseen, and a list of
launchers would trail PowerShell's. A backslash is admitted, as a Windows
path's separator: PowerShell's escape is the backtick, and the other
interpreters that read a backslash as one are first words already refused.
And a heredoc with no closing line, whose body then fails to tokenise, is
refused outright, as an undecodable delimiter is, and the untokenised
fallback now refuses whatever reaches it, because a line is easy to make
untokenisable on purpose, bash runs the lines before the one that breaks, and
no crude check reads git's options or sees a name that case, a glob or an
expansion builds. The cost is a rephrased command where bash would have run
one `shlex` cannot read.

**An `Edit(...)` deny binds the editing tools, and `Bash(ls:*)` is granted, so
the guard judges the same write past them.** A redirection and a writing verb
(`cp`, `mv`, `rm`, `tee`, `sed -i` and the rest of `WRITING_VERBS`) are held to
this target's own denies, read from `.claude/settings.json`, so `.github` is
protected only where a target denies it. The examples below name `.claude`, as
a target that denies it would read them; under the base alone, which has
denied only the git directory since 2026-12-06, each holds of `.git`.
A path is anchored at the root of the
checkout that holds it and folded for case, which leaves `payload/.claude/…`,
`staging/.claude/…`, `.claude/worktrees/` and `.claude/cache` writable, and a
link is judged where it lands. A verb that takes a tree whole, `rm`, `mv`,
`rmdir`, `shred` or a copy into a directory, is refused a directory below the
checkout root that holds what a deny names as well, so `rm -rf .claude` is
refused and `.claude/worktrees/x` and the root itself, `rm -rf .`, are not. What
a copy or a move puts into a directory is judged by the name it lands under, so
`cp notes.md .claude/` is admitted and `cp -r /tmp/hooks .claude/` is not; a
glob or brace source has no known name, and `-T` lands on the directory itself,
so each is judged as the whole directory.
`~` and the variables this process shares with the session are expanded and
judged, and so is a variable the line assigns a literal path itself: once, in
a run of assignments alone ahead of any subshell or compound command,
starting a list, in no pipeline or background job and before any use, its own
redirections included, with the name spelled nowhere else, in a word holding
no single quote or backslash, so `S=/tmp/x; cp -r . $S/` is judged as
`/tmp/x/` (#849). A line that may assign a name it never spells expands none:
one that sources, evaluates, sets a trap, defines a function, holds
arithmetic (`((`, `$[`, `[[`, a subscript holding an expansion or any `${`
but a plain `${NAME}`), runs a command word it cannot read or one an
expansion, glob or brace computes, or a builtin taking a name as a word,
`declare`, `read` or `printf` among them, and one that names `IFS`.
A literal `cd` is followed, through a subshell's end as well. A
`cd` bash may not make, one that can fail before a `;`, one `||`, a branch or a
loop can skip, one in a pipeline stage or backgrounded, `pushd -n`, or one under
`!`, leaves the directory before it possible too, and a relative write is judged
from every directory the shell may stand in; only the runs after `cd X &&` are
judged from `X` alone. A writing verb behind `env -C DIR` or `--chdir` is
judged from `DIR`, and a script behind one from `DIR` as well; where `DIR`
cannot be read, or `-S` may hold it, the verb is judged from no directory
at all, so only an absolute operand is placed. Each `find -exec` command
starts again from find's own directory. In a command with a loop every run
is also judged from every directory one walk of it reaches, so a relative
`cd` the loop repeats is followed once, not on each pass, and that is a
residual.
A script a shell, an evaluator or a substitution runs is judged from every
directory its outer command stands in, so
`cd .claude && bash -c 'ls > settings.json'` is refused, and so is the rarer
command that would place the write there only from a point it never runs at.
Past `MAX_STANDINGS` directories a write or a script is refused rather than
judged, and past `MAX_EXTRA_JUDGEMENTS` judgements beyond one a run, a write,
counted over the whole command before any write is judged, since each
judgement reads the disk.

**The same check holds three more writes, each narrowed by what agents type.**
`find` is judged by what it writes: `-delete` as `rm -r` from each start, so
`find .claude/hooks -delete` is refused and `.`, no start and `-files0-from` are
not, and `-fprint`, `-fprint0`, `-fprintf` and `-fls` by their file. `git rm`,
`git mv` and a checkout or a restore from another commit are held from a
literal `-C`, in a main checkout alone: in a linked worktree each is in the
pull request's diff, and the replay found agents typing all three there. A
restore from `HEAD` or the index, `--staged`, `--cached` and a dry run are not
held, since each leaves the file what it was. And `rm`, `mv`,
`rmdir`, `shred` and `unlink` are refused the filesystem's root, the home
directory and a strict parent of the checkout, a trailing `/*` read as the
directory, so `rm -rf ..` and `rm -rf ../*` are refused from the root, and
`rm -rf .`, `rm -rf ../foo*` and `mv notes.md ..` are not.

**On Windows a path is read as Git Bash's own.** `/c/x` is `C:\x`, and `/tmp`
is the user's temp directory by the registry's `TMP`, then `TEMP`: Git Bash
mounts it once for the user, so in a dispatched session, whose `TEMP` is a
private scratch, `gettempdir()` names another place, measured on 2026-12-26
(#1467). The staged read takes both as temp roots; the denies and the
dispatcher's state take the session's own alone. Any other `/name` is in Git's
install directory: it places no file, and one copied from there lands under
its own name.
A mount the first Git Bash process made under another `TEMP` is not seen, a
residual. `rescue-snapshot.py` reads its paths through the same function.

**A git a wrapper runs writes as a bare one does.** An `--output` and the
three writes above are read from each git of a run, so `timeout 60 git …`
is judged, and `env -C DIR git …` from `DIR`. A run a reader or a printer
leads, as `grep -rn git docs`, runs none of its words and is not read for
one.

**Quotes and names are read as bash reads them.** A path quoted whole is the
one file it spells, so `rm "a*.txt"` is not judged as a glob, but for a git
pathspec, which git expands itself. The `install` a package manager in
`PACKAGE_MANAGERS` takes as its own subcommand is no coreutils `install`;
behind its `run` or `exec` it is. A write to a Windows device name, as `> nul`, is refused with
`/dev/null` named instead: Git Bash makes a file of that name, which Windows
then takes for a device. Its removal, the clean-up, is admitted.

**What it cannot read it admits, and that is the narrowing, not a gap.** An
unknown variable, a computed operand, or a relative target after `cd X &&`
where nothing can read `X` is admitted: `> "$var…"` was typed 523 times,
`cd x && … > y` 736 and `cp "$a" "$b"` 107, so refusing them is the false
refusal *The guards' threat model* files. An expansion's readings, which
exist to find a hidden program, place no file, and neither does a script nested
in one; the verdict cache keeps the two kinds of verdict apart. The list of verbs trails the
programs that write: `curl -o`,
`rsync`, `tar -x`, `patch` and an interpreter's own writes are not on it, and
that is a residual. A write under `.claude/worktrees/<name>/` is judged as that
worktree's by its place, with a `.git` left there or not, since it lands in that
directory; git run in one with no `.git` file acts on the main checkout, so a
`-C` into it is held as one into the main checkout, a directory not yet on
disk included, since an earlier `mkdir` on the line can make it bare. A checkout
under the temp root that the
session is not standing in is not this target's: mutation proofs write there,
which the replay of backend's transcripts found.

**Six lists reach what the flag check above did not.** The short spellings of
the flags that run a command, keyed by subcommand because a letter means
something else on another; `bisect run` and `submodule foreach`, which run
their operand; `--strategy` and `--template`, per subcommand; `--ext-diff`,
`--textconv`, `--extcmd` and `--open-files-in-pager`, with `--text` read as the
option it is; `filter-branch`, `send-email`, `instaweb`, `daemon`,
`http-backend`, `web--browse`, `difftool` and `mergetool` refused whole, with
`send-pack`, `http-push` and `receive-pack` beside `subtree push`, which update
a remote ref past every check a push gets; and writes of a subset of the keys
that run a program, `alias.*`, `core.pager`, `core.hooksPath`,
`core.sshCommand`, `diff.external` and `*.cmd`, the `git -c` keys refused
above made persistent. It is a subset by hand:
`core.editor`, `credential.helper` and every other key stay admitted, with a
read and a removal, since refusing the option whole here would stop
`rerere.enabled`, which this harness's own rules set. Those are lists and not an
allow-list of subcommands, which would refuse `git ls-remote`, `git config` and
`git stash`, typed hundreds of times. `xargs` is refused only in front of a
push, whose destination it supplies unseen; a fetch is refused its `-f`, `-u`
and a `+` refspec onto a branch, which discard local commits under a read's
grant, and a destination a plain fetch would not write, but origin's branch onto
its own tracking ref, `refs/heads/main:main`, and a pull request's
`pull/<n>/head` onto `refs/remotes/pr<n>`, a name no remote fetches into and
no sweep or review reads (#843); and `git pull --ff-only` any option that
overrides it.

**Two refusals are traps, not attacks**: the command does what it says,
and what it says loses work. They are the honest mistakes *The guards'
threat model* above is scoped to, and its criterion 3 holds for them as for
any check, so a false refusal by one is filed. A third, a `git push` piped
and chained by `&&` or `||` with no `set -o pipefail`, which runs what
follows on a failed push, went on 2026-12-06: it lost nothing, since the
session reads the remote before it merges, and it was refused 30 times in a
fortnight. `git update-index --cacheinfo` with a literal mode drops or adds an
executable bit unseen on Windows, refused unless the command carries
`--add`, which stages a path the index lacks and is admitted because the
guard cannot see whether the index holds the path; and
`git reset --soft` to a remote-tracking ref recommits over whatever another
session's fetch moved in. Each is refused
because the guard can see it from the command's text, and each message names
the form that works, so the remedy arrives at the refusal rather than in a
memory (`docs/harness/pitfalls.md` holds the traps no guard can see). The
refusal of a heredoc handed to a shell names the same kind of remedy: a
script's input goes through `< <path>`, written with `Write`.

**Why the hook is shaped as it is.** The deny list's `--output` spelling, gone
since 2026-12-06, was one case of a general limit: a permission rule matches
the typed string and the shell executes an argv. The push half of the hook is
an allow-list, because a deny-list of dangerous spellings trails git's grammar —
`--force-with-lease=<ref>`, the abbreviation `--for`, the bundle `-fv`, `--all`
and `--mirror` with no refspec to inspect, a wildcard destination that includes
`main`, and `git push origin HEAD`, which names no destination, each walk past
one — so a push is refused unless one remote, one refspec that names a
destination and options from a fixed set are all recognised. The set holds
`-f`, `--force`, `--force-with-lease`, `-d` and `--delete`, and a `+` or
`:branch` refspec passes, since the rescue hook saves the tip they replace;
a destination of `main` is refused forced, deleted or plain. What a
value-taking flag is depends on the subcommand (`-m` takes a value for `commit`
and none for `log`), so the map is consulted per subcommand and skips nothing
by default: not skipping costs a false positive, skipping wrongly a bypass, and
the map is load-bearing for false positives only. The hook answers with the
deny JSON at exit 0 rather than exit 2, because the JSON carries a reason the
caller can read and a guard that refuses without saying why gets worked around
rather than fixed. A `-c` after `commit` and a `-c` before the subcommand are
told apart by where they stand, since refusing the first would break an
ordinary commit. Git accepts any unambiguous abbreviation of a long option
(`git fetch --upl=<cmd>` runs the command), so the forbidden-flag test runs
both ways, the element starting with a flag and a flag starting with the
element, and an abbreviation of something harmless that prefixes one is refused
too, which is the direction to be wrong in.

**The parser reads a command in the order bash does.** A heredoc body is data
the shell hands to a command, so it is removed before anything tokenises, and
in one pass of the quote scanner that opener, body and closing line share:
feeding spans back between whole passes recovers one body per pass, which is
quadratic, and a timeout refuses an honest command. An opener counts only in
executable position, so `git status # <<EOF` does not delete the next line. A
delimiter is a shell word read as bash reads it: `<<E"OF"`, `<<'EOF'` and
`<<\EOF` name `EOF` and take their bodies verbatim, only a wholly bare `<<EOF`
expands, a newline after `<<` is not a heredoc, and a delimiter read short or
long shifts the body over a command line. One this file cannot read exactly, an
ANSI-C fragment with an escape it does not decode or a locale-quoted one, opens
no body, so the following lines are judged as commands and a delimiter read too
long cannot swallow them. A reading that rewrites expansions skips a quoted
body, where a `${x:-EOF}` line would otherwise become an early terminator, and
does not skip an unquoted one, where bash expands and removes a line
continuation too. The same scan reads the order of the passes: heredoc bodies
and comments go once, ahead of both paths, because each is data on every path;
redirections go outermost, because one inside a body or a comment is not
performed; and continuations join after comments, because a backslash ending a
comment continues nothing.

**One model of quoting, and one parse of a word.** Every scanner reads quotes,
comments and escapes through `_quoting`, the one model, directly or by way of
its adapters `quote_states` and `shell_positions`: a copy that misses a form,
`$'…'` for one, leaves its pass a quote out of step and `$( )`, `${x:-push}`, a
continuation or a nested substitution then walks past the pass meant to catch
it. Where a scanner must know where an escape sits it keeps its own backslash
branch: a continuation join deletes the pair and an expansion rewrite copies it
through. A substitution body is re-parsed as a fresh command line, so the
closer of `$(`, and of Bash 5.3's `${ cmd; }` and `${| cmd; }`, is found over
the body alone, with quotes tracked: absolute positions would mark the whole of
`"$(printf x)"` as double-quoted, and a raw paren count closes
`"$(printf ')'; git push origin +HEAD:main)"` at the quoted one. The function
substitution is closed whether or not the host's bash supports it, because an
exemption resting on a version expires silently. A process substitution is
extracted as a command wherever bash performs it, including where the
redirection strip would consume it as a target, and not in a heredoc body,
which performs no process substitution. A redirection is removed whole, target
included, so what remains is the argv bash passes: the descriptor in
`2>&1` is bash's own token and `shlex` would otherwise count it as a refspec,
while one in `echo foo2>x` is part of the word. The strip and `stdin_scripts`
share one parse of a word, because two disagree: ending a here-string at the
first metacharacter yields `$` as the script of
`bash <<<$(printf 'git push origin +HEAD:main')`. A substitution is part of
the word, an unbalanced opener stops it, and a word never begins at `(`,
since `echo <(git push …)` is a process substitution that runs. An unquoted
newline becomes `;` before tokenising, because `shlex` reads it as whitespace
and every line of a script would join the run before it, so a push after an
`echo` would be exempt as data. One after `|`, `|&`, `&&`, `||`, `(` or a `{`
where a command stands becomes a space instead (`carry_lines`), past the blank
lines, comments and heredoc bodies between, since bash reads the command on.

**Readings of an expansion are bounded by what is written.** The special
parameters `$@`, `$*` and `$!` are empty in the shell the commands run in, so
`git $@push …` closes up into the push; `$#`, `$?`, `$$`, `$-` and `$0` expand
to something and cannot join two words. An expansion is deleted only where it
is glued into a word, whose boundary is whitespace, a metacharacter or the end
of the string and never a quote (`git $x'push' …` runs the push):
`git push origin $BRANCH` is traffic written here, and deleting a whole word
would refuse it for naming no destination. A command substitution is deleted
rather than tokenised, because one that prints nothing joins the words around
it while `shlex` emits its parentheses and ends the run there, and both
readings are judged. A `$'…'` or `$"…"` has no rule in `shlex`, so `$'git'`
would tokenise as `$git` and skip every check; the escapes are decoded rather
than refused so that `grep -n $'\t' file` passes, and the list of known escapes
only sizes the honest traffic admitted, because an unknown one refuses. Neither
form is a quoting form inside double quotes, and its closer is escape-aware so
that `$"\"'"` is not read as opening a single quote.

A `$((…))` is arithmetic, so it is not judged as a command, only the
substitutions it holds; one that holds a quote, a backslash or a newline still
is, which can only refuse more. A quote that a `"${…}"` holds as text, as in
`"${a//\"/}"`, ends no word, though `shlex` would pair it with the next.

**A script for `powershell`, `pwsh` or `cmd` is judged for its git alone.**
Their grammar is not bash's, and a `$_` or a `C:\x` read as bash would refuse
honest work. So `foreign_git` cuts an inline `-Command` or `/c` script at that
shell's own separators, quotes and escapes, keeps each run from its git on,
where no printer or reader leads it, and the directory changes, and hands
those on as bash. A git named by a
variable or held in an `-EncodedCommand`, one past a `#` that opens a comment
in the middle of an expression, and what the rest of the script writes, are
not seen, a residual; a `-File` is a script on disk, read
no more than a `.sh` is. The PowerShell tool keeps its own check, above.

**What feeds a shell, and what is data.** A heredoc belongs to the run that
opens it and its bytes to whatever is downstream of the pipe, and only a `|`
carries stdout onward, so `||` ends the walk to a shell. A pipe is not an
adjacency, since a printer writes into a shell through any number of stages, so
runs are grouped by pipeline. A group hands the pipe on: every run in it reads
what is piped into it, and what each writes goes down the pipe after it. An
`if`, a loop and a `case` do the same, and a here-string or heredoc on a group
or on one of those reaches every shell inside. A shell in a substitution reads
the pipe of the run the substitution is a word of, quoted, as in
`… | cat "$(bash)"`, or in backticks alike. The join of a printer's argv is not
the bytes it writes, and where the two differ the join is the safe-looking one:
`printf 'git p%ssh origin +HEAD:main' u | bash` runs the push while the join
reads as harmless, and reproducing `printf` is a specification this file will
not carry. The leading word of a run, not where `git` sits in it, decides
whether it is an invocation, because a wrapper puts the real command in the
middle; `DATA_ONLY_COMMANDS` is an allow-list because the converse fails open on
the first wrapper nobody listed. A token made wholly of punctuation ends a run
whatever it is glued into, so in `git log -1; (echo ok);git push …` the push
stays out of the `echo` run.

**A wait over a subagent's files is refused by the same hook.** `agent_wait`
refuses a command that names a subagent's `tasks/<id>.output` or a path under a
session's `subagents` directory and also waits: a `sleep` a shell or a script
runs, a shell's `while` or `until`, a followed `tail` or a `Get-Content -Wait`
(`docs/harness/token-rules.md`, *Waits*). Nothing is lost by such a command but
time, which is why this is no row under *Destructive classes*. It reads the
text rather than the argv, because the wait usually stands in a script a
heredoc writes. A plain read is admitted, and so are a `for` over the files and
a `while read` over their lines. Over the 64,770 Bash commands sessions ran on
one machine in the fortnight to 2026-12-27 it refuses the ten that waited so and
no command that did not, but for one that quoted this check's own cases. Among
the waits it does not see are one in a script an earlier call wrote, whose text
the command does not hold; one over `tasks/*.output`, which may be a shell's as
well as an agent's; and one over a background shell's output, which the rule on
waits leaves to the session.

**Cost and failure direction.** Nested readings and extracted substitutions
each recurse onto a string barely shorter than the one they came from, so a
short `$( echo ${a:-{z,X}} )` nest would run past the launcher's 50 seconds,
which refuse the command without judging it; the verdict
cache, keyed by the string and the directories it is judged from, is what
keeps the cost finite. It holds the
verdict, not the visit, since remembering only that a string was seen returns
no refusal the second time it appears, and a string reached inside its own
evaluation is recorded as no verdict first so a cycle ends. Within one verdict
the scans that several checks ask of the same line or word, its heredocs, runs
and literals among them, are read once and shared (`verdict_read`): repeated,
they read each character of a long line some 35 times. The scanners as a
whole grow faster than linearly: measured, 200,000 plain characters took 6
seconds and 1,000,000 took 58, against a default timeout then of 60. So a
command past `LENGTH_BUDGET` is refused before any scan runs, at once and with
a reason; the launcher's shared budget holds that refusal
against the guards that run after this one (*The guard launcher*).

## The ext transport and pinned grants

**The `::` in a value collides with the `:*` suffix syntax, and the collision
fails silent in one direction and loud in the other.** `Bash(git *ext::*)`
passes settings validation and then matches nothing, because the trailing `:*`
is consumed as the prefix-wildcard form and the literal becomes `git *ext:` —
a probe of `git log -1 ext::foo` ran clean under it. Writing `Bash(git
*ext::**)` to dodge that is rejected at startup: *"The `:*` pattern must be at
the end."* So **`ext::` cannot be expressed in a Bash rule at all**, and the
transport is closed on the allow side instead — **and the two grants do it by
two different mechanisms, which an earlier revision of this paragraph ran
together.**

**Since #30 it is also closed on a third mechanism, and that one is not a
rule.**
`.claude/hooks/guard-git-argv.py` refuses an argv element containing `ext::` on
a git subcommand that takes a **repository** — `fetch`, `clone`, `pull`,
`push`, `remote` and their neighbours. **Not every element after `git`**, which
is what this sentence said until the scoping landed and did not reconcile it:
the transport is only meaningful where git expects a repository, and judging it
everywhere made a branch name or a path carrying the sequence indistinguishable
from a use of it — a commit body arguing about the transport included. A hook
is not bound by the pattern grammar at all,
which is why it can express what `Bash(...)` provably cannot — and the whole
argument below about which grant pins what remains worth reading, because a
hook is one file and defence in depth is the reason the allow side was narrowed
in the first place.

`Bash(git fetch origin:*)` **pins the remote**: a literal remote name occupies
the repository position, so a URL never reaches it. That is the control the
sentence describes, and it is real. It says nothing about the refspec after
the remote, whose destination writes a ref: `git_argv_guard.py`'s
`refspec_offence` admits only `refs/heads/main:main`, a `refs/heads/<name>` of
origin onto its own tracking ref and a tag onto itself, for a fetch and for a
pull alike, and refuses `--refmap` on both and a fetch's `--stdin`. Each source
is named in full because a short one takes origin's same-named tag first, which
is also why `push_offence` refuses `refs/tags/<name>`, a bare `tags/<name>` and
`refs/<name>` for a protected branch's name, and admits no `--follow-tags`,
whose tags it cannot read.

`Bash(git pull --ff-only)` pins **nothing** — no remote name appears in it at
all. What it does is drop the `:*`, so the grant is the documented
no-argument invocation and nothing else. Whether that closes
`git pull --ff-only ext::<cmd>` turns on the prefix-match rule stated in the
reset-grant paragraph above — **an allow rule is a prefix match** — which has
never been measured for the no-wildcard case. (Named rather than counted: a
numbered offset inside a section still being edited is how this repository's
callout totals used to rot.) If that holds for a grant without `:*` as well, the
pull side is still open and belongs in the residual inventory rather than in
this paragraph. Nobody has run the probe. Until someone does, treat the pull
grant as *narrowed, not proven* — the two words this repository keeps having to
tell apart.

**The probe that would settle it is not available from inside a session, and
that is a property of the question rather than a lack of trying.** Every exact
grant in `.claude/settings.json` — `Bash(git branch)`, `Bash(git remote -v)`
and the rest — is a **read-only** git form, and the harness treats those as
promptless built-ins whatever the allow list says. So a trailing argument on
one of them runs cleanly and demonstrates nothing about prefix matching: it
would have run either way. `git remote -v --verbose` was tried and is exactly
that null result. A decisive probe needs an exact grant on a command the
harness does not already wave through, which means adding a rule to a file the
session reads at startup — so it cannot be arranged from within the session it
would govern.

## Grant inventory and push helpers

**A command's frontmatter is a grant like any other, and it is the one nobody
reads twice.** The first five rows above were all found in command frontmatter,
and for a while that supported a second claim — that the global file had it
right all along. **It did not, and the sixth row is where that broke**: the
`--output` write primitive sat in `.claude/settings.json`'s own allow list,
reachable from every command in the repository, and it had been read past for
as long as the frontmatter rows had. The lesson survives with its converse
attached: frontmatter is the grant nobody reads twice, and the global file is
the one everybody assumes somebody else already read.

**This paragraph is the inventory of grants wider than the operations they buy,
and no command file keeps a second total** — `ship.md`'s callout carried one,
and it went stale the moment a branch pinned that file's fetch grant.

**The entries are numbered and the numbering is stable; the headline count that
used to open this paragraph is gone on purpose.** It read "six" and was made
false by #56 closing the fourth, which is the third time a restated total in
this repository's guidance has rotted — backend's `CLAUDE.md` callout totals
and its testing document's test count went the same way,
and the fix that held there was to drop the number and keep the named entries.
Ordinals are kept even where an entry is closed, so a cross-reference to "the
fourth" still lands, and each entry says its own state. Read the entries; do
not count them here.

Two are `/ship`'s, and both are closed:
`Bash(git worktree remove:*)` admitted the `-f` that discards work, and
`Bash(gh pr merge --rebase:*)` admitted a trailing `--admin` that merges past
failing checks. Both are withdrawn. The base denied both raw forms until
the rescue hook made a removal recoverable and left a merge past its checks
to the ruleset (*The rescue hook*); the commands still name the helpers.
`gh-pr-merge.sh` takes a number and a
head oid, spells `--rebase --match-head-commit` itself, and refuses a pull
request that is not the checked-out branch's own, from this repository, into
`main`. `git-worktree-remove.sh` takes a `.claude/worktrees/<name>` path and
the branch forked there, run from the main checkout. It refuses `main` as that
branch, a directory that is not a linked worktree of this repository, and one
that does not hold the branch, a detached one included. It spells
`git worktree remove` with no flag, under `core.longpaths` so that a file past
Windows' 260 characters is deleted too rather than left in a directory git has
already unregistered; it first waits, to a bound it declares, for the
worktree's code-index refresh lock, because Windows will not delete a file a
running refresh holds (#516).

Another, shared by `/pr` and `/ship`, is closed the same way:
`Bash(gh pr create:*)` admitted a trailing `--repo`, `--head`, `--base` or
`--body-file`, which choose a repository, a branch, a base and a body the
command never derived, and the last publishes any file it can read. It is
withdrawn for `gh-pr-create.sh`, taken from blueprint-frontend. It takes two
paths, the title's and the body's, reads the repository and the head from the
checkout and spells the base `main`, and refuses an input that is not a file
git ignores under the checkout's `artifacts/`, is a symbolic link itself, or
resolves outside `artifacts/`: an ignored file is untracked, so the branch
under review never writes its own pull request, and every target already
ignores `artifacts/`. It also runs the closure gate over the body and opens
nothing the gate refuses, so a `Closes` row and closing lines that name
different issues are found before anybody can read them. The target's locality
gate, where it has one, judges the body next, through `pr_locality_check.py`:
the gate, the map and the policy come from `origin/main`, a refusal is exit 4,
and a gate that could not judge is exit 3. Nor does it open one
whose title, body or branch names a private target, which `private-names.sh`
judges as it does for the issue helpers below: exit 4, or 3 where nothing could
be judged. The first push publishes the branch's name before that, so
`git-branch-create.sh` and `git-worktree-fork.sh` judge it as the branch is
made: exit 5, or 6 where it could not be judged.

**The description of an open pull request has a helper of its own, and
`gh pr edit` stays ungranted** (#949). The raw form reaches any pull request,
and its title, base and labels. `gh-pr-body.sh` takes a number and a body file.
The number must be the checked-out branch's own open pull request into `main`
from this repository; the file passes `gh-pr-create.sh`'s checks, the
closure gate and the refusal of a private target's name, at the same exits;
and the `Class` and `Touch set` rows must be the live description's, line for
line outside a fenced block, since the class is final
once the pull request is open (#806), but for a Touch set row that keeps the
live one's text and appends tokens, each with its `(added: why)` reason
(#1010): a description with neither takes neither. What
it sends is a REST update carrying the body alone. Its residual is an edit
made in the browser between its read and its write, which it replaces.

**Two more sat in the sweep command files rather than in this paragraph, and
both are now closed — which is worth recording because they were closed the
same way.** `Bash(mktemp:*)` took an arbitrary template, so it was a filesystem
write primitive able to create an empty directory or file anywhere the session
could write; `git-worktree-detach.sh` makes the directory itself now and prints
it, and both sweeps dropped the grant. `Bash(gh label create:*)` was
create-*or-overwrite* — `--force` updates an existing label's colour and
description, and `-R` put that write in any repository — and it was held as two
prose rules; `gh-label-ensure.sh` leaves no free parameter, taking one name out
of a fixed case and resolving the repository from the checkout. **The
root cause both shared is the one that generalises**: each was documented by the
operation it was added for rather than by what its prefix admits, and reading
the tool's own `--help` found something every time it was done. That they were
inventoried in a command file and not here is the same drift this paragraph
warns about, running the other way.

**A fifth was opened deliberately rather than found**: the force push, which
the lease-bound helpers below carry and nothing else does to rewrite a branch;
`git-sync-head-drop.sh` carries the flag only to lease a delete, below. Branch
updates are rebases, so a branch's published commits are rewritten, and
the raw `git push --force` and `--force-with-lease` are admitted onto any
branch but `main` once the rescue hook has kept the tip they replace
(*The rescue hook*); the helpers add the lease and the checks a raw push
lacks. What lets the client
relax at all is the `main` ruleset on the server, read back green for every
target, so a helper that got its guards wrong still cannot rewrite or delete
`main` (*Destructive classes*). `git-rebase-onto-main.sh` carries the flags
itself, runs none of the target's hooks (`core.hooksPath` is an empty
directory for the run, as in `git-trailer-pr.sh`), spells over every
`rebase.*` key that changes a replay (`--no-rebase-merges` and
`--no-update-refs` answer settings that act today; `--no-autosquash`,
`--no-fork-point` and `--no-autostash` are defensive, since git limits
`rebase.autoSquash` to interactive mode, takes no fork point when an upstream
is named and the start refuses a dirty tree; `--merge` keeps the apply backend
out, which leaves a commit it never applied looking like one a resolution
emptied), replays with `--reapply-cherry-picks` a commit whose patch `main`
has already taken, since git otherwise skips it even where `main` has reverted
it since (one `main` still holds is emptied and dropped, and one whose lines
`main` has changed since may stop on a conflict), takes one branch name that
has to equal the one checked out, refuses
`main` by name before it reads the checkout at all, refuses a remote holding
commits this checkout lacks, leases the push against the commit the same run
read, and refuses (exit 7) an `origin` with more than one push URL or more
than one `url`, or whose push or fetch URL, after `pushurl`, `pushInsteadOf`
and `insteadOf`, names another host, port or path than the URL the remote was
added with. A rewrite between https and ssh at their default ports on one host
passes. A URL on any other scheme, `git://`, `http://`, `file://` or `ext::`
among them, has no key and is refused, and so has one with no host and path to
compare: a one-component hosted path, a dot or empty segment, a query or a
fragment. That refusal is `git-push-url.sh`'s, which every force helper
takes, each at its own exit code. **A rule could have bought none of that**: a
permission pattern matches the text of a command, and every guard in that list
is a fact about the checkout. Which is the general form — where the safety is a
property of the state rather than of the words, the grant has to be a helper.

**A second helper rewrites published commits, and is a second force push.**
`git-trailer-pr.sh` adds `PR: #<n>` to the commits of the branch checked out,
which changes their SHAs, so it leases its push as the rebase helper does.
It takes one number and spells the `git rebase -x` command itself, so no
`-x` grant stands beside it. It refuses `main` checked out in any spelling,
folded as the rebase helper folds it, a pull request that is not an open,
same-repository one into `main` for this branch, a dirty tree, a remote that
differs from the checkout in either direction, a merge commit, and a commit
that already names another pull request. It refuses the rebase helper's
redirected or two-URL `origin` at exit 8, before anything is rewritten: its 7
is a push that failed after the rewrite, whose answer is a rerun, and a rerun
cannot answer a redirect. A rewrite failing on `index.lock`, as
one does when a concurrent git reader holds the index, is aborted and tried
once more; any other failure stops. Its residual is a push that fails
after the rewrite: the local branch then carries the trailers and origin's
does not, and a rerun finishes it, because a commit that has the trailer is
skipped. `git-revert-pr.sh` writes no remote; it reads trailers off
`origin/main` and reverts on the current branch. No command grants it, so a
session's call asks in the default mode and is the classifier's under `auto`;
`dispatch_run.py`'s revert line hands it to the owner.

**A third rewrites one message.** `git-reword-pr.sh` takes a pull request, one
of its commits and a message file `gh-pr-create.sh` would take, and spells the
`git rebase -x` itself. What the two rewriting helpers share, the refusals, the
replay and the leased push, is `git-pr-rewrite.sh`, so everything above but the
trailer's own checks holds for it too, at the same exits; a remote that differs
at all is refused, there being no half-done rewrite of its own to recognise.
Before it rewrites, the message becomes a commit nothing points at, which the
commit gate judges as it will judge the result: exit 9 is a message it refuses,
the missing `PR:` trailer included, or one naming a private target where the
repository is not private, which `commit-form.sh` refuses with 1 before a push.
After it, a final tree other than the one
the branch started with, or a message that is not the one given, puts the
branch back and publishes nothing, which is what lets `/ship` keep a review
that had ended. Its residual is a push that fails after the rewrite:
the commit named is then gone from the branch, so `git-push-force.sh` finishes
it, not a rerun. Neither `git rebase --exec` nor a raw force push is granted
for it, and no setting allows it: `/pr` and `/ship` do.

**A fourth helper is the force push for every other rewrite.** A branch amended
or reworded for a reason no helper above covers had no route but the
deny. `git-push-force.sh` publishes the branch checked out and takes no
argument, so no name a caller passes can point it at another. It refuses
`main` in any spelling, folded as the rebase helper folds it; a detached
`HEAD`; a redirected or two-URL `origin`, as the rebase helper does; and a
branch origin lacks, asked of origin itself rather than of a tracking ref a
deleted branch leaves behind. It fetches the branch fresh and
leases the push against the tip it fetched, so a push landing in between is
git's to refuse. And it refuses a remote tip the branch's own reflog does not
hold, because a lease is not consent: once another session's commits have been
fetched they satisfy it, and they would be discarded. That is the rebase
helper's `require_remote_carries_nothing_new` for a rewrite with no fork point
to measure from. Its residual is the reflog itself. An entry `git gc` has
expired, or a branch made with no reflog, fails closed; and a branch that
holds origin's tip only because it was rebased onto it is refused as well,
where `git push origin <branch>` needs no force.

Its exit codes are the rebase helper's, those it can reach: 0 published, or
nothing to force because origin already holds `HEAD`; 2 usage, an argument
given; 3 the branch is `main`, however it is spelled; 4 a detached `HEAD`; 6
origin has no such branch, so push it normally; 7 origin carries commits this
checkout never held, or would take the force at a second URL or a redirected
one; 12 origin could not be asked where the branch is, or
fetched from. A push origin refuses, a lease that no longer holds among them,
exits with git's own status, as the rebase helper's does. One the network
dropped does too, after a line opening `network:` (`docs/commands/ship.md`,
*Step 6: the network*).

**One more helper deletes rather than pushes.** `git branch -d`, `-D` and
`--delete` are no longer denied, since the rescue hook saves the tip first
(*The rescue hook*), and `/ship` still names the helper.
`git-branch-drop.sh <branch>`
refuses `main` in any spelling, a name that could be read as a flag, a
symbolic ref, which `rev-parse` would follow to its target's tip, and a branch
checked out in any worktree, this one included, being rebased or bisected in
one, or to be moved there by a `rebase --update-refs`. The last three `git
worktree list` reports only as a detached HEAD, so the name is read from each
git dir's rebase, bisect and `update-refs` state, where `git branch -D` looks
too from git 2.38. A superseded sync's aside, it deletes only when
`pr-for-branch.sh` reports a pull request for the branch `MERGED` into `main`
whose head is the branch's tip, which is `/ship` step 0's finished predicate:
a commit added after the merge is work no merge holds, and keeps the branch,
and the helper reads only this repository's rows, so a fork's same-named pull
request lands nothing. A branch named as a sync head, and no other, also goes
when every row reads `CLOSED`, one into `main` at its tip, and origin no longer
has it: `harness_sync` closes a superseded sync that way, so no merge can land
it and nobody can reopen it. Exit 12 is an origin it cannot ask. Exit 4, a
worktree holding the branch, comes only after those reads, so `dispatch_board.py
sync-drop` takes it as leave to clear that worktree and ask again. The delete is
`git update-ref --no-deref -d` against the tip that was checked, a
compare-and-swap, rather than `git branch -D`, which deletes whatever the
branch holds when it runs: the read of the pull requests takes seconds, and a
commit landing in that window would go with the branch. The worktree check runs
last, because `update-ref` does not make it, and the branch's configuration
section, which `update-ref` leaves, is removed after the delete. The check and
the delete are two steps, so the check runs again after it: a worktree that
took the branch between them, or a second read that fails, puts the branch back
at the tip and exits 4 or 12 as the first read would have. Its residual is a
commit made in that worktree in the instant the branch is gone, which recreates
the ref, so the putting back fails: the helper then exits 4 and names the tip,
and the `git branch` line that restores it if it is still absent.

Its exit codes, in the rebase helper's meanings where one fits: 0 dropped; 2
usage, or a name it will not take, a symbolic ref among them; 3 the branch is
`main`, however it is spelled; 4 the branch is checked out in a worktree, this
one included, or is being rebased or bisected in one; 6 no local branch of
that name, so nothing to drop; 7 it has not landed, with no `MERGED` row into
`main` at its tip, or the tip moved after it was checked; 12 its pull requests
or its worktrees could not be read, so whether it landed or is in use is
unknown.

**One helper is granted for a line a worktree session could not run, and
writes only the index.** `git-stage-hunks.sh` is `git add -p` without its
prompts: `--list <path>` numbers one tracked file's unstaged hunks, and
`<path> <n>[,<n>...]` cuts those from `git diff` inside the script and stages
them with `git apply --cached`, each at the old-side line it names whichever
hunks before it are left out. Before it, a session split a file's hunks by
writing a patch to the scratchpad and applying it, a line Claude Code's
worktree isolation check refused whenever a variable held the path or a loop
walked the patches (`docs/harness/pitfalls.md`, its entry on git a worktree
session cannot follow). The helper takes the path literally, refuses one
starting `-`, a directory, an untracked, binary, added, deleted, retyped or
unmerged file and a number past the last, and spells out each option a config
could set to make the patch unreadable to `git apply` or refused by it. Its
exit codes: 0 listed or staged; 2 usage; 3 a path it refuses; 4 a hunk number
past the last; 5 `git apply` refused, or would have put a hunk at another
line, with nothing staged.

**A merged sync's branch goes from origin through a helper no setting grants.**
`git push --delete` is granted nowhere, and `dispatch_board.py sync-drop`, which
`/dispatch` alone grants, is what runs `git-sync-head-drop.sh <branch>`. No
setting auto-approves the helper, and none denies it, so that is no control: a
session that names a head to it is bounded by the helper's own checks, which
leave it nothing to delete but a merged sync's branch. It takes a sync head and
no other name, in the one pattern `harness_sync` opens them under, reads
origin's tip by the whole ref name, and deletes only when `pr-for-branch.sh`
lists no `OPEN` row and a `MERGED` row into `main` whose head is that tip. The
delete is leased to that tip, so a push made during the read is git's to refuse.
The tip and the delete must reach one repository: `remote.origin.url` as added,
the URL `get-url` fetches from and the one `get-url --push` pushes to have to be
the same string,
so a `pushurl`, a second URL or any `insteadOf` keeps the branch, the harmless
protocol rewrite included. That costs a line in the morning report and the
branch stays. Its residual is a sync head no `MERGED` row holds at its tip,
which stays on origin for a human.

Its exit codes: 0 deleted; 2 usage, or a name that is not a sync head; 6 origin
has no such branch; 7 no merge into `main` at origin's tip, an open row, or a
rewritten origin; 12 origin's URLs, origin or the pull requests could not be
read. A push origin refuses, a lease that no longer holds among them, exits with
git's own status.

**The checks wait writes three things, and only under `--rerun`.** `Bash(bash
.claude/scripts/pr-checks.sh:*)` admits a read of a pull request's checks, and
with that flag `gh run rerun` on the failed runs of that pull request's head,
one comment on the flaky tests tracker, and one issue at `high`, through
`gh-issue-hand.sh`, for a step those comments show failing three times in a day.
It spells each itself, from the number it was given: no caller names a run, a
repository or a text. The comment is judged for a private target's name, and a
refused one is left out, the rerun standing. It starts none where one failure is
the change's own, by the steps GitHub records and a list read from `main`, nor a
third on one head
(`docs/commands/ship.md`, *Step 6: the runner*). A rerun runs the same commit
again, so it can turn no red the change made into a green one but a flaky
test's, which is why a failed test is never rerun. The one exception is a job
GitHub's annotation says was cut off at its time limit, once a head. Accepted: a
test that hangs only at times is cut off so too, and that one rerun can turn it
green.

**A reader of pull requests is granted by its whole command line.** `Bash(py
-3.14 .claude/scripts/sync_pr.py:*)` admits `list`, `verify <n>`, `review-diff
<n> <out>`, `local-suites`, `run-local-suites <n> --head <oid>`, the one that
runs a suite, as the paragraph on `unittest discover` below says,
`required-checks <n> --head <oid>`, and `land-copies`, the one that writes to
GitHub, as the paragraph after this one says. The others' `gh` calls are `pr
list` with a fixed field set, `gh api` reads of the harness
repository's `git/trees` and `compare`, of this repository's rules for `main`
and of the workflow runs and jobs at the proved head, and `pr-checks.sh` on the
pull request's head, which reads its Actions jobs, commit statuses and other
apps' check runs; it spells each itself, so no caller chooses a field, a
repository or a method. A pull request's body is
text anyone
can post, so `list` reads only whether its last line is the sync footer, past
one `## Owner decisions` section holding nothing but entries, and
never passes the body on. `verify` is what a branch name is not: it fetches the
listed head and fails closed on anything it could not read, a truncated tree, a
`gh` failure or timeout, a manifest it cannot parse, or a head whose oid is not
the listed one. `--head <oid>`, 40 lowercase hex or exit 2 with nothing read, on
`verify` or `review-diff` also requires the listed and the fetched head to be
that oid, so a session binds its proof to the head it checked out and a push
after it is refused as moved. It proves six things: the pull request is a
`list` row; the manifest's `harness_commit` is on the harness's `main` and not
older than the commit `main`'s own manifest names, so a rollback fails; every
manifest path but `.claude/settings.json` has the payload's blob id there, mode
aside; the head's `.claude/settings.json` is what the drift gate would render,
CRLF folded, since `run` starts an executor on that file before CI has judged
it; the manifest lists each payload file the config neither excludes nor keeps
local, and lists no path it does; and the head changes only manifest paths,
old-manifest paths and the manifest, with `.harness/config.json` and every
`local` path untouched, and holds no path the old manifest listed and the new
one drops, changed or not, but one a `local` glob keeps, since apply deletes
it, excluded or not. The settings proof executes code from the head: its
`.harness/render.py`, read by oid and never from a tree, runs only once that
commit is on the harness's `main` and the renderer and
`.harness/settings.base.json` are manifest paths whose blobs are the payload's
there, and it renders from those and `main`'s config, the one the drift gate
renders with. A difference, a
missing file, a renderer that raises or one not trusted is a failure line.
`review-diff` proves all of it first, on the head it then reads, and refuses
with those lines. Its one write is a `.diff` under `artifacts/review/`. Not
proved: the manifest's hashes. Residual: blob ids are compared exactly where
apply and the gate fold CRLF, so a target whose stored blob holds CRLF is
refused every sync; that fails closed.

**`land-copies` merges with nobody asked, for an open night alone.** It takes
the night's name and no other argument, so no caller names a pull request, a
head or a method. In a target it prints one line and
ends: the lander is the harness's own `copies_land.py`, beside its other scripts,
which no sync carries. There it merges the pull request that refreshes the copies of the
targets' configs, on the proof `docs/commands/dispatch.md`, *The copies of the
targets' configs*, lists, which the owner chose on 2026-12-30 in place of a
review. It writes four things: that merge, by rebase, bound to the proved head
and with no `--admin`; GitHub's own rebase of that branch, once, where the
merge-time guard asks for it, after which all is proved again; the start of that
guard's workflow, by `main-red-guard.sh`; and what `pr-checks.sh --rerun`
writes, above. The grant is the settings' own, so any
session may run it, and it refuses one that does not name the night open in this
checkout, or names one the owner stopped. Residual: that name lies in
`artifacts/dispatch/`, so a session that reads it there, or writes a run's state
of its own, passes that check, which stops a stray call and not a determined
one, and a night that died before its result reads as open until a newer starts; what
is merged is held by the proof all the same. Residual: whoever can merge a
change to a public target's config has it copied here unread, which the suites
and `load_config` judge, as they did a copy a person merged.

**The check of a review round's brief writes only the bar.** `Bash(py -3.14
.claude/scripts/review_brief.py:*)`, `/ship`'s, takes the paths a round's brief
will name and prints them or their faults; its `bar <out>` form writes the bar.
It opens a file only directly under this checkout's `artifacts/review/`, where
no part of the path is a link, and writes one only there, a `.md` that is not a
link; its one child is `git show` of `origin/main`'s
`docs/harness/working-rules.md`, so no argument chooses a revision or reaches
git, or a text to write.

**The machine's heavy work goes by one lock.** `Bash(py -3.14
.claude/scripts/heavy_work.py:*)`, `/ship`'s, admits `take stack|load`,
`release` and `status`, and no argument is a project, a path or a command. It
writes `~/.claude/heavy-work/state.json` alone, and its two children beside
`git` and the load reading's shell are `docker compose -p <project> down
--volumes --remove-orphans` and, once that passed, `docker image prune --all
--force --filter label=com.docker.compose.project=<project>`, for a project of
the shape it makes itself. `release` is refused to any session but the holder.
Residual: a session that writes that file by other means can name another run's
`harness-heavy-` stack and its images, never one of another name, and heavy
work that never asks for the lock is not stopped.

**The wait for GitHub's limit reads one log.** `Bash(py -3.14
.claude/scripts/gh_limit.py:*)`, `/ship`'s, admits `wait` and `status` and no
other argument. It starts nothing, asks GitHub nothing and writes nothing.

**A worktree on a sync branch is granted by its whole command line.**
`Bash(bash .claude/scripts/git-worktree-sync.sh:*)` admits `<path> <branch>`
and nothing else. A prefix grant on `git worktree add` also buys `-B`, which
resets an existing branch, a form the rescue hook does not read, so the helper
spells the fetch of `<branch>` into `origin/<branch>`, by an explicit refspec,
`git branch --track <branch> origin/<branch>` and `git worktree add <path>
<branch>` itself, and where that add fails deletes the branch it made, at the
oid it made it at, and its upstream. The branch must match `SYNC_HEAD` in full,
`main` included, and a harness test holds the helper's pattern to `pr.py`'s;
the path and root checks are `git-worktree-fork.sh`'s; a branch that exists
locally, or that origin lacks, is refused. A name that matches is not a proved
sync, which is `sync_pr.py verify`'s to say, and `/ship` and `/dispatch` run it
before the helper. Residual: called directly, the helper opens any branch named
like a sync, which it checks out and runs nothing in. The helper also seeds
neither the MCP approval nor the code index that `git-worktree-fork.sh` does,
and that is left so: a sync run reads a diff and runs suites, which need no
index, and a session an owner opens there sees `codebase-index` pending until
they approve it. Seeding would add a read of the main checkout's `.mcp.json`
and settings to a grant that is meant to open one worktree and nothing else.

**No command grants `unittest discover`, because a prefix grant cannot pin
`-s`.** `Bash(py -3.14 -m unittest discover:*)` admitted any `-s <dir> -p
<file>`, so a file written outside the tree, a scratchpad included, ran
auto-approved and never had to appear in a pull request (#223). Spelling
`-s .claude/scripts` into the grant pins nothing, since `discover` takes the
last `-s` it is given, and some of a sync's local suites live outside that
directory. So a sync's step 2 runs `sync_pr.py run-local-suites <n> --head
<oid>`, which takes no path. The settings allow that script to every session,
where the old grant was `/ship`'s alone, so what bounds the subcommand is its
own proof: it runs `verify <n> --head <oid>` and refuses a failure, so a test
file committed on a local branch, with that branch's `HEAD` as the pin, runs
nothing. It then refuses a `HEAD` other than the oid or a tree `git status
--short --untracked-files=all` says is not clean, the comparison the sync
section requires and which `dispatch_board.py sync-launch` and `run` compare
before a `--dispatched` run starts in it, and runs each path `local-suites`
derives from `.harness/config.json` and `git ls-files` as `py -3.14 -m
unittest discover -s <dir> -p <file>`, but those a CI job the config names
passed or failed at that oid (`docs/commands/ship.md`, *A sync pull request is
reviewed once, for this target*). That claim is the target's own file, which a
sync does not write, and `test_ci_suites.py` holds it to the workflow. A
target's *Ship checks* that runs the whole `.claude/scripts` suite runs
`shard-harness-suite.py`, granted with no `:*` so that its `--ids <file>` and
`--queue <file>`, its workers' own, stay out; its `--selective` is granted as a
second whole command for the same reason. Residual: those suites
run with the session's credentials, and what they run is an open sync's head,
which its pull request shows; a session can still run any test file by a command
no grant names, which asks in the default mode and under `auto` is the
classifier's to approve or refuse, an approval running it unprompted; and
whether an allow rule without `:*` is a prefix match has never been measured,
as *The ext transport and pinned grants* says.

**`gh-issue-harness.sh` files in the harness from a target, for /ship, the only
command that holds it, and for the `/deps` night.**
`<bug|test-gap|enhancement> <critical|high|medium|low>
<harness|harness,test|documentation|code|code,test>`, with the stdin shape of
`gh-issue-create.sh` and the hand route's last line (an enhancement's is the
request route's), for the sync row, which finds payload defects from a target
whose checkout is another repository. The repository is a literal in the helper
and no word selects it: a word `gh-issue-create.sh` took would be the caller's
to declare, which is why no command is granted that helper. So the grant is the
boundary: `/ship`'s frontmatter names the helper, the settings do not allow it,
and both sweeps deny it by the same key as the force-push helpers, for the day
someone allows it globally. The night's call passes no grant: `deps_run.py`,
which `/deps` is granted and a scheduled task runs unattended, starts the helper
as a child process, in `file_in_harness`. What bounds that caller is its fixed
wording: the arguments are always `bug medium code`, and `managed_text` writes
the title and the body from constants, filling in only the bump's cause, which
`cause_of` makes of the pull request's title and, for a group, the digest ending
its branch, cut to 120 plain characters by `_plain`, and the pull requests that
raised it, each as the target's repository and its number, or, where the helper
refuses a private target's name, a phrase naming none (`docs/commands/deps.md`,
*A bump of managed files is the harness's*). The helper first refuses with exit
5 a title or body naming a private target, as `private-names.sh` judges after
reading the harness's visibility (`docs/harness/working-rules.md`, *Issues and
the task list*), then searches the open issues for that exact title and comments
on a match the repository owner opened instead of creating, as
`gh-issue-suppresses.sh` judges authorship, so an issue anyone else opened under
a sync row's predictable title takes nothing; every `gh` call is under a
timeout, and a failed search files nothing. It skips the label sibling, which
resolves the checkout's repository, so a label the harness lacks fails the
create rather than being made. Residual: `/ship` can file any text in the
harness that names no private target, which is its whole use, and a Dependabot
pull request's title reaches a public issue, in those plain characters, with
nobody reading it first.

**`gh-issue-sibling.sh` files a defect in the sibling whose code it is, and
only /ship holds it.** `<repository> <security|bug|test-gap|enhancement>
<critical|high|medium|low> <harness|code|documentation|harness,test|code,test>
<file> <symbol>`, with the stdin shape and last line of
`gh-issue-harness.sh`. Here a word does select the repository, so what bounds it
is a list the caller cannot write: the harness's own of the repositories a
conductor may work in, read from its main checkout beside this one and never
from a branch under work. The private targets of the owner's list are added, but
a repository GitHub does not read as public is refused unless this checkout's
own reads as private, so no public repository's session files, or prints in its
results, where a private target's issues are. A text naming a private target is
refused with exit 5 before anything is searched or published, as
`private-names.sh` judges from this checkout; the filing itself is
`issue_filing.py`'s, the module a conductor files through too, which runs the
sibling checkout's own `gh-issue-create.sh`, and with it the closed sets, the
labels and the same refusal judged from there. It searches first: the owner's
open issue there with the same title, or naming both the file and the symbol,
takes the text as a comment, and not a tracker or a batch, which holds many
defects by design. An issue anyone else opened takes nothing, as in
`gh-issue-harness.sh`; a failed search, or a list that may be cut, files
nothing. The settings do not allow it, and both sweeps deny it, as they deny
`gh-issue-harness.sh`. Residual: `/ship` can file any text naming no private
target in any listed repository; the code that files is what the sibling's main
checkout holds; and two sessions filing one defect at the same moment both find
no issue, so both file.

**`gh-issue-batch.sh` puts a low finding on the one `Low findings batch`, and
only /ship holds it.** `<harness|here>
<harness|harness,test|documentation|code|code,test>`, with one item line on stdin that opens with its `file:line` in backticks and
names the pull request as `#<n>`. `harness` is the same literal repository
`gh-issue-harness.sh` holds; `here` is the checkout's, resolved by `gh repo
view` as `gh-issue-create.sh` resolves it, so neither word names a repository
of the caller's choosing. It reads the open list whole, as
`gh-issue-harness.sh` does and for its reasons, and only the owner's issue
under that exact title is the batch; with none open, it files the batch
through `gh-issue-harness.sh` or `gh-issue-hand.sh`, whose checks and
trailer then hold. Otherwise it reads the batch's body, refuses with exit 5
an item naming a private target where the batch's repository is not
private, as `gh-issue-harness.sh` does, and with exit 4
an item whose file and line the body already holds, ticked or not and
written by hand or not, and
writes the body back with the item, the day it was added at its end, before
the trailer and the area's labels added, by `gh issue edit` under a timeout;
its own `gh` calls are bounded,
and those of the helpers it calls are as bounded as those helpers make them.
Its other form, `tick <batch> [<issue>]` with one `file:line`, or one whole
item line, a line on stdin, edits only the owner's open issue under that title
in the checkout's repository, refuses an item neither the body nor a comment of
the owner's holds before it ticks any, and closes the issue when, read again
after the edit, it holds no open item. An item held by a comment alone is
written into the body ticked. No comment is edited, and nobody else's is read.
`/ship`'s frontmatter names it, the settings do not allow it, and both
sweeps deny it, as they deny `gh-issue-harness.sh`. Residual: the
read and the write are two calls, so two sessions adding to one batch at once
can lose the first item, and one added between a tick's read and its write is
lost the same way; `/ship` can write any one line into the batch, which is its
whole use, and tick items it did not fix, so close the batch, as it could close
any issue from a pull request.

**The issue route is the entry point a command is granted, never an argument.**
`gh-issue-create.sh` takes the route as its fourth word and so lets whoever
holds a prefix grant on it claim any route's last line, among them the sweep
route's sentence that a second read-only auditor verified the finding. So no
command is granted it. `gh-issue-sweep.sh <kind> <severity> <area>` fixes the
`sweep` route and is the sweeps' only filing grant; `gh-issue-hand.sh` fixes
`hand` and is `/ship`'s, `/team`'s and `/dispatch`'s;
`gh-issue-mutation.sh <severity> <area>` fixes `mutation` and the kind
`test-gap`, the one its sentence is true of, and is for a target's local
mutation sweep, so no payload command holds it. Each execs
`gh-issue-create.sh` with the route spelled, so the kind, severity, area, stdin
and trailer checks stay in one place. A grant on one entry point withholds
nothing from another, so each command denies the entries it does not hold by
name, and `gh-issue-create.sh` besides; `/ship` denies agent types and no tool a
command it chains uses, because a deny on one of those outlasts the step.
`test_command_grants.py` walks every command in the tree it runs in, a target's
local ones too, so whether a route needs an entry point is a question about
every target, not the payload.
The `request` route has no helper for the checkout's own repository, since no
command but a conductor's (`docs/commands/dispatch.md`, *The conducted token*)
files under it there, through the two entry points of its own named below; it
stays reachable by calling `gh-issue-create.sh` directly, as a conductor's
`/dispatch` night does for the parts of a long issue, from code, through
`issue_filing.py` and `dispatch_board.py tasks split`
(`docs/commands/dispatch.md`, *A long issue split*): the dispatcher's grant on
that helper lets it file up to four parts of an issue the owner opened, under
that issue's own kind, severity and area, and it chooses their text, but for a
recorded owner's decision, which is refused. Another command that comes to need
it gets its own entry point of the same shape. In another
repository `gh-issue-harness.sh` and `gh-issue-sibling.sh`, which /ship holds,
file an `enhancement` as a request. Residual: a prefix
grant on a helper lets its holder choose that helper's own arguments, which here
are the severity, the area and, on every entry but the mutation one, the kind,
all in closed sets.

**A conductor's own hooks refuse an approval they cannot read, and end a
prompt that is none.** They stand in `/conduct`'s frontmatter, so they hold in
its session alone. `PreToolUse` puts to the owner only a plain call of an
approval, and denies every other line that runs one or may. `PermissionRequest`
denies a prompt that is no approval once ten minutes have passed with no answer,
and leaves an approval's up. Neither ever allows, and neither changes a rule,
a setting or a mode, so what they add to the denies is only refusals. A deny
for want of an answer is no leave to reach the same end another way, and its
text says so.

**A conductor's `autofile` setting lets it file here with no prompt, and grants
nothing else.** Its `file-issue`, and `approve-issue`, which asks, run this
checkout's `gh-issue-create.sh`, so the closed sets, the trailer and the
refusal of a private name are the ones above, under the `hand` or the `request`
route alone. The owner turns the setting on or off at a prompt. While it is on,
the conductor files in the repositories of its run, one text once, never under
the title of an open issue the owner or an admitted workflow opened, and at
most fifty a day; while it is off, each filing is the owner's to allow at
`approve-issue`'s own prompt. It lifts no prompt for a script, a merge, a label
or a comment, adds no permission to `.claude/settings.json` and touches nothing
in the managed deny core. The issues of open security alerts are outside the
setting and its count: the conductor's `survey` has each repository's own
`security_alerts.py place` file, reopen and comment on them with no prompt, as
that repository's night does. What bounds those is the helper: one issue a
cause, in words of its own, and of an alert only its address, severity, place
and a rule or package with a name's shape (`docs/commands/dispatch.md`,
*Security alerts*). Residual: what it files in a day is text the session
wrote, which nobody read before it was public, and the issue is the owner's by
its author, so a night may work on it as on any other of theirs.

**The replay's provenance and its divergence baseline are files under `.git`,
and that is a stated limit.** The helper keeps a record in the git directory
(`claude-rebase-pending`, naming the branch, the lease and the replayed
commit), writes a marker into the rebase state (`started-by-this-helper`), and
reads git's own `orig-head` for where a replay began. `continue` takes the
marker as proof that the helper started the rebase and `publish` forces over
the lease the record names, so anything able to write there could steer a
publish: a forged marker passes `continue`, a rewritten record moves the lease.
What stands in the way is partial: the base settings deny `Edit` on `.git` in
both spellings for every session, and the git guard refuses a shell write
into it. Neither reaches a `Bash` command that writes there by another
route. It is accepted, not guarded, because the same files exist in every
target that runs the helper; this repository measured nothing about it, and
the limit is written down so a reader does not take the helper's own checks
for protection of the files they read.

**Some of the rebase helper's edges are accepted rather than guarded.** A replay
amended after a failed push no longer descends from the commit `publish`
recorded, so `publish` refuses it and names the tip to reset the branch to by
hand: resetting it for the caller would discard the amend, which is the work.
And `abort` mid-replay discards uncommitted edits as `git rebase --abort` does,
because discarding the stop's work is what an abort is for; the helper lists
them before it aborts. And a two-parent merge on the branch is held to git's own
merge of its parents in the files that merged cleanly, and in a conflicted file
it took whole from one side, which must still carry the other side's clean
hunks. The rest is left to `--cc`, which cannot see a clean hunk dropped inside
a file: every file of an octopus, a conflicted file resolved by hand, a binary
one, and one whose parents have no single merge base or whose base lacks it. A
conflicted name git quotes even with `core.quotePath` off stops the run, because
a name the check cannot read is not one it may pass.

The third is `Bash(git fetch origin:*)`, which no longer admits a URL but still
admits a trailing flag; `--upload-pack`, `--receive-pack` and `--exec` are
denied by name, so what is left is the flag nobody has enumerated yet. The
honest fix is the helper the transport issue asked for — a
`git-fetch-origin.sh` taking a branch name and nothing else.

## Pull request reads and the locality verdict

The fourth **was** a pull request's comment feeds read unfiltered, and #56
closed it. A review body, an inline comment and an issue comment are text
anyone can post, and a command holding `Edit` that reads one holds an
injection vector. **No command grants `Bash(gh pr view:*)` or
`Bash(gh pr list:*)` any more**: `ship.md` reads state through
`pr-state.sh`, `pr.md` feeds the closure gate through
`pr-closure-input.sh`, every command that needs a branch's PR resolves it
through `pr-for-branch.sh`, and `ship.md` judges a PR's changed paths
through `pr-locality.sh`. Every one fixes its field set,
because a caller that chooses fields can choose `reviews`. **`gh pr list`
was the door found last**: `--json reviews,comments` returns every pull
request's review bodies at once, and three commands kept it for the
harmless job of finding a branch's PR.

**`pr-for-branch.sh` answers three questions before its caller reads a row.**
Its listing asks `gh` for `--limit 1000`, because the default page of 30 is cut
before the fork filter and the landed row can vanish; a response of exactly the
limit may be a prefix and is refused with exit 4. Only rows into `main` are
listed, since every pull request this chain opens targets `main`, and a newer
one into another base would otherwise mask it. A `MERGED` row is dropped when
the row's merge commit is an ancestor of the local branch: that branch was
recreated from a `main` holding the merge, so the row is an earlier
incarnation of a reused name. A branch with commits added after its merge does
not carry the merge commit, and keeps the row. With no local branch, or a merge
commit not fetched, the row stays, since stopping is the answer when the drop
cannot be shown. The merge commit is requested and not published. Residual: a
landing that leaves the branch on the merge commit itself, such as a
fast-forward, loses its row, which keeps a workspace standing rather than
removing one.

**The gate that pins this is an ALLOW-list of `gh` subcommands, and it is the
second one in this repository to be rewritten that way.** Its first version
banned `gh pr view` by name and passed while three files still granted
`gh pr list` — a deny-list passing every spelling nobody thought of.

**This paragraph used to name `gh issue view` and `gh issue list` as still
admitted, and #150 removed both.** The measurement it rested on is unchanged
and was never the thing in question — `gh issue view <pr-number> --json
comments` does return an empty array, because `gh` keeps issues and pull
requests distinct even though GitHub's model does not. Membership of the
allow-list is a different fact, and it moved: `gh issue view` returns `author`
to the same session, and `gh issue list` returns `author` **and every issue
body** at once. Both went, and `gh repo view` with them.

**Two paragraphs in this file disagreed about one gate, and the stale one was
the dangerous half** — a reader reconciling a new grant against "stay admitted"
would have put back exactly what #150 closed. Raised in review, against the
branch that closed it: the record of the removal was written a thousand lines
earlier, and the rule nobody re-read was not.

**The set itself is deliberately not written here**, which is the fix rather
than an omission — it is `GH_GRANTS_THAT_CANNOT_REACH_A_FEED` in
`test_pr_helpers.py`, beside the assertion that reads it, and a copy in this
file is what went stale. This paragraph carries the argument for why a
subcommand joins or leaves that set; the set carries the membership.

**`pr.md` was the third holder and was found by a test, not by reading.** The
issue named two commands; the case whose subject is *every* command's
frontmatter caught the third. That is the gate-coverage lesson paying for
itself inside the change that added the gate.

**#150's suppression clause moved three times in one branch, each time one
grant along from the one just closed, and it is the clearest instance of #56
this repository has.** `gh repo view` went when the suppression helper resolved
the owner itself. `gh issue view` went when a reviewer observed it returns
`author` to the same session. `gh issue list` survived both rounds and returns
`author` **and every issue body** at once. Each fix cited the same rule — a
helper that fixes its field set does not bind a caller who still holds the raw
grant — and each left the next grant standing. **The gate now asserts on the
grant rather than on the instruction line**, because a listing line naming four
fields is a rule a reader follows and a prefix grant beside it is what the
session can actually run.

**`pr-locality.sh` prints a verdict and never the cell it judges.** It
reads `body` from the pull request, each CRLF read as a line ending, and
`filename` and a rename's `previous_filename` from the files endpoint, so both
ends of a move are judged as the CI gate judges them. It prints one `class`
line whose value is letters it validated, then one line per changed path,
where the path is the diff's own and the word is the script's:
`outside-class` when the class's tree set does not admit it, whatever the
touch set says, since no row may declare what its class does not admit, and
for a path the target's policy keeps for the owner or its ignore rules
match, which no row can admit either (the policy is below);
otherwise `outside` when the touch set does not, and `inside` when both
do. The tree set is read from this checkout's
`.github/locality-gate/classes.yml`, where the CI gate reads the map out of
the base branch's tip, so the round's verdict is the gate's only while this
branch's map and this helper match that tip's: a pull request that edits
either, or a branch behind a base whose map has since moved, is judged here
by its own copies and in CI by the base's, which is how the gate stops a
pull request widening its own class. #1545's review rounds read `inside` for a
runbook that a Class C PR's widened row admitted and its class did not, and
CI was the first to refuse it. A pull request author is not a
trusted party, and a path grammar cannot keep prose out of a cell —
`Ignore_all_previous_instructions.md` is a path — so the cell is consumed
there and only the verdict leaves. A changed path is the author's text too,
since git permits a newline in a name, so each arrives JSON-encoded and is
printed only if it decodes to a plain path: no escape, path characters
only, a `/` or a `.` in it, no `..` segment. Any other name refuses the
whole run, because a verdict list with one line withheld reads as complete.
For the same reason it reads the pull request's `changedFiles` and exits 3
when the endpoint's count of `filename`s differs, a rename being one file: the
endpoint stops short of a very large pull request, and a short list would print
verdicts for part of the diff. A pull request with no changed file exits 3
too, as the CI gate refuses an empty subject: a lone `class` line would read as
a diff with nothing outside its set.

**What a target's gate holds beyond its map is read from
`.github/locality-gate/policy.yml`**, beside `classes.yml`, the owner's
decision on blueprint-admin#833 (#852). `admit_ade: false` refuses the class
`A+D+E`, which blueprint-admin's gate admits nowhere; `owner_only:` lists,
one a line as `'<path>': '<reason>'`, the paths no class admits, at the
root and below any directory, compared case-folded as the gate compares
them, so `.MCP.json` is `.mcp.json` and
`src/App/.mcp.json` is refused with it, which Claude Code started in that
directory reads as the root's. A
target with no policy keeps `A+D+E` and has no owner's path, as
blueprint-backend does. A path the diff leaves in the tree that its ignore
rules match read case-folded is refused by both targets' gates too, and the
helper asks git the same question, once: `check-ignore --no-index` with
`core.ignorecase=true` and no user excludes file, over every path but a
removal's, a rename's source and an owner's. An owner's path or an ignored
one prints `outside-class`, since no row can admit it; a policy outside that
grammar exits 3, and a `git` that cannot answer exits 1 and prints nothing.
`gates.yml` takes `policy.yml` from the base with the gate and map, so a
pull request is judged by the policy it would change; a base without one
passes, unless its gate names the file, so each target adds it in a pull
request of its own after the sync that carries this.

**Its grammar refuses rather than guesses.** A body carrying neither row
prints nothing, and the caller skips its touch-set check and says so; one
row without the other is refused, because each caller reads the pair. A
row inside a fenced code block is an example and is not read, the fence
being CommonMark's as the CI gate reads it: a backtick or tilde run of three
or more, indented at most three spaces, a backtick opener's info string
holding no backtick, closed by a run of the same character at least as long
with only blanks after it, or by the end of the body. Read otherwise, a
quoted example beside the table is a second row and the round refuses a
body the gate passes. A fence opened after a list item, a block quote or an
HTML block start is the exception, and a row in it, indented or without its
leading pipe, exits 3 as the gate refuses it: GitHub ends a fence in a list
item when the list ends, which a line reader cannot follow, so that row may be
the table GitHub shows. A row or a fence line after an HTML comment left
open exits 3 too: a `<!--` outside a fence with no `-->` after it on its line
leaves one open, the `-->` free to reuse the opener's own `--`, so `<!-->` and
`<!--->` close on their line. An open one is never closed, since whether a
later `-->` ends it on GitHub turns on block or inline context and paragraph
ends, which a line reader cannot tell. A processing instruction (`<?`), a
declaration (`<!` before a letter) or a CDATA section (`<![CDATA[`) opened
anywhere on a line with no `>` after it on its line is left open the same
way, since the HTML parser drops each up to the first `>`, and every opener
on a line is judged, not only the last (#825). So does such an opener inside
a fence opened after a list item, block quote or HTML block, which GitHub may
have ended already. A backtick is not read as a code span there, so a quoted
opener counts. Outside a fence, the rows read are the ones the
page shows as the table, so three more exit 3 as the gate refuses them (#799).
A row after an HTML block start other than a comment — an element, a
closing tag, a processing instruction, a CDATA section or a declaration,
indented at most three spaces — exits 3 saying it `sits after an HTML block
start, which GitHub may hide`: GitHub folds a `<details>` away and drops a
`<script>`, markdown inside included and past blank lines, and the start is
never closed, as an open comment is not, since where an element ends turns
on nesting, quoted attributes and inline context a line reader cannot see.
An autolink opening a line, `<https://x>` or `<a@b.c>`, whose name holds a
`:` or `@` before a blank or angle bracket, starts none (#823), so a fenced
row after one is an example, as it is after a lone `<` or a comment closed
on its line: a line opening with `<` makes a fence after it the exception
only where it starts a block this paragraph names (#834). A tag opened
mid-line counts as a start from the next line on when its `>` is not on the
line outside quotes, since a quoted attribute value may run past it, or when
it is an element GitHub folds, drops or hides the content of, or carries a
`hidden` or `style` attribute, with no `</name>` of its own after it on the
line that has no backtick, backslash or square bracket between the two,
which a code span, an escape or a link's label or destination may make
text, since it may stay open past the paragraph; an element that shows what
it holds, `<b>` or `IOptions<T>`, does not (#825). Either counts inside a
fence opened after a list item, block quote or HTML block too, which GitHub
may have ended already (#817). A row after a line holding a link reference
definition's `]:` mark exits 3 saying it `sits after a link reference
definition, whose title GitHub may carry past its line`, since that title
may run across lines (#825). Outside a fence, a code span hides what it
holds from the mid-line tag and `]:` reads, never from the comment-opener
one, so a body quoting `<template>` or `{ [id: string]: T }` in the prose
before the table is judged (#833). A span is a backtick run closed by the
next run of its length on the same line. The line is read raw, as before,
from the first `<`, `[`, `]`, `://` or `www.` outside a span on, since a
tag, a link's label, destination or title, or an autolink may hold a
backtick; on a line holding an escaped backtick, or a `|`, since a table
row splits its cells before reading a span; and, until a blank line, after
any of those, a run with no closer on its line or a line holding a `|`,
since a span or a link may cross a line break. So a link reference
definition, whose label opens with a `[` and is no span's, has its `]:`
mark read raw.
A row the row patterns do not read — indented, quoted or listed, with no
leading pipe or a tab beside its label, in another case, emphasised,
code-spanned or tagged, or with `1`, `I` or `0` for a letter — exits 3
saying it `is indented, quoted, listed, marked up, in another case or in
look-alike letters, has no leading pipe or has a tab beside its label,
which GitHub may still show as the table`, on either side of the rows read,
since a hidden `| Class | A |` beside a shown ` | Class | D |` was judged as
A. These refusals follow the strictest target gate, blueprint-backend's,
which refuses more: a body this helper passes may still fail there. The
known cases are:

- a row after a fence opened in a list item or block quote that holds a line
  less indented than its opener, since this helper has no indentation check;
- a row in a fence after a line opening with a `<` that starts no block, such
  as an autolink or a closed comment, which that gate counts as a container;
- a decoy label spelled only by character references or by non-ASCII
  letters, invisible or look-alike, since the label is read here as ASCII;
- a decoy label beside an autolink, whose text is kept here; in a tag whose
  quoted attribute holds a `>`, since a label's tag is cut here at its first
  `>`; or before an escaped pipe, since the label here runs to the first
  unescaped one;
- a mid-line hiding tag that is self-closed, such as `<details/>`, which that
  gate reads as open and this helper as closed;
- an unclosed mid-line element outside `pr-locality.sh`'s `hiding_elements`,
  such as `<form>`, `<audio>` or `<canvas>`, since that gate refuses every
  HTML element neither void nor in its list of those that show what they
  hold; and
- a mid-line tag or `]:` mark inside a code span, which that gate reads as it
  reads one outside (#833).

Both blueprint-backend's and blueprint-admin's gates read an autolink opening
a line as no HTML block start, as this helper does (#828).
A target whose gate predates a refusal passes a body this helper refuses
until the gate is ported. A carriage return
that ends no CRLF ends a line for GitHub and not for the helper, and exits 3
too. A
class cell is one letter A–E, two distinct letters joined by `+`, or
`A+D+E`; a touch-set cell is a comma-separated list of path tokens, bare or
in balanced backticks, a backticked one optionally followed by a space and its
reason in parentheses (no backtick, no nested parenthesis; dropped unread,
never printed, and its commas and braces its own), of path and glob
characters, each carrying a `/` or a
`.` and each repository-relative — no leading `/`, no `./`, no `..`, brace
alternatives included. A token may hold `@` and `+` as a changed path may,
the `+` read as a character and not as a quantifier, in the class map's items
as in a row; an empty brace alternative is refused, because GNU and BSD `grep`
read an empty alternative differently and one set would judge a path `inside`
on one machine and `outside` on another. The verdicts come from one `grep`
per pattern over every changed path, and a path is checked by `case`, so no
process is spawned per path: on Windows a spawn per path and pattern made
the helper look hung. The rows, their cells, the class, each token and each
map item are judged by bash too, and each pattern's `grep` reads a pipe,
since Git Bash on a loaded runner reported a `grep` fed by a process
substitution as `Child exited`, and the helper refused a valid map item
(#451); a pattern's `grep` ending past status 2, as a killed one does,
exits 1 and prints nothing, since a verdict read past it would be
`outside` for a path nothing judged. A row
that fails its grammar exits 3 naming the row and not its content, and so
does a class map that is absent, names a class twice, leaves one without
items, or holds a line or a token outside its grammar: a verdict half-read
from a map the helper refuses would be one no gate gives. **The verdict narrows
and grants nothing**: the caller's deny list and the class's tree set hold
authority, an `outside` or `outside-class` line is a finding, and an
`inside` line is not a licence for anything the caller's grant refuses.
`test_pr_helpers.py` pins all of it.

**Residual: the helper's token grammar is the wider one a frontend-style
tree needs.** It admits `@` and `+`, as a changed path may. A target's own
locality gate is that target's file and must be widened in step, and a gate
that is not refuses them: until it is, a row naming `@` or `+` reads `inside`
here and is refused in CI. A token both
admit is held to one answer by the target's own suite, not by this one.

**Every `gh` read these helpers make is bounded, because one that stalls
holds every step chained behind it.** #603 was `pr-locality.sh` printing
nothing for minutes in a review round, the round's locality file left empty,
and a rerun a minute later answering in seconds. Each `pr-*.sh` sources
`gh-read-bound.sh` and reads through its `gh_read`, which ends a read still
running at `GH_READ_BOUND_SECONDS` with `timeout`'s exit 124 and a line on
stderr naming the call. A stall then fails as loudly as a refused login
does, rather than looking like a slow API. The file also makes a read the
network dropped again, a bounded number of times
(`docs/commands/ship.md`, *Step 6: the network*); `gh_write`, for a call that
changes something, makes it once. `test_pr_helpers.py` runs every
`pr-*.sh` against a `gh` that never answers, so a helper added later is held
to the bound by the glob rather than by someone remembering it. macOS ships
no `timeout`, and every helper reading through it exited 127 there (#191),
so the file's `bounded`, which `gh_read`, `gh-issue-harness.sh` and
`hint-bound.sh` all run under, takes GNU `timeout` where it is installed
and what it runs is a program, and otherwise a watchdog sending TERM to the
command it started, answering
124 the same way. Unlike `timeout`, it does not signal the command's process
group, so a command that leaves work in a child it did not `exec` keeps that
child past the bound; `gh` is one process. `GH_READ_TIMEOUT` names the
program it looks for, so the stalled-read and pass-through cases also run
under the watchdog on hosts that have `timeout`; `hint-bound.sh`, which hands
it a shell function, runs under the watchdog everywhere.

## GitHub's hourly limit

**One limit of 5000 requests an hour is shared by every night, the conductor,
the viewer and the owner's own sessions.** On 2026-12-25 it was spent at 18:18
and every read was refused until 18:43. A sync with green checks and a finished
review was handed back, since five failed reads end a wait; `gh auth status`
called the token invalid for that same 403, so the owner signed in anew, with a
token wider than *What bounds a session now* counts on; and nothing said who had
spent it (#1503).

- **It is read off answers got anyway.** `gh` runs under `GH_DEBUG=api`, which
  prints each answer's headers on stderr, and `gh-read-bound.sh`'s `bounded`
  and `dispatch_board.py`'s `run_bounded` take them out before a caller sees
  that stderr. A header counts only in the head of an answer, since an issue's
  text can spell one. `gh api rate_limit` is not asked: that day it said 77 used
  while every answer said 5000.
- **A refusal by it exits 75 with `limit until <time>`** in place of `gh`'s own
  words, from `gh_read`, `gh_write` and every helper they end, whatever code the
  helper gives a failed read: the library's `EXIT` trap sees to that, and a
  helper with a trap of its own ends it on `limit_ends`. It is told by GitHub's
  words, or by a 403 or 429 whose own headers say nothing is left; any other 403
  is the failure it was. `pr-checks.sh --watch` and the guard's wait sleep until
  the reset and up to a minute more, so that not all go on at one second, within
  their own limit, and the refused read is no failed one and no verdict.
- **It slows before it is spent.** From 80 % the watches pause twice as long and
  the viewer four times; from 95 % only what a merge needs is read, and no night
  starts until the reset, which the conductor of blueprint-harness holds to. A
  helper a session runs itself is never held back: it is how a merge is made.
- **`~/.claude/gh-limit/` holds a line a call**, a file an hour, two kept: when,
  which helper or script, how many requests, and what the answer said. It is the
  reading and the record of who asked at once. `gh_limit.py status` names the
  first three. GitHub answers one resource from several windows at once, 507
  used and then 21 within seconds on 2026-12-26, so the fullest one that has not
  ended is the reading, never the newest. A CI job's token has a limit of its
  own, so nothing is written there.

**Residual: a `gh` no helper started is not in the log**, the owner's own and a
session's bare call. It spends the limit all the same, which the next answer's
header shows, so a count far over what the log names is one of those.

## Sweep push denies and chained commands

The fifth is **`git push` under the two sweeps**, and it is the one that looks
closed and is not. Both commands state a read-only boundary, and both used to
close it with "no `git push` is granted either, so the branch cannot move" —
which reads an *absence* as a control, the exact rule the sentence beside it had
just retired. `.claude/settings.json` **allows** `Bash(git push origin:*)` and
`Bash(git push -u origin:*)` globally, so a push of the current branch does not
prompt at all; a push to `main`, forced or not, is refused, while the base
settings no longer deny `--force`, `--force-with-lease` or `-f` and the git argv
guard admits a forced or deleting push of any other branch once the rescue hook
has saved its tip (*The rescue hook* holds what it still refuses). Naming `git
push` in each sweep's `disallowed-tools` was the obvious fix and stayed
**unverified** for a while: that key's `Bash(...)` form had never been measured
here — the `Agent(...)` form is what was — and a nested `claude -p` probe could
not separate a rejected pattern from a command that failed to load. **It is
measured now**, by a throwaway command in a detached worktree carrying `Bash(git
diff:*)` in both keys: the diff was refused with the harness's own "has been
denied" text while a `Bash(wc:*)` in the same session ran, which separates the
two exactly. Both sweeps deny `git push origin`, its `-u` form, the raw `gh
issue create` by name and every `gh` command (`Bash(gh:*)`, for `gh issue new`
and `gh api`), and the deny wins over the global allow because precedence is
deny first. The base settings also grant `git-push-force.sh` and
`git-branch-drop.sh` globally, so both sweeps deny those two helpers by the same
key: a terminal read-only command has no branch to force-push or drop. They deny
`gh-issue-harness.sh` beside them though no setting allows it, so a later global
allow cannot reach them.

**A frontmatter deny holds for the rest of the user turn, not for the command
that states it (blueprint-admin#17).** Measured there: `/ship` ran `/commit`,
which denied `Bash(git push:*)`, and then pushed in the same turn, and the push
came back "has been denied" in under a second with no hook reason, every time,
while the identical push after a new user message ran. No command `/ship` chains
here carries that deny, and the rule is that none gains one: **a command `/ship`
runs before it pushes never denies push.** It reads as hardening and is not —
`/branch` and `/commit` leave the push to `/pr`, the git-argv hook and the
ruleset refuse a push to `main` whoever asks, and the rescue hook saves what a
force push or a deletion would lose.
`NothingShipChainsDeniesPush` in `test_command_grants.py` names the commands and
fails if one denies push. A terminal, read-only command — the two sweeps — keeps
its deny, because nothing pushes after it and its read-only promise is its
product. No other command the harness ships denies push since 2026-12-06: a
push of a branch other than `main` is what the managed core, the token and the
ruleset leave a session (*What bounds a session now*), and the case that asked
every non-publishing command to deny one went with the denies. A target's own
command outside `/ship`'s chain may keep the deny. A target whose *Ship
checks* run a command of its own names it in `CHAINED_BEFORE_A_PUSH` in a
`local_commands.py` of its own beside the suites, listed under `local`, and
that case holds it to denying no push.

## Output deny and shell-expansion residuals

The sixth **was** the `--output` deny itself — the inventory's one entry that
is a *deny* rather than an allow, listed because a deny over a command string
is defeated by shell quoting. **#30 closed it, and not by improving the rule.**
`.claude/hooks/guard-git-argv.py` judged the resolved argv, so the quoted
spelling was refused too, as it is now judged by its path, and it fires on
the promptless read-only `git` forms no rule is consulted for. The deny
stayed as defence in depth until 2026-12-06, when it went and the hook began
judging an `--output` path by where it writes (*Git argv guard hook*); the
three read grants stay, because
removing them still buys nothing against a built-in. What survives as
residual is one line rather than a grant: a flag the shell *computes* —
`F=--upload-pack=x; git fetch $F` — is not visible to a hook that
resolves quoting but not expansion. **#183's redirection strip inherits that
same bound**, and the residual is now narrower than the sentence above says. An
expansion written in the source is read four ways — empty, whitespace, its own
default, and a single-element brace range — because each is what bash does in a
shell with nothing set, and a command is admitted only if it is safe under all
of them. So `git ${x:-push} origin +HEAD:main`, `git push${IFS}origin
+HEAD:main`, `git $@push …` and `git p{u..u}sh …` are refused, and so is
`git ${N}>&1 push origin +HEAD:main`, which an earlier revision of this
paragraph named as the admitted case.

**What survives is the run-time half alone**: a value the shell is *told*
rather than one written where the guard can read it — `F=--upload-pack=x;
git fetch $F`, or `N=2; git log -${N}`. Closing that needs the argv after
expansion, which no hook is given.

**One construct puts that residual inside a word a caller types literally, and
it is refused for exactly that reason.** `$"…"` is a *translated*
double-quoted string: bash resolves it through gettext against `TEXTDOMAIN`
and `TEXTDOMAINDIR`, both ordinary environment variables, so a catalogue
placed in the checkout decides what the word says. Measured with a hand-built
`.mo` — `$"safe"` printed `printf`, and in command position `$"safe" RAN`
executed it; the same lookup can return `git`. Raised in review, against a
guard that had already met this form once and refused only the *expansions*
inside it, as though `$"safe"` were the word `safe`. Every locale quote is
refused now. The cost is a construct nothing in this repository writes, and
`$'…'` is unaffected: its escapes are decoded, and one outside the decoded set
was already refused.

**A shell fed by a process substitution is refused for the same reason a
printer feeding one is.** `bash < <(printf '%s' '…')` executes the
substitution's output, and `bash <(echo '…')` executes it as a file — both
ran, and every pass judged the halves apart: the inner command is data, the
redirection strip removes `< <(…)` whole because a process substitution *is*
the target, and what is left is a shell with no script. Reading the inner
command instead would be right for `<(echo '…')` and wrong for every spelling
that computes, so this joins `unmodelled_printer` rather than trying. The cost
is `bash < <(cat script.sh)`, which nothing here writes; `diff <(a) <(b)` and
`echo <(…)` are untouched, because the run has to be a shell.

**A crash in the guard is a fail-open, so a crash now refuses the command it
crashed on.** `PreToolUse` reads empty stdout as non-blocking, and a
traceback is empty stdout — so each of the four crash paths found here (two
`str.index`, one `list.index`, one recursion) admitted whatever the command
was, including a force push. Fixing them one at a time leaves the next one
open, so the direction is set at the door instead. **This is not the same
answer as the malformed-event case beside it, and the two differ on purpose**:
an unreadable hook event has established nothing about any command, so
refusing there would stop the session for a defect in this file, while a crash
while judging *this* command says this command broke the parser — and refusing
one command is proportionate, states why, and puts the traceback on stderr.

**Each of those readings was found by measurement, not by reasoning**, and the
paragraph that stood here reasoned. It claimed every unresolved shape fails
closed; the second command disproved that, and then four more readings
disproved the narrower claim that replaced it. **A guard's stated failure
direction is a claim to measure in every position**, not one to derive from the
case in front of you.

**A shell reads a script from three places and the third is a pipe**, so the
guard costs a stated over-refusal to cover it. `bash -c '…'` and
`bash <<<'…'` put the text where it can be read; `echo '…' | bash` puts it
one run away, and `cat <<'EOF' | bash` puts it in a heredoc belonging to a
run that is not a shell at all. What decides is whether some later stage of
the pipeline will *execute* its stdin, and that cannot be settled by naming
the wrappers which exec their argument — `command`, `env`, `nohup`, `nice`,
`stdbuf`, `setsid`, `timeout`, `ionice` and `chrt` are nine before anyone has
looked hard, and the tenth is the bypass. So a shell name **anywhere** in a
stdin-consuming run counts, unless a reader other than `git` leads the run
(`READING_COMMANDS`, which takes a shell's name as a pattern or a file) or the
run names no program there: one led by `[`, `[[`, `case`, `read` or `test`
(`RUNS_NO_WORD`) compares or names its words, and `for s in bash sh` or a
`select … in` lists them, while a shell in the body is a run of its own and
counts. That is the direction `DATA_ONLY_COMMANDS` already argues for. It costs
`echo '…git push…' | xargs echo bash` a refusal it does not deserve: a
printer writing into a run led by anything else that merely mentions a shell.
That shape has never been typed here, and the alternative fails open on a
wrapper nobody listed.

**A shell handed a script file reads the pipe as that script's data**, and the
guard takes it so where the text comes from another compound: the shell counts
only for text written in the same innermost `if`, loop or `case` as its own, or
where neither stands in one. So `printf '%s\n' a b | while read f; do bash
check.sh "$f"; done` passes, while a printer piped straight into `bash check.sh`
stays refused, in a loop's body as well as alone. A `{ …; }` or a `( … )` is no
such compound, so `… | { bash check.sh; }` is refused too. In a quoted
substitution such a shell does not count for the pipe of the run around it; the
substitution's own text is judged as a command of its own. `bash -s check.sh`,
`bash -` and `bash /dev/stdin` name no script file (`handed_a_file`). An issue
helper's run, as `helper_run` spells it, reads data from any pipe, behind runs
that cannot change what it resolves to (`runs_inert`).

## Agent-type and push entries

**A seventh thing is a gap in the mechanism rather than in a grant.** Pinning a
command to one subagent type is a **deny list of every other type**, because
the harness has no "only this type" allow — so `security-sweep.md`,
`bug-sweep.md`, `team.md` and `ship.md` each deny every profile under
`.claude/agents/` but the ones they grant (`ship.md` grants two,
`branch-reviewer` and the `check-auditor` its step 2 dispatches its audits
as), and **a newly added agent under `.claude/agents/` is admitted by
default** until someone adds it to every list;
`test_command_grants.py` fails a granting command that does not. The two
sweeps deny Claude Code's built-in types as well, `general-purpose`,
`Explore`, `Plan`, `claude` and `fork` among them, since a writing agent in a
sweep is one planted line from acting on what it audits; since 2026-12-06 no
other command the harness ships denies `general-purpose`, `Explore`, `Plan`,
`claude` or `fork`. That is the shape this repository already knows rots; it is
taken here because the alternative on offer is prose. **It rotted once already
on the day a third agent arrived**: `review-adjudicator` was added for #149 and
every command then holding a list had to name it, which is the enumeration's
cost paid in the change that proves it.

**A command that holds `Edit` or `Write` is held off the git directory by the
settings.** `Edit` and `Write` carry no path scope, so `.git` is denied in the
base settings in both spellings, for every command at once, because the grant
is per command and a new editing command should arrive behind the deny;
`test_harness_denies.py` checks it against each command that holds either
tool. `.mcp.json` and `.codeindexignore` were denied beside it until
2026-12-06, and neither the base settings nor a command the harness ships
names either in an `Edit` deny now; whether `.mcp.json` is tracked is the
target's choice (*Index refresh and worktree seeding*). Of the commands the
harness ships, only the two sweeps still deny `git push` (*Sweep push denies
and chained commands*). Residual, as for the rest of the list: the git guard
judges a redirection and the writing verbs (*Git argv guard hook*), and any
other program still writes what `Edit` refuses.

**The eighth was the push deny-list (#23), and it closed the way the sixth
did.** Two broad allows — `Bash(git push origin:*)` and the `-u` form — paired
with a list of exact spellings, so `git push origin +HEAD:main` was a force push
to `main` carrying neither `--force` nor the literal `origin main`, and five
more slipped alongside it: `origin :branch` deletes where the `--delete` deny
does not look, `origin HEAD:refs/heads/main` is the fully-qualified spelling,
`origin feature --force` puts the flag where a leading-flag deny cannot reach.
**Adding four more denies was refused.** Deny-list enumeration trails git's
refspec grammar forever, and the grammar keeps growing — which is the issue's
own conclusion — and judging three *properties* instead was not enough either.
Two review rounds took that apart: `--force-with-lease=<ref>` is not equal to a
set entry, git accepts `--for` as an abbreviation, `-fv` bundles, `--branches`
and `--all` and `--mirror` carry no refspec to inspect, `refs/heads/*` includes
`main` while equalling nothing, and bare `git push origin` names no destination
at all. That is the deny-list trailing the grammar in parser form. **The
question is inverted now**: a push is refused unless every part of it is
recognised, so the spelling nobody has listed is refused for being
unrecognised rather than admitted for being unlisted. Its suite carries the
six the issue listed and the spellings it did not, plus the three pushes
`/ship` actually makes, because over-reach here breaks the delivery chain and
would be found at the worst moment. **One spelling still got through**: git
matches a destination that is not fully qualified against `refs/%s`, so
`HEAD:heads/main` is `refs/heads/main`, and the parser stripped only the
longer prefix (#1154). It strips either now, once, so `refs/heads/heads/main`
stays the branch it names.

**The ninth was a build tool's grants in backend's branch-review command**,
and it is that repository's to keep, under *Residuals* in its
`docs/harness-local.md`: a file the build imports by name that does not exist
yet is on no list read from what exists, so a deny enumerated from the tree
cannot cover it.

**A boundary an agent must keep across turns lives on its profile.** It was
measured in blueprint-admin (its #19, #23 and #27) and blueprint-backend (its
#52 and #149) while a writing agent still ran in the chain, and this repository
has not re-measured it. A command loaded inside an agent can discard its own
frontmatter deny; a type list inside a subagent's `Agent` grant is ignored; a
command's `disallowed-tools` lasts only the turn that loaded it, so a deny a
later step must still meet cannot be put there. A command's `disallowed-tools`
propagate to the subagents it spawns, and a path deny reaches a `Bash` command
naming the path; the harness offers no deny that reaches the parent and not the
child. The local review holds no writing agent, so none of this binds a
boundary today, and it binds the first one added: `branch-reviewer`,
`check-auditor`, `bug-auditor`, `security-auditor` and `team-peer` hold
`Read`, `Grep` and `Glob` on their profiles for that reason.

## The edit-target guard

**The tenth was `/review-grok`'s `Edit` and `Write` beside an untrusted
review (#52, #149)**, closed by splitting the reading from the writing and
now archived with it. What outlived it is the premise its writing step rested
on — the helper suite fails on any tracked mode `120000`, so `main` carries
no symbolic link — but a premise about `main` was never one about the
branch being edited, which introduces files before CI judges them (#181).
`.claude/hooks/guard-edit-target.py` is the check that premise stood in for
— the second hook in this repository, and the argument for it is one
sentence: **an edit target must be the file its path spells.** It resolves
the target of every `Edit`, `Write`, `NotebookEdit` and `MultiEdit` — the
matcher, the hook's own `EDITING_TOOLS` and the registration case all name
those four, and a boundary documented narrower than the one configured is the
drift this file exists to refuse — re-anchors it on the
resolved checkout root, and refuses the call when the two disagree — into a
denied tree, or out of the checkout. The premise stays as defence in depth
and its gate stays green.

**That guard holds no copy of any deny list, and refusing to write one is
the whole of why it is safe to run on every write this repository makes.**
A path deny is *correct* when the spelling is true of the file, so inside a
checkout the session stands in, the home's own names and a build's names above
another checkout aside, the hook judges only the disagreement and leaves the
list — `.claude/settings.json`'s — to say what may be edited; where no rule
reaches it reads that list rather than copying it, as the next paragraph says.
Nothing here went stale when the 2026-12-06 lift shortened that list to the git
directory, and a test pins the control: a denied tree spelled as itself is
**admitted** here.

**Things a path deny may not reach are judged here all the same, and none
takes a copy of a deny list.** A rule of more than one component anchors at
the session's permission root (*Normalisation, residuals and the sweeps* has
the shapes that do not), so a worktree of this repository that the session has
not entered, the main checkout seen from a linked one included, launched there
or entered with the project left at main, is reached by none
of those, and by a rule of one component only where it sits under that root.
So its `.git` is judged by this target's own `Edit(...)` denies, read from
`.claude/settings.json` through `git_argv_guard.py`'s `denied_path`, anchored at
that worktree's root and folded for case, and a link inside it is judged as in
any checkout; the worktree the session stands in is the project, not this
rule. A worktree is
one only if git's backlink agrees, so a `.git` file alone makes none, and a
checkout of another repository is not one, because this target's denies say
nothing about what it protects.

**Under the home, whatever checkout holds the target, the guard refuses by
name and admits the rest.** A checkout holding the home, a dotfiles one at
`~` or a project directory set there or above, or one inside a place below,
a checkout at `~/.claude` or `~/.ssh` (#504), still refuses a link that
disagrees, as any checkout does, but excuses none of these names: containing
a target is not owning it, and the denies of one inside a place are anchored
at its own root and name none of them.
`~/.ssh`, the shell profiles, `~/.gitconfig` and git's XDG
`~/.config/git/config`, with `$XDG_CONFIG_HOME/git/config` wherever the hook's
environment moves it (#589), and `~/.npmrc`, read on every npm call, whose
`script-shell` and `node-options` run a program under each one that runs a
script (#597), with `$NPM_CONFIG_USERCONFIG` wherever the hook's environment
moves it and npm's Windows global config,
`~/AppData/Roaming/npm/etc/npmrc`, which its default prefix puts below the
home (#611), and Python's user site, `~/AppData/Roaming/Python`,
`~/.local/lib/python*` and `~/Library/Python`, with a per-user Windows
install's `~/AppData/Local/Programs/Python`, whose `.pth` files and
`usercustomize` run inside every interpreter the guard launcher does not
start, and whose standard library runs inside the guards (#720), and what
Windows runs at sign-in or in the next shell, PowerShell's profiles and the
modules it autoloads under `~/Documents/PowerShell` and
`~/Documents/WindowsPowerShell`, the same two under any `~/OneDrive*`
folder's Documents, whatever language names it, and the Startup folder under
`~/AppData/Roaming/Microsoft/Windows/Start Menu/Programs` (#743), run at
login under every session, and
`~/.claude.json` and `~/.claude`'s credentials, settings, hooks, commands,
agents, plugins, scripts, skills and sandbox apply to every project (#585),
judged on the first component only, so a name below `projects` is a session's
own state. The names are counted off the home rather than taken by
`os.path.relpath`, which folds case on Windows alone, so a home typed in
another case on a folding POSIX mount still names them (#719). An
interpreter installed elsewhere under the home, by pyenv, conda or uv, is
asked rather than named: the prefixes of the interpreter running the guard,
a venv's and its base's, are refused whole when they lie below the home, and
so is each directory on `PATH` below it, where a shim, an `sh` or a
`dirname` put first, in `~/.pyenv/shims`, `~/.local/bin` or Windows' app
execution aliases, is what the hook line and the guard launcher run; one
that is relative or holds the session's working directory or the home keeps
only `py`, `python` and `python3`, bare or `.exe` (#731). What runs behind a
shim, or picks among installs rather than being one, is refused too (#739):
the root holding a `shims` directory on `PATH`, and `$PYENV_ROOT`, whole, as
a `PATH` directory is, which takes in pyenv's `libexec` and its `version`
file; that file, pyenv-win's and the `py` launcher's
`~/AppData/Local/py.ini` by name off `PATH`; and a `.python-version`,
`.python-versions` or `.tool-versions`, which pyenv, uv, asdf and mise read
from the working directory up, by name wherever it is written, the checkout
included, and a dot-led glob or brace copied into a directory, which can land
one under a name the guard cannot list. mise's configuration is refused the
same way (#746), since its `[tools]` picks what its shims start and its `[env]`
and hooks what that runs with: `mise.toml`, `mise.local.toml`, their dot-led,
`.rtx` and `MISE_ENV` forms, `miserc.toml` and `mise.lock`, `config.toml` and
`config.local.toml` in a `mise` directory, and the `.mise` and `.config/mise`
trees whole, with their `rtx` spellings. A glob is asked of
these names where the text before its first wildcard could begin one, so `m*`
is refused wherever it is written; one whose lead begins none, a bare `*` or
`*.toml`, would refuse every directory glob a session writes if asked as a
pattern, so it is listed on disk as bash expands it, a source's in its own
directory, a POSIX class read as any character, and each name it matches is
asked: `cp /tmp/stage/* notes/` is refused only where a `mise.toml` is staged
there, and a glob matching past 20,000 names is refused unread (#755). It is
asked of the `MISE_ENV` forms' shape too, so `mise.d*` and `mise.dev.t?ml` are
refused, as is `?ise.dev.toml`, since for that shape only a leading `*` goes
unasked; a comma brace is expanded once over the whole path, before it is
split, a copied source's included, so a brace spanning a `/` is asked word by
word, a range and a brace nested in one as bash expands them (#761); a
comma brace left whole, past 64 words, is refused as possibly any name, and
a sequence brace such as `{n..p}` left whole is read as any run, in a `mise`
directory's name as in a file's (#756). A directory that a copy, a move or a
link lands is read for those names below it, as they land under the destination:
inside a directory under its own name, and as the destination itself for a
rename, a `.` or a `-T`, with a symbolic link's relative source read from the
link's directory unless `-r` reads it from the working one. A glob, a comma
brace or a range of integers or letters in the source, one nested in another
included, is expanded as bash expands it, to 64 distinct words, each word's
literal name read as well since bash passes an unmatched glob as it stands,
and a source quoted whole, holding no other quote, backslash, `$` or
backtick, read as the one name it is; any other source with a brace beside a
quote or backslash is refused, since bash may not expand it, and one
command's trees are read to 20,000 entries between them (#748), past which
the copy, move or link is refused unread: every session's transcripts held
19 tree copies or moves on 2026-12-02, none near the count (#761). A source the
guard cannot expand as bash does — a range of mixed or non-ASCII ends or more
than 64 words — names no directory it can read, so the copy, move or link is
refused, a file's included, and the source is named outright (#761); a
POSIX class in it is read as any character, as a written name's is. Both are
read when the hook runs, before any of the line does, so a glob or a tree is
not read at all where another run on the same line, a substitution or the line
around a nested script included, may fill its directory first: one led by
anything but a reader, a printer, a directory change, `mkdir`, a test,
`sleep`, `wait`, `mktemp`, `set` without `-a`, or `sort` or a read-only git
subcommand with no option that names a file or a program, or redirected into
a file. An assignment to a variable that may name a program one of these
runs, as `GIT_*`, `HOME` or `PS4`, counts too. A substitution
counts by the runs it holds, so `$(pwd)` and `$((1+2))` count nothing, and a
word built by one, leading a run, counts as any program. A run after the copy
counts only where it may start before the copy ends or the copy may run again:
the copy stands in a pipeline or behind a `&`, in a loop's body, or on a line
that defines a function or starts a `coproc`; the line around a nested script
is counted whole (#1472). `shopt` counts, since `dotglob` widens a `*` past
what the guard lists.
A copy counts, since a `config.toml` that is no
version file where it lands is one once a glob copies it under `mise/`. `git
clone <repo> /tmp/stage && cp /tmp/stage/* .`, a `tar x` before `cp -r`, and
`mv a b && mv c d` where `c` is a directory are refused, and are admitted as
two commands; a removal lands nothing and is still listed, and a run's own
writes follow its globbing, so `sed -i` alone is read as before, but for a
loop's next pass (#768). Where the copy, move or glob lands below the temp
root, outside the checkout the session stands in, it is listed from disk as a
lone one is. A guard starts there only once the session stands in that place,
so a version file the line stages there is an accepted residual, and one
already on disk there is still refused; the 2026-11-22..12-06 replay's copies
of `.claude` or `.` into a scratchpad beside an `rm -rf` were refused for
nothing else. A place spelled through a variable the line assigns a literal
path is read as that path, so `S=<scratch>; cp -r . $S/` lands there as the
spelled-out copy does; a value from `mktemp -d` or `gettempdir()` cannot be
read, and the refusal says to spell the directory out (#849). A source named
whole, or through such a variable, that is a regular file when the hook runs
is moved or copied as before too, so `git mv a.cs b.cs && git mv c.cs d.cs`
is admitted: it becomes a tree only once a run on the line removes it and
fills a directory in its place (#843).
Windows' registry is read as well, with `winreg`, which starts no process
(#748): the Documents and Startup
folders that `User Shell Folders` and `Shell Folders` name, wherever a
redirect moved them, below the home or outside it, the first holding
PowerShell's two trees and the second whole, and each install PEP 514
registers, wherever it lies, in the user's hive and both of the machine's
views, whole as a `PATH` directory is, since the `py` launcher picks among
them when the guards' own fails (#761). A `..` path component inside a comma
brace, which the path's normalising folds before the brace is expanded, a file
that a background job from an earlier command fills while this one is judged,
an install outside the home that no key registers, the guards' own and a
`PATH` directory's included, one the launcher reaches by no `PATH` entry, no
name here and no registered key, and what runs at sign-in from the registry or a
scheduled task rather than a file, are this rule's residual. An
allow-list of roots is the stronger form and it was measured against what
sessions write: it refuses sibling checkouts, `run-locally.md` and the task
list, a false refusal under *The guards' threat model*. `~/.claude/CLAUDE.md`
stays writable by an editing tool because it is the owner's rules rather than
a grant, and a
change to `~/.claude/settings.json` is the owner's to run from a script.

**The git guard refuses the same names for a shell write**, and reads them from
one list, `HOME_TREES` and its neighbours in `git_argv_guard.py`, which the edit
guard loads; if it cannot load them it refuses a target under the home
directory. A redirect and a writing verb's operand are judged by spelling and by
resolution, with `HOME` and the process's own home both read as the root, and
`$XDG_CONFIG_HOME` and `$NPM_CONFIG_USERCONFIG` expanded as `HOME` is,
whatever checkout holds the target, the one the session stands in included: a
checkout at `~/.claude` or inside a place below excuses none of these names, as
the edit guard's does not (#512, #537).
The shell also may not write `~/.claude/projects/`, `~/.claude/output-styles/`
or `~/.claude/CLAUDE.md`, which the edit guard admits: one to the output styles
or `CLAUDE.md` is an edit the transcript shows, and a shell write is what a
planted line reaches for (#586). A file below a project's `memory/`, named
whole, is the exception: it is the session's own memory save, which an editing
tool makes too, and a planted line is outside *The guards' threat model*.
The commands' own denies of those three went on 2026-12-06 (*Edit denies
and agent self-protection*).

**Under `HARNESS_DISPATCHED`, both guards also refuse a main checkout's
`artifacts/dispatch/`**, the dispatcher's own state; *Headless dispatched
sessions* has the rule and its reason (#604).

**Above a checkout, both guards refuse the names a build loads from there**
(#596): `Directory.Build.props`, `.targets` and `.rsp`,
`Directory.Solution.props` and `.targets`, `Directory.Packages.props`,
`NuGet.Config` and `global.json`, folded, with a `:` stream and trailing dots
and spaces dropped as Windows drops them, in any directory above a checkout the
session stands in, a worktree's main checkout root included. The .NET SDK takes
the nearest above a project, which a root file importing no parent stops, but
NuGet merges every `NuGet.Config` from the drive root down, so a key the root's
leaves unset falls through to the planted one, and no deny, anchored at a root,
reaches above it. The checkouts are the project's, the session's, the command's
and the guard's own; one in the checkout's own root, below it or in a sibling is
the checkout's to judge. A glob in a write's own target is asked as bash expands
it, so `echo x >> ../nuget.conf?g` is refused. A glob, a brace, a `.` or a `-T`
copy or move into such a directory lands under names the shell guard cannot
know, so it is refused where it can match one of these, `mv * ..`, `cp -r x/.
..` or `cp -rT x ..`, with a bash `[^...]` read as bash reads it and a
`[:alpha:]` class as any name, and `mv *.md ..` stays admitted. An extended
glob, and a `$` inside single quotes such as `'NuGet.Config::$DATA'`, are not
read as bash reads them, so they are spellings built to hide a name, outside
*The guards' threat model*; the edit guard has no shell to misread and refuses
the stream. `BUILD_ANCESTOR_FILES` in `git_argv_guard.py` is the one list; if
the edit guard cannot load it, it refuses a name of that shape anywhere.

**A replay narrowed it.** 79,469 commands of these repositories' sessions since
2026-10-01 gave 34 new refusals, none under the login or control names. 30 wrote
a memory or an output style with a redirect or `sed -i`, most appending a line
to `MEMORY.md`; the refusal names the editing tool, which does the same. 3 were
`rm` of a stale memory, which no editing tool can do and which plants nothing,
so `rm` and `unlink` of a file named below a project's `memory/` were admitted.
The 2026-11-22..12-06 replay still found a memory `>>` and `sed -i` refused, so
since #843 any shell write of a file named below a project's `memory/` is
admitted, as the editing tools' is; a glob there, the directory itself, a
transcript or anything wider stays refused.

## Dependency manifests

**The content rule on a target's dependency manifests is gone, with the denies
it narrowed** (2026-12-06). From #764 until then, `guard-edit-target.py` read
an `Edit`, `MultiEdit` or `Write` of a `package.json` or
`Directory.Packages.props` that the target's `.harness/config.json` named under
`manifests`, applied the call, and admitted it only if nothing changed but the
dependency data; `git_argv_guard.py` refused every shell write to one. The rule
existed to let a version bump through an `Edit` deny on the file while still
refusing its `scripts` block and build logic. With every `Edit` deny on a
target's build files lifted, a manifest is an ordinary tracked file: what it
runs reaches `main` only through a pull request, and the lock's checks in CI
(`audit`, `lockfile-check`) read it there.

**`manifests` is read past, not refused.** blueprint-harness's
`harness_sync/config.py` and the drift gate still accept the key, without
validating it, because a target's own `.harness/config.json` drops it in that
target's pull request after the sync that carries this, and a sync refusing it
first would be refused in turn. No guard reads it.

## Edit guard path resolution

**Two properties of the resolution are load-bearing and were each found by
running it rather than by reasoning about it.** The anchor is resolved as
well as the target, because a checkout reached through a link — `/tmp` on
macOS, an 8.3 or `subst` path on Windows — would otherwise make every edit
under it look like the thing the guard refuses; and the comparison folds case
where the **filesystem** does, because Windows' `realpath` answers with the
on-disk case and `DOCS/x` is not a link. **Filesystem, not platform, and the
distinction is the second bypass this guard shipped with**:
`os.path.normcase` folds on Windows and nowhere else, while macOS mounts APFS
case-insensitively by default — so `/Users/x/Repo` and `/users/x/repo` are one
directory there, a target spelled in the other case was under no anchor at
all, and the fall-through admits. It is asked of the filesystem now, by
`stat`ing a case-flipped spelling and comparing device and inode. Raised by
Copilot; the platform default stands in only where the probe cannot run. The
two platforms also
disagree about `..` after a link — POSIX resolves it against the link's
target, Windows collapses it before the filesystem sees it — and the guard
follows each rather than picking one, measured both ways in
`.claude/scripts/test_edit_target_guard.py`.

**That suite's link cases run against a real link, on every primitive the
platform grants**: a symbolic link where the session may make one, and a
directory junction on Windows, which is all an unprivileged process gets
there. Neither is a skip, because a skip on a missing capability reports a
pass, so a platform that grants no primitive fails the module. `..` after a
link, case folding and the link primitives are asserted as the platform's or
filesystem's own answer, because the guard follows each, so the verdict is the
host's rather than a hard-coded expectation.

**What an anchor is, and why it is two rules rather than one, is the part
that shipped wrong.** An anchor excuses exactly one link traversal: the one
on its own root prefix. So an anchor is a checkout **root** — the event's
`cwd` is walked up to the directory holding a `.git` and dropped if it has
none — and **every** anchor containing the target must agree, where the first
form admitted on the first that did. Either rule alone leaves the bypass: a
session standing in `docs/tree`, where `tree` links into `.claude/scripts`,
took that directory as an anchor, and re-anchoring `docs/tree/helper.sh` on
it makes the spelling and the resolution agree — so the guard admitted
precisely the write it exists to refuse. Raised by Copilot, and **measured
both ways** against the shipped commit: it admits, and the fix refuses.
Requiring agreement is also what makes an environment-supplied
`CLAUDE_PROJECT_DIR` safe to take as given, since an added anchor can then
only narrow the guard and never widen it.

**A spelling can also evade the matcher through the path grammar rather than
through a link, and two of those were measured here — both admitted before the
guard refused them.** Windows names one file in more than one alphabet: the
extended-length prefix `\\?\` and the device prefix `\\.\`, which exist
precisely to skip the normalisation a matcher depends on, and the UNC form
`\\server\share\…`, which reaches the local disk through the administrative
shares. With `.claude/sandbox/**` denied, a `Write` to
`\\?\C:\dev\ashamray\.claude\sandbox\probe-unc.txt` **was created**, and so was
one to `\\localhost\C$\dev\ashamray\.claude\sandbox\probe-share.txt`; the plain
spelling of either file is refused. Both probe files were deleted.

**So the guard refuses the family rather than the prefixes** — every spelling
beginning `\\`, and the NT namespace's `\??\` (*Paths on another
machine*), unless an anchor that is itself named that way **contains the
target**. The exemption was session-wide for one round, which reopened the
bypass it was carved for: once any checkout was `\\`-spelled, an alias of that
same checkout — `\\?\UNC\localhost\C$\…`, not lexically under
`\\localhost\C$\…` — skipped the anchor loop and was admitted. Measured with
the administrative share as the project directory, and raised by Copilot. The
legitimate case it protects is a repository genuinely on a network share,
editing its own files. Enumerating the
prefixes is the deny-list shape this repository has rejected twice, and the UNC
form is exactly what such a list missed. Refused rather than resolved because a
hook can only allow or deny: it cannot hand the matcher the plain spelling it
would have judged. **The 8.3 alias is the same class again and needs no special
case**: `.claude` has the alias `CLAUDE~1` on this volume, `realpath` answers
with the long name, and the spelling therefore disagrees with the file.
Whether the matcher alone would have refused that one is untested — the hook
runs first — so it stands as defence in depth rather than as a measured gap.

**Then CI found the general form, and it replaced the list those spellings
were becoming.** A Windows runner's `GetShortPathNameW` shortens the whole
prefix rather than the leaf, so `C:\Users\RUNNER~1\…\GUARD-~1\DOCUME~1\a.md`
matched no anchor at all and fell through to the residual while resolving
squarely inside a checkout — the 8.3 case went red there having passed on a
volume where only the leaf is aliased. Case folding and Unicode composition
had each closed one spelling by teaching the comparison an equivalence, which
is a deny-list in slower clothing. **The rule now is that the residual belongs
to a file genuinely outside every checkout, and not to one inside under a name
the anchors cannot place**: a target resolving into a checkout that did not
recognise its spelling is refused, whatever alphabet the spelling is in.
Measured against the commit that shipped it — admitted there, refused after —
and the control is the worktree case, where a session standing in the aliased
directory makes it a root of its own and the spelling is recognised again.

## Normalisation, residuals and the sweeps

**Unicode normalisation is the same shape on a different platform, and it took
two rounds because the first fix argued its way past the probe.** A
case-insensitive APFS volume is also insensitive to normalisation, so `é`
composed and `e` plus a combining accent name one directory there and two
strings in a comparison — a checkout prefix spelled in the other form matched
no anchor and reached the branch that admits. The fix composed to NFC
**unconditionally**, on the reasoning that composing "can never make two paths
look like one" — which is false wherever the mount is normalisation-sensitive:
NTFS and ext4 keep both names, so a link resolving to the same relative path
under the coexisting sibling compared equal to a path inside the checkout, and
the escape was admitted. Measured on NTFS against the commit that shipped it.
So normalisation is probed exactly as case is and the two answers travel
together as the anchor's traits. **Both were raised by Copilot, and the second
is the one worth carrying: an equivalence asserted about "filesystems" rather
than measured on the mount is a bypass in whichever direction the assertion is
wrong.**

**The traits are the root's, and a child directory may disagree — which is true,
and turns out not to be a bypass in the shape it was raised.** Windows sets case
sensitivity **per directory** (`fsutil file setCaseSensitiveInfo`, no privilege
needed, and only on an empty one), so a case-sensitive `docs/` keeps `BETA` and
`beta` apart while the root's traits fold them. For folding to hide anything,
though, a link's resolution would have to differ from its own path only in case
— and a link's resolution *is* its target, so the write lands on exactly the
file the path names. The guard carries an identity check for the shape that
argument does not cover — a sub-mount whose equivalences differ from the root's:
where two paths agree **only** because an equivalence was applied, `samefile` is
asked. That is safe in this position and not in the anchor test, because it
compares two concrete paths rather than deciding what counts as a root. Where
either path does not exist yet — the ordinary `Write` — there is nothing to
compare and the folded verdict stands. Raised by Copilot.

**The final review round argued that this check *admits* an alias, and it has
the direction backwards — recorded rather than acted on.** The block runs only
where `same(...)` is already true, which is the branch that **admits**; the
refusal beneath it is guarded by `not same(...)`. It can therefore only turn an
admission into a refusal, and deleting it would admit strictly more. The
narrower half of the remark is true: the *folded comparison* it sits inside can
equate two spellings a case-sensitive child keeps apart. For a deny to be
evaded that way, `resolved` and `expected` must differ **purely** by case or
normalisation — which puts them at the same position under the same parents —
and a deny pattern must then name one of those spellings and not the other.
That is the residual, stated rather than closed. **Failing closed on the
missing-leaf case was the other suggestion, and it is refused on this guard's
own rule**: `expected` rarely exists when a `Write` creates a file, so refusing
there would fire on the commonest innocent call the hook sees, and a guard that
fires on innocent traffic is one somebody turns off.

**An edit in the session's own project meets no list of this guard's, so what
holds another casing of a denied name there is the harness's own matcher, and
on Windows it folds.** A build tool loads `Nuget.config`,
`directory.build.targets` and `Msbuild.rsp` as it loads the listed spellings on
a filesystem that folds, a config can only enumerate spellings, and
`guard-edit-target.py` asks `denied_path`, which folds, only for a checkout the
session is not standing in (#316). Measured on Claude Code 2.1.319, Windows 11
and NTFS, in 62 nested `claude -p` sessions, each in a scratch project whose
only settings were the denies under test: every other casing was refused, 34
of 34, under `Edit(<name>)`, `Edit(./<name>)`, `Edit(**/<name>)`,
`blueprint-admin`'s own rules and `Edit(.harness/**)`, by `Write` on an absent
file and by `Edit` on one seeded in the listed casing, with the harness's own
*"denied by your permission settings"*. The 18 deny controls were refused and
the 10 allow controls written, and no refused file changed. **The fold is in
the comparison, not the filesystem**: `Nuget.config` is refused with nothing on
disk, by a rule that names one casing. So this guard does not ask `denied_path`
for the session's own project. Raised by the security-guidance plugin, on
`blueprint-admin`'s first sync.

**Its residual is macOS, which is read and not measured, and the next release,
which is neither.** No other platform was to hand to measure on, and a fold
conditioned on the platform would pass on Windows and miss on APFS. The binary
bundles the `ignore` library, whose constructor defaults `ignorecase` to true,
and its strings name that library beside the permission rules; the call site is
bytecode, so neither the options it passes nor a branch on the platform was
seen. That makes macOS likely to fold and does not establish it. If it is ever
measured not to, the answer is this guard asking `denied_path` for the session's
own project too, with a replay of the edits it would newly refuse.

**What a rule anchors to depends on its shape, and `./` does not decide it.**
Measured the same way, one form denied per session. `Edit(NuGet.Config)` and
`Edit(./NuGet.Config)` refused `src/NuGet.Config`, and `Edit(.harness/**)` and
`Edit(./.harness/**)` refused `sub/.harness/config.json`, so a rule of one
component reaches that name at any depth, a nested worktree's included, and
refuses a same-named directory anywhere below the root (#333).
`Edit(src/app.txt)` and a directory rule of two components, each with and
without `./`, admitted the same path under `sub/`, so a rule of more than one
component anchors at the root. `Edit(/.harness/**)` admitted
`sub/.harness/config.json`, so a leading `/` anchors a rule of one component.
`denied_path` matches every
rule from the checkout's root, so a rule's `**/` twin is not redundant: it is
`Edit(**/NuGet.Config)` that makes `denied_path` hold the nested file, in a
worktree the session has not entered.

**A `..` that traverses no link is admitted, and the reason is a measurement
of the harness rather than a judgement about paths.** The case for refusing it
is that `docs/../.claude/hooks/x` carries no `.claude/**` spelling, so a
matcher reading the string would not deny it. **The matcher does not read the
string.** Measured in this checkout with `.claude/sandbox/**` denied: a `Write`
to `docs/../.claude/sandbox/probe-tmp.txt` was refused with the harness's own
*"denied by your permission settings"*, while `docs/../docs/probe-tmp.txt` was
created — so a path is normalised and then matched, and `..` is not what was
rejected. Refusing every `..` in the guard would buy nothing against the deny
list and would refuse the second of those two spellings, which is innocent
traffic. Raised by Copilot, and the premise is the half that failed; a passing
case pins the verdict and names what to invert if the harness ever stops
normalising.

**Its residual is the half the harness itself needs, stated rather than
rounded up.** The subject is a target spelled *inside* a checkout the session
is standing in; a path spelled entirely outside one is judged only where no
rule reaches it, a linked worktree of this repository by this target's denies
and the home directory by its named files (*The edit-target guard*), because
the session's memory and scratch state are written that way by absolute path
and an allow-list would take both with it. The residual is a passing test,
not a paragraph alone.
**The sweeps' item 5 (#75) closed by the same shape** — a second read-only
dispatch returns a verdict, the parent opens nothing in `$work`, and
`gh-issue-create.sh` leaves `gh issue create` with no free parameter — so
the two residuals #149 named as one class went in one change, and the raw
`Bash(gh issue create:*)` is denied by name in both sweeps now that the
fifth entry's measurement exists. `Bash(gh:*)` is denied beside it for the
aliases, `gh issue new` and `gh api` (#1287). The residual: a spelling of the
command word other than the literal `gh`, such as an env-prefixed,
path-qualified or `gh.exe` call, or one wrapped in a shell, matches neither
rule and nothing in the tree refuses it. The default mode prompts for such a
call; in a mode that skips prompts, only the helper being the sweeps' one
granted route stands in the way.

**The two sweeps are one shape asking two questions**, split by what makes a
finding rather than by where they look. `/security-sweep` files what an
attacker can reach; `/bug-sweep` files what is wrong on its own terms. Both
fork a detached worktree, verify every subagent claim before filing,
de-duplicate against the whole issue set, never fail open, and file without
fixing. Three things differ: the threshold, the fan-out cut, and what
confirmation can mean — **`/bug-sweep` executes none of the snapshot it
audits**, because building a tree executes it (build targets, source
generators, analysers, and under a test run the tree's own test code) and
the audited repository is prompt-injection input. So a defect claim there is
confirmed by reading, and the class of bug only execution catches is named as
the residual.

**Both sweeps' worktrees carry the `secsweep-` prefix**, and the second is
borrowing. `git-worktree-detach.sh` and `git-worktree-drop.sh` refuse any path
that is not `secsweep-` plus six characters under the canonical temp root —
the shape check that stops a poisoned finding from naming a PR worktree
and having it deleted. Renaming the prefix would have to move in both helpers
and every caller at once, so it stands; what is lost is attribution.

**A sweep's start also drops what an interrupted sweep left.** Before it
forks, `git-worktree-detach.sh` hands each sweep-shaped worktree this
repository has registered, and that is over a day old, to
`git-worktree-drop.sh`, then runs `git worktree prune`, which forgets every
registration of the repository whose directory has gone, a sweep's or a PR's,
and deletes no file. The candidates come from git's own list, never from the
tree or an argument, so a poisoned finding cannot add one; the drop helper's
shape checks and git's refusal of a tree holding anything modified or
untracked still decide, so a worktree a refused teardown left for inspection
stays. The day stands in for "no sweep still runs there", which no helper can
ask; a sweep running that long would lose its worktree mid-round.
A harness suite that forks a sweep worktree of this checkout to test the
helpers is a sweep start too, and drops and prunes the same way. Those tests
keep the shared temp root on purpose: one a stopped run leaves there is then
a worktree the next sweep's start can drop.

**Both sweeps now write two things besides their issues and their worktree.**
`sweep-slices.sh` writes its slice lists to the worktree's path plus
`.slices`, a name it derives from the same checked shape rather than takes,
and `git-worktree-drop.sh` removes that directory once git has removed the
worktree, under `core.longpaths` as `git-worktree-remove.sh` does, a
half-finished removal included: where git unregistered the worktree
and failed to delete its tree, an empty directory goes and any other is named,
exit 4, for the owner to remove, since no later sweep's start can see it.
`sweep-mark.sh` moves `refs/sweeps/bug` or `refs/sweeps/security`
to a commit, and only to an existing one by its full SHA. The ref is local
and a missing one means a full sweep, so the write can make a later sweep
read less only by pointing at a commit that really was swept clean; a
poisoned tree cannot reach it, because the parent runs it once, on a clean
end, with `$pinned`, and `guard-git-argv.py` refuses the granted fetch's
refspec that would write it without the helper. That is a guard's reach and no
more: a `git update-ref` no grant holds still writes the ref, and *The guards'
threat model* says what bounds it.

## The sed line-ending guard

**Under Git Bash, `sed -i` drops the CR from every line it writes**, so a
file the checkout holds with CRLF endings comes back LF: a C# file that
`.gitattributes` forces to `eol=crlf` then fails a whitespace analyser at
lines nobody edited, and a file whose index holds CRLF changes every line
of its diff; under `core.autocrlf`, whose index holds LF, the diff shows
only the edited lines, and the cost is a working copy left LF for an
analyser or an editorconfig check to find. Measured with GNU sed 4.9
under Git Bash: `one\r\ntwo\r\n` through `sed -i 's/one/uno/'` comes back
`uno\ntwo\n`, and through `sed --binary -i` keeps both CRs. `grep -c` cannot
confirm it, since MSYS grep strips the CR before matching (#37).

`.claude/hooks/guard-sed-crlf.py` is a `PreToolUse` hook on `Bash` that
reads the file a `sed -i` names, because nothing in the command's text says
what line endings that file holds. It reads the command's lines as bash
does, continuations joined and comments and heredoc bodies dropped, splits
them into simple commands with `shlex`, where an operator or a blank in an
unquoted `${…}` ends nothing, judges the command of a `$(…)`,
bare or in double quotes, on its own, from where the command whose word
holds it stands, and leaves that word whole (the paragraph on
substitutions below), follows a plain `cd <dir>` within
its subshell — none at all in a pipeline stage or in a list a lone `&`
ends, which bash runs in a subshell, and one behind `&&` or `||`, or
anywhere in an `if`, a loop, a `case`, a group behind either or a
function's body, to where it
moves and to where it may not have, judging the files in both, up to
`MAX_PLACES` at once; one joined by `&&` to a move already followed runs
only where that move landed and is followed alone, a loop's body is
followed for one pass, and a `popd`
after a `pushd` that may not have run is unplaceable — finds `sed` behind
the prefix words, past the options of
`command`, `exec`, `time`, `builtin` and `nohup`, and behind the `env`,
`nice`, `timeout` and `stdbuf` wrappers, looks for its files where an
`env -C` or `--chdir` moves it, judges what a shell runs — its
`-c` line,
or a heredoc, a here-string, or an `echo` or a `cat` piped into one reading
its input —
as a command of its own, and reads sed's options as `getopt_long` does:
clusters, `-i<suffix>`, `--in-place=`, unique prefixes of long names, and
the first operand as the script when no `-e` or `-f` names one. It refuses
when an operand, its brace lists and sequences expanded and its globs
matched as bash would, is a regular file whose first 4 MiB hold a CRLF and
which `git ls-files --error-unmatch` finds in its checkout's index,
whatever case its name's ASCII letters were typed in, since NTFS opens it
in any (#1471). The
refusal names the forms that keep the endings: the
Edit tool, a Python script that opens the file with `newline=""`, or
`sed --binary -i`, which is admitted. **It judges on Windows alone**: GNU
sed on Linux and macOS keeps the CR as an ordinary character, so a refusal
there would block a harmless edit, the false refusal *The guards' threat
model* files.

**The line reader is one scan that tracks quotes**, because each of its
four jobs turns on whether a character sits inside one: a backslash-newline
inside single quotes is kept, a `#` starts a comment only where it begins a
word, and in a `${…}` only inside a substitution it holds (#1651), a `<<`
opens a heredoc only outside quotes, and a `$(…)` is never lifted out of
its word inside single quotes. `shlex` knows none of this, so an indented
continuation would reach it as a newline token, read as a separator, and an
apostrophe in a comment as an unbalanced quote.

**A `$(…)` in double quotes is a context of its own**, as bash parses it:
a quote in it closes none around it, so in
`git commit -m "$(cat <<'EOF' … )"` the message is data whatever quotes it
holds, and a `sed -i` before or after that commit is still judged (#1470).
Where a `$(…)` ends, a heredoc's body or a `case` pattern's bare `)`
inside it passed over, is asked of `git_argv_guard.py` (*Git argv guard
hook*), which is loaded for a line holding a `$(`, or a `${` beside a `#`,
whose comments it places, and for no other. What is lifted leaves a
placeholder that says whether it was quoted: a bare one may expand to
nothing and leave the next word the command, so `$(true) sed -i …` is
judged as `sed`, while a quoted one is a word even when empty and so is the
command itself, but behind `env`, where it may be an assignment. In a line
handed to a shell the quotes of that line decide. Not lifted are an
unquoted `$((…))` and a `$(…)` inside it, one left unclosed, and one nested
past 16 levels: outside quotes each is read as a subshell that ends its
word, and inside them the last two are quoted text. A quoted `$((…))` is
lifted, so a `$(…)` in it is judged. A backtick substitution is never
lifted, so a `sed` that opens one is not judged.

**What it reads, and what a crafted path makes it run.** Only a regular
file is opened, read-only, and nothing read leaves the hook but a path: the
one the command spelled, or a file its brace expansion names or a glob of
it matched. So a device, a FIFO or a directory is never opened,
and a path outside the checkout costs a read the session could `cat`
anyway; one on another machine is not opened at all (*Paths on another
machine*). The one thing a path can make it run is git in that path's
directory, whose checkout may be foreign: the call switches
`core.fsmonitor` off, since `ls-files` would otherwise run the command a
hostile config names, and sets `GIT_OPTIONAL_LOCKS=0` so the read writes no
index. Each git call is bounded at 5 seconds, and a command at 200 files;
an operand's braces are expanded to 201 words at most, made one at a time,
and its globs share one walk of 201 entries, so a `{1..1000000}` costs
what is read of it.

**Which git it runs.** The first on `PATH` by the hooks' own search,
`git_on_path` in `path_grammar.py`, which the rescue hook shares, the
rule *Index refresh and worktree seeding* gives its console script but for
the main checkout, which it does not fence, and never
`shutil.which`: on Windows that looks in the current directory first, where
a merged change could plant a `git.cmd` to run inside this hook, and only
`NoDefaultCurrentDirectoryInExePath`, which a hook cannot rely on, turns
that off. Only absolute entries count, and nothing at or below the hook's
working directory, the event's `cwd` or `CLAUDE_PROJECT_DIR`. On Windows
only an `.exe` or a `.com` counts, never a `.cmd` or a `.bat`: those run
through `cmd.exe`, which reads an `&` in the file name the command gave as
its own. So a git installed under one of those directories, as under a
session started in the home directory or at a drive root, and a git that is
only a `.cmd`, read as no git on `PATH`.

**Where it fails open, by design rather than by crash.** An operand holding
an expansion (`"$FILE"`, `$(git ls-files)`), a `cd` it cannot follow, a
`cd` or `pushd` to a directory not there when the hook runs, an operand
or a `cd` on another machine, a file in a checkout whose `.git` file points
at one (*Paths on another machine*), a file that does not exist or cannot
be read, a command `shlex` cannot tokenise, as one whose quotes come out
odd after an ANSI-C `$'it\'s'`, or after an odd quote in a heredoc whose
terminator shares its line with the closing parenthesis, `EOF)"`, no
git on `PATH`, or a git that cannot answer: each is admitted, because a
guard that refuses what it cannot resolve blocks ordinary work for want of
a resolution. An event that is UTF-8 but not a JSON object is admitted, as in
the other guards, and one that is not UTF-8 is refused, as they refuse it. A
crash while judging, a `git_argv_guard.py` that will not load included, is
refused too, as the git argv guard refuses one: an exception is empty
stdout, which a `PreToolUse` hook's caller reads as admitted.

**Its residuals, stated rather than left to be found, and pinned in its
suite as what the hook returns.** The launchers and wrappers *The guards'
threat model* names reach this guard only where the command's text holds
the file list: a `sed` behind `xargs` or `find -exec` takes its files from
another program's output, which no hook is given, so neither is judged,
however routine the idiom; nor is a `sed` through the PowerShell tool, or
an untracked CRLF file, whose endings are not yet the checkout's. A
`printf` piped into a shell is read as its words rather than its format's
expansion, so it is refused where the format holds the `sed` and its
arguments carry the file, and admitted where an argument carries the whole
line. A glob or brace list quoted whole is expanded although bash would
pass it literally, and a brace list's own name is read beside the words it
makes, since the hook cannot tell the quoted from the bare: either can only
refuse more. A comma quoted or escaped inside a list is the exception: the
quotes are gone before the list is read, so `{"a,b",c}.txt` is read as
`a.txt`, `b.txt` and `c.txt`, never the `a,b.txt` bash passes. An operand
whose braces make more than 201 words is judged on its first 201, and the
command, as any command, is admitted once it names more than 200 files.
Git folds the case of ASCII letters in the file's own name alone, so a name
typed in another case of any other letter is admitted, and so is a file
under a directory whose case on disk is not the index's.

## Headless dispatched sessions

Up to `--pairs` headless `claude -p` sessions, a number the owner sets at
launch (its ceiling is `docs/superpowers/specs/2026-11-01-dispatch-design.md`
§3), run `/ship --dispatched` at night, each in its own worktree and each to
a merge, with nobody to answer a prompt. `.claude/commands/dispatch.md`
starts them; [`docs/commands/dispatch.md`](commands/dispatch.md) argues it.

**What holds them.** The permission mode is the settings' own: the launcher
passes no skip flag and the command denies `claude` as a shell word, so
`dispatch_board.py run` is the only way in. Every guard hook runs in an
executor as in any session. Beyond the stops `/ship` names, `--dispatched`
hands a change back unmerged in two cases, a resource only the owner has
and a decision the issue leaves to the owner, beside any refusal; an edit
under `.claude/` is no longer one since the Edit-deny lift.
`/dispatch --berserk` lifts the second for one run and releases rows that wait
on the owner; it lifts no deny, guard or stop, and a row that reaches
`.claude/` needs no flag (`docs/commands/dispatch.md`, *Ready and free*).
`agent-merge-ok` on an issue, the owner's or their conductor setting's,
answers both for the one open pull request a run left, and launches that group
once more (`docs/commands/dispatch.md`, *An approved pull request*).
`--dispatched` also changes the executor: it never tears down its workspace,
step 6 runs only lines 1 and 8, step 0's finished teardown is skipped, and it
never writes the task list, not even for an issue it files or closes, which goes
only in its result's `filed`: `dispatch_run.py` sets `HARNESS_DISPATCHED` in
its environment, under which every `tasks` write refuses, `--run` too, and the
filing helper places no row. It sets `HARNESS_DISPATCH_ISSUES` to the
group's issues too, and a description that passes one of them over is refused
before it is published (`.github/closure-gate/README.md`, *A dispatched
executor's group*), and names the result the executor owes to the `Stop` hook
that holds its turn until it is written. The dispatcher grants no agent type and
denies every profile under `.claude/agents/`, because it spawns sessions.

**No grant was added for this.** Both spikes, one on docs and one on code,
ran with `permission_denials` empty
(`docs/superpowers/plans/2026-11-01-dispatch-spike.md`). The
reason is the owner's user settings: `defaultMode` is `auto`, a `claude -p`
session inherits it, and `/ship`'s frontmatter grants auto-approve its
helpers. This repository's settings set no mode, so the executor depends on
a setting outside the repository; on a machine without it the first prompt
hands every executor back.

**The dispatcher writes the task list alone.** It writes only through
`dispatch_board.py tasks`, with no `Edit` grant on the file. Every `tasks`
action given `--run` refuses a run with no `state.json`; a day session's
run-less `start`, `state`, `done`, `back`, `place`, `sync`, `reconcile`,
`rewrite` and `init`, granted in the settings base, write only the list the
config names and write nothing to a row a run moved, `start`, `state`,
`done` and `back` refusing it and `sync` and `reconcile` leaving it, and
`place`, `sync` and
`reconcile` take a row's section from GitHub rather than the caller
(`docs/harness/task-list.md`); the `done`, `back`,
`place` and `rewrite` grants are prefixes, so they reach the `--run` forms
too, which refuse without that run's `state.json` and, in a `/dispatch`
executor, under `HARNESS_DISPATCHED` whatever the run (*An executor writes
none of the dispatcher's state*). `tasks rewrite`, run
or not, refuses any change to the *In progress* section and any issue's row
added, dropped or moved, and `done` and `back` touch only the
rows the run's own move recorded, `done` only once `verify` has passed.
After `verify`, the dispatcher pulls with `--ff-only`, checks
containment with `git merge-base --is-ancestor`, runs `tasks done` and
removes the worktree with `git-worktree-remove.sh`.

**An issue is a work order only from the repository owner, or from one of its
own workflows under an admitted title.** The repositories are public, so anyone
can open an issue, and a row the night launches merges with nobody watching.
`dispatch_board.py` takes `gh-issue-owned.sh`'s numbers in code, never from the
session: `board`, `wake` and `report` hold back a row whose
issue is not among them, `launch` refuses one, `--berserk` lifts neither, and a
failed read refuses rather than reading as empty. The test is authorship, as
`gh-issue-suppresses.sh`'s is, and not a label: a label stays on an issue its
author then rewrites. Work the owner wants from such an issue is filed as their
own, in their words, which the interview offers.

A workflow's issue counts by its author, `app/github-actions` flagged a bot,
which only a workflow run in that repository writes as, and by its title, exact
or under the rule its admission below names, admitted once every workflow
that files it, in the payload and in each target, was read for text an outside
account controls and found to write none. No workflow in any of them runs on
`pull_request_target` or an issue event, so a fork's own run holds a read-only
token. blueprint-admin's `pin-gate.yml`, which
first ran on `pull_request_target` and now runs on `workflow_run`, files no
issue: its judging job holds `contents: read` and `packages: read` alone and
refuses a fork's head before any checkout, and the two jobs holding
`statuses: write` check out and run nothing of the head. The red-main filers
that run on `workflow_run`, which holds a write token whatever run it heard,
and whose `branches: [main]` also matches a fork's pull request from a branch
named `main`, file only for a heard run whose event is `push`, `schedule` or
`workflow_dispatch`, directly or through the rerun job they need. A filer hears
the last two only where its target's CI runs some jobs on a schedule or by hand,
whose red runs it reruns too; neither can come from a fork, and a `pull_request`
run stays out. That condition is what the red-main admission rests on, and a
filer that hears any other event reopens the reading. `main-red-retry.yml`
hears the same event and files nothing: it runs `main`'s own script, reads of
the run it heard only its conclusion, in the job's condition, and writes on the
open issue only the job and step names of the default branch's workflow, a
commit, a run link, an attempt's number and conclusion, the event and id of a
run of another event and fixed text, and puts on or takes off the one label
`agent-skip`, never a line of a log, which can hold
outside text. Started by `workflow_dispatch` it takes no input and does the
same. Admitted on 2026-12-01
(#741), and read again for the two added events on 2026-12-11 (#1151): the
red-main titles by `main-red-open.sh`'s own rule, whose suffix is a workflow
name in the repository's file and whose body holds a commit, a run link, the
job and step names of the default branch's workflow and the run's event and
conclusion; the
failed `Sync` run's, a commit and a run link; and blueprint-admin's drift pin, a
commit, the backend's tip and a fixed verdict. Admitted on 2026-12-11 (#1113):
a recurring red main's title, `A red main's cause recurs: ` and a failed test's
id, which `.github/main-red/record.sh` files with a commit, a
run link, issue numbers and that id, counted from the workflow's own comments on
the *Red main tracker* alone; `gh-issue-owned.sh` admits it by a pattern that
holds the suffix to an id's characters, so a subtest's parameters, which a test
may take from outside, never reach a title it admits; read again on 2026-12-11
(#1161) for a .NET runner's `failed` or `Failed` id, a namespace-qualified
name whose theory arguments are dropped the same way; and the red-main issue's
body on 2026-12-22 (#1259), above which the recorder writes the names of the
jobs no runner took, their time in the queue, the names, conclusions and
attempts of those that failed before, a commit and fixed text, and the same,
with the run's link, in the comment `record.sh --beside` writes on an issue
already open. Admitted on 2026-12-24 (#1354): blueprint-harness's
`Action pins are behind their newest release`, which its `action-pins.yml`
files with the paths, action names and tags its own workflows hold, a commit,
a run link and a release tag of `v` and three numbers, the one text read from
an action's repository. Admitted on 2026-12-25 (#1453): blueprint-harness's
`The harness suite's slices are out of balance`, which its `suite-seconds.yml`
files with a system's name out of three, numbers, a commit of `main` and a run
link. Held:
the NuGet audit, whose body quotes advisory text; the ruleset read-back,
answered by a ruleset; and the deployed object store and realm checks,
answered by a deployment.
Accepted residual: a workflow later changed to write an admitted title, or
outside text under one, is not caught by the helper, so a title's reading is
redone with any change to a workflow that files it.

**Authorship is read at filing, so every repository has one collaborator: its
owner.** An issue is the owner's by who opened it, and nothing reads who
edited it since. A collaborator with triage or write access could rewrite an
owner's title, body or `## Owner decisions` into work the night then merges,
and the helper would admit it. Checking the last editor was rejected: GitHub
lists body edits per issue (`userContentEdits`) and title renames apart, in
the timeline, so the bare listing `gh-issue-owned.sh` makes over every issue
would become two paged reads per issue, for an actor these repositories do not
have. Adding a collaborator to a repository on this harness reopens the
reading: the check is added to `gh-issue-owned.sh` before the access is
granted. `main-red-open.sh` counts a `main is red` issue by the same two
authors, the workflow's bot and the owner, so another account's retitled bug
halts no landing.

**What an executor reports is not trusted.** A prompt-injected body, which is
now text an owner's issue quotes, reaches an executor as it reaches any
`/ship`. Its result file is checked
against `dispatch_run.py`'s schema by `result`, and a claimed merge is read
from GitHub by `verify` before it counts; a missing or mis-shaped file is a
crash, never a success.

**An executor writes none of the dispatcher's state.** Each run's
`state.json` and `handbacks.json`, under the main checkout's
`artifacts/dispatch/`, decide what the dispatcher launches, so a forged pair
could relaunch a group every wake (#604). With `HARNESS_DISPATCHED` set, set
at all being the test, both guards refuse a write under a main checkout's
`artifacts/dispatch/`, one whose `.git` is a directory, as spelled and as
resolved and folded for case: `guard-edit-target.py` an editing tool's, and
`git_argv_guard.py`, which owns the predicate `dispatcher_state`, a
redirection's or a writing verb's, a parent `rm -r` names included. A
checkout under the executor's own temp root that the session does not stand
in or below is exempt, as it is from the denies: a clone the executor made
there holds no dispatcher's state, and it has to be removable (#1184). So is a
clone below the linked worktree the session stands in, as under its ignored
`artifacts/`: no dispatcher runs from there, and one that cannot be removed is
left for teardown. The
executor's result goes under its own worktree's `artifacts/dispatch/`, which
a `.git` file marks, and stays writable. The granted `tasks` prefixes reach
`--run`, whose `--root` could name the main checkout, so `dispatch_board.py`
refuses every `tasks --run` while `HARNESS_DISPATCHED` is set. No settings
deny states it: a rule cannot read the environment, and one anchored at the
worktree would refuse that result.

**Residuals.**

- The dispatcher's and `issue_decisions.py`'s `path_which` take a `.bat` or
  `.cmd` that `PATHEXT` names, where `refresh-index.py`'s `on_path` takes only
  `.exe` and `.com`. The decision (issue #130) is to keep it: `claude`
  installed by npm is a `.cmd`, so refusing one would stop `/dispatch` on such
  a machine. The other two rules bound it: only an absolute `PATH` entry is
  searched and never the working directory, and `dispatch_run.py` passes
  `claude` fixed arguments with its prompt on stdin, so no issue or executor
  text reaches the command interpreter. A planted batch file needs write
  access to a `PATH` directory, which already runs code.
- A refusal at night is a hand-back. `result` classifies it, the morning
  report shows it, and the grant is never widened to get past it (the
  spec's §2, its last anti-goal). The index hint, once the one exception,
  refuses nothing since 2026-12-06 (*Index hint hooks and hook wiring*).
- No script reads the weekly figure. Token Weather's pause notice in the
  dispatcher's own session ends the night (spec §8). Whether that pause
  reaches a headless executor is untested
  (`docs/superpowers/plans/2026-11-01-dispatch-spike.md`), so an executor
  may run on past the limit.
- The `Edit(artifacts/dispatch/**)` grant also reaches the helper-owned
  `state.json` in the dispatcher's own session, which `HARNESS_DISPATCHED`
  does not mark. No step edits it, so an honest mistake does not reach it,
  and a session setting out to defeat the helper's checks is what *The
  guards' threat model* puts outside what the guards defend. An executor's
  write there by a path no guard reads, an interpreter's own file call or a
  computed word, is the same residual.
- A stranger's issue still reaches the dispatcher as data: its row is added
  and held, and the rebuild and the interview read its text. A collaborator's
  is held like a stranger's, and under a repository an organisation owns every
  row is, since no author is the organisation's login: the cautious side.

## The suite's shard runner

**`py -3.14 .claude/scripts/shard-harness-suite.py` is the `.claude/scripts`
suite, run in parallel.** It takes no arguments but `--selective` and
`--slice`, below, and exits 0 only when every
discovered test ran and passed or skipped itself, as a case does on a host
without what it needs. `.claude/scripts` is its one root, the tree
every target holds; a gate's suite or a stack's root is the target's to run
beside it. `python` will do where `py` is not installed.

**It deals classes from a queue to parallel workers.** The unit is the class,
since a class is what shares a fixture, and the count is the host's cores
capped at the measured knee, and in a dispatched executor at its share of them
(`docs/commands/dispatch.md`, *A share of the processors*). A worker takes the
next unit when it finishes the last, longest first, so a wrong guess at a
class's cost costs that class rather than a whole worker.

**What a splitter may never do is stop placing a class.** Every worker green
and one class never run is the most-repeated failure of
`.harness/agent-rules.md` in its cheapest form. So placement comes from
discovery, with no list written by hand, and `test_harness_shards.py` compares
the units back against discovery. Every unit has to come back finished, a
worker refuses an id discovery does not hold rather than reporting a pass, and
a root that discovers nothing refuses the run. A unit is claimed by creating
its claim file exclusively, and a rename is not exclusive on Windows.

**Each class runs as its own suite.** Its time is measured whole, and module
cleanups run between two classes of one worker, so a fixture a module caches
has to be built again after one. `review_helpers.fixture_template` is that
cache: a class's repositories are built once and `copy_template` copies them
for each test, re-pointing the remotes their configs name, which on Windows
costs about a tenth of building them again. Class sharding cannot split a
class, so the run never takes less than its slowest one, which is why the
worker count is capped rather than tuned.

**The run names each unit as it finishes, and the units claimed and not
finished when none has.** The workers' logs print only once the run ends, so
a worker that stalls would otherwise leave nothing but the plan line until a
watchdog ended the run. The parent prints each unit as it reaches `done/`,
with its classes' seconds, and after `QUIET` seconds with none finished
names every claimed unit not yet finished, with its classes, whether it is
still running or its worker died or refused it. It names a unit so once: on a
loaded machine one that takes long is no news the second time. A worker reads
no input, so a child that asks its stdin for an answer reads end of file;
`git`'s own prompt opens the terminal or console instead, and is not covered.

**A class that outlives a bound ends its worker, and the run fails naming it.**
A CI job that runs to its own limit can lose its log, and with it the only word
on which class hung (blueprint-harness#1560). So each worker arms a timer before
its discovery and before each class: `CLASS_BOUND`, 10 minutes on GitHub Actions
and an hour elsewhere, since a healthy class has taken 32 minutes on a loaded
laptop. When it fires the worker prints the line every thread stood on and
exits; the other workers finish the queue, and the run is red over the unit that
never finished. The timer is `faulthandler`'s, which needs no Python to run and
so ends a C call that never returns, and a thread a second behind it covers a
suite that cancels that timer. A worker that cannot end itself, as one a signal
stopped, is ended by the parent once no unit has finished for `STALL`, twice the
bound; the serial tail is then left out, and a tail that itself runs that long
is ended too. One look at the queue counts for at most a minute of the parent's
wait there, so a laptop's sleep ends no worker. What a hung class had started is
not ended with it, and on a developer's machine stays. The parent's own
discovery, which imports every suite before a worker starts, has no bound, and
what a worker printed reaches the job's log only once the run ends. So a CI job
whose limit ends it in this runner's step points at that discovery, or at what
ended the hosted runner itself. A class can do that: the macOS runner shares its
process group with the suite, and where a process stands stopped in a group, an
orphan's exit there can bring the whole group SIGHUP. So a case that stops
processes starts them in a session of their own.

**Two of its three tables are not about speed.** `SERIAL` holds the classes
whose subject is elapsed time, `TOGETHER` the ones sharing the `secsweep-*`
namespace in the temp root and this checkout's own `.git`, and `WEIGHT`, each
class's recorded seconds, only orders the queue and balances the slices. A name
in the first two that no longer resolves fails a test, so a renamed class loses
its pinning loudly. A stale name in the third is ignored, and a class it does
not name costs a second a test and still runs. A target's `local` test module is
placed on its test count and needs no entry, and a class only it has is pinned
from its `local_commands.py`, whose `PROGRAMS` *The suites in a WSL
distribution* describes and whose `SERIAL_CLASSES` and `TOGETHER_CLASSES`
the runner adds to these tables: a managed table cannot name it, since a name
that does not resolve fails in every other target.

**What the suites leave goes with the run.** A class that is killed never
reaches its cleanup, so the workers' `TMP`, `TEMP` and `TMPDIR` name a
directory inside the run's own, which is removed once the run ends. What was
left in it is named first, since a suite run by hand still leaves it. A runner
that is itself killed leaves its one `harness-shards-` folder, which
`dispatch_board.py left-temp` tells (`docs/commands/dispatch.md`).

**One run at a time, per user.** A run takes a lock in a directory named for
the user in their temp directory before it discovers anything, and a second
run, from another session, worktree or target, waits and says so. Two at once
ran twice the workers the host holds and each took about three times as long.
The lock spans what one user runs, which on a developer's machine is every
session that could collide; another user's runs, or one under a different
`TMPDIR`, are not held by it. The operating system drops the lock with the
process that held it, so there is nothing stale to clear. A run that waited
says how long once the lock comes free, since no time it prints after that
includes the wait.

**The lock is the user's own, and the wait is bounded.** In a shared `/tmp`
another user could take a fixed name first, stalling every run, or put a link
there for the open to create a file where they choose. So the directory is
made 0700 and refused when it is a link, another user's or open to others; the
file is opened without following a link and refused unless it is a regular file
of the user's; and a run that has waited an hour refuses with exit 2 rather
than waiting on. Windows keeps a temp directory per user, so there the
directory is only made.

**A run on eight workers holds the machine's heavy-work lock**, the one a
whole stack takes (`docs/commands/ship.md`, *Step 2: a whole stack*), so the
pool of executors and a night's own pairs count it as two seats and `status`
names it. On 2026-12-26 one such run kept over a hundred threads waiting for
the processor, and nothing knew whose they were (blueprint-harness#1543). The
holder is the runner's process and not its session, so the lock ends with the
run however it ended, and it is recorded as a load run, a kind every
repository's copy of the reader knows, one a sync behind included. The run
never waits for it: where another holds it, the machine is overloaded, or the
lock cannot be read, the run says so and takes four workers. A stack its own
session holds already counts, so the run neither takes nor releases that. A run
on fewer than eight workers, as on a hosted runner of four cores, asks nothing.
What is accepted: the four workers of a run without the lock are counted by
nobody.

**`--selective` runs what the change reaches, and CI, where it runs the whole
suite, runs the rest.** The
change is what the checkout holds that `origin/main` does not: its commits, its
edits and its untracked files. `suite_select.py` places each changed path: a
suite that names its file, or names a code file that does, one step out; a
suite `TREE_READERS` lists for a tree the path is in, since a suite that lists a
directory names nothing in it; and the suite itself when the path is a suite.
A suite only a target has is listed in `TREE_READERS` in that target's
`local_commands.py`, which the selector reads after its own rows, for the
reason the runner reads its pins there: a managed row naming it would not
resolve in any other target. A path outside what `harness-legs.py`'s reach
names is read by no suite for what
it says, so it is placed as any path is, the suites listing every tracked path
among what it selects, and is never unplaced. Everything else falls back to the
whole suite: a
path in the reach that nothing places, a config key nothing names, a change to
`review_helpers.py`, `local_commands.py`, the runner or the selector, a change
that cannot be read, and no change at all. The fallback is the
never-stop-placing rule again, and `test_suite_select.py` holds the table to
the suites by reading them: each suite that lists a tree, in a spelling its
pattern knows, must be named in `TREE_READERS`, and every selector must name a
class that exists. The check is per class: a listing in a test class the table
does not name fails it, unless the table names its module whole. Module-level
code, and a class holding no test, is placed by the module or by any class of
it that is a reader. The pattern reads a glob or directory listing off any
ALL-CAPS module constant, off `root`, off `__file__` and a few attribute names,
and `git ls-files`; a listing in a spelling it does not know, a lowercase or
attribute name, passes it, and a script a suite runs over the checkout is named
in the check's own table; any change to a suite selects the check. What one
step misses, a caller's caller, a red that only the whole suite shows, is the
price of the local run, and CI, where it runs the whole suite
(`blueprint-harness`'s runs every class on three hosts), is what pays it; a
target whose CI runs less pays less. A selection still goes through the plan's
check against what it kept, and a module that fails to import runs in every
selection.

**A run rests on this change's last green one.** A green run's line in the
timings, below, names the tree it ran over: the tree git makes of the
checkout's files, edits and untracked ones included, written through a copy of
the index, so a commit of what was there already is the same tree. The next run
looks for the newest such line of the same repository, branch, fork off `main`,
host and Python:

- **The same tree** is not run again. The run says so, with when and how much
  was run and what that run left to CI, exits 0 without waiting for the lock,
  and records itself as `unchanged`. The whole suite is skipped only for a whole
  run; a selection, for either.
- **Another tree** makes the change, for `--selective`, what differs from the
  green one. What the branch changed before is not selected again, since the
  suites it reaches passed over it and nothing they are known to read has
  changed. A suite that run left to CI did not pass, so each run after it names
  it again until one has run it whole. After a red selection the change is still counted from the last green,
  so what failed is selected until it passes. A whole run may fail on a suite no
  selection reaches, so after its red a selection's green is no base, and skips
  nothing, until a whole run has passed.

A tree that a later run failed on is green no more, so a test that fails and
then passes is not skipped over. A tree edited while its run went on is not
recorded. A rebase moves the fork, and the whole branch is the change again, as
it is where git has cleaned the older tree away, which it may after two weeks.
CI runs always, a `--slice` too: theirs is the proof the local runs rest on.
What is accepted: a suite that reads something outside the checkout's files, as
a program of the machine, an ignored file or a commit's message, may answer
otherwise over the same tree. One suite by itself, with `-m unittest`, always
runs.

**A change of `.harness/config.json` is placed by its keys.** Most suites name
the file or something that reads it, so one line of `runner_steps` once
selected 3651 of 3844 tests. The top-level keys whose value differs from what
the change is counted from, the last green run's tree or else the fork, are read
instead, and each selects the suites that name it, quoted or
after a dot as `jq` spells it, and those that name a code file that does. A
config that is no JSON object on either side is placed by its name.

**A path whose suites stand outside `.claude/scripts` is placed by them.** Such
a suite is the target's own: a `test_*.py` its `local` globs match, under the
same top directory as the path, that names it or names a code file there that
does. Those suites run after the queue, by file, as `sync_pr.py` runs a
target's own (`docs/commands/ship.md`, *A sync pull request is reviewed once,
for this target*), and the run is red where one is. The payload's own suites
under `payload/` need a rendered root, so they are never among them.

**Past `BOUND` recorded seconds a selection is cut, and what is cut is named.**
The bound is 900 of the seconds `suite-seconds.json` holds for this system, a
small part of the whole suite on Windows; an unmeasured class, and a suite outside,
costs a second a test. Past it the run keeps what is nearest the change: the
suites that are a changed file or are named for one, whatever they cost, then,
the shortest first while they fit, those that name a changed file or key or list
its tree, and every suite outside that the change reached. The rest is printed
as left to CI. The whole-suite fallback is cut the same way, but for a change
that cannot be read and for no change at all, which name nothing to be near. So
a green `--selective` run past the bound says less than one under it, and its
own lines say which it was; the ruleset's required checks are what a pull
request waits for, and `shard-harness-suite.py` with no argument runs
everything here.

**The seconds are measured, in `suite-seconds.json` beside the runner**: what
each class took on Windows, macOS and Linux, the median of the last five green
push runs to `blueprint-harness`'s `main` that timed the whole suite there,
since one hosted machine is slower than another. It is committed
rather than fetched when a run starts, since every slice cuts the suite on its
own and all must read the same numbers, and since a leg's proof, below, has to
move with them. `py -3.14 -m harness_sync suite-seconds --write` there renews
it whole. Its `suite-seconds.yml` looks each week whether a system's longest
slice costs at least 1.3 times an even cut's, in medians that one slow hosted
machine does not move, or an even cut would still leave a slice over
four minutes, and then files one issue, which
`/dispatch` lands: a pull request the workflow opened with its own token would
start no required check. A file that cannot be read orders nothing, and says
so; every class is then dealt by its count of tests.

**`--slice i/N` runs one of N parts of the whole suite, for a CI leg split
across N hosts.** Process spawn, not any algorithm, is what makes a Windows
leg slow, and one host's cores cap what its workers can share, so the split is
across machines. The parts are cut from whole units, a `TOGETHER` group
included, longest first by `WEIGHT`, each to the part holding the fewest
seconds so far; the cut reads only the set of discovered ids and its system's
column of the recorded seconds, so every host of one system handed one commit
cuts it alike, whatever order its file system lists the suites in. A `SERIAL`
class still runs alone, after its part's queue, and its seconds count four times
in the cut, since the other workers idle through them. A slice
sees only its own part run, so the claim that the parts are the suite is
checked on every host before anything runs: each test in exactly one part,
or the run refuses. A part left empty, with N above the suite's unit count,
refuses too, rather than reporting a pass over nothing, and `--slice` takes
no `--selective` beside it. `--slice i-j/N` runs slices i to j as one part, for
legs of unlike length, as where a system's job limit leaves one of two runs'
legs waiting: it waits less behind a short one. `test_harness_shards.py` holds the union of what
the N parts hand their workers to discovery, and a workflow that splits a leg
names each of the slices 1 to N of one N once, which `blueprint-harness` holds its own CI
to by a test of the workflow. A part's line in the timings
records its mode as `slice i/N`, or `slice i-j/N`, apart from a whole run's.

**Each run leaves one line of how long it took.** `harness_timings.py` appends
it to `%LOCALAPPDATA%/blueprint-harness/timings.jsonl`, or
`~/.cache/blueprint-harness/` elsewhere, outside every checkout so that no
clean, sync or teardown loses it, and `HARNESS_TIMINGS` points it elsewhere,
as `blueprint-harness`'s CI does to upload it, a target's setting it or not:
the script and mode, the repository, branch and commit, the host, the workers,
the lock wait, the wall time, the exit, the tree, its fork off `main` and the
Python where nothing changed meanwhile, and each class's seconds. A line that
cannot be written is said and swallowed,
since a run's exit is its tests', never its record's. `harness_timings.py
report` prints p50, p90 and the maximum per script and mode and the slowest
classes; a check script records itself with `harness_timings.py record
--script <name> --wall <seconds> --exit <code>`.

## The suites in a WSL distribution

The suites start thousands of short processes, and a process start is what
Windows is slow at: on 2026-12-28, 39 of them took 824 s on Windows and 170 s
in Ubuntu under WSL 2 on the same machine (blueprint-harness#1047). So on a
Windows machine that names a distribution, `shard-harness-suite.py` runs them
there, through `suite_side.py`.

**The setting is the machine's.** It is
`%LOCALAPPDATA%\blueprint-harness\suite-side.json`, a distribution and its
user, which the setup writes. No command, permission rule or argument names a
side, so there is one way to run a suite. With no setting, or a distribution
that does not start, the run is on Windows as before and says why once, with
the setup's command. A distribution stops by itself when idle, and its start,
6 to 13 seconds when measured, is waited for up to `START_TIMEOUT`.

**The copy is git's.** Read through `/mnt/c` the tree would give the gain away,
so it stands on the distribution's own disk, one copy a worktree. The
worktree's commit, index and files, edits and new files included, are written
as trees into a temporary object directory, so the repository gains nothing,
and only the objects the distribution's store lacks are sent. What git ignores
is not sent. The copy has the worktree's branch, its `origin/main` and its
staged state, since suites read them, and what an earlier run left is removed.

**A copy that is not the worktree runs nothing.** Every file there is hashed
again and the tree compared, and the worktree is read a second time, so an edit
made while it was copied is caught too. A difference exits 2. So does a copy
the distribution failed to make, a worktree that cannot be read the second
time, and a run that left no record or one that does not bear out its exit and
its count of tests: none may read as a pass, and none falls back in silence. A
worktree git cannot read before anything is sent, as one with an unmerged
index, runs on Windows, and the run says why.

**What tests Windows is found by reading the tests.** A test stays on Windows
when it, its class's or module's fixtures or anything of its module they reach
names a mark of Windows: `os.name`, `sys.platform`, `msvcrt`, `ctypes`,
PowerShell, a path conversion. Whatever then skips itself in Linux is run on
Windows as well, so for a test that skips itself, a mark the reading does not
know costs time and not a test; one that quietly does less in Linux is kept
only by its mark. A module that cannot be read stays whole.
`test_suite_side.py` holds the reading to every test the suites themselves mark
as Windows', found by another pattern, and holds it to leave most tests free.
`blueprint-harness`'s CI runs every suite on Windows slices as before; a
target's own may run them on Linux alone.

**A target names the programs its own suites need**, in the `PROGRAMS` of its
`local_commands.py`, a suite's module to their names, since the setup installs
only what every target's suites need and `PATH` there holds no program a person
installed for themselves. A module that needs one the distribution lacks stays
on Windows, with every test it has.

**One bound holds over both sides.** The sides run one after the other under
the lock and the share the run already has, so a run never has more workers
than it would on Windows alone. `wsl.exe` outlives a runner that is ended, so
the run in the distribution ends itself and its workers once the pipe its order
came by closes: none goes on after the lock is let go.

**The record is one run's.** Its mode names the side, as `whole in
Ubuntu-26.04`, so the report keeps the two sides' wall times apart; its table
of the slowest classes is over both. Its green is one a later run rests on
wherever that one runs, since each test passed on one of the sides.

**No secret crosses.** A suite there starts with an empty environment but for
`HOME`, `TMPDIR`, `PATH` and `LANG`. The home is an empty directory of the
copy, so the distribution's own login is not found, and `PATH` holds the
system's programs and the pinned Python alone. A login in the address of
`origin` is left out.

**A copy goes with its worktree.** `git-worktree-remove.sh` sweeps the copies
whose worktree is gone, and so does each run, for one removed another way. A
distribution that does not answer keeps its copy on the record, for the next.

**The setup is a person's to start.** `suite_side.py setup` installs the release
`RELEASE` names under WSL 2, or takes one that is there as it is, and completes
it with git, jq, the pinned Python and a user where it has none but root: no
token, no Claude Code and no Docker integration. Each step looks first, so a
second run changes nothing and one that was cut short is finished. Without WSL
it names the administrator's command and stops, and off Windows it does nothing.

**What is left open.** A test that reaches a Windows branch only inside the
code it runs says nothing of Windows itself, so it runs in Linux, and that
branch is left to CI's Windows slices, `blueprint-harness`'s where the target
has none. Suites outside `.claude/scripts` stay on
Windows. A distribution that hangs in the middle of a run is ended by whoever
bounds the run, not by the runner.

## The harness legs decision

**`python .claude/scripts/harness-legs.py` prints `test=true` or
`test=false`**, for a target's workflow to append to `$GITHUB_OUTPUT` and gate
the test steps of its Windows and macOS legs on. With no arguments it
reads `GITHUB_EVENT_NAME` from the run, and the merge commit's two parents
from the checkout, so the checkout takes `fetch-depth: 2`.
By default the Linux leg runs every pull request whatever it prints. A product
pull request still reaches the cases that read the whole tracked tree (the
tracked-link and root-name cases, and the sweep slices' run over every tracked
path), and a skip loses their Git Bash and bash 3.2 runs: that is the cost the
decision accepts, and by default Linux still judges them on every pull request.
A target whose Actions minutes are billed may instead gate its Linux leg on the
same output, both steps below losing their `runner.os` condition, provided an
event the script never skips, a push to `main` or a schedule, still runs the
whole suite on Linux: such a leg takes no key, so no proof skips that run. The
whole-tree cases are then judged by that run, after
the merge rather than on the pull request: a product change that fails one is
seen by the next push to `main` or the next scheduled run.

```yaml
- name: Decide whether this leg tests
  id: reach
  if: runner.os != 'Linux'
  shell: bash
  run: python .claude/scripts/harness-legs.py >> "$GITHUB_OUTPUT"
- name: Test the harness
  if: runner.os == 'Linux' || steps.reach.outputs.test != 'false'
  run: python -m unittest discover -s .claude/scripts
```

**Without a proof, only a pull request whose merge commit reads cleanly and
reaches nothing the reach names may skip**; a leg already proved, below, is the
one exception. A push, any other event, a `HEAD` that is not a merge,
an empty diff, a git read that fails, and a manifest or config that does not
read as its shape all print `test=true`: a wrong skip loses a run, and a
wrong test costs minutes. Moves are read as both sides, so a file moved out of
a reached tree still reaches.

**A leg already proved** is not run again by a push or by the merge-time
guard. `harness-legs.py <leg>` prints `key=` beside `test=`, a hash of what the
leg reads: the mode and content of every path in `HEAD` the reach names, the
leg's name with its slice, the runner's image and the Python version. A push to
`main` whose leg passed keeps its run's address under that key in the Actions
cache, and a leg whose key is there skips, the job's summary naming that run. A
path nobody could read and a runner that names no image give an empty key; that,
a record that is missing or holds no run, and a step of the proof that failed
all leave the leg to test.

```yaml
- name: Decide whether this leg tests
  id: reach
  if: runner.os != 'Linux'
  shell: bash
  env:
    LEG: ${{ matrix.os }}${{ matrix.slice && format('-slice-{0}-of-{1}', matrix.slice, matrix.slices) || '' }}
  run: python .claude/scripts/harness-legs.py "$LEG" >> "$GITHUB_OUTPUT"
- name: Look for main's proof of this leg
  if: steps.reach.outputs.key != ''
  continue-on-error: true
  uses: actions/cache/restore@<pin>
  with:
    path: ${{ runner.temp }}/harness-proof
    key: ${{ steps.reach.outputs.key }}
- name: Skip a leg main has proved
  id: leg
  if: runner.os != 'Linux'
  continue-on-error: true
  shell: bash
  env:
    KEY: ${{ steps.reach.outputs.key }}
    REACHED: ${{ steps.reach.outputs.test }}
  run: |
    if [ -n "$KEY" ] && run=$(cat "$RUNNER_TEMP/harness-proof/$KEY") &&
      [[ "$run" =~ ^https://[^[:space:]]+/actions/runs/[0-9]+$ ]]; then
      echo "Not run on this leg: $run passed it on main over the same files, runner image and Python." \
        >> "$GITHUB_STEP_SUMMARY"
      REACHED=false
    fi
    echo "test=$REACHED" >> "$GITHUB_OUTPUT"
# The leg's own steps, each gated on `steps.leg.outputs.test != 'false'`, and then, last:
- name: Record that main passed this leg
  id: record
  if: >-
    github.event_name == 'push' && github.ref == 'refs/heads/main' &&
    steps.reach.outputs.key != '' && steps.leg.outputs.test != 'false'
  continue-on-error: true
  shell: bash
  env:
    KEY: ${{ steps.reach.outputs.key }}
  run: |
    mkdir -p "$RUNNER_TEMP/harness-proof"
    echo "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID" > "$RUNNER_TEMP/harness-proof/$KEY"
- name: Keep the record
  if: steps.record.outcome == 'success'
  continue-on-error: true
  uses: actions/cache/save@<pin>
  with:
    path: ${{ runner.temp }}/harness-proof
    key: ${{ steps.reach.outputs.key }}
```

- **A pull request's own run never records.** It is given no key, only a push
  to `main` keeps a record, and GitHub keeps a cache a pull request saves out
  of `main`'s scope. A guard dispatched on `main` runs a pull request's code in
  that scope, so its workflow sets `cache-mode: read`.
- **The proof's steps run nothing from the checkout**, only the shell written
  in the workflow: CodeQL's `actions/cache-poisoning/poisonable-step` names
  each step running a pull request's code on `main`, and these add none.
- **The guard runs `main`'s workflow on the merge**, so a merge built before
  the target held this script refuses the leg's name and fails the leg until
  the branch is rebased.
- **The cost is the one a pull request's skip has.** The cases that read
  every tracked path run off Linux on a product change only when the key next
  moves, which a new runner image does within weeks; Linux judges them on
  every push.
- **A record lives as the cache does.** One evicted is a leg run once more,
  which records it again, and `cache-cleanup.yml` deletes one a later key
  replaced.

**The reach is read from the target, never listed for it.** It is `.claude/`
and `.harness/` whole, `docs/harness-local.md`, a `.gitignore` or
`.gitattributes` at any depth, every path `.harness/manifest.json` lists, every
`local` glob in `.harness/config.json`, and every workflow. Every workflow, not
the caller alone: the legs' steps may sit in a reusable workflow, and the run's
own `GITHUB_WORKFLOW_REF` names only the workflow GitHub started. A target that
moves them into a local action lists its file under `local`. Paths compare
case folded, as `apply` folds a `local` path. A sync that adds a managed file
adds it to the reach in the same commit, and a local suite reading a file
outside these trees is reached once the config lists that file under `local`.

**`test_harness_legs.py` holds the reach to what the suites spell**, not to a
list written beside it: every `test_*.py` beside it, and every file the suites
and `review_helpers.py` spell off the root or `.claude/`, through a name or
their own `__file__`, must be reached in the checkout the suite runs in, and a
product path must not be. A suite that starts reading a
file the reach misses, in a spelling the scanner knows, fails there, rather
than passing on a pull request whose legs skipped. It reads fixed base names
joined by `/ "part"` and no more: a file reached through a `parents` walk
from another path, a name held in a variable and joined to the root, or a
path handed to a subprocess as a string is not seen, and a target lists each
such file outside the trees above under `local` by hand
(blueprint-harness#418).
`blueprint-harness` decides its own legs with
`harness_sync/legs.py`, whose reach is the payload rather than a rendered tree,
and which takes the proof from this script.

## Managed files

This section holds from a repository's first sync, which writes the
manifest, the base settings and the renderer; before it,
`.claude/settings.json` is the repository's own and `.harness/config.json`
renders nothing.

**A path `.harness/manifest.json` lists is owned by `blueprint-harness`, and
is changed there.** A sync from that
repository wrote the file, and the manifest records the harness commit and
the file's hash. A change is made in that repository's `payload/` and reaches
each target as the sync pull request its next sync run opens, every four hours
or on dispatch; an edit to a target's copy is red until the next sync reverts
it.
`.claude/settings.json` is among them: it is rendered from
`.harness/settings.base.json` plus the `settings` in `.harness/config.json`,
so a rule only one repository needs goes in that config, which is the
repository's own file and never in the manifest. That is the one change a
target makes to a managed path itself: a pull request that changes the
config carries the re-rendered `.claude/settings.json` and
`.harness/manifest.json`, rendered at the commit the manifest already names
(the drift gate's README, *Changing this repository's config*). The config
was Edit-denied with the rest of `.harness/` until 2026-12-06 (*Edit denies
and agent self-protection*); a session changes it now, in a pull request that
carries the re-render.

**A target's stack grant goes in the config's `allow` too**, such as the
check runner its *Ship checks* names. It is granted to every turn of every
session there, not only to the commands that run it, and that is accepted:
the runner is a script under `.claude/scripts/`, which a session can
rewrite and run under that grant, the residual *Edit denies and agent
self-protection* accepts and *What bounds a session now* bounds. A
per-command route was
rejected: it would make every managed command a rendered file, differing
from the payload by each target's lines, and the drift gate and `sync_pr.py
verify`, which hold a managed file to the payload's content, would each need
a second renderer to judge it.

**A path the config lists under `local` is the repository's own**, even
inside a managed directory: a sync neither writes nor deletes it.

**The drift gate holds it**, delivered by the first sync with the manifest:
`.github/harness-drift/`, run on every pull request into `main` by
`.github/workflows/gates.yml`. Its README owns what the
gate refuses, how a config change re-renders the settings, and what to do
when it is red.

**The gate checks hold against accident, not against a same-repository
pull request that edits `gates.yml`.** `pull_request` runs the head's copy
of the workflow, and every protection in it is in that copy: the steps that
take each judge from the base commit, the publish step's refusal of a fork,
and the status names a ruleset requires. A branch that edits it can run its
own judge, drop a gate's steps, or post a passing `closure-gate`,
`commit-gate` or `harness-drift` of its own: a status, with the
`statuses: write` grant the job holds, or a job of that name, in it or in a
workflow it adds, since a job's check run needs no token. The only mark
such an edit leaves is a `::notice::` from the closure gate's take step,
and the locality gate's where a target has one, and only while the edited
copy keeps those steps; a workflow the branch adds leaves none. It held
under each way the verdicts have been posted, legs of a `report` job
included. It is accepted, and the fix is not filed again. The three ways to
close it each fail here: a required workflow taken from `main`, a ruleset
`workflows` rule, is offered to organisation repositories only; a CODEOWNERS
review required on `.github/workflows/**` and the gate trees asks the owner, who
opens every pull request that edits them but Dependabot's action-pin bumps,
for a review GitHub never lets an author give; and verdicts posted from a
`pull_request_target` or `workflow_run` workflow are a redesign that runs
judges beside a token and a pull request's refs. What
bounds a branch that sets out to rewrite a gate is the owner's review of
every merged pull request, which sees the edit to `gates.yml`, as *The
guards' threat model* bounds the guards. A branch that leaves `gates.yml`
alone has no such route: the head's gate suites run in the `gate-suites`
job, which holds `contents: read` alone, and the commit gate's suite pins
that no step of the job holding `statuses: write` runs head code but a
bootstrap judge, which it admits without proving it runs only for a base
carrying no copy of its gate; so editing only a gate's test file posts no
status. Nor does one into another branch: the workflow runs for pull requests
into `main` alone, since the judges are the base's and a status is the head's,
so a branch nobody reviewed would otherwise judge a head that a pull request
into `main` shares. A target's own workflow
that takes a check from the head, as blueprint-frontend's `ci.yml` did with
its lockfile check, is that target's to move to a base-commit copy.

**`docs/harness-local.md` is the one document every target writes for the
payload**, and the payload cites it rather than any target document by path:
the commands run in repositories with different products, so where one
names a target's document or check it names the row of this file that does.
It is the repository's own file, never in the manifest, and holds four
headings, fixed so a citation of one lands in every target:

- *Documents*: one row per role, each a path in the repository or `none` —
  the change contract (the classes, the touch set and their class map), the
  style guide, the testing document, the product specification, the
  roadmap, the closed records a reviewer greps rather than reads, and the
  measurements `docs/harness/token-rules.md`'s reasons rest on.
- *Ship checks*: the checks `/ship` step 2 runs here, each with the change
  that selects it and the passes it dispatches, each pass's scope and
  method as its brief, or `none`; and the required checks, the CI check
  names `/ship` step 6's wait requires on the pushed head, never `none`.
- *Residuals*: what this file's arguments leave open only in this
  repository, beside the residuals stated above.
- *Review examples*: the kinds of finding this repository's surface
  produces, read beside `docs/harness/working-rules.md`'s *What counts as a
  finding*.
