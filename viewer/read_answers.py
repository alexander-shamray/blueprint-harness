"""What waits for the owner, and the answers the page takes for the conductor's inbox."""

import re
from collections import Counter
from datetime import date, datetime, timezone

import conduct_board
from conduct_board import later as launched_after
from dispatch_board import Refusal
from dispatch_run import RUN_NAME
from viewer import task_graph
from viewer.shared import command, read_json, read_text

ANSWER_LIMIT = conduct_board.issue_decisions.PART_LIMIT
# How what waits for the owner opens where a hand-back alone says what for.
HANDED_BACK = f"Ночь {task_graph.HANDED_AS['handed-back']}: "


class NotTaken(Exception):
    """An answer the page sent is not taken: the status of the reply, and why, in words for the page."""

    def __init__(self, status, why):
        super().__init__(why)
        self.status = status


class Answers:
    def _questions(self):
        """{id: what the page shows of it} of the open conductor run's questions that have no answer yet."""
        base, found, blocks = self.root / "artifacts" / "conduct", {}, Counter()
        run = read_text(base / "open").strip()
        if not RUN_NAME.fullmatch(run):
            return {}
        for step in read_json(base / run / "plan.json", list):
            if isinstance(step, dict) and step.get("status") == "pending" and isinstance(step.get("blocked_by"), list):
                blocks.update(each for each in step["blocked_by"] if isinstance(each, str))
        for qid, asked in read_json(base / run / "questions.json").items():
            if not isinstance(asked, dict) or asked.get("answered") is not None:
                continue
            stood = re.fullmatch(r"([\w.-]+)#(\d+)@.*", str(asked.get("stood") or ""))
            # The conductor's own script is named from the main checkout, and a night's in full.
            owed = command(self.root / str(asked.get("script")), asked.get("sha256")) if asked.get("kind") == "script" else ""
            found[qid] = {
                "kind": asked.get("kind"),
                "text": asked.get("prompt") or asked.get("text") or "",
                "repo": stood[1] if stood else asked.get("repo"),
                "issue": asked.get("issue"),
                "pr": int(stood[2]) if stood else asked.get("pr"),
                "since": asked.get("asked") or asked.get("added"),
                "command": owed,
                "steps": blocks[qid],
                "until": str(asked.get("until") or ""),
                "card": asked.get("card") if isinstance(asked.get("card"), dict) else {}}
        return found

    def _opened(self):
        """The directory of the open conductor run, or None."""
        base = self.root / "artifacts" / "conduct"
        run = read_text(base / "open").strip()
        return base / run if RUN_NAME.fullmatch(run) and (base / run / "state.json").is_file() else None

    @staticmethod
    def _undecided(graph, repos, scope):
        """Give the conductor each group a night handed back that nobody was asked about yet, in the repositories of its
        `scope`: it settles that or asks the owner, whose it is from then on. One that owes the owner a command or is
        theirs by its label is theirs unasked."""
        yours, nodes = graph["yours"], {node["id"]: node for node in graph["nodes"]}
        shown, kept = {repo["name"]: repo for repo in graph["repos"]}, []
        for item in yours["now"]:
            node, repo = nodes.get(item["id"]), repos.get(item["repo"])
            end = repo.ends.get(f"#{node['number']}") if node and repo else None
            # The item may stand for others of its group, and one of those may carry the label.
            labels = set()
            for key in ("#" + task["id"].rpartition("#")[2] for task in item["tasks"]) if end else ():
                labels.update(repo.labels.get(int(key[1:]), ()))
                labels.update(re.split(r"\s*,\s*", repo.ends[key].labels) if key in repo.ends else ())
            if (item["repo"] not in scope or not end or end.how != "handed-back" or not item["what"].startswith(HANDED_BACK)
                    or item["question"] or item["command"] or item["by_hand"]
                    or labels & task_graph.OWNERS_LABELS.keys()):
                kept.append(item)
                continue
            minutes = task_graph._late(item["since"], datetime.now(timezone.utc))
            late = minutes is not None and minutes >= task_graph.LATE.total_seconds() / 60
            yours["conductor"].append(
                {"repo": item["repo"], "number": node["number"], "why": end.reason, "minutes": minutes, "late": late})
            counts, summary = shown[item["repo"]]["counts"], shown[item["repo"]]["summary"]
            counts.update({node["state"]: -1, "waits": 1})
            shown[item["repo"]]["counts"] = +counts
            parts = {part: [each for each in ids if each != node["id"]] for part, ids in summary["parts"].items()}
            parts["conductor"] = [*parts.get("conductor", ()), node["id"]]
            summary["parts"] = task_graph._most_first({part: ids for part, ids in parts.items() if ids})
            node.update(
                state="waits",
                part="conductor",
                why=f"{task_graph.AT_CONDUCTOR}: {task_graph.ended(end.reason)}",
                reason="",
                last=task_graph.last(end, False),
                since=item["since"],
                late=late)
        yours["now"] = kept

    @staticmethod
    def _inbox(directory):
        try:
            return conduct_board.inbox(directory)
        except (Refusal, OSError, LookupError, TypeError, AttributeError):
            return {}

    def _answerable(self, yours, questions):
        """Give each item of what waits for the owner its `reply`, how the page is to take an answer to it, put an item
        the owner put off among the days to come, and say of the run what the page needs for its cards."""
        directory, today = self._opened(), date.today().isoformat()
        inbox, scope = self._inbox(directory) if directory else {}, (self._scope() or ()) if directory else ()
        for item in [*yours["now"], *yours["dated"]]:
            asked = questions.get(item["question"], {})
            if asked.get("until", "") > today:
                item["day"] = asked["until"]
            issue = conduct_board.ISSUE.fullmatch(item["id"])
            closed = ("approve" if asked and asked["kind"] != "answer" or item["command"] else "run" if not directory else
                      "" if asked else "hand" if item["by_hand"] else "" if issue and issue["repo"] in scope else "scope")
            to = item["question"] or item["id"]
            # An answer sent before the issue had its question is that question's.
            about = f"{asked.get('repo')}#{asked.get('issue')}"
            sent = next(
                (inbox[key] for key in (to, about) if key in inbox and (key == to or inbox[key]["state"] in (
                    "sent",
                    "refused"))),
                {})
            item["reply"] = {
                "to": to,
                "issue": about if asked else to,
                "closed": closed,
                "card": asked.get("card") or {},
                **{name: sent.get(name) or "" for name in ("state", "text", "until", "refused", "recorded")}}
        put_off = [item for item in yours["now"] if item["day"]]
        yours["now"] = [item for item in yours["now"] if not item["day"]]
        yours["dated"] = sorted([*yours["dated"], *put_off], key=lambda each: (each["day"], -each["holds"], each["id"]))
        given = self._given(directory, inbox) if directory else {}
        yours["desk"] = directory and {
            "run": directory.name,
            "limit": ANSWER_LIMIT,
            "conductor": self._conducted(directory),
            "given": {key: how for key, (how, _) in given.items()},
            "recorded": {key: at for key, (_, at) in given.items()}}

    @staticmethod
    def _conducted(directory):
        """Whether the session that holds the run is alive, to take an answer."""
        lock = read_json(directory / "lock.json")
        return conduct_board.conduct_watch.alive(lock.get("pid"), lock.get("started"))

    @staticmethod
    def _given(directory, inbox):
        """{what was asked, a question or its issue: (`viewer` or `elsewhere`, by where its newest answer came from; when
        that was recorded)}."""
        found = {}
        for qid, asked in read_json(directory / "questions.json").items():
            if not isinstance(asked, dict) or not isinstance(asked.get("answered"), str) or asked.get("withdrawn"):
                continue
            for key in (qid, f"{asked.get('repo')}#{asked.get('issue')}"):
                if key not in found or launched_after(asked["answered"], found[key][1]):
                    found[key] = "viewer" if asked.get("by") == "viewer" else "elsewhere", asked["answered"]
        # One put off here may have been answered elsewhere since, and where it was answered is what counts.
        return {key: ("viewer", each["recorded"]) for key, each in inbox.items() if each["state"] == "recorded"} | found

    def answer(self, given):
        """Put the owner's answer to one thing that waits for them into the run's inbox, where the conductor finds it, or
        say why it is not taken. Nothing else of the run is written."""
        if not isinstance(given, dict) or not all(isinstance(given.get(name), str) for name in (
            "run",
            "to",
            "text",
            "until")):
            raise NotTaken(400, "ответ не той формы")
        text = " ".join("".join(c if c.isprintable() else " " for c in given["text"]).split())
        to, until = given["to"], given["until"]
        if len(text) > ANSWER_LIMIT:
            raise NotTaken(400, f"ответ длиннее {ANSWER_LIMIT} знаков")
        if until:
            try:
                ahead = date.fromisoformat(until) > date.today() and date.fromisoformat(until).isoformat() == until
            except ValueError:
                ahead = False
            if not ahead:
                raise NotTaken(400, "отложить можно только до дня, который ещё не наступил")
        if not text and not until:
            raise NotTaken(400, "ответ пуст")
        with self.answering:
            directory = self._opened()
            if directory is None or directory.name != given["run"]:
                raise NotTaken(409, "этот запуск уже закрыт: обновите страницу")
            asked = read_json(directory / "questions.json").get(to)
            if isinstance(asked, dict) and asked.get("answered") is not None:
                raise NotTaken(409, "на этот вопрос уже ответили")
            yours = self.graph()["yours"]
            item = next((each for each in (*yours["now"], *yours["dated"]) if each["reply"]["to"] == to), None)
            if item is None:
                raise NotTaken(409, "это больше не ждёт вашего ответа")
            if item["reply"]["closed"]:
                raise NotTaken(
                    409,
                    "одобрение даётся только в запросе Claude Code" if item["reply"]["closed"] == "approve"
                    else "на это здесь не отвечают")
            if item["reply"]["state"] == "sent":
                raise NotTaken(409, "ответ на это уже отправлен и ждёт оркестратора")
            place = directory / conduct_board.INBOX
            try:
                place.mkdir(exist_ok=True)
                conduct_board.save(place, f"{to}.json", {"text": text, "until": until, "at": conduct_board.stamp()})
            except (Refusal, OSError) as error:
                raise NotTaken(500, f"ответ не записан: {error}") from None
        return {"to": to, "state": "sent"}

    def _turned(self):
        """{repository: {issue: when it last became the owner's}} by the news of the open conductor run."""
        base, found = self.root / "artifacts" / "conduct", {}
        run = read_text(base / "open").strip()
        for record in read_json(base / run / "news.json", list) if RUN_NAME.fullmatch(run) else ():
            repo, _, number = str(record.get("issue") if isinstance(record, dict) else "").rpartition("#")
            if not number.isdecimal():
                continue
            if record.get("class") == "owner":
                found.setdefault(repo, {}).setdefault(int(number), record.get("at"))
            else:
                found.get(repo, {}).pop(int(number), None)
        return found

    def _asked(self):
        """{(repository, issue): its questions in the open conductor run, as (id, record), in the order asked}."""
        base, found = self.root / "artifacts" / "conduct", {}
        run = read_text(base / "open").strip()
        for qid, asked in (read_json(base / run / "questions.json") if RUN_NAME.fullmatch(run) else {}).items():
            if isinstance(asked, dict) and type(asked.get("issue")) is int:
                found.setdefault((asked.get("repo"), asked["issue"]), []).append((qid, asked))
        return found

    def _kept(self):
        """{(repository, issue): the newest answer kept to it in any conductor run}, one of a closed run under the day it
        was given, since a question's id says nothing outside its run."""
        base = self.root / "artifacts" / "conduct"
        run = read_text(base / "open").strip()
        found = conduct_board.kept_answers(
            {q: {**asked, "run": path.parent.name} for q, asked in read_json(path).items() if isinstance(asked, dict)}
            for path in sorted(base.glob("*/questions.json")))
        for each in found.values():
            at = task_graph._time(each["answered"])
            if each["run"] != run and at:
                each["id"] = f"{at.astimezone():%d.%m.%Y}"
        return found

    def _strangers(self, name, read, kept, asked):
        """Leave each issue of `read` that a stranger opened the answer that settles it still, whichever run kept it, and
        no other: no night takes such a one, so its answer is spent by what is new there and by no night's end."""
        for issue in filter(conduct_board.is_stranger, read.get("issues", ())):
            number, newest = issue["number"], kept.get((name, issue["number"]))
            if number in asked and asked[number].open:
                continue
            if conduct_board.answer_stands(issue, read.get("read"), newest):
                asked[number] = self._answers([(newest["id"], newest)], {})
            elif number in asked:
                asked[number].answered = asked[number].holds = ""

    @staticmethod
    def _answers(questions, entry):
        """An issue's `_asked` as the graph takes it, by the record `entry` of the newest group that held the issue: an
        answer its executor launched after, or that was on the issue as the group ended, is spent, as a night judges."""
        waiting = [(qid, str(asked.get("text") or "")) for qid, asked in questions if asked.get("answered") is None]
        # One withdrawn has nobody's answer.
        given = [(qid, asked) for qid, asked in questions
                 if isinstance(asked.get("answered"), str) and not asked.get("withdrawn")]
        found = task_graph.Asked(waiting[-1] if waiting else None)
        newest = given[0] if given else None
        for each in given[1:]:
            newest = newest if launched_after(newest[1]["answered"], each[1]["answered"]) else each
        if newest is None:
            return found
        (qid, asked), said = newest, str(newest[1].get("answer") or "")
        decided = entry.get("decided") if isinstance(entry.get("decided"), dict) else {}
        known = decided.get(f"{asked['issue']}")
        spent = (entry.get("launched") and not launched_after(asked["answered"], entry["launched"])
                 or asked.get("kind") == "answer" and isinstance(known, list)
                 and any(str(line).endswith(f": Q: {asked.get('text')} A: {said}") for line in known))
        # A merge or a script answered `no` frees nothing.
        if not spent and (asked.get("kind") == "answer" or said != "no"):
            found.answered, found.holds = qid, said if asked.get("holds") else ""
            found.merge = asked.get("kind") == "merge"
        elif not spent:
            found.refused = qid
        return found
