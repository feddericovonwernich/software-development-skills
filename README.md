# Software Development Skills

Portable, runtime-agnostic skills for requirements intake, project setup, architecture documentation, ticket delivery, and development-log maintenance.

## Skills

Canonical skill bundles live under `skills/software-development/`. Each bundle may include templates and references that should stay beside its `SKILL.md`.

## Workspace policies and templates

The skills use the ticket workflow documents under `obsidian-vault/tickets-system/` as their governing policy and template source. Keep these files in the same relative locations when installing the skills into another workspace. Architecture docs are stored under `obsidian-vault/docs/<project>/`; see `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`.

## Installation

Copy `skills/software-development/` and the referenced `obsidian-vault/` policy/template files into the target workspace, preserving paths. Load a skill's `SKILL.md` directly and resolve its relative references from that skill directory. No runtime adapters or vendor-specific tool names are required.
