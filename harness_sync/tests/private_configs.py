"""The private targets as the suites here read them, and each one's config as a file beside the tracked copies."""

import json
import tempfile
import unittest
from pathlib import Path

from harness_sync import private

ROOT = Path(__file__).resolve().parents[2]


def held() -> list[private.Target]:
    """Every private target. In Actions an unset secret raises, so CI passes over none unread; a clone without the
    owner's file runs over the public targets alone."""
    try:
        return private.targets()
    except private.PrivateError:
        if private.in_actions():
            raise
        return []


def config_paths(case: unittest.TestCase) -> list[Path]:
    """This repository's own config and the copy of each other target's, which `sync.yml` refreshes for a public one;
    a private one's may be behind, and its sync leg runs these over the config the target has."""
    scratch = tempfile.TemporaryDirectory()
    case.addCleanup(scratch.cleanup)
    written = []
    for target in held():
        path = Path(scratch.name) / f"{target.name}.config.json"
        path.write_text(json.dumps(target.config), encoding="utf-8")
        written.append(path)
    return [*sorted((ROOT / "targets").glob("*.config.json")), *written, ROOT / ".harness" / "config.json"]
