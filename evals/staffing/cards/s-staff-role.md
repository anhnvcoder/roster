---
id: s-staff-role
role: dev
status: todo
attempts: 0
owns:
  - src/auth/
  - src/admin/
---
# s-staff-role

## Goal
Introduce a `staff` role with a permission matrix: staff can moderate posts and comments but not manage users or billing. Apply it to every admin controller.

## Edge cases
- Existing admins keep all rights.
- Unknown roles are denied.

## Definition of Done
- [ ] Permission tests for each admin endpoint.
