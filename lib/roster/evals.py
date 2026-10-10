"""`roster eval <role>`: measure who should hold a role, with a number instead of a feeling.

Each case is evals/<role>/<case>/: `seed/` (the starting repository), `card.md` (the task) and
`grade.py` (the scoring, which the worker never sees). A trial copies the seed into a fresh git
workspace and runs the card through the same runner as `roster run`, so every engine and
provider is measured the same way; only the config changes between trials.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config, runner
from .config import ROOT, ConfigError

EVALS_DIR = ROOT / "evals"


def cases(role: str, only: str | None = None) -> list[Path]:
    found = sorted(p for p in (EVALS_DIR / role).glob("*") if (p / "card.md").is_file())
    if only:
        found = [p for p in found if p.name == only]
    if not found:
        raise ConfigError(f"no eval case for role '{role}'" + (f" named '{only}'" if only else "")
                          + f" under {EVALS_DIR / role}")
    return found


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=eval@roster", "-c", "user.name=roster-eval", *args],
                   cwd=cwd, check=True, capture_output=True)


def workspace(case: Path) -> tuple[Path, Path]:
    ws = Path(tempfile.mkdtemp(prefix=f"roster-eval-{case.parent.name}-{case.name}-"))
    shutil.copytree(case / "seed", ws, dirs_exist_ok=True)
    _git(ws, "init", "-q")
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "seed")
    card_path = ws / ".roster" / "runs" / "eval" / "cards" / f"{case.name}.md"
    card_path.parent.mkdir(parents=True)
    shutil.copy(case / "card.md", card_path)
    return ws, card_path


def grade(case: Path, ws: Path) -> dict:
    proc = subprocess.run([sys.executable, str(case / "grade.py"), str(ws)], capture_output=True,
                          text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"score": 0, "max": 0, "notes": [f"grader failed: {proc.stderr.strip()[-300:]}"]}


def eval_role(role: str, only: str | None = None, trials: int = 1, profile: str | None = None,
              override: dict | None = None, out=print) -> int:
    rows = []
    for case in cases(role, only):
        for trial in range(1, trials + 1):
            ws, card_path = workspace(case)
            cfg = config.load(ws, profile)
            job = runner.prepare(cfg, role, card_path, override)
            outcome = runner.execute(job)
            result = grade(case, ws)
            rows.append((job.resolved.label, result["score"], result["max"]))
            out(f"{case.name} #{trial} · {job.resolved.label} · score {result['score']}/{result['max']} · "
                f"{outcome.status} · {runner.duration(outcome.seconds)} · {outcome.cost} · {ws}")
            for note in result.get("notes", []):
                out(f"    {note}")
    if trials > 1:
        for label in dict.fromkeys(r[0] for r in rows):
            mine = [r for r in rows if r[0] == label]
            out(f"{label}: mean {sum(r[1] for r in mine) / len(mine):.1f}/{mine[0][2]} over {len(mine)} trials")
    return 0
