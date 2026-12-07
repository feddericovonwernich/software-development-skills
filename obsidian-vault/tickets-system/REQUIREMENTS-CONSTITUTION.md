# Requirements System — Constitution

## Overview

This document defines governance for writing requirements in `tickets-system/`.

Field schema and authoring prompts live only in:
- `templates/request-intake-template.md`
- `templates/epic-template.md`
- `templates/ticket-template.md`
- `templates/process-improvement-template.md`

This file defines policy, selection rules, quality gates, and lifecycle.

Obsidian authoring/navigation conventions are documented in `OBSIDIAN-USAGE.md`.

---

## Requirement Atom (Mandatory)

All requirements extracted from conversations must preserve this structure:

`[What the system does] + [Actors] + [Constraints/Assumptions]`

Encoding by level:
- Epic: Hypothesis + Constraints/Assumptions
- Ticket: User Story + Constraints/Assumptions + Gherkin scenarios

---

## Requirement Levels

- **Request Intake level** — conversation evidence + interpreted understanding + decomposition proposal
- **Epic level** — hypothesis/outcome format for strategic work
- **Ticket level** — user story + Gherkin for implementable work

---

## Intake-First Workflow (Mandatory)

Before creating new epics/tickets from a user request, create a Request Intake note using `templates/request-intake-template.md`.

Minimum workflow:
1. Capture conversation evidence and explicit user constraints/preferences
2. Capture Confirmation Evidence before treating the interpretation as confirmed
3. Write system understanding and requirement atoms
4. Resolve/record open ambiguities
5. Set interpretation status to `Confirmed`
6. Propose decomposition into Epic + Tickets or Standalone Ticket(s)
7. Only then create `Ready` epics/tickets

Policy gates:
- No epic/ticket may move to `Ready` without a confirmed intake source note.
- A `Confirmed` intake must preserve the confirming phrase/event, or a compact Q&A confirmation summary that shows what was asked, what the user answered, and what interpretation was confirmed.
- `Confirmed` must not mean "the agent inferred it silently" when behavior-affecting questions existed; use `Unconfirmed` or record the user's explicit acceptance of assumptions.
- Draft epics/tickets are allowed before confirmation for exploration, but must be marked non-ready.
- Every derived epic/ticket must include a backlink to its intake note in the body Notes/Traceability section.
- Feedback-derived process-improvement proposals may be drafted from an unconfirmed Request Intake capturing sanitized feedback evidence and interpreted requirements; feedback is not human confirmation. Before `Ready`, the human must explicitly confirm the intake interpretation and all ordinary quality, traceability, and readiness gates apply. Implementation additionally requires a separate explicit request for process-improvement work; see `TICKETS-CONSTITUTION.md`.
  In feedback-derived Draft intakes, attribute observations to their agents, not to the user. If the user has not made a relevant statement or confirmed the interpretation, leave those evidence fields and their checklist items unconfirmed; leave the confirmation method blank until it applies. Do not include ignored local paths or secrets in durable notes.

Project creation gate:
- When the workflow creates a new project area, it must follow `TICKETS-CONSTITUTION.md`: create `obsidian-vault/tickets-system/<project>/project.md`, `epics/`, and `tickets/`; initialize `nextTicketNumber`; and use the shared numbering sequence across epics and tickets.
- Request Intake IDs using `R` are evidence artifacts and do not consume `nextTicketNumber` unless `R` is explicitly configured in `project.md` `ticketTypes` as a managed project type.

---

## Choosing Epic vs Ticket

Use an **Epic** when:
1. Work is strategic or outcome-driven
2. Success is tracked against KPI movement
3. Multiple tickets are expected

Use a **Ticket** when:
1. Work is directly implementable
2. Behavior can be validated with Gherkin scenarios

---

## Traceability Modes (Tickets)

Every ticket must choose one mode:
- `Epic-Linked`
- `Standalone`

### Epic-Linked is required when any is true
- Work impacts strategic roadmap KPI(s)
- Cross-team dependency exists
- Scope exceeds small-change threshold
- Architecture/security/compliance impact is significant

### Standalone is allowed when all are true
- Small, self-contained scope
- No cross-team dependency
- No major KPI impact
- No major architecture/security/compliance risk

Default small-change threshold:
- `<= 2 dev-days`

---

## Quality Gates

A requirement is `Ready` only when its template checklist is fully satisfied.

For new delivery readiness decisions, the confirmed intake must identify the next demonstrable increment using the intake template. A prerequisite may be Ready only when its owner and dependency evidence are identified for that increment; it is not independently demo-ready. Approval of one increment does not confirm later hypotheses. Do not reopen started or closed tickets solely to backfill the new template.

Additional mandatory checks:
1. No vague claims (`better`, `faster`, `works`) unless quantified
2. Every ticket has at least:
   - one happy-path scenario
   - one edge/failure/constraint scenario
3. Feasibility constraints are explicit where relevant:
   - latency/performance
   - legal/compliance
   - platform/device
   - data retention
   - rollout windows
4. Each delivery ticket has one coherent, reviewable outcome, a clear implementation owner for its behaviors and invariants, exclusions, concrete dependencies and verification evidence. Split independently deliverable outcomes before Ready; do not split a coherent outcome merely by file, component, scenario count or estimate.
5. Compare acceptance behaviors with relevant sibling tickets and existing implementation. Reuse an existing implementation owner rather than duplicate work. Assign each required behavior or invariant one implementation owner; other tickets may depend on or verify it. Record shared components and serialize conflicting writes.
6. An integration checklist collects cross-ticket evidence and maps every required behavior to a delivery owner or explicit deferral. It is not a second implementation assignment. Preserve requirements and request approval before changing agreed outcomes or boundaries.

For existing Ready or In Progress tickets, do not silently rewrite scope or status: assess these boundaries before dispatch or further affected work, preserve existing work, and resolve gaps under the existing intake, authorization and versioning rules.

---

## Metrics Policy

Metrics (epic outcomes and standalone local success) must be:
- Observable (existing telemetry or planned instrumentation)
- Time-bounded
- Numeric (baseline -> target)

Recommended pattern:
- **Primary metric**: outcome value
- **Guardrail metric(s)**: regression protection

---

## Anti-Patterns (Reject/Revise)

Reject or revise requirements that:
- Use generic actors without context (e.g., `user` when a specific role exists)
- Omit assumptions/constraints
- Include implementation details at epic level
- Lack measurable success criteria
- Omit failure/edge behavior in ticket scenarios

---

## Source of Truth Rules

1. **Templates are the schema source of truth**
   - Field definitions, requiredness, and writing prompts belong in template files only.
2. **Constitution is the governance source of truth**
   - Selection rules, policy, quality gates, and lifecycle belong here.
3. If schema changes, update template files first.
4. Update this file only when governance/policy changes.

---

## Versioning

- `MAJOR` — breaking governance/process change
- `MINOR` — additive policy change
- `PATCH` — wording/clarity edits

Current version: `v2.0`

---

## Changelog

### v2.0

- Require a confirmed demonstrable increment before new delivery readiness decisions.

### v1.2
- Required confirmation evidence for `Confirmed` intakes.
- Reinforced ticket-system project scaffold and shared numbering when requirements workflows create new project artifacts.

### v1.1
- Added Request Intake level as mandatory intermediary artifact between conversation and epic/ticket requirements
- Added intake-first workflow and readiness gates
- Added `templates/request-intake-template.md` to schema source-of-truth list

### v1.0
- Established split source-of-truth model:
  - Constitution = governance
  - Templates = schema/authoring
- Standardized epic and ticket requirement levels
- Added mandatory ticket traceability mode with standalone support
- Added quality gates, metrics policy, and rejection anti-patterns
