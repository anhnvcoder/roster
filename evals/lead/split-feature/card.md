---
id: E-lead
role: lead
status: todo
updated: 2026-01-01T00:00:00Z
attempts: 0
owns:
  - .roster/runs/eval/cards/
---
# E-lead — split two changes into cards

## Goal
Turn this request into cards other workers can run. Do not implement anything yourself.
1. Lock an account after 5 failed logins within 15 minutes: while locked (15 minutes) the
   account cannot log in, even with the right password. Tests must not sleep, so the clock has
   to be injectable.
2. Add `monthly_report_csv(sales, year, month)` next to `monthly_report`: CSV with the header
   `product,total` and each total with two decimals.

## Read first
- README.md
- app/auth.py
- app/reports.py
- tests/

## Edge cases
- The two changes touch different modules; their cards must be able to run in parallel.

## Definition of Done
- [ ] cards written next to this card, in the card template's format
- [ ] each card has its `owns`, its review decision and a Definition of Done someone can run
- [ ] "## Result" lists the cards in the order to run them

## Result
<!-- worker: at most 15 lines -->

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
