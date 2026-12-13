"""`roster lessons`: the mistakes that come back, across a project's runs, so the next one is stopped
by code (a project check, a lint, a hook) rather than by another review round.

It reads the findings of every review, plan critique and final review card under the project's
`.roster/runs/` (the Result and the "## Previous review" it kept), and what the main session fixed by
hand (`roster fixed` in the ledger). Each finding has a kind: the one the reviewer wrote
(`P1 [concurrency] …`, see roles/reviewer.md), or, for findings written before kinds existed, one
guessed from its words. A kind found in several runs is a lesson; the report names it with a few
examples and says what usually stops it.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from . import card, events

RESOLVED = re.compile(r"—\s*resolved\b", re.I)
FINDING_LINE = re.compile(r"^[-*]?\s*\**(P[012])\**\b[\s:—-]*(?:\[([a-z-]+)\])?\s*(.+)$", re.M)

# words that name a kind, for findings written before reviewers wrote one; first match wins
GUESS = [
    ("security", r"\b(inject\w*|xss|csrf|auth\w*|token|secret|password|permission|traversal|open redirect|"
                 r"untrusted|sanitiz\w*|leak\w*)\b|quyền|lộ "),
    ("data", r"data loss|corrupt\w*|\btruncate\b|restore\w* (the )?(whole )?table|toàn bộ bảng|"
             r"\boverwrit\w*|destructive|mất dữ liệu|xóa dòng|xoá dòng"),
    ("concurrency", r"\b(deadlock|race|locks?|locking|transactions?|concurren\w*|idempoten\w*|atomic\w*)\b|"
                    r"for update|for share|giao dịch|\bkhoá\b|\bkhóa\b"),
    ("query", r"\b(index(es)?|full scan|explain|n\+1|slow query|dependent subquery|reader|writer|replica)\b|"
              r"chỉ mục"),
    ("contract", r"\b(breaking|consumers?|dto|openapi|proto)\b|response (shape|field)|api contract|schema change"),
    ("test", r"cannot fail|can't fail|never fails|always (passes|exits? 0)|\bflaky\b|\bpipefail\b|"
             r"không thể fail|luôn (qua|pass)"),
    ("docs", r"\b(stale|outdated|jsdoc|readme|adr|runbook|docs?|documentation|wording)\b|comment (says|claims)|"
             r"tài liệu"),
    ("ops", r"\b(docker|kubectl|helm|terraform|workflow|ci|makefile|deploy|compose|dotenv)\b"),
    ("style", r"\b(format\w*|prettier|naming|indent\w*|typo)\b|line (length|width)|over \d+ (chars|characters)"),
    ("errors", r"\b(unhandled|swallow\w*|catch|fallback|timeout)\b|error handling"),
    ("scope", r"outside (the )?(card|owns|scope)|not in (the )?spec|ngoài phạm vi"),
]
STOPS = {
    "security": "a review at judgment level (tag the card `security`); a lint only for one exact API",
    "data": "a hook or check that refuses DELETE/UPDATE without a WHERE on owned ids in scripts",
    "concurrency": "a check that flags new shared locks or calls out of a transaction; the rest is review",
    "query": "an EXPLAIN check in the smoke run (no `type: ALL` on big tables)",
    "contract": "a contract test or schema diff in `checks` (oasdiff, buf breaking)",
    "logic": "a test of the edge case: a red-before-green check in the card's evidence",
    "errors": "a test of the failure path in the card's evidence",
    "test": "roster's evidence-script check, and checks that fail on the base tree first",
    "docs": "a check for the drift a script can see (a count, a name, a path that must exist)",
    "style": "the formatter or linter in `checks`, or `limits`",
    "scope": "owns and the plan's `after:` (roster checks both)",
    "ops": "a grep in `checks` for the command rule the project's AGENTS.md states",
    "plan-order": "roster's plan check (`after:` for shared paths, the final check last)",
    "plan-dod": "a plan check for the DoD pattern (a grep without `^+`, a direct `go test`)",
    "plan-card": "the lead's `## Definitions` (cards point to them, never restate them)",
    "plan-spec": "a sharper lead Goal; nothing a script can do",
}


def kind_of(label: str | None, text: str) -> str:
    if label:
        return label if label in events.LABELS else "other"
    return _guess(text) or "logic"


def _guess(text: str) -> str | None:
    """The kind the words of a finding name, or None: then it is `logic` only for want of another."""
    low = text.lower()
    return next((k for k, words in GUESS if re.search(words, low)), None)


def review_findings(project: Path) -> list[dict]:
    """Every finding of the project's review cards: run, card, severity, kind, text."""
    out = []
    for path in sorted((project / ".roster" / "runs").glob("*/cards/*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        if meta.get("role") not in events.REVIEWING:
            continue
        run = path.parent.parent.name
        seen = set()
        for section in ("## Result", "## Previous review"):
            lines = list(FINDING_LINE.finditer(card.section(body, section)))
            named = any(m.group(2) for m in lines)
            for m in lines:
                severity, label, text = m.group(1), m.group(2), m.group(3).strip()
                if text in seen or RESOLVED.search(text[:200]) or (named and not label):
                    continue  # a later round restating an earlier finding as fixed: no new one
                seen.add(text)
                out.append({"run": run, "card": path.stem, "severity": severity,
                            "kind": kind_of(label, text), "guessed": not label,
                            "unnamed": not label and not _guess(text), "text": text})
    return out


def main_fixes(project: Path) -> list[dict]:
    """What the main session fixed by hand after a review (`roster fixed`): corrections too."""
    return [{"run": e.get("run"), "card": e.get("card"), "severity": "fix", "kind": kind_of(None, str(e.get("what"))),
             "guessed": True, "unnamed": not _guess(str(e.get("what"))), "text": str(e.get("what")),
             "minor": bool(re.search(r"\bP2\b", str(e.get("what"))[:30]))}
            for e in events.read() if e.get("kind") == "fixed" and e.get("project") == str(project.resolve())]


def lessons(project: Path, since: str | None = None, min_runs: int = 2, shown: int = 3, out=print) -> int:
    project = project.resolve()
    found = [f for f in review_findings(project) + main_fixes(project) if not since or (f["run"] or "") >= since]
    if not found:
        out(f"no review findings under {project / '.roster' / 'runs'}")
        return 0
    by_kind = defaultdict(list)
    for f in found:
        by_kind[f["kind"]].append(f)
    runs = len({f["run"] for f in found})
    guessed = sum(f["guessed"] for f in found)
    out(f"{len(found)} findings and main-session fixes in {runs} runs of {project.name}"
        + (f" ({guessed} with a kind guessed from their words)" if guessed else ""))
    rows = []
    for kind, fs in by_kind.items():
        in_runs = {f["run"] for f in fs}
        sev = defaultdict(int)
        for f in fs:
            sev[f["severity"]] += 1
        rows.append((len(in_runs), kind, fs, sev))
    rows.sort(key=lambda r: (-(r[3]["P0"] * 4 + r[3]["P1"] * 2 + r[3]["P2"] + r[3]["fix"]), r[1]))
    out(f"\n{'kind':12} {'runs':>4} {'P0':>4} {'P1':>4} {'P2':>5} {'fixed':>5}")
    for n, kind, fs, sev in rows:
        out(f"{kind:12} {n:>4} {sev['P0']:>4} {sev['P1']:>4} {sev['P2']:>5} {sev['fix']:>5}")
    lessons_ = [r for r in rows if r[0] >= min_runs and (r[3]["P0"] or r[3]["P1"] or r[3]["fix"])]
    if lessons_:
        out(f"\nlessons: kinds with a P0, P1 or a hand fix in {min_runs} runs or more, worst first")
    for n, kind, fs, sev in lessons_:
        out(f"\n{kind} — in {n} runs · what usually stops it: {STOPS.get(kind, 'look at the examples')}")
        worst = sorted(fs, key=lambda f: ("P0", "P1", "fix", "P2").index(f["severity"]))
        for f in worst[:shown]:
            out(f"  {f['severity']} {f['run']}/{f['card']}: {f['text'][:150]}")
    return 0


def retro(project: Path, run: str, out=print) -> int:
    """`roster retro <run>`: what one run cost and found, and which of its mistakes came back from
    earlier runs (a lesson the project has not turned into a check yet)."""
    project = project.resolve()
    ledger = [e for e in events.read() if e.get("project") == str(project) and e.get("run") == run]
    runs = [e for e in ledger if e.get("kind") == "run"]
    if not runs:
        out(f"no runs of {run} in the ledger")
        return 0
    cards = (project / ".roster" / "runs" / run / "cards")
    roles = defaultdict(set)
    for path in cards.glob("*.md"):
        try:
            roles[card.read(path)[0].get("role")].add(path.stem)
        except card.CardError:
            continue
    priced = [e["cost"] for e in runs if e.get("cost") is not None]
    out(f"# Retro {run}\n")
    out(f"- cards: {len(roles['dev'])} dev, {len(roles['tester'])} tester, {len(roles['human'])} human; "
        f"{len(runs)} worker runs, {sum(e.get('seconds') or 0 for e in runs) / 3600:.1f} h, ${sum(priced):.2f}"
        + (f" (+{len(runs) - len(priced)} unpriced)" if len(priced) < len(runs) else ""))
    work = [e for e in runs if e.get("role") in ("dev", "tester")]
    rounds = defaultdict(int)
    for e in work:
        rounds[e["card"]] = max(rounds[e["card"]], int(e.get("attempts") or 0))
    fixed_rounds = sorted(c for c, n in rounds.items() if n > 1)
    out(f"- cards that needed a fix round: {len(fixed_rounds)} of {len(rounds)}"
        + (f" ({', '.join(fixed_rounds)})" if fixed_rounds else ""))
    critiques = [e for e in runs if e.get("role") == "advisor"]
    if critiques:
        asked = sum(e.get("verdict") in ("revise", "changes-requested") for e in critiques)
        out(f"- plan critique: {len(critiques)} rounds, {asked} asked for changes")
    missed = sum(e.get("missed_earlier") or 0 for e in runs)
    brought = sum(e.get("from_fix") or 0 for e in runs)
    if missed or brought:
        # a line that did not change since the round before was there to be found then: many such
        # findings say a seat reviews in instalments, not that the fixes break things
        out(f"- later review rounds: {missed} findings on lines the round before had read unchanged, "
            f"{brought} on lines a fix changed")
    blocked = [e for e in runs if e.get("status") == "blocked"]
    if blocked:
        out(f"- blocked {len(blocked)} times: " + "; ".join(f"{e['card']} ({(e.get('why') or '?')[:70]})"
                                                          for e in blocked[:5]))
    fixes = [e for e in ledger if e.get("kind") == "fixed"]
    accepts = [e for e in ledger if e.get("kind") == "accept"]
    if fixes or accepts:
        out(f"- main session: {len(fixes)} fixes by hand, {len(accepts)} accepted")
    mine = [f for f in review_findings(project) + main_fixes(project) if f["run"] == run]
    before = [f for f in review_findings(project) + main_fixes(project) if (f["run"] or "") < run
              and f["severity"] in ("P0", "P1", "fix")]
    if mine:
        out("\n## Findings by kind\n")
        kinds = defaultdict(list)
        for f in mine:
            kinds[f["kind"]].append(f)
        for kind, fs in sorted(kinds.items(), key=lambda kv: -len(kv[1])):
            sev = defaultdict(int)
            for f in fs:
                sev[f["severity"]] += 1
            out(f"- {kind}: " + ", ".join(f"{n} {s}" for s, n in sorted(sev.items())))
        # a finding whose words named no kind sits in `logic` for want of another, and a hand fix of
        # a P2 is no serious mistake: neither makes a mistake that came back
        serious = defaultdict(list)
        for f in mine:
            if f["severity"] in ("P0", "P1", "fix") and not f["unnamed"] and not f.get("minor"):
                serious[f["kind"]].append(f)
        earlier = defaultdict(list)
        for f in before:
            if not f["unnamed"] and not f.get("minor"):
                earlier[f["kind"]].append(f)
        back = sorted(k for k in serious if earlier[k])
        if back:
            out("\n## Came back from earlier runs (turn into a check?)\n")
            for k in back:
                out(f"- {k}: also in {len({f['run'] for f in earlier[k]})} earlier runs · "
                    f"a usual stop for this kind: {STOPS.get(k, 'look at the findings')}")
                # the findings themselves: one kind is not one mistake, the reader judges
                f = serious[k][0]
                out(f"    this run: {f['severity']} {f['card']}: {f['text'][:150]}")
                f = earlier[k][-1]
                out(f"    earlier: {f['severity']} {f['run']}/{f['card']}: {f['text'][:150]}")
    return 0
