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
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import card, config, http_call, runner, staffing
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
            job = runner.prepare(cfg, role, card_path, override, staff=False)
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


GATE_DIR = EVALS_DIR / "gate"
THRESHOLDS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def gate_cases() -> list[dict]:
    """evals/gate: diffs/<name>.diff, labelled in labels.json (judgment, hard, why)."""
    labels = json.loads((GATE_DIR / "labels.json").read_text(encoding="utf-8"))
    return [{"name": name, **label, "diff": (GATE_DIR / "diffs" / f"{name}.diff").read_text(encoding="utf-8")}
            for name, label in sorted(labels.items())]


def score_gate(rows: list[dict], threshold: float) -> dict:
    risky = [r for r in rows if r["judgment"]]
    missed = [r["name"] for r in risky if r["p"] < threshold]
    extra = [r["name"] for r in rows if not r["judgment"] and r["p"] >= threshold]
    return {"threshold": threshold, "right": len(rows) - len(missed) - len(extra), "total": len(rows),
            "risky": len(risky), "missed": missed, "extra": extra}


def eval_gate(threshold: float | None = None, out=print) -> int:
    """How well the review gate separates changes that need a judgment review: every labelled
    diff is asked once, then scored at the configured threshold and at a sweep of others."""
    cfg = config.load(GATE_DIR)
    settings = cfg.data.get("gate")
    if not settings:
        raise ConfigError("no `gate` in config")
    r = config.resolve_model(cfg.data, settings["model"])
    if not os.environ.get(r.provider_cfg["key_env"]):
        raise ConfigError(f"environment variable {r.provider_cfg['key_env']} is not set")
    threshold = settings.get("threshold", 0.5) if threshold is None else threshold
    cases = gate_cases()

    def ask(case: dict) -> dict:
        resp = http_call.send(http_call.build_request(r, settings["question"], case["diff"]), os.environ, 60)
        return {"p": resp["answers"]["answer"]["noul"], "cost": (resp.get("usage") or {}).get("cost") or 0}

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(ask, cases))
    seconds = time.monotonic() - started
    rows = [{"name": c["name"], "judgment": c["judgment"], "hard": c.get("hard", False), "p": a["p"]}
            for c, a in zip(cases, answers)]
    cost = sum(a["cost"] for a in answers)

    out(f"gate eval · {r.label} ({r.model_id}) · {len(rows)} labelled diffs · {seconds:.1f}s · ${cost:.4f}")
    for row in sorted(rows, key=lambda x: -x["p"]):
        wrong = (row["p"] >= threshold) != row["judgment"]
        out(f"  {'✗' if wrong else '✓'} {row['p']:.2f} {'risky' if row['judgment'] else 'plain'} "
            f"{row['name']}{' (hard)' if row['hard'] else ''}")
    result = score_gate(rows, threshold)
    out(f"at threshold {threshold}: {result['right']}/{result['total']} right · risky caught "
        f"{result['risky'] - len(result['missed'])}/{result['risky']}"
        + (f" · MISSED: {', '.join(result['missed'])}" if result["missed"] else "")
        + (f" · extra judgment reviews: {', '.join(result['extra'])}" if result["extra"] else ""))
    sweep = [score_gate(rows, t) for t in THRESHOLDS]
    out("sweep: " + " · ".join(f"{s['threshold']} → {s['right']}/{s['total']} "
                               f"(missed {len(s['missed'])}, extra {len(s['extra'])})" for s in sweep))
    record = {"model": r.model, "model_id": r.model_id, "question": settings["question"],
              "at": card.now_utc(), "threshold": threshold, "seconds": round(seconds, 1), "cost_usd": cost,
              "result": result, "sweep": sweep, "cases": rows}
    path = RESULTS_ROOT / "gate" / "results" / f"{record['at'][:10]}-{r.model}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    path.write_text(json.dumps(runs + [record], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out(f"results → {path}")
    return 0


STAFFING_DIR = EVALS_DIR / "staffing"


def eval_staffing(out=print) -> int:
    """How well the staffing model seats cards: every labelled card is asked once and the tier it
    picks is compared with the label. Under-staffing (a lower tier than the label) is the costly
    mistake; over-staffing only spends more."""
    cfg = config.load(STAFFING_DIR)
    if not cfg.data.get("staffing"):
        raise ConfigError("no `staffing` in config")
    order = staffing.tier_order(cfg.data)
    labels = json.loads((STAFFING_DIR / "labels.json").read_text(encoding="utf-8"))
    texts = {name: (STAFFING_DIR / "cards" / f"{name}.md").read_text(encoding="utf-8") for name in labels}
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        picks = dict(zip(texts, pool.map(lambda name: staffing.ask(cfg.data, texts[name]), texts)))
    seconds = time.monotonic() - started
    rows = [{"name": n, "label": labels[n], "pick": picks[n][0], "p": picks[n][1],
             "off": order.index(picks[n][0]) - order.index(labels[n])} for n in labels]
    model = cfg.data["staffing"]["model"]
    out(f"staffing eval · {model} · {len(rows)} labelled cards · {seconds:.1f}s")
    for row in sorted(rows, key=lambda x: (order.index(x["label"]), x["name"])):
        mark = "✓" if row["off"] == 0 else ("✗ under" if row["off"] < 0 else "~ over")
        p = f" {row['p']:.2f}" if row["p"] is not None else ""
        out(f"  {mark:8} {row['label']:7} → {row['pick']:7}{p} {row['name']}")
    exact = sum(r["off"] == 0 for r in rows)
    near = sum(abs(r["off"]) <= 1 for r in rows)
    under = [r["name"] for r in rows if r["off"] < 0]
    over = [r["name"] for r in rows if r["off"] > 0]
    out(f"exact {exact}/{len(rows)} · within one tier {near}/{len(rows)} · under-staffed {len(under)}"
        + (f" ({', '.join(under)})" if under else "") + f" · over-staffed {len(over)}")
    record = {"model": model, "at": card.now_utc(), "seconds": round(seconds, 1), "exact": exact,
              "within_one": near, "under": under, "over": over, "cases": rows,
              "choices": cfg.data["staffing"]["choices"]}
    path = RESULTS_ROOT / "staffing" / "results" / f"{record['at'][:10]}-{model}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    path.write_text(json.dumps(runs + [record], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out(f"results → {path}")
    return 0
