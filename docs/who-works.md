# When the user says who should work

For the main session: `docs/session-flow.md` sends you here when the user names a provider, model, profile
or reviewer for a run, a card or a review. Find the row, do what it says, and say back what you set.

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
| "run on agy", "chạy bằng agy", "card này cho agy hydrogen", "dùng Neon" | `{"profile": "agy"}` in `run.json` (Gemini 4 Neon for judgment, Hydrogen for pattern cards), or for one card `roster run dev <card> --engine agy --provider agy --model <neon\|hydrogen\|carbon>` (no Claude model there: its quota in agy runs out within minutes; Claude runs on `claude-sub`), if `allow_providers` allows `agy`. Roster runs the Antigravity CLI itself: nothing to paste |
| "lead claude, dev agy", "plan và review bằng Claude, code bằng agy", "so le claude với agy" | `{"profile": "claude-agy"}` in `run.json`: lead, advisor and every review on `claude-sub`, every dev and tester card on agy (Gemini 4 Neon, Hydrogen for junior and mid), if `allow_providers` allows both. The reviews are then by the other model family as a matter of course |
| "review with agy", "review bằng agy", "codex hết quota, dùng Neon" | `"review": "agy"` in `run.json` (keep its other keys), if `allow_providers` allows `agy` (otherwise say the user adds it while no card runs): every review, the plan critique and the final review then sit on Gemini 4 Neon. A review that stops with `model unavailable` means the agy login's plan has no Neon (Free and AI Plus have Hydrogen only): tell the user |
| "every review of the project on the API", "mọi review dùng claude api" | `"review_profile": "claude-api"` in `.roster.json` (between runs): every run without `review` in its `run.json` reviews on that profile |
| "only review at the end", "chỉ review cuối", "bỏ review từng card", "ít quota" | `"card_reviews": "security"` in `run.json` (keep its other keys): only security cards are reviewed one by one, the final review reads the rest in full; `"card_reviews": "none"` when the user asks to skip the security cards' reviews too |
| "turn on cross review", "bật review chéo", "có review chéo" | `"cross": true` in `run.json`: the plan critique, judgment and security cards and the final review also get one from the other model family (roster picks it, skips it with a note when that family is not allowed, not logged in or out of quota); `"cross": ["judgment", "pattern"]` for pattern cards too |
| "no cross review", "bỏ review chéo", "tiết kiệm codex" | remove `cross` from `run.json`; for one review only, `roster review <card> --no-cross` |
| "only this card on the API", "card này dùng API" | `--provider claude-api` on that one command, nothing written |
| "do this card / this review / the plan on the gateway", "card này dùng gateway", "lead dùng gateway" | `--engine codex --provider <gateway>-codex --model sol` (its Claude: `--provider <gateway>-claude`) on that one `roster run` or `roster review`; a named provider skips staffing |
| "review this with Fable", "dùng Fable review" | `roster review <card> --model fable` for that one review; naming it outright lifts the guard, so do it only when the user named Fable |
| "also have Codex review", "review chéo bằng codex", "thêm reviewer codex" | `roster review <dev card> --also codex-sub` (on a gateway: `--also <gateway>-codex`; Claude as the second reviewer when the run is on codex: `--also claude-sub`), for the cards the user named or, if they did not say, the cards tagged `security`; only if `allow_providers` allows it |
| "also have Neon review", "cho neon review cùng", "thêm reviewer agy" | `--also agy` on that `roster review` (a dev card, the lead card for the plan critique, or `--final`): Gemini 4 Neon on the review seat, in its own `<id>.review-agy.md` / `<id>.final-review-agy.md`, if `allow_providers` allows `agy` |
| "also have Astra critique the plan", "thêm advisor Astra", "review plan bằng cả Fable và Astra" | `roster review <lead card> --also codex-sub` (Astra on the ChatGPT login; on a gateway: `--also <gateway>-codex`; Fable when the run is on codex: `--also claude-sub`), if `allow_providers` allows that provider; otherwise say it does not |

This can change at any point of a session: `run.json` applies to every command after you write
it (cards already done keep who did them), and a flag applies to its one command. When the user
changes their mind, rewrite or delete `run.json` and say what now works where.
