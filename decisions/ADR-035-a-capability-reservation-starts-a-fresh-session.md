# ADR-035: A capability reservation starts a fresh session

## Status

Accepted

Amends [ADR-034](ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md): replaces its first known limit. Keeps [ADR-019](ADR-019-an-impossible-contextual-dispatch-is-refused-at-preparation.md)'s rule that a continuation carries no retry model, and applies it to a reviewer launched on one.

## Date

2026-12-18

## Context

A retry budget gives a stalled lane one capability reservation per round: an upgrade, or a retention of its harness's target. Since ADR-034 it names the seat it reserves, and its model reaches only that seat's dispatches, the reserved attempt and the later ones while the budget keeps it.

A contextual Reviewer A is different from every other lane. Its next assignment can continue its live session (ADR-027), and a session keeps the model it was started with. That raised two problems:

- A reservation for Reviewer A's seat gave the next contextual dispatch a model the live original could not run. The continuation was refused, and a fresh writer was held while the original could continue, so the reservation was stranded (ADR-034, known limits).
- A reviewer started as a fresh session on a retained model was refused when it continued later: the budget gave the continuation that model, and ADR-019 refuses a continuation with any retry model.

During the review of #170, a series of fixes let a continuation carry the model it was launched with, withdraw a reservation, and follow the reservation in the review status. Each round of review found new interactions between them (#171).

Reviewers A and B share their gate's review prerequisite, and so its budget. When B stalls twice and spends the round's strategy, the round stays halted with only a capability slot left. A live Reviewer A, whose last verdict was accepted, cannot take that slot without losing its session, yet it must review the next round (#172, both reviewers).

The review series already knows whether Reviewer A continues: GateRound's ledger facts name the original's writer and whether its last closed assignment can be continued (accepted, not retired). A stalled attempt that reached its native reservation is retired, and the route replaces it (`contextual_route`). A claim retired before that reservation is skipped by the series, so the original still continues.

Options considered:

- **A: Bind a continuation to its launch model.** The ledger records the model each session was started with, and a reservation that would change it is withdrawn. This is the work above; it needs the model carried through preparation, launch, submission and resume, a new disposition, and status that follows the reservation. It does not solve the strategy-first case.
- **B: A capability reservation starts a fresh session, and a continuation needs no reservation while the halt is another lane's.** A continuation never takes a retry model; on a halted budget it runs without a reservation as long as its own seat has not stalled in the round. A reservation for a contextual reviewer's seat is accepted only when the series route would start a fresh session.
- **C: Stop for the owner when no lane can spend the remaining slot.** Keeps the budget strict, but adds a blockage the workflow has no transition for, and a healthy reviewer waits for a person.
- **D: Give each reviewer seat its own prerequisite.** B's stalls would never halt A, but every gate's prerequisites, the guides and the verifier's scenarios assume one review budget.

## Decision

**B.**

- The review series decides whether a contextual dispatch continues: its writer is the original's, and the original's last closed assignment can be continued (`cli/_review_continuation.continues`, from GateRound's `ledger_facts`). The same answer is used at preparation, inspection and reservation, review submission, and resume after an interruption.
- A continuation keeps its live session and the model it runs, so it never takes a retry model, whatever the budget retains for its seat.
- On a halted budget, a continuation is admitted at preparation without a reservation while its seat has no registered stall in the budget's current round: the halt is another lane's. Its preparation is recorded as `exempt`, with `objective_history` so that legacy ledgers replay it, holds the budget like a reserved attempt and settles the same way. A continuation prepared before the budget halted is admitted on the same terms when it is claimed or resumed, which records it as exempt then, and read without a record by inspection and `review resolve`. Once the seat's own attempt stalls, its continuations need the strategy like any retry, so a failing continuation cannot repeat for free. `objective inspect` reports the same answer (`continuationExempt`) and keeps the continuation route, from the contextual route or a disputed verdict's new round, instead of asking for a reservation.
- Every preparation records its route (`continuation: true|false`). An interrupted preparation resumes only on that route, as a continuation or as a fresh session; the other route is held (`retry_held`) until the attempt is settled as never launched and another is prepared. A strategy preparation from before routes were recorded resumes on either; a capability preparation stays a fresh session, because replay keeps the reservation's kind. Replay refuses a continuation bound to a capability reservation.
- A capability reservation cannot be spent on a continuation (`model_mismatch`, nothing recorded).
- `retry record --disposition upgraded|retained` names the seat of a lane the budget governs: one dispatched under the prerequisite, or a review lane its decisions require (`REVIEW_SEATS` of their mode), dispatched yet or not (`governed_seats`). `retry inspect` lists them as `reservableSeats`. For a contextual reviewer's seat it asks the series route that `review resolve` takes for that governed decision, from the ledger and the original's runtime: while the original continues (or is busy), the reservation is refused and the original continues without one; a lost or retired original is replaced by a fresh session that takes the reservation; an unreconciled series is held. A budget that governs nothing registered yet names any seat, but a contextual reviewer's seat still asks the series registered for it.
- No `withdrawn` disposition is added: a reservation that would be stranded is refused when it is recorded.

## Consequences

- When B spends the round's strategy and A must review, A continues. When A's own attempts spend the strategy, B's seat, which every full review requires, takes the capability slot. A review's budget always governs a seat that can take it, so a halted round always has an admissible step.
- A continuation that stalls ends its seat's exemption for the round; its next continuation needs the strategy.
- A seat the budget does not govern is refused, listing the governed seats. A lane that delivered after its stall can still be reserved: an accepted impediment or verdict does not finish it.
- A reviewer started on a retained or upgraded model continues on it, and its continuation names no model.
- `retry record` for a contextual seat observes the original's runtime, as `review resolve` does.
- `objective inspect` still does not know which seat a pending reservation is bound to (ADR-034, second known limit).
