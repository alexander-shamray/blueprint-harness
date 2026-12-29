"""A local page that follows /conduct and /dispatch runs by their logs.

Usage: py -3.14 viewer/run_viewer.py [--port 5310] [--root <main checkout>] [--link], then open the link it prints.
It reads runs, task lists, transcripts and GitHub, and writes artifacts/viewer/ and the owner's answers, to a run's inbox.
"""

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from viewer import search_index, temperatures  # noqa: E402
from viewer.read_answers import Answers, NotTaken  # noqa: E402
from viewer.read_graph import Graph  # noqa: E402
from viewer.read_journal import Journal  # noqa: E402
from viewer.read_nights import Nights, Progress  # noqa: E402
# conduct_board.py takes `AtOnce` and `Unasked` from here.
from viewer.read_pulls import AtOnce, Pulls, Unasked, rerun_end  # noqa: E402
from viewer.read_resources import Resources  # noqa: E402
from viewer.shared import NotFound  # noqa: E402
from dispatch_run import PROJECTS  # noqa: E402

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
# The parts of the page by what they show, in `page/`: the script of each at its own address and none beside them, in the
# order the page names them, and the style of each, which goes into the page itself in the order of the cascade.
PARTS = {f"/page/{name}.js": (HERE / "page" / f"{name}.js", "text/javascript") for name in (
    "words",
    "record",
    "search",
    "tasks",
    "lists",
    "owner",
    "resources",
    "journal",
    "graph",
    "lookup",
    "renew",
    "frame",
    "start")}
STYLES = ("look", "resources", "frame", "lists", "owner", "tasks", "journal", "lookup", "graph", "screens")
KEY_KEPT = 400 * 24 * 60 * 60


# The most bytes of an answer's request, whose text is bounded in characters by what `question answer` takes, and the most
# of a longer one that is read off before it is refused, since a connection closed on unread bytes loses the refusal.
SENT_LIMIT, DRAINED = 8 * 1024, 1024 * 1024


class Runs(Nights, Resources, Graph, Answers, Journal):
    def __init__(self, root, projects=PROJECTS, pulls=None, filler=lambda: None, reruns=None, heat=lambda: None):
        self.root, self.projects, self.progress = Path(root).resolve(), Path(projects), Progress()
        self.filler, self.heat = filler, heat
        self.pulls, self.reruns = pulls or Pulls(), reruns or Pulls(rerun_end)
        self.nights, self.pooled, self.claims, self.linked = {}, {}, {}, {}
        # {repository: ({open issue: its labels}, when GitHub said so)}, and {repository: {issue: (its newest answer's id, the
        # answer's text where it puts the issue off)}}.
        self.unclosed, self.answered = {}, {}
        self.answering = threading.Lock()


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


def page_version():
    """What tells one state of the page's files from another. They are read anew, as they are for each answer.

    Empty while the page names a script this server, started before it, does not serve: no open page is to take that one.
    """
    if not set(re.findall(r'src="(/page/[^"]*)"', (HERE / "page.html").read_text(encoding="utf-8"))) <= set(PARTS):
        return ""
    files = [
        HERE / "page.html",
        *(file for file, _ in PARTS.values()),
        *(HERE / "page" / f"{name}.css" for name in STYLES)]
    return hashlib.sha256(b"".join(hashlib.sha256(file.read_bytes()).digest() for file in files)).hexdigest()[:16]


def paged(nonce, token):
    """The page with the style of its parts in it, for one answer."""
    page = (HERE / "page.html").read_text(encoding="utf-8").replace("NONCE", nonce).replace("ANSWER-TOKEN", token)
    page = page.replace("PAGE-VERSION", page_version())
    return page.replace(
        "STYLE",
        "".join((HERE / "page" / f"{name}.css").read_text(encoding="utf-8") for name in STYLES))


def link(port, key, phone=""):
    """The link that opens the page, and under it the phone's, where it has a name."""
    here = f"http://127.0.0.1:{port}/?key={key}"
    return f"{here}\nhttps://{phone}/?key={key}" if phone else here


def same(given, secret):
    return hmac.compare_digest(given.encode("utf-8", "replace"), secret.encode())


NO_KEY = "этот браузер не показал ключ: откройте ссылку, которую печатает py -3.14 viewer/run_viewer.py --link"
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
        # The page's files come over the connections the browser has open, each answer in one piece; one that asks for
        # nothing for a minute is closed.
        protocol_version, wbufsize, timeout = "HTTP/1.1", -1, 60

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
            # What is left unread of a body would be taken for the next request.
            if "Content-Length" in self.headers or "Transfer-Encoding" in self.headers:
                self.send_header("Connection", "close")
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
                    return self._send(
                        200,
                        "text/html",
                        paged(nonce, "" if self._phoned() else token).encode(),
                        f"default-src 'none'; connect-src 'self'; "
                        f"img-src 'self'; manifest-src 'self'; script-src 'nonce-{nonce}'; "
                        f"style-src 'nonce-{nonce}'",
                        keep=True)
                if served := {**APP, **PARTS}.get(url.path):
                    file, kind = served
                    return self._send(200, kind, file.read_bytes())
                if url.path == "/api/runs":
                    told = runs.overview(*(50, True) if query.get("all") else (5,))
                    return self._json(200, {"page": page_version(), **told})
                if url.path == "/api/graph":
                    return self._json(200, runs.graph())
                if url.path == "/api/search":
                    return self._json(200, runs.search(query))
                if url.path == "/api/log":
                    return self._json(200, runs.log(query))
                return self._json(404, {"error": "нет такой страницы"})
            except NotFound as missing:
                return self._json(404, {"error": str(missing)})
            except (BrokenPipeError, ConnectionError, TimeoutError):
                # A client that stalled may have part of an answer, which nothing may follow.
                self.close_connection = True
                return None
            except Exception as error:
                # The page says what failed, where a dropped connection would read as a server that is gone.
                traceback.print_exc()
                return self._json(500, {"error": f"ошибка сервера: {type(error).__name__}"})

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
                self.close_connection = True

    return Handler


class Server(ThreadingHTTPServer):
    # On Windows the option lets a second server listen on a port already taken, and the browser reaches either.
    allow_reuse_address = os.name != "nt"
    # The page comes in many files, asked for at once: past the five connections Python lets wait, one is refused and the
    # page is drawn without it.
    request_queue_size = 128

    def handle_error(self, request, client_address):
        # The browser may drop a connection that is kept, or one whose answer is still in the buffer.
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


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
