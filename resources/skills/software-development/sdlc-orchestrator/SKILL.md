---
name: sdlc-orchestrator
description: Use when one or more confirmed requirements tickets are Ready for implementation, or when resuming In Progress or Blocked ticket delivery.
version: 1.0.0
license: MIT
---

# SDLC Orchestrator

For a **read-only ticket readiness question**, identify `PLANNING` as the checkout containing `obsidian-vault/`, not the vault or its projects directory. `SLUG` is the exact case-sensitive project directory under `obsidian-vault/tickets-system/`, not the ticket's project key. If the slug is ambiguous, match the ticket's project key against project `project.md` metadata and use it only when exactly one project matches. A routing error is not a readiness blocker.

From the planning checkout, first run only:

```sh
.software-factory/bin/factory --root . ticket validate SLUG ID
.software-factory/bin/factory --root . project inspect SLUG
```

For a source checkout use `<factory-source>/src/bin/factory` instead; from elsewhere pass the planning checkout as `--root PLANNING`.

For dispatched delivery, use the assigned executable and `factory --root WORKTREE run inspect RECORD` first. Route operations by the returned [checkout access map](references/run-layout.md#checkout-access), not by the current directory. Use only the assigned factory pin, never standalone initialization or binding.

On a decisive structural violation, stop and report the specific blocker; do not claim an exhaustive review or load the full workflow just to provide that negative answer. A successful check never establishes readiness, approval or authorization.

For a positive readiness judgment, full delivery, resume or any mutation, first load and follow the complete [shared SDLC workflow](workflow.md), its required policies and source context, including preflight, dispatch and review contracts, light and full paths, special gates and closure. Resolve its template and reference links relative to that document.

From the project root, `factory` means `.software-factory/bin/factory`, or `<factory-source>/src/bin/factory` for a source checkout; it is not assumed to be on `PATH`. Place `--root ROOT` before the domain. JSON responses contain `ok`, `violations`, `judgment_required`, and `data`; exits are 0 for success, 1 for violations or operational failure, and 2 for usage. Independently resolve judgments; success is not authorization or proof.

Use the available runtime's delegation facilities or capable people for the roles in the workflow. Establish staffing, independence, fresh context, authorized access and attribution before starting; do not assume a particular task tool. If the runtime cannot satisfy a required capability, follow the workflow's preflight or Blocked Gate. For Herdr-managed agents use [sdlc-herdr-orchestrator](../sdlc-herdr-orchestrator/SKILL.md) instead.
