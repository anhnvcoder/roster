"""`roster watch [run]`: one line for each change in a run's cards while it works (a card started,
finished with its verdict or gate, stopped blocked and why), and every few minutes a line for each
card still running with what its worker is doing now. The main session runs it under a monitor
and tells the user each line, so nobody has to ask how the run is going."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from . import active, card, runner
from .config import Config
from .status import run_dir_of

TAIL_BYTES = 200_000  # the end of a log holds the worker's latest calls


def watch(cfg: Config, run: str | None = None, every: float = 600, poll: float = 20, out=print,
          rounds: int | None = None, clock=time.time, sleep=time.sleep) -> int:
    """Print the changes until stopped (`rounds` bounds the polls, for tests)."""
    run_dir = run_dir_of(cfg, run)
    seen = _states(cfg, run_dir)
    counts: dict[str, int] = {}
    for state in seen.values():
        counts[state[0]] = counts.get(state[0], 0) + 1
    out(f"watching {run_dir.name}: " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
    beat = clock()
    done = 0
    while rounds is None or done < rounds:
        sleep(poll)
        done += 1
        now = _states(cfg, run_dir)
        for stem, state in now.items():
            if seen.get(stem) != state:
                out(_line(stem, state))
        seen = now
        if clock() - beat >= every:
            beat = clock()
            for stem, state in now.items():
                if state[0] == "doing":
                    out(f"{stem} still running · {_minutes(cfg, run_dir, stem)} · now: {_doing(run_dir, stem)}")
    return 0


def _states(cfg: Config, run_dir: Path) -> dict[str, tuple[str, str]]:
    """Each card's status and what it came to (verdict, gate, the first blocker). A worker marks its
    card before its run ends: until roster has checked it (its limits, which may send it back once,
    and the gate), the card is still `doing`."""
    states = {}
    live = active.running_cards(cfg.project_root)
    for path in sorted((run_dir / "cards").glob("*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        status = str(meta.get("status"))
        if status in runner.FINISHED and str(runner.rel(path, cfg.project_root)) in live:
            status = "doing"
        result = card.section(body, "## Result")
        if status == "done" and meta.get("role") in ("reviewer", "advisor"):
            found = re.search(r"^Verdict:\s*(\S+)", result, re.M)
            severe = len(runner.OPEN_FINDING.findall(result))
            what = (found.group(1) if found else "done") + (f", {severe} P0/P1" if severe else "")
        elif status == "doing":  # a gate line its tester has just written is news once the run ends
            what = ""
        elif meta.get("role") == "tester" and runner.gate_of(body):
            what = f"gate {runner.gate_of(body)}"
        elif status in ("blocked", "failed"):
            blockers = [ln[2:].strip() for ln in card.section(body, card.BLOCKERS).splitlines()
                        if ln.startswith("- ") and not ln.startswith("- Assumed")]
            what = blockers[-1][:160] if blockers else ""
        else:
            what = ""
        states[path.stem] = (status, what)
    return states


def _line(stem: str, state: tuple[str, str]) -> str:
    status, what = state
    if status == "doing":
        return f"{stem} started"
    return f"{stem} {status}" + (f": {what}" if what else "")


def _minutes(cfg: Config, run_dir: Path, stem: str) -> str:
    entry = active.directory(cfg.project_root) / f"{run_dir.name}--{stem}.json"
    try:
        start = json.loads(entry.read_text())["start"]
    except (OSError, ValueError, KeyError):
        return "?"
    return f"{(time.time() - start) / 60:.0f} min"


def _doing(run_dir: Path, stem: str) -> str:
    """The worker's latest call, from the end of its log: the command it runs or the file it edits."""
    log = run_dir / "logs" / f"{stem}.log"
    try:
        with open(log, "rb") as fh:
            fh.seek(max(0, log.stat().st_size - TAIL_BYTES))
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return "?"
    calls = runner.tool_inputs(tail) + runner.codex_calls(tail) + runner.agy_calls(tail)
    if not calls:
        return "thinking"
    tool, what, _ = calls[-1]
    what = " ".join(what.split())
    return f"{tool} {what[:100]}".strip()
