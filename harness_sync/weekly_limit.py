"""How much of the subscription's limits is left, for the viewer's panel and `conduct_board.py status`: `limits` opens
the file the owner's status line writes, the settings and a history of its own, never a credentials file or a service.
Every open session writes that file, an idle one what it was told hours ago under the present time. Use only grows
within a window, so the lowest percent seen of it is the newest: `_newer` is that rule, and all shown here follows it.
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
LOW = 10
WINDOWS = {"seven_day": ("неделя", 7 * DAY), "five_hour": ("5 часов", 5 * HOUR)}
WEEK = "seven_day"
SIGNS = {"ok": "✓", "wait": "⚠", "bad": "✗", "dim": "?"}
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
    """(when it was taken, {window: (percent left, its reset)}) of the file `name`."""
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
        # A reset further off than its window is long is no time in seconds.
        sound = at <= now + STALE and all(_number(left) and 0 <= left <= 100 and _number(reset)
                                          and 10 ** 9 < reset <= at + WINDOWS[key][1] + DAY
                                          for key, (left, reset) in found.items())
    except (LookupError, AttributeError, TypeError, ValueError, OverflowError, OSError):
        sound = False
    if not sound:
        raise NoReading(f"файл {name} не того вида")
    return at, found


def _history(root):
    """(the newest reading of each window by its name, the week's readings an hour apart, the oldest first), both empty
    from a file that is absent or damaged. One list in the file holds both, and the first kind names its `window`."""
    try:
        kept = json.loads(_text(Path(root) / HISTORY))
        sound = [each for each in kept if all(_number(each[key]) for key in ("at", "left", "resets_at"))]
        return ({each["window"]: each for each in sound if "window" in each},
                [each for each in sound if "window" not in each])
    except (OSError, ValueError, RecursionError, LookupError, TypeError):
        return {}, []


def _save(root, seen, points):
    path, text = Path(root) / HISTORY, json.dumps([*seen.values(), *points]) + "\n"
    with contextlib.suppress(OSError, Refusal):
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, text)
        stat = path.stat()
        READ[path] = (stat.st_mtime_ns, stat.st_size), text


def _newer(kept, other):
    """The newer of two readings of one window, `kept` or None and another: `since` is when its percent was first seen,
    `at` the last time it was."""
    # Claude Code may give one reset a few seconds apart in two readings.
    if kept is None or other["resets_at"] >= kept["resets_at"] + HOUR:
        return other
    if other["resets_at"] <= kept["resets_at"] - HOUR or other["left"] > kept["left"]:
        return kept
    if other["left"] < kept["left"]:
        return other
    return {**kept, "at": max(kept["at"], other["at"]), "since": min(kept["since"], other["since"])}


def _newest(root, now):
    """({window: its newest reading} for the windows the file names, the week's history), the first kept for the next
    call."""
    with LOCK:
        at, windows = _reading(_source(root), now)
        seen, points = _history(root)
        found = {}
        for key, (left, reset) in windows.items():
            newest = None
            for each in (*(points if key == WEEK else ()), *([seen[key]] if key in seen else ()),
                         {"at": at, "left": left, "resets_at": reset}):
                # A reading from ahead of the clock would, once the clock is put right, outlive every true one.
                if each["at"] <= now + STALE and each["resets_at"] <= now + STALE + WINDOWS[key][1] + DAY:
                    newest = _newer(newest, {"since": each["at"], **each, "window": key})
            found[key] = newest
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
        _save(root, {**_history(root)[0], **found},
              [*points, {key: week[key] for key in ("at", "left", "resets_at")}])


def _ends(kept, at, left, reset):
    """(when the week runs out at the last day's pace, None where that pace never spends it; whether the pace is the
    week's mean instead, for want of history)."""
    week = [each for each in kept if each["at"] < at and abs(each["resets_at"] - reset) < HOUR]
    day = [each for each in week if at - PACE <= each["at"]]
    mean = not day or at - day[0]["at"] < ENOUGH
    since, had = (reset - WINDOWS[WEEK][1], 100) if mean else (
        day[0]["at"], min(each["left"] for each in week if each["at"] <= day[0]["at"]))
    spent = had - left
    return (at + left * (at - since) / spent if spent > 0 and at > since else None), mean


def _clock(at):
    return datetime.fromtimestamp(at).strftime("%d.%m %H:%M")


def _age(seconds):
    minutes = int(seconds // MINUTE)
    hours, days = minutes // 60, minutes // (60 * 24)
    return f"{days} д {hours % 24} ч" if days else f"{hours} ч {minutes % 60} мин" if hours else f"{minutes} мин"


def _shown(level, name, said, left=None, at=None):
    """`name`, `at` and `detail` are for a card that shows what is used and the reading's age by itself, so the detail
    leaves both out, and says first until when the rest lasts."""
    return {"level": level, "left": left, "text": f"{SIGNS[level]} {name}: {', '.join(said)}", "name": name,
            "detail": ", ".join(said if left is None else [*said[2:3], said[1]]),
            "at": at and datetime.fromtimestamp(at).astimezone().isoformat()}


def _window(key, at, left, reset, kept, now):
    name = WINDOWS[key][0]
    if reset <= now:
        return _shown("dim", name, [f"нет данных: сброс {_clock(reset)} прошёл, а замера после него нет"])
    level = "bad" if left < LOW else "ok"
    said = [f"осталось {'всего ' if level == 'bad' else ''}{f'{left:.4g}'.replace('.', ',')} %",
            f"сброс {_clock(reset)}"]
    if key == WEEK and left > 0:
        ends, mean = _ends(kept, at, left, reset)
        if ends is None or ends >= reset:
            said.append("хватит до сброса")
        else:
            level = "bad" if level == "bad" else "wait"
            said.append(f"{'хватит' if ends > now else 'хватало'} до {_clock(ends)}")
        if mean:
            said[-1] += " (по среднему за неделю)"
    shown = _shown(level, name, said, left, at)
    return {**shown, "text": f"{shown['text']}, замер {_age(now - at)} назад"} if now - at > STALE else shown


def limits(root, now=None):
    """What to show, a part per window, the week first: `level`, a colour's class; `text`, its sign and words; `left`,
    the percent, None where there is no reading of it; the window's `name` with the `detail` beside it; and `at`, when
    it was read."""
    now = time.time() if now is None else now
    try:
        found, points = _newest(root, now)
    except NoReading as why:
        return [_shown("dim", WINDOWS[WEEK][0], [f"нет данных: {why}"])]
    parts = [_window(key, each["at"], each["left"], each["resets_at"], points, now) for key, each in found.items()]
    return parts if WEEK in found else [_shown("dim", WINDOWS[WEEK][0], ["нет данных: в замере её нет"]), *parts]


def line(root, now=None):
    return " · ".join(part["text"] for part in limits(root, now))
