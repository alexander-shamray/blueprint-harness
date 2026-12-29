"""The setup documents' generator, the tool check and the link check, on a built tree."""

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
from unittest import mock

import setup_docs


def manifest(**extra) -> dict:
    tools = {
        "git": {
            "name": "Git",
            "for": "Commits.",
            "os": ["windows", "linux"],
            "version": {"minimum": "2.31", "why": "rev-parse --path-format."},
            "check": {"all": ["git", "--version"]},
            "output": "git version <version>",
            "install": {"windows": "winget install --id Git.Git -e", "linux": "sudo apt install git"}},
        "python": {
            "name": "Python",
            "for": "Everything.",
            "os": ["windows", "linux"],
            "version": {"pin": {"file": "ci.yml", "pattern": "python-version: '([0-9.]+)'"}},
            "check": {"windows": ["py", "-3.14", "--version"], "all": ["python3.14", "--version"]},
            "output": "Python <version>",
            "install": {
                "windows": "winget install --id Python.Python.3.14 -e",
                "linux": "sudo apt install python3.14"}},
        "brew": {
            "name": "Homebrew",
            "for": "macOS packages.",
            "os": ["macos"],
            "check": {"all": ["brew", "--version"]},
            "output": "Homebrew <version>",
            "download": "https://brew.sh/",
            "steps": "Run the page's install line."},
    }
    role = {
        "title": "Developer",
        "who": "A developer.",
        "tools": ["git", "python", "brew"],
        "secrets": [{"name": "GH_TOKEN", "what": "A token.", "how": "gh auth login"}],
        "steps": [{"title": "First test", "text": "The suite.", "commands": ["py -3.14 -m unittest"]}],
        "failures": [{"symptom": "It breaks.", "fix": "Mend it."}]}
    body = {
        "repo": "owner/blueprint-harness",
        "about": "A harness.",
        "clone": {"url": "https://github.com/owner/blueprint-harness.git", "where": "Beside the others."},
        "tools": tools,
        "roles": {"developer": role}}
    body.update(extra)
    return body


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("ci.yml", "      - with:\n          python-version: '3.14'\n")
        self.write(
            "targets.json",
            json.dumps([
                {"repo": "owner/example-backend"},
                {"repo": "owner/blueprint-backend"},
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
        self.write_manifest(json.loads(json.dumps(manifest()).replace("3.14", version)))

    def main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = setup_docs.main(list(argv), root=self.root)
        return code, out.getvalue()


class GenerateTests(Tree):
    def test_the_pin_comes_from_the_file_that_pins_it(self) -> None:
        self.assertIn("| 3.14.x | `ci.yml` |", setup_docs.documents(self.root)["docs/setup/developer.md"])
        self.move_pin("3.13")
        self.assertIn("| 3.13.x | `ci.yml` |", setup_docs.documents(self.root)["docs/setup/developer.md"])

    def test_a_pin_file_naming_two_versions_or_none_is_refused(self) -> None:
        for text in ("python-version: '3.14'\npython-version: '3.13'\n", "nothing pinned\n"):
            self.write("ci.yml", text)
            with self.assertRaisesRegex(setup_docs.SetupError, "exactly one version"):
                setup_docs.documents(self.root)

    def test_a_pin_its_install_or_check_lines_do_not_name_is_refused(self) -> None:
        self.move_pin("3.13")
        body = json.loads((self.root / setup_docs.MANIFEST).read_text(encoding="utf-8"))
        body["tools"]["python"]["install"]["linux"] = "sudo apt install python3.14"
        self.write_manifest(body)
        with self.assertRaisesRegex(
            setup_docs.SetupError,
            "pins 3.13, and these lines name another version: sudo apt install python3.14$"
        ):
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
        self.assertIn("```powershell\npy -3.14 -m unittest\n```", doc)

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
        self.assertIn("winget install --id Python.Python.3.14 -e", windows)
        self.assertNotIn("apt", windows)
        self.assertIn("sudo apt install python3.14", linux)
        self.assertIn("<https://brew.sh/>", doc)

    def test_the_index_puts_the_harness_first_and_blueprint_before_the_rest(self) -> None:
        index = setup_docs.documents(self.root)["docs/setup/README.md"]
        order = [index.index(f"`{name}`:") for name in ("blueprint-harness", "blueprint-backend", "example-backend")]
        self.assertEqual(order, sorted(order))
        self.assertIn("[developer](developer.md)", index)
        self.assertNotIn("](https://github.com/owner/example-backend", index)
        self.assertIn("from `setup/manifest.json`, `targets.json`", " ".join(index.split()))

    def test_a_root_without_the_targets_list_writes_a_home_page_and_no_index(self) -> None:
        (self.root / setup_docs.TARGETS).unlink()
        docs = setup_docs.documents(self.root)
        self.assertEqual(sorted(docs), ["docs/setup/README.md", "docs/setup/developer.md", "mkdocs.yml"])
        home = docs["docs/setup/README.md"]
        self.assertNotIn("## Order", home)
        self.assertIn("- [Developer](developer.md): A developer.", home)
        self.assertIn("<https://owner.github.io/blueprint-harness/>", home)
        self.assertIn("  - 'blueprint-harness': README.md\n", docs["mkdocs.yml"])
        self.assertEqual(self.main("generate")[0], 0)
        self.assertEqual(self.main("check"), (0, ""))

    def test_the_site_serves_the_home_page_first_then_each_role_and_warns_on_every_fault(self) -> None:
        site = setup_docs.documents(self.root)["mkdocs.yml"]
        self.assertIn("site_url: https://owner.github.io/blueprint-harness/\n", site)
        self.assertIn("docs_dir: docs/setup\nsite_dir: artifacts/site\n", site)
        self.assertIn("  name: material\n", site)
        self.assertIn("    - navigation.footer\n", site)
        self.assertIn("nav:\n  - 'Setting up a machine': README.md\n  - 'Developer': developer.md\nvalidation:", site)
        # --strict fails only on a warning: each fault the issue names is raised to one.
        for key in ("omitted_files", "not_found", "anchors", "absolute_links", "unrecognized_links"):
            with self.subTest(key=key):
                self.assertIn(f"    {key}: warn\n", site)
        self.assertTrue(all(len(line) <= 120 for line in site.splitlines()))

    def test_a_line_of_120_columns_stays_whole_and_one_of_121_is_wrapped(self) -> None:
        fits, over = "x" * 60 + " " + "y" * 59, "x" * 60 + " " + "y" * 60
        self.assertEqual((len(fits), len(over)), (120, 121))
        self.assertEqual(setup_docs.wrap(fits), [fits])
        self.assertEqual(setup_docs.wrap(over), over.split())
        self.assertEqual(setup_docs.wrap("- " + over[2:], "  "), ["- " + "x" * 58, "  " + "y" * 60])
        # The site's banner is a comment, whose marker counts in its width.
        for banner, lines in ((fits[2:], [f"# {fits[2:]}"]), (over[2:], ["# " + "x" * 58, "# " + "y" * 60])):
            with self.subTest(columns=len(banner) + 2), mock.patch.object(setup_docs, "BANNER", banner):
                site = setup_docs.site_document(manifest(), "Home")
                self.assertEqual(site.split("\n\n")[0].splitlines(), lines)

    def test_a_title_holding_a_quote_stays_one_yaml_scalar(self) -> None:
        body = manifest()
        body["roles"]["developer"]["title"] = "Developer's"
        self.write_manifest(body)
        self.assertIn("  - 'Developer''s': developer.md\n", setup_docs.documents(self.root)["mkdocs.yml"])

    def test_a_site_the_repository_wrote_itself_is_refused_and_one_generated_earlier_is_not(self) -> None:
        self.write("mkdocs.yml", "site_name: our own\ndocs_dir: docs\n")
        with self.assertRaisesRegex(setup_docs.SetupError, "mkdocs.yml is the repository's own"):
            setup_docs.documents(self.root)
        self.write("mkdocs.yml", "# An older banner.\n\nsite_name: x\ndocs_dir: docs/setup\n")
        self.assertIn("mkdocs.yml", setup_docs.documents(self.root))

    def test_each_page_the_site_names_is_a_document_generate_writes(self) -> None:
        docs = setup_docs.documents(self.root)
        named = re.findall(r"^  - '[^']+': (\S+)$", docs["mkdocs.yml"], flags=re.MULTILINE)
        self.assertEqual(
            sorted(f"docs/setup/{page}" for page in named),
            sorted(rel for rel in docs if rel.startswith("docs/setup/")))

    def test_a_tool_lists_the_programs_it_brings(self) -> None:
        body = manifest()
        body["tools"]["git"]["provides"] = ["sed", "grep"]
        self.write_manifest(body)
        doc = setup_docs.documents(self.root)["docs/setup/developer.md"]
        self.assertIn("| Git | Commits. It brings `sed`, `grep`. |", doc)

    def test_the_root_option_names_the_clone_read(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = setup_docs.main(["--root", str(self.root), "check"])
        self.assertEqual(code, 1)
        self.assertIn("docs/setup/developer.md differs", out.getvalue())

    def test_the_documents_name_the_generator_where_it_lies(self) -> None:
        # Every target runs the line the documents print, so it must be the path this file is rendered at.
        self.assertTrue(Path(setup_docs.__file__).resolve().as_posix().endswith("/" + setup_docs.GENERATOR))
        doc = setup_docs.documents(self.root)["docs/setup/developer.md"]
        self.assertIn(f"py -3.14 {setup_docs.GENERATOR} check-tools --role developer", doc)
        self.assertIn(f"run `py -3.14 {setup_docs.GENERATOR}", " ".join(doc.split()))

    def test_each_role_document_leads_with_the_doctor_beside_the_generator_it_names(self) -> None:
        for generator, directory in (
            (None, ".github/setup-gate"),
            ("payload/.github/setup-gate/setup_docs.py", "payload/.github/setup-gate")
        ):
            self.write_manifest(manifest(**({"generator": generator} if generator else {})))
            docs = setup_docs.documents(self.root)
            doc = docs["docs/setup/developer.md"]
            self.assertLess(doc.index("## Set up with the doctor"), doc.index("## Install"))
            for verb in ("check", "install", "secrets", "smoke"):
                with self.subTest(directory=directory, verb=verb):
                    self.assertIn(f"\nbash {directory}/doctor.sh {verb} --role developer\n", doc)
                    self.assertIn(
                        f"\npowershell -ExecutionPolicy Bypass -File {directory}/doctor.ps1 {verb} "
                        f"--role developer\n",
                        doc)
            self.assertIn(f"{directory}/doctor.ps1 clone\n", docs["docs/setup/README.md"])
        for name in ("doctor.py", "doctor.sh", "doctor.ps1"):
            self.assertTrue(Path(setup_docs.__file__).with_name(name).is_file(), name)

    def test_the_first_time_steps_of_a_clone_and_where_to_create_a_secret_are_written(self) -> None:
        body = manifest()
        body["clone"]["steps"] = [{"text": "Restore:", "commands": ["npm ci"]}]
        body["roles"]["developer"]["secrets"][0] |= {"create": "https://example.com/tokens", "optional": True}
        self.write_manifest(body)
        doc = setup_docs.documents(self.root)["docs/setup/developer.md"]
        self.assertIn("Restore:\n\n```bash\nnpm ci\n```\n", doc.split("## Clone")[1])
        self.assertIn(
            "| GH_TOKEN | Optional. A token. | gh auth login. Create it at <https://example.com/tokens> |",
            doc)

    def test_a_manifest_may_name_the_copy_its_documents_are_held_to(self) -> None:
        self.write_manifest(manifest(generator="payload/.github/setup-gate/setup_docs.py"))
        docs = setup_docs.documents(self.root)
        for rel in ("docs/setup/developer.md", "docs/setup/README.md"):
            with self.subTest(rel=rel):
                self.assertIn(
                    "run `py -3.14 payload/.github/setup-gate/setup_docs.py generate`",
                    " ".join(docs[rel].split()))
        self.assertIn("py -3.14 payload/.github/setup-gate/setup_docs.py check-tools", docs["docs/setup/developer.md"])
        self.assertIn("payload/.github/setup-gate/setup_docs.py generate", self.main("check")[1])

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
        self.assertEqual(
            rows,
            [
                ("Git", "2.20.1", "2.31 or newer", "old", "winget install --id Git.Git -e"),
                ("Python", "-", "3.14.x", "missing", "winget install --id Python.Python.3.14 -e")])

    def test_a_tool_at_its_pin_passes_and_one_for_another_system_is_skipped(self) -> None:
        seen = []

        def runner(argv):
            seen.append(argv)
            return 0, {"git": "git version 2.45.1.windows.1", "python3.14": "Python 3.14.10"}[argv[0]]

        rows, ok = setup_docs.check_tools(self.root, "developer", "linux", runner=runner)
        self.assertTrue(ok)
        self.assertEqual([row[3] for row in rows], ["ok", "ok"])
        self.assertEqual(seen, [["git", "--version"], ["python3.14", "--version"]])

    def test_a_version_off_the_pin_or_a_failed_command_is_not_ok(self) -> None:
        rows, ok = setup_docs.check_tools(
            self.root,
            "developer",
            "linux",
            runner=lambda argv: (0, "Python 3.13.1") if argv[0] == "python3.14" else (1, "git version 2.45.1"))
        self.assertFalse(ok)
        self.assertEqual([row[3] for row in rows], ["missing", "old"])

    def test_output_without_what_the_system_requires_is_the_wrong_program(self) -> None:
        body = manifest()
        body["tools"]["git"]["require"] = {"windows": {"text": ".windows.", "fix": "Put Git for Windows first."}}
        self.write_manifest(body)
        answers = {"git": (0, "git version 2.45.1"), "py": (0, "Python 3.14.10")}
        rows, ok = setup_docs.check_tools(self.root, "developer", "windows", runner=lambda argv: answers[argv[0]])
        self.assertFalse(ok)
        self.assertEqual([row[3:] for row in rows], [("wrong", "Put Git for Windows first."), ("ok", "")])
        answers["git"] = (0, "git version 2.45.1.windows.1")
        self.assertTrue(setup_docs.check_tools(
            self.root,
            "developer",
            "windows",
            runner=lambda argv: answers[argv[0]])[1])

    def test_a_program_that_runs_and_fails_where_another_is_required_is_the_wrong_program(self) -> None:
        body = manifest()
        body["tools"]["git"]["require"] = {"windows": {"text": ".windows.", "fix": "Put Git for Windows first."}}
        self.write_manifest(body)
        answers = {"git": (1, "no distribution installed"), "py": (0, "Python 3.14.10")}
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
        rows, _ = setup_docs.check_tools(
            self.root,
            "developer",
            "linux",
            runner=lambda argv: None if argv[0] == "git" else (0, "Python 3.14.10"))
        self.assertEqual(rows[0][3:], ("missing", "Use the distribution's package manager."))

    def test_a_missing_optional_tool_is_reported_and_leaves_the_check_passing(self) -> None:
        body = manifest()
        body["tools"]["git"]["optional"] = True
        self.write_manifest(body)
        rows, ok = setup_docs.check_tools(
            self.root,
            "developer",
            "linux",
            runner=lambda argv: None if argv[0] == "git" else (0, "Python 3.14.10"))
        self.assertEqual(rows[0][3:], ("missing, optional", "sudo apt install git"))
        self.assertTrue(ok)
        self.assertIn("| Git | Optional. Commits. |", setup_docs.documents(self.root)["docs/setup/developer.md"])

    def test_versions_compare_as_numbers(self) -> None:
        self.assertTrue(setup_docs.satisfies("2.100", "minimum", "2.31"))
        self.assertTrue(setup_docs.satisfies("2.31", "minimum", "2.31.0"))
        self.assertFalse(setup_docs.satisfies("2.4", "minimum", "2.31"))
        self.assertTrue(setup_docs.satisfies("3.14.10", "pin", "3.14"))
        self.assertFalse(setup_docs.satisfies("3.1", "pin", "3.14"))

    def test_an_unknown_role_is_refused(self) -> None:
        with self.assertRaisesRegex(setup_docs.SetupError, "no role 'tester'"):
            setup_docs.check_tools(self.root, "tester", "linux", runner=lambda argv: None)
        self.assertEqual(self.main("check-tools", "--role", "tester", "--json")[0], 2)

    def test_the_report_checks_every_role_unless_one_is_named_and_holds_ok_only_where_each_does(self) -> None:
        body = manifest()
        body["roles"]["devops"] = {**body["roles"]["developer"], "title": "DevOps", "tools": ["git"]}
        self.write_manifest(body)
        answers = {"git": (0, "git version 2.45.1"), "python3.14": None}
        report = setup_docs.tools_report(self.root, None, "linux", runner=lambda argv: answers[argv[0]])
        self.assertEqual((report["system"], report["ok"]), ("linux", False))
        self.assertEqual(
            {name: checked["ok"] for name, checked in report["roles"].items()},
            {"developer": False, "devops": True})
        self.assertEqual(
            report["roles"]["developer"]["tools"][1],
            {
                "tool": "Python",
                "found": "-",
                "wanted": "3.14.x",
                "status": "missing",
                "fix": "sudo apt install python3.14"})
        one = setup_docs.tools_report(self.root, "devops", "linux", runner=lambda argv: answers[argv[0]])
        self.assertEqual((list(one["roles"]), one["ok"]), (["devops"], True))

    def test_json_prints_the_report_and_the_exit_code_is_its_verdict(self) -> None:
        # The per-OS job reads the JSON and takes 1 for the verdict, so 2 must stay the check failing.
        for found, code in (("Python 3.14.10", 0), (None, 1)):
            with self.subTest(code=code):
                def answer(argv, found=found):
                    return (0, "git version 2.45.1") if argv[0] == "git" else found and (0, found)

                out = io.StringIO()
                with mock.patch.object(setup_docs, "run", answer), \
                        mock.patch.object(setup_docs, "system", lambda: "linux"), contextlib.redirect_stdout(out):
                    self.assertEqual(setup_docs.main(["check-tools", "--json"], root=self.root), code)
                report = json.loads(out.getvalue())
                self.assertEqual(report["ok"], code == 0)
                self.assertEqual([tool["tool"] for tool in report["roles"]["developer"]["tools"]], ["Git", "Python"])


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
        self.assertEqual(
            found["https://brew.sh/"],
            ["setup/manifest.json", "docs/setup/developer.md", "docs/setup/extra.md"])
        self.assertEqual(found["https://example.com/page"], ["docs/setup/extra.md"])
        self.assertIn("https://github.com/owner/blueprint-harness.git", found)
        self.assertNotIn("https://brew.sh/.", found)

    def test_a_2xx_answers_and_anything_else_is_dead_after_a_second_try(self) -> None:
        waits = []
        urls = {
            "https://a/": [200],
            "https://b/": [http_error("https://b/", 404)],
            "https://c/": [urllib.error.URLError("timed out"), 204],
            "https://d/": [301],
            "https://e/": [http.client.BadStatusLine("junk")]}
        urlopen = opener(urls)
        self.assertEqual(setup_docs.probe("https://a/", urlopen, wait=waits.append), "")
        self.assertEqual(waits, [])
        self.assertEqual(setup_docs.probe("https://b/", urlopen, wait=waits.append), "HTTP 404")
        self.assertEqual(waits, [30])
        self.assertEqual(setup_docs.probe("https://c/", urlopen, wait=waits.append), "")
        self.assertEqual(setup_docs.probe("https://d/", urlopen, wait=waits.append), "HTTP 301")
        self.assertEqual(setup_docs.probe("https://e/", urlopen, wait=waits.append), "BadStatusLine")

    def test_a_loopback_url_is_no_link_and_an_escape_is_no_part_of_one(self) -> None:
        self.write(
            "setup/manifest.json",
            json.dumps({
                "a": ["open http://localhost:8080/x", "http://127.0.0.1/", "see https://example.com/one\nthen go on"]}))
        self.assertEqual(setup_docs.links(self.root), {"https://example.com/one": ["setup/manifest.json"]})

    def test_the_reason_names_a_failure_s_kind_and_none_of_its_text(self) -> None:
        for error, reason in (
            (urllib.error.URLError(TimeoutError("sent by the server")), "TimeoutError"),
            (urllib.error.URLError("sent by the server"), "URLError")
        ):
            with self.subTest(reason=reason):
                urlopen = opener({"https://a/": [error]})
                self.assertEqual(setup_docs.probe("https://a/", urlopen, wait=lambda _: None), reason)

    def test_each_dead_url_is_filed_once_and_one_already_open_is_not_filed_again(self) -> None:
        calls = []

        def runner(args, body=""):
            calls.append((args, body))
            if args[:2] == ["issue", "list"]:
                return 0, json.dumps([{
                    "title": setup_docs.DEAD.format(url="https://old/"),
                    "author": {"login": "app/github-actions", "is_bot": True}}])
            return 0, "https://github.com/owner/repo/issues/9\n"

        dead = {
            "https://old/": ("HTTP 404", ["setup/manifest.json"]),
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
        # The body names no workflow: a run of `links --file` by hand files the same issue.
        self.assertNotIn("setup-links.yml", body)

    def test_only_the_owners_or_the_workflows_issue_keeps_a_dead_url_from_being_filed(self) -> None:
        title = setup_docs.DEAD.format(url="https://old/")
        cases = (
            ("owner", False, []),
            ("app/github-actions", True, []),
            ("app/github-actions", False, [title]),
            ("app/other", True, [title]),
            ("mallory", False, [title]))
        # A run by hand has no `GH_REPO`, so the owner is asked of `gh`.
        for repo in ("owner/repo", ""):
            for login, is_bot, expected in cases:
                def runner(args, body=""):
                    if args[:2] == ["issue", "list"]:
                        return 0, json.dumps([{"title": title, "author": {"login": login, "is_bot": is_bot}}])
                    return 0, "owner\n"

                with self.subTest(repo=repo, login=login, is_bot=is_bot), \
                        mock.patch.dict("os.environ", {"GH_REPO": repo}):
                    self.assertEqual(
                        (expected, ""),
                        setup_docs.file_dead({"https://old/": ("HTTP 404", ["x"])}, "", runner))

    def test_a_listing_that_fails_or_may_be_cut_files_nothing(self) -> None:
        dead = {"https://new/": ("HTTP 404", ["setup/manifest.json"])}
        for answer, said in (
            ((1, "HTTP 401"), "cannot list"),
            ((0, "not json"), "cannot read"),
            ((0, json.dumps([{"title": "x"}] * setup_docs.LIMIT)), "may be cut")
        ):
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
            if args[0] == "api":
                return 0, "false\n"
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

    def test_a_private_repositorys_own_urls_are_not_probed_and_a_public_ones_are(self) -> None:
        self.main("generate")
        own = "https://github.com/Owner/blueprint-harness"
        self.write("docs/setup/extra.md", f"See {own}/issues, {own}-more and {own}.\n")
        found = setup_docs.links(self.root)
        mine = {url for url in found if url.lower().startswith(own.lower()) and not url.endswith("-more")}
        self.assertEqual({f"{own}/issues", own, "https://github.com/owner/blueprint-harness.git"}, mine)

        def command(answer: tuple[int, str]) -> tuple[int, list[str]]:
            probed = []

            def urlopen(request, timeout):
                probed.append(request.full_url)
                return opener({request.full_url: [200]})(request, timeout=timeout)

            def runner(args, body=""):
                self.assertEqual("repos/owner/blueprint-harness", args[1])
                return answer

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return setup_docs.check_link_command(self.root, True, "", urlopen, lambda _: None, runner), probed

        self.assertEqual((0, [url for url in found if url not in mine]), command((0, "true\n")))
        self.assertEqual((0, list(found)), command((0, "false\n")))
        self.assertEqual((2, []), command((1, "HTTP 502")), "a visibility no one read files nothing")


REQUIREMENTS = ".github/setup-gate/site-requirements.txt"


class GateTests(unittest.TestCase):
    """The step that runs the check, read from the workflow beside this directory: its subject, not its findings."""

    workflows = Path(setup_docs.__file__).resolve().parents[1] / "workflows"

    def test_the_gates_workflow_checks_the_documents_wherever_a_manifest_is(self) -> None:
        workflow = Path(setup_docs.__file__).resolve().parents[1] / "workflows/gates.yml"
        steps = workflow.read_text(encoding="utf-8").split("\n      - ")
        runs = [step for step in steps if f"run: python {setup_docs.GENERATOR} check\n" in step + "\n"]
        self.assertEqual(len(runs), 1, "gates.yml runs the setup documents' check once")
        self.assertIn(f"hashFiles('{setup_docs.MANIFEST}') != ''", runs[0])
        # The harness's rendered copy is a sync behind the payload's, which its own suite runs instead.
        self.assertIn(f"hashFiles('payload/{setup_docs.GENERATOR}') == ''", runs[0])
        self.assertTrue(
            any("working-directory: .github/setup-gate\n" in step and "python -m unittest" in step
                for step in steps),
            "gates.yml runs this suite")
        scans = [step for step in steps if "run: python .github/setup-gate/setup_coverage.py\n" in step + "\n"]
        self.assertEqual(len(scans), 1, "gates.yml runs the coverage scan once")
        self.assertIn(f"hashFiles('{setup_docs.MANIFEST}') != ''", scans[0])
        self.assertIn(f"hashFiles('payload/{setup_docs.GENERATOR}') == ''", scans[0])

    def test_a_pull_request_builds_the_site_strictly_wherever_one_is(self) -> None:
        steps = (self.workflows / "gates.yml").read_text(encoding="utf-8").split("\n      - ")
        builds = [step for step in steps if "python -m mkdocs build --strict\n" in step]
        self.assertEqual(len(builds), 1, "gates.yml builds the site once")
        self.assertIn(f"hashFiles('{setup_docs.SITE}') != ''", builds[0])
        self.assertIn(f"pip install --require-hashes --no-deps -r {REQUIREMENTS}\n", builds[0])

    def test_the_site_is_published_from_a_public_main_alone(self) -> None:
        text = "\n".join(line for line in (self.workflows / "setup-site.yml").read_text(encoding="utf-8").splitlines()
                         if not line.lstrip().startswith("#"))
        self.assertNotIn("pull_request", text)
        self.assertIn("if: ${{ !github.event.repository.private && github.ref == 'refs/heads/main' }}", text)
        # The step a target may name under `runner_steps` refuses no hash; the install, off the network, refuses each.
        steps = text.split("\n      - ")
        fetch = next(at for at, step in enumerate(steps) if "python -m pip download " in step)
        self.assertIn(f"sed -E '/^ *--hash=/d; s/ *\\\\$//' {REQUIREMENTS} > ", steps[fetch])
        self.assertNotIn("--require-hashes", steps[fetch])
        self.assertIn(
            '--require-hashes --no-deps --no-index --find-links "$RUNNER_TEMP/site-packages" \\\n',
            steps[fetch + 1])
        self.assertIn(f"            -r {REQUIREMENTS}", steps[fetch + 1])
        self.assertIn("run: python -m mkdocs build --strict\n", text)
        self.assertIn(f"path: {setup_docs.SITE_DIR}\n", text)
        for path in (setup_docs.SITE, f"{setup_docs.DOCS}/**"):
            with self.subTest(path=path):
                self.assertIn(f"      - {path}\n", text)

    def workflow(self, name: str) -> str:
        text = (self.workflows / name).read_text(encoding="utf-8")
        return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))

    def test_the_link_check_runs_weekly_wherever_a_manifest_is_and_files_each_dead_link(self) -> None:
        text = self.workflow("setup-links.yml")
        self.assertIn("  schedule:\n", text)
        self.assertNotIn("pull_request", text)
        self.assertIn(f"if: ${{{{ hashFiles('{setup_docs.MANIFEST}') != '' }}}}", text)
        # The harness runs the payload's generator, a sync ahead of its rendered root's; a target runs its own.
        self.assertIn('if [ -f "payload/$gate/setup_docs.py" ]; then gate="payload/$gate"; fi', text)
        self.assertIn(f"gate={Path(setup_docs.GENERATOR).parent.as_posix()}\n", text)
        self.assertIn('python "$gate/setup_docs.py" links --file --run-url "$RUN_URL"', text)

    def test_the_doctor_checks_each_system_and_is_red_only_when_it_cannot_run(self) -> None:
        text = self.workflow("setup-tools.yml")
        # Only a change to what the doctor reads, or a person, spends three hosted runners.
        for trigger in ("pull_request", "schedule"):
            self.assertNotIn(trigger, text)
        self.assertIn("if: ${{ !github.event.repository.private }}", text)
        systems = {"ubuntu-latest": "linux", "windows-latest": "windows", "macos-latest": "macos"}
        self.assertIn(f"os: [{', '.join(systems)}]", text)
        self.assertEqual(set(systems.values()), {name for name, _, _ in setup_docs.SYSTEMS})
        self.assertIn("shell: bash", text)
        # Started by the script a new machine starts it by, on each system.
        self.assertIn('if [ -f "payload/$gate/doctor.py" ]; then gate="payload/$gate"; fi', text)
        self.assertIn('set -- powershell -ExecutionPolicy Bypass -File "$gate/doctor.ps1"', text)
        self.assertIn('set -- bash "$gate/doctor.sh"', text)
        self.assertIn('"$@" check --json > setup-doctor.json || [ $? -eq 1 ]', text)
        self.assertIn("python -m json.tool setup-doctor.json", text)
        for path in (
            f"{Path(setup_docs.MANIFEST).parent.as_posix()}/**",
            ".github/setup-gate/**",
            "payload/.github/setup-gate/**"
        ):
            with self.subTest(path=path):
                self.assertIn(f"      - {path}\n", text)

    def test_the_site_requirements_pin_both_packages_and_hash_every_one(self) -> None:
        text = (self.workflows.parents[1] / REQUIREMENTS).read_text(encoding="utf-8")
        packages = re.findall(r"^([a-z0-9-]+)==\S+ \\$", text, flags=re.MULTILINE)
        self.assertTrue({"mkdocs", "mkdocs-material"} <= set(packages), packages)
        for block in re.split(r"\n(?=[a-z0-9-]+==)", text.split("\n\n", 1)[1]):
            with self.subTest(package=block.split("==")[0]):
                self.assertIn("--hash=sha256:", block)


if __name__ == "__main__":
    unittest.main()
