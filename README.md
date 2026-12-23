# roster

**roster turns a Claude Code or Codex session into the coordinator of an AI team with fixed roles, swappable
models and checks done in code.**

- **Fixed roles:** one AI plans (lead), another critiques the plan (advisor), several each do a part of the
  work (dev, tester), another reviews each part (reviewer), and one does the final check. You talk only to the
  main session.
- **Swappable models:** each role runs on the model you seat there: Claude, Codex, Gemini (through the
  Antigravity CLI, `agy`) or other vendors' models (OpenRouter, DeepSeek). Each task runs in its own process
  with a clean context.
- **Checks done in code:** whatever can be checked in code, roster checks in code (the files a task may edit,
  git history, fix rounds, a review before the final one), rather than relying on the model's promise.

Python 3.13+, standard library only. MIT licensed.

## Why

One Claude session that does a large task from start to finish usually runs into three problems:

- **Reviewing its own code**, it has a hard time seeing its own mistakes.
- **The longer the session, the more it forgets**: details from the start of the task get mixed up with the end.
- **No checkpoints:** the model can edit beyond its scope, commit on its own, keep fixing one bug without end,
  and no one measures how much it costs.

## What roster does

- **Splits the work into cards.** Each card is a Markdown file: the goal, the cases to plan for,
  the definition of done (runnable, so it can be checked), and `owns`: the files that card may edit.
- **One fixed prompt per role** in `roles/`: `lead` plans, `advisor` critiques the plan, `dev` does the work,
  `reviewer` reviews, `tester` runs the tests. A step only a person can do (create an account, fill in a key)
  is a `human` card.
- **Three layers of review:** a plan critique before any code, a review of each card after it is done, and a
  final review for what lies between the cards. P0/P1 findings must be fixed before going on.
- **Checkpoints in code:** a card that edits files outside `owns`, changes git history on its own or runs out of
  its 2 fix rounds is stopped; no review means no final review; two cards that share a port or a cluster run one
  after the other.
- **The right model for the right job:** who sits in which seat is configuration (engine `claude`, `codex`,
  `agy` or `pi`; which plan or key pays; model; effort). Routine work goes to a cheap model, money, security and
  infrastructure work to a strong one; a card that fails review moves up a tier on its own. By default
  everything runs on the Claude plan; the plan, the work and the reviews can each sit on another plan
  ([pick a setup](#pick-a-setup)).
- **Trackable:** `roster status` shows for each card who did it, how long it took, what it cost and what the
  review said; `roster watch` reports progress while it runs; `roster stats` gives statistics across all projects.

## When to use roster

roster is slow and thorough on purpose: even a one-card task pays for a plan, a critique of the plan
(about $3.40 a round at API prices), the work and its review ($0.44 to $1.70). Use it where that care pays.

| The work | Use |
|---|---|
| Several parts or about three files and more: a feature, a migration, a refactor across modules | roster |
| Anything that touches auth, infrastructure or deployment, the database schema, money, deleting data, personal data, secrets, running or parsing what users send, or public factual claims (the risks the review gate asks about) | roster, even when small |
| Small but in one of those risky areas (one line in the payment code) | roster with `"lite": true`, or make the change yourself and have it reviewed: `roster done` records it, then `roster review` |
| Questions, reading code, a bug whose fix you already know, a config or wording change, a quick experiment | plain Claude Code (or Codex) |

The main session uses roster only when you say so ("use roster for …"); for large or risky work it may
suggest it in one line.

## Install

macOS or Linux (CI runs the tests on Linux; Windows is not supported). Python 3.13+, standard library
only. roster sends no telemetry: it talks only to the model CLIs and providers you configure, and
`roster doctor` asks this repository's remote whether a newer roster is out. Needs `claude` (logged in to a Claude plan) or `codex` (logged in to
ChatGPT, see [Codex only](#codex-only)); `pi` and `OPENROUTER_API_KEY` (for [Jev](docs/jev.md),
a small model that scores risk) are optional. Without Jev, cards run at tier `mid` (`security` or
`review: judgment` cards from `senior`) and the review level follows the card's `review:` line.

```bash
git clone https://github.com/anhnvcoder/roster.git ~/tools/roster
ln -s ~/tools/roster/bin/roster ~/.local/bin/roster
roster doctor              # CLIs, logins, keys, whether each provider serves its models, who sits where
./scripts/check            # the tests, as CI runs them; run in the repository folder
```

### Update

`roster doctor` shows the version you run and whether a newer one is out. `roster update` pulls it
(a fast-forward of the clone; it waits until no roster run is working). What each release changed is in
[CHANGELOG.md](CHANGELOG.md); to hear of releases, watch the repository's releases on GitHub.

Providers only your machine uses (a company gateway, your own key) go in `~/.config/roster/roster.json`;
do not edit the repo's `roster.json`: [this machine's own config](docs/providers.md#machine-only-config).

## Pick a setup

roster drives its workers through the CLIs you are already logged in to; it never takes a login's token out.
Your main session (where you talk) is Claude Code or Codex. Pick the row for the plans you hold; the
`profile` goes in the project's `.roster.json` (`roster init --profile <name>` writes it):

| You hold | `profile` | Who works |
|---|---|---|
| a Claude plan (Pro, Max) | `claude-sub` (default) | every seat on Claude: Opus plans and reviews, dev from Haiku to Fable by how hard the card is |
| a Claude plan and Google AI Pro | `claude-agy` | Claude plans, reviews and takes the hardest cards; agy (Gemini) does the rest of the dev work and the tests, so the bulk of the work comes out of the Gemini quota |
| a ChatGPT plan | `codex-sub` | every seat on Codex (Sol, Astra, Terra, Luna); open the main session in Codex ([Codex only](#codex-only)) |
| a ChatGPT plan and Google AI Pro | `{"plan": "codex-sub", "work": "agy", "review": "codex-sub"}` | Codex plans and reviews, agy builds |
| an OpenRouter or DeepSeek key | a profile of your own, such as `deepseek` ([other models](docs/providers.md#other-models-openrouter-deepseek-)) | every seat, or only the work in a mix, on that vendor's models in Claude Code's harness; try one card first |

- Each part of a run can sit on its own plan: `plan` (the lead, the plan critique), `work` (dev, tester),
  `review` (card, security and final reviews), and one dev tier apart, such as `"tiers.expert": "claude-sub"`,
  or the work on cards with a tag, such as `"tags.docs": "claude-sub"`
  ([mixing profiles](docs/providers.md#mixing-profiles)).
- Short of time or quota: add `"lite": true` to any of these. Same models, one effort lower, fewer
  rounds; every card is still reviewed ([lite](docs/lite.md)).
- Reviews read best from another model family than the one that wrote the code: in the mixes above the
  code is agy's and the reviews are Claude's or Codex's.
- `roster doctor` shows the seats of the profile you picked, and whether each login works.

## Turn it on for a project

```bash
cd my-project
roster init     # writes .roster.json and the in-session agents, prints who sits where and what is left
```

Then do what `init` prints:

1. **Keep roster's files out of git:** they are yours, not the project's, so ignore them once for every repo
   on the machine: add `.roster/`, `.roster.json`, `.claude/agents/roster-*.md`, `.codex/agents/roster-*.toml`,
   `CLAUDE.local.md` to your global git excludes (`git config --global core.excludesfile`). Use
   `.git/info/exclude` for one repo alone, and the project's `.gitignore` only when the whole team uses roster. The logs in
   `.roster/` hold the workers' whole sessions; `roster doctor` reports an error while any file is left that git
   would commit.
2. **Tell the main session about roster:** `echo '@~/tools/roster/session.md' >> CLAUDE.local.md` (with the path
   you installed to), then allow the external file import when Claude Code asks.
3. **Decide where data may go:** `allow_providers` in `.roster.json` starts with only
   `claude-sub`. Add more when needed:
   - `openrouter-decisions`: lets Jev read cards and diffs;
   - a provider of this machine only (for example a company gateway), when that project allows it.

   roster refuses to send to a provider that is not in the list, even when a prompt tells it to.
4. `roster doctor` (`--live` calls each model once), then open a new Claude Code session (or Codex,
   [Codex only](#codex-only)).

Sample `.roster.json` for one repo and for a folder of several repos: [configuration](docs/config.md#examples).

### Codex only

`roster init --profile codex-sub` sets up a project where every seat runs on `codex` and `allow_providers`
holds only `codex-sub`. With no Claude provider allowed, the main session is the Codex CLI:

- `init` writes `AGENTS.override.md` in place of the `CLAUDE.local.md` step. Codex has no `@import`, and this
  file replaces the `AGENTS.md` in the same folder, so it tells Codex to read the project's `AGENTS.md` (or
  `CLAUDE.md`) and then `session.md`. If you already have your own `AGENTS.override.md`, `init` leaves it alone
  and only prints the line to add. Keep that file out of git like roster's other files.
- Open Codex with full access (`codex --sandbox danger-full-access`): roster writes state outside the
  project (`~/.local/state/roster/`) and starts the `codex` workers itself.
- Cost shows `$?` because codex runs on the ChatGPT plan's quota; `roster status` records the token counts.
`roster remove` removes exactly what `init` created and keeps `.roster/runs`.

### agy as the main session

Antigravity (`agy`) reads neither `CLAUDE.local.md` nor `AGENTS.override.md`, and it drops a workspace rule
without a `trigger:`. So in a project that allows an agy provider, `init` also writes
`.agents/rules/roster.md` with `trigger: always_on`: it points an agy session at `session.md`, and at
`CLAUDE.md` when the folder has no `AGENTS.md`. Run `roster init` again in a project initialised before,
keep the file out of git like roster's other files, and open a new agy session there.

### Commit messages

People read a project's history without the cards. `init` (and `build`) adds a `commit-msg` hook to each
repository of the project (the root, or each repository folder under it): it refuses a message that names
roster, a card or a run of the project, or a fix round. The hook lives in git's own hooks folder, so it never
reaches the shared repository; an existing shell hook keeps its content and gets one line after its first.
A repository whose `core.hooksPath` is a tracked folder (`.husky`) gets none, and `init` says so. `roster
remove` takes the line out again. A tool that rewrites its hooks (husky 4 on `npm install`) drops it: run
`roster build` again.

## Your first run

In the project's Claude Code (or Codex) session, describe the work and say to use roster:

```text
use roster to add CSV export to the orders page: owners only, at most 10,000 rows, a test for each case
```

1. The lead reads the code and writes a plan of cards in `.roster/runs/<run>/cards/`; it may ask you a few
   questions first. An advisor critiques the plan; the main session fixes it until the advisor approves.
2. **You read the plan and say go.** This is the one stop that always comes.
3. The dev cards run (up to three side by side), each reviewed when done; a card the review rejects runs
   again one tier up. At the end, a final review reads the run as a whole and a tester checks it.
4. Read `.roster/runs/<run>/README.md`: every card with who did it, its reviews, the time and the spend.
   Nothing is committed: you decide what to commit and push.

A typical run (the middle half of 83 runs with two cards or more, 2026-11 to 2026-12) has about 10 dev cards
and takes about 7 hours, 4 of them worker time; at API prices its work would cost $43 to $140, which a plan
pays in quota instead. A small change does not need roster: plain Claude Code is quicker.

## Daily use

In the project's Claude Code session, the main session goes through roster **only when you say "use roster …"**;
questions, reading code and small edits stay plain Claude. Once in use, the main session reads and then follows
`docs/session-flow.md`:

```mermaid
flowchart TD
    ask(["You: use roster for …"]) --> lead["① lead: reads the code, splits the work into cards<br/>owns · after · review: judgment / pattern / none"]
    lead --> qs{"lead asks Q1, Q2… with a recommendation?"}
    qs -- yes --> answer["the main session asks you, round by round, writes A1, A2…<br/>a Q without its A: roster holds every dev card"]
    answer -- "the answer changes the set of cards" --> lead
    answer -- "a few lines change: the main session edits the cards" --> pcheck
    qs -- no --> pcheck["roster checks the plan, no model<br/>after · owns · DoD · Definitions"] --> critique{"② critique plan (advisor)"}
    critique -- revise --> edit["the main session edits the cards"] --> critique
    critique -- approve --> stop(["③ STOP: you approve the plan"])
    stop --> dev["④ dev cards: Jev picks the tier, up to 3 cards side by side<br/>roster checks owns, git history, rounds"]
    human[["human card: you do it<br/>accounts, keys, commands that touch the cloud"]] -.->|"after:"| dev
    dev --> after["roster checks after the run, no model<br/>limits · the project's checks · evidence<br/>a finding → the same worker fixes it once"]
    after --> gate["Jev's gate reads the diff → judgment / pattern"]
    gate --> review{"⑤ card review<br/>(skipped with card_reviews, except security cards)"}
    review -- changes-requested --> fix["⑥ fix round: runs again one tier up, at most 2"] --> dev
    review -- approve --> more{"cards left?"}
    more -- yes --> dev
    more -- no --> final{"⑦ final review: the whole run as one change<br/>reads closely every card not reviewed on its own"}
    final -- "P0/P1 (+ P2 worth fixing)" --> follow["9x cards: fix, reviewed as usual"] --> check
    final -- approve --> check{"final check (tester)"}
    check -- "gate FAIL" --> refix["fix what it found, check again (no fix round counted)"] --> check
    check -- "gate PASS" --> report(["⑧ roster status · retro → you decide commit, push"])
```

- ③ is the only required stop when everything goes smoothly. Which model sits in each seat:
  [who sits in which seat](docs/seats.md).
- The main session calls the steps with `roster run` / `roster review`. Jev's tiering and the gate roster does
  itself inside `roster run dev`; roster copies the review's findings into the card itself for the fix round.
- To change who does the work (use the API, use codex review, only a final review, …), say it in words:
  [the table of phrases](docs/who-works.md).
- While a run is going, the main session does not edit the product's code, configuration or docs itself: every
  change goes through a card and a review, except a small fix whose exact fix was named (`roster fixed`).
  `roster status` lists files edited after the last card ended that no card made (in a folder of several repos:
  only within the paths the run's cards own; a file a card recorded with `roster done` owns counts as that
  card's work up to the time it was recorded).
- Work of a card that is still done outside roster (in the main session, a separate sub agent, by hand) is
  recorded right away in that card with `roster done`: the card becomes `done`, `roster status` shows
  `outside roster`, and its own review or the final review reads the commit/PR it names. When a card that has
  not run yet has its owned paths changed after it was written (a commit on its branch or on main, or uncommitted
  edits), `roster status` shows `owns changed since written`, and the first run writes those changes into the
  card for the worker.
- The main session **stops to ask you** when: a card stops `blocked` with a question; a card runs out of its 2
  fix rounds; roster reports edits outside `owns` or a changed HEAD; a review comes back a second time for the
  same issue; a `human` card comes up; before any commit or push.
- The main session always loads `session.md`, only about 1 KB: when to use roster, and to read
  `docs/session-flow.md` before the session's first roster command or after a compact. When the flow changes
  after a run has started, that run's `roster run`/`review`/`status` reminds it once to read it again.

## Commands

| Command | What it does |
|---|---|
| `roster run <role> <card> [--skip-plan-review "<what you said>"] [--dry-run]` | runs one card; a one-line summary, the full log in `.roster/runs/<run>/logs/`; `--dry-run` prints the command and why a real run would be refused |
| `roster review <card> [--level L] [--final] [--also P] [--dry-run]` | dev card: reviews the change; lead card: the advisor critiques the plan, `--final` reviews the whole run; `--also` adds the reviewer/advisor of profile P |
| `roster status [run]` | one line per card: who did it, tier, review, gate, status, time, cost; totals; P2 left; cards not reviewed; final review still missing |
| `roster watch [run] [--every MIN]` | one line for each change of a card in the run (started, done with its verdict or gate, why it stopped), and every MIN minutes (default 10) one line for each running card: how long so far, what it is doing. The main session runs it under a monitor to report progress on its own |
| `roster stats [--project <root>] [--since D] [--import]` | statistics from the machine's shared event log ([eval and statistics](docs/eval.md)) |
| `roster draft <slug> --from <file>…` | creates a new run with a lead card that points at the project's existing ticket or spec file; the main session writes what the file cannot say (scope, constraints, worktree), then runs the lead |
| `roster explore <slug> --target <place>` | creates a run with one tester card that uses the product as a user would (following `feature_map` if there is one), and reports each reproducible bug with evidence; changes nothing, the main session turns P0/P1 into dev cards |
| `roster followup [run]` | gathers the P2s left in the latest reviews into one dev card `9N-p2-followup` that owns the files they name (only writes the card, does not run it) |
| `roster retro [run]` | a look back at one run: cost, cards that needed fix rounds, times blocked, the main session's hand fixes, findings by kind, and the kinds of bug already seen in earlier runs (worth making into a check) |
| `roster lessons [--since RUN] [--min-runs N]` | kinds of bug that come back across the project's runs (by the label the reviewer wrote, or guessed from the wording against old findings), with examples and how code usually blocks them ([review](docs/review.md#finding-labels-and-roster-lessons)) |
| `roster init [--profile P]`, `build`, `remove` | turns roster on for a project, rebuilds the agents, removes it cleanly |
| `roster doctor [--profile P] [--live] [-v]` | tools, logins, providers, Jev, who sits in which seat, what errors remain; `--live` calls each model once; `-v` prints each check step |
| `roster ask <model[@provider]> "prompt"` | one HTTP call, no tools (ask for an opinion, ask Jev) |
| `roster gate <card>` | asks the gate again for one card |
| `roster fixed <card> "<finding>: <what was fixed>"` | the main session fixes a small bug whose exact fix was named: writes it into `## Main session fixes`, moves `head_tree`; does not count as a fix round, no new review (the final review / final check reads it) |
| `roster done <card> "<PR/commit; what was checked>" [--review "<who reviewed, where>"]` | the card's work was done outside roster: writes it into `## Done outside roster`, sets `done`; with `--review` the card is no longer in the list of cards not reviewed |
| `roster accept <card> "<reason>"` | a card that the `owns`/HEAD check marked `failed` by mistake: returns it to the status the worker reported |
| `roster label <card> --gate risky\|plain --tier T` | keeps a real card as a labeled case in the project's eval |
| `roster eval <role> [--case C] [--trials N]` | scores a role on the eval set; `eval gate`, `eval staffing`, `eval judge` for Jev |

`roster watch` runs until it is stopped; `run`, `review`, `eval` take `--profile`, `--engine`, `--provider`,
`--model`, `--effort`; `doctor` takes `--profile`.

## Detailed docs

| Doc | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | the modules, the data, what code decides and what the model decides |
| [docs/adr/](docs/adr/README.md) | architecture decisions and their reasons |
| [docs/seats.md](docs/seats.md) | who sits in which seat at each step, why, the fallback when a model fails |
| [docs/who-works.md](docs/who-works.md) | changing who works in words: each phrase and what it sets |
| [docs/providers.md](docs/providers.md) | providers, profiles, mixing profiles, keys, engines, when a new model comes out |
| [docs/jev.md](docs/jev.md) | Jev tiers cards and the gate decides the review level |
| [docs/cards.md](docs/cards.md) | naming cards, the files of a run, frontmatter, what roster takes care of itself |
| [docs/review.md](docs/review.md) | plan critique, review of each card, cross review, final review, leaving card reviews to the final one |
| [docs/workers.md](docs/workers.md) | running in parallel, what a worker may do, what roster checks after each run |
| [docs/config.md](docs/config.md) | config samples, `roster.json`, `.roster.json`, `run.json`, shared resources |
| [docs/eval.md](docs/eval.md) | each role's eval, the event log, `roster stats` |
| [docs/proposals.md](docs/proposals.md) | proposals and trials: what was tried, the results, status, when and how to measure again |
| [docs/lite.md](docs/lite.md) | using roster with little time and little quota: when not to use it, lite runs (any profile), what else can be cut |

## In the repo

| Path | Contents |
|---|---|
| `bin/roster` | the CLI entry point |
| `lib/roster/` | `config` (merges config, picks who works), `engines` (builds commands), `runner` (runs and checks cards, checks the plan), `limits`, `checks` (project checks, evidence), `staffing`, `gate`, `review`, `active` (running in parallel), `status` (and `followup`), `watch`, `events` (event log, stats), `lessons` (and `retro`), `drafts` (`draft`, `explore`), `doctor`, `project` (init/remove), `evals`, `judge`, `http_call`, `card`; see [architecture](docs/architecture.md) |
| `roles/` | each role's prompt |
| `templates/` | the card template and the shared rules for every worker |
| `session.md` | the part the main session always loads (the project imports it through `CLAUDE.local.md`), about 1 KB; the full flow it reads when using roster is in `docs/session-flow.md`, the table for changing who works in `docs/who-works.md` |
| `roster.json` | shared configuration |
| `docs/` | detailed docs |
| `evals/` | eval sets and results |
| `tests/` | tests (`./scripts/check`, which runs `python3 -m unittest`) |
| `scripts/check` | the check CI runs and a push must pass: the tests, one process per test class in parallel |
| `.pre-commit-config.yaml` | git hooks for contributors, run by [pre-commit](https://pre-commit.com/) (`pre-commit install` once): secrets (gitleaks), whitespace and Python 3.13 syntax before a commit, Conventional Commits on the message, `scripts/check` before a push |
| `.github/workflows/test.yml` | CI runs `scripts/check` on Python 3.13 and 3.15, and the pre-commit hooks on every file |

## License

[MIT](LICENSE). Reporting security bugs: see [SECURITY.md](SECURITY.md); contributing:
[CONTRIBUTING.md](CONTRIBUTING.md).
