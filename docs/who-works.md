# When the user says who should work

For the main session: `docs/session-flow.md` sends you here when the user names a provider, model, profile
or reviewer for a run, a card or a review. Find the row, do what it says, and say back what you set.
Profiles and providers: [providers](providers.md); seats and tiers, and "staffing" (picking a dev card's
tier, skipped when a command names `--engine`, `--provider` or `--model`): [seats](seats.md).

| The user says (any language) | Do |
|---|---|
| "use the API" | `"profile": "claude-api"` in `.roster/runs/<run>/run.json` (keep its other keys): every card of the run, reviews included, then runs on the paid key, if `allow_providers` allows `claude-api`. Mention that it spends API credit. |
| "back to sub", "back to Max", "drop the API", "drop the gateway" | remove `profile` (and a `review` that names the API or the gateway) from `run.json`; delete the file when no key is left |
| "use the gateway" | the gateway's profiles from this machine's local config (`~/.config/roster/roster.json`, see `docs/providers.md`) as a list in `run.json`, e.g. `{"profile": ["<gateway>-claude", "<gateway>-codex"]}` (Claude first, codex when it runs out; "fall back to sub on errors" adds `"claude-sub"` at the end), if the project's `allow_providers` allows them; otherwise say it does not |
| "let the gateway do the routine work" | the profile in the project's `.roster.json` that does this (junior and mid cards on the gateway) in `run.json`; if the project has none, say so |
| the user names a profile of `roster.json` or the project's `.roster.json` | that profile as `"profile"` in `run.json` |
| "run it on Codex" | `"profile": "codex-sub"` in `run.json` (Codex on the ChatGPT login: Sol for the lead, the reviews, senior and staff cards; Astra for the plan critique and expert cards; Terra for mid and Luna for junior cards), if `allow_providers` allows `codex-sub` |
| "do this card / this review / the plan with Codex" | `--engine codex --provider codex-sub --model sol` (Astra: `--model astra`) on that one `roster run` or `roster review`; a named provider skips staffing |
| "only Codex reviews" | `"review": "codex-sub"` in `run.json` (keep its `profile`): the cards still run on the run's profile, and every review, the plan critique and the final review sit on `codex-sub`'s review seat for their level, if `allow_providers` allows it; no `cross` with it. Another profile names another reviewer the same way (`"review": "<gateway>-codex"`); remove `review` to go back |
| "run on agy" | `"profile": "agy"` in `run.json` (Gemini 4 Neon for the lead, the reviews and senior to expert cards; Hydrogen for junior and mid cards), or for one card `roster run dev <card> --engine agy --provider agy --model <neon\|hydrogen\|carbon>` (no Claude model there: its quota in agy runs out within minutes; Claude runs on `claude-sub`), if `allow_providers` allows `agy`. Roster runs the Antigravity CLI itself: nothing to paste |
| "lead claude, dev agy" | `"profile": "claude-agy"` in `run.json`: lead, advisor and every review on `claude-sub`, every dev and tester card on agy (Gemini 4 Neon, Hydrogen for junior and mid) except expert-tier cards, which stay on Claude, if `allow_providers` allows both. The reviews are then by the other model family as a matter of course |
| "review with agy" | `"review": "agy"` in `run.json` (keep its other keys), if `allow_providers` allows `agy` (otherwise say the user adds it while no card runs): every review, the plan critique and the final review then sit on Gemini 4 Neon. A review that stops with `model unavailable` means the agy login's plan has no Neon (Free and AI Plus have Hydrogen only): tell the user |
| "every review of the project on the API" | `"review_profile": "claude-api"` in `.roster.json` (between runs): every run without `review` in its `run.json` reviews on that profile |
| "plan and review on Codex, code on agy", "lead on Claude, the rest on Codex" | a mix in `run.json`: `{"profile": {"plan": "codex-sub", "work": "agy", "review": "codex-sub"}}` (keep its other keys); each part names `claude-sub`, `claude-api`, `codex-sub` or `agy` ([mixing profiles](providers.md#mixing-profiles)) |
| "lite", "save quota", "run it cheap" | `"lite": true` in `run.json` (keep its other keys), or in `.roster.json` between runs for every run: same profile, every seat one effort lower, a higher gate threshold, at most two plan critiques, no final review for three dev cards or fewer ([lite](lite.md)) |
| "only review at the end" | `"card_reviews": "security"` in `run.json` (keep its other keys): only security cards are reviewed one by one, the final review reads the rest in full; `"card_reviews": "none"` when the user asks to skip the security cards' reviews too |
| "turn on cross review" | `"cross": true` in `run.json`: the plan critique, judgment and security cards and the final review also get one from the other model family (roster picks it, skips it with a note when that family is not allowed, not logged in or out of quota); `"cross": ["judgment", "pattern"]` for pattern cards too. Cross review pairs Claude and Codex only: work written by agy gets none |
| "no cross review" | remove `cross` from `run.json`; for one review only, `roster review <card> --no-cross` |
| "only this card on the API" | `--provider claude-api` on that one command, nothing written; a named provider skips staffing, so a dev card runs on the role's own seat (Sonnet) unless `--model` names another |
| "do this card / this review / the plan on the gateway" | `--engine codex --provider <gateway>-codex --model sol` (its Claude: `--provider <gateway>-claude`) on that one `roster run` or `roster review`; a named provider skips staffing |
| "review this with Fable" | `roster review <card> --model fable` for that one review; naming it outright lifts the guard, so do it only when the user named Fable |
| "also have Codex review" | `roster review <dev card> --also codex-sub` (on a gateway: `--also <gateway>-codex`; Claude as the second reviewer when the run is on codex: `--also claude-sub`), for the cards the user named or, if they did not say, the cards tagged `security`; only if `allow_providers` allows it |
| "also have Neon review" | `--also agy` on that `roster review` (a dev card, the lead card for the plan critique, or `--final`): Gemini 4 Neon on the review seat, in its own `<id>.review-agy.md` / `<id>.final-review-agy.md`, if `allow_providers` allows `agy` |
| "also have Astra critique the plan" | `roster review <lead card> --also codex-sub` (Astra on the ChatGPT login; on a gateway: `--also <gateway>-codex`; Fable when the run is on codex: `--also claude-sub`), if `allow_providers` allows that provider; otherwise say it does not |

This can change at any point of a session: `run.json` applies to every command after you write
it (cards already done keep who did them), and a flag applies to its one command. When the user
changes their mind, rewrite or delete `run.json` and say what now works where.
