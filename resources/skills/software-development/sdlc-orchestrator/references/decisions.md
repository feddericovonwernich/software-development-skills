# Decisions

Date: 2026-05-03

## Skill names and canonical workflow

The runtime-neutral entry point is `sdlc-orchestrator`; the Herdr entry point is `sdlc-herdr-orchestrator`. Both use `skills/software-development/sdlc-orchestrator/workflow.md` and the templates beside it.

## Architecture dependency

Decision: architecture work depends directly on `skills/software-development/project-architecture-design/SKILL.md`.

## Ticket integration

Decision: the orchestrator integrates directly with `obsidian-vault/tickets-system/` and the project ticket template format.

## Automatic ticket status

Decision: the orchestrator owns status transitions during implementation and reads and writes only frontmatter `status`.

## Blocked status

Decision: `Blocked` is a canonical ticket/epic status and should be used for durable blockers.

## Milestone commits

Decision: `git-workspace-delivery` owns branch setup, checkpoints, and push/PR/merge handoff. The owner's standing permissions say which of them the factory may do without asking. Reviews and evidence remain mandatory with or without them. `Done` is independent of PR state; only the coordinator merges, through `publish merge`.
