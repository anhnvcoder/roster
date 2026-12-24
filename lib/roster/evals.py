"""`roster eval <role>`: measure who should hold a role, with a number instead of a feeling.

Each case is evals/<role>/<case>/: `seed/` (the starting repository), `card.md` (the task) and
`grade.py` (the scoring, which the worker never sees). A trial copies the seed into a fresh git
workspace and runs the card through the same runner as `roster run`, so every engine and
provider is measured the same way; only the config changes between trials. Fallback is off:
a trial measures the model it names, or records that the model could not work.

Every trial is appended to evals/<role>/results/<yyyy-mm-dd>-<model>.json.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import card, config, http_call, judge, runner, staffing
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
            judged = judge.grade(cfg.data, case, card_path)
            if judged and "error" not in judged:
                notes = [f"jev: {'found' if p >= judge.THRESHOLD else 'MISSED'} {q} ({p:.2f})"
                         for q, p in judged["answers"].items()]
                if judged["score"] != result["score"]:
                    notes.append(f"the regex grader said {result['score']}/{result['max']}")
                result = {**result, "score_regex": result["score"], "score": judged["score"],
                          "max": judged["max"], "judge": judged["answers"],
                          "notes": notes + [n for n in result.get("notes", []) if not n.startswith(("found", "MISSED"))]}
            elif judged:
                result.setdefault("notes", []).append(f"judge unavailable ({judged['error']}); "
                                                      f"score is the regex grader's")
            r, o = job.resolved, outcome.output
            # a trial whose engine could not work leaves its card `doing`; in an eval it just failed
            status = "failed" if outcome.status == "doing" else outcome.status
            trial = {"case": case.name, "trial": n, "at": card.now_utc(), "label": r.label,
                     "model_id": r.model_id, "model_seen": o.model_seen, "score": result["score"],
                     "max": result["max"], "status": status,
                     "seconds": round(outcome.seconds, 1), "cost_usd": o.cost_usd,
                     "tokens": o.tokens, "notes": result.get("notes", []), "workspace": str(ws),
                     "score_regex": result.get("score_regex"), "judge": result.get("judge")}
            saved.add(save(role, r.model, trial))
            rows.append(trial)
            tokens = sum(o.tokens.values())
            out(f"{case.name} #{n} · {r.label} ({o.model_seen or r.model_id}) · "
                f"score {result['score']}/{result['max']} · {status} · "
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


def _labelled(directory: Path, prefix: str = "") -> dict:
    path = directory / "labels.json"
    labels = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {f"{prefix}{name}": (directory, name, label) for name, label in labels.items()}


def local_dir(cfg: config.Config, kind: str) -> Path:
    """Cases labelled in a project stay in that project: .roster/evals/<kind>/."""
    return cfg.project_root / ".roster" / "evals" / kind


def gate_cases(cfg: config.Config | None = None) -> list[dict]:
    """evals/gate (diffs/<name>.diff, labels.json), plus the project's own labelled diffs."""
    found = _labelled(GATE_DIR)
    if cfg is not None:
        found.update(_labelled(local_dir(cfg, "gate"), "local:"))
    return [{"name": key, **label, "diff": (directory / "diffs" / f"{name}.diff").read_text(encoding="utf-8")}
            for key, (directory, name, label) in sorted(found.items())]


def score_gate(rows: list[dict], threshold: float) -> dict:
    risky = [r for r in rows if r["judgment"]]
    missed = [r["name"] for r in risky if r["p"] < threshold]
    extra = [r["name"] for r in rows if not r["judgment"] and r["p"] >= threshold]
    return {"threshold": threshold, "right": len(rows) - len(missed) - len(extra), "total": len(rows),
            "risky": len(risky), "missed": missed, "extra": extra}


def eval_gate(threshold: float | None = None, out=print, model: str | None = None) -> int:
    """How well the review gate separates changes that need a judgment review: every labelled
    diff is asked once, then scored at the configured threshold and at a sweep of others."""
    from . import gate as gate_module  # imported here: the gate uses the runner's git helpers
    cfg = config.load(Path.cwd())  # the project's config: its own cases obey its allow_providers
    if model and cfg.data.get("gate"):  # another model in the gate's seat, to compare
        cfg = replace(cfg, data=config.deep_merge(cfg.data, {"gate": {"model": model}}))
    settings = cfg.data.get("gate")
    if not settings:
        raise ConfigError("no `gate` in config")
    r = gate_module.judge(cfg.data, settings["model"])
    key = r.provider_cfg.get("key_env")  # a model behind the claude CLI has none
    if key and not os.environ.get(key):
        raise ConfigError(f"environment variable {key} is not set")
    threshold = settings.get("threshold", 0.5) if threshold is None else threshold
    cases = gate_cases(cfg)

    def ask(case: dict) -> dict:
        p, risk, resp = gate_module.ask(settings, r, case["diff"])
        return {"p": p, "risk": risk, "cost": (resp.get("usage") or {}).get("cost") or 0}

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(ask, cases))
    seconds = time.monotonic() - started
    rows = [{"name": c["name"], "judgment": c["judgment"], "hard": c.get("hard", False), "p": a["p"],
             "risk": a["risk"]} for c, a in zip(cases, answers)]
    cost = sum(a["cost"] for a in answers)

    out(f"gate eval · {r.label} ({r.model_id}) · {len(rows)} labelled diffs · {seconds:.1f}s · ${cost:.4f}")
    for row in sorted(rows, key=lambda x: -x["p"]):
        wrong = (row["p"] >= threshold) != row["judgment"]
        out(f"  {'✗' if wrong else '✓'} {row['p']:.2f} {'risky' if row['judgment'] else 'plain'} "
            f"{row['name']}{' (hard)' if row['hard'] else ''} · {row['risk']}")
    result = score_gate(rows, threshold)
    out(f"at threshold {threshold}: {result['right']}/{result['total']} right · risky caught "
        f"{result['risky'] - len(result['missed'])}/{result['risky']}"
        + (f" · MISSED: {', '.join(result['missed'])}" if result["missed"] else "")
        + (f" · extra judgment reviews: {', '.join(result['extra'])}" if result["extra"] else ""))
    sweep = [score_gate(rows, t) for t in THRESHOLDS]
    out("sweep: " + " · ".join(f"{s['threshold']} → {s['right']}/{s['total']} "
                               f"(missed {len(s['missed'])}, extra {len(s['extra'])})" for s in sweep))
    record = {"model": r.model, "model_id": r.model_id, "questions": settings["questions"],
              "at": card.now_utc(), "threshold": threshold, "seconds": round(seconds, 1), "cost_usd": cost,
              "result": result, "sweep": sweep, "cases": rows}
    path = RESULTS_ROOT / "gate" / "results" / f"{record['at'][:10]}-{r.model}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    path.write_text(json.dumps(runs + [record], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out(f"results → {path}")
    return 0


STAFFING_DIR = EVALS_DIR / "staffing"


def eval_staffing(out=print, model: str | None = None, profile: str | None = None) -> int:
    """How well the staffing model seats cards: every labelled card is asked once and the tier it
    picks is compared with the label. Under-staffing (a lower tier than the label) is the costly
    mistake; over-staffing only spends more. `profile`: its own seat descriptions, to compare."""
    cfg = config.load(Path.cwd(), profile)  # the project's config: its own cases obey its allow_providers
    if model and cfg.data.get("staffing"):  # another model in the staffing seat, to compare
        cfg = replace(cfg, data=config.deep_merge(cfg.data, {"staffing": {"model": model}}))
    settings = config.section(cfg.data, "staffing")
    if not settings:
        raise ConfigError("no `staffing` in config")
    order = staffing.tier_order(cfg.data)
    found = {**_labelled(STAFFING_DIR), **_labelled(local_dir(cfg, "staffing"), "local:")}
    labels = {key: label for key, (_, _, label) in found.items()}
    texts = {key: (directory / "cards" / f"{name}.md").read_text(encoding="utf-8")
             for key, (directory, name, _) in found.items()}
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        picks = dict(zip(texts, pool.map(lambda name: staffing.ask(cfg.data, texts[name]), texts)))
    seconds = time.monotonic() - started
    rows = [{"name": n, "label": labels[n], "pick": picks[n][0], "p": picks[n][1], "split": picks[n][2],
             "off": order.index(picks[n][0]) - order.index(labels[n])} for n in labels]
    model = settings["model"]
    model_id = config.resolve_model(cfg.data, model).model_id
    out(f"staffing eval · {model} ({model_id}) · {len(rows)} labelled cards · {seconds:.1f}s")
    for row in sorted(rows, key=lambda x: (order.index(x["label"]), x["name"])):
        mark = "✓" if row["off"] == 0 else ("✗ under" if row["off"] < 0 else "~ over")
        p = f" {row['p']:.2f}" if row["p"] is not None else ""
        out(f"  {mark:8} {row['label']:7} → {row['pick']:7}{p} {row['name']}"
            + (f" ({row['split']})" if row["split"] else ""))
    exact = sum(r["off"] == 0 for r in rows)
    near = sum(abs(r["off"]) <= 1 for r in rows)
    under = [r["name"] for r in rows if r["off"] < 0]
    over = [r["name"] for r in rows if r["off"] > 0]
    out(f"exact {exact}/{len(rows)} · within one tier {near}/{len(rows)} · under-staffed {len(under)}"
        + (f" ({', '.join(under)})" if under else "") + f" · over-staffed {len(over)}")
    record = {"model": model, "model_id": model_id, "at": card.now_utc(), "seconds": round(seconds, 1), "exact": exact,
              "within_one": near, "under": under, "over": over, "cases": rows,
              "profile": cfg.data.get("profile"), "choices": settings["choices"]}
    path = RESULTS_ROOT / "staffing" / "results" / f"{record['at'][:10]}-{model}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    path.write_text(json.dumps(runs + [record], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out(f"results → {path}")
    return 0


def _regex_verdicts(case: Path, questions: list[str], text: str) -> dict[str, bool] | None:
    """What the case's keyword grader would say about a text, for comparison (None if it has
    no DEFECTS list matching the judge's questions)."""
    spec = importlib.util.spec_from_file_location(f"grade_{case.name}", case / "grade.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    defects = getattr(module, "DEFECTS", None)
    if not defects or len(defects) != len(questions):
        return None
    lines = text.lower().splitlines()
    return {q: any(re.search(where, ln) and re.search(what, ln) for ln in lines)
            for q, (_, where, what) in zip(questions, defects)}


def eval_judge(out=print) -> int:
    """Measure the judge on texts with known answers (judge-samples.json), next to the keyword
    grader it replaces."""
    cfg = config.load(EVALS_DIR)
    record = {"at": card.now_utc(), "cases": {}}
    for case in sorted(p.parent for p in EVALS_DIR.glob("*/*/judge-samples.json")):
        spec = judge.load(case)
        samples = json.loads((case / "judge-samples.json").read_text(encoding="utf-8"))
        questions = list(spec["questions"])
        with ThreadPoolExecutor(max_workers=8) as pool:
            answers = dict(zip(samples, pool.map(lambda n: judge.ask(cfg.data, spec, samples[n]["text"]), samples)))
        jev_right = regex_right = total = 0
        rows = []
        out(f"judge eval · {case.parent.name}/{case.name} · {spec['model']} · {len(samples)} samples × {len(questions)} questions")
        for name, sample in samples.items():
            regex = _regex_verdicts(case, questions, sample["text"])
            for q in questions:
                expect, p = sample["expect"][q], answers[name][q]
                jev_ok = (p >= judge.THRESHOLD) == expect
                regex_ok = None if regex is None else regex[q] == expect
                jev_right += jev_ok
                regex_right += bool(regex_ok)
                total += 1
                rows.append({"sample": name, "question": q, "expect": expect, "p": p, "jev_ok": jev_ok,
                             "regex_ok": regex_ok})
                if not jev_ok or regex_ok is False:
                    out(f"  {name:30} {q:26} expect {'yes' if expect else 'no '} · jev {p:.2f} "
                        f"{'✓' if jev_ok else '✗'}" + ("" if regex_ok is None else f" · regex {'✓' if regex_ok else '✗'}"))
        out(f"  jev {jev_right}/{total} right · regex {regex_right}/{total} right "
            f"(rows above are the ones either got wrong)")
        record["cases"][f"{case.parent.name}/{case.name}"] = {"jev": jev_right, "regex": regex_right,
                                                              "total": total, "rows": rows}
    path = RESULTS_ROOT / "judge" / "results" / f"{record['at'][:10]}-jev.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    path.write_text(json.dumps(runs + [record], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out(f"results → {path}")
    return 0


def label(cfg: config.Config, card_path: Path, gate_label: str | None, tier: str | None, out=print) -> int:
    """Keep a real card as a labelled case in the project's own eval set: its diff for the gate
    (risky or plain), its text for staffing (the tier it needed)."""
    from . import gate as gate_module
    card_path = card_path.resolve()
    meta, _ = card.read(card_path)
    cid = str(meta.get("id") or card_path.stem)
    if not (gate_label or tier):
        raise ConfigError("give --gate risky|plain and/or --tier <tier>")
    if gate_label:
        diff = gate_module.owned_diff(cfg.project_root, meta.get("owns") or [])
        if not diff.strip():
            raise ConfigError(f"{cid} has no uncommitted change under its owned paths to label")
        directory = local_dir(cfg, "gate")
        (directory / "diffs").mkdir(parents=True, exist_ok=True)
        (directory / "diffs" / f"{cid}.diff").write_text(diff, encoding="utf-8")
        _set_label(directory, cid, {"judgment": gate_label == "risky", "why": f"labelled from {card_path.name}"})
        out(f"gate case {cid}: {gate_label} → {directory}")
    if tier:
        if tier not in config.section(cfg.data, "tiers"):
            raise ConfigError(f"tier '{tier}' is not in tiers")
        directory = local_dir(cfg, "staffing")
        (directory / "cards").mkdir(parents=True, exist_ok=True)
        (directory / "cards" / f"{cid}.md").write_text(before_work(card_path.read_text(encoding="utf-8")),
                                                       encoding="utf-8")
        _set_label(directory, cid, tier)
        out(f"staffing case {cid}: {tier} → {directory}")
    return 0


ROSTER_FIELDS = ("staffing", "tier_used", "worker", "review", "review_p", "review_on", "review_on_p")


def before_work(text: str) -> str:
    """A card as the staffing model saw it before any work: no fix-round findings, an empty
    Result and Blockers, status todo, attempts 0, and none of the fields roster wrote, so a
    labelled case is the decision as it was, not one made easier by what happened after."""
    lines = text.split("\n")
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    head = []
    for line in lines[1:end]:
        key = line.split(":", 1)[0]
        if key in ROSTER_FIELDS:
            continue
        head.append("status: todo" if key == "status" else "attempts: 0" if key == "attempts" else line)
    body, keep = [], True
    for line in lines[end + 1:]:
        if line.startswith("## "):
            keep = not line.startswith("## Fix round")
            if keep and line.strip() in ("## Result", card.BLOCKERS):
                body += [line, ""]
                keep = False
                continue
        if keep:
            body.append(line)
    return "\n".join(["---", *head, "---", *body]).rstrip("\n") + "\n"


def _set_label(directory: Path, name: str, value) -> None:
    path = directory / "labels.json"
    labels = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    labels[name] = value
    path.write_text(json.dumps(labels, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
