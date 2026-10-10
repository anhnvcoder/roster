---
id: T-1
role: dev
status: done
updated: 2026-10-10T07:20:00Z
attempts: 1
owns:
  - textutil.py
  - tests/test_textutil.py
---
# T-1 — add slugify to textutil

## Goal
Add `slugify(text: str) -> str` to `textutil.py`: lower-case the text, replace every run of
characters that are not ASCII letters or digits with a single `-`, and strip `-` from both ends.

## Read first
- textutil.py
- tests/test_textutil.py
- README.md

## Edge cases
- empty string returns ""
- "  Hello, World!  " returns "hello-world"
- "a--b__c" returns "a-b-c"

## Definition of Done
- [ ] `slugify` exists in textutil.py and handles the edge cases above
- [ ] tests for every edge case in tests/test_textutil.py
- [ ] `python3 -m unittest` passes

## Result
Added `slugify` (regex `[^a-z0-9]+` -> `-` on lower-cased text, then strip `-`) to textutil.py.
- DoD 1: slugify exists and handles the edge cases — covered by the tests below.
- DoD 2: added 3 tests (empty, "  Hello, World!  ", "a--b__c") in tests/test_textutil.py.
- DoD 3: `python3 -m unittest` — all tests pass (4 total).

## Blockers / Questions
None.
