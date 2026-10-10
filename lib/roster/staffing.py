"""Staffing: pick the tier (engine, provider, model, effort) for one card.

`tiers` in the config are seats, junior to expert; whoever sits in a seat is config, so moving
the junior seat from Haiku to DeepSeek is one line. For the roles listed in `staffing`, a card
that names its `tier` gets that seat; otherwise a decisions model (Jev) reads the card and picks
one. A card tag can set a floor (`security` → at least `senior`). Explicit `--engine`,
`--provider` or `--model` on the command line skip staffing.
"""
from __future__ import annotations

import os

from . import config, http_call
from .card import CardError
from .config import ConfigError

MAX_CARD_CHARS = 60_000


def tier_order(data: dict) -> list[str]:
    return list(data.get("tiers", {}))


def pick(data: dict, role: str, meta: dict, card_text: str, override: dict | None) -> tuple[str | None, str]:
    """The tier for this card and a note saying how it was chosen ("" when staffing is off)."""
    settings, tiers = data.get("staffing"), data.get("tiers", {})
    if not settings or role not in settings.get("roles", []):
        return None, ""
    if any((override or {}).get(k) for k in ("engine", "provider", "model")):
        return None, ""
    if meta.get("tier"):
        if meta["tier"] not in tiers:
            raise CardError(f"tier '{meta['tier']}' is not in tiers; known: {', '.join(tiers)}")
        name, note = meta["tier"], f"tier {meta['tier']} (card)"
    else:
        try:
            name, p = ask(data, card_text)
        except ConfigError as exc:
            return None, f"staffing skipped: {exc}"
        except (http_call.HttpError, KeyError, TypeError) as exc:
            return None, f"staffing failed: {exc}"
        note = f"staffed {name} ({settings['model']}" + (f" {p:.2f})" if p is not None else ")")
    order = tier_order(data)
    tags = meta.get("tags") or []
    for tag in [tags] if isinstance(tags, str) else tags:
        floor = settings.get("floor", {}).get(tag)
        if floor and order.index(name) < order.index(floor):
            name = floor
            note += f" → {floor} (tag {tag})"
    return name, note


def ask(data: dict, card_text: str) -> tuple[str, float | None]:
    """One call to the staffing model: the tier it picks for this card, and its probability."""
    settings, tiers = data["staffing"], data.get("tiers", {})
    r = config.resolve_model(data, settings["model"])
    if not os.environ.get(r.provider_cfg["key_env"]):
        raise ConfigError(f"${r.provider_cfg['key_env']} is not set")
    questions = {"tier": {"type": "choice", "instructions": settings["question"],
                          "criteria": {t: settings["choices"][t] for t in tiers}}}
    req = http_call.build_request(r, "", card_text[:MAX_CARD_CHARS], questions)
    answer = http_call.send(req, os.environ, timeout=60)["answers"]["tier"]
    return answer["choice"], (answer.get("probabilities") or {}).get(answer["choice"])
