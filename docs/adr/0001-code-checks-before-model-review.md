# 0001. Check with code before spending a model review round

- Status: Accepted
- Date: 2026-11-26

## Context

Measured on the event log (4,302 turns, 10/10 to 25/11/2026): the plan critique asked for fixes in 81%
of rounds (671 P1), the judgment card review asked for fixes in 27% (1,579 P2), and the main session
fixed things by hand 361 times. Rereading about 1,400 findings from two multi-repo projects showed that
some repeat in patterns a machine can catch: two cards own the same file without `after:`, the final
check does not run after every dev card, a DoD greps the whole `git diff`, an evidence script lacks
`pipefail` so it cannot fail, project command rules (`docker` without `env -u`, `kubectl` without
`--context`). Each such mistake costs one model round to find and another to fix; adding one more line
of rules in prose to the prompt does not stop the next one.

This follows "Code over prose": a mistake that needs fixing a second time is stopped at the lowest
layer that can (design, lint/test/hook, and only then prose).

## Decision

- Before the critique, roster checks the plan itself (`runner.plan_problems`): `after:` order (`owns`
  overlap, final check, cycles), the text of each card (missing Goal/DoD, a diff grep that does not
  filter `^+`, the project's `plan_rules`, a copy of `## Definitions`). The results go into the critique
  card as findings, and roster prints a warning when the card concerned runs.
- After each dev card, in the same pass as `limits`, roster runs the project's `checks` (`.roster.json`)
  on each repo the card changed, checks that scripts in `evidence/<card>/` stop at the first error, and
  checks that the evidence folder the card owns is not left empty. Findings go back to that same worker
  once, and do not count as a fix round.
- The reviewer reads the evidence before the diff.
- Checks specific to one project live in the project (scripts in the project, `checks`, `plan_rules`);
  roster keeps only the checks that hold for every project.

## Consequences

- Each mistake the machine catches no longer costs a review round; the cost is the time to run checks
  after each card (bounded by each check's `timeout`).
- A check that reports wrongly makes the worker fix something that is not wrong. So add a check only
  when the mistake has already repeated and the false reports have been measured on existing code (for
  example, one set of `plan_rules` was dropped because valid DoDs use `env -u … docker run` and
  `go test -count=50`).
- A plan with circular `after:` used to make roster recurse until it crashed; the plan check now
  reports it as a finding.
