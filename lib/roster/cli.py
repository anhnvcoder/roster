"""Command line: argument parsing only; each command lives in its own module."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import checks, config, doctor, engines, evals, events, gate, http_call, project, quota, review, runner, status, update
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
    ap.add_argument("--version", action="version", version=f"roster {update.version()}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="run one role on one task card")
    p.add_argument("role")
    p.add_argument("card", type=Path)
    add_override_flags(p)
    p.add_argument("--skip-plan-review", metavar="WHAT_THE_USER_SAID",
                   help="run a dev or tester card of a planned run that the plan critique holds, only when "
                        "the user said to skip it; their words go in the card and the event log")
    p.add_argument("--dry-run", action="store_true", help="print the command, change nothing")

    p = sub.add_parser("review", help="review a dev card's change on the seat its risk calls for")
    p.add_argument("card", type=Path, help="the dev card")
    p.add_argument("--level", choices=["judgment", "pattern"], help="review at this level regardless of the card")
    add_override_flags(p)  # who reviews, named outright (e.g. --model fable, --provider codex-sub)
    p.add_argument("--final", action="store_true",
                   help="a lead card: review the run's whole change as one, after its cards were reviewed")
    p.add_argument("--also", action="append", default=[], metavar="PROFILE",
                   help="this profile reviews too (an advisor, for a lead card), on its own seat for the "
                        "same level, side by side, in its own card (e.g. --also codex-sub); repeatable")
    p.add_argument("--no-cross", action="store_true",
                   help="no automatic reviewer from the other model family (to save its quota)")
    p.add_argument("--another-round", action="store_true",
                   help="a lead card: one more critique after its rounds all asked for changes (the user said so)")
    p.add_argument("--dry-run", action="store_true", help="print the command, change nothing")

    p = sub.add_parser("label", help="keep a real card as a labelled case in this project's eval sets")
    p.add_argument("card", type=Path)
    p.add_argument("--gate", choices=["risky", "plain"], help="its diff needed a judgment review (risky) or not")
    p.add_argument("--tier", help="the tier the card really needed")

    p = sub.add_parser("accept", help="give a card a roster check failed wrongly (a change outside owns that "
                                      "was not its worker's) the status its worker gave")
    p.add_argument("card", type=Path)
    p.add_argument("why", help="why the failure was not the worker's (written into the card)")

    p = sub.add_parser("fixed", help="record a small fix the main session made itself in a finished card's "
                                     "paths, so its next review reads it")
    p.add_argument("card", type=Path)
    p.add_argument("what", help="the finding and what was changed (written into the card)")

    p = sub.add_parser("done", help="record a card's work done outside roster (main session, its own "
                                    "sub-agents, by hand): where it is and what checked it")
    p.add_argument("card", type=Path)
    p.add_argument("what", nargs="?", default="",
                   help="where the work is (PRs, commits) and what checked it (written into the card)")
    p.add_argument("--review", default="", help="who reviewed it outside roster and where that review is")

    p = sub.add_parser("status", help="every card of a run on one line: who, how seated, status, time, cost")
    p.add_argument("run", nargs="?", help="run id or directory (default: the latest run)")

    p = sub.add_parser("watch", help="one line per change in a run's cards while it works, and what each "
                                     "running card does every few minutes (run it under a monitor)")
    p.add_argument("run", nargs="?", help="run id or directory (default: the latest run)")
    p.add_argument("--every", type=float, default=10, help="minutes between progress lines (default 10)")

    p = sub.add_parser("lessons", help="the kinds of mistake that come back across this project's runs, "
                                       "with examples and what usually stops each (a check, a lint, a hook)")
    p.add_argument("--since", help="only runs from this id on (e.g. 261101)")
    p.add_argument("--min-runs", type=int, default=2, help="a lesson is a kind found in this many runs (default 2)")
    p.add_argument("--examples", type=int, default=3, help="examples shown per lesson (default 3)")

    p = sub.add_parser("draft", help="start a run whose lead card points at the ticket or spec files given "
                                     "(the main session finishes its Goal before running it)")
    p.add_argument("slug", help="the run's name after the date, e.g. tkt-2701-export")
    p.add_argument("--from", dest="sources", type=Path, action="append", required=True,
                   help="a file in the project the plan starts from (repeat for several)")

    p = sub.add_parser("explore", help="start a run with one tester card that uses the product like a user "
                                       "(along the feature map) and reports each defect it can reproduce")
    p.add_argument("slug", help="the run's name after the date, e.g. release-1-4-explore")
    p.add_argument("--target", required=True, help="where to explore: a URL, an app build, `make up` …")

    p = sub.add_parser("followup", help="write the P2 findings left in a run's latest reviews into one new dev "
                                        "card (9N-p2-followup) that owns the files they name; it is not run")
    p.add_argument("run", nargs="?", help="run id or directory (default: the latest run)")

    p = sub.add_parser("retro", help="one run looked back on: cost, fix rounds, blocks, hand fixes, findings by "
                                     "kind, and which mistakes came back from earlier runs")
    p.add_argument("run", nargs="?", help="run id (default: the latest run)")

    p = sub.add_parser("stats", help="what the events ledger holds: runs, time and cost by project and seat, "
                                     "what reviews found")
    p.add_argument("--project", type=Path, help="only this project (its root)")
    p.add_argument("--since", help="only events from this date on (YYYY-MM-DD)")
    p.add_argument("--by", choices=["run", "week"], help="one line per run or per week instead of the summary")
    p.add_argument("--import", dest="import_", action="store_true",
                   help="first add this project's runs from before the ledger, from its logs and cards")

    p = sub.add_parser("init", help="set up roster in this project (.roster.json, in-session agents)")
    p.add_argument("--profile", help="pin this project to a profile in .roster.json (default: follow roster.json)")
    sub.add_parser("build", help="regenerate .claude/agents/roster-*.md from roles/ and the profile")
    sub.add_parser("remove", help="remove everything init and build created")
    p = sub.add_parser("commit-msg", help="refuse a commit message that names roster, a card or a run "
                                          "(the git hook init installs runs it)")
    p.add_argument("file", type=Path, help="the message file git passes the hook")

    p = sub.add_parser("ask", help="one call to a model over http, no tools (stdin is appended)")
    p.add_argument("model", help="model alias, or alias@provider")
    p.add_argument("prompt", nargs="?", default="")
    p.add_argument("--effort")
    p.add_argument("--json", action="store_true", help="print the whole response")
    p.add_argument("--questions", type=Path,
                   help="decisions models: a JSON file of typed questions (noul, choice, score)")

    p = sub.add_parser("eval", help="score who holds a role: run its eval cases and grade them")
    p.add_argument("role")
    p.add_argument("--case", help="only this case")
    p.add_argument("--trials", type=int, default=1, help="trials per case (default 1)")
    p.add_argument("--threshold", type=float,
                   help="`roster eval gate` only: score at this threshold instead of the configured one")
    add_override_flags(p)

    p = sub.add_parser("gate", help="ask the review gate (Jev) whether a card's change needs a judgment review")
    p.add_argument("card", type=Path)

    p = sub.add_parser("tunnel", help="list open tunnels; `allow` (in your own terminal) lets workers without a "
                                      "sandbox start while the tunnels open now stay open")
    p.add_argument("action", nargs="?", choices=["allow"])

    sub.add_parser("quota", help="what is left of each subscription (claude, codex, agy) and whether it can carry "
                                 "extra reviewers")
    sub.add_parser("update", help="update roster itself (a fast-forward pull of its clone); refused while runs work")
    p = sub.add_parser("doctor", help="check CLIs, keys, providers and what the profile resolves to")
    p.add_argument("--profile", help="check this profile instead of the configured one")
    p.add_argument("--live", action="store_true",
                   help="also make one tiny real call per engine/provider/model the profile uses")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="every check, model id, fallback chain and worker command")
    return ap


def note_session(cfg: config.Config, card_path: Path) -> None:
    run_dir = status.run_dir_of_card(cfg, card_path)
    note = status.session_notice(run_dir) if run_dir else None
    if note:
        print(note)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.cmd in ("run", "review", "accept", "fixed", "done") and os.environ.get(engines.WORKER_MARK) and not getattr(args, "dry_run", False):
        print(f"roster: `roster {args.cmd}` is for the main session, not a worker; if your card needs "
              f"another card's work, stop `blocked` and say so", file=sys.stderr)
        return 2
    try:
        if args.cmd == "run":
            cfg = config.load(Path.cwd(), args.profile or runner.run_profile(args.card))
            cfg.data["lite"] = runner.lite(cfg.data, args.card)
            try:
                return runner.run(cfg, args.role, args.card, override_of(args), args.dry_run,
                                  skip_plan_review=args.skip_plan_review)
            finally:
                if not args.dry_run:
                    status.refresh_index(cfg, args.card)
                    note_session(cfg, args.card)
        if args.cmd == "tunnel":
            return tunnel(args.action)
        if args.cmd == "quota":
            return quota.report()
        if args.cmd == "update":
            return update.update()
        if args.cmd == "accept":
            cfg = config.load(Path.cwd())
            try:
                return runner.accept(cfg, args.card, args.why)
            finally:
                status.refresh_index(cfg, args.card)
        if args.cmd == "fixed":
            cfg = config.load(Path.cwd())
            try:
                return runner.fixed(cfg, args.card, args.what)
            finally:
                status.refresh_index(cfg, args.card)
        if args.cmd == "done":
            cfg = config.load(Path.cwd())
            try:
                return runner.done_outside(cfg, args.card, args.what, args.review)
            finally:
                status.refresh_index(cfg, args.card)
        if args.cmd == "label":
            return evals.label(config.load(Path.cwd()), args.card, args.gate, args.tier)
        if args.cmd == "status":
            cfg = config.load(Path.cwd())
            code = status.status(cfg, args.run)
            note = status.session_notice(status.run_dir_of(cfg, args.run))
            if note:
                print(note)
            return code
        if args.cmd == "watch":
            from . import watch
            return watch.watch(config.load(Path.cwd()), args.run, every=args.every * 60)
        if args.cmd == "lessons":
            from . import lessons
            return lessons.lessons(config.load(Path.cwd()).project_root, args.since, args.min_runs, args.examples)
        if args.cmd in ("draft", "explore"):
            from . import drafts
            cfg = config.load(Path.cwd())
            return (drafts.draft(cfg, args.slug, args.sources) if args.cmd == "draft"
                    else drafts.explore(cfg, args.slug, args.target))
        if args.cmd == "followup":
            return status.followup(config.load(Path.cwd()), args.run)
        if args.cmd == "retro":
            from . import lessons
            root = config.load(Path.cwd()).project_root
            run = args.run or max((p.name for p in (root / ".roster" / "runs").glob("*") if p.is_dir()), default="")
            return lessons.retro(root, Path(run).name)
        if args.cmd == "stats":
            if args.import_:
                cfg = config.load(Path.cwd())
                print(f"imported {events.import_project(cfg.project_root, cfg.data)} events from {cfg.project_root}")
            try:
                prices = config.load(Path.cwd()).data.get("prices")
            except ConfigError:
                prices = None
            return events.stats(args.project, args.since, by=args.by, prices=prices)
        if args.cmd == "review":
            # the run's review profile, else the project's (`review_profile` in .roster.json: every
            # run's reviews on one profile), else the run's own profile
            picked = args.profile or runner.run_setting(args.card, "review")
            cfg = config.load(Path.cwd(), picked or config.load(Path.cwd()).data.get("review_profile")
                              or runner.run_profile(args.card))
            cfg.data["lite"] = runner.lite(cfg.data, args.card)
            try:
                return review.review(cfg, args.card, args.level, args.dry_run, override=override_of(args),
                                     also=args.also, final=args.final, cross=not args.no_cross,
                                     another_round=args.another_round, picked=bool(picked))
            finally:
                if not args.dry_run:
                    status.refresh_index(cfg, args.card)
                    note_session(cfg, args.card)
        if args.cmd == "init":
            return project.init(Path.cwd(), args.profile)
        if args.cmd == "build":
            return project.build(Path.cwd())
        if args.cmd == "remove":
            return project.remove(Path.cwd())
        if args.cmd == "commit-msg":
            found = config.find_project_config(Path.cwd())
            if found is None or found.parent.resolve() == config.ROOT.resolve():
                return 0
            hits = checks.message_mentions(found.parent, args.file.read_text(encoding="utf-8"))
            for line in hits:
                print(f"roster: {line}", file=sys.stderr)
            if hits:
                print("roster: people read this history without the cards: name the change and its ticket "
                      "instead", file=sys.stderr)
            return 1 if hits else 0
        if args.cmd == "eval" and args.role == "gate":
            return evals.eval_gate(args.threshold, model=args.model)
        if args.cmd == "eval" and args.role == "staffing":
            return evals.eval_staffing(model=args.model, profile=args.profile)
        if args.cmd == "eval" and args.role == "judge":
            return evals.eval_judge()
        if args.cmd == "eval":
            return evals.eval_role(args.role, args.case, args.trials, args.profile, override_of(args))
        if args.cmd == "gate":
            print(gate.gate(config.load(Path.cwd()), args.card.resolve()) or "gate off: no `gate` in config")
            return 0
        if args.cmd == "doctor":
            return doctor.doctor(config.load(Path.cwd(), args.profile), live_calls=args.live,
                                 verbose=args.verbose)
        if args.cmd == "ask":
            stdin_text = "" if sys.stdin.isatty() else sys.stdin.read()
            questions = json.loads(args.questions.read_text(encoding="utf-8")) if args.questions else None
            return http_call.ask(config.load(Path.cwd()).data, args.model, args.prompt, stdin_text,
                                 args.effort, args.json, questions=questions)
    except (ConfigError, CardError, FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"roster: {exc}", file=sys.stderr)
        return 2
    except http_call.HttpError as exc:
        print(f"roster: {exc}", file=sys.stderr)
        return 1
    return 0


def tunnel(action: str | None, ask=input) -> int:
    """The tunnels open now and whether workers without a sandbox may start beside them. Allowing is
    the user's own decision: it asks at a terminal, so an agent's shell (no terminal) cannot give it."""
    tunnels = runner.open_tunnels()
    allowed = [t for t in runner.allowed_tunnels() if t in tunnels]  # a closed tunnel's allowance is gone
    for t in tunnels:
        print(f"{t['program']} :{t['port']} (pid {t['pid']}) · " + ("allowed" if t in allowed else "refuses agy, pi "
              "and sandbox: false workers"))
    if not tunnels:
        print("no tunnel open")
    runner.allowed_tunnels_path().parent.mkdir(parents=True, exist_ok=True)
    if action != "allow" or not tunnels:
        runner.allowed_tunnels_path().write_text(json.dumps(allowed), encoding="utf-8")
        return 0
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("roster: `roster tunnel allow` asks the user at a terminal; an agent cannot answer it. "
              "Run it yourself in your own terminal.", file=sys.stderr)
        return 2
    for t in tunnels:
        if t in allowed:
            continue
        answer = ask(f"Workers without a sandbox (agy, pi) can reach {t['program']} :{t['port']} and the "
                     f"machine behind it. Allow them while this tunnel stays open? [y/N] ")
        if answer.strip().lower() in ("y", "yes"):
            allowed.append(t)
    runner.allowed_tunnels_path().write_text(json.dumps(allowed), encoding="utf-8")
    print(f"{len(allowed)} tunnel(s) allowed until they close")
    return 0
