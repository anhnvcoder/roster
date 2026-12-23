"""`roster status [run]`: every card of a run on one line, and the totals.

Read from the cards and their logs only: who worked each card (the last fallback step if there
was one), how it was seated and reviewed, its status and attempts, how long it ran and what it
cost over all its runs (each run is appended to the card's log). A card without a log has not
run yet.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
from pathlib import Path

import json

from . import active, card, config, events, quota, runner
from .config import Config, ConfigError
from .review import asks_cross_final, gate_p, unreviewed

HEADER = re.compile(r"^# roster run \S+ \S+ · (\S+) \(profile [^)]*\) · (\S+)$")
HOP = re.compile(r"^# fallback: \S+ → (\S+) · reason:")
END = re.compile(r"^# roster: \w+ after (\d+)s$")
QUOTA = re.compile(r"^# roster: quota (\S+) (\{.*\})$", re.M)


def run_dir_of(cfg: Config, run: str | None) -> Path:
    runs = cfg.project_root / ".roster" / "runs"
    if run:
        path = Path(run) if Path(run).is_dir() else runs / run
        if not path.is_dir():
            raise ConfigError(f"no run '{run}' under {runs}")
        return path
    found = sorted((p for p in runs.glob("*") if (p / "cards").is_dir()), key=lambda p: p.stat().st_mtime)
    if not found:
        raise ConfigError(f"no runs under {runs}")
    return found[-1]


def facts(run_dir: Path, path: Path, prices: dict | None = None) -> dict:
    """What the card and its log say: who worked it (the last fallback step), how many runs, the
    minutes and the cost over all of them; a run whose engine gave no cost is priced by `prices`
    when they name its provider/model (`estimated`)."""
    meta, body = card.read(path)
    cid = str(meta.get("id") or path.stem)
    f = {"meta": meta, "body": body, "id": cid, "ran": False, "runs": 0, "label": "?", "minutes": 0.0, "cost": None,
         "estimated": False, "tokens": {}, "reply": "", "quota": {}}
    log = run_dir / "logs" / f"{cid}.log"
    if not log.is_file():
        return f
    text = log.read_text(encoding="utf-8", errors="replace")
    runs = [r for r in re.split(r"(?m)^(?=# roster run )", text) if r.strip()]
    for i, chunk in enumerate(runs):
        lines = chunk.splitlines()
        match = HEADER.match(lines[0])
        f["label"] = match.group(1) if match else "?"
        for line in lines:
            hop = HOP.match(line)
            if hop:
                f["label"] = hop.group(1)
        end = next((m for m in map(END.match, reversed(lines)) if m), None)
        if end:
            f["minutes"] += int(end.group(1)) / 60
        elif match and i == len(runs) - 1:  # still running, or a log from before end lines
            started = dt.datetime.strptime(match.group(2), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
            f["minutes"] += (log.stat().st_mtime - started.timestamp()) / 60
        last = run_dir / "logs" / f"{cid}.last.txt" if i == len(runs) - 1 else Path("/nonexistent")
        output = runner.read_output(f["label"].split("/")[0], chunk, last)
        f["reply"] = output.reply
        engine, provider, model = (f["label"].split(":")[0].split("/") + ["", "", ""])[:3]
        guess = None if output.cost_usd is not None else events.priced(engine, provider, model, output.tokens, prices)
        if output.cost_usd is not None or guess is not None:
            f["cost"] = (f["cost"] or 0) + (guess if guess is not None else output.cost_usd)
            f["estimated"] = f["estimated"] or guess is not None
        for key, value in output.tokens.items():
            f["tokens"][key] = f["tokens"].get(key, 0) + value
        # what it spent of its subscription: the line roster wrote, else (a run from before that
        # line) the windows Claude or Codex reported themselves; an older agy run has nothing
        engine = f["label"].split("/")[0]
        kept = QUOTA.search(chunk)
        used = (json.loads(kept.group(2)) if kept else
                quota.windows_spent(output.windows, False) if output.windows else None)
        if used:
            engine = kept.group(1) if kept else engine
            mine = f["quota"].setdefault(engine, {})
            for window in ("5h", "week"):
                if window in used:
                    mine[window] = mine.get(window, 0) + used[window]
    f.update(ran=True, runs=len(runs))
    return f


OPEN_LINE = re.compile(r"^OPEN:\s*(?!none\b)(\S.*)$", re.M | re.I)


def _count(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


spent_text = quota.spent_text


VERSION = re.compile(r"(?<![\d.])(\d{1,3}(?:[.-]\d{1,2})?)(?![\d])")  # 6.3, 5-2, 4; not a date


def who(label: str, providers: dict | None = None) -> str:
    """`claude/claude-sub/fable:high` → `fable 5.2 high (claude-sub)`: the model first, as a person
    asks, with the version of the id its provider maps the alias to now (`claude-fable-5-2`), so
    two releases of one model are told apart."""
    parts = label.split("/")
    if len(parts) != 3:
        return label
    model, _, effort = parts[2].partition(":")
    found = VERSION.search(str(((providers or {}).get(parts[1]) or {}).get("models", {}).get(model, "")))
    version = found.group(1).replace("-", ".") if found else ""
    return " ".join(x for x in (model, version, effort) if x) + f" ({parts[1]})"


def add_quota(total: dict, used: dict) -> None:
    for engine, q in used.items():
        mine = total.setdefault(engine, {})
        for window, pct in q.items():
            mine[window] = mine.get(window, 0) + pct


def tokens_text(tokens: dict) -> str:
    """What a worker without a price (codex on a ChatGPT login) used, to watch its quota."""
    cached = f" ({_count(tokens['cache_read'])} cached)" if tokens.get("cache_read") else ""
    return f"{_count(tokens.get('input', 0))} in{cached}, {_count(tokens.get('output', 0))} out"


def card_line(run_dir: Path, path: Path, width: int = 16,
              prices: dict | None = None) -> tuple[str, float, float | None, dict, bool]:
    f = facts(run_dir, path, prices)
    meta, body = f["meta"], f["body"]
    head = f"{f['id']:{width}} {str(meta.get('role')):8} {str(meta.get('status')):7} attempts {meta.get('attempts', 0)}"
    outside = re.findall(r"^- \S+Z (.+)$", card.section(body, runner.OUTSIDE), re.M)
    outside = [f"outside roster: {outside[0][:80]}"] if outside else []
    reviewed = runner.outside_review(body)
    outside += [f"reviewed outside: {reviewed[:60]}"] if reviewed else []
    if not f["ran"]:
        changed = runner.changed_since_written(run_dir.parents[2], path, meta)
        if changed:
            outside.append(f"owns changed since written: {changed[0]}"
                           + (f" (+{len(changed) - 1})" if len(changed) > 1 else ""))
        return " · ".join([head, *(outside or ["not run"])]), 0.0, None, {}, False
    if f["runs"] > 1:
        head += f" ({f['runs']} runs)"
    parts = [head, f["label"], *outside]
    if meta.get("staffing"):
        parts.append(str(meta["staffing"]))
    if meta.get("review"):
        parts.append(f"gate {meta['review']} {gate_p(meta)}".rstrip())
    if meta.get("role") == "tester" and meta.get("status") != "doing" and runner.gate_of(body):  # not its last run's
        parts.append(f"gate {runner.gate_of(body)}")
    parts.append(f"{f['minutes']:.1f} min")
    parts.append(f"{'~' if f['estimated'] else ''}${f['cost']:.2f}" if f["cost"] is not None else "$?")
    if f["quota"]:
        parts.append(spent_text(None, f["quota"]))
    unpriced = f["tokens"] if f["cost"] is None else {}
    if unpriced:
        parts.append(tokens_text(unpriced))
    root = run_dir.parents[2]
    if meta.get("status") == "doing" and not active.running(root, os.path.relpath(path, root)):
        parts.append("not running: its last run was cut off (the next run keeps its seat and attempt)")
    if meta.get("status") == "done" and meta.get("role") in runner.PLANNED_ROLES:
        # a reviewer (a cross one, often) that asked for changes the card has not had yet; a plan's
        # critique is not one, the main session applies it to the cards
        # a follow-up card written after the review took the request over (or the user left it)
        later = [str(card.read(p)[0].get("updated", "")) for p in path.parent.glob("*.md")
                 if FOLLOW_UP.match(p.stem) and runner.role_of(p) in runner.PLANNED_ROLES]
        asked = [Path(name).stem for name, _ in runner.changes_asked(path, meta)
                 if not any(u > str(card.read(path.parent / name)[0].get("updated", "")) for u in later)]
        if asked:
            parts.append(f"changes requested by {', '.join(asked)}, not run again")
    if meta.get("status") in ("blocked", "failed"):
        # why roster failed the card comes first; then the OPEN line of the worker's last reply (the
        # section also holds the main session's notes); then the section's first line
        listed = [ln[2:] for ln in card.section(body, card.BLOCKERS).splitlines() if ln.startswith("- ")]
        said = OPEN_LINE.search(f["reply"])
        # roster's latest note, unless the main session accepted the failure it named
        noted = [ln for ln in listed if ln.startswith("roster:")]
        first = (noted[-1] if noted and not noted[-1].startswith("roster: accepted ")
                 else said.group(1) if said else listed[0] if listed else "")
        if first:
            parts.append(f"blocker: {first[:90]}")
    return " · ".join(parts), f["minutes"], f["cost"], unpriced, f["estimated"]


def status(cfg: Config, run: str | None = None, out=print) -> int:
    run_dir = run_dir_of(cfg, run)
    cards = sorted((run_dir / "cards").glob("*.md"), key=card_order)
    profile = runner.run_profile(run_dir / "cards" / "x.md")
    if isinstance(profile, list):
        profile = " → ".join(map(str, profile))
    if isinstance(profile, dict):
        profile = " ".join(f"{k} {v}" for k, v in profile.items())
    out(f"run {run_dir.name} · {len(cards)} cards" + (f" · profile {profile} (run.json)" if profile else "")
        + (" · lite" if runner.lite(cfg.data, run_dir / "cards" / "x.md") else "")
        + (f" · dropped: {runner.dropped(run_dir)}" if runner.dropped(run_dir) else ""))
    minutes = cost = 0.0
    estimated = False
    counts: dict[str, int] = {}
    tokens: dict[str, int] = {}
    width = max([16, *(len(p.stem) for p in cards)])
    for path in cards:
        line, m, c, t, e = card_line(run_dir, path, width, cfg.data.get("prices"))
        out(f"  {line}")
        minutes += m
        cost += c or 0
        estimated = estimated or e
        for key, value in t.items():
            tokens[key] = tokens.get(key, 0) + value
        status_ = str(card.read(path)[0].get("status"))
        counts[status_] = counts.get(status_, 0) + 1
    out(f"total {minutes:.1f} min of worker time · {'~' if estimated else ''}${cost:.2f} · "
        + ", ".join(f"{n} {s}" for s, n in sorted(counts.items()))
        + (f" · unpriced: {tokens_text(tokens)}" if tokens else ""))
    left, earlier, touched = open_p2(cfg.project_root, run_dir, cards)
    if left or earlier or touched:
        out("P2 left in the latest reviews (the user decides):")
        for line in left:
            out(f"  {line}")
        if earlier:
            out(f"  ({earlier} P2 of reviews before the follow-up round went into it or were left on purpose: "
                "its cards' Goal says which)")
        if touched:
            out(f"  ({touched} more P2 name lines that changed after their review: taken as fixed)")
    skipped = unreviewed(cfg.data, run_dir / "cards")
    if skipped:
        out(f"not reviewed: {skipped}: roster review {runner.rel(run_dir / 'cards', cfg.project_root)}/<card>.md")
    for lead, worst, each in final_verdicts(run_dir / "cards"):
        out(f"final verdict of {lead}: {worst}" + (f" ({', '.join(each)})" if len(each) > 1 else ""))
    for lead, since in final_review_missing(run_dir / "cards", cfg.project_root, cfg.data):
        out(f"final review older than {', '.join(since)}: roster review {lead} --final" if since
            else f"final review not run: roster review {lead} --final")
    late = changed_after_run(cfg.project_root, run_dir, cfg.data.get("shared") or [])
    if late:
        out(f"changed after the run's last card ended (no card, no review): {', '.join(late)}")
    for line in side_by_side(run_dir):
        out(line)
    write_index(cfg, run_dir)
    return 0


def _open_work(run_dir: Path) -> tuple[list[str], list[str]] | None:
    """What the run's planned cards not done yet own in the tree and use, or None when none is left."""
    if runner.dropped(run_dir):
        return None
    left = [m for m in (card.read(p)[0] for p in sorted((run_dir / "cards").glob("*.md")))
            if m.get("role") in runner.PLANNED_ROLES and m.get("status") != "done"]
    if not left:
        return None
    return ([o for m in left for o in active.tree(m.get("owns") or [])],
            [u for m in left for u in m.get("uses") or []])


def side_by_side(run_dir: Path) -> list[str]:
    """For an open run, each other open run of the project and whether the two can run side by side:
    their cards left own no common path and use no common resource. Their final steps still run one
    at a time (`active.conflict`)."""
    mine = _open_work(run_dir)
    if mine is None:
        return []
    lines = []
    for other in sorted(p for p in run_dir.parent.iterdir() if p.is_dir() and p != run_dir):
        theirs = _open_work(other)
        if theirs is None:
            continue
        paths = sorted({f"{a} / {b}" for a in mine[0] for b in theirs[0] if active.overlap(a, b)})
        uses = sorted(set(mine[1]) & set(theirs[1]))
        why = paths[:3] + (["…"] if len(paths) > 3 else []) + [f"uses {u}" for u in uses]
        lines.append(f"  {other.name}: " + (f"in sequence ({', '.join(why)})" if why
                                            else "side by side (no common path or resource)"))
    return ["other open runs (cards left; final steps still run one at a time):", *lines] if lines else []


PHASED = re.compile(r"^\d{2}[a-z]?-")
FOLLOW_UP = re.compile(r"^9\d[a-z]?-")  # the run's follow-up round: 90-followup, 90a-…, 91-final-fixes
# a finding as the reviewer writes it, `P2 path:line — what`; a note about earlier P2s has no dash
P2_LINE = re.compile(r"^\s*[-*]?\s*\**P2\**\s+\S.*?\s[—–]\s")
DASH = re.compile(r"\s[—–]\s")
RESOLVED = re.compile(r"^\W*P2\W+resolved\b|\bresolved\W*$", re.I)  # before the dash: an earlier one, closed
# the places a finding names before its dash: `a.go:3`, `a.go:3-5`, `a.go:3, :20`
PLACES = re.compile(r"([^\s`:,\[\]()]+\.\w+)((?:(?:,\s*)?:\d+(?:[-–]\d+)?|,\s*\d+(?:[-–]\d+)?)+)")


def _run_start(run_dir: Path, cid: str, first: bool) -> str | None:
    """When the card's first (or latest) run started, as its log header writes it (UTC ISO)."""
    log = run_dir / "logs" / f"{cid}.log"
    if not log.is_file():
        return None
    starts = [m.group(2) for m in map(HEADER.match, log.read_text(encoding="utf-8", errors="replace").splitlines()) if m]
    return (starts[0] if first else starts[-1]) if starts else None


def _touched(root: Path, line: str, read: str, now: str) -> bool:
    """Whether every place a finding names changed between the tree its review read and the card's
    tree now. One that names no line, or one the trees cannot tell, did not."""
    places = [(path, int(a), int(b or a)) for path, lines in PLACES.findall(DASH.split(line)[0])
              for a, b in re.findall(r"(\d+)(?:[-–](\d+))?", lines)]
    if not places or not read or not now or read == now:
        return False
    for path, first, last in places:
        # the lines as the review saw them; an empty range is where lines were put in, after line `a`
        # (a reviewer often writes the path from the repository or worktree it read, not from the root)
        ranges = next(filter(None, (runner.changed_lines(root, now, read, p) for p in
                                    (path, *(f"{repo}/{path}" for repo in runner.tree_pairs(now))))), [])
        if not any(first <= (b if b >= a else a + 1) and last >= a for a, b in ranges):
            return False
    return True


def _fixes_since(dev: Path, at: str) -> str:
    """What the main session recorded with `roster fixed` in a card after `at`, for its reviews' P2s:
    a note names the findings it took in its own words, so a person reads it."""
    if not at or not dev.is_file():
        return ""
    notes = [m.group(2) for m in re.finditer(r"^- (\S+Z) (.+)$", card.section(card.read(dev)[1], "## Main session fixes"),
                                             re.M) if m.group(1) > at]
    return f" (main-session fix since: {'; '.join(notes)[:160]})" if notes else ""


def open_p2(root: Path, run_dir: Path, cards: list[Path]) -> tuple[list[str], int, int]:
    """The P2 findings of each card's latest reviews: no fix round takes them, so they are the
    user's to decide. Once the run's follow-up round started, the P2s of earlier reviews went into
    it or were left on purpose (its cards' Goal says which), so those are only counted, and so are
    those whose lines changed since (`roster fixed`, a later run of the card)."""
    starts = [s for p in cards if FOLLOW_UP.match(p.stem) and runner.role_of(p) not in runner.REVIEW_ROLES
              for s in [_run_start(run_dir, p.stem, first=True)] if s]
    since = min(starts) if starts else None
    left, earlier, touched = [], 0, 0
    for path in cards:
        meta, body = card.read(path)
        if meta.get("role") != "reviewer" or meta.get("status") != "done":
            continue
        found = [ln.strip() for ln in card.section(body, "## Result").splitlines() if P2_LINE.match(ln)
                 and not RESOLVED.search(DASH.split(ln)[0])]
        cid = str(meta.get("id") or path.stem)
        if since and (_run_start(run_dir, cid, first=False) or "") < since:
            earlier += len(found)
            continue
        dev = path.with_name(re.sub(r"^(.+)[.-]review(?:-.*)?$", r"\1", path.stem) + ".md")
        now = str(card.read(dev)[0].get("head_tree") or "") if dev.is_file() else ""
        still = [ln for ln in found if not _touched(root, ln, str(meta.get("reviewed_tree") or ""), now)]
        touched += len(found) - len(still)
        fixes = _fixes_since(dev, str(meta.get("updated") or ""))
        left += [f"{cid}: {ln[:160]}{fixes}" for ln in still]
    return left, earlier, touched


def run_dir_of_card(cfg: Config, card_path: Path) -> Path | None:
    card_path = card_path.resolve()
    if runner.run_paths(cfg.project_root, card_path, card_path.stem).run_id == "adhoc":
        return None
    return card_path.parent.parent


def session_notice(run_dir: Path) -> str | None:
    """A note for the main session when roster's session flow changed after this run started:
    a session reads it once, before its first roster command, so it would keep following the old
    one. Said once per change."""
    guide = config.ROOT / "docs" / "session-flow.md"
    states = {card.read(p)[0].get("status") for p in run_dir.glob("cards/*.md")}
    if not states & {"todo", "doing", "blocked"}:  # a finished run has no next step to guide
        return None
    starts = []
    for log in run_dir.glob("logs/*.log"):
        head = HEADER.match(log.read_text(encoding="utf-8", errors="replace").split("\n", 1)[0])
        if head:
            starts.append(dt.datetime.strptime(head.group(2), "%Y-%m-%dT%H:%M:%SZ")
                          .replace(tzinfo=dt.timezone.utc).timestamp())
    changed = guide.stat().st_mtime
    if not starts or changed <= min(starts):
        return None
    marker = run_dir / ".session-notice"
    try:
        if changed <= float(marker.read_text()):
            return None
    except (OSError, ValueError):
        pass
    marker.write_text(str(changed))
    when = dt.datetime.fromtimestamp(changed).strftime("%Y-%m-%d %H:%M")
    return (f"roster: {str(guide).replace(str(Path.home()), '~')} changed at {when}, after this run "
            f"started; read it again before your next step, your session may hold an older copy")


def refresh_index(cfg: Config, card_path: Path) -> None:
    """After a run or review: rewrite the index of the run the card belongs to, if it has one."""
    run_dir = run_dir_of_card(cfg, card_path)
    if run_dir is None:
        return
    try:
        write_index(cfg, run_dir)
    except (OSError, card.CardError):  # the index is a convenience; a broken card must not fail the run
        pass


def verdict(path: Path) -> str:
    """A review card's verdict for the run's index: its first `Verdict:` line, or its status."""
    meta, body = card.read(path)
    if meta.get("status") != "done":
        return str(meta.get("status"))
    found = re.search(r"^Verdict:\s*(\S+)", card.section(body, "## Result"), re.M)
    text = found.group(1) if found else "done"
    rounds = runner.attempts_of(meta)
    return f"{text} (round {rounds})" if rounds > 1 else text


def write_index(cfg: Config, run_dir: Path) -> Path | None:
    """`README.md` of a run whose cards are named by phase (`00-plan`, `03a-kafka-batch`): every
    card in order with a link, its status, who worked it, its review verdicts, time and cost."""
    cards = sorted((run_dir / "cards").glob("*.md"), key=card_order)
    if not any(PHASED.match(p.stem) for p in cards):
        return None
    reviews = {p for p in cards if runner.role_of(p) in runner.REVIEW_ROLES}
    title = run_dir.name
    rows, minutes, cost, used = [], {"work": 0.0, "review": 0.0}, 0.0, {}
    found = {path: facts(run_dir, path, cfg.data.get("prices")) for path in cards}
    providers = cfg.data.get("providers")
    for path in cards:
        f = found[path]
        minutes["review" if path in reviews else "work"] += f["minutes"]
        cost += f["cost"] or 0
        add_quota(used, f["quota"])
        if path in reviews:
            continue
        meta = f["meta"]
        if meta.get("role") == "lead":
            heading = next((ln[2:] for ln in f["body"].splitlines() if ln.startswith("# ")), "")
            heading = heading.removeprefix(f"{f['id']} — ")  # a card's title starts with its id
            title = f"{run_dir.name} — {heading}" if heading else title
        def of(kind: str) -> list[Path]:
            return [r for r in sorted(reviews) if any(r.stem == base or r.stem.startswith(base + "-")
                                                      for base in (f"{path.stem}{sep}{kind}" for sep in ".-"))]

        def cells(mine: list[Path]) -> str:
            review = "<br>".join(f"[{r.stem[len(path.stem) + 1:]}: {verdict(r)}](cards/{r.name})"
                                 + (f" by {who(found[r]['label'], providers)}" if found[r]["ran"] else "")
                                 for r in mine) or "—"
            if not mine:
                return f"{review} | — | — |"
            r_cost = [found[r]["cost"] for r in mine if found[r]["cost"] is not None]
            r_used: dict = {}
            for r in mine:
                add_quota(r_used, found[r]["quota"])
            return (f"{review} | {sum(found[r]['minutes'] for r in mine):.1f} min | "
                    f"{spent_text(sum(r_cost) if r_cost else None, r_used, any(found[r]['estimated'] for r in mine))} |")

        status_ = str(meta.get("status")) + (f" ({f['runs']} runs)" if f["runs"] > 1 else "")
        rows.append(f"| [{path.stem}](cards/{path.name}) | {meta.get('role')} | {status_} | "
                    f"{who(f['label'], providers) if f['ran'] else '—'} | {f['minutes']:.1f} min | "
                    f"{spent_text(f['cost'], f['quota'], f['estimated'])} | {cells(of('review'))}")
        final = of("final-review")
        if final:  # the review of the whole run gets a row of its own, apart from the plan's critique
            rows.append(f"| final review of {path.stem} | reviewer | — | — | — | — | {cells(final)}")
    lines = [f"# {title}", "", "<!-- written by roster from the cards and logs; do not edit -->", "",
             f"- Work: {minutes['work']:.1f} min · review: {minutes['review']:.1f} min (worker time, every run)",
             f"- Spent: {spent_text(cost, used, any(f['estimated'] for f in found.values()))}",
             *([f"- Lite run: every seat one effort lower, judgment review from gate p "
                f"{(cfg.data.get('gate') or {}).get('lite_threshold', 0.7)}, at most {runner.LITE_CRITIQUE_ROUNDS} plan "
                f"critiques, no final review for {runner.LITE_SMALL_RUN} dev cards or fewer"]
               if runner.lite(cfg.data, run_dir / "cards" / "x.md") else []),
             "", "Time and Spent cover every run of a card (fix rounds too); Review columns cover its reviews. "
             "Spent is money where the engine reports it (claude: the API price of the work, billed only "
             "on an API key; on a plan such as claude-sub it measures size, the plan is charged in quota), and the share of a subscription's 5-hour "
             "and weekly windows where it reports them (agy, a claude or codex plan): `<1%` is under one "
             "percent; the share is an upper bound when other workers or sessions spent from the same plan "
             "meanwhile. `~$` is estimated from tokens by `prices` (an engine that gives no cost). Worked by: model, effort (provider).", "",
             "| Card | Role | Status | Worked by | Time | Spent | Reviews | Review time | Review spent |",
             "|---|---|---|---|---|---|---|---|---|", *rows]
    skipped = unreviewed(cfg.data, run_dir / "cards")
    if skipped:
        lines += ["", f"Not reviewed: {skipped}"]
    for lead, since in final_review_missing(run_dir / "cards", cfg.project_root, cfg.data):
        lines += ["", f"Final review older than {', '.join(since)}: `roster review {lead} --final`" if since
                  else f"Final review not run: `roster review {lead} --final`"]
    late = changed_after_run(cfg.project_root, run_dir, cfg.data.get("shared") or [])
    if late:
        lines += ["", f"Changed after the run's last card ended (no card, no review): {', '.join(late)}"]
    path = run_dir / "README.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def last_card_end(root: Path, run_dir: Path) -> float | None:
    """When the run's last card run ended, or None while one of its cards still runs (or none ran)."""
    if any(e.get("end") is None and str(e.get("card", "")).startswith(f".roster/runs/{run_dir.name}/")
           for _, e in active._entries(root)):
        return None
    ends = []
    for log in run_dir.glob("logs/*.log"):
        text = log.read_text(encoding="utf-8", errors="replace")
        for chunk in (c for c in re.split(r"(?m)^(?=# roster run )", text) if c.strip()):
            lines = chunk.splitlines()
            head = HEADER.match(lines[0])
            end = next((m for m in map(END.match, reversed(lines)) if m), None)
            if head and end:
                started = dt.datetime.strptime(head.group(2), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
                ends.append(started.timestamp() + int(end.group(1)))
            elif head:  # a run that never wrote its end line ended when its log was last written
                ends.append(log.stat().st_mtime)
    return max(ends) if ends else None


def card_order(path: Path) -> tuple[str, bool, str]:
    """Each card, then its review cards (`<id>.review.md`, `<id>.final-review.md`)."""
    base, dot, _ = path.stem.partition(".")
    return base, bool(dot), path.stem


def changed_after_run(root: Path, run_dir: Path, shared: list[str] = ()) -> list[str]:
    """Uncommitted files changed after the run's last card ended: work that no card did and no
    review saw (roster's own files left out). The whole repository when the project is one; in a
    folder of repositories, which other tickets and task records share, only the paths the run's
    cards own. The project's `shared` paths (task notes anyone changes) never count, nor a file a
    card recorded with `roster done` owns, changed before that record. Nothing while a card of the
    run still runs."""
    end = last_card_end(root, run_dir)
    if end is None:
        return []
    owns, recorded = [], []
    for p in sorted((run_dir / "cards").glob("*.md")):
        meta, body = card.read(p)
        mine = meta.get("owns") or []
        mine = [mine] if isinstance(mine, str) else mine
        owns += mine
        try:  # `roster done` writes no log: the time it recorded the card's work ends that work
            at = dt.datetime.fromisoformat(str(meta.get("updated")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if meta.get("status") == "done" and card.section(body, runner.OUTSIDE):
            recorded += [(o, at) for o in mine]
    whole = bool(runner.owned_repos(root, []))  # the repository the root lies in, if it does
    beside = runner.open_runs_owns(run_dir, owns)
    late = []
    for repo in runner.owned_repos(root, owns):
        try:
            paths = runner.status_paths(repo)
        except (subprocess.CalledProcessError, OSError):  # OSError: the worktree was removed
            continue
        for path in paths:
            rel = os.path.relpath(path, root)
            if rel.startswith(".roster/") or rel == ".roster.json":
                continue
            if (not whole and not any(runner.owned(rel, o) for o in owns)) or any(runner.owned(rel, s) for s in shared):
                continue
            if any(runner.owned(rel, o) for o, _ in beside):  # another run's work, still open
                continue
            ended = max([end, *(at for o, at in recorded if runner.owned(rel, o))])
            if path.is_file() and path.stat().st_mtime > ended + 2:  # the log's times are whole seconds
                late.append(rel)
    return sorted(late)


def final_verdicts(cards_dir: Path) -> list[tuple[str, str, list[str]]]:
    """Each lead's final review round: (lead id, the worst verdict, "<card> <verdict>" of each final
    review in it). The round is the main final review's latest run and the ones beside it (cross,
    --also) that ended since it started: seats started side by side may start a moment before it,
    while one from an earlier round (a later one ran with --no-cross) ended before it and is not in
    it. A verdict asking for changes is worst, then any card that did not finish, then approve."""
    found = []
    for lead in sorted(cards_dir.glob("*.md")):
        if card.read(lead)[0].get("role") != "lead":
            continue
        for sep in ".-":
            main = cards_dir / f"{lead.stem}{sep}final-review.md"
            if not main.is_file():
                continue
            start = runner.last_run_start(main) or ""
            beside = [p for p in sorted(cards_dir.glob(f"{lead.stem}{sep}final-review-*.md"))
                      if (card.read(p)[0].get("updated") or runner.last_run_start(p) or "") >= start]
            each = [(p.stem, verdict(p)) for p in (main, *beside)]
            rank = lambda v: 2 if runner.VERDICT_CHANGES.match(f"Verdict: {v}") else 0 if v.startswith("approve") else 1
            worst = max((v for _, v in each), key=rank)
            found.append((lead.stem, worst, [f"{n} {v}" for n, v in each]))
    return found


def final_review_missing(cards_dir: Path, root: Path, data: dict) -> list[tuple[Path, list[str]]]:
    """Lead cards whose planned cards are all done while no final review of the run is, or while
    a dev card outside the follow-up round finished after the last one (a run that merges in
    parts reviews each part): each with those cards, empty when none ran. A run of one card, or a
    small plan (`runner.small_plan`), needs none: nothing falls between its cards that their own
    reviews did not read; nor does a lite run of `runner.LITE_SMALL_RUN` dev cards or fewer. A run
    that asks for a cross final review (`review.asks_cross_final`) needs it however small."""
    cards = {p: card.read(p) for p in sorted(cards_dir.glob("*.md"))}
    metas = {p: m for p, (m, _) in cards.items() if m.get("role") not in runner.REVIEW_ROLES}
    planned = [p for p, m in metas.items() if m.get("role") in runner.PLANNED_ROLES]
    if not planned or any(metas[p].get("status") != "done" for p in planned):
        return []
    # a run that left its cards' reviews to the final one needs it however small
    left = runner.run_setting(planned[0], "card_reviews") in ("security", "none")
    devs = [p for p in planned if metas[p].get("role") == "dev"]
    small = not left and (len(planned) == 1 or runner.small_plan([runner.needs_judgment(*cards[p]) for p in planned])
                          or (len(devs) <= runner.LITE_SMALL_RUN and runner.lite(data, planned[0])))
    missing = []
    for lead in (p for p, m in metas.items() if m.get("role") == "lead"):
        if small and not asks_cross_final(Config(data, root, None), lead, metas[lead]):
            continue
        # the main final review only: one beside it (cross, --also) does not stand in for it
        finals = [(r, card.read(r)[0]) for sep in ".-" for r in [cards_dir / f"{lead.stem}{sep}final-review.md"]
                  if r.is_file()]
        # from when the review started: a card finished while it ran is not in what it read
        done = [runner.last_run_start(r) or str(m.get("updated") or "") for r, m in finals if m.get("status") == "done"]
        if not done:
            missing.append((runner.rel(lead, root), []))
            continue
        since = [p.stem for p in planned if metas[p].get("role") == "dev" and not FOLLOW_UP.match(p.stem)
                 and _changed_since(p, *cards[p], max(done))]
        if since:
            missing.append((runner.rel(lead, root), since))
    return missing


def _changed_since(path: Path, meta: dict, body: str, at: str) -> bool:
    """Whether a card's own change came after `at` (UTC ISO): its `updated`, unless a main-session
    fix (`roster fixed`) moved it there, which is not reviewed again; then its last run's start."""
    updated = str(meta.get("updated") or "")
    if updated <= at:
        return False
    if updated not in card.section(body, "## Main session fixes"):
        return True
    log = path.parent.parent / "logs" / f"{path.stem}.log"
    starts = re.findall(r"(?m)^# roster run .* · (\S+Z)$", log.read_text(encoding="utf-8", errors="replace")) \
        if log.is_file() else []
    return bool(starts) and starts[-1] > at


PATH_OF = re.compile(r"P2\**\s+(?:\[[a-z-]+\]\s+)?`?([^\s`:]+\.[\w]+)(?::\d+)?")


def _where_its_files_ran(cards: list[Path], paths: list[str]) -> str:
    """The frontmatter lines a follow-up card takes from the dev cards that own the files it fixes:
    `sandbox: false` when one of them ran out of the sandbox (its checks run a browser or Docker,
    and so do the follow-up's), and what they `uses`."""
    off, uses = False, []
    for path in cards:
        meta = card.read(path)[0]
        if meta.get("role") != "dev" or not any(active.overlap(p, o) for p in paths for o in meta.get("owns") or []):
            continue
        off = off or str(meta.get("sandbox", "")).lower() in ("false", "off", "no")
        held = meta.get("uses") or []
        uses += [u for u in ([held] if isinstance(held, str) else held) if u not in uses]
    return ("sandbox: false\n" if off else "") + (f"uses: [{', '.join(uses)}]\n" if uses else "")


def followup(cfg: Config, run: str | None = None, out=print) -> int:
    """`roster followup [run]`: the P2 findings left in the run's latest reviews, written into one
    new dev card (`9N-p2-followup`) that owns the files they name. Its worker fixes each P2 whose fix
    is plain and says in Result why it left the others (a matter of taste, or bigger than a P2). The
    card is only written: the main session runs it when the user (or `"p2": "followup"` in run.json)
    says so."""
    run_dir = run_dir_of(cfg, run)
    cards = sorted((run_dir / "cards").glob("*.md"))
    left, *_ = open_p2(cfg.project_root, run_dir, cards)
    if not left:
        out(f"no P2 left in the latest reviews of {run_dir.name}")
        return 0
    taken = {p.stem.split("-", 1)[0] for p in cards}
    number = next(f"{n}" for n in range(90, 100) if str(n) not in taken)
    cid = f"{number}-p2-followup"
    paths = sorted({m.group(1) for line in left for m in [PATH_OF.search(line)] if m
                    and (cfg.project_root / m.group(1)).is_file()})
    owns = "".join(f"  - {p}\n" for p in paths) or "  []\n"
    findings = "\n".join(f"- {line}" for line in left)
    path = run_dir / "cards" / f"{cid}.md"
    path.write_text(f"""---
id: {cid}
role: dev
status: todo
updated: {card.now_utc()}
attempts: 0
{_where_its_files_ran(cards, paths)}owns:
{owns}---
# {cid} — the P2 findings the run's reviews left

## Goal
Fix each P2 below whose fix is plain and stays inside the files this card owns; leave one that is a
matter of taste, needs a file this card does not own, or is bigger than a P2, and say which and why
in Result. review: pattern

## Read first
- the review card named before each finding, for its context

## Edge cases
- A finding already fixed by a later card: say so, change nothing for it.

## Definition of Done
- [ ] Result lists every finding below as fixed (file:line) or left (why)
- [ ] the checks the fixed files' cards ran still pass

## P2 findings
{findings}

## Result
<!-- worker: at most 15 lines -->

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
""", encoding="utf-8")
    out(f"wrote {runner.rel(path, cfg.project_root)}: {len(left)} P2, owns {len(paths)} files"
        + ("" if paths else " (no file named: set its owns before running it)"))
    return 0
