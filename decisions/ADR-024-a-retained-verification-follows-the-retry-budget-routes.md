# ADR-024: A retained verification follows the retry budget's existing routes

## Status

Accepted

## Date

2026-12-17

## Context

#71, EP-048. ADR-022 binds the verification of a retained candidate at preparation. Two questions were left to answer before a stalled history could recover through documented commands:
- *May this objective verify now, and what must come first?* The coordinator could only find out by preparing and reading the refusal. On a halted budget preparation refuses with `retry_halted`; on an exhausted one with `objective_held`. Neither says that a verification is the route.
- *May the ticket be blocked while a verification is admissible?* `check_blockable` answered from the objective's actions alone. An objective whose ordinary attempts stalled offers `repair`, `ask` and the capability reservations; nothing said that the behavior was already there.

The incident's histories hold `NO_PROGRESS` outcomes recorded by builds before #71 for work that was already done. Nothing in those originals distinguishes them from a genuine stall.

## Options

- **Detect the historical false `NO_PROGRESS` and reclassify or refund it.**
  - Pros: the budget would show what the work deserved.
  - Cons: it rewrites the meaning of accepted originals, and no recorded fact tells a false stall from a genuine one: any detector would be a guess.
- **Recover exactly as a genuine stall recovers, through the routes the retry budget already has, and project the route.**
  - Pros: no new authority, no counter reset, no edit of an original. One admission answers preparation, the projection and blocking.
  - Cons: a stall spent on the incident stays spent; an exhausted history needs the owner's reset decision.
- **Also offer the capability reservation as a route when the round's strategy is spent.**
  - Pros: one more way to reach a verification without exhausting the budget.
  - Cons: an upgrade binds a model for a run whose outcome is decided by the bound check, not by capability. It adds a third route the plan did not authorize.

## Decision

The second option. TicketDelivery's `verification_route` (`delivery/ticket/model/verification.py`) asks the same `admit_verification` as preparation, with the facts of no dispatch yet, and composes RetryBudget's state:

| Budget | `eligible` | `requires` |
|---|---|---|
| not halted, or a reservation is pending | as admitted | `null` |
| halted, the round's strategy unused | as admitted | `strategy` |
| halted, the strategy spent, not exhausted | `false`, `objective_held` | `null` |
| exhausted, otherwise admissible | `false`, `objective_held` | `reset_decision` |

`objective inspect` returns it per objective as `verifyRetained` (null for an objective that cannot request a verification). `check_blockable` asks it through the objective rows: an eligible verification replaces the objective's row with one that never permits blocking and names the route (`verify_retained`, or `strategy, verify_retained`), with its command. An exhausted objective blocks on the owner's decision as before. Nothing detects a historical false `NO_PROGRESS`.

## Consequences

- Positive: an earlier false `NO_PROGRESS` recovers through documented commands, on the same pin, with one new fresh verification and no change to counters or originals (VF-125).
- Positive: preparation, the projection and blocking cannot disagree: they ask one admission. `tests/decisions/test_retained_candidate_decision.py` holds the budget matrix and the blocking rows.
- Negative: a round whose strategy is spent must exhaust, or the owner must renew it, before a verification; the projection says so instead of offering the capability reservation.
- Negative: `objective inspect` verifies the approved rounds of each staged code objective once more to answer it.
