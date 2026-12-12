# Software Factory — Skills determinism audit

## 1. Executive summary

**The repository is using LLMs to perform a significant amount of work that conventional software could perform more reliably.**

The biggest opportunity is not replacing the skills themselves. It is removing the mechanical responsibilities embedded within them, particularly around orchestration, artifact management, validation, and state management.

I audited all nine canonical skills, their shared SDLC workflow, supporting templates, governing constitutions, and existing automation.

### Overall classification

| Classification | Responsibility groups | Estimated proportion |
|---|---:|---:|
| Deterministic | 39 | 40% |
| Hybrid | 32 | 33% |
| LLM-dependent | 26 | 27% |
| **Total** | **97** | **100%** |

That means **73% of the identified responsibilities contain some opportunity for deterministic automation**, including the fully deterministic ones.

My architectural estimate is that we could ultimately move approximately **50–60% of the procedural workload** out of the LLM, without sacrificing the reasoning capabilities or quality gates that the factory currently provides.

This is an estimate of responsibilities, not measured token consumption or execution time.

### Main findings

- None of the nine skills should be eliminated entirely.
- Several could become substantially thinner.
- The orchestration skills offer the greatest recurring savings.
- Workspace bootstrap is the strongest candidate for straightforward CLI extraction.
- Requirements and architecture should remain reasoning-centric.
- The repository already contains the beginnings of the deterministic execution layer we need.
- A considerable amount of context is spent teaching models how to maintain consistency that software could enforce directly.

---

## 2. Audit methodology

I classified responsibilities rather than counting lines of Markdown. A single paragraph describing an allocation algorithm can represent more mechanical work than an entire page of architecture guidance.

Each responsibility was assigned one of three categories:

| Category | Classification test |
|---|---|
| **D — Deterministic** | Given explicit inputs and observable state, can software produce the correct result without interpretation? |
| **H — Hybrid** | Does part of the operation require judgment, while execution, recording, or validation follows predictable rules? |
| **L — LLM-dependent** | Does the operation require contextual interpretation, reasoning about consequences, or resolving ambiguity? |

For example, deciding whether a ticket is ready for implementation is not a single responsibility.

| Operation | Category |
|---|---|
| Parse ticket frontmatter | D |
| Verify filename matches ticket ID | D |
| Resolve the source intake link | D |
| Check that confirmation evidence exists | D |
| Determine whether confirmation covers the intended scope | L |
| Evaluate whether acceptance criteria are sufficiently precise | L |
| Apply the resulting status transition | D |
| Determine whether an unresolved dependency should block delivery | H |

The percentages below are rounded, equal-weight estimates based on responsibility groups. Shared SDLC responsibilities are counted once, under `sdlc-orchestrator`, rather than duplicated under the Herdr adapter.

Existing automation is included in the classification but distinguished from opportunities for new implementation.

---

## 3. Skill-by-skill results

| Skill | Deterministic | Hybrid | LLM-dependent |
|---|---:|---:|---:|
| `project-workspace-bootstrap` | 63% | 25% | 12% |
| `sdlc-herdr-orchestrator`¹ | 57% | 43% | 0% |
| `software-factory-orchestrator` | 42% | 33% | 25% |
| `sdlc-orchestrator` | 40% | 33% | 27% |
| `analyzing-factory-telemetry` | 40% | 30% | 30% |
| `socratic-requirements-intake` | 38% | 31% | 31% |
| `git-workspace-delivery` | 38% | 37% | 25% |
| `development-log-maintenance` | 33% | 17% | 50% |
| `project-architecture-design` | 27% | 40% | 33% |

¹ The Herdr-specific adapter only. Its substantive delivery reasoning belongs to the shared SDLC workflow.

The important distinction is that **automation potential and implementation priority are not the same thing**. Bootstrap has the highest deterministic proportion, but orchestration is executed much more frequently.

---

# 4. Detailed audit

## 4.1. Project Workspace Bootstrap

**Automation potential: Very high**

Source: [project-workspace-bootstrap/SKILL.md](../skills/software-development/project-workspace-bootstrap/SKILL.md)

This skill is effectively a filesystem provisioning program written in natural language.

### Deterministic responsibilities

- Validate project slugs against regular expressions.
- Validate project keys and uniqueness.
- Resolve and validate filesystem destinations.
- Reject symlinks, invalid destinations, and collisions.
- Validate ticket type definitions.
- Register reserved ticket types.
- Initialize independent numbering counters.
- Create directories and project metadata.
- Publish files atomically without overwriting.
- Clean up failed creation attempts safely.
- Verify the resulting scaffold.

The strongest example is the [preflight and creation procedure](../skills/software-development/project-workspace-bootstrap/SKILL.md#step-2-preflight-validation). It specifies filesystem algorithms, failure handling, atomic publication, and rollback behavior.

These are software engineering requirements, not reasoning tasks.

### What should remain with the LLM

- Determine whether the user needs a new project or an existing project updated.
- Establish missing project information.
- Interpret compatibility problems with customized governing policies.
- Obtain explicit approval before reusing an existing workspace.

### Proposed extraction

```bash
factory project check \
  --slug ordering-service \
  --key ORD \
  --workspace /projects

factory project init \
  --slug ordering-service \
  --name "Ordering Service" \
  --key ORD \
  --workspace /projects
```

The CLI should own the entire filesystem transaction, including cleanup and verification.

The skill would become an input-gathering and exception-handling interface.

**Recommendation:** Excellent first implementation candidate for validating the extraction approach with limited architectural risk.

---

## 4.2. Socratic Requirements Intake

**Automation potential: Medium**

Source: [socratic-requirements-intake/SKILL.md](../skills/software-development/socratic-requirements-intake/SKILL.md)

This is one of the skills where an LLM provides the most legitimate value. Its conversational and interpretive responsibilities should be protected.

However, it also makes the model responsible for substantial administrative work.

### Deterministic responsibilities

- Locate governing documents and templates.
- Parse project metadata.
- Allocate intake identifiers.
- Allocate epic and ticket identifiers.
- Validate numbering modes and counters.
- Create notes from templates.
- Validate required fields.
- Validate frontmatter statuses.
- Resolve backlinks.
- Validate epic relationships.
- Check structural Gherkin requirements.
- Register provenance metadata.

Relevant governing documents:

- [Requirements Constitution](../obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md)
- [Tickets Constitution](../obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md)

### Hybrid responsibilities

| Responsibility | LLM contribution | Deterministic contribution |
|---|---|---|
| Requirements completeness | Identify missing meaning | Identify missing fields |
| Decomposition | Decide coherent delivery boundaries | Validate relationships |
| Confirmation | Interpret what the user confirmed | Record evidence and enforce state rules |
| Ownership | Identify overlapping behaviors | Detect duplicate declared ownership |
| Deferrals | Determine whether deferral is safe | Create and link follow-up artifacts |
| Demo contract | Define meaningful observable outcome | Validate required contract fields |

### What should remain with the LLM

- Socratic questioning.
- Problem framing.
- Identifying hidden constraints.
- Interpreting intent.
- Resolving ambiguity.
- Determining scope.
- Choosing appropriate acceptance criteria.
- Deciding whether requirements are meaningful and testable.
- Distinguishing explicit confirmation from an assumption.

### Proposed extraction

```bash
factory intake create --project ORD
factory intake validate ORD-R-001

factory ticket create --project ORD --type T
factory ticket validate ORD-T-001
factory ticket readiness ORD-T-001
```

A readiness command should report structural failures and outstanding semantic decisions separately.

For example:

```json
{
  "ticket": "ORD-T-001",
  "structural_checks": "passed",
  "source_intake": "ORD-R-001",
  "confirmation_evidence_present": true,
  "judgment_required": [
    "confirmation_scope",
    "acceptance_quality",
    "behavior_ownership"
  ]
}
```

This prevents a structurally valid but substantively inadequate ticket from being automatically approved.

**Recommendation:** Extract artifact management and validation, not the intake conversation.

---

## 4.3. Project Architecture Design

**Automation potential: Medium-low for core reasoning; high for structural validation**

Source: [project-architecture-design/SKILL.md](../skills/software-development/project-architecture-design/SKILL.md)

This skill should remain one of the primary consumers of model reasoning.

Its actual purpose is to make technical decisions across incomplete information, conflicting constraints, and existing implementation realities.

### Deterministic responsibilities

- Discover existing architecture documentation.
- Locate required source artifacts.
- Validate documentation placement.
- Resolve Obsidian links.
- Generate documents from existing templates.
- Validate mandatory sections.
- Validate supported decision classifications.
- Check implementation-reference existence.
- Validate diagram syntax where tooling is available.
- Detect missing requirement-to-document references.

The repository already provides six [architecture templates](../skills/software-development/project-architecture-design/references/templates/).

### Hybrid responsibilities

| Responsibility | Mechanizable portion |
|---|---|
| Architecture coverage | Detect requirements without references |
| Interface contracts | Check mandatory sections and fields |
| Flow documentation | Check documented paths and diagram syntax |
| ADR maintenance | Validate status and references |
| Implementation handoff | Validate required classifications |
| Evidence sequencing | Verify owners, milestones and recorded dependencies |

### What should remain with the LLM

- Architecture boundaries.
- Module responsibilities.
- Interface design.
- Tradeoff analysis.
- Consistency models.
- Failure behavior.
- Technology selection.
- Architectural drift analysis.
- Determining what deserves documentation.
- Identifying genuine implementation blockers.

### Proposed extraction

```bash
factory docs inspect --project ORD
factory docs create --kind adr
factory docs validate --project ORD
factory docs coverage ORD-T-001
```

I would avoid generating a fixed documentation tree automatically. The existing skill intentionally encourages architecture documentation proportional to the project.

A validator should enforce the structure of documents that were deemed necessary, not force every project to produce every document type.

**Recommendation:** Provide inspection, scaffolding, and linting tools. Preserve architectural judgment.

---

## 4.4. Git Workspace Delivery

**Automation potential: High**

Source: [git-workspace-delivery/SKILL.md](../skills/software-development/git-workspace-delivery/SKILL.md)

This skill combines Git operations, authorization policy, repository topology, and delivery decisions.

There is no reason for the model to repeatedly reconstruct Git state and evaluate every mechanical branch of this policy.

### Deterministic responsibilities

- Discover repository roots.
- Identify current branches and revisions.
- Inspect staged, unstaged, and untracked changes.
- Inspect worktrees.
- Verify agreed base revisions.
- Determine whether checkpoints are empty.
- Verify scoped file changes.
- Exclude local orchestration evidence.
- Compare approved intake content against the planning base.
- Report local, pushed, and PR states separately.

An especially good extraction candidate is the planning PR rule: approved intake content must be present on the planning base, without requiring the original commit to be an ancestor because squash and rebase merges may replace it.

That is a precise, testable algorithm.

### Hybrid responsibilities

- Determine whether a separate worktree is necessary.
- Determine whether planning requires an independent PR.
- Select applicable milestone checkpoints.
- Determine compliance with RED and GREEN publication rules.
- Verify that outgoing changes remain within approved scope.
- Assemble a PR description.

### What should remain with the LLM or user

- Interpret authorization.
- Determine whether changes belong to the requested scope.
- Resolve unrelated or conflicting edits.
- Decide what constitutes a coherent delivery branch.
- Explain publication blockers.
- Obtain explicit authorization for publication.

### Proposed extraction

```bash
factory git inspect
factory git preflight ORD-T-001
factory git planning-check ORD-T-001
factory git checkpoint-check --milestone tests
factory git delivery-check ORD-T-001
```

I would begin with read-only operations.

Authorized mutating operations could follow, but commit, push, and PR creation must continue to have separate authorization boundaries.

**Recommendation:** Automate Git inspection and policy evaluation first. Never turn implementation authorization into implicit publication authorization.

---

## 4.5. Development Log Maintenance

**Automation potential: Low**

Source: [development-log-maintenance/SKILL.md](../skills/software-development/development-log-maintenance/SKILL.md)

The purpose of this skill is specifically to produce insight that Git history cannot provide.

### Deterministic responsibilities

- Locate the development log.
- Gather changed paths and branch state.
- Locate existing open questions.
- Generate the date and preferred entry structure.
- Insert an approved entry into the correct section.

### Hybrid responsibilities

- Associate changed files with relevant existing decisions.
- Maintain the open-questions section after decisions are made.
- Detect potentially missing information in an entry.

### What should remain with the LLM

- Determine whether anything durable happened.
- Explain why a decision was made.
- Summarize multiple changes coherently.
- Distinguish transient activity from valuable project knowledge.
- Identify genuinely unresolved questions.
- Produce a concise narrative in the project's preferred language.

### Proposed extraction

Potentially:

```bash
factory log context
factory log append --file entry.md
```

However, I would not prioritize a dedicated CLI command for this skill. Existing Git tools and simple document editing already cover most of its mechanical needs.

**Recommendation:** Leave mostly unchanged. Avoid building tooling whose maintenance costs exceed its benefits.

---

## 4.6. SDLC Orchestrator

**Automation potential: Very high — highest strategic priority**

Sources:

- [sdlc-orchestrator/SKILL.md](../skills/software-development/sdlc-orchestrator/SKILL.md)
- [Shared workflow](../skills/software-development/sdlc-orchestrator/workflow.md)
- [Orchestration templates](../skills/software-development/sdlc-orchestrator/templates/)

This is the biggest opportunity in the repository.

The shared workflow is approximately **58 KB of procedural instructions**, before loading its references, templates, and related skills.

It is effectively a workflow engine specification expressed in Markdown.

The LLM currently has to act as:

- Delivery manager.
- State machine.
- Artifact registry.
- Evidence tracker.
- Workflow validator.
- Review coordinator.
- Retry accountant.
- Authorization checker.
- Technical decision-maker.

Only some of those roles inherently require model intelligence.

### Deterministic responsibilities

| Domain | Operations |
|---|---|
| Ticket intake | Parse metadata, validate IDs, statuses, links and checklists |
| Run management | Establish run identity, paths and layout |
| Artifact management | Generate filenames, calculate hashes and retain originals |
| Dispatch | Allocate assignment IDs, rounds, attempts and destinations |
| Review | Validate expected seats, verdict enums and binding identity |
| State management | Apply permitted transitions after prerequisites are met |
| Retries | Count attempts, preserve history and enforce declared limits |
| Closure | Collect evidence references, current revisions and approval records |
| Provenance | Capture producer build and source revision |
| Reporting | Populate known report fields from existing records |

### Hybrid responsibilities

| Responsibility | LLM decides | Tool enforces |
|---|---|---|
| Light versus full | Risk and scope | Applicable workflow requirements |
| Review routing | What decision requires review | Required seat count and eligibility |
| Evidence | Whether evidence proves the behavior | Integrity, revision and completeness of declared evidence |
| Retry | Whether the root cause is materially different | Attempt counters and escalation limits |
| Blocking | Whether an impediment is durable | Legal status transition and required records |
| Change impact | Which decisions were affected | Invalidate mismatched bindings |
| Closure | Whether intended behavior was delivered | All declared gates and checks are present |

### What should remain with the LLM

- Assessing actual implementation risk.
- Determining the smallest safe proof.
- Evaluating execution boundaries.
- Determining whether evidence proves what it claims.
- Adjudicating disputed findings.
- Diagnosing repeated failures.
- Deciding whether architecture drift occurred.
- Determining whether an approved test is incorrect.
- Identifying a materially different recovery strategy.
- Reasoning about uncertain external effects.

### Example: review approval

The current [handoff contract](../skills/software-development/sdlc-orchestrator/workflow.md#dispatch-receive-validate) requires checking:

- Assignment identity.
- Attempt identity.
- Writer.
- Destination.
- Artifact revision.
- Evidence digests.
- Review decision.
- Review status.
- Required independent approvals.

Much of this should be a deterministic operation.

```bash
factory review check \
  --ticket ORD-T-001 \
  --gate code \
  --round 2
```

Illustrative output:

```json
{
  "gate": "code",
  "round": 2,
  "ready_to_advance": false,
  "seats": {
    "contextual-a": "approved",
    "fresh-b": "stale_binding"
  },
  "violations": [
    {
      "code": "REVIEW_BINDING_MISMATCH",
      "seat": "fresh-b"
    }
  ]
}
```

The model should not need to manually compare multiple SHA-256 strings to discover this.

It should spend its reasoning on why the binding changed, whether the underlying decision was affected, and what corrective action is appropriate.

### Example: retry management

The existing workflow specifies:

- Stop equivalent dispatches after two consecutive stalls.
- Permit one targeted upgraded attempt per unresolved prerequisite.
- Preserve counts across resume and replacement.

These are deterministic limits once the unresolved prerequisite has been identified.

The model should diagnose the prerequisite. Software should maintain the count.

### Proposed extraction

```bash
factory run init
factory run inspect
factory run resume-check

factory round create
factory dispatch prepare
factory handoff validate

factory evidence capture
factory evidence verify

factory review check
factory gate check
factory retry inspect
factory closure check
```

**Recommendation:** This is where I would invest most of the engineering effort. Extract mechanical orchestration progressively, beginning with artifact and handoff validation.

---

## 4.7. SDLC Herdr Orchestrator

**Automation potential: Very high**

Source: [sdlc-herdr-orchestrator/SKILL.md](../skills/software-development/sdlc-herdr-orchestrator/SKILL.md)

The Herdr-specific skill is primarily a runtime adapter.

That is a strong signal that most of its responsibilities should eventually belong to executable integration code.

### Deterministic responsibilities

- Check Herdr prerequisites.
- Resolve delivery pins.
- Verify run and ticket identifiers.
- Generate valid worker names.
- Map assignment roles to Herdr roles.
- Resolve dispatch destinations.
- Register launch attempts.
- Record pane and workspace identities.
- Validate contextual reviewer session identity.
- Maintain reservation and settlement records.
- Verify selected models.
- Inspect worker lifecycle state.

### Hybrid responsibilities

- Determine whether a stalled agent can safely be replaced.
- Decide whether contextual history remains appropriate.
- Determine whether a pane is safe to retire.
- Diagnose ambiguous submission.
- Select an authorized recovery path.

### Existing automation

This skill is particularly interesting because the repository already implements much of the correct architecture:

- [factory-trace/index.ts](../extensions/factory-trace/index.ts)
- [factory-trace/continuation.ts](../extensions/factory-trace/continuation.ts)

Existing tools include:

- `herdr_spawn`
- `herdr_ticket_spawn`
- `herdr_review_continue`
- `factory_bind_delivery`
- `factory_telemetry`

The extension already handles operations such as dispatch reservation, delivery-pin verification, workspace creation, trace propagation, and contextual-review continuity.

The remaining opportunity is to stop requiring the model to manually assemble and repeatedly reconcile low-level fields that the extension already knows or can derive.

For example, instead of exposing every dispatch parameter independently, the runtime could consume a verified assignment record and derive the necessary launch fields.

**Recommendation:** Extend the current integration rather than building another independent Herdr abstraction.

---

## 4.8. Software Factory Orchestrator

**Automation potential: Very high — second-highest strategic priority**

Source: [software-factory-orchestrator/SKILL.md](../skills/software-development/software-factory-orchestrator/SKILL.md)

This skill mixes genuine delivery coordination with deterministic scheduling and bookkeeping.

### Deterministic responsibilities

- Establish run identity.
- Maintain the factory index.
- Create and validate ownership locks.
- Allocate ticket attempts.
- Generate dispatch and outcome destinations.
- Maintain question sequence numbers.
- Enforce concurrency limits.
- Exclude process-improvement proposals from normal scheduling.
- Resolve declared dependencies.
- Detect overlapping declared write paths.
- Track active assignments.
- Verify original handoff digests.
- Maintain replay holds.
- Reconcile recorded launch claims.
- Preserve attempts across resume.

### Hybrid responsibilities

| Responsibility | Deterministic portion | Reasoning portion |
|---|---|---|
| Scheduling | Dependency graph and capacity | Whether work is genuinely independent |
| Write conflicts | Path overlap | Shared behavioral and external effects |
| Intake | Validate recorded confirmation | Interpret scope |
| Replay | Track attempts and unresolved holds | Determine whether effects were reconciled |
| Recovery | Detect missing or inconsistent records | Choose a safe recovery strategy |
| Process feedback | Validate source IDs and duplicates | Group underlying issues and assess significance |

### What should remain with the LLM

- Determining the next meaningful increment.
- Choosing the smallest safe demonstrable outcome.
- Identifying competing ownership.
- Prioritizing tickets.
- Resolving conflicting commitments.
- Interpreting user decisions.
- Assessing external-effect uncertainty.
- Determining whether two feedback observations describe the same underlying problem.

### Proposed extraction

```bash
factory schedule inspect
factory schedule candidates
factory schedule conflicts

factory assignment inspect
factory assignment reconcile

factory question create
factory answer record

factory feedback collect
factory feedback validate
```

The important design decision is that the scheduler should initially **produce eligible candidates, not independently choose the next business objective**.

Illustrative output:

```json
{
  "capacity": 2,
  "active": 1,
  "eligible": ["ORD-T-004", "ORD-T-007"],
  "held": [
    {
      "ticket": "ORD-T-005",
      "reason": "dependency_not_verified"
    },
    {
      "ticket": "ORD-PI-001",
      "reason": "explicit_authorization_required"
    }
  ],
  "needs_judgment": [
    {
      "tickets": ["ORD-T-004", "ORD-T-007"],
      "reason": "shared_external_effects_unknown"
    }
  ]
}
```

The model then reasons over a small set of meaningful choices instead of reconstructing the entire factory state.

**Recommendation:** Extract scheduling eligibility, state reconciliation, and assignment bookkeeping. Retain strategic coordination and ambiguous conflict resolution.

---

## 4.9. Analyzing Factory Telemetry

**Automation potential: High**

Source: [analyzing-factory-telemetry/SKILL.md](../skills/software-development/analyzing-factory-telemetry/SKILL.md)

This skill contains a mixture of data engineering and investigative reasoning.

The data engineering should be executable.

### Deterministic responsibilities

- Connect to the configured local telemetry backend.
- Retrieve observations.
- Follow pagination.
- Validate response structure.
- Project permitted metadata.
- Filter by run and ticket.
- Deduplicate records.
- Reconstruct observation relationships.
- Calculate durations.
- Aggregate usage and available cost.
- Detect incomplete exports.
- Compare review-pair participation.

### Hybrid responsibilities

- Identify which observations are relevant to the investigation.
- Establish attribution where multiple records are available.
- Distinguish genuinely missing evidence from incomplete collection.
- Compare outcomes across differing execution contexts.

### What should remain with the LLM

- Explain why a run stalled.
- Identify recurring behavioral patterns.
- Determine whether a reviewer added meaningful value.
- Distinguish correlation from cause.
- Recommend process improvements.
- Communicate uncertainty.

### Existing automation

The repository already contains:

- [report.ts](../extensions/factory-trace/report.ts) — review comparison and measurement.
- [records.ts](../extensions/factory-trace/records.ts) — structured telemetry records.
- [telemetry.md](../skills/software-development/sdlc-orchestrator/references/telemetry.md) — extraction and evidence contract.

The last document contains a substantial executable `jq` projection embedded in Markdown.

That is an especially clear extraction candidate: the agent should not have to reconstruct a sensitive data-processing pipeline from natural-language instructions.

### Proposed extraction

```bash
factory telemetry runs
factory telemetry summary --run RUN_ID
factory telemetry reviews --run RUN_ID
factory telemetry retries --run RUN_ID
factory telemetry costs --run RUN_ID
factory telemetry timeline --run RUN_ID
```

The default should return only the necessary projected metadata, preserving the existing restrictions on raw telemetry content.

**Recommendation:** Build on the existing reporting implementation. This is also the tooling we need to measure whether the rest of the extraction program is working.

---

# 5. Cross-skill duplication

This is arguably more important than the individual classifications.

Several responsibilities appear across multiple skills. Even when the governing rule has a canonical source, agents repeatedly load, interpret, apply, and verify it.

| Repeated responsibility | Skills involved | Recommended owner |
|---|---|---|
| Project metadata parsing | Bootstrap, intake, architecture, SDLC, factory | Project inspector |
| Ticket numbering | Bootstrap, intake, factory, SDLC | Single allocator |
| Ticket structural validation | Intake, SDLC, factory | Ticket validator |
| Lifecycle context retrieval | Intake, architecture, SDLC, factory | Project inspector |
| Git state inspection | Git, SDLC, factory, development log | Git inspector |
| Artifact provenance | Intake, SDLC, factory, workers | Artifact writer |
| SHA-256 and revision verification | SDLC, Herdr, factory, telemetry | Evidence utility |
| Assignment identity | SDLC, Herdr, factory | Assignment manager |
| Review binding validation | SDLC, Herdr, factory | Review validator |
| Resume reconciliation | SDLC, Herdr, factory | Run inspector |
| Retry accounting | SDLC, Herdr, factory | Attempt registry |
| Feedback identity and collection | SDLC, factory | Feedback utility |
| Telemetry record preparation | Herdr, SDLC, factory | Existing trace extension |

The potential savings are multiplicative because many of these operations occur for every ticket, every round, every agent, or every retry.

## Example: ticket allocation

The [ticket allocation constitution](../obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md#allocating-epic-and-ticket-numbers) describes:

- A single authoritative coordinator.
- Serialized allocation.
- Legacy and per-type numbering modes.
- Mixed metadata rejection.
- Existing identifier discovery.
- Duplicate detection.
- Automatic migration.
- Reserved type registration.
- Exclusive publication.
- Recovery from counter-update failures.

This is a transactional allocation algorithm.

It should not depend on whether an LLM remembers every condition while simultaneously reasoning about requirements.

A dedicated allocator would remove this responsibility from intake, factory coordination, lifecycle follow-ups, and process-improvement proposal creation.

It should still require established allocation authority. A filesystem lock alone cannot establish that authority.

## Example: artifact provenance

The [artifact provenance contract](../skills/software-development/sdlc-orchestrator/references/artifact-provenance.md) requires producer build and source revision information for new planning and delivery records.

The audit found explicit provenance fields in dispatch, outcome, test matrix, and review verdict templates, but not in the orchestration brief, round, or final verification report templates.

The policy still applies to those artifacts.

That means the model has to remember a rule that the templates themselves do not consistently express.

A common artifact writer could apply provenance automatically, using the actual producer's session and preserving existing originals.

This is precisely the kind of inconsistency deterministic tooling can eliminate.

---

# 6. Existing automation worth preserving

We are not starting from zero.

The repository already contains several good examples of responsibilities that have successfully crossed from natural-language instructions into executable code.

| Existing implementation | Capability | Recommendation |
|---|---|---|
| [bin/factory-run-layout](../bin/factory-run-layout) | Path resolution, pinning, layout checks, digest verification | Extend or reuse |
| [bin/install-software-factory](../bin/install-software-factory) | Installation and managed assets | Preserve |
| [bin/start-software-factory](../bin/start-software-factory) | Factory startup | Preserve |
| [bin/software-factory-omp](../bin/software-factory-omp) | Runtime and telemetry initialization | Preserve |
| [factory-trace/index.ts](../extensions/factory-trace/index.ts) | Worker and ticket launch operations | Extend |
| [factory-trace/continuation.ts](../extensions/factory-trace/continuation.ts) | Contextual reviewer continuity | Extend |
| [factory-trace/records.ts](../extensions/factory-trace/records.ts) | Telemetry record validation | Reuse |
| [factory-trace/report.ts](../extensions/factory-trace/report.ts) | Review comparison and aggregation | Extend |

`factory-run-layout` is particularly close to what I would recommend as the general pattern.

It accepts explicit inputs, performs deterministic checks, reports errors, and returns structured JSON.

The model does not need to know how to implement canonical path validation or exclusive layout publication. It only needs to understand when to invoke the operation and what a failure means.

**That pattern should become the norm rather than the exception.**

---

# 7. Recommended target architecture

I would separate the factory into three conceptual layers.

```mermaid
flowchart TD
    U[User] --> R

    subgraph Reasoning["Reasoning layer — LLM skills"]
        R[Factory coordinator]
        I[Requirements intake]
        A[Architecture decisions]
        O[Delivery decisions]
        V[Independent reviewers]
    end

    subgraph Execution["Deterministic execution layer"]
        C[Factory CLI]
        P[Project and ticket operations]
        W[Workflow and gate validation]
        E[Artifacts and evidence]
        G[Git inspection and delivery]
        T[Telemetry queries]
    end

    subgraph Runtime["Existing runtime and storage"]
        H[Herdr and OMP extension]
        F[Git and worktrees]
        M[Obsidian and run artifacts]
        L[Langfuse]
    end

    R --> I
    R --> O
    O --> A
    O --> V

    R --> C
    I --> C
    A --> C
    O --> C
    V --> C

    C --> P
    C --> W
    C --> E
    C --> G
    C --> T

    P --> M
    W --> H
    W --> M
    E --> M
    G --> F
    T --> L
```

## Layer 1 — Skills

Skills describe:

- Goals.
- Decisions.
- Constraints.
- Reasoning guidelines.
- Escalation conditions.
- Tool selection.
- Interpretation of results.

They should progressively stop describing low-level execution algorithms.

## Layer 2 — Deterministic tooling

The CLI owns:

- Validation.
- State inspection.
- Artifact generation.
- Integrity verification.
- Transactional writes.
- Mechanical workflow rules.
- Consistency checks.
- Structured error reporting.

The commands proposed throughout this report are illustrative interfaces, not a recommendation to implement every subcommand immediately.

## Layer 3 — Existing runtime

Continue using:

- Herdr for agent runtime management.
- OMP extensions for runtime-specific capabilities.
- Git for version control.
- Obsidian Markdown for human-readable project artifacts.
- Local run records for delivery evidence.
- Langfuse for telemetry.

I would not introduce a database, workflow server, independent scheduler daemon, or separate orchestration framework at this stage.

The existing architecture is sufficient to begin extracting deterministic operations.

---

# 8. The most important architectural change: structured state

There is one prerequisite that becomes increasingly important as automation expands.

**The current Markdown artifacts are designed primarily for human and LLM consumption, not reliable machine interpretation.**

Consider the existing [review verdict template](../skills/software-development/sdlc-orchestrator/templates/review-verdict.md):

```md
Run / Ticket / Gate / Scope / Round / Seat / Assignment / Attempt:
  <copy the recorded dispatch values>

Decision and binding:
  <decision named in the dispatch, criteria, and exact bound requirements...>
```

That is understandable to an LLM, but unnecessarily difficult for a deterministic validator.

I would progressively move machine-comparable fields into structured metadata while preserving the human-readable body.

For example:

```yaml
---
run: factory-001
ticket: ORD-T-001
gate: code
scope: ticket
round: 2
seat: fresh-b
assignment: code-2-review-b
attempt: 1
status: COMPLETE
verdict: APPROVED
binding: "<sha256>"
---
```

The body would retain:

- Review explanation.
- Findings.
- Technical observations.
- Required fixes.
- Risks.
- Reasoning.

This provides a clean separation between what happened and why it happened.

The CLI can validate that the verdict belongs to the correct assignment and binding. The reviewer remains responsible for determining whether the implementation deserves approval.

I would avoid duplicating this information into a second independent source of truth. Existing artifacts should remain authoritative, with machine-readable fields where necessary.

Historical artifacts should remain untouched.

---

# 9. What should never be delegated entirely to deterministic tooling

There is also a risk of overcorrecting.

Some responsibilities resemble rules but actually depend on contextual judgment.

| Responsibility | Why deterministic automation is insufficient |
|---|---|
| Requirement confirmation | A recorded phrase may confirm a different interpretation |
| Architecture approval | Structural completeness does not prove technical correctness |
| Scope ownership | Two differently worded tickets can describe the same behavior |
| Risk classification | Local changes can have non-local consequences |
| Behavioral RED | A failing command does not prove the intended assertion failed |
| GREEN verification | Passing tests may exercise the wrong implementation |
| Evidence sufficiency | A matching digest proves integrity, not meaning |
| Safe deferral | A future concern may actually be a present prerequisite |
| Reviewer independence | Different identifiers alone do not establish independence |
| External-effect reconciliation | Absence of a response does not establish non-execution |
| Authorization | A technically possible operation is not necessarily permitted |
| Business prioritization | Dependency order does not determine business value |

The central distinction:

> **Software can prove that the required evidence is present, correctly identified, and unchanged. It cannot universally prove that the evidence is meaningful.**

The current factory has valuable safeguards around this distinction. The extraction should preserve them.

---

# 10. CLI versus additional skills

You originally mentioned extracting deterministic responsibilities into a CLI or skill.

I would make a deliberate distinction between the two.

| Approach | Reduces duplicated instructions | Removes model execution burden | Enforces consistency |
|---|---|---|---|
| Shared Markdown reference | Yes | No | No |
| Additional procedural skill | Yes | Partially | No |
| Executable script | Yes | Yes | Yes |
| CLI command | Yes | Yes | Yes |
| Native OMP tool | Yes | Yes | Yes |

Another skill can improve organization and progressive context loading, but it does not inherently eliminate reasoning overhead.

If a new skill says:

> Read these files, calculate these hashes, compare these fields, then update this record.

The model is still the execution engine.

If the skill says:

> Invoke `factory handoff validate`. Resolve reported semantic gaps before accepting the handoff.

The execution responsibility has genuinely moved.

### My recommendation

- **CLI:** Filesystem, Git, validation, reporting, and artifact operations.
- **Native OMP tools:** Runtime-specific operations requiring agent identity, session context, or trace propagation.
- **Skills:** Reasoning, interpretation, user interaction, and policy decisions.
- **Shared references:** Detailed guidance needed only for exceptional or complex decisions.

Given the repository's existing Python layout helper and Bun-based OMP extension, I would reuse those technologies rather than introduce a third implementation stack.

---

# 11. Prioritized extraction roadmap

The following prioritization balances expected token savings, execution frequency, reliability improvements, implementation complexity, and existing automation.

These ratings are qualitative architectural estimates.

| Priority | Extraction | Savings | Frequency | Reliability gain | Complexity |
|---|---|---|---|---|---|
| P0 | Ticket and intake structural validation | High | Every ticket | High | Low–Medium |
| P0 | Artifact creation and provenance | High | Every assignment | High | Low–Medium |
| P0 | Handoff and review-binding validation | Very high | Every review round | Very high | Medium |
| P0 | Telemetry query and projection | Medium | Every investigation | High | Low–Medium |
| P1 | Centralized identifier allocation | High | Every planning artifact | Very high | Medium |
| P1 | Workspace bootstrap | Medium | Every new project | Very high | Low–Medium |
| P1 | Git preflight and checkpoint checks | High | Every milestone | High | Medium |
| P1 | Run and resume inspection | Very high | Every run and recovery | Very high | Medium–High |
| P2 | Gate transition enforcement | Very high | Every gate | Very high | High |
| P2 | Dependency and scheduling eligibility | High | Every scheduling pass | High | Medium–High |
| P2 | Retry and escalation accounting | High | Every retry | High | Medium |
| P2 | Herdr dispatch simplification | High | Every agent launch | High | Medium |
| P3 | Architecture documentation linting | Medium | Architecture changes | Medium | Low–Medium |
| P3 | Feedback collection and validation | Low–Medium | Exceptions only | Medium | Low |
| P3 | Development log scaffolding | Low | Session closure | Low | Low |

## Suggested implementation sequence

### Phase 1 — Read-only validators

Start with functionality that can run alongside the current skills without changing their behavior.

- Project inspection.
- Ticket structural validation.
- Intake validation.
- Git inspection.
- Evidence verification.
- Telemetry extraction.

The current workflow can continue operating while we compare model decisions with deterministic validation results.

### Phase 2 — Deterministic artifact creation

Introduce controlled writes.

- Workspace bootstrap.
- Identifier allocation.
- Template rendering.
- Provenance injection.
- Assignment creation.
- Atomic publication.
- Structured artifact metadata.

### Phase 3 — Workflow enforcement

Move recurring mechanical decisions out of the model.

- Handoff validation.
- Review binding checks.
- Gate prerequisites.
- Status transitions.
- Retry accounting.
- Closure validation.
- Resume reconciliation.

### Phase 4 — Factory coordination

Extract the higher-level mechanical orchestration responsibilities.

- Scheduling eligibility.
- Explicit write-conflict detection.
- Concurrency management.
- Assignment reconciliation.
- Runtime dispatch simplification.
- Unresolved-effect holds.

### Phase 5 — Simplify the skills

As each executable capability becomes authoritative:

1. Remove the corresponding mechanical instructions.
2. Replace them with a concise tool invocation contract.
3. Retain reasoning and exception-handling guidance.
4. Remove duplicated checklists that are now enforced by software.
5. Measure behavioral and cost differences.

Do not retain both a complete natural-language algorithm and its executable replacement indefinitely. That creates two competing implementations of the same policy.

---

# 12. How to measure the actual improvement

The repository's existing telemetry infrastructure gives us a significant advantage.

We should measure the extraction program against actual factory deliveries, rather than assuming shorter skills automatically produce proportional savings.

### Suggested metrics

| Metric | What it tells us |
|---|---|
| Input tokens per completed ticket | Context and instruction overhead |
| Output tokens per completed ticket | Model-generated administrative work |
| Cost per completed ticket | Overall economic impact |
| Orchestrator cost versus worker cost | Coordination overhead |
| Tool calls per assignment | Mechanical interaction overhead |
| Time from dispatch to accepted handoff | Operational efficiency |
| Invalid handoff rate | Artifact reliability |
| Stale review-binding incidents | State consistency |
| Repeated attempts per prerequisite | Recovery efficiency |
| Time spent reconstructing resumed runs | State-management overhead |
| Review finding quality | Whether efficiency affects quality |
| Required gate compliance | Whether safeguards remain intact |

Compare similar work separately:

- Light versus full.
- Initial delivery versus recovery.
- Single-ticket versus multi-ticket.
- Ordinary full versus staged delivery.
- Successful first review versus correction rounds.

A reduction in tokens is not a success if it increases missed requirements, invalid approvals, or incorrect delivery claims.

The objective should be **lower orchestration cost at equal or better delivery quality**.

---

# 13. Final assessment

The repository has evolved to a point where its skills are doing two fundamentally different jobs:

1. Describing how intelligent agents should reason about software delivery.
2. Specifying how a software delivery system should execute and maintain its state.

The first is an excellent use of LLM skills.

The second is increasingly a conventional software engineering problem.

My strongest recommendation is to treat the current Markdown workflows as a **specification for the deterministic capabilities that the factory is missing**, rather than continuing to expand them with increasingly detailed instructions whenever an orchestration failure occurs.

When a failure happens, the first question should become:

> Could this failure have been prevented by a deterministic operation or invariant?

If yes, implement that invariant once in executable tooling instead of adding another instruction that every future model must remember.

That would allow the factory to grow in capability without requiring its agents to carry a proportionally growing procedural burden.

**The end goal is not necessarily fewer agents or fewer review gates. It is fewer model decisions about things that have only one correct mechanical answer.**

---

*Audit scope: static repository assessment of all nine canonical skills and their supporting contracts and existing tooling. No repository files were modified, no factory runs were executed, and no private telemetry was accessed. Workload and savings estimates are architectural estimates, not performance measurements.*
