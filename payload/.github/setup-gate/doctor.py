"""Sets a machine up from the setup manifests: .github/setup-gate/README.md, *The doctor*, owns its commands.

`doctor.sh` and `doctor.ps1` start it, installing Python 3.12 first where there is none."""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import NamedTuple

import setup_docs
from setup_docs import SetupError

FIELDS = ("item", "found", "wanted", "status", "fix")
# How long a first step may run where the manifest gives it no `minutes`.
MINUTES = 15
# An install line that opens on apt: its packages join one elevated run, and what follows `&&` runs after it.
APT = re.compile(r"sudo apt(?:-get)? install ((?:[a-z0-9][a-z0-9.+-]*)(?: [a-z0-9][a-z0-9.+-]*)*)(?: && (.+))?")
# One package apt does not know fails a joint install whole, so each is installed apart, under the one `sudo`.
APT_SCRIPT = 'apt-get update; bad=0; for p in "$@"; do apt-get install -y "$p" || bad=1; done; exit $bad'
# The value of a secret's `store` that keeps it as the user's environment variable rather than handing it to a program.
USER_ENVIRONMENT = "user-environment"
MARK = "# set by the setup doctor"
# The harness's private targets, beside the clones: its repository is public, so `targets.json` names none of them.
PRIVATE = Path(".private") / "harness-targets.json"


class Repo(NamedTuple):
    slug: str
    path: Path

    @property
    def name(self) -> str:
        return self.slug.split("/")[-1]


class Step(NamedTuple):
    """An install line: whether it needs an administrator, and whether it changes the system's settings."""

    line: str
    elevated: bool
    settings: bool


class Listed(NamedTuple):
    """A secret as the manifest lists it: what to call it, how to get it and where its value goes, never the value."""

    name: str
    what: str
    how: str
    create: str = ""
    login: str = ""
    env: str = ""
    check: dict | None = None
    store: str | list[str] = ""
    optional: bool = False


def say(text: str = "") -> None:
    print(text, flush=True)


def ask(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("y", "yes")
    except EOFError:
        say()
        return False


def execute(argv: list[str]) -> int:
    """Run a program in this terminal, so it can show its progress and ask for a password itself."""
    try:
        # By the path `which` finds: Windows starts an npm-installed program, a `.cmd`, by no other.
        return subprocess.run([shutil.which(argv[0]) or argv[0], *argv[1:]]).returncode
    except OSError as exc:
        say(f"cannot run {argv[0]}: {exc}")
        return 127


# The repositories.


def home(root: Path) -> Path:
    """The directory the clones sit in: the main checkout's parent, from a linked worktree too."""
    done = setup_docs.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"])
    if done is not None and done[0] == 0:
        return Path(done[1].strip()).parent.parent
    return root.resolve().parent


def private_slugs(above: Path) -> list[str]:
    """The private targets of the owner's list beside the clones, which no document names; none on a machine with none."""
    path = above / PRIVATE
    if not path.is_file():
        return []
    try:
        return [entry["repo"] for entry in json.loads(path.read_text(encoding="utf-8"))]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SetupError(f"{path} is not the list of private targets: {type(exc).__name__}") from None


def selected(root: Path, name: str | None, everything: bool) -> list[Repo]:
    """This repository, the one named, or all of them in the order to set them up, which only the harness lists."""
    manifest = setup_docs.load(root)
    own = Repo(manifest["repo"], root)
    if not everything and name in (None, own.name, own.slug):
        return [own]
    if not (root / setup_docs.TARGETS).is_file():
        raise SetupError(f"only {setup_docs.FIRST[0]} lists the other repositories; run this from its clone")
    above = home(root)
    others = [*setup_docs.ordered(root, manifest)[1:], *private_slugs(above)]
    repos = [own, *(Repo(slug, above / slug.split("/")[-1]) for slug in others)]
    if everything:
        return repos
    found = [repo for repo in repos if name in (repo.name, repo.slug)]
    if not found:
        raise SetupError(f"no repository {name!r}; there is {', '.join(repo.name for repo in repos)}")
    return found


class Survey(NamedTuple):
    """A repository's manifest and the roles to read in it; with no manifest, `cloned` says which half is missing."""

    repo: Repo
    cloned: bool
    manifest: dict | None
    roles: list[str]


def survey(repos: list[Repo], role: str | None) -> list[Survey]:
    out = []
    for repo in repos:
        if not (repo.path / setup_docs.MANIFEST).is_file():
            out.append(Survey(repo, (repo.path / ".git").exists(), None, []))
            continue
        manifest = setup_docs.load(repo.path)
        roles = [name for name in manifest["roles"] if role in (None, name)]
        out.append(Survey(repo, True, manifest, roles))
    if role and not any(seen.roles for seen in out) and any(seen.manifest for seen in out):
        raise SetupError(f"no role {role!r} in {', '.join(seen.repo.name for seen in out if seen.manifest)}")
    return out


def doctor_line(manifest: dict, system: str) -> str:
    """How this machine starts the doctor from this clone's root."""
    if system == "windows":
        return f"powershell -ExecutionPolicy Bypass -File {setup_docs.beside(manifest, 'doctor.ps1')}"
    return f"bash {setup_docs.beside(manifest, 'doctor.sh')}"


# The check.


def listed(role: dict) -> list[Listed]:
    """The role's secrets; a key this doctor does not know is passed over, as a newer clone's manifest may hold one."""
    return [Listed(**{key: entry[key] for key in Listed._fields if key in entry}) for entry in role["secrets"]]


def presence(item: Listed, runner, environ) -> str:
    """`ok`, `missing`, `unknown` where the list that would name it cannot be read, or `by hand` where the manifest
    gives no way to tell. Its presence alone is read, never its value."""
    if item.env:
        return "ok" if environ.get(item.env) else "missing"
    if item.check is None:
        return "by hand"
    names = item.check.get("names")
    result = runner(item.check["run"])
    if result is None or result[0] != 0:
        return "unknown" if names else "missing"
    return "ok" if not names or names in result[1].split() else "missing"


def secret_row(item: Listed, line: str, runner, environ) -> tuple[str, ...]:
    status = presence(item, runner, environ)
    fix = "" if status == "ok" else item.login or (line if item.store else item.how)
    shown = status + (", optional" if item.optional and status not in ("ok", "by hand") else "")
    return item.name, "yes" if status == "ok" else "-", "present", shown, fix


def check(repos: list[Repo], role: str | None, system: str, line: str, own: str, runner, environ) -> dict:
    """Every repository's clone, tools and secrets, each with an `ok`, and one over them all. `line` starts the doctor
    in the clone of `own`, so a fix for any other repository names it."""
    report = {"system": system, "ok": True, "repos": {}}
    for repo, cloned, manifest, roles in survey(repos, role):
        rows = [(
            "clone",
            str(repo.path) if cloned else "-",
            "present",
            "ok" if cloned else "missing",
            "" if cloned else f"{line} clone --repo {repo.name}")]
        if cloned and manifest is None:
            rows.append((setup_docs.MANIFEST, "-", "present", "none yet", ""))
        entry = {"ok": cloned, "items": [dict(zip(FIELDS, row)) for row in rows], "roles": {}}
        for name in roles:
            tools, ok = setup_docs.check_tools(repo.path, name, system, runner)
            again = f"{line} secrets --role {name}" + ("" if repo.slug == own else f" --repo {repo.name}")
            held = [secret_row(item, again, runner, environ) for item in listed(manifest["roles"][name])]
            ok = ok and all(row[3] in ("ok", "by hand") or row[3].endswith(", optional") for row in held)
            entry["roles"][name] = {"ok": ok, "items": [dict(zip(FIELDS, row)) for row in [*tools, *held]]}
            entry["ok"] = entry["ok"] and ok
        report["ok"] = report["ok"] and entry["ok"]
        report["repos"][repo.name] = entry
    return report


def print_rows(rows: list[tuple[str, ...]]) -> None:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    for row in rows:
        say(("  ".join(cell.ljust(width) for cell, width in zip(row, widths)) + "  " + row[-1]).rstrip())


def print_check(report: dict) -> None:
    """One table, the repository and role a column of it."""
    rows = [("where", *FIELDS)]
    for repo, entry in report["repos"].items():
        rows += [(repo, *item.values()) for item in entry["items"]]
        for role, checked in entry["roles"].items():
            rows += [(f"{repo} {role}", *item.values()) for item in checked["items"]]
    print_rows(rows)


def once(runner):
    """`runner`, asked once for each command: a check of every repository and role repeats most of them."""
    answers: dict[tuple[str, ...], tuple[int, str] | None] = {}

    def ask_once(argv):
        key = tuple(argv)
        if key not in answers:
            answers[key] = runner(argv)
        return answers[key]

    return ask_once


# The install.


def lacking(repos: list[Repo], role: str | None, system: str, runner, optional: bool) -> list[tuple[dict, tuple]]:
    """Each tool not ok, once, with its row: an optional one only where those are wanted."""
    found = {}
    for repo, _, manifest, roles in survey(repos, role):
        for name in roles:
            for tool in setup_docs.role_tools(manifest, name, system):
                row = setup_docs.tool_row(repo.path, tool, system, runner)
                if row[3] != "ok" and (optional or not tool.get("optional")):
                    found.setdefault((row[0], row[2], row[4]), (tool, row))
    return list(found.values())


def plan(tools: list[dict], system: str) -> tuple[list[str], list[Step]]:
    """The apt packages to install in one elevated run, and every other install line, each once. A line ending in a
    full stop is prose: it and a tool with no line are left to the steps and pages printed at the end."""
    packages: dict[str, None] = {}
    steps: dict[str, Step] = {}
    for tool in tools:
        line = tool.get("install", {}).get(system, "")
        if line.endswith("."):
            continue
        settings = system in tool.get("settings", ())
        match = APT.fullmatch(line) if system == "linux" and not settings else None
        if match:
            packages.update(dict.fromkeys(match.group(1).split()))
            line = match.group(2) or ""
        if line:
            steps.setdefault(line, Step(line, system in tool.get("elevated", ()), settings))
    return list(packages), list(steps.values())


def unattended(line: str) -> str:
    """The line with its package manager told not to ask again: the plan was agreed to as a whole."""
    if line.startswith("winget install "):
        return f"{line} --accept-package-agreements --accept-source-agreements"
    return re.sub(r"\bsudo apt(?:-get)? install ", "sudo apt-get install -y ", line)


def runnable(line: str) -> bool:
    """Whether the line's first program is on PATH, said where it is not."""
    words = line.split()
    program = words[1] if words[0] == "sudo" and len(words) > 1 else words[0]
    if shutil.which(program) is None:
        say(f"not run, since {program} is not installed: {line}")
        return False
    return True


def is_administrator() -> bool:
    import ctypes

    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def elevated_argv(lines: list[str], administrator: bool) -> list[str]:
    """One administrator's PowerShell that runs every line, so Windows asks once. The script goes as an encoded
    argument, not a file another program could rewrite before it runs."""
    script = "\n".join(["$bad = 0", *(f"{line}\nif ($LASTEXITCODE) {{ $bad = 1 }}" for line in lines), "exit $bad"])
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    if administrator:
        return ["powershell", "-NoProfile", "-EncodedCommand", encoded]
    return [
        "powershell",
        "-NoProfile",
        "-Command",
        f"$p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList '-NoProfile','-EncodedCommand',"
        f"'{encoded}'; exit $p.ExitCode"]


def run_plan(packages: list[str], steps: list[Step], system: str, executor, administrator=is_administrator) -> None:
    """The elevated run first, then each other line; the check that follows judges them, not their exit codes."""
    if packages and runnable("apt-get install"):
        say(f"installing with apt: {' '.join(packages)}")
        if executor(["sudo", "sh", "-c", APT_SCRIPT, "sh", *packages]) != 0:
            say("apt did not install every package")
    if system == "windows":
        together = [step for step in steps if step.elevated]
        steps = [step for step in steps if not step.elevated]
        lines = [unattended(step.line) for step in together if runnable(step.line)]
        if lines:
            say("installing as administrator:\n" + "\n".join(f"  {line}" for line in lines))
            if executor(elevated_argv(lines, administrator())) != 0:
                say("the administrator's run did not install every tool")
    for step in steps:
        refresh_path(system)
        if not runnable(step.line):
            continue
        line = unattended(step.line)
        say(f"running: {line}")
        argv = ["powershell", "-NoProfile", "-Command", line] if system == "windows" else shell_argv(line, "bash")
        if executor(argv) != 0:
            say(f"failed: {line}")
    refresh_path(system)


def refresh_path(system: str) -> None:
    """Add what an installer put on PATH since this process started: a terminal reads it only when it opens."""
    found = []
    if system == "windows":
        import winreg

        for hive, key in (
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            (winreg.HKEY_CURRENT_USER, "Environment")
        ):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    found += os.path.expandvars(winreg.QueryValueEx(handle, "Path")[0]).split(os.pathsep)
            except OSError:
                continue
    else:
        found = [
            str(Path.home() / ".local/bin"),
            str(Path.home() / ".dotnet/tools"),
            "/opt/homebrew/bin",
            "/usr/local/bin"]
    have = os.environ.get("PATH", "").split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join(have + [path for path in found if path and path not in have])


def install(
    repos: list[Repo],
    role: str | None,
    system: str,
    yes: bool,
    optional: bool,
    runner,
    asker=ask,
    executor=execute,
    browse=webbrowser.open
) -> int:
    """Install what the check finds missing, asked for once, a change to the system's settings apart; then check
    again, and open the download page of each tool still missing."""
    whole = "every tool" if optional else "every tool not marked optional"
    missing = lacking(repos, role, system, once(runner), optional)
    if not missing:
        say(f"{whole} is installed")
        return 0
    # A wrong program is installed and shadowed by another: PATH is what mends it, as its fix says.
    packages, steps = plan([tool for tool, row in missing if not row[3].startswith("wrong")], system)
    plain, settings = [s for s in steps if not s.settings], [s for s in steps if s.settings]
    if packages or plain:
        say("To install:")
        for line in [*([f"apt packages: {' '.join(packages)}"] if packages else []), *(step.line for step in plain)]:
            say(f"  {line}")
        if not yes and not asker("Install these? [y/N] "):
            say("nothing was installed")
            return 1
    if settings:
        say("These change this system's settings, and --yes does not cover them:")
        for step in settings:
            say(f"  {step.line}")
        if not asker("Run them? [y/N] "):
            settings = []
    if packages or plain or settings:
        run_plan(packages, [*settings, *plain], system, executor)
    left = lacking(repos, role, system, once(runner), optional)
    if not left:
        say(f"{whole} is installed; open a new terminal, so its PATH holds them")
        return 0
    say("Still missing:")
    for tool, row in left:
        say(f"- {row[0]}: {row[3]}, found {row[1]}, wanted {row[2]}. {row[4]}")
        if row[3].startswith("wrong"):
            continue
        if "steps" in tool and tool["steps"] != row[4]:
            say(f"  {tool['steps']}")
        if "download" in tool:
            say(f"  Download page: {tool['download']}")
            if not yes:
                browse(tool["download"])
    say("Follow those, open a new terminal, then run the check again.")
    return 0 if all(tool.get("optional") for tool, _ in left) else 1


# The first steps, each run bounded in time.


def git_bash() -> str | None:
    """Git for Windows' bash, found beside git: the first one on PATH can be WSL's, which runs nothing here."""
    git = shutil.which("git")
    for folder in Path(git).resolve().parents[:3] if git else ():
        if (folder / "bin/bash.exe").is_file():
            return str(folder / "bin/bash.exe")
    return None


def shell_argv(script: str, shell: str) -> list[str]:
    if shell == "bash":
        program = git_bash() if os.name == "nt" else shutil.which("bash")
        options = ["-e", "-o", "pipefail", "-c"]
    else:
        program = shutil.which("pwsh") or shutil.which("powershell")
        options = ["-NoProfile", "-NonInteractive", "-Command"]
    if program is None:
        raise SetupError(f"no {shell} to run a step in")
    return [program, *options, script]


def step_argv(commands: list[str], shell: str, system: str) -> list[str]:
    """The step as one script that stops at the first failure, `py -3.12` spelt as this system spells it."""
    if system != "windows":
        commands = [re.sub(r"\bpy -3\.12(?!\S)", "python3.12", command) for command in commands]
    if shell != "bash":
        commands = [
            "$ErrorActionPreference = 'Stop'",
            *(f"{command}\nif ($LASTEXITCODE) {{ exit $LASTEXITCODE }}" for command in commands)]
    return shell_argv("\n".join(commands), shell)


def stop(process: subprocess.Popen) -> None:
    """End the process and what it started."""
    if os.name == "nt":
        if process.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        for sign in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, sign)
            except (ProcessLookupError, PermissionError):
                break
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                continue
            time.sleep(0.5)
    try:
        process.wait(30)
    except subprocess.TimeoutExpired:
        say(f"process {process.pid} is still running")


def answers(url: str) -> bool:
    return setup_docs.probe(url, attempts=1) == ""


def bounded(argv: list[str], cwd: Path, seconds: float, ready: str = "", answering=answers) -> str:
    """Empty when the program ends well in time, or, with a `ready` URL, once that answers, when it is stopped;
    otherwise what went wrong. It reads no input, so a step that would ask fails rather than waits."""
    if ready and answering(ready):
        return f"{ready} answered before the step ran, so another program holds it"
    process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, start_new_session=os.name != "nt")
    deadline = time.monotonic() + seconds
    ended = False
    try:
        if not ready:
            try:
                code = process.wait(seconds)
            except subprocess.TimeoutExpired:
                return f"did not end in {seconds / 60:g} minutes"
            ended = True
            return f"exit {code}" if code else ""
        while time.monotonic() < deadline:
            if process.poll():
                return f"exit {process.returncode} before {ready} answered"
            if answering(ready):
                return ""
            time.sleep(1)
        return f"{ready} did not answer in {seconds / 60:g} minutes"
    finally:
        if not ended:
            stop(process)


def run_step(step: dict, commands: list[str], cwd: Path, system: str, runner=bounded) -> str:
    try:
        argv = step_argv(commands, step.get("shell", "bash"), system)
        return runner(argv, cwd, 60 * step.get("minutes", MINUTES), step.get("ready", ""))
    except (OSError, SetupError) as exc:
        return str(exc)


def smoke(repos: list[Repo], role: str | None, system: str, runner=bounded) -> int:
    """Each repository's first steps, in the manifest's order, and a table of how each ended."""
    rows = [("where", "step", "seconds", "result")]
    failed = False
    for repo, cloned, manifest, roles in survey(repos, role):
        if manifest is None:
            rows.append((repo.name, "-", "-", f"no {setup_docs.MANIFEST} yet" if cloned else "not cloned"))
            failed = failed or not cloned
        for name in roles:
            for step in manifest["roles"][name]["steps"]:
                commands = step.get("smoke", step["commands"])
                if not commands:
                    rows.append((f"{repo.name} {name}", step["title"], "-", "by hand"))
                    continue
                say(f"{repo.name} {name}, {step['title']}: {'; '.join(commands)}")
                start = time.monotonic()
                reason = run_step(step, commands, repo.path, system, runner)
                failed = failed or bool(reason)
                rows.append((f"{repo.name} {name}", step["title"], f"{time.monotonic() - start:.0f}", reason or "ok"))
    print_rows(rows)
    return 1 if failed else 0


def clone(repos: list[Repo], system: str, runner, executor=execute, stepper=bounded) -> int:
    """Clone each repository not yet there, then run its first-time steps, which a clone cut short is owed too."""
    failed = []
    for repo in repos:
        if (repo.path / ".git").exists():
            say(f"{repo.name}: already at {repo.path}")
        elif executor(["gh", "repo", "clone", repo.slug, str(repo.path)]) != 0:
            say(f"{repo.name}: not cloned; sign in with `gh auth login` to an account that can read {repo.slug}")
            failed.append(repo.name)
            continue
        if not (repo.path / setup_docs.MANIFEST).is_file():
            say(f"{repo.name}: no {setup_docs.MANIFEST} yet, so no first-time steps")
            continue
        manifest = setup_docs.load(repo.path)
        for step in manifest["clone"].get("steps", ()):
            tool = manifest["tools"][step["tool"]] if "tool" in step else None
            if tool and setup_docs.tool_row(repo.path, tool, system, runner)[3] != "ok":
                say(f"{repo.name}: skipped, since {tool['name']} is not installed: {'; '.join(step['commands'])}")
                continue
            say(f"{repo.name}: {'; '.join(step['commands'])}")
            reason = run_step(step, step["commands"], repo.path, system, stepper)
            if reason:
                say(f"{repo.name}: {reason}")
                failed.append(repo.name)
    if failed:
        say(f"not finished: {', '.join(dict.fromkeys(failed))}")
    return 1 if failed else 0


# The secrets.


def profile() -> Path | None:
    """The file the user's shell reads when it opens, or None for a shell whose file or syntax is another."""
    shell = Path(os.environ.get("SHELL", "")).name
    if shell == "zsh":
        return Path.home() / ".zshrc"
    if shell == "bash" and sys.platform == "darwin":
        # A login shell reads the first of these that exists, so a new `.bash_profile` would hide either of the others.
        logins = [Path.home() / name for name in (".bash_profile", ".bash_login", ".profile")]
        return next((path for path in logins if path.exists()), logins[0])
    if shell == "bash":
        return Path.home() / ".bashrc"
    return Path.home() / ".profile" if shell in ("", "sh", "dash", "ksh") else None


def keep_in_profile(name: str, value: str, path: Path) -> None:
    """Export the variable from the profile, in place of the line an earlier run wrote, readable by its owner alone."""
    path.touch(mode=0o600)
    path.chmod(0o600)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines()
             if not (line.startswith(f"export {name}=") and line.endswith(MARK))]
    lines.append(f"export {name}={shlex.quote(value)} {MARK}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def keep_in_registry(name: str, value: str) -> None:
    """The user's own environment, where Windows keeps it, and a word to the programs already open. Written here, not
    by `setx`, whose command line would show the value."""
    import ctypes
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as handle:
        winreg.SetValueEx(handle, name, 0, winreg.REG_SZ, value)
    # HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG, at most a second for each window.
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 1000, None)


def keep(item: Listed, value: str, system: str, environ) -> str:
    """Store a value only where the manifest says: empty when stored, otherwise why not, the value never in it."""
    if item.store == USER_ENVIRONMENT:
        if system == "windows":
            keep_in_registry(item.env, value)
        else:
            path = profile()
            if path is None:
                return f"set {item.env} where {os.environ['SHELL']} reads it"
            keep_in_profile(item.env, value, path)
        environ[item.env] = value
        return ""
    program = shutil.which(item.store[0])
    if program is None:
        return f"{item.store[0]} is not installed"
    done = subprocess.run(
        [program, *item.store[1:]],
        input=value,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace")
    return "" if done.returncode == 0 else (done.stdout + done.stderr).strip().replace(value, "***") or "it failed"


def prompt(name: str) -> str:
    return getpass.getpass(f"{name}, not shown as you paste it; empty skips: ").strip()


def secrets(
    repos: list[Repo],
    role: str | None,
    system: str,
    runner,
    environ,
    asker=ask,
    reader=prompt,
    executor=execute,
    keeper=keep
) -> int:
    """Each secret the roles need, once: what it is, where to create it, and, where the manifest says how to keep it,
    a masked prompt for the one that is missing."""
    absent, seen = [], set()
    for repo, _, manifest, roles in survey(repos, role):
        for name in roles:
            for item in listed(manifest["roles"][name]):
                key = (item.name, item.env, json.dumps(item.check))
                if key in seen:
                    continue
                seen.add(key)
                status = presence(item, runner, environ)
                say(f"{item.name} ({repo.name} {name}): {status}")
                if status == "ok":
                    continue
                stored = False
                say(f"  {item.what}\n  {item.how}" + (f"\n  Create it at {item.create}" if item.create else ""))
                if item.login:
                    if asker(f"  Run `{item.login}` now? [y/N] "):
                        executor(shlex.split(item.login))
                elif item.store:
                    value = reader(item.env or item.name)
                    if value:
                        reason = keeper(item, value, system, environ)
                        stored = not reason
                        say("  stored" if stored else f"  not stored: {reason}")
                # One just stored stands even where the list that would name it cannot be read.
                if not stored and not item.optional and presence(item, runner, environ) not in ("ok", "by hand"):
                    absent.append(item.name)
    if absent:
        say(f"still missing: {', '.join(absent)}")
    return 1 if absent else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="doctor", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {}
    for name, text in (
        ("check", "report what this machine has and lacks, changing nothing"),
        ("install", "install what is missing, asking once first"),
        ("clone", "clone every repository beside this one, or the one named, with its first-time steps"),
        ("secrets", "run each missing sign-in, and keep each missing token where its manifest says"),
        ("smoke", "run each first build, run and test, bounded in time")
    ):
        commands[name] = sub.add_parser(name, help=text)
        commands[name].add_argument(
            "--root",
            type=Path,
            default=Path("."),
            help="the clone's root, the current directory by default")
        which = commands[name].add_mutually_exclusive_group()
        which.add_argument("--repo", help="one repository by name, in place of this one")
        if name != "clone":
            which.add_argument("--all", action="store_true", help="every repository the harness lists")
            commands[name].add_argument("--role", help="one role; every role of the manifest by default")
    commands["check"].add_argument("--json", action="store_true", help="print the report as JSON, for a script or CI")
    commands["install"].add_argument(
        "--yes",
        action="store_true",
        help="install without asking; a change to the system's settings still asks")
    commands["install"].add_argument("--optional", action="store_true", help="install the optional tools too")
    args = parser.parse_args(argv)
    system, runner = setup_docs.system(), once(setup_docs.run)
    try:
        repos = selected(
            args.root,
            args.repo,
            args.command == "clone" and args.repo is None
            or getattr(args, "all", False))
        if args.command == "check":
            manifest = setup_docs.load(args.root)
            report = check(
                repos,
                args.role,
                system,
                doctor_line(manifest, system),
                manifest["repo"],
                runner,
                os.environ)
            if args.json:
                say(json.dumps(report, indent=2))
            else:
                print_check(report)
            return 0 if report["ok"] else 1
        if args.command == "install":
            return install(repos, args.role, system, args.yes, args.optional, setup_docs.run)
        if args.command == "clone":
            return clone(repos, system, runner)
        if args.command == "smoke":
            return smoke(repos, args.role, system)
        if not sys.stdin.isatty():
            raise SetupError("secrets reads each value in a terminal, where it can be masked; `check` lists them")
        return secrets(repos, args.role, system, setup_docs.run, os.environ)
    except SetupError as exc:
        print(f"doctor: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("doctor: stopped", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
