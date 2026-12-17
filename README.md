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

For the full Linux launcher, also provide Bash, GitHub CLI (`gh`) authenticated with access to this repository for updates, Docker with Compose and a running daemon, Herdr, OMP with a configured model, Bun, OpenSSL, curl, jq, flock, base64 and GNU `stat`.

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

Factory startup models are versioned in [`resources/factory-models.json`](resources/factory-models.json) and installed at `.software-factory/bin/factory-models.json`. The factory orchestrator uses `openai-codex/gpt-6.2-sol`; ticket orchestrators and all architecture seats (authors, revisions and both reviewers) use `openai-codex/gpt-6.1-terra`; other SDLC workers use `openai-codex/gpt-6-luna`. Architecture routing uses the workflow gate, not the pane role. Omit `model` on first ticket launches and structured worker launches. The factory rejects conflicting selections before reservation and applies an authorized worker upgrade from the retry record automatically. Startup fails rather than accepting a different model when the requested one is unavailable. A seat may run on Claude Code instead of OMP: write it as `{"harness": "claude", "model": "claude-haiku-5-5"}` with an exact Claude Code model id (aliases such as `haiku` are refused); a plain string is an OMP model. Every lane starts through `.software-factory/bin/software-factory-lane`, which picks the seat's launcher, and startup requires `claude` only when a seat uses it. A Claude Code lane loads only the project's settings and skills and the factory's tools, never asks for permissions, and needs the project trusted in Claude Code once ([ADR-030](.agent/skills/domain-model/adr/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)).

`retryUpgradeModel` limits new worker escalations. Repairing a dependency or replacing a worker does not reset the objective’s retry budget or lower the retained model. Use [objective inspection](resources/docs/factory-records.md#execution-objectives) to distinguish unfinished work from a ticket blocker. In the coordinator TUI, `/factory-continuity pause` and `/factory-continuity resume` control automatic handoff wakes for that session. A wake requests inspection; it does not accept work or authorize a launch.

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

The factory captures full prompt, system instruction, model response and tool input/output content through OMP's native OTLP exporter. This can include source code, secrets and personal data; restrict local machine access and protect backups. OMP and Langfuse may impose payload or content-type limits. Each factory launch generates a `SOFTWARE_FACTORY_RUN_ID` shared by its orchestrators and workers; Langfuse records it in observation metadata as `resourceAttributes.langfuse.trace.metadata.factory_run_id`. Ticket processes also carry `resourceAttributes.langfuse.trace.metadata.ticket_id`. Each ticket orchestrator and worker has a named lifetime span under its dispatch span, with its turns beneath it. Workers replace their process-global OpenTelemetry context manager to preserve that parent; later turns can outlive the dispatch span. The lifetime span ends on clean session shutdown and may not be exported after a crash or forced pane close. Restart existing factory sessions to enable these changes.

Factory telemetry v1 adds structured assignment, review-pair and context-audit records. See the [workflow and read-only query contract](resources/skills/software-development/sdlc-orchestrator/references/telemetry.md). Context audit coverage is partial for direct local file-tool results; absence of a flagged read does not verify isolation.

From an installed project, use `./.software-factory/bin/factory telemetry summary --run "$SOFTWARE_FACTORY_RUN_ID"` for a run summary. Replace `summary` with `reviews` for the Bun review report. Supply `--pages /absolute/path/to/pages.jsonl` for a complete cursor-linked export instead of live local access. The report script is `extensions/factory-trace/report.ts` in source and `.software-factory/extensions/factory-trace/report.ts` after installation. Keep exports private; unknown costs are not zero.

The stack retains data in Docker volumes when stopped. From the project repository, stop it without deleting data with:

```sh
docker compose --project-name software-factory-langfuse --env-file "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env" -f .software-factory/deploy/langfuse/compose.yml down
```

Back up the database and object-storage volumes together with the private state directory before upgrading the pinned images; restore and deletion of volumes are explicit administrative actions. The local Compose stack does not provide high availability or automated backups.
