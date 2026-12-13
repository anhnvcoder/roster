# Architecture decisions (ADR)

Each decision that someone will later ask "why is it like this?" about has a file `NNNN-<slug>.md`:
Status, Date, Context, Decision, Consequences. Do not edit the Decision part of an accepted ADR: a new
ADR replaces it, and the old ADR's status changes to `Superseded by NNNN`.

| No. | Decision | Status |
|---|---|---|
| [0001](0001-code-checks-before-model-review.md) | Check with code before spending a model review round | Accepted |
| [0002](0002-finding-kinds-and-lessons.md) | Findings have a kind; mistakes repeated across runs are grouped into lessons | Accepted |
| [0003](0003-run-budget.md) | Each run can have a cap on cost and worker hours | Accepted |
| [0004](0004-lead-questions-hold-the-plan.md) | Unanswered lead questions hold every card of the plan | Accepted |
| [0005](0005-profiles-are-ways-in-lite-and-mixes-compose.md) | Profiles are ways in; lite and mixes compose them | Accepted |
| [0006](0006-ledger-keeps-card-trees.md) | The ledger keeps each card's trees and paths, so a change can be replayed later | Accepted |
