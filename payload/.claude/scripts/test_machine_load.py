"""`machine_load.py`: whom each container, build and runner on the machine works for, and that nothing of it is lost."""

import contextlib
import io
import json
import os
import shutil
import socket
import tarfile
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import hang_watch
import machine_load as ml

GB = 1 << 30
TREE = "/run/desktop/mnt/host/c/shop/w/"


def listed(name, cpu, *, labels=None, mounts=(), ports=(), memory=GB, cache=0, created=0):
    """A container as the engine lists it, and its figures."""
    return (
        {
            "Id": name,
            "Names": [f"/{name}"],
            "Labels": labels or {},
            "Mounts": [{"Source": source} for source in mounts],
            "Ports": [{"PrivatePort": 1433, "PublicPort": port} for port in ports] or None,
            "Created": created},
        {
            "cpu_stats": {"cpu_usage": {"total_usage": cpu * 1e9}},
            "memory_stats": {"usage": memory + cache, "stats": {"inactive_file": cache}}})


def compose(project, service="", at="C:\\shop\\w\\a"):
    return {
        "com.docker.compose.project": project,
        "com.docker.compose.service": service,
        "com.docker.compose.project.working_dir": at}


def runner(name, cpu, **fields):
    return listed(name, cpu, labels=compose("ci-runner", name, "C:\\harness\\tools\\ci-runner"), **fields)


def job(branch, number=7, repo="me/shop"):
    return {"repo": repo, "branch": branch, "pr": number}


class Made:
    """A machine of made-up figures and its engine, which `take` reads in place of this one's."""

    def __init__(self):
        self.at, self.used, self.listed, self.builds, self.other = 1.8e9, 0.0, [], 0.0, 0.0
        self.processes = {1: ("System", 0.0), 5: ("vmmemWSL", 0.0), 6: ("MsMpEng.exe", 0.0)}
        self.parents, self.held, self.jobs, self.inside, self.connected = {}, {}, {}, {}, {}
        self.answers, self.asked, self.engine = True, [], self

    def table(self):
        return {pid: ml.Taken(name, 1, cpu, GB, self.parents.get(pid, 0))
                for pid, (name, cpu) in self.processes.items()}

    def busy(self):
        return self.used

    def clients(self):
        return self.held

    def inner(self):
        return {"builds": self.builds, "distribution": self.other} if self.answers else None

    def containers(self):
        return [ml.container(*one) for one in self.listed]

    def job(self, one):
        return self.jobs.get(one.service)

    def remotes(self, one):
        self.asked.append(one.service)
        return self.connected.get(one.service, set())

    def programs(self, one):
        return self.inside.get(one.service, [])


class TakeCase(unittest.TestCase):
    def setUp(self):
        self.made, self.kept = Made(), {}

    def reads(self, seconds=10):
        self.made.at += seconds
        self.kept = json.loads(json.dumps(ml.take(self.kept, self.made.at, self.made)))
        return self.kept["now"]

    def passed(self, *before, vm=0.0, busy=20.0, now=None, **used):
        """The works ten seconds after `before`, the virtual machine at `vm` threads."""
        self.made.listed = list(before)
        self.reads()
        self.made.processes[5] = ("vmmemWSL", self.made.processes[5][1] + vm * 10)
        self.made.used += busy * 10
        for name, threads in used.items():
            setattr(self.made, name, getattr(self.made, name) + threads * 10)
        self.made.listed = list(now)
        return {work["key"]: work for work in self.reads()["works"]}


class WhoseTests(TakeCase):
    def test_a_runner_is_told_with_the_job_it_is_on(self):
        self.made.jobs = {"shop": job("fix/a")}
        works = self.passed(runner("shop", 0), runner("shed", 0), vm=6, now=[runner("shop", 40), runner("shed", 20)])
        self.assertEqual((4, "me/shop", 7), tuple(works["runner:shop:fix/a"][key] for key in ("threads", "repo", "pr")))
        self.assertEqual((2, None), tuple(works["runner:shed:"][key] for key in ("threads", "pr")))

    def test_what_a_job_started_is_its_runners(self):
        self.made.jobs = {"shop": job("fix/a"), "shed": job("fix/b")}
        self.made.connected = {"shop": {500}}
        works = self.passed(
            vm=10,
            now=[
                runner("shop", 10, created=1.9e9),
                runner("shed", 10, created=1.9e9),
                listed("sql", 40, ports=[500], created=1.9e9),
                listed("api", 40, labels=compose("ci", "api", "/var/lib/ci-runner/shed/_work/shed"), created=1.9e9)])
        threads = {key: work["threads"] for key, work in works.items() if work["kind"] in ("runner", "containers")}
        self.assertEqual({"runner:shop:fix/a": 5, "runner:shed:fix/b": 5}, threads)
        self.assertEqual(2 * GB, works["runner:shop:fix/a"]["memory"])
        self.reads()
        self.assertEqual(1, self.made.asked.count("shop"), "one found is not looked for again")

    def test_a_container_no_runner_holds_is_not_looked_for_for_ever(self):
        self.made.jobs, self.made.listed = {"shop": job("fix/a")}, [runner("shop", 0), listed("sql", 0, ports=[500])]
        for _ in range(ml.TRIES + 5):
            self.reads()
        self.assertEqual(ml.TRIES, len(self.made.asked))

    def test_what_a_runner_that_is_gone_started_is_read_on_and_is_nobodys(self):
        self.made.jobs, self.made.connected = {"shop": job("fix/a")}, {"shop": {500}}
        sql = listed("sql", 0, ports=[500])
        self.made.listed = [runner("shop", 0), sql]
        self.reads()
        self.assertNotIn("container:sql", [work["key"] for work in self.reads()["works"]])
        self.made.listed = [sql]
        self.assertIn("container:sql", [work["key"] for work in self.reads()["works"]])

    def test_a_container_left_up_is_not_of_the_next_job_of_its_runner(self):
        self.made.listed, told = [runner("shop", 0), listed("sql", 0, ports=[500])], []
        first, second = job("fix/a"), job("fix/b", 8)
        for one, held in ((first, {500}), (first, set()), (second, set()), (second, {500})):
            self.made.jobs, self.made.connected = {"shop": one}, {"shop": held}
            self.reads()
            works = {work["key"]: work for work in self.reads()["works"]}
            told.append((works[f"runner:shop:{one['branch']}"]["memory"] // GB, "container:sql" in works))
        self.assertEqual([(2, False), (2, False), (1, True), (2, False)], told)

    def test_what_mounts_a_runners_directory_and_is_left_up_is_not_of_its_next_job(self):
        at, told = "/var/lib/ci-runner/shop/_work/shop", []
        tool = listed("tool", 0, mounts=[at])
        api, anew = (listed(name, 0, labels=compose("ci", "api", at)) for name in ("api", "anew"))
        first, second = job("fix/a"), job("fix/b", 8)
        for one, up in ((first, api), (None, api), (second, api), (second, anew)):
            self.made.jobs, self.made.listed = {"shop": one}, [runner("shop", 0), tool, up]
            self.reads()
            works = {work["key"]: work for work in self.reads()["works"]}
            held = works[f"runner:shop:{one['branch'] if one else ''}"]["memory"] // GB
            told.append((held, "container:tool" in works, "project:ci" in works))
        self.assertEqual([(3, False, False), (1, True, True), (1, True, True), (2, True, False)], told)

    def test_the_last_who_held_a_container_stand_until_another_does(self):
        self.made.processes.update({11: ("testhost.exe", 0.0), 12: ("testhost.exe", 0.0)})
        self.made.listed, holders = [listed("sql", 0, ports=[500])], []
        for held in ({}, {500: {11}}, {}, {500: {12}}, {500: {11, 12}}):
            self.made.held = held
            self.reads()
            works = {work["key"]: work for work in self.reads()["works"]}
            holders.append(works["container:sql"]["holders"])
        self.assertEqual([[], [[[11, 1]]], [[[11, 1]]], [[[12, 1]]], [[[11, 1]], [[12, 1]]]], holders)

    def test_who_held_a_container_is_known_over_a_sleep_and_a_reading_docker_did_not_answer(self):
        self.made.processes[11], self.made.held = ("testhost.exe", 0.0), {500: {11}}
        self.made.listed = [listed("sql", 0, ports=[500])]
        for _ in range(2):
            self.reads()
        self.made.held = {}
        self.reads(ml.GAP + 1)
        with mock.patch.object(self.made, "containers", side_effect=OSError("no pipe")):
            self.reads()
        works = {work["key"]: work for work in self.reads()["works"]}
        self.assertEqual([[[11, 1]]], works["container:sql"]["holders"])

    def test_a_program_is_told_with_those_that_started_it(self):
        table = {
            4: ml.Taken("claude.exe", 10, 0, parent=3),
            5: ml.Taken("bash.exe", 20, 0, parent=4),
            6: ml.Taken("sqlcmd.exe", 30, 0, parent=5),
            3: ml.Taken("handed out again.exe", 25, 0)}
        self.assertEqual([[[6, 30], [5, 20], [4, 10]]], ml._lines(table, {6}))

    def test_two_test_processes_containers_of_one_image_are_two_groups_by_who_holds_each(self):
        for pid, name in ((11, "testhost.exe"), (12, "testhost.exe"), (13, "com.docker.backend.exe")):
            self.made.processes[pid] = (name, 0.0)
        self.made.held = {500: {11, 13}, 600: {12}}
        one, two = "0" * 8 + "-" + "1" * 27, "0" * 8 + "-" + "2" * 27

        def started(cpu):
            return [
                listed(f"testcontainers-ryuk-{one}", 0, ports=[500]),
                listed("sql-a", cpu, labels={"org.testcontainers.session-id": one}, ports=[501]),
                listed(f"testcontainers-ryuk-{two}", 0, ports=[600]),
                listed("sql-b", 3 * cpu, labels={"org.testcontainers.session-id": two}, ports=[601])]
        works = self.passed(*started(0), vm=8, now=started(20))
        self.assertEqual(
            {f"session:{one}": (2, [[[11, 1]]]), f"session:{two}": (6, [[[12, 1]]])},
            {key: (work["threads"], work["holders"]) for key, work in works.items() if work["kind"] == "containers"})

    def test_a_container_is_placed_by_its_mount_and_its_projects_directory(self):
        mounted = listed("tool", 0, mounts=[f"{TREE}A/src", "/var/run/docker.sock"])
        works = self.passed(mounted, now=[mounted, listed("db", 0, labels=compose("heavy"))])
        self.assertEqual(["c:/shop/w/a/src"], works["container:tool"]["places"])
        self.assertEqual(["c:/shop/w/a"], works["project:heavy"]["places"])

    def test_an_image_compose_built_makes_no_project_of_a_container(self):
        labels = {"com.docker.compose.project": "ci-runner", "com.docker.compose.service": "shop"}
        one = ml.container(*listed("x", 0, labels=labels))
        self.assertEqual(("container:x", ""), (one.group, one.service))

    def test_a_service_that_is_no_plain_name_is_not_kept(self):
        for service in ("a\r\nX: y", "a\n", "a b", "a&path=/etc", "a/../b", "..", "-a", "é", ""):
            with self.subTest(service):
                self.assertEqual("", ml.container(*listed("x", 0, labels=compose("ci-runner", service))).service)
        for service in ("shop", "Shop_2.a-b", "7"):
            with self.subTest(service):
                self.assertEqual(service, ml.container(*listed("x", 0, labels=compose("ci-runner", service))).service)

    def test_a_build_is_the_one_clients_or_the_one_runners_and_else_nobodys(self):
        self.made.jobs = {"shop": job("fix/a")}
        self.made.processes.update({20: ("docker-buildx.exe", 0.0), 21: ("docker-buildx.exe", 0.0)})
        self.made.parents = {21: 20}
        works = self.passed(vm=4, builds=4, now=[])
        self.assertEqual((4, [[[20, 1]]]), (works["builds"]["threads"], works["builds"]["holders"]))
        self.made.parents = {}
        self.assertEqual([], self.passed(vm=4, builds=4, now=[])["builds"]["holders"], "two at once")
        del self.made.processes[20], self.made.processes[21]
        self.made.inside = {"shop": ["/usr/libexec/docker/cli-plugins/docker-buildx bake"]}
        works = self.passed(runner("shop", 0), vm=4, builds=4, now=[runner("shop", 0)])
        self.assertEqual((4, False), (works["runner:shop:fix/a"]["threads"], "builds" in works))

    def test_another_distribution_goes_by_its_client_and_not_by_dockers_own(self):
        for pid, name in ((30, "com.docker.backend.exe"), (31, "wsl.exe"), (32, "wsl.exe"), (33, "wsl.exe")):
            self.made.processes[pid] = (name, 0.0)
        self.made.parents = {31: 30, 32: 31, 33: 1}
        works = self.passed(vm=3, other=3, now=[])
        self.assertEqual((3, [[[33, 1], [1, 1]]]), (works["distribution"]["threads"], works["distribution"]["holders"]))


class SumTests(TakeCase):
    def total(self, works):
        return round(sum(work["threads"] for work in works.values() if work["kind"] not in ("antivirus", "system")), 6)

    def test_the_virtual_machines_own_work_is_shared_by_what_each_used(self):
        works = self.passed(listed("a", 0), listed("b", 0), vm=9, now=[listed("a", 20), listed("b", 40)])
        self.assertEqual((3, 6), (works["container:a"]["threads"], works["container:b"]["threads"]))
        self.assertEqual(9, self.total(works))

    def test_containers_that_count_more_than_the_machine_took_are_held_to_it(self):
        works = self.passed(listed("a", 0), vm=5, now=[listed("a", 100)])
        self.assertEqual((5, 5), (works["container:a"]["threads"], self.total(works)))

    def test_a_small_container_is_not_given_what_docker_does_by_itself(self):
        works = self.passed(listed("a", 0), vm=8, now=[listed("a", 10)])
        self.assertEqual((2, 6, 8), (works["container:a"]["threads"], works["docker"]["threads"], self.total(works)))

    def test_with_the_builds_unseen_nothing_is_shared(self):
        self.made.answers = False
        works = self.passed(listed("a", 0), vm=9, now=[listed("a", 60)])
        self.assertEqual((6, 3), (works["container:a"]["threads"], works["docker"]["threads"]))

    def test_a_little_build_stays_dockers(self):
        works = self.passed(vm=0.01, builds=0.01, now=[])
        self.assertEqual((False, 0.01), ("builds" in works, self.total(works)))

    def test_memory_is_what_the_containers_hold_and_the_rest_is_dockers(self):
        self.made.processes[5] = ("vmmemWSL", 0.0)
        with mock.patch.object(self.made, "table", lambda: {5: ml.Taken("vmmemWSL", 1, 0, 10 * GB)}):
            works = self.passed(listed("a", 0), now=[listed("a", 0, memory=3 * GB, cache=2 * GB)])
        self.assertEqual((3 * GB, 7 * GB), (works["container:a"]["memory"], works["docker"]["memory"]))

    def test_the_antivirus_and_the_system_have_their_own(self):
        self.reads()
        self.made.processes.update({1: ("System", 30.0), 6: ("MsMpEng.exe", 20.0), 7: ("svchost.exe", 10.0)})
        self.made.used = 200.0
        now = self.reads()
        self.assertEqual(20, now["busy"])
        threads = {work["key"]: work["threads"] for work in now["works"]}
        self.assertEqual({"antivirus": 2, "system": 4, "docker": 0, "distribution": 0}, threads)

    def test_a_container_first_met_counts_only_what_it_used_since(self):
        works = self.passed(vm=2, now=[listed("old", 500, created=1.7e9), listed("new", 20, created=1.9e9)])
        self.assertEqual((0, 2), (works["container:old"]["threads"], works["container:new"]["threads"]))

    def test_with_no_engine_docker_is_one_line(self):
        self.made.engine = mock.Mock(containers=mock.Mock(side_effect=OSError("no pipe")))
        self.reads()
        self.made.processes[5] = ("vmmemWSL", 70.0)
        now = self.reads()
        self.assertEqual((False, 7), (now["engine"], now["docker"]))
        self.assertEqual(["docker", "antivirus", "system"], [one["key"] for one in now["works"]])

    def test_a_sleep_of_the_machine_gives_no_figure(self):
        self.reads()
        self.assertIsNone(self.reads(ml.GAP + 1))
        self.assertIsNotNone(self.reads())

    def test_a_pid_handed_out_again_is_another_program(self):
        before = {7: ml.Taken("a.exe", 1, 50)}
        self.assertEqual({7: 3}, ml.since(before, {7: ml.Taken("a.exe", 100, 3)}))
        self.assertEqual({7: 3}, ml.since(before, {7: ml.Taken("b.exe", 1, 3)}))
        self.assertEqual({7: 3}, ml.since(before, {7: ml.Taken("a.exe", 1, 53)}))


class AnswerTests(unittest.TestCase):
    """What the engine and Docker's kernel answer, as they were met."""

    def test_a_job_is_read_from_the_event_that_started_it(self):
        repository = {"full_name": "me/shop"}
        for event, branch, number in (
                ({"pull_request": {"number": 7, "head": {"ref": "fix/a"}}, "ref": "refs/heads/x"}, "fix/a", 7),
                ({"ref": "refs/heads/main"}, "main", None),
                ({"workflow_run": {"head_branch": "fix/b"}}, "fix/b", None),
                ({"schedule": "0 1 * * *"}, "", None)):
            with self.subTest(event):
                told = ml.job_of({**event, "repository": repository})
                self.assertEqual({"repo": "me/shop", "branch": branch, "pr": number}, told)

    def test_a_runners_job_is_its_event_file_and_none_without_one(self):
        packed, text = io.BytesIO(), json.dumps({"ref": "refs/heads/fix/a"}).encode()
        with tarfile.open(fileobj=packed, mode="w") as made:
            member = tarfile.TarInfo("event.json")
            member.size = len(text)
            made.addfile(member, io.BytesIO(text))
        engine, one = ml.Engine(), ml.container(*runner("shop", 0))
        with mock.patch.object(engine, "ask", return_value=(200, packed.getvalue())) as ask:
            self.assertEqual("fix/a", engine.job(one)["branch"])
        self.assertEqual(
            "/containers/shop/archive?path=/var/lib/ci-runner/shop/_temp/_github_workflow/event.json",
            ask.call_args[0][0])
        with mock.patch.object(engine, "ask", return_value=(404, b"{}")):
            self.assertIsNone(engine.job(one))

    def test_the_path_of_an_event_file_is_percent_encoded(self):
        engine, one = ml.Engine(), ml.container(*runner("shop", 0))
        for service, sent in (("a\r\nX: y", "a%0D%0AX%3A%20y"), ("a b", "a%20b"), ("a&b=c", "a%26b%3Dc")):
            with self.subTest(service), mock.patch.object(engine, "ask", return_value=(404, b"{}")) as ask:
                engine.job(replace(one, service=service))
                self.assertEqual(
                    f"/containers/shop/archive?path=/var/lib/ci-runner/{sent}/_temp/_github_workflow/event.json",
                    ask.call_args[0][0])

    def test_a_path_with_a_control_character_or_a_space_is_not_sent(self):
        for path in ("/a\r\nX: y", "/a\nb", "/a b", "/a\tb", "/a\0", "/a\x7f"):
            with self.subTest(path), mock.patch("builtins.open", side_effect=AssertionError("sent")) as opened:
                with self.assertRaises(ValueError):
                    ml.Engine().ask(path)
                opened.assert_not_called()

    def test_a_plain_path_is_sent_as_it_is(self):
        pipe = mock.MagicMock()
        pipe.__enter__.return_value = pipe
        pipe.read.side_effect = [b"HTTP/1.0 200 OK\r\n\r\n{}", b""]
        with mock.patch("builtins.open", return_value=pipe):
            self.assertEqual((200, b"{}"), ml.Engine().ask("/containers/a/archive?path=/b%20c&d=e"))
        order = pipe.write.call_args[0][0]
        self.assertEqual(b"GET /containers/a/archive?path=/b%20c&d=e HTTP/1.0", order.split(b"\r\n")[0])

    def test_the_ports_a_container_is_connected_to_are_the_remote_ones_of_live_connections(self):
        shown = (b"  sl  local_address rem_address   st tx_queue\r\n"
                 b"   0: 060011AC:E69E FE41A8C0:EA4F 01 00000000:00000000 00:00000000\r\n"
                 b"  11: 060011AC:E69F FE41A8C0:EA50 06 00000000:00000000 00:00000000\r\n"
                 b"   0: 0000000000000000FFFF0000060011AC:E69E 0000000000000000FFFF0000FE41A8C0:0050 01 0:0\r\n")
        engine = ml.Engine()
        with mock.patch.object(engine, "ask", side_effect=[(201, b'{"Id":"e"}'), (200, shown)]):
            self.assertEqual({0xEA4F, 0x50}, engine.remotes(ml.container(*runner("shop", 0))))

    def test_a_container_that_ended_since_it_was_listed_is_left_out(self):
        (one, stats), (gone, _) = listed("a", 1), listed("b", 1)
        answers = {
            "/containers/json": [one, gone],
            "/containers/a/stats?stream=false&one-shot=true": stats,
            "/containers/b/stats?stream=false&one-shot=true": {"cpu_stats": {}, "memory_stats": {}}}
        engine = ml.Engine()
        with mock.patch.object(engine, "ask", lambda path, body=None: (200, json.dumps(answers[path]).encode())):
            self.assertEqual(["a"], [each.name for each in engine.containers()])

    def test_dockers_kernel_tells_the_builds_and_the_other_distribution_apart(self):
        said = (b"/sys/fs/cgroup/docker/buildkit/cpu.stat:usage_usec 4000000\n"
                b"/sys/fs/cgroup/init.scope/cpu.stat:usage_usec 1000000\n"
                b"/sys/fs/cgroup/user.slice/cpu.stat:usage_usec 500000\n")
        with mock.patch.object(ml.subprocess, "run", return_value=mock.Mock(stdout=said)):
            self.assertEqual({"builds": 4, "distribution": 1.5}, ml.inner())
        with mock.patch.object(ml.subprocess, "run", return_value=mock.Mock(stdout=b"no such distribution")):
            self.assertIsNone(ml.inner())
        with mock.patch.object(ml.subprocess, "run", side_effect=OSError):
            self.assertIsNone(ml.inner())


class SharedTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.taken, self.now = [], time.time()

    def shared(self, take=None):
        def made(kept, at):
            self.taken.append(at)
            return {"at": at, "now": {"n": len(self.taken)}}
        return ml.Shared(self.home, take or made)

    def ask(self, one, after=0):
        found = one(self.now + after)
        if one.thread:
            one.thread.join(30)
        return found

    def test_one_reading_serves_every_task_and_the_next_comes_when_it_is_old(self):
        one, two = self.shared(), self.shared()
        self.assertIsNone(self.ask(one), "the first is on its way")
        self.assertEqual([{"n": 1}] * 3, [self.ask(two), self.ask(one, 5), self.ask(two, 8)])
        self.assertEqual(1, len(self.taken))
        self.assertEqual({"n": 1}, self.ask(two, 10))
        self.assertEqual({"n": 2}, self.ask(one, 11))
        self.assertEqual(2, len(self.taken))

    def test_an_old_reading_is_none(self):
        one = self.shared()
        self.ask(one)
        self.assertIsNone(self.ask(one, ml.GAP + 1))

    def test_a_reading_that_hangs_holds_up_nobody_and_another_takes_over(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def hangs(kept, at):
            gate.wait(60)
            return {"at": at, "now": {"n": "late"}}
        stuck, other = self.shared(hangs), self.shared()
        began = time.monotonic()
        self.assertIsNone(stuck(self.now))
        self.assertLess(time.monotonic() - began, 10)
        deadline = time.time() + 30
        while not stuck.path.exists() and time.time() < deadline:
            time.sleep(0.01)
        self.ask(other, 12)
        self.assertEqual([], self.taken, "the one that began has its time")
        self.ask(other, ml.CLAIM + 1)
        self.assertEqual({"n": 1}, self.ask(other, ml.CLAIM + 2))
        gate.set()
        stuck.thread.join(30)
        self.assertEqual({"n": 1}, self.ask(other, ml.CLAIM + 3), "what came late is dropped")

    def test_a_reading_that_fails_is_told_once(self):
        one = self.shared(mock.Mock(side_effect=OSError("no table")))
        with contextlib.redirect_stderr(io.StringIO()) as said:
            for after in (0, ml.CLAIM + 1, 2 * ml.CLAIM + 2):
                self.assertIsNone(self.ask(one, after))
        self.assertEqual("machine load: OSError: no table\n", said.getvalue())

    def test_a_file_that_is_no_record_is_written_anew(self):
        one = self.shared()
        one.path.write_text("[1", encoding="utf-8")
        self.ask(one)
        self.assertEqual({"n": 1}, self.ask(one, 1))


@unittest.skipUnless(os.name == "nt", "only Windows is read so")
class RealTests(unittest.TestCase):
    def test_the_whole_machines_time_and_every_process_are_told(self):
        table, own = ml.windows_table(), hang_watch.processes()[os.getpid()]
        self.assertGreater(ml.windows_busy(), 0)
        # The system's own, which this user may not open.
        self.assertEqual("System", table[4].name)
        self.assertEqual((own.name, own.ppid), (table[os.getpid()].name, table[os.getpid()].parent))
        self.assertAlmostEqual(own.cpu, table[os.getpid()].cpu, delta=1)

    def test_a_connection_to_this_machine_is_known_by_its_port_and_its_holder(self):
        for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            with self.subTest(address), socket.create_server((address, 0), family=family) as server, \
                    socket.create_connection(server.getsockname()[:2]):
                self.assertIn(os.getpid(), ml.windows_clients()[server.getsockname()[1]])


if __name__ == "__main__":
    unittest.main()
