"""The switch's refusals, its order on and off, its silence about the token, and compose.yml agreeing with it."""

import contextlib
import importlib.util
import io
import re
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("ci_runner", HERE / "ci-runner.py")
ci_runner = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ci_runner)

TOKEN = "github_pat_SECRET_SWITCH_TOKEN"
REGISTRATION = "SECRET_REGISTRATION_TOKEN"
# The repositories the switch serves here are invented: this suite is public, and the real ones are the owner's list's.
NAMES = ("secret-shop", "secret-till")
NAME = NAMES[0]
BACKEND, FRONTEND = (f"{ci_runner.OWNER}/{name}" for name in NAMES)


def setUpModule():
    patch = mock.patch.object(ci_runner, "repositories", lambda: NAMES)
    patch.start()
    unittest.addModuleCleanup(patch.stop)


class FakeGitHub:
    """GitHub as the switch sees it, writing each call into one log shared with the fake docker."""

    def __init__(self, log: list, private: bool = True, listed: bool = True, online_after: int = 1,
                 public: tuple[str, ...] = (), container: str = "absent", dies: bool = False,
                 started: bool = False, jobs: tuple[int, ...] = (), readable: int | None = None) -> None:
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

    def is_private(self, repo):
        self.log.append(("is_private", repo))
        return self.private and repo not in self.public

    def runner_status(self, repo, name):
        self.log.append(("runner_status", repo, name))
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
        return REGISTRATION

    def variable(self, repo):
        return None

    def set_variable(self, repo):
        self.log.append(("set_variable", repo))

    def delete_variable(self, repo):
        self.log.append(("delete_variable", repo))


def run(argv, github=None, environ=None):
    log: list = []
    fake = github(log) if github else FakeGitHub(log)

    def run_docker(args, env=None):
        log.append(("docker", tuple(args), env))
        if "up" in args:
            fake.started = True
            fake.container = "exited" if fake.dies else "running"
        if "ps" in args:
            return "" if fake.container == "absent" else f'{{"State":"{fake.container}"}}\n'
        return ""

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ci_runner.main(argv, environ={"CI_RUNNER_TOKEN": TOKEN} if environ is None else environ,
                              make_github=lambda token: fake, run_docker=run_docker, sleep=lambda s: None,
                              clock=iter(range(0, 10_000, 5)).__next__)
    return code, log, out.getvalue() + err.getvalue()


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
        self.assertEqual((BACKEND, NAME), ci_runner.resolve(NAME))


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
        code, log, _ = run(["on", BACKEND],
                           github=lambda log: FakeGitHub(log, container="running", online_after=0, started=True))
        self.assertEqual(0, code)
        self.assertEqual(["is_private", "runner_status", "docker ps", "set_variable"], kinds(log))

    def test_a_runner_whose_container_dies_is_not_waited_on(self):
        code, log, text = run(["on", BACKEND], github=lambda log: FakeGitHub(log, online_after=10**9, dies=True))
        self.assertEqual(1, code)
        # One poll of GitHub after the start, not the sixty the wait's bound allows.
        self.assertEqual(2, kinds(log).count("runner_status"))
        self.assertEqual("delete_variable", kinds(log)[-1])
        self.assertIn("its container is exited", text)

    def test_the_registration_token_reaches_docker_in_its_environment_alone(self):
        _, log, _ = run(["on", BACKEND])
        up = next(entry for entry in log if entry[0] == "docker" and "up" in entry[1])
        self.assertEqual({"RUNNER_TOKEN": REGISTRATION}, up[2])
        self.assertNotIn(REGISTRATION, " ".join(up[1]))
        self.assertNotIn(TOKEN, repr(log))

    def test_a_registration_github_no_longer_lists_is_cleared_before_the_runner_starts(self):
        _, log, _ = run(["on", BACKEND], github=lambda log: FakeGitHub(log, listed=False))
        order = kinds(log)
        self.assertEqual(["is_private", "runner_status", "docker rm", "docker volume", "registration_token",
                          "docker up"], order[:6])
        volume = next(entry[1] for entry in log if entry[0] == "docker" and entry[1][0] == "volume")
        self.assertEqual(("volume", "rm", "--force", f"ci-runner_{NAME}"), volume)

    def test_a_listed_registration_is_kept(self):
        _, log, _ = run(["on", BACKEND])
        self.assertNotIn("docker volume", kinds(log))
        self.assertNotIn("docker rm", kinds(log))

    def test_off_reads_the_jobs_then_deletes_the_variable_before_it_stops_the_runner(self):
        code, log, _ = run(["off", BACKEND, FRONTEND])
        self.assertEqual(0, code)
        self.assertEqual(["label_jobs", "delete_variable", "docker stop", "label_jobs", "delete_variable", "docker stop"],
                         [kind for kind in kinds(log) if kind != "docker ps"])

    def test_off_stops_a_running_runner_only_once_no_job_wants_it(self):
        code, log, _ = run(["off", BACKEND], github=lambda log: FakeGitHub(log, container="running", jobs=(2, 2, 1)))
        self.assertEqual(0, code)
        order = [kind for kind in kinds(log) if kind != "docker ps"]
        self.assertEqual(["label_jobs", "delete_variable", "label_jobs", "label_jobs", "label_jobs", "docker stop"],
                         order)

    def test_off_with_a_token_that_cannot_read_the_jobs_changes_nothing(self):
        code, log, text = run(["off", BACKEND], github=lambda log: FakeGitHub(log, container="running", readable=0))
        self.assertEqual(1, code)
        self.assertEqual(["label_jobs"], kinds(log))
        self.assertIn("nothing changed", text)
        self.assertIn("Actions: read", text)

    def test_a_jobs_read_failing_in_the_drain_says_the_variable_is_unset(self):
        code, log, text = run(["off", BACKEND], github=lambda log: FakeGitHub(log, container="running", readable=1))
        self.assertEqual(1, code)
        self.assertIn("delete_variable", kinds(log))
        self.assertNotIn("docker stop", kinds(log))
        self.assertIn("CI_RUNS_ON is unset", text)

    def test_off_leaves_a_runner_running_while_jobs_still_want_it_at_the_bound(self):
        code, log, text = run(["off", BACKEND],
                              github=lambda log: FakeGitHub(log, container="running", jobs=(1,) * 999))
        self.assertEqual(1, code)
        self.assertNotIn("docker stop", kinds(log))
        self.assertIn("left running", text)

    def test_status_reads_the_container_the_variable_and_the_runner(self):
        code, _, text = run(["status", BACKEND], github=lambda log: FakeGitHub(log, container="running"))
        self.assertEqual(0, code)
        self.assertIn("CI_RUNS_ON=(unset) container=running runner=offline", text)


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

    def test_nothing_the_switch_prints_holds_a_token(self):
        for argv in (["on", BACKEND], ["off", BACKEND], ["status", BACKEND]):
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
            return (403, None) if "/actions/runs" in path else (204, None)

        with mock.patch.object(github, "_call", side_effect=call):
            code, log, text = run(["off", BACKEND], github=lambda log: github)
        self.assertEqual(1, code)
        self.assertEqual([("GET", f"/repos/{BACKEND}/actions/runs?status=queued&per_page=100")], calls)
        self.assertEqual([], log)
        self.assertIn("403", text)

    def test_label_jobs_counts_the_jobs_queued_for_or_running_on_this_runner_alone(self):
        runs, jobs = "/repos/r/actions/runs", lambda run: f"/repos/r/actions/runs/{run}/jobs?per_page=100"
        ours, hosted = ["self-hosted", "ci-runner"], ["ubuntu-latest"]
        answers = {
            f"{runs}?status=queued&per_page=100": {"workflow_runs": [{"id": 1}]},
            f"{runs}?status=in_progress&per_page=100": {"workflow_runs": [{"id": 2}]},
            jobs(1): {"jobs": [{"status": "queued", "labels": ours}, {"status": "queued", "labels": hosted}]},
            jobs(2): {"jobs": [{"status": "in_progress", "labels": ours}, {"status": "completed", "labels": ours}]},
        }
        github = ci_runner.GitHub(TOKEN)
        with mock.patch.object(github, "_call", side_effect=lambda method, path, body=None: (200, answers[path])):
            self.assertEqual(2, github.label_jobs("r"))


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
