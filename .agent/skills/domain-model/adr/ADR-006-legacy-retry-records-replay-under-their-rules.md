# ADR-006: Legacy retry records replay under their own rules

## Status

Accepted

## Date

2026-12-16

## Context

The ledger has two stall counts:
- **The round count**, which only a reset clears. The projection that tells the coordinator what to do uses it.
- **The consecutive count**, which a resolved attempt clears. It decides whether a record is valid while `retry._state` replays a ledger.

The characterization in #81 appended a stall without `objective_history` to a legacy ledger whose budget was halted. The replay accepted it, while the projection reported the budget halted.

Releases before objective history reset the stall budget after each repair. Their records carry no `objective_history`, and `_state` replays them under those rules (`legacy`). Every record that the current `retry record` and resets write carries `objective_history: true`. That record is judged on the whole history and refused with `retry_halted`, as the projection says.

## Options

- **Re-judge every record under the current rules.**
  - Pros: one counting rule.
  - Cons: ledgers that older releases wrote validly would fail replay (`retry_halted`, `upgrade_not_allowed`). Installations with old deliveries could no longer inspect or settle them.
- **Use the legacy count for the projection of legacy ledgers too.**
  - Pros: replay and projection would count alike for old records.
  - Cons: an old ledger would get a fresh budget after every repair for new work too, which is what objective history was introduced to stop.
- **Keep replaying historical records under their own rules, and judge every new record and decision on the whole history.**
  - Pros: old history stays valid, and new decisions use one rule.
  - Cons: `_state` keeps a legacy branch.

## Decision

Keep the current behaviour. It is the third option. No surface disagrees for a record the current CLI can write. The characterization now uses the record `retry record` writes, and keeps the historical replay as its own documented case.

## Consequences

- Positive: no change for stored ledgers.
- Follow-up: when RetryBudget gets its `records.py`, the legacy translation belongs there. It translates old records once at the repository edge, so the model keeps one counting rule.
