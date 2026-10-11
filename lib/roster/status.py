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

from . import active, card, runner
from .config import Config, ConfigError

HEADER = re.compile(r"^# roster run \S+ \S+ · (\S+) \(profile [^)]*\) · (\S+)$")
HOP = re.compile(r"^# fallback: \S+ → (\S+) · reason:")
END = re.compile(r"^# roster: \w+ after (\d+)s$")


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


def card_line(run_dir: Path, path: Path) -> tuple[str, float, float | None]:
    meta, body = card.read(path)
    cid = str(meta.get("id") or path.stem)
    head = f"{cid:16} {str(meta.get('role')):8} {str(meta.get('status')):7} attempts {meta.get('attempts', 0)}"
    log = run_dir / "logs" / f"{cid}.log"
    if not log.is_file():
        return f"{head} · not run", 0.0, None
    text = log.read_text(encoding="utf-8", errors="replace")
    runs = re.split(r"(?m)^(?=# roster run )", text)
    runs = [r for r in runs if r.strip()]
    label, minutes, cost = "?", 0.0, None
    for i, chunk in enumerate(runs):
        lines = chunk.splitlines()
        match = HEADER.match(lines[0])
        label = match.group(1) if match else "?"
        for line in lines:
            hop = HOP.match(line)
            if hop:
                label = hop.group(1)
        end = next((m for m in map(END.match, reversed(lines)) if m), None)
        if end:
            minutes += int(end.group(1)) / 60
        elif match and i == len(runs) - 1:  # still running, or a log from before end lines
            started = dt.datetime.strptime(match.group(2), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
            minutes += (log.stat().st_mtime - started.timestamp()) / 60
        last = run_dir / "logs" / f"{cid}.last.txt" if i == len(runs) - 1 else Path("/nonexistent")
        output = runner.read_output(label.split("/")[0], chunk, last)
        if output.cost_usd is not None:
            cost = (cost or 0) + output.cost_usd
    if len(runs) > 1:
        head += f" ({len(runs)} runs)"
    parts = [head, label]
    if meta.get("staffing"):
        parts.append(str(meta["staffing"]))
    if meta.get("review"):
        parts.append(f"gate {meta['review']} {meta.get('review_p', '')}".rstrip())
    parts.append(f"{minutes:.1f} min")
    parts.append(f"${cost:.2f}" if cost is not None else "$?")
    if meta.get("status") in ("blocked", "failed"):
        # why roster failed the card comes first; otherwise the worker's first blocker
        listed = [ln[2:] for ln in card.section(body, card.BLOCKERS).splitlines() if ln.startswith("- ")]
        first = next((ln for ln in listed if ln.startswith("roster:")), listed[0] if listed else "")
        if first:
            parts.append(f"blocker: {first[:90]}")
    return " · ".join(parts), minutes, cost


def status(cfg: Config, run: str | None = None, out=print) -> int:
    run_dir = run_dir_of(cfg, run)
    cards = sorted((run_dir / "cards").glob("*.md"))
    profile = runner.run_profile(run_dir / "cards" / "x.md")
    if isinstance(profile, list):
        profile = " → ".join(profile)
    out(f"run {run_dir.name} · {len(cards)} cards" + (f" · profile {profile} (run.json)" if profile else ""))
    minutes = cost = 0.0
    counts: dict[str, int] = {}
    for path in cards:
        line, m, c = card_line(run_dir, path)
        out(f"  {line}")
        minutes += m
        cost += c or 0
        status_ = str(card.read(path)[0].get("status"))
        counts[status_] = counts.get(status_, 0) + 1
    out(f"total {minutes:.1f} min of worker time · ${cost:.2f} · "
        + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
    for lead in final_review_missing(run_dir / "cards", cfg.project_root):
        out(f"final review not run: roster review {lead} --final")
    late = changed_after_run(cfg.project_root, run_dir)
    if late:
        out(f"changed after the run's last card ended (no card, no review): {', '.join(late)}")
    return 0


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


def changed_after_run(root: Path, run_dir: Path) -> list[str]:
    """Uncommitted files changed after the run's last card ended: work that no card did and no
    review saw (roster's own files left out). Nothing while a card of the run still runs."""
    end = last_card_end(root, run_dir)
    if end is None:
        return []
    late = []
    for repo in runner.git_repos(root, []):
        try:
            paths = runner.status_paths(repo)
        except subprocess.CalledProcessError:
            continue
        for path in paths:
            rel = os.path.relpath(path, root)
            if rel.startswith(".roster/") or rel == ".roster.json":
                continue
            if path.is_file() and path.stat().st_mtime > end + 2:  # the log's times are whole seconds
                late.append(rel)
    return sorted(late)


def final_review_missing(cards_dir: Path, root: Path) -> list[Path]:
    """Lead cards whose planned cards are all done while no final review of the run is."""
    metas = {p: card.read(p)[0] for p in sorted(cards_dir.glob("*.md")) if not runner.REVIEW_CARD.search(p.stem)}
    planned = [m for m in metas.values() if m.get("role") in runner.PLANNED_ROLES]
    if not planned or any(m.get("status") != "done" for m in planned):
        return []
    return [runner.rel(p, root) for p, m in metas.items() if m.get("role") == "lead"
            and not any(card.read(r)[0].get("status") == "done"
                        for r in cards_dir.glob(f"{p.stem}-final-review*.md"))]
