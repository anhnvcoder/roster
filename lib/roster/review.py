"""`roster review <card>`: a dev card's change reviewed on the seat its risk calls for, or a lead
card's plan critiqued by the advisor on the `plan` seat.

The level comes from facts already on the card: a `security` tag means judgment; otherwise
the higher of the review gate's answer (`review`, `review_p`; a probability inside
`review.borderline` counts as judgment) and the `review:` line the lead or the main session
wrote in the card, so the gate can raise a review but never lower one. With neither, judgment.
`review: none` skips the review unless the gate or a level asks for one.
The reviewer gets its own card, `<id>-review.md` beside the dev card, scoped to the dev card's
owned paths; a later review of the same card (after a fix round) reuses it, with the previous
verdict moved under "## Previous review".

A plan can also be critiqued by more advisors when the user asks (`--also <profile>`): each sits
on that profile's `plan` seat, writes its own card `<id>-review-<profile>.md`, and all of them
run side by side without seeing each other's verdict.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from . import card, config, runner
from .config import Config, ConfigError

LEVELS = ("judgment", "pattern")
LEAD_DECISION = re.compile(r"review:\s*\**\s*(judgment|pattern|none)", re.I)


RANK = {"none": 0, "pattern": 1, "judgment": 2}


def level_of(data: dict, meta: dict, body: str) -> tuple[str, str]:
    """The review level for a dev card and why."""
    tags = meta.get("tags") or []
    if "security" in ([tags] if isinstance(tags, str) else tags):
        return "judgment", "review judgment (tag security)"
    found = []
    if meta.get("review") in LEVELS:
        low, high = config.section(data, "review").get("borderline", [0.5, 0.5])
        try:
            p = float(meta.get("review_p", ""))
        except ValueError:
            found.append((meta["review"], "gate"))
        else:
            borderline = low <= p <= high
            on = f" {meta['review_on']}" if meta.get("review_on") else ""
            found.append(("judgment" if borderline else meta["review"],
                          f"gate {p:.2f}{on}" + (" is borderline" if borderline else "")))
    lead = LEAD_DECISION.search(body)
    if lead:
        found.append((lead.group(1).lower(), "card"))
    if not found:
        return "judgment", "review judgment (no decision on the card)"
    level = max(found, key=lambda f: RANK[f[0]])[0]
    reasons = [why for lv, why in found if lv == level] + [f"{why} said {lv}" for lv, why in found if lv != level]
    return level, f"review {level} ({'; '.join(reasons)})"


def _tags_line(meta: dict) -> str:
    tags = meta.get("tags") or []
    tags = [tags] if isinstance(tags, str) else tags
    return f"tags: [{', '.join(tags)}]\n" if tags else ""


PLACEHOLDER = "<!-- worker: at most 15 lines -->"


def _new_round(path: Path) -> Path:
    """Another round on an existing review card: the last verdict moves under "## Previous
    review" and Result is empty again, so this round's verdict is written on its own."""
    previous = "\n".join(ln for ln in card.section(card.read(path)[1], "## Result").split("\n")
                         if ln.strip() != PLACEHOLDER).strip()
    if previous:
        card.set_section(path, "## Previous review", previous, before="## Result")
        card.set_section(path, "## Result", PLACEHOLDER)
    card.set_fields(path, {"status": "todo"})
    return path


REVIEW_CARD = re.compile(r"-review(-[\w.-]+)?$")


def plan_card(lead_path: Path, meta: dict, advisor: str = "") -> Path:
    """Write (or refresh) the card of one advisor for a lead card (`advisor` names an extra one):
    the plan is the lead card and the cards it wrote beside it."""
    suffix = f"-review-{advisor}" if advisor else "-review"
    path = lead_path.with_name(f"{lead_path.stem}{suffix}.md")
    if path.is_file():
        return _new_round(path)
    others = sorted(p for p in lead_path.parent.glob("*.md")
                    if p != lead_path and not REVIEW_CARD.search(p.stem))
    listed = "\n".join(f"- `{p}`" for p in others) or "- (the lead wrote no cards)"
    cid = meta.get("id", lead_path.stem)
    path.write_text(f"""---
id: {cid}{suffix}
role: advisor
status: todo
updated: {card.now_utc()}
attempts: 0
{_tags_line(meta)}owns: []
---
# {cid}{suffix} — critique the plan of card {cid}

## Goal
Critique the plan before anything is built: the lead card and the cards it wrote, against the
lead card's Goal and the code they refer to.

## Read first
- `{lead_path}` (the lead card: the goal and its Result)
{listed}

## Edge cases
- A card that asks for something the project's rules forbid is a P1 finding.
- Other advisors may critique the same plan on their own: do not read the other
  `{lead_path.stem}-review*.md` cards; your verdict is yours.

## Definition of Done
- [ ] Result starts with the verdict and lists findings with severity, card and what to change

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
        return _new_round(path)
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
- [ ] Result starts with the verdict and lists findings with severity, location and how each shows

## Result
<!-- worker: at most 15 lines -->

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
""", encoding="utf-8")
    return path


def review(cfg: Config, dev_path: Path, level: str | None = None, dry_run: bool = False,
           out=print, override: dict | None = None, also: list[str] = ()) -> int:
    """`override` (--engine, --provider, --model, --effort) names who reviews outright, in place of
    the seat's entry, when the user asked for it; like any explicit --model it is not held back by
    model_guards. `also` names profiles whose advisors critique a plan too."""
    dev_path = dev_path.resolve()
    meta, body = card.read(dev_path)
    if meta.get("role") == "lead":
        return _review_plan(cfg, dev_path, meta, dry_run, out, override, also)
    if also:
        raise ConfigError("--also adds advisors to a plan review; it takes a lead card")
    if meta.get("role") != "dev":
        raise ConfigError(f"{dev_path.name} is a '{meta.get('role')}' card; review takes a dev or lead card")
    if level:
        why = f"review {level} (asked)"
    else:
        level, why = level_of(cfg.data, meta, body)
    if level == "none":
        out(f"{meta.get('id', dev_path.stem)}: {why}, so no review runs; pass --level to review anyway")
        return 0
    tags = meta.get("tags") or []
    secure = level == "judgment" and "security" in ([tags] if isinstance(tags, str) else tags)
    # a security card's judgment review sits on its own seat when the profile has one (Opus xhigh)
    seat = ("review", "security") if secure and "security" in config.section(cfg.data, "review") else ("review", level)
    target = dev_path.with_name(f"{dev_path.stem}-review.md")
    if dry_run:
        existed = target.is_file()
        if not existed:  # a dry run changes nothing: write the card only to show its command
            out(f"# would write {target.name} (role reviewer, scope: {', '.join(meta.get('owns') or []) or 'none'})")
            review_card(dev_path, meta)
        try:
            return runner.run(cfg, "reviewer", target, override, True, out, seat, why)
        finally:
            if not existed:
                target.unlink()
    return runner.run(cfg, "reviewer", review_card(dev_path, meta), override, out=out, seat=seat, note=why)


def _review_plan(cfg: Config, lead_path: Path, meta: dict, dry_run: bool, out,
                 override: dict | None = None, also: list[str] = ()) -> int:
    """The advisor critiques the lead's plan on the `plan` seat; each profile in `also` adds an
    advisor on its own `plan` seat. Several run side by side; the exit code is the worst one."""
    seat = ("review", "plan")
    tags = meta.get("tags") or []
    tags = [tags] if isinstance(tags, str) else tags
    main = config.chain(cfg.data)[0]
    advisors = [("", cfg, override)]
    for name in dict.fromkeys(also):
        if name == main:
            raise ConfigError(f"--also {name}: the plan's main advisor already sits on profile {name}")
        extra = Config(config.deep_merge(cfg.data, {"profile": name}), cfg.project_root, cfg.project_file)
        config.resolve(extra.data, "advisor", tags=tags, seat=seat)  # refuse before any advisor starts
        advisors.append((name, extra, None))
    if dry_run:
        return max(_plan_dry_run(c, lead_path, meta, name, o, out, seat) for name, c, o in advisors)
    paths = [plan_card(lead_path, meta, name) for name, _, _ in advisors]
    if len(advisors) == 1:
        return runner.run(cfg, "advisor", paths[0], override, False, out, seat, "plan review")
    with ThreadPoolExecutor(len(advisors)) as pool:
        futures = [pool.submit(runner.run, c, "advisor", path, o, False, out, seat,
                               f"plan review ({name or 'main'})")
                   for (name, c, o), path in zip(advisors, paths)]
        try:
            wait(futures)
        except BaseException:
            runner.STOPPING.set()  # interrupted: stop every advisor's worker, not just one
            raise
    return max(f.result() for f in futures)


def _plan_dry_run(cfg: Config, lead_path: Path, meta: dict, name: str, override: dict | None,
                  out, seat: tuple[str, str]) -> int:
    target = lead_path.with_name(f"{lead_path.stem}-review{'-' + name if name else ''}.md")
    existed = target.is_file()
    if not existed:  # a dry run changes nothing: write the card only to show its command
        out(f"# would write {target.name} (role advisor, the lead card and the cards beside it)")
        plan_card(lead_path, meta, name)
    try:
        return runner.run(cfg, "advisor", target, override, True, out, seat, "plan review")
    finally:
        if not existed:
            target.unlink()
