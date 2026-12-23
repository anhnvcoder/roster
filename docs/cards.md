# Card

A card is one Markdown file: a frontmatter (the fields below), then the task in plain sections. One card is
one job for one worker. The template is at `templates/card.md`.

## Naming

- `id` is the card's name and matches the file name, named by phase: `<NN>-<slug>`.
  - NN is the card's step in run order. Count in tens (`10`, `20`, …) so a card can be inserted later
    (`25-`); any number from `01` to `79` is fine.
  - Cards of the same step that run in parallel add a letter (`30a-`, `30b-`).
  - The slug says what the card does: `00-plan`, `10-adr`, `30a-gateway-ratelimit`, `80-final-check`,
    `90-p2-followup`.
  - The number says whether the card runs before or after the final check:

    | Number | Card |
    |---|---|
    | `00` | the lead's plan |
    | `01`–`79` | the main work, in run order; a card added while 80 has not run yet also goes here (`65-`, `75a-`) |
    | `80` | final check (a tester card), always the last step of the main work |
    | `81`–`89` | not used |
    | `90`, `91` | review follow-ups: `90-…` is the run's follow-up round (the P2s to fix, the final review's P0/P1; split as `90a-`, `90b-`), `91-final-fixes` fixes the final review's P0/P1 when the 90 round already ran |
    | `92`+ | work added after 80 has run; 80 then runs again as a recheck |

    `roster run` warns (does not block) on a dev or tester card numbered `81`–`89`, and on a card under 80
    that has not run yet while a final check card of the run is already `done` (it should be a `9x` card).
    P0/P1/P2 are the review's severities ([review](review.md#review)).
- A card's review is `<id>.review.md`, the final review is `00-plan.final-review.md`. The `.` sorts after the
  card name, so a review always sits right below its card.
- Runs started before this naming keep `<id>-review.md`. roster recognizes a review card by `role:`
  (reviewer, advisor), not by its name, so a dev card may be called `30-review-page`.

## Files of a run

Every file of a card in `.roster/runs/<run>/` carries the same id:

| File | Contents |
|---|---|
| `cards/<id>.md` | the card |
| `cards/<id>.review.md` | the card's review or critique |
| `prompts/<id>.md` | the role prompt + shared rules, joined, sent to the worker |
| `logs/<id>.log` | every run, appended |
| `evidence/<id>/` | the card's evidence when the lead gives this folder in `owns`: commands run and their output, screenshots, check scripts; the reviewer reads it before the diff |
| `run.json` | the run's own config ([config](config.md)) |
| `README.md` | rewritten by roster after each `run`/`review`/`status`, when the run's cards are named by phase. At the top: total work and review minutes, total spent, and a line when the run is lite. Then one row per card in order: link, role, status, worked by (model, effort, provider), time, spent, its reviews (verdict, who reviewed), review time, review spent. "Spent" is money where the engine reports it and the share of the plan's 5-hour and weekly quota windows where it reports them. At the end, reminders: a missing or outdated final review, cards not reviewed, files changed after the last card ended that no card made. Do not edit by hand |

## Frontmatter and sections

| Field | Written by | Meaning | Example |
|---|---|---|---|
| `id`, `role` | lead | card name (matches the file name), role: `lead`, `dev`, `tester`, `reviewer`, `advisor`, `human` | `30-db-schema`, `dev` |
| `status` | lead `todo`; worker, roster | `todo`, `doing`, `done`, `blocked`, `failed` | `done` |
| `updated` | worker, roster | last change, UTC | `2026-12-05T19:48:36Z` |
| `attempts` | lead `0`; roster | number of runs (fix rounds after a review count too) | `2` |
| `owns` | lead | paths the card may change, one per `- ` line; roster fails a card that changes anything else | `src/app/`, `tests/` |
| `tags` | lead, optional | `security` for a card about authentication, authorization, vulnerabilities; `docs` for a card whose work is writing for readers (notes, documentation, eval or test data written by hand), reviewed at judgment like `security`; a project may give its seat to another model ([config](config.md#rosterjson-the-projects)) | `[security]` |
| `uses` | lead, optional | shared resources the card holds ([config](config.md#shared-resources)) | `[k3d-dev, port:3002]` |
| `sandbox` | lead, optional | `false`: turns the sandbox off for this card (a server listening on a port, a browser, installing packages) | `false` |
| `tier` | lead, optional | pins the tier; fix rounds do not raise it | `senior` |
| `worker` | roster | who ran the latest run: `engine/provider/model:effort` | `agy/agy/neon:high` |
| `last_run` | roster | how long the latest run took and what it spent (money, % of the plan's 5-hour/weekly quota) | `5m33s · agy 5h −5% week −1%` |
| `staffing` | roster | why that seat (tier, raised tier in a fix round, sandbox off) | `escalated senior → staff (fix round 1)` |
| `tier_used` | roster | the tier that ran | `staff` |
| `base_tree`, `head_tree` | roster | snapshot of the tree before the first run and after the latest one: the card's own diff | git tree id |
| `review`, `review_p`, `review_on`, `review_on_p` | roster (gate) | the review level the gate chose, the probability the borderline band reads, the risk that decided, that risk's own probability | `judgment`, `0.99`, `schema`, `0.99` |

- A **tier** is the dev seat a card runs on, from the cheapest model to the strongest: `junior`, `mid`,
  `senior`, `staff`, `expert`. A **seat** is one slot of the profile: engine, provider, model, effort
  ([who sits in which seat](seats.md)). Jev picks the tier before the card runs; the **gate** (also Jev)
  reads the finished diff and picks the review level ([Jev](jev.md)).
- The template [templates/card.md](../templates/card.md) has the fields the lead writes; the optional fields
  and roster's fields are in the frontmatter's comment (see the raw file; GitHub's rendered table does not
  show comments).
- Sections: Goal, Read first, Edge cases, Definition of Done, Result, Blockers / Questions.
- Two lines the lead writes in text, not in the frontmatter: `review: judgment|pattern|none` at the end of a
  dev card's Goal (the review level it asks for, [review](review.md#per-card-review)), and the run order as
  `after: <ids>` on each card's line in the lead card's Result list (cards have no `after:` field); a card's
  number alone (`10b`) names it when no other card of the run has that number.
- The result is read from the card's Result and Blockers, not from the worker's reply.
- `role: human`: a step only you can do (accounts, keys, commands that touch the cloud). roster does not run
  it; the main session hands you the steps and marks it `done` when you report back.
- A tester card writes `Gate: PASS` or `Gate: FAIL` as the first line of its Result (its own verdict, not
  Jev's gate). It is `done` once that line is written, PASS or FAIL; `roster status` shows `gate FAIL`, and
  `roster run` exits 1 on FAIL.
- Running a `done` tester card again (for example a final check after a new code-fix card): roster writes to
  the card a `## Recheck — changed since the last check` section listing the dev cards finished after the last
  check started (including cards finished while it ran). The tester reruns only what those cards touched plus
  the cheap checks over the whole change (typecheck, file scope), and keeps the last result for the rest.

## What roster does itself when code can

- **Status:** writes `status`, `attempts`, `updated`, and `worker` (who ran the card:
  `engine/provider/model:effort`, the seat that answered if there was a fallback) and `last_run` (what the run
  just spent, readable without a command: `3m48s · $0.46 · claude week <1%` or `9m12s · agy 5h −4% week −1%`;
  `<1%` is under one percent); a card the worker abandoned is marked `failed`. If a worker deletes or
  truncates an existing section of the card (usually a script writing Result matched the wrong place, where
  Goal quotes the heading name), roster restores that section from the card as it was when the run started,
  with a `roster: put back …` line (a lead may drop a section of its own plan: with its brief whole, that one
  stays out); only when `## Result` is gone entirely is the card `failed`.
- **The card's own diff:**
  - A dev card snapshots the working tree before the first run and after the latest run (`base_tree`,
    `head_tree`), built with a temporary index, without touching the real index or HEAD.
  - The gate and the reviewer use `git diff <base_tree> <head_tree> -- <owns>`, so a later card is not charged
    with changes an earlier card left at the same path.
  - In a folder holding several repos, each repo that `owns` falls in has a pair, written as
    `<repo>=<tree id>`.
- **Round limit:** the first run plus at most 2 fix rounds; the 4th run is refused (exit 3). A lead card is the
  same: if the critique is still `revise` after 2 lead fix rounds, `roster run lead` is refused, and the main
  session asks you (split the plan, accept the findings, or drop the critique). Not counted:
  - a run that stops `blocked` to ask (the next run keeps the same tier);
  - a run that finishes the work and stops only to wait for CI (`STATUS: blocked — waiting on …`): counts as
    `done`, and running again to read the CI result does not count;
  - running a `done` card again when no review has asked for fixes (rechecking, taking the answer to its
    question, a tester card rechecking after Gate FAIL).
- **The lead's questions:** a decision that is yours the lead writes as a `- Q<n>: … — recommended: …` line in
  the lead card's Blockers / Questions; if an answer would change the set of cards, the lead does not write
  dev cards yet but stops `blocked`. The main session asks you round by round and writes `- A<n>: …` below.
  While a `Q<n>` has no `A<n>`, `roster run` refuses every dev and tester card of the run (exit 2), even with
  `--skip-plan-review` ([ADR 0004](adr/0004-lead-questions-hold-the-plan.md)). Once every `Q<n>` has its
  `A<n>`, the first card of the plan to start marks a `blocked` lead `done`.
- **Plan check before the critique:** the `after:` order (two cards with overlapping `owns`, the final check,
  cycles) and the wording of each card (missing Goal/DoD, a DoD that greps the whole `git diff`, the project's
  `plan_rules`, restating `## Definitions`) go into the critique card as findings
  ([workers](workers.md#running-in-parallel)).
- **Checks after a dev card's run:** `limits`, the project's `checks`, scripts and the evidence folder;
  failures are written to `## Over the project's limits`, the same worker fixes them once, not counted as a
  fix round ([workers](workers.md#what-roster-checks-after-each-run-every-engine)).
- **Fix round:** when the latest review asks for fixes (`changes-requested`), the next run of the card is a
  fix round: roster copies the findings into the card as a `## Fix round N — review findings` section and
  raises the tier by one (unless the card pins `tier`, or is already at `expert`).
  - A `done` card with a question whose answer adds work: the main session writes the answer into the card and
    runs it again before the review, instead of having the reviewer ask for that part (that would become a fix
    round and raise the tier).
- **Work done outside roster:** `roster done <card> "…"` writes to `## Done outside roster` (when, in which
  PR/commit, what was checked; `--review` adds a `- review: …` line) and sets `done`, without changing
  `attempts`. A card already `done` through its own run is refused (a small fix after that is `roster fixed`).
- **A card not yet run whose paths have changed:** commits after the card's `updated` that touch `owns` (at
  HEAD, or at `origin/HEAD`/`main`/`master` that the card's checkout does not have yet) and uncommitted
  changes to files in `owns` after that time: `roster status` shows `owns changed since written`; the first
  run writes them into a `## Changed since this card was written` section so the worker checks them against
  the Goal, does what is still missing or stops `blocked`.
- **Logs and cost:** every run is appended to `logs/<id>.log`; `roster status` adds up the time and cost of
  all of them, `roster stats` reads the machine's shared event log; `roster retro <run>` looks back on a
  run, `roster followup <run>` gathers the remaining P2s into one card (that card carries `sandbox: false` and
  the `uses` of the dev cards that own the files it changes, since their checks are its checks too).
