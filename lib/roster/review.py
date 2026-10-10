"""`roster review <dev card>`: review a dev card's change on the seat its risk calls for.

The level comes from facts already on the card, in this order: a `security` tag means
judgment; the review gate's answer (`review`, `review_p`) decides next, except that a
probability inside `review.borderline` counts as judgment; then the lead's `review:` line in the
card; with none of these, judgment. `review: none` skips the review unless a level is given.
The reviewer gets its own card, `<id>-review.md` beside the dev card, scoped to the dev card's
owned paths; a later review of the same card (after a fix round) reuses it.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import card, config, runner
from .config import Config, ConfigError

LEVELS = ("judgment", "pattern")
LEAD_DECISION = re.compile(r"review:\s*\**\s*(judgment|pattern|none)", re.I)


def level_of(data: dict, meta: dict, body: str) -> tuple[str, str]:
    """The review level for a dev card and why."""
    tags = meta.get("tags") or []
    if "security" in ([tags] if isinstance(tags, str) else tags):
        return "judgment", "review judgment (tag security)"
    low, high = config.section(data, "review").get("borderline", [0.5, 0.5])
    if meta.get("review") in LEVELS:
        try:
            p = float(meta.get("review_p", ""))
        except ValueError:
            return meta["review"], f"review {meta['review']} (gate)"
        if low <= p <= high:
            return "judgment", f"review judgment (gate {p:.2f} is borderline)"
        return meta["review"], f"review {meta['review']} (gate {p:.2f})"
    lead = LEAD_DECISION.search(body)
    if lead:
        return lead.group(1).lower(), f"review {lead.group(1).lower()} (lead)"
    return "judgment", "review judgment (no decision on the card)"


def review_card(dev_path: Path, meta: dict) -> Path:
    """Write (or refresh) the reviewer card for a dev card and return its path."""
    path = dev_path.with_name(f"{dev_path.stem}-review.md")
    owns = meta.get("owns") or []
    if path.is_file():
        card.set_fields(path, {"status": "todo"})
        return path
    scope = "\n".join(f"- `{o}`" for o in owns) or "- (the dev card owns no paths)"
    path.write_text(f"""---
id: {meta.get('id', dev_path.stem)}-review
role: reviewer
status: todo
updated: {card.now_utc()}
attempts: 0
owns: []
---
# {meta.get('id', dev_path.stem)}-review — review the change of card {meta.get('id', dev_path.stem)}

## Goal
Review the uncommitted change under the paths the dev card owns, against that card's Goal,
Edge cases and Definition of Done. Run its checks where they are safe to run. The constraints the
dev card states (databases, hosts, commands not to run) bind you too.

Paths under review:
{scope}

## Read first
- `{dev_path}` (the dev card: what was asked, and its Result)
- the diff: `git diff` of the paths above, plus any new files there

## Edge cases
- Changes outside these paths are findings, not part of the work.

## Definition of Done
- [ ] "## Result" starts with the verdict and lists findings with severity, location and how each shows

## Result
<!-- worker: at most 15 lines -->

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
""", encoding="utf-8")
    return path


def review(cfg: Config, dev_path: Path, level: str | None = None, dry_run: bool = False,
           out=print) -> int:
    dev_path = dev_path.resolve()
    meta, body = card.read(dev_path)
    if meta.get("role") != "dev":
        raise ConfigError(f"{dev_path.name} is a '{meta.get('role')}' card; review takes a dev card")
    if level:
        why = f"review {level} (asked)"
    else:
        level, why = level_of(cfg.data, meta, body)
    if level == "none":
        out(f"{meta.get('id', dev_path.stem)}: {why}, so no review runs; pass --level to review anyway")
        return 0
    seats = config.section(cfg.data, "review")
    seat = (level, seats[level]) if level in seats else None
    target = dev_path.with_name(f"{dev_path.stem}-review.md")
    if dry_run:
        existed = target.is_file()
        if not existed:  # a dry run changes nothing: write the card only to show its command
            out(f"# would write {target.name} (role reviewer, scope: {', '.join(meta.get('owns') or []) or 'none'})")
            review_card(dev_path, meta)
        try:
            return runner.run(cfg, "reviewer", target, dry_run=True, out=out, seat=seat, note=why)
        finally:
            if not existed:
                target.unlink()
    return runner.run(cfg, "reviewer", review_card(dev_path, meta), out=out, seat=seat, note=why)
