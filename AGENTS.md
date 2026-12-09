# Repository guide

This repository contains reusable software-development skills and a local software factory that coordinates OMP agents through Herdr. See [README.md](README.md) for installation, updates, startup, and Langfuse access.

## Where to look

- `skills/software-development/`: canonical skills, with each skill's `SKILL.md` and supporting templates or references.
- `skills/software-development/sdlc-orchestrator/workflow.md`: shared ticket-delivery workflow and review gates used by both SDLC orchestrators. Keep this the single workflow source of truth.
- `skills/software-development/software-factory-orchestrator/SKILL.md`: factory-level intake and ticket coordination.
- `skills/software-development/sdlc-herdr-orchestrator/SKILL.md`: ticket delivery using Herdr; `sdlc-orchestrator/SKILL.md` is the runtime-agnostic entry point.
- `obsidian-vault/tickets-system/`: requirements and ticket constitutions and templates. `obsidian-vault/docs/` contains the project documentation guide.
- `bin/install-software-factory`, `bin/start-software-factory`, and `bin/software-factory-omp`: installation and updates, factory startup, and the OMP telemetry wrapper.
- `extensions/factory-trace/`: Herdr-spawn tools and OpenTelemetry context propagation; `deploy/langfuse/compose.yml` defines local Langfuse.
- `tests/`: installer and wrapper tests; extension tests live in `extensions/factory-trace/`.

## Checks

Run the checks relevant to the changed files:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_factory_install.py'
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_software_factory_omp.py'
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_factory_run_layout.py'
bash -n bin/start-software-factory bin/software-factory-omp
(cd extensions/factory-trace && bun test worker.test.ts ticket.test.ts records.test.ts continuation.test.ts)
```

The installer test for native skill discovery uses OMP when available. The extension tests require its Bun dependencies; install them with `bun install --cwd extensions/factory-trace --frozen-lockfile --ignore-scripts` if needed.

## Operational boundaries

- The factory captures full prompt, model response, and tool content in local Langfuse. Treat telemetry, credentials, and backups as sensitive.
- Herdr workspaces and Git worktrees are organizational boundaries, not security sandboxes. Preserve the workflow's reviewer independence and file-handoff rules.
- Process friction is recorded only when observed, per assignment under `.sdlc/orchestrations/<run-id>/feedback/`. `PI` process-improvement tickets are human-approved proposals, not part of the normal development queue.
- Do not overwrite project data or locally modified installed assets when changing the installer or updater. The installer manages copied assets and native `.omp/skills/` links; see the README for migration behavior.
- Keep local `.sdlc/orchestrations/` run evidence out of commits. Follow the existing Git delivery skill's separate authorization rules for commits, pushes, and PRs.
