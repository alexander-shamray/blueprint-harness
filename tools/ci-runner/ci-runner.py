"""Turn a private target's CI onto the runner on this machine, or back: `on|off|status|cache|overflow on|off <repo>...`.

`on` sets `CI_RUNS_ON` once the runner is online; `off` deletes it, then stops the runner once no job wants it. `cache`
fetches the pinned actions and git checkouts and the next Python, as `on` does. `overflow` turns `CI_OVERFLOW_ON`. Token: `CI_RUNNER_TOKEN`.
"""

import argparse
import base64
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from harness_sync import actions_minutes, private  # noqa: E402

COMPOSE = HERE / "compose.yml"
PROJECT = "ci-runner"
OWNER = "alexander-shamray"
# What compose.yml writes for a repository, whose name its service, volume and work directory take.
STAND_IN = "private-target"
TOKEN_ENV = "CI_RUNNER_TOKEN"
VARIABLE = "CI_RUNS_ON"
LABEL = "ci-runner"
VALUE = json.dumps(["self-hosted", LABEL], separators=(",", ":"))
# Where the jobs that need nothing the runner keeps go while it is set, spelled for `fromJSON` as VALUE is.
OVERFLOW, OVERFLOW_VALUE = "CI_OVERFLOW_ON", json.dumps("ubuntu-latest")
README = "tools/ci-runner/README.md, *Before a repository is opened*"
CONDUCT = HERE.parents[1] / ".harness" / "conduct.json"
API = "https://api.github.com"
# The most rows GitHub gives in one page of a list.
PAGE = 100
ONLINE_WAIT = 300
POLL = 5
# Each pass of the drain reads every queued and running run's jobs, so it polls less often, for a gate's length.
DRAIN_WAIT = 1800
DRAIN_POLL = 15
IMAGE = "ci-runner:local"
# Every runner's container, stopped ones too, by the labels Compose gives it.
PS = (
    "ps",
    "--all",
    "--filter",
    f"label=com.docker.compose.project={PROJECT}",
    "--filter",
    "label=com.docker.compose.oneoff=False")
# On the engine's host, outside every work directory; compose.yml mounts each repository's own read-only.
ARCHIVES = "/var/lib/ci-runner/_action-archives"
# Each runner's directory on the engine's host, and the caches in it: its name there, where a container older than the
# mount holds it, and where compose.yml mounts it.
RUNNERS = "/var/lib/ci-runner"
CACHES = (
    ("_nuget-packages", "/root/.nuget/packages", "/root/.nuget/packages"),
    ("_npm", "/root/.npm", "/root/.npm"),
    ("_gradle", "/root/.gradle", "/root/.gradle"),
    ("_docker-compose", "/root/.cache/docker-compose", "/root/.cache/docker-compose"),
    ("_dotnet", "/usr/share/dotnet", "/opt/dotnet"))
# The runner's tool cache, as compose.yml mounts it. A Python build carries this path inside it and runs from no other.
TOOLS = "/opt/hostedtoolcache"
# The versions `setup-python` is to find there before a target's workflows name them.
PYTHONS = ("3.14",)
# The files that name actions: the workflows, and each composite action the repository keeps.
USES_FILE = re.compile(r"\.github/workflows/[^/]+\.ya?ml|(?:.*/)?action\.ya?ml")
# `owner/repo[/path]@<commit>`. A tag or a branch is not matched: its archive would be kept under a commit it leaves.
PIN = re.compile(
    r"""^\s*(?:-\s+)?["']?uses["']?\s*:\s*["']?([\w.-]+/[\w.-]+)(/[\w./-]+)?@([0-9a-f]{40})\b""",
    re.ASCII | re.MULTILINE)
# A Compose file goes by any name, so each YAML file outside the workflows' directory is read.
YAML_FILE = re.compile(r"(?!\.github/).*\.ya?ml")
# An `include` entry, or an included or extended `file`, at a git address with a commit. A build's `context` is left out:
# BuildKit fetches it into a cache of its own. An address holding a user or a token is never matched, nor printed.
CHECKOUT = re.compile(
    r"""^\s*(?:-\s+)?(?:["']?(?:path|file|include)["']?\s*:\s*)?["']?"""
    r"""(https://[^\s"'#@]+)#([0-9a-f]{40})(?![0-9a-zA-Z])""",
    re.ASCII | re.MULTILINE)
# Run in a container of the runner's image, over the cache directory and the pins. The runner looks for
# `<owner>_<repo>/<commit>.tar.gz`, and an archive takes that name only once it is whole. An HTTP error (curl's 22) is
# one archive's; any other is the host's, so the rest are not tried, each to stall in its turn.
FETCH = r"""
cache=$1; shift; down=
for pin; do
  repo=${pin%@*} commit=${pin#*@}
  dir=$cache/${repo%%/*}_${repo#*/}
  file=$dir/$commit.tar.gz
  if [ -e "$file" ]; then echo "kept $pin"; continue; fi
  if [ -n "$down" ]; then
    why="not tried after the host failed"
  elif why=$(mkdir -p "$dir" 2>&1 && mktemp "$dir/.part.XXXXXX" 2>&1); then
    part=$why
    why=$(curl --silent --show-error --fail --connect-timeout 20 --speed-limit 1000 --speed-time 30 --max-time 120 \
      --output "$part" "https://codeload.github.com/$repo/tar.gz/$commit" 2>&1)
    code=$?
    if [ $code = 0 ] && why=$(tar -tzf "$part" 2>&1 > /dev/null && mv "$part" "$file" 2>&1); then
      echo "fetched $pin"; continue
    fi
    rm -f "$part"
    case $code in 0|22) ;; *) down=1 ;; esac
  fi
  echo "missing $pin" $why
done
"""
# The same over Compose's own cache, which holds the checkout of a commit in `git/<commit>` and takes any directory of
# that name for a whole one, so it is fetched beside and renamed. What a job fetched meanwhile stays.
FETCH_CHECKOUTS = r"""
cache=$1; shift
export GIT_TERMINAL_PROMPT=0
for pin; do
  url=${pin%#*} commit=${pin##*#}
  if [ -e "$cache/git/$commit" ]; then echo "kept $pin"; continue; fi
  if why=$(mkdir -p "$cache/git" 2>&1 && mktemp -d "$cache/.part.XXXXXX" 2>&1); then
    part=$why
    if why=$(git init --quiet "$part" 2>&1 && git -C "$part" remote add origin "$url" 2>&1 &&
        timeout 1800 git -C "$part" -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 \
          fetch --quiet --depth=1 origin "$commit" 2>&1 &&
        git -C "$part" checkout --quiet FETCH_HEAD 2>&1 && chmod 755 "$part" 2>&1); then
      if mv -T "$part" "$cache/git/$commit" 2> /dev/null; then echo "fetched $pin"; continue; fi
      rm -rf "$part"
      if [ -e "$cache/git/$commit" ]; then echo "kept $pin"; continue; fi
      why="could not be put in place"
    fi
    rm -rf "$part"
  fi
  echo "missing $pin" ${why:-timed out}
done
"""
# The newest stable build of each version, from the manifest `setup-python` reads, put in place by the build's own
# `setup.sh`. It leaves the `.complete` mark the action looks for last, so a cut install is not taken for a whole one.
FETCH_PYTHONS = r"""
cache=$1; shift
export AGENT_TOOLSDIRECTORY=$cache RUNNER_TOOL_CACHE=$cache
manifest=https://raw.githubusercontent.com/actions/python-versions/main/versions-manifest.json
for pin; do
  if compgen -G "$cache/Python/$pin.*/x64.complete" > /dev/null; then echo "kept $pin"; continue; fi
  if ! part=$(mktemp -d 2>&1); then echo "missing $pin" $part; continue; fi
  if why=$(
    exec 2>&1
    set -o pipefail
    . /etc/os-release
    url=$(curl --silent --show-error --fail --connect-timeout 20 --max-time 120 "$manifest" |
      jq -r --arg v "$pin." --arg os "$VERSION_ID" 'first(.[] | select(.stable and (.version | startswith($v)))
        | .files[] | select(.platform == "linux" and .arch == "x64" and .platform_version == $os) | .download_url)') ||
      { echo "$url"; exit 1; }
    [ -n "$url" ] || { echo "no stable build for Ubuntu $VERSION_ID"; exit 1; }
    curl --silent --show-error --fail --location --connect-timeout 20 --speed-limit 1000 --speed-time 30 \
      --max-time 600 --output "$part/python.tar.gz" "$url" &&
      tar -xzf "$part/python.tar.gz" -C "$part" && cd "$part" && bash ./setup.sh
  ) && compgen -G "$cache/Python/$pin.*/x64.complete" > /dev/null; then
    echo "fetched $pin"
  else
    echo "missing $pin" $why
  fi
  rm -rf "$part"
done
"""
# Copy each `<path in the container>:<directory>` out of a container, running or stopped, through the engine's socket.
# `docker diff` says which of them it has: a runner that never built with Gradle has no `.gradle`.
CARRY = r"""
set -o pipefail
container=$1; shift
changed=$(docker diff "$container") || exit
for row; do
  from=${row%:*} to=/runner-directory/${row##*:}
  grep -qxF -e "A $from" -e "C $from" <<< "$changed" || continue
  mkdir -p "$to" && docker cp "$container:$from/." - | tar -x -C "$to" || exit
  echo "carried $from"
done
"""


class Refused(Exception):
    """A request the switch turns down before it changes anything."""


class Failed(Exception):
    """A step that did not complete; the steps before it stand, and the message says which."""


def runner_name(name: str) -> str:
    return f"{PROJECT}-{name}"


class GitHub:
    """The REST calls the switch makes, each with the token in its header alone."""

    def __init__(self, token: str) -> None:
        self._token = token

    def _call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
        request = urllib.request.Request(
            API + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "ci-runner-switch"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                text = response.read()
                return response.status, json.loads(text) if text else None
        except urllib.error.HTTPError as error:
            return error.code, None
        except (OSError, http.client.HTTPException) as error:
            # A read that times out or is cut short is no URLError.
            why = getattr(error, "reason", None) or error or type(error).__name__
            raise Failed(f"{method} {path}: GitHub could not be reached ({why})") from None

    def _expect(self, method: str, path: str, ok: tuple[int, ...], body: dict | None = None) -> tuple[int, dict | None]:
        status, data = self._call(method, path, body)
        if status not in ok:
            raise Failed(f"{method} {path}: GitHub answered {status}")
        return status, data

    def is_private(self, repo: str) -> bool:
        return bool(self._expect("GET", f"/repos/{repo}", (200,))[1]["private"])

    def runner_status(self, repo: str, name: str) -> str | None:
        """The named runner's `online` or `offline`, or None where the repository lists no runner of that name."""
        runners = self._expect("GET", f"/repos/{repo}/actions/runners?per_page=100", (200,))[1]["runners"]
        return next((runner["status"] for runner in runners if runner["name"] == name), None)

    def _listed(self, path: str, key: str) -> list[dict]:
        """Every row of a list GitHub gives in pages, or `Failed` where fewer came than it counts."""
        found, page, rows = {}, 0, [None]
        while rows:
            page += 1
            answer = self._expect("GET", f"{path}per_page={PAGE}&page={page}", (200,))[1]
            rows = answer[key]
            # A row that moved to the next page as the list changed comes twice.
            found.update((row["id"], row) for row in rows)
            if len(rows) < PAGE:
                break
        if answer["total_count"] > len(found):
            raise Failed(f"GET {path}: {len(found)} of {answer['total_count']} rows came")
        return list(found.values())

    def label_jobs(self, repo: str) -> int:
        """The jobs queued for this runner's label or running on it, which a stopped runner would strand or cut off."""
        count = 0
        for state in ("queued", "in_progress"):
            for run in self._listed(f"/repos/{repo}/actions/runs?status={state}&", "workflow_runs"):
                count += sum(1 for job in self._listed(f"/repos/{repo}/actions/runs/{run['id']}/jobs?", "jobs")
                             if job["status"] in ("queued", "in_progress", "waiting", "pending")
                             and LABEL in job["labels"])
        return count

    def registration_token(self, repo: str) -> str:
        return self._expect("POST", f"/repos/{repo}/actions/runners/registration-token", (201,))[1]["token"]

    def variable(self, repo: str, name: str = VARIABLE) -> str | None:
        status, data = self._expect("GET", f"/repos/{repo}/actions/variables/{name}", (200, 404))
        return data["value"] if status == 200 else None

    def set_variable(self, repo: str, name: str = VARIABLE, value: str = VALUE) -> None:
        if self.variable(repo, name) is None:
            self._expect("POST", f"/repos/{repo}/actions/variables", (201,), {"name": name, "value": value})
        else:
            self._expect("PATCH", f"/repos/{repo}/actions/variables/{name}", (204,), {"value": value})

    def delete_variable(self, repo: str, name: str = VARIABLE) -> None:
        self._expect("DELETE", f"/repos/{repo}/actions/variables/{name}", (204, 404))

    def read(self, path: str) -> dict | None:
        """What `actions_minutes` asks for: the answer, or its `Unread`."""
        try:
            status, data = self._call("GET", f"/{path}")
        except Failed as failure:
            raise actions_minutes.Unread(str(failure)) from None
        if status != 200:
            raise actions_minutes.refused(status, path)
        return data

    def _texts(self, repo: str, wanted: re.Pattern) -> Iterator[str]:
        """The text of each file of the default branch whose path `wanted` matches."""
        tree = self._expect("GET", f"/repos/{repo}/git/trees/HEAD?recursive=1", (200,))[1]
        if tree["truncated"]:
            raise Failed(f"{repo}: GitHub listed only part of its files")
        for entry in tree["tree"]:
            if entry["type"] == "blob" and wanted.fullmatch(entry["path"]):
                blob = self._expect("GET", f"/repos/{repo}/git/blobs/{entry['sha']}", (200,))[1]
                yield base64.b64decode(blob["content"]).decode("utf-8", "replace")

    def action_pins(self, repo: str) -> list[str]:
        """The `owner/repo@<commit>` of each action the default branch pins, a called workflow's repository left out."""
        return sorted({f"{action}@{commit}" for text in self._texts(repo, USES_FILE)
                       for action, path, commit in PIN.findall(text) if not path.startswith("/.github/workflows/")})

    def checkout_pins(self, repo: str) -> list[str]:
        """The `<address>#<commit>` of each git checkout the default branch's Compose files include."""
        return sorted({f"{url}#{commit}" for text in self._texts(repo, YAML_FILE)
                       for url, commit in CHECKOUT.findall(text)})


def repositories() -> tuple[str, ...]:
    """The private targets whose entry in the owner's list asks for a runner (README.md, *The private targets*)."""
    try:
        return tuple(target.name for target in private.targets() if target.runner)
    except private.PrivateError as error:
        raise Refused(str(error)) from None


def billed() -> tuple[str, ...]:
    """Every private target: each one's jobs on GitHub's runners take from the same included minutes."""
    try:
        return tuple(target.repo for target in private.targets())
    except private.PrivateError as error:
        raise Refused(str(error)) from None


def hold_to_minutes(github) -> None:
    """Refuse an overflow unless GitHub says, now, that the included minutes last past the reserve."""
    try:
        bounds = actions_minutes.limits(CONDUCT)
        left = actions_minutes.usage(github.read, billed(), bounds, datetime.now(timezone.utc))["left"]
    except actions_minutes.Unread as unread:
        raise Refused(f"what is left of the included minutes was not read: {unread}; no {OVERFLOW} was set") from None
    why = actions_minutes.barred(left, bounds)
    if why:
        raise Refused(f"{why}; no {OVERFLOW} was set")


def composed(names: tuple[str, ...]) -> str:
    """compose.yml with its one service and one volume written out for each name."""
    head, body = COMPOSE.read_text(encoding="utf-8").split("\nservices:\n", 1)
    service, volume = body.split("\n\nvolumes:\n", 1)
    parts = [[part.rstrip("\n").replace(STAND_IN, name) for name in names] for part in (service, volume)]
    return f"{head}\nservices:\n{chr(10).join(parts[0])}\n\nvolumes:\n{chr(10).join(parts[1])}\n"


def docker(args: list[str], env: dict[str, str] | None = None) -> str:
    """Run a docker command; `env` is added to this process's environment for it alone, never to its arguments."""
    result = subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        input=composed(repositories()) if args[0] == "compose" else None,
        env=None if env is None else {**os.environ, **env})
    if result.returncode != 0:
        # Up to a script handed to it, which would bury the cause.
        command = " ".join(args).split("\n", 1)[0].strip()
        raise Failed(f"docker {command}: exit {result.returncode}: {result.stderr.strip()[-500:]}")
    return result.stdout


def compose(*args: str) -> list[str]:
    """Compose reads the written-out file on stdin, where `docker` puts it, and `build: .` from this directory."""
    return ["compose", "--project-name", PROJECT, "--project-directory", str(HERE), "--file", "-", *args]


def served(command: str, run_docker) -> tuple[str, ...]:
    """The repositories a command takes: the owner's list's, and for `off` and `status` each that still has a container."""
    names = repositories()
    if command not in ("off", "status"):
        return names
    left = run_docker([*PS, "--format", '{{.Label "com.docker.compose.service"}}']).split()
    return tuple(dict.fromkeys((*names, *left)))


def resolve(repo: str, names: tuple[str, ...]) -> tuple[str, str]:
    """`owner/name` or `name` to the full name and the service, refusing a repository not in `names`."""
    name = repo.removeprefix(f"{OWNER}/")
    if name not in names:
        raise Refused(f"{repo}: the private list gives it no runner; this takes {', '.join(names) or 'none'}")
    return f"{OWNER}/{name}", name


def container(name: str, run_docker) -> dict | None:
    # Asked of Docker: Compose knows no service the owner's list no longer gives.
    lines = run_docker([*PS, "--filter", f"label=com.docker.compose.service={name}", "--format", "{{json .}}"])
    return next((json.loads(line) for line in lines.splitlines()), None)


def container_state(name: str, run_docker) -> str:
    held = container(name, run_docker)
    return held["State"] if held else "absent"


def carry_caches(repo: str, name: str, held: dict | None, run_docker) -> None:
    """Copy to the host what a container made before the caches were mounted holds of them, before it is replaced."""
    if held is None:
        return
    mounted = run_docker([
        "inspect",
        "--format",
        "{{range .Mounts}}{{println .Destination}}{{end}}",
        held["ID"]]).splitlines()
    rows = [f"{path}:{directory}" for directory, path, mount in CACHES if mount not in mounted]
    if not rows:
        return
    try:
        lines = run_docker([
            "run",
            "--rm",
            "--volume",
            "/var/run/docker.sock:/var/run/docker.sock",
            "--volume",
            f"{RUNNERS}/{name}:/runner-directory",
            "--entrypoint",
            "bash",
            IMAGE,
            "-c",
            CARRY,
            "carry",
            held["ID"],
            *rows]).splitlines()
    except Failed as failure:
        raise Failed(f"{repo}: the caches its container holds were not carried to the host: {failure}; the container is "
                     f"as it was, and `on` again tries anew. `docker rm --force {held['ID']}` gives them up") from None
    print(f"{repo}: caches carried to the host: {', '.join(line.removeprefix('carried ') for line in lines) or 'none'}")


def fetch(repo: str, what: str, pins: list[str], script: str, cache: str, run_docker, at: str = "/cache") -> None:
    """Fetch each pin the cache, mounted `at`, does not hold yet. It touches no runner's container."""
    if not pins:
        print(f"{repo}: it pins no {what} by commit")
        return
    lines = run_docker([
        "run",
        "--rm",
        "--volume",
        f"{cache}:{at}",
        "--entrypoint",
        "bash",
        IMAGE,
        "-c",
        script,
        "fetch",
        at,
        *pins]).splitlines()
    done = {word: [line.split(" ", 1)[1] for line in lines if line.startswith(word + " ")]
            for word in ("kept", "fetched", "missing")}
    print(f"{repo}: {what}s: {len(done['fetched'])} fetched, {len(done['kept'])} already there")
    if done["missing"]:
        raise Failed(f"{repo}: {what}s not fetched: {'; '.join(done['missing'])}")


def fill(github, repo: str, name: str, run_docker) -> None:
    """Fetch the pinned actions' archives, git checkouts and the next Python, each whether or not the last came."""
    failures = []
    for what, read, script, cache in (
            ("action archive", github.action_pins, FETCH, f"{ARCHIVES}/{name}"),
            ("git checkout", github.checkout_pins, FETCH_CHECKOUTS, f"{RUNNERS}/{name}/_docker-compose")):
        try:
            pins = read(repo)
        except Failed as failure:
            failures.append(f"{repo}: no {what} fetched: {failure}. The pins are read with the token's Contents: read")
            continue
        try:
            fetch(repo, what, pins, script, cache, run_docker)
        except Failed as failure:
            failures.append(str(failure))
    try:
        fetch(repo, "Python", list(PYTHONS), FETCH_PYTHONS, f"{RUNNERS}/{name}/_hostedtoolcache", run_docker, TOOLS)
    except Failed as failure:
        failures.append(str(failure))
    if failures:
        raise Failed("; ".join(failures))


def offer(github, repo: str, name: str, run_docker) -> None:
    """`on`'s fill: a job downloads what the runner lacks as before, so a failure is said and stops nothing."""
    try:
        fill(github, repo, name, run_docker)
    except Failed as failure:
        print(f"ci-runner: {failure}; a job downloads what is missing", file=sys.stderr)


def turn_on(github, repo: str, name: str, run_docker, sleep, clock) -> None:
    listed = github.runner_status(repo, runner_name(name))
    held = container(name, run_docker)
    # A new token would make Compose recreate a running runner and cut off the job it holds.
    if listed == "online" and held and held["State"] == "running":
        offer(github, repo, name, run_docker)
        github.set_variable(repo)
        print(f"{repo}: on, {VARIABLE}={VALUE}, its runner already running")
        return
    carry_caches(repo, name, held, run_docker)
    try:
        start(github, repo, name, listed, run_docker, sleep, clock)
    except Failed as failure:
        # An earlier `on` may have set it, and no job is to queue for a runner that is not online.
        try:
            github.delete_variable(repo)
        except Failed as kept:
            raise Failed(f"{failure}; {VARIABLE} may still be set: {kept}") from None
        raise Failed(f"{failure}; {VARIABLE} is unset") from None
    offer(github, repo, name, run_docker)
    github.set_variable(repo)
    print(f"{repo}: on, {VARIABLE}={VALUE}")


def start(github, repo: str, name: str, listed: str | None, run_docker, sleep, clock) -> None:
    """Replace the runner's container and wait until it runs and GitHub, which `listed` it so before, says `online`."""
    # A registration GitHub no longer lists, removed after two weeks offline, is cleared so the runner registers anew.
    if listed is None:
        run_docker(compose("rm", "--stop", "--force", name))
        run_docker(["volume", "rm", "--force", f"{PROJECT}_{name}"])
    run_docker(compose("up", "--detach", "--build", name), {"RUNNER_TOKEN": github.registration_token(repo)})
    deadline = clock() + ONLINE_WAIT
    # An `online` from before the start may be the last session's, so one more pass has to find the container running.
    stale = listed == "online"
    while True:
        online = github.runner_status(repo, runner_name(name)) == "online"
        state = container_state(name, run_docker)
        if state == "running" and online and not stale:
            return
        if state != "running" or clock() >= deadline:
            why = (f"its container is {state}" if state != "running"
                   else f"GitHub did not list it online within {ONLINE_WAIT} s")
            raise Failed(f"{repo}: the runner was started but {why} "
                         f"(`docker compose -p {PROJECT} logs {name}` says why)")
        stale = False
        sleep(POLL)


def stop(name: str, run_docker) -> None:
    held = container(name, run_docker)
    if held:
        run_docker(["stop", held["ID"]])


def shut(github, repo: str, name: str, run_docker) -> None:
    """Stop the runner of a repository that is not private, with no drain: the job it holds may be a stranger's."""
    stop(name, run_docker)
    try:
        github.delete_variable(repo)
    except Failed as failure:
        raise Failed(f"{repo}: it is not private, so its runner is stopped, but {VARIABLE} is still set: "
                     f"{failure}") from None
    print(f"{repo}: it is not private, so its runner is stopped and {VARIABLE} unset. Remove its registration too "
          f"({README})")


def turn_off(github, repo: str, name: str, run_docker, sleep, clock) -> None:
    # The drain reads the jobs, so a token that cannot is turned down here, before the delete, with nothing changed.
    try:
        private_now = github.is_private(repo)
        if private_now:
            github.label_jobs(repo)
    except Failed as failure:
        raise Failed(f"{repo}: {failure}; nothing changed, {VARIABLE} and the runner are as they were. "
                     f"`off` reads the queued jobs, which needs the token's Actions: read") from None
    if not private_now:
        shut(github, repo, name, run_docker)
        return
    github.delete_variable(repo)

    def wanted() -> int:
        try:
            return github.label_jobs(repo) if container_state(name, run_docker) == "running" else 0
        except Failed as failure:
            raise Failed(f"{repo}: {failure}; {VARIABLE} is unset, and the runner is left as it was") from None

    # A job queued before the delete still asks for this runner, so a running one stays up until none is left.
    deadline = clock() + DRAIN_WAIT
    while jobs := wanted():
        if clock() >= deadline:
            raise Failed(f"{repo}: {VARIABLE} is unset, but {jobs} job(s) still want the runner after {DRAIN_WAIT} s; "
                         f"it is left running, and `off` again stops it once they end")
        sleep(DRAIN_POLL)
    stop(name, run_docker)
    print(f"{repo}: off, {VARIABLE} unset, runner stopped")


def status(github, repo: str, name: str, run_docker) -> None:
    private_now = github.is_private(repo)
    if not private_now:
        shut(github, repo, name, run_docker)
    state = container_state(name, run_docker)
    runner = github.runner_status(repo, runner_name(name)) or "unregistered"
    print(f"{repo}: {VARIABLE}={github.variable(repo) or '(unset)'} container={state} runner={runner} "
          f"{OVERFLOW}={github.variable(repo, OVERFLOW) or '(unset)'}")
    if not private_now:
        raise Failed(f"{repo}: it is not private, so it may have no runner")


def overflow(github, repo: str, on: bool) -> None:
    if on:
        github.set_variable(repo, OVERFLOW, OVERFLOW_VALUE)
    else:
        github.delete_variable(repo, OVERFLOW)
    print(f"{repo}: overflow {f'on, {OVERFLOW}={OVERFLOW_VALUE}' if on else f'off, {OVERFLOW} unset'}")


def main(
    argv: list[str],
    environ=os.environ,
    make_github=GitHub,
    run_docker=docker,
    sleep=time.sleep,
    clock=time.monotonic
) -> int:
    parser = argparse.ArgumentParser(prog="ci-runner.py", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("on", "off", "status", "cache", "overflow"))
    parser.add_argument(
        "repos",
        nargs="*",
        metavar="repo",
        help="`status` and `cache` take every runner where none is named; `overflow` takes on or off "
             "first")
    args = parser.parse_args(argv)
    turn = args.repos.pop(0) if args.command == "overflow" and args.repos else None
    if args.command == "overflow" and turn not in ("on", "off"):
        parser.error("overflow takes on or off, then the repositories")
    if not args.repos and args.command not in ("status", "cache"):
        parser.error(f"{args.command} needs the repository to turn")
    try:
        names = served(args.command, run_docker)
        targets = [resolve(repo, names) for repo in args.repos or names]
        token = environ.get(TOKEN_ENV, "").strip()
        if not token:
            raise Refused(f"{TOKEN_ENV} is not set: the switch reads its token from there alone")
        github = make_github(token)
        # The Docker socket hands a job the host, so a public repository's pull requests never get this runner.
        if args.command == "on":
            for repo, _ in targets:
                if not github.is_private(repo):
                    raise Refused(f"{repo} is public: a job on this runner reaches the host through the Docker socket. "
                                  f"`off` stops one it still has")
        elif turn == "on":
            hold_to_minutes(github)
    except Refused as refusal:
        print(f"ci-runner: refused: {refusal}", file=sys.stderr)
        return 2
    except Failed as failure:
        print(f"ci-runner: {failure}", file=sys.stderr)
        return 1
    failed = False
    for repo, name in targets:
        try:
            if args.command == "on":
                turn_on(github, repo, name, run_docker, sleep, clock)
            elif args.command == "off":
                turn_off(github, repo, name, run_docker, sleep, clock)
            elif args.command == "cache":
                fill(github, repo, name, run_docker)
            elif args.command == "overflow":
                overflow(github, repo, turn == "on")
            else:
                status(github, repo, name, run_docker)
        except Failed as failure:
            print(f"ci-runner: {failure}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
