# Providers, profiles and new models

- A **provider** is a way in: one login or one key (`providers` in `roster.json`).
- A **profile** says who sits in every seat ([seats](seats.md)): engine, provider, model and effort for the
  lead, each review level and each dev tier. Each shipped plain profile has the same name as the provider
  it uses; a mix (below) sits the parts of a run on different profiles.

| Provider | Way in | Notes |
|---|---|---|
| `claude-sub` | the Claude plan login of `claude` | the default profile |
| `codex-sub` | the ChatGPT login of `codex` | roster refuses if codex is logged in with an API key, because that key would be billed |
| `agy` | the Antigravity CLI (`agy`), your Google login | Gemini models; see [agy](#agy) |
| `openrouter` (provider only) | OpenRouter key, models run through `pi` | `pi` has no sandbox; no profile ships for it. To run OpenRouter models in Claude Code's harness instead, see [other models](#other-models-openrouter-deepseek-) |
| `openrouter-decisions` | the same OpenRouter key, decisions API | only for [Jev](jev.md) |

Shipped profiles: `claude-sub`, `codex-sub`, `agy`, and the mix `claude-agy`. Any of them can
run lite (`"lite": true`: same models, one effort lower, fewer rounds; [lite](lite.md#lite-runs)).

### agy

roster runs the official Antigravity CLI itself (engine `agy`), so there is nothing to paste. The
Antigravity terms (§6) allow calling the original CLI, headless, from another harness; they forbid taking
its token out or turning it into a model proxy.

- **Seats of profile `agy`:** lead, advisor and the plan and card reviews on Gemini 4 Neon high; the
  security and final reviews on Neon xhigh. Dev and tester: tier `junior` Hydrogen medium, `mid` Hydrogen
  high, `senior` Neon high, `staff` and `expert` Neon xhigh; without a tier, judgment roles Neon high,
  pattern roles Hydrogen high.
- **Models:** `neon`, `hydrogen`, `carbon` (`agy models` lists the ids). Carbon (up to high only) uses about
  3 times the quota of Neon at the same effort; use it only when named. Neon and Carbon need the AI Pro plan
  or higher; Free and AI Plus have only Hydrogen. Argon and Gemini Flash remain only in Enterprise.
- **Effort:** low to xhigh for Neon and Hydrogen, low to high for Carbon, passed with `--effort`; a seat
  asking for more runs at the model's highest.
- **Orchestrator:** `orchestrator` (Orchestrator (Neon): Neon plans and checks, Hydrogen does the work)
  takes no effort, so roster passes none. Its quota use against Neon high is not measured yet; use it
  only when named (`--model orchestrator`).
- **No fallback between Gemini models:** they share one quota. When the quota runs out the card stays
  `doing` and its Blockers say when each window refills (from `agy usage`; a window counts from the first
  use after it refills).
- **No Claude models through agy:** the agy plan's Claude quota runs out within minutes of agent work. Run
  Claude through `claude-sub`.
- **Cost:** agy reports no cost, only tokens; roster records the share of the 5-hour and weekly quota each
  run uses ([stats](eval.md#the-event-log-and-roster-stats)).
- **Log:** roster runs agy with `--output-format stream-json`: each step (a command, a file read or
  written) goes into the log as it happens, `roster watch` shows the current step, and the `owns`/HEAD
  check reads exactly the commands agy ran.
- **Rules and guards:** agy reads `AGENTS.md`, not `CLAUDE.md` (roster tells it in the prompt when a
  project keeps its rules only in `CLAUDE.md`), and the hooks in `~/.gemini/config/hooks.json` (where your
  guards go, if any). With `sandbox` on, roster adds `--sandbox`, which only restricts the terminal.

## Mixing profiles

A run can sit each of its three parts on a different profile:

| Part | Seats |
|---|---|
| `plan` | the lead and the plan critique |
| `work` | dev at every tier, tester |
| `review` | card reviews, security reviews, the final review |

```json
{ "profile": { "plan": "codex-sub", "work": "agy", "review": "codex-sub" } }
```

One tier of the work can sit apart: `"tiers.expert": "claude-sub"` puts the hardest cards on Claude while
`work` keeps the rest on agy. So can the work on cards with a tag: `"tags.docs": "claude-sub"` writes a card
tagged `docs` on Claude, at the tier staffing gave it; a tag goes before a tier. Reviews keep their own part.

Write it in place of a profile name in `.roster.json` or a run's `run.json` (it is named after its parts,
`codex-sub+agy+codex-sub`), or name it under `profiles` to reuse it. Each part names a plain profile, not
another mix, and takes its models, efforts and fallbacks; `lite` lowers it like any profile. `roster doctor`
shows every seat.
The shipped `claude-agy` is such a mix: `{"plan": "claude-sub", "work": "agy", "tiers.expert": "claude-sub",
"tags.docs": "claude-sub", "review": "claude-sub"}`. Claude plans, reviews (the other model family than the
code's), takes the expert cards and writes the docs cards (agy's docs drifted from the code they describe);
agy does the volume: junior to staff dev and the tester.
A seat on an engine keeps that engine's limits ([workers](workers.md)).

A single seat of your own (a Fable lead) still goes in a profile of the
project's `.roster.json` with `extends` and `overrides`.

## Other models (OpenRouter, DeepSeek, …)

A model from another vendor can run in Claude Code's own harness when its provider speaks the Anthropic
API: OpenRouter (`https://openrouter.ai/api`, any of its models) and DeepSeek (`https://api.deepseek.com/anthropic`)
document this. roster then sets `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` for the worker and keeps every
guard of the `claude` engine: the write sandbox, the git deny list, the hooks. In `~/.config/roster/roster.json`:

```json
{
  "providers": {
    "deepseek": {"api": "anthropic", "base_url": "https://api.deepseek.com/anthropic", "key_env": "DEEPSEEK_API_KEY",
                 "models": {"ds-pro": "deepseek-v4-pro", "ds-flash": "deepseek-flash"}}
  },
  "profiles": {
    "deepseek": {"extends": "claude-sub", "provider": "deepseek",
                 "models": {"fable": "ds-pro", "opus": "ds-pro", "sonnet": "ds-flash", "haiku": "ds-flash"}}
  },
  "prices": {
    "deepseek/ds-flash": {"input": 0.3, "output": 1.2, "cache_read": 0.006, "cache_write": 0.3},
    "deepseek/ds-pro": {"input": 1.32, "output": 3.96, "cache_read": 0.044, "cache_write": 1.32}
  }
}
```

- `deepseek` seats every role the way `claude-sub` does, on DeepSeek. To keep the plan and the reviews on
  Claude: `{"profile": {"plan": "claude-sub", "work": "deepseek", "review": "claude-sub"}}`
  ([mixing profiles](#mixing-profiles)). The project adds `deepseek` to its `allow_providers`.
- **Vendor's own API or OpenRouter:** the vendor's own API sends your code to that vendor only. OpenRouter
  routes a request to one of several hosts serving the model, often cheaper but a third party, possibly a
  quantized build; pick a host in your OpenRouter settings if that matters. OpenRouter is the way to a model
  whose vendor has no Anthropic-format API: `"base_url": "https://openrouter.ai/api"`, `"key_env":
  "OPENROUTER_API_KEY"`, models by their OpenRouter id (`deepseek/deepseek-v4-pro`).
- **Cost:** Claude Code prices only models it knows. For any other it guesses (about 45 times the list price
  in a trial with DeepSeek V4.1 Flash) and marks the guess. roster drops the guess and prices the tokens by
  `prices` (USD per million tokens of `input`, `output`, `cache_read`, `cache_write`; copy them from the
  vendor's price page): `roster status`, the card's `last_run` and the run's README show it as `~$…`, and
  `roster stats` and a run's `budget` count it. A model with no price shows `$?` with its tokens. The figures above are
  DeepSeek's peak rates of 2026-12; off-peak is half, so the estimate is an upper bound. Do not set
  `max_budget_usd` on such a provider: Claude Code would stop the worker on its guessed cost.
- Claude Code is tuned for Claude models; another model may call tools less well. Try one small card first
  (`roster run dev <card> --provider deepseek --model ds-flash`) before a whole run.
- Without the Claude harness: `pi` runs OpenRouter models through the `openrouter` provider, with no
  sandbox. The `codex` engine is for OpenAI's models only.

## Machine-only config

A provider only your machine uses (a company gateway, a personal key) should not live in the repo's
`roster.json`. Declare it in `~/.config/roster/roster.json` (or `$XDG_CONFIG_HOME/roster/roster.json`): roster
merges this file right after `roster.json`, before the project's `.roster.json`. For example a gateway with
both Claude and codex:

```json
{
  "providers": {
    "gw-claude": {"api": "anthropic", "base_url": "https://gateway.example.com/claude", "key_env": "GW_API_KEY",
                  "models": {"fable": "claude-fable-5-2", "opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5",
                             "haiku": "claude-haiku-5-5"}},
    "gw-codex": {"api": "openai", "base_url": "https://gateway.example.com/codex/v1",
                 "key_env": "GW_API_KEY", "codex_provider": "gw", "models": {"sol": "gpt-6.2-sol"}}
  },
  "profiles": {
    "gw-claude": {"extends": "claude-sub", "provider": "gw-claude"}
  }
}
```

`"provider"` on a profile that `extends` another moves every seat of the parent (lead, reviews, each dev tier)
to that provider; `"models"` renames the parent's aliases to the provider's (see the next section). A project
allowed to use it adds `gw-claude` to its `allow_providers`. A `codex_provider` other than
`openai` must also be declared in `~/.codex/config.toml` (`[model_providers.gw]`); roster does not edit that
file. A Claude provider sends its key as a bearer token (`ANTHROPIC_AUTH_TOKEN`); one taking an `x-api-key`
header, as the Anthropic API itself does, adds `"auth": "x-api-key"` (then `ANTHROPIC_API_KEY`). Name its
key something other than `ANTHROPIC_API_KEY`, which `claude -p` would prefer over the plan in every shell.

## Fallback profiles

`"profile"` can be a list in order of preference, for example `["claude-sub", "agy"]`:

- when the first plan cannot do the work, the same role and the same seat run on the next profile, staffed
  that profile's way;
- a fallback profile the project does not allow is skipped;
- `--profile` and `run.json` replace the whole list.

## Keys

- Keys are never written to a file: a provider only names the environment variable (`key_env`), and only the
  worker process gets the value.
- With `claude-sub`, roster removes `ANTHROPIC_API_KEY/AUTH_TOKEN/BASE_URL` from the worker.

## Engines

| Engine | Runs | Used with |
|---|---|---|
| `claude` | `claude -p` | `claude-sub`, or a provider with `api: anthropic` |
| `codex` | `codex exec` | a provider with `api: openai` and `codex_provider` (`openai` built in, or declared in `~/.codex/config.toml`) |
| `agy` | `agy -p` | a provider with `api: agy` |
| `pi` | `pi -p` | a provider with `pi_provider` |
| `http` | one API call | a provider with `base_url` and `key_env`; only for `roster ask`, `run` only prints a dry run |

## When a new model comes out

For example Fable 5.5 or Opus 6 is released. Seats refer only to aliases (`fable`, `opus`), so:

1. Change the id in `models` of the providers that use it (`claude-sub`, and the machine's own
   provider if any), for example `"fable": "claude-fable-5-5"`. To keep both, add a new alias
   (`"fable55": …`).
2. `roster doctor --live`: does the provider serve that id, does a test call work.
3. `roster eval <role> --model <alias>` against the model in the seat now; `roster eval gate` if Jev changes.
4. Read the vendor's guidance, then decide the seats. For example if the new Fable is clearly stronger than
   Opus, `staff` or `lead` can move to Fable; review `model_guards` if the new model's filters changed.
5. A model whose engine reports no price (Codex): add the real price to `prices` if you want the run's
   `stats` and `budget` to count money ([config](config.md#rosterjson-the-projects)).
6. Commit; `roster doctor` prints the seat table again.

Models are pinned to a specific id (`claude-opus-5-5`, `gpt-6.2-sol`, …), not a self-updating name, so that
the model does not change silently and eval results stay comparable.
