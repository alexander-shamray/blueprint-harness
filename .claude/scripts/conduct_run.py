"""The processes of a /conduct run: each step's night or wait, what it left, and what a restart does with it.

`run <step>` is the session's background task and its exit the only wake; `absorb <step>` reads what ended and is what
moves the step on; `resume` says what each running step needs after a stop. conduct_board.py holds the state.
"""

import argparse
import contextlib
import json
import os
import subprocess
import sys
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import conduct_board
# After conduct_board, which puts the payload's scripts on the path: one of theirs may be here only once a sync renders it.
import awake
import conduct_watch
import dispatch_board
import dispatch_run
import gh_limit
from conduct_board import (
    CONDITIONS,
    ISSUE,
    RED,
    SHARE,
    add_question,
    additions,
    due_again,
    free_change,
    green_since,
    hang_lines,
    held_here,
    holding,
    later,
    left_ready_line,
    limit_due,
    listed_at,
    load,
    moment,
    new_step,
    night_run,
    night_text,
    open_night,
    opened,
    owe,
    paths_of,
    paused,
    place_new,
    plan,
    reached,
    read_repo,
    rebalance,
    red_due,
    red_unsettled,
    repository,
    run_dir,
    save,
    scope,
    stamp,
    stands,
    stopped,
    survey,
    sync_name,
    unsettled,
    waking)
from dispatch_board import (
    DISPATCHED,
    Refusal,
    _child,
    _number,
    _read,
    foreign_state,
    git_bash,
    helper,
    one_line,
    path_which)
from harness_sync.pr import HOLD, SETTLED, SYNC_HEAD
from dispatch_run import (
    NIGHT_RESULT,
    NO_CWD_SEARCH,
    TOKEN_KEYS,
    _hold_of,
    _remove_temp,
    executor_temp,
    headless_settings,
    load_state,
    now,
    session_end,
    state_lock)

# The `timeout` /dispatch names on its background tasks, each of which may hold an executor for hours. A `claude -p`
# gives one two hours at the most unless its environment raises that.
BACKGROUND_MS = 12 * 60 * 60 * 1000
LOOK = 15
POLL = 300
# How often the listener looks at this machine's own files between two of its reads of GitHub.
GLANCE = 60
# How often it looks for an answer the owner sent from the run viewer, which is to wake the session at once.
HEED = 5
# About an hour of reads that fail is a condition nobody can see, not one that has not come yet.
MISSES = 12
# The issues GitHub changed last in a repository, read in one request each poll; a survey lists every one.
PROBE = 30
# How long the listener waits once it sees a change, so that issues filed together are one wake.
SETTLE = 120
# The conditions GitHub alone can tell.
FROM_GITHUB = ("pr-merged", "sync-pr-open", "copies-pr-open", "issue-closed", "checks-green")
SLEEP = time.sleep
SPAWN = subprocess.Popen
# A process group and a console of its own, so the child goes on when its waiter or the session ends.
APART = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
# In seconds, how far a file's time may lie behind a clock read before the file was written: Windows stamps files from a
# clock some 16 ms coarse, and Python reads the fine one since 3.13.
TICK = 1
RESULT_LISTS = ("merged", "handbacks", "filed", "questions", "left")
# What `result` writes into a hand-back's reason where `run` ended the executor as hung: dispatch_run.py, which a
# night runs from its own checkout, so the text is the one contract between the two; the payload's
# test_dispatch_run.py pins it there.
ENDED_HUNG = "run ended it: "
# What it writes beside a row in `left` that no launch reached, pinned by the same suite.
LEFT_READY = "ready, not launched before the night ended"
# Where a night's dispatch_run.py finds this run's seats, spelled as its SEATS_ENV; its suite pins that name as this one's
# does, since the copy beside this file may be one no sync has brought up to date.
SEATS_ENV = "HARNESS_SEATS_FILE"
# The harness's workflow that cuts every target's sync pull request. Its schedule is every four hours, and GitHub may
# delay or drop a slot: an hour past that, with main moved and no run since, the listener dispatches it.
SYNC_WORKFLOW = "sync.yml"
OVERDUE = timedelta(hours=5)
SYNC_RUNS = 20
# The managed workflow that tries a red main again, and the script whose `--due` says a try is due: the payload's copy,
# since the rendered one may be a sync behind.
RETRY_WORKFLOW = "main-red-retry.yml"
RETRY_SCRIPT = Path(__file__).resolve().parents[2] / "payload" / ".github" / "main-red" / "retry.sh"
# How far a run's start by GitHub's clock may lie from when this machine recorded that it asked for it.
STARTED = timedelta(minutes=5)
# How long the mark that holds a paused target's syncs stands, and what is left of it when the listener sets it again.
# It is set in the target, so one whose conductor died has to lapse by itself.
HOLD_FOR, HOLD_LEFT = timedelta(days=2), timedelta(days=1)
OID = re.compile(r"[0-9a-f]{40}")


def _step(directory, sid):
    """(a running step, its record), or a refusal."""
    step = next((s for s in plan(directory) if s["id"] == sid), None)
    if step is None:
        raise Refusal(f"{sid} is no step of this run")
    if step["status"] != "running":
        raise Refusal(f"{sid} is {step['status']}, not started by wake")
    return step, load(directory, "children.json").get(sid, {})


def _note(directory, sid, drop=(), **fields):
    with state_lock(directory):
        entries = load(directory, "children.json")
        entry = {key: value for key, value in entries.get(sid, {}).items() if key not in drop}
        entries[sid] = {**entry, **fields}
        save(directory, "children.json", entries)


def _process(pid):
    """A process as the records name it. Its start time is what tells it from a later one with its pid."""
    return {"pid": pid, "started": conduct_watch.created(pid)}


def _alive(entry):
    return conduct_watch.alive(entry.get("pid"), entry.get("started"))


# The machine's sleep

def _busy(directory):
    """Whether the process of any step runs, a night's child whose waiter is gone among them."""
    entries = load(directory, "children.json")
    return any(_alive(entries.get(step["id"], {})) for step in plan(directory) if step["status"] == "running")


def _told_slept(directory, found):
    """The seconds of the sleeps in `found`, each kept and told on the way; one that cannot be is no reason to end what
    waits."""
    for start, end in found:
        with contextlib.suppress(Refusal, OSError):
            _tell_slept(directory, *(datetime.fromtimestamp(each).astimezone() for each in (start, end)))
    return sum(end - start for start, end in found)


def _tell_slept(directory, start, end):
    """Keep a sleep of the machine in slept.json and tell it in the journal, once however many of the run's processes
    find it, and move what stands.json counts from past it, so nobody's silence is counted over it."""
    def moved(at):
        at = moment(at)
        return (at if at > end else min(at + (end - start), end)).isoformat(timespec="milliseconds")
    with state_lock(directory):
        kept = load(directory, "slept.json", list)
        if any(start < moment(each["to"]) and end > moment(each["from"]) for each in kept):
            return
        standing = load(directory, "stands.json")
        for each in standing.values():
            # `stands` goes by the later of the two, and `since`, when an executor last wrote, is read anew each time.
            counted = each["since"] if later(each["since"], each["looked"]) else each["looked"]
            each.update(looked=moved(counted), seen=moved(each["seen"]))
        save(directory, "stands.json", standing)
        save(
            directory,
            "slept.json",
            [*kept, {"from": start.isoformat(timespec="milliseconds"), "to": end.isoformat(timespec="milliseconds")}])
        conduct_board._journal(directory, [f"the machine slept {start:%H:%M} to {end:%H:%M}"])


# A night

def _limits(path):
    """The maximum raised to what the night's runbook names; the default too where that runbook, one no sync has
    brought up to date, names nothing and its waits would be stopped after ten minutes."""
    limit = str(BACKGROUND_MS)
    try:
        named = limit in (Path(path) / ".claude/commands/dispatch.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        named = False
    return {"BASH_MAX_TIMEOUT_MS": limit, **({} if named else {"BASH_DEFAULT_TIMEOUT_MS": limit})}


def environment(directory, scratch, path):
    """What a night in the checkout at `path` inherits. A key would bill an API account, and the marker is an
    executor's: a dispatcher that held it could not write its own task list. The run's own state names its seats, by
    which the night's executors share the processors."""
    dropped = ("ANTHROPIC_API_KEY", DISPATCHED, NO_CWD_SEARCH.upper())
    env = {name: value for name, value in os.environ.items() if name.upper() not in dropped}
    return {
        **env,
        "TMP": str(scratch),
        "TEMP": str(scratch),
        "TMPDIR": str(scratch),
        NO_CWD_SEARCH: "1",
        SEATS_ENV: str((Path(directory) / "state.json").resolve()),
        **_limits(path)}


def _night(directory, step, entry, held):
    """Start the step's /dispatch, or go on watching one already started, until it exits."""
    sid = step["id"]
    if not _alive(entry):
        if entry.get("pid"):
            raise Refusal(f"{sid}'s night has ended; absorb it")
        if not _launch(directory, step, entry):
            return
        entry = load(directory, "children.json")[sid]
    while _alive(entry):
        SLEEP(LOOK)
        _told_slept(directory, held.look())
    _note(directory, sid, ended=stamp())


def _launch(directory, step, entry):
    """Start `claude -p /dispatch` in the repository; False where a night is open there that is not a conductor's."""
    sid = step["id"]
    _note(directory, sid, ("refused", "open_run", "run", "settled", "night_over"))
    scratch = None
    try:
        if stopped(directory):
            raise Refusal("the run is stopped, so nothing more launches")
        repo = reached(directory, step["repo"])
        night, conducted = open_night(repo)
        if night and not conducted:
            _note(directory, sid, open_run=night)
            return False
        claude = path_which("claude")
        if not claude:
            raise Refusal("no claude on PATH")
        # This process until the child's pid replaces it, so a second `run` in between starts no second night.
        _note(directory, sid, **_process(os.getpid()), **({"run": night} if night else {}))
        scratch = executor_temp(repo.path, Path(directory).name, sid)
        # Files and not pipes: the child outlives this waiter, and what it prints must too.
        with open(directory / f"{sid}.out", "wb") as out, open(directory / f"{sid}.err", "wb") as err:
            child = SPAWN(
                [claude, "-p", "--output-format", "json", *headless_settings()],
                cwd=repo.path,
                env=environment(directory, scratch, repo.path),
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=err,
                creationflags=APART)
        # A night gone on with has one a launch, and its executors may still work in an earlier one.
        kept, scratch = [*_scratches(entry), str(scratch)], None
        _note(directory, sid, ("counted",), **_process(child.pid), launched=stamp(), scratches=kept)
        with contextlib.suppress(OSError), child.stdin as prompt:
            prompt.write(f"/dispatch --pairs {entry['pairs']} --lang en --conducted".encode())
        return True
    except (Refusal, OSError) as error:
        if scratch:
            _remove_temp(scratch)
        # `absorb` reads why nothing started; no pid is left for it to take as a night that ran.
        _note(directory, sid, ("pid", "started"), refused=one_line(error), ended=stamp())
        return False


def _scratches(entry):
    # `scratch` is what a run begun before a night kept every launch's named its one.
    return [*entry.get("scratches", ()), *filter(None, [entry.get("scratch")])]


def _clear_scratches(directory):
    """Remove the temp directories of every night whose result was read, those an earlier look found in use included.

    No other night's: a dispatcher that died may have left executors at work in directories of their own below it."""
    for sid, entry in load(directory, "children.json").items():
        if entry.get("night_over") and _scratches(entry):
            for scratch in _scratches(entry):
                _remove_temp(Path(scratch))
            # One that could not go whole stays under the name `_remove_temp` gave it, and is tried again by its own.
            gone = {scratch for scratch in _scratches(entry)
                    if not Path(scratch).exists() and not Path(f"{scratch}.removing").exists()}
            with state_lock(directory):
                # Read again: the step may have been launched meanwhile, and its new folder is recorded here.
                kept = [scratch for scratch in _scratches(load(directory, "children.json")[sid]) if scratch not in gone]
                _note(directory, sid, ("scratch", "scratches"), **({"scratches": kept} if kept else {}))


# A wait

def _pull(repo, number):
    try:
        return json.loads(helper(repo.path, "pr-state.sh", str(number)))["state"]
    except (ValueError, LookupError, TypeError):
        raise Refusal(f"pr-state.sh {number} did not print a pull request") from None


def _sync_take(repo, key="take"):
    """The sync pull request a night there would take, as `sync_pr.py list` prints it, or None; with `copies`, the one
    that refreshes the harness's copies of its targets' configs, which a checkout behind that key has none of."""
    code, out, err = _child([sys.executable, ".claude/scripts/sync_pr.py", "list"], repo.path)
    if code:
        raise Refusal(f"sync_pr.py list exited {code}: {one_line(err, 200)}")
    try:
        listed = json.loads(out)
        take = listed.get(key) if key == "copies" else listed[key]
        if take is None or _number(take["number"]):
            return take
    except (ValueError, LookupError, TypeError):
        pass
    raise Refusal("sync_pr.py list did not print its list")


def _sync_open(repo, other=None):
    """Whether a night there has a sync to take; with `other`, one that is not that pull request, the sync a night
    handed back to wait on a later one, which stays open until that later one's opening closes it."""
    take = _sync_take(repo)
    return take is not None and take["number"] != other


def _gh(repo, *argv):
    """What `gh` printed, run in the repository's checkout; a Refusal where it failed."""
    gh = path_which("gh")
    if not gh:
        raise Refusal("no gh on PATH")
    code, out, err = _child([gh, *argv], repo.path)
    if code:
        raise Refusal(f"gh {' '.join(argv[:2])} in {repo.slug} exited {code}: {one_line(err or out, 200)}")
    return out


def _sync_opened(repo):
    """When the sync pull request a night there would take was opened, or None where none is open."""
    take = _sync_take(repo)
    if take is None:
        return None
    out = _gh(repo, "pr", "view", str(take["number"]), "--repo", repo.slug, "--json", "createdAt")
    try:
        opened = json.loads(out)["createdAt"]
        if moment(opened):
            return opened
    except (ValueError, LookupError, TypeError):
        pass
    raise Refusal(f"gh pr view {take['number']} did not print when it was opened")


def _copies_open(repo):
    """The open pull request that refreshes the harness's copies of its targets' configs, or None."""
    return _sync_take(repo, "copies")


def _copies_opened(repo):
    """When the head of the pull request that refreshes the copies was written, or None where none is open: the workflow
    writes a new head on the open one, which a night may not have seen either."""
    row = _copies_open(repo)
    if row is None:
        return None
    at = _gh(repo, "api", f"repos/{repo.slug}/commits/{row['oid']}", "--jq", ".commit.committer.date").strip()
    if moment(at):
        return at
    raise Refusal(f"gh api did not print when the head of #{row['number']} was written")


def condition(repo, cond):
    """`met`, why it can no longer be, or None while it is still to come. A read that fails is a Refusal."""
    kind, number = cond["type"], cond.get("number")
    if CONDITIONS[kind] == "until":
        return "met" if now() >= moment(cond["until"]) else None
    if kind == "pr-merged":
        return {"MERGED": "met", "CLOSED": f"PR #{number} was closed unmerged"}.get(_pull(repo, number))
    if kind == "sync-pr-open":
        return "met" if _sync_open(repo, number) else None
    if kind == "copies-pr-open":
        return "met" if _copies_open(repo) else None
    if kind == "issue-closed":
        state = foreign_state(repo.path, repo.slug, number)
        if state not in ("OPEN", "CLOSED"):
            raise Refusal(state)
        return "met" if state == "CLOSED" else None
    if kind == "checks-green":
        code, out, err = _child([git_bash(), ".claude/scripts/pr-checks.sh", str(number)], repo.path)
        if code not in (0, 1, 8):
            raise Refusal(f"pr-checks.sh {number} exited {code}: {one_line(err or out, 200)}")
        return {0: "met", 1: f"a check of PR #{number} failed"}.get(code)
    night, conducted = open_night(repo)
    return None if night and not conducted else "met"


def _wait(directory, step, held):
    """Watch the step's condition until it comes or cannot. Its limit moves by what the machine slept meanwhile."""
    sid, cond, misses = step["id"], step["cond"], 0
    repo = reached(directory, step["repo"], left=True) if step["repo"] else None
    limit = moment(cond.get("until")) if CONDITIONS[cond["type"]] != "until" else None
    _note(directory, sid, ("outcome", "opened"), **_process(os.getpid()))
    while True:
        outcome, seen, unmet = None, {}, {}
        if stopped(directory):
            outcome = "the run is stopped"
        elif cond["type"] not in FROM_GITHUB or not gh_limit.held():
            try:
                outcome, misses = condition(repo, cond), 0
                # What tells a condition that came from one that had held all along, so a pass that read none says none.
                unmet = {"unmet": stamp()}
            except Refusal as error:
                # A read GitHub's hourly limit refused is made again once it has reset, however long that takes.
                misses += not gh_limit.met()
                outcome = f"could not be read: {one_line(error, 200)}" if misses >= MISSES else None
            # A sync opened after a night launched is a change that night may not have seen, though it was open
            # before anyone waited for it (_brought). A date that does not read leaves the wait judged as before.
            if outcome == "met" and cond["type"] in ("sync-pr-open", "copies-pr-open"):
                with contextlib.suppress(Refusal):
                    seen = {"opened": (_sync_opened if cond["type"] == "sync-pr-open" else _copies_opened)(repo)}
        slept = timedelta(seconds=_told_slept(directory, held.look()))
        limit = limit and limit + slept
        if outcome is None and limit and now() >= limit:
            outcome = f"had not come by {cond['until']}"
        if outcome:
            _note(directory, sid, ("pid", "started"), outcome=outcome, ended=stamp(), **seen)
            return
        _note(directory, sid, **unmet)
        SLEEP(POLL * gh_limit.pace())


# The sync workflow

def _harness():
    """The harness's own repository, whose sync.yml cuts every target's sync."""
    # Read at the call, since a suite moves the root.
    harness = repository(conduct_board.ROOT.name)
    if not harness.slug:
        raise Refusal(f"the harness's repository does not read: {harness.held}")
    return harness


def _sync_runs(harness):
    """sync.yml's newest runs, newest first, each with its status, event, start and the commit of main it ran for."""
    out = _gh(
        harness,
        "run",
        "list",
        "--repo",
        harness.slug,
        "--workflow",
        SYNC_WORKFLOW,
        "--limit",
        str(SYNC_RUNS),
        "--json",
        "status,event,createdAt,headSha")
    try:
        runs = json.loads(out)
        if isinstance(runs, list) and all(isinstance(run, dict) and moment(run["createdAt"])
                                          and all(isinstance(run[key], str) for key in ("status", "event", "headSha"))
                                          for run in runs):
            return runs
    except (ValueError, LookupError, TypeError):
        pass
    raise Refusal(f"gh run list of {SYNC_WORKFLOW} did not print a list of runs")


def _main_tip(harness):
    tip = _gh(harness, "api", f"repos/{harness.slug}/commits/main", "--jq", ".sha").strip()
    if not OID.fullmatch(tip):
        raise Refusal(f"gh api did not print the commit main is at in {harness.slug}")
    return tip


def record_holds(directory, repo, night):
    """Keep each sync the night handed back to wait on a fix and a sync cut after it, by its pull request: once every
    issue it waits on has closed, the listener dispatches the sync that supersedes it (`sync_due`). A night's state that
    does not read keeps nothing: the overdue schedule still brings the sync."""
    try:
        groups = load_state(repo.path / "artifacts" / "dispatch" / night).get("groups", {})
    except Refusal:
        return
    held = {}
    for entry in groups.values() if isinstance(groups, dict) else ():
        hold = _hold_of(entry) if isinstance(entry, dict) and entry.get("kind") == "sync" else None
        issues = [ref if not ref.startswith("#") else f"{repo.slug}{ref}" for ref in (hold or {}).get("issues", ())
                  if isinstance(ref, str) and "#" in ref]
        if hold and hold.get("until") == "superseded" and issues and _number(entry.get("pr")):
            held[f"{repo.name}#{entry['pr']}"] = {
                "repo": repo.name,
                "pr": entry["pr"],
                "issues": issues,
                "night": night,
                "dispatched": None}
    if held:
        with state_lock(directory):
            save(directory, "syncs.json", {**load(directory, "syncs.json"), **held})


def _closed(repo, ref):
    slug, number = ref.rsplit("#", 1)
    state = foreign_state(repo.path, slug, int(number))
    if state not in ("OPEN", "CLOSED"):
        raise Refusal(state)
    return state == "CLOSED"


def _fixed(directory):
    """The held syncs no dispatch was made for whose every issue has closed while their pull request is still open. One
    no longer open was superseded or settled, and is forgotten. One whose reads fail is judged at the next pass, and
    holds back neither the others nor the overdue schedule."""
    held, gone, fixed = load(directory, "syncs.json"), [], []
    for key, record in held.items():
        repo = repository(record["repo"])
        try:
            if _pull(repo, record["pr"]) != "OPEN":
                gone.append(key)
            elif not record.get("dispatched") and all(_closed(repo, ref) for ref in record["issues"]):
                fixed.append(key)
        except Refusal:
            continue
    if gone:
        with state_lock(directory):
            save(
                directory,
                "syncs.json",
                {key: record for key, record in load(directory, "syncs.json").items()
                 if key not in gone})
    return [held[key] for key in fixed]


def _start_sync(harness, repos=()):
    """Start sync.yml for `repos` alone, or for every target."""
    named = ("-f", f"targets={', '.join(sorted(sync_name(repo) for repo in repos))}") if repos else ()
    _gh(harness, "workflow", "run", SYNC_WORKFLOW, "--repo", harness.slug, "--ref", "main", *named)


def _set_hold(repo, end=None):
    """Leave in the target one mark that holds its syncs until `end`, or none."""
    refs, mark = f"repos/{repo.slug}/git", end and f"{HOLD}{end}"
    found = _gh(repo, "api", f"{refs}/matching-refs/{HOLD.removeprefix('refs/')}", "--jq", ".[].ref").split()
    # The new one first, so that no sync falls between two marks.
    if mark and mark not in found:
        _gh(repo, "api", f"{refs}/refs", "-f", f"ref={mark}", "-f", f"sha={_main_tip(repo)}")
    for old in found:
        if old != mark:
            _gh(repo, "api", "-X", "DELETE", f"{refs}/{old}")


def _hold_syncs(directory):
    """Hold the syncs of each repository the plan pauses, and give up the hold of each it no longer does: those, whose
    one sync is owed now. The marks are kept beside the runs, since the next run takes over what this one left. A mark
    GitHub refuses is tried again at the next pass and stops nothing."""
    ends, base = paused(plan(directory)), conduct_board.conduct_dir()
    kept, over = load(base, "holds.json"), []
    for name in sorted({*ends, *kept}):
        end, until = ends.get(name), moment(kept.get(name))
        if end and until and until <= end and (until == end or until - now() > HOLD_LEFT):
            continue
        until = end and min(end, now() + HOLD_FOR).replace(microsecond=0)
        repo = repository(name)
        try:
            if not repo.slug:
                raise Refusal(repo.held)
            _set_hold(repo, until and int(until.timestamp()))
        except Refusal as error:
            _log(directory, f"hold of {name}'s syncs not {'set' if end else 'ended'}: {error}")
            continue
        if end:
            kept[name] = until.isoformat()
            save(base, "holds.json", kept)
        else:
            over.append(repo)
    return over


def _resumed(directory, harness):
    """Start the one sync of each target whose pause has ended, and say so."""
    over = _hold_syncs(directory)
    if not over:
        return None
    _start_sync(harness, over)
    # Only now: a start that failed is made again at the next pass.
    base, names = conduct_board.conduct_dir(), [repo.name for repo in over]
    save(base, "holds.json", {name: until for name, until in load(base, "holds.json").items() if name not in names})
    return f"sync: dispatched {SYNC_WORKFLOW} for {', '.join(names)}: the pause there ended"


def _put_off(directory, harness, whole):
    """Start the syncs the newest run for every target put off, since it met one opened within the hour before it, and
    say so. Each such run is looked into once, when that hour is over."""
    at = whole and moment(whole["createdAt"])
    if not at or now() - at < SETTLED or load(directory, "sync.json").get("looked") == whole["createdAt"]:
        return None
    late, resting = [], paused(plan(directory))
    for repo in scope(directory).values():
        if repo.held or repo.name in resting:
            continue
        found = _gh(
            repo,
            "pr",
            "list",
            "--repo",
            repo.slug,
            "--state",
            "open",
            "--limit",
            "200",
            "--json",
            "headRefName,createdAt")
        try:
            if any(SYNC_HEAD.fullmatch(pull["headRefName"]) and not whole["headSha"].startswith(pull["headRefName"][-7:])
                   and timedelta() <= at - moment(pull["createdAt"]) < SETTLED for pull in json.loads(found)):
                late.append(repo)
        except (ValueError, LookupError, TypeError):
            raise Refusal(f"gh pr list in {repo.slug} did not print a list of pull requests") from None
    if late:
        _start_sync(harness, late)
    with state_lock(directory):
        save(directory, "sync.json", {**load(directory, "sync.json"), "looked": whole["createdAt"]})
    return late and (f"sync: dispatched {SYNC_WORKFLOW} for {', '.join(repo.name for repo in late)}: the last run found "
                     "a sync there under an hour old") or None


def _own_start(runs, sent):
    """The run this conductor's last start for every target made, or None: the one at its commit started nearest to it,
    since a named start may have made others there."""
    at = moment(sent.get("at"))
    apart = lambda run: abs(moment(run["createdAt"]) - at)  # noqa: E731
    near = [run for run in runs if at and run["event"] == "workflow_dispatch" and run["headSha"] == sent["tip"]
            and apart(run) < STARTED]
    return min(near, key=apart, default=None)


def copies_due(directory, harness):
    """Name the pull request that refreshes the harness's copies of its targets' configs where no night is ahead there
    to land it, once for each head: a night that left one has said why."""
    steps = plan(directory)
    if (harness.name not in scope(directory) or harness.name in paused(steps)
            or any((step["kind"], step["repo"]) == ("run", harness.name) and step["status"] in ("pending", "running")
                   for step in steps)):
        return None
    row = _copies_open(harness)
    if row is None or load(directory, "sync.json").get("copies") == row["oid"]:
        return None
    with state_lock(directory):
        save(directory, "sync.json", {**load(directory, "sync.json"), "copies": row["oid"]})
    return f"copies: {harness.name}#{row['number']} refreshes targets/, and no night is ahead there"


def sync_due(directory):
    """What `_cut_due` started or `copies_due` found, or None."""
    harness = _harness()
    return _cut_due(directory, harness) or copies_due(directory, harness)


def _cut_due(directory, harness):
    """Dispatch sync.yml on main where a target's pause has ended, a sync waits on a fix that has closed, one was put
    off for the hour, or the schedule is overdue, and say why; None where none is so, or where a run is waiting or still
    running. A start for the targets it names counts for those alone."""
    if said := _resumed(directory, harness):
        return said
    tip, sent, runs = _main_tip(harness), load(directory, "sync.json"), _sync_runs(harness)
    # A queued run syncs main's tip as its job starts; one already running is let end, and the next pass judges again.
    if any(run["status"] != "completed" for run in runs):
        return None
    # A start by hand or by a night may have named its targets, which no list of runs tells, so only the schedule's and
    # this run's own count for every target.
    own = _own_start(runs, sent)
    whole = [run for run in runs if run["event"] == "schedule" or run is own]
    if said := _put_off(directory, harness, whole[0] if whole else None):
        return said
    resting = paused(plan(directory))
    fixed = [record for record in _fixed(directory) if record["repo"] not in resting]
    if sent.get("tip") == tip or any(run["headSha"] == tip for run in whole):
        return None
    # In a list cut before it reached one, the oldest start stands for it.
    newest = max(
        (moment(run["createdAt"]) for run in whole or (runs[-1:] if len(runs) >= SYNC_RUNS else ())),
        default=None)
    if fixed:
        why = "; ".join(f"{record['repo']}#{record['pr']} waited on {', '.join(record['issues'])}, closed"
                        for record in fixed)
    elif newest is None or now() - newest > OVERDUE:
        why = (f"main moved and no run started since {newest.isoformat(timespec='minutes')}" if newest
               else f"main moved and {SYNC_WORKFLOW} has no run")
    else:
        return None
    _start_sync(harness, [repository(name) for name in {record["repo"] for record in fixed}])
    with state_lock(directory):
        if not fixed:
            save(directory, "sync.json", {**load(directory, "sync.json"), "tip": tip, "at": stamp(), "why": why})
        held = load(directory, "syncs.json")
        for record in fixed:
            held.get(f"{record['repo']}#{record['pr']}", {})["dispatched"] = tip
        save(directory, "syncs.json", held)
    return f"sync: dispatched {SYNC_WORKFLOW} on main {tip[:7]}: {why}"


def _sync_held(repo, night, take, state):
    """(the active groups the sync would start beside, the paths it changes, why the night's own launch rule would not
    start it beside them or None), as if a seat were free: every other test of `sync-launch` but a red `main`, which
    `waiting_sync` reads later, and a group ready to merge, which is over in minutes."""
    active = [gid for gid, entry in state["groups"].items() if dispatch_run._is_active(entry)]
    changes = dispatch_run.sync_changes(repo.path, take["oid"])

    def unread(number):
        raise Refusal(f"the text of #{number} is not in the night's run")

    def beside():
        # The night keeps each text it launched on, and nothing here writes in its run.
        return dispatch_run.beside_running(
            repo.path,
            night.path.name,
            lambda: repo.tasks,
            unread,
            lambda: dispatch_board.OpenIssues(()),
            lambda branch: dispatch_board.branch_paths(repo.path, branch))
    seated = {**{key: value for key, value in state.items() if key != "lent"}, "pairs": len(active) + 1}
    try:
        with paths_of(repo.path):
            dispatch_run._sync_may_launch(
                repo.path,
                night.path,
                seated,
                f"sync-{take['number']}",
                lambda: [],
                lambda: None,
                changes,
                beside)
    except Refusal as refused:
        return active, changes[0], one_line(refused, 200)
    return active, changes[0], None


def _proved(repo, take):
    """Refuse a sync the night's own proof would. It fetches the head too, which `sync_changes` reads."""
    code, out, err = _child(
        [sys.executable, ".claude/scripts/sync_pr.py", "verify", str(take["number"]), "--head", take["oid"]],
        repo.path)
    if code:
        raise Refusal(f"sync_pr.py verify {take['number']} exited {code}: {one_line(out or err, 200)}")


def find_syncs(directory):
    """Keep in open_syncs.json, for each night at work that could hold one more executor, the harness sync open there
    and whether only a seat holds it back: no row tells the pool of it. A repository that fails is logged, and its sync
    counts for nothing until a pass has read it."""
    steps, entries = plan(directory), load(directory, "children.json")
    repos, before, found = scope(directory), load(directory, "open_syncs.json"), {}
    for night in holding(directory, steps, entries):
        repo = repos.get(night.repo)
        if not (repo and night.path and 0 < night.live < SHARE) or night.ending:
            continue
        was = before.get(night.repo, {})
        try:
            take = _sync_take(repo)
            if take is None:
                continue
            if was.get("oid") != take["oid"]:
                _proved(repo, take)
            beside, paths, why = _sync_held(repo, night, take, load_state(night.path))
        except (Refusal, OSError, LookupError, TypeError, ValueError) as error:
            _log(directory, f"open sync {night.repo}: {one_line(error, 200)}")
            continue
        found[night.repo] = {
            "run": night.path.name,
            "number": take["number"],
            "oid": take["oid"],
            "beside": beside,
            "paths": paths,
            "why": why}
        if why and why != was.get("why"):
            _log(directory, f"open sync {night.repo}#{take['number']}: {why}")
    if found != before:
        with state_lock(directory):
            save(directory, "open_syncs.json", found)


# A red main's next try

def _tries_due(repo):
    """The tries `retry.sh` would start in the target now, each as its `--due` line names it."""
    # GH_REPO by an argument, since `_child` passes the environment on as it is.
    code, out, err = _child(
        [
            git_bash(),
            "-c",
            'GH_REPO="$1" exec "$BASH" "$2" --due',
            "retry",
            repo.slug,
            RETRY_SCRIPT.as_posix()],
        repo.path)
    due = [line.removeprefix("due: ") for line in out.splitlines() if line.startswith("due: ")]
    # An issue that did not read holds back no try of another.
    if code and not due:
        raise Refusal(f"retry.sh --due in {repo.slug} exited {code}: {one_line(err or out, 200)}")
    return due


def retry_reds(directory):
    """Start main-red-retry.yml once for each try that is due in a private target, where the workflow does not wait
    for it, since that would hold the runner, and GitHub may start its schedule hours late. The try, its bound and its
    record stay the workflow's. A target that fails is logged and looked at again next pass, and ends neither the pass
    nor the listener: one no sync has given the trigger refuses every start."""
    read = load(directory, "survey.json")
    for repo in scope(directory).values():
        if repo.held or not any(RED.fullmatch(issue["title"]) for issue in read.get(repo.name, {}).get("issues", ())):
            continue
        try:
            # A session's token may not read CI_RUNS_ON. Where a private target has none, the workflow's job is skipped.
            if _gh(repo, "api", f"repos/{repo.slug}", "--jq", ".private").strip() != "true":
                continue
            due = _tries_due(repo)
            if set(due) <= set(load(directory, "retries.json").get(repo.name, ())):
                continue
            _gh(repo, "workflow", "run", RETRY_WORKFLOW, "--repo", repo.slug, "--ref", "main")
            with state_lock(directory):
                save(directory, "retries.json", {**load(directory, "retries.json"), repo.name: due})
            _log(directory, f"retry {repo.name}: dispatched {RETRY_WORKFLOW}: {'; '.join(due)}")
        except (Refusal, OSError) as error:
            _log(directory, f"retry {repo.name}: {one_line(error, 200)}")


# The listener

def _probe(repo):
    """{issue number: updatedAt} of the issues GitHub changed last in `repo`."""
    gh = path_which("gh")
    if not gh:
        raise Refusal("no gh on PATH")
    code, out, err = _child(
        [
            gh,
            "issue",
            "list",
            "--repo",
            repo.slug,
            "--state",
            "all",
            "--limit",
            str(PROBE),
            "--search",
            "sort:updated-desc",
            "--json",
            "number,updatedAt"],
        repo.path)
    if code:
        raise Refusal(f"gh issue list in {repo.slug} exited {code}: {one_line(err or out, 200)}")
    try:
        return {str(item["number"]): item["updatedAt"] for item in json.loads(out)}
    except (ValueError, LookupError, TypeError):
        raise Refusal(f"gh issue list in {repo.slug} did not print a list of issues") from None


def _rewritten(repo, last):
    """Whether the repository's task list was written since the survey `last` read it: a night's `tasks back` or
    `place` moves a row to the owner and changes nothing GitHub shows."""
    return last.get("listed") is not None and listed_at(repo) != last["listed"]


def _stale(directory):
    """The repositories of the scope where GitHub changed an issue, or the task list was written, after the last survey
    read it, or whose lifted row that survey could not move, which a survey moves, or whose red `main` a newer run found
    green, which changes no issue."""
    kept = load(directory, "survey.json")
    stale = []
    for repo in scope(directory).values():
        last = kept.get(repo.name, {})
        known = last.get("updated", {})
        if not repo.held and (last.get("unmoved") or _rewritten(repo, last) or any(
                number not in known or later(at, known[number]) for number, at in _probe(repo).items())):
            stale.append(repo.name)
        elif not repo.held and any(green_since(repo, issue["number"]) for issue in last.get("issues", ())
                                   if red_unsettled(issue)):
            stale.append(repo.name)
    return stale


def _heard(directory):
    """What the owner is owed an act on at once: an answer sent from the run viewer, or a question put off to a day that
    has come. None where there is neither."""
    sent, due = unsettled(directory), due_again(directory)
    return f"answer: {', '.join(sent)}" if sent else f"ask: {', '.join(due)}" if due else None


def _log(directory, said):
    """A line in listener.log: when a pass began, what it waits in and what it moved. One that cannot be written is no
    reason to stop listening."""
    with contextlib.suppress(OSError), open(directory / "listener.log", "a", encoding="utf-8", newline="\n") as log:
        log.write(f"{stamp()} {said}\n")


def _share(directory):
    """Share the seats by this machine's files alone, and return what ends the listener where a night could start, or
    None. What the journal gained meanwhile is what moved, a `wake` of the same moment included."""
    journal = directory / "journal.md"
    before = journal.stat().st_size if journal.is_file() else 0
    startable = rebalance(directory)
    if journal.is_file() and journal.stat().st_size > before:
        with open(journal, "rb") as kept:
            kept.seek(before)
            _log(directory, f"moved: {one_line(kept.read().decode('utf-8', errors='replace'), 400)}")
    return f"start: {', '.join(startable)}" if startable else None


def _glance(directory):
    """What this machine's files alone say the session is to be woken for, or None."""
    owe(directory)
    return "news" if waking(directory) else _share(directory)


def _heed(directory, seconds):
    """Wait `seconds`, looking each `HEED` of them for what the owner is owed an act on, and return it, or None."""
    for left in range(seconds, 0, -HEED):
        SLEEP(min(HEED, left))
        with contextlib.suppress(Refusal, OSError):
            if heard := _heard(directory):
                return heard
    return None


def _settle(directory, names):
    """Wait `SETTLE` seconds for what is filed together in `names`, sharing the seats each `GLANCE` of them, and return
    what ends the listener meanwhile, or None. News does not: it is told with what the survey is to find."""
    _log(directory, f"settle {SETTLE} s: {', '.join(names)}")
    for left in range(SETTLE, 0, -GLANCE):
        if heard := _heed(directory, min(GLANCE, left)):
            return heard
        with contextlib.suppress(Refusal, OSError):
            if woke := _share(directory):
                return woke
    return None


def _survey(directory, names):
    """Survey `names` in a process of its own, looking as `_settle` does until it ends, and return what ends the
    listener meanwhile, or None. A process and no thread, since the run's lock is reentrant within one. The survey then
    goes on by itself, and the next listener finds its news."""
    _log(directory, f"survey: {', '.join(names)}")
    child = SPAWN(
        [sys.executable, str(Path(__file__).resolve()), "survey", *names, "--run", directory.name],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=APART)
    waited = 0
    while True:
        try:
            _, err = child.communicate(timeout=HEED)
            break
        except subprocess.TimeoutExpired:
            waited += HEED
            with contextlib.suppress(Refusal, OSError):
                if woke := _heard(directory) or (None if waited % GLANCE else _share(directory)):
                    return woke
    if child.returncode:
        raise Refusal(f"the survey exited {child.returncode}: {one_line(err.decode('utf-8', errors='replace'), 400)}")
    return None


def _pause(directory, held):
    """Wait `POLL` seconds, twice that once most of GitHub's limit is used, looking each `GLANCE` of them, and return
    what ends the listener meanwhile, or None. A look that fails is made again a glance later; the pass after the wait
    is what counts a failure."""
    for at in range(POLL // GLANCE * gh_limit.pace()):
        with contextlib.suppress(Refusal, OSError):
            _told_slept(directory, held.look())
            # The pass has just looked at all but what stands and what is still red.
            woke = red_due(directory) or (_glance(directory) if at else None) or stands(directory)
            if woke:
                return woke
        if heard := _heed(directory, GLANCE):
            return heard
    return None


def listen(directory):
    """Wait until GitHub changes an issue of the scope, a running night hands a group back, a task list marks a row
    `OWNER`, the owner answers in the run viewer, a `main` stays red or something has stood too long, in a way the
    session has not been told of, and end then, so its exit wakes the session: idle waiting costs no tokens, and what
    changed together is one wake."""
    me = _process(os.getpid())
    with state_lock(directory):
        held = load(directory, "listener.json")
        if held.get("pid") != me["pid"] and _alive(held):
            return "listening already"
        save(directory, "listener.json", {**me, "since": stamp()})
    # A run with nothing at work lets the machine sleep, though it listens.
    with awake.Awake(wanted=lambda: _busy(directory)) as held:
        try:
            said = _listen(directory, held)
        finally:
            _told_slept(directory, held.look())
    _log(directory, f"ended: {said}")
    return said


def _listen(directory, held):
    """The passes of `listen`, until something ends it."""
    misses = 0
    while True:
        if stopped(directory) or opened() != directory.name:
            return "ended listen: the run is stopped or closed"
        _log(directory, "pass")
        # From this machine's files alone, so a read GitHub does not answer holds back no hand-back.
        with contextlib.suppress(Refusal, OSError):
            owe(directory)
        with contextlib.suppress(Refusal, OSError):
            if heard := _heard(directory):
                return heard
        # First, so a session that was down finds what was filed meanwhile, and nothing kept is lost with it.
        if waking(directory):
            return "news"
        # What is left of a limit nearly spent is a merge's, so this pass reads this machine alone.
        limited = gh_limit.held()
        woke = limit_due(directory) or (None if limited or not load(directory, "state.json").get("limit_held") else
                                        "start: GitHub's hourly limit holds nothing back any more")
        if woke:
            return woke
        # Before GitHub is read: an executor's end comes with a merge, so with a change to settle and survey. One that
        # fails is made again below, where a failure counts.
        with contextlib.suppress(Refusal, OSError):
            if woke := _share(directory):
                return woke
        failed, start, freed = None, None, None
        try:
            stale = [] if limited else _stale(directory)
            woke = (_settle(directory, stale) or _survey(directory, stale)) if stale else None
            if woke:
                return woke
        except (Refusal, OSError) as error:
            failed = error
        if not limited:
            _log(directory, "sync and rows")
            # Before the sync, whose dispatch ends this pass. It wakes nobody: a try asks nothing of the session.
            with contextlib.suppress(Refusal, OSError):
                retry_reds(directory)
            with contextlib.suppress(Refusal, OSError):
                find_syncs(directory)
        # A sync dispatched wakes the session at once, to plan the targets' waits for it; a night that could start
        # meanwhile is the next `wake`'s, which the session runs then.
        try:
            dispatched = None if limited else sync_due(directory)
        except (Refusal, OSError) as error:
            failed, dispatched = error, None
        if dispatched:
            return dispatched
        # After the survey, which is what finds an issue filed beside a night; the night then has its row to end on.
        try:
            if not limited:
                place_new(directory)
        except (Refusal, OSError) as error:
            failed = error
        # Apart from GitHub's read, since it reads only this machine: an executor a night freed is seen here, and
        # an issue the survey found ready. A night's ceiling is moved here; a night to start wakes the session, and
        # so does a free executor whose reason for idling changed.
        try:
            start = _share(directory)
            freed = None if start else free_change(directory)
        except (Refusal, OSError) as error:
            failed = error
        # A limit met in this pass is no failed read: the next one says so and waits.
        misses = misses + 1 if failed and not gh_limit.met() else 0
        # Before the limit, so a night that can start is never dropped with the pass that ends the listener.
        if start:
            return start
        # News first: the session reads `status`, and so the free reason, on every wake.
        if freed and not waking(directory):
            return freed
        if misses >= MISSES:
            return f"ended listen: could not read: {one_line(failed, 200)}"
        _log(directory, "wait")
        woke = None if waking(directory) else _pause(directory, held)
        if woke:
            return woke


def run(directory, sid):
    """The background task of a step. One stopped early is started again, and finds its night still running."""
    step, entry = _step(directory, sid)
    # Whatever `--sleep` says, which is of what happens once nothing is left to do.
    with awake.Awake() as held:
        if step["kind"] == "wait":
            _wait(directory, step, held)
        else:
            _night(directory, step, entry, held)
    return f"ended {sid}"


# What a night left

def night_result(repo, entry):
    """The night's result.json, checked as the data of another session, or None where it has not reached its end."""
    name = night_run(repo, entry)
    if name is None:
        return None
    path, launched = repo.path / "artifacts" / "dispatch" / name / NIGHT_RESULT, moment(entry.get("launched"))
    try:
        # A resumed run keeps its last night's result until the child's `start` removes it, which one that died sooner
        # never did.
        if launched and path.stat().st_mtime + TICK < launched.timestamp():
            return None
        data = json.loads(_read(path))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        raise Refusal(f"could not read {path}: {error}") from None
    try:
        tokens = data["tokens"]
        whole = (data["run"] == name and data["ended"] in ("night-end", "stopped", "limit")
                 and all(isinstance(data[key], list) for key in RESULT_LISTS)
                 and all(_number(each) or isinstance(each, str) and ISSUE.fullmatch(each) for each in data["filed"])
                 and all(_number(item["pr"]) for item in data["merged"])
                 and all(isinstance(item["why"], str) and all(_number(n) for n in item["issues"])
                         and all(item[key] is None or isinstance(item[key], str) for key in ("script", "sha256"))
                         for item in data["handbacks"])
                 and all(_number(item["issue"]) for item in data["questions"] + data["left"])
                 and all(type(tokens[key]) in (int, float) for key in ("input", "output", "cost_usd"))
                 and (data["limit_reset"] is None or moment(data["limit_reset"]) is not None))
    except (LookupError, TypeError):
        whole = False
    if not whole:
        raise Refusal(f"{path} is not a night's result")
    return data


def _written(repo, night):
    at = (repo.path / "artifacts" / "dispatch" / night["run"] / NIGHT_RESULT).stat().st_mtime
    return datetime.fromtimestamp(at).astimezone().isoformat(timespec="milliseconds")


def _session(directory, sid, entry):
    """How the dispatcher's own session ended, from the files it wrote; its exit code went with its waiter."""
    text = {}
    for name in ("out", "err"):
        try:
            text[name] = (directory / f"{sid}.{name}").read_bytes().decode("utf-8", errors="replace")
        except OSError:
            text[name] = ""
    try:
        envelope = json.loads(text["out"])
        clean, said = envelope["is_error"] is False, envelope.get("result")
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        clean, said = False, None
    end = session_end({
        "exit": 0 if clean else 1,
        "stdout": text["out"],
        "stderr": text["err"],
        "ended": entry.get("ended")})
    return end, one_line(said if isinstance(said, str) and said.strip() else text["err"] or "it printed nothing", 200)


def _numbers(numbers):
    """Issues as a line shows them: this repository's by number, another's as the night's result names it."""
    return ", ".join(each if isinstance(each, str) else f"#{each}" for each in numbers) or "none"


def _move(directory, sid, status, **fields):
    """Set a step's status; a step sent back to `pending` may take a new wait in front of it."""
    with state_lock(directory):
        steps = plan(directory)
        step = next(s for s in steps if s["id"] == sid)
        step["status"], added = status, None
        if fields:
            added = new_step(steps, kind="wait", **fields)
            step["after"].append(added)
        save(directory, "plan.json", steps)
    return added


def _ask(directory, sid, text):
    """A question a helper raises itself, which holds the step it names while that step is pending."""
    pending = [s["id"] for s in plan(directory) if s["id"] == sid and s["status"] == "pending"]
    # "A: " is the mark an issue's record splits on, and a session's closing words may hold it.
    return add_question(directory, one_line(text, 450).replace("A: ", "A "), blocks=pending)


def _limited(directory, step, reset):
    sid = step["id"]
    if reset is None:
        _move(directory, sid, "pending")
        qid = _ask(
            directory,
            sid,
            f"{step['repo']}'s night ended on a usage limit or a refused account whose reset is "
            "not known. May it go on now?")
        return f"{sid} pending: a limit with no known reset, {qid}"
    wait = _move(
        directory,
        sid,
        "pending",
        repo=step["repo"],
        why=f"{sid} met a usage limit",
        cond={"type": "limit-reset", "number": None, "until": reset})
    return f"{sid} pending: a limit, {wait} waits until {reset}"


def _died(directory, step, entry, why):
    """A night that left no result is started once more; a second one is the owner's to judge."""
    sid, deaths = step["id"], entry.get("deaths", 0) + 1
    _note(directory, sid, ("pid", "started", "ended", "refused"), deaths=deaths)
    if deaths < 2:
        return [f"{sid} relaunch: no result, {why}"]
    _note(directory, sid, ended=stamp())
    _move(directory, sid, "failed")
    qid = _ask(
        directory,
        sid,
        f"{step['repo']}'s night ended twice with no result. What should be done? The last "
        f"said: {one_line(why, 200)}")
    return [f"{sid} failed: no result twice, {qid}", why]


def _absorb_night(directory, step, entry):
    sid, repo = step["id"], reached(directory, step["repo"])
    if entry.get("open_run"):
        wait = _move(
            directory,
            sid,
            "pending",
            repo=repo.name,
            why=f"night {entry['open_run']} is open there",
            cond={"type": "dispatch-run-closed", "number": None, "until": None})
        return [f"{sid} pending: {repo.name} has night {entry['open_run']} open, which no conductor started; {wait} "
                "waits on it"]
    if entry.get("refused"):
        if stopped(directory):
            _move(directory, sid, "pending")
            return [f"{sid} pending: the run is stopped"]
        return _died(directory, step, entry, f"it did not start: {entry['refused']}")
    night, (end, said) = night_result(repo, entry), _session(directory, sid, entry)
    # Read before anything is written, so a refused read leaves this whole step to be absorbed again.
    unproved = [item["pr"] for item in night["merged"] if _pull(repo, item["pr"]) != "MERGED"] if night else []
    # `resume` has a dead night absorbed again, whose envelope was added the first time.
    if not entry.get("counted"):
        counts = [end.usage.get(key, 0) for key in TOKEN_KEYS]
        earlier = entry.get("tokens") or [0, 0, 0.0]
        spent = [earlier[0] + sum(counts[:-1]), earlier[1] + counts[-1], earlier[2] + (end.cost_usd or 0.0)]
        _note(directory, sid, tokens=spent, counted=True, ran=step["repo"])
        entry = {**entry, "tokens": spent, "counted": True}
    if night is None:
        if entry.get("settled"):
            _note(directory, sid, ended=entry.get("ended") or stamp())
            _move(directory, sid, "done")
            return [f"{sid} done: no result, and GitHub shows nothing left for a night in {repo.name}"]
        if end.rate_limited or end.account_refused:
            reset = end.resets_at.astimezone().isoformat(timespec="seconds") if end.resets_at else None
            # The night is still open in the repository, and the next one resumes it.
            return [_limited(directory, step, reset)]
        return _died(directory, step, entry, said)
    save(directory, f"{sid}.result.json", night)
    record_holds(directory, repo, night["run"])
    # A child that ended with no waiter was stamped by none, and a later trigger is judged from its end.
    _note(directory, sid, ("deaths",), ended=entry.get("ended") or _written(repo, night), night_over=True)
    _clear_scratches(directory)
    if night["ended"] == "limit":
        lines = [_limited(directory, step, night["limit_reset"])]
    else:
        _move(directory, sid, "done")
        lines = [f"{sid} done"]
    lines[0] += f": {repo.name}, {night_text(night)}"
    if night["handbacks"]:
        lines.append("handed back: " + one_line(
            "; ".join(
                f"{_numbers(item['issues'])}{' with a script' if item['script'] else ''} {one_line(item['why'], 80)}"
                for item in night["handbacks"]),
            400))
    # The owner hears of a hang in Telegram only where it handed its group back; the report lists every one.
    handed = {item["group"]: item["issues"] for item in night["handbacks"]
              if isinstance(item.get("group"), str) and ENDED_HUNG in item["why"]}
    hangs = night.get("hangs") if isinstance(night.get("hangs"), list) else []
    hung = [f"{_numbers(handed[hang['group']])} {hang_lines({'hangs': [hang]})[0].strip().removeprefix('- ')}"
            for hang in hangs if isinstance(hang, dict) and isinstance(hang.get("group"), str)
            and hang["group"] in handed]
    if hung:
        lines.append("hung and handed back: " + one_line("; ".join(hung), 400))
    if night["filed"]:
        lines.append(f"filed: {_numbers(night['filed'])}")
    if night["questions"]:
        lines.append(f"waits on a human: {_numbers(item['issue'] for item in night['questions'])}")
    if unproved:
        lines.append(f"not merged on GitHub: PR {_numbers(unproved)}")
    if night["ended"] == "night-end":
        ready = left_ready_line(
            directory,
            repo.name,
            [item["issue"] for item in night["left"]
             if item.get("why") == LEFT_READY])
        lines += [ready] if ready else []
    return lines


def absorb(directory, sid):
    """Read what a step's process left and move the step on, in seven lines at most."""
    step, entry = _step(directory, sid)
    if _alive(entry):
        raise Refusal(f"{sid} is still running; start `run {sid}` again")
    if step["kind"] == "run":
        return _absorb_night(directory, step, entry)
    outcome = entry.get("outcome")
    if outcome is None:
        raise Refusal(f"{sid}'s wait has not ended; start `run {sid}` again")
    if outcome == "met":
        _move(directory, sid, "done")
        return [f"{sid} done: {step['cond']['type']}"]
    if stopped(directory):
        _move(directory, sid, "pending")
        return [f"{sid} pending: the run is stopped"]
    _move(directory, sid, "failed")
    return [f"{sid} failed: {step['cond']['type']} {outcome}"]


# After a stop

def _unfinished(repo):
    """Whether a night in the repository has anything left, by GitHub and the repository's own state."""
    # One still open owes its report at least, whatever became of its issues, and its own /dispatch closes it.
    return (open_night(repo)[0] is not None or _sync_open(repo)
            or any(issue["class"] == "ready" for issue in read_repo(repo, now().date())["issues"]))


def resume(directory):
    """One line per running step: `rewait` and `relaunch` are both `run` again, `done` is absorbed. Every question
    still open is asked again, since an answer may have been sent to nobody."""
    lines = []
    for step in plan(directory):
        sid = step["id"]
        if step["status"] != "running":
            continue
        entry = load(directory, "children.json").get(sid, {})
        if step["kind"] == "wait":
            lines.append(f"{'done' if entry.get('outcome') else 'rewait'} {sid}")
            continue
        if _alive(entry):
            lines.append(f"rewait {sid}")
            continue
        repo = reached(directory, step["repo"])
        if entry.get("open_run") or entry.get("refused") or (entry.get("pid") and night_result(repo, entry)):
            lines.append(f"done {sid}")
        elif _unfinished(repo):
            # The machine stopped, not the night, so no death is counted.
            _note(directory, sid, ("pid", "started", "ended"))
            lines.append(f"relaunch {sid}")
        else:
            _note(directory, sid, settled=True)
            lines.append(f"done {sid}")
    with state_lock(directory):
        questions = load(directory, "questions.json")
        for asked in questions.values():
            if asked["answered"] is None:
                asked["asked"] = None
        save(directory, "questions.json", questions)
        # So may what was named to them outside the scope, but for a repository they took out of it.
        gone = {record["repo"] for record in additions(directory) if record["dropped"]}
        save(
            directory,
            "outside.json",
            {name: told for name, told in load(directory, "outside.json").items()
             if name in gone})
    return lines or ["nothing was running"]


# Command line

def main(argv=None):
    parser = argparse.ArgumentParser(prog="conduct_run.py")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "absorb", "resume", "listen", "survey"):
        s = sub.add_parser(name)
        if name in ("run", "absorb"):
            s.add_argument("step")
        if name == "survey":
            s.add_argument("repos", nargs="+")
        s.add_argument("--run", dest="name", required=True)
    args = parser.parse_args(argv)
    try:
        directory = run_dir(args.name)
        if args.command == "run":
            print(run(directory, args.step))
            return 0
        if args.command == "listen":
            print(listen(directory))
            return 0
        if args.command == "survey":
            # The listener's own, which tells the session nothing: `conduct_board.py survey` prints what it finds.
            survey(directory, args.repos, told=False)
            return 0
        held_here(directory)
        print("\n".join(absorb(directory, args.step) if args.command == "absorb" else resume(directory)))
    except (Refusal, OSError) as error:
        print(f"refused: {one_line(error, 500)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    # GitHub text and a session's closing words are UTF-8, and a piped stdout on Windows would otherwise be cp1252.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
