# ADR-012: Verifying a gate sequence and producing in it ask different questions

## Status

Accepted

## Date

2026-12-17

## Context

The GateRound extraction (#110) left two answers to "does a held retry block the gate sequence?":
- `current_rounds` in `cli/gate.py` refuses, when it is not producing, on any held retry or retry ledger violation, `retry_unknown` included (`check_retries_settled`). `gate check`, closure and route renewals (`affected_decisions`, `completed_renewals`) verify sequences this way.
- `_check_dependencies` tolerates `retry_unknown`. It blocks only a lane that depends on a held prerequisite, through `held_prerequisites`. Dispatch preparation and reservation, round creation and `review check` produce this way, through `verify_predecessors` or `verify` with `producing=True`.

With one ledger in which `compile`'s retry has an unknown outcome, a `docs` lane may be prepared, but `gate check` on the same ticket refuses.

The extraction also left two small inconsistencies:
- (b) `cli/_review_recovery.py` started a first contextual review by two routes, now `first_route(registered=…)`, with different shapes. The route for the next dispatch (`next_route`, used by `objective inspect`) carried `writer='fresh'` and `used_writers=[]`. The decision for a registered dispatch (`review resolve`) carried neither.
- (c) `check_active_path` replaced two spellings of the route check: `active['checklist'] != (mode == 'checklist')` and `bool(...)`. They were equivalent only because `validate_history` forces the route's `checklist` flag to a boolean.

## Options

- **Make both refuse on any hold, as verifying does.**
  - Pros: one rule. Nothing is produced while any retry is unsettled.
  - Cons: an unknown retry on one prerequisite would stall every lane of the ticket, including independent ones. Reconciling it may need the owner, so unrelated work would wait for no reason.
- **Make both tolerate unrelated holds, as producing does.**
  - Pros: one rule, and independent lanes proceed.
  - Cons: `gate check` would approve a gate over a history with an unreconciled retry. Closure and renewals would rest on a ledger whose outcome is unknown.
- **Keep both answers, as two named questions with one owner each.**
  - Pros: each surface asks the question it means. Verifying asks "is this history settled?", and any hold or unknown is unsettled. Producing asks "may this lane proceed?", and only its own dependencies matter.
  - Cons: two functions over the same ledger, which a later reader may mistake for drift. The docstrings and the decision test say why they differ.

For (b), the alternative was to drop `writer` and `used_writers` from the unregistered route. The objective's recommendation needs them (`excludeWriters`), so one shape must include them.

## Decision

Keep both answers, each named after its question in `delivery/gate/model.py`:
- `check_history_settled(states, violations)` answers "is this history settled?" for verifying. It replaces `check_retries_settled`, unchanged.
- `check_lane_may_proceed(states, violations, dependencies, slot=None)` answers "may this lane proceed?" for producing. It uses `held_prerequisites`. `dependencies()` yields the prerequisites of the rounds the lane depends on. It is read only while a prerequisite is held, as `_check_dependencies` did. `_check_dependencies` now gathers those rounds and asks it.

(b) The first contextual route has one shape. `first_route()` returns `action='start'`, `writer='fresh'`, `used_writers=[]` and its reason, for a registered dispatch as for the next one. The `registered` parameter is gone. The factory-trace extension reads only `action`, `name` and `token` from a `start` decision, so it needs no change.

(c) `check_active_path` compares `bool(active['checklist'])`, so it no longer depends on `validate_history` having forced a boolean.

## Consequences

- Positive: `tests/decisions/test_gate_sequence_decision.py` answers one ledger both ways. It is unsettled for verifying. It does not hold an unrelated lane. It holds a dependent lane, and the lane of the unknown retry itself.
- Positive: `review resolve` and `objective inspect` return the same first-route fields. The review fixture asserts them on a real resolve.
- Negative: a `start` decision from `review resolve` now carries two more fields, so its `token` (a digest of the decision) differs from the one the previous release computed. A token taken from `review resolve` before an upgrade and presented to `dispatch reserve` after it is refused; resolving again gives the current one. Stored launch claims keep their tokens: those are read back, not recomputed.
