# The CI runner switch

A self-hosted GitHub Actions runner on the owner's machine for the private
targets whose entry in the owner's list says `runner` (`README.md`, *The
private targets*), whose Actions minutes are billed. It is meant to be on while
their budget is spent, until the included minutes reset on 2027-01-01, and off
otherwise.

- `compose.yml` writes one service and one volume, for a stand-in named
  `private-target`, since this repository names no private target. The switch
  writes them out once per runner, under each repository's own name, and hands
  Compose the result on its stdin, so `docker compose -f compose.yml` alone
  only builds the image.
- Compose runs one Linux runner container per private target, built
  from `Dockerfile`, and keeps each registration in a volume, so a runner
  registers once. Each container is capped at 6 CPUs and 12 GB.
- Each runner's work directory is `/var/lib/ci-runner/<repo>`, at the same
  path in the runner and on the Docker engine's host, so a job's
  `docker compose` mounts what the job sees. It is not under `/tmp`: Docker
  Desktop's Linux VM mounts its `/tmp` as a RAM-backed tmpfs with `noexec`,
  so a tool a job unpacks into its work directory, such as the Python
  `actions/setup-python` installs, cannot run there, and a build's output
  would fill the VM's memory. The VM's `/var/lib` is on its disk and runs
  what is put there (#1038).
- A runner is recreated by each `on` that starts it, whose fresh
  registration token changes its environment, and after a change to
  `compose.yml` or `Dockerfile`. It keeps its registration volume, its work
  directory and two directories under it on the host: `_hostedtoolcache`,
  mounted at `/opt/hostedtoolcache`, which `AGENT_TOOLSDIRECTORY` names and
  where the `setup-*` actions keep the Node, Java and Python they download,
  and `_android-sdk`, mounted at `/opt/android-sdk`, which
  `ANDROID_SDK_ROOT` names, so `setup-android` finds its `sdkmanager` and
  packages there. Everything else in the container's layer, its home
  directory with Gradle's and npm's caches included, starts empty, and the
  next job fills it again (#1094).
- `ci-runner.py` is the switch. `on` starts a repository's runner, waits until
  GitHub lists it online, and only then sets the repository variable
  `CI_RUNS_ON` to `["self-hosted","ci-runner"]`. `off` first reads the
  jobs, then deletes the variable, so no new job asks for the runner, then
  waits until no job queued before the delete still wants it or runs on it,
  and only then stops it.
  After half an hour of jobs still wanting it, `off` leaves the runner
  running, exits 1, and stops it when run again once they end.
- `payload/.github/workflows/gates.yml` runs each of its jobs where
  `CI_RUNS_ON` says, and on `ubuntu-latest` where it is unset, so a target
  that never sets it sees no change.

## The token

The switch reads a token from the `CI_RUNNER_TOKEN` environment variable and
from nowhere else, and prints nothing of it. Make it a fine-grained personal
access token whose repository access is the private targets with a runner
alone, with three permissions:

- **Administration**, read and write, to fetch a runner registration token
  and list the repository's runners;
- **Variables**, read and write, to set, read and delete `CI_RUNS_ON`;
- **Actions**, read, for `off` to list the queued and running jobs that
  still want the runner. `off` reads them once before it deletes the
  variable, so a token without it is turned down with nothing changed
  (#1067).

The token never enters a container. The switch fetches a registration token
with it, valid for an hour and good only for registering a runner, and hands
that to Compose in its environment; the runner unsets its configuration
variables before any job runs.

## Why only a private repository

Each runner holds the host's Docker socket, so that a job running
`docker compose` works. Whoever controls that socket controls the machine, and
a job is code a pull request wrote. So the switch refuses a public
repository: `on` asks GitHub for each one's visibility before it starts
anything, and turns every one down if any is public.

The runner is not ephemeral either: it serves job after job, and its tool
cache, home directory and anything a job leaves outside its workspace stay.
`gates.yml` runs each judge from the base commit before any head code, which
on GitHub's fresh runners keeps a head suite from steering a verdict; here a
head suite's leftovers reach the judges of every later run. An ephemeral
runner would have to register again for each job, which puts the switch's own
token in the container, so the risk is accepted for the owner's private
repositories, and it is one more reason the switch refuses a public one.

A container a job starts through the socket is the host's, not the runner's,
so the 6-CPU and 12-GB cap does not hold it.

## Reaching a container a job starts

A port such a container publishes is on Docker Desktop's host, not on the
job's 127.0.0.1: a job reaches it on `host.docker.internal`, which Docker
Desktop resolves in every container, so a test hands its client that name,
never `127.0.0.1`. Testcontainers would otherwise take the started
container's network gateway as the host, which on Docker Desktop never
reaches its resource reaper, and every fixture fails after about a minute
with `ResourceReaperException`. So `compose.yml` sets
`TESTCONTAINERS_HOST_OVERRIDE` to `host.docker.internal` in each runner's
environment, which every job inherits, and a target needs no step of its own
to set it (#1056).

## Turning it on and off

From the repository root, in PowerShell, with Docker running:

```powershell
$env:CI_RUNNER_TOKEN = Read-Host -MaskInput 'token'
py -3.12 tools/ci-runner/ci-runner.py on <repo>...
py -3.12 tools/ci-runner/ci-runner.py status <repo>...
py -3.12 tools/ci-runner/ci-runner.py off <repo>...
```

Each `<repo>` is a private target with a runner, as `name` or
`alexander-shamray/name`; `status` with none reads every one. The first `on`
builds the image, which takes a few minutes. `on` over a runner already running
and online only sets the variable, so the job it holds runs on. A runner
stopped by `off` keeps its registration, and `restart: unless-stopped` brings a
running one back after a reboot and leaves a stopped one stopped.

GitHub removes a self-hosted runner that has been offline for two weeks. `on`
finds a registration GitHub no longer lists and clears its volume, so the
runner registers again. If a runner is not online within five minutes, `on`
deletes `CI_RUNS_ON`, should an earlier `on` have set it, exits 1, and names
the Compose service whose log says why.

Turn it off on 2027-01-01, once GitHub's own runners are paid for again.

## What it moves

Only a job whose `runs-on` reads `CI_RUNS_ON`. The gates read it once the sync
carrying this `gates.yml` lands in a target; each target's own workflows, such
as its `ci.yml`, move only once their `runs-on` reads it the same way.

## Tests

```bash
py -3.12 -m unittest discover -s tools/ci-runner -t tools/ci-runner
```

The suite holds the switch's refusals, its order on and off, that it prints no
token, and that what it hands Compose runs a runner for each repository it
serves, under the label it sets, with its work directory off `/tmp` and
Testcontainers pointed at `host.docker.internal` and its tool cache and Android
SDK kept on the host, and that the image carries the `shellcheck` a target's
`workflow-lint` job needs (#1051). `harness_sync/tests/test_gate_workflows.py`
holds that each `gates.yml` job runs on `ubuntu-latest` with the variable
unset. The two base images in `Dockerfile` are pinned by digest and moved by
hand.
