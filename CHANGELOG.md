# Changelog

All notable changes to roster are written here, in the shape of
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). roster follows
[Semantic Versioning](https://semver.org/): while it is 0.x, a minor version may change the
config, the card format or a command's behaviour; the line here says how to move over.

## [Unreleased]

### Added

- `review.breaker` (trial, off by default): a second final reviewer, on the same seat as the main one, tries
  to break the change: it looks for a place that breaks each rule of the plan, for wrong code the tests let
  through, and for what happens when an outside call fails or hangs. It sits only with quota to spare.

- Extra reviewers nobody asked for by name (`review.beside`, a lead's `cross: [final]`) now sit only while
  their subscription has quota to spare; before, `review.beside` seated them every time. `--also` and
  `"cross"` in `run.json` still seat them always. `roster quota` prints what is left of each subscription.

- `gate.fallback` (default `haiku@claude-sub`): when Jev does not answer (refused, out of credit, down), the
  review gate asks this second model, on another provider. When neither answers, the card gets a judgment
  review; before, it kept the level the lead wrote, so a risky change could get the light review unseen.

- roster's check of evidence scripts also names `<check> && echo ok` lines: `set -e` ignores a failure left
  of `&&`, so the script ended in success with the check failed. The worker fixes them before review.

- A run's final review and final check run alone among the project's other runs (another run's card
  that changes files, or its final step, waits), and `roster status` of an open run says which other
  open runs can run beside it.

- `roster init` / `build` add a `commit-msg` hook to each repository of the project, kept out of
  the shared repository, that refuses a message naming roster, a card or a run of the project
  (`roster commit-msg <file>`); `roster remove` takes it out.

- `"dropped": "<why>"` in a run's `run.json` marks a run the user dropped: its cards no longer run,
  `roster status` shows why, and its paths stop being excused in other runs' final reviews.

- agy model `orchestrator` (Orchestrator (Neon)), run without `--effort`, which agy refuses for it.

- An agy session can be the main session: in a project that allows an agy provider, `roster init`
  writes `.agents/rules/roster.md` (`trigger: always_on`), which points it at roster's guide, since
  Antigravity reads neither `CLAUDE.local.md` nor `AGENTS.override.md`. An initialised project gets it
  by running `roster init` again; `roster remove` deletes it.
- Before a plan critique or a final review, the main session offers Codex beside the main reviewer
  (`--also codex-sub`) as the recommended choice when the project allows it, agy (`--also agy`) as the
  other one: Claude alone approved plans and
  finals in which Codex found real P0 and P1. A project that wants it every time sets `review.beside`
  (`{"plan": ["codex-sub"], "final": ["codex-sub"]}`): the seat runs side by side unasked when codex can
  take it, and one whose engine stops (quota, login) leaves the main one deciding.
- A lead whose threat model rates a failure as lost, leaked or misplaced data writes `cross: [final]` in its
  card, and the run's final review gets a second reviewer from another model family (`"cross": false` in
  `run.json` turns it off).
- A worker turn the engine cut off (quota, login, outage, a refusal of the whole chain) records why in the
  ledger (`stop`), kept when a guard then fails the card; a fallback that finished leaves none.
- A mix profile can seat the work on cards with a tag apart (`"tags.docs": "claude-sub"`); the shipped
  `claude-agy` writes its docs cards on Claude.
- A claude worker stops after 500 turns, and the worker rules say to wait on a long command in one call
  instead of checking on it turn after turn.
- The ledger keeps each review finding's severity, kind and the relative path and line it names
  (not its words), every gate question's probability, not only the highest, and how many parts a
  long diff took and what was left unread.

- A gate question can carry its own threshold and stay out of the borderline band
  (`{"text", "threshold", "borderline"}`), and `gate.trial` adds `contract`, `concurrency` (0.5) and
  `failure` (0.7) when `"gate_trial": true` is in a run's `run.json` or the project's `.roster.json`; off by
  default.

- The lead writes a `threat model` Definition (who runs the change, who can reach it, what a failure
  costs), and reviewers rate security and robustness findings against it: an attacker or event outside
  it is P2. A plan with dev cards and no such line goes to its critique as a P1.

- The gate removes credential-like values from the whole diff before it splits and sends it (key
  blocks, cloud keys, API tokens, the value of `password`/`secret`/`token` assignments, a dotenv
  file's text), keeping the key; one outside test paths that is no placeholder sends the review to the
  security seat (`review_on: secrets`). The ledger counts them by kind, never their values.
- A later review round tells its findings apart in the ledger: on a line the fix changed (`from_fix`)
  or on one the round before read unchanged (`missed_earlier`); `roster retro` prints both. The review
  card keeps the trees it read (`reviewed_tree`, `previous_tree`).
- Trial, off by default: `"review_spec_first": true` (run.json or `.roster.json`) gives reviewers the dev
  card's spec and the diff inside their own card and asks for their own pass (`## Own pass`) before they
  open the dev's Result and evidence. The ledger notes each review's order, whether it opened the dev's
  claims before writing its pass, and whether it wrote one.
- The ledger keeps a code-changing card run's `trees` (base, head) and `paths` (`owns`), and a main-session
  fix's new `trees`, so a change can be replayed later from the ledger when its card is gone;
  `roster stats --import` adds them for the cards of earlier runs.
- `docs/proposals.md` records each proposal and trial: what was tried, the result with its sample size,
  its status, and when and how to measure it again; ADR 0006 says why the ledger keeps card trees.
- Three plan check warnings, off by default (`runner.PLAN_WARNINGS_ON`): a Definition of Done command
  whose failure cannot show (`dod-masked`), a card naming a file another card owns with no `after:`
  between them, `after:` followed through other cards (`unordered-path`), and a changed dependency
  manifest without its lock file (`companion`). None reached 70% right on 30 past plans, so none is on.

### Changed

- Reviews and plan critiques list every P0 and P1 they found; the 15-line limit of `## Result` now holds
  for the rest only. With 15 lines in all, long critiques stopped at 14 findings and the rest came out
  round by round. Lead and session flow: a fix to a plan is checked like new text before the next round.

- Dev and reviewer: code that every request, job or log line passes is tested failing itself, and must
  not stop its caller unless it is a security guard; such a failure on bad data is P0 or P1, not
  "contrived". Advisor: the cards named before a finding's dash are the ones to change.

- The `opus` and `sonnet` model names are now Claude Opus 5.6 and Sonnet 5.6 (`claude-opus-5-6`,
  `claude-sonnet-5-6`; were 5.5), at the same API price; seats and efforts stay. Run `roster build`
  in each project to put the new ids into its `.claude/agents/roster-*.md`.

- Jev is now Jev 1.16 (`typesafe/jev-1.16-20261216`; `jev113` keeps 1.13 for comparison). On the
  labeled sets it matches 1.13: gate 65/66 at 0.5 with no risky change missed (its one miss sends a
  docs change to a judgment review), staffing 19/20 exact, judge 24/24; and it holds 66/66 up to 0.9,
  where 1.13 starts to miss risky changes from 0.8.

- Profile `agy` seats junior and mid dev and tester cards and the pattern roles on Gemini Helium
  (`helium`, `gemini-helium`) instead of Gemini 4 Hydrogen, which Helium replaces in every plan, Free
  included; the `hydrogen` model name is gone.

- Codex's final and security reviews run on Astra 6.3 xhigh (were Sol 6.2): on a security card Astra
  found 2 P0 and 7 P1 where Opus approved, and Astra 6.3 comes with about 3 times Astra 6.2's plan usage. One Astra xhigh review of a large run can take a quarter of the 5-hour window;
  out of quota it falls back to Sol.

- The plan advisor names the user's `A<n>` a finding goes against and the fact the user did not have;
  the main session asks the user rather than changing that answer, and before another critique round
  searches every card for the wording the round changed.

- `roster run --skip-plan-review` takes what the user said to skip the critique
  (`--skip-plan-review "run it as it is"`) and writes it into the card's staffing line and the event
  log; a skip that lifted nothing records nothing. Move over: add the user's words where you passed the
  bare flag.

- A run's `README.md` names each seat's model with its version (`astra 6.3 high (codex-sub)`,
  `neon 4 high (agy)`), read from the id its provider maps the alias to, and gives the final review a
  row of its own instead of listing it with the plan critique on the lead card's row.

- roster needs Python 3.13 or newer (was 3.11); CI tests 3.13 and 3.15.

- A reviewer rates a security or robustness finding as P2 when its input is one the threat
  model's user would not give in ordinary use (a hand-built path alias, a crafted malformed file),
  unless the threat model or a plan decision names such inputs.

- An advisor rates a gap a worker would close the obvious way (a loose DoD line, a spare path in
  `owns`) as P2, P1 only when following the card builds or proves the wrong thing, and rates
  security and robustness against the plan's threat model as a reviewer does.

- Cross review: a list in `run.json` covers what it names (`plan`, `final`, dev-card levels), so
  `"cross": ["final"]` is one extra review of the whole run; a list used to add the plan and the final
  review as well. The reviewer from the other family than Claude is agy (was Codex); agy's and Codex's
  work gets Claude.
- The lead sizes cards by what a split buys: steps that change the same files one after another go in
  one card, long work whose parts own disjoint paths goes in several, checked first for a shared
  `after:`, `uses`, port or manifest that would make them run in turn anyway.
- A gate part whose call fails on the way is asked once more; one still without an answer counts as
  unread instead of failing the gate, so a risk found in another part keeps its level and its seat. The
  gate fails only when no part answers.
- A worker that writes a path a card running beside it owns fails its own `owns` check (it used to count
  as the other card's whatever wrote it), and what a worker writes under `.roster/` is checked from its
  calls: its card, a dev or tester card's `evidence/<card id>/` (now its own without the lead listing
  it) and its `owns`; the lead the cards of its run. Writing, deleting or moving another card or the plan
  fails the card; a deletion there that no call of the worker names is noted, not failed.

- The gate reads a diff longer than 60,000 characters in parts of up to 60,000, one Jev call each,
  each risk at its highest over the parts, instead of only its first 60,000 characters; in such a
  diff rendered diagrams and lock files go by name only. A diff past 8 parts goes to judgment review
  (`review_on: unread`) unless a question fired. A diff of 60,000 characters or less is asked as before.

- A plan problem roster finds in code that the advisor confirms does not apply (the named test asserts
  nothing the change touches) is a P2 naming what it checked, not a P1 that costs the plan a round.
- The dev role keeps scratch copies, previews and probes under `$TMPDIR`, outside the project.
- The gate's `deletion` question leaves out temporary files, build output, caches and data a test
  created for itself: test teardowns, `make clean` and runbooks that only describe deleting no longer
  reach a judgment review on it. `evals/gate` gains 21 labelled cases for `facts`, `deletion` and
  `untrusted` (66/66 at 0.5).
- The codex `astra` alias runs GPT-6.3 Astra (`gpt-6.3-astra`).
- A dev in a fix round fixes each finding's mistake wherever it recurs in the files it owns, not
  only the lines the review named.
- `roster stats` reads each card's first gate (a later one reads the change after a fix round), puts
  the level its review ran at beside the gate's, and counts the gated cards that had no review.

### Removed

- The shipped `claude-api` provider and profile (a paid Anthropic key in `ANTHROPIC_PAID_KEY`). To keep
  using a key, declare the provider in `~/.config/roster/roster.json` with `"auth": "x-api-key"`
  ([machine-only config](docs/providers.md#machine-only-config)). Otherwise a `run.json` or `.roster.json`
  that picks `claude-api` as its profile stops with `profile 'claude-api' not found`; the name left in
  `allow_providers` does nothing.

### Fixed

- A sandboxed claude worker can write the `uv` cache roster points it at; on macOS every `uv run` failed
  until the worker found another folder.
- `roster status` of a final check that runs again no longer shows the gate of its last run.
- `roster watch` no longer says a final check `started` at the moment it writes its gate line.
- `roster status | head` no longer ends in a traceback: when the reader of its output goes away, a command
  finishes its work in silence, and `roster watch` ends.
- `roster status` and the review show the probability of the question that decided the gate (new card field
  `review_on_p`); a trial question outside the borderline band was named beside another question's number,
  such as `judgment 0.04 failure` for a failure answer of 0.70. `is borderline` now stands only beside an
  answer the band raised, not one the gate sent to judgment itself.
- `roster watch`, and every other command, hands each line to a pipe as it is printed: a monitor saw
  nothing before.
- `roster run --dry-run` says why a real run would be refused: a question with no answer, a plan its
  critique holds, a spent budget.
- A card counts as running until roster has checked its limits and asked the gate: `roster watch` reports
  it done once, at the end, `roster review` refuses it until then, and no card on the same paths starts
  in between.
- A plan critique's P0/P1 that names several cards is met when one of them changes, not only when each
  does; the one left as it was runs with a warning that names the other.
- `roster status` and `roster followup` leave out a P2 whose lines all changed after its review (counted
  apart), and show the main session's later `roster fixed` note beside the ones still listed.

- A section a lead drops from its own plan (a draft its card files replaced) is no longer put back;
  its brief, and any section of another role's card, still is.

- The plan check gives one line, not one per file, for owned files in a worktree the plan makes
  before its dev cards run.

- `roster status` no longer lists a file as changed after the run's last card when a card recorded
  with `roster done` owns it and the file changed before that record: that card's review reads it.

- The review of a card done outside roster whose work is a merge commit points the reviewer at the
  files its conflicts left (`git show --cc`), a resolution git rerere reused from an older merge
  included.

- The plan check no longer tells a card changing an `index` file to own another folder's
  `index` test, nor a card to own a test that lives in another repository of the project.

- A lead may write what its own card's `owns` lists under its run (a findings file beside the cards):
  roster allowed it only the cards and failed a lead that wrote nothing else.
- A lead's `after:` may name a card by its number alone once the card has been reviewed: its review
  cards (`10a-x.review.md`) shared the number, so `10a` named several cards and the order went unchecked.
- An agy seat with an effort runs again: agy 1.6 refuses `--effort` (`not supported for model
  "gemini-4-neon"`) and lists the effort in the model id, so roster asks for `gemini-4-neon-high`.

- A plan critique that approves and lists `P1 resolved …` lines no longer holds the cards they name:
  roster read each such line as an open P1, so a dev card waited on a change the critique had already
  accepted. The next round's scope and `roster watch` count no closed finding either.

- A worker is no longer failed for a file outside its owns that it only named as the start of another
  path: editing `.env.example` claimed `.env`, which the card running beside it wrote. The note on
  cards that ran alongside names each card once.
- A reviewer `--also` added whose engine stopped (quota, login, outage) is closed `failed` and the others
  decide, as one `review.beside` seats is: left `doing`, the later rounds ran without it and the run
  showed a card doing for good, with no command to close it. `--also` on a later round seats it again.
- The note on the cards that ran alongside one names a card of another run with its run
  (`261216-feed/00-plan.review`): two runs side by side hold cards of the same names, which read as one
  card twice.

- The final verdict of a run counts a seat beside the final review that started a moment before the
  main one: side by side, a Codex seat asking for changes started 2 s earlier and `roster status` said
  `approve`.
- roster replaces a card whole when it updates it, so advisors running side by side no longer stop with
  `card has no frontmatter` when one reads the cards while roster rewrites another's.
- A codex command of several lines that only reads a card (a script over other files, then `sed -n` of
  the card) no longer counts as writing it, so an advisor is not failed for a change someone else made.

- A card that was running when the machine crashed or restarted no longer reads as running: its entry
  kept a process id that a new process could get after the restart, holding its paths and resources.
- A fallback step to a worker with no sandbox (agy, pi, `sandbox: false`) is skipped while a tunnel is
  open: only the first seat was checked, so a quota stop could start agy beside the tunnel.
- A cross reviewer with no sandbox (agy) while a tunnel is open is skipped with a note; it used to stop
  the review command after the main review had run.
- An agy worker's reply is its last message: agy's `response` joins every message of the session, so
  progress notes before the three lines made most agy replies read as malformed.
- A spec-first review card no longer leads the reviewer to the dev's evidence before the own pass: its
  diff command took the paths under review, which hold the evidence folder when the dev card owns it.
- A script fed through a heredoc that writes a file through a variable (`p='…'` then `open(p, 'w')`)
  counts as writing it: a spec-first review whose own pass was written that way read as having opened
  the dev's Result first.
- The cross final review a lead asks for (`cross: [final]`) gives way to a reviewer the user picked
  (`--profile`, `"review"` in `run.json`), and the worker rules let a lead write that one field.
- A cross reviewer is picked against the engine the work or the main final review ended on after a
  fallback, and none is added on an engine that was just cut off.
- A cross reviewer is skipped as cut off only when its engine stopped (its card left `doing`): one a
  guard failed is an error of the command, not a quota note. None runs when the main review did not
  finish, and `roster status` asks for the main final review even when a cross one is done.
- A run that asks for a cross final review (the lead's `cross: [final]`, or `final` in `run.json`'s
  `cross`) gets its final review however small: one card, a small plan or a small lite run.
- `roster review --final` ends with the round's `final verdict`, the worst of its final reviews.
- A reviewer that a fallback moved onto the other family (main or `--also`) counts as that family: no
  cross reviewer is added beside it.
- `roster status` prints each run's `final verdict`: the worst of its latest final review round (main and
  cross), leaving out a cross card from an earlier round.
- The command that writes a spec-first reviewer's own pass no longer counts as opening the dev card
  because the text it writes names it.
- A spec-first review card refreshed for a new round takes the evidence folder out of its paths under
  review too.
- A script heredoc no longer counts as writing a file it only compares with (`>`) or as writing the
  watched file when it writes another one, and a delimiter with a hyphen (`END-PY`) is read as one.
- A spec-first review card leaves the dev's evidence folder out of its paths under review, and a diff
  that leaves the evidence out (`':(exclude)…'`, `':!…'`, `':^…'`) does not count as reading it.
- `roster stats --import` leaves out a card that runs now: it used to count it once from its unfinished
  log and again when the run ended.
- A lead card that stopped `blocked` on its questions no longer stays `blocked` once every question
  is answered: the first card of its plan to start marks it `done`.
- agy refusing an account ("not eligible for Antigravity") stops a card as a failed login, not an API
  error.
- A review that names kinds no longer counts its status lines on earlier findings (`P1 … resolved`,
  in any language) as new findings in the ledger and `roster lessons`; the reviewer role asks for
  `Resolved:` / `Still open:` lines.
- A fix round escalated to a tier seated like the one before says so (`; the same seat as before`),
  instead of reading as a stronger worker.
- The dev role's paragraph on which tests to run is its own bullet again, not the end of the one on
  secrets.

## [0.1.0] - 2026-12-08

First versioned release; earlier work is in the git history.

### Added

- `roster --version` prints the release and the commit it runs from.
- `roster doctor` says whether a newer roster is out (it asks the remote at most once a day).
- `roster update` brings a git-clone install up to date; it refuses while roster runs work or
  while the clone has changes of its own.

[Unreleased]: https://github.com/anhnvcoder/roster/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/anhnvcoder/roster/releases/tag/v0.1.0
