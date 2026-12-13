# Eval and statistics

An eval measures which model should sit in a role, with a score instead of a feeling. The event log
and `roster stats` measure what real runs did.

## Eval

- `evals/<role>/<case>/`: a `seed/` folder (the starting repository), `card.md` (the task) and a `grade.py`
  (the scoring) the worker does not see. Cases ship for `dev`, `lead` and `reviewer`.
  - Each run works on a fresh copy of the seed, through the same runner as `run`, with no fallback, so the score
    belongs to the model that was called.
  - Comparing: `roster eval reviewer --model fable --trials 3`, then `--model opus`.
- `evals/gate/` and `evals/staffing/`: labeled diffs and cards to measure [Jev](jev.md), the small model that
  picks a card's tier (staffing) and the review level of its diff (the gate). A project adds its own real cases
  with `roster label` (it saves the card as it was before the work, into the project's `.roster/evals/`).
- A case with a `judge.json` (the reviewer case) is scored by Jev, one question per planted bug;
  `roster eval judge` measures Jev itself.
- Results are saved in `evals/<role>/results/<date>-<model>.json`. Eval runs are not written to the event log.

## The event log and `roster stats`

- Each card run, review, critique, final review, each gate result, each `accept`/`fixed`/`done` is written as one
  JSON line into `$XDG_STATE_HOME/roster/events.jsonl` (by default `~/.local/state/roster/events.jsonl`),
  shared by every project on the machine. The log stays when the project's `.roster/` is lost.
- A card run that changed code keeps the card's `trees` (`base`, `head`: its change from its first run to this
  one) and its `paths` (`owns`), and a main-session fix keeps the `trees` it moved to: with the git objects
  still in the repository, the change can be replayed later (its tests on the code before and after it)
  without the card. Cards of one run that ran side by side start from the same tree, so a card's change is
  its `trees` read under its own `paths`.
- `roster stats [--project <root>] [--since YYYY-MM-DD]`: hours and cost by project, by role and seat
  ([seats](seats.md)), the P0/P1/P2 findings by kind of review, the gate's probability (`p`, how likely Jev
  thought the diff needs a judgment review) against what the card's review found, dev/tester cards by the
  seat they started in (per profile) and how many needed a fix round, quota spent by role and seat, and
  how often roster's checks fired (outside `owns`, HEAD moved) and the main session used `accept`, `fixed`
  or `done`.
- A `blocked` turn records its reason (`why`, the worker's STATUS line); `roster stats` groups them by kind
  (waiting on outside work, a question, access, environment, depending on another card) to know whether to fix
  the lead prompt or add resources. A turn the engine cut off (quota, login, outage, a session that
  died, or a refusal of the whole fallback chain) records why (`stop`), kept when a guard then fails the
  card, so how often quota stops work can be counted. For an engine that reports no cost (Codex), `roster stats` estimates it
  from tokens with `prices` ([configuration](config.md)).
- `roster lessons` and `roster retro <run>` read the findings of the review cards (by kind) plus the times the
  main session fixed by hand, to know which bugs repeat and should become a check
  ([review](review.md#finding-labels-and-roster-lessons)).
- `roster stats --by run` / `--by week` (with `--project`, `--since`): one line per run or per week: cards,
  worker runs, hours, cost, agy and Claude quota %, and the share of cards approved at the first review (the
  measure of first-attempt quality).
- agy (the Antigravity CLI, which runs Gemini models on a Google plan) gives no cost: roster reads
  `agy usage` before and after each agy turn, and records the % of the 5-hour and weekly windows spent
  (`quota` in the log, at the end of the result line `agy 5h −3% week −1%`). The quota belongs to the account: a turn while another agy ran at the same time (another card, your own agy session) is
  marked `(shared)`, and its figure is an upper bound; when a window resets midway nothing is recorded.
  `roster stats` has a "subscription quota" table by role and seat, for every engine that reports quota: the
  average counts only turns that ran alone.
- Claude (the `claude-sub` plan) works the same way, with no extra call: roster reads the `rate_limit_event`
  that Claude Code itself prints in the worker's stream-json (windows `five_hour`, `seven_day`: % used and reset
  time), and takes the first and last of the turn. The first one comes after the first answer, so that part is
  not counted; Claude Code only reports the windows it sees fit to report (usually only `seven_day`), and the
  main session is on the same plan, so Claude turns are almost always `(shared)`.
  When the quota runs out, Blockers records the window's reset time
  (`claude left: week 0% full at Thu 10/12 15:00`).
- Codex (the ChatGPT plan) does not print its limits in `--json`, but writes them into its own session file
  (`$CODEX_HOME/sessions/**/rollout-*-<thread>.jsonl`, `token_count` events): roster reads that file after the
  turn, tells the windows apart by `window_minutes` (300 is 5h, 10080 is the week; a plan with only a weekly
  limit has only the week column, an unlimited plan has nothing), and records `quota` and the reset time as
  for Claude.
- Comparing seat descriptions: a profile with its own `staffing.choices` has Jev read those
  descriptions. `roster eval staffing --profile <p>` scores it on the labeled cards; run it for real with
  `run.json` = that profile, then compare the "needed a fix round" column with `claude-sub` in `roster stats`.
  Measure by the number of cards that needed a fix after review, not by the `done` rate (a worker reporting
  done does not mean it is right).
- `roster stats --import`: adds history from before the log, read from the logs and cards of the current
  project (review verdicts are known only for the last 2 rounds), and a `trees` event (with `paths`) for each
  card whose change no run in the log keeps yet.
- Proposals measured on the log, their results and when to measure them again: [proposals](proposals.md).
