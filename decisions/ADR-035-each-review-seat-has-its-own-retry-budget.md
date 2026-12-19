# ADR-035: Each review seat has its own retry budget, and a capability reservation starts a fresh session

## Status

Accepted

Amends [ADR-016](ADR-016-a-gate-decision-has-one-review-status.md): a full review has one budget per reviewer seat instead of one per decision. Amends [ADR-034](ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md): replaces its first known limit. Keeps [ADR-019](ADR-019-an-impossible-contextual-dispatch-is-refused-at-preparation.md)'s rule that a continuation carries no retry model, and applies it to a reviewer launched on one.

## Date

2026-12-19

## Context

A retry budget gives a stalled lane one capability reservation per round: an upgrade, or a retention of its harness's target. Since ADR-034 it names the seat it reserves, and its model reaches only that seat's dispatches.

A contextual Reviewer A is different from every other lane. Its next assignment can continue its live session (ADR-027), and a session keeps the model it was started with. That raised two problems:

- A reservation for Reviewer A's seat gave the next contextual dispatch a model the live original could not run. The continuation was refused, and a fresh writer was held while the original could continue, so the reservation was stranded (ADR-034, known limits).
- A reviewer started as a fresh session on a retained model was refused when it continued later: the budget gave the continuation that model, and ADR-019 refuses a continuation with any retry model.

Reviewers A and B shared their decision's review prerequisite, and so its budget. When B stalled twice and spent the round's strategy, the round stayed halted with only a capability slot left, which a live Reviewer A cannot take without losing its session. Four rounds of review on #172 tried to exempt A's continuation from a halt that was B's: each round found new interactions (whose stall halted the round, what an exempt attempt holds, when a continuation prepared before the halt is bound, what the status reports).

The review series already knows whether Reviewer A continues: GateRound's ledger facts name the original's writer and whether its last closed assignment can be continued (accepted, not retired).

Options considered:

- **A: Bind a continuation to its launch model**, and withdraw a reservation that would change it. Needs the model carried through every surface and a new disposition, and does not solve B's strategy halting A.
- **B: Exempt a continuation from another seat's halt.** Tried in rounds 1 to 4 of #172: the exemption needs its own bound, record kind, late binding and status, and each added rule met another.
- **C: Give each reviewer seat its own prerequisite.** B's stalls never halt A. A's own stalls spend A's budget, as any lane's do.

## Decision

**C, chosen by the owner.**

- A prerequisite governs at most one reviewer seat of a gate. `dispatch prepare` refuses a review lane whose seat differs from a reviewer seat already dispatched under the prerequisite in the same gate (`prerequisite_shared`, nothing created), naming both. Producers and reviewers keep their own budgets, as before; across gates the check does not apply.
- `objective inspect` reports each required review seat's own budget (`budgets: {role: {prerequisite, retry}}`) and escalates a dispatching step only by the budget of the role it dispatches: the contextual route and a disputed verdict's new round dispatch A; a rereview or a `prepare` names its role. `prerequisite` and `retry` remain the latest reviewer's. A `prepare` command names that role's prerequisite.
- The review series decides whether a contextual dispatch continues (`cli/_review_continuation`), at preparation, inspection, reservation, submission and resume.
- A continuation keeps its live session and the model it runs, so it never takes a retry model. A capability reservation cannot be spent on one (`model_mismatch`, nothing recorded).
- Every preparation records its route (`continuation: true|false`). An interrupted preparation resumes only on that route (`retry_held` otherwise); a capability preparation stays a fresh session, because replay keeps the reservation's kind.
- `retry record --disposition upgraded|retained` names the seat of a lane the budget governs: one dispatched under it (`governed_seats`). `retry inspect` lists the seats it can name as `reservableSeats`. A contextual reviewer's seat is refused (`upgrade_not_allowed`) while the series says its original continues: a reservation would be stranded. A lost or retired original is replaced by a fresh session that takes the reservation.
- When A's budget has spent its strategy and its capability slot cannot reach the continuing original, `objective inspect` reports `exhausted` for the owner (`canBlock`), as for an exhausted budget.

## Consequences

- B's stalls never halt A, and the reverse. A failing continuation spends its own budget: two stalls, the strategy, then the owner.
- Every full review needs two review prerequisites. Gates, guides and the verifier's scenarios name one per reviewer; a lane that reuses its peer's is refused before anything is created.
- A reviewer started on a retained or upgraded model continues on it, and its continuation names no model.
- `retry record` for a contextual seat observes the original's runtime, as `review resolve` does.
- `objective inspect` still does not know which seat a pending reservation is bound to (ADR-034, second known limit).
