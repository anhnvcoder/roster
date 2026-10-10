"""`roster review <card>`: a dev card's change reviewed on the seat its risk calls for, or a lead
card's plan critiqued by the advisor on the `plan` seat.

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


def _tags_line(meta: dict) -> str:
    tags = meta.get("tags") or []
    tags = [tags] if isinstance(tags, str) else tags
    return f"tags: [{', '.join(tags)}]\n" if tags else ""


def plan_card(lead_path: Path, meta: dict) -> Path:
    """Write (or refresh) the advisor card for a lead card: the plan is the lead card and the
    cards it wrote beside it."""
    path = lead_path.with_name(f"{lead_path.stem}-review.md")
    if path.is_file():
        card.set_fields(path, {"status": "todo"})
        return path
    others = sorted(p for p in lead_path.parent.glob("*.md")
                    if p != lead_path and not p.stem.endswith("-review"))
    listed = "\n".join(f"- `{p}`" for p in others) or "- (the lead wrote no cards)"
    cid = meta.get("id", lead_path.stem)
    path.write_text(f"""---
id: {cid}-review
role: advisor
status: todo
updated: {card.now_utc()}
attempts: 0
{_tags_line(meta)}owns: []
---
# {cid}-review — critique the plan of card {cid}

## Goal
Critique the plan before anything is built: the lead card and the cards it wrote, against the
lead card's Goal and the code they refer to.

## Read first
- `{lead_path}` (the lead card: the goal and its Result)
{listed}

## Edge cases
- A card that asks for something the project's rules forbid is a P1 finding.

## Definition of Done
- [ ] "## Result" starts with the verdict and lists findings with severity, card and what to change

## Result
<!-- worker: at most 15 lines -->

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
""", encoding="utf-8")
    return path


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
{_tags_line(meta)}owns: []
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
           out=print, model: str | None = None) -> int:
    """`model` names the reviewer's model outright (the user asked for it), on the seat's engine
    and provider; like any explicit --model it is not held back by model_guards."""
    dev_path = dev_path.resolve()
    meta, body = card.read(dev_path)
    if meta.get("role") == "lead":
        return _review_plan(cfg, dev_path, meta, dry_run, out, model)
    if meta.get("role") != "dev":
        raise ConfigError(f"{dev_path.name} is a '{meta.get('role')}' card; review takes a dev or lead card")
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
            return runner.run(cfg, "reviewer", target, {"model": model}, True, out, seat, why)
        finally:
            if not existed:
                target.unlink()
    return runner.run(cfg, "reviewer", review_card(dev_path, meta), {"model": model}, out=out, seat=seat, note=why)


def _review_plan(cfg: Config, lead_path: Path, meta: dict, dry_run: bool, out, model: str | None = None) -> int:
    """The advisor critiques the lead's plan on the `plan` seat."""
    seats = config.section(cfg.data, "review")
    seat = ("plan", seats["plan"]) if "plan" in seats else None
    target = lead_path.with_name(f"{lead_path.stem}-review.md")
    existed = target.is_file()
    if dry_run and not existed:
        out(f"# would write {target.name} (role advisor, the lead card and the cards beside it)")
    path = plan_card(lead_path, meta) if not (dry_run and existed) else target
    try:
        return runner.run(cfg, "advisor", path, {"model": model}, dry_run, out, seat, "plan review")
    finally:
        if dry_run and not existed:
            path.unlink()
