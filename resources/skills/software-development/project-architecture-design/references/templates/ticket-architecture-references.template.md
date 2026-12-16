# Architecture References for <Ticket ID>

Use this section in a ticket when implementation depends on durable technical docs. For a bounded change, include only affected links, decisions/constraints, implementation locations, and blockers. Link to living docs with Obsidian wikilinks under `docs/<project>/`.

## Design References

- Architecture Overview: [[docs/<project>/architecture/overview]]
- Modules: [[docs/<project>/architecture/modules]]
- Flow: [[docs/<project>/architecture/flows#<flow>]]
- Interface Contract: [[docs/<project>/interfaces/<interface>]]
- Diagram: [[docs/<project>/diagrams/<diagram>]]
- ADR: [[docs/<project>/adr/ADR-001-short-title]]

## Implementation Notes

- Must follow:
- Must not violate:
- Implementer inputs/data needed: fields, IDs, payloads, fixtures, config, or migration inputs required for this ticket.
- Behavior-affecting decisions: accepted/proposed ADR links and assumptions implementers must follow.
- Storage/notification adapter stance: selected adapter/persistence/event approach, or explicit implementation blocker.
- Audit/permission expectations: authz, role, trace, retention, or compliance expectations.
- Metrics/observability expectations: telemetry, logs, dashboards, alerts, or explicit "not relevant" rationale.
- Implementation path(s): `<path/to/source>`

## Open Questions / Risks

Classify every item as one of:
- `non-blocking assumption` — safe default implementers may use, with validation path if needed.
- `proposed decision with known risk` — proposed behavior may proceed only with named risk and owner/review path.
- `implementation blocker` — work must not start until resolved.

- Classification: ...
  - Question/risk:
  - Owner/next step:
  - Known risk if proceeding:

## Readiness Check

- [ ] Linked docs exist under `obsidian-vault/docs/<project>/`.
- [ ] Any ADR dependency is accepted or explicitly marked proposed with known risk.
- [ ] Every open architecture or behavior-affecting question is classified above as `non-blocking assumption`, `proposed decision with known risk`, or `implementation blocker`.
- [ ] No implementation blocker or unclassified behavior-affecting question remains. Otherwise mark the handoff not ready and record what must be resolved.
- [ ] Handoff completeness covers fields/data, behavior-affecting decisions, storage/notification stance or blockers, audit/permission expectations, and metrics/observability where relevant.
- Handoff: `ready | not ready`. This is not a formal ticket status.
