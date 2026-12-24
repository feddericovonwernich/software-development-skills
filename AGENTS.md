# Repository guide

This repository holds reusable software-development skills and a local **software factory** that runs them: it coordinates agents on OMP and Claude Code through Herdr, and each seat of the model map names its harness. It is installed into customer projects; this checkout is where the factory is developed. [README.md](README.md) is the human landing page.

Read this file first, then only what your task needs from the table below.

## Rules for every change

- **Judgment stays with people and models; mechanics go into tooling.** Before changing the factory or diagnosing a blocker, read the [Software Factory Engineering Constitution](resources/skills/software-development/software-factory-orchestrator/references/engineering-constitution.md). Enforce invariants and design safe recovery rather than writing longer prompts.
- **Keep the guards in mind on all work, and never weaken or bypass one.** When you fix slop, an agent-made pattern a machine could have refused, add a guard rule in the same change ([deterministic-guards](.agent/skills/deterministic-guards/SKILL.md)).
- **Telemetry is sensitive.** The factory captures full prompts, responses and tool content in local Langfuse. Treat telemetry, credentials and backups as private.
- **Herdr workspaces and Git worktrees are not sandboxes.** Preserve the workflow's reviewer independence and file-handoff rules.
- **Keep run evidence out of commits.** `.sdlc/orchestrations/` and `.sdlc/verifications/` stay local. Commits, pushes and PRs each need their own authorization ([git-workspace-delivery](resources/skills/software-development/git-workspace-delivery/SKILL.md)).
- **Never overwrite project data or locally modified installed assets** when changing the installer or updater. Installed updaters require every guide in `GUIDES` (`src/bin/install-software-factory`), so a guide is never renamed or removed.

## What to read for your task

| Task | Read first |
|---|---|
| Changing factory code, its extension or its scripts | [domain-model](.agent/skills/domain-model/SKILL.md) and its [architecture](.agent/skills/domain-model/references/architecture.md): every rule has one owning aggregate; put new rules there and have every other surface ask it. The code is still migrating: new code goes where the design says, never into a new crossing |
| Designing a workflow transition, and independently before approving changes to authority, recovery, eligibility or publication | [decision-ownership-review](.agent/skills/decision-ownership-review/SKILL.md); include its verdict and equivalent-input evidence in the review, and resolve competing policy implementations before approval |
| Planning, running, resuming or diagnosing a live verification (also after compaction or session replacement) | [software-factory-verification](.agent/skills/software-factory-verification/SKILL.md); work from this checkout, not the customer repository |
| Writing or changing tests, or a guard rule | [tests/README.md](tests/README.md) and [deterministic-guards](.agent/skills/deterministic-guards/SKILL.md) |
| Changing the text agents receive: dispatches, task sheets, hand-off views, launch prompts, the dispatch template | [instruction-evals](.agent/skills/instruction-evals/SKILL.md): measure it on the seats' models |
| Changing the workflow or a factory skill | the [shared workflow](resources/skills/software-development/sdlc-orchestrator/workflow.md), the single source of truth for ticket delivery and review gates |
| Changing what installed lanes read about records and recovery | the [factory guides](resources/docs/README.md). They hold only guides that lanes follow; plans, audits and analyses go in the PR or issue |
| Changing the CLI's modules | the [factorylib map](.agent/skills/domain-model/references/factorylib.md) |
| Changing native tools, hooks or a harness registration | the [factory-trace map](.agent/skills/domain-model/references/factory-trace.md) and ADR-027 to ADR-031 in the [decision records](decisions/README.md) |
| Changing the external verifier | [src/verification/README.md](src/verification/README.md) |
| Changing installation, updates, startup or the model map | [install and update](handbook/install-and-update.md), [harnesses and models](handbook/harnesses.md) and the programs in `src/bin/` |
| Changing how factories run in containers | [ADR-042](decisions/ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md), [ADR-047](decisions/ADR-047-a-project-enters-its-container-with-one-command-and-a-ticket-brought-there-can-start-over.md), [factories in containers](handbook/containers.md) and `src/sandbox/` |
| Changing process feedback or `PI` proposals | the [shared workflow](resources/skills/software-development/sdlc-orchestrator/workflow.md) and [operating the factory](handbook/operations.md#process-feedback): friction is recorded only when observed, and a `PI` proposal waits for a human to elect it |
| Making a decision a reviewer could reasonably have made differently | write an ADR in [decisions/](decisions/README.md) |

## Where things live

| Home | Holds |
|---|---|
| `src/` | Code. `src/bin/` holds only programs and `factorylib/`: `factory` (the JSON CLI), `install-software-factory`, `start-software-factory`, `software-factory-langfuse` (the only program that runs Langfuse and creates its credentials), `software-factory-lane` (the one entry every lane starts through, [ADR-030](decisions/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)), the `software-factory-omp` and `software-factory-claude` launchers, and `factory-verify` (never installed). `src/extensions/factory-trace/` holds the native tools and hooks; `src/verification/` the external verifier; `src/sandbox/` what a factory's container image holds, and `factory-sandbox`, the host's program for those containers ([ADR-042](decisions/ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md), never installed). |
| `resources/` | What installations receive besides code: `skills/software-development/` (the shipped skills), `docs/` (the factory guides), `deploy/` (Langfuse and OMP configuration), `obsidian-vault/` (ticket policies and templates) and `factory-models.json`. |
| `.agent/skills/` | Skills for agents working on this repository, never installed. Linked from `.omp/skills/` and `.claude/skills/` so both harnesses discover them. |
| `handbook/` | Documentation for people installing and operating the factory, never installed. (Not `docs/`: installers treat a top-level `docs/` as the pre-`resources/` layout and refuse the source.) |
| `decisions/` | The architecture decision records (ADRs): why the factory is built the way it is, for anyone changing it. Never installed. |
| `tests/`, `guards/` | The factory's tests, and the deterministic rules with their runner and [history](guards/HISTORY.md). |

Installations keep one flat layout: `src/bin/` installs as `.software-factory/bin/`, `resources/skills/` as `.software-factory/skills/`, `resources/docs/` as `.software-factory/docs/`, `resources/obsidian-vault/` as the project's `obsidian-vault/`, and so on (`SOURCES` in `src/bin/install-software-factory`). The installer also links the shipped skills into the project's `.omp/skills/` and `.claude/skills/`.

## Before you finish

While iterating, run the checks relevant to the changed files (`python3 guards/run.py WORD...` runs the guards and only the matching tests). Before you hand off, run the full `python3 guards/run.py` (the guards, then every Python test) and, for extension changes, `bun test` in `src/extensions/factory-trace/`. CI runs the same checks on every pull request. Details are in [tests/README.md](tests/README.md).
