---
name: development-log-maintenance
description: Use when closing a work session or making durable project decisions so DEVELOPMENT-LOG.md stays concise, current, and useful as a living project bitácora.
version: 1.0.0
license: MIT
---

# Development Log Maintenance

## Overview

Use this skill to maintain `DEVELOPMENT-LOG.md` as a living project bitácora. The log should capture durable changes and decisions as the project evolves, without becoming a one-off repository analysis report or a duplicate of Git history.

The goal is a lightweight narrative that lets a future human or agent understand:

- what changed;
- why it changed;
- what decision was made;
- what validation was performed;
- what remains open.

## When to Use

Use this skill before closing a work session when any of the following happened:

- repository files changed;
- architecture, workflow, requirements, tickets, skills, or branching decisions were made;
- an open question in `DEVELOPMENT-LOG.md` was answered;
- project artifacts were created, removed, renamed, or materially restructured;
- a user explicitly asks to update the log or record a decision.

Do not use it for:

- purely exploratory analysis that produced no durable decision;
- transient command output;
- raw Git diffs or exhaustive commit listings;
- private credentials, tokens, or secrets.

## Required Context

Before editing the log, inspect:

1. `DEVELOPMENT-LOG.md`
2. `git status --short --branch`
3. Relevant changed files or decisions from the current session
4. If needed, recent Git history for context, but only summarize what matters

## Entry Rules

A good entry is short but specific. Prefer this structure:

```md
### YYYY-MM-DD — Short decision/change title

Context:
- Why this change or decision was needed.

Cambios:
- Files or areas touched.
- New convention, behavior, or artifact.

Decisiones:
- Decision made and rationale.

Validación:
- What was checked, run, or reviewed.

Pendiente:
- Follow-ups, open questions, or debt.
```

Rules:

- Write in the project’s working language. In this repo, Spanish is preferred for the bitácora.
- Group related commits/actions into one decision-oriented entry.
- Reference concrete paths when useful.
- Keep analysis metadata out unless it explains a permanent decision.
- Do not copy full command output; summarize the result.
- Move answered questions out of `Pendientes / preguntas abiertas` or rewrite them as decisions.
- Keep the latest open questions actionable.

## Maintenance Workflow

1. Read the current `DEVELOPMENT-LOG.md`.
2. Identify whether the session produced durable changes or decisions.
3. If yes, add or update one concise entry under `## Nuevas entradas`.
4. Update `## Pendientes / preguntas abiertas`:
   - remove resolved questions;
   - add new follow-ups;
   - rewrite vague questions into actionable next steps.
5. Verify that the log did not become a repository analysis dump.
6. Check Git status and mention the log change in the session summary.

## What Belongs in the Log

Good examples:

- “Decidimos mergear `feat/requirements-constitution` a `main` once ready.”
- “Agregamos `.idea/` a `.gitignore` para evitar estado local de IDE.”
- “Creamos `AGENTS.md` para hacer obligatorio actualizar el development log antes de cerrar sesiones con cambios.”
- “La fuente canónica de skills vive en `skills/software-development/`.”

Bad examples:

- Full `git status` output copied verbatim.
- Full line counts from a one-time repository inspection.
- Long lists of every file in the repo.
- Raw terminal logs.
- Credentials or tokens.

## Verification Checklist

Before finishing:

- [ ] `DEVELOPMENT-LOG.md` contains a concise entry if there were durable changes.
- [ ] The entry explains context, changes, decisions, validation, and pending items where relevant.
- [ ] Resolved open questions were removed or converted into decisions.
- [ ] No one-time analysis metadata was added unless it explains a permanent decision.
- [ ] No secrets or credentials were written.
- [ ] `git status --short --branch` was checked.
