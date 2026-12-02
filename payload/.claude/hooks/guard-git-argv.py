#!/usr/bin/env python3
"""Judge git on the argv the shell will execute: the hook the wiring runs, with its body in `git_argv_guard.py`.

A script run is compiled on every call and an imported module is compiled once, so the body's 4300 lines are imported
from beside this file rather than run here (#769). A body that will not import refuses the call, as a crash inside it
does. The reasons: `docs/harness-boundaries.md`, *Git argv guard hook*.
"""

import importlib.util
import json
import os
import sys
import traceback

BODY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "git_argv_guard.py")


def body():
    """`git_argv_guard.py` beside this file, by its path rather than `sys.path`; its bytecode is kept beside it."""
    # Whatever the host's environment says: `PYTHONPYCACHEPREFIX` would read and write that bytecode outside every
    # deny on `.claude/hooks/`, and `PYTHONDONTWRITEBYTECODE` would compile the body on every call again.
    sys.pycache_prefix = None
    sys.dont_write_bytecode = False
    spec = importlib.util.spec_from_file_location("git_argv_guard", BODY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    # Inside the refusal: an import that raises exits 1, which a PreToolUse hook reads as non-blocking.
    try:
        guard = body()
    except Exception:  # noqa: BLE001 - the direction is the point
        traceback.print_exc(file=sys.stderr)
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "the body of the guard that judges this command, git_argv_guard.py, did not load, so nothing "
                "about it has been established; refusing rather than admitting what could not be read. The "
                "traceback is on stderr."),
        }}, sys.stdout)
        return 0
    return guard.main()


if __name__ == "__main__":
    sys.exit(main())
