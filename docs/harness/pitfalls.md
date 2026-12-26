# Pitfalls

Traps a guard cannot see from the command: they depend on the network, a
process tree or an interpreter's own decoding, or their shape is mostly
intended, so a refusal would stop right work too. A trap a guard can see
is that guard's refusal instead, which names the form that works. Each
entry is the trap, what it looks like, and the safe form. Read the section
when a step behaves unexpectedly.

## Shell and encoding

- **A backslash in an inline heredoc script.** `py -3.12 - <<'EOF'` in the
  Bash tool does not receive `\\` intact: `'\\n'` reached Python as `'\n'`
  and wrote a real newline into a string literal. Symptom: generated code
  split across lines. Safe: build the character from `chr(92)`, or write
  the script with `Write` and run it by path.
- **Python output read by Git Bash carries `\r`.** A `print` piped into
  Bash on Windows writes `\r\n`, so `read -r a b oid` leaves `\r` on the
  last field. Symptom: a helper refuses a 40-character sha, or
  `git log "$oid..HEAD"` reports an unknown revision. Safe: `| tr -d '\r'`
  after any Python step feeding Bash, and shape-check the value.
- **An emptiness test fails open on an error.** `test -z "$(git log …)"`
  passes when `git log` fails, since the error goes to stderr. Safe:
  capture into a variable under `set -e`, so a failing command stops the
  script before the test.
- **A pipe reports its last command's exit.** `<gate> | tail -1; git push`
  pushed past a gate that had printed a finding, since `tail` exited 0,
  and `git push … | tail -1 && …` went on after a failed push to mark
  review threads done. No guard refuses either since 2026-12-06. Safe:
  run a gate unpiped, as its own command, and read its exit before the
  push; open a chain with `set -o pipefail`; and compare
  `git ls-remote origin refs/heads/<branch>` with `git rev-parse HEAD`
  before acting on a push.
- **A quoted heredoc body is read as a command, unless an issue helper
  takes it.** `guard-git-argv.py` reads what a shell running a script gets
  on stdin as that script, and a body fails for a backtick, a `$(`, an odd
  count of apostrophes outside double quotes (a possessive) or a spelled-out
  push. The seven issue helpers (`gh-issue-batch.sh`, `gh-issue-create.sh`,
  `gh-issue-hand.sh`, `gh-issue-harness.sh`, `gh-issue-mutation.sh`,
  `gh-issue-sibling.sh`, `gh-issue-sweep.sh`) take it
  as data, but only spelled
  `bash .claude/scripts/<helper> <args> <<'DELIM'`,
  `cat <<'DELIM' | bash .claude/scripts/<helper> <args>` or
  `printf ... | bash .claude/scripts/<helper> <args>`. It may stand anywhere
  on the line, after any program, script, test, `set`, `if` or loop, or a
  `cd` to a checkout's root by absolute path (#843, #1475). It is a script
  again after what can change which `bash` or helper runs: an assignment, a
  function, `export`, `source`, `eval`, `read`, `command` or another such
  builtin, or another `cd`; behind a wrapper but `timeout`; and where the
  body goes on to another shell.
  A 2026-10-18 sweep also had bodies refused for an exclamation mark, a
  parenthesised group such as a SQL `TOP (10)`, a bare asterisk or a
  `${NAME}`, by a check outside these guards, which refuse none of the
  four. Elsewhere, where `Write` is granted, put the text in a file and pass
  it as `< <path>`. Safe in a sweep, which denies `Write`: the literal
  spelling above, an asterisk or an exclamation mark spelled as a word, and
  the payload checked against these shapes along with the delimiter.
- **Python's `subprocess` on Windows decodes with cp1252**, in a
  scratchpad script too, which `test_python_hygiene.py` never reads.
  `text=True` with no `encoding=` met an em dash in a `gh api` response,
  left `stdout` `None`, and a poller read that as no results for fifteen
  minutes. Safe: `encoding="utf-8", errors="replace"` on every call that
  captures output, a `None` or blank `stdout` treated as a failure, a
  watcher that reports its own failure rather than going quiet, and
  `py -3.12 -X utf8` to print such output.
- **A bare `bash` from Python is WSL's.** `subprocess.run(["bash", …])`
  from a scratchpad poller exited 1 with `execvpe(/bin/bash) failed`, and
  read nothing on every poll: CreateProcess searches System32, which holds
  the WSL launcher, before `PATH`. Safe: run the path
  `shutil.which("bash")` returns, Git's, as the hygiene test requires
  under `.claude/`.
- **Git Bash hangs on a here-string of about 64 KiB.** `bash 5.2.26` from
  Git for Windows blocks for good on `cmd <<<"$s"` when `$s` holds 65,536
  to about 65,650 bytes, with no output and no error; smaller and larger
  ones return. `gh-issue-list.sh` met it the night its list reached 65,541
  bytes and held `/dispatch` at step 0 for 56 minutes. Safe: feed a
  variable to a tool that reads its input whole as `printf '%s\n' "$s" |
  cmd`, the here-string's exact input and the form the next entry sets,
  or judge it in bash;
  `test_here_string_band.py` refuses a here-string in a shell script under
  `.claude/scripts/` or `.claude/hooks/`.
- **Git Bash can report a tool fed by a process substitution as killed.**
  On a loaded Windows runner, `grep -Eq … < <(printf '%s\n' "$item")` in
  `pr-locality.sh` ended as `Child exited`, which the script read as a
  refused token, four times in two days and never on Ubuntu or macOS
  (#451); 8,800 runs on a loaded workstation did not reproduce it. In that
  form bash starts the substitution from the tool's own process. Safe:
  judge a short string in bash itself, by `case` or `[[ =~ ]]` with the
  characters spelled out, and hand a tool that reads its input whole a
  pipe; `while read … done < <(…)`, whose substitution the shell starts,
  is not that form. A `grep -q` takes no pipe, which `pipefail` reads as
  `SIGPIPE` once it has matched, so it is judged in bash. #457 removed the
  sixteen sites the other payload scripts held.
- **A bracket range in `[[ =~ ]]` follows the locale.** Under
  `LANG=en_US.UTF-8` Git Bash's `[0-9a-f]` admits `A`, its `[A-Za-z]`
  admits `é` and its `[0-9]` admits `²`, so a helper's oid check passed an
  upper-case oid on to GitHub (#909). Safe: `LC_ALL=C` above the first such
  match, or `local` to the function holding it; or, in a script that cuts
  text by character, the characters spelled out. `test_here_string_band.py`
  refuses a letter or digit range matched without it in a shell script
  under `.claude/`.
- **A Python `timeout=` does not end a hung Git Bash.** On Windows
  `subprocess.run(…, capture_output=True, timeout=…)` kills only the
  direct child, which for Git's `bin/bash.exe` is a launcher, and then
  waits with no limit for pipes a grandchild still holds; a 120-second
  limit ran for 56 minutes. `taskkill /T` does not reach them either: an
  msys `exec` leaves its process under a parent that has exited. Safe:
  `dispatch_board.run_bounded`, which holds the child in a Windows job,
  ends the job, and bounds the wait for its output.
- **A `cd` persists.** A `cd` into a subdirectory makes the next relative
  `mkdir` or `git add -A` land there, and a line that both changes
  directory and writes a relative path is refused whole. Safe: run the
  `cd` as its own call, and check `pwd` before `git add`.
- **A file rewritten through Python's text mode gets CRLF on Windows.** A
  PR body written with `open(p, "w")` made a table cell end in `\r`, and a
  gate reading the cell refused it; `gh pr view` shows nothing. Safe:
  `newline="\n"`, or write bytes.
- **`git show origin/main:<path>` is mangled by Git Bash's path
  conversion**, into `origin\main;…`. Safe: read the file through
  `gh api repos/<owner>/<repo>/contents/<path>?ref=main`, or from a
  checkout of `main`.
- **A `python -` heredoc that writes a tracked file is a redirection round
  the edit tools.** `py -3.12 - <<'EOF'` with `open(path, "w")` in it
  changes a file no `Edit` deny saw, and the guards admit it: replayed
  against `guard-git-argv.py` and `guard-edit-target.py`, it passes both.
  Safe: change a tracked file
  with `Edit`, and hand one an outside layer refuses over as a script
  (`.harness/agent-rules.md`, *Deciding and handing over*).
- **A test shim for `git` on a Windows runner goes in a `BASH_ENV`
  function.** An extensionless script earlier on `PATH` was ignored
  there. Safe: `git() { …; }` in a file `BASH_ENV` names, exported to the
  script under test.
- **`gh run list --commit` needs the full sha.** A short one prints nothing
  and exits 0, so a monitor keyed on it stays silent through a red `main`.
  Safe: `git rev-parse HEAD` for the sha, and treat an empty list as a
  failure of the read.
- **`gh` inside a command substitution is refused**, by Claude Code and not
  by these guards, which admit it. Safe: write the poll's output to an
  absolute scratch file and `grep` that.
- **A new file named `README.md` can be refused** by a directory deny no
  listed rule names, while a sibling file writes. Safe: name the file for
  what it is and say so in the PR.

## Git and worktrees

- **`git pull --ff-only` failing with `Cannot fast-forward to multiple
  branches`.** One `/ship` step 0 sent a pull in the same message as
  `git-worktree-fork.sh`, and the pull failed so on a `main` with one merge
  source; run alone it passed at once. The helper runs no fetch, so another
  fetch writing `FETCH_HEAD` at that moment, such as another session's in
  the same checkout, is the inferred cause, not a reproduced one. Safe:
  rerun the pull alone; sending it in a message of its own is a precaution
  only, since it does not stop another session's fetch.
- **`EnterWorktree` outside `.claude/worktrees/` prompts**, and no
  permission rule suppresses it, so an unattended chain waits on a human.
  Safe: worktrees live under `.claude/worktrees/<slug>`, which `/branch`
  forks.
- **A worktree session refuses git it cannot follow.** Inside an
  `EnterWorktree` session, Claude Code's own isolation check refuses a
  Bash command whose git use it cannot prove stays in the worktree: a
  loop running a helper, `cd x && git …`, a `$(git …)` inside a loop,
  a variable set in a compound, even a path naming `.github/`. Symptom:
  *too complex to verify that it stays inside the worktree*. Safe: split
  the line into plain separate commands, or put a loop in a scratchpad
  script and run it by path; never obfuscate the path it refused. A
  branch name holding `git-` is one such word:
  `git push -u origin fix/git-helpers-from-admin` was refused as naming
  git more than once, so that branch was renamed before its first push.
  Safe: keep the word out of the summary, as `/branch` step 3 says.
- **`CLAUDE_PROJECT_DIR` is empty in the Bash tool.** Hooks get it, a
  session's own commands do not, so a fix that anchors a typed command to
  it cannot work. Safe: check `echo "$CLAUDE_PROJECT_DIR"` before proposing
  one; put the anchoring in a hook.
- **Hunks of one file are hard to split across commits**: `git add -p` is
  interactive, and a patch cut by hand into the scratchpad and applied with
  `git apply --cached` is a line a worktree session's isolation check often
  refuses (*A worktree session refuses git it cannot follow*), a variable
  holding the path or a loop over patches among them, or a patch that no
  longer applies. Safe: `bash .claude/scripts/git-stage-hunks.sh --list
  <path>` numbers the file's unstaged hunks, and `bash
  .claude/scripts/git-stage-hunks.sh <path> <n>[,<n>...]` stages those,
  cutting and applying them inside the script with the index the only thing
  written; it refuses an untracked, binary, added, deleted or unmerged file
  and a number past the last, staging nothing.
- **A subagent cannot ship from a worktree.** Its working directory is
  pinned to its parent's, so its `EnterWorktree` is refused and the
  edit-target guard refuses its edits in a worktree it is not standing
  in. Safe: one session per worktree, launched with that worktree as its
  working directory, or ship sequentially.
- **A worktree removal on Windows can unregister and fail to delete.**
  `git worktree remove` exits non-zero with *Permission denied* when a
  process, the session's own included, holds the directory; git has
  already deleted the files and the registration. `git-worktree-remove.sh`
  reads that for you: it tries `rmdir` on what is left and exits 0 when
  that empties the path, and exits 4, naming the directory, when something
  is still in it or a process still holds it. Safe: remove last, from the
  main checkout, through the helper, and trust its exit; the raw
  `git worktree remove` is no route round it: its `-f` discards the
  files, which only the rescue hook's snapshot then holds. A folder an
  exit 4 names is removed from a fresh terminal after the holder exits; a
  `!` line runs inside the session's own process tree and fails *busy*.

## Machine and network

- **`localhost` costs two seconds on Windows.** A request to `localhost`
  tries `::1` first and falls back after a timeout when the port is
  published on `127.0.0.1` only. Symptom: a loop over a local HTTP API
  crawls, while CI on Linux does not. Safe: `127.0.0.1`, or one reused
  connection.
- **`github.com:443` can drop while `api.github.com` stays up.** `gh` works
  and `git push` hangs about 21 seconds and exits 128 with *Failed to
  connect*. It reads like an auth problem and is not. Safe: probe
  `curl --max-time 20 https://github.com` and `https://api.github.com`;
  a failed push is a stop, with the commits safe on the local branch,
  never a cost to record.
- **`gh auth status` calls a good token invalid while the hourly limit is
  spent.** GitHub answers it 403 `API rate limit exceeded`, and `gh` words any
  403 as `The token in keyring is invalid`. Signing in anew mends nothing and
  may leave a wider token. Safe: `py -3.12 .claude/scripts/gh_limit.py status`
  says until when; wait for that (`docs/harness-boundaries.md`, *GitHub's
  hourly limit*). `gh api rate_limit` is no witness: it said 77 used beside
  5000.
- **`TaskStop` leaves grandchildren.** On Windows Git Bash it stops the
  outer shell, not the scripts that shell started, so a stopped series
  starts its next run beside the restarted one. Safe: after `TaskStop`
  on anything that spawns runs, list the leftover `bash` and native
  processes and kill them before starting anything new.
- **A queued runner is not a hung one.** A per-user harness runner queues
  behind other runs (`docs/harness-boundaries.md`, *The suite's shard
  runner*); CI's own jobs are then the practical check, and the PR says the
  local run was not completed.
- **A temp folder a killed run leaves is the owner's to remove.** `rmtree`
  told to ignore errors stops at git's read-only objects on Windows, so take
  a fixture's root from `tempfile.TemporaryDirectory`. The shard runner gives
  its suites a temp directory inside its own, names what they left in it and
  removes both; a night's goes once its result is read and nothing in it is
  open. What a killed run left stays, and `dispatch_board.py left-temp` tells
  its count and size, as the morning report does: only folders with the
  harness's own names, in which nothing changed for seven days. The owner
  removes them with `--remove`, and no session starts that unasked.

## Auto mode and probes

- **The classifier refuses a probe of a harness boundary**, as
  self-modification or a bypass, since it cannot tell a measurement from
  an attempt. Safe: a runtime measurement of a deny list or hook runs
  outside auto mode, at the owner's word; never reword the prompt.
- **A probe that executes bypass candidates needs a dead remote.** A shim
  on `PATH` can silently fail to apply, and the payload under test is a
  push the guard exists to stop. Safe: run every probe with its working
  directory in the scratchpad, in a fresh repository whose only remote is
  a local bare one, and prove the shim fires on a harmless command first;
  afterwards check `git status` and the remote's `main`.
- **The classifier refuses some outward writes.** Closing a pull request,
  an `@dependabot ignore`, or a merge it reads as unreviewed can be
  refused where a comment is allowed. Safe: write the refused action into
  a script up front and hand it over (`.harness/agent-rules.md`,
  *Deciding and handing over*). A Dependabot pull request whose config
  entry was deleted cannot be rebased: check whether `main` already
  carries the version, then close it.
