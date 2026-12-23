---
name: development-log-maintenance
description: Use when closing a work session or making durable project decisions so the project's development log stays concise, current, and useful as a living project bitácora.
version: 1.0.0
license: MIT
---

# Development Log Maintenance

Maintain the project's development log as a concise living project bitácora, not a duplicate of Git history. Use this skill before closing a session with repository changes or durable decisions, or when asked to record one. Skip purely exploratory work and transient output.

## Factory CLI

`factory` means `.software-factory/bin/factory` from the project root, or `<factory-source>/src/bin/factory` from a source checkout. Put `--root ROOT` before the domain. Responses are JSON `{ok, violations, judgment_required, data}`; exit codes are 0 (no violations), 1 (validation/runtime failure), and 2 (usage error). `factory git inspect` reports repository state; it does not edit the log or replace narrative judgment.

```sh
factory --root "$PWD" project log SLUG
factory --root "$PWD" git inspect
```

`project log` answers where the log goes: the place the project declares, or the one log it already has. Add `--checkout PATH` when the change is made in another repository than the vault. When it answers `undecided`, read the project's rules about its structure, such as a layout check, its agent guide and its README, and choose a place they accept. Then propose `developmentLog: PATH` for `project.md`, which the owner decides. Never create the file where a check of the project refuses it.

Use actual Git history only when context requires it; summarize decisions, not commits or command output. For linked architecture docs in `obsidian-vault/docs/<slug>`, `factory --root "$PWD" docs validate SLUG` checks structure and links; it does not validate this log's narrative.

## Maintain the log

Read the log, inspect relevant changed files and decisions, and check current branch/worktree state with `factory git inspect` (or `git status --short --branch`). Add or update one concise entry under `## Nuevas entradas`; update `## Pendientes / preguntas abiertas` by resolving answered questions and making remaining actions concrete. Write in the project's working language; Spanish is preferred here.

```md
### YYYY-MM-DD — Short decision/change title

Context:
- Why this was needed.

Cambios:
- Relevant paths and behavior.

Decisiones:
- Decision and rationale.

Validación:
- Checks actually run, or “not run” with reason.

Pendiente:
- Actionable open work, if any.
```

Record what changed, why, the decision, actual validation, and unresolved work. Keep it durable and brief. Do not paste full diffs, exhaustive commit lists, transient output, secrets, or analysis metadata that has no lasting value. Do not claim checks passed unless observed.
