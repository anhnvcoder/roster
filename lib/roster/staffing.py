"""Staffing: pick the tier (engine, provider, model, effort) for one card.

`tiers` in the config are seats, junior to expert; whoever sits in a seat is config, so moving
the junior seat from Haiku to DeepSeek is one line. For the roles listed in `staffing`, a card
that names its `tier` gets that seat; otherwise a decisions model (Jev) reads the card and picks
one. When the card comes back for a fix round, it moves one seat up from the one it last used
instead; back from `blocked` (a question, not a fix round) it keeps that seat. A card tag can set a floor (`security` → at least `senior`), and so can the card's
`review:` level (`judgment` → at least `senior`). Explicit `--engine`,
`--provider` or `--model` on the command line skip staffing.
"""
from __future__ import annotations

import os

from . import config, http_call
from .card import LEAD_DECISION, CardError, parse
from .config import ConfigError

MAX_CARD_CHARS = 60_000


def tier_order(data: dict) -> list[str]:
    return list(config.section(data, "tiers"))


def pick(data: dict, role: str, meta: dict, card_text: str, override: dict | None,
         recheck: bool = False, asked: bool = False) -> tuple[str | None, str]:
    """The tier for this card and a note saying how it was chosen ("" when staffing is off).
    `recheck`: the card finished and no review asked for changes since, so this run checks it
    again (code elsewhere changed) and keeps its seat. `asked`: a review asked for changes since
    the card's last run, which then was no question: it stopped waiting on CI, say."""
    settings, tiers = config.section(data, "staffing"), config.section(data, "tiers")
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
    elif recheck and meta.get("tier_used") in tiers:
        name, note = meta["tier_used"], f"tier {meta['tier_used']} again (a finished card checked again)"
    elif meta.get("status") in ("blocked", "doing") and not asked and meta.get("tier_used") in tiers:
        # the last run, a fix round or not, stopped on a question, or was cut off from outside (a
        # card still `doing` is staffed only when no run holds it): whoever sat there was not wrong
        how = "stopped blocked" if meta["status"] == "blocked" else "was cut off"
        name, note = meta["tier_used"], f"tier {meta['tier_used']} again (the last run {how})"
    elif fix_round and meta.get("tier_used") in tiers:
        # the card is back for a fix: whoever sat there last time did not get it right
        previous = meta["tier_used"]
        name = order[min(order.index(previous) + 1, len(order) - 1)]
        # a profile may seat two tiers alike (agy: staff and expert both neon xhigh): say so, so the
        # main session does not take a third round for a stronger worker
        same = "; the same seat as before" if name != previous and tiers[name] == tiers[previous] else ""
        note = (f"escalated {previous} → {name} (fix round {fix_round}{same})" if name != previous
                else f"tier {name}, already the top (fix round {fix_round})")
    elif meta.get("tier_used") in tiers:
        # runs so far all stopped blocked: the question was the problem, not whoever sat there
        name, note = meta["tier_used"], f"tier {meta['tier_used']} again (the last run stopped blocked)"
    else:
        try:
            name, p, split = ask(data, card_text)
            note = (f"staffed {name} ({settings['model']}" + (f" {p:.2f}" if p is not None else "")
                    + (f"; {split}" if split else "") + ")")
        except (ConfigError, http_call.HttpError, KeyError, TypeError) as exc:
            # without Jev the card still gets a tier, so a security card meets its floor and a fix
            # round moves it up a seat
            name = "mid" if "mid" in tiers else order[0]
            note = f"tier {name} (no Jev: {exc})"
    tags = meta.get("tags") or []
    for tag in [tags] if isinstance(tags, str) else tags:
        floor = settings.get("floor", {}).get(tag)
        if floor and order.index(name) < order.index(floor):
            name = floor
            note += f" → {floor} (tag {tag})"
    # a card the lead marked `review: judgment` needs judgment to write as well as to review; the
    # lead writes that line in the card's body (`review:` in the frontmatter is the gate's guess)
    lead = LEAD_DECISION.search(parse(card_text)[1])
    level = lead.group(1).lower() if lead else ""
    floor = settings.get("review_floor", {}).get(level)
    if floor and order.index(name) < order.index(floor):
        name = floor
        note += f" → {floor} (review {level})"
    return name, note


def _attempts(meta: dict) -> int:
    try:
        return int(meta.get("attempts") or 0)
    except ValueError:
        return 0


def ask(data: dict, card_text: str) -> tuple[str, float | None, str]:
    """One call to the staffing model: the tier it picks for this card, its probability, and a
    note when the two orders disagreed ('' otherwise).

    Jev leans towards the option listed first, so the same question is asked a second time with
    the tiers in reverse order, in the same call; when the answers differ, the higher tier wins
    (a seat too low costs a fix round)."""
    settings, tiers = config.section(data, "staffing"), config.section(data, "tiers")
    r = config.resolve_model(data, settings["model"])
    if not os.environ.get(r.provider_cfg["key_env"]):
        raise ConfigError(f"${r.provider_cfg['key_env']} is not set")
    # a tier with no description is never picked, only reached by escalation (Fable after Opus)
    criteria = {t: settings["choices"][t] for t in tiers if t in settings["choices"]}
    questions = {"tier": {"type": "choice", "instructions": settings["question"], "criteria": criteria},
                 "tier_reversed": {"type": "choice", "instructions": settings["question"],
                                   "criteria": dict(reversed(criteria.items()))}}
    req = http_call.build_request(r, "", card_text[:MAX_CARD_CHARS], questions)
    answers = http_call.send(req, os.environ, timeout=60)["answers"]
    first, second = answers["tier"], answers["tier_reversed"]
    order = list(tiers)
    pick = max((first, second), key=lambda a: order.index(a["choice"]))
    p = (pick.get("probabilities") or {}).get(pick["choice"])
    if first["choice"] == second["choice"]:
        return pick["choice"], p, ""
    return pick["choice"], p, f"{first['choice']} in tier order, {second['choice']} reversed"
