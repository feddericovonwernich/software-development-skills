# ADR-043: An accepted verdict stands without its turn settlement once its reviewer is proven gone

## Status

Accepted

Amends [ADR-035](ADR-035-each-review-seat-has-its-own-retry-budget.md): a series whose original's settlement is missing can be walked. While that original may still run, it still admits no strategy.

## Date

2026-12-22

## Context

A contextual reviewer leaves two records when it finishes. It publishes its verdict and releases its execution. Then, at the end of its turn, the lane writes the turn's settlement (`<assignment>.<attempt>.settled.json`). The next contextual review of the decision continues or replaces that reviewer, and its reservation names both.

A reboot, a crash or a closed pane between the two loses the settlement for good (#189). The series walk read the settlement whenever the verdict was accepted, so its absence failed the whole series: every later review of the decision was refused with `review_held` and the name of a missing file. Nothing could recover it. A released execution cannot be retired, and no one may write the lane's record for it. A coordinator that retires a reviewer proven gone after it published, as the writers guide tells it to, reached the same dead end. Factories in containers ([ADR-042](ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md)) restart more often than hosts, so this would happen more.

The settlement answers one question: **has the turn that produced this verdict ended?** A continuation needs it, because the next prompt goes into the same session. A replacement needs only to know that the earlier reviewer can no longer act, and its process and pane prove that without the settlement.

Options considered:

- **A: Ask the owner to approve a restart.** Safe, but it asks a person for a fact the machine can prove.
- **B: Let a command write the missing settlement.** It would put a record of the lane's turn in the hands of someone who did not observe it.
- **C: Let the route decide from the evidence there is.** Without a settlement the reviewer can only be replaced, and only once it is proven gone.

## Decision

**C.** GateRound's `contextual_route` owns the answer. For an accepted verdict without its settlement:

| The original reviewer | Route |
|---|---|
| Observed working or blocked, its process live | `wait`, as before |
| Proven gone: its pane is missing, and its process ended or belongs to an earlier boot | `replace` with a fresh writer (`pane_lost`) |
| The same, launched before execution records and on an earlier boot | `request_decision`, as before. The owner's confirmation binds that the settlement was lost |
| Anything else: idle, its pane or process unknown, or only one of the two gone | `hold`. The reason names the next action for what is observed |

- **It never continues.** `check_continuation` refuses a reservation that continues an unsettled turn, and the native tool refuses such a decision.
- **`unsettled_turn` gives the reason**, and the delivery's worker observations ask it too. While the reviewer may still run, its assignments stay `unknown`, so no transfer treats the turn as finished. They ask it only for the last reviewer of the series: an earlier one was proven gone when its replacement was reserved, and whoever uses its old pane later does not reopen that.
- **While it holds, nothing is prepared or reserved for the lane.** Whether the original will be continued or replaced is not known yet, so an attempt named for either writer could be lost, and a halted lane has only one. The factory names each session it prepares ([ADR-044](ADR-044-the-factory-names-every-session-it-starts.md)), so it has no name to give. `dispatch prepare`, `retry record`, `retry inspect` and the review status all get that answer from one walk (`continuing_writer` and `continuing_assignment`), with the next action for what is observed. The review status offers Reviewer B meanwhile, when that seat is missing.
- **The replacement's reservation records the loss**: it names the verdict and the host, and no settlement. A settlement that appears later conflicts with that reservation and holds the series.
- **A settlement that exists is checked as before.** One that conflicts with the reservation, host or verdict holds.
- **The owner is told.** The form that asks for a historical reviewer's inactivity says that the record of its turn was lost.

## Consequences

- An interruption after the verdict no longer strands the decision. The accepted verdict stands, and the next review starts with a fresh contextual writer, which loses the original's context as any replacement does.
- A settlement that someone deleted reads as one that was never written. Until now deletion held the series. The verdict's own digest, its receipt and the closed execution are still verified, and the reviewer must be proven gone.
- While the reviewer may still run, `dispatch prepare` still answers `review_held`, now with the next action instead of the name of a missing file. A dispatch an earlier release already prepared is held by `review resolve`.
- The external verifier's `review-loss` scenario still requires every predecessor's settlement. It starts from a settled original, and it refuses a replacement that followed a lost one.
- After a restart, Herdr can restore a pane that still reports its ended session. Its state is then unknown, and the series holds until that pane is closed. In a factory's container, its start closes those panes (ADR-042).
