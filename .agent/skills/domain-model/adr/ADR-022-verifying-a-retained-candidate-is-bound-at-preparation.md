# ADR-022: Verifying a retained candidate is bound by the objective at preparation

## Status

Accepted

## Date

2026-12-17

## Context

#71 (EP-045, EP-047). On ACS-T-002, slice 02, the candidate slice 01 left already handled the next approved test. The worker was asked in prose to prove that without editing, ran the pinned test, saw it pass and asked for `COMPLETE`. It was recorded `NO_PROGRESS` twice, and the stalls spent the objective's budget. ADR-003 made such a completion refused rather than silently downgraded. ADR-021 gave the dispatch one completion requirement with a `verify` kind that failed closed. ADR-023 made a check count only when the factory observed it run. What was missing is who decides that a verification is legitimate, which candidate it proves, and how that binding survives until acceptance.

The facts the answer rests on belong to different aggregates:
- which approved candidate a slice's tests found already implemented: the staged gate decisions (GateRound);
- whether the objective may spend an assignment on verifying it now: current reviews of the scope, effect holds, earlier attempts and the worktree (TicketDelivery);
- whether a submission proves it: the receipt and the observed worktree (Assignment).

## Options

- **Let the worker or the coordinator's prose select a no-edit completion.**
  - Pros: no new field or command.
  - Cons: this is the incident. A worker-selected status is not authority, and an inspection would be credited like a verification.
- **Infer verification at publication from an unchanged candidate and a passing receipt.**
  - Pros: no preparation change.
  - Cons: any ordinary author could skip its implementation by not editing. Nothing ties the receipt to an approved candidate or to the slice it is supposed to prove.
- **Bind it at preparation: GateRound states the candidate, the objective admits it, the Assignment credits it.**
  - Pros: one decision, asked at preparation, reservation and acceptance; publication checks the observed run against the bound candidate. The worker gets a verify unit that never carries the implementation duty. A failed run is an honest stall that routes back to implementation.
  - Cons: a new flag, a new dispatch field and a new decision. Only the staged-slice origin is supported.

## Decision

Bind at preparation, owned by the objective.

- **GateRound fact.** `retained_candidate(scope, verified)` (`gate/model/retained.py`): the only legal origin is an approved staged `tests/slice-N`, N > 1, whose proof classifies its baseline `existing` on a `revision` equal to the approved `code/slice-(N-1)` revision (an exact commit). Otherwise `no_retained_candidate`, or `contradictory_source` when the tests observed another revision. It returns the revision, the tests and source rounds by path and binding, and the source's writers. `retained_writers(dispatches)` returns the writers of the retained candidates that producer dispatches verified.
- **TicketDelivery decision.** `admit_verification` (`ticket/model/verification.py`) composes that fact with the ticket's facts, in this order: the source's own cause; `stale_source` (the bound source is no longer the current one); `change_requested`; `objective_held` (unknown effects, or the objective must reconcile, settle or escalate); `verification_refuted` (an observed run of the same verification already failed); `candidate_drift` (the worktree differs from the revision, untracked files included, the approved tests and the check report excepted); `reservation_required` (at acceptance, never reserved). `check_verification_request` refuses `--verify-retained` without `--check`, with `--steps`, `--milestones`, `--restart-step` or `--write-scope`, on an objective with checkpoints, and on anything but a code author or fixer (`invalid_verification`).
- **`change_requested`** asks GateRound's `rejection_route` (#63 ADR-017) for the current rejection of the scope's latest review. Only a rejection whose recorded disposition is `disputed_timing` or `disputed_scope` (`disputed`) leaves the candidate standing; an untriaged rejection, or any other disposition, blocks.
- **Request and binding.** `dispatch prepare ... --verify-retained --check FILE` asks the decision after the baseline is pinned, refuses with its cause, and binds `verify_retained`: `{revision, tests, source, candidate}`, where `candidate` is the digest of the candidate the bound check must observe (ADR-023's candidate digest). The write scope is empty, so every product path counts as a change. `cli/_verification.py` gathers the observations.
- **Re-checks.** `dispatch reserve` asks again and refuses with `dispatch_stale` and the cause. Publication checks the receipt: its `candidate_after` must be the bound `candidate`. `handoff accept` of a completed verification asks again, `dispatch_stale` with the cause.
- **Assigned unit.** `units.py` gives a verification the `verify` unit, `writes: []`, and `VERIFY_DUTY`; it never appends `IMPLEMENTATION_DUTY`.
- **Progress.** `completion_requirement` keeps `{verify, forbidden, observed_check}`. Publication: `COMPLETE` needs no product or approved-test change and a fresh receipt of the bound candidate; `PARTIAL` is refused; `NO_PROGRESS` must cite a failed observed run (`failed_run` in `checks.py`), which publication records as `progress.check_receipt` with its cause and attaches; a pass or no run is refused. Validation accepts a `COMPLETE` verification only with a recorded receipt, execution proof and no change.
- **One credit site.** `_credit_check` in `progress.py` credits every dispatch whose completion requirement is `observed_check`: checkpoints, ordinary implementation and rechecks that bind a check, and verifications. `completion_requirement` returns `observed_check` for any implementation dispatch that binds a check. This finishes what ADR-023 left for ordinary dispatches.
- **Failure.** A failed verification settles `stalled` like any `NO_PROGRESS`. `objective_decision` then projects `cause: verification_refuted` with the action `implement`, and `admit_verification` refuses the same verification again.
- **Review.** `cli/review.py`'s producer walk adds `retained_writers` of the scope's implementations to the writers a review must be independent of. No other gate rule changes. ADR-018's `slice_green_findings` already accepts the receipt's retained output as GREEN on a binding whose `revision` equals its `baseline_revision`: the verification's outcome carries it as production evidence, so no change was needed there.

## Consequences

- Positive: the #71 failure class advances without a manufactured diff. VF-119 (`tests/delivery/test_retained_verification.py`) verifies a retained candidate through prepare, reserve, observed run, acceptance, independent review of `code/slice-02` and the cumulative review, spending no stall.
- Positive: nothing else substitutes. An ordinary author with no-edit prose, a reverted edit or a passing check still needs a substantive change; reviewers, verifiers and tests authors cannot verify (VF-120). Missing and stale sources, drift before preparation, launch, proof and acceptance, unreserved verifications and undisputed rejections are refused (VF-121). Edits, `PARTIAL` and uncited stops are refused, and a failed run routes to an ordinary implementation (VF-123). `tests/decisions/test_retained_candidate_decision.py` varies one fact at a time.
- Negative: an ordinary implementation dispatch that binds a check now needs a fresh receipt to complete; ADR-023 only retained them there. Only dispatches prepared by the ADR-023 build carry such a check.
- Negative: preparing, reserving and accepting a verification replays the gate sequence up to the slice's tests and the objective's history once more.
- Limit: the only origin is a staged slice after the first, approved on an exact commit. Whole-ticket and snapshot candidates are `no_retained_candidate`.
- Follow-up: #71 EP-048 projects `verifyRetained` in `objective inspect` from the same `admit_verification`, and documents recovery of histories already recorded as `NO_PROGRESS`.
