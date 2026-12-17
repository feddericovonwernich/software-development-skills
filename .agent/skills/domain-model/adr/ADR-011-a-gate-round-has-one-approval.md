# ADR-011: A gate round has one approval

## Status

Accepted

## Date

2026-12-17

## Context

The GateRound extraction (#110) left two definitions of "is this round approved":
- `seats_approved` in `delivery/gate/model.py` answered yes when each seat of the round's mode had an `outcome_sha256` and an `APPROVED` verdict. Two consumers asked it through `cli/review.py` `approved_seats`:
  - `gate._test_approval` finds the approval that a test correction renews.
  - `tests_correction` decides whether changing tests replaces an earlier approval, so that a correction must be recorded first.
- `check_round` in `cli/review.py`, behind `gate check`, `verify_sequence` and `affected_decisions`, required more. The reviewers must be distinct and independent of the round's producers. Each latest handoff must be the accepted one (`outcome_sha256` equal to the latest digest), `COMPLETE` and `APPROVED`. The evidence must be retained and the round bound to its binding. `affected_decisions` passed over a round refused with an `UNAPPROVED` code (a missing or rejecting verdict) and refused every other failure.

#63 asked for one approval per gate round. Two definitions can drift: a round whose seats say `APPROVED` but whose check refuses it was an approval to the test correction and not to the gate.

The divergence is latent today. `_test_approval` and `tests_correction` read rounds that `check_round` never saw: the earlier rounds of a gate and scope, before the latest one. The seats in those rounds were admitted under the same facts that `check_round` re-checks, though:
- `dispatch prepare` refuses a reviewer who is not independent (`review_independence`).
- A handoff is accepted only at its digest.
- `current_rounds` validates every accepted handoff before `_test_approval` runs.

None of the histories we built through the CLI reached the divergence. We tried an architecture author reviewing tests, a producer added after the review, and an edited ledger writer. Each was refused earlier, or passed both checks. The rule still has two copies.

## Options

- **Keep both, and document that the seat test is a cheap pre-filter.**
  - Pros: no change, and `_test_approval` stays cheap.
  - Cons: two definitions of one decision is the shape behind #63 and #71. A later change to either check reopens the gap silently.
- **Make the seat test the definition, and have `check_round` report only extra validity.**
  - Pros: one cheap answer.
  - Cons: a round with reviewers who are not independent, or a stale accepted digest, would protect tests from correction and be renewed as an approval. `gate check` refuses that same round.
- **Make the full check the definition, owned by GateRound, and have every surface ask it.**
  - Pros: one answer. An approval that `check_round` would refuse is not an approval anywhere. The reasons stay available to the callers that report them.
  - Cons: `_test_approval` and `tests_correction` now run the full check of each candidate round, including the producer walk, so those paths are slower. A round that is invalid for any reason is now not approved for them, where the seat test ignored it.

## Decision

The full check is the definition. GateRound's `round_approval(check)` in `delivery/gate/model.py` decides it from the observations `check_round` makes. It returns `dict(approved, round, failure, invalid)`:
- `round` is the verified round.
- `failure` is the refusal.
- `invalid` says whether the refusal is more than a missing or rejecting verdict (`UNAPPROVED`).

`seats_approved` is gone. `cli/review.py` `approval(link, binding)` asks the model with `check_round` as the observation. Every caller uses it:
- `gate._test_approval` counts only an approved round. A refused round is passed over, and the walk goes on to an earlier approval of the same bytes.
- `tests_correction` treats an earlier round as approved only when it is.
- `affected_decisions` keeps its behaviour: it passes over a round that is simply not approved and raises the failure of an invalid one.

`check_round` keeps its failures for the callers that need the reason, such as `gate check` and `verify_sequence`.

## Consequences

- Positive: one answer to "is this round approved", with a reason for the callers that report one. `tests/decisions/test_round_approval_decision.py` builds a round whose seats both approve, and has `check_round` observe its contextual reviewer as an author. The round is then not a test approval: the correction renews the earlier, real approval of the same bytes. Before, it picked the refused round and the renewal failed with `review_independence`.
- Negative: the test-correction paths check each candidate round in full, so they are slower on long histories. `check_round` of a later round asks `round_approval` for earlier rounds from inside `tests_correction`. That recursion ends because each check reads only earlier links.
