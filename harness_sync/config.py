"""Load and validate a target's .harness/config.json (schema: shared-harness spec 5.2)."""

import json
from dataclasses import dataclass, field
from pathlib import Path

from harness_sync.render import RenderError, validate_settings

# `manifests` is read past and never validated: the edit guard's dependency-manifest rule is gone with the denies it
# narrowed, and a target's own config may still carry the key until that target drops it.
_TOP_KEYS = (
    "repo",
    "task_list",
    "settings",
    "local",
    "exclude",
    "manifests",
    "deps_hold",
    "own_words",
    "shared_documents",
    "runner_steps",
    "local_suites",
    "battery_floor",
    "batch_part")


class ConfigError(Exception):
    """The config file is unreadable or does not match the schema."""


@dataclass(frozen=True)
class Config:
    repo: str
    task_list: str
    settings: dict
    local: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    deps_hold: tuple[str, ...] = ()
    own_words: tuple[str, ...] = ()
    shared_documents: tuple[str, ...] = ()
    runner_steps: tuple[str, ...] = ()
    local_suites: dict = field(default_factory=dict)
    battery_floor: int = 30
    batch_part: int = 15


def _strings(key: str, value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{key!r} must be a list of strings")
    return value


def _globs(key: str, value: object) -> list[str]:
    # Globs are POSIX relative paths; a backslash or leading slash would silently match nothing.
    globs = _strings(key, value)
    for glob in globs:
        if "\\" in glob or glob.startswith("/"):
            raise ConfigError(f"{key!r} glob {glob!r} must be relative POSIX: no backslash, no leading slash")
    return globs


def _deps_hold(value: object) -> list[str]:
    # The /deps night matches each name against a title word by word, so a blank or spaced one would hold nothing.
    names = _strings("deps_hold", value)
    for name in names:
        if not name or name != "".join(name.split()):
            raise ConfigError(f"'deps_hold' name {name!r} must be one word: no blank and no whitespace")
    return names


def _shared_documents(value: object) -> list[str]:
    # dispatch_board.py compares each with a path whole, so a glob, a directory or a `./` would name no document.
    documents = _strings("shared_documents", value)
    for path in documents:
        if any(char in path for char in "\\*?[") or any(part in ("", ".", "..") for part in path.split("/")):
            raise ConfigError(f"'shared_documents' entry {path!r} must be one file's relative POSIX path, not a glob")
    return documents


def _runner_steps(value: object) -> list[str]:
    # gh-checks-rerun.sh compares each with a job's step names, whole or, before a last `*`, by its opening. A star
    # elsewhere would match no step, and one alone would call every red the runner's.
    steps = _strings("runner_steps", value)
    for step in steps:
        if not step.rstrip("*").strip() or "*" in step[:-1]:
            raise ConfigError(f"'runner_steps' entry {step!r} must be a step's name, or its opening and one last '*'")
    return steps


def _local_suites(value: object) -> dict:
    # sync_pr.py skips a suite whose job passed, so a job with no glob, or a key it does not read, is a claim lost.
    if not isinstance(value, dict) or set(value) - {"ci", "alone"}:
        raise ConfigError("'local_suites' must be an object of 'ci' and 'alone' alone")
    jobs = value.get("ci", {})
    if not isinstance(jobs, dict) or not all(job.strip() and globs for job, globs in jobs.items()):
        raise ConfigError("'local_suites' 'ci' must map a job's name to the globs of the suites it runs")
    for globs in (*jobs.values(), value.get("alone", [])):
        _globs("local_suites", globs)
    return value


def _battery_floor(value: object) -> int:
    # awake.py lets the machine sleep on battery below it; a bool is an int to Python, and a text it would pass over.
    if type(value) is not int or not 0 <= value <= 100:
        raise ConfigError(f"'battery_floor' {value!r} must be a whole percent, 0 to 100")
    return value


def _batch_part(value: object) -> int:
    # dispatch_board.py takes its own number for one out of shape, so a part of none is refused here.
    if type(value) is not int or value < 1:
        raise ConfigError(f"'batch_part' {value!r} must be a whole number of items, 1 or more")
    return value


def _own_words(value: object) -> list[str]:
    # private_names.py hashes each word of a text and compares. A public copy under targets/ leaves the list out,
    # since a guessed word is confirmed by its digest; a digest keeps a copy made by mistake from spelling the word.
    words = _strings("own_words", value)
    for word in words:
        if len(word) != 64 or word.strip("0123456789abcdef"):
            raise ConfigError(f"'own_words' entry {word!r} must be a sha256 hex digest: private_names.py hash <word>")
    return words


def _settings(raw: object) -> dict:
    try:
        validate_settings(raw)
    except RenderError as exc:
        raise ConfigError(str(exc)) from exc
    return {
        "env": dict(raw.get("env", {})),
        "allow": list(raw.get("allow", [])),
        "deny": list(raw.get("deny", [])),
        "hooks": {event: list(groups) for event, groups in raw.get("hooks", {}).items()},
    }


def load_config(path: Path) -> Config:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config must be a JSON object")
    for key in raw:
        if key not in _TOP_KEYS:
            raise ConfigError(f"unknown key {key!r}")
    for key in ("repo", "task_list"):
        if key not in raw:
            raise ConfigError(f"missing required key {key!r}")
        if not isinstance(raw[key], str):
            raise ConfigError(f"{key!r} must be a string")
    return Config(
        repo=raw["repo"],
        task_list=raw["task_list"],
        settings=_settings(raw.get("settings", {})),
        local=tuple(_globs("local", raw.get("local", []))),
        exclude=tuple(_globs("exclude", raw.get("exclude", []))),
        deps_hold=tuple(_deps_hold(raw.get("deps_hold", []))),
        own_words=tuple(_own_words(raw.get("own_words", []))),
        shared_documents=tuple(_shared_documents(raw.get("shared_documents", []))),
        runner_steps=tuple(_runner_steps(raw.get("runner_steps", []))),
        local_suites=_local_suites(raw.get("local_suites", {})),
        battery_floor=_battery_floor(raw.get("battery_floor", 30)),
        batch_part=_batch_part(raw.get("batch_part", 15)),
    )
