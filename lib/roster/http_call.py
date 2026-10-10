"""One-shot HTTP calls to a provider (engine http, `roster ask`). Standard library only.

A request is a plain dict so `--dry-run` can print it. The key stays a "$NAME" reference in the
headers until `send` fills it from the environment.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

from . import config
from .config import ConfigError, Resolved

ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_MAX_TOKENS = 4096


def build_request(r: Resolved, system: str, user: str) -> dict:
    cfg = r.provider_cfg
    base = cfg["base_url"].rstrip("/")
    headers = {"Authorization": f"Bearer ${cfg['key_env']}", "Content-Type": "application/json"}
    if cfg["api"] == "anthropic":
        headers["anthropic-version"] = ANTHROPIC_VERSION
        body = {"model": r.model_id, "max_tokens": ANTHROPIC_MAX_TOKENS,
                "messages": [{"role": "user", "content": user}]}
        if system:
            body["system"] = system
        return {"method": "POST", "url": f"{base}/v1/messages", "headers": headers, "body": body}
    messages = ([{"role": "system", "content": system}] if system else [])
    body = {"model": r.model_id, "messages": messages + [{"role": "user", "content": user}]}
    if r.effort:
        body["reasoning_effort"] = r.effort
    return {"method": "POST", "url": f"{base}/chat/completions", "headers": headers, "body": body}


def _short(value):
    """Long strings in a printed body become their length, so a dry-run stays one screen."""
    if isinstance(value, str) and len(value) > 80:
        return f"<{len(value)} chars>"
    if isinstance(value, list):
        return [_short(v) for v in value]
    if isinstance(value, dict):
        return {k: _short(v) for k, v in value.items()}
    return value


def render_request(req: dict) -> str:
    lines = [f"{req['method']} {req['url']}"]
    lines += [f"{k}: {v}" for k, v in req["headers"].items()]
    lines.append(json.dumps(_short(req["body"]), ensure_ascii=False))
    return "\n".join(lines)


class HttpError(Exception):
    pass


def send(req: dict, env: dict, timeout: float = 300) -> dict:
    """POST the request with "$NAME" references in its headers filled from `env`."""
    headers = {}
    for name, value in req["headers"].items():
        if "$" in value:
            prefix, ref = value.split("$", 1)
            value = prefix + env[ref]
        headers[name] = value
    data = json.dumps(req["body"]).encode()
    request = urllib.request.Request(req["url"], data=data, headers=headers, method=req["method"])
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise HttpError(f"{req['url']} answered {exc.code}: {detail}") from None
    except urllib.error.URLError as exc:
        raise HttpError(f"{req['url']}: {exc.reason}") from None


def reply_text(api: str, resp: dict) -> str:
    if api == "anthropic":
        return "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    choices = resp.get("choices") or [{}]
    return (choices[0].get("message") or {}).get("content") or ""


def usage_line(resp: dict) -> str:
    usage = resp.get("usage") or {}
    tokens_in = usage.get("input_tokens", usage.get("prompt_tokens"))
    tokens_out = usage.get("output_tokens", usage.get("completion_tokens"))
    parts = [f"{tokens_in} in / {tokens_out} out tokens"] if tokens_in is not None else []
    if usage.get("cost") is not None:
        parts.append(f"${usage['cost']:.4f}")
    return " · ".join(parts)


def ask(data: dict, spec: str, prompt: str, stdin_text: str = "", effort: str | None = None,
        as_json: bool = False, out=print, note=None) -> int:
    """`roster ask`: one call, no tools. The answer goes to stdout, the usage line to stderr."""
    note = note or (lambda line: print(line, file=sys.stderr))
    r = config.resolve_model(data, spec, effort)
    user = "\n\n".join(t for t in (prompt, stdin_text) if t and t.strip())
    if not user:
        raise ConfigError("nothing to ask: give a prompt or pipe text in")
    key = r.provider_cfg["key_env"]
    if not os.environ.get(key):
        raise ConfigError(f"environment variable {key} is not set")
    if effort and r.provider_cfg["api"] == "anthropic":
        note("# note: effort is not sent for api=anthropic")
    started = time.monotonic()
    resp = send(build_request(r, "", user), os.environ)
    out(json.dumps(resp, indent=2, ensure_ascii=False) if as_json
        else reply_text(r.provider_cfg["api"], resp))
    note(" · ".join(p for p in (f"# {r.label}", f"{time.monotonic() - started:.1f}s",
                                usage_line(resp)) if p))
    return 0


def list_models(cfg: dict, env: dict, timeout: float = 5) -> list[str]:
    """Model ids the provider lists (GET /models); costs no tokens."""
    base = cfg["base_url"].rstrip("/")
    headers = {"Authorization": f"Bearer {env[cfg['key_env']]}"}
    url = f"{base}/models"
    if cfg["api"] == "anthropic":
        headers["anthropic-version"] = ANTHROPIC_VERSION
        url = f"{base}/v1/models"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise HttpError(f"GET {url} answered {exc.code}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise HttpError(f"GET {url}: {getattr(exc, 'reason', exc)}") from None
    return [m.get("id") for m in data.get("data", []) if isinstance(m, dict)]
