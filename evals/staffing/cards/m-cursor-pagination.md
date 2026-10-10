---
id: m-cursor-pagination
role: dev
status: todo
attempts: 0
owns:
  - src/posts/
---
# m-cursor-pagination

## Goal
Add cursor-based pagination to `GET /posts` (`cursor`, `limit` max 50) in the posts controller, service and DTO, keeping the old offset parameters working for one release.

## Edge cases
- Invalid cursor returns 400.
- Last page returns no cursor.

## Definition of Done
- [ ] Existing e2e tests pass; new cases covered.
