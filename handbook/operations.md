# Operating the factory

## Working with a running factory

Describe the work to the factory orchestrator in the **Software Factory** Herdr workspace. It handles intake and coordinates independent tickets in separate worktree-backed workspaces, two at a time by default.

To give exhausted work (an architecture, tests, code or documentation author) another full round, ask the factory coordinator to [renew its retry budget](../resources/docs/recovery/budget.md#renew-an-exhausted-objective). Review the proposed recovery plan and confirm in the native prompt. The reset keeps completed work, model capability, prior attempts and approval boundaries.

## Process feedback

The [Software Factory Engineering Constitution](../resources/skills/software-development/software-factory-orchestrator/references/engineering-constitution.md) guides factory changes and blocker diagnosis. It explains which decisions belong to agents and which operations the factory should enforce.

Agents record process friction in their own local `.sdlc/orchestrations/<run-id>/feedback/` files as they work. The orchestrator turns actionable observations into `PI` process-improvement proposals in the planning project's ticket system. Proposals start as `Draft` and are excluded from the normal development queue; a human must elect to pursue a proposal before an intake is created, then confirm the requirements and explicitly request implementation before work can begin. Feedback files remain local, and proposals contain sanitized summaries rather than secrets.

## Langfuse

Langfuse is available at `http://localhost:3037`. The initial login is `factory@localhost.invalid`. To print its generated password on the local machine:

```sh
awk -F= '$1 == "LANGFUSE_INIT_USER_PASSWORD" { print substr($0, index($0, "=") + 1) }' "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env"
```

Starting a factory starts Langfuse too. To start it alone, run `./.software-factory/bin/software-factory-langfuse`.

Keep the state directory and both environment files private: existing database volumes depend on their credentials. If startup reports a missing command, install it and retry; if Langfuse cannot start, check Docker and whether port 3037 is already in use. An incomplete or unsafe state directory is not automatically replaced because it may contain credentials needed by existing data.

## Telemetry

The factory captures full prompt, system instruction, model response and tool input/output content through OMP's native OTLP exporter on OMP lanes. This can include source code, secrets and personal data; restrict local machine access and protect backups. OMP and Langfuse may impose payload or content-type limits. Each factory launch generates a `SOFTWARE_FACTORY_RUN_ID` shared by its orchestrators and workers (a launch with `--resume-run` reuses the run's ID, so its traces join that run); Langfuse records it in observation metadata as `resourceAttributes.langfuse.trace.metadata.factory_run_id`. Ticket processes also carry `resourceAttributes.langfuse.trace.metadata.ticket_id`. Each ticket orchestrator and worker has a named lifetime span under its dispatch span, with its turns beneath it. Workers replace their process-global OpenTelemetry context manager to preserve that parent; later turns can outlive the dispatch span. The lifetime span ends on clean session shutdown and may not be exported after a crash or forced pane close. A lane on Claude Code exports Claude Code's own traces (a beta: one span per prompt and per model call, with usage and Claude Code's cost estimate) and the factory's spans from its lane host. Its model calls are separate traces, joined to the run by the same metadata, and Claude Code adds the signed-in account's e-mail and ids to every span. See [ADR-031](../decisions/ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md).

Factory telemetry v1 adds structured assignment, review-pair and context-audit records. See the [workflow and read-only query contract](../resources/skills/software-development/sdlc-orchestrator/references/telemetry.md). Context audit coverage is partial for direct local file-tool results; absence of a flagged read does not verify isolation.

From an installed project, use `./.software-factory/bin/factory telemetry summary --run "$SOFTWARE_FACTORY_RUN_ID"` for a run summary. Replace `summary` with `reviews` for the Bun review report. Supply `--pages /absolute/path/to/pages.jsonl` for a complete cursor-linked export instead of live local access. The report script is `extensions/factory-trace/report.ts` in source and `.software-factory/extensions/factory-trace/report.ts` after installation. Keep exports private; unknown costs are not zero.

## Stopping and backing up

The stack retains data in Docker volumes when stopped. From the project repository, stop it without deleting data with:

```sh
docker compose --project-name software-factory-langfuse --env-file "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env" -f .software-factory/deploy/langfuse/compose.yml down
```

Back up the database and object-storage volumes together with the private state directory before upgrading the pinned images; restore and deletion of volumes are explicit administrative actions. The local Compose stack does not provide high availability or automated backups.
