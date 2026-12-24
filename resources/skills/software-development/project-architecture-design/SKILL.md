---
name: project-architecture-design
description: Use when a project has requirements or tickets and needs technical design, a linked implementation handoff, or updates to living architecture docs, contracts, flows, diagrams or ADRs.
version: 1.1.0
license: MIT
---

# Project Architecture Design

Turn confirmed project requirements into proportional, traceable living architecture documentation. Canonical technical docs belong under `obsidian-vault/docs/<project>/`; `obsidian-vault/tickets-system/` remains the requirements and delivery source. Tickets link to docs and may summarize implications; docs link back to requirements.

## Use and boundaries

Use for project/app architecture, module and interface design, flows, ADRs, or documenting existing implementation. Use `socratic-requirements-intake` first when scope, actors, outcomes or constraints remain unclear; use `project-workspace-bootstrap` if the project workspace does not exist. Do not replace intake or ticket authoring, place final architecture docs in tickets-system, or implement code unless explicitly requested. When ticket edits are outside scope, recommend concise ticket links and handoff updates instead.
If the user asks for final technical docs inside `tickets-system`, refuse that placement and use `obsidian-vault/docs/<project>/`.


`architecture-ready` is a lightweight handoff condition, not a ticket status. `Ready` remains the formal status.

## Factory CLI

In examples, `factory` means `.software-factory/bin/factory` from the project root or `<factory-source>/src/bin/factory` from source. Invoke that path directly; do not assume it is on `PATH`. Put `--root ROOT` before the domain. Commands return JSON with `ok`, `violations`, `judgment_required`, and `data`; exit codes are 0 (no violations), 1 (failure/violations), and 2 (usage). Structural success is not architectural approval.

## Load and verify source context

Before design, inspect when present:
- `REQUIREMENTS-CONSTITUTION.md`, `TICKETS-CONSTITUTION.md`, `OBSIDIAN-USAGE.md`, `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`;
- project metadata, related intakes, epics and tickets, and existing `docs/<project>` pages;
- relevant source, manifests, configuration, schemas, APIs, tests and deployment files;
- the development log, where `factory project log SLUG` says, when work may create a durable decision;
- the application lifecycle policy and the project's recorded stage, core outcome and operating boundaries.

Use the CLI for deterministic inspection; read its full JSON envelope and preserve human judgment:

```sh
factory --root "$ROOT" project inspect SLUG
factory --root "$ROOT" intake validate SLUG CONFIRMED-INTAKE-ID
factory --root "$ROOT" ticket validate SLUG READY-TICKET-ID
factory --root "$ROOT" docs validate SLUG
```

Run intake/ticket checks only where their lifecycle preconditions apply. `docs validate` checks document kinds, required headings, links and implementation references; preserve the template’s `kind` frontmatter. For separate checkouts use repeatable `--implementation-root api=/absolute/service` and write references as `api:src/file` in Implementation References. Unqualified references use the planning checkout; unknown kinds require judgment. These commands are read-only and do not establish requirement coverage, semantic correctness or architecture approval. Resolve reported violations and assess every `judgment_required` item. If lifecycle stage is missing, ask the user/coordinator; never assume POC. If required sources are missing, state the gap, label assumptions and continue only where safe.

For a bounded update, inspect the affected code and requirements, change only relevant living docs, and leave a short linked handoff. Reuse existing pages; open `references/templates/interface-contract.template.md`, `flow-doc.template.md`, or `adr.template.md` only for a changed contract, flow or decision. Do not scaffold unrelated docs. Small projects usually need a README, overview and only necessary ADRs; add modules, flows, interfaces and diagrams only when the scope warrants them. If the work also creates a tickets-system project, verify both constitutions support separate ticket/intake counters before writing any directories or metadata; stop and ask the vault owner to reconcile incompatible policies.


## Design workflow

1. **Scope and drivers.** Identify project slug, system boundary, source intake/epic/tickets, implementation repositories and whether this is new design, an update, or documentation. Extract actors/journeys, capabilities, constraints, integrations, data ownership/lifecycle, security/privacy, reliability, observability, performance, rollout/migration, non-goals and evidence timing. Keep each driver traceable; label assumptions.
2. **Ground in implementation.** Inspect relevant entry points, modules, APIs/events/jobs/CLIs, schemas/storage/external services, tests and runtime/deployment configuration. Cite paths rather than copying source. Compare implementation and sibling ticket scenarios; assign one owner to each shared behavior/invariant, and identify dependencies, evidence and conflicting writes that need serialization.
3. **Design only what the confirmed scope needs.** Follow lifecycle safeguards and the approved Demo contract. Keep replay with the delivery owner; use a verification-only checklist for combined proof where ownership requires it. Do not make future hardening a dependency unless policy says it is required now. For started work without a Demo contract, retain its confirmed scope and safeguards.
4. **Write focused docs.** Keep pages navigable and link requirements. Avoid a mega-document and speculative folders. For each module record purpose, responsibilities/non-responsibilities, dependencies, owned data/behavior, tickets and implementation paths. Use the interface template when changing a contract; capture provider/consumers, input/output, errors, idempotency/retry/timeout/versioning, security and source links. Use the flow template when needed; record trigger, actors, main/failure paths, data, observability and requirement links. Use Mermaid where it clarifies behavior.
5. **Record decisions honestly.** Use `references/templates/adr.template.md` for durable decisions, with status (`Proposed`, `Accepted`, `Superseded` or `Rejected`), context, decision, alternatives, consequences, traceability and implementation references. Keep accepted ADRs limited to accepted behavior; mark unresolved decisions Proposed/open, or split them into a separate Proposed ADR. Never present unresolved policy as accepted.
6. **Link the handoff.** Use `references/templates/ticket-architecture-references.template.md` when updating tickets. Link tickets to `[[docs/<project>/...]]`; docs link to intake/epic/ticket sources. Keep ticket summaries short and living docs canonical. If editing ticket handoff, include behavior decisions, assumptions, fields/data, storage/notification stance or blocker, audit/permissions, and metrics/observability where relevant.

## Readiness and POC evidence

For each ticket, classify every behavior-affecting open question as:
- **non-blocking assumption** — safe default and validation path;
- **proposed decision with known risk** — may proceed only with named risk, owner and review path;
- **implementation blocker** — work cannot safely start until resolved.

No unclassified question or implementation blocker remains at architecture-ready. A claimed blocker must name what cannot safely start and why. Distinguish:
- **Before Ready:** resolve decisions necessary for safe implementation. Run a small feasibility probe only if its result could change design or core feasibility; stop repeating component probes once the uncertainty requires the integrated service.
- **During delivery:** when behavior and safe fallback are specified, name evidence, owner and gate. Missing integrated evidence alone does not block implementation. Required acceptance evidence gates Done for its owning ticket; a security/data-loss safeguard may independently gate enabling a capability. Keep it off while proving with controlled fixtures.
- **Later hardening:** defer only work safe within agreed boundaries. Link a follow-up with limitation, evidence, risk, owner and trigger. Never defer accepted POC behavior or safeguards needed by deployment.

## Completion

Run `factory --root "$ROOT" docs validate SLUG` after edits. Confirm docs stay under `obsidian-vault/docs/<project>`, links and implementation references resolve, assumptions/questions are explicit, and diagrams are plausible. Treat CLI violations as structural findings and judgments as human review, not automatic gates. Follow project policy for a standalone durable decision; during an orchestration, send it to the orchestrator's single closure entry.

When reporting, include an architecture summary; source requirements; modules, interfaces and flows created/updated; accepted/proposed decisions; traceability; verification; and readiness gaps/open questions as applicable. For each ticket handoff, keep blockers classified and state what cannot safely start. Record no new accepted policy from an unresolved assumption.

## Quality checks

- No final technical docs in tickets-system; no duplicate ticket content or untraceable decisions.
- Inspect existing code before describing it; never invent requirements or constraints.
- Diagrams have explanatory text and include relevant edge/failure behavior.
- Accepted ADRs contain only accepted behavior; unresolved sub-policies remain Proposed/open.
- Ticket links use Obsidian wikilinks; assumptions, blockers, evidence timing and safety boundaries are explicit.
