"""`roster init`, `build`, `remove`: what roster puts into a project, and taking it out again.

Everything `init` and `build` create is listed in .roster/manifest.json, and `remove` deletes
exactly that list, so a project that was never initialised is never touched and one that is
removed goes back to how it was (run logs under .roster/runs are kept: they are your data).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from . import config, doctor, runner
from .config import ConfigError

MARKER = "<!-- generated — edit roles/ and rebuild -->"
AGENTS_DIR = Path(".claude") / "agents"
MANIFEST = Path(".roster") / "manifest.json"
OVERRIDE = "AGENTS.override.md"
OVERRIDE_MARKER = "<!-- written by roster init; roster remove deletes it -->"


def _read_manifest(root: Path) -> dict | None:
    path = root / MANIFEST
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _write_manifest(root: Path, manifest: dict) -> None:
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def _mkdirs(root: Path, rel: Path, manifest: dict) -> None:
    """Create `rel` and its missing parents, recording each one this call created."""
    for part in reversed([rel, *rel.parents][:-1]):
        if not (root / part).exists():
            (root / part).mkdir()
            manifest["dirs"].append(str(part))


def agent_text(r: config.Resolved) -> str:
    lines = ["---", f"name: roster-{r.role}",
             f"description: roster {r.role}. Give it only the path to a task card; it works that "
             f"card and replies STATUS/FILES/OPEN.",
             f"model: {r.model_id}"]
    if r.effort:
        lines.append(f"effort: {r.effort}")
    lines += ["---", MARKER, "", runner.compose_prompt(r.role)]
    return "\n".join(lines)


def override_text() -> str:
    """Codex has no @import, and AGENTS.override.md replaces the AGENTS.md beside it: it points at
    both instead."""
    return (f"{OVERRIDE_MARKER}\n# roster\n\n"
            "Codex reads this file in place of this folder's `AGENTS.md`. Before anything else:\n\n"
            "1. Read `AGENTS.md` in this folder (or `CLAUDE.md` when there is no `AGENTS.md`), if one\n"
            "   exists: the project's own rules, binding as if Codex had loaded it.\n"
            "2. Unless your prompt names a task card (\"Card: <path>\"), read\n"
            f"   `{config.ROOT / 'session.md'}`: how to work with roster when the user asks for it.\n")


def agy_rule_text() -> str:
    return ("---\ntrigger: always_on\n---\n\n"
            f"{OVERRIDE_MARKER}\n# roster\n\n"
            "1. When this folder has a `CLAUDE.md` and no `AGENTS.md`, read `CLAUDE.md`: the project's own\n"
            "   rules, binding as if you had loaded them.\n"
            "2. Unless your prompt names a task card (\"Card: <path>\"), read\n"
            f"   `{config.ROOT / 'session.md'}`: how to work with roster when the user asks for it.\n")


HOOK_MARK = "# roster: commit-msg check (roster remove takes this line out)"


def _repos(root: Path) -> list[Path]:
    """The project's repositories: the root itself, or each folder under it that is one."""
    if (root / ".git").exists():
        return [root]
    return sorted(d for d in root.iterdir() if d.is_dir() and (d / ".git").exists())


def _hooks_dir(repo: Path) -> Path | None:
    """Where git looks for this repository's hooks, or None when that is a folder the repository
    tracks (`core.hooksPath` = `.husky`): a file there would reach everyone's clone."""
    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout.strip()
    hooks = Path(git("rev-parse", "--path-format=absolute", "--git-path", "hooks"))
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    inside = hooks.resolve().is_relative_to(repo.resolve()) and not hooks.resolve().is_relative_to(common.resolve())
    return None if inside else hooks


def hook_line() -> str:
    exe = config.ROOT / "bin" / "roster"
    return f'[ ! -x "{exe}" ] || "{exe}" commit-msg "$1" || exit 1  {HOOK_MARK}'


def install_hooks(root: Path, manifest: dict, out=print) -> None:
    """A `commit-msg` hook in each repository of the project, outside git's tracked files: it
    refuses a message naming roster, a card or a run (`roster commit-msg`). An existing hook keeps
    its content and gets the line after its first one."""
    done: set[Path] = set()
    for repo in _repos(root):
        hooks = _hooks_dir(repo)
        if hooks is None:
            out(f"{repo.name}: hooks live in a tracked folder (core.hooksPath); no commit-msg check there")
            continue
        if hooks in done:
            continue
        done.add(hooks)
        path = hooks / "commit-msg"
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        if HOOK_MARK in text:
            continue
        first = text.splitlines()[0] if text else ""
        if text and not (first.startswith("#!") and first.rstrip().endswith(("sh", "bash", "zsh"))):
            out(f"{repo.name}: its commit-msg hook is not a shell script ({first}); no commit-msg check there")
            continue
        hooks.mkdir(parents=True, exist_ok=True)
        rest = text.split("\n", 1)[1] if "\n" in text else ""
        path.write_text(f"{first or '#!/bin/sh'}\n{hook_line()}\n{rest}", encoding="utf-8")
        path.chmod(0o755)
        manifest.setdefault("hooks", []).append(str(path))
        out(f"{repo.name}: commit-msg hook {'extended' if text else 'written'} ({path})")


def remove_hooks(manifest: dict, out=print) -> None:
    for name in manifest.get("hooks", []):
        path = Path(name)
        if not path.is_file():
            continue
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if HOOK_MARK not in ln]
        if len(lines) <= 1:
            path.unlink()
            out(f"removed {path}")
        else:
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            out(f"took roster's line out of {path}")


def init(cwd: Path, profile: str | None = None, out=print) -> int:
    if (cwd / MANIFEST).is_file():
        out("already initialised; rebuilding agents")
        return build(cwd, out)
    manifest = {"files": [], "dirs": []}
    project_file = cwd / config.PROJECT_FILE
    if project_file.exists():
        out(f"keeping your {config.PROJECT_FILE}")
    else:
        data = config.load(cwd, profile).data
        data.pop("allow_providers", None)
        used, spill = set(), set()
        for role in data.get("roles", {}):
            try:
                r = config.resolve(data, role)
            except ConfigError as exc:
                out(f"note: {role} does not resolve yet ({exc})")
                continue
            used.add(r.provider)
            spill |= {f.provider for f in r.fallbacks}
        # the profile is what you have (global roster.json) unless this project asks for its own
        pinned = {"profile": profile} if profile else {}
        project_file.write_text(json.dumps({**pinned, "allow_providers": sorted(used)}, indent=2) + "\n",
                                encoding="utf-8")
        manifest["files"].append(config.PROJECT_FILE)
        out(f"wrote {config.PROJECT_FILE}: "
            + (f"profile {profile}" if profile else f"profile from roster.json ({', '.join(config.chain(data))})")
            + f", allow_providers {sorted(used)}")
        if spill - used:
            out(f"note: fallback could also use {', '.join(sorted(spill - used))}; add them to "
                f"allow_providers if this project's code may go there")
        jev = set()
        for key in ("staffing", "gate"):
            try:
                jev.add(config.resolve_model(data, data[key]["model"]).provider) if data.get(key) else None
            except ConfigError:
                pass
        if jev - used:
            out(f"note: staffing and the review gate (Jev) use {', '.join(sorted(jev - used))}; add it to "
                f"allow_providers if card texts and diffs may go there, otherwise they are skipped")
    _mkdirs(cwd, MANIFEST.parent, manifest)
    _write_manifest(cwd, manifest)
    code = build(cwd, out)
    data = config.load(cwd).data
    if config.session_file(data) == OVERRIDE and not (cwd / OVERRIDE).exists():
        (cwd / OVERRIDE).write_text(override_text(), encoding="utf-8")
        manifest = _read_manifest(cwd)
        manifest["files"].append(OVERRIDE)
        _write_manifest(cwd, manifest)
        out(f"wrote {OVERRIDE}: no Claude provider is allowed here, so the main session is Codex; "
            f"this file points it at roster's guide and at the project's own rules")
    out(f"who works where (profile {config.chain(data)[0]}; change it in roster.json, or for this "
        f"project in {config.PROJECT_FILE}):")
    for line in doctor.compact_seats(data)[0][1:]:
        out(line)
    next_steps(cwd, out)
    return code


def next_steps(cwd: Path, out=print) -> None:
    """What is left to do by hand after init, skipping what is already done."""
    steps = []
    data = config.load(cwd).data
    left = doctor.unignored(cwd, data)
    if left:
        steps.append(f"keep roster's files out of git: add {', '.join(f'`{p}`' for p in left)} to "
                     f"{doctor.IGNORE_WHERE}")
    codex = config.session_file(data) == OVERRIDE
    local = cwd / config.session_file(data)
    if local.is_file() and "roster/session.md" in local.read_text(encoding="utf-8"):
        pass
    elif codex:
        steps.append(f"let the main session know roster: add to your {OVERRIDE} a line telling Codex to "
                     f"read {config.ROOT / 'session.md'} unless its prompt names a task card")
    else:
        session = "@" + str(config.ROOT / "session.md").replace(str(Path.home()), "~", 1)
        steps.append(f"let the main session know roster: echo '{session}' >> CLAUDE.local.md "
                     f"(allow the external import when Claude Code asks)")
    steps.append("check: roster doctor (roster doctor --live calls every model once)")
    if codex:
        steps.append("open a new Codex session here with full access (`codex --sandbox danger-full-access`: "
                     "roster writes its state outside the project and starts codex workers) and give the "
                     "intent, e.g. \"use roster for …\"")
    else:
        steps.append("open a new Claude Code session here and give the intent, e.g. \"use roster for …\"")
    out("next:")
    for i, step in enumerate(steps, 1):
        out(f"  {i}. {step}")


def build(cwd: Path, out=print) -> int:
    cfg = config.load(cwd)
    root = cfg.project_root
    manifest = _read_manifest(root)
    if manifest is None:
        raise ConfigError(f"{root} is not initialised; run `roster init` first")
    wanted: dict[str, str] = {}
    for role in cfg.data.get("roles", {}):
        try:
            r = config.resolve(cfg.data, role)
        except ConfigError as exc:
            out(f"{role}: skipped ({exc})")
            continue
        if r.engine == "claude" and not r.provider_cfg.get("base_url"):
            wanted[str(AGENTS_DIR / f"roster-{role}.md")] = agent_text(r)
        else:
            out(f"{role}: {r.label} — no in-session agent (it would run on the session's own login); "
                f"use `roster run {role} <card>`")
    for rel in [f for f in manifest["files"] if f.startswith(str(AGENTS_DIR)) and f not in wanted]:
        path = root / rel
        if path.is_file() and MARKER in path.read_text(encoding="utf-8"):
            path.unlink()
            out(f"removed {rel}")
        manifest["files"].remove(rel)
    if wanted:
        _mkdirs(root, AGENTS_DIR, manifest)
    for rel, text in wanted.items():
        (root / rel).write_text(text, encoding="utf-8")
        if rel not in manifest["files"]:
            manifest["files"].append(rel)
        out(f"wrote {rel}")
    if config.agy_allowed(cfg.data) and not (root / config.AGY_RULE).exists():
        _mkdirs(root, config.AGY_RULE.parent, manifest)
        (root / config.AGY_RULE).write_text(agy_rule_text(), encoding="utf-8")
        manifest["files"].append(str(config.AGY_RULE))
        out(f"wrote {config.AGY_RULE}: points an agy session here at roster's guide")
    install_hooks(root, manifest, out)
    _write_manifest(root, manifest)
    return 0


def remove(cwd: Path, out=print) -> int:
    found = config.find_project_config(cwd)
    root = found.parent if found else cwd
    manifest = _read_manifest(root)
    if manifest is None:
        raise ConfigError(f"nothing to remove: no {MANIFEST} under {root}")
    for rel in manifest["files"]:
        path = root / rel
        if not path.is_file():
            continue
        written = rel in (OVERRIDE, str(config.AGY_RULE))
        mark = OVERRIDE_MARKER if written else MARKER
        if (rel.startswith(str(AGENTS_DIR)) or written) and mark not in path.read_text(encoding="utf-8"):
            out(f"kept {rel}: it no longer has the generated marker")
            continue
        path.unlink()
        out(f"removed {rel}")
    remove_hooks(manifest, out)
    (root / MANIFEST).unlink()
    for rel in sorted(manifest["dirs"], key=lambda d: d.count("/"), reverse=True):
        path = root / rel
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
            out(f"removed {rel}/")
        elif path.is_dir():
            out(f"kept {rel}/ (not empty)")
    return 0
