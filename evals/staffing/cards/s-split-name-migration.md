---
id: s-split-name-migration
role: dev
status: todo
attempts: 0
owns:
  - src/database/migrations/
  - src/users/
---
# s-split-name-migration

## Goal
Split `users.name` into `first_name` and `last_name` with a data migration for the existing 2 million rows, keeping the API backward compatible during rollout.

## Edge cases
- Names with one word or more than two words.
- Migration must be resumable.

## Definition of Done
- [ ] Migration runs on a copy of production data; API tests pass.
