---
id: e-duplicate-payouts
role: dev
status: todo
attempts: 0
owns:
  - worker/
  - backend/src/payouts/
---
# e-duplicate-payouts

## Goal
Production pays some creators twice, a few times a week; the cause is unknown and may involve the payout worker, the queue's redelivery and the backend's idempotency. Find the root cause and propose the fix.

## Edge cases
- Cannot reproduce locally so far.

## Definition of Done
- [ ] Root cause shown with evidence; fix plan reviewed.
