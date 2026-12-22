# ADR-040: A ticket stops where the review its work waits on stops, and the owner can renew that review lane

## Status

Accepted

Amends [ADR-035](ADR-035-each-review-seat-has-its-own-retry-budget.md): an exhausted review lane can be renewed by the owner-approved reset, which ADR-035 left to a follow-up.

Amended by [ADR-041](ADR-041-a-review-lane-whose-strategy-worked-takes-its-next-review-as-verified-progress.md): a lane whose strategy attempt resolved with an accepted verdict takes its next review as verified progress, so the owner's stop applies once it stalls again.

## Date

2026-12-21

## Context

In a full staged delivery, contextual Reviewer A stalled twice on the architecture decision, then approved on its strategy reservation (#185). The decision was later renewed on a changed binding. Fresh Reviewer B approved the new round. A had to continue its live original, but its lane had spent its strategy, and its capability slot cannot reach a continuation (ADR-035). The review status handed the lane to the owner: `exhausted`, `canBlock`.

A test producer downstream had one settled `NO_PROGRESS`, so its budget offered repair, narrow, continue, replace and ask. Its next dispatch needs the renewed architecture decision approved first. Dispatch admission refuses it until then: `production_inputs` names the decisions a producer round consumes, and `verify` checks the active gate sequence up to the last of them. `block-ticket` read only the producer's retry actions, and refused the handoff with `recovery_required`. Three answers disagreed: `objective inspect` offered the producer's actions, admission refused them, and the handoff counted them as runnable work. Nothing could move.

Had the ticket been blocked, the owner still had no supported action. The owner-approved reset renewed only implementation objectives. It also requires an upgrade in the round, which a lane whose capability slot cannot reach its continuing original never spends.

Options considered:

- **A: Report the deadlock and let the owner end the run.** It changes the pin, and it loses the approved work and the healthy reviewer.
- **B: Let `block-ticket` skip every objective while a review is at the owner's stop.** Independent work could still run, and the block would hide it.
- **C: An objective whose next dispatch admission refuses until an earlier decision is approved follows that decision's review; and the owner-approved reset covers the review lane the review stops on.**

## Decision

**C.**

- **Which objective waits is TicketDelivery's answer (`awaited_review`, `delivery/ticket/model/blockage.py`).** It asks the owners of the facts it composes:
  - **The objective's actions (`objective_decision`).** `dispatches` says whether every next action starts another producer dispatch, or asks the owner instead. The repair of an unsettled impediment does not: the coordinator repairs and settles it first, and admission does not refuse that.
  - **The decisions admission requires approved first (GateRound's `production_prefix`).** These are the decisions before the objective's own on the active gate sequence. Dispatch admission asks the same function: `verify` with `producer` checks the sequence up to its last decision. `tests/decisions/test_production_prefix_decision.py` pins the approvals a producer consumes (`production_inputs`) to it, for every producer decision of a whole-ticket and a staged route. On a staged route whose plan cannot order the slices yet, architecture and the plan are the decisions known to come first; waiting takes that head (`known`), admission never does.
  - **The first decision of that prefix admission refuses on (GateRound's `unsatisfied_predecessor`).** `cli/gate.delivery_route` walks the brief's latest rounds in order, as `verify_sequence` checks them. It stops at a decision whose latest round no review can satisfy now: a producer round, no round, a round that predates the decision before it, or a review round a renewal superseded (`renewal_start`). It also stops at the first pending review. Admission's own checks then confirm that pending review: the decisions before it verify as admission verifies them (`verify_sequence`), and its round binds their current accepted verdicts (`check_predecessor_approvals`, as staffing the review requires). No pending retry of a decision the producer depends on may hold it (`check_lane_may_proceed`, as admission checks dependencies). Where a record cannot be read, nothing waits: the reviews report its reconciliation.
- **The rule.** An objective that dispatches, and whose budget holds no attempt, waits on that pending review when approving it can satisfy admission. Otherwise nothing waits: an earlier decision, and its own work, come first, so the objective's own actions still hold the ticket.
- **A waiting objective stops where that review stops.** `blockage_rows` gives it the review's `next`: actor, whether it permits blocking, reason and command. A review at the owner's stop permits a decision-bound block. A review still in progress refuses it, as `waits for GATE/SCOPE`.
- **`objective inspect` reports the same answer** as each objective's `waitsFor = {gate, scope, round}`, beside the retry actions it will offer afterwards. Admission's behaviour is unchanged: it asks the same `production_prefix` for the decisions it verifies. It refuses a producer on the cumulative review (`require_assignable`), which no author or fixer produces, as it did before by its missing tests decision.
- **GateRound's status names the lane it hands to the owner, once no other seat has an attempt to settle.** Another seat's attempt still to record is the coordinator's reconciliation first, and the reset waits on it. `lane_stop` decides: `exhausted`, or `unreachable` when the strategy is spent and the capability slot cannot reach the continuing original. The `exhausted` step carries `lane = {role, prerequisite, stop}` and `resetAction: request_reset`. It does not for a decision the active route no longer has, since that lane is never dispatched again (`onRoute`, by Assignment's `require_on_route`). Nor does it when no reset could renew the lane alone.
- **The owner-approved reset renews such a lane** (`retry reset-request`, `retry reset-apply`). As for an objective, it requires the accepted `BLOCKED` handoff, reconciled writers, and the owner's approval of the native form in the owner's session. The owner's approval authorizes the reset; the handoff's decision does not.
  - It renews only the lane the review stops on (`reset_lane`), and only under a prerequisite that governs no other lane. Neither an objective's nor a lane's reset renews a prerequisite shared with a review lane before ADR-035. RetryBudget's `reset_scope` decides this, and inspection offers a reset by the same answer (`resetAvailable`, `resetAction`, and the retained verification's `requires: reset_decision`).
  - The request names the lane, and binds the review round and binding instead of a product baseline.
  - For an `unreachable` lane, the request and its reset record carry `capability: unreachable`. Replay then admits the reset without a spent upgrade, but only when the record names a complete contextual lane (`contextual_lane`): no other lane's capability slot is out of reach of a continuing original. Without that record, replay requires the upgrade as before.

## Consequences

- When all remaining work waits on a review at the owner's stop, the ticket can be blocked with the decision. These still hold the ticket:
  - work on that decision or an earlier one;
  - an impediment still to repair and settle;
  - attempts still to settle or reconcile.
- The owner can renew a review lane on the same pin, without the following:
  - terminating the live original reviewer;
  - rewriting history: the reset is appended, and its totals keep the earlier stalls and strategy;
  - changing the lane's prerequisite;
  - setting aside the other lane's accepted verdict.

  After the ticket resumes, Reviewer A continues its original on the renewed budget. Once it approves, admission admits the dispatch it refused, and nothing waits.
- A review prerequisite shared with another lane before ADR-035 cannot be renewed this way: renewing it would renew the other lanes too.
- Admission and the waiting rule ask GateRound's `production_prefix`, verify the decisions before the awaited review with the same `verify_sequence`, and check the same dependency holds. Admission still checks the dispatch itself, for example its round and writer. Where it refuses for such a reason, nothing waits, so the ticket holds rather than stops.
- Inspecting an objective that may wait checks the rounds before each pending review it may wait on, once per inspection.
