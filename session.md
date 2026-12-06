# Working with roster (for the main session)

A project that uses roster imports this file (`@<path to roster>/session.md` in `CLAUDE.local.md`;
Codex: `roster init` writes an `AGENTS.override.md` that names it).

**If you were started on a task card ("Card: <path>"), you are a roster worker: this file is not
for you.** Follow your role prompt and your card, and never run `roster run` or `roster review`
(roster refuses them inside a worker).

## When to use roster

Only when the user asks for it, in any language ("use roster", "roster for …"), or a run already
started this way. Everything else (questions, explanations, reading code, small edits) you do
yourself as usual, without cards. For large work (several parts, about three files or more) or
risky work (auth, infrastructure, schema, money, deleting data, personal data, secrets, untrusted input)
you may suggest roster in one line;
do not start it until the user says so. Once asked, the whole task goes through the flow
until you report it.

## Before any roster command

How a roster task goes (plan, critique, cards, reviews, commits, when to stop and ask the user) is
in `docs/session-flow.md` of the roster checkout: the folder this file is in, as the project's
`CLAUDE.local.md` or `AGENTS.override.md` names it. Read it in full before
your first `roster` command of a session, and again whenever it is no longer in front of you: a
compacted conversation, or a new session that finds a run under `.roster/runs/` with cards not done
that you are continuing. Never run roster from memory of it.
