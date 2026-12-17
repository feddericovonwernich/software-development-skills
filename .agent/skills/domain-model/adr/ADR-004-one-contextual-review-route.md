# ADR-004: The contextual review route is decided once

## Status

Accepted

Amended by ADR-019 (prepare refuses dispatches impossible under every route)

## Date

2026-12-16

## Context

`tests/decisions/test_review_route_decision.py` characterized #63's routing incident. The contextual reviewer was retired without a verdict, and fresh-b approved.
- `objective inspect` recommended preparing contextual-a "on this round, attempt 2", and added that no other decision was needed.
- `dispatch prepare` accepted that dispatch with the original writer.
- `review resolve` then held it: the dispatch had to be settled as never launched and replaced with a fresh contextual writer.

When the original reviewer is idle and live instead, the resolver admits only a continuation in a strictly later round. The same recommendation could not be followed at all. The objective computed its recommendation from the round's seats alone. Only the resolver walked the series and observed the original host. #62 had unified these recovery decisions in text, but nothing owned the rule.

## Options

- **Rewrite the recommendation's text to describe every case.**
  - Pros: small.
  - Cons: a second copy of the rule, which is how #62 drifted.
- **Have `dispatch prepare` refuse contextual dispatches the route does not admit.**
  - Pros: an impossible dispatch would never exist.
  - Cons: prepare would need the full series walk and the runtime observation. Prepare is also not the admission point: nothing launches until `review resolve` admits the dispatch, and a refused one is settled as never launched.
- **Decide the route once in GateRound and have both surfaces ask it.**
  - Pros: the recommendation names exactly the writer, round and action the resolver will admit.
  - Cons: inspecting objectives now walks the contextual series and observes the runtime, which makes `objective inspect` slower.

## Decision

Decide the route once. `contextual_route` in `delivery/gate/model.py` decides it, and `admit_contextual` checks a dispatch against it (moved there in #87). `next_route` runs the resolver's ledger walk for the next assignment before any dispatch exists, and the objective turns its answer into the recommendation:
- **Replacement:** prepare on this round with a fresh writer, listing the writers to avoid (`excludeWriters`).
- **Continuation:** prepare with the original writer (`writer`), if this round is later than the previous assignment's round. Otherwise hold, and say to retire the original or continue in a later round.
- **Wait, hold or an inactivity decision:** passed through unchanged.

`dispatch prepare` stays permissive, and `review resolve` remains the admission point.

## Consequences

- Positive: following the recommendation never produces a dispatch that the resolver holds.
- Negative: a dispatch prepared against the recommendation is still created and then held, and costs a settlement.
- Follow-up: #63's other items, such as validating staged proof before review, are separate decisions.
