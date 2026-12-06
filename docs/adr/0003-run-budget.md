# 0003. Each run can have a cap on cost and worker hours

- Status: Accepted
- Date: 2026-11-26

## Context

Some runs spent more than expected and no one stopped to ask: one infrastructure run went through 10
critique rounds, `gitops-split` had 19 critique turns. The cap on fix rounds (2) stops each card, not
the whole run.

## Decision

`run.json` can declare `budget: {"usd": N, "hours": H}`. Before each worker turn of the run, roster
adds up the run's cost and hours in the event log; once the cap is reached it refuses and tells the
main session to ask the user: raise the cap or stop the run.

## Consequences

- Turns without a price (Codex on a subscription plan) only add to hours; to count money, declare
  `prices` in `roster.json`.
- Without `budget` there is no cap, as before.
