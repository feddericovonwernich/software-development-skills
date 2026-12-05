# Decisions

Date: 2026-05-03

## Skill name

Decision: the project-native skill is named `ticket-management-orchestrator`.

## Canonical location

Decision: the canonical skill source lives under `skills/software-development/ticket-management-orchestrator/` inside `common-app-workspace`.

## Architecture dependency

Decision: architecture work depends directly on `skills/software-development/project-architecture-design/SKILL.md`.

## Ticket integration

Decision: the orchestrator integrates directly with `obsidian-vault/tickets-system/` and the project ticket template format.

## Automatic ticket status

Decision: the orchestrator owns status transitions during implementation and must keep frontmatter/body status synchronized.

## Blocked status

Decision: `Blocked` is a canonical ticket/epic status and should be used for durable blockers.

## Milestone commits

Decision: `git-workspace-delivery` owns branch setup, authorized checkpoints, and push/PR handoff. Reviews and evidence remain mandatory without commit or publication permission. `Done` is independent of PR state; neither skill merges.
