# Who sits in which seat

A **seat** is one job in a run (the lead, a reviewer at one level, dev at one tier) with the engine, model and
effort that do it. The source of truth is `roster.json`; `roster doctor` (and `roster init`) prints the seats
for the actual project and profile in use. The tables below show the shipped `claude-sub` (the default) and
`codex-sub` profiles.

Terms used below:

- **Tier:** how hard a dev or tester card is, from `junior` through `mid`, `senior` and `staff` to `expert`.
  Each tier has its own seat.
- **Jev:** a small model that answers typed questions with a probability. It picks a card's tier before the
  card runs and, as the **gate**, reads the finished diff to set the review level ([Jev](jev.md)).
- **Judgment / pattern review:** a judgment review (strong model) is for risky changes; a pattern review
  (cheaper model) is for changes that follow existing patterns ([review](review.md)).
- **P0 / P1 / P2:** the severity of a review finding: P0 a security hole, data loss or an outage; P1 behaviour
  that differs from the card; P2 maintainability. P0/P1 must be fixed before going on.

## Each step of a run

```
                     claude-sub (default)    codex-sub
You: "use roster for …"
 │
 ▼  main session writes the lead card
① lead               Opus 5.5 high           Sol 6.2 high      reads the code, splits the work into dev cards
 │
 ▼  plan has ≥ 3 cards, or a card that needs judgment / is tagged security
② advisor            Fable 5.2 high          Astra 6.3 high    approve | revise
                     + advisors of other profiles when you ask (--also <profile>), in parallel
 │
 ▼  main session fixes the cards from the findings
③ STOP               you approve the plan
 │
 ▼  each dev card; cards that do not wait on each other run in parallel, at most 3
④ Jev picks the tier Jev 1.13 (both)                           security card or review: judgment: at least senior
  dev   junior       Haiku 5.5 medium        Luna 6 high
        mid          Sonnet 5.5 high         Terra 6.1 high
        senior       Opus 5.5 high           Sol 6.2 high
        staff        Opus 5.5 xhigh          Sol 6.2 xhigh
  gate               Jev 1.13 (both)                           reads the diff → judgment | pattern
 │
 ▼
⑤ reviewer security  Opus 5.5 xhigh          Astra 6.3 xhigh
           judgment  Opus 5.5 high           Sol 6.2 high
           pattern   Sonnet 5.5 high         Terra 6.1 high
                     + reviewers of other profiles when you ask (--also <profile>), one after another
 │
 ├─ approve ─────────────────────────────────▶ ⑦
 ▼  changes-requested
⑥ fix round          reruns the dev card one tier higher, then reviews again; at most 2 rounds
        expert       Fable 5.2 high          Astra 6.3 high    reached only through a fix round
                     (security card: Opus 5.5 xhigh)
 │
 ▼  every card that changes code is approved
⑦ final review       Opus 5.5 xhigh          Astra 6.3 xhigh   the whole run as one block: between the cards
                     P0/P1 → extra round (with the P2s worth fixing), reviewed as usual
 │
 ▼
⑧ report             roster status: who worked, tier, review, time, cost, P2s left → you decide to commit
                     roster retro: which bugs were seen in earlier runs → proposes a check instead of a rule
```

- The default is the `claude-sub` column. The `codex-sub` column applies when the run uses that profile
  (`.roster.json`, `run.json` or `--profile`; codex must be logged in to ChatGPT).
- A Claude provider you declare yourself (for example a gateway) staffs seats like the
  Claude column; a codex provider of your own like the codex column. Only the way in differs.
- `agy` seats the lead, the advisor and every review on Gemini 4 Neon high (security and final reviews
  xhigh); dev `junior` on Hydrogen medium, `mid` on Hydrogen high, `senior` on Neon high, `staff` and
  `expert` on Neon xhigh. `claude-agy` seats the plan and the reviews like the Claude column, dev and
  tester on agy, and only the `expert` tier and the cards tagged `docs` on Claude ([mixing profiles](providers.md#mixing-profiles)).
- A lite run keeps these models and lowers each effort one step ([lite](lite.md#lite-runs)).
- Without Jev (no `OPENROUTER_API_KEY`, or the project does not allow `openrouter-decisions`): dev and tester
  cards start at tier `mid` (`senior` for a `security` card or one marked `review: judgment`), and the review
  level follows the card's `review:` line.
- A small plan (at most two cards, none needing a judgment review) skips ② and ⑦, and a run of one card
  skips ⑦: each card's own review covers it.

## Seat table

| Seat | `claude-sub` | `codex-sub` |
|---|---|---|
| lead | Opus 5.5 high | Sol 6.2 high |
| advisor (plan critique) | Fable 5.2 high | Astra 6.3 high |
| reviewer judgment | Opus 5.5 high | Sol 6.2 high |
| reviewer pattern | Sonnet 5.5 high | Terra 6.1 high |
| reviewer security (a card tagged `security`, or one the gate sent to judgment for `auth`, `privacy`, `secrets` or `untrusted`) | Opus 5.5 xhigh | Astra 6.3 xhigh |
| end-of-run review (`final`) | Opus 5.5 xhigh | Astra 6.3 xhigh |
| dev/tester junior | Haiku 5.5 medium | Luna 6 high |
| dev/tester mid | Sonnet 5.5 high | Terra 6.1 high |
| dev/tester senior | Opus 5.5 high | Sol 6.2 high |
| dev/tester staff | Opus 5.5 xhigh | Sol 6.2 xhigh |
| dev/tester expert | Fable 5.2 high | Astra 6.3 high |
| dev/tester without a tier (a command names `--engine`, `--provider` or `--model`) | Sonnet 5.5 high | Terra 6.1 high |
| card or plan tagged `security` whose seat is Fable | Opus 5.5 xhigh | (unchanged) |

## Why it is like this

- **The strongest model only where it is needed most.** Anthropic advises starting with Opus 5.5, raising
  effort before changing models, and moving up to Fable 5.2 only when Opus at xhigh/max is still not
  enough. So Fable sits only on `expert` (a card that already failed on Opus xhigh) and `advisor`.
- **The same on the OpenAI side:** Sol 6.2 is close to Astra and cheaper; Astra for the hardest work,
  Terra 6.1 for ordinary work, Luna for clear-cut work.
  - Equivalent pairs: Luna ↔ Haiku, Terra ↔ Sonnet, Sol ↔ Opus, Astra ↔ Fable.
  - API price (1M tokens in/out): Luna $0.10/$0.50, Terra 6.1 $1/$5, Sol 6.2 $2/$10, Astra 6.2 $8/$40.
    Through a ChatGPT plan it counts against the quota; Astra 6.3 (same API price) gets about 3 times
    Astra 6.2's plan usage, so it takes the final and security reviews.
- **Put the strength into checking:** the advisor and the security review get the highest model or effort;
  the workers get just enough, and a failure makes the fix round raise the tier on its own.
- **Fable stays off security work:** Fable has a cybersecurity filter that easily moves a request to Opus
  mid-way, which is hard to predict in a worker running unattended. The rule lives in `model_guards`
  ([config](config.md#rosterjson-shared)); a command that names `--model fable` outright lifts it.

## Fallback when a model cannot do the work

Out of quota, rate limit, a model or API error, a refusal: roster switches to the fallback step within
that same run. A fallback is not a fix round.

- Claude: Fable → Opus → Sonnet, Opus → Sonnet, Haiku → Sonnet. On a Claude plan Fable may use at most half
  of the weekly limit, inside it; Claude Code reports only the whole week, so a Fable seat that hits its
  own cap falls back to Opus while `claude week` still shows room.
- Codex: Astra → Sol, Sol → Terra → Luna, Terra ↔ Luna.
- agy: none (its models share one quota).
- When `profile` is a list (`["claude-sub", "agy"]`), the next profile's seat comes after the
  whole chain ([fallback profiles](providers.md#fallback-profiles)).

## Changing who works, in words

You can change it at any time in the session: the main session writes `.roster/runs/<run>/run.json`
(applies to every later command) or adds a flag to exactly one command. Without any such words, roster
uses the project's profile (`claude-sub` unless `.roster.json` names another). The phrases it acts on, and
what each one sets, are in [who-works.md](who-works.md): one table, read by the main session and by you.
