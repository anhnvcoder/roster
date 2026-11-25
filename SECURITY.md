# Security

## Reporting a vulnerability

Please report security problems privately through GitHub's
[private vulnerability reporting](../../security/advisories/new) for this repository, not in a
public issue. Include what you ran, what happened and what you expected. You should get an answer
within a week.

## What roster trusts

roster starts coding agents (Claude Code, Codex, Antigravity) as separate processes and lets them
work without a human approving each step. Know what that means before you use it:

- A worker runs with the permissions of your user. Claude workers run in `bypassPermissions` mode,
  inside Claude Code's shell sandbox unless a project, profile, role or card turns it off. Other
  engines may have no sandbox at all (see `docs/workers.md`).
- roster blocks a worker's git commands that change history or the index, and fails a card that
  changed files outside the paths it owns. These are checks after the fact, not a security
  boundary: run roster only on code and machines where an agent acting as you is acceptable.
- API keys stay in the environment variables your config names (`key_env`): roster hands them to a
  worker by reference (`$NAME`) and never writes their values to cards, logs or the event ledger.
  What a worker prints is up to the worker. Keep machine-only providers in
  `~/.config/roster/roster.json`, not in a project's `.roster.json`.
