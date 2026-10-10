"""Turn a resolved role into the exact process (or HTTP request) that runs it.

Pure functions: nothing here reads the environment or starts a process, so `--dry-run` shows
exactly what `run` will do. Secrets never appear in a Command: an env value written `$NAME` is
a reference, filled from the environment only when the process starts.
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .config import ConfigError, Resolved
from . import http_call

# Always removed for claude workers: in `claude -p` an ANTHROPIC_API_KEY in the environment wins
# over the subscription login, so a worker would silently bill an API key instead of Max.
CLAUDE_AUTH_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")


@dataclass
class Command:
    argv: list[str] = field(default_factory=list)
    env_set: dict[str, str] = field(default_factory=dict)
    env_unset: list[str] = field(default_factory=list)
    stdin: str | None = None
    stdin_note: str = ""
    request: dict | None = None


def card_message(card: Path) -> str:
    return f"Card: {card}"


def build(r: Resolved, *, project: Path, card: Path, prompt: str, prompt_file: Path,
          last_message: Path) -> Command:
    builders = {"claude": claude, "codex": codex, "pi": pi, "http": http}
    return builders[r.engine](r, project=project, card=card, prompt=prompt,
                              prompt_file=prompt_file, last_message=last_message)


def claude(r: Resolved, *, card: Path, prompt_file: Path, **_) -> Command:
    cmd = Command(["claude", "-p", "--model", r.model_id])
    if r.effort:
        cmd.argv += ["--effort", r.effort]
    cmd.argv += ["--permission-mode", "bypassPermissions", "--output-format", "stream-json",
                 "--verbose", "--append-system-prompt-file", str(prompt_file), card_message(card)]
    base_url = r.provider_cfg.get("base_url")
    if base_url:
        cmd.env_unset = ["ANTHROPIC_API_KEY"]
        cmd.env_set = {"ANTHROPIC_BASE_URL": base_url,
                       "ANTHROPIC_AUTH_TOKEN": "$" + r.provider_cfg["key_env"]}
    else:
        cmd.env_unset = list(CLAUDE_AUTH_VARS)
    return cmd


def codex(r: Resolved, *, project: Path, card: Path, prompt: str, prompt_file: Path,
          last_message: Path) -> Command:
    cmd = Command(["codex", "exec", "-C", str(project), "--skip-git-repo-check", "-m", r.model_id])
    if r.effort:
        cmd.argv += ["-c", f'model_reasoning_effort="{r.effort}"']
    cmd.argv += ["-c", f'model_provider="{r.provider_cfg["codex_provider"]}"', "--json",
                 "-o", str(last_message), "-"]
    # codex exec has no system-prompt flag: the role prompt and the card line go in on stdin
    cmd.stdin = f"{prompt}\n\n{card_message(card)}\n"
    cmd.stdin_note = f"{prompt_file} + '{card_message(card)}'"
    return cmd


def pi(r: Resolved, *, card: Path, prompt_file: Path, **_) -> Command:
    cmd = Command(["pi", "-p", "--no-session", "--no-approve", "--mode", "json",
                   "--provider", r.provider_cfg["pi_provider"], "--model", r.model_id])
    if r.effort:
        cmd.argv += ["--thinking", r.effort]
    cmd.argv += ["--append-system-prompt", str(prompt_file), card_message(card)]
    return cmd


def http(r: Resolved, *, card: Path, prompt: str, **_) -> Command:
    return Command(request=http_call.build_request(r, prompt, card_message(card)))


def missing_keys(cmd: Command) -> list[str]:
    refs = [v[1:] for v in cmd.env_set.values() if v.startswith("$")]
    if cmd.request:
        refs += [v.split("$", 1)[1] for v in cmd.request["headers"].values() if "$" in v]
    return [name for name in refs if not os.environ.get(name)]


def child_env(cmd: Command) -> dict[str, str]:
    """The worker's environment: ours, minus env_unset, plus env_set with references filled."""
    missing = missing_keys(cmd)
    if missing:
        raise ConfigError(f"environment variable {', '.join(missing)} is not set")
    env = {k: v for k, v in os.environ.items() if k not in cmd.env_unset}
    for name, value in cmd.env_set.items():
        env[name] = os.environ[value[1:]] if value.startswith("$") else value
    return env


def render(cmd: Command) -> str:
    """How --dry-run shows a command: copy-pasteable, references left as "$NAME"."""
    if cmd.request:
        return http_call.render_request(cmd.request)
    parts = []
    if cmd.env_unset or cmd.env_set:
        parts.append("env")
        parts += [f"-u {name}" for name in cmd.env_unset]
        parts += [f'{k}="{v}"' if v.startswith("$") else f"{k}={shlex.quote(v)}"
                  for k, v in cmd.env_set.items()]
    parts.append(shlex.join(cmd.argv))
    line = " ".join(parts)
    return f"{line}  < stdin: {cmd.stdin_note}" if cmd.stdin_note else line
