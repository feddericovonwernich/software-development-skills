# Decisions

Date: 2026-05-03

## Skill names and canonical workflow

The runtime-neutral entry point is `sdlc-orchestrator`; the Herdr entry point is `sdlc-herdr-orchestrator`. Both use `skills/software-development/sdlc-orchestrator/workflow.md` and the templates beside it.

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
