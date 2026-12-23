"""A ledger of what roster did: one JSON line per event, in one file for the whole machine
(`$XDG_STATE_HOME/roster/events.jsonl`, by default under ~/.local/state). Every worker run (cards,
reviews, plan critiques, final reviews), every gate answer, `roster accept`, `roster fixed` and `roster done`,
from every project. It outlives a project's `.roster/` (git-ignored, gone with its worktree), and
`roster stats` reads it. `roster stats --import` adds what a project's logs and cards kept from
before the ledger.

Kinds and their fields, besides `ts` (UTC ISO), `kind`, `project`, `run` and `card`:
- run: role, engine, provider, model, effort, profile, tier, staffing, start, status, attempts,
  seconds, cost (null when the engine gives none), tokens, owns, reply, fallbacks; an agy run, and a
  claude run whose output named its subscription's windows, add quota ({"5h": 3, "week": 1,
  "left_5h": 62, "left_week": 85, "alone": true}: percent of each window it spent, see quota.py;
  a claude run may name only some windows); a reviewer's
  or advisor's run adds verdict and p0, p1, p2 (the findings in its Result), and labels
  ({"P1:concurrency": 2, …}: the kind each finding names) and findings ([{"severity": "P1",
  "label": "logic", "path": "api/x.go", "line": 12}, …]: one per finding, in the Result's order;
  label, path and line only when the line names them, the path only when it is relative and plain,
  the card id for an advisor; never the finding's text. Two findings with the same path and label
  are not the same problem; in a later round of a dev card's review each with a line also carries
  origin, "fix" when that line changed since the round before and "missed" when it did not, counted
  as from_fix and missed_earlier); a reviewer's run adds review_order (spec-first or default),
  result_first (default: a call named the dev card; spec-first: one named the dev card or its
  evidence before the review card was written) and, spec-first, own_pass; a blocked run adds
  why (its STATUS line); a run whose last worker the engine cut off adds stop (rate limit or quota,
  login failed, model unavailable, api error, offline, cut off, refusal), also when a guard failed the
  card after it; a fallback that then finished the card leaves no stop
- gate: level, p (the deciding question's probability), on, signals (every question's probability,
  {"auth": 0.12, …}; lines from before 2026-12-12 and imported ones have none), band_p (the
  probability the borderline band reads, when it differs from p: some question has
  "borderline": false), parts (the calls a diff longer than one part took), unread (characters
  past the last part or in parts without an answer), failed_parts, redacted (credential-like values
  removed before sending, by kind: {"api token": 1}) and secret_outside_tests (how many sat outside
  tests); never a value, key or path of them; lines from 2026-12-12 have cut instead (true when Jev
  read only the first 60,000 characters)
- accept: status, why
- fixed: what
- outside: what, review (`roster done`: a card's work done outside roster)
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

from . import active, card

# `P1 #2 (path): fixed …` points back at a numbered finding the card was given: not a new one
FINDING = re.compile(r"^[-*]?\s*(P[012])\b(?![ \t]*#\d)", re.M)
# the kind of a finding, from the closed list in roles/reviewer.md and roles/advisor.md:
# `P1 [concurrency] path:line — …`; `roster lessons` counts them across runs
LABEL = re.compile(r"^[-*]?\s*\**(P[012])\**\s*\[([a-z-]+)\]", re.M)
LABELS = ("security", "data", "concurrency", "query", "contract", "logic", "errors", "test", "docs",
          "style", "scope", "ops", "plan-order", "plan-dod", "plan-card", "plan-spec")
VERDICT = re.compile(r"^Verdict:\s*([\w-]+)", re.M)
# one finding's line: severity, the kind if named, then where (`path:line`, a path, or a card id)
WHERE = re.compile(r"^[-*]?\s*(P[012])\b(?![ \t]*#\d)[ \t]*\**[ \t]*(?:\[([a-z-]+)\])?[ \t]*`?([^\s`]*)", re.M)
PLAIN_PATH = re.compile(r"[\w@+.-]+(?:/[\w@+.-]+)*")
REVIEWING = ("reviewer", "advisor")


def path() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "roster" / "events.jsonl"


def record(kind: str, project: Path, run: str, card_id: str, **fields) -> None:
    """Append one event. A ledger that cannot be written does not fail the run it describes."""
    event = {"ts": fields.pop("ts", None) or card.now_utc(), "kind": kind, "project": str(project),
             "run": run, "card": card_id, **fields}
    try:
        path().parent.mkdir(parents=True, exist_ok=True)
        with open(path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"roster: the events ledger was not written ({exc})", file=sys.stderr)


def read() -> list[dict]:
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:  # a line cut by a crash mid-write
            continue
    return events


def findings(text: str) -> dict:
    """A review's verdict and how many findings of each severity its text holds. Once a review
    names kinds (`P1 [logic] …`), a severity line without one is not a finding: it is the status of
    an earlier one (`P1 cũ … đã sửa`), as reviewers write it whatever the role asks."""
    found = VERDICT.search(text)
    labelled = LABEL.findall(text)
    counts = {p: 0 for p in ("p0", "p1", "p2")}
    for severity in (s for s, _ in labelled) if labelled else FINDING.findall(text):
        counts[severity.lower()] += 1
    labels = defaultdict(int)
    for severity, label in labelled:
        labels[f"{severity}:{label if label in LABELS else 'other'}"] += 1
    items = [_finding(*m) for m in WHERE.findall(text) if m[1] or not labelled]
    return {"verdict": found.group(1) if found else None, **counts, **({"labels": dict(labels)} if labels else {}),
            **({"findings": items} if items else {})}


def _finding(severity: str, label: str, where: str) -> dict:
    """What the ledger keeps of one finding: severity, kind, and where it points when that is a
    relative path with plain characters (no `..`, nothing absolute or under ~; a file, a `path:line`
    or a card id like `10a-api`) and its line number; the finding's words stay in the card."""
    item = {"severity": severity}
    if label:
        item["label"] = label if label in LABELS else "other"
    where = where.rstrip(",;:.")
    path, _, line = where.partition(":")
    line = re.match(r"\d+", line)
    pointer = bool(line) or "/" in path or "." in path.strip(".") or re.fullmatch(r"\d+[a-z]?-[\w-]+", path)
    if pointer and PLAIN_PATH.fullmatch(path) and ".." not in path.split("/") and len(path) <= 200:
        item["path"] = path
        if line:
            item["line"] = int(line.group())
    return item


def review_of(card_path: Path) -> dict:
    """What a review card's latest round found, from its Result."""
    return findings(card.section(card.read(card_path)[1], "## Result"))


# --- import: the logs and cards a project kept from before the ledger --------------------------

HEADER = re.compile(r"^# roster run (\S+) (\S+) · (\S+?)/(\S+?)/([^:\s]+)(?::(\S+))? \(profile (\S+)\) · (\S+)$", re.M)
END = re.compile(r"^# roster: (\w+) after (\d+)s$", re.M)


def import_project(root: Path, data: dict) -> int:
    """Add what a project's logs and cards record that the ledger lacks: each run (a review's
    verdict is known for its latest two rounds, Result and Previous review, and its level is read
    from the dev card as it is now, with the project's config `data`), the gate answer each card
    holds, its change (`trees`, with its `owns`) when no run in the ledger keeps it, and the main
    session's accepts and fixes written into the cards. Returns how many events it added."""
    from .runner import read_output  # runner records into the ledger; import it only here

    root = root.resolve()
    known = read()
    have = {(e["kind"], e.get("project"), e.get("run"), e.get("card"),
             e.get("start") if e["kind"] == "run" else e.get("what") or e.get("why") or "") for e in known}
    # a change the ledger holds already, from a run or fix recorded with its trees or an earlier import
    have |= {("trees", e.get("project"), e.get("run"), e.get("card"), e["trees"].get("head"))
             for e in known if isinstance(e.get("trees"), dict)}
    added = 0

    def add(kind: str, run: str, cid: str, key: str, **fields) -> None:
        nonlocal added
        if (kind, str(root), run, cid, key) not in have:
            record(kind, root, run, cid, imported=True, **fields)
            added += 1

    for log in sorted((root / ".roster" / "runs").glob("*/logs/*.log")):
        run, cid = log.parent.parent.name, log.stem
        cards_dir = log.parent.parent / "cards"
        text = log.read_text(encoding="utf-8", errors="replace")
        starts = list(HEADER.finditer(text))
        rounds = _rounds(cards_dir / f"{cid}.md", len(starts))
        for i, head in enumerate(starts):
            role, card_rel, engine, provider, model, effort, profile, start = head.groups()
            segment = text[head.end():starts[i + 1].start() if i + 1 < len(starts) else len(text)]
            end = END.search(segment)
            if not end and active.running(root, card_rel):  # it records itself when it ends
                continue
            output = read_output(engine, segment, Path("/nonexistent"))
            extra = {**rounds[i], "staffing": _review_level(data, cards_dir, cid)} if role in REVIEWING else {}
            add("run", run, cid, start, ts=start, role=role, engine=engine, provider=provider, model=model,
                effort=effort, profile=profile, start=start, status=end.group(1) if end else None,
                seconds=int(end.group(2)) if end else None, cost=output.cost_usd, tokens=output.tokens, **extra)
    for card_path in sorted((root / ".roster" / "runs").glob("*/cards/*.md")):
        run, cid = card_path.parent.parent.name, card_path.stem
        meta, body = card.read(card_path)
        updated = str(meta.get("updated") or "") or None
        if meta.get("base_tree") and meta.get("head_tree"):  # the card's change, to replay without the card
            owns = meta.get("owns") or []
            add("trees", run, cid, str(meta["head_tree"]), ts=updated,
                trees={"base": str(meta["base_tree"]), "head": str(meta["head_tree"])},
                paths=[owns] if isinstance(owns, str) else owns)
        if meta.get("review_p"):
            add("gate", run, cid, "", ts=updated, level=meta.get("review"), p=float(meta.get("review_on_p") or meta["review_p"]),
                on=meta.get("review_on"))
        # what the main session did by hand, from the lines roster wrote into the card
        for when, what in re.findall(r"^- (\S+Z) (.*)$", card.section(body, "## Main session fixes"), re.M):
            add("fixed", run, cid, what, ts=when, what=what)
        for when, what in re.findall(r"^- (\S+Z) (.*)$", card.section(body, "## Done outside roster"), re.M):
            add("outside", run, cid, what, ts=when, what=what)
        for status, why in re.findall(r"^- roster: accepted by the main session as (\w+): (.*)$",
                                      card.section(body, card.BLOCKERS), re.M):
            add("accept", run, cid, why, ts=updated, status=status, why=why)
    return added


def _review_level(data: dict, cards_dir: Path, cid: str) -> str:
    """The level a dev card's review ran at, as a live run's staffing names it (`review judgment`),
    from the dev card as it is now; empty for a plan critique or a final review."""
    from .review import level_of

    base = re.sub(r"[.-]review(-[\w-]+)?$", "", cid)
    dev = cards_dir / f"{base}.md"
    if base == cid or not dev.is_file():
        return ""
    meta, body = card.read(dev)
    return f"review {level_of(data, meta, body)[0]}" if meta.get("role") == "dev" else ""


def _rounds(card_path: Path, runs: int) -> list[dict]:
    """What each of a review card's `runs` found, oldest first: the latest from its Result, the one
    before from its Previous review, unknown before that."""
    rounds = [{} for _ in range(runs)]
    if not card_path.is_file() or not runs:
        return rounds
    body = card.read(card_path)[1]
    rounds[-1] = findings(card.section(body, "## Result"))
    previous = card.section(body, "## Previous review")
    if previous and runs > 1:
        rounds[-2] = findings(previous)
    return rounds


# --- stats --------------------------------------------------------------------------------------

def estimate(events: list[dict], prices: dict | None) -> None:
    """A run whose engine gives no cost (Codex; Claude Code on a model it cannot price) gets one from
    its tokens when `prices` names its `provider/model` (USD per million tokens of `input`, `output`,
    `cache_read`, `cache_write`); it is marked `estimated`. Codex counts cached tokens inside its
    input, Claude Code apart from it."""
    for e in events:
        if e.get("cost") is not None:
            continue
        e["cost"] = priced(e.get("engine"), e.get("provider"), e.get("model"), e.get("tokens"), prices)
        if e["cost"] is not None:
            e["estimated"] = True


def priced(engine, provider, model, tokens, prices: dict | None) -> float | None:
    """USD for `tokens` at the price `prices` gives `provider/model`, or None when it gives none."""
    price = (prices or {}).get(f"{provider}/{model}")
    if not price or not isinstance(tokens, dict) or not tokens:
        return None
    fresh = (tokens.get("input") or 0) - (0 if engine == "claude" else tokens.get("cache_read") or 0)
    return (max(0, fresh) * price.get("input", 0) + (tokens.get("output") or 0) * price.get("output", 0)
            + (tokens.get("cache_read") or 0) * price.get("cache_read", 0)
            + (tokens.get("cache_write") or 0) * price.get("cache_write", 0)) / 1e6


def stats(project: Path | None = None, since: str | None = None, out=print, by: str | None = None,
          prices: dict | None = None) -> int:
    events = [e for e in read() if (not project or e["project"] == str(project.resolve()))
              and (not since or str(e.get("ts") or "") >= since)]
    estimate(events, prices)
    runs = [e for e in events if e["kind"] == "run"]
    if not runs:
        out(f"no runs in {path()}" + (" for that project" if project else "")
            + "; `roster stats --import` adds a project's runs from before the ledger")
        return 0
    out(f"{len(runs)} runs from {min(e['ts'] for e in runs)[:10]} to {max(e['ts'] for e in runs)[:10]} ({path()})")
    if by:
        return _by(out, runs, by)

    out("\nby project")
    _table(out, ["project", "runs", "hours", "cost"], [
        [Path(p).name, len(rs), f"{_hours(rs):.1f}", _money(rs)] for p, rs in _group(runs, "project")])

    out("\nby role and seat")
    rows = []
    for (role, seat), rs in sorted(_group(runs, lambda e: (e.get("role"), _seat(e))),
                                   key=lambda kv: -len(kv[1])):
        done = sum(e.get("status") == "done" for e in rs)
        rows.append([role, seat, len(rs), f"{100 * done / len(rs):.0f}%",
                     sum(e.get("status") == "blocked" for e in rs), sum(e.get("status") == "failed" for e in rs),
                     f"{_hours(rs) * 60 / len(rs):.1f}", _money(rs)])
    _table(out, ["role", "seat", "runs", "done", "blocked", "failed", "avg min", "cost"], rows)

    stuck = [e for e in runs if e.get("status") == "blocked"]
    if stuck:
        out("\nblocked runs, by why (from the worker's STATUS line; runs before this was kept have none)")
        rows = []
        for why, rs in sorted(_group(stuck, lambda e: blocked_kind(e.get("why"))), key=lambda kv: -len(kv[1])):
            example = next((e["why"] for e in reversed(rs) if e.get("why")), "")
            rows.append([why, len(rs), f"{_hours(rs) * 60 / len(rs):.1f}", example[:70]])
        _table(out, ["why", "runs", "avg min", "latest"], rows)

    reviews = [e for e in runs if e.get("role") in REVIEWING and e.get("verdict")]
    if reviews:
        out("\nreviews (rounds with a known verdict)")
        rows = []
        for kind, rs in _group(reviews, _review_kind):
            asked = sum(e["verdict"] in ("changes-requested", "revise") for e in rs)
            rows.append([kind, len(rs), f"{100 * asked / len(rs):.0f}%", sum(e.get("p0", 0) for e in rs),
                         sum(e.get("p1", 0) for e in rs), sum(e.get("p2", 0) for e in rs), _money(rs)])
        _table(out, ["review", "rounds", "asked changes", "P0", "P1", "P2", "cost"], rows)

    gates = {}  # a card's first gate: a later one reads the change after a fix round
    for g in sorted((e for e in events if e["kind"] == "gate"), key=lambda e: str(e.get("ts") or "")):
        gates.setdefault((g["project"], g["run"], g["card"]), g)
    if gates:
        _gate_table(out, gates, reviews)

    # how well a profile's seat descriptions seat cards: a card seated too low comes back for a fix
    cards = defaultdict(list)
    for e in runs:
        if e.get("role") in ("dev", "tester"):
            cards[(e["project"], e["run"], e["card"])].append(e)
    first = [(rs[0], rs) for rs in cards.values() if rs[0].get("tier")]
    if first:
        out("\ndev and tester cards by the seat they started in")
        rows = []
        for (profile, tier), group in sorted(_group(first, lambda f: (f[0].get("profile"), f[0]["tier"])),
                                             key=lambda kv: (str(kv[0][0]), kv[0][1])):
            fixed = sum(any(re.search(r"\(fix round \d+\)", str(e.get("staffing") or "")) for e in rs)
                        for _, rs in group)
            rows.append([profile, tier, len(group), f"{fixed} ({100 * fixed // len(group)}%)",
                         _money([e for _, rs in group for e in rs])])
        _table(out, ["profile", "first seat", "cards", "needed a fix round", "cost of all their runs"], rows)

    metered = [e for e in runs if e.get("quota")]
    if metered:
        out("\nsubscription quota: percent of the account's windows spent per run (alone: no other worker "
            "of the engine ran meanwhile)")
        rows = []
        for (role, seat), rs in sorted(_group(metered, lambda e: (e.get("role"), _seat(e))),
                                       key=lambda kv: -len(kv[1])):
            alone = [e for e in rs if e["quota"].get("alone")]
            rows.append([role, seat, len(rs), len(alone), _quota(alone, "5h"), _quota(alone, "week"),
                         _quota(rs, "5h", total=True), _quota(rs, "week", total=True)])
        _table(out, ["role", "seat", "runs", "alone", "avg 5h", "avg week", "all 5h", "all week"], rows)

    checks = defaultdict(int)
    for e in runs:
        for mark in ("OUTSIDE owns", "HEAD MOVED", "REPOSITORY GONE"):
            checks[mark] += mark in str(e.get("owns") or "")
    accepted = sum(e["kind"] == "accept" for e in events)
    fixed = sum(e["kind"] == "fixed" for e in events)
    outside = sum(e["kind"] == "outside" for e in events)
    out(f"\nroster checks: {checks['OUTSIDE owns']} outside owns, {checks['HEAD MOVED']} HEAD moved, "
        f"{checks['REPOSITORY GONE']} repository gone · {accepted} accepted · {fixed} main-session fixes"
        f" · {outside} done outside roster")
    return 0


BLOCKED_KINDS = [
    ("waiting", r"waiting on|wait for|ci run|pipeline|deploy"),
    ("question", r"\?|which|decide|confirm|ask|unclear|ambigu"),
    ("access", r"denied|refused|not allowed|permission|hook|guard|login|credential|key not set"),
    ("environment", r"not running|cannot reach|can't reach|connection|docker|cluster|port|network|timeout|"
                    r"no such|not installed|missing tool"),
    ("depends", r"depends on|needs card|after card|not done yet|blocked by"),
]


def blocked_kind(why) -> str:
    if not why:
        return "unknown"
    low = str(why).lower()
    return next((k for k, words in BLOCKED_KINDS if re.search(words, low)), "other")


def _week(ts: str) -> str:
    import datetime as dt
    year, week, _ = dt.date.fromisoformat(ts[:10]).isocalendar()
    return f"{year}-W{week:02d}"


def _by(out, runs: list[dict], by: str) -> int:
    """One line per run or per ISO week: what it ran, what it cost, how often a card's first review
    approved it (the measure of how good the first try is)."""
    key = (lambda e: f"{Path(e['project']).name}/{e['run']}") if by == "run" else (lambda e: _week(e["ts"]))
    first = {}
    for e in sorted(runs, key=lambda e: e["ts"]):
        if e.get("role") == "reviewer" and e.get("verdict") and "final-review" not in e["card"]:
            first.setdefault((e["project"], e["run"], re.sub(r"[.-]review(-[\w-]+)?$", "", e["card"])), e)
    rows = []
    for name, rs in sorted(_group(runs, key), key=lambda kv: min(e["ts"] for e in kv[1])):
        cards = {(e["project"], e["run"], e["card"]) for e in rs if e.get("role") in ("dev", "tester")}
        firsts = [f for f in first.values() if key(f) == name]
        approved = sum(f["verdict"] == "approve" for f in firsts)
        metered = [e for e in rs if e.get("quota")]
        rows.append([name, len(cards), len(rs), f"{_hours(rs):.1f}", _money(rs),
                     _quotas(metered, "agy"), _quotas(metered, "claude"),
                     f"{approved}/{len(firsts)} ({100 * approved // len(firsts)}%)" if firsts else "-"])
    _table(out, [by, "cards", "runs", "hours", "cost", "agy 5h / week", "claude 5h / week",
                 "first review approved"], rows)
    return 0


def _review_kind(e: dict) -> str:
    if e.get("role") == "advisor":
        return "plan critique"
    if ".final-review" in e["card"] or "-final-review" in e["card"]:
        return "final review"
    found = re.search(r"review (judgment|pattern)", str(e.get("staffing") or ""))
    return f"card, {found.group(1)}" if found else "card"


def _seat(e: dict) -> str:
    return f"{e.get('engine')}/{e.get('provider')}/{e.get('model')}" + (f":{e['effort']}" if e.get("effort") else "")


def _gate_table(out, gates: dict, reviews: list[dict]) -> None:
    """Each gated card by its first gate's p and level, the level its own review ran at (which the
    lead's `review:` line, a security or docs tag and the borderline band can raise), and whether a
    round of that review asked for changes. Asking for changes is what a review found, not whether
    the change needed a judgment review: the gate's p picks the reviewer, and the reviewer's level
    moves how often it asks."""
    own = defaultdict(list)
    for e in sorted(reviews, key=lambda e: str(e.get("ts") or "")):
        base = re.sub(r"[.-]review(-[\w-]+)?$", "", e["card"])
        if base != e["card"]:
            own[(e["project"], e["run"], base)].append(e)
    buckets = defaultdict(lambda: [0, 0])
    for key, g in gates.items():
        rs = own.get(key, [])
        ran = re.match(r"review (\w+)", str(rs[0].get("staffing") or "")) if rs else None
        at = ran.group(1) if ran else ("unknown" if rs else "no review")
        b = buckets[(min(int(g["p"] * 5), 4), g.get("level") or "?", at)]
        b[0] += 1
        b[1] += any(e["verdict"] == "changes-requested" for e in rs)
    out("\ngate risk (each card's first gate) against its own review; asking for changes is not the same "
        "as needing a judgment review")
    _table(out, ["gate p", "gate said", "reviewed at", "cards", "a round asked changes"], [
        [f"{i / 5:.1f}-{(i + 1) / 5:.1f}", said, at, n, "-" if at == "no review" else f"{c} ({100 * c / n:.0f}%)"]
        for (i, said, at), (n, c) in sorted(buckets.items())])


def _group(events: list[dict], key) -> list[tuple]:
    groups = defaultdict(list)
    for e in events:
        groups[key(e) if callable(key) else e.get(key)].append(e)
    return list(groups.items())


def _hours(events: list[dict]) -> float:
    return sum(e.get("seconds") or 0 for e in events) / 3600


def _money(events: list[dict]) -> str:
    priced = [e["cost"] for e in events if e.get("cost") is not None]
    guessed = sum(e["cost"] for e in events if e.get("estimated"))
    return (f"${sum(priced):.2f}" + (f" (~${guessed:.2f} from tokens)" if guessed else "")
            + (f" (+{len(events) - len(priced)} unpriced)" if len(priced) < len(events) else ""))


def _quota(events: list[dict], window: str, total: bool = False) -> str:
    """Percent of an agy window the runs spent: their average, or their sum (runs that overlapped
    each count what the account spent meanwhile, so a sum over them is an upper bound)."""
    events = [e for e in events if window in e["quota"]]
    if not events:
        return "-"
    spent = sum(e["quota"][window] for e in events)
    return f"{spent}%" if total else f"{spent / len(events):.1f}%"


def _quotas(events: list[dict], engine: str) -> str:
    mine = [e for e in events if e.get("engine") == engine]
    return f"{_quota(mine, '5h', total=True)} / {_quota(mine, 'week', total=True)}" if mine else "-"


def _table(out, head: list[str], rows: list[list]) -> None:
    cells = [head] + [[str(c) for c in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(head))]
    for r in cells:
        out("  " + "  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
