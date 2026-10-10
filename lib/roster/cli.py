"""Command line: argument parsing only; each command lives in its own module."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import config, project, runner
from .card import CardError
from .config import ConfigError


def add_override_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--profile", help="profile to use instead of the configured one")
    p.add_argument("--engine", help="override the role's engine (claude, codex, pi, http)")
    p.add_argument("--provider", help="override the role's provider")
    p.add_argument("--model", help="override the role's model alias")
    p.add_argument("--effort", help="override the role's effort")


def override_of(args: argparse.Namespace) -> dict:
    return {k: getattr(args, k) for k in ("engine", "provider", "model", "effort")}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="roster", description="Run fixed roles on swappable models.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="run one role on one task card")
    p.add_argument("role")
    p.add_argument("card", type=Path)
    add_override_flags(p)
    p.add_argument("--dry-run", action="store_true", help="print the command, change nothing")

    p = sub.add_parser("init", help="set up roster in this project (.roster.json, in-session agents)")
    p.add_argument("--profile", help="profile to write into .roster.json")
    sub.add_parser("build", help="regenerate .claude/agents/roster-*.md from roles/ and the profile")
    sub.add_parser("remove", help="remove everything init and build created")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.cmd == "run":
            cfg = config.load(Path.cwd(), args.profile)
            return runner.run(cfg, args.role, args.card, override_of(args), args.dry_run)
        if args.cmd == "init":
            return project.init(Path.cwd(), args.profile)
        if args.cmd == "build":
            return project.build(Path.cwd())
        if args.cmd == "remove":
            return project.remove(Path.cwd())
    except (ConfigError, CardError, FileNotFoundError) as exc:
        print(f"roster: {exc}", file=sys.stderr)
        return 2
    return 0
