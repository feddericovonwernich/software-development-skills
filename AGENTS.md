# Repository guide

This repository contains reusable software-development skills and a local software factory that coordinates OMP agents through Herdr. See [README.md](README.md) for installation, updates, startup, and Langfuse access.

Before changing the factory or diagnosing a blocker, read the [Software Factory Engineering Constitution](skills/software-development/software-factory-orchestrator/references/engineering-constitution.md). Keep judgment with people and models. Move repeatable mechanics into shared tooling, enforce invariants and design safe recovery rather than relying on longer prompts.

**External verifier:** before planning, conducting, resuming or diagnosing live factory verification, always load [software-factory-verification](skills/factory-maintenance/software-factory-verification/SKILL.md), including after compaction or session replacement. Work from this development checkout, not the customer repository.

## Where to look

- `skills/software-development/`: canonical skills, with each skill's `SKILL.md` and supporting templates or references.
- `skills/software-development/sdlc-orchestrator/workflow.md`: shared ticket-delivery workflow and review gates used by both SDLC orchestrators. Keep this the single workflow source of truth.
- `skills/software-development/software-factory-orchestrator/SKILL.md`: factory-level intake and ticket coordination.
- `skills/software-development/sdlc-herdr-orchestrator/SKILL.md`: ticket delivery using Herdr; `sdlc-orchestrator/SKILL.md` is the runtime-agnostic entry point.
- `obsidian-vault/tickets-system/`: requirements and ticket constitutions and templates. `obsidian-vault/docs/` contains the project documentation guide.
- `bin/install-software-factory`, `bin/start-software-factory`, and `bin/software-factory-omp`: installation and updates, factory startup, and the OMP telemetry wrapper.
- `extensions/factory-trace/`: Herdr-spawn tools and OpenTelemetry context propagation. `deploy/` holds the configuration the installer ships with them: `deploy/langfuse/compose.yml` defines local Langfuse, and `deploy/omp/` holds the OMP wrapper's telemetry and fresh-reviewer overlays. `bin/` holds only programs, `factorylib/` and `factory-models.json`.
- `bin/factory` and `bin/factorylib/`: JSON CLI and command modules. Use `./bin/factory --root CHECKOUT …` in source or `./.software-factory/bin/factory --root CHECKOUT …` after installation. Keep `bin/factory-run-layout` authoritative for pinned run paths.
  - `factorylib/commands.py` maps each `factory` command to its module. A public module in a domain package is a command named after it; `_`-prefixed modules are shared internals.
  - Domain packages: `planning/` (projects, intakes, tickets, questions, docs), `delivery/` (runs, rounds, dispatches, assignments, scheduling, writer authority), `handoffs/` (artifacts, evidence, submissions, publication, accepted handoffs), `review/` (bindings, gates, verdicts, closure), `recovery/` (objectives, retries, holds, continuity, resets, orphaned work) and `integrations/` (Herdr runtime, OMP upgrades, Git, telemetry).
  - The top level holds only shared foundations: `core.py` (results, failures, `HOME`), `_layout.py` and `_records.py`. Resolve factory files from `core.HOME`, not `__file__` depth. Installed updaters require `factorylib/core.py` to stay at this path.
- [Closure checks](docs/factory-closure.md) and [handoff records](docs/factory-records.md) are installed under `.software-factory/docs/`. `docs/` holds only guides the installer ships; plans and audits belong in their PR or issue. Structural success never substitutes for judgment or authorization.
- `tests/`: Python CLI, workflow, installation and wrapper tests, in one package per factorylib domain (`tests/delivery/test_dispatch.py` tests `factorylib/delivery`'s `dispatch` command) plus `cli/` for entry points and the installer, `harness/` for the test harness and `verify/` for `factory-verify`. Shared fixtures and helpers live in `tests/support/`; test modules import from there, never from each other, and resolve repository paths from `support.ROOT`. Extension tests and the review report (`report.ts`) live in `extensions/factory-trace/`.
- `bin/factory-verify` and `verification/`: the external verifier, never installed. The exercise framework (`core`, `exercise`, `live`, `delivery`, `acceptance`, `report`, `controlled`) sits at the top of `verification/`; live scenarios, each registered in `exercise.SCENARIOS`, live in `verification/scenarios/`, and offline generators of historical predecessor state in `verification/fixtures/`. Shared helpers live in `processes.py` (Git, Herdr and other commands) and `qualify.py` (checks that a run qualifies); a module uses only another module's public names.
- `guards/`: deterministic rules that keep slop out of tests and factory code, the runner that enforces them, and [their history](guards/HISTORY.md).

## Decision ownership gate

Before designing a workflow transition and independently before approving changes to authority, recovery, eligibility or publication, load [decision-ownership-review](skills/factory-maintenance/decision-ownership-review/SKILL.md). Include its verdict and equivalent-input evidence in the review. Resolve competing policy implementations before approval.

## Deterministic guards

On all work in this repository, keep [deterministic-guards](skills/factory-maintenance/deterministic-guards/SKILL.md) in mind. When you fix slop, an agent-made pattern a machine could have refused, add a guard rule in `guards/rules/` in the same change and record it in [guards/HISTORY.md](guards/HISTORY.md). Never weaken or bypass a guard to make a change pass.

## Checks

From the source root with Python 3.11+ and PyYAML, run the checks relevant to the changed files. `guards/run.py` checks the guard rules, then runs the Python tests in parallel, slowest first; pass words to run only tests whose id contains one (a file, class or test name):

```sh
python3 guards/run.py
python3 guards/run.py review.test_closure delivery
bash -n bin/start-software-factory
bash -n bin/software-factory-omp
(cd extensions/factory-trace && bun test)
```

CI (`.github/workflows/tests.yml`) runs the same checks on every pull request and every push to `main`, on Python 3.11 and 3.12.

`tests/` holds the tests of the factory itself; `python3 -m unittest discover -s tests -p 'test_*.py'` still runs them serially, without the guards. `guards/` holds every deterministic rule and its tooling: the runner, the rules (`guards/rules/tests/` for how tests are written, `guards/rules/code/` for factory code), their tests (`guards/tests/`) and [their history](guards/HISTORY.md). A breach fails the run, names the rule and says how to comply. The rules tests most often meet:

- No real `bin/factory` processes. Call the CLI through `tests/support/factory_process.py`: `factory_process.run` behaves like `subprocess.run` but runs `bin/factory` (or an installed copy) inside the test process, several times faster, and `factory_process.routed(module)` sends a helper module's calls through it. Calls from other threads already use real processes. Where the process is the subject, declare it with `@process_policy.real_processes(reason)`, for `entry-point`, `concurrency`, `crash-injection` or `equivalence`.
- No installed `herdr`, `omp`, `docker`, `gh` or `curl`: put a stub first on `PATH` in a temporary directory, or declare `@process_policy.external_tools(name, reason=...)`.
- At most 200 CLI calls per test, or a declared `@process_policy.cli_budget(calls, reason=...)`.

Declarations go on the test method or its class (`from guards.rules.tests import process_policy`). `FACTORY_TESTS_SUBPROCESS=1 python3 guards/run.py` runs every call as a real process to cross-check both modes.

The installer test for native skill discovery uses OMP when available. The extension tests require its Bun dependencies; install them with `bun install --cwd extensions/factory-trace --frozen-lockfile --ignore-scripts` if needed.

## Operational boundaries

- The factory captures full prompt, model response, and tool content in local Langfuse. Treat telemetry, credentials, and backups as sensitive.
- Herdr workspaces and Git worktrees are organizational boundaries, not security sandboxes. Preserve the workflow's reviewer independence and file-handoff rules.
- Process friction is recorded only when observed, per assignment under `.sdlc/orchestrations/<run-id>/feedback/`. `PI` process-improvement tickets are human-approved proposals, not part of the normal development queue.
- Do not overwrite project data or locally modified installed assets when changing the installer or updater. The installer manages copied assets and native `.omp/skills/` links; see the README for migration behavior.
- Keep local `.sdlc/orchestrations/` run evidence out of commits. Follow the existing Git delivery skill's separate authorization rules for commits, pushes, and PRs.
