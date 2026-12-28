"""The switch's refusals, its order on and off, its silence about the token, and compose.yml agreeing with it."""

import base64
import contextlib
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("ci_runner", HERE / "ci-runner.py")
ci_runner = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ci_runner)

sys.path.insert(0, str(HERE))
import prune_caches  # noqa: E402

# Windows lists WSL's `bash` as well, which may have no Linux behind it.
BASH = shutil.which("bash") or ""
TOKEN = "github_pat_SECRET_SWITCH_TOKEN"
REGISTRATION = "SECRET_REGISTRATION_TOKEN"
# The repositories the switch serves here are invented: this suite is public, and the real ones are the owner's list's.
NAMES = ("secret-shop", "secret-till")
NAME = NAMES[0]
BACKEND, FRONTEND = (f"{ci_runner.OWNER}/{name}" for name in NAMES)
PLATFORM = f"https://github.com/acme/platform.git#{'d' * 40}"
CHECKOUT, PYTHON = f"actions/checkout@{'a' * 40}", f"actions/setup-python@{'b' * 40}"


def setUpModule():
    patch = mock.patch.object(ci_runner, "repositories", lambda: NAMES)
    patch.start()
    unittest.addModuleCleanup(patch.stop)


class FakeGitHub:
    """GitHub as the switch sees it, writing each call into one log shared with the fake docker."""

    def __init__(
        self,
        log: list,
        private: bool = True,
        listed: bool = True,
        online_after: int = 1,
        public: tuple[str, ...] = (),
        container: str = "absent",
        dies: bool = False,
        started: bool = False,
        jobs: tuple[int, ...] = (),
        readable: int | None = None,
        pins: tuple[str, ...] | None = (CHECKOUT, PYTHON),
        missing: tuple[str, ...] = (),
        used: float | Exception = 0,
        mounted: tuple[str, ...] = (),
        uncarried: bool = False,
        left: tuple[str, ...] = (),
        unwritable: bool = False,
        stale: bool = False,
        lives: int | None = None,
        breaks: str = ""
    ) -> None:
        self.log, self.private, self.listed, self.public = log, private, listed, public
        self.online_after = online_after
        self.polls = 0
        self.started = started
        # What each drain pass reads as the jobs still wanting the runner, then none.
        self.jobs = list(jobs)
        # How many jobs reads succeed before GitHub answers 403, as for a token without Actions: read; None for all.
        self.readable = readable
        # The state `docker compose ps` reports, which `up` makes running, or exited where the runner dies at once.
        self.container, self.dies = container, dies
        # The actions the workflows pin, None where the token cannot read them, and those whose archive does not come.
        self.pins, self.missing = pins, missing
        # Where the container that is there has a mount, and whether what it holds elsewhere cannot be copied out.
        self.mounted, self.uncarried = mounted, uncarried
        # The services that still have a container, and whether the token may not write the variable.
        self.left, self.unwritable = left, unwritable
        # Whether GitHub lists the last session as online whatever the container does, how many reads of a started
        # container find it running before it dies, and the one step that fails.
        self.stale, self.lives, self.breaks = stale, lives, breaks
        # The minutes each private target used this month, or what reading them raises.
        self.used = used

    def read(self, path):
        self.log.append(("read", path))
        if isinstance(self.used, Exception):
            raise self.used
        asked = dict(part.split("=") for part in path.partition("?")[2].split("&"))
        return {
            "timePeriod": {key: int(asked[key]) for key in ("year", "month", "day") if key in asked},
            "usageItems": [{
                "product": "Actions",
                "unitType": "Minutes",
                "grossQuantity": self.used,
                "grossAmount": self.used * 0.006,
                "netAmount": 0}]}

    def is_private(self, repo):
        self.log.append(("is_private", repo))
        return self.private and repo not in self.public

    def runner_status(self, repo, name):
        self.log.append(("runner_status", repo, name))
        if self.started and self.breaks == "poll":
            raise ci_runner.Failed("GET /actions/runners: GitHub answered 502")
        if self.stale:
            return "online"
        if not self.started:
            return "offline" if self.listed else None
        self.polls += 1
        return "online" if self.polls >= self.online_after else "offline"

    def label_jobs(self, repo):
        self.log.append(("label_jobs", repo))
        if self.readable is not None:
            if not self.readable:
                raise ci_runner.Failed(f"GET /repos/{repo}/actions/runs?status=queued&per_page=100: GitHub answered 403")
            self.readable -= 1
        return self.jobs.pop(0) if self.jobs else 0

    def registration_token(self, repo):
        self.log.append(("registration_token", repo))
        if self.breaks == "token":
            raise ci_runner.Failed("POST /registration-token: GitHub answered 502")
        return REGISTRATION

    def variable(self, repo, name=ci_runner.VARIABLE):
        return None

    def set_variable(self, repo, *named):
        self.log.append(("set_variable", repo, *named))

    def delete_variable(self, repo, *named):
        self.log.append(("delete_variable", repo, *named))
        if self.unwritable:
            raise ci_runner.Failed("DELETE: GitHub answered 403")

    def action_pins(self, repo):
        self.log.append(("action_pins", repo))
        if self.pins is None:
            raise ci_runner.Failed(f"GET /repos/{repo}/git/trees/HEAD?recursive=1: GitHub answered 403")
        return list(self.pins)

    def checkout_pins(self, repo):
        self.log.append(("checkout_pins", repo))
        if self.pins is None:
            raise ci_runner.Failed(f"GET /repos/{repo}/git/trees/HEAD?recursive=1: GitHub answered 403")
        return [PLATFORM] if self.pins else []


def run(argv, github=None, environ=None):
    log: list = []
    fake = github(log) if github else FakeGitHub(log)

    def run_docker(args, env=None):
        log.append(("docker", tuple(args), env))
        if "up" in args and getattr(fake, "breaks", "") == "up":
            raise ci_runner.Failed("docker compose: exit 1: the image does not build")
        if "up" in args:
            fake.started = True
            fake.container = "exited" if fake.dies else "running"
        if "ps" in args and "{{json .}}" not in args:
            return "".join(f"{name}\n" for name in getattr(fake, "left", ()))
        if args[0] == "stop":
            fake.container = "exited"
        if "ps" in args and getattr(fake, "lives", None) is not None and fake.started:
            fake.lives -= 1
            fake.container = "running" if fake.lives >= 0 else "exited"
        if "ps" in args:
            return "" if fake.container == "absent" else f'{{"ID":"c1","State":"{fake.container}"}}\n'
        if args[0] == "inspect":
            return "".join(f"{path}\n" for path in fake.mounted)
        if "carry" in args:
            if fake.uncarried:
                raise ci_runner.Failed("docker run: exit 1: no space left on device")
            return "carried /root/.npm\n"
        if args[0] == "run":
            return "".join(f"missing {pin} curl: (28) stalled\n" if pin in fake.missing else f"fetched {pin}\n"
                           for pin in args[args.index("fetch") + 2:])
        return ""

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ci_runner.main(
            argv,
            environ={"CI_RUNNER_TOKEN": TOKEN} if environ is None else environ,
            make_github=lambda token: fake,
            run_docker=run_docker,
            sleep=lambda s: None,
            clock=iter(range(0, 10_000, 5)).__next__)
    return code, log, out.getvalue() + err.getvalue()


@contextlib.contextmanager
def holding(files):
    """The real client over a repository `r` whose default branch holds `files`, and the answers it is given."""
    tree = [{"type": "blob", "path": path, "sha": str(n)} for n, path in enumerate(files)]
    answers = {f"/repos/r/git/blobs/{n}": {"content": base64.encodebytes(text.encode()).decode()}
               for n, text in enumerate(files.values())}
    answers["/repos/r/git/trees/HEAD?recursive=1"] = {"truncated": False, "tree": tree}
    github = ci_runner.GitHub(TOKEN)
    with mock.patch.object(github, "_call", side_effect=lambda method, path, body=None: (200, answers[path])):
        yield github, answers


def kinds(log):
    return [entry[0] if entry[0] != "docker" else "docker " + entry[1][entry[1].index("--file") + 2]
            if "--file" in entry[1] else "docker " + entry[1][0] for entry in log]


class RefusalTest(unittest.TestCase):
    def test_no_token_refuses_before_anything_runs(self):
        for environ in ({}, {"CI_RUNNER_TOKEN": "  "}):
            code, log, text = run(["on", BACKEND], environ=environ)
            self.assertEqual(2, code)
            self.assertEqual([], log)
            self.assertIn("CI_RUNNER_TOKEN", text)

    def test_a_repository_compose_runs_no_runner_for_is_refused(self):
        code, log, text = run(["on", "alexander-shamray/blueprint-backend"])
        self.assertEqual((2, []), (code, log))
        self.assertIn("gives it no runner", text)

    def test_a_public_repository_is_refused_before_any_runner_starts(self):
        # The public one second: the first, private, must not have been started either.
        code, log, text = run(["on", BACKEND, FRONTEND], github=lambda log: FakeGitHub(log, public=(FRONTEND,)))
        self.assertEqual(2, code)
        self.assertEqual(["is_private", "is_private"], kinds(log))
        self.assertIn("is public", text)

    def test_an_unknown_command_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            ci_runner.main(["start", BACKEND], environ={"CI_RUNNER_TOKEN": TOKEN})
        self.assertEqual(2, raised.exception.code)

    def test_on_and_off_name_what_they_turn_and_status_reads_every_runner(self):
        for command in ("on", "off"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                ci_runner.main([command], environ={"CI_RUNNER_TOKEN": TOKEN})
            self.assertEqual(2, raised.exception.code)
        code, log, _ = run(["status"])
        self.assertEqual((0, [BACKEND, FRONTEND]), (code, [e[1] for e in log if e[0] == "runner_status"]))

    def test_a_bare_name_resolves_to_the_owners_repository(self):
        self.assertEqual((BACKEND, NAME), ci_runner.resolve(NAME, NAMES))


class OrderTest(unittest.TestCase):
    def test_on_starts_the_runner_and_sets_the_variable_only_once_it_is_online(self):
        code, log, _ = run(["on", BACKEND], github=lambda log: FakeGitHub(log, online_after=3))
        self.assertEqual(0, code)
        order = kinds(log)
        self.assertLess(order.index("docker up"), order.index("set_variable"))
        after_up = order[order.index("docker up"):order.index("set_variable")]
        self.assertEqual(3, after_up.count("runner_status"))
        self.assertEqual("set_variable", order[-1])

    def test_a_runner_never_online_leaves_the_variable_unset_even_where_an_earlier_on_set_it(self):
        code, log, text = run(["on", BACKEND], github=lambda log: FakeGitHub(log, online_after=10**9))
        self.assertEqual(1, code)
        self.assertNotIn("set_variable", kinds(log))
        self.assertEqual("delete_variable", kinds(log)[-1])
        self.assertIn("CI_RUNS_ON is unset", text)

    def test_a_runner_already_online_is_left_running_and_only_the_variable_is_set(self):
        code, log, _ = run(
            ["on", BACKEND],
            github=lambda log: FakeGitHub(log, container="running", online_after=0, started=True))
        self.assertEqual(0, code)
        self.assertEqual(
            [
                "is_private",
                "runner_status",
                "docker ps",
                "action_pins",
                "docker run",
                "checkout_pins",
                "docker run",
                "docker run",
                "set_variable"],
            kinds(log))

    def test_a_runner_whose_container_dies_is_not_waited_on(self):
        code, log, text = run(["on", BACKEND], github=lambda log: FakeGitHub(log, online_after=10**9, dies=True))
        self.assertEqual(1, code)
        # One poll of GitHub after the start, not the sixty the wait's bound allows.
        self.assertEqual(2, kinds(log).count("runner_status"))
        self.assertEqual("delete_variable", kinds(log)[-1])
        self.assertIn("its container is exited", text)

    def test_an_online_the_last_session_left_is_not_taken_for_the_new_runners(self):
        # A container that dies at once, and one that is still up when GitHub is first asked.
        for died in ({"dies": True}, {"lives": 1}):
            with self.subTest(died=died):
                code, log, text = run(["on", BACKEND], github=lambda log: FakeGitHub(log, stale=True, **died))
                self.assertEqual(1, code)
                self.assertNotIn("set_variable", kinds(log))
                self.assertEqual("delete_variable", kinds(log)[-1])
                self.assertIn("its container is exited", text)
        code, log, _ = run(["on", BACKEND], github=lambda log: FakeGitHub(log, stale=True))
        self.assertEqual((0, "set_variable"), (code, kinds(log)[-1]))

    def test_any_step_that_fails_once_the_runner_is_being_replaced_unsets_the_variable(self):
        for step in ("token", "up", "poll"):
            with self.subTest(step=step):
                code, log, text = run(["on", BACKEND], github=lambda log: FakeGitHub(log, breaks=step))
                self.assertEqual((1, "delete_variable"), (code, kinds(log)[-1]))
                self.assertIn("CI_RUNS_ON is unset", text)
        _, _, text = run(["on", BACKEND], github=lambda log: FakeGitHub(log, breaks="up", unwritable=True))
        self.assertIn("does not build", text)
        self.assertIn("CI_RUNS_ON may still be set", text)

    def test_the_registration_token_reaches_docker_in_its_environment_alone(self):
        _, log, _ = run(["on", BACKEND])
        up = next(entry for entry in log if entry[0] == "docker" and "up" in entry[1])
        self.assertEqual({"RUNNER_TOKEN": REGISTRATION}, up[2])
        self.assertNotIn(REGISTRATION, " ".join(up[1]))
        self.assertNotIn(TOKEN, repr(log))

    def test_a_registration_github_no_longer_lists_is_cleared_before_the_runner_starts(self):
        _, log, _ = run(["on", BACKEND], github=lambda log: FakeGitHub(log, listed=False))
        order = kinds(log)
        self.assertEqual(
            [
                "is_private",
                "runner_status",
                "docker ps",
                "docker rm",
                "docker volume",
                "registration_token",
                "docker up"],
            order[:7])
        volume = next(entry[1] for entry in log if entry[0] == "docker" and entry[1][0] == "volume")
        self.assertEqual(("volume", "rm", "--force", f"ci-runner_{NAME}"), volume)

    def test_a_listed_registration_is_kept(self):
        _, log, _ = run(["on", BACKEND])
        self.assertNotIn("docker volume", kinds(log))
        self.assertNotIn("docker rm", kinds(log))

    def test_off_reads_the_jobs_then_deletes_the_variable_before_it_stops_the_runner(self):
        code, log, _ = run(["off", BACKEND, FRONTEND], github=lambda log: FakeGitHub(log, container="exited"))
        self.assertEqual(0, code)
        self.assertEqual(
            ["is_private", "label_jobs", "delete_variable", "docker stop"] * 2,
            [kind for kind in kinds(log) if kind != "docker ps"])

    def test_off_stops_a_running_runner_only_once_no_job_wants_it(self):
        code, log, _ = run(["off", BACKEND], github=lambda log: FakeGitHub(log, container="running", jobs=(2, 2, 1)))
        self.assertEqual(0, code)
        order = [kind for kind in kinds(log) if kind != "docker ps"]
        self.assertEqual(
            ["is_private", "label_jobs", "delete_variable", "label_jobs", "label_jobs", "label_jobs", "docker stop"],
            order)

    def test_off_with_a_token_that_cannot_read_the_jobs_changes_nothing(self):
        code, log, text = run(["off", BACKEND], github=lambda log: FakeGitHub(log, container="running", readable=0))
        self.assertEqual(1, code)
        self.assertEqual(["docker ps", "is_private", "label_jobs"], kinds(log))
        self.assertIn("nothing changed", text)
        self.assertIn("Actions: read", text)

    def test_a_jobs_read_failing_in_the_drain_says_the_variable_is_unset(self):
        code, log, text = run(["off", BACKEND], github=lambda log: FakeGitHub(log, container="running", readable=1))
        self.assertEqual(1, code)
        self.assertIn("delete_variable", kinds(log))
        self.assertNotIn("docker stop", kinds(log))
        self.assertIn("CI_RUNS_ON is unset", text)

    def test_off_leaves_a_runner_running_while_jobs_still_want_it_at_the_bound(self):
        code, log, text = run(
            ["off", BACKEND],
            github=lambda log: FakeGitHub(log, container="running", jobs=(1,) * 999))
        self.assertEqual(1, code)
        self.assertNotIn("docker stop", kinds(log))
        self.assertIn("left running", text)

    def test_status_reads_the_container_the_variable_and_the_runner(self):
        code, _, text = run(["status", BACKEND], github=lambda log: FakeGitHub(log, container="running"))
        self.assertEqual(0, code)
        self.assertIn("CI_RUNS_ON=(unset) container=running runner=offline", text)


class OpenedTest(unittest.TestCase):
    """A repository that was private when its runner was turned on, and is not now."""

    def opened(self, command, **github):
        return run(
            [command, BACKEND],
            github=lambda log: FakeGitHub(log, **{"public": (BACKEND,), "container": "running", **github}))

    def test_status_stops_the_runner_and_fails_and_a_private_one_is_left_running(self):
        code, log, text = self.opened("status", jobs=(1,) * 9)
        self.assertEqual(1, code)
        order = kinds(log)
        self.assertLess(order.index("docker stop"), order.index("delete_variable"))
        # The container Docker listed, stopped with no wait for the job it holds.
        self.assertIn(("docker", ("stop", "c1"), None), log)
        self.assertNotIn("label_jobs", order)
        self.assertIn("container=exited", text)
        self.assertIn("not private", text)
        self.assertIn("Remove its registration", text)
        code, log, _ = self.opened("status", public=())
        self.assertEqual((0, False, False), (code, "docker stop" in kinds(log), "delete_variable" in kinds(log)))

    def test_off_does_not_wait_for_the_jobs_of_an_opened_repository(self):
        code, log, text = self.opened("off", jobs=(1,) * 9)
        self.assertEqual(0, code)
        self.assertEqual(
            ["is_private", "docker stop", "delete_variable"],
            [kind for kind in kinds(log) if kind != "docker ps"])
        self.assertIn("Remove its registration", text)

    def test_a_variable_that_cannot_be_unset_leaves_the_runner_stopped_and_says_so(self):
        for command in ("off", "status"):
            code, log, text = self.opened(command, unwritable=True)
            self.assertEqual((1, True), (code, "docker stop" in kinds(log)))
            self.assertIn("its runner is stopped, but CI_RUNS_ON is still set", text)
            self.assertNotIn("nothing changed", text)

    def test_off_and_status_take_a_repository_off_the_list_that_still_has_a_container_and_no_other(self):
        gone = f"{ci_runner.OWNER}/secret-attic"

        def left(log):
            return FakeGitHub(log, container="running", left=("secret-attic", NAME))
        for command in ("off", "status"):
            code, log, _ = run([command, "secret-attic"], github=left)
            self.assertEqual((0, True), (code, ("is_private", gone) in log))
            self.assertEqual((2, "docker ps"), (run([command, "never-had-one"], github=left)[0], kinds(log)[0]))
        self.assertIn("label=com.docker.compose.service=secret-attic", str(log))
        _, log, _ = run(["status"], github=left)
        self.assertEqual([BACKEND, FRONTEND, gone], [entry[1] for entry in log if entry[0] == "is_private"])
        for command in ("on", "cache"):
            self.assertEqual((2, []), run([command, "secret-attic"], github=left)[:2])


@unittest.skipIf(os.name == "nt" and "git" not in BASH.lower(), "no Git Bash on PATH")
class PrivateOnlyTest(unittest.TestCase):
    """The hook and the health check, with a stand-in for each command that would reach GitHub, Docker or a process."""

    STAND_INS = """
curl() {
  local codes=($CODES) asked
  echo "curl ${@: -1}" >> "$LOG"
  mapfile -t asked < "$LOG"
  printf %s "${codes[${#asked[@]} - 1]}"
}
docker() { echo "docker $*" >> "$LOG"; return "$STOPS"; }
kill() { echo "kill $*" >> "$LOG"; }
sleep() { :; }
"""
    ASK = "curl https://github.com/o/secret-shop.git/info/refs?service=git-upload-pack"
    script = (HERE / "private-only.sh").read_text(encoding="utf-8")

    def look(self, *codes, args=(), stops="0", named="GITHUB_REPOSITORY=o/secret-shop"):
        with tempfile.TemporaryDirectory() as root:
            log = Path(root, "log")
            env = {key: value for key, value in os.environ.items() if key not in ("GITHUB_REPOSITORY", "REPO_URL")}
            name, value = named.split("=", 1)
            # As the runner starts a hook: `-e` ends the script at a command that fails unasked.
            done = subprocess.run(
                [
                    BASH,
                    "--noprofile",
                    "--norc",
                    "-e",
                    "-o",
                    "pipefail",
                    "-c",
                    self.STAND_INS + self.script,
                    "private-only.sh",
                    *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env={
                    **env,
                    name: value,
                    "LOG": log.as_posix(),
                    "CODES": " ".join(codes),
                    "STOPS": stops,
                    "HOSTNAME": "c1"})
            self.assertEqual("", done.stderr)
            return done.returncode, log.read_text(encoding="utf-8").splitlines(), done.stdout

    def test_a_private_repository_passes_and_nothing_is_stopped(self):
        for code in ("401", "404"):
            self.assertEqual((0, [self.ASK], ""), self.look(code))
        self.assertEqual((0, [self.ASK] * 3, ""), self.look("000", "503", "401"))

    def test_a_public_one_stops_the_container_and_then_every_process_even_where_docker_fails(self):
        for args in ((), ("check",)):
            for stops in ("0", "1"):
                code, log, text = self.look("200", args=args, stops=stops)
                self.assertEqual((1, [self.ASK, "docker stop -t 0 c1", "kill -KILL -1"]), (code, log))
                self.assertIn("o/secret-shop is not private", text)

    def test_no_clear_answer_ends_a_job_but_not_the_container_and_the_health_check_ends_neither(self):
        codes = ("429", "000", "503", "302", "403")
        code, log, text = self.look(*codes)
        self.assertEqual((1, [*[self.ASK] * 5, "kill -KILL -1"]), (code, log))
        self.assertIn("did not say", text)
        self.assertEqual((1, [self.ASK] * 5), self.look(*codes, args=("check",))[:2])

    def test_the_health_check_reads_the_repository_from_the_address_compose_sets(self):
        self.assertEqual(
            [self.ASK],
            self.look("401", args=("check",), named="REPO_URL=https://github.com/o/secret-shop")[1])

    def test_compose_runs_it_before_each_job_and_each_hour_from_where_the_image_holds_it(self):
        text = ci_runner.composed(NAMES)
        path = re.search(r"(?m)^  ACTIONS_RUNNER_HOOK_JOB_STARTED: (.+)$", text).group(1)
        self.assertIn(f"    test: [CMD, bash, {path}, check]\n    interval: 1h\n", text)
        copied = re.search(r"(?m)^COPY (.+) (/opt/ci-runner)/$", DockerfileTest.text)
        self.assertIn(path, [f"{copied.group(2)}/{name}" for name in copied.group(1).split()])


class OverflowTest(unittest.TestCase):
    """`overflow` sets its own variable alone, and never on minutes it does not know to be left."""

    SET = ("set_variable", BACKEND, "CI_OVERFLOW_ON", '"ubuntu-latest"')

    def turn(self, *argv, included=2000, targets=(BACKEND, FRONTEND), **github):
        bounds = ci_runner.actions_minutes.Limits(included, 200)
        with mock.patch.object(ci_runner.actions_minutes, "limits", lambda path: bounds), \
                mock.patch.object(ci_runner, "billed", lambda: targets):
            code, log, text = run(["overflow", *argv], github=lambda log: FakeGitHub(log, **github))
        return code, [entry for entry in log if entry[0] != "read"], text

    def test_on_sets_the_variable_where_the_reserve_is_left_and_not_a_minute_under_it(self):
        # Both private targets' minutes count, though one is named.
        self.assertEqual((0, [self.SET]), self.turn("on", BACKEND, used=900)[:2])
        code, log, text = self.turn("on", BACKEND, used=900.5)
        self.assertEqual((2, []), (code, log))
        self.assertIn("199 included minutes are left, under the reserve of 200", text)

    def test_on_is_refused_on_an_answer_that_was_not_read(self):
        for unread, included, said in (
            (ci_runner.actions_minutes.refused(403, "users/o/settings/billing/x"), 2000, "Plan, read-only"),
            (ci_runner.actions_minutes.Unread("GitHub could not be reached (timed out)"), 2000, "could not be reached"),
            (0, None, "included_minutes is not set")
        ):
            with self.subTest(said=said):
                code, log, text = self.turn("on", BACKEND, used=unread, included=included)
                self.assertEqual((2, []), (code, log))
                self.assertIn(said, text)
                self.assertIn("no CI_OVERFLOW_ON was set", text)

    def test_a_limit_out_of_shape_refuses_it_too(self):
        with mock.patch.object(ci_runner, "CONDUCT", HERE / "absent.json"), \
                mock.patch.object(ci_runner, "billed", lambda: (BACKEND,)):
            self.assertEqual((2, []), run(["overflow", "on", BACKEND])[:2])

    def test_off_deletes_it_and_reads_no_minutes(self):
        code, log, _ = run(["overflow", "off", BACKEND, FRONTEND], github=lambda log: FakeGitHub(log, used=OSError()))
        self.assertEqual(
            (0, [("delete_variable", repo, "CI_OVERFLOW_ON") for repo in (BACKEND, FRONTEND)]),
            (code, log))

    def test_it_needs_a_word_a_repository_and_a_runner(self):
        for argv in ([], ["on"], [BACKEND], ["maybe", BACKEND]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                run(["overflow", *argv])
        self.assertEqual((2, []), run(["overflow", "on", "alexander-shamray/blueprint-backend"])[:2])

    def test_the_real_client_names_a_refused_and_an_unanswered_read(self):
        github, path = ci_runner.GitHub(TOKEN), "users/o/settings/billing/usage/summary"
        with mock.patch.object(github, "_call", return_value=(403, None)) as call:
            with self.assertRaisesRegex(ci_runner.actions_minutes.Unread, "Plan, read-only"):
                github.read(path)
        call.assert_called_once_with("GET", f"/{path}")
        with mock.patch.object(ci_runner.urllib.request, "urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaisesRegex(ci_runner.actions_minutes.Unread, "could not be reached"):
                github.read(path)

    def test_the_real_client_writes_the_named_variable(self):
        github, calls = ci_runner.GitHub(TOKEN), []

        def call(method, path, body=None):
            calls.append((method, path, body))
            return {"GET": 404, "POST": 201, "DELETE": 204}[method], None
        with mock.patch.object(github, "_call", side_effect=call):
            ci_runner.overflow(github, "o/r", True)
            ci_runner.overflow(github, "o/r", False)
        self.assertEqual(
            [
                ("POST", "/repos/o/r/actions/variables", {"name": "CI_OVERFLOW_ON", "value": '"ubuntu-latest"'}),
                ("DELETE", "/repos/o/r/actions/variables/CI_OVERFLOW_ON", None)],
            calls[1:])


class ArchiveTest(unittest.TestCase):
    """The pinned actions' archives, which `on` offers the runner and `cache` fetches alone."""

    def test_on_fetches_the_archives_before_the_variable_sends_the_runner_a_job(self):
        code, log, text = run(["on", BACKEND])
        self.assertEqual(0, code)
        self.assertEqual(
            ["action_pins", "docker run", "checkout_pins", "docker run", "docker run", "set_variable"],
            kinds(log)[-6:])
        self.assertIn("2 fetched", text)

    def test_on_goes_on_where_the_pins_cannot_be_read_or_an_archive_does_not_come(self):
        for broken, said in (
            ({"pins": None}, "Contents: read"),
            ({"missing": (PYTHON,)}, PYTHON),
            ({"missing": (PLATFORM,)}, PLATFORM),
            ({"missing": ci_runner.PYTHONS}, f"Pythons not fetched: {ci_runner.PYTHONS[0]}")
        ):
            for state in ({}, {"container": "running", "online_after": 0, "started": True}):
                with self.subTest(said=said, state=state):
                    code, log, text = run(["on", BACKEND], github=lambda log: FakeGitHub(log, **broken, **state))
                    self.assertEqual((0, "set_variable"), (code, kinds(log)[-1]))
                    self.assertIn(said, text)

    def test_cache_touches_no_runner_and_no_variable_and_reads_every_repository_where_none_is_named(self):
        code, log, _ = run(["cache"])
        self.assertEqual(0, code)
        self.assertEqual(["action_pins", "docker run", "checkout_pins", "docker run", "docker run"] * 2, kinds(log))
        self.assertEqual([BACKEND, FRONTEND], [entry[1] for entry in log if entry[0] == "action_pins"])

    def test_cache_that_misses_an_archive_names_it_and_fails(self):
        code, _, text = run(["cache", BACKEND], github=lambda log: FakeGitHub(log, missing=(PYTHON,)))
        self.assertEqual(1, code)
        self.assertIn(f"not fetched: {PYTHON} curl: (28) stalled", text)
        self.assertIn("git checkouts: 1 fetched", text)

    def test_a_container_that_does_not_start_is_named_by_its_cause_without_the_script(self):
        done = mock.Mock(returncode=125, stdout="", stderr="Unable to find image 'ci-runner:local' locally")
        with mock.patch.object(ci_runner.subprocess, "run", return_value=done):
            with self.assertRaises(ci_runner.Failed) as raised:
                ci_runner.fill(FakeGitHub([]), BACKEND, NAME, ci_runner.docker)
        self.assertIn(NAME, str(raised.exception))
        self.assertIn("Unable to find image", str(raised.exception))
        self.assertNotIn("curl", str(raised.exception))

    def test_a_repository_that_pins_no_action_starts_a_container_for_the_python_alone(self):
        code, log, _ = run(["cache", BACKEND], github=lambda log: FakeGitHub(log, pins=()))
        self.assertEqual((0, ["action_pins", "checkout_pins", "docker run"]), (code, kinds(log)))

    def test_the_python_goes_to_the_runners_tool_cache_at_the_path_it_runs_from(self):
        # A build finds its own library by the path it was installed at, so another mount leaves one that never starts.
        _, log, _ = run(["cache", BACKEND])
        args = [entry[1] for entry in log if entry[0] == "docker"][-1]
        mount = args[args.index("--volume") + 1]
        self.assertIn(f"- {mount}\n", ci_runner.composed(NAMES))
        self.assertEqual((mount.split(":")[1], *ci_runner.PYTHONS), args[args.index("fetch") + 1:])

    @unittest.skipUnless(sys.platform == "linux", "the script runs in the runner's Linux image")
    def test_a_python_is_fetched_once_and_only_a_marked_install_counts(self):
        def fetch(cache, setup, *pins):
            curl = ("curl() { while [ $# -gt 1 ]; do [ \"$1\" != --output ] || out=$2; shift; done; "
                    "case $1 in *manifest.json) cat \"$MANIFEST\" ;; "
                    "*) echo \"$1\" >> \"$ASKED\"; tar -czf \"$out\" -C \"$SETUP\" setup.sh ;; esac; }\n")
            (setup_dir / "setup.sh").write_text(setup)
            return subprocess.run(
                ["bash", "-c", curl + ci_runner.FETCH_PYTHONS, "fetch", str(cache), *pins],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True).stdout.splitlines()

        def build(version, stable=True):
            files = [{
                "platform": "linux",
                "arch": arch,
                "platform_version": system,
                "download_url": f"{version}-{arch}"}
                     for system in ("0.0", here) for arch in ("arm64", "x64")]
            return {"version": version, "stable": stable, "files": files}

        here = platform.freedesktop_os_release()["VERSION_ID"]
        with tempfile.TemporaryDirectory() as root:
            cache, setup_dir, asked = Path(root, "cache"), Path(root, "setup"), Path(root, "asked")
            setup_dir.mkdir()
            manifest = Path(root, "manifest.json")
            manifest.write_text(json.dumps([build("3.15.0", False), build("3.14.2"), build("3.14.1"), build("3.1.4")]))
            unmarked = 'mkdir -p "$AGENT_TOOLSDIRECTORY/Python/3.14.2/x64"\n'
            marked = unmarked + 'touch "$AGENT_TOOLSDIRECTORY/Python/3.14.2/x64.complete"\n'
            env = {"MANIFEST": str(manifest), "ASKED": str(asked), "SETUP": str(setup_dir)}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(["missing 3.14 no pip"], fetch(cache, unmarked + "echo no pip >&2; exit 1\n", "3.14"))
                self.assertEqual(["missing 3.14"], fetch(cache, unmarked, "3.14"))
                self.assertEqual(
                    [f"missing 3.15 no stable build for Ubuntu {here}", "fetched 3.14"],
                    fetch(cache, marked, "3.15", "3.14"))
                self.assertEqual(["kept 3.14"], fetch(cache, marked, "3.14"))
            self.assertEqual(["3.14.2-x64"] * 3, asked.read_text().splitlines())

    def test_the_archives_are_written_where_the_runner_mounts_them_from_the_image_compose_builds(self):
        _, log, _ = run(["cache", BACKEND])
        args = next(entry[1] for entry in log if entry[0] == "docker")
        host = args[args.index("--volume") + 1].removesuffix(":/cache")
        self.assertIn(f"- {host}:/opt/action-archives:ro\n", ci_runner.composed(NAMES))
        self.assertIn(ci_runner.IMAGE, args)
        self.assertIn(f"\n  image: {ci_runner.IMAGE}\n", ci_runner.composed(NAMES))
        self.assertEqual((CHECKOUT, PYTHON), args[-2:])

    def test_the_pins_are_those_by_commit_in_workflows_and_kept_composite_actions(self):
        commit = "c" * 40
        files = {
            ".github/workflows/ci.yml": f"""
    steps:
      - uses: actions/checkout@{commit} # v7
      - name: Restore
        uses: "actions/cache/restore@{commit}"
      # - uses: old/commented@{commit}
      - uses: actions/tagged@v4
      - uses: ./.github/actions/suite
      - uses: docker://alpine:3
  called:
    uses: org/shared/.github/workflows/x.yml@{commit}
""",
            ".github/actions/suite/action.yml": f"runs:\r\n  steps:\r\n    - uses: actions/setup-node@{commit}\r\n",
            "docs/workflow.yml": f"- uses: not/read@{commit}\n",
        }
        with holding(files) as (github, answers):
            self.assertEqual(
                [f"actions/{name}@{commit}" for name in ("cache", "checkout", "setup-node")],
                github.action_pins("r"))
            answers["/repos/r/git/trees/HEAD?recursive=1"]["truncated"] = True
            with self.assertRaises(ci_runner.Failed):
                github.action_pins("r")

    def test_the_checkouts_are_the_included_addresses_with_a_commit_in_any_yaml_file(self):
        commit = "c" * 40
        files = {
            "deploy/platform.yml": f"""
include:
  - https://github.com/acme/one.git#{commit}:deploy/compose.yml
  - path: "https://github.com/acme/two.git#{commit}"
  # - https://github.com/acme/commented.git#{commit}
  - https://github.com/acme/branch.git#main
  - https://user:secret@github.com/acme/private.git#{commit}
services:
  web:
    extends:
      file: https://github.com/acme/three.git#{commit}:web.yml
    build:
      context: https://github.com/acme/built.git#{commit}
""",
            ".github/workflows/ci.yml": f"- https://github.com/acme/workflow.git#{commit}\n",
            "notes.md": f"- https://github.com/acme/prose.git#{commit}\n",
        }
        with holding(files) as (github, answers):
            self.assertEqual(
                [f"https://github.com/acme/{name}.git#{commit}" for name in ("one", "three", "two")],
                github.checkout_pins("r"))

    def test_the_checkouts_are_written_where_compose_reads_them_in_the_runner(self):
        _, log, _ = run(["cache", BACKEND])
        args = [entry[1] for entry in log if entry[0] == "docker"][1]
        host = args[args.index("--volume") + 1].removesuffix(":/cache")
        self.assertIn(f"- {host}:/root/.cache/docker-compose\n", ci_runner.composed(NAMES))
        self.assertEqual(PLATFORM, args[-1])

    @unittest.skipUnless(sys.platform == "linux", "the script runs in the runner's Linux image")
    def test_a_checkout_takes_its_name_only_once_it_is_whole(self):
        def fetch(cache, *pins, before=""):
            return subprocess.run(
                ["bash", "-c", before + ci_runner.FETCH_CHECKOUTS, "fetch", cache, *pins],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True).stdout.splitlines()

        with tempfile.TemporaryDirectory() as root:
            source, cache = Path(root, "source"), Path(root, "cache")
            git = ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run(["git", "init", "--quiet", str(source)], check=True)
            (source / "compose.yml").write_text("services: {}\n")
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "commit", "--quiet", "--message", "one"], check=True)
            commit = subprocess.run(
                [*git, "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=True).stdout.strip()
            pin, absent = f"file://{source}#{commit}", f"file://{root}/absent#{'e' * 40}"
            self.assertEqual([f"missing {pin} timed out"], fetch(str(cache), pin, before="timeout() { return 124; }\n"))
            self.assertEqual([], list((cache / "git").iterdir()))
            lines = fetch(str(cache), absent, pin)
            self.assertRegex(lines[0], f"^missing {re.escape(absent)} .+")
            self.assertEqual([f"fetched {pin}"], lines[1:])
            self.assertEqual([f"kept {pin}"], fetch(str(cache), pin))
            self.assertEqual("services: {}\n", (cache / "git" / commit / "compose.yml").read_text())
            self.assertEqual(["git"], [path.name for path in cache.iterdir()])

    @unittest.skipIf(os.name == "nt", "the script runs in the runner's Linux image")
    def test_the_fetch_keeps_a_whole_archive_alone_and_stops_at_a_host_that_does_not_answer(self):
        def fetch(cache, curl, *pins):
            done = subprocess.run(
                ["bash", "-c", curl + ci_runner.FETCH, "fetch", cache, *pins],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True)
            return done.stdout.splitlines()

        def output(body):
            return f'curl() {{ while [ "$1" != --output ]; do shift; done; echo "$3" >> "$LOG"; {body}; }}\n'

        with tempfile.TemporaryDirectory() as root:
            cache, asked = Path(root, "cache"), Path(root, "asked")
            with mock.patch.dict(os.environ, {"LOG": str(asked)}):
                good = output('tar -czf "$2" -C / etc/hostname')
                self.assertRegex(
                    fetch(str(cache), output('echo cut > "$2"'), CHECKOUT)[0],
                    f"^missing {CHECKOUT} .*tar")
                self.assertEqual(
                    [f"missing {CHECKOUT} no such", f"missing {PYTHON} no such"],
                    fetch(str(cache), output("echo no such >&2; return 22"), CHECKOUT, PYTHON))
                asked.unlink()
                self.assertEqual(
                    [f"missing {CHECKOUT} stalled", f"missing {PYTHON} not tried after the host failed"],
                    fetch(str(cache), output("echo stalled >&2; return 28"), CHECKOUT, PYTHON))
                self.assertEqual(1, len(asked.read_text().splitlines()))
                self.assertEqual([], [path for path in cache.rglob("*") if path.is_file()])
                self.assertEqual(
                    [f"missing {CHECKOUT} disk full"],
                    fetch(str(cache), "mktemp() { echo disk full >&2; return 1; }\n", CHECKOUT))
                self.assertEqual([f"fetched {CHECKOUT}"], fetch(str(cache), good, CHECKOUT))
                self.assertEqual([f"kept {CHECKOUT}", f"fetched {PYTHON}"], fetch(str(cache), good, CHECKOUT, PYTHON))
            self.assertEqual(
                [f"actions_checkout/{'a' * 40}.tar.gz", f"actions_setup-python/{'b' * 40}.tar.gz"],
                sorted(path.relative_to(cache).as_posix() for path in cache.rglob("*.gz")))
            self.assertEqual(
                f"https://codeload.github.com/actions/setup-python/tar.gz/{'b' * 40}",
                asked.read_text().splitlines()[-1])


class CarryTest(unittest.TestCase):
    """A container made before the caches were mounted gives them up to the host before it is replaced."""

    def test_on_carries_what_the_container_holds_before_anything_replaces_it(self):
        for state in ("running", "exited"):
            for listed, first in ((True, "docker up"), (False, "docker rm")):
                with self.subTest(state=state, listed=listed):
                    code, log, text = run(
                        ["on", BACKEND],
                        github=lambda log: FakeGitHub(log, container=state, listed=listed))
                    self.assertEqual(0, code)
                    order = kinds(log)
                    self.assertEqual(["docker inspect", "docker run"], order[3:5])
                    self.assertLess(4, order.index(first))
                    self.assertIn("carried to the host: /root/.npm", text)
        args = next(entry[1] for entry in log if entry[0] == "docker" and "carry" in entry[1])
        self.assertIn(f"/var/lib/ci-runner/{NAME}:/runner-directory", args)
        self.assertEqual(
            ("c1", *(f"{path}:{directory}" for directory, path, _ in ci_runner.CACHES)),
            args[args.index("carry") + 1:])

    def test_a_container_with_every_mount_is_not_copied_and_one_with_some_gives_the_rest(self):
        mounts = tuple(mount for *_, mount in ci_runner.CACHES)
        for mounted, rows in ((mounts, []), (mounts[:-1], ["/usr/share/dotnet:_dotnet"])):
            _, log, _ = run(["on", BACKEND], github=lambda log: FakeGitHub(log, container="exited", mounted=mounted))
            carried = [entry[1] for entry in log if entry[0] == "docker" and "carry" in entry[1]]
            self.assertEqual(rows, [row for args in carried for row in args[args.index("c1") + 1:]])

    def test_a_copy_that_fails_leaves_the_container_as_it_was(self):
        code, log, text = run(
            ["on", BACKEND],
            github=lambda log: FakeGitHub(log, container="exited", listed=False, uncarried=True))
        self.assertEqual(1, code)
        self.assertEqual("docker run", kinds(log)[-1])
        self.assertIn("no space left", text)

    @unittest.skipUnless(sys.platform == "linux", "the script runs in the runner's Linux image")
    def test_the_copy_skips_what_the_container_never_made_and_fails_on_a_cut_one(self):
        docker = """docker() {
  case $1 in
    diff) printf 'C /root\\nA /root/.npm\\nA /root/.npm/f\\nA /root/.gradle.old\\n' ;;
    cp) [ "$2" = c1:/root/.npm/. ] && tar -c -C "$HELD" . ; return "$CUT" ;;
  esac
}
"""
        with tempfile.TemporaryDirectory() as root:
            held, to = Path(root, "held"), Path(root, "to")
            held.mkdir()
            (held / "f").write_text("kept")
            script = docker + ci_runner.CARRY.replace("/runner-directory", str(to))
            for cut, code in (("0", 0), ("1", 1)):
                done = subprocess.run(
                    ["bash", "-c", script, "carry", "c1", "/root/.npm:_npm", "/root/.gradle:_gradle"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env={**os.environ, "HELD": str(held), "CUT": cut})
                self.assertEqual((code, "" if code else "carried /root/.npm\n"), (done.returncode, done.stdout))
            self.assertEqual("kept", (to / "_npm" / "f").read_text())
            self.assertEqual(["_npm"], [path.name for path in to.iterdir()])


class TokenTest(unittest.TestCase):
    def test_an_error_from_github_names_the_call_and_never_the_token(self):
        error = urllib.error.HTTPError(f"{ci_runner.API}/x", 403, "Forbidden", {}, io.BytesIO(TOKEN.encode()))
        github = ci_runner.GitHub(TOKEN)
        with mock.patch.object(ci_runner.urllib.request, "urlopen", side_effect=error) as urlopen:
            with self.assertRaises(ci_runner.Failed) as raised:
                github.registration_token(BACKEND)
        self.assertNotIn(TOKEN, str(raised.exception))
        self.assertIn("403", str(raised.exception))
        self.assertEqual(f"Bearer {TOKEN}", urlopen.call_args[0][0].get_header("Authorization"))

    def test_a_read_that_times_out_is_a_failed_step_and_not_a_traceback(self):
        with mock.patch.object(ci_runner.urllib.request, "urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaisesRegex(ci_runner.Failed, "could not be reached .timed out"):
                ci_runner.GitHub(TOKEN).action_pins(BACKEND)

    def test_nothing_the_switch_prints_holds_a_token(self):
        for argv in (["on", BACKEND], ["off", BACKEND], ["status", BACKEND], ["cache", BACKEND]):
            _, _, text = run(argv)
            self.assertNotIn(TOKEN, text)
            self.assertNotIn(REGISTRATION, text)


class GitHubTest(unittest.TestCase):
    def test_a_403_on_the_jobs_read_leaves_the_variable_set(self):
        # The real client, with a token holding Administration and Variables but not Actions: read.
        calls = []
        github = ci_runner.GitHub(TOKEN)

        def call(method, path, body=None):
            calls.append((method, path))
            return (403, None) if "/actions/runs" in path else (200, {"private": True})

        with mock.patch.object(github, "_call", side_effect=call):
            code, log, text = run(["off", BACKEND], github=lambda log: github)
        self.assertEqual(1, code)
        self.assertEqual(
            [("GET", f"/repos/{BACKEND}"), ("GET", f"/repos/{BACKEND}/actions/runs?status=queued&per_page=100&page=1")],
            calls)
        self.assertEqual(["docker ps"], kinds(log))
        self.assertIn("403", text)

    def test_label_jobs_counts_the_jobs_queued_for_or_running_on_this_runner_alone(self):
        runs, jobs = "/repos/r/actions/runs", lambda run: f"/repos/r/actions/runs/{run}/jobs?per_page=100&page=1"
        ours, hosted = ["self-hosted", "ci-runner"], ["ubuntu-latest"]
        answers = {
            f"{runs}?status=queued&per_page=100&page=1": {"total_count": 1, "workflow_runs": [{"id": 1}]},
            f"{runs}?status=in_progress&per_page=100&page=1": {"total_count": 1, "workflow_runs": [{"id": 2}]},
            jobs(1): {
                "total_count": 2,
                "jobs": [
                    {"id": 1, "status": "queued", "labels": ours},
                    {"id": 2, "status": "queued", "labels": hosted}]},
            jobs(2): {
                "total_count": 2,
                "jobs": [
                    {"id": 3, "status": "in_progress", "labels": ours},
                    {"id": 4, "status": "completed", "labels": ours}]},
        }
        github = ci_runner.GitHub(TOKEN)
        with mock.patch.object(github, "_call", side_effect=lambda method, path, body=None: (200, answers[path])):
            self.assertEqual(2, github.label_jobs("r"))

    def test_label_jobs_reads_every_page_and_fails_on_a_list_that_came_short(self):
        ours = {"status": "queued", "labels": ["ci-runner"]}

        def counted(held, total=None):
            """The count over one queued run whose jobs GitHub gives in pages of a hundred."""
            def call(method, path, body=None):
                page = int(path.rpartition("&page=")[2])
                if "/jobs?" in path:
                    rows, key = [{"id": n, **ours} for n in range(held)], "jobs"
                else:
                    rows, key = [{"id": 1}] if "status=queued" in path else [], "workflow_runs"
                of = total if total is not None and key == "jobs" else len(rows)
                return 200, {"total_count": of, key: rows[(page - 1) * 100:page * 100]}

            github = ci_runner.GitHub(TOKEN)
            with mock.patch.object(github, "_call", side_effect=call):
                return github.label_jobs("r")

        for held in (0, 99, 100, 101, 250):
            with self.subTest(held=held):
                self.assertEqual(held, counted(held))
        with self.assertRaisesRegex(ci_runner.Failed, "100 of 1500 rows"):
            counted(100, total=1500)


class RepositoriesTest(unittest.TestCase):
    """The owner's list gives the runners, read by the function every other case here stands in for."""

    def setUp(self):
        mock.patch.stopall()
        self.addCleanup(setUpModule)

    def targets(self, *runners):
        return [ci_runner.private.Target(f"o/{name}", ("build",), {}, runner) for name, runner in runners]

    def test_a_private_target_whose_entry_asks_for_a_runner_has_one(self):
        listed = self.targets(("secret-shop", True), ("secret-till", False))
        with mock.patch.object(ci_runner.private, "targets", lambda: listed):
            self.assertEqual(("secret-shop",), ci_runner.repositories())

    def test_a_list_that_cannot_be_read_is_a_refusal_before_anything_runs(self):
        with mock.patch.object(ci_runner.private, "targets", side_effect=ci_runner.private.PrivateError("no list")):
            code, log, text = run(["status"])
        self.assertEqual((2, []), (code, log))
        self.assertIn("refused: no list", text)


class ComposeTest(unittest.TestCase):
    """What the switch hands Compose: a runner per repository it serves, under the label it sets."""

    tracked = (HERE / "compose.yml").read_text(encoding="utf-8")
    text = ci_runner.composed(NAMES)

    def test_the_tracked_file_is_one_runner_for_the_stand_in(self):
        self.assertEqual(self.tracked, ci_runner.composed((ci_runner.STAND_IN,)))

    def test_compose_reads_the_written_out_file_and_builds_from_this_directory(self):
        done = mock.Mock(returncode=0, stdout="")
        with mock.patch.object(ci_runner.subprocess, "run", return_value=done) as ran:
            ci_runner.docker(ci_runner.compose("ps"))
            ci_runner.docker(["volume", "rm", "x"])
        self.assertEqual([self.text, None], [call.kwargs["input"] for call in ran.call_args_list])
        argv = ran.call_args_list[0].args[0]
        self.assertEqual(["--project-directory", str(HERE), "--file", "-", "ps"], argv[-5:])

    def test_compose_runs_a_service_and_a_volume_for_each_repository_and_no_other(self):
        services = self.text.split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)
        self.assertEqual(set(NAMES), set(re.findall(r"(?m)^  ([\w-]+):$", services[0])))
        self.assertEqual(set(NAMES), set(re.findall(r"(?m)^  ([\w-]+):$", services[1])))
        self.assertEqual(f"name: {ci_runner.PROJECT}", re.search(r"(?m)^name: .+$", self.text).group(0))

    def test_each_runner_registers_under_the_switchs_name_for_its_repository(self):
        for name in NAMES:
            self.assertIn(f"REPO_URL: https://github.com/{ci_runner.OWNER}/{name}\n", self.text)
            self.assertIn(f"RUNNER_NAME: {ci_runner.runner_name(name)}\n", self.text)
            self.assertIn(f"- {name}:/runner/data\n", self.text)

    def test_the_runner_carries_the_label_the_variable_names(self):
        self.assertEqual([ci_runner.LABEL], re.findall(r"(?m)^  LABELS: (.+)$", self.text))
        self.assertEqual('["self-hosted","ci-runner"]', ci_runner.VALUE)

    def test_the_runner_holds_no_token_but_the_registration_one(self):
        self.assertEqual(["${RUNNER_TOKEN:-}"], re.findall(r"(?m)^  RUNNER_TOKEN: (.+)$", self.text))
        self.assertNotIn("ACCESS_TOKEN", self.text)
        self.assertNotIn("CI_RUNNER_TOKEN", self.text)
        self.assertIn('UNSET_CONFIG_VARS: "true"', self.text)

    def test_each_work_directory_is_off_tmp_at_the_same_path_in_the_runner_and_on_the_host(self):
        # Docker Desktop's VM mounts /tmp noexec, so a tool a job unpacks there cannot run.
        for name in NAMES:
            workdir = f"/var/lib/ci-runner/{name}"
            self.assertIn(f"RUNNER_WORKDIR: {workdir}\n", self.text)
            self.assertIn(f"- {workdir}:{workdir}\n", self.text)
        self.assertEqual(len(NAMES), len(re.findall(r"(?m)^      RUNNER_WORKDIR: ", self.text)))
        self.assertNotRegex(self.text, r"(?m)^[^#]*/tmp\b")

    def test_each_runner_keeps_its_tool_cache_and_android_sdk_across_a_recreation(self):
        # In the container's layer, a recreated runner downloads the JDK, Node and the SDK again
        # inside a pull request's checks; setup-android reads only ANDROID_SDK_ROOT.
        environment = self.text.split("\nx-environment: &environment\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("  AGENT_TOOLSDIRECTORY: /opt/hostedtoolcache", environment.splitlines())
        self.assertIn("  ANDROID_SDK_ROOT: /opt/android-sdk", environment.splitlines())
        for name in NAMES:
            workdir = f"/var/lib/ci-runner/{name}"
            self.assertIn(f"- {workdir}/_hostedtoolcache:/opt/hostedtoolcache\n", self.text)
            self.assertIn(f"- {workdir}/_android-sdk:/opt/android-sdk\n", self.text)

    def test_each_runner_keeps_its_home_caches_across_a_recreation(self):
        environment = self.text.split("\nx-environment: &environment\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("  DOTNET_INSTALL_DIR: /opt/dotnet", environment.splitlines())
        self.assertEqual(
            {"/root/.nuget/packages", "/root/.npm", "/root/.gradle", "/root/.cache/docker-compose", "/opt/dotnet"},
            {mount for *_, mount in ci_runner.CACHES})
        for name in NAMES:
            for directory, _, mount in ci_runner.CACHES:
                self.assertIn(f"- {ci_runner.RUNNERS}/{name}/{directory}:{mount}\n", self.text)

    def test_the_runner_prunes_every_cache_it_mounts_after_a_job(self):
        self.assertEqual({mount for *_, mount in ci_runner.CACHES}, set(prune_caches.CACHES))
        hook = re.search(r"(?m)^  ACTIONS_RUNNER_HOOK_JOB_COMPLETED: (.+)/(.+)$", self.text)
        copied = re.search(
            r"(?m)^COPY (private-only\.sh job-completed\.sh prune_caches\.py) (.+)/$",
            DockerfileTest.text)
        self.assertEqual(copied.group(2), hook.group(1))
        self.assertIn(hook.group(2), copied.group(1).split())
        self.assertEqual(hook.group(1), prune_caches.STAMP.parent.as_posix())

    def test_each_runner_reads_its_action_archives_where_the_variable_says_and_cannot_write_them(self):
        environment = self.text.split("\nx-environment: &environment\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("  ACTIONS_RUNNER_ACTION_ARCHIVE_CACHE: /opt/action-archives", environment.splitlines())
        for name in NAMES:
            self.assertIn(f"- {ci_runner.ARCHIVES}/{name}:/opt/action-archives:ro\n", self.text)
            self.assertFalse(ci_runner.ARCHIVES.startswith(f"/var/lib/ci-runner/{name}"))

    def test_testcontainers_reaches_published_ports_on_docker_desktops_host_name(self):
        # Inside Docker, Testcontainers takes the container's gateway as the host, which on Docker
        # Desktop never reaches its resource reaper; the shared environment reaches every runner.
        environment = self.text.split("\nx-environment: &environment\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("  TESTCONTAINERS_HOST_OVERRIDE: host.docker.internal", environment.splitlines())
        self.assertEqual(len(NAMES), self.text.count("<<: *environment"))

    def test_each_runner_is_capped(self):
        self.assertRegex(self.text, r"(?m)^  cpus: \d+$")
        self.assertRegex(self.text, r"(?m)^  mem_limit: \d+g$")
        self.assertEqual(len(NAMES), self.text.count("<<: *runner"))


class DockerfileTest(unittest.TestCase):
    """The image carries the `shellcheck` a gate finds on `ubuntu-latest` and passes unread without."""

    text = (HERE / "Dockerfile").read_text(encoding="utf-8")

    def test_the_image_carries_the_shellcheck_actionlint_runs_over_each_run_block(self):
        # Without `shellcheck` on PATH, actionlint lints no `run:` block's shell and still passes.
        runs = "\n".join(re.findall(r"(?m)^RUN (?:.*\\\n)*.*$", self.text))
        self.assertRegex(runs, r"apt-get install -y --no-install-recommends shellcheck\b")
        self.assertIn("&& shellcheck --version", runs)


if __name__ == "__main__":
    unittest.main()
