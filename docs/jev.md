# Jev

Jev (`typesafe/jev-1.16`, pinned as `typesafe/jev-1.16-20261216`) is a small model that does not write text:
it only answers typed questions (yes/no, pick one) with a probability, through OpenRouter's Decisions API.
About 1 second and a few thousandths of a cent per call. roster uses it for two choices that would otherwise
be guesses: how strong a model a card needs (its **tier**), and how deep a review a finished change needs
(the **gate**). It is optional; [without Jev](#without-jev-and-the-data-sent-out) roster uses fixed rules.

## Where roster uses Jev

| Task | Sends | Asks |
|---|---|---|
| **Tiering a card** (dev, tester) before it runs | the whole card, cut at 60k characters | pick junior/mid/senior/staff by the descriptions in `staffing.choices`; asks twice in the same call with the order reversed, because Jev leans toward the option listed first; if they differ, takes the higher tier |
| **Gate** (a dev card that just finished `done`) | the card's own diff of the files it owns, in [parts of 60k characters](#a-long-diff) | 9 yes/no questions: `auth`, `infra`, `schema`, `money`, `deletion` (data people rely on; not temporary files, build output, caches or a test's own data), `facts`, `privacy`, `secrets`, `untrusted` (runs an outside program on user data, parses files they upload), plus 3 [trial questions](#trial-questions-one-run-at-a-time) in a run that turns them on; takes the highest probability |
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
- [A long diff](#a-long-diff) is asked in parts.

### A long diff

Jev reads at most 60k characters a call, and a third of real gated diffs were longer: before 2026-12-13 the
gate read their first 60k only, so a risky file later in the diff went unasked.

- A diff of 60k characters or less goes whole, in one call, as before.
- A longer diff is asked in parts of up to 60k characters, one call each, and every question takes its
  highest answer over the parts. A part holds whole files where they fit; a file too long for one part is
  split between hunks (else lines), and each piece starts with the file's header, so Jev knows which file
  it reads.
- In a longer diff, rendered diagrams (`.svg`, `.drawio`) and lock files (`package-lock.json`,
  `pnpm-lock.yaml`, `go.sum` and the like) go by name and size, not their text: no question reads anything
  in them, and they were 42% of the characters of real gated diffs.
- At most 8 parts (`MAX_PARTS`). A diff with more left over goes to judgment review, `review_on: unread`,
  unless a question fired on the parts read (then that question decides, as usual): the gate cannot vouch
  for what it did not read.
- A call that fails on the way (no answer in 60 s, a 5xx, a 429) is made once more; a refusal (another
  4xx: no credit, a bad key) is not. A part still without an answer counts as unread (`failed_parts` in the
  ledger): what the other parts found stands, with its seat (an `auth` at 0.95 in part 1 still sends the
  review to the security seat when part 3 fails), and with nothing found the card goes to judgment,
  `review_on: unread`. Only when no part answers does the gate [ask its second judge](#when-jev-does-not-answer).
- On 518 real gated diffs (replayed offline, 2026-12-13): calls 518 → 850 (×1.64), characters sent ×1.6,
  about $0.0005 → $0.0009 a card; Jev now covers 91% of the characters instead of 29%; 6 diffs (1.2%) still
  run past 8 parts, and one of them was a pattern card that now gets a judgment review.
- The ledger's `gate` event says `parts` (when more than one), `unread` (characters past the last part or in
  parts without an answer) and `failed_parts`.
- A project adds or removes questions itself in `.roster.json` (`null` removes one):

```json
"gate": {"questions": {"contract": "Does this change remove, rename, or change the type … ?", "facts": null}}
```

- A question may also be `{"text": "…", "threshold": 0.7, "borderline": false}`: it fires at its own
  threshold (never below `gate.threshold`, nor below `lite_threshold` in a lite run), and with `"borderline":
  false` its probability stays out of the borderline band. The card's `review_p` is then the highest
  probability among the questions under the band, the one `review` reads; `review_on` names the question that
  decided (the most likely of those that fired, else the most likely of all) and `review_on_p` its own
  probability, the one `roster status` and the review show. With plain text questions both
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

## When Jev does not answer

- **Gate**: `gate.fallback` (default `haiku@claude-sub`) is asked the same questions, with the same
  credential-like values removed and the same parts, through the claude CLI on your subscription: no tools,
  no settings, no project rules. The note says `jev did not answer: <error>` and the ledger's `gate` event
  has `fallback` and `down`. The provider must be in the project's `allow_providers`, as for any seat.
- When the second judge fails too, or the project does not allow it, nobody read the change: the card goes
  to judgment review (`review_on: unread`), whatever level the lead wrote.
- On the 66 labelled diffs (2026-12-24, `roster eval gate --model haiku@claude-sub`) Haiku 5.5 has 66 right, like
  Jev; about 4 seconds a call instead of 1. The diffs are short and clear, so on real ones expect less.
- **Tiering** writes `no Jev: <error>` into the card's `staffing` line and uses the fixed rules below. It has no
  second judge: replayed on 694 real cards, the card's text did not predict which ones failed their first round.

## Without Jev, and the data sent out

- No `OPENROUTER_API_KEY`, or the project does not allow `openrouter-decisions` in `allow_providers`:
  roster skips Jev. Cards run at tier `mid` (`senior` with the floors above), and the review level follows
  the `review:` line in the card (`judgment` when the card has none).
- Jev returns an error (out of credit, refused in your region, down): see
  [below](#when-jev-does-not-answer). `roster doctor` asks Jev one real question (a few thousandths of a
  cent), so it reports `✗` right away rather than only checking that the model is listed, and names what
  answers instead.
- No files outside `owns` are sent, and no environment variables.
- Before the diff is split, the gate removes every value that looks like a credential (`gate.redact`): a
  private key block, a cloud key, an API token (`sk-…`, `ghp_…`, `xox…`), the value of a `password`,
  `secret`, `token` or `api_key` assignment, and the whole text of a dotenv file (`.env.local`; not
  `.env.example`). A marker takes its place and the key stays (`API_TOKEN = "[token removed]"`), so the
  `secrets` question still reads that the change handles one. Done on the whole diff, a key block never
  straddles two parts. A diff with none goes byte for byte as before.
- One such value outside test, fixture and example paths that does not look like a placeholder (`fake`,
  `changeme`, …) or a regex (`\d`, `(?:`: a constant named `…_TOKEN`) sends the card to judgment review with `review_on: secrets` (the security seat): Jev never
  saw it, a reviewer should. The ledger keeps how many of each kind went (`redacted`) and how many sat
  outside tests (`secret_outside_tests`), never a value, a key or the file.
- On 534 real gated diffs (offline, 2026-12-13): 42 lose values (10 of 60k characters or less), the old
  trial's secret scan finds nothing left in what is sent, and 6 cards would go to the security seat, 2 of
  them now at pattern. Whether the `secrets` question still fires on a redacted diff as often is not
  measured yet: it needs a paid `roster eval gate` run.
- The scan matches shapes, not meaning: a credential in another shape (a bare hex string, a value in a
  YAML block scalar) still goes with the diff.

Ask it directly: `git diff | roster ask jev "Does this diff touch authentication?"` (prints `answer: yes 0.97`).
