# Software Development Skills

Portable, runtime-agnostic skills for requirements intake, project setup, architecture documentation, ticket delivery, Git workspace and PR handoff, and development-log maintenance.

## Skills

Canonical skill bundles live under `skills/software-development/`. Each bundle may include templates and references that should stay beside its `SKILL.md`.

[Git workspace delivery](skills/software-development/git-workspace-delivery/SKILL.md) governs branches, checkpoint commits, and PR handoff. Intake and ticket delivery use it without assuming push, PR, or merge authorization.

[SDLC orchestrator](skills/software-development/sdlc-orchestrator/SKILL.md) uses the available delegation facilities; [SDLC Herdr orchestrator](skills/software-development/sdlc-herdr-orchestrator/SKILL.md) manages ticket workers through Herdr. Both follow the same [workflow](skills/software-development/sdlc-orchestrator/workflow.md), templates and review gates. [Software factory orchestrator](skills/software-development/software-factory-orchestrator/SKILL.md) handles intake and coordinates independent tickets.

## Workspace policies and templates

The skills use the ticket workflow documents under `obsidian-vault/tickets-system/` as their governing policy and template source. Keep these files in the same relative locations when installing the skills into another workspace. Architecture docs are stored under `obsidian-vault/docs/<project>/`; see `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`.

## Install the software factory

Requirements: Python 3, Git, GitHub CLI (`gh`) authenticated with access to this repository, Docker with Compose and a running daemon, Herdr, OMP with a configured model, Bun, OpenSSL, curl, jq, flock, base64 and GNU `stat`. The launcher currently targets Linux.

Clone this repository once, then install into an existing project repository:

```sh
git clone https://github.com/feddericovonwernich/software-development-skills.git
./software-development-skills/bin/install-software-factory install /absolute/path/to/project
cd /absolute/path/to/project
./.software-factory/bin/start-software-factory
```

The installer copies the runtime and skills to `.software-factory/` and the required policy and template files to `obsidian-vault/`. Existing vault files are preserved and reported; missing policy files are installed where safe. Preserved files remain unmanaged by factory updates, so check that they are compatible. If the vault is a symlink, the installer leaves it untouched and reports the policies it could not install. It adds relative links under `.omp/skills/` so plain OMP sessions in the project discover the copied skills, without overwriting existing files or links. The installed factory no longer depends on the source checkout. First startup downloads Langfuse images and tracing dependencies and may take several minutes. Select the **Software Factory** Herdr workspace if needed, and describe the work to the factory orchestrator. It handles intake and coordinates independent tickets in separate worktree-backed workspaces, with two concurrent tickets by default; tell it if you need a different limit.

The launcher checks for updates on startup. When an update is available in an interactive terminal, it asks before installing it; offline and non-interactive starts continue with the installed version. To check or apply updates manually:

```sh
./.software-factory/bin/install-software-factory update --check
./.software-factory/bin/install-software-factory update
```

Updates come from this repository's `main` branch using the authenticated GitHub CLI (`gh auth login`). Locally modified installed files or links and collisions stop the update rather than being overwritten; project notes and tickets are not update assets. Resolve reported conflicts before trying again.

New factory artifacts record the verified upstream commit separately from a digest of the actual installed runtime. `./.software-factory/bin/install-software-factory build-id --with-source` prints both. Updates fetch an archive pinned to a full commit. Local installs record an upstream commit only if the selected runtime matches a commit in the canonical `origin/main` history available in that checkout. A local variant keeps its own bundle digest but has an `unknown` source revision. Older manifests without source metadata pick it up on an update with the new updater. Generated dependency/cache directories, project contents, and private runtime state are not part of the runtime digest. Start a fresh session after changing the installation; originals keep their provenance. See the [artifact provenance contract](skills/software-development/sdlc-orchestrator/references/artifact-provenance.md).

Factory startup models are versioned in [`bin/factory-models.json`](bin/factory-models.json) and installed at `.software-factory/bin/factory-models.json`. The factory orchestrator uses `openai-codex/gpt-6.2-sol`; ticket orchestrators and all architecture seats (authors, revisions and both reviewers) use `openai-codex/gpt-6.1-terra`; other SDLC workers use `openai-codex/gpt-6-luna`. Architecture routing uses the workflow gate, not the pane role. An explicit `model` on a spawn overrides the default. Startup fails rather than accepting a different model when the requested one is unavailable.

The demo-first workflow uses a Demo contract in confirmed intake. Fresh installs include the matching vault policy and templates. If an existing vault preserves customized or unmanaged copies, reconcile the upstream `REQUIREMENTS-CONSTITUTION.md`, `request-intake-template.md`, and `ticket-template.md` changes with the vault owner before using the new readiness rule. Do not bulk-edit tickets. Finish any active runs using the installation before running `update` or accepting the launcher update prompt, then start a fresh factory session.

If the factory was installed before native OMP skill links were added, run `update` twice: the first update installs the newer updater, and the second creates the links.

## Process feedback

Agents record process friction in their own local `.sdlc/orchestrations/<run-id>/feedback/` files as they work. The orchestrator turns actionable observations into `PI` process-improvement proposals in the planning project's ticket system. Proposals start as `Draft` and are excluded from the normal development queue; a human must elect to pursue a proposal before an intake is created, then confirm the requirements and explicitly request implementation before work can begin. Feedback files remain local, and proposals contain sanitized summaries rather than secrets.

## Langfuse and troubleshooting

Langfuse is available at `http://localhost:3037`. The initial login is `factory@localhost.invalid`. To print its generated password on the local machine:

```sh
awk -F= '$1 == "LANGFUSE_INIT_USER_PASSWORD" { print substr($0, index($0, "=") + 1) }' "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env"
```

Keep the state directory and both environment files private: existing database volumes depend on their credentials. If startup reports a missing command, install it and retry; if Langfuse cannot start, check Docker and whether port 3037 is already in use. An incomplete or unsafe state directory is not automatically replaced because it may contain credentials needed by existing data.

The factory captures full prompt, system instruction, model response and tool input/output content through OMP's native OTLP exporter. This can include source code, secrets and personal data; restrict local machine access and protect backups. OMP and Langfuse may impose payload or content-type limits. Each factory launch generates a `SOFTWARE_FACTORY_RUN_ID` shared by its orchestrators and workers; Langfuse records it in observation metadata as `resourceAttributes.langfuse.trace.metadata.factory_run_id`. Ticket processes also carry `resourceAttributes.langfuse.trace.metadata.ticket_id`. Each ticket orchestrator and worker has a named lifetime span under its dispatch span, with its turns beneath it. Workers replace their process-global OpenTelemetry context manager to preserve that parent; later turns can outlive the dispatch span. The lifetime span ends on clean session shutdown and may not be exported after a crash or forced pane close. Restart existing factory sessions to enable these changes.

Factory telemetry v1 adds structured assignment, review-pair and context-audit records. See the [workflow and read-only query contract](skills/software-development/sdlc-orchestrator/references/telemetry.md). Context audit coverage is partial for direct local file-tool results; absence of a flagged read does not verify isolation.

The stack retains data in Docker volumes when stopped. From the project repository, stop it without deleting data with:

```sh
docker compose --project-name software-factory-langfuse --env-file "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env" -f .software-factory/deploy/langfuse/compose.yml down
```

Back up the database and object-storage volumes together with the private state directory before upgrading the pinned images; restore and deletion of volumes are explicit administrative actions. The local Compose stack does not provide high availability or automated backups.
