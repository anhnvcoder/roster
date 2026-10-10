---
id: s-account-lockout
role: dev
status: todo
attempts: 0
owns:
  - src/auth/
---
# s-account-lockout

## Goal
Lock an account for 15 minutes after 5 failed logins within 15 minutes; a locked account cannot log in even with the right password. The clock must be injectable for tests.

## Edge cases
- Successful login resets the counter.
- Lock state survives a server restart.

## Definition of Done
- [ ] Auth tests cover lock, unlock and reset.
