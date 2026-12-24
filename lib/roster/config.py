"""Load roster config (global < project < flags) and resolve a role to who does it.

A role resolves to four things: engine (the harness), provider (where the call goes), model
(an alias, mapped to the provider's real id) and effort. Every check that can fail before a
process starts lives here, so `run`, `ask`, `build` and `doctor` all refuse the same things.
"""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GLOBAL_CONFIG = ROOT / "roster.json"
PROJECT_FILE = ".roster.json"
ENGINES = ("claude", "codex", "pi", "agy", "http")


class ConfigError(Exception):
    """A config problem the user has to fix; the message says what and where."""


@dataclass
class Config:
    data: dict
    project_root: Path
    project_file: Path | None


@dataclass
class Resolved:
    role: str
    profile: str
    engine: str
    provider: str
    provider_cfg: dict
    model: str
    model_id: str
    effort: str | None
    fallbacks: list["Resolved"] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    sandbox: bool = True
    max_budget_usd: float | None = None
    price: dict | None = None  # `prices` of provider/model: an estimate for an engine that gives no cost

    @property
    def label(self) -> str:
        return f"{self.engine}/{self.provider}/{self.model}" + (f":{self.effort}" if self.effort else "")

    def next_fallback(self) -> "Resolved | None":
        """The next step of the fallback chain, carrying the steps after it."""
        if not self.fallbacks:
            return None
        return replace(self.fallbacks[0], fallbacks=self.fallbacks[1:], skipped=[])


# a lite run (`"lite": true`) seats every role one effort lower, whatever the profile
LITE_EFFORT = {"max": "xhigh", "xhigh": "high", "high": "medium", "medium": "low"}


def deep_merge(base: dict, over: dict) -> dict:
    """Dicts merge key by key; anything else (scalars, lists) from `over` replaces `base`."""
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def read_json(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path}: invalid JSON ({exc})") from None


def find_project_config(start: Path) -> Path | None:
    for directory in (start, *start.parents):
        candidate = directory / PROJECT_FILE
        if candidate.is_file():
            return candidate
    return None


def local_config() -> Path:
    """This machine's own additions to roster.json (a private gateway and its profiles), kept out
    of the repository: $XDG_CONFIG_HOME/roster/roster.json, by default ~/.config/roster/roster.json."""
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "roster" / "roster.json"


def load(cwd: Path, profile: str | None = None, global_path: Path | None = None) -> Config:
    """roster.json, then this machine's local_config(), then the nearest .roster.json at or above
    `cwd`, then `--profile`."""
    cwd = cwd.resolve()  # git reports real paths; a symlinked cwd (/var -> /private/var) must match
    data = read_json(global_path or GLOBAL_CONFIG)
    if global_path is None and local_config().is_file():
        data = deep_merge(data, read_json(local_config()))
    project_file = find_project_config(cwd)
    if project_file:
        data = deep_merge(data, read_json(project_file))
    if profile:
        data = {**data, "profile": profile}  # a run's mix replaces the project's, it does not merge into it
    data = _name_mixes(data)
    return Config(data, project_file.parent if project_file else cwd, project_file)


# a mix profile seats each part of a run on another profile: {"plan": "claude-sub", "work": "agy",
# "review": "claude-sub"}; each seat takes that profile's models, efforts and fallbacks. A tier of
# the work may sit elsewhere: "tiers.expert": "claude-sub"; so may the work on cards with a tag:
# "tags.docs": "claude-sub"
PARTS = ("plan", "work", "review")


def is_mix(entry) -> bool:
    # a plain profile's `review` holds its review seats (a dict); a mix names a profile (a string)
    return isinstance(entry, dict) and any(isinstance(entry.get(k), str) for k in PARTS)


def _name_mixes(data: dict) -> dict:
    """A mix written in place of a profile name (`"profile": {"plan": …}` in .roster.json or run.json)
    becomes a profile named after its parts (`claude-sub+agy+claude-sub`)."""
    profile = data.get("profile")
    items = profile if isinstance(profile, list) else [profile]
    if not any(isinstance(p, dict) for p in items):
        return data
    profiles, names = dict(data.get("profiles") or {}), []
    for p in items:
        if isinstance(p, dict):
            name = "+".join(str(p.get(k, "?")) for k in PARTS)
            profiles[name] = p
            p = name
        names.append(p)
    return {**data, "profiles": profiles, "profile": names if isinstance(profile, list) else names[0]}


def part_of(role: str, seat: tuple[str, str] | None) -> str:
    """Which part of a run a seat belongs to: the plan (lead, plan critique), the review (card,
    security and final reviews) or the work (dev and tester, every tier)."""
    if seat and seat[0] == "review":
        return "plan" if seat[1] == "plan" else "review"
    return {"lead": "plan", "advisor": "plan", "reviewer": "review"}.get(role, "work")


def part_profile(data: dict, name: str, part: str, seat: tuple[str, str] | None = None,
                 tags: list[str] = ()) -> str:
    """The profile a mix names for `part` (for the work on a card with a tag, its own `tags.<tag>`
    first, then for a tier seat its own `tiers.<tier>`); any other profile is its own."""
    own = (data.get("profiles") or {}).get(name)
    if not is_mix(own):
        return name
    by_tag = next((own[f"tags.{t}"] for t in tags if own.get(f"tags.{t}")), None) if part == "work" else None
    target = (by_tag or (own.get(f"tiers.{seat[1]}") if seat and seat[0] == "tiers" else None)
              or own.get(part))
    if not target:
        raise ConfigError(f"profile '{name}' is a mix without '{part}': name a profile for each of {', '.join(PARTS)}")
    if is_mix((data.get("profiles") or {}).get(target)):
        raise ConfigError(f"profile '{name}': '{part}' names '{target}', another mix; name a plain profile")
    return target


def profile_entries(data: dict, name: str, seen: tuple = ()) -> dict:
    profiles = data.get("profiles", {})
    if name not in profiles:
        raise ConfigError(f"profile '{name}' not found; known: {', '.join(sorted(profiles))}")
    if name in seen:
        raise ConfigError(f"profile '{name}' extends itself: {' -> '.join((*seen, name))}")
    own = profiles[name]
    parent = own.get("extends")
    base = profile_entries(data, parent, (*seen, name)) if parent else {}
    if isinstance(own.get("provider"), str):  # the parent's seats, through another way in
        base = _reseat(base, own["provider"], own.get("models") or {})
    return deep_merge(base, {k: v for k, v in own.items() if k not in ("extends", "provider", "models")})


def _reseat(entries: dict, provider: str, models: dict) -> dict:
    """Every seat of `entries` on `provider`, its model renamed by `models` (an alias the provider
    has, such as {"opus": "ds-pro"}); fallback chains follow the new names, without a step that
    now names its own model."""
    def seat(entry):
        if isinstance(entry, dict) and "model" in entry:
            return {**entry, "provider": provider, "model": models.get(entry["model"], entry["model"])}
        return {k: seat(v) for k, v in entry.items()} if isinstance(entry, dict) else entry
    out = {k: (v if k == "fallback" else seat(v)) for k, v in entries.items()}
    if "fallback" in entries:
        chains: dict = {}
        for model, steps in entries["fallback"].items():
            head = models.get(model, model)
            for step in steps:
                step = step if "/" in step else models.get(step, step)
                if step != head and step not in chains.setdefault(head, []):
                    chains[head].append(step)
        out["fallback"] = {k: v for k, v in chains.items() if v}
    return out


def chain(data: dict) -> list[str]:
    """`profile` names one profile, or a list: the main one, then backups (see `resolve`)."""
    profile = data.get("profile") or ""
    return [profile] if isinstance(profile, str) else list(profile) or [""]


def section(data: dict, key: str, profile: str | None = None) -> dict:
    """A top-level section (`tiers`, `review`) with a profile's own version of it (the main
    profile's unless named) merged on top: a profile holds its own seats."""
    try:
        mixed = profile or chain(data)[0]
        name = part_profile(data, mixed, "review" if key == "review" else "work")
        own = profile_entries(data, name).get(key, {})
        if key == "tiers":  # a tier a mix seats elsewhere
            own = {tier: profile_entries(data, part_profile(data, mixed, "work", ("tiers", tier))).get("tiers", {}).get(tier, seat)
                   for tier, seat in own.items()}
    except ConfigError:
        own = {}
    return deep_merge(data.get(key, {}), own)


def provider_cfg(data: dict, name: str) -> dict:
    providers = data.get("providers", {})
    if name not in providers:
        raise ConfigError(f"provider '{name}' not found; known: {', '.join(sorted(providers))}")
    return providers[name]


def model_id_for(provider: str, cfg: dict, alias: str) -> str:
    models = cfg.get("models", {})
    if alias not in models:
        raise ConfigError(f"model '{alias}' is not in provider '{provider}' models; "
                          f"known: {', '.join(sorted(models)) or 'none'}")
    if not models[alias]:
        raise ConfigError(f"model '{alias}' on provider '{provider}' has no id yet; "
                          f"fill providers.{provider}.models.{alias}")
    return models[alias]


def codex_config_path() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"


def codex_providers() -> set[str]:
    """Provider names `codex -c model_provider=<name>` accepts: built-in openai + config.toml."""
    try:
        with open(codex_config_path(), "rb") as fh:
            declared = tomllib.load(fh).get("model_providers", {})
    except FileNotFoundError:
        declared = {}
    return {"openai", *declared}


def check_engine(engine: str, provider: str, cfg: dict) -> None:
    api = cfg.get("api")
    if engine not in ENGINES:
        raise ConfigError(f"unknown engine '{engine}'; known: {', '.join(ENGINES)}")
    if engine == "claude":
        if api != "anthropic":
            raise ConfigError(f"engine claude needs a provider with api=anthropic; "
                              f"'{provider}' has api={api}")
        if cfg.get("base_url") and not cfg.get("key_env"):
            raise ConfigError(f"provider '{provider}' has base_url but no key_env")
    elif engine == "codex":
        name = cfg.get("codex_provider")
        if api != "openai" or not name:
            raise ConfigError(f"engine codex needs a provider with api=openai and codex_provider; "
                              f"'{provider}' has api={api}, codex_provider={name}")
        if name not in codex_providers():
            raise ConfigError(f"codex provider '{name}' is not declared in {codex_config_path()} "
                              f"([model_providers.{name}]); add it there yourself, roster does not "
                              f"edit that file")
    elif engine == "pi":
        if not cfg.get("pi_provider"):
            raise ConfigError(f"engine pi needs a provider with pi_provider; '{provider}' has none")
    elif engine == "agy":
        if api != "agy":
            raise ConfigError(f"engine agy needs a provider with api=agy (the Antigravity CLI); "
                              f"'{provider}' has api={api}")
    elif engine == "http":
        if not (cfg.get("base_url") and cfg.get("key_env")):
            raise ConfigError(f"engine http needs a provider with base_url and key_env; "
                              f"'{provider}' is a CLI login, not an API")
        if api not in ("anthropic", "openai", "decisions"):
            raise ConfigError(f"engine http supports api anthropic, openai or decisions; "
                              f"'{provider}' has api={api}")


def session_file(data: dict) -> str:
    """The file that points the main session at roster's guide: Claude Code reads CLAUDE.local.md;
    a project that allows no Claude provider is driven from Codex, which reads AGENTS.override.md."""
    allowed = data.get("allow_providers")
    if allowed is None or any(data.get("providers", {}).get(p, {}).get("api") == "anthropic" for p in allowed):
        return "CLAUDE.local.md"
    return "AGENTS.override.md"


# Antigravity reads neither CLAUDE.local.md nor AGENTS.override.md: an agy main session finds
# roster's guide through a workspace rule, and loads one only with a `trigger:` in its frontmatter.
AGY_RULE = Path(".agents") / "rules" / "roster.md"


def agy_allowed(data: dict) -> bool:
    """Whether this project may run on agy, so a main session may be agy too."""
    providers = data.get("providers", {})
    allowed = data.get("allow_providers")
    return any(providers.get(p, {}).get("api") == "agy" for p in (providers if allowed is None else allowed))


def check_allowed(data: dict, provider: str) -> None:
    allowed = data.get("allow_providers")
    if allowed is not None and provider not in allowed:
        raise ConfigError(f"provider '{provider}' is not in allow_providers {allowed}; "
                          f"roster will not send this project's code there")


def guarded(data: dict, model: str, role: str, tags: list[str]) -> bool:
    """A model with extra safeguards (model_guards) is kept off some roles and card tags."""
    guard = data.get("model_guards", {}).get(model)
    return bool(guard) and (role in guard.get("roles", []) or bool(set(tags) & set(guard.get("tags", []))))


def resolve(data: dict, role: str, override: dict | None = None, tags: list[str] = (),
            seat: tuple[str, str] | None = None) -> Resolved:
    """Who works `role` under the main profile, with the backup profiles of `chain` added at
    the end of its fallback chain: when the main subscription cannot work (quota, rate limit,
    model or API down), the same role on the same seat runs on the next thing you have, staffed
    the way that profile staffs it. `override` (CLI flags) applies to the main profile only; a
    backup this project cannot use is skipped with the reason."""
    main, *backups = chain(data)
    first = _resolve_in(data, main, role, override, tags, seat)
    for name in backups:
        try:
            backup = _resolve_in(data, name, role, None, tags, seat)
        except ConfigError as exc:
            first.skipped.append(f"profile {name}: {exc}")
            continue
        first.fallbacks += [replace(backup, fallbacks=[], skipped=[]), *backup.fallbacks]
        first.skipped += backup.skipped
    return first


def _resolve_in(data: dict, profile: str, role: str, override: dict | None, tags: list[str],
                seat: tuple[str, str] | None) -> Resolved:
    """The role's entry in `profile`, then its per-role override, then the seat (`("tiers",
    "senior")` from staffing, `("review", "judgment")` from a review) if the profile has it,
    then `override`.

    Then the profile's fallback chain for that model: each step is a model alias on the same
    engine and provider, or `engine/provider/model` to move to another harness or gateway, with
    the same effort. A guarded model is skipped unless `--model` named it. A later step that this
    project cannot use (provider not allowed, invalid combination) is skipped with the reason in
    `skipped`; the first usable step runs and the rest are kept in `fallbacks`."""
    roles = data.get("roles", {})
    if role not in roles:
        raise ConfigError(f"role '{role}' is not in roles; known: {', '.join(sorted(roles))}")
    role_class = roles[role]
    profile = part_profile(data, profile, part_of(role, seat), seat, list(tags))
    entries = profile_entries(data, profile)
    if role_class not in entries:
        raise ConfigError(f"profile '{profile}' has no '{role_class}' entry (role '{role}')")
    entry = deep_merge(entries[role_class], entries.get("overrides", {}).get(role, {}))
    entry = deep_merge(entry, section(data, seat[0], profile).get(seat[1], {}) if seat else {})
    entry = deep_merge(entry, {k: v for k, v in (override or {}).items() if v is not None})
    missing = [k for k in ("engine", "provider", "model") if not entry.get(k)]
    if missing:
        raise ConfigError(f"role '{role}' in profile '{profile}' is missing {', '.join(missing)}")
    explicit = bool((override or {}).get("model"))
    skipped: list[str] = []
    instead = data.get("model_guards", {}).get(entry["model"], {}).get("instead")
    if instead and not explicit and guarded(data, entry["model"], role, list(tags)):
        # the seat goes to what the guard names (Opus xhigh for Fable), not just the next step
        skipped.append(f"{entry['engine']}/{entry['provider']}/{entry['model']}: guarded for role '{role}'"
                       + (f" / tags {list(tags)}" if tags else "")
                       + f"; {instead.get('model', entry['model'])}:{instead.get('effort', entry.get('effort'))} instead")
        entry = {**entry, **instead}
    # the role's entry, else the profile, else the project, else on; the budget cap belongs to
    # each step's provider
    if data.get("lite") and not (override or {}).get("effort"):
        entry = {**entry, "effort": LITE_EFFORT.get(entry.get("effort"), entry.get("effort"))}
    sandbox = entry.get("sandbox", entries.get("sandbox", data.get("sandbox", True)))
    steps = [entry["model"], *entries.get("fallback", {}).get(entry["model"], [])]
    usable: list[Resolved] = []
    for i, step in enumerate(steps):
        parts = step.split("/")
        engine, provider, model = parts if len(parts) == 3 else (entry["engine"], entry["provider"], step)
        name = f"{engine}/{provider}/{model}"
        if guarded(data, model, role, list(tags)) and not (i == 0 and explicit):
            skipped.append(f"{name}: guarded for role '{role}'" + (f" / tags {list(tags)}" if tags else ""))
            continue
        try:
            cfg = provider_cfg(data, provider)
            check_engine(engine, provider, cfg)
            check_allowed(data, provider)
            model_id = model_id_for(provider, cfg, model)
        except ConfigError as exc:
            if i == 0:
                raise
            skipped.append(f"{name}: {exc}")
            continue
        usable.append(Resolved(role, profile, engine, provider, cfg, model, model_id, entry.get("effort"),
                               sandbox=sandbox, max_budget_usd=cfg.get("max_budget_usd"),
                               price=(data.get("prices") or {}).get(f"{provider}/{model}")))
    if not usable:
        raise ConfigError(f"no usable model for role '{role}': {'; '.join(skipped)}; "
                          f"pass --model to choose one")
    first = usable[0]
    first.fallbacks, first.skipped = usable[1:], skipped
    return first


def resolve_model(data: dict, spec: str, effort: str | None = None, engine: str = "http") -> Resolved:
    """`alias` or `alias@provider` for a one-shot call: over http (`roster ask`), or through the claude
    CLI (`engine`), which needs the provider named."""
    alias, _, provider = spec.partition("@")
    providers = data.get("providers", {})
    if provider:
        candidates = [provider]
    else:
        callable_ = {n: p for n, p in providers.items() if p.get("base_url") and p.get("key_env")}
        candidates = [n for n, p in callable_.items() if p.get("models", {}).get(alias)]
        if not candidates:
            raise ConfigError(f"model '{alias}' is not in the models of any provider callable "
                              f"over http")
        if len(candidates) > 1:
            raise ConfigError(f"model '{alias}' is on several providers ({', '.join(candidates)}); "
                              f"write {alias}@<provider>")
    name = candidates[0]
    cfg = provider_cfg(data, name)
    model_id = model_id_for(name, cfg, alias)
    check_engine(engine, name, cfg)
    check_allowed(data, name)
    return Resolved("ask", chain(data)[0], engine, name, cfg, alias, model_id, effort)
