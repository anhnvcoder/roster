# 0006. The ledger keeps each card's trees and paths

- Status: Accepted
- Date: 2026-12-13

## Context

Weighing a new check (red/green evidence on the base tree, mutation of a card's change) means replaying old
changes: running a card's tests on the code before and after it. The tree hashes needed for that lived only
in the card's frontmatter under the project's `.roster/runs/`, which a user may clean or lose; the ledger
kept costs, verdicts and finding locations but not which code a card changed. Cards of one run that ran side
by side also start from the same `base_tree`, so a diff of base to head mixes in sibling cards' work unless
it is read under the card's own `owns`.

## Decision

- A card run that changed code writes `trees` (`base`, `head`) and `paths` (the card's `owns`) into its `run`
  event; a main-session fix writes the `trees` it moved to into its `fixed` event.
- `roster stats --import` adds a `trees` event for each earlier card the ledger has no trees for, and leaves
  out a card that runs at the time (its log is still being written).
- The ledger keeps hashes and paths only, not diffs or finding text: the git objects stay in the project's
  repository, and the ledger stays small and free of code.

## Consequences

- A change can be replayed from the ledger alone while its repository keeps the objects; a pruned or
  rewritten history loses the replay, not the rest of the record.
- A card's change is its `trees` read under its `paths`; a reader that ignores `paths` sees sibling cards'
  work.
- Each code-changing run event grows by two hashes and a path list.
