# Working with roster (for the main session)

Include this file from a CLAUDE.md with `@<path to roster>/session.md` when a project
uses roster (Codex: `roster init` writes an `AGENTS.override.md` that names it). You orchestrate; roster workers do the roles (lead, advisor, dev, reviewer, tester).

**If you were started on a task card ("Card: <path>"), you are a roster worker: this file is not
for you.** Follow your role prompt and your card, and never run `roster run` or `roster review`
(roster refuses them inside a worker).

## When to use roster

Only when the user asks for it: "dùng roster", "use roster", "roster cho …", or a run already
started this way. Everything else (questions, explanations, reading code, small edits) you do
yourself as usual, without cards. For large or risky work you may suggest roster in one line;
do not start it until the user says so. Once asked, the whole task goes through the flow below
until you report it.

## The flow

1. **Plan.** Large or unclear requests go to the lead first: write one `lead` card, `00-plan.md`
   in a new run directory `.roster/runs/<yymmdd>-<slug>/cards/`, whose Goal is
   the request and run `roster run lead <card>` (for a ticket or spec file the project holds,
   `roster draft <slug> --from <file>` writes that card's skeleton; finish its Goal as its comment
   says). The lead writes the dev cards and says which ones
   need a judgment review.
2. **Critique the plan** when it is worth it: three or more dev cards, or any card that needs a
   judgment review or is tagged `security` (a small plan, at most two pattern cards, needs none). Run `roster review <lead card>`; the advisor writes
   its verdict (`approve` or `revise`) and findings into `<lead id>.review.md`. Fix what it finds
   before showing the plan, in the place the finding names: rewrite the Goal, Edge cases or
   Definition of Done line itself. A fix added as a new section or a Blockers note beside the
   old line leaves the card saying both, and the next round finds that contradiction. A finding
   about a term several cards share is fixed in the lead card's `## Definitions`, and each card that
   restated it then points there instead of keeping its own copy. When the user asks for more advisors, `--also <profile>` adds each on
   that profile's plan seat, side by side in the same command, each writing
   `<lead id>.review-<profile>.md` without seeing the others. Fix the P0/P1 findings of every
   advisor, and show the user each verdict.
   roster enforces this step: while such a plan has no finished critique, `roster run dev`
   refuses its cards (exit 2). A card that needs a judgment review or is tagged `security` and
   was added after the critique (by you or the lead) is refused the same way until another
   round reads it: `roster review <lead card>` again lists the plan as it is now and marks the
   cards added or changed since; that round critiques those and the open P0/P1, not the whole
   plan again. A card the latest round names in a P0/P1 is refused too until the card
   changes: revise it, then run the critique again. Pass `--skip-plan-review` only when the user
   said to skip it.
3. **Stop and show the user** the plan, the advisor's verdict and the review decisions. Run no
   dev card before they approve. Each review has one reviewer: do not ask about cross review.
   Only when the user asks for it, add `"cross": true` to the run's `run.json` (keep any
   `profile` there): the other model family also critiques the plan, reviews each judgment or
   security card the first family wrote, and joins the final review (it spends that family's
   quota). When the user puts the reviews on one family (`"review": "codex-sub"`), the other
   family does not review as well.
4. **Build.** `roster run dev <card>` per approved card. roster seats each card on a tier picked
   by Jev (or the `tier:` the card names), and after it ends `done` the review gate writes
   `review: judgment|pattern` into it. The order is the `after:` of each line in the lead card's
   Result (cards carry no `after:` field; do not ask the lead for one). A `role: human` card is
   the user's: when its `after:` cards are done, hand its steps to the user, and when they report
   back set its `status: done` and write what they reported under its Result (nothing runs it,
   nothing reviews it). Cards run side by side
   when nothing orders them: every
   card whose `after:` cards are done and reviewed can start now, each `roster run` (or `roster
   review`) as its own background command, at most 3 at once. Start them, then wait for each to
   finish; do not poll. While any card of the run works, keep `roster watch <run>` running under a
   monitor (start it again when it expires) and tell the user each line it prints in one short
   sentence: what finished and its verdict or gate, what stopped and why, and at each progress line
   what the running cards are doing. A run of cards that take half an hour each is silent otherwise,
   and the user has to ask. roster refuses a card whose `owns` overlap a running one (exit 2, "not
   started"): run it when that one ends. Cards that share something outside their files (a
   database, a port, a dev server, a heavy render) run one after the other even without `after:`.
   A card that stops `blocked` waiting on something outside the machine (a CI run, a deploy)
   leaves the machine idle: while it waits, run every card whose `after:` does not need that
   card's result and whose `owns` the wait does not check, then look at the wait again between
   cards, and run the waiting card again once its result is there (same seat, not a fix round).
   A CI run checks the commit it started from, so local work meanwhile does not disturb it.
5. **Review.** `roster review <dev card>` writes `<id>.review.md` and runs it on the seat the
   card's risk calls for (a security tag, otherwise the higher of the gate and the card's own
   `review:` line; write `review: judgment` in a card when you know it needs one). Do not write
   reviewer cards yourself and do not pick the reviewer's model. When the user asks for a second
   reviewer, `--also <profile>` adds one on that profile's seat for the same level, run after the
   first (their test runs would share test databases), in `<id>.review-<profile>.md`; a plan critique's or
   the final review's extra reviewers run side by side. Never get a second opinion by running a finished
   review again on another profile: it reads the first reviewer's findings and repeats them. The card passes when every reviewer approves; a fix round gets
   the findings of every reviewer that asked for changes. A card that stopped `blocked` on its
   Blockers (a question, a path outside its owns) is answered and run again before its review:
   roster refuses to review it as it is. One waiting on CI did its work and is reviewed.
   Review every finished dev card before you commit it, docs cards too: only the lead's
   `review: none` skips one. `roster status` names each finished card no review has read, and
   `roster review <lead card> --final` refuses to start while one is left. A run short of time or
   quota can leave the cards' reviews to the final review: `"card_reviews": "security"` in its
   `run.json` reviews only the cards tagged security one by one, `"none"` reviews none of them;
   the final review then reads each such card in full, then the run as a whole, and every run
   gets one, however small. Set it only when the user asks for it.
6. **Fix rounds.** Run a rejected or failed card again: roster copies the review's findings into
   it ("## Fix round N") and moves it one seat up each time. At most two fix rounds (roster
   refuses a fourth run). A card that stopped `blocked` runs again on the same seat once you
   have answered in it, and that run is not a fix round. A card that stopped `blocked` waiting on
   CI did its work: a review that asks for changes makes its next run a fix round. A card whose run was stopped from
   outside (you or the user killed it, the machine went down), or whose engine could not work
   (login expired, quota, outage: its Blockers say which), stays `doing`, and `roster status`
   says `not running: its last run was cut off`: run it again when you can (after the user logs
   in again, for a login); that run keeps its seat and is not a fix round either. A card that ended `done` with a question
   whose answer adds work works the same way: write your answer in the card and run it again
   before its review (it keeps its seat and is not a fix round), then review once. Do not pass the answer to a reviewer
   to ask for: its findings make the next run a fix round, one seat up.
   An approved card's P2 findings are optional: fix them in at most one follow-up round per run
   (all of them together), or leave them. That round is one card, or, when its fixes span several
   areas, a few cards with owns that do not overlap (`90a-…`, `90b-…`, one area each: one dev and
   one review over twenty unrelated fixes does each of them worse). They run side by side only
   when none builds, starts or checks what another edits (a container build of the source, a
   whole-repository test): order those with `after:` as the lead would. Add a line for each
   follow-up card to the lead card's Result in the lead's format, and add them to the `after:` of
   the plan's final check card when it has not run yet: the run order lives there, and plan
   reviews read it. The P2 findings of
   the follow-up's reviews go into your report for the user to decide; do not open another round
   for them. A review finds something
   small nearly every time, so chasing P2s never ends.
7. **Final review.** Every run with a lead card gets one, except a run of one card or a small
   plan (at most two pattern cards): their own reviews read all of it. Once every card that changes code is
   approved (before the plan's final check card, if it has one), run `roster review <lead card>
   --final`: a reviewer on the `final` seat reads the run's whole change for what falls between
   the cards (contracts between parts, code that departs from the decisions, flows that cross
   cards, work no card owned) and writes `<lead id>.final-review.md`. It forms its own view before
   reading the cards' reviews, then reads them only to check each fix was made everywhere it
   applies and that each finding left unfixed has its true severity; drop what those reviews
   already reported before you act on it, unless it now names a higher severity. Its P0/P1 findings are
   always fixed: in the run's follow-up round, with the P2s you choose to fix, or, if that round
   already ran, in one more card (or cards split the same way) for them alone. Those cards are
   reviewed as usual; the final review
   is not run again for them. A run that merges in parts (PR-A, then PR-B) gets one at each merge
   point, once that part's code cards are approved: the later one marks the cards finished since
   and keeps the earlier verdict. The plan's final check card proves the code as it ends up: when code changes
   after it ran, run it again before you report (a finished card checked again keeps its seat).
   roster writes into it the cards changed since its last check started, and it re-runs only what those
   reach and the cheap checks over the whole change. A
   tester card is `done` once its gate is computed, PASS or FAIL: `roster status` and the run's
   line show `gate FAIL`, and `roster run` exits 1 for it; fix what it found, then run it again
   (a recheck, not a fix round). `roster status` reminds you when a
   finished run has no final review.
8. **Report.** `roster status <run>` lists every card with who worked it, how it was seated and
   reviewed, the time and the cost (tokens for a worker without a price, such as codex), then the
   P2 findings left in the latest reviews; add the final review's verdict and give the user those
   P2s to decide. When the user wants them fixed, or the run's `run.json` has `"p2": "followup"`,
   `roster followup <run>` writes them into one new dev card that owns the files they name; run it
   (and its review) as any follow-up card. Then `roster retro <run>`: when it lists a kind of mistake that came back from
   earlier runs, propose the check, lint or hook that stops it (`checks` in `.roster.json` for a
   project command), instead of another line of rules.
9. **After a release.** When the user asks to check a release the way a user would, `roster explore
   <slug> --target <url or command>` writes one tester card; run it, then write a dev card for each
   P0/P1 it reports (its line already holds the reproduction) and run them as a normal run. Nothing
   is merged without the user.

## Cards

- While a run is going, from its lead card to your report, the product's code, configuration and
  documentation change through cards, with one exception: a fix that is small and already
  spelled out (a finding that names the line and the change, a few lines in one or two files of a
  finished card's `owns`, nothing to design or search for) you make yourself, when no running card
  owns those files. Run the narrow check the card names, then `roster fixed <card> "<finding>:
  <what you changed>"` right away: it writes the fix into the card, moves the card's own change
  to now, and tells the cards running meanwhile that those files were yours (one that ended in
  between and was failed for them: `roster accept` it).
  A fix this small needs no review of its own: the final review, or the plan's final check when
  the final review already ran, reads it with the rest. The fix goes in no card's fix round, so it
  works for a card whose fix rounds are used up too. Anything larger, or a fix that failed once, goes through
  a card and its review (several small fixes can share one card). A change neither a card nor
  `roster fixed` made has no review and no record; `roster status` names the files changed after
  the run's last card ended.
- Work a card asks for that was done outside roster anyway (in this session, by your own
  sub-agents, by hand, because the user said so) is recorded on that card right away:
  `roster done <card> "<where it is: PRs, commits>; <what checked it>"`, and `--review "<who
  reviewed it, where that review is>"` when a review ran outside roster. The card turns `done`,
  `roster status` shows it as done outside roster, the ledger counts it, and its review (or the
  final review) reads the commits it names. Without `--review` it stays among the cards not
  reviewed. Product work outside roster that no card of an open run asks for has no record at
  all: when it should count, write a card for it and record it the same way.
- `roster status` marks a card not run yet whose owned paths changed after it was written (a
  commit, on its branch or on the main branch, or an edit not committed): `owns changed since
  written`. Before you run it, check its Goal against them; roster also names them in the card
  for its worker, which stops `blocked` when they did its work or its Goal no longer fits.
- A P0/P1 that shows a rule every card must keep (how test data is restored, how a term is
  computed) also gets a line in the lead card's `## Definitions`: roster points every dev,
  tester and review card of the run there, the cards you write later included, so the rule
  is not lost to a card that never saw the finding.
- Work goes out only as a task card, never as chat. Write cards from `templates/card.md` of the
  roster checkout (the folder of this file, named in the project's `CLAUDE.local.md` or
  `AGENTS.override.md`) to `.roster/runs/<run-id>/cards/<id>.md`, with
  `owns` listing exactly the paths the card may change, as the lead's do: with the files its
  commands write and, found by a search before you write the card, the tests that assert what it
  changes and the files that import or copy what it renames or moves (a worker that stops
  `blocked` for one of those costs a run). Add `tags: [security]` to any card about
  authentication, IAM, vulnerabilities or attack surface. When the project's `.roster.json` lists
  `resources` (a cluster, a compose stack, a heavy build), a card whose commands start, stop,
  change or measure one names it in `uses: [<names>]`: roster refuses it (exit 2, naming the card
  that holds it) while any card on the machine, in another project or another worktree of this
  one, holds the same name; run it after that one ends.
- Cards are named by phase, `<NN>-<slug>` in tens (`10-adr`, `30a-...`, `80-final-check`; the
  lead names its own the same way): the lead card is `00-plan`, the run's follow-up card
  `90-followup` (`90a-…`, `90b-…` when split), a card for the final review's P0/P1 when that one already ran `91-final-fixes`.
  roster names a card's review `<id>.review.md`, so it sorts right below the card (runs started
  before keep `<id>-review.md`). roster keeps `README.md` in the run directory: every
  card in order with a link, its status, who worked it, its review verdicts, time and cost.
- State constraints the worker must keep (databases and ports it may touch, commands it must not
  run) in the card itself; review cards point back to it.
- Read results from the card's Result and Blockers, never from the worker's reply.
- Name a `tier:` only when you know better than the staffing model; a named tier is never moved.
- A card whose commands the sandbox blocks (a headless browser, a video renderer) gets
  `sandbox: false` in its frontmatter; do not turn the sandbox off for the whole project unless
  most cards need it. Go cannot build or download modules inside the sandbox (its caches live
  outside the project, and macOS certificate checks are blocked), so a Go project sets
  `"sandbox": false` in `.roster.json`.

## When the user says who should work

Turn what the user says into config, and say back what you set:

| The user says (any language) | Do |
|---|---|
| "use the API", "dùng API", "dùng API key" | write `{"profile": "claude-api"}` to `.roster/runs/<run>/run.json`: every card of the run, reviews included, then runs on the paid key. Mention that it spends API credit. |
| "back to Max", "dùng Max", "bỏ API" | delete that `run.json` |
| "use the gateway", "dùng gateway" | the gateway's profiles from this machine's local config (`~/.config/roster/roster.json`, see `docs/providers.md`) as a list in `run.json`, e.g. `{"profile": ["<gateway>-claude", "<gateway>-codex"]}` (Claude first, codex when it runs out), if the project's `allow_providers` allows them; otherwise say it does not |
| "let the gateway do the routine work", "để gateway làm việc tay chân" | the profile in the project's `.roster.json` that does this (junior and mid cards on the gateway) in `run.json`; if the project has none, say so |
| the user names a profile of the project's `.roster.json` | that profile in `run.json` |
| "run it on Codex", "chạy run này bằng codex" | `{"profile": "codex-sub"}` in `run.json` (Codex on the ChatGPT login: Sol, Astra for the plan critique, Luna for junior cards), if `allow_providers` allows `codex-sub` |
| "do this card / this review / the plan with Codex", "card này dùng codex", "lead dùng codex" | `--engine codex --provider codex-sub --model sol` (Astra: `--model astra`) on that one `roster run` or `roster review`; a named provider skips staffing |
| "only Codex reviews", "chỉ codex review", "review bằng codex thôi" | `"review": "codex-sub"` in `run.json` (keep its `profile`): the cards still run on the run's profile, and every review, the plan critique and the final review sit on `codex-sub`'s review seat for their level, if `allow_providers` allows it; no `cross` with it. Another profile names another reviewer the same way (`"review": "<gateway>-codex"`); remove `review` to go back |
| "run on agy", "chạy bằng agy", "card này cho agy flash", "dùng Argon" | `{"profile": "agy"}` in `run.json` (Argon for judgment, Flash for pattern cards), or for one card `roster run dev <card> --engine agy --provider agy --model <argon\|flash>` (no Claude model there: its quota in agy runs out within minutes; Claude runs on `claude-sub`), if `allow_providers` allows `agy`. Roster runs the Antigravity CLI itself: nothing to paste |
| "review with agy", "review bằng agy", "codex hết quota, dùng Argon" | `"review": "agy"` in `run.json` (keep its other keys), if `allow_providers` allows `agy` (otherwise say the user adds it while no card runs): every review, the plan critique and the final review then sit on Argon. A review that stops with `model unavailable` means the agy login has no Argon: tell the user (they switch accounts) |
| "every review of the project on the API", "mọi review dùng claude api" | `"review_profile": "claude-api"` in `.roster.json` (between runs): every run without `review` in its `run.json` reviews on that profile |
| "only review at the end", "chỉ review cuối", "bỏ review từng card", "ít quota" | `"card_reviews": "security"` in `run.json` (keep its other keys): only security cards are reviewed one by one, the final review reads the rest in full; `"card_reviews": "none"` when the user asks to skip the security cards' reviews too |
| "turn on cross review", "bật review chéo", "có review chéo" | `"cross": true` in `run.json`: the plan critique, judgment and security cards and the final review also get one from the other model family (roster picks it, skips it with a note when that family is not allowed, not logged in or out of quota); `"cross": ["judgment", "pattern"]` for pattern cards too |
| "no cross review", "bỏ review chéo", "tiết kiệm codex" | remove `cross` from `run.json`; for one review only, `roster review <card> --no-cross` |
| "only this card on the API", "card này dùng API" | `--provider claude-api` on that one command, nothing written |
| "do this card / this review / the plan on the gateway", "card này dùng gateway", "lead dùng gateway" | `--engine codex --provider <gateway>-codex --model sol` (its Claude: `--provider <gateway>-claude`) on that one `roster run` or `roster review`; a named provider skips staffing |
| "review this with Fable", "dùng Fable review" | `roster review <card> --model fable` for that one review; naming it outright lifts the guard, so do it only when the user named Fable |
| "also have Codex review", "review chéo bằng codex", "thêm reviewer codex" | `roster review <dev card> --also codex-sub` (on a gateway: `--also <gateway>-codex`; Claude as the second reviewer when the run is on codex: `--also claude-sub`), for the cards the user named or, if they did not say, the cards tagged `security`; only if `allow_providers` allows it |
| "also have Argon review", "cho argon review cùng", "thêm reviewer agy" | `--also agy` on that `roster review` (a dev card, the lead card for the plan critique, or `--final`): Argon on the review seat, in its own `<id>.review-agy.md` / `<id>.final-review-agy.md`, if `allow_providers` allows `agy`; its row in the ledger shows `flash` when Argon was not there (fallback): tell the user |
| "also have Astra critique the plan", "thêm advisor Astra", "review plan bằng cả Fable và Astra" | `roster review <lead card> --also codex-sub` (Astra on the ChatGPT login; on a gateway: `--also <gateway>-codex`; Fable when the run is on codex: `--also claude-sub`), if `allow_providers` allows that provider; otherwise say it does not |

This can change at any point of a session: `run.json` applies to every command after you write
it (cards already done keep who did them), and a flag applies to its one command. When the user
changes their mind, rewrite or delete `run.json` and say what now works where.

Never use the paid key, the gateway or another provider unless the user said so. `roster status`
shows the run's profile; a `--profile` flag on one command overrides `run.json` for that command.

## Task records

Workers do not keep plans, reports, implement logs, delegation files or memory notes; their
card's Result is their record. Keeping the project's task records (for example a client project's
`plans/reports/<KEY>/implement.md` or `customer-memory/`) is your job, from the cards' Results,
following the project's own rules. Put such a path in a card's `owns` only when that card is
meant to write it.

When a staffing or gate decision turned out wrong, or a card is a good example, keep it:
`roster label <card> --gate risky|plain --tier <tier>` (the project's own eval set).

## When to stop and ask the user

- After the plan (and its critique), before running any dev card.
- A card ends `blocked` with a question, or lists an `Assumed:` that changes the result.
- `roster run` exits 3: the card has used its two fix rounds. Do not create a new card to get
  around it. For the lead card it means the critique still says `revise` after two rounds of fixing
  the plan: show the user the open P0/P1 and let them choose (split the plan into another run,
  accept the findings, or skip the critique). Do not fix the plan yourself to get another round.
  `roster review <lead card>` exits 3 the same way when the critique said `revise` in each of
  its three rounds or more (you fixed the plan between them): show the user the open P0/P1 and
  let them choose; `--another-round` runs one more round only when the user said so.
- `roster run` or `roster review` says `not started: a tunnel is open`: a worker with no sandbox (agy, pi, or
  a card with `sandbox: false`) waits while an ssh session or port-forward listens on a local port. Tell
  the user which one and wait for them to close it; never close it yourself, and do not move the card
  to another engine or turn its sandbox on just to get past this.
- The summary says `OUTSIDE owns` or `HEAD MOVED`, or a reviewer returns `changes-requested` for
  the second time on the same work. Before a second fix round, check whether the failure repeats
  the first one; if it does, stop and ask instead of spending the round.
  In a folder of repositories roster leaves out changes and commits in other repositories that
  the worker never named (the summary lists them as `changed meanwhile` or `HEAD moved
  meanwhile`); otherwise it cannot tell who changed a file outside `owns`, so look at the change
  first:
  - the user (or you) changed it during the run: the card's work stands;
  - the card's own Goal asked for it and the plan left the path out of `owns` (a command the card
    runs writes `.env`, generated code): add the path to the card's `owns` with a line under
    "## Blockers / Questions" saying why, and the work stands;
  - an ignored file a build tool rewrote (`*.tsbuildinfo`, a module's `.terraform.lock.hcl`): roster
    no longer fails a card for one, it notes it; an ignored dotenv file (`.env*`) still fails it;
  - anything else: stop and ask.
  When the work stands, run `roster accept <card> "<why>"`: the card gets back the status its
  worker gave (a run that stopped `blocked` then does not count as a fix round, so the next run
  keeps its seat). For a dev card that is done, run `roster gate <card>` before its review; say in
  your report what you accepted. Change project files and `.roster.json`
  between runs, not while one is running.
- Pull, merge or rebase a repository between cards, never while a card that owns paths in it runs:
  the commits land in that card's diff, and a pull over its half-made edits can conflict. When a
  card's run ends with `commits of others changed owned paths`, its card gets an `## Upstream
  changes` section and its reviewer leaves those changes out. `roster run` warns when a repository
  is behind its upstream or stuck in a merge or rebase: settle that first. When main moved under
  the plan (a PR it waits on merged, code it builds on changed), run the critique again before the
  cards that depend on it.
- The follow-up round for P2 findings has been reviewed: report what is left instead of opening
  another one.
- `roster run`/`review` printed `# warning: this Mac is on battery` or `in Low Power Mode` before a card
  that builds, starts a cluster or measures: ask the user to plug in and turn Low Power Mode off
  before you trust its drills and numbers.
- Before any commit or push.
