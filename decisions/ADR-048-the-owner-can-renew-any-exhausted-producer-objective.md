# ADR-048: The owner can renew any exhausted producer objective

## Status

Accepted

Extends [ADR-040](ADR-040-a-ticket-stops-where-the-review-its-work-waits-on-stops.md), which extended the owner-approved reset to review lanes.

## Date

2026-12-23

## Context

A test author stalled twice in a full staged delivery. Its capability reservation then worked, and an independent review asked for corrections. The coordinator reserved the round's one strategy for a test fixer. A network outage ended the fixer's session before it changed a file or published an outcome. A test fixer never continues, so its coordinator retired it and settled the attempt.

The budget had then spent its two stalls, its capability slot and its strategy. `objective inspect` answered `exhausted` and `canBlock`, and the ticket was blocked for the owner's decision. The owner had none to make: `objective_decision` offered the reset only for the `code` and `final` gates. An exhausted architecture, tests or documentation author could stop a ticket, and no supported action could start it again. No record or test gives a reason for the limit.

Options considered:

- **A: Give the strategy back when its attempt was interrupted.** The objective would continue without the owner. But an interruption says nothing about how much of the strategy ran, so the factory would have to judge that, and an objective whose strategies keep being cut off would never stop. An author that exhausts its budget on real stalls would still have no way out.
- **B: Offer the owner-approved reset for every exhausted producer objective.** One owner decision is needed after an outage that nobody is at fault for.
- **C: Start a new run for the ticket.** It needs no change, and it loses the approved architecture and plan and the review history. It also renews the budget without the owner's decision.

## Decision

**B.** An objective that is exhausted, and so may block the ticket on the owner's decision, offers the reset whatever its gate. `objective_decision` keeps the decision, and RetryBudget's `reset_scope` still refuses a prerequisite shared with a review lane.

The reset renews the objective that offers it (`reset_target`). Producers of two decisions may share a prerequisite, and inspection offered the reset for one of them while `reset-request` refused it because it found two. The budget is theirs together, so its renewal is too.

Nothing else about the reset changes. It requires the accepted `BLOCKED` handoff, reconciled writers and effects, and the owner's approval of the native form in the owner's session. It renews one budget for one round, and its totals keep every earlier stall and strategy.

## Consequences

- When a producer objective is `exhausted` and the ticket's `BLOCKED` handoff is accepted, the owner can renew it on the same pin, with its approved decisions and retained work, unless a review lane shares its prerequisite.
- Three dead ends that predate this decision remain, each for a change of its own:
  - The last strategy completes and its review asks for a correction. The objective answers `review`, not `exhausted`, while dispatch admission refuses the fixer. ([ADR-049](ADR-049-a-producer-whose-last-attempt-succeeded-takes-the-work-its-review-asks-for.md) closes this one.)
  - Two decisions share a budget and both contributed stalls. The stalled objective's own attempts do not demonstrate the exhaustion, so it answers `reconcile` and offers no reset.
  - An exhausted, interrupted fixer of a renewed decision leaves a producer round as that decision's latest. A later objective then waits on no review, offers its own retry actions, which admission refuses, and holds the ticket.
- An interrupted strategy stays spent. An outage at that point costs the owner one form.
- A delivery that an earlier build blocked this way recovers after an update: the new coordinator session requests the reset on the existing blocked handoff.
