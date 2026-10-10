"""`roster eval <role>`: measure who should hold a role, with a number instead of a feeling.

Each case is evals/<role>/<case>/: `seed/` (the starting repository), `card.md` (the task) and
`grade.py` (the scoring, which the worker never sees). A trial copies the seed into a fresh git
workspace and runs the card through the same runner as `roster run`, so every engine and
provider is measured the same way; only the config changes between trials. Fallback is off:
a trial measures the model it names, or records that the model could not work.

Every trial is appended to evals/<role>/results/<yyyy-mm-dd>-<model>.json.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import card, config, runner
from .config import ROOT, ConfigError

EVALS_DIR = ROOT / "evals"
RESULTS_ROOT = EVALS_DIR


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


def save(role: str, model: str, trial: dict) -> Path:
    """Append one trial to evals/<role>/results/<date>-<model>.json."""
    path = RESULTS_ROOT / role / "results" / f"{trial['at'][:10]}-{model}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.loads(path.read_text(encoding="utf-8")) if path.is_file()
            else {"role": role, "model": model, "date": trial["at"][:10], "trials": []})
    data["trials"].append(trial)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def eval_role(role: str, only: str | None = None, trials: int = 1, profile: str | None = None,
              override: dict | None = None, out=print) -> int:
    rows, saved = [], set()
    for case in cases(role, only):
        for n in range(1, trials + 1):
            ws, card_path = workspace(case)
            cfg = config.load(ws, profile)
            job = runner.prepare(cfg, role, card_path, override)
            outcome = runner.execute(job, fallback=False)
            result = grade(case, ws)
            r, o = job.resolved, outcome.output
            trial = {"case": case.name, "trial": n, "at": card.now_utc(), "label": r.label,
                     "model_id": r.model_id, "model_seen": o.model_seen, "score": result["score"],
                     "max": result["max"], "status": outcome.status,
                     "seconds": round(outcome.seconds, 1), "cost_usd": o.cost_usd,
                     "tokens": o.tokens, "notes": result.get("notes", []), "workspace": str(ws)}
            saved.add(save(role, r.model, trial))
            rows.append(trial)
            tokens = sum(o.tokens.values())
            out(f"{case.name} #{n} · {r.label} ({o.model_seen or r.model_id}) · "
                f"score {result['score']}/{result['max']} · {outcome.status} · "
                f"{runner.duration(outcome.seconds)} · {outcome.cost} · {tokens / 1000:.1f}k tok · {ws}")
            for note in result.get("notes", []):
                out(f"    {note}")
    if trials > 1:
        for label in dict.fromkeys(t["label"] for t in rows):
            mine = [t for t in rows if t["label"] == label]
            out(f"{label}: mean {sum(t['score'] for t in mine) / len(mine):.1f}/{mine[0]['max']} · "
                f"{sum(t['seconds'] for t in mine) / len(mine):.0f}s over {len(mine)} trials")
    for path in sorted(saved):
        out(f"results → {path}")
    return 0
