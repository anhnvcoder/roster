# Architecture

roster is a Python CLI with no outside packages (`bin/roster` → `lib/roster/`). Each command reads the
configuration, does one thing on one card or one run, then exits. There is no background process and no
database: the state lives in the card files and in the machine's event log.

Three principles decide how the parts fit together:

1. **The card is the result.** Context between steps goes through the card file (`.roster/runs/<run>/cards/*.md`),
   and each worker is a new session. A worker's answer is checked but not trusted; roster reads the card
   and the git tree.
2. **Code first, model second.** What can be decided without a model roster decides itself before spending a
   model turn: plan order, `owns` scope, numeric limits, project checks, the evidence folder. The model
   only does the part that needs judgment (splitting the work, writing code, review). Why:
   [ADR-0001](adr/0001-code-checks-before-model-review.md).
3. **Every run goes into one log.** The machine's `events.jsonl` records each worker turn, gate, `accept`,
   `fixed`; `stats`, `lessons`, `retro` and the run budget read from it.

## At each step, what does code decide and what does the model decide?

```mermaid
flowchart LR
    plan["lead writes the plan<br/><i>model</i>"] --> pcheck["plan check<br/>after · owns · DoD · Definitions<br/><b>code</b>"]
    pcheck --> critique["critique plan<br/><i>model</i>"]
    critique --> dev["card dev<br/><i>model</i>"]
    dev --> after["after the run<br/>owns · HEAD · limits · checks · evidence<br/><b>code</b>"]
    after -- "finding" --> dev
    after --> gate["gate picks the review level<br/><i>Jev</i>"]
    gate --> review["card review, final review<br/><i>model</i>"]
    review --> learn["stats · lessons · retro<br/><b>code</b>"]
```

This is the conceptual flow, not the order of function calls. The **code** boxes are `runner.plan_problems`,
`runner._work` (checks `owns`, HEAD) with `limits` and `checks`, then `events` and `lessons`. A
finding of the "after the run" step goes back to that same worker once before review, and does not count as a
fix round.

## Modules

| Module | What it does | Reads / writes |
|---|---|---|
| `cli` | dispatches commands, prints config errors | — |
| `config` | merges `roster.json` < `.roster.json` < `run.json`, picks the engine, model and seat for a role | config files |
| `card` | reads and writes a card's frontmatter and sections | card |
| `runner` | runs one role on one card: builds the prompt, starts the worker, checks after the run (owns, HEAD, deleted sections), the limits and checks loop, writes the log; checks the plan (`plan_problems`) | card, log, git tree, event log |
| `limits` | counts what the card added against the project's `limits` (comments, line length, files) | git tree |
| `checks` | runs the project's `checks` on each repo the card changed; checks the script and the evidence folder | git tree, `evidence/` |
| `engines` | builds the command for claude, codex, agy, pi, http | — |
| `staffing`, `gate`, `judge` | ask Jev: a card's tier, the review level of a diff, eval scoring | HTTP |
| `review` | writes the review card, critique, final review; runs reviewers in parallel or across model families | card |
| `active` | the parallel-run lock: two cards whose `owns` overlap do not run at the same time; `uses` resources | `.roster/active/` |
| `status`, `watch` | a run's status, progress while it runs, P2 left, `followup` | card, log |
| `events` | the event log, `stats`, blocked reasons, cost estimates | `events.jsonl` |
| `lessons` | `lessons` and `retro`: kinds of bug that come back across runs | review cards, event log |
| `drafts` | `draft` (lead from a ticket file), `explore` (tester uses it as a user would) | new cards |
| `doctor`, `project` | checks the machine and the config; `init`, `build`, `remove` in a project | config, `.claude/agents/` |
| `evals`, `http_call` | each role's eval; one HTTP call (`roster ask`) | `evals/` |

`runner` is the largest (about 2,200 lines) because every after-run check needs the same before and after
snapshot of the repos. What could be split out without passing the snapshot back and forth is already in
`limits`, `checks`, `active`.

## Data

| Where | What it holds | Who writes it |
|---|---|---|
| `roster.json` (this repo) and `~/.config/roster/roster.json` | providers, models, seats, profiles, gate questions | the user |
| `.roster.json` (project root) | allowed providers, `shared`, `resources`, `limits`, `checks`, `plan_rules`, `feature_map` | the user |
| `.roster/runs/<yymmdd>-<slug>/` | `cards/` (results), `logs/` (worker output), `prompts/`, `evidence/<card>/`, `run.json` | roster, workers, main session |
| `.roster/active/` | which cards are running, what they own | `active` |
| `$XDG_STATE_HOME/roster/events.jsonl` | every run of every project on the machine | `events` |

`.roster/` is gitignored in the project; the event log lives outside the project, so deleting a worktree does
not lose the history.

## Decisions

Decisions someone may later ask "why is it like this" about are in [docs/adr/](adr/README.md). The history
before there were ADRs (choosing seats, Jev, cross review, lean) is in the commit messages and the topic docs.
