# Repository guide

This repository contains reusable software-development skills and a local software factory that coordinates OMP and Claude Code agents through Herdr; each seat of the model map names its harness. See [README.md](README.md) for installation, updates, startup, and Langfuse access.

Before changing the factory or diagnosing a blocker, read the [Software Factory Engineering Constitution](resources/skills/software-development/software-factory-orchestrator/references/engineering-constitution.md). Keep judgment with people and models. Move repeatable mechanics into shared tooling, enforce invariants and design safe recovery rather than relying on longer prompts.

**External verifier:** before planning, conducting, resuming or diagnosing live factory verification, always load [software-factory-verification](.agent/skills/software-factory-verification/SKILL.md), including after compaction or session replacement. Work from this development checkout, not the customer repository.

## Where to look

The repository has four homes: `src/` for code, `resources/` for what installations receive besides code, `.agent/skills/` for skills that only serve agents working on this repository, and `tests/` and `guards/` for checks. Installations keep one flat layout: `src/bin/` installs as `.software-factory/bin/`, `resources/skills/` as `.software-factory/skills/`, `resources/obsidian-vault/` as the project's `obsidian-vault/`, and so on (`SOURCES` in `src/bin/install-software-factory`).

- `resources/skills/software-development/`: canonical skills, with each skill's `SKILL.md` and supporting templates or references. Every installation receives them.
- `resources/skills/software-development/sdlc-orchestrator/workflow.md`: shared ticket-delivery workflow and review gates used by both SDLC orchestrators. Keep this the single workflow source of truth.
- `resources/skills/software-development/software-factory-orchestrator/SKILL.md`: factory-level intake and ticket coordination.
- `resources/skills/software-development/sdlc-herdr-orchestrator/SKILL.md`: ticket delivery using Herdr; `sdlc-orchestrator/SKILL.md` is the runtime-agnostic entry point.
- `resources/obsidian-vault/tickets-system/`: requirements and ticket constitutions and templates. `resources/obsidian-vault/docs/` contains the project documentation guide.
- `resources/deploy/`: configuration the installer ships: `langfuse/compose.yml` defines local Langfuse, and `omp/` holds the OMP wrapper's telemetry and fresh-reviewer overlays. `resources/factory-models.json` holds the startup and retry models, installed at `.software-factory/bin/factory-models.json`; a seat is an OMP `provider/model` string or `{"harness", "model"}`, and only `factory runtime lane` and `factory runtime harnesses` (`src/bin/factorylib/cli/_lanes.py`) read it ([ADR-030](.agent/skills/domain-model/adr/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)).
- `.agent/skills/`: skills for agents working on this repository, never installed: [software-factory-verification](.agent/skills/software-factory-verification/SKILL.md), [decision-ownership-review](.agent/skills/decision-ownership-review/SKILL.md), [deterministic-guards](.agent/skills/deterministic-guards/SKILL.md) and [domain-model](.agent/skills/domain-model/SKILL.md). Each is linked from `.omp/skills/` so OMP sessions here discover it; the repository links none for Claude Code, so a Claude Code session here reads them by path.
- `src/bin/install-software-factory`, `src/bin/start-software-factory`, `src/bin/software-factory-lane`, `src/bin/software-factory-omp`, and `src/bin/software-factory-claude`: installation and updates, factory startup, the neutral lane entry point, and the OMP and Claude Code launchers. Every lane (the spawn tools, the ticket spawn, the upgrade resume, startup) starts `software-factory-lane`, which asks `factory runtime lane` for the seat's harness and execs that harness's launcher ([ADR-030](.agent/skills/domain-model/adr/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)). `src/bin/` holds only programs and `factorylib/`.
- `src/extensions/factory-trace/`: the native tools and session hooks (Herdr spawns, guards, OpenTelemetry context propagation). `core/` holds them harness-neutral; `omp/` registers them on OMP, and `index.ts` is the entry OMP loads ([ADR-028](.agent/skills/domain-model/adr/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md)). `claude/` registers them on Claude Code: `mcp.ts` is the lane host, the MCP server that holds the core for the session, and `hook.ts` the hook client that forwards each hook event to it. `factory runtime claude-lane` writes a lane's settings and MCP configuration, and the host writes the lane's session receipt ([ADR-029](.agent/skills/domain-model/adr/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md)). Claude Code exports its own GenAI spans; the lane host exports the factory's (`core/export.ts`), and the telemetry readers count both ([ADR-031](.agent/skills/domain-model/adr/ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md)).
- `src/bin/factory` and `src/bin/factorylib/`: JSON CLI and command modules. `factorylib/runtime/` holds the adapters: Herdr, Git, telemetry, and the native-session harness port (`_harness.py`) with its OMP and Claude Code adapters (`_omp.py`, `_claude.py`, [ADR-027](.agent/skills/domain-model/adr/ADR-027-native-sessions-run-behind-a-harness-port.md)). Use `./src/bin/factory --root CHECKOUT …` in source or `./.software-factory/bin/factory --root CHECKOUT …` after installation. Keep `src/bin/factory-run-layout` authoritative for pinned run paths.
  - `factorylib/commands.py` maps each `factory` command to its module. A public module in a domain package is a command named after it; `_`-prefixed modules are shared internals.
  - Packages follow the [domain model](.agent/skills/domain-model/references/architecture.md): `planning/` (vault records), `delivery/<aggregate>/` (records and pure decisions of assignment, retry, gate and ticket) and `cli/` (one module per command, with `_` modules for the application code commands share).
  - The top level holds only shared foundations: `core.py` (results, failures, `HOME`, `resource`), `_layout.py` and `_records.py`. Resolve code from `core.HOME`, not `__file__` depth, and shipped resources with `core.resource('skills/…')`, which finds them in an installation and in a checkout. The bash scripts use `$resources` and `$models`, the extension `resources` and `models`. Installed updaters require `factorylib/core.py` to stay at this path.
- [Closure checks](resources/docs/factory-closure.md) and [handoff records](resources/docs/factory-records.md) are installed under `.software-factory/docs/`. `resources/docs/` holds only guides the installer ships; plans and audits belong in their PR or issue. Structural success never substitutes for judgment or authorization.
- `tests/`: Python CLI, workflow, installation and wrapper tests, in one package per factorylib domain (`tests/delivery/test_dispatch.py` tests `factorylib/delivery`'s `dispatch` command) plus `cli/` for entry points and the installer, `harness/` for the test harness and `verify/` for `factory-verify`. Shared fixtures and helpers live in `tests/support/`; test modules import from there, never from each other, and resolve repository paths from `support.ROOT`. Extension tests live beside the module they test under `src/extensions/factory-trace/` (`core/`, `omp/`, `claude/`); the review report (`report.ts`) stays at its root.
- `src/bin/factory-verify` and `src/verification/`: the external verifier, never installed. The exercise framework (`core`, `exercise`, `live`, `delivery`, `acceptance`, `report`, `controlled`) sits at the top of `src/verification/`; live scenarios, each registered in `exercise.SCENARIOS`, live in `scenarios/`, and offline generators of historical predecessor state in `fixtures/`. Shared helpers live in `processes.py` (Git, Herdr and other commands) and `qualify.py` (checks that a run qualifies); a module uses only another module's public names.
- `guards/`: deterministic rules that keep slop out of tests and factory code, the runner that enforces them, and [their history](guards/HISTORY.md).

## Domain model

Before changing factory code, its extension or its scripts, load [domain-model](.agent/skills/domain-model/SKILL.md) and read its [architecture](.agent/skills/domain-model/references/architecture.md). Every record and workflow decision has one owning aggregate; put new rules there and have every other surface ask it. The code is migrating to that design step by step; new code goes where the design says, never into a new crossing.

## Decision ownership gate

Before designing a workflow transition and independently before approving changes to authority, recovery, eligibility or publication, load [decision-ownership-review](.agent/skills/decision-ownership-review/SKILL.md). Include its verdict and equivalent-input evidence in the review. Resolve competing policy implementations before approval.

## Deterministic guards

On all work in this repository, keep [deterministic-guards](.agent/skills/deterministic-guards/SKILL.md) in mind. When you fix slop, an agent-made pattern a machine could have refused, add a guard rule in `guards/rules/` in the same change and record it in [guards/HISTORY.md](guards/HISTORY.md). Never weaken or bypass a guard to make a change pass.

## Checks

From the source root with Python 3.11+ and PyYAML, run the checks relevant to the changed files. `guards/run.py` checks the guard rules, then runs the Python tests in parallel, slowest first; pass words to run only tests whose id contains one (a file, class or test name):

```sh
python3 guards/run.py
python3 guards/run.py delivery.test_closure planning
bash -n src/bin/start-software-factory
bash -n src/bin/software-factory-omp
bash -n src/bin/software-factory-claude
bash -n src/bin/software-factory-lane
(cd src/extensions/factory-trace && bun test)
```

CI (`.github/workflows/tests.yml`) runs the same checks on every pull request and every push to `main`, on Python 3.11 and 3.12.

`tests/` holds the tests of the factory itself; `PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py'` still runs them serially, without the guards. `guards/` holds every deterministic rule and its tooling: the runner, the rules (`guards/rules/tests/` for how tests are written, `guards/rules/code/` for factory code), their tests (`guards/tests/`), [their history](guards/HISTORY.md). A breach fails the run, names the rule and says how to comply. The rules tests most often meet:

- No real `src/bin/factory` processes. Call the CLI through `tests/support/factory_process.py`: `factory_process.run` behaves like `subprocess.run` but runs `src/bin/factory` (or an installed copy) inside the test process, several times faster, and `factory_process.routed(module)` sends a helper module's calls through it. Calls from other threads already use real processes. Where the process is the subject, declare it with `@process_policy.real_processes(reason)`, for `entry-point`, `concurrency`, `crash-injection` or `equivalence`.
- No installed `herdr`, `omp`, `docker`, `gh` or `curl`: put a stub first on `PATH` in a temporary directory, or declare `@process_policy.external_tools(name, reason=...)`.
- At most 200 CLI calls per test, or a declared `@process_policy.cli_budget(calls, reason=...)`.

Declarations go on the test method or its class (`from guards.rules.tests import process_policy`). `FACTORY_TESTS_SUBPROCESS=1 python3 guards/run.py` runs every call as a real process to cross-check both modes.

The installer test for native skill discovery uses OMP when available. The extension tests require its Bun dependencies; install them with `bun install --cwd src/extensions/factory-trace --frozen-lockfile --ignore-scripts` if needed.

## Operational boundaries

- The factory captures full prompt, model response, and tool content in local Langfuse. Treat telemetry, credentials, and backups as sensitive.
- Herdr workspaces and Git worktrees are organizational boundaries, not security sandboxes. Preserve the workflow's reviewer independence and file-handoff rules.
- Process friction is recorded only when observed, per assignment under `.sdlc/orchestrations/<run-id>/feedback/`. `PI` process-improvement tickets are human-approved proposals, not part of the normal development queue.
- Do not overwrite project data or locally modified installed assets when changing the installer or updater. The installer manages copied assets and native `.omp/skills/` links; see the README for migration behavior.
- Keep local `.sdlc/orchestrations/` run evidence out of commits. Follow the existing Git delivery skill's separate authorization rules for commits, pushes, and PRs.
