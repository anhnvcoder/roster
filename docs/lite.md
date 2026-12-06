# Using roster on a small budget

roster is thorough: every card gets a review, every plan a critique, every run a final review. That is
where its time and quota go. Figures from 3,443 worker runs (2026-11 to 2026-12):

| Role | Share of cost | Share of time |
|---|---|---|
| dev | 52% | 58% |
| card review | 20% | 21% |
| plan critique | 11% | 6% |
| lead | 7% | 5% |
| final review | 6% | 3% |
| tester | 4% | 8% |

The reviews earn their share: plan critiques asked for changes in 82% of rounds, final reviews in 65%,
card reviews in 27%. Even the cards the review gate rated least risky (p under 0.2) had changes asked
in 20% of cases. So, when time or quota is short, cut the amount of work you send through roster, not
the reviews.

## When not to use roster

Use one agent directly for:

- a change of one or two files;
- a bug whose cause you already know;
- a config or wording change.

Each roster card costs at least one dev run and one review run, on top of the plan and its critique.
roster pays off when the work has several parts, runs in parallel, or carries risk (security, data,
migrations).

## Lite runs

`"lite": true` in `.roster.json` (every run) or in a run's `run.json` (that run only). It works under every
profile (`claude-sub`, `codex-sub`, `agy`, your own), so a ChatGPT-only or Gemini-only user gets it too:

```json
{ "profile": "codex-sub", "lite": true }
```

| What | Default | Lite |
|---|---|---|
| Effort of every seat (lead, critique, dev tiers, tester, reviews) | as the profile seats it | one step lower: xhigh → high, high → medium, medium → low; same models. An effort you name with `--effort` stays |
| Gate | judgment review from p 0.5 | from p 0.7 (`gate.lite_threshold`): more cards get the cheaper pattern review |
| Plan critique | refuses a fourth round while it still asks for changes | refuses a third one; you decide (accept the findings, split the plan, or `--another-round`) |
| Final review | every run except one card or two pattern cards | also not for a run of three dev cards or fewer |

Lite keeps what earns most: every card is still reviewed, security cards and the final check too, and
every check roster makes in code still runs.

If you also hold a Google AI Pro plan, `claude-agy` moves dev (all but the expert tier) and tester to agy (Gemini), so the work
that costs the most comes out of the Gemini quota instead of the Claude one; lite works with it too.

## Other settings

| Change | Saves | Gives up |
|---|---|---|
| Plan 3 to 6 cards per run; split bigger work into several runs | reviews, a shorter final review | you split the work yourself |
| Leave P2 findings for later instead of `roster followup` | one dev card and its review | small debts stay |

## Your own time

Cards whose `owns` do not overlap run side by side. You are needed at three points only: answering the
plan's questions (`Q<n>` lines), doing `human` cards (paid runs, logins, cloud commands), and reading the
run's `README.md` at the end. Each card shows what it spent in its `last_run` field, and the README adds
up the run: time, money and the share of each subscription's 5-hour and weekly windows.
