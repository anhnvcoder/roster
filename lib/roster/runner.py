"""`roster run`: one role, one card, one process.

Everything that can be decided without a model is decided here: which command runs, where the
log goes, how many attempts a card has left, and afterwards whether the card was updated and
whether the worker stayed inside `owns`. The worker's own reply is checked but never trusted;
the card is the result.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

from . import active, card, config, engines, events, quota, staffing
from .config import ROOT, Config, ConfigError, Resolved

ROLES_DIR = ROOT / "roles"
TEMPLATES_DIR = ROOT / "templates"
MAX_ATTEMPTS = 3  # the first run plus two fix rounds


def compose_prompt(role: str) -> str:
    """The role prompt every engine gets: roles/<role>.md, then the shared worker rules."""
    path = ROLES_DIR / f"{role}.md"
    if not path.is_file():
        raise ConfigError(f"no prompt for role '{role}' ({path})")
    rules = (TEMPLATES_DIR / "worker-rules.md").read_text(encoding="utf-8")
    return (f"{path.read_text(encoding='utf-8').strip()}\n\n{rules.strip()}\n\n"
            f"Card template: {TEMPLATES_DIR / 'card.md'}\n")


@dataclass
class Paths:
    run_id: str
    run_dir: Path
    log: Path
    last_message: Path
    prompt_file: Path


def run_paths(project: Path, card_path: Path, card_id: str) -> Paths:
    """Cards live at .roster/runs/<run-id>/cards/<id>.md; a card anywhere else is run `adhoc`."""
    runs = project / ".roster" / "runs"
    try:
        parts = card_path.resolve().relative_to(runs.resolve()).parts
        run_id = parts[0] if len(parts) > 1 else "adhoc"
    except ValueError:
        run_id = "adhoc"
    run_dir = runs / run_id
    return Paths(run_id, run_dir, run_dir / "logs" / f"{card_id}.log",
                 run_dir / "logs" / f"{card_id}.last.txt", run_dir / "prompts" / f"{card_id}.md")


def run_setting(card_path: Path, key: str):
    """A setting the run was given in run.json beside its cards/ directory (None when unset)."""
    card_path = card_path.resolve()
    if card_path.parent.name != "cards":
        return None
    path = card_path.parent.parent / "run.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8")).get(key)
    except json.JSONDecodeError:
        raise ConfigError(f"{path}: invalid JSON") from None


def lite(data: dict, card_path: Path) -> bool:
    """Whether a run is lite: `lite` in its run.json, else in the project's `.roster.json`. Lite
    works the same under every profile: each seat one effort lower, the gate's `lite_threshold`,
    at most `LITE_CRITIQUE_ROUNDS` plan critiques, no final review for a run of `LITE_SMALL_RUN`
    dev cards or fewer."""
    own = run_setting(card_path, "lite")
    return bool(data.get("lite") if own is None else own)


LITE_CRITIQUE_ROUNDS = 2
LITE_SMALL_RUN = 3


def run_profile(card_path: Path) -> str | None:
    """The profile a run was told to use: `profile` in run.json beside its cards/ directory.
    It sits between the project's .roster.json and the command line's --profile. Its reviews
    follow `review` in run.json instead when that names one (Claude works, Codex reviews)."""
    return run_setting(card_path, "profile")


def rel(path: Path, project: Path) -> Path:
    """Paths inside the project are given relative to it: workers run with cwd = project."""
    try:
        return path.resolve().relative_to(project.resolve())
    except ValueError:
        return path


def attempts_of(meta: dict) -> int:
    try:
        return int(meta.get("attempts") or 0)
    except ValueError:
        raise card.CardError(f"attempts must be a number, got '{meta.get('attempts')}'") from None


@dataclass
class Job:
    role: str
    card_path: Path
    card_id: str
    meta: dict
    root: Path
    resolved: Resolved
    paths: Paths
    prompt: str
    cmd: engines.Command
    staffing: str = ""
    tier: str | None = None
    shared: list[str] = field(default_factory=list)  # paths other sessions change while cards run
    recheck: bool = False  # a finished card no review asked to change: not a fix round
    uses: list[str] = field(default_factory=list)  # machine-wide resources it holds while it runs
    entry: Path | None = None  # its registration in `.roster/active/` while it runs (`holding`)

    @property
    def exhausted(self) -> bool:
        """A card that changes code has used its fix rounds. A finished card run again is refused
        too when a review asked for changes since (that run would be a third fix round), not when
        it is checked again. A review card is not limited: its rounds follow the dev card's fix
        rounds, or the plan's changes for an advisor. A plan has the same two fix rounds: when its
        critique still asks for changes after them, the user decides (split the plan, accept the
        findings, skip the critique), not a third lead run."""
        if self.role == "lead":
            return attempts_of(self.meta) >= MAX_ATTEMPTS and review_asks_changes(self.card_path, self.meta)
        return self.role in PLANNED_ROLES and attempts_of(self.meta) >= MAX_ATTEMPTS and not self.recheck


@dataclass
class Output:
    """What a worker's own output says: its last message, cost, tokens and the model that ran."""
    reply: str = ""
    cost_usd: float | None = None
    tokens: dict = field(default_factory=dict)
    model_seen: str | None = None
    windows: dict = field(default_factory=dict)  # claude, codex: subscription windows (quota.py)
    estimate: float | None = None  # from `prices`, when the engine gives no cost


@dataclass
class Outcome:
    job: Job
    used: Resolved
    status: str
    exit_code: int
    reply: str
    owns: str
    seconds: float
    output: Output
    fallbacks: list = field(default_factory=list)  # (from Resolved, to Resolved, reason)
    stopped: bool = False  # roster stopped a worker that kept running after finishing its card
    quota: dict | None = None  # what the worker spent of its subscription's windows (quota.py)

    @property
    def cost(self) -> str:
        if self.output.cost_usd is not None:
            return f"${self.output.cost_usd:.2f}"
        return f"~${self.output.estimate:.2f}" if self.output.estimate is not None else "?"

    def line(self) -> str:
        j = self.job
        parts = [f"{j.card_id} {j.role} {self.used.label} → {self.status}"]
        if j.staffing:
            parts.append(j.staffing)
        parts += [f"fallback {hop(a, b)} ({why})" for a, b, why in self.fallbacks]
        if self.stopped:
            parts.append(f"stopped: still running {LINGER_SECONDS}s after finishing the card")
        elif self.exit_code:
            parts.append(f"exit {self.exit_code}")
        parts += [self.reply, self.owns, duration(self.seconds), self.cost]
        if self.quota:
            parts.append(quota.note(self.quota, self.used.engine))
        total = sum(self.output.tokens.values())
        if total:
            parts.append(f"{total / 1000:.1f}k tok")
        parts.append(str(rel(j.paths.log, j.root)))
        return " · ".join(parts)


def hop(a: Resolved, b: Resolved) -> str:
    """`fable→opus` on one provider, `claude-sub/sonnet→agy/neon` across providers."""
    if a.provider == b.provider:
        return f"{a.model}→{b.model}"
    return f"{a.provider}/{a.model}→{b.provider}/{b.model}"


def prepare(cfg: Config, role: str, card_path: Path, override: dict | None = None,
            staff: bool = True, seat: tuple[str, str] | None = None) -> Job:
    """Resolve who works the card. `seat` (a section and a seat name, `("review", "judgment")`)
    seats the worker directly; otherwise, with `staff`, the card's tier (named or picked by the
    staffing model) does. A seat this project cannot use falls back to the role's default."""
    card_path = card_path.resolve()
    meta, _ = card.read(card_path)
    if meta.get("role") != role:
        raise ConfigError(f"{card_path.name} is a '{meta.get('role')}' card, not '{role}'")
    card_id = str(meta.get("id") or card_path.stem)
    if meta.get("status") == "doing" and not active.running(cfg.project_root, str(rel(card_path, cfg.project_root))):
        # its last run was stopped from outside (killed, the machine went down) before roster could
        # record its end, or its engine could not work (login, quota, outage): like a run that
        # stopped blocked, it is not a fix round and keeps its seat
        meta = {**meta, "attempts": str(max(attempts_of(meta) - 1, 0))}
    owns = meta.get("owns") or []
    joined = [o for o in ([owns] if isinstance(owns, str) else owns) if len(str(o).split()) > 1]
    if joined:  # one entry naming several paths owns none of them: the worker's change would fail owns
        raise ConfigError(f"{card_path.name}: owns entry '{joined[0]}' holds several paths; write one path per `- ` line")
    tags = meta.get("tags") or []
    tags = [tags] if isinstance(tags, str) else tags
    uses = meta.get("uses") or []
    uses = [uses] if isinstance(uses, str) else uses
    resources = cfg.data.get("resources") or {}
    # a fixed port is the machine's, whatever project starts a server on it: `port:<n>` needs no listing
    unknown = [u for u in uses if u not in resources and not re.fullmatch(r"port:\d{2,5}", str(u))]
    if unknown:
        raise ConfigError(f"{card_path.name} uses {', '.join(unknown)}, which `resources` in .roster.json "
                          f"does not list (known: {', '.join(resources) or 'none'})")
    r, note, seated = None, "", None
    # a finished card run again before any review asked for changes: checked again, given an
    # answer to its question, or back with the result of the CI run its last run waited on
    asked = role in PLANNED_ROLES and review_asks_changes(card_path, meta)
    waited = (meta.get("status") == "blocked"
              and bool(WAITING.match(last_reply(cfg.project_root, card_path, card_id).strip())))
    recheck = role in PLANNED_ROLES and (meta.get("status") == "done" or waited) and not asked
    if seat:
        where, tier = seat
    elif staff:
        tier, note = staffing.pick(cfg.data, role, meta, card_path.read_text(encoding="utf-8"), override,
                                   recheck, asked)
        where = "tiers"
    else:
        where = tier = None
    if tier:
        try:
            r = config.resolve(cfg.data, role, override, tags, (where, tier))
            seated = tier if not seat else None
        except ConfigError as exc:
            note += f" · {'seat' if seat else 'tier'} {tier} unavailable here ({exc}); using the role's default"
    r = r or config.resolve(cfg.data, role, override, tags)
    if str(meta.get("sandbox", "")).lower() in ("false", "off", "no"):
        for step in (r, *r.fallbacks):  # this card only, e.g. one that has to run a headless browser
            step.sandbox = False
        note = f"{note} · sandbox off (card)" if note else "sandbox off (card)"
    root = cfg.project_root
    paths = run_paths(root, card_path, card_id)
    prompt = compose_prompt(role)
    defs = definitions_of(card_path) if role in (*PLANNED_ROLES, "reviewer") else None
    if defs:
        # a card written after the plan (by the main session, after the final review) may not point
        # there, and the rules learnt from the run's P0/P1 fixes are kept there
        prompt += (f"\nThis run's shared definitions and rules are under `## Definitions` in "
                   f"`{rel(defs, root)}`. Read them before you start: they bind this card"
                   f"{' and the change you review' if role == 'reviewer' else ''}; where the card and "
                   f"they disagree, say so under Blockers / Questions.\n")
    fmap = cfg.data.get("feature_map")
    if fmap and role in ("lead", "tester", "reviewer") and (root / fmap).is_file():
        # one vocabulary for what the product does: which features exist, how a user reaches each,
        # what proves it works; a tester stops guessing where "the thing in the sidebar" is
        prompt += (f"\nThe project's feature map is `{fmap}`: what features exist, how a user reaches each, "
                   f"and what proves it works. Name features and paths as it does"
                   f"{'; a tester follows its routes and proofs' if role != 'reviewer' else ''}; a feature the "
                   f"change adds or moves that it lacks is worth a line under Blockers / Questions.\n")
    if role == "lead" and resources:
        prompt += ("\nShared resources of this project, the names a card's `uses:` takes:\n"
                   + "".join(f"- `{name}`: {what}\n" for name, what in resources.items()))
    cmd = engines.build(r, project=root, card=rel(card_path, root), prompt=prompt,
                        prompt_file=rel(paths.prompt_file, root),
                        last_message=rel(paths.last_message, root))
    return Job(role, card_path, card_id, meta, root, r, paths, prompt, cmd, note, seated,
               list(cfg.data.get("shared") or []), recheck, uses)


def show(job: Job, out=print) -> None:
    r = job.resolved
    out(f"# {job.card_id} {job.role} → {r.label} (profile {r.profile}) · log {rel(job.paths.log, job.root)}")
    if job.staffing:
        out(f"# {job.staffing}")
    if job.uses:
        out(f"# uses: {', '.join(job.uses)} (held machine-wide while it runs)")
    out(engines.render(job.cmd))
    if r.fallbacks:
        out(f"# fallback if it cannot work: {' → '.join(f.label for f in r.fallbacks)}")
    for note in r.skipped:
        out(f"# fallback skipped: {note}")
    for name in engines.missing_keys(job.cmd):
        out(f"# warning: ${name} is not set")
    if job.exhausted:
        out(f"# warning: {job.card_id} has used its {MAX_ATTEMPTS - 1} fix rounds; a real run will refuse")
    if r.engine == "http":
        out("# note: engine http has no tools, so `run` only dry-runs it; use `roster ask`")
    for note in limit_notes(r):
        out(f"# note: {note}")


OVER_LIMITS = "## Over the project's limits"


def few(paths: list[str], shown: int = 3) -> str:
    """A list of paths nobody acts on, short enough for the summary line (a lock file per module)."""
    more = len(paths) - shown
    return ", ".join(paths[:shown]) + (f" and {more} more" if more > 0 else "")


def limits_round(cfg: Config, job: Job, outcome: "Outcome", out,
                 override: dict | None = None) -> tuple["Outcome", str]:
    """A finished dev card whose change goes over the project's `limits`: roster has counted, so
    the same worker runs once more to fix just those lines, before any review. That run is not a
    fix round; what is still over afterwards is left to the review."""
    from . import checks, limits  # imported here: they use this module's helpers
    started = last_run_start(job.card_path)
    since = dt.datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp() if started else None
    over = limits.check(cfg, job.card_path)
    failed = checks.findings(cfg, job.card_path, since)
    found = over + failed
    if not found:
        return outcome, ""
    shown = found[:20] + ([f"… and {len(found) - 20} more"] if len(found) > 20 else [])
    card.set_section(job.card_path, OVER_LIMITS, "\n".join(
        ["roster counted the change of your last run against the limits the project sets",
         "(`limits` in .roster.json) and found these over. Fix only these lines: shorten or split",
         "the text, or move a long explanation to a doc the code points to, as the project's rules say.",
         "A file over its line count gets shorter by moving or cutting text, never by joining lines",
         "or wrapping wider than the file's lines are: that hides the length and breaks the format.",
         "A long line is rewrapped only inside the paragraph or list item it is in, so no short stub is",
         "left: every list item stays its own item (its next lines indented under it), never joined with",
         "another. Then count every line you changed again: none may be over.",
         "A file named as not executable gets `chmod +x`, as the line says.",
         "A failed check (`checks` in .roster.json, or roster's check of evidence scripts) is fixed at",
         "its cause in your change, the way its message says; never by weakening the check or the code",
         "it guards. roster runs the checks again after you.",
         "Change nothing else; finish as before.",
         *(f"- {f}" for f in shown)]), before="## Result")
    what = " and ".join(w for w, n in (("over the project's limits", over), ("failed checks", failed)) if n)
    out(f"# {job.card_id}: {len(found)} {what}; its worker fixes them before review")
    rounds = attempts_of(card.read(job.card_path)[0])
    seat = ("tiers", job.tier) if job.tier else None  # the same worker: the fix is its own text
    again = prepare(cfg, job.role, job.card_path, override, staff=False, seat=seat)
    again.tier = job.tier  # a seat given directly is no tier pick; the ledger still counts this one
    again.staffing = f"{job.staffing} · limits fixed" if job.staffing else "limits fixed"
    again.entry = job.entry  # still the run of `run`: no other card may start in between
    second = execute(again)
    card.set_fields(job.card_path, {"attempts": rounds})  # roster's count, not a fix round
    if second.status != "done":
        return second, ""
    left = limits.check(cfg, job.card_path) + checks.findings(cfg, job.card_path, since)
    kind = " or ".join(w for w, n in (("over limits", over), ("failing checks", failed)) if n)
    return second, (f" · {len(left)} still {kind} (left to the review)" if left else f" · {len(found)} {kind} fixed")


def limit_notes(r: Resolved) -> list[str]:
    """What the role's limits cannot do on its engine."""
    notes = []
    if r.engine == "pi":
        notes.append("pi has no sandbox or permission system: this worker can write anywhere")
    if r.max_budget_usd and r.engine not in ("claude", "http"):
        notes.append(f"engine {r.engine} has no budget cap; max_budget_usd is not applied")
    return notes


def spent(root: Path, card_path: Path, prices: dict | None = None) -> tuple[float, float]:
    """(USD, hours) the run of this card has spent so far, from the ledger. A run with no cost (Codex
    on a subscription) counts by `prices` when they name it, otherwise in hours only."""
    run_id = card_path.resolve().parent.parent.name
    runs = [e for e in events.read() if e.get("kind") == "run" and e.get("project") == str(root.resolve())
            and e.get("run") == run_id]
    events.estimate(runs, prices)
    return sum(e["cost"] for e in runs if e.get("cost") is not None), sum(e.get("seconds") or 0 for e in runs) / 3600


def over_budget(root: Path, card_path: Path, prices: dict | None = None) -> str | None:
    """Why the run may start no more workers: `budget` in its run.json ({"usd": 60, "hours": 12})
    is spent. The user raises it in run.json, or decides what the run still does."""
    budget = run_setting(card_path, "budget")
    if not budget:
        return None
    usd, hours = spent(root, card_path, prices)
    over = []
    if budget.get("usd") is not None and usd >= budget["usd"]:
        over.append(f"${usd:.2f} of ${budget['usd']}")
    if budget.get("hours") is not None and hours >= budget["hours"]:
        over.append(f"{hours:.1f} of {budget['hours']} worker hours")
    if not over:
        return None
    return (f"the run has spent {' and '.join(over)} (`budget` in its run.json): ask the user whether to "
            f"raise it or stop the run here")


def dropped(run_dir: Path) -> str | None:
    """Why the user dropped a run (`dropped` in its run.json: the work went elsewhere): its cards
    run no more and its paths no longer count as another run's open work."""
    return run_setting(run_dir / "cards" / "x.md", "dropped")


def run(cfg: Config, role: str, card_path: Path, override: dict | None = None,
        dry_run: bool = False, out=print, seat: tuple[str, str] | None = None, note: str = "",
        skip_plan_review: str | None = None) -> int:
    why = dropped(card_path.resolve().parent.parent)
    if why:
        raise ConfigError(f"the run was dropped (`dropped` in its run.json: {why}): remove that to run its "
                          f"cards again")
    refused = [over_budget(cfg.project_root, card_path, cfg.data.get("prices"))]
    if role in PLANNED_ROLES:
        # a decision the user has not made holds the plan whatever the critique: skipping that skips no question
        refused.append(unanswered_questions(cfg.project_root, card_path))
        why = unreviewed_plan(cfg.project_root, card_path)
        if why and skip_plan_review is not None:
            # 2026-12-16: a main session passed the flag on every card of a plan the critique still held,
            # unasked; the user's words make a skip one they gave, and show who to ask when it was not
            if skip_plan_review.strip():
                skipped = f"plan review skipped: {' '.join(skip_plan_review.split())}"
                note = f"{note} · {skipped}" if note else skipped
                why = None
            else:
                why = "--skip-plan-review needs what the user said to skip the critique, in quotes"
        refused.append(why)
    refused = [why for why in refused if why]
    if refused and not dry_run:
        raise ConfigError(refused[0])
    if role in PLANNED_ROLES and not dry_run:
        settle_answered_leads(card_path)
    job = prepare(cfg, role, card_path, override, seat=seat)
    if note:
        job.staffing = f"{note} · {job.staffing}" if job.staffing else note
    eased = met_elsewhere(card_path) if role in PLANNED_ROLES else []
    if dry_run:
        show(job, out)
        for why in refused:
            out(f"# warning: a real run is refused: {why}")
        for line in eased:
            out(f"# warning: {line}")
        return 0
    for line in eased:
        out(f"# warning: {line}")
    power = power_problem()
    if power:
        out(f"# warning: {power}")
    early = not_yet(card_path) if role in PLANNED_ROLES else None
    if early:
        out(f"# warning: {early}")
    numbered = misnumbered(card_path) if role in PLANNED_ROLES else None
    if numbered:
        out(f"# warning: {numbered}")
    if role in PLANNED_ROLES:
        for problem in plan_problems(card_path.resolve().parent, pending=True, rules=cfg.data.get("plan_rules")):
            if re.search(rf"(?<![\w-]){re.escape(card_path.stem)}(?![\w-])", problem):
                out(f"# warning: {problem}")
    owns = job.meta.get("owns")
    for problem in repo_problems(cfg.project_root, owns if isinstance(owns, list) else []):
        out(f"# warning: {problem}")
    if job.exhausted:
        why = "the critique still asks for changes; ask the user" if role == "lead" else "decide what happens to this card"
        out(f"{job.card_id} {role} → refused: attempts {job.meta.get('attempts')}, the "
            f"{MAX_ATTEMPTS - 1} fix rounds are used up; {why}")
        return 3
    added = carry_review(job) or carry_changes(job) or carry_written(job)
    if added:
        job.staffing = f"{job.staffing} · {added}" if job.staffing else added
    # one run from the worker's start to the gate: the card says `done` before roster has counted its
    # limits, and a review or a card on the same paths started then would meet its worker sent back
    with holding(job):
        outcome = execute(job)
        limit_note = ""
        if role == "dev" and outcome.status == "done":
            outcome, limit_note = limits_round(cfg, job, outcome, out, override)
        line = outcome.line() + limit_note
        failed_gate = role == "tester" and gate_of(card.read(job.card_path)[1]) == "FAIL"
        if failed_gate:
            line += " · gate FAIL"
        if role == "dev" and outcome.status == "done":
            from . import gate  # imported here: the gate uses this module's git helpers
            note = gate.gate(cfg, job.card_path)
            line += f" · {note}" if note else ""
    out(line)
    return 0 if outcome.status == "done" and not failed_gate else 1


GATE = re.compile(r"^Gate:\s*(PASS|FAIL)\b", re.M)


def gate_of(body: str) -> str | None:
    """A tester card's gate, PASS or FAIL, from the first line of its Result."""
    found = GATE.search(card.section(body, "## Result"))
    return found.group(1) if found else None


PLANNED_ROLES = ("dev", "tester")
REVIEW_ROLES = ("reviewer", "advisor")
CARD_ROLES = ("lead", *REVIEW_ROLES)  # roles that write cards, never the project's files
LEAD_DECISION = card.LEAD_DECISION


def needs_judgment(meta: dict, body: str) -> bool:
    """The lead marked the card for a judgment review (a `review:` line in its text, or a
    `review:` field with no `review_p`, which the gate writes beside its own), or it is tagged
    security."""
    tags = meta.get("tags") or []
    decision = LEAD_DECISION.search(body)
    # a `review: judgment` written in the frontmatter before the gate ran counts as the lead's decision
    written = str(meta.get("review") or "").lower() == "judgment" and not meta.get("review_p")
    return "security" in ([tags] if isinstance(tags, str) else tags) or written or bool(
        decision and decision.group(1).lower() == "judgment")


def small_plan(judgment: list[bool]) -> bool:
    """At most two planned cards that need only a pattern review (one flag per card): each card's
    own review covers it, so the plan needs no critique and the run no final review."""
    return len(judgment) <= 2 and not any(judgment)


def plan_hash(path: Path) -> str:
    """What a plan critique reads of a card (its role, owns, tags and text), not the fields roster
    writes as it runs: `sed -i` over every card rewrites them all, changed or not."""
    meta, body = card.read(path)
    return hashlib.sha1(json.dumps([meta.get("role"), meta.get("owns"), meta.get("tags"), body]).encode()).hexdigest()


def plan_seen_path(critique: Path) -> Path:
    return critique.parent.parent / "prompts" / f"{critique.stem}.cards.json"


def plan_seen(critique: Path) -> dict | None:
    """`plan_hash` of each card as the round of `critique` read it; None for a round written
    before roster kept them."""
    path = plan_seen_path(critique)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


AFTER = re.compile(r"\bafter:\s*(.+?)(?:\s+—|$)")


def card_id(name: str, ids) -> str | None:
    """The card a Result line names: its full id, or its number alone (`10b` for `10b-docs`) when
    exactly one card of the run has that number (its reviews, `<id>.review…`, share it). None when it
    names no card, or several."""
    if name in ids:
        return name
    found = [i for i in ids if i.startswith(f"{name}-") and "." not in i]
    return found[0] if len(found) == 1 else None


def misnumbered(card_path: Path) -> str | None:
    """Why a card's number says the wrong thing about when it runs. 80 is the final check, the last
    step of the work; a number under it is work the final check covers, 9x a follow-up (of a review,
    or anything written after the final check ran), which the final check checks again. A warning
    only: the card runs as it is."""
    found = re.match(r"(\d{2})[a-z]?-", card_path.stem)
    if not found or card_path.stem.endswith("-final-check"):
        return None
    n = int(found.group(1))
    finals = [p for p in card_path.parent.glob("*-final-check.md")]
    if 80 < n < 90:
        return (f"{card_path.stem}: 8x reads as after the final check yet before its follow-ups; number "
                f"work the final check has not seen yet under 80, a card written after it ran 9x")
    done = [p.stem for p in finals if card.read(p)[0].get("status") == "done"]
    if 0 < n < 80 and done and card.read(card_path)[0].get("status") == "todo" and attempts_of(
            card.read(card_path)[0]) == 0:
        return (f"{card_path.stem}: {', '.join(done)} already ran, so a card written now is a 9x "
                f"follow-up (its run then checks it again); under 80 reads as checked")
    return None


def not_yet(card_path: Path) -> str | None:
    """Why a planned card starts early: its line in a lead's Result list runs it `after:` cards of
    the run that are not done. A warning only: the main session may start it on purpose (the card
    it waits on stopped blocked on a question this card does not touch). Names there that are no
    card of the run do not count. A final check also hears of a dev card of the run still running."""
    card_path = card_path.resolve()
    cid = card_path.stem
    waiting = []
    ids = {p.stem for p in card_path.parent.glob("*.md")}
    for path in sorted(card_path.parent.glob("*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        if meta.get("role") != "lead":
            continue
        for line in card.section(body, "## Result").splitlines():
            found = AFTER.search(line)
            head = re.match(r"[-*\s`]*([\w.-]+)", line)
            if not found or not head or card_id(head.group(1), ids) != cid:
                continue
            for name in re.split(r"[,\s`]+", found.group(1)):
                other = card_id(name, ids) if name else None
                dep = card_path.parent / f"{other}.md"
                if other and other != cid and card.read(dep)[0].get("status") != "done":
                    waiting.append(other)
    if waiting:
        return (f"{cid} runs after {', '.join(waiting)} (the lead's Result line), which are not done yet: "
                f"what this card builds on may still change")
    if re.fullmatch(r"\d+[a-z]?-final-check", cid):
        # a fix card written after the plan has no Result line to hold the final check back
        root = card_path.parents[4]  # <root>/.roster/runs/<run>/cards/<card>.md
        running = []
        for path in sorted(card_path.parent.glob("*.md")):
            try:
                dev = path != card_path and card.read(path)[0].get("role") == "dev"
            except card.CardError:
                continue
            if dev and active.running(root, path.relative_to(root).as_posix()):
                running.append(path.stem)
        if running:
            return (f"{cid} checks the run while {', '.join(running)} still runs: its change is not in "
                    f"what this check sees")
    return None


# the lead's Definition that says how hard the change must defend itself (roles/lead.md)
THREAT_MODEL = re.compile(r"^[-*\s`]*\**threat model\b", re.I | re.M)
# a grep of a `git diff` that keeps only added (`^+`) or removed (`^-`) lines is right
GREP_DIFF = re.compile(r"git diff\b[^\n|]*\|\s*(?:e|r|f)?grep\b(?![^\n]*\^(?:\\?[+-]|\[[+-]))")
# plan warnings turned on only once a measure on past plans finds them right at least 70% of the
# time (docs/workers.md); a kind not listed here is computed but not reported
PLAN_WARNINGS_ON: set[str] = set()
# a Definition of Done command whose failure cannot show: its exit status is masked
# (`|| true`, `; exit 0`, `set +e`, a test runner told to pass with no tests, a pipe into a pager
# or `tee` without pipefail on a line that promises an exit status)
DOD_MASKED = re.compile(r"\|\|\s*(?:true|:|exit\s+0)(?![\w-])|;\s*(?:true|exit\s+0)\s*(?:`|$)|\bset\s+\+e\b|"
                        r"--pass-?with-?no-?tests\b", re.I)
# masked only for a line that promises an exit status: `grep -q x f || echo missing` prints nothing
DOD_PIPED = re.compile(r"`[^`]*(?:\|\s*(?:tee|tail|head|less|cat)\b|\|\|\s*(?:echo|printf)\b)[^`]*`")
DOD_EXIT = re.compile(r"\bexit(?:s|ed)?\b|\bpass(?:es)?\b|\bsucceeds?\b|\bgreen\b|\bfails?\b", re.I)


def card_problems(cards_dir: Path, ids: list[str], planned: dict, definitions: str,
                  rules: list | None = None) -> list[str]:
    """What a planned card's own text gets wrong, decided without a model: a missing Goal or
    Definition of Done, a DoD that greps a whole `git diff` (it matches removed and context lines
    too), a DoD line the project's `plan_rules` forbid, and a lead Definition restated in a card."""
    problems = []
    defined = {ln.strip(" -*").strip() for ln in definitions.splitlines() if len(ln.strip(" -*").strip()) >= 40}
    for cid in ids:
        _, body = card.read(cards_dir / f"{cid}.md")
        missing = [h for h in ("## Goal", "## Definition of Done") if h not in body]
        if missing:
            problems.append(f"{cid} has no {' or '.join(missing)} section: a worker cannot know when it is done")
        dod = card.section(body, "## Definition of Done")
        if GREP_DIFF.search(dod):
            problems.append(f"{cid}: its Definition of Done greps a `git diff` without keeping only added lines "
                            f"(`grep '^+'` first, or `^-` for removed ones): the other lines match too, so the "
                            f"check lies")
        masked = [ln.strip() for ln in dod.splitlines()
                  if DOD_MASKED.search(ln) or (DOD_PIPED.search(ln) and DOD_EXIT.search(ln) and "pipefail" not in ln)]
        if masked and "dod-masked" in PLAN_WARNINGS_ON:
            problems.append(f"{cid}: its Definition of Done has `{masked[0][:80]}`, whose command passes even when "
                            f"the check fails (`|| true`, `; exit 0`, a pipe into `tail`/`tee` without pipefail): "
                            f"let the command's own exit status decide")
        for rule in rules or []:
            hit = next((ln for ln in dod.splitlines() if re.search(rule["pattern"], ln)), None)
            if hit:
                problems.append(f"{cid}: its Definition of Done has `{hit.strip()[:80]}`, which the project's "
                                f"plan_rules refuse: {rule.get('why', rule['pattern'])}")
        restated = [ln for ln in defined if ln in body]
        if restated:
            problems.append(f"{cid} restates {len(restated)} line(s) of the lead's `## Definitions` "
                            f"(\"{restated[0][:60]}…\"): point to them instead (P2 when the same, P1 when it differs)")
    return problems


def plan_problems(cards_dir: Path, pending: bool = False, rules: list | None = None) -> list[str]:
    """What the run order of the lead's Result list leaves out, decided without a model: two planned
    cards whose `owns` overlap with no `after:` path between them (roster refuses to run them at
    the same time, so which goes first is left to chance), and a final check (`<n>-final-check`)
    that does not run after every dev card that is not planned after it. `pending` keeps only what
    can still go wrong: pairs whose cards are both not done. Only cards the Result list names
    count: one added after the plan (a fix card, a follow-up) runs once what it fixes is done."""
    planned, after, listed, definitions, unknown = {}, {}, set(), "", set()
    ids = {p.stem for p in cards_dir.glob("*.md")}
    for path in sorted(cards_dir.glob("*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        if meta.get("role") in PLANNED_ROLES:
            owns = meta.get("owns")
            planned[path.stem] = (meta, owns if isinstance(owns, list) else [])
        elif meta.get("role") == "lead":
            definitions += card.section(body, "## Definitions")
            for line in card.section(body, "## Result").splitlines():
                head = re.match(r"[-*\s`]*([\w.-]+)", line)
                found = AFTER.search(line)
                cid = card_id(head.group(1), ids) if head else None
                if cid:
                    listed.add(cid)
                if cid and found:
                    names = [d for d in re.split(r"[,\s`]+", found.group(1)) if d and d != "none"]
                    unknown.update(d for d in names if not card_id(d, ids))
                    after.setdefault(cid, set()).update(card_id(d, ids) for d in names if card_id(d, ids))

    @functools.cache
    def before(cid: str) -> frozenset:
        """Every card that runs before `cid` through `after:` (a cycle stops where it closes)."""
        out, todo = set(), [d for d in after.get(cid, ()) if d != cid]
        while todo:
            dep = todo.pop()
            if dep not in out:
                out.add(dep)
                todo += [d for d in after.get(dep, ()) if d not in out]
        return frozenset(out)

    ordered = lambda a, b: a in before(b) or b in before(a)
    open_ = lambda cid: not pending or planned[cid][0].get("status") != "done"
    loops = {tuple(sorted(d for d in before(cid) if cid in before(d)))
             for cid in after if cid in planned and cid in before(cid)}
    problems = [f"`after:` loops through {', '.join(loop)}: none of them can start; break the loop in the "
                f"lead's Result line" for loop in sorted(loops)]
    if unknown:
        problems.append(f"`after:` names {', '.join(sorted(unknown))}, which is no card of the run (or the number "
                        f"of several): write the card's id, or a number only one card has")
    ids = sorted(c for c in planned if c in listed)  # a card written after the plan runs when written
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if ordered(a, b) or not (open_(a) and open_(b)):
                continue
            shared = sorted({x for x in planned[a][1] for y in planned[b][1] if active.overlap(x, y)})
            if shared:
                problems.append(f"{a} and {b} both own {few(shared)} but no `after:` orders them: put the one "
                                f"that goes second `after:` the other in the lead's Result line")
    for check in (c for c in ids if re.fullmatch(r"\d+[a-z]?-final-check", c)):
        missing = [c for c in ids if planned[c][0].get("role") == "dev" and check not in before(c)
                   and c not in before(check) and open_(c) and open_(check)]
        if missing:
            problems.append(f"{check} checks the whole run but is not `after:` {', '.join(missing)}: add them "
                            f"(or a card that runs after them) to its `after:` in the lead's Result line")
    if any(planned[c][0].get("role") == "dev" and open_(c) for c in ids) and not THREAT_MODEL.search(definitions):
        problems.append("the lead's `## Definitions` has no `threat model` line: who runs the change, who can reach "
                        "its inputs, files and network, and what a failure costs; reviewers rate security and "
                        "robustness findings against it")
    if "unordered-path" in PLAN_WARNINGS_ON:
        problems += path_dependency_problems(cards_dir, [c for c in ids if open_(c)], planned, ordered)
    return (problems + card_problems(cards_dir, [c for c in ids if open_(c)], planned, definitions, rules)
            + owned_file_problems(cards_dir, [c for c in ids if open_(c)], planned))


# a path a card's text names: with a folder in it, not a URL, not roster's own files
NAMED_PATH = re.compile(r"(?<![\w:/.-])((?:\.?[\w@+-]+/)+[\w@+.-]*[\w])")
SPEC_PARTS = ("## Goal", "## Read first", "## Edge cases", "## Definition of Done")


def path_dependency_problems(cards_dir: Path, ids: list[str], planned: dict, ordered) -> list[str]:
    """A planned card whose spec names a file another card of the plan owns, with no `after:` path
    between the two either way (`ordered` follows `after:` through other cards): it reads that file
    as it is when it happens to run, before or after the other card changes it. Paths both own are
    the overlap rule's; a broad folder (one level, such as `src/`) says nothing about a file."""
    problems = []
    for b in ids:
        _, body = card.read(cards_dir / f"{b}.md")
        text = "\n".join(card.section(body, h) for h in SPEC_PARTS)
        named = {m.rstrip(".,;:)") for m in NAMED_PATH.findall(text)
                 if not m.startswith((".roster/", "http")) and "://" not in m}
        for a in ids:
            if a == b or ordered(a, b):
                continue
            hits = sorted({n for n in named for o in planned[a][1]
                           if o.rstrip("/").count("/") >= 1 and active.overlap(n, o)
                           and not any(active.overlap(n, mine) for mine in planned[b][1])})
            if hits:
                problems.append(f"{b} names {few(hits)}, which {a} owns, but no `after:` orders them: put {b} "
                                f"`after:` {a} if it needs {a}'s change, or say in {b} that it reads the file as "
                                f"it is now")
    return problems


# a file name so common in a tree that one elsewhere says nothing about where a card's file is
COMMON_NAMES = {"readme.md", "index.ts", "index.tsx", "index.js", "__init__.py", "main.go", "main.py",
                "package.json", "makefile", "dockerfile", "changelog.md", "agents.md", "claude.md", ".gitignore",
                "go.mod", "pyproject.toml", "conftest.py", "mod.rs", "lib.rs", "values.yaml", "chart.yaml",
                "kustomization.yaml", "main.tf", "variables.tf", "outputs.tf", "versions.tf"}
TEST_NAME = re.compile(r"^(?:test_(?P<a>.+)\.py|(?P<b>.+?)[._-](?:test|spec)(?:\.[^.]+)+|(?P<c>.+)_test\.\w+)$")


def _stem_key(name: str) -> str:
    """A file's stem for matching a module with its test: case, `-` and `_` ignored."""
    return re.sub(r"[-_]", "", name.lower())


LANGUAGE = {"ts": "js", "tsx": "js", "js": "js", "jsx": "js", "mjs": "js", "cjs": "js", "mts": "js", "cts": "js",
            "sh": "sh", "bash": "sh"}
GENERIC_DIRS = {"src", "lib", "test", "tests", "__tests__", "spec", "specs", "unit", "scripts", "bin", "tools",
                "apps", "packages", "cmd", "internal", "pkg", "docs"}


def _language(path: str) -> str:
    ext = path.rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
    return LANGUAGE.get(ext, ext)


def _near(a: str, b: str) -> bool:
    """Whether a test path belongs to the same part of the tree as a file: past the generic folders
    (`src`, `tests`, `scripts`, ...), the two share a folder, or one of them sits at the top."""
    parts = lambda p: [d for d in Path(p).parent.parts if d.lower() not in GENERIC_DIRS]
    pa, pb = parts(a), parts(b)
    return not pa or not pb or bool(set(pa) & set(pb))


def owned_file_problems(cards_dir: Path, ids: list[str], planned: dict) -> list[str]:
    """Two `owns` slips a dev card's worker stops on, found from the files in the tree: a file it
    changes whose own test (`x.test.ts`, `test_x.py`, `x_test.go`, ...; same language, same part of
    the tree) no card of the plan owns, and an owned file that does not exist while the tree has one by that name elsewhere (a wrong
    folder). Files under a folder not made yet that mirrors a repository (a worktree the plan makes
    before its dev cards run) are one line per folder. Only tracked files count."""
    root = cards_dir.resolve().parents[3]  # <root>/.roster/runs/<run>/cards
    every = [o for _, owns in planned.values() for o in owns]
    tracked, repo_of = [], {}
    for repo in git_repos(root, every):
        proc = subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True, errors="replace")
        if proc.returncode == 0:
            for f in proc.stdout.splitlines():
                tracked.append(os.path.relpath(repo / f, root))
                repo_of[tracked[-1]] = repo
    by_name: dict[str, list[str]] = {}
    tests: dict[str, list[str]] = {}
    for path in tracked:
        name = os.path.basename(path)
        by_name.setdefault(name.lower(), []).append(path)
        m = TEST_NAME.match(name)
        if m:
            tests.setdefault(_stem_key(m.group("a") or m.group("b") or m.group("c")), []).append(path)
    owned = lambda path: any(active.overlap(path, o) for o in every)
    problems = []
    unmade: dict[tuple[str, str], int] = {}  # (folder not made yet, the repository it mirrors) -> files
    for cid in ids:
        meta, owns = planned[cid]
        if meta.get("role") != "dev":
            continue
        for own in owns:
            if own.endswith("/") or any(ch in own for ch in "*?[") or "." not in os.path.basename(own):
                continue
            name = os.path.basename(own)
            if (root / own).is_file():
                if TEST_NAME.match(name):
                    continue
                stem = name.split(".", 1)[0]
                # a test in another repo never covers the file; an index file is named by its folder, so
                # only a test in that folder (or its __tests__) is its own
                folder = os.path.dirname(own)
                left = [t for t in tests.get(_stem_key(stem), []) if not owned(t)
                        and repo_of.get(t) == repo_of.get(own, repo_of.get(t)) and _language(t) == _language(own)
                        and (_near(t, own) if stem.lower() != "index"
                             else os.path.dirname(t) in (folder, os.path.join(folder, "__tests__")))]
                if left:
                    problems.append(f"{cid} changes {own} but owns not its test {few(left)}: own it, or say in the "
                                    f"card why the change leaves what it asserts as it is")
                if "companion" in PLAN_WARNINGS_ON:
                    left = [c for c in companions(own, tracked) if not owned(c)]
                    if left:
                        problems.append(f"{cid} changes {own} but owns not {few(left)}, which a change of its "
                                        f"dependencies rewrites: own it, or say in the card that the "
                                        f"dependencies stay as they are")
            elif name.lower() not in COMMON_NAMES:
                elsewhere = [p for p in by_name.get(name.lower(), []) if p != own]
                mirror = next(((str(d), os.path.relpath(repo_of[p], root)) for d in Path(own).parents
                               if str(d) != "." and not (root / d).exists() for p in elsewhere
                               if root / p == repo_of[p] / os.path.relpath(own, d)), None)
                if mirror:
                    unmade[mirror] = unmade.get(mirror, 0) + 1
                elif 0 < len(elsewhere) <= 3:
                    problems.append(f"{cid} owns {own}, which does not exist; the repository has {few(elsewhere)}: "
                                    f"fix the path, or say in the card that it makes a new file there")
    for (folder, repo), count in unmade.items():
        problems.append(f"{count} owned file(s) lie in {folder}/, which does not exist; the same paths are in "
                        f"{'the repository' if repo == '.' else repo + '/'}: make that worktree before the dev cards "
                        f"run, or fix the paths")
    return problems


# a dependency manifest and the lock files a change of its dependencies rewrites: beside it, or
# (a workspace) in a folder above it
LOCKS = {"package.json": ("pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lockb", "bun.lock"),
         "go.mod": ("go.sum",), "cargo.toml": ("Cargo.lock",), "pyproject.toml": ("uv.lock", "poetry.lock"),
         "composer.json": ("composer.lock",)}


def companions(path: str, tracked: list[str]) -> list[str]:
    """The tracked lock files of a dependency manifest: the nearest folder, from its own up, that
    holds one (a go.sum only beside its go.mod)."""
    names = LOCKS.get(os.path.basename(path).lower())
    if not names:
        return []
    have = set(tracked)
    folder = os.path.dirname(path)
    while True:
        found = [os.path.join(folder, n) if folder else n for n in names
                 if (os.path.join(folder, n) if folder else n) in have]
        if found or not folder or names == ("go.sum",):
            return found
        folder = os.path.dirname(folder)


# the lead's questions for the user and the main session's answers, list lines of its Blockers:
# `- Q2: … — recommended: …` and `- A2: …`
QUESTION = re.compile(r"^\s*[-*]\s*Q(\d+):", re.M)
ANSWER = re.compile(r"^\s*[-*]\s*A(\d+):", re.M)


def unanswered_questions(root: Path, card_path: Path) -> str | None:
    """Why a dev or tester card of a run may not start yet: a lead card of the run asks the user a
    `Q<n>:` that no `A<n>:` line answers. The lead wrote its cards on its recommended answers (or
    none, when an answer changes which cards exist), so a card run before the answer may be built
    on a guess."""
    card_path = card_path.resolve()
    if run_paths(root, card_path, card_path.stem).run_id == "adhoc":
        return None
    for path in sorted(card_path.parent.glob("*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        if meta.get("role") != "lead":
            continue
        notes = card.section(body, card.BLOCKERS)
        answered = set(ANSWER.findall(notes))
        waiting = [f"Q{n}" for n in dict.fromkeys(QUESTION.findall(notes)) if n not in answered]
        if waiting:
            return (f"{path.stem} has questions for the user with no answer: {', '.join(waiting)}. Put them to "
                    f"the user and write each answer under them as `- A<n>: …` in {rel(path, root)}; change "
                    f"the cards an answer changes, or run the lead again when it changes which cards exist")
    return None


def settle_answered_leads(card_path: Path) -> None:
    """A lead that stopped `blocked` on its questions is settled once every `Q<n>` has its `A<n>` and
    a card of its plan starts: the main session applied the answers to the cards itself (the lead
    runs again only when an answer changes which cards exist), and a lead left `blocked` would show
    a finished run as stuck (2026-12-10)."""
    for path in sorted(card_path.resolve().parent.glob("*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        if meta.get("role") != "lead" or meta.get("status") != "blocked":
            continue
        notes = card.section(body, card.BLOCKERS)
        if QUESTION.findall(notes) and set(QUESTION.findall(notes)) <= set(ANSWER.findall(notes)):
            card.set_fields(path, {"status": "done", "updated": card.now_utc()})


# a P0/P1 finding line of a review's Result; "P1 resolved …" (a later round closing one) is not one
OPEN_FINDING = re.compile(r"^[-*\s]*\**P[01]\b(?!\s+[Rr]esolved\b)", re.M)


def unreviewed_plan(root: Path, card_path: Path) -> str | None:
    """Why a dev or tester card of a run may not start yet: the run has a lead card whose plan
    calls for a critique (not a `small_plan`) and no advisor has finished one; or this card needs
    a judgment review and was added after the critique (and before any final review of the run), so no
    advisor has seen it."""
    card_path = card_path.resolve()
    if run_paths(root, card_path, card_path.stem).run_id == "adhoc":
        return None
    leads, planned, mine = [], [], False
    for path in sorted(card_path.parent.glob("*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        if meta.get("role") == "lead":
            leads.append(path)
        elif meta.get("role") in PLANNED_ROLES:
            planned.append(needs_judgment(meta, body))
            # a card that ran already is past its plan: its fix rounds wait on no critique
            mine = mine or (path == card_path and planned[-1] and not attempts_of(meta))
    if small_plan(planned):
        return None
    critiques = []
    for lead in leads:
        done = [r for r in review_cards(lead) if card.read(r)[0].get("status") == "done"]
        if not done:
            return (f"the plan of {lead.stem} has not been critiqued: run `roster review "
                    f"{rel(lead, root)}` first, or pass --skip-plan-review \"<what the user said>\" if the user said to skip it")
        critiques += [(lead, r) for r in done]
    # a card added once the run had its final review fixes what that review found, and gets its own
    # judgment review: a plan critique would only read it again, so it waits on none
    finished = any(card.read(f)[0].get("status") == "done" for lead in leads
                   for f in lead.parent.glob(f"{lead.stem}*final-review*.md"))
    if mine and critiques and not finished and not any(f"/{card_path.name}`" in card.section(card.read(r)[1], "## Read first")
                                                       for _, r in critiques):
        lead = critiques[0][0]
        return (f"{card_path.stem} needs a judgment review and was added after the plan of {lead.stem} "
                f"was critiqued: run `roster review {rel(lead, root)}` again (the new round reads the "
                f"cards added since), or pass --skip-plan-review \"<what the user said>\" if the user said to skip it")
    # a P0/P1 the latest round names this card in ("P1 50a-cut / 43-tags — …") holds it until the card,
    # or another one the finding names, changes: running it as planned redoes the work the critique
    # already found wrong
    for lead, critique in critiques:
        for others, changed in unmet_p1s(critique, card_path):
            if not changed:
                elsewhere = f", or {' or '.join(others)} when the whole fix belongs there" if others else ""
                return (f"the plan critique {critique.stem} has a P1 on {card_path.stem}, and {card_path.stem} has "
                        f"not changed since: revise the card{elsewhere} (and run `roster review {rel(lead, root)}` "
                        f"again), or pass --skip-plan-review \"<what the user said>\" if the user said to run it "
                        f"as it is")
    return None


def unmet_p1s(critique: Path, card_path: Path) -> list[tuple[list[str], list[str]]]:
    """For each open P0/P1 of a plan critique that names this card, when the card has not changed since
    that round read it: the other dev and tester cards the finding names, and those of them that did
    change (the fix may lie whole in one of them). The lead card is not one of them: every note and
    answer written in it changes it."""
    meta, body = card.read(critique)
    seen = plan_seen(critique)

    def changed(path: Path) -> bool:
        if seen is not None and path.name in seen:
            return seen[path.name] != plan_hash(path)
        ended = dt.datetime.fromisoformat(str(meta.get("updated")).replace("Z", "+00:00")).timestamp()
        return path.stat().st_mtime > ended

    def named(path: Path, head: str) -> bool:
        return bool(re.search(rf"(?<![\w-]){re.escape(path.stem)}(?![\w-])", head))
    heads = [h for h in (ln.split("—")[0] for ln in card.section(body, "## Result").split("\n")
                         if OPEN_FINDING.match(ln)) if named(card_path, h)]
    if not heads or changed(card_path):
        return []
    beside = [p for p in sorted(card_path.parent.glob("*.md")) if p.name != card_path.name
              and any(named(p, h) for h in heads) and role_of(p) in PLANNED_ROLES]
    return [([p.stem for p in beside if named(p, h)], [p.stem for p in beside if named(p, h) and changed(p)])
            for h in heads]


def met_elsewhere(card_path: Path) -> list[str]:
    """What to say of a card that starts although a P1 of its plan's critique names it and it has not
    changed: another card the finding names has, and only a reader can tell whether that was all of it."""
    card_path = card_path.resolve()
    found = []
    for lead in sorted(p for p in card_path.parent.glob("*.md") if role_of(p) == "lead"):
        for critique in (r for r in review_cards(lead) if card.read(r)[0].get("status") == "done"):
            found += [f"the plan critique {critique.stem} has a P1 on {card_path.stem} and {', '.join(others)}: "
                      f"{', '.join(changed)} changed since, {card_path.stem} did not; go on only if the whole fix is "
                      f"in {', '.join(changed)}" for others, changed in unmet_p1s(critique, card_path) if changed]
    return found


# the checks after a run that fail a card whatever its worker said
CHECK_FAILURES = ("roster: changed outside owns", "roster: a repository is gone",
                  "roster: the worker changed git history")


def open_runs_owns(run_dir: Path, mine: list[str] = ()) -> list[tuple[str, str]]:
    """(path, run) of what the cards of the project's other runs own, for each run with a planned
    card not done yet and not dropped: runs side by side in one worktree leave each other's work
    uncommitted."""
    found = []
    for other in sorted(p for p in run_dir.parent.iterdir() if p.is_dir() and p != run_dir):
        if dropped(other):
            continue
        cards = [card.read(p)[0] for p in sorted((other / "cards").glob("*.md"))]
        planned = [m for m in cards if m.get("role") in PLANNED_ROLES]
        if not any(m.get("status") != "done" for m in planned):
            continue
        for m in planned:
            found += [(o, other.name) for o in m.get("owns") or []
                      if o not in mine and (o, other.name) not in found]
    return found


def last_reply(project: Path, card_path: Path, cid: str) -> str:
    """The reply of the card's last run, from its log ('' when there is none)."""
    paths = run_paths(project, card_path, cid)
    text = paths.log.read_text(encoding="utf-8", errors="replace") if paths.log.is_file() else ""
    last = re.split(r"(?m)^(?=# roster run )", text)[-1]
    engine = re.search(r"^# roster run \S+ \S+ · (\w+)/", last, re.M)
    return read_output(engine.group(1), last, paths.last_message).reply if engine else ""


def fixed(cfg: Config, card_path: Path, what: str, out=print) -> int:
    """The main session made a small fix in a finished card's paths itself (a finding that named
    the fix): it is written into the card, and the card's own change (`head_tree`) and time move to
    now, so the final review reads it and `roster status` no longer counts the old findings as open.
    Not a run and not reviewed again on its own: attempts, seat and status stay."""
    card_path = card_path.resolve()
    meta, body = card.read(card_path)
    cid = str(meta.get("id") or card_path.stem)
    if meta.get("role") not in PLANNED_ROLES:
        raise ConfigError(f"{cid} is a '{meta.get('role')}' card; a main-session fix goes into the card "
                          f"that changes code")
    if active.running(cfg.project_root, str(rel(card_path, cfg.project_root))):
        raise ConfigError(f"{cid} runs now; fix it after its run ends")
    now = card.now_utc()
    fields = {"updated": now}
    if meta.get("base_tree"):
        owns = meta.get("owns") or []
        tree = trees_of(cfg.project_root, owned_repos(cfg.project_root, [owns] if isinstance(owns, str) else owns))
        if tree:
            fields["head_tree"] = tree
    card.set_fields(card_path, fields)
    changed = tree_changes(cfg.project_root, meta.get("head_tree") or "", fields.get("head_tree") or "")
    if changed:
        times = [(cfg.project_root / p).stat().st_mtime for p in changed if (cfg.project_root / p).exists()]
        first = min(times, default=time.time())
        active.note_main_fix(cfg.project_root, run_paths(cfg.project_root, card_path, cid).run_id,
                             str(rel(card_path, cfg.project_root)), changed, first)
        _give_back(cfg, card_path, cid, changed, first, out)
    heading = "## Main session fixes"
    done = card.section(body, heading)
    card.set_section(card_path, heading, f"{done}\n- {now} {what}".strip(), before="## Result")
    events.record("fixed", cfg.project_root, run_paths(cfg.project_root, card_path, cid).run_id, cid, what=what,
                  **({"trees": {"base": str(meta["base_tree"]), "head": str(fields["head_tree"])}}
                     if "head_tree" in fields else {}))
    out(f"{cid} → main-session fix recorded" + (" · head_tree updated" if "head_tree" in fields else ""))
    over_limits(cfg, card_path, cid, out)
    return 0


def over_limits(cfg: Config, card_path: Path, cid: str, out) -> None:
    """A change that no run of roster measured (a main-session fix, an accepted card) is counted
    against the project's limits here, so the main session sees what is over before the final review."""
    from . import limits  # imported here: limits uses this module's helpers
    found = limits.check(cfg, card_path)
    if found:
        out(f"{cid}: {len(found)} over the project's limits; no worker fixes them now, so fix them yourself:")
        for f in found:
            out(f"  - {f}")


OUTSIDE = "## Done outside roster"
OUTSIDE_REVIEW = re.compile(r"^- review: (.+)$", re.M)


def outside_review(body: str) -> str:
    """Who reviewed a card's work done outside roster, as `roster done --review` wrote it, or ''."""
    found = OUTSIDE_REVIEW.findall(card.section(body, OUTSIDE))
    return found[-1] if found else ""


def done_outside(cfg: Config, card_path: Path, what: str, review: str = "", out=print) -> int:
    """The work a card asks for was done outside roster (in the main session, by its own
    sub-agents, by hand): the card is marked done with where that work is (PRs, commits) and what
    checked it, and with who reviewed it when a review ran elsewhere, so `roster status`, the
    final review and the ledger know of it. Not a run: attempts and seat stay. Run again on a card
    done this way, it adds to the record (a review that came later)."""
    card_path = card_path.resolve()
    meta, body = card.read(card_path)
    cid = str(meta.get("id") or card_path.stem)
    if meta.get("role") not in PLANNED_ROLES:
        raise ConfigError(f"{cid} is a '{meta.get('role')}' card; `roster done` records the work of a dev or "
                          f"tester card")
    if active.running(cfg.project_root, str(rel(card_path, cfg.project_root))):
        raise ConfigError(f"{cid} runs now; record work done outside roster after its run ends")
    record = card.section(body, OUTSIDE)
    if meta.get("status") == "done" and attempts_of(meta) and not record:  # one marked done by hand may be recorded
        raise ConfigError(f"{cid} was done by its own run; a small fix the main session made after it is "
                          f"`roster fixed`, a larger one is a new card")
    if not what and not review:
        raise ConfigError("say where the work is (PRs, commits) and what checked it, or --review who reviewed it")
    now = card.now_utc()
    lines = [record] if record else []
    lines += [f"- {now} {what}"] if what else []
    lines += [f"- review: {review}"] if review else []
    card.set_section(card_path, OUTSIDE, "\n".join(lines), before="## Result")
    card.set_fields(card_path, {"status": "done", "updated": now})
    events.record("outside", cfg.project_root, run_paths(cfg.project_root, card_path, cid).run_id, cid,
                  what=what, review=review)
    reviewed = review or outside_review(body)
    out(f"{cid} → done outside roster · " + (f"reviewed: {reviewed}" if reviewed else
        f"not reviewed: `roster review {rel(card_path, cfg.project_root)}`, or --review who did"))
    return 0


def changed_since_written(root: Path, card_path: Path, meta: dict) -> list[str]:
    """For a card not run yet: the commits since it was written (its `updated`) that changed a
    path it owns, and the owned files changed since and not committed. Work done outside roster
    may have done part of it, or changed what its Goal assumes. Paths a card of the same run that
    ran owns too are left out: the plan put that card's work before this one."""
    if meta.get("status") != "todo" or attempts_of(meta):
        return []
    since = str(meta.get("updated") or "")
    try:
        at = dt.datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return []
    owns = meta.get("owns") or []
    owns = [owns] if isinstance(owns, str) else owns
    found, root = [], root.resolve()  # git names the repository by its real path (/private/var on macOS)
    planned = [o for p in card_path.parent.glob("*.md") if p.resolve() != card_path.resolve()
               for m in [card.read(p)[0]] if m.get("role") in PLANNED_ROLES and attempts_of(m)
               for o in ([m["owns"]] if isinstance(m.get("owns"), str) else m.get("owns") or [])]
    # by its path in the repository: a card of the same run may own it in another worktree of it
    planned = [k for k in (_in_repo(root, o) for o in planned) if k]
    for repo in owned_repos(root, owns) if owns else []:
        common = _common_dir(repo)
        mine = lambda p: (any(owned(os.path.relpath(p, root), o) for o in owns)
                          and not any(c == common and owned(os.path.relpath(p, repo), o) for c, o in planned))
        # the main branch too: a card in a worktree meets what was merged there only at its own merge
        refs = [r for r in ("HEAD", "origin/HEAD", "main", "master") if subprocess.run(
            ["git", "rev-parse", "--verify", "-q", f"{r}^{{commit}}"], cwd=repo, capture_output=True).returncode == 0]
        here = subprocess.run(["git", "rev-list", f"--since={since}", "HEAD"], cwd=repo, capture_output=True, text=True)
        log = subprocess.run(["git", "log", f"--since={since}", "--format=%x00%H %h %s", "--name-only", *refs],
                             cwd=repo, capture_output=True, text=True)
        for chunk in log.stdout.split("\0")[1:] if log.returncode == 0 and refs else []:
            head, *files = chunk.strip().split("\n")
            full, line = head.split(" ", 1)
            if any(mine(repo / f) for f in files if f):
                found.append(line[:80] + ("" if full in here.stdout else " (on the main branch, not in this checkout)"))
        try:
            paths = status_paths(repo)
        except (subprocess.CalledProcessError, OSError):
            continue
        found += [f"{os.path.relpath(p, root)} (not committed)" for p in paths
                  if mine(p) and p.is_file() and p.stat().st_mtime > at + 2]
    return found


CHANGED_SINCE = "## Changed since this card was written"


def carry_written(job: Job) -> str:
    """Before a card's first run: name what changed in its paths since it was written (work done
    outside roster), so the worker checks its Goal against the code as it is now."""
    found = changed_since_written(job.root, job.card_path, job.meta)
    if not found:
        return ""
    text = job.card_path.read_text(encoding="utf-8")
    before = "## Read first" if re.search(r"^## Read first\s*$", text, re.M) else "## Result"
    card.set_section(job.card_path, CHANGED_SINCE, "\n".join(
        ["After this card was written, these commits or edits changed paths it owns:",
         *(f"- {f}" for f in found[:10]), *([f"- … and {len(found) - 10} more"] if len(found) > 10 else []), "",
         "Read them first (`git show <commit>`). Do the part of the Goal they did not do; when they did",
         "all of it, or the Goal no longer fits the code, change nothing and stop `blocked` saying so.",
         "A commit on the main branch, not in this checkout, meets your change only when it merges:",
         "keep to what it changed, or stop `blocked` when your change would undo or contradict it."]),
        before=before)
    return f"{len(found)} change{'s' if len(found) > 1 else ''} in its paths since written"


def _give_back(cfg: Config, fixed_path: Path, cid: str, changed: list[str], first: float, out) -> None:
    """A card whose run ended between the main session's edit and its `roster fixed`, and that
    roster failed only for those files, gets back the status its worker gave (`accept`)."""
    for _, entry in active._entries(cfg.project_root):
        path = (cfg.project_root / entry["card"]).resolve()
        if entry.get("main") or path == fixed_path or not entry.get("end") or entry["end"] < first - 2:
            continue
        try:
            meta, body = card.read(path)
        except (OSError, card.CardError):
            continue
        noted = [ln for ln in card.section(body, card.BLOCKERS).split("\n")
                 if ln.startswith("- roster: changed outside owns")]
        if meta.get("status") != "failed" or not noted:
            continue
        paths = {p.strip() for p in noted[-1].split(": ", 2)[-1].split(",")}
        if paths <= set(changed):
            try:
                accept(cfg, path, f"{', '.join(sorted(paths))} was the main session's fix of {cid}", out)
            except ConfigError:
                continue


def accept(cfg: Config, card_path: Path, why: str, out=print) -> int:
    """The main session found that a roster check failed a card wrongly (a file outside `owns`
    changed, but not by the worker): the card gets back the status its worker gave in its last
    reply, and a run that stopped `blocked` again does not count towards the fix rounds."""
    card_path = card_path.resolve()
    meta, body = card.read(card_path)
    cid = str(meta.get("id") or card_path.stem)
    blockers = card.section(body, card.BLOCKERS)
    if meta.get("status") != "failed" or not any(f"- {c}" in blockers for c in CHECK_FAILURES):
        raise ConfigError(f"{cid} was not failed by a roster check (changed outside owns, a repository "
                          f"gone, git history changed); there is nothing to accept")
    reply = last_reply(cfg.project_root, card_path, cid)
    said = re.match(r"STATUS:\s*(done|blocked)\b", reply.strip())
    if not said:
        raise ConfigError(f"{cid}: its worker's last reply says neither done nor blocked; there is nothing to accept")
    fields = {"status": said.group(1), "updated": card.now_utc()}
    if said.group(1) == "blocked" and not WAITING.match(reply.strip()):  # as the run would have counted it
        fields["attempts"] = max(attempts_of(meta) - 1, 0)
    card.set_fields(card_path, fields)
    card.add_blocker(card_path, f"roster: accepted by the main session as {said.group(1)}: {why}")
    events.record("accept", cfg.project_root, run_paths(cfg.project_root, card_path, cid).run_id, cid,
                  status=said.group(1), why=why)
    out(f"{cid} → {said.group(1)} (its worker's status) · attempts {fields.get('attempts', attempts_of(meta))}")
    if said.group(1) == "done" and meta.get("role") == "dev":
        over_limits(cfg, card_path, cid, out)
    return 0


def role_of(path: Path) -> str | None:
    try:
        return card.read(path)[0].get("role")
    except (OSError, card.CardError):
        return None


def review_sep(cards_dir: Path) -> str:
    """How review cards are named beside a card: `<id>.review.md`, which sorts right after the
    card, or `<id>-review.md` in an older run that already named them so."""
    old = [p for p in cards_dir.glob("*-review*.md")  # `.final-review` holds "-review" too: not old
           if ".review" not in p.stem and ".final-review" not in p.stem and role_of(p) in REVIEW_ROLES]
    return "-" if old else "."


def review_cards(card_path: Path) -> list[Path]:
    """The review cards of a card: `<id>.review.md`, then one per extra reviewer or advisor
    (`<id>.review-<profile>.md`); runs named the old way use `-review`. A card is a review card
    by its role, not its name: a dev card may be called `30-review-page`."""
    found = []
    for sep in (".", "-"):
        main = card_path.with_name(f"{card_path.stem}{sep}review.md")
        found += [p for p in (main, *sorted(card_path.parent.glob(f"{card_path.stem}{sep}review-*.md")))
                  if p.is_file()]
    return [p for p in found if role_of(p) in REVIEW_ROLES]


def changes_asked(card_path: Path, meta: dict) -> list[tuple[str, str]]:
    """(review card name, findings) of each review that asked for changes after the card's last run."""
    found = []
    for review in review_cards(card_path):
        rmeta, body = card.read(review)
        findings = "\n".join(ln for ln in card.section(body, "## Result").split("\n")
                             if not ln.strip().startswith("<!--")).strip()
        if (rmeta.get("status") == "done" and VERDICT_CHANGES.match(findings)
                and str(rmeta.get("updated", "")) > str(meta.get("updated", ""))):
            found.append((review.name, findings))
    return found


def review_asks_changes(card_path: Path, meta: dict) -> bool:
    return bool(changes_asked(card_path, meta))


def carry_review(job: Job) -> str:
    """Before a fix round: copy the findings of the card's last reviews into the card under
    "## Fix round N — review findings", from each review that asked for changes after the card's
    last run, unless the card holds them already. Returns a note for the summary, or ''."""
    rounds = attempts_of(job.meta)
    found = changes_asked(job.card_path, job.meta)
    if not found:
        return ""
    text = job.card_path.read_text(encoding="utf-8")
    before = "## Read first" if re.search(r"^## Read first\s*$", text, re.M) else "## Result"
    names = ", ".join(f"`{name}`" for name, _ in found)
    findings = found[0][1] if len(found) == 1 else "\n\n".join(f"From `{n}`:\n{f}" for n, f in found)
    # a fix round that stopped on a question is run again as the same round: its section stays,
    # and the findings of a review since then are added to it, unless the card has them already
    # (the main session may have written them in itself)
    marked = [ln.strip() for ln in findings.split("\n") if re.match(r"P[0-3]\b", ln.strip())]
    if findings in text or (marked and all(ln in text for ln in marked)):
        return ""
    if not rounds:
        # every run so far stopped blocked (waiting on CI, say) and a review of the work asked for
        # changes: not a fix round by count, but the worker must see the findings all the same
        card.set_section(job.card_path, f"## Review findings (from {names})", findings, before=before)
        return "review findings added"
    heading = next((ln.strip() for ln in text.split("\n") if re.match(rf"## Fix round {rounds}\b", ln)), None)
    if heading:
        findings = f"{card.section(card.read(job.card_path)[1], heading)}\n\nFrom a later review ({names}):\n{findings}"
    card.set_section(job.card_path, heading or f"## Fix round {rounds} — review findings (from {names})",
                     findings, before=before)
    return f"review findings added (fix round {rounds})"


RECHECK = "## Recheck — changed since the last check"


def definitions_of(card_path: Path) -> Path | None:
    """The lead card of this card's run when it has a `## Definitions` section with something in it."""
    for path in sorted(card_path.parent.glob("*.md")):
        try:
            meta, body = card.read(path)
        except card.CardError:
            continue
        if meta.get("role") == "lead" and card.section(body, "## Definitions").strip():
            return path
    return None


def last_run_start(card_path: Path) -> str | None:
    """When the card's latest run started (UTC ISO, from its log), or None when it never ran. A
    card's `updated` is when that run ended: work finished while it ran came after its start."""
    log = card_path.parent.parent / "logs" / f"{card_path.stem}.log"
    if not log.is_file():
        return None
    starts = re.findall(r"(?m)^# roster run .* · (\S+Z)$", log.read_text(encoding="utf-8", errors="replace"))
    return starts[-1] if starts else None


def carry_changes(job: Job) -> str:
    """Before a tester checks a finished card again: name the dev cards of the run that finished
    after its last check, so it re-proves what they reach instead of the whole run. Returns a note
    for the summary, or ''."""
    if job.role != "tester" or not job.recheck:
        return ""
    # a card that finished while the last check ran may have changed what it had already checked
    since = last_run_start(job.card_path) or str(job.meta.get("updated", ""))
    changed = []
    for path in sorted(job.card_path.parent.glob("*.md")):
        meta = card.read(path)[0]
        if meta.get("role") == "dev" and str(meta.get("updated", "")) > since:
            owns = meta.get("owns") or []
            changed.append(f"- `{meta.get('id') or path.stem}`: "
                           + ", ".join(f"`{o}`" for o in ([owns] if isinstance(owns, str) else owns)))
    text = job.card_path.read_text(encoding="utf-8")
    if not changed:
        if RECHECK in text:  # an earlier recheck's list is not this one's
            card.set_section(job.card_path, RECHECK, "No card changed code since your last check.")
        return ""
    before = "## Read first" if re.search(r"^## Read first\s*$", text, re.M) else "## Result"
    card.set_section(job.card_path, RECHECK, "\n".join(
        ["These cards changed code after your last check (their own reviews read them):", *changed, "",
         "Run again the cases those changes can reach, and the checks over the whole change that",
         "are cheap (typecheck, the scope of changed files). Keep the result of every other case",
         "from your last check, saying it was not run again."]), before=before)
    return f"recheck of {len(changed)} changed card{'s' if len(changed) > 1 else ''}"


# a worker that did its work and stops only to wait on something outside (CI, a deploy) says so
# (worker rule 4): its run counts like a finished one, a review of it makes the next a fix round
WAITING = re.compile(r"STATUS:\s*blocked\W+waiting on\b", re.I)
VERDICT_CHANGES = re.compile(r"Verdict:\s*(changes-requested|revise)\b", re.I)
FINISHED = ("done", "blocked", "failed")
# sections a worker fills in or reads, never removes: losing one means it overwrote the card
KEPT_HEADINGS = ("## Goal", "## Definition of Done", "## Result")
# the sections a worker writes, and those roster writes around a run: never put back from the card
# as the run began
WORKER_SECTIONS = ("## Result", "## Blockers / Questions", "## Own pass")
ROSTER_SECTIONS = ("## Over the project's limits", "## Upstream changes", "## Previous review")
# how the sections a lead was given, or its dev cards read, begin; any other is its own plan's text,
# which it may drop (a design the card files replaced)
LEAD_BRIEF = ("## Goal", "## Read first", "## Definitions", "## Edge cases", "## Definition of Done", "## Spec",
              "## Fix round", "## Review findings", "## Recheck", "## Changed since")
# A worker still running this long after its card is finished (and unchanged) is held open by
# something it started, such as a command waiting on input or a background job: it is stopped.
LINGER_SECONDS = 120
POLL_SECONDS = 1.0
# Set when one command runs several workers side by side (advisors) and is interrupted: a
# signal only reaches the main thread, so each worker's wait loop stops its worker on this.
STOPPING = threading.Event()


@functools.cache
def codex_login() -> str:
    """How codex is logged in: `chatgpt`, `api key` or `none` (never the key itself)."""
    try:
        proc = subprocess.run(["codex", "login", "status"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return "none"
    text = proc.stdout + proc.stderr
    return "chatgpt" if "ChatGPT" in text else "api key" if "API key" in text else "none"


def power_problem() -> str | None:
    """A Mac on battery or in Low Power Mode runs builds, drills and timings several times slower,
    so probes time out and drills fail for reasons that are not the code's; on battery `caffeinate
    -s` does not hold the Mac awake either."""
    if sys.platform != "darwin" or not shutil.which("pmset"):
        return None
    try:
        batt = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
        settings = subprocess.run(["pmset", "-g"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = [what for what, hit in (("on battery", "'Battery Power'" in batt),
                                    ("in Low Power Mode", re.search(r"^\s*lowpowermode\s+1\b", settings, re.M)))
             if hit]
    if not found:
        return None
    return (f"this Mac is {' and '.join(found)}: builds, drills and timings run slower and may fail for "
            "that alone; plug it in and turn Low Power Mode off")


def login_problem(r: Resolved) -> str | None:
    """A codex worker on a subscription (a provider without base_url) needs codex logged in with
    ChatGPT: logged in with an API key, it would quietly bill that key instead."""
    if r.engine != "codex" or r.provider_cfg.get("base_url"):
        return None
    login = codex_login()
    if login == "chatgpt":
        return None
    return f"codex is logged in with {'an API key' if login == 'api key' else 'nothing'}, not ChatGPT (`codex login`)"


def wait_worker(proc: subprocess.Popen, card_path: Path) -> bool:
    """Wait for the worker to exit. If its card has been finished and unchanged for
    LINGER_SECONDS while it still runs, stop it and return True. Interrupted (Ctrl-C), it stops
    the worker too: in its own process group, the worker does not get the terminal's signal."""
    seen = None  # (card mtime, when first seen) while the card is finished
    try:
        while True:
            try:
                proc.wait(timeout=POLL_SECONDS)
                return False
            except subprocess.TimeoutExpired:
                pass
            if STOPPING.is_set():
                raise KeyboardInterrupt
            try:
                mtime = card_path.stat().st_mtime
                finished = card.read(card_path)[0].get("status") in FINISHED
            except (OSError, card.CardError):  # the worker may be writing it right now
                finished = False
            if not finished:
                seen = None
            elif seen is None or seen[0] != mtime:
                seen = (mtime, time.monotonic())
            elif time.monotonic() - seen[1] >= LINGER_SECONDS:
                stop(proc)
                return True
    except BaseException:
        stop(proc)
        raise


def stop(proc: subprocess.Popen) -> None:
    """Stop the worker and everything it started (its process group)."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=10)
            return
        except subprocess.TimeoutExpired:
            pass


def launch_plan(job: Job, r: Resolved) -> tuple[engines.Command, dict] | str:
    """The command and environment for a fallback step, or why it cannot start here."""
    if r.engine == "http":
        return "engine http has no tools"
    cmd = engines.build(r, project=job.root, card=rel(job.card_path, job.root), prompt=job.prompt,
                        prompt_file=rel(job.paths.prompt_file, job.root),
                        last_message=rel(job.paths.last_message, job.root))
    missing = engines.missing_keys(cmd)
    if missing:
        return f"{', '.join('$' + m for m in missing)} not set"
    env = engines.child_env(cmd)
    if not shutil.which(cmd.argv[0], path=env.get("PATH")):
        return f"'{cmd.argv[0]}' is not on PATH"
    # the same checks as the first seat's (`execute`): a hop must not start where that seat could not
    return login_problem(r) or tunnel_problem(r) or (cmd, env)


def execute(job: Job, fallback: bool = True) -> Outcome:
    """Run the worker, then check the card and `owns`. Every pre-check happens before the card
    is touched, so a refused run leaves it exactly as it was.

    When the worker leaves the card unfinished because its model could not work (not available,
    API error, rate limit or quota, refusal), the next model of the fallback chain runs the same
    card. That is still one attempt: a fallback is not a fix round."""
    if job.entry is None:
        with holding(job):
            return execute(job, fallback)
    return _work(job, job.meta["owns"], engines.child_env(job.cmd), fallback, job.entry, time.time())


@contextmanager
def holding(job: Job):
    """The card registered as running, with what it uses held, from the checks that may refuse it to
    the end of the block."""
    owns = job.meta.get("owns")
    if job.resolved.engine == "http":
        raise ConfigError("engine http has no tools, so it cannot work a card; use `roster ask`")
    if not isinstance(owns, list):
        raise card.CardError(f"{job.card_path.name} has no `owns` list (an empty one means: "
                             f"only the card itself)")
    env = engines.child_env(job.cmd)
    if not shutil.which(job.cmd.argv[0], path=env.get("PATH")):
        raise ConfigError(f"'{job.cmd.argv[0]}' is not on PATH")
    problem = login_problem(job.resolved) or tunnel_problem(job.resolved)
    if problem:
        raise ConfigError(problem)
    card_rel = str(rel(job.card_path, job.root))
    with active.lock(job.root), (active.machine_lock() if job.uses else nullcontext()):
        # other cards may be running in this project right now, and cards of any project may
        # hold what this one uses
        # a plan critique reads the plan's cards, which its lead rewrites: the two never run at once
        reads = [str(rel(job.card_path.parent, job.root))] if job.role == "advisor" else []
        busy = (active.conflict(job.root, card_rel, owns, reads)
                or (job.uses and active.in_use(job.uses, job.card_path)))
        if busy:
            raise ConfigError(f"{job.card_id} not started: {busy}")
        job.entry = active.register(job.root, job.paths.run_id, card_rel, owns, reads)
        held = active.hold(job.uses, job.card_path) if job.uses else None
    try:
        with awake():
            yield
    finally:
        active.finish(job.entry)
        job.entry = None
        if held:
            held.unlink(missing_ok=True)


# programs that listen on a local port to carry it to another machine (ssh LocalForward, ...)
TUNNEL_PROGRAMS = {"ssh", "autossh", "kubectl", "cloud-sql-proxy", "cloud_sql_proxy",
                   "session-manager-plugin", "sshuttle", "gcloud"}


def open_tunnels() -> list[dict]:
    """{"program", "port", "pid", "started"} for each local port a tunnel program listens on now."""
    tool = shutil.which("lsof")
    if not tool:
        return []
    try:
        out = subprocess.run([tool, "-nP", "-iTCP", "-sTCP:LISTEN", "-F", "pcn"], capture_output=True,
                             text=True, timeout=5).stdout
    except subprocess.TimeoutExpired:
        return []
    found, pid, program = {}, 0, ""
    for line in out.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("c"):
            program = line[1:]
        elif line.startswith("n") and program in TUNNEL_PROGRAMS:
            port = line.rsplit(":", 1)[-1]
            found[(program, port, pid)] = {"program": program, "port": port, "pid": pid, "started": _started(pid)}
    return [found[k] for k in sorted(found)]


def _started(pid: int) -> str:
    """When the process began: with its pid it names one tunnel, not a later process given the same pid."""
    proc = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True)
    return proc.stdout.strip()


def allowed_tunnels_path() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "roster" / "tunnels-allowed.json"


def allowed_tunnels() -> list[dict]:
    try:
        return json.loads(allowed_tunnels_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def listening_tunnels() -> list[str]:
    """`<program> :<port>` for each open tunnel the user has not allowed (`roster tunnel allow`). An
    allowance names one tunnel process: once it ends, a new tunnel on the same port is refused again."""
    allowed = allowed_tunnels()
    return [f"{t['program']} :{t['port']}" for t in open_tunnels() if t not in allowed]


def tunnel_problem(r: Resolved) -> str | None:
    """A worker with no sandbox does not start while a tunnel is open: the hooks stop a command that
    names a tunnel port, not code that finds one in a config file, and nothing else stands between
    such a worker and the server behind the tunnel (which may be production). agy and pi have no
    sandbox of their own."""
    if r.engine == "http" or (r.sandbox and r.engine not in ("agy", "pi")):
        return None
    tunnels = listening_tunnels()
    if not tunnels:
        return None
    return (f"not started: a tunnel is open ({', '.join(tunnels)}) and engine {r.engine} runs this card "
            f"without a sandbox; close the ssh session or port-forward, then run the card again. A tunnel "
            f"the user knows to be safe: the user runs `roster tunnel allow` in their own terminal (not an agent)")


@contextmanager
def awake():
    """macOS sleeps after its idle time even while a worker runs (the session that started it
    sits waiting), and the worker, its builds and its timings sleep with it: hold the Mac awake
    until the run ends. `-i` alone did not keep it from idle sleep on AC power; `-s` does. `-w`
    ends the hold with roster too if roster is killed."""
    tool = shutil.which("caffeinate") if sys.platform == "darwin" else None
    hold = subprocess.Popen([tool, "-i", "-s", "-w", str(os.getpid())], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL) if tool else None
    try:
        yield
    finally:
        if hold:
            hold.terminate()
            hold.wait()


def _work(job: Job, owns: list[str], env: dict, fallback: bool, entry: Path, wall_start: float) -> Outcome:
    paths, root = job.paths, job.root
    card_rel = rel(job.card_path, root)
    paths.prompt_file.parent.mkdir(parents=True, exist_ok=True)
    paths.prompt_file.write_text(job.prompt, encoding="utf-8")
    paths.log.parent.mkdir(parents=True, exist_ok=True)
    # who works it, on the card itself: engine/provider/model:effort (the seat that answered, after
    # a fallback)
    fields = {"status": "doing", "attempts": attempts_of(job.meta) + 1, "updated": card.now_utc(),
              "worker": job.resolved.label}
    if job.staffing:
        fields["staffing"] = job.staffing
    if job.tier:
        fields["tier_used"] = job.tier
    card.set_fields(job.card_path, fields)
    as_begun = job.card_path.read_text(encoding="utf-8")
    kept = card.headings(as_begun, KEPT_HEADINGS)
    repos = git_repos(root, owns)
    before, head_before = snapshot(root, repos), heads_of(repos)
    roster_before = roster_listing(root)  # git ignores `.roster/`: what is deleted there is seen from this
    # a planned card's own change, kept apart from what earlier cards left in the same paths
    own_repos = owned_repos(root, owns)  # taken now: one may be gone by the end
    tree_repos = own_repos if job.role in PLANNED_ROLES else []
    tree_before = trees_of(root, tree_repos)
    quota_before = quota.left() if job.resolved.engine == "agy" else None
    started = time.monotonic()
    r, cmd, hops, reason, stopped = job.resolved, job.cmd, [], None, False
    log_start = paths.log.stat().st_size if paths.log.is_file() else 0
    begun = card.now_utc()
    with open(paths.log, "a", encoding="utf-8") as log:  # earlier runs of the card stay above
        log.write(("\n" if log_start else "") + f"# roster run {job.role} {card_rel} · {r.label} "
                  f"(profile {r.profile}) · {begun}\n")
    while True:
        paths.last_message.unlink(missing_ok=True)
        offset = paths.log.stat().st_size
        with open(paths.log, "a", encoding="utf-8") as log:
            log.write(f"# {engines.render(cmd)}\n\n")
            log.flush()
            # its own process group, so stopping it also stops what it started
            proc = subprocess.Popen(cmd.argv, cwd=root, env=env, text=True, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True,
                                    stdin=subprocess.PIPE if cmd.stdin is not None else subprocess.DEVNULL)
            if cmd.stdin is not None:
                proc.stdin.write(cmd.stdin)
                proc.stdin.close()
            stopped = wait_worker(proc, job.card_path)
            if stopped:
                log.write(f"\n# roster: stopped the worker, still running {LINGER_SECONDS}s after it "
                          f"finished the card\n")
        if card.read(job.card_path)[0].get("status") in FINISHED:
            break
        segment = paths.log.read_bytes()[offset:].decode("utf-8", errors="replace")
        if budget_reached(segment):  # another model would spend the same money: no fallback
            reason = f"budget{f' ${r.max_budget_usd}' if r.max_budget_usd else ''} reached"
            break
        if turn_cap_reached(segment):  # a loop of the worker's own, not the model's: no fallback
            reason = (f"turn cap ({engines.MAX_TURNS}) reached: the worker went round in a loop, most often "
                      f"checking on a background command turn after turn; read the end of its log")
            break
        reason = failure_reason(segment, read_output(r.engine, segment, paths.last_message).reply)
        if reason is None or not fallback or reason == "offline":
            break
        nxt, plan = r.next_fallback(), None
        while nxt is not None:
            plan = launch_plan(job, nxt)
            if not isinstance(plan, str):
                break
            with open(paths.log, "a", encoding="utf-8") as log:
                log.write(f"\n# fallback skipped: {nxt.label} · {plan}\n")
            nxt = nxt.next_fallback()
        if nxt is None:
            break
        hops.append((r, nxt, reason))
        with open(paths.log, "a", encoding="utf-8") as log:
            log.write(f"\n# fallback: {r.label} → {nxt.label} · reason: {reason}\n")
        r, (cmd, env) = nxt, plan
    seconds = time.monotonic() - started
    if hops:
        card.set_fields(job.card_path, {"worker": r.label})
    # another session may have removed a worktree meanwhile: compare only what is still there
    gone = [repo for repo in repos if not repo.is_dir()]
    repos = [repo for repo in repos if repo not in gone]
    if gone and before is not None:
        before = {p: f for p, f in before.items() if not any(_inside(root / p, repo) for repo in gone)}
    after, head_after = snapshot(root, repos), heads_of(repos)
    tree_after = trees_of(root, [repo for repo in tree_repos if repo not in gone])

    meta, body = card.read(job.card_path)
    status = meta.get("status")
    # a tester's card is done once its gate is computed, PASS or FAIL (roles/tester.md): a gate
    # that failed is a finding about the code, not a failed run, so the run after the fix is a
    # recheck that keeps its seat
    if job.role == "tester" and status == "failed" and gate_of(body):
        status = "done"
        card.set_fields(job.card_path, {"status": "done"})
    # why the engine cut the worker off, kept before a guard below may fail the card anyway
    stop = reason if status not in FINISHED and reason in (*ENGINE_STOPS, "refusal") else None
    if status not in FINISHED:
        why = f": {reason}" if reason else ""
        if reason == "rate limit or quota" and r.engine == "agy" and (full := quota.refills()):
            why += f" (agy left: {full})"
        elif reason == "rate limit or quota" and r.engine in ("claude", "codex"):
            seen = read_output(r.engine, paths.log.read_bytes()[log_start:].decode("utf-8", errors="replace"),
                               paths.last_message).windows
            if full := quota.windows_refills(seen):
                why += f" ({r.engine} left: {full})"
        tried = f" after {' → '.join(a.model for a, _, _ in hops)} → {r.model}" if hops else ""
        if reason in ENGINE_STOPS:
            # the model could not work at all (login, quota, outage): its card is cut off, not
            # wrong, so it stays `doing` and the next run keeps its seat and attempt
            card.add_blocker(job.card_path, f"roster: the worker exited (code {proc.returncode}) "
                                            f"without updating this card{why}{tried}; that is the "
                                            f"engine's doing, not the card's: fix it, then run the "
                                            f"card again (same seat, not a fix round). Worker of the "
                                            f"next run: first read `git diff` and the new files under "
                                            f"owns; they may hold this cut-off run's partial change, "
                                            f"to finish, not to start over")
            status = "doing"
        else:
            card.add_blocker(job.card_path, f"roster: the worker exited (code {proc.returncode}) "
                                            f"without updating this card{why}{tried}")
            status = "failed"
    # a worker that rewrote the card with a find-the-first-match script can hit a heading quoted
    # in the Goal and overwrite the text after it: the spec it cut is put back from the card as the
    # run began; only a Result that is gone leaves the card without the worker's record
    lead = card.read(job.card_path)[0].get("role") == "lead"
    restored = card.restore(job.card_path, as_begun, (*WORKER_SECTIONS, *ROSTER_SECTIONS),
                            *([LEAD_BRIEF] if lead else []))
    if restored:
        card.add_blocker(job.card_path, "roster: put back what the worker's last write cut from this card: "
                                        + ", ".join(restored))
    lost = [h for h in kept if h not in card.headings(card.read(job.card_path)[1], kept)]
    if lost:
        card.add_blocker(job.card_path, f"roster: the worker removed {', '.join(f'`{h}`' for h in lost)} "
                                        "from this card; restore the card's sections from the log or "
                                        "git, then run it again")
        status = "failed"
    # what the cards running alongside changed under their own owns is theirs, not this card's,
    # unless this worker's own tool calls wrote it (below)
    others = active.alongside(root, entry, wall_start, time.time())
    outside = changed_outside(before, after, owns + [o for e in others for o in e["owns"]], str(card_rel), root,
                              since=wall_start)
    in_theirs = sorted(set(changed_outside(before, after, owns, str(card_rel), root, since=wall_start) or [])
                       - set(outside or []))
    # in a folder of repositories other tickets and sessions work beside the card: what changed
    # in a repository it owns no path in is its doing only when what it asked its tools names it
    engines_used = {r.engine, job.resolved.engine} | {b.engine for _, b, _ in hops}
    segment = paths.log.read_bytes()[log_start:].decode("utf-8", errors="replace")
    # what a codex worker printed (a file list naming a path) is not a command it ran
    # agy's older json mode printed no steps: its log is read line by line, as for an unknown engine
    parsed = engines_used <= {"claude", "codex"} or (
        engines_used <= {"claude", "codex", "agy"} and any(e.get("event") == "init" for e in _events(segment)))
    asked = tool_inputs(segment) + codex_calls(segment) + agy_calls(segment) if parsed else log_lines(segment)
    meanwhile = [p for p in outside or [] if not by_worker(root, p, repos, own_repos, asked, job.shared)]
    if outside:
        outside = [p for p in outside if p not in meanwhile]
    # a file outside every owns that a card alongside asked its tools to change, and this worker
    # never named, is that card's: its own owns check fails it, not this one
    claimed = {p: e for p in outside or [] if not by_worker(root, p, repos, [], asked)
               for e in others if claimed_by(root, e, p, repos)}
    if claimed:
        outside = [p for p in outside if p not in claimed]
    # a file git ignores (a tool's lock file, a cache) that changed in a repository a card alongside
    # works in too may be either card's: it is this worker's only when what it asked names it
    busy = [repo for repo in own_repos if any(repo in owned_repos(root, e["owns"]) for e in others)]
    beside = [p for p in outside or [] if "stat" in (_kind(before.get(p, "-")), _kind(after.get(p, "-")))
              and any(_inside(root / p, repo) for repo in busy) and not by_worker(root, p, repos, [], asked)]
    if beside:
        outside = [p for p in outside if p not in beside]
    # a file git ignores that a tool rewrote (a tsbuildinfo, a module's lock file, a cache) never
    # reaches a commit: it is noted, not failed; a dotenv file holds secrets and settings, so it
    # still fails
    generated = [p for p in outside or [] if "stat" in (_kind(before.get(p, "-")), _kind(after.get(p, "-")))
                 and not Path(p).name.startswith(".env")]
    if generated:
        outside = [p for p in outside if p not in generated]
    # a lead, advisor or reviewer writes cards only, and the cards it writes may quote `.env` in the
    # command that writes them; a dotenv changing under it is someone's edit (a variable the user
    # added), noted for the main session to check rather than failing the card
    settings = [p for p in outside or [] if job.role in CARD_ROLES and Path(p).name.startswith(".env")
                and "stat" in (_kind(before.get(p, "-")), _kind(after.get(p, "-")))]
    if settings:
        outside = [p for p in outside if p not in settings]
    # a reviewer or advisor only reads: a file it never named in what it asked for is someone
    # else's (the main session copying files in while a review runs), noted rather than failed
    unnamed = [p for p in outside or [] if job.role in REVIEW_ROLES and not by_worker(root, p, repos, [], asked)]
    if unnamed:
        outside = [p for p in outside if p not in unnamed]
    # a path a card alongside owns that this worker's own calls wrote is a change outside its owns
    # too; read from an engine's parsed stream only, where a call is told apart from its output
    crossed = [p for p in in_theirs if parsed and by_worker(root, p, repos, [], asked)]
    if crossed:
        outside = sorted({*(outside or []), *crossed})
    # the owns check cannot see `.roster/` (git ignores it): what this worker wrote there is read
    # from its own calls, and only its card, its evidence folder and its owns are its to write
    under_roster = roster_writes(root, job.card_path, job.role, owns, asked, wall_start, roster_before) if parsed else []
    # a file deleted there that no call of this worker names (or a log that cannot tell) is noted,
    # not failed: a card alongside or the main session may have removed it
    roster_gone = sorted(p for p in roster_before - roster_listing(root)
                         if f"{p} (deleted)" not in under_roster
                         and not any(owned(p, a) for a in roster_allowed(root, job.card_path, job.role, owns)))
    if under_roster:
        card.add_blocker(job.card_path, "roster: wrote under .roster/ outside its card"
                                        + (", its evidence folder and its owns" if job.role in PLANNED_ROLES else "")
                                        + f": {', '.join(under_roster)}")
        status = "failed"
    def named(e: dict) -> str:  # a card of another run with its run: two runs hold cards of one name
        other = Path(e["card"])
        return other.stem if other.parent == Path(card_rel).parent else f"{other.parent.parent.name}/{other.stem}"

    with_others = f" (alongside {', '.join(sorted({named(e) for e in others}))})" if others else ""
    if outside is None:
        owns_note = "owns unchecked (no git repository)"
    elif outside:
        card.add_blocker(job.card_path, f"roster: changed outside owns{with_others}: {', '.join(outside)}")
        status = "failed"
        owns_note = f"OUTSIDE owns{with_others}: {', '.join(outside)}"
    else:
        owns_note = f"owns ok{with_others}"
    if crossed:
        owns_note += f" · written by this worker in what a card alongside owns: {', '.join(crossed)}"
    if under_roster:
        owns_note += f" · WROTE UNDER .roster/: {few(under_roster)}"
    if roster_gone:
        owns_note += (f" · deleted under .roster/ during the run, "
                      f"{'not named by this worker' if parsed else 'its log cannot tell by whom'}: {few(roster_gone)}")
    if claimed:
        owns_note += (" · changed by a card alongside, not by this worker: "
                      + ", ".join(f"{p} ({Path(e['card']).stem})" for p, e in claimed.items()))
    if generated:
        owns_note += f" · ignored files changed (tool output, never committed): {few(generated)}"
    if settings:
        owns_note += f" · a dotenv changed while a card-writing role ran (check who changed it): {', '.join(settings)}"
    if beside:
        owns_note += (" · an ignored file changed while a card alongside worked in its repository, never named "
                      f"by this worker: {', '.join(beside)}")
    if unnamed:
        owns_note += f" · changed meanwhile, not by this read-only worker: {few(unnamed)}"
    if meanwhile:
        owns_note += (f" · changed meanwhile in other repositories, not by this worker: "
                      f"{', '.join(meanwhile[:3])}{f' and {len(meanwhile) - 3} more' if len(meanwhile) > 3 else ''}")
    moved = [repo for repo in repos if head_after[repo] != head_before[repo]]
    # a repository under a shared path (task notes others amend) counts as one the card does not own
    strict = [repo for repo in own_repos if not any(owned(os.path.relpath(repo, root) + "/", s) for s in job.shared)]
    # the main session commits finished cards while others run: a HEAD that moved is this worker's
    # doing only when one of its tool calls changes history (in a repository it owns no path in,
    # one that also names that repository)
    # what a codex worker read (a document quoting `git revert`) is not a command it ran
    ran = tool_inputs(segment) + codex_calls(segment) + agy_calls(segment) if parsed else asked
    moved_meanwhile = [repo for repo in moved if not moved_by_worker(root, repo, ran, named=repo not in strict)]
    moved = [repo for repo in moved if repo not in moved_meanwhile]
    if moved_meanwhile:
        where = ", ".join(os.path.relpath(repo, root) for repo in moved_meanwhile if repo != root)
        owns_note += f" · HEAD moved meanwhile, not by this worker{f': {where}' if where else ''}"
        # a pull or commit by someone else that changed the card's own paths lands in its diff
        # (base_tree..head_tree): name those paths so the review leaves them out
        upstream = [(repo, upstream_paths(root, repo, head_before[repo], head_after[repo], owns))
                    for repo in moved_meanwhile]
        upstream = [(repo, paths) for repo, paths in upstream if paths]
        if upstream:
            lines = "\n".join(f"- {card.now_utc()} {os.path.relpath(repo, root)} {head_before[repo][:8]}.."
                              f"{head_after[repo][:8]}: {', '.join(paths)}" for repo, paths in upstream)
            done = card.section(card.read(job.card_path)[1], "## Upstream changes")
            card.set_section(job.card_path, "## Upstream changes", f"{done}\n{lines}".strip(), before="## Result")
            owns_note += " · commits of others changed owned paths: " + ", ".join(
                p for _, paths in upstream for p in paths)
    removed = [repo for repo in gone if repo in strict or removed_by_worker(root, repo, asked)]
    if removed:
        card.add_blocker(job.card_path, "roster: a repository is gone after the run: "
                                        + ", ".join(os.path.relpath(repo, root) for repo in removed))
        status = "failed"
        owns_note += " · REPOSITORY GONE"
    if len(gone) > len(removed):
        owns_note += (" · removed meanwhile, not by this worker: "
                      + ", ".join(os.path.relpath(repo, root) for repo in gone if repo not in removed))
    if moved:
        where = "; ".join(
            ("" if repo == root else f"{os.path.relpath(repo, root)} ")
            + f"HEAD {head_before[repo][:8] or 'none'} → {head_after[repo][:8] or 'none'}" for repo in moved)
        card.add_blocker(job.card_path, f"roster: the worker changed git history ({where})")
        status = "failed"
        owns_note += " · HEAD MOVED"
    output = read_output(r.engine, paths.log.read_bytes()[log_start:].decode("utf-8", errors="replace"),
                         paths.last_message)
    if output.cost_usd is None and r.price:
        output.estimate = events.priced(r.engine, r.provider, r.model, output.tokens, {f"{r.provider}/{r.model}": r.price})
    # a model does not know the time; the card gets the real one. A run that stopped blocked on a
    # question, and a finished card run again before any review asked for changes was wrong in
    # nothing: neither is a fix round, so neither counts towards the limit.
    fields = {"status": status, "updated": card.now_utc()}
    if (status == "blocked" and not WAITING.match(output.reply.strip())) or job.recheck:
        fields["attempts"] = attempts_of(job.meta)
    # the card's change from its first run to its latest; a card whose first run recorded no
    # trees (it ended early) keeps none, and its reviewers read the uncommitted change instead
    if tree_before and tree_after and (job.meta.get("base_tree") or attempts_of(job.meta) == 0):
        if not job.meta.get("base_tree"):
            fields["base_tree"] = tree_before
        fields["head_tree"] = tree_after
    card.set_fields(job.card_path, fields)
    with open(paths.log, "a", encoding="utf-8") as log:
        log.write(f"\n# roster: {status} after {seconds:.0f}s\n")
    reply = check_reply(output.reply, status)
    used = quota.spent(quota_before, quota.left(), agy_alone(begun)) if quota_before else None
    if r.engine in ("claude", "codex") and output.windows:
        used = quota.windows_spent(output.windows, not quota.others_running(r.engine))
    if used:  # the run's index reads it from the log (an agy figure is nowhere else in it)
        with open(paths.log, "a", encoding="utf-8") as log:
            log.write(f"# roster: quota {r.engine} {json.dumps(used)}\n")
    # what this run took, on the card a person opens (the run's README adds up every run)
    card.set_fields(job.card_path, {"last_run": f"{duration(seconds)} · " + quota.spent_text(
        output.cost_usd if output.cost_usd is not None else output.estimate,
        {r.engine: {k: used[k] for k in ("5h", "week") if k in used}} if used else {}, output.cost_usd is None)})
    # the card's change and paths stay in the ledger when its card is gone, so it can be replayed later
    base, head = job.meta.get("base_tree") or fields.get("base_tree"), fields.get("head_tree")
    owns = job.meta.get("owns") or []
    replay = {"trees": {"base": str(base), "head": str(head)}, "paths": [owns] if isinstance(owns, str) else owns} \
        if base and head else {}
    if paths.run_id != "eval":  # `roster eval` grades its cases in throwaway copies; the ledger is real work
        events.record("run", root, paths.run_id, job.card_id, role=job.role, engine=r.engine, provider=r.provider,
                      model=r.model, effort=r.effort, profile=r.profile, tier=job.tier, staffing=job.staffing,
                      start=begun, status=status, attempts=attempts_of(card.read(job.card_path)[0]),
                      seconds=round(seconds), cost=output.cost_usd, tokens=output.tokens, owns=owns_note,
                      reply=reply, fallbacks=len(hops), **replay, **({"quota": used} if used else {}),
                      **({"why": blocked_why(output.reply, job.card_path)} if status == "blocked" else {}),
                      **({"stop": stop} if stop else {}),
                      **(finding_origins(root, job.card_path, events.review_of(job.card_path))
                         if job.role in events.REVIEWING else {}),
                      **(review_reading(root, job.card_path, job.meta, tool_inputs(segment) + codex_calls(segment)
                                        + agy_calls(segment)) if job.role == "reviewer" and parsed else {}))
    return Outcome(job, r, status, proc.returncode, reply, owns_note, seconds, output, hops, stopped, used)


def agy_alone(begun: str) -> bool:
    """No other agy worked from `begun` until now: none is running, and no agy run in the ledger
    (any project) overlapped. The quota is the account's, so another one's spending lands in ours."""
    if quota.others_running():
        return False
    since = dt.datetime.fromisoformat(begun.replace("Z", "+00:00"))
    for e in events.read():
        if e.get("kind") != "run" or e.get("engine") != "agy" or not e.get("start"):
            continue
        end = dt.datetime.fromisoformat(e["ts"].replace("Z", "+00:00"))
        if end > since:
            return False
    return True


def blocked_why(reply: str, card_path: Path) -> str:
    """Why a worker stopped blocked, for the ledger: its STATUS line, else the first line of the
    card's "## Blockers / Questions"."""
    said = re.search(r"STATUS:\s*blocked\W*(.+)", reply or "")
    if said and said.group(1).strip():
        return said.group(1).strip()[:200]
    try:
        text = card.section(card.read(card_path)[1], "## Blockers / Questions")
    except card.CardError:
        return ""
    lines = [ln.strip(" -*") for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("<!--")]
    return lines[0][:200] if lines else ""


def _toplevel(path: Path) -> Path | None:
    proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True,
                          text=True)
    return Path(proc.stdout.strip()) if proc.returncode == 0 else None


def git_repos(root: Path, owns: list[str]) -> list[Path]:
    """The git work trees a run is checked in: the one `root` lies in or, when `root` is a folder
    of repositories (a workspace of repos and worktrees), every repository directly under it plus
    any repository an owned path lies in."""
    top = _toplevel(root)
    if top:
        return [top]
    return sorted({p.resolve() for p in root.iterdir() if (p / ".git").exists()} | _owned_in(root, owns))


def owned_repos(root: Path, owns: list[str]) -> list[Path]:
    """The repositories the owned paths lie in: the one `root` lies in, or in a folder of
    repositories each one an owned path lies in."""
    top = _toplevel(root)
    return [top] if top else sorted(_owned_in(root, owns))


def _common_dir(repo: Path) -> Path | None:
    """The repository a work tree belongs to: its worktrees share it."""
    proc = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=repo,
                          capture_output=True, text=True)
    return Path(proc.stdout.strip()).resolve() if proc.returncode == 0 else None


def _in_repo(root: Path, pattern: str) -> tuple[Path, str] | None:
    """An owned path as (its repository, its path in the work tree it lies in)."""
    base = root / pattern.split("*")[0]
    while not base.is_dir() and base != root:
        base = base.parent
    top = _toplevel(base)
    if not top:
        return None
    rel = os.path.relpath(root / pattern.removeprefix("./"), top.resolve())
    return _common_dir(top), rel + "/" if pattern.endswith("/") else rel


def _owned_in(root: Path, owns: list[str]) -> set[Path]:
    found = set()
    for pattern in owns:
        base = root / pattern.split("*")[0]
        while not base.is_dir():
            base = base.parent
        top = _toplevel(base) if base != root else None
        if top:
            found.add(top)
    return found


def upstream_paths(root: Path, repo: Path, before: str, after: str, owns: list[str]) -> list[str]:
    """The card's owned paths (relative to `root`) that the commits between two HEADs changed."""
    if not before or not after:
        return []
    proc = subprocess.run(["git", "diff", "--name-only", before, after], cwd=repo, capture_output=True, text=True)
    paths = [os.path.relpath(repo / p, root) for p in proc.stdout.splitlines()] if proc.returncode == 0 else []
    return [p for p in paths if any(owned(p, o) for o in owns)]


def repo_problems(root: Path, owns: list[str]) -> list[str]:
    """What in the repositories a card works in makes its run unsafe or stale: a merge, rebase or
    cherry-pick left half done, or a branch behind its upstream as of the last fetch."""
    problems = []
    root = root.resolve()
    for repo in owned_repos(root, owns):
        name = os.path.relpath(repo, root) if repo.resolve() != root else "the repository"
        proc = subprocess.run(["git", "rev-parse", "--git-dir"], cwd=repo, capture_output=True, text=True)
        git_dir = repo / proc.stdout.strip() if proc.returncode == 0 else None
        if git_dir and any((git_dir / m).exists() for m in ("MERGE_HEAD", "rebase-merge", "rebase-apply",
                                                            "CHERRY_PICK_HEAD")):
            problems.append(f"{name} is in the middle of a merge, rebase or cherry-pick: finish it before a card runs")
        behind = subprocess.run(["git", "rev-list", "--count", "HEAD..@{u}"], cwd=repo, capture_output=True,
                                text=True)
        if behind.returncode == 0 and behind.stdout.strip() not in ("", "0"):
            problems.append(f"{name} is {behind.stdout.strip()} commits behind its upstream (as of the last "
                            f"fetch): pull between cards, not while one runs")
    return problems


def heads_of(repos: list[Path]) -> dict[Path, str]:
    """The commit HEAD points at in each repository ("" when there is none yet)."""
    heads = {}
    for repo in repos:
        try:
            proc = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=repo,
                                  capture_output=True, text=True)
        except OSError:  # removed meanwhile
            heads[repo] = ""
            continue
        heads[repo] = proc.stdout.strip() if proc.returncode == 0 else ""
    return heads


def status_paths(repo: Path) -> list[Path]:
    """Every file git sees as changed or untracked in `repo`, renames by their new path."""
    raw = subprocess.run(["git", "status", "--porcelain", "-z", "-uall"], cwd=repo,
                         capture_output=True, check=True).stdout
    entries, paths, i = raw.split(b"\0"), [], 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if not entry:
            continue
        if entry[:1] in (b"R", b"C"):  # a rename or copy is followed by its source path
            i += 1
        paths.append(repo / entry[3:].decode())
    return paths


def worktree_tree(repo: Path) -> str | None:
    """The working tree of `repo` as a git tree object: tracked and untracked files, .gitignore
    respected. It is built in a throwaway copy of the index, so the real index, HEAD and the files
    stay as they are; git only gains objects. None when git cannot build it."""
    if not repo.is_dir():  # removed meanwhile
        return None
    found = subprocess.run(["git", "rev-parse", "--git-path", "index"], cwd=repo,
                           capture_output=True, text=True).stdout.strip()
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / "index"
        real = repo / found if found else None
        if real and real.is_file():  # its cached file stats spare hashing unchanged files
            shutil.copyfile(real, index)
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        proc = None
        for argv in (["git", "add", "-A"], ["git", "write-tree"]):
            try:
                proc = subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True)
            except OSError:  # removed meanwhile
                return None
            if proc.returncode != 0:
                return None
        return proc.stdout.strip() or None


def trees_of(root: Path, repos: list[Path]) -> str | None:
    """The working trees of `repos` for a card's frontmatter: the tree id when `root` lies in one
    repository, else `<repository>=<tree id>` for each, space-separated. None when there is no
    repository or git cannot build a tree."""
    workspace = _toplevel(root) is None
    pairs = []
    for repo in repos:
        tree = worktree_tree(repo)
        if tree is None:
            return None
        pairs.append(f"{os.path.relpath(repo, root)}={tree}" if workspace else tree)
    return " ".join(pairs) or None


def tree_pairs(value: str) -> dict[str, str]:
    """`trees_of`'s value as {repository relative to the root: tree id}, "." for the one repository."""
    return dict(p.split("=", 1) if "=" in p else (".", p) for p in value.split())


def changed_lines(root: Path, old: str, new: str, path: str) -> list[tuple[int, int]] | None:
    """The lines of `path` (relative to `root`) that differ between two of `trees_of`'s values, as
    (first, last) ranges on the new side; None when the trees cannot say (another repository, git
    cannot diff them)."""
    workspace = _toplevel(root) is None
    before, after = tree_pairs(old), tree_pairs(new)
    for repo, tree in after.items():
        prefix = "" if repo == "." or not workspace else repo.rstrip("/") + "/"
        if not path.startswith(prefix) or repo not in before:
            continue
        if before[repo] == tree:
            return []
        proc = subprocess.run(["git", "diff", "-U0", "--no-color", before[repo], tree, "--", path[len(prefix):]],
                              cwd=root / repo if workspace else root, capture_output=True, text=True)
        if proc.returncode != 0:
            return None
        return [(int(a), int(a) + (int(n) if n else 1) - 1)
                for a, n in re.findall(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", proc.stdout, re.M)]
    return None


# a git pathspec that leaves a path out (`':(exclude)x'`, `':!x'`, `':^x'`): naming the evidence
# this way keeps it out of the diff, so it does not count as reading it
EXCLUDED_PATHSPEC = re.compile(r"""['"]?:(?:\(exclude\)|!|\^)[^\s'"]*['"]?""")


def review_reading(root: Path, review_path: Path, meta: dict,
                   asked: list[tuple[str, str, float | None]]) -> dict:
    """How a review read the dev's claims, for the spec-first trial: `review_order` (`spec-first`,
    else `default`) and `result_first`. By default the review card gives the spec only inside the
    dev card, so any call that names it saw the Result; in a spec-first review, whether a call named
    the dev card or its evidence folder before the first call that wrote the review card (its own
    pass), plus `own_pass`, whether that section holds anything. `result_first` is left out when no
    call names the dev card or its evidence."""
    out = {"review_order": meta.get("review_order") or "default"}
    first = re.search(r"`([^`]+\.md)`", card.section(review_path.read_text(encoding="utf-8"), "## Read first"))
    if not first:
        return out
    dev = root / first.group(1)  # the review card names its dev card, as written
    names = {str(dev), str(rel(dev, root))}
    if out["review_order"] != "spec-first":
        if any(any(n in text for n in names) for _, text, _ in asked):
            out["result_first"] = True
        return out
    evidence = evidence_dir(dev)
    names |= {str(evidence), str(rel(evidence, root))}
    own = {str(review_path), str(rel(review_path, root))}
    opened = wrote = None
    for i, (tool, text, _) in enumerate(asked):
        writes = any(n in text for n in own) and not _only_reads(tool, text, own)
        # a call that writes the review card names the dev card in the text it writes, not in a read
        if opened is None and not writes and any(n in EXCLUDED_PATHSPEC.sub("", text) for n in names):
            opened = i
        if wrote is None and writes:
            wrote = i
    if opened is not None:
        out["result_first"] = wrote is None or opened <= wrote
    written = card.section(review_path.read_text(encoding="utf-8"), "## Own pass")
    out["own_pass"] = bool(re.sub(r"<!--.*?-->", "", written, flags=re.S).strip())
    return out


def finding_origins(root: Path, review_path: Path, found: dict) -> dict:
    """A later round's findings told apart: `fix` when its line changed since the round before
    (the fix brought it, or moved it), `missed` when it did not (it was there to be found then);
    counted as `from_fix` and `missed_earlier`. A first round, or a finding with no line, is left
    as it is."""
    meta = card.read(review_path)[0]
    old, new = meta.get("previous_tree"), meta.get("reviewed_tree")
    if not (old and new and found.get("findings")):
        return found
    counts = {"fix": 0, "missed": 0}
    for item in found["findings"]:
        if "line" not in item:
            continue
        ranges = changed_lines(root, str(old), str(new), item["path"])
        if ranges is None:
            continue
        item["origin"] = "fix" if any(a - 3 <= item["line"] <= b + 3 for a, b in ranges) else "missed"
        counts[item["origin"]] += 1
    return {**found, **({"from_fix": counts["fix"]} if counts["fix"] else {}),
            **({"missed_earlier": counts["missed"]} if counts["missed"] else {})}


def tree_changes(root: Path, old: str, new: str) -> list[str]:
    """The files that differ between two of `trees_of`'s values, relative to `root`."""
    if not old or not new or old == new:
        return []
    workspace = _toplevel(root) is None
    before, after = tree_pairs(old), tree_pairs(new)
    out = []
    for repo, tree in after.items():
        if before.get(repo) in (None, tree):
            continue
        cwd = root / repo if workspace else root
        proc = subprocess.run(["git", "diff", "--name-only", before[repo], tree], cwd=cwd,
                              capture_output=True, text=True)
        top = (root / repo) if workspace else (_toplevel(root) or root)
        out += [os.path.relpath(top / name, root) for name in proc.stdout.split("\n") if name]
    return sorted(out)


def snapshot(root: Path, repos: list[Path]) -> dict[str, str] | None:
    """A fingerprint of every file git sees as changed or untracked (content hash), and of every
    ignored file such as .env (size and mtime), in each repository, by path relative to `root`.
    Ignored directories (node_modules/, build output) are left out, listed only by name with a
    trailing `/`. None when there is no git repository to look at."""
    if not repos:
        return None
    result = {}
    for repo in repos:
        try:
            changed = status_paths(repo)
            ignored = subprocess.run(["git", "ls-files", "-z", "--others", "--ignored",
                                      "--exclude-standard", "--directory"], cwd=repo,
                                     capture_output=True, check=True).stdout
        except (subprocess.CalledProcessError, OSError):  # OSError: removed meanwhile
            continue
        for path in changed:
            try:
                result[os.path.relpath(path, root)] = _content_hash(path) if _present(path) else "-"
            except OSError:  # deleted while being read
                result[os.path.relpath(path, root)] = "-"
        for name in ignored.decode().split("\0"):
            if name.endswith("/"):
                result[os.path.relpath(repo / name, root) + "/"] = "dir"
            elif name:
                path = repo / name
                try:
                    stat = path.lstat()
                except OSError:
                    continue
                result[os.path.relpath(path, root)] = f"{stat.st_size}:{stat.st_mtime_ns}"
    return result


def owned(path: str, pattern: str) -> bool:
    pattern = pattern.removeprefix("./")
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return path == pattern or path.startswith(pattern + "/") or fnmatch(path, pattern)


def _kind(fingerprint: str) -> str:
    return "stat" if ":" in fingerprint else "gone" if fingerprint == "-" else "hash"


def _fingerprint_like(path: Path, like: str) -> str:
    """What `path` holds now, fingerprinted the way `like` was (content hash or size:mtime)."""
    if not _present(path):
        return "-"
    if _kind(like) == "stat":
        stat = path.lstat()
        return f"{stat.st_size}:{stat.st_mtime_ns}"
    return _content_hash(path)


def _present(path: Path) -> bool:
    return path.is_symlink() or path.is_file()


def _content_hash(path: Path) -> str:
    """A file's content hash; a symlink's is of where it points, as git stores it, so editing the
    file it points at (AGENTS.md → CLAUDE.md) does not change the link."""
    if path.is_symlink():
        return hashlib.sha1(b"symlink " + os.fsencode(os.readlink(path))).hexdigest()
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _agent_file(path: str) -> bool:
    """A roster role's agent file: `roster build` writes the Claude ones, and Codex Desktop turns
    them into its own when it opens the project. Tool setup, not the product."""
    return bool(re.match(r"^\.(claude|codex)/agents/roster-[\w-]+\.(md|toml)$", path))


def changed_outside(before: dict | None, after: dict | None, owns: list[str],
                    card_rel: str, root: Path | None = None, since: float | None = None) -> list[str] | None:
    if before is None or after is None:
        return None
    # what lies in a directory ignored when the run ended (packages installed, then ignored) is
    # left out like the directory itself
    dirs = [p for p in after if p.endswith("/")]
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)
               and not p.endswith("/") and not any(p.startswith(d) for d in dirs)}
    if root:
        # a file whose git status changed (it became ignored, or is no longer listed) while its
        # content did not, such as after an ignore rule was added mid-run, is not a change
        changed = {p for p in changed
                   if not (p in before and (p not in after or _kind(after[p]) != _kind(before[p]))
                           and _fingerprint_like(root / p, before[p]) == before[p])}
        # an owned path written absolute (a repository outside the project) is matched the way
        # the snapshot names it: relative to the project
        owns = [os.path.relpath(o, root) + ("/" if o.endswith("/") else "") if os.path.isabs(o) else o
                for o in owns]
        # a file that lay in a directory git ignored when the run began and was last written
        # before it, shown now because an ignore rule changed (a card fixed `.gitignore`), is
        # not a change either
        hidden = [d for d in before if d.endswith("/")]
        if since is not None and hidden:
            changed = {p for p in changed
                       if not (p not in before and any(p.startswith(d) for d in hidden)
                               and _present(root / p) and (root / p).lstat().st_mtime < since)}
    return sorted(p for p in changed
                  if p != card_rel and not p.startswith(".roster/") and not _agent_file(p)
                  and not any(owned(p, o) for o in owns))


def roster_listing(root: Path) -> set[str]:
    """The files under `.roster/runs/` (roster's own logs and prompts left out), by project path:
    taken before a worker starts, it shows what was deleted or moved during its run."""
    found = set()
    for folder, dirs, files in os.walk(root / ".roster" / "runs"):
        dirs[:] = [d for d in dirs if d not in ("logs", "prompts")]
        found.update(str(rel(Path(folder) / name, root)) for name in files)
    return found


def roster_allowed(root: Path, card_path: Path, role: str, owns: list[str]) -> list[str]:
    """What a worker may write under `.roster/runs/`: every worker its card; a dev or tester also
    its run's `evidence/<card id>/` (given without the lead listing it) and what its owns lists
    there; the lead the cards of its run and what its own owns lists."""
    allowed = [str(rel(card_path, root))]
    if role in PLANNED_ROLES:
        allowed += [f"{rel(evidence_dir(card_path), root)}/", *owns]
    if role == "lead":
        allowed += [f"{rel(card_path.parent, root)}/", *owns]
    return allowed


def roster_writes(root: Path, card_path: Path, role: str, owns: list[str],
                  asked: list[tuple[str, str, float | None]], since: float,
                  before: set[str] | None = None) -> list[str]:
    """Files under `.roster/runs/` the worker's own calls wrote, deleted or moved and its role may
    not (`roster_allowed`): a file written since `since`, one at a path that was not there when it
    started (`before`; a move keeps the old time), and one gone since then, given as `<path>
    (deleted)`. roster's own logs and prompts are left out, and a change another card or the main
    session made is not this worker's unless its calls name the file (or, for a file deleted or
    moved, a folder it lies in)."""
    allowed = roster_allowed(root, card_path, role, owns)
    found = []
    for folder, dirs, files in os.walk(root / ".roster" / "runs"):
        dirs[:] = [d for d in dirs if d not in ("logs", "prompts")]
        for name in files:
            path = Path(folder) / name
            try:
                written = path.lstat().st_mtime >= since
            except OSError:
                continue
            where = str(rel(path, root))
            moved_in = before is not None and where not in before
            if not (written or moved_in) or any(owned(where, a) for a in allowed):
                continue
            if (written and by_worker(root, where, [], [], asked)) or (moved_in and _names_tree(root, where, asked)):
                found.append(where)
    if before is not None:
        gone = before - roster_listing(root)
        found += [f"{where} (deleted)" for where in sorted(gone)
                  if not any(owned(where, a) for a in allowed) and _names_tree(root, where, asked)]
    return sorted(found)


def _names_tree(root: Path, where: str, asked: list[tuple[str, str, float | None]]) -> bool:
    """Whether a call that does more than read names `where` (a path under `.roster/runs/`) or a
    folder it lies in, from its run's folder down, as a whole path (`rm -r <run>/evidence/X`, `mv
    <run>/cards/X.md ...`): how a file deleted or moved is named; when it happened is unknown."""
    parts = Path(where).parts
    names = {str(Path(*parts[:i])) for i in range(4, len(parts) + 1)}  # .roster/runs/<run> and below
    names |= {str(root / n) for n in names}
    whole = re.compile(r"(?:^|(?<=[\s'\"=(:]))(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
                       + r")/?(?=$|[\s'\";&|)*,}\]])")
    return any(whole.search(text) and not _only_reads(tool, text, names) for tool, text, _ in asked)


def evidence_dir(card_path: Path) -> Path:
    """A card's evidence folder: `<run>/evidence/<card id>/`."""
    return card_path.parent.parent / "evidence" / card_path.stem


def tool_inputs(text: str) -> list[tuple[str, str, float | None]]:
    """What a claude worker asked its tools for in `text`, without what they answered (a tool's
    output may list files that someone else changed): (tool, what it acts on, when it was asked)
    per call — the command for Bash, the path of the file for a tool that edits one (not the text
    it writes: a review may name a file it only looked at), else the input as JSON."""
    calls = []
    for event in _events(text):
        if event.get("type") != "assistant":
            continue
        try:
            when = dt.datetime.fromisoformat(str(event.get("timestamp")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            when = None
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                given = block.get("input") or {}
                target = given.get("command") if block.get("name") == "Bash" else (
                    given.get("file_path") or given.get("notebook_path"))
                calls.append((block.get("name") or "", target if isinstance(target, str)
                              else json.dumps(given, ensure_ascii=False), when))
    return calls


def codex_calls(text: str) -> list[tuple[str, str, float | None]]:
    """What a codex worker ran in `text`, without what came back: the command of each command it
    ran, and the paths of each file change."""
    calls = []
    for event in _events(text):
        item = event.get("item") or {}
        if event.get("type") != "item.started" or not isinstance(item, dict):
            continue
        if item.get("type") == "command_execution" and isinstance(item.get("command"), str):
            calls.append(("shell", item["command"], None))
        elif item.get("type") == "file_change":
            calls.append(("apply_patch", json.dumps(item.get("changes"), ensure_ascii=False), None))
    return calls


def _agy_result(event: dict) -> dict:
    """agy's final event as one flat object: stream-json nests it under `result`, the older json
    mode printed it bare."""
    inner = event.get("result")
    return inner if event.get("event") == "result" and isinstance(inner, dict) else event


AGY_TARGETS = ("CommandLine", "TargetFile", "AbsolutePath", "Path", "FilePath", "File", "SearchPath",
               "DirectoryPath")


def agy_calls(text: str) -> list[tuple[str, str, float | None]]:
    """What an agy worker asked its tools for in `text` (its stream-json steps), without what came
    back: the command for run_command, the path for a tool that reads or writes a file, else the
    parameters as JSON."""
    calls, seen = [], set()
    for event in _events(text):
        step = event.get("step_update") if event.get("event") == "step_update" else None
        if not isinstance(step, dict) or step.get("step_type") != "tool":
            continue
        key = (step.get("conversation_id"), step.get("step_index"))
        info = step.get("tool_info") or {}
        if key in seen or not isinstance(info, dict):
            continue
        seen.add(key)
        given = info.get("parameters") or {}
        target = next((given[k] for k in AGY_TARGETS if isinstance(given.get(k), str)), None)
        calls.append((step.get("tool_name") or info.get("name") or "",
                      target if target is not None else json.dumps(given, ensure_ascii=False), None))
    return calls


def log_lines(text: str) -> list[tuple[str, str, float | None]]:
    """An engine's log read as calls of an unknown tool, one per line: every mention counts."""
    return [("", line, None) for line in text.splitlines()]


# a git command whose subcommand changes history: `git [-C dir] [-c k=v] [--opt] commit`, or the
# same as a list of arguments in a script (`['git', 'commit', ...]`); `git merge-base` only reads
_HISTORY_SUBCOMMANDS = r"(?:commit|reset|rebase|merge|cherry-pick|checkout|switch|pull|am|revert)(?![\w-])"
GIT_HISTORY = re.compile(r"\bgit(?:\s+(?:-[Cc]\s+\S+|-\S+))*\s+" + _HISTORY_SUBCOMMANDS
                         + r"|['\"]git['\"]\s*,\s*['\"]" + _HISTORY_SUBCOMMANDS)


def _inside(path: Path, repo: Path) -> bool:
    return not os.path.relpath(path, repo).startswith("..")


REMOVAL = re.compile(r"\b(rm|rmdir|worktree)\b")


def removed_by_worker(root: Path, repo: Path, asked: list[tuple[str, str, float | None]]) -> bool:
    """Whether the worker may have removed `repo`: one of its tool calls removes files or
    worktrees and names the repository."""
    names = (os.path.relpath(repo, root), str(repo))
    return any(REMOVAL.search(text) and any(n in text for n in names) for _, text, _ in asked)


def moved_by_worker(root: Path, repo: Path, asked: list[tuple[str, str, float | None]],
                    named: bool = True) -> bool:
    """Whether the worker may have moved HEAD in `repo`: one of its tool calls runs a git command
    that changes history and, with `named` (a repository it owns no path in), names the repository."""
    names = (os.path.relpath(repo, root), str(repo))
    for _, text, _ in asked:
        count = _history_count(text)
        if not count:
            continue
        # every such command runs in a folder its `cd` and `-C` tell: it moves the repository it runs in
        dirs = _history_dirs(text)
        if len(dirs) == count and None not in dirs:
            if any(_inside(d, repo) for d in dirs):
                return True
        elif not named or any(n in text for n in names):
            return True
    return False


def _changes_history(text: str) -> bool:
    return _history_count(text) > 0


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w-]*)\1")
SHELLS = re.compile(r"^\s*(?:\S*/)?(?:ba|z|da)?sh\b")


def _without_heredocs(text: str) -> str:
    """`text` with the bodies of its heredocs left out: what `cat > card.md <<'EOF'` writes is a
    file's text, not commands. A heredoc fed to a shell (`bash <<EOF`) is commands and stays."""
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        marks = [m.group(2) for m in HEREDOC.finditer(line)]
        if not marks or SHELLS.match(line):
            continue
        for mark in marks:  # each body ends at its own marker line (`<<-` allows leading tabs)
            while i < len(lines) and lines[i].lstrip("\t") != mark:
                i += 1
            i += 1
    return "\n".join(out)


def _history_count(text: str) -> int:
    """How many git commands in `text` move HEAD. `checkout` and `reset` with paths after `--` only
    restore files (`git checkout -- a.txt`, `git checkout HEAD -- a.txt`, `git reset -- a.txt`)."""
    text = _without_heredocs(text)
    count = 0
    for match in GIT_HISTORY.finditer(text):
        rest = re.split(r"[;&|\n]", text[match.end():], maxsplit=1)[0]
        if match.group(0).rstrip().endswith(("checkout", "reset")) and re.search(r"(^|\s)--(\s|$)", rest):
            continue
        # `git checkout` with only options (`-q`, a redirect) names no branch or commit: it prints
        # where HEAD is and moves nothing; `git checkout -` is the previous branch
        if match.group(0).rstrip().endswith("checkout") and not any(
                word == "-" or not (word.startswith("-") or ">" in word or "<" in word) for word in rest.split()):
            continue
        count += 1
    return count


def _history_dirs(text: str) -> list[Path | None]:
    """The folder each git command in `text` that moves HEAD runs in, from the `cd` before it and its
    `-C`: None when no absolute path tells (the tool's own working folder is not known here)."""
    cwd, dirs = None, []
    for words in _shell_commands(_without_heredocs(text)):
        if words[0] == "cd":
            cwd = _join(cwd, words[1]) if len(words) > 1 else None
        elif words[0] == "git" and _changes_history(" ".join(words)):
            where = cwd
            for flag, value in zip(words, words[1:]):
                if flag == "-C":
                    where = _join(where, value)
            dirs.append(where)
    return dirs


def _join(base: Path | None, path: str) -> Path | None:
    path = os.path.expanduser(path)
    if os.path.isabs(path):
        return Path(os.path.normpath(path))
    return Path(os.path.normpath(base / path)) if base else None


READ_TOOLS = ("Read", "Grep", "Glob", "LS", "NotebookRead",
              # agy's
              "view_file", "read_file", "list_dir", "grep_search", "find_by_name", "read_url_content", "search_web",
              "read_resource", "command_status")
READ_COMMANDS = {"cat", "head", "tail", "less", "grep", "rg", "egrep", "fgrep", "ls", "stat", "wc",
                 "file", "diff", "cmp", "sort", "uniq", "cut", "awk", "sed", "find", "echo", "printf",
                 "md5", "md5sum", "shasum", "sha1sum", "sha256sum", "jq", "tree", "realpath", "test",
                 "cd"}
READ_GIT = {"diff", "log", "show", "status", "blame", "ls-files", "rev-parse", "cat-file", "grep",
            "shortlog", "describe", "hash-object", "ls-tree", "rev-list", "merge-base", "show-ref",
            "for-each-ref", "diff-tree", "diff-files", "diff-index", "name-rev"}


SHELL_SEPARATORS = {"|", "||", "&&", ";", "&", "(", ")", ";;", "|&"}


def _shell_commands(text: str) -> list[list[str]]:
    """The simple commands of a shell script, as words with quotes resolved: split at pipes, `&&`,
    `;` and newlines, but not at those characters inside quotes. A line shell syntax cannot read
    (a heredoc's prose) stays one opaque command."""
    commands = []
    for line in text.split("\n"):
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            tokens = list(lexer)
        except ValueError:
            commands.append([line])
            continue
        words = []
        for token in tokens:
            if token in SHELL_SEPARATORS:
                if words:
                    commands.append(words)
                words = []
            else:
                words.append(token)
        if words:
            commands.append(words)
    return commands


def _command_reads(words: list[str]) -> bool:
    """Whether one simple shell command only reads: a known reading command, without a redirect
    into a file or an in-place flag."""
    for i, word in enumerate(words):  # `> file` writes; `2>&1` and `> /dev/null` do not
        if ">" in word and word.strip("0123456789") in (">", ">>", ">|", "&>", "&>>"):
            target = words[i + 1] if i + 1 < len(words) else ""
            if target != "/dev/null":
                return False
    words = [w for w in words if not (">" in w or w == "/dev/null" or w.isdigit())]
    while words and re.match(r"^[A-Za-z_]\w*=", words[0]):  # VAR=value before the command
        words = words[1:]
    if not words:
        return True
    cmd, args = os.path.basename(words[0]), words[1:]
    if cmd == "git":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in ("-C", "-c") else 1
        return i < len(args) and args[i] in READ_GIT
    if cmd in ("sed", "perl", "awk") and any(a.startswith("-i") or a == "inplace" for a in args):
        return False
    if cmd == "find" and any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for a in args):
        return False
    return cmd in READ_COMMANDS


def _segment_reads(segment: str) -> bool:
    """Whether every simple command in a piece of shell only reads."""
    return all(_command_reads(words) for words in _shell_commands(segment))


def _only_reads(tool: str, text: str, names: set[str]) -> bool:
    """Whether a call that names one of `names` only reads it: a reading tool, or a shell command
    each of whose parts that names it only reads."""
    if tool in READ_TOOLS:
        return True
    if tool not in ("Bash", "shell", "run_command"):
        return False
    if tool == "shell":  # codex runs each command as `/bin/zsh -lc '<command>'`
        text = _unwrapped(text)
    # a script fed to an interpreter through a heredoc (`python3 - <<'EOF'`) is code, not shell: it
    # writes the file when a line of it writes and names the file or a variable holding its path
    # (`p='<file>'` … `open(p, 'w')`); its `>` and `<` are comparisons, not redirects
    if any(_script_writes(m.group("body"), names) for m in SCRIPT_HEREDOC.finditer(text)):
        return False
    text = SCRIPT_HEREDOC.sub(lambda m: f"{m.group('head')}\n{m.group('end')}", text)
    if not WRITES.search(text):
        return True
    return all(_command_reads(words) for words in _shell_commands(text)
               if any(n in " ".join(words) for n in names))


def _script_writes(body: str, names: set[str]) -> bool:
    """Whether a script's lines write one of `names`, named outright or through a variable that holds it."""
    held = {m.group(1) for m in PATH_VARIABLE.finditer(body) if any(n in m.group(0) for n in names)}
    return any(SCRIPT_WRITES.search(line) and (any(n in line for n in names)
                                               or any(re.search(rf"\b{re.escape(v)}\b", line) for v in held))
               for line in body.splitlines())


PATH_VARIABLE = re.compile(r"(?m)^\s*(\w+)\s*=\s*(?:Path\(\s*)?[rbfu]?['\"][^'\"\n]*['\"]\s*\)?\s*;?\s*$")
SCRIPT_WRITES = re.compile(r"write_text|write_bytes|\.write\(|open\([^)\n]*['\"][wax+]|\bos\.(?:replace|rename|remove|unlink)\b|"
                           r"shutil\.(?:copy\w*|move)|\.unlink\(|\.rename\(|\.touch\(|writeFile")
# a heredoc fed to a shell holds commands, which `_shell_commands` reads; to another interpreter, code
SCRIPT_HEREDOC = re.compile(r"(?m)^(?P<head>[^\n]*\b(?:python3?|node|ruby|perl)\b[^\n]*<<-?\s*(['\"]?)"
                            r"(?P<end>[A-Za-z_][\w-]*)\2[^\n]*)\n(?P<body>.*?)^\s*(?P=end)\s*$", re.S)


WRITES = re.compile(r">|\b(tee|touch|mv|cp|rm|ln|install|truncate|dd|patch|unlink|rename|chmod)\b|"
                    r"(^|\s)-i\S*|--write|(^|\s)-w\b|--fix|\bfmt\b|\bformat\b|black|prettier|"
                    r"write_text|write_bytes|\.write\(|open\([^)]*['\"][wax+]")


def _unwrapped(command: str) -> str:
    """The command inside a shell's `-c`/`-lc` argument, as codex logs it; else the command. The
    argument may span lines, so the wrapper is matched on its start, not parsed from the first line."""
    if SHELL_WRAP.match(command):
        try:
            words = shlex.split(command)
        except ValueError:
            return command
        if len(words) >= 3:
            return words[2]
    return command


SHELL_WRAP = re.compile(r"\s*(?:\S*/)?(?:zsh|bash|sh)\s+-l?c\s")


def _names(text: str, names: set[str]) -> bool:
    """Whether `text` names one of `names` as a whole path: `.env` is not named by `.env.example`."""
    return any(re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w.-])", text) for n in names)


def by_worker(root: Path, path: str, repos: list[Path], own_repos: list[Path],
              asked: list[tuple[str, str, float | None]],
              shared: list[str] = ()) -> bool:
    """Whether a file changed outside owns is the worker's doing: it lies in a repository the card
    owns paths in (outside the project's `shared` paths), or what the worker asked for names it.
    In a folder of repositories other tickets and sessions work beside the card, and in `shared`
    paths (task notes every ticket writes to) beside it too, so a change there that the worker
    never named is theirs."""
    full = root / path

    def inside(repo: Path) -> bool:
        return not os.path.relpath(full, repo).startswith("..")

    if any(inside(repo) for repo in own_repos) and not any(owned(path, s) for s in shared):
        return True
    names = {path, str(full)} | {os.path.relpath(full, repo) for repo in repos if inside(repo)}
    try:
        changed_at = full.stat().st_mtime
    except OSError:  # deleted: when is unknown
        changed_at = None
    # a call made after the file's last change cannot have made it
    return any(_names(text, names) and not _only_reads(tool, text, names)
               and (when is None or changed_at is None or when <= changed_at + 1)
               for tool, text, when in asked)


def claimed_by(root: Path, entry: dict, path: str, repos: list[Path]) -> bool:
    """Whether the worker of a card that ran alongside asked its tools to change `path` in its latest
    run, read from its engine's stream (claude, codex `--json`, agy stream-json); a log of another
    engine, or from before its stream was kept, claims nothing."""
    card_path = root / entry["card"]
    log = run_paths(root, card_path, card_path.stem).log
    if not log.is_file():
        return False
    last = re.split(r"(?m)^(?=# roster run )", log.read_text(encoding="utf-8", errors="replace"))[-1]
    engine = re.search(r"^# roster run \S+ \S+ · (\w+)/", last, re.M)
    calls = {"claude": tool_inputs, "codex": codex_calls, "agy": agy_calls}.get(engine.group(1) if engine else "")
    return bool(calls and by_worker(root, path, repos, [], calls(last)))


def _events(text: str):
    for line in text.splitlines():
        if line.startswith("{"):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                yield event


def read_output(engine: str, text: str, last_message: Path) -> Output:
    """The worker's last message, cost, tokens and model, from each engine's own output format.
    Costs and tokens add up over every process in `text` (fallback hops, earlier runs); the reply
    is the last one."""
    out = Output()
    sessions: dict[str, dict] = {}  # claude: the last result of each session
    said: dict[tuple, str] = {}  # agy: the text of each message, by (conversation, step)

    def add(**tokens):
        for key, value in tokens.items():
            if value:
                out.tokens[key] = out.tokens.get(key, 0) + value

    for event in _events(text):
        kind = event.get("type")
        if engine == "claude":
            if kind == "system" and event.get("subtype") == "init":
                out.model_seen = event.get("model")
            elif kind == "rate_limit_event":
                quota.claude_windows(event, out.windows)
            elif kind == "result":
                # a session that is woken again (a background job ended) reports a second
                # result whose cost and usage include the first
                out.reply = event.get("result") or ""
                sessions[event.get("session_id") or f"#{len(sessions)}"] = event
        elif engine == "codex" and kind == "thread.started":
            out.model_seen = quota.codex_windows(event.get("thread_id"), out.windows) or out.model_seen
        elif engine == "codex" and kind == "turn.completed" and isinstance(event.get("usage"), dict):
            u = event["usage"]
            add(input=u.get("input_tokens"), output=u.get("output_tokens"),
                cache_read=u.get("cached_input_tokens"))
        elif engine == "agy" and event.get("event") == "init":
            out.model_seen = (event.get("init") or {}).get("model") or out.model_seen
        elif engine == "agy" and (step := event.get("step_update") or {}).get("step_type") == "agent_response":
            key = (step.get("conversation_id"), step.get("step_index"))
            said[key] = said.pop(key, "") + (step.get("text_delta") or "")  # popped: the last said stays last
        elif engine == "agy" and "response" in (event := _agy_result(event)) and "usage" in event:
            # `response` joins every message of the session (progress notes too); the reply is the last
            last = [text for (conversation, _), text in said.items() if conversation == event.get("conversation_id")]
            out.reply = (last[-1] if last and last[-1].strip() else event.get("response")) or out.reply
            said.clear()
            u = event.get("usage") or {}
            add(input=u.get("input_tokens"), output=(u.get("output_tokens") or 0) + (u.get("thinking_tokens") or 0),
                cache_read=u.get("cache_read_tokens"))
        elif engine == "pi" and kind == "message_end":
            message = event.get("message") or {}
            if message.get("role") != "assistant":
                continue
            text_blocks = [b.get("text", "") for b in message.get("content", []) if b.get("type") == "text"]
            out.reply = "".join(text_blocks) or out.reply
            out.model_seen = message.get("model") or out.model_seen
            u = message.get("usage") or {}
            add(input=u.get("input"), output=u.get("output"), cache_read=u.get("cacheRead"),
                cache_write=u.get("cacheWrite"))
            if (u.get("cost") or {}).get("total") is not None:
                out.cost_usd = (out.cost_usd or 0) + u["cost"]["total"]
    for event in sessions.values():
        # Claude Code prices a model it does not know (one reached through OpenRouter, say) at a guess
        # and says so: costBasis "unknown". Such a run has no cost; `prices` can estimate one.
        guessed = any((m or {}).get("costBasis") == "unknown" for m in (event.get("modelUsage") or {}).values())
        if event.get("total_cost_usd") is not None and not guessed:
            out.cost_usd = (out.cost_usd or 0) + event["total_cost_usd"]
        u = event.get("usage") or {}
        add(input=u.get("input_tokens"), output=u.get("output_tokens"),
            cache_read=u.get("cache_read_input_tokens"), cache_write=u.get("cache_creation_input_tokens"))
    if engine == "codex" and last_message.is_file():
        out.reply = last_message.read_text(encoding="utf-8")
    return out


MODEL_GONE = re.compile(r"unrecognized_model|model_not_found|unknown model|issue with the selected model|"
                        r"model\W[^\n]{0,60}(not found|does not exist|not available|unavailable|"
                        r"not supported|no access)", re.I)
RATE_LIMIT = re.compile(r"rate.?limit|usage limit|quota|too many requests|\b429\b|\b402\b|"
                        r"payment required|insufficient (credits|funds|balance)|credit balance is too low|"
                        r"deactivated_workspace", re.I)
LOGIN = re.compile(r"failed to authenticate|oauth (session|token)[^\n]{0,40}expired|not logged in|"
                   r"please run /login|invalid (api key|x-api-key)|unauthorized|"
                   r"not eligible for antigravity|verification required|verify your account",
                   re.I)  # agy on an account Google will not serve, or asks to verify first
# reasons a model could not work at all; refusal is not one (another seat may answer differently)
ENGINE_STOPS = ("model unavailable", "login failed", "rate limit or quota", "api error", "offline", "cut off")
# this machine cannot reach the API at all: every model is out of reach alike, so no fallback
OFFLINE = re.compile(r"can't reach the api server|check your internet|\bENOTFOUND\b|\bEAI_AGAIN\b|getaddrinfo|"
                     r"network is unreachable|no route to host|failed to lookup address|dns error", re.I)
API_ERROR = re.compile(r"api error|internal server error|overloaded|at capacity|service unavailable|bad gateway|"
                       r"\b5\d\d\b|connection (error|refused|reset)", re.I)
REFUSAL = re.compile(r"^\s*(i('m| am) (sorry|not able|unable)|i can(no|')t (help|assist|do|comply|"
                     r"provide|continue)|i won'?t (help|assist|do|provide)|sorry, (but )?i can)", re.I)


def budget_reached(segment: str) -> bool:
    return any(e.get("subtype") == "error_max_budget_usd" for e in _events(segment))


def turn_cap_reached(segment: str) -> bool:
    return any(e.get("subtype") == "error_max_turns" for e in _events(segment))


def failure_reason(segment: str, reply: str) -> str | None:
    """Why a worker that left its card unfinished could not work, when it is a reason another
    model might not have: model unavailable, login failed, rate limit or quota, API error, refusal, a
    session cut off before its result, or no network
    (offline: no fallback, every model needs the same network). None when
    nothing says so (then the card simply failed and no fallback runs)."""
    errors, agy_failed = [], False
    for event in map(_agy_result, _events(segment)):
        agy_failed = agy_failed or event.get("status") == "ERROR"
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        status, error = event.get("api_error_status"), event.get("error")
        if "refusal" in (event.get("stop_reason"), message.get("stop_reason"), message.get("stopReason")):
            return "refusal"
        if error == "model_not_found" or status == 404:
            return "model unavailable"
        if error == "authentication_failed" or status == 401:
            return "login failed"
        if error in ("rate_limit", "billing_error") or status in (402, 429):
            return "rate limit or quota"
        if event.get("is_error") or (isinstance(status, int) and status >= 500):
            errors.append(str(event.get("result") or error or status))
        for text in (error.get("message") if isinstance(error, dict) else None,
                     error if isinstance(error, str) and event.get("status") == "ERROR" else None,  # agy
                     event.get("message") if isinstance(event.get("message"), str) else None,
                     message.get("errorMessage"), event.get("errorMessage")):
            if text:
                errors.append(str(text))
    errors += [ln for ln in segment.splitlines() if ln.strip() and not ln.startswith(("{", "# "))]
    text = "\n".join(errors)
    if OFFLINE.search(text):
        return "offline"
    if MODEL_GONE.search(text):
        return "model unavailable"
    if LOGIN.search(text):
        return "login failed"
    if RATE_LIMIT.search(text):
        return "rate limit or quota"
    if errors and API_ERROR.search(text):
        return "api error"
    if agy_failed:  # agy ended its turn on an error of its own service (e.g. NOT_FOUND mid-session), not the card's
        return "api error"
    if REFUSAL.search(reply) and check_reply(reply, "") == "reply malformed":
        return "refusal"
    # a claude session that started but never gave its result line ended mid-turn (the CLI or its
    # connection died, exit code 0 or not): nothing the card did, like an API error
    events = list(_events(segment))
    if any(e.get("type") == "system" and e.get("subtype") == "init" for e in events) \
            and not any(e.get("type") == "result" for e in events):
        return "cut off"
    if any(e.get("event") == "init" for e in events) and not any(e.get("event") == "result" for e in events):
        return "cut off"  # agy's stream, the same way
    if any(e.get("type") == "thread.started" for e in events) \
            and not any(e.get("type") in ("turn.completed", "turn.failed") for e in events):
        return "cut off"  # codex's
    return None


REPLY_LINES = ("STATUS:", "FILES:", "OPEN:")


def check_reply(text: str, status: str) -> str:
    """Report whether the reply is the agreed three lines; the card stays the result."""
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if len(lines) != 3 or any(not ln.startswith(p) for ln, p in zip(lines, REPLY_LINES)):
        return "reply malformed"
    said = re.match(r"STATUS:\s*(\w+)", lines[0])
    if not said or said.group(1) != status:
        return f"reply says {said.group(1) if said else '?'}, card says {status}"
    return "reply ok"


def duration(seconds: float) -> str:
    minutes, secs = divmod(int(round(seconds)), 60)
    return f"{minutes}m{secs:02d}s" if minutes else f"{secs}s"
