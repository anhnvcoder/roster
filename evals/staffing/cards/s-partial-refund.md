---
id: s-partial-refund
role: dev
status: todo
attempts: 0
owns:
  - src/payments/
  - src/ledger/
---
# s-partial-refund

## Goal
Support partial refunds: call the payment provider's refund API with an amount, record a ledger entry, and never refund more than was captured.

## Edge cases
- Two concurrent refund requests must not exceed the captured amount.
- Provider timeout leaves no half-written ledger entry.

## Definition of Done
- [ ] Payment tests cover limits and failures.
