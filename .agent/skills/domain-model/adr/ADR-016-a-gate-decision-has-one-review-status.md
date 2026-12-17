# ADR-016: A gate decision has one review status

## Status

Accepted

## Date

2026-12-17

## Context

#63 (EP-039), incident steps 1 and 2. Every fact about a pending review existed, but no surface put them together:
- `review check` and `gate check` said whether the round was approved, and why not.
- `objective inspect` listed only the contextual seats under `reviewRecovery`, and its `objectives` covered producer prerequisites.
- `retry inspect` reported one prerequisite's budget, without saying which dispatches it governs.
- The reviewer packet ended with one generic footer for every gate.

Two coordinators read the exhausted fixer budget `slice-01-test-correction` as a block on review. The reviewers were dispatched under `slice-01-review`, which had no stalls. The generic footer asked a tests reviewer to check candidate results, which belong to the code gate. The replacement A took an earlier capture path of the designated test for a missing test, although the bytes were bound as `technical_artifact`.

Each of these is part of one question: what does this gate decision's review still need, and who acts next?

## Options

- **Document how to combine the surfaces in the workflow.**
  - Pros: no code change.
  - Cons: the workflow restates the algorithm, which drifts from the code. The incident's coordinators had the documentation and still read the wrong budget.
- **Add a review recovery engine in `cli/`, beside `reviewRecovery`.**
  - Pros: one place to read.
  - Cons: a second owner of review routing. The contextual route (ADR-004, ADR-019), the approval (ADR-011) and the preflight (ADR-018) would each be asked by a CLI module that also decides. This is the shape behind #63 and #71.
- **GateRound owns one review status, composed from the decisions it already owns, and the CLI only gathers its facts.**
  - Pros: one answer per decision, with the next action, its actor and whether it permits blocking. The existing owners keep their rules: the status asks them and adds only the order in which their answers apply.
  - Cons: `objective inspect` now checks the approval and the preflight of each latest review round, so it is slower. A decision whose facts cannot be gathered reports `reconcile` instead of hiding the others.

## Decision

GateRound owns the status in `delivery/gate/model/status.py`:
- `review_obligations(gate, scope, staged, checklist)` says what a reviewer decides now and what belongs to a later decision. A tests decision decides the tests and their baseline proof at the exact starting revision. Candidate GREEN and integration are the code gate's.
- `review_status(facts)` decides `next = {action, actor, canBlock, reason, command}` for one decision whose latest round is not approved, in this order:
  1. an unknown external effect (`hold`, which permits blocking, ADR-005);
  2. an ambiguous attempt under the review prerequisite (`reconcile`);
  3. a rejecting verdict: its route (`triage` until ADR-017 records a disposition);
  4. the staged proof preflight (ADR-018): its remedy, for example `rebind`;
  5. the contextual route (ADR-019): `prepare`, `open_round`, a hold or `request_decision`;
  6. a missing seat (`prepare`), a prepared one (`launch`), a submitted one (`accept`) or an active one (`await`).

  An action that dispatches another reviewer becomes `exhausted` (the owner, can block) or `retry` (the coordinator) when the review prerequisite's budget is exhausted or halted.

The authoritative review prerequisite is the one the decision's latest reviewer was dispatched under. A producer's budget never decides a review.

`cli/_review_status.py` gathers the facts:
- the reviewer seats and their accepted verdicts;
- `round_approval`, through `review.approval`;
- `review_preflight`, through `gate.review_readiness`, which asks the same predecessors as `verify_predecessors`;
- the review prerequisite's retry state;
- the contextual route, through `objective.review_routes`;
- the unknown-effect holds.

`objective inspect` gains `reviews`, one entry per (gate, scope) whose latest round is a review round and is not approved. `reviewRecovery` stays, as the subset of their contextual routes.

The reviewer packet ends with a `## Review obligations` section built from `review_obligations`, before the publication instructions. `dispatch prepare` records `artifact_roles` beside `evidence_roles`. It labels the designated technical artifact by its role and digest, never by the path or round that captured it. The review source of that artifact shows the label. A historical dispatch without `artifact_roles` shows what it showed before.

Not decided here:
- the disposition of a rejecting verdict (ADR-017);
- whether a ticket may be blocked: `check_blockable` asks the statuses from ADR-017 on.

## Consequences

- Positive: `tests/decisions/test_review_status_decision.py` checks one status per pending decision, `reviewRecovery` derived from it, the reviewers' prerequisite as the budget, the tests obligations and the artifact label.
- Positive: the coordinator reads one entry per decision. Its `command` names the CLI call, with placeholders for the judgments that stay with the coordinator, such as the writer.
- Negative: `objective inspect` checks the approval and the preflight of each pending review round, which replays its producer history.
- Negative: reviewer dispatch bodies changed. The generic sentence "Check the actual failure and candidate results separately" is gone; the obligations say which results this decision weighs.
