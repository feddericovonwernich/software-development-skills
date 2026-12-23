---
name: project-workspace-bootstrap
description: Use when a new tickets-system project needs both an implementation workspace and an Obsidian project scaffold before requirements intake.
version: 1.0.0
license: MIT
---

# Project Workspace Bootstrap

Initialize a new project in two locations: an implementation folder outside Obsidian and a project scaffold under `obsidian-vault/tickets-system/`. Follow `TICKETS-CONSTITUTION.md`, `REQUIREMENTS-CONSTITUTION.md`, and `OBSIDIAN-USAGE.md`; they govern schemas, allocation and links.

## Use

Use only when the tickets-system project is new. The implementation directory may already exist. Do not rerun bootstrap to update an existing tickets-system project or create individual artifacts; use the intake and ticket workflows.

Required: lowercase kebab-case project slug, project name, unique uppercase-alphanumeric project key, existing writable workspace root outside the vault, and ticket types. Require at least one ordinary `epic` and one `ticket` type. `R` is reserved for Request Intake; include `PI: {name: Process Improvement, level: ticket}`. Initialize counters separately: `nextTicketNumbers` for configured non-`R` types and `nextIntakeNumber`.

## Factory CLI

In examples, `factory` means `.software-factory/bin/factory` from the project root or `<factory-source>/src/bin/factory` from source. Invoke that path directly; do not assume it is on `PATH`. Put `--root ROOT` before the domain. Commands return JSON with `ok`, `violations`, `judgment_required`, and `data`; exit codes are 0 (no violations), 1 (failure/violations), and 2 (usage). `ok` reports structural success, not user approval.

## Workflow

1. Read the governing policies. Establish the workspace root and planning repository; both roots must already exist and be writable. Never put implementation assets inside the vault.
2. Validate names, key uniqueness, types, counters, roots and destinations. `project check` is read-only and verifies bootstrap preconditions:

   ```sh
   factory --root "$ROOT" project check SLUG --key KEY --name NAME --workspace /absolute/workspace/root [--workspace-slug SLUG] [--types '{"E":{"name":"Epic","level":"epic"},"T":{"name":"Task","level":"ticket"}}'] [--reuse /absolute/existing/workspace/project]
   ```

   `--types` is a JSON object. With `--workspace`, destinations must be distinct strict descendants of their roots. The tickets-system destination must be new. Reuse an existing implementation folder only after explicit user approval for that exact directory; reject symlinks and non-directories. Do not alter a reused folder.

   For a single repository, if the user explicitly approves the planning checkout itself as the implementation directory, use `--reuse-root` instead of `--workspace`, `--workspace-slug` and `--reuse` for both commands. No separate planning worktree or implementation folder is needed. `workspaceSlug` is the actual checkout directory name, even if it is not kebab-case. The tickets-system `SLUG` still must be lowercase kebab-case.

   ```sh
   factory --root "$ROOT" project check SLUG --key KEY --name NAME --reuse-root
   ```
3. Check that no project already uses the key and that the vault policies support separate intake and per-type ticket counters. If policies are incompatible, stop before writing either scaffold and ask the vault owner to reconcile them. Never overwrite installer-preserved policy files.
4. Only after preflight and any required reuse approval, run the matching `project init` command with the same arguments:

   ```sh
   factory --root "$ROOT" project init SLUG --key KEY --name NAME --workspace /absolute/workspace/root [--workspace-slug SLUG] [--types JSON] [--reuse /absolute/approved/workspace/project]
   ```

   For the approved single-repository case, run `factory --root "$ROOT" project init SLUG --key KEY --name NAME --reuse-root`. Keep any `--types` argument from preflight.

   The CLI repeats preflight, creates a workspace folder only when not reusing one, creates `epics/` and `tickets/`, and atomically publishes `project.md` without replacement. On failure, inspect its reported cleanup and remaining paths before retrying; never claim a partial scaffold succeeded or remove user data.

   If `factory runtime harnesses` lists `claude` and the implementation workspace is a separate repository, report that the user must trust it once in Claude Code (run `claude` there and accept the dialog) before its first ticket launch. Unattended lanes cannot answer the trust dialog; never edit Claude Code's configuration to trust it. Skip this where `/run/software-factory/identity` exists: in a factory's container the lane's launcher records the trust.
5. Use `factory --root "$ROOT" project inspect SLUG` to inspect schema and any recorded Application Lifecycle. Confirm the output against the requested key, types, and separate counters. After intake establishes them, record the application's stage, core outcome and operating boundaries in `project.md` under `Application Lifecycle`. If stage or lifecycle context is missing, ask; never assume POC or invent values.
6. Continue with `socratic-requirements-intake`. Request Intake comes before Ready downstream artifacts. Follow both constitutions for all IDs and status decisions.

For an existing project that lacks `PI`, do not rerun bootstrap or pre-register it. Route a sanitized process-improvement proposal to the designated coordinator; the allocator checks prerequisites. On conflict, retain the proposal unnumbered and report the blocker.

## Completion report

Report project slug/key/types, preflight result, created paths or cleanup leftovers, and next step (intake first). Do not describe `project check` or `project inspect` as semantic approval.
