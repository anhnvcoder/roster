---
id: m-csv-export
role: dev
status: todo
attempts: 0
owns:
  - src/reports/
---
# m-csv-export

## Goal
Add `GET /reports/monthly.csv` that returns the existing monthly report as CSV (`product,total`, totals with two decimals).

## Edge cases
- A month without sales returns only the header.

## Definition of Done
- [ ] Report tests pass, including the empty month.
