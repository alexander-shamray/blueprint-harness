"""One Telegram message per stop of a /conduct run, since a dead session reports nothing.

Usage: pyw -3.12 conduct_watch.py --root <main checkout>, every ten minutes from the scheduled task
conduct-watch-install.ps1 registers. Windows only. It only notifies: it restarts nothing.
"""

import argparse
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from dispatch_run import Refusal, alive as running

# Where the Telegram channel plugin keeps its bot token and the chats it listens to.
CHANNEL = Path.home() / ".claude" / "channels" / "telegram"
TOKEN = re.compile(r"^TELEGRAM_BOT_TOKEN=(\d+:[\w-]+)\s*$", re.MULTILINE | re.ASCII)
RUN_NAME = re.compile(r"[\w-]+", re.ASCII)
START_TOLERANCE = 2
OPENING = 60


class NotSent(Exception):
    """Why the message did not go out, on one line; the next pass tries again."""


def created(pid):
    """When the live process `pid` started, in epoch seconds, or None where there is none this user can read."""
    if not running(pid):
        return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        start, *rest = (wintypes.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(handle, ctypes.byref(start), *map(ctypes.byref, rest)):
            return None
    finally:
        kernel.CloseHandle(handle)
    # A FILETIME counts 100 ns from 1601, the epoch from 1970.
    return ((start.dwHighDateTime << 32) + start.dwLowDateTime) / 1e7 - 11644473600


def alive(pid, started):
    """Whether the process recorded as `pid`, created at `started`, still runs: a pid alone can be another's by now."""
    if not isinstance(started, (int, float)):
        return False
    found = created(pid)
    return found is not None and abs(found - started) <= START_TOLERANCE


def _entries(path):
    """The JSON object a file holds; one absent or out of shape is empty, so it hides no stop."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def check(root, send, now):
    """Look at the open run once, `send` its message if it stopped and none was sent for this stop, and say which."""
    conduct = Path(root) / "artifacts" / "conduct"
    opened = conduct / "open"
    try:
        name = opened.read_text(encoding="utf-8").strip()
        age = now - opened.stat().st_mtime
    except FileNotFoundError:
        return "no open run"
    run = conduct / name
    if not RUN_NAME.fullmatch(name) or not run.is_dir():
        raise Refusal(f"{opened} names no run")
    lock = _entries(run / "lock.json")
    holders = [lock, *_entries(run / "children.json").values()]
    if any(alive(entry.get("pid"), entry.get("started")) for entry in holders if isinstance(entry, dict)):
        return f"{name} is running"
    if not lock and age < OPENING:
        return f"{name} is being opened"
    stop = str(lock.get("started"))
    if _entries(run / "watch.json").get("alerted_for") == stop:
        return f"{name} stopped, message sent before"
    try:
        send(f"conduct {name} stopped. Resume: open Claude in blueprint-harness with the Telegram channel "
             "and run /conduct")
    except NotSent as error:
        return f"{name} stopped, message not sent: {error}"
    (run / "watch.json").write_text(json.dumps({"alerted_for": stop}), encoding="utf-8")
    return f"{name} stopped, message sent"


def send_telegram(text):
    """Send `text` to the first chat the plugin allows, with its token. Sending does not compete with its polling."""
    try:
        token = TOKEN.search((CHANNEL / ".env").read_text(encoding="utf-8"))
        chat = json.loads((CHANNEL / "access.json").read_text(encoding="utf-8"))["allowFrom"][0]
    except (OSError, ValueError, LookupError, TypeError) as error:
        raise NotSent(f"the Telegram channel in {CHANNEL} is not set up ({type(error).__name__})") from None
    if not token:
        raise NotSent(f"no TELEGRAM_BOT_TOKEN in {CHANNEL / '.env'}")
    request = urllib.request.Request(f"https://api.telegram.org/bot{token[1]}/sendMessage",
                                     json.dumps({"chat_id": chat, "text": text}).encode(),
                                     {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=30).close()
    except (OSError, http.client.HTTPException) as error:
        raise NotSent(str(error)) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="the main checkout, whose artifacts/conduct/ holds the run")
    args = parser.parse_args(argv)
    try:
        print(check(args.root, send_telegram, time.time()))
    except (Refusal, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
