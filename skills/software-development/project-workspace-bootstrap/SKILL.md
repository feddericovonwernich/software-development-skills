---
name: project-workspace-bootstrap
description: Use when a new tickets-system project needs both an implementation workspace and an Obsidian project scaffold before requirements intake.
version: 1.0.0
license: MIT
---

# Project Workspace Bootstrap

## Overview

Use this skill to initialize a new project in two places:
1) Workspace project root (outside Obsidian) for implementation assets
2) `obsidian-vault/tickets-system/` for intake, epic, and ticket artifacts

This keeps delivery artifacts and working project files bootstrapped together.

This skill implements the `Adding a New Project` rules from `TICKETS-CONSTITUTION.md` and adds practical validation checks to prevent key collisions and malformed metadata.

## When to Use

Use when:
- A new project does not yet exist under workspace root and/or `obsidian-vault/tickets-system/`
- You need workspace root + `project.md` + `epics/` + `tickets/` scaffold before requirements work begins
- Team members need a reproducible, policy-aligned bootstrap flow

Do NOT use when:
- The project folder already exists and only needs updates
- You are creating individual artifacts (use intake/epic/ticket templates directly)

## Required Inputs

- `project_slug` (folder name, kebab-case)
- `project_name` (human-readable name for `project.md`)
- `project_key` (short uppercase identifier, e.g. `ONB`)
- `ticket_types` (map of type code => `{name, level}`)
- `workspace_projects_root` (absolute path where implementation project folders live, outside Obsidian)
- `workspace_project_slug` (folder name to create under `workspace_projects_root`; default: same as `project_slug`)

Minimum ticket types recommended:
- `E` with `level: epic`
- `T` with `level: ticket`
- `PI` with `name: Process Improvement` and `level: ticket` (required; reserved for process-improvement proposals)

## Bootstrap Workflow

### Step 1: Load governing docs
Read:
- `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/OBSIDIAN-USAGE.md`

Purpose:
- TICKETS-CONSTITUTION defines project structure, metadata schema, and the single-writer numbering policy
- REQUIREMENTS-CONSTITUTION defines intake-first requirements policy
- OBSIDIAN-USAGE defines note/link formatting conventions

### Step 2: Preflight validation
Before creating anything:
1. Apply the workspace slug default, then require **both** `project_slug` and `workspace_project_slug` to fully match `^[a-z0-9]+(?:-[a-z0-9]+)*$`. Reject invalid values rather than silently rewriting them.
2. Resolve both configured roots to existing writable directories. Resolve each prospective destination, including symlinks and any missing final component, and check that it is a strict descendant of its own resolved root using path components, not a string prefix. The destinations must be distinct.
3. The tickets-system project destination must be new. Reuse an existing implementation folder only with explicit user approval for that exact directory. Reject symlink destinations (including broken links) and non-directory entries; never modify an approved reused directory during scaffold creation.
4. Require an uppercase alphanumeric `project_key` (recommended 2–6 characters), and verify no existing `project.md` uses it.
5. Require at least one `level: epic` and one `level: ticket`; every level must be exactly `epic` or `ticket`.
6. Add the reserved `PI: {name: Process Improvement, level: ticket}` mapping if absent. Reject a conflicting requested `PI` mapping rather than overwriting it.
7. Reserve `R` for Request Intake IDs; do not configure it as a new ticket type. Initialize every accepted filing code, including custom codes, in the counter map.
8. Verify that the target vault's governing ticket and requirements policies support `nextTicketNumbers` and `nextIntakeNumber` in their respective roles. If either is missing or incompatible, stop before writing either scaffold and ask the vault owner to reconcile it; do not overwrite installer-preserved policies or fall back to a legacy schema.

If any check fails, stop without creating either location and report what needs correction or approval.

### Step 3: Create project structure
Prepare and validate the complete `project.md` content before creating either directory. Create the implementation directory first, unless reuse was approved. Then create the new tickets-system project directory and its `epics/` and `tickets/` children. Use directory creation that fails if a new destination already exists; do not treat a directory that appeared after preflight as approved reuse.

Track each directory successfully created by this attempt. On failure, first clean up any staging file created by this attempt, then remove newly created directories in reverse order using empty-directory removal only. Skip paths whose identity changed or cannot be verified. Never remove published files, existing or populated directories, or replacement entries. Report the failure, cleanup and remaining paths. If anything remains, ask the project owner to reconcile it before retrying; do not report a partial scaffold as successful.

### Step 4: Create `project.md`
Write the validated content to an exclusively created staging file beside `obsidian-vault/tickets-system/<project_slug>/project.md`. Publish it with an atomic no-overwrite operation (for example, create a hard link from the completed staging file to `project.md`), then remove the staging file. If no atomic no-overwrite operation is available or publishing fails, use the failure cleanup; do not fall back to a direct partial write.

Schema:
```yaml
---
name: <Full Project Name>
projectKey: <SHORT>
ticketTypes:
  E:
    name: Epic
    level: epic
  T:
    name: Task
    level: ticket
  PI:
    name: Process Improvement
    level: ticket
nextTicketNumbers:
  E: 1
  T: 1
  PI: 1
nextIntakeNumber: 1
---
```

For subsequent epic/ticket numbering, follow the single-writer policy in `TICKETS-CONSTITUTION.md`.
After intake establishes them, record the application's stage, core outcome and operating boundaries in `project.md` as a concise `Application Lifecycle` body section, following the [application lifecycle policy](../socratic-requirements-intake/references/application-lifecycle-policy.md). Do not invent values or silently assign a stage to existing projects; intake asks the user when it is missing.


### Step 5: Verify bootstrap
Confirm:
- Workspace root folder exists (`<workspace_projects_root>/<workspace_project_slug>`)
- Tickets folder tree exists (`project`, `epics`, `tickets`)
- `project.md` parses and contains required keys
- `projectKey` and `ticketTypes` match requested values plus the required `PI` mapping
- `nextTicketNumbers` contains exactly the configured filing codes, each initialized to `1`; `nextIntakeNumber` is independently `1`; no legacy ticket scalar is present

### Step 6: Optional first artifacts
For an existing project that lacks `PI`, do not rerun bootstrap or register the type in advance. Route proposal drafts to the designated coordinator; the allocation procedure in `TICKETS-CONSTITUTION.md` checks prerequisites before any registration. On a conflict or failed preflight, retain unnumbered proposals and report the blocker.
After successful bootstrap, use `socratic-requirements-intake` for any requested first intake or derived drafts. Follow `REQUIREMENTS-CONSTITUTION.md` for intake IDs and `TICKETS-CONSTITUTION.md` for ticket numbers.

## Execution Template (agent output)

When bootstrapping, report in this structure:
1. Input summary (`project_slug`, `project_key`, types)
2. Validation results
3. Files/folders created; on failure, cleanup results and paths left behind
4. Final `project.md` content on success
5. Next actions (intake first, then derived epics/tickets)

## Common Pitfalls

1. Reusing an existing `projectKey`.
Fix: Search all `project.md` files first and enforce uniqueness.

2. Missing epic or ticket level in `ticketTypes`.
Fix: Require at least one `epic` and one `ticket` type code.

3. Lowercase or ambiguous `projectKey`.
Fix: Validate the identifier as uppercase alphanumeric before writing; reject invalid input.

4. Skipping a filing code's counter or copying the legacy shared counter into a new project.
Fix: Initialize every configured filing code to `1` in `nextTicketNumbers` as defined by `TICKETS-CONSTITUTION.md`.

5. Marking downstream artifacts `Ready` before intake confirmation.
Fix: Follow the confirmed intake gate in `REQUIREMENTS-CONSTITUTION.md`.

## Verification Checklist

- [ ] Constitution docs were read before changes
- [ ] Both slugs passed validation and both destinations resolve within their respective roots
- [ ] Tickets-system project is new; implementation folder is new or its reuse was explicitly approved
- [ ] `project_key` is unique across all project metadata
- [ ] Workspace root folder created or approved for reuse
- [ ] `epics/` and `tickets/` directories created
- [ ] `project.md` written with valid frontmatter
- [ ] `ticketTypes` includes at least one `epic` and one `ticket` level and the reserved `PI` mapping
- [ ] `nextTicketNumbers` initialized to `1` for every configured filing code and `nextIntakeNumber` initialized separately to `1`
- [ ] Follow-up path is intake-first (Request Intake before Ready epics/tickets)
