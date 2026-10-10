"""`roster doctor`: what this machine can run, and what the current profile turns into.

Read-only. The only network calls are GET /models (no tokens spent), and key values are never
printed, only whether the variable is set.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import config, engines, http_call, runner
from .config import Config, ConfigError

CLIS = ("claude", "codex", "pi")


def _run(argv: list[str], env: dict | None = None) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=20, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def doctor(cfg: Config, out=print) -> int:
    data = cfg.data
    problems = 0

    out("CLIs")
    have = {}
    for name in CLIS:
        have[name] = bool(shutil.which(name))
        version = _run([name, "--version"])[1].splitlines()[0] if have[name] else ""
        out(f"  {'✓' if have[name] else '✗'} {name} {version or 'not on PATH'}")

    out("Claude login (what a claude/max worker gets)")
    if have["claude"]:
        env = {k: v for k, v in os.environ.items() if k not in engines.CLAUDE_AUTH_VARS}
        code, text = _run(["claude", "auth", "status", "--json"], env)
        try:
            status = json.loads(text)
            ok = status.get("authMethod") == "claude.ai"
            out(f"  {'✓' if ok else '✗'} {status.get('authMethod')} · "
                f"subscription {status.get('subscriptionType', '-')}")
        except json.JSONDecodeError:
            out(f"  ✗ claude auth status failed: {text[:200]}")
    for name in engines.CLAUDE_AUTH_VARS:
        if os.environ.get(name):
            out(f"  ! {name} is set in this shell; a plain `claude -p` would use it instead of the "
                f"subscription. roster removes it from max workers.")

    out("Providers")
    allowed = data.get("allow_providers")
    declared = config.codex_providers()
    for name, p in data.get("providers", {}).items():
        flag = "" if allowed is None or name in allowed else " (not in allow_providers)"
        out(f"  {name} · api {p.get('api')}{flag}")
        if not p.get("base_url"):
            out("    CLI login (only engine claude can use it)")
        else:
            key = p.get("key_env")
            if not os.environ.get(key or ""):
                out(f"    ✗ ${key} is not set")
            else:
                out(f"    ✓ ${key} is set")
                try:
                    listed = set(http_call.list_models(p, os.environ))
                    out(f"    ✓ GET models: {len(listed)} listed")
                except http_call.HttpError as exc:
                    listed = None
                    out(f"    ✗ {exc}")
                for alias, model_id in p.get("models", {}).items():
                    if not model_id:
                        out(f"    ✗ model {alias}: no id yet")
                    elif listed is not None and model_id in listed:
                        out(f"    ✓ model {alias} = {model_id}")
                    elif listed is not None and http_call.model_served(p, os.environ, model_id):
                        out(f"    ✓ model {alias} = {model_id} (served, not listed)")
                    elif listed is not None:
                        out(f"    ✗ not listed by the provider: model {alias} = {model_id}")
                    else:
                        out(f"    ? model {alias} = {model_id} (could not check)")
        if p.get("codex_provider"):
            ok = p["codex_provider"] in declared
            out(f"    {'✓' if ok else '✗'} codex provider '{p['codex_provider']}' "
                f"{'declared' if ok else 'not declared'} in {config.codex_config_path()}")
        if p.get("pi_provider") and have["pi"]:
            code, text = _run(["pi", "auth", "check", "--provider", p["pi_provider"], "--no-refresh"])
            out(f"    {'✓' if code == 0 else '✗'} pi auth check {p['pi_provider']}: {text[:120]}")

    out(f"Profile {data.get('profile')}"
        + (f" (from {cfg.project_file})" if cfg.project_file else " (global roster.json)"))
    for role in data.get("roles", {}):
        try:
            r = config.resolve(data, role)
        except ConfigError as exc:
            problems += 1
            out(f"  ✗ {role}: {exc}")
            continue
        cmd = engines.build(r, project=cfg.project_root, card=Path("<card>"), prompt="",
                            prompt_file=Path("<prompt>"), last_message=Path("<last>"))
        issues = [f"${k} not set" for k in engines.missing_keys(cmd)]
        if r.engine != "http" and not have[r.engine]:
            issues.append(f"{r.engine} not on PATH")
        problems += bool(issues)
        out(f"  {'✗' if issues else '✓'} {role}: {r.label}" + (f" — {', '.join(issues)}" if issues else ""))
        out("    " + engines.render(cmd).replace("\n", "\n    "))
        for note in runner.limit_notes(r):
            out(f"    ! {note}")
        if r.fallbacks:
            out(f"    fallback: {' → '.join(f.label for f in r.fallbacks)}")
        for note in r.skipped:
            out(f"    fallback skipped: {note}")
    return 1 if problems else 0
