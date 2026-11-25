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


def auth_headers(cfg: dict, key: str) -> dict:
    """`x-api-key` for the Anthropic API itself, a bearer token for gateways and the rest."""
    return {"x-api-key": key} if cfg.get("auth") == "x-api-key" else {"Authorization": f"Bearer {key}"}


def build_request(r: Resolved, system: str, user: str, questions: dict | None = None) -> dict:
    cfg = r.provider_cfg
    base = cfg["base_url"].rstrip("/")
    headers = {**auth_headers(cfg, "$" + cfg["key_env"]), "Content-Type": "application/json"}
    if cfg["api"] == "decisions":
        # a decisions model (Jev) answers typed questions about `state`; it writes no text
        body = {"model": r.model_id, "state": user,
                "questions": questions or {"answer": {"type": "noul", "instructions": system}}}
        return {"method": "POST", "url": f"{base}/decisions", "headers": headers, "body": body}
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
    except TimeoutError:  # the answer did not come in time (urlopen raises it bare while reading)
        raise HttpError(f"{req['url']}: no answer in {timeout:g}s") from None


def decision_line(key: str, answer: dict) -> str:
    """One answer of a decisions model: yes-probability, chosen option, or score on its scale."""
    kind = answer.get("type")
    if kind == "noul":
        return f"{key}: yes {answer['noul']:.2f}"
    if kind == "choice":
        p = (answer.get("probabilities") or {}).get(answer["choice"])
        return f"{key}: {answer['choice']}" + (f" ({p:.2f})" if p is not None else "")
    if kind == "score":
        legend = answer.get("legend") or {}
        top = legend.get(str(round(answer["score"])))
        return f"{key}: {answer['score']:.2f} of {len(legend) - 1}" + (f" — {top}" if top else "")
    return f"{key}: {json.dumps(answer)}"


def reply_text(api: str, resp: dict) -> str:
    if api == "decisions":
        return "\n".join(decision_line(k, a) for k, a in (resp.get("answers") or {}).items())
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
        parts.append("$" + f"{usage['cost']:.6f}".rstrip("0").rstrip("."))
    return " · ".join(parts)


def ask(data: dict, spec: str, prompt: str, stdin_text: str = "", effort: str | None = None,
        as_json: bool = False, out=print, note=None, questions: dict | None = None) -> int:
    """`roster ask`: one call, no tools. The answer goes to stdout, the usage line to stderr.

    For a decisions model the prompt is a yes/no question (or `questions` holds typed ones) and
    stdin is the state it judges."""
    note = note or (lambda line: print(line, file=sys.stderr))
    r = config.resolve_model(data, spec, effort)
    api = r.provider_cfg["api"]
    if api == "decisions":
        if not stdin_text.strip():
            raise ConfigError("a decisions model judges text: pipe it in on stdin")
        if not (questions or prompt.strip()):
            raise ConfigError("give a yes/no question as the prompt, or --questions FILE")
        req = build_request(r, prompt, stdin_text, questions)
    else:
        if questions is not None:
            raise ConfigError("--questions is only for decisions models")
        user = "\n\n".join(t for t in (prompt, stdin_text) if t and t.strip())
        if not user:
            raise ConfigError("nothing to ask: give a prompt or pipe text in")
        req = build_request(r, "", user)
    key = r.provider_cfg["key_env"]
    if not os.environ.get(key):
        raise ConfigError(f"environment variable {key} is not set")
    if effort and api != "openai":
        note(f"# note: effort is not sent for api={api}")
        req["body"].pop("reasoning_effort", None)
    started = time.monotonic()
    resp = send(req, os.environ)
    out(json.dumps(resp, indent=2, ensure_ascii=False) if as_json else reply_text(api, resp))
    note(" · ".join(p for p in (f"# {r.label}", f"{time.monotonic() - started:.1f}s",
                                usage_line(resp)) if p))
    return 0


def _models_url(cfg: dict) -> str:
    """Where the provider lists its models: `models_url` when the API lives elsewhere."""
    base = cfg["base_url"].rstrip("/")
    return cfg.get("models_url") or (f"{base}/v1/models" if cfg["api"] == "anthropic" else f"{base}/models")


def _get_json(url: str, cfg: dict, env: dict, timeout: float) -> dict:
    headers = auth_headers(cfg, env[cfg["key_env"]])
    if cfg["api"] == "anthropic":
        headers["anthropic-version"] = ANTHROPIC_VERSION
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise HttpError(f"GET {url} answered {exc.code}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise HttpError(f"GET {url}: {getattr(exc, 'reason', exc)}") from None


def list_models(cfg: dict, env: dict, timeout: float = 5) -> list[str]:
    """Model ids the provider lists (GET /models); costs no tokens."""
    data = _get_json(_models_url(cfg), cfg, env, timeout)
    return [m.get("id") for m in data.get("data", []) if isinstance(m, dict)]


def model_served(cfg: dict, env: dict, model_id: str, timeout: float = 5) -> bool:
    """Some models are served but not listed (OpenRouter: GET /models/<id>/endpoints)."""
    try:
        data = _get_json(f"{_models_url(cfg)}/{model_id}/endpoints", cfg, env, timeout)
    except HttpError:
        return False
    return bool((data.get("data") or {}).get("endpoints"))
