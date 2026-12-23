"""Cards running at the same time in one project.

Every run registers its card and `owns` in `.roster/active/` for as long as it runs. A card is
refused while another one that owns an overlapping path (or the same card) is running, and when
a run ends, the paths owned by every card that ran alongside it are not counted as changed
outside its `owns`: those changes are theirs, and their own check covers them. A change outside
every card's `owns` is still blamed on each card that was running, unless a card alongside asked
its tools to change it and this card's worker never named it.

What a card `uses` (a cluster, a compose stack, a heavy build: names the project lists in
`resources`) lives outside the project, so it is held machine-wide: a card is refused while a
card of any project or worktree on this machine holds one of the same names.
"""
from __future__ import annotations

import fcntl
import functools
import json
import os
import re
import subprocess
import time
from contextlib import contextmanager
from fnmatch import fnmatch
from pathlib import Path

KEEP_SECONDS = 24 * 3600  # ended entries are kept this long, for runs that overlapped them


def directory(root: Path) -> Path:
    path = root / ".roster" / "active"
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def lock(root: Path):
    """Held while checking and registering, so two runs starting together cannot both pass."""
    with open(directory(root) / ".lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


@functools.cache
def _booted() -> float:
    """When this machine last started (0 when unknown)."""
    try:
        with open("/proc/stat", encoding="utf-8") as fh:
            return next(float(line.split()[1]) for line in fh if line.startswith("btime "))
    except (OSError, StopIteration, ValueError):
        pass
    try:
        out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0
    found = re.search(r"\bsec = (\d+)", out)
    return float(found.group(1)) if found else 0.0


def _alive(pid: int, start: float) -> bool:
    """Whether the run that registered at `start` under `pid` still runs. A run registered before
    the machine last started is gone, whatever process holds that pid now (after a crash or a
    reboot its entry was never closed)."""
    if start < _booted():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _entries(root: Path) -> list[tuple[Path, dict]]:
    """Every entry, with a dead process's unfinished run ended when its file was last written."""
    out = []
    for path in directory(root).glob("*.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if entry.get("end") is None and not _alive(entry.get("pid", 0), entry.get("start", 0)):
            entry["end"] = path.stat().st_mtime
        out.append((path, entry))
    return out


def _write(path: Path, entry: dict) -> None:
    """Write an entry whole: a run alongside that reads it meanwhile sees the old one or the new
    one, never an empty file it skips (and then blames on itself what this card changed)."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(entry), encoding="utf-8")
    os.replace(tmp, path)


def overlap(a: str, b: str) -> bool:
    a, b = a.removeprefix("./").rstrip("/"), b.removeprefix("./").rstrip("/")
    return (a == b or a.startswith(b + "/") or b.startswith(a + "/")
            or fnmatch(a, b) or fnmatch(b, a))


def running(root: Path, card_rel: str) -> bool:
    """Whether a live roster process runs this card now."""
    return card_rel in running_cards(root)


def running_cards(root: Path) -> set[str]:
    """The cards a live roster process runs now."""
    return {entry["card"] for _, entry in _entries(root) if entry.get("end") is None}


def heavy(card_rel: str) -> bool:
    """A run's last steps, which read or test the whole tree: its final review and its final check."""
    stem = Path(card_rel).stem
    return ".final-review" in stem or bool(re.fullmatch(r"\d+[a-z]?-final-check", stem))


def tree(owns: list[str]) -> list[str]:
    """The owned paths in the project's tree, not roster's own files (a lead's cards, evidence)."""
    return [o for o in owns if not o.removeprefix("./").startswith(".roster/")]


def conflict(root: Path, card_rel: str, owns: list[str], reads: list[str] = ()) -> str | None:
    """Why this card cannot start now, or None. What a running card reads (a plan critique, its
    plan's cards) no other card may change meanwhile, and the other way round. A run's final review
    or final check runs alone among the other runs: no card of another run that changes files, and
    no other run's final step, runs beside it (the tests and the review would see half-made work)."""
    run = Path(card_rel).parent.parent
    for _, entry in _entries(root):
        if entry.get("end") is not None:
            continue
        if entry["card"] == card_rel:
            return f"{card_rel} is already running"
        clash = [f"{a} / {b}" for a in owns for b in [*entry["owns"], *entry.get("reads", [])] if overlap(a, b)]
        clash += [f"{a} / {b}" for a in reads for b in entry["owns"] if overlap(a, b)]
        if clash:
            return f"its owns overlap {entry['card']}, which is running ({', '.join(clash)}); run it after that one"
        if Path(entry["card"]).parent.parent == run or entry.get("main"):
            continue
        if heavy(card_rel) and (tree(entry["owns"]) or heavy(entry["card"])):
            return (f"a final step runs alone, and {entry['card']} of another run is running; run it after "
                    f"that one")
        if heavy(entry["card"]) and tree(owns):
            return (f"{entry['card']}, another run's final step, is running and runs alone; run this card "
                    f"after it")
    return None


def register(root: Path, run_id: str, card_rel: str, owns: list[str], reads: list[str] = ()) -> Path:
    now = time.time()
    for path, entry in _entries(root):
        if entry.get("end") is not None and entry["end"] < now - KEEP_SECONDS:
            path.unlink(missing_ok=True)
    path = directory(root) / f"{run_id}--{Path(card_rel).stem}.json"
    _write(path, {"card": card_rel, "owns": owns, "reads": list(reads), "pid": os.getpid(),
                  "start": now, "end": None})
    return path


def note_main_fix(root: Path, run_id: str, card_rel: str, paths: list[str], start: float) -> None:
    """A fix the main session made itself in a card's paths (`roster fixed`), kept as a run that
    went from the fix's first write to now: a card running meanwhile is not blamed for it."""
    now = time.time()
    path = directory(root) / f"{run_id}--{Path(card_rel).stem}--main-fix-{now:.0f}.json"
    _write(path, {"card": card_rel, "owns": paths, "pid": 0, "start": min(start, now),
                  "end": now, "main": True})


def alongside(root: Path, mine: Path, start: float, end: float) -> list[dict]:
    """The other cards whose runs overlapped [start, end]."""
    return [entry for path, entry in _entries(root)
            if path != mine and entry["start"] < end and (entry["end"] is None or entry["end"] > start)]


def finish(path: Path) -> None:
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["end"] = time.time()
    _write(path, entry)


def machine_directory() -> Path:
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "roster" / "uses"
    path.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def machine_lock():
    with open(machine_directory() / ".lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def in_use(uses: list[str], card_path: Path) -> str | None:
    """Why a card that uses these cannot start now, or None. Entries of dead runs are removed."""
    for path in machine_directory().glob("*.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not _alive(entry.get("pid", 0), entry.get("start", 0)):
            path.unlink(missing_ok=True)
            continue
        clash = [u for u in uses if u in entry.get("uses", [])]
        if clash and entry.get("card") != str(card_path):
            return (f"{', '.join(clash)} {'is' if len(clash) == 1 else 'are'} in use by {entry['card']}, "
                    f"which is running; run it after that one")
    return None


def hold(uses: list[str], card_path: Path) -> Path:
    path = machine_directory() / f"{os.getpid()}.json"
    _write(path, {"card": str(card_path), "uses": uses, "pid": os.getpid(), "start": time.time()})
    return path
