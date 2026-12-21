# ADR-037: One check of a delivery history reads and verifies each earlier round once

## Status

Accepted

## Date

2026-12-21

## Context

A review round is checked against the producer history before it (`producers`). For an executable tests gate that history includes every earlier review of the same scope whose tests changed since. The check asks whether each of those reviews was approved (`tests_correction`), so approved tests are never replaced without a recorded correction. Asking is a full `check_round` of that review. That check walks its own producer history and asks the same of the reviews before it.

Nothing was shared between those nested checks, so each earlier review was verified once for every path through the history to it. Each rejected review with changed tests doubled the work. In #180 a tests slice reached round 16 after seven rejected reviews, and `dispatch inspect` ran for over 200 s against the launcher's 60 s deadline. Neither reviewer could start.

On a fixture with that shape, two to six rejected reviews made `dispatch prepare` and `dispatch inspect` together check 16, 32, 64, 128 and 256 rounds. Each command's time doubled with them, to 13 s at six. Contextual A's `dispatch reserve` checks twice as many as inspect.

Options considered:

- **A: Raise the launcher's deadline.** This only moves the failure a few rounds later, as #180 says.
- **B: Record verified approvals and trust them in later commands.** This is fast, but a later command would trust what an earlier one observed. An earlier original corrupted, or a binding changed, between two commands would go unseen.
- **C: Rewrite the history check as one ordered pass.** Each review's approval would be computed once, from the ones before it. It is linear by construction, but `producers`, `check_round` and `tests_correction` would all be rewritten together. It also changes which failure a broken history reports first.
- **D: Keep every check and reuse identical results within one check.** The outermost `producers` or `check_round` creates a `Checked` and passes it to every check nested in it. The `Checked` lives only as long as that outermost check.

## Decision

**D.** `Checked` (`cli/review.py`) keeps, for one check:

- each earlier round's approval, keyed by round, binding and the reports the check observes;
- each verified accepted outcome, keyed by round, assignment, attempt and worktree;
- each earlier round's record, writer ledger and retained inputs, keyed by the round's link;
- each evidence fact, keyed by delivery root, path and digest.

Rules:

- **The checks and their order are unchanged.** The first time a nested check needs a round, it reads and verifies the round exactly as before. A later request in the same check gets the answer that reading or verifying again would compute from the same files.
  - A failure is never kept: asking again computes again, and fails again. A kept approval holds its failure, as deciding again would return.
  - Keys are the values as written, each with its type. Another spelling of a round already read is read and checked as its own, so `writer_ledger` still refuses one that is not canonical. Values Python counts as equal (`true`, `1` and `1.0`) are different keys.
  - A field that a malformed record makes unhashable is never used as a key. The read or check then runs and refuses it, as before.
  - What is kept is handed out as a copy, so no caller can change what another reads. The exception is approvals, which callers only read.
- **Nothing outlives the outermost check.** Every command starts new checks, so it reads and verifies every original again, and the next operation refuses a change made between commands. An inspection is never authority to reserve a changed packet.
- **GateRound's `round_approval` still makes the approval decision** ([ADR-011](ADR-011-a-gate-round-has-one-approval.md)). `Checked` only remembers what the command read and observed while that decision was asked.
- **The `history-checks-share-verification` guard rule** refuses a direct or module-qualified history check, nested in one that receives `checked`, that does not pass it on. A call through a helper that does not receive `checked` is not seen.
- **`tests/delivery/test_review_depth.py` measures the shape #180 reported:** architecture, the plan, then seven rejected reviews of a tests slice, each followed by changed tests, up to round 16.
  - The work two more rejected reviews add must not grow with the history: round checks, round reads and retained-input inspections, counted as calls.
  - Each launch step, from both reviewers' launches through acceptance to the gate check, must check each earlier review at most once in every check it starts, and finish within a quarter of the deadline.
  - An earlier verdict changed between commands must be refused by both inspection and reservation.
  - A malformed history must be refused as on main: another spelling of an earlier round's link (`invalid_brief`), and an unhashable assignment (`invalid_component`).

## Consequences

- **Round checks, round reads and retained-input inspections grow linearly with the history**, counted as calls. Two costs still grow faster, and nothing here bounds them:
  - each check walks the earlier rounds in memory for its replay;
  - verifying a review's retained manifest hashes every original it lists, and later reviews' manifests list more of them.
- **Measured with the profiler on the fixture:**

  | Rejected reviews | Prepare | Inspect | Contextual A's reserve |
  |---|---|---|---|
  | 7 (round 16) | 1.3 s | 1.2 s | 2.7 s |
  | 14 | 2.8 s | 2.5 s | 5.6 s |

  Before, inspect alone needed about 256 round checks and 27 s at seven rejected reviews; the reservation twice that.
- **The fixture's timings do not bound a real delivery.** A real delivery's rounds retain more and larger evidence, so each costs more, and hashing grows with its manifests. The doubling per rejected review is gone. A launcher that still cannot finish preflight in time is #180's remaining recovery question: a supported hold while the route says `continue`.
- **One command can still check a history more than once, in separate checks.** `dispatch inspect` checks it for the launch and for review readiness, and contextual A's reservation also asks the review route. Sharing one `Checked` across a command's checks would save more, but every check would then take one from its caller, and a check made after a lock wait must not reuse what was read before it.
- **No record format changed.** A dispatch prepared before the update still inspects after it. A ticket held at #180's round resumes in place: the same pin, ledger, candidate and unreserved attempts, with no history reset and neither reviewer waived.
- **The launcher's deadlines and messages are unchanged.** An inspect timeout says that nothing was reserved; a reservation timeout says that the reservation is uncertain.
