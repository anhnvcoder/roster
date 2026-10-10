"""Staffing: pick the tier (engine, provider, model, effort) for one card.

`tiers` in the config are seats, junior to expert; whoever sits in a seat is config, so moving
the junior seat from Haiku to DeepSeek is one line. For the roles listed in `staffing`, a card
that names its `tier` gets that seat; otherwise a decisions model (Jev) reads the card and picks
one. When the card comes back for a fix round, it moves one seat up from the one it last used
instead; back from `blocked` (a question, not a fix round) it keeps that seat. A card tag can set a floor (`security` → at least `senior`). Explicit `--engine`,
`--provider` or `--model` on the command line skip staffing.
"""
from __future__ import annotations

import os

from . import config, http_call
from .card import CardError
from .config import ConfigError

MAX_CARD_CHARS = 60_000


def tier_order(data: dict) -> list[str]:
    return list(config.section(data, "tiers"))


def pick(data: dict, role: str, meta: dict, card_text: str, override: dict | None) -> tuple[str | None, str]:
    """The tier for this card and a note saying how it was chosen ("" when staffing is off)."""
    settings, tiers = data.get("staffing"), config.section(data, "tiers")
    if not settings or role not in settings.get("roles", []) or not tiers:
        return None, ""
    if any((override or {}).get(k) for k in ("engine", "provider", "model")):
        return None, ""
    order = tier_order(data)
    fix_round = _attempts(meta)
    if meta.get("tier"):
        if meta["tier"] not in tiers:
            raise CardError(f"tier '{meta['tier']}' is not in tiers; known: {', '.join(tiers)}")
        name, note = meta["tier"], f"tier {meta['tier']} (card)"
    elif fix_round and meta.get("tier_used") in tiers:
        # the card is back for a fix: whoever sat there last time did not get it right
        previous = meta["tier_used"]
        name = order[min(order.index(previous) + 1, len(order) - 1)]
        note = (f"escalated {previous} → {name} (fix round {fix_round})" if name != previous
                else f"tier {name}, already the top (fix round {fix_round})")
    elif meta.get("tier_used") in tiers:
        # runs so far all stopped blocked: the question was the problem, not whoever sat there
        name, note = meta["tier_used"], f"tier {meta['tier_used']} again (the last run stopped blocked)"
    else:
        try:
            name, p = ask(data, card_text)
        except ConfigError as exc:
            return None, f"staffing skipped: {exc}"
        except (http_call.HttpError, KeyError, TypeError) as exc:
            return None, f"staffing failed: {exc}"
        note = f"staffed {name} ({settings['model']}" + (f" {p:.2f})" if p is not None else ")")
    tags = meta.get("tags") or []
    for tag in [tags] if isinstance(tags, str) else tags:
        floor = settings.get("floor", {}).get(tag)
        if floor and order.index(name) < order.index(floor):
            name = floor
            note += f" → {floor} (tag {tag})"
    return name, note


def _attempts(meta: dict) -> int:
    try:
        return int(meta.get("attempts") or 0)
    except ValueError:
        return 0


def ask(data: dict, card_text: str) -> tuple[str, float | None]:
    """One call to the staffing model: the tier it picks for this card, and its probability."""
    settings, tiers = data["staffing"], config.section(data, "tiers")
    r = config.resolve_model(data, settings["model"])
    if not os.environ.get(r.provider_cfg["key_env"]):
        raise ConfigError(f"${r.provider_cfg['key_env']} is not set")
    # a tier with no description is never picked, only reached by escalation (Fable after Opus)
    questions = {"tier": {"type": "choice", "instructions": settings["question"],
                          "criteria": {t: settings["choices"][t] for t in tiers if t in settings["choices"]}}}
    req = http_call.build_request(r, "", card_text[:MAX_CARD_CHARS], questions)
    answer = http_call.send(req, os.environ, timeout=60)["answers"]["tier"]
    return answer["choice"], (answer.get("probabilities") or {}).get(answer["choice"])
