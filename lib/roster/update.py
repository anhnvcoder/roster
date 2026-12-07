"""roster's own version and updates: `roster --version`, the line `roster doctor` prints about it,
and `roster update`.

roster is installed as a git clone, so an update is a fast-forward pull. Whether one is waiting is
asked of the remote only by `doctor` (never by a command a card runs), at most once a day; without
network the line just says so.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parents[2]
CHECK_EVERY = 24 * 3600


def _git(*args: str, timeout: int = 10) -> tuple[int, str]:
    try:
        proc = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def version() -> str:
    """`0.2.0 (abc1234)`: the release, and the commit when roster runs from a git clone."""
    code, commit = _git("rev-parse", "--short", "HEAD")
    return f"{__version__} ({commit})" if code == 0 and commit else __version__


def _cache() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "roster" / "update-check.json"


def behind(now: float | None = None) -> int | None:
    """How many commits the clone is behind its upstream; None when that cannot be told (no
    upstream, no network). The remote is fetched at most once a day; the count is local."""
    now = time.time() if now is None else now
    cache = _cache()
    try:
        fetched = json.loads(cache.read_text()).get("fetched", 0)
    except (OSError, ValueError):
        fetched = 0
    if now - fetched >= CHECK_EVERY:
        if _git("fetch", "--quiet")[0] != 0:
            return None
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"fetched": now}))
    code, count = _git("rev-list", "--count", "HEAD..@{upstream}")
    return int(count) if code == 0 and count.isdigit() else None


def doctor_line() -> str:
    n = behind()
    state = ("cannot tell whether a newer one is out" if n is None else "up to date" if n == 0
             else f"{n} commit{'s' if n != 1 else ''} behind: `roster update`")
    return f"roster    {version()} · {state}"


def _running() -> list[str]:
    """roster runs working now on this machine, any project (`roster run` / `roster review`)."""
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    found = []
    for line in out.splitlines():
        pid, *argv = line.split()
        # the program (or the script an interpreter runs) is roster, and its command is run or review
        names = [Path(a).name for a in argv[:2]]
        at = (0 if names[:1] == ["roster"] else
              1 if len(names) == 2 and names[0].lower().startswith("python") and names[1] == "roster" else None)
        if pid != str(os.getpid()) and at is not None and argv[at + 1:at + 2] in (["run"], ["review"]):
            found.append(line.strip())
    return found


def update() -> int:
    """Fast-forward the clone to its upstream. Refused while roster runs work (they read this code
    as they go) or while the clone has changes of its own (a pull would mix them in)."""
    running = _running()
    if running:
        print(f"roster: {len(running)} roster run(s) are working on this machine; update when they are done "
              f"(they read roster's code as they go)")
        return 2
    code, changed = _git("status", "--porcelain", "--untracked-files=no")
    if code != 0:
        print(f"roster: {ROOT} is not a git clone; reinstall it with `git clone` to update this way")
        return 2
    if changed:
        print(f"roster: the clone at {ROOT} has changes of its own; commit or stash them first:\n{changed}")
        return 2
    before = version()
    code, out = _git("pull", "--ff-only", "--quiet", timeout=120)
    if code != 0:
        print(f"roster: the pull failed:\n{out}")
        return 1
    _cache().unlink(missing_ok=True)
    after = version()
    print(f"roster {before} → {after}" if after != before else f"roster {after} is already the latest")
    if after != before:
        print("what changed: CHANGELOG.md")
    return 0
