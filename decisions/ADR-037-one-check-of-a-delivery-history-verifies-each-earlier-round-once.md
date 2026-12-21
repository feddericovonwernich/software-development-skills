# ADR-037: One check of a delivery history verifies each earlier round once

## Status

Accepted

## Date

2026-12-21

## Context

A review round is checked against the producer history before it (`producers`). For an executable tests gate that history includes every earlier review of the same scope whose tests changed since. The check asks whether each of those reviews was approved (`tests_correction`), so approved tests are never replaced without a recorded correction. Asking is a full `check_round` of that review. That check walks its own producer history and asks the same of the reviews before it.

Nothing was shared between those nested checks, so each earlier review was verified once for every path through the history to it. Each rejected review with changed tests doubled the work. In #180 a tests slice reached round 16 after seven rejected reviews, and `dispatch inspect` ran for over 200 s against the launcher's 60 s deadline. Neither reviewer could start. On a fixture with that shape, two to six rejected reviews made `dispatch prepare` and `dispatch inspect` together check 16, 32, 64, 128 and 256 rounds. Each command's time doubled with them, to 13 s at six.

Options considered:

- **A: Raise the launcher's deadline.** This only moves the failure a few rounds later, as #180 says.
- **B: Record verified approvals and trust them in later commands.** This is fast, but a later command would trust what an earlier one observed. An earlier original corrupted, or a binding changed, between two commands would go unseen.
- **C: Rewrite the history check as one ordered pass.** Each review's approval would be computed once, from the ones before it. It is linear by construction, but `producers`, `check_round` and `tests_correction` would all be rewritten together. It also changes which failure a broken history reports first.
- **D: Keep every check and reuse identical results within one check.** The outermost `producers` or `check_round` creates a `Checked` and passes it to every check nested in it. `Checked` keeps each earlier round's approval, keyed by round and binding. It keeps each verified accepted outcome, keyed by round, assignment, attempt and worktree.

## Decision

**D.**

- The checks and their order are unchanged. The first time a nested check needs an earlier round, it verifies the round exactly as before. A later request in the same check gets the answer that verifying again would compute from the same files.
  - A refused outcome is not kept: asking again verifies it again, and it is refused again.
  - An approval that failed keeps its failure, as verifying again would return.
  - A kept outcome is handed out as a copy, so no caller can change what another sees.
- Nothing outlives the outermost check. Every command starts new checks, so it reads and verifies every original again, and the next operation refuses a change made between commands. An inspection is never authority to reserve a changed packet.
- GateRound's `round_approval` still makes the approval decision ([ADR-011](ADR-011-a-gate-round-has-one-approval.md)). `Checked` (`cli/review.py`) only remembers what the command observed while that decision was asked.
- The `history-checks-share-verification` guard rule refuses a nested history check that does not pass `checked` on.
- `tests/delivery/test_review_depth.py` builds the history #180 reported: architecture, the plan, then seven rejected reviews of a tests slice, each followed by changed tests, up to round 16. It bounds how many rounds each command checks and how long it takes, through both reviewers' launches, their verdicts and the gate check.

## Consequences

- Checks grow linearly with the history. With seven rejected reviews before round 16, `dispatch prepare` and `dispatch inspect` each check 16 rounds in about 2 s on the fixture, and contextual A's `dispatch reserve` checks 32 in about 4 s. Before, each of those commands needed about 256 checks and 27 s. A real delivery with larger retained evidence grows the same way: each further round adds the same work, it no longer doubles it.
- One command can still check a history more than once, in separate checks. `dispatch inspect` checks it for the launch and for review readiness, and contextual A's reservation also asks the review route. Each check verifies an earlier round at most once. Sharing one `Checked` across a command's checks would save more. But every check would then take one from its caller, and a check made after a lock wait must not reuse what was verified before it. It is not needed for the deadline.
- No record format changed. A dispatch prepared before the update still inspects after it. A ticket held at #180's round resumes in place: the same pin, ledger, candidate and unreserved attempts, with no history reset and neither reviewer waived.
- The launcher's deadlines and messages are unchanged. An inspect timeout says that nothing was reserved; a reservation timeout says that the reservation is uncertain.
