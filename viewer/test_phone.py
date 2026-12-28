"""The one name besides this machine's own by which the viewer is read, and what a phone installs the page by."""

import contextlib
import http.client
import io
import json
import re
import struct
import unittest

from viewer import run_viewer as rv
from viewer.cases import RUN, Case, ServerCase
from viewer.whole_page import whole

NAME = "laptop.example.ts.net"
READS = (
    "/",
    "/api/runs",
    "/api/graph",
    "/api/search?q=a",
    f"/api/log?repo=shop&run={RUN}&group=A1",
    *rv.APP,
    *rv.PARTS)


class PhoneCase(ServerCase):
    name = NAME

    def setUp(self):
        # Written before the server starts, which reads it once.
        serve, rv.serve = rv.serve, self.named
        self.addCleanup(setattr, rv, "serve", serve)
        self.serve = serve
        super().setUp()

    def named(self, root, *given):
        if self.name is not None:
            self.put(root / "artifacts" / "viewer" / "host", self.name)
        return self.serve(root, *given)

    def post(self, host, token="", origin=None, path="/api/answer", **more):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(
            "POST",
            path,
            json.dumps({"run": RUN, "to": "Q1", "text": "yes", "until": ""}),
            {
                "Host": host,
                "Origin": origin or f"https://{host}",
                "Cookie": self.cookie,
                "Content-Type": "application/json",
                "X-Viewer-Token": token,
                **more})
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())


class PhoneTests(PhoneCase):
    def test_by_its_name_everything_is_read(self):
        for path in READS:
            if not path.endswith(".png"):
                with self.subTest(path):
                    status = self.get(path, host=NAME)[0].status
                    # The made-up run has no log to show, by either name.
                    self.assertEqual((self.get(path)[0].status, False), (status, status == 403))

    def test_by_its_name_the_page_is_given_no_token(self):
        self.assertIn('const TOKEN = "";', self.get("/", host=NAME)[1])
        self.assertRegex(self.get("/")[1], r'const TOKEN = "[\w-]{43}";')

    def test_by_its_name_no_answer_is_taken_even_with_the_token(self):
        token = re.search(r'const TOKEN = "([\w-]+)";', self.get("/")[1])[1]
        for origin in (f"https://{NAME}", f"http://{NAME}", f"http://127.0.0.1:{self.port}"):
            for path in ("/api/answer", "/none"):
                with self.subTest(origin, path=path):
                    self.assertEqual((403, {"error": rv.READ_ONLY}), self.post(NAME, token, origin, path))

    def test_its_name_does_not_open_this_machines_own_to_its_pages(self):
        token = re.search(r'const TOKEN = "([\w-]+)";', self.get("/")[1])[1]
        self.assertEqual((403, {"error": "чужой адрес"}), self.post(f"127.0.0.1:{self.port}", token, f"https://{NAME}"))

    def test_a_proxied_request_that_writes_this_machines_name_is_refused(self):
        token = re.search(r'const TOKEN = "([\w-]+)";', self.get("/")[1])[1]
        for own in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            for added in ("X-Forwarded-Host", "x-forwarded-for", "X-Forwarded-Proto", "Tailscale-User-Login"):
                with self.subTest(own, added=added):
                    answer, text = self.get("/", host=own, **{added: "a"})
                    self.assertEqual((403, False), (answer.status, "TOKEN" in text))
                    self.assertEqual(
                        (403, {"error": "чужой адрес"}),
                        self.post(own, token, f"http://{own}", **{added: "a"}))
        self.assertEqual(200, self.get("/", host=NAME, **{"X-Forwarded-Host": NAME})[0].status)

    def test_the_key_is_asked_by_its_name_too(self):
        for path in READS:
            with self.subTest(path):
                answer, text = self.get(path, host=NAME, Cookie=None)
                self.assertEqual((403, None), (answer.status, answer.headers["Set-Cookie"]))
                self.assertNotIn(self.key, text)

    def test_the_link_gives_its_browser_the_cookie_for_https_alone(self):
        path = rv.link(self.port, self.key, NAME).splitlines()[1].removeprefix(f"https://{NAME}")
        answer, text = self.get(path, host=NAME, Cookie=None)
        kept, *about = answer.headers["Set-Cookie"].split("; ")
        self.assertEqual((200, self.cookie), (answer.status, kept))
        self.assertEqual({"Path=/", f"Max-Age={rv.KEY_KEPT}", "HttpOnly", "SameSite=Strict", "Secure"}, set(about))
        self.assertEqual(200, self.get("/", host=NAME, Cookie=kept)[0].status)
        self.assertNotIn("Secure", self.get("/")[0].headers["Set-Cookie"])

    def test_a_start_without_the_cookie_goes_to_the_page_by_itself_once(self):
        def step(text):
            return re.search(r'http-equiv="refresh" content="0;url=([^"]*)"', text)
        for host in (NAME, None):
            for path in ("/", "/?key=", f"/?key={'x' * 43}", "/?again="):
                with self.subTest(path, host=host):
                    answer, text = self.get(path, host=host, Cookie=None, Sec_Fetch_Site="cross-site")
                    self.assertEqual((403, None), (answer.status, answer.headers["Set-Cookie"]))
                    onward = step(text)[1]
                    # Another address of the site's own: the same one would be a reload, still the other site's request.
                    self.assertRegex(onward, r"\A/\?")
                    self.assertNotEqual(path, onward)
                    answer, page = self.get(onward, host=host, Sec_Fetch_Site="same-origin")
                    self.assertEqual((200, True, None), (answer.status, "const TOKEN" in page, step(page)))
                    for cookie in (None, f"viewer-{self.port}={'x' * 43}"):
                        answer, text = self.get(onward, host=host, Cookie=cookie, Sec_Fetch_Site="same-origin")
                        self.assertEqual((403, None, None), (answer.status, answer.headers["Set-Cookie"], step(text)))
                        self.assertIn(rv.NO_KEY, text)

    def test_a_near_miss_of_the_name_is_refused(self):
        for host in (
            f"x{NAME}",
            f"x.{NAME}",
            NAME[1:],
            f"{NAME}.",
            f"{NAME}.evil.example",
            f"{NAME}:443",
            f"{NAME}:8443",
            f"{NAME}:{self.port}",
            NAME.upper(),
            "example.ts.net",
            "phone.example.ts.net",
            f"{NAME}, {NAME}"
        ):
            with self.subTest(host):
                for path in READS:
                    self.assertEqual(403, self.get(path, host=host)[0].status, path)
                self.assertEqual((403, {"error": "чужой адрес"}), self.post(host))

    def test_it_still_listens_on_this_machine_only(self):
        self.assertEqual("127.0.0.1", self.server.server_address[0])


class PortTests(PhoneCase):
    name = f"{NAME}:8443\n"

    def test_a_name_with_a_port_is_read_by_that_port_alone(self):
        for host, status in ((f"{NAME}:8443", 200), (NAME, 403), (f"{NAME}:8444", 403), (f"{NAME}:84430", 403)):
            with self.subTest(host):
                self.assertEqual(status, self.get("/api/runs", host=host)[0].status)


class UnsetTests(PhoneCase):
    name = None

    def test_without_the_setting_the_name_is_refused(self):
        self.assertEqual("", self.server.phone)
        for host in (NAME, "", " "):
            with self.subTest(host):
                self.assertEqual(403, self.get("/api/runs", host=host or " ")[0].status)
        self.assertEqual((403, {"error": "чужой адрес"}), self.post(NAME))


class AppTests(PhoneCase):
    def raw(self, path):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers={"Host": NAME, "Cookie": self.cookie})
        answer = connection.getresponse()
        return answer, answer.read()

    def test_what_an_installation_asks_for_is_served(self):
        answer, body = self.raw("/manifest.webmanifest")
        told = json.loads(body)
        self.assertEqual(
            ("application/manifest+json; charset=utf-8", "no-store"),
            (answer.headers["Content-Type"], answer.headers["Cache-Control"]))
        self.assertEqual(("/", "/", "standalone"), (told["start_url"], told["scope"], told["display"]))
        self.assertTrue(told["name"] and told["short_name"])
        # The first screen and the bar over it are of the first skin by night, as the page that follows them.
        page = whole()
        self.assertEqual(
            [re.search(rf"--{name}: light-dark\(#\w+, (#\w+)\)", page)[1] for name in ("bg", "card")],
            [told["background_color"], told["theme_color"]])
        self.assertNotIn("prefer_related_applications", told)
        self.assertEqual(
            {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")},
            {(icon["sizes"], icon.get("purpose", "any")) for icon in told["icons"]})
        sizes = {"/apple-touch-icon.png": "180x180", **{icon["src"]: icon["sizes"] for icon in told["icons"]}}
        self.assertEqual({path for path in rv.APP if path.endswith(".png")}, set(sizes))
        for path, size in sizes.items():
            with self.subTest(path):
                answer, body = self.raw(path)
                self.assertEqual(
                    (200, "image/png", b"\x89PNG\r\n\x1a\n"),
                    (answer.status, answer.headers["Content-Type"], body[:8]))
                self.assertEqual(size, "{}x{}".format(*struct.unpack(">II", body[16:24])))

    def test_nothing_beside_them_is_served(self):
        for path in (
            "/app/icon-192.png",
            "/app/",
            "/icon-192.png/",
            "/icon-192",
            "/../page.html",
            "/page.html",
            "/page/",
            "/page/none.js",
            "/page/../run_viewer.py",
            "/page/look.css",
            "/icon-192.png%00",
            "/%2e%2e/run_viewer.py",
            "/run_viewer.py"
        ):
            with self.subTest(path):
                self.assertEqual(404, self.raw(path)[0].status)

    def test_the_policy_opens_by_the_apps_own_files_and_no_more(self):
        policy = dict(part.split(" ", 1) for part in self.get("/", host=NAME)[0].headers["Content-Security-Policy"].split("; "))
        self.assertEqual(
            {
                "default-src",
                "connect-src",
                "img-src",
                "manifest-src",
                "script-src",
                "style-src",
                "frame-ancestors",
                "base-uri",
                "form-action"},
            set(policy))
        self.assertEqual(["'self'"] * 3, [policy[name] for name in ("connect-src", "img-src", "manifest-src")])


class SettingTests(Case):
    def told(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            rv.main(["--root", str(self.root), "--port", "5999", "--link", *args])
        return said.getvalue()

    def test_the_link_has_the_phones_under_it_where_it_has_a_name(self):
        host = self.root / "artifacts" / "viewer" / "host"
        here = f"http://127.0.0.1:5999/?key={rv.key_of(self.root)}\n"
        self.assertEqual(here, self.told())
        for text, name in (("", ""), ("\n", ""), (f"\ufeff{NAME}\r\n", NAME), (f"{NAME}:8443", f"{NAME}:8443")):
            with self.subTest(text):
                host.write_text(text, encoding="utf-8", newline="")
                self.assertEqual(name, rv.phone_of(self.root))
                self.assertEqual(here + (f"https://{name}/?key={rv.key_of(self.root)}\n" if name else ""), self.told())

    def test_what_is_no_one_exact_name_stops_the_start_and_says_which_file(self):
        host = self.root / "artifacts" / "viewer" / "host"
        host.parent.mkdir(parents=True, exist_ok=True)
        for text in (
            "*.ts.net",
            "*",
            ".ts.net",
            "ts",
            "localhost",
            f"https://{NAME}",
            f"{NAME}/",
            f"{NAME} {NAME}",
            f"{NAME}\nb.example",
            NAME.upper(),
            f"{NAME}.",
            f"{NAME}:443",
            f"{NAME}:0",
            f"{NAME}:",
            f"{NAME}:x",
            "100.64.0.1",
            "a_b.example",
            "-a.example"
        ):
            for encoding in ("utf-8", "utf-16"):
                with self.subTest(text, encoding=encoding):
                    host.write_bytes(text.encode(encoding))
                    with self.assertRaisesRegex(ValueError, "host must hold one name"):
                        rv.phone_of(self.root)
        for args in (["--link"], []):
            with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()) as said:
                rv.main(["--root", str(self.root), "--port", "0", *args])
            self.assertEqual(2, stopped.exception.code)
            self.assertIn("host must hold one name", said.getvalue())


if __name__ == "__main__":
    unittest.main()
