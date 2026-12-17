# ADR-018: Staged proof is checked once, before and after verdicts

## Status

Accepted

## Date

2026-12-17

## Context

#63 (EP-041), incident step 4: a staged slice tests round bound the whole-ticket `baseline_revision` instead of the slice's exact predecessor `revision`, and bound no `proof`. `round create`, the reviewers' `dispatch prepare` and `review check` accepted it. Both reviewers were spent. Only `gate check` refused it, and only then did the coordinator learn that the binding had never been reviewable. Every missing field was knowable before either review.

The rule had one copy, but only `gate check` asked it. `verify_sequence` checks the target round itself, and the surfaces before the verdicts verify only its predecessors (`verify_predecessors`). The checks were also written to refuse on the first failure, so they could not say which field was wrong or what would fix it:
- `check_proof` for the bound proof;
- `renewed` for the renewal of a superseded approval;
- the tests branch of `verify_sequence`: baseline evidence on the right revision, the exact predecessor or pre-change commit;
- the slice GREEN check of its code branch.

`tests/decisions/test_staged_proof_decision.py` characterized the disagreement on the incident's binding: round create, prepare and reserve, and `review check` pass; `gate check` refuses.

## Options

- **Document the staged proof fields better in the workflow.**
  - Pros: no code change.
  - Cons: a second copy of the rule, in prose, that the CLI does not enforce. The incident's coordinators had the documentation.
- **Add a preflight check of its own at round creation.**
  - Pros: refuses early.
  - Cons: a second implementation of the gate's rule, which drifts from `gate check`. This is the shape behind #63 and #71.
- **Split the gate's checks into findings that GateRound owns, and have every surface ask them.**
  - Pros: one rule. The answer before the verdicts is the answer after them. A finding can name the field and the remedy, so the coordinator knows whether to rebind, observe again or fix.
  - Cons: `dispatch prepare`, `dispatch inspect`, `dispatch reserve` and `review check` now replay the producer history of the round they staff, which makes them slower. Histories that a previous release let reach review are now refused before it.

## Decision

GateRound owns the findings in `delivery/gate/model/preflight.py`:
- `proof_findings`;
- `staged_test_findings`;
- `slice_green_findings`;
- `renewal_findings`.

Each finding is `{code, field, reason, remedy}`. `remedy` is one of:
- `rebind`: a new round can bind existing retained originals. A rebind finding lists them as `candidates`, and it never copies evidence.
- `new_proof`: the observation does not exist yet.
- `fix`: the artifact needs a correction by a fixer.
- `order`: the decision is out of dependency order.

`check_proof`, `renewed` and `verify_sequence` are wrappers. They refuse with the first finding's message, so their answers did not change (first commit, behaviour-preserving).

`review_preflight(current, renewals, predecessor, commit) -> {ready, findings}` composes them for one review round:
- the renewal of each approval it supersedes;
- for a tests decision, its baseline proof at its exact starting revision;
- for a slice code decision, its GREEN proof citing the current implementation.

Seats, verdicts and a tests decision's candidate GREEN are not asked: they come later. A superseded round is not asked to renew itself.

`check_review_ready` refuses with `Failure('review_preflight', message, {'findings': [...]})`. The kernel's `Failure` gained optional `details`, which `factory` merges into the violation beside `code` and `message`. Existing violations keep exactly `{code, message}`.

These surfaces ask it, through `cli/gate.py` `require_review_ready`:
- `round create` for a review round;
- reviewer `dispatch prepare`, and `dispatch inspect` and `reserve`, under the lock;
- `review check`;
- `gate check`, before it verifies the sequence.

A revision Git cannot resolve is an observation, not a failure, here: it becomes a finding.

Out of scope, as in #63:
- the exact-commit check of code, final and documentation decisions stays in `gate check` alone. Fixtures and real histories create those review rounds before the commit is resolvable.
- parsing coordinator prose, and projecting the preflight into native tools.

## Consequences

- Positive: on the incident's binding, round create refuses with `proof_missing` on `proof` and `baseline_commit` on `revision`, both `rebind`, and registers nothing. A binding that a renewal does not cover gets the same findings from every surface. Both are in `tests/decisions/test_staged_proof_decision.py`. VF-114 and VF-115 (`tests/delivery/test_review_preflight.py`) cover each staged field, the controls, and a metadata-only rebind.
- Negative: the tests that encoded the old order, a binding reviewed and then refused by `gate check`, now expect `review_preflight` at round creation. They are listed in the PR. A round the previous release created on such a binding is still refused at `gate check`. Now its remaining dispatches are refused too, and so is `review check`. Settle them and open a new round.
- Negative: preparing and reserving a reviewer replays the round's producer history once more.
