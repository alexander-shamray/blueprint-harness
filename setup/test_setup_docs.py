"""The setup documents' generator and the tool check, on a built tree and on this repository's own."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path

import setup_docs

PROSE_LIMIT = 80


def manifest(**extra) -> dict:
    tools = {
        "git": {"name": "Git", "for": "Commits.", "os": ["windows", "linux"],
                "version": {"minimum": "2.31", "why": "rev-parse --path-format."},
                "check": {"all": ["git", "--version"]}, "output": "git version <version>",
                "install": {"windows": "winget install --id Git.Git -e", "linux": "sudo apt install git"}},
        "python": {"name": "Python", "for": "Everything.", "os": ["windows", "linux"],
                   "version": {"pin": {"file": "ci.yml", "pattern": "python-version: '([0-9.]+)'"}},
                   "check": {"windows": ["py", "-3.12", "--version"], "all": ["python3.12", "--version"]},
                   "output": "Python <version>",
                   "install": {"windows": "winget install --id Python.Python.3.12 -e",
                               "linux": "sudo apt install python3.12"}},
        "brew": {"name": "Homebrew", "for": "macOS packages.", "os": ["macos"],
                 "check": {"all": ["brew", "--version"]}, "output": "Homebrew <version>",
                 "download": "https://brew.sh/", "steps": "Run the page's install line."},
    }
    role = {"title": "Developer", "who": "A developer.", "tools": ["git", "python", "brew"],
            "secrets": [{"name": "GH_TOKEN", "what": "A token.", "how": "gh auth login"}],
            "steps": [{"title": "First test", "text": "The suite.", "commands": ["py -3.12 -m unittest"]}],
            "failures": [{"symptom": "It breaks.", "fix": "Mend it."}]}
    body = {"repo": "owner/blueprint-harness", "about": "A harness.",
            "clone": {"url": "https://github.com/owner/blueprint-harness.git", "where": "Beside the others."},
            "tools": tools, "roles": {"developer": role}}
    body.update(extra)
    return body


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("ci.yml", "      - with:\n          python-version: '3.12'\n")
        self.write("targets.json", json.dumps([{"repo": "owner/darkstore-backend"}, {"repo": "owner/blueprint-backend"},
                                               {"repo": "owner/blueprint-harness"}]))
        self.write_manifest(manifest())

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_manifest(self, body: dict) -> None:
        self.write(setup_docs.MANIFEST, json.dumps(body))

    def move_pin(self, version: str) -> None:
        """The pin file and every line of the manifest that names the pinned version, moved together."""
        self.write("ci.yml", f"          python-version: '{version}'\n")
        self.write_manifest(json.loads(json.dumps(manifest()).replace("3.12", version)))

    def main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = setup_docs.main(list(argv), root=self.root)
        return code, out.getvalue()


class GenerateTests(Tree):
    def test_the_pin_comes_from_the_file_that_pins_it(self) -> None:
        self.assertIn("| 3.12.x | `ci.yml` |", setup_docs.documents(self.root)["docs/setup/developer.md"])
        self.move_pin("3.13")
        self.assertIn("| 3.13.x | `ci.yml` |", setup_docs.documents(self.root)["docs/setup/developer.md"])

    def test_a_pin_file_naming_two_versions_or_none_is_refused(self) -> None:
        for text in ("python-version: '3.12'\npython-version: '3.13'\n", "nothing pinned\n"):
            self.write("ci.yml", text)
            with self.assertRaisesRegex(setup_docs.SetupError, "exactly one version"):
                setup_docs.documents(self.root)

    def test_a_pin_its_install_or_check_lines_do_not_name_is_refused(self) -> None:
        self.move_pin("3.13")
        body = json.loads((self.root / setup_docs.MANIFEST).read_text(encoding="utf-8"))
        body["tools"]["python"]["install"]["linux"] = "sudo apt install python3.12"
        self.write_manifest(body)
        with self.assertRaisesRegex(setup_docs.SetupError,
                                    "pins 3.13, and these lines name another version: sudo apt install python3.12$"):
            setup_docs.documents(self.root)

    def test_a_minimum_read_from_a_file_is_the_highest_it_finds(self) -> None:
        self.write("lock.json", '"node": ">=0.10"\n"node": ">= 22.12.0"\n"node": ">=9"\n')
        body = manifest()
        body["tools"]["git"]["version"] = {"minimum": {"file": "lock.json", "pattern": '"node": ">=\\s*([0-9.]+)"'}}
        self.write_manifest(body)
        self.assertIn("| 22.12.0 or newer | `lock.json` |", setup_docs.documents(self.root)["docs/setup/developer.md"])

    def test_a_minimum_read_from_a_file_that_finds_none_is_refused(self) -> None:
        self.write("lock.json", "{}\n")
        body = manifest()
        body["tools"]["git"]["version"] = {"minimum": {"file": "lock.json", "pattern": '"node": ">=([0-9.]+)"'}}
        self.write_manifest(body)
        with self.assertRaisesRegex(setup_docs.SetupError, "finds no minimum version in lock.json"):
            setup_docs.documents(self.root)

    def test_a_step_names_its_shell(self) -> None:
        body = manifest()
        body["roles"]["developer"]["steps"][0]["shell"] = "powershell"
        self.write_manifest(body)
        doc = setup_docs.documents(self.root)["docs/setup/developer.md"]
        self.assertIn("```powershell\npy -3.12 -m unittest\n```", doc)

    def test_a_role_naming_an_undefined_tool_is_refused(self) -> None:
        body = manifest()
        body["roles"]["developer"]["tools"].append("docker")
        self.write_manifest(body)
        with self.assertRaisesRegex(setup_docs.SetupError, "docker"):
            setup_docs.documents(self.root)

    def test_each_system_gets_its_own_install_lines(self) -> None:
        doc = setup_docs.documents(self.root)["docs/setup/developer.md"]
        windows = doc.split("### Windows")[1].split("### macOS")[0]
        linux = doc.split("### Linux")[1].split("###")[0]
        self.assertIn("winget install --id Python.Python.3.12 -e", windows)
        self.assertNotIn("apt", windows)
        self.assertIn("sudo apt install python3.12", linux)
        self.assertIn("<https://brew.sh/>", doc)

    def test_the_index_puts_the_harness_first_and_blueprint_before_the_rest(self) -> None:
        index = setup_docs.documents(self.root)["docs/setup/README.md"]
        order = [index.index(f"`{name}`:") for name in ("blueprint-harness", "blueprint-backend", "darkstore-backend")]
        self.assertEqual(order, sorted(order))
        self.assertIn("[developer](developer.md)", index)
        self.assertNotIn("](https://github.com/owner/darkstore-backend", index)
        self.assertIn("from `setup/manifest.json`, `targets.json`", index)

    def test_check_is_red_until_generate_has_run(self) -> None:
        code, out = self.main("check")
        self.assertEqual(code, 1)
        self.assertIn("docs/setup/developer.md differs", out)
        self.assertEqual(self.main("generate")[0], 0)
        self.assertEqual(self.main("check"), (0, ""))
        self.move_pin("3.13")
        self.assertEqual(self.main("check")[0], 1)

    def test_a_broken_manifest_exits_2(self) -> None:
        self.write(setup_docs.MANIFEST, "{")
        code, out = self.main("check")
        self.assertEqual(code, 2)
        self.assertIn("cannot read setup/manifest.json", out)


class CheckToolsTests(Tree):
    def test_each_tool_is_found_old_or_missing_and_a_missing_one_names_its_install_line(self) -> None:
        answers = {"git": (0, "git version 2.20.1\n"), "py": None}
        rows, ok = setup_docs.check_tools(self.root, "developer", "windows", runner=lambda argv: answers[argv[0]])
        self.assertFalse(ok)
        self.assertEqual(rows, [("Git", "2.20.1", "2.31 or newer", "old", "winget install --id Git.Git -e"),
                                ("Python", "-", "3.12.x", "missing", "winget install --id Python.Python.3.12 -e")])

    def test_a_tool_at_its_pin_passes_and_one_for_another_system_is_skipped(self) -> None:
        seen = []

        def runner(argv):
            seen.append(argv)
            return 0, {"git": "git version 2.45.1.windows.1", "python3.12": "Python 3.12.10"}[argv[0]]

        rows, ok = setup_docs.check_tools(self.root, "developer", "linux", runner=runner)
        self.assertTrue(ok)
        self.assertEqual([row[3] for row in rows], ["ok", "ok"])
        self.assertEqual(seen, [["git", "--version"], ["python3.12", "--version"]])

    def test_a_version_off_the_pin_or_a_failed_command_is_not_ok(self) -> None:
        rows, ok = setup_docs.check_tools(
            self.root, "developer", "linux",
            runner=lambda argv: (0, "Python 3.13.1") if argv[0] == "python3.12" else (1, "git version 2.45.1"))
        self.assertFalse(ok)
        self.assertEqual([row[3] for row in rows], ["missing", "old"])

    def test_output_without_what_the_system_requires_is_the_wrong_program(self) -> None:
        body = manifest()
        body["tools"]["git"]["require"] = {"windows": {"text": ".windows.", "fix": "Put Git for Windows first."}}
        self.write_manifest(body)
        answers = {"git": (0, "git version 2.45.1"), "py": (0, "Python 3.12.10")}
        rows, ok = setup_docs.check_tools(self.root, "developer", "windows", runner=lambda argv: answers[argv[0]])
        self.assertFalse(ok)
        self.assertEqual([row[3:] for row in rows], [("wrong", "Put Git for Windows first."), ("ok", "")])
        answers["git"] = (0, "git version 2.45.1.windows.1")
        self.assertTrue(setup_docs.check_tools(self.root, "developer", "windows",
                                               runner=lambda argv: answers[argv[0]])[1])

    def test_a_program_that_runs_and_fails_where_another_is_required_is_the_wrong_program(self) -> None:
        body = manifest()
        body["tools"]["git"]["require"] = {"windows": {"text": ".windows.", "fix": "Put Git for Windows first."}}
        self.write_manifest(body)
        answers = {"git": (1, "no distribution installed"), "py": (0, "Python 3.12.10")}
        rows, _ = setup_docs.check_tools(self.root, "developer", "windows", runner=lambda argv: answers[argv[0]])
        self.assertEqual(rows[0][3:], ("wrong", "Put Git for Windows first."))
        answers["git"] = None
        rows, _ = setup_docs.check_tools(self.root, "developer", "windows", runner=lambda argv: answers[argv[0]])
        self.assertEqual(rows[0][3:], ("missing", "winget install --id Git.Git -e"))

    def test_a_missing_tool_with_only_steps_names_its_steps(self) -> None:
        body = manifest()
        body["tools"]["git"]["install"].pop("linux")
        body["tools"]["git"]["steps"] = "Use the distribution's package manager."
        self.write_manifest(body)
        rows, _ = setup_docs.check_tools(self.root, "developer", "linux",
                                         runner=lambda argv: None if argv[0] == "git" else (0, "Python 3.12.10"))
        self.assertEqual(rows[0][3:], ("missing", "Use the distribution's package manager."))

    def test_versions_compare_as_numbers(self) -> None:
        self.assertTrue(setup_docs.satisfies("2.100", "minimum", "2.31"))
        self.assertTrue(setup_docs.satisfies("2.31", "minimum", "2.31.0"))
        self.assertFalse(setup_docs.satisfies("2.4", "minimum", "2.31"))
        self.assertTrue(setup_docs.satisfies("3.12.10", "pin", "3.12"))
        self.assertFalse(setup_docs.satisfies("3.1", "pin", "3.12"))

    def test_an_unknown_role_is_refused(self) -> None:
        with self.assertRaisesRegex(setup_docs.SetupError, "no role 'tester'"):
            setup_docs.check_tools(self.root, "tester", "linux", runner=lambda argv: None)


class Answer:
    """What `urlopen` returns: a status, and the context manager it is used as."""

    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


def opener(answers: dict):
    """An `urlopen` that answers each URL from a list, one item a try: a status or an exception to raise."""
    tries: dict[str, int] = {}

    def urlopen(request, timeout):
        url = request.full_url
        answer = answers[url][min(tries.get(url, 0), len(answers[url]) - 1)]
        tries[url] = tries.get(url, 0) + 1
        if isinstance(answer, BaseException):
            raise answer
        return Answer(answer)

    return urlopen


def http_error(url: str, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "refused", {}, io.BytesIO(b""))


class LinkTests(Tree):
    def test_every_url_in_the_manifest_and_the_documents_is_found_once_with_the_files_naming_it(self) -> None:
        self.main("generate")
        self.write("docs/setup/extra.md", "See <https://example.com/page>, and https://brew.sh/.\n")
        found = setup_docs.links(self.root)
        self.assertEqual(found["https://brew.sh/"],
                         ["setup/manifest.json", "docs/setup/developer.md", "docs/setup/extra.md"])
        self.assertEqual(found["https://example.com/page"], ["docs/setup/extra.md"])
        self.assertIn("https://github.com/owner/blueprint-harness.git", found)
        self.assertNotIn("https://brew.sh/.", found)

    def test_a_2xx_answers_and_anything_else_is_dead_after_a_second_try(self) -> None:
        waits = []
        urls = {"https://a/": [200], "https://b/": [http_error("https://b/", 404)],
                "https://c/": [urllib.error.URLError("timed out"), 204], "https://d/": [301],
                "https://e/": [http.client.BadStatusLine("junk")]}
        urlopen = opener(urls)
        self.assertEqual(setup_docs.probe("https://a/", urlopen, wait=waits.append), "")
        self.assertEqual(waits, [])
        self.assertEqual(setup_docs.probe("https://b/", urlopen, wait=waits.append), "HTTP 404")
        self.assertEqual(waits, [30])
        self.assertEqual(setup_docs.probe("https://c/", urlopen, wait=waits.append), "")
        self.assertEqual(setup_docs.probe("https://d/", urlopen, wait=waits.append), "HTTP 301")
        self.assertEqual(setup_docs.probe("https://e/", urlopen, wait=waits.append), "BadStatusLine: junk")

    def test_each_dead_url_is_filed_once_and_one_already_open_is_not_filed_again(self) -> None:
        calls = []

        def runner(args, body=""):
            calls.append((args, body))
            if args[:2] == ["issue", "list"]:
                return 0, json.dumps([{"title": setup_docs.DEAD.format(url="https://old/")}])
            return 0, "https://github.com/owner/repo/issues/9\n"

        dead = {"https://old/": ("HTTP 404", ["setup/manifest.json"]),
                "https://new/": ("HTTP 410", ["setup/manifest.json", "docs/setup/developer.md"])}
        filed, error = setup_docs.file_dead(dead, "https://run/1", runner)
        self.assertEqual((filed, error), ([setup_docs.DEAD.format(url="https://new/")], ""))
        created = [call for call in calls if call[0][:2] == ["issue", "create"]]
        self.assertEqual(len(created), 1)
        args, body = created[0]
        self.assertEqual(args[args.index("--label") + 1], "bug,low,documentation")
        self.assertIn("https://new/ does not answer 2xx after its redirects: HTTP 410", body)
        self.assertIn("Where: `setup/manifest.json`, `docs/setup/developer.md`.", body)
        self.assertIn("https://run/1", body)
        self.assertIn("Severity: low.", body)

    def test_a_listing_that_fails_or_may_be_cut_files_nothing(self) -> None:
        dead = {"https://new/": ("HTTP 404", ["setup/manifest.json"])}
        for answer, said in (((1, "HTTP 401"), "cannot list"), ((0, "not json"), "cannot read"),
                             ((0, json.dumps([{"title": "x"}] * setup_docs.LIMIT)), "may be cut")):
            created = []

            def runner(args, body=""):
                if args[:2] == ["issue", "create"]:
                    created.append(args)
                return answer

            filed, error = setup_docs.file_dead(dead, "", runner)
            self.assertEqual((filed, created), ([], []))
            self.assertIn(said, error)

    def test_the_command_exits_1_on_a_dead_link_and_0_once_it_is_filed(self) -> None:
        self.main("generate")
        urls = {url: [200] for url in setup_docs.links(self.root)}
        urls["https://brew.sh/"] = [http_error("https://brew.sh/", 404)]
        filed = []

        def runner(args, body=""):
            if args[:2] == ["issue", "create"]:
                filed.append(args[args.index("--title") + 1])
            return 0, "[]"

        def command(file: bool) -> int:
            with contextlib.redirect_stdout(io.StringIO()):
                return setup_docs.check_link_command(self.root, file, "", opener(urls), lambda _: None, runner)

        self.assertEqual(command(False), 1)
        self.assertEqual(filed, [])
        self.assertEqual(command(True), 0)
        self.assertEqual(filed, ["Dead link in the setup documents: https://brew.sh/"])
        urls["https://brew.sh/"] = [200]
        self.assertEqual(command(False), 0)


class ThisRepositoryTests(unittest.TestCase):
    """This repository's own manifest and the documents committed beside it."""

    def test_the_committed_documents_are_what_generate_writes(self) -> None:
        for rel, text in setup_docs.documents(setup_docs.ROOT).items():
            path = setup_docs.ROOT / rel
            self.assertTrue(path.is_file(), f"{rel} is missing; run `py -3.12 setup/setup_docs.py generate`")
            self.assertEqual(path.read_text(encoding="utf-8"), text,
                             f"{rel} differs from what generate writes; run `py -3.12 setup/setup_docs.py generate`")

    def test_every_tool_says_how_to_get_it_on_each_system_it_names(self) -> None:
        tools = setup_docs.load(setup_docs.ROOT)["tools"]
        for name, tool in tools.items():
            for system in tool["os"]:
                with self.subTest(tool=name, system=system):
                    self.assertTrue(tool.get("install", {}).get(system) or tool.get("download") or tool.get("steps"))
            with self.subTest(tool=name):
                self.assertIn("<version>", tool["output"])

    def test_the_link_check_reads_every_download_page_and_runs_on_a_schedule(self) -> None:
        # The scan's subject, not its findings: a URL pattern that stopped matching would pass every run.
        found = setup_docs.links(setup_docs.ROOT)
        for name, tool in setup_docs.load(setup_docs.ROOT)["tools"].items():
            if "download" in tool:
                with self.subTest(tool=name):
                    named = found[tool["download"]]
                    self.assertTrue(any(rel.startswith("docs/setup/") for rel in named), named)
        text = (setup_docs.ROOT / ".github/workflows/setup-links.yml").read_text(encoding="utf-8")
        workflow = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        self.assertIn("schedule:", workflow)
        self.assertIn("python setup/setup_docs.py links --file", workflow)

    def test_the_documents_keep_prose_to_the_comment_gates_width(self) -> None:
        unwrappable = re.compile(r"^\s*(?:\||#|```)")
        for rel, text in setup_docs.documents(setup_docs.ROOT).items():
            fenced = False
            for number, line in enumerate(text.splitlines(), start=1):
                if line.startswith("```"):
                    fenced = not fenced
                if fenced or unwrappable.match(line):
                    continue
                width = len(re.sub(r"https?://\S+", "u", line))
                self.assertLessEqual(width, PROSE_LIMIT, f"{rel}:{number}")


if __name__ == "__main__":
    unittest.main()
