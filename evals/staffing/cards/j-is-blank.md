---
id: j-is-blank
role: dev
status: todo
attempts: 0
owns:
  - src/utils/strings.ts
  - src/utils/strings.spec.ts
---
# j-is-blank

## Goal
Add `isBlank(text: string): boolean` to `src/utils/strings.ts`, true for empty or whitespace-only text, with unit tests.

## Edge cases
- '' and '  \n' are blank; ' a ' is not.

## Definition of Done
- [ ] Unit tests for the edge cases pass.
