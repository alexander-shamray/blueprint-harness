import contextlib
import io
import json
import os
import re
import shutil
import socket
import struct
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from viewer import run_viewer as rv, search_index, task_graph
from viewer.cases import RUN, ServerCase, sent
from viewer.whole_page import IMPORT, part


class ServerTests(ServerCase):
    def test_a_port_already_taken_is_refused(self):
        with self.assertRaises(OSError):
            rv.serve(self.root, self.port, self.projects)

    def test_it_listens_on_this_machine_only(self):
        self.assertEqual("127.0.0.1", self.server.server_address[0])

    def test_a_page_served_under_another_name_is_refused(self):
        for path in ("/", "/api/runs", "/api/graph", "/api/search?q=a"):
            self.assertEqual(403, self.get(path, host=f"evil.example:{self.port}")[0].status)

    def test_the_page_runs_its_own_script_and_no_other(self):
        answer, text = self.get("/")
        policy = answer.headers["Content-Security-Policy"]
        nonce = policy.split("script-src 'nonce-")[1].split("'")[0]
        self.assertEqual((200, None), (answer.status, answer.headers["Access-Control-Allow-Origin"]))
        opened = re.findall(r"<(?:script|style)[^>]*>", text, re.IGNORECASE)
        self.assertEqual([], [tag for tag in opened if f' nonce="{nonce}"' not in tag])
        self.assertNotIn("NONCE", text)
        self.assertNotIn("unsafe", policy)

    def test_the_page_is_given_in_the_parts_it_names_and_no_other_file(self):
        text = self.get("/")[1]
        self.assertEqual(list(rv.PARTS), re.findall(r'src="(/page/[^"]*)"', text))
        self.assertIn("".join(part(f"{name}.css") for name in rv.STYLES) + "</style>", text)
        self.assertEqual(
            sorted([file.name for file, _ in rv.PARTS.values()] + [f"{name}.css" for name in rv.STYLES]),
            sorted(each.name for each in (rv.HERE / "page").iterdir()))
        for path, (file, kind) in rv.PARTS.items():
            with self.subTest(path):
                answer, text = self.get(path)
                self.assertEqual((200, file.read_text(encoding="utf-8")), (answer.status, text))
                self.assertEqual(
                    (f"{kind}; charset=utf-8", "no-store", "nosniff"),
                    tuple(answer.headers[name] for name in ("Content-Type", "Cache-Control", "X-Content-Type-Options")))
                self.assertTrue(answer.headers["Content-Security-Policy"].startswith("default-src 'none'; "))
                self.assertLessEqual({f"/page/{name}.js" for name in IMPORT.findall(text)}, set(rv.PARTS))

    def test_a_connection_is_kept_for_the_next_file_and_closed_after_a_request_with_a_body(self):
        host = f"127.0.0.1:{self.port}"
        ask = f"GET /page/start.js HTTP/1.1\r\nHost: {host}\r\nCookie: viewer-{self.port}={self.key}\r\n"
        for more, answers in (("\r\n", 2), (f"Content-Length: {len(ask) + 2}\r\n\r\n", 1)):
            with self.subTest(more), socket.create_connection(("127.0.0.1", self.port), timeout=5) as asked:
                asked.sendall(f"{ask}{more}{ask}Connection: close\r\n\r\n".encode())
                self.assertEqual(answers, asked.makefile("rb").read().count(b"HTTP/1.1 200 OK"))

    def test_a_browser_that_goes_away_or_never_sends_its_answer_whole_leaves_no_traceback(self):
        ended, end, wait = threading.Event(), self.server.shutdown_request, socket.socket.settimeout
        host = f"Host: 127.0.0.1:{self.port}\r\nCookie: viewer-{self.port}={self.key}\r\n"
        for sent, dropped in (
                (f"GET /page/start.js HTTP/1.1\r\n{host}\r\n", True),
                (f"POST /api/answer HTTP/1.1\r\n{host}Content-Length: 9\r\n\r\n", False)):
            ended.clear()
            with (
                    self.subTest(sent[:4]),
                    mock.patch.object(self.server, "shutdown_request", lambda request: (end(request), ended.set())),
                    mock.patch.object(
                        socket.socket,
                        "settimeout",
                        lambda each, time: wait(each, 0.2 if time == 10 else time)),
                    contextlib.redirect_stderr(io.StringIO()) as said):
                asked = socket.create_connection(("127.0.0.1", self.port), timeout=5)
                asked.sendall(sent.encode())
                if dropped:
                    asked.recv(100)
                    asked.setsockopt(
                        socket.SOL_SOCKET,
                        socket.SO_LINGER,
                        struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
                    asked.close()
                self.assertTrue(ended.wait(5))
                asked.close()
                self.assertEqual("", said.getvalue())

    def test_the_files_of_several_pages_opened_at_once_wait_and_are_not_refused(self):
        with rv.Server(("127.0.0.1", 0), None) as server, contextlib.ExitStack() as asked:
            for _ in range(60):
                asked.enter_context(socket.create_connection(server.server_address, timeout=5))

    def test_no_part_joins_another_by_a_line_the_suites_cannot_read(self):
        for path, (file, kind) in rv.PARTS.items():
            if kind == "text/javascript":
                left = re.findall(r"^[ \t]*(?:import|export)\b.*", IMPORT.sub("", part(file.name)), re.M)
                with self.subTest(path):
                    self.assertLessEqual(len(left), 1)
                    self.assertTrue(all(line.startswith("export {") for line in left))

    def test_the_api_answers_in_json(self):
        answer, text = self.get("/api/runs")
        self.assertEqual((200, "shop"), (answer.status, json.loads(text)["nights"][0]["repo"]))
        answer, text = self.get("/api/graph")
        self.assertEqual((200, ["shop"]), (answer.status, [repo["name"] for repo in json.loads(text)["repos"]]))
        for query in ("", "?q=%22%27&since=x&kind=say+pr&repo=none"):
            answer, text = self.get(f"/api/search{query}")
            self.assertEqual(
                (200, [], None),
                (answer.status, *(json.loads(text)[name] for name in ("groups", "state"))))
        answer, text = self.get(f"/api/log?repo=shop&run={RUN}&group=A1")
        self.assertEqual((404, ["error"]), (answer.status, list(json.loads(text))))

    def test_the_answer_about_the_runs_names_the_page_it_goes_with(self):
        def built():
            return re.search('const BUILT = "([0-9a-f]{16})";', self.get("/")[1])[1]

        def named():
            return json.loads(self.get("/api/runs")[1])["page"]

        was = built()
        self.assertEqual(was, named())
        with tempfile.TemporaryDirectory() as root:
            here = shutil.copytree(rv.HERE / "page", Path(root, "page")).parent
            shutil.copy(rv.HERE / "page.html", here)
            with mock.patch.object(rv, "HERE", here):
                # PARTS holds the scripts' own paths, so the sheets and the frame are what the copy stands for.
                self.assertEqual(was, named())
                with open(here / "page" / "look.css", "a", encoding="utf-8") as style:
                    style.write("\n")
                self.assertNotEqual(was, named())
                self.assertEqual(built(), named())
                # A server started before a script was added serves none of it, and a page that took it would be dead.
                with open(here / "page.html", "a", encoding="utf-8") as page:
                    page.write('<script type="module" src="/page/added.js"></script>')
                self.assertEqual("", named())

    def test_a_client_that_stalls_is_sent_nothing_more(self):
        with mock.patch.object(rv.Runs, "graph", side_effect=TimeoutError), self.assertRaises(ConnectionError):
            self.get("/api/graph")

    def test_a_reading_that_fails_is_answered_and_its_text_stays_with_the_server(self):
        with mock.patch.object(rv.Runs, "graph", side_effect=OSError("C:/Users/me")), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            answer, text = self.get("/api/graph")
        self.assertEqual((500, {"error": "ошибка сервера: OSError"}), (answer.status, json.loads(text)))
        self.assertIn("C:/Users/me", said.getvalue())


class KeyTests(ServerCase):
    ROUTES = (
        "/",
        "/api/runs",
        "/api/graph",
        "/api/search?q=a",
        f"/api/log?repo=shop&run={RUN}&group=A1",
        "/none",
        *rv.PARTS)

    def setUp(self):
        super().setUp()
        # Whatever a request without the key set going would be seen here.
        self.worked = []
        for name in ("overview", "graph", "search", "log", "answer"):
            work = mock.patch.object(
                rv.Runs,
                name,
                lambda runs, *given, name=name, **how: self.worked.append(name) or {})
            work.start()
            self.addCleanup(work.stop)

    def refused(self, path, **headers):
        answer, text = self.get(path, **headers)
        self.assertEqual((403, None, []), (answer.status, answer.headers["Set-Cookie"], self.worked), path)
        self.assertNotIn(self.key, text)
        self.assertNotIn("const TOKEN", text)
        return text

    def test_no_route_answers_without_the_key(self):
        for path in self.ROUTES:
            for cookie in (
                None,
                "",
                f"viewer-{self.port}=",
                f"viewer-{self.port}={'x' * 43}",
                f"viewer-1={self.key}",
                f"other={self.key}",
                self.key,
                'a="b; {}[]=; =;'
            ):
                with self.subTest(path, cookie=cookie):
                    self.assertIn("--link", self.refused(path, Cookie=cookie))

    def test_every_route_answers_with_the_key_among_other_cookies(self):
        for path in self.ROUTES:
            for cookie in (self.cookie, f'a="b{{; viewer-{self.port}=old; {self.cookie}; c'):
                with self.subTest(path, cookie=cookie):
                    self.assertEqual(404 if path == "/none" else 200, self.get(path, Cookie=cookie)[0].status)
        self.assertEqual(["overview", "graph", "search", "log"], list(dict.fromkeys(self.worked)))

    def test_the_link_gives_the_key_to_the_browser_and_leads_to_the_page(self):
        path = rv.link(self.port, self.key).partition(str(self.port))[2]
        # A link opened from another site gives the cookie as well.
        answer, text = self.get(path, Cookie=None, Sec_Fetch_Site="cross-site")
        kept, *about = answer.headers["Set-Cookie"].split("; ")
        self.assertEqual((200, self.cookie), (answer.status, kept))
        self.assertEqual({"Path=/", f"Max-Age={rv.KEY_KEPT}", "HttpOnly", "SameSite=Strict"}, set(about))
        self.assertIn('content="0;url=/"', text)
        for secret in (self.key, "const TOKEN"):
            self.assertNotIn(secret, text)
        answer, text = self.get("/", Cookie=kept)
        self.assertRegex(text, r'const TOKEN = "[\w-]{43}";')
        self.assertTrue(answer.headers["Set-Cookie"].startswith(self.cookie))

    def test_a_wrong_key_in_the_link_and_a_right_one_elsewhere_open_nothing(self):
        for path in (
            "/?key=",
            "/?key=" + "x" * 43,
            "/?key=%D1%8F",
            f"/?key={self.key}x",
            f"/api/runs?key={self.key}",
            f"/none?key={self.key}"
        ):
            self.refused(path, Cookie=None)
        self.refused(f"/?key={self.key}", host=f"evil.example:{self.port}")

    def test_the_api_does_no_work_for_another_site(self):
        for path in self.ROUTES[1:5]:
            for site in ("cross-site", "same-site", "none", ""):
                with self.subTest(path, site=site):
                    self.refused(path, Sec_Fetch_Site=site)
            self.assertEqual(200, self.get(path, Sec_Fetch_Site="same-origin")[0].status)
            self.worked.clear()

    def test_the_key_outlives_the_server_and_one_that_is_no_key_is_made_again(self):
        path = self.root / "artifacts" / "viewer" / "key"
        self.assertEqual(self.key, path.read_text(encoding="utf-8"))
        self.assertEqual(self.key, rv.key_of(self.root))
        for spoiled in ("", self.key[:-1], "я" * 43, self.key + "\n"):
            path.write_bytes(spoiled.encode())
            made = rv.key_of(self.root)
            self.assertRegex(made, r"\A[\w-]{43}\Z")
            self.assertEqual((made, False), (path.read_text(encoding="utf-8"), made in (self.key, spoiled)))
        self.assertEqual(["key"], [each.name for each in path.parent.iterdir()])

    def test_the_link_is_printed_without_a_server(self):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            rv.main(["--root", str(self.root), "--port", "5999", "--link"])
        self.assertEqual(f"http://127.0.0.1:5999/?key={self.key}\n", said.getvalue())

    def test_no_server_starts_whose_key_cannot_be_kept(self):
        for more in ([], ["--link"]):
            with self.subTest(more), mock.patch.object(search_index, "own", side_effect=OSError("on purpose")), \
                    contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
                rv.main(["--root", str(self.root), "--port", "0", *more])
            self.assertIn("on purpose", said.getvalue())


class SentTests(unittest.TestCase):
    def test_threads_that_send_at_once_leave_the_graph_as_it_was(self):
        own, waits = task_graph._nodes, {f"shop#{n}": [] for n in range(1, 5)}
        self.addCleanup(setattr, task_graph, "_nodes", own)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda _: sent(waits), range(400)))
        self.assertIs(own, task_graph._nodes)


if __name__ == "__main__":
    unittest.main()
