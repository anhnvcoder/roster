"""`roster run`: one role, one card, one process.

Everything that can be decided without a model is decided here: which command runs, where the
log goes, how many attempts a card has left, and afterwards whether the card was updated and
whether the worker stayed inside `owns`. The worker's own reply is checked but never trusted;
the card is the result.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import card, config, engines
from .config import ROOT, Config, ConfigError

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


def run(cfg: Config, role: str, card_path: Path, override: dict | None = None,
        dry_run: bool = False, out=print) -> int:
    card_path = card_path.resolve()
    meta, _ = card.read(card_path)
    if meta.get("role") != role:
        raise ConfigError(f"{card_path.name} is a '{meta.get('role')}' card, not '{role}'")
    card_id = str(meta.get("id") or card_path.stem)
    r = config.resolve(cfg.data, role, override)
    paths = run_paths(cfg.project_root, card_path, card_id)
    prompt = compose_prompt(role)
    root = cfg.project_root
    cmd = engines.build(r, project=root, card=rel(card_path, root), prompt=prompt,
                        prompt_file=rel(paths.prompt_file, root),
                        last_message=rel(paths.last_message, root))
    exhausted = attempts_of(meta) >= MAX_ATTEMPTS and meta.get("status") != "done"

    if dry_run:
        out(f"# {card_id} {role} → {r.label} (profile {r.profile}) · log {rel(paths.log, root)}")
        out(engines.render(cmd))
        for name in engines.missing_keys(cmd):
            out(f"# warning: ${name} is not set")
        if exhausted:
            out(f"# warning: {card_id} has used its {MAX_ATTEMPTS - 1} fix rounds; a real run will refuse")
        if r.engine == "http":
            out("# note: engine http has no tools, so `run` only dry-runs it; use `roster ask`")
        return 0

    raise ConfigError("real runs are not implemented yet; use --dry-run")
