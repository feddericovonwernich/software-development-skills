# ADR-035: A capability reservation starts a fresh session

## Status

Accepted

Amends [ADR-034](ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md): replaces its first known limit. Keeps [ADR-019](ADR-019-an-impossible-contextual-dispatch-is-refused-at-preparation.md)'s rule that a continuation carries no retry model, and applies it to a reviewer launched on one.

## Date

2026-12-18

## Context

A retry budget gives a stalled lane one capability reservation per round: an upgrade, or a retention of its harness's target. Since ADR-034 it names the seat it reserves, and its model reaches only that seat's dispatches, the reserved attempt and the later ones while the budget keeps it.

A contextual Reviewer A is different from every other lane. Its next assignment can continue its live session (ADR-027), and a session keeps the model it was started with. That raised two problems:

- A reservation for Reviewer A's seat gave the next contextual dispatch a model the live original could not run. The continuation was refused, and a fresh writer was held while the original could continue, so the reservation was stranded (ADR-034, known limits).
- A reviewer started as a fresh session on a retained model was refused when it continued later: the budget gave the continuation that model, and ADR-019 refuses a continuation with any retry model.

During the review of #170, a series of fixes let a continuation carry the model it was launched with, withdraw a reservation, and follow the reservation in the review status. Each round of review found new interactions between them (#171).

Two facts make a smaller rule enough:

- A contextual reviewer continues only after an accepted verdict. The ledger walk holds the series until the original's last assignment is accepted or retired (`_review_recovery.series_facts`), and a retired original is replaced, never continued (`contextual_route`).
- A rejected review is not a stall (ADR-017), so a stalled Reviewer A attempt has no accepted verdict. Its original is retired, and the route replaces it with a fresh writer.

Options considered:

- **A: Bind a continuation to its launch model.** The ledger records the model each session was started with, and a reservation that would change it is withdrawn. This is the work above; it needs the model carried through preparation, launch, submission and resume, a new disposition, and status that follows the reservation.
- **B: A capability reservation always starts a fresh session.** A continuation never takes a retry model, and a reservation names only a lane that stalled.

## Decision

**B.**

- A continuation keeps its live session and the model that session runs, so it takes no retry model, whatever the budget retains for its seat. A dispatch continues a session exactly when its writer already wrote a started assignment of its series, because a writer is fresh only once (`check_fresh_writer`). The ledger decides it the same way at preparation, inspection and reservation, review submission and resume after an interruption (`cli/_review_recovery.continues`, `dispatch_slot(continuation=...)`).
- A capability reservation cannot be spent on a continuation. Preparing one for the reserved attempt is refused with `model_mismatch` before anything is recorded (`cli/retry._check_continuation`).
- `retry record --disposition upgraded|retained` names the seat of an attempt that stalled in the budget's current round, whose lane has not delivered an accepted outcome since in that gate and scope (`delivery/retry` `check_reserved_seat`). For Reviewer A's seat this means its original stalled and was retired, so a fresh writer takes the reserved model. A ledger with no registered stall, such as one from an unstructured run, is not checked, as `check_registered` already allows.
- A continuation dispatch prepared with a model, by a release before this one, is held at resolution by the series (ADR-019: `model_mismatch`, `continue`).
- No `withdrawn` disposition is added: a reservation that would be stranded is refused when it is recorded.

## Consequences

- A reservation for a seat that did not stall is refused with the seats that did, before anything is recorded. Orchestrators already reserve the stalled lane's seat (`dispatch inspect` reports it).
- A reviewer started on a retained or upgraded model continues on it, and its continuation names no model, so its settlement does not report one.
- `objective inspect` still does not know which seat a pending reservation is bound to (ADR-034, second known limit).
- After a reset, a continuation's slot is decided by the same ledger rule. The tests reach that path only through `dispatch_slot` and preparation; the CLI calls at inspection, submission and resume share the rule but are not each exercised after a reset.
