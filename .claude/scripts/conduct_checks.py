"""What a /conduct session may do about a pull request handed back for a red check: `read` prints each failed run of the
head with the end of its log, `rerun` makes the failed jobs run again, twice at most for one head, where no failure is
tied to what the pull request changes. Exit 2 is a refusal on one stderr line. Why it is shaped so is
docs/commands/conduct.md's, *A red check outside the change*."""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

import conduct_board
import issue_sibling
from conduct_board import RERUNS, TRIES, _issue_of, conduct_dir, given, held_here, load, run_dir, save, stamp, stopped
from conduct_run import OID, _gh
from dispatch_board import Refusal, _child, _number, git_bash, one_line
from dispatch_run import state_lock

RED = ("failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale")
# How much of a failed log `read` prints: the end of each job, where it says why it ended, and of how many jobs.
TAIL, JOBS, WIDTH = 20, 5, 240
# `gh run view` never refuses a log, but writes each escape character in it as the two characters `^[`.
COLOUR, TIME = re.compile(r"(?:\x1b|\^\[)\[[0-9;?]*[mK]"), re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ")
# A shorter quote is found in any log, so it would show nothing was read.
QUOTE = 12
FULL_PAGE = 100
TRACKER = "flaky tests tracker"
SCRIPTS = Path(__file__).resolve().parent
# `red_of` of the library /ship's own reruns judge by, asked of one run: exit 1 with why on stderr where a red job is the
# change's. Run in the pull request's checkout, whose config names the steps that only fetch, by this checkout's copy. A
# job with no failed step whose last has no end is the runner's here too: it was abandoned at the first that has none.
# The other runs go in as passed: none is judged, and an earlier attempt of one still shows a cut at the time limit.
JUDGE = """set -euo pipefail
for part in gh-read-bound gh-checks-actions gh-checks-rerun; do . "$1/$part.sh"; done
RERUN_JUDGE+='def by_steps($named): judged($named);
  def judged($named): [.steps[]?] as $steps | by_steps($named)
    | if .step == null and ($steps | length) > 0 and all($steps[]; .conclusion // "" | failing | not)
         and ($steps[-1] | has("completed_at") and .completed_at == null)
      then .conclusion = "abandoned" | .step = ([$steps[] | select(.completed_at == null)][0].name) else . end;'
runs=$(head_runs "$2" "$4")
one=$(printf '%s\\n' "$runs" | jq -c --argjson id "$5" 'map(if .kept and .id != $id then .state = "success" else . end)')
red=$(red_of "$2" "$3" "$4" "$one" '[]') || exit "$?"
rerun_said "$red"
"""


def _json(repo, *argv):
    try:
        return json.loads(_gh(repo, *argv))
    except (ValueError, RecursionError):
        raise Refusal(f"gh {' '.join(argv[:2])} in {repo.slug} did not print JSON") from None


def _head(repo, pr):
    """The head of the open pull request; a refusal where it is not open."""
    read = _json(repo, "pr", "view", str(pr), "--repo", repo.slug, "--json", "state,headRefOid")
    try:
        state, head = read["state"], read["headRefOid"]
        if not (isinstance(state, str) and OID.fullmatch(head)):
            raise ValueError
    except (ValueError, LookupError, TypeError):
        raise Refusal(f"gh pr view {pr} did not print a pull request") from None
    if state != "OPEN":
        raise Refusal(f"PR #{pr} is {state}, not open")
    return head


def _runs(repo, head):
    """The newest run of each workflow and event on the commit: an older one is a run a newer replaced."""
    read = _json(repo, "api", f"repos/{repo.slug}/actions/runs?head_sha={head}&per_page={FULL_PAGE}")
    try:
        runs = read["workflow_runs"]
        whole = read["total_count"] == len(runs) and all(
            _number(run["id"]) and _number(run["run_attempt"]) and _number(run["run_number"])
            and isinstance(run["status"], str) and isinstance(run["path"], str) for run in runs)
        newest = {}
        for run in runs:
            key = run["workflow_id"], run["event"]
            if key not in newest or run["run_number"] > newest[key]["run_number"]:
                newest[key] = run
    except (LookupError, TypeError):
        whole = False
    if not whole:
        raise Refusal(f"the workflow runs of {head} did not arrive whole")
    return sorted(newest.values(), key=lambda run: run["id"])


def _changed(repo, pr):
    """Every path the pull request changes, by its name before a rename and after."""
    read = _json(repo, "pr", "view", str(pr), "--repo", repo.slug, "--json", "changedFiles")
    count = read.get("changedFiles") if isinstance(read, dict) else None
    out = _gh(
        repo,
        "api",
        "--paginate",
        f"repos/{repo.slug}/pulls/{pr}/files",
        "--jq",
        '.[] | [.filename, (.previous_filename // "")] | @tsv')
    rows = [line.split("\t") for line in out.splitlines() if line]
    if not rows or len(rows) != count:
        raise Refusal(f"PR #{pr} lists {len(rows)} of its {count} files")
    return sorted({path for row in rows for path in row if path})


def _flat(text):
    return " ".join(text.split())


def _log(repo, run):
    """The failed jobs' log, or a refusal: a failure nobody can read is not shown to lie anywhere."""
    try:
        log = COLOUR.sub("", _gh(repo, "run", "view", str(run["id"]), "--repo", repo.slug, "--log-failed"))
    except Refusal as error:
        # What gh ends on for a job whose log never reached GitHub.
        if ": log not found: " not in str(error):
            raise
        log = ""
    if not log.strip():
        raise NoLog(f"run {run['id']} has no log of a failed job")
    return log


class NoLog(Refusal):
    """A red run with no log of a failed job, as a cancelled or an abandoned job leaves it: its steps are what there is to
    read."""


def _steps(repo, pr, head, run):
    """(what GitHub's record of a red run's steps says, None) where the runner or the network alone ended each red job,
    or (None, why the run is the change's to answer)."""
    code, out, err = _child(
        [git_bash(), "-c", JUDGE, "judge", SCRIPTS.as_posix(), repo.slug, str(pr), head, str(run["id"])],
        repo.path)
    said = _flat("; ".join(out.splitlines()))
    if code == 0 and said:
        return said, None
    if code != 1:
        raise Refusal(f"the steps of run {run['id']} did not read, exit {code}: {one_line(err or out, 200)}")
    lines = [line.partition("the red is the change's to answer: ")[2] for line in err.splitlines()]
    return None, next(filter(None, lines), "its steps show no failure of the runner")


def _mended(repo, head, run):
    """The commit of `main` the head lacks that changed a workflow file the run came from, as `<commit> <subject> changed
    <file>`, or None. A rerun runs the head's old copy again, so only a head with `main` in it runs the new one."""
    own = f"{repo.slug}/"
    called = [each.get("path", "") for each in run.get("referenced_workflows") or () if isinstance(each, dict)]
    paths = [run["path"], *(path.removeprefix(own) for path in called if path.startswith(own))]
    for path in dict.fromkeys(each.split("@")[0] for each in paths):
        try:
            newest = _json(repo, "api", f"repos/{repo.slug}/commits?sha=main&path={quote(path)}&per_page=1")
            if not newest:
                continue
            commit, subject = newest[0]["sha"], newest[0]["commit"]["message"].split("\n", 1)[0]
            if not OID.fullmatch(commit):
                raise ValueError
            status = _json(repo, "api", f"repos/{repo.slug}/compare/{head}...{commit}?per_page=1")["status"]
        except (ValueError, LookupError, TypeError, AttributeError):
            raise Refusal(f"what main changed of {one_line(path, 100)} did not read") from None
        # `behind` and `identical` are a commit the head holds already.
        if status in ("ahead", "diverged"):
            return f"{commit[:9]} {one_line(subject, 100)} changed {one_line(path, 100)}"
    return None


def _unlogged(repo, pr, head, run):
    """(which of `rerun` and `needs main` helps a red run with no log, what its steps say or the commit that mends it),
    or (None, why neither does)."""
    said, why = _steps(repo, pr, head, run)
    if why:
        return None, why
    commit = _mended(repo, head, run)
    return ("needs main", commit) if commit else ("rerun", said)


def _ends(log):
    """The last lines of each failed job, as `read` shows them. gh opens a line with its job and step, a tab each."""
    jobs = {}
    for line in filter(str.strip, log.splitlines()):
        job, _, rest = line.partition("\t")
        jobs.setdefault(job, []).append(TIME.sub("", rest.partition("\t")[2] or rest or job))
    shown = [f"  {one_line(job, 80)}" + "".join(f"\n  | {one_line(line, WIDTH)}" for line in lines[-TAIL:])
             for job, lines in list(jobs.items())[:JOBS]]
    return shown + ([f"  and {len(jobs) - JOBS} more failed jobs"] if len(jobs) > JOBS else [])


def inside(run, log, paths):
    """What ties the failed run to the change, or None: its workflow is one the pull request edits, or its failed jobs'
    log names a path it changes. A log may name one by chance, and that failure is a night's to judge."""
    workflow = run["path"].split("@")[0]
    if workflow in paths:
        return f"the pull request changes its workflow, {workflow}"
    text = log.replace("\\", "/")
    found = next((path for path in paths if re.search(rf"(?<![\w.-]){re.escape(path)}(?![\w-])", text)), None)
    return found and f"its log names {found}, which the pull request changes"


def reruns():
    """Every rerun a run of this checkout made, whichever run."""
    return [record for path in sorted(conduct_dir().glob(f"*/{RERUNS}")) for record in load(path.parent, RERUNS, list)]


def _tries(head):
    return sum(record["head"] == head for record in reruns())


def _name(run):
    return one_line(str(run.get("name") or run["path"]), 80)


def read(repo, pr):
    """The lines that say how the checks of the pull request stand, and what each failed run's log ends on."""
    head = _head(repo, pr)
    code, out, err = _child([git_bash(), ".claude/scripts/pr-checks.sh", str(pr)], repo.path)
    if code not in (0, 1, 8):
        raise Refusal(f"PR #{pr}'s checks did not read, pr-checks.sh exited {code}: {one_line(err or out, 200)}")
    said = {0: "green", 1: "red", 8: "pending"}[code]
    lines = [f"PR #{pr} at {head}: {said}, {_tries(head)} of {TRIES} reruns made"]
    if code == 0:
        return lines
    red = [run for run in _runs(repo, head) if run["status"] == "completed" and run.get("conclusion") in RED]
    paths = _changed(repo, pr) if red else []
    for run in red:
        try:
            log = _log(repo, run)
        except NoLog:
            try:
                helps, said = _unlogged(repo, pr, head, run)
            except Refusal as error:
                helps, said = None, error
            lines.append(f"run {run['id']} {_name(run)}, attempt {run['run_attempt']}: "
                         + (f"{helps}: " if helps else "a night's, ") + one_line(said, 300))
            continue
        except Refusal as error:
            lines.append(f"run {run['id']} {_name(run)}: a night's, {one_line(error, 200)}")
            continue
        why = inside(run, log, paths)
        lines.append(f"run {run['id']} {_name(run)}, attempt {run['run_attempt']}: "
                     + (f"a night's, {why}" if why else "nothing ties it to the change; its log ends:"))
        lines += _ends(log)
    if code == 1 and not red:
        lines.append("no failed workflow run holds the red check: nothing here reruns it")
    return lines


def causes_of(text):
    """{run id: the line of its log that says why it failed}, one `<run id> <line>` a line."""
    causes = {}
    for line in filter(None, map(str.strip, text.splitlines())):
        found = re.fullmatch(r"([1-9][0-9]{0,18})\s+(.+)", line, re.ASCII)
        quote = _flat(found[2]) if found else ""
        if len(quote) < QUOTE or int(found[1]) in causes:
            raise Refusal(f"{one_line(line, 80)!r} is not a run's id and a line of its log, one line a run")
        causes[int(found[1])] = quote
    if not causes:
        raise Refusal("the file names no run")
    return causes


def rerun(directory, repo, pr, causes):
    """Run the failed jobs of the head again and record it here and on the flaky tests tracker; the lines that say so.
    Every failed run is to be named, each by a line of its own log, and none tied to the change: one that is stays red
    whatever is rerun. The try is on record before GitHub is asked, so two at once cannot pass the limit."""
    if stopped(directory):
        raise Refusal("the run is stopped")
    head = _head(repo, pr)
    runs = _runs(repo, head)
    going = [run["id"] for run in runs if run["status"] != "completed"]
    if going:
        raise Refusal(f"run {going[0]} of PR #{pr} has not ended")
    red = {run["id"]: run for run in runs if run.get("conclusion") in RED}
    if set(causes) != set(red):
        raise Refusal(f"the failed runs of PR #{pr} are {', '.join(map(str, red)) or 'none'}, and the file names "
                      f"{', '.join(map(str, causes))}")
    paths = _changed(repo, pr)
    for number, run in red.items():
        try:
            log = _log(repo, run)
        except NoLog:
            helps, log = _unlogged(repo, pr, head, run)
            if helps != "rerun":
                raise Refusal(f"run {number} needs main, and no rerun helps: {log}" if helps else
                              f"run {number} is a night's to fix: {log}") from None
        if causes[number] not in _flat(log):
            raise Refusal(f"the log of run {number} holds no such line")
        why = inside(run, log, paths)
        if why:
            raise Refusal(f"run {number} is a night's to fix: {why}")
        # GitHub's own count, which a rerun made by hand moves too.
        if run["run_attempt"] > TRIES:
            raise Refusal(f"run {number} was rerun {run['run_attempt'] - 1} times already")
    # Again, since the logs take a while to read.
    if _head(repo, pr) != head:
        raise Refusal(f"PR #{pr} moved from {head} while it was read")
    with state_lock(conduct_dir()):
        tries = _tries(head)
        if tries >= TRIES:
            raise Refusal(f"the head {head} was rerun {tries} times already")
        record = {"at": stamp(), "repo": repo.name, "pr": pr, "head": head, "try": tries + 1, "runs": []}
        save(directory, RERUNS, [*load(directory, RERUNS, list), record])
    failed = []
    for number, run in red.items():
        try:
            _rerun(repo, run)
        except Refusal as error:
            failed.append(f"not rerun, {number}: {one_line(error, 200)}")
            continue
        # GitHub calls the run ended until the new attempt begins, so its end is known by the attempt.
        record["runs"].append({
            "id": number,
            "name": _name(run),
            "cause": one_line(causes[number], WIDTH),
            "attempt": run["run_attempt"] + 1})
    with state_lock(conduct_dir()):
        # Kept with no run too: one whose answer was lost may have started.
        save(
            directory,
            RERUNS,
            [record if each["at"] == record["at"] else each
             for each in load(directory, RERUNS, list)])
    if not record["runs"]:
        raise Refusal("; ".join(failed))
    return [f"rerun {each['id']} {each['name']}, try {record['try']} of {TRIES} at {head}" for each in record["runs"]] \
        + failed + [_track(repo, record)]


def _rerun(repo, run):
    argv = "run", "rerun", str(run["id"]), "--repo", repo.slug
    try:
        _gh(repo, *argv, "--failed")
    except Refusal:
        # A run cancelled whole has no failed job, and GitHub reruns it whole or not at all.
        if run.get("conclusion") != "cancelled":
            raise
        _gh(repo, *argv)


def _track(repo, record):
    """Comment the rerun on the repository's flaky tests tracker; the line that says where, or why not."""
    try:
        listed = _json(
            repo,
            "issue",
            "list",
            "--repo",
            repo.slug,
            "--state",
            "open",
            "--label",
            "flaky",
            "--limit",
            str(FULL_PAGE),
            "--json",
            "number,title,author")
        owner = repo.slug.split("/")[0].casefold()
        numbers = [each["number"] for each in listed if each["title"].strip().casefold() == TRACKER
                   and each["author"]["login"].casefold() == owner]
        if not numbers:
            return "tracker: none open there, so the run's report alone names it"
        rows = [f"- {each['name'].replace('`', '')}, https://github.com/{repo.slug}/actions/runs/{each['id']}: "
                f"`{each['cause'].replace('`', ' ')}`" for each in record["runs"]]
        text = "\n".join(
            [
                f"Rerun {record['try']} of {TRIES} for pull request #{record['pr']} at {record['head'][:7]}, by "
                "`/conduct`: each failure below names nothing the pull request changes.",
                "",
                *rows])
        # A cause is a line of the job's log, which may name whatever the job read.
        issue_sibling._refuse_private_names(repo.slug, text)
        _gh(repo, "issue", "comment", str(min(numbers)), "--repo", repo.slug, "--body", text)
    except (Refusal, issue_sibling.Stop, LookupError, TypeError, AttributeError) as error:
        return f"tracker: not commented on, {one_line(error, 200)}"
    return f"tracker: {repo.name}#{min(numbers)}"


def _parser():
    parser = argparse.ArgumentParser(prog="conduct_checks.py", allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("read", "rerun"):
        s = sub.add_parser(name, allow_abbrev=False)
        s.add_argument("pull", help="<repo>#<pull request>")
        s.add_argument("--run", required=True)
        if name == "rerun":
            s.add_argument("--from", dest="source", required=True)
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    # No child gets it: it would outrank the subscription login in any claude started.
    os.environ.pop("ANTHROPIC_API_KEY", None)
    try:
        if not (conduct_board.ROOT / ".git").is_dir():
            raise Refusal(f"{conduct_board.ROOT} is not the main checkout, which the conductor runs in")
        directory = run_dir(args.run)
        repo, pr = _issue_of(directory, args.pull)
        if args.command == "read":
            print("\n".join(read(repo, pr)))
        else:
            held_here(directory)
            print("\n".join(rerun(directory, repo, pr, causes_of(given(directory, args.source)))))
    except (Refusal, OSError) as error:
        print(f"refused: {one_line(error, 500)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    # GitHub text is UTF-8, and a piped stdout on Windows would otherwise be cp1252.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
