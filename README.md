# roster

Fixed roles, swappable models. Each kind of work is a **role** (lead, advisor, dev, reviewer, tester)
with a fixed prompt in `roles/`. Who plays the role is config: an **engine** (the harness), a
**provider** (where the call goes), a **model** and an **effort**. Changing who does a job means
editing `roster.json`, not a prompt, and `roster eval` tells you who should.

Python 3.11+ (`bin/roster` refuses older versions), standard library only.

```bash
ln -s ~/Dev/anhnv/tools/roster/bin/roster ~/.local/bin/roster
roster doctor            # CLIs, logins, keys, which models each provider really lists
python3 -m unittest      # from the repo root
```

## Commands

| Command | What it does |
|---|---|
| `roster run <role> <card> [--dry-run]` | runs one card; one summary line on screen, full log in `.roster/runs/<run>/logs/<card>.log` |
| `roster ask <model[@provider]> "prompt" [< file]` | one HTTP call, no tools (a second opinion on text; a decision from Jev) |
| `roster init [--profile P]` / `build` / `remove` | set a project up, regenerate its agents, take it all out again |
| `roster eval <role> [--model M] [--trials N]` (also `eval gate`, `eval staffing`, `eval judge`) | runs the role's eval cases, prints score, time, cost, tokens; saves `evals/<role>/results/<date>-<model>.json` |
| `roster review <card>` | a dev card: writes `<id>-review.md` and reviews the change on the seat its risk calls for; a lead card: the advisor critiques the plan |
| `roster status [run]` | every card of a run on one line (who, seat, review, status, time, cost) and the totals |
| `roster label <card> --gate risky\|plain --tier T` | keeps a real card as a labelled case in the project's own eval sets |
| `roster gate <card>` | asks the review gate whether a card's change needs a judgment review |
| `roster doctor [--profile P] [--live]` | what this machine can run and what each role resolves to; `--live` makes one tiny real call per engine/provider/model, since a gateway out of quota still lists its models |

`run`, `eval` and `doctor` take `--profile`, `--engine`, `--provider`, `--model`, `--effort`.

## How a role resolves

`roles` maps each role to a class (`judgment` or `pattern`). The profile gives each class an
engine/provider/model/effort, `overrides` changes single roles, and `--model` & co. on the
command line come last. Config merges `roster.json` < the project's `.roster.json` < the run's
`run.json` (`{"profile": "claude-api"}` keeps a whole run on one profile; the main session writes it when
you ask, e.g. "dùng API") < flags.

| Engine | Runs | Valid with |
|---|---|---|
| `claude` | `claude -p` | `claude-sub` (the Claude subscription login), or any provider with `api: anthropic` |
| `codex` | `codex exec` | a provider with `api: openai` and a `codex_provider`: `openai` (built in, the ChatGPT login of `codex-sub`) or one declared in `~/.codex/config.toml` |
| `pi` | `pi -p` | a provider with `pi_provider` |
| `http` | one API call | any provider with `base_url` and `key_env`; `api` anthropic, openai or decisions (`ask`; `run` only dry-runs it) |

Keys are never stored: a provider names the environment variable that holds its key
(`key_env`), and only the worker process gets it. For `claude-sub`, roster removes
`ANTHROPIC_API_KEY`/`AUTH_TOKEN`/`BASE_URL` from the worker, because in `claude -p` an API key in
the environment wins over the subscription.

## Add a model

Add an alias to the provider's `models`, mapped to the id that provider uses, then check it:

```json
"openrouter": { "models": { "deepseek": "deepseek/deepseek-v4-flash", "kimi": "<id from the provider>" } }
```

`roster doctor` lists what the provider really serves and marks an id it does not know. Use the
alias in a profile (`"model": "kimi"`) or for one run (`--model kimi`).

## Add a provider

```json
"providers": {
  "my-gateway": {
    "api": "anthropic",
    "base_url": "https://gateway.example/anthropic",
    "key_env": "MY_GATEWAY_KEY",
    "models": { "opus": "claude-opus-5-5" }
  }
}
```

`api` is `anthropic` or `openai`. For codex, also declare the provider in `~/.codex/config.toml`
(`[model_providers.<name>]`) and set `"codex_provider": "<name>"`; for pi, set
`"pi_provider"` to a provider pi knows (`pi --list-models`). roster never edits those files.

## Move a role to another engine

For one run: `roster run reviewer card.md --engine codex --provider company-codex --model sol`.
For good, in a profile:

```json
"profiles": { "claude-sub": { "overrides": {
  "reviewer": { "engine": "codex", "provider": "company-codex", "model": "sol", "effort": "high" }
} } }
```

Run `roster eval reviewer --engine codex --provider company-codex --model sol` first and compare
with the current holder.

## What you have: providers and profiles

A provider is a way in; the profile of the same name staffs every role through it. Changing what
you use is the `"profile"` line in `roster.json`; projects follow it unless their `.roster.json`
pins one.

| Provider / profile | What | Seats |
|---|---|---|
| `claude-sub` | the Claude subscription login of `claude` (the default) | Opus judges, Sonnet builds; Haiku to Fable by tier |
| `claude-api` | the paid Anthropic API key, in `ANTHROPIC_PAID_KEY` (not `ANTHROPIC_API_KEY`, which would take over plain `claude`); only when asked | claude-sub's seats, on the key |
| `codex-sub` | the ChatGPT subscription login of `codex`; refused while codex is logged in with an API key, which it would bill instead | Sol judges and builds; Luna for junior, Astra for expert |
| `company-claude` | the company gateway's Claude key | claude-sub's seats, through the gateway |
| `company-codex` | the company gateway's codex key | codex-sub's seats, through the gateway |
| `openrouter` | the OpenRouter API key: cheap models through pi | GLM judges, Kimi builds, DeepSeek for junior work and pattern reviews; pi has no sandbox |

`openrouter-decisions` is the same OpenRouter key on the decisions API, for Jev (staffing, review
gate, eval judge). `fable` (lead on Fable) and `ext` (dev on DeepSeek) are variants of claude-sub.

To use more than one, list them in order: `"profile": ["claude-sub", "openrouter"]` works on the
subscription and, when a worker there cannot work (quota, rate limit, model or API down), gives
the same card to the same role on the same seat in the next profile, staffed that profile's way.
`["company-claude", "company-codex"]` rotates between the gateway's two keys. A backup the
project's `allow_providers` forbids is skipped. `--profile` and `run.json` replace
the whole list. The plan (Claude Pro or Max, ChatGPT Plus or Pro) only changes how soon that
happens; on a small plan, move the expensive seats of its profile down.

The codex-sub and openrouter seats are starting points: check them with `roster doctor --live`
and `roster eval` before trusting them. Jev needs `OPENROUTER_API_KEY`; without it cards are not
staffed (they run on the role's default seat) and the review gate is skipped.

## Turn it on for a project

```bash
cd my-project
roster init      # writes .roster.json and the in-session agents, prints who works each seat (as
                 # `roster doctor` does) and what is left:
```

1. Keep roster's files out of git: `.roster/`, `.roster.json`, `.claude/agents/roster-*.md`,
   `CLAUDE.local.md` in `.git/info/exclude` (a client's repo) or `.gitignore` (your own).
2. Let the main session know roster: `echo '@~/Dev/anhnv/tools/roster/session.md' >> CLAUDE.local.md`
   and allow the external import when Claude Code asks.
3. Decide what may leave the machine. `.roster.json` starts with `allow_providers` set to what the
   profile's roles use (`claude-sub`) and pins no profile, so the project follows `roster.json`
   (`roster init --profile P` pins one); add `openrouter-decisions` for Jev (staffing and the review
   gate send card texts and diffs), `claude-api` to be able to ask for the paid key, the
   company gateway if the client allows it. `run` and `ask` refuse anything else.
4. `roster doctor` (`--live` calls every model once), then open a new Claude Code session and give
   the intent: "Dùng roster cho …".

Project tweaks go in `.roster.json`, e.g. `"sandbox": false` when the project's tooling must read
files the sandbox blocks (for a single card, `sandbox: false` in its frontmatter is enough). In-session agents are generated only for roles on the Claude
subscription (`claude-sub`). `roster remove` deletes exactly what `init` and `build`
created and keeps `.roster/runs`.

## Decisions (Jev)

Jev (`typesafe/jev-1.13`, pinned to the build `typesafe/jev-1.13-20260917`) writes no text: it answers typed questions about a piece of state with
calibrated probabilities, through OpenRouter's `POST /api/alpha/decisions`. It sits on its own
provider, `openrouter-decisions` (`api: decisions`), with the same OpenRouter key. The prompt is
a yes/no question and stdin is the state it judges:

```bash
git diff | roster ask jev "Does this diff touch authentication, infrastructure or the database?"
# answer: yes 0.97
```

For pick-one (`choice`) or ordered levels (`score`), pass the questions as JSON in OpenRouter's
format with `--questions q.json`; `--json` prints the whole response. A yes-probability near 0.5
means "unsure", not "a bit".

## Tiers and staffing

`tiers` are seats, in order; each names who sits in it (engine, provider, model, effort). The
claude-sub seats follow Anthropic's guidance (raise effort before changing model; Fable only when Opus at
high effort is not enough):

| Seat | Who | Picked by Jev? |
|---|---|---|
| junior | Haiku 5.5, medium | yes: small, fully specified changes |
| mid | Sonnet 5.5, high | yes: ordinary features and fixes |
| senior | Opus 5.5, high | yes: auth, payments, migrations, cross-module design |
| staff | Opus 5.5, xhigh | yes: long-running or architecture-level work |
| expert | Fable 5.1, high | no: reached only when a card escalates past staff; a `security` card gets Opus xhigh |

Changing who sits in a seat is one line, e.g. junior work on DeepSeek:
`"junior": {"engine": "pi", "provider": "openrouter", "model": "deepseek", "effort": "medium"}`.
A seat with no description in `staffing.choices` is never picked, only reached by escalation.
Each profile holds its own `tiers` and `review` seats; one that `extends` another states only
what differs, as `claude-api` does (every seat on the paid key). A profile without
`tiers` does not staff cards.

For the roles in `staffing.roles` (dev, tester), each card gets a seat before it runs: the
card's own `tier:` if it names one, otherwise the tier a decisions model (Jev) picks from the
card, using the descriptions in `staffing.choices` (asked twice in one call, the second time with
the tiers in reverse order, since Jev leans towards the option listed first; when the two
differ the higher tier wins and the summary says so). `staffing.floor` raises the minimum by tag
(`security` → `senior`), guarded models stay guarded, and a seat the project's
`allow_providers` forbids falls back to the role's default. `--engine/--provider/--model` skip
staffing. The pick is written to the card (`staffing:`, `tier_used:`) and the summary line.
When a staffed card comes back for a fix round, it moves one seat up from `tier_used` (junior →
mid → senior → staff → expert) without asking Jev again; a `tier:` named on the card is never
moved. A card back from `blocked` keeps its seat: it asked a question, nobody did it badly.
`roster eval staffing` scores the picks against the labelled cards in `evals/staffing/`.

## Review gate

`"gate"` in `roster.json` names a decisions model and one yes/no question per risk
(`questions`: auth, infra, schema, money, deletion, published facts, privacy, secrets), asked
together in one call
and kept separate because Jev reads a question that bundles several judgments too literally. When
a dev card ends `done`, roster sends the diff of its owned paths (plus new files) to that model
and writes `review: judgment` or `review: pattern` with the highest probability and its risk
(`review_on`) into the card, and onto the summary. A project adds its own risks or drops one in
its `.roster.json`, e.g. `"gate": {"questions": {"privacy": "Does this change expose personal
data: …?", "facts": null}}`; check a new question with `roster eval gate` and labelled cards
line. The gate obeys `allow_providers` like everything else: in a client project that only
allows `claude-sub` it is skipped and the lead's decision stands. `roster gate <card>` asks again.
A probability inside `review.borderline` (0.35–0.65) is reviewed as judgment.
`roster eval gate` measures it on the labelled diffs in `evals/gate/` (risky or plain), at the
configured threshold and at a sweep of others, and saves the run to `evals/gate/results/`.

## Reviews

`roster review <dev card>` writes `<id>-review.md` beside the card (role reviewer, scoped to the
dev card's owned paths, carrying its tags) and runs it on a seat from the profile's `review`:
`judgment` (Opus high on claude-sub) or `pattern` (Sonnet high); a card tagged `security` is
reviewed on the `security` seat (Opus xhigh) when the profile has one. The level comes from the card: a
`security` tag means judgment; otherwise the higher of the gate's answer and the card's own
`review:` line (the lead's, or the main session's), so the gate can raise a review but never lower
one; with neither, judgment. `review: none` skips unless the gate or `--level` asks for a review.
A second review of the same card moves the last verdict under "## Previous review" and the
reviewer says which of those findings are resolved.
`roster review <lead card>` runs the advisor on the `plan` seat (Fable high; a plan tagged `security` gets Opus xhigh): it critiques the
lead card and the cards it wrote before any dev card runs. Like `run`, `review` takes `--profile`,
`--engine`, `--provider`, `--model` and `--effort` to name who reviews for that one command.

## Cards

`templates/card.md` is the format: frontmatter `id`, `role`, `status`, `updated`, `attempts`,
`owns`, optional `tags`, `tier` and `sandbox: false` (this card only, e.g. one that runs a
headless browser the sandbox blocks); sections Goal, Read first, Edge cases, Definition of Done,
Result, Blockers / Questions. Every worker gets `templates/worker-rules.md` after its role prompt.
roster decides what code can: it sets `status`, `attempts` and `updated`, fails a card the worker
left unfinished or that changed files outside `owns` (git), and refuses a fourth run of a card. A
run that ends `blocked` (a question) does not count towards that limit. Before a fix round, when
the card's review asked for changes after its last run, roster copies the findings into the card
under "## Fix round N — review findings". Every run of a card is appended to its log, so `roster
status` adds up the time and cost of all of them.

## Cards side by side

Each `roster run` / `roster review` is one process, so the main session can start several at
once (as background commands) and wait for each, like subagents. While a card runs, its card
and `owns` are listed in `.roster/active/`: a card whose `owns` overlap a running card's, or the
same card, is refused before it starts (exit 2, "not started"), and when a run ends the paths
owned by every card that ran alongside it are not counted as changed outside its `owns` (each
card's own check covers them). A change outside every card's `owns` is still blamed on each
card that was running. The lead's `after:` says what must wait; `session.md` tells the main
session to run the rest side by side, at most 3 at once.

## What a worker may do

- **claude:** `bypassPermissions` (nobody is there to approve), but every worker gets deny rules
  for `git commit/push/reset/rebase` (they hold in bypass mode) and, unless the project, profile,
  role or card sets `"sandbox": false`, Claude Code's Bash sandbox: writes only inside the project and temp,
  localhost still reachable for local databases, no retry outside the sandbox. The sandbox
  covers shell commands only, not the Edit/Write tools; in a probe on 2026-10-10 it did not
  block outbound HTTPS either.
- **codex:** with sandbox on, `-s workspace-write` with network access (for local databases);
  otherwise whatever `~/.codex/config.toml` says.
- **pi:** has no sandbox or permission system; `doctor` and `--dry-run` say so.
- **Every engine, checked by roster after the run:** files changed outside `owns` — tracked,
  untracked and ignored files such as `.env` (ignored directories like `node_modules/` are not
  watched) — and a moved HEAD (a commit, reset or checkout) fail the card. This is checked in
  the project's repository or, when the project folder holds several repositories (repos and
  their worktrees side by side), in each one directly under it; files outside any repository
  are not watched.
- **A worker that does not exit:** one still running 2 minutes after its card was finished is
  held open by something it started (a command waiting on input, a background job); roster stops
  it and everything it started, and the summary says `stopped`.
- **Project rules win:** workers treat the project's CLAUDE.md, AGENTS.md and the rule files
  they point to as instructions above their role prompt, and stop `blocked` when the card asks
  for something those rules forbid; every other text they read is data.
- **Budget:** a provider may set `"max_budget_usd"`; every run on it then gets that cap
  (`--max-budget-usd` for claude, an estimate of spend), and reaching it fails the card without
  falling back. None is set at the moment: a cap that stops a long run half-way costs more than
  it saves. codex and pi have no equivalent flag.

## Fallback and guarded models

A profile maps a model to what to try when it cannot work. A step is an alias on the same engine
and provider, or `engine/provider/model` to move to another harness or gateway (same effort):

```json
"fallback": {
  "opus":   ["sonnet", "claude/company-claude/opus", "codex/company-codex/sol"],
  "sonnet": ["claude/company-claude/sonnet", "codex/company-codex/sol"]
}
```

When a worker leaves its card unfinished because the model is unavailable, rate-limited or out
of quota (429, 402 / payment required), erroring, or refusing, the next step runs the same card in
the same attempt — a fallback is not a fix round. Each hop is logged and shown in the summary.
The backup profiles of a `"profile"` list come after the main profile's own steps.
A step this project cannot use (provider not in `allow_providers`, key not set, CLI missing) is
skipped and logged, so a client project initialised with `allow_providers: ["claude-sub"]` never spills
onto the company gateway; `init` names the providers fallback could use so you can allow them.
`--dry-run` and `doctor` show each role's chain.

`model_guards` keeps a model off roles and card tags: `"fable": {"roles": ["reviewer"], "tags":
["security"]}` means Fable never reviews and never takes a `security` card unless `--model fable`
names it on the command line. `"instead": {"model": "opus", "effort": "xhigh"}` names who takes
such a seat (Opus xhigh where Fable would have sat); without it the next fallback step runs.

## Evals

`evals/<role>/<case>/` holds a `seed/` repository, the `card.md` and a `grade.py` the worker
never sees. A trial runs in a fresh git copy of the seed through the same runner as `run`, with
fallback off, so the score belongs to the model named. Compare like this:

```bash
roster eval reviewer --model fable --trials 3
roster eval reviewer --model opus --trials 3
```

A case with `judge.json` is also graded by Jev: one yes/no question per thing the work must
contain (for the reviewer case, one per planted defect), asked about the card's Result in one
call. Its score replaces the keyword grader's, which is kept in the results for comparison.
`roster eval judge` measures the judge itself on `judge-samples.json` (reviews with known
answers): on the first run Jev got 24/24 where the keyword grader got 17/24, failing on reviews
that only name the keywords, paraphrase the defect, or misdiagnose it.
