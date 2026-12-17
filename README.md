# Software Development Skills

Portable, runtime-agnostic skills for requirements intake, project setup, architecture documentation, ticket delivery, Git workspace and PR handoff, and development-log maintenance.

## Skills

Canonical skill bundles live under `resources/skills/software-development/`. Each bundle may include templates and references that should stay beside its `SKILL.md`.

[Git workspace delivery](resources/skills/software-development/git-workspace-delivery/SKILL.md) governs branches, checkpoint commits, and PR handoff. Intake and ticket delivery use it without assuming push, PR, or merge authorization.

[SDLC orchestrator](resources/skills/software-development/sdlc-orchestrator/SKILL.md) uses the available delegation facilities; [SDLC Herdr orchestrator](resources/skills/software-development/sdlc-herdr-orchestrator/SKILL.md) manages ticket workers through Herdr. Both follow the same [workflow](resources/skills/software-development/sdlc-orchestrator/workflow.md), templates and review gates. [Software factory orchestrator](resources/skills/software-development/software-factory-orchestrator/SKILL.md) handles intake and coordinates independent tickets.

## Workspace policies and templates

The skills use the ticket workflow documents under `obsidian-vault/tickets-system/` as their governing policy and template source; this repository keeps them in `resources/obsidian-vault/` and the installer copies them to the project's `obsidian-vault/`. Keep these files in the same relative locations when installing the skills into another workspace. Architecture docs are stored under `obsidian-vault/docs/<project>/`; see `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`.

## Install the software factory

Use Python 3.11+ (`python3`) and Git. The installer uses the standard library, but the `factory` CLI also needs PyYAML in the same Python environment. Install your distribution's `python3-yaml` package or run `python3 -m pip install PyYAML` in a virtual environment and keep it active when starting the factory. The installer and updater do not install Python dependencies.

For the full Linux launcher, also provide Bash, GitHub CLI (`gh`) authenticated with access to this repository for updates, Docker with Compose and a running daemon, Herdr, Bun, OpenSSL, curl, jq, flock, base64 and GNU `stat`, plus the agent harness of each seat: OMP with a configured model, [Claude Code](#claude-code-lanes), or both. Startup requires `omp` or `claude` only when a seat in the model map runs on it.

Clone this repository once, then install into an existing project repository:

```sh
git clone https://github.com/feddericovonwernich/software-development-skills.git
./software-development-skills/src/bin/install-software-factory install /absolute/path/to/project
cd /absolute/path/to/project
./.software-factory/bin/start-software-factory
```

The installer copies the runtime and skills to `.software-factory/` and the required policy and template files to `obsidian-vault/`. Existing vault files are preserved and reported; missing policy files are installed where safe. Preserved files remain unmanaged by factory updates, so check that they are compatible. If the vault is a symlink, the installer leaves it untouched and reports the policies it could not install. It adds relative links under `.omp/skills/` and `.claude/skills/` so plain OMP and Claude Code sessions in the project discover the copied skills, without overwriting existing files or links. Ignore `/.claude/` in the project's `.gitignore` as you do `/.omp/`. The installed factory no longer depends on the source checkout. First startup downloads Langfuse images and tracing dependencies and may take several minutes. Select the **Software Factory** Herdr workspace if needed, and describe the work to the factory orchestrator. It handles intake and coordinates independent tickets in separate worktree-backed workspaces, with two concurrent tickets by default; tell it if you need a different limit.

The launcher checks for updates on startup. When an update is available in an interactive terminal, it asks before installing it; offline and non-interactive starts continue with the installed version. To check or apply updates manually:

```sh
./.software-factory/bin/install-software-factory update --check
./.software-factory/bin/install-software-factory update
```

Updates come from this repository's `main` branch using the authenticated GitHub CLI (`gh auth login`). Locally modified installed files or links and collisions stop the update rather than being overwritten; project notes and tickets are not update assets. Resolve reported conflicts before trying again.

New factory artifacts record the verified upstream commit separately from a digest of the actual installed runtime. `./.software-factory/bin/install-software-factory build-id --with-source` prints both. Updates fetch a GitHub archive pinned to a full commit and record that revision in the manifest. Local installs have a bundle digest but an `unknown` upstream revision: local Git refs do not prove what GitHub served. Run a normal update with the new updater to record verified source metadata. Generated dependency/cache directories, project contents, and private runtime state are not part of the runtime digest. Start a fresh session after changing the installation; originals keep their provenance. See the [artifact provenance contract](resources/skills/software-development/sdlc-orchestrator/references/artifact-provenance.md).

Factory startup models are versioned in [`resources/factory-models.json`](resources/factory-models.json) and installed at `.software-factory/bin/factory-models.json`. The factory orchestrator uses `openai-codex/gpt-6.2-sol`; ticket orchestrators and all architecture seats (authors, revisions and both reviewers) use `openai-codex/gpt-6.1-terra`; other SDLC workers use `openai-codex/gpt-6-luna`. Architecture routing uses the workflow gate, not the pane role. Omit `model` on first ticket launches and structured worker launches. The factory rejects conflicting selections before reservation and applies an authorized worker upgrade from the retry record automatically. Startup fails rather than accepting a different model when the requested one is unavailable.

`retryUpgradeModel` limits new worker escalations. Repairing a dependency or replacing a worker does not reset the objective’s retry budget or lower the retained model. Use [objective inspection](resources/docs/factory-records.md#execution-objectives) to distinguish unfinished work from a ticket blocker. On OMP, `/factory-continuity pause` and `/factory-continuity resume` in the coordinator TUI control automatic handoff wakes for that session; Claude Code lanes have no such command. A wake requests inspection; it does not accept work or authorize a launch.

### Choose the harness of each seat

Each seat of the model map (`factoryOrchestrator`, `ticketOrchestrator`, `architecture`, `worker`) runs on OMP or on Claude Code, and one run may mix them. A seat is either:

- a string, an OMP `provider/model`, as above; or
- an object `{"harness": "omp" | "claude", "model": "<id>"}`. A Claude Code model is an exact id such as `claude-opus-5-5`. Aliases such as `opus` or `haiku` are refused: Claude Code reports the resolved id to the factory, and the startup check compares it with the seat.

For example, to run the workers on Claude Code and keep both orchestrators and the architecture seats on OMP, edit `.software-factory/bin/factory-models.json`:

```json
{
  "factoryOrchestrator": "openai-codex/gpt-6.2-sol",
  "ticketOrchestrator": "openai-codex/gpt-6.1-terra",
  "architecture": "openai-codex/gpt-6.1-terra",
  "worker": {"harness": "claude", "model": "claude-haiku-5-5"},
  "retryUpgradeModel": "claude-opus-5-5"
}
```

`retryUpgradeModel` stays one model id, run on the upgraded worker's harness. An id that harness cannot run (here, an OMP model for a Claude Code worker, or a Claude Code model for an architecture worker on OMP) is refused at launch, a safe stop. `./.software-factory/bin/factory runtime harnesses` lists the harnesses the map uses and fails on an invalid seat; `factory runtime lane COMPONENT [--gate G]` shows the seat, harness and model a lane would start with. Every lane starts through `.software-factory/bin/software-factory-lane`, which asks the CLI and runs `software-factory-omp` or `software-factory-claude`. A session keeps the harness it was launched on: if its seat has since moved to another harness, resuming or continuing it is refused. The harness is chosen per seat only; a policy for choosing it per review seat (for example, a fresh reviewer on another harness than its author) is not defined yet ([ADR-030](.agent/skills/domain-model/adr/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)).

### Claude Code lanes

Before the first run with a Claude Code seat:

1. Install Claude Code so that `claude` is on `PATH`. The factory was verified with Claude Code 2.1.352 and checks no version range. The hook, MCP and flag shapes it relies on are observed behaviour of that version; a release that changes them makes lanes refuse work rather than run unguarded.
2. Log in once with `claude` (`/login`). Lanes use that login.
3. Trust the project once: run `claude` in the project directory and accept the workspace trust dialog. An unattended lane cannot answer that dialog. Ticket worktrees are linked worktrees of the project and inherit the trust. Trust a separate implementation repository the same way. The factory never writes `~/.claude.json`.
4. Install or update the factory as above. The installer links the factory skills into the project's `.claude/skills/`; lanes in ticket worktrees load them through `--add-dir` of the project.

Nothing in your own Claude Code configuration is changed or required. A lane starts with `--setting-sources project`, only the factory's MCP server (`--strict-mcp-config`), Claude in Chrome and the built-in tool plugin off, and auto memory off, so your skills, MCP servers, connectors, plugins, memory and settings never reach it. The project's own `.claude/settings.json` does load, as `.omp/` does on OMP. Herdr's Claude Code integration is not needed: the launcher names the session. Claude Code lane telemetry: see ADR-031 (EP-054).

### What differs per harness

The workflow, the CLI and the native tools are the same on both harnesses. The native tools and hooks are one harness-neutral core ([ADR-028](.agent/skills/domain-model/adr/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md)); on Claude Code the lane's MCP server holds it and the hooks forward to it ([ADR-029](.agent/skills/domain-model/adr/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md)).

| | OMP | Claude Code |
|---|---|---|
| Session identity | Herdr's `agent_session` (`herdr:omp`), corroborated by the `omp` process's `--session-id` | The launcher's `--session-id`, confirmed by the lane's `SessionStart` receipt and the `claude` process in the pane ([ADR-027](.agent/skills/domain-model/adr/ADR-027-native-sessions-run-behind-a-harness-port.md)) |
| Owner approvals | The `ask` tool with the CLI's form | `AskUserQuestion`, with the form verbatim as its one question and the form's labels as its options |
| Continuity wake | The session starts the next turn itself; terminal input cancels a pending wake, and `/factory-continuity` pauses it | Orchestrators: the factory prompts the idle Herdr pane with the same message. Workers: disarmed, and never retired automatically |
| Fresh reviewer | `read`, `todo` and the three review tools; no shell commands | `Read`, `TodoWrite`, and a lane host that registers only the three review tools |
| Isolation | Your OMP configuration plus the factory's overlays | `--setting-sources project`, `--strict-mcp-config`, `--no-chrome`, built-in tool plugin and auto memory off, tool search off |
| Permissions | Unchanged from your OMP configuration | `--permission-mode dontAsk` with an allow list of the mapped built-ins and the factory's tools; never `bypassPermissions` |
| Session switch, branch, tree, clear | Each event narrows the lane at once | Clear and resume arrive as `SessionEnd`; branch and tree have no hook. Every handler only narrows, and the next identity check refuses a changed session |
| Resume | `--resume` through the same launcher, which adds its options on every launch | Claude Code restores no flag on `--resume`, so the launcher passes every flag again |

Limits of the Claude Code lanes, decided in [ADR-029](.agent/skills/domain-model/adr/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md#consequences) and [ADR-030](.agent/skills/domain-model/adr/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md#consequences): a startup-model mismatch or a lost lane host makes the lane refuse every tool call and prompt, but the pane stays open until closed; a `claude -p` launch fails the startup check; `TodoWrite` is not offered by 2.1.352; the lane's files stay in `$XDG_RUNTIME_DIR/software-factory-lanes` after the session; a new built-in plugin that brings tools would reach lanes until it is turned off.

To give an exhausted implementation another full round, ask the factory coordinator to [renew its retry budget](resources/docs/factory-records.md#renew-an-exhausted-objective). Review the proposed recovery plan and confirm in the native prompt. The reset keeps completed work, model capability, prior attempts and approval boundaries.

The demo-first workflow uses a Demo contract in confirmed intake. Fresh installs include the matching vault policy and templates. If an existing vault preserves customized or unmanaged copies, reconcile the upstream `REQUIREMENTS-CONSTITUTION.md`, `request-intake-template.md`, and `ticket-template.md` changes with the vault owner before using the new readiness rule. Do not bulk-edit tickets. Finish any active runs using the installation before running `update` or accepting the launcher update prompt, then start a fresh factory session.

Ticket validation and starting or resuming delivery require the checked items from the applicable vault template, not a checkbox count. Keep each Gherkin step and its substantive text on the same line. Invalid frontmatter statuses return `invalid_ticket` without changing the ticket.

If the factory was installed before native OMP skill links were added, run `update` twice: the first update installs the newer updater, and the second creates the links.

Older updaters that do not copy runtime guides also need a second `update` to install `.software-factory/docs/factory-records.md` and `.software-factory/docs/factory-closure.md`.

This repository keeps code in `src/` and what installations receive in `resources/`; installations keep their `.software-factory/` layout. Updaters installed before that layout (#78) report that the source is missing required assets. Update them once from the bridge release, then update normally:

```sh
git -C software-development-skills checkout 9987fbea51b745d17aa7ddb2d2bdc2a20993a488
./.software-factory/bin/install-software-factory update --source /absolute/path/to/software-development-skills
git -C software-development-skills checkout main
./.software-factory/bin/install-software-factory update
```

## Check a workflow from the command line

The installer and updater package `src/bin/factory`, its adjacent `factorylib/` modules and the `factory-run-layout` helper together as `.software-factory/bin/`. Use `./src/bin/factory` from the source checkout or `./.software-factory/bin/factory` from an installed project. Neither requires a global command. `--root` goes before the command and defaults to the current directory, not the installation directory.

For an existing project, substitute its vault slug and IDs. These checks do not start OMP or change ticket status:

```sh
factory=./.software-factory/bin/factory
"$factory" project inspect demo
"$factory" intake validate demo DEM-R-001
"$factory" ticket validate demo DEM-T-001
"$factory" docs validate demo
"$factory" --root /absolute/path/to/implementation git inspect
"$factory" --root /absolute/path/to/implementation closure check /absolute/path/to/closure.json
```

Use the planning workspace for vault checks and the exact implementation checkout for closure. The installer and updater copy only two references from the source repository's `docs/` into `.software-factory/docs/`: [closure manifest and gate checks](resources/docs/factory-closure.md) and [handoff records](resources/docs/factory-records.md). Use `"$factory" ticket transition --help` for write options. Only perform writes under the workflow's separate authorization rules.

Commands return JSON with `ok`, `violations`, `judgment_required` and `data`. Exit 0 means structural success, 1 a failed check or operation, and 2 a usage error. Resolve violations and independently assess confirmation, evidence and review scope. A pass never grants approval or authorizes a transition, commit, push, PR or merge.

## Verify the factory itself

From a factory development checkout, load [software-factory-verification](.agent/skills/software-factory-verification/SKILL.md) before a live exercise. `src/bin/factory-verify --help` lists the external verifier's commands. Its private acceptance cases, skill and tooling are not installed in customer projects. Keep `.sdlc/verifications/` local: it may contain customer decisions, agent output and operational evidence.

## Process feedback

The [Software Factory Engineering Constitution](resources/skills/software-development/software-factory-orchestrator/references/engineering-constitution.md) guides factory changes and blocker diagnosis. It explains which decisions belong to agents and which operations the factory should enforce.

Agents record process friction in their own local `.sdlc/orchestrations/<run-id>/feedback/` files as they work. The orchestrator turns actionable observations into `PI` process-improvement proposals in the planning project's ticket system. Proposals start as `Draft` and are excluded from the normal development queue; a human must elect to pursue a proposal before an intake is created, then confirm the requirements and explicitly request implementation before work can begin. Feedback files remain local, and proposals contain sanitized summaries rather than secrets.

## Langfuse and troubleshooting

Langfuse is available at `http://localhost:3037`. The initial login is `factory@localhost.invalid`. To print its generated password on the local machine:

```sh
awk -F= '$1 == "LANGFUSE_INIT_USER_PASSWORD" { print substr($0, index($0, "=") + 1) }' "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env"
```

Keep the state directory and both environment files private: existing database volumes depend on their credentials. If startup reports a missing command, install it and retry; if Langfuse cannot start, check Docker and whether port 3037 is already in use. An incomplete or unsafe state directory is not automatically replaced because it may contain credentials needed by existing data.

The factory captures full prompt, system instruction, model response and tool input/output content through OMP's native OTLP exporter on OMP lanes. This can include source code, secrets and personal data; restrict local machine access and protect backups. OMP and Langfuse may impose payload or content-type limits. Each factory launch generates a `SOFTWARE_FACTORY_RUN_ID` shared by its orchestrators and workers; Langfuse records it in observation metadata as `resourceAttributes.langfuse.trace.metadata.factory_run_id`. Ticket processes also carry `resourceAttributes.langfuse.trace.metadata.ticket_id`. Each ticket orchestrator and worker has a named lifetime span under its dispatch span, with its turns beneath it. Workers replace their process-global OpenTelemetry context manager to preserve that parent; later turns can outlive the dispatch span. The lifetime span ends on clean session shutdown and may not be exported after a crash or forced pane close. Restart existing factory sessions to enable these changes. A lane on Claude Code exports Claude Code's own traces (a beta: one span per prompt and per model call, with usage and Claude Code's cost estimate) and the factory's spans from its lane host. Its model calls are separate traces, joined to the run by the same metadata, and Claude Code adds the signed-in account's e-mail and ids to every span. See [ADR-031](.agent/skills/domain-model/adr/ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md).

Factory telemetry v1 adds structured assignment, review-pair and context-audit records. See the [workflow and read-only query contract](resources/skills/software-development/sdlc-orchestrator/references/telemetry.md). Context audit coverage is partial for direct local file-tool results; absence of a flagged read does not verify isolation.

From an installed project, use `./.software-factory/bin/factory telemetry summary --run "$SOFTWARE_FACTORY_RUN_ID"` for a run summary. Replace `summary` with `reviews` for the Bun review report. Supply `--pages /absolute/path/to/pages.jsonl` for a complete cursor-linked export instead of live local access. The report script is `extensions/factory-trace/report.ts` in source and `.software-factory/extensions/factory-trace/report.ts` after installation. Keep exports private; unknown costs are not zero.

The stack retains data in Docker volumes when stopped. From the project repository, stop it without deleting data with:

```sh
docker compose --project-name software-factory-langfuse --env-file "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env" -f .software-factory/deploy/langfuse/compose.yml down
```

Back up the database and object-storage volumes together with the private state directory before upgrading the pinned images; restore and deletion of volumes are explicit administrative actions. The local Compose stack does not provide high availability or automated backups.
