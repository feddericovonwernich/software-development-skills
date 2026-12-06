---
entity: ticket
version: 1.0
status: Draft
type: Enhancement
queue: process-improvement
tags: [tickets-system, ticket, process-improvement]
projectKey:
epic:
created:
---

Ticket ID: <projectKey>-PI-<paddedNumber>
Title:
Work Type: Feature | Bug | Enhancement | Tech Debt
Traceability Mode: Epic-Linked | Standalone
Owner:
Status (must match frontmatter `status`): Draft | Ready | In Progress | Blocked | Done | Cancelled

Project Note: [[...]]
Ticket Note Links (optional):
- [[...]]

Traceability:
- Intake Note: [[...]] (required; unconfirmed until the human confirms its interpretation)
- epic: (YAML frontmatter, canonical parent epic ID; required if Epic-Linked, blank if Standalone)
- Parent Epic Note: [[...]] (required if Epic-Linked)
- Contribution to Epic Outcome: (required if Epic-Linked)
- Standalone Rationale: (required if Standalone)
- Standalone Local Success Criterion: (required if Standalone; observable, numeric baseline to target, and time-bounded)

User Story:
As a [ACTOR], I want [WHAT THE SYSTEM DOES], so that [OUTCOME].

Constraints/Assumptions:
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

## Sanitized Evidence

Include the actual sanitized observations, not just links. Remove secrets and sensitive details before publishing. Group duplicate feedback entries by issue, preserving their IDs and context; retain originals locally.

- Feedback entry IDs: <assignment-id>:<sequence>, ...
  - Actor/role:
  - Run and ticket:
  - Observation:
  - Impact:
  - Affected instruction or tool:
  - Suggestion (optional):

Notes (optional):
- References, rollout or blocker details

## Architecture References (optional)
- [[docs/<project>/architecture/overview]]
- [[docs/<project>/adr/ADR-001-short-title]]

## Implementation Handoff (optional)
- Architecture decision/reference: [[...]]
- Implementer inputs/data needed:
- Behavior-affecting decisions:
- Storage/notification adapter stance:
- Audit/permission expectations:
- Metrics/observability expectations:
- Implementation notes:
- Open questions/risks (classify as `non-blocking assumption`, `proposed decision with known risk`, or `implementation blocker`):

Architecture-ready condition (optional, not a formal status): relevant architecture references are linked, required decisions accepted or explicitly proposed with known risk, all behavior-affecting questions classified, no implementation blocker remains, and the handoff covers relevant inputs, adapters, permissions and observability.

## Definition of Ready Checklist
- [ ] Intake interpretation was explicitly confirmed by a human and confirmation evidence is recorded in the intake note.
- [ ] User story includes actor + behavior + outcome.
- [ ] Constraints/assumptions are listed.
- [ ] At least one happy path scenario exists.
- [ ] At least one edge/failure/constraint scenario exists.
- [ ] Traceability mode and its required fields are complete.
- [ ] `epic` frontmatter is set for Epic-Linked tickets and blank for Standalone tickets.
- [ ] Scope, ownership, exclusions, dependencies and verification are explicit; relevant sibling work and implementation were compared for overlap.
- [ ] Evidence is substantive and sanitized, with original feedback preserved locally.

`Ready` does not authorize implementation: a separate explicit user request for process-improvement work and all existing execution gates are required.
