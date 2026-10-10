# Working with roster (for the main session)

Include this file from a CLAUDE.md with `@~/Dev/anhnv/tools/roster/session.md` when a project
uses roster. You orchestrate; roster workers do the roles (lead, dev, reviewer, tester).

## Giving work

- Work goes out only as a task card, never as chat. Write cards from
  `~/Dev/anhnv/tools/roster/templates/card.md` to `.roster/runs/<run-id>/cards/<id>.md`, with
  `owns` listing exactly the paths the card may change. Add `tags: [security]` to any card about
  authentication, IAM, vulnerabilities or attack surface.
- Large or unclear requests go to the lead first: one `lead` card whose Goal is the request. The
  lead writes the dev cards and says which ones need a judgment review.
- Run a card with `roster run <role> <card>`. It prints one line; the card is the result. Read
  the card's Result and Blockers, never trust the worker's reply over the card.
- `.claude/agents/roster-<role>.md` exist only for roles on the subscription. Prefer
  `roster run` anyway: it logs the run, enforces `owns` and counts attempts.
- Dev and tester cards are staffed per card: roster seats each on a tier (junior to expert)
  picked by Jev, or on the `tier:` the card names, and moves a card one seat up by itself each
  time it comes back for a fix. Name a tier only when you know better; a named tier is never
  moved.
- When a dev card ends `done`, roster asks the review gate (Jev) about its diff and writes
  `review: judgment|pattern` into the card. Review accordingly: `judgment` → `roster run reviewer
  <card>`; `pattern` → `roster run reviewer <card> --model sonnet`. When the summary says the gate
  was skipped (a client project that does not allow the gate's provider, no key), use the review
  decision the lead wrote in the card's Goal.

## Task records

Workers do not keep plans, reports, implement logs, delegation files or memory notes; their
card's Result is their record. Keeping the project's task records (for example Acme's
`plans/reports/<KEY>/implement.md` or `customer-memory/`) is your job, from the cards' Results,
following the project's own rules. Put such a path in a card's `owns` only when that card is
meant to write it.

## When to stop and ask the user

- After the lead's split, before running any dev card: show the cards and the review decisions.
- A card ends `blocked` with a question, or lists an `Assumed:` that changes the result.
- `roster run` exits 3: the card has used its two fix rounds. Do not create a new card to get
  around it.
- The summary says `OUTSIDE owns`, or a reviewer returns `changes-requested` for the second time
  on the same work.
- Before any commit or push.

## Fix rounds

A failed or rejected card may run again at most twice (roster refuses the fourth run). Before a
second round, check whether the failure repeats the first one; if it does, stop and ask instead
of spending the round. A fallback to another model inside one run is not a fix round.
