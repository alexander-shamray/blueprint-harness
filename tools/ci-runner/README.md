# The CI runner switch

A self-hosted GitHub Actions runner on the owner's machine for the private
targets whose entry in the owner's list says `runner` (`README.md`, *The
private targets*), whose Actions minutes are billed. The runners stay on,
before and after the included minutes reset, and those minutes take only what
overflows (*The included minutes*).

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
  directory and what is under it on the host: `_hostedtoolcache`,
  mounted at `/opt/hostedtoolcache`, which `AGENT_TOOLSDIRECTORY` names and
  where the `setup-*` actions keep the Node, Java and Python they download,
  and `_android-sdk`, mounted at `/opt/android-sdk`, which
  `ANDROID_SDK_ROOT` names, so `setup-android` finds its `sdkmanager` and
  packages there (#1094), and the home caches, as *The home caches* below
  says. Everything else in the container's layer starts empty.
- Each runner reads the archives of the actions its workflows pin from
  `/var/lib/ci-runner/_action-archives/<repo>` on the host, as *The actions'
  archives* below says.
- `ci-runner.py` is the switch. `on` starts a repository's runner, waits until
  GitHub lists it online, and only then sets the repository variable
  `CI_RUNS_ON` to `["self-hosted","ci-runner"]`. `off` first reads the
  jobs, then deletes the variable, so no new job asks for the runner, then
  waits until no job queued before the delete still wants it or runs on it,
  and only then stops it.
  After half an hour of jobs still wanting it, `off` leaves the runner
  running, exits 1, and stops it when run again once they end. `cache` fetches
  the actions' archives, the pinned git checkouts and the next Python (*The
  next Python*) and changes nothing else.
  `overflow on` sets a second variable, `CI_OVERFLOW_ON`, to `"ubuntu-latest"`,
  and `overflow off` deletes it; neither touches a runner (*The included
  minutes*).
- `payload/.github/workflows/gates.yml` runs each of its jobs where
  `CI_RUNS_ON` says, and on `ubuntu-latest` where it is unset, so a target
  that never sets it sees no change. A job that may overflow reads
  `CI_OVERFLOW_ON` first (*The included minutes*).

## The token

The switch reads a token from the `CI_RUNNER_TOKEN` environment variable and
from nowhere else, and prints nothing of it. Make it a fine-grained personal
access token whose repository access is the private targets with a runner
alone, with four repository permissions and one of the account's:

- **Administration**, read and write, to fetch a runner registration token
  and list the repository's runners;
- **Variables**, read and write, to set, read and delete `CI_RUNS_ON` and
  `CI_OVERFLOW_ON`;
- **Actions**, read, for `off` to list the queued and running jobs that
  still want the runner. `off` reads them once before it deletes the
  variable, so a token without it is turned down with nothing changed
  (#1067);
- **Contents**, read, for `on` and `cache` to read which actions the
  workflows pin and which git addresses the Compose files include. Without it
  `on` says so and goes on, and each job downloads them as before;
- **Plan**, of the account, read-only, for `overflow on` to read what is left
  of the included minutes. A token without it is turned down there, and
  nothing else needs it.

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

A repository opened later is caught in four places, none a reason to skip the
steps of *Before a repository is opened*:

- **Before each job**, `private-only.sh`, the runner's job-started hook, asks
  GitHub's git address for the repository with no token, which answers a public
  one and refuses a private one. On a public one it stops the container, so
  the job ends with no step run and GitHub reports the runner lost. Failing the
  hook alone would not do: a step with `if: always()` runs after it. Where
  GitHub gives no clear answer in five tries, the job ends the same way, but
  the container starts again. A workflow's `env:` does not reach the hook: the
  runner's source at the pinned version gives a hook its own and GitHub's
  variables alone. An image moved to another version is checked again.
- **Every hour**, Compose runs the same script as the container's health check,
  so an idle runner stops too. No clear answer changes nothing there but the
  container's health.
- **`status`** stops such a runner at once, whatever job it holds, unsets
  `CI_RUNS_ON` and exits 1. `off` does not wait for its jobs either.
- **The hourly watch** files an issue (*When it goes offline*). It runs on
  GitHub's runner and cannot reach the machine, so it stops nothing itself.

A runner started before `private-only.sh` came has neither the hook nor the
health check until an `off` and an `on` recreate it.

The runner is not ephemeral either: it serves job after job, and its tool
cache, home caches and anything a job leaves outside its workspace stay.
`gates.yml` runs each judge from the base commit before any head code, which
on GitHub's fresh runners keeps a head suite from steering a verdict; here a
head suite's leftovers reach the judges of every later run. An ephemeral
runner would have to register again for each job, which puts the switch's own
token in the container, so the risk is accepted for the owner's private
repositories, and it is one more reason the switch refuses a public one.

A container a job starts through the socket is the host's, not the runner's,
so the 6-CPU and 12-GB cap does not hold it.

## The actions' archives

A job's `Set up job` downloads every action it uses from
`codeload.github.com`, so a stall there ends the job before any step runs. The
runner first looks for `<owner>_<repo>/<commit>.tar.gz` in the directory
`ACTIONS_RUNNER_ACTION_ARCHIVE_CACHE` names, `/opt/action-archives` here, and
only reads there, so the switch fills it (#1320).

- **What it fetches**: the archive of each action pinned by commit in the
  default branch's workflows and in the composite actions the repository
  keeps, where the directory does not hold it yet. The fetch runs in a
  container of its own from the runner's image, so it works beside a runner
  that is on and touches none.
- **When**: each `on`, and `cache`, which is the one to run once a moved pin
  is on the default branch. Nothing runs it on a schedule. An archive no
  workflow pins any more stays, for the branches that still do.
- **What still downloads**: an archive that is missing, so a fetch that fails
  costs nothing but what the cache would have saved. That is always so for an
  action named by a tag or a branch, one spelled in another case than its
  repository's name, a private one, and one that only an action fetched here
  uses inside itself.
- **Why it is read-only**: it sits outside the work directory, so a job does
  not overwrite by accident an action a later job runs. The Docker socket
  still reaches it.
- **The runner's version**: the image `Dockerfile` pins carries 2.338.2, whose
  binaries name the variable and read the directory. An image moved to
  another version is checked again.

A runner started before its `compose.yml` had the mount does not read the
archives until it is recreated, by an `off` and an `on`.

## The next Python

`setup-python` downloads a Python its tool cache lacks inside the job that
first asks for it. So `on` and `cache` put the versions `PYTHONS` in
`ci-runner.py` names, 3.14 now, the version in use, in each runner's
`_hostedtoolcache` before a target's workflows ask for them (#1498). A move to
a later version adds it there first.

- **What it fetches**: the newest stable build for the image's Ubuntu that the
  manifest `setup-python` reads names, installed by the build's own
  `setup.sh`. Where any 3.14 is there whole, nothing is fetched, and a newer
  3.14 replaces none: the action takes what the cache holds.
- **Beside a running runner**: the fetch runs in a container of its own over
  the same directory, so a runner that is on needs no `off` and `on`; `cache`
  is enough.
- **A fetch that fails** costs nothing but what it would have saved, as an
  archive's does.

## The home caches

Five caches lie in the runner's work directory on the host, so a recreated
runner keeps them (#1400):

| On the host | In the runner | What fills it |
|---|---|---|
| `_nuget-packages` | `~/.nuget/packages` | NuGet |
| `_npm` | `~/.npm` | npm |
| `_gradle` | `~/.gradle` | Gradle and its wrapper |
| `_docker-compose` | `~/.cache/docker-compose` | Compose, with the checkout of each git address a file includes |
| `_dotnet` | `/opt/dotnet` | `setup-dotnet`, which `DOTNET_INSTALL_DIR` sends there |

- **The first `on` after the mounts came**: a container made before them holds
  the caches in its own layer. Before `on` replaces such a container, running
  or stopped, it copies them to the host. A copy that fails ends the `on` with
  the container as it was, so nothing is lost and `on` again tries anew. `on`
  over a runner already online replaces nothing and copies nothing, so moving
  a runner to the mounts takes an `off` and an `on`.
- **The pinned git checkouts**: Compose fetches an included git address at a
  commit once and keeps it, but a new commit is fetched by the first job that
  meets it, silently, for as long as the line takes. `on` and `cache` fetch it
  ahead, for each `https` address with a whole commit that a YAML file outside
  `.github/` on the default branch includes or extends. An entry is one to a
  line, as `- <address>`, `path:` or `file:`. A build's `context` is
  BuildKit's to keep and is not fetched, nor is a private repository's
  address, since the fetch holds no token. A fetch has half an hour.
- **What is deleted**: at the end of a job, once a day, the runner deletes what
  no job has read for 30 days, then, while the five together hold over 20 GB,
  what was read longest ago. `job-completed.sh` is the runner's end-of-job hook
  and `prune_caches.py` does the work; the job's log has its line, and a prune
  that fails or takes over five minutes does not fail the job. A package, a
  Gradle distribution, a checkout or an SDK goes whole. A .NET runtime stays
  while an SDK that runs on it does.
- **What it does not delete**: Gradle's own bookkeeping, which Gradle cleans,
  and what of the .NET directory follows no runtime's version: its own files,
  `sdk-manifests` and the .NET Standard pack. They count towards the 20 GB.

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
py -3.14 tools/ci-runner/ci-runner.py on <repo>...
py -3.14 tools/ci-runner/ci-runner.py status <repo>...
py -3.14 tools/ci-runner/ci-runner.py cache <repo>...
py -3.14 tools/ci-runner/ci-runner.py off <repo>...
py -3.14 tools/ci-runner/ci-runner.py overflow on <repo>...
py -3.14 tools/ci-runner/ci-runner.py overflow off <repo>...
```

Each `<repo>` is a private target with a runner, as `name` or
`alexander-shamray/name`; `status` or `cache` with none takes every one, and
`status` and `off` take one off the owner's list that still has a container. The
first `on` builds the image, which takes a few minutes. `on` over a runner
already running and online only fetches the archives, checkouts and Python it lacks and
sets the variable, so the job it holds runs on. A runner stopped by `off` keeps
its registration, and `restart: unless-stopped` brings a
running one back after a reboot and leaves a stopped one stopped.

GitHub removes a self-hosted runner that has been offline for two weeks. `on`
finds a registration GitHub no longer lists and clears its volume, so the
runner registers again. A runner is online once GitHub says so and its
container runs; where GitHub said so before the start, which may be the last
session's word, the next poll has to find both again. If a runner is not online
within five minutes, or a step fails once its container is being replaced, `on`
deletes `CI_RUNS_ON`, should an earlier `on` have set it, and exits 1, naming
the failed step or the Compose service whose log says why.

## Before a repository is opened

A registration outlives the change of visibility, so before a repository with a
runner is made public:

1. Run `off <repo>`, and see `container=exited` or `container=absent` in
   `status <repo>`.
2. Remove the registration: in the repository's *Settings*, *Actions*,
   *Runners*, open `ci-runner-<repo>` and choose *Remove*. The credentials left
   in the volume `ci-runner_<repo>` then open nothing.
3. Remove what is left here: `docker rm` the container `docker ps --all` lists
   for it, then `docker volume rm ci-runner_<repo>`.
4. Take `runner` out of its entry in the owner's list, then open it.

`off` and `status` take any repository that still has a container here, so one
taken off the list too early can still be switched off, while the token reaches
it.

## The included minutes

GitHub gives a private repository's jobs on its own runners a monthly amount
free, and no paid minute is ever to be used: the owner's decision of
2026-12-24. The runner takes the checks, and the included minutes only what
overflows while its queue is long.

- **What is read**: `/conduct` asks GitHub for the month's usage summary of
  each private target and for the last whole day's, and for the jobs that
  asked for each runner in the last hour, over the runs made within a day.
  `conduct_board.py minutes --run <run>` prints it, `status` prints the last
  reading on one line, and the run viewer shows it. An answer is kept ten
  minutes.
- **What the sessions' token needs**: the account permission *Plan*,
  read-only, which only the owner can give, and *Actions*, read, on each
  private target. Without *Plan* GitHub answers 403, and the line says so.
- **The amount**: `actions` in `.harness/conduct.json`. `included_minutes` is
  the plan's, 2000 on GitHub Free and 3000 on Pro. The file holds the owner's,
  3000, which the billing page showed on 2026-12-24; a lower one leaves the
  difference unused each month. Without it only what is used is printed.
  GitHub gives the amount in dollars and guides by $0.006 a minute on its
  standard Linux runner, so a minute on a dearer runner takes more than one.
- **What it does not see**: a private repository of the account that is not in
  the owner's list takes from the same amount uncounted. A private target's
  minute that cost money makes what is left none, whatever the sum says.
- **The advice**: each `wake` prints one of three.

  | Advice | When |
  |---|---|
  | `checks stop` | Under `reserve_minutes` are left, 200 unless set |
  | `checks overflow` | A job has been queued for a runner for over `overflow_wait_minutes`, 10 unless set, and the reserve is left |
  | `checks local` | Neither, or what is left was not read |

  After an overflow was advised, `checks local` ends on the `overflow off`
  line once no job waits for that runner, in one reading and not again until
  another overflow is advised. It does not say so as soon as the
  queue is short, which would have the switch turned back and forth by hand.

- **The switch is the owner's.** The sessions' token writes no variable, so
  `/conduct` hands over the `overflow on` or `overflow off` line. `overflow
  on` reads the minutes again itself and is refused, with nothing set, where
  they were not read, `included_minutes` is not set, or less than the reserve
  is left. `overflow off` reads nothing and always goes.
- **The reserve is above zero**, and a file that says otherwise counts as
  unread: the usage GitHub reports lags behind the jobs. One private target
  used about 62 minutes an hour over 25 hours, so 200 is some three hours of
  it. No key allows a paid minute.
- **What moves**: the jobs whose `runs-on` reads `CI_OVERFLOW_ON` before
  `CI_RUNS_ON`, as `payload/.github/workflows/gates.yml` says of its own. A
  target's other workflows move nothing until theirs read it the same way.

**GitHub's own budget is the hard bound**, since a job already queued runs on
whatever the advice says. On <https://github.com/settings/billing>, under
*Budgets and alerts*:

1. *New budget*, then *Product-level budget*, and Actions as the product.
2. The whole account as the scope, and 0 as the amount.
3. Tick *Stop usage when budget limit is reached*: without it GitHub only
   sends mail. Then *Create budget*.

GitHub's documents do not say in so many words that a $0 budget leaves the
included amount usable, so look once, after setting it, that a job on GitHub's
runner still starts.

## When it goes offline

A job queued while the runner's machine is off is given to nobody, and GitHub
cancels it after 24 hours with no step run. Nothing on the runner can say so,
since a job that would report it queues there too. So this repository's
`.github/workflows/runner-watch.yml` runs `runner_watch.py` hourly on GitHub's
own runner, where a public repository's minutes are free, over each private
target the owner's list gives a runner.

- **What it takes for offline**: a job on the runner's label queued for an
  hour while none on it runs, seen twice a minute apart. It reads jobs and not
  the runner's own state, which takes the Administration permission the
  sync's token does not have, so an outage with nothing queued is not
  reported.
- **What it does**: it files `No runner is taking the jobs of private target
  <n>` in this repository, once per outage, `<n>` being the target's place in
  the owner's list, and closes the issue once the runner has begun a job since.
  The queue emptying does not close it, since GitHub cancelling the jobs
  empties it too. After an `off`, close it by hand: while it is open the next
  outage files nothing.
- **A target that is no longer private**: it files `A self-hosted runner is set
  for private target <n>, which is no longer private`, judges none of its jobs,
  and closes the issue once the repository is private again. It cannot see
  whether the runner is still on, so it files after an `off` too, until the
  entry in the owner's list gives no runner. Then close the issue by hand.
- **What it reads with**: `HARNESS_SYNC_TOKEN`: the jobs by its Actions
  read-only permission (`README.md`, *The sync workflow*), the visibility by
  the Metadata one every such token has. The issue is written with the
  workflow's own token.
- **What it misses**: GitHub starts a schedule late or drops it, so a report
  can come hours into an outage. A target that cannot be read turns the run
  red and files nothing.

A run of `main` cancelled so is still filed as a red `main` where the target
files one, and the shared recorder then writes at the top of that issue that
no runner took the jobs (`docs/harness/working-rules.md`, *CI*).

## What it moves

Only a job whose `runs-on` reads `CI_RUNS_ON`. The gates read it once the sync
carrying this `gates.yml` lands in a target; each target's own workflows, such
as its `ci.yml`, move only once their `runs-on` reads it the same way.

## Tests

```bash
py -3.14 -m unittest discover -s tools/ci-runner -t tools/ci-runner
```

The suites hold when the watch files, stays silent and closes, and that it
names no target; what a repository that is no longer private does to the hook,
the health check, `status`, `off` and the watch, with stand-ins for GitHub and
Docker; and the switch's refusals, its order on and off, that it
prints no token, and that what it hands Compose runs a runner for each
repository it serves, under the label it sets, with its work directory off
`/tmp` and Testcontainers pointed at `host.docker.internal` and its tool cache,
Android SDK and home caches kept on the host, and that an older container's
caches are copied out before it is replaced, and what the prune deletes and
leaves, and which actions' archives, git checkouts and Python it fetches and that a
failed fetch stops no `on`, and that `overflow on` sets nothing on an
unread or a low amount, and that the image carries the `shellcheck` a
target's `workflow-lint` job needs (#1051).
`harness_sync/tests/test_gate_workflows.py` holds that each `gates.yml` job
runs on `ubuntu-latest` with the variable unset. The two base images in
`Dockerfile` are pinned by digest and moved by hand.
