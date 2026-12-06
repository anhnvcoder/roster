# 0004. Unanswered lead questions hold every card of the plan

- Status: Accepted
- Date: 2026-12-04

## Context

The lead was already told "ambiguity that changes what gets built is a blocker, not an assumption", but
11 lead cards of earlier runs all ended `done` with 5–26 lines of questions or `Assumed:` in Blockers.
Answers came after the dev cards were already written; one run answered over two days and once
replaced every earlier answer; the first critique round of all 4 runs read closely was `revise`. No
code held dev cards back while questions were open: there was only the instruction in `session.md`.

## Decision

- The lead writes each decision that is the user's as one `- Q<n>: … — recommended: …` line under
  Blockers / Questions, asking in layers (a question that depends on an open one waits for a later
  turn). If an answer changes the set of cards or `owns`, it does not write dev cards yet and stops
  `blocked`; otherwise it writes the cards per the recommendation and the question names the cards it
  touches.
- The main session asks the user in rounds before the critique and writes `- A<n>: …`.
- `roster run` refuses the run's dev and tester cards while a `Q<n>` has no `A<n>`.
  `--skip-plan-review` does not lift it: the way out is to write `A<n>` ("as recommended").

## Consequences

- A plan with open decisions costs one more lead turn when an answer changes the set of cards; in
  return, dev cards are written after the decisions are settled, with less rewriting and fewer
  `revise` critique rounds caused by ambiguity.
- The gate only checks the form (every Q has an A), not whether the answer is right or wrong.
- `Assumed:` lines are not held: the lead is still bound by the rule "an assumption that changes what
  gets built is a question".
- Free-form questions from old runs ("Q1 (card 70, …)") do not match the `Q<n>:` form, so runs in
  progress are not blocked.
- The critique (`roster review <lead>`) is not blocked by code; the order of answering before the
  critique lives in `session.md`.
