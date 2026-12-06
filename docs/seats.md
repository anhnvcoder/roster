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
(applies to every later command) or adds a flag to exactly one command. Without any of the phrases below,
roster uses only `claude-sub`.

| You say | The main session does |
|---|---|
| "use the API" | `run.json` = profile `claude-api` (costs money on the paid key) |
| "back to sub", "drop the API", "drop the gateway" | delete `run.json` |
| "use the gateway" | `run.json` = the gateway's profiles in the machine's private config, for example `["gw-claude", "gw-codex"]` ([providers](providers.md#machine-only-config)) |
| "use the gateway, fall back to sub on errors" | `run.json` = `["gw-claude", "gw-codex", "claude-sub"]` |
| "let the gateway do the legwork" | the project's profile for that (junior and mid cards through the gateway) |
| names a profile in the project's `.roster.json` | that profile goes into `run.json` |
| "this card uses the API" | `--provider claude-api` for that command only |
| "this card / this review / the lead uses the gateway's codex" | `--engine codex --provider gw-codex --model sol` for that command only |
| "only codex reviews", "review with codex only" | `run.json` has `"review": "codex-sub"`: cards still follow the run's profile, every review (plan, card, final) sits on `codex-sub`'s review seat for its level; other profiles work too (`"review": "gw-codex"`, `"review": "claude-api"`) |
| "review with agy", "codex is out of quota, review with Neon" | `run.json` has `"review": "agy"` and `agy` is in the project's `allow_providers` (edit it when no card is running): every review (plan, card, final) runs Gemini 4 Neon high through agy |
| "every review of the project uses the API" | `.roster.json` has `"review_profile": "claude-api"` (edit it between two runs): every run without `review` in `run.json` reviews on that profile |
| "plan and review on Codex, code on agy" | `run.json` has a mix: `{"profile": {"plan": "codex-sub", "work": "agy", "review": "codex-sub"}}` ([mixing profiles](providers.md#mixing-profiles)) |
| "lite", "low on quota", "run it cheap" | `run.json` has `"lite": true`: same profile, every seat one effort lower, more pattern reviews, at most two plan critiques ([lite](lite.md#lite-runs)) |
| "final review only", "skip per-card reviews" | `run.json` has `"card_reviews": "security"` ([review](review.md#short-on-time-or-quota)) |
| "review with Fable" | `roster review <card> --model fable` |
| "add an Astra advisor", "review the plan with both Fable and Astra" | `roster review <lead card> --also codex-sub` (through the gateway: `--also gw-codex`) |
| "cross review with codex", "add a codex reviewer" | `roster review <dev card> --also codex-sub` for the card you name; with no card named, the `security` cards |
