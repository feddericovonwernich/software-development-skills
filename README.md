# Software Development Skills

Portable, runtime-agnostic skills for requirements intake, project setup, architecture documentation, ticket delivery, Git workspace and PR handoff, and development-log maintenance.

## Skills

Canonical skill bundles live under `skills/software-development/`. Each bundle may include templates and references that should stay beside its `SKILL.md`.

[Git workspace delivery](skills/software-development/git-workspace-delivery/SKILL.md) governs branches, checkpoint commits, and PR handoff. Intake and ticket delivery use it without assuming push, PR, or merge authorization.

[SDLC orchestrator](skills/software-development/sdlc-orchestrator/SKILL.md) uses the available delegation facilities; [SDLC Herdr orchestrator](skills/software-development/sdlc-herdr-orchestrator/SKILL.md) manages workers through Herdr. Both follow the same [workflow](skills/software-development/sdlc-orchestrator/workflow.md), templates and review gates.

## Workspace policies and templates

The skills use the ticket workflow documents under `obsidian-vault/tickets-system/` as their governing policy and template source. Keep these files in the same relative locations when installing the skills into another workspace. Architecture docs are stored under `obsidian-vault/docs/<project>/`; see `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`.

## Installation

Copy `skills/software-development/` and the referenced `obsidian-vault/` policy/template files into the target workspace, preserving paths. Load a skill's `SKILL.md` directly and resolve its relative references from that skill directory. Install both orchestrator directories together: the Herdr entry point depends on the shared workflow in `sdlc-orchestrator/`. Herdr orchestration also requires Herdr, a managed pane and the Herdr skill; its entry point describes how to install the skill if missing.
