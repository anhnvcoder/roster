---
id: j-env-example
role: dev
status: todo
attempts: 0
owns:
  - .env.example
  - src/config/app.config.ts
---
# j-env-example

## Goal
Add `REPORT_TIMEZONE` (default `Asia/Tokyo`) to `.env.example` and read it in `src/config/app.config.ts` next to the existing settings.

## Edge cases
- Missing variable falls back to the default.

## Definition of Done
- [ ] `npm run typecheck` passes.
