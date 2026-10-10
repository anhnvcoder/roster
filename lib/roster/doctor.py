"""`roster doctor`: what this machine can run, and what the current profile turns into.

Read-only. Without --live the only network calls are GET /models (no tokens spent), which a
provider can answer while refusing every real call (a gateway out of quota still lists its
models); --live makes one tiny real call per engine/provider/model the profile can use. Key
values are never printed, only whether the variable is set.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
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


LIVE_PROMPT = "Reply with the single word OK. Do not run any command."


def _live_run(argv: list[str], env: dict, stdin: str | None, cwd: str) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, cwd=cwd, env=env, input=stdin, text=True, capture_output=True,
                              timeout=180, stdin=None if stdin is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, "no answer in 180s"
    return proc.returncode, proc.stdout + proc.stderr


def _error_text(text: str) -> str:
    """The error an engine reported, short: `402 Payment Required · deactivated_workspace`."""
    found = ""
    for event in runner._events(text):
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        error = event.get("error")
        found = ((event.get("result") if event.get("is_error") else None)
                 or (error.get("message") if isinstance(error, dict) else None)
                 or message.get("errorMessage") or found)
    if not found:
        lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("{")]
        found = lines[-1] if lines else "no output"
    status = re.search(r"\b([45]\d\d)\b(?: ([A-Z][A-Za-z ]*[a-z]))?", found)
    code = re.search(r'code\\*"\s*:\s*\\*"([a-z_]+)', found)
    if status:
        return " · ".join(p for p in (" ".join(filter(None, status.groups())), code and code.group(1)) if p)
    return " ".join(str(found).split())[:140]


def live_check(r: config.Resolved) -> str:
    """One tiny real call through the role's own engine and provider."""
    name = f"{r.engine}/{r.provider}/{r.model}"
    cmd = engines.build(r, project=Path("."), card=Path("-"), prompt="", prompt_file=Path("-"),
                        last_message=Path("-"))
    try:
        env = engines.child_env(cmd)
    except ConfigError as exc:
        return f"  ✗ {name}: {exc}"
    stdin = None
    if r.engine == "claude":
        argv = ["claude", "-p", "--model", r.model_id, "--tools", "", "--no-session-persistence",
                "--output-format", "stream-json", "--verbose", LIVE_PROMPT]
    elif r.engine == "codex":
        argv = ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only",
                "-m", r.model_id, "-c", f'model_provider="{r.provider_cfg["codex_provider"]}"',
                "-c", 'model_reasoning_effort="low"', "--json", "-"]
        stdin = LIVE_PROMPT
    elif r.engine == "pi":
        argv = ["pi", "-p", "--no-session", "--no-approve", "--no-tools", "--mode", "json",
                "--provider", r.provider_cfg["pi_provider"], "--model", r.model_id, LIVE_PROMPT]
    else:
        return f"  - {name}: engine {r.engine} is not checked live"
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        code, text = _live_run(argv, env, stdin, tmp)
    seconds = time.monotonic() - started
    failed = code != 0 or any(e.get("is_error") or e.get("type") == "turn.failed"
                              for e in runner._events(text))
    if not failed:
        return f"  ✓ {name} answered in {seconds:.0f}s"
    reason = runner.failure_reason(text, "") or "failed"
    return f"  ✗ {name}: {reason} — {_error_text(text)}"


def live(cfg: Config, out=print) -> int:
    """Every engine/provider/model the profile can put to work (roles, staffing seats, review
    seats, and their fallbacks), called once each, in parallel."""
    data = cfg.data
    seated = [(role, None) for role in data.get("roles", {})]
    staffed = (data.get("staffing") or {}).get("roles") or []
    if staffed:  # every seat a card can be staffed on
        seated += [(staffed[0], ("tiers", name)) for name in config.section(data, "tiers")]
    review = config.section(data, "review")  # every seat a review can run on
    seated += [("reviewer", ("review", k)) for k in ("judgment", "pattern", "security") if k in review]
    seated += [("advisor", ("review", "plan"))] if "plan" in review and "advisor" in data.get("roles", {}) else []
    targets: dict[str, config.Resolved] = {}
    for role, seat in seated:
        try:
            r = config.resolve(data, role, None, (), seat)
        except ConfigError:
            continue
        for step in (r, *r.fallbacks):
            targets.setdefault(f"{step.engine}/{step.provider}/{step.model}", step)
    out(f"Live check (one tiny call each, {len(targets)} in parallel)")
    with ThreadPoolExecutor(max_workers=4) as pool:
        lines = list(pool.map(live_check, targets.values()))
    for line in lines:
        out(line)
    return sum(line.startswith("  ✗") for line in lines)


def seat_lines(data: dict) -> list[str]:
    """Who works each seat under the main profile: the roles, the review seats and the staffing
    tiers, with who takes the seat instead on a `security` card when that differs."""
    roles = data.get("roles", {})

    def who(role: str, seat: tuple[str, str] | None = None) -> str:
        try:
            r = config.resolve(data, role, seat=seat)
        except ConfigError as exc:
            return f"✗ {exc}"
        text = r.label
        try:
            secure = config.resolve(data, role, tags=["security"], seat=seat)
            text += f"  (security: {secure.label})" if secure.label != r.label else ""
        except ConfigError:
            pass
        return text

    staffed = (data.get("staffing") or {}).get("roles") or []
    tiers = config.section(data, "tiers")
    rows = [(role + (" (no tier)" if role in staffed and tiers else ""), who(role))
            for role in roles if role not in ("reviewer", "advisor")]
    review = config.section(data, "review")
    if "advisor" in roles:
        rows.append(("advisor (plan)", who("advisor", ("review", "plan") if "plan" in review else None)))
    if "reviewer" in roles:
        levels = [k for k in ("judgment", "pattern", "security") if k in review]
        rows += [(f"reviewer {k}", who("reviewer", ("review", k))) for k in levels] or [("reviewer", who("reviewer"))]
    if staffed and tiers:
        rows += [(f"{', '.join(staffed)} {name}", who(staffed[0], ("tiers", name))) for name in tiers]
    width = max(len(name) for name, _ in rows)
    return [f"  {name:{width}}  {text}" for name, text in rows]


def doctor(cfg: Config, out=print, live_calls: bool = False) -> int:
    data = cfg.data
    problems = 0

    out("CLIs")
    have = {}
    for name in CLIS:
        have[name] = bool(shutil.which(name))
        version = _run([name, "--version"])[1].splitlines()[0] if have[name] else ""
        out(f"  {'✓' if have[name] else '✗'} {name} {version or 'not on PATH'}")

    out("Subscription logins (what a worker on a provider without base_url gets)")
    if have["claude"]:
        env = {k: v for k, v in os.environ.items() if k not in engines.CLAUDE_AUTH_VARS}
        code, text = _run(["claude", "auth", "status", "--json"], env)
        try:
            status = json.loads(text)
            ok = status.get("authMethod") == "claude.ai"
            out(f"  {'✓' if ok else '✗'} claude: {status.get('authMethod')} · "
                f"subscription {status.get('subscriptionType', '-')}")
        except json.JSONDecodeError:
            out(f"  ✗ claude auth status failed: {text[:200]}")
    for name in engines.CLAUDE_AUTH_VARS:
        if os.environ.get(name):
            out(f"  ! {name} is set in this shell; a plain `claude -p` would use it instead of the "
                f"subscription. roster removes it from subscription workers.")
    if have["codex"]:
        login = runner.codex_login()
        out(f"  {'✓' if login == 'chatgpt' else '-'} codex: "
            + ("ChatGPT" if login == "chatgpt" else f"{login} (not a ChatGPT subscription)"))

    out("Providers")
    allowed = data.get("allow_providers")
    declared = config.codex_providers()
    for name, p in data.get("providers", {}).items():
        flag = "" if allowed is None or name in allowed else " (not in allow_providers)"
        out(f"  {name} · api {p.get('api')}{flag}")
        if not p.get("base_url"):
            out(f"    subscription login of engine {'codex' if p.get('codex_provider') else 'claude'}")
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

    settings = data.get("gate")
    if settings:
        try:
            r = config.resolve_model(data, settings["model"])
            ready = bool(os.environ.get(r.provider_cfg["key_env"]))
            out(f"Review gate after dev cards: {'✓' if ready else '✗'} {r.label} ({r.model_id})"
                + ("" if ready else f" — ${r.provider_cfg['key_env']} is not set"))
        except ConfigError as exc:
            out(f"Review gate after dev cards: skipped — {exc}")
    else:
        out("Review gate after dev cards: off (no `gate` in config)")

    settings = data.get("staffing")
    if settings:
        allowed = data.get("allow_providers")
        tiers = config.section(data, "tiers")
        blocked = [n for n, t in tiers.items() if allowed is not None and t.get("provider") not in allowed]
        seats = ", ".join(f"{name}={t.get('engine')}/{t.get('provider')}/{t.get('model')}"
                          + (" (not allowed: falls back to the role default)" if name in blocked else "")
                          for name, t in tiers.items())
        head = f"Staffing for {', '.join(settings.get('roles', []))}:"
        try:
            config.resolve_model(data, settings["model"])
            out(f"{head} {'!' if blocked else '✓'} {settings['model']} picks a tier · {seats}" if tiers
                else f"{head} off — profile {config.chain(data)[0]} has no tiers")
        except ConfigError as exc:
            out(f"{head} skipped — {exc}")

    main, *backups = config.chain(data)
    staffed = (data.get("staffing") or {}).get("roles") or []
    out(f"Seats (profile {main}" + (f"; {', '.join(staffed)} cards sit on the tier staffing picks"
                                    if staffed and config.section(data, "tiers") else "") + ")")
    for line in seat_lines(data):
        out(line)
    out(f"Profile {main}" + (f", then {', '.join(backups)} when it cannot work" if backups else "")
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
        elif runner.login_problem(r):
            issues.append(runner.login_problem(r))
        problems += bool(issues)
        out(f"  {'✗' if issues else '✓'} {role}: {r.label}" + (f" — {', '.join(issues)}" if issues else ""))
        out("    " + engines.render(cmd).replace("\n", "\n    "))
        for note in runner.limit_notes(r):
            out(f"    ! {note}")
        if r.fallbacks:
            out("    fallback: " + " → ".join(f.label + (f" [{f.profile}]" if f.profile != r.profile else "")
                                          for f in r.fallbacks))
        for note in r.skipped:
            out(f"    fallback skipped: {note}")
    if live_calls:
        problems += live(cfg, out)
    return 1 if problems else 0
