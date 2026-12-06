# Jev

Jev (`typesafe/jev-1.13`, pinned as `typesafe/jev-1.13-20260917`) is a small model that does not write text:
it only answers typed questions (yes/no, pick one) with a probability, through OpenRouter's Decisions API.
About 1 second and a few thousandths of a cent per call. roster uses it for two choices that would otherwise
be guesses: how strong a model a card needs (its **tier**), and how deep a review a finished change needs
(the **gate**). It is optional; [without Jev](#without-jev-and-the-data-sent-out) roster uses fixed rules.

## Where roster uses Jev

| Task | Sends | Asks |
|---|---|---|
| **Tiering a card** (dev, tester) before it runs | the whole card, cut at 60k characters | pick junior/mid/senior/staff by the descriptions in `staffing.choices`; asks twice in the same call with the order reversed, because Jev leans toward the option listed first; if they differ, takes the higher tier |
| **Gate** (a dev card that just finished `done`) | the card's own diff of the files it owns, cut at 60k characters | 9 yes/no questions: `auth`, `infra`, `schema`, `money`, `deletion`, `facts`, `privacy`, `secrets`, `untrusted` (runs an outside program on user data, parses files they upload); takes the highest probability |
| **Eval scoring** (`roster eval`) | the worker's Result and Blockers | one yes/no question per thing the case expects (for the reviewer: one per planted bug) |

A tier is the dev seat a card runs on, from the cheapest model to the strongest: `junior`, `mid`, `senior`,
`staff`, `expert` ([who sits in which seat](seats.md)). Around Jev's pick:

- Jev never picks `expert`: a card reaches it only by moving up in a fix round (a rerun after a review asked
  for changes, which raises the tier by one).
- Floors: a card tagged `security`, or one the lead marked `review: judgment`, runs at `senior` or above
  (`staffing.floor`, `staffing.review_floor`).
- A card that pins `tier:` skips Jev; so does a command given `--engine`, `--provider` or `--model`.
- A rerun after stopping `blocked` keeps the tier it had.

## Gate

- The gate writes `judgment` when the highest probability is 0.5 or above (`gate.threshold`), or 0.7 in a
  [lite run](lite.md#lite-runs) (`gate.lite_threshold`); otherwise `pattern`. A judgment review sits on a
  strong model, a pattern review on a cheaper one ([review](review.md#per-card-review)).
- When the review runs, a probability inside `review.borderline` (0.35–0.65) also counts as judgment, except in a
  lite run, which takes the gate's answer at `lite_threshold` as it is.
- The gate can only raise the review level, never lower the `review:` line the lead wrote.
- The card records `review`, `review_p` and `review_on` (the highest risk that fired). A judgment from
  `auth`, `privacy`, `secrets` or `untrusted` sends the review to the `security` seat.
- `roster gate <card>` asks the gate again for one card.
- A project adds or removes questions itself in `.roster.json` (`null` removes one):

```json
"gate": {"questions": {"contract": "Does this change remove, rename, or change the type … ?", "facts": null}}
```

## Without Jev, and the data sent out

- No `OPENROUTER_API_KEY`, or the project does not allow `openrouter-decisions` in `allow_providers`:
  roster skips Jev. Cards run at tier `mid` (`senior` with the floors above), and the review level follows
  the `review:` line in the card (`judgment` when the card has none).
- Jev returns an error (out of credit, the endpoint refuses): roster still runs. Tiering writes
  `no Jev: <error>` into the card's `staffing` line and uses the rules above; the gate prints
  `gate failed: <error>` and the card keeps the lead's review level. `roster doctor` asks Jev one real
  question (a few thousandths of a cent), so it reports `✗` right away rather than only checking that the
  model is listed.
- No files outside `owns` are sent, and no environment variables.
- The gate does not filter the diff's content: a file holding a secret that the card edits goes with the diff.

Ask it directly: `git diff | roster ask jev "Does this diff touch authentication?"` (prints `answer: yes 0.97`).
