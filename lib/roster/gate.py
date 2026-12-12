"""The review gate: after a dev card is done, a decisions model (Jev) reads the diff of the
card's owned paths and says whether the change needs a judgment review.

It answers one yes/no question per risk (`gate.questions`, all in one call: Jev reads a
question that bundles several judgments too literally), and the highest probability decides, so
the depth of a review is set by what the change actually touches, not by what the lead guessed
before it was written. The answer goes into the card's frontmatter (`review`, `review_p`, and
`review_on`, the risk that scored highest); when the gate cannot run (provider not in
allow_providers, no key, no diff) the card keeps the lead's decision and the reason is reported.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import card, config, events, http_call, runner
from .config import ConfigError

MAX_STATE_CHARS = 60_000  # Jev reads at most 32k tokens of state and questions
CUT_MARK = f"\n[diff cut at {MAX_STATE_CHARS} characters]"


def owned_diff(root: Path, owns: list[str], trees: tuple[str, str] | None = None) -> str:
    """The change under the owned paths: between the card's own trees (`base_tree`, `head_tree`:
    its change alone, not what earlier cards left there), else everything uncommitted (`git diff
    HEAD` plus new untracked files)."""
    if trees:
        own = _own_diff(root, owns, runner.tree_pairs(trees[0]), runner.tree_pairs(trees[1]))
        if own is not None:
            return _cut(own)
    parts = []
    for repo in runner.git_repos(root, owns):
        paths = [os.path.relpath(root / o, repo) for o in owns]
        paths = [p for p in paths if not p.startswith("..")]
        if not paths:
            continue
        diff = subprocess.run(["git", "diff", "HEAD", "--", *paths], cwd=repo, capture_output=True,
                              text=True, errors="replace").stdout
        if diff:
            parts.append(diff)
        new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "--", *paths],
                             cwd=repo, capture_output=True, text=True).stdout.split()
        for name in new:
            text = (repo / name).read_text(encoding="utf-8", errors="replace")
            parts.append(f"new file: {os.path.relpath(repo / name, root)}\n{text}")
    return _cut("\n".join(parts))


def _own_diff(root: Path, owns: list[str], base: dict[str, str], head: dict[str, str]) -> str | None:
    """`git diff base head` under the owned paths in each repository the trees were taken in,
    paths shown from `root`; None when the trees do not match or git cannot diff them."""
    if base.keys() != head.keys():
        return None
    parts = []
    for where, start in base.items():
        repo = root / where
        paths = [os.path.relpath(root / o.removeprefix("./"), repo) for o in owns]
        paths = [p for p in paths if not p.startswith("..")]
        if not paths:
            continue
        prefix = "" if where == "." else f"{where}/"
        try:
            diff = subprocess.run(["git", "diff", "--no-color", f"--src-prefix=a/{prefix}",
                                   f"--dst-prefix=b/{prefix}", start, head[where], "--", *paths],
                                  cwd=repo, capture_output=True, text=True, errors="replace")
        except OSError:  # the worktree was removed
            return None
        if diff.returncode != 0:
            return None
        parts.append(diff.stdout)
    return "".join(parts)


def _cut(state: str) -> str:
    if len(state) > MAX_STATE_CHARS:
        state = state[:MAX_STATE_CHARS] + CUT_MARK
    return state


def _text(question) -> str:
    """A gate question is its text, or {"text", "threshold", "borderline"} when it decides apart."""
    return question.get("text", "") if isinstance(question, dict) else question


def _opt(question, key: str, default):
    return question.get(key, default) if isinstance(question, dict) else default


def questions_for(data: dict, card_path: Path) -> dict:
    """The questions asked about a card: `gate.questions`, plus `gate.trial` when `gate_trial` is
    true in its run's run.json, else in the project's .roster.json (`false` in run.json turns it off
    for that run). A question the project already asks under the same name is kept as the project
    wrote it, so nothing is asked twice."""
    settings = data["gate"]
    questions = {name: q for name, q in settings["questions"].items() if q}
    own = runner.run_setting(card_path, "gate_trial")
    if data.get("gate_trial") if own is None else own:
        questions = {**{name: q for name, q in (settings.get("trial") or {}).items() if q}, **questions}
    return questions


def decide(questions: dict, answers: dict, threshold: float) -> tuple[str, str, float]:
    """The review level, the question that decided it and the probability the borderline band reads.
    A question fires at its own `threshold` (never below the gate's, so a lite run stays stricter);
    the deciding question is the most likely of those that fired, else the most likely of all. A
    question with `"borderline": false` is left out of the band: its probability can raise the
    level only past its own threshold."""
    fired = [q for q, p in answers.items() if p >= max(_opt(questions[q], "threshold", threshold), threshold)]
    on = max(fired or answers, key=lambda q: (answers[q], q))  # a tie goes as it always did
    band = max((p for q, p in answers.items() if _opt(questions[q], "borderline", True)), default=0.0)
    return ("judgment" if fired else "pattern"), on, band


def ask(settings: dict, r: config.Resolved, state: str) -> tuple[float, str, dict]:
    """The highest yes-probability over the gate's questions, which risk it is, and the response.
    A project drops a question it has no use for by setting it to null in its .roster.json."""
    questions = {name: {"type": "noul", "instructions": _text(q)}
                 for name, q in settings["questions"].items() if q}
    resp = http_call.send(http_call.build_request(r, "", state, questions), os.environ, timeout=60)
    p, risk = max((resp["answers"][name]["noul"], name) for name in questions)
    return p, risk, resp


def gate(cfg: config.Config, card_path: Path) -> str | None:
    """Ask the gate about a card's change, record the answer in the card, return a short note
    (None when no gate is configured)."""
    settings = cfg.data.get("gate")
    if not settings:
        return None
    meta, _ = card.read(card_path)
    trees = (meta["base_tree"], meta["head_tree"]) if meta.get("base_tree") and meta.get("head_tree") else None
    state = owned_diff(cfg.project_root, meta.get("owns") or [], trees)
    if not state.strip():
        return "gate: no change under owns"
    try:
        r = config.resolve_model(cfg.data, settings["model"])
    except ConfigError as exc:
        return f"gate skipped: {exc}"
    if not os.environ.get(r.provider_cfg["key_env"]):
        return f"gate skipped: ${r.provider_cfg['key_env']} is not set"
    questions = questions_for(cfg.data, card_path)
    try:
        _, _, resp = ask({**settings, "questions": questions}, r, state)
        answers = {q: resp["answers"][q]["noul"] for q in questions}
    except (http_call.HttpError, KeyError, TypeError) as exc:
        return f"gate failed: {exc}"
    lite = runner.lite(cfg.data, card_path)
    threshold = settings.get("lite_threshold", 0.7) if lite else settings.get("threshold", 0.5)
    review, risk, band = decide(questions, answers, threshold)
    p = answers[risk]
    # review_p is what review.level_of reads against the borderline band: the questions under it only
    card.set_fields(card_path, {"review": review, "review_p": f"{band:.2f}", "review_on": risk})
    cid = str(meta.get("id") or card_path.stem)
    events.record("gate", cfg.project_root, runner.run_paths(cfg.project_root, card_path, cid).run_id, cid,
                  level=review, p=round(p, 2), on=risk, signals={q: round(a, 2) for q, a in answers.items()},
                  **({"band_p": round(band, 2)} if round(band, 2) != round(p, 2) else {}),
                  **({"cut": True} if state.endswith(CUT_MARK) else {}))
    low, high = [1, 0] if lite else config.section(cfg.data, "review").get("borderline", [0.5, 0.5])
    flag = ", borderline: reviewed as judgment" if low <= band <= high else ""
    return f"review {review} ({settings['model']} {p:.2f} {risk}{flag})"
