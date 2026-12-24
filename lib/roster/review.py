"""`roster review <card>`: a dev card's change reviewed on the seat its risk calls for, or a lead
card's plan critiqued by the advisor on the `plan` seat.

The level comes from facts already on the card: a `security` or `docs` tag means judgment; otherwise
the higher of the review gate's answer (`review`, `review_p`; a probability inside
`review.borderline` counts as judgment) and the `review:` line the lead or the main session
wrote in the card, so the gate can raise a review but never lower one. With neither, judgment.
`review: none` skips the review unless the gate or a level asks for one.
The reviewer gets its own card, `<id>.review.md` beside the dev card, scoped to the dev card's
owned paths; a later review of the same card (after a fix round) reuses it, with the previous
verdict moved under "## Previous review".

A plan can also be critiqued by more advisors when the user asks (`--also <profile>`): each sits
on that profile's `plan` seat, writes its own card `<id>.review-<profile>.md`, and all of them
run side by side without seeing each other's verdict.

`--final` on a lead card reviews the run's whole change as one, on the `final` seat, in
`<id>.final-review.md`: what falls between the cards each reviewed on its own. Runs that named
review cards `<id>-review.md` before keep that form.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from . import active, card, config, quota, runner
from .config import Config, ConfigError

LEVELS = ("judgment", "pattern")
LEAD_DECISION = runner.LEAD_DECISION


RANK = {"none": 0, "pattern": 1, "judgment": 2}
# gate questions whose risk is a security one: such a change gets the security review seat
SECURITY_RISKS = ("auth", "privacy", "secrets", "untrusted")


def gate_p(meta: dict) -> str:
    """The probability to show for the gate's answer: the deciding question's own (`review_on_p`),
    which a card gated before that field does not have."""
    return str(meta.get("review_on_p") or meta.get("review_p") or "")


def level_of(data: dict, meta: dict, body: str) -> tuple[str, str]:
    """The review level for a dev card and why."""
    tags = meta.get("tags") or []
    tags = [tags] if isinstance(tags, str) else tags
    for tag in ("security", "docs"):  # a docs card's claims need checking against its sources
        if tag in tags:
            return "judgment", f"review judgment (tag {tag})"
    found = []
    if meta.get("review") in LEVELS:
        # a lite run takes the gate's verdict at its own threshold: no borderline band widens it
        low, high = [1, 0] if data.get("lite") else config.section(data, "review").get("borderline", [0.5, 0.5])
        try:
            p = float(meta.get("review_p", ""))
        except ValueError:
            found.append((meta["review"], "gate"))
        else:
            borderline = low <= p <= high
            on = f" {meta['review_on']}" if meta.get("review_on") else ""
            shown = gate_p(meta)
            borderline = borderline and meta["review"] != "judgment"  # one the gate raised itself is no close call
            if borderline and shown != f"{p:.2f}":
                shown, on = f"{p:.2f}", ""  # the band read another question than the one named
            found.append(("judgment" if borderline else meta["review"],
                          f"gate {shown}{on}" + (" is borderline" if borderline else "")))
    lead = LEAD_DECISION.search(body)
    if lead:
        found.append((lead.group(1).lower(), "card"))
    if not found:
        return "judgment", "review judgment (no decision on the card)"
    level = max(found, key=lambda f: RANK[f[0]])[0]
    reasons = [why for lv, why in found if lv == level] + [f"{why} said {lv}" for lv, why in found if lv != level]
    return level, f"review {level} ({'; '.join(reasons)})"


def unreviewed(data: dict, cards_dir: Path) -> str:
    """The finished dev cards whose level asks for a review that has none, each with its level."""
    names = []
    for path in sorted(cards_dir.glob("*.md")):
        meta, body = card.read(path)
        if meta.get("role") != "dev" or meta.get("status") != "done":
            continue
        if (any(list(cards_dir.glob(f"{path.stem}{sep}review*.md")) for sep in ".-") or left_to_final(path, meta)
                or runner.outside_review(body)):
            continue
        level = level_of(data, meta, body)[0]
        if level != "none":
            names.append(f"{path.stem} ({level})")
    return ", ".join(names)


CARD_REVIEWS = ("security", "none")


def left_to_final(card_path: Path, meta: dict) -> bool:
    """Whether a dev card's own review is left to the run's final review: the run's run.json says
    `"card_reviews": "security"` (only cards tagged security are reviewed one by one) or `"none"`
    (none is), for a run short of time or quota. A review run by hand still runs."""
    mode = runner.run_setting(card_path, "card_reviews")
    return mode == "none" or (mode == "security" and "security" not in _tags(meta))


def _uses_line(meta: dict) -> str:
    """A review runs the dev card's checks, so it holds what the dev card uses."""
    uses = meta.get("uses") or []
    uses = [uses] if isinstance(uses, str) else uses
    return f"uses: [{', '.join(uses)}]\n" if uses else ""


def _off_sandbox(meta: dict) -> bool:
    """A dev card out of the sandbox (its checks open a socket, run a browser): its reviewer runs
    them again, so it is out too. It still owns nothing, and roster fails what it changes."""
    return str(meta.get("sandbox", "")).lower() in ("false", "off", "no")


def _tags_line(meta: dict) -> str:
    tags = meta.get("tags") or []
    tags = [tags] if isinstance(tags, str) else tags
    return f"tags: [{', '.join(tags)}]\n" if tags else ""


# no limit on P0 and P1: with 15 lines in all, 43% of Astra's plan critiques stopped at exactly 14
# findings, and what was left out cost another round (docs/proposals.md)
PLACEHOLDER = "<!-- worker: every P0 and P1, one line each, however many; the rest in at most 15 lines -->"
BLOCKERS_PLACEHOLDER = "<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->"


def _result_of(body: str) -> str:
    # by its shape, not its text: a card written before the text changed still holds the old one
    lines = card.section(body, "## Result").split("\n")
    return "\n".join(ln for ln in lines
                     if not (ln.strip().startswith("<!-- worker:") and ln.strip().endswith("-->"))).strip()


def _new_round(path: Path) -> Path:
    """Another round on an existing review card: the last verdict, with that round's Blockers /
    Questions, moves under "## Previous review" and both are empty again, so this round's verdict
    and notes are written on their own (a stale `Assumed:` line read as this round's own)."""
    meta, body = card.read(path)
    previous = _result_of(body)
    if previous:
        notes = card.section(body, card.BLOCKERS).replace(BLOCKERS_PLACEHOLDER, "").strip()
        card.set_section(path, "## Previous review", "\n".join(filter(None, [previous.strip(), notes])),
                         before="## Result")
        card.set_section(path, "## Result", PLACEHOLDER)
        card.set_section(path, card.BLOCKERS, BLOCKERS_PLACEHOLDER)
    fields = {"status": "todo"}
    root = path.parents[4]  # <root>/.roster/runs/<run>/cards/<card>.md
    if meta.get("status") == "doing" and not active.running(root, path.relative_to(root).as_posix()):
        # the last round was cut off (quota, login, outage, killed) before it gave a verdict: the
        # attempt it counted is no round, as for any card left doing (runner.prepare)
        fields["attempts"] = max(runner.attempts_of(meta) - 1, 0)
    card.set_fields(path, fields)
    return path




def _keep_plan(critique: Path, cards: list[Path]) -> None:
    """The cards as this critique round reads them, for the next round and the P1 hold to compare."""
    seen = runner.plan_seen_path(critique)
    seen.parent.mkdir(parents=True, exist_ok=True)
    seen.write_text(json.dumps({p.name: runner.plan_hash(p) for p in cards}, indent=1), encoding="utf-8")


def _order_problems(lead_path: Path) -> str:
    """The run-order gaps roster finds in the plan without a model (`runner.plan_problems`), for
    the advisor to raise: the lead fixes them in the same round as the rest of the critique."""
    try:
        rules = config.load(lead_path.parents[3]).data.get("plan_rules")
    except ConfigError:
        rules = None
    found = runner.plan_problems(lead_path.parent, pending=True, rules=rules)
    if not found:
        return ""
    lines = "\n".join(f"- {p}" for p in found)
    return ("\n\nroster checked the plan without a model and found these; list each as a finding (P1 unless "
            "the line says otherwise), unless the plan says why it does not apply. One you confirm in the code "
            "does not apply here (the test it names asserts nothing the change touches, say) is a P2 that "
            f"names what you checked, so the lead writes that reason into the card:\n{lines}")


def plan_card(lead_path: Path, meta: dict, advisor: str = "") -> Path:
    """Write (or refresh) the card of one advisor for a lead card (`advisor` names an extra one):
    the plan is the lead card and the cards it wrote beside it."""
    sep = runner.review_sep(lead_path.parent)
    suffix = f"{sep}review-{advisor}" if advisor else f"{sep}review"
    path = lead_path.with_name(f"{lead_path.stem}{suffix}.md")
    others = sorted(p for p in lead_path.parent.glob("*.md")
                    if p != lead_path and runner.role_of(p) not in runner.REVIEW_ROLES)
    order = _order_problems(lead_path)
    if path.is_file():  # another round reads the plan as it is now, cards added since included
        old_meta, old_body = card.read(path)
        seen = card.section(old_body, "## Read first")
        hashes = runner.plan_seen(path)
        ended = dt.datetime.fromisoformat(str(old_meta.get("updated")).replace("Z", "+00:00")).timestamp()

        def changed(p: Path) -> bool:
            if hashes is not None and p.name in hashes:
                return hashes[p.name] != runner.plan_hash(p)
            return p.stat().st_mtime > ended

        def since(p: Path) -> str:
            # a card that ran already has its own review: the plan's critique of it comes too late
            if card.read(p)[0].get("status") != "todo":
                return ""
            if f"/{p.name}`" not in seen:
                return " (added since the last round)"
            return " (changed since the last round)" if changed(p) else ""
        lead_mark = " (changed since the last round)" if changed(lead_path) else ""
        marks = [since(p) for p in others]
        listed = "\n".join(f"- `{p}`{m}" for p, m in zip(others, marks))
        # the earlier rounds read the rest: this one reads what changed, not the whole plan again
        scope = ("\n\nA later round: critique in full the cards marked added or changed since the last "
                 "round, and say for each P0/P1 under \"## Previous review\" whether it is resolved, on a line that "
                 "starts with `Resolved:` or `Still open:`, not with its severity. Read the "
                 "other cards only where the marked ones meet them (shared paths, `after:`, contracts "
                 "between them); the earlier rounds critiqued them.") if any(marks) or lead_mark else ""
        # a round with no card changed still checks the open P0/P1: they may be resolved elsewhere
        if not scope and runner.OPEN_FINDING.search(_result_of(old_body)):
            scope = ("\n\nA later round, and no card of this plan changed since the last: say for each P0/P1 "
                     "under \"## Previous review\" whether it is resolved (it may be, outside these cards), "
                     "on a line that starts with `Resolved:` or `Still open:`, "
                     "reading only what that takes; the earlier rounds critiqued the rest.")
        card.set_section(path, "## Read first",
                         f"- `{lead_path}` (the lead card: the goal and its Result){lead_mark}\n{listed}{scope}{order}")
        _keep_plan(path, [lead_path, *others])
        return _new_round(path)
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
{listed}{order}

## Edge cases
- A card that asks for something the project's rules forbid is a P1 finding.
- The run order is the `after:` of each line in the lead card's Result list, not a field of the
  cards; roster itself refuses to start a card whose `owns` overlap a running one.
- `review:`, `review_p:` and `review_on:` in a card's frontmatter are the gate's guess; roster
  reviews at the higher of it and the lead's `review:` line, so a lower one there is no finding.
- Other advisors may critique the same plan on their own: do not read the other
  `{lead_path.stem}{sep}review*.md` cards; your verdict is yours.

## Definition of Done
- [ ] Result starts with the verdict and lists findings with severity, kind, card and what to change

## Result
{PLACEHOLDER}

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
""", encoding="utf-8")
    _keep_plan(path, [lead_path, *others])
    return path


# the second final reviewer `review.breaker` seats: the same seat with another job. Reading for
# contracts and flows passes over what trying to break the change finds (docs/proposals.md)
BREAKER = "breaker"
BREAKER_GOAL = """Another reviewer reads this run as one whole for contracts and flows between its cards. Your job is
different: assume something in the change is broken, and find it by trying. Three passes, each over
the whole change, before you read the cards' reviews (`*{sep}review.md`):
1. Rules. List every rule the plan states: the lead's Definitions and threat model, the user's
   answers, each card's Edge cases and Definition of Done, and the rules on how the work itself is
   run and checked. For each, find what keeps it in the code, the tests and the evidence scripts,
   and look for a place that breaks it.
2. Tests. For each rule or edge case a test is there to pin, think of wrong code that would still
   pass it, then try: put that wrong code in a copy under $TMPDIR and run that one test. A test that
   stays green on code that breaks a case the card names is a P1.
3. Failures. For each call to something outside (a process, a service, a database, a file) and each
   write or delete: what happens when it fails, at once or halfway, and when normal use gives it an
   input the author did not think of. Follow it to what the user sees, pays or loses, and reproduce
   it with a stub where you can.
Then read the reviews, and drop what they already reported at its true severity. A finding is
something you reproduced or can show line by line; a rule you checked and found kept is not one."""


def final_card(lead_path: Path, meta: dict, reviewer: str = "") -> Path:
    """Write (or refresh) the card of one final reviewer of a run: the change of every card the
    lead planned, reviewed as one whole. A run that merges in parts gets one at each merge point:
    a later one is written again from the run as it is now, marks the cards finished since the
    previous one, and keeps that one's verdict under "## Previous review"."""
    sep = runner.review_sep(lead_path.parent)
    suffix = f"{sep}final-review-{reviewer}" if reviewer else f"{sep}final-review"
    path = lead_path.with_name(f"{lead_path.stem}{suffix}.md")
    old = card.read(path) if path.is_file() else None
    seen = {Path(p).name for p in re.findall(r"^- `([^`]+)` \(done", card.section(old[1], "## Read first"),
                                              re.M)} if old else set()
    planned, owns, since, unreviewed_cards = [], [], False, 0
    for p in sorted(lead_path.parent.glob("*.md")):
        if p == lead_path:
            continue
        m, b = card.read(p)
        if m.get("role") in runner.PLANNED_ROLES:
            new = old is not None and m.get("status") == "done" and p.name not in seen
            since = since or new
            alone = m.get("role") == "dev" and left_to_final(p, m)
            unreviewed_cards += alone
            # the run's final check runs once this review is clean: its card still waiting is the plan
            check = m.get("role") == "tester" and m.get("status") != "done"
            planned.append(f"- `{p}` ({m.get('status')}{', since the previous final review' if new else ''}"
                           f"{', no review of its own' if alone else ''}"
                           f"{', the final check: it runs after this review, not a finding' if check else ''}"
                           f"{', done outside roster: its change is in the commits or PRs it names' if card.section(b, runner.OUTSIDE) else ''})")
            owns += [o for o in m.get("owns") or [] if o not in owns]
    cid = meta.get("id", lead_path.stem)
    listed = "\n".join(planned) or "- (the lead wrote no cards)"
    scope = "\n".join(f"- `{o}`" for o in owns) or "- (the cards own no paths)"
    beside = runner.open_runs_owns(lead_path.parent.parent, owns)
    others = ("\n\nPaths the other runs still open in this project own (their work, not this run's):\n"
              + "\n".join(f"- `{o}` (run {r})" for o, r in beside)) if beside else ""
    # a run that left its cards' reviews to this one: it is their review as well as the run's
    first = ("Cards marked \"no review of its own\" were not reviewed one by one: this run left their review\n"
             "to you. Before the run as a whole, review each of them in full, as its own reviewer would: read\n"
             "its card (Goal, Definition of Done, Edge cases), then its change, and check that it does what the\n"
             "card asks, that its tests cover the cases, and what it risks (security, data, money,\n"
             "concurrency). Name the card in every finding. Then review the run as one whole: the other\n"
             "cards were reviewed on their own, against themselves.\n") if unreviewed_cards else (
             "Each card of this run was reviewed on its own, against itself. ")
    later = ('- A card marked "since the previous final review" was finished after the earlier final review\n'
             '  of this run, whose verdict is under "## Previous review": review those cards in full, and the\n'
             '  rest where they meet them.\n') if since else ""
    goal = BREAKER_GOAL.format(sep=sep) if reviewer == BREAKER else f"""{first}Review the run's change as one
whole, against the lead card's Goal and the decisions it points to (ADRs, design documents), and
look for what falls between the cards: contracts between parts (names, fields, events, topics,
environment variables, error codes, ports), code that departs from those decisions, flows that
cross cards (follow one request or event from end to end), work no card owned, and cards that
contradict each other. A problem inside one card is a finding too.
Work in two passes:
1. With fresh eyes: form your own view first, without reading the cards' reviews (`*{sep}review.md`)
   or their "## Fix round" sections. The session that runs you drops what those already reported.
2. Then read those reviews and fix rounds for two questions only. Was each fixed problem fixed
   everywhere it occurs, including in other cards' code? A fix made in one card and missing from
   the same pattern in another is a finding. Does each finding left unfixed (most often a P2)
   carry the severity your table gives it? One that is really a security hole, data loss or a
   departure from the spec is a finding again, at its true severity, saying it was rated lower."""
    effort = ("- Run single tests, one at a time, on your copy; never the whole suite, containers or drills: those\n"
              "  belong to the run's final check card.\n") if reviewer == BREAKER else (
              "- Read the code rather than rerun everything: run a check only to confirm or rule out a finding\n"
              "  you suspect. The full checks (whole test suite, containers, drills) belong to the run's final\n"
              "  check card.\n")
    path.write_text(f"""---
id: {cid}{suffix}
role: reviewer
status: todo
updated: {card.now_utc()}
attempts: {old[0].get("attempts", 0) if old else 0}
{_tags_line(meta)}owns: []
---
# {cid}{suffix} — review the whole change of the run planned in card {cid}

## Goal
{goal}

Paths under review (every card's `owns`):
{scope}{others}

## Read first
- `{lead_path}` (the lead card: the goal, the plan and the decisions it names)
{listed}
- the diff: `git diff` of the paths above, plus any new files there

## Edge cases
- Changes outside these paths are findings, not part of the work, except in the paths of the
  other runs listed above.
- A card that is not done yet: say so in Result and review what is there.
{later}{effort}- Other reviewers may review the same run on their own: do not read the other
  `{lead_path.stem}{sep}final-review*.md` cards; your verdict is yours.

## Definition of Done
- [ ] Result starts with the verdict and lists findings with severity, kind, location, the cards involved
  and how each shows

## Result
{PLACEHOLDER}

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
""", encoding="utf-8")
    previous = _result_of(old[1]) if old else ""
    if previous:
        card.set_section(path, "## Previous review", previous, before="## Result")
    return path


def spec_first(data: dict, dev_path: Path) -> bool:
    """Whether a run's reviewers read the spec and the diff before the dev's Result and evidence:
    `review_spec_first` in its run.json, else in the project's .roster.json (a trial, off by
    default: no measurement yet shows it finds more)."""
    own = runner.run_setting(dev_path, "review_spec_first")
    return bool(data.get("review_spec_first") if own is None else own)


SPEC_FIRST = """- This review reads the spec first (`review_order: spec-first`): from "## Spec" and the diff alone,
  without opening the dev card or its evidence folder, write "## Own pass": the cases the spec asks
  for, what the diff does with each, and your findings. Only then read the dev card's Result and its
  evidence, and check what they claim that you have not checked yourself; what changes your view goes
  into Result, and Own pass stays as you wrote it.
"""
# the parts of a dev card that say what was asked; its Result, Blockers / Questions (the dev's
# `Assumed:` lines) and evidence are what the dev claims, read after the reviewer's own pass
SPEC_SECTIONS = ("## Goal", "## Read first", "## Edge cases", "## Definition of Done", "## Upstream changes")
OWN_PASS = "## Own pass"
OWN_PASS_PLACEHOLDER = ("<!-- worker: before you open the dev card or its evidence: the cases from the spec, what "
                        "the diff does with each, your findings; at most 15 lines besides the P0 and P1 -->")


def _spec_of(dev_path: Path) -> str:
    """What the dev card asked, for a spec-first review: its spec sections under `###` headings,
    their boxes unticked (a box the dev ticked is a claim)."""
    body = card.read(dev_path)[1]
    parts = []
    for heading in SPEC_SECTIONS:
        text = card.section(body, heading).strip()
        if text:
            unticked = re.sub(r"(?m)^(\s*- )\[[xX]\]", r"\1[ ]", text)
            parts.append(f"#{heading}\n{unticked}")
    return "\n\n".join(parts) or "(the dev card states no spec)"


def _spec_first_read(dev_path: Path, meta: dict) -> str:
    """The Read first of a spec-first review: the spec in the card and the diff with this round's
    tree ids, then the dev card and its evidence once the reviewer's own pass is written."""
    base, head = meta.get("base_tree"), meta.get("head_tree")
    if base and head and "=" in head:
        diff = (f"the diff of this card's own change, in each repository: `git diff <base> <head> -- <paths above that "
                f"lie in it>`, with the ids `<repository>=<tree id>` from base `{base}` and head `{head}`")
    elif base and head:
        diff = f"the diff of this card's own change: `git diff {base} {head} -- <paths above>`"
    else:
        diff = "the change: `git diff` of the paths above, plus any new files there"
    return (f"- \"## Spec\" below: the dev card's Goal, Read first, Edge cases and Definition of Done as this\n"
            f"  round began\n"
            f"- {diff},\n  leaving out the dev's evidence folder (below): it is what the dev claims (earlier cards may\n"
            f"  have changed the same paths; that is not this card's change)\n"
            f"- only once \"## Own pass\" is written: the dev card `{dev_path}` (its Result is what the dev\n"
            f"  claims) and its evidence folder `{runner.evidence_dir(dev_path)}/`")


def _scope(dev_path: Path, owns: list, spec_first: bool) -> str:
    """The paths a review card puts under review. A spec-first one leaves out the dev's evidence
    folder: it is what the dev claims, read after the own pass, not a path to diff."""
    if spec_first:
        evidence = str(runner.rel(runner.evidence_dir(dev_path), dev_path.resolve().parents[4])).rstrip("/")
        owns = [o for o in owns if str(o).rstrip("/") != evidence and not str(o).startswith(evidence + "/")]
    return "\n".join(f"- `{o}`" for o in owns) or "- (the dev card owns no paths)"


def review_card(dev_path: Path, meta: dict, reviewer: str = "", spec_first: bool = False) -> Path:
    """Write (or refresh) the card of one reviewer for a dev card (`reviewer` names an extra one)
    and return its path. With `spec_first` the card puts the dev's Result and evidence after the
    reviewer's own pass (`review_order: spec-first` in its frontmatter, for a later count)."""
    sep = runner.review_sep(dev_path.parent)
    suffix = f"{sep}review-{reviewer}" if reviewer else f"{sep}review"
    path = dev_path.with_name(f"{dev_path.stem}{suffix}.md")
    owns = meta.get("owns") or []
    if path.is_file():
        last = card.read(path)[0].get("reviewed_tree")
        _new_round(path)
        if _off_sandbox(meta):
            card.set_fields(path, {"sandbox": "false"})
        # the change this round reads, and the one the last round read: a finding on a line that did
        # not change between them was there to be found before (`runner.finding_origins`)
        if meta.get("head_tree") and last:
            card.set_fields(path, {"previous_tree": last, "reviewed_tree": meta["head_tree"]})
        elif meta.get("head_tree"):
            card.set_fields(path, {"reviewed_tree": meta["head_tree"]})
        if card.read(path)[0].get("review_order") == "spec-first":  # this round's scope, spec, diff and own pass
            text = path.read_text(encoding="utf-8")
            path.write_text(re.sub(r"(?m)^(Paths under review:\n)(?:- .*\n)+",
                                   lambda m: m.group(1) + _scope(dev_path, owns, True) + "\n", text, count=1),
                            encoding="utf-8")
            card.set_section(path, "## Read first", _spec_first_read(dev_path, meta))
            card.set_section(path, "## Spec", _spec_of(dev_path))
            card.set_section(path, OWN_PASS, OWN_PASS_PLACEHOLDER)
        return path
    scope = _scope(dev_path, owns, spec_first)
    outside = ("\n- this card's work was done outside roster: the commits or PRs its `## Done outside roster`\n"
               "  names are the change (`git show <commit>`, `gh pr diff <n>`), not the diff above; for a merge\n"
               "  commit the change is how its conflicts were resolved: `git show --cc <commit>` shows each file\n"
               "  that differs from every parent, by hand or by a resolution git rerere reused from an older\n"
               "  merge, which may no longer fit (a dropped import, a stale call); read each such file whole"
               ) if card.section(card.read(dev_path)[1], runner.OUTSIDE) else ""
    read_first = _spec_first_read(dev_path, meta) + outside if spec_first else f"""- `{dev_path}` (the dev card: what was asked, and its Result)
- the diff of this card's own change: `git diff <base_tree> <head_tree> -- <paths above>`, with
  the two tree ids from the dev card's frontmatter (earlier cards may have changed the same
  paths; that is not this card's change). In a folder of repositories they read
  `<repository>=<tree id>`: run the diff inside each repository, on the paths that lie in it.
  A dev card without them: `git diff` of the paths above, plus any new files there{outside}"""
    path.write_text(f"""---
id: {meta.get('id', dev_path.stem)}{suffix}
role: reviewer
status: todo
updated: {card.now_utc()}
attempts: 0
{_tags_line(meta)}{_uses_line(meta)}{"sandbox: false" + chr(10) if _off_sandbox(meta) else ""}\
{"review_order: spec-first" + chr(10) if spec_first else ""}\
{"reviewed_tree: " + meta["head_tree"] + chr(10) if meta.get("head_tree") else ""}owns: []
---
# {meta.get('id', dev_path.stem)}{suffix} — review the change of card {meta.get('id', dev_path.stem)}

## Goal
Review the uncommitted change under the paths the dev card owns, against that card's Goal,
Edge cases and Definition of Done. Run its checks where they are safe to run. The constraints the
dev card states (databases, hosts, commands not to run) bind you too.

Paths under review:
{scope}

## Read first
{read_first}

{"## Spec" + chr(10) + _spec_of(dev_path) + chr(10) + chr(10) if spec_first else ""}\
## Edge cases
{SPEC_FIRST if spec_first else ""}- Between the two trees, paths outside the ones above also hold what other cards changed (cards
  run side by side and between fix rounds): that is not this card's change and no finding.
  roster already fails a card whose worker changed a path outside its `owns`.
- Work the plan gives another card (a path in that card's `owns`, a step in its Goal), such as
  wiring a caller to this card's new input, is no finding against this card: this worker may not
  change it, so a fix round cannot fix it. Say in Result what it waits on and which card does it.
- The dev card's `## Upstream changes`{' (under "## Spec" here)' if spec_first else ""}, when it has one, names owned paths that commits of others
  (a pull, the main session) changed while it ran: in those paths the diff holds their change too.
  Review only the card's own (`git log <old>..<new> -- <path>` shows theirs); what came with those
  commits is no finding.
- Other reviewers may review the same change on their own: do not read the other
  `{dev_path.stem}{sep}review*.md` cards; your verdict is yours.

## Definition of Done
{"- [ ] Own pass written from the spec and the diff before the dev card and its evidence were opened" + chr(10) if spec_first else ""}\
- [ ] Result starts with the verdict and lists findings with severity, kind, location and how each shows

{OWN_PASS + chr(10) + OWN_PASS_PLACEHOLDER + chr(10) + chr(10) if spec_first else ""}\
## Result
{PLACEHOLDER}

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
""", encoding="utf-8")
    return path


def critique_spent(plan_path: Path, rounds: int = runner.MAX_ATTEMPTS) -> str | None:
    """The critique of a plan that has run its rounds (the first plan and two fixes of it; two in
    a lite run) and still asks for changes, by name; None otherwise. The main session fixes a plan
    between rounds, so the lead's own fix rounds do not count them."""
    for path in runner.review_cards(plan_path):
        rmeta, body = card.read(path)
        result = "\n".join(ln for ln in card.section(body, "## Result").split("\n")
                           if not ln.strip().startswith("<!--")).strip()
        if (runner.attempts_of(rmeta) >= rounds and rmeta.get("status") == "done"
                and runner.VERDICT_CHANGES.match(result)):
            return path.stem
    return None


def review(cfg: Config, dev_path: Path, level: str | None = None, dry_run: bool = False,
           out=print, override: dict | None = None, also: list[str] = (), final: bool = False,
           cross: bool = True, another_round: bool = False, picked: bool = False) -> int:
    """`override` (--engine, --provider, --model, --effort) names who reviews outright, in place of
    the seat's entry, when the user asked for it; like any explicit --model it is not held back by
    model_guards. `also` names profiles that each add a reviewer (or an advisor, for a plan) on
    their own seat for the same card. `cross` lets a run that turned cross review on add one from
    the other model family (`_cross_reviewer`). `another_round` is the user's go-ahead for one more
    critique of a plan whose critique asked for changes in each of its rounds so far. `picked`: the
    user chose the run's reviewer (`--profile`, `review` in run.json), so the lead's `cross` default
    gives way to that choice."""
    dev_path = dev_path.resolve()
    meta, body = card.read(dev_path)
    named = any((override or {}).values())  # a reviewer the user named outright: nobody is added
    cross = cross and not named
    if meta.get("role") == "lead" and final:
        # the final review reads what falls between the cards; a card no review read leaves a hole in it
        skipped = unreviewed(cfg.data, dev_path.parent)
        if skipped:
            raise ConfigError(f"final review waits on the review of {skipped}: run `roster review <card>` for "
                              f"each first (only the lead's `review: none` in a card skips one)")
        seat = lambda c: ("review", "final")
        beside = _beside(cfg, meta, "reviewer", seat, "final", dev_path, also, cross, out)
        workers = _workers(cfg, meta, "reviewer", seat, override, [*also, *beside])
        if _seats_breaker(cfg, meta, seat, dev_path, cross, out):
            workers.append((BREAKER, cfg, None, seat(cfg)))
        write, target = (lambda name: final_card(dev_path, meta, name)), _target(dev_path, "final-review")
        code = _side_by_side(workers, "reviewer", write, target, "every card of the run", "final review",
                             dry_run, out, optional=[*also, *beside, BREAKER])
        if not cross or not asks_cross_final(cfg, dev_path, meta, picked):
            return _verdict_line(dev_path, code, dry_run, out)
        # the run's code may come from both families: the other one than the family the main final
        # review ended on (a fallback may have moved it), and not one cut off there just now
        main, main_card = config.resolve(cfg.data, "reviewer", override, _tags(meta), seat(cfg)).engine, target("")
        ran, cut = worked_by(cfg.project_root, main_card, str(card.read(main_card)[0].get("id") or main_card.stem),
                             ("reviewer",)) if main_card.is_file() else (None, set())
        code = _then_cross(cfg, meta, "reviewer", seat, workers, ran or main, write, target,
                           "final review", code, dry_run, out, cut,
                           asked=runner.run_setting(dev_path, "cross") is not None)
        return _verdict_line(dev_path, code, dry_run, out)
    if final:
        raise ConfigError("--final reviews the whole run; it takes the run's lead card")
    if meta.get("role") == "lead":
        rounds = runner.LITE_CRITIQUE_ROUNDS if cfg.data.get("lite") else runner.MAX_ATTEMPTS
        spent = critique_spent(dev_path, rounds)
        if spent and not another_round and not dry_run:
            out(f"{meta.get('id', dev_path.stem)} plan review → refused: {spent} asked for changes in each of its "
                f"{rounds} rounds or more{' (lite run)' if cfg.data.get('lite') else ''}; ask the user (split the plan, accept the findings, "
                f"or one more round with --another-round)")
            return 3
        if spent and another_round and not dry_run:  # on the plan a person reads: who asked, and when
            card.add_blocker(dev_path, f"roster: {card.now_utc()} one more plan review after {rounds} rounds "
                                       f"asking for changes (--another-round: the user's go-ahead)")
        seat = lambda c: ("review", "plan")
        beside = _beside(cfg, meta, "advisor", seat, "plan", dev_path, also, cross, out)
        workers = _workers(cfg, meta, "advisor", seat, override, [*also, *beside])
        write, target = (lambda name: plan_card(dev_path, meta, name)), _target(dev_path)
        code = _side_by_side(workers, "advisor", write, target, "the lead card and the cards beside it",
                             "plan review", dry_run, out, optional=[*also, *beside])
        if not cross or "plan" not in _cross_levels(cfg, dev_path):
            return code
        writer, cut = worked_by(cfg.project_root, dev_path, str(meta.get("id") or dev_path.stem), ("lead",))
        return _then_cross(cfg, meta, "advisor", seat, workers, writer, write, target, "plan review",
                           code, dry_run, out, cut)
    if meta.get("role") != "dev":
        raise ConfigError(f"{dev_path.name} is a '{meta.get('role')}' card; review takes a dev or lead card")
    if meta.get("status") == "todo" and not runner.attempts_of(meta):
        raise ConfigError(f"{meta.get('id', dev_path.stem)} has not run yet: review it after `roster run dev` "
                          f"has finished it")
    cid = str(meta.get("id") or dev_path.stem)
    if active.running(cfg.project_root, str(runner.rel(dev_path, cfg.project_root))):
        raise ConfigError(f"{cid} still runs (its worker, or roster's check of its limits and the gate after it): "
                          f"review it once its `roster run` has ended")
    # a card stopped blocked on its Blockers has not done its work yet; one waiting on CI has
    if meta.get("status") == "blocked" and not runner.WAITING.match(
            runner.last_reply(cfg.project_root, dev_path, cid).strip()):
        raise ConfigError(f"{cid} stopped blocked on its Blockers (a question, a path outside its owns): answer "
                          f"them in the card and run it again, then review its finished work")
    if level:
        why = f"review {level} (asked)"
    else:
        level, why = level_of(cfg.data, meta, body)
    if level == "none":
        out(f"{meta.get('id', dev_path.stem)}: {why}, so no review runs; pass --level to review anyway")
        return 0
    # a security card's judgment review sits on its own seat when the profile has one (Opus xhigh):
    # a card tagged security, or one the gate sent to judgment for a security risk
    gate_risk = meta.get("review") == "judgment" and meta.get("review_on") in SECURITY_RISKS
    secure = level == "judgment" and ("security" in _tags(meta) or gate_risk)
    if secure and gate_risk and "security" not in _tags(meta):
        why += f" · security seat (gate {meta['review_on']})"

    def seat(c: Config) -> tuple[str, str]:
        return ("review", "security") if secure and "security" in config.section(c.data, "review") else ("review", level)

    workers = _workers(cfg, meta, "reviewer", seat, override, also)
    first = spec_first(cfg.data, dev_path)
    write, target = (lambda name: review_card(dev_path, meta, name, first)), _target(dev_path)
    code = _side_by_side(workers, "reviewer", write, target,
                         f"scope: {', '.join(meta.get('owns') or []) or 'none'}", why, dry_run, out,
                         one_by_one=True, optional=also)
    if not cross or level not in _cross_levels(cfg, dev_path):
        return code
    writer, cut = worked_by(cfg.project_root, dev_path, str(meta.get("id") or dev_path.stem))
    return _then_cross(cfg, meta, "reviewer", seat, workers, writer, write, target, why, code, dry_run, out, cut)


def _verdict_line(lead_path: Path, code: int, dry_run: bool, out) -> int:
    """After a final review: the round's worst verdict, as `roster status` prints it (the exit code
    says the reviewers finished, not what they found)."""
    if not dry_run:
        from .status import final_verdicts  # status reads this module: imported here, not above
        for lead, worst, each in final_verdicts(lead_path.parent):
            if lead == lead_path.stem:
                out(f"final verdict of {lead}: {worst}" + (f" ({', '.join(each)})" if len(each) > 1 else ""))
    return code


# why a cross reviewer may end without a verdict that says nothing about the change
CROSS_UNAVAILABLE = runner.ENGINE_STOPS


def _cross_levels(cfg: Config, card_path: Path, lead: dict | None = None) -> list[str]:
    """What a run's cross review covers: `"cross": true` → the plan, the final review and the
    configured `review.cross.levels` of dev cards (judgment, which security cards are too); a list →
    what it names (`plan`, `final`, dev-card levels); unset → nothing. When run.json says nothing,
    the lead card's `cross: [final]` (its threat model rates a failure as lost, leaked or misplaced
    data) asks for the final review's alone."""
    wanted = runner.run_setting(card_path, "cross")
    if wanted is None and lead is not None:
        asked = lead.get("cross") or []
        return ["final"] if "final" in ([asked] if isinstance(asked, str) else asked) else []
    if isinstance(wanted, list):
        return wanted
    if not wanted:
        return []
    return ["plan", "final", *(config.section(cfg.data, "review").get("cross", {}).get("levels") or [])]


def asks_cross_final(cfg: Config, lead_path: Path, lead: dict, picked: bool = False) -> bool:
    """Whether a run's final review gets a cross reviewer (`_cross_levels`): the lead's `cross:
    [final]` gives way to a reviewer the user picked (`picked`: --profile; `review` in run.json).
    Such a run gets its final review however small: the lead judged a failure to cost lost, leaked
    or misplaced data, or the user asked for the second family."""
    picked = picked or bool(runner.run_setting(lead_path, "review"))
    return "final" in _cross_levels(cfg, lead_path, None if picked else lead)


def worked_by(root: Path, card_path: Path, card_id: str, roles=("dev", "tester")) -> tuple[str | None, set[str]]:
    """The engine a card's last run of `roles` ended on, from its log ("· claude/claude-sub/opus:high",
    then "# fallback: a → b" when a fallback moved it), and the engines that run left because they
    were cut off (quota, login, outage)."""
    log = runner.run_paths(root, card_path, card_id).log
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, set()
    runs = [r for r in re.split(r"(?m)^(?=# roster run )", text)
            if any(r.startswith(f"# roster run {role} ") for role in roles)]
    head = re.match(r"# roster run \S+ \S+ · (\w+)/", runs[-1]) if runs else None
    if not head:
        return None, set()
    hops = re.findall(r"(?m)^# fallback: (\w+)/\S* → (\w+)/\S* · reason: (.+)$", runs[-1])
    return (hops[-1][1] if hops else head.group(1)), {a for a, _, why in hops if why.strip() in runner.ENGINE_STOPS}


def _then_cross(cfg: Config, meta: dict, role: str, seat_of, workers, against: str | None, write, target,
                why: str, code: int, dry_run: bool, out, cut: set[str] = frozenset(), asked: bool = True) -> int:
    """After the main reviewers (or advisors), one from the other model family than `against` (who
    wrote the card, or the main final reviewer), when none sits already and this project and
    machine can seat one; out of quota or unreachable, it is skipped and the main review decides.
    None runs when the main review did not finish: a cross one does not stand in for it."""
    if code:
        out(f"# no cross review: the main {why} did not finish")
        return code
    # who reviewed already, by the engine each one ended on (a fallback may have moved it)
    engines = set()
    for name, c, o, s in workers:
        done = target(name)
        if done.is_file() and card.read(done)[0].get("status") == "failed":
            continue  # a seat beside closed when its engine stopped: it read nothing
        ran = worked_by(cfg.project_root, done, str(card.read(done)[0].get("id") or done.stem),
                        ("reviewer", "advisor"))[0] if done.is_file() else None
        engines.add(ran or config.resolve(c.data, role, o, _tags(meta), s).engine)
    extra, note = _cross_reviewer(cfg, meta, role, seat_of, engines, against, cut, asked)
    if note:
        out(f"# {note}")
    if extra is None:
        return code
    name, c, s = extra
    if dry_run:
        return max(code, _dry_run(c, role, write, target(name), name, None, s, "cross review", why, out))
    path = write(name)
    cross_code = runner.run(c, role, path, None, False, out, s, f"{why} (cross review: {name})")
    if cross_code and _engine_stopped(path, f"cross review on {name}", "review", out):
        return code
    return max(code, cross_code)


def _engine_stopped(path: Path, who: str, main: str, out) -> bool:
    """Close an extra reviewer's card whose engine stopped (it stays `doing`; a guard that failed
    it as well leaves it failed, and that counts): the main one decides, and the run does not
    wait on it as a card to run again."""
    meta, body = card.read(path)
    if meta.get("status") != "doing":
        return False
    reason = next((r for r in CROSS_UNAVAILABLE if r in card.section(body, card.BLOCKERS)), "its engine stopped")
    out(f"# {who} did not run through ({reason}); the main {main} decides")
    card.set_fields(path, {"status": "failed"})
    return True


def _cross_reviewer(cfg: Config, meta: dict, role: str, seat_of, engines: set[str], against: str | None,
                    cut: set[str] = frozenset(), asked: bool = True):
    """The profile, config and seat of a reviewer from the other family than `against`
    (`review.cross.profiles`): each family reviews the other's work harder than its own. None when
    a reviewer of that family sits already, and None with a note when this project or machine
    cannot seat one (provider not allowed, CLI missing, not logged in, a tunnel open beside a
    reviewer with no sandbox, its engine in `cut`: just cut off in the run before; or, when only the
    lead's `cross: [final]` wants it and not the user's `asked`, no quota to spare)."""
    name = (config.section(cfg.data, "review").get("cross", {}).get("profiles") or {}).get(against or "")
    if not name:
        return None, ""
    if engines - {against}:  # a reviewer of another family is there already
        return None, ""
    extra = Config(config.deep_merge(cfg.data, {"profile": name}), cfg.project_root, cfg.project_file)
    try:
        r = config.resolve(extra.data, role, tags=_tags(meta), seat=seat_of(extra))
    except ConfigError as exc:
        return None, f"no cross review on {name}: {exc}"
    if r.engine == against:
        return None, ""
    if r.engine in cut:
        return None, f"no cross review on {name}: {r.engine} was just cut off (quota, login or outage)"
    problem = _machine_problem(r) or (None if asked else _no_spare(r))
    if problem:
        return None, f"no cross review on {name}: {problem}"
    return (name, extra, seat_of(extra)), ""


def _machine_problem(r) -> str | None:
    return (None if shutil.which(r.engine) else f"{r.engine} is not installed") or runner.login_problem(r) \
        or runner.tunnel_problem(r)


def _no_spare(r) -> str | None:
    """Why a reviewer nobody asked for by name does not sit now: its subscription has no quota to spare."""
    why = quota.tight(quota.windows_left(r.engine))
    return f"no {r.engine} quota to spare ({why})" if why else None


def _one_alone(cfg: Config, lead_path: Path, cross: bool) -> bool:
    """Whether nobody sits beside the main reviewer unasked: cross review is off (`--no-cross`,
    `"cross": false`, a reviewer named outright) or the run is lite (it saves quota)."""
    return not cross or runner.run_setting(lead_path, "cross") is False or runner.lite(cfg.data, lead_path)


def _seats_breaker(cfg: Config, meta: dict, seat_of, lead_path: Path, cross: bool, out) -> bool:
    """Whether `review.breaker` seats a second final reviewer, on the main one's own seat, that tries
    to break the change (`BREAKER_GOAL`); with a note when that subscription has no quota to spare."""
    if not config.section(cfg.data, "review").get("breaker") or _one_alone(cfg, lead_path, cross):
        return False
    problem = _no_spare(config.resolve(cfg.data, "reviewer", None, _tags(meta), seat_of(cfg)))
    if problem:
        out(f"# no breaker beside the final review: {problem}")
    return not problem


def _beside(cfg: Config, meta: dict, role: str, seat_of, step: str, lead_path: Path, also, cross: bool,
            out) -> list[str]:
    """The profiles `review.beside.<step>` seats beside the main advisor of a plan (`plan`) or
    reviewer of a final review (`final`), side by side: another family reads what one alone missed.
    Left out: one already in `also` or on the main seat's engine; all of them when the main one
    works alone (`_one_alone`); with a note, one this project does not allow, this machine cannot
    seat or whose subscription has no quota to spare (`--also` seats that one anyway)."""
    if _one_alone(cfg, lead_path, cross):
        return []
    main = config.resolve(cfg.data, role, None, _tags(meta), seat_of(cfg)).engine
    picked = []
    for name in (config.section(cfg.data, "review").get("beside") or {}).get(step) or []:
        if name in also or name == config.chain(cfg.data)[0]:
            continue
        extra = Config(config.deep_merge(cfg.data, {"profile": name}), cfg.project_root, cfg.project_file)
        try:
            r = config.resolve(extra.data, role, tags=_tags(meta), seat=seat_of(extra))
        except ConfigError as exc:
            out(f"# no {name} beside the {step} review: {exc}")
            continue
        problem = None if r.engine == main else _machine_problem(r) or _no_spare(r)
        if problem:
            out(f"# no {name} beside the {step} review: {problem}")
        elif r.engine != main:
            picked.append(name)
    return picked


def _tags(meta: dict) -> list[str]:
    tags = meta.get("tags") or []
    return [tags] if isinstance(tags, str) else tags


def _target(card_path: Path, kind: str = "review"):
    sep = runner.review_sep(card_path.parent)
    return lambda name: card_path.with_name(f"{card_path.stem}{sep}{kind}{'-' + name if name else ''}.md")


def _workers(cfg: Config, meta: dict, role: str, seat_of, override: dict | None,
             also: list[str]) -> list[tuple[str, Config, dict | None, tuple[str, str]]]:
    """(name, config, override, seat) of the main worker, then one per profile in `also` on that
    profile's own seat; each extra one is checked before any of them starts."""
    workers = [("", cfg, override, seat_of(cfg))]
    main = config.chain(cfg.data)[0]
    for name in dict.fromkeys(also):
        if name == main:
            raise ConfigError(f"--also {name}: the main {role} already sits on profile {name}")
        extra = Config(config.deep_merge(cfg.data, {"profile": name}), cfg.project_root, cfg.project_file)
        config.resolve(extra.data, role, tags=_tags(meta), seat=seat_of(extra))
        workers.append((name, extra, None, seat_of(extra)))
    return workers


def _side_by_side(workers, role: str, write, target, what: str, note: str, dry_run: bool, out,
                  one_by_one: bool = False, optional=()) -> int:
    """Run each worker on its own card (`write(name)` writes or refreshes it), side by side when
    there are several, none seeing another's verdict. The exit code is the worst one.
    `one_by_one` runs them in turn instead: reviewers of a dev card run its tests, and two runs
    of one test suite at once collide on what the tests share (a test database, a cache db).
    A worker named in `optional` (one `--also` or `review.beside` added) whose engine stopped (quota,
    login, outage) is closed and leaves the others deciding: left `doing`, a later round without it
    would keep it open for good, and `--also` on that round seats it again."""
    if dry_run:
        return max(_dry_run(c, role, write, target(name), name, o, seat, what, note, out)
                   for name, c, o, seat in workers)
    paths = [write(name) for name, _, _, _ in workers]
    if len(workers) == 1:
        _, c, o, seat = workers[0]
        return runner.run(c, role, paths[0], o, False, out, seat, note)
    if one_by_one:
        codes = [runner.run(c, role, path, o, False, out, seat, f"{note} ({name or 'main'})")
                 for (name, c, o, seat), path in zip(workers, paths)]
    else:
        with ThreadPoolExecutor(len(workers)) as pool:
            futures = [pool.submit(runner.run, c, role, path, o, False, out, seat, f"{note} ({name or 'main'})")
                       for (name, c, o, seat), path in zip(workers, paths)]
            try:
                wait(futures)
            except BaseException:
                runner.STOPPING.set()  # interrupted: stop every worker, not just one
                raise
        codes = [f.result() for f in futures]
    return max(0 if code and name in optional and _engine_stopped(path, f"{name} beside the {note}", "one", out)
               else code for (name, _, _, _), path, code in zip(workers, paths, codes))


def _dry_run(cfg: Config, role: str, write, target: Path, name: str, override: dict | None,
             seat: tuple[str, str], what: str, note: str, out) -> int:
    existed = target.is_file()
    if not existed:  # a dry run changes nothing: write the card only to show its command
        out(f"# would write {target.name} (role {role}, {what})")
        write(name)
    try:
        return runner.run(cfg, role, target, override, True, out, seat, note)
    finally:
        if not existed:
            target.unlink()
