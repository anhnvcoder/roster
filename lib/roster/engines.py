"""Turn a resolved role into the exact process (or HTTP request) that runs it.

Pure functions: nothing here reads the environment or starts a process, so `--dry-run` shows
exactly what `run` will do. Secrets never appear in a Command: an env value written `$NAME` is
a reference, filled from the environment only when the process starts.
"""
from __future__ import annotations

import json
import os
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .config import ConfigError, Resolved
from . import http_call

# Always removed for claude workers: in `claude -p` an ANTHROPIC_API_KEY in the environment wins
# over the subscription login, so a worker would silently bill an API key instead of the plan.
CLAUDE_AUTH_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")

# Set in every worker's environment; `roster run` and `roster review` refuse to run under it.
WORKER_MARK = "ROSTER_WORKER"

# Workers never change git history. Deny rules hold even under bypassPermissions; they match
# plain invocations only (`git -C x push` slips past), so the runner also checks HEAD itself.
# history, the user's staging area and their working tree beyond `owns`; processes by name
GIT_DENY = ["Bash(git commit *)", "Bash(git push *)", "Bash(git reset *)", "Bash(git rebase *)",
            "Bash(git add *)", "Bash(git stash *)", "Bash(git checkout *)", "Bash(git switch *)",
            "Bash(git restore *)", "Bash(git rm *)", "Bash(git clean *)",
            "Bash(pkill *)", "Bash(killall *)"]

# Bash runs in Claude Code's sandbox: writes only inside the project (and temp), localhost still
# reachable for local databases, and no escape hatch to run a command outside it.
CLAUDE_SANDBOX = {"enabled": True, "allowUnsandboxedCommands": False, "failIfUnavailable": True,
                  "network": {"allowLocalBinding": True}}


def claude_settings(r: Resolved) -> str:
    settings: dict = {"permissions": {"deny": GIT_DENY}}
    if r.sandbox:
        settings["sandbox"] = CLAUDE_SANDBOX
    return json.dumps(settings, separators=(",", ":"))


@dataclass
class Command:
    argv: list[str] = field(default_factory=list)
    env_set: dict[str, str] = field(default_factory=dict)
    env_unset: list[str] = field(default_factory=list)
    stdin: str | None = None
    stdin_note: str = ""
    request: dict | None = None
    handoff: str = ""  # engine manual: what the user gives their own agent


def card_message(card: Path) -> str:
    return f"Card: {card}"


def build(r: Resolved, *, project: Path, card: Path, prompt: str, prompt_file: Path,
          last_message: Path) -> Command:
    builders = {"claude": claude, "codex": codex, "pi": pi, "agy": agy, "http": http, "manual": manual}
    return builders[r.engine](r, project=project, card=card, prompt=prompt,
                              prompt_file=prompt_file, last_message=last_message)


def claude(r: Resolved, *, card: Path, prompt_file: Path, **_) -> Command:
    cmd = Command(["claude", "-p", "--model", r.model_id])
    if r.effort:
        cmd.argv += ["--effort", r.effort]
    if r.max_budget_usd:
        cmd.argv += ["--max-budget-usd", str(r.max_budget_usd)]
    cmd.argv += ["--permission-mode", "bypassPermissions", "--settings", claude_settings(r),
                 "--output-format", "stream-json", "--verbose",
                 "--append-system-prompt-file", str(prompt_file), card_message(card)]
    base_url = r.provider_cfg.get("base_url")
    if base_url and r.provider_cfg.get("auth") == "x-api-key":  # the Anthropic API itself
        cmd.env_unset = ["ANTHROPIC_AUTH_TOKEN"]
        cmd.env_set = {"ANTHROPIC_BASE_URL": base_url, "ANTHROPIC_API_KEY": "$" + r.provider_cfg["key_env"]}
    elif base_url:  # a gateway taking a bearer token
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
    if r.sandbox:
        # writes confined to the project; network left on so tests can reach local databases
        cmd.argv += ["-s", "workspace-write", "-c", "sandbox_workspace_write.network_access=true"]
    cmd.argv += ["-c", f'model_provider="{r.provider_cfg["codex_provider"]}"', "--json",
                 "-o", str(last_message), "-"]
    # codex exec has no system-prompt flag: the role prompt and the card line go in on stdin
    rules = project_rules_note(project)
    cmd.stdin = f"{prompt}\n\n{rules + chr(10) + chr(10) if rules else ''}{card_message(card)}\n"
    cmd.stdin_note = f"{prompt_file} + {'the CLAUDE.md note + ' if rules else ''}'{card_message(card)}'"
    return cmd


def project_rules_note(project: Path) -> str:
    """For an engine that loads only AGENTS.md: where the project's rules are when it keeps them
    in CLAUDE.md alone (Claude Code's name for the same file)."""
    if (project / "AGENTS.md").exists() or not (project / "CLAUDE.md").exists():
        return ""
    return ("This project keeps its rules in `CLAUDE.md` at its root, which your tool does not load "
            "on its own (it loads AGENTS.md). Read it, and the files it points to, before you start: "
            "it binds you as an AGENTS.md would.")


def pi(r: Resolved, *, card: Path, prompt_file: Path, **_) -> Command:
    cmd = Command(["pi", "-p", "--no-session", "--no-approve", "--mode", "json",
                   "--provider", r.provider_cfg["pi_provider"], "--model", r.model_id])
    if r.effort:
        cmd.argv += ["--thinking", r.effort]
    cmd.argv += ["--append-system-prompt", str(prompt_file), card_message(card)]
    return cmd


# agy takes low, medium or high; a seat asking for more gets its highest
AGY_EFFORTS = ("low", "medium", "high")


def agy(r: Resolved, *, project: Path, card: Path, prompt_file: Path, **_) -> Command:
    """The Antigravity CLI in print mode. It has no system-prompt flag: the message names the role
    prompt to read, as a person would paste it. It loads ~/.gemini/config/hooks.json (the guards)
    and AGENTS.md, never CLAUDE.md, hence the rules note."""
    cmd = Command(["agy", "--model", r.model_id])
    if r.effort:
        cmd.argv += ["--effort", r.effort if r.effort in AGY_EFFORTS else AGY_EFFORTS[-1]]
    if r.sandbox:
        cmd.argv.append("--sandbox")  # terminal restrictions; agy has no write sandbox beyond it
    rules = project_rules_note(project)
    cmd.argv += ["--dangerously-skip-permissions", "--output-format", "json", "-p",  # -p takes the message
                 f"Read {project / prompt_file} and follow it: it is your role and its rules. "
                 f"{rules + ' ' if rules else ''}{card_message(project / card)}"]
    return cmd


# engine manual: the user works the card in an agent of their own (an IDE agent whose terms do
# not allow a harness to drive it). Its "process" only waits until the card is finished and has
# stayed unchanged for SETTLE seconds (the agent may still be writing it); the runner checks the
# card and `owns` after it as after any worker.
MANUAL_POLL, MANUAL_SETTLE = 2.0, 6.0
MANUAL_WAITER = r"""
import os, re, sys, time
card, poll, settle = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
print(sys.argv[4], flush=True)
seen = None
while True:
    time.sleep(poll)
    try:
        text = open(card, encoding="utf-8").read()
        mtime = os.stat(card).st_mtime
    except OSError:
        continue
    head = re.match(r"---\n(.*?)\n---\n", text, re.S)
    done = head and re.search(r"^status:\s*(done|blocked|failed)\s*$", head.group(1), re.M)
    if not done:
        seen = None
    elif seen is None or seen[0] != mtime:
        seen = (mtime, time.monotonic())
    elif time.monotonic() - seen[1] >= settle:
        sys.exit(0)
"""


def manual(r: Resolved, *, project: Path, card: Path, prompt_file: Path, **_) -> Command:
    rules = project_rules_note(project)
    handoff = (f"Work this card by hand: open {project} in your agent ({r.provider}, model {r.model}) "
               f"and send it:\n\n  Read {project / prompt_file} and follow it: it is your role and its "
               f"rules. {rules + ' ' if rules else ''}{card_message(project / card)}\n\n"
               f"roster waits until the card says done or blocked.")
    return Command([sys.executable, "-I", "-c", MANUAL_WAITER, str(project / card), str(MANUAL_POLL),
                    str(MANUAL_SETTLE), handoff], handoff=handoff)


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
    # a worker reads the project's CLAUDE.local.md, and with it the main session's guide; this
    # mark lets roster refuse to start workers from inside one
    env[WORKER_MARK] = "1"
    return env


def render(cmd: Command) -> str:
    """How --dry-run shows a command: copy-pasteable, references left as "$NAME"."""
    if cmd.request:
        return http_call.render_request(cmd.request)
    if cmd.handoff:
        return f"(by hand) {cmd.handoff}"
    parts = []
    if cmd.env_unset or cmd.env_set:
        parts.append("env")
        parts += [f"-u {name}" for name in cmd.env_unset]
        parts += [f'{k}="{v}"' if v.startswith("$") else f"{k}={shlex.quote(v)}"
                  for k, v in cmd.env_set.items()]
    parts.append(shlex.join(cmd.argv))
    line = " ".join(parts)
    return f"{line}  < stdin: {cmd.stdin_note}" if cmd.stdin_note else line
