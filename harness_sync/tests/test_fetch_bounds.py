"""Every call the payload's workflows make again has a bound on each try, so a stalled connection is a failed try rather
than the end of the job."""
import re
import tempfile
import unittest
from pathlib import Path

from harness_sync.tests.test_gate_workflows import (
    CALL,
    CHECKS,
    GATES_YML,
    job_of,
    jobs_of,
    name_of,
    run_block,
    run_step,
    step_script,
    steps_of,
    workflow_files)

RETRY = re.compile(r"(?ms)^( *)for pause in ([\d ]+); do\n(.*?)^\1done$")
BOUNDED = re.compile(r"timeout -v (\d+) $")
# The steps that make their one call once for each gate.
ONCE_A_GATE = ("pending", "publish")


def tries_of(script: str) -> list[tuple[list[int], list[int | None]]]:
    """Each retry loop of a script: its pauses, and the bound in seconds of each call in it, None for one with none."""
    loops = []
    for loop in RETRY.finditer(script):
        body = loop.group(3)
        bounds = [BOUNDED.search(body[:call.start()]) for call in CALL.finditer(body)]
        loops.append((
            [int(pause) for pause in loop.group(2).split()],
            [int(bound.group(1)) if bound else None for bound in bounds]))
    return loops


def scripts() -> list[tuple[str, str, str]]:
    """Every block script of the payload's workflows, with its file and its step."""
    found = []
    for path in workflow_files():
        text = path.read_text(encoding="utf-8")
        for job in jobs_of(text):
            found += [(path.name, name_of(step), run_block(step)) for step in steps_of(text, job)
                      if "        run: |\n" in step]
    return found


# The first try of the call STUB_MATCH names never answers. Once it stalls it sends `timeout`, its parent, the alarm its
# own timer would, so the bound ends the stall at once and never a stub that is only slow to start. It loops rather than
# `exec`s a program that waits: Git for Windows' bash can lose the TERM that lands during an `exec`.
STALLED_STUB = """#!/usr/bin/env bash
line="${0##*/} $*"
if [[ "$line" == *"$STUB_MATCH"* ]]; then
  echo x >> "$STUB_DIR/tries"
  if [ "$(wc -l < "$STUB_DIR/tries")" -eq 1 ]; then
    kill -ALRM "$PPID"
    while kill -0 "$PPID" 2>/dev/null; do :; done
  fi
fi
"""


class EveryTryIsBounded(unittest.TestCase):
    def test_every_call_made_again_has_a_bound(self) -> None:
        seen = 0
        for file, step, script in scripts():
            for _, bounds in tries_of(script):
                with self.subTest(file=file, step=step):
                    self.assertTrue(bounds, "a retry loop whose call the scan does not see")
                    self.assertNotIn(None, bounds, "a call tried again with no bound on a try")
                    self.assertNotIn(0, bounds, "`timeout 0` is no bound")
                seen += len(bounds)
        self.assertGreaterEqual(seen, 8, "the scan stopped finding the workflows' retried calls")

    def test_the_scan_sees_a_call_with_no_bound(self) -> None:
        # The positive control: a scan that matched nothing would pass a bare call.
        loop = "for pause in 0 5; do\n  sleep \"$pause\"\n  if %s; then got=yes; fi\ndone\n"
        for call, bounds in (
            ("git -C \"$d\" fetch -q -- origin main", [None]),
            ("x=$(gh api a)", [None]),
            ("timeout -v 60 git fetch -q origin", [60]),
            ("x=$(timeout -v 30 gh api a)", [30]),
            ("timeout -v 30 gh api a && gh api b", [30, None])
        ):
            with self.subTest(call=call):
                self.assertEqual([([0, 5], bounds)], tries_of(loop % call))

    def test_a_step_whose_every_try_stalls_ends_inside_its_job(self) -> None:
        text = GATES_YML.read_text(encoding="utf-8")
        limit = 60 * int(re.search(r"(?m)^    timeout-minutes: (\d+)$", job_of(text, "gates")).group(1))
        for step in steps_of(text):
            if "        run: |\n" not in step or not (loops := tries_of(run_block(step))):
                continue
            step_id = re.search(r"(?m)^        id: (\w+)$", step).group(1)
            longest = sum(sum(pauses) + len(pauses) * sum(bounds) for pauses, bounds in loops)
            with self.subTest(step=step_id):
                self.assertLess(longest * (len(CHECKS) if step_id in ONCE_A_GATE else 1), limit)

    def test_the_read_of_the_retry_script_is_bounded(self) -> None:
        # Made once a start, with the schedule as its retry, under a job limit of hours.
        script = next(script for file, _, script in scripts() if file == "main-red-retry.yml")
        self.assertRegex(script, r"(?m)^timeout -v [1-9]\d* gh api ")
        self.assertEqual(1, len(CALL.findall(script)))

    def test_a_stalled_fetch_is_ended_and_made_again(self) -> None:
        for match in ("--filter=blob:none", "--depth 1"):
            with self.subTest(match=match), tempfile.TemporaryDirectory() as directory:
                here = Path(directory)
                for name, text in (
                    ("git", STALLED_STUB),
                    ("sleep", "#!/usr/bin/env bash\n"),
                    ("python", "#!/usr/bin/env bash\nprintf '%040d\\n' 0\n")
                ):
                    (here / name).write_text(text, encoding="utf-8", newline="\n")
                    (here / name).chmod(0o755)
                (here / ".harness").mkdir()
                (here / ".harness" / "manifest.json").write_text("{}", encoding="utf-8")
                rc, out, _ = run_step(
                    step_script("drift_fetch"),
                    {
                        "STUB_DIR": here.as_posix(),
                        "STUB_MATCH": match,
                        "RUNNER_TEMP": here.as_posix(),
                        "BASE_SHA": "b" * 40,
                        "HARNESS_REPO": "https://example.invalid/harness"},
                    cwd=here,
                    stubs=directory)
                self.assertEqual(0, rc, out)
                self.assertEqual(1, out.count("sending signal"), "the log names the stall, and nothing else was ended")
                self.assertEqual(2, len((here / "tries").read_text(encoding="utf-8").splitlines()))


if __name__ == "__main__":
    unittest.main()
