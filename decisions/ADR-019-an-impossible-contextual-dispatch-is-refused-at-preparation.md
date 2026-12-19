# ADR-019: An impossible contextual dispatch is refused at preparation

## Status

Accepted

Supersedes in part [ADR-004](ADR-004-one-contextual-review-route.md): its "`dispatch prepare` stays permissive".

## Date

2026-12-17

## Context

#63, item 3 (EP-042). After the coordinator triaged a dispute, the factory prepared round 16, contextual A attempt 2, with the original writer. A's session was settled and healthy. `review resolve` then held the dispatch with "reconcile its host". Nothing was wrong with the host. The resolver admits a continuation of a live A only in a strictly later round, with a distinct assignment. The legal route, round 17 on the same binding with the original A and a fresh B, was found only by reading source.

Three gaps made this possible:
- Under ADR-004, `dispatch prepare` accepted every contextual dispatch. Only the resolver walked the series, so a dispatch no route could ever admit was still created, and each one cost a settlement.
- `admit_contextual` gave one reason, "reconcile its host", for five faults: an invalidated host, an earlier or equal round, a reused assignment, a retry model and a writer that differs from the original. Only the first is a host fault.
- When A was live and the seat needed a new assessment, the objective recommended retiring A or continuing "in a later round", but never said how. Retiring a healthy reviewer throws away its context.

The resolver had no way to say whether a held dispatch could be settled as never launched. The coordinator had to infer it from the files.

## Options

- **Keep prepare permissive, and improve only the resolver's reasons.**
  - Pros: smallest change. Prepare stays fast and needs no series walk.
  - Cons: impossible dispatches are still created, and each costs a settlement and a resolver round trip. The coordinator learns of the mistake only after it has a dispatch to clean up.
- **Run the full resolver, runtime included, at prepare.**
  - Pros: prepare and resolve give the same answer.
  - Cons: prepare is not the admission point (ADR-004). A runtime observation at prepare can be stale by launch, so prepare would refuse dispatches that would be legal by then, for example a fresh writer while A only looks live. Prepare would also observe Herdr.
- **Refuse at prepare only what no route could admit, from ledger facts alone, and keep the resolver as the admission point.**
  - Pros: a dispatch that every runtime observation would refuse is never created. Prepare reads only the ledger and the retained native originals, so its answer cannot go stale through the runtime. The resolver keeps the decisions that depend on the live host.
  - Cons: prepare now walks the contextual series, so preparing a contextual-a dispatch is slower. A series that cannot be walked, such as an unreconciled reservation, now blocks prepare as well as resolve.

## Decision

Refuse at prepare what no route admits. GateRound owns the rule in `delivery/gate/model/series.py`:
- `ledger_facts(previous, names, round_number, assignment)` records what the ledger says about the last contextual assignment: its writer, the writers used, its round and assignment, and whether any route could still continue it. A retired or never-started reviewer can only be replaced.
- `impossible_contextual(facts, target)` returns `{cause, required_action, reason}` for a dispatch that every route would refuse, or nothing:
  - `writer_mismatch` (`replace`): a used writer that is not the original, or the original when it can only be replaced.
  - `round_order` (`open_round`): the original writer in a round no later than its last.
  - `assignment_reused` (`open_round`): the original writer with its last assignment id.
  - `model_mismatch` (`continue`): the original writer on another retry model than the one it was launched with. Since ADR-034 preparation gives a continuation its launch model, and refuses with `model_mismatch` (`withdraw`) a capability reservation that would change it.

  A fresh writer is never refused here, because a replacement may admit it.
- `admit_contextual` holds with the same causes and a `required_action`. `host_invalidated` (`reconcile_host`) is the only cause that asks to reconcile a host.
- `contextual_recommendation` recommends `open_round` when a live, settled A must reassess its own round. It names the next round, the same binding, the original writer, the assignment to avoid and both seats (`contextual-a`, `fresh-b`), and never recommends retiring A.

In `cli/_review_recovery.py`, `_series` splits into:
- `series_facts`, the ledger walk with no runtime observation;
- `_decide`, which observes the host and asks for the route.

`dispatch prepare` calls `admit_preparation`, which walks the series and asks `impossible_contextual`. It refuses with the cause as the violation code. If the series cannot be walked, it refuses with `review_held`.

`review resolve` asks `impossible_contextual` before it observes the runtime. Its holds carry `settlement: {eligible, observed}`. `never_launched_settlement` in the Assignment model decides eligibility. It uses the rule `dispatch settle --never-launched` enforces (`proves_never_launched`), and also requires a closed execution, no launch host and no earlier settlement. A claim is ambiguous, so it is never eligible. `settlement` sits outside the decision's token. `dispatch reserve` reaches the same check under the delivery lock, through `require_launch`.

Scoped out:
- parsing coordinator prose for conflicts;
- projecting the objective into native tools;
- carrying approvals across rounds. Under ADR-011 none exists, so the new round needs both seats.

## Consequences

- Positive: the incident's dispatch is refused at prepare with `round_order`. The objective recommends `open_round`, and following it continues the live A once. `tests/decisions/test_review_route_decision.py` checks that the objective, prepare and the resolver agree. VF-112 and VF-113 (`tests/delivery/test_review_route.py`) cover the same-round request, a duplicate id, a writer mismatch, settlement eligibility, a concurrent reservation and a late publication.
- Positive: a hold names its cause, and only a host invalidation asks to reconcile a host.
- Negative: `dispatch prepare` for contextual-a refuses while the series is unreconciled, for example while an earlier contextual reservation is unsettled or A's execution is open. Before, those dispatches were created and then held. `tests/delivery/test_review.py` changed for this in two places: `test_revoked_unstarted_claim_does_not_create_a_host` and `test_retirement_after_activation_cannot_explain_a_missing_host`.
- Negative: a contextual hold has new fields (`cause`, `required_action`, `settlement`). The factory-trace extension reads only `action`, `name` and `token`, so it needs no change.
