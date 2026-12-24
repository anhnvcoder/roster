# Configuration

Merge order: `roster.json` (shared) < this machine's `~/.config/roster/roster.json`
([machine-only config](providers.md#machine-only-config)) < the nearest `.roster.json` from the current
folder upward < the run's `run.json` < command-line flags. Dicts merge key by key; for other values
(strings, lists) the later layer replaces. A profile given in `run.json` or `--profile` replaces the
project's profile whole, mix or list included.

Terms: a **seat** is who does one job (engine, provider, model, effort; [seats](seats.md)); a **tier** is how
hard a dev card is (`junior` to `expert`); **Jev** is the small model that picks the tier and, as the
**gate**, the review level `judgment` or `pattern` ([Jev](jev.md)); `owns` is the list of files a card may
edit ([cards](cards.md)).

## Examples

One repo, using only the Claude plan and letting Jev read cards and diffs:

```json
{"allow_providers": ["claude-sub", "openrouter-decisions"]}
```

A folder of several repos, tools the sandbox blocks, a runtime shared between worktrees and files that other
sessions also change:

```json
{
  "allow_providers": ["claude-sub", "openrouter-decisions"],
  "sandbox": false,
  "resources": {"dev-runtime": "the k3d cluster, the compose stack and the project's fixed ports"},
  "shared": ["backend/.env", "frontend/*.tsbuildinfo", "frontend/next-env.d.ts"]
}
```

A run's `run.json` (next to `cards/`, written by the main session when you say so): cross review, reviews on
Codex, only security cards reviewed on their own:

```json
{"cross": true, "review": "codex-sub", "card_reviews": "security"}
```

## `roster.json` (shared)

| Key | Meaning |
|---|---|
| `profile` | default profile (or a list in order of preference) |
| `roles` | role → class `judgment` or `pattern` |
| `providers` | ways in: `api` (`anthropic`, `openai`, `agy`, `decisions`), `base_url`, `key_env`, `auth`, `codex_provider`, `pi_provider`, `models` (alias → real id), `models_url` (where the provider lists its models, when not under `base_url`), `max_budget_usd` (a cap per worker run, engine `claude` only) |
| `gate` | the gate's model and `questions` (text, or `{"text", "threshold", "borderline"}`), `threshold`, `lite_threshold` (for lite runs), `trial` (questions added where `gate_trial` is true) |
| `staffing` | model, the `roles` that get a tier, `question`, `choices` (a description of each tier), `floor` by tag, `review_floor` by the card's `review:` line |
| `review.borderline` | the gate's probability range that still counts as a judgment review |
| `review.cross` | cross review: the `levels` it covers by default and, by the engine that wrote the code, the `profiles` that review it ([review](review.md#cross-review)) |
| `model_guards` | keeps a model off a role or tag; `instead` is who sits in its place |
| `profiles` | each profile (or a mix: `plan`, `work`, `review`, optional `tiers.<tier>`, naming profiles; or `extends` with `provider` and `models` to move a profile's seats to another provider): `judgment`, `pattern`, `overrides` (by role), `tiers`, `review` (`judgment`, `pattern`, `plan`, `security`, `final`), `fallback`, `sandbox`, `extends` |

## `.roster.json` (the project's)

Usually holds only:

| Key | When |
|---|---|
| `allow_providers` | always: which providers the data may go to ([enable for a project](../README.md#turn-it-on-for-a-project)) |
| `sandbox: false` | the project's tools are blocked by the sandbox |
| `profile` | to pin a profile, or a mix `{"plan": …, "work": …, "review": …}` ([mixing](providers.md#mixing-profiles)) |
| `lite` | `true`: every run is lite, under any profile ([lite](lite.md#lite-runs)) |
| `gate_trial` | `true`: every run's gate also asks the [trial questions](jev.md#trial-questions-one-run-at-a-time) |
| `review_spec_first` | `true`: every run's reviewers read the spec and the diff before the dev's Result ([trial](review.md#per-card-review)) |
| `profiles` | the project's own profiles (for example one that sends routine work through a gateway) |
| `gate`, `staffing` | the project's own gate questions, its own tier descriptions |
| `review_profile` | every review of the project on one profile (for example `codex-sub`) |
| `review.beside` | who sits beside the main plan critique and final review unasked, whenever its subscription has [quota to spare](review.md#plan-critique), for example `{"plan": ["codex-sub"], "final": ["codex-sub"]}` ([review](review.md#plan-critique)) |
| `review.breaker` | `true`: a second final reviewer on the same seat tries to break the change, whenever its subscription has quota to spare ([trial](review.md#end-of-run-review)) |
| `shared` | paths that other sessions or you also change, delete, commit, amend while a card runs (for example every non-code folder such as `work/`, `docs/`, `infra/`, every ticket's notes). There, changes outside `owns` and a moved HEAD count against the worker only when its own commands mention them, and `roster status` does not treat them as edits after the run |
| `resources` | shared resources (below) |
| `prices` | `{"codex-sub/sol": {"input": 1.25, "output": 10, "cache_read": 0.125}}` (USD per million tokens; these numbers are only an example, fill in the real prices of the plan you use): `roster stats` estimates cost from tokens for runs whose engine reports no price (Codex; Claude Code on a model it cannot price, [other models](providers.md#other-models-openrouter-deepseek-)), written `~$… from tokens`; left empty, those runs stay `unpriced` |
| `plan_rules` | `[{"pattern": "\\bgo test\\b", "why": "Go checks run through make"}]`: a Definition of Done line that matches `pattern` is a plan critique finding (a command the project forbids calling directly) |
| `feature_map` | path to the project's feature map document (`docs/feature-map.md`): what each feature has, how a user gets there, what proves it works. The lead, tester and reviewer are pointed to it so they share one vocabulary; `roster explore` follows it |
| `checks` | the project's check commands roster runs after each dev card, before review ([below](#project-checks)) |
| `model_guards` | moves a seat off a model for some card tags, for example the `docs` cards of an agy profile to Opus: `{"neon": {"tags": ["docs"], "instead": {"engine": "claude", "provider": "claude-sub", "model": "opus", "effort": "high"}}}` (one entry per model the profile uses); the shared guards stay |
| `limits` | the project's numeric limits (lines per comment block, characters per comment line, lines per file): roster counts them on what the dev card just added, before review ([below](#project-limits)) |

`roster init` pins a profile only when given `--profile`; otherwise the project follows the shared
`roster.json`. Do not copy the default tables here, or the project will not get later changes to
`roster.json`.

## `run.json` (a run's)

| Key | Meaning |
|---|---|
| `profile` | profile, mix or list for every card of the run |
| `lite` | `true` or `false`: this run is lite or not, whatever `.roster.json` says ([lite](lite.md#lite-runs)) |
| `gate_trial` | `true` or `false`: this run's gate asks the [trial questions](jev.md#trial-questions-one-run-at-a-time) or not, whatever `.roster.json` says |
| `review_spec_first` | `true` or `false`: this run's reviewers read the spec first or not, whatever `.roster.json` says |
| `review` | profile for every review of the run (plan, card, final); it wins over `review_profile` |
| `cross` | cross review from another model family ([review](review.md#cross-review)) |
| `card_reviews` | `security` or `none`: moves per-card reviews into the final review ([review](review.md#short-on-time-or-quota)) |
| `p2` | `"followup"`: the P2s left after review are gathered by `roster followup` into one dev card and the main session runs it right away, without asking you again; without this key you decide each P2 |
| `budget` | `{"usd": 60, "hours": 12}`: when the event ledger shows the run has spent this much (money the engine reports, or estimated from `prices`; hours of all workers), roster runs no more workers for the run and says to ask you: raise the limit or stop the run |
| `dropped` | why you dropped the run (`"done in another ticket"`): roster runs none of its cards, `status` shows the reason, and its `owns` stop counting as another run's open work in final reviews; remove the key to run it again |

## Shared resources

`owns` only stops two cards of the same project from changing one file. A k3d cluster, a compose stack, a
fixed port or a heavy build are outside the project: two worktrees of one repo or two different projects can
still step on each other.

- Declare them in `.roster.json`, each name with a one-line description:

  ```json
  "resources": {"k3d-dev": "the dev k3d cluster and its registry", "compose": "the repository's compose stack"}
  ```

- A card that uses a resource writes `uses: [k3d-dev]`. roster gives the lead this list and the lead writes it
  itself; a review card inherits the dev card's `uses`. The name must be in `resources`; a typo is exit 2.
- While a card runs, roster holds those names in a machine-wide ledger (`~/.local/state/roster/uses/`) and
  refuses (exit 2, naming the card holding it) any other card in any project or worktree that needs the same
  name.
- Two worktrees share a resource name when their `.roster.json` declare it the same way.
- **Fixed ports need no declaration:** `uses: [port:3002]` is valid in every project without being in
  `resources`, so two projects that need the same port run one after the other on their own. The lead writes
  it itself for a card that opens a server on a fixed port.

## Project limits

Workers told to count still tend to estimate, then the review fails the card for one extra line, costing a fix
round. When the project declares its limits in `.roster.json`, roster counts them itself:

```json
"limits": {
  "comment_lines": 4,
  "comment_chars": 120,
  "comment_head_lines": {"*/.github/workflows/**": 8},
  "comment_skip": "^\\s*(#|//)\\s*(shellcheck|renovate:|zizmor:)|^\\s*//(nolint|go:)",
  "comment_doc": {"first": "^\\s*# --", "next": "^(func|type|package|var|const)\\b"},
  "file_lines": {"*docs/adr/0*.md": 200}
}
```

- A comment is a line that holds only a comment (`#`, `//`, `--` depending on the file extension); in Markdown
  only comments inside a code block with a language count (```` ```sh ````, ```` ```go ````...); outside a
  block `#` is a heading. `comment_skip`: tool directives, not counted as comments. `comment_doc`: a block
  that is the language's doc comment (its first line matches `first`, or the code line right after matches
  `next`) has no limit. Generated files (with a `// Code generated ... DO NOT EDIT.` line) are not measured:
  their source file is.
- Globs are matched against the path from the project root, worktrees included
  (`.worktrees/backend-r6/docs/adr/...`), and `*` also matches `/`: writing `*docs/adr/0*.md` catches the copy
  in a worktree too.
- `line_chars` `{glob: n}`: a line the card added is longer than `n` characters (wrap the text); in Markdown,
  table lines and lines inside code blocks are skipped. It also catches joining lines to get around
  `file_lines`. A line the card only touches (replacing an old line that was already over, growing by no more
  than half of `n`) does not count: wrapping it could push the file over `file_lines`.
- The `file_lines` ceiling is a number, or
  `{"lines": 150, "counted": "^#{2,4} [0-9]+\\.", "at": 10, "then": 200}`: a file with `at` or more lines
  matching `counted` (an ADR with 10 numbered § sections) gets `then` lines, otherwise `lines`.
- Only what the card added counts: a comment line it added that is too long (including a code line whose
  trailing ` # `/` // ` comment makes the line exceed `comment_chars`), a comment block holding a line it
  added that has too many lines, a file it made longer that exceeds its ceiling. Violations that were already
  there do not count.
- A dev card that finishes over the limits: roster writes the list into the card's
  `## Over the project's limits` section and lets the same worker run once more only to fix those lines. This
  run does not count as a fix round. Anything still over after that is left to the review (the result line
  says `still over limits`).
- Even without `limits`, roster catches a new file the card added that starts with `#!` but has mode 644 (the
  worker's file-writing tool does not set the executable bit, and a README that calls `scripts/x.sh` breaks in
  every fresh clone): it goes on the same list, and the worker runs `chmod +x` (or drops the `#!` line if the
  file is only sourced).

## Project checks

A line in the Definition of Done is prose: a worker can skip it. Checks the project declares in `.roster.json`
roster runs itself after each dev card, before review, in the same pass as `limits`:

```json
"checks": [
  {"name": "diff-check", "run": "local-checks/diff-check.sh {repo} --base {base} -- {paths}",
   "paths": ["backend*/**", "worker*/**"], "timeout": 300}
]
```

- `run` is a shell command, run at the project root, once for each repo the card changed. `{repo}`: that repo,
  relative to the root; `{base}`: the repo's tree before the card ran; `{paths}`: the card's `owns` paths in
  that repo (quoted, relative to the repo).
- `paths` (optional): globs relative to the root; the check runs only when the card changes a matching file.
- A non-zero exit is a finding, with the last 25 lines of output. Findings go into the
  `## Over the project's limits` section with the lines over `limits`, the same worker fixes them once (not
  counted as a fix round), and roster runs the check again; if it still fails, it is left to the review
  (`still failing checks`).
- A card that owns the run's `evidence/<card>/` and leaves it empty when done is also a finding: the lead
  gives that folder to a card that needs evidence beyond a single command (runs against a database, screens,
  races, check scripts), and the reviewer reads it before the diff.
- Even without `checks`, roster checks the shell scripts a card writes into the run's `evidence/<card>/`:
  missing `set -e` and `pipefail` in the first 30 lines is a finding, because a failing step (or a step inside
  a pipe such as `cmd | grep -v x`) still ends in success and the check cannot fail. So is a line
  `<check> && echo ok`: `set -e` ignores a failure left of `&&`.
- Add a check when the same mistake has to be fixed a second time (`roster lessons` gathers repeated
  mistakes).
