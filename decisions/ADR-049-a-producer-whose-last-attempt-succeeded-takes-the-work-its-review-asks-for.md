# ADR-049: A producer whose last attempt succeeded takes the work its review asks for

## Status

Accepted

Extends [ADR-041](ADR-041-a-review-lane-whose-strategy-worked-takes-its-next-review-as-verified-progress.md) to authors and fixers, and closes the first dead end that [ADR-048](ADR-048-the-owner-can-renew-any-exhausted-producer-objective.md) left open.

## Date

2026-12-24

## Context

On a tests decision, one worker wrote the tests and another proved them against the old product. The proof stalled twice. Its strategy then worked, a review asked for a correction of the tests, and the corrected tests needed a new proof. The coordinator spent the capability reservation on it, although nothing had stalled. That proof was accepted too. The next review asked for one more correction, which the writer made.

GateRound accepts corrected tests only with a fresh proof, so the same prerequisite needed one more dispatch. `dispatch prepare` refused it (`retry_halted`). `objective inspect` answered `review`, which could not open without the proof, and offered no reset. Nobody could act.

ADR-048 describes the same hold for a worker whose own work the review rejects. In both, the round's reservations were spent and had worked, and a review then made more work necessary. ADR-041 already answers this for a reviewer.

Options considered:

- **A: Count only the stalls since the last success.** Each success would renew the whole budget. ADR-006 and ADR-041 refused that.
- **B: Offer the owner's reset for every completed attempt on an exhausted budget.** It is safe, but the owner would have to decide each time on work that the worker has just shown it can do.
- **C: Prove the tests under another prerequisite.** It needs no change, but a new name is a new budget, which is a way around two real stalls.
- **D: Admit the producer after any rejection.** A proof worker could be sent to prove tests that nobody changed.
- **E: Let the success admit one dispatch, when a review asked for a change and the records show that this worker's work is affected.** Where the records do not show it, offer the owner's reset.

## Decision

**E.** Three owners each answer one question, and `dispatch prepare`, `dispatch reserve`, `objective inspect` and `retry inspect` ask the same answer (`cli/_rework.required_again`).

- **GateRound: does the review ask for a change?** `corrections` names the verdicts disposed `artifact_defect`, and a `REQUEST_CHANGES` that nobody disposed of yet. A dispute, an incomplete binding, a missing publication, a hold, or a repeated dispute that waits for the owner asks for none. The repair of a rejected checkpoint plan now asks this too. Before, it read any `REQUEST_CHANGES`, also a disputed one, and no `BLOCKED`.
- **TicketDelivery: is this attempt's work affected?** The attempt is the objective's latest, completed and accepted, without checkpoints, and the decision's latest review bound it. The decision is on the active route and no effect is unknown. For the checkout paths that the review bound as its deliverable, with the bytes it bound (a patch is applied, in a temporary folder, to the revision GateRound says the work starts from: `predecessor_field`), one of these holds:
  - *`corrected`*: the path now differs from what the review bound, and holds what a later completed attempt of the decision recorded. A proof of the old content is stale.
  - *`authored`*: the attempt wrote what the review bound. It recorded those bytes and did not begin with them, and no other worker of the decision can explain them.
- **RetryBudget: does the success admit the dispatch?** `review_resolution`, unchanged: the budget is halted and holds no attempt, and its latest settlement resolved this attempt, which the halted budget itself had admitted. The preparation names that resolution, as a review lane's does, and takes an identity that no round registered. Only an author or a fixer can take it: a verifier is no attempt of the objective.

The objective then answers `repair` with `resolvedProgress`. Nothing is renewed: the stalls and both reservations stay spent. One success admits one dispatch, whose settlement replaces it. After a stall the objective is `exhausted`, and the owner's reset is next.

The answer is asked again when an interrupted preparation is replayed and when the dispatch is reserved. If the correction was taken back, the launch is refused (`dispatch_stale`).

**Where nothing admits it, the owner can.** A completed attempt on an exhausted budget reports `resetAvailable` once the decision has producer work after that attempt. It still answers `review` and gives no `resetAction`, because another worker's proof can make the reset unnecessary.

**An attempt that never ran no longer hides an exhausted budget.** `exhaustion_demonstrated` required an original for every stall and reservation. A reservation retired before its launch has none, so the objective answered `reconcile` with nothing to reconcile. It is now accepted when the factory's records show that it never launched, the two stalls that halted the round are real, and another attempt after the halt did run.

## Consequences

- A ticket that an earlier build holds this way continues after the update. Every fact is read from records that build already wrote.
- The fresh proof, both independent verdicts and every gate decide as before.
- The offered work does not keep a ticket from blocking, as `review` did not. The same correction can be another worker's, or can wait on a decision that is itself being corrected.
- The records show that a file changed, not who changed it. Where two workers overlapped, or one was interrupted, no author is shown and the work goes to the owner's reset. This can cost the owner a form for work that was plainly one worker's.
- A bound patch that does not apply to that revision shows no bytes, so nothing is admitted and the owner's reset remains.
- A correction that only adds a file is recognized when its writer hands in a patch of every file the review bound together with the new one, and the new file is beside one of them with the same suffix. The factory cannot tell a test from a helper there. It does not need to: GateRound identifies the tests by that patch and refuses the earlier proof for it. Any other added file leads to the owner's reset, and a file that was already there never counts.
- A checkpoint plan whose rejection was disputed is no longer reopened on that rejection. After a repeated dispute the owner adjudicates, and their answer is bound in a new review round, as for every other decision.
- A round whose two reservations were both retired before launch still demonstrates nothing and answers `reconcile`, as before. Accepting it would let a coordinator reach the owner's stop without trying either.
- ADR-048's second and third dead ends have other causes, a budget shared by two decisions and a renewed decision whose latest round is a producer round. They remain.
