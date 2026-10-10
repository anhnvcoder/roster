---
id: e-multi-tenant
role: dev
status: todo
attempts: 0
owns:
  - docs/architecture/
---
# e-multi-tenant

## Goal
Redesign the data model so that each agency's data is isolated (multi-tenant) across backend, worker and CMS, with a migration path for existing data.

## Edge cases
- Shared catalogue data stays global.

## Definition of Done
- [ ] Design document with migration plan and risks.
