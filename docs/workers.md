# Workers and running in parallel

A worker is one CLI process (`claude`, `codex`, `agy` or `pi`) that roster starts for one card, with the role's
prompt and the card, and a clean context. It may change only the paths in the card's `owns`
([card](cards.md#frontmatter-and-sections)).

## Running in parallel

Each `roster run` / `roster review` is one process, so the main session can run several background
commands at once, like calling subagents (the flow for the main session sets at most 3). While it runs, the
card and its `owns` sit in `.roster/active/`.

- A card whose `owns` overlaps a running card (or that is itself running) is refused before it starts
  (exit 2, "not started").
- A run's final steps (`<lead>.final-review*` and `<n>-final-check`) run alone among the project's other
  runs: one is refused while a card of another run that changes the tree (its `owns` outside `.roster/`) or
  another run's final step is running, and such a card is refused while one runs (exit 2, "not started":
  start it again when the other ends). Reviews and leads of other runs still run beside it. `roster status`
  of an open run lists the other open runs and whether their cards left can run side by side (no common
  path, no common `uses`) or must go in sequence.
- A `- ` line of `owns` holding several paths (separated by spaces) is refused before it starts
  (exit 2): one `- ` line per path, otherwise the card owns no path and fails the `owns` check.
- In the `owns` check, a change inside the `owns` of a card running at the same time counts as that
  card's, unless this card's own worker (claude, codex or agy, read from its output stream) called a tool
  that writes that file: then it is outside this card's `owns` too ("written by this worker in what a card
  alongside owns").
- `.roster/` is outside git's view, so roster reads what a worker wrote there from its own calls. Each
  worker may write its card; a dev or tester card also its run's `evidence/<card id>/` (the lead need not
  list it in `owns`) and what its `owns` lists there; the lead the cards of its run. Writing another card,
  the plan, or another card's evidence fails the card ("wrote under .roster/ …"), and so does deleting or
  moving one: roster lists the files there before the worker starts, and a file gone (`<path> (deleted)`)
  or at a new path counts when a call that does more than read names it or a folder it lay in (`rm -rf
  <run>/evidence/X`, `mv <run>/cards/X.md …`). roster's own `logs/` and `prompts/` are left out, and a
  file another worker changed is never this one's. A file deleted there that no call names, or under a
  log without the worker's calls, is noted ("deleted under .roster/ during the run, …"), never failed.
- A change outside the `owns` of every card is caught on every running card, unless the worker (claude, codex or agy,
  read from its output stream) of a card running at the same time called an edit tool on that very file and this card's worker never mentioned it: then
  only the other card is caught ("changed by a card alongside, not by this worker").
- Cards that share something other than files (a database, a port, a dev server, a heavy render) must be
  put in sequence by the lead with `after:` in the lead card's Result list (cards have no `after:` field),
  or declared through `uses` ([config](config.md#shared-resources)).
- A card run while a card in its `after:` (the lead's Result line) is not yet `done`: roster still runs it
  but prints `# warning: ... runs after ...` (the main session may run it early on purpose when the other
  card is blocked on a question that does not touch this one). A `<n>-final-check` card that starts while
  a dev card of the run is running (a fix card written after the plan has no Result line, so `after:`
  cannot hold it) also prints `# warning:`: the other card's changes are not in what the final check sees.
- Two cards may edit the same file (for example `go.mod`) only when they run one after the other. roster
  checks this order itself in the lead's Result list, without a model: two cards whose `owns` overlap
  with no `after:` path linking them, or a `<n>-final-check` card that does not run after every dev card,
  go into the plan's critique card as a P1 and print `# warning:` when either card runs. Cards written
  after the plan (follow-up, fix) have no line in Result, so they are not checked. In the same pass
  roster checks the text of each card: a missing `## Goal` or `## Definition of Done`, a DoD that greps
  the whole `git diff` without filtering `^+`, a DoD line matching the project's `plan_rules`, and a card
  that copies a line of the lead's `## Definitions`, and a plan with dev cards whose Definitions have no
  `threat model` line (who runs the change, who can reach it, what a failure costs; reviewers rate
  security and robustness findings against it). In the same pass, roster checks `owns` against the
  file tree: a card that edits a file without taking that file's own test (`x.test.ts`, `test_x.py`,
  `x_test.go`…, same language, same area of the tree) when no card takes it, or that takes a file that
  does not exist while the repo has a file of the same name elsewhere (wrong folder).
  Three more warnings are written but off (`runner.PLAN_WARNINGS_ON`) until a measure on past plans
  finds them right at least 70% of the time: `dod-masked` (a DoD command whose failure cannot show:
  `|| true`, `; exit 0`, a pipe into `tail`/`tee` without pipefail), `unordered-path` (a card's spec
  names a file another card owns, with no `after:` path between them) and `companion` (a card changes a
  dependency manifest but owns not its lock file). On the 30 plans measured before release, the first
  never fired, the second was right in 1 of 29 (most named files were read as they were, or the other
  card's change did not touch what the card used) and the third fired once, wrongly.
- Files produced during the run (cache, logs, coverage) must be in `.gitignore`.

## What workers may do

### claude

- `bypassPermissions` (no one to approve), but always blocked:
  - `git commit/push/reset/rebase`;
  - every command that touches the index or working tree (`git add/stash/checkout/switch/restore/rm/clean`);
  - `pkill`/`killall`.
- Runs in Claude Code's sandbox, unless the project, profile, role or card says `sandbox: false`:
  - shell commands can write only inside the project and the temp folder, and still reach databases on localhost;
  - the sandbox applies only to shell commands, not to the file edit tools;
  - toolchains that need to write a cache outside the project or check TLS certificates through macOS do
    not work (Go reports `operation not permitted` on `~/Library/Caches/go-build` and an x509 error when
    downloading modules): such a project sets `"sandbox": false` in `.roster.json`;
  - a card that starts a server listening on a port, runs a browser (Playwright) or a bundler build also
    needs `sandbox: false` on the card; its review card also runs outside the sandbox so it can rerun
    those checks (the reviewer still owns no path).

### codex, agy and pi

- **codex:** no block list; the rules are in the prompt. With the sandbox, `-s workspace-write` has
  network; without it, `~/.codex/config.toml` decides. Codex loads only `AGENTS.md` on its own: when a
  project has only `CLAUDE.md`, the codex worker's prompt gets one extra line telling it to read
  `CLAUDE.md` before working. Codex's own global rules (`~/.codex/AGENTS.md`) apply as usual.
- **agy:** runs with `--dangerously-skip-permissions`; no block list, the rules are in the prompt. With the
  sandbox it gets `--sandbox`, which restricts terminal commands only: agy has no write sandbox. It loads
  `AGENTS.md`, never `CLAUDE.md`, so it gets the same extra line as codex. Its effort goes up to `high`; a
  seat asking for more gets `high`.
- **pi:** no sandbox of its own; `doctor` and `--dry-run` warn about it. With the `pi-permission-modes`
  extension installed, a headless pi would start read-only (its Plan mode), so roster sets
  `PI_PERMISSION_MODE=build` (writes inside the project, bash sandboxed there; `yolo` for a card with
  `sandbox: false`). roster still counts pi as unsandboxed, since it cannot tell whether the extension is there.
- A worker with no sandbox (any engine with `sandbox: false`, and agy or pi always) does not start while an
  SSH tunnel or port-forward is listening on the machine: nothing else would stand between it and the
  server behind the tunnel; a fallback step to such a worker is skipped the same way, and a cross reviewer
  on one is left out. Close the tunnel, then run the card again. A tunnel you know to be safe (it
  leads nowhere a worker could harm): run `roster tunnel allow` yourself, in your own terminal. It asks about
  each tunnel open now and lets such workers start beside it until that tunnel process ends; a new tunnel,
  even on the same port, is refused again. It needs a terminal, so an agent cannot answer it.
  `roster tunnel` lists the open tunnels and which are allowed.

## What roster checks after each run (every engine)

- **Files edited outside `owns`** (ignored files such as `.env` included) → card `failed`, with these exceptions:
  - ignored files that build tools rewrite (`*.tsbuildinfo`, a module's `.terraform.lock.hcl`, caches)
    get only a note, not a failure; dotenv files (`.env*`) still fail, unless the card is a lead, advisor
    or reviewer (which only writes cards; the card it writes or mentions `.env`): then it gets a note so
    the main session can see who edited it;
  - paths in `shared` of `.roster.json` (that another session or you also edit) count against the worker
    only when its own command mentions them.
  - reviewers and advisors only read: a file changed while they run counts against them only when their
    command mentions that file; otherwise it is logged as `changed meanwhile, not by this read-only worker`.
  - a file inside a folder that was ignored when the card started, written before that, that now shows
    up because the ignore rules changed (the card edits `.gitignore`) does not count as changed.
- **A card whose sections the worker cut off** (a script writes Result from the first place it finds the
  text `## Result`, while Goal or Read first quotes it): roster puts back the lost or truncated sections
  from the card as it was when the run started, keeps the worker's Result, Blockers and Own pass, and writes a
  `roster: put back …` line; it fails only when Result is lost entirely.
- **HEAD changed** by a worker's git commit/reset/rebase/checkout/… command → card `failed`.
  - HEAD changed without the worker running such a command (the main session commits another card while
    this card runs) is logged as `HEAD moved meanwhile, not by this worker`, and the card does not fail.
  - A git command run in a folder outside the repo (a clone in `/tmp`) or a `git checkout` without a
    branch name does not count.
- **A folder holding several repos side by side** is checked repo by repo. Other tickets and sessions work
  there in parallel, so in a repo where the card owns no path:
  - a changed file counts against the worker only when the worker's own command or edit mentions it (for
    claude only the tool input is read, not the output; read-only commands such as Read/Grep, `cat`,
    `stat`, `git diff`, `sed` without `-i` do not count; a command run after the file's last edit does not
    count either), otherwise it is logged as `changed meanwhile … not by this worker`;
  - a HEAD change counts only when the worker's command both changes history and mentions that repo;
  - a worktree removed while the card runs is logged as `removed meanwhile`; it fails only when the card
    owns paths in that repo or the worker's command removed it.
- **Someone else's commit to a file the card owns** (you `pull`, the main session commits) while the card
  runs: the card does not fail, but the card's diff (base_tree → head_tree) mixes in that change. roster
  writes a `## Upstream changes` section into the card (the repo, the two HEADs, the files) and tells the
  reviewer to leave that part out. Before running, `roster run` warns when the repo is in the middle of a
  merge/rebase/cherry-pick or behind upstream (as of the last fetch). Rule for the main session: only
  `pull`/`merge`/`rebase` between cards.
- **Limits, project checks, evidence** (a dev card `done`; the evidence folder is `evidence/<card>/`,
  [card](cards.md#files-of-a-run)): the card's additions exceed `limits`, a
  project `checks` entry fails, a line the card adds holds a card id of the run or the word roster (except
  the `.roster/` folder in the ignore list; not checked in the roster repo itself), a script in
  `evidence/<card>/` does not stop at the first error, or an evidence folder the card owns is still empty
  → roster writes the list into a `## Over the project's limits` section and has that same worker run once
  more only to fix it (not counted as a fix round); everything else is left to review
  ([config](config.md#project-checks), [ADR-0001](adr/0001-code-checks-before-model-review.md)). A fix
  round is a rerun after a review asked for changes; the first run plus 2 fix rounds is the limit
  ([card](cards.md#what-roster-does-itself-when-code-can)).
- **False alarm:** when the main session confirms it is not the worker's fault (you edited that file
  yourself, another session), `roster accept <card> "<reason>"` returns the card to the status the worker
  reported; the `blocked` stop in that case does not count as a fix round.

## When a run does not finish

- **Stopped from outside** (process killed, machine hung) or the engine could not work (login session
  expired, out of quota, API error, a claude, codex or agy session cut off mid-way: the output stream stops without a result line,
  even with exit code 0; after every fallback was tried): the card stays `doing`, and `roster status` says
  "not running: its last run was cut off". Running it again keeps its rank and does not count as a fix
  round. When the machine loses network (`offline`: the API cannot be reached) it stops at once without
  trying fallbacks, since every model needs that same network.
- **A worker that will not exit:** when the card is done but the process still runs after 2 minutes
  (usually a hung child command), roster stops it and everything it started; the summary says `stopped`.
  Ctrl-C also stops the worker.
- **The Mac does not sleep mid-run:** on macOS, roster keeps the machine awake (`caffeinate -i -s`; `-s`
  only works on mains power) while a worker runs. Closing the lid still sleeps it. When the machine runs on
  battery or has Low Power Mode on, `roster run`/`review` prints `# warning: this Mac is …` before running:
  builds, rehearsals and measurements run several times slower and may fail for that reason alone.

## Boundaries

- **Workers do not call workers:** a worker reads the project's rules: `CLAUDE.md`/`CLAUDE.local.md`
  (claude), `AGENTS.md` or `AGENTS.override.md` (codex), `AGENTS.md` (agy). A claude worker does not load `session.md` even when `CLAUDE.local.md` imports it
  (roster passes `claudeMdExcludes`); codex sees only one line pointing to it. roster marks worker
  processes (`ROSTER_WORKER`) and refuses `roster run`/`review` called from inside one; the top of
  `session.md` also tells workers to skip that file.
- **The project's rules win:** a worker treats CLAUDE.md, AGENTS.md and the rule files they point to as
  instructions above the role prompt, and stops `blocked` if the card asks for something the rules forbid.
- **Budget:** a provider can set `max_budget_usd` for one claude worker's run; the shipped `roster.json`
  does not set it, because cutting off a worker mid-run costs more than it saves. The cap for a whole run is
  `budget` in `run.json` (`{"usd": 60, "hours": 12}`): roster checks it before starting each worker and does
  not cut a running one ([ADR-0003](adr/0003-run-budget.md)).
- **Turn cap:** a claude worker stops after 500 turns (the longest real run took 220). Past that it is
  going round in a loop, most often checking on a background command turn after turn; the card fails with
  that reason and no fallback runs.
