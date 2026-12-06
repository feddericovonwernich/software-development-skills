# Tickets System — Constitution

## Overview

All project tickets live under `obsidian-vault/tickets-system/`. Each project has its own subfolder containing a metadata file, an `epics/` folder, and a `tickets/` folder.

Requirements writing rules and traceability policy are defined in `REQUIREMENTS-CONSTITUTION.md`.

Obsidian formatting and navigation conventions are defined in `OBSIDIAN-USAGE.md`.

---

## Naming Convention

```
<projectKey>-<typeCode>-<ticketNumber>-<kebab-case-name>.md
```

- **projectKey** — short uppercase identifier defined in `project.md` (e.g. `SORT`)
- **typeCode** — a filing code defined in `project.md` (e.g. `E`, `T`, `BUG`)
- **ticketNumber** — zero-padded 3-digit number, **shared across all types** within the project
- **name** — lowercase kebab-case slug of the title

Example sequence within a project: `SORT-E-001`, `SORT-T-002`, `SORT-T-003`, `SORT-E-004`

Request Intake note IDs such as `SORT-R-001` are evidence artifacts governed by `REQUIREMENTS-CONSTITUTION.md` and do not consume `nextTicketNumber` unless `R` is explicitly added to `project.md` `ticketTypes` as a managed project type.

---

Type code vs work type:
- `typeCode` in filename/project metadata is for filing and routing (e.g. `E`, `T`, `BUG`).
- `Work Type` in the ticket template is requirement classification (Feature/Bug/Enhancement/Tech Debt).
- These are independent and must not be inferred from each other.

---

## Status Values

| Value | Meaning |
|-------|---------|
| `Draft` | Initial draft, not review-ready |
| `Ready` | Meets definition-of-ready and can be scheduled |
| `In Progress` | Actively being worked on |
| `Blocked` | Work cannot safely advance until a dependency, decision, credential, environment, or behavior-affecting question is resolved |
| `Done` | Completed |
| `Cancelled` | Dropped, will not be done |

Authority rule:
- Frontmatter `status` is canonical.
- Body `Status:` line (if present) must match frontmatter exactly.
- `Blocked` is a formal lifecycle state, not a free-form note. Use it for durable blockers and record the blocker details in the ticket body, related review ledger, or final verification report.

---

## Adding a New Project

1. Create a subfolder under `tickets-system/`: `tickets-system/<project-name>/`
2. Create `epics/` and `tickets/` subfolders inside it
3. Copy the schema below into `<project-name>/project.md` and fill in the values

```yaml
---
name: <Full Project Name>
projectKey: <SHORT>
ticketTypes:
  E:
    name: Epic
    level: epic
  T:
    name: Task
    level: ticket
  PI:
    name: Process Improvement
    level: ticket
nextTicketNumber: 1
---
```

---

## Ticket Types

Each project defines its own type codes in `project.md` under `ticketTypes`. Each type code has:

- **name** — human-readable label
- **level** — either `epic` (file goes in `epics/`) or `ticket` (file goes in `tickets/`)

You can add custom types (e.g. `BUG`, `SPIKE`, `CHORE`) as needed.

`PI` is reserved for process-improvement proposals, with `name: Process Improvement` and `level: ticket`. New projects register it in `ticketTypes`. For an existing project, only its designated coordinator in the authoritative checkout may add this exact mapping, preserving all other metadata and the counter. If `PI` already has another meaning, do not overwrite or reinterpret it: report the conflict and retain unnumbered proposals pending owner resolution. Existing projects without `PI` otherwise continue to work unchanged.

---

## Allocating Epic and Ticket Numbers

For each project, the project owner designates one coordinator and one authoritative checkout for numbered note creation and `nextTicketNumber` updates, and makes that designation known to everyone requesting numbers. The coordinator handles requests one at a time there, from reading the project state through updating the counter. Agents in other worktrees send drafts to the coordinator; they do not assign IDs or update the counter in their own checkout. A checkout-local lock or a read of the local counter does not establish cross-worktree exclusivity. If the designation, authoritative state, or exclusive writer cannot be established, prepare unnumbered drafts outside the numbered note sequence and leave the counter unchanged. If `R` is a managed project type, route Request Intake IDs through the same coordinator and record their filing location in `project.md` before allocating any.

The coordinator must:

1. Reread `project.md` and inspect filename IDs and body IDs in the project's `epics/`, `tickets/`, and managed intake filing location if configured, regardless of type code or status. Confirm the authoritative checkout includes all prior allocations, including notes written before a failed counter update. Resolve any existing duplicate numbers, filename/body ID mismatches, or uncertain state before proceeding.
2. Use the higher of `nextTicketNumber` and one more than the highest used number (use `1` when none are used). Never lower the counter or fill old gaps to repair a stale counter.
3. Create the numbered note with an operation that fails if the path already exists. On conflict, do not overwrite: recheck authoritative state and used IDs before trying again. After the note is written, set `nextTicketNumber` to the allocated number plus one. If that update fails, report the written note and stale counter; preserve the note and reconcile from the authoritative state before another allocation.

---

## Creating an Epic

1. Use a type code with `level: epic` and follow the allocation policy above.
2. Use the epic template at `epics/<projectKey>-<type>-<paddedNumber>-<name>.md`; set the body `Epic ID` to `<projectKey>-<type>-<paddedNumber>` to match the filename ID.

---

## Creating a Ticket

1. Use a type code with `level: ticket` and follow the allocation policy above.
2. Use the ticket template at `tickets/<projectKey>-<type>-<paddedNumber>-<name>.md`; set the body `Ticket ID` to `<projectKey>-<type>-<paddedNumber>` to match the filename ID.
3. Set `epic:` to the parent epic's ID if applicable, or leave it blank for standalone tickets.

### Process-improvement proposals

- Use `templates/process-improvement-template.md` and file numbered proposals as `tickets/<projectKey>-PI-<paddedNumber>-<name>.md`, with `queue: process-improvement` in frontmatter and initial `status: Draft`. `PI` is a filing type and the queue is routing metadata, not a new lifecycle status or Work Type.
- The designated single-authoritative coordinator aggregates and deduplicates feedback and performs both `PI` registration and shared `nextTicketNumber` allocation under the existing single-writer policy. Other agents submit unnumbered drafts to it; never allocate from a local counter. If coordination or authoritative state is unavailable, preserve the original feedback, leave the counter unchanged, and report unnumbered drafts/pending proposals rather than inventing IDs.
- Each proposal must contain actual sanitized evidence, not just links: retain useful feedback entry IDs, actor/role, run and ticket context, observation, impact, affected instruction or tool, and any suggestion. Remove secrets and sensitive details before writing to the planning repository. Keep original local feedback files intact; links to them are optional and are not durable evidence.
- Create or link an unconfirmed Request Intake source for feedback-derived proposals; a Draft may precede confirmation, but moving it to `Ready` requires explicit human confirmation of that intake and every normal readiness gate. Feedback, triage, and a `Ready` status do not authorize implementation.
- Normal scheduling excludes `queue: process-improvement` even when `Ready`. Schedule it only on a separate explicit user request for process-improvement work and after all existing intake, readiness, architecture, and execution gates pass. Existing commit and pull-request approval rules remain unchanged.

---

## Epic–Ticket Relationship

Canonical rule:
- The ticket YAML frontmatter field `epic:` is the single source of truth for parent-epic linkage.

Additional rules:
- Standalone tickets must keep `epic:` blank.
- `Parent Epic Note` in the ticket body is required for Epic-Linked tickets as a navigation aid, but does not override `epic:`.
- Epics do not need to list child tickets. Backlinks/search by `epic: <id>` are canonical discovery.
- `Child Tickets` sections in epic notes are optional helper lists only.
