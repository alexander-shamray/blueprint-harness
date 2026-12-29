"""The graph of the tasks: what holds each, what ran on it, the syncs, and the runs the conductor reruns."""

import dataclasses
import functools
import os
import re
from datetime import date, datetime, timezone

import conduct_board
from conduct_board import RERUNS, TRIES, later as launched_after
from dispatch_board import DEPENDS, Group, _rows, group_claim
from dispatch_run import ACTIVE, HANDBACKS, HANDED, HANDOFF_SCRIPT, MERGED_FROM, RUN_NAME, _held_why, _parts
from viewer import task_graph
from viewer.read_pulls import Unasked
from viewer.shared import BOARD, FINISHED, OLD, age_of, asked_of, command, cut, open_hold, read_json, read_text

SLUG = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)


# A command a hand-back's reason owes the owner. A reason is an executor's free text, so none but a helper of the
# repository's own, with numbers and commits for arguments, is offered from it to be copied; one that goes on with
# anything else is not offered cut short, so it ends at a closing mark, a sentence's end or the text's.
COMMAND = re.compile(
    r"!\s*(bash \.claude/scripts/[\w-]+\.sh(?: (?:[0-9a-f]{40}|\d+)\b)*)"
    r"(?=[`'\")](?![\w`'\"])|[.,;]?\s*(?:$|\n)|[.,;]\s)",
    re.ASCII)


def held_syncs(held):
    """The pull requests of the syncs `Runs._held` holds."""
    return {int(key[1:]) for key, (_, _, entry) in held.items()
            if entry.get("kind") == "sync" and re.fullmatch(r"#[1-9][0-9]*", key, re.ASCII)}


class Graph:
    def _held(self, path):
        """({issue key: (night's directory, group, record)} of the newest night that held each issue in a group, a sync
        by its pull request's number; {pull request: the issue the newest /deps night repairs or holds it under}; {issue
        key: `task_graph.seat_wait` of its last launch}; {issue key: {pull request a group of any night made for it:
        whether the group's record has it merged}})."""
        base, held, repairs, runner, made = path / "artifacts" / "dispatch", {}, {}, {}, {}
        for run in reversed(self._names(base)):
            path = base / run / "state.json"
            text = read_text(path)
            # Hundreds of nights are read at each poll and all but a few have ended, so what one held is kept.
            if self.nights.get(path, (None,))[0] is not text:
                state, found, waits, pulls = read_json(path), {}, [], {}
                groups = state.get("groups")
                entries = [(g, e) for g, e in groups.items() if isinstance(e, dict)] if isinstance(groups, dict) else []
                for gid, entry in sorted(entries, key=lambda each: str(each[1].get("launched") or "")):
                    keys = entry.get("keys") if isinstance(entry.get("keys"), list) else []
                    keys = [f"#{entry.get('pr')}"] if entry.get("kind") == "sync" else keys
                    found.update((key, (base / run, gid, entry)) for key in keys if isinstance(key, str))
                    waits += [(task_graph.seat_wait(entry), key) for key in keys if isinstance(key, str)]
                    for key in keys if entry.get("kind") != "sync" else ():
                        if isinstance(key, str):
                            pulls.setdefault(key, {}).update(self._made(base / run, gid, entry))
                # A record with no launch to tell of spends no wait.
                self.nights[path] = text, found, self._repairs(state), {key: wait for wait, key in sorted(waits) if wait[0]}, pulls
            held.update(self.nights[path][1])
            repairs.update(self.nights[path][2])
            runner.update(self.nights[path][3])
            for key, pulls in self.nights[path][4].items():
                known = made.setdefault(key, {})
                known.update((pr, merged or known.get(pr, False)) for pr, merged in pulls.items())
        return held, repairs, runner, made

    def _closed_since(self, name, key, since):
        """Whether GitHub, as last read, has the issue closed, by a reading made after `since`, when a night left it."""
        labels, at = self.unclosed.get(name, (None, None))
        return labels is not None and key[1:].isdecimal() and int(key[1:]) not in labels and launched_after(at, since)

    def _handed_closed(self, name, held):
        """The keys of the issues whose newest night handed them back and that were closed since. Their rows stay in the
        list until a night reads it, and wait for nobody."""
        return {key for key, (directory, gid, entry) in held.items()
                if entry.get("kind") != "sync" and self._ended(entry) == "handed-back"
                and not self._working(directory, gid, entry)
                and self._closed_since(
                    name,
                    key,
                    read_json(directory / f"{gid}.session.json").get("ended") or entry.get("launched"))}

    def _made(self, directory, gid, entry):
        """{pull request a group made: whether its record has it merged}; an executor's own file names one its night's
        record does not have yet."""
        pr = entry.get("pr") or read_json(directory / f"{gid}.json").get("pr")
        decisions = entry.get("decisions") if isinstance(entry.get("decisions"), list) else []
        merged = [MERGED_FROM.fullmatch(" ".join(line.split())) for line in decisions if isinstance(line, str)]
        return ({pr: self._ended(entry) in FINISHED} if type(pr) is int else {}) | {int(m[1]): True for m in merged if m}

    def _links(self, ids):
        """{task: {"url": its issue's, None for a sync, "pulls": its pull requests in the order they were opened, "now" on
        the one a group in work is on, "guard" on one whose merge-time guard runs or failed}} of each task of `ids` whose
        repository on GitHub is known. An address is made of that repository and a number alone, and a state is ""
        where neither GitHub nor a group's record tells it."""
        links = {}
        for key in ids:
            name, _, number = key.rpartition("#")
            slug, made, told, now, syncs = self.linked.get(name, (None, {}, {}, {}, ()))
            if slug is None or not re.fullmatch(r"[1-9][0-9]*", number, re.ASCII):
                continue
            number, home = int(number), f"https://github.com/{slug}"
            pulls = {number: False} if number in syncs else made.get(number, {})
            links[key] = {
                "url": None if number in syncs else f"{home}/issues/{number}",
                "pulls": [
                    {
                        "number": pr,
                        "url": f"{home}/pull/{pr}",
                        "title": told.get(pr, {}).get("title", ""),
                        "state": told[pr]["state"] if pr in told else "merged" if pulls[pr] else "",
                        **({"guard": {
                            "url": f"{home}/actions/runs/{guard['run']}",
                            **{name: guard[name] for name in ("state", "since", "usual")}}}
                           if (guard := told.get(pr, {}).get("guard")) else {}),
                        # The next part of a group's work has no pull request until it opens one.
                        **({"now": True} if now.get(number) == pr and told.get(pr, {}).get("state") not in (
                            "merged",
                            "closed")
                           else {})} for pr in sorted(pulls)]}
        return links

    def _link(self, path, slug, held, made, pulls, sync):
        """What `_links` makes one repository's links of: its place on GitHub, {issue: {pull request: whether a record has
        it merged}} by the groups' records and by GitHub, what GitHub tells of each, {issue: the pull request worked on
        now} and the syncs, the open one `sync` among them, whose number is their pull request's own."""
        # A guard takes minutes, so one read that long ago has ended since. It may be older than the reading it is in.
        told = {
            pr: {name: each[name] for name in each if name != "guard" or (age_of(each[name]["read"]) or 0) <= OLD}
            for pr, each in pulls.get("pulls", {}).items()}
        pulls, now, syncs = {}, {}, held_syncs(held) | ({sync.number} if sync else set())
        for key, each in made.items():
            if re.fullmatch(r"#[1-9][0-9]*", key, re.ASCII):
                pulls.setdefault(int(key[1:]), {}).update(each)
        for pr, each in told.items():
            for issue in each["issues"]:
                pulls.setdefault(issue, {}).setdefault(pr, False)
        for key, (directory, gid, entry) in held.items():
            if not re.fullmatch(r"#[1-9][0-9]*", key, re.ASCII) or not self._in_work(path, directory, gid, entry):
                continue
            file = self.transcript(path, directory, gid, entry)
            # A group that went on to another part has the last one's in its record, and its own in its transcript alone.
            pr = file and self.progress.of(file)["pr"] or entry.get("pr")
            if type(pr) is int:
                now[int(key[1:])] = pr
                pulls.setdefault(int(key[1:]), {}).setdefault(pr, False)
        return slug, pulls, told, now, syncs

    @staticmethod
    def _repairs(state):
        notes = state.get("deps") if isinstance(state.get("deps"), dict) else {}
        records = notes["repairs"].values() if isinstance(notes.get("repairs"), dict) else ()
        return {pr: record["issue"] for record in records if isinstance(record, dict)
                and type(record.get("issue")) is int and isinstance(record.get("prs"), list)
                for pr in record["prs"] if type(pr) is int}

    def _end(self, path, key, directory, gid, entry):
        alive, at = self._in_work(path, directory, gid, entry), self._at(path, directory, gid, entry)
        # A sync's record is on no other card, so its log is led to after its end too.
        log = (alive or entry.get("kind") == "sync") and self.transcript(path, directory, gid, entry) is not None
        # Only a merge can leave a task to the owner with no failure to say why.
        left = _held_why(read_json(directory / "state.json").get("groups") or {}, entry, int(key[1:])) \
            if entry.get("status") == "done" and re.fullmatch(r"#\d+", key) else None
        past = {"past": True} if (directory / "report.md").is_file() else {}
        failed, whole = self._ended(entry) in HANDED, {}
        if failed:
            # The night's record keeps a long reason cut, and the executor's own file whole.
            whole = read_json(directory / f"{gid}.json")
        owed = self._script(path, entry) if failed else ""
        asks = COMMAND.search(str(whole.get("reason") or entry.get("reason") or "")) if failed and not owed else None
        pr = entry.get("pr") or whole.get("pr")
        return task_graph.End(
            alive,
            failed,
            entry.get("status") in ("returned", "closed"),
            cut(str(entry.get("reason") or "")),
            task_graph.group_cell(entry, key),
            {"repo": path.name, "run": directory.name, "group": gid, **past} if log else None,
            str(self._ended(entry) or ""),
            _parts(entry.get("decisions")).get(key),
            cut(re.sub(r"^#\d+ left open: *", "", left or "")),
            read_json(directory / f"{gid}.session.json").get("ended") or entry.get("absorbed"),
            (path.name, directory.name, gid),
            pr if type(pr) is int and failed else None,
            owed or (f"! {asks[1]}" if asks else ""),
            task_graph.group_cell(entry, key, DEPENDS),
            at and at._asdict())

    @staticmethod
    def _script(path, entry):
        """The command for the script the hand-back of this group left for the owner, by the repository's record, which a
        corrected one replaces in; "" where it left none or a later launch has spent it."""
        record = read_json(path / HANDBACKS).get(entry.get("worktree"))
        if not isinstance(record, dict) or record.get("issues") != entry.get("issues"):
            return ""
        script = str(record.get("script"))
        return command(path / entry["worktree"] / script, record.get("sha256")) if HANDOFF_SCRIPT.fullmatch(script) else ""

    def _holds(self, path, tasks, runner):
        """What keeps each ready row of the list from starting: what the repository's newest night says, while it is
        open, and paths no text names, by the texts the newest night that kept any read."""
        base = path / "artifacts" / "dispatch"
        states = ((base / run, read_json(base / run / "state.json")) for run in self._names(base))
        # The conductor's answers and /deps have run directories of their own, which hold no group.
        night, state = next(((night, state) for night, state in states if "kind" not in state), (None, {}))
        if tasks is None:
            return {}
        found = {}
        bodies = next((base / run / "bodies" for run in self._names(base) if (base / run / "bodies").is_dir()), None)
        # Before the night's holds, which take the claims it reads.
        pathless = self._pathless(path, tasks, bodies) if bodies else {}
        if night and not (night / "report.md").is_file():
            found = task_graph.holds(
                tasks,
                state,
                lambda number: read_text(night / "bodies" / f"{number}.txt"),
                runner,
                lambda group, texts: self._claim(path, group, texts))
        for key, hold in pathless.items():
            # Under a red `main` a night records that alone for every row, one it could not start for its paths included.
            if key not in found or not found[key].waits or found[key].kind == "main":
                found[key] = hold
        return found

    def _claim(self, path, group, texts):
        """What the group claims by its `texts`, judged by its repository's own checkout: as `_pathless` read it, where it
        read the same texts, since each reading walks the checkout."""
        said, claim = self.claims.get(path, {}).get(group.id, (None, None))
        if claim and said == ([tuple(row.cells) for row in group.rows], texts):
            return claim
        with conduct_board.paths_of(path):
            return group_claim(group, texts)

    def _pathless(self, path, tasks, bodies):
        """{row key: Hold} of the groups whose texts under `bodies` name no path. One with a text missing there is left
        out: the next wake reads it. Which words are directories is read from the repository's own checkout, a walk of
        it, so one walk serves every group, and what a group's texts said is kept while they are the same."""
        waiting, found, kept, judged = {}, {}, self.claims.get(path, {}), {}
        for row in tasks.remaining:
            waiting.setdefault(row.group, []).append(row)
        for gid, rows in waiting.items():
            texts = {row.number: read_text(bodies / f"{row.number}.txt") for row in rows if row.number is not None}
            said = [tuple(row.cells) for row in rows], texts
            if texts and all(texts.values()):
                judged[gid] = kept[gid] if gid in kept and kept[gid][0] == said else (said, None)
        if any(claim is None for _, claim in judged.values()):
            with conduct_board.paths_of(path):
                for gid, (said, claim) in judged.items():
                    if claim is None:
                        group = Group(gid, waiting[gid][0].wave, tuple(waiting[gid]), "")
                        judged[gid] = said, group_claim(group, said[1])
        self.claims[path] = judged
        for gid, (_, claim) in judged.items():
            if claim.unknown:
                hold = task_graph.held_for(task_graph.UNKNOWN_HOLD)
                found.update((row.key, hold) for row in waiting[gid])
        return found

    def _sync(self, path, pull, held):
        """The open sync `pull` as the graph takes it, None once a night has landed it."""
        if not pull:
            return None
        sync = task_graph.Sync(pull["number"], pull["commit"], pull.get("behind"))
        if f"#{sync.number}" not in held:
            return sync
        directory, gid, entry = held[f"#{sync.number}"]
        sync.status = str(self._ended(entry) or "")
        if sync.status in FINISHED:
            return None
        if sync.status == "handed-back":
            reason = read_json(directory / f"{gid}.json").get("reason") or entry.get("reason") or ""
            sync.issues = [issue for issue in self._held_over(path, entry, str(reason))
                           if task_graph.ISSUE.fullmatch(issue)]
            hold = entry.get("held") if isinstance(entry.get("held"), dict) else {}
            sync.replaced = hold.get("until") == "superseded" and bool(sync.issues or open_hold(entry))
            if open_hold(entry) == "closed":
                sync.status = ""
        elif sync.status in (*ACTIVE, "merged-claimed") and (directory / "report.md").is_file():
            # Its night closed without reading how it ended or whether it merged, so nobody runs it.
            sync.status = ""
        return sync

    def _survey(self):
        """{repository: what the open conductor run's last survey holds of it}, empty with no open run or no survey."""
        base = self.root / "artifacts" / "conduct"
        run, found = read_text(base / "open").strip(), {}
        for name, read in (read_json(base / run / "survey.json") if RUN_NAME.fullmatch(run) else {}).items():
            if isinstance(read, dict) and isinstance(read.get("issues"), list) and isinstance(read.get("updated"), dict):
                issues = [i for i in read["issues"] if isinstance(i, dict) and type(i.get("number")) is int]
                found[name] = {**read, "issues": issues}
        return found

    def _left_sync(self, path, held):
        """The newest night's last sync as GitHub would name it, where that night left it for a person: for a reading that
        asks GitHub nothing."""
        base = path / "artifacts" / "dispatch"
        night = next(
            (base / run for run in self._names(base) if "kind" not in read_json(base / run / "state.json")),
            None)
        numbers = [int(key[1:]) for key, (directory, _, entry) in held.items() if entry.get("kind") == "sync"
                   and directory == night and re.fullmatch(r"#\d+", key) and self._ended(entry) in HANDED
                   # Its pull request is closed, so the next sync brings what it did.
                   and not str(entry.get("reason") or "").startswith("closed unmerged")]
        return {"number": max(numbers), "commit": ""} if numbers else None

    @staticmethod
    def _mended(tasks, read, gone):
        """Whether each task that says `main` is red, one at least, is among the `gone`, whose rows the graph is not given:
        what the open night's last wake held for the red waits for nothing."""
        said = {row.key: task_graph.titled(row.cells[task_graph.TASK_AT[row.section]]) for row in _rows(tasks)}
        said.update((f"#{issue['number']}", str(issue.get("title") or "")) for issue in read.get("issues", ()))
        red = {key for key, title in said.items() if task_graph.RED.fullmatch(title)}
        return bool(red) and red <= gone

    def graph(self):
        """Every repository's open tasks, for the page's second view."""
        with BOARD:
            return self._graph()

    def _graph(self):
        survey, questions, turned, repos, read_at = self._survey(), self._asked(), self._turned(), [], {}
        kept = self._kept()
        linked = {}
        for name, path in self.repos().items():
            config, read = read_json(path / ".harness" / "config.json"), survey.get(name, {})
            held, repairs, runner, made = self._held(path)
            slug, file = config.get("repo"), path.parent / str(config.get("task_list"))
            slug = slug if isinstance(slug, str) and SLUG.fullmatch(slug) else None
            pulls, unread = self.pulls.of(self.root, path, slug) if slug else ({}, "")
            read_at[name] = pulls.get("at")
            age = age_of(read_at[name])
            # A reading that failed is tried again, and until the last good one is old its numbers stand and nothing is said.
            unread = "" if age is not None and age <= OLD else unread
            today = pulls.get("today")
            sync = self._sync(path, self._left_sync(path, held) if self.pulls is Unasked else pulls.get("sync"), held)
            linked[name] = self._link(path, slug, held, made, pulls, sync)
            self.unclosed[name] = pulls.get("labels"), read_at[name]
            gone, tasks = self._handed_closed(name, held), self._tasks(path)
            mended = tasks and gone and self._mended(tasks, read, gone)
            if tasks and gone:
                tasks = dataclasses.replace(
                    tasks,
                    **{
                        section: [row for row in getattr(tasks, section) if row.key not in gone]
                        for section in ("in_progress", "remaining")})
            holds = self._holds(path, tasks, runner)
            if mended:
                holds = {key: hold for key, hold in holds.items() if hold.kind != "main"}
            said = {f"#{issue['number']}": issue["number"] for issue in read.get("issues", ())}
            # A row's work can land after the survey that still calls its issue open.
            finished = {number for key, number in said.items() if key in gone or key in held
                        and self._ended(held[key][2]) in (*FINISHED, "merged-claimed")
                        and launched_after(
                            read_json(held[key][0] / f"{held[key][1]}.session.json").get("ended"),
                            read.get("read"))}
            shown = said.keys() | {row.key for row in _rows(tasks)} if tasks else set()
            shown |= {f"#{sync.number}"} if sync else set()
            working = {key for key in {f"#{issue}" for issue in repairs.values()} if key in held
                       and self._in_work(path, *held[key])}
            bumps = [{
                **bump,
                "url": f"https://github.com/{slug}/pull/{bump['number']}",
                "issue": repairs.get(bump["number"]),
                "work": f"#{repairs.get(bump['number'])}" in working}
                     for bump in pulls.get("bumps", ())]
            asked = {number: self._answers(each, held[f"#{number}"][2] if f"#{number}" in held else {})
                     for (repo, number), each in questions.items() if repo == name}
            self._strangers(name, read, kept, asked, held)
            self.answered[name] = {f"#{number}": (each.answered or each.refused, each.holds)
                                   for number, each in asked.items() if each.answered or each.refused}
            try:
                fresh = os.stat(file).st_mtime_ns == read.get("listed")
            except OSError:
                fresh = False
            repos.append(task_graph.Repo(
                name,
                slug,
                tasks,
                read,
                fresh,
                frozenset(finished),
                {key: self._end(path, key, *held[key]) for key in shown if key in held},
                holds,
                sync,
                bumps,
                unread,
                asked,
                frozenset(pulls.get("approved", ())),
                # The last reading may be of the day before.
                today if today and today["day"] == date.today().isoformat() else None,
                self._now(name, path),
                turned.get(name, {}),
                pulls.get("labels", {})))
        asked = self._questions()
        graph, scope = task_graph.build(repos, date.today(), asked), self._scope() or ()
        starts = self._starts()
        self._undecided(graph, {repo.name: repo for repo in repos}, scope)
        self._answerable(graph["yours"], asked)
        for repo in graph["repos"]:
            repo.update(asked=read_at[repo["name"]], outside=repo["name"] not in scope, start=starts.get(repo["name"]))
        self._reran(graph, {repo.name: repo for repo in repos})
        self.linked = linked
        graph["links"] = self._links({node["id"] for node in graph["nodes"]} | asked_of(graph["yours"]))
        return graph

    def _reran(self, graph, repos):
        """Tell of each hand-back that waits for the conductor, and whose pull request it had the checks of run again since,
        that they go, `rerun`, which is an answer while they do; and count its wait from their end once they ended. Where
        GitHub does not say, it counts from the rerun, so that no silence hides one nobody looks at."""
        records, nodes = self._rerun_records(), {node["id"]: node for node in graph["nodes"]}
        # The issues of one group are handed back over one pull request, asked about once.
        read = functools.cache(lambda name, asked: self.reruns.of(self.root, self.repos()[name], asked))
        for each in graph["yours"]["conductor"] if records else ():
            repo, node = repos[each["repo"]], nodes[f"{each['repo']}#{each['number']}"]
            end = repo.ends.get(f"#{each['number']}")
            made = [record for record in records if end and end.pr and (record.get("repo"), record.get("pr")) == (
                repo.name,
                end.pr)
                    and launched_after(record.get("at"), end.at)]
            if not made or not repo.slug:
                continue
            last = functools.reduce(lambda a, b: b if launched_after(b["at"], a["at"]) else a, made)
            found, why = read(repo.name, (repo.slug, tuple((run["id"], run.get("attempt", 0)) for run in last["runs"])))
            if found and not why and not found["ended"]:
                told = {"late": False, "rerun": {"try": last.get("try"), "of": TRIES}}
            else:
                since = found.get("ended") or last["at"]
                minutes = task_graph._late(since, datetime.now(timezone.utc))
                told = {"since": since, "late": minutes >= task_graph.LATE.total_seconds() / 60}
                each["minutes"] = minutes
            node.update(told)
            each.update(told)

    def _rerun_records(self):
        """What the open conductor run had run again, but a try that no run is known to have begun of."""
        base = self.root / "artifacts" / "conduct"
        run = read_text(base / "open").strip()
        return [record for record in (read_json(base / run / RERUNS, list) if RUN_NAME.fullmatch(run) else ())
                if isinstance(record, dict) and isinstance(record.get("runs"), list) and record["runs"]]
