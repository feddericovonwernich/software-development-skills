# ADR-021: A dispatch has one completion requirement

## Status

Accepted

## Date

2026-12-17

## Context

#71, EP-044. "What does completing this dispatch require?" had no single answer. Each surface read the dispatch fields for itself:
- `needs_change` decided that implementation work needs a product change unless a `recheck` is bound, and met the recheck with any submitted evidence reference whose digest was not excluded.
- `_checkpoint` decided the same for persistent checkpoints from `dispatch.get('recheck')`, but required fresh execution output retained for the assignment.
- `validate_progress` re-read `implementation(...)` and `needs_change`.
- `publication_inputs` read `implementation(...)` to decide whose deliverables are measured against the write scope.
- `units._kind` and `assignment_brief` decided a recheck from `'recheck' in metadata`, and `check_continuation` from `fields.get('recheck')`.
- `remaining_checks` read the checkpoint fields directly.

The copies agreed only by accident. Two of them disagreed already: a non-persistent recheck, which only dispatches from earlier releases carry, completed with any evidence reference, while a checkpoint recheck needed fresh execution output. A file the worker authored and captured counted as proof that the check ran. #71's later steps add a third kind of work, verifying a retained candidate, and each copy would have needed it.

## Options

- **Keep the per-surface reads and add the new kind to each.**
  - Pros: no move now.
  - Cons: every new kind of work is another set of copies to keep in step, and the weak recheck branch stays.
- **One pure decision in the Assignment model, asked by every surface.**
  - Pros: one place answers what a dispatch requires, with a reason. Preparation can return it, so the coordinator sees the same answer publication applies. The weak branch closes in one place.
  - Cons: a legacy ordinary recheck no longer completes with an evidence reference alone. The worker must retain fresh execution output, as a checkpoint recheck already must.
- **Put the decision in TicketDelivery, beside the objective that binds rechecks.**
  - Pros: the objective already decides when a recheck is bound.
  - Cons: Assignment publishes and validates the outcome, and an aggregate may not ask one later in the dependency order. The facts the answer rests on are all in the dispatch, which Assignment owns.

## Decision

One decision in the Assignment aggregate: `completion_requirement(dispatch)` in `delivery/assignment/model/progress.py` returns `{kind, change, proof, reason}`.

| Dispatch | kind | change | proof |
|---|---|---|---|
| binds `verify_retained` | `verify` | `forbidden` | `observed_check` |
| not implementation work | `other` | `n/a` | `evidence` |
| implementation, with a bound `recheck` | `recheck` | `none_required` | `execution` |
| a persistent checkpoint | `implement` | `substantive` | `execution` |
| other implementation | `implement` | `substantive` | `evidence` |

Every consumer asks it and adds no rule of its own: `needs_change`, `_checkpoint`, `progress_decision`, `validate_progress`, `publication_inputs`, `remaining_checks`, `units._kind` with `assignment_brief`, and `objectives.check_continuation`. `dispatch prepare` returns it as `completion`. `objective` history copies the `verify_retained` and `check` fields of a dispatch, so later steps can project them.

Two answers change:
- **A non-persistent `recheck` requires fresh execution output.** Publication asks the same execution proof a checkpoint asks, less the digests the legacy recheck excluded, and records it as `progress.execution_proof`. A submitted reference alone no longer completes the recheck. Validation reads the recorded output. Originals published before this decision recorded none; they replay under the evidence rule they were published by.
- **`verify` fails closed.** No dispatch binds `verify_retained` yet (#71 EP-045). Until the factory can observe the check that proves a retained candidate (EP-046), publication refuses `COMPLETE` and `PARTIAL` for it with `continuation_required`, and validation refuses a `COMPLETE` original with `invalid_progress`.

## Consequences

- Positive: the question has one owner and one answer, and the coordinator reads it at preparation. Adding the verify kind in EP-045 changes one function and its consumers' branches, not eight copies of the dispatch fields.
- Positive: `tests/decisions/test_progress_decision.py` holds the matrix: each kind of dispatch, its requirement, and the disposition publication records and validation accepts with and without a change and fresh output.
- Negative: a worker on a legacy ordinary recheck that relied on an authored reference must now retain fresh execution output. Only dispatches prepared by earlier releases carry such a recheck.
- Follow-up: #71 EP-045 binds `verify_retained` at preparation, EP-046 the factory-observed check that the `observed_check` proof names.
