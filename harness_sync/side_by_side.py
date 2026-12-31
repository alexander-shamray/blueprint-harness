"""A workflow step's `shell` that runs the lines of its script at once, as `python harness_sync/side_by_side.py {0}`,
as many as there are processors, in the script's order.

A suite's line stays a plain one, which the tests of which job runs which suite read. Each line's output is printed
whole when it ends. Every line runs to its end, and one that failed fails the step.
"""

import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def ran(line: str) -> tuple[str, int, float, bytes]:
    started = time.monotonic()
    # By its path: Windows looks in its own directory before PATH, and finds WSL's there.
    bash = shutil.which("bash") or "bash"
    done = subprocess.run([bash, "-c", line], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return line, done.returncode, time.monotonic() - started, done.stdout


def main(script: str) -> int:
    lines = [line for line in Path(script).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        print("::error::the step names nothing to run", flush=True)
        return 1
    failed = False
    with ThreadPoolExecutor(min(len(lines), max(2, os.cpu_count() or 1))) as pool:
        for one in as_completed([pool.submit(ran, line) for line in lines]):
            line, status, seconds, said = one.result()
            print(f"$ {line}", flush=True)
            sys.stdout.buffer.write(said)
            print(f"exit {status} after {seconds:.0f} s", flush=True)
            failed = failed or status != 0
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
