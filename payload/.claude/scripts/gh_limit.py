"""GitHub's hourly API limit, as the headers of answers this machine got anyway say it; no request is ever made for it.

`gh_limit.py wait` sleeps while it is spent, `status` prints one line, and 2 is a usage error. gh-read-bound.sh is the
shell's half, over the same log. Why it is shaped so is docs/harness-boundaries.md's, *GitHub's hourly limit*.
"""

import contextlib
import os
import random
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# What a call the limit refused exits with, in place of gh's 1, and what its line opens with.
CODE, WORD = 75, "limit until "
# Past the first percent the watches read half as often, and past the second only what a merge needs is read.
SLOW, HELD = 80, 95
HOUR = 3600
# A window ends within the hour and a little, so a reset further off is none.
WINDOW = HOUR + 300
# How long a refusal that named no reset is taken to last, and over how many seconds the waits spread as they go on.
UNKNOWN, SPREAD = 600, 60
STEP = 60
REFUSED = re.compile(r"API rate limit (?:already )?exceeded")
# What gh prints under GH_DEBUG beside its requests: the git commands it ran.
GIT_RAN = re.compile(r"\[.*git.*\]")
SLEEP = time.sleep


@dataclass(frozen=True)
class Head:
    """What the headers of one answer say of the limit, `left` what remains."""
    resource: str
    used: int
    limit: int
    reset: int
    left: int


@dataclass(frozen=True)
class Window:
    used: int
    limit: int
    reset: int
    # When the answer that said so came.
    at: int = 0

    @property
    def share(self):
        return 100 * self.used // self.limit


def _fullness(window):
    return window.share, window.reset, window.at


# One answer

def is_gh(argv):
    return Path(str(argv[0])).stem.lower() == "gh"


def _head(fields):
    try:
        found = Head(fields["x-ratelimit-resource"],
                     *(int(fields[f"x-ratelimit-{key}"]) for key in ("used", "limit", "reset", "remaining")))
    except (LookupError, ValueError):
        return None
    return found if found.limit > 0 and re.fullmatch(r"[a-z_]+", found.resource) else None


def parted(text):
    """(what gh itself said, the `Head` of each answer or None, the last answer's status) of a stderr written under
    `GH_DEBUG=api`. An answer's text is another's, so a header counts only in the head of an answer, and nothing between
    a request's first line and its last is taken for gh's word."""
    said, heads, status, deep, asked, fields = [], [], "", 0, False, None
    for line in text.replace("\r\n", "\n").split("\n"):
        if fields is not None:
            if line.startswith("< "):
                name, _, value = line[2:].partition(":")
                fields[name.lower()] = value.strip()
                continue
            heads.append(_head(fields))
            fields = None
        if line.startswith("* Request at "):
            deep, asked = deep + 1, True
        elif deep and line.startswith("* Request took "):
            deep -= 1
        elif deep:
            if asked and line.startswith("< HTTP/"):
                asked, fields, status = False, {}, (line.split() + [""] * 3)[2]
        elif line.strip() and not GIT_RAN.fullmatch(line):
            said.append(line)
    return "\n".join(said), heads if fields is None else [*heads, _head(fields)], status


def answered(code, out, err, name=None):
    """A `gh` call's (code, stdout, stderr) without its debug output, its answers noted: CODE and the limit's own line
    where the limit is what refused it, and as gh gave them for any other refusal, a plain 403 among them."""
    said, heads, status = parted(err.decode("utf-8", errors="replace"))
    known = [head for head in heads if head]
    for resource, last in {head.resource: head for head in known}.items():
        note(name, sum(head.resource == resource for head in known), resource, last.used, last.limit, last.reset)
    spent = heads[-1] if heads and heads[-1] and heads[-1].left == 0 else None
    if not code or not (REFUSED.search(said) or status in ("403", "429") and spent):
        return code, out, f"{said}\n".encode() if said else b""
    if spent is None:
        reset = met() or int(time.time()) + UNKNOWN
        note(name, 0, "unknown", 1, 1, reset)
    else:
        reset = spent.reset
    return CODE, out, f"{word(reset)}\n".encode()


def clock(reset):
    return time.strftime("%H:%M", time.localtime(reset))


def word(reset):
    return f"{WORD}{clock(reset)}: GitHub's hourly API limit is spent, and no new sign-in is needed"


# The machine's log: a file an hour, a line a call, `<epoch> <who> <requests> <resource> <used> <limit> <reset>`

def home():
    """The log's directory, or None: a CI job's token has a limit of its own, which says nothing of this machine's."""
    named = os.environ.get("GH_LIMIT_DIR")
    if named:
        return Path(named)
    return None if os.environ.get("GITHUB_ACTIONS") == "true" else Path.home() / ".claude" / "gh-limit"


def note(name, count, resource, used, limit, reset):
    """Add a call to the log. One that cannot be written costs the reading and never the call."""
    base, at = home(), int(time.time())
    if base is None:
        return
    who = re.sub(r"[^\w.-]", "_", name or Path(sys.argv[0]).name, flags=re.ASCII) or "python"
    file = base / f"{at // HOUR}.log"
    with contextlib.suppress(OSError):
        if not file.exists():
            base.mkdir(parents=True, exist_ok=True)
            for old in base.glob("*.log"):
                if old.stem.isdecimal() and int(old.stem) < at // HOUR - 1:
                    old.unlink(missing_ok=True)
        with open(file, "ab") as log:
            log.write(f"{at} {who} {count} {resource} {used} {limit} {reset}\n".encode())


def _rows(now):
    """Each whole line of the last hour's file and this one's: (at, who, requests, resource, used, limit, reset)."""
    base = home()
    for hour in (now // HOUR - 1, now // HOUR) if base else ():
        try:
            lines = (base / f"{hour}.log").read_bytes().decode("utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            parts = line.split(" ")
            if len(parts) == 7 and all(part.isdecimal() for part in (parts[0], parts[2], *parts[4:])) and int(parts[5]):
                yield int(parts[0]), parts[1], int(parts[2]), parts[3], *map(int, parts[4:])


def _now(now):
    return int(time.time() if now is None else now)


def reading(now=None):
    """{resource: its fullest `Window` that has not ended}. GitHub counts one resource in several windows at once, each
    with a reset of its own, and answers from any of them, so the newest line may be of one that is nearly empty."""
    now, found = _now(now), {}
    for at, _, _, resource, used, limit, reset in _rows(now):
        if now < reset <= now + WINDOW:
            found[resource] = max(found.get(resource, Window(0, 1, 0)), Window(used, limit, reset, at),
                                  key=_fullness)
    return found


def worst(now=None):
    """The window nearest its limit, or None with no reading."""
    return max(reading(now).values(), key=_fullness, default=None)


def pace(now=None):
    """How many times as long a watch pauses between two reads."""
    window = worst(now)
    return 2 if window and window.share >= SLOW else 1


def held(now=None):
    """Why nothing but a merge is read now, or None."""
    window = worst(now)
    if window is None or window.share < HELD:
        return None
    return (word(window.reset) if window.share >= 100 else
            f"GitHub's hourly API limit is {window.share} % used until {clock(window.reset)}")


def met(now=None):
    """When the spent limit resets, or None where it is not spent."""
    window = worst(now)
    return window.reset if window and window.share >= 100 else None


def met_since(by, now=None):
    """Whether the limit was spent in a window that ended at `by`, in epoch seconds, or later."""
    return any(used >= limit and reset >= by for *_, used, limit, reset in _rows(_now(now)))


def askers(now=None):
    """(who, how many requests) over the last hour, the most first."""
    now, counts = _now(now), Counter()
    for at, who, count, *_ in _rows(now):
        if count and now - HOUR < at <= now:
            counts[who] += count
    return counts.most_common()


def line(now=None):
    said = [f"{name} {window.used} of {window.limit} ({window.share} %) until {clock(window.reset)}"
            for name, window in sorted(reading(now).items())]
    most = [f"{who} {count}" for who, count in askers(now)[:3]]
    return (f"github limit: {', '.join(said) or 'no answer read this hour'}"
            + (f"; asked most in the last hour: {', '.join(most)}" if most else ""))


def wait():
    """Sleep while the limit is spent, and a moment more, so that not every wait goes on at one second."""
    reset = met()
    if reset is None:
        return "the limit is not spent"
    print(word(reset), flush=True)
    until = reset + 5 + random.randrange(SPREAD)
    while (left := until - time.time()) > 0:
        SLEEP(min(STEP, left))
    return f"went on at {clock(time.time())}"


def main(argv):
    if argv not in (["wait"], ["status"]):
        print("usage: gh_limit.py wait | status", file=sys.stderr)
        return 2
    print(wait() if argv == ["wait"] else line())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
