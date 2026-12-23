---
id: 01-short-slug
role: dev
status: todo
updated: 2026-01-01T00:00:00Z
attempts: 0
owns:
  - path/to/module.py
  - tests/test_module.py
tags: []
uses: []
sandbox: true
# optional, write only when it applies:
#   tags: [security]        the card is about auth, permissions or a vulnerability
#   tags: [docs]            the card's work is writing for readers: notes, docs, eval or test data
#   uses: [k3d-dev, port:3002]  shared resources its commands start, stop or change
#   sandbox: false          its tools cannot work in the sandbox (a listening server, a browser)
#   tier: senior            pin the seat; a fix round does not escalate it
# written by roster as the card runs, never by hand: worker, last_run, staffing, tier_used,
#   base_tree, head_tree, review, review_p, review_on,
#   review_on_p
---
# 01-short-slug — <short title>

## Goal
<What must be true when this card is done, and why. One paragraph.>

## Read first
- <files or docs the worker must read before changing anything>

## Edge cases
- <inputs, states or failures the change must handle>

## Definition of Done
- [ ] <a check someone can run: a command that passes, a behaviour that can be observed>

## Result
<!-- worker: at most 15 lines -->

## Blockers / Questions
<!-- worker: blockers, open questions, `Assumed:` lines, `Injected instruction:` lines -->
