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
- Only explicit user confirmation of the interpreted scope counts. No open questions means ready to ask for confirmation, not `Confirmed`.
- Draft epics/tickets are allowed before confirmation for exploration, but must be marked non-ready.
- Every derived epic/ticket must include a backlink to its intake note in its `Source intake` field (except unpromoted feedback proposals).
- A sanitized feedback proposal may exist as a Draft without intake. Create or link a Request Intake only when a human elects to pursue it. Attribute observations to their agents, not the user; leave user evidence and confirmation blank until supplied. Before `Ready`, require explicit confirmation and normal readiness; implementation additionally requires a separate explicit request. Do not include ignored local paths or secrets in durable notes.

Project creation gate:
- When creating a new project area, follow `TICKETS-CONSTITUTION.md` for the scaffold. Initialize ticket counters in `nextTicketNumbers` and the separate intake counter `nextIntakeNumber: 1`.

### Request Intake IDs

File each new Request Intake with a full `<projectKey>-R-<paddedNumber>` ID, including Draft intakes. Record the ID in `Request Intake ID`; pad new positive numbers to at least three digits. File new notes as `<ID>-<slug>.md` in the project's recorded `intakeFilingLocation`, or its `intakes/` directory by default (create it only when filing). The location must resolve inside the project area. Keep `Source intake` links pointing to the actual note path. Resolve ID lookups by the full project `R` ID regardless of filename. Numbering does not change status, readiness, or confirmation.

Before filing or numbering an intake in place, reject mixed intake metadata using the [common metadata check](TICKETS-CONSTITUTION.md#allocating-epic-and-ticket-numbers). Do not run ticket-counter migration as part of intake allocation.

The [single authoritative coordinator](TICKETS-CONSTITUTION.md#allocating-epic-and-ticket-numbers) serializes intake numbering and ticket allocation in the same authoritative checkout. Before writes, validate authority, metadata, filing location, and that governing policies, skills and active allocators support this scheme. Inventory all issued project `R` IDs across current and older intake locations and authoritative records, including drafts, closed notes and notes written before a counter update failed. Check the ID field and any legacy ID-bearing filename; honor a valid issued filename-only ID. Compare suffixes numerically and stop for duplicate IDs, conflicting filename/body IDs, an invalid counter, or uncertain inventory. If unsafe to proceed, preserve existing notes and metadata, and retain new work as an unnumbered draft outside filed intake notes.

Allocate the higher of `nextIntakeNumber` and one above the highest issued `R` suffix (start at `1` if unused). Never lower that counter or reuse gaps. Publish new notes without overwriting; after publication advance only `nextIntakeNumber` to the allocated number plus one. If publication conflicts, recheck before retrying. If the counter update fails, preserve the note and reconcile the authoritative inventory before another allocation.

### Older vaults

On the first authorized intake allocation in an older compatible vault, seed a missing `nextIntakeNumber` from the highest issued `R` plus one (or `1` when none). Do not copy a shared ticket counter as the intake seed. If `R` is in `ticketTypes`, verify that it actually manages request intakes, the ticket project is in valid legacy shared mode, and its recorded intake filing location is valid. Remove only that `R` mapping and add the seeded `nextIntakeNumber` in the same atomic `project.md` update; keep the filing location and leave the shared ticket scalar unchanged. If any active allocator or preserved policy still expects shared `R`, stop before modifying metadata or notes. Reread and validate the updated metadata from disk before filing. Ticket counters migrate separately on a later ticket allocation under `TICKETS-CONSTITUTION.md`.

Do not backfill or rename notes in bulk. When an older unnumbered intake needs an ID, use the same allocator and assign it in place: add or replace only its unallocated `Request Intake ID` field, preserving its path, status, links and confirmation evidence. Replace the note atomically after verifying it is unchanged since inspection, then advance the intake counter as for a new note. An already issued ID is never replaced. Installation, update, startup and read-only lookup do not initialize or migrate intake numbering.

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
