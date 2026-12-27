"""Render a target's .claude/settings.json from the harness base plus its config.

Stdlib only, with no package-relative import: each target holds a byte-identical copy as .harness/render.py,
where no harness_sync package exists and the drift gate runs it (owner: shared-harness spec 5.2).
"""

import copy
import fnmatch
import json
import re


class RenderError(Exception):
    """The config asks for something the base forbids."""


_SETTINGS_KEYS = ("env", "allow", "deny", "hooks")
_WRITE_RULE = re.compile(r"^Write\s*\(")


def validate_settings(settings: object) -> None:
    """Check the shape of a config's settings block; raise RenderError naming the offending key."""
    if not isinstance(settings, dict):
        raise RenderError("'settings' must be an object")
    for key in settings:
        if key not in _SETTINGS_KEYS:
            raise RenderError(f"unknown key {key!r} in 'settings'")
    env = settings.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise RenderError("'env' must be an object of strings")
    for key in ("allow", "deny"):
        value = settings.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise RenderError(f"{key!r} must be a list of strings")
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        raise RenderError("'hooks' must be an object of lists, one per event")
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            raise RenderError(f"'hooks' event {event!r} must be a list of matcher groups")
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(inner, list):
                raise RenderError(f"'hooks' event {event!r}: each group must be an object with a 'hooks' list")
            for hook in inner:
                if not (isinstance(hook, dict) and isinstance(hook.get("type"), str)
                        and isinstance(hook.get("command"), str)):
                    raise RenderError(f"'hooks' event {event!r}: each hook needs string 'type' and 'command'")


def _write_rules(where: str, entries: list) -> None:
    # A Write(path) rule stops Claude Code starting (spec section 6); a file rule is Edit(...).
    for entry in entries:
        if isinstance(entry, str) and _WRITE_RULE.match(entry.strip()):
            raise RenderError(f"{where} carries {entry!r}: a Write( rule stops Claude Code starting; use Edit(...)")


def _merge(base_list: list, extra: list) -> list:
    out = list(base_list)
    seen = {entry.strip() for entry in out if isinstance(entry, str)}
    for entry in extra:
        if entry.strip() not in seen:
            seen.add(entry.strip())
            out.append(entry)
    return out


_RULE = re.compile(r"(\w+)(?:\((.*)\))?", re.DOTALL)
# The tools whose specifier is a path pattern, which a deny matches as a glob.
_PATH_TOOLS = {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit"}


def _covers(deny: str, allow: str) -> bool:
    """Whether a deny matches every call the allow admits: a bare tool covers all its uses, `Bash(x:*)` covers `x`
    and each command `x ` begins, `*` elsewhere in Bash is a wildcard, a path tool's specifier is a glob in which
    `*` crosses `/`, and anything else covers only its own spelling."""
    deny, allow = deny.strip(), allow.strip()
    d, a = _RULE.fullmatch(deny), _RULE.fullmatch(allow)
    if d is None or a is None or d.group(1) != a.group(1):
        return deny == allow
    tool, denied, allowed = d.group(1), d.group(2), a.group(2)
    if denied is None:
        return True
    if allowed is None:
        return False
    if tool == "Bash":
        command = allowed[:-2] if allowed.endswith(":*") else allowed
        if denied.endswith(":*"):
            prefix = denied[:-2]
            return command == prefix or command.startswith(prefix + " ")
        return fnmatch.fnmatchcase(command, denied) if "*" in denied else allowed == denied
    if tool in _PATH_TOOLS:
        reach = _reach(allowed)
        return any(fnmatch.fnmatchcase(reach, pattern) for pattern in (_reach(denied), _reach(denied, root=True)))
    return allowed == denied


def _reach(path: str, root: bool = False) -> str:
    """A path rule's specifier as a glob from the project root, by the shapes `docs/harness-boundaries.md`
    measures: `./` decides nothing, a leading `/` anchors at the root, a rule of more than one component is anchored
    anyway, and one of one component, `x` or `x/**`, reaches any depth unless anchored. `root` is that last kind's
    match at the root itself. `//` and `~/` name paths outside the project, and stay as they are."""
    if path.startswith(("//", "~")):
        return path
    if path.startswith("/"):
        return path[1:]
    path = path.removeprefix("./")
    if "/" in path.removesuffix("/**") or root:
        return path
    return "**/" + path


# The Bash denies the base dropped on 2026-12-06, the rescue hook or the git guard taking their place, which the owner
# decided hold in every target (docs/harness-boundaries.md, *The rescue hook*). A config written while the base held
# them may keep a copy the target cannot drop alone: its suite on main asks for the deny and the sync's for its
# absence. So the copy renders as nothing, and the target's config drops it at leisure.
RETIRED_DENIES = frozenset({
    "Bash(git push --force:*)",
    "Bash(git push --force-with-lease:*)",
    "Bash(git push -f:*)",
    "Bash(git push --delete:*)",
    "Bash(git reset --hard:*)",
    "Bash(git clean:*)",
    "Bash(git branch -d:*)",
    "Bash(git branch -D:*)",
    "Bash(git branch -m:*)",
    "Bash(git branch -M:*)",
    "Bash(git branch --delete:*)",
    "Bash(git branch --move:*)",
    "Bash(git branch --force:*)",
    "Bash(git worktree remove:*)",
    "Bash(gh pr merge:*)",
    "Bash(git branch --list *--no-l*)",
    "Bash(git *--output*)",
})


def render_settings(base: dict, cfg: object) -> dict:
    """Return base plus cfg.settings; config can only add, never remove or override, and a retired deny adds nothing."""
    extra = cfg.settings  # type: ignore[attr-defined]  # duck-typed so a target can pass a SimpleNamespace
    validate_settings(extra)
    perms = base.get("permissions", {})
    base_allow, base_deny = perms.get("allow", []), perms.get("deny", [])
    cfg_allow = extra.get("allow", [])
    cfg_deny = [entry for entry in extra.get("deny", []) if entry.strip() not in RETIRED_DENIES]

    _write_rules("base permissions", base_allow + base_deny)
    _write_rules("config allow", cfg_allow)
    _write_rules("config deny", cfg_deny)
    # Denies win in Claude Code, so an allow the base denies would be dead text that hides intent
    # (owner: blueprint-backend docs/superpowers/specs/2026-11-02-shared-harness-design.md, 5.2).
    for entry in cfg_allow:
        if any(_covers(deny, entry) for deny in base_deny):
            raise RenderError(f"config allow {entry!r} is denied by the base")

    env = dict(base.get("env", {}))
    # Windows environment names are case-insensitive, so compare casefolded, and name whichever key took the name.
    taken = {key.casefold(): f"set by the base as {key!r}" for key in env}
    for key, value in extra.get("env", {}).items():
        if key.casefold() in taken:
            raise RenderError(f"config env {key!r} is already {taken[key.casefold()]}")
        taken[key.casefold()] = f"set by the config as {key!r}"
        env[key] = value

    hooks = copy.deepcopy(base.get("hooks", {}))
    for event, groups in extra.get("hooks", {}).items():
        hooks[event] = hooks.get(event, []) + copy.deepcopy(groups)

    merged_perms = copy.deepcopy(perms)
    for key, base_list, added in (("allow", base_allow, cfg_allow), ("deny", base_deny, cfg_deny)):
        if key in perms or added:
            merged_perms[key] = _merge(base_list, added)

    # Keep the base's own keys and order; add a section it lacks only when the config has content for it.
    merged = {"env": env, "permissions": merged_perms, "hooks": hooks}
    out = {key: merged[key] if key in merged else copy.deepcopy(value) for key, value in base.items()}
    for key, value in merged.items():
        if key not in out and value:
            out[key] = value
    return out


def dump_settings(settings: dict) -> str:
    """Serialise in the form backend's file has: two-space indent, key order kept, trailing newline."""
    return json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
