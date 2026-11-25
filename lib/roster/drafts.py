"""Cards roster writes for the main session to finish, so a run starts from its sources rather than
from a blank page:

- `roster draft <slug> --from <file>…`: a new run whose lead card points at a ticket or spec the
  project already holds (a Backlog snapshot, an issue saved as Markdown, a DoD). The main session
  fills in what the files cannot say (scope, constraints, worktrees) before the lead runs.
- `roster explore <slug> --target <where>`: a new run with one tester card that uses the product
  like a user, along the project's feature map when it has one, and reports each defect as a
  finding with its reproduction and evidence. The main session turns each P0/P1 into a dev card;
  nothing is fixed or merged on its own.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from . import card
from .config import Config, ConfigError

HEAD = """---
id: {cid}
role: {role}
status: todo
updated: {now}
attempts: 0
owns:
{owns}---
"""
TAIL = """
## Result
<!-- worker: at most 15 lines -->

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
"""


def _new_run(cfg: Config, slug: str) -> tuple[str, Path]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise ConfigError(f"'{slug}' is not a slug: lowercase letters, digits and dashes")
    run = f"{dt.datetime.now().strftime('%y%m%d')}-{slug}"
    cards = cfg.project_root / ".roster" / "runs" / run / "cards"
    if cards.exists():
        raise ConfigError(f"run {run} exists already")
    cards.mkdir(parents=True)
    return run, cards


def draft(cfg: Config, slug: str, sources: list[Path], out=print) -> int:
    root = cfg.project_root
    files = []
    for src in sources:
        path = (Path.cwd() / src).resolve()
        if not path.is_file():
            raise ConfigError(f"{src}: no such file")
        try:
            files.append(path.relative_to(root))
        except ValueError:
            raise ConfigError(f"{src} is outside the project: a worker can read only what the project holds") from None
    run, cards = _new_run(cfg, slug)
    first = files[0]
    title = next((ln.lstrip("# ").strip() for ln in (root / first).read_text(encoding="utf-8", errors="replace")
                  .splitlines() if ln.strip()), slug)[:100]
    path = cards / "00-plan.md"
    path.write_text(HEAD.format(cid="00-plan", role="lead", now=card.now_utc(),
                                owns=f"  - .roster/runs/{run}/cards/\n") + f"""# 00-plan — {title}

## Goal
Plan the work that {"these files ask" if len(files) > 1 else "this file asks"} for, read in full before anything
else: {", ".join(f"`{f}`" for f in files)}. Where they leave a choice open, list it under Blockers / Questions
instead of picking one.
<!-- main session: add what the files cannot say (scope, deadline, constraints, worktrees and
branches), then delete this comment before `roster run lead` -->

## Read first
{chr(10).join(f"- `{f}`" for f in files)}
""" + TAIL, encoding="utf-8")
    out(f"wrote .roster/runs/{run}/cards/00-plan.md: finish its Goal (the comment says what), then "
        f"`roster run lead .roster/runs/{run}/cards/00-plan.md`")
    return 0


def explore(cfg: Config, slug: str, target: str, out=print) -> int:
    run, cards = _new_run(cfg, slug)
    fmap = cfg.data.get("feature_map")
    has_map = bool(fmap) and (cfg.project_root / fmap).is_file()
    evidence = f".roster/runs/{run}/evidence/10-explore/"
    route = (f"Walk every feature of `{fmap}` the way its routes say, and check what its proofs say"
             if has_map else "Walk the product's main flows as a user would (sign up or in, the core task, "
                                 "payment or upload if it has them, settings, errors on bad input)")
    path = cards / "10-explore.md"
    path.write_text(HEAD.format(cid="10-explore", role="tester", now=card.now_utc(),
                                owns=f"  - {evidence}\n") + f"""# 10-explore — use the product as a user and report what breaks

## Goal
{route}, on `{target}`. Report each defect you can reproduce; fix nothing. The main session turns
each P0/P1 into a dev card, so a finding needs enough to rebuild it without you.

## Read first
- {f"`{fmap}`" if has_map else "the project's README and docs on how to start and reach it"}

## Edge cases
- Use test accounts and test data only; never a production account, payment or message to a real person.
- A defect already in the project's known issues or open cards: name it once, as known.

## Definition of Done
- [ ] Result: `Gate: PASS` (nothing found) or `Gate: FAIL`, then one line per defect, worst first:
  `P1 [kind] route or screen — what is wrong — steps → expected vs actual`
- [ ] each defect has its proof in `{evidence}` (screenshot, video, log or request), named in its line
""" + TAIL, encoding="utf-8")
    out(f"wrote .roster/runs/{run}/cards/10-explore.md"
        + ("" if has_map else " (no feature_map in .roster.json: it walks the main flows)")
        + f": `roster run tester .roster/runs/{run}/cards/10-explore.md`")
    return 0
