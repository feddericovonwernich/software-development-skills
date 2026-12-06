# Software Development Skills

Portable, runtime-agnostic skills for requirements intake, project setup, architecture documentation, ticket delivery, Git workspace and PR handoff, and development-log maintenance.

## Skills

Canonical skill bundles live under `skills/software-development/`. Each bundle may include templates and references that should stay beside its `SKILL.md`.

[Git workspace delivery](skills/software-development/git-workspace-delivery/SKILL.md) governs branches, checkpoint commits, and PR handoff. Intake and ticket delivery use it without assuming push, PR, or merge authorization.

[SDLC orchestrator](skills/software-development/sdlc-orchestrator/SKILL.md) uses the available delegation facilities; [SDLC Herdr orchestrator](skills/software-development/sdlc-herdr-orchestrator/SKILL.md) manages ticket workers through Herdr. Both follow the same [workflow](skills/software-development/sdlc-orchestrator/workflow.md), templates and review gates. [Software factory orchestrator](skills/software-development/software-factory-orchestrator/SKILL.md) handles intake and coordinates independent tickets.

## Workspace policies and templates

The skills use the ticket workflow documents under `obsidian-vault/tickets-system/` as their governing policy and template source. Keep these files in the same relative locations when installing the skills into another workspace. Architecture docs are stored under `obsidian-vault/docs/<project>/`; see `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`.

## Installation

Copy `skills/software-development/` and the referenced `obsidian-vault/` policy/template files into the target workspace, preserving paths. Load a skill's `SKILL.md` directly and resolve its relative references from that skill directory. Install both orchestrator directories together: the Herdr entry point depends on the shared workflow in `sdlc-orchestrator/`. Herdr orchestration also requires Herdr, a managed pane and the Herdr skill; its entry point describes how to install the skill if missing.

## Local software factory

Run `bin/start-software-factory` from the project you want to work on. It starts the local Langfuse Docker Compose stack, then opens Herdr with an OMP factory orchestrator. The factory handles intake and coordinates independent tickets in separate worktree-backed Herdr workspaces, with two concurrent tickets by default; tell it if you need a different limit. The factory is your point of contact for ticket questions. Select the **Software Factory** workspace if needed. The launcher requires Docker Compose, Herdr, OMP, Bun, OpenSSL, curl, jq, flock and base64; the first startup downloads images and tracing dependencies and can take several minutes.

Langfuse is available at `http://localhost:3037`. The initial login is `factory@localhost.invalid`; its generated password is in `LANGFUSE_INIT_USER_PASSWORD` in `${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env`. The state directory and credentials are private to the current user. Keep both environment files: existing database volumes depend on their credentials.

The factory captures full prompt, system instruction, model response and tool input/output content through OMP's native OTLP exporter. This can include source code, secrets and personal data; restrict local machine access and protect backups. OMP and Langfuse may impose payload or content-type limits. Each factory launch generates a `SOFTWARE_FACTORY_RUN_ID` shared by its orchestrators and workers; Langfuse records it in observation metadata as `resourceAttributes.langfuse.trace.metadata.factory_run_id`. Ticket processes also carry `resourceAttributes.langfuse.trace.metadata.ticket_id`. Each ticket orchestrator and worker has a named lifetime span under its dispatch span, with its turns beneath it. Workers replace their process-global OpenTelemetry context manager to preserve that parent; later turns can outlive the dispatch span. The lifetime span ends on clean session shutdown and may not be exported after a crash or forced pane close. Restart existing factory sessions to enable these changes.

The stack retains data in Docker volumes when stopped. To stop it without deleting data, run `docker compose --project-name software-factory-langfuse --env-file "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env" -f deploy/langfuse/compose.yml down` from this repository. Back up the database and object-storage volumes together with the private state directory before upgrading the pinned images; restore and deletion of volumes are explicit administrative actions. The local Compose stack does not provide high availability or automated backups.
