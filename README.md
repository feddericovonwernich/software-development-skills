# Software Development Skills

Portable skills for requirements intake, project setup, architecture documentation, ticket delivery, Git workspace and PR handoff, and development-log maintenance, and a local **software factory** that runs them. The factory coordinates agents on OMP and Claude Code through Herdr: a factory orchestrator takes intake and schedules tickets, a ticket orchestrator delivers each ticket through review gates, and workers and reviewers do the work.

## Quick start

Install the [prerequisites](handbook/install-and-update.md#prerequisites) (among them Python 3.11+ with PyYAML, Git, Herdr, Docker with Compose, Bun, jq, and OMP, Claude Code or both), then install into an existing project repository and start it:

```sh
git clone https://github.com/fvw-development-center/software-development-skills.git
./software-development-skills/src/bin/install-software-factory install /absolute/path/to/project
cd /absolute/path/to/project
./.software-factory/bin/start-software-factory
```

Select the **Software Factory - KEY** Herdr workspace (your project key; **Software Factory** before a project exists) and describe the work to the factory orchestrator.

## Documentation

| To | Read |
|---|---|
| Install, update and check provenance | [Install and update](handbook/install-and-update.md) |
| Update an installation from an older release | [Upgrading older installations](handbook/upgrading-old-installs.md) |
| Choose models, and OMP or Claude Code per seat | [Harnesses and models](handbook/harnesses.md) |
| Work with a running factory: retries, feedback, Langfuse, telemetry, backups | [Operating the factory](handbook/operations.md) |
| Run several factories, each in a container of its own (in progress) | [Factories in containers](handbook/containers.md) |
| Validate projects, intakes, tickets and closure by hand | [Check a workflow from the command line](handbook/cli.md) |
| Look up the factory's records and recovery procedures | [Factory guides](resources/docs/README.md), installed as `.software-factory/docs/` |
| Change the factory or its skills | [AGENTS.md](AGENTS.md) and the [Software Factory Engineering Constitution](resources/skills/software-development/software-factory-orchestrator/references/engineering-constitution.md) |

## Skills

Canonical skill bundles live under `resources/skills/software-development/`. Each bundle may include templates and references that should stay beside its `SKILL.md`.

[Git workspace delivery](resources/skills/software-development/git-workspace-delivery/SKILL.md) governs branches, checkpoint commits, and PR handoff. Intake and ticket delivery use it without assuming push, PR, or merge authorization.

[SDLC orchestrator](resources/skills/software-development/sdlc-orchestrator/SKILL.md) uses the available delegation facilities; [SDLC Herdr orchestrator](resources/skills/software-development/sdlc-herdr-orchestrator/SKILL.md) manages ticket workers through Herdr. Both follow the same [workflow](resources/skills/software-development/sdlc-orchestrator/workflow.md), templates and review gates. [Software factory orchestrator](resources/skills/software-development/software-factory-orchestrator/SKILL.md) handles intake and coordinates independent tickets.

## Workspace policies and templates

The skills use the ticket workflow documents under `obsidian-vault/tickets-system/` as their governing policy and template source; this repository keeps them in `resources/obsidian-vault/` and the installer copies them to the project's `obsidian-vault/`. Keep these files in the same relative locations when installing the skills into another workspace. Architecture docs are stored under `obsidian-vault/docs/<project>/`; see `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`.

## Verify the factory itself

From a factory development checkout, load [software-factory-verification](.agent/skills/software-factory-verification/SKILL.md) before a live exercise. `src/bin/factory-verify --help` lists the external verifier's commands. Its private acceptance cases, skill and tooling are not installed in customer projects. Keep `.sdlc/verifications/` local: it may contain customer decisions, agent output and operational evidence.
