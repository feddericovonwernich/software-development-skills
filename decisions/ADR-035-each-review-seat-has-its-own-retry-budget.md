# ADR-035: Each review seat has its own retry budget, and a capability reservation starts a fresh session

## Status

Accepted

Amends [ADR-016](ADR-016-a-gate-decision-has-one-review-status.md): each review lane has its own budget instead of one per decision. Amends [ADR-017](ADR-017-a-rejecting-verdict-has-one-recorded-disposition.md): a peer's dispute in the same round is concurrent, not earlier. Amends [ADR-034](ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md): replaces its first known limit. Keeps [ADR-019](ADR-019-an-impossible-contextual-dispatch-is-refused-at-preparation.md)'s rule that a continuation carries no retry model, and applies it to a reviewer launched on one.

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

**C, chosen by the owner, kept per review lane:** a review lane is one reviewer role of one gate decision (gate, scope, role). Separating only the two seats of a decision was not enough in review: a lane could change prerequisite to leave its own halt, and a prerequisite shared with another decision's lane offered a slot that lane could not spend. Letting a corrected artifact's binding start a new budget was tried in rounds 7 and 8. Each round found new ways for a lane to move between budgets and leave state behind. The owner chose the strict rule instead: one budget per lane for the whole decision.

- `dispatch prepare` (`delivery/retry/lanes.check_review_budget`) refuses, before anything is created:
  - a review lane under a prerequisite that governs another lane, producer or reviewer, and a producer under one that governs a review lane (`prerequisite_shared`);
  - a review lane under a prerequisite other than the one it was last dispatched under in the decision (`prerequisite_switched`).
- A lane's budget is its latest registration's prerequisite, for every round and binding of the decision. Admission and `objective inspect` (`budgets`, the rereview command and the verification route) read the same registrations. An exhausted lane is the owner's decision for the whole decision, a corrected artifact included.
- A legacy prerequisite a review lane has left (`current_lanes`) governs it no more. It offers no seat for that lane. Once it governs no lane, `retry inspect` reports it `superseded`, without the strategy or capability actions, and `retry record` refuses a new reservation there (`retry_superseded`).
- A retry reservation names an identity no round has registered (`assignment_reused`), so only its own dispatch can settle it; a strategy for a continuing contextual original also needs an assignment other than the series' predecessor, under any prerequisite, as its continuation does (`continuing_assignment`). An attempt whose dispatch is settled or accepted but whose outcome is unrecorded is reported the same way (`staleAttempt`, `retry inspect`), in any round.
- An attempt held by a lane's budget but prepared in an earlier round is reported by `objective inspect` (`staleAttempt`, `next` = `reconcile` with `assignment reconcile` on that round): its dispatch is settled where eligible and its outcome recorded before the lane's next dispatch, which its budget would refuse. A preparation whose exact registration (dispatch path, prerequisite, assignment, attempt) no round holds never launched, and `retry record --disposition stalled` retires it under the delivery lock (`interrupted_preparation`), with the model it bound, if any, even when a replay is no longer admitted; only a stall does. A reservation never prepared on a superseded key retires the same way, so a pre-ADR strategy left there is not stranded. `round create` refuses to supersede a round whose retry preparation is unregistered at its own dispatch path (`retry_unregistered`) until it is replayed or retired. Both this hold and a dispute bound reached on the decision decide `block-ticket`, as an exhausted budget does.
- Cutover, for ledgers written before this rule:
  - a prerequisite that already governs the lane keeps it, with the shared budget;
  - it keeps the producers of a gate and scope it already governs, so their objective keeps its repair roles;
  - a capability reservation recorded for a seat none of its lanes runs now is prepared where it was reserved, before any other check and also when its preparation was interrupted; a lane that left the key before the rule drains its reservation there, once the budget it runs on now holds no pending attempt.
  It takes no other new lane. A key that governs no lane never takes this path.
- `objective inspect` reports each required review lane's own budget (`budgets: {role: {prerequisite, retry}}`) and escalates a dispatching step only by the budget of the role it dispatches. The contextual route and a disputed verdict's new round dispatch A; a rereview or a `prepare` names its role, and its command names that role's prerequisite. `prerequisite` and `retry` remain the latest reviewer's.
- The review series decides whether a contextual dispatch continues (`cli/_review_continuation`), at preparation, inspection, reservation, submission and resume.
- A continuation keeps its live session and the model it runs, so it never takes a retry model. A capability reservation cannot be spent on one (`model_mismatch`, nothing recorded).
- Every preparation records its route (`continuation: true|false`). An interrupted preparation resumes only on that route (`retry_held` otherwise); a capability preparation stays a fresh session, because replay keeps the reservation's kind.
- One answer decides whether a capability reservation can reach a lane (`cli/retry.lane_reservable`): any lane but a contextual reviewer whose original continues; unknown while its series is held. For a seat, any lane that can take the slot admits it; otherwise an unknown one holds (`review_held`), and otherwise it is refused (`upgrade_not_allowed`). `retry inspect` (`reservableSeats`, `heldSeats`), `objective inspect` (each budget's `reservable`, and the latest reviewer's `retry`) and `retry record --disposition upgraded|retained` all ask it, and the inspections drop `upgrade` and `retain` from `actions` where the slot cannot be spent.
- When A's budget has spent its strategy and its capability slot cannot reach the continuing original, `objective inspect` reports `exhausted` for the owner (`canBlock`), as for an exhausted budget. While the series is held, it reports `reconcile` instead, and the inspection still answers. A series whose ledger cannot be walked (an original's settlement missing, say) admits no preparation: halted or with a reservation not yet prepared, `objective inspect` reports `reconcile` for its lane (`seriesHeld`), and no capability reservation reaches it. A strategy is refused (`review_held`) only when no lane its prerequisite governs could spend it (`cli/retry.strategy_hold`), and `retry inspect` then drops it and reports `strategyHeld`; on a key shared before this rule, a fresh lane still takes it. One held only by its original's runtime is walked: the original may still continue, so a strategy names an assignment distinct from its predecessor, and preparation admits it while review resolve holds the dispatch.
- A rejection comes after the disputes of earlier rounds and of its own seat's earlier attempts; its peer's verdict in the same round is concurrent (`prior_disputes`). It is bound by them only while it has no new judgment (`open_disputes`). Admission (`dispute_bound`) and the review status ask the same question per rejection, and the status asks it for the binding (`disputeBound`): no dispatching or launch step, nor a contextual hold for the bound, is offered under it, whichever seat rejects now, and the owner adjudicates; a route that changes the binding stays.

## Consequences

- B's stalls never halt A, and the reverse. A failing continuation spends its own budget: two stalls, the strategy, then the owner. A resolution with an accepted verdict in between admits the lane's next review as verified progress ([ADR-041](ADR-041-a-review-lane-whose-strategy-worked-takes-its-next-review-as-verified-progress.md)).
- Every full review needs two review prerequisites per decision, and each decision its own. Gates, guides and the verifier's scenarios name one per lane; a lane that reuses another's, or changes its own, is refused before anything is created.
- Deliveries started before this rule keep their shared review prerequisites, and with them the shared budget and its dead end, until their decisions close; the owner path is their exit.
- An exhausted review lane is never renewed in this delivery: the owner-approved reset still covers only implementation objectives, and extending it to review lanes is a follow-up. Before ADR-035, a coordinator could carry on under a new review prerequisite without the owner; that path is closed. Superseded by [ADR-040](ADR-040-a-ticket-stops-where-the-review-its-work-waits-on-stops.md): the owner-approved reset renews a review lane its review stops on, and work that waits on that review no longer holds the ticket.
- A reviewer started on a retained or upgraded model continues on it, and its continuation names no model.
- `retry record` and `objective inspect` for a contextual lane observe the original's runtime, as `review resolve` does.
- `objective inspect` still does not know which seat a pending reservation is bound to (ADR-034, second known limit).
- An approved decision whose lane budget still holds an accepted attempt with no recorded outcome is not listed by `objective inspect`, though `gate check` refuses until `retry record` (#173).
