# roster

Fixed roles, swappable models. Each kind of work is a **role** (lead, dev, reviewer, tester)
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
| `roster gate <card>` | asks the review gate whether a card's change needs a judgment review |
| `roster doctor [--profile P] [--live]` | what this machine can run and what each role resolves to; `--live` makes one tiny real call per engine/provider/model, since a gateway out of quota still lists its models |

`run`, `eval` and `doctor` take `--profile`, `--engine`, `--provider`, `--model`, `--effort`.

## How a role resolves

`roles` maps each role to a class (`judgment` or `pattern`). The profile gives each class an
engine/provider/model/effort, `overrides` changes single roles, and `--model` & co. on the
command line come last. Config merges `roster.json` < the project's `.roster.json` < flags.

| Engine | Runs | Valid with |
|---|---|---|
| `claude` | `claude -p` | `claude-max` (your Claude Max subscription login), or any provider with `api: anthropic` |
| `codex` | `codex exec` | a provider with `api: openai` and a `codex_provider` declared in `~/.codex/config.toml` |
| `pi` | `pi -p` | a provider with `pi_provider` |
| `http` | one API call | any provider with `base_url` and `key_env`; `api` anthropic, openai or decisions (`ask`; `run` only dry-runs it) |

Keys are never stored: a provider names the environment variable that holds its key
(`key_env`), and only the worker process gets it. For `claude-max`, roster removes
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
"profiles": { "default": { "overrides": {
  "reviewer": { "engine": "codex", "provider": "company-codex", "model": "sol", "effort": "high" }
} } }
```

Run `roster eval reviewer --engine codex --provider company-codex --model sol` first and compare
with the current holder.

## Turn it on for a project

```bash
cd my-project
roster init                 # writes .roster.json and .claude/agents/roster-*.md
echo ".roster/" >> .gitignore
```

`.roster.json` starts with `allow_providers` set to what the profile uses; `run` and `ask`
refuse any other provider, so a client project's code cannot be sent elsewhere by accident.
In-session agents are generated only for roles on the subscription (`claude-max`). `roster remove`
deletes exactly what `init` and `build` created and keeps `.roster/runs`. To guide the main
session, add `@~/Dev/anhnv/tools/roster/session.md` to the project's CLAUDE.md.

## Decisions (Jev)

Jev (`typesafe/jev-1.13`) writes no text: it answers typed questions about a piece of state with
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

`tiers` are seats, junior to expert; each names who sits in it (engine, provider, model,
effort). Changing who does junior work is one line, e.g. from Haiku to DeepSeek:

```json
"tiers": {
  "junior": {"engine": "pi", "provider": "openrouter", "model": "deepseek", "effort": "medium"},
  "mid":    {"engine": "claude", "provider": "claude-max", "model": "sonnet", "effort": "medium"},
  "senior": {"engine": "claude", "provider": "claude-max", "model": "opus", "effort": "high"},
  "expert": {"engine": "claude", "provider": "claude-max", "model": "fable", "effort": "high"}
}
```

For the roles in `staffing.roles` (dev, tester), each card gets a seat before it runs: the
card's own `tier:` if it names one, otherwise the tier a decisions model (Jev) picks from the
card, using the descriptions in `staffing.choices`. `staffing.floor` raises the minimum by tag
(`security` → `senior`), guarded models stay guarded, and a seat the project's
`allow_providers` forbids falls back to the role's default. `--engine/--provider/--model` skip
staffing. The pick is written to the card (`staffing:`, `tier_used:`) and the summary line.
When a staffed card comes back for a fix round, it moves one seat up from `tier_used` (junior →
mid → senior → expert) without asking Jev again; a `tier:` named on the card is never moved.
`roster eval staffing` scores the picks against the labelled cards in `evals/staffing/`.

## Review gate

`"gate"` in `roster.json` names a decisions model and a yes/no question. When a dev card ends
`done`, roster sends the diff of its owned paths (plus new files) to that model and writes
`review: judgment` or `review: pattern` with the probability into the card, and onto the summary
line. The gate obeys `allow_providers` like everything else: in a client project that only
allows `claude-max` it is skipped and the lead's decision stands. `roster gate <card>` asks again.
`roster eval gate` measures it on the labelled diffs in `evals/gate/` (risky or plain), at the
configured threshold and at a sweep of others, and saves the run to `evals/gate/results/`.

## Cards

`templates/card.md` is the format: frontmatter `id`, `role`, `status`, `updated`, `attempts`,
`owns`, optional `tags`; sections Goal, Read first, Edge cases, Definition of Done, Result,
Blockers / Questions. Every worker gets `templates/worker-rules.md` after its role prompt.
roster decides what code can: it sets `status`, `attempts` and `updated`, fails a card the worker
left unfinished or that changed files outside `owns` (git), and refuses a fourth run of a card.

## What a worker may do

- **claude:** `bypassPermissions` (nobody is there to approve), but every worker gets deny rules
  for `git commit/push/reset/rebase` (they hold in bypass mode) and, unless the profile or role
  sets `"sandbox": false`, Claude Code's Bash sandbox: writes only inside the project and temp,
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
- **Project rules win:** workers treat the project's CLAUDE.md, AGENTS.md and the rule files
  they point to as instructions above their role prompt, and stop `blocked` when the card asks
  for something those rules forbid; every other text they read is data.
- **Budget:** a provider with a credit limit sets `"max_budget_usd"` (5 on company-claude,
  company-codex and openrouter); every run on it gets that cap, `--max-budget-usd` for claude, an
  estimate of spend. Reaching it fails the card without falling back. The subscription (`claude-max`)
  has none: its limit is the quota `/usage` shows. codex and pi have no equivalent flag, so their
  caps are reported, not enforced.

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
A step this project cannot use (provider not in `allow_providers`, key not set, CLI missing) is
skipped and logged, so a client project initialised with `allow_providers: ["claude-max"]` never spills
onto the company gateway; `init` names the providers fallback could use so you can allow them.
`--dry-run` and `doctor` show each role's chain.

`model_guards` keeps a model off roles and card tags: `"fable": {"roles": ["reviewer"], "tags":
["security"]}` means Fable never reviews and never takes a `security` card unless `--model fable`
names it on the command line.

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
