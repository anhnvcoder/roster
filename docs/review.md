# Review

There are three kinds: the plan critique (advisor), the per-card review (reviewer), and the end-of-run
review (a reviewer on the `final` seat).

Terms used below:

- **Seat:** one slot of the profile in use (engine, provider, model, effort). Reviews sit on the profile's
  `review` seats: `plan`, `judgment`, `pattern`, `security`, `final` ([who sits in which seat](seats.md)). When
  the profile is a mix, these seats come from its `review` part (the plan critique from its `plan` part)
  ([mixing profiles](providers.md#mixing-profiles)).
- **Judgment or pattern review:** the review level of a dev card. `judgment` sits on a strong model (Opus high
  in `claude-sub`) for changes with real risk (auth, money, data, infrastructure); `pattern` sits on a cheaper
  one (Sonnet high) for ordinary changes that follow the project's patterns. The level comes from the lead's
  `review:` line and from the gate ([Jev](jev.md#gate)).
- **Findings and severity:** each finding has a level. P0: a security hole, data loss or corruption, a crash
  or outage on a normal path. P1: behavior differs from the spec or the card, or an edge case the card names
  is wrong. P2: maintainability, naming, a missing test for a case nobody named. The verdict is
  `changes-requested` (a review) or `revise` (a critique) when there is any P0 or P1, otherwise `approve`.
  The full table is in `roles/reviewer.md` (for a plan, in `roles/advisor.md`).

## Plan critique

`roster review <lead card>` runs the advisor on the `plan` seat of the profile in use and writes `<id>.review.md`.

- **Enforced in code:** when a plan needs a critique (≥ 3 cards, or a judgment / security card; a small
  plan of at most 2 pattern cards needs none), `roster run` refuses every dev and tester card (exit 2) until
  an advisor is `done`.
- A judgment / security card added after the advisor's critique is also refused until a new advisor
  round reads it. Running `roster review <lead>` again lists the current plan and marks the cards
  added or changed; a round with nothing changed only rechecks the open P0/P1.
  A card added after the run already has a final review (a card that fixes a finding) does not need
  this: its own judgment review takes that part.
- A card that the latest critique names in a P0/P1 is refused until the card changes (then critique again,
  or `--skip-plan-review "<what you said>"` if you say to run it as it is). When the finding names several
  dev or tester cards, a change of one of them meets it: the others run with a warning naming the one that
  changed, so read the finding again if its fix is not all there.
- **Round limit:** when the critique has asked for changes in each of its 3 rounds (2 in a
  [lite run](lite.md#lite-runs)), `roster review <lead>` refuses another (exit 3) and the main session asks
  you: split the plan, accept the findings, or allow one more round with `--another-round`.
- **Length:** a critique, like every review, lists every P0 and P1 it found; the 15 lines of `## Result`
  hold for the rest only ([why](proposals.md#fewer-plan-critique-rounds)).
- **Shared definitions:** metric formulas, field ↔ column mappings and contracts between cards are
  written by the lead once, in the `## Definitions` section of the lead card; other cards point there and
  do not copy them. The advisor checks every card against that section in one round and names every
  mismatch at once (a definition copied into several cards makes the critique repeat over many rounds,
  each round showing one new mismatch).
  - roster reminds every dev, tester and review card of the run to read this section, including cards
    the main session writes after the final review. So a rule drawn from a P0/P1 (for example, how to
    restore test data) is written here by the main session, so later cards do not repeat the mistake.
- **Check against the code and the failure cases:** the advisor reads the code behind each claim of the
  plan (what a field holds, who calls a function, which rows a query counts), finds every place that
  reads what a card changes but no card owns, checks writes to two stores without a shared transaction
  and two requests editing the same record (what is left if a later step fails or the other request
  cuts in), and for a change shipped in several steps checks the lead card's `## Rollout` section: an
  order in which CI passes in every repo, and how to roll back each step.
- Use `--skip-plan-review "<what you said>"` only when you say to skip this step: your words go into the
  card and the event log. It does not skip the lead's unanswered
  `Q<n>` questions ([card](cards.md#what-roster-does-itself-when-code-can)): answer them first, then critique.
- **More opinions:** `--also <profile>` (repeatable) adds an advisor on that profile's `plan` seat, for
  example `--also codex-sub` is Astra high. Before each critique the main session offers the families the
  project allows that have quota to spare: Codex first (it found P0 and P1 in plans Claude approved), agy
  (`--also agy`) for one more opinion, both, or none.
- **Quota to spare:** a reviewer nobody asked for by name (`review.beside`, a lead's `cross: [final]`) sits
  only when its subscription has at least 30% of its five hours left, and of its week at least half or no
  less than the share of the week still to go (33% left with one day to go would go unused; with five days
  to go the main work needs it); under 10% of the week is never spare. Otherwise a note says what is left
  and the main reviewer works alone. What you name yourself (`--also`, `"cross": true`) always sits.
  `roster quota` prints what is left of each. Claude's figure is the last one a roster run saw; a
  subscription nobody reported on does not hold a reviewer back.
- **Every time, for a project:** `"review": {"beside": {"plan": ["codex-sub"], "final": ["codex-sub"]}}` in
  `.roster.json` seats those profiles beside the main advisor (and final reviewer) unasked, side by side,
  when the project allows them, their CLI is installed and logged in and they have quota to spare; otherwise a `# no codex-sub
  beside …` line says why and the main one works alone. One whose engine stops (quota, login, outage) is
  closed `failed` and the main one decides. None sits beside on the main seat's own engine, in a lite run,
  with `--no-cross` or `"cross": false` in `run.json`.
  - The advisors run in parallel in the same command, each with its own card `<id>.review-<profile>.md`,
    and do not read each other's conclusions.
  - The main session fixes the P0/P1 findings of every advisor and shows you each conclusion; if the
    lead runs again, roster copies the findings of every advisor that asks for changes into the lead card.
  - The added profile's provider must be in `allow_providers`; otherwise roster refuses before running
    any advisor.

## Per-card review

`roster review <dev card>` writes `<id>.review.md` next to the card (it may edit only that file) and runs on
the seat:

- a card tagged `security`, or one the gate rates `judgment` for a security risk (`auth`, `privacy`,
  `secrets`, `untrusted`) → the `security` seat (Opus xhigh in `claude-sub`);
- a card tagged `docs` (writing for readers: notes, docs, hand-written eval or test data) → `judgment`,
  whatever the gate says: such cards fail on claims their sources do not hold, which a pattern review misses;
- otherwise → the higher of the gate and the card's `review:` line (a gate probability inside
  `review.borderline`, 0.35–0.65, counts as judgment, except in a lite run); with neither, `judgment`;
- `review: none` skips it, unless the gate or `--level` asks for one.

What the reviewer does:

- Checks 6 aspects: correctness, security (including personal data), data, performance, scope, and flaky
  tests (ones that depend on time or shared state).
- A P0/P1 must have a real path to happen (an input or event that the card, the project or normal use
  produces); a bug only a contrived input causes is a P2.
- A finding the card says you or the main session already settled (lowered, accepted, moved to a later
  card) is not raised again at a higher level.
- A later review of the same card moves the old result, with that round's `## Blockers / Questions`,
  down to `## Previous review` and says whether each old finding is fixed.
- The review card keeps the dev card's `head_tree` it read (`reviewed_tree`, and `previous_tree` for the
  round before). A later round's finding that names a `path:line` is told apart in the ledger: `fix` when
  that line changed between the two trees (the fix brought it), `missed` when it did not (it was there for
  the round before to find); the run event counts them as `from_fix` and `missed_earlier`, and
  `roster retro` prints both. Many `missed` findings say a seat reviews in instalments.
- Trial, off by default: `"review_spec_first": true` in a run's `run.json` (or the project's
  `.roster.json`) gives the reviewer what was asked apart from what the dev claims. The review card
  (`review_order: spec-first`) holds a copy of the dev card's Goal, Read first, Edge cases, Definition of
  Done (boxes unticked) and Upstream changes under `## Spec`, and the diff with this round's tree ids; the
  reviewer writes `## Own pass` (the cases, what the diff does with each, its findings) from those alone,
  then opens the dev card's Result and evidence folder and checks what they claim. The dev's Result,
  Blockers and evidence are never in the card; each round refreshes the spec and the trees and empties
  Own pass. The role prompt says such a card's order holds, so the two do not disagree. It stays a trial
  until `roster eval reviewer` or real runs show it finds more. Each reviewer run in the ledger carries
  `review_order`, `result_first` (by default: it opened the dev card at all; spec-first: it opened the dev
  card or its evidence before it wrote its card) and, spec-first, `own_pass`.
- Spec-first separates what the reviewer is given, not what it may read: it can still open the dev card,
  the evidence, git history or the code's own comments. `result_first` shows when it did.

Rules for the main session:

- Review every finished dev card before committing, documentation cards included. `roster status` lists
  cards without a review.
- A card stopped `blocked` on Blockers (questions, paths outside `owns`) is answered and run again before
  review; roster refuses to review it as it is. A card waiting on CI is done and gets reviewed.
- Like `run`, `review` takes `--profile`, `--engine`, `--provider`, `--model`, `--effort` for that command only.

## Cross review

- **Per card:** `--also <profile>` adds a reviewer on that profile's seat of the same level
  (`--also codex-sub` on a `security` card is Astra xhigh).
  - They run one after another (run at the same time, the two test runs collide in the shared test DB
    and Redis), each with its own card `<id>.review-<profile>.md`.
  - The card passes when every reviewer says `approve`; the fix round gets the findings of every
    reviewer that asks for changes.
  - One whose engine stops (quota, login, outage) is closed `failed` and the others decide, at the plan
    and the final review too; `--also` on a later round seats it again.
- **Per run**: with `"cross"` in `run.json` there is one more reviewer from another model family, running
  after the main reviewer (table `review.cross.profiles` in `roster.json`: Claude → agy, Codex and agy →
  Claude):
  - `"cross": true` covers the plan, judgment and security cards, and the final review:
    - plan → an advisor from a different family than the lead;
    - judgment / security card → a reviewer from a different family than the card's writer;
    - final review → a reviewer from a different family than the main final reviewer;
    - "the writer" and every reviewer already there (main, `--also`) count by the engine their run ended on: after a fallback
      (Claude out of quota, agy took over) the other family is Claude's again, and none is added when
      that engine was the one just cut off;
    - pattern cards do not get one, to save quota.
  - A list covers what it names: `["final"]` is one extra review of the whole run, the cheapest place
    for a second family; `["plan", "final", "judgment", "pattern"]` covers every step.
  - When `run.json` says nothing, a lead whose threat model rates a failure as lost, leaked or misplaced
    data writes `cross: [final]` in its card's frontmatter, and the final review gets its cross reviewer;
    `"cross": false` in `run.json` turns that off, and so does a reviewer the user picked (`--profile`,
    `"review"` in `run.json`).
- No cross reviewer is added when a reviewer from another family already sits there (for example
  `--also`, or a card agy wrote that Claude reviews).
- When the other family is missing (the project does not allow it, not logged in, out of quota, or a tunnel
  is open beside a reviewer with no sandbox such as agy): roster skips it with a note line, and the main
  review decides. The same holds when its engine stops mid-review (its card stays `doing`, which roster
  closes as `failed`); a cross card that ends `failed` or `blocked` for any other reason is an error of
  the command. `--no-cross` turns it off for one command.
- No cross reviewer runs when the main review did not finish: it adds to the main one, never stands in
  for it, and `roster status` asks for the main final review however the cross one ended.
- The verdict is the worst of all the reviewers': a cross reviewer asking for changes holds the card or
  the run as the main one would. The command's exit code does not carry verdicts; read every review card. `roster status` prints the
  run's `final verdict`, the worst of the latest final review round.
- Off by default, apart from the lead's `cross: [final]`: it costs a second review on another plan's quota.

## End-of-run review

A per-card review compares the card only with itself, so bugs between cards go unseen: variable names,
topics or error codes that do not match; code that drifts from an ADR; a flow that crosses many cards;
work no card holds.

- **When:** every card that changes code is approved (before the final check card, if the plan has
  one). roster refuses to run it while a finished dev card still has no review, except a card whose
  `review:` line says `none`, a card left to the final review (`card_reviews`, below), and a card done
  outside roster with `roster done --review`.
- **Command:** `roster review <lead card> --final` runs one reviewer on the `final` seat (Opus xhigh in
  `claude-sub`). It reads the whole diff of the run with the lead's Goal, the ADRs and each card's Result,
  and writes `<id>.final-review.md`.
- **Two passes:**
  1. It checks on its own first, without reading the per-card reviews, so it is not anchored (the main
     session leaves out what it already knows).
  2. It reads the reviews and fix rounds to check: was each fixed bug fixed everywhere it has the same
     shape, other cards included; is each unfixed finding (usually a P2) at the right level (a security
     hole rated P2 is raised again at the right level).
- It runs checks only to confirm a suspicion, not the whole suite again.
- **A second one that tries to break the change** (trial, off by default): `"review": {"breaker": true}` in
  `.roster.json`, or in `~/.config/roster/roster.json` for every project, seats one more reviewer on the same
  `final` seat, side by side with the main one, in `<id>.final-review-breaker.md`. Its job is different:
  - find a place that breaks each rule the plan states;
  - put wrong code in a copy and see whether the test for that case notices (one that stays green is a P1);
  - follow each outside call, write and delete that fails or hangs.

  Its findings and verdict count like the main one's. It sits only while that subscription has
  [quota to spare](#plan-critique), and not in a lite run, with `--no-cross` or with `"cross": false`. It costs
  about as much as the main final review. It adds to a second model family and does not replace one
  ([what the trial showed](proposals.md#a-final-reviewer-that-tries-to-break-the-change)).
- **Fixes after the final review:** P0/P1 are always fixed, in the run's follow-up round (`90-…`, with the
  P2s you choose to fix); if that round already ran, in one more card `91-final-fixes`
  ([card numbers](cards.md#naming)).
  - One card, or when the fixes span several areas, a few cards whose `owns` do not overlap (`90a-…`,
    `90b-…`): one dev and one review holding twenty unrelated jobs do each job poorly.
  - Those cards run in parallel only when no card builds, sets up or checks what another card is
    editing; the rest are ordered with `after:`.
  - The extra cards are reviewed as usual; the final review does not run again for them.
- **Runs merged in parts** (PR-A then PR-B): each merge point has a final review. The later one marks the
  cards finished last time and keeps the old conclusions. A small fix by the main session (`roster
  fixed`) after the final review does not need a new final review; the final check card reads it.
- A run of one card, or a small plan (at most 2 pattern cards), needs no final review, nor does a lite run of
  3 dev cards or fewer ([lite](lite.md#lite-runs)), unless `card_reviews` is on or the run asks for a cross
  final review (the lead's `cross: [final]`, or `final` in `run.json`'s `cross`). `roster status` reminds you
  when the run is done without one, and `roster review --final` ends with the round's `final verdict`. `--also` works here too (the final reviewers run side by side; `--also codex-sub` is Astra xhigh), offered
  the same way as before a plan critique, and `review.beside.final` seats one unasked.

## Short on time or quota

`"card_reviews"` in `run.json` drops the per-card reviews and leaves them to the final review. The main
session turns it on only when you say so.

| `run.json` | Separate review per card | Final review |
|---|---|---|
| (not set) | every card | checks between the cards |
| `"card_reviews": "security"` | only cards tagged `security` | reads each other card closely as its own reviewer would, then checks the whole run |
| `"card_reviews": "none"` | no card | reads every card closely, then checks the whole run |

- When it is on, every run must have a final review, however small.
- The main session can still run `roster review <card>` itself to check one card on its own.
- The trade-off: bugs show up later (later cards are already built on top), and one reviewer has to read
  the diff of the whole run.
- To cut cost while keeping every card reviewed, use a [lite run](lite.md#lite-runs) instead.

## Finding labels and `roster lessons`

Each finding writes its label right after the level: `P1 [concurrency] path:line — …`. The closed list is in
`roles/reviewer.md` (`security`, `data`, `concurrency`, `query`, `contract`, `logic`, `errors`, `test`,
`docs`, `style`, `scope`, `ops`) and `roles/advisor.md` (adds `plan-order`, `plan-dod`, `plan-card`,
`plan-spec`). The event log records the number of findings per label (`labels`).

`roster lessons` reads the findings of every card review, critique and final review in the project's
`.roster/runs/`, plus the main session's manual fixes (`roster fixed`). An old finding without a label
gets one guessed from its words. A label with a P0, P1 or manual fix in two or more runs (`--min-runs`) is a
lesson: the command prints examples and the usual way to block it in code. From there: add `checks` to the
project ([config](config.md#project-checks)), a lint, or a hook, rather than another line of rules
([ADR-0002](adr/0002-finding-kinds-and-lessons.md)).

`roster retro <run>` does the same for one run: when a P0, P1 or manual-fix label of the run also shows
up in an earlier run, it prints one finding from this run and one from the earlier run, so the reader
can see whether it is really the same bug repeating. A finding whose words point to no label (it sits in
`logic` for lack of another) and a manual fix of a P2 do not count as a repeat. The ways to block are
printed per label and are only suggestions; two findings that share only a label give nothing to propose.
