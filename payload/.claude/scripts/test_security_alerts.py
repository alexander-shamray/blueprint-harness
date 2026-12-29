"""security_alerts.py and its two helpers: an open alert is one issue a cause, and a scan that did not read is named.

What is judged runs in process over a GitHub kept in memory. What the helpers read and write runs whole, in a scratch
checkout with a `gh` stub first on PATH, which answers from files and keeps the issues it is told to file.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import dispatch_board
import dispatch_run
import issue_filing
import security_alerts as sa
from review_helpers import BASH, SCRIPTS, setUpModule, temp_root  # noqa: F401

REPO, HEAD = "o/shop", "a" * 40
RULE = "py/clear-text-logging"
HOSTILE = "HOSTILE $(touch pwned)"
RUN = "20261224-000000"
REFUSED = "gh: Resource not accessible by personal access token (HTTP 403)"
GH = r"""#!/usr/bin/env bash
here=$(cd "$(dirname "$0")" && pwd)
printf '%s\n' "$*" >> "$here/log"
filter=.
for ((i = 1; i < $#; i++)); do [ "${!i}" != --jq ] || { next=$((i + 1)); filter="${!next}"; }; done
answer() {
  [ ! -e "$here/$1.fails" ] || { cat "$here/$1.fails" >&2; exit 1; }
  jq -rc "$filter" < "$here/$1"
}
# Over stdin: gh-issue-create.sh turns off the conversion of a path among `gh`'s arguments, and so among jq's here.
change() { jq "$@" < "$here/issues" > "$here/next" && mv "$here/next" "$here/issues"; }
case "$*" in
  "repo view"*) answer repo ;;
  "api repos/o/shop/commits/main "*) answer head ;;
  *code-scanning/alerts*) answer code ;;
  *code-scanning/analyses*) answer scans ;;
  *dependabot/alerts*) answer dependabot ;;
  *secret-scanning/alerts*) answer secret ;;
  "label list"*) printf '%s\n' security critical high medium low harness code documentation test ;;
  "issue list"*) answer issues ;;
  "issue create"*)
    body=$(cat); number=$(jq '(map(.number) | max // 0) + 1' < "$here/issues" | tr -d '\r')
    change --arg title "$6" --arg body "$body" --argjson number "$number" '. + [{number: $number, title: $title,
      body: $body, state: "OPEN", stateReason: "", closedAt: null, author: {login: "o"}, comments: [], labels: []}]'
    echo "https://github.com/o/shop/issues/$number" ;;
  "issue reopen"*) change --argjson number "$3" 'map(if .number == $number then .state = "OPEN" else . end)' ;;
  "issue comment"*) body=$(cat); change --arg body "$body" --argjson number "$3" \
    'map(if .number == $number then .comments += [{author: {login: "o"}, body: $body}] else . end)' ;;
  *) echo "stub gh: unexpected: $*" >&2; exit 99 ;;
esac
"""


def code_alert(number, rule=RULE, path="src/a.py", severity="high"):
    return {
        "number": number,
        "state": "open",
        "tool": {"name": "CodeQL"},
        "rule": {"id": rule, "security_severity_level": severity, "severity": "error", "description": HOSTILE},
        "most_recent_instance": {
            "category": "/language:python",
            "message": {"text": HOSTILE},
            "location": {"path": path, "start_line": 3}}}


def package_alert(number, package="minimatch"):
    return {
        "number": number,
        "dependency": {"package": {"ecosystem": "npm", "name": package}, "manifest_path": "package-lock.json"},
        "security_vulnerability": {"severity": "high"},
        "security_advisory": {"ghsa_id": "GHSA-HOSTILE", "summary": HOSTILE, "description": HOSTILE}}


def raw_issue(number, body, state="OPEN", author="o", comments=()):
    return {
        "number": number,
        "title": "An issue",
        "body": body,
        "state": state,
        "stateReason": "",
        "closedAt": None,
        "author": {"login": author},
        "comments": [{"author": {"login": who}, "body": text} for who, text in comments]}


def address(number, kind="code-scanning", repo=REPO):
    return f"https://github.com/{repo}/security/{kind}/{number}"


def ago(**spent):
    return f"{datetime.now(timezone.utc) - timedelta(**spent):%Y-%m-%dT%H:%M:%SZ}"


class InMemory(unittest.TestCase):
    """The survey over what gh-security-alerts.sh would print, its writes applied to the same issues."""

    def setUp(self):
        self.root, self.acts = Path(temp_root(self)).resolve(), []
        self.code, self.dependabot, self.issues = [], [], []
        for patch in (
            mock.patch.object(sa, "github", self.github),
            mock.patch.object(sa, "_run", self.write),
            mock.patch.object(sa, "managed_files", lambda root: {".github/gate.py"}),
            mock.patch.object(issue_filing, "create", self.create)
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def github(self, root):
        read = {"state": "read", "why": ""}
        return {
            "repo": REPO,
            "visibility": "PUBLIC",
            "code": {**read, "alerts": self.code},
            "dependabot": {**read, "alerts": self.dependabot},
            "secret": {**read, "open": 0},
            "issues": self.issues}

    def alert(self, number, rule=RULE, path="src/a.py", severity="high", head=True, tool="CodeQL", **scanned):
        self.code.append({
            "number": number,
            "tool": tool,
            "rule": rule,
            "severity": severity,
            "path": path,
            "line": 3,
            "scan": {"at": ago(**scanned), "head": head} if scanned else None})

    def package(self, number):
        self.dependabot.append({
            "number": number,
            "tool": "npm",
            "rule": "minimatch",
            "severity": "high",
            "path": "package-lock.json"})

    def issue(self, number, *texts, title="An issue", state="OPEN", reason="", closed=None):
        self.issues.append({
            "number": number,
            "title": title,
            "state": state,
            "reason": reason,
            "closed": closed,
            "texts": list(texts)})

    def create(self, root, repo, text, *labels):
        number = max((each["number"] for each in self.issues), default=0) + 1
        title, _, body = text.split("\n", 2)
        self.acts.append(("file", number, *labels))
        self.issue(number, body, title=title)
        return number, f"https://github.com/{REPO}/issues/{number}"

    def write(self, argv, root, text=None):
        self.acts.append(tuple(argv[-3:] if argv[-3] == "tasks" else argv[-2:]))
        if text is not None:
            held = next(each for each in self.issues if each["number"] == int(argv[-1]))
            held["texts"].append(text)
            held["state"] = "OPEN"

    def place(self, **options):
        lines, whole = sa.survey(self.root, **options)
        self.assertTrue(whole, lines)
        return lines[1:]


class OneIssueACause(InMemory):
    def test_an_alert_is_named_with_its_place_and_its_severity(self):
        self.alert(61, severity="medium")
        self.alert(62, path=".github/gate.py")
        self.package(4)
        self.assertEqual([f"filed #1 `{RULE}` high: alerts 61, 62", "filed #2 `minimatch` high: alert 4"], self.place())
        self.assertEqual(
            [
                ("file", 1, "security", "high", "code", "hand"),
                ("tasks", "place", "1"),
                ("file", 2, "security", "high", "code", "hand"),
                ("tasks", "place", "2")],
            self.acts)
        code, package = (each["texts"][0] for each in self.issues)
        for said in (address(61), "`src/a.py:3`, medium", "`.github/gate.py:3`, high; the harness's file"):
            self.assertIn(said, code)
        self.assertIn("`package-lock.json`, high", package)

    def test_two_rules_or_two_scanners_are_two_causes(self):
        self.alert(61)
        self.alert(62, rule="py/other", severity="warning", path="docs/a.md")
        self.alert(63, tool="Semgrep", severity=None, path=".claude/hooks/a.py")
        self.place()
        self.assertEqual(
            [("high", "code"), ("low", "documentation"), ("low", "harness")],
            [act[3:5] for act in self.acts if act[0] == "file"])

    def test_a_new_alert_of_a_tracked_cause_is_named_on_its_issue_once(self):
        self.alert(61)
        self.place()
        self.alert(63, path="src/b.py")
        self.assertEqual([f"named on #1 `{RULE}` high: alert 63"], self.place())
        self.assertIn(address(63), self.issues[0]["texts"][1])
        self.assertEqual([f"tracked #1 `{RULE}` high: alerts 61, 63"], self.place())
        self.assertEqual(1, len(self.issues))

    def test_what_one_text_has_no_room_for_the_next_read_names(self):
        for number in range(1, 4):
            self.alert(number)
        with mock.patch.object(sa, "NAMED_AT_ONCE", 2):
            self.place()
            self.assertIn("and 1 more", self.issues[0]["texts"][0])
            self.assertEqual([f"named on #1 `{RULE}` high: alert 3"], self.place())

    def test_an_issue_filed_by_hand_takes_the_cause(self):
        self.alert(61)
        self.issue(7, f"Two are open, both `{RULE}`.", title="Code-scanning alerts 61 and 62 are open")
        self.assertEqual([f"named on #7 `{RULE}` high: alert 61"], self.place())

    def test_an_issue_that_only_quotes_the_rule_or_another_repositorys_alert_takes_nothing(self):
        self.alert(61)
        self.issue(7, f"`{RULE}` is noisy.", title="A noisy rule")
        self.issue(8, address(61, repo="o/other"))
        self.assertEqual([f"filed #9 `{RULE}` high: alert 61"], self.place())

    def test_an_issue_github_does_not_list_yet_is_not_filed_twice(self):
        self.alert(61)
        self.place()
        self.issues.clear()
        self.assertEqual([f"tracked #1 `{RULE}` high: filed just now"], self.place())
        later = datetime.now(timezone.utc) + sa.LISTED + timedelta(minutes=1)
        with mock.patch.object(sa, "datetime", mock.Mock(wraps=datetime, now=lambda zone: later)):
            self.assertEqual([f"filed #1 `{RULE}` high: alert 61"], self.place())

    def test_a_filing_that_failed_is_said_and_the_next_cause_still_filed(self):
        self.alert(61)
        self.package(4)
        create = mock.Mock(side_effect=[issue_filing.NotFiled("no label"), (5, "")])
        with mock.patch.object(issue_filing, "create", create):
            lines, whole = sa.survey(self.root)
        self.assertEqual(
            [f"not done, filed `{RULE}` high: alert 61: no label", "filed #5 `minimatch` high: alert 4"],
            lines[1:])
        self.assertFalse(whole)
        self.assertEqual(
            [f"filed #1 `{RULE}` high: alert 61", "tracked #5 `minimatch` high: filed just now"],
            self.place())

    def test_a_filing_whose_answer_was_lost_waits_until_github_would_list_it(self):
        self.alert(61)
        with mock.patch.object(issue_filing, "create", side_effect=sa.Refusal("whether it was filed is not known")):
            sa.survey(self.root)
        waits = f"waits `{RULE}` high: it may have been filed just now, and GitHub lists no issue yet"
        self.assertEqual([waits], self.place())
        self.assertEqual([], self.acts)
        later = datetime.now(timezone.utc) + sa.LISTED + timedelta(minutes=1)
        with mock.patch.object(sa, "datetime", mock.Mock(wraps=datetime, now=lambda zone: later)):
            self.assertEqual([f"filed #1 `{RULE}` high: alert 61"], self.place())

    def test_a_filing_whose_answer_was_lost_is_tracked_once_github_lists_it(self):
        self.alert(61)

        def filed_and_lost(*args):
            self.create(*args)
            raise sa.Refusal("whether it was filed is not known")
        with mock.patch.object(issue_filing, "create", filed_and_lost):
            sa.survey(self.root)
        self.assertEqual([f"tracked #1 `{RULE}` high: alert 61"], self.place())
        self.assertEqual(1, len(self.acts))

    def test_read_files_nothing_and_keeps_nothing(self):
        self.alert(61)
        self.assertEqual([f"would be filed `{RULE}` high: alert 61"], self.place(write=False))
        self.assertEqual(([], []), (self.acts, list(self.root.iterdir())))


class AnAlertThatStands(InMemory):
    def closed(self, kind="code-scanning", number=61, reason="COMPLETED", **spent):
        self.issue(7, address(number, kind), state="CLOSED", reason=reason, closed=ago(**spent or {"hours": 3}))

    def test_one_that_came_back_reopens_its_issue(self):
        self.closed()
        self.alert(61, minutes=5)
        self.alert(63, minutes=5)
        self.assertEqual([f"reopened #7 `{RULE}` high: alerts 61, 63"], self.place())
        self.assertEqual([("reopen", "7"), ("tasks", "sync", "7")], self.acts)
        self.assertIn(address(63), self.issues[0]["texts"][1])
        self.assertEqual([f"tracked #7 `{RULE}` high: alerts 61, 63"], self.place())

    def test_an_issue_reopened_without_its_comment_still_gets_its_row(self):
        self.closed()
        self.alert(61, minutes=5)

        def failing(argv, root, text=None):
            self.acts.append(argv[-3:])
            if text is not None:
                raise sa.Refusal("cannot comment on #7")
        with mock.patch.object(sa, "_run", failing):
            lines, whole = sa.survey(self.root)
        self.assertEqual(
            (False, f"not done, reopened #7 `{RULE}` high: alert 61: cannot comment on #7"),
            (whole, lines[1]))
        self.assertEqual(["tasks", "sync", "7"], self.acts[-1])

    def test_one_no_scan_has_judged_since_waits(self):
        self.closed(minutes=90)
        # Never; before the close; and after it, but of an older commit whose scan was still going.
        for scanned in ({}, {"minutes": 100}, {"minutes": 80, "head": False}):
            with self.subTest(scanned=scanned):
                self.code.clear()
                self.alert(61, **scanned)
                self.assertEqual([f"waits #7 `{RULE}` high: alert 61, not scanned since it closed"], self.place())
        for scanned in ({"minutes": 80}, {"minutes": 10, "head": False}):
            with self.subTest(scanned=scanned):
                self.code.clear()
                self.alert(61, **scanned)
                self.assertIn("would be reopened #7", self.place(write=False)[0])

    def test_a_dependabot_alert_is_given_an_hour(self):
        self.package(4)
        for spent, said in (({"minutes": 20}, "waits #7"), ({"hours": 2}, "would be reopened #7")):
            with self.subTest(spent=spent):
                self.issues.clear()
                self.closed("dependabot", 4, **spent)
                self.assertIn(said, self.place(write=False)[0])

    def test_one_the_owner_closed_as_not_planned_stays_closed(self):
        self.closed(reason="NOT_PLANNED")
        self.alert(61, minutes=5)
        self.assertEqual(
            (
                [f"left #7 `{RULE}` high: closed as not planned with alert 61 open; dismissing it is the "
                 "owner's"],
                []),
            (self.place(), self.acts))

    def test_an_issue_the_cause_has_open_takes_no_alert_the_owner_left_or_a_scan_has_yet_to_judge(self):
        self.closed(reason="NOT_PLANNED")
        self.issue(8, address(62), state="CLOSED", reason="COMPLETED", closed=ago(minutes=5))
        self.alert(61, minutes=90)
        self.alert(62, minutes=90)
        self.alert(70, minutes=90)
        standing = [
            f"left #7 `{RULE}` high: closed as not planned with alert 61 open; dismissing it is the owner's",
            f"waits #8 `{RULE}` high: alert 62, not scanned since it closed"]
        self.assertEqual([*standing, f"filed #9 `{RULE}` high: alert 70"], self.place())
        self.assertEqual([*standing, f"tracked #9 `{RULE}` high: alert 70"], self.place())
        self.assertEqual(1, len(self.issues[2]["texts"]))

    def test_the_last_issue_to_close_is_the_one_that_counts(self):
        self.closed(reason="NOT_PLANNED")
        self.issue(9, address(61), state="CLOSED", reason="COMPLETED", closed=ago(hours=2))
        self.alert(61, minutes=5)
        self.assertEqual([f"reopened #9 `{RULE}` high: alert 61"], self.place())


class Checkout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """The checkout is built once, with the scripts and no suite: only what the stub answers from changes."""
        held = tempfile.TemporaryDirectory(prefix="alerts-")
        cls.addClassCleanup(held.cleanup)
        parent = Path(held.name).resolve()
        cls.root, cls.bin, cls.tasks = parent / "shop", parent / "bin", parent / "todo.md"
        cls.bin.mkdir()
        shutil.copytree(
            SCRIPTS,
            cls.root / ".claude" / "scripts",
            ignore=shutil.ignore_patterns("test_*", "__pycache__"))
        subprocess.run(["git", "init", "-q", str(cls.root)], check=True)
        cls.put(cls.root / ".harness" / "config.json", {"repo": REPO, "task_list": "todo.md"})
        (cls.bin / "gh").write_text(GH, encoding="utf-8", newline="\n")
        (cls.bin / "gh").chmod(0o755)

    def setUp(self):
        for path in self.bin.iterdir():
            if path.name != "gh":
                path.unlink()
        if (self.root / "artifacts").exists():
            shutil.rmtree(self.root / "artifacts")
        self.tasks.write_text(dispatch_board.EMPTY, encoding="utf-8", newline="\n")
        self.gives(
            repo={"nameWithOwner": REPO, "visibility": "PUBLIC", "defaultBranchRef": {"name": "main"}},
            head={"sha": HEAD},
            code=[],
            dependabot=[],
            secret=[],
            issues=[],
            scans=[{
                "tool": {"name": "CodeQL"},
                "category": "/language:python",
                "commit_sha": HEAD,
                "created_at": ago(minutes=5)}])
        self.argv = []
        path = os.pathsep.join((str(self.bin), os.environ["PATH"]))
        for patch in (
            mock.patch.dict(os.environ, {"PATH": path, "GH_READ_PAUSES": ""}),
            mock.patch.object(sa, "run_bounded", self.child),
            mock.patch.object(issue_filing, "run_bounded", self.child)
        ):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop(dispatch_board.DISPATCHED, None)

    def child(self, argv, *rest):
        self.argv.append([str(part) for part in argv])
        return dispatch_board.run_bounded(argv, *rest)

    @staticmethod
    def put(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8", newline="\n")

    def gives(self, **answers):
        for name, value in answers.items():
            self.put(self.bin / name, value)

    def fails(self, name, said):
        (self.bin / f"{name}.fails").write_text(said + "\n", encoding="utf-8", newline="\n")

    def issues(self):
        return json.loads((self.bin / "issues").read_text(encoding="utf-8"))

    def place(self, whole=True, **options):
        lines, read = sa.survey(self.root, **options)
        self.assertEqual(whole, read, lines)
        return lines

    def calls(self, start):
        log = (self.bin / "log").read_text(encoding="utf-8").splitlines()
        return [line for line in log if line.startswith(start)]


class TheHelpers(Checkout):
    def test_two_alerts_of_one_cause_make_one_issue_and_the_next_night_no_second(self):
        self.gives(code=[code_alert(61), code_alert(62, path="src/b.py")])
        lines = self.place()
        self.assertEqual(
            [
                f"alerts {REPO}: code scanning 2 open, Dependabot 0 open, secret scanning 0 open",
                f"filed #1 `{RULE}` high: alerts 61, 62"],
            lines)
        self.assertEqual(f"Code scanning alert open on main: `{RULE}`", self.issues()[0]["title"])
        self.assertIn("--label security --label high --label code", self.calls("issue create")[0])
        self.assertIn("| 1 |", self.tasks.read_text(encoding="utf-8"))
        self.assertEqual([f"tracked #1 `{RULE}` high: alerts 61, 62"], self.place()[1:])
        self.assertEqual(1, len(self.issues()))

    def test_only_the_owners_texts_and_the_newest_scan_of_an_alerts_own_code_reach_the_judge(self):
        old = {
            "tool": {"name": "CodeQL"},
            "category": "/language:python",
            "commit_sha": "b" * 40,
            "created_at": ago(days=2)}
        self.gives(
            code=[code_alert(61)],
            issues=[
                raw_issue(7, address(61), author="stranger"),
                raw_issue(8, "Mine.", comments=[("stranger", "x"), ("O", "y")])],
            scans=[
                old,
                *json.loads((self.bin / "scans").read_text(encoding="utf-8")),
                {**old, "category": "/language:csharp", "created_at": ago(minutes=1)}])
        found = sa.github(self.root)
        self.assertEqual([(8, ["Mine.", "y"])], [(each["number"], each["texts"]) for each in found["issues"]])
        self.assertTrue(found["code"]["alerts"][0]["scan"]["head"])

    def test_the_reader_tells_no_scan_from_one_it_could_not_read(self):
        self.gives(secret=[{"number": 1, "secret": HOSTILE, "secret_type": HOSTILE}])
        self.fails("code", REFUSED)
        self.fails("dependabot", "gh: Not Found (HTTP 404)")
        found = sa.github(self.root)
        self.assertEqual(
            (
                "unread",
                "the token may not read it: that takes the repository permission Code scanning "
                "alerts, read"),
            (found["code"]["state"], found["code"]["why"]))
        self.assertEqual(("unread", "GitHub answered 404"), (found["dependabot"]["state"], found["dependabot"]["why"]))
        self.assertEqual({"state": "read", "why": "", "open": 1}, found["secret"])
        self.fails("code", "gh: no analysis found (HTTP 404)")
        self.fails("dependabot", "gh: Dependabot alerts are disabled for this repository. (HTTP 403)")
        self.fails("secret", "dial tcp: i/o timeout")
        found = sa.github(self.root)
        self.assertEqual(
            [("off", ""), ("off", ""), ("unread", "GitHub did not answer")],
            [(found[name]["state"], found[name]["why"]) for name in ("code", "dependabot", "secret")])

    def test_alerts_whose_scans_or_issues_do_not_read_file_nothing(self):
        self.gives(code=[code_alert(61)])
        self.fails("scans", REFUSED)
        self.assertIn("when it last scanned could not be read", self.place(whole=False)[1])
        self.fails("issues", "gh: Server Error (HTTP 500)")
        lines = self.place(whole=False)
        self.assertEqual(1, len(lines))
        self.assertIn("unread: the alerts of shop, not known to be clean", lines[0])
        self.assertEqual([], self.issues())

    def test_the_writer_reopens_first_and_refuses_any_other_shape(self):
        def write(*args, text="A text.\n"):
            return subprocess.run(
                [BASH, ".claude/scripts/gh-issue-alert.sh", *args],
                cwd=self.root,
                input=text,
                capture_output=True,
                text=True,
                encoding="utf-8").returncode
        for args, text in (
            (("close", "7"), "x"),
            (("comment", "07"), "x"),
            (("comment", "-R"), "x"),
            (("reopen",), "x"),
            (("comment", "7"), " \n")
        ):
            with self.subTest(args=args):
                self.assertEqual(2, write(*args, text=text))
        self.assertFalse((self.bin / "log").exists())
        self.gives(issues=[raw_issue(7, "Mine.", state="CLOSED")])
        self.assertEqual(0, write("reopen", "7"))
        self.assertEqual(("OPEN", "A text."), (self.issues()[0]["state"], self.issues()[0]["comments"][0]["body"]))


class WhatCannotBeRead(InMemory):
    """What is said of a scan by its state; how the helper tells the states apart is `TheHelpers`'s."""

    def github(self, root):
        found = super().github(root)
        found["visibility"] = self.visibility
        for name, (state, why) in self.states.items():
            found[name].update(state=state, why=why)
        return found

    def said(self, whole=True, visibility="PUBLIC", **states):
        self.visibility, self.states = visibility, states
        lines, read = sa.survey(self.root)
        self.assertEqual(whole, read, lines)
        return lines

    def test_a_scan_that_does_not_read_is_named_and_not_taken_for_clean(self):
        for name, what in (("code", "code scanning"), ("dependabot", "Dependabot alerts")):
            for _ in range(2):
                with self.subTest(name=name):
                    lines = self.said(whole=False, **{name: ("unread", "GitHub answered 404")})
                    self.assertIn(f"{what.removesuffix(' alerts')} unread", lines[0])
                    self.assertEqual(
                        [f"unread: {what} of {REPO}, not known to be clean: GitHub answered 404"],
                        lines[1:])

    def test_a_public_repository_with_no_scan_is_named_each_time_and_a_private_one_once(self):
        off = {"code": ("off", ""), "dependabot": ("off", "")}
        dependabot = f"no scan: {REPO} has its Dependabot alerts turned off"
        for _ in range(2):
            lines = self.said(**off)
            self.assertIn("code scanning none here, Dependabot none here", lines[0])
            self.assertEqual([f"no scan: {REPO} is public and has no code scanning", dependabot], lines[1:])
        self.assertIn("the owner's paid setting", self.said(visibility="PRIVATE", **off)[2])
        self.assertEqual([dependabot], self.said(visibility="PRIVATE", **off)[1:])

    def test_secret_scanning_is_said_once_with_what_it_needs(self):
        secret = "unread", "that takes a permission"
        self.assertIn("that takes a permission. Granting it is the owner's", self.said(secret=secret)[1])
        self.assertEqual(
            [f"alerts {REPO}: code scanning 0 open, Dependabot 0 open, secret scanning unread"],
            self.said(secret=secret))


class TheTextIsData(Checkout):
    def test_an_alerts_text_reaches_no_command_line_and_no_issue(self):
        self.gives(
            code=[
                code_alert(61),
                code_alert(62, rule=f"x`{HOSTILE}`", path=f"src/{HOSTILE}.py"),
                code_alert(63, rule="-x --title=HOSTILE")],
            dependabot=[package_alert(4, package=HOSTILE)])
        lines = self.place()
        self.assertEqual(4, len(self.issues()))
        said = "\n".join([
            *lines,
            *(part for argv in self.argv for part in argv),
            *self.calls(""),
            (self.bin / "issues").read_text(encoding="utf-8")])
        self.assertNotIn("HOSTILE", said)
        self.assertIn("`unnamed-", said)
        self.assertEqual([], [path for path in self.root.parent.rglob("pwned")])

    def test_a_private_targets_name_is_not_published(self):
        self.addCleanup((self.bin / "gh").write_text, GH, encoding="utf-8", newline="\n")
        self.addCleanup((self.root / "targets.json").unlink)
        self.addCleanup(shutil.rmtree, self.root.parent / ".private")
        self.put(
            self.root.parent / ".private" / "harness-targets.json",
            [{"repo": "o/vault", "config": {"repo": "o/vault"}}])
        self.put(self.root / "targets.json", [])
        stub = GH.replace('"repo view"*)', '"repo view o/vault"*) echo PRIVATE ;;\n  "repo view"*)')
        (self.bin / "gh").write_text(stub, encoding="utf-8", newline="\n")
        self.gives(code=[code_alert(61, path="src/vault/a.py")])
        self.assertIn("not done, filed", self.place(whole=False)[1])
        self.gives(issues=[raw_issue(7, f"Cause: `code-scanning` `CodeQL` `{RULE}`")])
        self.assertIn("not done, named on #7", self.place(whole=False)[1])
        self.assertEqual([], self.calls("issue c"))


class TheNight(Checkout):
    def setUp(self):
        super().setUp()
        self.directory = dispatch_run.run_dir(self.root, RUN)
        self.put(self.directory / "state.json", {"groups": {}})

    def test_the_run_keeps_the_lines_and_what_was_filed(self):
        self.gives(code=[code_alert(61)])
        self.place(run=RUN)
        self.assertEqual([1], dispatch_run.load_state(self.directory)["placed"])
        self.assertEqual(
            [
                f"alerts {REPO}: code scanning 1 open, Dependabot 0 open, secret scanning 0 open",
                f"filed #1 `{RULE}` high: alert 61"],
            dispatch_run._security_lines(self.directory))
        self.place(run=RUN)
        self.assertEqual(1, len(dispatch_run._security_lines(self.directory)))

    def test_a_night_that_read_none_says_so(self):
        self.assertEqual(["alerts: not read by this night"], dispatch_run._security_lines(self.directory))
        report = dispatch_run.report(self.root, RUN, self.tasks, datetime.now().date(), frozenset, frozenset)
        self.assertIn("alerts: not read by this night", report[report.index("## Left in the backlog"):])

    def main(self, *argv, at=None):
        err, before = io.StringIO(), os.getcwd()
        os.chdir(at or self.root)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                return sa.main(argv), err.getvalue()
        finally:
            os.chdir(before)

    def test_only_the_main_checkout_of_a_session_that_is_no_executor_places(self):
        self.assertEqual((0, ""), self.main("place", "--run", RUN))
        self.assertIn("was never started", self.main("place", "--run", "20261224-000001")[1])
        self.assertIn("from the main checkout", self.main("place", at=self.root / ".claude")[1])
        with mock.patch.dict(os.environ, {dispatch_board.DISPATCHED: "1"}):
            self.assertEqual(2, self.main("place")[0])


if __name__ == "__main__":
    unittest.main()
