# Providers, profiles and new models

- A **provider** is a way in: one login or one key.
- A **profile** is how every seat is staffed through one way in; a profile has the same name as its provider.

| Provider / profile | Way in | Notes |
|---|---|---|
| `claude-sub` | the Claude plan login of `claude` | default |
| `claude-api` | paid Anthropic key in `ANTHROPIC_PAID_KEY` | only when you say so; not `ANTHROPIC_API_KEY`, because `claude -p` would prefer it over the plan |
| `codex-sub` | the ChatGPT login of `codex` | roster refuses if codex is logged in with an API key, because that key would be billed |
| `openrouter` (provider only) | OpenRouter key, cheap models run through `pi` | `pi` has no sandbox; no profile ships for it, a project can define one |
| `openrouter-decisions` | the same OpenRouter key, decisions API | only for Jev |
| `agy` (profile `agy`) | Antigravity CLI (`agy -p`), your login | engine `agy`: roster runs the official CLI itself, no pasting needed (Antigravity terms §6 allow calling the original CLI, headless, from another harness; they forbid taking the token out to use it or turning it into a model proxy). Profile `agy`: lead, advisor and every review seat are Gemini 4 Neon high; dev/tester without a tier: judgment Neon high, pattern Hydrogen high; tier junior Hydrogen medium, mid Hydrogen high, senior, staff and expert Neon high. No fallback between Gemini models: they share one quota. Carbon (`carbon`, up to high only) uses about 3 times the quota of Neon at the same level; use it only when named. Neon and Carbon need the AI Pro plan or higher; Free and AI Plus have only Hydrogen; Argon and Gemini Flash remain only in Enterprise. Do not use Opus/Sonnet in agy: the agy plan's Claude quota runs out after a few minutes of agent work (two Opus cards in parallel ran out in ~75 seconds); for Claude, run through `claude-sub`. Models `neon`, `hydrogen`, `carbon` (`agy models` lists the ids, roster passes effort with `--effort`); effort is only low/medium/high (xhigh/max run high). No cost in the output, only tokens; roster records the % of the 5-hour and weekly quota each run uses ([stats](eval.md#the-event-log-and-roster-stats)). When the quota runs out the card stops at `doing` and Blockers records when each window refills (from `agy usage`; a window counts from the first use after it refills). roster runs agy with `--output-format stream-json`: each step (a command, a file read or written) goes into the log as it happens, `roster watch` shows the current step, and the `owns`/HEAD check reads exactly the commands agy ran. agy reads `AGENTS.md` (not `CLAUDE.md`; roster reminds it in the prompt) and the hooks in `~/.gemini/config/hooks.json` (where your guards go, if any). With `sandbox` on, `--sandbox` is added (it only restricts the terminal) |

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
`work` keeps the rest on agy.

Write it in place of a profile name in `.roster.json` or a run's `run.json` (it is named after its parts,
`codex-sub+agy+codex-sub`), or name it under `profiles` to reuse it. Each part names a plain profile and takes
its models, efforts and fallbacks; `lite` lowers it like any profile. `roster doctor` shows every seat.
The shipped `claude-agy` is such a mix: `{"plan": "claude-sub", "work": "agy", "tiers.expert": "claude-sub",
"review": "claude-sub"}`. Claude plans, reviews (the other model family than the code's) and takes the expert
cards; agy does the volume: junior to staff dev and the tester.
A seat on an engine keeps that engine's limits ([workers](workers.md)).

A single seat of your own (a Fable lead) still goes in a profile of the
project's `.roster.json` with `extends` and `overrides`.

## Machine-only config

A provider only your machine uses (a company gateway, a personal key) should not live in the repo's
`roster.json`. Declare it in `~/.config/roster/roster.json` (or `$XDG_CONFIG_HOME/roster/roster.json`): roster
merges this file right after `roster.json`, before the project's `.roster.json`. For example a gateway with
both Claude and codex:

```json
{
  "providers": {
    "gw-claude": {"api": "anthropic", "base_url": "https://gateway.example.com/claude",
                  "key_env": "GW_API_KEY", "models": {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}},
    "gw-codex": {"api": "openai", "base_url": "https://gateway.example.com/codex/v1",
                 "key_env": "GW_API_KEY", "codex_provider": "gw", "models": {"sol": "gpt-6.2-sol"}}
  },
  "profiles": {
    "gw-claude": {"extends": "claude-sub", "judgment": {"provider": "gw-claude"}, "pattern": {"provider": "gw-claude"}}
  }
}
```

A project allowed to use it adds `gw-claude` to its `allow_providers`.

## Fallback profiles

`"profile"` can be a list in order of preference, for example `["claude-sub", "claude-api"]`:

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
| `pi` | `pi -p` | a provider with `pi_provider` |
| `http` | one API call | a provider with `base_url` and `key_env`; only for `roster ask`, `run` only prints a dry run |

## When a new model comes out

For example Fable 5.5 or Opus 6 is released. Seats refer only to aliases (`fable`, `opus`), so:

1. Change the id in `models` of the providers that use it (`claude-sub`, `claude-api`, and the machine's own
   provider if any), for example `"fable": "claude-fable-5-5"`. To keep both, add a new alias
   (`"fable55": …`).
2. `roster doctor --live`: does the provider serve that id, does a test call work.
3. `roster eval <role> --model <alias>` against the model in the seat now; `roster eval gate` if Jev changes.
4. Read the vendor's guidance, then decide the seats. For example if the new Fable is clearly stronger than
   Opus, `staff` or `lead` can move to Fable; review `model_guards` if the new model's filters changed.
5. A model whose engine reports no price (Codex): add the real price to `prices` in `roster.json` if you want
   the run's `stats` and `budget` to count money ([config](config.md)).
6. Commit; `roster doctor` prints the seat table again.

Models are pinned to a specific id (`claude-opus-5-5`, `gpt-6.2-sol`, …), not a self-updating name, so that
the model does not change silently and eval results stay comparable.
