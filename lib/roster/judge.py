"""Grading eval cards with a decisions model (Jev) instead of keyword matching.

A case that has `judge.json` lists one yes/no question per thing the work should contain (for
the reviewer case: one per planted defect). The worker's "## Result" and "## Blockers /
Questions" are the state; Jev answers every question in one call. A question counts as found at
probability 0.5 or more. `judge-samples.json` beside it holds texts with known answers, so the
judge itself can be measured (`roster eval judge`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import card, config, http_call
from .config import ConfigError

THRESHOLD = 0.5


def load(case: Path) -> dict | None:
    path = case / "judge.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def state_of(card_text: str) -> str:
    """What the worker wrote: its Result and its Blockers / Questions."""
    try:
        _, body = card.parse(card_text)
    except card.CardError:
        body = card_text
    parts = [card.section(body, "## Result"), card.section(body, card.BLOCKERS)]
    return "\n\n".join(p for p in parts if p) or body


def ask(data: dict, spec: dict, state: str) -> dict[str, float]:
    """The probability of yes for every question, from one call."""
    r = config.resolve_model(data, spec["model"])
    if not os.environ.get(r.provider_cfg["key_env"]):
        raise ConfigError(f"${r.provider_cfg['key_env']} is not set")
    req = http_call.build_request(r, "", state, spec["questions"])
    answers = http_call.send(req, os.environ, timeout=60)["answers"]
    return {q: answers[q]["noul"] for q in spec["questions"]}


def grade(data: dict, case: Path, card_path: Path) -> dict | None:
    """Score a finished card with the case's judge; None when the case has no judge.
    {"score", "max", "answers": {question: p}} or {"error": why}."""
    spec = load(case)
    if spec is None:
        return None
    text = card_path.read_text(encoding="utf-8") if card_path.is_file() else ""
    try:
        answers = ask(data, spec, state_of(text))
    except (ConfigError, http_call.HttpError, KeyError, TypeError) as exc:
        return {"error": str(exc)}
    return {"score": sum(p >= THRESHOLD for p in answers.values()), "max": len(answers),
            "answers": answers}
