"""What the runs live on: the limits, the minutes, the runners, the laptop, and how fresh each reading is."""

import time
from datetime import datetime, timezone

import conduct_board
import gh_limit
from dispatch_board import Refusal
from dispatch_run import _parse_stamp
from harness_sync import weekly_limit
from viewer.read_pulls import unasked
from viewer.shared import BOARD, OLD, SURVEY_OLD, age_of, count, cut, read_json

# After how many seconds the minutes and the runners are old. The conductor reads them as it wakes, which in a quiet hour is
# seldom, and a reading by the viewer would spend GitHub's hourly limit on what changes little.
MINUTES_OLD = 2 * 60 * 60
# For how many seconds one answer about the executors is used again: it reads every task list of the run, in about half a
# second, and the page asks every five.
POOL_KEPT = 15


def source(name, at=None, wrong="", old=None, note=""):
    """One of what the page is read from, as its sign lists them: `at`, when it was read, None for what is read anew for each
    answer; `wrong`, why it is not read or that it is `old` seconds old, "" where all is well; and a `note` that is no fault."""
    age = age_of(at)
    at = None if age is None else at
    if old and not wrong:
        wrong = "ещё не прочитано" if age is None else "давно не читалось" if age > old else ""
    return {"name": name, "at": at, "wrong": wrong, "note": note}


def api_limit():
    """GitHub's hourly limit as one of `weekly_limit.limits`, which the page shows beside them; none with no reading."""
    window = gh_limit.worst()
    if window is None:
        return []
    now, start = time.time(), window.reset - gh_limit.HOUR
    # A refusal that named no reset is noted under this name, with a time the harness only guessed.
    if window == gh_limit.reading().get("unknown"):
        level, lasts = "bad", (
            f"GitHub отказал и не сказал, когда сбросит лимит, следующая попытка в {gh_limit.clock(window.reset)}")
    else:
        # Past `HELD` only a merge's reads go on. Within a window's first ten minutes there is no pace to go by.
        pace = window.share / (window.at - start) if window.at - start >= 600 and window.share else 0
        ends = window.at if window.share >= gh_limit.HELD else (
            window.at + (gh_limit.HELD - window.share) / pace if pace else None)
        level, lasts = weekly_limit.pause(ends, window.reset, now)
    most = ", ".join(f"{who} {count}" for who, count in gh_limit.askers()[:3])
    detail = lasts + (f", больше всех спрашивали: {most}" if most else "")
    return [{
        "level": level,
        "name": "GitHub за час",
        "left": max(0, 100 - window.share),
        "detail": detail,
        "even": None if level == "bad" else weekly_limit.even(start, window.reset, window.at),
        "text": f"{weekly_limit.SIGNS[level]} GitHub за час: использовано {window.share} %, {detail}",
        "at": datetime.fromtimestamp(window.at, timezone.utc).isoformat()}]


# What the question says that `conduct_run.py` asks where a night ended on such a limit. Its step waits for the answer alone.
RESET_UNKNOWN = "whose reset is not known"


def standing(limits, nights, conducts, now=None):
    """`limits` with the first red where an open run stands and does not go on by itself: an account refused, a reset no
    one knows, or one that passed over `weekly_limit.STALE` ago with its night still waiting."""
    now, why = time.time() if now is None else now, []
    waits = [(f"{night['repo']} {group['id']}", group["status"], group.get("resets_at"))
             for night in nights if night["open"] for group in night["groups"]
             if group["status"] in ("account", "window", "week")]
    waits += [(step["id"], step["kind"], step["cond"].get("until")) for run in conducts if run["open"]
              for step in run["steps"] if step["status"] == "running" and isinstance(step["cond"], dict)
              and step["cond"].get("type") == "limit-reset"]
    why += [f"лимит или отказ аккаунту, время сброса неизвестно: продолжение ждёт ответа на {asked['id']}"
            for run in conducts if run["open"] for asked in run["questions"]
            if asked["answer"] is None and RESET_UNKNOWN in str(asked["text"])]
    for who, status, until in waits:
        reset = _parse_stamp(until)
        if status == "account":
            why.append(f"аккаунту отказано, {who} сама не продолжит: нужен новый вход")
        elif reset is None:
            why.append(f"время сброса неизвестно, {who} сама не продолжит")
        elif now - reset.timestamp() > weekly_limit.STALE:
            why.append(f"сброс {weekly_limit._clock(reset.timestamp())} прошёл, а {who} всё ещё стоит")
    if not why:
        return limits
    first, *rest = limits
    detail = "; ".join([*why, first["detail"]])
    return [
        {**first, "level": "bad", "detail": detail, "text": f"{weekly_limit.SIGNS['bad']} {first['name']}: {detail}"},
        *rest]


class Resources:
    @staticmethod
    def _minutes(directory):
        """What the page shows of the run's last reading of the Actions minutes and of each private target's runner, None
        before the first. The runner of a repository on pause is there only while something runs on it."""
        read = read_json(directory / "minutes.json")
        if not read:
            return None
        runners = read.get("runners") if isinstance(read.get("runners"), dict) else {}
        try:
            paused = conduct_board.paused(conduct_board.plan(directory))
        except (Refusal, LookupError, TypeError, AttributeError):
            paused = {}
        resting = {repo: repo.rpartition("/")[2] in paused for repo in runners}
        return {
            **{key: read.get(key) for key in ("at", "left", "included", "reserve", "bound", "ends", "advice", "why")},
            "runners": [{"name": repo.rpartition("/")[2], "paused": resting[repo], "why": q["why"]} if "why" in q else
                        {
                            "name": repo.rpartition("/")[2],
                            "paused": resting[repo],
                            "running": count(q.get("running")),
                            "queued": count(q.get("queued")),
                            **{key: q[key] if isinstance(q.get(key), (int, float)) else None for key in ("wait", "busy")}}
                        for repo, q in runners.items() if isinstance(q, dict) and (not resting[repo] or count(q.get("running")))]}

    @staticmethod
    def _machine(directory):
        """The machine's last reading by itself, or `why` there is none."""
        state = read_json(directory / "state.json")
        try:
            return conduct_board.machine_facts(state) if state else {"why": "state.json не читается"}
        except (LookupError, TypeError):
            return {"why": "запись в state.json не того вида"}

    def _pool(self, directory):
        """`conduct_board.pool_facts` of the open run, which `status` goes by, or `why` it cannot be told: a file met
        half-written, or a run begun by an older board, loses the executors' row alone and leaves the machine's."""
        with BOARD:
            at, facts = self.pooled.get(directory, (None, None))
            if at is not None and time.monotonic() - at < POOL_KEPT:
                return facts
            own, conduct_board.ROOT = conduct_board.ROOT, self.root
            try:
                facts = conduct_board.pool_facts(directory)
                for why in (why for part in facts["idle"] for why in part["why"] if why["kind"] == conduct_board.LIMITED):
                    why["text"] = unasked() or why["text"]
            except (Refusal, OSError, LookupError, TypeError, ValueError, AttributeError) as error:
                facts = {"why": f"{type(error).__name__}: {cut(str(error))}", "machine": self._machine(directory)}
            finally:
                conduct_board.ROOT = own
            self.pooled = {directory: (time.monotonic(), facts)}
            return facts

    def _sources(self, repos, run, limits):
        """Every `source` of the page: each repository's list, pull requests and place in the conductor's survey, then the
        resources."""
        found, scope = [], self._scope()
        for repo in repos:
            name, inside = repo["name"], scope is not None and repo["name"] in scope
            # One the open run does not hold may have no list at all.
            if inside or scope is None or not repo["error"]:
                found.append(source(f"{name}: список задач", wrong="не читается" if repo["error"] else ""))
            found.append(source(f"{name}: GitHub", repo["asked"], repo["unread"], OLD))
            if inside and repo["start"] and repo["start"]["place"] == "held":
                # No night there needs its survey fresh until the pause ends, so its age is no fault.
                read = conduct_board.moment(repo["read"])
                found.append(source(
                    f"{name}: обзор оркестратора",
                    note="на паузе" + (f", прочитано {read:%d.%m %H:%M}" if read else "")))
            elif inside:
                found.append(source(f"{name}: обзор оркестратора", repo["read"], old=SURVEY_OLD))
            else:
                found.append(source(
                    f"{name}: обзор оркестратора",
                    repo["read"],
                    note="" if repo["read"] else
                    "вне открытого запуска: задачи, которых нет в списке, не показаны"))
        found += [source(name, wrong="репозитория нет в списке") for name in sorted((scope or set()) - self.repos().keys())]
        try:
            read = {weekly_limit.WINDOWS[key][0]: datetime.fromtimestamp(each["at"], timezone.utc).isoformat()
                    for key, each in weekly_limit._newest(self.root, time.time())[0].items()}
        except weekly_limit.NoReading:
            read = {}
        found += [source(
            f"Claude: {each['name']}",
            read.get(each["name"]),
            each["detail"] if each["left"] is None else "",
            weekly_limit.STALE) for each in limits]
        minutes, pool = (run or {}).get("minutes"), (run or {}).get("pool")
        if minutes:
            found.append(source(
                "Минуты GitHub",
                minutes["at"],
                "" if minutes["left"] is not None else
                str(minutes["why"] or "остаток неизвестен"),
                MINUTES_OLD))
            found += [source(f"Раннер {each['name']}", minutes["at"], str(each.get("why") or ""), MINUTES_OLD) for each in minutes["runners"]]
        if pool:
            found += [
                source("Агенты", wrong=str(pool.get("why") or "")),
                source(
                    "Ноутбук",
                    (pool.get("machine") or {}).get("at"),
                    str((pool.get("machine") or {}).get("why") or ""),
                    OLD)]
        return found
