---
id: s-oversell-race
role: dev
status: todo
attempts: 0
owns:
  - src/orders/
  - src/inventory/
---
# s-oversell-race

## Goal
Fix overselling: under concurrent checkouts the stock of limited items can go negative. Make the decrement atomic.

## Edge cases
- Last item bought by two users at once: exactly one succeeds.

## Definition of Done
- [ ] Concurrency test with 50 parallel checkouts.
