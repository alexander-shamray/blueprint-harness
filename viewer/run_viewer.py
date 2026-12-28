"""A local page that follows /conduct and /dispatch runs by their logs.

Usage: py -3.12 viewer/run_viewer.py [--port 5310] [--root <main checkout>] [--link], then open the link it prints.
It reads runs, task lists, transcripts and GitHub, and writes artifacts/viewer/ and the owner's answers, to a run's inbox.
"""

import argparse
import contextlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from viewer import search_index, task_graph, temperatures  # noqa: E402
from viewer.read_graph import Graph  # noqa: E402
from viewer.read_journal import Journal  # noqa: E402
from viewer.read_nights import Nights, Progress  # noqa: E402
# conduct_board.py takes `AtOnce` and `Unasked` from here.
from viewer.read_pulls import AtOnce, Pulls, Unasked, rerun_end  # noqa: E402
from viewer.read_resources import Resources  # noqa: E402
from viewer.shared import NotFound, command, read_json, read_text  # noqa: E402
import conduct_board  # noqa: E402
from conduct_board import later as launched_after  # noqa: E402
from dispatch_board import Refusal  # noqa: E402
from dispatch_run import PROJECTS, RUN_NAME  # noqa: E402

PORT = 5310
# The key every request shows, as `key_of` makes it, and for how many seconds a browser keeps it: the longest it may.
KEY = re.compile(r"[\w-]{43}", re.ASCII)
# One exact name with its port, as a browser sends it in `Host`; its last part begins with a letter, so it is no address.
PHONE = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z](?:[a-z0-9-]*[a-z0-9])?(?::(?!443$)[1-9][0-9]{0,4})?",
    re.ASCII)
# What the page is installed as an app by, each file at its own address and none beside them.
APP = {f"/{name}": (HERE / "app" / name, kind) for name, kind in (
    ("manifest.webmanifest", "application/manifest+json"),
    ("icon-192.png", "image/png"),
    ("icon-512.png", "image/png"),
    ("icon-maskable-512.png", "image/png"),
    ("apple-touch-icon.png", "image/png"))}
# The parts of the page by what they show, each at its own address and none beside them, in the order the page names them.
PARTS = {f"/page/{name}{suffix}": (HERE / "page" / f"{name}{suffix}", kind) for suffix, kind, names in (
    (".css", "text/css", (
        "look", "resources", "frame", "lists", "owner", "tasks", "journal", "lookup", "graph", "screens")),
    (".js", "text/javascript", (
        "words", "record", "search", "tasks", "lists", "owner", "resources", "journal", "graph", "lookup", "frame",
        "start"))) for name in names}
KEY_KEPT = 400 * 24 * 60 * 60


# The most bytes of an answer's request, whose text is bounded in characters by what `question answer` takes, and the most
# of a longer one that is read off before it is refused, since a connection closed on unread bytes loses the refusal.
SENT_LIMIT, DRAINED = 8 * 1024, 1024 * 1024
ANSWER_LIMIT = conduct_board.issue_decisions.PART_LIMIT


class NotTaken(Exception):
    """An answer the page sent is not taken: the status of the reply, and why, in words for the page."""

    def __init__(self, status, why):
        super().__init__(why)
        self.status = status


class Runs(Nights, Resources, Graph, Journal):
    def __init__(self, root, projects=PROJECTS, pulls=None, filler=lambda: None, reruns=None, heat=lambda: None):
        self.root, self.projects, self.progress = Path(root).resolve(), Path(projects), Progress()
        self.filler, self.heat = filler, heat
        self.pulls, self.reruns = pulls or Pulls(), reruns or Pulls(rerun_end)
        self.nights, self.pooled, self.claims, self.linked = {}, {}, {}, {}
        self.answering = threading.Lock()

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
                **{name: sent.get(name) or "" for name in ("state", "text", "until", "refused")}}
        put_off = [item for item in yours["now"] if item["day"]]
        yours["now"] = [item for item in yours["now"] if not item["day"]]
        yours["dated"] = sorted([*yours["dated"], *put_off], key=lambda each: (each["day"], -each["holds"], each["id"]))
        yours["desk"] = directory and {
            "run": directory.name,
            "limit": ANSWER_LIMIT,
            "conductor": self._conducted(directory),
            "given": self._given(directory, inbox)}

    @staticmethod
    def _conducted(directory):
        """Whether the session that holds the run is alive, to take an answer."""
        lock = read_json(directory / "lock.json")
        return conduct_board.conduct_watch.alive(lock.get("pid"), lock.get("started"))

    @staticmethod
    def _given(directory, inbox):
        """{what was asked, a question or its issue: `viewer` or `elsewhere`, by where its newest answer came from}."""
        found, at = {}, {}
        for qid, asked in read_json(directory / "questions.json").items():
            if not isinstance(asked, dict) or not isinstance(asked.get("answered"), str):
                continue
            for key in (qid, f"{asked.get('repo')}#{asked.get('issue')}"):
                if key not in at or launched_after(asked["answered"], at[key]):
                    found[key], at[key] = "viewer" if asked.get("by") == "viewer" else "elsewhere", asked["answered"]
        # One put off here may have been answered elsewhere since, and where it was answered is what counts.
        return {key: "viewer" for key, each in inbox.items() if each["state"] == "recorded"} | found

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

    @staticmethod
    def _answers(questions, entry):
        """An issue's `_asked` as the graph takes it, by the record `entry` of the newest group that held the issue: an
        answer its executor launched after, or that was on the issue as the group ended, is spent, as a night judges."""
        waiting = [(qid, str(asked.get("text") or "")) for qid, asked in questions if asked.get("answered") is None]
        given = [(qid, asked) for qid, asked in questions if isinstance(asked.get("answered"), str)]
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


# The page

def key_of(root):
    """The key of the viewer over `root`, made where there is none. Its file is the owner's alone to read, and stays over
    a restart, so that a browser is given the link once. One found where others could write is not taken."""
    folder = root / "artifacts" / "viewer"
    path = folder / "key"
    search_index.own(folder)
    with contextlib.suppress(FileNotFoundError, UnicodeDecodeError):
        if KEY.fullmatch(key := path.read_text(encoding="utf-8")):
            return key
    key, (opened, made) = secrets.token_urlsafe(32), tempfile.mkstemp(dir=folder)
    with open(opened, "w", encoding="utf-8") as handle:
        handle.write(key)
    os.replace(made, path)
    return key


def phone_of(root):
    """The one name besides this machine's own by which the viewer is read, through `tailscale serve`: the owner's, out of
    the repository, in artifacts/viewer/host. Empty where there is none."""
    path = root / "artifacts" / "viewer" / "host"
    try:
        name = path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        name = "?"
    if name and not PHONE.fullmatch(name):
        raise ValueError(f"{path} must hold one name in lower case and UTF-8, such as laptop.example.ts.net, with its "
                         "port where that is not 443, and no pattern")
    return name


def link(port, key, phone=""):
    """The link that opens the page, and under it the phone's, where it has a name."""
    here = f"http://127.0.0.1:{port}/?key={key}"
    return f"{here}\nhttps://{phone}/?key={key}" if phone else here


def same(given, secret):
    return hmac.compare_digest(given.encode("utf-8", "replace"), secret.encode())


NO_KEY = "этот браузер не показал ключ: откройте ссылку, которую печатает py -3.12 viewer/run_viewer.py --link"
# What a browser with no key yet is given at the page's address, and what the link gives for the key. The step to the page
# is this document's own, since a cookie for this site alone is not sent after a redirect that another site began.
DOOR = '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Запуски</title>{}</html>'
STEP = '<meta http-equiv="refresh" content="0;url={0}"><a href="{0}">Открыть</a>'
ENTER = DOOR.format(STEP.format("/")).encode()
# An installed app's start may count as another site's request, which leaves the cookie out, so the page's address asked
# without it takes one such step too. `again` marks the second request, which is told why and takes no third.
AGAIN = DOOR.format(STEP.format("/?again=1")
                    + f"<details><summary>Страница не открылась?</summary>{NO_KEY}</details>").encode()
SHUT = DOOR.format(f"<p>{NO_KEY}</p>").encode()


READ_ONLY = "по этому адресу страница только читается: ответьте в Telegram или с ноутбука"


def handler(runs, port, key, phone=""):
    """What answers for `runs`. By the name `phone` it is read alone: no answer is taken there, and no token given."""
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    # A cookie goes to every port of a name, so its own name says whose it is.
    cookie = f"viewer-{port}"
    # Another site's page cannot read it. Any process of this user can, so it does not prove who sent an answer:
    # docs/commands/conduct.md, *An answer from the run viewer*.
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "run-viewer", ""

        def log_message(self, *args):
            pass

        def _keyed(self):
            """Whether the request shows the key in its cookie. Other ports' cookies come with it, in any shape."""
            pairs = (part.strip().partition("=") for line in self.headers.get_all("Cookie", ()) for part in line.split(";"))
            return any(name == cookie and same(value, key) for name, _, value in pairs)

        def _own(self):
            """Whether this machine asks by its own name. `tailscale serve` passes on whatever Host a client wrote, so one
            on the tailnet can write this name; the headers a proxy adds are what it cannot leave out."""
            return self.headers.get("Host") in hosts and not any(
                name.lower().startswith(("x-forwarded-", "tailscale-")) for name in self.headers)

        def _phoned(self):
            return bool(phone) and self.headers.get("Host") == phone

        def _send(self, status, kind, body, policy="default-src 'none'", keep=False):
            self.send_response(status)
            kind = kind if kind.startswith("image/") else f"{kind}; charset=utf-8"
            for name, value in (
                ("Content-Type", kind),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("Cross-Origin-Resource-Policy", "same-origin"),
                (
                    "Content-Security-Policy",
                    f"{policy}; frame-ancestors 'none'; base-uri 'none'; "
                    "form-action 'none'")
            ):
                self.send_header(name, value)
            if keep:
                self.send_header(
                    "Set-Cookie",
                    f"{cookie}={key}; Path=/; Max-Age={KEY_KEPT}; HttpOnly; SameSite=Strict"
                    f"{'; Secure' if self._phoned() else ''}")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, value):
            self._send(status, "application/json", json.dumps(value, ensure_ascii=False).encode("utf-8", "replace"))

        def do_GET(self):
            # A page elsewhere whose name was rebound to this address still sends its own name.
            if not self._own() and not self._phoned():
                return self._json(403, {"error": "чужой адрес"})
            url = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(url.query).items()}
            try:
                if url.path.startswith("/api/") and self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
                    return self._json(403, {"error": "чужой сайт"})
                if url.path == "/" and same(query.get("key", ""), key):
                    return self._send(200, "text/html", ENTER, keep=True)
                if not self._keyed():
                    if url.path == "/":
                        return self._send(403, "text/html", SHUT if "again" in query else AGAIN)
                    return self._json(403, {"error": NO_KEY})
                if url.path == "/":
                    nonce = secrets.token_urlsafe(16)
                    page = (HERE / "page.html").read_text(encoding="utf-8").replace("NONCE", nonce).replace(
                        "ANSWER-TOKEN",
                        "" if self._phoned() else token)
                    return self._send(
                        200,
                        "text/html",
                        page.encode(),
                        f"default-src 'none'; connect-src 'self'; "
                        f"img-src 'self'; manifest-src 'self'; script-src 'nonce-{nonce}'; "
                        f"style-src 'nonce-{nonce}'",
                        keep=True)
                if served := {**APP, **PARTS}.get(url.path):
                    file, kind = served
                    return self._send(200, kind, file.read_bytes())
                if url.path == "/api/runs":
                    return self._json(200, runs.overview(*(50, True) if query.get("all") else (5,)))
                if url.path == "/api/graph":
                    return self._json(200, runs.graph())
                if url.path == "/api/search":
                    return self._json(200, runs.search(query))
                if url.path == "/api/log":
                    return self._json(200, runs.log(query))
                return self._json(404, {"error": "нет такой страницы"})
            except NotFound as missing:
                return self._json(404, {"error": str(missing)})
            except (BrokenPipeError, ConnectionError):
                return None

        def _sent(self):
            """The JSON of a request that writes, held to be the page's own before any of it is read as an answer."""
            length = self.headers.get("Content-Length") or ""
            size = int(length) if re.fullmatch(r"[0-9]{1,12}", length, re.ASCII) else None
            self.connection.settimeout(10)
            body = self.rfile.read(min(size or 0, DRAINED))
            host, given = self.headers.get("Host"), self.headers.get("X-Viewer-Token") or ""
            if self._phoned():
                raise NotTaken(403, READ_ONLY)
            if not self._own() or self.headers.get("Origin") != f"http://{host}":
                raise NotTaken(403, "чужой адрес")
            if not self._keyed():
                raise NotTaken(403, NO_KEY)
            if self.headers.get_content_type() != "application/json":
                raise NotTaken(415, "ответ принимается только как JSON")
            if not same(given, token):
                raise NotTaken(403, "страница открыта до перезапуска сервера: обновите её, текст сохранится")
            if size is None or size > SENT_LIMIT:
                raise NotTaken(413, "ответ слишком длинный")
            try:
                return json.loads(body)
            except (ValueError, RecursionError):
                raise NotTaken(400, "ответ не той формы") from None

        def do_POST(self):
            try:
                value = self._sent()
                if self.path != "/api/answer":
                    return self._json(404, {"error": "нет такой страницы"})
                return self._json(200, runs.answer(value))
            except NotTaken as refused:
                return self._json(refused.status, {"error": str(refused)})
            except (BrokenPipeError, ConnectionError, TimeoutError):
                return None

    return Handler


class Server(ThreadingHTTPServer):
    # On Windows the option lets a second server listen on a port already taken, and the browser reaches either.
    allow_reuse_address = os.name != "nt"
    # The page comes in many files, asked for at once: past the five connections Python lets wait, one is refused and the
    # page is drawn without it.
    request_queue_size = 128


class Filler:
    """The process that fills the search's index: at the lowest priority, begun again where it has ended, and ended with
    this one, whose end closes its input."""

    def __init__(self, root):
        self.root, self.child, self.lock = root, None, threading.Lock()

    def __call__(self):
        with self.lock:
            if self.child is None or self.child.poll() is not None:
                self.child = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), "--root", str(self.root), "--fill"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    creationflags=subprocess.IDLE_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def fill(root):
    def ended():
        sys.stdin.read()
        # A step cut short is rolled back at the next opening.
        os._exit(0)
    if hasattr(os, "nice"):
        os.nice(19)
    threading.Thread(target=ended, daemon=True).start()
    Runs(root).fill()


def serve(root, port, projects=PROJECTS, filler=lambda: None, heat=lambda: None):
    server = Server(("127.0.0.1", port), None)
    try:
        server.key, server.phone = key_of(root), phone_of(root)
    except BaseException:
        server.server_close()
        raise
    server.RequestHandlerClass = handler(
        Runs(root, projects, filler=filler, heat=heat),
        server.server_address[1],
        server.key,
        server.phone)
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--root", type=Path, default=HERE.parent, help="blueprint-harness's main checkout")
    parser.add_argument("--link", action="store_true", help="print the link that opens the page, and end")
    parser.add_argument(
        "--fill",
        action="store_true",
        help="fill the search's index until the input ends, which the "
             "viewer starts by itself")
    args = parser.parse_args(argv)
    if not (args.root / ".harness" / "conduct.json").is_file():
        parser.error(f"{args.root} holds no .harness/conduct.json")
    if args.fill:
        return fill(args.root)
    if args.link:
        try:
            return print(link(args.port, key_of(args.root), phone_of(args.root)))
        except OSError as error:
            parser.error(f"the key cannot be kept: {error}")
        except ValueError as error:
            parser.error(str(error))
    filler, heat = Filler(args.root), temperatures.Temperatures()
    try:
        server = serve(args.root, args.port, filler=filler, heat=heat.now)
    except OSError as error:
        parser.error(f"port {args.port} is not free, or its key cannot be kept: {error}")
    except ValueError as error:
        parser.error(str(error))
    filler()
    heat.start()
    print(link(server.server_address[1], server.key, server.phone), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
