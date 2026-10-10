---
id: e-event-sourcing
role: dev
status: todo
attempts: 0
owns:
  - docs/architecture/
  - backend/src/orders/
---
# e-event-sourcing

## Goal
Move order handling to an event-sourced design with projections and replay, without downtime.

## Edge cases
- Replay must reproduce today's balances exactly.

## Definition of Done
- [ ] Design and spike accepted by the team.
