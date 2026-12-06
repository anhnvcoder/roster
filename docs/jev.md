# Jev

Jev (`typesafe/jev-1.13`, pinned as `typesafe/jev-1.13-20260917`) does not write text: it only answers
typed questions (yes/no, pick one) with a probability, through OpenRouter's Decisions API. About 1 second and a
few thousandths of a cent per call.

## Where roster uses Jev

| Task | Sends | Asks |
|---|---|---|
| **Tiering a card** (dev, tester) before it runs | the whole card | pick junior/mid/senior/staff by the descriptions in `staffing.choices`; asks twice in the same call with the order reversed, because Jev leans toward the option listed first; if they differ, takes the higher tier |
| **Gate** (a dev card that just finished) | the diff of the files that card owns, cut at 60k characters | 9 yes/no questions: `auth`, `infra`, `schema`, `money`, `deletion`, `facts`, `privacy`, `secrets`, `untrusted` (runs an outside program on user data, parses files they upload); takes the highest probability |
| **Eval scoring** (`roster eval`) | the review card's Result and Blockers | one question per planted bug |

## Gate

- 0.5 or above is a judgment review; anything in the 0.35–0.65 range also counts as judgment.
- The gate can only raise the review level, never lower the `review:` line the lead wrote.
- The card records `review`, `review_p` and `review_on` (the highest risk that fired).
- A project adds or removes questions itself in `.roster.json`:

```json
"gate": {"questions": {"contract": "Does this change remove, rename, or change the type … ?", "facts": null}}
```

## Without Jev, and the data sent out

- No `OPENROUTER_API_KEY`, or the project does not allow `openrouter-decisions`: roster skips Jev.
  Cards run on the role's default seat, and the review level follows the `review:` line in the card.
- Jev returns an error (out of credit, the endpoint refuses): roster still runs, writes `no Jev: <error>` into the
  card's staffing line, and the tier and review level follow the rules as when there is no Jev. `roster doctor`
  asks Jev one real question (a few thousandths of a cent), so it reports `✗` right away rather than only
  checking that the model is listed.
- No files outside `owns` are sent, and no environment variables.
- The gate does not filter the diff's content: a file holding a secret that the card edits goes with the diff.

Ask it directly: `git diff | roster ask jev "Does this diff touch authentication?"` (prints `answer: yes 0.97`).
