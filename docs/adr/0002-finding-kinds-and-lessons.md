# 0002. Findings have a kind; mistakes repeated across runs are grouped into lessons

- Status: Accepted
- Date: 2026-11-26

## Context

To know which mistakes should become checks (ADR-0001), you must know which mistakes repeat. The event
log only counts P0/P1/P2; findings are scattered across the review cards of each run. The first time
this was done, two agents had to read about 1,400 findings by hand.

## Decision

- Reviewers and advisors write the kind after the level: `P1 [concurrency] path:line — …`, chosen from
  a closed list (`security`, `data`, `concurrency`, `query`, `contract`, `logic`, `errors`, `test`,
  `docs`, `style`, `scope`, `ops`, and `plan-order`, `plan-dod`, `plan-card`, `plan-spec` for plans).
  The log records the number of findings by kind.
- `roster lessons` reads every review card of the project plus the main session's hand fixes; old
  findings without a kind get one guessed from their text. A kind with P0, P1 or hand fixes in two or
  more runs is a lesson, with examples and the usual way to stop it with code.
- `roster retro <run>` looks back at one run and names the kinds of mistakes already seen in earlier
  runs; the main session proposes checks instead of adding rules.

## Consequences

- The list of kinds is closed so it can be counted; an unknown kind is counted as `other`. Adding a
  kind means editing `events.LABELS`, the two role files and the table of fixes in `lessons`.
- Guessing the kind from raw text (English and Vietnamese keywords) is enough to see trends in old
  data, not enough to decide each finding; new data has the kind the reviewer wrote.
