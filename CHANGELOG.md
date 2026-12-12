# Changelog

All notable changes to roster are written here, in the shape of
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). roster follows
[Semantic Versioning](https://semver.org/): while it is 0.x, a minor version may change the
config, the card format or a command's behaviour; the line here says how to move over.

## [Unreleased]

### Added

- A mix profile can seat the work on cards with a tag apart (`"tags.docs": "claude-sub"`); the shipped
  `claude-agy` writes its docs cards on Claude.
- A claude worker stops after 500 turns, and the worker rules say to wait on a long command in one call
  instead of checking on it turn after turn.
- The ledger keeps each review finding's severity, kind and the relative path and line it names
  (not its words), every gate question's probability, not only the highest, and whether the gate
  read a diff cut at 60,000 characters.

- A gate question can carry its own threshold and stay out of the borderline band
  (`{"text", "threshold", "borderline"}`), and `gate.trial` adds `contract`, `concurrency` (0.5) and
  `failure` (0.7) when `"gate_trial": true` is in a run's `run.json` or the project's `.roster.json`; off by
  default.

- The lead writes a `threat model` Definition (who runs the change, who can reach it, what a failure
  costs), and reviewers rate security and robustness findings against it: an attacker or event outside
  it is P2. A plan with dev cards and no such line goes to its critique as a P1.

### Changed

- A plan problem roster finds in code that the advisor confirms does not apply (the named test asserts
  nothing the change touches) is a P2 naming what it checked, not a P1 that costs the plan a round.
- The dev role keeps scratch copies, previews and probes under `$TMPDIR`, outside the project.
- The gate's `deletion` question leaves out temporary files, build output, caches and data a test
  created for itself: test teardowns, `make clean` and runbooks that only describe deleting no longer
  reach a judgment review on it. `evals/gate` gains 21 labelled cases for `facts`, `deletion` and
  `untrusted` (66/66 at 0.5).
- The codex `astra` alias runs GPT-6.3 Astra (`gpt-6.3-astra`).
- A dev in a fix round fixes each finding's mistake wherever it recurs in the files it owns, not
  only the lines the review named.
- `roster stats` reads each card's first gate (a later one reads the change after a fix round), puts
  the level its review ran at beside the gate's, and counts the gated cards that had no review.

### Fixed

- A lead card that stopped `blocked` on its questions no longer stays `blocked` once every question
  is answered: the first card of its plan to start marks it `done`.
- agy refusing an account ("not eligible for Antigravity") stops a card as a failed login, not an API
  error.
- A review that names kinds no longer counts its status lines on earlier findings (`P1 … resolved`,
  in any language) as new findings in the ledger and `roster lessons`; the reviewer role asks for
  `Resolved:` / `Still open:` lines.
- A fix round escalated to a tier seated like the one before says so (`; the same seat as before`),
  instead of reading as a stronger worker.

## [0.1.0] - 2026-12-08

First versioned release; earlier work is in the git history.

### Added

- `roster --version` prints the release and the commit it runs from.
- `roster doctor` says whether a newer roster is out (it asks the remote at most once a day).
- `roster update` brings a git-clone install up to date; it refuses while roster runs work or
  while the clone has changes of its own.

[Unreleased]: https://github.com/anhnvcoder/roster/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/anhnvcoder/roster/releases/tag/v0.1.0
