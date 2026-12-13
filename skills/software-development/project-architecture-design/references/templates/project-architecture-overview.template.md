---
kind: architecture-overview
---

# <Project Name> Architecture Overview

## Purpose

Describe the system/app purpose and the durable architecture scope.

## Source Requirements

- Project: [[<project-note>]]
- Intake: [[<request-intake>]]
- Epic(s): [[<epic>]]
- Ticket(s): [[<ticket>]]

## Architecture Drivers

- Functional drivers:
- Non-functional drivers:
- Security/privacy constraints:
- Reliability/observability constraints:
- Rollout or migration constraints:

## System Context

Describe actors, external systems, owned boundaries, and non-goals.

```mermaid
flowchart LR
  Actor[Actor] --> System[System]
  System --> External[External System]
```

## Module Map

- Module: responsibility and link to [[docs/<project>/architecture/modules]] or module page.

## Key Interfaces

- Interface: provider, consumers, and link to [[docs/<project>/interfaces/<interface>]].

## Key Flows

- Flow: trigger and link to [[docs/<project>/architecture/flows]].

## Architecture Decisions

- ADR: [[docs/<project>/adr/ADR-001-short-title]]

## Implementation References

- `<path/to/source>` — why it matters.

## Assumptions and Open Questions

- Assumption:
- Open question:

## Verification

- [ ] Requirements/tickets are linked.
- [ ] Implementation references point to real paths when code exists.
- [ ] Open questions and assumptions are explicit.
