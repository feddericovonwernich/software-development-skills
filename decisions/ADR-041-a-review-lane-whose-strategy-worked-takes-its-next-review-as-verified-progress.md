# ADR-041: A review lane whose strategy worked takes its next review as verified progress

## Status

Accepted

Amends [ADR-035](ADR-035-each-review-seat-has-its-own-retry-budget.md): in a halted round, a resolution with an accepted verdict admits the lane's next review. Amends [ADR-040](ADR-040-a-ticket-stops-where-the-review-its-work-waits-on-stops.md): its owner stop and reset apply to such a lane once it stalls again.

## Date

2026-12-22

## Context

On code slice 01, contextual Reviewer A stalled twice, and its one different strategy worked (#187). A approved code round 07, its verdict was accepted, and the retry ledger recorded `strategy`, `prepared`, `resolved`. Fresh Reviewer B asked for one missing lint record. The decision was rebound in round 08 with that evidence only, and B approved. A had to review round 08 too.

Preparing A refused `retry_halted` before reservation. The budget derives its halt from the round's stalls, since replay judges the whole history (ADR-006), and a resolution clears only the consecutive stalls. The strategy was spent, and A's capability slot cannot reach its continuing original (ADR-035), so the review status handed the lane to the owner. Since ADR-040 the owner can renew the lane, but only by blocking the ticket, for a review the lane had just shown it can do.

The halt stops equivalent stalled launches: two stalls require a materially different action. Once that action resolved with an accepted verdict, the lane's next review is a new obligation, not a third equivalent launch. An implementation objective already has this answer: verified progress admits the next preparation of a halted prerequisite without spending a reservation (`progress_from`).

Options considered:

- **A: Derive the halt from the stalls since the last resolution.** Old ledgers worked this way, and could spend a fresh budget after each repair (ADR-006). The round's strategy and capability counts would need their own reset rule.
- **B: Keep the owner's stop, and renew the lane through the ADR-040 reset each time.** Every rebind of a decision whose reviewer once stalled would block the ticket and need the owner, for work the lane just showed it can do.
- **C: Treat the resolution as the review lane's verified progress.** It admits one next dispatch of that lane, and the round's counts stay spent.

## Decision

**C.**

- **RetryBudget's `budget` reports the round's latest resolution (`resolvedAttempt`): the assignment, attempt and dispatch of an attempt the halted budget admitted.** That is a strategy or capability reservation, or a verified-progress preparation, settled `resolved` at the dispatch it was prepared for. A later settlement or a reset replaces it. An attempt dispatched before the halt is no resolution, even when recorded `resolved` after the stalls: the ledger records nothing for an ordinary dispatch, so its verdict would otherwise stand in for the strategy the round never ran.
- **RetryBudget's `review_resolution(state, accepted)` answers whether a halted review lane's next dispatch follows that resolution.** It requires all of these:
  - the budget is halted and holds no attempt;
  - the resolved dispatch is one of this lane's accepted verdicts under the prerequisite: the same gate, scope and role, at that exact dispatch path, with its outcome accepted (`cli/retry.lane_verdicts`). An assignment and attempt can be registered on more than one round, so the identity alone does not name the verdict.

  It answers None for a coordinator's `resolved` record with no accepted verdict, another lane's verdict, the same identity accepted on another round, an attempt the halted budget did not admit, a later stall, a pending or ambiguous attempt, and a reset.
- **`dispatch prepare` asks it under the ledger's lock (`dispatch_slot`).** `admit_dispatch` admits the preparation as verified progress. As for a reservation, the preparation names an identity no round registered: RetryBudget's `check_new_identity` decides it for both, from whether a round registered the identity (`assignment_reused`). The prepared record names the resolution, and replay refuses a preparation that does not name exactly the resolution before it (`retry_invalid`). A reviewer seat's verified progress must name one; an objective's names none.
- **`objective inspect` asks the same answer for each review lane's budget (`resolvedProgress`).** GateRound's `lane_stop` and the budget step then pass the lane's dispatching step through, with no owner stop and no retry step. `retry inspect` reports `resolvedAttempt`. For a prerequisite that governs one review lane, it also reports `resolvedProgress`.
- **Nothing is renewed.** The stalls, the strategy and the capability reservation stay spent, the history is unchanged, and the other lane's accepted verdict stands. The preparation keeps its route: a live original continues. The review series, the binding and the effect holds decide as before.

## Consequences

- A lane whose strategy worked continues on the same pin without the owner. Its next review is prepared, reserved, published, accepted and checked as any other.
- Each resolution admits one dispatch. A later stall ends the progress and restores no allowance: the lane follows its remaining retry options, or reaches the owner's stop and reset of ADR-040 when none is left, as for a continuing contextual reviewer whose strategy is spent. Rebinding without verified progress waives nothing.
- A disputed verdict's rereview after a resolved strategy attempt is admitted the same way, and the round's capability step stays unspent.
- An interrupted preparation resumes on its prepared record. A preparation never registered is retired as a stall, which ends that resolution's progress.
- The rule needs the installation that has it: a run started on an earlier release continues on it only through the update path for active runs ([after an upgrade](../resources/docs/recovery/upgrades.md)).
- Ledgers written before this rule replay unchanged: an objective's verified-progress record names no resolution.
