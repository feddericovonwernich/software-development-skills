# ADR-005: An unknown-effect hold is a safe stop

## Status

Accepted

## Date

2026-12-16

## Context

`tests/decisions/test_blockability_decision.py` characterized one state. An attempt had ended with `NO_PROGRESS`, then an unknown-effect hold was recorded: an external effect may have happened unobserved.
- The objective projection said `actions: ['reconcile']` and `canBlock: false`.
- `require_blockable` allowed the ticket to be blocked without `--decision`. It is the check behind `assignment block-ticket`, the Blocked transition and blocked artifacts.

The projection also disagreed with itself. The same uncertainty reported as an `uncertain_effects` impediment is a safe stop (`canBlock: true`), but recorded as a hold it was not. The existing fixture `block_for_unconfirmed_replay` relies on blocking after such a hold.

## Options

- **Refuse blocking until the effect is reconciled.**
  - Pros: no ticket stops with an open hold.
  - Cons: reconciling may need the owner or an outside system. The ticket would have no legal stop while every participant waits on another, and the decision-ownership review rejects exactly that state.
- **Allow blocking, but only with an explicit `--decision`.**
  - Pros: a recorded reason.
  - Cons: the hold already records the effect and its reason. An `uncertain_effects` impediment needs no separate decision either, so the two forms of the same stop would still differ.
- **Treat an unknown-effect hold as a safe stop everywhere.**
  - Pros: the projection, the block check and the impediment rule agree. The coordinator is told to reconcile and may stop meanwhile.
  - Cons: a ticket can be parked with an unreconciled hold, so the hold must be reconciled before work resumes. That is what the hold already enforces.

## Decision

An unknown-effect hold is a safe stop. `effects_unknown` in the TicketDelivery aggregate (`delivery/ticket/model/holds.py`) decides it, and both surfaces ask it:
- The objective projection keeps `actions: ['reconcile']` and reports `canBlock: true`.
- `require_blockable` allows the block without `--decision`.

An ambiguity in the retry ledger is not a recorded hold. A pending attempt or an unknown retry still says `reconcile` and `canBlock: false`.

## Consequences

- Positive: the coordinator's projection matches what the CLI permits, and the two forms of uncertain effects agree.
- Negative: none for the stored history. `canBlock` is computed, not recorded.
