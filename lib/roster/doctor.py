"""`roster doctor`: what this machine can run, and what the current profile turns into.

Read-only. Without --live the only network calls are GET /models (no tokens spent), which a
provider can answer while refusing every real call (a gateway out of quota still lists its
models); --live makes one tiny real call per engine/provider/model the profile can use. Key
values are never printed, only whether the variable is set.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config, engines, http_call, quota, runner, update
from .config import Config, ConfigError

CLIS = ("claude", "codex", "pi", "agy")
ROSTER_FILES = (".roster/", ".roster.json")
# roster's files are yours, not the project's: ignore them once for every repo on this machine
IGNORE_WHERE = ("your global git excludes (`git config --global core.excludesfile`), or "
                ".git/info/exclude for this repo alone; the project's .gitignore only when the whole team uses roster")


def unignored(root: Path, data: dict) -> list[str] | None:
    """roster's files in this project that git neither ignores nor tracks, so `git add -A` would
    commit them (run logs hold whole worker transcripts); None outside a git repository."""
    if not runner._toplevel(root):
        return None
    agents = [str(p.relative_to(root)) for p in sorted([*(root / ".claude" / "agents").glob("roster-*.md"),
                                                        *(root / ".codex" / "agents").glob("roster-*.toml")])]
    rule = [str(config.AGY_RULE)] if (root / config.AGY_RULE).is_file() else []
    paths = [*ROSTER_FILES, config.session_file(data), *rule, *agents]
    ignored = subprocess.run(["git", "check-ignore", "--stdin"], cwd=root, input="\n".join(paths),
                             capture_output=True, text=True).stdout.splitlines()
    tracked = subprocess.run(["git", "ls-files", "--", *paths], cwd=root,
                             capture_output=True, text=True).stdout.splitlines()
    left = [p for p in paths if p not in ignored and not any(t == p or t.startswith(p) for t in tracked)]
    return ([p for p in left if p not in agents]
            + [g for g in (".claude/agents/roster-*.md", ".codex/agents/roster-*.toml")
               if any(fnmatch.fnmatch(p, g) for p in set(left) & set(agents))])


def ignore_problem(root: Path, data: dict) -> str | None:
    left = unignored(root, data)
    return (f"not ignored by git: {', '.join(left)} (add to {IGNORE_WHERE})") if left else None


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
    elif r.engine == "agy":
        argv = ["agy", "--model", r.model_id, "--output-format", "json", "-p", LIVE_PROMPT]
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
    seated += [("reviewer", ("review", k)) for k in ("judgment", "pattern", "security", "final") if k in review]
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
        levels = [k for k in ("judgment", "pattern", "security", "final") if k in review]
        rows += [(f"reviewer {k}", who("reviewer", ("review", k))) for k in levels] or [("reviewer", who("reviewer"))]
    if staffed and tiers:
        rows += [(f"{', '.join(staffed)} {name}", who(staffed[0], ("tiers", name))) for name in tiers]
    width = max(len(name) for name, _ in rows)
    return [f"  {name:{width}}  {text}" for name, text in rows]


def doctor(cfg: Config, out=print, live_calls: bool = False, verbose: bool = False) -> int:
    """A short summary by default; `verbose` adds every check, model id and worker command."""
    return (_detailed if verbose else _summary)(cfg, out, live_calls)


def _version(name: str) -> str:
    text = _run([name, "--version"])[1]
    found = re.search(r"\d+(\.\d+)+", text)
    return found.group(0) if found else text.splitlines()[0] if text else ""


def compact_seats(data: dict) -> tuple[list[str], list[tuple[str, config.Resolved]]]:
    """The seat table in a few lines, and every seat resolved (name, worker) for checks.
    Seats on the profile's own engine and provider show only model and effort."""
    roles = data.get("roles", {})
    review = config.section(data, "review")
    staffed = [r for r in (data.get("staffing") or {}).get("roles") or [] if r in roles]
    tiers = config.section(data, "tiers")
    seats: list[tuple[str, config.Resolved]] = []
    errors: list[str] = []

    def get(role, seat=None, tags=()):
        try:
            return config.resolve(data, role, tags=list(tags), seat=seat)
        except ConfigError as exc:
            errors.append(f"{role}: {exc}")
            return None

    try:
        home = config.resolve(data, "lead" if "lead" in roles else next(iter(roles)))
        base = (home.engine, home.provider)
    except (ConfigError, StopIteration):
        base = None

    def short(r: config.Resolved) -> str:
        name = r.model if (r.engine, r.provider) == base else f"{r.engine}/{r.provider}/{r.model}"
        return f"{name} {r.effort}" if r.effort else name

    def who(name: str, role: str, seat=None) -> str:
        r = get(role, seat)
        if r is None:
            return "✗ cannot run"
        seats.append((name, r))
        text = short(r)
        secure = get(role, seat, ("security",))
        if secure is not None and secure.label != r.label:
            seats.append((f"{name} (security)", secure))
            text += f" (security: {short(secure)})"
        return text

    rows = [(role, [who(role, role)]) for role in roles if role not in ("reviewer", "advisor", *staffed)]
    if "advisor" in roles:
        rows.append(("advisor", [who("advisor", "advisor", ("review", "plan") if "plan" in review else None)]))
    if "reviewer" in roles:
        levels = [k for k in ("judgment", "pattern", "security", "final") if k in review]
        rows.append(("reviewer", [f"{k} {who(f'reviewer {k}', 'reviewer', ('review', k))}" for k in levels]
                     or [who("reviewer", "reviewer")]))
    if staffed:
        items = [f"{t} {who(f'{staffed[0]} {t}', staffed[0], ('tiers', t))}" for t in tiers]
        rows.append((", ".join(staffed), items + [f"no tier: {who(staffed[0], staffed[0])}"]))
    width = max(len(name) for name, _ in rows)
    lines = [f"Seats (profile {config.chain(data)[0]}"
             + (f", on {base[0]}/{base[1]} unless named)" if base else ")")]
    for name, items in rows:
        line, first = "", True
        for item in items:
            piece = item if not line else f" · {item}"
            if line and len(line) + len(piece) > 84:
                lines.append(f"  {name if first else '':{width}}  {line}")
                line, first = item, False
            else:
                line += piece
        lines.append(f"  {name if first else '':{width}}  {line}")
    lines += [f"  ✗ {e}" for e in dict.fromkeys(errors)]
    return lines, seats


def _summary(cfg: Config, out, live_calls: bool) -> int:
    data = cfg.data
    out(f"roster doctor · profile {' → '.join(config.chain(data))} · "
        f"{str(cfg.project_file).replace(str(Path.home()), '~') if cfg.project_file else 'roster.json'}")

    have = {name: bool(shutil.which(name)) for name in CLIS}
    out(update.doctor_line())
    out("Tools     " + " · ".join(f"✓ {n} {_version(n)}" if have[n] else f"– {n} not installed" for n in CLIS))

    allowed = data.get("allow_providers")
    usable = {n: p for n, p in data.get("providers", {}).items() if allowed is None or n in allowed}
    # a login is checked only when a provider this project may use works through it
    needs = {"agy" if p.get("api") == "agy" else "codex" if p.get("codex_provider") else "claude"
             for p in usable.values() if not p.get("base_url")}
    logins, claude_ok = [], True
    if have["claude"] and "claude" in needs:
        env = {k: v for k, v in os.environ.items() if k not in engines.CLAUDE_AUTH_VARS}
        try:
            status = json.loads(_run(["claude", "auth", "status", "--json"], env)[1])
            ok = claude_ok = status.get("authMethod") == "claude.ai"
            logins.append(f"{'✓' if ok else '✗'} claude {status.get('subscriptionType') or status.get('authMethod')}")
        except json.JSONDecodeError:
            claude_ok = False
            logins.append("✗ claude: auth status failed")
    if have["codex"] and "codex" in needs:
        login = runner.codex_login()
        logins.append("✓ codex ChatGPT" if login == "chatgpt" else f"✗ codex {login}, not ChatGPT")
    agy_left = quota.left() if have["agy"] and "agy" in needs else None
    if have["agy"] and "agy" in needs:  # `agy usage` answers only for a logged-in account
        logins.append(f"✓ agy (Gemini 5h {agy_left['5h']}% · week {agy_left['week']}% left)" if agy_left
                      else "✗ agy: `agy usage` gives no quota (not logged in?)")
    if "claude" in needs and any(os.environ.get(n) for n in engines.CLAUDE_AUTH_VARS):
        logins.append("ANTHROPIC_* in shell, kept from workers")
    if logins:
        out("Logins    " + " · ".join(logins))

    seat_text, seats = compact_seats(data)
    used = {r.provider for _, r in seats} | {f.provider for _, r in seats for f in r.fallbacks}
    declared = config.codex_providers()
    out("Providers")
    width = max([len(n) for n in usable] or [0])
    for name, p in usable.items():
        mark = "✗" if name in used else "–"
        if p.get("api") == "agy":
            line = ("✓ agy login" if agy_left else f"{mark} agy is not logged in" if have["agy"]
                    else f"{mark} agy is not installed")
        elif not p.get("base_url"):
            if p.get("codex_provider"):
                line = "✓ ChatGPT login" if runner.codex_login() == "chatgpt" else f"{mark} codex is not logged in with ChatGPT"
            else:
                line = "✓ claude login"
        elif not os.environ.get(p.get("key_env") or ""):
            line = f"{mark} ${p.get('key_env')} not set" + ("" if name in used else " (only when asked)")
        else:
            try:
                listed = set(http_call.list_models(p, os.environ))
                missing = [a for a, mid in p.get("models", {}).items()
                           if mid and mid not in listed and not http_call.model_served(p, os.environ, mid)]
                count = len(p.get("models", {}))
                line = (f"✗ not served: {', '.join(missing)}" if missing
                        else f"✓ {count} model{'s' if count != 1 else ''} served")
            except http_call.HttpError as exc:
                line = f"✗ {str(exc)[:70]}"
        if p.get("codex_provider") and p["codex_provider"] not in declared and line.startswith("✓"):
            line = f"✗ codex provider '{p['codex_provider']}' not in {config.codex_config_path()}"
        out(f"  {name:{width}}  {line}")
    blocked = [n for n in data.get("providers", {}) if n not in usable]
    if blocked:
        out(f"  not allowed here: {', '.join(blocked)}")

    jev, probed = [], {}
    for key, label in (("gate", "gate"), ("staffing", "staffing")):
        settings = data.get(key)
        if not settings:
            continue
        try:
            r = config.resolve_model(data, settings["model"])
            if not os.environ.get(r.provider_cfg["key_env"]):
                jev.append(f"✗ {label}: ${r.provider_cfg['key_env']} not set")
                continue
        except ConfigError as exc:
            reason = "not in allow_providers" if "allow_providers" in str(exc) else str(exc)[:60]
            jev.append(f"– {label} off ({reason})")
            continue
        detail = (f"{sum(1 for q in settings.get('questions', {}).values() if q)} questions" if key == "gate"
                  else ", ".join(settings.get("roles", [])))
        # listing the model is not answering: one real question (a fraction of a cent) shows that it does
        if r.provider_cfg.get("api") == "decisions" and probed.get(r.label) is None:
            try:
                http_call.send(http_call.build_request(r, "Is this text a greeting?", "hello"), os.environ, timeout=30)
                probed[r.label] = ""
            except http_call.HttpError as exc:
                probed[r.label] = str(exc).split(" answered ", 1)[-1][:90]
        if probed.get(r.label):
            backup = ("roster runs by its fixed rules" if key == "staffing" else
                      f"{settings['fallback']} answers instead" if settings.get("fallback") else
                      "every card gets a judgment review")
            jev.append(f"✗ {label}: {probed[r.label]} ({backup})")
            continue
        jev.append(f"✓ {label} ({detail})")
    if jev:
        out("Jev       " + " · ".join(jev))

    for line in seat_text:
        out(line)

    by_reason: dict[str, list[str]] = {}  # one line per cause, naming the seats it stops
    for name, r in seats:
        if r.engine != "http" and not have.get(r.engine):
            reason = f"{r.engine} is not installed"
        else:
            cmd = engines.build(r, project=cfg.project_root, card=Path("<card>"), prompt="",
                                prompt_file=Path("<prompt>"), last_message=Path("<last>"))
            missing = engines.missing_keys(cmd)
            reason = f"${', $'.join(missing)} not set" if missing else runner.login_problem(r)
            # each subscription engine's login counts alike: claude, codex (login_problem), agy
            if not reason and r.engine == "agy" and agy_left is None:
                reason = "agy is not logged in (`agy usage` gives no quota)"
            elif not reason and r.engine == "claude" and not r.provider_cfg.get("base_url") and not claude_ok:
                reason = "claude is not logged in to a subscription (`claude auth login`)"
        if reason:
            by_reason.setdefault(reason, []).append(name)
    problems = [f"{reason} ({'every seat' if len(names) == len(seats) else ', '.join(names)})"
                for reason, names in by_reason.items()]
    problems += [line[4:] for line in seat_text if line.startswith("  ✗ ")]
    ignore = ignore_problem(cfg.project_root, cfg.data)
    if ignore:
        problems.append(ignore)
    if problems:
        out(f"✗ {len(problems)} problem{'s' if len(problems) > 1 else ''}:")
        for p in problems:
            out(f"  {p}")
    else:
        out("✓ ready")
    out("more: roster doctor --verbose (every check, model ids, worker commands) · --live (call each model once)")
    failures = live(cfg, out) if live_calls else 0
    return 1 if problems or failures else 0


def _detailed(cfg: Config, out=print, live_calls: bool = False) -> int:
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
    mix = (data.get("profiles") or {}).get(main)
    if config.is_mix(mix):
        main += " = " + " · ".join(f"{part} {target}" for part, target in mix.items())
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
    ignore = ignore_problem(cfg.project_root, cfg.data)
    if ignore:
        problems += 1
        out(f"✗ {ignore}")
    if live_calls:
        problems += live(cfg, out)
    return 1 if problems else 0
