"""What a card spent of a subscription's quota: an agy (Antigravity CLI) account's Gemini windows,
and a Claude or ChatGPT (Codex) subscription's five-hour and weekly windows.

agy prints no cost or tokens; `agy usage` says what is left of the five-hour and the weekly window
in whole percent. roster reads it before and after an agy worker and keeps the difference. The
quota belongs to the account, not to the card: another agy process running meanwhile (another
card, the user's own session) spends from the same windows, so such a run is marked not alone and
its share is an upper bound. A window that reset meanwhile gives no figure. A window starts at
the first request after it was last full, so when it is full again is known only once spent.

Claude Code itself prints a `rate_limit_event` in its stream-json output (no extra call, nothing
read from its login): the windows it names (`five_hour`, `seven_day`), each with its utilization
and refill instant. roster takes the first and the last of a run. The first comes after the first
answer, so that answer's share is not counted; the main session and other Claude workers spend from
the same subscription, so a Claude figure is alone only when no other `claude` process ran.

Codex writes the same into its own session file (`$CODEX_HOME/sessions/**/rollout-*-<thread>.jsonl`,
`token_count` events, `rate_limits.primary` / `.secondary`); its `--json` stream has none. A window
is named by its `window_minutes` (300: 5h, 10080: week), not by its slot: a plan with only a weekly
window has it as `primary`, and a plan with no limit has neither.

Extra reviewers (a second family nobody asked for by name) sit only on a subscription with quota to
spare (`tight`): the main work goes first.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path

from . import events

ROW = re.compile(r"^Gemini Models\t(Weekly|Five Hour) Limit Remaining\t(\d+)%\t(\S+)", re.M)
WINDOWS = {"Five Hour": "5h", "Weekly": "week"}
CLAUDE_WINDOWS = {"five_hour": "5h", "seven_day": "week"}
CODEX_WINDOWS = {300: "5h", 10080: "week"}
WEEK = 7 * 24 * 3600
SESSIONS_READ = 20  # Codex session files looked through for the last one that names its windows


def _usage() -> list[tuple[str, str, str]]:
    try:
        proc = subprocess.run(["agy", "usage"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return ROW.findall(proc.stdout)


def left() -> dict | None:
    """{"5h": 62, "week": 85}: percent left now, or None when `agy usage` does not say."""
    found = {WINDOWS[name]: int(pct) for name, pct, _ in _usage()}
    return found if len(found) == len(WINDOWS) else None


def refills() -> str:
    """`5h 12% full at 13:26, week 98% full at Sun 13/12 08:26` (local time), or "" when unknown."""
    parts = []
    for name, pct, at in sorted(_usage(), key=lambda row: list(WINDOWS).index(row[0])):
        try:
            when = dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone()
        except ValueError:
            continue
        if when.year < 2000:  # a window never used gives no time
            continue
        parts.append(f"{WINDOWS[name]} {pct}% full at {_shown(when)}")
    return ", ".join(parts)


def others_running(engine: str = "agy") -> bool:
    """A process of the engine is running now (the worker itself has exited by the time this is asked)."""
    proc = subprocess.run(["pgrep", "-x", engine], capture_output=True, text=True)
    return bool(proc.stdout.strip())


def claude_windows(event: dict, seen: dict) -> None:
    """Fold one Claude `rate_limit_event` into `seen`: {"week": [first %, last %, refill epoch]}."""
    windows = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
    for name, short in CLAUDE_WINDOWS.items():
        w = windows.get(name) or {}
        if w.get("utilization") is not None:
            _fold(seen, short, w["utilization"] * 100, w.get("resetsAt"))


def codex_windows(thread_id: str | None, seen: dict) -> str | None:
    """Fold what Codex's own session file of `thread_id` says of its windows into `seen`; return the
    model it names (its `--json` stream names none)."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    files = sorted((home / "sessions").rglob(f"rollout-*-{thread_id}.jsonl")) if thread_id else []
    return _codex_file(files[-1], seen) if files else None


def _codex_file(path: Path, seen: dict) -> str | None:
    model = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if '"turn_context"' in line or '"rate_limits"' in line:
            try:
                payload = json.loads(line).get("payload") or {}
            except ValueError:
                continue
            model = payload.get("model") or model
        if '"rate_limits"' not in line:
            continue
        limits = payload.get("rate_limits") or {}
        for slot in ("primary", "secondary"):
            w = limits.get(slot) or {}
            short = CODEX_WINDOWS.get(w.get("window_minutes"))
            if short and w.get("used_percent") is not None:
                _fold(seen, short, w["used_percent"], w.get("resets_at"))
    return model


def _fold(seen: dict, short: str, used: float, at) -> None:
    pct = round(used)
    seen[short] = [seen[short][0] if short in seen else pct, pct, at]


def windows_spent(seen: dict, alone: bool) -> dict | None:
    """What a Claude or Codex run spent, in the shape of `spent`, for the windows its output named."""
    used = {k: last - first for k, (first, last, _) in seen.items() if last >= first}
    if not used:
        return None
    resets = {k: seen[k][2] for k in used if seen[k][2]}
    return {**used, **{f"left_{k}": 100 - seen[k][1] for k in used}, "alone": alone,
            **({"resets": resets} if resets else {})}


def windows_refills(seen: dict) -> str:
    """`week 0% full at Sun 13/12 08:26` from the last event, or ""."""
    return ", ".join(f"{k} {100 - last}% full at {_shown(dt.datetime.fromtimestamp(at).astimezone())}"
                     for k, (_, last, at) in seen.items() if at)


def windows_left(engine: str) -> dict:
    """{"5h": (62, 1798121796), "week": (85, 1798349435)}: percent left of each window of the engine's
    subscription and when it is full again (epoch, None when not known), as last seen: agy says it now,
    Codex in its newest session file, Claude in the ledger's last run. {} when nothing says."""
    if engine == "agy":
        rows = {}
        for name, pct, at in _usage():
            try:
                when = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
            except ValueError:
                when = None
            rows[WINDOWS[name]] = (int(pct), when.timestamp() if when and when.year >= 2000 else None)
        return rows
    seen: dict = {}
    if engine == "codex":
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        files = sorted((home / "sessions").rglob("rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
        for path in files[:SESSIONS_READ]:
            _codex_file(path, seen)
            if seen:
                break
        found = {k: (100 - last, at) for k, (_, last, at) in seen.items()}
    else:
        last = next((e["quota"] for e in reversed(events.read())
                     if e.get("kind") == "run" and e.get("engine") == engine and e.get("quota")), {})
        found = {k: (last[f"left_{k}"], (last.get("resets") or {}).get(k)) for k in WINDOWS.values()
                 if f"left_{k}" in last and (last.get("resets") or {}).get(k)}  # with no refill time it may be long past
    now = dt.datetime.now().timestamp()
    return {k: (100, None) if at and at <= now else (left, at) for k, (left, at) in found.items()}


def tight(windows: dict) -> str | None:
    """Why a subscription has nothing to spare for an extra reviewer, or None when it has: at least
    30% of its five hours (one long review takes up to a quarter), and of its week at least half, or
    no less than the share of the week still to go (what is left would go unused). Under 10% of the
    week is never spare. Windows nobody reported do not hold a reviewer back."""
    short, at = windows.get("5h", (100, None))
    if short < 30:
        return _left_text("5h", short, at)
    week, at = windows.get("week", (100, None))
    to_go = 100 * (at - dt.datetime.now().timestamp()) / WEEK if at else 100
    return _left_text("week", week, at) if week < 10 or (week < 50 and week < to_go) else None


def _left_text(window: str, left: int, at: float | None) -> str:
    return f"{window} {left}% left" + (f", full at {_shown(dt.datetime.fromtimestamp(at).astimezone())}" if at else "")


def report(out=print) -> int:
    """`roster quota`: what is left of each subscription, and whether it can carry extra reviewers."""
    for engine in ("claude", "codex", "agy"):
        windows = windows_left(engine)
        if not windows:
            out(f"{engine}: not known (not logged in, or no run has reported it yet)")
            continue
        why = tight(windows)
        shown = " · ".join(_left_text(k, *windows[k]) for k in WINDOWS.values() if k in windows)
        out(f"{engine}: {shown} → " + ("no quota to spare: main work only" if why else "quota to spare"))
    return 0


def _shown(when: dt.datetime) -> str:
    return f"{when:%H:%M}" if when.date() == dt.datetime.now().astimezone().date() else f"{when:%a %d/%m %H:%M}"


def spent(before: dict | None, after: dict | None, alone: bool) -> dict | None:
    """{"5h": 3, "week": 1, "left_5h": 62, "left_week": 85, "alone": True}, or None when either
    reading is missing or a window reset meanwhile (more left after than before)."""
    if not before or not after or any(after[k] > before[k] for k in WINDOWS.values()):
        return None
    return {**{k: before[k] - after[k] for k in WINDOWS.values()},
            **{f"left_{k}": after[k] for k in WINDOWS.values()}, "alone": alone}


def percent(pct: int) -> str:
    """A whole-percent drop as a person reads it: under one percent is not nothing."""
    return f"−{pct}%" if pct else "<1%"


def spent_text(cost: float | None, used: dict, estimated: bool = False) -> str:
    """`$0.46 · claude week <1%`, `agy 5h −4% week −1%`, or `—`, from a cost and
    {engine: {"5h": 4, "week": 1}}: money where the engine reports it, quota where it does.
    `~$0.01` when some of the cost is estimated from `prices`."""
    parts = [f"{'~' if estimated else ''}${cost:.2f}"] if cost is not None else []
    parts += [f"{engine} " + " ".join(f"{w} {percent(q[w])}" for w in ("5h", "week") if w in q)
              for engine, q in sorted(used.items())]
    return " · ".join(parts) or "—"


def note(used: dict | None, engine: str = "agy") -> str:
    """`agy 5h −3% week −1%`, with `(shared)` when another worker of the engine ran meanwhile."""
    if not used:
        return ""
    windows = " ".join(f"{k} {percent(used[k])}" for k in ("5h", "week") if k in used)
    return f"{engine} {windows}{'' if used['alone'] else ' (shared)'}"
