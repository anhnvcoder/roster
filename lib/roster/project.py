"""`roster init`, `build`, `remove`: what roster puts into a project, and taking it out again.

Everything `init` and `build` create is listed in .roster/manifest.json, and `remove` deletes
exactly that list, so a project that was never initialised is never touched and one that is
removed goes back to how it was (run logs under .roster/runs are kept: they are your data).
"""
from __future__ import annotations

import json
from pathlib import Path

from . import config, runner
from .config import ConfigError

MARKER = "<!-- generated — edit roles/ and rebuild -->"
AGENTS_DIR = Path(".claude") / "agents"
MANIFEST = Path(".roster") / "manifest.json"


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
        project_file.write_text(json.dumps({"profile": data["profile"],
                                            "allow_providers": sorted(used)}, indent=2) + "\n",
                                encoding="utf-8")
        manifest["files"].append(config.PROJECT_FILE)
        out(f"wrote {config.PROJECT_FILE}: profile {data['profile']}, allow_providers {sorted(used)}")
        if spill - used:
            out(f"note: fallback could also use {', '.join(sorted(spill - used))}; add them to "
                f"allow_providers if this project's code may go there")
    _mkdirs(cwd, MANIFEST.parent, manifest)
    _write_manifest(cwd, manifest)
    code = build(cwd, out)
    ignored = (cwd / ".gitignore").is_file() and ".roster/" in (cwd / ".gitignore").read_text()
    if runner._toplevel(cwd) and not ignored:
        out("hint: add .roster/ to .gitignore (run logs and prompts live there)")
    return code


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
        if rel.startswith(str(AGENTS_DIR)) and MARKER not in path.read_text(encoding="utf-8"):
            out(f"kept {rel}: it no longer has the generated marker")
            continue
        path.unlink()
        out(f"removed {rel}")
    (root / MANIFEST).unlink()
    for rel in sorted(manifest["dirs"], key=lambda d: d.count("/"), reverse=True):
        path = root / rel
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
            out(f"removed {rel}/")
        elif path.is_dir():
            out(f"kept {rel}/ (not empty)")
    return 0
