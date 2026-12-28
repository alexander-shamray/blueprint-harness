"""How much of the subscription's limits is left, for the viewer's panel and `conduct_board.py status`: `limits` opens
the file the owner's status line writes, the settings and a history of its own, never a credentials file or a service.
Every open session writes that file, an idle one what it was told hours ago under the present time. Use only grows in a
window, so its lowest percent is the newest, but for an early reset of it: `_newer` tells the two apart for all here.
"""

import contextlib
import json
import math
import threading
import time
from datetime import datetime
from pathlib import Path

from dispatch_board import Refusal, _write

# The key of .harness/conduct.json that names the reading's file, and the file without it.
KEY, FILE = "usage_file", "~/.claude/usage-latest.json"
HISTORY = Path("artifacts") / "viewer" / "usage-history.json"
MINUTE, HOUR, DAY = 60, 3600, 86400
# The status line runs only in an interactive session, so a reading older than this says its age.
STALE = 15 * MINUTE
# The history takes a reading an hour and keeps two weeks; the pace is the last day's, once that day holds six hours.
EVERY, KEPT, PACE, ENOUGH = HOUR, 14 * DAY, DAY, 6 * HOUR
# A night that meets a limit waits for its reset and goes on by itself, so a pause up to this long loses little.
SHORT = 6 * HOUR
# Below this percent used a window is `ok` whatever its pace says: early in it the average rests on a few hours, and the
# forecast swings by days. The forecast is then told only once the readings since the reset span a day.
WARNED = 70
# Two answers of one session that come out of order differ by a point or so; an early reset gives back more.
RISE = 5
WINDOWS = {"seven_day": ("неделя", 7 * DAY), "five_hour": ("5 часов", 5 * HOUR)}
WEEK = "seven_day"
SIGNS = {"ok": "✓", "pause": "‖", "wait": "⚠", "bad": "✗", "dim": "?"}
# `record` holds it over `_newest`, which takes it too.
LOCK = threading.RLock()
READ = {}


class NoReading(Exception):
    """Why there is no reading, in words for the owner."""


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _text(path):
    """A file's text, opened again only once it has changed: the page asks every five seconds, and on Windows a reader
    holding the status line's file refuses its replacement."""
    stat = path.stat()
    version = stat.st_mtime_ns, stat.st_size
    if READ.get(path, (None,))[0] != version:
        READ[path] = version, path.read_text(encoding="utf-8")
    return READ[path][1]


def _source(root):
    try:
        named = json.loads(_text(Path(root) / ".harness" / "conduct.json")).get(KEY)
    except (OSError, ValueError, RecursionError, AttributeError):
        named = None
    return named if isinstance(named, str) and named else FILE


def _reading(name, now):
    """(when it was taken, the session that wrote it or None, {window: (percent left, its reset)}) of the file `name`."""
    try:
        value = json.loads(_text(Path(name).expanduser()))
    except FileNotFoundError:
        raise NoReading(f"файла {name} нет") from None
    except (OSError, RuntimeError):
        raise NoReading(f"файл {name} не читается") from None
    except (ValueError, RecursionError):
        raise NoReading(f"файл {name} записан не целиком или повреждён") from None
    try:
        at, windows = datetime.fromisoformat(value["at"]).timestamp(), value["windows"]
        found = {key: (windows[key]["percent_left"], windows[key]["resets_at"]) for key in WINDOWS
                 if windows.get(key) is not None}
        session = value.get("session")
        # A reset further off than its window is long is no time in seconds.
        sound = at <= now + STALE and all(_number(left) and 0 <= left <= 100 and _number(reset)
                                          and 10 ** 9 < reset <= at + WINDOWS[key][1] + DAY
                                          for key, (left, reset) in found.items())
    except (LookupError, AttributeError, TypeError, ValueError, OverflowError, OSError):
        sound = False
    if not sound:
        raise NoReading(f"файл {name} не того вида")
    return at, session if isinstance(session, str) and session else None, found


def _whole(each):
    """Whether a window's newest reading holds what `_newer` adds to it in the shape it adds, or does without."""
    first = each.get("from", {"at": 0, "left": 0})
    return all(_number(first[key]) for key in ("at", "left")) and all(
        _number(left) and _number(at) and type(past) is bool for left, at, past in each.get("sessions", {}).values())


def _history(root):
    """(the newest reading of each window by its name, the week's readings an hour apart, the oldest first), both empty
    from a file that is absent or damaged. One list in the file holds both, and the first kind names its `window`."""
    try:
        kept = json.loads(_text(Path(root) / HISTORY))
        sound = [each for each in kept if all(_number(each[key]) for key in ("at", "left", "resets_at"))
                 and _whole(each)]
        return (
            {each["window"]: each for each in sound if "window" in each},
            [each for each in sound if "window" not in each])
    except (OSError, ValueError, RecursionError, LookupError, TypeError, AttributeError):
        return {}, []


def _save(root, seen, points):
    path, text = Path(root) / HISTORY, json.dumps([*seen.values(), *points]) + "\n"
    with contextlib.suppress(OSError, Refusal):
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, text)
        stat = path.stat()
        READ[path] = (stat.st_mtime_ns, stat.st_size), text


def _newer(kept, other, session=None):
    """The newer of two readings of one window, `kept` or None and `other`, which `session` wrote: `since` is when its
    percent was first seen, `at` the last time it was. What one session is told is in order, so an early reset is its
    percent rising, or standing above the kept one once changed since that was seen: `from` is the first reading after
    it. `sessions` holds what each session wrote last, when, and whether that is known to be from after the reset, which
    a session first seen since is only once its percent changes."""
    left, at = other["left"], other["at"]
    # Claude Code may give one reset a few seconds apart in two readings.
    if kept is None or other["resets_at"] >= kept["resets_at"] + HOUR:
        return {**other, "sessions": {session: [left, at, True]}} if session else other
    if other["resets_at"] <= kept["resets_at"] - HOUR:
        return kept
    sessions = kept.get("sessions", {})
    before, when, past = sessions.get(session, (None, None, "from" not in kept))
    changed = before not in (None, left)
    if changed and (past and left >= before + RISE or when >= kept["since"] and left >= kept["left"] + RISE):
        return {**other, "from": {"at": at, "left": left}, "sessions": {session: [left, at, True]}}
    past = past or changed
    if past and left < kept["left"]:
        kept = {**kept, **other}
    elif past and left == kept["left"]:
        kept = {**kept, "at": max(kept["at"], at), "since": min(kept["since"], other["since"])}
    return {**kept, "sessions": {**sessions, session: [left, at, past]}} if session else kept


def _newest(root, now):
    """({window: its newest reading} for the windows the file names, the week's history), the first kept for the next
    call."""
    with LOCK:
        at, session, windows = _reading(_source(root), now)
        seen, points = _history(root)
        found = {}
        for key, (left, reset) in windows.items():
            # A reading from ahead of the clock would, once the clock is put right, outlive every true one.
            newest, *before = [
                {"since": each["at"], **each, "window": key} if each and each["at"] <= now + STALE
                and each["resets_at"] <= now + STALE + WINDOWS[key][1] + DAY else None
                for each in (seen.get(key), *(points if key == WEEK else ()))]
            # The hourly readings name no session, so they serve only where the newest is not kept.
            for each in before if newest is None else ():
                newest = _newer(newest, each) if each else newest
            found[key] = _newer(
                newest,
                {"since": at, "at": at, "left": left, "resets_at": reset, "window": key},
                session)
        if {**seen, **found} != seen:
            _save(root, {**seen, **found}, points)
        return found, points


def record(root, now=None):
    """Keep the newest reading in the history, where it was seen an hour or more past the last kept."""
    now = time.time() if now is None else now
    with contextlib.suppress(NoReading), LOCK:
        found, points = _newest(root, now)
        week = found.get(WEEK)
        if week is None or points and week["at"] - points[-1]["at"] < EVERY:
            return
        points = [each for each in points if each["at"] > week["at"] - KEPT]
        _save(root, {**_history(root)[0], **found}, [*points, {key: week[key] for key in ("at", "left", "resets_at")}])


def _since_reset(kept, at, reset, first=None):
    """The readings of `kept` before `at` in the window that ends at `reset`. `first` is the first reading after an early
    reset, and nothing before it counts."""
    week = [each for each in kept if each["at"] < at and abs(each["resets_at"] - reset) < HOUR]
    return [first, *(each for each in week if each["at"] > first["at"])] if first else week


def _ends(week, at, left, reset, span, first=None):
    """(when a window of `span` seconds runs out at the last day's pace, None where that pace never spends it; whether
    the pace is the window's mean instead, for want of history). `week` and `first` are as `_since_reset` has them."""
    day = [each for each in week if at - PACE <= each["at"]]
    mean = not day or at - day[0]["at"] < ENOUGH
    since, had = ((first["at"], first["left"]) if first else (reset - span, 100)) if mean else (
        day[0]["at"],
        min(each["left"] for each in week if each["at"] <= day[0]["at"]))
    spent = had - left
    return (at + left * (at - since) / spent if spent > 0 and at > since else None), mean


def _clock(at):
    return datetime.fromtimestamp(at).strftime("%d.%m %H:%M")


def _age(seconds):
    minutes = int(seconds // MINUTE)
    hours, days = minutes // 60, minutes // (60 * 24)
    return f"{days} д {hours % 24} ч" if days else f"{hours} ч {minutes % 60} мин" if hours else f"{minutes} мин"


def _lasting(seconds):
    hours = round(seconds / HOUR)
    if hours < 1:
        return f"{max(1, round(seconds / MINUTE))} мин"
    return " ".join(f"{n} {unit}" for n, unit in ((hours // 24, "д"), (hours % 24, "ч")) if n)


def pause(ends, reset, now):
    """(the level of a window whose tokens end at `ends`, None where they do not; what to say of it). What is lost is the
    time from there to the reset, and it alone gives the level."""
    if ends is None or ends >= reset:
        return "ok", f"хватит до сброса {_clock(reset)}"
    near = reset - now < DAY and now - ends < DAY
    since, until = (datetime.fromtimestamp(each).strftime("%H:%M") if near else _clock(each) for each in (ends, reset))
    return "pause" if reset - ends <= SHORT else "wait", (
        f"пауза около {_lasting(reset - ends)}: с {since} до сброса {'в ' if near else ''}{until}, дальше продолжит само")


def even(start, reset, at):
    """The percent that would be used by `at` if the window's use were spread evenly."""
    return round(min(100, max(0, 100 * (at - start) / (reset - start))), 1)


def _shown(level, name, said, left=None, at=None, evenly=None):
    """`name`, `at` and `detail` are for a card that shows what is used and the reading's age by itself, so the detail
    leaves both out. `even` is where the card's bar has its mark."""
    return {
        "level": level,
        "left": left,
        "text": f"{SIGNS[level]} {name}: {', '.join(said)}",
        "name": name,
        "detail": ", ".join(said if left is None else said[1:]),
        "even": evenly,
        "at": at and datetime.fromtimestamp(at).astimezone().isoformat()}


def _window(key, newest, kept, now):
    (name, span), at, left, reset, first = WINDOWS[key], *(
        newest.get(each) for each in ("at", "left", "resets_at", "from"))
    if reset <= now:
        return _shown("dim", name, [f"нет данных: сброс {_clock(reset)} прошёл, а замера после него нет"])
    level, start = "ok", first["at"] if first else reset - span
    said = [f"осталось {f'{left:.4g}'.replace('.', ',')} %", f"сброс {_clock(reset)}"]
    if left <= 0:
        level, said[1] = pause(newest.get("since", at), reset, now)
    # Within a window's first hour there is no pace to go by.
    elif at - start >= HOUR:
        week, warned = _since_reset(kept if key == WEEK else [], at, reset, first), 100 - left >= WARNED
        ends, mean = _ends(week, at, left, reset, span, first)
        told, forecast = pause(ends, reset, now)
        if mean:
            forecast += f" (по среднему {'с досрочного сброса' if first else 'за неделю' if key == WEEK else f'за {name}'})"
        if warned:
            level = told
        if warned or week and at - week[0]["at"] >= DAY:
            said[1] = forecast
    shown = _shown(level, name, said, left, at, even(start, reset, at))
    return {**shown, "text": f"{shown['text']}, замер {_age(now - at)} назад"} if now - at > STALE else shown


def limits(root, now=None):
    """What to show, a part per window, the week first: `level`, a key of `SIGNS`; `text`, its sign and words; `left`,
    the percent, None where there is no reading of it; the window's `name` with the `detail` beside it; and `at`, when
    it was read."""
    now = time.time() if now is None else now
    try:
        found, points = _newest(root, now)
    except NoReading as why:
        return [_shown("dim", WINDOWS[WEEK][0], [f"нет данных: {why}"])]
    parts = [_window(key, each, points, now) for key, each in found.items()]
    return parts if WEEK in found else [_shown("dim", WINDOWS[WEEK][0], ["нет данных: в замере её нет"]), *parts]


def line(root, now=None):
    return " · ".join(part["text"] for part in limits(root, now))
