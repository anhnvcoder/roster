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
| **Gate** (a dev card that just finished `done`) | the card's own diff of the files it owns, cut at 60k characters | 9 yes/no questions: `auth`, `infra`, `schema`, `money`, `deletion` (data people rely on; not temporary files, build output, caches or a test's own data), `facts`, `privacy`, `secrets`, `untrusted` (runs an outside program on user data, parses files they upload), plus 3 [trial questions](#trial-questions-one-run-at-a-time) in a run that turns them on; takes the highest probability |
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

- A question may also be `{"text": "…", "threshold": 0.7, "borderline": false}`: it fires at its own
  threshold (never below `gate.threshold`, nor below `lite_threshold` in a lite run), and with `"borderline":
  false` its probability stays out of the borderline band. The card's `review_p` is then the highest
  probability among the questions under the band, the one `review` reads; `review_on` names the question that
  decided (the most likely of those that fired, else the most likely of all). With plain text questions both
  are the highest probability, as before.

### Trial questions (one run at a time)

`gate.trial` holds three more questions, off unless `"gate_trial": true` is in a run's `run.json` (that run) or
in the project's `.roster.json` (every run; `"gate_trial": false` in a `run.json` turns them off for that run):

| Question | Fires at | Borderline band |
|---|---|---|
| `contract`: removes, renames or changes a field, parameter or route another app or service already uses | 0.5 | no |
| `concurrency`: code that runs at the same time as other code, locks, shared state, the order messages are acknowledged | 0.5 | no |
| `failure`: what the running software does when an operation fails (errors caught, ignored or retried, timeouts, fallbacks) | 0.7 | no |

They are added to the project's nine; a question the project already asks under the same name (its own
`contract`, say) is kept as the project wrote it and not asked twice. Tags, the lead's `review:` line and the
nine questions decide as before: a trial question can only raise a card from pattern to judgment. On labelled
diffs the three caught every risky case the nine missed with no false raise; replayed on 518 real cards, they
moved 11 of the 128 that went to pattern review (8.6%) up to judgment. They stay a trial until runs that use
them show the cost is worth it (the gate event's `signals` keep every probability, so a later look needs no
new calls).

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
