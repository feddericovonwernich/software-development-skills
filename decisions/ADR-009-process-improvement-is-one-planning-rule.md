# ADR-009: Process improvement is one planning rule

## Status

Accepted

## Date

2026-12-17

## Context

A process-improvement (PI) ticket is a proposal about the factory itself. It is filed with sanitized evidence and runs only when someone asks for it explicitly. Three planning questions about PI were answered differently on different surfaces:

- **Is this ticket PI?**
  - The schedule (`delivery/schedule/model.py`, `eligibility`) said yes when `'-PI-'` appeared anywhere in the identifier, or the queue was `PI` or `process-improvement`.
  - Ticket readiness (`ticket validate`, through `ticket_identity_violations` and `is_process_improvement`) said yes only when the ID matched `KEY-PI-NNN` or the queue was `process-improvement`, and then required the type and queue to agree.
  - So `DEM-T-001` with `queue: PI` was held by the schedule as PI, while readiness ignored the queue and passed its identity. A non-canonical ID such as `D-PI-1` was PI to the schedule alone.
- **Is PI evidence substantive?** Allocation's `require_pi_evidence` refused only `...`. Readiness's `pi_evidence_violations` uses `meaningful`, which also refuses `…`, `<placeholder>` and `[TBD]`. Allocation could therefore file a PI ticket whose evidence readiness then rejected.
- **What is the PI type?** Bootstrap (`bootstrap_types`) required the PI entry to be exactly `{name: Process Improvement, level: ticket}`. Project validation (`validate_project`, asked by every command that loads a project) checked only the name and level, so it accepted a PI entry with extra keys that bootstrap refuses.

## Options

- **Keep the stricter answer on each surface and document the differences.**
  - Pros: no behaviour change.
  - Cons: the schedule and readiness disagree about which tickets need explicit authorization. Allocation keeps filing evidence that readiness rejects, and a hand-edited PI type passes validation but could never have been bootstrapped.
- **Adopt the narrower answers (PI only by ID or `process-improvement`; evidence only free of `...`; PI type checked by name and level).**
  - Pros: fewer tickets and projects are refused.
  - Cons: a ticket queued as `PI` would no longer be held by the schedule, which weakens the explicit-request gate. Allocation would still file evidence that readiness rejects. A PI type carrying extra fields would mean something no surface reads.
- **One rule per question in Planning, asked by every surface, taking the broader trigger and the stricter check.**
  - Pros: the schedule and readiness give one answer, and a queue of `PI` on a non-PI type is refused loudly instead of slipping through readiness. Allocation cannot file what readiness rejects. A project is valid only if bootstrap could have made it.
  - Cons: tickets with `queue: PI` and a non-PI type, PI evidence that contains a bracketed or angle-bracketed placeholder, and projects whose PI entry has extra keys are now refused until corrected. A non-canonical ID that contains `-PI-` is no longer PI to the schedule; readiness refuses such an ID anyway.

## Decision

One rule per question in `planning/model.py`:

- **`is_process_improvement(ticket_type, queue)`** is true when the ticket's type is `PI` or its queue is `PI` or `process-improvement`. The type comes from the canonical ID, through `ticket_type(identifier)` (see [ADR-010](ADR-010-planning-identifiers-are-canonical.md)).
  - Readiness (`ticket_identity_violations`) asks it. When the answer is yes, it still requires the type to be `PI` and the queue to be `process-improvement`, and refuses the ticket without `--allow-pi`. So `queue: PI` on a non-PI type is reported as a disagreement.
  - The schedule asks the same function with the type parsed from the manifest identifier. Schedule ranks above Planning, so it imports Planning's package API.
  - Which readiness template and evidence a ticket is held to still follows its type, as at allocation. A ticket whose type and queue disagree is already refused.
- **PI evidence.** `require_pi_evidence` keeps its other checks (present, string, single line) and judges substance with `meaningful`, the same test `pi_evidence_violations` applies.
- **PI type.** `process_improvement_type(definition)` is true only for exactly `{name: Process Improvement, level: ticket}`. `validate_project` and `bootstrap_types` both use it, and allocation registers PI from the same `PROCESS_IMPROVEMENT` constant.

## Consequences

- Positive: `tests/decisions/test_process_improvement_decision.py` requires one answer from the schedule and readiness for PI and non-PI tickets, including `queue: PI` on a task and a non-canonical `-PI-` ID. It requires allocation to accept PI evidence exactly when readiness accepts the filed note, and project validation and bootstrap to accept the same PI types. The sdlc-orchestrator workflow now names `queue: PI` among the tickets excluded from normal scheduling.
- Negative: notes and projects that relied on the lenient answers are refused until corrected: a non-PI ticket with `queue: PI`, PI evidence with a placeholder-like value such as `[CLI]`, and a PI type entry with extra keys. `tests/delivery/test_schedule_model.py` used the non-canonical `D-PI-1` as its PI fixture. It now uses `DEM-PI-001`, because `D-PI-1` encoded the substring answer this record retires.
