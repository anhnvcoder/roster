# Security

## Reporting a vulnerability

Please report security problems privately through GitHub's
[private vulnerability reporting](https://github.com/anhnvcoder/roster/security/advisories/new)
for this repository, not in a public issue. Include what you ran, what happened and what you
expected. You should get an answer within a week.

## What roster trusts

roster starts coding agents (Claude Code, Codex, the Antigravity CLI `agy`, pi) as separate
processes and lets them work without a human approving each step. Know what that means before
you use it:

- A worker runs with the permissions of your user. Claude workers run in `bypassPermissions` mode,
  inside Claude Code's shell sandbox unless a project, profile, role or card turns it off. Codex
  runs in its own `workspace-write` sandbox, agy's `--sandbox` only restricts its terminal, and pi
  has no sandbox (see [docs/workers.md](docs/workers.md)).
- Claude workers are denied the git commands that change history or the index; other engines are
  told so in their prompt. For every engine, roster fails a card that moved HEAD or changed files
  outside the paths it owns. These are checks after the fact, not a security boundary: run roster
  only on code and machines where an agent acting as you is acceptable.
- API keys stay in the environment variables your config names (`key_env`): roster hands them to a
  worker by reference (`$NAME`) and never writes their values to cards, logs or the event log.
  What a worker prints is up to the worker. Keep machine-only providers in
  `~/.config/roster/roster.json`, not in a project's `.roster.json`.
- roster sends a project's code only to the providers in its `allow_providers` (`roster init`
  writes the list into `.roster.json`). The logs in a project's `.roster/` hold the workers' whole
  sessions: keep `.roster/` out of git.
