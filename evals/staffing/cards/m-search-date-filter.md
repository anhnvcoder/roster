---
id: m-search-date-filter
role: dev
status: todo
attempts: 0
owns:
  - src/search/
---
# m-search-date-filter

## Goal
Add optional `from` and `to` date filters to `GET /search`, inclusive, in the user's timezone.

## Edge cases
- `from` after `to` returns 400.
- Missing timezone defaults to Asia/Tokyo.

## Definition of Done
- [ ] Search tests cover both bounds.
