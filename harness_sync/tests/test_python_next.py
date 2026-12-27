"""`python-next.yml`: `ci.yml` run whole on the Python to come, and beside the run on the one version, not over it."""

import re
import unittest

from harness_sync.tests.test_main_red_guard import _grants
from harness_sync.tests.test_main_red_job import CI, ROOT, _jobs

NEXT = ROOT / ".github" / "workflows" / "python-next.yml"


class PythonNextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ci, self.next = CI.read_text(encoding="utf-8"), NEXT.read_text(encoding="utf-8")

    def test_it_calls_ci_with_a_version_that_is_not_the_one_in_use(self) -> None:
        job = _jobs(NEXT)["next"] + "\n"
        self.assertIn("    uses: ./.github/workflows/ci.yml\n", job)
        named = re.search(r"(?m)^      python: '(\d+\.\d+)'$", job)
        self.assertIsNotNone(named, job)
        self.assertNotEqual((ROOT / "payload/.harness/python-version").read_text(encoding="utf-8").strip(), named[1])

    def test_every_python_ci_sets_up_is_the_one_it_was_asked_for(self) -> None:
        # A job left on a literal would report the old version's green under the new one's name.
        set_up = self.ci.count("uses: actions/setup-python@")
        self.assertGreater(set_up, 1)
        self.assertEqual(
            set_up,
            len(re.findall(r"python-version: \$\{\{ inputs\.python \|\| '\d+\.\d+' \}\}", self.ci)))

    def test_the_two_runs_of_one_head_are_in_two_groups(self) -> None:
        # Both hold the pull request's `github.ref`, so in one group each would cancel the other's required checks.
        group = self.ci.split("\nconcurrency:\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("ci-${{ inputs.python && format('py{0}-', inputs.python) || '' }}${{", group)

    def test_it_grants_what_each_job_of_ci_asks(self) -> None:
        granted = _grants(_jobs(NEXT)["next"])
        for name, job in _jobs(CI).items():
            for scope, level in _grants(job).items():
                with self.subTest(job=name, scope=scope):
                    self.assertIn(granted.get(scope), (level, "write"))

    def test_it_runs_on_a_pull_request_alone(self) -> None:
        # Called on a push, `ci.yml`'s `main-red` job would file a red `main` for a version nothing runs on yet.
        events = self.next.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual(["pull_request"], re.findall(r"(?m)^  (\w+):", events))


if __name__ == "__main__":
    unittest.main()
