---
entity: ticket
version: 1.4
status: Draft
type: Feature
tags: [tickets-system, ticket]
projectKey:
epic:
created:
---

Ticket ID: <projectKey>-<typeCode>-<paddedNumber>
Title:
Work Type: Feature | Bug | Enhancement | Tech Debt
Traceability Mode: Epic-Linked | Standalone
Owner:

Project Note: [[...]]
Source intake: [[...]]
Ticket Note Links (optional):
- [[...]]

Traceability:
- epic: (YAML frontmatter, canonical parent epic ID; required if Epic-Linked, blank if Standalone)
- Parent Epic Note: [[...]] (required if Epic-Linked)
- Contribution to Epic Outcome: (required if Epic-Linked)
- Standalone Rationale: (required if Standalone)
- Standalone Local Success Criterion: (required if Standalone)

User Story:
As a [ACTOR], I want [WHAT THE SYSTEM DOES], so that [OUTCOME].

Constraints/Assumptions:
- ...
- ...

Scope and ownership:
- Role: Delivery | Integration checklist
- Outcome and implementation ownership:
- Excludes / other owners:
- Dependencies: capability and required evidence or integrated revision; or none
- Verification: observable evidence; distinguish controlled from real integration proof


Acceptance Criteria (Gherkin):
Feature: [Feature name]

Scenario: [Happy path]
  Given ...
  When ...
  Then ...

Scenario: [Edge case / failure / constraint]
  Given ...
  When ...
  Then ...

Scenario: [Non-functional expectation] (optional)
  Given ...
  When ...
  Then ...

Notes (optional):
- UX/API/docs references
- Rollout details
- Blocker details when status is `Blocked`

## Architecture References (optional)
Filled after the architecture pass when ticket editing is in scope. Link to living docs with Obsidian wikilinks under `docs/<project>/`; do not duplicate architecture documentation inside the ticket.
- [[docs/<project>/architecture/overview]]
- [[docs/<project>/adr/ADR-001-short-title]]

## Implementation Handoff (optional)
Fill after the architecture pass when ticket editing is in scope. If implementation is blocked, record the blocker and leave the handoff not ready. Summarize only ticket-specific guidance and link to canonical `docs/<project>/` living docs for details.
- Architecture decision/reference: [[...]]
- Implementer inputs/data needed: fields, IDs, payloads, fixtures, config, or migration inputs required for this ticket.
- Behavior-affecting decisions: accepted/proposed decision links and any assumptions implementers must follow.
- Storage/notification adapter stance: selected adapter/persistence/event approach, or explicit implementation blocker if not decided.
- Audit/permission expectations: authz, role, trace, retention, or compliance expectations relevant to this ticket.
- Metrics/observability expectations: telemetry, logs, dashboards, alerts, or explicit "not relevant" rationale.
- Implementation notes: ...
- Open questions/risks: classify each as `non-blocking assumption`, `proposed decision with known risk`, or `implementation blocker`.

Architecture-ready condition (optional, not a formal status):
- [ ] Relevant architecture docs/ADRs are linked above.
- [ ] Decisions needed for implementation are accepted or explicitly marked proposed with known risk.
- [ ] Every open architecture or behavior-affecting question is classified in this ticket as `non-blocking assumption`, `proposed decision with known risk`, or `implementation blocker`.
- [ ] No behavior-affecting question remains unclassified and no implementation blocker remains; otherwise the handoff is not ready.
- [ ] Handoff completeness covers fields/data, behavior-affecting decisions, storage/notification stance, audit/permission expectations, and metrics/observability where relevant.
- [ ] Handoff notes are concise and ticket-specific.

## Definition of Ready Checklist
- [ ] Source intake is linked and records explicit user confirmation for this scope.
- [ ] The linked intake confirms the Demo contract. If this is a prerequisite, Notes identify the increment it unblocks and the dependency evidence it must produce.
- [ ] User story includes actor + behavior + outcome.
- [ ] Constraints/assumptions are listed.
- [ ] At least one happy path scenario exists.
- [ ] At least one edge/failure/constraint scenario exists.
- [ ] Traceability mode is set.
- [ ] Mode-specific traceability fields are complete for the selected mode (Epic-Linked or Standalone).
- [ ] Scope and ownership identify one coherent delivery outcome, exclusions, dependencies and verification, or identify an integration checklist with delivery owners for each required behavior.
- [ ] Relevant sibling tickets and existing implementation were compared for overlap; ownership and shared-component conflicts are resolved.
- [ ] `epic` frontmatter is set for Epic-Linked tickets and blank for Standalone tickets.
