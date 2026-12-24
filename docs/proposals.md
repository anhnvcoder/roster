# Proposals and trials: what was tried, what it showed, when to look again

One entry per proposal. Each entry says what was tried, the result with its sample size and limits, its
status, why, and how to measure it again. Read the matching entry here before proposing the same change
again. Add the new data to that entry rather than starting from scratch.

- **Status words:**
  - `applied`: in roster and on by default;
  - `trial`: in roster, behind a switch, collecting data;
  - `paused`: built or measured, waiting for more data or a decision;
  - `dropped`: measured and not worth it as designed.
- **Bars:**
  - **agreed**: the owner set or approved the bar before the measurement;
  - **suggested**: a starting point for the next look, not yet agreed.
- **Data:** the machine's event ledger and the cards of the owner's personal projects (no client data).
  One project holds about 78% of all dev cards, so totals lean towards it.
- **Data point:** ledger as of 2026-12-13 (about 9,600 events), roster at `b370b6d` plus the commit that adds
  this page. Entries marked 2026-12-24 add the 36 runs (219 reviewed
  dev cards) since then, the owner's work projects included, as counts only.
- How each number was counted stays in local working notes (not in the repository).

## Index

| Proposal | Status | Date |
|---|---|---|
| [Leaner worker session (MCP, skills, plugins off)](#leaner-worker-session) | dropped | 2026-12-13 |
| [Lead card sizing](#lead-card-sizing) | applied, kept | 2026-12-24 |
| [Red/green evidence on the base tree](#redgreen-evidence-on-the-base-tree) | dropped | 2026-12-13 |
| [Independent tester per card](#independent-tester-per-card) | paused | 2026-12-13 |
| [Lessons in the prompt](#lessons-in-the-prompt) | dropped | 2026-12-13 |
| [More recovery after quota or failures](#more-recovery) | paused | 2026-12-13 |
| [Check: names removed from code still in docs (`stale-name`)](#check-stale-name) | dropped | 2026-12-13 |
| [Check: scripts that hide a failure (`masked-exit`)](#check-masked-exit) | applied (evidence scripts) | 2026-12-24 |
| [Check: changes no test pins (mutation)](#check-untested-change-mutation) | paused | 2026-12-13 |
| [Ledger keeps each card's trees and paths](#ledger-keeps-card-trees) | applied | 2026-12-13 |
| [Three plan warnings](#three-plan-warnings) | paused (code in, off) | 2026-12-13 |
| [Gate trial questions (`gate_trial`)](#gate-trial-questions) | trial | 2026-12-13 |
| [Spec-first review (`review_spec_first`)](#spec-first-review) | trial, kept on | 2026-12-24 |
| [Pick the model from history](#pick-the-model-from-history) | paused | 2026-12-13 |
| [One reviewer instead of cross review](#one-reviewer-instead-of-cross-review) | dropped | 2026-12-13 |
| [Cross final review on risky runs, by agy](#cross-final-review-on-risky-runs) | applied | 2026-12-13 |
| [A final reviewer that tries to break the change (`review.breaker`)](#a-final-reviewer-that-tries-to-break-the-change) | trial | 2026-12-24 |
| [Fewer plan critique rounds](#fewer-plan-critique-rounds) | applied | 2026-12-24 |

## Leaner worker session

- **Tried:** the same no-op card in fresh `claude -p` sessions.
  - Same model (Sonnet), effort high, role dev, subscription, worker environment and guards.
  - Three variants: as roster runs it; MCP servers off (`--strict-mcp-config`); MCP, skills and slash
    commands off, plus one user plugin off. The global config was not changed.
- **Result:** context per turn went from 53–60k to 52–56k tokens, a saving of **4–6k per turn**.
  - Most of the ~52k is Claude Code's fixed system prompt, its built-in tools, the rule files and the role
    prompt, which no flag removes.
  - The API-equivalent cost of the lean variants was higher ($0.24 against $0.18), because they miss the
    cache prefix the default sessions share.
  - Every variant kept its 8 SessionStart hooks, the deny list and the rule files. The remote-database
    guard refused the probe command in each.
  - Weekly quota read 40% before and after every run; at 1% steps it cannot be measured.
- **Limits:** one run per variant; a short card.
- **Bar (agreed):** stop below 10k tokens saved per turn. **Status: dropped.**
- **Look again when:**
  - Claude Code ships a way to drop part of the fixed prompt or the built-in tools while hooks still run
    (`--bare` skips hooks, so it is out);
  - quota is reported finer than 1%.
- **Measure:** the same no-op card, at least three runs per variant. Compare input plus cache tokens per
  turn, and check that a guard still refuses its probe.

## Lead card sizing

- **Tried:** guidance in `roles/lead.md` (step 2): steps that change the same files one after another are
  one card; long work whose parts own disjoint paths is several cards; before splitting for speed, check
  that no `after:` path, `uses`, port or shared manifest makes the parts run in turn anyway.
- **Basis:**
  - In 91 runs with three or more dev cards, the median number of workers busy at once was 1.15 (p25 1.02,
    p75 1.38).
  - Review cost about 0.41–0.48 times the dev's cache reads (647 reviewed dev cards).
  - Cache read grew with turn count to the power of about 1.4 (648 dev turns): about 64k per turn for 3–15
    turns, about 170k past 60 turns.
- **Bar:** none. A fixed threshold was agreed against. **Status: applied** (prompt only).
- **Look again:** after about 10 runs planned with it, look at dev cards per run, turns per dev card,
  first-review approval and cost per card (`roster stats --by run`).
- **Bar for the next look (suggested):** keep it unless cost per card rises or first-review approval falls
  against the runs before 2026-12-13.
- **Look of 2026-12-24** (25 runs with a lead and three or more dev cards, against 41 from 2026-12-01 to
  12-12; then the one project with enough runs on both sides, 14 against 8):

| | All, before | All, after | One project, before | One project, after |
|---|---|---|---|---|
| planned dev cards per run (median) | 8 | 6 | 10 | 4 |
| first review approved | 79% | 78% | 75% | 89% |
| dev minutes per card (median) | 10.2 | 12.5 | 17.9 | 11.8 |
| dev tokens per card (median, millions) | 5.5 | 7.9 | 9.9 | 8.7 |

  - Kept: approval did not fall, and in the same project a card got cheaper. The rise over all projects comes
    with a different mix of projects and models, so it says little either way.
  - Smaller runs pay more for planning: lead and critique went from 13% to 23% of worker hours (11% to
    29% in the one project). The other cause is more advisors: 7.8 critique turns per run against 3.2, at
    about the same number of rounds, since other model families sit beside the main one.

## Red/green evidence on the base tree

- **Tried:** 20 personal dev cards that changed code and tests, drawn at random (seed 13) from 201 eligible,
  across four projects.
  - For each card, `git archive` of the base tree with the card's new tests, and of the head tree, into a
    temporary folder. The card's own tests were run on both.
  - Only the card's `owns` was used: cards that ran side by side share one base tree.
- **Result:**
  - 13/20 failed on the old code for the right reason (an assertion);
  - 6/20 failed only because a name the card adds did not exist yet;
  - 1/20 passed on the old code, a refactor where passing is right.
  - **0/20** exposed an empty test or a bug.
  - Environment failures (an untracked sample, a parallel card's half-written tests) were separated and
    rerun.
- **Why it caught nothing:** dev tests already fail on the old code when taken as a whole. The gaps
  reviewers find sit in single clauses: a card with 10 red tests still had a clause no test touched.
- **Limits:** 20 cards; cards without unit tests are out of scope.
- **Bar (agreed):** stop expanding below 2/20. **Status: dropped.** No roster check was written.
- **Look again when:** reviews report whole-change empty tests (a card whose tests pass on the old code),
  not single clauses.
- **Measure:** replay 20 new cards from the ledger's `trees` and `paths`
  ([ADR 0006](adr/0006-ledger-keeps-card-trees.md)), with the same bar.

## Independent tester per card

- **Data:**
  - testers failed 9 of 153 gated cards, mostly at the final check, and 2 of those 9 failures were
    environment noise;
  - 3.8% of dev Results held red evidence.
- **Status: paused.** A tester per card adds a worker per card, and testers caught little outside the final
  check.
- **Look again when** final checks keep failing on behaviour a per-card tester would have run.

## Lessons in the prompt

- **Data:**
  - in the largest project, `roster lessons` read 3,808 findings and hand fixes over 103 runs, and 90%
    of them had a kind guessed from their words;
  - the kinds are too broad to steer a worker: `docs` recurs in 97 of 103 runs, `logic` in 82;
  - the project-level lessons-to-check loop was barely used: no `plan_rules` in any personal project, one
    `checks` entry.
- **Status: dropped.** Lessons in every prompt add fixed context to every turn
  ([Leaner worker session](#leaner-worker-session)). The useful part, turning a recurring error into a
  check, is tried in the next three entries.

## More recovery

- **Data** (3,541 worker turns):
  - no Claude turn was cut by quota or an engine error; 10 turns of other engines were, and 9 of them
    finished when rerun;
  - 113 dev turns ran again after `blocked`; the rerun's cache read was a median 0.21 times the blocked
    turn's, so it carried on rather than starting over.
- **Status: paused.** Most of the recovery is in place already.
- **Look again when** the ledger shows quota cuts or reruns that cost much more.

## Recurring errors (the next three entries)

- **Source:** 795 P0–P2 finding lines from review cards of 46 personal runs. The three most frequent
  classes a script could recognise:

| Class | Findings | Runs |
|---|---|---|
| tests that cannot fail, or a change no test pins | 36 | 20 |
| docs or comments left stale by a change | 17 (strict) – 29 | 15–20 |
| scripts that hide a failure | 6–10 | about 6 |

- **Sample for each check:** the 10 latest finished personal runs with dev cards (76 dev cards, 169 review
  findings), plus 6 other runs as an outside probe.

### Check: stale-name

- **Rule:** a name the card removed from the code, gone from every code file of the head tree (a `--flag`,
  an `ENV_NAME`, a `snake_case` or `camelCase` name), that a doc or code comment still names.
- **Result on the 10 runs:**
  - v1 flagged 12, all false: ADRs and dated notes are history, and one name is built at run time;
  - v2 (dated ADRs and notes left out unless the card touched them) flagged 3, all false;
  - it caught 0 of the 4 stale-doc findings reviewers wrote, because those are wrong *wording*, not
    removed names.
- **Outside probe:** one true stale doc that every review had missed.
- **Status: dropped** as designed.
- **Look again** only with a design that compares what a doc says with what the code does.

### Check: masked-exit

- **Rule:** in shell lines a card adds (scripts and evidence scripts):
  - `cmd && echo …` with no `||`;
  - a test run piped into `tee`/`grep`/`tail`/`head` without `pipefail`;
  - a test run followed by `|| true`.
- **Result on the 10 runs:**
  - v1 flagged 6, all false: legitimate `|| true`, `$( … )` captures, conditional assignments;
  - v2 (test runners only, no captures or assignments) flagged 0;
  - the 10 runs held no review finding of this class, so recall is unknown.
- **Outside probe:** v2 caught the 3 lines of one finding a reviewer had written. It missed a `jq -e` that
  only reports its last input.
- **Limits:** v2 was tuned after seeing the sample, so its numbers are optimistic.
- **Bar (suggested):** at least 70% of flags right and at least one real catch, the same bar the plan
  warnings use.
- **Look of 2026-12-24** (v2, 36 runs, 212 dev cards): 14 lines flagged in 4 scripts, 13 lines (3 scripts)
  right. All were `<check> && echo ok` in evidence scripts that had `set -euo pipefail`, which does not stop
  there. A reviewer had noted one of the three; another printed its final OK whatever the six checks before
  it said. The other two rules of v2 flagged nothing. The 7 project scripts changed had no hit.
- **Status: applied** to evidence scripts, that one rule only: roster's check of evidence scripts names such
  lines and the worker fixes them before review. It leaves out the script's last command, quoted strings
  and `[ … ]` conditions. Over the 636 strict evidence scripts on the machine it flags 36 (59 lines); the
  exclusions were tuned on that same set.
- **Limits:** no flagged script is known to have hidden a check that really failed.
- **Look again when** workers are sent back for lines that were right.

### Check: untested change (mutation)

- **Rule:** on the card's head tree, undo one hunk (v1) or drop one added line (v2), then run the tests the
  card changed. A change whose undo leaves every test green is behaviour no test pins.
  - At most 6 hunks or 8 lines per card, drawn at random (seed 13), inside the card's `owns`.
  - Each survivor was graded by hand:
    - **gap**: real behaviour with no test;
    - **noise**: docstring, message text, types, re-exports, an equivalent refactor or a test file;
    - **env**: tests skipped outside a container, or code only integration tests cover.

| Variant | Tried | Survived | Gap | Noise | Env | Review findings of the class it matched* |
|---|---|---|---|---|---|---|
| undo a hunk | 246 hunks, 55 cards | 118 | 37 (31%) | 73 (62%) | 8 | 0/7 |
| drop a line | 410 lines, 54 cards | 164 | 59 (36%) | 82 (50%) | 23 | 1/7 |

\* 12 review findings of the class in the 10 runs; 7 were in files the check tried.

- **Clause-level findings:** three clauses reviewers had named sit inside one line (an item of `and(...)`, a
  part of an SQL template). Undoing the whole hunk (33–74 lines) is always caught, and dropping the line
  breaks the syntax.
- **Cost:** about 40 minutes for the 10 runs. Image tests skip outside their container; integration tests
  (need a database) were not run.
- **Status: paused.**
- **Look again when:**
  - a filter for strings, types and test files is written and measured on new runs;
  - or a mutation tool that works at clause level is approved (mutmut for Python, Stryker for TS: new
    dependencies, the owner decides).
- **Bar (suggested):** at least half the survivors are real gaps, and the check matches at least a third of
  the review findings of the class.

## Ledger keeps card trees

- **Applied:** every card run that changed code records `trees` (`base`, `head`) and `paths` (`owns`) in the
  ledger, and a main-session fix records its new `trees`.
- `roster stats --import` adds them for earlier cards, and leaves out a card that runs at the time.
- The first import added 1,680 cards from 10 projects.
- Why: [ADR 0006](adr/0006-ledger-keeps-card-trees.md).

## Three plan warnings

- **Tried:** three non-blocking plan checks, measured on the 30 latest personal plans with every warning on
  and `pending=False` (more warnings than a real run prints):
  - `dod-masked`: a Definition of Done command whose failure cannot show;
  - `unordered-path`: a card names a file another card owns, with no `after:` path between them, followed
    through other cards;
  - `companion`: a changed dependency manifest without its lock file.

| Warning | Fired | Right | Wrong | Unclear | Right rate |
|---|---|---|---|---|---|
| `dod-masked` | 0 | 0 | 0 | 0 | not measurable |
| `unordered-path` | 29 | 1 | 24 | 4 | 3% (17% at most if every unclear case is right) |
| `companion` | 1 | 0 | 1 | 0 | 0/1 |

- **Bar (agreed):** enough samples and at least 70% right before a warning is turned on.
- **Status: paused.** The code and tests are in; `runner.PLAN_WARNINGS_ON` is empty
  ([workers](workers.md)).
- **Look again:** after about 30 new plans for `dod-masked` and `companion`. For `unordered-path`, only with
  a stronger signal than a path (the line or function the other card's diff touched, or a note that the
  card only reads the file).
- **Measure:** add the name to `PLAN_WARNINGS_ON` on a copy, run the plan check over the new plans, and
  grade each warning against the cards' trees.

## Gate trial questions

- **What:** three more gate questions (`contract`, `concurrency`, `failure`, see [Jev](jev.md)).
  - Before the trial: on labelled diffs they caught every risky case the nine questions missed, with no
    false raise.
  - Replayed on 518 cards, they moved 11 of 128 pattern reviews (8.6%) up to judgment.
- **Status: trial.** On in every project's `.roster.json` since 2026-12-13.
- **Data so far (2026-12-24):** 164 dev cards gated with the trial questions. One fired on 103 of them, but
  **none** was raised by it alone: a core question, the lead's `review:` line or a tag already asked for
  judgment each time (the lead asks for it on 121 of the 164). At this rate the 20 raised cards the bar needs
  will not come by the end of January.
- **Measure:** the gate event's `signals` keep every probability. For cards a trial question raised,
  compare the judgment review's P0/P1 findings with the extra review cost.
- **Bar (suggested):** keep the questions if at least a third of raised cards get a real P0/P1 a pattern
  review would not have looked for, over at least 20 raised cards.

## Spec-first review

- **What:** reviewers read the spec and the diff, and write their own pass, before they open the dev's
  Result and evidence ([review](review.md)).
- **Baseline:** 740 of 740 earlier reviewer runs saw the Result first.
- **Status: trial.** On in every project since 2026-12-13.
- **Look of 2026-12-24** (219 dev cards after, 393 from 2026-12-01 to 12-12, main reviewer only):

| | All, before | All, after | Same reviewer (Opus), before | Same reviewer, after |
|---|---|---|---|---|
| findings in the first round, per card | 1.65 | 1.55 | 1.56 | 1.65 |
| cards with a P0/P1 in a later round | 5% | 1% | 4% | 2% |
| rounds per card | 1.20 | 1.18 | 1.22 | 1.11 |
| runs whose first Opus final review found a P0/P1 | | | 59% (19/32) | 36% (9/25) |

  - The bar is met: fewer blocking findings come late, with no more rounds. In the one project with enough
    cards on both sides, the same reviewer took as long as before (7.0 and 6.9 minutes a round).
  - **It does not show that spec-first is the cause.** On the same day reviewers began to rate findings against
    the plan's threat model and unusual inputs as P2, which alone lowers P0/P1. The first round does not
    find more. "Later round" counts every P0/P1 there, not only missed ones (the earlier cards have no
    `missed` count).
  - 25 of the 252 spec-first runs with a reading opened the Result or evidence before their own pass.
  - Reviews still miss: in runs with several families at the final review, the GPT seats found a P0/P1 in
    12 of 14, Opus in 7 of 20.
- **Status: trial, kept on** in the owner's projects; the default stays off.
- **To settle the cause:** review the same 20 or so past cards both ways, with one reviewer, and compare real
  findings.
- **Data caveat:** until 2026-12-13 the spec-first card's diff command took the paths under review,
  which hold the dev's evidence folder when the dev card owns it; reviewers who followed it saw evidence
  before their own pass (2 of the first 19 spec-first reviews; a third listed the evidence folder). One
  more was counted `result_first` wrongly: an own pass written by a heredoc script through a variable
  read as a read. Count `result_first` from the fix on.
- **Measure:** `review_order`, `own_pass` and `result_first` per reviewer run in the ledger. Compare findings
  per round and findings a later round says an earlier one missed.
- **Bar (suggested):** at least 50 spec-first rounds. Keep it if findings missed in earlier rounds fall, or
  real findings per round rise, with no more rounds per card.

## Pick the model from history

- **Proposal:** choose model and review level per kind of work from past runs.
- **Data:**
  - first-round failure depends on the reviewer itself: two reviewers on the same diff agree at kappa 0.44
    (corrected; see the next entry);
  - card size barely predicts the first review (AUC 0.53–0.59);
  - a model sits inside a tier, and some engines' models lasted about a week.
- **Sample needed:** to see a 10-point difference takes about 250–330 cards *per arm*, with the same
  reviewer, while the model is still in use. 200 cards split over kinds of work and models leave about 13
  per cell (±24 points).
- **Status: paused.** A history table is dropped. Change one model at a time, with a small randomised trial
  and a fixed reviewer.

## One reviewer instead of cross review

- **Data:**
  - 150 review rounds on 89 dev cards from one project (6 runs, 2026-10-16 to 10-24), with the same diff,
    effort and role prompt on both sides (one model family on each engine). Model versions cannot be
    verified (the ledger keeps aliases).
  - Agreement: kappa **0.44**, with returns of 45% for one model against 25% for the other. An earlier count
    of 96 pairs, kappa 0.29, mixed in plan critiques and is replaced by these numbers.
  - By hand on a stratified sample (34 real findings):
    - 12 of 13 blocking findings one side raised in rounds the other approved were real bugs, fixed in the
      committed code;
    - 4 of 4 the other way were real, one a P0.
  - Overlap is low: 84 of 127 blocking findings on one side and 38 of 51 on the other had nothing from the
    other side within ±10 lines.
- **Status: dropped.** A single reviewer, whichever model, misses real blocking bugs the other catches.
  Keep cross review at the judgment level. Seat assignments were not changed (the owner's call).
- **Look again** when a model family is replaced, with the same pairing by round and tree.

## Cross final review on risky runs

- **Trigger:** a personal run whose threat model was writes and deletes outside the command's own
  output. Its final review (Opus, effort xhigh) approved twice; an outside reviewer of another family (a
  GPT model, asked by hand) then read the whole change and found 4 P1 and, after the fixes, 3 more, all
  real edge cases of file paths (a target overwriting a source, a symlink in the cache pointing back
  into the project). The next final review found 1 more P1 itself.
- **Applied:**
  - `"cross": ["final"]` adds one reviewer of another family to the final review alone; a list in
    `run.json` covers only what it names.
  - The lead writes `cross: [final]` in its card when its threat model rates a failure as lost, leaked
    or misplaced data; `"cross": false` in `run.json` overrides it.
  - The cross reviewer for Claude is agy (Gemini), chosen by the owner to spare Codex quota.
- **Limits:** one run, one outside reviewer; agy as a final reviewer has not been measured.
- **Measure:** for each cross final review in the ledger (cards `*.final-review-agy`), its P0/P1 that
  the main final review of the same round did not raise, and how many of them the run fixed.
- **Bar (suggested):** keep agy in the seat if, over 10 cross final reviews, at least a third find a
  real P0/P1 the main review missed; otherwise try another family in the seat before dropping it.

## A final reviewer that tries to break the change

- **Trigger:** over 8 final reviews that Opus and Astra both did on the same change, Astra raised 24 P0/P1 and
  Opus 3. The final card asks for contracts and flows between cards, and Opus did just that. Codex is often
  short of quota, so the question was whether Opus finds more when given another job.
- **Trial (2026-12-24):** three past runs of one personal project, rebuilt as they were when their final review
  started. All three were approved by Opus then, while Astra raised 13 P0/P1 (4 P0). Each was reviewed again
  twice by Opus xhigh, blind to the earlier finals: once with the usual card (control), once with a card that
  says "assume something is broken, and find it by trying" (rules, tests, failures).

  | | Control | Breaker |
  |---|---|---|
  | P0/P1 raised | 1 | 10 |
  | of Astra's 13, raised as P0/P1 | 1 | 6 |
  | of Astra's 4 P0, found | 1 | 1 |
  | runs approved | 2 of 3 | 0 of 3 |
  | time, cost for all three | 30 min, $12.5 | 25 min, $11.2 |

  - All 10 are real: the wrong code each test finding names was put in a copy and the tests stayed green; the
    others were reproduced or read in the source.
  - By kind: 6 are tests that do not catch a case the card names, 3 are faults in the product (the control
    found 1 of them), 1 is an evidence script that breaks the rule on heavy jobs.
- **Limits:** the breaker's card was written after reading Astra's findings on these runs, so the numbers
  flatter it. One project, one try per side. Its card itself says a test that stays green is a P1; the control
  saw one of the same gaps and rated it P2. Both missed 3 P0 and most of Astra's faults in the product
  (input deleted when two paths coincide, a failed write counted as zero spend), so it does not replace a
  second model family.
- **Status: trial**, `review.breaker`, off by default, on for all of the owner's projects. It sits beside the
  main final reviewer and only with quota to spare.
- **Measure:** cards `*.final-review-breaker`: the P0/P1 the main final review of the same round did not raise,
  split into product faults and test gaps, and how many the run fixed.
- **Bar (suggested):** keep it if, over 10 runs, at least a third have a real product P0/P1 only the breaker
  raised. If it finds test gaps alone, move that check to the per-card review instead.

## Fewer plan critique rounds

- **Question:** why does a plan take several critique rounds? No run since 2026-12-13 had every advisor
  approve in round 1.
- **Data** (249 advisor rounds of 34 runs since 2026-12-13; P0/P1 per round, mean):

  | Model | round 1 | round 2 | round 3 |
  |---|---|---|---|
  | Fable | 2.5 | 0.7 | 0.2 |
  | Opus | 4.2 | 2.3 | 0.9 |
  | Neon | 4.1 | 1.9 | 0.9 |
  | Astra | 8.4 | 6.9 | 6.5 |

- **Cause 1, roster's own limit:** a review's `## Result` had at most 15 lines, so a verdict and 14 findings.
  26 of Astra's 61 rounds hold exactly 14, and no round of any model, here or in the 391 before, holds more.
  After a round at the limit Astra raised 8.3 P0/P1 in the next one, after a shorter round 2.9.
- **Cause 2, the fixes:** of the 81 P0/P1 Opus and Fable raised in round 2 or later, about 58% were in text a
  fix had written or left half changed, about 32% had been there and were missed, and about 10% came from
  outside (a rebase, another run, a new decision). The findings were real. Typical fix faults: a wrong path,
  value, figure or library behaviour; a new mechanism not followed on existing data or on failure; a check
  that cannot pass or cannot fail.
- **Limits:** one reader sorted the 81 by hand. The limit's effect is a correlation: a plan with more faults
  also fills the limit more often. Astra's later findings were not sorted this way.
- **Status: applied:** a review lists every P0 and P1, and the 15 lines hold for the rest; the lead and the
  session flow take the smallest fix and check its claims before the next round.
- **Measure:** Astra's rounds with 14 or more findings, P0/P1 per round, rounds per plan, and the share of
  later findings that sit in a fix. First critiques should get longer and later ones shorter.
- **Bar (suggested):** at the end of January 2027, Astra's round 2 mean under 4 P0/P1. If round 1 grows and
  round 2 does not shrink, the limit was not the cause: look at the seat instead.

## Rules borrowed from another agent kit

- **Source:** three rules of an outside agent kit, compared with roster by two reviews.
- **Data** (1,627 review cards, 4,074 P0–P2 finding lines; 129 plan critiques, 507 P0/P1):
  - critiques do raise findings against the user's `A<n>`, some with a fact the user lacked (a project
    rule the answer broke), and the session flow said only "fix the P0/P1", so a main session could
    turn the user's decision over by itself;
  - about 19 of the 507 plan P0/P1 name a card still saying what an earlier fix changed;
  - the reviewer's "AI mistakes" lens is mostly found already: tests that cannot fail (16 lines), mocks
    (36), a second copy of existing code (33); suppressions (`noqa`, `@ts-ignore`) appear in 5 of 4,074.
- **Applied:**
  - the advisor names the `A<n>` a finding goes against and the new fact; preferring another choice is P2;
  - the main session leaves an `A<n>` as it is and asks the user, with the concern, the fact and the options;
  - before the next critique round it searches every card for the wording that round changed.
- **Dropped:** the reviewer lens: reviewers find the class already, and it would add lines to every review
  turn.
- **Measure:** plan P0/P1 that name stale wording after a fix, and `A<n>` changed without a user answer.
