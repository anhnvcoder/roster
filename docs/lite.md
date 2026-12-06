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

## Profile `lite`

In `.roster.json`:

```json
{ "profile": "lite" }
```

| Seat | `claude-sub` (default) | `lite` |
|---|---|---|
| lead, advisor | opus high, plan critique fable high | opus medium |
| dev, tester | haiku · sonnet high · opus high · opus xhigh · fable high (junior → expert) | haiku · sonnet medium · sonnet high · opus medium · opus high |
| card review | judgment opus high, pattern sonnet high | judgment opus medium, pattern sonnet medium |
| security review | opus xhigh | opus high |
| final review | opus xhigh | opus medium |

Everything else (checks, gate, quota records, fix-round escalation) works as in the default.

If you also hold a Google AI Pro plan, `claude-agy` moves dev and tester to agy (Gemini), so the work
that costs the most comes out of the Gemini quota instead of the Claude one.

## Other settings

| Change | Saves | Gives up |
|---|---|---|
| Plan 3 to 6 cards per run; split bigger work into several runs | reviews, a shorter final review | you split the work yourself |
| Raise the gate's threshold: `"gate": {"threshold": 0.7}` in `.roster.json` (default 0.5); more cards get a pattern review (sonnet, about $0.44) instead of judgment (about $1.70) | about 4× per review moved | a pattern review still asks for changes on 18% of cards, but reads less deeply |
| Accept the plan after one or two critique rounds | about $3.40 per round | plan mistakes found later cost a code fix |
| Skip the final review on a run of 3 cards or fewer | about $6.50 | nobody reads the run as a whole; with so few cards the card reviews mostly cover it |
| Leave P2 findings for later instead of `roster followup` | one dev card and its review | small debts stay |

## Your own time

Cards whose `owns` do not overlap run side by side. You are needed at three points only: answering the
plan's questions (`Q<n>` lines), doing `human` cards (paid runs, logins, cloud commands), and reading the
run's `README.md` at the end. Each card shows what it spent in its `last_run` field, and the README adds
up the run: time, money and the share of each subscription's 5-hour and weekly windows.
