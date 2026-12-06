"""What an agy (Antigravity CLI) card spent of the account's Gemini quota.

agy prints no cost or tokens; `agy usage` says what is left of the five-hour and the weekly window
in whole percent. roster reads it before and after an agy worker and keeps the difference. The
quota belongs to the account, not to the card: another agy process running meanwhile (another
card, the user's own session) spends from the same windows, so such a run is marked not alone and
its share is an upper bound. A window that reset meanwhile gives no figure.
"""
from __future__ import annotations

import re
import subprocess

ROW = re.compile(r"^Gemini Models\t(Weekly|Five Hour) Limit Remaining\t(\d+)%", re.M)
WINDOWS = {"Five Hour": "5h", "Weekly": "week"}


def left() -> dict | None:
    """{"5h": 62, "week": 85}: percent left now, or None when `agy usage` does not say."""
    try:
        proc = subprocess.run(["agy", "usage"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = {WINDOWS[name]: int(pct) for name, pct in ROW.findall(proc.stdout)}
    return found if len(found) == len(WINDOWS) else None


def others_running() -> bool:
    """An agy process is running now (the worker itself has exited by the time this is asked)."""
    proc = subprocess.run(["pgrep", "-x", "agy"], capture_output=True, text=True)
    return bool(proc.stdout.strip())


def spent(before: dict | None, after: dict | None, alone: bool) -> dict | None:
    """{"5h": 3, "week": 1, "left_5h": 62, "left_week": 85, "alone": True}, or None when either
    reading is missing or a window reset meanwhile (more left after than before)."""
    if not before or not after or any(after[k] > before[k] for k in WINDOWS.values()):
        return None
    return {**{k: before[k] - after[k] for k in WINDOWS.values()},
            **{f"left_{k}": after[k] for k in WINDOWS.values()}, "alone": alone}


def note(used: dict | None) -> str:
    """`agy 5h −3% week −1%`, with `(shared)` when another agy ran meanwhile."""
    if not used:
        return ""
    return f"agy 5h −{used['5h']}% week −{used['week']}%{'' if used['alone'] else ' (shared)'}"
