---
name: project-architecture-design
description: Use when a project has requirements or tickets and needs technical design, a linked implementation handoff, or updates to living architecture docs, contracts, flows, diagrams, or ADRs.
version: 1.1.0
license: MIT
---

# Project Architecture Design

## Overview

Use this skill when a project or application already has related requirements artifacts and needs a software architect to turn those requirements into durable, living technical documentation.

The canonical architecture documentation lives under:

`obsidian-vault/docs/<project>/`

The tickets system remains the source of requirement tracking and delivery status, but it must not become the home for final technical design documents. Tickets may summarize technical implications and must link to the relevant docs pages with Obsidian wikilinks. Architecture docs may link back to source intakes, epics, and tickets for traceability.

Documentation must be proportional: avoid a single mega-document. Prefer a small set of focused, linked pages that match the project size, risk, and change rate.

This skill works with:
- `socratic-requirements-intake` for requirement discovery and ticket creation.
- `project-workspace-bootstrap` for project/tickets workspace initialization.
- `development-log-maintenance` for recording durable workflow or architecture decisions at session close when appropriate.

## Responsibility Boundary

Use this skill to produce and maintain project/app-scope architecture documentation, including:
- module boundaries and responsibilities;
- public/internal interfaces and contracts;
- request, event, data, and operational flows;
- diagrams that explain system structure and behavior;
- architecture decisions and tradeoffs;
- links to implementation locations and related tickets;
- open technical questions that affect design readiness.

Do not use this skill to:
- replace requirements intake, epic writing, or ticket authoring;
- store final technical documentation under `obsidian-vault/tickets-system/`;
- implement code unless the user explicitly asks for implementation after the design work;
- treat tickets as canonical architecture specs.

Boundary rule:
- `obsidian-vault/tickets-system/<project>/...` = requirement and delivery artifacts.
- `obsidian-vault/docs/<project>/...` = final living technical and architecture documentation.
- Tickets link to docs; docs link back to tickets when traceability is useful.
- If the task scope includes implementation handoff or ticket updates, the architect may edit the relevant ticket sections. Otherwise, provide recommended ticket changes instead of modifying tickets.
- `Ready` remains the formal ticket status. `architecture-ready` is only a lightweight handoff condition/checklist result when architecture work applies; it is not a separate ticket status and does not introduce a separate formal status.

## Invocation Criteria

Use when:
- A project/app has one or more related requirements tickets, epics, or intake notes.
- The user asks for software architecture, project design, module design, interface definition, technical docs, diagrams, or ADRs.
- A ticket is ready for implementation but needs technical decomposition or design clarification.
- Multiple tickets describe related capabilities and need one coherent app/project architecture view.
- Existing implementation needs to be documented and cross-referenced from requirements.

Do not use when:
- The request is still vague and needs requirement discovery first; use `socratic-requirements-intake`.
- The project workspace does not exist yet; use `project-workspace-bootstrap` first.
- The user only asks for a small code change with no architecture/documentation impact.
- The desired output is a delivery ticket, not architecture documentation.

## Mandatory Context Load

Before drafting or updating architecture docs, load the relevant context from the target repository.

Always inspect, when present:
1. `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`
2. `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md`
3. `obsidian-vault/tickets-system/OBSIDIAN-USAGE.md`
4. `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`
5. `obsidian-vault/tickets-system/<project>/project.md`
6. Related request intake notes, epics, and tickets under `obsidian-vault/tickets-system/<project>/`
7. Existing architecture docs under `obsidian-vault/docs/<project>/`
8. Relevant source code, package manifests, configuration, schemas, APIs, tests, and deployment files
9. `DEVELOPMENT-LOG.md` when the session may create a durable architecture/workflow decision
10. [Application lifecycle policy](../socratic-requirements-intake/references/application-lifecycle-policy.md), and the project's recorded stage, core outcome and operating boundaries.

Apply the lifecycle policy before extracting drivers or designing contracts, flows and decisions. If the stage is missing, ask the user or user-facing coordinator; never assume POC.

If a required source is missing:
- state what was missing;
- continue with available evidence if the design can still be useful;
- mark assumptions explicitly in the architecture docs;
- ask targeted follow-up questions only for gaps that block a safe design decision.

## Project/App-Scope Architecture Workflow

### Step 1: Identify project scope and source artifacts

Determine:
- project slug used in `tickets-system` and `docs` paths;
- app/system boundary;
- source intake(s), epic(s), and ticket(s);
- implementation repositories or folders involved;
- whether the task is new design, design update, or documentation of existing implementation.

For a bounded design change, inspect the affected code and source requirements, update only the affected living docs, and leave a short linked handoff: scope, relevant design decisions or constraints, implementation locations, and any blocker. Link to existing docs instead of creating new pages when they suffice. Open the contract, flow, or ADR template only for a changed contract, flow, or decision that needs recording. Use the broader steps below where they apply; do not scaffold unrelated docs.

If this task will also scaffold a tickets-system project, verify that its local constitutions support separate ticket and intake counters, as required by the [bootstrap preflight](../project-workspace-bootstrap/SKILL.md#step-2-preflight-validation). If either is missing or incompatible, stop the scaffold before writing directories or metadata and ask the vault owner to reconcile it.

If the project has no docs folder yet, create:
- `obsidian-vault/docs/<project>/`

If the project has no tickets-system folder yet and this architecture task is also creating source requirement artifacts, follow `TICKETS-CONSTITUTION.md` exactly before adding intakes/epics/tickets:
- create `obsidian-vault/tickets-system/<project>/project.md`;
- create `obsidian-vault/tickets-system/<project>/epics/` and `obsidian-vault/tickets-system/<project>/tickets/`;
- initialize `nextTicketNumbers` per configured ticket type and `nextIntakeNumber: 1` separately;
- follow `REQUIREMENTS-CONSTITUTION.md` when filing an intake.

### Step 2: Load requirements and extract architectural drivers

From the related requirements artifacts, extract:
- actors and user journeys;
- functional capabilities;
- non-functional requirements and constraints;
- integration points;
- data ownership and lifecycle needs;
- security, privacy, compliance, reliability, observability, and performance requirements;
- rollout, migration, compatibility, and operational constraints;
- explicit non-goals.

Keep requirement language traceable to the source artifacts. Do not invent constraints without labeling them as assumptions.
Compare related ticket scenarios and the existing implementation. Identify the single implementation owner of each shared behavior or invariant, the contract and evidence needed by dependent tickets, and conflicting writes that must be serialized. Leave cross-ticket verification to an integration checklist; do not expand a ticket merely because another feature shares a component.

Design for the confirmed requirements, safeguards, and Demo contract on its approved target. Keep the replay with the delivery owner; use a verification-only integration checklist when separate approved owners require combined proof. Do not make future architecture or hardening a dependency unless the lifecycle policy classifies it as required now. For work already started without a Demo contract, use its existing confirmed scope and lifecycle safeguards.


### Step 3: Inspect existing implementation and platform context

When code exists, inspect enough implementation to ground the design:
- module/package structure;
- important entry points;
- API routes, events, jobs, CLIs, or UI flows;
- database schemas, migrations, storage, queues, external services;
- test coverage and fixtures;
- deployment/runtime configuration;
- current known gaps or inconsistencies with requirements.

Prefer implementation references as links or paths, not pasted source code.

### Step 4: Define or update the docs structure

Use a docs structure appropriate for the project. Recommended baseline:

```text
obsidian-vault/docs/<project>/
  README.md
  architecture/
    overview.md
    modules.md
    flows.md
  interfaces/
    api-contracts.md
    events.md
    data-models.md
  diagrams/
    system-context.md
    sequence-flows.md
  adr/
    ADR-001-short-title.md
  operations/
    runbook.md
    troubleshooting.md
```

For larger projects, split by domain or capability:

```text
obsidian-vault/docs/<project>/
  README.md
  architecture/overview.md
  architecture/modules/<module-name>.md
  interfaces/<interface-name>.md
  architecture/flows/<flow-name>.md
  diagrams/<diagram-name>.md
  adr/ADR-001-short-title.md
  implementation-references.md
```

Use only the folders needed by the project. Keep docs navigable from `README.md` and link source requirements/tickets from the relevant pages. For small projects, keep only `README.md`, `architecture/overview.md`, and ADRs if decisions exist; for medium projects, add `modules.md`, `flows.md`, `interfaces/`, and `diagrams/` only as needed.

### Step 5: Design modules and responsibilities

Document each major module/component with:
- purpose;
- owned responsibilities;
- explicit non-responsibilities;
- inbound and outbound dependencies;
- data it owns or transforms;
- relevant tickets/requirements;
- implementation path(s), if known;
- open questions or risks.

Prefer cohesive boundaries and simple dependency direction over premature abstraction.

### Step 6: Define interfaces and contracts

For each affected interface, document the relevant items below. Use the [interface contract template](references/templates/interface-contract.template.md) when defining or changing a contract:
- provider and consumers;
- transport/protocol or call boundary;
- request/input shape;
- response/output shape;
- error behavior;
- idempotency, retry, timeout, and versioning expectations;
- security/authorization expectations;
- source requirement/ticket links;
- implementation references.

Interfaces may include APIs, events, internal service boundaries, database contracts, UI-to-backend contracts, CLI contracts, or third-party integrations.

### Step 7: Describe flows and diagrams

Document affected flows in text plus diagrams where helpful. Use the [flow template](references/templates/flow-doc.template.md) when a flow needs documenting; store diagrams in Markdown using Mermaid when possible.

Common diagram types:
- `flowchart` for module relationships or user/system flow;
- `sequenceDiagram` for request/event interactions;
- `stateDiagram-v2` for lifecycle/state transitions;
- `erDiagram` for persistent data relationships.

Each flow should include:
- trigger;
- actors/systems;
- main path;
- failure/edge paths;
- data read/written;
- observability or audit points when relevant;
- requirement/ticket links.

### Step 8: Record decisions and tradeoffs

Use the [ADR template](references/templates/adr.template.md) for durable architecture decisions. Name ADRs with three digits and a kebab-case title, for example `adr/ADR-007-onboarding-checkpoint-storage.md`.

Each decision should include:
- status (`Proposed`, `Accepted`, `Superseded`, or `Rejected`);
- context;
- decision;
- alternatives considered;
- consequences/tradeoffs;
- links to requirements/tickets and implementation references;
- date or session reference when useful.

ADR status discipline:
- Do not hide unresolved decisions as accepted architecture. Mark them as open questions or proposed decisions.
- If an ADR is `Accepted`, all behavior/policy in its Decision section must be accepted.
- Do not mix accepted decisions with proposed sub-policies in the same Accepted ADR.
- Split proposed sub-policies into a separate `Proposed` ADR, or list them as open questions/follow-ups if they are not decided yet.

### Step 9: Link tickets to docs, not docs into tickets-system

When architecture docs are created or updated:
- use the [ticket handoff template](references/templates/ticket-architecture-references.template.md) for affected ticket sections;
- add or recommend wikilinks from related tickets/epics to `docs/<project>/...` pages, for example `[[docs/<project>/architecture/overview]]`;
- update ticket `Architecture References` sections with links to the relevant living docs when editing tickets is in scope;
- update ticket `Implementation Handoff` sections with concise, ticket-specific notes when editing tickets is in scope, recording blockers even when the handoff is not ready;
- keep only short architecture summaries in tickets;
- keep final module/interface/flow/decision documentation in `docs/<project>`;
- ensure docs link back to source intake/epic/ticket artifacts for traceability.

Architecture-ready handoff condition, when applicable:
- relevant docs/ADRs are linked from the ticket via wikilinks;
- decisions needed for implementation are accepted or explicitly marked proposed with known risk;
- every open architecture or behavior-affecting question is classified per ticket as one of:
  - `non-blocking assumption` — safe default implementers may use, with validation path if needed;
  - `proposed decision with known risk` — proposed behavior may proceed only with named risk and owner/review path;
  - `implementation blocker` — work must not start until resolved;
- no behavior-affecting question remains unclassified and no implementation blocker remains; otherwise explicitly mark the handoff not ready and record the blocker or gap without inventing a ticket status;

**POC evidence timing:** distinguish a decision needed before Ready from a proof needed before Done or before enabling a sensitive capability, and from accepted later hardening.
- **Before Ready:** resolve behavior or safety decisions whose absence prevents a safe implementation start. Run the smallest feasibility probe only if its result could change the design or make the core outcome infeasible. Stop repeating component probes once the remaining question requires the integrated service.
- **During delivery:** when the behavior and safe fallback are specified, name the test, owner and gate in the handoff. Missing integrated evidence alone does not block implementation. Required acceptance evidence gates Done for the ticket that owns it; evidence protecting a security or data-loss boundary independently gates enabling the affected capability. Keep that capability off while proving it with controlled fixtures.
- **Later hardening:** automatically defer work that is safe to exclude within the agreed boundaries under the lifecycle policy. Link the follow-up ticket with limitation, evidence, risk, owner and trigger. Do not defer an accepted POC requirement or a safeguard needed by its deployment. A readiness reviewer calling something a blocker must say what cannot safely start and why.
- ticket-specific handoff completeness covers, where relevant:
  - fields/data needed by implementers;
  - behavior-affecting decisions and assumptions;
  - storage/notification adapter stance, or explicit blocker if undecided;
  - audit and permission expectations;
  - metrics/observability expectations;
- ticket-specific handoff notes are concise and do not duplicate living docs.

If the user asks to put final technical docs inside `tickets-system`, refuse that placement and use `obsidian-vault/docs/<project>` instead.

### Step 10: Verify and summarize

Before finishing:
- verify docs paths exist and are under `obsidian-vault/docs/<project>`;
- verify requirement/ticket links are present where relevant;
- verify assumptions and open questions are explicit;
- verify diagrams render as valid Mermaid where practical;
- verify implementation references point to real paths when code exists;
- check Git status;
- for a standalone architecture session, record durable repository decisions using `development-log-maintenance` when project policy allows it. In an orchestration run, send the decision to the orchestrator for its single closure entry instead.

## Output Contract

When producing architecture documentation, return or write docs with these sections as applicable:

1. **Architecture summary**
   - system/app purpose;
   - source requirements/tickets;
   - key constraints and assumptions.

2. **Modules/components**
   - responsibilities;
   - dependencies;
   - owned data or behavior;
   - implementation references.

3. **Interfaces/contracts**
   - provider/consumer;
   - inputs/outputs;
   - errors and operational semantics;
   - security/versioning notes.

4. **Flows**
   - main path;
   - edge/failure paths;
   - Mermaid diagrams when useful.

5. **Decisions**
   - accepted/proposed decisions;
   - alternatives and consequences;
   - ADR links under `adr/`.

6. **Traceability**
   - links from docs to intakes/epics/tickets;
   - links or recommended ticket updates from tickets to docs;
   - implementation path references.

7. **Readiness and gaps**
   - verification results;
   - unresolved questions classified by decision and evidence timing as in Step 9;
   - risks or follow-up work.

When reporting back to the user, include:
- docs created or updated;
- source tickets/requirements used;
- key architecture decisions;
- verification performed;
- any missing context or open questions.

## Common Pitfalls

1. **Putting final architecture docs in `tickets-system`.**
   - Fix: place final technical docs under `obsidian-vault/docs/<project>` and link tickets to them.

2. **Designing from tickets without inspecting existing code.**
   - Fix: load relevant implementation files before documenting modules, interfaces, or implementation references.

3. **Inventing constraints or requirements.**
   - Fix: distinguish sourced requirements from assumptions and open questions.

4. **Creating diagrams without explanatory text.**
   - Fix: pair every diagram with scope, trigger, main path, and edge/failure behavior.

5. **Writing architecture that cannot be traced to requirements.**
   - Fix: link docs back to source intake, epic, or ticket artifacts.

6. **Over-designing before requirements are ready.**
   - Fix: use `socratic-requirements-intake` first when actors, outcomes, constraints, or acceptance criteria are unclear.

7. **Duplicating full ticket content in docs.**
   - Fix: summarize requirement drivers and link to the canonical ticket artifacts.

8. **Treating decisions as final when they are unresolved.**
   - Fix: mark unresolved items as open questions or `Proposed` decisions. In Accepted ADRs, keep only accepted behavior/policy; split proposed sub-policies into separate Proposed ADRs or open questions.

9. **Marking architecture-ready while behavior-affecting questions are vague.**
   - Fix: classify open questions and mark the handoff not ready if an implementation blocker or unclassified behavior-affecting question remains.

10. **Thin implementation handoff that leaves implementers guessing.**
   - Fix: include fields/data, behavior-affecting decisions, storage/notification adapter stance or explicit blocker, audit/permission expectations, and metrics/observability where relevant.

## Verification Checklist

- [ ] Mandatory context was loaded before drafting docs.
- [ ] Final technical docs are under `obsidian-vault/docs/<project>`.
- [ ] No final architecture documentation was placed under `obsidian-vault/tickets-system`.
- [ ] Related intakes, epics, and tickets are linked from docs where relevant.
- [ ] Tickets link to docs or recommended ticket link updates are provided.
- [ ] Ticket doc references use Obsidian wikilinks rather than raw vault paths, except when explaining filesystem placement.
- [ ] Modules have clear responsibilities and non-responsibilities.
- [ ] Interfaces define providers, consumers, inputs, outputs, errors, and operational expectations.
- [ ] Flows include main paths plus edge/failure behavior.
- [ ] Mermaid diagrams are syntactically plausible where diagrams are included.
- [ ] Architecture decisions include context, decision, alternatives, and consequences.
- [ ] Accepted ADRs contain only accepted behavior/policy; proposed sub-policies are split into Proposed ADRs or listed as open questions.
- [ ] Open questions and evidence gaps are classified as in Step 9; no required POC behavior is assigned to later hardening.
- [ ] Implementation handoff completeness covers fields/data, behavior-affecting decisions, storage/notification stance or blockers, audit/permission expectations, and metrics/observability where relevant.
- [ ] Implementation references point to real paths when code exists.
- [ ] Assumptions and open questions are explicit.
- [ ] The workflow remained compatible with `socratic-requirements-intake`, `project-workspace-bootstrap`, and `development-log-maintenance`.
- [ ] `git status --short --branch` was checked before final response.
