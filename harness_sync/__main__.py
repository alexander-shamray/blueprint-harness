"""Command line for the harness sync: `py -3.14 -m harness_sync apply|check|open-pr|legs|guard|... ...`."""

import argparse
import importlib.util
import io
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from harness_sync.apply import ApplyError, apply
from harness_sync.config import ConfigError
from harness_sync.copies import refresh
from harness_sync.guard import GuardError, decide, outputs
from harness_sync.legs import proof_key, should_test
from harness_sync.pr import GhCli, SyncError, SyncOutcome, open_sync_pr
from harness_sync import action_pins, private, render, suite_seconds
from harness_sync.ruleset import (
    DATA_PATH,
    GhApi,
    RulesetError,
    load as load_rulesets,
    run_apply,
    run_check,
    with_private)
from harness_sync.render import RenderError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="harness_sync")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("apply", help="copy the payload into a target and record its manifest")
    cmd.add_argument("--payload", type=Path, required=True)
    cmd.add_argument("--target", type=Path, required=True)
    cmd.add_argument("--commit", required=True, help="40-hex harness commit the payload was taken from")
    chk = sub.add_parser("check", help="run the drift gate against a target")
    chk.add_argument("--target", type=Path, required=True)
    chk.add_argument("--payload", type=Path, help="the payload/ at the manifest's commit, to compare the manifest with")
    opr = sub.add_parser("open-pr", help="open the sync pull request a harness commit owes a target checkout")
    opr.add_argument("--payload", type=Path, required=True)
    opr.add_argument("--target", type=Path, required=True, help="a clean checkout of the target, on its base branch")
    opr.add_argument("--commit", required=True, help="40-hex harness commit the payload was taken from")
    opr.add_argument("--repo", help="owner/name for gh; inferred from the checkout's origin when omitted")
    opr.add_argument(
        "--harness",
        type=Path,
        help="the harness checkout whose history orders commits; default: "
        "the directory holding --payload")
    opr.add_argument("--run-url", help="the workflow run that opens the pull request, linked from its body")
    opr.add_argument(
        "--asked",
        action="store_true",
        help="the start named this target: open its sync though it is on hold or got one within the hour")
    opr.add_argument(
        "--private-label",
        help="what a public log calls a private target: print it with the outcome's or "
        "the error's kind, and nothing else")
    cop = sub.add_parser(
        "refresh-copies",
        help="open or bring up to date the pull request that brings targets/ level with the public targets' configs",
        epilog="exit 0: level, or the pull request carries what is not; 1: a copy could not be refreshed, or the pull request is red")
    cop.add_argument(
        "--harness",
        type=Path,
        required=True,
        help="a clean checkout of this repository's main, with its history")
    cop.add_argument("--repo", required=True, help="owner/name of this repository")
    cop.add_argument("--run-url", help="the workflow run that opens the pull request, linked from its body")
    leg = sub.add_parser("legs", help="print whether payload-suites tests on its windows and macos legs")
    leg.add_argument("--event", required=True, help="the workflow event name")
    leg.add_argument("--leg", help="the leg's name, its slice included: print the key of what it reads too")
    grd = sub.add_parser("guard", help="print the legs and recurring causes main-red-guard runs on this merge ref")
    grd.add_argument("--since", default="", help="the head the guard last passed on: run only what changed after it")
    grd.add_argument(
        "--main",
        default="",
        help="main's own commit: refuse a merge ref built before it changed the rule")
    exits = "exit 0: matches; 1: differs, one line per difference; 2: refused (repository outside the data, data below the floor, two matching rulesets) or a gh call failed"
    rck = sub.add_parser(
        "ruleset-check",
        help="compare the live main ruleset of each repository with rulesets/main.json and the private targets' checks",
        epilog=exits)
    rck.add_argument(
        "--effective",
        action="store_true",
        help="read the rules in force on main (any token; no bypass list) and compare rules and checks only")
    rck.add_argument("repos", nargs="*", metavar="repo", help="owner/name keys of the data's checks; all when omitted")
    rap = sub.add_parser(
        "ruleset-apply",
        help="PUT a repository's data to its main ruleset, or POST it when there is none, then check it",
        epilog=exits)
    rap.add_argument("repo", help="owner/name, a key of the data's checks")
    sub.add_parser(
        "private-mask",
        help="print the workflow commands that mask each private target's name in a job's log")
    pin = sub.add_parser(
        "action-pins",
        help="list the action pins behind their newest release, reading each action's tags and releases from GitHub",
        epilog="exit 0: none behind, or the issue was filed; 1: some behind, or a call failed")
    pin.add_argument(
        "--file",
        metavar="RUN_URL",
        help="file them as one issue, or rewrite the open one, naming this workflow run")
    sec = sub.add_parser(
        "suite-seconds",
        help="compare the harness suite's slices with an even cut of what main's last green runs took",
        epilog="exit 0: even, or the file was written or the issue filed; 1: lopsided or too long, or a call failed")
    how = sec.add_mutually_exclusive_group()
    how.add_argument(
        "--file",
        metavar="RUN_URL",
        help="file it as one issue, or rewrite the open one, naming this workflow run")
    how.add_argument("--write", action="store_true", help=f"renew {suite_seconds.SECONDS} from those runs instead")
    return parser


def _rulesets(args: argparse.Namespace) -> int:
    try:
        data = with_private(load_rulesets(DATA_PATH), private.targets(), private.in_actions())
    except (RulesetError, private.PrivateError) as exc:
        print(f"harness_sync: {exc}", file=sys.stderr)
        return 2
    if args.command == "ruleset-check":
        return run_check(GhApi(), data, args.repos, args.effective)
    return run_apply(GhApi(), data, args.repo)


def _open_pr_unnamed(args: argparse.Namespace) -> int:
    """open-pr for a private target in a public log: a message, and a traceback, may quote its paths, refs or config."""
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            outcome = _sync(args)
    except Exception as exc:
        print(
            f"::error::{args.private_label}: {type(exc).__name__}, whose text is not printed in a public run: run "
            "open-pr on a checkout of it locally",
            file=sys.stderr)
        return 1
    print(f"harness_sync: {args.private_label}: {outcome.state}")
    return 0


def _sync(args: argparse.Namespace) -> SyncOutcome:
    return open_sync_pr(
        args.target,
        args.commit,
        GhCli(args.target, args.repo),
        payload=args.payload,
        harness=args.harness,
        run_url=args.run_url,
        asked=args.asked)


def _open_pr(args: argparse.Namespace) -> int:
    if args.private_label:
        return _open_pr_unnamed(args)
    outcome = _sync(args)
    if outcome.state == "current":
        stale = "".join(f"; closed stale #{n}" for n in outcome.superseded)
        print(f"harness_sync: {args.repo or args.target} is {outcome.reason}{stale}")
        return 0
    if outcome.state == "held":
        stale = "".join(f"; superseded #{n}" for n in outcome.superseded)
        print(f"harness_sync: {args.repo or args.target}: {outcome.reason}{stale}")
        return 0
    superseded = ", ".join(f"#{n}" for n in outcome.superseded) or "none"
    print(f"harness_sync: sync pull request #{outcome.pr} open for {args.commit[:7]}; superseded {superseded}")
    return 0


def _refresh_copies(args: argparse.Namespace) -> int:
    try:
        names = [target.name for target in private.targets()]
        outcome = refresh(
            args.harness,
            args.repo,
            GhCli(args.harness, args.repo),
            GhCli(args.harness),
            names,
            datetime.now(timezone.utc),
            args.run_url)
    except (SyncError, private.PrivateError) as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    for line in outcome.lines:
        print(line)
    for problem in outcome.problems:
        print(f"::error::{' '.join(problem.split())}", file=sys.stderr)
    for warning in outcome.warnings:
        print(f"::warning::{' '.join(warning.split())}", file=sys.stderr)
    return 1 if outcome.problems else 0


def _load_gate():
    """The gate ships in the payload and imports nothing from here, so it is loaded by path, not by import."""
    path = Path(__file__).resolve().parent.parent / "payload/.github/harness-drift/drift_gate.py"
    spec = importlib.util.spec_from_file_location("drift_gate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "check":
        # The harness's own renderer, never the target's: check must not execute code a target controls.
        argv = ["--root", str(args.target)] + (["--payload", str(args.payload)] if args.payload else [])
        return _load_gate().main(argv, render_module=render)
    if args.command == "legs":
        print(f"test={str(should_test(args.event, Path.cwd())).lower()}")
        if args.leg:
            print(f"key={args.event != 'pull_request' and proof_key(args.leg, Path.cwd()) or ''}")
        return 0
    if args.command == "guard":
        try:
            print(outputs(decide(Path.cwd(), args.since, args.main)))
        except GuardError as exc:
            print(f"::error::{exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "private-mask":
        try:
            print(private.mask_commands(private.targets()))
        except private.PrivateError as exc:
            print(f"::error::{exc}")
            return 1
        return 0
    if args.command == "action-pins":
        return action_pins.run(Path.cwd(), args.file)
    if args.command == "refresh-copies":
        return _refresh_copies(args)
    if args.command == "suite-seconds":
        return suite_seconds.run(Path.cwd(), args.file, args.write)
    if args.command in ("ruleset-check", "ruleset-apply"):
        return _rulesets(args)
    try:
        if args.command == "open-pr":
            return _open_pr(args)
        result = apply(args.payload, args.target, args.commit)
    except (ApplyError, ConfigError, RenderError, SyncError) as exc:
        print(f"harness_sync: {exc}", file=sys.stderr)
        return 1
    print(f"written {len(result.written)}, deleted {len(result.deleted)}, unchanged {len(result.unchanged)}")
    for rel in result.written:
        print(f"  written  {rel}")
    for rel in result.deleted:
        print(f"  deleted  {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
