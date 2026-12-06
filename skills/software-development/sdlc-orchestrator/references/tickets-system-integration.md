# Tickets System Integration

This skill is native to `common-app-workspace` and operates on Obsidian ticket files.

## Files to Load

- `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/OBSIDIAN-USAGE.md`
- `obsidian-vault/tickets-system/templates/ticket-template.md`
- `obsidian-vault/tickets-system/<project>/project.md`
- `obsidian-vault/tickets-system/<project>/tickets/*.md`
- The intake note linked from each ticket; verify `Confirmed` and corresponding user confirmation evidence before delivery.

## Status Handling

Allowed statuses:

- `Draft`
- `Ready`
- `In Progress`
- `Blocked`
- `Done`
- `Cancelled`

Update both:

```yaml
---
status: Blocked
---
```

and:

```text
Status (must match frontmatter `status`): Blocked
```

## Automatic Lifecycle

- Start after intake and capability preflight: `Ready` -> `In Progress`; leave `Ready` unchanged when a required capability is missing.
- Successful close: `In Progress` -> `Done`
- Blocker after start: `In Progress` -> `Blocked` with missing evidence recorded.
- Resume after the blocker is resolved and preflight passes: `Blocked` -> `In Progress`.
- Cancel only with explicit user/project decision: `Cancelled`

## Ticket Sections Updated by Orchestrator

- `Status (must match frontmatter status)`
- `## Architecture References`
- `## Implementation Handoff`
- `Architecture-ready condition`
- `Notes (optional)` when blocker/follow-up notes are needed

Do not add new required schema fields outside templates.
