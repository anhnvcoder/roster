"""One-shot HTTP calls to a provider (engine http, `roster ask`). Standard library only.

A request is a plain dict so `--dry-run` can print it. The key stays a "$NAME" reference in the
headers until `send` fills it from the environment.
"""
from __future__ import annotations

import json

from .config import Resolved

ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_MAX_TOKENS = 4096


def build_request(r: Resolved, system: str, user: str) -> dict:
    cfg = r.provider_cfg
    base = cfg["base_url"].rstrip("/")
    headers = {"Authorization": f"Bearer ${cfg['key_env']}", "Content-Type": "application/json"}
    if cfg["api"] == "anthropic":
        headers["anthropic-version"] = ANTHROPIC_VERSION
        body = {"model": r.model_id, "max_tokens": ANTHROPIC_MAX_TOKENS, "system": system,
                "messages": [{"role": "user", "content": user}]}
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
