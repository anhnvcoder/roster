# 0005. Profiles are ways in; lite and mixes compose them

- Status: Accepted
- Date: 2026-12-06

## Context

`roster.json` had grown to nine profiles. The event ledger (about 5,100 worker runs since 2026-10-10) showed
four of them (`fable`, `ext`, `openrouter`, `claude-agy`) had never run in any project, and `ext` did not do
what it said: it changed only the untiered dev seat, so every card the tier staffing placed still ran on
Claude. Each new combination (Claude plans and agy builds, Codex plans and agy builds) meant copying about
20 lines of seats. `lite` was a profile too, so it lowered only Claude seats: a ChatGPT-only or Gemini-only
user had no way to spend less.

## Decision

- A shipped profile is one way in: `claude-sub`, `claude-api`, `codex-sub`, `agy`. `fable`, `ext` and the
  `openrouter` profile are gone (the `openrouter` provider stays for Jev).
- A mix seats each part of a run on a profile: `{"plan": …, "work": …, "review": …}`, and one work tier may
  sit apart (`"tiers.expert": …`). Each seat takes that profile's models, efforts and fallbacks. A mix can be
  written in place of a profile name in `.roster.json` or `run.json`. `claude-agy` is the one shipped mix:
  Claude plans, reviews and takes the expert tier; agy does junior to staff and the tester.
- `lite` is a switch (`"lite": true`) any profile or mix takes: every seat one effort lower, the gate's
  `lite_threshold` (0.7), at most two plan critiques, no final review for three dev cards or fewer.

## Consequences

- Who works (a profile or a mix) and how thoroughly (lite or not) are chosen apart, so any plan a user holds
  gets every combination without a new profile.
- Only `tiers.<tier>` exists for single seats; a single review level on another profile still needs a
  project profile with `extends` and `overrides`, until a run shows the need.
- A run on a mix spends from several plans at once; the run's README shows the share per engine.
- A seat keeps its engine's limits: a work tier on agy has no write sandbox and no git deny.
