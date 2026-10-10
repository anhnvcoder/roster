"""`roster run`: one role, one card, one process.

Everything that can be decided without a model is decided here: which command runs, where the
log goes, how many attempts a card has left, and afterwards whether the card was updated and
whether the worker stayed inside `owns`. The worker's own reply is checked but never trusted;
the card is the result.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

from . import card, config, engines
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

    @property
    def exhausted(self) -> bool:
        return attempts_of(self.meta) >= MAX_ATTEMPTS and self.meta.get("status") != "done"


@dataclass
class Outcome:
    job: Job
    status: str
    exit_code: int
    reply: str
    owns: str
    seconds: float
    cost: str

    def line(self) -> str:
        j = self.job
        parts = [f"{j.card_id} {j.role} {j.resolved.label} → {self.status}"]
        if self.exit_code:
            parts.append(f"exit {self.exit_code}")
        parts += [self.reply, self.owns, duration(self.seconds), self.cost, str(rel(j.paths.log, j.root))]
        return " · ".join(parts)


def prepare(cfg: Config, role: str, card_path: Path, override: dict | None = None) -> Job:
    card_path = card_path.resolve()
    meta, _ = card.read(card_path)
    if meta.get("role") != role:
        raise ConfigError(f"{card_path.name} is a '{meta.get('role')}' card, not '{role}'")
    card_id = str(meta.get("id") or card_path.stem)
    r = config.resolve(cfg.data, role, override)
    root = cfg.project_root
    paths = run_paths(root, card_path, card_id)
    prompt = compose_prompt(role)
    cmd = engines.build(r, project=root, card=rel(card_path, root), prompt=prompt,
                        prompt_file=rel(paths.prompt_file, root),
                        last_message=rel(paths.last_message, root))
    return Job(role, card_path, card_id, meta, root, r, paths, prompt, cmd)


def show(job: Job, out=print) -> None:
    r = job.resolved
    out(f"# {job.card_id} {job.role} → {r.label} (profile {r.profile}) · log {rel(job.paths.log, job.root)}")
    out(engines.render(job.cmd))
    for name in engines.missing_keys(job.cmd):
        out(f"# warning: ${name} is not set")
    if job.exhausted:
        out(f"# warning: {job.card_id} has used its {MAX_ATTEMPTS - 1} fix rounds; a real run will refuse")
    if r.engine == "http":
        out("# note: engine http has no tools, so `run` only dry-runs it; use `roster ask`")


def run(cfg: Config, role: str, card_path: Path, override: dict | None = None,
        dry_run: bool = False, out=print) -> int:
    job = prepare(cfg, role, card_path, override)
    if dry_run:
        show(job, out)
        return 0
    if job.exhausted:
        out(f"{job.card_id} {role} → refused: attempts {job.meta.get('attempts')}, the "
            f"{MAX_ATTEMPTS - 1} fix rounds are used up; decide what happens to this card")
        return 3
    outcome = execute(job)
    out(outcome.line())
    return 0 if outcome.status == "done" else 1


def execute(job: Job) -> Outcome:
    """Run the worker, then check the card and `owns`. Every pre-check happens before the card
    is touched, so a refused run leaves it exactly as it was."""
    owns = job.meta.get("owns")
    if job.resolved.engine == "http":
        raise ConfigError("engine http has no tools, so it cannot work a card; use `roster ask`")
    if not isinstance(owns, list):
        raise card.CardError(f"{job.card_path.name} has no `owns` list (an empty one means: "
                             f"only the card itself)")
    env = engines.child_env(job.cmd)
    if not shutil.which(job.cmd.argv[0], path=env.get("PATH")):
        raise ConfigError(f"'{job.cmd.argv[0]}' is not on PATH")

    paths, root = job.paths, job.root
    paths.prompt_file.parent.mkdir(parents=True, exist_ok=True)
    paths.prompt_file.write_text(job.prompt, encoding="utf-8")
    paths.log.parent.mkdir(parents=True, exist_ok=True)
    paths.last_message.unlink(missing_ok=True)
    card.set_fields(job.card_path, {"status": "doing", "attempts": attempts_of(job.meta) + 1,
                                    "updated": card.now_utc()})
    before = snapshot(root)
    started = time.monotonic()
    with open(paths.log, "w", encoding="utf-8") as log:
        log.write(f"# roster run {job.role} {rel(job.card_path, root)} · {job.resolved.label} "
                  f"(profile {job.resolved.profile}) · {card.now_utc()}\n"
                  f"# {engines.render(job.cmd)}\n\n")
        log.flush()
        proc = subprocess.run(job.cmd.argv, cwd=root, env=env, input=job.cmd.stdin, text=True,
                              stdout=log, stderr=subprocess.STDOUT,
                              stdin=None if job.cmd.stdin is not None else subprocess.DEVNULL)
    seconds = time.monotonic() - started
    after = snapshot(root)

    meta, _ = card.read(job.card_path)
    status = meta.get("status")
    if status not in ("done", "blocked", "failed"):
        card.add_blocker(job.card_path, f"roster: the worker exited (code {proc.returncode}) "
                                        f"without updating this card")
        status = "failed"
    outside = changed_outside(before, after, owns, str(rel(job.card_path, root)))
    if outside is None:
        owns_note = "owns unchecked (not a git repo)"
    elif outside:
        card.add_blocker(job.card_path, f"roster: changed outside owns: {', '.join(outside)}")
        status = "failed"
        owns_note = f"OUTSIDE owns: {', '.join(outside)}"
    else:
        owns_note = "owns ok"
    # a model does not know the time; the card gets the real one
    card.set_fields(job.card_path, {"status": status, "updated": card.now_utc()})

    reply, cost = read_output(job.resolved.engine, paths.log, paths.last_message)
    return Outcome(job, status, proc.returncode, check_reply(reply, status), owns_note, seconds, cost)


def snapshot(root: Path) -> dict[str, str] | None:
    """Content hash of every file git sees as changed or untracked, by path relative to `root`.
    None outside a git work tree."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True,
                             text=True, check=True).stdout.strip()
        raw = subprocess.run(["git", "status", "--porcelain", "-z", "-uall"], cwd=root,
                             capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    entries = raw.split(b"\0")
    files, i = [], 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if not entry:
            continue
        files.append(entry[3:].decode())
        if entry[:1] in (b"R", b"C"):  # a rename or copy is followed by its source path
            i += 1
    result = {}
    for name in files:
        path = Path(top) / name
        key = os.path.relpath(path, root)
        result[key] = hashlib.sha1(path.read_bytes()).hexdigest() if path.is_file() else "-"
    return result


def owned(path: str, pattern: str) -> bool:
    pattern = pattern.removeprefix("./")
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return path == pattern or path.startswith(pattern + "/") or fnmatch(path, pattern)


def changed_outside(before: dict | None, after: dict | None, owns: list[str],
                    card_rel: str) -> list[str] | None:
    if before is None or after is None:
        return None
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    return sorted(p for p in changed
                  if p != card_rel and not p.startswith(".roster/") and not any(owned(p, o) for o in owns))


def _json_lines(path: Path):
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("{"):
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def read_output(engine: str, log: Path, last_message: Path) -> tuple[str, str]:
    """The worker's last message and what the run cost, from each engine's own output format."""
    reply, cost = "", "?"
    if engine == "claude":
        for event in _json_lines(log):
            if event.get("type") == "result":
                reply = event.get("result") or ""
                if event.get("total_cost_usd") is not None:
                    cost = f"${event['total_cost_usd']:.2f}"
    elif engine == "codex":
        if last_message.is_file():
            reply = last_message.read_text(encoding="utf-8")
        tokens = sum(e["usage"].get("input_tokens", 0) + e["usage"].get("output_tokens", 0)
                     for e in _json_lines(log)
                     if e.get("type") == "turn.completed" and isinstance(e.get("usage"), dict))
        cost = f"{tokens} tokens" if tokens else "?"
    elif engine == "pi":
        total = None
        for event in _json_lines(log):
            message = event.get("message") or {}
            if event.get("type") == "message_end" and message.get("role") == "assistant":
                text = [b.get("text", "") for b in message.get("content", []) if b.get("type") == "text"]
                reply = "".join(text) or reply
                spent = (message.get("usage") or {}).get("cost", {}).get("total")
                if spent is not None:
                    total = (total or 0) + spent
        cost = f"${total:.2f}" if total is not None else "?"
    return reply, cost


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
