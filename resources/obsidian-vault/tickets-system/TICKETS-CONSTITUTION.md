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
- **ticketNumber** — positive number padded to at least 3 digits, allocated by the project's numbering mode
- **name** — lowercase kebab-case slug of the title

Use the full `<projectKey>-<typeCode>-<ticketNumber>` ID in lookups, links and deduplication, never the suffix alone. In per-type mode `SORT-E-001` and `SORT-T-001` are distinct IDs. Legacy shared mode still allocates one sequence across its managed types.

Request Intake IDs such as `SORT-R-001` are evidence artifacts governed by [Request Intake IDs](REQUIREMENTS-CONSTITUTION.md#request-intake-ids). They use `nextIntakeNumber`, not a ticket counter. An existing legacy project with shared `R` keeps accounting for those issued suffixes in the shared ticket sequence until its intake counter is separated.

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
- Write only frontmatter `status`; ignore existing body mirrors without rewriting historical notes.
- `Blocked` is a formal lifecycle state. Record the blocker details in the ticket body, related round record, or final verification report.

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
nextTicketNumbers:
  E: 1
  T: 1
  PI: 1
nextIntakeNumber: 1
---
```

A project whose structure has rules may say where its development log goes, as a path from the root of the repository: `developmentLog: docs/DEVELOPMENT-LOG.md`.

---

## Ticket Types

Each project defines its own type codes in `project.md` under `ticketTypes`. Each type code has:

- **name** — human-readable label
- **level** — either `epic` (file goes in `epics/`) or `ticket` (file goes in `tickets/`)

You can add custom types (e.g. `BUG`, `SPIKE`, `CHORE`) as needed. `R` is reserved for request intakes: never add it to `ticketTypes` when creating a project or registering a type, in either mode. The only exception is preserving an already-managed `R` in a legacy shared project. In per-type mode the authoritative coordinator registers a new type and its counter together: start at `1` if unused, otherwise one above its highest issued suffix. Do not reset other counters.

`PI` is reserved for process-improvement proposals, with `name: Process Improvement` and `level: ticket`. New projects register it in `ticketTypes`. For an existing project, only its designated coordinator in the authoritative checkout may add this exact mapping. For proposal filing, register it only as part of the allocation procedure below, never as a preliminary write. If `PI` already has another meaning, do not overwrite or reinterpret it: report the conflict and retain unnumbered proposals pending owner resolution.

---

## Allocating Epic and Ticket Numbers

For each project, the project owner designates one coordinator and one authoritative checkout for numbered note creation and counter updates. The coordinator serializes ticket and intake allocations, type registration and migrations there. Agents in other worktrees send unnumbered drafts; a local counter or lock does not establish authority. If designation, current authoritative state, or exclusive writer cannot be established, leave counters unchanged and retain unnumbered drafts.

Before either ticket or intake allocation, check for mixed intake metadata in `project.md`. If `ticketTypes.R` and `nextIntakeNumber` are both present, stop for reconciliation before registering any type, publishing or editing a note, or changing any counter. A legacy ticket scalar `nextTicketNumber` alongside `nextIntakeNumber` is valid when `ticketTypes.R` is absent.

Determine the project's one active mode from `project.md`:

- **Per-type** (new projects): only `nextTicketNumbers`, with one positive integer per configured filing code, excluding `R`. A map must match the configured ticket codes.
- **Legacy shared**: only a positive integer `nextTicketNumber`. Automatically migrate on the next authorized ticket allocation as described below. If legacy `R` is configured, keep shared ticket allocation until the [intake migration](REQUIREMENTS-CONSTITUTION.md#older-vaults) removes that mapping. Do not allocate new intake IDs through the shared counter.
- Both fields, neither field, or incomplete or invalid metadata: stop allocation and reconcile in the authoritative checkout. Do not guess a mode or backfill a missing counter during allocation.

The coordinator must:

1. Reread `project.md` and inspect filename and body IDs in `epics/`, `tickets/`, and any managed legacy intake location. Account for all prior allocations, including drafts, closed items, notes published before a failed counter update, and issued IDs retained in authoritative records. Stop for uncertainty, mismatched filename/body IDs, or duplicate full IDs. Compare suffixes as numbers; in legacy mode also reject duplicate suffixes across managed types. In per-type mode equal suffixes across different types are valid.
2. Before any registration, counter or note write, validate authority, the active mode, and compatibility of the governing policies, skills and allocator tooling with the mode in which the request will be filed. If an eligible legacy project will migrate, include any required `PI` registration in the same atomic migration update, not a separate preliminary write. Otherwise, register `PI` only after preflight passes: add its seeded counter in the same metadata update in per-type mode, or preserve the shared counter in a legacy project with managed `R`. Then choose the higher of the resulting active counter and one more than the highest issued suffix in that sequence. An empty sequence starts at `1`. Never lower an active counter or fill old gaps to repair it.
3. Publish the numbered note without overwriting an existing path. On conflict, recheck authoritative state and used IDs. After publishing, update only the active counter for that allocation to the allocated number plus one. If that update fails, preserve the note, report the stale counter, and reconcile from authoritative state before allocating again.

### Automatic migration on allocation

The next authorized allocation from an eligible legacy project triggers migration; no separate opt-in is required. Apply the allocation preflight above, including complete issued-ID inventory and per-type compatibility, before any metadata change. If a check fails, preserve `project.md` unchanged, publish no note, and retain any pending draft unnumbered. A project that still shares its counter with managed `R` continues legacy allocation until intake numbering is separated.

For each configured ticket type, seed one above its highest issued suffix, or `1` if unused. Do not use the old shared counter as a floor for each type. Under the same exclusive operation, replace `nextTicketNumber` with the complete `nextTicketNumbers` map in one atomic `project.md` update. Preserve all other metadata and every existing ID, note, filename and link. Reread and validate the new metadata before publishing the requested note. If migration fails, do not publish. An already-migrated project allocates normally; never reseed or lower its counters. Installation, update, startup, read-only checks and non-authoritative checkouts do not migrate projects.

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
- The designated coordinator aggregates and deduplicates feedback and follows the allocation procedure, including preflight before any needed `PI` registration. Other agents submit unnumbered drafts. If preflight fails, retain the original feedback and unnumbered draft, and leave metadata and numbered notes unchanged.
- Each proposal must contain actual sanitized evidence, not just links: retain useful feedback entry IDs, actor/role, run and ticket context, observation, impact, affected instruction or tool, and any suggestion. Remove secrets and sensitive details before writing to the planning repository. Keep original local feedback files intact; links to them are optional and are not durable evidence.
- A feedback-derived `PI` stays `Draft` without intake until a human elects to pursue it. Then create or link a Request Intake. Moving it to `Ready` requires explicit human confirmation and every normal readiness gate. Feedback, triage, and `Ready` do not authorize implementation.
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
