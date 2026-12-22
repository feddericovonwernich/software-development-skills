# ADR-040: A ticket stops where the review its work waits on stops, and the owner can renew that review lane

## Status

Accepted

Amends [ADR-035](ADR-035-each-review-seat-has-its-own-retry-budget.md): an exhausted review lane can be renewed by the owner-approved reset, which ADR-035 left to a follow-up.

## Date

2026-12-21

## Context

In a full delivery, the architecture decision was renewed on a changed binding (#185). Fresh Reviewer B approved it. Contextual Reviewer A had to continue its live original, but its lane had spent its strategy, and its capability slot cannot reach a continuation (ADR-035). The review status handed the lane to the owner: `exhausted`, `canBlock`.

A test fixer downstream had one settled `NO_PROGRESS`, so its budget offered repair, narrow, continue, replace and ask. Its next dispatch needs the renewed architecture decision approved first, and dispatch admission refuses it until then (`verify_predecessors`). `block-ticket` read only the fixer's retry actions, and refused the handoff with `recovery_required`. Three answers disagreed: `objective inspect` offered the fixer's actions, admission refused them, and the handoff counted them as runnable work. Nothing could move.

Had the ticket been blocked, the owner still had no supported action. The owner-approved reset renewed only implementation objectives. It also requires an upgrade in the round, which a lane whose capability slot cannot reach its continuing original never spends.

Options considered:

- **A: Report the deadlock and let the owner end the run.** It changes the pin, and it loses the approved work and the healthy reviewer.
- **B: Let `block-ticket` skip every objective while a review is at the owner's stop.** Independent work could still run, and the block would hide it.
- **C: An objective whose next dispatch waits on an earlier decision follows that decision's review; and the owner-approved reset covers the review lane the review stops on.**

## Decision

**C.**

- **Which objective waits is TicketDelivery's answer (`awaited_review`, `delivery/ticket/model/blockage.py`).** An objective waits on the earliest decision of the active route, before its own, whose latest review round is not approved, when two conditions hold:
  - every action it offers starts another dispatch (repair, narrow, continue, replace, upgrade, retain, implement), or asks the owner;
  - its budget holds no attempt.

  The order is GateRound's `gate_sequence`. `cli/gate.delivery_order` reads it from the brief's latest rounds without verifying them, because ordering approves nothing. When the order cannot be established, as on a staged route whose plan has no review round yet, nothing waits.
- **A waiting objective stops where that review stops.** `blockage_rows` gives it the review's `next`: actor, whether it permits blocking, reason and command. A review at the owner's stop permits a decision-bound block. A review still in progress refuses it, as `waits for GATE/SCOPE`.
- **`objective inspect` reports the same answer** as each objective's `waitsFor = {gate, scope, round}`, beside the retry actions it will offer afterwards. Admission is unchanged: it already refuses the dispatch.
- **GateRound's status names the lane it hands to the owner.** `lane_stop` decides: `exhausted`, or `unreachable` when the strategy is spent and the capability slot cannot reach the continuing original. The `exhausted` step carries `lane = {role, prerequisite, stop}` and `resetAction: request_reset`.
- **The owner-approved reset renews such a lane** (`retry reset-request`, `retry reset-apply`). It works as for an objective, after the decision-bound `BLOCKED` handoff, with the owner's answer in the owner's session.
  - It renews only the lane the review stops on (`reset_lane`), and only under a prerequisite that governs no other lane.
  - The request binds the review round and binding instead of a product baseline.
  - For an `unreachable` lane, the request and its reset record carry `capability: unreachable`. Replay then admits the reset without a spent upgrade. Without that record, replay requires the upgrade as before.

## Consequences

- When all remaining work waits on a review at the owner's stop, the ticket can be blocked with the decision. Work on that decision, or before it, still holds the ticket, and so do attempts still to settle or reconcile.
- The owner can renew a review lane on the same pin, without the following:
  - terminating the live original reviewer;
  - rewriting history: the reset is appended, and its totals keep the earlier stalls and strategy;
  - changing the lane's prerequisite;
  - setting aside the other lane's accepted verdict.

  After the ticket resumes, Reviewer A continues its original on the renewed budget.
- A review prerequisite shared with another lane before ADR-035 cannot be renewed this way: renewing it would renew the other lanes too.
- An objective waiting on a decision whose round has no review yet (a producer round) does not wait under this rule: its own actions still hold the ticket.
