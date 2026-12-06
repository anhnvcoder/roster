# Who sits in which seat

The source of truth is `roster.json`; `roster doctor` (and `roster init`) prints this table for the actual
project and profile in use. The tables below are for `claude-sub` (the default) and `codex-sub` at the time
of writing.

## Each step of a run

```
                     claude-sub (default)    codex-sub
You: "use roster for …"
 │
 ▼  main session writes the lead card
① lead               Opus 5.5 high           Sol 6.2 high      reads the code, splits the work into dev cards
 │
 ▼  plan has ≥ 3 cards, or a card that needs judgment / is tagged security
② advisor            Fable 5.2 high          Astra high        approve | revise
                     + advisors of other profiles when you ask (--also <profile>), in parallel
 │
 ▼  main session fixes the cards from the findings
③ STOP               you approve the plan
 │
 ▼  each dev card; cards that do not wait on each other run in parallel, at most 3
④ Jev ranking        Jev 1.13 (both)                           security card or review: judgment: at least senior
  dev   junior       Haiku 5.5 medium        Luna high
        mid          Sonnet 5.5 high         Terra 6.1 high
        senior       Opus 5.5 high           Sol 6.2 high
        staff        Opus 5.5 xhigh          Sol 6.2 xhigh
  gate               Jev 1.13 (both)                           reads the diff → judgment | pattern
 │
 ▼
⑤ reviewer security  Opus 5.5 xhigh          Sol 6.2 xhigh
           judgment  Opus 5.5 high           Sol 6.2 high
           pattern   Sonnet 5.5 high         Terra 6.1 high
                     + reviewers of other profiles when you ask (--also <profile>), one after another
 │
 ├─ approve ─────────────────────────────────▶ ⑦
 ▼  changes-requested
⑥ fix round          reruns the dev card one rank higher, then reviews again; at most 2 rounds
        expert       Fable 5.2 high          Astra high        reached only through a fix round
                     (security card: Opus 5.5 xhigh)
 │
 ▼  every card that changes code is approved
⑦ final review       Opus 5.5 xhigh          Sol 6.2 xhigh     the whole run as one block: between the cards
                     P0/P1 → extra round (with the P2s worth fixing), reviewed as usual
 │
 ▼
⑧ report             roster status: who worked, rank, review, time, cost, P2s left → you decide to commit
                     roster retro: which bugs were seen in earlier runs → proposes a check instead of a rule
```

- The default is the `claude-sub` column. The `codex-sub` column applies when the run uses that profile
  (`run.json` or `--profile`; codex must be logged in to ChatGPT).
- `claude-api` and a private gateway's Claude provider staff seats like the Claude column, a gateway's codex provider like the codex column; only
  the way in differs.
- Without Jev (missing key, or the project does not allow `openrouter-decisions`): dev runs on the role's
  default seat (Sonnet 5.5 high / Terra 6.1 high), and the review level follows the card's `review:` line.

## Seat table

| Seat | `claude-sub` | `codex-sub` |
|---|---|---|
| lead | Opus 5.5 high | Sol 6.2 high |
| advisor (plan critique) | Fable 5.2 high | Astra high |
| reviewer judgment | Opus 5.5 high | Sol 6.2 high |
| reviewer pattern | Sonnet 5.5 high | Terra 6.1 high |
| reviewer security | Opus 5.5 xhigh | Sol 6.2 xhigh |
| end-of-run review (`final`) | Opus 5.5 xhigh | Sol 6.2 xhigh |
| dev/tester junior | Haiku 5.5 medium | Luna high |
| dev/tester mid | Sonnet 5.5 high | Terra 6.1 high |
| dev/tester senior | Opus 5.5 high | Sol 6.2 high |
| dev/tester staff | Opus 5.5 xhigh | Sol 6.2 xhigh |
| dev/tester expert | Fable 5.2 high | Astra high |
| dev/tester not yet ranked | Sonnet 5.5 high | Terra 6.1 high |
| card or plan tagged `security` whose seat is Fable | Opus 5.5 xhigh | (unchanged) |

## Why it is like this

- **The strongest model only where it is needed most.** Anthropic advises starting with Opus 5.5, raising
  effort before changing models, and moving up to Fable 5.2 only when Opus at xhigh/max is still not
  enough. So Fable sits only on `expert` (a card that already failed on Opus xhigh) and `advisor`.
- **The same on the OpenAI side:** Sol 6.2 is close to Astra and cheaper; Astra for the hardest work,
  Terra 6.1 for ordinary work, Luna for clear-cut work.
  - Equivalent pairs: Luna ↔ Haiku, Terra ↔ Sonnet, Sol ↔ Opus, Astra ↔ Fable.
  - API price (1M tokens in/out): Luna $0.10/$0.50, Terra 6.1 $1/$5, Sol 6.2 $2/$10, Astra 6.2 $8/$40.
    Through a ChatGPT plan it counts against the quota.
- **Put the strength into checking:** the advisor and the security review get the highest model or effort;
  the workers get just enough, and a failure makes the fix round raise the rank on its own.
- **Fable stays off security work:** Fable has a cybersecurity filter that easily moves a request to Opus
  mid-way, which is hard to predict in a worker running unattended. The rule lives in `model_guards`
  ([config](config.md)).

## Fallback when a model cannot do the work

Out of quota, rate limit, a model or API error, a refusal: roster switches to the fallback step within
that same run.

- Claude: Fable → Opus → Sonnet, Opus → Sonnet, Haiku → Sonnet.
- Codex: Astra → Sol, Sol → Terra → Luna, Terra ↔ Luna.

## Changing who works, in words

You can change it at any time in the session: the main session writes `.roster/runs/<run>/run.json`
(applies to every later command) or adds a flag to exactly one command. Without any such words, roster
uses only `claude-sub`. The phrases it acts on, and what each one sets, are in
[who-works.md](who-works.md): one table, read by the main session and by you.

